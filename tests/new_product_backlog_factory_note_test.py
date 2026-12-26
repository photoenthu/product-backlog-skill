"""The weekly note (factory_note.py): what counts as one trouble that keeps
happening, the note's file and its job, what the operator does with a
suggestion, and what is shown. No model, no network, no real folder."""
import copy
import json
import os
import re
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

os.environ["BACKLOG_FACTORY_NO_REAL_RUNS"] = "1"        # before the factory is imported

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "skills" / "new-product-backlog" / "scripts"))

import core  # noqa: E402
import factory_asks as asks  # noqa: E402
import factory_merge as merge  # noqa: E402
import factory_note as note  # noqa: E402
import factory_store as store  # noqa: E402


def local(year, month, day, hour=0, minute=0):
    """A moment on this computer's clock."""
    return datetime(year, month, day, hour, minute).astimezone()


NOW = local(2026, 12, 28, 9)            # a Monday
FENCE = "must not contain a code fence (```)"


def config(**stages):
    cfg = copy.deepcopy(store.DEFAULT_CONFIG)
    for name, mode in stages.items():
        cfg["stages"][name]["mode"] = mode
    return cfg


def event(type_, days=1.0, **fields):
    """An event `days` before NOW."""
    return dict({"ts": store.iso(NOW - timedelta(days=days)), "type": type_}, **fields)


def row(item="BL-001", status="pending", factory=None, **fields):
    found = {"id": item, "name": f"Item {item}", "description": "", "status": status,
             "createdAt": "2026-12-01T00:00:00Z", "updatedAt": "2026-12-01T00:00:00Z"}
    if factory is not None:
        found["factory"] = factory
    return dict(found, **fields)


def signs(found, cfg=None, items=(), acts=None, days=7, now=NOW):
    return note.signs(found, cfg or config(), {"items": list(items)}, acts or {},
                      now - timedelta(days=days), now)


def kinds(found, **more):
    return [(s["kind"], s["cause"], s["count"]) for s in signs(found, **more)]


class ComparableTest(unittest.TestCase):
    def test_the_same_trouble_is_one_cause_whatever_it_names(self):
        for one, other in (
                (f"entries[7].question: {FENCE}; entries[7].why: {FENCE}",
                 f"acceptance[4].criterion: {FENCE}"),
                ("claude exited 143: claude printed no result",
                 "claude exited 1: claude printed no result"),
                ("BL-012: unknown item 'BL-900'", "BL-7: unknown item 'BL-3'"),
                ("could not read /private/tmp/work/a/b.json", "could not read /srv/x.json"),
                ("the branch is at 1a2b3c4d5e", "the branch is at 99ffee0011aa"),
                ("ran over its 900 seconds", "ran over its 1,800 seconds")):
            with self.subTest(one=one):
                self.assertEqual(note.comparable(one), note.comparable(other))

    def test_another_trouble_is_another_cause(self):
        said = [note.comparable(text) for text in (
            FENCE, "must be a string", "claude printed no result", "the run ran out of time")]
        self.assertEqual(len(set(said)), 4)

    def test_whatever_it_is_given_it_answers_with_one_bounded_line(self):
        for odd in (None, 5, "", "\x1b[2J", "```", "x" * 9000, ["a"], "a\nb\u2028c"):
            said = note.comparable(odd)
            self.assertTrue(0 < len(said) <= note.CAUSE_MAX, odd)
            self.assertNotIn("\n", said)
        self.assertEqual(note.comparable("7: 5"), "unknown")

    def test_the_key_is_stable(self):
        # Pinned: a key that changed would raise every sign the operator dismissed.
        self.assertEqual(note.sign_key("unseen", "part of the change"), "unseen-62960ae9bc4bf885")
        self.assertNotEqual(note.sign_key("a", "b"), note.sign_key("a", "c"))


class SignTest(unittest.TestCase):
    def test_once_is_no_sign_and_twice_is(self):
        one = event("reviewed", 2, item="BL-001", verdict="pass", withheld=1)
        self.assertEqual(kinds([one]), [])
        self.assertEqual(kinds([one, event("reviewed", 1, item="BL-002", withheld=3)]),
                         [("unseen", "part of the change", 2)])
        self.assertEqual(kinds([one, event("reviewed", 1, item="BL-002", withheld=0),
                                event("reviewed", 1, item="BL-002")]), [])

    def test_a_failure_is_one_sign_across_steps_and_carries_what_it_cost(self):
        found = []
        for days, stage, error, cost in (
                (3, "questions", f"entries[7].question: {FENCE}", 0.66),
                (2, "review", f"acceptance[4].criterion: {FENCE}", 1.35)):
            found += [event("run-finished", days, item="BL-013", stage=stage, costUsd=cost,
                            outcome="invalid-result", error=error),
                      event("stage-failed", days, item="BL-013", stage=stage, attempts=1,
                            error=error)]
        [sign] = signs(found)
        self.assertEqual((sign["kind"], sign["count"], sign["items"], sign["costUsd"]),
                         ("failed", 2, ["BL-013"], 2.01))
        self.assertEqual(sign["texts"], [f"acceptance[4].criterion: {FENCE}",
                                         f"entries[7].question: {FENCE}"])

    def test_the_last_failed_attempt_is_the_parked_events(self):
        def parked(days, reason, **more):
            return event("item-parked", days, item="BL-001", stage="build", reason=reason, **more)
        self.assertEqual(kinds([event("stage-failed", 3, item="BL-001", stage="build",
                                      error="the tree equals the base"),
                                parked(2, "build failed 2 times: the tree equals the base")]),
                         [("failed", "the tree equals the base", 2)])
        self.assertEqual(kinds([parked(3, "kept failing"), parked(2, "kept failing again")]),
                         [("parked", "build", 2)])

    def test_a_run_that_was_stopped_or_held_is_no_failure(self):
        for outcome in ("ok", "stopped", "interrupted", "held"):
            job = event("run-finished", item=None, stage="prioritize", outcome=outcome)
            self.assertEqual(kinds([job, job]), [], outcome)
        failed = dict(event("run-finished", stage="prioritize", outcome="failed",
                            error="no result", costUsd=0.2))
        self.assertEqual(kinds([failed, failed]), [("failed", "no result", 2)])
        for own in (dict(failed, stage="probe"), dict(failed, stage="note"),
                    dict(failed, by="doctor")):
            self.assertEqual(kinds([own, own]), [])

    def test_the_cost_is_the_run_before_the_failure_only(self):
        found = [event("run-finished", 3, item="BL-001", stage="build", outcome="ok", costUsd=9.0),
                 event("stage-failed", 3, item="BL-001", stage="build", error="next raised"),
                 event("stage-failed", 2, item="BL-001", stage="build", error="next raised")]
        self.assertEqual([s["costUsd"] for s in signs(found)], [None])

    def test_a_change_that_went_back_is_counted_by_where_it_came_from(self):
        def back(days, origin, failed=None):
            checked = [event("verified", days, item="BL-001", passed=False, failed=failed)]
            return (checked if failed else []) + [
                event("sent-back-to-build", days, item="BL-001", **{"from": origin})]
        self.assertEqual(sorted(kinds([*back(5, "verify", "lint"), *back(4, "verify", "lint"),
                                       *back(3, "verify", "tests"), *back(2, "review"),
                                       *back(1, "review"), *back(1, "merge")])),
                         [("sent-back", "review", 2), ("sent-back", "verify:lint", 2)])
        self.assertEqual(kinds([event("build-blocked", 1, item="BL-001"),
                                event("build-blocked", 2, item="BL-002")]),
                         [("sent-back", "blocked", 2)])

    def test_the_operators_disagreements(self):
        def twice(type_, **fields):
            return [event(type_, 2, item="BL-001", **fields),
                    event(type_, 1, item="BL-002", **fields)]
        cases = (
            ("card", twice("review-settled", action="send-back")),
            ("answer", twice("decision-settled", by="operator", decision="Q1", matched=False)),
            ("assumption", twice("decision-settled", by="operator", decision="Q1", disputed=True,
                                 matched=False)),
            ("finished", twice("pr-sent-back")),
            ("drawing", twice("wireframe-change-asked")))
        for cause, found in cases:
            self.assertEqual(kinds(found), [("disagreed", cause, 2)], cause)
        for found in (twice("review-settled", action="accept"),
                      twice("review-settled", action="send-back", outOfDate=True),
                      twice("decision-settled", by="operator", decision="Q1", matched=True),
                      twice("decision-settled", by="deadline", decision="Q1", matched=False)):
            self.assertEqual(kinds(found), [])

    def test_an_answer_changed_twice_is_one_disagreement(self):
        again = event("decision-settled", 1, item="BL-001", by="operator", decision="Q1",
                      matched=False)
        self.assertEqual(kinds([again, again]), [])
        self.assertEqual(kinds([again, dict(again, decision="Q2")]),
                         [("disagreed", "answer", 2)])

    def test_why_pull_requests_came_to_the_operator(self):
        why = ["mode", "class", "size", "escalated"]
        found = [event("reviewed", 3, item="BL-001", why=why),
                 event("pr-updated", 2, item="BL-001", who="operator", why=why),
                 event("reviewed", 2, item="BL-002", why=why),
                 event("pr-updated", 1, item="BL-003", who="factory", why=why)]
        # Merging by itself is off: only what is no rule of the settings counts.
        self.assertEqual(kinds(found), [("yours", "escalated", 2)])
        self.assertEqual(sorted(kinds(found, cfg=config(merge="on"))),
                         [("yours", "class", 2), ("yours", "escalated", 2), ("yours", "size", 2)])

    def test_the_words_for_a_reason_cover_all_of_them(self):
        self.assertEqual(set(asks.YOURS), set(core.PR_REASONS) - {"mode"})
        self.assertLessEqual(set(note.RULES), set(core.PR_REASONS))

    def test_only_the_period_counts(self):
        def seen(days):
            return event("reviewed", days, item="BL-001", withheld=1)
        self.assertEqual(kinds([seen(1), seen(8)]), [])
        self.assertEqual(kinds([seen(1), seen(8)], days=9), [("unseen", "part of the change", 2)])

    def test_what_cannot_be_read_costs_only_itself(self):
        good = event("reviewed", 1, item="BL-001", withheld=1)
        bad = [None, 5, [], {}, {"ts": 5, "type": "reviewed"}, {"ts": "x", "type": "reviewed"},
               {"ts": good["ts"]}, dict(good, item=7, withheld=None),
               event("stage-failed", item=[], error={}), event("reviewed", why="size"),
               event("run-finished", item="BL-001", costUsd=True, outcome=[1]),
               event("pr-merged", item=None), event("item-parked", reason=5)]
        self.assertEqual([k for k in kinds([*bad, good, good, *bad]) if k[0] == "unseen"],
                         [("unseen", "part of the change", 2)])
        self.assertEqual(kinds([]), [])

    def test_the_most_frequent_comes_first_and_no_more_than_the_run_can_read(self):
        found = [event("stage-failed", 1, item="BL-001", stage="build", error="trouble " + c)
                 for c in "abcdefghijklmnopqrstuvwxy" for _ in range(3 if c == "k" else 2)]
        said = kinds(found)
        self.assertEqual((said[0], len(said)), (("failed", "trouble k", 3), note.SIGNS_MAX))

    def test_a_recorded_text_loses_the_folders_of_this_computer(self):
        found = [event("stage-failed", d, item="BL-001", stage="build",
                       error="could not read /private/tmp/somebody/secret/file.json")
                 for d in (1, 2)]
        self.assertNotIn("somebody", json.dumps(signs(found)))


class RealRecordTest(unittest.TestCase):
    """The shapes of a real project's events: the two troubles the design names
    are found, with what they cost."""

    def test_the_two_troubles_that_cost_the_most_are_found(self):
        found = [
            {"ts": "2026-12-23T21:27:45Z", "type": "reviewed", "run": "r-1", "verdict": "pass",
             "blockers": 0, "withheld": 1, "escalated": True, "item": "BL-003"},
            {"ts": "2026-12-24T20:31:35Z", "type": "reviewed", "run": "r-2", "verdict": "pass",
             "blockers": 0, "withheld": 2, "item": "BL-034"},
            {"ts": "2026-12-25T17:44:04Z", "type": "run-finished", "stage": "questions",
             "item": "BL-013", "outcome": "invalid-result", "costUsd": 0.6578492,
             "error": f"entries[7].question: {FENCE}; entries[7].why: {FENCE}"},
            {"ts": "2026-12-25T17:44:04Z", "type": "stage-failed", "item": "BL-013",
             "stage": "questions", "attempts": 1,
             "error": f"entries[7].question: {FENCE}; entries[7].why: {FENCE}"},
            {"ts": "2026-12-25T19:07:24Z", "type": "run-finished", "stage": "review",
             "item": "BL-013", "outcome": "invalid-result", "costUsd": 1.3529346,
             "error": f"acceptance[4].criterion: {FENCE}"},
            {"ts": "2026-12-25T19:07:24Z", "type": "stage-failed", "item": "BL-013",
             "stage": "review", "attempts": 1, "error": f"acceptance[4].criterion: {FENCE}"},
            {"ts": "2026-12-25T19:18:00Z", "type": "reviewed", "run": "r-3", "verdict": "pass",
             "blockers": 0, "withheld": 1, "item": "BL-013"}]
        said = [(s["kind"], s["count"], s["items"], s["costUsd"]) for s in signs(found)]
        self.assertEqual(said, [("unseen", 3, ["BL-003", "BL-034", "BL-013"], None),
                                ("failed", 2, ["BL-013"], 2.0108)])


class ChanceTest(unittest.TestCase):
    def merged(self, n, classes=("docs",), why=("mode", "class"), by="operator", first=0):
        """`n` pull requests of one kind, one a day, the newest today."""
        found = []
        for at in range(n):
            item, days = f"BL-{first + at + 1:03d}", n - at - 0.5
            found += [event("reviewed", days + 0.2, item=item, verdict="pass", why=list(why),
                            classes=list(classes)),
                      event("pr-merged", days, item=item, number=at, by=by)]
        return found

    def test_ten_in_a_row_merged_as_they_were(self):
        self.assertEqual(kinds(self.merged(9)), [])
        [sign] = signs(self.merged(10))             # older than the period, but for the last
        self.assertEqual((sign["kind"], sign["cause"], sign["count"], len(sign["items"])),
                         ("chance", "docs", 10, 10))

    def test_anything_that_was_not_so_smooth_ends_the_row(self):
        for type_ in ("pr-sent-back", "sent-back-to-build"):
            found = self.merged(12)
            found.append(event(type_, 4.4, item="BL-008"))      # merged a tenth of a day before
            self.assertNotIn("chance", [k[0] for k in kinds(found)], type_)
        self.assertEqual(kinds(self.merged(9) + self.merged(1, by="factory", first=20)), [])

    def test_one_that_came_for_a_reason_of_its_own_says_nothing_either_way(self):
        odd = self.merged(1, why=("mode", "escalated"), first=30)
        self.assertEqual(kinds(self.merged(9) + odd), [])
        self.assertEqual(kinds(self.merged(10) + odd), [("chance", "docs", 10)])
        # The reasons are the latest: a check that failed on GitHub later.
        late = self.merged(10) + [event("pr-updated", 0.6, item="BL-010", who="operator",
                                        why=["mode", "class", "checks-failed"])]
        self.assertEqual(kinds(late), [])

    def test_a_mixed_or_unnamed_kind_is_no_chance(self):
        for classes in (("docs", "code"), (), (merge.UNCLASSED,)):
            self.assertEqual(kinds(self.merged(12, classes=classes)), [], classes)

    def test_not_when_the_settings_already_let_the_factory_merge_it(self):
        cfg = config(merge="on")
        cfg["merge"]["auto"] = ["docs"]
        self.assertNotIn("chance", [k[0] for k in kinds(self.merged(10), cfg=cfg)])
        cfg["merge"]["auto"] = ["tests"]
        self.assertIn(("chance", "docs", 10), kinds(self.merged(10), cfg=cfg))

    def test_a_row_with_nothing_new_in_it_is_not_said_again(self):
        later = NOW + timedelta(days=8)
        self.assertEqual(kinds(self.merged(10), now=later), [])


class QuietTest(unittest.TestCase):
    """What the operator did with a sign keeps it away, for a while."""
    KEY = note.sign_key("unseen", "part of the change")

    def seen(self, *days):
        return [event("reviewed", d, item="BL-001", withheld=1) for d in days]

    def counts(self, found, act, items=(), now=NOW):
        return [s["count"] for s in signs(found, acts={self.KEY: act}, items=items, now=now)]

    def test_a_dismissed_sign_comes_back_at_twice_as_many(self):
        act = {"act": "dismissed", "at": "2026-12-21T07:00:00Z", "count": 3}
        self.assertEqual(self.counts(self.seen(1, 2, 3, 4, 5), act), [])
        self.assertEqual(self.counts(self.seen(1, 2, 3, 4, 5, 6), act), [6])

    def added(self, **more):
        return dict({"act": "added", "at": "2026-12-21T07:00:00Z", "count": 2, "item": "BL-040",
                     "createdAt": "2026-12-21T07:00:00Z"}, **more)

    def item(self, status, **more):
        return row("BL-040", status, createdAt="2026-12-21T07:00:00Z", **more)

    def test_an_added_sign_is_quiet_while_its_item_is_open(self):
        found = self.seen(1, 2, 3, 4, 5, 6)
        for status in ("new", "pending"):
            self.assertEqual(self.counts(found, self.added(), [self.item(status)]), [])

    def test_after_it_ships_only_later_days_count(self):
        shipped = event("closed", 3, item="BL-040", status="shipped")
        item = self.item("shipped", updatedAt=store.iso(NOW - timedelta(days=0.5)))
        found = self.seen(6, 5, 4, 3.1, 2.9)            # the last two on the day it shipped
        self.assertEqual(self.counts([*found, shipped], self.added(), [item]), [])
        self.assertEqual(self.counts([*found, *self.seen(1)] + [shipped], self.added(), [item]),
                         [])
        self.assertEqual(self.counts([*found, *self.seen(2, 1)] + [shipped], self.added(), [item]),
                         [2])
        # Marked shipped by hand, with no event: the row's last change.
        self.assertEqual(self.counts([*found, *self.seen(2, 1)], self.added(), [item]), [])

    def test_a_discarded_item_is_as_a_dismissal(self):
        self.assertEqual(self.counts(self.seen(1, 2, 3), self.added(), [self.item("discarded")]),
                         [])
        self.assertEqual(self.counts(self.seen(1, 2, 3, 4), self.added(),
                                     [self.item("discarded")]), [4])

    def test_an_act_whose_item_was_never_saved_or_is_gone_means_nothing(self):
        found = self.seen(1, 2)
        self.assertEqual(self.counts(found, self.added()), [2])
        other = dict(self.item("pending"), createdAt="2026-12-22T00:00:00Z")   # the id used again
        self.assertEqual(self.counts(found, self.added(), [other]), [2])

    def test_a_damaged_act_means_nothing(self):
        for odd in (None, 5, [], {}, {"act": "later"}):
            counted = self.counts(self.seen(1, 2), odd)
            self.assertIn(counted, ([2], []), odd)


class FiguresTest(unittest.TestCase):
    def test_what_became_of_the_work(self):
        found = [event("pr-merged", 1, item="BL-001", by="operator"),
                 event("pr-merged", 1, item="BL-002", by="factory"),
                 event("pr-merged", 9, item="BL-003", by="operator"),
                 event("sent-back-to-build", 2, item="BL-001", **{"from": "verify"}),
                 event("pr-sent-back", 2, item="BL-001"),
                 event("item-parked", 1, item="BL-004", stage="review", reason="kept coming back"),
                 event("stage-failed", 1, item="BL-005", stage="build", error="x"),
                 event("run-finished", 1, item="BL-005", stage="build", outcome="ok", costUsd=2.0),
                 event("run-finished", 1, item="BL-005", stage="review", outcome="ok",
                       costUsd=0.5),
                 event("run-finished", 9, item="BL-005", stage="review", outcome="ok",
                       costUsd=50)]
        self.assertEqual(note.figures(found, {"items": []}, NOW - timedelta(days=7), NOW), {
            "merged": 2, "mergedByYou": 1, "sentBack": 2, "parked": 1, "failed": 1,
            "disagreed": 1, "costUsd": 2.5, "costBy": [["build", 2.0], ["review", 0.5]],
            "waited": None})

    def waited(self, found, items=()):
        return note.figures(found, {"items": list(items)}, NOW - timedelta(days=7), NOW)["waited"]

    def test_what_waited_longest_for_the_operator(self):
        def to(days, item, stage):
            return event("stage-advanced", days, item=item, stage="screen", to=stage)
        found = [to(10, "BL-001", "decide"),
                 event("stage-advanced", 6, item="BL-001", stage="decide", to="build"),
                 to(3, "BL-002", "merge"), event("pr-merged", 1, item="BL-002", by="operator"),
                 to(20, "BL-003", "merge"), event("pr-merged", 1, item="BL-003", by="factory"),
                 to(30, "BL-004", "decide"),
                 event("review-settled", 9, item="BL-004", action="accept")]
        self.assertEqual(self.waited(found), {"item": "BL-001", "hours": 96})
        waiting = row("BL-005", factory={"stage": "decide", "stageSince":
                                         store.iso(NOW - timedelta(days=5))})
        self.assertEqual(self.waited(found, [waiting]), {"item": "BL-005", "hours": 120})
        theirs = row("BL-006", factory={"stage": "merge", "pr": {"who": "factory"},
                                        "stageSince": "2026-01-01T00:00:00Z"})
        closed = dict(waiting, status="shipped")
        self.assertEqual(self.waited(found, [theirs, closed]), {"item": "BL-001", "hours": 96})

    def test_the_period(self):
        def days(last):
            start = note.period(NOW, None if last is None else NOW - timedelta(days=last))
            return (NOW - start).days
        self.assertEqual([days(d) for d in (None, 2, 7, 12, 28, 90)], [7, 7, 7, 12, 28, 28])


class WordsTest(unittest.TestCase):
    CAUSES = {"failed": ["x"], "unseen": ["part of the change"],
              "sent-back": ["verify:lint", "verify", "review", "merge", "blocked", "elsewhere"],
              "parked": ["verify", "review", "merge", "groom"],
              "disagreed": ["card", "answer", "assumption", "finished", "drawing", "other"],
              "yours": [*core.PR_REASONS, "other"], "chance": ["docs"]}

    def words(self):
        for kind, causes in self.CAUSES.items():
            for cause in causes:
                yield asks.sign_words(kind, cause, "the answer was empty")
                yield asks.sign_words(kind, cause)

    def test_every_sign_has_a_plain_sentence(self):
        for said in self.words():
            self.assertTrue(core.is_plain_line(said, asks.NOTE_LINE_MAX), said)
            self.assertTrue(said.endswith("."), said)
            self.assertNotIn("{", said)
            for word in asks.FACTORY_WORDS:
                self.assertIsNone(re.search(rf"(?<!\w){re.escape(word.strip())}(?!\w)", said,
                                            re.I), (word, said))
        self.assertNotIn(asks.ALERT_UNKNOWN, list(self.words()))

    def test_a_long_or_hostile_problem_stays_one_short_sentence(self):
        for odd in ("x" * 5000, "a\nb\x1b[2J", None, 5):
            said = asks.sign_words("failed", "x", odd)
            self.assertTrue(core.is_plain_line(said, asks.NOTE_LINE_MAX), said)

    def test_the_line_under_a_suggestion(self):
        items = [f"BL-00{n}" for n in range(1, 8)]
        self.assertEqual(asks.sign_line("failed", 2, ["BL-013"], 2.0108),
                         "This happened twice, on BL-013. It cost $2.01.")
        self.assertEqual(asks.sign_line("unseen", 3, items[:2]),
                         "This happened 3 times, on BL-002 and BL-001.")
        self.assertEqual(asks.sign_line("unseen", 7, items),
                         "This happened 7 times, on BL-007, BL-006, BL-005, BL-004, BL-003 and "
                         "2 more.")
        self.assertEqual(asks.sign_line("chance", 10, ["BL-001"], None),
                         "10 in a row, on BL-001.")
        self.assertEqual(asks.sign_line("failed", 2, [], 0.001), "This happened twice.")

    def test_the_two_lines_about_the_work(self):
        full = {"merged": 3, "mergedByYou": 2, "sentBack": 1, "parked": 1, "failed": 2,
                "disagreed": 1, "costUsd": 12.5, "costBy": [["build", 9.0], ["review", 3.5]],
                "waited": {"item": "BL-004", "hours": 80}}
        self.assertEqual(asks.week_lines(full), [
            "3 changes were merged: 2 by you and 1 by the factory. 1 change went back to be built "
            "again, the factory gave up on 1 item, 2 pieces of work gave nothing that could be "
            "used and once you decided otherwise than the factory suggested.",
            "The work cost $12.50, most of it for building ($9.00). BL-004 waited longest for "
            "you: 3 days."])
        self.assertEqual(asks.week_lines({}), [
            "Nothing was merged. Nothing went back, failed or was given up on.",
            "The work cost nothing."])
        self.assertEqual(asks.week_lines(dict(full, merged=1, mergedByYou=1, waited=None))[0][:33],
                         "1 change was merged, by you. 1 ch")
        for odd in (None, 5, {"merged": "x", "costBy": [5, ["a"]], "costUsd": True,
                              "waited": {"hours": 5}}):
            self.assertEqual(len(asks.week_lines(odd)), 2)

    def test_damaged_figures_raise_nothing(self):
        for odd in (5, [[{}, 1]], [["build", "x"]], [["build", None]], [["build", 10 ** 400]]):
            self.assertEqual(asks.week_lines({"costUsd": 3, "costBy": odd})[1],
                             "The work cost $3.00.", odd)
        for cost in (float("nan"), float("inf"), 10 ** 400, "3"):
            self.assertEqual(asks.week_lines({"costUsd": cost})[1], "The work cost nothing.")
            self.assertEqual(asks.sign_line("failed", 2, [], cost), "This happened twice.")
        for count, items in ((None, None), ("x", 5), (-1, {})):
            for kind in ("failed", "chance"):
                self.assertTrue(asks.sign_line(kind, count, items).endswith("."))
        for kind in (None, 5, ["x"], {}):
            self.assertEqual(asks.sign_words(kind, "y"), asks.ALERT_UNKNOWN)


if __name__ == "__main__":
    unittest.main()
