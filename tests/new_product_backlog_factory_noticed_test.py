"""Work a build or a review noticed and did not do (factory_noticed.py): what
is kept of a run's entries, how they become items of the backlog, and what is
different about such an item. No model, no network, no real folder."""
import copy
import json
import os
import random
import re
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

os.environ["BACKLOG_FACTORY_NO_REAL_RUNS"] = "1"        # before the factory is imported

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))     # support

import core  # noqa: E402
import factory  # noqa: E402
import factory_asks as asks  # noqa: E402
import factory_build as build  # noqa: E402
import factory_events as events  # noqa: E402
import factory_intake as intake  # noqa: E402
import factory_merge as merge  # noqa: E402
import factory_note as note  # noqa: E402
import factory_noticed as noticed  # noqa: E402
import factory_notify as notify  # noqa: E402
import factory_review as review  # noqa: E402
import factory_stages as stages  # noqa: E402
import factory_store as store  # noqa: E402
from support import git_project, run_tab, temporary_work_dir  # noqa: E402
import support  # noqa: E402

NOW = datetime(2026, 12, 27, 9, 0, tzinfo=timezone.utc)
AT = store.iso(NOW)
ORIGIN = {"by": "factory", "item": "BL-001", "from": "build", "at": AT, "text": "h" * 12}
FILLED = ("build", "build_full", "review", "build_agents/explorer", "build_agents/architect",
          "build_agents/implementer", "build_agents/reviewer")


def found(name="The export drops the last row", kind="defect", **over):
    """An entry as a run writes it."""
    return dict({"kind": kind, "name": name, "problem": "The file ends one row early.",
                 "where": ["src/export.py"], "seen": "Read in the loop's bound.",
                 "whyNot": "This change touches the import only."}, **over)


def held(name="The export drops the last row", kind="defect", who="build", **over):
    """An entry as a row holds it."""
    return dict(found(name, kind), **{"from": who, "run": "run-1"}, **over)


def config(mode="on", build_mode="on", **limits):
    cfg = copy.deepcopy(store.DEFAULT_CONFIG)
    cfg["stages"]["build"]["mode"] = build_mode
    cfg["stages"]["build"]["noticed"].update(mode=mode, **limits)
    return cfg


def yes(path):
    return True


class RecordTest(unittest.TestCase):
    """What core stores, and the version it needs."""

    def data(self, **over):
        data = {"schemaVersion": 1, "items": []}
        core.add_item(data, name="mine")
        data["items"][0].update(over)
        return data

    def with_row(self, value):
        data = self.data()
        core.set_factory(data, "BL-001", {"stage": "verify", "stageSince": AT, "attempts": {},
                                          "noticed": value})
        return data

    def test_only_an_origin_moves_the_file(self):
        data = {"schemaVersion": 1, "items": []}
        core.add_item(data, name="mine")
        self.assertEqual(data["schemaVersion"], 1)
        core.add_item(data, name="found", origin=ORIGIN)
        self.assertEqual(data["schemaVersion"], 13)
        core.edit_item(data, "BL-002", name="renamed", priority="high")
        self.assertEqual(data["items"][1]["origin"], ORIGIN)
        self.assertEqual(list(data["items"][1])[-1], "origin")
        self.assertEqual(core.validate(data), [])

    def test_an_older_file_with_either_is_refused_by_the_versions_sentence(self):
        needs = "schemaVersion: must be 13 when an item has origin or a factory object has noticed"
        self.assertEqual(core.validate(dict(self.data(origin=ORIGIN), schemaVersion=12)), [needs])
        self.assertEqual(core.validate(dict(self.with_row([held()]), schemaVersion=12)), [needs])
        self.assertEqual(self.with_row([held()])["schemaVersion"], 13)

    def test_each_wrong_part_of_an_origin_is_refused(self):
        wrong = {"by": "operator", "item": "7", "from": "groom", "at": "", "text": "x" * 65}
        for key, value in wrong.items():
            for bad in (value, None, 5, []):
                with self.subTest(key=key, bad=bad):
                    data = dict(self.data(origin=dict(ORIGIN, **{key: bad})), schemaVersion=13)
                    self.assertEqual(len(core.validate(data)), 1, core.validate(data))
        for bad in (None, "x", [], {}, dict(ORIGIN, more=1)):
            self.assertTrue(core.validate(dict(self.data(origin=bad), schemaVersion=13)))

    def test_each_wrong_part_of_an_entry_is_refused(self):
        wrong = {"kind": "wish", "name": "x" * 121, "problem": "a\nb", "where": [], "seen": "",
                 "whyNot": "x" * 301, "from": "groom", "run": None, "item": "7",
                 "skipped": "because"}
        for key, value in wrong.items():
            with self.subTest(key=key):
                with self.assertRaises(core.BacklogError) as caught:
                    self.with_row([dict(held(), **{key: value})])
                self.assertIn("noticed[0]", str(caught.exception))
        for bad in ([], [held()] * 7, "x", [None], [held(item="BL-002", skipped="repeat")],
                    [held(where=["a"] * 4)], [held(more=1)]):
            with self.assertRaises(core.BacklogError):
                self.with_row(bad)
        self.with_row([held(item="BL-002"), held("b", skipped="open-limit")])


class SettingsTest(unittest.TestCase):
    def test_a_config_from_before_gets_the_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "product-backlog.json"
            core.init(path)
            store.ensure_dir(path)
            old = copy.deepcopy(store.DEFAULT_CONFIG)
            del old["stages"]["build"]["noticed"]
            store.config_path(path).write_text(json.dumps(old))
            self.assertEqual(store.load_config(path)["stages"]["build"]["noticed"],
                             {"mode": "on", "perItem": 3, "openMax": 15})
            old["stages"]["build"]["noticed"] = {"perItem": 1}
            store.config_path(path).write_text(json.dumps(old))
            self.assertEqual(store.load_config(path)["stages"]["build"]["noticed"],
                             {"mode": "on", "perItem": 1, "openMax": 15})

    def test_bad_values_are_refused(self):
        for bad in (dict(mode="report"), dict(perItem=0), dict(perItem=7), dict(perItem=True),
                    dict(openMax=0), dict(openMax=101), dict(openMax="3")):
            with self.subTest(bad=bad):
                cfg = config()
                cfg["stages"]["build"]["noticed"].update(bad)
                self.assertEqual(len(store.validate_config(cfg)), 1)

    def test_on_needs_the_switch_and_builds(self):
        for mode, build_mode, on in (("on", "on", True), ("on", "report", True),
                                     ("on", "off", False), ("off", "on", False)):
            self.assertIs(store.noticed_on(config(mode, build_mode)), on)
        for odd in (None, [], {}, {"stages": None}, {"stages": {"build": {"mode": "on"}}}):
            self.assertIs(store.noticed_on(odd), False)
            self.assertEqual(store.noticed_limits(odd), (3, 15))


class PromptTest(unittest.TestCase):
    def test_every_field_and_limit_is_named_where_it_is_asked_for(self):
        for name in ("build", "build_full", "review"):
            text = " ".join(stages.filled(name, "notes", True).split())
            for word in ("`noticed`", "`backlogItems`", "`noticedBefore`", "which may be public",
                         *(f"`{key}`" for key in noticed.KEYS),
                         *(f"`{kind}`" for kind in core.NOTICED_KINDS)):
                self.assertIn(word, text, name)
            for most in (core.NOTICED_NAME_MAX, core.NOTICED_PROBLEM_MAX, core.NOTICED_SEEN_MAX):
                self.assertIn(str(most), text, name)
        self.assertEqual(set(noticed.SCHEMA["items"]["properties"]), set(noticed.KEYS))
        self.assertEqual((core.NOTICED_RUN_MAX, core.NOTICED_WHERE_MAX), (3, 3))

    def test_with_the_switch_off_no_prompt_speaks_of_it(self):
        for name in FILLED:
            for mode in store.INSTRUCTION_MODES:
                off, on = stages.filled(name, mode), stages.filled(name, mode, True)
                self.assertNotIn("noticed", off, name)
                self.assertNotIn("backlogItems", off, name)
                self.assertNotIn(stages.NOTICED_MARK, off + on, name)
                self.assertGreater(len(on), len(off), name)

    def test_the_schema_has_the_field_only_while_it_is_on_and_no_limit(self):
        for whole in (build.BUILD_SCHEMA, review.REVIEW_SCHEMA):
            self.assertIs(noticed.schema(whole, config("off")), whole)
            self.assertIs(noticed.schema(whole, config("on", "off")), whole)
            asked = noticed.schema(whole, config())
            self.assertEqual(asked["properties"][noticed.FIELD], noticed.SCHEMA)
            self.assertNotIn(noticed.FIELD, whole["properties"])
            self.assertNotIn(noticed.FIELD, asked.get("required", []))
        text = json.dumps(noticed.SCHEMA)
        for word in ("max", "min", "enum", "required", "additional"):
            self.assertNotIn(word, text)

    def test_a_prompt_whose_marks_and_parts_differ_is_refused(self):
        with mock.patch.object(stages, "_parts", return_value={"review": [["one"]]}), \
                self.assertRaises(ValueError):
            stages.filled("review", "notes", True)


class KeptTest(unittest.TestCase):
    def kept(self, *raw, there=yes, names=()):
        return noticed.kept(list(raw), there, names)

    def test_a_good_entry_is_kept_as_it_is(self):
        self.assertEqual(self.kept(found()), ([found()], 0))
        self.assertEqual(noticed.kept(None, yes), ([], 0))
        self.assertEqual(self.kept(), ([], 0))

    def test_a_part_that_is_missing_or_wrong_costs_that_entry_only(self):
        for key in noticed.KEYS:
            short = found()
            del short[key]
            self.assertEqual(self.kept(short, found("b")), ([found("b")], 1), key)
        for bad in (dict(kind="wish"), dict(kind=[]), dict(name="x" * 121), dict(problem="a\nb"),
                    dict(seen="a\x07b"), dict(whyNot="   "), dict(name=5), dict(where="src/a.py"),
                    dict(where=[]), dict(problem="x" * 401), dict(more=1),
                    dict(seen="a\ud800b"), dict(problem=stages.BRIEF_CLOSE)):
            with self.subTest(bad=bad):
                self.assertEqual(self.kept(found(**bad), found("b")), ([found("b")], 1))
        for bad in (None, 5, "x", [], {}):
            self.assertEqual(self.kept(bad, found()), ([found()], 1))
        for bad in ("x", 5, {}, {"a": 1}, True):
            self.assertEqual(noticed.kept(bad, yes), ([], 1))

    def test_a_file_that_is_not_there_is_left_out_and_none_left_costs_the_entry(self):
        entry = found(where=["gone.py", "./src/export.py", "src/export.py", "/etc/passwd", "../x"])
        there = {"src/export.py"}.__contains__
        self.assertEqual(self.kept(entry, there=there), ([found()], 0))
        self.assertEqual(self.kept(found(where=["gone.py"]), there=there), ([], 1))
        many = [f"src/{n}.py" for n in range(5)]
        self.assertEqual(self.kept(found(where=many))[0][0]["where"], many[:3])

    def test_three_of_a_run_and_the_defects_first(self):
        entries, dropped = self.kept(found("a", "gap"), found("b", "gap"), found("c"), found("d"))
        self.assertEqual(([e["name"] for e in entries], dropped), (["c", "d", "a"], 1))

    def test_a_name_that_is_taken_is_left_out_whatever_its_case_and_spacing(self):
        self.assertEqual(self.kept(found(), names=["the EXPORT  drops the last row"]), ([], 1))
        self.assertEqual(self.kept(found("One"), found("one "), names=[None, 5]),
                         ([found("One")], 1))

    def test_core_takes_whatever_is_kept_and_nothing_raises(self):
        rng = random.Random(4)
        texts = [None, 5, "", "x", "a\nb", "x" * 500, "```", "\u200b", ["x"], "BL-001 <img>"]
        for n in range(400):
            raw = [rng.choice([None, "x", {key: rng.choice(texts + [["a.py"], ["a.py", 5]])
                                           for key in noticed.KEYS},
                               dict(found(rng.choice(["a", "b", "c", "d"]),
                                          rng.choice(["gap", "defect"])),
                                    **{rng.choice(noticed.KEYS): rng.choice(texts)})])
                   for _ in range(rng.randrange(6))]
            entries, dropped = noticed.kept(raw, yes)
            self.assertEqual(len(entries) + dropped, len(raw))
            if entries:
                self.assertEqual(core._validate_noticed(
                    [dict(e, **{"from": "build", "run": "r"}) for e in entries], ""), [])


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
        core.init(self.path)
        store.ensure_dir(self.path)
        self.run_dir = store.runs_dir(self.path) / "run-1"
        self.run_dir.mkdir(parents=True)
        self.cfg = config()

    def data(self):
        return core.load(self.path)

    def add(self, name="Add an import", status="new", **kw):
        data = self.data()
        new = core.add_item(data, name=name, status=status, **kw)["id"]
        core.save(self.path, data)
        return new

    def item(self, item_id):
        return core.get_item(self.data(), item_id)

    def shipped(self, *entries, stage="done", status="shipped", name="Add an import"):
        """An item at `stage` whose row holds `entries`."""
        new = self.add(name)
        data = self.data()
        core.edit_item(data, new, status=status)
        core.set_factory(data, new, {"stage": stage, "stageSince": AT, "attempts": {},
                                     "noticed": list(entries)})
        core.save(self.path, data)
        return new

    def ctx(self):
        return {"cfg": self.cfg, "backlog_path": self.path, "run": "run-1", "now": NOW}


class OntoTest(Rows):
    def onto(self, entries, dropped=0, item=None, who="build", answer=None):
        store.write_json(self.run_dir / noticed.FILE, {"entries": entries, "dropped": dropped})
        answer = answer or {"stage": "verify", "factory": {"build": {}}, "events": [["built", {}]]}
        return noticed.onto(item or {"id": "BL-001", "name": "x", "factory": {}}, answer,
                            self.ctx(), who)

    def test_the_entries_and_the_event(self):
        got = self.onto([found()], 2)
        self.assertEqual(got["factory"]["noticed"], [held()])
        self.assertEqual(got["events"], [["built", {}], ["noticed", {
            "run": "run-1", "from": "build", "kept": 1, "dropped": 2}]])
        self.assertEqual(got["stage"], "verify")

    def test_nothing_noticed_changes_nothing(self):
        answer = {"stage": "verify", "factory": {}, "events": []}
        self.assertIs(self.onto([], answer=answer), answer)
        (self.run_dir / noticed.FILE).unlink()
        self.assertIs(noticed.onto({"id": "BL-001"}, answer, self.ctx(), "build"), answer)
        for odd in ("x", "[]", '{"entries": 5, "dropped": 0}', '{"entries": [], "dropped": "x"}'):
            (self.run_dir / noticed.FILE).write_text(odd)
            self.assertIs(noticed.onto({"id": "BL-001"}, answer, self.ctx(), "build"), answer)
        self.cfg = config("off")
        self.assertIs(self.onto([found()], answer=answer), answer)

    def test_what_the_row_holds_stays_first_and_six_is_the_most(self):
        row = [held(f"n{n}") for n in range(4)]
        item = {"id": "BL-001", "name": "x", "factory": {"noticed": row}}
        got = self.onto([found("N0"), found("a"), found("b"), found("c")], item=item, who="review")
        self.assertEqual([e["name"] for e in got["factory"]["noticed"]],
                         ["n0", "n1", "n2", "n3", "a", "b"])
        self.assertEqual(got["factory"]["noticed"][-1]["from"], "review")
        self.assertEqual(got["events"][-1][1]["dropped"], 2)
        self.assertEqual(len(row), 4)

    def test_a_later_answer_takes_the_place_of_the_same_kinds_unsettled_entries(self):
        row = [held("old"), held("fixed"), held("seen", who="review"), held("in", item="BL-009"),
               held("out", skipped="repeat")]
        item = {"id": "BL-001", "name": "x", "factory": {"noticed": row}}
        self.assertEqual(noticed.before(item, "build"), [found("old"), found("fixed")])
        self.assertEqual(noticed.before(item, "review"), [found("seen")])

        def answered(entries, who="build", replaces=True, item=item):
            store.write_json(self.run_dir / noticed.FILE,
                             {"entries": entries, "dropped": 0, "replaces": replaces})
            return noticed.onto(item, {"stage": "verify", "factory": {}}, self.ctx(), who)
        got = answered([found("old")])
        self.assertEqual([e["name"] for e in got["factory"]["noticed"]],
                         ["seen", "in", "out", "old"])
        self.assertEqual(got["events"][-1][1], {"run": "run-1", "from": "build", "kept": 1,
                                                "dropped": 0, "replaced": 2})
        got = answered([], who="review")
        self.assertEqual([e["name"] for e in got["factory"]["noticed"]],
                         ["old", "fixed", "in", "out"])
        # Nothing is left: the record goes from the row.
        only = {"id": "BL-001", "name": "x", "factory": {"noticed": [held("fixed")]}}
        self.assertIsNone(answered([], item=only)["factory"]["noticed"])
        # A blocked build, or an answer with no list, leaves them where they are.
        self.assertNotIn("events", answered([], replaces=False))
        self.assertEqual(len(answered([found("new")], replaces=False)["factory"]["noticed"]), 6)

    def test_a_row_that_is_nearly_full_loses_the_entries_and_never_the_answer(self):
        left = 100 + 2 * noticed._size(held("a"))       # the keys around them, and two entries
        item = {"id": "BL-001", "name": "x", "factory": {
            "lastError": "x" * (core.FACTORY_MAX_BYTES - noticed.ROOM - left)}}
        got = self.onto([found("a"), found("b"), found("c")], item=item)
        self.assertEqual([e["name"] for e in got["factory"]["noticed"]], ["a", "b"])
        item["factory"]["lastError"] = "x" * (core.FACTORY_MAX_BYTES - noticed.ROOM)
        got = self.onto([found("a")], item=item)
        self.assertNotIn("noticed", got["factory"])
        self.assertEqual(got["events"][-1][1], {"run": "run-1", "from": "build", "kept": 0,
                                                "dropped": 1})


class ShedTest(Rows):
    """What earlier runs noticed never costs a later run's result."""

    def test_a_result_the_row_has_no_room_for_beside_them_goes_on_without_them(self):
        big = [held(f"n{n}", problem="p" * 400, seen="s" * 300, whyNot="w" * 300)
               for n in range(5)]
        for entries, left in ((big, None), (big + [held("in", item="BL-009")], ["in"])):
            with self.subTest(left=left):
                a = self.shipped(*entries, stage="triage", status="new", name=f"x{left}")

                def step(item, result):
                    return {"stage": "questions", "factory": {"concern": "c" * 400},
                            "edits": {"notes": "Sized."}, "event": ["triaged", {}]}
                row = self.item(a)["factory"]           # it fits, and the answer does not
                with mock.patch.object(core, "FACTORY_MAX_BYTES", noticed._size(row) + 50):
                    work = {"stage": "triage", "item": a, "runId": "run-1",
                            "handler": {"next": step}}
                    outcome, error, note_ = factory._settle(self.path, self.cfg, work, "ok", None,
                                                            {}, NOW)
                self.assertEqual((outcome, error), ("ok", None))
                now = self.item(a)
                self.assertEqual((now["factory"]["stage"], now["notes"]), ("questions", "Sized."))
                self.assertEqual([e["name"] for e in noticed.on_row(now)], left or [])
                self.assertIn(("noticed", {"run": "run-1", "from": "triage", "kept": 0,
                                           "dropped": 5}), note_[3])

    def test_with_none_to_leave_out_it_is_refused_as_ever(self):
        self.assertEqual(noticed.shed({"stage": "build"}), ({"stage": "build"}, 0))
        done = {"stage": "done", "noticed": [held(item="BL-009")]}
        self.assertEqual(noticed.shed(done), (done, 0))


class SettleTest(Rows):
    def settle(self):
        return noticed.settle(self.path, self.cfg, NOW)

    def test_a_shipped_item_brings_new_items_in_one_save(self):
        a = self.shipped(held("Gap", "gap"), held())
        got = self.settle()
        self.assertEqual(got["lines"], [f"factory: BL-002, BL-003 added, noticed in {a}"])
        self.assertEqual(got["events"], [
            ["noticed-added", {"item": "BL-002", "source": a, "from": "build", "kind": "defect",
                               "name": "The export drops the last row"}],
            ["noticed-added", {"item": "BL-003", "source": a, "from": "build", "kind": "gap",
                               "name": "Gap"}]])
        new = self.item("BL-002")
        self.assertEqual((new["name"], new["priority"], new["status"], new["notes"]),
                         ("The export drops the last row", "medium", "new", ""))
        self.assertEqual(new["description"], (
            "The file ends one row early.\n\nWhere: src/export.py\n"
            "How it was seen: Read in the loop's bound.\n"
            "Why it was not done then: This change touches the import only.\n\n"
            f'Noticed by the factory while building {a}, "Add an import".'))
        self.assertEqual({k: new["origin"][k] for k in ("by", "item", "from", "at")},
                         {"by": "factory", "item": a, "from": "build", "at": AT})
        self.assertNotIn("factory", new)
        self.assertEqual(self.item("BL-003")["priority"], "low")
        self.assertTrue(noticed.untouched(new))
        self.assertEqual([e.get("item") for e in self.item(a)["factory"]["noticed"]],
                         ["BL-003", "BL-002"])
        before = self.path.read_bytes()
        self.assertEqual(self.settle(), {"events": [], "lines": []})
        self.assertEqual(self.path.read_bytes(), before)

    def test_only_an_item_that_shipped_through_the_factory_and_only_while_on(self):
        self.shipped(held(), stage="merge", status="pending")
        self.shipped(held("b"), stage="merge")
        self.assertEqual(self.settle()["lines"], [])
        self.shipped(held("c"))
        self.cfg = config("off")
        self.assertEqual(self.settle()["lines"], [])
        self.cfg = config("on", "off")
        self.assertEqual(self.settle()["lines"], [])
        self.cfg = config()
        self.assertEqual(len(self.settle()["lines"]), 1)

    def test_a_dead_save_adds_nothing_and_the_next_tick_adds_once(self):
        self.shipped(held())
        with mock.patch.object(core, "save", side_effect=OSError("disk")), \
                self.assertRaises(OSError):
            self.settle()
        self.assertEqual(len(self.data()["items"]), 1)
        self.settle()
        self.settle()
        self.assertEqual(len(self.data()["items"]), 2)

    def skipped(self, item_id):
        return [e.get("skipped", e.get("item")) for e in self.item(item_id)["factory"]["noticed"]]

    def test_the_limit_of_one_item(self):
        self.cfg = config(perItem=2)
        a = self.shipped(held("a", "gap"), held("b", who="review"), held("c"))
        got = self.settle()
        self.assertEqual(self.skipped(a), ["per-item", "BL-003", "BL-002"])
        self.assertEqual(got["events"][-1], ["noticed-skipped", {
            "item": a, "count": 1, "why": {"per-item": 1}}])

    def test_the_limit_of_open_items_and_it_is_not_tried_again(self):
        self.cfg = config(openMax=1)
        a = self.shipped(held("a"), held("b"))
        self.settle()
        self.assertEqual(self.skipped(a), ["BL-002", "open-limit"])
        data = self.data()
        core.edit_item(data, "BL-002", status="shipped")
        core.save(self.path, data)
        self.assertEqual(self.settle(), {"events": [], "lines": []})

    def test_a_repeat_of_an_open_or_discarded_item_but_not_of_a_shipped_one(self):
        self.add("ONE")
        self.add("two")
        data = self.data()
        core.edit_item(data, "BL-002", status="discarded")
        core.save(self.path, data)
        self.shipped(held("three", item="BL-001"), name="three")
        a = self.shipped(held("one"), held("Two"), held("Three"))
        self.settle()
        self.assertEqual(self.skipped(a), ["repeat", "repeat", "BL-005"])

    def test_what_core_refuses_is_passed_over(self):
        a = self.shipped(held())
        with mock.patch.object(core, "add_item", side_effect=core.BacklogError("no")):
            got = self.settle()
        self.assertEqual((self.skipped(a), got["lines"]), (["refused"], []))

    def test_the_tick_adds_logs_and_commits_them(self):
        a = self.shipped(held())
        cfg = store.load_config(self.path)
        cfg.update(enabled=True, probe=dict(cfg["probe"], enabled=False))
        cfg["stages"]["build"]["mode"] = "on"
        store.save_config(self.path, cfg)
        said = []
        with mock.patch.object(factory, "_commit",
                               side_effect=lambda path, lines, *more: said.extend(lines)):
            factory.tick(self.path, runner=mock.Mock(side_effect=AssertionError), now=NOW)
        self.assertIn(f"factory: BL-002 added, noticed in {a}", said)
        self.assertIn("noticed-added", [e["type"] for e in events.recent(self.path)])


class OriginTest(Rows):
    """What is different about an item the factory proposed itself."""

    def proposed(self, name="Found", **kw):
        text = kw.pop("description", "A gap.")
        return self.add(name, description=text,
                        origin=noticed.origin("BL-001", "build", name, text, NOW), **kw)

    def test_untouched_until_somebody_changes_the_text(self):
        a = self.proposed()
        self.assertTrue(noticed.untouched(self.item(a)))
        for change, same in ((dict(priority="high", notes="x", dependencies=[]), True),
                             (dict(description=stages.with_brief("A gap.", stages.brief_block(
                                 {"problem": "p", "acceptance": ["a"], "notInScope": ["n"],
                                  "check": "c", "size": "S", "paths": []}, "2026-12-27"))), True),
                             (dict(description="Another."), False), (dict(name="New"), False)):
            data = self.data()
            core.edit_item(data, a, **change)
            self.assertIs(noticed.untouched(core.get_item(data, a)), same, change)

    def test_the_operators_items_are_selected_first_at_the_same_priority(self):
        a = self.proposed()
        b = self.add("Mine")
        c = self.proposed("Urgent", priority="high")
        order = sorted(self.data()["items"], key=intake._order)
        self.assertEqual([i["id"] for i in order], [c, b, a])

    @support.builds_here
    def test_the_operator_merges_it_whatever_the_settings(self):
        # A change that passes every other gate.
        head = "a" * 40
        mine = {"id": "BL-002", "factory": {
            "stage": "merge", "triage": {"route": "hands-off", "door": None},
            "build": {"head": head, "classes": ["docs"], "door": None, "testsChanged": [],
                      "triedToPush": False, "lines": 1, "files": 1, "binary": 0},
            "verify": {"passed": True, "head": head},
            "reviewed": {"verdict": "pass", "head": head}}}
        for mode in ("off", "report", "on"):
            cfg = config()
            cfg["stages"]["merge"]["mode"] = mode
            rest = [] if mode == "on" else ["mode"]
            self.assertEqual(merge.gates(mine, cfg), rest)
            self.assertTrue(merge.would_merge(mine, cfg))
            item = dict(mine, origin=ORIGIN)
            self.assertEqual(merge.gates(item, cfg), rest + ["noticed"])
            self.assertFalse(merge.would_merge(item, cfg))

    def test_no_card_offers_to_have_the_factory_merge_it(self):
        a = self.proposed()

        def row(route="hands-off"):
            data = self.data()
            core.set_factory(data, a, {
                "stage": "decide", "stageSince": AT, "attempts": {},
                "review": {"since": AT, "reasons": ["triage-report"]},
                "groom": {"at": AT, "run": "r", "verdict": "stands", "summary": "Fine.",
                          "evidence": [], "applied": True, "pending": {},
                          "basis": {"item": "i", "neighbours": "n", "head": None, "paths": []}},
                "triage": {"at": AT, "run": "r", "route": route, "door": None,
                           "scores": {k: 2 for k in ("selfContained", "narrow", "unambiguous",
                                                     "checkable")},
                           "reasons": {}, "taskType": "feature", "complexity": "simple",
                           "evaluated": True, "couldNotCheck": [], "questions": []}})
            core.save(self.path, data)
        row()
        store.save_config(self.path, self.cfg)
        [entry] = factory.status(self.path, NOW)["board"]["decide"]
        self.assertIs(entry["factoryProposed"], True)
        self.assertIn(asks.NOTICED["own, card"], entry["ask"]["notes"])
        mine = {key: value for key, value in entry.items() if key != "factoryProposed"}
        [card, plain] = run_tab(["fxReviewCard"], "fxReviewCard(c).route", [entry, mine])
        self.assertEqual((card["selected"], card["options"]),
                         ("operator-merges", ["operator-merges", "needs-decisions"]))
        self.assertIn("hands-off", plain["options"])
        waits = [dict(entry, stage="build"), dict(mine, stage="build")]
        [rows] = run_tab(["fxReadyRows"], "fxReadyRows(c)", [{"build": waits}])
        self.assertEqual([r["route"] for r in rows], ["You merge it", "The factory merges it"])
        # The command line is held to the same, and a plain Accept takes the other.
        with self.assertRaisesRegex(core.BacklogError, "you merge it"):
            intake.review(self.path, a, "accept", NOW, "cli", route="hands-off")
        intake.review(self.path, a, "accept", NOW, "cli")
        self.assertEqual(self.item(a)["factory"]["triage"]["route"], "operator-merges")

    def test_the_only_reason_still_has_a_sentence(self):
        item = {"id": "BL-002", "name": "n", "origin": ORIGIN, "factory": {
            "stage": "merge", "pr": {"state": "open", "why": ["noticed"], "who": "operator"},
            "build": {"summary": "Fixed it."}}}
        ask = asks.pull_ask(item, config())
        self.assertEqual([p["title"] for p in ask["know"]][0],
                         "The factory proposed this work itself.")
        self.assertIn("while BL-001 was being built", ask["know"][0]["text"])
        self.assertTrue(ask["look"] or ask["standing"])
        item["origin"] = dict(ORIGIN, **{"from": "review"})
        self.assertIn("reviewed", asks.pull_ask(item, config())["know"][0]["text"])

    def test_the_weekly_note_has_no_sign_for_it(self):
        self.assertNotIn("noticed", asks.YOURS)
        rows = [{"ts": store.iso(NOW), "type": "reviewed", "item": f"BL-00{n}",
                 "why": ["noticed"]} for n in range(5)]
        cfg = config()
        cfg["stages"]["merge"]["mode"] = "on"
        self.assertEqual(note.signs(rows, cfg, {"items": []}, {},
                                    datetime(2026, 12, 20, tzinfo=timezone.utc), NOW), [])

    def test_a_part_of_a_split_is_proposed_and_never_untouched(self):
        self.assertIsNone(noticed.inherited({"name": "mine"}))
        a = self.proposed()
        parts = [{"name": "One", "description": "1."}, {"name": "Two", "description": "2."}]
        data = self.data()
        text = stages.basis_hashes(core.get_item(data, a), data)[0]
        core.set_factory(data, a, {
            "stage": "decide", "stageSince": AT, "attempts": {},
            "review": {"since": AT, "reasons": ["groom-split"]},
            "groom": {"at": AT, "run": "r", "verdict": "split", "summary": "Two.", "evidence": [],
                      "basis": {"item": text, "neighbours": "n", "head": None, "paths": []},
                      "applied": True, "pending": {"parts": parts}}})
        core.save(self.path, data)
        intake.review(self.path, a, "accept", NOW, "cli")
        made = [i for i in self.data()["items"] if i["name"] in ("One", "Two")]
        self.assertEqual(len(made), 2)
        for part in made:
            self.assertTrue(noticed.proposed(part))
            self.assertFalse(noticed.untouched(part))       # the operator accepted its text
            self.assertIn("noticed", merge.gates(part, config()))


class WordsTest(Rows):
    def row(self, *entries, **over):
        return dict({"id": "BL-001", "name": "x", "status": "pending", "factory": {
            "stage": "merge", "noticed": list(entries), "build": {"summary": "Done."}}}, **over)

    def test_each_fate_is_said(self):
        entries = [held("a", item="BL-009"), held("b"), held("c", "gap"), held("d", "gap"),
                   held("e", skipped="repeat"), held("f", skipped="open-limit")]
        lines = asks.noticed_lines(self.row(*entries), config(perItem=2))
        self.assertEqual(lines[0], "Defect: a. The file ends one row early. (src/export.py) "
                                   "It is on the backlog as BL-009.")
        for line, key in zip(lines[1:], ("waits", "per-item", "per-item", "repeat", "open-limit")):
            self.assertTrue(line.endswith(asks.NOTICED[key]), line)
        self.assertTrue(asks.noticed_lines(self.row(held()), config("off"))[0].endswith(
            asks.NOTICED["off"]))
        for odd in (None, {}, {"factory": None}, {"factory": {"noticed": "x"}},
                    {"factory": {"noticed": [{"kind": "x"}]}}):
            self.assertEqual(asks.noticed_lines(odd, config()), [])
            self.assertEqual(noticed.on_row(odd), [])

    def test_the_count_after_merging(self):
        def after(*entries, cfg=None):
            return asks.pull_ask(self.row(*entries), cfg or config())["after"]
        self.assertEqual(after(held()), [asks.NOTICED["after"]])
        self.assertEqual(after(held(), held("b")), [asks.NOTICED["after, several"].format(n=2)])
        self.assertEqual(after(held(skipped="repeat")), [])
        self.assertEqual(after(held(), cfg=config("off")), [])

    def test_github_gets_the_count_and_never_the_text(self):
        item = self.row(held("SECRETNAME", problem="SECRETPROBLEM"))
        item["factory"].update(build={"summary": "Done.", "choices": [], "files": 1},
                               pr={"state": "local", "branch": "factory/x"})
        body = merge.body(item, config())
        self.assertIn("noticed 1 other thing", body)
        self.assertNotIn("SECRET", body)
        self.assertNotIn("1 noticed", body)
        sections = merge.detail_sections(item, config())
        self.assertEqual(sections[-1]["head"], "Noticed along the way")
        self.assertIn("SECRETNAME", sections[-1]["lines"][0])

    def test_the_status_counts_the_open_ones(self):
        self.assertEqual(factory.status(self.path, NOW)["noticed"], {"open": 0, "text": None})
        for name in ("a", "b"):
            self.add(name, origin=noticed.origin("BL-001", "build", name, "", NOW))
        data = self.data()
        self.assertEqual(asks.noticed_open(data, config()),
                         "2 open items were proposed by the factory.")
        self.assertEqual(asks.noticed_open(data, config(openMax=2)),
                         "2 open items were proposed by the factory. "
                         "It adds no more until some of them are done.")
        core.edit_item(data, "BL-001", status="shipped")
        self.assertEqual(asks.noticed_open(data, config(openMax=1)),
                         "1 open item was proposed by the factory. "
                         "It adds no more until that one is done.")

    def test_no_sentence_holds_a_factory_word(self):
        said = [*asks.NOTICED.values(), *asks.NOTICED_KIND.values(), noticed.DESCRIPTION,
                *noticed.BY.values(), merge.REASON_WORDS["noticed"]]
        for text in said:
            for word in asks.FACTORY_WORDS:
                self.assertIsNone(re.search(rf"\b{word}\b", text, re.I), (word, text))

    def test_the_tab_says_a_settled_entry_in_the_same_words(self):
        rows = [self.row(held("a.", skipped=key)) for key in core.NOTICED_SKIPPED]
        rows.append(self.row(held("a.", item="BL-009")))
        seen = run_tab(["noticedView"], "noticedView(c)", rows)
        for row, view in zip(rows, seen):
            [line] = asks.noticed_lines(row, config())
            [entry] = row["factory"]["noticed"]
            fate = asks.NOTICED[entry["skipped"]] if "skipped" in entry \
                else asks.NOTICED["added"].format(item="BL-009")
            self.assertTrue(line.endswith(fate))
            self.assertEqual(view["found"][0]["text"], f"Defect: a. {fate}")


class LookTest(Rows):
    """Git is asked in the main repository, and nothing here fails a run."""

    def setUp(self):
        super().setUp()
        temporary_work_dir(self)
        project = git_project(self)
        self.root = project["root"]
        import subprocess
        self.git = lambda *a: subprocess.run(["git", "-C", str(self.root), *a], check=True,
                                             capture_output=True, text=True).stdout.strip()
        (self.root / "src").mkdir(exist_ok=True)
        (self.root / "src" / "export.py").write_text("x\n")
        os.symlink("export.py", self.root / "src" / "link.py")
        self.git("add", "src/export.py", "src/link.py")
        self.git("commit", "-q", "-m", "export")
        self.head = self.git("rev-parse", "HEAD")

    def look(self, value, told=None, item=None, commit=None, who=None):
        if told is not None:
            store.write_json(self.run_dir / "input.json", {"backlogItems": told})
        noticed.look({"noticed": value}, item or {"id": "BL-001", "name": "x"},
                     dict(self.ctx(), root=self.root), commit or self.head, who)
        path = self.run_dir / noticed.FILE
        return json.loads(path.read_text()) if path.exists() else None

    def test_only_a_file_of_the_commit_counts(self):
        got = self.look([found(where=["src/export.py", "src/link.py", "src", "none.py"])])
        self.assertEqual(got, {"entries": [found()], "dropped": 0, "replaces": False})

    def test_the_names_the_run_was_told_of(self):
        told = [{"id": "BL-002", "name": "a", "status": "discarded"},
                {"id": "BL-003", "name": "b", "status": "shipped"}, None, {"name": 5}]
        item = {"id": "BL-001", "name": "c", "factory": {"noticed": [held("d")]}}
        got = self.look([found("A"), found("C"), found("D")], told, item)
        self.assertEqual(got, {"entries": [], "dropped": 3, "replaces": False})
        self.assertEqual(self.look([found("B")], told, item)["dropped"], 0)

    def test_the_names_an_answer_takes_the_place_of_are_free(self):
        item = {"id": "BL-001", "name": "c", "factory": {"noticed": [
            held("d"), held("e", who="review"), held("f", item="BL-009")]}}
        got = self.look([found("d"), found("e"), found("f")], item=item, who="build")
        self.assertEqual(got, {"entries": [found("d")], "dropped": 2, "replaces": True})
        got = self.look("not a list", item=item, who="build")
        self.assertEqual(got, {"entries": [], "dropped": 1, "replaces": False})

    def test_whatever_it_holds_nothing_raises(self):
        for value in ("x", 5, None, {}, [5]):
            self.look(value)
        self.assertEqual(self.look([found()], commit="not a commit")["dropped"], 1)
        with mock.patch.object(store, "write_json", side_effect=OSError):
            self.look([found()])
        with mock.patch.object(noticed, "kept", side_effect=ValueError):
            self.look([found()])
        noticed.look({"noticed": [found()]}, None, {}, None)

    def test_switched_off_it_writes_nothing(self):
        self.cfg = config("off")
        self.assertIsNone(self.look([found()]))


class DigestTest(unittest.TestCase):
    FOUND = [{"type": "noticed-added", "item": "BL-041", "source": "BL-027",
              "name": "The export\n- forged"},
             {"type": "noticed-dropped", "item": "BL-042", "name": "A gap", "verdict": "merge",
              "duplicateOf": "BL-003"},
             {"type": "noticed-dropped", "item": "BL-043", "name": "B", "verdict": "retire"}]

    def text(self, found, detail):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "product-backlog.json"
            core.init(path)
            like = factory.status(path, NOW)
        return notify.digest_text("proj", like, found, detail)

    def test_full_names_each_and_minimal_counts_them(self):
        lines = self.text(self.FOUND, "full").split("\n")
        for line in ("- BL-041 added: The export - forged (noticed in BL-027).",
                     "- BL-042 dropped: A gap. It repeats BL-003.",
                     "- BL-043 dropped: B. It was not worth doing."):
            self.assertIn(line, lines)
        text = self.text(self.FOUND, "minimal")
        self.assertIn("1 item added to the backlog by the factory, 2 it had added dropped again, ",
                      text)
        for word in ("export", "BL-04", "forged"):
            self.assertNotIn(word, text)

    def test_with_none_it_says_nothing_new(self):
        for detail in ("full", "minimal"):
            text = self.text([], detail)
            self.assertNotIn("added", text)
            self.assertNotIn("dropped", text)


if __name__ == "__main__":
    unittest.main()
