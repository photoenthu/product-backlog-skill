"""`backlog.py factory ...` as a subprocess. No test here switches the factory
on and then ticks, because that would start a real probe run."""
import json
import os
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

    def test_resume_says_how_many_decisions_the_next_tick_settles(self):
        cfg = factory_store.load_config(self.path)
        cfg["stages"]["questions"]["mode"] = "on"
        factory_store.save_config(self.path, cfg)
        data = core.load(self.path)
        item = core.add_item(data, name="Export the report")
        core.set_factory(data, item["id"], {
            "stage": "decide", "stageSince": "2026-01-01T00:00:00Z", "attempts": {},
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


if __name__ == "__main__":
    unittest.main()
