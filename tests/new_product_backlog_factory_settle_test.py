# tests/new_product_backlog_factory_settle_test.py
"""A project in which the factory settles what it would ask before a build
(decisions.settledBy "factory"): its questions (factory_decisions) and its
review cards (factory_settle.py). No model, no network, no real folder."""
import copy
import os
import sys
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

os.environ["BACKLOG_FACTORY_NO_REAL_RUNS"] = "1"        # before the factory is imported

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import core  # noqa: E402
import factory  # noqa: E402
import factory_decisions as decisions  # noqa: E402
import support  # noqa: E402
import factory_events as events  # noqa: E402
import factory_intake as intake  # noqa: E402
import factory_note as note  # noqa: E402
import factory_settle as settle  # noqa: E402
import factory_stages as stages  # noqa: E402
import factory_steps as steps  # noqa: E402
import factory_store as store  # noqa: E402
import new_product_backlog_factory_decisions_test as asked  # noqa: E402
import new_product_backlog_factory_intake_test as cards  # noqa: E402

NOW = cards.NOW


def hands_free(cfg, settled_by="factory", **modes):
    for stage in ("groom", "triage", "questions", "build", "merge"):
        cfg["stages"][stage]["mode"] = modes.get(stage, "on")
    cfg["stages"]["wireframe"]["mode"] = "off"
    cfg["decisions"]["settledBy"] = settled_by
    return cfg

setUpModule, tearDownModule = support.allow_builds()


class QuestionTest(unittest.TestCase):
    def build(self, entries, verdicts, too_vague=None, **modes):
        row = asked.item(None, entries, too_vague)
        cfg = hands_free(copy.deepcopy(store.DEFAULT_CONFIG), **modes)
        built = decisions.build(entries, verdicts, row, cfg, asked.doc(), asked.NOW)
        return row, cfg, built

    def test_the_recommended_answer_is_taken_at_once_one_way_or_not(self):
        entries = [asked.open_entry(1), asked.open_entry(2, irreversible=True)]
        verdicts = [asked.verdict(n, "ask") for n in (1, 2)]
        row, cfg, built = self.build(entries, verdicts)
        at = store.iso(asked.NOW)
        self.assertEqual([d["answer"] for d in built["decisions"]],
                         [{"option": e["recommended"], "by": "factory", "at": at} for e in entries])
        self.assertEqual([(d["reversible"], d["deadline"]) for d in built["decisions"]],
                         [(True, None), (False, None)])
        self.assertEqual(built["counts"]["asked"], 2)       # what was asked, whoever answers
        self.assertEqual([(t, f.get("by")) for t, f in built["events"]],
                         [("decision-raised", None), ("decision-settled", "factory")] * 2)
        placed = decisions.place_after_screen(row, built, cfg, asked.NOW, "r-screen")
        self.assertEqual(placed["stage"], "build")
        self.assertIn("(the factory)", placed["edits"]["description"])

    def test_nothing_is_answered_otherwise(self):
        for modes in ({"settled_by": "operator"}, {"questions": "report"}):
            built = self.build([asked.open_entry(1)], [asked.verdict(1, "ask")], **modes)[2]
            self.assertNotIn("answer", built["decisions"][0], modes)

    def test_too_many_questions_are_groomed_once_and_then_answered(self):
        entries = [asked.open_entry(n) for n in range(1, 7)]
        verdicts = [asked.verdict(n, "ask") for n in range(1, 7)]
        row, cfg, built = self.build(entries, verdicts)
        self.assertEqual(decisions.place_after_screen(row, built, cfg, asked.NOW, "r")["stage"],
                         "groom")
        row, cfg, built = self.build(entries, verdicts, too_vague=1)
        self.assertEqual(len(built["decisions"]), 6)
        self.assertIsNone(built["tooMany"])
        self.assertEqual(decisions.place_after_screen(row, built, cfg, asked.NOW, "r")["stage"],
                         "build")


class OpenQuestionTest(asked.Disk):
    """The switch is set while questions are already open."""

    def step(self, **modes):
        store.save_config(self.path, hands_free(store.load_config(self.path), **modes))
        return decisions.tick_step(self.path, store.load_config(self.path), {"dueNoted": []},
                                   asked.NOW + timedelta(minutes=1))

    def test_they_are_answered_and_the_item_goes_on(self):
        a = self.put([asked.waiting_decision(1), asked.waiting_decision(2, reversible=False)])
        done = self.step()
        self.assertEqual({d["answer"]["by"] for d in self.obj(a)["decisions"]}, {"factory"})
        self.assertEqual(self.obj(a)["stage"], "build")
        self.assertEqual(done["line"], f"factory: 2 decision(s) settled by the factory; {a} "
                                       "decide -> build")
        self.assertEqual([f["by"] for t, f in done["events"] if t == "decision-settled"],
                         ["factory"] * 2)
        self.assertEqual(core.load(self.path)["schemaVersion"], core.SETTLE_SCHEMA_VERSION
                         if hasattr(core, "SETTLE_SCHEMA_VERSION") else 15)

    def test_an_item_the_operator_put_there_waits_for_them(self):
        a = self.put([asked.waiting_decision(1)])
        data = core.load(self.path)
        core.set_factory(data, a, dict(self.obj(a), stageSince=store.iso(asked.NOW + timedelta(
            seconds=30))))
        core.save(self.path, data)
        self.step()
        self.assertNotIn("answer", self.decision(a))

    def test_the_operator_can_still_change_it(self):
        a = self.put([asked.waiting_decision(1)])
        self.step()
        self.answer(a, option="b", via="cli")
        self.assertEqual(self.decision(a)["answer"]["by"], "operator")


class CardTest(cards.OneClickTest):
    """Each card of factory_asks.CARDS."""

    # The parent's own tests are run where they belong.
    locals().update({name: None for name in dir(cards.OneClickTest) if name.startswith("test_")})

    def setUp(self):
        super().setUp()
        self.config()

    def config(self, **modes):
        store.save_config(self.path, hands_free(store.load_config(self.path), **modes))

    def settle(self, state=None):
        """{"events", "lines"} of one step; the events in the order they were written."""
        found = []
        lines = settle.settle(self.path, store.load_config(self.path),
                              {} if state is None else state, NOW,
                              lambda type_, fields: found.append([type_, fields]))
        return {"events": found, "lines": lines}

    def put(self, item_id, **over):
        data = self.data()
        core.set_factory(data, item_id, dict(self.obj(item_id), **over))
        core.save(self.path, data)

    def left_alone(self, item_id):
        before = self.path.read_bytes()
        self.assertEqual(self.settle(), {"events": [], "lines": []})
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.obj(item_id)["stage"], "decide")

    def retire_card(self, **more):
        return self.waiting(verdict="retire", triage=None, reasons=("groom-retire",),
                            pending={"notes": cards.NOTE_LINE, "status": "discarded"}, **more)

    def blocked_card(self):
        a = self.waiting(reasons=("build-blocked",))
        self.put(a, build={"at": store.iso(NOW), "run": "r-build", "outcome": "blocked",
                           "model": "opus", "blocked": {"question": "Which date is meant?",
                                                        "tried": "I read the code."}})
        return a

    def test_a_text_changed_since_is_looked_at_again_and_not_dropped(self):
        a, b = self.retire_card(), self.merge_card(self.b, name="A repeat")
        data = self.data()
        for item_id in (a, b):
            core.edit_item(data, item_id, description="What I really want is this.")
        core.save(self.path, data)
        self.settle()
        for item_id in (a, b):
            self.assertEqual(self.item(item_id)["status"], "new")
            self.assertEqual((self.obj(item_id)["stage"], self.obj(item_id)["concern"]),
                             ("groom", settle.CHANGED))

    def test_an_item_another_one_waits_for_is_not_dropped(self):
        a = self.retire_card()
        data = self.data()
        c = core.add_item(data, name="After it", dependencies=[a])["id"]
        core.save(self.path, data)
        self.left_alone(a)
        data = self.data()
        core.edit_item(data, c, status="discarded")
        core.save(self.path, data)
        self.settle()
        self.assertEqual(self.item(a)["status"], "discarded")

    def test_an_item_with_a_step_the_operator_wrote_is_not_dropped(self):
        a = self.retire_card()
        steps.add(self.path, a, "after", "Ask the bank for the form.", None, NOW)
        self.left_alone(a)

    def test_what_the_operator_said_is_not_thrown_away_by_another_look(self):
        a = self.blocked_card()
        obj = copy.deepcopy(self.obj(a))
        words = {
            "their choice to merge it": {"triage": dict(
                obj["triage"], route="operator-merges", confirmedBy="editor", chosen=True)},
            "their note": {"rework": {"count": 1, "from": "operator", "evidence": "Make it blue.",
                                      "at": store.iso(NOW)}},
            "their answer": {"decisions": [dict(asked.waiting_decision(1), answer={
                "option": "a", "by": "operator", "via": "cli", "at": store.iso(NOW)})]},
        }
        for name, more in words.items():
            with self.subTest(name):
                self.put(a, **more)
                self.left_alone(a)
                data = self.data()
                core.set_factory(data, a, obj)
                core.save(self.path, data)
        with mock.patch.object(settle.wireframe, "approved", return_value={}):
            self.left_alone(a)
        self.settle()
        self.assertEqual(self.obj(a)["stage"], "groom")

    def test_an_accept_that_is_refused_keeps_their_word_too(self):
        a = self.merge_card("BL-999")
        self.put(a, rework={"count": 1, "from": "operator", "evidence": "x", "at": store.iso(NOW)})
        self.left_alone(a)

    def obj(self, item_id):
        return self.item(item_id).get("factory")

    def test_every_reason_has_a_stage(self):
        import factory_asks as asks
        for reason in asks.CARDS:
            self.assertIn(settle._stage(reason), ("groom", "triage", "questions", "build"), reason)
        self.assertIsNone(settle._stage("something-new"))

    def test_nothing_happens_while_the_operator_settles_them(self):
        a = self.waiting()
        self.config(settled_by="operator")
        before = self.path.read_bytes()
        self.assertEqual(self.settle(), {"events": [], "lines": []})
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.obj(a)["stage"], "decide")

    def test_a_stage_in_report_keeps_its_cards(self):
        a, b = self.waiting(), self.waiting(reasons=("groom-pending",), name="Another")
        self.config(triage="report")
        self.settle()
        self.assertEqual((self.obj(a)["stage"], self.obj(b)["stage"]), ("decide", "build"))

    def test_changes_are_applied_and_the_item_goes_on(self):
        a = self.waiting(pending={"brief": copy.deepcopy(cards.BRIEF), "notes": cards.NOTE_LINE,
                                  "changes": {"name": "Export the weekly report"}},
                         reasons=("groom-pending",))
        out = self.settle()
        self.assertEqual(self.item(a)["name"], "Export the weekly report")
        self.assertEqual(self.obj(a)["stage"], "build")
        self.assertEqual((self.obj(a)["triage"]["confirmedBy"], self.obj(a)["triage"]["chosen"]),
                         ("factory", False))
        self.assertEqual(len(out["lines"]), 1)
        self.assertEqual(self.settled()[0]["by"], "factory")
        self.assertEqual(intake.shares(events.recent(self.path, 9))["groom"]["total"], 0)
        self.assertEqual(note.cases(events.recent(self.path, 9), store.load_config(self.path)), [])

    def test_a_drop_is_done_once_and_says_so(self):
        a = self.waiting(verdict="retire", triage=None, reasons=("groom-retire",),
                         pending={"notes": cards.NOTE_LINE, "status": "discarded"})
        self.settle()
        row = self.item(a)
        self.assertEqual(row["status"], "discarded")
        self.assertIn(cards.NOTE_LINE, row["notes"])
        self.assertTrue(row["notes"].endswith(intake.CLOSED_NOTE))
        # Opened again by the operator: its next such card is theirs.
        b = self.waiting(verdict="retire", triage=None, reasons=("groom-retire",), name="B",
                         pending={"notes": cards.NOTE_LINE, "status": "discarded"})
        for note_line in (intake.CLOSED_NOTE, stages.DROPPED_NOTE):
            data = self.data()
            core.edit_item(data, b, notes="Groomed." + note_line)
            core.save(self.path, data)
            self.assertEqual(self.settle(), {"events": [], "lines": []})
            self.assertEqual(self.obj(b)["stage"], "decide")

    def test_a_repeat_is_merged(self):
        a = self.merge_card(self.b)
        self.settle()
        self.assertEqual(self.item(a)["status"], "discarded")
        self.assertIn("Also covers", self.item(self.b)["notes"])
        self.assertNotIn(intake.CLOSED_NOTE.strip(), self.item(self.b)["notes"])
        self.assertIn(intake.CLOSED_NOTE.strip(), self.item(a)["notes"])

    def test_a_split_is_done_and_its_parts_are_not_split_again(self):
        a = self.split_card()
        self.settle()
        parts = self.settled()[0]["split"]
        self.assertEqual(self.item(a)["status"], "discarded")
        for part in parts:
            self.assertTrue(self.item(part)["notes"].endswith(intake.PART_NOTE))
        b = self.split_card(name="A part")
        data = self.data()
        core.edit_item(data, b, notes="Split from BL-001." + intake.PART_NOTE)
        core.save(self.path, data)
        self.settle()
        self.assertEqual((self.obj(b)["stage"], self.obj(b)["retried"], self.obj(b)["concern"]),
                         ("groom", True, settle.SPLIT_AGAIN))

    def test_what_cannot_be_accepted_gets_one_more_look_and_is_then_parked(self):
        a = self.merge_card("BL-999")
        self.settle()
        obj = self.obj(a)
        self.assertEqual((obj["stage"], obj["retried"]), ("groom", True))
        self.assertIn("BL-999", obj["concern"])
        data = self.data()                      # the groom says the same again
        core.set_factory(data, a, dict(obj, stage="decide", review={
            "since": obj["stageSince"], "reasons": ["groom-merge"]}))
        core.save(self.path, data)
        out = self.settle()
        obj = self.obj(a)
        self.assertEqual((obj["stage"], obj["parkedFrom"]), ("parked", "groom"))
        self.assertNotIn("review", obj)
        self.assertEqual([e[0] for e in out["events"]], ["item-parked"])
        self.assertEqual(self.settle(), {"events": [], "lines": []})
        # The operator's word starts it afresh.
        factory.set_stage(self.path, a, "groom")
        self.assertNotIn("retried", self.obj(a))

    def test_an_item_that_is_not_ready_is_looked_at_again(self):
        weak = cards.triage_record(route=None, scores=dict(cards.SCORES, narrow=0),
                                   reasons=dict({k: "fine" for k in cards.SCORES},
                                                narrow="It is three things."))
        a = self.waiting(triage=weak, reasons=("groom-pending", "triage-send-back"))
        self.settle()
        self.assertEqual(self.obj(a)["stage"], "groom")
        self.assertIn("It is three things.", self.obj(a)["concern"])
        self.assertNotIn("fine", self.obj(a)["concern"])

    def test_a_build_that_stopped_on_a_question(self):
        a = self.waiting(reasons=("build-blocked",))
        data = self.data()
        core.set_factory(data, a, dict(self.obj(a), build={
            "at": store.iso(NOW), "run": "r-build", "outcome": "blocked", "model": "opus",
            "blocked": {"question": "Which date is meant?", "tried": "I read the code."}}))
        core.save(self.path, data)
        self.settle()
        obj = self.obj(a)
        self.assertEqual((obj["stage"], obj["retried"]), ("groom", True))
        self.assertIn("Which date is meant?", obj["concern"])
        self.assertNotIn("build", obj)

    def test_a_card_from_before_the_switch_with_too_many_questions(self):
        a = self.waiting(reasons=("too-many-questions",))
        self.settle()
        self.assertEqual(self.obj(a)["stage"], "groom")

    def test_a_row_that_cannot_be_written_keeps_its_card_and_the_others_go_on(self):
        a, b = self.waiting(), self.waiting(name="Another")
        real = intake.review

        def one_fails(path, item_id, *args, **kw):
            if item_id == a:
                raise core.BacklogError("no room")
            return real(path, item_id, *args, **kw)

        state = {}
        with mock.patch.object(intake, "review", one_fails):
            self.assertEqual(self.settle(state)["events"],
                             [["card-skipped", {"item": a, "error": "no room"}]])
            self.assertEqual(self.settle(state)["events"], [])      # told once
        self.assertEqual(state["cardsNoted"], [a])
        self.settle(state)
        self.assertEqual(state["cardsNoted"], [])
        self.assertEqual((self.obj(a)["stage"], self.obj(b)["stage"]), ("build", "build"))

    def test_an_event_is_written_before_a_later_item_fails(self):
        a, b = self.blocked_card(), self.waiting(name="Another")
        self.put(a, retried=True)
        found = []
        with mock.patch.object(intake, "review", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                settle.settle(self.path, store.load_config(self.path), {}, NOW,
                              lambda type_, fields: found.append(type_))
        self.assertEqual((found, self.obj(a)["stage"]), (["item-parked"], "parked"))

    def test_a_closed_item_and_a_damaged_card_are_left(self):
        for review in ("x", {"reasons": None}, {"reasons": []}, {"reasons": [5]},
                       {"reasons": ["something-new"]}):
            self.assertIsNone(settle.action({"status": "new", "factory": {
                "stage": "decide", "review": review}}, store.load_config(self.path)))
        a = self.waiting()
        self.close(a, "shipped")
        self.assertIsNone(settle.action(self.item(a), store.load_config(self.path)))

    def test_own_work_keeps_its_route_where_risk_decides(self):
        for up_to, expected in (("kinds", "operator-merges"), ("high", "hands-off")):
            cfg = store.load_config(self.path)
            cfg["merge"]["upTo"] = up_to
            store.save_config(self.path, cfg)
            a = self.waiting(triage=cards.triage_record("hands-off"), name="Own " + up_to)
            data = self.data()
            core.get_item(data, a)["origin"] = {"by": "factory", "item": self.b, "from": "build",
                                                "at": store.iso(NOW), "text": "0" * 64}
            data["schemaVersion"] = 15
            core.save(self.path, data)
            self.review(a, "accept", by="factory")
            placed = self.obj(a)
            self.assertEqual(placed["triage"]["route"], expected)


if __name__ == "__main__":
    unittest.main()
