"""The launchd job and doctor. launchctl and claude are never really called:
every test passes a fake `run`, a fake home and a fake binary."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))     # support

import hashlib
import importlib.util
import json
import stat
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

# A test process can never start the real claude: see factory_runner.NO_REAL_RUNS_ENV.
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import core  # noqa: E402
from support import home_env, requires_unix  # noqa: E402
import factory  # noqa: E402
import factory_events as events  # noqa: E402
import factory_install as install  # noqa: E402
import factory_machine as machine  # noqa: E402
import factory_store as store  # noqa: E402
import factory_telegram as telegram  # noqa: E402
import support  # noqa: E402

# The sha256 of the tick's launcher text as 0.15.0 and every release since
# installed it. Installed jobs run that file: if its text changed,
# LAUNCHER_VERSION would have to move and every job would read "out of date".
LAUNCHER_SHA256 = "f345d1f0f188a55c159225a93b2b42893cee11370c15e91c5bce29551a47d843"
QUIET_NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)   # doctor's clock, patched
SECRET = {"version": 1, "token": "123456789:AAH-fake_TOKEN-for-tests-only-0123", "senderId": 4242,
          "chatId": 4242, "botUsername": "factory_test_bot"}


def fake_run(calls, fail=(), printed=""):
    """Stands in for subprocess.run. `fail` names second arguments (bootout,
    bootstrap, print, --version) that should exit 1; `printed` is what
    `launchctl print` writes."""
    def run(argv, **kwargs):
        calls.append(list(argv))
        code = 1 if argv[1] in fail else 0
        out = "2.1.327 (Claude Code)\n" if argv[-1] == "--version" else ""
        if argv[1] == "print" and not code:
            out = printed
        return subprocess.CompletedProcess(argv, code, out, "boom" if code else "")
    return run


def printed(state, last_exit=None, signal=None):
    """`launchctl print` as macOS writes it (the lines that matter, with a
    nested block that carries a `state` of its own). A death by signal
    prints `last terminating signal` and no `last exit code`; None leaves a
    line out."""
    ending = (f"\tlast exit code = {last_exit}\n" if last_exit is not None else "") + \
        (f"\tlast terminating signal = {signal}\n" if signal is not None else "")
    return (f"gui/501/com.product-backlog.factory.telegram = {{\n"
            f"\tactive count = 1\n\tpath = /x.plist\n\ttype = LaunchAgent\n"
            f"\tstate = {state}\n\n\tprogram = /usr/bin/python3\n\truns = 7\n"
            f"{ending}\n\tevent triggers = {{\n"
            f"\t\tx = {{\n\t\t\tstate = active\n\t\t\tlast exit code = 0\n"
            f"\t\t\tlast terminating signal = Killed: 9\n\t\t}}\n"
            f"\t}}\n}}\n")


# Each launchd state and each way a run can end; what reader_check makes of it.
STATES = ("not running", "spawn scheduled", "spawning", "running", "SIGTERMed", "SIGKILLed",
          "languishing", "exited")
ENDINGS = {"no line": {}, "never exited": {"last_exit": "(never exited)"},
           "code 0": {"last_exit": "0"}, "code 1": {"last_exit": "1"},
           "SIGTERM": {"signal": "Terminated: 15"},
           "SIGSEGV": {"signal": "Segmentation fault: 11"}, "SIGKILL": {"signal": "Killed: 9"}}
BAD_ENDINGS = ("code 1", "SIGSEGV", "SIGKILL")


def expected_level(state, ending):
    if state in ("SIGKILLed", "languishing"):
        return "problem"
    if state == "spawning" or ending not in BAD_ENDINGS:
        return "ok"
    return "note" if state == "running" else "problem"


class Project(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name).resolve() / "My Project"
        self.path = self.root / "docs" / "backlog" / "product-backlog.json"
        core.init(self.path)
        self.home = Path(self._dir.name).resolve() / "home"
        self.calls = []
        # Never the real machine folder: install writes the launcher there.
        self._saved_machine = os.environ.get("BACKLOG_FACTORY_MACHINE_DIR")
        self.machine = Path(self._dir.name).resolve() / "machine"
        os.environ["BACKLOG_FACTORY_MACHINE_DIR"] = str(self.machine)

    def tearDown(self):
        if self._saved_machine is None:
            os.environ.pop("BACKLOG_FACTORY_MACHINE_DIR", None)
        else:
            os.environ["BACKLOG_FACTORY_MACHINE_DIR"] = self._saved_machine
        self._dir.cleanup()


class PlistTest(Project):
    def test_label(self):
        label = install.label(self.path)
        self.assertRegex(label, r"^com\.product-backlog\.factory\.my-project-[0-9a-f]{8}$")
        self.assertEqual(label, install.label(str(self.path)))
        other = self.root.parent / "Other" / "docs" / "backlog" / "product-backlog.json"
        self.assertNotEqual(label, install.label(other))

    def test_the_label_ends_with_the_project_key(self):
        self.assertTrue(install.label(self.path).endswith("-" + store.project_key(self.path)))

    def test_the_same_folder_name_under_different_parents_gets_different_labels(self):
        one = self.root.parent / "one" / "app" / "docs" / "backlog" / "product-backlog.json"
        two = self.root.parent / "two" / "app" / "docs" / "backlog" / "product-backlog.json"
        self.assertNotEqual(install.label(one), install.label(two))
        self.assertTrue(install.label(one).startswith(install.LABEL_PREFIX + "app-"))
        self.assertTrue(install.label(two).startswith(install.LABEL_PREFIX + "app-"))

    @requires_unix("launchd's file")
    def test_plist(self):
        job = install.plist(self.path, tick_minutes=5, script="/x/backlog.py",
                            python="/usr/bin/python3", claude="/opt/tools/claude")
        self.assertEqual(job["Label"], install.label(self.path))
        self.assertEqual(job["ProgramArguments"], [
            "/usr/bin/python3", str(install.launcher_path()), str(self.path), "/x/backlog.py"])
        self.assertEqual(job["StartInterval"], 300)
        self.assertTrue(job["EnvironmentVariables"]["PATH"].startswith("/opt/tools:"))
        self.assertNotIn("ANTHROPIC_API_KEY", job["EnvironmentVariables"])
        self.assertEqual(job["StandardOutPath"], str(store.launchd_log_path(self.path)))
        self.assertEqual(job["StandardErrorPath"], job["StandardOutPath"])
        self.assertIs(job["RunAtLoad"], False)
        plistlib.dumps(job)                                  # it serialises

    @requires_unix("launchd's file")
    def test_the_tick_job_runs_at_standard_priority(self):
        # Background throttles a build and its tests; the reader stays Background.
        self.assertEqual(install.plist(self.path)["ProcessType"], "Standard")
        self.assertEqual(install.reader_plist(self.path)["ProcessType"], "Background")

    @requires_unix("launchd's file")
    def test_defaults_point_at_this_checkout(self):
        job = install.plist(self.path)
        python = job["ProgramArguments"][0]
        self.assertEqual(os.path.realpath(python), os.path.realpath(sys.executable))
        self.assertEqual(job["ProgramArguments"][1], str(install.launcher_path()))
        self.assertEqual(job["ProgramArguments"][2], str(self.path))
        self.assertEqual(job["ProgramArguments"][3], str(SCRIPTS.resolve() / "backlog.py"))
        self.assertEqual(job["StartInterval"], 600)


@requires_unix("launchd")
class InstallTest(Project):
    def test_install_writes_the_launcher_and_a_four_entry_job(self):
        target = install.install(self.path, run=fake_run(self.calls), home=self.home)
        launcher = install.launcher_path()
        self.assertEqual(launcher, self.machine / "tick-v1.py")
        self.assertEqual(launcher.read_text(encoding="utf-8"), install.LAUNCHER_SOURCE)
        self.assertEqual(launcher.stat().st_mode & 0o777, 0o644)
        args = plistlib.loads(target.read_bytes())["ProgramArguments"]
        self.assertEqual(len(args), 4)
        self.assertEqual(args[1], str(launcher))
        self.assertEqual(args[2], str(self.path))
        self.assertEqual(args[3], str(SCRIPTS.resolve() / "backlog.py"))

    def test_install_writes_the_plist_and_loads_it(self):
        target = install.install(self.path, run=fake_run(self.calls), home=self.home)
        self.assertEqual(target, self.home / "Library" / "LaunchAgents"
                         / (install.label(self.path) + ".plist"))
        job = plistlib.loads(target.read_bytes())
        self.assertEqual(job["StartInterval"], 600)
        domain = f"gui/{os.getuid()}"
        self.assertEqual(self.calls, [
            ["launchctl", "bootout", f"{domain}/{install.label(self.path)}"],
            ["launchctl", "bootstrap", domain, str(target)]])
        self.assertTrue(store.gitignore_path(self.path).exists())

    def test_the_interval_follows_the_config(self):
        cfg = store.load_config(self.path)
        cfg["tickMinutes"] = 5
        store.save_config(self.path, cfg)
        target = install.install(self.path, run=fake_run(self.calls), home=self.home)
        self.assertEqual(plistlib.loads(target.read_bytes())["StartInterval"], 300)

    def test_a_job_that_was_not_loaded_before_is_fine(self):
        install.install(self.path, run=fake_run(self.calls, fail=("bootout",)), home=self.home)

    def test_a_job_that_will_not_load_is_an_error(self):
        with self.assertRaises(core.BacklogError) as cm:
            install.install(self.path, run=fake_run(self.calls, fail=("bootstrap",)),
                            home=self.home)
        self.assertIn("boom", str(cm.exception))

    def test_uninstall(self):
        target = install.install(self.path, run=fake_run([]), home=self.home)
        self.assertTrue(install.uninstall(self.path, run=fake_run(self.calls), home=self.home))
        self.assertFalse(target.exists())
        self.assertEqual(self.calls[0][:2], ["launchctl", "bootout"])
        self.assertFalse(install.uninstall(self.path, run=fake_run([]), home=self.home))


class DoctorBase(Project):
    def setUp(self):
        super().setUp()
        self.claude = self.root / "claude"
        self.claude.write_text("")

    def doctor(self, **kwargs):
        kwargs.setdefault("run", fake_run(self.calls))
        kwargs.setdefault("home", self.home)
        kwargs.setdefault("binary", str(self.claude))
        kwargs.setdefault("environ", {})
        return {c["name"]: c for c in install.doctor(self.path, **kwargs)}

    def installed(self):
        return install.install(self.path, run=fake_run([]), home=self.home)


class DoctorTest(DoctorBase):
    def test_a_project_with_nothing_installed(self):
        checks = self.doctor()
        self.assertEqual(list(checks), ["claude", "api-key", "config", "stages", install.JOB_CHECK,
                                        "login", "usage"])
        self.assertTrue(checks["claude"]["ok"])
        self.assertIn("2.1.327", checks["claude"]["detail"])
        self.assertTrue(checks["api-key"]["ok"])
        self.assertTrue(checks["config"]["ok"])
        self.assertFalse(checks[install.JOB_CHECK]["ok"])
        self.assertIn("no job is installed", checks[install.JOB_CHECK]["detail"])
        self.assertFalse(checks["login"]["ok"])
        self.assertIn("--probe", checks["login"]["detail"])

    def test_a_launcher_commit_that_failed_fails_the_commit_line(self):
        self.assertNotIn("commit", self.doctor())
        state = store.load_state(self.path)
        state["commitFailed"] = {"at": "2026-12-14T15:00:00Z", "reason": "lint: refused"}
        store.save_state(self.path, state)
        check = self.doctor()["commit"]
        self.assertFalse(check["ok"])
        self.assertEqual(check["detail"],
                         "The factory could not save its changes to git: lint: refused. Nothing "
                         "is lost; the changes wait until a commit works. Last refused at "
                         "2026-12-14T15:00:00Z. Check the project's git hooks and commit signing "
                         "under launchd")

    def test_a_path_in_the_commit_and_login_lines_is_cut_to_its_file(self):
        where = "/Users/someone/work/hooks/pre-commit"
        state = store.load_state(self.path)
        state["commitFailed"] = {"at": "2026-12-14T15:00:00Z", "reason": f"{where} refused it"}
        state["hold"] = {"kind": "login", "since": "2026-12-14T15:00:00Z", "until": None,
                         "nextProbeAt": None, "tries": 1, "detail": f"no login in {where}"}
        state["probe"] = {"at": "2026-12-14T15:00:00Z", "ok": False,
                          "error": f"no login in {where}"}
        store.save_state(self.path, state)
        checks = self.doctor()
        self.assertIn("git: \u2026/pre-commit refused it. Nothing", checks["commit"]["detail"])
        self.assertTrue(checks["commit"]["detail"].endswith("under launchd"))
        self.assertIn("(no login in \u2026/pre-commit)", checks["login"]["detail"])
        self.assertTrue(checks["login"]["detail"].endswith(
            "last probe at 2026-12-14T15:00:00Z: no login in \u2026/pre-commit"), checks["login"])
        for name in ("commit", "login"):
            self.assertNotIn("/Users/", checks[name]["detail"])

    def test_installed_and_loaded(self):
        self.installed()
        check = self.doctor()[install.JOB_CHECK]
        self.assertTrue(check["ok"], check)

    @requires_unix("launchctl")
    def test_installed_but_not_loaded(self):
        self.installed()
        check = self.doctor(run=fake_run(self.calls, fail=("print",)))["launchd"]
        self.assertFalse(check["ok"])
        self.assertIn("not loaded", check["detail"])

    def test_the_interval_is_out_of_step_with_the_config(self):
        self.installed()
        cfg = store.load_config(self.path)
        cfg["tickMinutes"] = 5
        store.save_config(self.path, cfg)
        check = self.doctor()[install.JOB_CHECK]
        self.assertFalse(check["ok"])
        self.assertIn("tickMinutes", check["detail"])

    def test_the_copy_the_job_remembers_is_gone(self):
        target = self.installed()
        job = plistlib.loads(target.read_bytes())
        job["ProgramArguments"][3] = "/nope/backlog.py"
        target.write_bytes(plistlib.dumps(job))
        check = self.doctor()[install.JOB_CHECK]
        self.assertFalse(check["ok"])
        self.assertEqual(check["detail"],
                         "no copy of backlog.py can be found; install it again")

    def test_a_job_from_before_the_launcher_existed(self):
        target = self.installed()
        job = plistlib.loads(target.read_bytes())
        job["ProgramArguments"] = [sys.executable, str(SCRIPTS / "backlog.py"),
                                   "factory", "tick", str(self.path)]
        target.write_bytes(plistlib.dumps(job))
        check = self.doctor()[install.JOB_CHECK]
        self.assertFalse(check["ok"])
        self.assertIn("older version", check["detail"])

    def test_a_job_that_runs_the_unversioned_launcher_is_out_of_date(self):
        target = self.installed()
        old = self.machine / "tick.py"
        old.write_text(install.LAUNCHER_SOURCE, encoding="utf-8")
        job = plistlib.loads(target.read_bytes())
        job["ProgramArguments"][1] = str(old)
        target.write_bytes(plistlib.dumps(job))
        check = self.doctor()[install.JOB_CHECK]
        self.assertFalse(check["ok"])
        self.assertIn("older version", check["detail"])

    def test_a_job_installed_at_background_priority_is_out_of_date(self):
        for value in ("Background", "Adaptive", None):
            with self.subTest(value=value):
                target = self.installed()
                job = plistlib.loads(target.read_bytes())
                if value is None:
                    del job["ProcessType"]
                else:
                    job["ProcessType"] = value
                target.write_bytes(plistlib.dumps(job))
                check = self.doctor()[install.JOB_CHECK]
                self.assertFalse(check["ok"])
                self.assertIn("older version", check["detail"])
                self.assertTrue(check["detail"].endswith("install it again"), check["detail"])

    def test_a_missing_or_outdated_launcher_file(self):
        self.installed()
        text = install.launcher_path().read_text(encoding="utf-8")
        install.launcher_path().write_text(
            text.replace("LAUNCHER_VERSION = 1", "LAUNCHER_VERSION = 0"), encoding="utf-8")
        for step in ("outdated", "missing"):
            if step == "missing":
                install.launcher_path().unlink()
            check = self.doctor()[install.JOB_CHECK]
            self.assertFalse(check["ok"])
            self.assertEqual(check["detail"],
                             "the launcher file is missing or out of date; install it again")

    def test_a_good_job_names_the_copy_it_runs(self):
        self.installed()
        check = self.doctor()[install.JOB_CHECK]
        self.assertTrue(check["ok"], check)
        self.assertEqual(check["detail"], f"loaded; runs {SCRIPTS.resolve() / 'backlog.py'}")

    def test_a_job_with_too_few_arguments(self):
        target = self.installed()
        job = plistlib.loads(target.read_bytes())
        job["ProgramArguments"] = job["ProgramArguments"][:3]
        target.write_bytes(plistlib.dumps(job))
        check = self.doctor()[install.JOB_CHECK]
        self.assertFalse(check["ok"])
        self.assertIn("install it again", check["detail"])

    def edit_job(self, **changes):
        target = self.installed()
        job = plistlib.loads(target.read_bytes())
        for key, value in changes.items():
            job[key] = value
        target.write_bytes(plistlib.dumps(job))
        return job

    def test_a_plist_that_cannot_be_parsed(self):
        target = self.installed()
        target.write_bytes(b"this is not a plist")
        check = self.doctor()[install.JOB_CHECK]
        self.assertFalse(check["ok"])
        self.assertEqual(check["detail"], "the plist could not be read; install it again")

    def test_a_plist_without_usable_program_arguments(self):
        python = sys.executable
        for bad in (None, "string", [python], [python, 5], []):
            with self.subTest(bad=bad):
                target = self.installed()
                job = plistlib.loads(target.read_bytes())
                if bad is None:
                    del job["ProgramArguments"]
                else:
                    job["ProgramArguments"] = bad
                target.write_bytes(plistlib.dumps(job))
                check = self.doctor()[install.JOB_CHECK]
                self.assertFalse(check["ok"])
                self.assertEqual(check["detail"],
                                 "the plist could not be read; install it again")

    def test_a_job_whose_python_is_gone(self):
        job = plistlib.loads(self.installed().read_bytes())
        job["ProgramArguments"][0] = "/nope/python3"
        install.plist_path(self.path, self.home).write_bytes(plistlib.dumps(job))
        check = self.doctor()[install.JOB_CHECK]
        self.assertFalse(check["ok"])
        self.assertEqual(check["detail"],
                         "the job's Python (/nope/python3) no longer exists; install it again")

    @support.requires_unix("launchctl")
    def test_launchctl_print_that_hangs_or_is_missing_is_a_failed_check(self):
        self.installed()
        for exc, word in ((subprocess.TimeoutExpired(["launchctl"], 10), "did not answer"),
                          (FileNotFoundError("launchctl"), "could not be run")):
            def run(argv, _exc=exc, **kwargs):
                if argv[0] == "launchctl":
                    raise _exc
                return fake_run([])(argv, **kwargs)
            check = self.doctor(run=run)["launchd"]
            self.assertFalse(check["ok"])
            self.assertIn(word, check["detail"])

    @support.requires_unix("launchctl")
    def test_launchctl_print_gets_a_timeout(self):
        self.installed()
        seen = []

        def run(argv, **kwargs):
            seen.append((argv[:2], kwargs.get("timeout")))
            return fake_run([])(argv, **kwargs)
        self.doctor(run=run)
        self.assertIn((["launchctl", "print"], 10), seen)
        self.assertIn(([str(self.claude), "--version"], 10), seen)

    def test_a_claude_that_hangs_or_cannot_run_is_a_failed_check(self):
        for exc, word in ((subprocess.TimeoutExpired(["claude"], 10), "did not answer"),
                          (PermissionError("denied"), "could not be run")):
            def run(argv, _exc=exc, **kwargs):
                if argv[-1] == "--version":
                    raise _exc
                return fake_run([])(argv, **kwargs)
            check = self.doctor(run=run)["claude"]
            self.assertFalse(check["ok"])
            self.assertIn(word, check["detail"])

    def test_claude_missing(self):
        self.assertFalse(self.doctor(binary=str(self.root / "nope"))["claude"]["ok"])

    def test_an_api_key_in_the_shell_is_noted_not_failed(self):
        check = self.doctor(environ={"ANTHROPIC_API_KEY": "k"})["api-key"]
        self.assertTrue(check["ok"])
        self.assertIn("remove it", check["detail"])

    def test_an_invalid_config(self):
        store.ensure_dir(self.path)
        store.config_path(self.path).write_text("{not json")
        self.assertFalse(self.doctor()["config"]["ok"])

    def test_login_from_the_last_probe(self):
        state = store.load_state(self.path)
        state["probe"] = {"at": "2026-12-14T15:00:00Z", "ok": True, "error": None,
                          "credentialExpiresAt": "2027-01-08T12:00:00Z"}
        store.save_state(self.path, state)
        check = self.doctor()["login"]
        self.assertTrue(check["ok"])
        self.assertIn("2027-01-08", check["detail"])
        state["probe"] = {"at": "2026-12-15T15:00:00Z", "ok": False,
                          "error": "run failed: authentication_error",
                          "credentialExpiresAt": None}
        store.save_state(self.path, state)
        check = self.doctor()["login"]
        self.assertFalse(check["ok"])
        self.assertIn("authentication_error", check["detail"])

    def test_login_fails_while_the_factory_is_on_hold(self):
        state = store.load_state(self.path)
        state["probe"] = {"at": "2026-12-14T15:00:00Z", "ok": True, "error": None,
                          "credentialExpiresAt": None}
        state["hold"] = {"kind": "connectors", "since": "2026-12-14T15:00:00Z",
                         "detail": "the run loaded gmail", "until": None,
                         "nextProbeAt": None, "tries": 1}
        store.save_state(self.path, state)
        check = self.doctor()["login"]
        self.assertFalse(check["ok"])
        self.assertTrue(check["detail"].startswith(
            "The factory has paused itself because a run loaded tools it was not given: the run "
            "loaded gmail. Nothing is built until they are gone."), check["detail"])
        self.assertIn("last probe at 2026-12-14T15:00:00Z: ok", check["detail"])

    def test_probe_now(self):
        specs = []

        def answering(text, error=None):
            def runner(spec, on_start=None, on_heartbeat=None):
                specs.append(spec)
                return {"exitCode": 0, "timedOut": False, "durationMs": 1, "error": error,
                        "stderr": "", "result": None if error else {"result": text}}
            return runner

        self.assertTrue(self.doctor(probe=True, runner=answering("OK"))["login"]["ok"])
        self.assertEqual(specs[0]["prompt"], factory.PROBE_PROMPT)
        self.assertEqual(specs[0]["tools"], "")
        self.assertEqual(len(specs[0]["sessionId"]), 36)
        # A result proves the login works, whatever the model said.
        self.assertTrue(self.doctor(probe=True, runner=answering("no"))["login"]["ok"])
        failed = self.doctor(probe=True, runner=answering(
            None, "run failed: authentication_error"))["login"]
        self.assertFalse(failed["ok"])
        self.assertIn("authentication_error", failed["detail"])


VERSIONS = ("0.9.0", "0.13.0", "0.14.0")


def make_cache(home, *versions):
    """A fake plugin cache under `home`; returns {version: backlog.py path}."""
    found = {}
    for version in versions:
        script = (home / ".claude" / "plugins" / "cache" / "product-backlog-skill"
                  / "product-backlog" / version / "skills" / "new-product-backlog"
                  / "scripts" / "backlog.py")
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text("")
        found[version] = str(script)
    return found


def load_launcher(directory, source=None, name="tick.py"):
    target = Path(directory) / name
    target.write_text(source or install.LAUNCHER_SOURCE, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(
        "factory_launcher_under_test_" + name.replace(".", "_"), target)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, target


class ChooseCopyTest(unittest.TestCase):
    """The rule exists twice (in factory_install and inside the launcher file,
    which cannot import anything); every case runs against both."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.base = Path(self._dir.name).resolve()
        self.home = self.base / "home"
        self.launcher, _ = load_launcher(self.base)
        self.reader, _ = load_launcher(self.base, install.READER_LAUNCHER_SOURCE,
                                       "telegram.py")

    def tearDown(self):
        self._dir.cleanup()

    def both(self, installed_from):
        """The three copies: this module's, the tick launcher's and the
        Telegram reader launcher's."""
        mine = install.choose_copy(str(installed_from), self.home)
        theirs = self.launcher.choose_copy(str(installed_from), self.home)
        readers = self.reader.choose_copy(str(installed_from), self.home)
        self.assertEqual(mine, theirs)
        self.assertEqual(mine, readers)
        return mine

    def tree(self):
        path = self.base / "checkout" / "backlog.py"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")
        return str(path)

    def test_a_working_tree_stays_pinned_even_when_the_cache_has_versions(self):
        make_cache(self.home, *VERSIONS)
        tree = self.tree()
        self.assertEqual(self.both(tree), tree)

    def test_a_cache_path_that_still_exists_loses_to_a_higher_version(self):
        found = make_cache(self.home, "0.13.0", "0.14.0")
        self.assertEqual(self.both(found["0.13.0"]), found["0.14.0"])

    def test_versions_compare_as_numbers(self):
        found = make_cache(self.home, *VERSIONS)
        self.assertEqual(self.both(found["0.9.0"]), found["0.14.0"])

    def test_a_folder_that_is_not_a_version_is_ignored(self):
        found = make_cache(self.home, "0.13.0", "latest", "1.0.0-beta")
        self.assertEqual(self.both(found["0.13.0"]), found["0.13.0"])

    def test_a_cache_path_that_is_gone_with_an_empty_cache(self):
        gone = (self.home / ".claude" / "plugins" / "cache" / "product-backlog-skill"
                / "product-backlog" / "0.1.0" / "skills" / "new-product-backlog"
                / "scripts" / "backlog.py")
        self.assertIsNone(self.both(gone))

    def test_a_working_tree_that_is_gone_falls_back_to_the_cache(self):
        found = make_cache(self.home, "0.13.0")
        self.assertEqual(self.both(self.base / "gone" / "backlog.py"), found["0.13.0"])

    def test_nothing_anywhere(self):
        self.assertIsNone(self.both(self.base / "gone" / "backlog.py"))

    def test_the_only_cache_copy_is_kept_when_it_is_the_newest(self):
        found = make_cache(self.home, "0.14.0")
        self.assertEqual(self.both(found["0.14.0"]), found["0.14.0"])


@requires_unix("the Mac's launcher")
class LauncherRunTest(unittest.TestCase):
    """Executes the launcher file itself, against a fake backlog.py written
    here. The real backlog.py is never run."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.base = Path(self._dir.name).resolve()
        self.home = self.base / "home"
        self.home.mkdir()
        _, self.launcher = load_launcher(self.base)
        self.fake = self.base / "fake" / "backlog.py"
        self.fake.parent.mkdir()
        self.out = self.base / "argv.json"
        self.fake.write_text(
            "import json, sys\njson.dump(sys.argv[1:], open(%r, 'w'))\n" % str(self.out))
        self.backlog = str(self.base / "docs" / "backlog" / "product-backlog.json")

    def tearDown(self):
        self._dir.cleanup()

    def launch(self, installed_from):
        env = dict(os.environ, HOME=str(self.home))
        return subprocess.run([sys.executable, str(self.launcher), self.backlog,
                               str(installed_from)], capture_output=True, text=True, env=env)

    def test_it_runs_the_chosen_copy_with_factory_tick(self):
        r = self.launch(self.fake)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(self.out.read_text()), ["factory", "tick", self.backlog])

    def test_it_says_what_it_runs_the_first_time_only(self):
        first = self.launch(self.fake)
        self.assertIn(f"factory launcher: running {self.fake}", first.stdout + first.stderr)
        second = self.launch(self.fake)
        self.assertNotIn("factory launcher: running", second.stdout + second.stderr)

    def test_it_says_so_again_when_the_choice_changes(self):
        self.launch(self.fake)
        other = self.base / "other" / "backlog.py"
        other.parent.mkdir()
        other.write_text(self.fake.read_text())
        third = self.launch(other)
        self.assertIn(f"factory launcher: running {other}", third.stdout + third.stderr)

    def test_with_nothing_to_choose_it_exits_1(self):
        r = self.launch(self.base / "gone" / "backlog.py")
        self.assertEqual(r.returncode, 1)
        self.assertIn("factory launcher: no copy of backlog.py was found", r.stderr)
        self.assertIn('factory launchd', r.stderr)
        self.assertFalse(self.out.exists())

    def test_the_launcher_is_small_and_imports_nothing_of_the_plugin(self):
        lines = install.LAUNCHER_SOURCE.splitlines()
        self.assertLess(len(lines), 60)
        for plugin_module in ("import core", "import factory", "import backlog"):
            self.assertNotIn(plugin_module, install.LAUNCHER_SOURCE)
        self.assertIn("LAUNCHER_VERSION = 1", lines)
        self.assertEqual(install.LAUNCHER_VERSION, 1)


class LauncherTextTest(unittest.TestCase):
    def test_the_ticks_launcher_text_has_not_changed(self):
        self.assertEqual(hashlib.sha256(install.LAUNCHER_SOURCE.encode("utf-8")).hexdigest(),
                         LAUNCHER_SHA256)
        self.assertEqual(install.LAUNCHER_VERSION, 1)
        self.assertEqual(install.LAUNCHER_NAME, "tick-v1.py")

    def test_both_launchers_carry_the_one_choose_copy_block(self):
        block = install.CHOOSE_COPY_SOURCE
        self.assertIn("def choose_copy(installed_from, home):", block)
        self.assertIn("LAUNCHER_VERSION = 1\n", block)
        self.assertEqual(install.LAUNCHER_SOURCE.count(block), 1)
        self.assertEqual(install.READER_LAUNCHER_SOURCE.count(block), 1)

    def test_the_reader_launcher_is_small_and_imports_nothing_of_the_plugin(self):
        source = install.READER_LAUNCHER_SOURCE
        self.assertLess(len(source.splitlines()), 75)    # with its log trim
        for plugin_module in ("import core", "import factory", "import backlog"):
            self.assertNotIn(plugin_module, source)
        self.assertEqual(install.READER_LAUNCHER_NAME, "telegram-v1.py")


@requires_unix("the Mac's launcher")
class ReaderLauncherRunTest(unittest.TestCase):
    """Executes the reader's launcher file against a fake backlog.py."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.base = Path(self._dir.name).resolve()
        self.home = self.base / "home"
        self.home.mkdir()
        _, self.launcher = load_launcher(self.base, install.READER_LAUNCHER_SOURCE,
                                         "telegram-v1.py")
        self.fake = self.base / "fake" / "backlog.py"
        self.fake.parent.mkdir()
        self.out = self.base / "argv.json"
        self.fake.write_text(
            "import json, sys\njson.dump(sys.argv[1:], open(%r, 'w'))\n" % str(self.out))
        self.backlog = str(self.base / "docs" / "backlog" / "product-backlog.json")

    def tearDown(self):
        self._dir.cleanup()

    def launch(self, installed_from):
        env = dict(os.environ, HOME=str(self.home))
        return subprocess.run([sys.executable, str(self.launcher), self.backlog,
                               str(installed_from)], capture_output=True, text=True, env=env)

    def test_it_runs_the_chosen_copy_with_factory_telegram_poll(self):
        r = self.launch(self.fake)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(self.out.read_text()),
                         ["factory", "telegram", self.backlog, "poll"])
        self.assertIn(f"running {self.fake}", r.stdout + r.stderr)

    def test_with_nothing_to_choose_it_exits_1(self):
        r = self.launch(self.base / "gone" / "backlog.py")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no copy of backlog.py was found", r.stderr)
        self.assertIn("factory telegram", r.stderr)
        self.assertFalse(self.out.exists())


class JobOnDiskTest(DoctorBase):
    """What /backlog-setup reads of the job: its file, never launchd."""

    def on_disk(self):
        return install.job_on_disk(self.path, store.load_config(self.path), self.home)

    def test_missing_then_current(self):
        self.assertEqual(self.on_disk(), "missing")
        self.installed()
        self.assertEqual(self.on_disk(), "current")

    def test_what_doctor_would_have_installed_again_is_outdated(self):
        target = self.installed()
        good = target.read_bytes()
        target.write_bytes(b"not a plist")
        self.assertEqual(self.on_disk(), "outdated")
        target.write_bytes(good)
        self.assertEqual(self.on_disk(), "current")
        store.save_config(self.path, dict(store.load_config(self.path), tickMinutes=25))
        self.assertEqual(self.on_disk(), "outdated")
        self.installed()
        install.launcher_path().write_bytes(b"\xff\xfe not text")
        self.assertEqual(self.on_disk(), "outdated")
        install.launcher_path().unlink()
        self.assertEqual(self.on_disk(), "outdated")


@requires_unix("launchd")
class ReaderJobTest(Project):
    """The Telegram reader's launchd job: one per computer."""

    def plist_file(self):
        return self.home / "Library" / "LaunchAgents" / "com.product-backlog.factory.telegram.plist"

    def install_reader(self, run=None):
        return install.install_reader(run=run or fake_run(self.calls), home=self.home,
                                      backlog_path=self.path)

    def test_every_key_of_the_plist(self):
        job = install.reader_plist(self.path, script="/x/backlog.py", python="/usr/bin/python3")
        log = str(self.machine / "telegram.log")
        self.assertEqual(job, {
            "Label": "com.product-backlog.factory.telegram",
            "ProgramArguments": ["/usr/bin/python3", str(self.machine / "telegram-v1.py"),
                                 str(self.path), "/x/backlog.py"],
            "KeepAlive": True,
            "ThrottleInterval": 30,
            "RunAtLoad": True,
            "ProcessType": "Background",
            "StandardOutPath": log,
            "StandardErrorPath": log,
            "EnvironmentVariables": install.job_env(),
        })
        self.assertNotIn("ANTHROPIC_API_KEY", job["EnvironmentVariables"])
        plistlib.dumps(job)

    def test_the_defaults_point_at_this_checkout(self):
        job = install.reader_plist(self.path)
        self.assertEqual(os.path.realpath(job["ProgramArguments"][0]),
                         os.path.realpath(sys.executable))
        self.assertEqual(job["ProgramArguments"][3], str(SCRIPTS.resolve() / "backlog.py"))

    def test_install_refuses_while_no_bot_is_set_up(self):
        with self.assertRaises(core.BacklogError) as cm:
            self.install_reader()
        self.assertIn("no Telegram bot is set up", str(cm.exception))
        self.assertIn("setup", str(cm.exception))
        self.assertEqual(self.calls, [])
        self.assertFalse(self.plist_file().exists())

    def test_install_writes_the_launcher_and_the_plist_and_loads_it(self):
        telegram.save_secret(SECRET)
        target = self.install_reader()
        self.assertEqual(target, self.plist_file())
        launcher = self.machine / "telegram-v1.py"
        self.assertEqual(launcher.read_text(encoding="utf-8"), install.READER_LAUNCHER_SOURCE)
        self.assertEqual(stat.S_IMODE(launcher.stat().st_mode), 0o644)
        job = plistlib.loads(target.read_bytes())
        self.assertEqual(job["ProgramArguments"][1:], [str(launcher), str(self.path),
                                                       str(SCRIPTS.resolve() / "backlog.py")])
        domain = f"gui/{os.getuid()}"
        self.assertEqual(self.calls, [
            ["launchctl", "bootout", f"{domain}/com.product-backlog.factory.telegram"],
            ["launchctl", "bootstrap", domain, str(target)]])
        self.assertFalse((self.machine / "tick-v1.py").exists())     # not the tick's

    def test_installing_again_replaces_a_loaded_job(self):
        telegram.save_secret(SECRET)
        self.install_reader()
        self.calls.clear()
        self.install_reader()
        self.assertEqual([c[1] for c in self.calls], ["bootout", "bootstrap"])

    def test_a_job_that_will_not_load_is_an_error(self):
        telegram.save_secret(SECRET)
        with self.assertRaises(core.BacklogError) as cm:
            self.install_reader(run=fake_run(self.calls, fail=("bootstrap",)))
        self.assertIn("launchctl could not load the reader job", str(cm.exception))

    def test_uninstall_removes_the_plist_and_keeps_the_launcher_and_the_secret(self):
        telegram.save_secret(SECRET)
        self.install_reader()
        self.calls.clear()
        self.assertTrue(install.uninstall_reader(run=fake_run(self.calls), home=self.home))
        self.assertEqual(self.calls, [["launchctl", "bootout",
                                       f"gui/{os.getuid()}/com.product-backlog.factory.telegram"]])
        self.assertFalse(self.plist_file().exists())
        self.assertTrue((self.machine / "telegram-v1.py").exists())
        self.assertIsNotNone(telegram.load_secret())
        self.assertFalse(install.uninstall_reader(run=fake_run([]), home=self.home))

    def test_neither_touches_a_tick_job(self):
        telegram.save_secret(SECRET)
        tick_plist = install.install(self.path, run=fake_run([]), home=self.home)
        self.install_reader()
        install.uninstall_reader(run=fake_run(self.calls), home=self.home)
        self.assertTrue(tick_plist.exists())
        self.assertTrue(install.launcher_path().exists())
        self.assertFalse(any(install.label(self.path) in " ".join(c) for c in self.calls))

    def test_the_backlog_need_not_exist(self):
        telegram.save_secret(SECRET)
        gone = self.root.parent / "gone" / "docs" / "backlog" / "product-backlog.json"
        install.install_reader(run=fake_run(self.calls), home=self.home, backlog_path=gone)
        self.assertFalse(gone.parent.exists())

    def reader(self, text):
        return install.reader_status(run=fake_run([], printed=text), home=self.home)

    def test_reader_status_reads_the_jobs_state(self):
        telegram.save_secret(SECRET)
        self.install_reader()
        log = self.machine / "telegram.log"
        self.assertEqual(self.reader(printed("running", "(never exited)")), "loaded")
        self.assertEqual(self.reader(printed("running", "0")), "loaded")
        self.assertEqual(self.reader(printed("not running", "1")),
                         f"keeps ending (state not running, last exit code 1); see {log}")
        self.assertEqual(self.reader(printed("not running", "(never exited)")), "loaded")
        self.assertEqual(self.reader(printed("running", "78")),
                         f"running; its last run ended with exit code 78; see {log}")
        for odd in ("", "garbage", "\tstate = \n\tlast exit code = soon\n", "\x00" * 5,
                    "\tlast exit code = 1\n", "\tstate = spawn scheduled\n"
                    "\tlast terminating signal = something odd\n"):
            with self.subTest(odd=odd):
                self.assertEqual(self.reader(odd), "loaded")

    def check(self, text):
        return install.reader_check(run=fake_run([], printed=text), home=self.home)

    def test_every_state_and_ending_is_judged(self):
        telegram.save_secret(SECRET)
        self.install_reader()
        for state in STATES:
            for ending, lines in ENDINGS.items():
                with self.subTest(state=state, ending=ending):
                    level, text = self.check(printed(state, **lines))
                    self.assertEqual(level, expected_level(state, ending), text)
                    if level == "ok":
                        self.assertEqual(text, "loaded")

    def test_the_three_endings_the_review_found_are_problems(self):
        telegram.save_secret(SECRET)
        self.install_reader()
        log = self.machine / "telegram.log"
        self.assertEqual(self.check(printed("spawn scheduled", "1")), (
            "problem", f"keeps ending (state spawn scheduled, last exit code 1); see {log}"))
        self.assertEqual(self.check(printed("spawn scheduled", signal="Killed: 9")), (
            "problem", f"keeps ending (state spawn scheduled, last terminating signal "
                       f"Killed: 9); see {log}"))
        self.assertEqual(self.check(printed("running", signal="Segmentation fault: 11")), (
            "note", f"running; its last run ended with signal Segmentation fault: 11; see {log}"))
        self.assertEqual(self.check(printed("languishing")), (
            "problem", f"keeps ending (state languishing); see {log}"))

    def test_reader_check_levels_outside_launchctl(self):
        self.assertEqual(self.check(""), ("absent", "not installed"))
        telegram.save_secret(SECRET)
        self.install_reader()
        self.assertEqual(install.reader_check(run=fake_run([], fail=("print",)), home=self.home),
                         ("problem", "installed but not loaded"))
        (self.machine / "telegram-v1.py").unlink()
        self.assertEqual(self.check("")[0], "problem")

    def test_uninstall_forgets_the_readers_error(self):
        telegram.save_secret(SECRET)
        self.install_reader()
        telegram.update_reader_state(lambda state: state.update(
            readerError={"kind": "unauthorized", "at": "2026-12-19T09:00:00Z"}))
        install.uninstall_reader(run=fake_run([]), home=self.home)
        self.assertIsNone(telegram.load_reader_state()["readerError"])

    def test_reader_status_checks_the_interpreter_and_the_launcher(self):
        telegram.save_secret(SECRET)
        target = self.install_reader()
        job = plistlib.loads(target.read_bytes())
        job["ProgramArguments"][0] = str(self.root / "gone" / "python3")
        target.write_bytes(plistlib.dumps(job))
        self.assertEqual(self.reader(""), f"installed, but its Python ({self.root / 'gone' / 'python3'}) "
                                          f"no longer exists or cannot be run")
        plain = self.root / "python3"
        plain.write_text("")
        os.chmod(plain, 0o644)
        job["ProgramArguments"][0] = str(plain)
        target.write_bytes(plistlib.dumps(job))
        self.assertIn("cannot be run", self.reader(""))

    def test_reader_status(self):
        self.assertEqual(install.reader_status(run=fake_run(self.calls), home=self.home),
                         "not installed")
        self.assertEqual(self.calls, [])                 # launchctl is not asked
        telegram.save_secret(SECRET)
        self.install_reader()
        self.assertEqual(install.reader_status(run=fake_run(self.calls), home=self.home),
                         "loaded")
        self.assertEqual(self.calls[-1][:2], ["launchctl", "print"])
        self.assertEqual(install.reader_status(run=fake_run([], fail=("print",)), home=self.home),
                         "installed but not loaded")
        (self.machine / "telegram-v1.py").unlink()
        self.assertEqual(install.reader_status(run=fake_run([]), home=self.home),
                         "installed, but its launcher file is missing or out of date")
        self.plist_file().write_text("not a plist")
        self.assertEqual(install.reader_status(run=fake_run([]), home=self.home),
                         "installed, but its plist cannot be read")


@requires_unix("launchd")
class NoRealLaunchctlTest(Project):
    """In a test process (BACKLOG_FACTORY_NO_REAL_RUNS set), the default
    `run` never reaches launchctl and no job file is written or removed:
    a naive test must not unload the maintainer's live jobs. A fake
    launchctl first on PATH records any call that gets through."""

    def setUp(self):
        super().setUp()
        self.assertTrue(os.environ.get(store.NO_REAL_RUNS_ENV))
        bin_dir = Path(self._dir.name).resolve() / "bin"
        bin_dir.mkdir()
        self.called = Path(self._dir.name).resolve() / "launchctl-called"
        fake = bin_dir / "launchctl"
        fake.write_text(f"#!/bin/sh\necho \"$@\" >> '{self.called}'\n")
        fake.chmod(0o755)
        self._path_before = os.environ.get("PATH", "")
        os.environ["PATH"] = f"{bin_dir}{os.pathsep}{self._path_before}"
        telegram.save_secret({"version": 1, "token": "123:abc", "senderId": 1, "chatId": 1,
                              "botUsername": "b", "api": "http://127.0.0.1:9"})
        # Files a call that got through would remove: they must stay.
        agents = self.home / "Library" / "LaunchAgents"
        agents.mkdir(parents=True)
        self.reader_plist = agents / (install.READER_LABEL + ".plist")
        self.reader_plist.write_bytes(plistlib.dumps(install.reader_plist(self.path)))
        self.job_plist = install.plist_path(self.path, self.home)
        self.job_plist.write_bytes(plistlib.dumps(install.plist(self.path)))

    def tearDown(self):
        os.environ["PATH"] = self._path_before
        super().tearDown()

    def files(self):
        found = sorted(str(p) for p in Path(self._dir.name).resolve().rglob("*")
                       if p.is_file() and p != self.called)
        return found, {f: Path(f).read_bytes() for f in found}

    def test_the_default_run_is_refused_before_any_file_or_launchctl(self):
        calls = {
            "install_reader": lambda: install.install_reader(home=self.home,
                                                             backlog_path=self.path),
            "uninstall_reader": lambda: install.uninstall_reader(home=self.home),
            "install": lambda: install.install(self.path, home=self.home),
            "uninstall": lambda: install.uninstall(self.path, home=self.home),
            "reader_check": lambda: install.reader_check(home=self.home),
            "reader_status": lambda: install.reader_status(home=self.home),
        }
        for name, call in calls.items():
            with self.subTest(name):
                before = self.files()
                with self.assertRaises(RuntimeError) as caught:
                    call()
                self.assertIn(store.NO_REAL_RUNS_ENV, str(caught.exception))
                self.assertEqual(self.files(), before)
                self.assertFalse(self.called.exists())

    def test_the_cli_refuses_too(self):
        import subprocess as sp
        env = dict(os.environ, HOME=str(self.home))
        for argv in (["factory", "telegram", str(self.path), "uninstall"],
                     ["factory", "telegram", str(self.path), "install"],
                     ["factory", "launchd", str(self.path), "uninstall"],
                     ["factory", "launchd", str(self.path), "install"]):
            with self.subTest(argv=argv[1:4:2]):
                before = self.files()
                done = sp.run([sys.executable, str(SCRIPTS / "backlog.py")] + argv,
                              capture_output=True, text=True, env=env, timeout=60)
                self.assertNotEqual(done.returncode, 0)
                self.assertEqual(self.files(), before)
                self.assertFalse(self.called.exists())

    def as_own_home(self):
        """HOME and the password database both name the stand-in home, so
        to the guard it is the account's own folder; even a guard that
        failed would touch only the stand-in."""
        from types import SimpleNamespace
        stand_in = SimpleNamespace(pw_dir=str(self.home))
        return (mock.patch.dict(os.environ, {**home_env(self.home)}),
                mock.patch("pwd.getpwuid", return_value=stand_in))

    def test_a_fake_run_without_a_home_is_refused_in_the_own_home(self):
        calls = []
        run = fake_run(calls)
        cases = {
            "install_reader": lambda: install.install_reader(run=run, backlog_path=self.path),
            "uninstall_reader": lambda: install.uninstall_reader(run=run),
            "install": lambda: install.install(self.path, run=run),
            "uninstall": lambda: install.uninstall(self.path, run=run),
            "reader_check": lambda: install.reader_check(run=run),
            "reader_status": lambda: install.reader_status(run=run),
        }
        env, database = self.as_own_home()
        with env, database:
            self.assertEqual(Path.home(), self.home)
            for name, call in cases.items():
                with self.subTest(name):
                    before = self.files()
                    with self.assertRaises(RuntimeError) as caught:
                        call()
                    self.assertIn("own home folder", str(caught.exception))
                    self.assertEqual(self.files(), before)
                    self.assertEqual(calls, [])
            # The same home named explicitly is refused as well.
            with self.assertRaises(RuntimeError):
                install.uninstall_reader(run=run, home=self.home)
        self.assertTrue(self.reader_plist.exists())
        self.assertTrue(self.job_plist.exists())

    def test_the_guard_reads_the_password_database_not_home(self):
        # $HOME names the account's real folder; the explicit home is a
        # temporary one: allowed. Nothing is touched outside the temporary home.
        import pwd
        real = pwd.getpwuid(os.getuid()).pw_dir
        calls = []
        with mock.patch.dict(os.environ, {**home_env(self.home)}):
            self.assertFalse(install._real_home(self.home))
            self.assertTrue(install._real_home(real))
            install.uninstall_reader(run=fake_run(calls), home=self.home)
        self.assertEqual(calls[0][:2], ["launchctl", "bootout"])
        self.assertFalse(self.reader_plist.exists())
        with mock.patch("pwd.getpwuid", side_effect=KeyError("no entry")):
            self.assertTrue(install._real_home(self.home))      # fails closed

    def test_a_fake_run_and_home_are_refused_without_a_machine_folder(self):
        # A launcher is written into the machine folder: with no
        # BACKLOG_FACTORY_MACHINE_DIR that is the real one, so nothing runs.
        # ($HOME is the temporary home, so even a guard that failed would
        # write only there.)
        calls = []
        run = fake_run(calls)
        cases = {
            "install": lambda: install.install(self.path, run=run, home=self.home),
            "uninstall": lambda: install.uninstall(self.path, run=run, home=self.home),
            "uninstall_reader": lambda: install.uninstall_reader(run=run, home=self.home),
            "reader_check": lambda: install.reader_check(run=run, home=self.home),
            # The secret is not read outside a set machine folder, so this
            # one is refused for want of a bot, before the guard.
            "install_reader": lambda: install.install_reader(run=run, backlog_path=self.path,
                                                              home=self.home),
        }
        with mock.patch.dict(os.environ, {**home_env(self.home)}):
            os.environ.pop("BACKLOG_FACTORY_MACHINE_DIR")
            self.assertTrue(store.machine_escaped())
            self.assertEqual(store.machine_dir(),
                             self.home / ".claude" / "product-backlog-factory")
            for name, call in cases.items():
                with self.subTest(name):
                    before = self.files()
                    with self.assertRaises((RuntimeError, core.BacklogError)) as caught:
                        call()
                    self.assertIn("no Telegram bot" if name == "install_reader"
                                  else "BACKLOG_FACTORY_MACHINE_DIR", str(caught.exception))
                    self.assertEqual(self.files(), before)
                    self.assertEqual(calls, [])
        self.assertEqual(os.environ["BACKLOG_FACTORY_MACHINE_DIR"], str(self.machine))
        self.assertTrue(self.reader_plist.exists())
        self.assertTrue(self.job_plist.exists())

    def test_a_fake_run_still_works(self):
        calls = []
        install.uninstall_reader(run=fake_run(calls), home=self.home)
        self.assertEqual(calls[0][:2], ["launchctl", "bootout"])
        self.assertFalse(self.reader_plist.exists())


@requires_unix("launchd's words")
class JobStateTest(unittest.TestCase):
    def test_launchctls_words_are_one_line(self):
        state, code, signal, number = install._job_state(
            "\tstate = spawn\x1b[2Jscheduled\x07\u2028x\n"
            "\tlast terminating signal = Kill\x1b]0;t\x07ed: 9\n")
        for text in (state, signal):
            self.assertNotRegex(text, "[\x00-\x1f\x7f\u2028]")
        self.assertEqual(number, 9)


@requires_unix("the Mac's launcher")
class ReaderLauncherTrimTest(unittest.TestCase):
    """The reader's launcher trims telegram.log beside it before it execs,
    with the tick's limits, so a backlog.py that fails at import cannot grow
    it for ever."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.base = Path(self._dir.name).resolve()
        self.home = self.base / "home"
        self.home.mkdir()
        _, self.launcher = load_launcher(self.base, install.READER_LAUNCHER_SOURCE,
                                         "telegram-v1.py")
        self.broken = self.base / "broken" / "backlog.py"
        self.broken.parent.mkdir()
        self.broken.write_text("raise SystemExit(3)\n")
        self.log = self.base / "telegram.log"

    def tearDown(self):
        self._dir.cleanup()

    def launch(self):
        return subprocess.run([sys.executable, str(self.launcher), "/x/product-backlog.json",
                               str(self.broken)], capture_output=True, text=True,
                              env=dict(os.environ, HOME=str(self.home)))

    def test_a_log_over_the_limit_keeps_its_tail(self):
        self.log.write_bytes(b"a" * factory.LAUNCHD_LOG_MAX + b"z" * 10)
        self.assertEqual(self.launch().returncode, 3)
        data = self.log.read_bytes()
        self.assertEqual(len(data), factory.LAUNCHD_LOG_KEEP)
        self.assertTrue(data.endswith(b"z" * 10))

    def test_a_small_or_missing_log_is_left_alone(self):
        self.launch()
        self.assertFalse(self.log.exists())
        self.log.write_bytes(b"x" * 100)
        self.launch()
        self.assertEqual(self.log.read_bytes(), b"x" * 100)

    def test_the_ticks_launcher_text_is_still_the_pinned_one(self):
        self.assertEqual(hashlib.sha256(install.LAUNCHER_SOURCE.encode("utf-8")).hexdigest(),
                         LAUNCHER_SHA256)
        self.assertNotIn("telegram.log", install.LAUNCHER_SOURCE)


class TelegramDoctorTest(DoctorBase):
    def notify(self, mode):
        cfg = store.load_config(self.path)
        cfg["notify"]["telegram"] = mode
        store.save_config(self.path, cfg)

    def names(self, **kw):
        return list(self.doctor(**kw))

    def test_no_line_while_notify_is_off_and_no_bot_is_set_up(self):
        names = self.names()
        self.assertNotIn("telegram", names)
        self.assertNotIn("stop-everywhere", names)
        self.assertEqual(names[-1], "usage")

    def test_notify_on_without_a_bot_fails_after_usage(self):
        self.notify("on")
        names = self.names()
        self.assertEqual(names[-2:], ["usage", "telegram"])
        check = self.doctor()["telegram"]
        self.assertFalse(check["ok"])
        self.assertIn("no bot is set up", check["detail"])
        self.assertIn(f"factory telegram {self.path} setup", check["detail"])

    def test_a_bot_without_the_reader_job_is_ok_with_a_note(self):
        telegram.save_secret(SECRET)
        check = self.doctor()["telegram"]
        self.assertTrue(check["ok"], check)
        self.assertTrue(check["detail"].startswith("set up for @factory_test_bot; "), check)
        self.assertIn("each tick reads instead; answers can take up to 10 minutes",
                      check["detail"])
        self.assertIn("notify.telegram is off in this project", check["detail"])

    def test_a_bot_with_the_reader_job_loaded(self):
        telegram.save_secret(SECRET)
        self.notify("on")
        install.install_reader(run=fake_run([]), home=self.home, backlog_path=self.path)
        check = self.doctor()["telegram"]
        self.assertEqual(check, {"name": "telegram", "ok": True,
                                 "detail": "set up for @factory_test_bot; the reader job is loaded"})

    def test_the_note_follows_tick_minutes(self):
        telegram.save_secret(SECRET)
        cfg = store.load_config(self.path)
        cfg["tickMinutes"] = 5
        store.save_config(self.path, cfg)
        self.assertIn("up to 5 minutes", self.doctor()["telegram"]["detail"])

    @requires_unix("a file's mode")
    def test_a_secret_whose_mode_is_not_0600_fails(self):
        telegram.save_secret(SECRET)
        os.chmod(telegram.secret_path(), 0o644)
        check = self.doctor()["telegram"]
        self.assertFalse(check["ok"])
        self.assertIn("mode 644, not 600", check["detail"])

    def test_a_read_error_is_named(self):
        telegram.save_secret(SECRET)
        self.notify("on")
        state = store.load_state(self.path)
        state["notified"] = {"decisions": {}, "alerts": {}, "readError": "reading Telegram: conflict",
                             "error": "sending to Telegram: flood"}
        store.save_state(self.path, state)
        detail = self.doctor()["telegram"]["detail"]
        self.assertIn("last read error: reading Telegram: conflict", detail)
        self.assertIn("last send error: sending to Telegram: flood", detail)

    def test_the_token_is_never_in_a_line(self):
        telegram.save_secret(SECRET)
        self.notify("on")
        for check in install.doctor(self.path, run=fake_run([]), home=self.home,
                                    binary=str(self.claude), environ={}):
            self.assertNotIn(SECRET["token"], check["detail"])

    def test_the_stop_for_every_factory_fails_its_own_line_last(self):
        store.set_machine_stop("telegram", datetime(2026, 12, 19, 9, 0, tzinfo=timezone.utc))
        self.notify("on")
        names = self.names()
        self.assertEqual(names[-3:], ["usage", "telegram", "stop-everywhere"])
        check = self.doctor()["stop-everywhere"]
        self.assertFalse(check["ok"])
        self.assertIn("stopped by telegram", check["detail"])
        self.assertIn("2026-12-19T09:00:00Z", check["detail"])
        self.assertIn(f"factory resume {self.path}", check["detail"])

    @support.requires_unix("launchd's words")
    def test_a_reader_job_that_keeps_crashing_fails_while_notify_is_on(self):
        telegram.save_secret(SECRET)
        install.install_reader(run=fake_run([]), home=self.home, backlog_path=self.path)
        crashing = fake_run([], printed=printed("spawn scheduled", "1"))
        check = self.doctor(run=crashing)["telegram"]
        self.assertTrue(check["ok"], check)                    # notify is off: a note
        self.assertIn("the reader job keeps ending (state spawn scheduled, last exit code 1)",
                      check["detail"])
        self.notify("on")
        check = self.doctor(run=crashing)["telegram"]
        self.assertFalse(check["ok"])
        self.assertIn(str(self.machine / "telegram.log"), check["detail"])

    @support.requires_unix("launchd's words")
    def test_one_bad_run_of_a_running_job_is_a_note(self):
        telegram.save_secret(SECRET)
        self.notify("on")
        install.install_reader(run=fake_run([]), home=self.home, backlog_path=self.path)
        check = self.doctor(run=fake_run([], printed=printed("running", "1")))["telegram"]
        self.assertTrue(check["ok"], check)
        self.assertIn("the reader job is running; its last run ended with exit code 1",
                      check["detail"])

    def test_a_readers_error_is_ignored_while_no_reader_job_is_installed(self):
        telegram.save_secret(SECRET)
        self.notify("on")
        telegram.update_reader_state(lambda state: state.update(
            readerError={"kind": "unauthorized", "at": "2026-12-19T09:00:00Z"}))
        check = self.doctor()["telegram"]
        self.assertTrue(check["ok"], check)
        self.assertNotIn("the reader's reads fail", check["detail"])

    def test_an_unauthorized_reader_fails_and_other_errors_are_notes(self):
        telegram.save_secret(SECRET)
        self.notify("on")
        install.install_reader(run=fake_run([]), home=self.home, backlog_path=self.path)
        telegram.update_reader_state(lambda state: state.update(
            readerError={"kind": "network", "at": "2026-12-19T09:00:00Z"}))
        check = self.doctor()["telegram"]
        self.assertTrue(check["ok"], check)
        self.assertIn("the reader's reads fail: network since 2026-12-19T09:00:00Z",
                      check["detail"])
        telegram.update_reader_state(lambda state: state.update(
            readerError={"kind": "unauthorized", "at": "2026-12-19T09:00:00Z"}))
        self.assertFalse(self.doctor()["telegram"]["ok"])
        telegram.update_reader_state(lambda state: state.update(readerError=None))
        self.assertTrue(self.doctor()["telegram"]["ok"])
        for key, text in (("error", "sending to Telegram: unauthorized"),
                          ("error", "sending to Telegram: 401 Unauthorized"),
                          ("readError", "reading Telegram: unauthorized")):
            with self.subTest(key=key):
                state = store.load_state(self.path)
                state["notified"] = {"decisions": {}, "alerts": {}, key: text}
                store.save_state(self.path, state)
                self.assertFalse(self.doctor()["telegram"]["ok"])

    def test_a_blocked_bot_is_named_by_telegrams_own_words(self):
        telegram.save_secret(SECRET)
        self.notify("on")
        state = store.load_state(self.path)
        state["notified"] = {"decisions": {}, "alerts": {},
                             "error": "sending to Telegram: 403 Forbidden: bot was blocked "
                                      "by the user"}
        store.save_state(self.path, state)
        check = self.doctor()["telegram"]
        self.assertIn("last send error: sending to Telegram: 403 Forbidden: bot was blocked "
                      "by the user", check["detail"])

    def silence(self, read_at, installed, ticked=True):
        telegram.save_secret(SECRET)
        self.notify("on")
        if installed:
            install.install_reader(run=fake_run([]), home=self.home, backlog_path=self.path)
        state = store.load_state(self.path)
        state["lastTick"] = store.iso(QUIET_NOW) if ticked else None
        store.save_state(self.path, state)
        telegram.update_reader_state(lambda s: s.update(
            readAt=None if read_at is None else store.iso(read_at)))
        with mock.patch.object(store, "now_utc", return_value=QUIET_NOW):
            return self.doctor()["telegram"]

    def test_a_silent_reader_job_fails_after_fifteen_minutes(self):
        check = self.silence(QUIET_NOW - timedelta(minutes=14), installed=True)
        self.assertTrue(check["ok"], check)
        self.assertNotIn("no read", check["detail"])
        check = self.silence(QUIET_NOW - timedelta(minutes=20), installed=True)
        self.assertFalse(check["ok"])
        self.assertIn("no read for 20 minutes", check["detail"])

    def test_with_no_reader_job_a_silence_of_three_ticks_is_a_note(self):
        cfg = store.load_config(self.path)
        cfg["tickMinutes"] = 10
        store.save_config(self.path, cfg)
        check = self.silence(QUIET_NOW - timedelta(minutes=25), installed=False)
        self.assertNotIn("no read", check["detail"])
        check = self.silence(QUIET_NOW - timedelta(minutes=31), installed=False)
        self.assertTrue(check["ok"], check)
        self.assertIn("no read for 31 minutes", check["detail"])

    def test_no_read_yet_once_the_project_ticked(self):
        check = self.silence(None, installed=True)
        self.assertFalse(check["ok"])
        self.assertIn("no read yet", check["detail"])
        check = self.silence(None, installed=True, ticked=False)
        self.assertNotIn("no read", check["detail"])

    def test_refused_sends_are_counted(self):
        telegram.save_secret(SECRET)
        self.notify("on")
        state = store.load_state(self.path)
        state["notified"] = {"decisions": {}, "alerts": {},
                             "refused": {"BL-001:Q1": "x", "BL-002:Q1": "y"}}
        store.save_state(self.path, state)
        self.assertIn("2 sends refused by Telegram", self.doctor()["telegram"]["detail"])

    def test_text_from_files_is_one_line(self):
        telegram.save_secret(dict(SECRET, botUsername="evil\x1b[2Jbot"))
        self.notify("on")
        state = store.load_state(self.path)
        state["notified"] = {"decisions": {}, "alerts": {},
                             "readError": "reading Telegram: x\x1b]0;t\x07"}
        store.save_state(self.path, state)
        machine.machine_dir().mkdir(parents=True, exist_ok=True)
        (machine.machine_dir() / "stop").write_text(
            json.dumps({"at": "2026\x1b[1m", "by": "tele\ngram\x1b[31m"}))
        checks = self.doctor()
        for name in ("telegram", "stop-everywhere"):
            self.assertNotRegex(checks[name]["detail"], "[\x00-\x1f\x7f]")

    def test_the_stop_line_without_the_telegram_line(self):
        store.set_machine_stop("cli")
        self.assertEqual(self.names()[-2:], ["usage", "stop-everywhere"])


class ApiKeyCheckTest(DoctorBase):
    def put(self, where, data, raw=None):
        folder = {"home": self.home / ".claude", "project": self.root / ".claude"}[where[0]]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / where[1]).write_text(raw if raw is not None else json.dumps(data))
        return folder / where[1]

    def test_each_key_in_each_file_fails_the_check_and_names_the_file(self):
        places = (("home", "settings.json"), ("project", "settings.json"),
                  ("project", "settings.local.json"))
        for where in places:
            for data in ({"env": {"ANTHROPIC_API_KEY": "k"}},
                         {"env": {"ANTHROPIC_AUTH_TOKEN": "t"}},
                         {"apiKeyHelper": "/bin/helper"}):
                with self.subTest(where=where, data=data):
                    file = self.put(where, data)
                    check = self.doctor()["api-key"]
                    self.assertFalse(check["ok"], check)
                    key = next(iter(data["env"])) if "env" in data else "apiKeyHelper"
                    why = ("a factory run would be billed to it" if where == places[1] else
                           "a factory run should not load this file, but remove the doubt")
                    self.assertEqual(check["detail"], f"{file}: {key} is set; {why}")
                    file.unlink()

    def test_a_project_setting_that_moves_billing_elsewhere_fails(self):
        for key in ("CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX",
                    "CLAUDE_CODE_USE_FOUNDRY", "ANTHROPIC_BASE_URL"):
            with self.subTest(key=key):
                file = self.put(("project", "settings.json"), {"env": {key: "1"}})
                check = self.doctor()["api-key"]
                self.assertFalse(check["ok"])
                self.assertEqual(check["detail"],
                                 f"{file}: {key} is set; a factory run would not use the "
                                 "subscription")
                file.unlink()

    def test_several_problems_are_joined(self):
        one = self.put(("home", "settings.json"), {"apiKeyHelper": "x"})
        two = self.put(("project", "settings.local.json"),
                       {"env": {"ANTHROPIC_API_KEY": "k"}})
        detail = self.doctor()["api-key"]["detail"]
        self.assertIn(f"{one}: apiKeyHelper is set", detail)
        self.assertIn(f"{two}: ANTHROPIC_API_KEY is set", detail)
        self.assertIn("; ", detail)

    def test_a_damaged_or_odd_settings_file_is_skipped(self):
        self.put(("home", "settings.json"), None, raw="{not json")
        self.put(("project", "settings.json"), None, raw="[1, 2]")
        self.put(("project", "settings.local.json"), {"env": "nope", "apiKeyHelper": 5})
        self.assertTrue(self.doctor()["api-key"]["ok"])

    def test_a_key_only_in_the_shell_stays_ok(self):
        check = self.doctor(environ={"ANTHROPIC_API_KEY": "k"})["api-key"]
        self.assertTrue(check["ok"])


class ProbeRecordingTest(DoctorBase):
    def answering(self, reply="OK", error=None, meter=None, usage=None):
        def runner(spec, on_start=None, on_heartbeat=None):
            done = {"exitCode": 0, "timedOut": False, "durationMs": 1, "error": error,
                    "stderr": "", "meter": meter, "firstMeter": None,
                    "result": None if error else {"result": reply, "modelUsage": usage,
                                                  "credential_expires_at": "2027-01-08T12:00:00Z"}}
            return done
        return runner

    METER = {"rateLimitType": "five_hour", "utilization": 0.25, "status": "allowed",
             "overageStatus": "rejected"}

    def test_a_passing_probe_is_recorded(self):
        checks = self.doctor(probe=True, runner=self.answering(meter=self.METER))
        self.assertTrue(checks["login"]["ok"], checks["login"])
        state = store.load_state(self.path)
        self.assertTrue(state["probe"]["ok"])
        self.assertEqual(state["probe"]["credentialExpiresAt"], "2027-01-08T12:00:00Z")
        self.assertEqual(state["lastProbeDay"], store.iso(datetime.now(timezone.utc))[:10])
        self.assertIn("five_hour", machine.read_meter()["windows"])
        later = self.doctor()
        self.assertTrue(later["login"]["ok"])
        self.assertIn("login valid until 2027-01-08", later["login"]["detail"])
        self.assertIn("five_hour 25%", later["usage"]["detail"])

    def test_a_passing_probe_clears_a_login_hold(self):
        state = store.load_state(self.path)
        state["hold"] = {"kind": "login", "since": "2026-12-16T00:00:00Z", "detail": "x",
                         "until": None, "nextProbeAt": "2026-12-16T01:00:00Z", "tries": 2}
        store.save_state(self.path, state)
        self.doctor(probe=True, runner=self.answering())
        self.assertIsNone(store.load_state(self.path)["hold"])

    def test_a_held_tick_lock_means_not_recorded_and_state_untouched(self):
        before = store.load_state(self.path)
        with store.tick_lock(self.path) as held:
            self.assertTrue(held)
            checks = self.doctor(probe=True, runner=self.answering(meter=self.METER))
        self.assertTrue(checks["login"]["ok"])
        self.assertTrue(checks["login"]["detail"].endswith(
            " (state not recorded: a tick is running)"), checks["login"]["detail"])
        self.assertEqual(store.load_state(self.path), before)
        # The meter is an account fact: it needs only the machine's queue lock.
        self.assertIn("five_hour", machine.read_meter()["windows"])

    def test_a_state_that_cannot_be_saved_ends_in_a_note_not_a_traceback(self):
        with mock.patch.object(store, "save_state", side_effect=OSError("disk full")):
            check = self.doctor(probe=True, runner=self.answering())["login"]
        self.assertTrue(check["ok"])
        self.assertTrue(check["detail"].endswith(" (not recorded: disk full)"), check["detail"])

    def test_a_passing_probe_on_another_model_leaves_a_hold_on_an_items_model(self):
        state = store.load_state(self.path)
        state["hold"] = {"kind": "service", "since": "2026-12-16T00:00:00Z", "detail": "x",
                         "until": None, "nextProbeAt": "2026-12-16T01:00:00Z", "tries": 2,
                         "model": "opus"}
        store.save_state(self.path, state)
        specs = []

        def runner(spec, on_start=None, on_heartbeat=None):
            specs.append(spec)
            return self.answering()(spec)
        check = self.doctor(probe=True, runner=runner)["login"]
        self.assertEqual(specs[0]["model"], "haiku")         # the doctor's probe: configured
        self.assertEqual(store.load_state(self.path)["hold"]["kind"], "service")
        self.assertFalse(check["ok"])

    def test_the_login_check_names_the_holds_model_and_how_it_ends(self):
        state = store.load_state(self.path)
        state["hold"] = {"kind": "login", "since": "2026-12-16T00:00:00Z", "detail": "x",
                         "until": None, "nextProbeAt": "2026-12-16T01:00:00Z", "tries": 2,
                         "model": "claude-fable-5-2"}
        store.save_state(self.path, state)
        check = self.doctor()["login"]
        self.assertFalse(check["ok"])
        self.assertTrue(check["detail"].startswith(
            "The factory has paused itself because it could not use its Claude login (x). "),
            check["detail"])
        self.assertIn("It tries again by itself after 2026-12-16 01:00 UTC. It happened with the "
                      "model claude-fable-5-2. To try again now, run factory resume.",
                      check["detail"])

    def test_a_failing_probe_keeps_the_holds_model(self):
        # The scenario of exp_doctor.py: an opus hold, and the doctor's probe on
        # the configured model times out (another kind).
        state = store.load_state(self.path)
        state["hold"] = {"kind": "service", "since": "2026-12-16T00:00:00Z", "detail": "x",
                         "until": None, "nextProbeAt": "2026-12-16T01:00:00Z", "tries": 1,
                         "model": "opus", "item": "BL-001", "stage": "groom"}
        store.save_state(self.path, state)

        def runner(spec, on_start=None, on_heartbeat=None):
            return {"exitCode": None, "timedOut": True, "durationMs": 1,
                    "error": "timed out after 120s", "stderr": "", "result": None,
                    "meter": None, "firstMeter": None}
        self.doctor(probe=True, runner=runner)
        hold = store.load_state(self.path)["hold"]
        self.assertEqual((hold["kind"], hold["model"], hold["item"]), ("login", "opus", "BL-001"))

    def test_a_damaged_state_is_set_aside_not_overwritten(self):
        store.ensure_dir(self.path)
        store.state_path(self.path).write_text("{not json")
        check = self.doctor(probe=True, runner=self.answering())["login"]
        self.assertTrue(check["ok"], check)
        aside = list(store.state_path(self.path).parent.glob("state.json.*.bad"))
        self.assertEqual(len(aside), 1)
        self.assertEqual(aside[0].read_text(), "{not json")
        self.assertTrue(store.load_state(self.path)["probe"]["ok"])
        self.assertNotIn(store.RESET_NOTE, json.loads(store.state_path(self.path).read_text()))
        reset = [e for e in events.recent(self.path, 10) if e["type"] == "state-reset"]
        self.assertEqual([e["file"] for e in reset], [aside[0].name])

    def test_a_state_that_cannot_be_read_is_not_recorded_and_says_so(self):
        store.ensure_dir(self.path)
        store.state_path(self.path).mkdir()                 # read_bytes raises IsADirectoryError
        check = self.doctor(probe=True, runner=self.answering())["login"]
        self.assertIn(" (not recorded: could not read the factory state: ", check["detail"])
        self.assertTrue(store.state_path(self.path).is_dir())

    def test_an_event_log_that_fails_still_records_the_meter_and_the_state(self):
        real = events.append

        def append(path, type_, now=None, **fields):
            if type_ == "run-finished":
                raise OSError("disk full")
            return real(path, type_, now=now, **fields)

        with mock.patch.object(events, "append", append):
            check = self.doctor(probe=True, runner=self.answering(meter=self.METER))["login"]
        self.assertTrue(check["ok"], check)
        self.assertTrue(check["detail"].endswith(" (not in the ledger: disk full)"),
                        check["detail"])
        self.assertTrue(store.load_state(self.path)["probe"]["ok"])
        self.assertIn("five_hour", machine.read_meter()["windows"])

    def test_the_doctors_probe_is_in_the_ledger(self):
        self.doctor(probe=True, runner=self.answering(usage={"claude-haiku-5-5": {
            "costUSD": 0.02}}))
        finished = [e for e in events.recent(self.path, 10) if e["type"] == "run-finished"]
        self.assertEqual(len(finished), 1)
        self.assertEqual((finished[0]["stage"], finished[0]["by"], finished[0]["model"],
                          finished[0]["outcome"]), ("probe", "doctor", "haiku", "ok"))
        self.assertEqual(finished[0]["usage"]["claude-haiku-5-5"]["costUSD"], 0.02)

    @support.requires_unix("a task gets the account's environment on Windows")
    def test_the_probe_runs_with_the_jobs_environment(self):
        specs = []

        def runner(spec, on_start=None, on_heartbeat=None):
            specs.append(spec)
            return self.answering()(spec)
        shell = {"HOME": "/elsewhere", "PATH": "/my/bin", "USER": "me", "LOGNAME": "me",
                 "CLAUDE_CODE_OAUTH_TOKEN": "t", "CLAUDE_CONFIG_DIR": "/c"}
        self.doctor(probe=True, runner=runner, environ=shell)
        job = install.plist(self.path, claude=str(self.claude))["EnvironmentVariables"]
        self.assertEqual(specs[0]["env"], dict(job, USER="me", LOGNAME="me"))
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", specs[0]["env"])
        self.assertNotIn("CLAUDE_CONFIG_DIR", specs[0]["env"])

    def test_a_reply_that_is_not_ok_still_passes(self):
        check = self.doctor(probe=True, runner=self.answering("no thanks"))["login"]
        self.assertTrue(check["ok"], check)
        self.assertTrue(store.load_state(self.path)["probe"]["ok"])

    def test_a_failed_probe_is_recorded_as_failed_and_holds(self):
        check = self.doctor(probe=True, runner=self.answering(
            error="run failed: authentication_error"))["login"]
        self.assertFalse(check["ok"])
        self.assertIn("authentication_error", check["detail"])
        state = store.load_state(self.path)
        self.assertFalse(state["probe"]["ok"])
        self.assertEqual(state["hold"]["kind"], "login")

    def test_the_measured_failures_set_the_same_holds_as_a_ticks_probe(self):
        # Synthetic, from the front-half spec's facts table (Claude Code 2.1.327).
        base = {"exitCode": 1, "timedOut": False, "durationMs": 1, "error": "run failed: exit 1",
                "stderr": "", "meter": None, "firstMeter": None, "apiRetries": 0,
                "apiRetryStatus": None}
        cases = {
            "login": dict(base, assistantError="authentication_failed", result={
                "type": "result", "subtype": "success", "is_error": True,
                "api_error_status": None, "result": "Not logged in · Please run /login"}),
            "model": dict(base, assistantError="model_not_found", result={
                "type": "result", "is_error": True, "api_error_status": 404,
                "api_error_type": "not_found_error",
                "result": "There's an issue with the selected model (haiku)."}),
            "service": dict(base, exitCode=-9, timedOut=True, error="timed out after 120s",
                            result=None, apiRetries=10, assistantError=None),
        }
        for kind, done in cases.items():
            with self.subTest(kind=kind):
                state = store.load_state(self.path)
                state["hold"] = None
                store.save_state(self.path, state)
                check = self.doctor(probe=True, runner=lambda spec, on_start=None,
                                    on_heartbeat=None, done=done: done)["login"]
                self.assertFalse(check["ok"])
                hold = store.load_state(self.path)["hold"]
                self.assertEqual(hold["kind"], kind)
        self.assertEqual(hold["detail"], "no result after 10 API retries, the last with no "
                                         "HTTP status (no network?)")
        state = store.load_state(self.path)
        state["hold"] = None
        store.save_state(self.path, state)
        self.doctor(probe=True, runner=lambda spec, on_start=None, on_heartbeat=None:
                    cases["model"])
        hold = store.load_state(self.path)["hold"]
        self.assertEqual((hold["detail"], hold["stage"]),
                         ("the probe's model haiku does not exist, or this account cannot use "
                          "it", None))
        self.assertIn("(haiku) cannot be used: the probe's model haiku does not exist, or this "
                      "account cannot use it. Choose another model in the settings, then run "
                      "factory resume.", self.doctor()["login"]["detail"])

    def test_a_config_that_cannot_be_loaded_skips_recording(self):
        store.ensure_dir(self.path)
        store.config_path(self.path).write_text("{not json")
        before = store.load_state(self.path)
        checks = self.doctor(probe=True, runner=self.answering())
        self.assertFalse(checks["config"]["ok"])
        self.assertEqual(store.load_state(self.path), before)


class StageChecksTest(DoctorBase):
    """The front half's lines: the stage modes, and two warnings. None of
    them starts a model: the fake run sees only `claude --version`."""

    def setUp(self):
        super().setUp()
        # The job's PATH is the claude folder plus the system folders; here
        # the system folders are one empty folder, so git is found only when
        # a test puts one beside the fake claude.
        self.empty = Path(self._dir.name).resolve() / "empty-bin"
        self.empty.mkdir()
        patcher = mock.patch.object(install, "_SYSTEM_PATH", (str(self.empty),))
        patcher.start()
        self.addCleanup(patcher.stop)

    def modes(self, **modes):
        cfg = store.load_config(self.path)
        for name, mode in modes.items():
            cfg["stages"][name]["mode"] = mode
        store.save_config(self.path, cfg)

    def git_beside_claude(self):
        git = self.root / "git"
        git.write_text("#!/bin/sh\n")
        git.chmod(0o755)

    def goals(self, text):
        import prioritize
        prioritize.write_goals(self.path, text)

    def test_one_line_names_each_stage_and_its_mode(self):
        check = self.doctor()["stages"]
        self.assertTrue(check["ok"])
        self.assertEqual(check["detail"],
                         "prioritize off, select off, groom off, triage off, questions off, "
                         "wireframe off, build off, merge off, weekly note off")
        # Builds may edit the instruction files: said beside build's mode,
        # and only then.
        cfg = store.load_config(self.path)
        cfg["stages"]["build"]["instructions"] = "edit"
        store.save_config(self.path, cfg)
        self.assertEqual(self.doctor()["stages"]["detail"],
                         "prioritize off, select off, groom off, triage off, questions off, "
                         "wireframe off, build off, instructions edit, merge off, "
                         "weekly note off")
        cfg["stages"]["build"]["instructions"] = "notes"
        store.save_config(self.path, cfg)
        self.modes(prioritize="report", select="on", groom="report", triage="report")
        self.git_beside_claude()
        self.goals("Grow the user base.")
        check = self.doctor()["stages"]
        self.assertTrue(check["ok"])
        self.assertEqual(check["detail"],
                         "prioritize report, select on, groom report, triage report, "
                         "questions off, wireframe off, build off, merge off, weekly note off")

    def test_a_mode_combination_that_waits_silently_is_noted_without_failing(self):
        self.git_beside_claude()
        self.modes(select="on")
        check = self.doctor()["stages"]
        self.assertTrue(check["ok"])
        self.assertEqual(check["detail"],
                         "prioritize off, select on, groom off, triage off, questions off, "
                         "wireframe off, build off, merge off, weekly note off; "
                         "note: selected items wait at groom while groom is off")
        for groom in ("report", "on"):
            with self.subTest(groom=groom):
                self.modes(select="on", groom=groom, triage="off")
                check = self.doctor()["stages"]
                self.assertTrue(check["ok"])
                self.assertEqual(check["detail"],
                                 f"prioritize off, select on, groom {groom}, triage off, "
                                 "questions off, wireframe off, build off, merge off, "
                                 "weekly note off; "
                                 "note: items groomed as stands or revise wait at triage "
                                 "while triage is off, with no review card")
        self.modes(select="off", groom="off", triage="report")
        self.assertNotIn("; note: ", self.doctor()["stages"]["detail"])

    def test_all_stages_off_warns_about_nothing(self):
        checks = self.doctor()            # no goals and no git: neither matters while off
        self.assertNotIn("goals", checks)
        self.assertNotIn("git", checks)

    def test_empty_goals_fail_while_prioritize_is_not_off(self):
        self.git_beside_claude()
        for mode in ("report", "on"):
            with self.subTest(mode=mode):
                self.modes(prioritize=mode)
                for text in ("", "   \n"):
                    self.goals(text)
                    check = self.doctor()["goals"]
                    self.assertFalse(check["ok"])
                    self.assertIn("outcome goals are empty", check["detail"])
                    self.assertIn(f"mode {mode}", check["detail"])
                    self.assertIn("outcome-goals.md", check["detail"])
        self.goals("Grow the user base.")
        self.assertNotIn("goals", self.doctor())
        self.goals("")
        self.modes(prioritize="off", select="on")
        self.assertNotIn("goals", self.doctor())

    @support.requires_unix("the job's own PATH")
    def test_git_missing_from_the_jobs_path_fails_while_a_stage_is_not_off(self):
        names = ("prioritize", "select", "groom", "triage", "questions")
        for name in names:
            with self.subTest(stage=name):
                self.modes(**{n: ("report" if n == name else "off") for n in names})
                self.goals("Grow the user base.")
                check = self.doctor()["git"]
                self.assertFalse(check["ok"])
                self.assertIn("git is not on the launchd job's PATH", check["detail"])
                self.assertIn(str(self.empty), check["detail"])
        self.git_beside_claude()
        self.assertNotIn("git", self.doctor())

    @support.requires_unix("the job's own PATH")
    def test_the_lines_come_after_config_and_start_no_model(self):
        self.modes(prioritize="on", groom="report")
        checks = self.doctor()
        self.assertEqual(list(checks), ["claude", "api-key", "config", "stages", "goals", "git",
                                        "launchd", "login", "usage"])
        self.assertEqual([c for c in self.calls if c[0] == str(self.claude)],
                         [[str(self.claude), "--version"]])

    def test_an_invalid_config_gives_no_stage_lines(self):
        store.ensure_dir(self.path)
        store.config_path(self.path).write_text("{not json")
        checks = self.doctor()
        self.assertFalse(checks["config"]["ok"])
        for name in ("stages", "goals", "git"):
            self.assertNotIn(name, checks)


class UsageCheckTest(DoctorBase):
    def write_meter(self, windows, overage):
        machine.update_meter(lambda m: (m["windows"].update(windows),
                                        m.__setitem__("overage", overage)))

    WINDOWS = {"five_hour": {"utilization": 0.42, "resetsAt": None, "status": "allowed",
                             "at": "2026-12-17T00:00:00Z"},
               "seven_day": {"utilization": 0.1, "resetsAt": None, "status": "allowed",
                             "at": "2026-12-17T00:00:00Z"}}

    def test_no_reading(self):
        check = self.doctor()["usage"]
        self.assertTrue(check["ok"])
        self.assertEqual(check["detail"], "no reading yet; the next probe takes one")

    def test_extra_usage_off(self):
        self.write_meter(self.WINDOWS, {"status": "rejected", "using": False,
                                        "at": "2026-12-17T00:00:00Z"})
        check = self.doctor()["usage"]
        self.assertTrue(check["ok"])
        self.assertEqual(check["detail"],
                         "five_hour 42%, seven_day 10%; extra usage is off")

    def test_extra_usage_on_is_a_failure(self):
        self.write_meter(self.WINDOWS, {"status": "allowed", "using": False,
                                        "at": "2026-12-17T00:00:00Z"})
        check = self.doctor()["usage"]
        self.assertFalse(check["ok"])
        self.assertEqual(check["detail"], "five_hour 42%, seven_day 10%; extra usage is ON: "
                         "switch it off in your Claude account")

    def test_no_overage_record_says_nothing_about_it(self):
        self.write_meter(self.WINDOWS, None)
        check = self.doctor()["usage"]
        self.assertTrue(check["ok"])
        self.assertEqual(check["detail"], "five_hour 42%, seven_day 10%")

    def test_an_unreported_extra_usage_status_says_nothing_about_it(self):
        self.write_meter(self.WINDOWS, {"status": None, "using": False,
                                        "at": "2026-12-17T00:00:00Z"})
        check = self.doctor()["usage"]
        self.assertTrue(check["ok"])
        self.assertEqual(check["detail"], "five_hour 42%, seven_day 10%")

    def test_a_passing_probe_without_a_reading_means_the_reserve_is_blind(self):
        for windows in ({}, self.WINDOWS):
            with self.subTest(windows=bool(windows)):
                self.write_meter(windows, None)
                state = store.load_state(self.path)
                state["probe"] = {"at": "2026-12-17T00:00:00Z", "ok": True, "error": None,
                                  "credentialExpiresAt": None, "meter": False}
                store.save_state(self.path, state)
                check = self.doctor()["usage"]
                self.assertFalse(check["ok"])
                self.assertTrue(check["detail"].startswith(
                    "the last probe returned no usage reading: the account reserve is not "
                    "being enforced"), check["detail"])
        state["probe"]["meter"] = True
        store.save_state(self.path, state)
        self.assertTrue(self.doctor()["usage"]["ok"])

    def test_a_usage_check_is_last_and_survives_a_bad_meter(self):
        machine.machine_dir().mkdir(parents=True, exist_ok=True)
        (machine.machine_dir() / "meter.json").write_text("{not json")
        checks = install.doctor(self.path, run=fake_run([]), home=self.home,
                                binary=str(self.claude), environ={})
        self.assertEqual(checks[-1]["name"], "usage")
        self.assertTrue(checks[-1]["ok"])



def name_of(argv) -> str:
    """The program an argument list starts, without Windows' ending."""
    name = os.path.basename(argv[0])
    return os.path.splitext(name)[0] if os.name == "nt" else name


class BuildRun:
    """A fake subprocess.run for the build's doctor lines: it answers
    claude --version, sandbox-exec, gh, git ls-remote and launchctl from
    its attributes and records every call with its keyword arguments. It
    starts nothing."""

    def __init__(self, claude):
        self.claude = str(claude)
        self.calls = []
        self.version = "2.1.358 (Claude Code)"
        self.sandbox = 0
        self.gh_auth = (0, "", "")
        self.gh_active = True            # False: a gh that does not know --active
        self.gh_plain = None             # what `gh auth status` without --active says
        self.gh_view = (0, '{"name":"repo"}', "")
        self.ls_remote = (0, "0" * 40 + "\trefs/heads/main\n", "")
        self.disabled = ""
        self.timeout = None              # a program name whose call times out

    def __call__(self, argv, **kwargs):
        argv = list(argv)
        self.calls.append((argv, kwargs))
        name = name_of(argv)
        if self.timeout == name:
            raise subprocess.TimeoutExpired(argv, kwargs.get("timeout"))
        if argv[0] == self.claude:
            return subprocess.CompletedProcess(argv, 0, self.version + "\n", "")
        if name == "sandbox-exec":
            return subprocess.CompletedProcess(argv, self.sandbox, b"",
                                               b"sandbox_apply: Operation not permitted\n"
                                               if self.sandbox else b"")
        if name == "gh" and argv[1:3] == ["auth", "status"]:
            if "--active" in argv and not self.gh_active:
                return subprocess.CompletedProcess(argv, 1, "", "unknown flag: --active\n\n"
                                                   "Usage:  gh auth status [flags]\n")
            code, out, err = (self.gh_plain if "--active" not in argv and self.gh_plain
                              else self.gh_auth)
            return subprocess.CompletedProcess(argv, code, out, err)
        if name == "gh":
            code, out, err = self.gh_view
            return subprocess.CompletedProcess(argv, code, out, err)
        if name == "git" and "ls-remote" in argv:
            code, out, err = self.ls_remote
            return subprocess.CompletedProcess(argv, code, out, err)
        if name == "launchctl" and argv[1] == "print-disabled":
            return subprocess.CompletedProcess(argv, 0, self.disabled, "")
        return subprocess.CompletedProcess(argv, 0, "", "")

    def argvs(self, name):
        return [argv for argv, _ in self.calls if name_of(argv) == name]


BUILD_LINES = ["sandbox", "editors", "gh", "remote", "verify", "main", "job", "workspace"]
if os.name == "nt":
    BUILD_LINES.remove("editors")       # nothing closes an editor's port there
# What the `job` line says of launchd's own setting.
KIND = "" if os.name == "nt" else "; ProcessType Standard"
# `gh auth status` of a gh with two accounts on github.com, the first active
# (the shape gh prints since accounts arrived; tokens masked as it masks them).
GH_TWO_ACCOUNTS = """github.com
  {first} github.com account octo (keyring)
  - Active account: true
  - Git operations protocol: https
  - Token: gho_************************************

  {second} github.com account old (keyring)
  - Active account: false
  - The token in keyring is invalid.
"""


@support.builds_here
class BuildDoctorTest(unittest.TestCase):
    """The eight lines a build needs. Every program goes through the fake
    run (BuildRun); git runs for real only in the temporary project."""

    def setUp(self):
        from support import fake_gh, git_project, temporary_work_dir
        self.project = git_project(self)
        self.root, self.path = self.project["root"], self.project["backlog"]
        self.work = Path(temporary_work_dir(self))
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        base = Path(os.path.realpath(self._dir.name))
        self.home = base / "home"
        self.claude = base / "bin" / "claude"
        self.claude.parent.mkdir()
        self.claude.write_text("")
        saved = os.environ.get("BACKLOG_FACTORY_MACHINE_DIR")
        os.environ["BACKLOG_FACTORY_MACHINE_DIR"] = str(base / "machine")
        self.addCleanup(lambda: os.environ.__setitem__("BACKLOG_FACTORY_MACHINE_DIR", saved)
                        if saved is not None else os.environ.pop("BACKLOG_FACTORY_MACHINE_DIR"))
        self.gh = fake_gh(self, "exit 0\n")
        self.run = BuildRun(self.claude)
        slug = mock.patch.object(install.fgit, "remote_slug", return_value="owner/repo")
        slug.start()
        self.addCleanup(slug.stop)
        self.configure(build="report", commands=[{"name": "tests", "run": "pbf-no-such-tool",
                                                  "timeoutSeconds": 60}])

    def configure(self, build=None, commands=None, sandbox=None, setup=None, sync=None):
        cfg = store.load_config(self.path)
        if build is not None:
            cfg["stages"]["build"]["mode"] = build
        if commands is not None:
            cfg["stages"]["verify"]["commands"] = commands
        if sandbox is not None:
            cfg["stages"]["verify"]["sandbox"] = sandbox
        if setup is not None:
            cfg["workspace"]["setup"] = setup
        if sync is not None:
            cfg["git"]["sync"] = sync
        store.save_config(self.path, cfg)

    def doctor(self, **kwargs):
        kwargs.setdefault("run", self.run)
        kwargs.setdefault("home", self.home)
        kwargs.setdefault("binary", str(self.claude))
        kwargs.setdefault("environ", {})
        return install.doctor(self.path, **kwargs)

    def line(self, name, **kwargs):
        checks = {c["name"]: c for c in self.doctor(**kwargs)}
        return checks[name]

    def assertNote(self, check):
        self.assertTrue(check["ok"], check)
        self.assertIs(check.get("note"), True, check)

    def assertPass(self, check):
        self.assertTrue(check["ok"], check)
        self.assertNotIn("note", check, check)

    def set_state(self, **values):
        state = store.load_state(self.path)
        state.update(values)
        store.save_state(self.path, state)

    def as_the_real_run(self):
        """doctor given subprocess.run itself (patched here, so the identity
        holds and nothing starts): gh and launchctl must be refused before
        they are asked; the rest is answered by the fake."""
        def guard(argv, **kwargs):
            if name_of(argv) in ("gh", "launchctl", "schtasks", "powershell"):
                raise AssertionError(f"{argv[0]} was started")
            return self.run(argv, **kwargs)

        with mock.patch.object(install.subprocess, "run", side_effect=guard):
            return {c["name"]: c for c in install.doctor(
                self.path, run=install.subprocess.run, home=self.home,
                binary=str(self.claude), environ={})}

    def orphan(self, item_id="BL-009"):
        folder = self.work / store.project_key(self.path) / item_id
        folder.mkdir(parents=True)
        return folder

    # ------------------------------------------------------ the lines ----

    def test_the_eight_lines_come_last_in_order(self):
        names = [c["name"] for c in self.doctor()]
        self.assertEqual(names[-len(BUILD_LINES):], BUILD_LINES)
        self.assertEqual(names.index("sandbox"), names.index("usage") + 1)

    def test_none_while_build_is_off_and_no_command_is_set(self):
        self.configure(build="off", commands=[])
        names = [c["name"] for c in self.doctor()]
        for name in BUILD_LINES:
            self.assertNotIn(name, names)
        self.assertEqual(self.run.argvs("gh") + self.run.argvs("sandbox-exec"), [])
        self.assertEqual([a for a in self.run.argvs("launchctl")], [])
        self.assertEqual([c for c in self.run.calls if "ls-remote" in c[0]], [])

    def test_only_workspace_while_build_is_off_and_a_folder_is_left_over(self):
        self.configure(build="off", commands=[])
        self.orphan()
        names = [c["name"] for c in self.doctor()]
        self.assertEqual([n for n in names if n in BUILD_LINES], ["workspace"])
        self.assertEqual(names[-1], "workspace")

    @requires_unix("what a sandbox would refuse")
    def test_while_build_is_off_a_set_command_shows_the_preflight_as_a_note(self):
        # Set-up reads this line to propose workspace.read before build is on.
        self.configure(build="off")
        said = 'pbf-tool on PATH (~/x/pbf-tool) is in a folder the sandbox closes: add "~/x"'
        with mock.patch.object(install.ws, "program_problem", return_value=said):
            checks = self.doctor()
        names = [c["name"] for c in checks]
        self.assertEqual([n for n in names if n in BUILD_LINES], ["verify"])
        check = {c["name"]: c for c in checks}["verify"]
        self.assertNote(check)
        self.assertIn("once build is on, it would refuse: " + said, check["detail"])
        self.assertEqual(check["detail"].count("the commands get the launchd job's PATH"), 1)
        self.configure(setup=[{"name": "install", "run": "true", "timeoutSeconds": 60}],
                       commands=[])
        check = self.line("verify")
        self.assertNote(check)
        self.assertEqual(check["detail"], "once build is on: no verification command is set "
                         "(stages.verify.commands): a build does not start without one")

    def test_a_note_never_fails_doctor(self):
        self.run.version = "2.1.400 (Claude Code)"
        checks = self.doctor()
        self.assertTrue(all(c["ok"] for c in checks if c["name"] in BUILD_LINES), checks)

    # --------------------------------------------------------- sandbox ----

    @requires_unix("sandbox-exec")
    def test_sandbox_passes_and_names_the_measured_cli(self):
        check = self.line("sandbox")
        self.assertPass(check)
        self.assertEqual(install.factory_build.MEASURED_CLI, "2.1.358")
        self.assertEqual(check["detail"], "sandbox-exec applies a profile; the build's sandbox "
                         "facts were measured on Claude Code 2.1.358")
        self.assertEqual(self.run.argvs("sandbox-exec"),
                         [["/usr/bin/sandbox-exec", "-p", "(version 1)(allow default)",
                           "/usr/bin/true"]])

    @requires_unix("sandbox-exec")
    def test_another_cli_version_is_a_note_to_measure_again(self):
        self.run.version = "2.1.400 (Claude Code)"
        check = self.line("sandbox")
        self.assertNote(check)
        self.assertEqual(check["detail"], "sandbox-exec applies a profile; Claude Code here "
                         "is 2.1.400; the sandbox facts were measured on 2.1.358: run the "
                         "measurement again (tests/fixtures/build_sandbox)")
        # The version doctor already read: no second --version call.
        self.assertEqual(len([a for a in self.run.argvs("claude") if a[-1] == "--version"]), 1)

    @requires_unix("sandbox-exec")
    def test_an_unreadable_version_is_a_note(self):
        self.run.version = "something else"
        check = self.line("sandbox")
        self.assertNote(check)
        self.assertIn("the version of Claude Code here could not be read; the sandbox facts "
                      "were measured on 2.1.358", check["detail"])

    @requires_unix("sandbox-exec")
    def test_no_sandbox_fails(self):
        self.run.sandbox = 71
        check = self.line("sandbox")
        self.assertFalse(check["ok"])
        self.assertEqual(check["detail"],
                         "sandbox-exec exited 71: sandbox_apply: Operation not permitted")

    def test_a_work_root_under_a_claude_folder_fails(self):
        under = Path(os.path.realpath(self._dir.name)) / ".claude" / "work"
        under.mkdir(parents=True)
        with mock.patch.dict(os.environ, {"BACKLOG_FACTORY_WORK_DIR": str(under)}):
            check = self.line("sandbox")
        self.assertFalse(check["ok"])
        self.assertIn("the work root is under a .claude folder, where Claude Code refuses a "
                      "build's writes", check["detail"])

    @unittest.skipUnless(os.name == "nt", "what the line says on Windows")
    def test_on_windows_the_line_says_what_a_build_can_reach(self):
        check = self.line("sandbox")
        self.assertNote(check)
        self.assertEqual(check["detail"],
                         "the Bash of Git for Windows is there; " + install.NO_SANDBOX)
        with mock.patch.object(install.compat, "git_bash", return_value=None):
            check = self.line("sandbox")
        self.assertFalse(check["ok"])
        self.assertIn(install.fexec.NO_BASH, check["detail"])

    @requires_unix("a folder's mode")
    def test_an_unusable_temporary_root_fails_the_sandbox_line(self):
        # The hand trial: a temporary root of mode 755 (or one someone else
        # made) passed sandbox, and workspace said it in a note only, while no
        # verification pass could run.
        tmp = os.environ[store.TMP_ENV]
        os.chmod(tmp, 0o755)
        self.addCleanup(os.chmod, tmp, 0o700)
        data = core.load(self.path)
        core.add_item(data, name="an item whose temporary folders are read")
        core.save(self.path, data)
        check = self.line("sandbox")
        self.assertFalse(check["ok"])
        self.assertEqual(check["detail"], "the temporary folders could not be read: refusing "
                         f"to use \u2026/{os.path.basename(tmp)}: it must be a folder (not a "
                         "link) owned by this user with mode 700")
        self.assertNotIn("temporary", self.line("workspace")["detail"])

    def test_a_work_root_inside_the_repository_fails(self):
        inside = self.root / "work"
        with mock.patch.dict(os.environ, {"BACKLOG_FACTORY_WORK_DIR": str(inside)}):
            check = self.line("sandbox")
        self.assertFalse(check["ok"])
        self.assertIn("the factory's work root is inside the project's repository",
                      check["detail"])

    # -------------------------------------------------------------- gh ----

    def test_gh_passes_logged_in_and_seeing_the_repository(self):
        check = self.line("gh")
        self.assertPass(check)
        self.assertEqual(check["detail"], "gh is logged in and sees owner/repo")
        auth, view = self.run.argvs("gh")
        self.assertEqual(auth, [self.gh, "auth", "status", "--active", "--hostname",
                                "github.com"])
        self.assertEqual(view, [self.gh, "repo", "view", "owner/repo", "--json", "name"])

    def test_gh_is_asked_the_way_the_factory_asks_it(self):
        # As factory_git.gh: its own session (no terminal to prompt on, as
        # under launchd), stdin closed, GH_PROMPT_DISABLED and NO_COLOR, in /.
        with mock.patch.dict(os.environ, {"SSH_AUTH_SOCK": "/x/agent", "GH_TOKEN": "t"}):
            self.line("gh")
        calls = [c for c in self.run.calls if name_of(c[0]) == "gh"]
        self.assertEqual(len(calls), 2)
        for _, kwargs in calls:
            self.assertIs(kwargs["start_new_session"], True)
            self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
            self.assertEqual(kwargs["env"], dict(install.job_env(str(self.claude)),
                                                 GH_PROMPT_DISABLED="1", NO_COLOR="1"))
            self.assertEqual(kwargs["cwd"], "/")
            self.assertEqual(kwargs["timeout"], install.GH_SECONDS)

    def test_a_stale_second_account_does_not_fail_the_line(self):
        # A gh that has no --active: the active account's block decides.
        self.run.gh_active = False
        self.run.gh_plain = (1, GH_TWO_ACCOUNTS.format(first="✓ Logged in to", second="X "
                                                       "Failed to log in to"), "")
        check = self.line("gh")
        self.assertPass(check)
        auth = [a for a in self.run.argvs("gh") if a[1:3] == ["auth", "status"]]
        self.assertEqual(auth, [[self.gh, "auth", "status", "--active", "--hostname",
                                 "github.com"],
                                [self.gh, "auth", "status", "--hostname", "github.com"]])

    def test_an_active_account_that_is_not_logged_in_fails(self):
        self.run.gh_active = False
        self.run.gh_plain = (1, "", GH_TWO_ACCOUNTS.format(first="X Failed to log in to",
                                                           second="✓ Logged in to"))
        check = self.line("gh")
        self.assertFalse(check["ok"])
        self.assertEqual(check["detail"], "gh is not logged in in the job's environment (gh "
                         "auth status: Failed to log in to github.com account octo (keyring))")

    def test_a_gh_of_one_account_is_judged_by_its_exit(self):
        self.run.gh_active = False
        self.run.gh_plain = (1, "", "github.com\n  X github.com: authentication failed\n")
        self.assertFalse(self.line("gh")["ok"])
        self.run.gh_plain = (0, "github.com\n  ✓ Logged in to github.com as octo\n", "")
        self.assertPass(self.line("gh"))

    def test_gh_not_on_the_jobs_path_fails(self):
        os.environ.pop("BACKLOG_FACTORY_GH_BINARY")
        empty = Path(os.path.realpath(self._dir.name)) / "empty"
        empty.mkdir()
        real = install.job_env
        with mock.patch.object(install, "job_env",
                               side_effect=lambda *a, **k: dict(real(*a, **k), PATH=str(empty))):
            check = self.line("gh")
        self.assertFalse(check["ok"])
        self.assertIn(f"gh is not on {install.JOBS_PATH}", check["detail"])
        self.assertEqual(self.run.argvs("gh"), [])

    def test_gh_not_logged_in_fails(self):
        self.run.gh_auth = (1, "", "You are not logged into any GitHub hosts. To log in, "
                                   "run: gh auth login\n")
        check = self.line("gh")
        self.assertFalse(check["ok"])
        self.assertTrue(check["detail"].startswith("gh is not logged in in the job's "
                                                   "environment (gh auth status: You are not "
                                                   "logged into any GitHub hosts"), check)
        self.assertEqual(len(self.run.argvs("gh")), 1)

    def test_gh_that_cannot_see_the_repository_fails(self):
        self.run.gh_view = (1, "", "GraphQL: Could not resolve to a Repository\n")
        check = self.line("gh")
        self.assertFalse(check["ok"])
        self.assertEqual(check["detail"], "gh cannot see owner/repo (gh repo view: GraphQL: "
                                          "Could not resolve to a Repository)")

    def test_gh_that_does_not_answer_fails(self):
        self.run.timeout = "gh"
        check = self.line("gh")
        self.assertFalse(check["ok"])
        self.assertIn("did not answer within 20 seconds", check["detail"])

    def test_a_remote_off_github_fails(self):
        with mock.patch.object(install.fgit, "remote_slug", return_value=None):
            check = self.line("gh")
        self.assertFalse(check["ok"])
        self.assertEqual(check["detail"], "the remote origin is not on github.com: the factory "
                                          "opens pull requests only there")
        self.assertEqual(self.run.argvs("gh"), [])

    def test_a_missing_remote_fails(self):
        fixture = __import__("support").fixture_git
        fixture(self.root, "remote", "remove", "origin")
        with mock.patch.object(install.fgit, "remote_slug", return_value=None):
            check = self.line("gh")
        self.assertFalse(check["ok"])
        self.assertEqual(check["detail"], "there is no remote named origin (git.remote)")

    def test_a_standing_merge_fault_fails_the_gh_line(self):
        self.set_state(mergeError={"reason": "gh: HTTP 502", "since": "2026-12-22T08:00:00Z",
                                   "clean": 0})
        check = self.line("gh")
        self.assertFalse(check["ok"])
        self.assertEqual(check["detail"], "gh is logged in and sees owner/repo; The factory "
                         "could not finish its work on pull requests: gh: HTTP 502. It tries "
                         "again by itself. (since 2026-12-22T08:00:00Z)")

    def test_one_pull_requests_fault_is_a_note(self):
        # factory_merge names an item's own fault "<id>: ..." (settled item 30).
        self.set_state(mergeError={"reason": "BL-004: the pull request is not mergeable",
                                   "since": "2026-12-22T08:00:00Z", "clean": 0})
        check = self.line("gh")
        self.assertNote(check)
        self.assertEqual(check["detail"], "gh is logged in and sees owner/repo; The factory "
                         "could not finish its work on pull requests: BL-004: the pull request "
                         "is not mergeable. It tries again by itself. (since "
                         "2026-12-22T08:00:00Z)")
        self.run.gh_auth = (1, "", "You are not logged into any GitHub hosts.\n")
        check = self.line("gh")
        self.assertFalse(check["ok"])               # the login fails it, not the note
        self.assertIn("BL-004: the pull request is not mergeable. It tries", check["detail"])

    def test_the_real_gh_is_never_run_by_a_test(self):
        os.environ.pop("BACKLOG_FACTORY_GH_BINARY")
        checks = self.as_the_real_run()
        self.assertFalse(checks["gh"]["ok"])
        self.assertIn("not checked", checks["gh"]["detail"])

    # ---------------------------------------------------------- remote ----

    def test_remote_passes_when_ls_remote_answers(self):
        check = self.line("remote")
        self.assertPass(check)
        self.assertEqual(check["detail"],
                         "git ls-remote answered in the job's environment: origin/main is there")
        (argv, kwargs), = [c for c in self.run.calls if "ls-remote" in c[0]]
        self.assertEqual(argv, ["git", "-C", str(self.root), "ls-remote", "--heads",
                                "--end-of-options", "origin", "main"])
        self.assertEqual(kwargs["timeout"], 20)

    def test_the_remote_is_asked_the_way_the_factory_asks_it(self):
        # As factory_git's calls: its own session (no terminal for ssh or a
        # credential helper to prompt on, as under launchd), stdin closed, and
        # the variables factory_git adds; nothing from this shell, so no ssh
        # agent the job's own variables do not name.
        with mock.patch.dict(os.environ, {"SSH_AUTH_SOCK": "/x/agent",
                                          "GIT_SSH_COMMAND": "ssh -i /x/key"}):
            self.line("remote")
        (argv, kwargs), = [c for c in self.run.calls if "ls-remote" in c[0]]
        self.assertIs(kwargs["start_new_session"], True)
        self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
        self.assertEqual(kwargs["env"], dict(install.job_env(str(self.claude)),
                                             GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0",
                                             **install.fgit.NO_REWRITES,
                                             **install.fgit.NO_WINDOW))

    def test_an_ssh_remote_that_fails_says_how_it_was_asked(self):
        fixture = __import__("support").fixture_git
        fixture(self.root, "remote", "set-url", "origin", "git@github.com:owner/repo.git")
        self.run.ls_remote = (128, "", "git@github.com: Permission denied (publickey).\n")
        check = self.line("remote")
        self.assertFalse(check["ok"])
        self.assertEqual(check["detail"], "git ls-remote origin failed in the job's "
                         "environment: git@github.com: Permission denied (publickey).; the job "
                         "has no terminal and its own variables name no ssh agent, and doctor "
                         "asks the same way")
        fixture(self.root, "remote", "set-url", "origin", "https://github.com/owner/repo.git")
        self.assertNotIn("ssh agent", self.line("remote")["detail"])

    def pull_request_row(self, url, repo=None):
        data = core.load(self.path)
        item_id = core.add_item(data, name="Add the guide", description="x")["id"]
        pr = {"state": "open", "since": "2026-12-22T10:00:00Z", "number": 5, "url": url}
        if repo:
            pr["repo"] = repo
        core.set_factory(data, item_id, {"stage": "merge", "stageSince": "2026-12-22T10:00:00Z",
                                         "attempts": {}, "pr": pr})
        core.save(self.path, data)

    def test_a_remote_that_names_another_repository_than_a_pull_requests_fails(self):
        self.pull_request_row("https://github.com/o/r/pull/5")
        check = self.line("remote")
        self.assertFalse(check["ok"])
        self.assertEqual(check["detail"], "git ls-remote answered in the job's environment: "
                         "origin/main is there; the remote changed: origin now names owner/repo, "
                         "but the pull request of BL-001 was opened in o/r: nothing is viewed, "
                         "pushed or merged for it until git.remote names that repository again "
                         "or the item leaves the factory")
        self.pull_request_row("https://github.com/o/r/pull/5", repo="Owner/Repo")
        self.assertIn("the pull request of BL-001 was opened in o/r",
                      self.line("remote")["detail"])
        data = core.load(self.path)
        core.remove_item(data, "BL-001", force=True)
        core.save(self.path, data)
        self.assertPass(self.line("remote"))     # BL-002: Owner/Repo is owner/repo

    def test_a_remote_without_the_branch_fails(self):
        self.run.ls_remote = (0, "", "")
        check = self.line("remote")
        self.assertFalse(check["ok"])
        self.assertEqual(check["detail"], "origin has no branch main (git.branch)")

    def test_a_remote_that_refuses_fails(self):
        self.run.ls_remote = (128, "", "fatal: Authentication failed for 'https://x'\n")
        check = self.line("remote")
        self.assertFalse(check["ok"])
        self.assertEqual(check["detail"], "git ls-remote origin failed in the job's "
                         "environment: fatal: Authentication failed for 'https://x'")

    def test_a_remote_that_does_not_answer_fails(self):
        self.run.timeout = "git"
        check = self.line("remote")
        self.assertFalse(check["ok"])
        self.assertEqual(check["detail"], "git ls-remote origin did not answer within 20 "
                                          "seconds in the job's environment")

    # ---------------------------------------------------------- verify ----

    def test_verify_fails_with_no_command(self):
        self.configure(commands=[])
        check = self.line("verify")
        self.assertFalse(check["ok"])
        self.assertEqual(check["detail"], "no verification command is set "
                         "(stages.verify.commands): a build does not start without one")

    def test_verify_passes_and_says_the_jobs_path(self):
        check = self.line("verify")
        self.assertPass(check)
        path = install._short_path(install.job_env(str(self.claude))["PATH"])
        self.assertEqual(check["detail"], f"1 command: tests; the commands get "
                                          f"{install.JOBS_PATH} ({path})")

    def test_the_path_is_shortened_under_the_home_folder(self):
        home = str(Path.home())
        self.assertEqual(install._short_path(os.pathsep.join(
            [os.path.join(home, ".local", "bin"), "/usr/bin", home])),
            os.pathsep.join([os.path.join("~", ".local", "bin"), "/usr/bin", "~"]))

    @requires_unix("the sandbox's switch")
    def test_verify_unconfined_is_a_note(self):
        self.configure(sandbox="off")
        check = self.line("verify")
        self.assertNote(check)
        self.assertIn("stages.verify.sandbox is off: the build's code is verified unconfined",
                      check["detail"])

    @requires_unix("sandbox-exec")
    def test_a_program_the_sandbox_closes_fails_with_the_stages_words(self):
        self.configure(setup=[{"name": "install", "run": "pbf-tool install",
                               "timeoutSeconds": 60}])
        said = ('pbf-tool on PATH (~/.local/bin/pbf-tool) is in a folder the sandbox closes: '
                'add "~/.local/share/pbf" to workspace.read')
        with mock.patch.object(install.ws, "program_problem",
                               side_effect=[said, None]) as preflight:
            check = self.line("verify")
        self.assertFalse(check["ok"])
        self.assertTrue(check["detail"].startswith(said + "; the commands get the launchd "
                                                          "job's PATH ("), check)
        job_path = install.job_env(str(self.claude))["PATH"]
        first, second = preflight.call_args_list
        self.assertEqual(first.args[2], ["pbf-tool install"])
        self.assertEqual(second.args[2], ["pbf-no-such-tool"])
        for call in (first, second):
            self.assertEqual(call.kwargs["path"], job_path)
            self.assertEqual(call.kwargs["hide"], [str(self.root)])

    def test_no_preflight_while_the_sandbox_is_off(self):
        self.configure(sandbox="off")
        with mock.patch.object(install.ws, "program_problem") as preflight:
            self.line("verify")
        preflight.assert_not_called()

    @requires_unix("Apple's own tools")
    def test_apples_tool_shims_are_noted_once(self):
        self.configure(commands=[{"name": "tests", "run": "python3 -m unittest",
                                  "timeoutSeconds": 60},
                                 {"name": "lint", "run": "git diff --check",
                                  "timeoutSeconds": 60},
                                 {"name": "more", "run": "python3 -c pass",
                                  "timeoutSeconds": 60}])
        with mock.patch.object(install, "_SYSTEM_PATH", ("/usr/bin", "/bin")):
            check = self.line("verify")
        self.assertNote(check)
        self.assertEqual(check["detail"].count("Apple's tool shims"), 1)
        self.assertIn("/usr/bin/python3 and /usr/bin/git are Apple's tool shims, which print "
                      "cache errors under the sandbox until each has been run once outside "
                      "it: run each once in a terminal", check["detail"])

    @requires_unix("sandbox-exec")
    def test_program_problem_takes_the_path_it_is_given(self):
        cfg = store.load_config(self.path)
        with mock.patch.object(install.ws.fexec, "closed_programs", return_value=[]) as found:
            self.assertIsNone(install.ws.program_problem(self.path, cfg, ["x"],
                                                         path="/opt/pbf/bin:/usr/bin"))
        self.assertEqual(found.call_args.kwargs["path"], "/opt/pbf/bin:/usr/bin")

    # ------------------------------------------------------------ main ----

    def test_main_passes_when_not_behind_and_nothing_unpushed(self):
        check = self.line("main")
        self.assertPass(check)
        self.assertEqual(check["detail"], "local main is not behind origin/main, and every "
                         "commit outside the backlog's folder is on it")

    def test_main_behind_fails(self):
        self.set_state(mainBehind={"by": 3, "since": "2026-12-22T08:00:00Z",
                                   "reason": "the merge would conflict"})
        check = self.line("main")
        self.assertFalse(check["ok"])
        self.assertEqual(check["detail"],
                         "Your copy of the main branch is 3 commits behind the remote copy, and "
                         "the factory could not bring it up to date: the merge would conflict. "
                         "Building does not wait for this: it starts from the remote copy. The "
                         "remote copy is origin/main")
        self.set_state(mainBehind={"by": 1, "since": "x", "reason": "r"})
        self.assertIn("is 1 commit behind the remote copy", self.line("main")["detail"])
        self.set_state(mainBehind={"by": None, "since": "x", "reason": "r"})
        self.assertIn("main branch may be behind the remote copy", self.line("main")["detail"])

    # --------------------------------------------------------- editors ----

    @requires_unix("sandbox-exec")
    def test_the_editors_line_names_the_ports_the_sandbox_closes(self):
        # Review D I2: nothing told the operator which editors are closed.
        self.assertTrue(store.register_editor(8771))
        check = self.line("editors")
        self.assertPass(check)
        self.assertEqual(check["detail"], "verification commands cannot reach an editor on "
                         "8765 or 8771; an editor on any other port is not registered (started "
                         "before 0.17.0, or its registration failed) and can be reached: "
                         "restart it on 0.17.0 or later")

    @requires_unix("sandbox-exec")
    def test_the_one_editor_on_8765_registered_is_named_as_any_port(self):
        # Re-review B-6: [8765] could not tell "none registered" from the
        # ordinary set-up, one editor on the default port.
        self.assertTrue(store.register_editor(8765))
        check = self.line("editors")
        self.assertPass(check)
        self.assertEqual(check["detail"], "verification commands cannot reach an editor on "
                         "8765; an editor on any other port is not registered (started before "
                         "0.17.0, or its registration failed) and can be reached: restart it "
                         "on 0.17.0 or later")

    @requires_unix("sandbox-exec")
    def test_no_editor_registered_is_a_note(self):
        check = self.line("editors")
        self.assertNote(check)
        self.assertEqual(check["detail"], "no editor has registered its port: verification "
                         "commands cannot reach 8765, and can reach an editor on any other "
                         "port: restart it on 0.17.0 or later")

    @requires_unix("sandbox-exec")
    def test_an_unreadable_list_is_the_safe_side_and_says_what_it_breaks(self):
        with mock.patch.object(install.store, "registered_editor_ports", return_value=None):
            check = self.line("editors")
        self.assertNote(check)
        self.assertEqual(check["detail"], "the list of editors' ports cannot be read, so "
                         "verification commands are refused every local TCP connection (the "
                         "safe side): a test that starts its own server on this computer and "
                         "connects to it fails")

    @requires_unix("sandbox-exec")
    def test_the_profile_reads_the_same_list(self):
        with mock.patch.object(install.store, "registered_editor_ports",
                               return_value=None) as ports:
            self.line("editors")
            install.fexec.profile([], [])
        self.assertEqual(ports.call_count, 2)

    EDIT_BUILT_IN = ("builds may edit CLAUDE.md and AGENTS.md; the built-in agent-settings "
                     "door does not name them")
    EDIT_OWN_DOOR = ("builds may edit CLAUDE.md and AGENTS.md; this project's own "
                     "agent-settings door is used as written")

    def instructions(self, mode, doors=None, build=None):
        cfg = store.load_config(self.path)
        cfg["stages"]["build"]["instructions"] = mode
        if build is not None:
            cfg["stages"]["build"]["mode"] = build
        if doors is not None:
            cfg["oneWayDoors"] = doors
        store.save_config(self.path, cfg)

    def test_in_the_mode_notes_no_line_names_the_instruction_files(self):
        # 0.18.1's doctor: no `instructions` line, and the stages line as it was.
        checks = {c["name"]: c for c in self.doctor()}
        self.assertNotIn("instructions", checks)
        self.assertIn("build report, merge off", checks["stages"]["detail"])
        self.assertNotIn("instructions", checks["stages"]["detail"])

    def test_in_the_mode_edit_a_note_says_builds_may_edit_them(self):
        self.instructions("edit")
        check = self.line("instructions")
        self.assertNote(check)
        self.assertEqual(check["detail"], self.EDIT_BUILT_IN)
        self.assertIn("build report, instructions edit, merge off",
                      self.line("stages")["detail"])
        # While build is off too: read before build is switched on.
        self.instructions("edit", build="off")
        self.assertEqual(self.line("instructions")["detail"], self.EDIT_BUILT_IN)
        self.assertIn("build off, instructions edit, merge off", self.line("stages")["detail"])

    def test_the_stages_line_says_up_to_which_risk_it_merges_and_who_settles(self):
        cfg = store.load_config(self.path)
        cfg["merge"]["upTo"] = "medium"
        cfg["decisions"]["settledBy"] = "factory"
        cfg["stages"]["questions"]["mode"] = "report"
        store.save_config(self.path, cfg)
        detail = self.line("stages")["detail"]
        self.assertIn(", up to medium", detail)
        self.assertNotIn("settled by", detail)          # a step the operator asked to look at
        cfg["stages"]["questions"]["mode"] = "on"
        store.save_config(self.path, cfg)
        self.assertIn("questions on, settled by the factory, ", self.line("stages")["detail"])

    def test_a_config_door_of_that_name_is_said_to_be_used_as_written(self):
        own = {"name": "agent-settings", "words": ["claude.md"], "paths": ["CLAUDE.md"]}
        self.instructions("edit", doors=[own])
        check = self.line("instructions")
        self.assertNote(check)
        self.assertEqual(check["detail"], self.EDIT_OWN_DOOR)
        # A config door of another name leaves the built-in one in force.
        self.instructions("edit", doors=[{"name": "money", "words": ["invoice"], "paths": []}])
        self.assertEqual(self.line("instructions")["detail"], self.EDIT_BUILT_IN)
        # And in the mode notes a config door says nothing here.
        self.instructions("notes", doors=[own])
        self.assertNotIn("instructions", {c["name"] for c in self.doctor()})

    def test_the_tab_says_it_in_doctors_words(self):
        html = (Path(install.__file__).resolve().parent.parent / "templates"
                / "editor.html").read_text(encoding="utf-8")
        block = html.split("// <fxInstructionsText>")[1].split("// </fxInstructionsText>")[0]
        self.assertIn('", instructions edit: ' + install.INSTRUCTIONS_EDIT.rstrip("; ") + '."',
                      block)

    def test_a_full_build_under_a_cap_below_the_default_is_a_note(self):
        # A config saved by 0.17.x keeps its own figures, and 0.18.0 builds
        # moderate and complex by the full method under them.
        self.assertNotIn("method", {c["name"] for c in self.doctor()})
        cfg = store.load_config(self.path)
        levels = cfg["stages"]["build"]["byComplexity"]
        levels["simple"].update(maxBudgetUsd=1.0, timeoutSeconds=600)     # direct: not named
        levels["moderate"].update(maxBudgetUsd=15.0, timeoutSeconds=5400)
        levels["complex"].update(timeoutSeconds=3600)
        store.save_config(self.path, cfg)
        check = self.line("method")
        self.assertNote(check)
        self.assertEqual(check["detail"],
                         "moderate builds by the full method under a cap of 15 dollars and 90 "
                         "minutes (the defaults are 30 and 120); complex builds by the full "
                         "method under a cap of 80 dollars and 60 minutes (the defaults are 80 "
                         "and 180)")
        levels["moderate"]["method"] = levels["complex"]["method"] = "direct"
        store.save_config(self.path, cfg)
        self.assertNotIn("method", {c["name"] for c in self.doctor()})
        # While build is off too: the operator who follows the upgrade
        # sequence reads it before switching build back on.
        levels["moderate"]["method"] = "full"
        store.save_config(self.path, cfg)
        self.configure(build="off")
        check = self.line("method")
        self.assertNote(check)
        self.assertEqual(check["detail"],
                         "moderate builds by the full method under a cap of 15 dollars and 90 "
                         "minutes (the defaults are 30 and 120)")

    def test_a_stage_set_aside_is_a_note(self):
        # Review D I3: build set aside every tick (its set-up fails) was all ok.
        self.assertNotIn("not now", {c["name"] for c in self.doctor()})
        self.set_state(notNow={"build": {"check": "setup", "detail": "npm ci failed in "
                                         "/Users/me/w/x", "since": "2026-12-22T08:00:00Z",
                                         "seen": "2026-12-22T09:00:00Z", "item": "BL-001"}})
        check = self.line("not now")
        self.assertNote(check)
        self.assertEqual(check["detail"],
                         "Nothing is being built for now: npm ci failed in \u2026/x. It starts "
                         "again by itself once that is gone. (since 2026-12-22T08:00:00Z)")

    def test_three_stages_set_aside_for_long_reasons_are_all_shown(self):
        record = {"check": "setup", "detail": "the set-up failed " * 40,
                  "since": "2026-12-22T08:00:00Z", "seen": "2026-12-22T09:00:00Z", "item": "BL-001"}
        self.set_state(notNow={stage: record for stage in ("build", "review", "verify")})
        shown = self.line("not now")["detail"]
        self.assertLessEqual(len(shown), 1000)      # what doctor prints of a line (backlog.SHOWN_MAX)
        for opening in ("Nothing is being built", "Nothing is being reviewed",
                        "Nothing is being tested"):
            self.assertIn(opening + " for now: the set-up failed", shown)
        self.assertEqual(shown.count("It starts again by itself once that is gone. (since "), 3)

    def test_long_texts_keep_their_end(self):
        # Review D M1: git's file names fell past 64 characters.
        reason = ("error: Your local changes to the following files would be overwritten by "
                  "merge: docs/guide.md")
        self.set_state(mainBehind={"by": 3, "since": "x", "reason": reason})
        self.assertIn("docs/guide.md. Building does not wait", self.line("main")["detail"])
        self.set_state(mainBehind=None, mergeError={
            "reason": "BL-004: GraphQL: Pull request is not mergeable: the base branch policy "
                      "prohibits the merge", "since": "2026-12-22T19:49:10Z"})
        self.assertIn("prohibits the merge", self.line("gh")["detail"])
        boom = RuntimeError("x" * 100 + " the end")
        with mock.patch.object(install, "_sandbox_check", side_effect=boom):
            self.assertTrue(self.line("sandbox")["detail"].endswith(" the end"))

    def test_main_behind_while_sync_is_off_is_a_note(self):
        self.configure(sync="off")
        self.set_state(mainBehind={"by": None, "since": "x", "reason": "not synced: "
                                                                     "git.sync is off"})
        check = self.line("main")
        self.assertNote(check)
        self.assertIn("git.sync is off: the launcher does not bring local main up to date",
                      check["detail"])

    def test_unpushed_commits_outside_the_backlog_are_a_note(self):
        fixture = __import__("support").fixture_git
        for n in (1, 2):
            (self.root / f"code{n}.py").write_text("x\n")
            fixture(self.root, "add", "--", f"code{n}.py")
            fixture(self.root, "commit", "-q", "-m", f"code {n}")
            check = self.line("main")
            self.assertNote(check)
            self.assertIn({1: "1 local commit is not on origin/main: a build does not "
                               "include it",
                           2: "2 local commits are not on origin/main: a build does not "
                              "include them"}[n], check["detail"])

    def test_an_unknown_count_is_a_note_never_a_failure(self):
        with mock.patch.object(install.fgit, "unpushed_outside", return_value=None) as count:
            check = self.line("main")
        self.assertNote(check)
        self.assertIn("whether local main has commits origin/main lacks could not be told",
                      check["detail"])
        self.assertEqual(count.call_args.kwargs["timeout"], install.UNPUSHED_SECONDS)
        self.assertGreater(install.UNPUSHED_SECONDS, 2)

    # ------------------------------------------------------------- job ----

    def install_job(self, script):
        target = install.plist_path(self.path, self.home)
        target.parent.mkdir(parents=True, exist_ok=True)
        job = install.plist(self.path, script=str(script), python=sys.executable,
                            claude=str(self.claude))
        target.write_bytes(plistlib.dumps(job))
        install._write_launcher()

    def test_job_passes_for_a_copy_outside_the_repository(self):
        check = self.line("job")
        self.assertPass(check)
        self.assertEqual(check["detail"], "a job installed from here would run a copy outside "
                                          "this repository")
        if os.name == "nt":
            return self.assertEqual(self.run.argvs("launchctl"), [])
        disabled, = self.run.argvs("launchctl")
        self.assertEqual(disabled, ["launchctl", "print-disabled", f"gui/{os.getuid()}"])

    def test_a_job_that_runs_this_repositorys_own_code_fails(self):
        script = self.root / "tools" / "backlog.py"
        script.parent.mkdir()
        script.write_text("")
        self.install_job(script)
        check = self.line("job")
        self.assertFalse(check["ok"])
        self.assertEqual(check["detail"], "this job runs code its own builds change "
                         f"({os.path.join('tools', 'backlog.py')} in this repository): install it "
                         f"from a separate clone or the plugin cache{KIND}")

    def test_an_installed_job_outside_says_its_process_type(self):
        self.install_job(SCRIPTS / "backlog.py")
        check = self.line("job")
        self.assertPass(check)
        self.assertEqual(check["detail"], f"the job runs a copy outside this repository{KIND}")

    @requires_unix("launchctl")
    def test_a_disabled_label_fails(self):
        label = install.label(self.path)
        self.run.disabled = ('disabled services = {\n\t"com.apple.x" => enabled\n'
                             f'\t"{label}" => disabled\n}}\n')
        check = self.line("job")
        self.assertFalse(check["ok"])
        self.assertIn(f"launchd has {label} disabled, so it is not loaded at the next login; "
                      f"run: launchctl enable gui/{os.getuid()}/{label}", check["detail"])
        self.run.disabled = f'disabled services = {{\n\t"{label}" => enabled\n}}\n'
        self.assertPass(self.line("job"))
        self.run.disabled = f'disabled services = {{\n\t"{label}" => true\n}}\n'
        self.assertFalse(self.line("job")["ok"])

    def test_the_real_launchctl_is_never_asked_by_a_test(self):
        os.environ.pop("BACKLOG_FACTORY_GH_BINARY")
        checks = self.as_the_real_run()
        self.assertFalse(checks["job"]["ok"])
        self.assertIn("refusing", checks["job"]["detail"])

    def test_the_guard_comes_before_the_plist_is_read(self):
        # _no_real_launchctl's rule: before any file is read.
        os.environ.pop("BACKLOG_FACTORY_GH_BINARY")
        self.install_job(SCRIPTS / "backlog.py")
        with mock.patch.object(install.plistlib, "loads", wraps=plistlib.loads) as loads:
            checks = self.as_the_real_run()
        loads.assert_not_called()
        self.assertFalse(checks["job"]["ok"])
        self.assertTrue(checks["job"]["detail"].startswith("not checked: refusing to "),
                        checks["job"])

    def test_no_copy_to_run_fails_and_says_what_is_missing(self):
        with mock.patch.object(install, "choose_copy", return_value=None):
            check = self.line("job")
        self.assertFalse(check["ok"])
        self.assertEqual(check["detail"], "no copy of backlog.py can be found for the job: "
                         f"{install._short_path(str(SCRIPTS / 'backlog.py'))} is not there "
                         "and the plugin cache holds none")
        gone = Path(os.path.realpath(self._dir.name)) / "gone" / "backlog.py"
        self.install_job(gone)
        with mock.patch.object(install, "choose_copy", return_value=None):
            check = self.line("job")
        self.assertFalse(check["ok"])
        self.assertTrue(check["detail"].startswith(f"no copy of backlog.py can be found for "
                                                   f"the job: {install._short_path(str(gone))} "
                                                   "is not there"), check)

    # ---------------------------------------------- a check that raises ----

    def test_a_check_that_raises_is_its_own_failure_and_doctor_goes_on(self):
        with mock.patch.object(install.fgit, "unpushed_outside", side_effect=KeyError("x")):
            checks = self.doctor()
        names = [c["name"] for c in checks]
        self.assertEqual(names[-len(BUILD_LINES):], BUILD_LINES)
        main = {c["name"]: c for c in checks}["main"]
        self.assertEqual(main, {"name": "main", "ok": False,
                                "detail": "could not be checked: KeyError: 'x'"})
        self.assertPass({c["name"]: c for c in checks}["job"])

    def test_a_raised_message_is_cleaned(self):
        home = str(Path.home())
        boom = RuntimeError(f"cannot read {home}/private/thing\nsecond line")
        with mock.patch.object(install, "_sandbox_check", side_effect=boom):
            check = self.line("sandbox")
        self.assertFalse(check["ok"])
        self.assertTrue(check["detail"].startswith("could not be checked: RuntimeError: "),
                        check)
        self.assertNotIn(home, check["detail"])
        self.assertNotIn("\n", check["detail"])

    def test_the_earlier_checks_are_guarded_too(self):
        with mock.patch.object(install, "_stage_checks", side_effect=ValueError("bad")):
            checks = self.doctor()
        by_name = {c["name"]: c for c in checks}
        self.assertEqual(by_name["stages"]["detail"], "could not be checked: ValueError: bad")
        self.assertIn(install.JOB_CHECK, by_name)
        self.assertEqual([c["name"] for c in checks][-len(BUILD_LINES):], BUILD_LINES)

    def test_a_check_that_raises_after_saying_something_says_only_the_failure(self):
        def half(add, *args):
            add("sandbox", True, "half")
            raise OSError("late")

        with mock.patch.object(install, "_sandbox_check", side_effect=half):
            checks = [c for c in self.doctor() if c["name"] == "sandbox"]
        self.assertEqual(checks, [{"name": "sandbox", "ok": False,
                                   "detail": "could not be checked: OSError: late"}])

    # ------------------------------------------------------- workspace ----

    def test_workspace_passes_with_nothing_left_over(self):
        check = self.line("workspace")
        self.assertPass(check)
        self.assertEqual(check["detail"], "no work folder is left without an item")

    def test_workspace_fails_for_a_project_below_the_repositorys_top_level(self):
        import shutil
        moved = self.root / "app" / "docs" / "backlog"
        shutil.copytree(self.path.parent, moved)
        self.path = moved / self.path.name
        check = self.line("workspace")
        self.assertFalse(check["ok"], check)
        self.assertEqual(check["detail"],
                         install.factory_build.top_level_problem(self.root / "app"))
        self.configure(build="off", commands=[])
        names = [c["name"] for c in self.doctor()]
        self.assertNotIn("workspace", names)        # said only while build is not off

    def test_folders_no_item_claims_are_a_note_and_stay(self):
        folder = self.orphan("BL-009")
        gone = self.orphan("BL-002.gone-0123456789abcdef")
        check = self.line("workspace")
        self.assertNote(check)
        self.assertEqual(check["detail"], "work folders no item claims: BL-009; set aside and "
                         "not yet removed: BL-002.gone-0123456789abcdef")
        self.assertTrue(folder.exists())              # doctor lists, it never removes
        self.assertTrue(gone.exists())

    def test_a_temporary_root_problem_does_not_hide_the_folders(self):
        self.orphan("BL-009")
        data = core.load(self.path)
        core.add_item(data, name="an item whose temporary folders are read")
        core.save(self.path, data)
        boom = RuntimeError("the tmp root is not this user's with mode 0700")
        for build in ("report", "off"):
            with self.subTest(build=build):
                self.configure(build=build)
                with mock.patch.object(install.ws, "_pass_tmps", side_effect=boom):
                    check = self.line("workspace")
                self.assertNote(check)
                self.assertEqual(check["detail"], "work folders no item claims: BL-009; the "
                                 "temporary folders could not be read: the tmp root is not "
                                 "this user's with mode 0700")


class BuildWordsTest(unittest.TestCase):
    """Text about the build's lines that must match the code."""

    def test_setup_names_every_pattern_the_factory_protects(self):
        text = (SCRIPTS.parents[2] / "skills" / "backlog-setup" / "SKILL.md").read_text()
        step = text[text.index("## Step 8"):text.index("## Step 9")]
        for pattern in install.factory_build.PROTECTED:
            if not pattern.startswith("**/"):       # the same name at any depth
                self.assertIn(f"`{pattern}`", step, pattern)

    def test_doctors_docstring_says_what_shows_while_build_is_off(self):
        doc = " ".join(install.doctor.__doc__.split())
        self.assertIn("while it is off only `workspace`, when a work folder is left over, and "
                      "`verify` as a note, when a set-up or verification command is set", doc)


if __name__ == "__main__":
    unittest.main()
