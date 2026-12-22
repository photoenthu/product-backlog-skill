"""factory_verify: the verify stage. Code, not a model, checks out what the
build made (a fresh checkout of the item's branch, from the main
repository), runs the set-up commands and the verification commands there,
and for a build that changed existing tests runs them again with the base's
copies. On a git_project whose item carries a build record for a real
branch, with full ticks.

No model run is started: every tick passes a runner that fails the test if
it is called. The work and temporary roots are temporary folders in every
test (support.temporary_work_dir), and so is the machine folder."""
import copy
import os
import shlex
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))     # support

# A test process can never start the real claude: see factory_runner.NO_REAL_RUNS_ENV.
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import core  # noqa: E402
import factory  # noqa: E402
import factory_events as events  # noqa: E402
import factory_exec as fexec  # noqa: E402
import factory_stages as stages  # noqa: E402
import factory_store as store  # noqa: E402
import factory_verify as verify  # noqa: E402
import factory_workspace as ws  # noqa: E402
from support import (fixture_git, git_project, requires_sandbox,  # noqa: E402
                     temporary_work_dir)

NOW = datetime(2026, 12, 21, 10, 0, 0, tzinfo=timezone.utc)
BRANCH = "factory/BL-001-add-the-thing"


def at(when):
    return store.iso(when)


def command(name, run, timeout=60):
    return {"name": name, "run": run, "timeoutSeconds": timeout}


def never_called(*args, **kwargs):
    raise AssertionError("the verify stage must not start a model run")


class Project(unittest.TestCase):
    """A git_project with one item at verify whose build record names a real
    branch of the main repository: one commit on main, made by the test."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.scratch = Path(os.path.realpath(folder.name))
        patcher = mock.patch.dict(os.environ, {
            "BACKLOG_FACTORY_MACHINE_DIR": str(self.scratch / "machine")})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.work = Path(temporary_work_dir(self))
        p = git_project(self)
        self.root, self.backlog = p["root"], p["backlog"]
        cfg = store.load_config(self.backlog)
        cfg.update(enabled=True, probe=dict(cfg["probe"], enabled=False))
        cfg["stages"]["build"]["mode"] = "on"
        cfg["stages"]["verify"]["sandbox"] = "off"
        cfg["stages"]["verify"]["commands"] = [command("tests", "true")]
        store.save_config(self.backlog, cfg)

    # ------------------------------------------------------------ fixtures ----

    def configure(self, commands=None, setup=None, **verify_over):
        cfg = store.load_config(self.backlog)
        if commands is not None:
            cfg["stages"]["verify"]["commands"] = commands
        if setup is not None:
            cfg["workspace"]["setup"] = setup
        cfg["stages"]["verify"].update(verify_over)
        store.save_config(self.backlog, cfg)
        return cfg

    def commit_on_main(self, files):
        for path, text in files.items():
            full = self.root / path
            full.parent.mkdir(parents=True, exist_ok=True)
            full.write_text(text)
            fixture_git(self.root, "add", "--", path)
        fixture_git(self.root, "commit", "-q", "-m", "base")
        return fixture_git(self.root, "rev-parse", "HEAD").strip()

    def make_branch(self, files, base_files=None, tests_changed=(), rework=None):
        """The base (main, with `base_files` committed), the item's branch
        with one commit holding `files` on top of it, and the item at verify
        with its build record. Returns (base, head)."""
        if base_files:
            self.commit_on_main(base_files)
        base = fixture_git(self.root, "rev-parse", "HEAD").strip()
        fixture_git(self.root, "checkout", "-q", "-b", BRANCH)
        for path, text in files.items():
            full = self.root / path
            full.parent.mkdir(parents=True, exist_ok=True)
            full.write_text(text)
            fixture_git(self.root, "add", "--", path)
        fixture_git(self.root, "commit", "-q", "-m", "BL-001: Add the thing")
        head = fixture_git(self.root, "rev-parse", "HEAD").strip()
        fixture_git(self.root, "checkout", "-q", "main")
        data = core.load(self.backlog)
        self.a = core.add_item(data, name="Add the thing", description="Add the thing.")["id"]
        obj = {"stage": "verify", "stageSince": at(NOW), "attempts": {}, "selectedAt": at(NOW),
               "build": self.build_record(base, head, list(tests_changed))}
        if rework is not None:
            obj["rework"] = rework
        core.set_factory(data, self.a, obj)
        core.save(self.backlog, data)
        self.base, self.head = base, head
        return base, head

    @staticmethod
    def build_record(base, head, tests_changed):
        return {"at": at(NOW - timedelta(minutes=5)), "run": "r-build", "outcome": "built",
                "model": "sonnet", "complexity": "simple", "branch": BRANCH, "base": base,
                "head": head, "files": 1, "lines": 1, "classes": ["code"],
                "summary": "Added the thing.", "door": None, "testsChanged": tests_changed,
                "triedToPush": False, "denials": 0}

    def tick(self, stages_=None, **kw):
        return factory.tick(self.backlog, runner=never_called, now=kw.pop("now", NOW),
                            stages=stages_, jobs={}, **kw)

    def item(self):
        return core.get_item(core.load(self.backlog), self.a)

    def factory_obj(self):
        return self.item()["factory"]

    def of_type(self, kind):
        return [e for e in reversed(events.recent(self.backlog, 500)) if e["type"] == kind]

    def paths(self):
        return ws.paths(self.backlog, "BL-001")

    def run_dir(self):
        runs = [d for d in store.runs_dir(self.backlog).iterdir() if d.is_dir()]
        self.assertEqual(len(runs), 1)
        return runs[0]

    def wrapped(self, change_ctx):
        """The real verify handler, whose run gets the context `change_ctx`
        returns for the engine's."""
        handler = dict(stages.STAGES["verify"])
        real = handler["run"]
        handler["run"] = lambda item, cfg, ctx: real(item, cfg, change_ctx(ctx))
        return {"verify": handler}


# --------------------------------------------------------------- the handler ----

class RegistryTest(unittest.TestCase):
    def test_the_stage_is_registered_as_a_stage_done_by_code_with_context(self):
        handler = stages.STAGES["verify"]
        self.assertEqual(set(handler), {"context", "prepare", "run", "limit", "validate",
                                        "next"})
        self.assertIs(handler["context"], True)
        self.assertIs(handler["run"], verify.verify_run)

    def test_the_limit_is_the_stages(self):
        cfg = copy.deepcopy(store.DEFAULT_CONFIG)
        cfg["stages"]["verify"]["timeoutSeconds"] = 900
        self.assertEqual(verify.verify_limit({}, cfg, {}), 900)


class KeptTest(unittest.TestCase):
    def test_line_breaks_stay_and_every_other_control_or_format_character_goes(self):
        kept = verify.kept("a\tb\x1b[31mred‮\nnext line\r")
        self.assertEqual(kept, "a b?[31mred?\nnext\nline\n")

    def test_at_most_2000_characters_from_the_end(self):
        kept = verify.kept("x" * 1500 + "y" * 1500)
        self.assertEqual(len(kept), core.OUTPUT_MAX)
        self.assertTrue(kept.endswith("y" * 1500))

    def test_absolute_paths_are_cut_to_their_last_segment(self):
        kept = verify.kept("  File \"/opt/work/BL-001/verify/tests/test_a.py\", line 3\n")
        self.assertEqual(kept, "  File \"…/test_a.py\", line 3\n")


# ------------------------------------------------------------- the ticks ----

class PassTest(Project):
    def test_all_commands_pass_and_the_item_goes_to_review(self):
        self.configure(commands=[command("lint", "echo linted"), command("unit", "echo unit"),
                                 command("types", "test -f src/thing.py && echo typed")])
        self.make_branch({"src/thing.py": "THING = 1\n"})
        result = self.tick()
        self.assertEqual((result["outcome"], result["stage"], result["result"]),
                         ("ran", "verify", "ok"))
        obj = self.factory_obj()
        self.assertEqual(obj["stage"], "review")
        record = obj["verify"]
        self.assertEqual((record["head"], record["passed"], record["sandbox"], record["run"]),
                         (self.head, True, "off", result["run"]))
        self.assertEqual(record["at"], at(NOW))
        self.assertEqual([c["name"] for c in record["commands"]], ["lint", "unit", "types"])
        for entry in record["commands"]:
            self.assertEqual(entry["exit"], 0)
            self.assertNotIn("output", entry)
            self.assertNotIn("timedOut", entry)
            self.assertGreaterEqual(entry["seconds"], 0)
        self.assertNotIn("baseTests", record)
        verified = self.of_type("verified")
        self.assertEqual(len(verified), 1)
        self.assertEqual((verified[0]["item"], verified[0]["run"], verified[0]["passed"],
                          verified[0].get("baseTests")), (self.a, result["run"], True, None))
        log = (self.run_dir() / "verify.log").read_text()
        for word in ("linted", "unit", "typed"):
            self.assertIn(word, log)

    def test_the_checkout_is_the_build_head_and_the_operators_checkout_is_untouched(self):
        self.configure(commands=[command("head", "git rev-parse HEAD > \"$HOME/head.txt\"")])
        self.make_branch({"src/thing.py": "THING = 1\n"})
        self.tick()
        self.assertEqual(self.factory_obj()["stage"], "review")
        self.assertEqual((self.paths()["home"] / "head.txt").read_text().strip(), self.head)
        self.assertFalse((self.root / "src").exists())
        self.assertEqual(fixture_git(self.root, "branch", "--show-current").strip(), "main")


class FailTest(Project):
    def test_the_second_of_three_fails_the_third_does_not_run(self):
        self.configure(commands=[
            command("first", "echo one"),
            command("second", "python3 -c \"print('x' * 5000)\"; echo last words; exit 3"),
            command("third", "touch \"$HOME/third\"")])
        self.make_branch({"src/thing.py": "THING = 1\n"})
        result = self.tick()
        self.assertEqual(result["result"], "ok")
        obj = self.factory_obj()
        self.assertEqual(obj["stage"], "build")
        self.assertFalse((self.paths()["home"] / "third").exists())
        record = obj["verify"]
        self.assertFalse(record["passed"])
        self.assertEqual([c["name"] for c in record["commands"]], ["first", "second"])
        failed = record["commands"][1]
        self.assertEqual(failed["exit"], 3)
        self.assertLessEqual(len(failed["output"]), core.OUTPUT_MAX)
        self.assertGreater(len(failed["output"]), 1900)
        self.assertTrue(failed["output"].endswith("last words\n"))
        self.assertNotIn("output", record["commands"][0])
        rework = obj["rework"]
        self.assertEqual((rework["count"], rework["from"]), (1, "verify"))
        self.assertTrue(rework["evidence"].startswith("second failed (exit 3):\n"))
        self.assertTrue(rework["evidence"].endswith("last words\n"))
        self.assertEqual(obj["attempts"].get("build", 0), 0)
        types = [e["type"] for e in reversed(events.recent(self.backlog, 50))
                 if e["type"] in ("verified", "sent-back-to-build")]
        self.assertEqual(types, ["verified", "sent-back-to-build"])
        self.assertFalse(self.of_type("verified")[0]["passed"])

    def test_a_second_failure_parks_the_item_with_the_evidence(self):
        self.configure(commands=[command("unit", "echo it broke; exit 1")])
        self.make_branch({"src/thing.py": "THING = 1\n"},
                         rework={"count": 1, "from": "review", "at": at(NOW),
                                 "evidence": "an earlier finding"})
        self.tick()
        obj = self.factory_obj()
        self.assertEqual((obj["stage"], obj["parkedFrom"]), ("parked", "verify"))
        self.assertEqual(obj["parkedReason"], "verify: unit failed (exit 1): it broke")
        self.assertEqual((obj["rework"]["count"], obj["rework"]["from"]), (2, "verify"))
        self.assertFalse(obj["verify"]["passed"])
        self.assertEqual(len(self.of_type("verified")), 1)

    def test_a_command_that_outlives_its_own_limit(self):
        self.configure(commands=[command("slow", "echo waiting; sleep 30", timeout=5)])
        self.make_branch({"src/thing.py": "THING = 1\n"})
        start = time.monotonic()
        self.tick()
        self.assertLess(time.monotonic() - start, 25)
        obj = self.factory_obj()
        self.assertEqual(obj["stage"], "build")
        entry = obj["verify"]["commands"][0]
        self.assertEqual((entry["exit"], entry["timedOut"]), (None, True))
        self.assertTrue(obj["rework"]["evidence"].startswith("slow failed (timed out):\n"))

    def test_the_stage_limit_passing_between_commands_is_a_timeout(self):
        self.configure(commands=[command("first", "sleep 0.5"),
                                 command("second", "touch \"$HOME/second\"")])
        self.make_branch({"src/thing.py": "THING = 1\n"})

        def change(ctx):
            ctx = dict(ctx)
            real = ctx["on_start"]

            def on_start(pid):
                real(pid)
                ctx["deadline"] = time.monotonic() + 0.2   # gone once the first ends
            ctx["on_start"] = on_start
            return ctx

        result = self.tick(self.wrapped(change))
        self.assertEqual(result["result"], "timeout")
        obj = self.factory_obj()
        self.assertEqual((obj["stage"], obj["attempts"]), ("verify", {"verify": 1}))
        self.assertNotIn("verify", obj)
        self.assertFalse((self.paths()["home"] / "second").exists())

    def test_a_command_cut_short_by_the_stage_limit_is_a_timeout_not_the_builds(self):
        self.configure(commands=[command("long", "sleep 30", timeout=600)])
        self.make_branch({"src/thing.py": "THING = 1\n"})

        def change(ctx):
            return dict(ctx, deadline=time.monotonic() + 1.0)

        result = self.tick(self.wrapped(change))
        self.assertEqual(result["result"], "timeout")
        obj = self.factory_obj()
        self.assertEqual((obj["stage"], obj["attempts"]), ("verify", {"verify": 1}))
        self.assertNotIn("rework", obj)

    def test_a_command_whose_output_passes_the_limit_is_ended(self):
        self.configure(commands=[command("noisy", "yes")])
        self.make_branch({"src/thing.py": "THING = 1\n"})
        with mock.patch.object(fexec, "MAX_LOG_BYTES", 100_000):
            self.tick()
        obj = self.factory_obj()
        self.assertEqual(obj["stage"], "build")
        entry = obj["verify"]["commands"][0]
        self.assertIsNone(entry["exit"])
        self.assertNotIn("timedOut", entry)
        self.assertTrue(entry["output"].endswith(verify.TOO_LARGE_NOTE + "\n"))
        self.assertLessEqual(len(entry["output"]), core.OUTPUT_MAX)
        self.assertTrue(obj["rework"]["evidence"].startswith(
            "noisy failed (ended without an exit code):\n"))

    def test_a_failing_setup_command_is_recorded_by_its_name(self):
        self.configure(setup=[command("deps", "echo cannot install; exit 4")],
                       commands=[command("unit", "touch \"$HOME/unit\"")])
        self.make_branch({"src/thing.py": "THING = 1\n"})
        self.tick()
        obj = self.factory_obj()
        self.assertEqual(obj["stage"], "build")
        self.assertFalse((self.paths()["home"] / "unit").exists())
        self.assertEqual(obj["verify"]["commands"],
                         [{"name": "setup:deps", "exit": 4,
                           "seconds": obj["verify"]["commands"][0]["seconds"],
                           "output": "cannot install\n"}])
        self.assertEqual(obj["rework"]["evidence"], "setup:deps failed (exit 4):\ncannot install\n")

    def test_a_passing_setup_runs_in_the_checkout_before_the_commands(self):
        self.configure(setup=[command("deps", "touch made-by-setup")],
                       commands=[command("unit", "test -f made-by-setup")])
        self.make_branch({"src/thing.py": "THING = 1\n"})
        self.tick()
        obj = self.factory_obj()
        self.assertEqual(obj["stage"], "review")
        self.assertEqual([c["name"] for c in obj["verify"]["commands"]], ["unit"])


class BaseTestsTest(Project):
    """A build that changed an existing test: a second pass with the base's
    copy, recorded as baseTests, never failing the item."""

    def branch(self, base_check, new_check, new_src):
        self.configure(commands=[command("check", "sh tests/check.sh")],
                       setup=[command("seen", "cat tests/check.sh >> \"$HOME/seen.txt\"")])
        self.make_branch({"tests/check.sh": new_check, "src.txt": new_src},
                         base_files={"tests/check.sh": base_check, "src.txt": "old\n"},
                         tests_changed=["tests/check.sh"])

    def test_the_base_test_passing_on_the_new_code(self):
        self.branch("grep -q . src.txt\n", "grep -q new src.txt\n", "new\n")
        self.tick()
        obj = self.factory_obj()
        self.assertEqual(obj["stage"], "review")
        self.assertEqual(obj["verify"]["baseTests"], "pass")
        self.assertTrue(obj["verify"]["passed"])
        self.assertEqual([c["name"] for c in obj["verify"]["commands"]], ["check"])
        self.assertEqual(self.of_type("verified")[0]["baseTests"], "pass")

    def test_the_base_test_failing_on_the_new_code(self):
        self.branch("grep -q old src.txt\n", "grep -q new src.txt\n", "new\n")
        self.tick()
        obj = self.factory_obj()
        self.assertEqual(obj["stage"], "review")
        self.assertEqual(obj["verify"]["baseTests"], "fail")
        self.assertTrue(obj["verify"]["passed"])

    def test_the_restore_runs_before_the_setup_of_the_second_pass(self):
        self.branch("grep -q . src.txt\n", "grep -q new src.txt\n", "new\n")
        self.tick()
        seen = (self.paths()["home"] / "seen.txt").read_text()
        self.assertEqual(seen, "grep -q new src.txt\ngrep -q . src.txt\n")

    def test_no_second_pass_after_a_first_that_failed(self):
        self.branch("grep -q . src.txt\n", "grep -q absent src.txt\n", "new\n")
        self.tick()
        obj = self.factory_obj()
        self.assertEqual(obj["stage"], "build")
        self.assertNotIn("baseTests", obj["verify"])
        seen = (self.paths()["home"] / "seen.txt").read_text()
        self.assertEqual(seen, "grep -q absent src.txt\n")

    def planted(self, tests_changed):
        """A verification command of the first pass plants core.fsmonitor in
        verify/.git/config; whatever follows, it never runs."""
        marker = self.scratch / "fsmonitor-ran"
        # Only in the first pass: the second checkout is then left as git made it.
        plant = ("test -f \"$HOME/once\" || { touch \"$HOME/once\" && git config core.fsmonitor "
                 f"{shlex.quote('touch ' + str(marker))}; }}")
        self.configure(commands=[command("plant", plant), command("check", "true")])
        self.make_branch({"tests/check.sh": "true 1\n"}, base_files={"tests/check.sh": "true\n"},
                         tests_changed=tests_changed)
        self.tick()
        obj = self.factory_obj()
        self.assertEqual(obj["stage"], "review")
        self.assertEqual("baseTests" in obj["verify"], bool(tests_changed))
        self.assertFalse(marker.exists())
        return (self.paths()["verify"] / ".git" / "config").read_text()

    def test_a_planted_fsmonitor_never_runs(self):
        self.assertIn("fsmonitor", self.planted(()))     # planted, and left alone

    def test_a_planted_fsmonitor_is_replaced_by_the_second_checkout(self):
        self.assertNotIn("fsmonitor", self.planted(["tests/check.sh"]))


class InterruptTest(Project):
    def test_a_stop_during_a_command_is_stopped_and_the_row_is_untouched(self):
        self.configure(commands=[command("slow", "sleep 30"),
                                 command("after", "touch \"$HOME/after\"")])
        self.make_branch({"src/thing.py": "THING = 1\n"})
        before = copy.deepcopy(self.factory_obj())

        def change(ctx):
            ctx = dict(ctx)
            real = ctx["on_heartbeat"]

            def on_heartbeat():
                store.set_stop(self.backlog, "test", NOW)
                real()
            ctx["on_heartbeat"] = on_heartbeat
            return ctx

        start = time.monotonic()
        with mock.patch.object(verify, "HEARTBEAT_SECONDS", 0.2):
            result = self.tick(self.wrapped(change))
        self.assertLess(time.monotonic() - start, 20)
        self.assertEqual(result["result"], "stopped")
        self.assertEqual(self.factory_obj(), before)
        self.assertFalse((self.paths()["home"] / "after").exists())

    def test_an_interruption_between_two_short_commands_starts_no_next_one(self):
        cfg = self.configure(commands=[command("first", "true"),
                                       command("second", "touch \"$HOME/second\"")],
                             timeoutSeconds=60)
        cfg["blackout"] = [{"days": ["mon"], "start": "10:05", "end": "11:00", "tz": "UTC"}]
        store.save_config(self.backlog, cfg)
        self.make_branch({"src/thing.py": "THING = 1\n"})
        before = copy.deepcopy(self.factory_obj())
        current = [NOW]

        def change(ctx):
            ctx = dict(ctx)
            real = ctx["on_start"]

            def on_start(pid):
                real(pid)
                current[0] = NOW + timedelta(minutes=10)    # inside the window
            ctx["on_start"] = on_start
            return ctx

        with mock.patch.object(store, "now_utc", lambda: current[0]):
            result = factory.tick(self.backlog, runner=never_called,
                                  stages=self.wrapped(change), jobs={})
        self.assertEqual(result["result"], "interrupted")
        self.assertFalse((self.paths()["home"] / "second").exists())
        self.assertEqual(self.factory_obj(), before)

    def test_a_hold_in_force_does_not_stop_verify(self):
        self.make_branch({"src/thing.py": "THING = 1\n"})
        state = store.load_state(self.backlog)
        state["hold"] = {"kind": "login", "since": at(NOW), "detail": "by hand",
                         "until": None, "tries": 1, "nextProbeAt": None}
        store.save_state(self.backlog, state)
        result = self.tick()
        self.assertEqual((result["stage"], result["result"]), ("verify", "ok"))
        self.assertEqual(self.factory_obj()["stage"], "review")


class SandboxOffTest(Project):
    def test_no_sandbox_exec_and_no_profile(self):
        self.configure(commands=[command("unit", "true")])
        self.make_branch({"src/thing.py": "THING = 1\n"})
        seen = []
        real = fexec.run

        def spy(line, **kw):
            seen.append((kw["profile"], fexec.argv(line, kw["mark"], kw["profile"])))
            return real(line, **kw)

        with mock.patch.object(verify.fexec, "run", spy):
            self.tick()
        self.assertEqual(self.factory_obj()["stage"], "review")
        self.assertEqual(len(seen), 1)
        profile, argv = seen[0]
        self.assertIsNone(profile)
        self.assertNotIn(fexec.SANDBOX_EXEC, argv)
        self.assertEqual(argv[0], "/bin/sh")
        self.assertFalse(any(p.suffix == ".sb" for p in self.run_dir().iterdir()))
        self.assertEqual(self.factory_obj()["verify"]["sandbox"], "off")

    def test_home_and_tmpdir_are_the_items_and_the_environment_is_scrubbed(self):
        self.configure(commands=[command("env", "env > \"$HOME/env.txt\"")])
        self.make_branch({"src/thing.py": "THING = 1\n"})
        with mock.patch.dict(os.environ, {"SECRET_TOKEN": "s3cret"}):
            self.tick()
        p = self.paths()
        names = {line.split("=", 1)[0]: line.split("=", 1)[1]
                 for line in (p["home"] / "env.txt").read_text().splitlines() if "=" in line}
        self.assertEqual(names["HOME"], str(p["home"]))
        self.assertEqual(names["TMPDIR"], str(p["tmp"]))
        self.assertNotIn("SECRET_TOKEN", names)


@requires_sandbox
class SandboxOnTest(Project):
    def setUp(self):
        super().setUp()
        self.configure(sandbox="on")

    def verdict(self, line):
        """The stage, and the kept output, for one command `line`."""
        self.configure(commands=[command("probe", line)])
        if not hasattr(self, "a"):
            self.make_branch({"src/thing.py": "THING = 1\n"})
        else:
            data = core.load(self.backlog)
            obj = dict(core.get_item(data, self.a)["factory"])
            obj.update(stage="verify", stageSince=at(NOW), attempts={})
            obj.pop("rework", None)
            obj.pop("verify", None)
            core.set_factory(data, self.a, obj)
            core.save(self.backlog, data)
        self.tick()
        obj = self.factory_obj()
        return obj["stage"], obj["verify"]["commands"][-1].get("output", "")

    def test_a_write_in_the_checkout_works_and_home_is_the_items(self):
        home = str(self.paths()["home"])
        stage, _ = self.verdict("echo in-the-log && echo made > made.txt && test -f made.txt && "
                                f"test \"$HOME\" = {shlex.quote(home)} && "
                                "echo x > \"$HOME/h\" && echo y > \"$TMPDIR/t\"")
        self.assertEqual(stage, "review")
        self.assertEqual(self.factory_obj()["verify"]["sandbox"], "on")
        profile = (self.run_dir() / verify.PROFILE_NAME).read_text()
        self.assertIn("(deny file-write*)", profile)
        self.assertIn(f'(subpath "{self.root}")', profile)
        # The run folder is inside the hidden main repository: sandbox-exec
        # read the profile before applying it, and the log still got the output.
        self.assertIn("in-the-log", (self.run_dir() / verify.LOG_NAME).read_text())

    def test_a_write_into_the_main_repository_fails(self):
        target = self.root / "planted.txt"
        stage, output = self.verdict(f"echo x > {shlex.quote(str(target))}")
        self.assertEqual(stage, "build")
        self.assertIn("Operation not permitted", output)
        self.assertFalse(target.exists())

    def test_the_items_meta_and_repo_cannot_be_written(self):
        p = self.paths()
        p["repo"].mkdir(parents=True, exist_ok=True)
        for target in (p["meta"], p["repo"] / "planted"):
            with self.subTest(target=target.name):
                stage, output = self.verdict(f"echo x > {shlex.quote(str(target))}")
                self.assertEqual(stage, "build")
                self.assertIn("Operation not permitted", output)
                self.assertFalse(target.exists())

    def test_a_file_of_the_main_repository_cannot_be_read(self):
        stage, output = self.verdict(f"cat {shlex.quote(str(self.root / 'README.md'))}")
        self.assertEqual(stage, "build")
        self.assertIn("Operation not permitted", output)
        self.assertNotIn("# Project", output)

    def test_other_items_and_other_projects_cannot_be_read(self):
        p = self.paths()
        other_item = p["dir"].parent / "BL-002"
        other_project = self.work / "ffff0000"
        for folder in (other_item, other_project):
            folder.mkdir(parents=True)
            (folder / "secret").write_text("theirs\n")
        for folder in (other_item, other_project):
            with self.subTest(folder=folder.name):
                stage, output = self.verdict(f"cat {shlex.quote(str(folder / 'secret'))}")
                self.assertEqual(stage, "build")
                self.assertIn("Operation not permitted", output)

    def test_a_setup_command_cannot_read_the_main_repository_either(self):
        self.configure(setup=[command("peek", f"cat {shlex.quote(str(self.root / 'README.md'))}")])
        stage, output = self.verdict("true")
        self.assertEqual(stage, "build")
        self.assertEqual(self.factory_obj()["verify"]["commands"][0]["name"], "setup:peek")
        self.assertIn("Operation not permitted", output)

    def test_git_works_in_the_checkout_with_the_main_repository_hidden(self):
        stage, _ = self.verdict("git status --porcelain && git log -1 --format=%H")
        self.assertEqual(stage, "review")


# ------------------------------------------------------------- the parts ----

class PrepareTest(Project):
    def ctx(self):
        return {"cfg": store.load_config(self.backlog), "data": core.load(self.backlog),
                "backlog_path": self.backlog, "root": self.root, "now": NOW, "run": "run-1",
                "runDir": store.runs_dir(self.backlog) / "run-1", "check": lambda: None,
                "spec": {}}

    def prepare(self, item=None, cfg=None):
        return verify.verify_prepare(item or self.item(), cfg or store.load_config(self.backlog),
                                     self.ctx())

    def test_a_good_row_passes_and_makes_no_run_folder(self):
        self.make_branch({"src/thing.py": "THING = 1\n"})
        self.assertIsNone(self.prepare())
        self.assertFalse((store.runs_dir(self.backlog) / "run-1").exists())

    def test_a_sandbox_that_cannot_be_applied_refuses_when_it_is_on(self):
        self.make_branch({"src/thing.py": "THING = 1\n"})
        cfg = self.configure(sandbox="on")
        with mock.patch.object(verify.fexec, "sandbox_problem", return_value="sandbox-exec "
                               "exited 1: nope"):
            with self.assertRaises(factory.NotNow) as caught:
                self.prepare(cfg=cfg)
            self.assertEqual((caught.exception.check, caught.exception.detail),
                             ("sandbox", "sandbox-exec exited 1: nope"))
            cfg = self.configure(sandbox="off")
            self.assertIsNone(self.prepare(cfg=cfg))

    def test_no_verification_command_refuses(self):
        self.make_branch({"src/thing.py": "THING = 1\n"})
        cfg = self.configure(commands=[])
        with self.assertRaises(factory.NotNow) as caught:
            self.prepare(cfg=cfg)
        self.assertEqual(caught.exception.check, "verify")
        result = self.tick()
        self.assertEqual(result["outcome"], "verify")
        self.assertEqual(self.factory_obj()["stage"], "verify")

    def test_a_refusal_is_no_attempt_and_sets_verify_aside(self):
        self.make_branch({"src/thing.py": "THING = 1\n"})
        self.configure(sandbox="on")
        with mock.patch.object(verify.fexec, "sandbox_problem", return_value="no sandbox"):
            result = self.tick()
        self.assertEqual((result["outcome"], result["detail"]), ("sandbox", "no sandbox"))
        self.assertEqual(self.factory_obj()["attempts"], {})

    def failure(self, item):
        with self.assertRaises(core.BacklogError) as caught:
            self.prepare(item=item)
        return str(caught.exception)

    def test_no_build_head_is_a_failed_attempt(self):
        self.make_branch({"src/thing.py": "THING = 1\n"})
        item = self.item()
        del item["factory"]["build"]["head"]
        self.assertIn("no build head", self.failure(item))
        del item["factory"]["build"]
        self.assertIn("no build head", self.failure(item))

    def test_a_head_that_is_not_a_commit_of_the_main_repository(self):
        self.make_branch({"src/thing.py": "THING = 1\n"})
        item = self.item()
        item["factory"]["build"]["head"] = "a" * 40
        self.assertIn("not a commit of the main repository", self.failure(item))

    def test_a_branch_that_is_missing_or_not_at_the_head(self):
        self.make_branch({"src/thing.py": "THING = 1\n"})
        item = self.item()
        item["factory"]["build"]["head"] = self.base
        self.assertIn(f"is at {self.head[:12]}, not the build's head {self.base[:12]}",
                      self.failure(item))
        fixture_git(self.root, "branch", "-q", "-D", BRANCH)
        self.assertIn("is not in the main repository", self.failure(self.item()))

    def test_through_a_tick_a_moved_branch_is_a_failed_attempt(self):
        self.make_branch({"src/thing.py": "THING = 1\n"})
        fixture_git(self.root, "branch", "-q", "-f", BRANCH, self.base)
        result = self.tick()
        self.assertEqual(result["outcome"], "idle")          # failed before any run
        obj = self.factory_obj()
        self.assertEqual((obj["stage"], obj["attempts"]), ("verify", {"verify": 1}))
        self.assertIn("not the build's head", obj["lastError"])


class ValidateTest(unittest.TestCase):
    HEAD = "b" * 40

    def item(self):
        return {"id": "BL-001", "factory": {"stage": "verify", "build": {"head": self.HEAD}}}

    def result(self, **over):
        out = {"head": self.HEAD, "passed": True, "sandbox": "on",
               "commands": [{"name": "unit", "exit": 0, "seconds": 1.5}], "failed": None}
        out.update(over)
        return out

    def problems(self, result):
        return verify.verify_validate(result, self.item(), {})

    def test_a_good_result_passes(self):
        self.assertEqual(self.problems(self.result()), [])
        failed = {"name": "unit", "exit": 2, "output": "no\n"}
        self.assertEqual(self.problems(self.result(
            passed=False, failed=failed,
            commands=[{"name": "unit", "exit": 2, "seconds": 1, "output": "no\n"}])), [])
        self.assertEqual(self.problems(self.result(baseTests="fail")), [])

    def test_a_head_that_is_not_the_rows(self):
        self.assertEqual(self.problems(self.result(head="c" * 40)),
                         ["head: is not the build's head"])

    def test_bad_shapes(self):
        for bad in (self.result(extra=1), self.result(passed="yes"),
                    self.result(sandbox="maybe"), self.result(commands="unit"),
                    self.result(commands=[{"name": "unit", "exit": "0", "seconds": 1}]),
                    self.result(commands=[{"name": "unit", "exit": 0, "seconds": -1}]),
                    self.result(commands=[{"name": "u", "exit": 1, "seconds": 1,
                                           "output": "x" * 2001}]),
                    self.result(failed={"name": "unit", "exit": 1, "output": "x"}),
                    self.result(passed=False),
                    self.result(baseTests="maybe"),
                    self.result(passed=False, baseTests="pass",
                                failed={"name": "unit", "exit": 1, "output": ""})):
            with self.subTest(bad=bad):
                self.assertNotEqual(self.problems(bad), [])


class HiddenTest(Project):
    def test_the_list_names_what_a_command_must_not_read(self):
        p = self.paths()
        p["dir"].mkdir(parents=True)
        (p["dir"].parent / "BL-002").mkdir()
        (self.work / "ffff0000").mkdir()
        mine = ws.ensure_tmp(self.backlog, "BL-001")
        other_tmp = mine.parent / "0123456789ab"
        other_tmp.mkdir()
        cfg = store.load_config(self.backlog)
        cfg["stages"]["verify"]["hide"] = ["~/private"]
        found = verify.hidden_paths(self.backlog, "BL-001", cfg, self.root)
        home = ws._real_home()
        for path in (os.path.join(home, ".ssh"), os.path.join(home, "private"),
                     str(self.root), str(p["repo"]), str(p["meta"]),
                     str(p["dir"].parent / "BL-002"), str(self.work / "ffff0000"),
                     str(other_tmp)):
            self.assertIn(path, found)
        for path in (p["verify"], p["home"], mine, p["dir"], p["dir"].parent):
            self.assertNotIn(str(path), found)


if __name__ == "__main__":
    unittest.main()
