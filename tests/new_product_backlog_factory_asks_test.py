"""factory_asks: the concerns of a pull request, the ready-made sentences,
what is kept of what a review, a questions run or a groom wrote, and the ask
as it is shown."""
import copy
import json
import os
import re
import sys
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import core  # noqa: E402
import factory_asks as asks  # noqa: E402
import factory_merge as merge  # noqa: E402  (only to hold a repeated rule equal)
import factory_store as store  # noqa: E402
import factory_wireframe as wireframe  # noqa: E402

HEAD = "a" * 40
WHY = 'word "publish" in the notes'
EDIT = {"file": "CLAUDE.md", "added": 3, "deleted": 1}
# Values of every wrong kind: a row can arrive with a pull, edited by hand.
WRONG = (None, True, 0, -1, 2.5, "text", "\ud800", [], {}, [None], [[]], [{}], ["\ud800", 7],
         [{"file": 5}], {"x": 1}, [{"about": []}], {"changed": [], "points": 5, "after": {}})


def config(instructions="notes", **limits) -> dict:
    cfg = copy.deepcopy(store.DEFAULT_CONFIG)
    cfg["stages"]["build"]["instructions"] = instructions
    cfg["merge"].update(limits)
    return cfg


def row(build=None, reviewed=None, triage=None, verify=None, pr=None, **more) -> dict:
    """An item at merge whose records raise no concern, changed by what each
    argument holds (a value of None removes the key)."""
    records = {
        "build": {"outcome": "built", "head": HEAD, "files": 3, "lines": 40, "binary": 0,
                  "summary": "Added an Export button.", "door": None, "testsChanged": [],
                  "triedToPush": False, "method": "direct"},
        "triage": {"route": "hands-off", "door": None},
        "verify": {"head": HEAD, "passed": True},
        "reviewed": {"head": HEAD, "verdict": "pass", "reason": "It does what was asked."},
        "pr": {"state": "open", "who": "operator", "why": ["mode"]}}
    for key, change in (("build", build), ("triage", triage), ("verify", verify),
                        ("reviewed", reviewed), ("pr", pr)):
        records[key].update(change or {})
        records[key] = {k: v for k, v in records[key].items()
                        if v is not None or k == "door"}
    return {"id": "BL-012", "name": "Export", "factory": {"stage": "merge", **records, **more}}


def keys(found) -> list:
    return [entry["key"] for entry in found]


def facts(item, key, cfg=None, **kw):
    """The facts of one concern in force, or None."""
    return next((c["facts"] for c in asks.concerns(item, cfg or config(), **kw)
                 if c["key"] == key), None)


class VocabularyTest(unittest.TestCase):
    def test_the_tuples(self):
        self.assertEqual(asks.GIVEN + asks.OUTCOMES + (core.ASK_OWN,), core.ASK_ABOUT)
        self.assertEqual(asks.LATE, tuple(r for r in core.PR_REASONS if r in asks.LATE))
        self.assertEqual(asks.SETTINGS, ("mode", "route", "class"))
        # "noticed" is said by the point about where the item came from.
        # Every reason a pull request can carry is said somewhere.
        self.assertEqual(set(core.PR_REASONS),
                         set(asks.LATE) | set(asks.SETTINGS)
                         | {"door", "tests-changed", "size", "tried-to-push", "escalated",
                            "noticed", "risk"})
        self.assertEqual((asks.CHECKS_SHOWN, asks.CHECK_SHOWN),
                         (merge.FAILED_SHOWN, merge.FAILED_NAME_SHOWN))

    def test_the_module_imports_no_other_factory_module(self):
        text = (SCRIPTS / "factory_asks.py").read_text(encoding="utf-8")
        found = re.findall(r"^\s*(?:import|from) (\w+)", text, re.M)
        self.assertEqual(set(found), {"__future__", "re", "shlex", "core", "factory_store",
                                      "factory_noticed", "factory_risk", "factory_steps"})


class ConcernsTest(unittest.TestCase):
    def test_a_quiet_row_has_none(self):
        self.assertEqual(asks.concerns(row(), config()), [])

    def test_all_of_them_in_order(self):
        item = row(build={"door": {"name": "deploy", "matched": "path ci.yml"},
                          "testsChanged": ["tests/a_test.py"], "files": 11, "triedToPush": True,
                          "instructions": [EDIT], "method": "full", "reviewedLast": False,
                          "replayed": True},
                   reviewed={"withheld": ["binary: 1 file(s)"]})
        self.assertEqual(keys(asks.concerns(item, config("edit"))), list(asks.GIVEN))

    def test_the_door_of_the_triage_record(self):
        item = row(triage={"door": {"name": "deploy", "matched": WHY}})
        self.assertEqual(facts(item, "door"), {"name": "deploy", "why": WHY, "inChange": False,
                                               "instructionEdit": False, "edited": [],
                                               "withheld": False})

    def test_the_door_of_the_finished_change_is_read_first(self):
        item = row(triage={"door": {"name": "deploy", "matched": WHY}},
                   build={"door": {"name": "schema", "matched": "path db/a.sql"},
                          "instructions": [EDIT]})
        self.assertEqual(facts(item, "door"), {"name": "schema", "why": "path db/a.sql",
                                               "inChange": True, "instructionEdit": False,
                                               "edited": [], "withheld": False})

    def test_an_instruction_edit_counts_as_the_door_only_in_notes(self):
        item = row(build={"instructions": [EDIT, dict(EDIT, file="docs/AGENTS.md")]})
        self.assertEqual(facts(item, "door"),
                         {"name": "", "why": "CLAUDE.md, docs/AGENTS.md", "inChange": False,
                          "instructionEdit": True, "edited": [], "withheld": False})
        self.assertIsNone(facts(item, "instructions"))
        self.assertIsNone(facts(item, "door", config("edit")))
        self.assertEqual(facts(item, "instructions", config("edit"))["files"],
                         [EDIT, dict(EDIT, file="docs/AGENTS.md")])
        # Beside a flag from the triage it still stands: only the edit must be looked at.
        both = row(build={"instructions": [EDIT]},
                   triage={"door": {"name": "deploy", "matched": WHY}})
        self.assertIs(facts(both, "door")["instructionEdit"], True)

    def test_the_door_names_the_instruction_files_the_build_edited(self):
        flag = {"door": {"name": "agent-settings", "matched": "path CLAUDE.md"}}
        edits = [EDIT, EDIT, dict(EDIT, file="docs/AGENTS.md")]
        found = facts(row(triage=flag, build={"instructions": edits}), "door", config("edit"))
        self.assertEqual(found["edited"], ["CLAUDE.md", "docs/AGENTS.md"])
        # None where the change itself matched, or where the edit is the thing to look at.
        inside = row(triage=flag, build={"instructions": edits, "door": flag["door"]})
        self.assertEqual(facts(inside, "door", config("edit"))["edited"], [])
        self.assertEqual(facts(row(triage=flag, build={"instructions": edits}), "door")["edited"],
                         [])
        self.assertEqual(facts(row(triage=flag), "door", config("edit"))["edited"], [])

    def test_a_door_with_no_reason(self):
        self.assertEqual(facts(row(triage={"door": {"name": "deploy", "matched": 5}}),
                               "door")["why"], "")

    def test_changed_tests(self):
        five = [f"tests/{n}_test.py" for n in range(5)]
        item = row(build={"testsChanged": five}, verify={"baseTests": "pass"})
        self.assertEqual(facts(item, "tests-changed"),
                         {"files": five, "more": 0, "count": 5, "baseTests": "pass"})
        item = row(build={"testsChanged": five + ["tests/x_test.py"]},
                   verify={"baseTests": "fail"})
        self.assertEqual(facts(item, "tests-changed"),
                         {"files": five, "more": 1, "count": 6, "baseTests": "fail"})
        self.assertIsNone(facts(row(build={"testsChanged": five}), "tests-changed")["baseTests"])

    def test_the_size_at_its_limits_and_one_past(self):
        cfg = config(maxFiles=10, maxLines=300)
        self.assertIsNone(facts(row(build={"files": 10, "lines": 300}), "size", cfg))
        self.assertEqual(facts(row(build={"files": 11, "lines": 300}), "size", cfg),
                         {"files": 11, "lines": 300, "binary": 0, "maxFiles": 10,
                          "maxLines": 300})
        for change in ({"lines": 301}, {"binary": 1}, {"binary": None}, {"files": None},
                       {"lines": True}, {"binary": False}, {"lines": -1}, {"files": "3"}):
            with self.subTest(change=change):
                item = row(build=change)
                self.assertIsNotNone(facts(item, "size", cfg))
                self.assertIn("size", merge.gates(item, cfg))
        self.assertIsNone(facts(row(build={"files": None}), "size", cfg)["files"])

    def test_the_flags_of_the_build(self):
        self.assertEqual(facts(row(build={"triedToPush": True}), "tried-to-push"), {})
        self.assertEqual(facts(row(build={"triedToPush": None}), "tried-to-push"), {})
        self.assertEqual(facts(row(build={"replayed": True}), "replayed"), {})
        self.assertIsNone(facts(row(build={"replayed": False}), "replayed"))
        full = {"method": "full", "reviewedLast": False}
        self.assertEqual(facts(row(build=full), "unreviewed-end"), {"withheld": False})
        for quiet in (dict(full, reviewedLast=True), dict(full, method="direct"),
                      {"method": "full"}):
            self.assertIsNone(facts(row(build=quiet), "unreviewed-end"))

    def test_what_the_reviewer_was_not_shown(self):
        item = row(reviewed={"withheld": ["from the row"]})
        self.assertEqual(facts(item, "withheld"), {"what": ["from the row"]})
        self.assertEqual(facts(item, "withheld", withheld=["from the caller"]),
                         {"what": ["from the caller"]})
        self.assertIsNone(facts(item, "withheld", withheld=[]))
        most = [str(n) for n in range(core.WITHHELD_MAX + 1)]
        self.assertEqual(facts(row(), "withheld", withheld=most)["what"], most[:-1])

    def test_the_unreviewed_end_knows_whether_anything_was_withheld(self):
        # The same source as the `withheld` concern: the two never disagree.
        full = {"method": "full", "reviewedLast": False}
        cases = [(["a.png"], None), ([], None), (["a.png"], []), ([], ["a.png"]), ("x", None),
                 ([5, ""], None), (None, ["", None])]
        for stored, given in cases:
            with self.subTest(stored=stored, given=given):
                item = row(build=full, reviewed={"withheld": stored})
                force = {c["key"]: c["facts"]
                         for c in asks.concerns(item, config(), withheld=given)}
                self.assertIs(force["unreviewed-end"]["withheld"], "withheld" in force)
                if given is None:
                    self.assertEqual(asks.facts_for("unreviewed-end", item, config()),
                                     force["unreviewed-end"])

    def test_the_outcomes_of_a_review(self):
        def said(**reviewed):
            return asks.outcomes({"reviewed": reviewed})

        most = {"unfinished": ["x"], "notPlain": [{}], "verdict": "escalate", "offDrawing": [{}]}
        self.assertEqual(said(verdict="pass", notPlain=[], unfinished=[], offDrawing=[]), [])
        self.assertEqual(said(**most, undrawn=True), list(asks.OUTCOMES[:-1]))
        self.assertEqual(said(**most, screens="small"),
                         [key for key in asks.OUTCOMES if key != "undrawn"])
        # A damaged pair: a screen nobody approved is not also a small change.
        self.assertEqual(said(screens="small", undrawn=True), ["undrawn"])
        for value in WRONG:
            self.assertEqual(asks.outcomes(value), [])
            self.assertEqual(asks.outcomes({"reviewed": value}), [])

    def test_a_new_screen_without_an_approved_drawing_is_read_from_the_row(self):
        drawn = {"at": "t", "run": "r", "round": 1}
        approved = dict(drawn, approved={"at": "t", "via": "tab"})
        for reviewed, record, found in (
                ({"screens": "new"}, None, True), ({"screens": "new"}, drawn, True),
                ({"screens": "new"}, dict(drawn, approved=True), True),
                ({"screens": "new"}, approved, False), ({"screens": "small"}, None, False),
                ({"undrawn": True}, approved, True), ({"undrawn": 1}, None, False), ({}, None, False)):
            obj = {"reviewed": reviewed, "wireframe": record}
            with self.subTest(obj=obj):
                self.assertIs(asks.undrawn(obj), found)
                self.assertIs("undrawn" in asks.outcomes(obj), found)
                # The same reading of an approval as the stage's own.
                self.assertIs(asks.undrawn({"reviewed": {"screens": "new"}, "wireframe": record}),
                              wireframe.approved(obj) is None)
        for value in WRONG:
            self.assertIs(asks.undrawn(value), False)
            self.assertIs(asks.undrawn({"reviewed": value, "wireframe": value}), False)

    def test_the_late_ones_in_their_order(self):
        self.assertEqual(asks.late({"why": list(reversed(core.PR_REASONS))}), list(asks.LATE))
        self.assertEqual(asks.late({"why": ["mode", "door", "size"]}), [])
        for value in WRONG:
            self.assertEqual(asks.late(value), [])
            self.assertEqual(asks.late({"why": value}), [])

    def test_what_always_needs_a_look(self):
        self.assertEqual(asks.NOT_A_LOOK, ("screen-changed",))
        for key in asks.LATE + asks.OUTCOMES + ("withheld", "tried-to-push"):
            if key not in asks.NOT_A_LOOK:
                self.assertIs(asks.always_look(key, {}), True, key)
        for key in ("size", "instructions", "unreviewed-end", "replayed", "own", "mode",
                    "screen-changed"):
            self.assertIs(asks.always_look(key, {}), False, key)
        self.assertIs(asks.always_look("door", {"inChange": True}), True)
        self.assertIs(asks.always_look("door", {"instructionEdit": True}), True)
        self.assertIs(asks.always_look("door", {"inChange": False}), False)
        self.assertIs(asks.always_look("door", {"withheld": True}), True)
        self.assertIs(asks.always_look("tests-changed", {"baseTests": "pass"}), False)
        self.assertIs(asks.always_look("tests-changed", {"baseTests": "fail"}), True)
        self.assertIs(asks.always_look("tests-changed", {"baseTests": None}), True)
        self.assertIs(asks.always_look("unreviewed-end", {"withheld": True}), True)
        self.assertIs(asks.always_look("unreviewed-end", {"withheld": False}), False)

    def test_rows_of_wrong_shapes_raise_nothing(self):
        for value in WRONG:
            items = [value, {"factory": value}]
            for record in ("build", "reviewed", "triage", "verify", "pr"):
                items.append({"factory": {record: value}})
                for key in ("door", "testsChanged", "files", "lines", "binary", "triedToPush",
                            "instructions", "method", "reviewedLast", "withheld", "notPlain",
                            "unfinished", "reason", "verdict", "baseTests", "head", "seen", "why",
                            "screens", "offDrawing", "undrawn"):
                    items.append(row(**{record: {key: value}}))
            items.append(row(pr={"seen": {"failed": value}}))
            for item in items:
                with self.subTest(item=repr(item)[:90]):
                    for cfg in (config(), config("edit"), None, {"merge": value, "stages": value}):
                        for found in asks.concerns(item, cfg, withheld=value):
                            asks.ready(found["key"], found["facts"], "merge")
                        for found in asks.concerns(item, cfg):
                            asks.ready(found["key"], found["facts"], "push")
                    for key in asks.OUTCOMES + asks.LATE:
                        asks.ready(key, asks.facts_for(key, item, config()), "merge")


class FactsForTest(unittest.TestCase):
    def failed(self, *names, **verify):
        return asks.facts_for("checks-failed", row(pr={"seen": {"failed": list(names)}},
                                                   verify=verify), config())

    def test_failed_checks(self):
        self.assertEqual(self.failed("Build"), {"names": ["Build"], "more": 0, "verified": True})
        self.assertEqual(self.failed(*"abc")["more"], 0)
        self.assertEqual(self.failed(*"abcd"), {"names": ["a", "b", "c"], "more": 1,
                                                "verified": True})
        self.assertIs(self.failed("a", passed=False)["verified"], False)
        self.assertIs(self.failed("a", head="b" * 40)["verified"], False)

    def test_check_names_are_cleaned_as_the_merge_step_cleans_them(self):
        for name in ("n" * 50, "n" * 51, "a;b", "a\nb", "\x1b[31mred", "x" * 46 + " yyyyyy"):
            with self.subTest(name=name):
                found = self.failed(name)["names"]
                self.assertLessEqual(len(found[0]), 50)
                self.assertEqual(merge.failed_words({"seen": {"failed": [name]}}),
                                 merge.REASON_WORDS["checks-failed"] + ": " + found[0])

    def test_the_reviews_reason_is_cut_to_whole_words(self):
        def reason(text):
            return asks.facts_for("escalated", row(reviewed={"reason": text}), config())["reason"]
        self.assertEqual(reason("r" * 300), "r" * 300)
        self.assertEqual(reason("word " * 60 + "end"), "word " * 58 + "word...")
        self.assertLessEqual(len(reason("r" * 301)), 300)
        self.assertEqual(reason(None), "")

    def test_the_other_two_outcomes_and_the_rest(self):
        one = {"file": "CLAUDE.md", "text": "t", "why": "w"}
        item = row(reviewed={"notPlain": [one, one, dict(one, file="docs/AGENTS.md")],
                             "unfinished": ["No page shows it.", "More."]})
        self.assertEqual(asks.facts_for("not-plain", item, config()),
                         {"file": "CLAUDE.md and 1 other file", "count": 3})
        self.assertEqual(asks.facts_for("unfinished", item, config()),
                         {"first": "No page shows it."})
        item = row(reviewed={"notPlain": [one]})
        self.assertEqual(asks.facts_for("not-plain", item, config()),
                         {"file": "CLAUDE.md", "count": 1})
        for key in asks.LATE:
            if key != "checks-failed":
                self.assertEqual(asks.facts_for(key, item, config()), {})

    def test_a_real_difference_from_the_drawing_is_named_first(self):
        def said(*entries):
            return asks.facts_for("off-drawing", row(reviewed={"offDrawing": list(entries)}),
                                  config())

        small = {"what": "The button is at the top.", "why": "The form scrolls.", "real": False}
        gone = {"what": "No heading.", "why": "There is no room.", "real": True}
        self.assertEqual(said(small), {"first": "The button is at the top: The form scrolls.",
                                       "count": 1})
        self.assertEqual(said(small, gone), {"first": "No heading: There is no room.",
                                             "count": 2})
        self.assertEqual(said({"what": "No heading."}), {"first": "No heading.", "count": 1})
        self.assertEqual(said({"what": "Is it gone?", "why": "Yes!"})["first"],
                         "Is it gone? Yes!")
        self.assertEqual(said({"why": "x"}, {"what": "...", "why": "x"}, None, 5),
                         {"first": "", "count": 0})

    def test_a_full_stop_is_added_only_where_there_is_no_end_mark(self):
        for first, shown in (("No heading", "No heading."), ("No heading.", "No heading."),
                             ("Is it gone?", "Is it gone?"), ("Gone!", "Gone!"),
                             ("No heading...", "No heading...")):
            with self.subTest(first=first):
                self.assertEqual(asks.ready("off-drawing", {"first": first, "count": 1},
                                            "merge")["text"], shown)
                self.assertEqual(asks.ready("off-drawing", {"first": first, "count": 2},
                                            "merge")["text"],
                                 f"One of them: {shown} The detail lists them all.")

    def test_a_small_change_says_when_the_reviewer_was_not_shown_all(self):
        for withheld, found in (([], False), (["a.png"], True), ("x", False)):
            item = row(reviewed={"screens": "small", "withheld": withheld})
            self.assertEqual(asks.facts_for("screen-changed", item, config()),
                             {"withheld": found})


DOOR = {"name": "deploy", "why": WHY, "inChange": False, "instructionEdit": False}
TESTS = {"files": ["tests/a_test.py", "tests/b_test.py"], "more": 0, "count": 2,
         "baseTests": "pass"}
SIZE = {"files": 12, "lines": 785, "binary": 0, "maxFiles": 10, "maxLines": 300}
OUTSIDE = ("The factory's own checks passed, so the fault may lie outside the code. Open the "
           "failed check before you {verb}.")
READ_LINES = ("An instruction file is read by every later session. Read the lines listed in the "
              "detail before you {verb}.")
WATCHED = ("The factory compared only the names of the changed files with that flag, and none "
           "matched. It cannot tell whether the change itself is hard to undo, so read it with "
           "that in mind before you {verb}.")
EDITS = ("By the names of its files the finished change did not match that flag, and the factory "
         "cannot tell more. It does edit CLAUDE.md, docs/AGENTS.md, which this project lets a "
         "build do. Read it with that in mind before you {verb}.")
EDITED = ["CLAUDE.md", "docs/AGENTS.md"]
# (the entry of SENTENCES, the concern, its facts, the level, the title, the text)
SAID = [
    ("checks-failed", "checks-failed", {"names": ["Build"], "more": 0, "verified": True}, "look",
     'GitHub\'s "Build" check failed on this change.', OUTSIDE),
    ("checks-failed, several", "checks-failed",
     {"names": ["Build", "Lint", "Types"], "more": 2, "verified": True}, "look",
     "These checks failed on GitHub: Build, Lint, Types and 2 more.",
     OUTSIDE.replace("check before", "checks before")),
    ("checks-failed, no name", "checks-failed", {"names": [], "more": 0, "verified": True},
     "look", "A check failed on GitHub on this change.", OUTSIDE),
    ("checks-failed", "checks-failed", {"names": ["Build"], "more": 0, "verified": False}, "look",
     'GitHub\'s "Build" check failed on this change.', "Open what failed before you {verb}."),
    ("base-moved", "base-moved", {}, "look", "Main has moved on since this was built.",
     "The change was tested against an older main. The two together have not been tested."),
    ("checks-missing", "checks-missing", {}, "look",
     "No check on GitHub has reported on this change.",
     "The project runs checks there, and none has answered. Look at the pull request's checks "
     "before you merge."),
    ("checks-unknown", "checks-unknown", {}, "look",
     "A check on GitHub gave a result the factory cannot read.",
     "Look at the pull request's checks before you merge."),
    ("checks-timeout", "checks-timeout", {}, "look", "The checks on GitHub have not finished.",
     "They have run longer than the factory waits. Look at them before you merge."),
    ("taken-over", "taken-over", {}, "look",
     "Someone changed this pull request outside the factory.",
     "The factory no longer acts on it. Read what changed; merging or closing it is yours."),
    ("tip-moved", "tip-moved", {}, "look",
     "The branch no longer holds the version that was reviewed.",
     "Something else was pushed to it. Compare the branch with what was reviewed before you do "
     "anything with it."),
    ("branch-exists", "branch-exists", {}, "look", "A branch with this name is already on GitHub.",
     "The factory will not push over it. Remove or rename that branch, then push again."),
    ("repo-changed", "repo-changed", {}, "look",
     "This pull request was opened in another repository than the project points at now.",
     "Nothing is pushed or merged for it until the project points back."),
    ("refused", "refused", {}, "look", "GitHub refused the merge.",
     "Usually a rule on the repository, such as a required review. Open the pull request to see "
     "what GitHub asks for."),
    ("verify", "verify", {}, "look",
     "The factory's own checks did not pass on this version of the change.",
     "Do not merge it as it is."),
    ("review", "review", {}, "look", "This version of the change has no passing review.",
     "Do not merge it as it is."),
    ("withheld", "withheld", {"what": [
        "binary: 1 file(s) git counts as binary, not shown: a.png",
        "cut: 1 file(s) with lines cut at 2000 characters: b.csv"]},
     "look", "The reviewer was not shown the whole change.",
     "What it missed: 1 file that cannot be read as text (a.png); the ends of very long lines in "
     "b.csv. Read those parts yourself before you {verb}."),
    ("escalated", "escalated", {"reason": "It changes who can see a report."}, "look",
     "The reviewer asked for a person to decide.", "It changes who can see a report."),
    ("escalated, no reason", "escalated", {"reason": ""}, "look",
     "The reviewer asked for a person to decide.",
     "It gave no reason. Read the change before you {verb}."),
    ("not-plain", "not-plain", {"file": "CLAUDE.md", "count": 1}, "look",
     "A line added to CLAUDE.md may not be a plain fact.", READ_LINES),
    ("not-plain, several", "not-plain", {"file": "CLAUDE.md", "count": 2}, "look",
     "2 lines added to CLAUDE.md may not be plain facts.", READ_LINES),
    ("unfinished", "unfinished", {"first": "No page shows the new value."}, "look",
     "The reviewer found the change unfinished.", "No page shows the new value."),
    ("unfinished, no text", "unfinished", {"first": ""}, "look",
     "The reviewer found the change unfinished.",
     "It did not say what is missing. Read the change before you {verb}."),
    ("tried-to-push", "tried-to-push", {}, "look",
     "The build tried to push its work by itself and was stopped.",
     "A build should never do that. Read the change with extra care."),
    ("door, in the change", "door",
     dict(DOOR, inChange=True, name="public-interface", why="path api/shared/auth.js"), "look",
     "It changes something marked as hard to undo.",
     'The change touches the path api/shared/auth.js, which the project\'s "public-interface" '
     "flag watches. Read that part before you {verb}."),
    ("door, in the change, no reason", "door", dict(DOOR, inChange=True, why=""), "look",
     "It changes something marked as hard to undo.",
     'The change itself matched the project\'s "deploy" flag. Read it before you {verb}.'),
    ("door, in the change, no name", "door", dict(DOOR, inChange=True, name="", why="path db/a.sql"),
     "look", "It changes something marked as hard to undo.",
     "The change touches the path db/a.sql, which the project flags as hard to undo. Read that "
     "part before you {verb}."),
    ("door, in the change, no name, no reason", "door",
     dict(DOOR, inChange=True, why="", name=""), "look",
     "It changes something marked as hard to undo.",
     "The change itself matched one of the project's flags for things that are hard to undo. "
     "Read it before you {verb}."),
    ("door, an instruction edit", "door",
     {"name": "", "why": "CLAUDE.md, docs/AGENTS.md", "inChange": False, "instructionEdit": True},
     "look", "It edits CLAUDE.md, docs/AGENTS.md, and builds are no longer allowed to.",
     "The project's setting changed after this was built. Read the added lines before you "
     "{verb}."),
    ("door", "door", DOOR, "look",
     'It was flagged as possibly hard to undo because of the word "publish" in the notes.',
     WATCHED),
    ("door", "door", dict(DOOR, why='word "publish" in the groomed notes'), "look",
     'It was flagged as possibly hard to undo because of the word "publish" in the suggested '
     "notes.", WATCHED),
    ("door", "door", dict(DOOR, why=f"carried from BL-004 by a merge: {WHY}"), "look",
     'It was flagged as possibly hard to undo because of the word "publish" in the notes, '
     "carried over from BL-004.", WATCHED),
    ("door, no reason", "door", dict(DOOR, why=""), "look",
     "It was flagged as possibly hard to undo.", WATCHED),
    ("door, beside an edit", "door", dict(DOOR, edited=EDITED), "look",
     'It was flagged as possibly hard to undo because of the word "publish" in the notes.',
     EDITS),
    ("door, beside an edit, no reason", "door", dict(DOOR, why="", edited=EDITED), "look",
     "It was flagged as possibly hard to undo.", EDITS),
    ("tests-changed", "tests-changed", TESTS, "know",
     "It changed 2 test files that already existed.",
     "The tests that were already there still pass unchanged."),
    ("tests-changed, not passed", "tests-changed",
     dict(TESTS, files=["tests/a_test.py"], count=1, baseTests=None), "look",
     "It changed 1 test file that already existed.",
     "The tests as they were before fail on the new code, or could not be run. Read what "
     "changed in tests/a_test.py."),
    ("size", "size", SIZE, "know", "It is a large change: 12 files, 785 lines.", ""),
    ("size, binary", "size", dict(SIZE, files=2, lines=9, binary=1), "know",
     "It changes 1 file that cannot be read as text, such as an image.", ""),
    ("size, unknown", "size", dict(SIZE, lines=None), "know",
     "The size of this change is not known.", ""),
    ("instructions", "instructions", {"files": [EDIT]}, "know",
     "It edited CLAUDE.md: 3 lines added, 1 removed.", ""),
    ("instructions", "instructions",
     {"files": [dict(EDIT, added=1, deleted=0), dict(EDIT, file="docs/AGENTS.md", added=0)]},
     "know", "It edited CLAUDE.md, docs/AGENTS.md: 1 line added, 1 removed.", ""),
    ("unreviewed-end", "unreviewed-end", {"withheld": False}, "know",
     "The build's last changes were not checked inside the build.",
     "The final review read them."),
    ("unreviewed-end, withheld", "unreviewed-end", {"withheld": True}, "look",
     "The build's last changes were not checked inside the build.",
     "The final review was not shown the whole change either. Read the whole change yourself "
     "before you {verb}."),
    ("replayed", "replayed", {}, "know",
     "This is an earlier build of the item, moved onto a newer main without building again.",
     ""),
    ("undrawn", "undrawn", {}, "look",
     "It has a new or rearranged screen whose drawing you have not approved.",
     "Look at the screen before you {verb}: how it is laid out is not agreed yet."),
    ("off-drawing", "off-drawing", {"first": "The button is at the top: the form scrolls",
                                    "count": 1}, "look",
     "It differs from the drawing you approved.",
     "The button is at the top: the form scrolls."),
    ("off-drawing, several", "off-drawing", {"first": "No heading: there is no room", "count": 3},
     "look", "It differs from the drawing you approved in 3 places.",
     "One of them: No heading: there is no room. The detail lists them all."),
    ("off-drawing, no text", "off-drawing", {"first": "", "count": 0}, "look",
     "It differs from the drawing you approved.",
     "It is not said how. Compare the two before you {verb}."),
    ("screen-changed", "screen-changed", {}, "know",
     "The reviewer found a small change to a screen that was already there.",
     "It says the change follows what that screen already does."),
    ("screen-changed, withheld", "screen-changed", {"withheld": True}, "know",
     "The reviewer found a small change to a screen that was already there.",
     "As far as the reviewer was shown, it is small and follows what that screen already does."),
]
P = "folder/" * 42 + "name.md"              # 301 characters: cut to core.PATH_MAX, then to fit
LONG = [
    ("checks-failed", {"names": ["n" * 50] * 3, "more": 7, "verified": True}),
    ("withheld", {"what": ["w" * 200] * 10}), ("escalated", {"reason": "r" * 1000}),
    ("escalated", {"reason": "word " * 200}), ("not-plain", {"file": P, "count": 1}),
    ("not-plain", {"file": P, "count": 10}), ("unfinished", {"first": "f" * 400}),
    ("off-drawing", {"first": "f" * 400, "count": 12}),
    ("off-drawing", {"first": "f" * 400, "count": 1}),
    ("door", dict(DOOR, why='word "' + "w" * 200 + '" in the description')),
    ("door", dict(DOOR, why="path " + P)), ("door", dict(DOOR, why="x" * 400)),
    ("door", dict(DOOR, why=f"carried from BL-004 by a merge: path {P}")),
    ("door", dict(DOOR, inChange=True, name="n" * 200, why="path " + P)),
    ("door", dict(DOOR, inChange=True, name="", why="path " + P)),
    ("door", {"why": ", ".join([P] * 10), "instructionEdit": True}),
    ("door", dict(DOOR, why="path " + P, edited=[P] * 10)),
    ("tests-changed", dict(TESTS, files=[P] * 5, more=45, count=50, baseTests="fail")),
    ("size", dict(SIZE, files=10 ** 9, lines=10 ** 9)),
    ("instructions", {"files": [dict(EDIT, file=P, added=10 ** 6, deleted=10 ** 6)] * 10}),
]


def factory_words(text) -> list:
    """The words of FACTORY_WORDS in `text`: as whole words, or as written
    for an entry with a space at its end."""
    said = text.casefold()
    return [word for word in asks.FACTORY_WORDS
            if (word in said if word.endswith(" ")
                else re.search(rf"(?<!\w){re.escape(word)}(?!\w)", said))]


class SentencesTest(unittest.TestCase):
    def sound(self, text, most):
        """One plain line within its limit, in the voice, with no mark left."""
        self.assertTrue(core.is_plain_line(text, most), (len(text), text))
        self.assertEqual(factory_words(text), [], text)
        self.assertNotRegex(text, r"[{}]|\s\s|\.\.\.\.|None")

    def test_every_sentence_word_for_word(self):
        for name, key, given, level, title, text in SAID:
            for verb in ("merge", "push"):
                with self.subTest(name=name, verb=verb):
                    self.assertEqual(asks.ready(key, given, verb),
                                     {"about": key, "level": level, "title": title,
                                      "text": text.replace("{verb}", verb), "by": "code"})

    def test_every_entry_of_the_table_is_said(self):
        self.assertEqual({said[0] for said in SAID}, set(asks.SENTENCES))
        self.assertEqual({said[1] for said in SAID},
                         set(asks.GIVEN + asks.OUTCOMES + asks.LATE))
        for name, entry in asks.SENTENCES.items():
            self.assertEqual(set(entry), {"level", "title", "text"}, name)
            self.assertIn(entry["level"], core.ASK_LEVELS, name)

    def test_every_sentence_is_in_the_voice_and_within_its_limits(self):
        cases = [(key, given) for _name, key, given, *_rest in SAID] + LONG
        for key, given in cases:
            for verb in ("merge", "push"):
                with self.subTest(key=key, given=str(given)[:60], verb=verb):
                    point = asks.ready(key, given, verb)
                    self.sound(point["title"], core.ASK_TITLE_MAX)
                    if point["text"]:
                        self.sound(point["text"], core.ASK_TEXT_MAX)
        for text in (*asks.STANDING.values(), asks.UNKNOWN, asks.STANDING_NOTED,
                     *(said.format(door="money") for said in asks.FLAGGED_BY.values()),
                     asks.STANDING_UNNAMED.format(verb="merge"),
                     asks.STANDING_UNNAMED.format(verb="push")):
            self.sound(text, core.ASK_TEXT_MAX)
        self.sound(asks.AFTER_NOTES.format(notes="1 note", files="CLAUDE.md"),
                   core.ASK_AFTER_MAX)

    def test_the_limits_hold_however_long_a_carried_origin_is(self):
        carried = f"carried from {'n' * 300} by a merge: {WHY}"
        cases = (dict(DOOR, why=carried), dict(DOOR, why=carried, edited=EDITED),
                 dict(DOOR, why=carried, inChange=True, name="n" * 200))
        for given in cases:
            for verb in ("merge", "push"):
                point = asks.ready("door", given, verb)
                self.sound(point["title"], core.ASK_TITLE_MAX)
                self.sound(point["text"], core.ASK_TEXT_MAX)
                self.assertIn('word "publish" in the notes, carried over from nnn',
                              point["title"] + point["text"])

    def test_a_huge_count_is_written_many(self):
        huge = int("9" * 200)
        def said(key, given):
            point = asks.ready(key, given, "merge")
            self.sound(point["title"], core.ASK_TITLE_MAX)
            if point["text"]:
                self.sound(point["text"], core.ASK_TEXT_MAX)
            self.assertNotRegex(point["title"] + point["text"], r"\d{7}")
            return point
        size = dict(SIZE, files=huge, lines=huge)
        self.assertEqual(said("size", size)["title"],
                         "It is a large change: many files, many lines.")
        self.assertIn("many files that cannot",
                      said("size", dict(SIZE, files=2, lines=9, binary=huge))["title"])
        self.assertEqual(said("size", dict(SIZE, files=999999, lines=10 ** 6))["title"],
                         "It is a large change: 999999 files, many lines.")
        said("tests-changed", dict(TESTS, count=huge, more=huge, baseTests="fail"))
        said("not-plain", {"file": "CLAUDE.md", "count": huge})
        said("checks-failed", {"names": ["a", "b"], "more": huge, "verified": True})
        said("instructions", {"files": [dict(EDIT, added=huge, deleted=huge)]})

    def test_a_filled_sentence_over_its_limit_is_cut_to_whole_words(self):
        entry = {"level": "know", "title": "word " * 60, "text": "word " * 100}
        with mock.patch.dict(asks.SENTENCES, {"replayed": entry}):
            point = asks.ready("replayed", {}, "merge")
        self.assertEqual(point["title"], "word " * 26 + "word...")
        self.assertEqual(point["text"], "word " * 58 + "word...")

    def test_a_normal_sentence_is_never_cut(self):
        for name, key, given, _level, _title, _text in SAID:
            point = asks.ready(key, given, "merge")
            self.assertNotIn("...", point["title"] + point["text"], name)

    def test_checks_count_as_passed_only_when_the_facts_say_so(self):
        for given in ({"names": ["Build"]}, {"names": ["Build"], "verified": None},
                      {"names": ["Build"], "verified": 1}, {}):
            with self.subTest(given=given):
                self.assertEqual(asks.ready("checks-failed", given, "push")["text"],
                                 "Open what failed before you push.")

    def test_a_long_path_keeps_its_file_name(self):
        for key, given in LONG:
            if P in str(given):
                point = asks.ready(key, given, "merge")
                self.assertRegex(point["title"] + point["text"], r"\.\.\.[a-z/]*name\.m", key)

    def test_the_standing_sentences(self):
        self.assertEqual(asks.STANDING, {
            "mode": "Nothing here needs checking. You merge every change in this project "
                    "yourself.",
            "route": "Nothing here needs checking. This item was not cleared for the factory "
                     "to merge by itself, so the merge is yours.",
            "class": "Nothing here needs checking. It changes kinds of file you have not "
                     "cleared the factory to merge alone."})
        self.assertEqual(tuple(asks.STANDING), asks.SETTINGS)
        self.assertEqual(asks.AFTER_NOTES,
                         "Add {notes} to {files} (the text is in the detail).")
        self.assertEqual(asks.STANDING_NOTED,
                         "Nothing here needs checking. The factory leaves this one to you "
                         "because of what is noted above.")
        self.assertEqual(asks.STANDING_UNNAMED,
                         "Nothing here needs checking as far as the factory can tell. It still "
                         "leaves this one to you, so read the change before you {verb}.")

    def test_a_concern_nobody_knows_is_a_general_look(self):
        for key in ("new-reason", "own", "mode", "size, binary", "", None, 7):
            with self.subTest(key=key):
                self.assertEqual(asks.ready(key, {}, "merge"),
                                 {"about": key, "level": "look", "by": "code", "text": "",
                                  "title": "Something about this pull request needs a look."})

    def test_facts_of_wrong_shapes_raise_nothing(self):
        for key in asks.GIVEN + asks.OUTCOMES + asks.LATE:
            for value in WRONG:
                names = ("names", "more", "what", "reason", "file", "count", "first", "name",
                         "why", "files", "lines", "binary", "maxFiles", "baseTests")
                for given in (value, dict.fromkeys(names, value),
                              dict.fromkeys(names, value) | {"inChange": True},
                              dict.fromkeys(names, value) | {"instructionEdit": True}):
                    with self.subTest(key=key, given=repr(given)[:60]):
                        point = asks.ready(key, given, value)
                        self.assertTrue(core.is_plain_line(point["title"], core.ASK_TITLE_MAX))


def point(about="own", level="look", title="A title.", text="A text.") -> dict:
    found = {"about": about, "level": level, "title": title, "text": text}
    return {k: v for k, v in found.items() if v is not None}


class KeptTest(unittest.TestCase):
    KEYS = ("door", "size", "escalated")

    def test_a_well_formed_ask_is_kept_whole(self):
        ask = {"changed": "The page has a new button.",
               "points": [point("door"), point("size", "know", text=None), point()],
               "after": ["Tell the team."]}
        given = copy.deepcopy(ask)
        self.assertEqual(asks.kept(ask, self.KEYS), (ask, 0))
        self.assertEqual(ask, given)                        # nothing given is changed
        for part in ask:
            self.assertEqual(asks.kept({part: ask[part]}, self.KEYS), ({part: ask[part]}, 0))

    def test_what_is_not_an_object_is_one_part_left_out(self):
        for ask in (None, [], "text", 5, True):
            self.assertEqual(asks.kept(ask, self.KEYS), (None, 1))

    def test_an_unknown_key_of_the_ask_is_ignored_and_not_counted(self):
        self.assertEqual(asks.kept({"extra": 1, "changed": "c"}, ()), ({"changed": "c"}, 0))
        self.assertIn("unknown top-level key", " ".join(asks.kept.__doc__.split()))

    def test_an_ask_with_nothing_in_it_stores_nothing(self):
        for ask in ({}, {"points": []}, {"after": []}, {"points": [], "after": []}):
            self.assertEqual(asks.kept(ask, self.KEYS), (None, 0))

    def test_changed_at_its_limit_and_one_past(self):
        self.assertEqual(asks.kept({"changed": "c" * 400}, ()), ({"changed": "c" * 400}, 0))
        for bad in ("c" * 401, "", "  ", "two\nlines", "a\u202eb", "\ud800", "```", None, 5):
            with self.subTest(bad=repr(bad)[:20]):
                self.assertEqual(asks.kept({"changed": bad, "after": ["a"]}, ()),
                                 ({"after": ["a"]}, 1))

    def test_a_point_about_what_code_says_itself_is_never_kept(self):
        self.assertEqual(asks.CODE_SAYS, ("withheld", "tried-to-push"))
        good = point()
        for about in asks.CODE_SAYS:
            for level in core.ASK_LEVELS:
                with self.subTest(about=about, level=level):
                    self.assertEqual(asks.kept({"points": [point(about, level), good]},
                                               core.ASK_ABOUT), ({"points": [good]}, 1))

    def test_a_line_with_nothing_to_read_in_it_is_left_out(self):
        for blank in ("\u200d", "\u3164", "\u2800", "\u0301", "\ufe0f", "\u115f", "\uffa0",
                      "...", "\u3164 \u2800\u200d"):
            with self.subTest(blank=ascii(blank)):
                self.assertTrue(core.is_plain_line(blank, 140))     # core alone lets it in
                self.assertEqual(asks.kept({"changed": blank, "after": [blank], "points": [
                    point(title=blank), point(text=blank), point(level="know", text=blank)]},
                    ()), (None, 5))
        for title in ("a", "7", "\u65e5", "\U0001f680 b", "\u3164a"):
            with self.subTest(title=ascii(title)):
                self.assertEqual(asks.kept({"points": [point(title=title)]}, ()),
                                 ({"points": [point(title=title)]}, 0))

    def test_a_points_texts_at_their_limits_and_one_past(self):
        most = point(title="t" * 140, text="x" * 300)
        self.assertEqual(asks.kept({"points": [most]}, ()), ({"points": [most]}, 0))
        for bad in (point(title="t" * 141), point(text="x" * 301), point(title=""),
                    point(title="a\tb"), point(text="a\nb"), point(text=5), point(title=None),
                    point(level="know", text="x" * 301), point(level="know", text=None, title=7)):
            with self.subTest(bad=str(bad)[:60]):
                self.assertEqual(asks.kept({"points": [bad]}, ()), (None, 1))

    def test_a_look_needs_a_text_and_a_know_does_not(self):
        for text in (None, ""):
            self.assertEqual(asks.kept({"points": [point(text=text)]}, ()), (None, 1))
            self.assertEqual(asks.kept({"points": [point(level="know", text=text)]}, ()),
                             ({"points": [{"about": "own", "level": "know",
                                           "title": "A title."}]}, 0))

    def test_a_point_of_another_shape_is_left_out_alone(self):
        good = point()
        for bad in (None, "x", [], {}, dict(good, extra=1), point(about=None), point(level=None),
                    point("mode"), point("withheld"), point("base-moved"), point(["door"]),
                    point(level="blocker"), point(level=["look"])):
            with self.subTest(bad=str(bad)[:60]):
                self.assertEqual(asks.kept({"points": [bad, good]}, self.KEYS),
                                 ({"points": [good]}, 1))
        # A key nothing stored may be about is not kept, whoever names it.
        self.assertEqual(asks.kept({"points": [point("base-moved")]}, ["base-moved"]), (None, 1))

    def test_the_first_well_formed_point_about_a_concern_stays(self):
        first, second = point("door", title="First."), point("door", title="Second.")
        self.assertEqual(asks.kept({"points": [first, second]}, self.KEYS),
                         ({"points": [first]}, 1))
        self.assertEqual(asks.kept({"points": [dict(first, title=""), second]}, self.KEYS),
                         ({"points": [second]}, 1))

    def test_the_counts_at_their_limits_and_one_past(self):
        own = [point(title=f"{n}.") for n in range(4)]
        self.assertEqual(asks.kept({"points": own[:3]}, ()), ({"points": own[:3]}, 0))
        self.assertEqual(asks.kept({"points": own}, ()), ({"points": own[:3]}, 1))
        about = [key for key in core.ASK_ABOUT[:-1] if key not in asks.CODE_SAYS][:9]
        self.assertEqual(len(about), 9)
        many = [point(key) for key in about] + own[:2]
        self.assertEqual(len(many), 11)
        self.assertEqual(asks.kept({"points": many[:10]}, about), ({"points": many[:10]}, 0))
        self.assertEqual(asks.kept({"points": many}, about), ({"points": many[:10]}, 1))
        # A point left out uses up no place.
        self.assertEqual(asks.kept({"points": [None] * 20 + own[:3]}, ()),
                         ({"points": own[:3]}, 20))

    def test_the_last_changes_are_codes_to_say_once_something_was_withheld(self):
        said = {"points": [point("unreviewed-end", "know"), point("size")]}
        self.assertEqual(asks.kept(said, ("unreviewed-end", "size")), (said, 0))
        self.assertEqual(asks.kept(said, ("unreviewed-end", "size", "withheld")),
                         ({"points": [point("size")]}, 1))

    def test_after_at_its_limits_and_one_past(self):
        lines = ["a" * 200, "b", "c"]
        self.assertEqual(asks.kept({"after": lines}, ()), ({"after": lines}, 0))
        self.assertEqual(asks.kept({"after": lines + ["d"]}, ()), ({"after": lines}, 1))
        self.assertEqual(asks.kept({"after": ["a" * 201, "", 5, None, "b"]}, ()),
                         ({"after": ["b"]}, 4))

    def test_a_list_that_is_none_is_one_part_left_out(self):
        for value in ("x", {"about": "own"}, None, 5):
            self.assertEqual(asks.kept({"points": value, "after": value, "changed": "c"}, ()),
                             ({"changed": "c"}, 2))

    def test_core_accepts_whatever_is_kept(self):
        broken = {"changed": "c" * 400, "extra": 1, "after": ["a", 5, "b", "c", "d"],
                  "points": [point(k) for k in core.ASK_ABOUT] + [point(), None, point("door")]}
        for ask in (broken, *WRONG, *({"points": w} for w in WRONG),
                    *({"after": w} for w in WRONG)):
            found, dropped = asks.kept(ask, core.ASK_ABOUT)
            self.assertGreaterEqual(dropped, 0)
            if found is not None:
                self.assertEqual(core._validate_ask(found, "ask"), [])


NOT_PLAIN_LINES = ("", "  ", "two\nlines", "a\tb", "a\u202eb", "\ud800", "```", "\u200d", "...",
                   None, 5, True, [], ["a"], {})


class KeptEntryTest(unittest.TestCase):
    ENTRY = {"id": "E1", "question": "Who sees it?", "kind": "assumption", "answer": "Admins.",
             "irreversible": False}
    PARTS = {"detail": "Is `GET /export` behind `require_admin`?",
             "says": "Only admins see the export.", "notice": "user"}

    def test_an_entry_with_good_parts_is_kept_whole(self):
        entry = dict(self.ENTRY, **self.PARTS)
        given = copy.deepcopy(entry)
        found, dropped = asks.kept_entry(entry)
        self.assertEqual((found, dropped), (given, []))
        self.assertIsNot(found, entry)
        self.assertEqual(entry, given)                      # nothing given is changed
        self.assertEqual(asks.kept_entry(self.ENTRY), (self.ENTRY, []))
        self.assertEqual(asks.ENTRY_PARTS, ("detail", "says", "notice"))

    def test_a_part_at_its_limit_is_kept_and_one_past_is_left_out(self):
        for part, most in (("detail", 400), ("says", 160)):
            with self.subTest(part=part):
                full = dict(self.ENTRY, **{part: "x" * most})
                self.assertEqual(asks.kept_entry(full), (full, []))
                self.assertEqual(asks.kept_entry(dict(full, **{part: "x" * (most + 1)})),
                                 (self.ENTRY, [part]))

    def test_a_part_that_is_not_plain_is_left_out_alone(self):
        whole = dict(self.ENTRY, **self.PARTS)
        for part in ("detail", "says"):
            for bad in NOT_PLAIN_LINES:
                with self.subTest(part=part, bad=ascii(bad)):
                    found, dropped = asks.kept_entry(dict(whole, **{part: bad}))
                    self.assertEqual(dropped, [part])
                    self.assertEqual(found, {k: v for k, v in whole.items() if k != part})

    def test_only_the_two_values_of_notice_are_kept(self):
        for value in core.NOTICES:
            entry = dict(self.ENTRY, notice=value)
            self.assertEqual(asks.kept_entry(entry), (entry, []))
        for bad in ("", "User", "user ", "operator", None, 5, True, ["user"], {"user": 1}):
            with self.subTest(bad=bad):
                self.assertEqual(asks.kept_entry(dict(self.ENTRY, notice=bad)),
                                 (self.ENTRY, ["notice"]))

    def test_the_names_left_out_are_in_the_order_of_the_parts(self):
        bad = {"notice": 1, "says": 1, "id": "E1", "detail": 1}
        self.assertEqual(asks.kept_entry(bad), ({"id": "E1"}, ["detail", "says", "notice"]))

    def test_what_is_not_an_entry_is_returned_as_it_is(self):
        for value in (None, [], "x", 5, ["detail"]):
            self.assertEqual(asks.kept_entry(value), (value, []))

    def test_core_accepts_whatever_is_kept(self):
        for value in (*WRONG, *NOT_PLAIN_LINES, "x", "x" * 161, "x" * 401, "user"):
            entry = {"id": "E1", "question": "Q?", "kind": "open",
                     **dict.fromkeys(asks.ENTRY_PARTS, value)}
            with self.subTest(value=ascii(value)[:40]):
                self.assertEqual(core._validate_entry(asks.kept_entry(entry)[0], "e"), [])


class KeptGroomTest(unittest.TestCase):
    ASK = {"proposes": "Close it: the export is already there.", "why": "It came in May."}

    def test_a_well_formed_ask_is_kept_whole(self):
        given = copy.deepcopy(self.ASK)
        self.assertEqual(asks.kept_groom(self.ASK), (given, 0))
        self.assertEqual(self.ASK, given)
        for key in given:
            self.assertEqual(asks.kept_groom({key: given[key]}), ({key: given[key]}, 0))

    def test_a_text_at_its_limit_is_kept_and_one_past_is_left_out(self):
        for key, most, other in (("proposes", 160, "why"), ("why", 300, "proposes")):
            with self.subTest(key=key):
                full = dict(self.ASK, **{key: "x" * most})
                self.assertEqual(asks.kept_groom(full), (full, 0))
                self.assertEqual(asks.kept_groom(dict(full, **{key: "x" * (most + 1)})),
                                 ({other: self.ASK[other]}, 1))

    def test_a_text_that_is_not_plain_is_left_out_alone(self):
        for bad in NOT_PLAIN_LINES:
            with self.subTest(bad=ascii(bad)):
                self.assertEqual(asks.kept_groom(dict(self.ASK, why=bad)),
                                 ({"proposes": self.ASK["proposes"]}, 1))
                self.assertEqual(asks.kept_groom({"proposes": bad, "why": bad}), (None, 2))

    def test_every_unknown_key_counts_and_is_not_kept(self):
        self.assertEqual(asks.kept_groom({**self.ASK, "more": "x", 5: "y"}), (self.ASK, 2))
        self.assertEqual(asks.kept_groom({"more": "x"}), (None, 1))

    def test_nothing_to_keep(self):
        self.assertEqual(asks.kept_groom({}), (None, 0))
        for value in (None, [], "text", 5, True):
            self.assertEqual(asks.kept_groom(value), (None, 1))

    def test_core_accepts_whatever_is_kept(self):
        for value in (*WRONG, *NOT_PLAIN_LINES, "x", "x" * 161, "x" * 301):
            for ask in (value, {"proposes": value, "why": value}):
                with self.subTest(ask=ascii(ask)[:60]):
                    found, dropped = asks.kept_groom(ask)
                    self.assertGreaterEqual(dropped, 0)
                    if found is not None:
                        self.assertEqual(core._validate_groom_ask(found, "ask"), [])


class PullAskTest(unittest.TestCase):
    def shown(self, cfg=None, **records):
        return asks.pull_ask(row(**records), cfg or config())

    def abouts(self, points):
        return [(p["about"], p["by"]) for p in points]

    def test_a_quiet_pull_request(self):
        self.assertEqual(self.shown(), {
            "verb": "merge", "changed": "Added an Export button.", "changedBy": "build",
            "look": [], "know": [], "after": [], "standing": asks.STANDING["mode"],
            "detail": {"choices": 0, "decisions": 0, "assumptions": 0, "leftOut": 0,
                       "noticed": 0}})

    def test_a_row_from_before_the_release_gets_a_whole_ask(self):
        ask = self.shown(
            build={"files": 11, "testsChanged": ["tests/a_test.py"]},
            verify={"baseTests": "pass"},
            triage={"door": {"name": "deploy", "matched": WHY}},
            pr={"why": ["mode", "door", "size", "checks-failed", "base-moved"],
                "seen": {"failed": ["Build"]}})
        self.assertEqual(self.abouts(ask["look"]), [("base-moved", "code"),
                                                    ("checks-failed", "code"), ("door", "code")])
        self.assertEqual(ask["look"][1]["title"], 'GitHub\'s "Build" check failed on this change.')
        self.assertEqual(self.abouts(ask["know"]),
                         [("tests-changed", "code"), ("size", "code")])
        self.assertIsNone(ask["standing"])
        for shown in ask["look"] + ask["know"]:
            self.assertEqual(set(shown), {"about", "title", "text", "by"})

    def test_the_order_of_what_needs_a_look(self):
        said = {"points": [point("own", title="Own."), point("size", title="Size."),
                           point("withheld", "know", "Withheld.", None)]}
        ask = self.shown(build={"files": 11, "triedToPush": True, "replayed": True},
                         reviewed={"verdict": "escalate", "withheld": ["a.png"], "ask": said},
                         pr={"why": ["refused", "verify"]})
        self.assertEqual(self.abouts(ask["look"]),
                         [("verify", "code"), ("refused", "code"),        # later, in their order
                          ("own", "review"), ("size", "review"),
                          ("tried-to-push", "code"), ("withheld", "code"),        # the gaps
                          ("escalated", "code")])
        # Code says this one itself, whatever a stored row holds about it.
        self.assertEqual(ask["look"][5]["title"], "The reviewer was not shown the whole change.")
        self.assertEqual(self.abouts(ask["know"]), [("replayed", "code")])

    def test_the_order_of_what_is_good_to_know(self):
        said = {"points": [point("replayed", "know"), point("own", "know", text=None),
                           point("door", "know")]}
        ask = self.shown(build={"files": 11, "replayed": True},
                         triage={"door": {"name": "deploy", "matched": WHY}},
                         reviewed={"ask": said})
        self.assertEqual(self.abouts(ask["know"]),
                         [("replayed", "review"), ("own", "review"), ("door", "review"),
                          ("size", "code")])
        self.assertEqual(ask["know"][1]["text"], "")
        self.assertEqual(ask["look"], [])
        self.assertEqual(ask["standing"], asks.STANDING["mode"])

    def test_code_decides_where_being_wrong_is_costly(self):
        inside = {"name": "deploy", "matched": "path ci.yml"}
        cases = (
            ("withheld", {"reviewed": {"withheld": ["x"]}}),
            ("escalated", {"reviewed": {"verdict": "escalate"}}),
            ("not-plain", {"reviewed": {"notPlain": [{"file": "CLAUDE.md"}]}}),
            ("unfinished", {"reviewed": {"unfinished": ["x"]}}),
            ("tried-to-push", {"build": {"triedToPush": True}}),
            ("unreviewed-end", {"build": {"method": "full", "reviewedLast": False},
                                "reviewed": {"withheld": ["x"]}}),
            ("door", {"triage": {"door": inside}, "reviewed": {"withheld": ["x"]}}),
            ("door", {"build": {"door": inside}}),
            ("door", {"build": {"instructions": [EDIT]}}),
            ("tests-changed", {"build": {"testsChanged": ["a"]}, "verify": {"baseTests": "fail"}}),
            ("tests-changed", {"build": {"testsChanged": ["a"]}}))
        for key, records in cases:
            with self.subTest(key=key, records=str(records)[:60]):
                records = copy.deepcopy(records)
                self.assertIn((key, "code"), self.abouts(self.shown(**records)["look"]))
                records.setdefault("reviewed", {})["ask"] = {"points": [point(key, "know")]}
                ask = self.shown(**records)
                by = "code" if key in asks.CODE_SAYS + ("unreviewed-end",) else "review"
                self.assertIn((key, by), self.abouts(ask["look"]))
                self.assertEqual([p for p in ask["look"] if p["about"] == key][1:], [])
                self.assertEqual(ask["know"], [])
        # A flag set before the build: code's own point is a look, and the
        # reviewer, who read the change, may say that there is nothing to do.
        flag = {"triage": {"door": {"name": "data-deletion", "matched": WHY}}}
        self.assertEqual(self.abouts(self.shown(**flag)["look"]), [("door", "code")])
        ask = self.shown(**flag, reviewed={"ask": {"points": [point("door", "know")]}})
        self.assertEqual((ask["look"], self.abouts(ask["know"])), ([], [("door", "review")]))
        # Elsewhere the review decides, both ways.
        for level, other in (("look", "know"), ("know", "look")):
            ask = self.shown(build={"files": 11},
                             reviewed={"ask": {"points": [point("size", level)]}})
            self.assertEqual(self.abouts(ask[level]), [("size", "review")])
            self.assertEqual(ask[other], [])

    def test_a_review_not_shown_the_whole_change_is_not_believed_about_it(self):
        unseen = ["db/purge.sql: its diff did not fit"]
        about = point("door", "know", "The change deletes nothing.",
                      "I read it and it only adds a button.")
        flag = {"triage": {"door": {"name": "data-deletion",
                                    "matched": 'word "purge" in the name'}}}
        ask = self.shown(**flag, reviewed={"withheld": unseen, "ask": {"points": [about]}})
        self.assertEqual(self.abouts(ask["look"]), [("door", "review"), ("withheld", "code")])
        self.assertEqual(ask["know"], [])
        self.assertIn(["head", "Before you merge, look at 2 things"], asks.lines(ask))
        fine = point("unreviewed-end", "know", "I read the last changes and they are fine.", None)
        full = {"method": "full", "reviewedLast": False}
        ask = self.shown(build=full, reviewed={"withheld": unseen, "ask": {"points": [fine]}})
        self.assertEqual(self.abouts(ask["look"]),
                         [("withheld", "code"), ("unreviewed-end", "code")])
        self.assertEqual(ask["know"], [])
        self.assertNotIn("fine", json.dumps(ask))
        # With nothing withheld the review read them, and is believed.
        ask = self.shown(build=full, reviewed={"ask": {"points": [fine]}})
        self.assertEqual(self.abouts(ask["know"]), [("unreviewed-end", "review")])

    def test_a_point_is_shown_only_while_its_concern_is_in_force(self):
        said = {"ask": {"points": [point("size"), point("instructions", "know")]}}
        big = {"files": 11, "instructions": [EDIT]}
        ask = self.shown(config("edit"), build=big, reviewed=said)
        self.assertEqual(self.abouts(ask["look"] + ask["know"]),
                         [("size", "review"), ("instructions", "review")])
        ask = self.shown(config("notes", maxFiles=50), build=big, reviewed=said)
        self.assertEqual(self.abouts(ask["look"] + ask["know"]), [("door", "code")])

    def test_the_verb(self):
        for pr, verb in (({"state": "open"}, "merge"), ({"state": "merged"}, "merge"),
                         ({"state": "local"}, "push"), ({"state": None}, "push")):
            item = row(pr=pr, build={"triedToPush": True, "door": {"name": "x", "matched": ""}})
            ask = asks.pull_ask(item, config())
            self.assertEqual(ask["verb"], verb)
            self.assertIn(f"before you {verb}.", ask["look"][0]["text"])
        item = row()
        del item["factory"]["pr"]
        self.assertEqual(asks.pull_ask(item, config())["verb"], "push")

    def test_what_changed(self):
        def changed(summary, **reviewed):
            ask = self.shown(build={"summary": summary}, reviewed=reviewed)
            return ask["changed"], ask["changedBy"]
        self.assertEqual(changed("x", ask={"changed": "By the review."}),
                         ("By the review.", "review"))
        self.assertEqual(changed("One line,\n  then more"), ("One line, then more", "build"))
        self.assertEqual(changed("s" * 400), ("s" * 400, "build"))
        # Whole sentences only, a sentence that ends exactly at the limit included.
        self.assertEqual(changed("a" * 399 + ". Second."), ("a" * 399 + ".", "build"))
        self.assertEqual(changed("One! Two? " + "a" * 390 + ". Four."), ("One! Two?", "build"))
        self.assertEqual(changed("In v1.2 it works. " + "a" * 400), ("In v1.2 it works.", "build"))
        # The first sentence alone is too long: its first words.
        text, by = changed("word " * 100 + "end. Then.")
        self.assertEqual((text, by), ("word " * 78 + "word...", "build"))
        self.assertLessEqual(len(text), core.ASK_CHANGED_MAX)
        self.assertEqual(len(changed("a" * 401)[0]), 400)
        for none in (None, "", " \n ", 5):
            self.assertEqual(changed(none), ("The build gave no summary.", "code"))

    def test_after_merging(self):
        note = {"file": "CLAUDE.md", "text": "The timeout has one owner."}
        notes = {"docNotes": [note]}
        self.assertEqual(self.shown(build=notes)["after"],
                         ["Add 1 note to CLAUDE.md (the text is in the detail)."])
        two = {"docNotes": [note, note, dict(note, file="docs/AGENTS.md")]}
        self.assertEqual(self.shown(build=two)["after"],
                         ["Add 3 notes to CLAUDE.md, docs/AGENTS.md (the text is in the "
                          "detail)."])
        # The notes are named whatever the review wrote, and first.
        mine = {"ask": {"after": ["One.", "Two.", "Three."]}}
        self.assertEqual(self.shown(build=notes, reviewed=mine)["after"],
                         ["Add 1 note to CLAUDE.md (the text is in the detail).",
                          "One.", "Two.", "Three."])
        self.assertEqual(self.shown(reviewed=mine)["after"], ["One.", "Two.", "Three."])
        long = {"docNotes": [dict(note, file=c + "f" * 299) for c in "abc"]}
        self.assertLessEqual(len(self.shown(build=long)["after"][0]), core.ASK_AFTER_MAX)

    def test_the_standing_line(self):
        for why, key in ((["mode", "route", "class"], "mode"), (["class", "route"], "route"),
                         (["class"], "class"), (["mode", "size"], "mode"), ([], None)):
            self.assertEqual(self.shown(pr={"why": why})["standing"],
                             asks.STANDING[key] if key else None, why)
        self.assertIsNone(self.shown(pr={"why": ["mode", "refused"]})["standing"])
        self.assertIsNone(self.shown(pr={"why": None})["standing"])
        self.assertIsNone(self.shown(pr={"why": "door"})["standing"])
        # Something good to know does not take the line away.
        self.assertEqual(self.shown(build={"replayed": True})["standing"], asks.STANDING["mode"])

    def test_a_pull_request_left_to_the_operator_says_why(self):
        flag = {"door": {"name": "deploy", "matched": WHY}}
        ask = self.shown(triage=flag, pr={"why": ["door"]},
                         reviewed={"ask": {"points": [point("door", "know")]}})
        self.assertEqual((ask["look"], self.abouts(ask["know"])), ([], [("door", "review")]))
        self.assertEqual(ask["standing"], asks.STANDING_NOTED)
        # Put at build by hand: the gates say `door` for the missing record, no
        # concern is in force, and neither a setting nor a note explains it.
        for state, verb in (("open", "merge"), ("local", "push")):
            for why in (["door"], ["mode", "door"], ["mode", "route", "door", "class"]):
                for build in ({}, {"replayed": True}):
                    with self.subTest(state=state, why=why, build=build):
                        ask = self.shown(pr={"why": why, "state": state}, build=build)
                        self.assertEqual(ask["look"], [])
                        self.assertEqual(ask["standing"],
                                         asks.STANDING_UNNAMED.format(verb=verb))
                        self.assertIn(f"before you {verb}.", ask["standing"])
        self.assertIsNone(self.shown(build={"triedToPush": True},
                                     pr={"why": ["door"]})["standing"])

    def test_an_edit_beside_a_flag_is_not_denied(self):
        item = row(triage={"door": {"name": "agent-settings", "matched": "path CLAUDE.md"}},
                   build={"instructions": [EDIT]}, pr={"why": ["mode"]})
        for state, verb in (("open", "merge"), ("local", "push")):
            item["factory"]["pr"]["state"] = state
            ask = asks.pull_ask(item, config("edit"))
            self.assertEqual(ask["verb"], verb)
            self.assertEqual(self.abouts(ask["look"]), [("door", "code")])
            self.assertEqual(self.abouts(ask["know"]), [("instructions", "code")])
            self.assertEqual(ask["look"][0]["text"],
                             EDITS.replace(", docs/AGENTS.md", "").format(verb=verb))
        del item["factory"]["build"]["instructions"]
        self.assertEqual(asks.pull_ask(item, config("edit"))["look"][0]["text"],
                         WATCHED.format(verb="push"))

    def test_the_detail_counts_what_the_pull_requests_text_lists(self):
        left = {"kind": "docs", "name": "the README", "status": "left-out"}
        item = row(build={"choices": [{}, {"question": "q"}, "x"],
                          "followUps": ["one", "two", 5],
                          "surfaces": [left, dict(left, status="changed"), dict(left, name=5)]},
                   decisions=[{}, None], assumptions=[{}, {}, {}, "x"])
        self.assertEqual(asks.pull_ask(item, config())["detail"],
                         {"choices": 2, "decisions": 1, "assumptions": 3, "leftOut": 3,
                          "noticed": 0})

    def test_rows_of_wrong_shapes_raise_nothing(self):
        whole = {"verb", "changed", "changedBy", "look", "know", "after", "standing", "detail"}
        for value in WRONG:
            items = [value, {"factory": value}, row(decisions=value, assumptions=value)]
            for record in ("build", "reviewed", "triage", "verify", "pr"):
                items.append({"factory": {record: value}})
            for key in ("summary", "choices", "followUps", "surfaces", "docNotes", "door"):
                items.append(row(build={key: value}))
            items += [row(reviewed={"ask": value}), row(reviewed={"ask": {"points": value}}),
                      row(pr={"why": value}), row(pr={"state": value})]
            for item in items:
                with self.subTest(item=repr(item)[:90]):
                    ask = asks.pull_ask(item, config())
                    self.assertEqual(set(ask), whole)
                    self.assertTrue(core.is_plain_line(ask["changed"], core.ASK_CHANGED_MAX))
                    asks.lines(ask)


class LinesTest(unittest.TestCase):
    ASK = {"verb": "merge", "changed": "The page has a new button.", "changedBy": "review",
           "look": [{"about": "own", "title": "First.", "text": "Do this.", "by": "review"},
                    {"about": "withheld", "title": "Second.", "text": "", "by": "review"}],
           "know": [{"about": "size", "title": "Large.", "text": "", "by": "code"},
                    {"about": "door", "title": "Flagged.", "text": "By a word.", "by": "code"}],
           "after": ["Tell the team.", "Close the ticket."], "standing": None,
           "detail": {"choices": 4, "decisions": 1, "assumptions": 3, "leftOut": 2, "noticed": 1}}

    def test_the_whole_ask_in_order(self):
        self.assertEqual(asks.lines(self.ASK), [
            ["changed", "The page has a new button."],
            ["head", "Before you merge, look at 2 things"],
            ["point", "1. First."], ["more", "Do this."], ["point", "2. Second."],
            ["head", "Good to know, no action needed"],
            ["know", "Large."], ["know", "Flagged. By a word."],
            ["head", "After merging"],
            ["after", "Tell the team."], ["after", "Close the ticket."],
            ["detail", "Full detail: 4 choices, 1 decision, 3 assumptions, 2 left out, "
                       "1 noticed"]])

    def test_one_thing_and_the_verb_push(self):
        ask = dict(self.ASK, verb="push", look=self.ASK["look"][:1])
        self.assertIn(["head", "Before you push, look at 1 thing"], asks.lines(ask))

    def test_a_section_with_nothing_in_it_has_no_heading(self):
        ask = dict(self.ASK, look=[], know=[], after=[], standing="Nothing here needs checking.",
                   detail={"choices": 0, "decisions": 0, "assumptions": 0, "leftOut": 0})
        self.assertEqual(asks.lines(ask), [["changed", "The page has a new button."],
                                           ["standing", "Nothing here needs checking."]])

    def test_the_detail_line(self):
        def detail(*counts):
            keys = ("choices", "decisions", "assumptions", "leftOut")
            return asks.lines({"detail": dict(zip(keys, counts))})
        self.assertEqual(detail(1, 2, 1, 1),
                         [["detail", "Full detail: 1 choice, 2 decisions, 1 assumption, "
                                     "1 left out"]])
        self.assertEqual(detail(0, 0, 0, 5), [["detail", "Full detail: 5 left out"]])
        self.assertEqual(detail(0, 0, 0, 0), [])

    def test_the_count_is_the_one_in_the_heading(self):
        self.assertEqual(asks.look_count(self.ASK), 2)
        self.assertEqual(asks.look_count(dict(self.ASK, look=[])), 0)
        ask = dict(self.ASK, look=[None, {}, {"title": 5}, {"title": "One."}])
        self.assertEqual(asks.look_count(ask), 1)
        self.assertIn(["head", "Before you merge, look at 1 thing"], asks.lines(ask))

    def test_a_question_and_its_answer_on_one_line(self):
        self.assertEqual(asks.joined("Which name?", "x"), "Which name? x")
        self.assertEqual(asks.joined("Which name", "x"), "Which name: x")

    def test_an_ask_of_a_wrong_shape_raises_nothing(self):
        for value in WRONG:
            self.assertEqual(asks.look_count(value), 0)
            for ask in (value, dict.fromkeys(self.ASK, value)):
                with self.subTest(ask=repr(ask)[:60]):
                    for pair in asks.lines(ask):
                        self.assertTrue(isinstance(pair, list) and len(pair) == 2
                                        and all(isinstance(t, str) for t in pair), pair)
        for ask in (None, [], "x", 5):
            self.assertEqual(asks.lines(ask), [])


# ------------------------------------------------ the questions of an item ----

FLAG = {"name": "publish", "matched": WHY}
WAITS_SAID = {
    "on": "If you do not answer by 2026-12-22 15:00 UTC, the factory goes with Keep it.",
    "on-passed": "The time to answer has passed. The factory goes with Keep it the next time "
                 "it runs.",
    "on-stopped": "The time to answer has passed. The factory goes with Keep it once it is "
                  "running again.",
    "report": "This waits for your answer. The factory chooses nothing by itself in this "
              "project. Left to itself it would go with Keep it at 2026-12-22 15:00 UTC.",
    "report-passed": "This waits for your answer. The factory chooses nothing by itself in this "
                     "project. Left to itself it would have gone with Keep it by now.",
    "waits": "This waits for your answer. Nothing is chosen for you.",
    "settles": "You need not answer this: the factory goes with Keep it the next time it runs.",
    "doubted": "An earlier answer of yours may fit here, but the factory is not sure it does. "
               "This waits for your answer.",
    "door": "This one waits for you, with no deadline: it was flagged as possibly hard to undo "
            'because of the word "publish" in the notes.',
    "door-stated": "This one waits for you, with no deadline: the factory judged that it may be "
                   "hard to undo.",
    "door-plain": "This one waits for you, with no deadline: it was flagged as possibly hard to "
                  "undo.",
}


class WaitsTest(unittest.TestCase):
    def said(self, key, label="Keep it", when="2026-12-22 15:00 UTC", door=FLAG):
        return asks.waits(key, label, when, door)

    def test_every_sentence_word_for_word(self):
        self.assertEqual(set(asks.WAITS), set(WAITS_SAID))
        for key, sentence in WAITS_SAID.items():
            with self.subTest(key=key):
                self.assertEqual(self.said(key), sentence)

    def test_every_sentence_is_in_the_voice_and_within_its_limit(self):
        # The longest label, and a cause far over the room it has.
        for key in asks.WAITS:
            for door in (FLAG, {"name": "deploy", "matched": "path " + "folder/" * 80 + "ci.yml"},
                         {"name": "x", "matched": f"carried from {'n' * 300} by a merge: {WHY}"}):
                with self.subTest(key=key, door=door["name"]):
                    text = self.said(key, label="w" * core.LABEL_MAX, door=door)
                    self.assertTrue(core.is_plain_line(text, asks.WAITS_MAX), (len(text), text))
                    self.assertNotRegex(text, r"[{}]|\s\s|None")
            self.assertEqual(factory_words(asks.WAITS[key]), [], key)

    def test_a_label_that_ends_with_full_stops_gets_the_sentences_alone(self):
        for label in ("Keep it.", "Keep it...", "Keep it. "):
            for key, sentence in WAITS_SAID.items():
                with self.subTest(key=key, label=label):
                    self.assertEqual(self.said(key, label=label), sentence)
        self.assertEqual(self.said("on", label="Use v1.2"),
                         "If you do not answer by 2026-12-22 15:00 UTC, the factory goes with "
                         "Use v1.2.")
        self.assertEqual(self.said("on", label="..."), WAITS_SAID["waits"])     # no word left

    def test_a_flag_with_no_cause_on_record_names_none(self):
        for door in (None, {}, {"name": "publish"}, {"name": "publish", "matched": "  "},
                     {"matched": 5}, "publish"):
            with self.subTest(door=door):
                self.assertEqual(self.said("door", door=door), WAITS_SAID["door-plain"])

    def test_what_cannot_be_said_whole_says_that_it_waits(self):
        for key in (None, 5, [], {}, "nothing"):
            self.assertEqual(self.said(key), WAITS_SAID["waits"])
        self.assertEqual(self.said("on", label=""), WAITS_SAID["waits"])
        self.assertEqual(self.said("report", when=""), WAITS_SAID["waits"])
        # The sentences that hold no time need none.
        self.assertEqual(self.said("on-passed", when=""), WAITS_SAID["on-passed"])

    def test_values_of_every_wrong_kind_raise_nothing(self):
        for key in asks.WAITS:
            for value in WRONG:
                with self.subTest(key=key, value=repr(value)):
                    text = asks.waits(key, value, value, value)
                    self.assertTrue(core.is_plain_line(text, asks.WAITS_MAX), text)


def choice(key, label=None, leads=None) -> dict:
    return {"key": key, "label": label or f"Option {key}", "leadsTo": leads or f"It does {key}."}


def question(n=1, **over) -> dict:
    """An open decision, as decisions.build stores one."""
    return {"id": f"Q{n}", "question": f"Which format does export {n} use?",
            "context": "The format decides what the reader can open.",
            "options": [choice("b"), choice("a")], "recommended": "b", "reversible": True,
            "door": None, "raisedAt": "2026-12-20T15:00:00Z", "raisedBy": "factory",
            "deadline": "2026-12-22T15:00:00Z", **over}


def assumed(n=1, **over) -> dict:
    return {"question": f"Where does part {n} live?", "answer": f"In place {n}.",
            "source": None, **over}


def asked(decided=(), assumed_=()) -> dict:
    return {"id": "BL-012", "name": "Export", "factory": {
        "stage": "decide", "decisions": copy.deepcopy(list(decided)),
        "assumptions": copy.deepcopy(list(assumed_))}}


class DecisionCardTest(unittest.TestCase):
    SAID = {"Q1": {"key": "on", "text": "It waits until noon.", "clock": True}}

    def test_an_open_question(self):
        card = asks.decision_card(asked([question(detail="`csv.writer` or `json.dump`?")]),
                                  self.SAID)
        self.assertEqual(card, {
            "headline": "One question needs your answer before this can be built",
            "open": [{"id": "Q1", "context": "The format decides what the reader can open.",
                      "question": "Which format does export 1 use?",
                      "options": [{"key": "b", "label": "Option b", "leadsTo": "It does b.",
                                   "recommended": True},
                                  {"key": "a", "label": "Option a", "leadsTo": "It does a.",
                                   "recommended": False}],
                      "waits": "It waits until noon.", "clock": True,
                      "detail": "`csv.writer` or `json.dump`?", "flaggedBy": None}],
            "goes": "", "user": [], "engineering": []})

    def test_what_flagged_a_question_is_said_in_a_line_of_its_own(self):
        cases = [
            ("stated by the run", "No check flagged this. The factory itself judged that it may "
                                  "be hard to undo."),
            ("a recorded door", "A check flagged this item, and its name was not kept."),
            ("money", "The check that flagged it is called money."),
            (None, None), ("", None), (7, None)]
        for door, said in cases:
            with self.subTest(door=door):
                [shown] = asks.decision_card(asked([question(reversible=False, door=door)]),
                                             {})["open"]
                self.assertEqual(shown["flaggedBy"], said)
        [shown] = asks.decision_card(asked([question(door="d" * 900)]), {})["open"]
        self.assertTrue(core.is_plain_line(shown["flaggedBy"], asks.CARD_LINE_MAX))

    def test_a_question_nothing_is_said_of_has_no_reason_to_wait(self):
        for said in ({}, None, [], {"Q1": None}, {"Q1": {"text": 5, "clock": 1}}):
            with self.subTest(said=said):
                [shown] = asks.decision_card(asked([question()]), said)["open"]
                self.assertEqual((shown["waits"], shown["clock"], shown["detail"]),
                                 ("", False, ""))

    def test_the_headline_counts_the_open_ones_alone(self):
        settled = question(3, answer={"option": "a", "by": "operator", "at": "x"})
        card = asks.decision_card(asked([question(1), settled, question(2)]), {})
        self.assertEqual(card["headline"],
                         "2 questions need your answer before this can be built")
        self.assertEqual([d["id"] for d in card["open"]], ["Q1", "Q2"])
        self.assertIsNone(asks.decision_card(asked([settled]), {}))

    def test_only_where_the_item_waits_does_the_headline_say_the_build_waits(self):
        # Moved on by hand, an item is built with its question still open.
        forms = {1: ("One question needs your answer before this can be built",
                     "One question on this item is still open"),
                 2: ("2 questions need your answer before this can be built",
                     "2 questions on this item are still open")}
        for count, (waiting, elsewhere) in forms.items():
            item = asked([question(n + 1) for n in range(count)])
            self.assertEqual(asks.decision_card(item, {})["headline"], waiting)
            for stage in ("groom", "questions", "build", "merge", "parked"):
                with self.subTest(count=count, stage=stage):
                    item["factory"]["stage"] = stage
                    self.assertEqual(asks.decision_card(item, {})["headline"], elsewhere)
        for text in (*forms[1], *forms[2]):
            self.assertTrue(core.is_plain_line(text, asks.CARD_LINE_MAX), text)
            self.assertEqual(factory_words(text), [], text)

    def test_a_row_with_no_readable_stage_claims_less(self):
        item = asked([question()])
        del item["factory"]["stage"]
        self.assertEqual(asks.decision_card(item, {})["headline"],
                         "One question on this item is still open")
        for value in WRONG:
            with self.subTest(stage=repr(value)):
                item["factory"]["stage"] = value
                self.assertEqual(asks.decision_card(item, {})["headline"],
                                 "One question on this item is still open")

    def test_the_assumptions_are_told_apart_by_who_would_notice(self):
        card = asks.decision_card(asked((), [
            assumed(1),                                                 # stored before 0.21.0
            assumed(2, says="The export opens in a spreadsheet.", notice="user", detail="CSV."),
            assumed(3, says="It is kept beside the report.", notice="engineering"),
            assumed(4, notice="user"),                                  # nothing to say of it
            assumed(5, says="It keeps the old name."),                  # nobody said who notices
            assumed(6, question="Its name")]), {})
        self.assertEqual((card["headline"], card["open"]), ("", []))
        self.assertEqual(card["goes"],
                         "The factory will go ahead on these unless you say otherwise")
        self.assertEqual(card["user"], [{
            "index": 1, "text": "The export opens in a spreadsheet.",
            "question": "Where does part 2 live?", "answer": "In place 2.", "detail": "CSV."}])
        self.assertEqual([(a["index"], a["text"]) for a in card["engineering"]], [
            (0, "Where does part 1 live? In place 1."), (2, "It is kept beside the report."),
            (3, "Where does part 4 live? In place 4."), (4, "It keeps the old name."),
            (5, "Its name: In place 6.")])
        self.assertEqual(card["engineering"][0], {
            "index": 0, "text": "Where does part 1 live? In place 1.",
            "question": "Where does part 1 live?", "answer": "In place 1.", "detail": ""})

    def test_an_index_is_the_place_in_the_stored_list(self):
        # A dispute names the assumption by it, so what is left out still counts.
        card = asks.decision_card(asked((), [assumed(1), assumed(2)]), {})
        self.assertEqual([a["index"] for a in card["engineering"]], [0, 1])
        broken = asked()
        broken["factory"]["assumptions"] = [None, {"question": 5}, assumed(3)]
        self.assertEqual([a["index"] for a in
                          asks.decision_card(broken, {})["engineering"]], [2])

    def test_a_row_with_neither_has_no_card(self):
        for item in (asked(), {"id": "BL-1"}, {"factory": None}, None, [], "x"):
            self.assertIsNone(asks.decision_card(item, {}))

    def test_a_damaged_row_raises_nothing(self):
        for value in WRONG:
            damaged = [
                {"factory": value}, {"factory": {"decisions": value, "assumptions": value}},
                asked([dict.fromkeys(question(), value)], [dict.fromkeys(assumed(), value)]),
                asked([{"id": value, "question": "Which one?", "options": value,
                        "recommended": value}],
                      [{"question": "Where?", "answer": "Here.", "says": value, "notice": value,
                        "detail": value}]),
                asked([question(options=[{"key": value, "label": value, "leadsTo": value}])])]
            for item in damaged:
                for said in (value, {"Q1": value}):
                    with self.subTest(item=str(item)[:70], said=str(said)[:20]):
                        card = asks.decision_card(item, said)
                        json.dumps(card)
                        for full in (False, True):
                            asks.decision_lines(card, full)


class DecisionLinesTest(unittest.TestCase):
    def card(self) -> dict:
        return asks.decision_card(
            asked([question(1, detail="`csv` or `json`?"), question(2)],
                  [assumed(1, says="The page keeps its name.", notice="user", detail="`title`."),
                   assumed(2, detail="`src/report.py`."), assumed(3)]),
            {"Q1": {"text": "It waits.", "clock": False}})

    FIRST = [["head", "2 questions need your answer before this can be built"],
             ["context", "The format decides what the reader can open."],
             ["question", "Which format does export 1 use?"],
             ["option", "b) Option b  (recommended)"], ["leads", "It does b."],
             ["option", "a) Option a"], ["leads", "It does a."],
             ["waits", "It waits."]]
    SECOND = [["context", "The format decides what the reader can open."],
              ["question", "Which format does export 2 use?"],
              ["option", "b) Option b  (recommended)"], ["leads", "It does b."],
              ["option", "a) Option a"], ["leads", "It does a."]]

    def test_the_card_in_order(self):
        self.assertEqual(asks.decision_lines(self.card()), self.FIRST + self.SECOND + [
            ["head", "The factory will go ahead on these unless you say otherwise"],
            ["count", "What users will notice (1)"], ["says", "- The page keeps its name."],
            ["count", "Engineering choices (2)"]])

    def test_in_full_every_detail_and_every_engineering_choice(self):
        self.assertEqual(asks.decision_lines(self.card(), full=True),
                         self.FIRST + [["detail", "`csv` or `json`?"]] + self.SECOND + [
            ["head", "The factory will go ahead on these unless you say otherwise"],
            ["count", "What users will notice (1)"], ["says", "- The page keeps its name."],
            ["detail", "`title`."],
            ["count", "Engineering choices (2)"],
            ["says", "- Where does part 2 live? In place 2."], ["detail", "`src/report.py`."],
            ["says", "- Where does part 3 live? In place 3."]])

    def test_a_section_with_nothing_in_it_has_no_line(self):
        only = asks.decision_card(asked([question(1)]), {})
        self.assertEqual([kind for kind, _ in asks.decision_lines(only)],
                         ["head", "context", "question", "option", "leads", "option", "leads"])
        only = asks.decision_card(asked((), [assumed(1)]), {})
        self.assertEqual(asks.decision_lines(only), [
            ["head", "The factory will go ahead on these unless you say otherwise"],
            ["count", "Engineering choices (1)"]])

    def test_the_fixed_words_are_in_the_voice(self):
        for kind, text in asks.decision_lines(self.card(), full=True):
            if kind in ("head", "count"):
                self.assertEqual(factory_words(text), [], text)
                self.assertTrue(core.is_plain_line(text, asks.CARD_LINE_MAX), text)

    def test_a_card_of_a_wrong_shape_raises_nothing(self):
        for value in WRONG:
            for card in (value, dict.fromkeys(self.card(), value),
                         dict(self.card(), open=[dict.fromkeys(self.card()["open"][0], value)],
                              user=[{"text": value, "detail": value}], engineering=value)):
                for full in (False, True):
                    with self.subTest(card=repr(card)[:60], full=full):
                        for pair in asks.decision_lines(card, full):
                            self.assertTrue(isinstance(pair, list) and len(pair) == 2
                                            and all(isinstance(t, str) for t in pair), pair)
        for card in (None, [], "x", 5):
            self.assertEqual(asks.decision_lines(card), [])


# ------------------------------------------------------------ the review card ----

PARTS = [{"name": "Export as CSV", "description": "One button."},
         {"name": "Export as PDF", "description": "Another button."}]
PASSED_ON = {"door": {"name": "deploy", "matched": WHY}, "sentences": ["s"], "refusal": None}
REFUSED = {"door": {"name": "deploy", "matched": WHY}, "sentences": [], "refusal": "no"}
VERDICTS = {"groom-report": "stands", "groom-pending": "revise", "groom-done": "done",
            "groom-retire": "retire", "groom-split": "split", "groom-merge": "merge"}


def waiting(*reasons, verdict=None, pending=None, triage=True, ask=None, **more) -> dict:
    """A row whose review card waits for `reasons`, whole enough to be accepted."""
    verdict = verdict or VERDICTS.get(reasons[0] if reasons else None, "stands")
    if pending is None:
        pending = {"split": {"parts": copy.deepcopy(PARTS)},
                   "merge": {"duplicateOf": "BL-004"}}.get(verdict, {})
    groom = {"verdict": verdict, "summary": "A reason.", "pending": pending,
             "basis": {"item": "x"}}
    if ask is not None:
        groom["ask"] = ask
    obj = {"stage": "decide", "review": {"since": "2026-12-20T10:00:00Z",
                                         "reasons": list(reasons)}, "groom": groom}
    if triage:
        obj["triage"] = {"route": "operator-merges"}
    return {"id": "BL-012", "name": "Export", "description": "Export it.",
            "factory": {**obj, **more}}


CARD_SAID = {
    "groom-report": ("The factory suggests changes to this item and has not made them",
                     "The changes below are made to BL-012, and it goes on to be built the way "
                     "you choose."),
    "groom-pending": ("The factory suggests changes to this item that need your go-ahead",
                      "The changes below are made to BL-012, and it goes on to be built the way "
                      "you choose."),
    "groom-done": ("The factory thinks this is already built",
                   "BL-012 is closed as already done. Nothing is built."),
    "groom-retire": ("The factory suggests dropping this item",
                     "BL-012 is closed. Nothing is built."),
    "groom-split": ("The factory suggests splitting this into 2 items",
                    "BL-012 is closed and 2 new items take its place, with its priority and what "
                    "it depends on."),
    "groom-merge": ("The factory thinks this repeats BL-004",
                    "BL-012 is closed and noted on BL-004. Items that depend on BL-012 will "
                    "depend on BL-004."),
    "triage-report": ("The factory has looked at this item and waits for your go-ahead",
                      "BL-012 goes on to be built the way you choose below."),
    "triage-not-evaluated": ("The factory could not work out how to handle this item",
                             "BL-012 goes on to be built the way you choose below."),
    "triage-send-back": ("The factory thinks this item is not ready to be built yet",
                         "BL-012 goes on to be built anyway, the way you choose below."),
    "triage-sent-back-again": ("The factory still thinks this item is not ready to be built",
                               "BL-012 goes on to be built anyway, the way you choose below."),
    "too-many-questions": ("This item is too open to build: it would need more than five answers "
                           "from you", None),
    "build-blocked": ("Building this stopped on a question the factory could not settle", None),
}


class CardTest(unittest.TestCase):
    KEYS = {"headline", "proposes", "why", "accept", "notes", "offerAccept", "removeOnly", "target"}
    TARGET = {"id": "BL-004", "name": "Export every report", "status": "pending"}

    def buttons(self, found, offer, only=False):
        self.assertIs(found["offerAccept"], offer, found)
        self.assertIs(found["removeOnly"], only, found)

    def sound(self, text):
        self.assertTrue(core.is_plain_line(text, asks.CARD_LINE_MAX), (len(text), text))
        self.assertEqual(factory_words(text), [], text)
        self.assertNotRegex(text, r"[{}]|\s\s|\.\.\.\.|None|^[a-z]")

    def test_every_card_word_for_word(self):
        self.assertEqual(set(CARD_SAID), set(asks.CARDS))
        for reason, (headline, accept) in CARD_SAID.items():
            with self.subTest(reason=reason):
                found = asks.card(waiting(reason))
                self.assertEqual(set(found), self.KEYS)
                self.assertEqual((found["headline"], found["accept"]), (headline, accept))
                self.assertEqual((found["proposes"], found["why"]), (None, None))

    def test_the_words_hold_the_numbers_the_code_holds(self):
        self.assertEqual(core.ASK_MAX, 5)           # "more than five answers"
        self.assertEqual(set(asks.CARD_ORDER), set(asks.CARDS))
        self.assertEqual(len(asks.CARD_ORDER), len(asks.CARDS))

    def test_only_the_two_that_accept_always_refuses_have_no_sentence(self):
        self.assertEqual([r for r in asks.CARD_ORDER if asks.CARDS[r]["accept"] is None],
                         ["too-many-questions", "build-blocked"])
        self.assertEqual(asks.card(waiting("too-many-questions"))["notes"],
                         ["Send it back with a note that makes it specific, or remove it."])
        self.assertEqual(asks.card(waiting("build-blocked"))["notes"],
                         ["Send it back with a note that answers the question, or remove it."])

    def test_a_row_with_no_review_has_no_card(self):
        self.assertIsNone(asks.card(row()))
        for item in (None, 5, {}, {"factory": None}, {"factory": {"review": "x"}}):
            self.assertIsNone(asks.card(item))

    def test_a_reason_nobody_knows_gets_the_general_headline(self):
        for reasons in ([], ["new-reason"], [None, 7, []]):
            found = asks.card(waiting(*reasons))
            self.assertEqual((found["headline"], found["accept"]),
                             ("This item needs your decision before the factory goes on.", None))
            # The server decides what a later release's card may do.
            self.buttons(found, True)
        self.buttons(asks.card(waiting("new-reason", pending={})), True)
        self.buttons(asks.card(waiting("new-reason", verdict="split"), REFUSED), False)
        self.buttons(asks.card(dict(waiting("new-reason"), status="shipped")), False, True)

    def test_the_first_reason_in_the_order_is_the_headline_and_the_others_are_notes(self):
        for n, first in enumerate(asks.CARD_ORDER):
            for second in asks.CARD_ORDER[n + 1:]:
                with self.subTest(first=first, second=second):
                    # Whatever the order on the row.
                    found = asks.card(waiting(second, first, verdict=VERDICTS.get(first)))
                    self.assertEqual(found["headline"], CARD_SAID[first][0])
                    # That the card waits is no news beside another reason.
                    self.assertEqual(asks.CARDS[second]["headline"].partition("{")[0]
                                     in " ".join(found["notes"]), second != "triage-report")

    def test_suggested_changes_are_named_before_anything_about_building_it(self):
        # Accept makes the changes: the sentence of the headline's reason must say so.
        for reason in ("triage-not-evaluated", "triage-send-back", "triage-sent-back-again",
                       "triage-report"):
            for changes in ("groom-report", "groom-pending"):
                self.assertIn("The changes below are made",
                              asks.card(waiting(changes, reason))["accept"])

    def test_the_grooms_words_stand_only_under_its_own_verdict(self):
        ask = {"proposes": "Drop it.", "why": "Nobody uses it any more."}
        for reason in asks.CARD_ORDER:
            with self.subTest(reason=reason):
                found = asks.card(waiting(reason, ask=ask))
                said = (found["proposes"], found["why"])
                self.assertEqual(said, ("Drop it.", "Nobody uses it any more.")
                                 if reason.startswith("groom-") else (None, None))
        one = asks.card(waiting("groom-retire", ask={"proposes": "Drop it.", "why": "a\nb"}))
        self.assertEqual((one["proposes"], one["why"]), ("Drop it.", None))

    def test_a_flag_is_passed_on(self):
        cause = '(the word "publish" in the notes)'
        self.assertEqual(asks.card(waiting("groom-split"), PASSED_ON)["notes"], [
            f"This work was flagged as possibly hard to undo {cause}. Each new item carries a "
            "note of that flag."])
        self.assertEqual(asks.card(waiting("groom-merge"), PASSED_ON)["notes"], [
            f"This work was flagged as possibly hard to undo {cause}. BL-004 gets a note of that "
            "flag."])
        for reason in ("groom-split", "groom-merge"):
            self.assertIsNotNone(asks.card(waiting(reason), PASSED_ON)["accept"])
        bare = dict(PASSED_ON, door={"name": "deploy", "matched": None})
        self.assertEqual(asks.card(waiting("groom-split"), bare)["notes"], [
            "This work was flagged as possibly hard to undo. Each new item carries a note of that "
            "flag."])

    def test_a_flag_that_cannot_be_passed_on_refuses_the_accept(self):
        for reason in ("groom-split", "groom-merge"):
            found = asks.card(waiting(reason), REFUSED)
            self.assertIsNone(found["accept"])
            self.buttons(found, False)
            self.assertEqual(found["notes"], [
                "BL-012 cannot be accepted this way: it was flagged as possibly hard to undo (the "
                'word "publish" in the notes), and a flag on it cannot be passed on here. Send it '
                "back or remove it."])
        # Of two flags one is passed on: the plan names the first, which may be that one.
        both = dict(REFUSED, sentences=["s"])
        self.assertIn("possibly hard to undo, and a flag on it",
                      asks.card(waiting("groom-split"), both)["notes"][0])

    def test_why_an_accept_is_refused(self):
        cases = [
            ("The suggested items cannot be used as they are. Send it back or remove it.",
             waiting("groom-split", pending={"parts": PARTS[:1]}), None),
            ("The factory kept no record of what BL-012 said when it looked at it. Send it back "
             "or remove it.",
             waiting("groom-split", groom={"verdict": "split", "pending": {"parts": PARTS}}),
             None),
            ("BL-012 has changed since the factory looked at it. Have it looked at again, or "
             "remove it.", waiting("groom-split"), "the item changed"),
            ("The factory did not say which other item this repeats. Send it back or remove it.",
             waiting("groom-merge", pending={}), None),
            ("The factory did not say which other item this repeats. Send it back or remove it.",
             waiting("groom-merge", pending={"duplicateOf": "BL-012"}), None),
            ("There is nothing to accept for BL-012 yet. Send it back or remove it.",
             waiting("triage-report", groom=None), None),
            ("There is nothing to accept for BL-012 yet. Send it back or remove it.",
             waiting("groom-retire", verdict="stands"), None),
            ("The factory has not yet worked out how to build BL-012. Send it back or remove it.",
             waiting("groom-report", triage=False), None),
            ("BL-012 has changed since the factory looked at it, so the suggested name or "
             "description cannot replace what is there now. Accept it without the changes, have "
             "it looked at again, or remove it.",
             waiting("groom-pending", pending={"changes": {"name": "Other"}}),
             "the item changed")]
        for note, item, stale in cases:
            with self.subTest(note=note):
                found = asks.card(item, None, stale)
                self.assertIsNone(found["accept"])
                self.assertEqual(found["notes"][-1], note)
                # Only a refused new name or description leaves a button.
                self.buttons(found, "Accept it without the changes" in note)

    def test_an_open_target_of_a_repeat_is_named(self):
        for status in asks.OPEN_STATUSES:
            found = asks.card(waiting("groom-merge"), None, None, dict(self.TARGET, status=status))
            self.assertEqual(found["target"], f"Merges into BL-004 Export every report ({status}).")
            self.assertIsNotNone(found["accept"])
            self.buttons(found, True)
        found = asks.card(waiting("groom-merge"), None, None, dict(self.TARGET, name=""))
        self.assertEqual(found["target"], "Merges into BL-004 (pending).")
        long = asks.card(waiting("groom-merge"), None, None, dict(self.TARGET, name="word " * 400))
        self.sound(long["target"])
        self.assertTrue(long["target"].endswith("(pending)."), long["target"])

    def test_a_target_that_is_gone_or_closed_refuses_the_accept(self):
        way = " Send this item back to be looked at again, or remove it."
        cases = [(False, "BL-004 is not in the backlog." + way)]
        cases += [(dict(self.TARGET, status=status),
                   f"BL-004 Export every report is {status}: it is no longer open." + way)
                  for status in ("shipped", "discarded")]
        for target, note in cases:
            with self.subTest(target=target):
                found = asks.card(waiting("groom-merge"), PASSED_ON, None, target)
                self.assertEqual((found["accept"], found["target"]), (None, None))
                self.assertEqual(found["notes"], [note])
                self.buttons(found, False)
                self.sound(note)

    def test_a_target_nobody_looked_for_says_and_decides_nothing(self):
        found = asks.card(waiting("groom-merge"))
        self.assertIsNone(found["target"])
        self.buttons(found, True)

    def test_only_a_repeat_of_another_item_on_an_open_item_names_a_target(self):
        for item in (waiting("groom-split"), dict(waiting("groom-merge"), status="shipped"),
                     waiting("groom-merge", pending={"duplicateOf": "BL-012"}),
                     waiting("groom-merge", pending={})):
            self.assertIsNone(asks.card(item, None, None, self.TARGET)["target"])

    def test_a_card_that_refuses_the_accept_does_not_say_where_it_merges(self):
        refused = (waiting("too-many-questions", verdict="merge"),
                   waiting("triage-report", verdict="merge"))       # nothing to accept
        for item in refused:
            with self.subTest(reasons=item["factory"]["review"]["reasons"]):
                found = asks.card(item, None, None, self.TARGET)
                self.assertEqual((found["accept"], found["target"]), (None, None))
        self.assertIn("There is nothing to accept for BL-012 yet.", found["notes"][-1])
        # A flag that cannot be passed on is the plan's own refusal: the line is still true.
        found = asks.card(waiting("groom-merge"), REFUSED, None, self.TARGET)
        self.assertIsNone(found["accept"])
        self.assertEqual(found["target"], "Merges into BL-004 Export every report (pending).")

    def test_a_target_of_a_wrong_shape_raises_nothing(self):
        for target in [*WRONG, ["BL-004"], {"id": "BL-004", "name": "x"}, {"status": 7},
                       dict(self.TARGET, name="a\nb"), dict(self.TARGET, status="a\nb"),
                       dict(self.TARGET, name=7)]:
            with self.subTest(target=repr(target)[:60]):
                found = asks.card(waiting("groom-merge"), None, None, target)
                self.assertIs(type(found["offerAccept"]), bool)
                self.assertIs(type(found["removeOnly"]), bool)
                for text in [found["headline"], found["target"], *found["notes"]]:
                    if text is not None:
                        self.sound(text)

    def test_a_reason_nobody_knows_offers_nothing_the_card_refuses(self):
        for item, stale, target in (
                (waiting("new-reason", groom=None), None, None),
                (waiting("new-reason", triage=False), None, None),
                (waiting("new-reason", verdict="split"), "the item changed", None),
                (waiting("new-reason", verdict="split", pending={}), None, None),
                (waiting("new-reason", verdict="merge", pending={}), None, None),
                (waiting("new-reason", verdict="merge"), None, False)):
            found = asks.card(item, None, stale, target)
            self.assertTrue(found["notes"], found)
            self.buttons(found, False)
        # The one refusal the same button gets past, without the changes.
        found = asks.card(waiting("new-reason", pending={"changes": {"name": "Other"}}), None,
                          "the item changed")
        self.assertTrue(found["notes"])
        self.buttons(found, True)

    def test_a_rewrite_with_no_record_of_what_was_read_keeps_its_button(self):
        for verdict in ("stands", "revise"):
            found = asks.card(waiting("groom-pending", groom={
                "verdict": verdict, "pending": {"changes": {"name": "Other"}}}))
            self.assertIsNone(found["accept"])
            self.buttons(found, True)
        found = asks.card(waiting("groom-split", groom={"verdict": "split",
                                                        "pending": {"parts": PARTS}}))
        self.buttons(found, False)

    def test_a_change_elsewhere_or_with_no_rewrite_refuses_nothing(self):
        for item, stale in ((waiting("groom-split"), "an adjacent item changed"),
                            (waiting("groom-merge"), "the item changed"),
                            (waiting("groom-pending", pending={"changes": {
                                "addDependencies": ["BL-001"]}}), "the item changed"),
                            (waiting("groom-pending", pending={"changes": {"name": "Export"}}),
                             "the item changed")):
            self.assertIsNotNone(asks.card(item, None, stale)["accept"])

    def test_a_closed_item_has_nothing_to_accept(self):
        for status in ("shipped", "discarded"):
            for reason in asks.CARD_ORDER:
                with self.subTest(status=status, reason=reason):
                    found = asks.card(dict(waiting(reason), status=status), PASSED_ON)
                    self.assertIsNone(found["accept"])
                    self.buttons(found, False, True)
                    self.assertEqual(found["notes"][-1],
                                     f"BL-012 is already marked {status} in the backlog, so there "
                                     "is nothing to accept. Remove it.")
                    # Nothing beside it offers a way the closed item does not have.
                    self.assertEqual(len(found["notes"]), 1)

    def test_accept_is_promised_only_for_a_verdict_that_fits_the_reason(self):
        fits = {"groom-done": ("done",), "groom-retire": ("retire",), "groom-split": ("split",),
                "groom-merge": ("merge",), "too-many-questions": (), "build-blocked": ()}
        for reason in asks.CARD_ORDER:
            for verdict in ("stands", "revise", "done", "retire", "split", "merge"):
                with self.subTest(reason=reason, verdict=verdict):
                    pending = {"split": {"parts": PARTS},
                               "merge": {"duplicateOf": "BL-004"}}.get(verdict, {})
                    found = asks.card(waiting(reason, verdict=verdict, pending=pending))
                    self.assertEqual(found["accept"] is not None,
                                     verdict in fits.get(reason, ("stands", "revise")))
                    self.buttons(found, found["accept"] is not None)

    def test_names_are_compared_as_accept_compares_them(self):
        item = dict(waiting("groom-pending", pending={"changes": {"name": " Hand "}}),
                    name="Hand")
        self.assertIsNotNone(asks.card(item, None, "the item changed")["accept"])

    def test_a_refused_split_or_repeat_says_nothing_of_passing_a_flag_on(self):
        for item, stale in ((waiting("groom-split", pending={"parts": PARTS[:1]}), None),
                            (waiting("groom-split"), "the item changed"),
                            (waiting("groom-split", groom={"verdict": "split",
                                                           "pending": {"parts": PARTS}}), None),
                            (waiting("groom-merge", pending={}), None),
                            (dict(waiting("groom-merge"), status="shipped"), None)):
            found = asks.card(item, PASSED_ON, stale)
            self.assertIsNone(found["accept"])
            self.assertEqual(len(found["notes"]), 1, found["notes"])
            self.assertNotIn("note of that flag", found["notes"][0])

    def test_headlines_without_the_number_or_the_item(self):
        self.assertEqual(asks.card(waiting("groom-split", pending={}))["headline"],
                         "The factory suggests splitting this into several items")
        self.assertEqual(asks.card(waiting("groom-merge", pending={}))["headline"],
                         "The factory thinks this repeats another item")

    def test_every_text_is_in_the_voice_and_within_its_limit(self):
        ids = ("BL-012", "BL-" + "9" * 400, None, 5)
        for reason in asks.CARD_ORDER:
            for item_id in ids:
                for plan in (None, PASSED_ON, REFUSED,
                             dict(PASSED_ON, door={"name": "d", "matched": "path " + P}),
                             dict(REFUSED, door={"name": "d", "matched": "x" * 900})):
                    for stale in (None, "the item changed"):
                        for status in ("pending", "shipped", "discarded"):
                            item = dict(waiting(reason), id=item_id, status=status)
                            found = asks.card(item, plan, stale)
                            for text in [found["headline"], found["accept"], *found["notes"]]:
                                if text is not None:
                                    self.sound(text)
        for text in asks.CARD_NOTES.values():
            self.assertEqual(factory_words(text), [], text)

    def test_rows_and_plans_of_wrong_shapes_raise_nothing(self):
        for value in WRONG:
            items = [value, {"factory": value}, {"factory": {"review": value}},
                     {"factory": {"review": {"reasons": value}}}, dict(waiting(), id=value)]
            for reason in asks.CARD_ORDER:
                items += [waiting(reason, groom=value), waiting(reason, triage=value),
                          waiting(reason, pending=value), waiting(reason, ask=value),
                          waiting(reason, pending={"parts": value, "duplicateOf": value,
                                                   "changes": value}),
                          waiting(reason, groom={"verdict": value, "basis": value})]
            for item in items:
                for plan in (None, value, {"door": value, "sentences": value, "refusal": value}):
                    with self.subTest(item=repr(item)[:90], plan=repr(plan)[:40]):
                        found = asks.card(item, plan, value)
                        if found is not None:
                            self.assertEqual(set(found), self.KEYS)
                            self.assertIs(type(found["offerAccept"]), bool)
                            self.assertIs(type(found["removeOnly"]), bool)
                            for text in [found["headline"], *found["notes"]]:
                                self.sound(text)
                            if found["accept"] is not None:
                                self.sound(found["accept"])


class WithheldWordsTest(unittest.TestCase):
    """The stored texts themselves come from factory_review.change_view: a
    test beside it runs every form it writes through withheld_words."""
    FORMS = (
        ("binary: {} file(s) git counts as binary, not shown: {}",
         "1 file that cannot be read as text (a.py)",
         "2 files that cannot be read as text (a.py, b.py)"),
        ("cut: {} file(s) with lines cut at 2000 characters: {}",
         "the ends of very long lines in a.py", "the ends of very long lines in a.py, b.py"),
        ("left out: {} file(s) whose diff did not fit in the budget: {}",
         "all of a.py: the change was too large to show whole",
         "all of a.py, b.py: the change was too large to show whole"),
        ("left out: {} file(s) git took longer than its time limit on: {}",
         "all of a.py: it took too long to prepare",
         "all of a.py, b.py: they took too long to prepare"),
        ("left out: {} file(s) not diffed within 600 seconds: {}",
         "all of a.py: it took too long to prepare",
         "all of a.py, b.py: they took too long to prepare"),
        ("left out: {} file(s) whose name git cannot be given: {}",
         "1 file whose name could not be read", "2 files whose names could not be read"),
        ("left out: {} file(s) git gave no diff for that shows the change: {}",
         "all of a.py: its change could not be shown",
         "all of a.py, b.py: their change could not be shown"),
    )

    def test_each_form_for_one_file_and_for_several(self):
        self.assertEqual(len(self.FORMS) + 1, len(asks.WITHHELD_WORDS))
        for form, one, two in self.FORMS:
            with self.subTest(form=form):
                self.assertEqual(asks.withheld_words(form.format(1, "a.py")), one)
                self.assertEqual(asks.withheld_words(form.format(2, "a.py, b.py")), two)
                self.assertEqual(factory_words(one + " " + two), [])
        rest = "not listed: {} more changed file(s), neither listed nor shown"
        self.assertEqual(asks.withheld_words(rest.format(1)), "1 more file that is not even listed")
        self.assertEqual(asks.withheld_words(rest.format(5)),
                         "5 more files that are not even listed")

    def test_a_text_cut_when_it_was_stored_names_only_whole_names(self):
        most = core.WITHHELD_TEXT_MAX
        form = "left out: 9 file(s) whose diff did not fit in the budget: "
        room = most - len(form)
        whole = form + "a" * (room - 5) + ", b.p"       # exactly at the limit
        self.assertEqual(len(whole), most)
        end = ": the change was too large to show whole"
        self.assertEqual(asks.withheld_words(whole),
                         "all of " + "a" * (room - 5) + " and others" + end)
        # The cut fell on the space between two names: the last one is left out too.
        between = (form + "a.py, " + "b" * (room - 8) + ", c.py")[:most]
        self.assertTrue(between.endswith(", "))
        self.assertEqual(asks.withheld_words(between), "all of a.py and others" + end)
        # One name alone that did not fit is shown as far as it goes.
        self.assertEqual(asks.withheld_words((form + "a" * 500)[:most]),
                         "all of " + "a" * room + "..." + end)
        # The cut fell right after the first name's comma: that comma goes too.
        comma = form + "a" * (room - 1) + ","
        self.assertEqual(len(comma), most)
        self.assertEqual(asks.withheld_words(comma), "all of " + "a" * (room - 1) + "..." + end)
        # Two under the limit nothing was cut.
        self.assertEqual(asks.withheld_words(form + "a" * (room - 7) + ", b.p"),
                         "all of " + "a" * (room - 7) + ", b.p" + end)

    def test_a_text_of_no_known_form_is_shown_as_it_is(self):
        for text in ("binary: 1 file(s): a.png", "binary: 2 file(s) git counts as binary, not sho",
                     "a.png", ""):
            self.assertEqual(asks.withheld_words(text), text)
        self.assertEqual(asks.withheld_words("two\nlines\x1b[2J"), "two lines [2J")
        for value in WRONG:
            self.assertIsInstance(asks.withheld_words(value), str)

    def test_the_point_lists_them_and_the_facts_stay_as_stored(self):
        stored = [self.FORMS[2][0].format(1, "a.py"), self.FORMS[1][0].format(1, "b.csv")]
        item = row(reviewed={"withheld": stored})
        found = [c for c in asks.concerns(item, config()) if c["key"] == "withheld"]
        self.assertEqual(found[0]["facts"], {"what": stored})
        self.assertEqual(asks.ready("withheld", found[0]["facts"], "merge")["text"],
                         "What it missed: all of a.py: the change was too large to show whole; "
                         "the ends of very long lines in b.csv. Read those parts yourself before "
                         "you merge.")

    def test_what_does_not_fit_in_the_point_is_other_parts_with_no_number(self):
        # The entries left out are kinds of part, and a number would be read as files.
        def text(*stored):
            return asks.ready("withheld", {"what": list(stored)}, "merge")["text"]
        end = " Read those parts yourself before you merge."
        long = self.FORMS[2][0].format(9, "a.tsx, b.tsx, " + "c" * 200)[:core.WITHHELD_TEXT_MAX]
        cut = self.FORMS[1][0].format(1, "src/" + "d" * 120 + ".csv")
        for stored in ((long, cut, cut), (long, cut, cut, cut)):
            self.assertEqual(text(*stored),
                             "What it missed: all of a.tsx, b.tsx and others: the change was too "
                             "large to show whole; and other parts." + end)
        # The first entry alone is over its room: its end is kept, then the same words.
        name = "x" * (core.WITHHELD_TEXT_MAX - 70) + ".py"
        said = text(self.FORMS[2][0].format(1, name)[:core.WITHHELD_TEXT_MAX - 2], *[long] * 3)
        self.assertRegex(said, r"; and other parts\. Read those parts yourself")
        self.assertNotRegex(said, r"and \d+ more")
        self.assertTrue(core.is_plain_line(said, core.ASK_TEXT_MAX), len(said))
        self.assertEqual(asks._listed(["a", "b"], 12, 3), "a and 4 more")      # every other caller


# ---------------------------------------------------------------- the alerts ----

PAUSE = {"since": "2026-12-14T15:00:00Z", "detail": "the reason", "until": None, "tries": 1,
         "nextProbeAt": "2026-12-14T16:00:00Z"}
AGAIN = " It tries again by itself after 2026-12-14 16:00 UTC."
LOGIN = ("The factory has paused itself because it could not use its Claude login (the reason). "
         "Nothing is built until it can. If you are logged out, run claude and type /login.")
ALERT_SAID = [
    ("hold-login", asks.hold_facts(dict(PAUSE, kind="login")),
     LOGIN + AGAIN + " To check now, run factory doctor with --probe."),
    ("hold-limit", asks.hold_facts(dict(PAUSE, kind="limit")),
     "The factory has paused itself because the plan's usage limit was reached." + AGAIN),
    ("hold-start", asks.hold_facts(dict(PAUSE, kind="start")),
     "The factory has paused itself because it could not start Claude on this computer (the "
     "reason). If it keeps happening, run factory doctor." + AGAIN),
    ("hold-service", asks.hold_facts(dict(PAUSE, kind="service")),
     "The factory has paused itself because it could not get an answer from Claude's service (the "
     "reason)." + AGAIN),
    ("hold-model", asks.hold_facts(dict(PAUSE, kind="model", model="opus", nextProbeAt=None)),
     "The factory has paused itself because the model it is set to use (opus) cannot be used: the "
     "reason. Choose another model in the settings, then run factory resume."),
    ("hold-api-billing", {}, "The factory has paused itself because its work would be charged to "
     "an API key and not to your plan. Nothing is built until that is fixed. Then run factory "
     "resume."),
    ("hold-overage", {}, "The factory has paused itself because its work started to spend "
     "extra-usage credits. Nothing is built until you have decided about that. Then run factory "
     "resume."),
    ("hold-connectors", {"detail": "gmail"}, "The factory has paused itself because a run loaded "
     "tools it was not given: gmail. Nothing is built until they are gone. Then run factory "
     "resume."),
    ("hold-unverified", {"detail": "no start line"}, "The factory has paused itself because it "
     "could not confirm that its last run kept to its rules: no start line. Nothing is built until "
     "you have checked. Then run factory resume."),
    ("hold-other", {"detail": "by hand"}, "The factory has paused itself: by hand. Nothing is "
     "built until it is fixed. Then run factory resume."),
    ("parked", {"id": "BL-012", "name": "Export the report",
                "reason": "build failed 3 times: npm ci failed"},
     "BL-012 Export the report has stopped: building it failed 3 times. Last problem: npm ci "
     "failed. Send it back with a note, or take it out of the factory."),
    ("parked-other", {"id": "BL-012", "name": "Export the report",
                      "reason": "the pull request was closed without merging"},
     "BL-012 Export the report has stopped: the pull request was closed without merging. Send it "
     "back with a note, or take it out of the factory."),
    ("commit", {"reason": "lint: refused"}, "The factory could not save its changes to git: lint: "
     "refused. Nothing is lost; the changes wait until a commit works."),
    ("merge", {"reason": "HTTP 502"}, "The factory could not finish its work on pull requests: "
     "HTTP 502. It tries again by itself."),
    ("deploy-failed", {"item": "BL-012", "detail": "Deploy to Azure"}, "BL-012 did not go live: "
     "Deploy to Azure failed on GitHub. The factory merges nothing more until a later one succeeds "
     "or you tell it to go on, in the Factory tab or with factory go-on. It goes on building."),
    ("deploy-overdue", {"item": None, "detail": "Deploy to Azure"}, "The last change on the main "
     "branch is not live yet: Deploy to Azure on GitHub has not ended for a long time. The factory "
     "merges nothing more until it ends or you tell it to go on, in the Factory tab or with "
     "factory go-on. It goes on building."),
    ("not-now", {"stage": "verify", "detail": "npm ci failed"}, "Nothing is being tested for now: "
     "npm ci failed. It starts again by itself once that is gone."),
    ("main-behind", {"count": 4, "reason": "the merge would conflict"}, "Your copy of the main "
     "branch is 4 commits behind the remote copy, and the factory could not bring it up to date: "
     "the merge would conflict. Building does not wait for this: it starts from the remote copy."),
    ("stopped", {"by": "editor"}, "The factory is stopped: the Factory tab stopped it. Nothing "
     "runs until you resume it."),
    ("stopped-everywhere", {"by": "telegram"}, "Every factory on this computer is stopped: a "
     "Telegram message stopped them. Nothing runs until you resume them."),
    ("off", {}, "The factory is switched off for this project. Nothing runs until it is switched "
     "on."),
]


class AlertTest(unittest.TestCase):
    def sound(self, text, most=asks.ALERT_MAX):
        self.assertTrue(core.is_plain_line(text, most), (len(text), text))
        self.assertEqual(factory_words(text), [], text)
        self.assertNotRegex(text, r"[{}]|\s\s|\.\.\.\.|None|^[a-z]")

    def test_every_alert_word_for_word(self):
        self.assertEqual([said[0] for said in ALERT_SAID], list(asks.ALERTS))
        for kind, given, text in ALERT_SAID:
            with self.subTest(kind=kind):
                self.assertEqual(asks.alert(kind, given), text)
                self.sound(text)

    def test_what_is_repeated_here_is_what_the_governor_holds(self):
        import factory
        import factory_governor as governor
        self.assertEqual(asks.PROBE_HOLDS, governor.PROBE_HOLDS)
        self.assertEqual(asks.FAMILIES, governor.FAMILIES)
        for kind in governor.PROBE_HOLDS + governor.OPERATOR_HOLDS:
            self.assertIn(f"hold-{kind}", asks.ALERTS)
        for value in ("opus", "claude-fable-5-2", "Sonnet", "--no-such-flag", "", " ", None, 5):
            self.assertEqual(bool(asks._model(value)), factory._known_model(value) is not None,
                             value)
        self.assertEqual(set(asks.STAGE_WORDS),
                         (set(core.FACTORY_STAGES) - {"done", "parked"}) | {"prioritize", "note"})

    def test_a_stage_is_named_as_the_reader_knows_it(self):
        self.assertEqual(asks.stage_name("wireframe"), "drawing")
        for stage in core.FACTORY_STAGES:
            if stage != "wireframe":
                self.assertEqual(asks.stage_name(stage), stage)
        for odd in (None, 5, [], {}):
            self.assertEqual(asks.stage_name(odd), str(odd))

    def test_where_an_item_is_is_one_clean_line_whatever_the_row_holds(self):
        since = "2026-12-25T10:00:00Z"
        self.assertEqual(asks.stage_since({"stage": "wireframe", "stageSince": since}),
                         f"drawing since {since}")
        bad = "x\x1b[2J\nerror: forged"
        self.assertEqual(asks.stage_name(bad), "x [2J error: forged")
        self.assertEqual(asks.stage_since({"stage": bad, "stageSince": bad}),
                         "x [2J error: forged since x [2J error: forged")
        for odd in (None, 5, [1], {}, {"stage": [1], "stageSince": 5}):
            self.assertIn(" since an unknown time", asks.stage_since(odd))

    def test_a_pause_an_items_run_raised_names_the_item_and_the_way_out(self):
        hold = dict(PAUSE, kind="login", model="opus", item="BL-007", stage="review")
        self.assertEqual(asks.alert("hold-login", asks.hold_facts(hold)), LOGIN + AGAIN +
                         " It happened while working on BL-007 with the model opus. To try again "
                         "now, run factory resume. If only that item keeps causing it, run factory "
                         "leave BL-007 first, or choose another model for it.")

    def test_how_to_try_again_stands_before_how_to_leave_the_item_out(self):
        # The cause may be the whole account: leaving a good item out would not help.
        for kind in asks.PROBE_HOLDS:
            hold = dict(PAUSE, kind=kind, model="opus", item="BL-007", stage="build")
            said = asks.alert(f"hold-{kind}", asks.hold_facts(hold))
            with self.subTest(kind=kind):
                again = said.index("To try again now, run factory resume.")
                self.assertLess(again, said.index("factory leave BL-007"))
                self.assertNotIn("To go on without", said)

    def test_a_pause_the_daily_job_raised_says_how_to_switch_the_job_off(self):
        hold = dict(PAUSE, kind="service", model="opus", item=None, stage="prioritize")
        said = asks.alert("hold-service", asks.hold_facts(hold))
        self.assertTrue(said.endswith(
            AGAIN + " It happened while putting the backlog in order with the model opus. To try "
            "again now, run factory resume. If only that keeps causing it, first set "
            'stages.prioritize.mode to "off" in factory/config.json or change its model.'), said)

    def test_a_pause_on_a_model_alone_ends_by_resume(self):
        hold = dict(PAUSE, kind="limit", model="opus", item=None, stage=None)
        self.assertTrue(asks.alert("hold-limit", asks.hold_facts(hold)).endswith(
            AGAIN + " It happened with the model opus. To try again now, run factory resume."))
        # Without a model resume does not end it, so it is not offered.
        for model in (None, "--no-such-flag"):
            self.assertNotIn("resume", asks.alert("hold-limit",
                                                  asks.hold_facts(dict(hold, model=model))))

    def test_who_raised_it_is_not_said_of_a_pause_only_the_operator_ends(self):
        hold = dict(PAUSE, kind="overage", model="opus", item="BL-007", stage="build")
        self.assertEqual(asks.alert("hold-overage", asks.hold_facts(hold)),
                         dict((s[0], s[2]) for s in ALERT_SAID)["hold-overage"])

    def test_a_missing_fact_leaves_its_clause_out(self):
        self.assertNotIn("again by itself", asks.alert("hold-limit", {}))
        self.assertIn("(no reason was recorded)", asks.alert("hold-service", {}))
        self.assertIn("is set to use cannot be used", asks.alert("hold-model", {}))
        self.assertIn("main branch may be behind the remote copy", asks.alert("main-behind", {}))
        self.assertIn("working on BL-007.",
                      asks.alert("hold-service", {"item": "BL-007", "leave": False}))

    def test_a_time_that_is_none_is_shown_as_it_is(self):
        self.assertIn("after tomorrow.", asks.alert("hold-limit", {"next": "tomorrow"}))

    def test_an_item_that_stopped(self):
        def said(reason):
            return asks.alert("parked", {"id": "BL-012", "reason": reason})
        self.assertIn("working out how to build it failed once. Last problem: x.",
                      said("triage failed 1 times: x"))
        self.assertIn("failed 2 times. Last problem: a b.", said("review failed 2 times: a\nb"))
        self.assertIn("working on it failed 2 times", said("elsewhere failed 2 times: x"))
        self.assertIn("BL-012 has stopped: verify: the tests failed. Send",
                      said("verify: the tests failed"))
        # A text cut before it was stored keeps its mark, and gets no fourth dot.
        self.assertIn("Last problem: the end was cut... Send",
                      said("build failed 3 times: the end was cut..."))
        self.assertIn("no reason was recorded", said(None))

    def test_main_behind_says_a_count_only_when_there_is_one(self):
        def said(count):
            return asks.alert("main-behind", {"count": count, "reason": "a conflict"})
        rest = (" the remote copy, and the factory could not bring it up to date: a conflict. "
                "Building does not wait for this: it starts from the remote copy.")
        self.assertEqual(said(3), "Your copy of the main branch is 3 commits behind" + rest)
        self.assertEqual(said(1), "Your copy of the main branch is 1 commit behind" + rest)
        for count in (None, 0, -1, True, "3", 2.5):
            self.assertEqual(said(count), "Your copy of the main branch may be behind" + rest, count)

    def test_an_item_whose_failure_holds_no_reason(self):
        for reason in ("build failed 2 times: ", "build failed 2 times:  \n "):
            self.assertEqual(
                asks.alert("parked-other", {"id": "BL-012", "reason": reason}),
                "BL-012 has stopped: building it failed 2 times. Last problem: no reason was "
                "recorded. Send it back with a note, or take it out of the factory.")

    def test_an_item_that_stopped_is_named_by_its_id_and_its_name(self):
        def said(name, reason="build failed 2 times: x"):
            return asks.alert("parked", {"id": "BL-012", "name": name, "reason": reason})
        most = "n" * asks.NAME_SHOWN
        self.assertTrue(said(most).startswith(f"BL-012 {most} has stopped: building it"))
        self.assertTrue(said(most + "n").startswith(f"BL-012 {most[:-3]}... has stopped: "))
        self.assertTrue(said("Two\nlines").startswith("BL-012 Two lines has stopped: "))
        for missing in (None, "", " \n", 7, ["x"]):
            for reason in ("build failed 2 times: x", "it was closed"):
                self.assertTrue(said(missing, reason).startswith("BL-012 has stopped: "), missing)

    def test_every_alert_holds_its_limit_and_its_way_out_however_long_its_texts_are(self):
        long = "word " * 400
        for kind, _given, text in ALERT_SAID:
            for most in (asks.ALERT_MAX, 300):
                for hold in ({}, {"model": "opus" * 50, "item": "BL-" + "9" * 90, "leave": True},
                             {"model": "opus", "job": "prioritize"}):
                    given = {"detail": long, "reason": long, "id": "BL-" + "9" * 90,
                             "name": long, "count": 10 ** 9, "by": long, "stage": "build",
                             "next": long if hold else PAUSE["nextProbeAt"], **hold}
                    said = asks.alert(kind, given, most)
                    with self.subTest(kind=kind, most=most, hold=hold):
                        self.sound(said, most)
                        if not hold:
                            self.assertTrue(said.endswith(text[-25:]), said)
        # The longest: a login that failed on an item's run, or on the daily job's.
        for hold, end in (
                ({"item": "BL-" + "9" * 90, "leave": True}, " first, or choose another model for it."),
                ({"job": "prioritize"}, 'in factory/config.json or change its model.')):
            said = asks.alert("hold-login", dict(hold, detail=long, model="opus" * 50,
                                                 next=PAUSE["nextProbeAt"]))
            self.sound(said)
            self.assertIn("To try again now, run factory resume. If only that", said)
            self.assertTrue(said.endswith(end), said)

    def test_a_kind_nobody_knows_sends_the_reader_to_doctor(self):
        for kind in ("hold-new", "", None, 7, [], "blackout"):
            self.assertEqual(asks.alert(kind, {}),
                             "Something about the factory needs a look. Run factory doctor.")

    def test_facts_of_wrong_shapes_raise_nothing(self):
        names = ("detail", "reason", "id", "name", "count", "by", "stage", "next", "model", "item",
                 "job", "leave")
        for kind in asks.ALERTS:
            for value in WRONG:
                for given in (value, dict.fromkeys(names, value)):
                    with self.subTest(kind=kind, given=repr(given)[:60]):
                        self.sound(asks.alert(kind, given))
        for value in WRONG:
            facts = asks.hold_facts(value)
            self.assertEqual(set(facts), {"detail", "model", "item", "job", "next", "leave"})
            asks.hold_facts(dict.fromkeys(("kind", "model", "item", "stage"), value))


class StandingTest(unittest.TestCase):
    AT = "2026-12-22T09:00:00Z"

    def like(self, **more):
        cfg = config()
        cfg["enabled"] = True
        return {"config": cfg, "state": {}, "board": {}, **more}

    def full(self):
        state = {"hold": dict(PAUSE, kind="overage"),
                 "commitFailed": {"at": "2026-12-22T09:30:00Z", "since": self.AT, "reason": "lint"},
                 "mergeError": {"reason": "HTTP 502", "since": self.AT},
                 "mainBehind": {"by": 2, "reason": "a conflict", "since": self.AT},
                 "notNow": {"verify": {"check": "setup", "detail": "npm", "since": self.AT},
                            "build": {"check": "fetch", "detail": "no answer", "since": self.AT}}}
        parked = [{"id": "BL-002", "name": "Export", "stageSince": self.AT,
                   "parkedReason": "build failed 3 times: x"},
                  {"id": "BL-003", "stageSince": self.AT, "parkedReason": "it was closed"}]
        like = self.like(state=state, board={"parked": parked},
                         stopped={"at": self.AT, "by": "cli"},
                         stoppedEverywhere={"at": self.AT, "by": "telegram"})
        like["config"]["enabled"] = False
        return like

    def test_a_quiet_factory_has_none(self):
        self.assertEqual(asks.standing(self.like()), [])
        self.assertEqual(asks.standing(self.like(stopped=None, stoppedEverywhere=None)), [])

    def test_all_of_them_in_order_with_their_keys(self):
        found = asks.standing(self.full())
        self.assertEqual([(a["kind"], a["key"], a["item"]) for a in found], [
            ("off", "off", None), ("stopped", "stopped", None),
            ("stopped-everywhere", "stopped-everywhere", None),
            ("hold-overage", "hold:overage:2026-12-14T15:00:00Z", None),
            ("commit", f"commit:{self.AT}", None), ("merge", f"merge:{self.AT}", None),
            ("main-behind", "main-behind", None), ("not-now", "not-now:build", None),
            ("not-now", "not-now:verify", None), ("parked", f"parked:BL-002:{self.AT}", "BL-002"),
            ("parked-other", f"parked:BL-003:{self.AT}", "BL-003")])
        self.assertEqual({a["key"]: a["text"] for a in found}["not-now:build"],
                         "Nothing is being built for now: no answer. It starts again by itself "
                         "once that is gone.")
        self.assertTrue(found[-2]["text"].startswith("BL-002 Export has stopped: building it"))
        self.assertTrue(found[-1]["text"].startswith("BL-003 has stopped: it was closed."))
        for alert in found:
            self.assertEqual(set(alert), {"kind", "key", "text", "item"})

    def test_a_shorter_limit_reaches_every_text(self):
        like = self.full()
        like["state"]["commitFailed"]["reason"] = "word " * 200
        said = {a["key"]: a["text"] for a in asks.standing(like, 200)}
        self.assertTrue(all(len(text) <= 200 for text in said.values()))
        self.assertTrue(said[f"commit:{self.AT}"].endswith("until a commit works."))

    def test_a_stop_for_every_factory_is_said_once(self):
        both = {"at": self.AT, "by": "telegram"}
        found = asks.standing(self.like(stopped=dict(both, everywhere=True),
                                        stoppedEverywhere=both))
        self.assertEqual([a["kind"] for a in found], ["stopped-everywhere"])

    def test_main_behind_is_no_fault_while_nothing_brings_it_up(self):
        like = self.like(state={"mainBehind": {"by": 2, "reason": "r"}})
        self.assertEqual([a["kind"] for a in asks.standing(like)], ["main-behind"])
        like["config"]["git"]["sync"] = "off"
        self.assertEqual(asks.standing(like), [])

    def test_an_older_commit_record_is_keyed_by_its_last_time(self):
        found = asks.standing(self.like(state={"commitFailed": {"at": "T1", "reason": "x"}}))
        self.assertEqual(found[0]["key"], "commit:T1")
        self.assertEqual(asks.standing(self.like(state={"mergeError": {"reason": "x"}}))[0]["key"],
                         "merge")

    def test_records_of_wrong_shapes_raise_nothing(self):
        for value in WRONG:
            state = dict.fromkeys(("hold", "commitFailed", "mergeError", "mainBehind", "notNow"),
                                  value)
            inner = {"hold": {"kind": value, "model": value, "item": value, "stage": value},
                     "commitFailed": {"reason": value, "since": value},
                     "mergeError": {"reason": value, "since": value},
                     "mainBehind": {"by": value, "reason": value}, "notNow": {"build": value}}
            for like in (value, self.like(state=value), self.like(state=state),
                         self.like(state=inner), self.like(board=value),
                         self.like(board={"parked": value}), {"config": value},
                         self.like(board={"parked": [{"id": value, "name": value,
                                                "parkedReason": value}]}),
                         self.like(stopped=value, stoppedEverywhere=value),
                         self.like(stopped={"by": value})):
                with self.subTest(like=repr(like)[-90:]):
                    for alert in asks.standing(like):
                        self.assertTrue(core.is_plain_line(alert["text"], asks.ALERT_MAX))


DRAWING = {
    "headline": "Password reset: one new screen",
    "changes": "Somebody who forgot a password can ask for a new one.",
    "why": "One field is all it needs.",
    "considered": "A box on top of the sign-in page: it hides the error text.",
    "screens": [{
        "name": "Reset password", "state": "new", "reach": "The link under the sign-in form.",
        "file": "src/app.py",
        "areas": [{"place": "main", "parts": [
            {"kind": "heading", "label": "Reset your password", "new": True},
            {"kind": "field", "label": "Email", "new": True},
            {"kind": "button", "label": "Send link", "new": True, "beside": True,
             "does": "Sends the email and says so."}]}],
        "states": [{"when": "No account", "shows": "The same message, so nobody learns more."}]}]}
WIREFRAME = dict(DRAWING, at="2026-12-25T10:00:00Z", run="r-wireframe", round=1)


class DrawingCardTest(unittest.TestCase):
    def item(self, **over):
        return {"id": "BL-012", "name": "Reset a password",
                "factory": {"stage": "decide", "wireframe": dict(WIREFRAME, **over)}}

    def test_a_row_without_a_drawing_has_no_card(self):
        for item in (None, {}, {"factory": None}, {"factory": {"stage": "decide"}},
                     {"factory": {"wireframe": []}}):
            self.assertIsNone(asks.drawing_card(item, "waits"))

    def test_the_card_of_a_drawing_that_waits(self):
        card = asks.drawing_card(self.item(), "waits")
        self.assertEqual(card["headline"], DRAWING["headline"])
        self.assertEqual((card["note"], card["approve"]),
                         ("", "The build starts from this drawing."))
        [screen] = card["screens"]
        self.assertEqual((screen["title"], screen["tag"]), ("Reset password", "New screen"))
        self.assertEqual(screen["reach"], "How to get there: The link under the sign-in form.")
        [area] = screen["areas"]
        self.assertEqual((area["place"], area["title"]), ("main", ""))    # the only one
        # `beside` puts a part on the row of the one before it.
        self.assertEqual([[p["label"] for p in row] for row in area["rows"]],
                         [["Reset your password"], ["Email", "Send link"]])
        self.assertEqual(screen["actions"], ["Send link: Sends the email and says so."])
        self.assertEqual(screen["cases"],
                         ["No account: The same message, so nobody learns more."])
        self.assertEqual(screen["file"], "src/app.py")

    def test_only_a_changed_screen_marks_its_new_parts(self):
        """On a new screen every part is new and the tag says so, so a mark on
        each would be noise, whatever the record holds."""
        parts = [{"kind": "text", "label": "a", "new": True},
                 {"kind": "text", "label": "b", "new": False}]
        for state, tag, marks, rows in (
                ("new", "New screen", [False, False], ["a", "b"]),
                ("changed", "Changed screen", [True, False], ["a  NEW", "b"])):
            with self.subTest(state=state):
                card = asks.drawing_card(self.item(screens=[dict(
                    DRAWING["screens"][0], state=state,
                    areas=[{"place": "main", "parts": parts}])]), "waits")
                [screen] = card["screens"]
                self.assertEqual(screen["tag"], tag)
                self.assertEqual([row[0]["new"] for row in screen["areas"][0]["rows"]], marks)
                self.assertEqual([text for kind, text in asks.drawing_lines(card)
                                  if kind == "row"], rows)

    def test_what_was_written_after_the_approval_is_not_on_the_card(self):
        plain = asks.drawing_card(self.item(), "approved")
        noted = asks.drawing_card(self.item(later=[{"at": "t", "text": "No heading."}]),
                                  "approved")
        self.assertEqual(noted, plain)

    def test_the_first_part_of_an_area_starts_a_row_whatever_it_says(self):
        part = {"kind": "text", "label": "x", "new": False, "beside": True}
        screen = dict(DRAWING["screens"][0], areas=[{"place": "main", "parts": [part, part]}])
        card = asks.drawing_card(self.item(screens=[screen]), "waits")
        self.assertEqual([len(row) for row in card["screens"][0]["areas"][0]["rows"]], [2])

    def test_areas_come_in_one_order_whatever_the_run_wrote(self):
        part = {"kind": "text", "label": "x", "new": False}
        areas = [{"place": p, "parts": [part]} for p in reversed(core.AREA_PLACES)]
        card = asks.drawing_card(self.item(screens=[dict(DRAWING["screens"][0], areas=areas)]),
                                 "waits")
        self.assertEqual([a["place"] for a in card["screens"][0]["areas"]],
                         list(core.AREA_PLACES))
        self.assertEqual(card["screens"][0]["areas"][-1]["title"], "Opens on top")

    def test_a_main_part_that_stands_alone_has_no_label(self):
        """The label tells areas apart, so one area needs none. An area at
        another place keeps its name: the place says something by itself."""
        part = {"kind": "text", "label": "x", "new": False}
        for places, titles in ((("main",), [""]), (("main", "main"), [""]),
                               (("over",), ["Opens on top"]),
                               (("top", "main"), ["Top", "Main part"])):
            with self.subTest(places=places):
                areas = [{"place": place, "parts": [part]} for place in places]
                # An area nothing is drawn of does not count as a second one.
                areas.append({"place": "bottom", "parts": [{"kind": "odd", "label": "y"}]})
                card = asks.drawing_card(self.item(screens=[
                    dict(DRAWING["screens"][0], areas=areas)]), "waits")
                self.assertEqual([a["title"] for a in card["screens"][0]["areas"]], titles)
                self.assertEqual([text for kind, text in asks.drawing_lines(card)
                                  if kind == "area"], [t for t in titles if t])

    def test_what_stands_where_the_buttons_would(self):
        for state, words in (("open", "Answer the questions on this item first"),
                             ("review", "Settle the suggestion on this item first"),
                             ("approved", "You approved this drawing"),
                             ("elsewhere", "Nobody approved this drawing")):
            with self.subTest(state=state):
                card = asks.drawing_card(self.item(), state)
                self.assertTrue(card["note"].startswith(words), card["note"])
                self.assertEqual(card["approve"], "")
        self.assertEqual(asks.drawing_card(self.item(), "elsewhere")["note"],
                         "Nobody approved this drawing, and nothing is asked of you about it now.")

    def test_what_the_card_says_of_a_mock_page(self):
        again = " You can ask for one again."
        for mock, can_ask, words, ask, open_ in (
                ("", False, "", False, False), ("", True, "", False, False),
                ("odd", True, "", False, False), (["ready"], True, "", False, False),
                ("offer", True, asks.MOCK_TEXTS["offer"], True, False),
                ("ready", False, asks.MOCK_TEXTS["ready"], False, True),
                ("ready", True, asks.MOCK_TEXTS["ready"], False, True),
                ("failed", True, asks.MOCK_TEXTS["failed"] + again, True, False),
                ("failed", False, asks.MOCK_TEXTS["failed"], False, False),
                ("gone", True, asks.MOCK_TEXTS["gone"] + again, True, False),
                ("gone", False, asks.MOCK_TEXTS["gone"], False, False)):
            with self.subTest(mock=mock, can_ask=can_ask):
                card = asks.drawing_card(self.item(), "waits", mock, can_ask)
                self.assertEqual((card["mock"], card["mockAsk"], card["mockOpen"]),
                                 (words, ask, open_))
                said = [text for kind, text in asks.drawing_lines(card) if kind == "mock"]
                self.assertEqual(said, [t for t in (words, "Open it in the Decisions tab."
                                                    if open_ else "") if t])
        waiting = asks.drawing_card(self.item(), "mock")
        self.assertEqual((waiting["note"], waiting["approve"], waiting["mock"]),
                         ("You asked for a mock page of this drawing. The drawing comes back to "
                          "you when it is made, or when it could not be made.", "", ""))

    def test_a_page_nobody_makes_is_said_with_the_way_back(self):
        paused = asks.drawing_card(self.item(), "mock", "paused")
        self.assertEqual((paused["note"], paused["mock"], paused["mockAsk"]), (
            "BL-012 waits for a mock page, but drawings are switched off (stages.wireframe.mode); "
            "switch them on, or go back to its drawing: factory set-stage <path> BL-012 decide",
            "", False))
        self.assertNotIn("switched off", asks.drawing_card(self.item(), "waits", "paused")["note"])

    def test_a_page_nobody_makes_while_the_factory_does_not_run(self):
        idle = asks.drawing_card(self.item(), "mock", "idle")
        self.assertEqual((idle["note"], idle["mock"], idle["mockAsk"], idle["approve"]), (
            "You asked for a mock page of this drawing. The factory is not running now, so nobody "
            "is making it. To have the drawing back without one: factory set-stage <path> BL-012 "
            "decide", "", False, ""))
        self.assertNotIn("not running", asks.drawing_card(self.item(), "waits", "idle")["note"])
        self.assertIn("factory set-stage <path> 'BL-1; rm x' decide", asks.drawing_card(
            dict(self.item(), id="BL-1; rm x"), "mock", "idle")["note"])

    def test_about_a_week_is_how_long_a_page_is_kept(self):
        import factory
        self.assertEqual(factory.RUN_DIR_DAYS, 7)
        self.assertIn("about a week", asks.MOCK_TEXTS["gone"])

    def test_the_sentence_of_the_route_offers_nothing(self):
        """It is shown for any item, also where none can be asked for."""
        self.assertEqual(asks.MOCK_NOT_SERVED, "This mock page cannot be shown. It is gone, or it "
                                               "was made on another computer.")

    def test_no_sentence_about_a_mock_page_holds_a_factory_word(self):
        for text in (*asks.MOCK_TEXTS.values(), asks.MOCK_AGAIN, asks.MOCK_OPEN,
                     asks.MOCK_NOT_SERVED, *asks.MOCK_NEWS.values(),
                     *asks.MOCK_NEWS_SHORT.values(), asks.DRAWING_NOTES["mock"],
                     asks.MOCK_IDLE.replace("factory set-stage", "")):
            self.assertEqual(factory_words(text), [], text)

    def test_the_notes_are_shown_newest_last(self):
        card = asks.drawing_card(self.item(round=3, asked=[
            {"at": "t", "text": "Bigger button.", "via": "tab"},
            {"at": "t", "text": "No heading.", "via": "cli"}]), "waits")
        self.assertEqual((card["askedHead"], card["asked"]),
                         ("What you asked for", ["Bigger button.", "No heading."]))

    def test_a_damaged_row_raises_nothing_and_keeps_what_it_can(self):
        for screens in (None, "x", [None], [{}], [{"areas": None}], [{"areas": [None, {}]}],
                        [{"name": 5, "areas": [{"place": [], "parts": [None, {"kind": {}}]}]}],
                        [{"name": "A", "states": [None, {"when": 1}], "areas": [
                            {"place": "main", "parts": [{"kind": "x", "label": "a"}]}]}]):
            with self.subTest(screens=screens):
                card = asks.drawing_card(self.item(screens=screens, asked=5, round="x"), "waits")
                json.dumps(card)
                asks.drawing_lines(card)
        for odd in (None, 5, [], "x", {"screens": 5}, {"screens": [{"areas": [{"rows": [5]}]}]}):
            asks.drawing_lines(odd)

    def test_no_control_or_format_character_reaches_the_card_or_a_line(self):
        bad = "a\x1b[2Jb\nc\u2028d\u202ee"
        screen = {"name": bad, "state": "changed", "reach": bad, "file": bad,
                  "areas": [{"place": "main", "parts": [
                      {"kind": "button", "label": bad, "new": True, "does": bad}]}],
                  "states": [{"when": bad, "shows": bad}]}
        card = asks.drawing_card(self.item(
            headline=bad, changes=bad, why=bad, considered=bad, screens=[screen],
            asked=[{"at": "t", "text": bad, "via": "tab"}]), "waits")

        def texts(value):
            if isinstance(value, str):
                yield value
            elif isinstance(value, (dict, list)):
                for sub in (value.values() if isinstance(value, dict) else value):
                    yield from texts(sub)

        found = list(texts(card)) + list(texts(asks.drawing_lines(card)))
        [shown] = card["screens"]
        # Every hostile text is on the card, so none passes by being left out.
        self.assertTrue(shown["actions"] and shown["cases"] and shown["file"] and shown["reach"])
        self.assertTrue(card["why"] and card["considered"] and card["asked"])
        for text in found:
            self.assertEqual([c for c in text if unicodedata.category(c)
                              in ("Cc", "Cf", "Zl", "Zp", "Cs")], [], ascii(text))

    def test_what_happens_follows_the_parts_as_they_are_drawn(self):
        def part(label, kind="button"):
            return {"kind": kind, "label": label, "new": False, "does": f"Does {label}."}

        screen = dict(DRAWING["screens"][0], areas=[
            {"place": "bottom", "parts": [part("Last")]},
            {"place": "nowhere", "parts": [part("Unplaced")]},
            {"place": "top", "parts": [part("First"), part("Odd", "x"), part("Second")]}])
        [shown] = asks.drawing_card(self.item(screens=[screen]), "waits")["screens"]
        self.assertEqual(shown["actions"], ["First: Does First.", "Second: Does Second.",
                                            "Last: Does Last."])

    def test_a_text_a_reader_cannot_see_counts_as_empty(self):
        blank = "\u3164 ..."
        screen = {"name": blank, "state": "new", "reach": blank, "file": blank,
                  "areas": [{"place": "main", "parts": [
                      {"kind": "text", "label": blank, "new": False, "does": "Opens."},
                      {"kind": "text", "label": "Seen", "new": False, "does": blank}]}],
                  "states": [{"when": blank, "shows": "x"}, {"when": "x", "shows": blank}]}
        card = asks.drawing_card(self.item(
            headline=blank, changes=blank, why=blank, considered=blank, screens=[screen],
            asked=[{"at": "t", "text": blank, "via": "tab"}]), "waits")
        self.assertEqual(card["headline"], "A drawing for this item")
        self.assertEqual([card[k] for k in ("changes", "why", "whyHead", "considered",
                                            "consideredHead", "asked", "askedHead")],
                         ["", "", "", "", "", [], ""])
        [shown] = card["screens"]
        self.assertEqual([shown[k] for k in ("title", "reach", "file", "actions", "cases")],
                         ["A screen", "", "", [], []])
        self.assertEqual([[p["label"] for p in row] for row in shown["areas"][0]["rows"]],
                         [["Seen"]])

    def test_the_lines(self):
        lines = asks.drawing_lines(asks.drawing_card(self.item(), "waits"))
        self.assertEqual(lines, [
            ["head", DRAWING["headline"]],
            ["says", DRAWING["changes"]],
            ["screen", "1. Reset password (New screen)"],
            ["reach", "How to get there: The link under the sign-in form."],
            ["row", "Reset your password"],
            ["row", "Email [________]   [ Send link ]"],
            ["sub", "What happens"],
            ["item", "Send link: Sends the email and says so."],
            ["sub", "When it is empty or something goes wrong"],
            ["item", "No account: The same message, so nobody learns more."],
            ["sub", "Why it looks like this"], ["says", DRAWING["why"]],
            ["sub", "What else was considered"], ["says", DRAWING["considered"]],
            ["detail", "Reset password: src/app.py"],
            ["approve", "If you approve it: The build starts from this drawing."]])

    def test_every_kind_of_part_has_a_form(self):
        self.assertEqual(set(asks.PART_FORMS), set(core.PART_KINDS))
        self.assertEqual([place for place, _ in asks.AREA_TITLES], list(core.AREA_PLACES))

    def test_no_ready_made_sentence_holds_a_factory_word(self):
        for text in [title for _, title in asks.AREA_TITLES] + list(asks.DRAWING_NOTES.values()) \
                + list(asks.DRAWING_HEADS.values()) + list(asks.SCREEN_TAGS.values()) \
                + [asks.DRAWING_APPROVE]:
            self.assertEqual(factory_words(text), [], text)

    def test_the_everyday_word_screen_is_let_through_and_the_stages_forms_are_not(self):
        self.assertEqual(factory_words("The settings screen is new."), [])
        self.assertEqual(factory_words("It was screened."), ["screened"])
        self.assertEqual(factory_words("The screen run dropped it."), ["screen run"])


if __name__ == "__main__":
    unittest.main()
