"""The optional `factory` object on a backlog item, and the schema version it
requires."""
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import core  # noqa: E402

F = {"stage": "groom", "stageSince": "2026-12-14T15:00:00Z", "attempts": {}}


def _data():
    data = {"schemaVersion": 1, "items": []}
    core.add_item(data, name="A", _now="2026-12-14T10:00:00-05:00")
    return data


class FactoryRowTest(unittest.TestCase):
    def test_set_factory_bumps_the_schema_version(self):
        data = _data()
        item = core.set_factory(data, "BL-001", dict(F))
        self.assertEqual(data["schemaVersion"], 2)
        self.assertEqual(item["factory"], F)
        self.assertEqual(list(item)[-1], "factory")
        self.assertEqual(core.validate(data), [])

    def test_versions_1_and_2_are_valid_without_factory_objects(self):
        self.assertEqual(core.validate({"schemaVersion": 1, "items": []}), [])
        self.assertEqual(core.validate({"schemaVersion": 2, "items": []}), [])

    def test_unknown_version_is_a_problem(self):
        problems = core.validate({"schemaVersion": 4, "items": []})
        self.assertTrue(any("schemaVersion" in p for p in problems))
        self.assertEqual(core.validate({"schemaVersion": 3, "items": []}), [])

    def test_a_factory_object_needs_version_2(self):
        data = _data()
        data["items"][0]["factory"] = dict(F)
        self.assertTrue(any("must be 2" in p for p in core.validate(data)))

    def test_edit_keeps_the_factory_object(self):
        data = _data()
        core.set_factory(data, "BL-001", dict(F))
        item = core.edit_item(data, "BL-001", priority="high")
        self.assertEqual(item["factory"], F)
        self.assertEqual(core.validate(data), [])

    def test_removing_the_object_keeps_version_2(self):
        data = _data()
        core.set_factory(data, "BL-001", dict(F))
        item = core.set_factory(data, "BL-001", None)
        self.assertNotIn("factory", item)
        self.assertEqual(data["schemaVersion"], 2)
        self.assertEqual(core.validate(data), [])

    def test_optional_fields(self):
        data = _data()
        parked = dict(F, stage="parked", parkedFrom="groom", parkedReason="x",
                      lastError="y", attempts={"groom": 2})
        self.assertEqual(core.set_factory(data, "BL-001", parked)["factory"], parked)

    def test_bad_objects_are_refused_and_change_nothing(self):
        bad = [
            "text",
            {"stage": "groom"},
            dict(F, stage="nope"),
            dict(F, extra=1),
            dict(F, stageSince=""),
            dict(F, attempts={"groom": -1}),
            dict(F, attempts={"nope": 1}),
            dict(F, attempts={"groom": True}),
            dict(F, parkedFrom="nope"),
            dict(F, lastError=3),
        ]
        for factory in bad:
            data = _data()
            with self.assertRaises(core.BacklogError, msg=repr(factory)):
                core.set_factory(data, "BL-001", factory)
            self.assertNotIn("factory", data["items"][0])
            self.assertEqual(data["schemaVersion"], 1)

    def test_unknown_item(self):
        with self.assertRaises(core.BacklogError):
            core.set_factory(_data(), "BL-999", dict(F))


G = {"at": "2026-12-17T10:00:00Z", "run": "r-1", "verdict": "stands", "summary": "Still valid."}
T = {"at": "2026-12-17T10:05:00Z", "run": "r-2", "route": "hands-off"}
GOOD_RECORDS = {
    "selectedAt": "2026-12-17T09:00:00Z",
    "sentBack": 0,
    "concern": "check the cache",
    "review": {"since": "2026-12-17T10:06:00Z", "reasons": ["one"]},
    "groom": dict(G, evidence=[{"kind": "commit", "ref": "abc", "note": "n"}], applied=True,
                  pending={"name": "x"},
                  basis={"item": "h1", "neighbours": "h2", "head": None, "paths": ["a.py"]}),
    "triage": dict(T, door={"name": "schema", "matched": "migration"},
                   scores={"selfContained": 2, "narrow": 1, "unambiguous": 0, "checkable": 2},
                   reasons={"narrow": "touches two files"}, taskType="bugfix",
                   complexity="simple", evaluated=True, couldNotCheck=["x"],
                   questions=["q"], confirmedBy=None),
}


class FrontHalfRecordsTest(unittest.TestCase):
    def set(self, **extra):
        data = _data()
        core.set_factory(data, "BL-001", dict(F, **extra))
        return data

    def test_vocabulary(self):
        self.assertEqual(core.FACTORY_RECORD_KEYS,
                         ("selectedAt", "groom", "triage", "review", "sentBack", "concern"))
        self.assertEqual(core.GROOM_VERDICTS,
                         ("stands", "revise", "done", "retire", "split", "merge"))
        self.assertEqual(core.ROUTES, ("hands-off", "operator-merges", "needs-decisions"))
        self.assertEqual(core.TASK_TYPES, ("docs", "test", "chore", "bugfix", "feature",
                                           "refactor", "performance", "ui"))
        self.assertEqual(core.COMPLEXITIES, ("simple", "moderate", "complex"))
        self.assertEqual(core.SCHEMA_VERSIONS, (1, 2, 3))
        self.assertEqual(core.FRONT_HALF_SCHEMA_VERSION, 3)
        for k in core.FACTORY_RECORD_KEYS:
            self.assertIn(k, core.FACTORY_OPTIONAL)

    def test_every_record_is_accepted_and_writes_version_3(self):
        for key, value in GOOD_RECORDS.items():
            with self.subTest(key=key):
                data = self.set(**{key: value})
                self.assertEqual(data["schemaVersion"], 3)
                self.assertEqual(data["items"][0]["factory"][key], value)
                self.assertEqual(core.validate(data), [])
        data = self.set(**GOOD_RECORDS)
        self.assertEqual(data["schemaVersion"], 3)

    def test_a_plain_object_still_writes_version_2(self):
        self.assertEqual(self.set()["schemaVersion"], 2)

    def test_version_is_kept_when_the_record_is_removed_and_never_lowered(self):
        data = self.set(selectedAt="2026-12-17T09:00:00Z")
        core.set_factory(data, "BL-001", dict(F))
        self.assertEqual(data["schemaVersion"], 3)
        core.set_factory(data, "BL-001", None)
        self.assertEqual(data["schemaVersion"], 3)
        self.assertEqual(core.validate(data), [])

    def test_a_record_key_in_a_version_2_file_is_a_problem(self):
        data = self.set(selectedAt="2026-12-17T09:00:00Z")
        data["schemaVersion"] = 2
        self.assertTrue(any("must be 3" in p for p in core.validate(data)))
        data["schemaVersion"] = 1
        self.assertTrue(any("must be 3" in p for p in core.validate(data)))

    def test_bad_records_are_refused_naming_the_key(self):
        g, t = GOOD_RECORDS["groom"], GOOD_RECORDS["triage"]
        bad = {
            "selectedAt": ["", 5],
            "sentBack": [-1, True, 1.5, "1"],
            "concern": ["x" * 501, 5],
            "review": ["x", {"since": "t"}, {"since": "t", "reasons": []},
                       {"since": "t", "reasons": ["a"] * 9}, {"since": "t", "reasons": [1]},
                       {"since": 1, "reasons": ["a"]},
                       {"since": "t", "reasons": ["a"], "extra": 1}],
            "groom": ["x", {k: v for k, v in g.items() if k != "run"},
                      dict(g, verdict="maybe"), dict(g, summary="x" * 601), dict(g, extra=1),
                      dict(g, at=5), dict(g, evidence=[{"kind": "url", "ref": "a", "note": "b"}]),
                      dict(g, evidence=[{"kind": "file", "ref": "a"}]),
                      dict(g, evidence=[{"kind": "file", "ref": "a", "note": "b"}] * 13),
                      dict(g, applied="yes"), dict(g, pending=[]),
                      dict(g, basis={"item": "a", "neighbours": "b", "head": None}),
                      dict(g, basis={"item": "a", "neighbours": "b", "head": 5, "paths": []}),
                      dict(g, basis={"item": "a", "neighbours": "b", "head": None, "paths": [1]})],
            "triage": ["x", {k: v for k, v in t.items() if k != "route"},
                       dict(t, route="auto"), dict(t, extra=1),
                       dict(t, door={"name": "a"}), dict(t, door="a"),
                       dict(t, scores={"selfContained": 3, "narrow": 1, "unambiguous": 0,
                                       "checkable": 2}),
                       dict(t, scores={"selfContained": True, "narrow": 1, "unambiguous": 0,
                                       "checkable": 2}),
                       dict(t, scores={"selfContained": 1, "narrow": 1, "unambiguous": 0}),
                       dict(t, reasons={"a": 1}), dict(t, taskType="magic"),
                       dict(t, complexity="huge"), dict(t, evaluated=1),
                       dict(t, couldNotCheck="x"), dict(t, questions=["q"] * 9),
                       dict(t, confirmedBy=5)],
        }
        for key, values in bad.items():
            for value in values:
                with self.subTest(key=key, value=value):
                    data = _data()
                    with self.assertRaises(core.BacklogError) as ctx:
                        core.set_factory(data, "BL-001", dict(F, **{key: value}))
                    self.assertIn(f"factory.{key}", str(ctx.exception))
                    self.assertNotIn("factory", data["items"][0])

    def test_route_may_be_null_and_limits_are_inclusive(self):
        self.assertEqual(self.set(triage=dict(T, route=None))["schemaVersion"], 3)
        self.assertEqual(self.set(concern="x" * 500)["schemaVersion"], 3)
        self.assertEqual(self.set(groom=dict(G, summary="x" * 600))["schemaVersion"], 3)
        self.assertEqual(self.set(review={"since": "t", "reasons": ["a"] * 8})["schemaVersion"], 3)
        ev = [{"kind": "item", "ref": "BL-002", "note": "n"}] * 12
        self.assertEqual(self.set(groom=dict(G, evidence=ev))["schemaVersion"], 3)

    def test_the_whole_object_is_at_most_64_kib(self):
        big = {"at": "t", "run": "r", "verdict": "stands", "summary": "s",
               "pending": {"brief": "x" * (64 * 1024)}}
        with self.assertRaises(core.BacklogError) as ctx:
            core.set_factory(_data(), "BL-001", dict(F, groom=big))
        self.assertIn("65536", str(ctx.exception))
        ok = dict(big, pending={"brief": "x" * (60 * 1024)})
        self.assertEqual(self.set(groom=ok)["schemaVersion"], 3)

    def test_edit_keeps_the_records(self):
        data = self.set(**GOOD_RECORDS)
        item = core.edit_item(data, "BL-001", priority="high")
        self.assertEqual(item["factory"]["groom"], GOOD_RECORDS["groom"])
        self.assertEqual(core.validate(data), [])


if __name__ == "__main__":
    unittest.main()
