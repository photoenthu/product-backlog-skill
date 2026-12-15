"""factory.tick: admission, the daily probe, recovery, upkeep and the stage
engine. No real run is ever started: every test hands tick a fake runner."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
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
        old = store.runs_dir(self.path) / "old"
        old.mkdir(parents=True)
        os.utime(old, (NOW.timestamp() - 8 * 86400,) * 2)
        log = store.launchd_log_path(self.path)
        log.write_bytes(b"x" * (factory.LAUNCHD_LOG_MAX + 1))
        self.assertEqual(self.tick()["outcome"], "idle")
        self.assertIn("upkeep-failed", self.types())
        self.assertFalse(old.exists())
        self.assertEqual(log.stat().st_size, factory.LAUNCHD_LOG_KEEP)
        self.assertEqual(self.state()["lastUpkeepDay"], "2026-12-14")


class UpkeepFailureTest(Project):
    def failures(self):
        return [e for e in events.recent(self.path, 50) if e["type"] == "upkeep-failed"]

    def test_a_failed_log_trim_is_reported(self):
        log = store.launchd_log_path(self.path)
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_bytes(b"x" * (factory.LAUNCHD_LOG_MAX + 1))
        real = Path.write_bytes

        def broken(self_, data):
            if self_ == log:
                raise OSError("disk full")
            return real(self_, data)

        with mock.patch.object(Path, "write_bytes", broken):
            self.tick()
        self.assertEqual(len(self.failures()), 1)
        self.assertIn("disk full", self.failures()[0]["error"])
        self.assertEqual(self.state()["lastUpkeepDay"], "2026-12-14")

    def test_one_bad_run_folder_does_not_stop_the_purge(self):
        runs = store.runs_dir(self.path)
        first, second = runs / "a-old", runs / "b-old"
        for folder in (first, second):
            folder.mkdir(parents=True)
            os.utime(folder, (NOW.timestamp() - 8 * 86400,) * 2)
        real = Path.stat

        def stat(self_, *a, **k):
            if self_.name == "a-old":
                raise OSError("denied")
            return real(self_, *a, **k)

        real_iter = Path.iterdir
        order = lambda self_: iter(sorted(real_iter(self_)))   # a-old first, deterministically
        with mock.patch.object(Path, "stat", stat), mock.patch.object(Path, "iterdir", order):
            self.tick()
        self.assertTrue(first.exists())
        self.assertFalse(second.exists())
        self.assertEqual(len(self.failures()), 1)


class Sleeper(Project):
    """Recovery against real processes. Each is a harmless sleeper that is
    always killed and reaped; none is ever the real claude binary."""

    def sleeper(self, session_id, ignore_term=False):
        code = "import time; time.sleep(60)"
        if ignore_term:
            code = ("import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                    "print('ready', flush=True); time.sleep(60)")
        proc = subprocess.Popen([sys.executable, "-c", code, "--session-id", session_id],
                                start_new_session=True, stdout=subprocess.PIPE, text=True)

        def cleanup():
            try:
                os.killpg(proc.pid, 9)
            except OSError:
                pass
            proc.wait()
            proc.stdout.close()

        self.addCleanup(cleanup)
        if ignore_term:
            proc.stdout.readline()
        else:
            deadline = time.time() + 5
            while not factory._is_the_run(proc.pid, session_id) and time.time() < deadline:
                time.sleep(0.05)
        return proc

    def leave_run(self, **changes):
        run = {"id": "20261214T060000Z-probe", "stage": "probe", "item": None,
               "startedAt": "2026-12-14T06:00:00Z", "heartbeat": "2026-12-14T06:00:30Z",
               "pid": None, "timeoutSeconds": 120, "sessionId": "x"}
        run.update(changes)
        state = self.state()
        state["run"] = run
        store.save_state(self.path, state)

    def abandoned(self):
        return [e for e in events.recent(self.path, 50) if e["type"] == "run-abandoned"]

    def alive(self, proc):
        return proc.poll() is None


class RecoverProcessTest(Sleeper):
    def setUp(self):
        super().setUp()
        self.configure(enabled=True, probe=NO_PROBE)

    def test_a_live_run_far_past_its_limit_is_ended(self):
        proc = self.sleeper("aaaa-1111")
        self.leave_run(pid=proc.pid, sessionId="aaaa-1111")
        self.assertEqual(self.tick()["outcome"], "idle")
        self.assertTrue(self.abandoned()[0]["killed"])
        proc.wait(timeout=10)
        self.assertIsNone(self.state()["run"])

    def test_a_process_that_is_not_the_run_is_left_alone(self):
        proc = self.sleeper("aaaa-1111")
        self.leave_run(pid=proc.pid, sessionId="some-other-id")
        self.tick()
        self.assertFalse(self.abandoned()[0]["killed"])
        self.assertIsNone(self.state()["run"])
        self.assertTrue(self.alive(proc))

    def test_the_identity_check(self):
        mine = self.sleeper("aaaa-1111")
        other = self.sleeper("bbbb-2222")
        self.assertTrue(factory._is_the_run(mine.pid, "aaaa-1111"))
        self.assertFalse(factory._is_the_run(other.pid, "aaaa-1111"))
        self.assertFalse(factory._is_the_run(mine.pid, ""))
        self.assertFalse(factory._is_the_run(mine.pid, None))
        self.assertFalse(factory._is_the_run(mine.pid, 5))
        self.assertFalse(factory._is_the_run(0, "aaaa-1111"))
        self.assertFalse(factory._is_the_run("1", "aaaa-1111"))
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        self.assertFalse(factory._is_the_run(gone.pid, "aaaa-1111"))
        for huge in (2**31, 2**40, 2**63):
            self.assertFalse(factory._is_the_run(huge, "aaaa-1111"))

    def test_the_session_id_is_matched_as_a_whole_token(self):
        longer = self.sleeper("abcd")
        self.assertFalse(factory._is_the_run(longer.pid, "abc"))
        self.assertTrue(factory._is_the_run(longer.pid, "abcd"))
        shorter = self.sleeper("abc")
        self.assertFalse(factory._is_the_run(shorter.pid, "abcd"))
        self.assertTrue(factory._is_the_run(shorter.pid, "abc"))

    def test_the_process_must_lead_its_own_group(self):
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)",
                                 "--session-id", "cccc-3333"])      # same group as the test
        self.addCleanup(lambda: (proc.kill(), proc.wait()))
        deadline = time.time() + 5
        while time.time() < deadline:
            shown = subprocess.run(["ps", "-o", "command=", "-p", str(proc.pid)],
                                   capture_output=True, text=True).stdout
            if "--session-id cccc-3333" in shown:
                break
            time.sleep(0.05)
        self.assertIn("--session-id cccc-3333", shown)      # the command line matches...
        self.assertFalse(factory._is_the_run(proc.pid, "cccc-3333"))   # ...only the group fails

    def test_a_process_that_ignores_sigterm_is_still_ended(self):
        proc = self.sleeper("dddd-4444", ignore_term=True)
        self.leave_run(pid=proc.pid, sessionId="dddd-4444")
        with mock.patch.object(factory, "KILL_GRACE_SECONDS", 0.5):
            self.tick()
        self.assertTrue(self.abandoned()[0]["killed"])
        proc.wait(timeout=10)

    def test_a_group_member_that_ignores_sigterm_does_not_outlive_recovery(self):
        code = ("import subprocess, sys, time\n"
                "c = subprocess.Popen([sys.executable, '-c', 'import signal, time; "
                "signal.signal(signal.SIGTERM, signal.SIG_IGN); print(1, flush=True); "
                "time.sleep(60)'], stdout=subprocess.PIPE, text=True)\n"
                "c.stdout.readline()\n"
                "print(c.pid, flush=True)\n"
                "time.sleep(60)\n")
        proc = subprocess.Popen([sys.executable, "-c", "import time\n" + code,
                                 "--session-id", "eeee-5555"],
                                start_new_session=True, stdout=subprocess.PIPE, text=True)

        def cleanup():
            try:
                os.killpg(proc.pid, 9)
            except OSError:
                pass
            proc.wait()
            proc.stdout.close()

        self.addCleanup(cleanup)
        child = int(proc.stdout.readline())          # printed once the child ignores SIGTERM
        self.leave_run(pid=proc.pid, sessionId="eeee-5555")
        with mock.patch.object(factory, "KILL_GRACE_SECONDS", 0.5):
            self.tick()
        deadline = time.time() + 5
        gone = False
        while time.time() < deadline and not gone:
            try:
                os.kill(child, 0)
                time.sleep(0.05)
            except ProcessLookupError:
                gone = True
        self.assertTrue(gone, "the SIGTERM-ignoring group member survived recovery")

    def test_a_falsy_run_record_is_cleared(self):
        for falsy in ({}, "", 0, []):
            state = self.state()
            state["run"] = falsy
            store.save_state(self.path, state)
            self.tick(now=NOW + timedelta(minutes=1 + len(self.abandoned())))
            self.assertIsNone(self.state()["run"])
        self.assertEqual(self.abandoned(), [])

    def test_badly_typed_run_records_are_cleared(self):
        for bad_run in ("garbage", 7, ["x"]):
            state = self.state()
            state["run"] = bad_run
            store.save_state(self.path, state)
            self.tick(now=NOW + timedelta(minutes=len(self.abandoned()) + 1))
            self.assertIsNone(self.state()["run"])
        for changes in ({"pid": "123"}, {"pid": 2**40}, {"timeoutSeconds": "120"},
                        {"startedAt": 5}):
            self.leave_run(**changes)
            self.tick(now=NOW + timedelta(minutes=len(self.abandoned()) + 10))
            self.assertIsNone(self.state()["run"])
        self.assertEqual(len(self.abandoned()), 7)
        self.assertFalse(any(e["killed"] for e in self.abandoned()))


class RunnerFailureTest(Project):
    def test_a_runner_that_raises_leaves_no_pid(self):
        self.configure(enabled=True)

        def during(spec, on_start, on_heartbeat):
            on_start(4242)
            raise RuntimeError("boom")

        with self.assertRaises(RuntimeError):
            self.tick(self.runner(during=during))
        run = self.state()["run"]
        self.assertIsNotNone(run)
        self.assertIsNone(run["pid"])

    def test_a_stopped_probe_is_tried_again_after_resume(self):
        self.configure(enabled=True)

        def during(spec, on_start, on_heartbeat):
            store.set_stop(self.path, "test", NOW)

        self.assertEqual(self.tick(self.runner(bad("claude exited -15: "),
                                               during=during))["result"], "stopped")
        state = self.state()
        self.assertIsNone(state["probe"])
        self.assertIsNone(state["lastProbeDay"])
        self.assertIn("run-finished", self.types())


class ClockTest(Project):
    def test_the_time_is_taken_again_after_upkeep(self):
        self.configure(enabled=True, blackout=MARKET)
        early = datetime(2026, 12, 14, 13, 0, tzinfo=timezone.utc)   # 08:00 in New York
        times = iter([early, early, NOW])    # lastTick, the tick's start, after upkeep
        last = []

        def clock():
            last.append(next(times, NOW))
            return last[-1]

        with mock.patch.object(store, "now_utc", clock):
            result = factory.tick(self.path, runner=self.runner(), stages={})
        self.assertEqual(result["outcome"], "blackout")   # judged at the reading taken after upkeep


if __name__ == "__main__":
    unittest.main()
