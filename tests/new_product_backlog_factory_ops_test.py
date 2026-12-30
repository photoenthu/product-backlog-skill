"""factory: stop, resume, set_stage, leave and the status projection."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))     # support

import copy
import json
import signal
import subprocess
import os
import sys
import tempfile
import time
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))     # support

# A test process can never start the real claude: see factory_runner.NO_REAL_RUNS_ENV.
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import core  # noqa: E402
import factory  # noqa: E402
import factory_asks as asks  # noqa: E402
import factory_events as events  # noqa: E402
import factory_machine as machine  # noqa: E402
import factory_store as store  # noqa: E402
from support import fixture_git, git_project, group_gone, requires_ps, temporary_work_dir, requires_unix  # noqa: E402
import support  # noqa: E402

NOW = datetime(2026, 12, 14, 15, 0, 0, tzinfo=timezone.utc)   # a Monday; 10:00 in New York
MARKET = [{"days": ["mon", "tue", "wed", "thu", "fri"], "start": "09:30", "end": "16:00",
           "tz": "America/New_York"}]
USAGE = {"claude-haiku-5-5": {"inputTokens": 3, "outputTokens": 1, "cacheReadInputTokens": 0,
                              "cacheCreationInputTokens": 9, "costUSD": 0.01}}
SLEEPER = [sys.executable, "-c", "import time; time.sleep(60)"]
SID = "3f2b8c1e-6a4d-4e0b-9c57-1d2e3f4a5b6c"
OTHER_SID = "9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d"
GROOM = {"at": "2026-12-14T15:00:00Z", "run": "r-1", "verdict": "stands",
         "summary": "Still valid."}
TRIAGE = {"at": "2026-12-14T15:10:00Z", "run": "r-2", "route": "hands-off"}
HEAD = "2" * 40
EXECUTION = {
    "build": {"at": "2026-12-14T14:00:00Z", "run": "r-3", "outcome": "built", "model": "opus",
              "branch": "factory/BL-001-a", "base": "1" * 40, "head": HEAD, "door": None,
              "testsChanged": [], "triedToPush": False},
    "verify": {"at": "2026-12-14T14:10:00Z", "run": "r-4", "head": HEAD, "passed": True},
    "reviewed": {"at": "2026-12-14T14:20:00Z", "run": "r-5", "head": HEAD, "verdict": "pass",
                 "model": "fable"},
    "rework": {"count": 1, "from": "verify", "at": "2026-12-14T13:00:00Z",
               "evidence": "a test failed"},
    "pr": {"state": "open", "since": "2026-12-14T14:30:00Z", "branch": "factory/BL-001-a",
           "base": "main", "number": 4, "url": "https://github.com/o/r/pull/4", "head": HEAD,
           "who": "operator", "why": ["mode"]}}


class Project(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name).resolve()
        self.path = self.root / "docs" / "backlog" / "product-backlog.json"
        core.init(self.path)
        # status() reads the machine's meter: never the real folder.
        self._machine_before = os.environ.get(machine.ENV)
        os.environ[machine.ENV] = str(self.root / "machine")

    def tearDown(self):
        if self._machine_before is None:
            os.environ.pop(machine.ENV, None)
        else:
            os.environ[machine.ENV] = self._machine_before
        self._dir.cleanup()

    def add(self, name, priority="medium"):
        data = core.load(self.path)
        item = core.add_item(data, name=name, priority=priority)
        core.save(self.path, data)
        return item["id"]

    def item(self, item_id):
        return core.get_item(core.load(self.path), item_id)

    def types(self):
        return [e["type"] for e in reversed(events.recent(self.path, 200))]

    def record_run(self, pid, started_at, timeout, session_id="x"):
        state = store.load_state(self.path)
        state["run"] = {"id": "r", "stage": "probe", "item": None, "startedAt": started_at,
                        "heartbeat": started_at, "pid": pid, "timeoutSeconds": timeout,
                        "sessionId": session_id}
        store.save_state(self.path, state)


class StopTest(Project):
    def test_stop_and_resume(self):
        self.assertEqual(factory.stop(self.path, "editor", NOW),
                         {"stopped": True, "killed": False})
        self.assertEqual(store.stopped(self.path),
                         {"at": "2026-12-14T15:00:00Z", "by": "editor"})
        self.assertEqual(factory.resume(self.path, "editor", NOW),
                         {"stopped": False, "cleared": True, "holdCleared": False,
                          "busy": False, "hold": None, "overdue": 0,
                          "everywhere": False})
        self.assertEqual(factory.resume(self.path, "editor", NOW),
                         {"stopped": False, "cleared": False, "holdCleared": False,
                          "busy": False, "hold": None, "overdue": 0,
                          "everywhere": False})
        self.assertIsNone(store.stopped(self.path))
        self.assertEqual(self.types(), ["stopped", "resumed"])

    def test_resume_clears_the_stop_for_every_factory_on_the_computer(self):
        store.set_machine_stop("telegram", NOW)
        self.assertEqual(store.stopped(self.path)["everywhere"], True)
        self.assertEqual(factory.resume(self.path, "cli", NOW),
                         {"stopped": False, "cleared": True, "holdCleared": False,
                          "busy": False, "hold": None, "overdue": 0, "everywhere": True})
        self.assertIsNone(store.machine_stopped())
        self.assertIsNone(store.stopped(self.path))
        resumed = [e for e in events.recent(self.path, 50) if e["type"] == "resumed"]
        self.assertEqual([(e["by"], e["everywhere"]) for e in resumed], [("cli", True)])
        self.assertEqual(factory.resume(self.path, "cli", NOW)["everywhere"], False)

    def test_resume_clears_both_stops_at_once(self):
        factory.stop(self.path, "editor", NOW)
        store.set_machine_stop("telegram", NOW)
        result = factory.resume(self.path, "cli", NOW)
        self.assertEqual((result["cleared"], result["everywhere"]), (True, True))
        self.assertIsNone(store.stopped(self.path))
        self.assertEqual(self.types(), ["stopped", "resumed"])

    def test_the_projects_own_stop_is_not_everywhere(self):
        factory.stop(self.path, "editor", NOW)
        self.assertEqual(factory.resume(self.path, "cli", NOW)["everywhere"], False)

    def test_a_machine_stop_that_cannot_be_removed_is_one_clear_error(self):
        store.set_stop(self.path, "editor", NOW)
        (machine.machine_dir() / "stop").mkdir(parents=True)
        with self.assertRaises(core.BacklogError) as ctx:
            factory.resume(self.path, "cli", NOW)
        self.assertIn(str(machine.machine_dir() / "stop"), str(ctx.exception))
        self.assertEqual(store.stopped(self.path), {"at": None, "by": "file", "everywhere": True})
        self.assertEqual(self.types(), ["resumed"])       # the project's own stop was cleared

    def test_status_says_the_stop_applies_everywhere(self):
        store.set_machine_stop("telegram", NOW)
        self.assertEqual(factory.status(self.path, NOW)["stopped"],
                         {"at": "2026-12-14T15:00:00Z", "by": "telegram", "everywhere": True})
        self.assertEqual(factory.stop_summary(factory.status(self.path, NOW)["stopped"]),
                         "stopped by telegram (the stop applies to every factory on this "
                         "computer)")
        self.assertEqual(factory.stop_summary({"at": None, "by": "editor"}), "stopped by editor")

    def put_hold(self, kind, **extra):
        state = store.load_state(self.path)
        state["hold"] = dict({"kind": kind, "since": store.iso(NOW), "detail": "d",
                              "until": None, "nextProbeAt": None, "tries": 1}, **extra)
        store.save_state(self.path, state)

    def test_resume_clears_a_hold_only_the_operator_can_end(self):
        for kind in ("api-billing", "overage", "connectors"):
            with self.subTest(kind=kind):
                self.put_hold(kind)
                hold = store.load_state(self.path)["hold"]
                self.assertEqual(factory.resume(self.path, "editor", NOW),
                                 {"stopped": False, "cleared": False, "holdCleared": True,
                                  "busy": False, "hold": hold, "overdue": 0,
                                  "everywhere": False})
                self.assertIsNone(store.load_state(self.path)["hold"])
        cleared = [e for e in events.recent(self.path, 50) if e["type"] == "hold-cleared"]
        self.assertEqual(sorted((e["kind"], e["by"]) for e in cleared),
                         [("api-billing", "editor"), ("connectors", "editor"),
                          ("overage", "editor")])

    def test_resume_leaves_a_hold_a_probe_ends(self):
        self.put_hold("login")
        self.assertEqual(factory.resume(self.path, "editor", NOW)["holdCleared"], False)
        self.assertEqual(store.load_state(self.path)["hold"]["kind"], "login")
        self.assertNotIn("hold-cleared", self.types())

    def test_resume_ends_a_probe_hold_that_carries_a_model(self):
        for kind in ("limit", "login", "start", "service"):
            with self.subTest(kind=kind):
                self.put_hold(kind, model="claude-fable-5-2", item="BL-001", stage="groom")
                state = store.load_state(self.path)
                state["heldItems"] = {"BL-001": {"kind": kind, "count": 2},
                                      "BL-002": {"kind": "login", "count": 1}}
                store.save_state(self.path, state)
                result = factory.resume(self.path, "cli", NOW)
                self.assertEqual((result["holdCleared"], result["hold"]["model"]),
                                 (True, "claude-fable-5-2"))
                state = store.load_state(self.path)
                self.assertIsNone(state["hold"])
                # Nothing is charged for a hold the operator ended.
                self.assertEqual(state["heldItems"], {"BL-002": {"kind": "login", "count": 1}})
        cleared = [(e["kind"], e["by"]) for e in events.recent(self.path, 50)
                   if e["type"] == "hold-cleared"]
        self.assertEqual(sorted(cleared), [("limit", "cli"), ("login", "cli"),
                                           ("service", "cli"), ("start", "cli")])

    def test_resume_leaves_a_probe_hold_whose_model_is_not_a_model(self):
        for model in (None, "", "--no-such-flag"):
            with self.subTest(model=model):
                self.put_hold("login", model=model)
                self.assertFalse(factory.resume(self.path, "editor", NOW)["holdCleared"])
                self.assertEqual(store.load_state(self.path)["hold"]["kind"], "login")

    def test_resume_while_a_tick_holds_the_lock_is_busy(self):
        self.put_hold("connectors")
        store.set_stop(self.path, "editor", NOW)
        with mock.patch.object(factory, "RESUME_LOCK_PAUSE", 0):
            with store.tick_lock(self.path) as held:
                self.assertTrue(held)
                result = factory.resume(self.path, "editor", NOW)
        self.assertEqual(result, {"stopped": False, "cleared": True, "holdCleared": False,
                                  "busy": True, "hold": None, "overdue": 0,
                                  "everywhere": False})
        self.assertEqual(store.load_state(self.path)["hold"]["kind"], "connectors")
        self.assertIsNone(store.stopped(self.path))       # the stop switch is still cleared

    def test_resume_with_no_hold_to_clear_does_not_wait_for_a_running_tick(self):
        store.set_stop(self.path, "editor", NOW)
        for kind in (None, "login"):            # no hold; a hold only a probe ends
            with self.subTest(kind=kind):
                if kind:
                    self.put_hold(kind)
                with store.tick_lock(self.path) as held:
                    self.assertTrue(held)
                    started = time.monotonic()
                    result = factory.resume(self.path, "editor", NOW)
                    took = time.monotonic() - started
                self.assertEqual((result["holdCleared"], result["busy"]), (False, False))
                self.assertLess(took, 0.5)
        self.assertIsNone(store.stopped(self.path))
        self.assertEqual(store.load_state(self.path)["hold"]["kind"], "login")

    def test_resume_clears_a_hold_of_an_unknown_kind(self):
        self.put_hold("nonsense")           # a hand edit: nothing else would ever clear it
        self.assertEqual(factory.resume(self.path, "editor", NOW)["holdCleared"], True)
        self.assertIsNone(store.load_state(self.path)["hold"])
        cleared = [(e["kind"], e["by"]) for e in events.recent(self.path, 50)
                   if e["type"] == "hold-cleared"]
        self.assertEqual(cleared, [("nonsense", "editor")])

    def put_overdue(self, mode, reversible=True, enabled=True):
        cfg = store.load_config(self.path)
        cfg["enabled"] = enabled
        cfg["stages"]["questions"]["mode"] = mode
        store.save_config(self.path, cfg)
        data = core.load(self.path)
        item = core.add_item(data, name="Export the report")
        core.set_factory(data, item["id"], {
            "stage": "decide", "stageSince": store.iso(NOW), "attempts": {},
            "questions": {"at": store.iso(NOW), "run": "r-q", "screenedAt": store.iso(NOW),
                          "screenRun": "r-s", "asked": 1, "assumed": 0, "answered": 0,
                          "dropped": 0},     # the screen placed it: it takes defaults
            "decisions": [{"id": "Q1", "question": "Which format?",
                           "options": [{"key": "a", "label": "CSV", "leadsTo": "A sheet."},
                                       {"key": "b", "label": "JSON", "leadsTo": "Tools."}],
                           "recommended": "a", "reversible": reversible,
                           "door": None if reversible else "money",
                           "raisedAt": store.iso(NOW), "raisedBy": "factory",
                           "deadline": store.iso(NOW + timedelta(hours=1))
                           if reversible else None}]})
        core.save(self.path, data)

    def test_resume_says_how_many_decisions_the_next_tick_settles(self):
        self.put_overdue("on")
        self.put_overdue("on", reversible=False)
        store.set_stop(self.path, "editor", NOW)
        later = NOW + timedelta(hours=2)
        self.assertEqual(factory.resume(self.path, "editor", later)["overdue"], 1)
        self.assertEqual(factory.resume(self.path, "editor", NOW)["overdue"], 0)

    def test_resume_counts_no_overdue_decision_while_the_factory_is_switched_off(self):
        self.put_overdue("on", enabled=False)
        store.set_stop(self.path, "editor", NOW)
        self.assertEqual(factory.resume(self.path, "editor", NOW + timedelta(hours=2))["overdue"],
                         0)

    def test_resume_counts_no_overdue_decision_unless_the_mode_is_on(self):
        for mode in ("report", "off"):
            with self.subTest(mode=mode):
                self.put_overdue(mode)
                self.assertEqual(
                    factory.resume(self.path, "editor", NOW + timedelta(hours=2))["overdue"], 0)

    def test_resume_on_a_project_without_a_factory_creates_nothing(self):
        self.assertEqual(factory.resume(self.path, "editor", NOW),
                         {"stopped": False, "cleared": False, "holdCleared": False,
                          "busy": False, "hold": None, "overdue": 0,
                          "everywhere": False})
        self.assertFalse(store.factory_dir(self.path).exists())

    @requires_ps
    def test_stop_ends_the_current_run(self):
        child = subprocess.Popen(SLEEPER + ["--session-id", SID], start_new_session=True)
        self.addCleanup(self._reap, child)
        self.record_run(child.pid, store.iso(NOW), 600, SID)
        result = factory.stop(self.path, "editor", NOW + timedelta(seconds=30))
        self.assertTrue(result["killed"])
        self.assertEqual(child.wait(timeout=10), -signal.SIGTERM)

    @requires_unix("a process group")
    def test_a_process_that_is_not_the_run_is_not_signalled(self):
        child = subprocess.Popen(SLEEPER, start_new_session=True)
        self.addCleanup(self._reap, child)
        self.record_run(child.pid, store.iso(NOW), 600, OTHER_SID)
        self.assertFalse(factory.stop(self.path, "editor", NOW)["killed"])
        time.sleep(0.2)
        self.assertIsNone(child.poll())

    @staticmethod
    def _reap(child):
        if child.poll() is None:
            child.kill()
        child.wait()


# A tick in its own process, as launchd runs it. The real stage registry would
# ask the real handlers, so the driver hands tick a stand-in whose spec names a
# fake binary; and it ends the way backlog.py's `factory tick` does.
SIGTERM_DRIVER = """
import sys
sys.path.insert(0, sys.argv[1])
import factory
path, binary = sys.argv[2], sys.argv[3]
handler = {
    "spec": lambda item, cfg, result_path: {
        "prompt": "groom " + item["id"], "model": "opus", "maxTurns": 5,
        "maxBudgetUsd": 1, "timeoutSeconds": 600, "tools": "Read", "binary": binary},
    "validate": lambda result, item: [],
    "next": lambda item, result: "triage",
}
factory.install_sigterm()
try:
    factory.tick(path, stages={"groom": handler}, jobs={})
except factory.Terminated:
    print("factory: ended by SIGTERM", file=sys.stderr)
    sys.exit(143)
"""
# A stand-in for claude that starts a child in its own group, says both pids
# and sleeps. Never the real binary.
SLEEPING_CLAUDE = """#!{python}
import os, subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
with open("fake.pid.tmp", "w") as f:
    f.write("%d %d" % (os.getpid(), child.pid))
os.rename("fake.pid.tmp", "fake.pid")
time.sleep(60)
"""


def _gone(pid) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    return False


class SigtermTest(Project):
    @requires_unix("a signal that ends the launcher")
    def test_install_sigterm_raises_terminated_only_during_a_run(self):
        previous = factory.install_sigterm()
        try:
            with self.assertRaises(factory.Terminated):
                with factory._running():
                    os.kill(os.getpid(), signal.SIGTERM)
                    time.sleep(5)
            # A second one, while the run is being recorded, changes nothing.
            os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(0.2)
        finally:
            signal.signal(signal.SIGTERM, previous)
        self.assertIs(signal.getsignal(signal.SIGTERM), previous)

    @requires_unix("a signal that ends the launcher")
    def test_outside_a_run_sigterm_is_noted_for_the_next_safe_point(self):
        previous = factory.install_sigterm()
        try:
            factory._safe_point()                       # nothing noted yet
            os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(0.2)                             # no raise here
            with self.assertRaises(factory.Terminated):
                factory._safe_point()
            with self.assertRaises(factory.Terminated):
                with factory._running():                # a run never starts after it
                    self.fail("the run started")
            factory.install_sigterm()                   # a new install forgets it
            factory._safe_point()
        finally:
            signal.signal(signal.SIGTERM, previous)

    def test_terminated_is_not_an_exception(self):
        self.assertTrue(issubclass(factory.Terminated, BaseException))
        self.assertFalse(issubclass(factory.Terminated, Exception))

    @requires_unix("a signal that ends the launcher")
    def test_a_tick_sent_sigterm_ends_its_run_and_records_it(self):
        cfg = store.load_config(self.path)
        cfg.update(enabled=True, probe=dict(cfg["probe"], enabled=False))
        cfg["stages"]["groom"]["mode"] = "on"
        store.save_config(self.path, cfg)
        a = self.add("A")
        data = core.load(self.path)
        core.set_factory(data, a, {"stage": "groom", "stageSince": "2026-12-14T00:00:00Z",
                                   "attempts": {}})
        core.save(self.path, data)
        fake = self.root / "fake-claude"
        fake.write_text(SLEEPING_CLAUDE.replace("{python}", sys.executable))
        fake.chmod(0o755)
        driver = self.root / "driver.py"
        driver.write_text(SIGTERM_DRIVER)
        env = dict(os.environ, BACKLOG_FACTORY_NO_REAL_RUNS="1",
                   BACKLOG_FACTORY_MACHINE_DIR=str(self.root / "machine"),
                   BACKLOG_FACTORY_WORK_DIR=str(self.root / "work"))
        proc = subprocess.Popen([sys.executable, str(driver), str(SCRIPTS), str(self.path),
                                 str(fake)], env=env, stderr=subprocess.PIPE, text=True)
        pids = []

        def cleanup():
            for pid in pids:
                try:
                    os.killpg(pid, signal.SIGKILL)
                except OSError:
                    pass
            if proc.poll() is None:
                proc.kill()
            proc.communicate()

        self.addCleanup(cleanup)
        noted = self.root / "fake.pid"
        deadline = time.time() + 20
        while time.time() < deadline:
            run = store.load_state(self.path).get("run") or {}
            if noted.exists() and run.get("pid"):
                break
            time.sleep(0.05)
        leader, child = (int(p) for p in noted.read_text().split())
        pids.append(leader)
        self.assertEqual(store.load_state(self.path)["run"]["pid"], leader)
        proc.send_signal(signal.SIGTERM)
        _, err = proc.communicate(timeout=60)
        self.assertEqual(proc.returncode, 143, err)
        self.assertIn("factory: ended by SIGTERM", err)
        self.assertTrue(group_gone(leader))                    # nothing of the fake's group is left
        deadline = time.time() + 5
        while not _gone(child) and time.time() < deadline:
            time.sleep(0.05)
        self.assertTrue(_gone(child))
        state = store.load_state(self.path)
        self.assertIsNone(state["run"])
        finished = [e for e in events.recent(self.path, 50) if e["type"] == "run-finished"]
        self.assertEqual([(e["outcome"], e["error"]) for e in finished],
                         [("interrupted", "the launcher was told to end")])
        self.assertEqual(self.item(a)["factory"]["attempts"], {})


DRAWING = {
    "headline": "Password reset: one new screen",
    "changes": "Somebody who forgot a password can ask for a new one.",
    "why": "One field is all it needs.",
    "considered": "A box on top of the sign-in page: it hides the error text.",
    "screens": [{
        "name": "Reset password", "state": "new", "reach": "The link under the sign-in form.",
        "file": "src/app.py",
        "areas": [{"place": "main", "parts": [
            {"kind": "heading", "label": "Reset your password", "new": True},
            {"kind": "field", "label": "Email", "new": True},
            {"kind": "button", "label": "Send link", "new": True, "beside": True,
             "does": "Sends the email and says so."}]}],
        "states": [{"when": "No account", "shows": "The same message, so nobody learns more."}]}]}
WIREFRAME = dict(DRAWING, at="2026-12-25T10:00:00Z", run="r-wireframe", round=1)
APPROVED = dict(WIREFRAME, approved={"at": "2026-12-25T11:00:00Z", "via": "tab"})


class StageTest(Project):
    def test_set_stage_enters_moves_and_unparks(self):
        a = self.add("A")
        item = factory.set_stage(self.path, a, "groom", NOW)
        self.assertEqual(item["factory"], {"stage": "groom", "stageSince": "2026-12-14T15:00:00Z",
                                           "attempts": {}})
        data = core.load(self.path)
        core.set_factory(data, a, {"stage": "parked", "stageSince": "x",
                                   "attempts": {"groom": 2}, "parkedFrom": "groom",
                                   "parkedReason": "r", "lastError": "e"})
        core.save(self.path, data)
        factory.set_stage(self.path, a, "groom", NOW + timedelta(hours=1))
        self.assertEqual(self.item(a)["factory"], {
            "stage": "groom", "stageSince": "2026-12-14T16:00:00Z", "attempts": {}})
        self.assertEqual(self.types(), ["stage-set", "stage-set"])

    def test_set_stage_keeps_the_record_and_clears_the_review(self):
        a = self.add("A")
        data = core.load(self.path)
        core.set_factory(data, a, {
            "stage": "decide", "stageSince": "x", "attempts": {"groom": 1, "triage": 2},
            "lastError": "e", "parkedFrom": "groom", "parkedReason": "r",
            "selectedAt": "2026-12-14T00:00:00Z", "groom": GROOM, "triage": TRIAGE,
            "sentBack": 1, "concern": "check X",
            "review": {"since": "2026-12-14T00:00:00Z", "reasons": ["a one-way door"]}})
        core.save(self.path, data)
        item = factory.set_stage(self.path, a, "triage", NOW)
        self.assertEqual(item["factory"], {
            "stage": "triage", "stageSince": "2026-12-14T15:00:00Z", "attempts": {},
            "selectedAt": "2026-12-14T00:00:00Z", "groom": GROOM, "triage": TRIAGE,
            "sentBack": 1})
        self.assertEqual(self.item(a)["factory"], item["factory"])

    def test_an_item_put_back_at_review_is_reviewed_again(self):
        old = {"stage": "merge", "stageSince": "x", "attempts": {},
               "reviewed": {"head": "a" * 40, "verdict": "pass", "carried": True}}
        self.assertEqual(factory._staged(old, "review", NOW)["reviewed"],
                         {"head": "a" * 40, "verdict": "pass"})
        self.assertIn("carried", old["reviewed"])

    def test_a_stage_before_build_takes_the_approval_and_keeps_the_drawing(self):
        a = self.add("A")
        for stage, kept in (("decide", False), ("wireframe", False), ("triage", False),
                            ("build", True)):
            with self.subTest(stage=stage):
                data = core.load(self.path)
                core.set_factory(data, a, {"stage": "build", "stageSince": "2026-12-25T10:00:00Z",
                                           "attempts": {}, "wireframe": dict(
                                               APPROVED, later=[{"at": "t", "text": "x"}])})
                core.save(self.path, data)
                obj = factory.set_stage(self.path, a, stage)["factory"]
                self.assertEqual("approved" in obj["wireframe"], kept)
                self.assertEqual(obj["wireframe"]["headline"], APPROVED["headline"])
                self.assertEqual(obj["wireframe"]["later"], [{"at": "t", "text": "x"}])

    def test_bad_requests_change_nothing(self):
        a = self.add("A")
        with self.assertRaises(core.BacklogError):
            factory.set_stage(self.path, a, "nowhere", NOW)
        with self.assertRaises(core.BacklogError):
            factory.set_stage(self.path, "BL-999", "groom", NOW)
        self.assertNotIn("factory", self.item(a))
        self.assertEqual(self.types(), [])

    def test_leave(self):
        a = self.add("A")
        factory.set_stage(self.path, a, "groom", NOW)
        done = factory.leave(self.path, a, NOW)
        self.assertNotIn("factory", done["item"])
        self.assertEqual((done["line"], done["left"]), (f"{a}: left the factory", None))
        self.assertNotIn("factory", self.item(a))
        self.assertEqual(self.types(), ["stage-set", "left"])

    def put_built(self, item_id, stage="merge"):
        """`item_id` at `stage` with the four records of a build and its pull request."""
        data = core.load(self.path)
        core.set_factory(data, item_id, dict(EXECUTION, stage=stage, stageSince="x",
                                             attempts={"build": 1}, groom=GROOM,
                                             triage=TRIAGE))
        core.save(self.path, data)

    def test_set_stage_before_build_clears_the_build_and_keeps_the_pull_request(self):
        for stage in ("groom", "triage", "questions", "screen", "decide"):
            with self.subTest(stage=stage):
                a = self.add("A")
                self.put_built(a)
                obj = factory.set_stage(self.path, a, stage, NOW)["factory"]
                for key in ("build", "verify", "reviewed", "rework"):
                    self.assertNotIn(key, obj)
                self.assertEqual(obj["pr"], EXECUTION["pr"])
                self.assertEqual((obj["groom"], obj["triage"]), (GROOM, TRIAGE))
                self.assertEqual(self.item(a)["factory"], obj)

    def test_set_stage_at_build_or_later_keeps_the_records(self):
        for stage in ("build", "verify", "review", "merge", "parked"):
            with self.subTest(stage=stage):
                a = self.add("A")
                self.put_built(a)
                obj = factory.set_stage(self.path, a, stage, NOW)["factory"]
                for key in ("build", "verify", "reviewed", "rework", "pr"):
                    self.assertEqual(obj[key], EXECUTION[key])

    def test_leave_takes_every_record_with_the_item(self):
        a = self.add("A")
        self.put_built(a)
        self.assertNotIn("factory", factory.leave(self.path, a, NOW)["item"])
        self.assertNotIn("factory", self.item(a))
        # Its groom and triage are remembered, as before; nothing of the build is.
        self.assertEqual(sorted(store.load_groomed(self.path)[a]),
                         ["at", "createdAt", "groom", "triage"])

    def test_leave_names_the_pull_request_it_leaves_open_on_github(self):
        a = self.add("A")
        self.put_built(a)
        done = factory.leave(self.path, a, NOW)
        self.assertEqual(done["left"], {"number": 4, "url": "https://github.com/o/r/pull/4",
                                        "branch": "factory/BL-001-a", "closed": False})
        self.assertEqual(done["line"], (
            f"{a}: left the factory. Its pull request #4 (https://github.com/o/r/pull/4) from "
            "factory/BL-001-a stays open on GitHub: merge or close it there"))
        found = [e for e in reversed(events.recent(self.path, 50))]
        self.assertEqual([e["type"] for e in found], ["left", "pr-left"])
        self.assertEqual({k: found[1][k] for k in ("item", "number", "url", "branch", "closed")},
                         {"item": a, "number": 4, "url": "https://github.com/o/r/pull/4",
                          "branch": "factory/BL-001-a", "closed": False})

    def test_leave_names_a_branch_it_pushed_with_no_pull_request(self):
        a = self.add("A")
        self.put_built(a)
        data = core.load(self.path)
        obj = core.get_item(data, a)["factory"]
        core.set_factory(data, a, dict(obj, pr={
            "state": "local", "since": "s", "branch": "factory/BL-001-a", "head": HEAD,
            "who": "operator", "why": ["branch-exists"]}))
        core.save(self.path, data)
        done = factory.leave(self.path, a, NOW)
        self.assertEqual(done["left"], {"number": None, "url": None,
                                        "branch": "factory/BL-001-a", "closed": False})
        self.assertEqual(done["line"], f"{a}: left the factory. Its branch factory/BL-001-a "
                                       "stays on GitHub: delete it there if you do not want it")

    def test_leave_names_the_branch_of_a_closed_pull_request(self):
        # Settled 35: the closed pull request's branch is still on GitHub, and
        # a re-selection would end at branch-exists.
        a = self.add("A")
        self.put_built(a)
        data = core.load(self.path)
        core.set_factory(data, a, dict(core.get_item(data, a)["factory"],
                                       pr=dict(EXECUTION["pr"], state="closed")))
        core.save(self.path, data)
        done = factory.leave(self.path, a, NOW)
        self.assertEqual(done["left"], {"number": 4, "url": "https://github.com/o/r/pull/4",
                                        "branch": "factory/BL-001-a", "closed": True})
        self.assertEqual(done["line"], (
            f"{a}: left the factory. Its pull request #4 was closed; its branch "
            "factory/BL-001-a is still on GitHub: delete it there if you do not want it"))
        self.assertEqual([e["type"] for e in reversed(events.recent(self.path, 50))],
                         ["left", "pr-left"])

    def test_leave_says_nothing_of_a_record_that_was_never_pushed_or_is_merged(self):
        for pr in ({"state": "local", "since": "s", "branch": "factory/BL-001-a",
                    "who": "factory", "why": []},
                   {"state": "closed", "since": "s", "branch": "factory/BL-001-a",
                    "who": "operator", "why": []},
                   dict(EXECUTION["pr"], state="merged")):
            with self.subTest(state=pr["state"]):
                a = self.add("A")
                self.put_built(a)
                data = core.load(self.path)
                core.set_factory(data, a, dict(core.get_item(data, a)["factory"], pr=pr))
                core.save(self.path, data)
                done = factory.leave(self.path, a, NOW)
                self.assertEqual((done["line"], done["left"]), (f"{a}: left the factory", None))

    def test_leave_on_an_item_not_in_the_factory_changes_nothing(self):
        a = self.add("A")
        before = self.item(a)
        self.assertEqual(factory.leave(self.path, a, NOW)["item"], before)
        self.assertEqual(self.item(a), before)
        self.assertEqual(self.types(), [])

    def test_leave_an_unknown_item_raises(self):
        with self.assertRaises(core.BacklogError):
            factory.leave(self.path, "BL-999", NOW)
        self.assertEqual(self.types(), [])


class StatusTest(Project):
    def test_a_fresh_project(self):
        status = factory.status(self.path, NOW)
        self.assertEqual(sorted(status), ["alerts", "blackout", "board", "budget", "buildsNote",
                                          "config", "counts",
                                          "daily", "days", "decisions", "deploy", "drawings", "jobName",
                                          "main", "mergeError",
                                          "notNow", "note", "noticed", "now", "precedents", "prs", "recent",
                                          "review", "state", "steps", "stopped", "stoppedEverywhere",
                                          "telegram"])
        self.assertIsNone(status["stoppedEverywhere"])
        self.assertEqual(status["alerts"], [{
            "kind": "off", "key": "off", "item": None,
            "text": "The factory is switched off for this project. Nothing runs until it is "
                    "switched on."}])
        self.assertEqual(status["notNow"], {})
        self.assertEqual(status["prs"], [])
        self.assertEqual(status["main"], {"sync": "merge", "behind": None, "unpushed": None})
        self.assertIsNone(status["mergeError"])
        # Build is off by default: only the limit applies.
        self.assertEqual(status["counts"], {"waiting": 0, "inFlight": 0, "limit": 5,
                                            "inFlightLimit": None})
        self.assertEqual(status["decisions"], {
            "mode": "off", "settledBy": "operator", "open": 0, "overdue": 0,
            "shares": {"recommended": {"agreed": 0, "total": 0},
                       "precedent": {"agreed": 0, "total": 0}}})
        # Drawings are off by default: nothing waits for one, and nothing is said.
        self.assertEqual(status["config"]["stages"]["wireframe"]["mode"], "off")
        self.assertEqual(status["drawings"], {"waiting": 0, "paused": [], "pausedText": []})
        self.assertEqual(status["precedents"], [])
        self.assertIsNone(status["daily"])
        self.assertEqual(status["budget"]["windows"], [])
        self.assertEqual(status["budget"]["models"], [])
        self.assertEqual(status["now"], "2026-12-14T15:00:00Z")
        self.assertEqual(status["config"], store.DEFAULT_CONFIG)
        self.assertEqual(status["state"], store.EMPTY_STATE)
        self.assertIsNone(status["stopped"])
        self.assertEqual(status["telegram"], {
            "on": False, "setUp": False, "bot": None, "error": None, "readError": None,
            "readerError": None, "refused": 0, "readAt": None, "readerInstalled": False,
            "silent": None})
        self.assertEqual(status["blackout"], {"active": False, "until": None, "next": None})
        self.assertEqual((status["board"], status["recent"], status["days"]), ({}, [], {}))
        self.assertFalse(store.factory_dir(self.path).exists())      # it creates nothing

    def test_the_runs_working_folder_never_reaches_the_status(self):
        # Re-review 2 m-E: the run record keeps the build's working folder
        # for recovery, but status (the tab, factory status, --json) does not
        # show it: it is an absolute path under the work root.
        cwd = str(store.item_work_dir(self.path, "BL-001") / "build" / "abc" / "repo")
        state = store.load_state(self.path)
        state["run"] = {"id": "20261214T150000Z-build-BL-001", "stage": "build",
                        "item": "BL-001", "startedAt": "2026-12-14T15:00:00Z",
                        "heartbeat": "2026-12-14T15:00:00Z", "pid": None,
                        "timeoutSeconds": 900, "sessionId": "s",
                        "mark": "20261214T150000Z-build-BL-001.0123456789abcdef", "cwd": cwd}
        store.save_state(self.path, state)
        status = factory.status(self.path, NOW)
        self.assertNotIn("cwd", status["state"]["run"])
        self.assertEqual(status["state"]["run"]["mark"], state["run"]["mark"])
        self.assertNotIn(cwd, json.dumps(status))
        self.assertEqual(store.load_state(self.path)["run"]["cwd"], cwd)    # kept for recovery

    def test_a_stop_that_changes_during_the_status_leaves_its_fields_agreeing(self):
        cfg = store.load_config(self.path)
        cfg["enabled"] = True
        store.save_config(self.path, cfg)
        factory.set_stage(self.path, self.add("A"), "decide", NOW)
        own = {"at": None, "by": "editor"}
        machines = {"at": None, "by": "telegram"}
        every = dict(machines, everywhere=True)
        # (the first answer of each reader, what every later call says, the two fields)
        cases = [((None, None), (own, machines), (None, None)),
                 ((None, machines), (every, machines), (None, None)),
                 ((every, None), (None, None), (every, machines)),
                 ((own, None), (None, None), (own, None)),
                 ((own, machines), (None, None), (own, machines))]
        for first, later, shown in cases:
            with self.subTest(first=first, later=later):
                readers = [mock.Mock(side_effect=[one] + [then] * 9)
                           for one, then in zip(first, later)]
                with mock.patch.object(store, "stopped", readers[0]), \
                        mock.patch.object(store, "machine_stopped", readers[1]), \
                        mock.patch.object(factory, "_questions_ask", return_value=None) as asked:
                    status = factory.status(self.path, NOW)
                self.assertEqual((status["stopped"], status["stoppedEverywhere"]), shown)
                self.assertIs(asked.call_args.args[3], shown[0] is not None)        # halted
                self.assertEqual(readers[0].call_count, 1)
                self.assertLessEqual(readers[1].call_count, 1)
                self.assertEqual([a["kind"] for a in status["alerts"]],
                                 (["stopped"] if shown[0] == own else [])
                                 + (["stopped-everywhere"] if shown[1] else []))

    def test_everything_the_tab_shows(self):
        cfg = store.load_config(self.path)
        cfg.update(enabled=True, blackout=MARKET)
        store.save_config(self.path, cfg)
        a, b = self.add("A", priority="critical"), self.add("B")
        factory.set_stage(self.path, a, "groom", NOW)
        factory.set_stage(self.path, b, "parked", NOW)
        factory.stop(self.path, "editor", NOW)
        events.append(self.path, "run-finished", now=NOW, stage="probe", outcome="ok",
                      usage=USAGE)

        status = factory.status(self.path, NOW)

        self.assertEqual(status["blackout"], {"active": True, "until": "2026-12-14T21:00:00Z",
                                              "next": "2026-12-15T14:30:00Z"})
        self.assertEqual(status["stopped"]["by"], "editor")
        self.assertEqual(status["board"]["groom"], [{
            "id": a, "name": "A", "status": "new", "priority": "critical",
            "stageSince": "2026-12-14T15:00:00Z", "attempts": {}, "lastError": None,
            "parkedFrom": None, "parkedReason": None}])
        self.assertEqual([entry["id"] for entry in status["board"]["parked"]], [b])
        self.assertEqual(status["days"]["2026-12-14"]["runs"], 1)
        self.assertEqual(status["recent"][0]["type"], "run-finished")

    def test_the_board_shows_the_record_keys_when_present(self):
        a, b = self.add("A"), self.add("B")
        record = {"selectedAt": "2026-12-14T00:00:00Z", "groom": GROOM, "triage": TRIAGE,
                  "review": {"since": "2026-12-14T15:00:00Z", "reasons": ["why"]},
                  "sentBack": 2, "concern": "check X"}
        data = core.load(self.path)
        core.set_factory(data, a, dict(record, stage="decide", stageSince="s", attempts={}))
        core.set_factory(data, b, {"stage": "groom", "stageSince": "s", "attempts": {}})
        core.save(self.path, data)
        board = factory.status(self.path, NOW)["board"]
        self.assertEqual(board["decide"], [dict(record, **{
            "id": a, "name": "A", "status": "new", "priority": "medium", "stageSince": "s",
            "attempts": {},
            "lastError": None, "parkedFrom": None, "parkedReason": None, "stale": None,
            # A review with a reason nobody knows: code's own headline, and no promise.
            "ask": {"headline": "This item needs your decision before the factory goes on.",
                    "proposes": None, "why": None, "accept": None, "notes": [],
                    "offerAccept": True, "removeOnly": False,
                    "target": None}})])
        self.assertEqual(sorted(board["groom"][0]), [
            "attempts", "id", "lastError", "name", "parkedFrom", "parkedReason", "priority",
            "stageSince", "status"])

    def test_every_entry_carries_the_stage_since_a_review_action_sends_back(self):
        # The tab sends an entry's stageSince as `since` with every action.
        data = core.load(self.path)
        expected = {}
        for n, stage in enumerate(core.FACTORY_STAGES):
            item = core.add_item(data, name=f"Item {n}")
            since = f"2026-12-14T1{n % 10}:00:00Z"
            core.set_factory(data, item["id"], {"stage": stage, "stageSince": since,
                                                "attempts": {}})
            expected[item["id"]] = since
        core.save(self.path, data)
        board = factory.status(self.path, NOW)["board"]
        found = {entry["id"]: entry["stageSince"] for entries in board.values()
                 for entry in entries}
        self.assertEqual(found, expected)

    def test_the_budget_follows_the_meter_and_survives_one_that_cannot_be_read(self):
        meter = copy.deepcopy(machine.EMPTY_METER)
        meter["windows"]["seven_day"] = {"utilization": 0.4, "resetsAt": "2026-12-20T06:00:00Z",
                                         "status": "allowed", "at": "2026-12-14T14:50:00Z"}
        machine.machine_dir().mkdir(parents=True)
        (machine.machine_dir() / "meter.json").write_text(json.dumps(meter))
        budget = factory.status(self.path, NOW)["budget"]
        self.assertEqual((budget["windows"][0]["percent"], budget["windows"][0]["ageMinutes"]),
                         (40, 10))
        with mock.patch.object(machine, "read_meter", side_effect=OSError("denied")):
            status = factory.status(self.path, NOW)
        self.assertIsNone(status["budget"])
        self.assertEqual(status["board"], {})

    def test_a_project_with_no_backlog_file(self):
        elsewhere = self.root / "other" / "product-backlog.json"
        self.assertEqual(factory.status(elsewhere, NOW)["board"], {})


def strings(value, where="status"):
    """(where, text) for every string in `value`, its keys too, at any depth."""
    if isinstance(value, str):
        yield where, value
    elif isinstance(value, dict):
        for key, inner in value.items():
            yield f"{where} key", str(key)
            yield from strings(inner, f"{where}.{key}")
    elif isinstance(value, (list, tuple)):
        for n, inner in enumerate(value):
            yield from strings(inner, f"{where}[{n}]")


@support.builds_here
class ExecutionStatusTest(Project):
    """What status() says of execution: the pull requests, local main, the
    last failure to reach GitHub, and the two counts."""

    def setUp(self):
        super().setUp()
        self.work = Path(temporary_work_dir(self))

    def config(self, **stages):
        cfg = store.load_config(self.path)
        for name, mode in stages.items():
            cfg["stages"][name]["mode"] = mode
        store.save_config(self.path, cfg)
        return cfg

    def put(self, item_id, obj):
        data = core.load(self.path)
        core.set_factory(data, item_id, obj)
        core.save(self.path, data)

    def test_the_pull_requests_and_the_counts(self):
        self.config(groom="on")
        a, b, c = self.add("A"), self.add("B"), self.add("C")
        self.put(a, dict(EXECUTION, stage="merge", stageSince="2026-12-14T14:30:00Z",
                         attempts={}, triage=TRIAGE))
        self.put(b, {"stage": "groom", "stageSince": "s", "attempts": {}})
        self.put(c, {"stage": "decide", "stageSince": "s", "attempts": {}})
        status = factory.status(self.path, NOW)
        self.assertEqual(status["prs"], [{
            "id": a, "name": "A", "since": "2026-12-14T14:30:00Z", "state": "open",
            "number": 4, "url": "https://github.com/o/r/pull/4", "urlRefused": False,
            "branch": "factory/BL-001-a",
            "who": "operator", "why": ["mode"], "whyWords": ["merge mode is not on"],
            "takenOver": False, "verify": "passed", "baseTests": None,
            "review": "pass", "withheld": False, "withheldWhat": [],
            "wouldMerge": False, "canPush": False, "method": "direct",
            "docNotes": [], "leftOut": [], "unfinished": [],
            "instructions": [], "instructionWords": [], "notPlain": [], "drawingWords": [],
            "ask": asks.pull_ask(core.get_item(core.load(self.path), a),
                                 store.load_config(self.path)),
        "detailSections": []}])
        # The groom item is in flight; the pull request a person merges and
        # the item at decide wait on the operator.
        # While build is off the in-flight limit does not apply (Settled 9).
        self.assertEqual(status["counts"], {"waiting": 2, "inFlight": 1, "limit": 5,
                                            "inFlightLimit": None})
        self.config(groom="on", build="on")
        self.assertEqual(factory.status(self.path, NOW)["counts"],
                         {"waiting": 2, "inFlight": 1, "limit": 5, "inFlightLimit": 3})

    def test_main_behind_reads_truthfully_with_sync_off(self):
        behind = {"by": 2, "since": "2026-12-14T14:00:00Z", "reason": "the merge would conflict"}
        state = store.load_state(self.path)
        state["mainBehind"] = behind
        store.ensure_dir(self.path)
        store.save_state(self.path, state)
        self.assertEqual(factory.status(self.path, NOW)["main"],
                         {"sync": "merge", "behind": behind, "unpushed": None})
        cfg = store.load_config(self.path)
        cfg["git"]["sync"] = "off"
        store.save_config(self.path, cfg)
        self.assertEqual(factory.status(self.path, NOW)["main"],
                         {"sync": "off", "behind": None, "unpushed": None})

    def test_unpushed_is_null_when_it_cannot_be_read(self):
        self.config(build="on")         # no git repository here
        self.assertIsNone(factory.status(self.path, NOW)["main"]["unpushed"])
        with mock.patch.object(factory.factory_git, "unpushed_outside",
                               side_effect=factory.factory_git.GitError("timeout", "slow")):
            self.assertIsNone(factory.status(self.path, NOW)["main"]["unpushed"])

    def test_not_now_says_when_it_was_not_checked_recently(self):
        lately = store.iso(NOW - timedelta(minutes=5))
        long_ago = store.iso(NOW - timedelta(minutes=31))     # three ticks of 10 minutes
        state = store.load_state(self.path)
        state["notNow"] = {
            "build": {"check": "fetch", "detail": "down", "since": long_ago, "seen": lately,
                      "item": "BL-001"},
            "verify": {"check": "setup", "detail": "failed", "since": long_ago,
                       "seen": long_ago, "item": "BL-002"},
            "merge": {"check": "gh", "detail": "no login", "since": long_ago, "item": "BL-003"},
            "docs": {"check": "x", "detail": "no time", "item": "BL-004"}}
        store.ensure_dir(self.path)
        store.save_state(self.path, state)
        shown = factory.status(self.path, NOW)["notNow"]
        self.assertEqual({stage: record["unchecked"] for stage, record in shown.items()},
                         {"build": False, "verify": True, "merge": True, "docs": False})
        self.assertEqual(shown["build"], dict(state["notNow"]["build"], unchecked=False))

    def test_no_absolute_path_reaches_the_status(self):
        home = os.path.join(os.path.expanduser("~"), "projects", "secret", "notes.txt")
        work = str(self.work / "proj" / "BL-001" / "repo" / "src" / "app.py")
        tmp = os.path.join(os.environ["BACKLOG_FACTORY_TMP_DIR"], "BL-001", "run.log")
        planted = (home, work, tmp)
        self.config(build="on")
        a = self.add("A")
        verify = dict(EXECUTION["verify"], passed=False, commands=[
            {"name": "tests", "exit": 1, "seconds": 1.0, "output": f"FAILED {work}\nsee {tmp}"}])
        self.put(a, dict(EXECUTION, stage="merge", stageSince="s", attempts={"merge": 1},
                         lastError=f"run raised: OSError: cannot open {work}",
                         verify=verify,
                         rework=dict(EXECUTION["rework"], evidence=f"{tmp} is missing")))
        b = self.add("B")
        self.put(b, {"stage": "parked", "stageSince": "s", "attempts": {},
                     "parkedFrom": "build", "parkedReason": f"build failed 2 times: {home}"})
        state = store.load_state(self.path)
        state.update(
            mergeError={"reason": f"BL-001: git could not read {work}",
                        "since": "2026-12-14T14:00:00Z"},
            commitFailed={"at": "2026-12-14T14:00:00Z", "reason": f"hook {home} said no"},
            mergeUnclear={a: f"gh said {tmp}"},
            notNow={"build": {"check": "setup", "detail": f"npm ci failed in {work}",
                              "since": "2026-12-14T14:00:00Z",
                              "seen": "2026-12-14T14:00:00Z", "item": a}},
            hold={"kind": "login", "since": "2026-12-14T14:00:00Z",
                  "detail": f"refused: {home}", "until": None,
                  "nextProbeAt": "2026-12-14T15:10:00Z", "tries": 1},
            daily={"day": "2026-12-14", "selected": False,
                   "prioritize": {"outcome": None, "attempts": 1,
                                  "error": f"run raised: cannot open {home}"}})
        store.ensure_dir(self.path)
        store.save_state(self.path, state)
        events.append(self.path, "stage-failed", now=NOW, item=a, stage="merge", attempts=1,
                      error=f"run raised: {work}")
        status = factory.status(self.path, NOW)
        # Every string status() returns, found by walking it: none may hold a
        # planted path, the work root, the tmp root or a home folder.
        roots = (str(self.work), os.environ["BACKLOG_FACTORY_TMP_DIR"],
                 os.path.expanduser("~") + "/")
        found = list(strings(status))
        self.assertGreater(len(found), 100)
        for where, text in found:
            for path in planted + roots:
                self.assertNotIn(path, text, where)
        self.assertEqual(status["daily"]["prioritize"]["error"],
                         "run raised: cannot open …/notes.txt")
        # What is left is the last segment, so the text still says what it was.
        self.assertEqual(status["mergeError"], {"reason": "BL-001: git could not read …/app.py",
                                                "since": "2026-12-14T14:00:00Z"})
        self.assertEqual(status["notNow"]["build"]["detail"], "npm ci failed in …/app.py")
        entry = status["board"]["merge"][0]
        self.assertEqual(entry["lastError"], "run raised: OSError: cannot open …/app.py")
        self.assertEqual(entry["verify"]["commands"][0]["output"], "FAILED …/app.py\nsee …/run.log")
        self.assertEqual(status["board"]["parked"][0]["parkedReason"],
                         "build failed 2 times: …/notes.txt")
        # The ready-made sentences are built from the texts as they are shown.
        said = {alert["kind"]: alert["text"] for alert in status["alerts"]}
        self.assertEqual(list(said), ["off", "hold-login", "commit", "merge", "not-now", "parked"])
        self.assertIn("could not use its Claude login (refused: …/notes.txt).", said["hold-login"])
        self.assertEqual(said["parked"], f"{b} B has stopped: building it failed 2 times. Last "
                                         "problem: …/notes.txt. Send it back with a note, or "
                                         "take it out of the factory.")
        # The row on disk is as it was: only what is shown is cut.
        self.assertIn(work, core.get_item(core.load(self.path), a)["factory"]["lastError"])

    def test_a_path_in_a_parked_items_name_is_cut_in_its_alert(self):
        a = self.add("Fix " + os.path.join(os.path.expanduser("~"), "secret", "notes.txt"))
        self.put(a, {"stage": "parked", "stageSince": "s", "attempts": {},
                     "parkedFrom": "build", "parkedReason": "it was closed"})
        [alert] = [x for x in factory.status(self.path, NOW)["alerts"] if x["item"] == a]
        self.assertEqual(alert["text"], f"{a} Fix …/notes.txt has stopped: it was closed. Send it "
                                        "back with a note, or take it out of the factory.")


class GitStatusTest(unittest.TestCase):
    """status()["main"]["unpushed"] in a real repository with a local bare remote."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = mock.patch.dict(os.environ, {machine.ENV: os.path.join(
            os.path.realpath(folder.name), "machine")})
        patcher.start()
        self.addCleanup(patcher.stop)
        temporary_work_dir(self)
        p = git_project(self)
        self.root, self.backlog = p["root"], p["backlog"]

    def commit(self, path, text):
        full = self.root / path
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(text)
        fixture_git(self.root, "add", "--", path)
        fixture_git(self.root, "commit", "-q", "-m", f"change {path}")

    @support.builds_here
    def test_commits_outside_the_backlog_folder_that_are_not_pushed(self):
        cfg = store.load_config(self.backlog)
        self.assertIsNone(factory.status(self.backlog, NOW)["main"]["unpushed"])   # build off
        cfg["stages"]["build"]["mode"] = "report"
        store.save_config(self.backlog, cfg)
        self.assertEqual(factory.status(self.backlog, NOW)["main"]["unpushed"], 0)
        self.commit("docs/backlog/notes.md", "a backlog note\n")
        self.assertEqual(factory.status(self.backlog, NOW)["main"]["unpushed"], 0)
        self.commit("src/app.py", "print(1)\n")
        self.assertEqual(factory.status(self.backlog, NOW)["main"]["unpushed"], 1)



class HangingGitStatusTest(GitStatusTest):
    """status() with a git that never answers: one deadline for every git
    call that counts unpushed commits."""

    def test_status_answers_within_its_deadline_with_unpushed_unknown(self):
        cfg = store.load_config(self.backlog)
        cfg["stages"]["build"]["mode"] = "report"
        store.save_config(self.backlog, cfg)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        hanging = os.path.join(os.path.realpath(folder.name), "git")
        with open(hanging, "w") as f:
            f.write("#!/bin/sh\nexec sleep 30\n")
        os.chmod(hanging, 0o755)
        with mock.patch.dict(os.environ, {"PATH": os.path.dirname(hanging) + os.pathsep
                                          + os.environ.get("PATH", "")}):
            started = time.monotonic()
            status = factory.status(self.backlog, NOW)
            spent = time.monotonic() - started
        self.assertIsNone(status["main"]["unpushed"])
        self.assertLess(spent, factory.UNPUSHED_SECONDS + 1.5)

    def test_one_deadline_covers_every_git_call(self):
        calls = []
        real = factory.factory_git._call

        def slow(root, args, timeout, *rest, **kw):
            calls.append(timeout)
            return real(root, args, timeout, *rest, **kw)

        clock = iter([0.0, 0.5, 1.2, 1.9, 5.0, 5.0, 5.0])
        with mock.patch.object(factory.factory_git, "_call", slow), \
                mock.patch.object(factory.factory_git, "_clock", lambda: next(clock)):
            factory.factory_git.unpushed_outside(self.root, "origin", "main", "docs/backlog",
                                                 timeout=2)
        # Each call gets what is left of the two seconds, no more.
        self.assertEqual(len(calls), 3)
        for got, want in zip(calls, (1.5, 0.8, 0.1)):
            self.assertAlmostEqual(got, want)


if __name__ == "__main__":
    unittest.main()
