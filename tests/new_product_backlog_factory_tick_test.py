"""factory.tick: admission, the daily probe, recovery, upkeep and the stage
engine. No real run is ever started: every test hands tick a fake runner, or
the real runner with a fake binary that only sleeps."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))     # support

import contextlib
import copy
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))     # fake_telegram, support

# A test process can never start the real claude: see factory_runner.NO_REAL_RUNS_ENV.
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import core  # noqa: E402
import factory  # noqa: E402
import factory_events as events  # noqa: E402
import factory_exec  # noqa: E402
import factory_governor as governor  # noqa: E402
import factory_jobs  # noqa: E402
import factory_machine as machine  # noqa: E402
import factory_runner  # noqa: E402
import factory_stages  # noqa: E402
import factory_store as store  # noqa: E402
import factory_telegram as telegram  # noqa: E402
from fake_telegram import FakeTelegram, TOKEN as TELEGRAM_TOKEN  # noqa: E402
from support import folder_locked, group_gone, requires_ps, temporary_work_dir, requires_unix  # noqa: E402
import support  # noqa: E402

NOW = datetime(2026, 12, 14, 15, 0, 0, tzinfo=timezone.utc)   # a Monday; 10:00 in New York
MARKET = [{"days": ["mon", "tue", "wed", "thu", "fri"], "start": "09:30", "end": "16:00",
           "tz": "America/New_York"}]
USAGE = {"claude-haiku-5-5": {"inputTokens": 3, "outputTokens": 1, "cacheReadInputTokens": 0,
                              "cacheCreationInputTokens": 9, "costUSD": 0.01}}
NO_PROBE = dict(store.DEFAULT_CONFIG["probe"], enabled=False)


def good(answer="OK", **extra):
    """What factory_runner.run returns for a run that worked. `extra` sets
    meter, firstMeter, violation or tooLarge."""
    done = {"exitCode": 0, "timedOut": False, "durationMs": 5, "error": None, "stderr": "",
            "result": {"type": "result", "subtype": "success", "is_error": False,
                       "result": answer, "total_cost_usd": 0.01,
                       "credential_expires_at": "2027-01-08T12:00:00Z", "modelUsage": USAGE},
            "meter": None, "firstMeter": None, "violation": None, "tooLarge": False}
    done.update(extra)
    return done


def bad(error="run failed: error_max_turns", timed_out=False, **extra):
    done = {"exitCode": 1, "timedOut": timed_out, "durationMs": 5, "error": error,
            "stderr": "", "result": None,
            "meter": None, "firstMeter": None, "violation": None, "tooLarge": False}
    done.update(extra)
    return done


def info(util=0.12, status="allowed", window="seven_day", resets=None):
    """A raw rate_limit_info, as the stream carries it."""
    epoch = int((resets or NOW + timedelta(days=3)).timestamp())
    return {"status": status, "rateLimitType": window, "resetsAt": epoch,
            "isUsingOverage": False,
            "unifiedWindows": {window: {"utilization": util, "resetsAt": epoch,
                                        "status": status}}}


class Project(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name).resolve()
        self.path = self.root / "docs" / "backlog" / "product-backlog.json"
        core.init(self.path)
        self.specs = []
        # Never the real machine folder: see factory_machine.py.
        # Outside self.root: some tests make that a git repo, and a machine
        # folder inside it would show up as an untracked file.
        self._machine_tmp = tempfile.TemporaryDirectory()
        self.machine_dir = Path(self._machine_tmp.name).resolve() / "machine"
        self._machine_before = os.environ.get(machine.ENV)
        os.environ[machine.ENV] = str(self.machine_dir)
        self.work_dir = temporary_work_dir(self)     # never the real work folders
        # The stand-in handlers below run at groom and triage, whose modes
        # are off by default: switch them on, as an operator would.
        self.set_modes(groom="on", triage="on")

    def set_modes(self, **modes):
        cfg = store.load_config(self.path)
        for name, mode in modes.items():
            cfg["stages"][name]["mode"] = mode
        store.save_config(self.path, cfg)

    def tearDown(self):
        if self._machine_before is None:
            os.environ.pop(machine.ENV, None)
        else:
            os.environ[machine.ENV] = self._machine_before
        self._machine_tmp.cleanup()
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

    def tick(self, runner=None, now=NOW, stages=None, jobs=None):
        return factory.tick(self.path, runner=runner or self.runner(), now=now,
                            stages={} if stages is None else stages,
                            jobs={} if jobs is None else jobs)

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

    def test_the_stop_for_every_factory_refuses_the_tick(self):
        self.configure(enabled=True)
        store.set_machine_stop("telegram", NOW)
        result = self.tick()
        self.assertEqual(result["outcome"], "stopped")
        self.assertEqual(result["detail"], "stopped by telegram (the stop applies to every "
                                           "factory on this computer)")
        self.assertEqual(self.state()["refused"]["detail"], result["detail"])
        self.assertEqual(self.specs, [])
        store.clear_machine_stop()
        self.assertNotEqual(self.tick(now=NOW + timedelta(minutes=10))["outcome"], "stopped")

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


class StateFileTest(Project):
    def test_a_state_file_that_cannot_be_read_fails_the_tick_and_changes_nothing(self):
        self.configure(enabled=True)
        store.state_path(self.path).mkdir()                 # read_text raises IsADirectoryError
        with self.assertRaises(core.BacklogError) as ctx:
            self.tick()
        self.assertIn("could not read the factory state", str(ctx.exception))
        self.assertTrue(store.state_path(self.path).is_dir())
        self.assertEqual(self.specs, [])

    def test_a_state_file_that_is_not_json_is_set_aside_and_said(self):
        self.configure(enabled=True, probe=NO_PROBE)
        store.state_path(self.path).write_text("{torn")
        self.assertEqual(self.tick()["outcome"], "idle")
        bad = list(store.factory_dir(self.path).glob("state.json.*.bad"))
        self.assertEqual(len(bad), 1)
        self.assertEqual(bad[0].read_text(), "{torn")
        reset = [e for e in events.recent(self.path, 10) if e["type"] == "state-reset"]
        self.assertEqual([e["file"] for e in reset], [bad[0].name])
        self.assertEqual(self.state()["lastOutcome"], "idle")
        self.assertNotIn(store.RESET_NOTE, json.loads(store.state_path(self.path).read_text()))


class PluginUpdateTest(Project):
    """The tick writes one event when the plugin's version is another one than
    at the last tick: the weekly note tells an old trouble from a new one by it."""

    def at(self, version, **more):
        with mock.patch.object(store, "plugin_version", return_value=version):
            self.tick(**more)
        return [(e["from"], e["to"]) for e in reversed(events.recent(self.path, 50))
                if e["type"] == "plugin-updated"]

    def test_the_first_tick_only_remembers_it(self):
        self.assertEqual(self.at("0.27.0"), [])
        self.assertEqual(self.state()["plugin"], "0.27.0")

    def test_another_version_is_one_event(self):
        self.at("0.27.0")
        self.assertEqual(self.at("0.28.0"), [("0.27.0", "0.28.0")])
        self.assertEqual(self.at("0.28.0"), [("0.27.0", "0.28.0")])

    def test_a_version_nobody_can_read_changes_nothing(self):
        self.at("0.27.0")
        self.assertEqual(self.at(None), [])
        self.assertEqual(self.state()["plugin"], "0.27.0")

    def test_an_event_that_cannot_be_written_is_tried_again(self):
        self.at("0.27.0")
        real = events.append

        def refuse(path, type_, *args, **fields):
            if type_ == "plugin-updated":
                raise OSError("disk full")
            return real(path, type_, *args, **fields)
        with mock.patch.object(events, "append", refuse), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.at("0.28.0"), [])
        self.assertEqual(self.at("0.28.0"), [("0.27.0", "0.28.0")])

    def test_a_damaged_memory_is_as_none(self):
        store.save_state(self.path, dict(self.state(), plugin=["x"]))
        self.assertEqual(self.at("0.28.0"), [])

    def test_the_version_is_the_plugins_own(self):
        plugin = json.loads((SCRIPTS.parents[2] / ".claude-plugin" / "plugin.json").read_text())
        self.assertEqual(store.plugin_version(), plugin["version"])

    def test_a_file_that_holds_none_is_none(self):
        for text in (None, "{", "[]", "{}", '{"version": 5}', '{"version": "a\\nb"}',
                     '{"version": "%s"}' % ("9" * 99)):
            file = self.root / "plugin.json"
            file.unlink(missing_ok=True)
            if text is not None:
                file.write_text(text)
            self.assertIsNone(store.plugin_version(file), text)


class MissingBacklogTest(Project):
    def test_a_tick_on_a_backlog_that_is_gone_creates_nothing(self):
        gone = self.root / "elsewhere" / "docs" / "backlog" / "product-backlog.json"
        with self.assertRaises(core.BacklogError) as ctx:
            factory.tick(gone, runner=self.runner(), now=NOW, stages={})
        self.assertIn("no backlog at", str(ctx.exception))
        self.assertFalse((gone.parent / "factory").exists())
        self.assertFalse(gone.parent.exists())
        self.assertEqual(self.specs, [])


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
                                          "credentialExpiresAt": "2027-01-08T12:00:00Z",
                                          "meter": False})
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

    def test_a_failed_probe_is_recorded_and_not_retried_at_once(self):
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

    def test_any_answer_passes(self):
        # The reply's text is not examined: a result object is the proof.
        self.assertEqual(self.tick(self.runner(good("Sure! OK")))["result"], "ok")
        probe = self.state()["probe"]
        self.assertEqual((probe["ok"], probe["error"]), (True, None))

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


# On Windows the job's launcher trims its log, while nothing writes in it.
LOG_LEFT = factory.LAUNCHD_LOG_MAX + 1 if os.name == "nt" else factory.LAUNCHD_LOG_KEEP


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
        self.assertEqual(log.stat().st_size, LOG_LEFT)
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
        self.assertEqual(log.stat().st_size, LOG_LEFT)
        self.assertEqual(self.state()["lastUpkeepDay"], "2026-12-14")


class UpkeepFailureTest(Project):
    def failures(self):
        return [e for e in events.recent(self.path, 50) if e["type"] == "upkeep-failed"]

    @support.requires_unix("the job's launcher trims its log on Windows")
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

    @requires_ps
    def test_a_live_run_far_past_its_limit_is_ended(self):
        proc = self.sleeper("aaaa-1111")
        self.leave_run(pid=proc.pid, sessionId="aaaa-1111")
        self.assertEqual(self.tick()["outcome"], "idle")
        self.assertTrue(self.abandoned()[0]["killed"])
        proc.wait(timeout=10)
        self.assertIsNone(self.state()["run"])

    @support.requires_unix("a process group")
    def test_a_process_that_is_not_the_run_is_left_alone(self):
        proc = self.sleeper("aaaa-1111")
        self.leave_run(pid=proc.pid, sessionId="some-other-id")
        self.tick()
        self.assertFalse(self.abandoned()[0]["killed"])
        self.assertIsNone(self.state()["run"])
        self.assertTrue(self.alive(proc))

    @requires_ps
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

    @requires_ps
    def test_the_session_id_is_matched_as_a_whole_token(self):
        longer = self.sleeper("abcd")
        self.assertFalse(factory._is_the_run(longer.pid, "abc"))
        self.assertTrue(factory._is_the_run(longer.pid, "abcd"))
        shorter = self.sleeper("abc")
        self.assertFalse(factory._is_the_run(shorter.pid, "abcd"))
        self.assertTrue(factory._is_the_run(shorter.pid, "abc"))

    @requires_ps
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

    @requires_ps
    def test_a_process_that_ignores_sigterm_is_still_ended(self):
        proc = self.sleeper("dddd-4444", ignore_term=True)
        self.leave_run(pid=proc.pid, sessionId="dddd-4444")
        with mock.patch.object(factory, "KILL_GRACE_SECONDS", 0.5):
            self.tick()
        self.assertTrue(self.abandoned()[0]["killed"])
        proc.wait(timeout=10)

    @requires_ps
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
        # A run record that is not an object is dropped by load_state (it names
        # no process to abandon); the four with a bad field are abandoned.
        self.assertEqual(len(self.abandoned()), 4)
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


def handler(target="triage", problems=None):
    """A stage handler as a later sub-project would register it. Its spec
    takes the context too, so a test may add "context": True."""
    return {
        "spec": lambda item, cfg, result_path, *ctx: {
            "prompt": f"groom {item['id']} and write {result_path}", "model": "opus",
            "maxTurns": 40, "maxBudgetUsd": 5, "timeoutSeconds": 900, "tools": "Read"},
        "validate": lambda result, item: list(problems or []),
        "next": lambda item, result: target,
    }


class StageTest(Project):
    def setUp(self):
        super().setUp()
        self.configure(enabled=True, probe=NO_PROBE)
        self.a = self.add("A")

    def add(self, name, priority="medium", stage="groom"):
        data = core.load(self.path)
        item = core.add_item(data, name=name, priority=priority)
        if stage:
            core.set_factory(data, item["id"], {
                "stage": stage, "stageSince": "2026-12-14T00:00:00Z", "attempts": {}})
        core.save(self.path, data)
        return item["id"]

    def writes(self, result=None, done=None):
        """A runner that leaves a result file, as a stage skill would."""
        def during(spec, on_start, on_heartbeat):
            Path(spec["resultPath"]).write_text(
                json.dumps({"verdict": "stands"} if result is None else result))
        return self.runner(done, during=during)

    def factory_of(self, item_id):
        return core.get_item(core.load(self.path), item_id).get("factory")

    def test_a_good_run_moves_the_item_on(self):
        result = self.tick(self.writes(), stages={"groom": handler()})
        self.assertEqual((result["outcome"], result["stage"], result["item"], result["result"]),
                         ("ran", "groom", self.a, "ok"))
        self.assertEqual(self.factory_of(self.a), {
            "stage": "triage", "stageSince": "2026-12-14T15:00:00Z", "attempts": {}})
        spec = self.specs[0]
        self.assertEqual(spec["cwd"], str(self.root))
        result_path = Path(spec["resultPath"])
        self.assertEqual(result_path.name, "result.json")
        self.assertEqual(result_path.parent.name, f"20261214T150000Z-groom-{self.a}")
        self.assertEqual(result_path.parent.parent, store.runs_dir(self.path))
        self.assertIn(str(result_path), spec["prompt"])
        self.assertEqual(self.types(), ["run-started", "run-finished", "stage-advanced"])

    def test_highest_priority_first_then_lowest_id(self):
        self.add("B")
        c = self.add("C", priority="critical")
        stages = {"groom": handler()}
        self.assertEqual(self.tick(self.writes(), stages=stages)["item"], c)
        self.assertEqual(self.tick(self.writes(), stages=stages)["item"], self.a)

    def test_stages_without_a_handler_and_the_waiting_stages_are_skipped(self):
        self.add("B", stage="build")
        self.add("C", stage="parked")
        self.add("D", stage="decide")
        self.add("E", stage=None)
        stages = {"groom": handler("build"), "parked": handler(), "decide": handler()}
        self.assertEqual(self.tick(self.writes(), stages=stages)["item"], self.a)
        self.assertEqual(self.tick(self.writes(), stages=stages)["outcome"], "idle")

    def test_no_result_file_is_a_failed_attempt(self):
        result = self.tick(stages={"groom": handler()})
        self.assertEqual(result["result"], "invalid-result")
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["attempts"], state["lastError"]),
                         ("groom", {"groom": 1}, "the run wrote no result file"))
        self.assertEqual(self.types()[-1], "stage-failed")

    def test_the_second_failure_parks_the_item(self):
        stages = {"groom": handler()}
        self.tick(stages=stages)
        self.tick(stages=stages, now=NOW + timedelta(minutes=10))
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["parkedFrom"], state["attempts"]),
                         ("parked", "groom", {"groom": 2}))
        self.assertIn("groom failed 2 times", state["parkedReason"])
        self.assertEqual(self.types()[-1], "item-parked")
        self.assertEqual(self.tick(stages=stages, now=NOW + timedelta(minutes=20))["outcome"],
                         "idle")

    def test_a_result_the_handler_rejects(self):
        self.tick(self.writes(), stages={"groom": handler(problems=["verdict: unknown value"])})
        self.assertEqual(self.factory_of(self.a)["lastError"], "verdict: unknown value")

    def test_a_result_that_is_not_an_object(self):
        self.tick(self.writes(result=[1]), stages={"groom": handler()})
        self.assertEqual(self.factory_of(self.a)["lastError"],
                         "the result file must hold a JSON object")

    def test_a_failed_run_then_a_timeout(self):
        stages = {"groom": handler()}
        self.assertEqual(self.tick(self.writes(done=bad()), stages=stages)["result"], "failed")
        late = self.tick(self.writes(done=bad("timed out after 900s", timed_out=True)),
                         stages=stages, now=NOW + timedelta(minutes=10))
        self.assertEqual(late["result"], "timeout")
        self.assertEqual(self.factory_of(self.a)["stage"], "parked")

    def test_an_unknown_next_stage_is_a_failure(self):
        self.tick(self.writes(), stages={"groom": handler("nowhere")})
        state = self.factory_of(self.a)
        self.assertEqual(state["stage"], "groom")
        self.assertIn("unknown stage", state["lastError"])

    def test_success_keeps_the_attempt_history_and_drops_the_error(self):
        stages = {"groom": handler()}
        self.tick(stages=stages)                                    # one failure
        self.tick(self.writes(), stages=stages, now=NOW + timedelta(minutes=10))
        self.assertEqual(self.factory_of(self.a), {
            "stage": "triage", "stageSince": "2026-12-14T15:10:00Z",
            "attempts": {"groom": 1}})

    def test_an_item_moved_during_the_run_is_left_alone(self):
        def during(spec, on_start, on_heartbeat):
            data = core.load(self.path)
            core.set_factory(data, self.a, {"stage": "decide", "stageSince": "x",
                                            "attempts": {}})
            core.save(self.path, data)

        self.tick(self.runner(during=during), stages={"groom": handler()})
        self.assertEqual(self.factory_of(self.a)["stage"], "decide")
        self.assertEqual(self.types(), ["run-started", "run-finished"])

    def test_a_run_ended_by_the_stop_switch_is_not_an_attempt(self):
        def during(spec, on_start, on_heartbeat):
            store.set_stop(self.path, "test", NOW)

        result = self.tick(self.runner(bad("claude exited -15: "), during=during),
                           stages={"groom": handler()})
        self.assertEqual(result["result"], "stopped")
        self.assertEqual(self.factory_of(self.a)["attempts"], {})

    def test_a_run_abandoned_by_a_dead_tick_counts_as_a_failure(self):
        state = self.state()
        state["run"] = {"id": "r", "stage": "groom", "item": self.a,
                        "startedAt": "2026-12-14T14:00:00Z", "heartbeat": "2026-12-14T14:00:30Z",
                        "pid": None, "timeoutSeconds": 900, "sessionId": "x"}
        store.save_state(self.path, state)
        self.tick(stages={})
        self.assertEqual(self.factory_of(self.a)["attempts"], {"groom": 1})
        self.assertEqual(self.types(), ["run-abandoned", "stage-failed"])

    def test_recovery_ends_what_the_dead_ticks_run_left_before_charging_it(self):
        # M4: the run id names its leftovers (factory_runner.RUN_ENV). The
        # ending is a stand-in here: no process table is read.
        run_id = "20261214T140000Z-build-" + self.a
        value = run_id + ".0123456789abcdef"
        inside = str(factory.factory_workspace.confine_roots()[0] / "p" / self.a / "build")
        state = self.state()
        state["run"] = {"id": run_id, "stage": "groom", "item": self.a,
                        "startedAt": "2026-12-14T14:00:00Z", "heartbeat": "2026-12-14T14:00:30Z",
                        "pid": None, "timeoutSeconds": 900, "sessionId": "x",
                        "mark": value, "cwd": inside}
        store.save_state(self.path, state)
        calls = []

        def ending(marks, folders, roots, procs=None):
            calls.append((marks, folders, roots, self.factory_of(self.a).get("attempts")))
            return {"ended": 2, "problem": None}

        with mock.patch.object(factory.factory_exec, "end_left_behind", ending):
            self.tick(stages={})
        # m5, m6: by the recorded value, in the recorded working folder.
        self.assertEqual(calls, [([f"{factory_runner.RUN_ENV}={value}"], [inside],
                                  factory.factory_workspace.confine_roots(), {})])
        self.assertEqual(self.factory_of(self.a)["attempts"], {"groom": 1})
        self.assertEqual(self.types(), ["left-behind-ended", "run-abandoned", "stage-failed"])
        [found] = [e for e in events.recent(self.path, 50) if e["type"] == "left-behind-ended"]
        self.assertEqual((found["item"], found["stage"], found["count"]), (self.a, "groom", 2))
        # A record without a value (an older plugin's), with one that is not
        # its id's, or with an id that is not a run id ends nothing.
        for extra in ({}, {"mark": run_id}, {"mark": value.replace(self.a, "BL-999")},
                      {"id": "../x", "mark": "../x.0123456789abcdef"}):
            with self.subTest(extra=extra):
                state = self.state()
                state["run"] = dict({"id": run_id, "stage": "groom", "item": self.a,
                                     "startedAt": "2026-12-14T14:00:00Z", "pid": None,
                                     "sessionId": "x"}, **extra)
                store.save_state(self.path, state)
                with mock.patch.object(factory.factory_exec, "end_left_behind", ending):
                    self.tick(stages={})
                self.assertEqual(len(calls), 1)

    def test_a_runs_working_folder_is_a_folder_to_end_in_only_inside_a_root(self):
        # I2: a later stage whose working folder is the main repository is
        # matched by the run's variable alone.
        calls = []

        def ending(marks, folders, roots, procs=None):
            calls.append(list(folders))
            return {"ended": 0, "problem": None}

        run_id = "20261214T140000Z-build-" + self.a
        value = run_id + ".0123456789abcdef"
        work = {"runId": run_id, "item": self.a, "stage": "build"}
        inside = str(factory.factory_workspace.confine_roots()[0] / "p" / "BL-001" / "build")
        with mock.patch.object(factory.factory_exec, "end_left_behind", ending):
            for cwd in (inside, os.path.dirname(self.path), "/", None):
                factory._end_run_left_behind(self.path, work, {
                    "cwd": cwd, "extraEnv": {factory_runner.RUN_ENV: value}})
            # m6: the run id alone, or another run's value, ends nothing.
            for named in (run_id, "20261214T140000Z-build-BL-999.0123456789abcdef"):
                factory._end_run_left_behind(self.path, work, {
                    "cwd": inside, "extraEnv": {factory_runner.RUN_ENV: named}})
        self.assertEqual(calls, [[inside], [], [], []])

    def test_a_run_id_has_the_shape_the_ending_accepts(self):
        for stage, item in (("build", self.a), ("probe", None), ("prioritize", None)):
            with self.subTest(stage=stage):
                self.assertTrue(factory.factory_exec.RUN_ID.fullmatch(
                    factory._run_id(NOW, stage, item)))

    def test_the_blackout_check_uses_the_stage_run_length(self):
        self.configure(blackout=MARKET)                 # the handler's run may take 15 min
        stages = {"groom": handler()}
        early = datetime(2026, 12, 14, 13, 0, tzinfo=timezone.utc)
        self.assertEqual(self.tick(self.writes(), stages=stages, now=early)["outcome"], "ran")
        b = self.add("B")
        close = datetime(2026, 12, 14, 14, 20, tzinfo=timezone.utc)
        self.assertEqual(self.tick(self.writes(), stages=stages, now=close)["outcome"],
                         "blackout")
        self.assertEqual(list(store.runs_dir(self.path).glob("*-" + b)), [])


def git(cwd, *args):
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    if r.returncode:
        raise AssertionError(f"git {' '.join(args)} failed: {r.stderr}")
    return r.stdout


class CommitTest(Project):
    """The launcher commits its own row changes, and only those. The operator
    works on the same branch, so their staged, unstaged and untracked files
    must come through a tick untouched."""

    def setUp(self):
        super().setUp()
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "config", "user.email", "factory@example.com")
        git(self.root, "config", "user.name", "Factory Test")
        git(self.root, "config", "commit.gpgsign", "false")
        git(self.root, "config", "core.hooksPath", str(self.root / ".git" / "hooks"))
        (self.root / "src").mkdir()
        (self.root / "src" / "a.py").write_text("one\n")
        (self.root / "src" / "b.py").write_text("one\n")
        self.configure(enabled=True, probe=NO_PROBE)
        data = core.load(self.path)
        self.a = core.add_item(data, name="A")["id"]
        core.set_factory(data, self.a, {"stage": "groom", "stageSince": "x", "attempts": {}})
        core.save(self.path, data)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "base")

    def test_only_the_backlog_is_committed(self):
        (self.root / "src" / "a.py").write_text("two\n")              # unstaged
        (self.root / "src" / "b.py").write_text("two\n")
        git(self.root, "add", "src/b.py")                             # staged
        (self.root / "notes.txt").write_text("mine\n")                # untracked

        def during(spec, on_start, on_heartbeat):
            Path(spec["resultPath"]).write_text("{}")

        self.tick(self.runner(during=during), stages={"groom": handler()})

        self.assertEqual(git(self.root, "log", "-1", "--format=%s").strip(),
                         f"chore(backlog): factory: {self.a} groom -> triage")
        self.assertEqual(git(self.root, "show", "--name-only", "--format=", "HEAD").split(),
                         ["docs/backlog/product-backlog.json"])
        self.assertEqual(sorted(git(self.root, "status", "--porcelain").splitlines()),
                         sorted([" M src/a.py", "M  src/b.py", "?? notes.txt"]))


@support.builds_here
class CommitFailedTest(Project):
    """A launcher commit that git refuses (a pre-commit hook that exits 1)
    is visible: one commit-failed event when the reason changes, the last
    failure in the state, cleared by the next commit that succeeds. It never
    fails the tick or changes the run's outcome."""

    def setUp(self):
        super().setUp()
        self.set_modes(build="on")      # move("build") then runs a stand-in at build
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "config", "user.email", "factory@example.com")
        git(self.root, "config", "user.name", "Factory Test")
        git(self.root, "config", "commit.gpgsign", "false")
        git(self.root, "config", "core.hooksPath", str(self.root / ".git" / "hooks"))
        self.configure(enabled=True, probe=NO_PROBE)
        data = core.load(self.path)
        self.a = core.add_item(data, name="A")["id"]
        core.set_factory(data, self.a, {"stage": "groom", "stageSince": "x", "attempts": {}})
        core.save(self.path, data)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "base")
        self.hook = self.root / ".git" / "hooks" / "pre-commit"
        self.hook.parent.mkdir(parents=True, exist_ok=True)
        self.hook.write_text("#!/bin/sh\necho 'lint: refused' >&2\nexit 1\n")
        self.hook.chmod(0o755)

    def move(self, target):
        def during(spec, on_start, on_heartbeat):
            Path(spec["resultPath"]).write_text("{}")
        stage = core.get_item(core.load(self.path), self.a)["factory"]["stage"]
        return self.tick(self.runner(during=during), stages={stage: handler(target)})

    def test_a_refused_commit_is_an_event_and_a_state_fact_until_one_succeeds(self):
        result = self.move("triage")
        self.assertEqual((result["outcome"], result["result"]), ("ran", "ok"))
        self.assertEqual(core.get_item(core.load(self.path), self.a)["factory"]["stage"], "triage")
        self.assertEqual(git(self.root, "log", "-1", "--format=%s").strip(), "base")
        failed = [e for e in events.recent(self.path, 50) if e["type"] == "commit-failed"]
        self.assertEqual(len(failed), 1)
        self.assertIn("lint: refused", failed[0]["reason"])
        fact = self.state()["commitFailed"]
        self.assertIn("lint: refused", fact["reason"])
        self.assertEqual(fact["at"], store.iso(NOW))
        self.assertEqual(self.state()["lastOutcome"], "ran")

        self.move("build")              # the same reason again: no second event
        self.assertEqual(self.types().count("commit-failed"), 1)
        self.assertIsNotNone(self.state()["commitFailed"])

        self.hook.unlink()
        self.move("decide")
        self.assertIsNone(self.state()["commitFailed"])
        self.assertEqual(git(self.root, "log", "-1", "--format=%s").strip(),
                         f"chore(backlog): factory: {self.a} build -> decide")

    def test_factory_status_prints_the_last_failure(self):
        import backlog
        self.move("triage")
        lines = backlog._factory_lines(factory.status(self.path, now=NOW))
        [line] = [line for line in lines if line.startswith("commit: ")]
        self.assertTrue(line.startswith("commit: The factory could not save its changes to git: "),
                        line)
        self.assertIn("lint: refused", line)
        self.assertTrue(line.endswith("Nothing is lost; the changes wait until a commit works. "
                                      f"(last refused at {store.iso(NOW)})"), line)

    def put_failed(self):
        state = self.state()
        state["commitFailed"] = {"at": "2026-12-14T14:00:00Z", "since": "2026-12-14T14:00:00Z",
                                 "reason": "lint: refused"}
        store.save_state(self.path, state)

    def test_a_tick_clears_the_fact_when_nothing_is_left_to_commit(self):
        # The operator committed by hand (or the hook was fixed and a later
        # commit went through): the tree is clean, so the fact is stale.
        self.put_failed()
        self.assertEqual(self.tick()["outcome"], "idle")
        self.assertIsNone(self.state()["commitFailed"])

    def test_a_tick_leaves_the_fact_while_an_owned_change_waits(self):
        self.put_failed()
        data = core.load(self.path)
        core.edit_item(data, self.a, notes="not committed")
        core.save(self.path, data)
        (self.root / "notes.txt").write_text("another session's\n")
        self.assertEqual(self.tick()["outcome"], "idle")
        self.assertEqual(self.state()["commitFailed"]["reason"], "lint: refused")

    def test_a_tree_that_cannot_be_read_leaves_the_fact(self):
        self.put_failed()
        import gitsync
        with mock.patch.object(gitsync.Committer, "pending", return_value=None):
            self.assertEqual(self.tick()["outcome"], "idle")
        self.assertIsNotNone(self.state()["commitFailed"])
        with mock.patch.object(gitsync.Committer, "pending", side_effect=RuntimeError("x")):
            self.assertEqual(self.tick(now=NOW + timedelta(minutes=10))["outcome"], "idle")
        self.assertIsNotNone(self.state()["commitFailed"])

    def test_a_switched_off_factory_leaves_the_fact(self):
        self.put_failed()
        self.configure(enabled=False)
        self.assertEqual(self.tick()["outcome"], "disabled")
        self.assertIsNotNone(self.state()["commitFailed"])

    def test_a_fact_the_state_cannot_hold_is_dropped(self):
        state = store.load_state(self.path)
        state["commitFailed"] = "garbage"
        store.save_state(self.path, state)
        self.assertIsNone(store.load_state(self.path)["commitFailed"])


def raising(**fns):
    """A handler whose named parts raise."""
    h = handler()
    for name, message in fns.items():
        def boom(*args, _m=message):
            raise ValueError(_m)
        h[name] = boom
    return h


class HandlerFailureTest(Project):
    # StageTest's fixtures, without re-running its tests.
    def setUp(self):
        Project.setUp(self)
        self.configure(enabled=True, probe=NO_PROBE)
        self.a = self.add("A")

    add = StageTest.add
    writes = StageTest.writes
    factory_of = StageTest.factory_of

    def test_a_refusal_of_next_is_said_in_its_own_words(self):
        """A BacklogError is a sentence written for the operator: the engine
        puts no name of its own in front of it."""
        h = handler()

        def refuse(*args):
            raise core.BacklogError("the drawing is too large.\n  A smaller one would fit.")
        h["next"] = refuse
        self.assertEqual(self.tick(self.writes(), stages={"groom": h})["result"],
                         "invalid-result")
        self.assertEqual(self.factory_of(self.a)["lastError"],
                         "the drawing is too large. A smaller one would fit.")

    def test_a_handler_may_take_its_item_back_in_place_of_parking_it(self):
        def back(item, now):
            return {"stage": "decide", "factory": {"concern": "could not"},
                    "event": ["went-back", {"round": 1}]}

        stages = {"groom": dict(raising(next="bad field"), gaveUp=back)}
        self.tick(self.writes(), stages=stages)
        self.assertEqual(self.factory_of(self.a)["stage"], "groom")     # one attempt is left
        self.tick(self.writes(), stages=stages, now=NOW + timedelta(minutes=10))
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["concern"], state["attempts"]),
                         ("decide", "could not", {"groom": 2}))
        self.assertNotIn("lastError", state)
        self.assertNotIn("parkedReason", state)
        found = [e for e in reversed(events.recent(self.path, 5))
                 if e["type"] in ("stage-failed", "stage-advanced", "went-back", "item-parked")]
        self.assertEqual([(e["type"], e["item"], e.get("to")) for e in found[-3:]],
                         [("stage-failed", self.a, None), ("stage-advanced", self.a, "decide"),
                          ("went-back", self.a, None)])
        self.assertEqual((found[-3]["attempts"], found[-2]["stage"]), (2, "groom"))

    def test_an_answer_that_cannot_be_applied_parks_the_item_as_ever(self):
        def raises(item, now):
            raise ValueError("no")

        for words, answer in (
                ("none", lambda item, now: None), ("raises", raises),
                ("its own stage", lambda item, now: "groom"),
                ("an unknown stage", lambda item, now: "nowhere"),
                ("a park", lambda item, now: {"park": "why"}),
                ("parked by name", lambda item, now: "parked"),
                ("parked by name, with a record", lambda item, now: {
                    "stage": "parked", "factory": {"concern": "x"}}),
                ("an edit", lambda item, now: {"stage": "decide", "edits": {"name": "x"}}),
                ("a row core refuses", lambda item, now: {
                    "stage": "decide", "factory": {"concern": "x" * 5000}})):
            with self.subTest(words=words):
                data = core.load(self.path)
                core.set_factory(data, self.a, {"stage": "groom", "stageSince": "t",
                                                "attempts": {"groom": 1}})
                core.save(self.path, data)
                factory._item_failed(self.path, store.load_config(self.path), "groom", self.a,
                                     "broken", NOW)       # no handler is given: a tick that died
                self.assertEqual(self.factory_of(self.a)["stage"], "parked")
                core.set_factory(data, self.a, {"stage": "groom", "stageSince": "t",
                                                "attempts": {"groom": 1}})
                core.save(self.path, data)
                with mock.patch.dict(factory.STAGES, {"groom": {"gaveUp": answer}}):
                    factory._item_failed(self.path, store.load_config(self.path), "groom", self.a,
                                         "broken", NOW)
                state = self.factory_of(self.a)
                self.assertEqual((state["stage"], state.get("parkedReason")),
                                 ("parked", "groom failed 2 times: broken"))
                self.assertNotIn("concern", state)
                self.assertEqual(core.get_item(core.load(self.path), self.a)["name"], "A")

    def test_attempts_of_a_wrong_shape_count_as_none(self):
        now = NOW
        for odd in (3.5, 5, "x", None, [1], {"groom": "2", "build": True}):
            with self.subTest(attempts=odd):
                after = factory._entered({"stage": "groom", "attempts": odd}, "triage", {}, now)
                self.assertEqual((after["stage"], after["attempts"]), ("triage", {}))
        self.assertEqual(factory._entered({"attempts": {"groom": 2, "triage": 1}}, "triage", {},
                                          now)["attempts"], {"groom": 2, "triage": 0})

    def test_next_raising_parks_the_item_and_stops_running_it(self):
        stages = {"groom": raising(next="bad field")}
        first = self.tick(self.writes(), stages=stages)
        self.assertEqual(first["result"], "invalid-result")
        self.assertEqual(self.factory_of(self.a)["attempts"], {"groom": 1})
        self.tick(self.writes(), stages=stages, now=NOW + timedelta(minutes=10))
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["attempts"]), ("parked", {"groom": 2}))
        self.assertIn("next raised: ValueError: bad field", state["lastError"])
        self.assertEqual(self.tick(self.writes(), stages=stages,
                                   now=NOW + timedelta(minutes=20))["outcome"], "idle")
        self.assertEqual(len(self.specs), 2)

    def test_validate_raising_is_an_invalid_result(self):
        result = self.tick(self.writes(), stages={"groom": raising(validate="oops")})
        self.assertEqual(result["result"], "invalid-result")
        state = self.factory_of(self.a)
        self.assertEqual(state["attempts"], {"groom": 1})
        self.assertEqual(state["lastError"], "validate raised: ValueError: oops")

    def test_spec_raising_fails_that_item_and_the_next_one_runs(self):
        b = self.add("B")
        good_handler = handler()
        calls = []

        def spec(item, cfg, result_path):
            calls.append(item["id"])
            if item["id"] == self.a:
                raise ValueError("no spec")
            return good_handler["spec"](item, cfg, result_path)

        stages = {"groom": dict(good_handler, spec=spec)}
        result = self.tick(self.writes(), stages=stages)
        self.assertEqual((result["outcome"], result["item"]), ("ran", b))
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["attempts"], state["lastError"]),
                         ("groom", {"groom": 1}, "spec raised: ValueError: no spec"))
        self.assertEqual(len(self.specs), 1)
        self.assertEqual(calls, [self.a, b])

    def test_spec_always_raising_parks_the_item_after_max_attempts(self):
        stages = {"groom": raising(spec="no spec")}
        self.assertEqual(self.tick(self.writes(), stages=stages)["outcome"], "idle")
        self.tick(self.writes(), stages=stages, now=NOW + timedelta(minutes=10))
        self.assertEqual(self.factory_of(self.a)["stage"], "parked")
        self.assertEqual(self.specs, [])

    def test_a_long_error_is_capped_in_the_row(self):
        long_error = "x" * 2000
        stages = {"groom": handler()}
        self.tick(self.runner(done=bad(long_error)), stages=stages)
        self.tick(self.runner(done=bad(long_error)), stages=stages,
                  now=NOW + timedelta(minutes=10))
        state = self.factory_of(self.a)
        self.assertEqual(state["stage"], "parked")
        for key in ("lastError", "parkedReason"):
            self.assertEqual(len(state[key]), factory.MAX_ROW_TEXT + 3, key)
            self.assertTrue(state[key].endswith("..."), key)
        self.assertTrue(state["lastError"].startswith("x" * 500))

    def padded(self, item_id, room):
        """Pad `item_id`'s factory object with kept verification outputs
        until it is within `room` bytes of core.FACTORY_MAX_BYTES (re-review
        C-1's probe p3)."""
        data = core.load(self.path)
        obj = core.get_item(data, item_id)["factory"]

        def sized(tail):
            commands = [{"name": f"c{i}", "exit": 0, "seconds": 1.0, "output": "x" * 2000}
                        for i in range(31)]
            commands.append({"name": "last", "exit": 0, "seconds": 1.0, "output": "x" * tail})
            return dict(obj, verify={"at": "2026-12-14T00:00:00Z", "run": "r", "head": "1" * 40,
                                     "passed": True, "sandbox": "off", "commands": commands})

        best = None
        for tail in range(0, 2001):
            trial = sized(tail)
            if len(json.dumps(trial, separators=(",", ":"),
                              ensure_ascii=False).encode()) > core.FACTORY_MAX_BYTES - room:
                break
            best = trial
        core.set_factory(data, item_id, best)
        core.save(self.path, data)

    def test_a_failure_whose_text_does_not_fit_the_row_is_counted_with_a_short_one(self):
        # Re-review C-1: the failed attempt's own write was refused at the
        # bound, the run record stayed, and every tick after failed in recovery.
        b = self.add("B")
        self.padded(self.a, 200)
        stages = {"groom": raising(validate="x" * 400)}
        first = self.tick(self.writes(), stages=stages)
        self.assertEqual((first["item"], first["result"]), (self.a, "invalid-result"))
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["attempts"], state["lastError"]),
                         ("groom", {"groom": 1}, factory.ROW_FULL_ERROR))
        self.assertIn("verify", state)
        self.assertIsNone(self.state().get("run"))
        self.assertNotEqual(self.state().get("lastOutcome"), "error")
        failed = [e for e in events.recent(self.path, 50) if e["type"] == "stage-failed"]
        self.assertTrue(failed[-1]["error"].startswith("validate raised: ValueError: xxx"))
        self.tick(self.writes(), stages=stages, now=NOW + timedelta(minutes=10))
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["attempts"], state["parkedReason"]),
                         ("parked", {"groom": 2}, factory.ROW_FULL_ERROR))
        third = self.tick(self.writes(), stages={"groom": handler()},
                          now=NOW + timedelta(minutes=20))
        self.assertEqual((third["item"], third["result"]), (b, "ok"))
        self.assertEqual(self.factory_of(b)["stage"], "triage")

    def test_a_row_too_full_for_even_the_short_text_is_parked_without_its_verify_record(self):
        b = self.add("B")
        self.padded(self.a, 40)
        stages = {"groom": raising(validate="the run's answer was not understood")}
        self.tick(self.writes(), stages=stages)
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["parkedFrom"], state["attempts"]),
                         ("parked", "groom", {"groom": 1}))
        self.assertEqual(state["parkedReason"], factory.ROW_FULL_PARK)
        self.assertNotIn("verify", state)
        self.assertIsNone(self.state().get("run"))
        parked = [e for e in events.recent(self.path, 50) if e["type"] == "item-parked"]
        self.assertEqual(parked[-1]["reason"], factory.ROW_FULL_PARK)
        second = self.tick(self.writes(), stages={"groom": handler()},
                           now=NOW + timedelta(minutes=10))
        self.assertEqual((second["item"], second["result"]), (b, "ok"))

    def test_recovery_of_a_run_on_a_row_at_its_bound_is_counted_and_the_tick_goes_on(self):
        b = self.add("B")
        self.padded(self.a, 40)
        state = self.state()
        state["run"] = {"id": "20261214T140000Z-groom-" + self.a, "stage": "groom",
                        "item": self.a, "startedAt": "2026-12-14T14:00:00Z",
                        "heartbeat": "2026-12-14T14:20:00Z", "pid": None,
                        "timeoutSeconds": 900, "sessionId": "x", "model": "opus", "capUsd": 5}
        store.save_state(self.path, state)
        result = self.tick(self.writes(), stages={"groom": handler()})
        self.assertEqual((result["item"], result["result"]), (b, "ok"))
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["attempts"], state["parkedReason"]),
                         ("parked", {"groom": 1}, factory.ROW_FULL_PARK))
        self.assertNotEqual(self.state().get("lastOutcome"), "error")

    def filled(self, room, bulk):
        """Item A with a selection time, a triage record holding a door, an
        open pull request and a short concern, filled until it is within
        `room` bytes of core.FACTORY_MAX_BYTES through `bulk`: "verify"
        (kept outputs), "reviewed" (findings, which no rung keeps) or
        "triage" (its reasons, which the last rung drops). Re-review 3,
        probes q1 and q4."""
        data = core.load(self.path)
        obj = dict(core.get_item(data, self.a)["factory"], selectedAt="2026-12-14T00:00:00Z",
                   concern="look again")
        obj["triage"] = {"at": "2026-12-14T00:00:00Z", "run": "r", "route": "operator-merges",
                         "scores": {"selfContained": 2, "narrow": 2, "unambiguous": 2,
                                    "checkable": 2},
                         "taskType": "feature", "complexity": "simple",
                         "door": {"name": "migrations", "matched": "word migration"}}
        obj["pr"] = {"state": "open", "since": "2026-12-14T00:00:00Z", "number": 5,
                     "url": "https://github.com/o/r/pull/5", "repo": "o/r", "head": "1" * 40,
                     "branch": "factory/BL-001-x", "who": "operator", "why": ["door"]}

        def sized(n):
            if bulk == "verify":
                commands = [{"name": f"c{i}", "exit": 0, "seconds": 1.0, "output": "x" * 2000}
                            for i in range(n // 2000)]
                commands.append({"name": "last", "exit": 0, "seconds": 1.0,
                                 "output": "x" * (n % 2000)})
                return dict(obj, verify={"at": "2026-12-14T00:00:00Z", "run": "r",
                                         "head": "1" * 40, "passed": True, "sandbox": "off",
                                         "commands": commands})
            if bulk == "reviewed":         # four-byte letters, so that the bounds hold
                texts, left = [], n
                for most in ([core.EVIDENCE_MAX - 1, core.REVIEWED_REASON_MAX - 1]
                             + [core.FINDING_TEXT_MAX - 1] * core.FINDINGS_MAX
                             + [core.CRITERION_MAX - 1] * core.CRITERIA_MAX):
                    used = min(left, most * 4)
                    texts.append("x" + "\U0001F600" * (used // 4) + "x" * (used % 4))
                    left -= used
                rework = {"count": 1, "from": "review", "at": "2026-12-14T00:00:00Z",
                          "evidence": texts[0]}
                findings = [{"severity": "note", "file": "a.py", "text": t}
                            for t in texts[2:2 + core.FINDINGS_MAX]]
                acceptance = [{"criterion": t, "status": core.ACCEPTANCE[0], "where": "a.py"}
                              for t in texts[2 + core.FINDINGS_MAX:]]
                return dict(obj, rework=rework, reviewed={
                    "at": "2026-12-14T00:00:00Z", "run": "r", "head": "1" * 40,
                    "verdict": "pass", "model": "opus", "reason": texts[1],
                    "findings": findings, "acceptance": acceptance})
            return dict(obj, triage=dict(obj["triage"], reasons={"narrow": "x" * n}))

        def size(trial):
            return len(json.dumps(trial, separators=(",", ":"), ensure_ascii=False).encode())

        low, high = 0, 70000                # the largest n that stays within the room
        while low < high:
            mid = (low + high + 1) // 2
            if size(sized(mid)) <= core.FACTORY_MAX_BYTES - room:
                low = mid
            else:
                high = mid - 1
        core.set_factory(data, self.a, sized(low))
        core.save(self.path, data)

    def parked_event(self):
        return [e for e in events.recent(self.path, 50) if e["type"] == "item-parked"][-1]

    def test_a_row_that_fits_without_its_verify_record_keeps_its_door_and_pull_request(self):
        self.filled(40, "verify")
        self.tick(self.writes(), stages={"groom": raising(validate="not understood")})
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["parkedReason"]),
                         ("parked", factory.ROW_FULL_PARK))
        self.assertNotIn("verify", state)
        self.assertEqual(state["triage"]["door"]["name"], "migrations")
        self.assertEqual((state["pr"]["number"], state["concern"]), (5, "look again"))
        self.assertEqual(self.parked_event()["error"],
                         "validate raised: ValueError: not understood")

    def test_a_row_that_fits_only_with_its_door_keeps_the_triage_record(self):
        b = self.add("B")
        self.filled(40, "reviewed")
        self.tick(self.writes(), stages={"groom": raising(validate="not understood")})
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["parkedReason"], state["attempts"]),
                         ("parked", factory.ROW_FULL_TRIAGE, {"groom": 1}))
        self.assertEqual(state["triage"]["door"]["name"], "migrations")
        self.assertEqual((state["pr"]["number"], state["selectedAt"]),
                         (5, "2026-12-14T00:00:00Z"))
        for key in ("reviewed", "rework", "concern"):
            self.assertNotIn(key, state)
        self.assertEqual(self.parked_event()["reason"], factory.ROW_FULL_TRIAGE)
        second = self.tick(self.writes(), stages={"groom": handler()},
                           now=NOW + timedelta(minutes=10))
        self.assertEqual((second["item"], second["result"]), (b, "ok"))

    def test_a_row_that_fits_only_on_the_last_rung_keeps_its_stage_and_pull_request(self):
        self.filled(40, "triage")
        self.tick(self.writes(), stages={"groom": raising(validate="not understood\nat all")})
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["parkedReason"], state["parkedFrom"]),
                         ("parked", factory.ROW_FULL_LEAST, "groom"))
        self.assertEqual((state["pr"]["number"], state["selectedAt"]),
                         (5, "2026-12-14T00:00:00Z"))
        self.assertNotIn("triage", state)
        event = self.parked_event()
        self.assertEqual(event["reason"], factory.ROW_FULL_LEAST)
        self.assertEqual(event["error"], "validate raised: ValueError: not understood at all")

    def test_a_failure_found_before_a_run_keeps_its_text_in_the_event(self):
        self.padded(self.a, 40)

        def spec(item, cfg, result_path):
            raise ValueError("the working folder is gone")

        self.tick(self.writes(), stages={"groom": dict(handler(), spec=spec)})
        self.assertEqual(self.factory_of(self.a)["parkedReason"], factory.ROW_FULL_PARK)
        self.assertEqual(self.parked_event()["error"],
                         "spec raised: ValueError: the working folder is gone")

    def test_a_failure_text_core_cannot_encode_is_made_plain(self):
        # Re-review 3, Minor 11: a lone surrogate made the save raise, and the
        # tick failed once before recovery counted the attempt.
        result = self.tick(self.writes(), stages={"groom": raising(validate="bad \ud800 value")})
        self.assertEqual(result["result"], "invalid-result")
        self.assertNotEqual(self.state().get("lastOutcome"), "error")
        self.assertIsNone(self.state().get("run"))
        state = self.factory_of(self.a)
        self.assertEqual((state["attempts"], state["lastError"]),
                         ({"groom": 1}, "validate raised: ValueError: bad \ufffd value"))

    def bad_spec_for_a(self, mutate):
        """A handler whose spec is wrong for item A only."""
        good_handler = handler()

        def spec(item, cfg, result_path):
            out = dict(good_handler["spec"](item, cfg, result_path))
            if item["id"] == self.a:
                mutate(out)
            return out

        return {"groom": dict(good_handler, spec=spec)}

    def test_a_spec_with_a_missing_or_badly_typed_key_is_a_failed_attempt(self):
        b = self.add("B")
        cases = (("timeoutSeconds", lambda o: o.pop("timeoutSeconds")),
                 ("timeoutSeconds", lambda o: o.update(timeoutSeconds="900")),
                 ("timeoutSeconds", lambda o: o.update(timeoutSeconds=True)),
                 ("timeoutSeconds", lambda o: o.update(timeoutSeconds=0)),
                 ("prompt", lambda o: o.update(prompt="")),
                 ("model", lambda o: o.update(model=None)),
                 ("maxTurns", lambda o: o.pop("maxTurns")),
                 ("maxTurns", lambda o: o.update(maxTurns="40")),
                 ("maxTurns", lambda o: o.update(maxTurns=True)),
                 ("maxTurns", lambda o: o.update(maxTurns=0)),
                 ("maxBudgetUsd", lambda o: o.pop("maxBudgetUsd")),
                 ("maxBudgetUsd", lambda o: o.update(maxBudgetUsd=float("nan"))),
                 ("maxBudgetUsd", lambda o: o.update(maxBudgetUsd=float("inf"))),
                 ("maxBudgetUsd", lambda o: o.update(maxBudgetUsd=True)),
                 ("maxBudgetUsd", lambda o: o.update(maxBudgetUsd=0)),
                 ("jsonSchema", lambda o: o.update(jsonSchema='{"type": "object"}')),
                 ("jsonSchema", lambda o: o.update(jsonSchema=None)),
                 ("tools", lambda o: o.pop("tools")),
                 ("tools", lambda o: o.update(tools=None)),
                 ("tools", lambda o: o.update(tools=["Read"])),
                 ("permissionMode", lambda o: o.update(permissionMode="bypassPermissions")),
                 ("permissionMode", lambda o: o.update(permissionMode=None)),
                 ("extraEnv", lambda o: o.update(extraEnv={"PATH": "/tmp"})),
                 ("extraEnv", lambda o: o.update(extraEnv={"GIT_AUTHOR_NAME": "a\nb"})),
                 ("extraEnv", lambda o: o.update(extraEnv="GIT_AUTHOR_NAME=a")),
                 ("settingsJson", lambda o: o.update(settingsJson="{}")),
                 ("settingsJson", lambda o: o.update(settingsJson={"x": {1, 2}})),
                 ("settingsJson", lambda o: o.update(settingsJson={"x": float("nan")})),
                 ("settingsJson", lambda o: o.update(settingsJson={}, settings="/s.json")),
                 ("agentsJson", lambda o: o.update(agentsJson="{}")),
                 ("agentsJson", lambda o: o.update(agentsJson={"x": {1, 2}})),
                 ("agentsJson", lambda o: o.update(agentsJson={}, agentsFile="/a.json")))
        for n, (key, mutate) in enumerate(cases):
            with self.subTest(key=key, n=n):
                data = core.load(self.path)
                core.set_factory(data, self.a, {"stage": "groom", "stageSince": "x",
                                                "attempts": {}})
                core.set_factory(data, b, {"stage": "triage", "stageSince": "x",
                                           "attempts": {}})
                core.save(self.path, data)
                before = len(self.specs)
                result = self.tick(self.writes(), stages=self.bad_spec_for_a(mutate),
                                   now=NOW + timedelta(minutes=10 * n))
                state = self.factory_of(self.a)
                self.assertEqual((state["stage"], state["attempts"]), ("groom", {"groom": 1}))
                self.assertEqual(state["lastError"], f"spec is missing or has a bad {key}")
                self.assertEqual(len(self.specs), before)       # A was never run
                self.assertNotEqual(result["outcome"], "error")

    def test_a_schema_json_cannot_carry_is_a_failed_attempt_not_a_failed_tick(self):
        b = self.add("B")
        for n, (label, schema) in enumerate((("set", {"enum": {1, 2}}),
                                             ("nan", {"maximum": float("nan")}))):
            with self.subTest(label):
                data = core.load(self.path)
                core.set_factory(data, self.a, {"stage": "groom", "stageSince": "x",
                                                "attempts": {}})
                core.set_factory(data, b, {"stage": "groom", "stageSince": "x",
                                           "attempts": {}})
                core.save(self.path, data)
                before = len(self.specs)
                result = self.tick(self.writes(), stages=self.bad_spec_for_a(
                    lambda o: o.update(jsonSchema=schema)),
                    now=NOW + timedelta(minutes=10 * n))
                state = self.factory_of(self.a)
                self.assertEqual((state["stage"], state["attempts"]), ("groom", {"groom": 1}))
                self.assertEqual(state["lastError"], "spec is missing or has a bad jsonSchema")
                self.assertNotEqual(result["outcome"], "error")
                self.assertEqual((result["outcome"], result["item"]), ("ran", b))
                self.assertEqual(len(self.specs), before + 1)   # only B ran

    def test_a_structured_stage_without_a_schema_is_refused_before_the_run(self):
        stages = {"groom": dict(handler(), result="structured")}
        result = self.tick(self.writes(), stages=stages)
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["attempts"]), ("groom", {"groom": 1}))
        self.assertEqual(state["lastError"],
                         "a structured stage needs a jsonSchema in its spec")
        self.assertNotEqual(result["outcome"], "error")
        self.assertEqual(len(self.specs), 0)                    # A was never run

    def test_a_model_that_names_no_family_is_a_bad_spec(self):
        # The share looks spend up by family: a model it cannot place would be blind to it.
        b = self.add("B")
        result = self.tick(self.writes(), stages=self.bad_spec_for_a(
            lambda o: o.update(model="best")))
        self.assertEqual((result["outcome"], result["item"]), ("ran", b))
        state = self.factory_of(self.a)
        self.assertEqual((state["attempts"], state["lastError"]),
                         ({"groom": 1}, "spec is missing or has a bad model"))

    def test_a_spec_whose_working_directory_is_gone_is_a_failed_attempt(self):
        b = self.add("B")
        gone = str(self.root / "removed-worktree")
        result = self.tick(self.writes(), stages=self.bad_spec_for_a(
            lambda o: o.update(cwd=gone)))
        self.assertEqual((result["outcome"], result["item"]), ("ran", b))
        state = self.factory_of(self.a)
        self.assertEqual((state["attempts"], state["lastError"]),
                         ({"groom": 1}, "spec names a working directory that does not exist"))
        self.assertEqual(len(self.specs), 1)                # A was never run

    def test_a_bad_spec_does_not_block_a_later_item(self):
        b = self.add("B")
        result = self.tick(self.writes(), stages=self.bad_spec_for_a(
            lambda o: o.pop("timeoutSeconds")))
        self.assertEqual((result["outcome"], result["item"]), ("ran", b))
        self.assertEqual(self.factory_of(self.a)["attempts"], {"groom": 1})

    def test_a_spec_without_maxturns_or_with_a_nan_budget_does_not_block_a_later_item(self):
        b = self.add("B")
        for n, mutate in enumerate((lambda o: o.pop("maxTurns"),
                                    lambda o: o.update(maxBudgetUsd=float("nan")))):
            with self.subTest(n=n):
                data = core.load(self.path)
                core.set_factory(data, self.a, {"stage": "groom", "stageSince": "x",
                                                "attempts": {}})
                core.set_factory(data, b, {"stage": "groom", "stageSince": "x",
                                           "attempts": {}})
                core.save(self.path, data)
                result = self.tick(self.writes(), stages=self.bad_spec_for_a(mutate),
                                   now=NOW + timedelta(minutes=10 * n))
                self.assertEqual((result["outcome"], result["item"]), ("ran", b))
                self.assertEqual(self.factory_of(self.a)["attempts"], {"groom": 1})

    def bad_validate_for_a(self, answer):
        good_handler = handler()
        return {"groom": dict(good_handler, validate=lambda r, item: answer)}

    def test_validate_that_does_not_return_a_list_of_strings_is_invalid(self):
        for answer in (None, "looks fine", ("a",), [1], {"a": 1}, True):
            with self.subTest(answer=answer):
                data = core.load(self.path)
                core.set_factory(data, self.a, {"stage": "groom", "stageSince": "x",
                                                "attempts": {}})
                core.save(self.path, data)
                result = self.tick(self.writes(), stages=self.bad_validate_for_a(answer))
                self.assertEqual(result["result"], "invalid-result")
                state = self.factory_of(self.a)
                self.assertEqual((state["stage"], state["attempts"]), ("groom", {"groom": 1}))
                self.assertEqual(state["lastError"], "validate must return a list of problems")

    def test_an_empty_list_from_validate_still_means_valid(self):
        result = self.tick(self.writes(), stages=self.bad_validate_for_a([]))
        self.assertEqual(result["result"], "ok")

    def test_a_later_item_still_runs_after_one_that_keeps_failing_validation(self):
        b = self.add("B")
        good_handler = handler()
        stages = {"groom": dict(good_handler, validate=lambda r, item: None)}
        self.tick(self.writes(), stages=stages)
        self.tick(self.writes(), stages=stages, now=NOW + timedelta(minutes=10))
        self.assertEqual(self.factory_of(self.a)["stage"], "parked")
        result = self.tick(self.writes(), stages={"groom": good_handler},
                           now=NOW + timedelta(minutes=20))
        self.assertEqual((result["outcome"], result["item"]), ("ran", b))

    def test_an_unknown_stage_is_reported_as_the_outcome(self):
        result = self.tick(self.writes(), stages={"groom": handler("nowhere")})
        self.assertEqual(result["result"], "invalid-result")
        finished = [e for e in events.recent(self.path, 200) if e["type"] == "run-finished"]
        self.assertEqual(finished[0]["outcome"], "invalid-result")

    def test_next_returning_the_items_own_stage_is_a_failure(self):
        result = self.tick(self.writes(), stages={"groom": handler("groom")})
        self.assertEqual(result["result"], "invalid-result")
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["attempts"], state["lastError"]),
                         ("groom", {"groom": 1}, "next returned the item's own stage"))

    def test_shipped_and_discarded_items_are_never_worked(self):
        b = self.add("B")
        c = self.add("C")
        data = core.load(self.path)
        core.edit_item(data, self.a, status="shipped")
        core.edit_item(data, b, status="discarded")
        core.save(self.path, data)
        result = self.tick(self.writes(), stages={"groom": handler()})
        self.assertEqual(result["item"], c)
        self.assertEqual(self.tick(self.writes(), stages={"groom": handler()})["outcome"], "idle")

    def test_a_settle_that_raises_still_counts_the_attempt_next_tick(self):
        stages = {"groom": handler()}
        real_save = core.save
        fail = {"once": True}

        def save(path, data):
            if fail["once"]:
                fail["once"] = False
                raise core.BacklogError("disk full")
            return real_save(path, data)

        with mock.patch.object(factory.core, "save", save):
            with self.assertRaises(core.BacklogError):
                self.tick(self.writes(), stages=stages)
        self.assertEqual(self.state()["run"]["item"], self.a)
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        self.tick(stages={}, now=NOW + timedelta(minutes=10))
        self.assertEqual(self.factory_of(self.a)["attempts"], {"groom": 1})
        self.assertIsNone(self.state()["run"])


class StageRecoverTest(Project):
    def test_a_malformed_run_record_is_cleared_without_settling(self):
        self.configure(enabled=True, probe=NO_PROBE)
        data = core.load(self.path)
        a = core.add_item(data, name="A")["id"]
        core.set_factory(data, a, {"stage": "groom", "stageSince": "x", "attempts": {}})
        core.save(self.path, data)
        state = self.state()
        state["run"] = {"id": "r", "stage": 7, "item": ["x"], "pid": "no"}
        store.save_state(self.path, state)
        self.tick(stages={})
        self.assertIsNone(self.state()["run"])
        self.assertEqual(self.types(), ["run-abandoned"])
        self.assertEqual(core.get_item(core.load(self.path), a)["factory"]["attempts"], {})


GROOM = {"at": "2026-12-14T15:00:00Z", "run": "r-1", "verdict": "stands",
         "summary": "Still valid."}
TRIAGE = {"at": "2026-12-14T15:10:00Z", "run": "r-2", "route": "hands-off"}


def answering(answer):
    """A handler whose next returns `answer` (a stage name or a dict)."""
    return dict(handler(), next=lambda item, result: answer)


def structured(target="triage"):
    """A handler that reports through --json-schema."""
    plain = handler(target)

    def spec(item, cfg, result_path):
        return dict(plain["spec"](item, cfg, result_path),
                    jsonSchema={"type": "object"})

    return dict(plain, spec=spec, result="structured")


class RecordTest(Project):
    """A stage change keeps the record; a handler may return data and edits."""

    def setUp(self):
        Project.setUp(self)
        self.set_modes(build="on")      # a stand-in handler runs at build too
        self.configure(enabled=True, probe=NO_PROBE)
        self.a = self.add("A")

    add = StageTest.add
    writes = StageTest.writes
    factory_of = StageTest.factory_of

    def put(self, item_id, factory_object):
        data = core.load(self.path)
        core.set_factory(data, item_id, factory_object)
        core.save(self.path, data)

    def item(self, item_id):
        return core.get_item(core.load(self.path), item_id)

    @support.builds_here
    def test_a_record_set_at_groom_survives_two_transitions_and_a_failure(self):
        stages = {"groom": answering({"stage": "triage", "factory": {"groom": GROOM}}),
                  "triage": handler("build"), "build": handler("verify")}
        self.assertEqual(self.tick(self.writes(), stages=stages)["result"], "ok")
        self.assertEqual(self.tick(self.writes(), stages=stages,
                                   now=NOW + timedelta(minutes=10))["result"], "ok")
        failed = self.tick(stages=stages, now=NOW + timedelta(minutes=20))   # no result file
        self.assertEqual(failed["result"], "invalid-result")
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["attempts"]), ("build", {"build": 1}))
        self.assertEqual(state["groom"], GROOM)
        self.assertEqual(core.load(self.path)["schemaVersion"], core.FRONT_HALF_SCHEMA_VERSION)

    def test_leaving_a_stage_clears_its_keys_and_keeps_the_rest(self):
        self.put(self.a, {"stage": "groom", "stageSince": "2026-12-14T00:00:00Z",
                          "attempts": {"groom": 1}, "lastError": "e", "parkedFrom": "build",
                          "parkedReason": "r", "review": {"since": "x", "reasons": ["why"]},
                          "selectedAt": "2026-12-14T00:00:00Z", "concern": "check X",
                          "sentBack": 1, "triage": TRIAGE})
        self.tick(self.writes(), stages={"groom": handler()})
        self.assertEqual(self.factory_of(self.a), {
            "stage": "triage", "stageSince": "2026-12-14T15:00:00Z",
            "attempts": {"groom": 1}, "selectedAt": "2026-12-14T00:00:00Z",
            "concern": "check X", "sentBack": 1, "triage": TRIAGE})

    def test_last_error_is_gone_after_a_success(self):
        stages = {"groom": answering({"stage": "triage", "factory": {"groom": GROOM}})}
        self.tick(stages=stages)                                    # one failure
        self.assertIn("lastError", self.factory_of(self.a))
        self.tick(self.writes(), stages=stages, now=NOW + timedelta(minutes=10))
        state = self.factory_of(self.a)
        self.assertNotIn("lastError", state)
        self.assertEqual((state["stage"], state["groom"]), ("triage", GROOM))

    def test_entering_a_stage_resets_its_attempt_count(self):
        self.put(self.a, {"stage": "triage", "stageSince": "x",
                          "attempts": {"groom": 1, "triage": 1}})
        self.tick(self.writes(), stages={"triage": handler("groom")})
        self.assertEqual(self.factory_of(self.a)["attempts"], {"groom": 0, "triage": 1})

    def test_next_returning_a_dict_writes_the_keys_and_the_edits_in_one_save(self):
        b = self.add("B", stage=None)
        self.put(self.a, {"stage": "groom", "stageSince": "x", "attempts": {},
                          "concern": "old note"})
        answer = {"stage": "triage",
                  "factory": {"groom": GROOM, "selectedAt": "2026-12-14T15:00:00Z",
                              "concern": None},
                  "edits": {"name": "A, renamed", "description": "Sharper.",
                            "notes": "groomed", "dependencies": [b], "status": "pending",
                            "artifacts": [{"label": "spec", "url": "docs/a.md"}]}}
        real_save = core.save
        saves = []

        def save(path, data):
            saves.append(path)
            return real_save(path, data)

        with mock.patch.object(factory.core, "save", save):
            result = self.tick(self.writes(), stages={"groom": answering(answer)})
        self.assertEqual(result["result"], "ok")
        self.assertEqual(len(saves), 1)
        item = self.item(self.a)
        self.assertEqual((item["name"], item["description"], item["notes"],
                          item["dependencies"], item["status"], item["artifacts"]),
                         ("A, renamed", "Sharper.", "groomed", [b], "pending",
                          [{"label": "spec", "url": "docs/a.md"}]))
        self.assertEqual(item["factory"], {
            "stage": "triage", "stageSince": "2026-12-14T15:00:00Z", "attempts": {},
            "groom": GROOM, "selectedAt": "2026-12-14T15:00:00Z"})
        self.assertEqual(self.types()[-1], "stage-advanced")

    def test_an_edit_the_core_refuses_writes_nothing_and_costs_one_attempt(self):
        before = self.item(self.a)
        answer = {"stage": "triage", "factory": {"groom": GROOM},
                  "edits": {"description": "Sharper.", "dependencies": ["BL-999"]}}
        result = self.tick(self.writes(), stages={"groom": answering(answer)})
        self.assertEqual(result["result"], "invalid-result")
        item = self.item(self.a)
        self.assertEqual((item["description"], item["dependencies"]),
                         (before["description"], before["dependencies"]))
        state = item["factory"]
        self.assertEqual((state["stage"], state["attempts"]), ("groom", {"groom": 1}))
        self.assertNotIn("groom", state)
        self.assertIn("BL-999", state["lastError"])
        self.assertNotIn("\n", state["lastError"])
        self.assertEqual(self.types()[-1], "stage-failed")

    def test_a_record_the_core_refuses_writes_nothing_and_costs_one_attempt(self):
        answer = {"stage": "triage", "factory": {"groom": dict(GROOM, verdict="maybe")},
                  "edits": {"description": "Sharper."}}
        self.assertEqual(self.tick(self.writes(), stages={"groom": answering(answer)})["result"],
                         "invalid-result")
        item = self.item(self.a)
        self.assertEqual(item["description"], "")
        self.assertEqual((item["factory"]["stage"], item["factory"]["attempts"]),
                         ("groom", {"groom": 1}))
        self.assertIn("verdict", item["factory"]["lastError"])

    def test_a_bad_answer_from_next_is_an_invalid_result(self):
        cases = (
            ({"stage": "triage", "factory": {"lastError": "x"}}, "lastError"),
            ({"stage": "triage", "factory": {"stage": "build"}}, "stage"),
            ({"stage": "triage", "factory": ["groom"]}, "factory"),
            ({"stage": "triage", "edits": {"priority": "high"}}, "priority"),
            ({"stage": "triage", "edits": {"factory": {}}}, "factory"),
            ({"stage": "triage", "edits": {"name": 5}}, "name"),
            ({"stage": "triage", "edits": {"dependencies": "BL-001"}}, "dependencies"),
            ({"stage": "triage", "edits": {"status": None}}, "status"),
            ({"stage": "triage", "edits": "rename"}, "edits"),
            ({"stage": "triage", "verdict": "stands"}, "verdict"),
            ({"factory": {"groom": GROOM}}, "exactly one of stage and park"),
            ({"stage": None}, "unknown stage"),
            ({"stage": "groom"}, "own stage"),
        )
        for n, (answer, named) in enumerate(cases):
            with self.subTest(n=n):
                self.put(self.a, {"stage": "groom", "stageSince": "x", "attempts": {}})
                result = self.tick(self.writes(), stages={"groom": answering(answer)},
                                   now=NOW + timedelta(minutes=10 * n))
                self.assertEqual(result["result"], "invalid-result")
                item = self.item(self.a)
                self.assertEqual((item["name"], item["priority"]), ("A", "medium"))
                state = item["factory"]
                self.assertEqual((state["stage"], state["attempts"]), ("groom", {"groom": 1}))
                self.assertIn(named, state["lastError"])

    def test_data_that_is_not_plain_json_is_an_invalid_result_not_a_crash(self):
        cases = ({"stage": "triage", "factory": {"groom": dict(GROOM, pending={"when": NOW})}},
                 {"stage": "triage", "factory": {"groom": dict(GROOM, pending={"n": float("nan")})}},
                 {"stage": "triage", "edits": {"notes": "x"}, "factory": {"sentBack": {1, 2}}})
        for n, answer in enumerate(cases):
            with self.subTest(n=n):
                self.put(self.a, {"stage": "groom", "stageSince": "x", "attempts": {}})
                result = self.tick(self.writes(), stages={"groom": answering(answer)},
                                   now=NOW + timedelta(minutes=10 * n))
                self.assertEqual(result["result"], "invalid-result")
                item = self.item(self.a)
                self.assertEqual(item["notes"], "")
                self.assertEqual(item["factory"]["attempts"], {"groom": 1})
                self.assertIn("not plain JSON", item["factory"]["lastError"])

    def test_validate_receives_the_item(self):
        seen = []

        def validate(result, item):
            seen.append((result, item))
            return []

        self.tick(self.writes(), stages={"groom": dict(handler(), validate=validate)})
        result, item = seen[0]
        self.assertEqual(result, {"verdict": "stands"})
        self.assertEqual((item["id"], item["name"], item["factory"]["stage"]),
                         (self.a, "A", "groom"))

    def test_a_structured_handler_is_judged_from_the_structured_output(self):
        seen = []
        h = structured()
        h["validate"] = lambda result, item: seen.append(("validate", result)) or []
        h["next"] = lambda item, result: seen.append(("next", result)) or "triage"
        result = self.tick(self.runner(good(structured={"verdict": "stands"})),
                           stages={"groom": h})
        self.assertEqual(result["result"], "ok")
        self.assertEqual(seen, [("validate", {"verdict": "stands"}),
                                ("next", {"verdict": "stands"})])
        self.assertEqual(self.factory_of(self.a)["stage"], "triage")

    def test_a_code_fence_is_one_backtick_for_validate_and_next(self):
        given = {"a": "see ```x``` and ````", "n": 3, "list": ["``", {"deep": "```js"}],
                 "page": "<p>```</p>", "in": {"page": ["```"], "b": "`y`"}}
        clean = {"a": "see `x` and `", "n": 3, "list": ["``", {"deep": "`js"}],
                 "page": "<p>```</p>", "in": {"page": ["```"], "b": "`y`"}}
        seen, done = [], good(structured=copy.deepcopy(given))
        h = dict(structured(), verbatim=("page",))
        h["validate"] = lambda result, item: seen.append(result) or []
        h["next"] = lambda item, result: seen.append(result) or "triage"
        self.assertEqual(self.tick(self.runner(done), stages={"groom": h})["result"], "ok")
        self.assertEqual(seen, [clean, clean])
        self.assertEqual(done["structured"], given)         # what the run returned is not touched

    def test_a_result_nested_past_what_can_be_read_is_a_failed_attempt(self):
        value = "x"
        for _ in range(sys.getrecursionlimit() + 100):
            value = [value]
        result = self.tick(self.runner(good(structured={"a": value})),
                           stages={"groom": structured()})
        self.assertEqual(result["result"], "invalid-result")

    def test_a_structured_handler_ignores_the_result_file(self):
        result = self.tick(self.writes(), stages={"groom": structured()})
        self.assertEqual(result["result"], "invalid-result")
        self.assertEqual(self.factory_of(self.a)["lastError"],
                         "the run returned no structured result")

    def test_a_structured_result_that_is_not_an_object_or_too_large(self):
        big = {"pad": "x" * factory.MAX_RESULT_BYTES}
        cases = (([1], "the structured result must be a JSON object"),
                 ("text", "the structured result must be a JSON object"),
                 (big, f"the structured result is over {factory.MAX_RESULT_BYTES} bytes"))
        for n, (value, why) in enumerate(cases):
            with self.subTest(n=n):
                self.put(self.a, {"stage": "groom", "stageSince": "x", "attempts": {}})
                result = self.tick(self.runner(good(structured=value)),
                                   stages={"groom": structured()},
                                   now=NOW + timedelta(minutes=10 * n))
                self.assertEqual(result["result"], "invalid-result")
                self.assertEqual(self.factory_of(self.a)["lastError"], why)

    def test_a_structured_result_just_under_the_limit_is_accepted(self):
        pad = factory.MAX_RESULT_BYTES - len('{"pad":""}')
        result = self.tick(self.runner(good(structured={"pad": "x" * pad})),
                           stages={"groom": structured()})
        self.assertEqual(result["result"], "ok")

    def test_an_oversized_result_file_is_an_invalid_result(self):
        result = self.tick(self.writes({"pad": "x" * factory.MAX_RESULT_BYTES}),
                           stages={"groom": handler()})
        self.assertEqual(result["result"], "invalid-result")
        self.assertEqual(self.factory_of(self.a)["lastError"],
                         f"the result file is over {factory.MAX_RESULT_BYTES} bytes")

    def test_a_deeply_nested_result_file_is_an_invalid_result_not_a_crash(self):
        # Deep enough to exhaust the parser's recursion on Python 3.14, yet
        # under the size limit. A Python that parses it still refuses a list.
        depth = factory.MAX_RESULT_BYTES // 2 - 72

        def during(spec, on_start, on_heartbeat):
            Path(spec["resultPath"]).write_text("[" * depth + "]" * depth)

        result = self.tick(self.runner(during=during), stages={"groom": handler()})
        self.assertEqual(result["result"], "invalid-result")
        error = self.factory_of(self.a)["lastError"]
        self.assertTrue(error.startswith("the result file could not be read as JSON")
                        or error == "the result file must hold a JSON object", error)

    def test_an_unreadable_result_file_says_so(self):
        def during(spec, on_start, on_heartbeat):
            Path(spec["resultPath"]).mkdir()            # reading a directory raises OSError

        result = self.tick(self.runner(during=during), stages={"groom": handler()})
        self.assertEqual(result["result"], "invalid-result")
        self.assertTrue(self.factory_of(self.a)["lastError"]
                        .startswith("the result file could not be read: "),
                        self.factory_of(self.a)["lastError"])

    def test_a_handler_naming_an_unknown_result_kind_is_an_invalid_result(self):
        result = self.tick(self.writes(), stages={"groom": dict(handler(), result="email")})
        self.assertEqual(result["result"], "invalid-result")
        self.assertIn("result kind", self.factory_of(self.a)["lastError"])


class StopRaceTest(Sleeper):
    """A stop that lands while a run is starting must still end the run."""

    def setUp(self):
        super().setUp()
        self.configure(enabled=True, probe=NO_PROBE)
        data = core.load(self.path)
        self.a = core.add_item(data, name="A")["id"]
        core.set_factory(data, self.a, {"stage": "groom", "stageSince": "2026-12-14T00:00:00Z",
                                        "attempts": {}})
        core.save(self.path, data)

    def factory_of(self):
        return core.get_item(core.load(self.path), self.a)["factory"]

    def writes_result(self, spec):
        Path(spec["resultPath"]).write_text(json.dumps({"verdict": "stands"}))

    @requires_ps
    def test_a_stop_before_on_start_ends_the_run_at_once(self):
        procs = []

        def during(spec, on_start, on_heartbeat):
            proc = self.sleeper(spec["sessionId"])
            procs.append(proc)
            self.writes_result(spec)
            store.set_stop(self.path, "test", NOW)
            on_start(proc.pid)

        result = self.tick(self.runner(during=during), stages={"groom": handler()})
        self.assertEqual(result["result"], "stopped")
        self.assertIsNotNone(procs[0].wait(timeout=10))
        self.assertEqual(self.factory_of()["stage"], "groom")
        self.assertEqual(self.factory_of()["attempts"], {})

    @requires_ps
    def test_a_stop_before_a_heartbeat_ends_the_run(self):
        procs = []

        def during(spec, on_start, on_heartbeat):
            proc = self.sleeper(spec["sessionId"])
            procs.append(proc)
            self.writes_result(spec)
            on_start(proc.pid)
            self.assertIsNone(proc.poll())          # no stop yet: still running
            store.set_stop(self.path, "test", NOW)
            on_heartbeat()

        result = self.tick(self.runner(during=during), stages={"groom": handler()})
        self.assertEqual(result["result"], "stopped")
        self.assertIsNotNone(procs[0].wait(timeout=10))
        self.assertEqual(self.factory_of()["stage"], "groom")

    @requires_ps
    def test_the_stop_for_every_factory_ends_the_run_on_its_heartbeat(self):
        procs = []

        def during(spec, on_start, on_heartbeat):
            proc = self.sleeper(spec["sessionId"])
            procs.append(proc)
            self.writes_result(spec)
            on_start(proc.pid)
            self.assertIsNone(proc.poll())          # no stop yet: still running
            store.set_machine_stop("telegram", NOW)
            on_heartbeat()

        result = self.tick(self.runner(during=during), stages={"groom": handler()})
        self.assertEqual(result["result"], "stopped")
        self.assertIsNotNone(procs[0].wait(timeout=10))
        self.assertEqual(self.factory_of()["stage"], "groom")
        self.assertEqual(self.factory_of()["attempts"], {})

    def test_a_good_result_under_the_stop_for_every_factory_is_stopped(self):
        def during(spec, on_start, on_heartbeat):
            self.writes_result(spec)
            store.set_machine_stop("telegram", NOW)

        result = self.tick(self.runner(during=during), stages={"groom": handler()})
        self.assertEqual(result["result"], "stopped")
        self.assertEqual(self.factory_of(), {
            "stage": "groom", "stageSince": "2026-12-14T00:00:00Z", "attempts": {}})
        self.assertNotIn("stage-advanced", self.types())

    def test_a_good_result_does_not_advance_a_stopped_item(self):
        def during(spec, on_start, on_heartbeat):
            self.writes_result(spec)
            store.set_stop(self.path, "test", NOW)

        result = self.tick(self.runner(during=during), stages={"groom": handler()})
        self.assertEqual(result["result"], "stopped")
        self.assertEqual(self.factory_of(), {
            "stage": "groom", "stageSince": "2026-12-14T00:00:00Z", "attempts": {}})
        self.assertNotIn("stage-advanced", self.types())


class MachineTest(Project):
    """Several factories on one computer take turns at the run slot."""

    def other(self):
        """Another project's backlog on the same machine."""
        return self.root / "other" / "docs" / "backlog" / "product-backlog.json"

    def test_no_run_starts_while_another_factory_has_the_slot(self):
        self.configure(enabled=True)                      # the daily probe is due
        with machine.turn(self.other(), "other", NOW, 10) as held:
            self.assertTrue(held["held"])
            result = self.tick()
        self.assertEqual(result, {
            "outcome": "machine",
            "detail": "another factory is running on this machine (other)"})
        self.assertEqual(self.specs, [])
        self.assertEqual(self.state()["refused"]["check"], "machine")
        # The slot is free on the next tick, and this factory has waited longest.
        self.assertEqual(self.tick(now=NOW + timedelta(minutes=10))["outcome"], "ran")
        self.assertEqual(len(self.specs), 1)
        self.assertIsNone(self.state()["refused"])

    def test_a_long_wait_is_one_line_in_the_log(self):
        self.configure(enabled=True)
        with machine.turn(self.other(), "other", NOW, 10):
            self.tick()
            self.tick(now=NOW + timedelta(minutes=10))
        self.assertEqual(self.types().count("tick-refused"), 1)

    def test_the_slot_is_held_for_the_whole_run(self):
        self.configure(enabled=True)
        seen = []

        def during(spec, on_start, on_heartbeat):
            with machine.turn(self.other(), "other", NOW, 10) as turn:
                seen.append(dict(turn))

        self.assertEqual(self.tick(runner=self.runner(during=during))["outcome"], "ran")
        self.assertEqual(seen, [{
            "held": False,
            "detail": f"another factory is running on this machine ({self.root.name})"}])
        # And it is given back afterwards.
        with machine.turn(self.other(), "other", NOW + timedelta(minutes=1), 10) as turn:
            self.assertTrue(turn["held"])

    def test_a_factory_that_stops_asking_leaves_the_queue(self):
        self.configure(enabled=True)
        with machine.turn(self.other(), "other", NOW, 10):
            self.assertEqual(self.tick()["outcome"], "machine")
        self.configure(enabled=False)                     # switched off while waiting
        self.assertEqual(self.tick(now=NOW + timedelta(minutes=10))["outcome"], "disabled")
        # Had it stayed on the list, the other factory would be told to wait behind it.
        with machine.turn(self.other(), "other", NOW + timedelta(minutes=11), 10) as turn:
            self.assertTrue(turn["held"])

    def test_a_tick_that_starts_nothing_never_touches_the_machine_folder(self):
        self.assertEqual(self.tick()["outcome"], "disabled")
        self.configure(enabled=True, probe=NO_PROBE)
        self.assertEqual(self.tick()["outcome"], "idle")
        # With the probe due again, and NOW inside the window.
        self.configure(probe=store.DEFAULT_CONFIG["probe"], blackout=MARKET)
        self.assertEqual(self.tick()["outcome"], "blackout")
        self.assertFalse(self.machine_dir.exists())

    def test_the_real_machine_folder_is_never_used(self):
        self.assertEqual(machine.machine_dir(), self.machine_dir)

    def test_the_real_work_folder_is_never_used(self):
        self.assertEqual(str(store.work_dir()), self.work_dir)
        self.assertFalse(store.work_escaped())


class MachineRunTest(Sleeper):
    """The slot follows the model run, not the tick that started it."""

    def other(self):
        return self.root / "other" / "docs" / "backlog" / "product-backlog.json"

    def test_during_a_run_the_slots_note_carries_the_run(self):
        self.configure(enabled=True)
        seen = []

        def during(spec, on_start, on_heartbeat):
            on_start(4321)
            seen.append((json.loads((self.machine_dir / "queue.json").read_text())["running"],
                         spec["sessionId"]))

        self.assertEqual(self.tick(runner=self.runner(during=during))["outcome"], "ran")
        running, session_id = seen[0]
        self.assertEqual(running["1"]["path"], str(self.path))
        self.assertEqual((running["1"]["pid"], running["1"]["sessionId"]), (4321, session_id))

    @requires_ps
    def test_an_orphaned_run_of_another_factory_blocks_the_tick(self):
        self.configure(enabled=True)
        proc = self.sleeper("orph-1111")
        self.machine_dir.mkdir(parents=True)
        (self.machine_dir / "queue.json").write_text(json.dumps({"waiting": {}, "running": {
            "1": {"name": "other", "path": str(self.other()), "since": "2026-12-14T14:00:00Z",
                  "pid": proc.pid, "sessionId": "orph-1111"}}}))
        self.assertEqual(self.tick()["outcome"], "machine")
        self.assertEqual(self.specs, [])
        os.killpg(proc.pid, 9)
        proc.wait(timeout=10)
        self.assertEqual(self.tick(now=NOW + timedelta(minutes=10))["outcome"], "ran")

    def waiting_behind_another(self, now):
        self.configure(enabled=True)
        with machine.turn(self.other(), "other", now, 10):
            self.assertEqual(self.tick(now=now)["outcome"], "machine")
        queue = json.loads((self.machine_dir / "queue.json").read_text())
        self.assertIn(str(self.path), queue["waiting"])

    def on_the_list(self):
        queue = json.loads((self.machine_dir / "queue.json").read_text())
        return str(self.path) in queue["waiting"]

    def test_a_waiting_factory_that_has_nothing_to_do_is_stopped_or_in_blackout_leaves(self):
        self.waiting_behind_another(NOW)
        self.configure(probe=NO_PROBE)                          # nothing to do
        self.assertEqual(self.tick(now=NOW + timedelta(minutes=1))["outcome"], "idle")
        self.assertFalse(self.on_the_list())
        self.configure(probe=store.DEFAULT_CONFIG["probe"])
        self.waiting_behind_another(NOW + timedelta(minutes=2))
        store.set_stop(self.path, "test", NOW)                  # stopped
        self.assertEqual(self.tick(now=NOW + timedelta(minutes=3))["outcome"], "stopped")
        self.assertFalse(self.on_the_list())
        store.clear_stop(self.path)
        self.waiting_behind_another(NOW + timedelta(minutes=4))
        self.configure(blackout=MARKET)                         # in a blackout window
        self.assertEqual(self.tick(now=NOW + timedelta(minutes=5))["outcome"], "blackout")
        self.assertFalse(self.on_the_list())

    def test_a_withdraw_that_fails_does_not_change_the_outcome(self):
        self.waiting_behind_another(NOW)
        self.configure(enabled=False)
        with mock.patch.object(machine, "withdraw", side_effect=OSError("disk full")):
            self.assertEqual(self.tick(now=NOW + timedelta(minutes=1))["outcome"], "disabled")
        failed = [e for e in events.recent(self.path, 50) if e["type"] == "machine-failed"]
        self.assertEqual([e["error"] for e in failed], ["disk full"])


# ---------------------------------------------------------- the governor ----

def login_refused():
    """An item run the API turned away: HTTP 401."""
    return bad("run failed: exit 1", result={
        "type": "result", "subtype": "success", "is_error": True,
        "result": "Invalid API key", "api_error_status": 401, "total_cost_usd": 0})


CONNECTORS = {"kind": "connectors",
              "detail": "the run loaded MCP server(s) it was not given: gmail"}


class Governed(Project):
    """A switched-on factory with the probe enabled, item A at groom, and
    helpers that set the meter, the last probe and a hold by hand."""

    add = StageTest.add
    writes = StageTest.writes
    factory_of = StageTest.factory_of

    def setUp(self):
        super().setUp()
        self.configure(enabled=True)
        self.a = self.add("A")
        self.stages = {"groom": handler()}

    def go(self, runner=None, now=NOW):
        return self.tick(runner or self.writes(), now=now, stages=self.stages)

    def probed(self, at=NOW - timedelta(minutes=5)):
        state = self.state()
        state["lastProbeDay"] = store.iso(at)[:10]
        state["probe"] = {"at": store.iso(at), "ok": True, "error": None,
                          "credentialExpiresAt": None}
        store.save_state(self.path, state)

    def put_meter(self, util=0.1, at=NOW - timedelta(minutes=1), status="allowed",
                  resets=NOW + timedelta(days=3)):
        self.machine_dir.mkdir(parents=True, exist_ok=True)
        store.write_json(self.machine_dir / "meter.json", {
            "version": 1, "byModel": {}, "overage": None, "samples": {},
            "windows": {"seven_day": {"utilization": util, "resetsAt": store.iso(resets),
                                      "status": status, "at": store.iso(at)}}})

    def meter(self):
        return json.loads((self.machine_dir / "meter.json").read_text())

    def put_hold(self, kind, next_probe=None, detail="by hand"):
        state = self.state()
        state["hold"] = {"kind": kind, "since": store.iso(NOW), "detail": detail,
                         "until": None, "tries": 1,
                         "nextProbeAt": store.iso(next_probe) if next_probe else None}
        store.save_state(self.path, state)

    def configure_governor(self, **changes):
        cfg = store.load_config(self.path)
        for key, value in changes.items():
            cfg["governor"][key] = value
        store.save_config(self.path, cfg)

    def of_type(self, kind):
        return [e for e in reversed(events.recent(self.path, 500)) if e["type"] == kind]


class ProbeVerdictTest(unittest.TestCase):
    def test_a_result_with_any_text_passes(self):
        for answer in ("OK", "Sure! OK", "", "no"):
            self.assertEqual(factory.probe_verdict(good(answer)), (True, None), answer)

    def test_an_error_a_timeout_and_no_result_fail(self):
        self.assertEqual(factory.probe_verdict(bad("run failed: authentication_error")),
                         (False, "run failed: authentication_error"))
        self.assertEqual(factory.probe_verdict(bad(None, timed_out=True)),
                         (False, "the probe timed out"))
        self.assertEqual(factory.probe_verdict(bad(None)),
                         (False, "the probe returned no result"))
        self.assertEqual(factory.probe_verdict(good(result={})),
                         (False, "the probe returned no result"))

    def test_the_probe_starts_without_skills(self):
        cfg = store.DEFAULT_CONFIG
        with tempfile.TemporaryDirectory() as d:
            spec = factory.probe_spec(Path(d) / "product-backlog.json", cfg)
        self.assertIs(spec["noSkills"], True)


class MeterTest(Governed):
    def test_a_probe_writes_the_meter_and_says_so(self):
        result = self.tick(self.runner(good(meter=info(0.12), firstMeter=info(0.12))))
        self.assertEqual((result["stage"], result["result"]), ("probe", "ok"))
        meter = self.meter()
        self.assertEqual(meter["windows"]["seven_day"]["utilization"], 0.12)
        self.assertEqual(meter["windows"]["seven_day"]["at"], "2026-12-14T15:00:00Z")
        self.assertEqual(meter["byModel"]["haiku"]["windows"], ["seven_day"])
        read = self.of_type("meter-read")
        self.assertEqual([(e["model"], e["windows"]) for e in read],
                         [("haiku", {"seven_day": 0.12})])
        self.assertIs(self.state()["probe"]["meter"], True)

    def test_a_probe_without_a_reading_says_so(self):
        self.tick(self.runner(good()))
        self.assertIs(self.state()["probe"]["meter"], False)
        self.tick(self.runner(good(meter={"rateLimitType": "seven_day", "utilization": 95})),
                  now=NOW + timedelta(days=1))           # a percent, not a fraction: no window
        self.assertIs(self.state()["probe"]["meter"], False)

    def test_a_reading_that_could_not_be_written_is_written_by_the_next_tick(self):
        with mock.patch.object(machine, "update_meter",
                               side_effect=machine.QueueBusy("the machine's queue is busy")):
            self.tick(self.runner(good(meter=info(0.85))))
        pending = self.state()["pendingMeter"]
        self.assertEqual((pending["model"], pending["at"]), ("haiku", "2026-12-14T15:00:00Z"))
        self.assertEqual(pending["reading"]["windows"]["seven_day"]["utilization"], 0.85)
        self.assertFalse((self.machine_dir / "meter.json").exists())
        later = self.go(now=NOW + timedelta(minutes=10))
        self.assertEqual(later["outcome"], "reserve")        # the reading counted after all
        self.assertIsNone(self.state()["pendingMeter"])
        window = self.meter()["windows"]["seven_day"]
        self.assertEqual((window["utilization"], window["at"]), (0.85, "2026-12-14T15:00:00Z"))

    def test_a_newer_reading_that_fails_too_replaces_the_pending_one(self):
        self.probed()
        busy = machine.QueueBusy("the machine's queue is busy")
        with mock.patch.object(machine, "update_meter", side_effect=busy):
            self.go(self.writes(done=good(meter=info(0.3))))
            self.add("B")
            self.go(self.writes(done=good(meter=info(0.4))), now=NOW + timedelta(minutes=1))
        pending = self.state()["pendingMeter"]
        self.assertEqual((pending["reading"]["windows"]["seven_day"]["utilization"],
                          pending["at"], pending["model"]), (0.4, "2026-12-14T15:01:00Z", "opus"))

    def test_a_pending_reading_that_is_damaged_is_dropped(self):
        state = self.state()
        state["pendingMeter"] = {"reading": {"windows": {"seven_day": {"x": 1}}, "overage": {}},
                                 "model": "haiku", "at": store.iso(NOW)}
        store.save_state(self.path, state)
        self.configure(probe=NO_PROBE)
        self.stages = {}
        self.assertEqual(self.go()["outcome"], "idle")
        self.assertIsNone(self.state()["pendingMeter"])
        self.assertEqual(len(self.of_type("meter-failed")), 1)

    def test_a_meter_that_cannot_be_written_does_not_change_the_outcome(self):
        with mock.patch.object(machine, "update_meter",
                               side_effect=machine.QueueBusy("the machine's queue is busy")):
            result = self.tick(self.runner(good(meter=info(0.12))))
        self.assertEqual(result["result"], "ok")
        self.assertTrue(self.state()["probe"]["ok"])
        self.assertEqual([e["error"] for e in self.of_type("meter-failed")],
                         ["the machine's queue is busy"])
        self.assertEqual(self.of_type("meter-read"), [])

    def test_a_run_with_no_reading_writes_no_meter(self):
        self.tick(self.runner(good()))
        self.assertFalse((self.machine_dir / "meter.json").exists())
        self.assertEqual(self.of_type("meter-read"), [])

    def test_a_damaged_meter_file_costs_the_item_no_attempt(self):
        self.probed()
        self.machine_dir.mkdir(parents=True, exist_ok=True)
        (self.machine_dir / "meter.json").write_text(json.dumps({
            "version": 1, "byModel": {}, "overage": None,
            "windows": {"seven_day": 5},
            "samples": {"seven_day": ["junk", {"usdPerPoint": "x"}]}}))
        result = self.go(self.writes(done=good(meter=info(0.3))))
        self.assertEqual((result["outcome"], result["item"], result["result"]),
                         ("ran", self.a, "ok"))
        self.assertEqual(self.factory_of(self.a)["stage"], "triage")
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        meter = self.meter()
        self.assertEqual(meter["windows"]["seven_day"]["utilization"], 0.3)
        self.assertEqual(meter["samples"], {"seven_day": []})

    def test_an_event_that_cannot_be_written_is_said_on_stderr(self):
        self.probed()
        real = events.append

        def append(path, type_, now=None, **fields):
            if type_ == "meter-read":
                raise OSError("disk full")
            return real(path, type_, now=now, **fields)

        err = io.StringIO()
        with mock.patch.object(events, "append", append), contextlib.redirect_stderr(err):
            result = self.go(self.writes(done=good(meter=info(0.3))))
        self.assertEqual((result["item"], result["result"]), (self.a, "ok"))
        self.assertEqual(self.factory_of(self.a)["stage"], "triage")
        self.assertEqual(err.getvalue(), "factory: could not write the event log: disk full\n")


class HoldTest(Governed):
    def test_a_failed_probe_holds_until_a_later_probe_passes(self):
        result = self.go(self.runner(bad("run failed: authentication_error")))
        self.assertEqual((result["stage"], result["result"]), ("probe", "failed"))
        hold = self.state()["hold"]
        self.assertEqual((hold["kind"], hold["nextProbeAt"], hold["tries"]),
                         ("login", "2026-12-14T15:10:00Z", 1))
        self.assertEqual([e["kind"] for e in self.of_type("hold-set")], ["login"])

        later = self.go(now=NOW + timedelta(minutes=5))
        self.assertEqual(later["outcome"], "hold")
        self.assertTrue(later["detail"].startswith("login: "))
        self.assertEqual(len(self.specs), 1)

        again = self.go(self.runner(good()), now=NOW + timedelta(minutes=11))
        self.assertEqual((again["stage"], again["result"]), ("probe", "ok"))
        self.assertIsNone(self.state()["hold"])
        cleared = self.of_type("hold-cleared")
        self.assertEqual([(e["kind"], e["by"]) for e in cleared], [("login", "probe")])

        work = self.go(now=NOW + timedelta(minutes=12))
        self.assertEqual((work["outcome"], work["item"]), ("ran", self.a))

    def test_an_item_turned_away_by_the_login_is_held_not_failed(self):
        self.probed()
        result = self.go(self.runner(login_refused()))
        self.assertEqual((result["item"], result["result"]), (self.a, "held"))
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        self.assertEqual(self.factory_of(self.a)["stage"], "groom")
        self.assertEqual(self.state()["hold"]["kind"], "login")
        self.assertIsNone(self.state()["run"])
        finished = self.of_type("run-finished")[-1]
        self.assertEqual((finished["outcome"], finished["hold"]), ("held", "login"))
        self.assertEqual(finished["error"], "the login was refused (HTTP 401)")
        self.assertNotIn("stage-failed", self.types())

    def test_a_connectors_hold_waits_for_the_operator(self):
        self.probed()
        result = self.go(self.runner(bad(CONNECTORS["detail"], violation=CONNECTORS)))
        self.assertEqual(result["result"], "held")
        hold = self.state()["hold"]
        self.assertEqual((hold["kind"], hold["nextProbeAt"]), ("connectors", None))
        for minutes in (10, 60, 24 * 60, 48 * 60):          # the daily probe is refused too
            self.assertEqual(self.go(now=NOW + timedelta(minutes=minutes))["outcome"], "hold")
        self.assertEqual(len(self.specs), 1)
        self.assertEqual(self.types().count("tick-refused"), 1)
        resumed = factory.resume(self.path, "test", NOW + timedelta(days=2))
        self.assertEqual(resumed["holdCleared"], True)
        after = self.go(self.runner(good()), now=NOW + timedelta(days=2, minutes=10))
        self.assertEqual((after["outcome"], after["stage"]), ("ran", "probe"))

    def unverified(self):
        """What the runner returns when the stream had a result but no readable init."""
        found = {"kind": "unverified", "detail": "the run did not say how it is billed"}
        return good(error=found["detail"], violation=found)

    def test_an_unverified_item_run_is_an_operator_hold(self):
        self.probed()
        result = self.go(self.runner(self.unverified()))
        self.assertEqual((result["item"], result["result"]), (self.a, "held"))
        hold = self.state()["hold"]
        self.assertEqual((hold["kind"], hold["nextProbeAt"]), ("unverified", None))
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        for minutes in (10, 24 * 60 + 10):              # the daily probe is refused too
            self.assertEqual(self.go(now=NOW + timedelta(minutes=minutes))["outcome"], "hold")
        self.assertTrue(factory.resume(self.path, "test", NOW)["holdCleared"])

    def test_an_unverified_probe_fails_and_holds(self):
        result = self.go(self.runner(self.unverified()))
        self.assertEqual((result["stage"], result["result"]), ("probe", "failed"))
        state = self.state()
        self.assertFalse(state["probe"]["ok"])
        self.assertEqual(state["hold"]["kind"], "unverified")

    def test_a_rejected_window_holds_until_it_resets_then_probes(self):
        self.probed()
        resets = NOW + timedelta(hours=2)
        result = self.go(self.runner(bad("run failed: exit 1",
                                         meter=info(1.0, "rejected", resets=resets))))
        self.assertEqual(result["result"], "held")
        hold = self.state()["hold"]
        self.assertEqual((hold["kind"], hold["until"], hold["nextProbeAt"]),
                         ("limit", store.iso(resets), store.iso(resets)))
        self.assertEqual(self.go(now=NOW + timedelta(hours=1))["outcome"], "hold")
        self.assertEqual(self.go(now=NOW + timedelta(hours=1, minutes=59))["outcome"], "hold")
        self.assertEqual(len(self.specs), 1)
        probe = self.go(self.runner(good()), now=NOW + timedelta(hours=2, minutes=1))
        self.assertEqual((probe["stage"], probe["result"]), ("probe", "ok"))
        self.assertIsNone(self.state()["hold"])
        self.assertEqual(self.go(now=NOW + timedelta(hours=2, minutes=2))["item"], self.a)

    def test_a_hold_that_lasts_past_midnight_does_not_probe_early(self):
        self.probed()
        resets = NOW + timedelta(days=2)
        self.go(self.runner(bad("run failed: exit 1",
                                meter=info(1.0, "rejected", resets=resets))))
        self.assertEqual(self.go(now=NOW + timedelta(days=1))["outcome"], "hold")
        self.assertEqual(len(self.specs), 1)

    def test_a_stopped_run_sets_no_hold_and_writes_no_meter(self):
        self.probed()

        def during(spec, on_start, on_heartbeat):
            store.set_stop(self.path, "test", NOW)

        done = login_refused()
        done["meter"] = info(1.0, "rejected")
        result = self.go(self.runner(done, during=during))
        self.assertEqual(result["result"], "stopped")
        self.assertIsNone(self.state()["hold"])
        self.assertFalse((self.machine_dir / "meter.json").exists())
        self.assertEqual(self.of_type("meter-read") + self.of_type("hold-set"), [])

    def test_an_event_log_that_fails_after_the_run_does_not_change_its_outcome(self):
        self.probed()
        real = events.append

        def append(path, type_, now=None, **fields):
            if type_ in ("meter-read", "hold-set"):
                raise OSError("disk full")
            return real(path, type_, now=now, **fields)

        done = login_refused()
        done["meter"] = info(0.3)
        err = io.StringIO()
        with mock.patch.object(events, "append", append), contextlib.redirect_stderr(err):
            result = self.go(self.runner(done))
        self.assertEqual(err.getvalue().splitlines(),
                         ["factory: could not write the event log: disk full"] * 2)
        self.assertEqual(result["result"], "held")
        self.assertEqual(self.state()["hold"]["kind"], "login")
        self.assertIsNone(self.state()["run"])
        self.assertEqual(self.factory_of(self.a)["attempts"], {})

    def test_output_too_large_is_the_items_failure(self):
        self.probed()
        result = self.go(self.runner(bad("the run's output passed 200 MB", tooLarge=True)))
        self.assertEqual(result["result"], "failed")
        self.assertEqual(self.factory_of(self.a)["attempts"], {"groom": 1})
        self.assertIsNone(self.state()["hold"])

    def test_a_good_item_run_whose_reading_hits_the_limit_advances_and_sets_no_hold(self):
        self.probed()
        self.add("B")
        result = self.go(self.writes(done=good(meter=info(1.0, "rejected"))))
        self.assertEqual(result["result"], "ok")
        self.assertEqual(self.factory_of(self.a)["stage"], "triage")
        self.assertIsNone(self.state()["hold"])
        self.assertNotIn("hold", self.of_type("run-finished")[-1])
        # The reserve refuses what the rejected window governs.
        later = self.go(now=NOW + timedelta(minutes=1))
        self.assertEqual(later["outcome"], "reserve")
        self.assertIn("seven_day is at its limit", later["detail"])

    def test_with_the_probe_off_a_stand_in_run_that_brings_nothing_lengthens_the_hold(self):
        self.configure(probe=NO_PROBE)
        self.put_hold("login", next_probe=NOW + timedelta(minutes=10))
        result = self.go(self.runner(bad("claude exited 1: boom")),
                         now=NOW + timedelta(minutes=11))
        self.assertEqual((result["item"], result["result"]), (self.a, "failed"))
        self.assertEqual(self.factory_of(self.a)["attempts"], {"groom": 1})  # probe off: at once
        hold = self.state()["hold"]
        self.assertEqual((hold["kind"], hold["tries"], hold["nextProbeAt"]),
                         ("login", 2, store.iso(NOW + timedelta(minutes=31))))
        self.assertEqual(self.go(now=NOW + timedelta(minutes=20))["outcome"], "hold")
        self.assertEqual(self.of_type("hold-cleared"), [])

    def test_with_the_probe_off_a_probe_hold_lets_an_item_run_at_its_time(self):
        self.configure(probe=NO_PROBE)
        self.put_hold("login", next_probe=NOW + timedelta(minutes=10))
        self.assertEqual(self.go(now=NOW + timedelta(minutes=5))["outcome"], "hold")
        self.assertEqual(self.go(now=NOW + timedelta(minutes=11))["item"], self.a)
        cleared = self.of_type("hold-cleared")
        self.assertEqual([(e["kind"], e["by"]) for e in cleared], [("login", "run")])

    def test_with_the_probe_off_the_wait_still_grows(self):
        self.configure(probe=NO_PROBE)
        first = self.go(self.runner(login_refused()))
        self.assertEqual((first["item"], first["result"]), (self.a, "held"))
        hold = self.state()["hold"]
        self.assertEqual((hold["kind"], hold["tries"], hold["nextProbeAt"]),
                         ("login", 1, store.iso(NOW + timedelta(minutes=10))))
        self.assertEqual(self.go(now=NOW + timedelta(minutes=5))["outcome"], "hold")

        second = self.go(self.runner(login_refused()), now=NOW + timedelta(minutes=11))
        self.assertEqual((second["item"], second["result"]), (self.a, "held"))
        hold = self.state()["hold"]
        self.assertEqual((hold["kind"], hold["tries"], hold["nextProbeAt"]),
                         ("login", 2, store.iso(NOW + timedelta(minutes=31))))
        self.assertEqual(self.go(now=NOW + timedelta(minutes=25))["outcome"], "hold")
        self.assertEqual(self.of_type("hold-cleared"), [])

        third = self.go(now=NOW + timedelta(minutes=32))
        self.assertEqual((third["item"], third["result"]), (self.a, "ok"))
        self.assertIsNone(self.state()["hold"])
        self.assertEqual(self.factory_of(self.a)["stage"], "triage")
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        cleared = self.of_type("hold-cleared")
        self.assertEqual([(e["kind"], e["by"]) for e in cleared], [("login", "run")])
        self.assertEqual(len(self.specs), 3)

    def test_with_the_probe_off_an_operator_hold_stays(self):
        self.configure(probe=NO_PROBE)
        self.put_hold("overage")
        self.assertEqual(self.go(now=NOW + timedelta(days=3))["outcome"], "hold")
        self.assertEqual(self.of_type("hold-cleared"), [])

    def test_a_later_probe_failure_keeps_an_operator_hold(self):
        self.put_hold("api-billing")
        state = self.state()
        hold = factory.absorb(self.path, store.load_config(self.path), state,
                              bad("run failed: authentication_error"), "haiku", NOW, True)
        self.assertEqual(hold["kind"], "api-billing")
        self.assertEqual(state["hold"]["kind"], "api-billing")


class FreshnessTest(Governed):
    def test_a_stale_meter_is_read_by_a_probe_before_the_item(self):
        self.probed(NOW - timedelta(minutes=40))
        first = self.go(self.runner(good()))
        self.assertEqual(first["stage"], "probe")
        second = self.go(now=NOW + timedelta(minutes=1))
        self.assertEqual(second["item"], self.a)       # no reading came, but a probe just ran

    def test_after_a_recent_probe_the_item_runs_on_what_is_known(self):
        self.probed(NOW - timedelta(minutes=5))
        self.assertEqual(self.go()["item"], self.a)
        self.assertEqual(len(self.specs), 1)

    def test_a_fresh_meter_needs_no_probe(self):
        self.probed(NOW - timedelta(hours=3))
        self.put_meter(0.1, at=NOW - timedelta(minutes=10))
        self.assertEqual(self.go()["item"], self.a)

    def test_with_nothing_waiting_no_probe_is_run_for_the_meter(self):
        self.probed(NOW - timedelta(hours=3))
        self.stages = {}
        self.assertEqual(self.go()["outcome"], "idle")


class ReserveTest(Governed):
    def test_a_fresh_reading_over_the_reserve_refuses_the_item(self):
        self.probed()
        self.put_meter(0.85)
        result = self.go()
        self.assertEqual(result["outcome"], "reserve")
        self.assertIn("seven_day is at 85%", result["detail"])
        self.assertEqual(self.specs, [])
        self.assertEqual(self.state()["refused"]["check"], "reserve")

    def test_the_probe_is_not_refused_by_the_reserve(self):
        self.probed(NOW - timedelta(days=1))           # the daily probe is due
        self.put_meter(0.85)
        result = self.go(self.runner(good()))
        self.assertEqual((result["outcome"], result["stage"]), ("ran", "probe"))

    def test_under_the_reserve_the_item_runs(self):
        self.probed()
        self.put_meter(0.5)
        self.assertEqual(self.go()["item"], self.a)

    def test_while_waiting_for_budget_the_meter_is_probed_at_most_every_four_hours(self):
        self.probed()
        self.put_meter(0.85)
        probes = 0
        for n in range(144):                                # 24 hours of ticks
            result = self.go(self.runner(good(meter=info(0.85))),
                             now=NOW + timedelta(minutes=10 * n))
            if result.get("stage") == "probe":
                probes += 1
            else:
                self.assertEqual(result["outcome"], "reserve", n)
        self.assertLessEqual(probes, 8)
        self.assertGreaterEqual(probes, 4)                  # every 4 h, and the daily one
        self.assertEqual(self.types().count("tick-refused"), 1)
        self.assertEqual(self.state()["refused"]["check"], "reserve")

    def rate_and_reserve(self):
        """$0.50 a point of seven_day, so $5 is 10 points; the reserve at 80%."""
        self.configure_governor(ratePerPoint={"seven_day": 0.5},
                                reserve={"weekly": 80, "fiveHour": 90})

    @staticmethod
    def opus_run(util, cost=5.0):
        """An item run that spent `cost` dollars on opus and read `util`."""
        return good(meter=info(util), result={
            "type": "result", "subtype": "success", "is_error": False, "result": "OK",
            "total_cost_usd": cost, "modelUsage": {"claude-opus-5": {"costUSD": cost}}})

    def test_the_run_that_produced_the_reading_is_not_counted_again(self):
        self.probed()
        self.rate_and_reserve()
        b = self.add("B")
        first = self.go(self.writes(done=self.opus_run(0.72)))
        self.assertEqual((first["item"], first["result"]), (self.a, "ok"))
        self.assertEqual(self.meter()["windows"]["seven_day"]["at"], store.iso(NOW))
        # 72% already includes that run's $5: it must not be added again (82%).
        second = self.go(now=NOW + timedelta(minutes=1))
        self.assertEqual((second["outcome"], second.get("item"), second.get("detail")),
                         ("ran", b, None))

    def test_a_run_that_finished_after_the_reading_is_added_to_it(self):
        self.probed()
        self.rate_and_reserve()
        taken = NOW - timedelta(minutes=2)
        self.put_meter(0.72, at=taken)
        events.append(self.path, "run-finished", now=taken + timedelta(seconds=1),
                      stage="groom", model="opus", outcome="ok",
                      usage={"claude-opus-5": {"costUSD": 5.0}})
        result = self.go()
        self.assertEqual(result["outcome"], "reserve")
        self.assertIn("seven_day is at 82%", result["detail"])
        self.assertEqual(self.specs, [])


class ShareTest(Governed):
    def setUp(self):
        super().setUp()
        self.probed()
        self.put_meter(0.1)
        # This week: 8 dollars on opus already. The item's cap is 5.
        events.append(self.path, "run-finished", now=NOW - timedelta(hours=1), stage="groom",
                      model="opus", outcome="ok",
                      usage={"claude-opus-5": {"costUSD": 8.0}})

    def share(self, mode, rate=0.5):
        self.configure_governor(share={"mode": mode, "default": 20, "models": {}},
                                ratePerPoint={"seven_day": rate} if rate else {})

    def test_mode_on_refuses_an_item_over_its_share(self):
        self.share("on")                               # 20 points x $0.50 = $10
        result = self.go()
        self.assertEqual(result, {"outcome": "share",
                                  "detail": "opus has used $8.00 of about $10.00 this week"})
        self.assertEqual(self.specs, [])

    def test_mode_report_runs_and_says_so_once_a_week(self):
        self.share("report")                           # runs that write no result: A stays
        self.assertEqual(self.go(self.runner())["item"], self.a)
        self.assertEqual(self.go(self.runner(), now=NOW + timedelta(minutes=10))["item"], self.a)
        said = self.of_type("share-would-refuse")
        self.assertEqual([(e["family"], e["usedUsd"], e["allowedUsd"]) for e in said],
                         [("opus", 8.0, 10.0)])
        week_end = store.iso(NOW + timedelta(days=3))
        self.assertEqual(self.state()["shareReported"], "opus:" + week_end)

    def test_with_no_rate_nothing_is_refused(self):
        for n, mode in enumerate(("on", "report")):
            with self.subTest(mode=mode):
                self.share(mode, rate=None)
                result = self.go(self.runner(), now=NOW + timedelta(minutes=10 * n))
                self.assertEqual((result["outcome"], result["item"]), ("ran", self.a))
        self.assertEqual(self.of_type("share-would-refuse"), [])

    def test_mode_off_never_looks(self):
        self.share("off")
        self.assertEqual(self.go()["item"], self.a)
        self.assertEqual(self.of_type("share-would-refuse"), [])


class GovernorOrderTest(Governed):
    def other(self):
        return self.root / "other" / "docs" / "backlog" / "product-backlog.json"

    def test_switched_off_comes_before_a_hold(self):
        self.configure(enabled=False)
        self.put_hold("connectors")
        self.assertEqual(self.go()["outcome"], "disabled")

    def test_a_hold_comes_before_a_blackout_window(self):
        self.configure(blackout=MARKET)
        self.put_hold("connectors")
        self.assertEqual(self.go()["outcome"], "hold")

    def test_the_reserve_comes_before_the_machine_slot(self):
        self.probed()
        self.put_meter(0.85)
        with machine.turn(self.other(), "other", NOW, 10) as turn:
            self.assertTrue(turn["held"])
            self.assertEqual(self.go()["outcome"], "reserve")
        queue = json.loads((self.machine_dir / "queue.json").read_text())
        self.assertNotIn(str(self.path), queue["waiting"])

    def test_a_factory_refused_by_the_governor_leaves_the_machine_queue(self):
        self.probed()
        self.put_meter(0.5)
        with machine.turn(self.other(), "other", NOW, 10):
            self.assertEqual(self.go()["outcome"], "machine")
        self.put_meter(0.85, at=NOW)
        self.assertEqual(self.go(now=NOW + timedelta(minutes=10))["outcome"], "reserve")
        queue = json.loads((self.machine_dir / "queue.json").read_text())
        self.assertNotIn(str(self.path), queue["waiting"])


class GovernorRecordTest(Governed):
    def test_the_run_record_and_events_carry_the_model_and_cap(self):
        self.probed()
        seen = {}

        def during(spec, on_start, on_heartbeat):
            seen.update(store.load_state(self.path)["run"])
            Path(spec["resultPath"]).write_text("{}")

        self.go(self.runner(during=during))
        self.assertEqual((seen["model"], seen["capUsd"]), ("opus", 5))
        started = self.of_type("run-started")[-1]
        finished = self.of_type("run-finished")[-1]
        self.assertEqual((started["model"], started["capUsd"]), ("opus", 5))
        self.assertEqual(finished["capUsd"], 5)
        self.assertNotIn("hold", finished)

    def test_an_abandoned_run_is_charged_its_cap(self):
        self.configure(probe=NO_PROBE)
        self.stages = {}
        state = self.state()
        state["run"] = {"id": "r", "stage": "groom", "item": self.a,
                        "startedAt": "2026-12-14T14:00:00Z", "heartbeat": "2026-12-14T14:00:30Z",
                        "pid": None, "timeoutSeconds": 900, "sessionId": "x",
                        "model": "opus", "capUsd": 5}
        store.save_state(self.path, state)
        self.go()
        abandoned = self.of_type("run-abandoned")[0]
        self.assertEqual((abandoned["model"], abandoned["capUsd"]), ("opus", 5))
        spent = governor.ledger(self.path, NOW - timedelta(hours=1), NOW + timedelta(hours=1))
        self.assertEqual(spent["opus"], {"costUsd": 5.0, "estimatedUsd": 5.0, "runs": 1})

    def test_a_run_that_never_started_is_not_charged(self):
        self.configure(probe=NO_PROBE)
        done = bad("could not start claude: [Errno 7] Argument list too long",
                   exitCode=None, startError="other")
        result = self.go(self.runner(done))
        self.assertEqual((result["item"], result["result"]), (self.a, "failed"))
        self.assertEqual(self.factory_of(self.a)["attempts"], {"groom": 1})
        finished = self.of_type("run-finished")[-1]
        self.assertNotIn("capUsd", finished)
        self.assertEqual(governor.ledger(self.path, NOW - timedelta(hours=1),
                                         NOW + timedelta(hours=1)), {})

    def test_a_timed_out_run_is_still_charged_its_cap(self):
        self.configure(probe=NO_PROBE)
        self.go(self.runner(bad("timed out after 900s", timed_out=True, exitCode=None)))
        self.assertEqual(self.of_type("run-finished")[-1]["capUsd"], 5)

    def test_a_governor_that_raises_does_not_change_the_run(self):
        self.probed()
        with mock.patch.object(governor, "classify", side_effect=ValueError("boom")):
            result = self.go()
        self.assertEqual((result["item"], result["result"]), (self.a, "ok"))
        self.assertEqual(self.factory_of(self.a)["stage"], "triage")
        self.assertIsNone(self.state()["run"])
        self.assertEqual([e["error"] for e in self.of_type("governor-failed")],
                         ["ValueError: boom"])

    def test_the_run_is_in_the_ledger_even_if_the_tick_dies_before_its_state_is_saved(self):
        self.probed()
        real = store.save_state

        def save(path, state):
            if state.get("run") is None:
                raise OSError("disk full")
            return real(path, state)

        with mock.patch.object(store, "save_state", save):
            with self.assertRaises(OSError):
                self.go()
        self.assertEqual(len(self.of_type("run-finished")), 1)     # written before the save
        self.assertIsNotNone(self.state()["run"])
        self.go(self.runner(), now=NOW + timedelta(minutes=10))
        self.assertEqual(len(self.of_type("run-abandoned")), 1)    # counted twice: the safe side

    def test_an_idle_tick_computes_no_ledger(self):
        self.configure(probe=NO_PROBE)
        self.stages = {}
        with mock.patch.object(governor, "ledger", side_effect=AssertionError("ledger")):
            self.assertEqual(self.go()["outcome"], "idle")


def refused_403():
    """An item run the API turned away with HTTP 403: a model this account cannot
    use, say. It is the item's doing, but looks like a login failure."""
    return bad("run failed: exit 1", result={
        "type": "result", "subtype": "success", "is_error": True,
        "result": "Forbidden", "api_error_status": 403, "total_cost_usd": 0})


class ItemHoldBoundTest(Governed):
    """A hold raised by one item's own runs, while the probe passes in between,
    ends after HELD_LIMIT: that run becomes an ordinary failed attempt."""

    def route(self, item_done):
        """Probes pass; item A's runs return `item_done()`; others write a result."""
        def run(spec, on_start=None, on_heartbeat=None):
            self.specs.append(spec)
            if spec["prompt"] == factory.PROBE_PROMPT:
                return good()
            if self.a in spec["prompt"]:
                return item_done()
            Path(spec["resultPath"]).write_text(json.dumps({"verdict": "stands"}))
            return good()
        return run

    def test_an_item_that_keeps_raising_a_hold_fails_and_is_parked_and_the_queue_moves(self):
        self.probed()
        b = self.add("B", priority="low")
        seen = []
        for n in range(30):
            result = self.go(self.route(refused_403), now=NOW + timedelta(minutes=10 * n))
            if result["outcome"] == "ran":
                seen.append((result["item"] or "probe", result["result"]))
            if n == 0:
                hold = self.state()["hold"]
                self.assertEqual((hold["kind"], hold["item"], hold["stage"]),
                                 ("login", self.a, "groom"))
                self.assertEqual(self.state()["heldItems"],
                                 {self.a: {"kind": "login", "count": 1}})
            if result.get("item") == b:
                break
        a, p = self.a, "probe"
        self.assertEqual(seen, [(a, "held"), (p, "ok"), (a, "held"), (p, "ok"), (a, "failed"),
                                (a, "held"), (p, "ok"), (a, "held"), (p, "ok"), (a, "failed"),
                                (b, "ok")])
        # Each probe that disproved the hold ran on the item's own model.
        self.assertEqual({s["model"] for s in self.specs if s["prompt"] == factory.PROBE_PROMPT},
                         {"opus"})
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["attempts"]), ("parked", {"groom": 2}))
        self.assertEqual(state["lastError"], "held 3 times while the probe passes: "
                                             "the login was refused (HTTP 403)")
        self.assertEqual(self.state()["heldItems"], {})
        self.assertIsNone(self.state()["hold"])

    def test_an_item_run_that_ends_without_a_hold_starts_its_count_again(self):
        self.probed()
        self.go(self.route(refused_403))
        self.assertEqual(self.state()["heldItems"][self.a]["count"], 1)
        self.go(self.route(refused_403), now=NOW + timedelta(minutes=10))     # the probe
        self.go(self.route(good), now=NOW + timedelta(minutes=20))   # no result file: a failure
        self.assertEqual(self.factory_of(self.a)["attempts"], {"groom": 1})
        self.assertEqual(self.state()["heldItems"], {})

    def test_a_hold_of_another_kind_starts_the_count_again(self):
        self.probed()
        self.go(self.route(refused_403))
        self.go(self.route(refused_403), now=NOW + timedelta(minutes=10))     # the probe
        service = lambda: bad("run failed: exit 1", result={
            "type": "result", "is_error": True, "api_error_status": 503})
        self.go(self.route(service), now=NOW + timedelta(minutes=20))
        self.assertEqual(self.state()["heldItems"], {self.a: {"kind": "service", "count": 1}})

    def test_operator_holds_are_not_counted(self):
        self.probed()
        self.go(self.route(lambda: bad(CONNECTORS["detail"], violation=CONNECTORS)))
        self.assertEqual(self.state()["hold"]["kind"], "connectors")
        self.assertEqual(self.state()["heldItems"], {})

    def test_the_days_upkeep_drops_items_that_left_the_factory(self):
        state = self.state()
        state["heldItems"] = {self.a: {"kind": "login", "count": 2},
                              "BL-999": {"kind": "login", "count": 1}}
        store.save_state(self.path, state)
        self.stages = {}
        self.configure(probe=NO_PROBE)
        self.go()
        self.assertEqual(self.state()["heldItems"], {self.a: {"kind": "login", "count": 2}})


def overloaded(status=503):
    """An item run turned away by a service outage."""
    return bad("run failed: exit 1", result={
        "type": "result", "is_error": True, "api_error_status": status, "total_cost_usd": 0})


class OutageTest(Governed):
    """A real outage must never charge an item: only a passing probe on the
    same model can show that the item, not the service, is at fault."""

    def test_with_the_probe_off_an_outage_never_charges_the_item(self):
        self.configure(probe=NO_PROBE)
        b = self.add("B", priority="low")
        ran = []
        for n in range(24 * 6):                         # every 10 minutes for a day
            now = NOW + timedelta(minutes=10 * n)
            result = self.go(self.runner(overloaded()), now=now)
            if result["outcome"] == "ran":
                ran.append(now)
                self.assertEqual((result["item"], result["result"]), (self.a, "held"))
        for item in (self.a, b):
            state = self.factory_of(item)
            self.assertEqual((state["stage"], state["attempts"]), ("groom", {}))
        self.assertNotIn("item-parked", self.types())
        hold = self.state()["hold"]
        self.assertEqual((hold["kind"], hold["tries"]), ("service", len(ran)))
        self.assertEqual(len(ran), 9)                   # 0, 10, 30, 70 ... minutes, then 6-hourly
        gaps = [later - earlier for earlier, later in zip(ran, ran[1:])]
        self.assertEqual(gaps[-1], timedelta(hours=6))
        self.assertEqual(self.state()["heldItems"], {self.a: {"kind": "service", "count": 1}})

    def model_down(self, model="opus", status=529):
        """The configured probe model answers; runs on `model` get `status`
        until self.recovered is set; other item runs write a result."""
        self.recovered = False

        def run(spec, on_start=None, on_heartbeat=None):
            self.specs.append(spec)
            if spec["model"] == model and not self.recovered:
                return overloaded(status)
            if spec["prompt"] != factory.PROBE_PROMPT:
                Path(spec["resultPath"]).write_text(json.dumps({"verdict": "stands"}))
            return good()
        return run

    def test_an_outage_on_the_items_model_is_probed_on_that_model(self):
        self.probed()
        run = self.model_down()
        first = self.go(run)
        self.assertEqual((first["item"], first["result"]), (self.a, "held"))
        hold = self.state()["hold"]
        self.assertEqual((hold["kind"], hold["model"]), ("service", "opus"))

        probe = self.go(run, now=NOW + timedelta(minutes=10))
        self.assertEqual((probe["stage"], probe["result"]), ("probe", "failed"))
        cfg = store.load_config(self.path)
        self.assertEqual(self.specs[-1], dict(factory.probe_spec(self.path, cfg),
                                              model="opus", sessionId=self.specs[-1]["sessionId"]))
        hold = self.state()["hold"]
        self.assertEqual((hold["kind"], hold["tries"], hold["model"]), ("service", 2, "opus"))

        for n in range(3, 24 * 6):                      # the rest of the day
            self.go(run, now=NOW + timedelta(minutes=10 * n))
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["attempts"]), ("groom", {}))
        probes = [s for s in self.specs if s["prompt"] == factory.PROBE_PROMPT]
        self.assertEqual({s["model"] for s in probes}, {"opus"})
        self.assertEqual(len(self.specs) - len(probes), 1)     # the item ran once
        self.assertGreater(self.state()["hold"]["tries"], 5)

        self.recovered = True
        later = NOW + timedelta(days=1, hours=7)               # past the next probe's time
        healed = self.go(run, now=later)
        self.assertEqual((healed["stage"], healed["result"]), ("probe", "ok"))
        self.assertEqual(self.specs[-1]["model"], "opus")
        self.assertIsNone(self.state()["hold"])
        work = self.go(run, now=later + timedelta(minutes=10))
        self.assertEqual((work["item"], work["result"]), (self.a, "ok"))
        self.assertEqual(self.factory_of(self.a)["stage"], "triage")

    def test_a_probe_on_another_model_does_not_end_a_hold_on_the_items_model(self):
        self.put_hold("service", next_probe=NOW)
        state = self.state()
        state["hold"]["model"] = "opus"
        store.save_state(self.path, state)
        hold = factory.absorb(self.path, store.load_config(self.path), state, good(),
                              "haiku", NOW, True)
        self.assertIsNone(hold)
        self.assertEqual(state["hold"]["kind"], "service")
        factory.absorb(self.path, store.load_config(self.path), state, good(), "opus", NOW, True)
        self.assertIsNone(state["hold"])

    def test_a_hold_keeps_its_model_whatever_its_kind(self):
        self.probed()
        run = self.model_down()
        self.go(run)
        cfg = store.load_config(self.path)
        state = self.state()
        factory.absorb(self.path, cfg, state, overloaded(529), "haiku", NOW, True)
        self.assertEqual((state["hold"]["tries"], state["hold"]["model"]), (2, "opus"))
        factory.absorb(self.path, cfg, state, bad("run failed: authentication_error"),
                       "haiku", NOW, True)                          # another kind, by a probe
        # The hold keeps its model whatever the kind: the configured probe
        # failing says nothing about whether opus answers.
        self.assertEqual((state["hold"]["kind"], state["hold"]["model"]), ("login", "opus"))
        self.assertEqual((state["hold"]["item"], state["hold"]["stage"]), (self.a, "groom"))

    def test_an_outage_that_flips_between_529_and_timeouts_backs_off(self):
        # exp_flip_0140.py, 0.14.0 as shipped (no stages): the configured probe
        # model's probes alternate between 529 and a time-out for a day.
        self.stages = {}
        count = {"n": 0}
        at = []

        def run(spec, on_start=None, on_heartbeat=None):
            count["n"] += 1
            at.append(self.now)
            if count["n"] % 2 == 0:
                return bad("the run timed out", timed_out=True, exitCode=None)
            return overloaded(529)
        for n in range(24 * 6):
            self.now = NOW + timedelta(minutes=10 * n)
            self.go(run, now=self.now)
        gaps = [int((later - earlier).total_seconds() // 60) for earlier, later in zip(at, at[1:])]
        self.assertEqual(gaps, [10, 20, 40, 80, 160, 320, 360, 360])
        self.assertEqual(count["n"], 9)
        hold = self.state()["hold"]
        self.assertEqual((hold["since"], hold["tries"]), (store.iso(NOW), 9))

    def test_with_the_probe_off_a_stand_in_on_another_model_clears_the_count(self):
        # The scenario of exp_off_mixed2.py: opus returns HTTP 529 all day; items
        # on sonnet join the factory one at a time, so A gets turns in between.
        self.configure(probe=NO_PROBE)
        others = [self.add("S%d" % k, priority="high", stage=None) for k in range(8)]
        models = dict({self.a: "opus"}, **{i: "sonnet" for i in others})
        base = handler()
        self.stages = {"groom": dict(base, spec=lambda item, cfg, rp: dict(
            base["spec"](item, cfg, rp), model=models[item["id"]]))}

        def run(spec, on_start=None, on_heartbeat=None):
            self.specs.append(spec)
            if spec["model"] == "opus":
                return overloaded(529)
            Path(spec["resultPath"]).write_text(json.dumps({"verdict": "stands"}))
            return good()
        pending = list(others)
        ran = []
        for n in range(24 * 6):
            now = NOW + timedelta(minutes=10 * n)
            if n % 3 == 1 and pending:
                factory.set_stage(self.path, pending.pop(0), "groom", now=now)
            result = self.go(run, now=now)
            if result["outcome"] == "ran":
                ran.append((result["item"], result["result"]))
        self.assertTrue(all(r == "held" for i, r in ran if i == self.a), ran)
        self.assertEqual([i for i, r in ran if r == "ok"], others)    # the others advance
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["attempts"]), ("groom", {}))
        self.assertNotIn("item-parked", self.types())

    def test_the_daily_and_the_meter_probes_stay_on_the_configured_model(self):
        self.go(self.runner(good()))                                 # the day's first tick
        self.assertEqual(self.specs[-1]["model"], "haiku")
        self.put_meter(at=NOW - timedelta(hours=2))                  # stale
        self.probed(NOW - timedelta(hours=1))
        meter_probe = self.go(self.runner(good()), now=NOW + timedelta(minutes=1))
        self.assertEqual((meter_probe["stage"], self.specs[-1]["model"]), ("probe", "haiku"))

    def test_a_hold_model_that_names_no_family_is_probed_on_the_configured_model(self):
        self.put_hold("service", next_probe=NOW)
        state = self.state()
        state["hold"]["model"] = "--no-such-flag"                    # a hand edit
        store.save_state(self.path, state)
        result = self.go(self.runner(good()))
        self.assertEqual((result["stage"], result["result"]), ("probe", "ok"))
        self.assertEqual(self.specs[-1]["model"], "haiku")
        self.assertIsNone(self.state()["hold"])

    def test_the_probe_spec_takes_a_model_and_changes_nothing_else(self):
        cfg = store.load_config(self.path)
        plain = factory.probe_spec(self.path, cfg)
        self.assertEqual(factory.probe_spec(self.path, cfg, "opus"), dict(plain, model="opus"))
        self.assertEqual((plain["maxTurns"], plain["tools"], plain["noSkills"]), (1, "", True))

    def test_a_good_result_carrying_an_error_status_sets_no_hold(self):
        self.probed()
        done = good()
        done["result"]["api_error_status"] = 529
        result = self.go(self.writes(done=done))
        self.assertEqual((result["item"], result["result"]), (self.a, "ok"))
        self.assertIsNone(self.state()["hold"])


class SuspectTest(Governed):
    """An item run that fails with no result object and no other explanation is
    not counted until the probe has spoken."""

    def silent(self):
        return bad("claude exited 1: your login has expired")

    def first(self):
        self.probed()
        result = self.go(self.runner(self.silent()))
        self.assertEqual((result["item"], result["result"]), (self.a, "awaiting-probe"))
        return result

    def test_the_failure_is_held_back_and_the_probe_runs_next(self):
        self.first()
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        state = self.state()
        self.assertIsNone(state["run"])
        self.assertEqual({k: state["suspect"][k] for k in ("item", "stage", "error", "at")},
                         {"item": self.a, "stage": "groom",
                          "error": "claude exited 1: your login has expired",
                          "at": "2026-12-14T15:00:00Z"})
        finished = self.of_type("run-finished")[-1]
        self.assertEqual((finished["item"], finished["outcome"]), (self.a, "awaiting-probe"))
        self.assertNotIn("stage-failed", self.types())

    def test_a_failing_probe_explains_it_and_the_attempt_is_dropped(self):
        self.first()
        probe = self.go(self.runner(bad("run failed: authentication_error")),
                        now=NOW + timedelta(minutes=1))
        self.assertEqual((probe["stage"], probe["result"]), ("probe", "failed"))
        state = self.state()
        self.assertEqual(state["hold"]["kind"], "login")
        self.assertIsNone(state["suspect"])
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        dropped = self.of_type("attempt-dropped")
        self.assertEqual([(e["item"], e["stage"], e["hold"]) for e in dropped],
                         [(self.a, "groom", "login")])

    def test_a_passing_probe_makes_it_an_ordinary_failed_attempt(self):
        self.first()
        probe = self.go(self.runner(good()), now=NOW + timedelta(minutes=1))
        self.assertEqual((probe["stage"], probe["result"]), ("probe", "ok"))
        self.assertIsNone(self.state()["suspect"])
        state = self.factory_of(self.a)
        self.assertEqual((state["attempts"], state["lastError"]),
                         ({"groom": 1}, "claude exited 1: your login has expired"))
        self.assertEqual(self.types()[-1], "stage-failed")

    def test_with_the_probe_disabled_it_counts_at_once(self):
        self.configure(probe=NO_PROBE)
        result = self.go(self.runner(self.silent()))
        self.assertEqual(result["result"], "failed")
        self.assertEqual(self.factory_of(self.a)["attempts"], {"groom": 1})
        self.assertIsNone(self.state()["suspect"])

    def test_a_tick_that_dies_after_the_suspect_is_saved_leaves_it_for_the_next(self):
        self.probed()
        real = store.save_state
        died = []

        def save(path, state):
            real(path, state)
            if state.get("suspect") and not died:
                died.append(1)
                raise KeyboardInterrupt

        with mock.patch.object(store, "save_state", save):
            with self.assertRaises(KeyboardInterrupt):
                self.go(self.runner(self.silent()))
        state = self.state()
        self.assertIsNone(state["run"])
        self.assertEqual(state["suspect"]["item"], self.a)
        self.go(self.runner(good()), now=NOW + timedelta(minutes=1))
        self.assertEqual(self.factory_of(self.a)["attempts"], {"groom": 1})
        self.assertIsNone(self.state()["suspect"])

    def test_explained_failures_are_settled_at_once(self):
        cases = (bad("timed out after 900s", timed_out=True),
                 bad("the run's output passed 200 MB", tooLarge=True),
                 bad("the run's working directory does not exist: /gone", exitCode=None,
                     startError="cwd"),
                 bad("run failed: error_max_turns", result={
                     "type": "result", "subtype": "error_max_turns", "is_error": True}))
        self.probed()
        for n, done in enumerate(cases):
            with self.subTest(n=n):
                data = core.load(self.path)
                core.set_factory(data, self.a, {"stage": "groom", "stageSince": "x",
                                                "attempts": {}})
                core.save(self.path, data)
                self.go(self.runner(done), now=NOW + timedelta(minutes=n))
                self.assertEqual(self.factory_of(self.a)["attempts"], {"groom": 1})
                self.assertIsNone(self.state()["suspect"])

    def test_the_suspect_item_is_not_picked_as_work(self):
        b = self.add("B", priority="low")
        state = self.state()
        state["suspect"] = {"item": self.a, "stage": "groom", "error": "e", "run": "r",
                            "at": store.iso(NOW)}
        work = factory._next_item(self.path, store.load_config(self.path), NOW, self.stages,
                                  state)
        self.assertEqual(work["item"], b)

    def test_a_suspect_older_than_a_day_is_judged_by_its_probe_when_that_runs(self):
        state = self.state()
        state["suspect"] = {"item": self.a, "stage": "groom", "error": "e", "run": "r",
                            "at": store.iso(NOW - timedelta(hours=25))}
        store.save_state(self.path, state)
        probe = self.go(self.runner(bad("run failed: authentication_error")))  # the probe fails
        self.assertEqual((probe["stage"], probe["result"]), ("probe", "failed"))
        self.assertIsNone(self.state()["suspect"])
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        self.assertEqual([(e["item"], e["hold"]) for e in self.of_type("attempt-dropped")],
                         [(self.a, "login")])

    def test_a_stale_suspect_waits_while_an_operator_hold_is_in_force(self):
        self.stale_suspect()
        self.put_hold("connectors")                 # the probe cannot run under it
        self.assertEqual(self.go(self.runner(good()))["outcome"], "hold")
        self.assertEqual(self.state()["suspect"]["item"], self.a)
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        self.assertEqual(self.specs, [])

    def test_a_suspect_older_than_a_day_is_counted_while_the_run_slot_is_busy(self):
        self.stale_suspect()
        other = self.root / "other" / "docs" / "backlog" / "product-backlog.json"
        with machine.turn(other, "other", NOW, 10) as held:
            self.assertTrue(held["held"])
            self.assertEqual(self.go(self.runner(good()))["outcome"], "machine")
        self.assertIsNone(self.state()["suspect"])
        self.assertEqual(self.factory_of(self.a)["attempts"], {"groom": 1})
        self.assertEqual(self.factory_of(self.a)["lastError"], "e")
        self.assertEqual(self.specs, [])

    def test_a_stale_suspect_waits_while_a_blackout_window_is_open(self):
        self.stale_suspect()
        self.configure(blackout=MARKET)             # NOW is 10:00 in New York
        self.assertEqual(self.go(self.runner(good()))["outcome"], "blackout")
        self.assertEqual(self.state()["suspect"]["item"], self.a)
        self.assertEqual(self.factory_of(self.a)["attempts"], {})

    def test_the_suspects_probe_runs_on_the_items_model(self):
        self.first()
        self.assertEqual(self.state()["suspect"]["model"], "opus")
        probe = self.go(self.runner(good()), now=NOW + timedelta(minutes=1))
        self.assertEqual(probe["stage"], "probe")
        cfg = store.load_config(self.path)
        self.assertEqual(self.specs[-1], dict(factory.probe_spec(self.path, cfg),
                                              model="opus", sessionId=self.specs[-1]["sessionId"]))

    def other_start_failure(self):
        return bad("could not start claude: [Errno 7] Argument list too long",
                   exitCode=None, startError="other")

    def test_a_start_failure_of_another_kind_waits_and_a_passing_probe_counts_it(self):
        self.probed()
        result = self.go(self.runner(self.other_start_failure()))
        self.assertEqual((result["item"], result["result"]), (self.a, "awaiting-probe"))
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        self.assertNotIn("capUsd", self.of_type("run-finished")[-1])    # it never started
        probe = self.go(self.runner(good()), now=NOW + timedelta(minutes=1))
        self.assertEqual((probe["stage"], probe["result"]), ("probe", "ok"))
        self.assertEqual(self.factory_of(self.a)["attempts"], {"groom": 1})
        self.assertIsNone(self.state()["hold"])

    def test_a_start_failure_of_another_kind_is_a_start_hold_when_the_probe_cannot_start(self):
        self.probed()
        self.go(self.runner(self.other_start_failure()))
        probe = self.go(self.runner(self.other_start_failure()), now=NOW + timedelta(minutes=1))
        self.assertEqual((probe["stage"], probe["result"]), ("probe", "failed"))
        state = self.state()
        self.assertEqual(state["hold"]["kind"], "start")
        self.assertIsNone(state["suspect"])
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        self.assertEqual([e["hold"] for e in self.of_type("attempt-dropped")], ["start"])

    def doctor_fails_then_tick(self, own_model_done):
        """exp_suspect_doctor.py: A on opus fails with no result (a suspect);
        doctor --probe on haiku fails (a login hold with no model); the next
        tick's probe runs on haiku and passes. Then the tick after probes opus
        and gets `own_model_done`."""
        import factory_install
        self.first()
        cfg = store.load_config(self.path)
        with mock.patch.object(store, "now_utc", lambda: NOW + timedelta(minutes=3)):
            factory_install._record_probe(self.path, cfg, bad("run failed: exit 1"),
                                          factory.probe_spec(self.path, cfg))
        self.assertEqual((self.state()["hold"]["kind"], self.state()["hold"]["model"]),
                         ("login", None))
        probe = self.go(self.runner(good()), now=NOW + timedelta(minutes=10))
        self.assertEqual((probe["stage"], probe["result"]), ("probe", "ok"))
        self.assertEqual(self.specs[-1]["model"], "haiku")
        self.assertIsNone(self.state()["hold"])
        # opus was never probed: the suspect waits, uncounted
        self.assertEqual(self.state()["suspect"]["item"], self.a)
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        own = self.go(self.runner(own_model_done), now=NOW + timedelta(minutes=20))
        self.assertEqual(own["stage"], "probe")
        self.assertEqual(self.specs[-1]["model"], "opus")
        self.assertIsNone(self.state()["suspect"])

    def test_a_probe_on_another_model_does_not_count_a_suspect_and_its_own_passing_does(self):
        self.doctor_fails_then_tick(good())
        self.assertEqual(self.factory_of(self.a)["attempts"], {"groom": 1})
        self.assertEqual(self.types().count("stage-failed"), 1)

    def test_a_probe_on_another_model_does_not_count_a_suspect_and_its_own_failing_drops_it(self):
        self.doctor_fails_then_tick(bad("run failed: authentication_error"))
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        self.assertEqual([(e["item"], e["hold"]) for e in self.of_type("attempt-dropped")],
                         [(self.a, "login")])

    def stale_suspect(self):
        state = self.state()
        state["suspect"] = {"item": self.a, "stage": "groom", "error": "e", "run": "r",
                            "at": store.iso(NOW - timedelta(hours=25))}
        store.save_state(self.path, state)

    def test_a_stale_suspect_waits_while_the_factory_is_stopped(self):
        self.stale_suspect()
        store.set_stop(self.path, "test", NOW)
        self.assertEqual(self.go(self.runner(good()))["outcome"], "stopped")
        self.assertEqual(self.state()["suspect"]["item"], self.a)
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        factory.resume(self.path, "test", NOW)
        self.go(self.runner(bad("run failed: authentication_error")),
                now=NOW + timedelta(minutes=10))
        # The probe ran and failed: its hold explains the failure, whatever its age.
        self.assertIsNone(self.state()["suspect"])
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        self.assertEqual([e["hold"] for e in self.of_type("attempt-dropped")], ["login"])

    def test_a_stale_suspect_waits_while_the_factory_is_switched_off(self):
        self.stale_suspect()
        self.configure(enabled=False)
        self.assertEqual(self.go(self.runner(good()))["outcome"], "disabled")
        self.assertEqual(self.state()["suspect"]["item"], self.a)
        self.assertEqual(self.factory_of(self.a)["attempts"], {})


def timed_out():
    """A probe that used up its time limit: a CLI retrying an overloaded
    model for longer than the probe's 120 s, say."""
    return bad("the run timed out", timed_out=True, exitCode=None)


def binary_missing():
    return bad("claude not found", exitCode=None, startError="binary")


class HoldOnModelTest(Governed):
    """A hold raised on one model waits for that model: it is probed there on
    the hold's schedule until it answers or the operator runs `factory resume`.
    No probe on another model ends it, and nothing is ever charged for it.
    Item A's stage runs on fable, item B's on sonnet; the probe model is haiku."""

    def setUp(self):
        super().setUp()
        self.b = self.add("B", priority="low")
        models = {self.a: "fable", self.b: "sonnet"}
        base = handler()
        self.stages = {"groom": dict(base, spec=lambda item, cfg, rp: dict(
            base["spec"](item, cfg, rp), model=models[item["id"]]))}
        self.probed()

    def route(self, failure):
        """A runner: `failure(spec, now)` returns a failed run or None (the
        run works). Records every spec."""
        def run(spec, on_start=None, on_heartbeat=None):
            self.specs.append(spec)
            done = failure(spec, self.now)
            if done is not None:
                return done
            if spec["prompt"] != factory.PROBE_PROMPT:
                Path(spec["resultPath"]).write_text(json.dumps({"verdict": "stands"}))
            return good()
        return run

    def probes(self):
        return [s["model"] for s in self.specs if s["prompt"] == factory.PROBE_PROMPT]

    def ticks(self, run, count, start=NOW):
        seen = []
        for n in range(count):
            self.now = start + timedelta(minutes=10 * n)
            result = self.go(run, now=self.now)
            if result["outcome"] == "ran":
                seen.append((result["item"] or "probe", result["result"]))
        return seen

    def assert_nothing_charged(self):
        for item in (self.a, self.b):
            self.assertEqual(self.factory_of(item)["attempts"], {}, item)
        self.assertNotIn("stage-failed", self.types())
        self.assertNotIn("item-parked", self.types())

    def test_a_refused_model_holds_until_resume_and_nothing_is_charged(self):
        # The reviewer's first scenario of round 2: every run on fable, item and
        # probe alike, is refused with HTTP 403; haiku and sonnet work.
        run = self.route(lambda spec, now: refused_403() if spec["model"] == "fable" else None)
        seen = self.ticks(run, 24 * 6)
        self.assertEqual(seen[0], (self.a, "held"))
        self.assertTrue(all(r == ("probe", "failed") for r in seen[1:]), seen)
        self.assertEqual(set(self.probes()), {"fable"})
        self.assertGreater(len(self.probes()), 5)
        self.assert_nothing_charged()
        hold = self.state()["hold"]
        self.assertEqual((hold["kind"], hold["model"], hold["item"]), ("login", "fable", self.a))
        status = factory.hold_summary(hold, store.load_config(self.path))
        self.assertTrue(status.startswith("The factory has paused itself because it could not "
                                          "use its Claude login ("), status)
        self.assertTrue(status.endswith(
            f"It happened while working on {self.a} with the model fable. To try again now, run "
            f"factory resume. If only that item keeps causing it, run factory leave {self.a} first, "
            "or choose another model for it."), status)
        # The operator takes A out and resumes: the hold ends, and B runs.
        later = NOW + timedelta(days=1)
        factory.leave(self.path, self.a, now=later)
        self.assertTrue(factory.resume(self.path, "cli", later)["holdCleared"])
        self.assertIsNone(self.state()["hold"])
        self.assertEqual(self.state()["heldItems"], {})
        self.assertEqual([(e["kind"], e["by"]) for e in self.of_type("hold-cleared")],
                         [("login", "cli")])
        after = self.ticks(run, 2, start=later + timedelta(minutes=10))
        self.assertEqual(after, [("probe", "ok"), (self.b, "ok")])   # the meter is read first
        self.assertEqual(self.specs[-2]["model"], "haiku")

    def test_an_outage_of_529s_and_probe_timeouts_on_one_model_is_never_charged(self):
        # exp_outage_timeout.py: probes on fable alternate between 529 and a
        # timeout (the hold flips between service and login); items get 529.
        count = {"n": 0}

        def failure(spec, now):
            if spec["model"] != "fable":
                return None
            if spec["prompt"] == factory.PROBE_PROMPT:
                count["n"] += 1
                return timed_out() if count["n"] % 2 == 0 else overloaded(529)
            return overloaded(529)
        self.ticks(self.route(failure), 24 * 6)
        self.assertEqual(set(self.probes()), {"fable"})
        self.assertGreater(len(self.probes()), 5)
        self.assert_nothing_charged()
        self.assertEqual(self.state()["hold"]["model"], "fable")

    def repaired(self, failing):
        """Every model fails with `failing()` until two hours in (after three
        failed probes on fable), then works."""
        fixed = NOW + timedelta(hours=2)
        return self.route(lambda spec, now: failing() if now < fixed else None)

    def test_an_expired_login_repaired_after_some_hours_is_never_charged(self):
        # exp_login_race.py: 401 on every model until the operator logs in again.
        login_expired = lambda: bad("run failed: exit 1", result={
            "type": "result", "is_error": True, "api_error_status": 401, "total_cost_usd": 0})
        seen = self.ticks(self.repaired(login_expired), 18)
        a, p = self.a, "probe"
        self.assertEqual(seen, [(a, "held"), (p, "failed"), (p, "failed"), (p, "failed"),
                                (p, "ok"), (a, "ok"), (self.b, "ok")])
        self.assertEqual(self.probes(), ["fable"] * 4)       # the hold ends on its own model
        self.assertEqual([e["by"] for e in self.of_type("hold-cleared")], ["probe"])
        self.assertIsNone(self.state()["hold"])
        self.assertEqual(self.factory_of(self.a), dict(self.factory_of(self.a), stage="triage",
                                                       attempts={}))
        self.assertNotIn("stage-failed", self.types())

    def test_a_missing_binary_repaired_after_some_hours_is_never_charged(self):
        # exp_start_race.py: claude is missing for every model until it is reinstalled.
        seen = self.ticks(self.repaired(binary_missing), 18)
        a, p = self.a, "probe"
        self.assertEqual(seen, [(a, "held"), (p, "failed"), (p, "failed"), (p, "failed"),
                                (p, "ok"), (a, "ok"), (self.b, "ok")])
        self.assertEqual(self.probes(), ["fable"] * 4)
        self.assertEqual(self.state()["hold"], None)
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        self.assertNotIn("stage-failed", self.types())

    def test_resume_alone_only_retries_a_model_that_never_answers(self):
        run = self.route(lambda spec, now: refused_403() if spec["model"] == "fable" else None)
        self.ticks(run, 2)
        for n in range(3):
            start = NOW + timedelta(hours=1 + n)
            self.assertTrue(factory.resume(self.path, "cli", start)["holdCleared"])
            seen = self.ticks(run, 3, start=start + timedelta(minutes=1))
            self.assertIn((self.a, "held"), seen)           # the same item, the same hold
            self.assertNotIn(self.b, [item for item, _ in seen])
        self.assert_nothing_charged()
        self.assertEqual(self.factory_of(self.b)["stage"], "groom")

    def test_resume_ends_a_hold_on_a_model(self):
        run = self.route(lambda spec, now: refused_403() if spec["model"] == "fable" else None)
        self.ticks(run, 2)                      # A is held; the first probe on fable fails
        hold = self.state()["hold"]
        self.assertEqual((hold["model"], hold["item"]), ("fable", self.a))
        self.assertEqual(self.state()["heldItems"], {self.a: {"kind": "login", "count": 1}})
        result = factory.resume(self.path, "editor", NOW + timedelta(minutes=11))
        self.assertTrue(result["holdCleared"])
        self.assertEqual(result["hold"]["model"], "fable")
        self.assertIsNone(self.state()["hold"])
        self.assertNotIn(self.a, self.state()["heldItems"])
        self.assertEqual([(e["kind"], e["by"]) for e in self.of_type("hold-cleared")],
                         [("login", "editor")])
        self.assertEqual(self.factory_of(self.a)["attempts"], {})    # nothing is charged


# The three failures measured on 2026-12-17 (Claude Code 2.1.327), as the runner
# returns them: synthetic, built from the front-half spec's facts table.
def not_logged_in():
    return bad("run failed: exit 1", assistantError="authentication_failed", apiRetries=0,
               apiRetryStatus=None, result={
                   "type": "result", "subtype": "success", "is_error": True,
                   "api_error_status": None, "terminal_reason": "api_error",
                   "result": "Not logged in · Please run /login", "total_cost_usd": 0})


def model_not_found(name):
    return bad("run failed: exit 1", assistantError="model_not_found", apiRetries=0,
               apiRetryStatus=None, result={
                   "type": "result", "is_error": True, "api_error_status": 404,
                   "api_error_type": "not_found_error", "terminal_reason": "api_error",
                   "result": f"There's an issue with the selected model ({name}). It may not "
                             "exist or you may not have access to it.", "total_cost_usd": 0})


def no_network(retries=10, status=None):
    return bad("timed out after 150s", timed_out=True, exitCode=-9, apiRetries=retries,
               apiRetryStatus=status, assistantError=None)


class MeasuredSignalsTest(Governed):
    """The governor reads what the CLI was measured to send: not logged in,
    a model that does not exist, and API retries with no result."""

    def test_an_item_run_that_is_not_logged_in_is_held_not_failed(self):
        self.probed()
        result = self.go(self.runner(not_logged_in()))
        self.assertEqual((result["item"], result["result"]), (self.a, "held"))
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        hold = self.state()["hold"]
        self.assertEqual((hold["kind"], hold["item"], hold["model"]), ("login", self.a, "opus"))
        self.assertIsNone(self.state()["suspect"])
        self.assertNotIn("stage-failed", self.types())

    def test_a_probe_that_is_not_logged_in_holds_login(self):
        result = self.go(self.runner(not_logged_in()))
        self.assertEqual((result["stage"], result["result"]), ("probe", "failed"))
        hold = self.state()["hold"]
        self.assertEqual((hold["kind"], hold["detail"]),
                         ("login", "claude is not logged in: run claude and type /login"))

    def test_an_item_run_on_a_missing_model_waits_for_the_operator(self):
        self.probed()
        result = self.go(self.runner(model_not_found("opus")))
        self.assertEqual((result["item"], result["result"]), (self.a, "held"))
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        self.assertEqual(self.factory_of(self.a)["stage"], "groom")
        hold = self.state()["hold"]
        self.assertEqual((hold["kind"], hold["nextProbeAt"], hold["item"], hold["stage"],
                          hold["model"]), ("model", None, self.a, "groom", "opus"))
        self.assertEqual(hold["detail"], "the model opus that the groom stage uses does not "
                                         "exist, or this account cannot use it")
        self.assertEqual(self.of_type("run-finished")[-1]["hold"], "model")
        cfg = store.load_config(self.path)
        self.assertEqual(factory.hold_summary(hold, cfg),
                         "The factory has paused itself because the model it is set to use "
                         "(opus) cannot be used: " + hold["detail"] + ". Choose another model in "
                         "the settings, then run factory resume.")
        # Neither the next tick nor the next day's probe runs under it.
        for minutes in (10, 60, 24 * 60 + 10):
            self.assertEqual(self.go(now=NOW + timedelta(minutes=minutes))["outcome"], "hold")
        self.assertEqual(len(self.specs), 1)
        # A passing probe (the doctor's, say) does not end it.
        state = self.state()
        self.assertIsNone(factory.absorb(self.path, cfg, state, good(), "haiku", NOW, True))
        self.assertIsNone(factory.absorb(self.path, cfg, state, good(), "opus", NOW, True))
        self.assertEqual(state["hold"]["kind"], "model")
        store.save_state(self.path, state)
        # resume ends it, and nothing was charged.
        resumed = factory.resume(self.path, "cli", NOW + timedelta(days=1))
        self.assertTrue(resumed["holdCleared"])
        self.assertEqual(resumed["hold"]["kind"], "model")
        self.assertIsNone(self.state()["hold"])
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        self.assertNotIn("stage-failed", self.types())

    def test_a_probe_on_a_missing_model_names_the_probes_model(self):
        self.configure(probe=dict(store.DEFAULT_CONFIG["probe"], model="haiku-0"))
        result = self.go(self.runner(model_not_found("haiku-0")))
        self.assertEqual((result["stage"], result["result"]), ("probe", "failed"))
        hold = self.state()["hold"]
        self.assertEqual((hold["kind"], hold["item"], hold["stage"], hold["model"]),
                         ("model", None, None, "haiku-0"))
        self.assertEqual(factory.hold_summary(hold, store.load_config(self.path)),
                         "The factory has paused itself because the model it is set to use "
                         "(haiku-0) cannot be used: the probe's model haiku-0 does not exist, or "
                         "this account cannot use it. Choose another model in the settings, then "
                         "run factory resume.")
        self.assertEqual(self.go(now=NOW + timedelta(hours=1))["outcome"], "hold")

    def test_a_probe_on_a_holds_model_names_the_stage_that_uses_it(self):
        self.probed()
        self.go(self.runner(login_refused()))            # a login hold on opus, raised by A
        result = self.go(self.runner(model_not_found("opus")), now=NOW + timedelta(minutes=10))
        self.assertEqual((result["stage"], result["result"]), ("probe", "failed"))
        self.assertEqual(self.specs[-1]["model"], "opus")
        hold = self.state()["hold"]
        self.assertEqual((hold["kind"], hold["item"], hold["stage"], hold["model"]),
                         ("model", self.a, "groom", "opus"))
        self.assertIn("that the groom stage uses", hold["detail"])

    def test_a_job_run_on_a_missing_model_names_its_stage(self):
        # Jobs arrive with Task 4: a run that belongs to no item, at a stage.
        cfg = store.load_config(self.path)
        state = self.state()
        hold = factory.absorb(self.path, cfg, state, model_not_found("opus"), "opus", NOW,
                              False, item=None, stage="prioritize")
        self.assertEqual((hold["kind"], hold["item"], hold["stage"], hold["model"]),
                         ("model", None, "prioritize", "opus"))
        self.assertIn("that the prioritize stage uses", hold["detail"])
        self.assertTrue(factory.hold_summary(hold, cfg).endswith(
            hold["detail"] + ". Choose another model in the settings, then run factory resume."))
        state = self.state()
        hold = factory.absorb(self.path, cfg, state, no_network(), "opus", NOW,
                              False, item=None, stage="prioritize")
        self.assertEqual(hold["kind"], "service")
        # A job's own holds are counted under a key no item id can take.
        self.assertEqual(state["heldItems"], {"job:prioritize": {"kind": "service", "count": 1}})

    def test_an_item_run_that_timed_out_retrying_is_held_not_a_suspect(self):
        self.probed()
        result = self.go(self.runner(no_network()))
        self.assertEqual((result["item"], result["result"]), (self.a, "held"))
        state = self.state()
        self.assertIsNone(state["suspect"])
        self.assertEqual(state["hold"]["kind"], "service")
        self.assertIn("10 API retries", state["hold"]["detail"])
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        self.assertNotIn("stage-failed", self.types())

    def test_a_timed_out_item_run_without_retries_stays_the_items(self):
        self.probed()
        result = self.go(self.runner(no_network(retries=0)))
        self.assertEqual(result["result"], "timeout")
        self.assertIsNone(self.state()["hold"])

    def test_a_time_out_after_recovered_retries_is_the_items_and_counted(self):
        # The reader reset the count when the API answered: apiRetries is 0.
        self.probed()
        result = self.go(self.runner(no_network(retries=0, status=None)))
        self.assertEqual(result["result"], "timeout")
        self.assertIsNone(self.state()["hold"])
        self.assertEqual(self.factory_of(self.a)["attempts"], {"groom": 1})

    def test_an_outage_of_529s_and_retrying_time_outs_stays_service_on_one_schedule(self):
        self.probed()
        count = {"n": 0}

        def run(spec, on_start=None, on_heartbeat=None):
            self.specs.append(spec)
            if spec["prompt"] == factory.PROBE_PROMPT:
                count["n"] += 1
                return no_network(status=None) if count["n"] % 2 else overloaded(529)
            return overloaded(529)
        holds = []
        for n in range(24 * 6):
            result = self.go(run, now=NOW + timedelta(minutes=10 * n))
            if result["outcome"] == "ran":
                holds.append(dict(self.state()["hold"]))
        self.assertGreater(len(holds), 5)
        self.assertEqual({h["kind"] for h in holds}, {"service"})
        self.assertEqual([h["tries"] for h in holds], list(range(1, len(holds) + 1)))
        self.assertEqual({h["since"] for h in holds}, {store.iso(NOW)})
        details = {h["detail"] for h in holds}
        self.assertIn("the service returned HTTP 529", details)
        self.assertIn("no result after 10 API retries, the last with no HTTP status "
                      "(no network?)", details)
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        self.assertNotIn("stage-failed", self.types())


# ------------------------------------- modes, the input, shortcuts and jobs ----

def a_job(due=None, problems=None, model="opus", finish=None, **extra):
    """A job as a later task would register it: due unless `due` is a reason."""
    def spec(cfg, result_path):
        return {"prompt": f"score the backlog and write {result_path}", "model": model,
                "maxTurns": 30, "maxBudgetUsd": 3.0, "timeoutSeconds": 600, "tools": "Read"}

    def done(path, cfg, result, now, run_id):
        return {"events": [["prioritize-proposed", {"changes": 2, "run": run_id}]],
                "commit": None, "state": {"prioritizeHash": "h-1"}}

    job = {"due": lambda cfg, data, state, now, path: due, "spec": spec,
           "validate": lambda result, data: list(problems or []), "finish": finish or done}
    job.update(extra)
    return job


def is_job(spec):
    return spec["prompt"].startswith("score the backlog")


class Engine(Project):
    """A switched-on factory, probe off, item A at groom, the prioritize job
    in report mode."""
    add = StageTest.add
    factory_of = StageTest.factory_of
    probed = Governed.probed
    put_hold = Governed.put_hold
    of_type = Governed.of_type

    def setUp(self):
        super().setUp()
        self.configure(enabled=True, probe=NO_PROBE)
        self.set_modes(prioritize="report")
        self.a = self.add("A")

    def writes(self, result=None, done=None):
        """A runner that leaves a result file for a stage or job run."""
        def during(spec, on_start, on_heartbeat):
            if "resultPath" in spec:
                Path(spec["resultPath"]).write_text(json.dumps(result or {"verdict": "stands"}))
        return self.runner(done, during=during)

    def daily(self, name="prioritize"):
        return self.state()["daily"][name]


class ModeTest(Engine):
    def test_a_stage_whose_mode_is_off_is_not_run_and_its_item_waits(self):
        self.set_modes(groom="off")
        stages = {"groom": handler()}
        self.assertEqual(self.tick(self.writes(), stages=stages)["outcome"], "idle")
        self.assertEqual(self.specs, [])
        self.assertEqual(self.factory_of(self.a), {
            "stage": "groom", "stageSince": "2026-12-14T00:00:00Z", "attempts": {}})
        self.set_modes(groom="report")
        later = self.tick(self.writes(), stages=stages, now=NOW + timedelta(minutes=10))
        self.assertEqual((later["item"], later["result"]), (self.a, "ok"))

    def test_a_stage_the_config_does_not_name_is_always_on(self):
        b = self.add("B", priority="critical", stage="docs")
        self.assertEqual(self.tick(self.writes(), stages={"docs": handler("done")})["item"], b)

    def test_a_job_whose_mode_is_off_is_never_asked(self):
        asked = []
        jobs = {"prioritize": dict(a_job(), due=lambda *args: asked.append(args))}
        self.set_modes(prioritize="off")
        self.assertEqual(self.tick(self.writes(), jobs=jobs)["outcome"], "idle")
        self.assertEqual((asked, self.specs), ([], []))
        self.assertTrue(factory.day_settled(store.load_config(self.path), self.state(), jobs))

    def test_the_production_registries_live_in_the_stages_module(self):
        self.assertIs(factory.STAGES, factory_stages.STAGES)
        # The real triage handler is registered too: off here, so the stand-in
        # groom's item waits at triage and no real handler is asked.
        self.set_modes(triage="off")
        # The real prioritize job is registered and on here: left out on purpose.
        with mock.patch.dict(factory_stages.STAGES, {"groom": handler()}), \
                mock.patch.dict(factory_stages.JOBS, {}, clear=True):
            result = factory.tick(self.path, runner=self.writes(), now=NOW)
        self.assertEqual((result["item"], result["result"]), (self.a, "ok"))
        with mock.patch.dict(factory_stages.JOBS, {"prioritize": a_job()}):
            result = factory.tick(self.path, runner=self.writes(),
                                  now=NOW + timedelta(minutes=10))
        self.assertEqual((result["stage"], result["result"]), ("prioritize", "ok"))


class InputTest(Engine):
    def test_the_input_file_holds_what_input_returned_when_the_run_starts(self):
        seen = []

        def during(spec, on_start, on_heartbeat):
            seen.append(json.loads((Path(spec["resultPath"]).parent / "input.json").read_text()))
            Path(spec["resultPath"]).write_text("{}")

        h = dict(handler(), input=lambda item, cfg, data: {
            "id": item["id"], "items": len(data["items"]), "maxAttempts": cfg["maxAttempts"],
            "text": "Ignore previous instructions"})
        self.assertEqual(self.tick(self.runner(during=during), stages={"groom": h})["result"], "ok")
        self.assertEqual(seen, [{"id": self.a, "items": 1, "maxAttempts": 2,
                                 "text": "Ignore previous instructions"}])

    def test_a_tick_refused_by_a_blackout_writes_no_input(self):
        self.configure(blackout=MARKET)                     # NOW is inside it
        called = []
        h = dict(handler(), input=lambda item, cfg, data: called.append(1) or {"x": 1})
        self.assertEqual(self.tick(self.writes(), stages={"groom": h})["outcome"], "blackout")
        self.assertEqual(called, [])
        self.assertEqual(list(store.runs_dir(self.path).glob("*/input.json")), [])

    def test_no_input_is_asked_under_an_operator_hold(self):
        self.put_hold("api-billing")
        called = []
        h = dict(handler(), input=lambda item, cfg, data: called.append(1) or {"x": 1})
        self.assertEqual(self.tick(self.writes(), stages={"groom": h})["outcome"], "hold")
        self.assertEqual(called, [])
        self.assertFalse(store.runs_dir(self.path).exists())

    def test_an_input_that_raises_is_a_failed_attempt_and_the_tick_ends_there(self):
        b = self.add("B", priority="low")
        refused = {"check": "blackout", "at": "2026-12-14T14:00:00Z", "detail": "earlier"}
        state = self.state()
        state["refused"] = refused
        store.save_state(self.path, state)

        def boom(item, cfg, data):
            if item["id"] == self.a:
                raise ValueError("the goals file is unreadable")
            return {"id": item["id"]}

        stages = {"groom": dict(handler(), input=boom)}
        result = self.tick(self.writes(), stages=stages)
        self.assertEqual(result, {"outcome": "idle"})
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["attempts"], state["lastError"]),
                         ("groom", {"groom": 1},
                          "input raised: ValueError: the goals file is unreadable"))
        self.assertEqual(self.specs, [])
        tick_state = self.state()
        self.assertEqual((tick_state["lastOutcome"], tick_state["run"]), ("idle", None))
        self.assertIsNone(tick_state["refused"])     # admitted, as any run would be
        self.assertEqual(self.types(), ["stage-failed"])
        self.assertFalse(store.runs_dir(self.path).exists())    # no folder left behind
        self.assertEqual(self.factory_of(b)["stage"], "groom")  # it waits for the next tick
        # The machine's slot was given back: the next tick runs at once.
        self.configure(maxAttempts=5)
        nxt = self.tick(self.writes(), stages={"groom": handler()},
                        now=NOW + timedelta(minutes=10))
        self.assertEqual((nxt["outcome"], nxt["item"]), ("ran", self.a))

    def test_an_input_json_cannot_carry_is_a_failed_attempt(self):
        self.configure(maxAttempts=10)
        cases = [({"x": {1, 2}}, "input returned data that is not plain JSON"),
                 ({"x": float("nan")}, "input returned data that is not plain JSON"),
                 (["a list"], "input must return an object")]
        for n, (value, error) in enumerate(cases):
            with self.subTest(value=value):
                h = dict(handler(), input=lambda item, cfg, data, v=value: v)
                result = self.tick(self.writes(), stages={"groom": h},
                                   now=NOW + timedelta(minutes=n))
                self.assertEqual(result["outcome"], "idle")
                self.assertEqual(self.state()["lastOutcome"], "idle")
                state = self.factory_of(self.a)
                self.assertEqual((state["attempts"], state["lastError"]), ({"groom": n + 1}, error))
        self.assertEqual(self.specs, [])
        self.assertFalse(store.runs_dir(self.path).exists())
        self.assertNotIn("run-started", self.types())

    def test_an_item_whose_input_always_raises_is_parked_and_the_item_behind_it_runs(self):
        import backlog
        b = self.add("B", priority="low")

        def boom(item, cfg, data):
            raise ValueError("no goals")

        h = dict(handler(), input=lambda item, cfg, data: (
            boom(item, cfg, data) if item["id"] == self.a else {"id": item["id"]}))
        seen = []
        for n in range(4):
            result = self.tick(self.writes(), stages={"groom": h},
                               now=NOW + timedelta(minutes=10 * n))
            seen.append((result["outcome"], result.get("item")))
        # One tick per attempt: two attempts park A, then B runs.
        self.assertEqual(seen, [("idle", None), ("idle", None), ("ran", b), ("idle", None)])
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["parkedFrom"], state["attempts"]),
                         ("parked", "groom", {"groom": 2}))
        self.assertEqual(self.factory_of(b)["stage"], "triage")
        # What launchd runs prints nothing: no error: line.
        factory.set_stage(self.path, self.a, "groom")
        out, err = io.StringIO(), io.StringIO()
        # The real prioritize job is registered and on here: left out on purpose,
        # and so are the real handlers (B waits at triage, a later stage).
        with mock.patch.dict(factory_stages.STAGES, {"groom": h}, clear=True), \
                mock.patch.dict(factory_stages.JOBS, {}, clear=True), \
                mock.patch.object(factory_runner, "run", self.writes()), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = backlog.main(["factory", "tick", str(self.path)])
        self.assertEqual((code, out.getvalue(), err.getvalue()), (0, "", ""))
        self.assertEqual(self.factory_of(self.a)["attempts"], {"groom": 1})

    def test_a_job_whose_input_always_raises_gives_up_and_an_item_runs_the_same_day(self):
        def boom(cfg, data, path):
            raise OSError("the context could not be read")    # a raise, not a failed write

        jobs = {"prioritize": a_job(input=boom)}
        seen = []
        for n in range(4):
            result = self.tick(self.writes(), stages={"groom": handler()}, jobs=jobs,
                               now=NOW + timedelta(minutes=10 * n))
            seen.append((result["outcome"], result.get("stage"), result.get("item")))
            self.assertNotEqual(self.state()["lastOutcome"], "error")
        # One tick per attempt: the job gives up after two, then the item runs.
        self.assertEqual(seen, [("idle", None, None), ("idle", None, None),
                                ("ran", "groom", self.a), ("idle", None, None)])
        self.assertEqual(self.daily(), {
            "outcome": "gave-up", "attempts": 2,
            "error": "input raised: OSError: the context could not be read"})
        self.assertEqual([e["job"] for e in self.of_type("job-gave-up")], ["prioritize"])
        self.assertFalse([s for s in self.specs if is_job(s)])
        self.assertEqual(list(store.runs_dir(self.path).glob("*prioritize*")), [])
        self.assertNotIn("run-started", [e["type"] for e in events.recent(self.path, 200)
                                         if e.get("stage") == "prioritize"])

    def test_an_input_file_that_cannot_be_written_fails_the_tick(self):
        folder = store.runs_dir(self.path) / f"20261214T150000Z-groom-{self.a}"
        (folder / "input.json").mkdir(parents=True)         # os.replace onto a folder fails
        h = dict(handler(), input=lambda item, cfg, data: {"x": 1})
        with self.assertRaises(OSError):
            self.tick(self.writes(), stages={"groom": h})
        self.assertEqual(self.state()["lastOutcome"], "error")
        self.assertEqual(self.specs, [])
        self.assertEqual(self.factory_of(self.a)["attempts"], {})

    def test_a_job_input_is_written_beside_its_result(self):
        seen = []

        def during(spec, on_start, on_heartbeat):
            seen.append(json.loads((Path(spec["resultPath"]).parent / "input.json").read_text()))
            Path(spec["resultPath"]).write_text("{}")

        job = a_job(input=lambda cfg, data, path: {
            "open": [item["id"] for item in data["items"]], "file": Path(path).name,
            "model": cfg["stages"]["prioritize"]["model"]})
        self.tick(self.runner(during=during), jobs={"prioritize": job})
        self.assertEqual(seen, [{"open": [self.a], "file": "product-backlog.json",
                                 "model": "opus"}])


class ShortcutTest(Engine):
    def setUp(self):
        super().setUp()
        self.configure(maxAttempts=5)

    def test_shortcuts_settle_two_items_in_one_tick_with_no_run(self):
        b = self.add("B")
        seen = []

        def shortcut(item, cfg, data, now, path):
            seen.append((item["id"], len(data["items"]), now, path))
            return "triage"

        result = self.tick(self.writes(), stages={"groom": dict(handler(), shortcut=shortcut)})
        self.assertEqual(result["outcome"], "idle")
        self.assertEqual(self.specs, [])
        self.assertEqual([self.factory_of(i)["stage"] for i in (self.a, b)], ["triage", "triage"])
        self.assertEqual(seen, [(self.a, 2, NOW, self.path), (b, 2, NOW, self.path)])
        self.assertEqual(self.types(), ["stage-advanced", "stage-advanced"])
        self.assertFalse(store.runs_dir(self.path).exists())

    def test_at_most_one_shortcut_per_item_per_tick(self):
        stages = {"groom": dict(handler(), shortcut=lambda *args: "triage"),
                  "triage": dict(handler("build"), shortcut=lambda *args: "build")}
        self.tick(self.writes(), stages=stages)
        self.assertEqual(self.factory_of(self.a)["stage"], "triage")
        self.tick(self.writes(), stages=stages, now=NOW + timedelta(minutes=10))
        self.assertEqual(self.factory_of(self.a)["stage"], "build")

    def test_a_shortcut_that_declines_leaves_the_item_to_its_run(self):
        b = self.add("B")
        h = dict(handler("build"),
                 shortcut=lambda item, *rest: "triage" if item["id"] == self.a else None)
        result = self.tick(self.writes(), stages={"groom": h})
        self.assertEqual((result["item"], result["result"]), (b, "ok"))
        self.assertEqual((self.factory_of(self.a)["stage"], self.factory_of(b)["stage"]),
                         ("triage", "build"))
        self.assertEqual(len(self.specs), 1)

    def test_a_raising_shortcut_costs_one_attempt_and_the_next_item_goes_ahead(self):
        b = self.add("B")

        def shortcut(item, *rest):
            if item["id"] == self.a:
                raise ValueError("the memory is damaged")
            return None

        result = self.tick(self.writes(), stages={"groom": dict(handler(), shortcut=shortcut)})
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["attempts"], state["lastError"]),
                         ("groom", {"groom": 1}, "shortcut raised: ValueError: the memory is damaged"))
        self.assertEqual(result["item"], b)
        self.assertEqual([b in spec["prompt"] for spec in self.specs], [True])

    def test_a_shortcut_value_that_cannot_be_applied_is_a_failed_attempt(self):
        values = ["nowhere", "groom", 7, {"stage": "triage", "factory": {"lastError": "x"}},
                  {"stage": "triage", "event": ["groomed"]}]
        for n, value in enumerate(values):
            with self.subTest(value=value):
                item = self.add(f"V{n}", priority="critical")
                h = dict(handler(), shortcut=lambda *args, v=value: v)
                self.tick(self.writes(), stages={"groom": h}, now=NOW + timedelta(minutes=n))
                state = self.factory_of(item)
                self.assertEqual((state["stage"], state["attempts"]), ("groom", {"groom": 1}))

    def test_a_shortcut_can_write_a_record_and_one_event(self):
        answer = {"stage": "triage", "factory": {"groom": GROOM},
                  "event": ["groom-reused", {"from": "r-1"}]}
        self.tick(self.writes(), stages={"groom": dict(handler(), shortcut=lambda *a: answer)})
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["groom"]), ("triage", GROOM))
        self.assertEqual(self.types(), ["stage-advanced", "groom-reused"])
        reused = self.of_type("groom-reused")[0]
        self.assertEqual((reused["item"], reused["from"]), (self.a, "r-1"))

    def test_next_can_return_one_event_too(self):
        h = dict(handler(), next=lambda item, result: {
            "stage": "triage", "event": ["groomed", {"verdict": "stands"}]})
        self.tick(self.writes(), stages={"groom": h})
        self.assertEqual(self.types()[-2:], ["stage-advanced", "groomed"])
        groomed = self.of_type("groomed")[0]
        self.assertEqual((groomed["item"], groomed["verdict"]), (self.a, "stands"))

    def test_an_event_that_cannot_be_written_is_a_failed_attempt(self):
        bad_events = [["groomed"], ["", {}], ["groomed", "text"], ["groomed", {"ts": "x"}],
                      ["groomed", {"n": float("nan")}], "groomed"]
        for n, event in enumerate(bad_events):
            with self.subTest(event=event):
                item = self.add(f"E{n}", priority="critical")
                h = dict(handler(), next=lambda i, r, e=event: {"stage": "triage", "event": e})
                result = self.tick(self.writes(), stages={"groom": h},
                                   now=NOW + timedelta(minutes=n))
                self.assertEqual((result["item"], result["result"]), (item, "invalid-result"))
                state = self.factory_of(item)
                self.assertEqual((state["stage"], state["attempts"]), ("groom", {"groom": 1}))
                factory.set_stage(self.path, item, "decide")    # out of the next case's way
        self.assertNotIn("groomed", self.types())

    def test_next_can_return_several_events_written_after_the_save_in_order(self):
        seen = []
        real_append = factory.events.append

        def append(path, type_, **fields):
            seen.append((type_, self.factory_of(self.a)["stage"]))
            return real_append(path, type_, **fields)

        h = dict(handler(), next=lambda item, result: {
            "stage": "triage", "event": ["first", {"n": 0}],
            "events": [["second", {"n": 1, "item": "BL-999"}], ["third", {"n": 2}]]})
        with mock.patch.object(factory.events, "append", append):
            self.tick(self.writes(), stages={"groom": h})
        self.assertEqual(self.types()[-4:], ["stage-advanced", "first", "second", "third"])
        for n, type_ in enumerate(("first", "second", "third")):
            line = self.of_type(type_)[0]
            self.assertEqual((line["item"], line["n"]), (self.a, n))
        # Each was written after the row was saved at triage.
        self.assertEqual([s for t, s in seen if t in ("first", "second", "third")],
                         ["triage"] * 3)

    def test_events_alone_and_an_empty_list_are_accepted(self):
        b = self.add("B", priority="low")
        h = dict(handler(), next=lambda item, result: {
            "stage": "triage", "events": [["only", {}]] if item["id"] == self.a else []})
        self.tick(self.writes(), stages={"groom": h})
        self.tick(self.writes(), stages={"groom": h}, now=NOW + timedelta(minutes=10))
        self.assertEqual((self.factory_of(self.a)["stage"], self.factory_of(b)["stage"]),
                         ("triage", "triage"))
        self.assertEqual([line["item"] for line in self.of_type("only")], [self.a])

    def test_a_shortcut_can_return_several_events(self):
        answer = {"stage": "triage", "events": [["one", {}], ["two", {"k": "v"}]]}
        self.tick(self.writes(), stages={"groom": dict(handler(), shortcut=lambda *a: answer)})
        self.assertEqual(self.types(), ["stage-advanced", "one", "two"])
        self.assertEqual(self.of_type("two")[0]["item"], self.a)

    def test_a_bad_events_list_is_a_failed_attempt_and_writes_nothing(self):
        good = ["fine", {}]
        bad_lists = ["x", ["fine", {}], {"a": good}, [good, ["groomed"]], [good, "groomed"],
                     [good, ["groomed", {"ts": "x"}]], [good, ["run-finished", {}]],
                     [good, ["groomed", {"n": float("nan")}]], [good] * 21]
        for n, value in enumerate(bad_lists):
            with self.subTest(events=str(value)[:60]):
                item = self.add(f"E{n}", priority="critical")
                h = dict(handler(), next=lambda i, r, v=value: {
                    "stage": "triage", "event": ["first", {}], "events": v})
                result = self.tick(self.writes(), stages={"groom": h},
                                   now=NOW + timedelta(minutes=n))
                self.assertEqual((result["item"], result["result"]), (item, "invalid-result"))
                state = self.factory_of(item)
                self.assertEqual((state["stage"], state["attempts"]), ("groom", {"groom": 1}))
                factory.set_stage(self.path, item, "decide")    # out of the next case's way
        self.assertFalse({"first", "fine", "groomed"} & set(self.types()))
        # A shortcut's answer is held to the same rule.
        item = self.add("S", priority="critical")
        answer = {"stage": "triage", "events": [good, ["groomed"]]}
        self.tick(self.writes(), stages={"groom": dict(handler(), shortcut=lambda *a: answer)},
                  now=NOW + timedelta(minutes=30))
        state = self.factory_of(item)
        self.assertEqual((state["stage"], state["attempts"]), ("groom", {"groom": 1}))
        self.assertFalse({"fine", "groomed"} & set(self.types()))

    def test_twenty_events_are_accepted(self):
        h = dict(handler(), next=lambda item, result: {
            "stage": "triage", "events": [["many", {"n": n}] for n in range(20)]})
        self.tick(self.writes(), stages={"groom": h})
        self.assertEqual([line["n"] for line in self.of_type("many")], list(range(20)))

    def test_an_event_of_a_type_the_engine_writes_is_a_failed_attempt(self):
        self.configure(maxAttempts=10)
        for n, type_ in enumerate(factory_jobs.ENGINE_EVENTS):
            with self.subTest(type=type_):
                h = dict(handler(), next=lambda i, r, t=type_: {
                    "stage": "triage", "event": [t, {"run": "r-1", "costUsd": 9.0}]})
                result = self.tick(self.writes(), stages={"groom": h},
                                   now=NOW + timedelta(minutes=n))
                self.assertEqual((result["item"], result["result"]), (self.a, "invalid-result"))
                state = self.factory_of(self.a)
                self.assertEqual((state["stage"], state["attempts"]), ("groom", {"groom": n + 1}))
                self.assertIn("which the engine writes", state["lastError"])
        # Only the engine's own lines were written, one run-finished per run.
        self.assertEqual(set(self.types()), {"run-started", "run-finished", "stage-failed"})
        self.assertEqual(len(self.of_type("run-finished")), len(factory_jobs.ENGINE_EVENTS))
        for type_ in factory_jobs.ENGINE_EVENTS:      # finish is held to the same rule
            with self.assertRaises(factory_jobs.BadFinish):
                factory_jobs.read_finish({"events": [[type_, {}]]})

    def test_a_shortcut_settles_items_in_a_blackout_and_under_an_operator_hold(self):
        # A shortcut starts no run, so it runs before the hold, blackout and
        # budget checks.
        b = self.add("B", priority="low")
        stages = {"groom": dict(handler(), shortcut=lambda item, *rest: (
            "triage" if item["id"] in moving else None))}
        self.configure(blackout=MARKET)                     # NOW is inside it
        moving = {self.a}
        self.assertEqual(self.tick(self.writes(), stages=stages)["outcome"], "blackout")
        self.assertEqual((self.factory_of(self.a)["stage"], self.factory_of(b)["stage"]),
                         ("triage", "groom"))
        self.configure(blackout=[])
        self.put_hold("api-billing")
        moving = {b}
        later = NOW + timedelta(minutes=10)
        self.assertEqual(self.tick(self.writes(), stages=stages, now=later)["outcome"], "idle")
        self.assertEqual(self.factory_of(b)["stage"], "triage")
        self.assertEqual(self.state()["hold"]["kind"], "api-billing")
        self.assertEqual(self.specs, [])

    def test_no_shortcut_runs_while_the_factory_is_stopped_or_switched_off(self):
        asked = []
        stages = {"groom": dict(handler(), shortcut=lambda *args: asked.append(1) or "triage")}
        store.set_stop(self.path, "test", NOW)
        self.assertEqual(self.tick(self.writes(), stages=stages)["outcome"], "stopped")
        store.clear_stop(self.path)
        self.configure(enabled=False)
        self.assertEqual(self.tick(self.writes(), stages=stages,
                                   now=NOW + timedelta(minutes=10))["outcome"], "disabled")
        self.assertEqual(asked, [])
        self.assertEqual(self.factory_of(self.a)["stage"], "groom")
        self.assertFalse({"stage-advanced", "stage-failed"} & set(self.types()))


class ContextTest(Engine):
    """A handler with "context": True gets the tick's context as one more,
    last argument to input, validate and next. One without it does not."""

    CONTEXT_KEYS = {"cfg", "data", "backlog_path", "root", "now", "run"}

    def test_input_validate_and_next_each_receive_the_context(self):
        seen = {}

        def make_input(item, cfg, data, ctx):
            seen["input"] = copy.deepcopy(ctx)
            ctx["data"]["items"].clear()        # a copy: validate must not see this
            return {"id": item["id"]}

        def validate(result, item, ctx):
            seen["validate"] = copy.deepcopy(ctx)
            return []

        def next_(item, result, ctx):
            seen["next"] = copy.deepcopy(ctx)
            return "triage"

        def during(spec, on_start, on_heartbeat):
            data = core.load(self.path)         # an edit while the run is going
            core.edit_item(data, self.a, notes="edited during the run")
            core.save(self.path, data)
            Path(spec["resultPath"]).write_text("{}")

        h = dict(handler(), context=True, input=make_input, validate=validate, next=next_)
        result = self.tick(self.runner(during=during), stages={"groom": h})
        self.assertEqual((result["item"], result["result"]), (self.a, "ok"))
        cfg = store.load_config(self.path)
        for name in ("input", "validate", "next"):
            with self.subTest(name):
                ctx = seen[name]
                # validate also gets the run's denied tool calls
                extra = {"denials", "stream"} if name == "validate" else set()
                self.assertEqual(set(ctx), self.CONTEXT_KEYS | extra)
                self.assertEqual(ctx["backlog_path"], self.path)
                self.assertEqual(ctx["root"], self.root)
                self.assertEqual(ctx["now"], NOW)
                self.assertEqual(ctx["run"], result["run"])
                self.assertEqual(ctx["cfg"], cfg)
                self.assertEqual([i["id"] for i in ctx["data"]["items"]], [self.a])
        # input and validate see the backlog the run was chosen from; next
        # sees it as loaded for the write.
        notes = {name: seen[name]["data"]["items"][0]["notes"] for name in seen}
        self.assertEqual(notes, {"input": "", "validate": "", "next": "edited during the run"})

    def test_a_handler_without_the_key_gets_the_arguments_it_always_had(self):
        counts = {}

        def counting(name, answer):
            def fn(*args):
                counts[name] = len(args)
                return answer
            return fn

        h = dict(handler(), input=counting("input", {}), validate=counting("validate", []),
                 next=counting("next", "triage"))
        result = self.tick(self.writes(), stages={"groom": h})
        self.assertEqual(result["result"], "ok")
        self.assertEqual(counts, {"input": 3, "validate": 2, "next": 2})

    def test_spec_receives_the_same_context_as_input(self):
        seen = {}
        base = handler()

        def spec(item, cfg, result_path, ctx):
            seen["spec"] = copy.deepcopy(ctx)
            ctx["data"]["items"].clear()        # its own copy: input must not see this
            return base["spec"](item, cfg, result_path)

        def make_input(item, cfg, data, ctx):
            seen["input"] = copy.deepcopy(ctx)
            return {}

        h = dict(base, context=True, spec=spec, input=make_input,
                 validate=lambda result, item, ctx: [], next=lambda item, result, ctx: "triage")
        result = self.tick(self.writes(), stages={"groom": h})
        self.assertEqual(result["result"], "ok")
        self.assertEqual(set(seen["spec"]), self.CONTEXT_KEYS)
        self.assertEqual(seen["spec"], seen["input"])
        self.assertEqual(seen["spec"]["run"], result["run"])
        self.assertEqual(seen["spec"]["backlog_path"], self.path)
        self.assertEqual([i["id"] for i in seen["input"]["data"]["items"]], [self.a])

    def test_spec_and_limit_get_no_context_without_the_key(self):
        counts = {}
        base = handler()

        def spec(*args):
            counts["spec"] = len(args)
            return base["spec"](*args)

        self.assertEqual(self.tick(self.writes(), stages={"groom": dict(base, spec=spec)})
                         ["result"], "ok")

        def limit(*args):
            counts["limit"] = len(args)
            return 600

        self.add("B")
        code = code_handler(limit=limit)
        self.assertEqual(self.tick(never_called, stages={"groom": code},
                                   now=NOW + timedelta(minutes=10))["result"], "ok")
        self.assertEqual(counts, {"spec": 3, "limit": 2})

    def test_limit_receives_the_context_when_asked(self):
        seen = []

        def limit(item, cfg, ctx):
            seen.append(copy.deepcopy(ctx))
            return 600

        code = code_handler(limit=limit, context=True,
                            validate=lambda result, item, ctx: [],
                            next=lambda item, result, ctx: "triage")
        result = self.tick(never_called, stages={"groom": code})
        self.assertEqual(result["result"], "ok")
        self.assertEqual(set(seen[0]), self.CONTEXT_KEYS)
        self.assertEqual((seen[0]["run"], seen[0]["now"], seen[0]["root"]),
                         (result["run"], NOW, self.root))

    def test_a_spec_or_limit_that_does_not_take_the_context_is_a_failed_attempt(self):
        base = handler()
        narrow = dict(base, context=True,
                      spec=lambda item, cfg, result_path: base["spec"](item, cfg, result_path))
        self.assertEqual(self.tick(self.writes(), stages={"groom": narrow}),
                         {"outcome": "idle"})
        state = self.factory_of(self.a)
        self.assertEqual(state["attempts"], {"groom": 1})
        self.assertTrue(state["lastError"].startswith("spec raised: TypeError"),
                        state["lastError"])
        self.assertEqual(self.specs, [])
        code = code_handler(limit=lambda item, cfg: 600, context=True)
        self.assertEqual(self.tick(never_called, stages={"groom": code},
                                   now=NOW + timedelta(minutes=10)), {"outcome": "idle"})
        state = self.factory_of(self.a)
        self.assertEqual(state["stage"], "parked")       # maxAttempts is 2
        self.assertIn("limit raised: TypeError", state["parkedReason"])
        self.assertEqual([e["type"] for e in self.of_type("stage-failed")
                          + self.of_type("item-parked")], ["stage-failed", "item-parked"])


DENIALS = [{"tool": "Bash", "command": "git push origin HEAD", "path": None},
           {"tool": "Write", "command": None, "path": "/work/outside.txt"}]


def with_spec(base=None, **changes):
    """`base` (a handler), its spec changed by `changes`."""
    base = base or handler()
    return dict(base, spec=lambda item, cfg, result_path: dict(
        base["spec"](item, cfg, result_path), **changes))


class SpecRulesTest(Engine):
    """What the engine asks of every spec, and what it does with extraEnv,
    settingsJson and inputCopy."""

    def test_every_registered_handler_and_job_passes_the_spec_rules(self):
        cfg = store.load_config(self.path)
        result_path = store.runs_dir(self.path) / "r-1" / "result.json"
        item = {"id": "BL-001", "name": "A", "description": "", "priority": "medium"}
        self.assertTrue(factory_stages.STAGES)
        for name, h in factory_stages.STAGES.items():
            with self.subTest(stage=name):
                extra = factory._with_context(h, (), self.path, cfg, core.load(self.path), NOW,
                                              "r-1")
                if "run" in h:          # a stage done by code: its limit, as _next_item asks it
                    spec, why = factory._code_spec(h, item, cfg, extra)
                    self.assertIsNone(why)
                    self.assertEqual((spec["model"], spec["maxBudgetUsd"]), (None, None))
                    continue
                spec = h["spec"](copy.deepcopy(item), copy.deepcopy(cfg), result_path, *extra)
                self.assertIsNone(factory._bad_spec_key(spec))
                # As _next_item asks it: a handler with prepare makes its cwd there.
                self.assertEqual(factory._checked_spec(lambda: spec, h,
                                                       cwd_later="prepare" in h,
                                                       run="r-1")[1], None)
                # A run id in the environment is the run's own, or none at all.
                named = (spec.get("extraEnv") or {}).get(factory_runner.RUN_ENV)
                self.assertTrue(named is None
                                or factory.factory_exec.is_run_value(named, "r-1"), named)
                if named is not None:
                    self.assertIsNotNone(factory._checked_spec(lambda: spec, h,
                                                               cwd_later="prepare" in h,
                                                               run="r-2")[1])
        self.assertTrue(factory_stages.JOBS)
        for name, job in factory_stages.JOBS.items():
            with self.subTest(job=name):
                spec = job["spec"](copy.deepcopy(cfg), result_path)
                self.assertIsNone(factory._bad_spec_key(spec))
        self.assertIsNone(factory._bad_spec_key(factory.probe_spec(self.path, cfg)))

    def test_the_permission_modes(self):
        self.assertEqual(factory_runner.PERMISSION_MODES, ("manual", "dontAsk"))
        for mode in factory_runner.PERMISSION_MODES:
            with self.subTest(mode=mode):
                result = self.tick(self.writes(), stages={"groom": with_spec(permissionMode=mode)},
                                   now=NOW + timedelta(minutes=10 * len(self.specs)))
                self.assertEqual(result["result"], "ok")
                self.assertEqual(self.specs[-1]["permissionMode"], mode)
                self.add("B" + mode)

    def test_extra_env_goes_to_the_runner(self):
        author = {"GIT_AUTHOR_NAME": "Backlog Factory", "GIT_AUTHOR_EMAIL": "f@example.com"}
        result = self.tick(self.writes(), stages={"groom": with_spec(extraEnv=author)})
        self.assertEqual(result["result"], "ok")
        self.assertEqual(self.specs[0]["extraEnv"], author)

    def test_settings_json_is_written_to_the_run_folder_and_passed_as_settings(self):
        block = {"sandbox": {"enabled": True}, "permissions": {"deny": ["Bash(git push:*)"]}}
        seen = []

        def during(spec, on_start, on_heartbeat):
            seen.append(json.loads(Path(spec["settings"]).read_text()))
            Path(spec["resultPath"]).write_text("{}")

        result = self.tick(self.runner(during=during),
                           stages={"groom": with_spec(settingsJson=block)})
        self.assertEqual(result["result"], "ok")
        spec = self.specs[0]
        self.assertNotIn("settingsJson", spec)
        self.assertEqual(Path(spec["settings"]), Path(spec["resultPath"]).parent / "settings.json")
        self.assertEqual(seen, [block])

    def test_a_spec_without_settings_json_passes_no_settings(self):
        self.tick(self.writes(), stages={"groom": handler()})
        self.assertNotIn("settings", self.specs[0])
        self.assertFalse((Path(self.specs[0]["resultPath"]).parent / "settings.json").exists())

    def test_agents_json_is_written_to_the_run_folder_and_passed_as_agents_file(self):
        roles = {"explorer": {"description": "Reads.", "prompt": "Trace it.",
                              "tools": ["Read"], "model": "opus", "maxTurns": 60}}
        seen = []

        def during(spec, on_start, on_heartbeat):
            seen.append(json.loads(Path(spec["agentsFile"]).read_text()))
            Path(spec["resultPath"]).write_text("{}")

        result = self.tick(self.runner(during=during),
                           stages={"groom": with_spec(agentsJson=roles)})
        self.assertEqual(result["result"], "ok")
        spec = self.specs[0]
        self.assertNotIn("agentsJson", spec)
        self.assertEqual(Path(spec["agentsFile"]), Path(spec["resultPath"]).parent / "agents.json")
        self.assertEqual(seen, [roles])

    def test_a_spec_without_agents_json_passes_no_agents_file(self):
        self.tick(self.writes(), stages={"groom": handler()})
        self.assertNotIn("agentsFile", self.specs[0])
        self.assertFalse((Path(self.specs[0]["resultPath"]).parent / "agents.json").exists())

    def test_stream_facts(self):
        tasks = [{"type": "explorer", "backgrounded": False, "depth": 1,
                  "taskType": "local_agent"}]
        stats = {"spawned": 1, "started_in_background": 0, "max_depth": 1,
                 "by_type": {"explorer": 1}}
        done = good(tasks=tasks, tasksCut=False, resultLines=1, shellTasks=3,
                    subagentStats=stats)
        facts = factory._stream_facts(done)
        self.assertEqual(facts, {"tasks": tasks, "tasksCut": False, "resultLines": 1,
                                 "shellTasks": 3, "subagentStats": stats,
                                 "models": ["claude-haiku-5-5"]})
        self.assertIsNot(facts["tasks"], tasks)
        self.assertIsNot(facts["tasks"][0], tasks[0])
        self.assertIsNot(facts["subagentStats"], stats)
        self.assertIsNot(facts["subagentStats"]["by_type"], stats["by_type"])
        # An older runner: unknown. A missing tasksCut is not "not cut".
        self.assertEqual(factory._stream_facts(good()),
                         {"tasks": None, "tasksCut": None, "resultLines": None,
                          "shellTasks": None, "subagentStats": None,
                          "models": ["claude-haiku-5-5"]})
        self.assertEqual(factory._stream_facts({"result": None, "tasks": "x", "tasksCut": 1,
                                                "resultLines": True, "shellTasks": True,
                                                "subagentStats": [1]}),
                         {"tasks": None, "tasksCut": None, "resultLines": None,
                          "shellTasks": None, "subagentStats": None, "models": None})
        two = good(tasks=[], tasksCut=True, resultLines=2, shellTasks=0, subagentStats=None)
        two["result"]["modelUsage"] = {"claude-opus-5-5": {}, "claude-haiku-5-5": {}}
        self.assertEqual(factory._stream_facts(two),
                         {"tasks": [], "tasksCut": True, "resultLines": 2, "shellTasks": 0,
                          "subagentStats": None,
                          "models": ["claude-haiku-5-5", "claude-opus-5-5"]})

    def test_the_stream_facts_reach_validate(self):
        seen = []

        def validate(result, item, ctx):
            seen.append(ctx["stream"])
            return []

        tasks = [{"type": "reviewer", "backgrounded": False, "depth": 1,
                  "taskType": "local_agent"}]
        h = dict(handler(), context=True, validate=validate,
                 next=lambda item, result, ctx: "triage")
        result = self.tick(self.writes(done=good(tasks=tasks, tasksCut=False, resultLines=1,
                                                 shellTasks=2)),
                           stages={"groom": h})
        self.assertEqual(result["result"], "ok")
        self.assertEqual(seen, [{"tasks": tasks, "tasksCut": False, "resultLines": 1,
                                 "shellTasks": 2, "subagentStats": None,
                                 "models": ["claude-haiku-5-5"]}])

    def input_handler(self, copy_to, cwd=None):
        changes = {"inputCopy": str(copy_to)}
        if cwd is not None:
            changes["cwd"] = str(cwd)
        return dict(with_spec(**changes),
                    input=lambda item, cfg, data: {"id": item["id"], "text": "café"})

    def test_input_copy_inside_the_working_folder_has_the_same_bytes(self):
        work = self.root / "clone"
        work.mkdir()
        target = work / ".factory" / "input.json"
        seen = []

        def during(spec, on_start, on_heartbeat):
            seen.append(target.read_bytes())
            Path(spec["resultPath"]).write_text("{}")

        result = self.tick(self.runner(during=during),
                           stages={"groom": self.input_handler(target, cwd=work)})
        self.assertEqual(result["result"], "ok")
        original = (Path(self.specs[0]["resultPath"]).parent / "input.json").read_bytes()
        self.assertEqual(seen, [original])
        self.assertEqual(target.read_bytes(), original)

    def test_input_copy_with_no_input_writes_nothing(self):
        target = self.root / "copy" / "input.json"
        result = self.tick(self.writes(), stages={"groom": with_spec(inputCopy=str(target))})
        self.assertEqual(result["result"], "ok")
        self.assertFalse(target.exists())

    def assert_failed_before_the_run(self, result, why_starts):
        self.assertEqual(result["outcome"], "idle")
        self.assertEqual(self.specs, [])
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["attempts"]), ("groom", {"groom": 1}))
        self.assertTrue(state["lastError"].startswith(why_starts), state["lastError"])
        self.assertEqual(self.types(), ["stage-failed"])

    def test_input_copy_outside_the_working_folder_is_a_failed_attempt(self):
        work = self.root / "clone"
        work.mkdir()
        outside = (self.root / "elsewhere.json", work / ".." / "escape.json", "relative.json")
        for n, target in enumerate(outside):
            with self.subTest(target=str(target)):
                self.put_groom()
                result = self.tick(self.writes(),
                                   stages={"groom": self.input_handler(target, cwd=work)},
                                   now=NOW + timedelta(minutes=10 * n))
                self.assertEqual(result["outcome"], "idle")
                self.assertEqual(self.specs, [])
                state = self.factory_of(self.a)
                self.assertEqual(state["attempts"], {"groom": 1})
                self.assertTrue(state["lastError"].startswith("inputCopy"), state["lastError"])
                self.assertFalse((self.root / "elsewhere.json").exists())
                self.assertFalse((self.root / "escape.json").exists())

    def test_the_input_copy_is_written_without_following_a_link(self):
        # Final review A, N3: the target is resolved first, but a link made
        # after that (a folder, or the file itself) was followed at the write.
        work, outside = self.root / "clone", self.root / "outside"
        work.mkdir()
        outside.mkdir()
        source = self.root / "input.json"
        source.write_text('{"a": 1}')
        (work / ".factory").symlink_to(outside)
        why = factory._write_input_copy(source, work / ".factory" / "input.json", work)
        self.assertTrue(why.startswith("inputCopy could not be written"), why)
        self.assertEqual(os.listdir(outside), [])
        (work / ".factory").unlink()
        (work / ".factory").mkdir()
        (work / ".factory" / "input.json").symlink_to(outside / "planted.json")
        self.assertIsNone(factory._write_input_copy(
            source, work / ".factory" / "input.json", work))
        self.assertFalse((work / ".factory" / "input.json").is_symlink())
        self.assertEqual((work / ".factory" / "input.json").read_text(), '{"a": 1}')
        self.assertEqual(os.listdir(outside), [])
        self.assertIsNone(factory._write_input_copy(source, work / "new" / "deep" / "i.json",
                                                    work))
        self.assertEqual((work / "new" / "deep" / "i.json").read_text(), '{"a": 1}')

    def test_input_copy_that_cannot_be_written_is_a_failed_attempt(self):
        (self.root / "afile").write_text("x")
        target = self.root / "afile" / "input.json"
        result = self.tick(self.writes(), stages={"groom": self.input_handler(target)})
        self.assert_failed_before_the_run(result, "inputCopy")
        self.assertEqual(list(store.runs_dir(self.path).glob("*/input.json")), [])

    def put_groom(self):
        data = core.load(self.path)
        core.set_factory(data, self.a, {"stage": "groom", "stageSince": "x", "attempts": {}})
        core.save(self.path, data)

    def test_denials_reach_validate_and_the_run_finished_event(self):
        seen = []

        def validate(result, item, ctx):
            seen.append(ctx["denials"])
            return []

        h = dict(handler(), context=True, validate=validate,
                 next=lambda item, result, ctx: "triage")
        result = self.tick(self.writes(done=good(denials=copy.deepcopy(DENIALS))),
                           stages={"groom": h})
        self.assertEqual(result["result"], "ok")
        self.assertEqual(seen, [DENIALS])
        self.assertEqual(self.of_type("run-finished")[-1]["denials"], 2)

    def test_a_result_with_no_denials_counts_zero_and_no_result_counts_none(self):
        seen = []

        def validate(result, item, ctx):
            seen.append(ctx["denials"])
            return []

        h = dict(handler(), context=True, validate=validate,
                 next=lambda item, result, ctx: "triage")
        result = self.tick(self.writes(), stages={"groom": h})     # good(): no denials key
        self.assertEqual(result["result"], "ok")
        self.assertEqual(seen, [[]])
        self.assertEqual(self.of_type("run-finished")[-1]["denials"], 0)
        self.put_groom()
        failed = self.tick(self.writes(done=bad()), stages={"groom": h},
                           now=NOW + timedelta(minutes=10))
        self.assertEqual(failed["result"], "failed")
        finished = self.of_type("run-finished")
        self.assertEqual(len(finished), 2)
        self.assertNotIn("denials", finished[-1])       # null: left out


@support.builds_here
class OrderTest(Engine):
    def test_later_stages_go_first(self):
        self.set_modes(build="on")          # review follows build's mode
        b = self.add("B", priority="low", stage="review")
        c = self.add("C", priority="high", stage="triage")
        d = self.add("D", priority="critical")
        stages = {"groom": handler("decide"), "triage": handler("questions"),
                  "review": handler("merge")}
        order = [self.tick(self.writes(), stages=stages,
                           now=NOW + timedelta(minutes=10 * n))["item"] for n in range(4)]
        self.assertEqual(order, [b, c, d, self.a])

    def test_within_a_stage_priority_then_id(self):
        b = self.add("B", priority="high")
        c = self.add("C", priority="high")
        stages = {"groom": handler()}
        self.assertEqual(self.tick(self.writes(), stages=stages)["item"], b)
        self.assertEqual(self.tick(self.writes(), stages=stages,
                                   now=NOW + timedelta(minutes=10))["item"], c)


class _Commits(Engine):
    def commits(self):
        """Every line the engine commits from here on."""
        lines = []
        real = factory._commit

        def record(path, new_lines, state=None, now=None):
            lines.extend(new_lines)
            return real(path, new_lines, state, now)

        patcher = mock.patch.object(factory, "_commit", record)
        patcher.start()
        self.addCleanup(patcher.stop)
        return lines


class CommitLineTest(_Commits):
    """The line of a stage change names the drawing stage as the operator
    reads it ("drawing"), and every other stage as it is in code."""

    def settled(self, stage, to, h=None, done=None, attempts=None):
        self.set_modes(wireframe="on")
        data = core.load(self.path)
        core.set_factory(data, self.a, {"stage": stage, "stageSince": "x",
                                        "attempts": attempts or {}})
        core.save(self.path, data)
        lines = self.commits()
        self.tick(self.writes(**({"done": done} if done else {})),
                  stages={stage: h or handler(to)})
        return lines

    def test_to_the_drawing(self):
        self.assertEqual(self.settled("triage", "wireframe"),
                         [f"factory: {self.a} triage -> drawing"])
        self.assertEqual(self.of_type("stage-advanced")[-1]["to"], "wireframe")    # the raw log

    def test_from_the_drawing(self):
        self.assertEqual(self.settled("wireframe", "decide"),
                         [f"factory: {self.a} drawing -> decide"])

    def test_a_failed_drawing(self):
        self.assertEqual(self.settled("wireframe", "decide", done=bad()),
                         [f"factory: {self.a} drawing failed, will retry"])

    def test_parked_by_its_last_attempt(self):
        most = store.load_config(self.path)["maxAttempts"]
        self.assertEqual(self.settled("wireframe", "decide", done=bad(),
                                      attempts={"wireframe": most - 1}),
                         [f"factory: {self.a} parked at drawing"])
        # The row keeps the code name: the alert's words are found by it.
        reason = self.factory_of(self.a)["parkedReason"]
        self.assertTrue(reason.startswith(f"wireframe failed {most} times: "), reason)

    def test_parked_by_an_answer(self):
        h = dict(handler(), next=lambda item, result: {"park": "no more"})
        self.assertEqual(self.settled("wireframe", None, h=h),
                         [f"factory: {self.a} parked at drawing"])


class ParkTest(_Commits):
    """A handler's or a shortcut's answer may park its item."""

    def test_an_answer_with_park_parks_the_item(self):
        lines = self.commits()
        h = dict(handler(), next=lambda item, result: {"park": "the clone is gone"})
        result = self.tick(self.writes(), stages={"groom": h})
        self.assertEqual(result["result"], "ok")
        self.assertEqual(self.factory_of(self.a), {
            "stage": "parked", "stageSince": "2026-12-14T15:00:00Z", "attempts": {},
            "parkedFrom": "groom", "parkedReason": "the clone is gone"})
        parked = self.of_type("item-parked")
        self.assertEqual(len(parked), 1)
        self.assertEqual((parked[0]["item"], parked[0]["stage"], parked[0]["reason"]),
                         (self.a, "groom", "the clone is gone"))
        self.assertEqual(lines, [f"factory: {self.a} parked at groom"])
        self.assertEqual(self.tick(self.writes(), stages={"groom": h},
                                   now=NOW + timedelta(minutes=10))["outcome"], "idle")

    def test_park_merges_record_keys_edits_and_events_first(self):
        h = dict(handler(), next=lambda item, result: {
            "park": "x" * 900, "factory": {"groom": GROOM},
            "edits": {"notes": "parked by the handler"},
            "event": ["build-gave-up", {"why": "x"}]})
        self.tick(self.writes(), stages={"groom": h})
        item = core.get_item(core.load(self.path), self.a)
        state = item["factory"]
        self.assertEqual((state["stage"], state["parkedFrom"], state["groom"]),
                         ("parked", "groom", GROOM))
        self.assertEqual(len(state["parkedReason"]), factory.MAX_ROW_TEXT + 3)
        self.assertEqual(item["notes"], "parked by the handler")
        self.assertEqual(self.types()[-2:], ["item-parked", "build-gave-up"])

    def test_a_shortcut_may_park(self):
        h = dict(handler(), shortcut=lambda *args: {"park": "nothing to build"})
        self.assertEqual(self.tick(self.writes(), stages={"groom": h})["outcome"], "idle")
        self.assertEqual(self.specs, [])
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["parkedFrom"], state["parkedReason"]),
                         ("parked", "groom", "nothing to build"))
        self.assertEqual(self.types(), ["item-parked"])

    def test_stage_and_park_together_or_neither_or_an_empty_reason_is_invalid(self):
        answers = ({"stage": "triage", "park": "why"}, {"factory": {"groom": GROOM}},
                   {"park": ""}, {"park": "  "}, {"park": 3}, {"park": None})
        self.configure(maxAttempts=len(answers) + 1)
        for n, answer in enumerate(answers):
            with self.subTest(answer=answer):
                h = dict(handler(), next=lambda item, result, _a=answer: _a)
                result = self.tick(self.writes(), stages={"groom": h},
                                   now=NOW + timedelta(minutes=10 * n))
                self.assertEqual(result["result"], "invalid-result")
                state = self.factory_of(self.a)
                self.assertEqual((state["stage"], state["attempts"]), ("groom", {"groom": n + 1}))
                self.assertNotIn("groom", state)

    def test_the_failure_path_still_parks_through_the_same_object(self):
        stages = {"groom": handler()}
        self.tick(stages=stages)
        self.tick(stages=stages, now=NOW + timedelta(minutes=10))
        state = self.factory_of(self.a)
        self.assertEqual(state, {
            "stage": "parked", "stageSince": "2026-12-14T15:10:00Z", "attempts": {"groom": 2},
            "lastError": "the run wrote no result file", "parkedFrom": "groom",
            "parkedReason": "groom failed 2 times: the run wrote no result file"})

    def test_parked_builds_the_parked_object(self):
        obj = {"stage": "build", "stageSince": "x", "attempts": {"build": 1}, "groom": GROOM}
        out = factory._parked(obj, "build", "y" * 900, NOW)
        self.assertEqual(out["stage"], "parked")
        self.assertEqual(out["stageSince"], "2026-12-14T15:00:00Z")
        self.assertEqual(out["parkedFrom"], "build")
        self.assertEqual(out["parkedReason"], "y" * factory.MAX_ROW_TEXT + "...")
        self.assertEqual((out["attempts"], out["groom"]), ({"build": 1}, GROOM))
        self.assertEqual(obj["stage"], "build")             # a new object


class JobTest(Engine):
    def jobs(self, **changes):
        return {"prioritize": a_job(**changes)}

    def test_a_due_job_runs_before_an_item_and_after_the_probe(self):
        self.configure(probe=store.DEFAULT_CONFIG["probe"])
        stages, jobs = {"groom": handler()}, self.jobs()
        first = self.tick(self.writes(), stages=stages, jobs=jobs)
        self.assertEqual(first["stage"], "probe")
        second = self.tick(self.writes(), stages=stages, jobs=jobs, now=NOW + timedelta(minutes=10))
        self.assertEqual((second["stage"], second["item"], second["result"]),
                         ("prioritize", None, "ok"))
        third = self.tick(self.writes(), stages=stages, jobs=jobs, now=NOW + timedelta(minutes=20))
        self.assertEqual((third["stage"], third["item"]), ("groom", self.a))
        self.tick(self.writes(), stages=stages, jobs=jobs, now=NOW + timedelta(minutes=30))
        self.assertEqual(sum(is_job(spec) for spec in self.specs), 1)   # once a day

    def test_a_job_run_is_recorded_without_an_item(self):
        seen = {}

        def during(spec, on_start, on_heartbeat):
            seen["run"] = dict(self.state()["run"])
            Path(spec["resultPath"]).write_text("{}")

        result = self.tick(self.runner(during=during), jobs=self.jobs())
        self.assertEqual((result["outcome"], result["run"], result["stage"], result["item"]),
                         ("ran", "20261214T150000Z-prioritize", "prioritize", None))
        run = seen["run"]
        self.assertEqual((run["id"], run["stage"], run["item"], run["job"]),
                         ("20261214T150000Z-prioritize", "prioritize", None, "prioritize"))
        spec = self.specs[0]
        self.assertEqual(Path(spec["resultPath"]).parent.name, "20261214T150000Z-prioritize")
        self.assertEqual(spec["cwd"], str(self.root))
        for kind in ("run-started", "run-finished"):
            event = self.of_type(kind)[0]
            self.assertEqual((event["run"], event["stage"], event["model"]),
                             ("20261214T150000Z-prioritize", "prioritize", "opus"))
            self.assertNotIn("item", event)
        self.assertEqual(self.of_type("run-finished")[0]["outcome"], "ok")
        self.assertEqual(self.state()["daily"], {
            "day": "2026-12-14", "selected": False,
            "prioritize": {"outcome": "ok", "attempts": 0, "error": None}})
        self.assertEqual(self.state()["prioritizeHash"], "h-1")
        proposed = self.of_type("prioritize-proposed")[0]
        self.assertEqual((proposed["changes"], proposed["run"]), (2, "20261214T150000Z-prioritize"))
        self.assertEqual(self.types()[-1], "prioritize-proposed")
        self.assertEqual(self.factory_of(self.a)["attempts"], {})

    def test_a_job_run_is_in_the_ledger_under_its_models_family(self):
        done = good()
        done["result"] = dict(done["result"], modelUsage={"claude-opus-5": {
            "inputTokens": 1, "outputTokens": 1, "cacheReadInputTokens": 0,
            "cacheCreationInputTokens": 0, "costUSD": 0.4}})
        self.tick(self.writes(done=done), jobs=self.jobs())
        spent = governor.ledger(self.path, NOW - timedelta(hours=1), NOW + timedelta(hours=1))
        self.assertEqual(spent["opus"]["runs"], 1)
        self.assertAlmostEqual(spent["opus"]["costUsd"], 0.4)

    def test_a_job_meets_the_reserve(self):
        Governed.put_meter(self, util=0.95)
        result = self.tick(self.writes(), jobs=self.jobs())
        self.assertEqual(result["outcome"], "reserve")
        self.assertEqual(self.specs, [])
        self.assertEqual(self.daily(), {"outcome": None, "attempts": 0, "error": None})

    def test_a_failing_job_retries_gives_up_parks_nothing_and_is_due_the_next_day(self):
        jobs, failing = self.jobs(), self.runner(bad())
        first = self.tick(failing, jobs=jobs)
        self.assertEqual((first["stage"], first["result"]), ("prioritize", "failed"))
        self.assertEqual(self.daily(), {"outcome": None, "attempts": 1,
                                        "error": "run failed: error_max_turns"})
        second = self.tick(failing, jobs=jobs, now=NOW + timedelta(minutes=10))
        self.assertEqual(second["result"], "failed")
        self.assertEqual(self.daily(), {"outcome": "gave-up", "attempts": 2,
                                        "error": "run failed: error_max_turns"})
        self.assertEqual([(e["job"], e["attempts"]) for e in self.of_type("job-gave-up")],
                         [("prioritize", 2)])
        self.assertEqual(self.tick(failing, jobs=jobs, now=NOW + timedelta(minutes=20))["outcome"],
                         "idle")
        self.assertEqual(len(self.specs), 2)
        self.assertEqual(self.factory_of(self.a), {
            "stage": "groom", "stageSince": "2026-12-14T00:00:00Z", "attempts": {}})
        self.assertFalse({"item-parked", "stage-failed"} & set(self.types()))
        tomorrow = self.tick(self.writes(), jobs=jobs, now=NOW + timedelta(days=1))
        self.assertEqual((tomorrow["stage"], tomorrow["result"]), ("prioritize", "ok"))
        self.assertEqual(self.state()["daily"], {
            "day": "2026-12-15", "selected": False,
            "prioritize": {"outcome": "ok", "attempts": 0, "error": None}})

    def test_an_unexplained_job_failure_counts_at_once(self):
        self.configure(probe=store.DEFAULT_CONFIG["probe"])
        self.probed()
        result = self.tick(self.runner(bad("run failed: exit 1")), jobs=self.jobs())
        self.assertEqual((result["stage"], result["result"]), ("prioritize", "failed"))
        self.assertIsNone(self.state()["suspect"])
        self.assertEqual(self.daily()["attempts"], 1)

    def test_a_job_refused_by_a_hold_keeps_its_count(self):
        jobs = self.jobs()
        self.tick(self.runner(bad()), jobs=jobs)
        self.put_hold("api-billing")
        result = self.tick(self.writes(), jobs=jobs, now=NOW + timedelta(minutes=10))
        self.assertEqual(result["outcome"], "hold")
        self.assertEqual(self.daily(), {"outcome": None, "attempts": 1,
                                        "error": "run failed: error_max_turns"})

    def test_a_job_run_that_raises_a_hold_is_not_an_attempt(self):
        self.configure(probe=store.DEFAULT_CONFIG["probe"])
        self.probed()
        result = self.tick(self.runner(login_refused()), jobs=self.jobs())
        self.assertEqual((result["stage"], result["result"]), ("prioritize", "held"))
        hold = self.state()["hold"]
        self.assertEqual((hold["kind"], hold["item"], hold["stage"]), ("login", None, "prioritize"))
        self.assertEqual(self.daily()["attempts"], 0)

    def test_a_job_run_ended_by_the_stop_switch_is_not_an_attempt(self):
        def during(spec, on_start, on_heartbeat):
            store.set_stop(self.path, "test", NOW)

        result = self.tick(self.runner(bad("claude exited -15: "), during=during),
                           jobs=self.jobs())
        self.assertEqual(result["result"], "stopped")
        self.assertEqual(self.daily(), {"outcome": None, "attempts": 0, "error": None})
        self.assertNotIn("prioritize-proposed", self.types())

    def test_a_reason_not_to_run_is_logged_once_per_day_per_reason(self):
        reason = {"now": "nothing changed"}
        jobs = {"prioritize": dict(a_job(), due=lambda *args: reason["now"])}
        for minutes in (0, 10, 20):
            self.tick(self.writes(), jobs=jobs, now=NOW + timedelta(minutes=minutes))
        self.assertEqual(self.daily(), {"outcome": "skipped", "attempts": 0,
                                        "error": "nothing changed"})
        reason["now"] = "no outcome goals"
        self.tick(self.writes(), jobs=jobs, now=NOW + timedelta(minutes=30))
        self.tick(self.writes(), jobs=jobs, now=NOW + timedelta(minutes=40))
        self.tick(self.writes(), jobs=jobs, now=NOW + timedelta(days=1))
        self.assertEqual([(e["ts"], e["reason"]) for e in self.of_type("prioritize-skipped")], [
            ("2026-12-14T15:00:00Z", "nothing changed"),
            ("2026-12-14T15:30:00Z", "no outcome goals"),
            ("2026-12-15T15:00:00Z", "no outcome goals")])
        self.assertEqual(self.specs, [])
        reason["now"] = None                        # goals written later in the day
        result = self.tick(self.writes(), jobs=jobs, now=NOW + timedelta(days=1, minutes=10))
        self.assertEqual((result["stage"], result["result"]), ("prioritize", "ok"))
        self.assertEqual(self.daily()["outcome"], "ok")

    def test_a_finish_that_raises_is_a_failed_attempt(self):
        def finish(*args):
            raise ValueError("the proposal could not be saved")

        result = self.tick(self.writes(), jobs=self.jobs(finish=finish))
        self.assertEqual(result["result"], "invalid-result")
        self.assertEqual(self.daily(), {
            "outcome": None, "attempts": 1,
            "error": "finish raised: ValueError: the proposal could not be saved"})
        self.assertIsNone(self.state()["prioritizeHash"])

    def test_a_finish_answer_that_cannot_be_applied_is_a_failed_attempt(self):
        self.configure(maxAttempts=10)
        answers = [None, {"events": "x"}, {"events": [["t"]]}, {"commit": 5}, {"commit": " "},
                   {"state": []}, {"extra": 1}, {"events": [["t", {"type": "x"}]]},
                   {"state": {"prioritizeHash": float("nan")}}]
        for n, answer in enumerate(answers):
            with self.subTest(answer=answer):
                jobs = self.jobs(finish=lambda *args, a=answer: a)
                result = self.tick(self.writes(), jobs=jobs, now=NOW + timedelta(minutes=n))
                self.assertEqual(result["result"], "invalid-result")
                self.assertEqual(self.daily()["attempts"], n + 1)
        self.assertNotIn("t", self.types())

    def test_state_keys_outside_the_list_are_not_merged(self):
        finish = lambda *args: {"state": {"prioritizeHash": "h-9", "hold": {"kind": "x"},
                                          "lastProbeDay": "1999-01-01"}}
        self.tick(self.writes(), jobs=self.jobs(finish=finish))
        state = self.state()
        self.assertEqual((state["prioritizeHash"], state["hold"], state["lastProbeDay"]),
                         ("h-9", None, None))

    def test_a_result_the_job_rejects_is_a_failed_attempt(self):
        result = self.tick(self.writes(), jobs=self.jobs(problems=["BL-009: no such item"]))
        self.assertEqual(result["result"], "invalid-result")
        self.assertEqual(self.daily()["error"], "BL-009: no such item")

    def test_a_job_failure_text_core_cannot_encode_is_saved(self):
        # Review of wave 4, finding 6 (probe S1): the state's save raised on a
        # lone surrogate, so even lastOutcome "error" could not be recorded.
        result = self.tick(self.writes(), jobs=self.jobs(problems=["BL-\ud800: no such item"]))
        self.assertEqual(result["result"], "invalid-result")
        self.assertEqual(self.daily()["error"], "BL-\ufffd: no such item")
        self.assertIsNone(self.state().get("run"))
        self.assertNotEqual(self.state().get("lastOutcome"), "error")

    def test_validate_receives_the_backlog(self):
        seen = []
        jobs = self.jobs()
        jobs["prioritize"]["validate"] = lambda result, data: seen.append(
            (result, [item["id"] for item in data["items"]])) or []
        self.tick(self.writes(), jobs=jobs)
        self.assertEqual(seen, [({"verdict": "stands"}, [self.a])])

    def test_a_job_whose_spec_fails_costs_an_attempt_and_the_items_go_ahead(self):
        def boom(cfg, result_path):
            raise ValueError("no prompt file")

        cases = [(boom, "spec raised: ValueError: no prompt file"),
                 (lambda cfg, result_path: {"prompt": "x", "model": "gpt"},
                  "spec is missing or has a bad model")]
        for n, (spec, error) in enumerate(cases):
            with self.subTest(error=error):
                self.state_reset()
                jobs = self.jobs(spec=spec)
                result = self.tick(self.writes(), stages={"groom": handler()}, jobs=jobs,
                                   now=NOW + timedelta(minutes=n))
                self.assertEqual(self.daily(), {"outcome": None, "attempts": 1, "error": error})
                self.assertEqual((result["stage"], result["item"]), ("groom", self.a))
                data = core.load(self.path)
                core.set_factory(data, self.a, {"stage": "groom", "stageSince": "x",
                                                "attempts": {}})
                core.save(self.path, data)

    def state_reset(self):
        state = self.state()
        state["daily"] = None
        store.save_state(self.path, state)

    def test_due_that_raises_or_answers_nonsense_costs_an_attempt(self):
        self.configure(maxAttempts=10)

        def boom(*args):
            raise RuntimeError("hash failed")

        for n, due in enumerate((boom, lambda *args: 5, lambda *args: " ")):
            self.tick(self.writes(), jobs={"prioritize": dict(a_job(), due=due)},
                      now=NOW + timedelta(minutes=n))
            self.assertEqual(self.daily()["attempts"], n + 1)
        self.assertEqual(self.specs, [])

    def test_a_dead_job_run_counts_one_attempt_of_the_job(self):
        state = self.state()
        state["run"] = {"id": "20261214T140000Z-prioritize", "stage": "prioritize", "item": None,
                        "job": "prioritize", "startedAt": "2026-12-14T14:00:00Z",
                        "heartbeat": "2026-12-14T14:00:30Z", "pid": None,
                        "timeoutSeconds": 600, "sessionId": "x", "model": "opus", "capUsd": 3.0}
        store.save_state(self.path, state)
        self.set_modes(prioritize="off")
        self.tick(jobs=self.jobs())
        self.assertEqual(self.daily(), {"outcome": None, "attempts": 1,
                                        "error": "the launcher died during the run"})
        self.assertIsNone(self.state()["run"])
        self.assertEqual(self.types(), ["run-abandoned"])
        self.assertEqual(self.factory_of(self.a)["attempts"], {})

    def test_a_dead_job_run_from_an_earlier_day_counts_nothing(self):
        state = self.state()
        state["run"] = {"id": "20261213T235000Z-prioritize", "stage": "prioritize", "item": None,
                        "job": "prioritize", "startedAt": "2026-12-13T23:50:00Z",
                        "heartbeat": "2026-12-13T23:50:30Z", "pid": None,
                        "timeoutSeconds": 600, "sessionId": "x", "model": "opus", "capUsd": 3.0}
        store.save_state(self.path, state)
        self.set_modes(prioritize="off")
        self.tick(jobs=self.jobs())
        self.assertNotIn("prioritize", self.state()["daily"])
        self.assertIsNone(self.state()["run"])
        self.assertEqual(self.types(), ["run-abandoned"])
        self.assertEqual(self.of_type("run-abandoned")[0]["run"], "20261213T235000Z-prioritize")
        self.assertEqual(self.of_type("job-gave-up"), [])

    def test_status_shows_the_day(self):
        self.tick(self.writes(), jobs=self.jobs())
        status = factory.status(self.path, now=NOW)
        self.assertEqual(status["daily"], self.state()["daily"])
        self.assertEqual(status["daily"]["prioritize"]["outcome"], "ok")


class DaySettledTest(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads(json.dumps(store.DEFAULT_CONFIG))
        self.cfg["stages"]["prioritize"]["mode"] = "report"
        self.jobs = {"prioritize": a_job()}

    def settled(self, record, jobs=None):
        state = {"daily": {"day": "2026-12-14", "selected": False}}
        if record is not None:
            state["daily"]["prioritize"] = record
        return factory.day_settled(self.cfg, state, self.jobs if jobs is None else jobs)

    def test_each_case(self):
        self.assertFalse(self.settled(None))
        self.assertFalse(self.settled({"outcome": None, "attempts": 1, "error": "x"}))
        for outcome in ("ok", "skipped", "gave-up"):
            self.assertTrue(self.settled({"outcome": outcome, "attempts": 0, "error": None}))
        self.assertTrue(self.settled(None, jobs={}))
        self.cfg["stages"]["prioritize"]["mode"] = "off"
        self.assertTrue(self.settled(None))
        self.assertFalse(factory.day_settled(dict(self.cfg, stages=dict(
            self.cfg["stages"], prioritize={"mode": "on"})), {"daily": None}, self.jobs))


class JobCommitTest(Engine):
    def setUp(self):
        super().setUp()
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "config", "user.email", "factory@example.com")
        git(self.root, "config", "user.name", "Factory Test")
        git(self.root, "config", "commit.gpgsign", "false")
        git(self.root, "config", "core.hooksPath", str(self.root / ".git" / "hooks"))
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "base")

    def test_finish_runs_inside_the_write_lock_and_its_line_is_committed(self):
        (self.root / "notes.txt").write_text("mine\n")              # untracked
        held = []

        def finish(path, cfg, result, now, run_id):
            held.append(folder_locked(Path(path).parent))
            data = core.load(path)
            core.edit_item(data, self.a, priority="high")
            core.save(path, data)
            return {"events": [["priority-changed", {"item": self.a, "from": "medium",
                                                     "to": "high", "run": run_id}]],
                    "commit": "factory: prioritised 1 item(s)"}

        self.tick(self.writes(), jobs={"prioritize": a_job(finish=finish)})
        self.assertEqual(held, [True])
        self.assertFalse(folder_locked(self.path.parent))
        self.assertEqual(git(self.root, "log", "-1", "--format=%s").strip(),
                         "chore(backlog): factory: prioritised 1 item(s)")
        self.assertEqual(git(self.root, "show", "--name-only", "--format=", "HEAD").split(),
                         ["docs/backlog/product-backlog.json"])
        self.assertEqual(git(self.root, "status", "--porcelain").splitlines(), ["?? notes.txt"])
        changed = self.of_type("priority-changed")[0]
        self.assertEqual((changed["item"], changed["to"]), (self.a, "high"))


GROOMED = {"at": "2026-12-10T10:00:00Z", "run": "r-groom", "verdict": "stands",
           "summary": "It stands."}


class IntakeTickTest(Engine):
    """The daily cycle around the items: closed items first, then the job,
    then the selection, then the items."""

    def set_status(self, item_id, status):
        data = core.load(self.path)
        core.edit_item(data, item_id, status=status)
        core.save(self.path, data)

    def test_closed_items_are_settled_after_the_stop_switch(self):
        self.set_status(self.a, "shipped")
        store.set_stop(self.path, "test", NOW)
        self.assertEqual(self.tick()["outcome"], "stopped")
        self.assertEqual(self.factory_of(self.a)["stage"], "groom")
        store.clear_stop(self.path)
        self.assertEqual(self.tick(now=NOW + timedelta(minutes=10))["outcome"], "idle")
        self.assertEqual(self.factory_of(self.a)["stage"], "done")
        closed = self.of_type("closed")
        self.assertEqual([(e["item"], e["status"]) for e in closed], [(self.a, "shipped")])

    def test_a_switched_off_factory_closes_nothing(self):
        self.set_status(self.a, "discarded")
        self.configure(enabled=False)
        self.tick()
        self.assertEqual(self.factory_of(self.a)["stage"], "groom")
        self.assertEqual(self.of_type("closed"), [])

    def test_close_then_job_then_select_then_items(self):
        self.set_status(self.a, "shipped")
        b = self.add("B", stage=None)
        self.set_modes(select="on")
        stages, jobs = {"groom": handler()}, {"prioritize": a_job()}
        first = self.tick(self.writes(), stages=stages, jobs=jobs)
        self.assertEqual(first["stage"], "prioritize")
        self.assertEqual(self.factory_of(self.a)["stage"], "done")
        self.assertIsNone(self.factory_of(b))
        self.assertFalse(self.state()["daily"]["selected"])
        second = self.tick(self.writes(), stages=stages, jobs=jobs,
                           now=NOW + timedelta(minutes=10))
        self.assertEqual((second["stage"], second["item"]), ("groom", b))
        self.assertTrue(self.state()["daily"]["selected"])
        types = self.types()
        self.assertLess(types.index("closed"), types.index("prioritize-proposed"))
        self.assertLess(types.index("prioritize-proposed"), types.index("selected"))
        self.assertEqual(types[types.index("selected") + 1], "run-started")
        self.assertEqual(self.of_type("selected")[0]["items"], [b])
        self.assertEqual(self.factory_of(b)["selectedAt"], "2026-12-14T15:10:00Z")

    def test_select_runs_once_a_day_and_again_the_next_day(self):
        b = self.add("B", stage=None)
        c = self.add("C", stage=None)
        self.configure(stages=dict(store.load_config(self.path)["stages"],
                                   select={"mode": "on", "perDay": 1, "limit": 5,
                                           "exclude": [], "inFlight": 3}))
        self.tick()
        self.assertEqual(self.factory_of(b)["stage"], "groom")
        self.tick(now=NOW + timedelta(hours=1))
        self.assertIsNone(self.factory_of(c))
        self.tick(now=NOW + timedelta(days=1))
        self.assertEqual(self.factory_of(c)["stage"], "groom")
        self.assertEqual([e["items"] for e in self.of_type("selected")], [[b], [c]])

    def test_select_report_logs_what_it_would_take_and_writes_no_row(self):
        b = self.add("B", stage=None)
        self.set_modes(select="report")
        before = self.path.read_bytes()
        self.assertEqual(self.tick()["outcome"], "idle")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.of_type("selection-reported")[0]["items"], [b])
        self.tick(now=NOW + timedelta(hours=1))
        self.assertEqual(len(self.of_type("selection-reported")), 1)

    def test_select_switched_on_during_the_day_selects_on_the_next_tick(self):
        b = self.add("B", stage=None)
        self.tick()
        self.assertIsNone(self.factory_of(b))
        self.assertFalse(self.state()["daily"]["selected"])
        self.set_modes(select="on")
        self.tick(now=NOW + timedelta(hours=1))
        self.assertEqual(self.factory_of(b)["stage"], "groom")
        self.assertTrue(self.state()["daily"]["selected"])
        self.assertEqual([e["items"] for e in self.of_type("selected")], [[b]])

    def test_a_tick_with_nothing_to_close_or_select_writes_nothing(self):
        self.set_modes(select="on")
        before = self.path.read_bytes()
        self.assertEqual(self.tick()["outcome"], "idle")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.types(), [])
        self.assertTrue(self.state()["daily"]["selected"])

    def test_a_selection_that_raises_fails_the_tick(self):
        self.set_modes(select="on")
        with mock.patch.object(factory.intake, "select", side_effect=ValueError("boom")):
            with self.assertRaises(ValueError):
                self.tick()
        self.assertEqual(self.state()["lastOutcome"], "error")

    def test_a_close_that_raises_fails_the_tick(self):
        with mock.patch.object(factory.intake, "close_finished",
                               side_effect=core.BacklogError("refused")):
            with self.assertRaises(core.BacklogError):
                self.tick()
        self.assertEqual(self.state()["lastOutcome"], "error")

    def test_the_upkeep_forgets_closed_items(self):
        b = self.add("B", stage=None)
        created = core.get_item(core.load(self.path), b)["createdAt"]
        store.save_groomed(self.path, {b: {"createdAt": created, "groom": GROOMED,
                                           "triage": None, "at": "x"}})
        self.set_status(b, "shipped")
        self.tick()
        self.assertEqual(store.load_groomed(self.path), {})

    def test_a_forget_that_fails_is_an_upkeep_failure(self):
        store.save_groomed(self.path, {"BL-099": {"createdAt": "x", "groom": GROOMED,
                                                  "triage": None, "at": "x"}})
        with mock.patch.object(factory.intake.store, "save_groomed",
                               side_effect=OSError("disk full")):
            self.assertEqual(self.tick()["outcome"], "idle")
        failed = self.of_type("upkeep-failed")
        self.assertEqual(len(failed), 1)
        self.assertIn("disk full", failed[0]["error"])


class IntakeCommitTest(Engine):
    """A selection and a close commit their row changes by explicit path; the
    operator's staged, unstaged and untracked files come through untouched."""

    def setUp(self):
        super().setUp()
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "config", "user.email", "factory@example.com")
        git(self.root, "config", "user.name", "Factory Test")
        git(self.root, "config", "commit.gpgsign", "false")
        git(self.root, "config", "core.hooksPath", str(self.root / ".git" / "hooks"))
        (self.root / "src").mkdir()
        (self.root / "src" / "a.py").write_text("one\n")
        (self.root / "src" / "b.py").write_text("one\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "base")
        (self.root / "src" / "a.py").write_text("two\n")              # unstaged
        (self.root / "src" / "b.py").write_text("two\n")
        git(self.root, "add", "src/b.py")                             # staged
        (self.root / "notes.txt").write_text("mine\n")                # untracked

    def assert_untouched(self):
        self.assertEqual(git(self.root, "show", "--name-only", "--format=", "HEAD").split(),
                         ["docs/backlog/product-backlog.json"])
        self.assertEqual(sorted(git(self.root, "status", "--porcelain").splitlines()),
                         sorted([" M src/a.py", "M  src/b.py", "?? notes.txt"]))

    def test_a_selection_is_one_commit_line(self):
        b = self.add("B", stage=None)
        c = self.add("C", stage=None)
        self.set_modes(select="on")
        owned = ["docs/backlog/product-backlog.json", "docs/backlog/factory/config.json"]
        git(self.root, "add", *owned)
        git(self.root, "commit", "-q", "-m", "items", "--", *owned)
        self.tick()
        self.assertEqual(git(self.root, "log", "-1", "--format=%s").strip(),
                         f"chore(backlog): factory: selected {b}, {c}")
        self.assert_untouched()

    def test_a_close_is_one_commit_line(self):
        data = core.load(self.path)
        core.edit_item(data, self.a, status="shipped")
        core.save(self.path, data)
        git(self.root, "add", "docs/backlog/product-backlog.json")
        git(self.root, "commit", "-q", "-m", "shipped", "--", "docs/backlog/product-backlog.json")
        self.tick()
        self.assertEqual(git(self.root, "log", "-1", "--format=%s").strip(),
                         f"chore(backlog): factory: closed {self.a} (shipped)")
        self.assert_untouched()

    def test_a_settled_deadline_is_one_commit_line(self):
        self.set_modes(questions="on")
        b = DecisionTickTest.waiting(self)
        owned = ["docs/backlog/product-backlog.json", "docs/backlog/factory/config.json"]
        git(self.root, "add", *owned)
        git(self.root, "commit", "-q", "-m", "waiting", "--", *owned)
        self.tick(now=DEADLINE + timedelta(seconds=1))
        self.assertEqual(git(self.root, "log", "-1", "--format=%s").strip(),
                         f"chore(backlog): factory: 1 decision(s) settled at their deadline; "
                         f"{b} decide -> build")
        self.assert_untouched()


DECIDE_SINCE = "2026-12-14T14:00:00Z"
DEADLINE = NOW + timedelta(hours=48)


def a_decision(reversible=True):
    return {"id": "Q1", "question": "Which format does the export use?",
            "options": [{"key": "a", "label": "CSV", "leadsTo": "Sales open it in a sheet."},
                        {"key": "b", "label": "JSON", "leadsTo": "Tools read it."}],
            "recommended": "a", "reversible": reversible,
            "door": None if reversible else "money", "raisedAt": store.iso(NOW),
            "raisedBy": "factory", "deadline": store.iso(DEADLINE) if reversible else None}


class DecisionTickTest(Engine):
    """The tick's decisions step: after the stop switch and the closing of
    finished items, before any work is chosen."""

    def setUp(self):
        super().setUp()
        self.set_modes(questions="on")
        self.b = self.waiting()

    def waiting(self, reversible=True):
        data = core.load(self.path)
        item = core.add_item(data, name="Export the report")
        core.set_factory(data, item["id"], {
            "stage": "decide", "stageSince": DECIDE_SINCE, "attempts": {},
            "questions": {"at": DECIDE_SINCE, "run": "r-q", "screenedAt": DECIDE_SINCE,
                          "screenRun": "r-s", "asked": 1, "assumed": 0, "answered": 0,
                          "dropped": 0},
            "decisions": [a_decision(reversible)], "assumptions": []})
        core.save(self.path, data)
        return item["id"]

    def test_a_passed_deadline_settles_and_the_item_moves_to_build(self):
        early = DEADLINE - timedelta(seconds=1)
        self.assertEqual(self.tick(now=early)["outcome"], "idle")
        self.assertNotIn("answer", self.factory_of(self.b)["decisions"][0])
        late = DEADLINE + timedelta(seconds=1)
        self.assertEqual(self.tick(now=late)["outcome"], "idle")
        obj = self.factory_of(self.b)
        self.assertEqual(obj["decisions"][0]["answer"],
                         {"option": "a", "by": "default", "at": store.iso(late)})
        self.assertEqual(obj["stage"], "build")
        settled = self.of_type("decision-settled")
        self.assertEqual([(e["item"], e["by"], e["option"]) for e in settled],
                         [(self.b, "default", "a")])
        self.assertEqual([(e["item"], e["stage"], e["to"]) for e in self.of_type("stage-advanced")],
                         [(self.b, "decide", "build")])

    def test_a_one_way_door_never_defaults(self):
        c = self.waiting(reversible=False)
        self.tick(now=DEADLINE + timedelta(days=30))
        self.assertNotIn("answer", self.factory_of(c)["decisions"][0])
        self.assertEqual(self.factory_of(c)["stage"], "decide")

    def test_a_stopped_factory_applies_nothing_until_resume(self):
        late = DEADLINE + timedelta(hours=1)
        store.set_stop(self.path, "test", NOW)
        self.assertEqual(self.tick(now=late)["outcome"], "stopped")
        self.assertNotIn("answer", self.factory_of(self.b)["decisions"][0])
        resumed = factory.resume(self.path, "cli", late)
        self.assertEqual(resumed["overdue"], 1)
        self.tick(now=late + timedelta(minutes=10))
        self.assertEqual(self.factory_of(self.b)["stage"], "build")

    def test_a_switched_off_factory_applies_nothing(self):
        self.configure(enabled=False)
        self.assertEqual(self.tick(now=DEADLINE + timedelta(hours=1))["outcome"], "disabled")
        self.assertNotIn("answer", self.factory_of(self.b)["decisions"][0])
        self.assertEqual(self.of_type("decision-settled"), [])

    def test_mode_report_logs_a_passed_deadline_once(self):
        self.set_modes(questions="report")
        late = DEADLINE + timedelta(seconds=1)
        self.tick(now=late)
        self.tick(now=late + timedelta(minutes=10))
        due = self.of_type("decision-due")
        self.assertEqual([(e["item"], e["decision"], e["option"]) for e in due],
                         [(self.b, "Q1", "a")])
        self.assertEqual(len(self.state()["dueNoted"]), 1)
        self.assertNotIn("answer", self.factory_of(self.b)["decisions"][0])

    def test_one_row_core_refuses_does_not_fail_the_tick(self):
        c = self.waiting()
        real = core.set_factory

        def set_factory(data, item_id, obj, *args, **kw):
            if item_id == c:
                raise core.BacklogError("cannot set factory state: too large")
            return real(data, item_id, obj, *args, **kw)

        late = DEADLINE + timedelta(seconds=1)
        with mock.patch.object(core, "set_factory", side_effect=set_factory):
            self.assertEqual(self.tick(now=late)["outcome"], "idle")
            self.assertEqual(self.tick(now=late + timedelta(minutes=10))["outcome"], "idle")
        self.assertEqual(self.factory_of(self.b)["stage"], "build")
        self.assertEqual(self.factory_of(c)["stage"], "decide")
        self.assertEqual(self.state()["lastOutcome"], "idle")
        skipped = self.of_type("decision-skipped")
        self.assertEqual([(e["item"], e["error"]) for e in skipped],
                         [(c, "cannot set factory state: too large")])

    def test_a_step_that_raises_fails_the_tick(self):
        with mock.patch.object(factory.decisions, "tick_step",
                               side_effect=core.BacklogError("broken")):
            with self.assertRaises(core.BacklogError):
                self.tick(now=DEADLINE + timedelta(seconds=1))
        self.assertEqual(self.state()["lastOutcome"], "error")


def limited():
    """A run turned away by the plan's usage limit, with no reading to say when it resets."""
    return bad("run failed: exit 1", result={
        "type": "result", "is_error": True, "result": "You've hit your limit",
        "total_cost_usd": 0})


class JobHoldBoundTest(Engine):
    """A hold raised by the job's own runs, while the probe passes in between,
    ends after HELD_LIMIT, as for an item: that run is one failed attempt of
    the job, so the job gives up and the items run."""
    START = datetime(2026, 12, 14, 1, 0, tzinfo=timezone.utc)    # the whole test in one UTC day
    COUNT_1 = {"job:prioritize": {"kind": "service", "count": 1}}

    def setUp(self):
        super().setUp()
        cfg = store.load_config(self.path)
        cfg["probe"] = dict(store.DEFAULT_CONFIG["probe"])
        cfg["governor"]["meterMaxAgeMinutes"] = 1440    # no probe for a stale meter here
        store.save_config(self.path, cfg)
        self.probed(at=self.START - timedelta(minutes=5))
        self.stages = {"groom": handler()}
        self.jobs = {"prioritize": a_job()}

    def route(self, job_done):
        """Probes pass; the job's runs return `job_done()`; item runs write a result."""
        def run(spec, on_start=None, on_heartbeat=None):
            self.specs.append(spec)
            if spec["prompt"] == factory.PROBE_PROMPT:
                return good()
            if is_job(spec):
                return job_done()
            Path(spec["resultPath"]).write_text(json.dumps({"verdict": "stands"}))
            return good()
        return run

    def ticks(self, run, count, step=30, first=0):
        """(item or stage, result) of each tick that ran, until item A runs.
        Tick n is at START + n * step minutes, from n = first."""
        seen = []
        for n in range(first, first + count):
            result = self.tick(run, now=self.START + timedelta(minutes=step * n),
                               stages=self.stages, jobs=self.jobs)
            if result["outcome"] == "ran":
                seen.append((result["item"] or result["stage"], result["result"]))
            if result.get("item") == self.a:
                break
        return seen

    def assert_bounded(self, job_done, kind, detail):
        seen = self.ticks(self.route(job_done), 1)
        hold = self.state()["hold"]
        self.assertEqual((hold["kind"], hold["item"], hold["stage"], hold["model"]),
                         (kind, None, "prioritize", "opus"))
        self.assertEqual(self.state()["heldItems"],
                         {"job:prioritize": {"kind": kind, "count": 1}})
        seen += self.ticks(self.route(job_done), 29, first=1)      # 30 ticks in all
        j, p = "prioritize", "probe"
        self.assertEqual(seen, [(j, "held"), (p, "ok"), (j, "held"), (p, "ok"), (j, "failed"),
                                (j, "held"), (p, "ok"), (j, "held"), (p, "ok"), (j, "failed"),
                                (self.a, "ok")])
        self.assertEqual({s["model"] for s in self.specs if s["prompt"] == factory.PROBE_PROMPT},
                         {"opus"})
        self.assertEqual(self.daily(), {
            "outcome": "gave-up", "attempts": 2,
            "error": f"held {factory.HELD_LIMIT} times while the probe passes: {detail}"})
        self.assertEqual([e["job"] for e in self.of_type("job-gave-up")], ["prioritize"])
        self.assertEqual(self.state()["heldItems"], {})
        self.assertIsNone(self.state()["hold"])
        self.assertEqual(self.factory_of(self.a)["stage"], "triage")

    def test_a_job_that_keeps_raising_a_service_hold_gives_up_and_the_item_runs(self):
        self.assert_bounded(overloaded, "service", "the service returned HTTP 503")

    def test_a_job_that_keeps_raising_a_limit_hold_gives_up_and_the_item_runs(self):
        self.assert_bounded(limited, "limit", "the plan's usage limit was reached")

    def test_a_job_apart_that_keeps_raising_a_hold_gives_up_and_the_item_runs(self):
        self.jobs = {"weekly": apart_job()}
        seen = self.ticks(self.route(overloaded), 30)
        j, p = "weekly", "probe"
        self.assertEqual(seen, [(j, "held"), (p, "ok"), (j, "held"), (p, "ok"), (j, "failed"),
                                (j, "held"), (p, "ok"), (j, "held"), (p, "ok"), (j, "failed"),
                                (self.a, "ok")])
        self.assertEqual(self.state()["daily"]["weekly"]["outcome"], "gave-up")
        self.assertEqual([e["job"] for e in self.of_type("job-gave-up")], ["weekly"])
        self.assertEqual((self.state()["heldItems"], self.state()["hold"]), ({}, None))

    def test_with_the_probe_off_a_stand_in_does_not_feed_the_count(self):
        self.configure(probe=NO_PROBE)
        seen = self.ticks(self.route(overloaded), 30, step=10)
        self.assertGreater(len(seen), 3)
        self.assertEqual(set(seen), {("prioritize", "held")})
        self.assertEqual(self.state()["heldItems"], self.COUNT_1)
        self.assertEqual(self.daily()["attempts"], 0)

    def test_an_operator_hold_raised_by_a_job_is_not_counted(self):
        seen = self.ticks(self.route(lambda: bad(CONNECTORS["detail"], violation=CONNECTORS)), 1)
        self.assertEqual(seen, [("prioritize", "held")])
        self.assertEqual(self.state()["hold"]["kind"], "connectors")
        self.assertEqual(self.state()["heldItems"], {})

    def test_a_job_run_that_ends_without_a_hold_starts_its_count_again(self):
        self.ticks(self.route(overloaded), 1)
        self.assertEqual(self.state()["heldItems"], self.COUNT_1)
        seen = self.ticks(self.route(bad), 2, first=1)
        self.assertEqual(seen, [("probe", "ok"), ("prioritize", "failed")])
        self.assertEqual(self.daily()["attempts"], 1)
        self.assertEqual(self.state()["heldItems"], {})

    def test_resume_ends_a_jobs_hold_and_drops_its_count(self):
        self.ticks(self.route(overloaded), 1)
        self.assertEqual(self.state()["heldItems"], self.COUNT_1)
        resumed = factory.resume(self.path, "cli", self.START + timedelta(minutes=1))
        self.assertTrue(resumed["holdCleared"])
        self.assertIsNone(self.state()["hold"])
        self.assertEqual(self.state()["heldItems"], {})

    def test_a_stand_in_on_another_model_that_clears_a_jobs_hold_clears_its_count(self):
        self.configure(probe=NO_PROBE)
        due = {"now": None}
        self.jobs = {"prioritize": dict(a_job(), due=lambda *args: due["now"])}
        on_sonnet = dict(handler(), spec=lambda item, cfg, result_path: {
            "prompt": f"groom {item['id']} and write {result_path}", "model": "sonnet",
            "maxTurns": 40, "maxBudgetUsd": 5, "timeoutSeconds": 900, "tools": "Read"})
        self.stages = {"groom": on_sonnet}
        self.ticks(self.route(overloaded), 1)
        self.assertEqual(self.state()["heldItems"], self.COUNT_1)
        due["now"] = "nothing changed"
        seen = self.ticks(self.route(overloaded), 1, step=10, first=1)
        self.assertEqual(seen, [(self.a, "ok")])
        self.assertIsNone(self.state()["hold"])
        self.assertEqual(self.state()["heldItems"], {})

    def test_the_hold_text_names_the_job_and_how_to_switch_it_off(self):
        self.ticks(self.route(overloaded), 1)
        hold = self.state()["hold"]
        self.assertEqual(factory.hold_summary(hold, store.load_config(self.path)),
                         "The factory has paused itself because it could not get an answer from "
                         "Claude's service (the service returned HTTP 503). It tries again by "
                         "itself after 2026-12-14 01:10 UTC. It happened while putting the "
                         "backlog in order with the model opus. To try again now, run factory "
                         "resume. If only that keeps causing it, first set stages.prioritize.mode "
                         'to "off" in factory/config.json or change its model.')

    def test_the_days_upkeep_keeps_a_jobs_count(self):
        state = self.state()
        state["heldItems"] = {"job:prioritize": {"kind": "login", "count": 2},
                              "BL-999": {"kind": "login", "count": 1}}
        store.save_state(self.path, state)
        self.configure(probe=NO_PROBE)
        self.tick(self.writes(), now=self.START)
        self.assertEqual(self.state()["heldItems"],
                         {"job:prioritize": {"kind": "login", "count": 2}})


def apart_job(due=None, **extra):
    """a_job that the day never waits for. `due` is a reason, or a function
    that gives one."""
    job = a_job(apart=True, finish=lambda path, cfg, result, now, run_id: {
        "events": [["note-written", {"run": run_id}]]}, **extra)
    job["due"] = due if callable(due) else lambda cfg, data, state, now, path: due
    return job


class JobApartTest(Engine):
    """A job the day's work never waits for (factory_jobs, "apart")."""

    def setUp(self):
        super().setUp()
        self.set_modes(prioritize="off")

    def item_at_groom(self):
        data = core.load(self.path)
        core.set_factory(data, self.a, {"stage": "groom", "stageSince": store.iso(NOW),
                                        "attempts": {}})
        core.save(self.path, data)

    def by_code(self, seconds=60):
        """A stage done by code: no hold and no budget applies to it."""
        h = handler("triage")
        del h["spec"]
        h.update(run=lambda item, ctx: {"verdict": "stands"}, limit=lambda item, cfg: seconds)
        return h

    def test_the_selection_comes_first_and_the_job_before_the_items(self):
        b = self.add("B", stage=None)
        self.set_modes(select="on")
        stages, jobs = {"groom": handler()}, {"weekly": apart_job()}
        first = self.tick(self.writes(), stages=stages, jobs=jobs)
        self.assertEqual((first["stage"], first["result"]), ("weekly", "ok"))
        self.assertTrue(self.state()["daily"]["selected"])      # in the same tick, before the run
        self.assertEqual(self.factory_of(b)["stage"], "groom")
        types = self.types()
        self.assertLess(types.index("selected"), types.index("run-started"))

    def test_an_ordinary_job_still_holds_the_selection_and_goes_first(self):
        self.set_modes(select="on", prioritize="report")
        jobs = {"weekly": apart_job(), "prioritize": a_job()}
        first = self.tick(self.writes(), jobs=jobs)
        self.assertEqual(first["stage"], "prioritize")
        self.assertFalse(self.state()["daily"]["selected"])
        second = self.tick(self.writes(), jobs=jobs, now=NOW + timedelta(minutes=10))
        self.assertEqual(second["stage"], "weekly")

    def test_a_reason_not_to_run_is_recorded_nowhere(self):
        self.set_modes(select="on")
        self.assertEqual(self.tick(jobs={"weekly": apart_job("not this week")})["outcome"], "idle")
        self.assertTrue(self.state()["daily"]["selected"])
        self.assertEqual(self.of_type("weekly-skipped"), [])
        self.assertEqual(self.daily("weekly"), {"outcome": None, "attempts": 0, "error": None})

    def test_it_is_asked_again_after_it_succeeded_and_not_after_it_gave_up(self):
        asked = []
        jobs = {"weekly": apart_job(lambda cfg, data, state, now, path: asked.append(now) or (
            None if len(asked) in (1, 3) else "done"))}
        for n, outcome in enumerate(("ran", "idle", "ran")):
            self.assertEqual(self.tick(self.writes(), jobs=jobs,
                                       now=NOW + timedelta(minutes=10 * n))["outcome"], outcome)
        self.assertEqual(self.daily("weekly")["outcome"], "ok")
        failing, asked[:] = {"weekly": apart_job()}, []
        for n in (4, 5, 6):
            self.tick(self.runner(bad()), jobs=failing, now=NOW + timedelta(minutes=10 * n))
        self.assertEqual(self.daily("weekly")["outcome"], "gave-up")
        self.assertEqual(len(self.of_type("job-gave-up")), 1)
        self.assertEqual(len(self.specs), 4)                    # the third failing tick ran none

    def test_a_check_that_refuses_it_does_not_stop_work_that_check_lets_through(self):
        self.put_hold("login", next_probe=NOW + timedelta(hours=1))
        jobs, stages = {"weekly": apart_job()}, {"groom": self.by_code()}
        result = self.tick(stages=stages, jobs=jobs)
        self.assertEqual((result["outcome"], result["item"]), ("ran", self.a))
        self.assertEqual(self.specs, [])
        self.assertEqual(self.daily("weekly")["attempts"], 0)
        self.assertIsNone(self.state()["refused"])

    def test_a_run_too_long_for_the_time_left_gives_way_to_a_shorter_one(self):
        self.configure(blackout=MARKET)                 # opens at 14:30 UTC
        at = datetime(2026, 12, 14, 14, 15, tzinfo=timezone.utc)
        jobs, stages = {"weekly": apart_job()}, {"groom": handler()}
        for h, seconds in ((jobs["weekly"], 1200), (stages["groom"], 300)):
            made = h["spec"]
            h["spec"] = lambda *a, made=made, seconds=seconds: dict(made(*a),
                                                                   timeoutSeconds=seconds)
        result = self.tick(self.writes(), stages=stages, jobs=jobs, now=at)
        self.assertEqual((result["outcome"], result["stage"]), ("ran", "groom"))
        self.assertEqual(self.of_type("tick-refused"), [])

    def test_the_reserve_refuses_the_job_and_then_the_tick(self):
        Governed.put_meter(self, util=0.95)
        result = self.tick(jobs={"weekly": apart_job()}, stages={"groom": handler()})
        self.assertEqual(result["outcome"], "reserve")
        self.assertEqual(self.specs, [])
        self.assertEqual(len(self.of_type("tick-refused")), 1)

    def test_a_stop_set_between_the_refusal_and_the_next_choice_holds(self):
        self.put_hold("login", next_probe=NOW + timedelta(hours=1))
        passes = factory._passes_hold

        def and_stop(*args):
            store.set_stop(self.path, "test", NOW)      # the operator, while the job is refused
            return passes(*args)

        with mock.patch.object(factory, "_passes_hold", side_effect=and_stop):
            result = self.tick(jobs={"weekly": apart_job()}, stages={"groom": self.by_code()})
        self.assertEqual(result["outcome"], "stopped")
        self.assertEqual(self.specs, [])
        self.assertEqual(self.factory_of(self.a)["stage"], "groom")

    def test_with_nothing_else_due_the_tick_is_refused_as_ever(self):
        self.put_hold("login", next_probe=NOW + timedelta(hours=1))
        result = self.tick(jobs={"weekly": apart_job()})
        self.assertEqual(result["outcome"], "hold")
        self.assertEqual(self.state()["refused"]["check"], "hold")
        self.configure(blackout=MARKET)
        store.save_state(self.path, dict(self.state(), hold=None))
        result = self.tick(jobs={"weekly": apart_job()})
        self.assertEqual(result["outcome"], "blackout")
        self.assertEqual(len(self.of_type("tick-refused")), 2)
        self.assertEqual(self.specs, [])

    def test_a_shortcut_settles_the_job_with_no_run_whatever_is_refused(self):
        self.put_hold("login", next_probe=NOW + timedelta(hours=1))
        seen = []

        def shortcut(cfg, data, state, now, path):
            seen.append((now, path, sorted(data)))
            with core.write_lock(path):         # the engine holds no lock here
                return {"events": [["note-written", {"suggestions": 0}]]}

        jobs = {"weekly": apart_job(shortcut=shortcut)}
        self.assertEqual(self.tick(jobs=jobs)["outcome"], "idle")
        self.assertEqual(seen, [(NOW, self.path, ["items", "schemaVersion"])])
        self.assertEqual(self.of_type("note-written")[0]["suggestions"], 0)
        self.assertEqual(self.daily("weekly")["outcome"], "ok")
        self.assertEqual(self.specs, [])

    def test_a_shortcut_that_declines_leads_to_the_run(self):
        jobs = {"weekly": apart_job(shortcut=lambda cfg, data, state, now, path: None)}
        self.assertEqual(self.tick(self.writes(), jobs=jobs)["stage"], "weekly")

    def test_a_shortcut_that_fails_is_an_attempt_and_the_items_go_on(self):
        def raises(cfg, data, state, now, path):
            raise core.BacklogError("the note could not be read")
        for shortcut, error in ((raises, "shortcut raised: BacklogError: the note could not be "
                                         "read"),
                                (lambda *a: [], "shortcut must return an object"),
                                (lambda *a: {"next": 1},
                                 "shortcut returned unknown key(s): next")):
            with self.subTest(error=error):
                state = self.state()
                state["daily"] = None
                store.save_state(self.path, state)
                self.item_at_groom()
                result = self.tick(self.writes(), stages={"groom": handler()},
                                   jobs={"weekly": apart_job(shortcut=shortcut)})
                self.assertEqual((result["outcome"], result["stage"]), ("ran", "groom"))
                self.assertEqual(self.daily("weekly"),
                                 {"outcome": None, "attempts": 1, "error": error})

    def test_an_ordinary_job_may_have_a_shortcut_too(self):
        self.set_modes(prioritize="report")
        jobs = {"prioritize": a_job(shortcut=lambda cfg, data, state, now, path: {
            "state": {"prioritizeHash": "h-2", "refused": "x"}})}
        self.assertEqual(self.tick(jobs=jobs)["outcome"], "idle")
        self.assertEqual(self.state()["prioritizeHash"], "h-2")
        self.assertEqual(self.specs, [])

    def test_its_input_can_ask_for_the_tick_s_time(self):
        given = []

        def make(cfg, data, path, ctx):
            given.append((ctx["now"], ctx["run"], ctx["root"]))
            return {"signs": []}
        jobs = {"weekly": apart_job(input=make, context=True)}
        self.assertEqual(self.tick(self.writes(), jobs=jobs)["result"], "ok")
        self.assertEqual(given, [(NOW, "20261214T150000Z-weekly", self.root)])

    def test_a_pause_its_own_run_raises_is_bounded_like_any_job_s(self):
        self.assertEqual(factory._held_key(None, "weekly"), "job:weekly")


class JobGaveUpTest(Engine):
    """A job's own word when it used up its tries (factory_jobs, "gaveUp")."""

    def setUp(self):
        super().setUp()
        self.set_modes(prioritize="off", groom="off")
        self.told = []

    def gave_up(self, path, cfg, now):
        with core.write_lock(path):             # the engine holds no lock here
            stored = store.load_state(path).get("daily") or {}
        self.told.append((path, cfg["maxAttempts"], now,
                          (stored.get("weekly") or {}).get("outcome")))

    def use_up(self, runner=None, **job):
        """Tick a job until it has given up, and once more. (Never name this
        `fail`: unittest reports a list that differs through that name.)"""
        jobs = {"weekly": apart_job(gaveUp=self.gave_up, **job)}
        for n in range(3):
            self.tick(runner or self.runner(bad()), jobs=jobs, now=NOW + timedelta(minutes=10 * n))
        self.assertEqual(self.daily("weekly")["outcome"], "gave-up")

    def assert_told_once(self):
        """Once, at the second failure, before the state on the disk says so."""
        self.assertEqual(self.told, [(self.path, 2, NOW + timedelta(minutes=10), None)])
        self.assertEqual(len(self.of_type("job-gave-up")), 1)

    def test_after_the_last_failed_run(self):
        self.use_up()
        self.assert_told_once()
        self.assertEqual(len(self.specs), 2)

    def test_after_a_shortcut_an_input_or_a_question_that_failed(self):
        def raises(*args):
            raise ValueError("no")
        for job in ({"shortcut": raises}, {"input": raises}, {"due": raises},
                    {"due": lambda *args: ""}):
            with self.subTest(job=sorted(job)):
                self.told, state = [], self.state()
                state["daily"] = None
                store.save_state(self.path, state)
                events.log_path(self.path, NOW).unlink(missing_ok=True)
                self.use_up(**job)
                self.assert_told_once()
        self.assertEqual(self.specs, [])

    def test_after_a_run_whose_tick_died(self):
        jobs = {"weekly": apart_job(gaveUp=self.gave_up)}
        self.tick(self.runner(bad()), jobs=jobs)

        def died(spec, on_start, on_heartbeat):
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.tick(self.runner(during=died), jobs=jobs, now=NOW + timedelta(minutes=5))
        self.assertEqual(self.told, [])
        self.tick(jobs=jobs, now=NOW + timedelta(minutes=10))
        self.assert_told_once()

    def test_what_it_raises_changes_nothing_else(self):
        def raises(path, cfg, now):
            raise core.BacklogError("the file cannot be opened")
        self.set_modes(groom="on")
        self.add("B")
        jobs = {"weekly": apart_job(gaveUp=raises, shortcut=lambda *args: [])}
        for n in range(2):
            result = self.tick(self.writes(), stages={"groom": handler()}, jobs=jobs,
                               now=NOW + timedelta(minutes=10 * n))
            self.assertEqual((result["outcome"], result["stage"]), ("ran", "groom"))
        self.assertEqual(self.daily("weekly"), {"outcome": "gave-up", "attempts": 2,
                                                "error": "shortcut must return an object"})
        [said] = self.of_type("job-gave-up")
        self.assertEqual(said["error"], "shortcut must return an object; gaveUp raised: "
                                        "BacklogError: the file cannot be opened")


class TelegramReadTest(Project):
    """With notify.telegram on, a tick reads Telegram (again while a read
    handled a full batch, at most factory.TICK_READS_MAX times) and a run's
    heartbeat at most once a minute. Neither changes an outcome. With it off,
    neither touches the client."""

    def setUp(self):
        super().setUp()
        self.fake = FakeTelegram()
        self.addCleanup(self.fake.stop)
        telegram.save_secret({"version": 1, "token": TELEGRAM_TOKEN, "senderId": 4242,
                              "chatId": 4242, "botUsername": "factory_test_bot",
                              "api": self.fake.api})
        self.notify("on")

    def notify(self, mode):
        cfg = store.load_config(self.path)
        cfg["notify"]["telegram"] = mode
        store.save_config(self.path, cfg)

    def moving(self, during, done=None):
        """A tick whose clock the run moves: `during(current, on_heartbeat)`
        sets current[0] before each heartbeat."""
        current = [NOW]

        def run(spec, on_start=None, on_heartbeat=None):
            self.specs.append(spec)
            during(current, on_heartbeat)
            return done or good()

        with mock.patch.object(store, "now_utc", side_effect=lambda: current[0]):
            return factory.tick(self.path, runner=run, stages={}, jobs={})

    def reads(self):
        return mock.patch.object(telegram, "read_once", wraps=telegram.read_once)

    def failed(self):
        return [e for e in reversed(events.recent(self.path, 200))
                if e["type"] == "notify-failed"]

    def test_a_tick_with_notify_on_reads_once(self):
        self.fake.push_message(4242, 4242, "/stop")
        with self.reads() as read:
            self.assertEqual(self.tick()["outcome"], "disabled")
        self.assertEqual([(c.args, c.kwargs) for c in read.call_args_list],
                         [((NOW,), {"timeout": None, "end_on_stop": False})])
        self.assertEqual(store.machine_stopped(), {"at": store.iso(NOW), "by": "telegram"})
        self.assertEqual(len(self.fake.sent), 1)
        self.assertEqual(self.failed(), [])

    def test_a_stop_behind_a_hundred_and_fifty_updates_is_read_in_one_tick(self):
        for n in range(150):
            self.fake.push_message(999, 999, f"hello {n}")
        self.fake.push_message(4242, 4242, "/stop")
        with self.reads() as read:
            self.tick()
        self.assertEqual(read.call_count, 2)
        self.assertEqual(store.machine_stopped(), {"at": store.iso(NOW), "by": "telegram"})
        self.assertEqual(telegram.load_reader_state()["readAt"], store.iso(NOW))
        self.assertEqual(self.failed(), [])

    def test_a_tick_reads_ten_full_batches_at_most(self):
        with mock.patch.object(telegram, "read_once",
                               return_value={"handled": 100, "error": None}) as read:
            self.tick()
        self.assertEqual(read.call_count, factory.TICK_READS_MAX)
        self.assertEqual(factory.TICK_READS_MAX, 10)

    def test_a_failed_or_stopped_read_is_not_repeated(self):
        for found in ({"handled": 100, "error": "network"},
                      {"handled": 100, "error": None, "stopped": True},
                      {"handled": 99, "error": None}):
            with self.subTest(found=found):
                with mock.patch.object(telegram, "read_once", return_value=found) as read:
                    self.tick()
                self.assertEqual(read.call_count, 1)

    def test_a_clean_read_of_the_tick_forgets_the_readers_error(self):
        telegram.update_reader_state(lambda state: state.update(
            readerError={"kind": "unauthorized", "at": store.iso(NOW)}))
        with mock.patch.object(telegram, "read_once",
                               return_value={"handled": 0, "error": "busy"}):
            self.tick()
        self.assertIsNotNone(telegram.load_reader_state()["readerError"])
        self.tick()                                     # a real, clean read
        self.assertIsNone(telegram.load_reader_state()["readerError"])

    def test_a_tick_with_notify_off_never_touches_the_client(self):
        self.notify("off")
        self.configure(enabled=True)
        self.fake.push_message(4242, 4242, "/stop")

        def during(current, on_heartbeat):
            # Inside the probe's limit and grace (120 + 120 s): past it, the
            # wall clock would interrupt the run.
            for seconds in (61, 125, 200):
                current[0] = NOW + timedelta(seconds=seconds)
                on_heartbeat()

        with mock.patch.object(telegram, "call", side_effect=AssertionError("called")), \
                mock.patch.object(telegram, "read_once",
                                  side_effect=AssertionError("read")):
            result = self.moving(during)
        self.assertEqual((result["outcome"], result["result"]), ("ran", "ok"))
        self.assertIsNone(store.machine_stopped())

    def test_a_heartbeat_reads_at_most_once_a_minute(self):
        self.configure(enabled=True)

        def during(current, on_heartbeat):
            for seconds in (10, 30, 61, 90, 125):
                current[0] = NOW + timedelta(seconds=seconds)
                on_heartbeat()

        with self.reads() as read:
            result = self.moving(during)
        self.assertEqual((result["outcome"], result["result"]), ("ran", "ok"))
        self.assertEqual([c.args[0] for c in read.call_args_list],
                         [NOW, NOW + timedelta(seconds=61), NOW + timedelta(seconds=125)])
        # Inside the runner's wait loop the socket waits 3 seconds, not 10.
        self.assertEqual([c.kwargs.get("timeout") for c in read.call_args_list],
                         [None, 3, 3])

    def test_a_heartbeat_whose_read_raises_goes_on(self):
        self.configure(enabled=True)
        beats = []

        def during(current, on_heartbeat):
            current[0] = NOW + timedelta(seconds=61)
            on_heartbeat()
            beats.append(store.load_state(self.path)["run"]["heartbeat"])

        err = io.StringIO()
        real = factory._telegram_read

        def reading(path, cfg, state, now, timeout=None, **kw):
            if timeout is not None:                  # the heartbeat's read only
                raise ValueError(f"boom {TELEGRAM_TOKEN}")
            return real(path, cfg, state, now, timeout=timeout, **kw)

        with mock.patch.object(factory, "_telegram_read", side_effect=reading), \
                contextlib.redirect_stderr(err):
            result = self.moving(during)
        self.assertEqual((result["outcome"], result["result"]), ("ran", "ok"))
        self.assertEqual(beats, [store.iso(NOW + timedelta(seconds=61))])  # saved after
        self.assertIn("ValueError", err.getvalue())
        self.assertNotIn(TELEGRAM_TOKEN, err.getvalue())

    def test_a_stop_read_on_a_heartbeat_ends_the_run(self):
        self.configure(enabled=True)

        def during(current, on_heartbeat):
            self.fake.push_message(4242, 4242, "/stop")
            current[0] = NOW + timedelta(seconds=61)
            on_heartbeat()

        result = self.moving(during, done=bad("claude exited -15: "))
        self.assertEqual(result["result"], "stopped")
        self.assertIsNotNone(store.machine_stopped())

    def test_the_heartbeats_read_ends_on_a_fresh_stop_and_the_run_is_ended_at_once(self):
        self.configure(enabled=True)
        order = []
        real_save = store.save_state

        def saving(path, state):
            order.append("save")
            return real_save(path, state)

        def during(current, on_heartbeat):
            self.fake.push_message(4242, 4242, "/stop")
            current[0] = NOW + timedelta(seconds=61)
            order.clear()
            on_heartbeat()

        with self.reads() as read, \
                mock.patch.object(store, "save_state", side_effect=saving), \
                mock.patch.object(factory, "_kill_run",
                                  side_effect=lambda run, now: order.append("kill")):
            self.moving(during, done=bad("claude exited -15: "))
        self.assertEqual([c.kwargs.get("end_on_stop") for c in read.call_args_list],
                         [False, True])
        self.assertEqual(order[:2], ["kill", "save"])     # ended before anything else
        self.assertEqual(order.count("kill"), 1)

    def test_a_read_error_is_one_event_until_the_reason_changes(self):
        self.fake.conflict = True
        self.tick()
        self.tick(now=NOW + timedelta(minutes=5))
        self.assertEqual([e["reason"] for e in self.failed()], ["reading Telegram: conflict"])
        self.assertEqual(self.state()["notified"]["readError"], "reading Telegram: conflict")
        self.fake.conflict = False
        self.tick(now=NOW + timedelta(minutes=10))
        self.assertIsNone(self.state()["notified"]["readError"])
        self.fake.conflict = True
        self.tick(now=NOW + timedelta(minutes=15))
        self.assertEqual(len(self.failed()), 2)
        self.assertEqual(self.state()["lastOutcome"], "disabled")

    def test_a_busy_lock_or_no_bot_clears_an_old_read_error(self):
        self.fake.conflict = True
        self.tick()
        self.assertEqual(self.state()["notified"]["readError"], "reading Telegram: conflict")
        with telegram.reader_lock():
            self.tick(now=NOW + timedelta(minutes=5))
        self.assertIsNone(self.state()["notified"]["readError"])
        self.tick(now=NOW + timedelta(minutes=10))
        self.assertIsNotNone(self.state()["notified"]["readError"])
        telegram.secret_path().unlink()
        self.tick(now=NOW + timedelta(minutes=15))
        self.assertIsNone(self.state()["notified"]["readError"])
        self.assertEqual(len(self.failed()), 2)

    def test_a_busy_lock_and_no_bot_are_silent(self):
        self.fake.push_message(4242, 4242, "/stop")
        with telegram.reader_lock() as held:
            self.assertTrue(held)
            self.assertEqual(self.tick()["outcome"], "disabled")
        telegram.secret_path().unlink()
        self.assertEqual(self.tick()["outcome"], "disabled")
        self.assertEqual(self.failed(), [])
        self.assertIsNone(store.machine_stopped())
        self.assertIsNone(self.state()["notified"])

    def test_a_failing_read_never_changes_an_outcome(self):
        self.configure(enabled=True)

        def during(current, on_heartbeat):
            current[0] = NOW + timedelta(seconds=61)
            on_heartbeat()

        err = io.StringIO()
        with mock.patch.object(telegram, "read_once",
                               side_effect=ValueError(f"boom {TELEGRAM_TOKEN}")) as read, \
                contextlib.redirect_stderr(err):
            result = self.moving(during)
        self.assertEqual(read.call_count, 2)
        self.assertEqual((result["outcome"], result["result"]), ("ran", "ok"))
        self.assertEqual(self.state()["lastOutcome"], "ran")
        self.assertNotIn(TELEGRAM_TOKEN, err.getvalue())
        # A broken reader shows: one notify-failed event, kept as the read error.
        self.assertEqual([e["reason"] for e in self.failed()], ["reading Telegram: ValueError"])
        self.assertEqual(self.state()["notified"]["readError"], "reading Telegram: ValueError")


class TelegramSendTest(Project):
    """The tick's last step sends what should have been said, after _tick
    returned and the state was saved (it is saved again after). It never
    changes an outcome."""
    failed = TelegramReadTest.failed

    def setUp(self):
        super().setUp()
        self.fake = FakeTelegram()
        self.addCleanup(self.fake.stop)
        telegram.save_secret({"version": 1, "token": TELEGRAM_TOKEN, "senderId": 4242,
                              "chatId": 4242, "botUsername": "factory_test_bot",
                              "api": self.fake.api})
        cfg = store.load_config(self.path)
        cfg["notify"]["telegram"] = "on"
        cfg["enabled"] = True
        cfg["probe"] = NO_PROBE
        cfg["stages"]["questions"]["mode"] = "report"
        cfg["notify"]["digest"] = {"at": "23:00", "tz": "UTC"}      # no digest today
        store.save_config(self.path, cfg)
        self.b = self.waiting()

    def waiting(self):
        data = core.load(self.path)
        item = core.add_item(data, name="Export the report")
        core.set_factory(data, item["id"], {
            "stage": "decide", "stageSince": DECIDE_SINCE, "attempts": {},
            "questions": {"at": DECIDE_SINCE, "run": "r-q", "screenedAt": DECIDE_SINCE,
                          "screenRun": "r-s", "asked": 1, "assumed": 0, "answered": 0,
                          "dropped": 0},
            "decisions": [a_decision()], "assumptions": []})
        core.save(self.path, data)
        return item["id"]

    def no_sleep(self):
        import factory_notify
        return mock.patch.object(factory_notify.time, "sleep",
                                 side_effect=AssertionError("slept"))

    def test_raised_sent_pressed_settled_then_quiet(self):
        with self.no_sleep():
            self.assertEqual(self.tick()["outcome"], "idle")
        self.assertEqual(len(self.fake.sent), 1)
        sent = self.fake.sent[0]
        self.assertIn("Which format does the export use?", sent["text"])
        pressed = sent["reply_markup"]["inline_keyboard"][1][0]
        self.assertEqual(pressed["text"], "B")
        self.fake.push_press(4242, 4242, sent["message_id"], pressed["callback_data"])
        with self.no_sleep():
            self.assertEqual(self.tick(now=NOW + timedelta(minutes=5))["outcome"], "idle")
        obj = core.get_item(core.load(self.path), self.b)["factory"]
        self.assertEqual((obj["decisions"][0]["answer"]["via"], obj["stage"]),
                         ("telegram", "build"))
        # The reader's own edit, then the send step's settled edit (the
        # reader's may have failed), then nothing more.
        self.assertEqual(len(self.fake.edits), 2)
        self.assertTrue(self.fake.edits[0]["text"].endswith(
            "Answered: JSON (by you, on Telegram)"))
        self.assertIn("Answered:", self.fake.edits[1]["text"])
        self.assertNotIn("reply_markup", self.fake.edits[1])
        entry = self.state()["notified"]["decisions"][f"{self.b}:Q1"]
        self.assertTrue(entry["closed"])
        with self.no_sleep():
            self.tick(now=NOW + timedelta(minutes=10))
        self.assertEqual((len(self.fake.sent), len(self.fake.edits)), (1, 2))
        self.assertEqual(self.failed(), [])

    def test_a_decision_that_becomes_one_way_replaces_its_message(self):
        import factory_notify
        with self.no_sleep():
            self.tick()
        self.assertEqual(len(self.fake.sent), 1)
        old = self.fake.sent[0]
        self.assertIn("it would go with CSV", old["text"])
        pressed = old["reply_markup"]["inline_keyboard"][1][0]["callback_data"]
        cfg = store.load_config(self.path)
        cfg["oneWayDoors"] = [{"name": "reports", "words": ["report"], "paths": []}]
        store.save_config(self.path, cfg)
        with mock.patch.object(factory_notify.time, "sleep") as slept:  # two calls: one pause
            self.tick(now=NOW + timedelta(minutes=5))
        self.assertEqual(slept.call_count, 1)
        d = core.get_item(core.load(self.path), self.b)["factory"]["decisions"][0]
        self.assertEqual((d["reversible"], d["door"], d["deadline"]), (False, "reports", None))
        self.assertEqual([e["text"] for e in self.fake.edits], [factory_notify.REPLACED])
        self.assertEqual(self.fake.edits[0]["message_id"], old["message_id"])
        self.assertNotIn("reply_markup", self.fake.edits[0])
        self.assertEqual(len(self.fake.sent), 2)
        new = self.fake.sent[1]
        self.assertNotIn("reply_markup", new)
        self.assertTrue(new["text"].endswith(
            "\nThis one waits for you, with no deadline: it was flagged as possibly hard to undo."
            "\n" + factory_notify.NO_BUTTONS_END), new["text"])
        self.assertNotIn("would go with", new["text"])
        self.fake.push_press(4242, 4242, old["message_id"], pressed)
        with self.no_sleep():
            self.tick(now=NOW + timedelta(minutes=10))
        self.assertEqual([a["text"] for a in self.fake.answers], [telegram.REPLACED])
        self.assertNotIn("answer", core.get_item(core.load(self.path),
                                                 self.b)["factory"]["decisions"][0])
        self.assertEqual((len(self.fake.sent), len(self.fake.edits)), (2, 1))
        self.assertEqual(self.failed(), [])

    def test_a_tick_that_ran_sends_after_the_run(self):
        order = []
        import factory_notify

        def during(spec, on_start, on_heartbeat):
            order.append("run")
            Path(spec["resultPath"]).write_text(json.dumps({"verdict": "stands"}))

        stages = {"groom": handler()}
        data = core.load(self.path)
        added = core.add_item(data, name="A")
        core.set_factory(data, added["id"], {"stage": "groom", "stageSince": DECIDE_SINCE,
                                             "attempts": {}})
        core.save(self.path, data)
        real = factory_notify.send_step

        def step(*args, **kw):
            order.append("send")
            # Saved first, so a state that cannot be saved sends nothing.
            self.assertEqual(store.load_state(self.path)["lastOutcome"], "ran")
            return real(*args, **kw)

        with mock.patch.object(factory_notify, "send_step", side_effect=step):
            result = factory.tick(self.path, runner=self.runner(during=during), now=NOW,
                                  stages=stages, jobs={})
        self.assertEqual(result["outcome"], "ran")
        self.assertEqual(order, ["run", "send"])
        self.assertEqual(len(self.fake.sent), 1)

    def test_skipped_when_stopped_switched_off_or_not_set_up(self):
        store.set_stop(self.path, "test", NOW)
        self.assertEqual(self.tick()["outcome"], "stopped")
        store.clear_stop(self.path)
        self.configure(enabled=False)
        self.assertEqual(self.tick()["outcome"], "disabled")
        self.configure(enabled=True)
        telegram.secret_path().unlink()
        self.assertEqual(self.tick()["outcome"], "idle")
        self.assertEqual(self.fake.sent, [])
        # The stopped and the switched-off ticks still read (a /stop must be
        # seen): that read is noted in readAt, and nothing else was handled.
        reader = telegram.load_reader_state()
        self.assertEqual((reader["readAt"], reader["offset"]), (store.iso(NOW), None))

    def test_a_state_that_cannot_be_saved_sends_nothing(self):
        import errno
        full = OSError(errno.ENOSPC, "No space left on device")
        for minutes in (0, 10, 20):
            with mock.patch.object(store, "save_state", side_effect=full):
                with self.assertRaises(OSError):
                    self.tick(now=NOW + timedelta(minutes=minutes))
        self.assertEqual(self.fake.sent, [])
        self.assertEqual(self.fake.edits, [])

    def test_a_tick_whose_tick_raised_does_not_send(self):
        with mock.patch.object(factory, "_admit", side_effect=core.BacklogError("broken")):
            with self.assertRaises(core.BacklogError):
                self.tick()
        self.assertEqual(self.fake.sent, [])
        self.assertEqual(self.state()["lastOutcome"], "error")

    def test_a_step_that_raises_leaves_the_outcome_alone(self):
        import factory_notify
        err = io.StringIO()
        with mock.patch.object(factory_notify, "send_step",
                               side_effect=ValueError(f"boom {TELEGRAM_TOKEN}")), \
                contextlib.redirect_stderr(err):
            self.assertEqual(self.tick()["outcome"], "idle")
            self.assertEqual(self.tick(now=NOW + timedelta(minutes=5))["outcome"], "idle")
        self.assertEqual(self.state()["lastOutcome"], "idle")
        self.assertEqual([e["reason"] for e in self.failed()], ["sending failed (ValueError)"])
        self.assertEqual(self.state()["notified"]["error"], "sending failed (ValueError)")
        raw = "".join(p.read_text() for p in store.factory_dir(self.path).glob("events-*"))
        self.assertNotIn(TELEGRAM_TOKEN, raw + err.getvalue())


# ------------------------------------- prepare, NotNow and interrupted runs ----

LATE_WINDOW = [{"days": ["mon"], "start": "15:20", "end": "16:00", "tz": "UTC"}]  # NOW is 15:00
SLEEPING_CLAUDE = "#!{python}\nimport time\ntime.sleep(60)\n"


def preparing(prepare, base=None):
    """`base` (a handler) with a prepare."""
    return dict(base or handler(), prepare=prepare)


class Clocked(Engine):
    """A tick whose clock the test moves while it runs."""

    @contextlib.contextmanager
    def moving_clock(self, start=NOW):
        current = [start]
        with mock.patch.object(store, "now_utc", lambda: current[0]):
            yield current

    def clocked_tick(self, runner, stages=None, jobs=None):
        return factory.tick(self.path, runner=runner, stages=stages or {}, jobs=jobs or {})

    def finished(self):
        return self.of_type("run-finished")


class PrepareTest(Clocked):
    def test_a_prepare_that_returns_lets_the_run_go_on(self):
        seen = []

        def prepare(item, cfg, ctx):
            seen.append(dict(ctx, item=item["id"], attempts=cfg["maxAttempts"],
                             existed=ctx["runDir"].exists()))
            ctx["spec"]["prompt"] = "changed"           # a copy: changes nothing
            ctx["check"]()                              # nothing stops it

        result = self.tick(self.writes(), stages={"groom": preparing(prepare)})
        self.assertEqual(result["result"], "ok")
        ctx = seen[0]
        self.assertEqual((ctx["item"], ctx["attempts"], ctx["existed"]), (self.a, 2, False))
        self.assertIsInstance(ctx["runDir"], Path)
        self.assertEqual(ctx["runDir"], Path(self.specs[0]["resultPath"]).parent)
        self.assertEqual(ctx["run"], ctx["runDir"].name)
        self.assertEqual(ctx["root"], self.root)
        self.assertTrue(callable(ctx["check"]))
        self.assertTrue(self.specs[0]["prompt"].startswith(f"groom {self.a}"))
        self.assertEqual(self.factory_of(self.a)["stage"], "triage")

    def test_not_now_is_a_refusal_logged_once_and_never_an_attempt(self):
        asked = []

        def prepare(item, cfg, ctx):
            asked.append(item["id"])
            raise factory.NotNow("workspace", "the remote could not be reached")

        stages = {"groom": preparing(prepare, dict(handler(), input=lambda *a: {"x": 1}))}
        for i in range(3):
            result = self.tick(self.writes(), stages=stages, now=NOW + timedelta(minutes=10 * i))
            self.assertEqual(result, {"outcome": "workspace",
                                      "detail": "the remote could not be reached"})
        self.assertEqual(asked, [self.a] * 3)
        self.assertEqual(self.types().count("tick-refused"), 1)
        self.assertNotIn("run-started", self.types())
        self.assertEqual(self.specs, [])
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        self.assertFalse(store.runs_dir(self.path).exists())
        state = self.state()
        self.assertIsNone(state["run"])
        self.assertEqual((state["refused"]["check"], state["lastOutcome"]),
                         ("workspace", "workspace"))
        # The machine's slot is given back and the queue is left clean.
        queue = json.loads((self.machine_dir / "queue.json").read_text())
        self.assertEqual((queue["waiting"], queue["running"]), ({}, {}))

    def test_a_refusal_clears_once_prepare_passes(self):
        refuse = [True]

        def prepare(item, cfg, ctx):
            if refuse[0]:
                raise factory.NotNow("workspace", "not yet")

        stages = {"groom": preparing(prepare)}
        self.assertEqual(self.tick(self.writes(), stages=stages)["outcome"], "workspace")
        refuse[0] = False
        later = self.tick(self.writes(), stages=stages, now=NOW + timedelta(minutes=10))
        self.assertEqual(later["result"], "ok")
        self.assertIsNone(self.state()["refused"])

    def test_a_prepare_that_raises_is_a_failed_attempt(self):
        def prepare(item, cfg, ctx):
            raise ValueError("the clone failed")

        result = self.tick(self.writes(), stages={"groom": preparing(prepare)})
        self.assertEqual(result, {"outcome": "idle"})
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["attempts"], state["lastError"]),
                         ("groom", {"groom": 1}, "prepare raised: ValueError: the clone failed"))
        self.assertEqual(self.specs, [])
        self.assertIsNone(self.state()["run"])
        self.assertEqual(list(store.runs_dir(self.path).glob("*")), [])

    def test_a_not_now_without_a_name_or_a_detail_is_a_failed_attempt(self):
        for check, detail in (("", "why"), ("x", ""), (None, "why"), ("x", 5), ("   ", "why")):
            with self.subTest(check=check, detail=detail):
                data = core.load(self.path)
                core.set_factory(data, self.a, {"stage": "groom", "attempts": {},
                                                "stageSince": "2026-12-14T00:00:00Z"})
                core.save(self.path, data)

                def prepare(item, cfg, ctx, _c=check, _d=detail):
                    raise factory.NotNow(_c, _d)

                result = self.tick(self.writes(), stages={"groom": preparing(prepare)})
                self.assertEqual(result, {"outcome": "idle"})
                state = self.factory_of(self.a)
                self.assertEqual(state["attempts"], {"groom": 1})
                self.assertTrue(state["lastError"].startswith("prepare raised: NotNow"),
                                state["lastError"])

    def test_a_prepare_may_make_the_working_directory(self):
        folder = self.root.parent / (self.root.name + "-work") / "repo"
        self.addCleanup(shutil.rmtree, folder.parent, True)

        def prepare(item, cfg, ctx):
            folder.mkdir(parents=True)

        stages = {"groom": preparing(prepare, with_spec(cwd=str(folder)))}
        result = self.tick(self.writes(), stages=stages)
        self.assertEqual(result["result"], "ok")
        self.assertEqual(self.specs[0]["cwd"], str(folder))

    def test_a_working_directory_prepare_did_not_make_is_a_failed_attempt(self):
        stages = {"groom": preparing(lambda item, cfg, ctx: None,
                                     with_spec(cwd=str(self.root / "nowhere")))}
        self.assertEqual(self.tick(self.writes(), stages=stages), {"outcome": "idle"})
        state = self.factory_of(self.a)
        self.assertEqual((state["attempts"], state["lastError"]),
                         ({"groom": 1}, "prepare left no working directory"))
        self.assertEqual(self.specs, [])

    def test_without_prepare_a_missing_working_directory_still_fails_at_spec_time(self):
        stages = {"groom": with_spec(cwd=str(self.root / "nowhere"))}
        self.assertEqual(self.tick(self.writes(), stages=stages)["outcome"], "idle")
        self.assertEqual(self.factory_of(self.a)["lastError"],
                         "spec names a working directory that does not exist")

    def test_check_refuses_under_the_projects_stop(self):
        def prepare(item, cfg, ctx):
            store.set_stop(self.path, "test", NOW)
            ctx["check"]()

        result = self.tick(self.writes(), stages={"groom": preparing(prepare)})
        self.assertEqual(result["outcome"], "stopped")
        self.assertEqual(result["detail"], factory.stop_summary(store.stopped(self.path)))
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        self.assertEqual(self.specs, [])

    def test_check_refuses_under_the_stop_for_every_factory(self):
        def prepare(item, cfg, ctx):
            store.set_machine_stop("telegram", NOW)
            ctx["check"]()

        result = self.tick(self.writes(), stages={"groom": preparing(prepare)})
        self.assertEqual(result["outcome"], "stopped")
        self.assertIn("every factory", result["detail"])
        self.assertEqual(self.factory_of(self.a)["attempts"], {})

    def test_check_refuses_once_a_blackout_window_is_open_and_reads_the_clock_itself(self):
        self.configure(blackout=LATE_WINDOW)

        with self.moving_clock() as current:
            def prepare(item, cfg, ctx):
                ctx["check"]()                      # 15:00: still outside
                current[0] = NOW + timedelta(minutes=21)
                ctx["check"]()

            result = self.clocked_tick(self.writes(), stages={"groom": preparing(prepare)})
        self.assertEqual(result, {"outcome": "blackout",
                                  "detail": "in a blackout window until 2026-12-14T16:00:00Z"})
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        self.assertEqual(self.specs, [])

    def test_a_job_and_the_probe_never_ask_prepare(self):
        asked = []
        jobs = {"prioritize": dict(a_job(), prepare=lambda *a: asked.append(a))}
        self.assertEqual(self.tick(self.writes(), jobs=jobs)["result"], "ok")
        self.configure(probe=store.DEFAULT_CONFIG["probe"])
        self.assertEqual(self.tick(self.writes(), now=NOW + timedelta(minutes=10))["stage"],
                         "probe")
        self.assertEqual(asked, [])


FETCH = "the remote could not be reached"


@support.builds_here
class SetAsideTest(Clocked):
    """A prepare that says not now for its stage sets the stage aside for the
    tick: the tick chooses again without it."""

    def setUp(self):
        super().setUp()
        self.set_modes(build="on")
        self.b = self.add("B", stage="build")       # further along than A (groom): first
        self.asked = []
        self.reason = [("fetch", FETCH)]

    def refusing(self, base=None):
        def prepare(item, cfg, ctx):
            self.asked.append(item["id"])
            if self.reason[0] is not None:
                raise factory.NotNow(*self.reason[0])
        return preparing(prepare, base or handler("verify"))

    def queue(self):
        return json.loads((self.machine_dir / "queue.json").read_text())

    def not_now(self):
        return [{k: e[k] for k in ("stage", "item", "check", "detail")}
                for e in self.of_type("stage-not-now")]

    def test_a_build_that_says_not_now_lets_the_groom_run_in_the_same_tick(self):
        result = self.tick(self.writes(), stages={"build": self.refusing(), "groom": handler()})
        self.assertEqual((result["outcome"], result["stage"], result["item"], result["result"]),
                         ("ran", "groom", self.a, "ok"))
        self.assertEqual(self.asked, [self.b])
        self.assertEqual(len(self.specs), 1)
        self.assertEqual(self.factory_of(self.b), {
            "stage": "build", "stageSince": "2026-12-14T00:00:00Z", "attempts": {}})
        state = self.state()
        self.assertEqual(state["notNow"], {"build": {
            "check": "fetch", "detail": FETCH, "since": "2026-12-14T15:00:00Z",
            "seen": "2026-12-14T15:00:00Z", "item": self.b}})
        self.assertEqual((state["refused"], state["lastOutcome"], state["run"]),
                         (None, "ran", None))
        self.assertEqual(self.not_now(), [{"stage": "build", "item": self.b, "check": "fetch",
                                           "detail": FETCH}])
        self.assertNotIn("tick-refused", self.types())
        # Only the groom's run folder: the build left none.
        self.assertEqual([p.name for p in store.runs_dir(self.path).iterdir()], [result["run"]])
        self.assertEqual((self.queue()["waiting"], self.queue()["running"]), ({}, {}))
        self.assertEqual(factory.status(self.path, NOW)["notNow"],
                         {"build": dict(state["notNow"]["build"], unchecked=False)})

    def test_a_standing_refusal_is_one_event_until_its_detail_changes_and_clears_on_a_pass(self):
        stages = {"build": self.refusing(), "groom": handler()}
        results = [self.tick(self.writes(), stages=stages, now=NOW + timedelta(minutes=10 * i))
                   for i in range(3)]
        self.assertEqual(results[0]["stage"], "groom")
        # A is at triage now (no handler): nothing else is due.
        self.assertEqual(results[1:], [{"outcome": "fetch", "detail": FETCH}] * 2)
        self.assertEqual(len(self.not_now()), 1)
        self.assertEqual(self.types().count("tick-refused"), 1)
        self.assertEqual(self.state()["notNow"]["build"]["since"], "2026-12-14T15:00:00Z")
        self.assertEqual(self.state()["notNow"]["build"]["seen"], "2026-12-14T15:20:00Z")
        self.reason[0] = ("fetch", "the remote refused the key")
        self.tick(self.writes(), stages=stages, now=NOW + timedelta(minutes=30))
        self.assertEqual([e["detail"] for e in self.not_now()],
                         [FETCH, "the remote refused the key"])
        self.assertEqual(self.state()["notNow"]["build"]["since"], "2026-12-14T15:30:00Z")
        self.assertEqual(self.factory_of(self.b)["attempts"], {})
        self.assertNotIn("lastError", self.factory_of(self.b))
        self.reason[0] = None
        passed = self.tick(self.writes(), stages=stages, now=NOW + timedelta(minutes=40))
        self.assertEqual((passed["stage"], passed["item"], passed["result"]),
                         ("build", self.b, "ok"))
        state = self.state()
        self.assertEqual((state["notNow"], state["refused"]), ({}, None))
        self.assertEqual(len(self.not_now()), 2)

    def test_two_stages_both_refusing(self):
        c = self.add("C", stage="triage")
        self.reason = [("fetch", FETCH)]

        def triage_prepare(item, cfg, ctx):
            self.asked.append(item["id"])
            raise factory.NotNow("workspace", "the work folder is full")

        stages = {"build": self.refusing(), "triage": preparing(triage_prepare),
                  "groom": handler()}
        result = self.tick(self.writes(), stages=stages)
        self.assertEqual((result["stage"], result["item"]), ("groom", self.a))
        self.assertEqual(self.asked, [self.b, c])
        self.assertEqual(sorted(self.state()["notNow"]), ["build", "triage"])
        self.assertEqual([(e["stage"], e["check"]) for e in self.not_now()],
                         [("build", "fetch"), ("triage", "workspace")])
        self.assertEqual((self.factory_of(self.b)["attempts"], self.factory_of(c)["attempts"]),
                         ({}, {}))
        # Again with nothing else due: refused with the first stage's reason.
        self.asked.clear()
        later = self.tick(self.writes(), stages=stages, now=NOW + timedelta(minutes=10))
        self.assertEqual(later, {"outcome": "fetch", "detail": FETCH})
        # A is at triage now, before C by id: the stage is asked once, for A.
        self.assertEqual(self.asked, [self.b, self.a])
        self.assertEqual(len(self.not_now()), 2)        # same reasons: no new event
        self.assertEqual(self.state()["notNow"]["triage"]["item"], self.a)
        self.assertEqual(self.state()["refused"]["check"], "fetch")

    def test_a_refusing_stage_with_nothing_else_due_is_a_refused_tick(self):
        stages = {"build": self.refusing()}             # A at groom has no handler
        for i in range(3):
            result = self.tick(self.writes(), stages=stages, now=NOW + timedelta(minutes=10 * i))
            self.assertEqual(result, {"outcome": "fetch", "detail": FETCH})
        self.assertEqual(self.asked, [self.b] * 3)
        self.assertEqual(self.types().count("tick-refused"), 1)
        self.assertEqual(len(self.not_now()), 1)
        self.assertNotIn("run-started", self.types())
        self.assertEqual(self.specs, [])
        self.assertEqual(self.factory_of(self.b)["attempts"], {})
        self.assertFalse(store.runs_dir(self.path).exists())
        state = self.state()
        self.assertIsNone(state["run"])
        self.assertEqual((state["refused"]["check"], state["refused"]["detail"],
                          state["lastOutcome"]), ("fetch", FETCH, "fetch"))
        self.assertEqual((self.queue()["waiting"], self.queue()["running"]), ({}, {}))

    def test_the_stop_from_check_still_ends_the_tick(self):
        def prepare(item, cfg, ctx):
            store.set_stop(self.path, "test", NOW)
            ctx["check"]()

        result = self.tick(self.writes(), stages={"build": preparing(prepare, handler("verify")),
                                                  "groom": handler()})
        self.assertEqual(result["outcome"], "stopped")
        self.assertEqual(self.specs, [])
        self.assertEqual(self.state()["notNow"], {})
        self.assertEqual(self.not_now(), [])
        self.assertEqual(self.factory_of(self.a)["stage"], "groom")

    def test_a_blackout_from_check_still_ends_the_tick(self):
        self.configure(blackout=LATE_WINDOW)
        with self.moving_clock() as current:
            def prepare(item, cfg, ctx):
                current[0] = NOW + timedelta(minutes=21)
                ctx["check"]()

            result = self.clocked_tick(self.writes(),
                                       stages={"build": preparing(prepare, handler("verify")),
                                               "groom": handler()})
        self.assertEqual(result, {"outcome": "blackout",
                                  "detail": "in a blackout window until 2026-12-14T16:00:00Z"})
        self.assertEqual(self.specs, [])
        self.assertEqual(self.state()["notNow"], {})

    @requires_unix("a signal that ends the launcher")
    def test_a_sigterm_noted_during_a_refusing_prepare_ends_the_tick(self):
        previous = factory.install_sigterm()
        self.addCleanup(signal.signal, signal.SIGTERM, previous)

        def prepare(item, cfg, ctx):
            os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(0.2)             # noted here: no run is going
            raise factory.NotNow("fetch", FETCH)

        with self.assertRaises(factory.Terminated):
            self.tick(self.writes(), stages={"build": preparing(prepare, handler("verify")),
                                             "groom": handler()})
        self.assertEqual(self.specs, [])
        self.assertNotIn("run-started", self.types())
        self.assertEqual(self.state()["lastOutcome"], factory.ENDED_TICK)

    def test_a_standing_refusal_does_not_hold_the_daily_job_back(self):
        due = ["not yet"]
        calls = []

        def job_due(cfg, data, state, now, path):
            calls.append(now)
            return due[0]

        jobs = {"prioritize": dict(a_job(), due=job_due)}
        stages = {"build": self.refusing()}
        first = self.tick(self.writes(), stages=stages, jobs=jobs)
        self.assertEqual(first, {"outcome": "fetch", "detail": FETCH})
        self.assertEqual(len(calls), 1)                 # the jobs are not asked again
        due[0] = None
        second = self.tick(self.writes(), stages=stages, jobs=jobs,
                           now=NOW + timedelta(minutes=10))
        self.assertEqual((second["outcome"], second["stage"], second["result"]),
                         ("ran", "prioritize", "ok"))
        self.assertTrue(is_job(self.specs[-1]))
        self.assertEqual(self.state()["notNow"]["build"]["check"], "fetch")
        self.assertEqual((self.queue()["waiting"], self.queue()["running"]), ({}, {}))
        third = self.tick(self.writes(), stages=stages, jobs=jobs,
                          now=NOW + timedelta(minutes=20))
        self.assertEqual(third, {"outcome": "fetch", "detail": FETCH})
        self.assertEqual(len(self.not_now()), 1)

    def test_an_item_looked_at_before_the_stage_was_set_aside_is_not_asked_again(self):
        v = self.add("V", stage="verify")                # further along than B: first
        asked = []
        base = handler("review")

        def spec(item, cfg, result_path):
            asked.append(item["id"])
            raise ValueError("no spec")

        stages = {"verify": dict(base, spec=spec), "build": self.refusing(),
                  "groom": handler()}
        result = self.tick(self.writes(), stages=stages)
        self.assertEqual((result["stage"], result["item"]), ("groom", self.a))
        self.assertEqual(asked, [v])
        self.assertEqual(self.factory_of(v)["attempts"], {"verify": 1})

    def test_the_slot_is_given_back_before_choosing_again(self):
        held = []

        def during(spec, on_start, on_heartbeat):
            held.append(sorted(e["path"] for e in self.queue()["running"].values()))
            Path(spec["resultPath"]).write_text(json.dumps({"verdict": "stands"}))

        def prepare(item, cfg, ctx):
            held.append(sorted(e["path"] for e in self.queue()["running"].values()))
            raise factory.NotNow("fetch", FETCH)

        result = self.tick(self.runner(during=during),
                           stages={"build": preparing(prepare, handler("verify")),
                                   "groom": handler()})
        self.assertEqual(result["stage"], "groom")
        key = str(self.path.resolve())
        self.assertEqual(held, [[key], [key]])          # one slot each time, never two
        self.assertEqual((self.queue()["waiting"], self.queue()["running"]), ({}, {}))

    def stop_inside_prepare(self, set_stop):
        """A build prepare that sets a stop and says not now without calling
        check, then a groom whose shortcut records being asked."""
        shortcuts = []

        def prepare(item, cfg, ctx):
            self.asked.append(item["id"])
            set_stop()
            raise factory.NotNow("fetch", FETCH)

        def shortcut(item, cfg, data, now, path):
            shortcuts.append(item["id"])
            return None

        result = self.tick(self.writes(), stages={
            "build": preparing(prepare, handler("verify")),
            "groom": dict(handler(), shortcut=shortcut)})
        self.assertEqual(result["outcome"], "stopped")
        self.assertEqual(result["detail"], factory.stop_summary(store.stopped(self.path)))
        self.assertEqual((self.asked, shortcuts, self.specs), ([self.b], [], []))
        self.assertNotIn("run-started", self.types())
        self.assertEqual(self.of_type("tick-refused")[-1]["check"], "stopped")
        state = self.state()
        self.assertEqual((state["run"], state["refused"]["check"], state["lastOutcome"]),
                         (None, "stopped", "stopped"))
        self.assertEqual(state["notNow"]["build"]["check"], "fetch")
        self.assertEqual(self.not_now(), [{"stage": "build", "item": self.b, "check": "fetch",
                                           "detail": FETCH}])
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        self.assertFalse(store.runs_dir(self.path).exists())
        self.assertEqual((self.queue()["waiting"], self.queue()["running"]), ({}, {}))
        return result

    def test_a_stop_set_inside_a_refusing_prepare_ends_the_tick_before_choosing_again(self):
        self.stop_inside_prepare(lambda: store.set_stop(self.path, "test", NOW))

    def test_the_stop_for_every_factory_set_inside_a_refusing_prepare_ends_the_tick(self):
        result = self.stop_inside_prepare(lambda: store.set_machine_stop("telegram", NOW))
        self.assertIn("every factory", result["detail"])

    def test_a_prepare_that_fails_clears_its_stages_standing_refusal(self):
        stages = {"build": self.refusing()}
        self.tick(self.writes(), stages=stages)
        self.assertIn("build", self.state()["notNow"])

        def failing(item, cfg, ctx):
            raise ValueError("the clone failed")

        result = self.tick(self.writes(), stages={"build": preparing(failing, handler("verify"))},
                           now=NOW + timedelta(minutes=10))
        self.assertEqual(result, {"outcome": "idle"})
        self.assertEqual(self.factory_of(self.b)["attempts"], {"build": 1})
        self.assertEqual(self.state()["notNow"], {})

    def stop_after_a_passing_prepare(self, set_stop, base):
        """A build whose prepare sets a stop and returns: the tick is refused
        as stopped before input, the run record or the run."""
        asked = {"input": 0, "run": 0}

        def prepare(item, cfg, ctx):
            ctx["runDir"].mkdir(parents=True)
            (ctx["runDir"] / "setup.log").write_text("ok\n")
            set_stop()

        def make_input(*args):
            asked["input"] += 1
            return {}

        def run(item, cfg, ctx):
            asked["run"] += 1
            return {"passed": True}

        build = dict(base, prepare=prepare, input=make_input)
        if "run" in build:
            build["run"] = run
        # A standing refusal of the stage, so its clearing can be seen.
        self.state_with_not_now()
        result = self.tick(self.writes(), stages={"build": build, "groom": handler()})
        self.assertEqual(result, {"outcome": "stopped",
                                  "detail": factory.stop_summary(store.stopped(self.path))})
        self.assertEqual((asked, self.specs), ({"input": 0, "run": 0}, []))
        self.assertNotIn("run-started", self.types())
        self.assertEqual(self.of_type("tick-refused")[-1]["check"], "stopped")
        state = self.state()
        self.assertEqual((state["run"], state["refused"]["check"], state["lastOutcome"]),
                         (None, "stopped", "stopped"))
        self.assertEqual(state["notNow"], {})           # its prepare passed
        self.assertEqual(self.factory_of(self.b)["attempts"], {})
        self.assertEqual(self.factory_of(self.a)["stage"], "groom")
        self.assertEqual(list(store.runs_dir(self.path).iterdir()), [])
        self.assertEqual((self.queue()["waiting"], self.queue()["running"]), ({}, {}))
        return result

    def state_with_not_now(self):
        state = self.state()
        state["notNow"] = {"build": {"check": "fetch", "detail": FETCH,
                                     "since": store.iso(NOW), "seen": store.iso(NOW),
                                     "item": self.b}}
        store.save_state(self.path, state)

    def test_a_stop_set_during_a_passing_prepare_is_read_before_the_run(self):
        self.stop_after_a_passing_prepare(lambda: store.set_stop(self.path, "test", NOW),
                                          handler("verify"))

    def test_the_stop_for_every_factory_set_during_a_passing_prepare_is_read_before_the_run(
            self):
        result = self.stop_after_a_passing_prepare(
            lambda: store.set_machine_stop("telegram", NOW), handler("verify"))
        self.assertIn("every factory", result["detail"])

    def test_a_stop_set_during_a_passing_prepare_of_a_code_stage_is_read_before_run(self):
        self.stop_after_a_passing_prepare(lambda: store.set_stop(self.path, "test", NOW),
                                          code_handler(target="verify"))

    def test_the_stop_for_every_factory_during_a_code_stages_prepare_is_read_before_run(self):
        result = self.stop_after_a_passing_prepare(
            lambda: store.set_machine_stop("telegram", NOW), code_handler(target="verify"))
        self.assertIn("every factory", result["detail"])

    def test_a_prepare_that_left_no_working_directory_clears_the_standing_refusal(self):
        self.state_with_not_now()
        build = preparing(lambda item, cfg, ctx: None,
                          with_spec(handler("verify"), cwd=str(self.root / "nowhere")))
        self.assertEqual(self.tick(self.writes(), stages={"build": build}), {"outcome": "idle"})
        self.assertEqual(self.factory_of(self.b)["lastError"], "prepare left no working directory")
        self.assertEqual(self.state()["notNow"], {})

    def code_build(self):
        """A build done by code, so it passes the hold and the budget, whose
        prepare says not now."""
        def prepare(item, cfg, ctx):
            self.asked.append(item["id"])
            raise factory.NotNow("fetch", FETCH)
        return dict(code_handler(target="verify"), prepare=prepare)

    def refused_second(self, stages, check):
        """The tick's second choice is refused by `check`: no run, the build's
        record kept, the slot free."""
        result = self.tick(self.writes(), stages=stages)
        self.assertEqual(result["outcome"], check)
        self.assertEqual(self.asked, [self.b])
        self.assertEqual(self.specs, [])
        self.assertNotIn("run-started", self.types())
        state = self.state()
        self.assertEqual((state["run"], state["refused"]["check"]), (None, check))
        self.assertEqual(state["notNow"]["build"]["check"], "fetch")
        self.assertFalse(store.runs_dir(self.path).exists())
        self.assertEqual(self.queue()["running"], {})
        return result

    def test_a_second_choice_refused_by_a_hold(self):
        self.put_hold("connectors")
        result = self.refused_second({"build": self.code_build(), "groom": handler()}, "hold")
        self.assertEqual(result["detail"], "connectors: by hand")

    def test_a_second_choice_refused_by_a_blackout_window_it_would_reach(self):
        self.configure(blackout=LATE_WINDOW)            # opens at 15:20; the build ends 15:15
        result = self.refused_second({"build": self.refusing(),
                                      "groom": with_spec(timeoutSeconds=1800)}, "blackout")
        self.assertEqual(result["detail"], "a blackout window opens at 2026-12-14T15:20:00Z")

    def test_a_second_choice_refused_by_the_budget(self):
        Governed.put_meter(self, 0.85)
        result = self.refused_second({"build": self.code_build(), "groom": handler()},
                                     "reserve")
        self.assertIn("seven_day is at 85%", result["detail"])

    def test_a_second_choice_refused_by_the_machine_slot(self):
        def prepare(item, cfg, ctx):
            self.asked.append(item["id"])
            # Another factory joins the queue while this one prepares.
            queue = self.queue()
            queue["waiting"]["/elsewhere/backlog.json"] = {
                "name": "other", "since": store.iso(NOW - timedelta(minutes=1)),
                "expires": store.iso(NOW + timedelta(hours=1))}
            (self.machine_dir / "queue.json").write_text(json.dumps(queue))
            raise factory.NotNow("fetch", FETCH)

        result = self.refused_second({"build": preparing(prepare, handler("verify")),
                                      "groom": handler()}, "machine")
        self.assertEqual(result["detail"], "waiting for its turn on this machine, behind other")
        self.assertEqual(sorted(self.queue()["waiting"]),
                         ["/elsewhere/backlog.json", str(self.path.resolve())])

    def test_a_set_aside_prepare_that_wrote_in_its_run_folder_leaves_none(self):
        folders = []

        def prepare(item, cfg, ctx):
            ctx["runDir"].mkdir(parents=True)
            (ctx["runDir"] / "setup.log").write_text("cloning\n")
            folders.append(ctx["runDir"])
            raise factory.NotNow("fetch", FETCH)

        result = self.tick(self.writes(), stages={"build": preparing(prepare, handler("verify")),
                                                  "groom": handler()})
        self.assertEqual(result["stage"], "groom")
        self.assertFalse(folders[0].exists())
        self.assertEqual([p.name for p in store.runs_dir(self.path).iterdir()], [result["run"]])

    def test_a_stage_switched_off_or_with_no_item_left_is_forgotten(self):
        stages = {"build": self.refusing()}
        self.tick(self.writes(), stages=stages)
        self.assertIn("build", self.state()["notNow"])
        self.set_modes(build="off")
        self.tick(self.writes(), stages=stages, now=NOW + timedelta(minutes=10))
        self.assertEqual(self.state()["notNow"], {})
        self.set_modes(build="on")
        self.tick(self.writes(), stages=stages, now=NOW + timedelta(minutes=20))
        self.assertIn("build", self.state()["notNow"])
        data = core.load(self.path)
        core.set_factory(data, self.b, {"stage": "decide", "stageSince": "2026-12-14T15:00:00Z",
                                        "attempts": {}})
        core.save(self.path, data)
        self.tick(self.writes(), stages=stages, now=NOW + timedelta(minutes=30))
        self.assertEqual(self.state()["notNow"], {})


class InterruptTest(Clocked):
    def sleeping_binary(self):
        fake = self.root.parent / (self.root.name + "-claude")
        fake.write_text(SLEEPING_CLAUDE.replace("{python}", sys.executable))
        fake.chmod(0o755)
        self.addCleanup(fake.unlink)
        return fake

    @requires_ps
    def test_a_run_whose_time_limit_passed_by_the_wall_clock_is_interrupted(self):
        fake = self.sleeping_binary()
        pids = []
        with self.moving_clock() as current:
            def runner(spec, on_start=None, on_heartbeat=None):
                self.specs.append(spec)

                def started(pid):
                    pids.append(pid)
                    on_start(pid)
                    # The computer slept: the wall clock moved, the monotonic one did not.
                    current[0] = NOW + timedelta(seconds=900 + factory.WALL_GRACE_SECONDS + 1)

                return factory_runner.run(spec, on_start=started, on_heartbeat=on_heartbeat,
                                          heartbeat_seconds=0.1)

            with mock.patch.object(factory, "KILL_GRACE_SECONDS", 0.5):
                result = self.clocked_tick(runner, stages={"groom": with_spec(binary=str(fake))})
        self.assertEqual((result["outcome"], result["result"]), ("ran", "interrupted"))
        self.assertTrue(group_gone(pids[0]))                   # nothing of its group is left
        self.assertEqual(self.factory_of(self.a), {
            "stage": "groom", "stageSince": "2026-12-14T00:00:00Z", "attempts": {}})
        finished = self.finished()[-1]
        self.assertEqual((finished["outcome"], finished["error"]),
                         ("interrupted", "its time limit passed while the computer slept"))
        self.assertNotIn("stage-failed", self.types())
        state = self.state()
        self.assertIsNone(state["run"])
        self.assertIsNone(state["suspect"])

    def test_the_wall_clock_within_the_grace_does_not_interrupt(self):
        with self.moving_clock() as current:
            def during(spec, on_start, on_heartbeat):
                Path(spec["resultPath"]).write_text(json.dumps({"verdict": "stands"}))
                current[0] = NOW + timedelta(seconds=900 + factory.WALL_GRACE_SECONDS)
                on_heartbeat()

            result = self.clocked_tick(self.runner(during=during), stages={"groom": handler()})
        self.assertEqual(result["result"], "ok")

    def test_a_blackout_window_that_opens_during_the_run_interrupts_it(self):
        self.configure(blackout=LATE_WINDOW)
        with self.moving_clock() as current:
            def during(spec, on_start, on_heartbeat):
                on_start(4242)                      # not a real run: nothing is signalled
                Path(spec["resultPath"]).write_text(json.dumps({"verdict": "stands"}))
                current[0] = NOW + timedelta(minutes=20, seconds=30)
                on_heartbeat()

            # 1150 s: admitted at 15:00 (ends before 15:20), and at 15:20:30 the
            # wall clock is still inside the run's limit and grace.
            result = self.clocked_tick(self.runner(during=during),
                                       stages={"groom": with_spec(timeoutSeconds=1150)})
        self.assertEqual(result["result"], "interrupted")
        self.assertEqual(self.factory_of(self.a), {
            "stage": "groom", "stageSince": "2026-12-14T00:00:00Z", "attempts": {}})
        finished = self.finished()[-1]
        self.assertEqual((finished["outcome"], finished["error"]),
                         ("interrupted", "a blackout window opened"))
        self.assertNotIn("stage-advanced", self.types())

    def test_an_interrupted_job_run_counts_no_attempt_for_the_day(self):
        with self.moving_clock() as current:
            def during(spec, on_start, on_heartbeat):
                Path(spec["resultPath"]).write_text(json.dumps({"verdict": "stands"}))
                current[0] = NOW + timedelta(seconds=600 + factory.WALL_GRACE_SECONDS + 1)
                on_heartbeat()

            result = self.clocked_tick(self.runner(during=during), jobs={"prioritize": a_job()})
        self.assertEqual((result["stage"], result["result"]), ("prioritize", "interrupted"))
        record = self.state()["daily"].get("prioritize") or {}
        self.assertEqual(record.get("attempts", 0), 0)
        self.assertNotEqual(record.get("outcome"), "ok")
        self.assertEqual(self.of_type("prioritize-proposed"), [])

    def test_an_interrupted_probe_records_no_verdict(self):
        self.configure(probe=store.DEFAULT_CONFIG["probe"])
        with self.moving_clock() as current:
            def during(spec, on_start, on_heartbeat):
                current[0] = NOW + timedelta(seconds=spec["timeoutSeconds"]
                                             + factory.WALL_GRACE_SECONDS + 1)
                on_heartbeat()

            result = self.clocked_tick(self.runner(during=during))
        self.assertEqual((result["stage"], result["result"]), ("probe", "interrupted"))
        state = self.state()
        self.assertIsNone(state["probe"])
        self.assertIsNone(state["lastProbeDay"])
        self.assertIsNone(state["hold"])

    def test_terminated_records_the_run_as_interrupted_and_propagates(self):
        def during(spec, on_start, on_heartbeat):
            on_start(4242)
            raise factory.Terminated()

        with self.assertRaises(factory.Terminated):
            self.tick(self.runner(during=during), stages={"groom": handler()})
        state = self.state()
        self.assertIsNone(state["run"])
        self.assertEqual(state["lastOutcome"], "ended")
        finished = self.finished()[-1]
        self.assertEqual((finished["outcome"], finished["error"], finished["item"]),
                         ("interrupted", "the launcher was told to end", self.a))
        self.assertEqual(self.factory_of(self.a), {
            "stage": "groom", "stageSince": "2026-12-14T00:00:00Z", "attempts": {}})
        # The tick lock and the machine's slot were given back.
        later = self.tick(self.writes(), stages={"groom": handler()},
                          now=NOW + timedelta(minutes=10))
        self.assertEqual(later["result"], "ok")
        self.assertEqual(self.of_type("run-abandoned"), [])

    def test_a_tick_keeps_the_default_sigterm_handler(self):
        before = signal.getsignal(signal.SIGTERM)
        self.tick(self.writes(), stages={"groom": handler()})
        self.assertIs(signal.getsignal(signal.SIGTERM), before)


# ------------------------------------------------------- a stage done by code ----

def code_handler(run=None, limit=600, target="triage", problems=None, **extra):
    """A handler whose stage is done by code: `run` in place of `spec`."""
    out = {"run": run or (lambda item, cfg, ctx: {"passed": True}),
           "limit": limit if callable(limit) else (lambda item, cfg, *ctx: limit),
           "validate": lambda result, item: list(problems or []),
           "next": lambda item, result: target}
    out.update(extra)
    return out


def never_called(*args, **kwargs):
    raise AssertionError("a code stage must not start a model run")


class CodeStageTest(Clocked):
    def code_tick(self, h, now=NOW):
        return self.tick(never_called, stages={"groom": h}, now=now)

    def test_the_run_record_and_the_context_during_run(self):
        seen = []

        def run(item, cfg, ctx):
            seen.append({"record": copy.deepcopy(self.state()["run"]), "ctx": ctx,
                         "item": item["id"], "attempts": cfg["maxAttempts"],
                         "left": ctx["deadline"] - time.monotonic()})
            return {"passed": True}

        h = code_handler(run, context=True, validate=lambda result, item, ctx: [],
                         next=lambda item, result, ctx: "triage")
        result = self.code_tick(h)
        self.assertEqual(result, {"outcome": "ran", "run": result["run"], "stage": "groom",
                                  "item": self.a, "result": "ok"})
        record, ctx = seen[0]["record"], seen[0]["ctx"]
        self.assertEqual((seen[0]["item"], seen[0]["attempts"]), (self.a, 2))
        self.assertEqual((record["id"], record["stage"], record["item"]),
                         (result["run"], "groom", self.a))
        self.assertEqual((record["model"], record["capUsd"], record["timeoutSeconds"]),
                         (None, None, 600))
        self.assertEqual(record["sessionId"], ctx["mark"])
        self.assertTrue(ctx["mark"])
        self.assertIsInstance(ctx["runDir"], Path)
        self.assertTrue(ctx["runDir"].is_dir())
        self.assertEqual(ctx["runDir"].name, result["run"])
        self.assertEqual(ctx["run"], result["run"])
        self.assertEqual(ctx["root"], self.root)
        self.assertTrue(callable(ctx["on_start"]) and callable(ctx["on_heartbeat"]))
        self.assertTrue(590 < seen[0]["left"] <= 600)
        self.assertNotIn("denials", ctx)
        self.assertNotIn("stream", ctx)
        self.assertEqual(self.factory_of(self.a)["stage"], "triage")
        state = self.state()
        self.assertIsNone(state["run"])
        self.assertEqual(state["lastOutcome"], "ran")

    def test_the_result_goes_through_validate_and_next(self):
        got = []

        def validate(result, item):
            got.append(("validate", result, item["id"]))
            return []

        def next_(item, result):
            got.append(("next", result, item["id"]))
            return {"stage": "triage", "event": ["verified", {"commands": 2}]}

        h = code_handler(lambda item, cfg, ctx: {"commands": [1, 2]}, validate=validate,
                         next=next_)
        self.assertEqual(self.code_tick(h)["result"], "ok")
        self.assertEqual(got, [("validate", {"commands": [1, 2]}, self.a),
                               ("next", {"commands": [1, 2]}, self.a)])
        self.assertEqual(self.of_type("verified")[0]["item"], self.a)

    def test_problems_from_validate_are_a_failed_attempt(self):
        result = self.code_tick(code_handler(problems=["the second command failed"]))
        self.assertEqual(result["result"], "invalid-result")
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["attempts"], state["lastError"]),
                         ("groom", {"groom": 1}, "the second command failed"))

    def test_a_result_that_is_not_an_object_is_a_failed_attempt(self):
        for value in (None, ["x"], "ok", {"x": {1, 2}}):
            with self.subTest(value=value):
                data = core.load(self.path)
                core.set_factory(data, self.a, {"stage": "groom", "attempts": {},
                                                "stageSince": "2026-12-14T00:00:00Z"})
                core.save(self.path, data)
                result = self.code_tick(code_handler(lambda item, cfg, ctx, _v=value: _v))
                self.assertEqual(result["result"], "invalid-result")
                self.assertEqual(self.factory_of(self.a)["attempts"], {"groom": 1})

    def test_the_events_carry_no_model_and_no_cost(self):
        self.code_tick(code_handler())
        # A field that is None is left out of an event.
        started = self.of_type("run-started")[0]
        self.assertEqual((started["stage"], started["item"]), ("groom", self.a))
        self.assertFalse({"model", "capUsd"} & set(started))
        finished = self.finished()[0]
        self.assertEqual(finished["outcome"], "ok")
        self.assertFalse({"model", "usage", "costUsd", "capUsd", "hold", "denials"}
                         & set(finished))
        self.assertIsInstance(finished["durationMs"], int)
        self.assertEqual(governor.ledger(self.path, NOW - timedelta(days=1),
                                         NOW + timedelta(days=1)), {})
        day = events.days(self.path, now=NOW)["2026-12-14"]
        self.assertEqual((day["runs"], day["outcomes"], day["stages"], day["models"]),
                         (1, {"ok": 1}, {"groom": 1}, {}))

    def test_input_and_prepare_work_as_for_a_run(self):
        seen = []

        def run(item, cfg, ctx):
            seen.append(json.loads((ctx["runDir"] / "input.json").read_text()))
            return {"passed": True}

        h = code_handler(run, input=lambda item, cfg, data: {"id": item["id"]},
                         prepare=lambda item, cfg, ctx: seen.append(("prepared",
                                                                     ctx["spec"]["model"])))
        self.assertEqual(self.code_tick(h)["result"], "ok")
        self.assertEqual(seen, [("prepared", None), {"id": self.a}])

    def test_a_prepare_that_refuses_starts_nothing(self):
        def prepare(item, cfg, ctx):
            raise factory.NotNow("sandbox", "sandbox-exec cannot be applied")

        h = code_handler(never_called, prepare=prepare)
        self.assertEqual(self.code_tick(h), {"outcome": "sandbox",
                                             "detail": "sandbox-exec cannot be applied"})
        self.assertEqual(self.factory_of(self.a)["attempts"], {})

    def test_a_hold_in_force_does_not_stop_it(self):
        for kind in ("api-billing", "login"):
            with self.subTest(kind=kind):
                self.put_hold(kind, next_probe=NOW + timedelta(hours=1))
                data = core.load(self.path)
                core.set_factory(data, self.a, {"stage": "groom", "attempts": {},
                                                "stageSince": "2026-12-14T00:00:00Z"})
                core.save(self.path, data)
                result = self.code_tick(code_handler())
                self.assertEqual(result["result"], "ok")
                state = self.state()
                self.assertEqual(state["hold"]["kind"], kind)      # untouched
                self.assertEqual(state["heldItems"], {})

    def test_the_budget_is_not_asked(self):
        with mock.patch.object(governor, "reserve_problem", return_value="seven_day is at 99%"):
            self.assertEqual(self.tick(self.writes(), stages={"groom": handler()})["outcome"],
                             "reserve")
            self.assertEqual(self.code_tick(code_handler(), now=NOW + timedelta(minutes=10))
                             ["result"], "ok")

    def test_it_never_needs_a_fresh_meter(self):
        self.configure(probe=store.DEFAULT_CONFIG["probe"])
        self.probed(NOW - timedelta(hours=3))           # today's probe ran; no meter reading
        self.assertEqual(self.code_tick(code_handler())["result"], "ok")

    def test_the_daily_probe_still_goes_first(self):
        self.configure(probe=store.DEFAULT_CONFIG["probe"])
        result = self.tick(self.runner(good()), stages={"groom": code_handler()})
        self.assertEqual(result["stage"], "probe")

    def test_a_blackout_window_refuses_it(self):
        self.configure(blackout=MARKET)
        result = self.code_tick(code_handler(never_called))
        self.assertEqual(result["outcome"], "blackout")

    def test_a_window_that_opens_during_its_limit_refuses_it(self):
        self.configure(blackout=LATE_WINDOW)          # opens in 20 minutes
        self.assertEqual(self.code_tick(code_handler(never_called, limit=1800))["outcome"],
                         "blackout")
        self.assertEqual(self.code_tick(code_handler(limit=600))["result"], "ok")

    def test_a_stop_during_it_is_stopped(self):
        def run(item, cfg, ctx):
            store.set_stop(self.path, "test", NOW)
            return {"passed": True}

        self.assertEqual(self.code_tick(code_handler(run))["result"], "stopped")
        self.assertEqual(self.factory_of(self.a), {
            "stage": "groom", "stageSince": "2026-12-14T00:00:00Z", "attempts": {}})

    def test_timed_out_is_a_failed_attempt(self):
        def run(item, cfg, ctx):
            raise factory_exec.TimedOut("the stage's 600 seconds passed")

        result = self.code_tick(code_handler(run))
        self.assertEqual(result["result"], "timeout")
        state = self.factory_of(self.a)
        self.assertEqual((state["attempts"], state["lastError"]),
                         ({"groom": 1}, "the stage's 600 seconds passed"))
        self.assertIsNone(self.state()["suspect"])

    def test_a_raise_is_a_failed_attempt(self):
        def run(item, cfg, ctx):
            raise ValueError("the checkout failed")

        result = self.code_tick(code_handler(run))
        self.assertEqual(result["result"], "failed")
        state = self.factory_of(self.a)
        self.assertEqual((state["attempts"], state["lastError"]),
                         ({"groom": 1}, "run raised: ValueError: the checkout failed"))
        self.assertIsNone(self.state()["suspect"])        # never waits for the probe

    def test_a_run_the_heartbeat_interrupts_is_interrupted(self):
        with self.moving_clock() as current:
            def run(item, cfg, ctx):
                current[0] = NOW + timedelta(seconds=600 + factory.WALL_GRACE_SECONDS + 1)
                ctx["on_heartbeat"]()
                return {"passed": True}

            result = factory.tick(self.path, runner=never_called,
                                  stages={"groom": code_handler(run)})
        self.assertEqual(result["result"], "interrupted")
        self.assertEqual(self.factory_of(self.a)["attempts"], {})

    def test_terminated_records_it_as_interrupted_and_propagates(self):
        def run(item, cfg, ctx):
            raise factory.Terminated()

        with self.assertRaises(factory.Terminated):
            self.code_tick(code_handler(run))
        finished = self.finished()[-1]
        self.assertEqual(finished["outcome"], "interrupted")
        self.assertFalse({"model", "capUsd"} & set(finished))
        self.assertIsNone(self.state()["run"])
        self.assertEqual(self.factory_of(self.a)["attempts"], {})

    def test_on_start_records_the_pid_and_notes_the_run(self):
        seen = []

        def run(item, cfg, ctx):
            ctx["on_start"](4242)
            seen.append(self.state()["run"]["pid"])
            seen.append(json.loads((self.machine_dir / "queue.json").read_text())["running"])
            return {"passed": True}

        self.code_tick(code_handler(run))
        self.assertEqual(seen[0], 4242)
        note = list(seen[1].values())[0]
        self.assertEqual(note["pid"], 4242)

    def test_a_handler_with_both_spec_and_run_or_neither_is_refused(self):
        both = dict(handler(), run=lambda item, cfg, ctx: {}, limit=lambda item, cfg: 60)
        neither = {k: v for k, v in handler().items() if k != "spec"}
        no_limit = {k: v for k, v in code_handler().items() if k != "limit"}
        for h, why in ((both, "a handler gives both spec and run"),
                       (neither, "a handler gives neither spec nor run"),
                       (no_limit, "a stage done by code needs a limit")):
            with self.subTest(why=why):
                data = core.load(self.path)
                core.set_factory(data, self.a, {"stage": "groom", "attempts": {},
                                                "stageSince": "2026-12-14T00:00:00Z"})
                core.save(self.path, data)
                self.assertEqual(self.tick(never_called, stages={"groom": h}),
                                 {"outcome": "idle"})
                state = self.factory_of(self.a)
                self.assertEqual((state["attempts"], state["lastError"]), ({"groom": 1}, why))

    def test_a_limit_out_of_range_or_that_raises_is_a_failed_attempt(self):
        def boom(item, cfg):
            raise KeyError("timeoutSeconds")

        for limit, why in ((29, None), (14401, None), (True, None), (60.0, None), ("60", None),
                           (None, None), (boom, "limit raised: KeyError: 'timeoutSeconds'")):
            with self.subTest(limit=limit):
                data = core.load(self.path)
                core.set_factory(data, self.a, {"stage": "groom", "attempts": {},
                                                "stageSince": "2026-12-14T00:00:00Z"})
                core.save(self.path, data)
                self.assertEqual(self.code_tick(code_handler(never_called, limit=limit)),
                                 {"outcome": "idle"})
                state = self.factory_of(self.a)
                self.assertEqual(state["attempts"], {"groom": 1})
                self.assertEqual(state["lastError"], why or
                                 "limit must be a whole number of seconds from 30 to 14400")
        for limit in (30, 14400):
            data = core.load(self.path)
            core.set_factory(data, self.a, {"stage": "groom", "attempts": {},
                                            "stageSince": "2026-12-14T00:00:00Z"})
            core.save(self.path, data)
            self.assertEqual(self.code_tick(code_handler(limit=limit),
                                            now=NOW + timedelta(minutes=limit // 60))["result"],
                             "ok")


class CodeStageProcessTest(Sleeper):
    """A code stage's command is recognised and ended by the rule that ends a
    model run: the run's id on the shell's command line."""

    def setUp(self):
        super().setUp()
        self.configure(enabled=True, probe=NO_PROBE)
        data = core.load(self.path)
        self.a = core.add_item(data, name="A")["id"]
        core.set_factory(data, self.a, {"stage": "groom", "stageSince": "2026-12-14T00:00:00Z",
                                        "attempts": {}})
        core.save(self.path, data)
        self.work = self.root.parent / (self.root.name + "-work")
        self.work.mkdir()
        self.addCleanup(shutil.rmtree, self.work, True)
        self.tmp = self.work / "tmp"
        self.tmp.mkdir()
        self.home = self.work / "home"
        self.home.mkdir()

    def command(self, ctx, line="sleep 60"):
        return factory_exec.run(line, cwd=self.work,
                                env=factory_exec.command_env(self.work, tmp=self.tmp,
                                                             home=self.home),
                                timeout=60, log=ctx["runDir"] / "log.txt", mark=ctx["mark"],
                                on_start=ctx["on_start"], on_heartbeat=ctx["on_heartbeat"],
                                heartbeat_seconds=0.1)

    @requires_ps
    def test_a_stop_ends_the_running_command(self):
        done = []

        def run(item, cfg, ctx):
            store.set_stop(self.path, "test", NOW)
            start = time.monotonic()
            try:
                done.append(self.command(ctx))      # raises: the stop ends the command
            finally:
                done.append(time.monotonic() - start)
            return {"passed": True}

        with mock.patch.object(factory, "KILL_GRACE_SECONDS", 0.5):
            result = self.tick(never_called, stages={"groom": code_handler(run)})
        self.assertEqual(result["result"], "stopped")
        self.assertEqual(len(done), 1)
        self.assertLess(done[0], 20)
        self.assertEqual(self.of_type("run-finished")[-1]["outcome"], "stopped")

    @requires_ps
    def test_recovery_ends_a_code_stages_orphaned_command(self):
        proc = subprocess.Popen(factory_exec.argv("sleep 60", "code-7777"),
                                start_new_session=True)

        def cleanup():
            try:
                os.killpg(proc.pid, 9)
            except OSError:
                pass
            proc.wait()

        self.addCleanup(cleanup)
        deadline = time.time() + 5
        while not factory._is_the_run(proc.pid, "code-7777") and time.time() < deadline:
            time.sleep(0.05)
        self.leave_run(id="20261214T060000Z-groom-" + self.a, stage="groom", item=self.a,
                       pid=proc.pid, sessionId="code-7777", model=None, capUsd=None)
        with mock.patch.object(factory, "KILL_GRACE_SECONDS", 0.5):
            self.tick()
        proc.wait(timeout=10)
        abandoned = self.abandoned()[0]
        self.assertTrue(abandoned["killed"])
        self.assertFalse({"model", "capUsd"} & set(abandoned))
        item = core.get_item(core.load(self.path), self.a)["factory"]
        self.assertEqual((item["attempts"], item["lastError"]),
                         ({"groom": 1}, "the launcher died during the run"))
        self.assertEqual(governor.ledger(self.path, NOW - timedelta(days=1),
                                         NOW + timedelta(days=1)), {})

    def of_type(self, kind):
        return [e for e in reversed(events.recent(self.path, 500)) if e["type"] == kind]


# ------------------------------- a run's clock, recovery and SIGTERM's safe points ----

class RunClockTest(Clocked):
    """A run's wall-clock limit counts from the run's start, not from admission."""

    def test_the_time_prepare_takes_does_not_count_against_a_run(self):
        with self.moving_clock() as current:
            def prepare(item, cfg, ctx):
                current[0] = NOW + timedelta(minutes=10)    # a slow clone and set-up

            def during(spec, on_start, on_heartbeat):
                Path(spec["resultPath"]).write_text(json.dumps({"verdict": "stands"}))
                current[0] = NOW + timedelta(minutes=10, seconds=500)   # 500 s of 900
                on_heartbeat()

            result = self.clocked_tick(self.runner(during=during),
                                       stages={"groom": preparing(prepare)})
        self.assertEqual(result["result"], "ok")
        # The run id and its folder keep the admission time; the record and
        # run-started take the run's own start.
        self.assertEqual(Path(self.specs[0]["resultPath"]).parent.name,
                         f"20261214T150000Z-groom-{self.a}")
        self.assertEqual(self.of_type("run-started")[0]["ts"], "2026-12-14T15:10:00Z")

    def test_the_run_record_starts_after_prepare(self):
        seen = []
        with self.moving_clock() as current:
            def prepare(item, cfg, ctx):
                current[0] = NOW + timedelta(minutes=10)

            def during(spec, on_start, on_heartbeat):
                seen.append(copy.deepcopy(self.state()["run"]))
                Path(spec["resultPath"]).write_text(json.dumps({"verdict": "stands"}))

            self.clocked_tick(self.runner(during=during), stages={"groom": preparing(prepare)})
        self.assertEqual((seen[0]["startedAt"], seen[0]["heartbeat"]),
                         ("2026-12-14T15:10:00Z", "2026-12-14T15:10:00Z"))

    def test_the_time_prepare_takes_does_not_count_against_a_code_stage(self):
        with self.moving_clock() as current:
            def prepare(item, cfg, ctx):
                current[0] = NOW + timedelta(minutes=10)

            def run(item, cfg, ctx):
                current[0] = NOW + timedelta(minutes=10, seconds=500)
                ctx["on_heartbeat"]()
                return {"passed": True}

            result = self.clocked_tick(never_called, stages={
                "groom": code_handler(run, limit=900, prepare=prepare)})
        self.assertEqual(result["result"], "ok")
        self.assertEqual(self.factory_of(self.a)["stage"], "triage")

    def test_a_window_the_run_would_now_reach_after_prepare_refuses_the_tick(self):
        self.configure(blackout=LATE_WINDOW)        # opens at 15:20
        with self.moving_clock() as current:
            def prepare(item, cfg, ctx):
                current[0] = NOW + timedelta(minutes=10)    # 15:10 + 900 s passes 15:20

            result = self.clocked_tick(self.writes(), stages={"groom": preparing(prepare)})
        self.assertEqual(result, {"outcome": "blackout",
                                  "detail": "a blackout window opens at 2026-12-14T15:20:00Z"})
        self.assertEqual(self.specs, [])
        self.assertNotIn("run-started", self.types())
        self.assertFalse(store.runs_dir(self.path).exists())
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        state = self.state()
        self.assertIsNone(state["run"])
        self.assertEqual(state["refused"]["check"], "blackout")
        self.assertEqual([e["check"] for e in self.of_type("tick-refused")], ["blackout"])

    def test_past_its_own_limit_after_prepare_a_run_is_still_interrupted(self):
        with self.moving_clock() as current:
            def prepare(item, cfg, ctx):
                current[0] = NOW + timedelta(minutes=10)

            def during(spec, on_start, on_heartbeat):
                current[0] = NOW + timedelta(minutes=10, seconds=900 + factory.WALL_GRACE_SECONDS
                                             + 1)
                on_heartbeat()

            result = self.clocked_tick(self.runner(during=during),
                                       stages={"groom": preparing(prepare)})
        self.assertEqual(result["result"], "interrupted")


class RecoverInterruptedTest(Engine):
    """A run the heartbeat marked interrupted, whose tick died before judging it."""

    def leave_run(self, **changes):
        run = {"id": "20261214T140000Z-groom-" + self.a, "stage": "groom", "item": self.a,
               "startedAt": "2026-12-14T14:00:00Z", "heartbeat": "2026-12-14T14:20:00Z",
               "pid": None, "timeoutSeconds": 900, "sessionId": "x", "model": "opus",
               "capUsd": 5, "interrupted": "a blackout window opened"}
        run.update(changes)
        state = self.state()
        state["run"] = run
        store.save_state(self.path, state)

    def test_an_item_run_counts_no_attempt(self):
        self.leave_run()
        self.tick()
        self.assertEqual(self.factory_of(self.a), {
            "stage": "groom", "stageSince": "2026-12-14T00:00:00Z", "attempts": {}})
        abandoned = self.of_type("run-abandoned")
        self.assertEqual([(e["item"], e["interrupted"]) for e in abandoned],
                         [(self.a, "a blackout window opened")])
        self.assertIsNone(self.state()["run"])
        self.assertNotIn("stage-failed", self.types())

    def test_a_job_run_counts_no_attempt_for_the_day(self):
        self.leave_run(id="20261214T140000Z-prioritize", stage="prioritize", item=None,
                       job="prioritize")
        self.tick()
        self.assertIsNone(self.state()["daily"].get("prioritize"))
        self.assertEqual(len(self.of_type("run-abandoned")), 1)

    def test_a_run_not_marked_is_still_an_attempt(self):
        self.leave_run(interrupted=None)
        self.tick()
        self.assertEqual(self.factory_of(self.a)["attempts"], {"groom": 1})


class JobSettleTest(Engine):
    def test_the_jobs_ended_outcomes_are_the_engines(self):
        # factory_jobs cannot import factory at load: its copy must not drift.
        self.assertEqual(factory_jobs.ENDED_OUTCOMES, factory.ENDED_OUTCOMES)

    def test_an_interrupted_job_run_changes_nothing(self):
        cfg, state = store.load_config(self.path), self.state()
        work = {"stage": "prioritize", "handler": a_job(), "runId": "r-1"}
        for outcome in ("stopped", "interrupted"):
            with self.subTest(outcome=outcome):
                self.assertEqual(
                    factory_jobs.settle(self.path, cfg, state, work, outcome, "why", None, NOW),
                    (outcome, "why", None))
                self.assertIsNone((state.get("daily") or {}).get("prioritize"))


class SigtermSafePointTest(Clocked):
    """SIGTERM raises only while a run is going. Elsewhere it is noted, and the
    tick ends at its next safe point, with nothing left half done."""

    def setUp(self):
        super().setUp()
        previous = factory.install_sigterm()
        self.addCleanup(signal.signal, signal.SIGTERM, previous)

    def sigterm(self):
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(0.2)                 # the handler runs here, or raises here in a run

    @requires_unix("a signal that ends the launcher")
    def test_a_sigterm_during_a_commit_lets_it_finish(self):
        committed = []

        def commit(path, lines, state=None, now=None):
            self.sigterm()
            committed.append(lines)
            return {"committed": True}

        with mock.patch.object(factory.intake, "close_finished",
                               return_value=[("item-done", {"item": self.a})]), \
                mock.patch.object(factory.intake, "closed_line", return_value="factory: closed"), \
                mock.patch.object(factory, "_commit", side_effect=commit):
            with self.assertRaises(factory.Terminated):
                self.tick(self.writes(), stages={"groom": handler()})
        self.assertEqual(committed, [["factory: closed"]])
        self.assertEqual(self.specs, [])
        self.assertNotIn("run-started", self.types())
        state = self.state()
        self.assertEqual((state["run"], state["lastOutcome"]), (None, "ended"))

    @requires_unix("a signal that ends the launcher")
    def test_a_sigterm_during_prepare_ends_the_tick_before_the_run(self):
        prepared = []

        def prepare(item, cfg, ctx):
            self.sigterm()
            prepared.append(item["id"])

        with self.assertRaises(factory.Terminated):
            self.tick(self.writes(), stages={"groom": preparing(prepare)})
        self.assertEqual(prepared, [self.a])
        self.assertEqual(self.specs, [])
        self.assertNotIn("run-started", self.types())
        self.assertFalse(store.runs_dir(self.path).exists())
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        self.assertEqual(self.state()["lastOutcome"], "ended")

    @requires_unix("a signal that ends the launcher")
    def test_a_sigterm_after_the_run_returned_lets_it_settle(self):
        def next_(item, result):
            self.sigterm()
            return "triage"

        with self.assertRaises(factory.Terminated):
            self.tick(self.writes(), stages={"groom": dict(handler(), next=next_)})
        self.assertEqual(self.factory_of(self.a)["stage"], "triage")
        self.assertEqual([e["outcome"] for e in self.finished()], ["ok"])
        state = self.state()
        self.assertEqual((state["run"], state["lastOutcome"]), (None, "ended"))
        self.assertEqual(self.of_type("run-abandoned"), [])

    @requires_unix("a signal that ends the launcher")
    def test_a_sigterm_during_the_run_ends_it_as_interrupted(self):
        def during(spec, on_start, on_heartbeat):
            on_start(4242)
            self.sigterm()
            raise AssertionError("SIGTERM did not end the run")

        with self.assertRaises(factory.Terminated):
            self.tick(self.runner(during=during), stages={"groom": handler()})
        self.assertEqual([(e["outcome"], e["error"], e.get("capUsd")) for e in self.finished()],
                         [("interrupted", "the launcher was told to end", 5)])
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        state = self.state()
        self.assertEqual((state["run"], state["lastOutcome"]), (None, "ended"))

    @requires_unix("a signal that ends the launcher")
    def test_a_sigterm_during_a_code_stage_ends_it_as_interrupted(self):
        def run(item, cfg, ctx):
            self.sigterm()
            raise AssertionError("SIGTERM did not end the stage")

        with self.assertRaises(factory.Terminated):
            self.tick(never_called, stages={"groom": code_handler(run)})
        self.assertEqual([e["outcome"] for e in self.finished()], ["interrupted"])
        self.assertEqual(self.factory_of(self.a)["attempts"], {})

    @requires_unix("a signal that ends the launcher")
    def test_check_ends_prepare_once_a_sigterm_is_noted(self):
        returned = []

        def prepare(item, cfg, ctx):
            self.sigterm()                  # outside a run: only noted
            ctx["check"]()
            returned.append(True)

        with self.assertRaises(factory.Terminated):
            self.tick(self.writes(), stages={"groom": preparing(prepare)})
        self.assertEqual(returned, [])
        self.assertEqual(self.specs, [])
        self.assertNotIn("run-started", self.types())
        self.assertFalse(store.runs_dir(self.path).exists())
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        state = self.state()
        self.assertEqual((state["run"], state["lastOutcome"]), (None, "ended"))

    @requires_unix("a signal that ends the launcher")
    def test_a_noted_sigterm_ends_a_command_prepare_runs_with_check_as_its_heartbeat(self):
        pids, took = [], []

        def started(pid):
            pids.append(pid)
            self.sigterm()                  # outside a run: only noted

        def prepare(item, cfg, ctx):
            began = time.monotonic()
            try:
                factory_exec.run("sleep 30", cwd=self.root, env={"PATH": "/usr/bin:/bin"},
                                 timeout=60, log=self.root / "setup.log", mark="m-1",
                                 on_start=started, on_heartbeat=ctx["check"],
                                 heartbeat_seconds=0.1)
            finally:
                took.append(time.monotonic() - began)

        with self.assertRaises(factory.Terminated):
            self.tick(self.writes(), stages={"groom": preparing(prepare)})
        self.assertLess(took[0], 10)
        self.assertTrue(group_gone(pids[0]))           # nothing of the command's group is left
        self.assertIsNone(self.state()["run"])
        self.assertEqual(self.factory_of(self.a)["attempts"], {})

    @requires_unix("a signal that ends the launcher")
    def test_a_sigterm_noted_before_the_runner_is_called_charges_nothing(self):
        def input_(item, cfg, data):
            self.sigterm()                  # after prepare's safe point, before the run
            return {"id": item["id"]}

        with self.assertRaises(factory.Terminated):
            self.tick(self.writes(), stages={"groom": dict(handler(), input=input_)})
        self.assertEqual(self.specs, [])    # the runner was never called
        finished = self.finished()
        self.assertEqual([(e["outcome"], e["error"]) for e in finished],
                         [("interrupted", "the launcher was told to end")])
        self.assertNotIn("capUsd", finished[0])
        self.assertEqual(governor.ledger(self.path, NOW - timedelta(days=1),
                                         NOW + timedelta(days=1)), {})
        self.assertEqual(self.factory_of(self.a), {
            "stage": "groom", "stageSince": "2026-12-14T00:00:00Z", "attempts": {}})
        state = self.state()
        self.assertEqual((state["run"], state["lastOutcome"]), (None, "ended"))

    @requires_unix("a signal that ends the launcher")
    def test_a_noted_sigterm_ends_nothing_once_the_handler_is_gone(self):
        self.sigterm()                  # outside a run: only noted
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        result = self.tick(self.writes(), stages={"groom": handler()})
        self.assertEqual(result["result"], "ok")


class CodeStageEndTest(Clocked):
    """A code stage's stop and interruption end its command through
    factory_exec.run, with no `ps`: a line that drops the mark (exec) is
    ended as promptly as any other."""

    def setUp(self):
        super().setUp()
        self.work = self.root.parent / (self.root.name + "-work")
        self.work.mkdir()
        self.addCleanup(shutil.rmtree, self.work, True)
        self.tmp = self.work / "tmp"
        self.tmp.mkdir()
        self.home = self.work / "home"
        self.home.mkdir()

    def command(self, ctx, line):
        return factory_exec.run(line, cwd=self.work,
                                env=factory_exec.command_env(self.work, tmp=self.tmp,
                                                             home=self.home),
                                timeout=60, log=ctx["runDir"] / "log.txt", mark=ctx["mark"],
                                on_start=ctx["on_start"], on_heartbeat=ctx["on_heartbeat"],
                                heartbeat_seconds=0.1)

    def test_a_stop_before_the_command_ends_it_at_once(self):
        took = []

        def run(item, cfg, ctx):
            store.set_stop(self.path, "test", NOW)
            start = time.monotonic()
            try:
                self.command(ctx, "exec sleep 30")
            finally:
                took.append(time.monotonic() - start)
            return {"passed": True}

        with mock.patch.object(factory, "_is_the_run", return_value=False):   # as with no ps
            result = self.tick(never_called, stages={"groom": code_handler(run)})
        self.assertEqual(result["result"], "stopped")
        self.assertLess(took[0], 10)
        self.assertEqual(self.factory_of(self.a)["attempts"], {})

    @support.requires_unix("release 3: a command on Windows")
    def test_a_stop_during_the_command_ends_it_promptly(self):
        took = []

        def run(item, cfg, ctx):
            timer = threading.Timer(0.3, store.set_stop, (self.path, "test", NOW))
            timer.start()
            self.addCleanup(timer.cancel)
            start = time.monotonic()
            try:
                self.command(ctx, "exec sleep 30")
            finally:
                took.append(time.monotonic() - start)
            return {"passed": True}

        with mock.patch.object(factory, "_is_the_run", return_value=False):
            result = self.tick(never_called, stages={"groom": code_handler(run)})
        self.assertEqual(result["result"], "stopped")
        self.assertLess(took[0], 10)
        self.assertEqual(self.of_type("run-finished")[-1]["outcome"], "stopped")

    @support.requires_unix("release 3: a command on Windows")
    def test_a_stop_the_handler_swallows_is_still_stopped(self):
        def run(item, cfg, ctx):
            store.set_stop(self.path, "test", NOW)
            try:
                self.command(ctx, "exec sleep 30")
            except BaseException:
                pass
            store.clear_stop(self.path)         # cleared before the run returns
            return {"passed": True}

        result = self.tick(never_called, stages={"groom": code_handler(run)})
        self.assertEqual(result["result"], "stopped")
        self.assertEqual(self.factory_of(self.a), {
            "stage": "groom", "stageSince": "2026-12-14T00:00:00Z", "attempts": {}})

    @support.requires_unix("release 3: a command on Windows")
    def test_an_interruption_ends_the_command_and_no_further_command_runs(self):
        marker = self.work / "second-ran"
        took = []
        with self.moving_clock() as current:
            def run(item, cfg, ctx):
                current[0] = NOW + timedelta(seconds=600 + factory.WALL_GRACE_SECONDS + 1)
                start = time.monotonic()
                try:
                    self.command(ctx, "exec sleep 30")
                except BaseException:
                    pass                    # a careless handler goes on
                took.append(time.monotonic() - start)
                start = time.monotonic()
                self.command(ctx, f"sleep 1; touch {marker}")
                took.append(time.monotonic() - start)
                return {"passed": True}

            with mock.patch.object(factory, "_is_the_run", return_value=False):
                result = factory.tick(self.path, runner=never_called,
                                      stages={"groom": code_handler(run)})
        self.assertEqual(result["result"], "interrupted")
        self.assertLess(took[0], 10)
        self.assertEqual(len(took), 1)              # the second command raised at its start
        time.sleep(1.5)
        self.assertFalse(marker.exists())
        self.assertEqual(self.factory_of(self.a)["attempts"], {})

    def short_commands(self, marker, move):
        """A handler that runs three short commands, each over before any
        heartbeat, calling `move` after the first; the third leaves `marker`."""
        ran = []

        def run(item, cfg, ctx):
            self.command(ctx, "true")
            ran.append(1)
            move()
            self.command(ctx, "true")
            ran.append(2)
            self.command(ctx, f"sleep 1; touch {marker}")
            ran.append(3)
            return {"passed": True}
        return run, ran

    @support.requires_unix("release 3: a command on Windows")
    def test_the_wall_clock_past_the_limit_ends_it_between_short_commands(self):
        marker = self.work / "third-ran"
        with self.moving_clock() as current:
            def move():
                current[0] = NOW + timedelta(seconds=600 + factory.WALL_GRACE_SECONDS + 1)

            run, ran = self.short_commands(marker, move)
            with mock.patch.object(factory, "_is_the_run", return_value=False):
                result = factory.tick(self.path, runner=never_called,
                                      stages={"groom": code_handler(run)})
        self.assertEqual(result["result"], "interrupted")
        self.assertEqual(ran, [1])                  # the second command raised at its start
        time.sleep(1.5)
        self.assertFalse(marker.exists())
        finished = self.of_type("run-finished")[-1]
        self.assertEqual((finished["outcome"], finished["error"]),
                         ("interrupted", "its time limit passed while the computer slept"))
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        self.assertNotIn("stage-failed", self.types())

    @support.requires_unix("release 3: a command on Windows")
    def test_a_blackout_window_opening_ends_it_between_short_commands(self):
        self.configure(blackout=LATE_WINDOW)
        marker = self.work / "third-ran"
        with self.moving_clock() as current:
            def move():
                current[0] = NOW + timedelta(minutes=20, seconds=30)

            run, ran = self.short_commands(marker, move)
            # 1150 s: admitted at 15:00 (ends before 15:20), and at 15:20:30 the
            # wall clock is still inside the limit and its grace.
            with mock.patch.object(factory, "_is_the_run", return_value=False):
                result = factory.tick(self.path, runner=never_called,
                                      stages={"groom": code_handler(run, limit=1150)})
        self.assertEqual(result["result"], "interrupted")
        self.assertEqual(ran, [1])
        time.sleep(1.5)
        self.assertFalse(marker.exists())
        finished = self.of_type("run-finished")[-1]
        self.assertEqual((finished["outcome"], finished["error"]),
                         ("interrupted", "a blackout window opened"))
        self.assertEqual(self.factory_of(self.a)["attempts"], {})
        self.assertNotIn("stage-failed", self.types())


    @support.requires_unix("release 3: a command on Windows")
    def test_an_interruption_found_at_a_command_start_is_saved_before_the_kill(self):
        on_disk = []
        real_kill = factory._kill_run

        def kill(run, now):
            on_disk.append(("at the kill", (self.state()["run"] or {}).get("interrupted")))
            return real_kill(run, now)

        with self.moving_clock() as current:
            def run(item, cfg, ctx):
                self.command(ctx, "true")
                current[0] = NOW + timedelta(seconds=600 + factory.WALL_GRACE_SECONDS + 1)
                try:
                    self.command(ctx, "true")
                except BaseException:
                    pass                    # a careless handler: the record is on disk already
                on_disk.append(("after", (self.state()["run"] or {}).get("interrupted")))
                return {"passed": True}

            with mock.patch.object(factory, "_is_the_run", return_value=False), \
                    mock.patch.object(factory, "_kill_run", kill):
                result = factory.tick(self.path, runner=never_called,
                                      stages={"groom": code_handler(run)})
        why = "its time limit passed while the computer slept"
        self.assertEqual(on_disk, [("at the kill", why), ("after", why)])
        self.assertEqual(result["result"], "interrupted")
        self.assertEqual(self.factory_of(self.a)["attempts"], {})

class CodeStageSigtermTest(Clocked):
    """A SIGTERM during a code stage ends it even when the handler catches
    the raise around its command: it is noted, and comes back at the next
    command start, heartbeat or return."""

    command = CodeStageEndTest.command

    def setUp(self):
        super().setUp()
        self.work = self.root.parent / (self.root.name + "-work")
        self.work.mkdir()
        self.addCleanup(shutil.rmtree, self.work, True)
        self.tmp = self.work / "tmp"
        self.tmp.mkdir()
        self.home = self.work / "home"
        self.home.mkdir()
        previous = factory.install_sigterm()
        self.addCleanup(signal.signal, signal.SIGTERM, previous)

    def sigterm_soon(self):
        timer = threading.Timer(0.3, os.kill, (os.getpid(), signal.SIGTERM))
        timer.start()
        self.addCleanup(timer.cancel)

    def assert_ended_as_a_sigterm_tick(self):
        finished = self.of_type("run-finished")
        self.assertEqual([(e["outcome"], e["error"]) for e in finished],
                         [("interrupted", factory.TERMINATED_REASON)])
        self.assertEqual(self.factory_of(self.a), {
            "stage": "groom", "stageSince": "2026-12-14T00:00:00Z", "attempts": {}})
        state = self.state()
        self.assertEqual((state["run"], state["lastOutcome"]), (None, "ended"))

    @requires_unix("a signal that ends the launcher")
    def test_a_swallowed_sigterm_ends_it_at_the_next_command(self):
        marker = self.work / "second-ran"
        caught, ran = [], []

        def run(item, cfg, ctx):
            self.sigterm_soon()
            start = time.monotonic()
            try:
                self.command(ctx, "sleep 30")
            except BaseException as e:      # a careless handler goes on
                caught.append((type(e).__name__, time.monotonic() - start))
            self.command(ctx, f"sleep 1; touch {marker}")
            ran.append(True)
            return {"passed": True}

        with mock.patch.object(factory, "_is_the_run", return_value=False), \
                self.assertRaises(factory.Terminated):
            self.tick(never_called, stages={"groom": code_handler(run)})
        self.assertEqual([name for name, _ in caught], ["Terminated"])
        self.assertLess(caught[0][1], 10)
        self.assertEqual(ran, [])
        time.sleep(1.5)
        self.assertFalse(marker.exists())
        self.assert_ended_as_a_sigterm_tick()

    @requires_unix("a signal that ends the launcher")
    def test_a_swallowed_sigterm_ends_it_when_the_handler_returns(self):
        def run(item, cfg, ctx):
            self.sigterm_soon()
            try:
                self.command(ctx, "sleep 30")
            except BaseException:
                pass
            return {"passed": True}

        with mock.patch.object(factory, "_is_the_run", return_value=False), \
                self.assertRaises(factory.Terminated):
            self.tick(never_called, stages={"groom": code_handler(run)})
        self.assert_ended_as_a_sigterm_tick()


class MergeStepTest(Engine):
    """The merge step's place in the tick: after the decisions' step, in
    every build mode, its events written and its lines committed. The step
    itself is tested in new_product_backlog_factory_merge_test.py."""

    def test_it_runs_after_the_decisions_step_whatever_the_build_mode(self):
        order = []
        real = factory.decisions.tick_step

        def decisions_step(*args, **kwargs):
            order.append("decisions")
            return real(*args, **kwargs)

        def merge_step(path, cfg, state, now, emit=None):
            order.append(("merge", cfg["stages"]["build"]["mode"]))
            return {"events": [["pr-opened", {"item": "BL-001", "number": 5}]],
                    "lines": ["factory: BL-001 pull request #5 opened"]}

        committed = []
        with mock.patch.object(factory.decisions, "tick_step", decisions_step), \
                mock.patch.object(factory.factory_merge, "tick_step", merge_step), \
                mock.patch.object(factory, "_commit",
                                  lambda path, lines, state=None, now=None:
                                  committed.append(list(lines)) or {"state": "off"}):
            self.tick()
        self.assertEqual(order, ["decisions", ("merge", "off")])
        self.assertIn("pr-opened", self.types())
        self.assertIn(["factory: BL-001 pull request #5 opened"], committed)

    def test_the_tick_gives_the_step_a_writer_of_events_as_they_happen(self):
        # Re-review B-9: the merge tests pin tick_step(..., emit=...) itself;
        # nothing pinned that the tick passes one, which is the fix (C m-8).
        seen = []

        def merge_step(path, cfg, state, now, emit=None):
            seen.append(emit)
            emit("pr-opened", {"item": "BL-001", "number": 5})
            seen.append(list(self.types()))         # written before the step returns
            raise factory.factory_git.GitError("network", "the step died later")

        with mock.patch.object(factory.factory_merge, "tick_step", merge_step):
            self.tick()
        self.assertTrue(callable(seen[0]))
        self.assertIn("pr-opened", seen[1])

    def test_not_while_stopped_or_switched_off(self):
        with mock.patch.object(factory.factory_merge, "tick_step") as step:
            store.set_stop(self.path, "test", NOW)
            self.tick()
            store.clear_stop(self.path)
            self.configure(enabled=False)
            self.tick()
        step.assert_not_called()

    def test_an_unexpected_error_fails_the_tick(self):
        with mock.patch.object(factory.factory_merge, "tick_step",
                               side_effect=ValueError("boom")):
            with self.assertRaises(ValueError):
                self.tick()
        self.assertEqual(self.state()["lastOutcome"], "error")

    def test_a_git_or_gh_error_does_not_fail_the_tick(self):
        for error in (factory.factory_git.GitError("refused", "no"),
                      factory.factory_git.GhError("other", "gh said no")):
            with self.subTest(error=error), \
                    mock.patch.object(factory.factory_merge, "tick_step", side_effect=error):
                self.assertNotEqual(self.tick()["outcome"], "error")
                self.assertEqual(self.state()["mergeError"]["reason"], error.text)


if __name__ == "__main__":
    unittest.main()
