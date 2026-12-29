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
                          "pending", "basis", "ask"})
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

    def test_method_records_match_core(self):
        props = ITEM["properties"]["factory"]["properties"]
        build, reviewed = props["build"]["properties"], props["reviewed"]["properties"]
        self.assertEqual(build["method"], {"type": "string", "enum": list(core.BUILD_METHODS)})
        self.assertEqual(build["reviewedLast"], {"type": "boolean"})
        self.assertEqual(build["replayed"], {"type": "boolean"})
        agents = build["agents"]
        self.assertIs(agents["additionalProperties"], False)
        self.assertEqual(set(agents["properties"]), set(core.BUILD_ROLES))
        for role in core.BUILD_ROLES:
            self.assertEqual(agents["properties"][role],
                             {"type": "integer", "minimum": 0, "maximum": core.AGENTS_MAX})
        surfaces = build["surfaces"]
        self.assertEqual(surfaces["maxItems"], core.SURFACES_MAX)
        entry = surfaces["items"]
        self.assertIs(entry["additionalProperties"], False)
        self.assertEqual(entry["required"], ["kind", "name", "status"])
        # `why` is only for a left-out surface, and optional there, as in core.
        self.assertEqual(entry["if"], {"properties": {"status": {"const": "left-out"}}})
        self.assertEqual(entry["else"], {"not": {"required": ["why"]}})
        self.assertNotIn("then", entry)
        self.assertEqual(set(entry["properties"]), {"kind", "name", "status", "why"})
        self.assertEqual(entry["properties"]["kind"]["enum"], list(core.SURFACE_KINDS))
        self.assertEqual(entry["properties"]["status"]["enum"], list(core.SURFACE_STATUSES))
        self.assertEqual(entry["properties"]["name"]["maxLength"], core.SURFACE_NAME_MAX)
        self.assertEqual(entry["properties"]["why"]["maxLength"], core.SURFACE_WHY_ROW_MAX)
        notes = build["docNotes"]
        self.assertEqual(notes["maxItems"], core.DOC_NOTES_MAX)
        self.assertIs(notes["items"]["additionalProperties"], False)
        self.assertEqual(notes["items"]["required"], ["file", "text"])
        self.assertEqual(notes["items"]["properties"]["file"]["maxLength"], core.PATH_MAX)
        self.assertEqual(notes["items"]["properties"]["text"]["maxLength"], core.DOC_NOTE_MAX)
        self.assertEqual(reviewed["unfinished"],
                         {"type": "array", "minItems": 1, "maxItems": core.UNFINISHED_MAX,
                          "items": {"type": "string", "maxLength": core.UNFINISHED_TEXT_MAX}})
        rework = props["rework"]
        self.assertEqual(rework["properties"]["conflicts"],
                         {"type": "integer", "minimum": 0, "maximum": core.CONFLICTS_MAX})
        self.assertEqual(set(rework["required"]), {"count", "from", "at", "evidence"})
        self.assertEqual(rework["properties"]["count"]["minimum"], 0)

    def test_instruction_records_match_core(self):
        props = ITEM["properties"]["factory"]["properties"]
        whole = {"type": "integer", "minimum": 0}
        filled = lambda most: {"type": "string", "minLength": 1, "maxLength": most}  # noqa: E731
        self.assertEqual(props["build"]["properties"]["instructions"], {
            "type": "array", "minItems": 1, "maxItems": core.INSTRUCTION_FILES_MAX,
            "items": {"type": "object", "additionalProperties": False,
                      "required": ["file", "added", "deleted"],
                      "properties": {"file": filled(core.PATH_MAX), "added": whole,
                                     "deleted": whole}}})
        self.assertEqual(props["reviewed"]["properties"]["notPlain"], {
            "type": "array", "minItems": 1, "maxItems": core.NOT_PLAIN_MAX,
            "items": {"type": "object", "additionalProperties": False,
                      "required": ["file", "text", "why"],
                      "properties": {"file": filled(core.PATH_MAX),
                                     "text": filled(core.NOT_PLAIN_TEXT_MAX),
                                     "why": filled(core.NOT_PLAIN_WHY_MAX)}}})
        self.assertIn(core.INSTRUCTIONS_SCHEMA_VERSION,
                      SCHEMA["properties"]["schemaVersion"]["enum"])
        # Neither key is required, and neither is a record of its own.
        self.assertNotIn("instructions", props["build"]["required"])
        self.assertNotIn("notPlain", props["reviewed"]["required"])
        self.assertNotIn("instructions", props)
        self.assertNotIn("notPlain", props)

    def test_the_ask_matches_core(self):
        reviewed = ITEM["properties"]["factory"]["properties"]["reviewed"]
        line = lambda most: {"type": "string", "minLength": 1, "maxLength": most}  # noqa: E731
        self.assertEqual(reviewed["properties"]["ask"], {
            "type": "object", "additionalProperties": False, "minProperties": 1,
            "properties": {
                "changed": line(core.ASK_CHANGED_MAX),
                "points": {
                    "type": "array", "minItems": 1, "maxItems": core.ASK_POINTS_MAX,
                    "items": {
                        "type": "object", "additionalProperties": False,
                        "required": ["about", "level", "title"],
                        "if": {"properties": {"level": {"const": "look"}}},
                        "then": {"required": ["text"]},
                        "properties": {
                            "about": {"type": "string", "enum": list(core.ASK_ABOUT)},
                            "level": {"type": "string", "enum": list(core.ASK_LEVELS)},
                            "title": line(core.ASK_TITLE_MAX),
                            "text": line(core.ASK_TEXT_MAX)}}},
                "after": {"type": "array", "minItems": 1, "maxItems": core.ASK_AFTERS_MAX,
                          "items": line(core.ASK_AFTER_MAX)}}})
        self.assertNotIn("ask", reviewed["required"])
        self.assertIn(core.ASK_SCHEMA_VERSION, SCHEMA["properties"]["schemaVersion"]["enum"])

    def test_the_plain_words_match_core(self):
        # What 0.21.0 added: detail, says and notice, and the groom's ask.
        props = ITEM["properties"]["factory"]["properties"]
        line = lambda most: {"type": "string", "minLength": 1, "maxLength": most}  # noqa: E731
        entry = resolve(props["questions"]["properties"]["entries"]["items"])
        decision = resolve(props["decisions"]["items"])
        assumption = resolve(props["assumptions"]["items"])
        for name, record, keys in (("entry", entry, ("detail", "says", "notice")),
                                   ("decision", decision, ("detail",)),
                                   ("assumption", assumption, ("detail", "says", "notice"))):
            shapes = {"detail": line(core.DETAIL_MAX), "says": line(core.SAYS_MAX),
                      "notice": {"type": "string", "enum": list(core.NOTICES)}}
            for key in keys:
                with self.subTest(record=name, key=key):
                    self.assertEqual(record["properties"][key], shapes[key])
                    self.assertNotIn(key, record["required"])
        self.assertEqual(props["groom"]["properties"]["ask"], {
            "type": "object", "additionalProperties": False, "minProperties": 1,
            "properties": {"proposes": line(core.GROOM_PROPOSES_MAX),
                           "why": line(core.GROOM_WHY_MAX)}})
        self.assertNotIn("ask", props["groom"]["required"])
        self.assertEqual(SCHEMA["properties"]["schemaVersion"]["enum"][-1],
                         core.MANUAL_SCHEMA_VERSION)
        self.assertEqual(ITEM["properties"]["manualOnly"], {"type": "boolean", "const": True})

    def test_the_rating_and_what_a_hands_free_project_writes_match_core(self):
        props = ITEM["properties"]["factory"]["properties"]
        self.assertEqual(props["reviewed"]["properties"]["risk"], {
            "type": "object", "additionalProperties": False, "required": ["level", "why"],
            "properties": {"level": {"type": "string", "enum": list(core.RISK_LEVELS)},
                           "why": {"type": "string", "minLength": 1,
                                   "maxLength": core.RISK_WHY_MAX},
                           "cleared": {"const": True}}})
        self.assertEqual(props["reviewed"]["properties"]["carried"], {"const": True})
        self.assertEqual(props["triage"]["properties"]["chosen"], {"type": "boolean"})
        self.assertEqual(props["retried"], {"const": True})

    def test_the_schema_holds_the_drawing(self):
        record = SCHEMA["$defs"]["wireframe"]
        screen = SCHEMA["$defs"]["drawnScreen"]
        part = SCHEMA["$defs"]["drawnPart"]
        self.assertEqual(ITEM["properties"]["factory"]["properties"]["wireframe"],
                         {"$ref": "#/$defs/wireframe"})
        for name in (record, screen, part):
            self.assertIs(name["additionalProperties"], False)
        self.assertEqual(set(record["properties"]), set(core.DRAWING_KEYS)
                         | {"at", "run", "round", "asked", "later", "mock", "approved"})
        self.assertEqual(set(record["required"]),
                         {"at", "run", "round"} | set(core.DRAWING_REQUIRED))
        rp, sp, pp = record["properties"], screen["properties"], part["properties"]
        area = sp["areas"]["items"]["properties"]
        case = sp["states"]["items"]["properties"]
        asked = rp["asked"]["items"]["properties"]
        later = rp["later"]["items"]["properties"]
        self.assertEqual(sp["state"]["enum"], list(core.SCREEN_STATES))
        self.assertEqual(area["place"]["enum"], list(core.AREA_PLACES))
        self.assertEqual(pp["kind"]["enum"], list(core.PART_KINDS))
        self.assertEqual(asked["via"]["enum"], list(core.DRAWING_VIA))
        mock = rp["mock"]
        self.assertEqual((mock["additionalProperties"], mock["required"]), (False, ["state", "at"]))
        self.assertEqual(mock["properties"], {
            "state": {"type": "string", "enum": list(core.MOCK_STATES)},
            "at": {"type": "string", "minLength": 1, "maxLength": core.DRAWING_AT_MAX},
            "run": {"type": "string", "minLength": 1, "maxLength": core.MOCK_RUN_MAX}})
        self.assertEqual(rp["approved"]["properties"]["via"]["enum"], list(core.DRAWING_VIA))
        for node, most in (
                (rp["headline"], core.DRAWING_HEADLINE_MAX),
                (rp["changes"], core.DRAWING_CHANGES_MAX),
                (rp["why"], core.DRAWING_WHY_MAX),
                (rp["considered"], core.DRAWING_CONSIDERED_MAX),
                (sp["name"], core.SCREEN_NAME_MAX),
                (sp["reach"], core.SCREEN_REACH_MAX),
                (sp["file"], core.PATH_MAX),
                (case["when"], core.CASE_WHEN_MAX),
                (case["shows"], core.CASE_SHOWS_MAX),
                (pp["label"], core.PART_LABEL_MAX),
                (pp["does"], core.PART_DOES_MAX),
                (asked["text"], core.DRAWING_NOTE_MAX),
                (later["text"], core.SEND_BACK_NOTE_MAX)):
            self.assertEqual(node["maxLength"], most, node)
        for node, most in ((rp["screens"], core.DRAWING_SCREENS_MAX),
                           (sp["areas"], core.AREAS_MAX),
                           (sp["areas"]["items"]["properties"]["parts"], core.PARTS_MAX),
                           (sp["states"], core.SCREEN_CASES_MAX),
                           (rp["asked"], core.DRAWING_NOTES_MAX),
                           (rp["later"], core.DRAWING_LATER_MAX)):
            self.assertEqual(node["maxItems"], most, node)
        reviewed = ITEM["properties"]["factory"]["properties"]["reviewed"]["properties"]
        self.assertEqual(reviewed["offDrawing"]["maxItems"], core.OFF_DRAWING_MAX)
        self.assertEqual(rp["approved"]["properties"]["at"]["maxLength"], core.DRAWING_AT_MAX)
        self.assertEqual(reviewed["undrawn"], {"const": True})
        for node in (rp["screens"], sp["areas"], sp["areas"]["items"]["properties"]["parts"],
                     rp["asked"], rp["later"], reviewed["offDrawing"]):
            self.assertEqual(node["minItems"], 1, node)
        self.assertNotIn("minItems", sp["states"])       # a screen may name no case
        for key in ("what", "why"):
            self.assertEqual(reviewed["offDrawing"]["items"]["properties"][key]["maxLength"],
                             core.OFF_DRAWING_TEXT_MAX)
        for holder in ("triage", "reviewed"):
            self.assertEqual(
                ITEM["properties"]["factory"]["properties"][holder]["properties"]["screens"],
                {"type": "string", "enum": list(core.SCREEN_CHANGES[1:])})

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
                          "source", "irreversible", "detail", "says", "notice"})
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
                          "context", "recommended", "door", "deadline", "suggested", "answer",
                          "detail"})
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
        self.assertEqual(set(assumption["properties"]),
                         {"question", "answer", "source", "detail", "says", "notice"})
        self.assertEqual(assumption["properties"]["question"]["maxLength"], core.QUESTION_MAX)
        self.assertEqual(assumption["properties"]["answer"]["maxLength"], core.ENTRY_ANSWER_MAX)

    def test_execution_records_match_core(self):
        props = ITEM["properties"]["factory"]["properties"]
        commit = {"type": "string", "pattern": "^[0-9a-f]{40}$"}
        text = lambda most: {"type": "string", "maxLength": most}  # noqa: E731

        build = props["build"]
        self.assertIs(build["additionalProperties"], False)
        self.assertEqual(set(build["required"]), {"at", "run", "outcome", "model"})
        self.assertEqual(set(build["properties"]),
                         {"at", "run", "outcome", "model", "complexity", "branch", "base",
                          "head", "files", "lines", "binary", "classes", "summary", "choices",
                          "checks", "followUps", "door", "testsChanged", "triedToPush",
                          "denials", "blocked", *core.METHOD_BUILD_KEYS, "instructions"})
        bp = build["properties"]
        self.assertEqual(bp["outcome"]["enum"], list(core.BUILD_OUTCOMES))
        self.assertEqual(bp["complexity"]["enum"], list(core.COMPLEXITIES))
        self.assertEqual(bp["branch"], text(core.BRANCH_MAX))
        self.assertEqual(bp["base"], commit)
        self.assertEqual(bp["head"], commit)
        self.assertEqual(bp["files"], {"type": "integer", "minimum": 0})
        self.assertEqual(bp["lines"], {"type": "integer", "minimum": 0})
        self.assertEqual(bp["binary"], {"type": "integer", "minimum": 0})
        self.assertEqual(bp["classes"], {"type": "array", "maxItems": core.CLASSES_MAX,
                                         "items": text(core.CLASS_NAME_MAX)})
        self.assertEqual(bp["summary"], text(core.SUMMARY_MAX))
        self.assertEqual(bp["choices"]["maxItems"], core.CHOICES_MAX)
        choice = bp["choices"]["items"]
        self.assertIs(choice["additionalProperties"], False)
        self.assertEqual(set(choice["required"]), {"question", "choice", "why"})
        self.assertEqual(choice["properties"], {"question": text(core.QUESTION_MAX),
                                                "choice": text(core.CHOICE_MAX),
                                                "why": text(core.WHY_MAX)})
        self.assertEqual(bp["checks"]["maxItems"], core.CHECKS_MAX)
        check = bp["checks"]["items"]
        self.assertIs(check["additionalProperties"], False)
        self.assertEqual(set(check["required"]), {"command", "passed"})
        self.assertEqual(check["properties"], {"command": text(core.COMMAND_MAX),
                                               "passed": {"type": "boolean"}})
        self.assertEqual(bp["followUps"], {"type": "array", "maxItems": core.FOLLOW_UPS_MAX,
                                           "items": text(core.FOLLOW_UP_MAX)})
        self.assertEqual(bp["door"], props["triage"]["properties"]["door"])
        self.assertEqual(bp["testsChanged"], {"type": "array",
                                              "maxItems": core.TESTS_CHANGED_MAX,
                                              "items": text(core.PATH_MAX)})
        self.assertEqual(bp["triedToPush"], {"type": "boolean"})
        self.assertEqual(bp["denials"], {"type": "integer", "minimum": 0})
        blocked = bp["blocked"]
        self.assertIs(blocked["additionalProperties"], False)
        self.assertEqual(set(blocked["required"]), {"question", "tried"})
        self.assertEqual(blocked["properties"], {"question": text(core.BLOCKED_QUESTION_MAX),
                                                 "tried": text(core.BLOCKED_TRIED_MAX)})
        # blocked: required with outcome blocked, refused with built.
        self.assertEqual(build["if"], {"properties": {"outcome": {"const": "blocked"}}})
        self.assertEqual(build["then"], {"required": ["blocked"]})
        self.assertEqual(build["else"], {"not": {"required": ["blocked"]}})

        verify = props["verify"]
        self.assertIs(verify["additionalProperties"], False)
        self.assertEqual(set(verify["required"]), {"at", "run", "head", "passed"})
        self.assertEqual(set(verify["properties"]),
                         {"at", "run", "head", "passed", "sandbox", "baseTests", "commands"})
        vp = verify["properties"]
        self.assertEqual(vp["head"], commit)
        self.assertEqual(vp["sandbox"]["enum"], list(core.VERIFY_SANDBOX))
        self.assertEqual(vp["baseTests"]["enum"], list(core.BASE_TESTS))
        self.assertEqual(vp["commands"]["maxItems"], core.COMMANDS_MAX)
        command = vp["commands"]["items"]
        self.assertIs(command["additionalProperties"], False)
        self.assertEqual(set(command["required"]), {"name", "exit", "seconds"})
        self.assertEqual(set(command["properties"]),
                         {"name", "exit", "seconds", "timedOut", "output"})
        self.assertEqual(command["properties"]["output"], text(core.OUTPUT_MAX))

        reviewed = props["reviewed"]
        self.assertIs(reviewed["additionalProperties"], False)
        self.assertEqual(set(reviewed["required"]), {"at", "run", "head", "verdict", "model"})
        self.assertEqual(set(reviewed["properties"]),
                         {"at", "run", "head", "verdict", "model", "reason", "acceptance",
                          "findings", "withheld", "unfinished", "notPlain", "ask",
                          "screens", "offDrawing", "undrawn", "risk", "carried"})
        rp = reviewed["properties"]
        self.assertEqual(rp["head"], commit)
        self.assertEqual(rp["verdict"]["enum"], list(core.REVIEW_VERDICTS))
        self.assertEqual(rp["reason"], text(core.REVIEWED_REASON_MAX))
        self.assertEqual(rp["withheld"], {"type": "array", "minItems": 1,
                                          "maxItems": core.WITHHELD_MAX,
                                          "items": text(core.WITHHELD_TEXT_MAX)})
        self.assertEqual(rp["acceptance"]["maxItems"], core.CRITERIA_MAX)
        criterion = rp["acceptance"]["items"]
        self.assertIs(criterion["additionalProperties"], False)
        self.assertEqual(set(criterion["required"]), {"criterion", "status", "where"})
        self.assertEqual(criterion["properties"]["criterion"], text(core.CRITERION_MAX))
        self.assertEqual(criterion["properties"]["where"], text(core.WHERE_MAX))
        self.assertEqual(criterion["properties"]["status"]["enum"], list(core.ACCEPTANCE))
        self.assertEqual(rp["findings"]["maxItems"], core.FINDINGS_MAX)
        finding = rp["findings"]["items"]
        self.assertIs(finding["additionalProperties"], False)
        self.assertEqual(set(finding["required"]), {"severity", "file", "text"})
        self.assertEqual(set(finding["properties"]), {"severity", "file", "text", "line"})
        self.assertEqual(finding["properties"]["severity"]["enum"], list(core.SEVERITIES))
        self.assertEqual(finding["properties"]["file"], text(core.PATH_MAX))
        self.assertEqual(finding["properties"]["text"], text(core.FINDING_TEXT_MAX))

        pr = props["pr"]
        self.assertIs(pr["additionalProperties"], False)
        self.assertEqual(set(pr["required"]), {"state", "since"})
        self.assertEqual(set(pr["properties"]),
                         {"state", "since", "branch", "base", "number", "url", "head", "who",
                          "why", "seen", "checksSince", "noChecks", "mergeAsked", "takenOver",
                          "wouldMerge", "repo"})
        pp = pr["properties"]
        # core.REPO_PATTERN without its groups; core also refuses a part of dots alone.
        self.assertEqual(pp["repo"], dict(text(core.REPO_MAX),
                                          pattern="^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$"))
        self.assertEqual(core.REPO_PATTERN.pattern.replace("(", "").replace(")", ""),
                         pp["repo"]["pattern"][1:-1])
        self.assertEqual(pp["state"]["enum"], list(core.PR_STATES))
        self.assertEqual(pp["who"]["enum"], list(core.PR_WHO))
        self.assertEqual(pp["branch"], text(core.BRANCH_MAX))
        self.assertEqual(pp["base"], text(core.BRANCH_MAX))
        self.assertEqual(pp["url"], text(core.URL_MAX))
        for key in ("noChecks", "mergeAsked"):
            self.assertEqual(pp[key], {"type": "object", "additionalProperties": False,
                                       "required": ["head", "at"],
                                       "properties": {"head": commit,
                                                      "at": {"type": "string"}}})
        self.assertEqual(pp["head"], commit)
        self.assertEqual(pp["why"], {"type": "array", "maxItems": len(core.PR_REASONS),
                                     "uniqueItems": True,
                                     "items": {"type": "string",
                                               "enum": list(core.PR_REASONS)}})
        seen = pp["seen"]
        self.assertIs(seen["additionalProperties"], False)
        self.assertEqual(set(seen["required"]), {"mergeable", "checks", "failed"})
        self.assertEqual(seen["properties"]["checks"]["enum"], list(core.CHECK_STATES))
        for key in ("failed", "unknown"):
            self.assertEqual(seen["properties"][key],
                             {"type": "array", "maxItems": core.FAILED_CHECKS_MAX,
                              "items": text(core.CHECK_NAME_MAX)})

        rework = props["rework"]
        self.assertIs(rework["additionalProperties"], False)
        self.assertEqual(set(rework["required"]), {"count", "from", "at", "evidence"})
        self.assertEqual(set(rework["properties"]),
                         {"count", "from", "at", "evidence", "conflicts"})
        self.assertEqual(rework["properties"]["count"],
                         {"type": "integer", "minimum": 0, "maximum": core.REWORK_MAX})
        self.assertEqual(rework["properties"]["from"]["enum"], list(core.REWORK_FROM))
        self.assertEqual(rework["properties"]["evidence"], text(core.EVIDENCE_MAX))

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
