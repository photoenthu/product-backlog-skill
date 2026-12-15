"""factory.tick: admission, the daily probe, recovery, upkeep and the stage
engine. No real run is ever started: every test hands tick a fake runner."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import core  # noqa: E402
import factory  # noqa: E402
import factory_events as events  # noqa: E402
import factory_store as store  # noqa: E402

NOW = datetime(2026, 12, 14, 15, 0, 0, tzinfo=timezone.utc)   # a Monday; 10:00 in New York
MARKET = [{"days": ["mon", "tue", "wed", "thu", "fri"], "start": "09:30", "end": "16:00",
           "tz": "America/New_York"}]
USAGE = {"claude-haiku-5-5": {"inputTokens": 3, "outputTokens": 1, "cacheReadInputTokens": 0,
                              "cacheCreationInputTokens": 9, "costUSD": 0.01}}
NO_PROBE = dict(store.DEFAULT_CONFIG["probe"], enabled=False)


def good(answer="OK"):
    """What factory_runner.run returns for a run that worked."""
    return {"exitCode": 0, "timedOut": False, "durationMs": 5, "error": None, "stderr": "",
            "result": {"type": "result", "subtype": "success", "is_error": False,
                       "result": answer, "total_cost_usd": 0.01,
                       "credential_expires_at": "2027-01-08T12:00:00Z", "modelUsage": USAGE}}


def bad(error="run failed: error_max_turns", timed_out=False):
    return {"exitCode": 1, "timedOut": timed_out, "durationMs": 5, "error": error,
            "stderr": "", "result": None}


class Project(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name).resolve()
        self.path = self.root / "docs" / "backlog" / "product-backlog.json"
        core.init(self.path)
        self.specs = []

    def tearDown(self):
        self._dir.cleanup()

    def configure(self, **changes):
        cfg = store.load_config(self.path)
        cfg.update(changes)
        return store.save_config(self.path, cfg)

    def runner(self, done=None, during=None):
        """A fake factory_runner.run. `during(spec, on_start, on_heartbeat)`
        stands in for whatever the run does while it is going."""
        def run(spec, on_start=None, on_heartbeat=None):
            self.specs.append(spec)
            if during is not None:
                during(spec, on_start, on_heartbeat)
            return done if done is not None else good()
        return run

    def tick(self, runner=None, now=NOW, stages=None):
        return factory.tick(self.path, runner=runner or self.runner(), now=now,
                            stages={} if stages is None else stages)

    def types(self):
        """Event types, oldest first."""
        return [e["type"] for e in reversed(events.recent(self.path, 200))]

    def state(self):
        return store.load_state(self.path)


class AdmissionTest(Project):
    def test_switched_off_by_default(self):
        self.assertEqual(self.tick()["outcome"], "disabled")
        self.assertEqual(self.specs, [])
        state = self.state()
        self.assertEqual(state["lastTick"], "2026-12-14T15:00:00Z")
        self.assertEqual(state["lastOutcome"], "disabled")
        self.assertEqual(state["refused"]["check"], "disabled")

    def test_a_repeated_refusal_is_logged_once(self):
        self.tick()
        self.tick(now=NOW + timedelta(minutes=10))
        self.assertEqual(self.types(), ["tick-refused"])

    def test_a_new_reason_is_logged_again(self):
        self.tick()
        self.configure(enabled=True)
        store.set_stop(self.path, "test", NOW)
        self.assertEqual(self.tick()["outcome"], "stopped")
        self.assertEqual(self.types(), ["tick-refused", "tick-refused"])
        self.assertEqual(self.specs, [])

    def test_inside_a_blackout_window(self):
        self.configure(enabled=True, blackout=MARKET)
        result = self.tick()
        self.assertEqual(result["outcome"], "blackout")
        self.assertIn("until 2026-12-14T21:00:00Z", result["detail"])
        self.assertEqual(self.specs, [])

    def test_a_run_that_could_reach_a_window_does_not_start(self):
        self.configure(enabled=True, blackout=MARKET)        # the probe may take 120 s
        result = self.tick(now=datetime(2026, 12, 14, 14, 29, tzinfo=timezone.utc))
        self.assertEqual(result["outcome"], "blackout")
        self.assertIn("opens at 2026-12-14T14:30:00Z", result["detail"])
        self.assertEqual(self.specs, [])

    def test_nothing_to_do_inside_a_window_is_just_idle(self):
        self.configure(enabled=True, blackout=MARKET, probe=NO_PROBE)
        self.assertEqual(self.tick()["outcome"], "idle")
        self.assertIsNone(self.state()["refused"])

    def test_another_tick_holds_the_lock(self):
        self.configure(enabled=True)
        with store.tick_lock(self.path) as held:
            self.assertTrue(held)
            self.assertEqual(self.tick(), {"outcome": "locked"})
        self.assertEqual(self.specs, [])
        self.assertIsNone(self.state()["lastTick"])

    def test_a_refusal_clears_once_work_runs(self):
        self.tick()
        self.configure(enabled=True)
        self.tick()
        self.assertIsNone(self.state()["refused"])


class ProbeTest(Project):
    def setUp(self):
        super().setUp()
        self.configure(enabled=True)

    def test_the_first_tick_of_the_day_runs_the_probe(self):
        result = self.tick()
        self.assertEqual((result["outcome"], result["stage"], result["item"], result["result"]),
                         ("ran", "probe", None, "ok"))
        spec = self.specs[0]
        self.assertEqual((spec["prompt"], spec["model"], spec["maxTurns"], spec["tools"]),
                         (factory.PROBE_PROMPT, "haiku", 1, ""))
        self.assertEqual(spec["timeoutSeconds"], 120)
        self.assertEqual(len(spec["sessionId"]), 36)
        state = self.state()
        self.assertEqual(state["probe"], {"at": "2026-12-14T15:00:00Z", "ok": True, "error": None,
                                          "credentialExpiresAt": "2027-01-08T12:00:00Z"})
        self.assertEqual(state["lastProbeDay"], "2026-12-14")
        self.assertIsNone(state["run"])
        self.assertEqual(self.types(), ["run-started", "run-finished"])
        finished = events.recent(self.path, 1)[0]
        self.assertEqual((finished["outcome"], finished["usage"], finished["costUsd"]),
                         ("ok", USAGE, 0.01))

    def test_once_a_day(self):
        self.tick()
        self.assertEqual(self.tick(now=NOW + timedelta(hours=1))["outcome"], "idle")
        self.assertEqual(len(self.specs), 1)
        self.assertEqual(self.tick(now=NOW + timedelta(days=1))["outcome"], "ran")
        self.assertEqual(len(self.specs), 2)

    def test_a_failed_probe_is_recorded_and_not_retried_that_day(self):
        result = self.tick(self.runner(bad("run failed: authentication_error")))
        self.assertEqual(result["result"], "failed")
        probe = self.state()["probe"]
        self.assertEqual((probe["ok"], probe["error"]),
                         (False, "run failed: authentication_error"))
        self.assertEqual(self.tick()["outcome"], "idle")

    def test_a_timeout(self):
        result = self.tick(self.runner(bad("timed out after 120s", timed_out=True)))
        self.assertEqual(result["result"], "timeout")
        self.assertFalse(self.state()["probe"]["ok"])

    def test_a_wrong_answer_fails(self):
        self.assertEqual(self.tick(self.runner(good("Sure! OK")))["result"], "failed")
        self.assertEqual(self.state()["probe"]["error"], "the probe did not answer OK")

    def test_the_run_is_visible_while_it_is_going(self):
        seen = {}

        def during(spec, on_start, on_heartbeat):
            on_start(4242)
            on_heartbeat()
            seen.update(store.load_state(self.path)["run"])

        self.tick(self.runner(during=during))
        self.assertEqual((seen["id"], seen["stage"], seen["item"], seen["pid"]),
                         ("20261214T150000Z-probe", "probe", None, 4242))
        self.assertEqual(seen["timeoutSeconds"], 120)
        self.assertIsNone(self.state()["run"])

    def test_a_probe_ended_by_the_stop_switch_is_stopped_not_failed(self):
        def during(spec, on_start, on_heartbeat):
            store.set_stop(self.path, "test", NOW)

        result = self.tick(self.runner(bad("claude exited -15: "), during=during))
        self.assertEqual(result["result"], "stopped")


class RecoverTest(Project):
    def test_a_run_left_by_a_dead_tick_is_closed(self):
        self.configure(enabled=True, probe=NO_PROBE)
        state = self.state()
        state["run"] = {"id": "20261214T140000Z-probe", "stage": "probe", "item": None,
                        "startedAt": "2026-12-14T14:00:00Z", "heartbeat": "2026-12-14T14:00:30Z",
                        "pid": None, "timeoutSeconds": 120, "sessionId": "x"}
        store.save_state(self.path, state)
        self.assertEqual(self.tick()["outcome"], "idle")
        self.assertIsNone(self.state()["run"])
        self.assertEqual(self.types(), ["run-abandoned"])


class UpkeepTest(Project):
    def old_event(self):
        events.append(self.path, "run-finished", stage="probe", outcome="ok",
                      now=datetime(2026, 8, 20, tzinfo=timezone.utc))

    def test_once_a_day_the_log_is_rolled_and_old_run_folders_go(self):
        self.old_event()
        runs = store.runs_dir(self.path)
        old, new = runs / "old", runs / "new"
        for folder in (old, new):
            folder.mkdir(parents=True)
            (folder / "result.json").write_text("{}")
        os.utime(old, (NOW.timestamp() - 8 * 86400,) * 2)
        os.utime(new, (NOW.timestamp() - 86400,) * 2)
        log = store.launchd_log_path(self.path)
        log.write_bytes(b"x" * (factory.LAUNCHD_LOG_MAX + 1))

        self.tick()                                   # switched off: upkeep still runs

        self.assertTrue((store.factory_dir(self.path) / "events-2026-08.jsonl.gz").exists())
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())
        self.assertEqual(log.stat().st_size, factory.LAUNCHD_LOG_KEEP)
        self.assertIn("log-compressed", self.types())
        self.assertEqual(self.state()["lastUpkeepDay"], "2026-12-14")

    def test_not_twice_in_a_day(self):
        self.tick()
        self.old_event()
        self.tick(now=NOW + timedelta(hours=2))
        self.assertTrue((store.factory_dir(self.path) / "events-2026-08.jsonl").exists())

    def test_an_unreadable_summary_does_not_stop_the_tick(self):
        self.configure(enabled=True, probe=NO_PROBE)
        (store.factory_dir(self.path) / "summary.json").mkdir(parents=True)
        self.assertEqual(self.tick()["outcome"], "idle")
        self.assertIn("upkeep-failed", self.types())
        self.assertEqual(self.state()["lastUpkeepDay"], "2026-12-14")


if __name__ == "__main__":
    unittest.main()
