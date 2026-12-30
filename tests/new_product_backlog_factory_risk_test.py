"""How dangerous a finished change is (factory_risk.py), which level merges
what (factory_merge.gates while merge.upTo is a level), and what the operator
reads of it. No model, no network, no real folder."""
import copy
import itertools
import os
import sys
import unittest
from pathlib import Path

os.environ["BACKLOG_FACTORY_NO_REAL_RUNS"] = "1"        # before the factory is imported

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import core  # noqa: E402
import factory_asks as asks  # noqa: E402
import factory_merge as merge  # noqa: E402
import factory_risk as risk  # noqa: E402
import factory_store as store  # noqa: E402
import factory_wireframe as wireframe  # noqa: E402
import support  # noqa: E402

HEAD = "2" * 40
DOOR = {"name": "auth", "matched": "word login"}
PROBLEM = "Somebody could not sign in until it is undone."


def config(up_to="medium", merge_mode="on", instructions="notes"):
    cfg = copy.deepcopy(store.DEFAULT_CONFIG)
    cfg["stages"]["build"].update(mode="on", instructions=instructions)
    cfg["stages"]["merge"]["mode"] = merge_mode
    cfg["merge"]["upTo"] = up_to
    return cfg


def item(level="low", build=None, triage=None, reviewed=None, **more):
    """An item ready to merge whose review rated it `level` (None: no
    rating). A value of None in an override takes the key out."""
    records = {
        "triage": {"route": "hands-off", "door": None},
        "build": {"outcome": "built", "head": HEAD, "door": None, "triedToPush": False,
                  "classes": ["-"], "files": 40, "lines": 4000, "binary": 1,
                  "testsChanged": ["tests/a_test.py"]},
        "verify": {"passed": True, "head": HEAD},
        "reviewed": {"verdict": "pass", "head": HEAD, "reason": "Fine.",
                     "risk": {"level": level, "why": PROBLEM}},
    }
    for key, change in (("build", build), ("triage", triage), ("reviewed", reviewed)):
        records[key].update(change or {})
    if level is None:
        del records["reviewed"]["risk"]
    return {"id": "BL-012", "name": "Export", "status": "in-progress",
            "factory": {"stage": "merge", **records, **more}}


def rating(level="low", **more):
    return {"risk": dict({"level": level, "why": PROBLEM}, **more)}


# One row for each reason code raises a rating, and what makes it true.
RAISING = {
    "not-rated": dict(level=None),
    "files": dict(build={"door": DOOR}),
    "flag": dict(triage={"door": DOOR}),
    "unseen": dict(reviewed={"withheld": ["a.bin: a binary file"]}),
    "not-plain": dict(reviewed={"notPlain": [{"file": "CLAUDE.md", "text": "x", "why": "y"}]}),
    "drawing": dict(reviewed={"undrawn": True}),
    "pushed": dict(build={"triedToPush": True}),
}


class KeptTest(unittest.TestCase):
    def test_a_rating_is_kept_as_core_takes_it(self):
        for level in core.RISK_LEVELS:
            self.assertEqual(risk.kept({"level": level, "why": PROBLEM}),
                             {"level": level, "why": PROBLEM})
        self.assertEqual(risk.kept({"level": "low", "why": "a\nb", "cleared": True, "x": 1}),
                         {"level": "low", "why": "a b", "cleared": True})
        for cleared in (False, None, "yes", 1):
            self.assertNotIn("cleared", risk.kept({"level": "low", "why": "a", "cleared": cleared}))

    def test_a_long_sentence_is_cut_and_never_costs_the_rating(self):
        found = risk.kept({"level": "medium", "why": "word " * 200})
        self.assertLessEqual(len(found["why"]), core.RISK_WHY_MAX)
        self.assertTrue(found["why"].endswith("word..."))

    def test_what_cannot_be_used_is_no_rating(self):
        for value in (None, "low", [], {}, {"level": "low"}, {"level": "none", "why": "a"},
                      {"level": ["low"], "why": "a"}, {"level": "Low", "why": "a"},
                      {"level": "low", "why": ""}, {"level": "low", "why": " .. "},
                      {"level": "low", "why": 7}, {"level": "low", "why": None}):
            with self.subTest(value=value):
                self.assertIsNone(risk.kept(value))

    def test_what_is_kept_passes_core(self):
        for why in (PROBLEM, "word " * 200, "x" * 900, "tab\there", "zero\u200bwidth", "é" * 400,
                    "\ud800 broken", "```code```"):
            with self.subTest(why=why[:20]):
                found = risk.kept({"level": "low", "why": why, "cleared": True})
                if found is not None:
                    self.assertEqual(core._validate_risk(found, "risk"), [])


class SchemaTest(unittest.TestCase):
    def test_with_kinds_the_schema_is_the_same_object(self):
        base = {"type": "object", "properties": {"verdict": {}}}
        self.assertIs(risk.schema(base, config("kinds")), base)
        for level in core.RISK_LEVELS:
            found = risk.schema(base, config(level))
            self.assertEqual(sorted(found["properties"]), ["risk", "verdict"])
        self.assertEqual(sorted(base["properties"]), ["verdict"])

    def test_it_holds_no_limit(self):
        # The CLI enforces one, and a paid review could end with no result.
        self.assertNotIn("required", risk.SCHEMA)
        for part in risk.SCHEMA["properties"].values():
            self.assertEqual(list(part), ["type"])


class RaisedTest(unittest.TestCase):
    def test_nothing_raises_a_plain_change(self):
        for level in core.RISK_LEVELS:
            self.assertEqual(risk.rated(item(level), config()),
                             {"level": level, "said": level, "why": PROBLEM, "raised": []})

    def test_each_reason_alone_makes_it_high(self):
        self.assertEqual(tuple(RAISING), risk.RAISES)
        for key, over in RAISING.items():
            with self.subTest(reason=key):
                found = risk.rated(item(**over), config())
                self.assertEqual((found["level"], found["raised"]), ("high", [key]))
                self.assertEqual(found["said"], None if key == "not-rated" else "low")

    def test_all_of_them_come_in_their_order(self):
        over = {"level": None}
        for change in RAISING.values():
            for key, value in change.items():
                if key != "level":
                    over[key] = dict(over.get(key) or {}, **value)
        self.assertEqual(risk.raised(item(**over), config()), list(risk.RAISES))

    def test_cleared_clears_a_flag_and_nothing_else(self):
        flagged = dict(triage={"door": DOOR})
        self.assertEqual(risk.raised(item(reviewed=rating(cleared=True), **flagged), config()), [])
        # The finished change touches a file of the list: no word clears that.
        both = item(build={"door": DOOR}, reviewed=rating(cleared=True), **flagged)
        self.assertEqual(risk.raised(both, config()), ["files"])
        # A review that did not see all of it can clear nothing.
        unseen = item(reviewed=dict(rating(cleared=True), withheld=["a.bin: x"]), **flagged)
        self.assertEqual(risk.raised(unseen, config()), ["flag", "unseen"])
        # A cleared without a usable rating beside it is none.
        broken = item(reviewed={"risk": {"level": "none", "why": "a", "cleared": True}}, **flagged)
        self.assertEqual(risk.raised(broken, config()), ["not-rated", "flag"])
        # With nothing flagged it changes nothing.
        self.assertEqual(risk.rated(item(reviewed=rating("medium", cleared=True)),
                                    config())["level"], "medium")

    def test_a_decision_that_was_hard_to_undo_is_a_flag(self):
        one = {"id": "Q1", "question": "Which login service?", "reversible": False}
        found = item(decisions=[one, dict(one, id="Q2", reversible=True)])
        self.assertEqual(risk.flags(found), [{"what": "decision", "why": "Which login service?"}])
        self.assertEqual(risk.raised(found, config()), ["flag"])

    def test_an_item_nobody_checked_is_flagged(self):
        it = item()
        del it["factory"]["triage"]["door"]
        self.assertEqual(risk.flags(it), [{"what": "flag", "why": risk.UNCHECKED}])
        del it["factory"]["triage"]
        self.assertEqual(risk.raised(it, config()), ["flag"])

    def test_an_instruction_edit_counts_while_the_mode_is_notes(self):
        edited = item(build={"instructions": [{"file": "CLAUDE.md", "added": 1, "deleted": 0}]})
        self.assertEqual(risk.raised(edited, config()), ["files"])
        self.assertEqual(risk.raised(edited, config(instructions="edit")), [])

    def test_missing_facts_count_against_the_change(self):
        for key, reason in (("door", "files"), ("triedToPush", "pushed")):
            it = item()
            del it["factory"]["build"][key]
            self.assertEqual(risk.raised(it, config()), [reason])

    def test_undrawn_reads_the_row_as_the_drawing_does(self):
        for screens, drawing in itertools.product((None, "small", "new"),
                                                  (None, {}, {"approved": {"at": "x"}})):
            obj = {"reviewed": {"screens": screens}, "wireframe": drawing}
            with self.subTest(obj=obj):
                self.assertIs(risk.undrawn(obj),
                              screens == "new" and wireframe.approved(obj) is None)
        self.assertIs(asks.undrawn, risk.undrawn)

    def test_no_function_raises_on_a_row_of_any_shape(self):
        for bad in (None, 5, [], {}, {"factory": None}, {"factory": []},
                    {"factory": {"build": 5, "reviewed": [], "triage": "x", "decisions": 7}},
                    {"factory": {"decisions": [None, 5, {}], "reviewed": {"risk": 5}}}):
            with self.subTest(row=bad):
                self.assertEqual(risk.rated(bad, config())["level"], "high")
                self.assertIs(risk.over(bad, config()), True)
                self.assertIs(risk.chose_to_merge(bad), False)
                risk.flags(bad)
                asks.risk_point(bad, config())


@support.builds_here
class GatesTest(unittest.TestCase):
    """merge.upTo at a level."""

    def test_each_level_against_each_rating(self):
        for limit, level in itertools.product(core.RISK_LEVELS, repeat=2):
            above = core.RISK_LEVELS.index(level) > core.RISK_LEVELS.index(limit)
            with self.subTest(limit=limit, level=level):
                self.assertEqual(merge.gates(item(level), config(limit)),
                                 ["risk"] if above else [])
                self.assertIs(merge.would_merge(item(level), config(limit, "report")), not above)

    def test_the_very_row_that_merges_at_a_level_is_held_by_kind(self):
        self.assertEqual(merge.gates(item(), config("kinds")),
                         ["class", "tests-changed", "size"])

    def test_at_high_what_code_raised_merges_too(self):
        for key, over in RAISING.items():
            with self.subTest(reason=key):
                self.assertEqual(merge.gates(item(**over), config("high")), [])
                self.assertEqual(merge.gates(item(**over), config("medium")), ["risk"])

    def test_what_holds_a_change_at_every_level(self):
        for limit in core.RISK_LEVELS:
            cfg = config(limit)
            with self.subTest(limit=limit):
                self.assertEqual(merge.gates(item(), config(limit, "off")), ["mode"])
                self.assertEqual(merge.gates(item(reviewed={"verdict": "escalate"}), cfg),
                                 ["escalated"])
                self.assertEqual(merge.gates(item(reviewed={"unfinished": ["No button."]}), cfg),
                                 ["escalated"])
                self.assertEqual(merge.gates(item(verify={"passed": False, "head": HEAD}), cfg),
                                 ["verify"])
                self.assertEqual(merge.gates(item(verify={"passed": True, "head": "3" * 40}), cfg),
                                 ["verify"])
                self.assertEqual(merge.gates(item(reviewed={"verdict": "changes"}), cfg),
                                 ["review"])
                self.assertEqual(merge.gates(item(reviewed={"head": "3" * 40}), cfg), ["review"])

    def test_the_operators_own_choice_of_a_route_holds_it(self):
        mine = {"route": "operator-merges", "confirmedBy": "operator", "chosen": True}
        cases = (
            ("the operator picked it", mine, True),
            ("they took what was proposed", dict(mine, chosen=False), False),
            ("confirmed before the key existed", {k: v for k, v in mine.items()
                                                  if k != "chosen"}, True),
            ("the factory settled it", dict(mine, confirmedBy="factory", chosen=False), False),
            ("triage or code chose it", {"route": "operator-merges"}, False),
            ("they picked hands-off", dict(mine, route="hands-off"), False),
        )
        for name, triage, holds in cases:
            with self.subTest(name):
                it = item(triage=dict(triage, door=None))
                self.assertEqual(merge.gates(it, config("high")), ["route"] if holds else [])

    def test_an_item_the_factory_proposed_merges_as_any_other(self):
        it = dict(item(), origin={"by": "factory", "item": "BL-001", "from": "build",
                                  "at": "2026-12-27T09:00:00Z", "text": "h" * 12})
        self.assertIn("noticed", merge.gates(it, config("kinds")))
        self.assertEqual(merge.gates(it, config("medium")), [])

    def test_a_row_of_no_shape_merges_at_no_level(self):
        for limit in core.RISK_LEVELS:
            found = merge.gates({"id": "BL-001", "factory": {"stage": "merge"}}, config(limit))
            self.assertIn("verify", found)
            self.assertIn("review", found)

    def test_the_reasons_come_in_cores_order(self):
        it = item("high", triage={"route": "operator-merges", "confirmedBy": "operator"},
                  reviewed={"verdict": "escalate"}, verify=None)
        found = merge.gates(it, config("low", "off"))
        self.assertEqual(found, ["mode", "route", "risk", "escalated", "verify"])
        self.assertEqual(found, [r for r in core.PR_REASONS if r in found])


class PointTest(unittest.TestCase):
    def ask(self, it, cfg=None, why=("risk",)):
        cfg = cfg or config()
        it["factory"]["pr"] = {"state": "open", "who": "operator", "why": list(why),
                               "number": 5}
        return asks.pull_ask(it, cfg)

    def test_the_rating_stands_first_with_the_reviewers_sentence(self):
        first = self.ask(item("high"))["look"][0]
        self.assertEqual(first["title"],
                         "It is rated high risk. You let the factory merge up to medium.")
        self.assertEqual(first["text"], PROBLEM)
        self.assertEqual((first["about"], first["by"]), ("risk", "code"))

    def test_what_code_raised_is_named_and_the_reviewers_word_beside_it(self):
        first = self.ask(item("low", build={"door": DOOR}))["look"][0]
        self.assertEqual(first["text"],
                         "It counts as high because it changes files you marked as hard to undo. "
                         "The reviewer called it low: " + PROBLEM)
        self.assertEqual(self.ask(item(None))["look"][0]["text"],
                         "It counts as high because the review gave no rating.")

    def test_every_reason_has_words_and_the_text_always_fits(self):
        self.assertLessEqual(set(risk.RAISES), set(asks.RISK))
        for size in range(1, len(RAISING) + 1):
            for keys in itertools.combinations([k for k in RAISING if k != "not-rated"], size):
                over = {}
                for key in keys:
                    for part, value in RAISING[key].items():
                        over[part] = dict(over.get(part) or {}, **value)
                over.setdefault("reviewed", {})["risk"] = {"level": "low", "why": "w" * 290 + "."}
                point = asks.risk_point(item(**over), config())
                self.assertLessEqual(len(point["text"]), core.ASK_TEXT_MAX)
                self.assertLessEqual(len(point["title"]), core.ASK_TITLE_MAX)
                self.assertTrue(core.is_plain_line(point["text"], core.ASK_TEXT_MAX))

    def test_it_is_said_only_while_it_is_the_reason(self):
        for it, why in ((item("high"), ()), (item("low"), ("base-moved",))):
            self.assertNotIn("risk", [p["about"] for p in self.ask(it, why=why)["look"]])

    def test_no_word_of_the_factory(self):
        for text in asks.RISK.values():
            for word in asks.FACTORY_WORDS:
                self.assertNotRegex(text.lower(), rf"\b{word}\b")

    def test_size_is_no_concern_of_a_project_that_merges_by_risk(self):
        self.assertIn("size", [c["key"] for c in asks.concerns(item(), config("kinds"))])
        self.assertNotIn("size", [c["key"] for c in asks.concerns(item(), config())])


if __name__ == "__main__":
    unittest.main()
