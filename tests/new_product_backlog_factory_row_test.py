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
        problems = core.validate({"schemaVersion": 3, "items": []})
        self.assertTrue(any("schemaVersion" in p for p in problems))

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


if __name__ == "__main__":
    unittest.main()
