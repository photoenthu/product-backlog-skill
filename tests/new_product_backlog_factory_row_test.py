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
        problems = core.validate({"schemaVersion": 5, "items": []})
        self.assertIn("schemaVersion: must be 1, 2, 3 or 4", problems)
        self.assertEqual(core.validate({"schemaVersion": 3, "items": []}), [])
        self.assertEqual(core.validate({"schemaVersion": 4, "items": []}), [])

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
                         ("selectedAt", "groom", "triage", "review", "sentBack", "concern",
                          "questions", "decisions", "assumptions", "confirmedAt", "tooVague"))
        self.assertEqual(core.GROOM_VERDICTS,
                         ("stands", "revise", "done", "retire", "split", "merge"))
        self.assertEqual(core.ROUTES, ("hands-off", "operator-merges", "needs-decisions"))
        self.assertEqual(core.TASK_TYPES, ("docs", "test", "chore", "bugfix", "feature",
                                           "refactor", "performance", "ui"))
        self.assertEqual(core.COMPLEXITIES, ("simple", "moderate", "complex"))
        self.assertEqual(core.SCHEMA_VERSIONS, (1, 2, 3, 4))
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


OPTIONS = [{"key": "a", "label": "Keep it", "leadsTo": "Nothing moves."},
           {"key": "b", "label": "Move it", "leadsTo": "The file moves to lib/."}]
SOURCE = {"kind": "file", "ref": "src/app.py"}
ENTRY = {"id": "E1", "question": "Where does it go?", "kind": "open", "why": "Two homes fit.",
         "options": OPTIONS, "recommended": "a"}
QUESTIONS = {"at": "2026-12-19T10:00:00Z", "run": "r-3",
             "entries": [ENTRY,
                         {"id": "E2", "question": "Which name?", "kind": "answered",
                          "answer": "The one in the README.", "source": SOURCE,
                          "options": OPTIONS, "recommended": "b", "irreversible": False},
                         {"id": "E3", "question": "Log it?", "kind": "assumption"}],
             "screenedAt": "2026-12-19T10:10:00Z", "screenRun": "r-4",
             "asked": 1, "assumed": 1, "answered": 1, "dropped": 0, "tooMany": ["Why?"]}
DECISION = {"id": "Q1", "question": "Where does it go?", "context": "BL-001 adds a file.",
            "options": OPTIONS, "recommended": "a", "reversible": True,
            "raisedAt": "2026-12-19T10:10:00Z", "raisedBy": "factory", "door": None,
            "deadline": "2026-12-21T10:10:00Z",
            "suggested": {"precedent": "D-001", "option": "b", "fits": True}}
ANSWER = {"by": "operator", "via": "tab", "at": "2026-12-19T11:00:00Z", "option": "b",
          "precedent": "D-002", "note": "Because.", "matched": False}
DECISIONS = [dict(DECISION, answer=ANSWER),
             {"id": "Q2", "question": "Anything else?", "options": [], "recommended": None,
              "reversible": False, "raisedAt": "2026-12-19T10:10:00Z", "raisedBy": "operator",
              "door": "schema", "deadline": None,
              "answer": {"by": "default", "at": "2026-12-21T10:10:00Z", "text": "No."}}]
ASSUMPTIONS = [{"question": "Log it?", "answer": "Yes, at INFO.", "source": None},
               {"question": "Which name?", "answer": "From the README.", "source": SOURCE}]
DECISION_RECORDS = {
    "questions": QUESTIONS,
    "decisions": DECISIONS,
    "assumptions": ASSUMPTIONS,
    "confirmedAt": "2026-12-19T12:00:00Z",
    "tooVague": 1,
}


def _with(base, **change):
    """A copy of `base` with `change` applied; a value of DROP removes the key."""
    out = dict(base)
    for key, value in change.items():
        if value is DROP:
            out.pop(key, None)
        else:
            out[key] = value
    return out


DROP = object()


class DecisionRecordsTest(unittest.TestCase):
    def set(self, **extra):
        data = _data()
        core.set_factory(data, "BL-001", dict(F, **extra))
        return data

    def refused(self, key, value, base=None):
        data = _data()
        with self.assertRaises(core.BacklogError) as ctx:
            core.set_factory(data, "BL-001", dict(base or F, **{key: value}))
        self.assertIn(f"factory.{key}", str(ctx.exception))
        self.assertNotIn("factory", data["items"][0])
        return str(ctx.exception)

    def test_vocabulary_and_limits(self):
        self.assertEqual(core.DECISION_RECORD_KEYS,
                         ("questions", "decisions", "assumptions", "confirmedAt", "tooVague"))
        self.assertEqual(core.DECISIONS_SCHEMA_VERSION, 4)
        self.assertEqual(core.FACTORY_STAGES,
                         ("groom", "triage", "questions", "screen", "decide", "build", "verify",
                          "review", "merge", "docs", "done", "parked"))
        self.assertEqual(core.ENTRY_KINDS, ("open", "assumption", "answered"))
        self.assertEqual(core.SOURCE_KINDS, ("file", "commit", "item", "precedent"))
        self.assertEqual(core.OPTION_KEYS, ("a", "b", "c", "d"))
        self.assertEqual(core.ANSWER_BY, ("operator", "default", "precedent"))
        self.assertEqual(core.ANSWER_VIA, ("tab", "cli", "telegram"))
        self.assertEqual(core.RAISED_BY, ("factory", "operator"))
        self.assertEqual((core.ENTRIES_MAX, core.DECISIONS_MAX, core.ASSUMPTIONS_MAX,
                          core.ASK_MAX), (12, 12, 12, 5))
        self.assertEqual((core.QUESTION_MAX, core.LABEL_MAX, core.LEADS_TO_MAX,
                          core.CONTEXT_MAX, core.ENTRY_ANSWER_MAX, core.WRITTEN_ANSWER_MAX,
                          core.NOTE_MAX), (160, 60, 160, 400, 400, 1000, 500))

    def test_every_record_is_accepted_and_writes_version_4(self):
        for key, value in DECISION_RECORDS.items():
            with self.subTest(key=key):
                data = self.set(**{key: value})
                self.assertEqual(data["schemaVersion"], 4)
                self.assertEqual(data["items"][0]["factory"][key], value)
                self.assertEqual(core.validate(data), [])
        data = self.set(**DECISION_RECORDS, **GOOD_RECORDS)
        self.assertEqual(data["schemaVersion"], 4)
        self.assertEqual(self.set(questions={"at": "t", "run": "r"})["schemaVersion"], 4)
        self.assertEqual(self.set(decisions=[], assumptions=[])["schemaVersion"], 4)

    def test_stage_screen_writes_version_4_and_its_attempts_are_accepted(self):
        data = self.set(stage="screen")
        self.assertEqual(data["schemaVersion"], 4)
        self.assertEqual(core.validate(data), [])
        data = self.set(attempts={"screen": 1, "questions": 2}, parkedFrom="screen")
        self.assertEqual(core.validate(data), [])

    def test_version_4_is_kept_when_the_keys_go_and_never_lowered(self):
        data = self.set(stage="screen", tooVague=1)
        core.set_factory(data, "BL-001", dict(F, selectedAt="2026-12-17T09:00:00Z"))
        self.assertEqual(data["schemaVersion"], 4)
        core.set_factory(data, "BL-001", dict(F))
        self.assertEqual(data["schemaVersion"], 4)
        core.set_factory(data, "BL-001", None)
        self.assertEqual(data["schemaVersion"], 4)
        self.assertEqual(core.validate(data), [])

    def test_a_front_half_record_alone_still_writes_version_3(self):
        self.assertEqual(self.set(selectedAt="2026-12-17T09:00:00Z")["schemaVersion"], 3)

    def test_a_decision_key_or_stage_screen_below_version_4_is_a_problem(self):
        for extra in [{"stage": "screen"}] + [{k: v} for k, v in DECISION_RECORDS.items()]:
            for version in (1, 2, 3):
                with self.subTest(extra=list(extra), version=version):
                    data = self.set(**extra)
                    data["schemaVersion"] = version
                    problems = core.validate(data)
                    self.assertTrue(any("schemaVersion: must be 4" in p for p in problems),
                                    problems)
        data = self.set(questions={"at": "t", "run": "r"})
        data["schemaVersion"] = 2
        self.assertFalse(any("must be 3" in p for p in core.validate(data)))

    def test_limits_are_inclusive(self):
        long_entry = dict(ENTRY, question="q" * 160, why="w" * 400,
                          options=[{"key": k, "label": "l" * 60, "leadsTo": "t" * 160}
                                   for k in core.OPTION_KEYS], recommended="d")
        entries = [dict(long_entry, id=f"E{n}") for n in range(1, 13)]
        self.assertEqual(self.set(questions=dict(QUESTIONS, entries=entries,
                                                 tooMany=["x" * 160] * 12))["schemaVersion"], 4)
        answered = dict(ENTRY, kind="answered", answer="a" * 400)
        self.assertEqual(self.set(questions=dict(QUESTIONS, entries=[answered]))["schemaVersion"],
                         4)
        decisions = [dict(DECISION, id=f"Q{n}", context="c" * 400, question="q" * 160,
                          answer={"by": "operator", "via": "cli", "at": "t", "text": "x" * 1000,
                                  "note": "n" * 500})
                     for n in range(1, 13)]
        self.assertEqual(self.set(decisions=decisions)["schemaVersion"], 4)
        assumptions = [{"question": "q" * 160, "answer": "a" * 400, "source": None}] * 12
        self.assertEqual(self.set(assumptions=assumptions)["schemaVersion"], 4)
        precedent = dict(DECISION, suggested={"precedent": "D-1234", "option": "a",
                                              "fits": False})
        self.assertEqual(self.set(decisions=[precedent])["schemaVersion"], 4)

    def test_bad_simple_records_are_refused_naming_the_key(self):
        for value in ("", 5, None):
            self.refused("confirmedAt", value)
        for value in (-1, True, 1.5, "1", None):
            self.refused("tooVague", value)

    def test_bad_questions_are_refused_naming_the_key(self):
        q = QUESTIONS
        bad = ["x", [], {"at": "t"}, {"run": "r"}, _with(q, extra=1), _with(q, at=5),
               _with(q, run=None), _with(q, screenedAt=5), _with(q, screenRun=[]),
               _with(q, asked=-1), _with(q, assumed=True), _with(q, answered=1.5),
               _with(q, dropped="0"), _with(q, tooMany="x"), _with(q, tooMany=[1]),
               _with(q, tooMany=["x"] * 13), _with(q, tooMany=["x" * 161]),
               _with(q, entries="x"), _with(q, entries=[ENTRY] * 13),
               _with(q, entries=[ENTRY, ENTRY])]
        for value in bad:
            with self.subTest(value=str(value)[:80]):
                self.refused("questions", value)

    def test_bad_entries_are_refused_naming_the_entry(self):
        bad = [
            "x", _with(ENTRY, id=DROP), _with(ENTRY, question=DROP), _with(ENTRY, kind=DROP),
            _with(ENTRY, extra=1), _with(ENTRY, id="E0"), _with(ENTRY, id="E13"),
            _with(ENTRY, id="Q1"), _with(ENTRY, id="E01"), _with(ENTRY, id=1),
            _with(ENTRY, question="q" * 161), _with(ENTRY, question=5),
            _with(ENTRY, kind="maybe"), _with(ENTRY, why="w" * 401), _with(ENTRY, why=5),
            _with(ENTRY, answer="a" * 401), _with(ENTRY, answer=5),
            _with(ENTRY, irreversible="no"),
            _with(ENTRY, source={"kind": "url", "ref": "x"}),
            _with(ENTRY, source={"kind": "file"}),
            _with(ENTRY, source={"kind": "file", "ref": 5}),
            _with(ENTRY, source={"kind": "file", "ref": "x", "note": "n"}),
            _with(ENTRY, source=None),
            _with(ENTRY, options=OPTIONS[:1], recommended="a"),
            _with(ENTRY, options=[dict(OPTIONS[0], key=k) for k in "abcd"] + [OPTIONS[0]]),
            _with(ENTRY, options=[OPTIONS[0], OPTIONS[0]]),
            _with(ENTRY, options=[OPTIONS[0], dict(OPTIONS[1], key="e")]),
            _with(ENTRY, options=[OPTIONS[0], dict(OPTIONS[1], label="l" * 61)]),
            _with(ENTRY, options=[OPTIONS[0], dict(OPTIONS[1], leadsTo="t" * 161)]),
            _with(ENTRY, options=[OPTIONS[0], dict(OPTIONS[1], extra=1)]),
            _with(ENTRY, options=[OPTIONS[0], {"key": "b", "label": "x"}]),
            _with(ENTRY, options="ab"),
            _with(ENTRY, recommended="c"), _with(ENTRY, recommended=5),
            _with(ENTRY, options=[], recommended="a"),
            _with(ENTRY, options=DROP, recommended="a"),
        ]
        for entry in bad:
            with self.subTest(entry=str(entry)[:100]):
                message = self.refused("questions", dict(QUESTIONS, entries=[entry]))
                self.assertIn("factory.questions.entries[0]", message)

    def test_bad_decisions_are_refused_naming_the_decision(self):
        d = DECISION
        bad = [
            "x", _with(d, id=DROP), _with(d, question=DROP), _with(d, options=DROP),
            _with(d, reversible=DROP), _with(d, raisedAt=DROP), _with(d, raisedBy=DROP),
            _with(d, extra=1), _with(d, id="Q0"), _with(d, id="Q13"), _with(d, id="E1"),
            _with(d, question="q" * 161), _with(d, context="c" * 401), _with(d, context=5),
            _with(d, options=OPTIONS[:1]), _with(d, options=[OPTIONS[0], OPTIONS[0]]),
            _with(d, options=[dict(OPTIONS[0], key=k) for k in "abcd"] + [OPTIONS[0]]),
            _with(d, recommended="c"), _with(d, options=[], recommended="a"),
            _with(d, reversible="yes"), _with(d, raisedAt=5), _with(d, raisedBy="model"),
            _with(d, door=5), _with(d, deadline=5),
            _with(d, suggested={"precedent": "D-1", "option": "a", "fits": True}),
            _with(d, suggested={"precedent": "P-001", "option": "a", "fits": True}),
            _with(d, suggested={"precedent": "D-001", "option": "c", "fits": True}),
            _with(d, suggested={"precedent": "D-001", "option": "a", "fits": "yes"}),
            _with(d, suggested={"precedent": "D-001", "option": "a"}),
            _with(d, suggested={"precedent": "D-001", "option": "a", "fits": True, "x": 1}),
            _with(d, suggested=None),
        ]
        for decision in bad:
            with self.subTest(decision=str(decision)[:100]):
                message = self.refused("decisions", [decision])
                self.assertIn("factory.decisions[0]", message)
        for value in ("x", {"id": "Q1"}, [DECISION, DECISION],
                      [dict(DECISION, id=f"Q{n % 12 + 1}") for n in range(13)]):
            with self.subTest(value=str(value)[:80]):
                self.refused("decisions", value)

    def test_bad_answers_are_refused_naming_the_answer(self):
        a = ANSWER
        bad = [
            "x", _with(a, by=DROP), _with(a, at=DROP), _with(a, option=DROP),
            _with(a, text="Both."), _with(a, extra=1), _with(a, by="model"), _with(a, at=5),
            _with(a, option="c"), _with(a, option=5), _with(a, option=DROP, text="x" * 1001),
            _with(a, option=DROP, text=5), _with(a, via=DROP), _with(a, via="email"),
            _with(a, by="default"), _with(a, by="precedent"),
            _with(a, precedent="D-01"), _with(a, precedent=5), _with(a, note="n" * 501),
            _with(a, note=5), _with(a, matched="no"),
        ]
        for answer in bad:
            with self.subTest(answer=str(answer)[:100]):
                message = self.refused("decisions", [dict(DECISION, answer=answer)])
                self.assertIn("factory.decisions[0].answer", message)
        no_options = _with(DECISION, options=[], recommended=None, suggested=DROP)
        self.refused("decisions", [dict(no_options, answer={"by": "default", "at": "t",
                                                            "option": "a"})])
        ok = [dict(no_options, answer={"by": "precedent", "at": "t", "text": "Yes.",
                                       "precedent": "D-003"})]
        self.assertEqual(self.set(decisions=ok)["schemaVersion"], 4)

    def test_bad_assumptions_are_refused_naming_the_key(self):
        good = ASSUMPTIONS[0]
        bad = ["x", [good] * 13, ["x"], [_with(good, source=DROP)], [_with(good, extra=1)],
               [_with(good, question="q" * 161)], [_with(good, answer="a" * 401)],
               [_with(good, question=5)], [_with(good, answer=None)],
               [_with(good, source={"kind": "url", "ref": "x"})], [_with(good, source="x")]]
        for value in bad:
            with self.subTest(value=str(value)[:80]):
                self.refused("assumptions", value)

    def test_the_decision_records_share_the_64_kib_limit(self):
        entries = [dict(ENTRY, id=f"E{n}", why="w" * 400) for n in range(1, 13)]
        decisions = [dict(DECISION, id=f"Q{n}", context="c" * 400,
                          answer={"by": "operator", "via": "cli", "at": "t", "text": "x" * 1000})
                     for n in range(1, 13)]
        big = {"at": "t", "run": "r", "verdict": "stands", "summary": "s",
               "pending": {"brief": "x" * (50 * 1024)}}
        with self.assertRaises(core.BacklogError) as ctx:
            core.set_factory(_data(), "BL-001", dict(
                F, groom=big, decisions=decisions,
                questions=dict(QUESTIONS, entries=entries)))
        self.assertIn("65536", str(ctx.exception))

    def test_edit_keeps_the_decision_records(self):
        data = self.set(stage="decide", **DECISION_RECORDS)
        item = core.edit_item(data, "BL-001", priority="high")
        self.assertEqual(item["factory"]["decisions"], DECISIONS)
        self.assertEqual(core.validate(data), [])


if __name__ == "__main__":
    unittest.main()
