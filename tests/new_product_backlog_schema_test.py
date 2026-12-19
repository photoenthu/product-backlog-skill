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

    def test_decision_records_match_core(self):
        props = ITEM["properties"]["factory"]["properties"]
        self.assertEqual(props["confirmedAt"], {"type": "string", "minLength": 1})
        self.assertEqual(props["tooVague"], {"type": "integer", "minimum": 0})

        questions = props["questions"]
        self.assertIs(questions["additionalProperties"], False)
        self.assertEqual(set(questions["required"]), {"at", "run"})
        self.assertEqual(set(questions["properties"]),
                         {"at", "run", "entries", "screenedAt", "screenRun", "asked",
                          "assumed", "answered", "dropped", "tooMany"})
        self.assertEqual(questions["properties"]["entries"]["maxItems"], core.ENTRIES_MAX)
        self.assertEqual(questions["properties"]["tooMany"]["maxItems"], core.ENTRIES_MAX)
        self.assertEqual(questions["properties"]["tooMany"]["items"]["maxLength"],
                         core.QUESTION_MAX)
        entry = resolve(questions["properties"]["entries"]["items"])
        self.assertIs(entry["additionalProperties"], False)
        self.assertEqual(set(entry["required"]), {"id", "question", "kind"})
        self.assertEqual(set(entry["properties"]),
                         {"id", "question", "kind", "why", "options", "recommended", "answer",
                          "source", "irreversible"})
        self.assertEqual(entry["properties"]["kind"]["enum"], list(core.ENTRY_KINDS))
        self.assertEqual(entry["properties"]["question"]["maxLength"], core.QUESTION_MAX)
        self.assertEqual(entry["properties"]["why"]["maxLength"], core.CONTEXT_MAX)
        self.assertEqual(entry["properties"]["answer"]["maxLength"], core.ENTRY_ANSWER_MAX)
        self.assertEqual(entry["properties"]["recommended"]["enum"],
                         list(core.OPTION_KEYS) + [None])
        self.assertEqual(resolve(entry["properties"]["options"]["items"]), self.option())
        self.assertEqual(resolve(entry["properties"]["source"]), self.source())

        decisions = props["decisions"]
        self.assertEqual(decisions["maxItems"], core.DECISIONS_MAX)
        decision = resolve(decisions["items"])
        self.assertIs(decision["additionalProperties"], False)
        self.assertEqual(set(decision["required"]),
                         {"id", "question", "options", "reversible", "raisedAt", "raisedBy"})
        self.assertEqual(set(decision["properties"]),
                         {"id", "question", "options", "reversible", "raisedAt", "raisedBy",
                          "context", "recommended", "door", "deadline", "suggested", "answer"})
        self.assertEqual(decision["properties"]["question"]["maxLength"], core.QUESTION_MAX)
        self.assertEqual(decision["properties"]["context"]["maxLength"], core.CONTEXT_MAX)
        self.assertEqual(decision["properties"]["raisedBy"]["enum"], list(core.RAISED_BY))
        self.assertEqual(decision["properties"]["recommended"]["enum"],
                         list(core.OPTION_KEYS) + [None])
        self.assertEqual(decision["properties"]["options"]["maxItems"], len(core.OPTION_KEYS))
        # Core takes no options, or two to four: never exactly one.
        for record in (entry, decision):
            self.assertEqual(record["properties"]["options"]["anyOf"],
                             [{"maxItems": 0}, {"minItems": 2}])
        self.assertEqual(resolve(decision["properties"]["options"]["items"]), self.option())
        suggested = decision["properties"]["suggested"]
        self.assertIs(suggested["additionalProperties"], False)
        self.assertEqual(set(suggested["required"]), {"precedent", "option", "fits"})
        self.assertEqual(suggested["properties"]["option"]["enum"], list(core.OPTION_KEYS))
        answer = resolve(decision["properties"]["answer"])
        self.assertIs(answer["additionalProperties"], False)
        self.assertEqual(set(answer["required"]), {"by", "at"})
        self.assertEqual(set(answer["properties"]),
                         {"by", "at", "option", "text", "via", "precedent", "note", "matched"})
        self.assertEqual(answer["properties"]["by"]["enum"], list(core.ANSWER_BY))
        self.assertEqual(answer["properties"]["via"]["enum"], list(core.ANSWER_VIA))
        self.assertEqual(answer["properties"]["option"]["enum"], list(core.OPTION_KEYS))
        self.assertEqual(answer["properties"]["text"]["maxLength"], core.WRITTEN_ANSWER_MAX)
        self.assertEqual(answer["properties"]["note"]["maxLength"], core.NOTE_MAX)

        assumptions = props["assumptions"]
        self.assertEqual(assumptions["maxItems"], core.ASSUMPTIONS_MAX)
        assumption = resolve(assumptions["items"])
        self.assertIs(assumption["additionalProperties"], False)
        self.assertEqual(set(assumption["required"]), {"question", "answer", "source"})
        self.assertEqual(set(assumption["properties"]), {"question", "answer", "source"})
        self.assertEqual(assumption["properties"]["question"]["maxLength"], core.QUESTION_MAX)
        self.assertEqual(assumption["properties"]["answer"]["maxLength"], core.ENTRY_ANSWER_MAX)

    def option(self):
        return {"type": "object", "additionalProperties": False,
                "required": ["key", "label", "leadsTo"],
                "properties": {"key": {"type": "string", "enum": list(core.OPTION_KEYS)},
                               "label": {"type": "string", "maxLength": core.LABEL_MAX},
                               "leadsTo": {"type": "string", "maxLength": core.LEADS_TO_MAX}}}

    def source(self):
        return {"type": "object", "additionalProperties": False, "required": ["kind", "ref"],
                "properties": {"kind": {"type": "string", "enum": list(core.SOURCE_KINDS)},
                               "ref": {"type": "string"}}}


def resolve(node):
    """A local $ref followed to its definition."""
    ref = node.get("$ref")
    return SCHEMA["$defs"][ref.rsplit("/", 1)[1]] if ref else node


if __name__ == "__main__":
    unittest.main()
