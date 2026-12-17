"""factory_intake: the daily selection, the closing of finished items and the
memory of past grooming. Code only: nothing here starts a run."""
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
import factory_intake as intake  # noqa: E402
import factory_store as store  # noqa: E402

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
        self.assertNotIn("factory", factory.leave(self.path, a, NOW))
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
            self.assertNotIn("factory", factory.leave(self.path, a, NOW))
        save.assert_called_once()
        self.assertNotIn("factory", self.item(a))
        self.assertEqual(store.groomed_path(self.path).read_bytes(), raw)

    def test_a_memory_that_cannot_be_read_is_not_an_error(self):
        a = self.add("A", stage="groom", groom=GROOM)
        store.ensure_dir(self.path)
        store.groomed_path(self.path).mkdir()                 # a folder: the read fails
        self.assertNotIn("factory", factory.leave(self.path, a, NOW))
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

    def test_a_discarded_item_at_done_leaves_too(self):
        d = self.add("D", stage="done")
        self.ship(d, "discarded")
        self.assertEqual(intake.close_finished(self.path, NOW),
                         [("closed", {"item": d, "status": "discarded"})])
        self.assertNotIn("factory", self.item(d))


if __name__ == "__main__":
    unittest.main()
