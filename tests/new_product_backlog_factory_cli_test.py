"""`backlog.py factory ...` as a subprocess. No test here switches the factory
on and then ticks, because that would start a real probe run."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
CLI = SCRIPTS / "backlog.py"
# A test process can never start the real claude: see factory_runner.NO_REAL_RUNS_ENV.
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")
sys.path.insert(0, str(SCRIPTS))

import factory_store  # noqa: E402


def _run(*args, env=None):
    return subprocess.run([sys.executable, str(CLI), *args], capture_output=True, text=True,
                          env=env)


class FactoryCliTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name).resolve()
        self.path = self.root / "docs" / "backlog" / "product-backlog.json"
        # Never the real machine folder: a tick would queue behind a real factory.
        self.env = dict(os.environ, BACKLOG_FACTORY_MACHINE_DIR=str(self.root / "machine"))
        r = _run("init", str(self.path), env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)

    def tearDown(self):
        self._dir.cleanup()

    def factory(self, action, *args):
        return _run("factory", action, str(self.path), *args, env=self.env)

    def ok(self, action, *args):
        r = self.factory(action, *args)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def status(self):
        return json.loads(self.ok("status", "--json"))

    def test_status_on_a_fresh_project(self):
        self.assertEqual(self.ok("status").splitlines(), [
            "factory: off", "last tick: never", "login probe: not run yet",
            "items: none in the factory"])
        self.assertIs(self.status()["config"]["enabled"], False)

    def test_enable_and_disable(self):
        self.assertEqual(self.ok("enable").strip(), "the factory is switched on")
        self.assertIs(self.status()["config"]["enabled"], True)
        self.assertEqual(self.ok("disable").strip(), "the factory is switched off")
        self.assertIs(self.status()["config"]["enabled"], False)
        recent = self.status()["recent"]
        self.assertEqual([e["type"] for e in recent], ["config-changed", "config-changed"])
        self.assertEqual([e["enabled"] for e in recent], [False, True])

    def test_status_says_when_the_last_tick_failed(self):
        self.ok("enable")
        state = self.path.parent / "factory" / "state.json"
        state.write_text(json.dumps({"lastTick": "2026-12-14T15:00:00Z",
                                     "lastOutcome": "error"}))
        self.assertEqual(self.ok("status").splitlines()[0],
                         "factory: error, the last tick failed (see factory/launchd.log)")

    def test_status_ranks_a_failed_tick_above_a_blackout_like_the_tab(self):
        self.ok("enable")
        cfg = json.loads(self.ok("config"))
        cfg["blackout"] = [{"days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
                            "start": "00:00", "end": "23:59", "tz": "UTC"}]
        cfg_file = self.root / "cfg.json"
        cfg_file.write_text(json.dumps(cfg))
        self.ok("config", "--set", str(cfg_file))
        self.assertTrue(self.status()["blackout"]["active"])   # open now (but for 23:59)
        state = self.path.parent / "factory" / "state.json"
        state.write_text(json.dumps({"lastTick": "2026-12-14T15:00:00Z",
                                     "lastOutcome": "error"}))
        self.assertEqual(self.ok("status").splitlines()[0],
                         "factory: error, the last tick failed (see factory/launchd.log)")

    def test_a_tick_on_a_missing_backlog_is_one_error_line_and_creates_nothing(self):
        gone = self.root / "nowhere" / "docs" / "backlog" / "product-backlog.json"
        r = _run("factory", "tick", str(gone), env=self.env)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr.strip().splitlines(), [f"error: no backlog at {gone}"])
        self.assertFalse(gone.parent.exists())

    def test_status_says_when_it_is_waiting_for_the_machine(self):
        self.ok("enable")
        state = self.path.parent / "factory" / "state.json"
        state.write_text(json.dumps({"refused": {
            "check": "machine", "at": "2026-12-14T15:00:00Z",
            "detail": "another factory is running on this machine (nibmate)"}}))
        self.assertEqual(
            self.ok("status").splitlines()[0],
            "factory: waiting, another factory is running on this machine (nibmate)")

    def test_status_says_waiting_when_the_refusal_has_no_detail(self):
        self.ok("enable")                                   # enable and status only: no tick
        state = self.path.parent / "factory" / "state.json"
        state.write_text(json.dumps({"refused": {"check": "machine"}}))
        r = self.factory("status")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[0], "factory: waiting")

    def test_a_tick_while_switched_off_starts_nothing_and_prints_nothing(self):
        self.assertEqual(self.ok("tick"), "")
        state = self.status()["state"]
        self.assertEqual(state["lastOutcome"], "disabled")
        self.assertIsNotNone(state["lastTick"])

    def test_config_round_trip_and_validation(self):
        cfg = json.loads(self.ok("config"))
        cfg["tickMinutes"] = 5
        draft = self.root / "draft.json"
        draft.write_text(json.dumps(cfg))
        self.assertEqual(self.ok("config", "--set", str(draft)).strip(), "ok")
        self.assertEqual(json.loads(self.ok("config"))["tickMinutes"], 5)

        cfg["tickMinutes"] = 0
        draft.write_text(json.dumps(cfg))
        r = self.factory("config", "--set", str(draft))
        self.assertEqual(r.returncode, 1)
        self.assertIn("tickMinutes", r.stderr)
        self.assertEqual(json.loads(self.ok("config"))["tickMinutes"], 5)

        r = self.factory("config", "--set", str(self.root / "missing.json"))
        self.assertEqual(r.returncode, 1)

    def test_a_corrupt_config_fails_the_tick_loudly(self):
        folder = self.path.parent / "factory"
        folder.mkdir(parents=True)
        (folder / "config.json").write_text("{not json")
        r = self.factory("tick")
        self.assertEqual(r.returncode, 1)
        self.assertIn("error:", r.stderr)
        self.assertEqual(r.stdout, "")

    def test_an_os_error_in_a_tick_is_one_line_not_a_traceback(self):
        (self.path.parent / "factory").write_text("in the way")   # a file where the folder goes
        r = self.factory("tick")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout, "")
        self.assertNotIn("Traceback", r.stderr)
        lines = [ln for ln in r.stderr.splitlines() if ln.strip()]
        self.assertEqual(len(lines), 1, r.stderr)
        self.assertTrue(lines[0].startswith("error:"), r.stderr)

    def test_config_set_rejects_a_non_object(self):
        before = self.ok("config")
        draft = self.root / "draft.json"
        draft.write_text("[]")
        r = self.factory("config", "--set", str(draft))
        self.assertEqual(r.returncode, 1)
        self.assertIn("error:", r.stderr)
        self.assertEqual(self.ok("config"), before)

    def test_set_stage_and_leave(self):
        r = _run("add", str(self.path), "--name", "A", env=self.env)
        item_id = r.stdout.strip()
        self.assertEqual(self.ok("set-stage", item_id, "groom").strip(), f"{item_id}: groom")
        item = json.loads(_run("get", str(self.path), item_id, env=self.env).stdout)
        self.assertEqual(item["factory"]["stage"], "groom")
        self.assertEqual(self.ok("status").splitlines()[-1], "items: groom 1")
        self.assertEqual(self.ok("leave", item_id).strip(), f"{item_id}: left the factory")
        item = json.loads(_run("get", str(self.path), item_id, env=self.env).stdout)
        self.assertNotIn("factory", item)

    def test_bad_stage_and_bad_item(self):
        _run("add", str(self.path), "--name", "A", env=self.env)
        self.assertEqual(self.factory("set-stage", "BL-001", "nowhere").returncode, 2)
        self.assertEqual(self.factory("set-stage", "BL-999", "groom").returncode, 1)
        self.assertEqual(self.factory("leave", "BL-999").returncode, 1)

    def test_stop_and_resume(self):
        self.ok("enable")
        self.assertEqual(self.ok("stop").strip(), "stopped")
        self.assertEqual(self.ok("status").splitlines()[0], "factory: stopped by cli")
        self.assertEqual(self.ok("resume").strip(), "resumed")
        self.assertEqual(self.ok("resume").strip(), "was not stopped")
        self.assertEqual(self.ok("status").splitlines()[0], "factory: idle")

    def put_hold(self, kind):
        state = factory_store.load_state(self.path)
        state["hold"] = {"kind": kind, "since": "2026-12-14T15:00:00Z", "detail": "d",
                         "until": None, "nextProbeAt": None, "tries": 1}
        factory_store.save_state(self.path, state)

    def test_resume_clears_an_operator_hold(self):
        self.put_hold("connectors")
        self.assertEqual(self.ok("resume").splitlines(),
                         ["was not stopped", "the hold is cleared"])
        self.assertEqual(self.ok("resume").splitlines(), ["was not stopped"])

    def test_resume_while_a_tick_runs(self):
        self.put_hold("overage")
        with factory_store.tick_lock(self.path) as held:
            self.assertTrue(held)
            lines = self.ok("resume").splitlines()
        self.assertEqual(lines, ["was not stopped",
                                 "a tick is running, so a hold could not be checked; "
                                 "run resume again"])

    def test_a_missing_action_is_a_usage_error(self):
        self.assertEqual(_run("factory", env=self.env).returncode, 2)


if __name__ == "__main__":
    unittest.main()
