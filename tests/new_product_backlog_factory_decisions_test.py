"""factory_decisions: entries and verdicts become decisions and assumptions,
the cap of five, the door rule, settling by precedent, the brief's two
sections and where the item goes after the screen (pure functions: no file,
no git, no clock); then settling on disk: the operator's answer, Continue,
a disputed assumption, a retired precedent, the tick's step at the
deadline, and what status reports. No run is ever started."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))     # support
from support import not_on_windows  # noqa: E402
not_on_windows("release 2: the factory's decisions")

import copy
import os
import shlex
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))     # support

# A test process can never start the real claude: see factory_runner.NO_REAL_RUNS_ENV.
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import core  # noqa: E402
import factory  # noqa: E402
import factory_asks as asks  # noqa: E402
import factory_decisions as decisions  # noqa: E402
import factory_events as events  # noqa: E402
import factory_intake as intake  # noqa: E402
import factory_machine as machine  # noqa: E402
import factory_notify  # noqa: E402
import factory_precedents as precedents  # noqa: E402
import factory_stages as stages  # noqa: E402
import factory_store as store  # noqa: E402
from support import temporary_work_dir  # noqa: E402

NOW = datetime(2026, 12, 20, 15, 0, 0, tzinfo=timezone.utc)
RAISED = store.iso(NOW)
DEADLINE = store.iso(NOW + timedelta(hours=48))
LISTED_AT = store.iso(NOW - timedelta(minutes=20))
QRUN = "20261220T144000Z-questions-BL-001"
SRUN = "20261220T150000Z-screen-BL-001"
DOOR = {"name": "money", "matched": 'word "invoice" in the name'}
OPEN = "--- Factory brief (proposed by the factory on {}) ---"
CLOSE = "--- end of factory brief ---"


def config(mode="on", hours=48):
    cfg = copy.deepcopy(store.DEFAULT_CONFIG)
    cfg["stages"]["questions"]["mode"] = mode
    cfg["decisions"]["deadlineHours"] = hours
    return cfg


def options(n=2, word="Option"):
    return [{"key": key, "label": f"{word} {key}", "leadsTo": f"The build does {key}."}
            for key in core.OPTION_KEYS[:n]]


def open_entry(n=1, kind="open", **over):
    entry = {"id": f"E{n}", "question": f"Which format does export {n} use?", "kind": kind,
             "why": "The format decides what the downstream tool can read.",
             "options": options(), "recommended": "a"}
    entry.update(over)
    return entry


def answered_entry(n=1, kind="file", ref="src/report.py", **over):
    entry = {"id": f"E{n}", "question": f"Where does export {n} live?", "kind": "answered",
             "answer": "Beside the report module.", "source": {"kind": kind, "ref": ref}}
    entry.update(over)
    return entry


def cited_entry(n=1, pid="D-001", recommended="b", **over):
    over.setdefault("options", options(3))
    return answered_entry(n, kind="precedent", ref=pid, recommended=recommended,
                          answer="As before: option b.", **over)


def verdict(n, kind, reason="Because.", **over):
    v = {"id": f"E{n}", "verdict": kind, "reason": reason}
    v.update(over)
    return v


def doc(*retired, count=3):
    """A precedents document with D-001 to D-<count>; those in `retired` are
    out of force."""
    return {"version": 1, "counter": count, "precedents": [
        {"id": f"D-{n:03d}", "at": store.iso(NOW - timedelta(days=9)), "item": "BL-009",
         "question": f"Precedent question {n}?", "answer": "Option b.", "note": None,
         "retiredAt": store.iso(NOW - timedelta(days=1)) if f"D-{n:03d}" in retired else None}
        for n in range(1, count + 1)]}


def item(door=None, entries=(), too_vague=None, description="Export the weekly report.",
         name="Export the report"):
    obj = {"stage": "screen", "stageSince": LISTED_AT, "attempts": {},
           "selectedAt": store.iso(NOW - timedelta(hours=3)),
           "triage": {"at": store.iso(NOW - timedelta(hours=1)), "run": "r-triage",
                      "door": copy.deepcopy(door), "route": "needs-decisions"},
           "questions": {"at": LISTED_AT, "run": QRUN, "entries": copy.deepcopy(list(entries))}}
    if too_vague is not None:
        obj["tooVague"] = too_vague
    return {"id": "BL-001", "name": name, "description": description, "status": "new",
            "factory": obj}


def build(entries, verdicts, mode="on", door=None, precedents=None, hours=48):
    return decisions.build(entries, verdicts, item(door, entries), config(mode, hours),
                           precedents if precedents is not None else doc(), NOW)


def opened(entry, n=1, **over):
    """The open decision built from `entry`, with the recommended option first."""
    opts = copy.deepcopy(entry["options"])
    opts.sort(key=lambda o: o["key"] != entry["recommended"])
    d = {"id": f"Q{n}", "question": entry["question"]}
    if "why" in entry:
        d["context"] = entry["why"]
    d.update(options=opts, recommended=entry["recommended"], reversible=True, door=None,
             raisedAt=RAISED, raisedBy="factory", deadline=DEADLINE)
    d.update(over)
    return d


def raised(n=1, reversible=True, door=None, precedent=None):
    return ["decision-raised", {"decision": f"Q{n}", "reversible": reversible, "door": door,
                                "precedent": precedent}]


COUNTS = {"asked": 0, "assumed": 0, "answered": 0, "dropped": 0}


def counts(**over):
    return dict(COUNTS, **over)


# ------------------------------------------------------------------ build ----

class BuildTest(unittest.TestCase):
    def test_an_answered_entry_with_a_file_commit_or_item_source_is_an_assumption(self):
        for kind, ref in (("file", "src/report.py"), ("commit", "abc1234"), ("item", "BL-002")):
            with self.subTest(kind=kind):
                entry = answered_entry(1, kind=kind, ref=ref)
                built = build([entry], [])
                self.assertEqual(built["assumptions"], [{
                    "question": entry["question"], "answer": "Beside the report module.",
                    "source": {"kind": kind, "ref": ref}}])
                self.assertEqual(built["decisions"], [])
                self.assertEqual(built["counts"], counts(answered=1))
                self.assertIsNone(built["tooMany"])
                self.assertEqual(built["events"], [])

    def test_assume_records_the_recommended_option_without_a_source(self):
        entry = open_entry(1, options=options(3), recommended="c")
        built = build([entry], [verdict(1, "assume")])
        self.assertEqual(built["assumptions"], [{
            "question": entry["question"], "answer": "Option c. The build does c.",
            "source": None}])
        self.assertEqual((built["decisions"], built["counts"]), ([], counts(assumed=1)))

    def test_the_answer_from_an_option_is_cut_to_the_limit(self):
        long = options(2)
        long[0]["label"] = "L" * core.LABEL_MAX
        long[0]["leadsTo"] = "T" * core.LEADS_TO_MAX
        built = build([open_entry(1, options=long)], [verdict(1, "assume")])
        answer = built["assumptions"][0]["answer"]
        self.assertEqual(answer, "L" * core.LABEL_MAX + ". " + "T" * core.LEADS_TO_MAX)
        self.assertLessEqual(len(answer), core.ENTRY_ANSWER_MAX)

    def test_answered_on_an_open_or_assumed_entry_is_an_assumption_from_the_named_option(self):
        for kind in ("open", "assumption"):
            with self.subTest(kind=kind):
                entry = open_entry(1, kind=kind)
                v = verdict(1, "answered", option="b",
                            source={"kind": "file", "ref": " src/report.py:12 "})
                built = build([entry], [v])
                self.assertEqual(built["assumptions"], [{
                    "question": entry["question"], "answer": "Option b. The build does b.",
                    "source": {"kind": "file", "ref": "src/report.py"}}])
                self.assertEqual(built["counts"], counts(answered=1))
        v = verdict(1, "answered", option="a", source={"kind": "item", "ref": "BL-002"})
        self.assertEqual(build([open_entry(1)], [v])["assumptions"][0]["source"],
                         {"kind": "item", "ref": "BL-002"})

    def test_drop_records_nothing_and_is_counted(self):
        built = build([open_entry(1), open_entry(2, kind="assumption")],
                      [verdict(1, "drop"), verdict(2, "drop")])
        self.assertEqual((built["decisions"], built["assumptions"], built["counts"]),
                         ([], [], counts(dropped=2)))

    def test_ask_raises_an_open_decision_from_the_entry_with_the_recommended_first(self):
        entry = open_entry(1, options=options(3), recommended="b")
        built = build([entry], [verdict(1, "ask", reason="It decides the build.")])
        [decision] = built["decisions"]
        self.assertEqual(decision, {
            "id": "Q1", "question": entry["question"], "context": entry["why"],
            "options": [entry["options"][1], entry["options"][0], entry["options"][2]],
            "recommended": "b", "reversible": True, "door": None, "raisedAt": RAISED,
            "raisedBy": "factory", "deadline": DEADLINE})
        self.assertEqual(list(decision)[:2], ["id", "question"])
        self.assertEqual(built["counts"], counts(asked=1))
        self.assertEqual(built["events"], [raised(1)])
        self.assertNotIn("answer", decision)
        self.assertNotIn("suggested", decision)

    def test_an_assumption_promoted_to_ask_is_built_from_the_first_runs_text(self):
        entry = open_entry(1, kind="assumption")
        built = build([entry], [verdict(1, "ask")])
        self.assertEqual(built["decisions"], [opened(entry)])

    PARTS = {"detail": "`csv.writer` or `json.dump`?", "says": "The export opens in a "
             "spreadsheet.", "notice": "user"}

    def test_a_decision_takes_the_detail_and_not_what_an_assumption_would_say(self):
        entry = open_entry(1, **self.PARTS)
        [decision] = build([entry], [verdict(1, "ask")])["decisions"]
        self.assertEqual(decision, opened(open_entry(1), detail=self.PARTS["detail"]))

    def test_an_assumption_takes_the_three_parts_at_each_place_one_is_made(self):
        source = {"kind": "file", "ref": "src/report.py"}
        for name, entry, verdicts, answer, source in (
                ("answered from a file", answered_entry(1), [], "Beside the report module.",
                 source),
                ("assumed", open_entry(1), [verdict(1, "assume")],
                 "Option a. The build does a.", None),
                ("answered by the screen", open_entry(1),
                 [verdict(1, "answered", option="a", source=source)],
                 "Option a. The build does a.", source)):
            with self.subTest(name=name):
                bare = {"question": entry["question"], "answer": answer, "source": source}
                self.assertEqual(build([entry], verdicts)["assumptions"], [bare])
                self.assertEqual(build([dict(entry, **self.PARTS)], verdicts)["assumptions"],
                                 [dict(bare, **self.PARTS)])

    def test_what_the_first_run_would_do_is_not_said_of_another_option(self):
        # The entry recommends option a; the screen found that b is what the
        # project does. `says` speaks of a, so it would be untrue here.
        [assumed] = build([open_entry(1, **self.PARTS)], [verdict(
            1, "answered", option="b", source={"kind": "item", "ref": "BL-002"})])["assumptions"]
        self.assertEqual(assumed, {
            "question": "Which format does export 1 use?", "answer": "Option b. The build does b.",
            "source": {"kind": "item", "ref": "BL-002"}, "detail": self.PARTS["detail"]})

    def test_the_deadline_follows_the_config(self):
        built = build([open_entry(1)], [verdict(1, "ask")], hours=6)
        self.assertEqual(built["decisions"][0]["deadline"], store.iso(NOW + timedelta(hours=6)))

    def test_ids_are_q1_q2_in_entry_order(self):
        entries = [open_entry(1), answered_entry(2), open_entry(3), open_entry(4),
                   open_entry(5)]
        built = build(entries, [verdict(1, "ask"), verdict(3, "drop"), verdict(4, "ask"),
                                verdict(5, "assume")])
        self.assertEqual([(d["id"], d["question"]) for d in built["decisions"]],
                         [("Q1", entries[0]["question"]), ("Q2", entries[3]["question"])])
        self.assertEqual([a["question"] for a in built["assumptions"]],
                         [entries[1]["question"], entries[4]["question"]])
        self.assertEqual(built["events"], [raised(1), raised(2)])
        self.assertEqual(built["counts"], counts(asked=2, assumed=1, answered=1, dropped=1))

    def test_five_asks_stay(self):
        entries = [open_entry(n) for n in range(1, 6)]
        built = build(entries, [verdict(n, "ask") for n in range(1, 6)])
        self.assertEqual(len(built["decisions"]), 5)
        self.assertIsNone(built["tooMany"])

    def test_six_asks_are_too_many(self):
        entries = [open_entry(n) for n in range(1, 8)]
        verdicts = [verdict(n, "ask") for n in range(1, 7)] + [verdict(7, "assume")]
        built = build(entries, verdicts)
        self.assertEqual(built["tooMany"], [e["question"] for e in entries[:6]])
        self.assertEqual(built["decisions"], [])
        self.assertEqual(built["events"], [])
        self.assertEqual(built["counts"]["dropped"], 0)

    def test_twelve_asks_are_listed_in_full(self):
        entries = [open_entry(n) for n in range(1, 13)]
        built = build(entries, [verdict(n, "ask") for n in range(1, 13)])
        self.assertEqual(len(built["tooMany"]), 12)

    def test_a_door_on_the_item_makes_every_decision_irreversible(self):
        built = build([open_entry(1), open_entry(2)], [verdict(1, "ask"), verdict(2, "ask")],
                      door=DOOR)
        for d in built["decisions"]:
            self.assertEqual((d["reversible"], d["door"], d["deadline"]),
                             (False, "money", None))
        self.assertEqual(built["events"], [raised(1, False, "money"), raised(2, False, "money")])

    def test_a_door_found_on_the_item_today_counts_when_none_is_recorded(self):
        entries = [open_entry(1)]
        it = item(None, entries, description="Charge the invoice for the weekly report.")
        built = decisions.build(entries, [verdict(1, "ask")], it, config(), doc(), NOW)
        d = built["decisions"][0]
        self.assertEqual((d["reversible"], d["door"], d["deadline"]), (False, "money", None))

    def test_a_door_word_in_the_question_context_or_an_option_makes_it_irreversible(self):
        worded = options(2)
        worded[1]["label"] = "Add a migration"
        cases = [open_entry(1, options=worded),
                 open_entry(1, detail="It needs a migration of the reports table."),
                 open_entry(1, question="Should we drop the column?",
                            why="A migration rewrites the report table."),
                 open_entry(1, question="Which migration runs first?")]
        for entry in cases:
            with self.subTest(entry=entry["question"]):
                d = build([entry], [verdict(1, "ask")])["decisions"][0]
                self.assertEqual((d["reversible"], d["door"], d["deadline"]),
                                 (False, "schema", None))

    def test_the_recorded_door_is_named_before_a_door_word(self):
        worded = options(2)
        worded[0]["leadsTo"] = "It needs a migration."
        d = build([open_entry(1, options=worded)], [verdict(1, "ask")], door=DOOR)
        self.assertEqual(d["decisions"][0]["door"], "money")

    def test_irreversible_from_either_run_is_stated_by_the_run(self):
        for entries, v in (([open_entry(1, irreversible=True)], verdict(1, "ask")),
                           ([open_entry(1)], verdict(1, "ask", irreversible=True))):
            with self.subTest(v=v):
                d = build(entries, [v])["decisions"][0]
                self.assertEqual((d["reversible"], d["door"], d["deadline"]),
                                 (False, "stated by the run", None))
        # A run saying false loosens nothing a door word made irreversible.
        d = build([open_entry(1, question="Which migration?", irreversible=False)],
                  [verdict(1, "ask", irreversible=False)])["decisions"][0]
        self.assertEqual((d["reversible"], d["door"]), (False, "schema"))

    def test_a_choice_either_run_called_irreversible_is_asked_never_assumed(self):
        source = {"kind": "file", "ref": "src/report.py"}
        cases = {
            "assume, the entry flagged": (open_entry(1, kind="assumption", irreversible=True),
                                          verdict(1, "assume")),
            "assume, the verdict flagged": (open_entry(1, kind="assumption"),
                                            verdict(1, "assume", irreversible=True)),
            "answered from a file, flagged": (open_entry(1, irreversible=True),
                                              verdict(1, "answered", option="b",
                                                      source=source)),
            "answered, the verdict flagged": (open_entry(1),
                                              verdict(1, "answered", option="b",
                                                      source=source, irreversible=True)),
        }
        for label, (entry, v) in cases.items():
            with self.subTest(label):
                built = build([entry], [v], mode="on")
                self.assertEqual(built["assumptions"], [])
                self.assertEqual(built["decisions"], [opened(
                    entry, reversible=False, door="stated by the run", deadline=None)])
                self.assertEqual(built["events"], [raised(1, False, "stated by the run")])
                self.assertEqual(built["counts"], counts(asked=1))

    def test_a_flagged_choice_takes_the_items_door_name(self):
        built = build([open_entry(1, kind="assumption", irreversible=True)],
                      [verdict(1, "assume")], door=DOOR)
        self.assertEqual(built["decisions"][0]["door"], "money")

    def test_flagged_choices_do_not_count_toward_the_cap(self):
        entries = [open_entry(n) for n in range(1, 12)]
        verdicts = ([verdict(n, "ask") for n in range(1, 6)]
                    + [verdict(n, "assume", irreversible=True) for n in range(6, 12)])
        built = build(entries, verdicts)
        self.assertIsNone(built["tooMany"])
        self.assertEqual(len(built["decisions"]), 11)
        self.assertEqual(built["counts"], counts(asked=11))
        self.assertTrue(all(not d["reversible"] for d in built["decisions"][5:]))

    def test_an_answered_entry_flagged_irreversible_stays_an_assumption(self):
        entry = answered_entry(1, irreversible=True)
        built = build([entry], [])
        self.assertEqual(built["decisions"], [])
        self.assertEqual(built["assumptions"], [{
            "question": entry["question"], "answer": "Beside the report module.",
            "source": {"kind": "file", "ref": "src/report.py"}}])

    def test_a_door_word_alone_does_not_stop_an_assumption(self):
        entry = open_entry(1, kind="assumption", question="Which migration runs first?")
        built = build([entry], [verdict(1, "assume")])
        self.assertEqual(built["decisions"], [])
        self.assertEqual(len(built["assumptions"]), 1)

    def test_a_recorded_door_without_a_name_still_counts(self):
        unnamed = {"name": "", "matched": "edited by hand"}
        d = build([open_entry(1)], [verdict(1, "ask")], door=unnamed)["decisions"][0]
        self.assertEqual((d["reversible"], d["door"], d["deadline"]),
                         (False, "a recorded door", None))

    def test_a_cited_precedent_that_fits_settles_a_reversible_decision_in_mode_on(self):
        entry = cited_entry(1, "D-002")
        built = build([entry], [verdict(1, "answered", fits=True)], mode="on")
        [d] = built["decisions"]
        self.assertEqual(d, opened(entry, answer={"option": "b", "by": "precedent",
                                                  "at": RAISED, "precedent": "D-002"}))
        self.assertEqual(d["options"][0]["key"], "b")
        self.assertNotIn("suggested", d)
        self.assertEqual(decisions.open_ones({"decisions": built["decisions"]}), [])
        self.assertEqual(built["counts"], counts(answered=1))
        self.assertEqual(built["events"], [["decision-settled", {
            "decision": "Q1", "by": "precedent", "precedent": "D-002", "option": "b"}]])
        self.assertEqual(built["assumptions"], [])

    def test_a_cited_precedent_is_only_suggested_in_mode_report(self):
        entry = cited_entry(1, "D-002")
        built = build([entry], [verdict(1, "answered", fits=True)], mode="report")
        self.assertEqual(built["decisions"], [opened(entry, suggested={
            "precedent": "D-002", "option": "b", "fits": True})])
        self.assertEqual(built["counts"], counts(asked=1))
        self.assertEqual(built["events"], [raised(1, precedent="D-002")])

    def test_a_cited_precedent_that_does_not_fit_stays_open_with_it_shown(self):
        # Doubted, it sets no default: it waits for the operator (no
        # deadline), and stays reversible, so Telegram may answer it.
        for mode in ("on", "report"):
            with self.subTest(mode=mode):
                entry = cited_entry(1, "D-002")
                built = build([entry], [verdict(1, "answered", fits=False)], mode=mode)
                self.assertEqual(built["decisions"], [opened(entry, deadline=None, suggested={
                    "precedent": "D-002", "option": "b", "fits": False})])
                self.assertEqual(built["counts"], counts(asked=1))

    def test_a_precedent_retired_between_the_runs_gives_an_open_decision_without_it(self):
        for mode in ("on", "report"):
            with self.subTest(mode=mode):
                entry = cited_entry(1, "D-002")
                built = build([entry], [verdict(1, "answered", fits=True)], mode=mode,
                              precedents=doc("D-002"))
                self.assertEqual(built["decisions"], [opened(entry)])
                self.assertEqual(built["events"], [raised(1)])
                gone = build([entry], [verdict(1, "answered", fits=True)], mode=mode,
                             precedents=doc(count=1))
                self.assertEqual(gone["decisions"], [opened(entry)])

    def test_a_precedent_never_settles_a_one_way_door(self):
        for mode in ("on", "report"):
            for door, word in ((DOOR, "Option"), (None, "Migration")):
                with self.subTest(mode=mode, door=door):
                    entry = cited_entry(1, "D-002", options=options(3, word=word))
                    built = build([entry], [verdict(1, "answered", fits=True)], mode=mode,
                                  door=door)
                    [d] = built["decisions"]
                    self.assertNotIn("answer", d)
                    self.assertFalse(d["reversible"])
                    self.assertIsNone(d["deadline"])
                    self.assertEqual(d["suggested"], {"precedent": "D-002", "option": "b",
                                                      "fits": True})
                    self.assertEqual(built["counts"], counts(asked=1))
            with self.subTest(mode=mode, stated=True):
                entry = cited_entry(1, "D-002")
                d = build([entry], [verdict(1, "answered", fits=True, irreversible=True)],
                          mode=mode)["decisions"][0]
                self.assertEqual((d["reversible"], d["door"]), (False, "stated by the run"))
                self.assertNotIn("answer", d)

    def test_a_screen_answer_citing_a_precedent_fits_by_itself(self):
        entry = open_entry(1, options=options(3), recommended="a")
        v = verdict(1, "answered", option="c", source={"kind": "precedent", "ref": "D-003"})
        on = build([entry], [v], mode="on")
        self.assertEqual(on["decisions"], [opened(entry, answer={
            "option": "c", "by": "precedent", "at": RAISED, "precedent": "D-003"})])
        self.assertEqual(on["counts"], counts(answered=1))
        report = build([entry], [v], mode="report")
        self.assertEqual(report["decisions"][0]["suggested"],
                         {"precedent": "D-003", "option": "c", "fits": True})
        retired = build([entry], [v], mode="on", precedents=doc("D-003"))
        self.assertEqual(retired["decisions"], [opened(entry)])

    def test_open_decisions_from_precedents_do_not_count_toward_the_cap(self):
        entries = [open_entry(n) for n in range(1, 6)] + [cited_entry(6, "D-001")]
        verdicts = [verdict(n, "ask") for n in range(1, 6)] + [verdict(6, "answered",
                                                                       fits=False)]
        built = build(entries, verdicts)
        self.assertIsNone(built["tooMany"])
        self.assertEqual(len(built["decisions"]), 6)
        self.assertEqual(built["counts"], counts(asked=6))

    def test_a_decision_without_a_why_has_no_context(self):
        entry = cited_entry(1, "D-001")
        d = build([entry], [verdict(1, "answered", fits=False)])["decisions"][0]
        self.assertNotIn("context", d)

    def test_verdicts_must_match_the_entries(self):
        with self.assertRaises(core.BacklogError):
            build([open_entry(1)], [])                         # a verdict is missing
        with self.assertRaises(core.BacklogError):
            build([answered_entry(1)], [verdict(1, "drop")])     # none is wanted
        with self.assertRaises(core.BacklogError):
            build([open_entry(1)], [verdict(1, "ask"), verdict(2, "ask")])
        with self.assertRaises(core.BacklogError):
            build([cited_entry(1)], [verdict(1, "drop")])

    def test_build_changes_nothing_it_is_given(self):
        entries = [open_entry(1, options=options(3), recommended="c"), cited_entry(2)]
        verdicts = [verdict(1, "ask"), verdict(2, "answered", fits=True)]
        it, cfg, d = item(None, entries), config(), doc()
        before = copy.deepcopy((entries, verdicts, it, cfg, d))
        decisions.build(entries, verdicts, it, cfg, d, NOW)
        self.assertEqual((entries, verdicts, it, cfg, d), before)


# ------------------------------------------------------- sections, brief ----

def settled(n, question, answer, options_=None):
    return {"id": f"Q{n}", "question": question, "options": options_ or options(2),
            "recommended": "a", "reversible": True, "door": None, "raisedAt": RAISED,
            "raisedBy": "factory", "deadline": DEADLINE, "answer": answer}


class SectionsTest(unittest.TestCase):
    OBJ = {
        "decisions": [
            settled(1, "Which format?", {"option": "b", "by": "operator", "via": "tab",
                                         "at": RAISED}),
            settled(2, "Which name?", {"text": "report-<week>.csv", "by": "operator",
                                       "via": "cli", "at": RAISED}),
            settled(3, "Which folder?", {"option": "a", "by": "default", "at": RAISED}),
            settled(4, "Which order?", {"option": "a", "by": "precedent", "at": RAISED,
                                        "precedent": "D-003"}),
            dict(opened(open_entry(5), 5)),
        ],
        "assumptions": [
            {"question": "Who sees it?", "answer": "Admins only.",
             "source": {"kind": "file", "ref": "src/auth.py"}},
            {"question": "When?", "answer": "Weekly.", "source": {"kind": "commit",
                                                                  "ref": "abc1234"}},
            {"question": "Like what?", "answer": "Like the import.",
             "source": {"kind": "item", "ref": "BL-004"}},
            {"question": "Which encoding?", "answer": "UTF-8.",
             "source": {"kind": "precedent", "ref": "D-001"}},
            {"question": "Which separator?", "answer": "Comma.", "source": None},
        ],
    }

    def test_each_settled_decision_and_each_assumption_is_one_line_in_words(self):
        dl, al = decisions.sections(self.OBJ)
        self.assertEqual(dl, [
            "Which format? Answer: Option b. The build does b. (you)",
            "Which name? Answer: report-<week>.csv (you)",
            "Which folder? Answer: Option a. The build does a. (the default at the deadline)",
            "Which order? Answer: Option a. The build does a. (precedent D-003)",
        ])
        self.assertEqual(al, [
            "Who sees it? Assumed: Admins only. (file src/auth.py)",
            "When? Assumed: Weekly. (commit abc1234)",
            "Like what? Assumed: Like the import. (item BL-004)",
            "Which encoding? Assumed: UTF-8. (precedent D-001)",
            "Which separator? Assumed: Comma. (no source)",
        ])

    def test_a_line_ends_with_the_detail_when_the_record_has_one(self):
        obj = {"decisions": [dict(self.OBJ["decisions"][1], detail="`report.csv` or by week?")],
               "assumptions": [dict(self.OBJ["assumptions"][0], detail="`require_admin`.",
                                    says="Only admins see it.", notice="user")]}
        self.assertEqual(decisions.sections(obj), (
            ["Which name? Answer: report-<week>.csv (you) Detail: `report.csv` or by week?"],
            ["Who sees it? Assumed: Admins only. (file src/auth.py) Detail: `require_admin`."]))
        # A row can arrive with a pull: what is not a text adds nothing.
        for bad in (None, "", "  ", 5, ["x"], {}):
            with self.subTest(bad=bad):
                odd = {key: [dict(record, detail=bad) for record in records]
                       for key, records in self.OBJ.items()}
                self.assertEqual(decisions.sections(odd), decisions.sections(self.OBJ))

    def test_what_a_run_is_given_is_the_question_the_answer_and_the_detail(self):
        obj = {"decisions": [dict(self.OBJ["decisions"][0], detail="CSV as RFC 4180."),
                             self.OBJ["decisions"][1], self.OBJ["decisions"][4], "x"],
               "assumptions": [dict(self.OBJ["assumptions"][0], detail="`require_admin`.",
                                    says="Only admins see it.", notice="user"),
                               self.OBJ["assumptions"][1], None]}
        self.assertEqual(decisions.given(obj), {
            "decisions": [{"question": "Which format?", "answer": "Option b. The build does b.",
                           "detail": "CSV as RFC 4180."},
                          {"question": "Which name?", "answer": "report-<week>.csv"}],
            "assumptions": [{"question": "Who sees it?", "answer": "Admins only.",
                             "detail": "`require_admin`."},
                            {"question": "When?", "answer": "Weekly."}]})
        self.assertEqual(decisions.given({}), {"decisions": [], "assumptions": []})

    def test_no_records_no_lines(self):
        self.assertEqual(decisions.sections({}), ([], []))
        self.assertEqual(decisions.open_ones({}), [])

    def test_open_ones_are_the_decisions_without_an_answer(self):
        self.assertEqual([d["id"] for d in decisions.open_ones(self.OBJ)], ["Q5"])

    def test_a_damaged_row_has_no_open_decision(self):
        for odd in (3.5, 5, "x", True, {"id": "Q1"}, [5, None]):
            with self.subTest(decisions=odd):
                self.assertEqual(decisions.open_ones({"decisions": odd}), [])
                self.assertIs(decisions.ready_to_leave(
                    {"stage": "decide", "decisions": odd, "confirmedAt": "t",
                     "questions": {"screenedAt": "t"}}, "on"), True)

    def test_brief_edit_writes_both_sections_into_the_block(self):
        block = "\n".join([OPEN.format("2026-12-19"), "Acceptance:", "- It exports.", CLOSE])
        it = {"description": "Export the weekly report.\n\n" + block,
              "factory": copy.deepcopy(self.OBJ)}
        edit = decisions.brief_edit(it)
        dl, al = decisions.sections(self.OBJ)
        self.assertEqual(edit, {"description": stages.with_sections(
            it["description"], dl, al, "2026-12-19")})
        self.assertIn("Decisions:\n- Which format? Answer:", edit["description"])
        self.assertIn("Assumptions:\n- Who sees it?", edit["description"])
        self.assertTrue(edit["description"].endswith(CLOSE))
        again = dict(it, description=edit["description"])
        self.assertEqual(decisions.brief_edit(again), {})

    def test_brief_edit_makes_a_block_dated_by_the_screen_when_there_is_none(self):
        obj = copy.deepcopy(self.OBJ)
        obj["questions"] = {"at": LISTED_AT, "run": QRUN, "screenedAt": RAISED,
                            "screenRun": SRUN}
        edit = decisions.brief_edit({"description": "Export it.", "factory": obj})
        self.assertIn(OPEN.format("2026-12-20"), edit["description"])
        edit = decisions.brief_edit({"description": "Export it.", "factory": obj},
                                    day="2026-12-25")
        self.assertIn(OPEN.format("2026-12-25"), edit["description"])

    def test_brief_edit_with_nothing_to_write_changes_nothing(self):
        self.assertEqual(decisions.brief_edit({"description": "Export it.",
                                               "factory": {"decisions": [],
                                                           "assumptions": []}}), {})


# ----------------------------------------------------- place_after_screen ----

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
APPROVED = dict(WIREFRAME, approved={"at": RAISED, "via": "tab"})


class PlaceTest(unittest.TestCase):
    """place_after_screen, and the answer written as the engine writes it."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.path = Path(self._dir.name).resolve() / "docs" / "backlog" / "product-backlog.json"
        core.init(self.path)
        data = core.load(self.path)
        core.add_item(data, name="Export the report", description="Export the weekly report.")
        core.save(self.path, data)

    def tearDown(self):
        self._dir.cleanup()

    def place(self, entries, verdicts, mode="on", door=None, too_vague=None, desc=None):
        it = item(door, entries, too_vague,
                  description=desc or "Export the weekly report.")
        cfg = config(mode)
        built = decisions.build(entries, verdicts, it, cfg, doc(), NOW)
        return it, decisions.place_after_screen(it, built, cfg, NOW, SRUN)

    def apply(self, it, placed):
        """Write the answer as the engine does, so core validates it."""
        data = core.load(self.path)
        if placed.get("edits"):
            core.edit_item(data, "BL-001", **placed["edits"])
        obj = factory._entered(it["factory"], placed["stage"], placed["factory"], NOW)
        core.set_factory(data, "BL-001", obj)
        core.save(self.path, data)
        return core.get_item(core.load(self.path), "BL-001")

    def record(self, **c):
        return dict({"at": LISTED_AT, "run": QRUN, "screenedAt": RAISED, "screenRun": SRUN},
                    **counts(**c))

    def test_too_many_the_first_time_goes_back_to_groom_with_the_questions(self):
        entries = [open_entry(n) for n in range(1, 7)]
        for mode in ("on", "report"):
            with self.subTest(mode=mode):
                it, placed = self.place(entries, [verdict(n, "ask") for n in range(1, 7)],
                                        mode=mode)
                concern = ("The factory would have to ask 6 questions about this item. Make "
                           "it specific enough to need at most five. It would ask: "
                           + " ".join(e["question"] for e in entries))
                self.assertEqual(placed["stage"], "groom")
                self.assertEqual(placed["factory"], {
                    "tooVague": 1, "concern": concern[:core.CONCERN_MAX], "questions": None,
                    "decisions": None, "assumptions": None, "confirmedAt": None,
                    "wireframe": None})
                self.assertNotIn("edits", placed)
                self.assertEqual(placed["events"][0][0], "questions-screened")
                self.assertEqual(placed["events"][0][1]["tooMany"], 6)
                row = self.apply(it, placed)
                obj = row["factory"]
                self.assertEqual((obj["stage"], obj["tooVague"]), ("groom", 1))
                self.assertTrue(obj["concern"].startswith("The factory would have to ask 6"))
                for key in ("questions", "decisions", "assumptions", "confirmedAt"):
                    self.assertNotIn(key, obj)

    def test_the_concern_is_cut_to_its_limit(self):
        entries = [open_entry(n, question=f"{n} " + "q" * 150 + "?") for n in range(1, 13)]
        _, placed = self.place(entries, [verdict(n, "ask") for n in range(1, 13)])
        self.assertEqual(len(placed["factory"]["concern"]), core.CONCERN_MAX)

    def test_too_many_a_second_time_waits_for_the_operator(self):
        entries = [open_entry(n) for n in range(1, 7)] + [answered_entry(7)]
        for mode in ("on", "report"):
            with self.subTest(mode=mode):
                it, placed = self.place(entries, [verdict(n, "ask") for n in range(1, 7)],
                                        mode=mode, too_vague=1)
                self.assertEqual(placed["stage"], "decide")
                self.assertEqual(placed["factory"], {
                    "review": {"since": RAISED, "reasons": ["too-many-questions"]},
                    "questions": dict(self.record(asked=6, answered=1),
                                      tooMany=[e["question"] for e in entries[:6]]),
                    "decisions": None, "assumptions": None, "confirmedAt": None,
                    "wireframe": None})
                obj = self.apply(it, placed)["factory"]
                self.assertEqual((obj["stage"], obj["tooVague"]), ("decide", 1))
                self.assertEqual(obj["review"]["reasons"], ["too-many-questions"])
                self.assertEqual(len(obj["questions"]["tooMany"]), 6)
                self.assertNotIn("entries", obj["questions"])

    def test_on_with_nothing_open_goes_to_build_with_the_brief_sections(self):
        entries = [cited_entry(1, "D-002"), open_entry(2), answered_entry(3)]
        verdicts = [verdict(1, "answered", fits=True), verdict(2, "assume")]
        it, placed = self.place(entries, verdicts, mode="on", too_vague=1)
        self.assertEqual(placed["stage"], "build")
        f = placed["factory"]
        self.assertEqual(set(f), {"tooVague", "questions", "decisions", "assumptions",
                                  "confirmedAt", "wireframe"})
        self.assertIsNone(f["tooVague"])
        self.assertIsNone(f["confirmedAt"])
        self.assertEqual(f["questions"], self.record(answered=2, assumed=1))
        self.assertEqual(len(f["decisions"]), 1)
        self.assertEqual(len(f["assumptions"]), 2)
        dl, al = decisions.sections(f)
        self.assertEqual(placed["edits"], {"description": stages.with_sections(
            "Export the weekly report.", dl, al, "2026-12-20")})
        self.assertEqual([e[0] for e in placed["events"]],
                         ["questions-screened", "decision-settled"])
        self.assertEqual(placed["events"][0][1], dict(counts(answered=2, assumed=1), run=SRUN))
        row = self.apply(it, placed)
        self.assertEqual(row["factory"]["stage"], "build")
        self.assertIn("Decisions:\n- Where does export 1 live? Answer: Option b.",
                      row["description"])
        self.assertIn("Assumptions:\n- Which format does export 2 use? Assumed: Option a.",
                      row["description"])
        self.assertNotIn("tooVague", row["factory"])
        self.assertEqual(stages.without_brief(row["description"]), "Export the weekly report.")

    def test_on_with_nothing_at_all_goes_to_build_without_an_edit(self):
        it, placed = self.place([open_entry(1)], [verdict(1, "drop")], mode="on")
        self.assertEqual(placed["stage"], "build")
        self.assertNotIn("edits", placed)
        self.assertEqual(placed["factory"]["questions"], self.record(dropped=1))

    def test_on_with_an_open_decision_waits_at_decide(self):
        entries = [open_entry(1), open_entry(2)]
        it, placed = self.place(entries, [verdict(1, "ask"), verdict(2, "assume")], mode="on")
        self.assertEqual(placed["stage"], "decide")
        self.assertNotIn("edits", placed)
        self.assertNotIn("review", placed["factory"])
        self.assertEqual(placed["factory"]["decisions"], [opened(entries[0])])
        self.assertEqual([e[0] for e in placed["events"]],
                         ["questions-screened", "decision-raised"])
        obj = self.apply(it, placed)["factory"]
        self.assertEqual((obj["stage"], len(obj["decisions"]), len(obj["assumptions"])),
                         ("decide", 1, 1))
        self.assertNotIn("review", obj)

    def test_old_sections_go_wherever_the_records_are_cleared_or_replaced(self):
        old = stages.with_sections("Export the weekly report.",
                                   ["Which format? Answer: Option b. (you)"], [], "2026-12-18")
        six = [open_entry(n) for n in range(1, 7)]
        cases = [("groom", six, [verdict(n, "ask") for n in range(1, 7)], None),
                 ("decide", six, [verdict(n, "ask") for n in range(1, 7)], 1),
                 ("decide", [open_entry(1)], [verdict(1, "ask")], None)]
        for mode in ("on", "report"):
            for stage, entries, verdicts, too_vague in cases:
                with self.subTest(mode=mode, stage=stage, too_vague=too_vague,
                                  asked=len(verdicts)):
                    it, placed = self.place(entries, verdicts, mode=mode, too_vague=too_vague,
                                            desc=old)
                    self.assertEqual(placed["stage"], stage)
                    self.assertEqual(placed["edits"], {"description": "Export the weekly report."})
                    self.assertEqual(self.apply(it, placed)["description"],
                                     "Export the weekly report.")

    def test_report_always_waits_at_decide_and_writes_no_brief(self):
        cases = [([open_entry(1)], [verdict(1, "assume")]),
                 ([answered_entry(1)], []),
                 ([cited_entry(1, "D-002")], [verdict(1, "answered", fits=True)]),
                 ([open_entry(1)], [verdict(1, "ask")])]
        for entries, verdicts in cases:
            with self.subTest(verdicts=verdicts):
                it, placed = self.place(entries, verdicts, mode="report")
                self.assertEqual(placed["stage"], "decide")
                self.assertNotIn("edits", placed)
                self.assertIsNone(placed["factory"]["tooVague"])
                self.assertEqual(self.apply(it, placed)["description"],
                                 "Export the weekly report.")

    def test_a_fresh_screen_drops_the_old_drawing_and_asks_for_a_new_one(self):
        cfg = config("on")
        obj = {"stage": "screen", "stageSince": SINCE, "attempts": {}, "wireframe": APPROVED,
               "triage": {"route": "hands-off", "screens": "new"}, "questions": {"at": LISTED_AT}}
        built = {"decisions": [], "assumptions": [], "tooMany": [], "events": [],
                 "counts": {"asked": 0, "assumed": 0, "answered": 0, "dropped": 0}}
        for many in ([], ["Which?"] * 6):
            for mode in ("on", "off"):
                with self.subTest(many=len(many), drawings=mode):
                    cfg["stages"]["wireframe"]["mode"] = mode
                    placed = decisions.place_after_screen(
                        {"id": "BL-001", "description": "", "factory": obj},
                        dict(built, tooMany=many), cfg, NOW, SRUN)
                    self.assertIsNone(placed["factory"]["wireframe"])
                    self.assertIn(["wireframe-dropped", {"why": "asked-again"}], placed["events"])
                    self.assertEqual(placed["stage"], "groom" if many
                                     else "wireframe" if mode == "on" else "build")


# ------------------------------------------------- settling, on disk ----

SINCE = store.iso(NOW - timedelta(minutes=5))
LATER = NOW + timedelta(hours=1)
AT = store.iso(LATER)
DAY = "2026-12-20"
ASSUMED = {"question": "Where does the export live?", "answer": "Beside the report module.",
           "source": None}
CITED = {"question": "Who sees it?", "answer": "Admins only.",
         "source": {"kind": "file", "ref": "src/auth.py"}}


def waiting_decision(n=1, reversible=True, deadline=DEADLINE, n_options=2, **over):
    d = {"id": f"Q{n}", "question": f"Which format does export {n} use?",
         "context": "The format decides what the downstream tool can read.",
         "options": options(n_options), "recommended": "a", "reversible": reversible,
         "door": None if reversible else "money", "raisedAt": RAISED, "raisedBy": "factory",
         "deadline": deadline if reversible else None}
    d.update(over)
    return d


def fcntl_held(directory) -> bool:
    """Whether another holder has the backlog's write lock on `directory`."""
    import fcntl
    fd = os.open(directory, os.O_RDONLY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


def block(*lines, day=DAY):
    return "\n".join([OPEN.format(day), *lines, CLOSE])


class Disk(unittest.TestCase):
    """A backlog on disk whose items wait at decide, as the screen leaves
    them. Every operator action is called under the write lock, as its
    callers make it."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name).resolve()
        self.path = self.root / "docs" / "backlog" / "product-backlog.json"
        core.init(self.path)
        self.set_mode("report")
        self._machine = os.environ.get(machine.ENV)
        os.environ[machine.ENV] = str(self.root / "machine")    # status reads the meter
        temporary_work_dir(self)     # every test that ticks: never the real work folders

    def tearDown(self):
        if self._machine is None:
            os.environ.pop(machine.ENV, None)
        else:
            os.environ[machine.ENV] = self._machine
        self._dir.cleanup()

    def set_mode(self, mode, drawings=None):
        cfg = store.load_config(self.path)
        cfg["stages"]["questions"]["mode"] = mode
        if drawings is not None:
            cfg["stages"]["wireframe"]["mode"] = drawings
        store.save_config(self.path, cfg)

    def put(self, decided=(), assumed=(ASSUMED,), stage="decide", review=None,
            confirmed=None, description="Export the weekly report.", status="new",
            screened=True, door=None, triage=None, wireframe=None):
        data = core.load(self.path)
        item = core.add_item(data, name="Export the report", description=description)
        questions = {"at": LISTED_AT, "run": QRUN, "asked": len(decided), "assumed": 1,
                     "answered": 0, "dropped": 0}
        if screened:
            questions.update(screenedAt=RAISED, screenRun=SRUN)
        obj = {"stage": stage, "stageSince": SINCE, "attempts": {"groom": 1},
               "selectedAt": store.iso(NOW - timedelta(hours=3)), "questions": questions,
               "decisions": copy.deepcopy(list(decided)),
               "assumptions": copy.deepcopy(list(assumed))}
        if review:
            obj["review"] = {"since": SINCE, "reasons": [review]}
        if confirmed:
            obj["confirmedAt"] = confirmed
        if door is not None:
            obj["triage"] = {"at": LISTED_AT, "run": "r-triage", "route": "needs-decisions",
                             "door": copy.deepcopy(door)}
        if triage is not None:
            obj["triage"] = dict({"at": LISTED_AT, "run": "r-triage",
                                  "route": "hands-off"}, **triage)
        if wireframe is not None:
            obj["wireframe"] = copy.deepcopy(wireframe)
        core.set_factory(data, item["id"], obj)
        if status != "new":
            core.edit_item(data, item["id"], status=status)
        core.save(self.path, data)
        return item["id"]

    def item(self, item_id):
        return core.get_item(core.load(self.path), item_id)

    def obj(self, item_id):
        return self.item(item_id).get("factory")

    def decision(self, item_id, decision_id="Q1"):
        return next(d for d in self.obj(item_id)["decisions"] if d["id"] == decision_id)

    def logged(self, *kinds):
        found = [e for e in reversed(events.recent(self.path, 200))]
        for e in found:
            e.pop("ts", None)
        return [e for e in found if not kinds or e["type"] in kinds]

    def precedent_file(self):
        return self.path.parent / "factory" / "precedents.json"

    def doc(self):
        return precedents.load(self.path)

    def seed(self, *answers):
        """Precedents D-001... with these answers, written as the operator's."""
        doc = precedents.load(self.path)
        for text in answers:
            precedents.add(self.path, doc, "BL-009", "An older question?", text, None,
                           NOW - timedelta(days=3))

    def act(self, fn, *args, **kw):
        with core.write_lock(self.path):
            return fn(self.path, *args, **kw)

    def answer(self, item_id, decision_id="Q1", via="tab", now=LATER, **kw):
        return self.act(decisions.answer, item_id, decision_id, now, via, **kw)

    def confirm(self, item_id, via="tab", now=LATER, **kw):
        return self.act(decisions.confirm, item_id, now, via, **kw)

    def dispute(self, item_id, index=0, text="Keep it in the API module.", via="cli", now=LATER,
                **kw):
        return self.act(decisions.dispute, item_id, index, text, now, via, **kw)

    def refused(self, call, message, error=core.BacklogError):
        before = self.path.read_bytes()
        file_before = self.precedent_file().read_bytes() if self.precedent_file().exists() \
            else None
        logged = len(self.logged())
        with self.assertRaises(error) as caught:
            call()
        self.assertIn(message, str(caught.exception))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.precedent_file().read_bytes()
                         if self.precedent_file().exists() else None, file_before)
        self.assertEqual(len(self.logged()), logged)
        return caught.exception


class AnswerTest(Disk):
    def test_an_option_settles_its_decision_and_becomes_a_precedent(self):
        a = self.put([waiting_decision(1), waiting_decision(2)])
        result = self.answer(a, "Q1", option="b", note="CSV is what sales open.")
        self.assertEqual(self.decision(a)["answer"], {
            "option": "b", "by": "operator", "via": "tab", "at": AT,
            "note": "CSV is what sales open.", "matched": False, "precedent": "D-001"})
        obj = self.obj(a)
        self.assertEqual((obj["stage"], obj["stageSince"]), ("decide", SINCE))
        self.assertNotIn("confirmedAt", obj)
        self.assertNotIn("answer", self.decision(a, "Q2"))
        self.assertEqual(self.item(a)["description"], "Export the weekly report.")
        self.assertEqual(self.doc()["precedents"], [{
            "id": "D-001", "at": AT, "item": a, "question": "Which format does export 1 use?",
            "answer": "Option b. The build does b.", "note": "CSV is what sales open.",
            "retiredAt": None}])
        self.assertEqual(self.logged(), [
            {"type": "decision-settled", "item": a, "decision": "Q1", "by": "operator",
             "via": "tab", "option": "b", "matched": False, "precedent": "D-001"},
            {"type": "precedent-added", "precedent": "D-001", "item": a, "decision": "Q1"}])
        self.assertEqual(result, {"item": a, "decision": "Q1", "stage": "decide",
                                  "summary": "Q1 answered, now at decide",
                                  "line": f"factory: {a} Q1 answered, now at decide"})

    def test_the_last_open_decision_answered_moves_the_item_to_build_with_the_sections(self):
        for mode in ("report", "on", "off"):
            with self.subTest(mode=mode):
                self.set_mode(mode)
                a = self.put([waiting_decision(1)], assumed=[ASSUMED, CITED])
                result = self.answer(a, option="a")
                obj = self.obj(a)
                self.assertEqual((obj["stage"], obj["stageSince"], obj["confirmedAt"]),
                                 ("build", AT, AT))
                self.assertIs(self.decision(a)["answer"]["matched"], True)
                self.assertEqual(self.item(a)["description"], "Export the weekly report.\n\n"
                                 + block(
                    "Decisions:",
                    "- Which format does export 1 use? Answer: Option a. The build does a. (you)",
                    "Assumptions:",
                    "- Where does the export live? Assumed: Beside the report module. "
                    "(no source)",
                    "- Who sees it? Assumed: Admins only. (file src/auth.py)"))
                moved = self.logged("stage-advanced")[-1]
                self.assertEqual(moved, {"type": "stage-advanced", "item": a, "stage": "decide",
                                         "to": "build", "by": "tab"})
                self.assertEqual(result["line"], f"factory: {a} Q1 answered, now at build")

    def test_the_sections_go_inside_a_brief_block_already_there(self):
        brief = block("Acceptance:", "- It exports.", day="2026-12-18")
        a = self.put([waiting_decision(1)], description="Export it.\n\n" + brief)
        self.answer(a, option="a")
        self.assertEqual(self.item(a)["description"], "Export it.\n\n" + block(
            "Acceptance:", "- It exports.", "Decisions:",
            "- Which format does export 1 use? Answer: Option a. The build does a. (you)",
            "Assumptions:",
            "- Where does the export live? Assumed: Beside the report module. (no source)",
            day="2026-12-18"))

    def test_a_review_card_keeps_the_item_at_decide_though_nothing_is_open(self):
        a = self.put([waiting_decision(1)], review="groom-report")
        result = self.answer(a, option="a")
        obj = self.obj(a)
        self.assertEqual((obj["stage"], obj["confirmedAt"]), ("decide", AT))
        self.assertEqual(obj["review"]["reasons"], ["groom-report"])
        self.assertEqual(self.item(a)["description"], "Export the weekly report.")
        self.assertEqual(result["stage"], "decide")

    def test_a_written_answer_is_one_line_and_never_matches(self):
        a = self.put([waiting_decision(1)])
        self.answer(a, text="  Use\nParquet,\tplease  ")
        answer = self.decision(a)["answer"]
        self.assertEqual(answer, {"text": "Use Parquet, please", "by": "operator", "via": "tab",
                                  "at": AT, "matched": False, "precedent": "D-001"})
        self.assertEqual(self.doc()["precedents"][0]["answer"], "Use Parquet, please")
        settled = self.logged("decision-settled")[0]
        self.assertNotIn("option", settled)
        self.assertIs(settled["matched"], False)

    def test_no_recommendation_means_no_matched(self):
        a = self.put([waiting_decision(1, recommended=None)])
        self.answer(a, option="b")
        self.assertNotIn("matched", self.decision(a)["answer"])
        self.assertNotIn("matched", self.logged("decision-settled")[0])

    def test_without_a_precedent_none_is_written(self):
        a = self.put([waiting_decision(1)])
        self.answer(a, option="a", precedent=False)
        self.assertNotIn("precedent", self.decision(a)["answer"])
        self.assertFalse(self.precedent_file().exists())
        self.assertEqual(self.logged("precedent-added"), [])
        self.assertNotIn("precedent", self.logged("decision-settled")[0])

    def test_a_suggestion_is_named_in_the_event(self):
        a = self.put([waiting_decision(1, suggested={"precedent": "D-001", "option": "b",
                                                     "fits": True})])
        self.answer(a, option="b")
        self.assertEqual(self.logged("decision-settled")[0]["suggested"], "b")

    def test_a_one_way_door_is_answered_in_the_tab_or_the_cli(self):
        a = self.put([waiting_decision(1, reversible=False)])
        self.answer(a, option="a", via="cli")
        self.assertEqual(self.decision(a)["answer"]["via"], "cli")
        self.assertEqual(self.obj(a)["stage"], "build")

    def test_telegram_answers_a_reversible_decision_with_an_option(self):
        a = self.put([waiting_decision(1)])
        self.answer(a, option="b", via="telegram", digest=decisions.digest(waiting_decision(1)))
        self.assertEqual(self.decision(a)["answer"]["via"], "telegram")

    def test_a_changed_answer_retires_the_old_precedent_and_rewrites_the_brief(self):
        first = waiting_decision(1, answer={"option": "a", "by": "operator", "via": "tab",
                                            "at": RAISED, "matched": True,
                                            "precedent": "D-001"})
        description = "Export it.\n\n" + block(
            "Decisions:",
            "- Which format does export 1 use? Answer: Option a. The build does a. (you)",
            "Assumptions:",
            "- Where does the export live? Assumed: Beside the report module. (no source)")
        a = self.put([first], stage="build", confirmed=RAISED, description=description)
        precedents.add(self.path, self.doc(), a, "Which format does export 1 use?",
                       "Option a. The build does a.", None, NOW)
        result = self.answer(a, option="b", via="cli")
        self.assertEqual(self.decision(a)["answer"], {
            "option": "b", "by": "operator", "via": "cli", "at": AT, "matched": False,
            "precedent": "D-002"})
        obj = self.obj(a)
        self.assertEqual((obj["stage"], obj["stageSince"], obj["confirmedAt"]),
                         ("build", SINCE, RAISED))
        self.assertIn("Answer: Option b. The build does b. (you)",
                      self.item(a)["description"])
        self.assertNotIn("Option a.", self.item(a)["description"])
        doc = self.doc()
        self.assertEqual([(p["id"], p["retiredAt"]) for p in doc["precedents"]],
                         [("D-001", AT), ("D-002", None)])
        self.assertEqual(self.logged(), [
            {"type": "decision-settled", "item": a, "decision": "Q1", "by": "operator",
             "via": "cli", "option": "b", "matched": False, "precedent": "D-002",
             "changed": True},
            {"type": "precedent-added", "precedent": "D-002", "item": a, "decision": "Q1"},
            {"type": "precedent-retired", "precedent": "D-001", "by": "cli", "item": a,
             "decision": "Q1"}])
        self.assertEqual(result["line"], f"factory: {a} Q1 answer changed, now at build")

    def test_changing_a_default_or_a_precedents_answer_retires_nothing(self):
        self.seed("Option a. The build does a.")
        for old in ({"option": "a", "by": "default", "at": RAISED},
                    {"option": "a", "by": "precedent", "at": RAISED, "precedent": "D-001"}):
            with self.subTest(by=old["by"]):
                a = self.put([waiting_decision(1, answer=old)], stage="build", confirmed=RAISED)
                self.answer(a, option="b", precedent=False)
                self.assertIsNone(precedents.get(self.doc(), "D-001")["retiredAt"])
        self.assertEqual(self.logged("precedent-retired"), [])

    def test_a_changed_answer_naming_a_precedent_that_is_gone_or_retired_is_fine(self):
        self.seed("Option a. The build does a.")
        precedents.retire(self.path, "D-001", NOW)
        for pid in ("D-001", "D-007"):
            with self.subTest(pid=pid):
                old = {"option": "a", "by": "operator", "via": "tab", "at": RAISED,
                       "precedent": pid}
                a = self.put([waiting_decision(1, answer=old)], stage="build", confirmed=RAISED)
                self.answer(a, option="b", precedent=False)
                self.assertEqual(self.decision(a)["answer"]["option"], "b")
        self.assertEqual(self.logged("precedent-retired"), [])

    def test_a_precedents_file_that_cannot_be_read_saves_the_answer_without_one(self):
        self.precedent_file().parent.mkdir(parents=True, exist_ok=True)
        self.precedent_file().write_text("{ not json")
        a = self.put([waiting_decision(1)])
        with self.assertRaises(intake.PartlyDone) as caught:
            self.answer(a, option="a")
        self.assertIn("the answer is saved, but no precedent was kept", str(caught.exception))
        self.assertEqual(caught.exception.line, f"factory: {a} Q1 answered, now at build")
        self.assertNotIn("precedent", self.decision(a)["answer"])
        self.assertEqual(self.obj(a)["stage"], "build")
        self.assertEqual(self.precedent_file().read_text(), "{ not json")
        self.assertEqual([e["type"] for e in self.logged()],
                         ["decision-settled", "stage-advanced"])

    def test_a_reserve_that_cannot_be_written_saves_the_answer_without_a_precedent(self):
        self.seed("CSV.")
        before = self.precedent_file().read_bytes()
        a = self.put([waiting_decision(1), waiting_decision(2)])
        with mock.patch.object(precedents.store, "write_json",
                               side_effect=OSError("disk full")):
            with self.assertRaises(intake.PartlyDone) as caught:
                self.answer(a, option="a")
        self.assertIn("the answer is saved, but no precedent was kept", str(caught.exception))
        self.assertIn("disk full", str(caught.exception))
        self.assertEqual(caught.exception.line, f"factory: {a} Q1 answered, now at decide")
        self.assertEqual(self.decision(a)["answer"]["option"], "a")
        self.assertNotIn("precedent", self.decision(a)["answer"])
        self.assertEqual(self.precedent_file().read_bytes(), before)
        self.assertNotIn("precedent", self.logged("decision-settled")[0])
        self.assertEqual(self.logged("precedent-added"), [])

    def test_a_precedent_that_cannot_be_written_after_the_save_burns_its_id(self):
        a = self.put([waiting_decision(1), waiting_decision(2)])
        with mock.patch.object(precedents, "add",
                               side_effect=core.BacklogError("could not write precedents.json")):
            with self.assertRaises(intake.PartlyDone) as caught:
                self.answer(a, "Q1", option="a")
        self.assertIn("the answer is saved, but no precedent was kept", str(caught.exception))
        self.assertEqual(caught.exception.line, f"factory: {a} Q1 answered, now at decide")
        # The row names a reserved id that was never written: it stays unknown.
        self.assertEqual(self.decision(a)["answer"]["precedent"], "D-001")
        self.assertEqual(self.doc(), {"version": 1, "counter": 1, "precedents": []})
        self.assertNotIn("precedent", self.logged("decision-settled")[0])
        self.assertEqual(self.logged("precedent-added"), [])
        # The next answer gets another id, never the burned one.
        self.answer(a, "Q2", option="b")
        self.assertEqual(self.decision(a, "Q2")["answer"]["precedent"], "D-002")
        self.assertEqual([p["id"] for p in self.doc()["precedents"]], ["D-002"])
        # Changing the first answer leaves the second's precedent in force.
        self.answer(a, "Q1", option="b")
        doc = self.doc()
        self.assertIsNone(precedents.get(doc, "D-002")["retiredAt"])
        self.assertEqual(self.decision(a)["answer"]["precedent"], "D-003")
        self.assertEqual(self.logged("precedent-retired"), [])
        self.assertEqual(doc["counter"], 3)

    def test_a_changed_answer_never_retires_another_items_or_questions_precedent(self):
        a = self.put([waiting_decision(1)])
        # D-001: another item (BL-009), the SAME question: only the item tells it apart.
        precedents.add(self.path, self.doc(), "BL-009", "Which format does export 1 use?",
                       "Option a. The build does a.", None, NOW - timedelta(days=3))
        # D-002: the same item, another question: only the question tells it apart.
        precedents.add(self.path, self.doc(), a, "Another question?", "Yes.", None, NOW)
        for pid in ("D-001", "D-002"):
            with self.subTest(pid=pid):
                old = {"option": "a", "by": "operator", "via": "tab", "at": RAISED,
                       "precedent": pid}
                b = self.put([waiting_decision(1, answer=old)], stage="build",
                             confirmed=RAISED)
                if pid == "D-002":
                    data = core.load(self.path)
                    b = a                               # same item, another question
                    obj = core.get_item(data, a)["factory"]
                    obj["decisions"][0]["answer"] = old
                    core.set_factory(data, a, obj)
                    core.save(self.path, data)
                self.answer(b, option="b", precedent=False)
        self.assertEqual([p["retiredAt"] for p in self.doc()["precedents"]], [None, None])
        self.assertEqual(self.logged("precedent-retired"), [])

    def test_a_row_core_refuses_with_its_precedent_id_reserves_nothing(self):
        # The trial row carries the id the precedent will take, so a row just
        # under its size limit is refused before the counter is written.
        a = self.put([waiting_decision(1)])
        real = core.set_factory

        def set_factory(data, item_id, obj, *args, **kw):
            for d in obj.get("decisions") or []:
                if "precedent" in (d.get("answer") or {}):
                    raise core.BacklogError("cannot set factory state: items[0].factory: "
                                            "must be at most 65536 bytes")
            return real(data, item_id, obj, *args, **kw)
        with mock.patch.object(core, "set_factory", side_effect=set_factory):
            self.refused(lambda: self.answer(a, option="a"), "must be at most 65536 bytes")
        self.assertFalse(self.precedent_file().exists())
        self.answer(a, option="a")
        self.assertEqual(self.decision(a)["answer"]["precedent"], "D-001")

    def test_a_stale_since_or_digest_changes_nothing(self):
        a = self.put([waiting_decision(1)])
        self.refused(lambda: self.answer(a, option="a", since="2026-01-01T00:00:00Z"),
                     "changed since you looked", intake.Changed)
        self.refused(lambda: self.answer(a, option="a", digest="00000000"),
                     "this question was replaced", intake.Changed)
        self.answer(a, option="a", since=SINCE, digest=decisions.digest(waiting_decision(1)))
        self.assertEqual(self.obj(a)["stage"], "build")

    def test_refusals(self):
        a = self.put([waiting_decision(1), waiting_decision(2, reversible=False),
                      waiting_decision(3, options=[], recommended=None)])
        groomed = self.put([waiting_decision(1)], stage="groom")
        shipped = self.put([waiting_decision(1)], status="shipped")
        data = core.load(self.path)
        outside = core.add_item(data, name="Outside")["id"]
        core.save(self.path, data)
        cases = [
            (dict(item_id=a, option="a", via="email"), "via must be one of tab, cli, telegram"),
            (dict(item_id=a), "exactly one of an option and a written answer"),
            (dict(item_id=a, option="a", text="CSV"),
             "exactly one of an option and a written answer"),
            (dict(item_id=a, option="z"), "Q1 has no option 'z'"),
            (dict(item_id=a, decision_id="Q3", option="a"), "takes a written answer"),
            (dict(item_id=a, decision_id="Q9", option="a"), "has no decision Q9"),
            (dict(item_id=outside, option="a"), "is not in the factory"),
            (dict(item_id=groomed, option="a"), "is at groom"),
            (dict(item_id=shipped, option="a"), "is already shipped"),
            (dict(item_id=a, text=" \n "), "answer: must not be empty"),
            (dict(item_id=a, text="x" * 1001), "answer: must be at most 1000 characters"),
            (dict(item_id=a, text="red\x1b[31m"), "answer: must be a single line"),
            (dict(item_id=a, text="nul\x00"), "answer: must be a single line"),
            (dict(item_id=a, text="use ``` here"), "answer: must not contain a code fence"),
            (dict(item_id=a, option="a", note="n" * 501), "note: must be at most 500"),
            (dict(item_id=a, option="a", note="a\x07bell"), "note: must be a single line"),
            (dict(item_id=a, decision_id="Q2", option="a", via="telegram"),
             "a one-way door is answered in the Decisions tab or the CLI"),
            (dict(item_id=a, text="CSV", via="telegram"),
             "a written answer is given in the Decisions tab or the CLI"),
            (dict(item_id=a, option="a", precedent="yes"), "precedent must be true or false"),
        ]
        for kw, message in cases:
            with self.subTest(message=message):
                self.refused(lambda: self.answer(**kw), message)

    def test_a_text_at_its_limit_is_kept_whole(self):
        a = self.put([waiting_decision(1)])
        self.answer(a, text="x" * 1000, note="n" * 500)
        answer = self.decision(a)["answer"]
        self.assertEqual((len(answer["text"]), len(answer["note"])), (1000, 500))


class ExpectOpenTest(Disk):
    """answer(..., expect_open=True): the tab's click on a card that showed the
    decision open never replaces an answer given elsewhere since."""

    OLD = {"option": "a", "by": "operator", "via": "telegram", "at": RAISED, "matched": True,
           "precedent": "D-001"}

    def test_an_answered_decision_is_refused_and_nothing_is_written(self):
        self.seed("Option a. The build does a.")        # the file exists: a reserve would show
        a = self.put([waiting_decision(1, answer=self.OLD), waiting_decision(2)])
        counter = self.doc()["counter"]
        error = self.refused(lambda: self.answer(a, option="b", expect_open=True),
                             f"{a} Q1 was already answered by you via telegram at {RAISED}",
                             intake.AlreadyAnswered)
        self.assertIsInstance(error, intake.Changed)
        self.assertEqual(self.doc()["counter"], counter)          # no id reserved
        self.assertEqual(self.decision(a)["answer"], self.OLD)

    def test_the_wording_names_a_default_and_a_precedent(self):
        for old, who in (({"option": "a", "by": "default", "at": RAISED},
                          "the default at the deadline"),
                         ({"option": "a", "by": "precedent", "at": RAISED, "precedent": "D-004"},
                          "precedent D-004")):
            with self.subTest(by=old["by"]):
                a = self.put([waiting_decision(1, answer=old)], stage="build", confirmed=RAISED)
                self.refused(lambda: self.answer(a, text="Parquet", expect_open=True),
                             f"{a} Q1 was already answered by {who} at {RAISED}",
                             intake.AlreadyAnswered)

    def test_an_open_decision_is_answered_as_before(self):
        a = self.put([waiting_decision(1), waiting_decision(2)])
        result = self.answer(a, option="b", expect_open=True)
        self.assertEqual(self.decision(a)["answer"]["option"], "b")
        self.assertEqual(result["summary"], "Q1 answered, now at decide")

    def test_by_default_an_answer_is_replaced(self):
        a = self.put([waiting_decision(1, answer=self.OLD)], stage="build", confirmed=RAISED)
        result = self.answer(a, option="b", via="cli")
        self.assertEqual(self.decision(a)["answer"]["option"], "b")
        self.assertEqual(result["summary"], "Q1 answer changed, now at build")

    def test_a_refused_since_is_still_checked_first(self):
        a = self.put([waiting_decision(1, answer=self.OLD)])
        error = self.refused(lambda: self.answer(a, option="b", expect_open=True, since="x"),
                             "changed since you looked", intake.Changed)
        self.assertNotIsInstance(error, intake.AlreadyAnswered)


class ConfirmTest(Disk):
    def test_continue_moves_an_item_with_nothing_to_ask_to_build(self):
        a = self.put([])
        result = self.confirm(a)
        obj = self.obj(a)
        self.assertEqual((obj["stage"], obj["stageSince"], obj["confirmedAt"]),
                         ("build", AT, AT))
        self.assertEqual(self.item(a)["description"], "Export the weekly report.\n\n" + block(
            "Decisions:", "- none", "Assumptions:",
            "- Where does the export live? Assumed: Beside the report module. (no source)"))
        self.assertEqual(self.logged(), [{"type": "stage-advanced", "item": a,
                                          "stage": "decide", "to": "build", "by": "tab"}])
        self.assertEqual(result, {"item": a, "stage": "build", "summary": "confirmed, now at build",
                                  "line": f"factory: {a} confirmed, now at build"})

    def test_continue_after_every_decision_is_settled_by_a_precedent(self):
        settled = waiting_decision(1, answer={"option": "a", "by": "precedent", "at": RAISED,
                                              "precedent": "D-001"})
        a = self.put([settled], assumed=[])
        self.confirm(a, via="cli", since=SINCE)
        self.assertEqual(self.obj(a)["stage"], "build")
        self.assertIn("(precedent D-001)", self.item(a)["description"])

    def test_an_unscreened_item_is_told_the_way_out(self):
        unscreened = self.put([], screened=False)
        with self.assertRaises(core.BacklogError) as ctx:
            self.confirm(unscreened)
        self.assertEqual(str(ctx.exception),
                         f"{unscreened} has not been screened for questions yet: put it at "
                         f"questions to have it screened, or at build: `factory set-stage "
                         f"{shlex.quote(str(self.path.resolve()))} {unscreened} questions`")

    def test_the_way_out_pastes_from_a_folder_with_a_space(self):
        self.path = self.root / "My Project" / "docs" / "backlog" / "product-backlog.json"
        core.init(self.path)
        unscreened = self.put([], screened=False)
        with self.assertRaises(core.BacklogError) as ctx:
            self.confirm(unscreened)
        command = str(ctx.exception).split("`")[1]
        self.assertEqual(shlex.split(command),
                         ["factory", "set-stage", str(self.path.resolve()), unscreened,
                          "questions"])

    def test_refusals(self):
        busy = self.put([waiting_decision(1)])
        built = self.put([], stage="build")
        unscreened = self.put([], screened=False)
        carded = self.put([], review="groom-report")
        cases = [
            (busy, {}, "has 1 open decision"),
            (built, {}, "is at build"),
            (unscreened, {}, "has not been screened"),
            (carded, {}, "waits for a review"),
            (busy, {"via": "fax"}, "via must be one of"),
        ]
        for item_id, kw, message in cases:
            with self.subTest(message=message):
                self.refused(lambda: self.confirm(item_id, **kw), message)
        self.refused(lambda: self.confirm(carded, since="2026-01-01T00:00:00Z"),
                     "changed since you looked", intake.Changed)


class DisputeTest(Disk):
    def test_a_disputed_assumption_becomes_a_decision_the_operator_settles(self):
        a = self.put([waiting_decision(1)], assumed=[ASSUMED, CITED])
        result = self.dispute(a, 0, note="The API owns exports.")
        obj = self.obj(a)
        self.assertEqual(obj["assumptions"], [CITED])
        self.assertEqual(obj["decisions"][1], {
            "id": "Q2", "question": "Where does the export live?",
            "context": "The factory assumed: Beside the report module.", "options": [],
            "reversible": True, "raisedAt": AT, "raisedBy": "operator", "deadline": None,
            "answer": {"text": "Keep it in the API module.", "by": "operator", "via": "cli",
                       "at": AT, "note": "The API owns exports.", "precedent": "D-001"}})
        self.assertEqual(obj["stage"], "decide")           # Q1 is still open
        self.assertEqual(self.doc()["precedents"][0]["question"], "Where does the export live?")
        self.assertEqual(self.doc()["precedents"][0]["answer"], "Keep it in the API module.")
        self.assertEqual(self.logged(), [
            {"type": "decision-settled", "item": a, "decision": "Q2", "by": "operator",
             "via": "cli", "precedent": "D-001", "disputed": True},
            {"type": "precedent-added", "precedent": "D-001", "item": a, "decision": "Q2"}])
        self.assertEqual(result["line"],
                         f"factory: {a} assumption 1 is now Q2, answered, now at decide")
        self.assertEqual(result["summary"], "assumption 1 is now Q2, answered, now at decide")

    def test_a_disputed_assumption_keeps_its_detail_and_loses_what_it_said(self):
        a = self.put([], assumed=[dict(ASSUMED, detail="In `src/report.py`?",
                                       says="The export sits beside the report.",
                                       notice="engineering")])
        self.dispute(a, 0, precedent=False)
        decision = self.decision(a, "Q1")
        self.assertEqual(decision["detail"], "In `src/report.py`?")
        self.assertEqual({"says", "notice"} & set(decision), set())

    def test_a_dispute_with_nothing_open_moves_the_item_on(self):
        a = self.put([], assumed=[ASSUMED])
        self.dispute(a, 0, precedent=False)
        obj = self.obj(a)
        self.assertEqual((obj["stage"], obj["confirmedAt"]), ("build", AT))
        self.assertEqual(self.item(a)["description"], "Export the weekly report.\n\n" + block(
            "Decisions:",
            "- Where does the export live? Answer: Keep it in the API module. (you)",
            "Assumptions:", "- none"))
        self.assertFalse(self.precedent_file().exists())

    def test_a_dispute_at_build_rewrites_the_sections(self):
        settled = waiting_decision(1, answer={"option": "a", "by": "operator", "via": "tab",
                                              "at": RAISED})
        description = "Export it.\n\n" + block(
            "Decisions:",
            "- Which format does export 1 use? Answer: Option a. The build does a. (you)",
            "Assumptions:",
            "- Where does the export live? Assumed: Beside the report module. (no source)")
        a = self.put([settled], stage="build", confirmed=RAISED, description=description)
        self.dispute(a, 0)
        self.assertEqual(self.item(a)["description"], "Export it.\n\n" + block(
            "Decisions:",
            "- Which format does export 1 use? Answer: Option a. The build does a. (you)",
            "- Where does the export live? Answer: Keep it in the API module. (you)",
            "Assumptions:", "- none"))
        self.assertEqual(self.obj(a)["stageSince"], SINCE)

    def test_the_context_is_cut_to_its_limit(self):
        long = dict(ASSUMED, answer="w" * core.ENTRY_ANSWER_MAX)
        a = self.put([], assumed=[long])
        self.dispute(a, 0)
        context = self.decision(a, "Q1")["context"]
        self.assertEqual(len(context), core.CONTEXT_MAX)
        self.assertTrue(context.startswith("The factory assumed: www"))

    def test_a_dispute_on_an_item_with_a_door_is_a_one_way_door(self):
        a = self.put([waiting_decision(1, reversible=False)], assumed=[ASSUMED], door=DOOR)
        self.dispute(a, 0)
        d = self.decision(a, "Q2")
        self.assertEqual((d["reversible"], d["door"], d["deadline"]), (False, "money", None))
        self.assertEqual(d["answer"]["text"], "Keep it in the API module.")

    def test_a_dispute_follows_a_door_found_on_the_item_today(self):
        a = self.put([], assumed=[ASSUMED], description="Charge the invoice weekly.")
        self.dispute(a, 0, via="tab")
        d = self.decision(a, "Q1")
        self.assertEqual((d["reversible"], d["door"]), (False, "money"))

    def test_a_dispute_without_a_door_stays_reversible(self):
        a = self.put([], assumed=[ASSUMED])
        self.dispute(a, 0)
        d = self.decision(a, "Q1")
        self.assertIs(d["reversible"], True)
        self.assertNotIn("door", d)

    def test_the_new_id_follows_the_highest(self):
        a = self.put([waiting_decision(1), waiting_decision(4)])
        self.dispute(a, 0)
        self.assertEqual([d["id"] for d in self.obj(a)["decisions"]], ["Q1", "Q4", "Q5"])

    def test_refusals(self):
        a = self.put([waiting_decision(1)], assumed=[ASSUMED])
        full = self.put([waiting_decision(12)], assumed=[ASSUMED])
        cases = [
            (a, dict(index=1), "has no assumption 2"),
            (a, dict(index=-1), "has no assumption 0"),
            (a, dict(index=True), "index must be a whole number"),
            (a, dict(text=""), "answer: must not be empty"),
            (a, dict(via="telegram"),
             "a written answer is given in the Decisions tab or the CLI"),
            (full, dict(), "no room for another decision"),
            (a, dict(since="2026-01-01T00:00:00Z"), "changed since you looked"),
        ]
        for item_id, kw, message in cases:
            with self.subTest(message=message):
                self.refused(lambda: self.dispute(item_id, **kw), message)


class StartedBuildingTest(Disk):
    """Decision 14: an answer changed after the build started is refused,
    and the message names the way: send back, or set-stage decide."""

    BLOCKED = {"at": RAISED, "run": "r-build", "outcome": "blocked", "model": "opus",
               "blocked": {"question": "Which file?", "tried": "Both."}}
    REWORK = {"count": 1, "from": "verify", "at": RAISED, "evidence": "tests failed"}

    def at_build(self, **records):
        a = self.put([waiting_decision(1, answer={"option": "a", "by": "operator",
                                                  "via": "tab", "at": RAISED})],
                     stage="build", confirmed=RAISED)
        if records:
            data = core.load(self.path)
            core.set_factory(data, a, dict(self.obj(a), **records))
            core.save(self.path, data)
        return a

    def message(self, item_id):
        return (f"{item_id} has started building. To change this answer, send the item back "
                "with a note once its pull request is up, or put it back with: factory "
                f"set-stage {shlex.quote(str(self.path))} {item_id} decide")

    def test_before_the_build_started_an_answer_and_a_dispute_are_allowed(self):
        a = self.at_build()
        self.answer(a, option="b", precedent=False)
        self.assertEqual(self.decision(a)["answer"]["option"], "b")
        self.dispute(a, precedent=False)
        self.assertEqual(self.obj(a)["assumptions"], [])

    def test_a_work_folder_that_cannot_be_read_is_a_clear_refusal(self):
        import factory_build
        a = self.at_build()
        denied = PermissionError(13, "Permission denied", str(self.path.parent / "work" / a))
        with mock.patch.object(factory_build.ws, "exists", side_effect=denied):
            self.refused(lambda: self.answer(a, option="b"),
                         f"could not tell whether {a}'s build started: [Errno 13] Permission "
                         f"denied: '\u2026/{a}'")
            self.refused(lambda: self.dispute(a), f"could not tell whether {a}'s build started")

    def test_once_it_started_both_are_refused_and_the_row_is_unchanged(self):
        for name, records in (("a build record", {"build": self.BLOCKED}),
                              ("a rework record", {"rework": self.REWORK}),
                              ("its work folder", {})):
            with self.subTest(started=name):
                a = self.at_build(**records)
                if not records:
                    store.item_work_dir(self.path, a).mkdir(parents=True)
                self.refused(lambda: self.answer(a, option="b"), self.message(a))
                self.refused(lambda: self.dispute(a), self.message(a))

    def test_the_path_in_the_message_is_quoted(self):
        folder = self.root / "a project" / "docs" / "backlog"
        folder.mkdir(parents=True)
        self.path = folder / "product-backlog.json"
        core.init(self.path)
        a = self.at_build(build=self.BLOCKED)
        with self.assertRaises(core.BacklogError) as caught:
            self.answer(a, option="b")
        self.assertIn(f"factory set-stage '{self.path}' {a} decide", str(caught.exception))

    def test_an_item_at_decide_is_not_refused_for_its_records(self):
        a = self.put([waiting_decision(1)])
        data = core.load(self.path)
        core.set_factory(data, a, dict(self.obj(a), build=self.BLOCKED))
        core.save(self.path, data)
        self.answer(a, option="a", precedent=False)
        self.assertEqual(self.decision(a)["answer"]["option"], "a")


class DisputeQuestionTest(Disk):
    """dispute(..., question=...): the dispute names the assumption the operator
    looked at, so one that moved under it is never the one changed."""

    def test_a_matching_question_disputes_that_assumption(self):
        a = self.put([waiting_decision(1)], assumed=[ASSUMED, CITED])
        self.dispute(a, 1, question="Who sees it?")
        self.assertEqual(self.obj(a)["assumptions"], [ASSUMED])
        self.assertEqual(self.decision(a, "Q2")["question"], "Who sees it?")

    def test_the_question_is_compared_on_one_line(self):
        a = self.put([waiting_decision(1)], assumed=[ASSUMED])
        self.dispute(a, 0, question="  Where does the\nexport   live? ")
        self.assertEqual(self.obj(a)["assumptions"], [])

    def test_a_different_question_is_refused_and_nothing_is_written(self):
        self.seed("Something.")
        a = self.put([waiting_decision(1)], assumed=[CITED, ASSUMED])     # shifted since drawn
        self.refused(lambda: self.dispute(a, 0, question="Where does the export live?"),
                     f"{a}: the assumptions changed since you looked", intake.Changed)
        self.assertEqual(self.obj(a)["assumptions"], [CITED, ASSUMED])

    def test_an_assumption_gone_from_under_a_named_question_is_a_change(self):
        a = self.put([waiting_decision(1)], assumed=[ASSUMED])
        self.refused(lambda: self.dispute(a, 1, question="Who sees it?"),
                     f"{a}: the assumptions changed since you looked", intake.Changed)
        self.refused(lambda: self.dispute(a, 1), f"{a} has no assumption 2")

    def test_a_question_that_is_not_a_string_is_refused(self):
        a = self.put([waiting_decision(1)], assumed=[ASSUMED])
        self.refused(lambda: self.dispute(a, 0, question=7), "question must be a string")

    def test_without_a_question_the_index_alone_decides(self):
        a = self.put([waiting_decision(1)], assumed=[CITED, ASSUMED])
        self.dispute(a, 0)
        self.assertEqual(self.obj(a)["assumptions"], [ASSUMED])


class RetireTest(Disk):
    def test_retire_keeps_the_precedent_out_of_force(self):
        self.seed("CSV.", "Parquet.")
        result = self.act(decisions.retire, "D-001", LATER, "cli")
        self.assertEqual(result["line"], "factory: precedent D-001 retired")
        self.assertEqual(result["precedent"]["retiredAt"], AT)
        self.assertEqual([p["id"] for p in precedents.in_force(self.doc())], ["D-002"])
        self.assertEqual(self.logged(), [{"type": "precedent-retired", "precedent": "D-001",
                                          "by": "cli"}])

    def test_an_unknown_or_retired_precedent_is_refused(self):
        self.seed("CSV.")
        self.act(decisions.retire, "D-001", LATER, "cli")
        for pid, message in (("D-001", "already retired"), ("D-004", "no precedent D-004")):
            with self.subTest(pid=pid):
                self.refused(lambda: self.act(decisions.retire, pid, LATER, "cli"), message)


class DigestTest(unittest.TestCase):
    def test_eight_hex_characters_over_the_question_the_options_and_raised_at(self):
        d = waiting_decision(1)
        value = decisions.digest(d)
        self.assertRegex(value, r"^[0-9a-f]{8}$")
        self.assertEqual(decisions.digest(copy.deepcopy(d)), value)
        same = dict(d, context="Other.", deadline=store.iso(LATER),
                    answer={"option": "a", "by": "default", "at": RAISED})
        self.assertEqual(decisions.digest(same), value)
        # A deadline that went (factory._staged) replaces the message too.
        changed = [dict(d, question="Another?"), dict(d, raisedAt=store.iso(LATER)),
                   dict(d, options=options(2, word="Choice")), dict(d, options=options(3)),
                   dict(d, deadline=None)]
        for other in changed:
            self.assertNotEqual(decisions.digest(other), value)


class SharesTest(unittest.TestCase):
    def test_the_two_shares_count_the_operators_first_answers(self):
        found = [
            {"type": "decision-settled", "by": "operator", "option": "a", "matched": True},
            {"type": "decision-settled", "by": "operator", "option": "b", "matched": False,
             "suggested": "b"},
            {"type": "decision-settled", "by": "operator", "matched": False, "suggested": "a"},
            {"type": "decision-settled", "by": "operator", "option": "a"},     # no recommendation
            {"type": "decision-settled", "by": "operator", "option": "a", "matched": True,
             "suggested": "a"},
            {"type": "decision-settled", "by": "operator", "option": "b", "matched": False,
             "changed": True, "suggested": "a"},                              # a change
            {"type": "decision-settled", "by": "default", "option": "a"},
            {"type": "decision-settled", "by": "precedent", "option": "a", "precedent": "D-1"},
            {"type": "review-settled", "action": "accept"}, "not an event",
        ]
        self.assertEqual(decisions.shares(found), {
            "recommended": {"agreed": 2, "total": 4}, "precedent": {"agreed": 2, "total": 3}})
        self.assertEqual(decisions.shares([]), {"recommended": {"agreed": 0, "total": 0},
                                                "precedent": {"agreed": 0, "total": 0}})


class OverdueTest(Disk):
    def test_open_reversible_decisions_past_their_deadline_on_items_at_decide(self):
        deadline = NOW + timedelta(hours=48)
        self.put([waiting_decision(1), waiting_decision(2, reversible=False),
                  waiting_decision(3, answer={"option": "a", "by": "default", "at": RAISED})])
        self.put([waiting_decision(1)], stage="build")
        data = core.load(self.path)
        self.assertEqual(decisions.overdue(data, deadline - timedelta(seconds=1), config()), 0)
        self.assertEqual(decisions.overdue(data, deadline + timedelta(seconds=1), config()), 1)


class FlaggedByTest(unittest.TestCase):
    def test_the_card_knows_the_two_names_that_are_not_a_checks(self):
        # factory_asks may not import this module: it holds the two texts itself.
        self.assertEqual((asks.FLAG_STATED, asks.FLAG_UNNAMED),
                         (decisions.STATED, decisions.UNNAMED))


class WaitsTextTest(Disk):
    """Which sentence says why an open decision waits, and what it is filled
    with. The rules are those of the deadline step (_default_due,
    _takes_defaults), but for the door check, which is the tick's."""
    AT = NOW + timedelta(hours=48)
    BEFORE = AT - timedelta(seconds=1)

    def said(self, decision, now=BEFORE, mode="on", stopped=False, when="", **put):
        """(key, text, clock) for the open decision `decision` on an item."""
        item = self.item(self.put([decision], **put))
        found = decisions.waits_text(item, item["factory"]["decisions"][0], config(mode), now,
                                     when, stopped)
        self.assertEqual(set(found), {"key", "text", "clock"})
        return found["key"], found["text"], found["clock"]

    def test_the_deadline_in_each_mode_before_and_at_it(self):
        label = "Option a"
        when = "2026-12-22 15:00 UTC"
        for mode, stopped, now, key in (
                ("on", False, self.BEFORE, "on"), ("on", True, self.BEFORE, "on"),
                ("on", False, self.AT, "on-passed"), ("on", True, self.AT, "on-stopped"),
                ("report", False, self.BEFORE, "report"), ("report", True, self.AT,
                                                           "report-passed"),
                ("off", False, self.BEFORE, "report"), ("off", False, self.AT, "report-passed")):
            with self.subTest(mode=mode, stopped=stopped, key=key):
                self.assertEqual(self.said(waiting_decision(1), now, mode, stopped),
                                 (key, asks.waits(key, label, when), True))

    def test_the_time_is_said_as_the_caller_shows_one(self):
        _key, text, _clock = self.said(waiting_decision(1), when="2026-12-22 10:00 EST")
        self.assertIn("by 2026-12-22 10:00 EST,", text)

    def test_what_takes_no_default_waits(self):
        cases = {
            "no deadline": (waiting_decision(1, deadline=None), {}),
            "put there by hand": (waiting_decision(1), {"screened": False}),
            "being worked on": (waiting_decision(1), {"stage": "build"})}
        for name, (decision, put) in cases.items():
            for mode in ("on", "report"):
                with self.subTest(name=name, mode=mode):
                    self.assertEqual(self.said(decision, self.AT, mode, **put),
                                     ("waits", asks.waits("waits"), False))
        # Exactly what the deadline step would settle, no more and no less.
        a = self.put([waiting_decision(1)])
        factory.set_stage(self.path, a, "decide", now=NOW + timedelta(hours=1))
        item = self.item(a)
        self.assertEqual(decisions.waits_text(item, item["factory"]["decisions"][0], config(),
                                              self.AT, "")["key"], "waits")

    def test_a_doubted_precedent(self):
        d = waiting_decision(1, suggested={"precedent": "D-001", "option": "b", "fits": False})
        self.assertEqual(self.said(d), ("doubted", asks.waits("doubted"), False))
        d["suggested"]["fits"] = True
        self.assertEqual(self.said(d)[0], "on")

    def test_a_door_says_why_when_the_row_says_why(self):
        one_way = waiting_decision(1, reversible=False)
        self.assertEqual(self.said(one_way, door=DOOR), (
            "door", 'This one waits for you, with no deadline: it was flagged as possibly hard '
            'to undo because of the word "invoice" in the name.', False))
        # Without a record, or with another flag's record, no cause is named.
        plain = ("door-plain", asks.waits("door-plain"), False)
        self.assertEqual(self.said(one_way), plain)
        self.assertEqual(self.said(one_way, door=dict(DOOR, name="schema")), plain)
        self.assertEqual(self.said(one_way, door=dict(DOOR, matched="")), plain)
        # A flag with no name is stored on the decision as UNNAMED.
        self.assertEqual(self.said(waiting_decision(1, reversible=False, door=decisions.UNNAMED),
                                   door=dict(DOOR, name=""))[0], "door")
        self.assertEqual(self.said(waiting_decision(1, reversible=False, door=decisions.STATED),
                                   door=DOOR),
                         ("door-stated", asks.waits("door-stated"), False))

    def test_a_door_comes_before_everything_else(self):
        for put in ({"stage": "build"}, {"screened": False}):
            self.assertEqual(self.said(waiting_decision(1, reversible=False), **put)[0],
                             "door-plain")

    def test_a_flag_on_the_row_promises_no_default(self):
        # The deadline step takes none here, and the next tick closes the
        # decision (_close_doors): saying "the factory goes with" is untrue.
        self.assertEqual(self.said(waiting_decision(1), door=DOOR)[0], "door")

    def test_a_damaged_row_raises_nothing(self):
        for value in (None, True, 0, "text", "\ud800", [], {}, [None], {"door": 5}):
            good = waiting_decision(1)
            for d in (value, dict.fromkeys(good, value), dict(good, options=value),
                      dict(good, reversible=True, deadline=value), dict(good, door=value,
                                                                       reversible=False)):
                for item in (value, {"factory": value},
                             {"factory": {"stage": "decide", "stageSince": SINCE,
                                          "questions": {"screenedAt": RAISED}, "triage": value}},
                             {"factory": {"stage": "decide", "questions": value}}):
                    with self.subTest(d=str(d)[:50], item=str(item)[:50]):
                        found = decisions.waits_text(item, d, config(), NOW, "")
                        self.assertIn(found["key"], asks.WAITS)


class TickStepTest(Disk):
    DUE = NOW + timedelta(hours=48, seconds=1)

    def step(self, now=None, state=None):
        state = state if state is not None else {"dueNoted": []}
        cfg = store.load_config(self.path)
        return decisions.tick_step(self.path, cfg, state, now or self.DUE), state

    def test_mode_on_settles_a_passed_deadline_and_moves_the_item(self):
        self.set_mode("on")
        a = self.put([waiting_decision(1)])
        early, _ = self.step(NOW + timedelta(hours=48) - timedelta(seconds=1))
        self.assertEqual(early, {"events": [], "line": None})
        self.assertNotIn("answer", self.decision(a))
        done, _ = self.step()
        due = store.iso(self.DUE)
        self.assertEqual(self.decision(a)["answer"], {"option": "a", "by": "default", "at": due})
        obj = self.obj(a)
        self.assertEqual((obj["stage"], obj["stageSince"]), ("build", due))
        self.assertNotIn("confirmedAt", obj)
        self.assertIn("(the default at the deadline)", self.item(a)["description"])
        self.assertEqual(done, {"events": [
            ["decision-settled", {"item": a, "decision": "Q1", "by": "default", "option": "a"}],
            ["stage-advanced", {"item": a, "stage": "decide", "to": "build"}]],
            "line": f"factory: 1 decision(s) settled at their deadline; {a} decide -> build"})

    def test_a_doubted_precedent_never_takes_its_default(self):
        self.set_mode("on")
        a = self.put([waiting_decision(1, suggested={"precedent": "D-001", "option": "a",
                                                     "fits": False})])
        self.assertEqual(decisions.overdue(core.load(self.path), NOW + timedelta(days=30),
                                           store.load_config(self.path)), 0)
        done, _ = self.step(NOW + timedelta(days=30))
        self.assertEqual(done, {"events": [], "line": None})
        self.assertNotIn("answer", self.decision(a))
        self.answer(a, option="a", via="telegram", now=self.DUE)
        self.assertEqual(self.decision(a)["answer"]["via"], "telegram")

    def test_a_one_way_door_never_takes_its_default(self):
        self.set_mode("on")
        a = self.put([waiting_decision(1, reversible=False)])
        done, _ = self.step(NOW + timedelta(days=30))
        self.assertEqual(done, {"events": [], "line": None})
        self.assertNotIn("answer", self.decision(a))

    def test_an_item_with_another_open_decision_stays(self):
        self.set_mode("on")
        late = store.iso(NOW + timedelta(hours=96))
        a = self.put([waiting_decision(1), waiting_decision(2, deadline=late)])
        done, _ = self.step()
        self.assertEqual(done["line"], "factory: 1 decision(s) settled at their deadline")
        self.assertEqual(self.obj(a)["stage"], "decide")
        self.assertNotIn("answer", self.decision(a, "Q2"))

    def test_mode_on_moves_an_item_with_nothing_open_unless_a_review_waits(self):
        self.set_mode("on")
        a = self.put([])
        carded = self.put([], review="groom-report")
        done, _ = self.step(NOW)
        self.assertEqual(done["line"], f"factory: {a} decide -> build")
        self.assertEqual((self.obj(a)["stage"], self.obj(carded)["stage"]), ("build", "decide"))

    def test_mode_report_applies_nothing_and_logs_a_passed_deadline_once(self):
        a = self.put([waiting_decision(1), waiting_decision(2, reversible=False)])
        before = self.path.read_bytes()
        done, state = self.step()
        key = f"{a}:Q1:{decisions.digest(waiting_decision(1))}"
        self.assertEqual(done, {"events": [["decision-due", {
            "item": a, "decision": "Q1", "option": "a", "deadline": DEADLINE}]], "line": None})
        self.assertEqual(state["dueNoted"], [key])
        again, state = self.step(self.DUE + timedelta(minutes=10), state)
        self.assertEqual(again, {"events": [], "line": None})
        self.assertEqual(state["dueNoted"], [key])
        self.assertEqual(self.path.read_bytes(), before)

    def test_a_noted_decision_is_forgotten_once_it_is_answered(self):
        a = self.put([waiting_decision(1), waiting_decision(2)])
        _, state = self.step()
        self.assertEqual(len(state["dueNoted"]), 2)
        self.answer(a, "Q1", option="a", now=self.DUE)
        _, state = self.step(state=state)
        self.assertEqual(state["dueNoted"], [f"{a}:Q2:{decisions.digest(waiting_decision(2))}"])
        self.answer(a, "Q2", option="a", now=self.DUE)
        _, state = self.step(state=state)
        self.assertEqual(state["dueNoted"], [])

    def test_mode_report_moves_only_a_confirmed_item(self):
        confirmed = self.put([], confirmed=RAISED)
        waiting = self.put([])
        done, _ = self.step(NOW)
        self.assertEqual(done["line"], f"factory: {confirmed} decide -> build")
        self.assertEqual((self.obj(confirmed)["stage"], self.obj(waiting)["stage"]),
                         ("build", "decide"))

    def test_mode_off_does_nothing(self):
        self.set_mode("off")
        a = self.put([waiting_decision(1)])
        confirmed = self.put([], confirmed=RAISED)
        done, state = self.step(NOW + timedelta(days=30))
        self.assertEqual(done, {"events": [], "line": None})
        self.assertEqual((self.obj(a)["stage"], self.obj(confirmed)["stage"]),
                         ("decide", "decide"))
        self.assertEqual(state["dueNoted"], [])

    def test_the_save_is_made_under_the_write_lock_taken_once(self):
        self.set_mode("on")
        self.put([waiting_decision(1)])
        taken, held = [], []
        real_lock, real_save = core.write_lock, core.save

        def counting(path):
            taken.append(path)
            return real_lock(path)

        def saving(path, data):
            held.append(fcntl_held(self.path.parent))
            return real_save(path, data)

        with mock.patch.object(core, "write_lock", side_effect=counting), \
                mock.patch.object(core, "save", side_effect=saving):
            self.step()
        self.assertEqual((len(taken), held), (1, [True]))

    def test_no_lock_when_nothing_waits_or_nothing_changes(self):
        self.set_mode("on")
        self.put([waiting_decision(1)], stage="build")
        self.put([waiting_decision(1, deadline=store.iso(NOW + timedelta(days=9)))])
        with mock.patch.object(core, "write_lock", side_effect=AssertionError("locked")):
            self.assertEqual(self.step()[0], {"events": [], "line": None})
        self.set_mode("report")
        with mock.patch.object(core, "write_lock", side_effect=AssertionError("locked")):
            self.assertEqual(self.step(NOW + timedelta(days=10))[0]["line"], None)

    def test_nothing_at_decide_forgets_what_was_noted(self):
        self.put([waiting_decision(1)], stage="build")
        done, state = self.step(state={"dueNoted": ["BL-001:Q1:abcdef12"]})
        self.assertEqual((done, state["dueNoted"]), ({"events": [], "line": None}, []))

    def test_nothing_at_decide_takes_no_lock(self):
        self.set_mode("on")
        self.put([waiting_decision(1)], stage="build", confirmed=RAISED)
        self.put([], stage="groom")
        with mock.patch.object(core, "write_lock", side_effect=AssertionError("locked")):
            self.assertEqual(self.step(NOW + timedelta(days=30))[0],
                             {"events": [], "line": None})

    def test_a_save_that_fails_loses_no_due_event(self):
        a = self.put([waiting_decision(1)])
        confirmed = self.put([], confirmed=RAISED)        # makes the step save
        state = {"dueNoted": []}
        real_save = core.save
        with mock.patch.object(core, "save", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.step(state=state)
        self.assertEqual(state["dueNoted"], [])
        self.assertEqual(self.obj(confirmed)["stage"], "decide")
        with mock.patch.object(core, "save", side_effect=real_save):
            done, state = self.step(state=state)
        self.assertEqual([e[0] for e in done["events"]], ["decision-due", "stage-advanced"])
        self.assertEqual(done["events"][0][1]["item"], a)
        self.assertEqual(len(state["dueNoted"]), 1)

    def refusing(self, bad):
        """core.set_factory refusing every write of item `bad`, as for a row at
        its size limit."""
        real = core.set_factory

        def set_factory(data, item_id, obj, *args, **kw):
            if item_id == bad:
                raise core.BacklogError("cannot set factory state:\n  - items[1].factory: "
                                        "must be at most 65536 bytes")
            return real(data, item_id, obj, *args, **kw)
        return mock.patch.object(core, "set_factory", side_effect=set_factory)

    def test_an_item_core_refuses_is_skipped_once_and_the_others_go_ahead(self):
        self.set_mode("on")
        good = self.put([waiting_decision(1)])
        bad = self.put([waiting_decision(1)])
        state = {"dueNoted": []}
        with self.refusing(bad):
            done, state = self.step(state=state)
            due = store.iso(self.DUE)
            self.assertEqual(done, {"events": [
                ["decision-settled", {"item": good, "decision": "Q1", "by": "default",
                                      "option": "a"}],
                ["stage-advanced", {"item": good, "stage": "decide", "to": "build"}],
                ["decision-skipped", {"item": bad, "error": "cannot set factory state: - "
                                      "items[1].factory: must be at most 65536 bytes"}]],
                "line": f"factory: 1 decision(s) settled at their deadline; "
                        f"{good} decide -> build"})
            self.assertEqual(state["dueNoted"], [f"skipped:{bad}:{SINCE}"])
            self.assertEqual(self.obj(good)["decisions"][0]["answer"]["at"], due)
            self.assertEqual(self.obj(bad)["stage"], "decide")
            self.assertNotIn("answer", self.decision(bad))
            self.assertEqual(self.item(bad)["description"], "Export the weekly report.")
            again, state = self.step(self.DUE + timedelta(minutes=10), state)
            self.assertEqual(again, {"events": [], "line": None})
            self.assertEqual(state["dueNoted"], [f"skipped:{bad}:{SINCE}"])
        done, state = self.step(self.DUE + timedelta(minutes=20), state)
        self.assertEqual(self.obj(bad)["stage"], "build")
        self.assertEqual(state["dueNoted"], [])

    def test_a_skipped_error_is_one_line_cut_to_300(self):
        self.set_mode("on")
        bad = self.put([], confirmed=RAISED)
        real = core.set_factory
        with mock.patch.object(core, "set_factory",
                               side_effect=core.BacklogError("x\n" + "y" * 400)):
            done, _ = self.step(NOW)
        self.assertEqual(done["line"], None)
        [[kind, fields]] = done["events"]
        self.assertEqual((kind, fields["item"]), ("decision-skipped", bad))
        self.assertEqual(len(fields["error"]), 300)
        self.assertTrue(fields["error"].startswith("x yyy"))
        self.assertIs(core.set_factory, real)


NEW_SCREEN = {"screens": "new"}


class DrawingBeforeBuildTest(Disk):
    """Every way out of decide asks factory_wireframe.target, and none passes
    a drawing that waits."""

    def moves(self):
        return [(e["type"], e.get("stage"), e.get("to"), e.get("why")) for e in self.logged()
                if e["type"] in ("stage-advanced", "wireframe-dropped")]

    def test_the_last_answer_leads_to_a_drawing(self):
        self.set_mode("report", "on")
        a = self.put([waiting_decision(1)], triage=NEW_SCREEN)
        result = self.answer(a, option="a", precedent=False)
        self.assertEqual((self.obj(a)["stage"], result["stage"]), ("wireframe", "wireframe"))
        self.assertEqual(result["summary"], "Q1 answered, a drawing comes before the build")
        self.assertEqual(self.moves(), [("stage-advanced", "decide", "wireframe", None)])
        self.assertIn("Decisions:", self.item(a)["description"])

    def test_continue_leads_to_a_drawing(self):
        self.set_mode("report", "on")
        a = self.put([], triage=NEW_SCREEN)
        self.assertEqual(self.confirm(a)["summary"],
                         "confirmed, a drawing comes before the build")
        self.assertEqual(self.obj(a)["stage"], "wireframe")

    def test_the_tick_leads_to_a_drawing(self):
        self.set_mode("on", "on")
        a = self.put([], triage=NEW_SCREEN)
        found = decisions.tick_step(self.path, store.load_config(self.path), {}, NOW)
        self.assertEqual(self.obj(a)["stage"], "wireframe")
        self.assertEqual(found["events"], [["stage-advanced", {
            "item": a, "stage": "decide", "to": "wireframe"}]])
        self.assertEqual(found["line"], f"factory: {a} decide -> drawing")

    def test_switched_off_everything_goes_to_build_as_before(self):
        self.set_mode("report", "off")
        a = self.put([waiting_decision(1)], triage=NEW_SCREEN)
        self.assertEqual(self.answer(a, option="a", precedent=False)["summary"],
                         "Q1 answered, now at build")

    def test_a_drawing_that_waits_holds_the_item_in_every_mode(self):
        for mode in ("off", "report", "on"):
            with self.subTest(mode=mode):
                self.set_mode(mode, "on")
                a = self.put([], triage=NEW_SCREEN, wireframe=WIREFRAME, confirmed=RAISED)
                self.assertFalse(decisions.ready_to_leave(self.obj(a), mode))
                decisions.tick_step(self.path, store.load_config(self.path), {}, NOW)
                self.assertEqual(self.obj(a)["stage"], "decide")
                self.refused(lambda: self.confirm(a), "has a drawing that waits for you: approve "
                                                      "it or ask for changes first")

    def test_it_still_waits_when_drawings_are_switched_off(self):
        self.set_mode("on", "off")
        a = self.put([], triage=NEW_SCREEN, wireframe=WIREFRAME, confirmed=RAISED)
        decisions.tick_step(self.path, store.load_config(self.path), {}, NOW)
        self.assertEqual(self.obj(a)["stage"], "decide")

    def test_an_answer_changed_after_the_approval_asks_for_a_new_drawing(self):
        answered = waiting_decision(1, answer={"option": "a", "by": "operator", "via": "tab",
                                               "at": RAISED})
        for mode, words in (("on", "a drawing comes before the build"),
                            ("off", "it waits for a drawing, and drawings are switched off "
                                    "(stages.wireframe.mode)")):
            with self.subTest(mode=mode):
                self.set_mode("report", mode)
                made = dict(APPROVED, mock={"state": "made", "at": RAISED, "run": "r"})
                a = self.put([answered], stage="build", triage=NEW_SCREEN, wireframe=made,
                             confirmed=RAISED)
                result = self.answer(a, option="b", precedent=False)
                obj = self.obj(a)
                self.assertEqual(result["summary"], f"Q1 answer changed, {words}")
                self.assertEqual(obj["stage"], "wireframe")
                # The drawing is kept, without the approval and without its mock page.
                self.assertEqual(obj["wireframe"], WIREFRAME)
                self.assertEqual(self.moves()[-2:], [
                    ("stage-advanced", "build", "wireframe", None),
                    ("wireframe-dropped", None, None, "answer-changed")])

    def test_the_same_answer_again_is_no_change(self):
        self.set_mode("report", "on")
        by_option = waiting_decision(1, answer={"option": "a", "by": "operator", "via": "tab",
                                                "at": RAISED, "note": "Sales."})
        written = waiting_decision(1, answer={"text": "Both.", "by": "operator", "via": "tab",
                                              "at": RAISED})
        for decision, given in ((by_option, {"option": "a", "note": "Sales."}),
                                (written, {"text": " Both. "})):
            for stage, record in (("build", APPROVED), ("decide", WIREFRAME)):
                with self.subTest(given=given, stage=stage):
                    a = self.put([decision], stage=stage, triage=NEW_SCREEN, wireframe=record,
                                 confirmed=RAISED)
                    before = self.moves()
                    result = self.answer(a, precedent=False, **given)
                    self.assertEqual(result["summary"], f"Q1 answered as before, now at {stage}")
                    self.assertEqual((self.obj(a)["stage"], self.obj(a)["stageSince"]),
                                     (stage, SINCE))
                    self.assertEqual(self.obj(a)["wireframe"], record)
                    self.assertEqual(self.moves(), before)

    def test_the_same_option_with_another_note_is_a_change(self):
        self.set_mode("report", "on")
        answered = waiting_decision(1, answer={"option": "a", "by": "operator", "via": "tab",
                                               "at": RAISED, "note": "Sales."})
        for stage, record in (("build", APPROVED), ("decide", WIREFRAME)):
            for note in ("Finance.", None):
                with self.subTest(stage=stage, note=note):
                    a = self.put([answered], stage=stage, triage=NEW_SCREEN, wireframe=record,
                                 confirmed=RAISED)
                    self.answer(a, option="a", note=note, precedent=False)
                    self.assertEqual(self.obj(a)["stage"], "wireframe")
                    self.assertNotIn("approved", self.obj(a)["wireframe"])

    def test_an_approval_removed_where_the_item_stays_is_said(self):
        """A build that stopped on a question: the item is at decide with its
        review and its approved drawing, and stays there."""
        self.set_mode("report", "on")
        answered = waiting_decision(1, answer={"option": "a", "by": "operator", "via": "tab",
                                               "at": RAISED})
        a = self.put([answered], triage=NEW_SCREEN, wireframe=APPROVED, review="build-blocked")
        self.answer(a, option="b", precedent=False)
        self.assertEqual((self.obj(a)["stage"], self.obj(a)["wireframe"]), ("decide", WIREFRAME))
        self.assertEqual(self.moves(), [("wireframe-dropped", None, None, "answer-changed")])

    def test_a_drawn_item_takes_no_default(self):
        """The questions came before the drawing: with a screenedAt that
        equals stageSince the stay would else look like the screen's own."""
        self.set_mode("on", "on")
        cfg = store.load_config(self.path)
        late = store.parse_iso(waiting_decision(1)["deadline"]) + timedelta(days=1)
        for record in (None, WIREFRAME):
            with self.subTest(drawn=record is not None):
                a = self.put([waiting_decision(1)], triage=NEW_SCREEN, wireframe=record)
                data = core.load(self.path)
                obj = core.get_item(data, a)["factory"]
                obj["questions"]["screenedAt"] = obj["stageSince"]
                core.save(self.path, data)
                item = self.item(a)
                self.assertIs(decisions._takes_defaults(item, cfg), record is None)
                waits = decisions.waits_text(item, item["factory"]["decisions"][0], cfg, late, "")
                self.assertEqual(waits["key"] == "waits", record is not None)
                decisions.tick_step(self.path, cfg, {}, late)
                self.assertEqual("answer" in self.obj(a)["decisions"][0], record is None)

    def test_where_the_factory_answers_no_question_says_it_waits_for_you(self):
        self.set_mode("on", "on")
        cfg = store.load_config(self.path)
        cfg["decisions"]["settledBy"] = "factory"
        for reversible in (True, False):
            for record in (None, WIREFRAME):
                with self.subTest(reversible=reversible, drawn=record is not None):
                    a = self.put([waiting_decision(1, reversible=reversible)], wireframe=record)
                    data = core.load(self.path)
                    obj = core.get_item(data, a)["factory"]
                    obj["questions"]["screenedAt"] = obj["stageSince"]
                    core.save(self.path, data)
                    waits = decisions.waits_text(self.item(a), obj["decisions"][0], cfg, NOW, "")
                    self.assertEqual(waits["key"] == "settles", record is None)
                    self.assertFalse(waits["clock"])
                    decisions.tick_step(self.path, cfg, {}, NOW)
                    self.assertEqual("answer" in self.obj(a)["decisions"][0], record is None)

    def test_a_disputed_assumption_does_the_same(self):
        self.set_mode("report", "on")
        a = self.put([], stage="build", triage=NEW_SCREEN, wireframe=APPROVED, confirmed=RAISED)
        self.dispute(a, precedent=False)
        self.assertEqual(self.obj(a)["stage"], "wireframe")

    def test_an_answer_at_decide_with_a_drawing_leads_to_a_new_one(self):
        self.set_mode("report", "on")
        answered = waiting_decision(1, answer={"option": "a", "by": "operator", "via": "tab",
                                               "at": RAISED})
        a = self.put([answered, waiting_decision(2)], triage=NEW_SCREEN, wireframe=WIREFRAME)
        self.answer(a, option="b", precedent=False)
        self.assertEqual(self.obj(a)["stage"], "decide")           # Q2 is still open
        self.answer(a, "Q2", option="a", precedent=False)
        self.assertEqual(self.obj(a)["stage"], "wireframe")

    def test_a_review_that_waits_comes_before_the_new_drawing(self):
        self.set_mode("on", "on")
        answered = waiting_decision(1, answer={"option": "a", "by": "operator", "via": "tab",
                                               "at": RAISED})
        a = self.put([answered], triage=NEW_SCREEN, wireframe=WIREFRAME,
                     review="triage-report")
        self.assertEqual(self.answer(a, option="b", precedent=False)["summary"],
                         "Q1 answer changed, now at decide")
        self.assertEqual(self.obj(a)["stage"], "decide")
        self.assertEqual(self.moves(), [])

    def test_a_row_core_refuses_at_the_tick_is_left_as_it_was(self):
        self.set_mode("on", "on")
        a = self.put([], triage=NEW_SCREEN)
        before = self.obj(a)
        with mock.patch.object(core, "set_factory", side_effect=core.BacklogError("full")):
            found = decisions.tick_step(self.path, store.load_config(self.path), {}, NOW)
        self.assertEqual([e[0] for e in found["events"]], ["decision-skipped"])
        self.assertEqual(self.obj(a), before)

    def test_put_at_build_by_hand_without_an_approval_an_answer_leaves_it_there(self):
        self.set_mode("report", "on")
        answered = waiting_decision(1, answer={"option": "a", "by": "operator", "via": "tab",
                                               "at": RAISED})
        a = self.put([answered], stage="build", triage=NEW_SCREEN, wireframe=WIREFRAME)
        self.answer(a, option="b", precedent=False)
        self.assertEqual(self.obj(a)["stage"], "build")

    def test_an_answer_is_refused_while_the_drawing_is_made(self):
        self.set_mode("report", "on")
        a = self.put([waiting_decision(1)], stage="wireframe", triage=NEW_SCREEN)
        self.refused(lambda: self.answer(a, option="a"),
                     f"{a} is at drawing: decisions are answered only while it is at decide or "
                     "build")


class DoorGainedTest(Disk):
    """A door the item gains after the screen (a config door added later, or
    an edit of the item) makes its open reversible decisions one-way: no
    default at the deadline, no Telegram answer."""
    DUE = NOW + timedelta(hours=48, seconds=1)

    def config_door(self):
        cfg = store.load_config(self.path)
        cfg["oneWayDoors"] = [{"name": "reports", "words": ["report"], "paths": []}]
        store.save_config(self.path, cfg)
        return "reports"

    def edited_door(self, item_id):
        data = core.load(self.path)
        core.edit_item(data, item_id, description="Export the weekly report. Drop the old "
                                                  "table with a migration.")
        core.save(self.path, data)
        return "schema"

    def step(self, now=None):
        cfg = store.load_config(self.path)
        return decisions.tick_step(self.path, cfg, {"dueNoted": []}, now or self.DUE)

    def no_default_and_no_move(self, gain):
        self.set_mode("on")
        a = self.put([waiting_decision(1), waiting_decision(2)])
        door = gain(a)
        self.assertEqual(decisions.overdue(core.load(self.path), self.DUE,
                                           store.load_config(self.path)), 0)
        done = self.step()
        for qid in ("Q1", "Q2"):
            d = self.decision(a, qid)
            self.assertNotIn("answer", d)
            self.assertEqual((d["reversible"], d["door"], d["deadline"]), (False, door, None))
        self.assertEqual(self.obj(a)["stage"], "decide")
        self.assertEqual(done["events"], [
            ["decision-door", {"item": a, "decision": "Q1", "door": door}],
            ["decision-door", {"item": a, "decision": "Q2", "door": door}]])
        self.assertEqual(done["line"], f"factory: {a} Q1, Q2 one-way ({door})")
        again = self.step(self.DUE + timedelta(minutes=10))
        self.assertEqual(again, {"events": [], "line": None})

    def test_no_default_and_no_move_after_a_config_door_is_added(self):
        self.no_default_and_no_move(lambda a: self.config_door())

    def test_no_default_and_no_move_after_an_edit_names_a_door(self):
        self.no_default_and_no_move(self.edited_door)

    def test_mode_report_logs_no_due_deadline_for_an_item_with_a_door(self):
        a = self.put([waiting_decision(1)])
        self.config_door()
        done = self.step()
        self.assertEqual([e[0] for e in done["events"]], ["decision-door"])
        self.assertIs(self.decision(a)["reversible"], False)

    def telegram_refused(self, gain):
        self.set_mode("on")
        a = self.put([waiting_decision(1)])
        gain(a)
        self.refused(lambda: self.answer(a, option="b", via="telegram", now=self.DUE),
                     "a one-way door is answered in the Decisions tab or the CLI")
        self.answer(a, option="b", via="cli", now=self.DUE)
        self.assertEqual(self.decision(a)["answer"]["via"], "cli")

    def test_telegram_cannot_answer_after_a_config_door_is_added(self):
        self.telegram_refused(lambda a: self.config_door())

    def test_telegram_cannot_answer_after_an_edit_names_a_door(self):
        self.telegram_refused(self.edited_door)


class HandPlacedAtDecideTest(Disk):
    """The tick leaves at decide an item the operator put there by hand:
    one never screened (A), and one whose earlier confirmation belonged to
    an earlier stay (B), in mode on and in mode report."""
    PLACED = NOW + timedelta(hours=1)
    TICKED = NOW + timedelta(hours=2)

    def tick(self):
        cfg = store.load_config(self.path)
        cfg.update(enabled=True, probe=dict(cfg["probe"], enabled=False))
        store.save_config(self.path, cfg)

        def runner(*args, **kw):
            raise AssertionError("no run may start")
        return factory.tick(self.path, runner=runner, now=self.TICKED, jobs={})

    def answered_at_build(self):
        answered = waiting_decision(1, answer={"option": "a", "by": "operator", "via": "tab",
                                               "at": RAISED})
        return self.put([answered], stage="build", confirmed=RAISED)

    def stays(self, mode):
        self.set_mode(mode)
        never_screened = self.put([], assumed=(), stage="groom", screened=False)    # A
        confirmed_before = self.answered_at_build()                                 # B
        for a in (never_screened, confirmed_before):
            factory.set_stage(self.path, a, "decide", now=self.PLACED)
            self.assertNotIn("confirmedAt", self.obj(a))
        self.assertEqual(self.tick()["outcome"], "idle")
        for a in (never_screened, confirmed_before):
            obj = self.obj(a)
            self.assertEqual((obj["stage"], obj["stageSince"]),
                             ("decide", store.iso(self.PLACED)))
        self.assertEqual(self.logged("stage-advanced"), [])

    def test_mode_on_leaves_them_at_decide(self):
        self.stays("on")

    def test_mode_report_leaves_them_at_decide(self):
        self.stays("report")

    def test_no_default_from_an_earlier_stays_deadline(self):
        # At groom with an open decision whose deadline has passed, then put
        # at decide by hand: mode on applies no default to it.
        self.set_mode("on")
        a = self.put([waiting_decision(1)], stage="groom")
        factory.set_stage(self.path, a, "decide", now=self.PLACED)
        late = NOW + timedelta(days=5)
        self.assertEqual(decisions.overdue(core.load(self.path), late,
                                           store.load_config(self.path)), 0)
        done = decisions.tick_step(self.path, store.load_config(self.path), {"dueNoted": []},
                                   late)
        self.assertEqual(done, {"events": [], "line": None})
        self.assertNotIn("answer", self.decision(a, "Q1"))
        self.assertEqual(self.obj(a)["stage"], "decide")
        self.assertEqual(self.logged("decision-settled"), [])
        # ... and no surface promises one: the deadline went with the stay.
        self.assertIsNone(self.decision(a, "Q1")["deadline"])
        item = self.item(a)
        self.assertEqual(factory_notify.deadline_text(self.decision(a, "Q1"), "on", None, late),
                         factory_notify.DEADLINE_TEXTS["waits"])
        sent = [x for x in factory_notify.plan(core.load(self.path),
                                               store.load_config(self.path), {}, late,
                                               project="p", key="k")
                if x.get("kind") == "decision"]
        self.assertEqual([x["item"] for x in sent], [item["id"]])
        self.assertIn(factory_notify.DEADLINE_TEXTS["waits"], sent[0]["text"])
        self.assertNotIn("deadline", sent[0]["text"])

    def test_an_answered_decision_keeps_its_record(self):
        # Only an open decision loses its deadline.
        answered = waiting_decision(1, answer={"option": "a", "by": "operator", "via": "tab",
                                               "at": RAISED})
        a = self.put([answered, waiting_decision(2)], stage="build", confirmed=RAISED)
        factory.set_stage(self.path, a, "decide", now=self.PLACED)
        self.assertEqual(self.decision(a, "Q1")["deadline"], DEADLINE)
        self.assertIsNone(self.decision(a, "Q2")["deadline"])

    def test_a_message_sent_with_a_deadline_is_replaced(self):
        # Put back at decide while its message, which named a default, is
        # still live: the message is replaced and an old button refused.
        self.set_mode("on")
        a = self.put([waiting_decision(1)])
        sent_digest = decisions.digest(self.decision(a, "Q1"))
        state = {"notified": {"decisions": {f"{a}:Q1": {"digest": sent_digest,
                                                        "messageId": 7, "at": RAISED}}}}
        factory.set_stage(self.path, a, "decide", now=self.PLACED)
        now_digest = decisions.digest(self.decision(a, "Q1"))
        self.assertNotEqual(now_digest, sent_digest)
        actions = factory_notify.plan(core.load(self.path), store.load_config(self.path),
                                      state, self.PLACED, project="p", key="k")
        kinds = [(x["do"], x.get("kind")) for x in actions if x.get("key") == f"{a}:Q1"]
        self.assertEqual(kinds, [("edit", "replaced"), ("send", "decision")])
        with self.assertRaises(intake.Changed):
            with core.write_lock(self.path):
                decisions.answer(self.path, a, "Q1", self.PLACED, "telegram", option="a",
                                 digest=sent_digest)

    def test_a_reversible_decisions_digest_is_what_it_was(self):
        # Nothing sent before the deadline went is replaced by the change.
        d = waiting_decision(1)
        import hashlib
        import json
        blob = json.dumps([d["question"], [[o["key"], o["label"]] for o in d["options"]],
                           d["raisedAt"]], ensure_ascii=False, separators=(",", ":"))
        self.assertEqual(decisions.digest(d),
                         hashlib.sha256(blob.encode("utf-8")).hexdigest()[:8])

    def test_continue_still_sends_a_screened_item_on(self):
        self.set_mode("on")
        a = self.answered_at_build()
        factory.set_stage(self.path, a, "decide", now=self.PLACED)
        self.confirm(a, now=self.PLACED)
        self.assertEqual(self.obj(a)["stage"], "build")

    def test_an_item_the_screen_placed_still_leaves_in_mode_on(self):
        self.set_mode("on")
        a = self.put([], stage="decide")
        data = core.load(self.path)
        obj = core.get_item(data, a)["factory"]
        obj["stageSince"] = obj["questions"]["screenedAt"]      # the screen's own placement
        core.set_factory(data, a, obj)
        core.save(self.path, data)
        self.tick()
        self.assertEqual(self.obj(a)["stage"], "build")


class StatusTest(Disk):
    def test_status_reports_the_decisions_and_the_precedents(self):
        self.seed("CSV.", "Parquet.")
        precedents.retire(self.path, "D-001", NOW)
        a = self.put([waiting_decision(1), waiting_decision(2, reversible=False)])
        self.answer(a, "Q1", option="a", precedent=False)
        status = factory.status(self.path, NOW + timedelta(days=3))
        self.assertEqual(status["decisions"], {
            "mode": "report", "settledBy": "operator", "open": 1, "overdue": 0,
            "shares": {"recommended": {"agreed": 1, "total": 1},
                       "precedent": {"agreed": 0, "total": 0}}})
        self.assertEqual([p["id"] for p in status["precedents"]], ["D-002", "D-001"])
        self.assertNotIn("precedentsError", status)

    def test_status_counts_overdue_in_every_mode(self):
        self.put([waiting_decision(1)])
        for mode in ("off", "report", "on"):
            with self.subTest(mode=mode):
                self.set_mode(mode)
                status = factory.status(self.path, NOW + timedelta(days=3))
                self.assertEqual((status["decisions"]["mode"], status["decisions"]["overdue"]),
                                 (mode, 1))

    def shown(self, item_id, now=NOW) -> dict:
        """The board entry of an item."""
        board = factory.status(self.path, now)["board"]
        return next(e for entries in board.values() for e in entries if e["id"] == item_id)

    def test_a_board_entry_carries_the_card_of_its_questions(self):
        a = self.put([waiting_decision(1), waiting_decision(2, reversible=False)], door=DOOR)
        b = self.put([waiting_decision(1)], assumed=())
        c = self.put([], stage="build")
        none = self.put([], assumed=())
        card = self.shown(a)["questionsAsk"]
        self.assertEqual(card["headline"],
                         "2 questions need your answer before this can be built")
        self.assertEqual([(d["id"], d["clock"]) for d in card["open"]],
                         [("Q1", False), ("Q2", False)])
        self.assertIn('because of the word "invoice" in the name.', card["open"][1]["waits"])
        [q] = self.shown(b)["questionsAsk"]["open"]
        self.assertEqual((q["waits"], q["clock"]), (
            "This waits for your answer. The factory chooses nothing by itself in this project. "
            "Left to itself it would go with Option a at 2026-12-22 15:00 UTC.", True))
        moved = self.put([waiting_decision(1)], stage="build")
        self.assertEqual(self.shown(moved)["questionsAsk"]["headline"],
                         "One question on this item is still open")
        # Assumed and nothing asked, at any stage: the assumptions alone.
        card = self.shown(c)["questionsAsk"]
        self.assertEqual((card["headline"], card["open"], len(card["engineering"])), ("", [], 1))
        self.assertNotIn("questionsAsk", self.shown(none))

    def test_a_passed_deadline_says_what_the_factory_does_next(self):
        self.set_mode("on")
        a = self.put([waiting_decision(1)])
        late = NOW + timedelta(days=3)

        def waits():
            return self.shown(a, late)["questionsAsk"]["open"][0]["waits"]
        again = asks.waits("on-stopped", "Option a")
        self.assertEqual(waits(), again)                        # switched off, as a new config is
        cfg = store.load_config(self.path)
        store.save_config(self.path, dict(cfg, enabled=True))
        self.assertEqual(waits(), asks.waits("on-passed", "Option a"))
        store.set_stop(self.path, "tab", NOW)
        self.assertEqual(waits(), again)

    def test_a_card_that_cannot_be_made_is_left_out(self):
        a = self.put([waiting_decision(1)])
        with mock.patch.object(asks, "decision_card", side_effect=TypeError("x")):
            self.assertNotIn("questionsAsk", self.shown(a))

    def test_a_precedents_file_that_cannot_be_read_is_reported(self):
        self.precedent_file().parent.mkdir(parents=True, exist_ok=True)
        self.precedent_file().write_text("[]")
        status = factory.status(self.path, NOW)
        self.assertEqual(status["precedents"], [])
        self.assertIn("precedents.json", status["precedentsError"])

    def test_at_most_five_hundred_newest_first(self):
        store.ensure_dir(self.path)
        store.write_json(self.precedent_file(), {"version": 1, "counter": 501, "precedents": [
            {"id": f"D-{n:03d}", "at": RAISED, "item": "BL-001", "question": "Q?",
             "answer": "A.", "note": None, "retiredAt": None} for n in range(1, 502)]})
        listed = factory.status(self.path, NOW)["precedents"]
        self.assertEqual((len(listed), listed[0]["id"], listed[-1]["id"]),
                         (500, "D-501", "D-002"))


if __name__ == "__main__":
    unittest.main()
