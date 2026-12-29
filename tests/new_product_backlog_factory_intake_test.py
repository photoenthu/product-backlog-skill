"""factory_intake: the daily selection, the closing of finished items and the
memory of past grooming. Code only: nothing here starts a run."""
import copy
import itertools
import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

# A test process can never start the real claude: see factory_runner.NO_REAL_RUNS_ENV.
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import core  # noqa: E402
import factory  # noqa: E402
import factory_asks as asks  # noqa: E402
import factory_events as events  # noqa: E402
import factory_intake as intake  # noqa: E402
import factory_risk  # noqa: E402
import factory_stages as stages  # noqa: E402
import factory_store as store  # noqa: E402
import factory_triage as triage  # noqa: E402
import factory_merge as merge  # noqa: E402
import factory_doors as doors  # noqa: E402
import new_product_backlog_factory_merge_test as merge_fixtures  # noqa: E402  (records only)
from support import (fixture_git, git_project, plumbed_commit,  # noqa: E402
                     temporary_work_dir)

NOW = datetime(2026, 12, 14, 15, 0, 0, tzinfo=timezone.utc)
TODAY = date(2026, 12, 14)
GROOM = {"at": "2026-12-10T10:00:00Z", "run": "r-groom", "verdict": "stands",
         "summary": "It stands."}
TRIAGE = {"at": "2026-12-10T11:00:00Z", "run": "r-triage", "route": "hands-off"}


def a_job():
    """Enough of a job for day_settled: its name and a place in the registry."""
    return {"due": None, "spec": None, "validate": None, "finish": None}


def fcntl_held(directory) -> bool:
    """Whether another holder has the backlog's write lock on `directory`."""
    import fcntl
    fd = os.open(directory, os.O_RDONLY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


class Backlog(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name).resolve()
        self.path = self.root / "docs" / "backlog" / "product-backlog.json"
        core.init(self.path)
        self.cfg = store.load_config(self.path)

    def tearDown(self):
        self._dir.cleanup()

    def add(self, name, priority="medium", status="new", deps=None, dnbb=None, stage=None,
            **record):
        data = core.load(self.path)
        item = core.add_item(data, name=name, priority=priority, status=status,
                             dependencies=deps or [], do_not_build_before=dnbb)
        if stage:
            obj = {"stage": stage, "stageSince": "2026-12-13T00:00:00Z", "attempts": {}}
            obj.update(record)
            core.set_factory(data, item["id"], obj)
        core.save(self.path, data)
        return item["id"]

    def data(self):
        return core.load(self.path)

    def item(self, item_id):
        return core.get_item(self.data(), item_id)

    def ids(self, items):
        return [item["id"] for item in items]

    def select_cfg(self, **changes):
        self.cfg["stages"]["select"].update(changes)
        return self.cfg


class CandidatesTest(Backlog):
    def test_open_items_only(self):
        a = self.add("A")
        b = self.add("B", status="pending")
        self.add("C", status="shipped")
        self.add("D", status="discarded")
        self.assertEqual(self.ids(intake.candidates(self.data(), self.cfg, TODAY)), [a, b])

    def test_an_item_already_in_the_factory_is_not_a_candidate(self):
        a = self.add("A")
        self.add("B", stage="groom")
        self.add("C", stage="done")
        self.add("D", stage="parked", parkedFrom="groom", parkedReason="x")
        self.assertEqual(self.ids(intake.candidates(self.data(), self.cfg, TODAY)), [a])

    def test_an_excluded_item_is_not_a_candidate(self):
        a = self.add("A")
        b = self.add("B")
        cfg = self.select_cfg(exclude=[a])
        self.assertEqual(self.ids(intake.candidates(self.data(), cfg, TODAY)), [b])

    def test_every_dependency_must_be_shipped(self):
        shipped = self.add("S", status="shipped")
        open_ = self.add("O")
        gone = self.add("G", status="discarded")
        ready = self.add("Ready", deps=[shipped])
        self.add("Waits", deps=[shipped, open_])
        self.add("Blocked", deps=[gone])
        self.assertEqual(self.ids(intake.candidates(self.data(), self.cfg, TODAY)),
                         [open_, ready])

    def test_a_do_not_build_before_date_must_be_today_or_earlier(self):
        earlier = self.add("Earlier", dnbb="2026-12-13")
        today = self.add("Today", dnbb="2026-12-14")
        self.add("Later", dnbb="2026-12-15")
        self.assertEqual(self.ids(intake.candidates(self.data(), self.cfg, TODAY)),
                         [earlier, today])

    def test_ordered_by_priority_then_by_id(self):
        made = [self.add(f"I{n}", priority="low") for n in range(9)]        # BL-001..BL-009
        ten = self.add("Ten", priority="high")                               # BL-010
        crit = self.add("Crit", priority="critical")                         # BL-011
        two = core.load(self.path)
        core.edit_item(two, made[1], priority="high")                        # BL-002
        core.save(self.path, two)
        order = self.ids(intake.candidates(self.data(), self.cfg, TODAY))
        self.assertEqual(order[:3], [crit, made[1], ten])
        self.assertEqual(order[3:], [made[0]] + made[2:])


class TakeTest(Backlog):
    def test_capacity_is_the_limit_less_the_items_in_the_factory_that_are_not_done(self):
        self.add("A", stage="groom")
        self.add("B", stage="parked", parkedFrom="groom", parkedReason="x")
        self.add("C", stage="done")
        self.assertEqual(intake.capacity(self.data(), self.select_cfg(limit=5)), 3)
        self.assertEqual(intake.capacity(self.data(), self.select_cfg(limit=2)), 0)
        self.assertEqual(intake.capacity(self.data(), self.select_cfg(limit=1)), 0)

    def test_take_is_the_smallest_of_per_day_candidates_and_capacity(self):
        open_ = [self.add(f"O{n}") for n in range(4)]
        self.add("In", stage="groom")
        self.add("Done", stage="done")                  # not counted
        cfg = self.select_cfg(perDay=3, limit=5)
        self.assertEqual(self.ids(intake.take(self.data(), cfg, TODAY)), open_[:3])
        cfg = self.select_cfg(perDay=3, limit=3)
        self.assertEqual(self.ids(intake.take(self.data(), cfg, TODAY)), open_[:2])
        cfg = self.select_cfg(perDay=10, limit=50)
        self.assertEqual(self.ids(intake.take(self.data(), cfg, TODAY)), open_)
        cfg = self.select_cfg(perDay=0, limit=50)
        self.assertEqual(intake.take(self.data(), cfg, TODAY), [])
        cfg = self.select_cfg(perDay=3, limit=1)
        self.assertEqual(intake.take(self.data(), cfg, TODAY), [])

    def test_items_selected_on_the_day_count_against_per_day(self):
        self.add("Picked", stage="groom", selectedAt="2026-12-14T09:00:00Z")
        self.add("Yesterday", stage="groom", selectedAt="2026-12-13T09:00:00Z")
        open_ = [self.add(f"O{n}") for n in range(4)]
        cfg = self.select_cfg(perDay=3, limit=50)
        self.assertEqual(self.ids(intake.take(self.data(), cfg, TODAY, day="2026-12-14")),
                         open_[:2])
        self.assertEqual(self.ids(intake.take(self.data(), cfg, TODAY)), open_[:3])

    def test_the_reason_nothing_is_taken(self):
        cfg = self.select_cfg(perDay=3, limit=5)
        self.assertEqual(intake.empty_reason(self.data(), cfg, TODAY), "no open item is ready")
        for n in range(5):
            self.add(f"In{n}", stage="groom")
        self.add("Open")
        self.assertEqual(intake.empty_reason(self.data(), cfg, TODAY),
                         "the factory is full (5 of 5)")
        cfg = self.select_cfg(perDay=0, limit=50)
        self.assertEqual(intake.empty_reason(self.data(), cfg, TODAY), "perDay is 0")
        data = core.load(self.path)
        for n in range(3):
            core.add_item(data, name=f"Today{n}")
            core.set_factory(data, data["items"][-1]["id"], {
                "stage": "groom", "stageSince": "x", "attempts": {},
                "selectedAt": "2026-12-14T09:00:00Z"})
        core.save(self.path, data)
        cfg = self.select_cfg(perDay=3, limit=50)
        self.assertEqual(intake.empty_reason(self.data(), cfg, TODAY, day="2026-12-14"),
                         "today's 3 are taken")


PR = {"state": "open", "since": "2026-12-13T00:00:00Z", "branch": "factory/BL-099-x",
      "base": "main", "number": 3, "url": "https://github.com/o/r/pull/3", "head": "2" * 40,
      "who": "factory", "why": []}


class CountsTest(Backlog):
    """What waits on the operator and what is in flight (spec decision 13)."""

    def setUp(self):
        super().setUp()
        for stage in core.FACTORY_STAGES:
            extra = {"parkedFrom": "groom", "parkedReason": "x"} if stage == "parked" else {}
            self.add(stage.title(), stage=stage, **extra)     # merge: no pull request yet
        self.add("Merge, the factory's", stage="merge", pr=dict(PR))
        self.add("Merge, the operator's", stage="merge",
                 pr=dict(PR, who="operator", why=["route"]))
        self.add("Merge, not pushed", stage="merge",
                 pr={"state": "local", "since": "2026-12-13T00:00:00Z",
                     "branch": "factory/BL-098-x", "who": "factory", "why": []})
        self.add("Merge, taken over", stage="merge",
                 pr=dict(PR, takenOver=True, who="operator", why=["taken-over"]))
        self.add("Shipped by hand", status="shipped", stage="groom")

    def modes(self, build="off", front="on"):
        cfg = copy.deepcopy(self.cfg)
        for name in ("groom", "triage", "questions"):
            cfg["stages"][name]["mode"] = front
        cfg["stages"]["build"]["mode"] = build
        return cfg, stages.switched_on(cfg, stages.STAGES)

    def counts(self, cfg, registry):
        data = self.data()
        return intake.waiting(data, cfg, registry), intake.in_flight(data, cfg, registry)

    def test_the_two_counts_with_build_off_and_on(self):
        # 17 items in the factory that are not done. In flight with build off:
        # groom, triage, questions, screen and the open pull request the
        # factory merges. With build on: build, verify, review too, and the
        # factory's pull request that is not pushed yet (build on pushes it).
        cfg, registry = self.modes(build="off")
        self.assertEqual(self.counts(cfg, registry), (12, 5))
        cfg, registry = self.modes(build="on")
        self.assertEqual(self.counts(cfg, registry), (8, 9))
        # Every stage off: only the open pull request the factory merges flies.
        cfg, registry = self.modes(build="off", front="off")
        self.assertEqual(self.counts(cfg, registry), (16, 1))
        self.assertEqual(intake.in_factory(self.data()), 17)

    def test_the_registry_defaults_to_the_stages_switched_on(self):
        for build in ("off", "on"):
            cfg, registry = self.modes(build=build)
            data = self.data()
            self.assertEqual((intake.waiting(data, cfg), intake.in_flight(data, cfg)),
                             self.counts(cfg, registry))
            self.assertEqual(intake.capacity(data, cfg), intake.capacity(data, cfg, registry))

    def test_a_stage_that_never_runs_is_never_in_flight(self):
        cfg, _ = self.modes(build="off", front="off")
        registry = {name: {} for name in ("decide", "done", "parked")}
        self.assertEqual(self.counts(cfg, registry), (16, 1))

    def test_with_build_off_capacity_is_the_limit_less_every_item_not_done(self):
        # Settled 9: with the later stages off, the count is 0.16.0's. The
        # in-flight limit does not apply.
        for front in ("off", "report", "on"):
            cfg, registry = self.modes(build="off", front=front)
            cfg["stages"]["select"].update(limit=20, inFlight=1)
            self.assertEqual(intake.capacity(self.data(), cfg, registry), 3)      # 20 - 17
            cfg["stages"]["select"].update(limit=14, inFlight=50)
            self.assertEqual(intake.capacity(self.data(), cfg, registry), 0)

    def test_with_build_on_capacity_is_the_lesser_of_the_two_limits_left(self):
        cfg, registry = self.modes(build="on")
        cfg["stages"]["select"].update(limit=20, inFlight=10)
        self.assertEqual(intake.capacity(self.data(), cfg, registry), 1)      # 10 - 9
        cfg["stages"]["select"].update(limit=5, inFlight=3)
        self.assertEqual(intake.capacity(self.data(), cfg, registry), 0)      # never below 0

    def test_the_reason_names_the_limit_reached(self):
        cfg, registry = self.modes(build="on")
        cfg["stages"]["select"].update(limit=5, inFlight=50)
        self.assertEqual(intake.empty_reason(self.data(), cfg, TODAY, stages=registry),
                         "8 items are waiting on you (the limit is 5)")
        cfg["stages"]["select"].update(limit=50, inFlight=9)
        self.assertEqual(intake.empty_reason(self.data(), cfg, TODAY, stages=registry),
                         "9 items are in flight (the limit is 9)")
        # With build off the in-flight limit is never named: 0.16.0's text.
        cfg, registry = self.modes(build="off")
        cfg["stages"]["select"].update(limit=5, inFlight=1)
        self.assertEqual(intake.empty_reason(self.data(), cfg, TODAY, stages=registry),
                         "the factory is full (17 of 5)")
        cfg["stages"]["select"].update(limit=50, inFlight=1)
        self.assertEqual(intake.empty_reason(self.data(), cfg, TODAY, stages=registry),
                         "no open item is ready")

    def test_one_item_in_flight_is_said_as_one(self):
        cfg, registry = self.modes(build="on")
        cfg["stages"]["select"].update(limit=50, inFlight=1)
        data = {"items": [item for item in self.data()["items"]
                          if (item.get("factory") or {}).get("stage") in ("build", "decide")]}
        self.assertEqual(intake.empty_reason(data, cfg, TODAY, stages=registry),
                         "1 item is in flight (the limit is 1)")


class SetAsideTest(Backlog):
    """With build on, an item whose stage the tick keeps setting aside
    (state["notNow"]) still holds its in-flight place; empty_reason says
    why when every place is held so."""

    def setUp(self):
        super().setUp()
        self.cfg["stages"]["build"]["mode"] = "on"
        self.select_cfg(limit=50, inFlight=3)
        for n in range(3):
            self.add(f"Built {n}", stage="build")
        self.add("Open")
        home = os.path.join(os.path.expanduser("~"), "sandbox", "profile.sb")
        self.state = {"notNow": {"build": {
            "check": "sandbox", "detail": f"the sandbox profile {home} could not be read",
            "since": "2026-12-14T14:00:00Z", "seen": "2026-12-14T15:00:00Z",
            "item": "BL-001"}}}

    def test_the_reason_names_the_stage_set_aside(self):
        self.assertEqual(intake.empty_reason(self.data(), self.cfg, TODAY, state=self.state),
                         "3 items are in flight (the limit is 3); build is set aside: the "
                         "sandbox profile \u2026/profile.sb could not be read")
        # Which items count does not change.
        self.assertEqual(intake.in_flight(self.data(), self.cfg), 3)

    def test_without_the_state_or_with_a_place_held_elsewhere_it_says_only_the_count(self):
        self.assertEqual(intake.empty_reason(self.data(), self.cfg, TODAY),
                         "3 items are in flight (the limit is 3)")
        self.cfg["stages"]["groom"]["mode"] = "on"
        self.add("Grooming", stage="groom")
        self.select_cfg(inFlight=4)
        self.assertEqual(intake.empty_reason(self.data(), self.cfg, TODAY, state=self.state),
                         "4 items are in flight (the limit is 4)")


def _flying_merge_bf9db64(pr, build_mode):
    """The oracle: intake._flying's merge part at bf9db64."""
    return (pr.get("who") == "factory" and pr.get("takenOver") is not True
            and (pr.get("state") == "open"
                 or (pr.get("state") == "local" and build_mode == "on")))


def _factory_moves_bf9db64(pull, build_mode):
    """The oracle: backlog._factory_moves at bf9db64, on a pulls entry."""
    state = pull.get("state")
    return (pull.get("who") == "factory" and "taken-over" not in (pull.get("why") or [])
            and (state == "open" or (state == "local" and build_mode == "on")))


class FactoryMovesTest(Backlog):
    """One rule for "the factory will move this pull request"
    (intake.factory_moves), used by the in-flight count and by the command
    line, equal to the two copies it replaced."""

    def test_it_equals_both_old_rules(self):
        import backlog
        self.assertFalse(hasattr(backlog, "_factory_moves"))
        missing = object()
        checked = 0
        for state in ("open", "local", "closed", "merged", missing):
            for who in ("factory", "operator", missing):
                for taken in (True, False, missing):
                    for build_mode in ("off", "report", "on"):
                        pr = {"since": "2026-12-13T00:00:00Z", "branch": "factory/x",
                              "why": ["taken-over"] if taken is True else []}
                        for key, value in (("state", state), ("who", who),
                                           ("takenOver", taken)):
                            if value is not missing:
                                pr[key] = value
                        cfg = copy.deepcopy(self.cfg)
                        cfg["stages"]["build"]["mode"] = build_mode
                        row = {"id": "BL-001", "name": "A", "status": "new",
                               "factory": {"stage": "merge", "stageSince": "s",
                                           "attempts": {}, "pr": pr}}
                        where = (state, who, taken, build_mode)
                        self.assertEqual(intake._flying(row, cfg, {}),
                                         _flying_merge_bf9db64(pr, build_mode), where)
                        [entry] = merge.pulls({"items": [row]}, cfg)
                        self.assertEqual(intake.factory_moves(entry, build_mode),
                                         _factory_moves_bf9db64(entry, build_mode), where)
                        checked += 1
        self.assertEqual(checked, 5 * 3 * 3 * 3)


class SelectionCountsTest(Backlog):
    """The selection counts with the registry the tick switched on."""

    def setUp(self):
        super().setUp()
        self.add("At groom", stage="groom")
        self.open_ = self.add("Open")
        self.select_cfg(mode="on", perDay=3, limit=5, inFlight=1)
        self.cfg["stages"]["build"]["mode"] = "on"      # the in-flight limit applies

    def test_an_item_at_a_stage_switched_on_is_in_flight(self):
        self.assertIsNone(intake.select(self.path, self.cfg, {}, NOW, TODAY, jobs={},
                                        stages={"groom": {}}))
        self.assertNotIn("factory", self.item(self.open_))
        picked = intake.select(self.path, self.cfg, {}, NOW, TODAY, jobs={}, stages={})
        self.assertEqual(picked["ids"], [self.open_])

    def test_the_tick_passes_its_own_registry(self):
        state = {}
        factory._select(self.path, self.cfg, state, NOW, {}, {"groom": {}})
        self.assertNotIn("factory", self.item(self.open_))
        state = {}
        factory._select(self.path, self.cfg, state, NOW, {}, {})
        self.assertEqual(self.item(self.open_)["factory"]["stage"], "groom")


def capacity_0_16_0(data, cfg):
    """The oracle: capacity as 0.16.0 computed it (3c6a8de), stages.select.limit
    less the items in the factory that are not done, never below 0."""
    in_factory = sum(1 for item in data["items"]
                     if item.get("factory") and item["factory"].get("stage") != "done")
    return max(cfg["stages"]["select"]["limit"] - in_factory, 0)


def take_0_16_0(data, cfg, today, day=None):
    """The oracle: take as 0.16.0 computed it (3c6a8de)."""
    allowed = cfg["stages"]["select"]["perDay"] - intake.selected_on(data, day)
    count = max(min(allowed, capacity_0_16_0(data, cfg)), 0)
    return intake.candidates(data, cfg, today)[:count]


FRONT_KINDS = {
    "groom": {"stage": "groom"}, "triage": {"stage": "triage"},
    "questions": {"stage": "questions"}, "screen": {"stage": "screen"},
    "decide": {"stage": "decide"},
    "review card": {"stage": "decide", "review": {"since": "2026-12-13T00:00:00Z",
                                                  "reasons": ["a one-way door"]}},
    "parked": {"stage": "parked", "parkedFrom": "groom", "parkedReason": "x"},
    "done": {"stage": "done"}}


class FrontHalfCountsTest(Backlog):
    """Settled 9: while build is off the selection takes what 0.16.0 took, in
    every front-half state and mode, whatever stages.select.inFlight says."""

    def test_capacity_and_take_equal_0_16_0_while_build_is_off(self):
        for n in range(10):
            self.add(f"Open {n}")
        for n in range(6):
            self.add(f"Into the factory {n}")
        base = self.data()
        into = base["items"][10:]
        checked = 0
        for size in range(len(into) + 1):
            for kinds in itertools.combinations_with_replacement(sorted(FRONT_KINDS), size):
                data = copy.deepcopy(base)
                for item, kind in zip(data["items"][10:], kinds):
                    item["factory"] = dict(FRONT_KINDS[kind], stageSince="2026-12-13T00:00:00Z",
                                           attempts={})
                for mode in ("off", "report", "on"):
                    cfg = copy.deepcopy(self.cfg)
                    for name in ("groom", "triage", "questions"):
                        cfg["stages"][name]["mode"] = mode
                    self.assertEqual(cfg["stages"]["build"]["mode"], "off")
                    for limit, per_day, in_flight in ((5, 3, 3), (3, 50, 1), (8, 50, 3)):
                        cfg["stages"]["select"].update(limit=limit, perDay=per_day,
                                                       inFlight=in_flight)
                        want = (capacity_0_16_0(data, cfg),
                                self.ids(take_0_16_0(data, cfg, TODAY)))
                        got = (intake.capacity(data, cfg),
                               self.ids(intake.take(data, cfg, TODAY)))
                        if got != want:
                            self.fail(f"{kinds} in mode {mode}, limit {limit}, perDay "
                                      f"{per_day}, inFlight {in_flight}: {got} != {want}")
                        checked += 1
        self.assertEqual(checked, 3003 * 3 * 3)


class SelectTest(Backlog):
    def setUp(self):
        super().setUp()
        self.state = {}

    def select(self, now=NOW, jobs=None, cfg=None):
        return intake.select(self.path, cfg or self.cfg, self.state, now, TODAY,
                             jobs={} if jobs is None else jobs)

    def test_on_writes_every_object_in_one_save_under_the_lock(self):
        a = self.add("A", priority="high")
        b = self.add("B")
        self.add("C", priority="low")
        self.select_cfg(mode="on", perDay=2)
        saves, real = [], core.save

        def save(path, data):
            saves.append(fcntl_held(Path(path).parent))
            real(path, data)

        with mock.patch.object(intake.core, "save", save):
            result = self.select()
        self.assertEqual(saves, [True])
        self.assertEqual(result, {"mode": "on", "ids": [a, b],
                                  "event": ("selected", {"items": [a, b]}),
                                  "line": f"factory: selected {a}, {b}"})
        for item_id in (a, b):
            self.assertEqual(self.item(item_id)["factory"], {
                "stage": "groom", "stageSince": "2026-12-14T15:00:00Z", "attempts": {},
                "selectedAt": "2026-12-14T15:00:00Z"})
        self.assertNotIn("factory", self.item("BL-003"))
        self.assertEqual(self.state["daily"], {"day": "2026-12-14", "selected": True})

    def test_report_writes_no_row(self):
        a = self.add("A")
        self.select_cfg(mode="report")
        before = self.path.read_bytes()
        result = self.select()
        self.assertEqual(result, {"mode": "report", "ids": [a],
                                  "event": ("selection-reported", {"items": [a]}),
                                  "line": None})
        self.assertEqual(self.path.read_bytes(), before)
        self.assertTrue(self.state["daily"]["selected"])

    def test_off_does_nothing_and_leaves_the_day_unselected(self):
        self.add("A")
        before = self.path.read_bytes()
        self.assertIsNone(self.select())
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse(self.state["daily"]["selected"])

    def test_switching_select_on_during_the_day_takes_effect_on_the_next_call(self):
        a = self.add("A")
        self.assertIsNone(self.select())
        self.assertNotIn("factory", self.item(a))
        self.select_cfg(mode="report")
        self.assertEqual(self.select(now=NOW + timedelta(hours=1))["ids"], [a])
        self.assertTrue(self.state["daily"]["selected"])
        self.state["daily"]["selected"] = False
        self.select_cfg(mode="on")
        self.assertEqual(self.select(now=NOW + timedelta(hours=2))["ids"], [a])
        self.assertEqual(self.item(a)["factory"]["stage"], "groom")

    def test_nothing_to_take_writes_nothing(self):
        self.select_cfg(mode="on")
        before = self.path.read_bytes()
        with mock.patch.object(intake.core, "save") as save:
            self.assertIsNone(self.select())
        save.assert_not_called()
        self.assertEqual(self.path.read_bytes(), before)
        self.assertTrue(self.state["daily"]["selected"])

    def test_it_waits_until_the_day_is_settled(self):
        a = self.add("A")
        self.select_cfg(mode="on")
        self.cfg["stages"]["prioritize"]["mode"] = "report"
        jobs = {"prioritize": a_job()}
        self.assertIsNone(self.select(jobs=jobs))
        self.assertFalse(self.state["daily"]["selected"])
        self.assertNotIn("factory", self.item(a))
        self.state["daily"]["prioritize"] = {"outcome": "gave-up", "attempts": 2, "error": "x"}
        self.assertEqual(self.select(jobs=jobs)["ids"], [a])

    def test_once_a_day_and_again_the_next_day(self):
        a = self.add("A")
        b = self.add("B")
        self.select_cfg(mode="on", perDay=1)
        self.assertEqual(self.select()["ids"], [a])
        self.assertIsNone(self.select(now=NOW + timedelta(hours=8)))
        self.assertNotIn("factory", self.item(b))
        self.assertEqual(self.select(now=NOW + timedelta(days=1))["ids"], [b])
        self.assertEqual(self.state["daily"]["day"], "2026-12-15")

    def test_a_selection_that_died_before_the_state_was_saved_takes_only_the_rest(self):
        self.add("Picked", stage="groom", selectedAt="2026-12-14T14:00:00Z")
        b = self.add("B")
        self.add("C")
        self.select_cfg(mode="on", perDay=2)
        self.assertEqual(self.select()["ids"], [b])


class MemoryTest(Backlog):
    def test_an_item_that_left_gets_its_records_back_when_selected_again(self):
        a = self.add("A", stage="decide", groom=GROOM, triage=TRIAGE,
                     review={"since": "x", "reasons": ["y"]}, concern="c", sentBack=1)
        factory.leave(self.path, a, NOW)
        self.assertNotIn("factory", self.item(a))
        memory = store.load_groomed(self.path)[a]
        self.assertEqual(memory, {"createdAt": self.item(a)["createdAt"], "groom": GROOM,
                                  "triage": TRIAGE, "at": "2026-12-14T15:00:00Z"})
        self.assertEqual(intake.remembered(self.path, self.item(a)),
                         {"groom": GROOM, "triage": TRIAGE})
        self.select_cfg(mode="on")
        later = NOW + timedelta(days=2)
        intake.select(self.path, self.cfg, {}, later, TODAY, jobs={})
        self.assertEqual(self.item(a)["factory"], {
            "stage": "groom", "stageSince": "2026-12-16T15:00:00Z", "attempts": {},
            "selectedAt": "2026-12-16T15:00:00Z", "groom": GROOM, "triage": TRIAGE})

    def test_a_record_from_another_item_with_the_same_id_is_not_returned(self):
        a = self.add("A", stage="groom", groom=GROOM)
        factory.leave(self.path, a, NOW)
        memory = store.load_groomed(self.path)
        memory[a]["createdAt"] = "2020-01-01T00:00:00-05:00"
        store.save_groomed(self.path, memory)
        self.assertEqual(intake.remembered(self.path, self.item(a)), {})
        self.select_cfg(mode="on")
        intake.select(self.path, self.cfg, {}, NOW, TODAY, jobs={})
        self.assertNotIn("groom", self.item(a)["factory"])

    def test_an_item_with_no_record_is_not_remembered(self):
        a = self.add("A", stage="groom")
        factory.leave(self.path, a, NOW)
        self.assertEqual(store.load_groomed(self.path), {})

    def test_a_damaged_memory_changes_nothing_but_the_memory(self):
        a = self.add("A", stage="groom", groom=GROOM)
        store.ensure_dir(self.path)
        store.groomed_path(self.path).write_text("{torn")
        self.assertNotIn("factory", factory.leave(self.path, a, NOW)["item"])
        self.assertEqual(store.groomed_path(self.path).read_text(), "{torn")
        self.assertEqual(intake.remembered(self.path, self.item(a)), {})
        self.select_cfg(mode="on")
        self.assertEqual(intake.select(self.path, self.cfg, {}, NOW, TODAY, jobs={})["ids"], [a])
        self.assertNotIn("groom", self.item(a)["factory"])

    def test_a_memory_that_cannot_be_read_is_never_overwritten(self):
        other = {"createdAt": "x", "groom": GROOM, "triage": None, "at": "x"}
        store.ensure_dir(self.path)
        target = store.groomed_path(self.path)
        for raw in (b"{torn", b"[1]", b"\xff\xfe", b"null", b""):
            with self.subTest(raw=raw):
                a = self.add("A", stage="groom", groom=GROOM)
                target.write_bytes(raw)
                with mock.patch.object(intake.store, "save_groomed") as save:
                    intake.remember(self.path, self.item(a), NOW)
                save.assert_not_called()
                self.assertEqual(target.read_bytes(), raw)
        target.unlink()
        target.mkdir()                                        # unreadable: a folder
        with mock.patch.object(intake.store, "save_groomed") as save:
            intake.remember(self.path, self.item(a), NOW)
        save.assert_not_called()
        target.rmdir()
        store.save_groomed(self.path, {"BL-099": other})      # a good file keeps its entries
        intake.remember(self.path, self.item(a), NOW)
        self.assertEqual(sorted(store.load_groomed(self.path)), sorted(["BL-099", a]))

    def test_a_missing_memory_is_created(self):
        a = self.add("A", stage="groom", groom=GROOM)
        self.assertFalse(store.groomed_path(self.path).exists())
        intake.remember(self.path, self.item(a), NOW)
        self.assertEqual(store.load_groomed(self.path)[a]["groom"], GROOM)

    def test_a_memory_that_cannot_be_written_is_not_an_error(self):
        a = self.add("A", stage="groom", groom=GROOM)
        store.save_groomed(self.path, {})                     # readable; the write fails
        raw = store.groomed_path(self.path).read_bytes()
        with mock.patch.object(intake.store, "save_groomed",
                               side_effect=OSError("disk full")) as save:
            self.assertNotIn("factory", factory.leave(self.path, a, NOW)["item"])
        save.assert_called_once()
        self.assertNotIn("factory", self.item(a))
        self.assertEqual(store.groomed_path(self.path).read_bytes(), raw)

    def test_a_memory_that_cannot_be_read_is_not_an_error(self):
        a = self.add("A", stage="groom", groom=GROOM)
        store.ensure_dir(self.path)
        store.groomed_path(self.path).mkdir()                 # a folder: the read fails
        self.assertNotIn("factory", factory.leave(self.path, a, NOW)["item"])
        self.assertNotIn("factory", self.item(a))
        self.assertTrue(store.groomed_path(self.path).is_dir())

    def test_a_remembered_record_the_row_refuses_is_dropped(self):
        a = self.add("A")
        created = self.item(a)["createdAt"]
        store.save_groomed(self.path, {a: {"createdAt": created, "groom": {"verdict": "odd"},
                                           "triage": None, "at": "x"}})
        self.select_cfg(mode="on")
        self.assertEqual(intake.select(self.path, self.cfg, {}, NOW, TODAY, jobs={})["ids"], [a])
        self.assertEqual(self.item(a)["factory"], {
            "stage": "groom", "stageSince": "2026-12-14T15:00:00Z", "attempts": {},
            "selectedAt": "2026-12-14T15:00:00Z"})

    def test_entries_whose_item_is_gone_or_closed_are_forgotten(self):
        keep = self.add("Keep")
        shipped = self.add("Shipped", status="shipped")
        gone = self.add("Gone", status="discarded")
        reused = self.add("Reused")
        data = self.data()
        memory = {item["id"]: {"createdAt": item["createdAt"], "groom": GROOM,
                               "triage": None, "at": "x"} for item in data["items"]}
        memory[reused]["createdAt"] = "2020-01-01T00:00:00-05:00"
        memory["BL-099"] = {"createdAt": "x", "groom": GROOM, "triage": None, "at": "x"}
        store.save_groomed(self.path, memory)
        self.assertEqual(sorted(intake.forget_closed(self.path, data)),
                         sorted(["BL-099", shipped, gone, reused]))
        self.assertEqual(list(store.load_groomed(self.path)), [keep])

    def test_nothing_to_forget_writes_nothing(self):
        self.assertEqual(intake.forget_closed(self.path, self.data()), [])
        self.assertFalse(store.groomed_path(self.path).exists())
        a = self.add("A")
        store.save_groomed(self.path, {a: {"createdAt": self.item(a)["createdAt"],
                                           "groom": GROOM, "triage": None, "at": "x"}})
        with mock.patch.object(intake.store, "save_groomed") as save:
            self.assertEqual(intake.forget_closed(self.path, self.data()), [])
        save.assert_not_called()


class CloseFinishedTest(Backlog):
    def ship(self, item_id, status):
        data = core.load(self.path)
        core.edit_item(data, item_id, status=status)
        core.save(self.path, data)

    def test_a_shipped_item_moves_to_done_and_a_discarded_one_leaves(self):
        a = self.add("A", stage="parked", parkedFrom="groom", parkedReason="x",
                     lastError="boom", groom=GROOM, attempts={"groom": 3})
        b = self.add("B", stage="triage", groom=GROOM, triage=TRIAGE)
        c = self.add("C", stage="groom")
        self.ship(a, "shipped")
        self.ship(b, "discarded")
        saves, real = [], core.save

        def save(path, data):
            saves.append(fcntl_held(Path(path).parent))
            real(path, data)

        with mock.patch.object(intake.core, "save", save):
            found = intake.close_finished(self.path, NOW)
        self.assertEqual(saves, [True])
        self.assertEqual(found, [("closed", {"item": a, "status": "shipped"}),
                                 ("closed", {"item": b, "status": "discarded"})])
        self.assertEqual(self.item(a)["factory"], {
            "stage": "done", "stageSince": "2026-12-14T15:00:00Z",
            "attempts": {"groom": 3}, "groom": GROOM})
        self.assertNotIn("factory", self.item(b))
        self.assertEqual(self.item(c)["factory"]["stage"], "groom")
        self.assertEqual(store.load_groomed(self.path)[b]["triage"], TRIAGE)
        self.assertEqual(intake.closed_line(found),
                         f"factory: closed {a} (shipped), {b} (discarded)")

    def test_nothing_finished_takes_no_lock_and_writes_nothing(self):
        self.add("A", stage="groom")
        d = self.add("D", stage="done")
        self.ship(d, "shipped")
        before = self.path.read_bytes()
        with mock.patch.object(intake.core, "write_lock") as lock, \
                mock.patch.object(intake.core, "save") as save:
            self.assertEqual(intake.close_finished(self.path, NOW), [])
        lock.assert_not_called()
        save.assert_not_called()
        self.assertEqual(self.path.read_bytes(), before)

    def test_an_item_at_done_that_is_open_again_goes_back_to_groom(self):
        d = self.add("D", stage="done", groom=GROOM, triage=TRIAGE,
                     attempts={"groom": 1}, selectedAt="2026-12-01T00:00:00Z")
        self.ship(d, "shipped")
        self.assertEqual(intake.close_finished(self.path, NOW), [])     # done, shipped: stays
        self.ship(d, "pending")
        found = intake.close_finished(self.path, NOW)
        self.assertEqual(found, [("reopened", {"item": d, "status": "pending"})])
        self.assertEqual(self.item(d)["factory"], {
            "stage": "groom", "stageSince": "2026-12-14T15:00:00Z", "attempts": {},
            "groom": GROOM, "triage": TRIAGE, "selectedAt": "2026-12-01T00:00:00Z",
            "concern": intake.REOPENED_CONCERN})
        self.assertEqual(intake.REOPENED_CONCERN,
                         "Reopened after the factory closed it as done")
        self.assertEqual(intake.closed_line(found), f"factory: reopened {d} (pending)")
        self.assertEqual(intake.close_finished(self.path, NOW), [])     # settled once

    def test_a_reopened_item_is_groomed_with_its_concern(self):
        d = self.add("D", stage="done", groom=GROOM)
        self.ship(d, "new")
        intake.close_finished(self.path, NOW)
        item, data = self.item(d), core.load(self.path)
        self.assertEqual(stages.regroom_reason(item, self.cfg, data, self.root, NOW),
                         "sent back: " + intake.REOPENED_CONCERN)
        payload = stages.groom_input(item, self.cfg, data, self.path)
        self.assertEqual(payload["concern"], intake.REOPENED_CONCERN)

    def test_a_discarded_item_with_an_open_pull_request_says_what_stays(self):
        pr = {"state": "open", "since": "2026-12-14T10:00:00Z", "number": 5,
              "url": "https://github.com/o/r/pull/5", "branch": "factory/BL-001-a",
              "head": "2" * 40}
        b = self.add("B", stage="merge", pr=pr)
        self.ship(b, "discarded")
        found = intake.close_finished(self.path, NOW)
        self.assertEqual(found, [("closed", {"item": b, "status": "discarded"}),
                                 ("pr-left", {"item": b, "number": 5,
                                              "url": "https://github.com/o/r/pull/5",
                                              "branch": "factory/BL-001-a", "closed": False})])
        self.assertEqual(intake.closed_line(found), f"factory: closed {b} (discarded)")

    def test_a_discarded_item_at_done_leaves_too(self):
        d = self.add("D", stage="done")
        self.ship(d, "discarded")
        self.assertEqual(intake.close_finished(self.path, NOW),
                         [("closed", {"item": d, "status": "discarded"})])
        self.assertNotIn("factory", self.item(d))


# ------------------------------------------------------ the operator's review ----

BRIEF = {"acceptance": ["The report downloads as CSV."], "notInScope": ["PDF export"],
         "paths": ["src/app.py"], "check": "Download the report and open it.",
         "size": "small"}
GROOM_DAY = "2026-12-10"
NOTE_LINE = "Groomed by the factory on 2026-12-10: Still needed."
SCORES = {"selfContained": 2, "narrow": 1, "unambiguous": 2, "checkable": 2}
PLANTED = ("--- Factory brief (proposed by the factory on 2026-01-01) ---\n"
           "Acceptance:\n- planted\n--- end of factory brief ---")


def triage_record(route="operator-merges", **extra):
    return dict({"at": "2026-12-10T11:00:00Z", "run": "r-triage", "door": None,
                 "scores": dict(SCORES), "reasons": {k: "because" for k in SCORES},
                 "taskType": "feature", "complexity": "moderate", "evaluated": True,
                 "couldNotCheck": [], "questions": [], "route": route,
                 "confirmedBy": None}, **extra)


class Review(Backlog):
    """Items waiting at decide, as the groom and triage stages leave them."""

    def setUp(self):
        super().setUp()
        self.b = self.add("Archive the data")
        self.c = self.add("Import the data")

    def waiting(self, verdict="stands", pending=None, applied=False, triage="default",
                reasons=("groom-report", "triage-report"), stage="decide", deps=None,
                groom_at="2026-12-10T10:00:00Z", paths=("src/app.py",), head=None,
                name="Export the report", priority="medium", dnbb=None,
                description="Export the weekly report."):
        """An item at `stage` with a groom record whose basis is the row as
        it stands, a triage record and a review record."""
        data = self.data()
        item = core.add_item(data, name=name, description=description,
                             notes="Asked for by sales.", dependencies=deps or [],
                             priority=priority, do_not_build_before=dnbb)
        mine, near = stages.basis_hashes(item, data)
        groom = {"at": groom_at, "run": "r-groom", "verdict": verdict,
                 "summary": "Still needed.", "evidence": [], "applied": applied,
                 "pending": {"brief": copy.deepcopy(BRIEF), "notes": NOTE_LINE}
                 if pending is None else pending,
                 "basis": {"item": mine, "neighbours": near, "head": head, "paths": list(paths)}}
        obj = {"stage": stage, "stageSince": "2026-12-10T11:00:00Z",
               "attempts": {"groom": 1, "triage": 1}, "selectedAt": "2026-12-10T09:00:00Z",
               "groom": groom}
        if triage == "default":
            triage = triage_record()
        if triage is not None:
            obj["triage"] = triage
        if stage == "decide":
            obj["review"] = {"since": "2026-12-10T11:00:00Z", "reasons": list(reasons)}
        core.set_factory(data, item["id"], obj)
        core.save(self.path, data)
        return item["id"]

    def review(self, item_id, action, by="cli", **kw):
        """intake.review as its callers make it: under the write lock."""
        with core.write_lock(self.path):
            return intake.review(self.path, item_id, action, NOW, by, **kw)

    def refused(self, item_id, action, message, **kw):
        before = self.path.read_bytes()
        with self.assertRaises(core.BacklogError) as caught:
            self.review(item_id, action, **kw)
        self.assertIn(message, str(caught.exception))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.settled(), [])

    def settled(self):
        return [e for e in events.recent(self.path, 50) if e["type"] == "review-settled"]

    def close(self, item_id, status):
        """The operator ships or discards the item by hand, between ticks."""
        data = self.data()
        core.edit_item(data, item_id, status=status)
        core.save(self.path, data)


class AcceptTest(Review):
    def test_accept_applies_the_brief_and_the_notes_and_the_route_takes_effect(self):
        a = self.waiting()
        result = self.review(a, "accept")
        item = self.item(a)
        self.assertEqual(item["description"],
                         "Export the weekly report.\n\n" + stages.brief_block(BRIEF, GROOM_DAY))
        self.assertEqual(item["notes"], "Asked for by sales.\n" + NOTE_LINE)
        obj = item["factory"]
        self.assertEqual(obj["stage"], "build")
        self.assertEqual(obj["stageSince"], "2026-12-14T15:00:00Z")
        self.assertNotIn("review", obj)
        self.assertNotIn("pending", obj["groom"])
        self.assertIs(obj["groom"]["applied"], True)
        self.assertEqual((obj["triage"]["route"], obj["triage"]["confirmedBy"]),
                         ("operator-merges", "cli"))
        self.assertEqual(obj["attempts"], {"groom": 1, "triage": 1})
        self.assertEqual(obj["selectedAt"], "2026-12-10T09:00:00Z")
        self.assertEqual(result, {"item": a, "action": "accept", "stage": "build",
                                  "route": "operator-merges", "status": "new",
                                  "summary": "accepted, route operator-merges, now at build",
                                  "line": f"factory: {a} accepted, route operator-merges, "
                                          "now at build"})
        [event] = self.settled()
        self.assertEqual({k: v for k, v in event.items() if k != "ts"}, {
            "type": "review-settled", "item": a, "action": "accept", "by": "cli",
            "groomVerdict": "stands", "groomApplied": True, "routeProposed": "operator-merges",
            "routeChosen": "operator-merges", "agreed": True})
        # What the accept wrote is not itself a reason to groom again.
        self.assertIsNone(intake.stale(item, self.cfg, self.data(), self.root,
                                       NOW + timedelta(days=30)))

    def test_an_accept_on_a_new_screen_leads_to_a_drawing(self):
        cfg = store.load_config(self.path)
        cfg["stages"]["wireframe"]["mode"] = "on"
        store.save_config(self.path, cfg)
        a = self.waiting(triage=dict(triage_record(), screens="new"))
        result = self.review(a, "accept")
        self.assertEqual((self.item(a)["factory"]["stage"], result["stage"]),
                         ("wireframe", "wireframe"))
        self.assertTrue(result["summary"].endswith("a drawing comes before the build"),
                        result["summary"])

    def test_accept_applies_every_revised_field_and_ignores_planted_markers(self):
        a = self.waiting(verdict="revise", deps=[self.b], pending={
            "brief": copy.deepcopy(BRIEF), "notes": NOTE_LINE,
            "changes": {"name": "Export the report as CSV",
                        "description": "Export it as CSV.\n\n" + PLANTED,
                        "addDependencies": [self.c], "removeDependencies": [self.b]}})
        self.review(a, "accept")
        item = self.item(a)
        self.assertEqual(item["name"], "Export the report as CSV")
        self.assertEqual(item["description"],
                         "Export it as CSV.\n\n" + stages.brief_block(BRIEF, GROOM_DAY))
        self.assertEqual(item["dependencies"], [self.c])
        self.assertEqual(item["factory"]["stage"], "build")
        basis = item["factory"]["groom"]["basis"]
        self.assertEqual((basis["item"], basis["neighbours"]),
                         stages.basis_hashes(item, self.data()))

    def test_a_signal_already_present_survives_the_accept(self):
        a = self.waiting(verdict="revise", pending={
            "brief": copy.deepcopy(BRIEF), "notes": NOTE_LINE,
            "changes": {"addDependencies": [self.c]}})
        data = self.data()
        core.edit_item(data, a, description="Export the monthly report.")
        core.save(self.path, data)
        self.review(a, "accept")
        item = self.item(a)
        self.assertEqual(item["dependencies"], [self.c])     # additive: accepted
        self.assertTrue(item["description"].startswith("Export the monthly report.\n\n"))
        self.assertEqual(intake.stale(dict(item), self.cfg, self.data(), self.root,
                                      NOW), "the item changed")

    def test_a_rewrite_over_text_changed_since_the_groom_is_refused(self):
        for field, change in (("description", {"description": "Export it as CSV."}),
                              ("name", {"name": "Export the report as CSV"})):
            with self.subTest(field=field):
                a = self.waiting(verdict="revise", pending={
                    "brief": copy.deepcopy(BRIEF), "notes": NOTE_LINE, "changes": change})
                data = self.data()
                core.edit_item(data, a, description="Export the weekly report, and the "
                                                    "monthly one too.")
                core.save(self.path, data)
                self.refused(a, "accept", f"{a}: the item's text changed since the groom "
                                          "read it")
                with self.assertRaises(core.BacklogError) as caught:
                    self.review(a, "accept")
                self.assertIn("accept without the groom changes", str(caught.exception))
                self.assertIn("send it back", str(caught.exception))
                # The two exits work.
                self.review(a, "accept", groom=False)
                item = self.item(a)
                self.assertEqual(item["description"],
                                 "Export the weekly report, and the monthly one too.")
                self.assertEqual(item["factory"]["stage"], "build")
                self.purge_settled()            # the next subtest starts with no event

    def purge_settled(self):
        for log in store.factory_dir(self.path).glob("events-*.jsonl"):
            log.unlink()

    def test_a_rewrite_can_be_sent_back_when_the_text_changed(self):
        a = self.waiting(verdict="revise", pending={
            "brief": copy.deepcopy(BRIEF), "notes": NOTE_LINE,
            "changes": {"name": "Export the report as CSV"}})
        data = self.data()
        core.edit_item(data, a, name="Export the report, edited")
        core.save(self.path, data)
        self.review(a, "send-back", note="I renamed it; groom the new text.")
        self.assertEqual(self.item(a)["factory"]["stage"], "groom")

    def test_the_factorys_own_additive_edits_do_not_trip_the_refusal(self):
        """The basis of a groom made in mode on is the row with its own added
        dependencies; the brief, the notes line and the priority are outside
        the item hash. A rewrite still waiting is accepted."""
        data = self.data()
        item = core.add_item(data, name="Export the report",
                             description="Export the weekly report.", notes="Asked for.")
        core.save(self.path, data)
        a = item["id"]
        mine = stages._item_hash(item, [self.c])          # as _seen_basis makes it
        data = self.data()
        near = stages.basis_hashes(dict(item, dependencies=[self.c]), data)[1]
        block = stages.brief_block(BRIEF, GROOM_DAY)
        core.edit_item(data, a, dependencies=[self.c], priority="high",
                       description="Export the weekly report.\n\n" + block,
                       notes="Asked for.\n" + NOTE_LINE)
        core.set_factory(data, a, {
            "stage": "decide", "stageSince": "2026-12-10T11:00:00Z", "attempts": {},
            "selectedAt": "2026-12-10T09:00:00Z",
            "groom": {"at": "2026-12-10T10:00:00Z", "run": "r-groom", "verdict": "revise",
                      "summary": "Rename it.", "evidence": [], "applied": True,
                      "pending": {"changes": {"name": "Export the report as CSV"}},
                      "basis": {"item": mine, "neighbours": near, "head": None,
                                "paths": ["src/app.py"]}},
            "triage": triage_record(),
            "review": {"since": "2026-12-10T11:00:00Z", "reasons": ["groom-pending"]}})
        core.save(self.path, data)
        self.assertIsNone(intake.stale(self.item(a), self.cfg, self.data(), self.root, NOW))
        self.review(a, "accept")
        after = self.item(a)
        self.assertEqual(after["name"], "Export the report as CSV")
        # The accepted rewrite moved the basis: no signal afterwards either.
        self.assertIsNone(intake.stale(after, self.cfg, self.data(), self.root, NOW))

    def test_a_revise_whose_brief_is_already_on_the_row_keeps_it(self):
        a = self.waiting(verdict="revise", applied=True, reasons=("groom-pending",),
                         pending={"changes": {"description": "Export it as CSV."}})
        data = self.data()
        block = stages.brief_block(BRIEF, GROOM_DAY)
        core.edit_item(data, a, description="Export the weekly report.\n\n" + block)
        core.save(self.path, data)
        self.review(a, "accept")
        self.assertEqual(self.item(a)["description"], "Export it as CSV.\n\n" + block)

    def test_a_change_the_row_already_has_is_dropped(self):
        a = self.waiting(verdict="revise", pending={
            "brief": copy.deepcopy(BRIEF), "notes": NOTE_LINE,
            "changes": {"addDependencies": [self.c]}})
        data = self.data()
        core.edit_item(data, a, dependencies=[self.c])
        core.save(self.path, data)
        self.review(a, "accept")
        self.assertEqual(self.item(a)["dependencies"], [self.c])

    def test_accept_with_another_route_records_that_it_was_not_agreed(self):
        a = self.waiting()
        result = self.review(a, "accept", route="needs-decisions")
        obj = self.item(a)["factory"]
        self.assertEqual(obj["stage"], "questions")
        self.assertEqual(obj["triage"]["route"], "needs-decisions")
        self.assertEqual(result["line"],
                         f"factory: {a} accepted, route needs-decisions, now at questions")
        [event] = self.settled()
        self.assertEqual((event["routeProposed"], event["routeChosen"], event["agreed"]),
                         ("operator-merges", "needs-decisions", False))

    def test_accept_with_the_same_route_given_is_agreed(self):
        a = self.waiting()
        self.review(a, "accept", route="operator-merges")
        self.assertIs(self.settled()[0]["agreed"], True)

    def test_accept_without_the_groom_changes_leaves_the_item_alone(self):
        a = self.waiting()
        before = self.item(a)
        self.review(a, "accept", groom=False)
        item = self.item(a)
        for key in ("name", "description", "notes", "dependencies"):
            self.assertEqual(item[key], before[key], key)
        self.assertNotIn("pending", item["factory"]["groom"])
        self.assertIs(item["factory"]["groom"]["applied"], False)
        self.assertEqual(item["factory"]["stage"], "build")
        [event] = self.settled()
        self.assertEqual((event["groomApplied"], event["agreed"]), (False, False))

    def test_accept_by_the_editor_is_confirmed_by_the_editor(self):
        a = self.waiting()
        self.review(a, "accept", by="editor")
        self.assertEqual(self.item(a)["factory"]["triage"]["confirmedBy"], "editor")
        self.assertEqual(self.settled()[0]["by"], "editor")

    def test_a_route_the_triage_did_not_give_must_be_chosen(self):
        a = self.waiting(triage=triage_record(route=None, evaluated=False),
                         reasons=("groom-report", "triage-report", "triage-not-evaluated"))
        self.refused(a, "accept", f"{a} has no route to accept (groom-report, triage-report, "
                                  "triage-not-evaluated): choose one")
        self.review(a, "accept", route="hands-off")
        obj = self.item(a)["factory"]
        self.assertEqual((obj["stage"], obj["triage"]["route"]), ("build", "hands-off"))
        [event] = self.settled()
        self.assertNotIn("routeProposed", event)
        self.assertEqual((event["routeChosen"], event["agreed"]), ("hands-off", False))

    def test_a_one_way_door_is_never_routed_hands_off(self):
        door = {"name": "money", "matched": "billing"}
        a = self.waiting(triage=triage_record(door=door))
        self.refused(a, "accept", f"{a} matched the one-way door money (billing): it is never "
                                  "routed hands-off", route="hands-off")
        self.review(a, "accept", route="operator-merges")
        self.assertEqual(self.settled()[0]["door"], "money")
        self.assertEqual(self.item(a)["factory"]["triage"]["door"], door)

    def test_no_accept_of_a_rewrite_that_renames_a_door_away_opens_it(self):
        # The reviewer's reproduction: the row names a door, the waiting
        # revise renames it away, and triage proposed hands-off.
        self.cfg["oneWayDoors"] = [{"name": "widgets", "words": ["frobnicate"], "paths": []}]
        store.save_config(self.path, self.cfg)
        door = {"name": "widgets", "matched": 'word "frobnicate" in the name'}
        for groom in (True, False):
            for route in (None, "hands-off"):
                with self.subTest(groom=groom, route=route):
                    a = self.waiting(verdict="revise", name="Frobnicate the widget",
                                     triage=triage_record(route="hands-off"),
                                     pending={"brief": copy.deepcopy(BRIEF), "notes": NOTE_LINE,
                                              "changes": {"name": "Improve the widget"}})
                    if route == "hands-off":
                        before, count = self.path.read_bytes(), len(self.settled())
                        with self.assertRaises(core.BacklogError) as caught:
                            self.review(a, "accept", route=route, groom=groom)
                        self.assertIn(f"{a} matched the one-way door widgets",
                                      str(caught.exception))
                        self.assertEqual(self.path.read_bytes(), before)
                        self.assertEqual(len(self.settled()), count)
                        continue
                    result = self.review(a, "accept", groom=groom)
                    item = self.item(a)
                    self.assertEqual(item["name"], "Improve the widget" if groom
                                     else "Frobnicate the widget")
                    self.assertEqual((result["route"], result["stage"]),
                                     ("operator-merges", "build"))
                    record = item["factory"]["triage"]
                    self.assertEqual((record["route"], record["door"]),
                                     ("operator-merges", door))
                    self.assertEqual(self.settled()[0]["door"], "widgets")

    def test_a_door_matched_since_triage_lowers_a_stored_hands_off(self):
        a = self.waiting(triage=triage_record(route="hands-off"))
        self.cfg["oneWayDoors"] = [{"name": "reports", "words": ["report"], "paths": []}]
        store.save_config(self.path, self.cfg)
        result = self.review(a, "accept")
        self.assertEqual(result["route"], "operator-merges")
        self.assertEqual(self.item(a)["factory"]["triage"]["route"], "operator-merges")
        self.assertEqual(self.settled()[0]["door"], "reports")
        self.assertEqual(self.item(a)["factory"]["triage"]["door"],
                         {"name": "reports", "matched": 'word "report" in the name'})

    def test_where_changes_are_merged_by_risk_that_can_be_asked_for_a_flagged_item(self):
        # The flag stays on the record, where the rating reads it, and it is nobody's
        # word that the operator merges the item.
        door = {"name": "money", "matched": "billing"}
        self.cfg["merge"]["upTo"] = "medium"
        store.save_config(self.path, self.cfg)
        for proposed in ("needs-decisions", "hands-off", "operator-merges"):
            for route in ("hands-off", None, "operator-merges"):
                with self.subTest(proposed=proposed, route=route):
                    a = self.waiting(triage=triage_record(route=proposed, door=door))
                    self.review(a, "accept", route=route)
                    item = self.item(a)
                    self.assertEqual(item["factory"]["triage"]["door"], door)
                    self.assertEqual(item["factory"]["triage"]["route"],
                                     proposed if proposed == "needs-decisions" and not route
                                     else "operator-merges")
                    self.assertIs(factory_risk.chose_to_merge(item), route == "operator-merges")

    def test_a_door_on_the_row_holds_when_the_accepted_rewrite_drops_its_words(self):
        # The row matches a door the triage record does not name (the door
        # was added since). Accepting a rewrite without the words must not
        # open it.
        a = self.waiting(triage=triage_record(route="hands-off"),
                         pending={"brief": copy.deepcopy(BRIEF), "notes": NOTE_LINE,
                                  "changes": {"description": "Export the report every Monday."}})
        self.cfg["oneWayDoors"] = [{"name": "reports", "words": ["weekly report"], "paths": []}]
        store.save_config(self.path, self.cfg)
        self.refused(a, "accept", f"{a} matched the one-way door reports", route="hands-off")
        result = self.review(a, "accept")
        item = self.item(a)
        self.assertNotIn("weekly report", item["description"])
        self.assertEqual((result["route"], result["stage"]), ("operator-merges", "build"))
        self.assertEqual(item["factory"]["triage"]["route"], "operator-merges")
        self.assertEqual(self.settled()[0]["door"], "reports")

    def test_a_done_verdict_is_shipped_with_its_commit(self):
        a = self.waiting(verdict="done", triage=None, reasons=("groom-done",), paths=(),
                         pending={"notes": NOTE_LINE, "status": "shipped", "commit": "abc1234"})
        result = self.review(a, "accept")
        item = self.item(a)
        self.assertEqual(item["status"], "shipped")
        self.assertEqual(item["artifacts"], [{"label": "Shipped in", "url": "abc1234"}])
        self.assertEqual(item["notes"], "Asked for by sales.\n" + NOTE_LINE)
        self.assertEqual(item["factory"]["stage"], "done")
        self.assertEqual(result["line"], f"factory: {a} accepted, shipped, now at done")
        [event] = self.settled()
        self.assertEqual((event["groomVerdict"], event["agreed"]), ("done", True))
        self.assertNotIn("routeChosen", event)

    def test_a_retire_is_discarded_with_its_note_and_leaves_unremembered(self):
        a = self.waiting(verdict="retire", triage=None, reasons=("groom-retire",), paths=(),
                         pending={"notes": NOTE_LINE, "status": "discarded"})
        result = self.review(a, "accept")
        item = self.item(a)
        self.assertEqual(item["status"], "discarded")
        self.assertEqual(item["notes"], "Asked for by sales.\n" + NOTE_LINE)
        self.assertNotIn("factory", item)
        self.assertEqual(store.load_groomed(self.path), {})
        self.assertEqual(result["stage"], None)
        self.assertEqual(result["line"], f"factory: {a} accepted, discarded, left the factory")

    def test_a_done_or_retire_takes_no_route_and_needs_its_changes(self):
        a = self.waiting(verdict="retire", triage=None, reasons=("groom-retire",), paths=(),
                         pending={"notes": NOTE_LINE, "status": "discarded"})
        self.refused(a, "accept", "a route does not apply to a retire verdict",
                     route="hands-off")
        self.refused(a, "accept", "without its groom changes a retire verdict leaves nothing "
                                  "to accept", groom=False)

    def test_accept_needs_an_item_waiting_for_review(self):
        a = self.waiting(stage="build")
        self.refused(a, "accept", f"{a} is not waiting for review (it is at build)")
        d = self.add("D", stage="decide")
        self.refused(d, "accept", f"{d} is not waiting for review (it is at decide)")
        w = self.add("W", stage="wireframe")        # the word the operator reads
        self.refused(w, "accept", f"{w} is not waiting for review (it is at drawing)")

    def test_a_too_vague_card_cannot_be_accepted_only_sent_back_or_removed(self):
        a = self.waiting(reasons=("too-many-questions",), pending={})
        self.refused(a, "accept", f"{a}: this item needs a rewrite: send it back with a "
                                  "note, or remove it")
        self.refused(a, "accept", "this item needs a rewrite", route="hands-off")
        b = self.waiting(reasons=("groom-report", "too-many-questions"))
        self.refused(b, "accept", "this item needs a rewrite", groom=False)
        self.review(a, "send-back", note="Split it into the export and the email.")
        obj = self.item(a)["factory"]
        self.assertEqual((obj["stage"], obj["concern"]),
                         ("groom", "Split it into the export and the email."))
        self.review(b, "remove")
        self.assertNotIn("factory", self.item(b))

    def test_a_stands_with_no_triage_record_is_refused(self):
        a = self.waiting(triage=None, reasons=("groom-report",))
        self.refused(a, "accept", f"{a} has no triage record")

    def test_a_damaged_groom_record_is_refused_with_the_way_past_it(self):
        routed = [
            ({"changes": {"description": ["a list"]}}, "changes.description"),
            ({"changes": {"name": 7}}, "changes.name"),
            ({"changes": "rename it"}, "changes"),
            ({"changes": {"addDependencies": "BL-001"}}, "changes.addDependencies"),
            ({"changes": {"removeDependencies": [3]}}, "changes.removeDependencies"),
            ({"notes": 5}, "notes"),
            ({"brief": "short"}, "brief"),
            ({"brief": {"acceptance": ["x"]}}, "brief"),
            ({"status": "gone"}, "status"),
            ({"brief": dict(BRIEF, acceptance="One long line")}, "brief.acceptance"),
            ({"brief": dict(BRIEF, paths="src/app.py")}, "brief.paths"),
            ({"brief": dict(BRIEF, notInScope="PDF export")}, "brief.notInScope"),
            ({"brief": dict(BRIEF, size="huge")}, "brief.size"),
        ]
        for pending, what in routed:
            with self.subTest(pending=pending):
                a = self.waiting(verdict="revise", pending=pending)
                self.refused(a, "accept", f"{a}: the groom record is damaged")
                self.refused(a, "accept", what)
                self.refused(a, "accept", "accept without the groom changes (--no-groom), "
                                          "send it back or remove it")
        # Without the groom changes the damaged record is no obstacle.
        self.review(a, "accept", groom=False)
        self.assertEqual(self.item(a)["factory"]["stage"], "build")

    def test_a_damaged_done_record_is_refused_without_a_traceback(self):
        a = self.waiting(verdict="done", triage=None, reasons=("groom-done",), paths=(),
                         pending={"notes": NOTE_LINE, "status": "shipped"})
        before = self.path.read_bytes()
        with self.assertRaises(core.BacklogError) as caught:
            self.review(a, "accept")
        message = str(caught.exception)
        self.assertIn(f"{a}: the groom record is damaged (a shipped status has no commit)",
                      message)
        self.assertIn("send it back or remove it", message)
        self.assertNotIn("--no-groom", message)         # a done takes no accept without it
        self.assertEqual(self.path.read_bytes(), before)

    def test_the_review_takes_no_lock_of_its_own_and_saves_once(self):
        a = self.waiting()
        saves, real = [], core.save

        def save(path, data):
            saves.append(fcntl_held(Path(path).parent))
            real(path, data)

        with core.write_lock(self.path), \
                mock.patch.object(intake.core, "write_lock") as lock, \
                mock.patch.object(intake.core, "save", save):
            intake.review(self.path, a, "accept", NOW, "cli")
        lock.assert_not_called()
        self.assertEqual(saves, [True])

    def test_the_review_works_while_the_factory_is_off_or_stopped(self):
        a = self.waiting()
        factory.stop(self.path, "cli", NOW)
        self.review(a, "accept")
        self.assertEqual(self.item(a)["factory"]["stage"], "build")


PARTS = [{"name": "Export the report as CSV", "description": "The CSV half."},
         {"name": "Email the report", "description": "The email half."}]
ACCEPT_DAY = "2026-12-14"           # NOW's day: the day the Accept carries the verdict out


class OneClickTest(Review):
    """Accept on a split or merge card carries the verdict out, in one save."""

    def setUp(self):
        super().setUp()
        self._machine = os.environ.get("BACKLOG_FACTORY_MACHINE_DIR")
        os.environ["BACKLOG_FACTORY_MACHINE_DIR"] = str(self.root / "machine")

    def tearDown(self):
        if self._machine is None:
            os.environ.pop("BACKLOG_FACTORY_MACHINE_DIR", None)
        else:
            os.environ["BACKLOG_FACTORY_MACHINE_DIR"] = self._machine
        super().tearDown()

    def split_card(self, parts=None, **kw):
        pending = {"notes": NOTE_LINE, "parts": copy.deepcopy(PARTS if parts is None else parts)}
        return self.waiting(**dict({"verdict": "split", "triage": None, "paths": (),
                                    "reasons": ("groom-split",), "pending": pending}, **kw))

    def merge_card(self, target, **kw):
        return self.waiting(**dict({"verdict": "merge", "triage": None, "paths": (),
                                    "reasons": ("groom-merge",),
                                    "pending": {"notes": NOTE_LINE, "duplicateOf": target}}, **kw))

    def depend(self, item_id, deps):
        data = self.data()
        core.edit_item(data, item_id, dependencies=list(deps))
        core.save(self.path, data)

    def event_fields(self):
        [event] = self.settled()
        return {k: v for k, v in event.items() if k != "ts"}

    # ------------------------------------------------------------- split ----

    def test_a_split_creates_the_parts_and_discards_the_item(self):
        a = self.split_card(deps=[self.b], priority="high", dnbb="2027-01-15")
        d = self.add("Report on the exports", deps=[a])
        e = self.add("Archive the exports", deps=[self.c, a])
        before = intake.in_factory(self.data())
        result = self.review(a, "accept")
        p1, p2 = f"BL-{int(d[3:]) + 2:03d}", f"BL-{int(d[3:]) + 3:03d}"
        self.assertEqual(result, {"item": a, "action": "accept", "stage": None, "route": None,
                                  "status": "discarded", "summary": f"split into {p1}, {p2}",
                                  "line": f"factory: {a} split into {p1} and {p2}",
                                  "split": [p1, p2]})
        data = self.data()
        for part_id, part in zip((p1, p2), PARTS):
            row = core.get_item(data, part_id)
            self.assertEqual(
                {k: row[k] for k in ("name", "description", "status", "priority",
                                     "dependencies", "doNotBuildBefore", "artifacts", "notes")},
                {"name": part["name"], "description": part["description"], "status": "new",
                 "priority": "high", "dependencies": [self.b], "doNotBuildBefore": "2027-01-15",
                 "artifacts": [],
                 "notes": f"Split from {a} by the factory's groom on {ACCEPT_DAY}."})
            self.assertNotIn("factory", row)
        # Every other item that depended on the original depends on every part, in place.
        self.assertEqual(core.get_item(data, d)["dependencies"], [p1, p2])
        self.assertEqual(core.get_item(data, e)["dependencies"], [self.c, p1, p2])
        original = core.get_item(data, a)
        self.assertEqual(original["status"], "discarded")
        self.assertEqual(original["notes"],
                         f"Asked for by sales.\nSplit into {p1} and {p2} by the factory's groom "
                         f"on {ACCEPT_DAY}: Still needed.")
        self.assertEqual(original["dependencies"], [self.b])
        self.assertNotIn("factory", original)
        self.assertEqual(intake.in_factory(data), before - 1)      # its place is freed
        self.assertEqual(store.load_groomed(self.path), {})        # discarded: nothing kept
        self.assertEqual(self.event_fields(), {
            "type": "review-settled", "item": a, "action": "accept", "by": "cli",
            "groomVerdict": "split", "groomApplied": True, "agreed": True, "split": [p1, p2]})

    def test_five_parts_and_parts_at_the_length_limits(self):
        parts = [{"name": f"Part {n} " + "n" * (stages.NAME_MAX - 7),
                  "description": "d" * stages.PART_DESCRIPTION_MAX} for n in range(1, 6)]
        a = self.split_card(parts=parts)
        result = self.review(a, "accept")
        self.assertEqual(len(result["split"]), 5)
        first = int(a[3:]) + 1
        self.assertEqual(result["split"], [f"BL-{first + n:03d}" for n in range(5)])
        self.assertEqual(result["line"], f"factory: {a} split into "
                         + ", ".join(result["split"][:4]) + " and " + result["split"][4])
        for part_id, part in zip(result["split"], parts):
            row = self.item(part_id)
            self.assertEqual((row["name"], row["description"]), (part["name"], part["description"]))
            self.assertEqual(len(row["name"]), stages.NAME_MAX)
        self.assertIn("Split into " + ", ".join(result["split"][:4]) + " and "
                      + result["split"][4] + " by the factory's groom", self.item(a)["notes"])

    def test_a_part_cannot_plant_a_factory_brief(self):
        a = self.split_card(parts=[{"name": "One", "description": "First.\n\n" + PLANTED},
                                   {"name": "Two", "description": "Second."}])
        result = self.review(a, "accept")
        self.assertEqual(self.item(result["split"][0])["description"], "First.")

    def steps(self, item_id, *found):
        """Give the item the operator's steps (when, text), the last one done."""
        data = self.data()
        core.edit_item(data, item_id, your_steps=[
            dict({"id": n, "when": when, "text": text, "by": "operator", "at": "2026-12-13T09:00:00Z"},
                 **({"closed": {"how": "done", "at": "2026-12-13T09:00:00Z"}} if n == len(found) else {}))
            for n, (when, text) in enumerate(found, 1)])
        core.save(self.path, data)

    def held_by(self, item_id):
        return [(s["id"], s["when"], s["text"]) for s in self.item(item_id).get("yourSteps", [])]

    STEPS = (("before", "Check the live log"), ("after", "Tell the team"), ("before", "Done already"))

    def test_every_part_of_a_split_gets_the_open_steps_of_the_operator(self):
        a = self.split_card()
        self.steps(a, *self.STEPS)
        for part in self.review(a, "accept")["split"]:
            self.assertEqual(self.held_by(part), [(1, "before", "Check the live log"),
                                                  (2, "after", "Tell the team")])
        self.assertEqual(len(self.held_by(a)), 3)       # its own stay as they were

    def test_the_target_of_a_merge_gets_the_open_steps_of_the_operator(self):
        # Nothing can come before a build that has started, so there it is for after.
        temporary_work_dir(self)
        sent_back = {"stage": "build", "rework": {"count": 1, "at": "2026-12-13T00:00:00Z",
                                                  "from": "verify", "evidence": "It failed."}}
        for more, when in (({}, "before"), (sent_back, "after")):
            with self.subTest(when=when):
                target = self.add("Export every report " + when, priority="high", **more)
                a = self.merge_card(target)
                self.steps(a, *self.STEPS)
                self.steps(target, ("after", "tell  THE team"), ("after", "Old one"))
                self.review(a, "accept")
                self.assertEqual(self.held_by(target), [
                    (1, "after", "tell  THE team"), (2, "after", "Old one"),
                    (3, when, "Check the live log")])

    def test_a_first_build_that_is_running_has_started_too(self):
        temporary_work_dir(self)
        target = self.add("Export every report", stage="build")
        store.item_work_dir(self.path, target).mkdir(parents=True)
        a = self.merge_card(target)
        self.steps(a, *self.STEPS)
        self.review(a, "accept")
        self.assertEqual([when for _, when, _ in self.held_by(target)], ["after", "after"])

    def test_the_steps_are_added_where_the_changes_are_refused_and_only_there(self):
        for edited, wanted in ((True, [(1, "before", "Order it")]), (False, [])):
            a = self.waiting(name=f"Export it {edited}", verdict="revise", pending={
                "notes": NOTE_LINE, "at": "2026-12-10T10:00:00Z",
                "steps": [{"when": "before", "text": "Order it"}],
                "changes": {"description": "Another text."}})
            if edited:
                data = self.data()
                core.edit_item(data, a, description="My own words.")
                core.save(self.path, data)
                shown = asks.card(self.item(a), stale="the item changed")
                self.assertIn("It adds a step for you before the build: Order it", shown["notes"])
            self.review(a, "accept", groom=False)
            self.assertEqual(self.held_by(a), wanted)
            self.assertNotEqual(self.item(a)["description"], "Another text.")

    def test_a_split_or_merge_still_waits_for_the_operator_in_groom_mode_on(self):
        self.cfg["stages"]["groom"]["mode"] = "on"
        for verdict in ("split", "merge"):
            with self.subTest(verdict=verdict):
                placed = stages.place_after_groom(
                    {"status": "new", "factory": {"groom": {"verdict": verdict}}}, self.cfg, NOW)
                self.assertEqual(placed["stage"], "decide")
                self.assertEqual(placed["factory"]["review"]["reasons"], [f"groom-{verdict}"])

    def test_a_split_is_refused_when_its_parts_cannot_be_used(self):
        for parts in ([PARTS[0]], PARTS * 3, [PARTS[0], {"name": "x"}],
                      [PARTS[0], {"name": "two\nlines", "description": "d"}], "two items"):
            with self.subTest(parts=parts):
                a = self.split_card(parts=parts)
                self.refused(a, "accept", f"{a}: the groom's parts cannot be used (parts")
                self.refused(a, "accept", "send it back or remove it")
        a = self.waiting(verdict="split", triage=None, paths=(), reasons=("groom-split",),
                         pending={"notes": NOTE_LINE})
        self.refused(a, "accept", f"{a}: the groom's parts cannot be used (parts: must be 2 "
                                  "to 5 proposed items); send it back or remove it")

    def test_a_split_of_an_item_changed_since_its_groom_is_refused(self):
        for change in ({"name": "Export the report twice"},
                       {"description": "Export the monthly report."},
                       {"dependencies": ["BL-001"]}, {"do_not_build_before": "2027-02-01"}):
            with self.subTest(change=change):
                a = self.split_card()
                data = self.data()
                core.edit_item(data, a, **change)
                core.save(self.path, data)
                self.refused(a, "accept", f"{a}: it changed since it was groomed; send it back "
                                          "to be groomed again")
        # Notes and priority are not what the groom read: they do not refuse it.
        a = self.split_card()
        data = self.data()
        core.edit_item(data, a, notes="A later note.", priority="low")
        core.save(self.path, data)
        result = self.review(a, "accept")
        self.assertEqual([self.item(p)["priority"] for p in result["split"]], ["low", "low"])

    def test_a_split_takes_no_route_and_needs_its_groom(self):
        a = self.split_card()
        self.refused(a, "accept", f"{a}: a route does not apply to a split verdict",
                     route="operator-merges")
        self.refused(a, "accept", f"{a}: without its groom changes a split verdict leaves "
                                  "nothing to accept; send it back or remove it", groom=False)

    def test_a_split_or_merge_of_an_item_no_longer_open_is_refused(self):
        a = self.split_card()
        m = self.merge_card(self.b)
        for item_id in (a, m):
            for status in ("shipped", "discarded"):
                with self.subTest(item=item_id, status=status):
                    self.close(item_id, status)
                    self.refused(item_id, "accept", f"{item_id} is already {status}")
        self.assertEqual(len(self.data()["items"]), 4)                 # no part was made

    def test_send_back_and_remove_of_a_split_card_work_as_before(self):
        a, b = self.split_card(), self.split_card()
        self.review(a, "send-back", note="Keep it whole.")
        self.assertEqual(self.item(a)["factory"]["stage"], "groom")
        self.review(b, "remove")
        self.assertNotIn("factory", self.item(b))
        self.assertEqual(self.item(b)["status"], "new")
        self.assertEqual(len(self.data()["items"]), 4)

    # ------------------------------------------------------------- merge ----

    def test_a_merge_discards_the_item_and_notes_it_on_the_target(self):
        target = self.add("Export every report", priority="high", deps=[self.c], stage="build",
                          groom=dict(GROOM))
        before_target = self.item(target)
        a = self.merge_card(target, deps=[self.b])
        d = self.add("Report on the exports", deps=[a])
        e = self.add("Archive the exports", deps=[a, target, self.c])
        result = self.review(a, "accept")
        self.assertEqual(result, {"item": a, "action": "accept", "stage": None, "route": None,
                                  "status": "discarded", "summary": f"merged into {target}",
                                  "line": f"factory: {a} merged into {target}",
                                  "mergedInto": target})
        merged = self.item(a)
        self.assertEqual(merged["status"], "discarded")
        self.assertEqual(merged["notes"], f"Asked for by sales.\nMerged into {target} by the "
                                          f"factory's groom on {ACCEPT_DAY}: Still needed.")
        self.assertNotIn("factory", merged)
        self.assertEqual(merged["dependencies"], [self.b])
        after_target = self.item(target)
        self.assertEqual(after_target["notes"], f"Also covers {a} (Export the report), merged "
                                                f"into it on {ACCEPT_DAY}.")
        for key in ("name", "description", "priority", "dependencies", "status",
                    "doNotBuildBefore", "artifacts", "factory"):
            self.assertEqual(after_target[key], before_target[key], key)   # the item's own deps
        self.assertEqual(self.item(d)["dependencies"], [target])
        self.assertEqual(self.item(e)["dependencies"], [target, self.c])   # no duplicate
        self.assertEqual(self.event_fields(), {
            "type": "review-settled", "item": a, "action": "accept", "by": "cli",
            "groomVerdict": "merge", "groomApplied": True, "agreed": True, "mergedInto": target})

    def test_a_target_that_depended_on_the_merged_item_does_not_depend_on_itself(self):
        target = self.add("Export every report")
        a = self.merge_card(target)
        self.depend(target, [self.b, a])
        self.review(a, "accept")
        self.assertEqual(self.item(target)["dependencies"], [self.b])

    def test_a_target_no_longer_open_is_refused(self):
        for status in ("discarded", "shipped"):
            with self.subTest(status=status):
                target = self.add("Export every report")
                a = self.merge_card(target)
                self.close(target, status)              # after the groom
                self.refused(a, "accept", f"{a}: {target} is no longer open: send this item "
                                          "back to be groomed again, or remove it")
        target = self.add("Export every report")
        a = self.merge_card(target)
        data = self.data()
        core.remove_item(data, target)
        core.save(self.path, data)
        self.refused(a, "accept", f"{target} is no longer open: send this item back to be "
                                  "groomed again, or remove it")

    def test_a_merge_into_itself_or_into_nothing_is_refused(self):
        a = self.merge_card(self.b)
        data = self.data()
        obj = core.get_item(data, a)["factory"]
        obj["groom"]["pending"]["duplicateOf"] = a
        core.set_factory(data, a, obj)
        core.save(self.path, data)
        self.refused(a, "accept", f"{a}: the groom named the item itself as its duplicate; "
                                  "send it back or remove it")
        for damaged in (None, 7, "twelve"):
            with self.subTest(duplicateOf=damaged):
                b = self.merge_card(self.b)
                data = self.data()
                obj = core.get_item(data, b)["factory"]
                obj["groom"]["pending"]["duplicateOf"] = damaged
                core.set_factory(data, b, obj)
                core.save(self.path, data)
                self.refused(b, "accept", f"{b}: the groom record is damaged (duplicateOf is "
                                          "not an item id); send it back or remove it")

    def test_a_merge_takes_no_route_and_needs_its_groom(self):
        a = self.merge_card(self.b)
        self.refused(a, "accept", f"{a}: a route does not apply to a merge verdict",
                     route="hands-off")
        self.refused(a, "accept", f"{a}: without its groom changes a merge verdict leaves "
                                  "nothing to accept", groom=False)

    def test_a_merge_core_refuses_writes_nothing_and_says_why(self):
        # The target depends on an item that depends on the merged one: the
        # dependency moved to the target would make a cycle, which core refuses.
        x = self.add("Prepare the export")
        target = self.add("Export every report", deps=[x])
        a = self.merge_card(target)
        self.depend(x, [a])
        self.refused(a, "accept", f"{a}: the merge cannot be carried out (cannot edit item:")
        self.refused(a, "accept", "dependency cycle involving")
        self.refused(a, "accept", "send it back or remove it")

    def test_the_target_in_the_factory_is_not_marked_changed_by_its_notes_line(self):
        # Notes are not in the groom's hashes: the target's card stays as it was.
        target = self.waiting(name="Export every report")
        a = self.merge_card(target)
        self.assertIsNone(intake.stale(self.item(target), self.cfg, self.data(), self.root, NOW))
        self.review(a, "accept")
        self.assertIsNone(intake.stale(self.item(target), self.cfg, self.data(), self.root, NOW))

    def test_a_merge_saves_once_under_the_callers_lock(self):
        a = self.merge_card(self.b)
        saves, real = [], core.save

        def save(path, data):
            saves.append(fcntl_held(Path(path).parent))
            real(path, data)

        with core.write_lock(self.path), \
                mock.patch.object(intake.core, "write_lock") as lock, \
                mock.patch.object(intake.core, "save", save):
            intake.review(self.path, a, "accept", NOW, "cli")
        lock.assert_not_called()
        self.assertEqual(saves, [True])


    # ------------------------------------------- the fix wave: doors (I-1) ----

    def with_pr(self, item_id):
        data = self.data()
        obj = dict(core.get_item(data, item_id)["factory"], pr=dict(PR, branch="factory/BL-003-x"))
        core.set_factory(data, item_id, obj)
        core.save(self.path, data)

    def door_of(self, item_id):
        return triage.item_door(self.item(item_id), self.cfg)

    def test_a_split_carries_a_word_door_to_every_part(self):
        a = self.split_card(description="Needs a database change for the exports.")
        self.assertEqual(self.door_of(a)["name"], "schema")
        result = self.review(a, "accept")
        for part_id in result["split"]:
            self.assertEqual(self.door_of(part_id)["name"], "schema")
            self.assertEqual(self.item(part_id)["notes"],
                             f"Split from {a} by the factory's groom on {ACCEPT_DAY}. It carries "
                             f"{a}'s one-way door \"schema\" (database).")
        self.assertEqual(self.event_fields()["door"], "schema")

    def test_a_split_carries_a_path_door_by_a_word_of_that_door(self):
        a = self.split_card(paths=("db/migrations/001_exports.sql",))
        self.assertEqual(self.door_of(a), {"name": "schema",
                                           "matched": "path db/migrations/001_exports.sql"})
        result = self.review(a, "accept")
        for part_id in result["split"]:
            self.assertEqual(self.door_of(part_id)["name"], "schema")
            self.assertTrue(self.item(part_id)["notes"].endswith(
                f"It carries {a}'s one-way door \"schema\" (schema)."))

    def test_a_split_carries_a_recorded_door(self):
        door = {"name": "money", "matched": "word \"invoice\" in the description"}
        a = self.split_card(triage=triage_record(door=door))
        self.assertIsNone(self.door_of(a))              # only the triage record holds it
        result = self.review(a, "accept")
        for part_id in result["split"]:
            self.assertEqual(self.door_of(part_id)["name"], "money")
            self.assertIn(f"It carries {a}'s one-way door \"money\" (invoice).",
                          self.item(part_id)["notes"])
        self.assertEqual(self.event_fields()["door"], "money")

    def test_a_path_only_door_is_named_with_its_path_a_stated_limit(self):
        self.cfg["oneWayDoors"] = [{"name": "generated", "words": [], "paths": ["gen/**"]}]
        store.save_config(self.path, self.cfg)
        a = self.split_card(paths=("gen/exports.py",))
        self.assertEqual(self.door_of(a)["name"], "generated")
        result = self.review(a, "accept")
        for part_id in result["split"]:
            self.assertTrue(self.item(part_id)["notes"].endswith(
                f"It carries {a}'s one-way door \"generated\", found by path (gen/exports.py): "
                "the door check looks for it again in this item's own brief and finished diff."))
            self.assertIsNone(self.door_of(part_id))   # found again from its own files only
        self.assertEqual(self.event_fields()["door"], "generated")

    def test_a_split_with_no_door_writes_no_door_sentence(self):
        result = self.review(self.split_card(), "accept")
        self.assertNotIn("one-way door", self.item(result["split"][0])["notes"])
        self.assertNotIn("door", self.event_fields())

    def test_a_merge_gives_its_target_the_merged_items_door(self):
        cases = (
            ({"description": "Needs a database change for the exports."}, "schema",
             "(database)."),
            ({"paths": ("db/migrations/001_exports.sql",)}, "schema", "(schema)."),
            ({"triage": triage_record(door={"name": "money",
                                            "matched": "word \"invoice\" in the notes"})},
             "money", "(invoice)."))
        for extra, name, tail in cases:
            with self.subTest(door=name, extra=extra):
                target = self.add("Export every report")
                self.assertIsNone(self.door_of(target))
                a = self.merge_card(target, **extra)
                self.review(a, "accept")
                self.assertEqual(self.door_of(target)["name"], name)
                self.assertEqual(self.item(target)["notes"],
                                 f"Also covers {a} (Export the report), merged into it on "
                                 f"{ACCEPT_DAY}. It carries {a}'s one-way door \"{name}\" {tail}")
                self.assertEqual(self.settled()[0]["door"], name)
        self.cfg["oneWayDoors"] = [{"name": "generated", "words": [], "paths": ["gen/**"]}]
        store.save_config(self.path, self.cfg)
        target = self.add("Export every report")
        a = self.merge_card(target, paths=("gen/exports.py",))
        self.review(a, "accept")
        self.assertIn("found by path (gen/exports.py)", self.item(target)["notes"])

    def test_the_status_shows_the_door_a_split_or_merge_card_carries(self):
        a = self.split_card(description="Needs a database change for the exports.")
        m = self.merge_card(self.b, paths=("db/migrations/001_exports.sql",))
        plain = self.split_card()
        entries = {e["id"]: e for e in factory.status(self.path, NOW)["board"]["decide"]}
        self.assertEqual(entries[a]["oneClickDoor"]["name"], "schema")
        self.assertEqual(entries[m]["oneClickDoor"]["name"], "schema")
        self.assertNotIn("oneClickDoor", entries[plain])
        self.assertIs(entries[a]["oneClickDoorCarried"], True)
        self.assertNotIn("oneClickDoorNote", entries[a])

    # ------------------------- the second fix wave: a door that cannot be carried ----

    def set_doors(self, door_list):
        self.cfg["oneWayDoors"] = door_list
        store.save_config(self.path, self.cfg)

    def gone_door(self, item_id, name, merge=False, clear=True, why=None):
        """The refusal for a recorded door the config no longer has."""
        why = why or "which is no longer in the factory's config"
        cannot = "the item it merges into cannot carry it" if merge else "its parts cannot carry it"
        fix = ("give the door a word or a path in the config" if "no word or path" in why
               else "put the door back in the config")
        clearing = ", or clear it (factory clear-door)" if clear else ""
        return (f'{item_id} carries the one-way door "{name}", {why}, so {cannot}: {fix}'
                f"{clearing}, then accept again; or send it back or remove it")

    def refused_untouched(self, item_id, message):
        """A refusal that leaves the backlog and the whole event log as they were."""
        log = events.recent(self.path, 200)
        self.refused(item_id, "accept", message)
        self.assertEqual(events.recent(self.path, 200), log)

    def test_a_recorded_door_no_longer_in_the_config_refuses_the_split_and_the_merge(self):
        door = {"name": "ledger", "matched": 'word "journal" in the description'}
        a = self.split_card(triage=triage_record(door=door))
        self.refused_untouched(a, self.gone_door(a, "ledger"))
        target = self.add("Export every report")
        m = self.merge_card(target, triage=triage_record(door=door))
        self.refused_untouched(m, self.gone_door(m, "ledger", merge=True))
        self.assertEqual(self.item(target)["notes"], "")

    def test_a_door_the_config_gives_no_word_or_path_refuses(self):
        self.set_doors([{"name": "money", "words": [], "paths": []}])
        door = {"name": "money", "matched": 'word "invoice" in the description'}
        a = self.split_card(triage=triage_record(door=door))
        self.refused_untouched(a, self.gone_door(
            a, "money", why="which the factory's config gives no word or path"))

    def test_a_stale_recorded_door_refuses_even_when_todays_door_would_be_carried(self):
        self.set_doors([{"name": "accounting", "words": ["ledger entry"], "paths": []}])
        door = {"name": "ledger", "matched": 'word "journal" in the description'}
        a = self.split_card(description="Post a ledger entry for each export.",
                            triage=triage_record(door=door))
        self.assertEqual(self.door_of(a)["name"], "accounting")
        # clear-door refuses while the door check finds a door: the sentence does not offer it.
        self.refused_untouched(a, self.gone_door(a, "ledger", clear=False))

    def test_every_word_of_the_door_is_tried_not_only_the_first(self):
        self.set_doors([{"name": "ledger", "words": ["--", "journal"], "paths": ["led/**"]}])
        a = self.split_card(triage=triage_record(door={"name": "ledger",
                                                       "matched": "path led/x.py"}))
        result = self.review(a, "accept")
        for part_id in result["split"]:
            self.assertEqual(self.door_of(part_id)["name"], "ledger")
            self.assertTrue(self.item(part_id)["notes"].endswith(
                f"It carries {a}'s one-way door \"ledger\" (journal)."))

    def test_a_recorded_door_and_todays_door_are_both_carried(self):
        recorded = {"name": "money", "matched": 'word "invoice" in the notes'}
        a = self.split_card(description="Needs a database change for the exports.",
                            triage=triage_record(door=recorded))
        self.assertEqual(self.door_of(a)["name"], "schema")
        result = self.review(a, "accept")
        both = (f"It carries {a}'s one-way door \"money\" (invoice). "
                f"It carries {a}'s one-way door \"schema\" (database).")
        active = {d["name"]: d for d in doors.active(self.cfg)}
        for part_id in result["split"]:
            row = self.item(part_id)
            self.assertTrue(row["notes"].endswith(both))
            for name in ("money", "schema"):
                self.assertEqual(doors.match(row, [], [active[name]])["name"], name)
        self.assertEqual(self.event_fields()["door"], "money")    # the recorded one first
        target = self.add("Export every report")
        m = self.merge_card(target, description="Needs a database change for the exports.",
                            triage=triage_record(door=recorded))
        self.review(m, "accept")
        self.assertTrue(self.item(target)["notes"].endswith(both.replace(a, m)))

    def test_a_door_matched_by_a_word_the_config_no_longer_has_is_carried_by_a_word_it_has(self):
        self.set_doors([{"name": "money", "words": ["billing"], "paths": []}])
        a = self.split_card(triage=triage_record(door={"name": "money",
                                                       "matched": 'word "invoice" in the name'}))
        result = self.review(a, "accept")
        self.assertTrue(self.item(result["split"][0])["notes"].endswith(
            f"It carries {a}'s one-way door \"money\" (billing)."))

    def test_the_word_named_is_a_word_of_the_door_not_junk_the_name_carries(self):
        a = self.split_card(triage=triage_record(door={
            "name": "agent-settings", "matched": 'word "' + "Z" * 400 + '" in the notes'}))
        result = self.review(a, "accept")
        self.assertTrue(self.item(result["split"][0])["notes"].endswith(
            f"It carries {a}'s one-way door \"agent-settings\" (claude.md)."))   # its first word

    def test_in_edit_a_recorded_agent_settings_door_is_carried_by_a_word_the_door_kept(self):
        # stages.build.instructions "edit" takes claude.md out of the built-in
        # door's words. A door triage recorded from that word is still a door
        # (nothing takes a door away), so a split carries it under a word the
        # door has today: its first, hook.
        self.cfg["stages"]["build"]["instructions"] = "edit"
        store.save_config(self.path, self.cfg)
        a = self.split_card(triage=triage_record(door={
            "name": "agent-settings", "matched": 'word "claude.md" in the name'}))
        result = self.review(a, "accept")
        for part in result["split"]:
            row = self.item(part)
            self.assertTrue(row["notes"].endswith(
                f"It carries {a}'s one-way door \"agent-settings\" (hook)."))
            self.assertEqual(triage.item_door(row, self.cfg)["name"], "agent-settings")

    def test_found_by_path_only_for_a_door_with_paths_and_no_usable_word(self):
        self.set_doors([{"name": "generated", "words": ["--"], "paths": ["gen/**"]}])
        a = self.split_card(triage=triage_record(door={"name": "generated",
                                                       "matched": 'word "gen" in the notes'}))
        result = self.review(a, "accept")
        self.assertTrue(self.item(result["split"][0])["notes"].endswith(
            f"It carries {a}'s one-way door \"generated\", found by path (gen/**): the door check "
            "looks for it again in this item's own brief and finished diff."))

    def test_the_status_says_when_a_cards_door_cannot_be_carried(self):
        door = {"name": "ledger", "matched": 'word "journal" in the description'}
        a = self.split_card(triage=triage_record(door=door))
        m = self.merge_card(self.b, triage=triage_record(door=door))
        entries = {e["id"]: e for e in factory.status(self.path, NOW)["board"]["decide"]}
        self.assertEqual(entries[a]["oneClickDoor"], door)
        self.assertIs(entries[a]["oneClickDoorCarried"], False)
        self.assertEqual(entries[a]["oneClickDoorNote"], self.gone_door(a, "ledger"))
        self.assertEqual(entries[m]["oneClickDoorNote"], self.gone_door(m, "ledger", merge=True))

    def test_the_event_names_the_door_on_one_bounded_line(self):
        self.set_doors([{"name": "money\nsecond", "words": ["invoice"], "paths": []}])
        name = "money\nsecond"
        a = self.split_card(triage=triage_record(door={"name": name,
                                                       "matched": 'word "invoice" in the name'}))
        self.review(a, "accept")
        self.assertEqual(self.event_fields()["door"], "money second")

    def test_a_flag_carried_onto_a_target_is_not_cleared_by_its_earlier_review(self):
        target = self.merge_target_at_merge()
        data = self.data()
        obj = core.get_item(data, target)["factory"]
        rating = {"level": "low", "why": "A page would read oddly."}
        core.set_factory(data, target, dict(obj, reviewed=dict(
            obj["reviewed"], risk=dict(rating, cleared=True))))
        core.save(self.path, data)
        self.review(self.merge_card(target, description="Needs a database change."), "accept")
        self.assertEqual(self.item(target)["factory"]["reviewed"]["risk"], rating)
        self.assertEqual(merge.gates(self.item(target), merge_fixtures.config(upTo="medium")),
                         ["risk"])

    def test_by_risk_an_accept_does_not_say_who_merges_it(self):
        cfg = store.load_config(self.path)
        for up_to, said, words in (("kinds", None, "route operator-merges"),
                                   ("medium", True, "merged by its risk")):
            cfg["merge"]["upTo"] = up_to
            store.save_config(self.path, cfg)
            a = self.waiting(name="By " + up_to, triage=triage_record("operator-merges"))
            done = self.review(a, "accept")
            self.assertEqual(done.get("byRisk"), said)
            self.assertIn(words, done["summary"])
        a = self.waiting(name="Mine", triage=triage_record("hands-off"))
        self.assertIn("route operator-merges",
                      self.review(a, "accept", route="operator-merges")["summary"])

    def test_a_crafted_matched_text_is_read_in_bounded_time(self):
        matched = 'word "' + '"' * 200000
        self.assertIsNone(intake._matched_word(matched))
        self.assertEqual(intake._matched_word('word "say "hi"" in the description'), 'say "hi"')
        self.assertEqual(intake._matched_word('word "invoice"'), "invoice")
        self.assertIsNone(intake._matched_word("path a/b.py"))

    # --------------------- a merge's door reaches its target's gate (Minor 1) ----

    def merge_target_at_merge(self, triage_rec=None):
        f = merge_fixtures
        rec = f.triage_record() if triage_rec is None else triage_rec
        target = self.add("Export every report", stage="merge", triage=rec,
                          build=f.build_record(f.C1, f.C2), verify=f.verify_record(f.C2),
                          reviewed=f.reviewed_record(f.C2), pr=f.open_pr())
        return target

    def test_a_door_carried_into_a_target_at_merge_makes_its_pull_request_the_operators(self):
        cfg = merge_fixtures.config()
        target = self.merge_target_at_merge()
        self.assertEqual(merge.gates(self.item(target), cfg), [])
        before = self.item(target)["factory"]
        a = self.merge_card(target, description="Needs a database change for the exports.")
        self.review(a, "accept")
        after = self.item(target)["factory"]
        self.assertEqual(after["triage"]["door"], {
            "name": "schema",
            "matched": f'carried from {a} by a merge: word "database" in the description'})
        self.assertEqual({k: v for k, v in after.items() if k != "triage"},
                         {k: v for k, v in before.items() if k != "triage"})
        self.assertEqual({k: v for k, v in after["triage"].items() if k != "door"},
                         {k: v for k, v in before["triage"].items() if k != "door"})
        self.assertEqual(merge.gates(self.item(target), cfg), ["door"])
        # What the merge step decides on its next view of the pull request.
        seen = merge_fixtures.seen()
        decided = merge.decide(self.item(target), cfg, seen, merge_fixtures.NOW)
        self.assertEqual(decided["do"], "note")
        self.assertEqual((decided["pr"]["who"], decided["pr"]["why"]), ("operator", ["door"]))

    def test_a_target_keeps_its_own_door_and_one_with_no_triage_record_gets_the_notes_only(self):
        own = {"name": "money", "matched": 'word "invoice" in the name'}
        target = self.merge_target_at_merge(merge_fixtures.triage_record(door=own))
        a = self.merge_card(target, description="Needs a database change for the exports.")
        self.review(a, "accept")
        self.assertEqual(self.item(target)["factory"]["triage"]["door"], own)
        bare = self.add("Export the other report", stage="groom")
        before = self.item(bare)["factory"]
        b = self.merge_card(bare, description="Needs a database change for the exports.")
        self.review(b, "accept")
        self.assertEqual(self.item(bare)["factory"], before)
        self.assertIn("one-way door \"schema\"", self.item(bare)["notes"])

    # -------------------------------- what stays on GitHub (I-2) ----

    def test_an_accept_that_leaves_names_what_stays_on_github(self):
        retire = self.waiting(verdict="retire", triage=None, reasons=("groom-retire",), paths=(),
                              pending={"notes": NOTE_LINE, "status": "discarded"})
        split = self.split_card()
        merged = self.merge_card(self.b)
        words = ("Its pull request #3 (https://github.com/o/r/pull/3) from factory/BL-003-x "
                 "stays open on GitHub: merge or close it there")
        for item_id, line in ((retire, f"factory: {retire} accepted, discarded, left the factory"),
                              (split, None), (merged, f"factory: {merged} merged into {self.b}")):
            with self.subTest(item=item_id):
                self.with_pr(item_id)
                result = self.review(item_id, "accept")
                self.assertEqual(result["left"], words)
                if line:
                    self.assertEqual(result["line"], line)      # the first line is unchanged
                left = [e for e in events.recent(self.path, 50)
                        if e["type"] == "pr-left" and e["item"] == item_id]
                self.assertEqual([(e["number"], e["closed"]) for e in left], [(3, False)])
        self.assertNotIn("left", self.review(self.split_card(), "accept"))

    # ----------------------------------------------------- minor findings ----

    def test_old_send_backs_and_removes_are_skipped_new_ones_are_marked(self):
        a, b = self.split_card(), self.merge_card(self.b)
        self.review(a, "send-back", note="Keep it whole.")
        self.review(b, "remove")
        for event in self.settled():
            self.assertIs(event["oneClick"], True)
        self.assertEqual(intake.shares(self.settled())["groom"], {"agreed": 0, "total": 2})
        old = [dict(e) for e in self.settled()]
        for event in old:
            del event["oneClick"]               # as written before one-click: skipped
        self.assertEqual(intake.shares(old)["groom"], {"agreed": 0, "total": 0})
        c = self.split_card()
        self.review(c, "accept")
        self.assertNotIn("oneClick", self.settled()[0])

    def test_a_pending_original_gives_new_parts(self):
        a = self.split_card()
        data = self.data()
        core.edit_item(data, a, status="pending")
        core.save(self.path, data)
        result = self.review(a, "accept")
        self.assertEqual([self.item(p)["status"] for p in result["split"]], ["new", "new"])

    def test_closed_dependents_are_re_pointed_too(self):
        a = self.split_card()
        shipped = self.add("Report on the exports", deps=[a], status="shipped")
        gone = self.add("Archive the exports", deps=[a], status="discarded")
        result = self.review(a, "accept")
        for item_id in (shipped, gone):
            self.assertEqual(self.item(item_id)["dependencies"], result["split"])
        m = self.merge_card(self.b)
        late = self.add("Mail the exports", deps=[m], status="shipped")
        self.review(m, "accept")
        self.assertEqual(self.item(late)["dependencies"], [self.b])

    def test_a_merges_notes_are_one_line(self):
        target = self.add("Export every report")
        a = self.merge_card(target, name="Export the\nreport")
        data = self.data()
        obj = core.get_item(data, a)["factory"]
        obj["groom"]["summary"] = "Same work\nas the other."
        core.set_factory(data, a, obj)
        core.save(self.path, data)
        self.review(a, "accept")
        self.assertEqual(self.item(target)["notes"],
                         f"Also covers {a} (Export the report), merged into it on {ACCEPT_DAY}.")
        self.assertEqual(self.item(a)["notes"].splitlines()[-1],
                         f"Merged into {target} by the factory's groom on {ACCEPT_DAY}: "
                         "Same work as the other.")

    def test_a_part_left_empty_by_without_brief_is_refused_and_names_are_stripped(self):
        a = self.split_card(parts=[{"name": "One", "description": PLANTED},
                                   {"name": "Two", "description": "Second."}])
        self.refused(a, "accept", f"{a}: the groom's parts cannot be used (parts[0]: its "
                                  "description is empty without the factory brief); send it "
                                  "back or remove it")
        b = self.split_card(parts=[{"name": "  Spaced name  ", "description": "First."},
                                   {"name": "Two", "description": "Second."}])
        result = self.review(b, "accept")
        self.assertEqual(self.item(result["split"][0])["name"], "Spaced name")

    def test_a_groom_record_with_no_basis_is_refused_with_its_own_sentence(self):
        a = self.split_card()
        data = self.data()
        obj = core.get_item(data, a)["factory"]
        del obj["groom"]["basis"]
        core.set_factory(data, a, obj)
        core.save(self.path, data)
        self.refused(a, "accept", f"{a}: the groom record has no basis: send the item back to "
                                  "be groomed again")

BLOCKED = {"at": "2026-12-12T10:00:00Z", "run": "r-build", "outcome": "blocked",
           "model": "opus", "blocked": {"question": "Which export library?",
                                        "tried": "Read the code; both are used."}}
ALL_TWOS = {k: 2 for k in SCORES}


class CardWordsTest(Review):
    """What a card says of Accept is what Accept does: each card is built as
    the status builds it, and then accepted."""

    def card(self, item_id):
        for entries in factory.status(self.path, NOW)["board"].values():
            for entry in entries:
                if entry["id"] == item_id:
                    return entry.get("ask")

    def test_the_status_sends_a_card_only_where_a_review_waits(self):
        a = self.waiting()
        b = self.waiting(stage="questions")
        self.assertEqual(self.card(a)["headline"],
                         "The factory suggests changes to this item and has not made them")
        self.assertIsNone(self.card(b))

    def test_accepting_makes_the_changes_and_sends_it_on(self):
        for reasons in (("groom-report", "triage-report"), ("groom-pending",)):
            with self.subTest(reasons=reasons):
                a = self.waiting(verdict="revise", reasons=reasons,
                                 pending={"changes": {"name": "Export it as CSV"}})
                self.assertEqual(self.card(a)["accept"],
                                 f"The changes below are made to {a}, and it goes on to be built "
                                 "the way you choose.")
                self.review(a, "accept", route="operator-merges")
                self.assertEqual(self.item(a)["name"], "Export it as CSV")
                self.assertEqual(self.item(a)["factory"]["stage"], "build")

    def test_accepting_one_the_factory_would_not_build_yet_builds_it_anyway(self):
        for reason in ("triage-report", "triage-not-evaluated", "triage-send-back",
                       "triage-sent-back-again"):
            with self.subTest(reason=reason):
                a = self.waiting(reasons=(reason,), pending={}, applied=True)
                self.assertTrue(self.card(a)["accept"].startswith(f"{a} goes on to be built"))
                self.review(a, "accept", route="operator-merges")
                self.assertEqual(self.item(a)["factory"]["stage"], "build")

    def test_accepting_a_retire_or_a_done_closes_it(self):
        a = self.waiting(verdict="retire", reasons=("groom-retire",), triage=None,
                         pending={"notes": NOTE_LINE, "status": "discarded"})
        self.assertEqual(self.card(a)["accept"], f"{a} is closed. Nothing is built.")
        self.review(a, "accept")
        self.assertEqual(self.item(a)["status"], "discarded")
        b = self.waiting(verdict="done", reasons=("groom-done",), triage=None,
                         pending={"notes": NOTE_LINE, "status": "shipped", "commit": "a" * 40})
        self.assertEqual(self.card(b)["accept"],
                         f"{b} is closed as already done. Nothing is built.")
        self.review(b, "accept")
        self.assertEqual(self.item(b)["status"], "shipped")

    def one_click(self, verdict, pending, **kw):
        return self.waiting(**dict({"verdict": verdict, "triage": None, "paths": (),
                                    "reasons": (f"groom-{verdict}",), "pending": pending}, **kw))

    def test_accepting_a_split_or_a_repeat_does_what_its_card_says(self):
        a = self.one_click("split", {"parts": copy.deepcopy(PARTS)}, priority="high",
                           deps=[self.b], description="Needs a database change.")
        said = self.card(a)
        self.assertEqual(said["accept"],
                         f"{a} is closed and {len(PARTS)} new items take its place, with its "
                         "priority and what it depends on.")
        self.assertIn("Each new item carries a note of that flag.", said["notes"][0])
        new = self.review(a, "accept")["split"]
        self.assertEqual((len(new), self.item(a)["status"]), (len(PARTS), "discarded"))
        for part in new:
            self.assertEqual((self.item(part)["priority"], self.item(part)["dependencies"]),
                             ("high", [self.b]))
            self.assertIn("one-way door", self.item(part)["notes"])
        m = self.one_click("merge", {"duplicateOf": self.c})
        d = self.add("Mail the export", deps=[m])
        self.assertEqual(self.card(m)["accept"],
                         f"{m} is closed and noted on {self.c}. Items that depend on {m} will "
                         f"depend on {self.c}.")
        self.review(m, "accept")
        self.assertEqual((self.item(m)["status"], self.item(d)["dependencies"]),
                         ("discarded", [self.c]))
        self.assertIn(f"Also covers {m}", self.item(self.c)["notes"])

    def test_a_repeat_is_offered_only_where_its_target_is_open(self):
        self.assertEqual(asks.OPEN_STATUSES, intake.OPEN_STATUSES)
        gone, done, still = self.add("Gone"), self.add("Done"), self.add("Still open")
        merges = [self.one_click("merge", {"duplicateOf": t}) for t in (gone, done, still)]
        data = self.data()
        data["items"] = [i for i in data["items"] if i["id"] != gone]
        core.save(self.path, data)
        self.close(done, "shipped")
        way = " Send this item back to be looked at again, or remove it."
        for item_id, note in ((merges[0], f"{gone} is not in the backlog."),
                              (merges[1], f"{done} Done is shipped: it is no longer open.")):
            said = self.card(item_id)
            self.assertEqual((said["offerAccept"], said["accept"], said["target"]),
                             (False, None, None))
            self.assertEqual(said["notes"][-1], note + way)
            with self.assertRaises(core.BacklogError):
                self.review(item_id, "accept")
        said = self.card(merges[2])
        self.assertEqual((said["offerAccept"], said["target"]),
                         (True, f"Merges into {still} Still open (new)."))
        self.review(merges[2], "accept")
        self.assertEqual(self.item(merges[2])["status"], "discarded")

    def test_a_card_that_offers_no_accept_is_refused_when_accepted(self):
        door = {"name": "ledger", "matched": 'word "journal" in the description'}
        stale = self.one_click("split", {"parts": copy.deepcopy(PARTS)})
        rewrite = self.waiting(verdict="revise", reasons=("groom-pending",),
                               pending={"changes": {"description": "Another text."}})
        data = self.data()
        for item_id in (stale, rewrite):
            core.edit_item(data, item_id, description="Changed by hand.")
        core.save(self.path, data)
        rows = [stale, rewrite, self.waiting(reasons=("too-many-questions",)),
                self.waiting(reasons=("build-blocked",)),
                self.one_click("split", {"parts": PARTS[:1]}),
                self.one_click("merge", {}),
                self.one_click("split", {"parts": copy.deepcopy(PARTS)},
                               triage=triage_record(door=door)),
                self.waiting(triage=None, reasons=("groom-report",))]
        # A rewrite with no record of what the groom read.
        bare = self.waiting(verdict="revise", reasons=("groom-pending",),
                            pending={"changes": {"name": "Another name"}})
        data = self.data()
        del core.get_item(data, bare)["factory"]["groom"]["basis"]
        core.save(self.path, data)
        rows.append(bare)
        # Closed by hand while its card waited: every action but remove is refused.
        retired = self.waiting(verdict="retire", reasons=("groom-retire",), triage=None,
                               pending={"notes": NOTE_LINE, "status": "discarded"})
        shipped = self.waiting(verdict="revise", reasons=("groom-pending",),
                               pending={"changes": {"name": "Export it as CSV"}})
        data = self.data()
        core.edit_item(data, retired, status="discarded")
        core.edit_item(data, shipped, status="shipped")
        core.save(self.path, data)
        for item_id, status in ((retired, "discarded"), (shipped, "shipped")):
            self.assertEqual(self.card(item_id)["notes"][-1],
                             f"{item_id} is already marked {status} in the backlog, so there is "
                             "nothing to accept. Remove it.")
        rows += [retired, shipped]
        for item_id in rows:
            with self.subTest(reasons=self.item(item_id)["factory"]["review"]["reasons"]):
                said = self.card(item_id)
                self.assertIsNone(said["accept"])
                self.assertTrue(said["notes"])
                self.assertIs(said["offerAccept"], item_id in (rewrite, bare))
                self.assertIs(said["removeOnly"], item_id in (retired, shipped))
                with self.assertRaises(core.BacklogError):
                    self.review(item_id, "accept")
                # No button: the server refuses it without the changes too. A split
                # or a repeat takes no route, as the page sends none.
                if not said["offerAccept"]:
                    verdict = self.item(item_id)["factory"]["groom"]["verdict"]
                    route = {} if verdict in intake.ONE_CLICK else {"route": "operator-merges"}
                    with self.assertRaises(core.BacklogError):
                        self.review(item_id, "accept", groom=False, **route)
        # The ones with a button: accepted without the suggested changes.
        self.review(rewrite, "accept", groom=False, route="operator-merges")
        self.assertEqual(self.item(rewrite)["description"], "Changed by hand.")
        self.review(bare, "accept", groom=False, route="operator-merges")
        self.assertEqual(self.item(bare)["factory"]["stage"], "build")
        # A closed item: Remove only.
        for item_id in (retired, shipped):
            with self.assertRaises(core.BacklogError):
                self.review(item_id, "send-back", note="Look again.")
            self.review(item_id, "remove")
            self.assertIsNone(self.item(item_id).get("factory"))

    def test_the_shape_of_a_part_is_the_one_accept_asks_for(self):
        self.assertEqual((asks.PARTS_MIN, asks.PARTS_MAX), (stages.PARTS_MIN, stages.PARTS_MAX))
        self.assertEqual(asks.PART_TEXTS, {"name": stages.NAME_MAX,
                                           "description": stages.PART_DESCRIPTION_MAX})
        part = {"name": "A", "description": "b"}
        for parts in (None, "x", [], [part], [part] * 2, [part] * 5, [part] * 6, [part, None],
                      [part, {"name": "A"}], [part, dict(part, more="x")],
                      [part, dict(part, name=" ")], [part, dict(part, name="a\nb")],
                      [part, dict(part, name=5)], [part, dict(part, name="n" * 200)],
                      [part, dict(part, name="n" * 201)],
                      [part, dict(part, description="d" * 2000)],
                      [part, dict(part, description="d" * 2001)]):
            with self.subTest(parts=repr(parts)[:60]):
                self.assertEqual(asks._usable_parts(parts), not stages._parts_problems(parts))


class ExecutionAcceptTest(Review):
    def set_records(self, item_id, **records):
        data = self.data()
        obj = dict(core.get_item(data, item_id)["factory"], **records)
        core.set_factory(data, item_id, {k: v for k, v in obj.items() if v is not None})
        core.save(self.path, data)

    def test_a_build_blocked_card_is_refused(self):
        a = self.waiting(reasons=("build-blocked",), pending={})
        self.set_records(a, build=BLOCKED)
        message = f"{a}: the build stopped on a question: send it back with a note, or remove it"
        self.refused(a, "accept", message)
        self.refused(a, "accept", message, groom=False)
        self.refused(a, "accept", message, route="operator-merges")
        self.review(a, "send-back", note="Use the csv module.")
        obj = self.item(a)["factory"]
        self.assertEqual((obj["stage"], obj["concern"]), ("groom", "Use the csv module."))

    def test_without_the_groom_changes_hands_off_becomes_operator_merges(self):
        stage_of = {"hands-off": "build", "operator-merges": "build",
                    "needs-decisions": "questions"}
        for route in core.ROUTES:
            for groom in (True, False):
                with self.subTest(route=route, groom=groom):
                    a = self.waiting(triage=triage_record(route=route))
                    result = self.review(a, "accept", groom=groom)
                    want = "operator-merges" if route == "hands-off" and not groom else route
                    obj = self.item(a)["factory"]
                    self.assertEqual((result["route"], obj["triage"]["route"], obj["stage"]),
                                     (want, want, stage_of[route]))
        # A route the operator names is lowered the same way.
        a = self.waiting(triage=triage_record(route="operator-merges"))
        result = self.review(a, "accept", groom=False, route="hands-off")
        self.assertEqual(result["route"], "operator-merges")
        # and the line says so, since the operator asked for hands-off.
        self.assertEqual(result["line"], f"factory: {a} accepted, route operator-merges, now at "
                                         "build (hands-off was lowered: the groom changes were "
                                         "not applied)")
        a = self.waiting(triage=triage_record(route="hands-off"))
        self.assertEqual(self.review(a, "accept", groom=False)["line"],
                         f"factory: {a} accepted, route operator-merges, now at build")
        # With nothing waiting in the groom record, nothing is left unapplied.
        a = self.waiting(triage=triage_record(route="hands-off"), pending={})
        self.assertEqual(self.review(a, "accept", groom=False)["route"], "hands-off")


class ClearDoorTest(Review):
    DOOR = {"name": "money", "matched": 'word "invoice" in the name'}

    def door_item(self, name="Export the invoice report", stage="build", **triage):
        a = self.waiting(name=name, stage=stage, triage=triage_record(
            **dict({"door": dict(self.DOOR), "scores": dict(ALL_TWOS)}, **triage)))
        return a

    def rename(self, item_id, name="Export the weekly report"):
        data = self.data()
        core.edit_item(data, item_id, name=name)
        core.save(self.path, data)

    def set_records(self, item_id, **records):
        data = self.data()
        obj = dict(core.get_item(data, item_id)["factory"], **records)
        core.set_factory(data, item_id, obj)
        core.save(self.path, data)

    def clear(self, item_id, cfg=None, since=None):
        """The callers' two steps: the facts with no lock held, then the
        write lock once around clear_door."""
        facts = intake.door_facts(self.path, item_id, cfg or self.cfg, since=since)
        with core.write_lock(self.path):
            return intake.clear_door(self.path, item_id, cfg or self.cfg, NOW, since=since,
                                     facts=facts)

    def refused(self, item_id, message, error=core.BacklogError, **kw):
        before = self.path.read_bytes()
        with self.assertRaises(error) as caught:
            self.clear(item_id, **kw)
        self.assertIn(message, str(caught.exception))
        self.assertEqual(self.path.read_bytes(), before)

    def test_refused_while_the_door_check_still_finds_it(self):
        a = self.door_item()
        self.refused(a, f"{a}: the door check still finds money on this item: change the item "
                        "or the project's oneWayDoors first")
        # Another door found today refuses it too.
        self.rename(a, "Purge the weekly report")
        self.refused(a, "the door check still finds data-deletion on this item")

    def test_cleared_once_the_check_no_longer_finds_it(self):
        a = self.door_item()
        self.rename(a)
        since = self.item(a)["factory"]["stageSince"]
        done = self.clear(a, since=since)
        self.assertEqual(done, {"item": a, "line": f"factory: {a} door cleared",
                                "events": [["door-cleared", {"item": a, "door": "money"}]]})
        obj = self.item(a)["factory"]
        self.assertIsNone(obj["triage"]["door"])
        self.assertEqual((obj["stage"], obj["stageSince"]), ("build", since))
        # The route is what the record decides without the door: hands-off here.
        self.assertEqual(obj["triage"]["route"], "hands-off")

    def test_a_cleared_door_is_not_thereby_hands_off(self):
        # A route the operator confirmed stays; so does one the scores decide.
        for name, triage in (("confirmed", {"confirmedBy": "cli"}),
                             ("narrow 1", {"scores": dict(SCORES)})):
            with self.subTest(case=name):
                a = self.door_item(**triage)
                self.rename(a)
                self.clear(a)
                self.assertEqual(self.item(a)["factory"]["triage"]["route"], "operator-merges")

    SETTINGS = {"name": "agent-settings", "matched": 'word "claude.md" in the name'}
    FOUND = "the door check still finds agent-settings on this item"

    def edit(self, **change):
        """The project's config with stages.build.instructions "edit"."""
        cfg = copy.deepcopy(self.cfg)
        cfg["stages"]["build"]["instructions"] = "edit"
        cfg.update(change)
        return cfg

    def test_a_door_only_the_word_claude_md_gave_is_cleared_once_the_mode_is_edit(self):
        a = self.door_item(name="Note the export rule in CLAUDE.md", door=dict(self.SETTINGS))
        # In notes the word is the built-in door's, so today's check still finds it.
        self.refused(a, f"{a}: {self.FOUND}: change the item or the project's oneWayDoors first")
        since = self.item(a)["factory"]["stageSince"]
        done = self.clear(a, cfg=self.edit(), since=since)
        self.assertEqual(done, {"item": a, "line": f"factory: {a} door cleared",
                                "events": [["door-cleared",
                                            {"item": a, "door": "agent-settings"}]]})
        obj = self.item(a)["factory"]
        self.assertIsNone(obj["triage"]["door"])
        self.assertEqual((obj["stage"], obj["stageSince"]), ("build", since))
        self.assertEqual(self.item(a)["name"], "Note the export rule in CLAUDE.md")

    def test_in_edit_a_word_the_door_kept_still_refuses(self):
        a = self.door_item(name="Add a hook and note it in CLAUDE.md", door=dict(self.SETTINGS))
        self.refused(a, f"{a}: {self.FOUND}", cfg=self.edit())

    def test_in_edit_the_projects_own_agent_settings_door_still_refuses(self):
        a = self.door_item(name="Note the export rule in CLAUDE.md", door=dict(self.SETTINGS))
        mine = [{"name": "agent-settings", "words": ["claude.md"], "paths": []}]
        self.refused(a, f"{a}: {self.FOUND}", cfg=self.edit(oneWayDoors=mine))
        # Another door of the project's that names the file refuses under its own name.
        other = [{"name": "house-rules", "words": ["claude.md"], "paths": []}]
        self.refused(a, f"{a}: the door check still finds house-rules on this item",
                     cfg=self.edit(oneWayDoors=other))

    def test_no_recorded_door(self):
        a = self.waiting(stage="build")
        self.refused(a, f"{a} has no recorded door to clear")
        b = self.add("Not in the factory")
        self.refused(b, f"{b} is not in the factory")

    def test_a_triage_record_with_no_door_key_is_a_door_and_is_cleared_the_same_way(self):
        # As the gates read it (Settled 34): no key is a door.
        record = {k: v for k, v in triage_record(scores=dict(ALL_TWOS)).items() if k != "door"}
        a = self.waiting(stage="build", triage=record)
        self.assertIn("door", merge.gates(self.item(a), self.cfg))
        done = self.clear(a)
        self.assertEqual(done["events"], [["door-cleared", {"item": a, "door": "a recorded door"}]])
        triage = self.item(a)["factory"]["triage"]
        self.assertIn("door", triage)
        self.assertIsNone(triage["door"])
        self.assertEqual(triage["route"], "hands-off")
        # With no key and a door found today, it is refused like any other.
        b = self.waiting(stage="build", name="Export the invoice report", triage=dict(record))
        self.refused(b, f"{b}: the door check still finds money on this item")

    def test_a_shipped_or_discarded_item_is_refused(self):
        for status in ("shipped", "discarded"):
            with self.subTest(status=status):
                a = self.door_item()
                self.rename(a)
                self.close(a, status)
                self.refused(a, f"{a} is already {status}")

    def test_a_stale_since_changes_nothing(self):
        a = self.door_item()
        self.rename(a)
        self.refused(a, f"{a} changed since you looked", error=intake.Changed,
                     since="2026-01-01T00:00:00Z")

    def test_it_takes_no_lock_of_its_own(self):
        a = self.door_item()
        self.rename(a)
        with core.write_lock(self.path), \
                mock.patch.object(intake.core, "write_lock") as lock:
            intake.clear_door(self.path, a, self.cfg, NOW)
        lock.assert_not_called()


class ClearBuildDoorTest(ClearDoorTest):
    """clear_door on an item whose build finished: today's door check runs
    over every path the build changed (its base to its head), in a real
    repository."""

    def setUp(self):
        unittest.TestCase.setUp(self)
        self._dir = tempfile.TemporaryDirectory()      # Backlog.tearDown cleans it
        p = git_project(self)
        self.root, self.path = p["root"], p["backlog"]
        self.cfg = store.load_config(self.path)
        self.b = self.add("Archive the data")
        self.c = self.add("Import the data")
        self.base = fixture_git(self.root, "rev-parse", "main").strip()

    def built(self, files, door=None):
        head = plumbed_commit(self.root, self.base, files, message="BL: the build")
        return {"at": "2026-12-12T10:00:00Z", "run": "r-build", "outcome": "built",
                "model": "opus", "base": self.base, "head": head, "door": door}

    def door_doors(self, *names):
        """A config whose doors of `names` match no path and no word."""
        cfg = copy.deepcopy(self.cfg)
        cfg["oneWayDoors"] = [{"name": name, "words": ["zzz-nothing"], "paths": ["zzz/**"]}
                              for name in names]
        return cfg

    def test_every_changed_path_is_checked_not_only_the_one_recorded(self):
        # The reviewer's case: a diff touching a migration and an auth path
        # records the schema door (the first). With the schema door edited so
        # it no longer matches, today's check still finds credentials.
        a = self.waiting(stage="build", triage=triage_record(scores=dict(ALL_TWOS)))
        self.set_records(a, build=self.built(
            {"docs/migrations/001.sql": "create table t (x int);\n",
             "docs/auth/tokens.md": "# Tokens\n"},
            door={"name": "schema", "matched": "path docs/migrations/001.sql"}))
        self.refused(a, f"{a}: the door check still finds schema and 1 more on this item: "
                        "change the item or the project's oneWayDoors first")
        self.refused(a, f"{a}: the door check still finds credentials on this item",
                     cfg=self.door_doors("schema"))
        done = self.clear(a, cfg=self.door_doors("schema", "credentials"))
        self.assertEqual(done["events"], [["door-cleared", {"item": a, "door": "schema"}]])
        obj = self.item(a)["factory"]
        self.assertEqual((obj["build"]["door"], obj["triage"]["door"]), (None, None))

    def test_a_build_door_only_instruction_files_gave_is_cleared_once_the_mode_is_edit(self):
        a = self.waiting(stage="merge", triage=triage_record(scores=dict(ALL_TWOS)))
        self.set_records(a, build=self.built(
            {"CLAUDE.md": "# Rules\n", "docs/AGENTS.md": "# Agents\n", "src/app.py": "x = 1\n"},
            door={"name": "agent-settings", "matched": "path CLAUDE.md"}))
        self.assertIn("door", merge.gates(self.item(a), self.cfg))
        self.refused(a, f"{a}: {self.FOUND}")
        done = self.clear(a, cfg=self.edit())
        self.assertEqual(done["events"],
                         [["door-cleared", {"item": a, "door": "agent-settings"}]])
        obj = self.item(a)["factory"]
        self.assertEqual((obj["build"]["door"], obj["triage"]["door"]), (None, None))
        self.assertNotIn("door", merge.gates(self.item(a), self.edit()))

    def test_in_edit_a_build_that_also_changed_a_settings_file_keeps_its_door(self):
        a = self.waiting(stage="merge", triage=triage_record(scores=dict(ALL_TWOS)))
        self.set_records(a, build=self.built(
            {"CLAUDE.md": "# Rules\n", ".claude/settings.json": "{}\n"},
            door={"name": "agent-settings", "matched": "path CLAUDE.md"}))
        self.refused(a, f"{a}: {self.FOUND}", cfg=self.edit())

    def test_a_door_that_comes_back_with_a_later_build_fails_the_gate_again(self):
        a = self.waiting(stage="merge", triage=triage_record(scores=dict(ALL_TWOS)))
        cfg = self.door_doors("schema")
        self.set_records(a, build=self.built({"docs/migrations/001.sql": "x\n"},
                                             door={"name": "schema",
                                                   "matched": "path docs/migrations/001.sql"}))
        self.clear(a, cfg=cfg)
        self.assertNotIn("door", merge.gates(self.item(a), cfg))
        # The gate reads the records: a rebuild that finds a door writes it
        # there, and the gate fails again.
        self.set_records(a, build=self.built({"docs/auth/x.md": "x\n"},
                                             door={"name": "credentials",
                                                   "matched": "path docs/auth/x.md"}))
        self.assertIn("door", merge.gates(self.item(a), cfg))

    def test_no_git_process_is_started_while_the_write_lock_is_held(self):
        import fcntl
        import subprocess
        a = self.waiting(stage="build", triage=triage_record(scores=dict(ALL_TWOS)))
        self.set_records(a, build=self.built({"docs/guide.md": "# Guide\n"},
                                             door={"name": "schema", "matched": "path x.sql"}))
        started, real = [], subprocess.Popen

        def held():
            fd = os.open(self.path.parent, os.O_RDONLY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(fd, fcntl.LOCK_UN)
                return False
            except BlockingIOError:
                return True
            finally:
                os.close(fd)

        def popen(args, *rest, **kw):
            if os.path.basename(str(args[0])) == "git":
                started.append(held())
            return real(args, *rest, **kw)

        with mock.patch.object(subprocess, "Popen", popen):
            self.clear(a)
        self.assertTrue(started)                    # door_facts read the build's change
        self.assertNotIn(True, started)             # and nothing ran under the lock
        self.assertIsNone(self.item(a)["factory"]["build"]["door"])

    def test_a_build_that_moved_between_the_read_and_the_lock_is_changed(self):
        a = self.waiting(stage="build", triage=triage_record(scores=dict(ALL_TWOS)))
        self.set_records(a, build=self.built({"docs/guide.md": "# Guide\n"},
                                             door={"name": "schema", "matched": "path x.sql"}))
        facts = intake.door_facts(self.path, a, self.cfg)
        self.set_records(a, build=self.built({"docs/other.md": "# Other\n"},
                                             door={"name": "schema", "matched": "path x.sql"}))
        before = self.path.read_bytes()
        with core.write_lock(self.path), self.assertRaises(intake.Changed) as caught:
            intake.clear_door(self.path, a, self.cfg, NOW, facts=facts)
        self.assertEqual(str(caught.exception), f"{a} was built again since its change was "
                                                "read; look at it again before you clear its door")
        self.assertEqual(self.path.read_bytes(), before)
        # Facts that say no build, for an item that has one now, are the same.
        with core.write_lock(self.path), self.assertRaises(intake.Changed):
            intake.clear_door(self.path, a, self.cfg, NOW, facts={
                "item": a, "built": False, "base": None, "head": None, "paths": []})

    def test_facts_name_the_item_and_the_build_they_were_read_for(self):
        a = self.waiting(stage="build", triage=triage_record(scores=dict(ALL_TWOS)))
        built = self.built({"docs/guide.md": "# Guide\n"},
                           door={"name": "schema", "matched": "path x.sql"})
        self.set_records(a, build=built)
        facts = intake.door_facts(self.path, a, self.cfg)
        self.assertEqual(facts, {"item": a, "built": True, "base": built["base"],
                                 "head": built["head"], "paths": ["docs/guide.md"]})
        # Facts read for another item, even of the same build, are refused.
        b = self.waiting(stage="build", triage=triage_record(scores=dict(ALL_TWOS)))
        self.set_records(b, build=dict(built))
        before = self.path.read_bytes()
        with core.write_lock(self.path), self.assertRaises(core.BacklogError) as caught:
            intake.clear_door(self.path, b, self.cfg, NOW, facts=facts)
        self.assertEqual(str(caught.exception),
                         f"{b}: the door facts were read for another item: nothing was written")
        self.assertNotIsInstance(caught.exception, intake.Changed)
        self.assertEqual(self.path.read_bytes(), before)

    def test_the_cheap_refusals_come_before_any_git(self):
        # A stale since is Changed whatever the diff's state, and an item with
        # no recorded door, not in the factory or closed runs no git either.
        a = self.waiting(stage="build", triage=triage_record(scores=dict(ALL_TWOS)))
        self.set_records(a, build=dict(self.built({"docs/guide.md": "x\n"}), head="9" * 40,
                                       door={"name": "schema", "matched": "path x.sql"}))
        b = self.waiting(stage="build", triage=triage_record(scores=dict(ALL_TWOS)))
        self.set_records(b, build=self.built({"docs/guide.md": "x\n"}))
        c = self.add("Not in the factory")
        with mock.patch.object(intake.fgit, "changed") as changed:
            with self.assertRaises(intake.Changed):
                intake.door_facts(self.path, a, self.cfg, since="2026-01-01T00:00:00Z")
            for item_id, message in ((b, f"{b} has no recorded door to clear"),
                                     (c, f"{c} is not in the factory"),
                                     ("BL-999", "BL-999")):
                with self.subTest(item=item_id), self.assertRaises(core.BacklogError) as caught:
                    intake.door_facts(self.path, item_id, self.cfg)
                self.assertIn(message, str(caught.exception))
        changed.assert_not_called()
        # With the right since, the unreadable diff is the refusal.
        since = self.item(a)["factory"]["stageSince"]
        with self.assertRaises(core.BacklogError) as caught:
            intake.door_facts(self.path, a, self.cfg, since=since)
        self.assertIn(f"{a}: what the build changed could not be read", str(caught.exception))

    def test_a_built_item_without_facts_is_refused_and_runs_no_git(self):
        a = self.waiting(stage="build", triage=triage_record(scores=dict(ALL_TWOS)))
        self.set_records(a, build=self.built({"docs/guide.md": "# Guide\n"},
                                             door={"name": "schema", "matched": "path x.sql"}))
        before = self.path.read_bytes()
        for facts, message in ((None, "what the build changed was not read before the write "
                                      "lock: nothing was written"),
                               ({"item": a, "paths": []}, "the door facts are not readable"),
                               ({"item": a, "built": True, "paths": None},
                                "the door facts are not readable")):
            with self.subTest(facts=facts), \
                    mock.patch.object(intake.fgit, "changed") as changed, \
                    core.write_lock(self.path), self.assertRaises(core.BacklogError) as caught:
                intake.clear_door(self.path, a, self.cfg, NOW, facts=facts)
            self.assertIn(f"{a}: {message}", str(caught.exception))
            changed.assert_not_called()
        self.assertEqual(self.path.read_bytes(), before)

    def test_door_facts_run_no_git_without_a_finished_build(self):
        a = self.waiting(stage="build", triage=triage_record(scores=dict(ALL_TWOS),
                                                             door=dict(self.DOOR)))
        with mock.patch.object(intake.fgit, "changed") as changed:
            self.assertEqual(intake.door_facts(self.path, a, self.cfg),
                             {"item": a, "built": False, "base": None, "head": None,
                              "paths": []})
        changed.assert_not_called()

    def test_a_build_record_with_no_door_key_is_a_door(self):
        a = self.waiting(stage="build", triage=triage_record(scores=dict(ALL_TWOS)))
        built = {k: v for k, v in self.built({"docs/guide.md": "# Guide\n"}).items()
                 if k != "door"}
        self.set_records(a, build=built)
        self.clear(a)
        obj = self.item(a)["factory"]
        self.assertIn("door", obj["build"])
        self.assertIsNone(obj["build"]["door"])

    def test_a_change_that_cannot_be_read_is_refused(self):
        a = self.waiting(stage="build", triage=triage_record(scores=dict(ALL_TWOS)))
        for name, built in (
                ("no head", {k: v for k, v in self.built({"docs/guide.md": "x\n"}).items()
                             if k != "head"}),
                ("a commit that is not there", dict(self.built({"docs/guide.md": "x\n"}),
                                                    head="9" * 40))):
            with self.subTest(case=name):
                self.set_records(a, build=dict(built, door={"name": "schema",
                                                            "matched": "path x.sql"}))
                self.refused(a, f"{a}: what the build changed could not be read")

    def test_a_pull_request_no_longer_names_the_door(self):
        a = self.door_item(stage="merge")
        self.rename(a)
        self.set_records(a, build=self.built({"docs/guide.md": "# Guide\n"}), pr={
            "state": "local", "since": "2026-12-12T11:00:00Z", "branch": "factory/x",
            "who": "operator", "why": ["mode", "route", "door", "tip-moved"]})
        self.clear(a)
        pr = self.item(a)["factory"]["pr"]
        # Only what the cleared door decided goes: the other reasons stay as they were.
        self.assertEqual((pr["who"], pr["why"]), ("operator", ["mode", "tip-moved"]))


class SendBackAndRemoveTest(Review):
    def parked(self):
        a = self.waiting(stage="groom", triage=None)
        data = self.data()
        obj = dict(core.get_item(data, a)["factory"], stage="parked",
                   stageSince="2026-12-12T10:00:00Z", parkedFrom="triage",
                   parkedReason="triage failed 2 times: the result was refused",
                   lastError="the result was refused", attempts={"groom": 1, "triage": 2})
        core.set_factory(data, a, obj)
        core.save(self.path, data)
        return a

    def test_send_back_unparks_a_parked_item_and_starts_its_attempts_again(self):
        a = self.parked()
        self.review(a, "send-back", note="Look at the tests first.",
                    since="2026-12-12T10:00:00Z")
        obj = self.item(a)["factory"]
        self.assertEqual((obj["stage"], obj["concern"], obj["attempts"]),
                         ("groom", "Look at the tests first.", {}))
        for key in ("parkedFrom", "parkedReason", "lastError"):
            self.assertNotIn(key, obj)
        self.assertEqual(obj["groom"]["verdict"], "stands")        # the record is kept

    def test_remove_takes_a_parked_item_out_and_excludes_it(self):
        a = self.parked()
        self.review(a, "remove", since="2026-12-12T10:00:00Z")
        self.assertNotIn("factory", self.item(a))
        self.assertIn(a, store.load_config(self.path)["stages"]["select"]["exclude"])
        self.assertEqual(intake.in_factory(self.data()), 0)

    def test_remove_names_the_pull_request_it_leaves_open_on_github(self):
        a = self.waiting(stage="merge")
        data = self.data()
        obj = dict(core.get_item(data, a)["factory"], pr=dict(PR, branch="factory/BL-003-x"))
        core.set_factory(data, a, obj)
        core.save(self.path, data)
        result = self.review(a, "remove")
        self.assertEqual(result["line"], (
            f"factory: {a} removed and excluded from selection. Its pull request #3 "
            "(https://github.com/o/r/pull/3) from factory/BL-003-x stays open on GitHub: "
            "merge or close it there"))
        [left] = [e for e in events.recent(self.path, 50) if e["type"] == "pr-left"]
        self.assertEqual({k: left[k] for k in ("item", "number", "url", "branch", "closed")},
                         {"item": a, "number": 3, "url": "https://github.com/o/r/pull/3",
                          "branch": "factory/BL-003-x", "closed": False})

    def test_send_back_returns_the_item_to_groom_with_the_note(self):
        a = self.waiting()
        result = self.review(a, "send-back", note="  Check the CSV columns first.  ")
        obj = self.item(a)["factory"]
        self.assertEqual((obj["stage"], obj["concern"], obj["attempts"]),
                         ("groom", "Check the CSV columns first.", {}))
        self.assertNotIn("review", obj)
        self.assertEqual(obj["groom"]["verdict"], "stands")        # the record is kept
        self.assertEqual(result["line"], f"factory: {a} sent back to groom")
        [event] = self.settled()
        self.assertEqual({k: v for k, v in event.items() if k != "ts"}, {
            "type": "review-settled", "item": a, "action": "send-back", "by": "cli",
            "groomVerdict": "stands", "groomApplied": False, "routeProposed": "operator-merges",
            "agreed": False, "reason": "groom-report"})
        # The next groom is a run, not a reuse.
        self.assertEqual(stages.regroom_reason(self.item(a), self.cfg, self.data(), self.root,
                                               NOW), "sent back: Check the CSV columns first.")

    def test_a_send_back_records_which_card_it_answered(self):
        for reasons, said in ((("build-blocked",), "build-blocked"),
                              (("triage-report", "too-many-questions"), "too-many-questions")):
            a = self.waiting(reasons=reasons)
            self.review(a, "send-back", note="This is the answer")
            self.assertEqual(self.settled()[0]["reason"], said)        # newest first
        self.review(self.waiting(), "accept", route="operator-merges")
        self.assertNotIn("reason", self.settled()[0])

    def test_send_back_works_on_any_item_in_the_factory(self):
        a = self.waiting(stage="build")
        self.review(a, "send-back", note="The commit touched src/app.py")
        self.assertEqual(self.item(a)["factory"]["stage"], "groom")
        [event] = self.settled()
        self.assertNotIn("groomVerdict", event)          # not a review: no share counts it

    def test_send_back_needs_a_note_of_at_most_500_characters(self):
        a = self.waiting()
        self.refused(a, "send-back", "a send-back needs a note")
        self.refused(a, "send-back", "a send-back needs a note", note="   ")
        self.refused(a, "send-back", "the note must be at most 500 characters",
                     note="x" * 501)
        self.review(a, "send-back", note="x" * 500)

    def test_remove_takes_the_item_out_remembers_it_and_excludes_it(self):
        a = self.waiting()
        result = self.review(a, "remove")
        self.assertNotIn("factory", self.item(a))
        self.assertEqual(store.load_groomed(self.path)[a]["triage"]["route"], "operator-merges")
        self.assertEqual(store.load_config(self.path)["stages"]["select"]["exclude"], [a])
        self.assertEqual(result["line"], f"factory: {a} removed and excluded from selection")
        [event] = self.settled()
        self.assertEqual((event["action"], event["agreed"], event["groomVerdict"]),
                         ("remove", False, "stands"))
        factory.set_stage(self.path, a, "build", NOW)
        self.review(a, "remove")
        self.assertEqual(store.load_config(self.path)["stages"]["select"]["exclude"], [a])

    def test_a_shipped_item_is_removed_without_being_remembered(self):
        a = self.waiting(stage="done")
        data = self.data()
        core.edit_item(data, a, status="shipped")
        core.save(self.path, data)
        self.review(a, "remove")
        self.assertEqual(store.load_groomed(self.path), {})

    def test_a_config_that_cannot_be_saved_says_what_was_done(self):
        a = self.waiting()
        with mock.patch.object(intake.store, "save_config", side_effect=OSError("read-only")):
            with self.assertRaises(intake.PartlyDone) as caught:
                self.review(a, "remove")
        message = str(caught.exception)
        self.assertIn(f"{a} left the factory, but it could not be added to "
                      "stages.select.exclude (read-only)", message)
        self.assertIn("it may be selected again", message)
        self.assertEqual(caught.exception.line, f"factory: {a} removed")
        self.assertNotIn("factory", self.item(a))
        self.assertEqual(store.load_config(self.path)["stages"]["select"]["exclude"], [])
        self.assertEqual(len(self.settled()), 1)

    def test_every_refusal_names_its_reason(self):
        a = self.waiting()
        out = self.add("Out")
        cases = [
            (a, "approve", {}, "action must be accept, send-back or remove"),
            (out, "remove", {}, f"{out} is not in the factory"),
            ("BL-999", "remove", {}, "BL-999"),
            (a, "accept", {"route": "fast"}, "route must be one of hands-off, operator-merges, "
                                             "needs-decisions"),
            (a, "send-back", {"route": "hands-off", "note": "x"},
             "a route and groom=false go only with accept"),
            (a, "remove", {"groom": False}, "a route and groom=false go only with accept"),
            (a, "accept", {"note": "x"}, "a note goes only with send-back"),
        ]
        for item_id, action, kw, message in cases:
            with self.subTest(action=action, kw=kw):
                self.refused(item_id, action, message, **kw)


class ClosedByHandTest(Review):
    """An item the operator shipped or discarded by hand since the review was
    raised. The tick closes it; a review action must not reverse that."""

    def test_an_item_closed_by_hand_is_not_accepted_or_sent_back(self):
        # The reviewer's three cases.
        cases = [
            ("shipped", dict(verdict="retire", triage=None, reasons=("groom-retire",), paths=(),
                             pending={"notes": NOTE_LINE, "status": "discarded"})),
            ("discarded", dict(verdict="done", triage=None, reasons=("groom-done",), paths=(),
                               pending={"notes": NOTE_LINE, "status": "shipped",
                                        "commit": "abc1234"})),
            ("discarded", dict(verdict="stands")),
        ]
        cfg = store.load_config(self.path)
        cfg["enabled"] = True           # a tick runs: the message may promise one
        store.save_config(self.path, cfg)
        for status, waiting in cases:
            with self.subTest(status=status, verdict=waiting["verdict"]):
                a = self.waiting(**waiting)
                self.close(a, status)
                message = (f"{a} is already {status}: the next tick closes it, or remove "
                           "takes it out of the factory now")
                self.refused(a, "accept", message)
                self.refused(a, "send-back", message, note="Look again.")
                item = self.item(a)
                self.assertEqual((item["status"], item["factory"]["stage"]), (status, "decide"))

    def test_while_no_tick_runs_the_refusal_does_not_promise_one(self):
        a = self.waiting()
        self.close(a, "discarded")
        message = (f"{a} is already discarded: no tick closes it while the factory is switched "
                   "off or stopped; remove takes it out of the factory now")
        cfg = store.load_config(self.path)
        cfg["enabled"] = False
        store.save_config(self.path, cfg)
        self.refused(a, "accept", message)
        cfg["enabled"] = True
        store.save_config(self.path, cfg)
        store.set_stop(self.path, "cli")
        self.refused(a, "send-back", message, note="Look again.")

    def test_an_item_closed_by_hand_and_already_at_done_does_not_wait_for_the_tick(self):
        a = self.waiting(stage="done")
        self.close(a, "shipped")
        message = f"{a} is already shipped and at done: remove takes it out of the factory"
        self.refused(a, "accept", message)
        self.refused(a, "send-back", message, note="Look again.")
        with self.assertRaises(core.BacklogError) as caught:
            self.review(a, "accept")
        self.assertNotIn("the next tick closes it", str(caught.exception))

    def test_remove_takes_a_closed_item_out_and_adds_nothing(self):
        for status in ("shipped", "discarded"):
            with self.subTest(status=status):
                a = self.waiting()
                self.close(a, status)
                result = self.review(a, "remove")
                self.assertNotIn("factory", self.item(a))
                self.assertEqual(self.item(a)["status"], status)
                self.assertEqual(store.load_groomed(self.path), {})
                self.assertEqual(store.load_config(self.path)["stages"]["select"]["exclude"], [])
                self.assertEqual(result["line"], f"factory: {a} removed")
                self.assertEqual(self.settled()[0]["action"], "remove")


class ApplyFailureTest(Review):
    """A groom record whose changes cannot be applied names only the ways
    past it that exist for its verdict."""

    def test_the_ways_past_it_fit_the_verdict(self):
        cases = [
            (dict(verdict="stands"), "accept without them, send it back or remove it"),
            (dict(verdict="done", triage=None, reasons=("groom-done",), paths=(),
                  pending={"notes": NOTE_LINE, "status": "shipped", "commit": "abc1234"}),
             "send it back or remove it"),
            (dict(verdict="retire", triage=None, reasons=("groom-retire",), paths=(),
                  pending={"notes": NOTE_LINE, "status": "discarded"}),
             "send it back or remove it"),
        ]
        for waiting, ways in cases:
            with self.subTest(verdict=waiting["verdict"]):
                a = self.waiting(**waiting)
                with mock.patch.object(intake.core, "edit_item",
                                       side_effect=core.BacklogError("bad")):
                    with self.assertRaises(core.BacklogError) as caught:
                        self.review(a, "accept")
                text = str(caught.exception)
                self.assertTrue(text.endswith(f"the groom changes cannot be applied (bad); {ways}"),
                                text)
                if waiting["verdict"] != "stands":
                    self.assertNotIn("accept without them", text)


class SinceTest(Review):
    """An action names the review it answers: the stageSince the operator saw."""

    SINCE = "2026-12-10T11:00:00Z"

    def test_the_stage_since_the_operator_saw_lets_the_action_through(self):
        a = self.waiting()
        result = self.review(a, "accept", since=self.SINCE)
        self.assertEqual(result["stage"], "build")

    def test_a_stale_since_is_refused_for_every_action_and_writes_nothing(self):
        a = self.waiting()
        message = (f"{a} changed since you looked (it is now at decide since "
                   f"{self.SINCE}); look at it again before you decide")
        for action, kw in (("accept", {}), ("send-back", {"note": "Look again."}),
                           ("remove", {})):
            with self.subTest(action=action):
                self.refused(a, action, message, since="2026-12-09T08:00:00Z", **kw)
        with self.assertRaises(intake.Changed):
            self.review(a, "accept", since="")

    def test_an_item_that_came_back_with_a_new_review_is_not_the_one_seen(self):
        a = self.waiting()
        self.review(a, "send-back", note="Look again.", since=self.SINCE)
        # The item is groomed and triaged again and waits with a new review.
        data = self.data()
        obj = dict(core.get_item(data, a)["factory"], stage="decide",
                   stageSince="2026-12-14T16:00:00Z",
                   review={"since": "2026-12-14T16:00:00Z", "reasons": ["groom-report"]})
        obj.pop("concern", None)
        core.set_factory(data, a, obj)
        core.save(self.path, data)
        with self.assertRaises(intake.Changed) as caught:
            self.review(a, "accept", since=self.SINCE)
        self.assertIn("it is now at decide since 2026-12-14T16:00:00Z", str(caught.exception))
        self.assertEqual(self.item(a)["factory"]["stage"], "decide")

    def test_since_must_be_a_string(self):
        a = self.waiting()
        self.refused(a, "accept", "since must be a string", since=5)


class StaleTest(Review):
    def test_a_change_to_the_item_is_a_signal_at_once(self):
        """It starts no run, only marks the card: no age gate."""
        a = self.waiting(stage="build")
        data = self.data()
        core.edit_item(data, a, name="Export the report again")
        core.save(self.path, data)
        self.assertEqual(intake.stale(self.item(a), self.cfg, self.data(), self.root, NOW),
                         "the item changed")
        young = store.parse_iso("2026-12-10T10:00:00Z") + timedelta(minutes=5)
        self.assertEqual(intake.stale(self.item(a), self.cfg, self.data(), self.root, young),
                         "the item changed")

    def test_an_adjacent_change_is_a_signal_after_the_limit_only(self):
        a = self.waiting(stage="questions", deps=[self.b])
        data = self.data()
        core.edit_item(data, self.b, status="shipped")
        core.save(self.path, data)
        self.assertEqual(intake.stale(self.item(a), self.cfg, self.data(), self.root, NOW),
                         "an adjacent item changed")
        young = store.parse_iso("2026-12-10T10:00:00Z") + timedelta(days=2)
        self.assertIsNone(intake.stale(self.item(a), self.cfg, self.data(), self.root, young))

    def test_only_waiting_stages_are_checked(self):
        for stage in ("groom", "triage", "parked", "done"):
            with self.subTest(stage=stage):
                a = self.waiting(stage=stage)
                data = self.data()
                core.edit_item(data, a, name="Changed " + stage)
                core.save(self.path, data)
                self.assertIsNone(intake.stale(self.item(a), self.cfg, self.data(),
                                               self.root, NOW))

    def test_nothing_changed_and_no_record_are_no_signal(self):
        a = self.waiting()
        self.assertIsNone(intake.stale(self.item(a), self.cfg, self.data(), self.root, NOW))
        d = self.add("D", stage="decide")
        self.assertIsNone(intake.stale(self.item(d), self.cfg, self.data(), self.root, NOW))
        obj = self.item(a)["factory"]
        for broken in ({"basis": None}, {"at": "yesterday"}):
            item = dict(self.item(a), factory=dict(obj, groom=dict(obj["groom"], **broken)))
            self.assertIsNone(intake.stale(item, self.cfg, self.data(), self.root, NOW))


def git(root, *args):
    import subprocess
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    if done.returncode:
        raise AssertionError(done.stderr)
    return done.stdout


class StaleGitTest(Review):
    """The commit signal, in a repository."""

    def setUp(self):
        super().setUp()
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "config", "user.email", "factory@example.com")
        git(self.root, "config", "user.name", "Factory Test")
        git(self.root, "config", "commit.gpgsign", "false")
        git(self.root, "config", "core.hooksPath", str(self.root / ".git" / "hooks"))
        self.head = self.commit("src/app.py", "print(1)\n", "add the app")
        intake._SIGNALS.update(at=None, found={})      # no signal from another test
        self._machine = os.environ.get("BACKLOG_FACTORY_MACHINE_DIR")
        os.environ["BACKLOG_FACTORY_MACHINE_DIR"] = str(self.root / "machine")

    def tearDown(self):
        if self._machine is None:
            os.environ.pop("BACKLOG_FACTORY_MACHINE_DIR", None)
        else:
            os.environ["BACKLOG_FACTORY_MACHINE_DIR"] = self._machine
        super().tearDown()

    def commit(self, rel, text, message):
        target = self.root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        git(self.root, "add", "--", rel)
        git(self.root, "commit", "-q", "-m", message)
        return git(self.root, "rev-parse", "HEAD").strip()

    def spy(self):
        calls, real = [], stages._git_run

        def run(root, *args, **kw):
            calls.append(args)
            return real(root, *args, **kw)

        return calls, mock.patch.object(stages, "_git_run", run)

    def test_a_commit_on_a_likely_file_is_a_signal(self):
        a = self.waiting(stage="build", head=self.head)
        self.commit("src/app.py", "print(2)\n", "change the app")
        self.assertEqual(intake.stale(self.item(a), self.cfg, self.data(), self.root, NOW),
                         "a commit touched src/app.py")

    def test_an_unmoved_head_runs_one_rev_parse_for_the_whole_board(self):
        for _ in range(3):
            self.waiting(head=self.head)
        calls, patch = self.spy()
        with patch:
            status = factory.status(self.path, NOW)
        self.assertEqual([entry["stale"] for entry in status["board"]["decide"]],
                         [None, None, None])
        self.assertEqual(len(calls), 1)
        self.assertIn("rev-parse", calls[0])

    def test_a_moved_head_is_checked_under_one_deadline(self):
        for _ in range(2):
            self.waiting(head=self.head)
        self.commit("src/app.py", "print(2)\n", "change the app")
        calls, patch = self.spy()
        with patch:
            status = factory.status(self.path, NOW)
        self.assertEqual([entry["stale"] for entry in status["board"]["decide"]],
                         ["a commit touched src/app.py"] * 2)
        self.assertEqual(sum(1 for args in calls if "rev-parse" in args and "HEAD" in args), 1)

    def test_past_the_deadline_there_is_no_commit_signal(self):
        a = self.waiting(stage="build", head=self.head)
        self.commit("src/app.py", "print(2)\n", "change the app")
        view = intake.StaleGit(self.root, seconds=0)
        calls, patch = self.spy()
        with patch:
            self.assertIsNone(intake.stale(self.item(a), self.cfg, self.data(), self.root, NOW,
                                           git=view))
        self.assertEqual(calls, [])

    def test_a_signal_is_worked_out_once_for_each_head(self):
        a = self.waiting(stage="build", head=self.head)
        self.commit("src/app.py", "print(2)\n", "change the app")
        self.assertEqual(intake.stale(self.item(a), self.cfg, self.data(), self.root, NOW),
                         "a commit touched src/app.py")
        calls, patch = self.spy()
        with patch:                 # the next poll, at the same HEAD
            self.assertEqual(intake.stale(self.item(a), self.cfg, self.data(), self.root, NOW),
                             "a commit touched src/app.py")
        self.assertEqual(len(calls), 1)
        self.assertIn("rev-parse", calls[0])
        self.commit("README.md", "hello\n", "add a readme")      # HEAD moves: work it out again
        calls, patch = self.spy()
        with patch:
            self.assertEqual(intake.stale(self.item(a), self.cfg, self.data(), self.root, NOW),
                             "a commit touched src/app.py")
        self.assertTrue(any("log" in args for args in calls), calls)

    def test_a_signal_cut_short_by_the_deadline_is_not_kept(self):
        a = self.waiting(stage="build", head=self.head)
        self.commit("src/app.py", "print(2)\n", "change the app")
        view = intake.StaleGit(self.root)
        with mock.patch.object(intake.stages, "commit_signal",
                               side_effect=lambda *args, **kw: setattr(view, "deadline", 0)):
            self.assertIsNone(intake.stale(self.item(a), self.cfg, self.data(), self.root, NOW,
                                           git=view))
        self.assertEqual(intake.stale(self.item(a), self.cfg, self.data(), self.root, NOW),
                         "a commit touched src/app.py")

    def test_a_git_that_fails_is_no_signal(self):
        a = self.waiting(stage="build", head=self.head)
        self.commit("src/app.py", "print(2)\n", "change the app")
        with mock.patch.object(stages, "_git_run", return_value=(None, "no git", "no git")):
            self.assertIsNone(intake.stale(self.item(a), self.cfg, self.data(), self.root, NOW))


class SharesTest(Review):
    def setUp(self):
        super().setUp()
        self._machine = os.environ.get("BACKLOG_FACTORY_MACHINE_DIR")
        os.environ["BACKLOG_FACTORY_MACHINE_DIR"] = str(self.root / "machine")

    def tearDown(self):
        if self._machine is None:
            os.environ.pop("BACKLOG_FACTORY_MACHINE_DIR", None)
        else:
            os.environ["BACKLOG_FACTORY_MACHINE_DIR"] = self._machine
        super().tearDown()

    def test_shares_count_the_settled_reviews(self):
        found = [
            {"type": "review-settled", "action": "accept", "groomVerdict": "stands",
             "groomApplied": True, "routeProposed": "hands-off", "routeChosen": "hands-off"},
            {"type": "review-settled", "action": "accept", "groomVerdict": "revise",
             "groomApplied": False, "routeProposed": "hands-off",
             "routeChosen": "operator-merges"},
            {"type": "review-settled", "action": "accept", "groomVerdict": "done",
             "groomApplied": True},
            {"type": "review-settled", "action": "send-back", "groomVerdict": "stands",
             "groomApplied": False, "routeProposed": "needs-decisions"},
            {"type": "review-settled", "action": "remove", "groomVerdict": "split",
             "groomApplied": False, "oneClick": True},
            {"type": "review-settled", "action": "remove", "groomVerdict": "merge",
             "groomApplied": False},                         # before one-click: skipped
            {"type": "review-settled", "action": "send-back"},           # not a review
            {"type": "groomed", "verdict": "stands"},
            "not an event", {"type": "review-settled", "groomVerdict": 3},
        ]
        # The remove of a split card counts against, as for any other card:
        # one Accept carries a split out, so removing the card is a "no". The
        # unmarked one was written before one-click, when the operator split
        # by hand and then removed the card: it is not counted.
        self.assertEqual(intake.shares(found), {"groom": {"agreed": 2, "total": 5},
                                                "route": {"agreed": 1, "total": 3}})
        self.assertEqual(intake.shares([]), {"groom": {"agreed": 0, "total": 0},
                                             "route": {"agreed": 0, "total": 0}})

    def test_a_split_or_merge_card_counts_like_any_other(self):
        # Accepted: the operator took the groom's verdict as given. Sent back
        # or removed: a disagreement, as for any other card.
        for verdict in ("split", "merge"):
            with self.subTest(verdict=verdict):
                found = [{"type": "review-settled", "action": "accept", "groomVerdict": verdict,
                          "groomApplied": True, "agreed": True}]
                self.assertEqual(intake.shares(found), {"groom": {"agreed": 1, "total": 1},
                                                        "route": {"agreed": 0, "total": 0}})
                for action in ("send-back", "remove"):
                    found = [{"type": "review-settled", "action": action,
                              "groomVerdict": verdict, "groomApplied": False, "oneClick": True}]
                    self.assertEqual(intake.shares(found), {"groom": {"agreed": 0, "total": 1},
                                                            "route": {"agreed": 0, "total": 0}})
                    del found[0]["oneClick"]        # written before one-click: skipped
                    self.assertEqual(intake.shares(found)["groom"], {"agreed": 0, "total": 0})

    def test_the_shares_of_split_and_merge_cards_settled_for_real(self):
        split = self.waiting(verdict="split", triage=None, paths=(), reasons=("groom-split",),
                             pending={"notes": NOTE_LINE, "parts": copy.deepcopy(PARTS)})
        merged = self.waiting(verdict="merge", triage=None, paths=(), reasons=("groom-merge",),
                              pending={"notes": NOTE_LINE, "duplicateOf": self.b})
        sent = self.waiting(verdict="split", triage=None, paths=(), reasons=("groom-split",),
                            pending={"notes": NOTE_LINE, "parts": copy.deepcopy(PARTS)})
        gone = self.waiting(verdict="merge", triage=None, paths=(), reasons=("groom-merge",),
                            pending={"notes": NOTE_LINE, "duplicateOf": self.b})
        self.review(split, "accept")
        self.review(merged, "accept")
        self.review(sent, "send-back", note="Keep it whole.")
        self.review(gone, "remove")
        self.assertEqual(intake.shares(self.settled()), {"groom": {"agreed": 2, "total": 4},
                                                         "route": {"agreed": 0, "total": 0}})

    def test_groom_again_on_an_out_of_date_card_is_not_a_disagreement(self):
        a = self.waiting()
        self.review(a, "send-back", note="The item changed: groom it again.", stale=True)
        settled = self.settled()[0]
        self.assertIs(settled["outOfDate"], True)
        self.assertEqual(intake.shares(self.settled()), {"groom": {"agreed": 0, "total": 0},
                                                         "route": {"agreed": 0, "total": 0}})
        b = self.waiting()
        self.review(b, "send-back", note="Look at the tests first.")
        self.assertNotIn("outOfDate", self.settled()[0])
        self.assertEqual(intake.shares(self.settled())["groom"], {"agreed": 0, "total": 1})

    def test_stale_is_recorded_only_for_a_send_back_and_must_be_a_bool(self):
        b = self.waiting()
        self.refused(b, "send-back", "stale must be true or false", note="x", stale="yes")
        a = self.waiting()
        self.review(a, "accept", stale=True)
        self.assertNotIn("outOfDate", self.settled()[0])

    def test_the_status_carries_the_shares_and_the_stale_signal(self):
        a = self.waiting(stage="build")
        b = self.waiting()
        self.review(b, "accept", route="needs-decisions")
        data = self.data()
        core.edit_item(data, a, name="Export the report again")
        core.save(self.path, data)
        status = factory.status(self.path, NOW)
        self.assertEqual(status["review"], {"groom": {"agreed": 1, "total": 1},
                                            "route": {"agreed": 0, "total": 1}})
        entries = {e["id"]: e for stage in status["board"].values() for e in stage}
        self.assertEqual(entries[a]["stale"], "the item changed")
        self.assertIsNone(entries[b]["stale"])

    def test_an_item_waiting_at_screen_is_marked_like_one_at_questions(self):
        # With the questions mode switched off, an item left at screen waits
        # there as one left at questions does.
        for stage in ("questions", "screen", "wireframe"):
            with self.subTest(stage=stage):
                a = self.waiting(stage=stage, reasons=())
                data = self.data()
                core.edit_item(data, a, name="Export the report again")
                core.save(self.path, data)
                status = factory.status(self.path, NOW)
                entries = {e["id"]: e for st in status["board"].values() for e in st}
                self.assertEqual(entries[a].get("stale"), "the item changed")

    def test_a_status_with_no_log_has_empty_shares(self):
        self.assertEqual(factory.status(self.path, NOW)["review"],
                         {"groom": {"agreed": 0, "total": 0}, "route": {"agreed": 0, "total": 0}})


if __name__ == "__main__":
    unittest.main()
