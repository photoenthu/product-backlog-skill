"""factory_decisions: entries and verdicts become decisions and assumptions,
the cap of five, the door rule, settling by precedent, the brief's two
sections and where the item goes after the screen. Pure functions: no run,
no file, no git, no clock."""
import copy
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

# A test process can never start the real claude: see factory_runner.NO_REAL_RUNS_ENV.
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import core  # noqa: E402
import factory  # noqa: E402
import factory_decisions as decisions  # noqa: E402
import factory_stages as stages  # noqa: E402
import factory_store as store  # noqa: E402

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
        for mode in ("on", "report"):
            with self.subTest(mode=mode):
                entry = cited_entry(1, "D-002")
                built = build([entry], [verdict(1, "answered", fits=False)], mode=mode)
                self.assertEqual(built["decisions"], [opened(entry, suggested={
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

    def test_no_records_no_lines(self):
        self.assertEqual(decisions.sections({}), ([], []))
        self.assertEqual(decisions.open_ones({}), [])

    def test_open_ones_are_the_decisions_without_an_answer(self):
        self.assertEqual([d["id"] for d in decisions.open_ones(self.OBJ)], ["Q5"])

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
                    "decisions": None, "assumptions": None, "confirmedAt": None})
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
                    "decisions": None, "assumptions": None, "confirmedAt": None})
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
                                  "confirmedAt"})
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


if __name__ == "__main__":
    unittest.main()
