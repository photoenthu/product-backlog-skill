"""factory_verify: the verify stage. Code, not a model, checks out what the
build made (from the main repository, in folders nothing earlier could
write), runs the set-up commands and the verification commands there, and
for a build that changed existing tests runs them again with the base's
copies. On a git_project whose item carries a build record for a real
branch, with full ticks.

No model run is started: every tick passes a runner that fails the test if
it is called. The work and temporary roots are temporary folders in every
test (support.temporary_work_dir), and so is the machine folder. A test that
leaves a process behind on purpose records its pid and ends it in its
cleanup; the process also ends itself after a few seconds."""
import copy
import os
import re
import shlex
import shutil
import signal
import errno
import subprocess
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

import compat  # noqa: E402
import core  # noqa: E402
import factory  # noqa: E402
import factory_events as events  # noqa: E402
import factory_exec as fexec  # noqa: E402
import factory_git as fgit  # noqa: E402
import factory_stages as stages  # noqa: E402
import factory_store as store  # noqa: E402
import factory_verify as verify  # noqa: E402
import factory_workspace as ws  # noqa: E402
import support  # noqa: E402
from support import (allow_builds, fixture_git, git_project, requires_ps,  # noqa: E402
                     requires_sandbox, requires_unix, temporary_work_dir, unix_lines)

setUpModule, tearDownModule = allow_builds()
unix_lines()

NOW = datetime(2026, 12, 21, 10, 0, 0, tzinfo=timezone.utc)
BRANCH = "factory/BL-001-add-the-thing"
# In a build that changed tests/check.sh, the first pass sees "new" there and
# the second pass the base's "base": a command can tell the two apart.
FIRST_PASS = "grep -q new tests/check.sh"
SECOND_PASS = "grep -q base tests/check.sh"


def at(when):
    return store.iso(when)


def command(name, run, timeout=60):
    return {"name": name, "run": run, "timeoutSeconds": timeout}


def never_called(*args, **kwargs):
    raise AssertionError("the verify stage must not start a model run")


def leave_behind(script, seconds=8):
    """A shell line that starts a perl process in a session of its own,
    which prints CHILD=<pid> (to the verify log) and then runs `script`
    (perl) for at most `seconds`. The parent waits half a second so the
    child has left the command's process group before the group is ended.
    What it prints after its command has ended never reaches the log (the
    launcher has closed the pipe); it ignores SIGPIPE, so it lives on."""
    body = ("use POSIX; my $p = fork(); if ($p) { select(undef, undef, undef, 0.5); exit 0 } "
            "POSIX::setsid(); $SIG{PIPE} = 'IGNORE'; $| = 1; print \"CHILD=$$\\n\"; "
            f"my $end = time() + {seconds}; {script}")
    return "/usr/bin/perl -e " + shlex.quote(body)


def said(pid, seconds=5.0, until=None) -> str:
    """What a process left behind says through its own command line (perl's
    $0, read with ps: it has no other way out once the launcher closed the
    pipe), once `until(text)` holds or `seconds` have passed; "" when it is
    gone or is not one of the test's (it says "leftover ..."). Read only."""
    deadline = time.monotonic() + seconds
    text = ""
    while True:
        done = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True,
                              text=True, timeout=10)
        text = done.stdout.strip()
        text = text if text.startswith("leftover ") else ""
        if until is None or until(text) or time.monotonic() >= deadline:
            return text
        time.sleep(0.1)


def counted(text, name) -> int:
    found = re.search(rf"\b{name}=(\d+)", text)
    return int(found.group(1)) if found else 0


def not_found(test):
    """For the rest of `test`, the launcher finds no process left behind
    (factory_exec.end_left_behind ends nothing), as with one that replaced
    its own environment: the folders alone must hold against it."""
    patcher = mock.patch.object(fexec, "end_left_behind",
                                return_value={"ended": 0, "problem": None})
    patcher.start()
    test.addCleanup(patcher.stop)


def leave_running(ready, seconds=20) -> str:
    """A shell line that leaves a Python process running in a session of
    its own, with the line's environment, which makes `ready` (a path under
    the test's own folder) and ends itself after `seconds`; the line waits
    for `ready` and prints CHILD=<pid> (to the verify log)."""
    script = ("import os, subprocess, sys, time; "
              "p = subprocess.Popen([sys.executable, '-c', 'import sys, time; "
              "open(sys.argv[1], \"w\").close(); time.sleep(float(sys.argv[2]))', sys.argv[1], "
              "sys.argv[2]], start_new_session=True, stdin=subprocess.DEVNULL, "
              "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
              "until = time.time() + 10; "
              "[time.sleep(0.02) for _ in iter(lambda: os.path.exists(sys.argv[1]) "
              "or time.time() >= until, True)]; "
              "print('CHILD=%d' % p.pid, flush=True)")
    return " ".join(shlex.quote(x) for x in (sys.executable, "-c", script, str(ready),
                                              str(seconds)))


def running(pid, seconds=5) -> bool:
    """Whether `pid` is still a running process after up to `seconds` (one
    that has ended is not, reaped or not)."""
    until = time.time() + seconds
    while True:
        known = fexec._Procs().info(pid)
        if known is None or known[3]:
            return False
        if time.time() >= until:
            return True
        time.sleep(0.05)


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
        # Runs before the roots are removed: a command may have flagged a file.
        self.addCleanup(self.clear_flags)
        p = git_project(self)
        self.root, self.backlog = p["root"], p["backlog"]
        self.out = self.scratch / "out.txt"
        cfg = store.load_config(self.backlog)
        cfg.update(enabled=True, probe=dict(cfg["probe"], enabled=False))
        cfg["stages"]["build"]["mode"] = "on"
        cfg["stages"]["verify"]["sandbox"] = "off"
        cfg["stages"]["verify"]["commands"] = [command("tests", "true")]
        store.save_config(self.backlog, cfg)

    def clear_flags(self):
        if os.name == "nt":
            return                      # no flags there
        for root in (self.work, store.tmp_root()):
            subprocess.run(["/usr/bin/chflags", "-R", "0", str(root)], capture_output=True,
                           timeout=60)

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

    def make_branch(self, files, base_files=None, tests_changed=(), rework=None, remove=()):
        """The base (main, with `base_files` committed), the item's branch
        with one commit holding `files` (and `remove` deleted) on top of it,
        and the item at verify with its build record. Returns (base, head)."""
        if base_files:
            self.commit_on_main(base_files)
        base = fixture_git(self.root, "rev-parse", "HEAD").strip()
        fixture_git(self.root, "checkout", "-q", "-b", BRANCH)
        for path, text in files.items():
            full = self.root / path
            full.parent.mkdir(parents=True, exist_ok=True)
            full.write_text(text)
            fixture_git(self.root, "add", "--", path)
        for path in remove:
            fixture_git(self.root, "rm", "-q", "--", path)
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

    def changed_test(self, **kw):
        """A build that changed tests/check.sh from "base" to "new"."""
        return self.make_branch({"tests/check.sh": "new\n"},
                                base_files={"tests/check.sh": "base\n"},
                                tests_changed=["tests/check.sh"], **kw)

    @staticmethod
    def build_record(base, head, tests_changed):
        return {"at": at(NOW - timedelta(minutes=5)), "run": "r-build", "outcome": "built",
                "model": "sonnet", "complexity": "simple", "branch": BRANCH, "base": base,
                "head": head, "files": 1, "lines": 1, "classes": ["code"],
                "summary": "Added the thing.", "door": None, "testsChanged": tests_changed,
                "triedToPush": False, "denials": 0}

    def back_to_verify(self):
        """Put the item back at verify, as a new attempt would find it."""
        data = core.load(self.backlog)
        obj = dict(core.get_item(data, self.a)["factory"])
        obj.update(stage="verify", stageSince=at(NOW), attempts={})
        for key in ("rework", "verify", "parkedFrom", "parkedReason", "lastError"):
            obj.pop(key, None)
        core.set_factory(data, self.a, obj)
        core.save(self.backlog, data)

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

    def pass_dirs(self):
        verify_dir = self.paths()["verify"]
        return sorted(d for d in verify_dir.iterdir()) if verify_dir.is_dir() else []

    def pass_tmps(self):
        mine = store.item_tmp_dir(self.backlog, "BL-001")
        return sorted(p for p in mine.parent.iterdir() if p.name.startswith(mine.name + "."))

    def last_pass(self):
        """The folders of the stage's last pass: the only ones left."""
        dirs = self.pass_dirs()
        self.assertEqual(len(dirs), 1, dirs)
        tmps = self.pass_tmps()
        self.assertEqual([t.name.split(".")[-1] for t in tmps], [dirs[0].name])
        return {"dir": dirs[0], "checkout": dirs[0] / "checkout", "home": dirs[0] / "home",
                "tmp": tmps[0] / ws.PASS_TMP}

    def run_dirs(self):
        runs = store.runs_dir(self.backlog)
        return sorted(d for d in runs.iterdir() if d.is_dir()) if runs.exists() else []

    def run_dir(self):
        runs = self.run_dirs()
        self.assertEqual(len(runs), 1)
        return runs[0]

    def wrapped(self, change_ctx):
        """The real verify handler, whose run gets the context `change_ctx`
        returns for the engine's."""
        handler = dict(stages.STAGES["verify"])
        real = handler["run"]
        handler["run"] = lambda item, cfg, ctx: real(item, cfg, change_ctx(ctx))
        return {"verify": handler}

    def end_children(self):
        """End every process a command left behind on purpose (CHILD=<pid>
        in a verify log) and still running in this test's work root: the
        launcher may have ended it already, and its pid may be another
        process's by now."""
        procs, work = fexec._Procs(), os.fspath(self.work) + "/"
        for run in self.run_dirs():
            log = run / verify.LOG_NAME
            if not log.exists():
                continue
            for pid in re.findall(r"^CHILD=(\d+)$", log.read_text(errors="replace"), re.M):
                try:
                    known = procs.info(int(pid))
                    if known is None or known[3] or known[0] != os.getuid():
                        continue
                    cwd = procs.cwd(int(pid)) or ""
                    env = procs.environment(int(pid)) or []
                    if not (cwd + "/").startswith(work) and not any(
                            e.startswith(f"HOME={work}".encode()) for e in env):
                        continue
                    os.kill(int(pid), signal.SIGKILL)
                except OSError:
                    pass

    def wait_for_children(self, seconds=15):
        """Wait until every process a command left behind has ended."""
        deadline = time.monotonic() + seconds
        pids = []
        for run in self.run_dirs():
            log = run / verify.LOG_NAME
            if log.exists():
                pids += [int(p) for p in re.findall(r"^CHILD=(\d+)$", log.read_text(), re.M)]
        self.assertTrue(pids, "no process was left behind")
        for pid in pids:                # read only: no signal, not even 0
            while time.monotonic() < deadline:
                known = fexec._Procs().info(pid)
                if known is None or known[3]:
                    break
                time.sleep(0.1)
        return pids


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

    def test_a_cut_tail_loses_its_partial_first_line(self):
        rest = "\n" + "ok line\n" * 300
        # The review's two cases: a long account name cut in the middle, and
        # a home folder whose name has a space (one named "some person").
        for first in ("ampleaccount/Documents/Projects/secret/x.py",
                      "e person/Projects/secret/x.py"):
            with self.subTest(first=first):
                kept = verify.kept(first + rest, cut=True)
                self.assertNotIn("account", kept)
                self.assertNotIn("person", kept)
                self.assertTrue(kept.startswith("ok line\n"))
                # Not cut: the first line is whole, and stays.
                self.assertTrue(verify.kept(first + "\nok\n").startswith(first))

    def test_a_cut_tail_with_no_line_break_loses_its_first_word(self):
        self.assertEqual(verify.kept("ampleaccount/Projects/x.py and the rest", cut=True),
                         "and the rest")
        self.assertEqual(verify.kept("ampleaccount/Projects/x.py", cut=True), "")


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
        self.assertEqual(self.of_type("verify-leftover"), [])

    def test_the_checkout_is_the_build_head_and_the_operators_checkout_is_untouched(self):
        self.configure(commands=[command("head", "git rev-parse HEAD > \"$HOME/head.txt\"")])
        self.make_branch({"src/thing.py": "THING = 1\n"})
        self.tick()
        self.assertEqual(self.factory_obj()["stage"], "review")
        self.assertEqual((self.last_pass()["home"] / "head.txt").read_text().strip(), self.head)
        self.assertFalse((self.root / "src").exists())
        self.assertEqual(fixture_git(self.root, "branch", "--show-current").strip(), "main")


class FailTest(Project):
    def test_the_second_of_three_fails_the_third_does_not_run(self):
        self.configure(commands=[
            command("first", "echo one"),
            command("second", "python3 -c \"[print('line', i) for i in range(1000)]\"; "
                              "echo last words; exit 3"),
            command("third", "touch \"$HOME/third\"")])
        self.make_branch({"src/thing.py": "THING = 1\n"})
        result = self.tick()
        self.assertEqual(result["result"], "ok")
        obj = self.factory_obj()
        self.assertEqual(obj["stage"], "build")
        self.assertFalse((self.last_pass()["home"] / "third").exists())
        record = obj["verify"]
        self.assertFalse(record["passed"])
        self.assertEqual([c["name"] for c in record["commands"]], ["first", "second"])
        failed = record["commands"][1]
        self.assertEqual(failed["exit"], 3)
        self.assertLessEqual(len(failed["output"]), core.OUTPUT_MAX)
        self.assertGreater(len(failed["output"]), 1900)
        self.assertTrue(failed["output"].startswith("line "))     # whole lines only
        self.assertTrue(failed["output"].endswith("line 999\nlast words\n"))
        self.assertNotIn("output", record["commands"][0])
        rework = obj["rework"]
        self.assertEqual((rework["count"], rework["from"]), (1, "verify"))
        self.assertTrue(rework["evidence"].startswith("second failed (exit 3):\nline "))
        self.assertTrue(rework["evidence"].endswith("last words\n"))
        self.assertEqual(obj["attempts"].get("build", 0), 0)
        types = [e["type"] for e in reversed(events.recent(self.backlog, 50))
                 if e["type"] in ("verified", "sent-back-to-build")]
        self.assertEqual(types, ["verified", "sent-back-to-build"])
        self.assertFalse(self.of_type("verified")[0]["passed"])
        self.assertEqual(self.of_type("verified")[0]["failed"], "second")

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

    def test_a_failure_with_no_output_says_so(self):
        # The hand trial: "verify: env-check failed (exit 1):" ended on a bare colon.
        self.configure(commands=[command("env-check", "exit 1")])
        self.make_branch({"src/thing.py": "THING = 1\n"},
                         rework={"count": 1, "from": "review", "at": at(NOW),
                                 "evidence": "an earlier finding"})
        self.tick()
        obj = self.factory_obj()
        self.assertEqual(obj["parkedReason"], "verify: env-check failed (exit 1), with no output")
        self.assertEqual(obj["rework"]["evidence"], "env-check failed (exit 1), with no output")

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
        self.assertFalse((self.last_pass()["home"] / "second").exists())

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
        self.assertFalse((self.last_pass()["home"] / "unit").exists())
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
                       setup=[command("seen", f"cat tests/check.sh >> {self.out.as_posix()}")])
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
        self.assertEqual(self.of_type("verify-base-incomplete"), [])

    def test_the_base_test_failing_on_the_new_code(self):
        self.branch("grep -q old src.txt\n", "grep -q new src.txt\n", "new\n")
        self.tick()
        obj = self.factory_obj()
        self.assertEqual(obj["stage"], "review")
        self.assertEqual(obj["verify"]["baseTests"], "fail")
        self.assertTrue(obj["verify"]["passed"])
        self.assertEqual(self.of_type("verify-base-incomplete"), [])   # it ran, and failed

    def test_the_restore_runs_before_the_setup_of_the_second_pass(self):
        self.branch("grep -q . src.txt\n", "grep -q new src.txt\n", "new\n")
        self.tick()
        self.assertEqual(self.out.read_text(), "grep -q new src.txt\ngrep -q . src.txt\n")

    def test_no_second_pass_after_a_first_that_failed(self):
        self.branch("grep -q . src.txt\n", "grep -q absent src.txt\n", "new\n")
        self.tick()
        obj = self.factory_obj()
        self.assertEqual(obj["stage"], "build")
        self.assertNotIn("baseTests", obj["verify"])
        self.assertEqual(self.out.read_text(), "grep -q absent src.txt\n")

    def test_a_test_file_the_build_deleted_comes_back_in_the_second_pass(self):
        probe = (f"if test -f tests/old.sh; then echo present >> {self.out.as_posix()}; "
                 f"else echo absent >> {self.out.as_posix()}; fi")
        self.configure(commands=[command("probe", probe)])
        self.make_branch({"src.txt": "new\n"}, base_files={"tests/old.sh": "true\n"},
                         tests_changed=["tests/old.sh"], remove=["tests/old.sh"])
        self.tick()
        self.assertEqual(self.factory_obj()["verify"]["baseTests"], "pass")
        self.assertEqual(self.out.read_text(), "absent\npresent\n")

    def planted(self, tests_changed):
        """A verification command of the first pass plants core.fsmonitor in
        its checkout's .git/config; whatever follows, it never runs."""
        marker = self.scratch / "fsmonitor-ran"
        plant = (f"if {FIRST_PASS}; then git config core.fsmonitor "
                 f"{shlex.quote('touch ' + str(marker))}; fi")
        self.configure(commands=[command("plant", plant), command("check", "true")])
        if tests_changed:
            self.changed_test()
        else:
            self.make_branch({"tests/check.sh": "new\n"})
        self.tick()
        obj = self.factory_obj()
        self.assertEqual(obj["stage"], "review")
        self.assertEqual("baseTests" in obj["verify"], tests_changed)
        self.assertFalse(marker.exists())
        return (self.last_pass()["checkout"] / ".git" / "config").read_text()

    def test_a_planted_fsmonitor_never_runs(self):
        self.assertIn("fsmonitor", self.planted(False))     # planted, and left alone

    def test_a_planted_fsmonitor_is_not_in_the_second_checkout(self):
        self.assertNotIn("fsmonitor", self.planted(True))


class SecondPassNeverFailsTest(Project):
    """Whatever stops the second pass short (but a stop, an interruption or a
    SIGTERM), the item goes on with baseTests fail and an event saying why."""

    def outcome(self):
        obj = self.factory_obj()
        self.assertEqual(obj["stage"], "review")
        self.assertTrue(obj["verify"]["passed"])
        self.assertEqual(obj["verify"]["baseTests"], "fail")
        self.assertNotIn("rework", obj)
        self.assertEqual(obj["attempts"], {})
        found = self.of_type("verify-base-incomplete")
        self.assertEqual(len(found), 1)
        return found[0]["reason"]

    def test_a_command_past_its_own_limit(self):
        self.configure(commands=[command("unit", f"if {SECOND_PASS}; then sleep 30; fi",
                                         timeout=5)])
        self.changed_test()
        self.tick()
        self.assertEqual(self.outcome(), "unit passed its own time limit")

    def test_the_stage_running_out_of_time(self):
        self.configure(commands=[command("first", "sleep 0.6"), command("second", "true")])
        self.changed_test()
        starts = []

        def change(ctx):
            ctx = dict(ctx)
            real = ctx["on_start"]

            def on_start(pid):
                real(pid)
                starts.append(pid)
                if len(starts) == 3:            # the second pass's first command
                    ctx["deadline"] = time.monotonic() + 0.2
            ctx["on_start"] = on_start
            return ctx

        self.tick(self.wrapped(change))
        self.assertEqual(self.outcome(), "the stage's time ran out")
        self.assertEqual(len(starts), 3)

    def test_a_checkout_that_fails(self):
        self.changed_test()
        real = ws.new_pass
        calls = []

        def new_pass(*args, **kwargs):
            calls.append(kwargs.get("base"))
            if len(calls) == 2:
                raise fgit.GitError("other", "fetch went wrong")
            return real(*args, **kwargs)

        with mock.patch.object(verify.ws, "new_pass", new_pass):
            self.tick()
        self.assertEqual(calls, [None, self.base])
        self.assertIn("fetch went wrong", self.outcome())

    def test_a_restore_that_fails(self):
        self.changed_test()
        data = core.load(self.backlog)
        obj = dict(core.get_item(data, self.a)["factory"])
        obj["build"] = dict(obj["build"], testsChanged=["tests/not-at-the-base.sh"])
        core.set_factory(data, self.a, obj)
        core.save(self.backlog, data)
        self.tick()
        self.assertIn("not-at-the-base.sh", self.outcome())

    def test_a_setup_command_that_fails(self):
        self.configure(setup=[command("deps", f"if {SECOND_PASS}; then exit 3; fi")])
        self.changed_test()
        self.tick()
        self.assertEqual(self.outcome(), "set-up command deps failed")

    def test_a_stop_during_the_second_pass_is_still_stopped(self):
        self.configure(commands=[command("unit", f"if {SECOND_PASS}; then sleep 30; fi")])
        self.changed_test()
        before = copy.deepcopy(self.factory_obj())
        starts = []

        def change(ctx):
            ctx = dict(ctx)
            real = ctx["on_start"]

            def on_start(pid):
                real(pid)
                starts.append(pid)
                if len(starts) == 2:
                    store.set_stop(self.backlog, "test", NOW)
            ctx["on_start"] = on_start
            return ctx

        start = time.monotonic()
        with mock.patch.object(verify, "HEARTBEAT_SECONDS", 0.2):
            result = self.tick(self.wrapped(change))
        self.assertLess(time.monotonic() - start, 20)
        self.assertEqual(result["result"], "stopped")
        self.assertEqual(self.factory_obj(), before)
        self.assertEqual(self.of_type("verify-base-incomplete"), [])


class SecondPassEdgesTest(Project):
    def test_an_oserror_from_the_heartbeat_does_not_hide_a_stop(self):
        self.changed_test()
        before = copy.deepcopy(self.factory_obj())
        starts = []

        def change(ctx):
            ctx = dict(ctx)
            on_start, beat = ctx["on_start"], ctx["on_heartbeat"]

            def started(pid):
                on_start(pid)
                starts.append(pid)

            def heartbeat():
                if starts:                  # the second pass's first step
                    store.set_stop(self.backlog, "test", NOW)
                    raise OSError(28, "No space left on device")
                beat()
            ctx.update(on_start=started, on_heartbeat=heartbeat)
            return ctx

        result = self.tick(self.wrapped(change))
        self.assertEqual(result["result"], "stopped")
        self.assertEqual(self.factory_obj(), before)
        self.assertEqual(self.of_type("verify-base-incomplete"), [])

    def test_any_exception_in_the_second_pass_is_base_incomplete(self):
        self.changed_test()
        real = ws.new_pass

        def new_pass(*args, **kwargs):
            if kwargs.get("base") is not None:
                raise KeyError("a bug")
            return real(*args, **kwargs)

        with mock.patch.object(verify.ws, "new_pass", new_pass):
            self.tick()
        obj = self.factory_obj()
        self.assertEqual((obj["stage"], obj["verify"]["baseTests"]), ("review", "fail"))
        self.assertIn("KeyError", self.of_type("verify-base-incomplete")[0]["reason"])

    @requires_unix("a file's flags")
    def test_leftovers_a_second_pass_saw_before_it_raised_are_reported(self):
        self.configure(commands=[command("flag", f"if {FIRST_PASS}; then touch \"$HOME/stuck\" "
                                                 "&& chflags uchg \"$HOME/stuck\"; fi")])
        self.changed_test()
        data = core.load(self.backlog)
        obj = dict(core.get_item(data, self.a)["factory"])
        obj["build"] = dict(obj["build"], testsChanged=["tests/check.sh", "tests/none.sh"])
        core.set_factory(data, self.a, obj)
        core.save(self.backlog, data)
        with mock.patch.object(ws, "_clear_flags", lambda path: None):
            self.tick()
        obj = self.factory_obj()
        self.assertEqual((obj["stage"], obj["verify"]["baseTests"]), ("review", "fail"))
        self.assertIn("none.sh", self.of_type("verify-base-incomplete")[0]["reason"])
        found = self.of_type("verify-leftover")
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0]["left"][0].startswith("BL-001/verify/"), found[0]["left"])

    def test_an_output_of_exactly_the_kept_size_keeps_its_first_line(self):
        first = "first-line-whole"
        rest = fexec.TAIL_CHARS - len(first) - 1
        self.configure(commands=[command(
            "exact", f"printf '%s\\n%0{rest - 1}d\\n' {first} 0; exit 1")])
        self.make_branch({"src/thing.py": "THING = 1\n"})
        self.tick()
        output = self.factory_obj()["verify"]["commands"][0]["output"]
        self.assertEqual(len(output), fexec.TAIL_CHARS)
        self.assertTrue(output.startswith(first + "\n"), output[:40])


class FreshFoldersTest(Project):
    """Every pass, and every attempt, runs in new folders."""

    PROBE = ("if test -e \"$HOME/mark\" || test -e \"$TMPDIR/mark\"; then echo seen >> {out}; "
             "else echo fresh >> {out}; fi; touch \"$HOME/mark\" \"$TMPDIR/mark\"")

    def test_nothing_in_home_or_tmpdir_reaches_the_next_pass_or_attempt(self):
        self.configure(commands=[command("probe", self.PROBE.format(out=self.out.as_posix()))])
        self.changed_test()
        self.tick()
        self.assertEqual(self.factory_obj()["verify"]["baseTests"], "pass")
        first = self.last_pass()
        self.back_to_verify()
        self.tick(now=NOW + timedelta(minutes=10))
        self.assertEqual(self.out.read_text(), "fresh\n" * 4)
        later = self.last_pass()
        self.assertNotEqual(first["dir"], later["dir"])
        self.assertFalse(first["dir"].exists())
        self.assertFalse(first["tmp"].exists())
        self.assertFalse(first["tmp"].parent.exists())

    def test_each_pass_has_its_own_names_and_the_build_folders_are_left_alone(self):
        self.configure(commands=[command("where", f"echo \"$HOME $TMPDIR $PWD\" >> {self.out.as_posix()}")])
        self.changed_test()
        p = self.paths()
        attempt = ws.attempt_paths(self.backlog, "BL-001", ws.new_token())
        attempt["home"].mkdir(parents=True)
        (attempt["home"] / "build-file").write_text("the build's\n")
        self.tick()
        lines = self.out.read_text().splitlines()
        self.assertEqual(len(lines), 2)
        homes, tmps, cwds = zip(*(map(support.from_bash, line.split(" ")) for line in lines))
        self.assertEqual(len(set(homes)), 2)
        self.assertEqual(len(set(tmps)), 2)
        self.assertEqual(len(set(cwds)), 2)
        for home, tmp, cwd in zip(homes, tmps, cwds):
            token = Path(home).parent.name
            self.assertEqual(Path(home), p["verify"] / token / "home")
            self.assertEqual(os.path.realpath(cwd), str(p["verify"] / token / "checkout"))
            self.assertEqual(Path(tmp), ws._token_tmp(self.backlog, "BL-001", token))
            self.assertEqual(Path(tmp).name, ws.PASS_TMP)
            self.assertNotEqual(token, attempt["token"])
        self.assertEqual((attempt["home"] / "build-file").read_text(), "the build's\n")

    @requires_unix("a file's flags")
    def test_a_flagged_leftover_does_not_fail_the_next_pass(self):
        self.configure(commands=[command("flag", f"if {FIRST_PASS}; then "
                                                 "touch \"$HOME/stuck\" && "
                                                 "chflags uchg \"$HOME/stuck\" \"$HOME\"; fi")])
        self.changed_test()
        self.tick()
        obj = self.factory_obj()
        self.assertEqual((obj["stage"], obj["verify"]["baseTests"]), ("review", "pass"))
        self.last_pass()                        # the first pass's folders are gone
        self.assertEqual(self.of_type("verify-leftover"), [])

    @requires_unix("a file's flags")
    def test_a_leftover_that_cannot_be_removed_is_reported_and_fails_nothing(self):
        self.configure(commands=[command("flag", f"if {FIRST_PASS}; then "
                                                 "touch \"$HOME/stuck\" && "
                                                 "chflags uchg \"$HOME/stuck\" \"$HOME\"; fi")])
        self.changed_test()
        with mock.patch.object(ws, "_clear_flags", lambda path: None):
            self.tick()
        obj = self.factory_obj()
        self.assertEqual((obj["stage"], obj["verify"]["baseTests"]), ("review", "pass"))
        found = self.of_type("verify-leftover")
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0]["left"][0].startswith("BL-001/verify/"))
        self.assertEqual(len(self.pass_dirs()), 2)       # the leftover, and the second pass
        # remove() clears the flags and takes everything, the passes' tmps too.
        self.assertTrue(ws.remove(self.backlog, "BL-001"))
        self.assertFalse(self.paths()["dir"].exists())
        self.assertEqual(self.pass_tmps(), [])

    @requires_unix("ln -s copies in Git's Bash")
    def test_a_replaced_home_ends_the_pass_as_the_builds_failure(self):
        outside = self.scratch / "outside"
        outside.mkdir()
        swap = f"rm -rf \"$HOME\" && ln -s {shlex.quote(str(outside))} \"$HOME\""
        for commands in ([command("swap", swap), command("after", "touch \"$HOME/x\"")],
                         [command("swap", swap)]):
            with self.subTest(last=len(commands) == 1):
                self.configure(commands=commands)
                if hasattr(self, "a"):
                    self.back_to_verify()
                else:
                    self.make_branch({"src/thing.py": "THING = 1\n"})
                self.tick()
                obj = self.factory_obj()
                self.assertEqual(obj["stage"], "build")
                self.assertEqual(obj["verify"]["commands"][-1]["name"], verify.CHECK_NAME)
                self.assertTrue(obj["rework"]["evidence"].startswith(
                    "check:work-folders failed (a work folder was replaced):\n"
                    "a command replaced the work folder home (it is a link)"))
                self.assertEqual(list(outside.iterdir()), [])


@requires_sandbox
class LeftBehindTest(Project):
    """A process a command leaves behind keeps its sandbox: it can write
    only its own pass's folders, never the next pass's."""

    def setUp(self):
        super().setUp()
        self.configure(sandbox="on")
        self.addCleanup(self.end_children)
        not_found(self)

    def test_a_swapped_home_gives_the_second_pass_nothing(self):
        outside = self.scratch / "outside"
        outside.mkdir()
        go = self.scratch / "go"
        # Once the first pass has ended (the test writes `go` just before the
        # second pass starts), a process it left swaps its HOME for a link to
        # `outside`; the second pass then tries to write there.
        swap = leave_behind(
            f"while (time() < $end && ! -e {str(go)!r}) {{ select(undef, undef, undef, 0.05) }} "
            "system('/bin/rm', '-rf', $ENV{HOME}); "
            f"if (symlink({str(outside)!r}, $ENV{{HOME}})) {{ print \"SWAPPED\\n\" }}")
        write = (f"if {SECOND_PASS}; then echo x > {shlex.quote(str(outside / 'planted'))}; "
                 "fi")
        self.configure(commands=[command("swap", f"if {FIRST_PASS}; then {swap}; fi"),
                                 command("write", write)])
        self.changed_test()
        real, swapped = ws.new_pass, []

        def new_pass(*args, **kwargs):
            if self.pass_dirs():                # the second pass
                first_home = self.pass_dirs()[0] / "home"
                go.touch()
                deadline = time.monotonic() + 8
                while not first_home.is_symlink() and time.monotonic() < deadline:
                    time.sleep(0.05)
                swapped.append(first_home.is_symlink())
            return real(*args, **kwargs)

        with mock.patch.object(verify.ws, "new_pass", new_pass):
            self.tick()
        self.wait_for_children()
        self.assertEqual(swapped, [True])                  # it acted after its pass
        # ... and what it printed then never reached the log (review M11).
        self.assertNotIn("SWAPPED", (self.run_dir() / verify.LOG_NAME).read_text())
        obj = self.factory_obj()
        self.assertEqual(obj["stage"], "review")
        self.assertEqual(obj["verify"]["baseTests"], "fail")     # the write was refused
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual(self.of_type("verify-leftover"), [])    # the link went, not followed
        for profile in self.run_dir().glob("*.sb"):
            self.assertNotIn(str(outside), profile.read_text())

    @requires_ps
    def test_a_process_left_behind_cannot_plant_a_hook_in_the_next_checkout(self):
        marker = self.scratch / "hook-ran"
        verify_dir = self.paths()["verify"]
        hook = f"#!/bin/sh\\ntouch {marker}\\n"
        # It can neither list verify/ nor read the test's folders (both are
        # closed to it), so the second pass's token is chosen now and its
        # .git is named in the script; it tries it every moment. m3: it says
        # what it tried in its command line ($0, with the last errno), which
        # the test reads while the second pass's checkout exists.
        second = ws.new_token()
        git_dir = verify_dir / second / "checkout" / ".git"
        plant = leave_behind(
            "my ($tried, $planted, $denied, $errno) = (0, 0, 0, 0); "
            "while (time() < $end) { $tried++; "
            f"  my $git = {str(git_dir)!r}; "
            "  mkdir(\"$git/hooks\"); "
            "  if (open(my $f, '>', \"$git/hooks/post-checkout\")) { "
            f"    print $f \"{hook}\"; close($f); chmod(0755, \"$git/hooks/post-checkout\"); "
            "    $planted++ } else { $denied++; $errno = $! + 0 } "
            "  $0 = \"leftover tried=$tried planted=$planted denied=$denied errno=$errno\"; "
            "  select(undef, undef, undef, 0.05); }",
            seconds=30)
        self.configure(commands=[command("plant", f"if {FIRST_PASS}; then {plant}; fi")])
        self.changed_test()
        real, during = ws.new_pass, []

        def new_pass(*args, **kwargs):
            if kwargs.get("base") is None:
                return real(*args, **kwargs)
            kwargs["token"] = second                    # the second pass
            folders = real(*args, **kwargs)
            self.assertTrue((folders["checkout"] / ".git").is_dir())
            log = (self.run_dir() / verify.LOG_NAME).read_text()
            [pid] = [int(p) for p in re.findall(r"^CHILD=(\d+)$", log, re.M)]
            during.append(said(pid))
            time.sleep(0.5)                             # it tries before any command runs
            during.append(said(pid))
            return folders

        with mock.patch.object(verify.ws, "new_pass", new_pass):
            self.tick()
        self.end_children()
        self.wait_for_children()
        obj = self.factory_obj()
        self.assertEqual((obj["stage"], obj["verify"]["baseTests"]), ("review", "pass"))
        # It went on trying while the second pass's checkout existed, and
        # every try was refused by the sandbox: ENOENT (measured: the closed
        # work root hides the name itself, though .git is there) or EPERM.
        first, last = during
        self.assertGreater(counted(last, "tried"), counted(first, "tried"), during)
        self.assertEqual(counted(last, "planted"), 0, during)
        self.assertEqual(counted(last, "denied"), counted(last, "tried"), during)
        self.assertIn(counted(last, "errno"), (errno.ENOENT, errno.EPERM), during)
        # What it says once its command has ended never reaches the log (the
        # pipe is closed).
        self.assertNotIn("leftover", (self.run_dir() / verify.LOG_NAME).read_text())
        self.assertFalse((self.last_pass()["checkout"] / ".git" / "hooks"
                          / "post-checkout").exists())
        self.assertFalse(marker.exists())


@requires_sandbox
class ConfinedTest(Project):
    """A pass reads nothing in the temporary root or the work root but its
    own folders, whatever a process left behind makes there, and the
    launcher never resolves a name found there."""

    def setUp(self):
        super().setUp()
        self.configure(sandbox="on")
        self.addCleanup(self.end_children)
        not_found(self)
        self.linked = self.scratch / "linked"
        self.linked.mkdir()
        (self.linked / "secret").write_text("linked-secret\n")

    def test_links_planted_in_the_temporary_root_change_nothing_for_another_item(self):
        root = store.tmp_root()
        ws.ready_tmp_root(self.backlog)
        quoted = self.scratch / 'a"b'
        quoted.mkdir()
        (root / "ffffffffffff.aaaaaaaaaaaa").symlink_to("/")
        (root / "ffffffffffff.bbbbbbbbbbbb").symlink_to(quoted)
        (root / "ffffffffffff.cccccccccccc").mkdir()
        (root / "ffffffffffff.cccccccccccc" / "t").symlink_to(quoted)
        work_link = self.work / store.project_key(self.backlog) / "BL-077"
        work_link.parent.mkdir(parents=True)
        work_link.symlink_to(quoted)
        self.configure(commands=[command("tests", "echo fine")])
        self.changed_test()
        result = self.tick()
        self.assertEqual(result["result"], "ok")
        obj = self.factory_obj()
        self.assertEqual((obj["stage"], obj["verify"]["passed"], obj["verify"]["baseTests"]),
                         ("review", True, "pass"))
        for profile in self.run_dir().glob("*.sb"):
            text = profile.read_text()
            self.assertNotIn("ffffffffffff", text)
            self.assertNotIn("BL-077", text)
            self.assertNotIn('(subpath "/")', text)

    def test_a_process_left_behind_gives_the_second_pass_nothing_to_read(self):
        root = store.tmp_root()
        go = self.scratch / "go"
        old_file = self.scratch / "oldtmp"
        ws.ready_tmp_root(self.backlog)
        planted = root / "eeeeeeeeeeee.planted"
        planted.mkdir()
        (planted / "answer").write_text("planted-answer\n")
        (root / "eeeeeeeeeeee.link").symlink_to(self.linked)
        # Pass 1 leaves a process that, once pass 2's folders are made, makes
        # its old TMPDIR again with a file, a link and a listening socket.
        remake = leave_behind(
            f"use Socket; while (time() < $end && ! -e {str(go)!r}) "
            "{ select(undef, undef, undef, 0.05) } "
            "my $t = $ENV{TMPDIR}; mkdir($t); "
            "if (open(my $f, '>', \"$t/answer\")) { print $f \"from-pass-1\\n\"; close($f); "
            "print \"REMADE\\n\" } "
            f"symlink({str(self.linked)!r}, \"$t/link\"); "
            "socket(my $s, PF_UNIX, SOCK_STREAM, 0); "
            "if (bind($s, pack_sockaddr_un(\"$t/s\")) && listen($s, 5)) { "
            "  while (time() < $end) { my $r = ''; vec($r, fileno($s), 1) = 1; "
            "    if (select($r, undef, undef, 0.1)) { accept(my $c, $s); "
            "      print $c \"via-socket\\n\"; close($c) } } }")
        client = ("import socket, sys; c = socket.socket(socket.AF_UNIX); c.connect(sys.argv[1]); "
                  "print(c.recv(100).decode().strip())")
        read = (f"old=$(cat {shlex.quote(str(old_file))}); "
                f"R={shlex.quote(str(root))}; "
                "x=$(cat \"$old/answer\" 2>/dev/null) && echo \"READ-FILE $x\"; "
                "x=$(cat \"$old/link/secret\" 2>/dev/null) && echo \"READ-LINK $x\"; "
                f"x=$(python3 -c {shlex.quote(client)} \"$old/s\" 2>/dev/null) && echo \"READ-SOCKET $x\"; "
                "x=$(cat \"$R/eeeeeeeeeeee.planted/answer\" 2>/dev/null) && echo \"READ-PLANTED $x\"; "
                "x=$(cat \"$R/eeeeeeeeeeee.link/secret\" 2>/dev/null) && echo \"READ-PLANTED-LINK $x\"; "
                "ls \"$R\" >/dev/null 2>&1 && echo LISTED-ROOT; "
                f"ls {shlex.quote(str(self.work))} >/dev/null 2>&1 && echo LISTED-WORK; "
                "true")
        self.configure(commands=[
            command("left", f"if {FIRST_PASS}; then {remake}; else sleep 1.5; fi"),
            command("read", f"if {SECOND_PASS}; then {read}; fi")])
        self.changed_test()
        real, seen, starts = ws.new_pass, [], []

        def new_pass(*args, **kwargs):
            folders = real(*args, **kwargs)
            seen.append(folders)
            return folders

        def change(ctx):
            ctx = dict(ctx)
            on_start = ctx["on_start"]

            def started(pid):
                on_start(pid)
                starts.append(pid)
                if len(starts) == 3:            # pass 2's first command: its profile is set
                    old_file.write_text(str(seen[0]["tmp"]))
                    go.touch()
            ctx["on_start"] = started
            return ctx

        with mock.patch.object(verify.ws, "new_pass", new_pass):
            self.tick(self.wrapped(change))
        self.wait_for_children()
        log = (self.run_dir() / verify.LOG_NAME).read_text()
        obj = self.factory_obj()
        self.assertEqual((obj["stage"], obj["verify"]["baseTests"]), ("review", "pass"))
        for word in ("READ-FILE", "READ-LINK", "READ-SOCKET", "READ-PLANTED", "LISTED-ROOT",
                     "LISTED-WORK", "from-pass-1", "linked-secret", "via-socket",
                     "planted-answer"):
            self.assertNotIn(word, log)
        self.assertNotIn("REMADE", log)          # its old TMPDIR cannot be made again
        self.assertFalse(os.path.lexists(seen[0]["tmp"]))

    def test_the_passes_own_folders_still_work(self):
        line = ("cd \"$HOME\" && test \"$(pwd -P)\" = \"$HOME\" && touch h && "
                "cd \"$TMPDIR\" && test \"$(pwd -P)\" = \"$TMPDIR\" && touch t && "
                "python3 -c 'import os; assert os.getcwd() == os.path.realpath(\".\") == "
                "os.environ[\"TMPDIR\"]' && "
                "python3 -c 'from multiprocessing.connection import Listener, Client; "
                "l = Listener(); c = Client(l.address); print(\"socket ok\", l.address)' && "
                "cd \"$(dirname \"$HOME\")/checkout\" && "
                "test \"$(pwd -P)\" = \"$(dirname \"$HOME\")/checkout\" && "
                "/bin/sh -c 'pwd -P' >/dev/null && "
                "python3 -c 'import os; assert os.getcwd() == os.path.realpath(\".\")' && "
                "git status --porcelain && /usr/bin/env true && echo all-ok")
        self.configure(commands=[command("own", line)])
        self.changed_test()
        self.tick()
        obj = self.factory_obj()
        self.assertEqual((obj["stage"], obj["verify"].get("baseTests")), ("review", "pass"),
                         obj["verify"]["commands"])
        log = (self.run_dir() / verify.LOG_NAME).read_text()
        self.assertEqual(log.count("all-ok"), 2)
        self.assertEqual(log.count("socket ok"), 2)

    @requires_ps
    def test_a_process_left_behind_that_keeps_writing_does_not_stop_removal(self):
        writer = leave_behind(
            # A new name every moment (and the last one gone), so a removal that
            # lists the folder and then removes it nearly always finds a new one.
            "chdir($ENV{HOME}); my $i = 0; my $said = 0; while (time() < $end) { "
            "if (open(my $f, '>', \"f$i\")) { close($f); unlink('f' . ($i - 1)); $i++ } "
            "else { $said++; $0 = \"leftover refused=$said\"; "
            "select(undef, undef, undef, 0.01) } }",
            seconds=12)
        self.configure(commands=[command("writer", f"if {FIRST_PASS}; then {writer}; fi")])
        self.changed_test()
        self.tick()
        obj = self.factory_obj()
        self.assertEqual((obj["stage"], obj["verify"]["baseTests"]), ("review", "pass"))
        self.assertEqual(self.of_type("verify-leftover"), [])
        self.assertEqual(len(self.pass_dirs()), 1)
        pid = int(re.search(r"^CHILD=(\d+)$", (self.run_dir() / verify.LOG_NAME).read_text(),
                            re.M).group(1))
        known = fexec._Procs().info(pid)        # read, never signalled: still alive
        self.assertTrue(known is not None and not known[3])
        self.assertTrue(ws.remove(self.backlog, "BL-001"))
        self.assertFalse(self.paths()["dir"].exists())
        # m3: it went on trying, and was refused once its folder was gone.
        text = said(pid, until=lambda t: counted(t, "refused") > 0)
        self.end_children()
        self.wait_for_children()
        self.assertGreater(counted(text, "refused"), 0, text)


class LeftRunningTest(Project):
    """What a pass's commands leave running is ended at the end of the
    pass. Every such process is the test's own (a command it configured),
    carries the pass's HOME or works in the pass's folders, and ends itself
    after a short time; the cleanup ends it too (end_children)."""

    def setUp(self):
        super().setUp()
        self.addCleanup(self.end_children)

    def pids(self):
        log = (self.run_dir() / verify.LOG_NAME).read_text()
        return [int(p) for p in re.findall(r"^CHILD=(\d+)$", log, re.M)]

    @requires_ps
    def test_a_pass_ends_what_its_command_left_running(self):
        ready = self.scratch / "ready"
        self.configure(commands=[command("daemon", leave_running(ready))])
        self.make_branch({"src/thing.py": "THING = 1\n"})
        self.tick()
        self.assertTrue(ready.exists())
        self.assertEqual(self.factory_obj()["stage"], "review")
        [pid] = self.pids()
        self.assertFalse(running(pid))
        found = self.of_type("left-behind-ended")
        self.assertEqual([(e["item"], e["stage"], e["count"]) for e in found],
                         [("BL-001", "verify", 1)])
        self.assertEqual(set(found[0]) - {"ts", "type"}, {"item", "stage", "count"})

    @requires_ps
    def test_a_pass_cut_short_by_the_stages_time_still_ends_it(self):
        ready = self.scratch / "ready"
        self.configure(commands=[command("daemon", leave_running(ready) + "; sleep 30")])
        self.make_branch({"src/thing.py": "THING = 1\n"})

        def short(ctx):
            return dict(ctx, deadline=time.monotonic() + 4)

        self.tick(self.wrapped(short))
        self.assertEqual(self.factory_obj()["attempts"], {"verify": 1})   # the stage's timeout
        [pid] = self.pids()
        self.assertFalse(running(pid))
        self.assertEqual(len(self.of_type("left-behind-ended")), 1)

    @requires_ps
    @requires_sandbox
    def test_a_sandboxed_program_of_macoss_own_left_behind_is_ended(self):
        # perl's environment is not shown by the kernel: it is found by its
        # sandbox and its working folder, the pass's checkout.
        self.configure(sandbox="on", commands=[command("left", leave_behind(
            "while (time() < $end) { select(undef, undef, undef, 0.05) }", seconds=20))])
        self.make_branch({"src/thing.py": "THING = 1\n"})
        self.tick()
        [pid] = self.pids()
        self.assertFalse(running(pid))
        self.assertEqual([e["count"] for e in self.of_type("left-behind-ended")], [1])


@requires_sandbox
class HomeClosedTest(Project):
    """With the sandbox on, set-up and verification commands read nothing
    in the home folder but the tool folders on PATH and workspace.read: a
    stand-in home made by the test (real_home patched), the test's own
    folder that holds the main repository, as a home folder usually does.
    The verify log is in that repository's run folder, which the profile
    hides: a program that examines its own output still writes it."""

    def setUp(self):
        super().setUp()
        self.home = self.root.parent
        for folder in ("Documents/other", "tools/sdk"):
            (self.home / folder).mkdir(parents=True)
        (self.home / "Documents" / "other" / ".env").write_text("SECRET=1\n")
        (self.home / "tools" / "sdk" / "VERSION").write_text("sdk 1\n")
        patcher = mock.patch.object(ws, "real_home", return_value=str(self.home))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_set_up_and_verification_commands_cannot_read_it(self):
        secret = shlex.quote(str(self.home / "Documents" / "other" / ".env"))
        sdk = shlex.quote(str(self.home / "tools" / "sdk" / "VERSION"))
        read = f"! cat {secret} && cat {sdk}"
        if shutil.which("node"):
            read += " && node -e \"console.log('node-ok')\""
        cfg = self.configure(sandbox="on", setup=[command("deps", read)],
                             commands=[command("tests", read)])
        cfg["workspace"]["read"] = ["~/tools/sdk"]
        store.save_config(self.backlog, cfg)
        self.make_branch({"src/thing.py": "THING = 1\n"})
        self.tick()
        obj = self.factory_obj()
        self.assertEqual(obj["stage"], "review", obj.get("rework"))
        log = (self.run_dir() / verify.LOG_NAME).read_text()
        self.assertEqual(log.count("sdk 1"), 2)
        self.assertEqual(log.count("node-ok"), 2 if shutil.which("node") else 0)
        self.assertEqual(log.count("Operation not permitted"), 2)
        self.assertNotIn("SECRET", log)
        for profile in self.run_dir().glob("*.sb"):
            text = profile.read_text()
            self.assertIn(f'(deny file-read* (subpath "{self.home}"))', text)
            self.assertIn(f'(subpath "{self.home}/tools/sdk")', text)
            self.assertIn(f'(subpath "{self.root}")', text)        # the repository, hidden

    def test_a_set_up_failure_says_how_a_tool_is_opened(self):
        self.configure(sandbox="on", setup=[command("deps", "echo broke; exit 3")])
        self.make_branch({"src/thing.py": "THING = 1\n"})
        self.tick()
        obj = self.factory_obj()
        self.assertEqual(obj["stage"], "build")
        self.assertTrue(obj["rework"]["evidence"].endswith("\n" + ws.HOME_CLOSED_NOTE))
        self.assertTrue(obj["rework"]["evidence"].startswith("setup:deps failed (exit 3):"))
        self.assertNotIn(str(self.home), obj["rework"]["evidence"])


@requires_unix("the Mac's sandbox")
class ToolLinkTest(Project):
    """I-A: a program on PATH that is a link into a folder the profile
    closes, as `uv tool` and pipx make them: ~/.local/bin/tool into
    ~/.local/share/tool, in a stand-in home made by the test (real_home
    patched; the test's own folder holding the main repository) and on
    the PATH the commands get."""

    def setUp(self):
        super().setUp()
        self.home = self.root.parent
        target = self.home / ".local" / "share" / "tool" / "bin" / "tool"
        target.parent.mkdir(parents=True)
        target.write_text("#!/bin/sh\necho tool-ran\n")
        target.chmod(0o755)
        (self.home / ".local" / "bin").mkdir(parents=True)
        (self.home / ".local" / "bin" / "tool").symlink_to("../share/tool/bin/tool")
        for patcher in (mock.patch.object(ws, "real_home", return_value=str(self.home)),
                        mock.patch.dict(os.environ, {"PATH": f"{self.home}/.local/bin:"
                                                             + os.environ["PATH"]})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_prepare_names_the_folder_and_charges_nothing(self):
        for setup, commands, check in (([], [command("tests", "tool check .")], "verify"),
                                       ([command("deps", "tool sync")],
                                        [command("tests", "echo fine")], "setup")):
            with self.subTest(check=check):
                self.configure(sandbox="on", setup=setup, commands=commands)
                if not hasattr(self, "a"):
                    self.make_branch({"src/thing.py": "THING = 1\n"})
                with mock.patch.object(verify.fexec, "sandbox_problem", return_value=None):
                    result = self.tick()
                self.assertEqual((result["outcome"], result["detail"]),
                                 (check, 'tool on PATH (~/.local/bin/tool) is in a folder the sandbox '
                                         'closes: add "~/.local/share/tool" to workspace.read'))
                self.assertNotIn(str(self.home), result["detail"])
                obj = self.factory_obj()
                self.assertEqual((obj["stage"], obj["attempts"]), ("verify", {}))
                self.assertNotIn("rework", obj)
                self.assertEqual(self.run_dirs(), [])
        # With the sandbox off there is no profile, and nothing to refuse.
        self.configure(sandbox="off", setup=[], commands=[command("tests", "tool check .")])
        self.tick()
        self.assertEqual(self.factory_obj()["stage"], "review")

    @requires_sandbox
    def test_it_runs_once_the_folder_is_in_workspace_read(self):
        cfg = self.configure(sandbox="on", setup=[command("deps", "tool sync")],
                             commands=[command("tests", "tool check .")])
        cfg["workspace"]["read"] = ["~/.local/share/tool"]
        store.save_config(self.backlog, cfg)
        self.make_branch({"src/thing.py": "THING = 1\n"})
        self.tick()
        obj = self.factory_obj()
        self.assertEqual(obj["stage"], "review", obj.get("rework"))
        self.assertEqual((self.run_dir() / verify.LOG_NAME).read_text().count("tool-ran"), 2)

    @requires_sandbox
    def test_a_program_the_shell_cannot_run_says_how_a_tool_is_opened(self):
        # I-A 2: exit 127 (or 126) under a profile that closes the home folder.
        self.configure(sandbox="on", commands=[command("tests", "no-such-tool-here check")])
        self.make_branch({"src/thing.py": "THING = 1\n"})
        self.tick()
        evidence = self.factory_obj()["rework"]["evidence"]
        self.assertTrue(evidence.startswith("tests failed (exit 127):"), evidence)
        self.assertTrue(evidence.endswith("\n" + ws.HOME_CLOSED_NOTE), evidence)

    def test_the_note_is_only_for_126_and_127_with_the_sandbox_on(self):
        self.make_branch({"src/thing.py": "THING = 1\n"})
        cfg = store.load_config(self.backlog)
        for code, sandbox, noted in ((127, "on", True), (126, "on", True), (3, "on", False),
                                     (127, "off", False)):
            with self.subTest(code=code, sandbox=sandbox):
                result = {"head": self.head, "passed": False, "sandbox": sandbox,
                          "commands": [{"name": "tests", "exit": code, "seconds": 0.1,
                                        "output": "x"}],
                          "failed": {"name": "tests", "exit": code, "output": "x"}}
                answer = verify.verify_next(self.item(), result,
                                            {"now": NOW, "cfg": cfg, "run": "r-v"})
                evidence = answer["factory"]["rework"]["evidence"]
                self.assertIs(evidence.endswith("\n" + ws.HOME_CLOSED_NOTE), noted)


class InterruptTest(Project):
    def test_a_stop_during_a_command_is_stopped_and_the_row_is_untouched(self):
        self.configure(commands=[command("slow", "touch \"$HOME/started\"; sleep 30"),
                                 command("after", "touch \"$HOME/after\"")])
        self.make_branch({"src/thing.py": "THING = 1\n"})
        before = copy.deepcopy(self.factory_obj())

        def change(ctx):
            ctx = dict(ctx)
            real = ctx["on_heartbeat"]

            def on_heartbeat():
                # Once the pass's command runs: a stop while new_pass makes
                # the pass would end it there, and new_pass removes what it made.
                if any((d / "home" / "started").exists() for d in self.pass_dirs()):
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
        self.assertFalse((self.last_pass()["home"] / "after").exists())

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
        self.assertFalse((self.last_pass()["home"] / "second").exists())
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
        self.assertEqual(argv[0], compat.git_bash() if compat.WINDOWS else "/bin/sh")
        self.assertFalse(any(p.suffix == ".sb" for p in self.run_dir().iterdir()))
        self.assertEqual(self.factory_obj()["verify"]["sandbox"], "off")

    def test_home_and_tmpdir_are_the_passes_and_the_environment_is_scrubbed(self):
        self.configure(commands=[command("env", "env > \"$HOME/env.txt\"")])
        self.make_branch({"src/thing.py": "THING = 1\n"})
        with mock.patch.dict(os.environ, {"SECRET_TOKEN": "s3cret",
                                          "PATH": "relative/bin::" + os.environ["PATH"]}):
            self.tick()
        folders = self.last_pass()
        names = {line.split("=", 1)[0]: line.split("=", 1)[1]
                 for line in (folders["home"] / "env.txt").read_text().splitlines()
                 if "=" in line}
        self.assertEqual(support.from_bash(names["HOME"]), str(folders["home"]))
        self.assertEqual(support.from_bash(names["TMPDIR"]), str(folders["tmp"]))
        self.assertNotIn("SECRET_TOKEN", names)
        entries = names["PATH"].split(":")           # as the shell has it, on Windows too
        self.assertTrue(entries and all(e.startswith("/") for e in entries))


@requires_sandbox
class SandboxOnTest(Project):
    def setUp(self):
        super().setUp()
        self.configure(sandbox="on")

    def verdict(self, line, setup=None):
        """The stage, and the kept output, for one command `line`."""
        self.configure(commands=[command("probe", line)],
                       setup=[] if setup is None else setup)
        if not hasattr(self, "a"):
            self.make_branch({"src/thing.py": "THING = 1\n"})
        else:
            self.back_to_verify()
        self.tick()
        obj = self.factory_obj()
        return obj["stage"], obj["verify"]["commands"][-1].get("output", "")

    def test_a_write_in_the_checkout_works_and_home_is_the_passes(self):
        verify_dir = shlex.quote(str(self.paths()["verify"]))
        stage, _ = self.verdict("echo in-the-log && echo made > made.txt && test -f made.txt && "
                                f"case \"$HOME\" in {verify_dir}/*/home) ;; *) exit 9;; esac && "
                                "echo x > \"$HOME/h\" && echo y > \"$TMPDIR/t\"")
        self.assertEqual(stage, "review")
        self.assertEqual(self.factory_obj()["verify"]["sandbox"], "on")
        profiles = list(self.run_dir().glob("verify.*.sb"))
        self.assertEqual(len(profiles), 1)
        profile = profiles[0].read_text()
        self.assertIn("(deny file-write*)", profile)
        self.assertIn(f'(subpath "{self.root}")', profile)
        self.assertIn(str(self.last_pass()["checkout"]), profile)
        # The run folder is inside the hidden main repository: sandbox-exec
        # read the profile before applying it, and the log still got the output.
        self.assertIn("in-the-log", (self.run_dir() / verify.LOG_NAME).read_text())

    def test_a_write_into_the_main_repository_fails(self):
        target = self.root / "planted.txt"
        stage, output = self.verdict(f"echo x > {shlex.quote(str(target))}")
        self.assertEqual(stage, "build")
        self.assertIn("Operation not permitted", output)
        self.assertFalse(target.exists())

    def test_the_items_meta_build_attempt_and_verify_folder_cannot_be_written(self):
        p = self.paths()
        attempt = ws.attempt_paths(self.backlog, "BL-001", ws.new_token())
        for folder in (attempt["repo"], attempt["home"], p["collect"]):
            folder.mkdir(parents=True, exist_ok=True)
        for target in (p["meta"], attempt["repo"] / "planted", attempt["home"] / "planted",
                       p["build"] / "planted", p["collect"] / "planted",
                       p["verify"] / "planted"):
            with self.subTest(target=str(target.relative_to(p["dir"]))):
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
        self.verdict("true")
        # BL-002 is a real item whose stage keeps its work folder (the tick's
        # sweep removes a folder no item claims), at a stage behind BL-001's,
        # so it is not run first.
        data = core.load(self.backlog)
        other = core.add_item(data, name="Another thing", description="Another thing.",
                              priority="low")["id"]
        core.set_factory(data, other, {"stage": "build", "stageSince": at(NOW),
                                       "attempts": {}, "selectedAt": at(NOW)})
        core.save(self.backlog, data)
        self.assertEqual(other, "BL-002")
        other_item = p["dir"].parent / other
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
        readme = shlex.quote(str(self.root / "README.md"))
        stage, output = self.verdict("true", setup=[command("peek", f"cat {readme}")])
        self.assertEqual(stage, "build")
        self.assertEqual(self.factory_obj()["verify"]["commands"][0]["name"], "setup:peek")
        self.assertIn("Operation not permitted", output)

    def test_a_hidden_path_a_profile_cannot_hold_is_refused_by_the_config_without_the_path(self):
        # It used to be accepted and then fail every pass, one attempt each
        # (final reviews A, N1, and B). The config refuses it now, and one
        # that resolves to such a path waits (PrepareTest).
        with self.assertRaises(core.BacklogError) as caught:
            self.configure(hide=['/private/var/secret"name'])
        self.assertIn("config.stages.verify.hide[0]", str(caught.exception))
        self.assertNotIn("secret", str(caught.exception))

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

    @requires_unix("the Mac's sandbox")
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

    def test_a_relative_work_root_or_one_inside_the_repository_refuses_as_the_workspace(self):
        self.make_branch({"src/thing.py": "THING = 1\n"})
        for root, says in (("relative/work", "not an absolute path"),
                           (str(self.root / "work"), "inside the project's repository")):
            with self.subTest(root=root), \
                    mock.patch.dict(os.environ, {"BACKLOG_FACTORY_WORK_DIR": root}):
                with self.assertRaises(factory.NotNow) as caught:
                    self.prepare()
                self.assertEqual(caught.exception.check, "workspace")
                self.assertIn(says, caught.exception.detail)
                self.assertTrue(caught.exception.detail.endswith(
                    "or switch the verify stage off"), caught.exception.detail)
                self.assertNotIn(str(self.root), caught.exception.detail)
        self.assertIsNone(self.prepare())

    def test_a_relative_temporary_root_is_refused_before_anything_is_made(self):
        # m35: ready_tmp_root would make it relative to the launcher's folder.
        self.make_branch({"src/thing.py": "THING = 1\n"})
        relative = f"relative-tmp-root-{os.getpid()}/tmp"
        with mock.patch.dict(os.environ, {store.TMP_ENV: relative}):
            with self.assertRaises(factory.NotNow) as caught:
                self.prepare()
        self.assertEqual(caught.exception.check, "workspace")
        self.assertIn("temporary root is not an absolute path", caught.exception.detail)
        self.assertFalse(os.path.lexists(relative.split("/")[0]))

    @requires_unix("the Mac's sandbox")
    def test_a_hidden_path_no_profile_can_name_refuses_as_verify_not_as_an_attempt(self):
        # Final review A, N1: the config holds a clean entry, but it resolves
        # to a path with a double quote, which a profile cannot hold.
        self.make_branch({"src/thing.py": "THING = 1\n"})
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        odd = Path(os.path.realpath(folder.name)) / 'a"b'
        odd.mkdir()
        link = Path(os.path.realpath(folder.name)) / "plain"
        link.symlink_to(odd)
        cfg = self.configure(sandbox="on")
        cfg["stages"]["verify"]["hide"] = [str(link)]
        self.assertEqual(store.validate_config(cfg), [])
        with mock.patch.object(verify.fexec, "sandbox_problem", return_value=None), \
                mock.patch.object(verify.ws, "program_problem", return_value=None):
            with self.assertRaises(factory.NotNow) as caught:
                self.prepare(cfg=cfg)
        self.assertEqual(caught.exception.check, "verify")
        self.assertIn("stages.verify.hide", caught.exception.detail)
        self.assertNotIn(folder.name, caught.exception.detail)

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
        name = "shell" if os.name == "nt" else "sandbox"
        with mock.patch.object(verify.fexec, name + "_problem", return_value="not here"):
            result = self.tick()
        self.assertEqual((result["outcome"], result["detail"]), (name, "not here"))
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
        self.assertEqual(self.problems(self.result(baseTests="fail", baseIncomplete="why",
                                                   leftovers=["BL-001/verify/x: busy"])), [])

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
                                failed={"name": "unit", "exit": 1, "output": ""}),
                    self.result(baseTests="pass", baseIncomplete="why"),
                    self.result(baseIncomplete="why"),
                    self.result(baseTests="fail", baseIncomplete="x" * 301),
                    self.result(leftovers=[]), self.result(leftovers=["x"] * 21),
                    self.result(leftovers=[3])):
            with self.subTest(bad=bad):
                self.assertNotEqual(self.problems(bad), [])


@requires_unix("the Mac's sandbox")
class HiddenTest(Project):
    def test_the_list_is_the_secrets_the_hide_list_and_the_main_repository(self):
        cfg = store.load_config(self.backlog)
        cfg["stages"]["verify"]["hide"] = ["~/private"]
        home = ws.real_home()
        self.assertEqual(verify.hidden_paths(cfg, self.root),
                         fexec.hidden(home, ["~/private", str(self.root)]))

    @requires_sandbox
    def test_the_profile_closes_both_roots_but_the_passes_own_folders(self):
        self.configure(sandbox="on", hide=["~/private"])
        self.make_branch({"src/thing.py": "THING = 1\n"})
        p = self.paths()
        (self.work / "ffff0000").mkdir()
        (store.tmp_root()).mkdir(exist_ok=True)
        (store.tmp_root() / "0123456789ab").mkdir()
        self.tick()
        self.assertEqual(self.factory_obj()["stage"], "review")
        folders = self.last_pass()
        text = next(self.run_dir().glob("verify.*.sb")).read_text()
        work, tmp = os.path.realpath(self.work), os.path.realpath(store.tmp_root())
        self.assertIn(f'(deny file-read* (subpath "{work}") (subpath "{tmp}"))', text)
        lookups = [work, tmp, str(p["dir"].parent), str(p["dir"]), str(p["verify"]),
                   str(folders["dir"]), str(folders["tmp"].parent)]
        self.assertIn("(allow file-read-metadata "
                      + " ".join(f'(literal "{x}")' for x in lookups) + ")", text)
        own = [folders["checkout"], folders["home"], folders["tmp"]]
        self.assertIn("(allow file-read* " + " ".join(f'(subpath "{x}")' for x in own) + ")",
                      text)
        for name in ("ffff0000", "0123456789ab", "BL-002"):
            self.assertNotIn(name, text)
        self.assertIn(f'(subpath "{os.path.realpath(self.root)}")', text)
        self.assertIn(os.path.join(ws.real_home(), "private"), text)
        # The hidden paths come after the confine rules, so they win.
        self.assertLess(text.index("(allow file-read* (subpath"),
                        text.index(f'(subpath "{os.path.realpath(self.root)}")'))


if __name__ == "__main__":
    unittest.main()
