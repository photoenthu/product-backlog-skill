"""Drift guard: the bundled JSON Schema and the pure-Python checks in core.py
must agree on the enum values and the required field set.

The schema file is what the editor fetches (GET /api/schema) to build its form
dropdowns; core.py's constants are what actually gets enforced on every write.
If someone edits one without the other, the editor would offer stale options or
the validator would accept fields the schema forbids. This test fails loudly on
that drift. (Spec: 2026-07-11-new-product-backlog-design.md, Components section.)
"""
import json
import sys
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog"
sys.path.insert(0, str(SKILL / "scripts"))

import core  # noqa: E402

SCHEMA = json.loads((SKILL / "schema" / "product-backlog.schema.json").read_text())
ITEM = SCHEMA["$defs"]["item"]


class SchemaAgreesWithCoreTest(unittest.TestCase):
    def test_status_enum_matches(self):
        self.assertEqual(ITEM["properties"]["status"]["enum"], list(core.STATUSES))

    def test_priority_enum_matches(self):
        self.assertEqual(ITEM["properties"]["priority"]["enum"], list(core.PRIORITIES))

    def test_required_matches_item_keys(self):
        # Order is irrelevant for JSON Schema "required"; compare as sets.
        self.assertEqual(set(ITEM["required"]), set(core.ITEM_KEYS))

    def test_schema_properties_cover_exactly_the_item_keys(self):
        self.assertEqual(set(ITEM["properties"].keys()),
                         set(core.ITEM_KEYS) | set(core.OPTIONAL_ITEM_KEYS))

    def test_factory_object_matches_core(self):
        factory = ITEM["properties"]["factory"]
        self.assertEqual(factory["properties"]["stage"]["enum"], list(core.FACTORY_STAGES))
        self.assertEqual(factory["properties"]["parkedFrom"]["enum"], list(core.FACTORY_STAGES))
        self.assertEqual(set(factory["required"]), set(core.FACTORY_REQUIRED))
        self.assertEqual(set(factory["properties"]),
                         set(core.FACTORY_REQUIRED) | set(core.FACTORY_OPTIONAL))
        self.assertIs(factory["additionalProperties"], False)
        self.assertEqual(SCHEMA["properties"]["schemaVersion"]["enum"],
                         list(core.SCHEMA_VERSIONS))

    def test_record_shapes_match_core(self):
        props = ITEM["properties"]["factory"]["properties"]
        groom, triage = props["groom"], props["triage"]
        self.assertEqual(set(props) - {"stage", "stageSince", "attempts", "lastError",
                                       "parkedFrom", "parkedReason"},
                         set(core.FACTORY_RECORD_KEYS))
        self.assertEqual(groom["properties"]["verdict"]["enum"], list(core.GROOM_VERDICTS))
        self.assertEqual(set(groom["required"]), {"at", "run", "verdict", "summary"})
        self.assertEqual(set(groom["properties"]),
                         {"at", "run", "verdict", "summary", "evidence", "applied",
                          "pending", "basis"})
        self.assertEqual(groom["properties"]["summary"]["maxLength"], core.GROOM_SUMMARY_MAX)
        self.assertEqual(groom["properties"]["evidence"]["maxItems"], core.GROOM_EVIDENCE_MAX)
        self.assertEqual(groom["properties"]["evidence"]["items"]["properties"]["kind"]["enum"],
                         list(core.EVIDENCE_KINDS))
        self.assertEqual([r for r in triage["properties"]["route"]["enum"] if r],
                         list(core.ROUTES))
        self.assertIn(None, triage["properties"]["route"]["enum"])
        self.assertEqual(triage["properties"]["taskType"]["enum"], list(core.TASK_TYPES))
        self.assertEqual(triage["properties"]["complexity"]["enum"], list(core.COMPLEXITIES))
        self.assertEqual(set(triage["properties"]["scores"]["properties"]),
                         set(core.TRIAGE_SCORE_KEYS))
        self.assertEqual(triage["properties"]["questions"]["maxItems"],
                         core.TRIAGE_QUESTIONS_MAX)
        self.assertEqual(props["concern"]["maxLength"], core.CONCERN_MAX)
        self.assertEqual(props["review"]["properties"]["reasons"]["maxItems"],
                         core.REVIEW_REASONS_MAX)
        for obj in (groom, triage, props["review"]):
            self.assertIs(obj["additionalProperties"], False)


if __name__ == "__main__":
    unittest.main()
