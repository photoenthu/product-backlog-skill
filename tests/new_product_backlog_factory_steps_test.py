"""The steps only the operator can do (factory_steps.py): what an item stores,
where steps come from, what waits for them, and what is said of them. No
model, no network, no real folder."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))     # support
from support import not_on_windows  # noqa: E402
not_on_windows("release 2: the operator's steps")

import contextlib
import copy
import io
import json
import os
import random
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

os.environ["BACKLOG_FACTORY_NO_REAL_RUNS"] = "1"        # before the factory is imported

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))     # support

import backlog  # noqa: E402
import core  # noqa: E402
import factory  # noqa: E402
import factory_asks as asks  # noqa: E402
import factory_events as events  # noqa: E402
import factory_intake as intake  # noqa: E402
import factory_notify as notify  # noqa: E402
import factory_stages as stages  # noqa: E402
import factory_steps as steps  # noqa: E402
import factory_store as store  # noqa: E402
import factory_wireframe as wireframe  # noqa: E402
from support import run_tab, temporary_work_dir  # noqa: E402

NOW = datetime(2026, 12, 27, 9, 0, tzinfo=timezone.utc)
AT = store.iso(NOW)
CHECK = "Check on the live site that errors reach your monitoring"


def step(number=1, when="before", text=CHECK, by="groom", **over):
    return dict({"id": number, "when": when, "text": text, "by": by, "at": AT}, **over)


def closed(number=1, how="done", **over):
    more = {"note": over.pop("note")} if "note" in over else {}
    return step(number, closed=dict({"how": how, "at": AT}, **more), **over)


def item(*found, status="new", factory_=None, **over):
    row = dict({"id": "BL-001", "name": "One way to log errors", "status": status,
                "priority": "high"}, **over)
    if found:
        row["yourSteps"] = list(found)
    if factory_ is not None:
        row["factory"] = factory_
    return row


def config(**over):
    cfg = copy.deepcopy(store.DEFAULT_CONFIG)
    cfg["stages"]["groom"].update(over)
    return cfg


class RecordTest(unittest.TestCase):
    """What core stores, and the version it needs."""

    def problems(self, value):
        data = {"schemaVersion": 14, "items": []}
        core.add_item(data, name="x")
        data["items"][0]["yourSteps"] = value
        return core.validate(data)

    def test_only_a_step_moves_the_file_and_it_outlives_the_factory(self):
        data = {"schemaVersion": 1, "items": []}
        core.add_item(data, name="x")
        core.edit_item(data, "BL-001", priority="high")
        self.assertEqual(data["schemaVersion"], 1)
        core.edit_item(data, "BL-001", your_steps=[step()])
        self.assertEqual(data["schemaVersion"], 14)
        core.set_factory(data, "BL-001", {"stage": "build", "stageSince": AT, "attempts": {}})
        core.set_factory(data, "BL-001", None)
        core.edit_item(data, "BL-001", name="renamed", status="shipped")
        self.assertEqual(data["items"][0]["yourSteps"], [step()])
        self.assertEqual(core.validate(data), [])
        self.assertEqual(core.validate(dict(data, schemaVersion=13)),
                         ["schemaVersion: must be 14 when an item has yourSteps"])
        core.add_item(data, name="y", your_steps=[step()])
        self.assertEqual(data["items"][1]["yourSteps"], [step()])

    def test_each_wrong_part_is_refused(self):
        self.assertEqual(self.problems([step(why="w"), closed(2, "not-needed", note="n")]), [])
        wrong = {"id": 0, "when": "later", "text": "x" * 201, "by": "you", "at": "",
                 "why": "a\nb", "closed": {"how": "gone", "at": AT}}
        for key, value in wrong.items():
            for bad in (value, None, []) + (("\u202e",) if key != "at" else ()):
                with self.subTest(key=key, bad=bad):
                    self.assertTrue(self.problems([dict(step(), **{key: bad})]))
        for bad in ([], None, "x", {}, [None], [step(more=1)], [step(), step()],
                    [step(n) for n in range(1, 12)], [step(1, "all"), step(2, "all")],
                    [closed(note="x" * 501)], [step(True)]):
            self.assertTrue(self.problems(bad), bad)
        for key in ("id", "when", "text", "by", "at"):
            self.assertTrue(self.problems([{k: v for k, v in step().items() if k != key}]))


class StateTest(unittest.TestCase):
    """What is open, what can be done now, and what holds a build."""

    def test_by_status(self):
        rows = [step(1), step(2, "after"), closed(3)]
        for status, open_, due in (("new", [1, 2], [1]), ("pending", [1, 2], [1]),
                                   ("shipped", [2], [2]), ("discarded", [], [])):
            with self.subTest(status=status):
                row = item(*rows, status=status)
                self.assertEqual([s["id"] for s in steps.open_steps(row)], open_)
                self.assertEqual([s["id"] for s in steps.due(row)], due)

    def test_what_holds(self):
        at_build = {"stage": "build"}
        for row, holds, held in (
                (item(), False, False),
                (item(step(), factory_=at_build), True, True),
                (item(step(), factory_={"stage": "decide"}), True, False),
                (item(step()), True, False),
                (item(closed(), factory_=at_build), False, False),
                (item(step(1, "after"), factory_=at_build), False, False),
                (item(step(1, "all")), True, False),
                (item(step(), factory_=at_build, status="shipped"), False, False),
                (item("broken", factory_=at_build), True, True)):
            with self.subTest(row=row):
                self.assertEqual((steps.holds(row), steps.held(row)), (holds, held))

    def test_nothing_raises_whatever_a_row_holds(self):
        values = [None, 5, "x", [], {}, [None], [{}], [step()], [step(when="?")], True]
        rng = random.Random(7)
        for _ in range(400):
            row = {"id": "BL-001", "status": rng.choice([None, "new", "shipped", 3]),
                   "yourSteps": rng.choice(values), "factory": rng.choice(values[:5] + [
                       {"stage": "build", "groom": rng.choice(values),
                        "build": {"docNotes": rng.choice(values)}}])}
            for ask in (steps.on_item, steps.open_steps, steps.due, steps.holds, steps.held,
                        steps.given, steps.before, steps.whole):
                ask(row)
            asks.left_to_do(row)
            steps.kept(rng.choice(values), row)


class KeptTest(unittest.TestCase):
    """What of a groom's answer is kept."""

    def raw(self, text=CHECK, when="before", **over):
        return dict({"when": when, "text": text}, **over)

    def test_a_good_one(self):
        self.assertEqual(steps.kept([self.raw(why=" It needs the live site ")], item()),
                         ([self.raw(why="It needs the live site")], 0))
        self.assertEqual(steps.kept(None, item()), ([], 0))
        self.assertEqual(steps.kept("x", item()), ([], 1))

    def test_a_bad_entry_costs_that_entry_only(self):
        good = self.raw("Publish the setting", "after")
        for bad in (None, 5, {}, self.raw(""), self.raw("x" * 201), self.raw("a\nb"),
                    self.raw(when="soon"), self.raw(when=["before"]), self.raw(why=7),
                    self.raw(why="x" * 201), self.raw(more=1), {"text": "x"}):
            with self.subTest(bad=bad):
                self.assertEqual(steps.kept([bad, good], item()), ([good], 1))

    def test_what_the_item_has_is_not_added_again_a_closed_one_neither(self):
        there = item(closed(1, "not-needed"), step(2, "after", "Publish it"))
        self.assertEqual(steps.kept([self.raw(CHECK.upper().replace(" ", "  ")),
                                     self.raw("publish IT")], there), ([], 2))
        self.assertEqual(steps.kept([self.raw("New one", "all")], item(closed(1, when="all"))),
                         ([], 1))

    def test_the_limits(self):
        many = [self.raw(f"b{n}") for n in range(4)] + [self.raw(f"a{n}", "after") for n in range(4)]
        found, dropped = steps.kept(many, item())
        self.assertEqual([e["text"] for e in found], ["b0", "b1", "b2", "a0", "a1", "a2"])
        self.assertEqual(dropped, 2)
        full = item(*[closed(n, text=f"t{n}") for n in range(1, 10)])
        self.assertEqual(len(steps.kept(many, full)[0]), 1)
        self.assertEqual(steps.kept(many + [self.raw("Mine", "all")], item()),
                         ([self.raw("Mine", "all")], 8))

    def test_a_number_is_never_used_again(self):
        found = steps.with_entries(item(closed(4)), [self.raw("New")], "groom", NOW)
        self.assertEqual(found[-1], step(5, text="New"))

    def test_the_schema_has_no_limit_and_only_while_on(self):
        self.assertIs(steps.schema(stages.GROOM_SCHEMA, config(yourSteps="off")),
                      stages.GROOM_SCHEMA)
        asked = steps.schema(stages.GROOM_SCHEMA, config())
        self.assertEqual(asked["properties"]["yourSteps"], steps.SCHEMA)
        self.assertNotIn("yourSteps", asked["required"])
        for word in ("max", "min", "enum", "required", "additional"):
            self.assertNotIn(word, json.dumps(steps.SCHEMA))


class PromptTest(unittest.TestCase):
    """The words the runs read, and that the switch takes them all out."""

    def filled(self, name, on):
        if name in ("build", "build_full", "review"):
            return stages.filled(name, "notes", steps=on)
        return stages.voiced(name, on)

    def test_with_the_switch_off_no_prompt_speaks_of_it(self):
        for name in stages.STEP_PROMPTS:
            with self.subTest(prompt=name):
                off, on = self.filled(name, False), self.filled(name, True)
                self.assertNotIn("yourSteps", off)
                self.assertNotIn("your steps", off.lower())
                self.assertNotIn(stages.STEPS_MARK, off + on)
                self.assertIn("`yourSteps`", on)

    def test_the_groom_names_every_field_choice_and_limit(self):
        text = " ".join(self.filled("groom", True).split())
        for word in ("`yourSteps`", "`when`", "`text`", "`why`", "`before`", "`after`", "`all`",
                     "At most three before", "a password, a key or a token",
                     f"{core.STEP_TEXT_MAX} characters"):
            self.assertIn(word, text)
        self.assertEqual((steps.GROOM_EACH_MAX, core.STEP_WHY_MAX), (3, core.STEP_TEXT_MAX))

    def test_both_builds_are_told_the_same(self):
        parts = stages._parts("your_steps", stages.STEPS_MARK, stages.STEP_PROMPTS)
        self.assertEqual(sorted(parts), sorted(stages.STEP_PROMPTS))
        self.assertEqual(parts["build"], parts["build_full"])

    def test_a_run_is_told_only_when_there_is_one(self):
        self.assertEqual(steps.told({"a": 1}, item()), {"a": 1})
        row = item(closed(1, note="They arrive as X"), step(2, "after", "Publish it", why="w"),
                   closed(3, "not-needed", text="z"),
                   factory_={"stage": "decide", "groom": {"pending": {"steps": [
                       {"when": "before", "text": "Order it"}, {"when": "?", "text": "bad"}]}}})
        self.assertEqual(steps.told({}, row), {"yourSteps": [
            {"when": "before", "text": CHECK, "state": "done", "note": "They arrive as X"},
            {"when": "after", "text": "Publish it", "why": "w", "state": "open"},
            {"when": "before", "text": "z", "state": "not needed"},
            {"when": "before", "text": "Order it", "state": "open"}]})


class Rows(unittest.TestCase):
    """A backlog in a temporary folder."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "docs" / "backlog" / "product-backlog.json"
        patcher = mock.patch.dict(os.environ,
                                  {"BACKLOG_FACTORY_MACHINE_DIR": folder.name + "/machine"})
        patcher.start()
        self.addCleanup(patcher.stop)
        temporary_work_dir(self)
        core.init(self.path)
        self.cfg = config()

    def factory_here(self):
        store.ensure_dir(self.path)

    def add(self, *found, name="One way to log errors", status="new", obj=None, **kw):
        data = core.load(self.path)
        new = core.add_item(data, name=name, status=status, your_steps=list(found) or None,
                            **kw)["id"]
        if obj is not None:
            core.set_factory(data, new, dict({"stageSince": AT, "attempts": {}}, **obj))
        core.save(self.path, data)
        return new

    def item(self, item_id="BL-001"):
        return core.get_item(core.load(self.path), item_id)

    def close(self, number=1, how="done", note=None, **kw):
        return steps.close(self.path, "BL-001", number, how, note, NOW, "tab", **kw)

    def refused(self, words, act, *a, **kw):
        before = self.path.read_bytes()
        with self.assertRaises(core.BacklogError) as caught:
            act(*a, **kw)
        self.assertIn(words, str(caught.exception))
        self.assertEqual(self.path.read_bytes(), before)


class ActTest(Rows):
    """What the operator does with a step."""

    def test_add_and_close_without_a_factory(self):
        self.add()
        got = steps.add(self.path, "BL-001", "before", CHECK, "It needs the live site", NOW)
        self.assertEqual((got["summary"], got["line"], got["events"]),
                         ("Step 1 is added to BL-001. The build of BL-001 waits for it.",
                          "BL-001: step added", []))
        self.assertEqual(self.item()["yourSteps"],
                         [step(by="operator", why="It needs the live site")])
        got = self.close(note="They arrive")
        self.assertEqual(got["summary"], "Step 1 of BL-001 is done.")
        self.assertEqual(self.item()["yourSteps"][0]["closed"],
                         {"how": "done", "at": AT, "note": "They arrive"})

    def test_the_events_hold_no_word_of_a_step(self):
        self.factory_here()
        self.add()
        added = steps.add(self.path, "BL-001", "after", "Secret words", "Why words", NOW)
        done = self.close(note="Note words")
        self.assertEqual(added["events"], [["step-added", {
            "item": "BL-001", "step": 1, "when": "after", "from": "operator"}]])
        self.assertEqual(done["events"], [["step-closed", {
            "item": "BL-001", "step": 1, "how": "done", "via": "tab"}]])
        self.assertNotIn("words", json.dumps([added["events"], added["line"], done["events"],
                                              done["line"]]))

    def test_what_cannot_be_added(self):
        self.add(step())
        add = lambda *a: steps.add(self.path, "BL-001", *a, None, NOW)
        self.refused("has this step already", add, "after", CHECK.lower())
        self.refused("when must be", add, "soon", "x")
        self.refused("", add, "after", "x" * 201)
        add("all", "Mine")
        self.refused("yours to do already", add, "all", "Mine too")

    def test_a_started_build_a_shipped_item_and_a_discarded_one(self):
        self.add(obj={"stage": "build"})
        with mock.patch("factory_build.started", return_value=True):
            for when in ("before", "all"):
                self.refused("being built already", steps.add, self.path, "BL-001", when, "x",
                             None, NOW)
            steps.add(self.path, "BL-001", "after", "x", None, NOW)
        self.add(status="shipped")
        self.refused("has shipped", steps.add, self.path, "BL-002", "before", "x", None, NOW)
        self.assertIn("You can do it now", steps.add(self.path, "BL-002", "after", "x", None,
                                                     NOW)["summary"])
        self.add(status="discarded")
        self.refused("is discarded", steps.add, self.path, "BL-003", "after", "x", None, NOW)

    def test_ten_is_the_most(self):
        self.add(*[closed(n, text=f"t{n}") for n in range(1, 11)])
        self.refused("10 steps", steps.add, self.path, "BL-001", "after", "x", None, NOW)

    def test_a_step_is_closed_by_its_number_and_its_words(self):
        self.add(step())
        self.refused("has no open step 2", self.close, 2)
        with self.assertRaises(intake.Changed):
            self.close(1, text="other words")
        with self.assertRaises(intake.Changed):
            self.close(7, text=CHECK)
        self.close(1, text=CHECK)
        with self.assertRaises(intake.Changed):
            self.close(1, text=CHECK)

    def test_an_item_that_is_all_theirs(self):
        self.add(step(1, "all", by="operator"))
        self.refused("mark the item as shipped", self.close)
        self.assertEqual(self.close(how="not-needed")["summary"],
                         "The factory can take BL-001 again.")
        steps.add(self.path, "BL-001", "all", "Mine after all", None, NOW)
        self.assertEqual([(s["id"], s["text"]) for s in self.item()["yourSteps"]],
                         [(2, "Mine after all")])

    def test_nothing_is_promised_of_a_build_that_is_not_coming(self):
        self.add(step(1, "all", "Mine", by="operator"), obj={"stage": "build"})
        self.assertEqual(steps.add(self.path, "BL-001", "before", CHECK, None, NOW)["summary"],
                         "Step 2 is added to BL-001. All of BL-001 is yours to do, so no build "
                         "waits for it.")
        self.assertEqual(self.close(2)["summary"], "Step 2 of BL-001 is done.")
        steps.add(self.path, "BL-001", "before", "Order it", None, NOW)
        self.assertEqual(self.close(1, "not-needed")["summary"], "The factory can take BL-001 "
                         "again, once the 1 step before its build is done.")

    def test_the_last_one_lets_the_build_go(self):
        self.add(step(), step(2, text="Order it"), obj={"stage": "build"})
        self.assertEqual(self.close(1)["summary"],
                         "Step 1 of BL-001 is done. 1 more to do before the build.")
        self.assertEqual(self.close(2, "not-needed")["summary"],
                         "Step 2 of BL-001 is not needed. Its build can start now.")

    def test_steps_nobody_can_read_are_left_alone(self):
        self.add()
        with mock.patch.object(core, "load", return_value={"schemaVersion": 14, "items": [
                item("broken")]}):
            self.refused("cannot be read", self.close)


class WaitTest(Rows):
    """No build starts past a step, whatever way the item came to build."""

    def next_item(self, stage="build"):
        handler = {"run": lambda *a, **k: {}, "limit": lambda *a: 60,
                   "validate": lambda *a: [], "next": lambda *a: "verify"}
        found = factory._next_item(self.path, self.cfg, NOW, {stage: handler})
        return found and found["item"]

    def test_the_tick_leaves_a_held_build(self):
        self.factory_here()
        self.add(step(), obj={"stage": "build"})
        self.assertIsNone(self.next_item())
        other = self.add(name="other", priority="low", obj={"stage": "build"})
        self.assertEqual(self.next_item(), other)
        self.close()
        self.assertEqual(self.next_item(), "BL-001")

    REWORK = {"count": 1, "from": "review", "at": AT, "evidence": "x"}

    def tick(self, prepare=lambda *a: None, now=NOW):
        """One tick with a build whose prepare is `prepare`: how many runs it started."""
        self.factory_here()
        cfg = store.load_config(self.path)
        cfg.update(enabled=True, probe=dict(cfg["probe"], enabled=False))
        cfg["stages"]["build"]["mode"] = "report"
        store.save_config(self.path, cfg)
        ran = []

        def runner(spec, on_start=None, on_heartbeat=None):
            ran.append(spec)
            return {"exitCode": 0, "timedOut": False, "durationMs": 1,
                    "result": {"structured_output": {}, "is_error": False}}

        handler = {"prepare": prepare, "result": "structured", "input": lambda *a: {},
                   "validate": lambda *a: [], "next": lambda *a: "verify",
                   "spec": lambda *a: {"prompt": "x", "model": "opus", "maxTurns": 1,
                                       "maxBudgetUsd": 1.0, "timeoutSeconds": 60, "tools": "Read",
                                       "jsonSchema": {"type": "object"},
                                       "cwd": str(self.path.parent)}}
        with mock.patch.object(factory, "_commit"):
            factory.tick(self.path, runner=runner, now=now, stages={"build": handler}, jobs={})
        return len(ran)

    def test_a_step_added_while_the_build_is_prepared_stops_it(self):
        for when in ("before", "all"):
            item_id = self.add(name=when, obj={"stage": "build"})
            self.assertEqual(self.tick(lambda it, *a: steps.add(
                self.path, it["id"], when, CHECK, None, NOW)), 0, when)
            row = self.item(item_id)
            self.assertEqual((row["factory"]["stage"], row["factory"]["attempts"]), ("build", {}))
        runs = store.runs_dir(self.path)
        self.assertEqual(list(runs.iterdir()) if runs.exists() else [], [])

    def test_an_item_that_is_all_theirs_is_not_built_again(self):
        self.add(step(1, "all", by="operator"), obj={"stage": "build", "rework": self.REWORK})
        self.assertEqual(self.tick(), 0)
        self.assertEqual(self.close(how="not-needed")["summary"], "The factory can take BL-001 again.")
        self.assertEqual(self.tick(), 1)

    def test_a_stage_set_aside_is_forgotten_when_its_only_item_waits(self):
        def refuse(*a):
            raise factory.NotNow("fetch", "could not reach the remote")
        self.add(obj={"stage": "build"})
        self.tick(refuse)
        self.assertIn("build", store.load_state(self.path)["notNow"])
        steps.add(self.path, "BL-001", "before", CHECK, None, NOW)
        self.tick(refuse, NOW + timedelta(hours=1))
        self.assertFalse(store.load_state(self.path).get("notNow"))

    def test_the_stages_before_build_go_on(self):
        self.factory_here()
        self.add(step(), obj={"stage": "triage"})
        self.assertEqual(self.next_item("triage"), "BL-001")

    def test_the_way_to_build_does_not_ask_for_steps(self):
        row = item(step(), factory_={"stage": "decide"})
        self.assertEqual(wireframe.target(row["factory"], self.cfg), "build")

    def test_set_stage_says_it(self):
        self.factory_here()
        self.add(step(), step(2, "after", "Publish it"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(factory, "_commit"):
            self.assertEqual(backlog.main(["factory", "set-stage", str(self.path), "BL-001",
                                           "build"]), 0)
        self.assertIn("BL-001 needs one thing from you before it can be built.", out.getvalue())
        self.assertIsNone(self.next_item())

    def test_an_item_that_waits_takes_no_place_and_is_not_selected(self):
        self.add(step())
        self.add(step(1, "all"), name="b")
        self.add(step(1, "after"), name="c")
        self.add(name="d", status="shipped")
        data = core.load(self.path)
        self.assertEqual([i["id"] for i in intake.candidates(data, self.cfg, NOW.date())],
                         ["BL-003"])
        self.add(step(), name="e", obj={"stage": "build"})
        self.add(name="f", obj={"stage": "build"})
        self.add(step(), name="g", obj={"stage": "decide"})
        self.assertEqual(intake.in_factory(core.load(self.path)), 2)


class SettleTest(Rows):
    """The tick's step: an item that is all theirs, and what is left after merging."""

    ASK = {"changed": "Errors are logged one way.", "points": [],
           "after": ["Publish the draft settings in Admin, Debate engine."]}

    def shipped(self, status="shipped", stage="done", after=None, notes=None, *found):
        built = {"docNotes": notes} if notes else {}
        obj = {"stage": stage}
        data = core.load(self.path)
        new = core.add_item(data, name="x", status=status, your_steps=list(found) or None)
        new["factory"] = dict(obj, stageSince=AT, attempts={}, build=built, reviewed={
            "ask": dict(self.ASK, after=after if after is not None else self.ASK["after"])})
        return data

    def settle(self, data=None):
        if data is None:
            return steps.settle(self.path, self.cfg, NOW)
        with mock.patch.object(core, "load", return_value=data), \
                mock.patch.object(core, "save") as save, \
                mock.patch.object(core, "validate", return_value=[]):
            got = steps.settle(self.path, self.cfg, NOW)
        self.saved = save.call_count
        return got

    def test_the_reviews_lines_become_steps_once(self):
        data = self.shipped()
        got = self.settle(data)
        self.assertEqual(got["events"], [["step-added", {
            "item": "BL-001", "step": 1, "when": "after", "from": "review"}]])
        self.assertEqual(got["lines"], ["factory: BL-001 has 1 step left after merging"])
        self.assertEqual(data["items"][0]["yourSteps"],
                         [step(1, "after", self.ASK["after"][0], by="review")])
        self.assertEqual((self.settle(data), self.saved), ({"events": [], "lines": []}, 0))
        data["items"][0]["yourSteps"][0]["closed"] = {"how": "not-needed", "at": AT}
        self.assertEqual(self.settle(data)["lines"], [])        # a closed one stays closed

    def test_the_notes_for_instruction_files_too(self):
        data = self.shipped(after=[], notes=[{"file": "CLAUDE.md", "text": "a"},
                                             {"file": "CLAUDE.md", "text": "b"}])
        self.settle(data)
        found = data["items"][0]["yourSteps"]
        self.assertEqual([(s["text"], s["by"]) for s in found],
                         [("Add 2 notes from the build to CLAUDE.md.", "build")])
        self.assertIn("The pull request holds the words", found[0]["why"])

    def test_only_for_an_item_that_shipped_and_while_on(self):
        for kw in ({"status": "pending"}, {"status": "discarded"}, {"stage": "merge"}):
            with self.subTest(**kw):
                self.assertEqual(self.settle(self.shipped(**kw))["lines"], [])
        self.cfg = config(yourSteps="off")
        self.assertEqual(self.settle(self.shipped())["lines"], [])

    def test_only_while_there_is_room(self):
        data = self.shipped("shipped", "done", ["a", "b"], None,
                            *[closed(n, text=f"t{n}") for n in range(1, 10)])
        self.settle(data)
        self.assertEqual(len(data["items"][0]["yourSteps"]), 10)
        self.assertEqual(self.settle(data)["lines"], [])

    def test_one_that_is_all_theirs_leaves_the_factory_with_the_switch_off_too(self):
        self.factory_here()
        self.cfg = config(yourSteps="off")
        self.add(step(1, "all"), obj={"stage": "triage"})
        got = self.settle()
        self.assertEqual(got["events"], [["yours", {"item": "BL-001",
                                                    "name": "One way to log errors"}]])
        self.assertNotIn("factory", self.item())
        self.assertEqual(self.item()["yourSteps"], [step(1, "all")])
        self.assertEqual(self.settle(), {"events": [], "lines": []})

    def test_not_once_its_build_has_started(self):
        self.factory_here()
        row = item(step(1, "all"), factory_={"stage": "build", "build": {"outcome": "built"}})
        self.assertFalse(steps._leaves(row))
        self.assertTrue(steps._leaves(item(step(1, "all"), factory_={"stage": "build"})))

    def test_the_tick_settles_logs_and_commits(self):
        self.factory_here()
        self.add(step(1, "all"), obj={"stage": "triage"})
        cfg = store.load_config(self.path)
        cfg.update(enabled=True, probe=dict(cfg["probe"], enabled=False))
        store.save_config(self.path, cfg)
        said = []
        with mock.patch.object(factory, "_commit",
                               side_effect=lambda path, lines, *more: said.extend(lines)):
            factory.tick(self.path, runner=mock.Mock(side_effect=AssertionError), now=NOW)
        self.assertEqual(said, ["factory: BL-001 is the operator's, out of the factory"])
        self.assertIn("yours", [e["type"] for e in events.recent(self.path)])


class CarriedTest(Rows):
    def test_a_split_and_a_merge_lose_none(self):
        row = item(step(1), step(2, "after", "Publish it"), closed(3, text="old"),
                   step(4, "all", "Mine"))
        got = steps.carried(row, {}, False, NOW)
        self.assertEqual([(s["when"], s["text"]) for s in got],
                         [("before", CHECK), ("after", "Publish it"), ("after", "Mine")])
        got = steps.carried(row, item(step(7, "after", "publish it")), True, NOW)
        self.assertEqual([(s["id"], s["when"]) for s in got],
                         [(7, "after"), (8, "after"), (9, "after")])

    def test_one_with_the_same_words_comes_before_when_either_does(self):
        there = item(step(1, "after", CHECK.upper()))
        self.assertEqual([(s["id"], s["when"]) for s in steps.carried(item(step(5)), there, False, NOW)],
                         [(1, "before")])
        self.assertEqual([(s["id"], s["when"]) for s in steps.carried(item(step(5)), there, True, NOW)],
                         [(1, "after")])

    def test_one_that_does_not_fit_is_said_and_not_lost(self):
        full = item(*[closed(n, text=f"t{n}") for n in range(1, 11)])
        self.refused("no room for those of BL-001", steps.carried, item(step()), full, False, NOW)
        self.assertEqual(steps.carried(item(closed()), full, False, NOW), steps.on_item(full))


class GroomTest(unittest.TestCase):
    """A groom's steps, in both modes, and what it may not drop."""

    RAW = [{"when": "before", "text": CHECK}, {"when": "after", "text": "Publish it"}, {"bad": 1}]

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "product-backlog.json"
        run = store.runs_dir(self.path) / "r"
        run.mkdir(parents=True)
        (run / "input.json").write_text(json.dumps({"item": item(description="d"), "groomBasis": {
            "item": "0" * 64, "neighbours": "0" * 64, "near": {}}}))

    def next(self, mode="on", verdict="stands", row=None, yourSteps_="on", **over):
        row = row or item(factory_={"stage": "groom", "selectedAt": AT}, description="d", notes="",
                          artifacts=[], dependencies=[], createdAt=AT, updatedAt=AT)
        result = dict({"verdict": verdict, "summary": "Fine.", "evidence": [], "yourSteps": self.RAW},
                      **over)
        ctx = {"cfg": config(mode=mode, yourSteps=yourSteps_), "now": NOW, "run": "r", "root": Path("/nowhere"),
               "data": {"schemaVersion": 14, "items": [row]}, "head": None,
               "backlog_path": self.path}
        return stages.groom_next(row, result, ctx)

    def test_on_writes_them(self):
        got = self.next()
        self.assertEqual([(s["id"], s["when"], s["by"]) for s in got["edits"]["your_steps"]],
                         [(1, "before", "groom"), (2, "after", "groom")])
        self.assertEqual((got["event"][1]["steps"], got["event"][1]["stepsDropped"]), (2, 1))
        self.assertNotIn(CHECK, json.dumps(got["event"]))
        self.assertIn("your_steps", factory.HANDLER_EDITS)
        factory._read_answer(got, "groom")

    def test_with_the_switch_off_nothing_is_asked_and_nothing_is_kept(self):
        for word in ("off", "on"):
            cfg = config(mode="on", yourSteps=word)
            spec = stages.STAGES["groom"]["spec"](item(), cfg, "/r/result.json", {})
            self.assertEqual(("yourSteps" in spec["prompt"],
                              steps.FIELD in spec["jsonSchema"]["properties"]),
                             (word == "on", word == "on"))
        got = self.next(yourSteps_="off")
        self.assertNotIn("your_steps", got.get("edits", {}))
        self.assertNotIn("steps", got["event"][1])

    def test_report_keeps_them_for_the_card(self):
        got = self.next("report")
        self.assertNotIn("your_steps", got.get("edits", {}))
        waiting = got["factory"]["groom"]["pending"]
        self.assertEqual([e["text"] for e in waiting["steps"]], [CHECK, "Publish it"])
        row = item(factory_={"stage": "decide", "stageSince": AT, "review": "groom",
                             "groom": got["factory"]["groom"]})
        notes = " ".join(asks.step_lines(steps.kept(waiting["steps"], row)[0]))
        self.assertIn("It adds a step for you before the build: " + CHECK, notes)
        edits = stages.groom_edits(dict(row, description="d", notes="", artifacts=[],
                                        dependencies=[]), waiting, "2026-12-27")
        self.assertEqual([s["id"] for s in edits["your_steps"]], [1, 2])

    def test_a_card_does_not_promise_a_build_of_an_item_that_is_all_theirs(self):
        for raw, says in (([{"when": "all", "text": "Order it"}],
                           "BL-001 becomes yours to do, and the factory leaves it alone."),
                          (self.RAW, "it goes on to be built")):
            groom = self.next("report", yourSteps=raw)["factory"]["groom"]
            row = item(factory_={"stage": "decide", "stageSince": AT, "groom": groom, "triage": {},
                                 "review": {"at": AT, "reasons": ["groom-pending"]}},
                       description="d", notes="", artifacts=[], dependencies=[])
            self.assertIn(says, asks.card(row)["accept"])

    def test_a_second_groom_is_not_told_of_those_it_replaces(self):
        groom = self.next("report")["factory"]["groom"]
        row = item(closed(9, text="Old"), factory_={"stage": "groom", "groom": groom})
        self.assertEqual([s["text"] for s in steps.told({}, row)["yourSteps"]],
                         ["Old", CHECK, "Publish it"])
        with mock.patch.object(stages, "_commits_since", return_value=[]), \
                mock.patch.object(stages, "current_head", return_value=None):
            seen = stages.groom_input(row, config(mode="report"), {"schemaVersion": 14, "items": [row]},
                                      self.path)
        self.assertEqual([s["text"] for s in seen["yourSteps"]], ["Old"])

    def test_a_row_with_no_room_costs_the_steps_and_not_the_run(self):
        def row(room):
            return item(factory_={"stage": "groom", "selectedAt": AT, "attempts": {}, "triage": {
                "questions": ["q" * (core.FACTORY_MAX_BYTES - room)]}}, description="d", notes="",
                artifacts=[], dependencies=[], createdAt=AT, updatedAt=AT)
        ask = {"proposes": "Do it.", "why": "It helps."}
        got = self.next("report", row=row(1000), ask=ask)
        self.assertNotIn("steps", got["factory"]["groom"]["pending"])
        self.assertEqual((got["event"][1].get("steps"), got["event"][1]["stepsDropped"]), (None, 3))
        got = self.next("report", row=row(2500), ask=ask)       # the ask goes first
        self.assertEqual((got["event"][1].get("steps"), "ask" in got["factory"]["groom"]), (2, False))

    def test_a_verdict_that_ends_the_item_brings_none(self):
        got = self.next(verdict="retire", evidence=[{"kind": "file", "ref": "a", "shows": "b"}])
        self.assertNotIn(CHECK, json.dumps(got))

    def test_an_item_with_the_operators_own_step_is_not_dropped(self):
        row = item(step(by="operator"), factory_={}, notes="")
        with mock.patch("factory_noticed.untouched", return_value=True):
            self.assertFalse(stages._drops(row, "retire", {"items": [row]}))
            self.assertTrue(stages._drops(item(step(), factory_={}, notes=""), "retire",
                                          {"items": [row]}))


class SaidTest(Rows):
    """The same on every surface, and a step's words on Telegram at full detail only."""

    def like(self, detail="full", **state):
        cfg = config()
        cfg["notify"]["detail"] = detail
        return notify.status_like(core.load(self.path), cfg, state, "news")

    def fill(self):
        self.add(step(), step(2, text="Order it\u2019s part"), obj={"stage": "build"})
        self.add(step(1, "after", "Publish it"), name="b", status="shipped", priority="low")
        self.add(step(1, "all", "Point the name at it"), name="c", priority="low")
        self.add(step(), name="d", obj={"stage": "triage"})

    def test_the_list(self):
        self.fill()
        got = steps.listed(core.load(self.path))
        self.assertEqual(got["count"], 5)
        self.assertEqual([(g["when"], g["title"], [(s["item"], s["id"]) for s in g["steps"]])
                          for g in got["groups"]],
                         [("before", "Holding up a build", [("BL-001", 1), ("BL-001", 2),
                                                            ("BL-004", 1)]),
                          ("after", "Left after merging", [("BL-002", 1)]),
                          ("all", "Yours to do", [("BL-003", 1)])])
        self.assertEqual(steps.listed({"items": []}), {"count": 0, "groups": []})

    def test_one_message_when_a_build_starts_to_wait(self):
        self.fill()
        got = notify.alerts(self.like())
        self.assertEqual(got, {"step:BL-001:2": (
            "news: BL-001 needs 2 things from you before it can be built.\n"
            f"- {CHECK}\n- Order it\u2019s part\n"
            "Tick it off in the Factory tab once it is done.")})
        got = notify.alerts(self.like("minimal"))
        self.assertEqual(got, {"step:BL-001:2": (
            "BL-001 needs 2 things from you before it can be built.\n"
            "Tick it off in the Factory tab once it is done.")})

    def plan(self, said, detail="full"):
        cfg = config()
        cfg["notify"]["detail"] = detail
        state = {"notified": {"alerts": {key: AT for key in said}}}
        return [(a["do"], a["key"]) for a in notify.plan(core.load(self.path), cfg, state, NOW)
                if str(a["key"]).startswith("step:")]

    def test_it_is_said_once_and_again_only_for_a_new_one(self):
        self.add(step(), step(2, text="b"), obj={"stage": "build"})
        self.assertEqual(self.plan([]), [("send", "step:BL-001:2")])
        self.assertEqual(self.plan(["step:BL-001:2"]), [])
        self.close(2)                               # one of two: nothing new to say
        self.assertEqual(self.plan(["step:BL-001:2"]), [])
        steps.add(self.path, "BL-001", "before", "c", None, NOW)
        self.assertEqual(self.plan(["step:BL-001:2"]),
                         [("forget", "step:BL-001:2"), ("send", "step:BL-001:3")])
        self.close(1)
        self.close(3)
        self.assertEqual(self.plan(["step:BL-001:3"]), [("forget", "step:BL-001:3")])
        self.assertEqual(notify._alert_item("step:BL-001:3"), "BL-001")

    def test_a_message_always_fits(self):
        self.add(*[step(n, text=chr(0x1F600 + n) * 200) for n in range(1, 11)], obj={"stage": "build"})
        [text] = [t for k, t in notify.alerts(self.like(), "full").items() if k.startswith("step:")]
        self.assertLessEqual(notify.units(text), notify.MESSAGE_MAX)

    def test_the_digest(self):
        self.fill()
        found = [{"type": "yours", "item": "BL-005", "name": "The name\n- forged"}]
        full = notify.digest_text("news", self.like(), found, "full")
        self.assertIn("- 5 things only you can do: BL-001, BL-004, BL-002 and 1 more.", full)
        self.assertIn("- BL-005 The name - forged is yours to do: only you can do it, so the "
                      "factory leaves it alone.", full)
        self.assertNotIn(CHECK, full)
        small = notify.digest_text("news", self.like("minimal"), found, "minimal")
        self.assertIn("5 things only you can do", small)
        self.assertIn("1 item found to be yours to do", small)
        self.assertNotIn("BL-", small)

    def test_the_digest_without_any_says_nothing_new(self):
        for detail in ("full", "minimal"):
            text = notify.digest_text("news", self.like(detail), [], detail)
            self.assertNotIn("only you can do", text)
            self.assertNotIn("yours to do", text)

    def test_the_status_and_the_board(self):
        self.fill()
        self.factory_here()
        got = factory.status(self.path, NOW)
        self.assertEqual(got["steps"], steps.listed(core.load(self.path)))
        self.assertIs(got["board"]["build"][0]["held"], True)
        self.assertNotIn("held", got["board"]["triage"][0])
        self.assertIn(f"steps: 5 things only you can do; see: backlog.py steps {self.path}",
                      backlog._factory_lines(got, self.path))

    def test_no_sentence_holds_a_factory_word(self):
        said = " ".join([*asks.STEPS.values(), asks.LEFT_NOTES, *(t for _, t in steps.GROUPS)])
        for word in asks.FACTORY_WORDS:
            self.assertNotRegex(said.lower(), rf"\b{word}\b")

    def test_the_pull_request_names_the_items_own_steps_once(self):
        row = item(step(1, "after", "Publish it"), step(2, "before", "x"), closed(3, when="after",
                                                                                  text="old"),
                   factory_={"stage": "merge", "build": {}})
        self.assertEqual(asks._after(row, config(), {}, {"after": ["publish IT", "Tell them"]}),
                         ["Publish it", "Tell them"])


class CliTest(Rows):
    def run_(self, *args, code=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            got = backlog.main([str(a) for a in args])
        self.assertEqual(got, code, err.getvalue())
        return (out if code == 0 else err).getvalue()

    def test_a_project_without_a_factory(self):
        self.run_("add", self.path, "--name", "Log errors", "--before", CHECK, "--after", "Tell them",
                  "--after", "Look twice")
        self.assertEqual([(s["id"], s["when"], s["by"]) for s in self.item()["yourSteps"]],
                         [(1, "before", "operator"), (2, "after", "operator"),
                          (3, "after", "operator")])
        self.assertEqual(self.run_("steps", self.path),
                         f"Holding up a build:\n  BL-001 step 1: {CHECK}\n")
        with mock.patch.object(factory, "_commit") as commit:
            self.assertEqual(self.run_("step", self.path, "BL-001", "--done", "1", "--note", "ok"),
                             "Step 1 of BL-001 is done.\n")
            self.assertFalse(commit.called)
        self.assertFalse(store.factory_dir(self.path).exists())
        self.assertEqual(self.run_("steps", self.path), "nothing only you can do right now\n")
        text = self.run_("steps", self.path, "BL-001")
        self.assertIn(f"step 1 (before the build, done): {CHECK}\n      note: ok", text)
        self.assertIn("step 2 (after merging, to do): Tell them", text)
        self.assertEqual(json.loads(self.run_("steps", self.path, "--json")),
                         {"count": 0, "groups": []})

    def test_one_items_list_agrees_with_its_status(self):
        self.add(step(1, "all"), step(2), step(3, "after", "Tell them"), status="shipped")
        text = self.run_("steps", self.path, "BL-001")
        for said in ("step 1 (all of the item, done)", "step 2 (before the build, never ticked off)",
                     "step 3 (after merging, to do)"):
            self.assertIn(said, text)
        self.add(step(), status="discarded")
        self.assertIn("not needed any more", self.run_("steps", self.path, "BL-002"))
        self.run_("add", self.path, "--name", "x", "--status", "discarded", "--after", "y", code=1)

    def test_with_a_factory_it_logs_and_commits(self):
        self.factory_here()
        self.add()
        with mock.patch.object(factory, "_commit") as commit:
            self.run_("step", self.path, "BL-001", "--mine", "Order the part", "--why", "It costs")
        self.assertEqual(commit.call_args.args[1], ["BL-001: step added"])
        self.assertEqual(events.recent(self.path)[0]["type"], "step-added")

    def test_what_is_refused(self):
        self.add(step())
        self.assertIn("--note goes with", self.run_("step", self.path, "BL-001", "--after", "x",
                                                    "--note", "n", code=1))
        self.assertIn("--why goes with", self.run_("step", self.path, "BL-001", "--done", "1",
                                                   "--why", "n", code=1))
        self.assertIn("no open step 4", self.run_("step", self.path, "BL-001", "--done", "4",
                                                  code=1))
        for flags in (["--mine", "a", "--mine", "b"], ["--before", "a", "--after", "A"],
                      ["--status", "shipped", "--before", "a"]):
            self.run_("add", self.path, "--name", "n", *flags, code=1)
        self.assertEqual(len(core.load(self.path)["items"]), 1)

    def test_a_steps_words_cannot_move_the_terminal(self):
        lines = backlog._steps_lines({"count": 1, "groups": [{"when": "before", "title": "T",
            "steps": [dict(step(text="a\x1b[2Jb\nforged", why="c\rd"), item="BL-001")]}]})
        self.assertFalse(any(c in "".join(lines) for c in "\x1b\n\r"))


class TabTest(unittest.TestCase):
    """The page says the same, and its filter agrees with what can be done now."""

    def cases(self):
        rows = [step(1), step(2, "after", "b"), step(3, "all", "c"), closed(4), closed(5, when="after")]
        return [item(*[s for n, s in enumerate(rows) if mask >> n & 1], status=status)
                for mask in range(32) for status in core.STATUSES]

    def test_what_has_buttons_is_what_is_due(self):
        cases = self.cases()
        for row, view in zip(cases, run_tab(["stepsView"], "stepsView(c)", cases)):
            self.assertEqual([r["id"] for r in view["rows"] if r["actions"]],
                             [s["id"] for s in steps.due(row)], row)
            self.assertEqual([r["id"] for r in view["rows"] if r["open"]],
                             [s["id"] for s in steps.open_steps(row)], row)
            self.assertEqual(any("done" in r["actions"] for r in view["rows"] if r["when"] == "all"),
                             False)

    def test_the_filter_shows_the_same_items(self):
        cases = self.cases()
        got = run_tab(["applyFilters"],
                      "applyFilters([c], {needsYou: true, statuses: ['new'], today: '2026-01-01'}).length",
                      cases)
        self.assertEqual([bool(n) for n in got], [bool(steps.due(row)) for row in cases])


if __name__ == "__main__":
    unittest.main()
