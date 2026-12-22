"""`backlog.py factory ...` as a subprocess. No test here switches the factory
on and then ticks, because that would start a real probe run."""
import contextlib
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
CLI = SCRIPTS / "backlog.py"
# A test process can never start the real claude: see factory_runner.NO_REAL_RUNS_ENV.
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")
sys.path.insert(0, str(SCRIPTS))

import backlog  # noqa: E402
import core  # noqa: E402
import factory  # noqa: E402
import factory_stages  # noqa: E402
import factory_events  # noqa: E402
import factory_machine  # noqa: E402
import factory_store  # noqa: E402


def _run(*args, env=None):
    return subprocess.run([sys.executable, str(CLI), *args], capture_output=True, text=True,
                          env=env)


class _Cli(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name).resolve()
        self.path = self.root / "docs" / "backlog" / "product-backlog.json"
        # Never the real machine folder: a tick would queue behind a real factory.
        # Nor the real work folders.
        self.env = dict(os.environ, BACKLOG_FACTORY_MACHINE_DIR=str(self.root / "machine"),
                        BACKLOG_FACTORY_WORK_DIR=str(self.root / "work"))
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


class FactoryCliTest(_Cli):

    def test_status_on_a_fresh_project(self):
        self.assertEqual(self.ok("status").splitlines(), [
            "factory: off", "last tick: never", "login probe: not run yet",
            "account: no reading yet", "items: none in the factory"])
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
        # The command line reads the real clock. Two windows, every day, that
        # together cover all 24 hours (the second runs past midnight), so one
        # is open whatever the minute. A single 00:00-23:59 window was closed
        # during 23:59 UTC, and the test failed then.
        every_day = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
        cfg["blackout"] = [{"days": every_day, "start": "00:00", "end": "12:00", "tz": "UTC"},
                           {"days": every_day, "start": "12:00", "end": "00:00", "tz": "UTC"}]
        cfg_file = self.root / "cfg.json"
        cfg_file.write_text(json.dumps(cfg))
        self.ok("config", "--set", str(cfg_file))
        self.assertTrue(self.status()["blackout"]["active"])   # open now, at any minute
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

    def test_tick_handles_sigterm_and_ends_with_143(self):
        installed = []

        def install():
            installed.append(True)
            return signal.getsignal(signal.SIGTERM)

        err = io.StringIO()
        with mock.patch.object(factory, "install_sigterm", side_effect=install), \
                mock.patch.object(factory, "tick", side_effect=factory.Terminated()), \
                contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = backlog.main(["factory", "tick", str(self.path)])
        self.assertEqual(code, 143)
        self.assertEqual(installed, [True])
        self.assertEqual(err.getvalue(), "factory: ended by SIGTERM\n")

    def test_tick_puts_the_previous_sigterm_handler_back(self):
        def previous(signum, frame):
            pass

        for outcome in (factory.Terminated(), {"outcome": "idle"}):
            with self.subTest(outcome=type(outcome).__name__):
                tick = ({"side_effect": outcome} if isinstance(outcome, BaseException)
                        else {"return_value": outcome})
                with mock.patch.object(factory, "install_sigterm", return_value=previous), \
                        mock.patch.object(factory, "tick", **tick), \
                        mock.patch.object(backlog.signal, "signal") as put, \
                        contextlib.redirect_stderr(io.StringIO()):
                    backlog.main(["factory", "tick", str(self.path)])
                put.assert_called_once_with(signal.SIGTERM, previous)

    def test_a_tick_ended_by_sigterm_is_not_reported_as_a_failure(self):
        self.ok("enable")
        state = self.path.parent / "factory" / "state.json"
        state.write_text(json.dumps({"lastTick": "2026-12-14T15:00:00Z",
                                     "lastOutcome": "ended"}))
        self.assertEqual(self.ok("status").splitlines()[0], "factory: idle")

    def test_the_handler_is_installed_before_the_tick(self):
        order = []
        with mock.patch.object(factory, "install_sigterm",
                               side_effect=lambda: order.append("install")
                               or signal.getsignal(signal.SIGTERM)), \
                mock.patch.object(factory, "tick",
                                  side_effect=lambda path: order.append("tick")
                                  or {"outcome": "idle"}):
            self.assertEqual(backlog.main(["factory", "tick", str(self.path)]), 0)
        self.assertEqual(order, ["install", "tick"])

    def test_status_names_the_machine_stop_beside_the_projects_own(self):
        self.ok("enable")                                   # enable and status only: no tick
        self.ok("stop")
        machine = self.root / "machine"
        machine.mkdir(parents=True, exist_ok=True)
        (machine / "stop").write_text(json.dumps({"at": "2026-12-19T10:00:00Z",
                                                  "by": "telegram"}))
        everywhere = ("stop: stopped by telegram (the stop applies to every factory on this "
                      "computer)")
        lines = self.ok("status").splitlines()
        self.assertEqual(lines[0], "factory: stopped by cli")
        self.assertIn(everywhere, lines)
        self.ok("disable")                                  # switched off: both are said
        lines = self.ok("status").splitlines()
        self.assertEqual(lines[:3], ["factory: off", "stop: stopped by cli", everywhere])
        self.assertEqual(self.ok("resume").strip(),
                         "resumed (the stop applied to every factory on this computer)")
        self.assertNotIn("stop:", self.ok("status"))

    def test_config_set_refuses_a_duplicate_key_and_names_it(self):
        text = self.ok("config")
        where = factory_store.config_path(self.path)
        before = where.read_bytes() if where.exists() else None
        cfg_file = self.root / "cfg.json"
        # A second "questions" beside the printed one: json.loads would keep the last.
        nested = text.replace('"stages": {', '"stages": {\n    "questions": {"mode": "report"},', 1)
        self.assertNotEqual(nested, text)
        for doubled, key in ((nested, "questions"),
                             (text.rstrip()[:-1] + ', "enabled": true}', "enabled")):
            with self.subTest(key=key):
                cfg_file.write_text(doubled)
                r = self.factory("config", "--set", str(cfg_file))
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertEqual(r.stdout, "")
                self.assertEqual(r.stderr.strip(),
                                 f'error: the config file has the key "{key}" twice; keep one')
                self.assertEqual(where.read_bytes() if where.exists() else None, before)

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

    def test_status_names_each_stage_set_aside(self):
        self.ok("enable")                                   # enable and status only: no tick
        state = self.path.parent / "factory" / "state.json"
        now = factory_store.now_utc()
        began = factory_store.iso(now - timedelta(days=2))
        lately = factory_store.iso(now - timedelta(minutes=5))      # within 3 ticks of 10 min
        long_ago = factory_store.iso(now - timedelta(minutes=31))
        aside = {"verify": {"check": "setup", "detail": "npm ci failed: \x1b[2Jgone",
                            "since": began, "seen": long_ago, "item": "BL-002"},
                 "build": {"check": "fetch", "detail": "the remote could not be reached",
                           "since": began, "seen": lately, "item": "BL-001"},
                 "merge": {"check": "gh", "detail": "no login", "since": began,
                           "item": "BL-003"},                      # no seen: since stands in
                 "docs": {"check": "x", "detail": "no time", "item": "BL-004"}}
        state.write_text(json.dumps({"notNow": aside}))
        lines = self.ok("status").splitlines()
        self.assertEqual(lines[0], "factory: idle")
        shown = [line for line in lines if line.startswith("not now: ")]
        self.assertEqual(shown, [
            f"not now: build: fetch: the remote could not be reached (since {began})",
            "not now: docs: x: no time",
            f"not now: merge: gh: no login (since {began}; not checked since {began})",
            f"not now: verify: setup: npm ci failed: [2Jgone (since {began}; not checked "
            f"since {long_ago})"])
        self.assertEqual(self.status()["notNow"], {
            "build": dict(aside["build"], unchecked=False),
            "docs": dict(aside["docs"], unchecked=False),
            "merge": dict(aside["merge"], unchecked=True),
            "verify": dict(aside["verify"], unchecked=True)})
        self.assertNotIn("stale", "\n".join(shown))

    @staticmethod
    def soon():
        """A reset three days ahead, so that this week's ledger covers now."""
        return factory_store.iso(factory_store.now_utc() + timedelta(days=3))

    def lines(self, state=None, meter=None, events=()):
        """`factory status` after writing a state file, a machine meter and event lines."""
        self.ok("enable")
        folder = self.path.parent / "factory"
        if state is not None:
            (folder / "state.json").write_text(json.dumps(state))
        if meter is not None:
            (self.root / "machine").mkdir(exist_ok=True)
            (self.root / "machine" / "meter.json").write_text(json.dumps(meter))
        for kind, fields in events:
            factory_events.append(self.path, kind, **fields)
        return self.ok("status").splitlines()

    def test_status_head_on_hold_by_a_probe_kind(self):
        hold = {"kind": "limit", "since": "2026-12-14T15:00:00Z", "detail": "the plan's limit",
                "until": None, "nextProbeAt": "2026-12-14T16:00:00Z", "tries": 1}
        self.assertEqual(self.lines(state={"hold": hold})[0],
                         "factory: on hold (limit): the plan's limit; "
                         "next check at 2026-12-14T16:00:00Z")

    def test_status_head_on_hold_with_the_probe_switched_off(self):
        cfg = json.loads(self.ok("config"))
        cfg["probe"]["enabled"] = False
        draft = self.root / "draft.json"
        draft.write_text(json.dumps(cfg))
        self.ok("config", "--set", str(draft))
        hold = {"kind": "login", "since": "2026-12-14T15:00:00Z", "detail": "refused",
                "until": None, "nextProbeAt": "2026-12-14T16:00:00Z", "tries": 1}
        self.assertEqual(self.lines(state={"hold": hold})[0],
                         "factory: on hold (login): refused; "
                         "an item run will test it after 2026-12-14T16:00:00Z")

    def test_status_head_names_the_model_of_a_hold_and_how_it_ends(self):
        hold = {"kind": "login", "since": "2026-12-14T15:00:00Z", "detail": "refused",
                "until": None, "nextProbeAt": "2026-12-14T16:00:00Z", "tries": 1,
                "model": "claude-fable-5-2", "item": "BL-001", "stage": "groom"}
        self.assertEqual(self.lines(state={"hold": hold})[0],
                         'factory: on hold (login, model claude-fable-5-2): refused; '
                         'raised by BL-001 at groom; next check at 2026-12-14T16:00:00Z; '
                         'to end it, take BL-001 out ("factory leave BL-001") or change the '
                         'model its stage uses, then run "factory resume"')
        del hold["item"]                                 # raised by a probe: no item
        self.assertEqual(self.lines(state={"hold": hold})[0],
                         'factory: on hold (login, model claude-fable-5-2): refused; '
                         'next check at 2026-12-14T16:00:00Z; "factory resume" ends it')
        hold["model"] = "--no-such-flag"                 # a hand edit names no model
        self.assertEqual(self.lines(state={"hold": hold})[0],
                         "factory: on hold (login): refused; "
                         "next check at 2026-12-14T16:00:00Z")

    def test_status_says_when_the_last_probe_brought_no_reading(self):
        probe = {"at": "2026-12-14T15:00:00Z", "ok": True, "error": None,
                 "credentialExpiresAt": None, "meter": False}
        lines = self.lines(state={"probe": probe})
        self.assertIn("account: the last probe returned no usage reading; "
                      "the reserve is not enforced", lines)
        self.assertNotIn("account: no reading yet", lines)
        probe["meter"] = True
        self.assertIn("account: no reading yet", self.lines(state={"probe": probe}))

    def test_status_head_on_hold_on_a_model_with_the_probe_switched_off(self):
        cfg = json.loads(self.ok("config"))
        cfg["probe"]["enabled"] = False
        draft = self.root / "draft.json"
        draft.write_text(json.dumps(cfg))
        self.ok("config", "--set", str(draft))
        hold = {"kind": "service", "since": "2026-12-14T15:00:00Z", "detail": "HTTP 529",
                "until": None, "nextProbeAt": "2026-12-14T16:00:00Z", "tries": 1,
                "model": "opus"}
        self.assertEqual(self.lines(state={"hold": hold})[0],
                         'factory: on hold (service, model opus): HTTP 529; an item run will '
                         'test it after 2026-12-14T16:00:00Z; "factory resume" ends it')

    def test_status_head_on_hold_by_an_operator_kind(self):
        hold = {"kind": "overage", "since": "2026-12-14T15:00:00Z", "detail": "overage is on",
                "until": None, "nextProbeAt": None, "tries": 1}
        self.assertEqual(self.lines(state={"hold": hold})[0],
                         'factory: on hold (overage): overage is on; '
                         'run "factory resume" when it is fixed')

    def test_status_head_ranks_a_hold_below_running_and_above_an_error(self):
        hold = {"kind": "login", "since": "x", "detail": "d", "until": None,
                "nextProbeAt": "t", "tries": 1}
        head = self.lines(state={"hold": hold, "lastOutcome": "error"})[0]
        self.assertTrue(head.startswith("factory: on hold (login)"), head)
        run = {"id": "r", "stage": "groom", "item": "BL-001"}
        head = self.lines(state={"hold": hold, "run": run})[0]
        self.assertEqual(head, "factory: running groom for BL-001")

    def test_status_head_waiting_for_budget(self):
        for check in ("reserve", "share"):
            head = self.lines(state={"refused": {"check": check, "detail": "seven_day is at 85%"}})[0]
            self.assertEqual(head, "factory: waiting for budget, seven_day is at 85%")
        head = self.lines(state={"refused": {"check": "machine", "detail": "busy"}})[0]
        self.assertEqual(head, "factory: waiting, busy")

    def test_status_lines_for_the_account_and_this_week(self):
        meter = {"version": 1, "byModel": {}, "overage": None, "samples": {},
                 "windows": {"seven_day": {"utilization": 0.42,
                                           "resetsAt": self.soon(),
                                           "status": "allowed", "at": "2026-12-14T15:00:00Z"}}}
        event = ("run-finished", {"model": "claude-haiku-5-5",
                                  "usage": {"claude-haiku-5-5": {"costUSD": 1.5}}})
        lines = self.lines(meter=meter, events=[event])
        account = [x for x in lines if x.startswith("account:")]
        self.assertEqual(len(account), 1)
        self.assertRegex(account[0], r"^account: seven_day 42% \(resets \S+, "
                                     r"read \d+ min ago\)$")
        week = [x for x in lines if x.startswith("this week:")]
        self.assertEqual(week, ["this week: haiku $1.50 in 1 run"])
        self.assertEqual(lines.index(account[0]), lines.index(week[0]) - 1)
        self.assertTrue(lines[-1].startswith("items:"))

    def test_status_week_line_with_a_rate(self):
        cfg = json.loads(self.ok("config"))
        cfg["governor"]["ratePerPoint"] = {"seven_day": 0.5}
        draft = self.root / "draft.json"
        draft.write_text(json.dumps(cfg))
        self.ok("config", "--set", str(draft))
        meter = {"version": 1, "byModel": {}, "overage": None, "samples": {},
                 "windows": {"seven_day": {"utilization": 0.1,
                                           "resetsAt": self.soon(),
                                           "status": "allowed", "at": "2026-12-14T15:00:00Z"}}}
        events = [("run-finished", {"model": "haiku", "usage": {"haiku": {"costUSD": 1.0}}}),
                  ("run-finished", {"model": "haiku", "usage": {"haiku": {"costUSD": 0.25}}})]
        lines = self.lines(meter=meter, events=events)
        self.assertIn("this week: haiku $1.25 in 2 runs, about 2.5% of the week (share 20%)",
                      lines)

    def test_status_prints_the_days_job_when_it_ran_was_skipped_or_gave_up(self):
        def lines_with(record, day=None):
            state = factory_store.load_state(self.path)
            now = factory_store.now_utc()
            state["daily"] = {"day": day or factory_store.iso(now)[:10], "selected": False}
            if record is not None:
                state["daily"]["prioritize"] = record
            factory_store.save_state(self.path, state)
            with mock.patch.object(factory_machine, "read_meter",
                                   return_value={"windows": {}, "overage": None}):
                status = factory.status(self.path, now=now)
            return [x for x in backlog._factory_lines(status) if x.startswith("today:")]

        self.assertEqual(lines_with(None), [])
        self.assertEqual(lines_with({"outcome": None, "attempts": 0, "error": None}), [])
        self.assertEqual(lines_with({"outcome": "ok", "attempts": 0, "error": None}),
                         ["today: prioritize ran"])
        self.assertEqual(lines_with({"outcome": "skipped", "attempts": 0,
                                     "error": "the outcome goals are empty"}),
                         ["today: prioritize skipped (the outcome goals are empty)"])
        self.assertEqual(lines_with({"outcome": "gave-up", "attempts": 3, "error": "bad"}),
                         ["today: prioritize gave up after 3 attempts (bad)"])
        self.assertEqual(lines_with({"outcome": None, "attempts": 1, "error": "bad"}),
                         ["today: prioritize failed 1 time, tried again later (bad)"])
        self.assertEqual(lines_with({"outcome": "ok", "attempts": 0, "error": None},
                                    day="2000-01-01"), [])        # not today: not shown

    def test_status_says_when_the_budget_could_not_be_read(self):
        with mock.patch.object(factory_machine, "read_meter", side_effect=OSError("denied")):
            status = factory.status(self.path)
        lines = backlog._factory_lines(status)
        self.assertIn("account: the budget could not be read", lines)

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

    def test_a_stop_for_every_factory_is_shown_and_resumed(self):
        self.ok("enable")
        machine = self.root / "machine"
        machine.mkdir()
        (machine / "stop").write_text('{"at": "2026-12-14T15:00:00Z", "by": "telegram"}')
        self.assertEqual(self.ok("status").splitlines()[0],
                         "factory: stopped by telegram (the stop applies to every factory on "
                         "this computer)")
        self.assertIs(self.status()["stopped"]["everywhere"], True)
        self.assertEqual(self.ok("resume").strip(),
                         "resumed (the stop applied to every factory on this computer)")
        self.assertFalse((machine / "stop").exists())
        self.assertEqual(self.ok("resume").strip(), "was not stopped")

    def test_resume_says_how_many_decisions_the_next_tick_settles(self):
        cfg = factory_store.load_config(self.path)
        cfg["enabled"] = True
        cfg["stages"]["questions"]["mode"] = "on"
        factory_store.save_config(self.path, cfg)
        data = core.load(self.path)
        item = core.add_item(data, name="Export the report")
        core.set_factory(data, item["id"], {
            "stage": "decide", "stageSince": "2026-01-01T00:00:00Z", "attempts": {},
            "questions": {"at": "2026-01-01T00:00:00Z", "run": "r-q",
                          "screenedAt": "2026-01-01T00:00:00Z", "screenRun": "r-s",
                          "asked": 1, "assumed": 0, "answered": 0, "dropped": 0},
            "decisions": [{"id": "Q1", "question": "Which format?",
                           "options": [{"key": "a", "label": "CSV", "leadsTo": "A sheet."},
                                       {"key": "b", "label": "JSON", "leadsTo": "Tools."}],
                           "recommended": "a", "reversible": True, "door": None,
                           "raisedAt": "2026-01-01T00:00:00Z", "raisedBy": "factory",
                           "deadline": "2026-01-03T00:00:00Z"}]})
        core.save(self.path, data)
        self.ok("stop")
        self.assertEqual(self.ok("resume").splitlines(), [
            "resumed",
            "1 overdue decision(s) will take their recommended answer on the next tick"])

    def put_hold(self, kind):
        state = factory_store.load_state(self.path)
        state["hold"] = {"kind": kind, "since": "2026-12-14T15:00:00Z", "detail": "d",
                         "until": None, "nextProbeAt": None, "tries": 1}
        factory_store.save_state(self.path, state)

    def test_resume_clears_an_operator_hold(self):
        self.put_hold("connectors")
        self.assertEqual(self.ok("resume").splitlines(),
                         ["was not stopped", "the hold is cleared (connectors): d"])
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

    def add(self, name, *flags):
        r = _run("add", str(self.path), "--name", name, *flags, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def test_select_report_lists_what_would_be_taken_and_writes_nothing(self):
        a = self.add("Alpha")
        b = self.add("Beta", "--priority", "high")
        c = self.add("Gamma", "--depends", a)
        self.add("Delta", "--priority", "low")
        self.add("Epsilon", "--priority", "low")
        before = self.path.read_bytes()
        out = self.ok("select", "--report")
        self.assertEqual(out.splitlines(), [f"{b}  high  Beta", f"{a}  medium  Alpha",
                                            "BL-004  low  Delta"])
        self.assertNotIn(c, out)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse((self.path.parent / "factory").exists())

    def test_select_report_says_why_nothing_would_be_taken(self):
        self.assertEqual(self.ok("select", "--report").strip(),
                         "nothing to select: no open item is ready")
        self.add("Alpha", "--status", "shipped")
        self.assertEqual(self.ok("select", "--report").strip(),
                         "nothing to select: no open item is ready")

    def test_select_without_report_is_a_usage_error(self):
        r = self.factory("select")
        self.assertEqual(r.returncode, 2)
        self.assertIn("--report", r.stderr)
        self.assertFalse((self.path.parent / "factory").exists())


REVIEW_BRIEF = {"acceptance": ["It downloads."], "notInScope": [], "paths": ["src/app.py"],
                "check": "Download it.", "size": "small"}


class FactoryReviewCliTest(_Cli):
    """`factory review <backlog> <id> --accept | --send-back NOTE | --remove`."""

    def waiting(self, route="operator-merges"):
        item_id = self.add("Export the report")
        data = core.load(self.path)
        item = core.get_item(data, item_id)
        mine, near = factory_stages.basis_hashes(item, data)
        triage = {"at": "2026-12-10T11:00:00Z", "run": "r-t", "route": route,
                  "confirmedBy": None, "evaluated": True, "questions": [],
                  "scores": {"selfContained": 2, "narrow": 1, "unambiguous": 2, "checkable": 2}}
        core.set_factory(data, item_id, {
            "stage": "decide", "stageSince": "2026-12-10T11:00:00Z", "attempts": {},
            "groom": {"at": "2026-12-10T10:00:00Z", "run": "r-g", "verdict": "stands",
                      "summary": "Still needed.", "applied": False,
                      "pending": {"brief": REVIEW_BRIEF,
                                  "notes": "Groomed by the factory on 2026-12-10: Still needed."},
                      "basis": {"item": mine, "neighbours": near, "head": None,
                                "paths": ["src/app.py"]}},
            "triage": triage,
            "review": {"since": "2026-12-10T11:00:00Z", "reasons": ["groom-report"]}})
        core.save(self.path, data)
        return item_id

    def add(self, name):
        r = _run("add", str(self.path), "--name", name, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def row(self, item_id):
        return core.get_item(core.load(self.path), item_id)

    def test_accept(self):
        a = self.waiting()
        self.assertEqual(self.ok("review", a, "--accept").strip(),
                         f"{a}: accepted, route operator-merges, now at build")
        obj = self.row(a)["factory"]
        self.assertEqual((obj["stage"], obj["triage"]["confirmedBy"]), ("build", "cli"))
        self.assertIn("--- end of factory brief ---", self.row(a)["description"])

    def test_accept_with_a_route_and_without_the_groom_changes(self):
        a = self.waiting()
        out = self.ok("review", a, "--accept", "--route", "needs-decisions", "--no-groom")
        self.assertEqual(out.strip(), f"{a}: accepted, route needs-decisions, now at questions")
        self.assertEqual(self.row(a)["description"], "")
        event = self.status()["recent"][0]
        self.assertEqual((event["type"], event["by"], event["agreed"]),
                         ("review-settled", "cli", False))

    def test_send_back(self):
        a = self.waiting()
        self.assertEqual(self.ok("review", a, "--send-back", "Check the columns.").strip(),
                         f"{a}: sent back to groom")
        obj = self.row(a)["factory"]
        self.assertEqual((obj["stage"], obj["concern"]), ("groom", "Check the columns."))

    def test_remove(self):
        a = self.waiting()
        self.assertEqual(self.ok("review", a, "--remove").strip(),
                         f"{a}: removed and excluded from selection")
        self.assertNotIn("factory", self.row(a))
        self.assertEqual(json.loads(self.ok("config"))["stages"]["select"]["exclude"], [a])

    def test_since_names_the_review_the_operator_saw(self):
        a = self.waiting()
        before = self.path.read_bytes()
        r = self.factory("review", a, "--accept", "--since", "2026-12-09T08:00:00Z")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr.strip(),
                         f"error: {a} changed since you looked (it is now at decide since "
                         "2026-12-10T11:00:00Z); look at it again before you decide")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.ok("review", a, "--accept", "--since", "2026-12-10T11:00:00Z")
                         .strip(), f"{a}: accepted, route operator-merges, now at build")

    def test_the_help_says_what_no_since_means(self):
        help_text = " ".join(self.ok("review", "BL-001", "--help").split())
        self.assertIn("--since", help_text)
        self.assertIn("acts on the item as it is now", help_text)

    def test_an_item_closed_by_hand_is_refused_in_one_line(self):
        a = self.waiting()
        r = _run("edit", str(self.path), a, "--status", "discarded", env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.factory("review", a, "--accept")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr.strip(),
                         f"error: {a} is already discarded: no tick closes it while the "
                         "factory is switched off or stopped; remove takes it out of the "
                         "factory now")
        self.assertEqual(self.ok("review", a, "--remove").strip(), f"{a}: removed")

    def test_exactly_one_action(self):
        a = self.waiting()
        before = self.path.read_bytes()
        for args in ((), ("--accept", "--remove"), ("--accept", "--send-back", "x"),
                     ("--accept", "--route", "fast")):
            with self.subTest(args=args):
                self.assertEqual(self.factory("review", a, *args).returncode, 2)
        self.assertEqual(self.path.read_bytes(), before)

    def test_a_refusal_is_one_error_line(self):
        a = self.waiting()
        before = self.path.read_bytes()
        for args, message in (
                (("--remove", "--route", "hands-off"),
                 "--route and --no-groom go only with --accept"),
                (("--send-back", "x", "--no-groom"),
                 "--route and --no-groom go only with --accept"),
                (("--send-back", "x" * 501), "the note must be at most 500 characters")):
            with self.subTest(args=args):
                r = self.factory("review", a, *args)
                self.assertEqual(r.returncode, 1)
                self.assertEqual(r.stdout, "")
                lines = r.stderr.strip().splitlines()
                self.assertTrue(lines[0].startswith("error: "), r.stderr)
                self.assertIn(message, r.stderr)
                self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(self.path.read_bytes(), before)
        r = self.factory("review", "BL-999", "--remove")
        self.assertEqual(r.returncode, 1)
        self.assertIn("BL-999", r.stderr)

    def test_the_write_lock_is_taken_once_and_the_line_committed(self):
        a = self.waiting()
        taken, real = [], backlog.core.write_lock

        def counting(path):
            taken.append(path)
            return real(path)

        with mock.patch.object(backlog.core, "write_lock", counting), \
                mock.patch.object(factory, "_commit") as commit, \
                mock.patch("sys.stdout"):
            code = backlog.main(["factory", "review", str(self.path), a, "--accept"])
        self.assertEqual(code, 0)
        self.assertEqual(len(taken), 1)
        commit.assert_called_once()
        self.assertEqual(commit.call_args[0][1],
                         [f"factory: {a} accepted, route operator-merges, now at build"])

    def test_a_config_that_cannot_be_saved_is_an_error_after_the_row(self):
        a = self.waiting()
        with mock.patch.object(factory_store, "save_config", side_effect=OSError("read-only")), \
                mock.patch.object(factory, "_commit") as commit, \
                mock.patch("sys.stdout"), mock.patch("sys.stderr") as err:
            code = backlog.main(["factory", "review", str(self.path), a, "--remove"])
        self.assertEqual(code, 1)
        self.assertNotIn("factory", self.row(a))
        commit.assert_called_once()
        self.assertIn("could not be added to stages.select.exclude",
                      "".join(str(c[0][0]) for c in err.write.call_args_list))


SINCE = "2026-12-18T10:00:00Z"
RAISED = "2026-12-18T10:00:00Z"
# Far ahead on purpose: the command line reads the real clock, and a deadline
# that had passed would turn "not yet due" cases into "overdue" ones.
DEADLINE = "2099-12-20T10:00:00Z"
FORMATS = [{"key": "a", "label": "CSV", "leadsTo": "Spreadsheets open it."},
           {"key": "b", "label": "JSON", "leadsTo": "Scripts read it."}]
ASSUMED = {"question": "Where does the export live?", "answer": "Beside the report module.",
           "source": None}
CITED = {"question": "Who sees it?", "answer": "Admins only.",
         "source": {"kind": "file", "ref": "src/auth.py"}}
FORMS = ('factory decide <path> <id> <Qn> --option KEY | --text TEXT; '
         'factory decide <path> <id> --assumption N --text TEXT; '
         'factory decide <path> <id> --continue')


def a_decision(n, reversible=True, **over):
    d = {"id": f"Q{n}", "question": f"Which format does export {n} use?",
         "context": "The format decides what the downstream tool can read.",
         "options": [dict(o) for o in FORMATS], "recommended": "a", "reversible": reversible,
         "door": None if reversible else "money", "raisedAt": RAISED, "raisedBy": "factory",
         "deadline": DEADLINE if reversible else None}
    d.update(over)
    return d


class _Decisions(_Cli):
    """Items waiting at decide (or gone on to build) with decision records,
    built in-process as the screen leaves them."""

    def setUp(self):
        super().setUp()
        self.set_mode("report")

    def set_mode(self, mode):
        cfg = factory_store.load_config(self.path)
        cfg["stages"]["questions"]["mode"] = mode
        factory_store.save_config(self.path, cfg)

    def put(self, decided=(), assumed=(ASSUMED,), stage="decide", since=SINCE, name="Export",
            review=None, screened=True, confirmed=None):
        data = core.load(self.path)
        item = core.add_item(data, name=name, description="Export the weekly report.")
        questions = {"at": RAISED, "run": "r-q", "asked": len(decided), "assumed": len(assumed),
                     "answered": 0, "dropped": 0}
        if screened:
            questions.update(screenedAt=RAISED, screenRun="r-s")
        obj = {"stage": stage, "stageSince": since, "attempts": {}, "questions": questions,
               "decisions": [dict(d) for d in decided],
               "assumptions": [dict(a) for a in assumed]}
        if review:
            obj["review"] = {"since": since, "reasons": [review]}
        if confirmed:
            obj["confirmedAt"] = confirmed
        core.set_factory(data, item["id"], obj)
        core.save(self.path, data)
        return item["id"]

    def obj(self, item_id):
        return core.get_item(core.load(self.path), item_id)["factory"]

    def seed(self, *questions):
        import factory_precedents
        doc = factory_precedents.load(self.path)
        for n, question in enumerate(questions):
            factory_precedents.add(self.path, doc, "BL-009", question, f"Answer {n + 1}.", None,
                                   factory_store.parse_iso(f"2026-12-1{n + 1}T09:00:00Z"))

    def precedents(self):
        import factory_precedents
        return factory_precedents.load(self.path)["precedents"]

    def in_process(self, *argv):
        """backlog.main(argv) with the lock counted and the commit caught."""
        taken, real = [], backlog.core.write_lock

        def counting(path):
            taken.append(path)
            return real(path)

        with mock.patch.object(backlog.core, "write_lock", counting), \
                mock.patch.object(factory, "_commit") as commit, \
                mock.patch("sys.stdout"), mock.patch("sys.stderr"):
            code = backlog.main(list(argv))
        return code, taken, commit


class FactoryDecisionsCliTest(_Decisions):
    """`factory decisions <backlog> [--json]`."""

    def test_nothing_waiting(self):
        self.assertEqual(self.ok("decisions").strip(), "no decisions are waiting")
        self.assertEqual(json.loads(self.ok("decisions", "--json")), [])

    def test_open_settled_and_assumed_in_mode_report(self):
        settled = a_decision(4, answer={"option": "b", "by": "operator", "via": "tab",
                                        "at": "2026-12-18T11:00:00Z"})
        by_default = a_decision(5, answer={"option": "a", "by": "default",
                                           "at": "2026-12-18T11:00:00Z"})
        a = self.put([a_decision(1), a_decision(2, reversible=False),
                      a_decision(3, suggested={"precedent": "D-003", "option": "b",
                                               "fits": False}),
                      settled, by_default], [ASSUMED, CITED])
        self.assertEqual(self.ok("decisions").splitlines(), [
            f"{a}  decide  Export",
            "  Q1  Which format does export 1 use?",
            "      a) CSV: Spreadsheets open it. (recommended)",
            "      b) JSON: Scripts read it.",
            f"      deadline {DEADLINE}: nothing is applied in mode report",
            "  Q2  Which format does export 2 use?",
            "      a) CSV: Spreadsheets open it. (recommended)",
            "      b) JSON: Scripts read it.",
            "      one-way door (money): answer here or in the Decisions tab",
            "  Q3  Which format does export 3 use?",
            "      a) CSV: Spreadsheets open it. (recommended)",
            "      b) JSON: Scripts read it.",
            "      precedent D-003 suggests b (the screen doubts it fits: it waits for you)",
            "  Q4  Which format does export 4 use?  ->  JSON. Scripts read it. (you)",
            "  Q5  Which format does export 5 use?  ->  CSV. Spreadsheets open it. "
            "(the default at the deadline)",
            "  assumptions:",
            "    1. Where does the export live?  ->  Beside the report module. (no source)",
            "    2. Who sees it?  ->  Admins only. (file src/auth.py)",
        ])

    def test_in_mode_on_the_deadline_names_the_option_the_factory_uses(self):
        self.set_mode("on")
        a = self.put([a_decision(1, recommended="b")], [])
        self.assertIn(f"      deadline {DEADLINE}: the factory uses JSON",
                      self.ok("decisions").splitlines())
        self.assertNotIn("assumptions:", self.ok("decisions"))
        self.assertTrue(a)

    PASSED = "2026-12-01T10:00:00Z"

    def deadline_line(self):
        return next(line for line in self.ok("decisions").splitlines()
                    if line.startswith("      deadline "))

    def test_a_passed_deadline_in_mode_report_says_what_would_have_been_used(self):
        self.put([a_decision(1, deadline=self.PASSED)], [])
        self.assertEqual(self.deadline_line(),
                         f"      deadline {self.PASSED} passed: the factory would have used CSV")

    def test_a_passed_deadline_in_mode_on_waits_for_a_factory_that_does_not_run(self):
        self.set_mode("on")
        self.put([a_decision(1, deadline=self.PASSED)], [])
        later = (f"      deadline {self.PASSED} passed: the factory uses CSV on the first tick "
                 "after it runs again")
        self.assertEqual(self.deadline_line(), later)              # switched off
        self.ok("enable")                                          # enable only: no tick
        self.assertEqual(self.deadline_line(),
                         f"      deadline {self.PASSED} passed: the factory uses CSV on its "
                         "next tick")
        self.ok("stop")
        self.assertEqual(self.deadline_line(), later)              # stopped

    def test_an_item_at_build_promises_no_default(self):
        # The deadline settles only items at decide: one put at build by
        # hand with an open decision is told so, in either mode.
        a = self.put([a_decision(1, deadline=self.PASSED), a_decision(2),
                      a_decision(3, reversible=False)], [], stage="build")
        for mode in ("on", "report"):
            with self.subTest(mode=mode):
                self.set_mode(mode)
                lines = self.ok("decisions").splitlines()
                self.assertEqual(lines[0], f"{a}  build  Export")
                self.assertFalse(any(line.startswith("      deadline ") for line in lines))
                self.assertEqual(lines.count("      Nothing is applied while it is at build."), 2)
                self.assertIn("      one-way door (money): answer here or in the Decisions tab",
                              lines)

    def test_an_item_that_gained_a_door_shows_no_deadline(self):
        # The next tick makes its decisions one-way instead.
        self.set_mode("on")
        cfg = factory_store.load_config(self.path)
        cfg["oneWayDoors"] = [{"name": "reports", "words": ["report"], "paths": []}]
        factory_store.save_config(self.path, cfg)
        self.put([a_decision(1, deadline=self.PASSED)], [])
        out = self.ok("decisions")
        self.assertNotIn("      deadline ", out)
        self.assertNotIn("the factory uses", out)

    def test_an_item_put_at_decide_by_hand_promises_no_default(self):
        # Screened in an earlier stay, its deadline long passed: the tick
        # applies no default to it (_takes_defaults), and nothing says one.
        self.set_mode("on")
        a = self.put([a_decision(1, deadline=self.PASSED)], [], stage="groom")
        self.ok("set-stage", a, "decide")
        self.ok("enable")
        out = self.ok("decisions")
        self.assertIn(f"{a}  decide  Export", out)
        self.assertNotIn("      deadline ", out)
        self.assertNotIn("the factory uses", out)
        self.assertIsNone(self.obj(a)["decisions"][0]["deadline"])

    def test_texts_from_the_backlog_are_printed_one_clean_line_each(self):
        dirty = "Evil\x1b[2K\rname forged"
        settled = a_decision(2, answer={"text": "Fine\x1b[31m\rred", "by": "operator",
                                        "via": "cli", "at": "2026-12-18T11:00:00Z"},
                             options=[], recommended=None)
        a = self.put([a_decision(1, question="Which\x1b[2J\rformat now?",
                                 options=[{"key": "a", "label": "C\x1bSV", "leadsTo": "x\ry"},
                                          {"key": "b", "label": "JSON", "leadsTo": "z w"}]),
                      settled],
                     [{"question": "Where\x1b[1A\r?", "answer": "Here there.",
                       "source": {"kind": "file", "ref": "src/\x1b[0mapp.py"}}],
                     name=dirty)
        out = self.ok("decisions")
        for bad in ("\x1b", "\r", " "):
            self.assertNotIn(bad, out)
        self.assertEqual(out.splitlines(), [
            f"{a}  decide  Evil [2K name forged",
            "  Q1  Which [2J format now?",
            "      a) C SV: x y (recommended)",
            "      b) JSON: z w",
            f"      deadline {DEADLINE}: nothing is applied in mode report",
            "  Q2  Which format does export 2 use?  ->  Fine [31m red (you)",
            "  assumptions:",
            "    1. Where [1A ?  ->  Here there. (file src/ [0mapp.py)"])

    def test_status_names_the_waiting_decisions_while_the_stage_is_on(self):
        self.put([a_decision(1), a_decision(2, deadline=self.PASSED)], [])
        self.put([a_decision(1)], [], stage="groom")           # not at decide: not counted
        line = (f"decisions: 2 waiting (1 overdue), mode report; see: factory decisions "
                f"{self.path}")
        self.assertIn(line, self.ok("status").splitlines())
        self.set_mode("on")
        self.assertIn(line.replace("mode report", "mode on"), self.ok("status").splitlines())
        self.set_mode("off")
        self.assertNotIn("decisions:", self.ok("status"))

    def test_a_written_answer_and_a_precedent_answer_are_named(self):
        a = self.put([a_decision(1, options=[], recommended=None,
                                 answer={"text": "Plain text.", "by": "operator", "via": "cli",
                                         "at": "2026-12-18T11:00:00Z"}),
                      a_decision(2, answer={"option": "a", "by": "precedent",
                                            "precedent": "D-002",
                                            "at": "2026-12-18T11:00:00Z"})], [])
        self.assertEqual(self.ok("decisions").splitlines()[1:3], [
            "  Q1  Which format does export 1 use?  ->  Plain text. (you)",
            "  Q2  Which format does export 2 use?  ->  CSV. Spreadsheets open it. "
            "(precedent D-002)"])
        self.assertTrue(a)

    def test_an_item_waiting_only_for_continue(self):
        a = self.put([], [])
        self.assertEqual(self.ok("decisions").splitlines(), [
            f"{a}  decide  Export",
            f'  nothing to ask: run "factory decide <path> {a} --continue"'])

    def test_items_at_decide_oldest_first_then_items_at_build(self):
        built = self.put([], [CITED], stage="build", since="2026-12-01T00:00:00Z",
                         name="Built")
        late = self.put([a_decision(1)], [], since="2026-12-18T12:00:00Z", name="Late")
        early = self.put([a_decision(1)], [], since="2026-12-17T12:00:00Z", name="Early")
        self.put([], [], stage="build", name="Nothing recorded")
        self.put([], [], review="groom-report", screened=False, name="A groom card")
        heads = [line for line in self.ok("decisions").splitlines()
                 if not line.startswith(" ")]
        self.assertEqual(heads, [f"{early}  decide  Early", f"{late}  decide  Late",
                                 f"{built}  build  Built"])

    def test_json(self):
        a = self.put([a_decision(1)], [ASSUMED], confirmed=None)
        b = self.put([], [CITED], stage="build", confirmed="2026-12-18T11:00:00Z")
        listed = json.loads(self.ok("decisions", "--json"))
        self.assertEqual(listed, [
            {"id": a, "name": "Export", "stage": "decide", "stageSince": SINCE,
             "decisions": [a_decision(1)], "assumptions": [ASSUMED], "confirmedAt": None},
            {"id": b, "name": "Export", "stage": "build", "stageSince": SINCE,
             "decisions": [], "assumptions": [CITED],
             "confirmedAt": "2026-12-18T11:00:00Z"}])

    def test_it_writes_nothing(self):
        self.put([a_decision(1)])
        before = self.path.read_bytes()
        self.ok("decisions")
        self.assertEqual(self.path.read_bytes(), before)


class FactoryDecideCliTest(_Decisions):
    """`factory decide <backlog> <id> ...`: the three forms."""

    def test_an_option_answers_the_decision(self):
        a = self.put([a_decision(1), a_decision(2)])
        self.assertEqual(self.ok("decide", a, "Q1", "--option", "b").strip(),
                         f"{a}: Q1 answered, now at decide")
        answer = self.obj(a)["decisions"][0]["answer"]
        self.assertEqual((answer["option"], answer["by"], answer["via"], answer["precedent"]),
                         ("b", "operator", "cli", "D-001"))
        self.assertEqual(self.precedents()[0]["answer"], "JSON. Scripts read it.")

    def test_a_written_answer_with_a_note_and_no_precedent(self):
        a = self.put([a_decision(1), a_decision(2)])
        out = self.ok("decide", a, "Q1", "--text", "Plain text.", "--note", "Simplest.",
                      "--no-precedent", "--since", SINCE)
        self.assertEqual(out.strip(), f"{a}: Q1 answered, now at decide")
        answer = self.obj(a)["decisions"][0]["answer"]
        self.assertEqual((answer["text"], answer["note"], answer["via"]),
                         ("Plain text.", "Simplest.", "cli"))
        self.assertNotIn("precedent", answer)
        self.assertEqual(self.precedents(), [])

    def test_the_last_open_answer_moves_the_item_to_build(self):
        a = self.put([a_decision(1)])
        self.assertEqual(self.ok("decide", a, "Q1", "--option", "a").strip(),
                         f"{a}: Q1 answered, now at build")

    def test_an_assumption_is_disputed_by_its_number(self):
        a = self.put([a_decision(1)], [ASSUMED, CITED])
        out = self.ok("decide", a, "--assumption", "2", "--text", "Everyone.")
        self.assertEqual(out.strip(), f"{a}: assumption 2 is now Q2, answered, now at decide")
        obj = self.obj(a)
        self.assertEqual(obj["assumptions"], [ASSUMED])
        q2 = obj["decisions"][1]
        self.assertEqual((q2["question"], q2["raisedBy"], q2["answer"]["text"],
                          q2["answer"]["via"]), ("Who sees it?", "operator", "Everyone.", "cli"))

    def test_an_assumption_number_out_of_range_is_refused(self):
        a = self.put([a_decision(1)], [ASSUMED])
        before = self.path.read_bytes()
        for n in ("0", "2"):
            with self.subTest(n=n):
                r = self.factory("decide", a, "--assumption", n, "--text", "x")
                self.assertEqual(r.returncode, 1)
                self.assertIn(f"{a} has no assumption {n} (it has 1)", r.stderr)
        self.assertEqual(self.path.read_bytes(), before)

    def test_continue_confirms(self):
        a = self.put([], [ASSUMED])
        self.assertEqual(self.ok("decide", a, "--continue", "--since", SINCE).strip(),
                         f"{a}: confirmed, now at build")
        self.assertEqual(self.obj(a)["stage"], "build")

    def test_a_wrong_combination_names_the_three_forms(self):
        a = self.put([a_decision(1)], [ASSUMED])
        before = self.path.read_bytes()
        for args in ((), ("Q1",), ("Q1", "--option", "a", "--text", "x"),
                     ("--option", "a"), ("--text", "x"),
                     ("Q1", "--option", "a", "--continue"), ("Q1", "--continue"),
                     ("--continue", "--note", "x"), ("--continue", "--no-precedent"),
                     ("--continue", "--text", "x"), ("--assumption", "1"),
                     ("--assumption", "1", "--option", "a"),
                     ("Q1", "--assumption", "1", "--text", "x"),
                     ("--assumption", "1", "--continue")):
            with self.subTest(args=args):
                r = self.factory("decide", a, *args)
                self.assertEqual(r.returncode, 1, r.stderr)
                self.assertEqual(r.stdout, "")
                self.assertEqual(r.stderr.strip().splitlines(),
                                 [f"error: give one of: {FORMS}"])
        self.assertEqual(self.path.read_bytes(), before)

    def test_an_argument_the_parser_refuses_is_a_usage_error(self):
        a = self.put([a_decision(1)])
        self.assertEqual(self.factory("decide", a, "--assumption", "one", "--text", "x")
                         .returncode, 2)

    def test_a_refusal_from_the_decision_is_one_error_line(self):
        a = self.put([a_decision(1)])
        before = self.path.read_bytes()
        for args, message in ((("Q1", "--option", "c"),
                               f"{a} Q1 has no option 'c': its options are a, b"),
                              (("Q9", "--option", "a"), f"{a} has no decision Q9"),
                              (("--continue",), f"{a} has 1 open decision: answer them first")):
            with self.subTest(args=args):
                r = self.factory("decide", a, *args)
                self.assertEqual(r.returncode, 1)
                self.assertEqual(r.stdout, "")
                self.assertEqual(r.stderr.strip(), f"error: {message}")
        self.assertEqual(self.path.read_bytes(), before)

    def test_a_since_the_item_moved_from_writes_nothing(self):
        a = self.put([a_decision(1)])
        before = self.path.read_bytes()
        r = self.factory("decide", a, "Q1", "--option", "a", "--since", "2026-12-17T00:00:00Z")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr.strip(),
                         f"error: {a} changed since you looked (it is now at decide since "
                         f"{SINCE}); look at it again before you answer")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.precedents(), [])

    def test_the_write_lock_is_taken_once_and_the_line_committed(self):
        a = self.put([a_decision(1), a_decision(2)], [ASSUMED])
        b = self.put([], [])
        for argv, line in (
                (("decide", str(self.path), a, "Q1", "--option", "a"),
                 f"factory: {a} Q1 answered, now at decide"),
                (("decide", str(self.path), a, "--assumption", "1", "--text", "Here."),
                 f"factory: {a} assumption 1 is now Q3, answered, now at decide"),
                (("decide", str(self.path), b, "--continue"),
                 f"factory: {b} confirmed, now at build")):
            with self.subTest(argv=argv):
                code, taken, commit = self.in_process("factory", *argv)
                self.assertEqual(code, 0)
                self.assertEqual(len(taken), 1)
                commit.assert_called_once()
                self.assertEqual(commit.call_args[0], (self.path.resolve(), [line]))

    def test_a_precedent_that_cannot_be_kept_still_commits_the_answer(self):
        import factory_precedents
        a = self.put([a_decision(1), a_decision(2)])
        with mock.patch.object(factory_precedents, "add",
                               side_effect=core.BacklogError("disk full")):
            code, taken, commit = self.in_process("factory", "decide", str(self.path), a, "Q1",
                                                  "--option", "a")
        self.assertEqual(code, 1)
        self.assertEqual(len(taken), 1)
        self.assertEqual(commit.call_args[0][1], [f"factory: {a} Q1 answered, now at decide"])
        self.assertEqual(self.obj(a)["decisions"][0]["answer"]["option"], "a")

    def test_a_refusal_commits_nothing(self):
        a = self.put([a_decision(1)])
        code, taken, commit = self.in_process("factory", "decide", str(self.path), a, "Q1",
                                              "--option", "z")
        self.assertEqual(code, 1)
        commit.assert_not_called()


class FactoryPrecedentsCliTest(_Decisions):
    """`factory precedents <backlog> [--retire D-NNN] [--json]`."""

    def test_none_yet(self):
        self.assertEqual(self.ok("precedents").strip(), "no precedents yet")
        self.assertEqual(json.loads(self.ok("precedents", "--json")), [])

    def test_the_list_newest_first_with_the_retired_marked(self):
        self.seed("Which format?", "Who sees it?", "Where does it live?")
        self.assertEqual(self.ok("precedents", "--retire", "D-002").strip(), "D-002: retired")
        retired = next(p for p in self.precedents() if p["id"] == "D-002")["retiredAt"]
        self.assertEqual(self.ok("precedents").splitlines(), [
            "D-003  2026-12-13  BL-009  Where does it live?  ->  Answer 3.",
            "D-002  2026-12-12  BL-009  Who sees it?  ->  Answer 2.  "
            f"(retired {retired[:10]})",
            "D-001  2026-12-11  BL-009  Which format?  ->  Answer 1."])
        listed = json.loads(self.ok("precedents", "--json"))
        self.assertEqual([p["id"] for p in listed], ["D-003", "D-002", "D-001"])
        self.assertEqual(listed[1]["retiredAt"], retired)

    def test_retiring_an_unknown_or_retired_one_is_refused(self):
        self.seed("Which format?")
        self.ok("precedents", "--retire", "D-001")
        for pid, message in (("D-009", "no precedent D-009"),
                             ("D-001", "precedent D-001 is already retired")):
            with self.subTest(pid=pid):
                r = self.factory("precedents", "--retire", pid)
                self.assertEqual(r.returncode, 1)
                self.assertIn(message, r.stderr)

    def test_retire_takes_the_lock_once_and_commits_its_line(self):
        self.seed("Which format?")
        code, taken, commit = self.in_process("factory", "precedents", str(self.path),
                                              "--retire", "D-001")
        self.assertEqual(code, 0)
        self.assertEqual(len(taken), 1)
        self.assertEqual(commit.call_args[0],
                         (self.path.resolve(), ["factory: precedent D-001 retired"]))

    def test_texts_from_the_file_are_printed_one_clean_line_each(self):
        # The file is committed and arrives with a pull. Its question, answer and note
        # are held to one plain line on load; its times are not, and are printed.
        factory_store.precedents_path(self.path).parent.mkdir(parents=True, exist_ok=True)
        factory_store.precedents_path(self.path).write_text(json.dumps({
            "version": 1, "counter": 2, "precedents": [
                {"id": "D-001", "at": "2026\x1b[2J\r -12-11T09:00:00Z", "item": "BL-009",
                 "question": "Which format?", "answer": "CSV.", "note": None,
                 "retiredAt": "\x1b[1A\r 2026-12-12T09:00:00Z"},
                {"id": "D-002", "at": "2026-12-12T09:00:00Z", "item": "BL-009",
                 "question": "Who sees it?", "answer": "Admins.", "note": None,
                 "retiredAt": None}]}))
        out = self.ok("precedents")
        for bad in ("\x1b", "\r", " "):
            self.assertNotIn(bad, out)
        self.assertEqual(out.splitlines(), [
            "D-002  2026-12-12  BL-009  Who sees it?  ->  Admins.",
            "D-001  2026 [2J -  BL-009  Which format?  ->  CSV.  (retired [1A 2026-1)"])

    def test_a_damaged_file_is_an_error(self):
        factory_store.precedents_path(self.path).parent.mkdir(parents=True, exist_ok=True)
        factory_store.precedents_path(self.path).write_text("{not json")
        r = self.factory("precedents")
        self.assertEqual(r.returncode, 1)
        self.assertIn("precedents.json is not valid JSON", r.stderr)


TOKEN = "123456789:AAH-fake_TOKEN-for-tests-only-0123"


class FactoryTelegramCliTest(_Cli):
    """`factory telegram <backlog> setup | test | status | install | uninstall
    | poll`. HOME is a temporary folder, so no real plist is ever read and
    launchctl is never asked; install and uninstall run in-process with a
    fake launchctl."""

    def setUp(self):
        super().setUp()
        self.home = self.root / "home"
        self.home.mkdir()
        self.machine = self.root / "machine"
        self.env["HOME"] = str(self.home)

    def telegram(self, *args, path=None, **kw):
        return subprocess.run([sys.executable, str(CLI), "factory", "telegram",
                               str(path or self.path), *args], capture_output=True, text=True,
                              env=self.env, **kw)

    def put_secret(self):
        self.machine.mkdir(exist_ok=True)
        secret = self.machine / "telegram.json"
        secret.write_text(json.dumps({"version": 1, "token": TOKEN, "senderId": 4242,
                                      "chatId": 4242, "botUsername": "factory_test_bot",
                                      "api": "http://127.0.0.1:9"}))
        os.chmod(secret, 0o600)

    def notify(self, mode):
        cfg = factory_store.load_config(self.path)
        cfg["notify"]["telegram"] = mode
        factory_store.save_config(self.path, cfg)

    def test_status(self):
        r = self.telegram("status")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[:2], [
            f"bot: none is set up; run: factory telegram {self.path} setup",
            "reader job: not installed"])
        self.put_secret()
        r = self.telegram("status")
        self.assertEqual(r.stdout.splitlines()[0], "bot: @factory_test_bot")
        self.assertNotIn(TOKEN, r.stdout + r.stderr)

    def test_status_poll_and_uninstall_take_a_backlog_that_is_gone(self):
        gone = self.root / "gone" / "docs" / "backlog" / "product-backlog.json"
        r = self.telegram("status", path=gone)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(gone.parent.exists())
        with mock.patch.dict(os.environ, {"HOME": str(self.home),
                                          "BACKLOG_FACTORY_MACHINE_DIR": str(self.machine)}):
            import factory_install
            calls = []
            real = factory_install.uninstall_reader

            def uninstalling(run=None, home=None):
                return real(run=lambda argv, **kw: calls.append(argv) or
                            subprocess.CompletedProcess(argv, 0, "", ""), home=self.home)

            with mock.patch.object(factory_install, "uninstall_reader",
                                   side_effect=uninstalling), \
                    mock.patch("sys.stdout"):
                self.assertEqual(backlog.main(["factory", "telegram", str(gone), "uninstall"]), 0)
        self.assertFalse(gone.parent.exists())

    def test_setup_outside_a_terminal_is_one_line(self):
        r = self.telegram("setup", stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)
        self.assertIn("your own terminal", r.stderr)
        self.assertFalse((self.machine / "telegram.json").exists())

    def test_test_without_a_bot_is_one_line(self):
        r = self.telegram("test")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr.strip(),
                         f"error: no bot is set up: run `factory telegram {self.path} setup` first")

    def test_install_without_a_bot_is_refused(self):
        r = self.telegram("install")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no Telegram bot is set up", r.stderr)
        self.assertFalse((self.home / "Library").exists())

    def in_process(self, op):
        import factory_install
        calls = []

        def run(argv, **kw):
            calls.append(list(argv))
            return subprocess.CompletedProcess(argv, 0, "", "")

        real_install, real_uninstall = factory_install.install_reader, \
            factory_install.uninstall_reader
        out = []
        with mock.patch.dict(os.environ, {"HOME": str(self.home),
                                          "BACKLOG_FACTORY_MACHINE_DIR": str(self.machine)}), \
                mock.patch.object(factory_install, "install_reader",
                                  side_effect=lambda run_=None, home=None, backlog_path=None:
                                  real_install(run=run, home=self.home,
                                               backlog_path=backlog_path)), \
                mock.patch.object(factory_install, "uninstall_reader",
                                  side_effect=lambda run_=None, home=None:
                                  real_uninstall(run=run, home=self.home)), \
                mock.patch("builtins.print", side_effect=lambda *a, **k: out.append(a[0])):
            code = backlog.main(["factory", "telegram", str(self.path), op])
        return code, out, calls

    def test_install_and_uninstall(self):
        self.put_secret()
        plist = self.home / "Library" / "LaunchAgents" / "com.product-backlog.factory.telegram.plist"
        code, out, calls = self.in_process("install")
        self.assertEqual(code, 0)
        self.assertEqual(out, [f"installed and loaded: {plist}"])
        self.assertEqual([c[1] for c in calls], ["bootout", "bootstrap"])
        self.assertTrue(plist.exists())
        code, out, calls = self.in_process("uninstall")
        self.assertEqual((code, out), (0, ["removed"]))
        self.assertFalse(plist.exists())
        code, out, calls = self.in_process("uninstall")
        self.assertEqual((code, out), (0, ["no reader job was installed"]))

    def test_poll_trims_its_log_and_ends_on_sigterm(self):
        import select
        import signal
        self.machine.mkdir(exist_ok=True)
        log = self.machine / "telegram.log"
        log.write_bytes(b"x" * (factory.LAUNCHD_LOG_MAX + 10))
        gone = self.root / "gone" / "docs" / "backlog" / "product-backlog.json"
        proc = subprocess.Popen([sys.executable, str(CLI), "factory", "telegram", str(gone),
                                 "poll"], stderr=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                text=True, env=self.env)
        try:
            ready, _, _ = select.select([proc.stderr], [], [], 30)
            self.assertTrue(ready, "poll said nothing")
            self.assertEqual(proc.stderr.readline().strip(),
                             "factory telegram: no bot is set up; looking again every 60 seconds")
            self.assertEqual(log.stat().st_size, factory.LAUNCHD_LOG_KEEP)
            proc.send_signal(signal.SIGTERM)
            self.assertEqual(proc.wait(timeout=30), 0)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            proc.stderr.close()
        self.assertFalse(gone.parent.exists())

    def test_an_unknown_op_is_a_usage_error(self):
        r = self.telegram("explode")
        self.assertEqual(r.returncode, 2)

    def test_the_help_names_the_six_forms(self):
        r = _run("factory", "telegram", "--help", env=self.env)
        for op in ("setup", "test", "status", "install", "uninstall", "poll"):
            self.assertIn(op, r.stdout)

    def test_factory_status_has_a_telegram_line_when_notify_is_on(self):
        self.assertFalse(any(line.startswith("telegram:") for line in self.ok("status").splitlines()))
        self.notify("on")
        self.assertIn(f"telegram: on, but no bot is set up; run: factory telegram {self.path} setup",
                      self.ok("status").splitlines())
        self.put_secret()
        state = self.path.parent / "factory" / "state.json"
        state.write_text(json.dumps({"notified": {
            "decisions": {}, "alerts": {}, "error": "sending to Telegram: flood",
            "readError": "reading Telegram: conflict"}}))
        lines = self.ok("status").splitlines()
        self.assertIn("telegram: on, @factory_test_bot; last send error: sending to Telegram: "
                      "flood; last read error: reading Telegram: conflict", lines)
        self.assertEqual(lines[-1].split(":")[0], "items")
        self.assertNotIn(TOKEN, "\n".join(lines))

    def put_plist(self):
        """A reader job's plist: its presence is all `factory status` reads."""
        agents = self.home / "Library" / "LaunchAgents"
        agents.mkdir(parents=True)
        (agents / "com.product-backlog.factory.telegram.plist").write_text("x")

    def test_factory_status_names_the_readers_error_and_the_refused_sends(self):
        self.notify("on")
        self.put_secret()
        self.put_plist()
        (self.machine / "telegram-state.json").write_text(json.dumps(
            {"readerError": {"kind": "unauthorized\x1b[2J", "at": "2026-12-19T09:00:00Z"}}))
        state = self.path.parent / "factory" / "state.json"
        state.write_text(json.dumps({"notified": {
            "decisions": {}, "alerts": {}, "refused": {"BL-001:Q1": "x"},
            "readError": "reading Telegram: x\x1b]0;t\x07"}}))
        line = next(l for l in self.ok("status").splitlines() if l.startswith("telegram:"))
        self.assertEqual(line, "telegram: on, @factory_test_bot; 1 send refused by Telegram; "
                               "last read error: reading Telegram: x ]0;t; the reader's reads "
                               "fail: unauthorized [2J since 2026-12-19T09:00:00Z")

    def test_factory_status_ignores_a_readers_error_while_no_reader_job_is_installed(self):
        self.notify("on")
        self.put_secret()
        (self.machine / "telegram-state.json").write_text(json.dumps(
            {"readerError": {"kind": "unauthorized", "at": "2026-12-19T09:00:00Z"}}))
        line = next(l for l in self.ok("status").splitlines() if l.startswith("telegram:"))
        self.assertEqual(line, "telegram: on, @factory_test_bot")

    def test_factory_status_names_a_reader_that_has_not_read_for_too_long(self):
        self.notify("on")
        self.put_secret()
        self.put_plist()
        state = self.path.parent / "factory" / "state.json"
        state.write_text(json.dumps({"lastTick": "2026-01-01T00:00:00Z"}))
        line = next(l for l in self.ok("status").splitlines() if l.startswith("telegram:"))
        self.assertEqual(line, "telegram: on, @factory_test_bot; no read yet")
        (self.machine / "telegram-state.json").write_text(json.dumps(
            {"readAt": "2026-01-01T00:00:00Z"}))
        line = next(l for l in self.ok("status").splitlines() if l.startswith("telegram:"))
        self.assertRegex(line, r"^telegram: on, @factory_test_bot; no read for \d+ minutes$")

    def test_factory_status_json_carries_no_token_and_no_id(self):
        self.notify("on")
        self.put_secret()
        (self.machine / "telegram-state.json").write_text(json.dumps(
            {"readAt": "2026-01-01T00:00:00Z"}))
        state = self.path.parent / "factory" / "state.json"
        state.write_text(json.dumps({"notified": {
            "decisions": {}, "alerts": {}, "error": "sending to Telegram: 403 Forbidden:\x1b[2J "
                                                   "bot was blocked by the user"}}))
        shown = self.status()["telegram"]
        self.assertEqual(sorted(shown), ["bot", "error", "on", "readAt", "readError",
                                         "readerError", "readerInstalled", "refused", "setUp",
                                         "silent"])
        self.assertEqual((shown["on"], shown["setUp"], shown["bot"], shown["readAt"]),
                         (True, True, "factory_test_bot", "2026-01-01T00:00:00Z"))
        self.assertEqual(shown["error"], "sending to Telegram: 403 Forbidden: [2J bot was "
                                         "blocked by the user")
        text = json.dumps(shown)
        self.assertNotIn(TOKEN.split(":")[1], text)
        for number in ("4242", "123456789"):
            self.assertNotIn(number, text)

    def test_factory_status_cleans_the_stop_files_words(self):
        self.ok("enable")
        self.machine.mkdir(exist_ok=True)
        (self.machine / "stop").write_text(json.dumps({"at": "x", "by": "tele\x1b[31mgram"}))
        head = self.ok("status").splitlines()[0]
        self.assertEqual(head, "factory: stopped by tele [31mgram (the stop applies to every "
                               "factory on this computer)")

    def test_factory_status_names_only_the_machine_stop_once_while_enabled(self):
        self.ok("enable")                                   # enable and status only: no tick
        self.machine.mkdir(exist_ok=True)
        (self.machine / "stop").write_text('{"at": "2026-12-19T09:00:00Z", "by": "telegram"}')
        lines = self.ok("status").splitlines()
        self.assertEqual(lines[0], "factory: stopped by telegram (the stop applies to every "
                                   "factory on this computer)")
        self.assertEqual([line for line in lines if line.startswith("stop:")], [])

    def test_factory_status_names_a_stop_for_every_factory_while_switched_off(self):
        self.machine.mkdir(exist_ok=True)
        (self.machine / "stop").write_text('{"at": "2026-12-19T09:00:00Z", "by": "telegram"}')
        lines = self.ok("status").splitlines()
        self.assertEqual(lines[:2], ["factory: off",
                                     "stop: stopped by telegram (the stop applies to every "
                                     "factory on this computer)"])


if __name__ == "__main__":
    unittest.main()
