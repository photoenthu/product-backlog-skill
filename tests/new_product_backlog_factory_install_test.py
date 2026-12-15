"""The launchd job and doctor. launchctl and claude are never really called:
every test passes a fake `run`, a fake home and a fake binary."""
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

# A test process can never start the real claude: see factory_runner.NO_REAL_RUNS_ENV.
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import core  # noqa: E402
import factory  # noqa: E402
import factory_install as install  # noqa: E402
import factory_store as store  # noqa: E402


def fake_run(calls, fail=()):
    """Stands in for subprocess.run. `fail` names second arguments (bootout,
    bootstrap, print, --version) that should exit 1."""
    def run(argv, **kwargs):
        calls.append(list(argv))
        code = 1 if argv[1] in fail else 0
        out = "2.1.327 (Claude Code)\n" if argv[-1] == "--version" else ""
        return subprocess.CompletedProcess(argv, code, out, "boom" if code else "")
    return run


class Project(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name).resolve() / "My Project"
        self.path = self.root / "docs" / "backlog" / "product-backlog.json"
        core.init(self.path)
        self.home = Path(self._dir.name).resolve() / "home"
        self.calls = []

    def tearDown(self):
        self._dir.cleanup()


class PlistTest(Project):
    def test_label(self):
        label = install.label(self.path)
        self.assertRegex(label, r"^com\.product-backlog\.factory\.my-project-[0-9a-f]{8}$")
        self.assertEqual(label, install.label(str(self.path)))
        other = self.root.parent / "Other" / "docs" / "backlog" / "product-backlog.json"
        self.assertNotEqual(label, install.label(other))

    def test_the_same_folder_name_under_different_parents_gets_different_labels(self):
        one = self.root.parent / "one" / "app" / "docs" / "backlog" / "product-backlog.json"
        two = self.root.parent / "two" / "app" / "docs" / "backlog" / "product-backlog.json"
        self.assertNotEqual(install.label(one), install.label(two))
        self.assertTrue(install.label(one).startswith(install.LABEL_PREFIX + "app-"))
        self.assertTrue(install.label(two).startswith(install.LABEL_PREFIX + "app-"))

    def test_plist(self):
        job = install.plist(self.path, tick_minutes=5, script="/x/backlog.py",
                            python="/usr/bin/python3", claude="/opt/tools/claude")
        self.assertEqual(job["Label"], install.label(self.path))
        self.assertEqual(job["ProgramArguments"], [
            "/usr/bin/python3", "/x/backlog.py", "factory", "tick", str(self.path)])
        self.assertEqual(job["StartInterval"], 300)
        self.assertTrue(job["EnvironmentVariables"]["PATH"].startswith("/opt/tools:"))
        self.assertNotIn("ANTHROPIC_API_KEY", job["EnvironmentVariables"])
        self.assertEqual(job["StandardOutPath"], str(store.launchd_log_path(self.path)))
        self.assertEqual(job["StandardErrorPath"], job["StandardOutPath"])
        self.assertIs(job["RunAtLoad"], False)
        plistlib.dumps(job)                                  # it serialises

    def test_defaults_point_at_this_checkout(self):
        job = install.plist(self.path)
        self.assertEqual(job["ProgramArguments"][0], sys.executable)
        self.assertEqual(job["ProgramArguments"][1], str(SCRIPTS.resolve() / "backlog.py"))
        self.assertEqual(job["StartInterval"], 600)


class InstallTest(Project):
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


class DoctorTest(Project):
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

    def test_a_project_with_nothing_installed(self):
        checks = self.doctor()
        self.assertEqual(list(checks), ["claude", "api-key", "config", "launchd", "login"])
        self.assertTrue(checks["claude"]["ok"])
        self.assertIn("2.1.327", checks["claude"]["detail"])
        self.assertTrue(checks["api-key"]["ok"])
        self.assertTrue(checks["config"]["ok"])
        self.assertFalse(checks["launchd"]["ok"])
        self.assertIn("no job is installed", checks["launchd"]["detail"])
        self.assertFalse(checks["login"]["ok"])
        self.assertIn("--probe", checks["login"]["detail"])

    def test_installed_and_loaded(self):
        self.installed()
        check = self.doctor()["launchd"]
        self.assertTrue(check["ok"], check)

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
        check = self.doctor()["launchd"]
        self.assertFalse(check["ok"])
        self.assertIn("tickMinutes", check["detail"])

    def test_the_script_the_job_points_at_is_gone(self):
        target = self.installed()
        job = plistlib.loads(target.read_bytes())
        job["ProgramArguments"][1] = "/nope/backlog.py"
        target.write_bytes(plistlib.dumps(job))
        check = self.doctor()["launchd"]
        self.assertFalse(check["ok"])
        self.assertIn("no longer exists", check["detail"])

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
        check = self.doctor()["launchd"]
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
                check = self.doctor()["launchd"]
                self.assertFalse(check["ok"])
                self.assertEqual(check["detail"],
                                 "the plist could not be read; install it again")

    def test_a_job_that_runs_a_different_copy(self):
        other = self.root / "elsewhere" / "backlog.py"
        other.parent.mkdir()
        other.write_text("")
        job = plistlib.loads(self.installed().read_bytes())
        job["ProgramArguments"][1] = str(other)
        install.plist_path(self.path, self.home).write_bytes(plistlib.dumps(job))
        check = self.doctor()["launchd"]
        self.assertFalse(check["ok"])
        here = SCRIPTS.resolve() / "backlog.py"
        self.assertEqual(
            check["detail"],
            f"the job runs {other}, not this copy ({here}); run "
            f'"factory launchd {self.path} install" from the copy you want')

    def test_a_job_whose_python_is_gone(self):
        job = plistlib.loads(self.installed().read_bytes())
        job["ProgramArguments"][0] = "/nope/python3"
        install.plist_path(self.path, self.home).write_bytes(plistlib.dumps(job))
        check = self.doctor()["launchd"]
        self.assertFalse(check["ok"])
        self.assertEqual(check["detail"],
                         "the job's Python (/nope/python3) no longer exists; install it again")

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
        self.assertFalse(self.doctor(probe=True, runner=answering("no"))["login"]["ok"])
        failed = self.doctor(probe=True, runner=answering(
            None, "run failed: authentication_error"))["login"]
        self.assertFalse(failed["ok"])
        self.assertIn("authentication_error", failed["detail"])


if __name__ == "__main__":
    unittest.main()
