"""factory_notify: what is said on Telegram. The texts, the pure plan of what
should have been said against what was said, quiet hours, the digest, and
the tick's send step against the local fake of the Bot API. No test reaches
Telegram and no test sleeps."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))     # support
from support import not_on_windows  # noqa: E402
not_on_windows("release 2: what the factory says")

import copy
import io
import itertools
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
SCRIPTS = TESTS.parent / "skills" / "new-product-backlog" / "scripts"
EDITOR = TESTS.parent / "skills" / "new-product-backlog" / "templates" / "editor.html"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(TESTS))

# A test process can never start the real claude or reach Telegram: see
# factory_runner.NO_REAL_RUNS_ENV.
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import core  # noqa: E402
import factory  # noqa: E402
import factory_asks as asks  # noqa: E402
import factory_decisions as decisions  # noqa: E402
import factory_events as events  # noqa: E402
import factory_notify as notify  # noqa: E402
import factory_store as store  # noqa: E402
import factory_telegram as telegram  # noqa: E402
from fake_telegram import FakeTelegram, TOKEN  # noqa: E402
from support import requires_node, run_tab, temporary_work_dir  # noqa: E402

NOW = datetime(2026, 12, 19, 15, 0, 0, tzinfo=timezone.utc)   # 10:00 in New York
RAISED = store.iso(NOW - timedelta(hours=1))
DEADLINE = NOW + timedelta(hours=47)
SINCE = store.iso(NOW - timedelta(minutes=30))
KEY = "0123abcd"


def options(n=2):
    return [{"key": k, "label": f"Option {k}", "leadsTo": f"The build does {k}."}
            for k in core.OPTION_KEYS[:n]]


def decision(n=1, reversible=True, answer=None, **over):
    found = {"id": f"Q{n}", "question": f"Which format does export {n} use?",
             "context": "CONTEXT LINE of the decision.",
             "options": options(), "recommended": "a", "reversible": reversible,
             "door": None if reversible else "money", "raisedAt": RAISED,
             "raisedBy": "factory", "deadline": store.iso(DEADLINE) if reversible else None}
    if answer is not None:
        found["answer"] = answer
    found.update(over)
    return found


def item(item_id="BL-012", name="Export the report", stage="decide", decided=None, **obj):
    factory = {"stage": stage, "stageSince": SINCE, "attempts": {}}
    if decided is not None:
        factory["decisions"] = decided
    factory.update(obj)
    return {"id": item_id, "name": name, "status": "new", "priority": "medium",
            "factory": factory}


def config(**notify_over):
    cfg = copy.deepcopy(store.DEFAULT_CONFIG)
    cfg["enabled"] = True
    cfg["stages"]["questions"]["mode"] = "report"
    cfg["notify"]["telegram"] = "on"
    cfg["notify"].update(notify_over)
    return cfg


def a_state(notified=None, **over):
    state = copy.deepcopy(store.EMPTY_STATE)
    state["notified"] = notified
    state.update(over)
    return state


def entry(digest, message_id=1, closed=False):
    return {"digest": digest, "messageId": message_id, "at": RAISED, "closed": closed}


def by_do(actions, *dos):
    return [a for a in actions if a["do"] in dos]


# ------------------------------------------------------------------ texts ----

class PlainTest(unittest.TestCase):
    def test_one_line_no_control_no_fence_and_cut(self):
        text = notify.plain("a\nb\tc\x1b[31m\u2028d\u2029e\x85f", 100)
        self.assertNotRegex(text, "[\x00-\x1f\x7f\x85\u2028\u2029]")
        self.assertEqual(text, "a b c [31m d e f")
        self.assertNotIn("```", notify.plain("x ```` y ``````", 100))
        self.assertEqual(notify.plain("x" * 50, 10), "xxxxxxx...")
        self.assertEqual(notify.plain(None, 10), "")

    def test_bidi_controls_and_lone_surrogates_are_dropped(self):
        self.assertEqual(notify.plain("a\u202eb\ud800c", 10), "abc")


class DecisionTextTest(unittest.TestCase):
    CONTEXT = "CONTEXT LINE of the decision."       # decision()'s

    def setUp(self):
        self.item = item()

    def text(self, d=None, mode="on", detail="full", tz="UTC", now=NOW, buttons=True,
             project="proj"):
        return notify.decision_text(project, self.item, d or decision(), mode, detail, tz,
                                    now=now, buttons=buttons)

    def test_full(self):
        self.assertEqual(self.text(decision(context="It decides what can read the file.")),
                         "\n".join([
                             "proj: BL-012 Export the report",
                             "It decides what can read the file.",
                             "Which format does export 1 use?",
                             "A: Option a. The build does a.",
                             "B: Option b. The build does b.",
                             "Recommended: A.",
                             "If you do not answer by 2026-12-21 14:00 UTC, the factory goes "
                             "with Option a."]))

    def test_a_label_that_ends_with_a_full_stop_prints_one(self):
        for label in ("Keep it.", "Keep it..."):
            d = decision(options=[{"key": "a", "label": label, "leadsTo": "Nothing changes."},
                                  {"key": "b", "label": "Drop it", "leadsTo": "It goes."}])
            with self.subTest(label=label):
                text = self.text(d)
                self.assertIn("\nA: Keep it. Nothing changes.\nB: Drop it. It goes.\n", text)
                self.assertTrue(text.endswith("the factory goes with Keep it."), text)

    def test_a_decision_with_no_context_has_no_line_for_it(self):
        bare = decision()
        del bare["context"]
        for d in (bare, decision(context=""), decision(context=None)):
            with self.subTest(context=d.get("context")):
                self.assertEqual(self.text(d).split("\n")[:2],
                                 ["proj: BL-012 Export the report",
                                  "Which format does export 1 use?"])

    def test_minimal_and_the_digest_hold_no_context(self):
        # The digest is what says whether a message is sent again: a context
        # in it would send every open question again after an upgrade.
        self.assertNotIn(self.CONTEXT, self.text(detail="minimal"))
        self.assertEqual(decisions.digest(decision()),
                         decisions.digest(decision(context="Something else.")))
        self.assertEqual(decisions.digest(decision()),
                         decisions.digest(decision(detail="The exact meaning.")))

    def test_the_deadline_in_the_configured_zone_and_each_mode(self):
        self.assertTrue(self.text(tz="America/New_York").endswith(
            "If you do not answer by 2026-12-21 09:00 EST, the factory goes with Option a."))
        self.assertTrue(self.text(tz="No/Such_Zone").endswith("14:00 UTC, the factory goes with "
                                                              "Option a."))
        self.assertTrue(self.text(mode="report").endswith(
            "\nThis waits for your answer. The factory chooses nothing by itself in this "
            "project. Left to itself it would go with Option a at 2026-12-21 14:00 UTC."))
        late = DEADLINE + timedelta(seconds=1)
        self.assertTrue(self.text(now=late).endswith(
            "\nThe time to answer has passed. The factory goes with Option a the next time it "
            "runs."))
        self.assertTrue(self.text(mode="report", now=late).endswith(
            "Left to itself it would have gone with Option a by now."))
        self.assertTrue(self.text(decision(recommended="z")).endswith(
            "\nThis waits for your answer. Nothing is chosen for you."))

    def test_a_doubted_precedent_waits_for_the_operator(self):
        said = ("\nAn earlier answer of yours may fit here, but the factory is not sure it does. "
                "This waits for your answer.")
        doubted = decision(deadline=None, suggested={"precedent": "D-001", "option": "a",
                                                     "fits": False})
        for mode in ("on", "report"):
            with self.subTest(mode=mode):
                self.assertTrue(self.text(doubted, mode=mode).endswith(said))
        # A row from before, still holding a deadline, says the same.
        older = dict(doubted, deadline=store.iso(DEADLINE))
        self.assertTrue(self.text(older, now=DEADLINE + timedelta(seconds=1)).endswith(said))
        fits = decision(suggested={"precedent": "D-001", "option": "a", "fits": True})
        self.assertTrue(self.text(fits).endswith("the factory goes with Option a."))

    WAITS = "This one waits for you, with no deadline: "

    def test_a_flagged_decision_says_that_it_waits_and_where_to_answer(self):
        cases = [({}, decisions.STATED, "the factory judged that it may be hard to undo."),
                 ({}, "money", "it was flagged as possibly hard to undo."),
                 ({"triage": {"door": {"name": "database"}}}, "database",
                  "it was flagged as possibly hard to undo.")]
        cfg = copy.deepcopy(store.DEFAULT_CONFIG)
        for obj, door, said in cases:
            with self.subTest(door=door, obj=obj):
                self.item = item(**obj)
                d = decision(reversible=False, door=door)
                text = self.text(d)
                self.assertTrue(text.endswith(
                    "\n" + self.WAITS + said + "\nAnswer in the Decisions tab."), text)
                # Where no cause is named, the words of the tab and the command line.
                self.assertIn("\n" + decisions.waits_text(self.item, d, cfg, NOW, "")["text"]
                              + "\n", text)
                self.assertNotIn("goes with", text)
                self.assertIsNone(notify.decision_buttons(KEY, "BL-012", d))

    def test_what_flagged_a_decision_never_leaves_the_computer(self):
        cfg = copy.deepcopy(store.DEFAULT_CONFIG)
        for matched, cause in (("path db/migrations/0001.sql", "db/migrations/0001.sql"),
                               ('word "migration" in the description',
                                'word "migration" in the description')):
            with self.subTest(matched=matched):
                self.item = item(triage={"door": {"name": "database", "matched": matched}})
                d = decision(reversible=False, door="database")
                # The tab and the command line name the cause.
                self.assertIn(cause, decisions.waits_text(self.item, d, cfg, NOW, "")["text"])
                text = self.text(d)
                self.assertNotIn(cause, text)
                self.assertNotIn("because of", text)
                self.assertNotIn("migration", text)
                self.assertTrue(text.endswith("\n" + asks.WAITS["door-plain"]
                                              + "\nAnswer in the Decisions tab."), text)
                self.assertIsNone(notify.decision_buttons(KEY, "BL-012", d))

    def test_a_damaged_row_still_says_that_it_waits(self):
        d = decision(reversible=False)
        for obj in ({"triage": 7}, {"triage": {"door": "x"}}, {"triage": {"door": {"matched": 7}}}):
            with self.subTest(obj=obj):
                self.item = item(**obj)
                self.assertIn(self.WAITS, self.text(d))
        self.item = {"id": "BL-012", "name": "Export the report", "factory": None}
        self.assertIn(self.WAITS, self.text(d))

    def test_without_buttons_it_says_where_to_answer(self):
        self.assertTrue(self.text(buttons=False).endswith("\nAnswer in the Decisions tab."))
        self.assertNotIn("Answer in the Decisions tab.", self.text())

    def test_minimal(self):
        self.assertEqual(self.text(detail="minimal"), "A decision is waiting on BL-012.")
        self.assertEqual(self.text(decision(reversible=False), detail="minimal"),
                         "A decision is waiting on BL-012.")

    def test_four_options_at_their_limits_fit_and_nothing_is_cut_but_the_name(self):
        self.item = item(name="N" * 200)
        long = decision(question="Q" * core.QUESTION_MAX, context="C" * core.CONTEXT_MAX, options=[
            {"key": k, "label": k.upper() * core.LABEL_MAX, "leadsTo": "L" * core.LEADS_TO_MAX}
            for k in core.OPTION_KEYS])
        text = self.text(long, project="P" * 300)
        self.assertLessEqual(len(text), notify.MESSAGE_MAX)
        self.assertIn("\n" + "C" * core.CONTEXT_MAX + "\n" + "Q" * core.QUESTION_MAX + "\n", text)
        for k in core.OPTION_KEYS:
            self.assertIn(f"{k.upper()}: {k.upper() * core.LABEL_MAX}. {'L' * core.LEADS_TO_MAX}",
                          text)
        self.assertIn("N" * 77 + "...", text)
        self.assertNotIn("N" * 78, text)

    def test_over_the_limit_the_context_goes_first_then_leads_to_then_the_name(self):
        whole = self.text()
        parts = (self.CONTEXT, "The build does a.", "Export the report")
        self.assertTrue(all(part in whole for part in parts))
        # Each message is made too long for its limit by one unit: one more
        # part goes, and no other. The question and the labels never go.
        for kept in (3, 2, 1, 0):
            with self.subTest(kept=kept):
                self.assertEqual([part in whole for part in parts],
                                 [n >= 3 - kept for n in range(3)])
                self.assertIn("Which format does export 1 use?", whole)
                self.assertIn("A: Option a.", whole)
                size = units(whole)
                with mock.patch.object(notify, "MESSAGE_MAX", size):
                    self.assertEqual(self.text(), whole)           # at the bound: whole
                if kept:
                    with mock.patch.object(notify, "MESSAGE_MAX", size - 1):
                        whole = self.text()

    def test_the_context_is_counted_in_utf16_units(self):
        rocket = decision(context="\U0001F680" * 100)
        size = units(self.text(rocket))
        with mock.patch.object(notify, "MESSAGE_MAX", size):
            self.assertIn("\U0001F680", self.text(rocket))
        with mock.patch.object(notify, "MESSAGE_MAX", size - 1):
            self.assertNotIn("\U0001F680", self.text(rocket))

    def test_text_from_files_is_one_plain_line_and_holds_no_path(self):
        self.item = item(name="Export\nthe ```report```\x1b[2J")
        d = decision(question="Which\u2028format?",
                     context="See ~/notes/plan.txt\nor www.example.com\x1b[1A")
        text = self.text(d, project="my\nproj")
        lines = text.split("\n")
        self.assertEqual(lines[0], "my proj: BL-012 Export the ``report`` [2J")
        self.assertNotIn("```", text)
        self.assertNotRegex(text, "[\x00-\x09\x0b-\x1f\u2028\u2029]")
        self.assertEqual(lines[1], "See \u2026/plan.txt or www[.]example[.]com [1A")
        self.assertEqual(lines[2], "Which format?")
        self.assertNotIn("~/", text)


class DeadlineWordingTest(unittest.TestCase):
    """The deadline sentence has the Decisions tab's words: every sentence of
    DEADLINE_TEXTS, and the two only the tab and the server say. The first
    two tests read the page, so they hold where node is missing. The others
    run dxDeadlineText beside Python's own functions on the same decisions."""

    def block(self):
        """dxDeadlineText with its joined strings as one."""
        html = EDITOR.read_text(encoding="utf-8")
        block = html.split("// <dxDeadlineText>")[1].split("// </dxDeadlineText>")[0]
        return re.sub(r'"\s*\+\s*"', "", block)

    def in_order(self, sentence, block):
        """Whether the fragments of `sentence` of at least four characters
        occur in `block` in the same order. Returns the missing one or None."""
        at = 0
        for piece in re.split(r"\{[a-z]+\}", sentence):
            if len(piece) < 4:
                continue
            found = block.find(piece, at)
            if found < 0:
                return piece
            at = found + len(piece)
        return None

    def test_each_sentence_is_in_dxDeadlineText_in_order(self):
        block = self.block()
        self.assertEqual(len(notify.DEADLINE_TEXTS), 6)
        texts = dict(notify.DEADLINE_TEXTS, **{k: asks.WAITS[k] for k in ("on-stopped", "door-plain")})
        for name, sentence in texts.items():
            with self.subTest(name=name):
                self.assertIsNone(self.in_order(sentence, block))

    def test_the_check_sees_a_changed_or_reordered_sentence(self):
        block = self.block()
        self.assertEqual(self.in_order("If nobody replies by {when}, the factory goes with {label}.",
                                       block), "If nobody replies by ")
        self.assertEqual(self.in_order("If you do not answer by {when}. The time to answer has passed. "
                                       "The factory goes with {label}.", block),
                         ". The time to answer has passed. The factory goes with ")

    AT = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
    OPTIONS = [{"key": "a", "label": "Use SQLite", "leadsTo": "One file."},
               {"key": "b", "label": 'Two "rows" <b>', "leadsTo": "Two."}]

    def ending(self, label):
        return {"options": [dict(self.OPTIONS[0], label=label), self.OPTIONS[1]]}

    def decision(self, **over):
        return dict({"id": "Q1", "question": "Which?", "options": self.OPTIONS, "recommended": "a",
                     "reversible": True, "door": None, "deadline": "2026-12-20T12:00:00Z"}, **over)

    def cases(self):
        """Every sentence, on both sides of the deadline and at its second."""
        kinds = [{}, {"recommended": "b"}, {"recommended": "zz"}, {"options": []}, {"deadline": None},
                 {"suggested": {"precedent": "D-1", "option": "a", "fits": False}},
                 {"suggested": {"precedent": "D-1", "option": "a", "fits": True}},
                 self.ending("Keep it."), self.ending("Wait and see..."), self.ending("...")]
        return [(self.decision(**over), mode, self.AT + timedelta(seconds=s))
                for over in kinds for mode in ("on", "report", "off") for s in (-60, -1, 0, 60)]

    def tab(self, decision, mode, now, waits=False):
        return [decision, int(now.timestamp() * 1000), mode, waits]

    CALL = "dxDeadlineText(c[0], c[1], c[2], c[3])"

    @requires_node
    def test_the_tab_says_what_telegram_says(self):
        cases = self.cases()
        said = [notify.deadline_text(d, mode, "UTC", now) for d, mode, now in cases]
        self.assertEqual(run_tab(["dxDeadlineText"], self.CALL,
                                 [self.tab(*case) for case in cases]), said)
        self.assertIn("If you do not answer by 2026-12-20 12:00 UTC, the factory goes with Keep "
                      "it.", said)
        self.assertIn("The time to answer has passed. The factory goes with Wait and see the next "
                      "time it runs.", said)
        # Each of the six is among them: fill the marks and look for the rest.
        for name, sentence in notify.DEADLINE_TEXTS.items():
            pieces = [p for p in re.split(r"\{[a-z]+\}", sentence) if p]
            self.assertTrue(any(all(p in text for p in pieces) for text in said), name)

    @requires_node
    def test_a_line_that_changes_with_the_time_is_the_servers_sentence_at_that_moment(self):
        """The server words such a line too (questionsAsk's waits, which the
        command line prints): at the same moment the tab says the same."""
        cfg = json.loads(json.dumps(store.DEFAULT_CONFIG))
        cases, said = [], []
        for d, mode, now in self.cases():
            if mode == "off":
                continue
            cfg["stages"]["questions"]["mode"] = mode
            item = {"id": "BL-001", "name": "n", "factory": {
                "stage": "decide", "stageSince": "2026-12-18T12:00:00Z", "attempts": {},
                "questions": {"screenedAt": "2026-12-18T12:00:00Z"}, "decisions": [d]}}
            for stopped in (False, True):
                got = decisions.waits_text(item, d, cfg, now, "2026-12-20 12:00 UTC", stopped)
                if got["clock"]:
                    cases.append(self.tab(d, mode, now, stopped))
                    said.append(got["text"])
        self.assertGreater(len(said), 20)
        self.assertIn("The time to answer has passed. The factory goes with Use SQLite once it is "
                      "running again.", said)
        self.assertEqual(run_tab(["dxDeadlineText"], self.CALL, cases), said)

    @requires_node
    def test_a_flagged_decision_is_said_without_a_reason_the_tab_does_not_know(self):
        flagged = [self.decision(reversible=value) for value in (False, None, "true", 1)]
        got = run_tab(["dxDeadlineText"], self.CALL, [self.tab(d, "on", self.AT) for d in flagged])
        self.assertEqual(set(got), {asks.WAITS["door-plain"]})


class ButtonsTest(unittest.TestCase):
    def test_one_row_per_option_in_the_decisions_order(self):
        d = decision(options=options(3), recommended="b")
        digest = decisions.digest(d)
        self.assertEqual(notify.decision_buttons(KEY, "BL-012", d), [
            [{"text": "A", "callback_data": f"d:{KEY}:BL-012:Q1:a:{digest}"}],
            [{"text": "B (recommended)", "callback_data": f"d:{KEY}:BL-012:Q1:b:{digest}"}],
            [{"text": "C", "callback_data": f"d:{KEY}:BL-012:Q1:c:{digest}"}]])

    def test_none_for_a_one_way_door_for_minimal_and_over_64_bytes(self):
        self.assertIsNone(notify.decision_buttons(KEY, "BL-012", decision(reversible=False)))
        self.assertIsNone(notify.decision_buttons(KEY, "BL-012", decision(), detail="minimal"))
        self.assertIsNone(notify.decision_buttons(KEY, "BL-" + "1" * 40, decision()))
        self.assertIsNone(notify.decision_buttons(KEY, "BL-012", decision(options=[])))


class SettledTextTest(unittest.TestCase):
    def test_full_and_minimal(self):
        d = decision(answer={"option": "b", "by": "operator", "via": "tab", "at": SINCE})
        self.assertEqual(notify.settled_text("proj", item(), d, "full"), "\n".join([
            "proj: BL-012 Export the report", "Which format does export 1 use?",
            "Answered: Option b. The build does b. (you)"]))
        self.assertEqual(notify.settled_text("proj", item(), d, "minimal"),
                         "The decision on BL-012 is settled.")
        by_default = decision(answer={"option": "a", "by": "default", "at": SINCE})
        self.assertTrue(notify.settled_text("proj", item(), by_default, "full").endswith(
            "(the default at the deadline)"))


def board_like(items, state=None, cfg=None, project="proj"):
    return notify.status_like({"items": items}, cfg or config(), state or a_state(), project)


class AlertsTest(unittest.TestCase):
    def test_a_parked_item(self):
        parked = item("BL-007", "Import", stage="parked", parkedFrom="triage",
                      parkedReason="triage failed 3 times: see /Users/me/proj/run/result.json")
        found = notify.alerts(board_like([parked]))
        self.assertEqual(found, {f"parked:BL-007:{SINCE}":
                                 "proj: BL-007 Import has stopped: working out how to build it "
                                 "failed 3 times. Last problem: see \u2026/result.json. Send it back "
                                 "with a note, or take it out of the factory."})

    def test_an_operator_hold_and_not_a_probe_hold(self):
        held = a_state(hold={"kind": "connectors", "since": SINCE,
                             "detail": "the run had an MCP server it was not given"})
        self.assertEqual(notify.alerts(board_like([], held)), {
            f"hold:connectors:{SINCE}": "proj: The factory has paused itself because a run "
                                        "loaded tools it was not given: the run had an MCP "
                                        "server it was not given. Nothing is built until they "
                                        "are gone. Then run factory resume."})
        probe = a_state(hold={"kind": "limit", "since": SINCE, "detail": "the limit"})
        self.assertEqual(notify.alerts(board_like([], probe)), {})

    def test_an_unverified_hold_for_an_unmeasured_stream_says_its_cause_and_its_exit(self):
        # The runner's own sentences (a full build's task line in a shape
        # nobody measured), whole: each fits what an alert keeps of a detail.
        import factory_runner
        exit_ = "set the build levels' method to direct or upgrade the plugin"
        self.assertEqual(factory_runner.UNMEASURED_EXIT, exit_)
        # The longest of each: a version of VERSION_MAX and a type of SHOWN_MAX.
        version, shown = "9" * factory_runner.VERSION_MAX, "'" + "t" * 29 + "\u2026'"
        self.assertEqual(len(shown), factory_runner.SHOWN_MAX)
        whats = (factory_runner.OTHER_SHAPE.format(shown=shown), factory_runner.AGENT_SHAPE,
                 factory_runner.NO_AGENT_LINES, factory_runner.UNSEEN_TYPE.format(shown=shown),
                 factory_runner.UNSEEN_BACKGROUND, factory_runner.UNSEEN_DEPTH)
        details = [factory_runner.UNMEASURED_DETAIL.format(version=version, what=what,
                                                           remedy=exit_) for what in whats]
        details.append("Claude Code 2.1.327 printed a task line this plugin did not measure "
                       "('remote_agent'): " + exit_)
        for detail in details:
            with self.subTest(detail=detail):
                self.assertLessEqual(len(detail), notify.REASON_MAX)
                held = a_state(hold={"kind": "unverified", "since": SINCE, "detail": detail})
                self.assertEqual(notify.alerts(board_like([], held)), {
                    f"hold:unverified:{SINCE}": "proj: The factory has paused itself because "
                                                "it could not confirm that its last run kept to "
                                                f"its rules: {detail}. Nothing is built until "
                                                "you have checked. Then run factory resume."})

    def test_a_failed_commit(self):
        failed = a_state(commitFailed={"at": SINCE, "reason": "hook /repo/.git/hooks/pre-commit "
                                                              "exited 1"})
        self.assertEqual(notify.alerts(board_like([], failed)), {
            f"commit:{SINCE}": "proj: The factory could not save its changes to git: hook "
                               "\u2026/pre-commit exited 1. Nothing is lost; the changes wait "
                               "until a commit works."})

    def test_every_alert_says_the_sentence_of_the_same_key_as_the_tab(self):
        # A long text with links in it: it is shortened, and what to do is whole.
        long = "see https://a.example/b @me " * 60
        state = a_state(hold={"kind": "model", "since": SINCE, "detail": long},
                        commitFailed={"at": SINCE, "since": RAISED, "reason": long},
                        mergeError={"since": RAISED, "reason": long})
        parked = item("BL-007", "Import", stage="parked", parkedReason=f"build failed 3 times: {long}")
        like = board_like([parked], state)
        found = notify.alerts(like)
        said = {alert["key"]: alert["text"] for alert in notify.asks.standing(like)}
        self.assertEqual(set(found), set(said))
        ends = {"hold": "then run factory resume.", "commit": "wait until a commit works.",
                "merge": "tries again by itself.", "parked": "take it out of the factory."}
        for key, text in found.items():
            with self.subTest(key=key):
                self.assertEqual(text, "proj: " + notify.plain(said[key], 5000))
                self.assertTrue(text.endswith(ends[key.split(":")[0]]), text)
                self.assertNotIn("https:/", text)
                self.assertLessEqual(units(text), notify.MESSAGE_MAX)

    def test_a_record_of_a_wrong_shape_still_says_something(self):
        # The key is Telegram's; a sentence standing() keys otherwise is not looked for.
        odd = a_state(mergeError={"since": "", "reason": "r"})
        self.assertEqual(notify.alerts(board_like([], odd)), {
            "merge:": "proj: Something about the factory needs a look. Run factory doctor."})

    def test_minimal(self):
        parked = item("BL-007", "Import", stage="parked", parkedFrom="triage")
        state = a_state(hold={"kind": "model", "since": SINCE, "detail": "x"},
                        commitFailed={"at": SINCE, "reason": "r"})
        found = notify.alerts(board_like([parked], state, config(detail="minimal")))
        self.assertEqual(sorted(found.values()), ["A commit failed.", "BL-007 is parked.",
                                                  "The factory is held: model."])


class QuietTest(unittest.TestCase):
    NIGHT = [{"days": list(notify.windows.DAYS), "start": "22:00", "end": "07:00",
              "tz": "America/New_York"}]

    def test_the_end_of_the_window_now_is_in(self):
        cfg = config(quiet=self.NIGHT)
        night = datetime(2026, 12, 19, 4, 0, tzinfo=timezone.utc)      # 23:00 in New York
        self.assertEqual(notify.quiet(cfg, night),
                         datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc))
        self.assertIsNone(notify.quiet(cfg, NOW))
        self.assertIsNone(notify.quiet(config(), night))


class DigestDueTest(unittest.TestCase):
    def test_the_local_day_once_its_time_has_passed(self):
        cfg = config(digest={"at": "08:00", "tz": "America/New_York"})
        early = datetime(2026, 12, 19, 12, 59, tzinfo=timezone.utc)     # 07:59 in New York
        self.assertIsNone(notify.digest_due(cfg, {}, early))
        self.assertEqual(notify.digest_due(cfg, {}, NOW), "2026-12-19")
        self.assertIsNone(notify.digest_due(cfg, {"digestDay": "2026-12-19"}, NOW))
        self.assertEqual(notify.digest_due(cfg, {"digestDay": "2026-12-18"}, NOW), "2026-12-19")
        late = datetime(2026, 12, 20, 2, 0, tzinfo=timezone.utc)        # still the 19th there
        self.assertIsNone(notify.digest_due(cfg, {"digestDay": "2026-12-19"}, late))

    def test_a_zone_that_cannot_be_loaded_is_utc(self):
        cfg = config(digest={"at": "14:30", "tz": "No/Such_Zone"})
        self.assertEqual(notify.digest_due(cfg, {}, NOW), "2026-12-19")
        self.assertIsNone(notify.digest_due(cfg, {}, NOW - timedelta(hours=1)))


def an_event(type_, ts=NOW - timedelta(hours=1), **fields):
    return dict({"ts": store.iso(ts), "type": type_}, **fields)


DAY_EVENTS = [
    an_event("run-finished", stage="groom", item="BL-020", outcome="ok"),
    an_event("run-finished", stage="probe", outcome="ok"),
    an_event("run-finished", stage="triage", item="BL-020", outcome="ok"),
    an_event("stage-advanced", item="BL-020", stage="groom", to="triage"),
    an_event("closed", item="BL-010", status="shipped"),
    an_event("closed", item="BL-011", status="discarded"),
    an_event("questions-screened", item="BL-021", asked=1, assumed=3, answered=1, dropped=0),
    an_event("decision-settled", item="BL-021", decision="Q2", by="default", option="a"),
    an_event("decision-settled", item="BL-021", decision="Q3", by="precedent", option="b",
             precedent="D-004"),
    an_event("decision-settled", item="BL-021", decision="Q1", by="operator", option="b"),
]


class DigestTextTest(unittest.TestCase):
    def setUp(self):
        hold = {"kind": "overage", "since": SINCE, "detail": "extra usage"}
        self.items = [
            item("BL-012", "Export", decided=[decision(1), decision(2)]),
            item("BL-013", "Continue me", decided=[],
                 questions={"screenedAt": SINCE}),
            item("BL-014", "Review me", review={"since": SINCE, "reasons": ["too-many-questions"]}),
            item("BL-015", "Stuck", stage="parked", parkedFrom="groom"),
            item("BL-016", "Busy", stage="groom")]
        self.like = board_like(self.items, a_state(hold=hold))

    def test_needs_you_then_done_then_assumed(self):
        text = notify.digest_text("proj", self.like, DAY_EVENTS, "full")
        self.assertEqual(text, "\n".join([
            "proj: daily digest.",
            "Needs you:",
            "- The factory has paused itself because its work started to spend extra-usage "
            "credits. Nothing is built until you have decided about that. Then run factory "
            "resume.",
            "- BL-012 Export: 2 open decisions.",
            "- BL-013 Continue me: waiting for Continue.",
            "- BL-014 Review me: a review card waits.",
            "- BL-015 Stuck: has stopped.",
            "Done in the last 24 hours:",
            "- Runs: 2.",
            "- BL-020: groom to triage.",
            "- BL-010: shipped.",
            "In place of asking:",
            "- Assumed: 3. Settled by default or precedent: 2.",
            "- BL-021 Q2: the default at the deadline.",
            "- BL-021 Q3: precedent D-004."]))

    def test_what_the_factory_did_in_place_of_asking(self):
        found = [
            an_event("pr-merged", item="BL-030", number=3, by="factory", risk="medium"),
            an_event("pr-merged", item="BL-031", number=4, by="operator"),
            an_event("pr-merged", item="BL-032", number=5, by="factory", risk="odd"),
            an_event("decision-settled", item="BL-030", decision="Q1", by="factory"),
            an_event("decision-settled", item="BL-030", decision="Q2", by="factory"),
            an_event("review-settled", item="BL-040", action="accept", by="factory",
                     groomVerdict="split", split=["BL-041", "BL-042"]),
            an_event("review-settled", item="BL-043", action="accept", by="factory",
                     groomVerdict="merge", mergedInto="BL-007"),
            an_event("review-settled", item="BL-044", action="accept", by="factory",
                     groomVerdict="retire"),
            # Not said: an ordinary accept, a second look, and what the operator did.
            an_event("review-settled", item="BL-045", action="accept", by="factory",
                     groomVerdict="revise"),
            an_event("review-settled", item="BL-046", action="send-back", by="factory",
                     groomVerdict="retire"),
            an_event("review-settled", item="BL-047", action="accept", by="operator",
                     groomVerdict="retire")]
        text = notify.digest_text("proj", board_like([]), found, "full")
        self.assertEqual(text, "\n".join([
            "proj: daily digest.", "Needs you:", "- Nothing.",
            "Done in the last 24 hours:", "- Runs: 0.",
            "- BL-030: shipped, merged by the factory (medium risk).",
            "- BL-031: shipped, merged by you.",
            "- BL-032: shipped, merged by the factory.",
            "- BL-040: split by the factory into BL-041, BL-042.",
            "- BL-043: combined with BL-007 by the factory.",
            "- BL-044: dropped by the factory.",
            "In place of asking:",
            "- Assumed: 0. Settled by default or precedent: 0. Settled by the factory: 2."]))
        minimal = notify.digest_text("proj", board_like([]), found, "minimal")
        self.assertIn("3 items split, combined or dropped by the factory, ", minimal)
        self.assertTrue(minimal.endswith("0 settled by default or precedent, 2 settled by the "
                                         "factory."), minimal)
        self.assertNotIn("BL-0", minimal)

    def test_an_unscreened_item_is_not_waiting_for_continue(self):
        # Put at decide by hand before any screen: Continue refuses it, so
        # the digest does not ask for it.
        like = board_like([item("BL-017", "Never screened", decided=[])])
        text = notify.digest_text("proj", like, [], "full")
        self.assertNotIn("waiting for Continue", text)
        self.assertIn("- Nothing.", text)
        minimal = notify.digest_text("proj", like, [], "minimal")
        self.assertIn("0 waiting for Continue", minimal)

    def test_nothing_to_say(self):
        text = notify.digest_text("proj", board_like([]), [], "full")
        self.assertEqual(text, "\n".join([
            "proj: daily digest.", "Needs you:", "- Nothing.",
            "Done in the last 24 hours:", "- Runs: 0.",
            "In place of asking:", "- Assumed: 0. Settled by default or precedent: 0."]))

    def test_minimal_is_counts_only(self):
        text = notify.digest_text("proj", self.like, DAY_EVENTS, "minimal")
        self.assertEqual(text, "\n".join([
            "Daily digest.",
            "Needs you: 2 open decisions, 1 waiting for Continue, 1 review card, 1 parked, "
            "1 operator hold, 0 pull requests to merge, 0 with a failed check, 0 to push, "
            "0 to look at.",
            "Last 24 hours: 2 runs, 1 advanced, 1 shipped (0 merged by the factory, 0 by you), "
            "0 sent back to build, 0 pull requests closed, 0 left with a pull request or "
            "branch.",
            "In place of asking: 3 assumed, 2 settled by default or precedent."]))
        for name in ("Export", "BL-0", "proj"):
            self.assertNotIn(name, text)

    def test_cut_to_3900_ending_more_in_the_editor(self):
        many = [item(f"BL-{n:03d}", "N" * 80, stage="parked") for n in range(100, 200)]
        text = notify.digest_text("proj", board_like(many), [], "full")
        self.assertLessEqual(len(text), notify.DIGEST_MAX)
        self.assertTrue(text.endswith("\nMore in the editor."))
        self.assertTrue(all(len(line) <= 120 for line in text.split("\n")))


# ------------------------------------------------------------------- plan ----

class PlanTest(unittest.TestCase):
    def plan(self, items, notified=None, cfg=None, now=NOW, found=None, **state):
        cfg = cfg or config(digest={"at": "23:00", "tz": "UTC"})
        return notify.plan({"items": items}, cfg, a_state(notified, **state), now,
                           project="proj", key=KEY, events=found)

    def notified(self, decided=None, alerts=None, **more):
        found = {"decisions": decided or {}, "alerts": alerts or {}}
        found.update(more)
        return found

    def test_a_new_decision_is_sent_with_its_buttons(self):
        d = decision()
        actions = self.plan([item(decided=[d])])
        self.assertEqual(len(actions), 1)
        sent = actions[0]
        self.assertEqual((sent["do"], sent["key"], sent["kind"], sent["digest"]),
                         ("send", "BL-012:Q1", "decision", decisions.digest(d)))
        self.assertEqual(sent["buttons"], notify.decision_buttons(KEY, "BL-012", d))
        self.assertTrue(sent["text"].startswith("proj: BL-012 Export the report\n"))

    def test_a_decision_already_sent_is_not_sent_again(self):
        d = decision()
        said = self.notified({"BL-012:Q1": entry(decisions.digest(d))})
        self.assertEqual(self.plan([item(decided=[d])], said), [])

    def test_a_replaced_decision_edits_the_old_message_then_sends(self):
        d = decision()
        said = self.notified({"BL-012:Q1": entry("deadbeef", message_id=7)})
        actions = self.plan([item(decided=[d])], said)
        self.assertEqual([(a["do"], a["kind"]) for a in actions],
                         [("edit", "replaced"), ("send", "decision")])
        self.assertEqual((actions[0]["messageId"], actions[0]["text"], actions[0]["buttons"]),
                         (7, "This question was replaced.", None))

    def test_one_settled_in_the_tab_is_edited_without_buttons(self):
        d = decision(answer={"option": "b", "by": "operator", "via": "tab", "at": SINCE})
        said = self.notified({"BL-012:Q1": entry(decisions.digest(d), message_id=5)})
        actions = self.plan([item(decided=[d])], said)
        self.assertEqual([(a["do"], a["kind"], a["messageId"], a["buttons"]) for a in actions],
                         [("edit", "settled", 5, None)])
        self.assertTrue(actions[0]["text"].endswith("Answered: Option b. The build does b. (you)"))
        closed = self.notified({"BL-012:Q1": entry(decisions.digest(d), closed=True)})
        self.assertEqual(self.plan([item(decided=[d])], closed), [])

    def test_one_settled_by_telegram_is_still_edited(self):
        # The reader's own edit is only the fast first version, and it may
        # have failed: the settled edit is always planned.
        d = decision(answer={"option": "b", "by": "operator", "via": "telegram", "at": SINCE})
        said = self.notified({"BL-012:Q1": entry(decisions.digest(d))})
        self.assertEqual([(a["do"], a["key"], a["kind"])
                          for a in self.plan([item(decided=[d])], said)],
                         [("edit", "BL-012:Q1", "settled")])

    def test_one_settled_with_no_message_is_closed_with_no_edit(self):
        d = decision(answer={"option": "b", "by": "operator", "via": "telegram", "at": SINCE})
        said = self.notified({"BL-012:Q1": entry(decisions.digest(d), message_id=None)})
        self.assertEqual([(a["do"], a["key"]) for a in self.plan([item(decided=[d])], said)],
                         [("close", "BL-012:Q1")])

    def test_one_whose_item_was_removed_is_edited_and_forgotten(self):
        said = self.notified({"BL-012:Q1": entry("deadbeef", message_id=3)})
        actions = self.plan([], said)
        self.assertEqual([(a["do"], a["kind"], a.get("text"), a.get("messageId"))
                          for a in actions], [("forget", "gone", "No longer needed.", 3)])
        closed = self.notified({"BL-012:Q1": entry("deadbeef", closed=True)})
        self.assertEqual([(a["do"], a.get("text")) for a in self.plan([], closed)],
                         [("forget", None)])

    def test_an_item_regroomed_forgets_its_decision(self):
        said = self.notified({"BL-012:Q1": entry("deadbeef", message_id=3)})
        actions = self.plan([item(stage="groom")], said)
        self.assertEqual([(a["do"], a.get("text")) for a in actions],
                         [("forget", "No longer needed.")])

    def test_each_alert_is_raised_once_and_forgotten_when_it_ends(self):
        parked = item("BL-007", "Import", stage="parked", parkedFrom="triage")
        hold = {"kind": "api-billing", "since": SINCE, "detail": "billing"}
        failed = {"at": SINCE, "reason": "hook"}
        actions = self.plan([parked], hold=hold, commitFailed=failed)
        keys = [f"parked:BL-007:{SINCE}", f"hold:api-billing:{SINCE}", f"commit:{SINCE}"]
        self.assertEqual(sorted((a["do"], a["kind"], a["key"]) for a in actions),
                         sorted(("send", "alert", k) for k in keys))
        said = self.notified(alerts={k: RAISED for k in keys})
        self.assertEqual(self.plan([parked], said, hold=hold, commitFailed=failed), [])
        ended = self.plan([item("BL-007", "Import", stage="groom")], said)
        self.assertEqual(sorted((a["do"], a["key"], a.get("text")) for a in ended),
                         sorted(("forget", k, None) for k in keys))

    def test_the_digest_at_its_time_and_not_twice(self):
        cfg = config(digest={"at": "08:00", "tz": "America/New_York"})
        actions = self.plan([], cfg=cfg, found=DAY_EVENTS)
        self.assertEqual([(a["do"], a["kind"], a["day"]) for a in actions],
                         [("send", "digest", "2026-12-19")])
        self.assertIn("BL-020: groom to triage.", actions[0]["text"])
        self.assertEqual(self.plan([], self.notified(digestDay="2026-12-19"), cfg=cfg), [])
        early = NOW.replace(hour=12)
        self.assertEqual(self.plan([], cfg=cfg, now=early), [])

    def test_order_edits_then_decisions_then_alerts_then_the_digest(self):
        cfg = config(digest={"at": "08:00", "tz": "UTC"})
        d = decision()
        parked = item("BL-007", "Import", stage="parked")
        said = self.notified({"BL-099:Q1": entry("deadbeef", message_id=2)})
        actions = self.plan([parked, item(decided=[d])], said, cfg=cfg)
        self.assertEqual([a["kind"] for a in actions], ["gone", "decision", "alert", "digest"])

    def test_minimal_sends_no_names_and_no_buttons(self):
        cfg = config(detail="minimal", digest={"at": "08:00", "tz": "UTC"})
        parked = item("BL-007", "Import", stage="parked")
        actions = self.plan([parked, item(decided=[decision()])], cfg=cfg)
        for action in actions:
            self.assertIsNone(action.get("buttons"))
            self.assertNotIn("Import", action["text"])
            self.assertNotIn("Export", action["text"])
            self.assertNotIn("proj", action["text"])

    def test_a_malformed_notified_is_treated_as_empty(self):
        for bad in (None, [], "x", {"decisions": [], "alerts": 3},
                    {"decisions": {"BL-012:Q1": "x"}, "alerts": {}}):
            with self.subTest(bad=bad):
                actions = self.plan([item(decided=[decision()])], bad)
                self.assertEqual([a["do"] for a in actions], ["send"])

    def test_plan_changes_nothing_it_is_given(self):
        d = decision()
        said = self.notified({"BL-012:Q1": entry("deadbeef")})
        state = a_state(said)
        data = {"items": [item(decided=[d])]}
        before = (copy.deepcopy(data), copy.deepcopy(state))
        notify.plan(data, config(), state, NOW, project="proj", key=KEY)
        self.assertEqual((data, state), before)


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


class NoteMessageTest(unittest.TestCase):
    AT = "2026-12-28T08:00:00Z"
    READY = "proj: the factory's weekly note is ready, in the Factory tab."

    def plan(self, alerts=None, mode="on", at=AT, seen=(), **more):
        cfg = config(**more)
        cfg["stages"]["note"]["mode"] = mode
        said = {"decisions": {}, "alerts": alerts or {}, "quietSeen": list(seen)}
        return notify.plan({"items": []}, cfg, a_state(said), NOW, project="proj", key=KEY,
                           note_at=at)

    def test_each_note_is_said_once_the_same_at_either_detail(self):
        for detail in ("full", "minimal"):
            [sent] = [a for a in self.plan(detail=detail) if a["kind"] == "alert"]
            self.assertEqual((sent["do"], sent["key"], sent["text"], sent["buttons"],
                              sent["item"]),
                             ("send", f"note:{self.AT}", self.READY, None, None))
        self.assertEqual(self.said(self.plan({f"note:{self.AT}": SINCE})), [])
        self.assertEqual(self.said(self.plan({"note:2026-12-21T08:00:00Z": SINCE})),
                         [("send", f"note:{self.AT}"), ("forget", "note:2026-12-21T08:00:00Z")])

    def said(self, actions):
        return sorted(((a["do"], a["key"]) for a in actions if a["kind"] == "alert"),
                      reverse=True)

    def test_nothing_while_it_is_off_or_there_is_none(self):
        self.assertEqual(self.said(self.plan(mode="off")), [])
        self.assertEqual(self.said(self.plan(at=None)), [])
        # Said before it was switched off: not said again when it is on again.
        self.assertEqual(self.said(self.plan({f"note:{self.AT}": SINCE}, mode="off")), [])

    def test_in_quiet_hours_it_waits_until_they_end(self):
        key = f"note:{self.AT}"
        with mock.patch.object(notify, "quiet", return_value="until"):
            self.assertEqual([(a["do"], a["key"]) for a in self.plan()], [("hold-back", key)])
        self.assertEqual(self.said(self.plan(seen=[key])), [("send", key)])


class DrawingMessageTest(unittest.TestCase):
    KEY = f"drawing:BL-012:{WIREFRAME['at']}"

    def waiting(self, **over):
        return item("BL-012", "Reset a password", decided=[],
                    questions={"screenedAt": SINCE}, wireframe=dict(WIREFRAME, **over))

    def test_it_is_said_once_for_each_drawing_and_shows_nothing_of_it(self):
        first = notify.alerts(board_like([self.waiting()]))
        self.assertEqual(first, {
            f"drawing:BL-012:{WIREFRAME['at']}":
                "proj: BL-012 Reset a password: a drawing is ready for you to look at, in the "
                "Decisions tab."})
        again = notify.alerts(board_like([self.waiting(at="2026-12-25T12:00:00Z", round=2)]))
        self.assertEqual(set(first) & set(again), set())
        self.assertNotIn(DRAWING["headline"], json.dumps([first, again]))

    def test_minimal_names_the_item_only(self):
        like = board_like([self.waiting()], cfg=config(detail="minimal"))
        self.assertEqual(list(notify.alerts(like).values()), ["A drawing is waiting on BL-012."])

    def test_the_drawing_is_said_again_when_its_mock_page_is_done(self):
        at = "2026-12-26T09:10:00Z"
        run = "20261226T091000Z-wireframe-BL-012"
        for mock_, words, short in (
                ({"state": "made", "at": at, "run": run},
                 "the mock page you asked for is ready, in the Decisions tab.",
                 "A mock page is ready on BL-012."),
                ({"state": "failed", "at": at},
                 "the mock page you asked for could not be made. The drawing still waits for you.",
                 "A mock page could not be made on BL-012.")):
            with self.subTest(state=mock_["state"]):
                like = board_like([self.waiting(mock=mock_)])
                self.assertEqual(notify.alerts(like), {
                    f"{self.KEY}:{at}": f"proj: BL-012 Reset a password: {words}"})
                minimal = board_like([self.waiting(mock=mock_)], cfg=config(detail="minimal"))
                self.assertEqual(list(notify.alerts(minimal).values()), [short])
                self.assertNotIn(run, json.dumps(notify.alerts(like)))
                self.assertIn("- BL-012 Reset a password: a drawing is ready for you to look at.",
                              notify.digest_text("proj", like, [], "full"))
        asked = item("BL-012", "Reset a password", stage="wireframe",
                     wireframe=dict(WIREFRAME, mock={"state": "asked", "at": at}))
        self.assertEqual(notify.alerts(board_like([asked])), {})

    def test_a_mock_of_a_wrong_shape_stops_no_message(self):
        """A row can arrive with a pull, and one that raised here would hold
        up every message of the project."""
        other = dict(self.waiting(), id="BL-013")
        for odd in (["made"], {}, {"made": 1}, 5, None, True, "odd"):
            for facts in ({"state": odd, "at": odd, "run": odd}, odd):
                with self.subTest(facts=facts):
                    row = self.waiting(mock=facts)
                    found = notify.alerts(board_like([row, other]))
                    self.assertEqual(set(found), {self.KEY, self.KEY.replace("012", "013")})
                    sent = notify.plan({"items": [row, other]}, config(
                        digest={"at": "23:00", "tz": "UTC"}), a_state(), NOW, project="proj",
                        key=KEY, has_page=lambda item: True)
                    self.assertEqual({a["item"] for a in sent}, {"BL-012", "BL-013"})

    def follow(self, *steps):
        """What each of `steps`, (the item, has_page), makes the sender say,
        with what was said before kept as the sender keeps it."""
        state, out = a_state(), []
        notify.repaired(state)
        for n, (row, has_page) in enumerate(steps):
            now = NOW + timedelta(minutes=10 * n)
            actions = notify.plan({"items": [row]}, config(digest={"at": "23:00", "tz": "UTC"}),
                                  state, now, project="proj", key=KEY, has_page=has_page)
            for action in actions:
                notify._record(state["notified"], action, now, {"message_id": 1})
            out.append([a["text"].split(": ", 2)[-1] for a in actions if a["do"] == "send"])
        return out, state["notified"]

    READY = "a drawing is ready for you to look at, in the Decisions tab."
    PAGE = "the mock page you asked for is ready, in the Decisions tab."
    MADE = {"state": "made", "at": "2026-12-26T09:10:00Z", "run": "20261226T091000Z-wireframe-BL-012"}

    def test_a_drawing_is_said_once_however_its_mock_page_ends(self):
        yes = lambda row: True                                              # noqa: E731
        waits = self.waiting()
        asked = item("BL-012", "Reset a password", stage="wireframe",
                     wireframe=dict(WIREFRAME, mock={"state": "asked", "at": SINCE}))
        failed = self.waiting(mock={"state": "failed", "at": "2026-12-26T09:10:00Z"})
        said, notified = self.follow(*((row, yes) for row in (
            waits, asked, waits, asked, failed, asked, waits, asked,
            self.waiting(mock=self.MADE), asked, waits)))
        self.assertEqual([text for texts in said for text in texts], [
            self.READY, "the mock page you asked for could not be made. The drawing still waits "
            "for you.", self.PAGE])
        self.assertEqual(list(notified["alerts"]), [self.KEY])
        # Another drawing is said, and an approved one is forgotten.
        said, notified = self.follow((waits, yes), (asked, yes),
                                     (self.waiting(at="2026-12-26T10:00:00Z"), yes))
        self.assertEqual(said, [[self.READY], [], [self.READY]])
        self.assertEqual(list(notified["alerts"]), ["drawing:BL-012:2026-12-26T10:00:00Z"])
        approved = self.waiting(approved={"at": SINCE, "via": "tab"})
        self.assertEqual(self.follow((waits, yes), (approved, yes))[1]["alerts"], {})

    def test_a_page_is_said_to_be_ready_only_where_it_is(self):
        calls = []

        def seen(answer):
            return lambda row: calls.append(row) or answer

        made = self.waiting(mock=self.MADE)
        said, notified = self.follow((made, seen(False)), (made, seen(False)), (made, seen(True)),
                                     (made, seen(False)), (made, seen(False)))
        # Without the page the drawing is said itself, once, as on any day.
        self.assertEqual(said, [[self.READY], [], [self.PAGE], [], []])
        # Not asked again once it was said: the page is read to answer.
        self.assertEqual(len(calls), 3)
        self.assertEqual((calls[0]["id"], calls[0]["factory"]["wireframe"]["mock"]),
                         ("BL-012", self.MADE))
        said, notified = self.follow((made, seen(False)))
        self.assertEqual((said, list(notified["alerts"])), ([[self.READY]], [self.KEY]))
        # One that was said before is no news without its page.
        self.assertEqual(self.follow((self.waiting(), seen(False)), (made, seen(False)))[0],
                         [[self.READY], []])
        minimal = board_like([made], cfg=config(detail="minimal"))
        self.assertEqual(notify.alerts(minimal, has_page=seen(False)),
                         {self.KEY: "A drawing is waiting on BL-012."})

    def test_nothing_is_said_while_it_cannot_be_acted_on(self):
        for over in ({"decided": [decision(1)]},
                     {"review": {"since": SINCE, "reasons": ["too-many-questions"]}},
                     {"wireframe": dict(WIREFRAME, approved={"at": SINCE, "via": "tab"})},
                     {"stage": "build"}):
            with self.subTest(over=list(over)):
                like = board_like([item(**{"wireframe": WIREFRAME, **over})])
                self.assertEqual([k for k in notify.alerts(like) if k.startswith("drawing:")], [])

    def test_a_closed_item_is_not_announced_or_counted(self):
        screened = item("BL-012", "Reset a password", decided=[],
                        questions={"screenedAt": SINCE})
        for status, row in itertools.product(("shipped", "discarded"),
                                             (self.waiting(), screened)):
            with self.subTest(status=status, drawing="wireframe" in row["factory"]):
                like = board_like([dict(row, status=status)])
                self.assertEqual(notify.alerts(like), {})
                text = notify.digest_text("proj", like, [], "full")
                self.assertIn("Needs you:\n- Nothing.", text)
                self.assertIn("0 waiting for Continue, 0 review cards",
                              notify.digest_text("proj", like, [], "minimal"))

    def test_the_digest_counts_it_as_a_drawing_and_never_as_continue(self):
        like = board_like([self.waiting()])
        text = notify.digest_text("proj", like, [], "full")
        self.assertIn("- BL-012 Reset a password: a drawing is ready for you to look at.", text)
        self.assertNotIn("waiting for Continue", text)
        minimal = notify.digest_text("proj", like, [], "minimal")
        self.assertIn("0 waiting for Continue, 1 drawing waiting, 0 review cards", minimal)
        two = board_like([self.waiting(), dict(self.waiting(), id="BL-013")])
        self.assertIn("0 waiting for Continue, 2 drawings waiting, 0 review cards",
                      notify.digest_text("proj", two, [], "minimal"))
        self.assertIn("- BL-013 Reset a password: a drawing is ready for you to look at.",
                      notify.digest_text("proj", two, [], "full"))
        self.assertNotIn("drawing", notify.digest_text("proj", board_like([]), [], "minimal"))

    def test_an_advance_names_the_stage_as_the_operator_reads_it(self):
        moved = [an_event("stage-advanced", item="BL-012", stage="decide", to="wireframe")]
        text = notify.digest_text("proj", board_like([]), moved, "full")
        self.assertIn("- BL-012: decide to drawing.", text)
        back = [an_event("stage-advanced", item="BL-012", stage="wireframe", to="decide")]
        self.assertIn("- BL-012: drawing to decide.",
                      notify.digest_text("proj", board_like([]), back, "full"))

    def plan(self, now, notified=None, cfg=None):
        return notify.plan({"items": [self.waiting()]}, cfg or config(
            digest={"at": "23:00", "tz": "UTC"}), a_state(notified), now, project="proj", key=KEY)

    def test_it_is_sent_with_no_button_and_not_again(self):
        [sent] = self.plan(NOW)
        self.assertEqual((sent["do"], sent["key"], sent["buttons"], sent["item"]),
                         ("send", self.KEY, None, "BL-012"))
        self.assertEqual(self.plan(NOW, {"decisions": {}, "alerts": {self.KEY: RAISED}}), [])

    def test_one_that_came_in_quiet_hours_is_sent_when_they_end(self):
        cfg = config(quiet=QuietPlanTest.NIGHT, digest={"at": "23:00", "tz": "UTC"})
        [held] = self.plan(NOW, cfg=cfg)
        self.assertEqual((held["do"], held["key"]), ("hold-back", self.KEY))
        after = self.plan(QuietPlanTest.AFTER, {"decisions": {}, "alerts": {},
                                                "quietSeen": [self.KEY]}, cfg)
        self.assertEqual([(a["do"], a["key"]) for a in after],
                         [("unquiet", None), ("send", self.KEY)])


class QuietPlanTest(unittest.TestCase):
    """Quiet hours: nothing is sent or edited inside; when they end, each
    decision still open and each operator hold still in force is sent, and a
    parked item or a failed commit first seen inside is marked as said."""
    NIGHT = [{"days": list(notify.windows.DAYS), "start": "09:00", "end": "17:00",
              "tz": "UTC"}]                                   # NOW, 15:00 UTC, is inside
    AFTER = NOW.replace(hour=17, minute=5)
    plan = PlanTest.plan
    notified = PlanTest.notified

    def cfg(self):
        return config(quiet=self.NIGHT, digest={"at": "08:00", "tz": "UTC"})

    def test_inside_nothing_is_sent_or_edited_and_first_seen_keys_are_kept(self):
        reversible = decision(1)
        door = decision(2, reversible=False)
        settled = decision(3, answer={"option": "a", "by": "operator", "via": "tab",
                                      "at": SINCE})
        parked = item("BL-007", "Import", stage="parked")
        hold = {"kind": "unverified", "since": SINCE, "detail": "no init line"}
        said = self.notified({"BL-012:Q3": entry(decisions.digest(settled), message_id=9),
                              "BL-050:Q1": entry("deadbeef", message_id=4)})
        actions = self.plan([parked, item(decided=[reversible, door, settled])], said,
                            cfg=self.cfg(), hold=hold)
        self.assertEqual(by_do(actions, "send", "edit"), [])
        self.assertEqual([a for a in actions if a.get("text")], [])
        self.assertEqual(sorted(a["key"] for a in by_do(actions, "hold-back")),
                         sorted(["BL-012:Q1", "BL-012:Q2", f"parked:BL-007:{SINCE}",
                                 f"hold:unverified:{SINCE}"]))
        seen = [a["key"] for a in by_do(actions, "hold-back")]
        again = self.plan([parked, item(decided=[reversible, door, settled])],
                          dict(said, quietSeen=seen), cfg=self.cfg(), hold=hold)
        self.assertEqual(by_do(again, "hold-back", "send", "edit"), [])

    def test_when_they_end_decisions_and_holds_are_sent_parked_and_commits_marked(self):
        reversible = decision(1)
        door = decision(2, reversible=False)
        parked = item("BL-007", "Import", stage="parked")
        hold = {"kind": "unverified", "since": SINCE, "detail": "no init line"}
        failed = {"at": SINCE, "reason": "hook"}
        seen = ["BL-012:Q1", "BL-012:Q2", f"parked:BL-007:{SINCE}",
                f"hold:unverified:{SINCE}", f"commit:{SINCE}"]
        actions = self.plan([parked, item(decided=[reversible, door])],
                            self.notified(quietSeen=seen), cfg=self.cfg(), now=self.AFTER,
                            hold=hold, commitFailed=failed)
        self.assertEqual(sorted((a["do"], a["key"]) for a in actions if a["do"] != "send"),
                         sorted([("mark", f"parked:BL-007:{SINCE}"), ("mark", f"commit:{SINCE}"),
                                 ("unquiet", None)]))
        sent = [(a["kind"], a["key"]) for a in by_do(actions, "send")]
        self.assertEqual(sent, [("decision", "BL-012:Q1"), ("decision", "BL-012:Q2"),
                                ("alert", f"hold:unverified:{SINCE}"),
                                ("digest", "digest:2026-12-19")])
        door_text = by_do(actions, "send")[1]
        self.assertIsNone(door_text["buttons"])
        self.assertIsNotNone(by_do(actions, "send")[0]["buttons"])

    def test_the_digest_waits_for_the_end_of_quiet_hours(self):
        actions = self.plan([], cfg=self.cfg())
        self.assertEqual(actions, [])
        actions = self.plan([], cfg=self.cfg(), now=self.AFTER)
        self.assertEqual([a["kind"] for a in actions], ["digest"])


# ------------------------------------------------------------- send step ----

class Sending(unittest.TestCase):
    """A project with the notify block on, the secret saved and pointing at
    the fake, and a machine folder of its own."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.base = Path(self._dir.name).resolve()
        self._before = os.environ.get(store.MACHINE_ENV)
        os.environ[store.MACHINE_ENV] = str(self.base / "machine")
        temporary_work_dir(self)    # an answer at build looks for its work folder
        self.fake = FakeTelegram()
        self.addCleanup(self.fake.stop)
        self.secret = {"version": 1, "token": TOKEN, "senderId": 4242, "chatId": 4242,
                       "botUsername": "factory_test_bot", "api": self.fake.api}
        telegram.save_secret(self.secret)
        self.path = self.base / "proj" / "docs" / "backlog" / "product-backlog.json"
        core.init(self.path)
        store.ensure_dir(self.path)
        self.cfg = config(digest={"at": "23:00", "tz": "UTC"})
        self.state = a_state()
        self.sleeps = []

    def tearDown(self):
        if self._before is None:
            os.environ.pop(store.MACHINE_ENV, None)
        else:
            os.environ[store.MACHINE_ENV] = self._before
        self._dir.cleanup()

    def put(self, *decided, stage="decide"):
        data = core.load(self.path)
        added = core.add_item(data, name="Export the report", description="Export it.")
        core.set_factory(data, added["id"], {
            "stage": stage, "stageSince": SINCE, "attempts": {},
            "questions": {"at": RAISED, "run": "r-q", "asked": len(decided), "assumed": 0,
                          "answered": 0, "dropped": 0, "screenedAt": RAISED,
                          "screenRun": "r-s"},
            "decisions": list(decided) or [decision()], "assumptions": []})
        core.save(self.path, data)
        return added["id"]

    def step(self, now=NOW, **kw):
        kw.setdefault("sleep", self.sleeps.append)
        return notify.send_step(self.path, self.cfg, self.state, now, **kw)

    def logged(self, *kinds):
        found = list(reversed(events.recent(self.path, 500)))
        return [e for e in found if not kinds or e["type"] in kinds]

    def answer(self, item_id, via="tab", qn="Q1"):
        with core.write_lock(self.path):
            decisions.answer(self.path, item_id, qn, NOW, via, option="b")


class SendStepTest(Sending):
    def test_the_sender_looks_for_the_mock_page_itself(self):
        import factory_mock
        a = self.put()
        run = f"20261226T091000Z-wireframe-{a}"
        data = core.load(self.path)
        core.set_factory(data, a, {"stage": "decide", "stageSince": SINCE, "attempts": {},
                                   "wireframe": dict(WIREFRAME, mock={
                                       "state": "made", "at": SINCE, "run": run})})
        core.save(self.path, data)
        self.step()
        ready = (f"proj: {a} Export the report: a drawing is ready for you to look at, in the "
                 "Decisions tab.")
        self.assertEqual([m["text"] for m in self.fake.sent], [ready])
        (store.runs_dir(self.path) / run).mkdir(parents=True)
        factory_mock.keep(self.path, run, factory_mock.checked("<h1>Sekret</h1>")[0])
        self.step(NOW + timedelta(minutes=10))
        self.step(NOW + timedelta(minutes=20))
        self.assertEqual([m["text"] for m in self.fake.sent], [
            ready, f"proj: {a} Export the report: the mock page you asked for is ready, in the "
            "Decisions tab."])

    def test_a_decision_goes_out_once_with_its_buttons(self):
        a = self.put()
        self.step()
        self.assertEqual(len(self.fake.sent), 1)
        sent = self.fake.sent[0]
        self.assertNotIn("parse_mode", sent)
        self.assertEqual(sent["chat_id"], 4242)
        self.assertTrue(sent["text"].startswith(f"proj: {a} Export the report\n"))
        rows = sent["reply_markup"]["inline_keyboard"]
        self.assertEqual([r[0]["text"] for r in rows], ["A (recommended)", "B"])
        d = core.get_item(core.load(self.path), a)["factory"]["decisions"][0]
        self.assertEqual(self.state["notified"]["decisions"], {f"{a}:Q1": {
            "digest": decisions.digest(d), "messageId": sent["message_id"],
            "at": store.iso(NOW), "closed": False, "answerAt": None}})
        self.assertEqual([(e["kind"], e["item"], e["decision"]) for e in
                          self.logged("notify-sent")], [("decision", a, "Q1")])
        self.step(NOW + timedelta(minutes=10))
        self.assertEqual(len(self.fake.sent), 1)
        self.assertEqual(self.fake.edits, [])

    def test_the_project_is_registered_and_a_quiet_tick_writes_nothing_there(self):
        self.step()
        state_file = telegram.reader_state_path()
        projects = telegram.load_reader_state()["projects"]
        self.assertEqual(projects[store.project_key(self.path)]["path"], str(self.path))
        before = state_file.stat().st_mtime_ns
        with mock.patch.object(telegram, "update_reader_state",
                               side_effect=AssertionError("written")):
            self.step(NOW + timedelta(minutes=10))
        self.assertEqual(state_file.stat().st_mtime_ns, before)

    def test_a_failed_send_is_tried_again_on_the_next_tick_and_recorded_once(self):
        a = self.put()
        self.fake.fail_next("sendMessage", 500, "Internal Server Error")
        self.step()
        self.assertEqual(self.fake.sent, [])
        self.assertEqual(self.state["notified"]["decisions"], {})
        self.assertEqual(self.state["notified"]["error"],
                         "sending to Telegram: 500 Internal Server Error")
        self.fake.fail_next("sendMessage", 500, "Internal Server Error")
        self.step(NOW + timedelta(minutes=5))
        self.assertEqual([e["reason"] for e in self.logged("notify-failed")],
                         ["sending to Telegram: 500 Internal Server Error"])
        self.step(NOW + timedelta(minutes=10))
        self.assertEqual(len(self.fake.sent), 1)
        self.assertIsNone(self.state["notified"]["error"])
        self.assertEqual(list(self.state["notified"]["decisions"]), [f"{a}:Q1"])
        self.assertEqual(len(self.logged("notify-sent")), 1)

    def test_the_error_names_telegrams_status_and_words(self):
        self.put()
        self.fake.fail_next("sendMessage", 403, "Forbidden: bot was blocked by the user")
        self.step()
        self.assertEqual(self.state["notified"]["error"],
                         "sending to Telegram: 403 Forbidden: bot was blocked by the user")
        self.assertEqual([e["reason"] for e in self.logged("notify-failed")],
                         ["sending to Telegram: 403 Forbidden: bot was blocked by the user"])

    def test_a_flood_is_logged_once_whatever_wait_it_names(self):
        self.put()
        for n, wait in enumerate((5, 17, 3)):
            self.fake.fail_next("sendMessage", 429, f"Too Many Requests: retry after {wait}",
                                retry_after=wait)
            self.step(NOW + timedelta(minutes=10 * n))
        self.assertEqual([e["reason"] for e in self.logged("notify-failed")],
                         ["sending to Telegram: 429 Too Many Requests: retry after"])

    def test_an_error_with_no_status_is_named_by_its_kind_on_one_line(self):
        self.assertEqual(notify.failure_reason(telegram.TelegramError("network", "refused")),
                         "sending to Telegram: network")
        error = telegram.TelegramError("bad-request", "Bad Request:\x1b[2J\nforged", status=400)
        reason = notify.failure_reason(error)
        self.assertTrue(reason.startswith("sending to Telegram: 400 Bad Request:"), reason)
        self.assertNotRegex(reason, "[\x00-\x1f\x7f]")

    def test_ten_actions_at_most_one_second_apart(self):
        for n in range(12):
            self.put(decision())
        self.step()
        self.assertEqual(len(self.fake.sent), 10)
        self.assertEqual(self.sleeps, [1] * 9)
        self.sleeps.clear()
        self.step(NOW + timedelta(minutes=5))
        self.assertEqual(len(self.fake.sent), 12)
        self.assertEqual(self.sleeps, [1])

    def test_a_429_stops_the_step(self):
        for n in range(3):
            self.put(decision())
        self.fake.fail_next("sendMessage", 429, "Too Many Requests: retry after 5",
                            retry_after=5)
        self.step()
        self.assertEqual(self.fake.sent, [])
        self.assertEqual(self.state["notified"]["error"],
                         "sending to Telegram: 429 Too Many Requests: retry after")
        self.assertEqual(self.sleeps, [])
        self.step(NOW + timedelta(minutes=5))
        self.assertEqual(len(self.fake.sent), 3)

    def test_settled_in_the_tab_edits_the_message_once(self):
        a = self.put()
        self.step()
        self.answer(a, "tab")
        self.step(NOW + timedelta(minutes=5))
        self.assertEqual(len(self.fake.edits), 1)
        edit = self.fake.edits[0]
        self.assertNotIn("reply_markup", edit)
        self.assertNotIn("parse_mode", edit)
        self.assertTrue(edit["text"].endswith("Answered: Option b. The build does b. (you)"))
        self.assertTrue(self.state["notified"]["decisions"][f"{a}:Q1"]["closed"])
        self.step(NOW + timedelta(minutes=10))
        self.assertEqual(len(self.fake.edits), 1)

    def test_a_refused_edit_is_recorded_as_done_and_not_retried(self):
        a = self.put()
        self.step()
        self.answer(a, "cli")
        self.fake.fail_next("editMessageText", 400, "Bad Request: message to edit not found")
        self.step(NOW + timedelta(minutes=5))
        self.assertTrue(self.state["notified"]["decisions"][f"{a}:Q1"]["closed"])
        self.assertIsNone(self.state["notified"]["error"])
        self.step(NOW + timedelta(minutes=10))
        self.assertEqual(self.fake.edits, [])

    def test_a_removed_item_says_no_longer_needed(self):
        a = self.put()
        self.step()
        data = core.load(self.path)
        core.set_factory(data, a, None)
        core.save(self.path, data)
        self.step(NOW + timedelta(minutes=5))
        self.assertEqual([e["text"] for e in self.fake.edits], ["No longer needed."])
        self.assertEqual(self.state["notified"]["decisions"], {})

    def test_skipped_when_off_switched_off_stopped_or_not_set_up(self):
        self.put()

        def never(*args, **kw):
            raise AssertionError("the client was called")

        cases = {"telegram off": lambda: self.cfg["notify"].update(telegram="off"),
                 "switched off": lambda: self.cfg.update(enabled=False),
                 "stopped": lambda: store.set_stop(self.path, "test", NOW),
                 "stopped everywhere": lambda: store.set_machine_stop("telegram", NOW),
                 "no secret": lambda: telegram.secret_path().unlink()}
        for name, make in cases.items():
            with self.subTest(name=name):
                self.cfg = config(digest={"at": "08:00", "tz": "UTC"})
                store.clear_stop(self.path)
                store.clear_machine_stop()
                telegram.save_secret(self.secret)
                make()
                with mock.patch.object(telegram, "register",
                                       side_effect=AssertionError("registered")):
                    self.assertIsNone(self.step(client=never))
                self.assertIsNone(self.state["notified"])

    def test_with_telegram_off_the_client_is_not_imported(self):
        self.cfg["notify"]["telegram"] = "off"
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import factory_notify, "
                "factory_store as s, copy; cfg = copy.deepcopy(s.DEFAULT_CONFIG); "
                "cfg['enabled'] = True; factory_notify.send_step(sys.argv[2], cfg, {}, "
                "s.now_utc()); print('factory_telegram' in sys.modules)")
        out = subprocess.run([sys.executable, "-c", code, str(SCRIPTS), str(self.path)],
                             capture_output=True, text=True, timeout=60, check=True,
                             env=dict(os.environ)).stdout
        self.assertEqual(out.strip(), "False")

    def test_notified_keeps_the_read_error_and_is_repaired(self):
        self.state["notified"] = {"decisions": {"x": 5}, "alerts": [], "readError": "r",
                                  "quietSeen": "bad", "digestDay": 3}
        self.put()
        self.step()
        notified = self.state["notified"]
        self.assertEqual(notified["readError"], "r")
        self.assertEqual(len(notified["decisions"]), 1)
        self.assertEqual((notified["alerts"], notified["quietSeen"], notified["digestDay"]),
                         ({}, [], "2026-12-18"))     # nothing is owed before today

    def test_the_token_and_the_texts_are_in_no_event(self):
        self.put()
        self.fake.fail_next("sendMessage", 401, f"Unauthorized {TOKEN}")
        self.step()
        self.step(NOW + timedelta(minutes=5))
        raw = "".join(p.read_text() for p in store.factory_dir(self.path).glob("events-*"))
        self.assertTrue(raw)
        self.assertNotIn(TOKEN, raw)
        self.assertNotIn("Which format", raw)
        self.assertNotIn("Option a", raw)

    def test_a_digest_goes_out_once_a_day(self):
        self.cfg = config(digest={"at": "08:00", "tz": "UTC"})
        events.append(self.path, "run-finished", now=NOW - timedelta(hours=2), stage="groom",
                      item="BL-001", outcome="ok")
        events.append(self.path, "run-finished", now=NOW - timedelta(hours=30),
                      stage="groom", item="BL-001", outcome="ok")
        self.step()
        self.assertEqual(len(self.fake.sent), 1)
        self.assertIn("- Runs: 1.", self.fake.sent[0]["text"])
        self.assertNotIn("reply_markup", self.fake.sent[0])
        self.assertEqual(self.state["notified"]["digestDay"], "2026-12-19")
        self.step(NOW + timedelta(hours=1))
        self.assertEqual(len(self.fake.sent), 1)

    def test_quiet_hours_hold_everything_back_until_they_end(self):
        self.cfg = config(quiet=QuietPlanTest.NIGHT, digest={"at": "08:00", "tz": "UTC"})
        a = self.put()
        self.step()
        self.assertEqual(self.fake.sent, [])
        self.assertEqual(self.state["notified"]["quietSeen"], [f"{a}:Q1"])
        self.step(QuietPlanTest.AFTER)
        self.assertEqual(len(self.fake.sent), 2)                   # the decision, the digest
        self.assertEqual(self.state["notified"]["quietSeen"], [])


class RegisterTest(Sending):
    def test_register_skips_an_unchanged_write(self):
        first = telegram.register(self.path, NOW)
        with mock.patch.object(telegram, "update_reader_state",
                               side_effect=AssertionError("written")):
            self.assertEqual(telegram.register(self.path, NOW + timedelta(hours=1)), first)

    def test_register_writes_when_the_entry_differs(self):
        telegram.register(self.path, NOW)
        key = store.project_key(self.path)
        telegram.update_reader_state(
            lambda s: s["projects"][key].update(name="old name"))
        entry = telegram.register(self.path, NOW + timedelta(hours=1))
        self.assertEqual(entry["name"], "proj")
        self.assertEqual(telegram.load_reader_state()["projects"][key]["name"], "proj")


class ImportTest(unittest.TestCase):
    def test_factory_notify_imports_first_and_does_not_load_factory(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import factory_notify; "
                "print(sorted(m for m in sys.modules if m in ('factory', 'factory_telegram')))")
        out = subprocess.run([sys.executable, "-c", code, str(SCRIPTS)], capture_output=True,
                             text=True, timeout=60, check=True).stdout
        self.assertEqual(out.strip(), "[]")


# ------------------------------------------------- the review's fix round ----

def units(text) -> int:
    """A text's length as Telegram counts it: UTF-16 code units."""
    return len(text.encode("utf-16-le")) // 2


class Recorder:
    """A client that accepts every call and remembers (now, method, params)."""

    def __init__(self):
        self.calls = []
        self.now = None

    def __call__(self, secret, method, params):
        self.calls.append((self.now, method, params))
        return {"message_id": len(self.calls)}

    def texts(self, word):
        return [(at, p["text"]) for at, method, p in self.calls
                if method == "sendMessage" and word in p["text"]]


class DigestQuietTest(Sending):
    """I1: a digest whose time falls inside quiet hours goes out at the first
    tick after them, once a day."""
    START = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)

    def simulate(self, quiet, at, hours=48):
        self.cfg = config(quiet=quiet, digest={"at": at, "tz": "UTC"})
        client = Recorder()
        when = self.START
        while when < self.START + timedelta(hours=hours):
            client.now = when
            self.step(when, client=client)
            when += timedelta(minutes=10)
        return [at for at, _ in client.texts("daily digest")]

    def test_quiet_hours_across_midnight_send_one_digest_a_day_after_them(self):
        night = [{"days": list(notify.windows.DAYS), "start": "22:00", "end": "07:00",
                  "tz": "UTC"}]
        self.assertEqual(self.simulate(night, "23:00"),
                         [datetime(2026, 12, 20, 7, 0, tzinfo=timezone.utc),
                          datetime(2026, 12, 21, 7, 0, tzinfo=timezone.utc)])
        self.assertEqual(self.state["notified"]["digestDay"], "2026-12-20")

    def test_a_window_that_does_not_cross_midnight_is_unchanged(self):
        noon = [{"days": list(notify.windows.DAYS), "start": "12:30", "end": "14:00",
                 "tz": "UTC"}]
        self.assertEqual(self.simulate(noon, "13:00"),
                         [datetime(2026, 12, 19, 14, 0, tzinfo=timezone.utc),
                          datetime(2026, 12, 20, 14, 0, tzinfo=timezone.utc)])

    def test_no_quiet_hours_one_digest_a_day_at_its_time(self):
        self.assertEqual(self.simulate([], "13:00"),
                         [datetime(2026, 12, 19, 13, 0, tzinfo=timezone.utc),
                          datetime(2026, 12, 20, 13, 0, tzinfo=timezone.utc)])

    def test_the_previous_day_is_due_and_both_days_give_one_digest_for_today(self):
        cfg = config(digest={"at": "08:00", "tz": "UTC"})
        early = NOW.replace(hour=7)
        self.assertEqual(notify.digest_due(cfg, {"digestDay": "2026-12-17"}, early),
                         "2026-12-18")
        self.assertEqual(notify.digest_due(cfg, {"digestDay": "2026-12-17"}, NOW), "2026-12-19")
        self.assertIsNone(notify.digest_due(cfg, {"digestDay": "2026-12-18"}, early))
        self.assertIsNone(notify.digest_due(cfg, {}, early))       # nothing owed yet

    def test_a_clock_moved_back_never_sends_a_second_digest_for_a_day(self):
        cfg = config(digest={"at": "08:00", "tz": "UTC"})
        said = {"digestDay": "2026-12-19"}
        for when in (NOW, NOW.replace(hour=7), NOW - timedelta(days=1),
                     NOW - timedelta(days=1, hours=8)):
            with self.subTest(when=when):
                self.assertIsNone(notify.digest_due(cfg, said, when))

    def test_nothing_is_due_inside_quiet_hours(self):
        cfg = config(quiet=QuietPlanTest.NIGHT, digest={"at": "08:00", "tz": "UTC"})
        self.assertIsNone(notify.digest_due(cfg, {"digestDay": "2026-12-10"}, NOW))


class CommitAlertTest(Sending):
    """I2: a hook that keeps refusing is one alert until its reason changes."""

    def refuse(self, reason, at):
        factory._note_commit(self.path, self.state, {"state": "held", "reason": reason}, at)

    def test_five_failures_with_one_reason_are_one_alert(self):
        client = Recorder()
        for n in range(5):
            at = NOW + timedelta(minutes=10 * n)
            self.refuse("lint: refused", at)
            self.step(at, client=client)
        self.assertEqual(len(client.texts("could not save its changes to git")), 1)
        fact = self.state["commitFailed"]
        self.assertEqual((fact["since"], fact["at"]),
                         (store.iso(NOW), store.iso(NOW + timedelta(minutes=40))))
        later = NOW + timedelta(hours=1)
        self.refuse("hook timed out", later)
        self.step(later, client=client)
        self.assertEqual(len(client.texts("could not save its changes to git")), 2)
        self.assertEqual(self.state["commitFailed"]["since"], store.iso(later))
        factory._note_commit(self.path, self.state, {"state": "clean"}, later)
        self.step(later + timedelta(minutes=10), client=client)
        self.assertEqual(self.state["notified"]["alerts"], {})
        self.refuse("hook timed out", later + timedelta(minutes=20))
        self.step(later + timedelta(minutes=20), client=client)
        self.assertEqual(len(client.texts("could not save its changes to git")), 3)

    def test_the_key_is_the_failures_since_else_its_at(self):
        old = board_like([], a_state(commitFailed={"at": SINCE, "reason": "r"}))
        self.assertEqual(list(notify.alerts(old)), [f"commit:{SINCE}"])
        new = board_like([], a_state(commitFailed={"at": SINCE, "since": RAISED,
                                                   "reason": "r"}))
        self.assertEqual(list(notify.alerts(new)), [f"commit:{RAISED}"])


class RefusedSendTest(Sending):
    """M1: a send Telegram refuses with a 400 is skipped, remembered and
    tried last; it is never recorded as said."""

    def test_a_refused_send_is_skipped_and_tried_last_next_time(self):
        a = self.put()
        b = self.put()
        self.fake.fail_next("sendMessage", 400, "Bad Request: something about the text")
        self.step()
        self.assertEqual(len(self.fake.sent), 1)
        self.assertIn(b, self.fake.sent[0]["text"])
        notified = self.state["notified"]
        self.assertNotIn(f"{a}:Q1", notified["decisions"])        # not recorded as done
        self.assertEqual(notified["refused"], {f"{a}:Q1": store.iso(NOW)})
        self.assertEqual(notified["error"],
                         "sending to Telegram: 400 Bad Request: something about the text")
        c = self.put()
        self.step(NOW + timedelta(minutes=10))
        self.assertEqual([s["text"].split("\n")[0] for s in self.fake.sent[1:]],
                         [f"proj: {c} Export the report", f"proj: {a} Export the report"])
        self.assertEqual(self.state["notified"]["refused"], {})
        self.assertIsNone(self.state["notified"]["error"])
        self.assertEqual([e["reason"] for e in self.logged("notify-failed")],
                         ["sending to Telegram: 400 Bad Request: something about the text"])

    def test_a_refused_send_counts_toward_the_ten(self):
        for n in range(11):
            self.put()
        self.fake.fail_next("sendMessage", 400, "Bad Request: no")
        result = self.step()
        self.assertEqual((result["calls"], len(self.fake.sent)), (10, 9))

    def test_a_refused_key_whose_subject_is_gone_is_dropped(self):
        a = self.put()
        self.fake.fail_next("sendMessage", 400, "Bad Request: no")
        self.step()
        data = core.load(self.path)
        core.set_factory(data, a, None)
        core.save(self.path, data)
        self.step(NOW + timedelta(minutes=10))
        self.assertEqual(self.state["notified"]["refused"], {})
        self.assertEqual(self.fake.sent, [])

    def test_a_refused_edit_is_done_but_a_refused_send_is_not(self):
        a = self.put()
        self.step()
        self.answer(a, "tab")
        self.fake.fail_next("editMessageText", 400, "Bad Request: message to edit not found")
        self.step(NOW + timedelta(minutes=5))
        self.assertTrue(self.state["notified"]["decisions"][f"{a}:Q1"]["closed"])
        self.assertEqual(self.state["notified"]["refused"], {})


class StopMidStepTest(Sending):
    def test_a_stop_that_arrives_during_the_step_ends_it(self):
        for n in range(3):
            self.put()

        def client(secret, method, params):
            done = telegram.call(secret, method, params)
            store.set_machine_stop("telegram", NOW)
            return done

        self.step(client=client)
        self.assertEqual(len(self.fake.sent), 1)
        self.assertEqual(len(self.state["notified"]["decisions"]), 1)


class PendingBeforeQuietTest(Sending):
    """M3: an alert already pending when quiet hours begin is sent after
    them, not marked as said."""

    def test_a_pending_alert_is_sent_after_quiet_hours(self):
        self.cfg = config(quiet=QuietPlanTest.NIGHT, digest={"at": "23:00", "tz": "UTC"})
        data = core.load(self.path)
        added = core.add_item(data, name="Import")
        core.set_factory(data, added["id"], {"stage": "parked", "stageSince": SINCE,
                                             "attempts": {}, "parkedFrom": "groom",
                                             "parkedReason": "failed three times"})
        core.save(self.path, data)
        key = f"parked:{added['id']}:{SINCE}"
        self.fake.fail_next("sendMessage", 500, "Internal Server Error")
        self.step(NOW.replace(hour=8))                    # before quiet hours: it fails
        self.assertNotIn(key, self.state["notified"]["alerts"])
        self.step(NOW)                                    # inside: not held back as new
        self.assertNotIn(key, self.state["notified"]["quietSeen"])
        self.assertEqual(self.fake.sent, [])
        self.step(QuietPlanTest.AFTER)
        self.assertEqual(len(self.fake.sent), 1)
        self.assertIn("has stopped: failed three times.", self.fake.sent[0]["text"])
        self.assertIn(key, self.state["notified"]["alerts"])


class ChangedAnswerTest(Sending):
    """M4: a changed answer edits the message again."""

    def change(self, item_id, option, at):
        with core.write_lock(self.path):
            decisions.answer(self.path, item_id, "Q1", at, "tab", option=option)

    def test_a_changed_answer_is_shown(self):
        a = self.put()
        self.step()
        self.answer(a, "tab")
        self.step(NOW + timedelta(minutes=5))
        self.assertEqual(len(self.fake.edits), 1)
        self.assertEqual(self.state["notified"]["decisions"][f"{a}:Q1"]["answerAt"],
                         store.iso(NOW))
        self.change(a, "a", NOW + timedelta(hours=1))
        self.step(NOW + timedelta(hours=1, minutes=5))
        self.assertEqual(len(self.fake.edits), 2)
        self.assertTrue(self.fake.edits[1]["text"].endswith(
            "Answered: Option a. The build does a. (you)"))
        self.step(NOW + timedelta(hours=1, minutes=10))
        self.assertEqual(len(self.fake.edits), 2)

    def test_an_answer_by_telegram_is_edited_once_then_again_when_it_changes(self):
        a = self.put()
        self.step()
        d = core.get_item(core.load(self.path), a)["factory"]["decisions"][0]
        with core.write_lock(self.path):
            decisions.answer(self.path, a, "Q1", NOW, "telegram", option="b",
                             digest=decisions.digest(d), expect_open=True)
        self.step(NOW + timedelta(minutes=5))
        self.assertEqual(len(self.fake.edits), 1)        # the reader's edit may have failed
        self.assertIn("Answered: Option b.", self.fake.edits[0]["text"])
        entry = self.state["notified"]["decisions"][f"{a}:Q1"]
        self.assertEqual((entry["closed"], entry["answerAt"]), (True, store.iso(NOW)))
        self.step(NOW + timedelta(minutes=10))
        self.assertEqual(len(self.fake.edits), 1)
        self.change(a, "a", NOW + timedelta(hours=1))
        self.step(NOW + timedelta(hours=1, minutes=5))
        self.assertEqual(len(self.fake.edits), 2)

    def test_a_settled_edit_the_reader_already_made_counts_as_done(self):
        a = self.put()
        self.step()
        d = core.get_item(core.load(self.path), a)["factory"]["decisions"][0]
        with core.write_lock(self.path):
            decisions.answer(self.path, a, "Q1", NOW, "telegram", option="b",
                             digest=decisions.digest(d), expect_open=True)
        self.fake.fail_next("editMessageText", 400, "Bad Request: message is not modified")
        self.step(NOW + timedelta(minutes=5))
        self.assertEqual(self.fake.edits, [])
        self.assertTrue(self.state["notified"]["decisions"][f"{a}:Q1"]["closed"])
        self.assertIsNone(self.state["notified"]["error"])
        self.step(NOW + timedelta(minutes=10))
        self.assertEqual(self.fake.edits, [])


class BoardEntryTest(Sending):
    """M5: status_like and factory.status build the board entry the same way."""

    def test_status_and_status_like_agree_for_every_record_key(self):
        obj = {"stage": "parked", "stageSince": SINCE, "attempts": {"groom": 3},
               "lastError": "e", "parkedFrom": "groom", "parkedReason": "r"}
        obj.update({k: f"value of {k}" for k in core.FACTORY_RECORD_KEYS})
        data = {"items": [{"id": "BL-001", "name": "N", "status": "new",
                           "priority": "high", "factory": obj}]}
        with mock.patch.object(core, "load", return_value=copy.deepcopy(data)):
            shown = factory.status(self.path, now=NOW)["board"]["parked"][0]
        like = notify.status_like(data, self.cfg, a_state(), "proj")["board"]["parked"][0]
        self.assertEqual(like, shown)
        for k in core.FACTORY_RECORD_KEYS:
            if k in core.NOTICED_RECORD_KEYS:       # the board has no use for it
                self.assertNotIn(k, like)
            else:
                self.assertEqual(like[k], f"value of {k}")


class FormatCharacterTest(unittest.TestCase):
    """M6: format characters do not reach the phone, except the joiners."""

    def test_cf_is_dropped_but_the_two_joiners(self):
        self.assertEqual(notify.plain("a\u200eb\u200fc\ufeffd\U000e0041e\u2066f\xadg", 50),
                         "abcdefg")
        family = "\U0001F468\u200d\U0001F469"
        self.assertEqual(notify.plain(family, 50), family)
        self.assertEqual(notify.plain("a\u200cb", 50), "a\u200cb")


class Utf16Test(Sending):
    """M7: limits are counted in UTF-16 code units, as Telegram counts them."""

    def test_a_digest_of_parked_items_with_emoji_names_fits_and_is_accepted(self):
        many = [item(f"BL-{n:03d}", "\U0001F680" * 80, stage="parked")
                for n in range(100, 200)]
        text = notify.digest_text("proj", board_like(many), [], "full")
        self.assertLessEqual(units(text), notify.DIGEST_MAX)
        self.assertGreater(units(text), notify.DIGEST_MAX - 200)
        self.assertTrue(text.endswith("\nMore in the editor."))
        telegram.call(self.secret, "sendMessage", {"chat_id": 4242, "text": text})
        self.assertEqual(len(self.fake.sent), 1)

    def test_the_fake_counts_utf16_units(self):
        with self.assertRaises(telegram.TelegramError) as ctx:
            telegram.call(self.secret, "sendMessage",
                          {"chat_id": 4242, "text": "\U0001F680" * 2049})
        self.assertEqual(ctx.exception.kind, "bad-request")
        telegram.call(self.secret, "sendMessage", {"chat_id": 4242, "text": "\U0001F680" * 2048})

    def test_a_decision_text_cut_to_the_limit_in_units(self):
        astral = item(name="\U0001F680" * 80)
        d = decision(question="\U0001F680" * 160, options=[
            {"key": k, "label": "\U0001F680" * 60, "leadsTo": "\U0001F680" * 160}
            for k in core.OPTION_KEYS])
        text = notify.decision_text("proj", astral, d, "on", "full", "UTC", now=NOW)
        self.assertLessEqual(units(text), notify.MESSAGE_MAX)
        with mock.patch.object(notify, "MESSAGE_MAX", 101):
            text = notify.decision_text("proj", astral, d, "on", "full", "UTC", now=NOW)
            settled = notify.settled_text("proj", astral, dict(d, answer={
                "text": "\U0001F680" * 900, "by": "operator", "at": SINCE}), "full")
        self.assertLessEqual(units(text), 101)
        self.assertLessEqual(units(settled), 101)


ELLIPSIS = "\u2026"


class PathTest(unittest.TestCase):
    """A word is cut only when it is a real absolute path: it starts with /,
    ~/ or a drive letter, and holds another separator after that start. The
    cut is visible (an ellipsis, then the last segment). Every other word is
    left exactly as it is."""

    def test_each_kind_of_text(self):
        it = item(name="Fix /Users/me/secret/report.md and/or A/B")
        d = decision(question="Read ~/notes/plan.txt or scripts/x.py first?", options=[
            {"key": "a", "label": "Use a/b/c.py", "leadsTo": "It writes /etc/x.conf."},
            {"key": "b", "label": "Keep A/B", "leadsTo": "Nothing in docs/deep/more/y.md."}],
            answer={"text": "Look in /Users/me/proj/notes.txt (it says so).",
                    "by": "operator", "at": SINCE})
        text = notify.decision_text("proj", it, dict(d, answer=None), "on", "full", "UTC")
        settled = notify.settled_text("proj", it, d, "full")
        for shown in (text, settled):
            self.assertNotIn("/Users", shown)
            self.assertNotIn("~/", shown)
            self.assertIn(f"Fix {ELLIPSIS}/report.md and/or A/B", shown)
            self.assertIn(f"Read {ELLIPSIS}/plan.txt or scripts/x.py first?", shown)
        self.assertIn(f"A: Use a/b/c.py. It writes {ELLIPSIS}/x.conf.", text)
        self.assertIn("B: Keep A/B. Nothing in docs/deep/more/y.md.", text)
        self.assertIn(f"Answered: Look in {ELLIPSIS}/notes.txt (it says so). (you)", settled)

    def test_only_a_real_absolute_path_is_cut(self):
        kept = ["Support Python 3.10/3.11/3.12", "Ship by 2026/12/19?",
                "See https://example.com/a/b/c for it.", "Use /stop now",
                "Half is 1/2.", "a/b/c.py and scripts/x.py", "and/or A/B", "/", "~/x",
                "C:/x", "file:///Users/me/x"]
        for text in kept:
            with self.subTest(text=text):
                # An address is no path (its link is broken apart: LinkTest).
                self.assertEqual(notify.plain(text, 200, keep_links=True), text)
        cut = {"(/Users/me/x/y.json)": f"({ELLIPSIS}/y.json)",
               "Read /Users/me/x.": f"Read {ELLIPSIS}/x.",
               '"~/notes/plan.txt",': f'"{ELLIPSIS}/plan.txt",',
               "C:\\Users\\me\\x.txt?": f"{ELLIPSIS}/x.txt?",
               "D:/a/b.txt": f"{ELLIPSIS}/b.txt",
               "/Users/me/dir/": f"{ELLIPSIS}/dir"}
        for text, shown in cut.items():
            with self.subTest(text=text):
                self.assertEqual(notify.plain(text, 200), shown)

    def test_git_and_governor_words_follow_the_same_rule(self):
        state = a_state(commitFailed={"at": SINCE, "reason": "error: scripts/x.py and "
                                                             "/repo/.git/index.lock"})
        self.assertEqual(list(notify.alerts(board_like([], state)).values()),
                         ["proj: The factory could not save its changes to git: error: "
                          f"scripts/x.py and {ELLIPSIS}/index.lock. Nothing is lost; the changes "
                          "wait until a commit works."])


class ReaderTextTest(Sending):
    """I1: what the reader sends after a press is cleaned like the body."""

    def press(self, label):
        d = decision(options=[{"key": "a", "label": label, "leadsTo": "It does a."},
                              {"key": "b", "label": "Other", "leadsTo": "It does b."}])
        a = self.put(d)
        self.step()
        sent = self.fake.sent[0]
        data = sent["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        self.fake.push_press(4242, 4242, sent["message_id"], data)
        self.assertEqual(telegram.read_once(NOW)["error"], None)
        return a, sent

    def test_the_body_the_acknowledgement_and_the_line_say_the_same(self):
        a, sent = self.press("Use /Users/me/a/b.py")
        body = [line for line in sent["text"].split("\n") if line.startswith("A: ")][0]
        self.assertEqual(body, f"A: Use {ELLIPSIS}/b.py. It does a.")
        self.assertEqual(self.fake.answers[0]["text"], f"Answered: Use {ELLIPSIS}/b.py")
        self.assertTrue(self.fake.edits[0]["text"].endswith(
            f"\n\nAnswered: Use {ELLIPSIS}/b.py (by you, on Telegram)"))
        for text in (self.fake.answers[0]["text"], self.fake.edits[0]["text"]):
            self.assertNotIn("/Users", text)

    def test_a_format_character_stored_before_it_was_refused_never_reaches_the_phone(self):
        # A run can no longer write such a label (plain_line_problem); a row
        # stored earlier is still answered, without a precedent.
        a, sent = self.press("Use \u202e/Users/me/a/b.py")
        self.assertEqual(self.fake.answers[0]["text"].split(". ")[0],
                         f"Answered: Use {ELLIPSIS}/b.py")
        self.assertIn("no precedent was kept", self.fake.answers[0]["text"])
        for text in [sent["text"], self.fake.answers[0]["text"]] + [
                e["text"] for e in self.fake.edits]:
            self.assertNotIn("\u202e", text)
            self.assertNotIn("/Users", text)

    def test_already_answered_shows_the_cleaned_answer(self):
        a, sent = self.press("Use \u202e/Users/me/a/b.py")
        data = sent["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        self.fake.push_press(4242, 4242, sent["message_id"], data)
        telegram.read_once(NOW)
        self.assertTrue(self.fake.edits[-1]["text"].endswith(
            f"Already answered: Use {ELLIPSIS}/b.py. It does a."))

    def test_an_emoji_label_keeps_the_acknowledgement_within_200_units(self):
        self.press("\U0001F680" * 60)
        ack = self.fake.answers[0]["text"]
        self.assertEqual(ack, "Answered: " + "\U0001F680" * 60)
        self.assertLessEqual(units(ack), 200)
        clipped = telegram._clip("\U0001F680" * 150, 200)
        self.assertLessEqual(units(clipped), 200)
        self.assertTrue(clipped.endswith("..."))

    def test_an_edited_message_is_cut_in_units(self):
        sent = telegram.call(self.secret, "sendMessage",
                             {"chat_id": 4242, "text": "\U0001F680" * 2048})
        telegram._edit(self.secret, {"message": {
            "chat": {"id": 4242}, "message_id": sent["message_id"],
            "text": "\U0001F680" * 2048}}, "Answered: x (by you, on Telegram)")
        self.assertEqual(len(self.fake.edits), 1)
        self.assertLessEqual(units(self.fake.edits[0]["text"]), 4096)
        self.assertTrue(self.fake.edits[0]["text"].endswith("(by you, on Telegram)"))

    def test_the_reader_does_not_load_factory_notify_at_import(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import factory_telegram; "
                "print('factory_notify' in sys.modules)")
        out = subprocess.run([sys.executable, "-c", code, str(SCRIPTS)], capture_output=True,
                             text=True, timeout=60, check=True).stdout
        self.assertEqual(out.strip(), "False")


class ThirdFixTest(Sending):
    """A refused or partly-done answer's acknowledgement is cleaned too, and
    the path rule sees a path behind a backtick, a star or an equals sign,
    and never shows a home folder's account name."""

    DIRTY = "could not save /Users/alice/proj/x.json \u202ehere"

    def press_with(self, error):
        d = decision(options=[{"key": "a", "label": "One", "leadsTo": "It does a."},
                              {"key": "b", "label": "Other", "leadsTo": "It does b."}])
        self.put(d)
        self.step()
        sent = self.fake.sent[0]
        data = sent["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        self.fake.push_press(4242, 4242, sent["message_id"], data)
        with mock.patch.object(decisions, "answer", side_effect=error):
            self.assertEqual(telegram.read_once(NOW)["error"], None)
        return self.fake.answers[0]["text"]

    def test_a_refused_answer_is_acknowledged_clean(self):
        ack = self.press_with(core.BacklogError(self.DIRTY + "\nsecond line"))
        self.assertEqual(ack, f"could not save {ELLIPSIS}/x.json here")

    def test_a_partly_done_answer_is_acknowledged_clean(self):
        import factory_intake as intake
        ack = self.press_with(intake.PartlyDone(self.DIRTY, "factory: saved"))
        self.assertEqual(ack, f"Answered: One. could not save {ELLIPSIS}/x.json here")

    def test_a_path_after_a_backtick_star_or_equals_is_cut(self):
        cut = {"`/Users/alice/x.txt`": f"`{ELLIPSIS}/x.txt`",
               "*/Users/alice/x*": f"*{ELLIPSIS}/x*",
               "key=/Users/alice/x.txt": f"key={ELLIPSIS}/x.txt",
               "--out=/Users/alice/x": f"--out={ELLIPSIS}/x",
               'key="/Users/alice/x.txt",': f'key="{ELLIPSIS}/x.txt",'}
        for text, shown in cut.items():
            with self.subTest(text=text):
                self.assertEqual(notify.plain(text, 200), shown)
        for text in ("a=b/c/d", "https://x.example/s?q=/a/b/c", "`scripts/x.py`"):
            with self.subTest(text=text):
                self.assertEqual(notify.plain(text, 200, keep_links=True), text)

    def test_a_home_folder_shows_no_account_name(self):
        cut = {"/Users/alice": ELLIPSIS, "/home/alice": ELLIPSIS,
               "(/Users/alice/)": f"({ELLIPSIS})", "HOME=/home/alice.": f"HOME={ELLIPSIS}.",
               "/Users/alice/x": f"{ELLIPSIS}/x"}
        for text, shown in cut.items():
            with self.subTest(text=text):
                self.assertEqual(notify.plain(text, 200), shown)


class SecondRoundSendTest(Sending):
    def test_two_refused_sends_end_the_step(self):
        for n in range(5):
            self.put()
        self.fake.fail_next("sendMessage", 400, "Bad Request: chat not found")
        self.fake.fail_next("sendMessage", 400, "Bad Request: chat not found")
        result = self.step()
        self.assertEqual((result["calls"], self.fake.sent), (2, []))
        self.assertEqual(len(self.state["notified"]["refused"]), 2)

    def test_the_error_stays_while_a_refused_key_waits(self):
        self.put()
        self.fake.fail_next("sendMessage", 400, "Bad Request: no")
        self.step()
        for n in range(10):
            self.put()
        self.step(NOW + timedelta(minutes=10))     # ten new ones: the refused key is not reached
        self.assertEqual(self.state["notified"]["error"],
                         "sending to Telegram: 400 Bad Request: no")
        self.fake.fail_next("sendMessage", 400, "Bad Request: no")
        self.step(NOW + timedelta(minutes=20))
        self.assertEqual([e["reason"] for e in self.logged("notify-failed")],
                         ["sending to Telegram: 400 Bad Request: no"])

    def test_an_error_of_another_kind_is_not_brought_back_by_a_waiting_refusal(self):
        self.put()
        self.fake.fail_next("sendMessage", 400, "Bad Request: no")
        self.step()
        for n in range(10):
            self.put()
        self.fake.fail_next("sendMessage", 500, "Internal Server Error")
        self.step(NOW + timedelta(minutes=10))
        self.assertEqual(self.state["notified"]["error"],
                         "sending to Telegram: 500 Internal Server Error")
        self.step(NOW + timedelta(minutes=20))   # clean, the cap reached before the refused key
        self.assertEqual(len(self.fake.sent), 10)
        self.assertTrue(self.state["notified"]["refused"])
        self.assertEqual(self.state["notified"]["error"], "sending to Telegram: bad-request")

    def test_the_stop_is_read_after_the_sleep(self):
        for n in range(3):
            self.put()

        def sleep(seconds):
            store.set_machine_stop("telegram", NOW)

        self.step(sleep=sleep)
        self.assertEqual(len(self.fake.sent), 1)


class LateDigestTest(Sending):
    """m3: a late digest close to today's time stands for today's too."""

    def test_a_morning_catch_up_is_not_followed_by_todays(self):
        self.cfg = config(digest={"at": "08:00", "tz": "UTC"})
        self.state["notified"] = {"decisions": {}, "alerts": {}, "digestDay": "2026-12-17"}
        client = Recorder()
        start = datetime(2026, 12, 19, 7, 30, tzinfo=timezone.utc)
        for n in range(12):
            client.now = start + timedelta(minutes=10 * n)
            self.step(client.now, client=client)
        self.assertEqual([at for at, _ in client.texts("daily digest")], [start])
        self.assertEqual(self.state["notified"]["digestDay"], "2026-12-19")

    def test_a_late_digest_far_from_todays_time_stays_yesterdays(self):
        cfg = config(digest={"at": "23:00", "tz": "UTC"})
        at = datetime(2026, 12, 19, 7, 0, tzinfo=timezone.utc)
        actions = notify.plan({"items": []}, cfg,
                              a_state({"decisions": {}, "alerts": {},
                                       "digestDay": "2026-12-17"}), at)
        self.assertEqual([a["day"] for a in actions], ["2026-12-18"])


class StatusShapeTest(Sending):
    """m4: the keys of a board entry, pinned."""

    def test_a_board_entry_has_these_keys(self):
        obj = {"stage": "parked", "stageSince": SINCE, "attempts": {}}
        obj.update({k: f"value of {k}" for k in core.FACTORY_RECORD_KEYS})
        data = {"items": [{"id": "BL-001", "name": "N", "status": "new",
                           "priority": "high", "factory": obj}]}
        with mock.patch.object(core, "load", return_value=copy.deepcopy(data)):
            shown = factory.status(self.path, now=NOW)["board"]["parked"][0]
        self.assertEqual(sorted(shown), sorted([
            "id", "name", "status", "priority", "stageSince", "attempts", "lastError", "parkedFrom",
            "parkedReason", "selectedAt", "groom", "triage", "review", "sentBack", "concern",
            "questions", "decisions", "assumptions", "confirmedAt", "tooVague", "build",
            "verify", "reviewed", "pr", "rework", "retried", "wireframe"]))

TOKEN2 = "987654321:BBB-second_TOKEN-for-tests-only-4567"
BOT2 = {"id": 987654321, "is_bot": True, "first_name": "Two", "username": "second_bot"}


class BotChangeTest(Sending):
    """What was said belongs to one bot: after set-up replaces it, what is
    open goes out again through the new bot and nothing of the old bot's
    messages is ever edited through it."""

    def setUp(self):
        super().setUp()
        self.secret["botId"] = 123456789
        telegram.save_secret(self.secret)

    def set_up_bot(self, fake, token):
        import factory_telegram_setup as tsetup
        answers = ["y", "y"]

        def out(line):
            if line.startswith("Send any message"):
                fake.push_message(4242, 4242, "hello")

        with mock.patch.object(tsetup, "SETUP_POLL_SECONDS", 0):
            self.assertTrue(tsetup.setup(self.path, ask=lambda prompt: answers.pop(0),
                                         secret_in=lambda prompt: token, out=out,
                                         api=fake.api, isatty=lambda: True))

    def test_a_replaced_bot_sends_what_is_open_again_and_edits_nothing(self):
        a = self.put()
        b = self.put()
        self.step()
        self.assertEqual(len(self.fake.sent), 2)
        self.answer(b, "tab")                   # its message is the old bot's
        self.state["notified"]["alerts"]["parked:BL-099"] = RAISED
        self.state["notified"]["refused"]["BL-098:Q1"] = RAISED
        self.state["notified"]["readError"] = "reading Telegram: conflict"
        day = self.state["notified"]["digestDay"]
        second = FakeTelegram(token=TOKEN2, bot=BOT2)
        self.addCleanup(second.stop)
        self.set_up_bot(second, TOKEN2)
        old_sent, old_edits = len(self.fake.sent), len(self.fake.edits)
        self.step(NOW + timedelta(minutes=5))
        self.assertEqual((len(self.fake.sent), len(self.fake.edits)), (old_sent, old_edits))
        self.assertEqual(second.edits, [])
        sent = [m["text"] for m in second.sent[1:]]       # [0] is set-up's own message
        self.assertEqual(len(sent), 1)
        self.assertTrue(sent[0].startswith(f"proj: {a} "), sent)
        notified = self.state["notified"]
        self.assertEqual(notified["bot"], 987654321)
        self.assertEqual(list(notified["decisions"]), [f"{a}:Q1"])
        self.assertEqual((notified["alerts"], notified["refused"]), ({}, {}))
        self.assertEqual(notified["digestDay"], day)
        self.assertEqual(notified["readError"], "reading Telegram: conflict")
        self.assertEqual([e["reason"] for e in self.logged("notify-reset")],
                         ["the bot changed"])
        self.step(NOW + timedelta(minutes=10))
        self.assertEqual(len(second.sent), 2)
        self.assertEqual(second.edits, [])
        self.assertEqual(len(self.logged("notify-reset")), 1)

    def test_a_secret_without_a_bot_id_counts_as_another_bot_once(self):
        self.secret.pop("botId")
        telegram.save_secret(self.secret)
        self.put()
        self.step()
        self.assertIsNone(self.state["notified"]["bot"])
        self.step(NOW + timedelta(minutes=5))
        self.assertEqual(len(self.fake.sent), 1)
        self.assertEqual(self.logged("notify-reset"), [])        # nothing was forgotten
        self.secret["botId"] = 123456789
        telegram.save_secret(self.secret)
        self.step(NOW + timedelta(minutes=10))
        self.assertEqual(len(self.fake.sent), 2)                  # sent afresh, once
        self.assertEqual(self.fake.edits, [])
        self.assertEqual(len(self.logged("notify-reset")), 1)
        self.step(NOW + timedelta(minutes=15))
        self.assertEqual(len(self.fake.sent), 2)

    def test_the_same_bot_set_up_again_changes_nothing(self):
        self.put()
        self.step()
        before = copy.deepcopy(self.state["notified"])
        self.set_up_bot(self.fake, TOKEN)
        self.step(NOW + timedelta(minutes=5))
        self.assertEqual(self.state["notified"]["decisions"], before["decisions"])
        self.assertEqual(len([m for m in self.fake.sent if m["text"].startswith("proj:")]), 1)
        self.assertEqual(self.logged("notify-reset"), [])


# ------------------------------------------- execution: pull requests ----

C1, C2 = "1" * 40, "2" * 40
PR_URL = "https://github.com/o/r/pull/5"
BRANCH = "factory/BL-001-add-the-guide"
PR_SINCE = store.iso(NOW - timedelta(minutes=20))


def at_merge(item_id="BL-001", name="Add the guide", pr=None, stage="merge", status="in-progress",
             **records):
    """A row at merge with the records the merge stage reads: built,
    verified and reviewed on one head, and a pull-request record."""
    obj = {"stage": stage, "stageSince": SINCE, "attempts": {},
           "triage": {"at": RAISED, "run": "r-triage", "route": "hands-off", "door": None},
           "build": {"at": RAISED, "run": "r-build", "outcome": "built", "model": "sonnet",
                     "complexity": "simple", "branch": BRANCH, "base": C1, "head": C2,
                     "files": 1, "lines": 1, "binary": 0, "classes": ["docs"],
                     "summary": "Added the guide.", "choices": [], "followUps": [],
                     "door": None, "testsChanged": [], "triedToPush": False, "denials": 0},
           "verify": {"at": RAISED, "run": "r-verify", "head": C2, "passed": True,
                      "sandbox": "off", "commands": [{"name": "tests", "exit": 0,
                                                      "seconds": 0.1}]},
           "reviewed": {"at": RAISED, "run": "r-review", "head": C2, "model": "opus",
                        "verdict": "pass", "reason": "It does what the item asks."},
           "pr": pr if pr is not None else local_pr()}
    obj.update(records)
    return {"id": item_id, "name": name, "description": "Add a guide.", "status": status,
            "priority": "medium", "artifacts": [], "factory": obj}


def local_pr(**over):
    pr = {"state": "local", "since": PR_SINCE, "branch": BRANCH, "who": "operator",
          "why": ["mode"]}
    pr.update(over)
    return pr


def opened_pr(**over):
    pr = {"state": "open", "since": PR_SINCE, "branch": BRANCH, "base": "main", "number": 5,
          "url": PR_URL, "head": C2, "who": "operator", "why": ["mode"]}
    pr.update(over)
    return pr


FAILED_SEEN = {"mergeable": "MERGEABLE", "checks": "failed", "failed": ["deploy / preview"]}
CHECK_WORDS = 'GitHub\'s "deploy / preview" check failed on this change.'
READY = "is ready for you to merge. Nothing needs checking."
WAITING = "is waiting for you. {} to look at before you merge."
ESCALATED = {"at": RAISED, "run": "r-review", "head": C2, "model": "opus",
             "verdict": "escalate", "reason": "The menu changed too."}


def failed_pr(*before, **over):
    """An open record whose check failed: `before` are the reasons it had."""
    return opened_pr(**dict({"why": list(before) + ["checks-failed"], "seen": dict(FAILED_SEEN)},
                            **over))


def exec_config(build="on", merge="off", **notify_over):
    cfg = config(**notify_over)
    cfg["stages"]["build"]["mode"] = build
    cfg["stages"]["merge"]["mode"] = merge
    return cfg


def pr_alerts(items, cfg=None, state=None, project="proj"):
    found = notify.alerts(board_like(items, state, cfg or exec_config()))
    return {k: v for k, v in found.items() if k.startswith("pr:")}


class PullRequestAlertTest(unittest.TestCase):
    KEY = f"pr:BL-001:{PR_SINCE}"

    def test_an_open_pull_request_that_is_yours_in_both_details(self):
        row = at_merge(pr=opened_pr())
        self.assertEqual(pr_alerts([row]), {
            self.KEY: f"proj: BL-001 Add the guide {READY}\n{PR_URL}"})
        self.assertEqual(pr_alerts([row], exec_config(detail="minimal")), {
            self.KEY: "A pull request is waiting on BL-001."})

    def test_a_policy_reason_is_ready_to_merge(self):
        row = at_merge(pr=opened_pr(why=["mode", "route", "class", "door"]))
        self.assertEqual(pr_alerts([row])[self.KEY].split("\n"),
                         [f"proj: BL-001 Add the guide {READY}", PR_URL])

    def test_with_something_to_look_at_it_says_how_many_things(self):
        # Review D M3: "is ready to merge" was said for a refused merge too.
        one, two = WAITING.format("1 thing"), WAITING.format("2 things")
        cases = ((opened_pr(why=["mode", "refused"]), {}, one),
                 (opened_pr(why=["checks-timeout"]), {}, one),
                 (opened_pr(why=["mode", "base-moved", "refused"]), {}, two),
                 (opened_pr(why=["escalated"]), {"reviewed": ESCALATED}, one),
                 (opened_pr(why=["base-moved", "escalated"]), {"reviewed": ESCALATED}, two),
                 (opened_pr(takenOver=True, why=["taken-over"]), {}, one),
                 # Taken over with no such reason (a row from a pull): never "ready".
                 (opened_pr(takenOver=True, why=["mode"]), {}, one))
        for pr, records, said in cases:
            with self.subTest(why=pr["why"], taken=pr.get("takenOver")):
                row = at_merge(pr=pr, **records)
                self.assertEqual(pr_alerts([row]), {
                    self.KEY: f"proj: BL-001 Add the guide {said}\n{PR_URL}"})
                self.assertEqual(pr_alerts([row], exec_config(detail="minimal")),
                                 {self.KEY: "A pull request is waiting on BL-001."})

    def test_the_number_is_the_asks_own(self):
        # What the tab, factory prs and GitHub number is what is counted here.
        row = at_merge(pr=opened_pr(why=["mode", "base-moved", "refused"]), reviewed=ESCALATED)
        [pull] = notify.status_like({"items": [row]}, exec_config(), a_state(), "proj")["prs"]
        self.assertEqual(asks.look_count(pull["ask"]), 3)
        self.assertIn(WAITING.format("3 things"), pr_alerts([row])[self.KEY])

    def test_a_reason_that_is_only_good_to_know_needs_no_look(self):
        # The size makes it the operator's to merge, and there is nothing to check.
        build = dict(at_merge()["factory"]["build"], lines=5000)
        row = at_merge(pr=opened_pr(why=["mode", "size"]), build=build)
        self.assertEqual(pr_alerts([row])[self.KEY].split("\n")[0],
                         f"proj: BL-001 Add the guide {READY}")

    FAILED_KEY = KEY + ":checks-failed"

    def test_a_failed_check_is_named_under_a_key_of_its_own(self):
        # Whoever merged it before: the operator's by its mode, or the factory's.
        for before, merge_mode in ((("mode",), "off"), ((), "on")):
            with self.subTest(before=before):
                row = at_merge(pr=failed_pr(*before))
                cfg = exec_config(merge=merge_mode)
                self.assertEqual(pr_alerts([row], cfg), {
                    self.FAILED_KEY: f"proj: BL-001 Add the guide: {CHECK_WORDS}\n{PR_URL}"})
                self.assertEqual(pr_alerts([row], exec_config(merge=merge_mode,
                                                              detail="minimal")),
                                 {self.FAILED_KEY: "A check failed on the pull request of "
                                                   "BL-001."})
        self.assertEqual(notify._alert_item(self.FAILED_KEY), "BL-001")
        self.assertTrue(self.FAILED_KEY.startswith(notify.MARKED_AFTER_QUIET))

    def test_the_failed_check_is_what_is_said_beside_an_earlier_reason(self):
        # The key says a check failed, so the text does: not the reason the
        # record already had, which was said before.
        row = at_merge(pr=failed_pr("mode", "escalated", "base-moved"))
        self.assertEqual(pr_alerts([row])[self.FAILED_KEY].split("\n")[0],
                         f"proj: BL-001 Add the guide: {CHECK_WORDS}")

    def test_a_failed_checks_name_is_githubs_text(self):
        names = ["deploy\nhttps://evil.example/x", "b\u202e /Users/someone/secret/plan.md",
                 "c```"]
        row = at_merge(pr=failed_pr("mode", seen=dict(FAILED_SEEN, failed=names)))
        text = pr_alerts([row])[self.FAILED_KEY]
        lines = text.split("\n")
        self.assertEqual((len(lines), lines[1]), (2, PR_URL))
        self.assertTrue(lines[0].startswith(
            "proj: BL-001 Add the guide: These checks failed on GitHub: "), lines[0])
        for word in ("\u202e", "```", "someone", "https://evil"):
            self.assertNotIn(word, lines[0])
        # No name on the record: the words alone, under the same key.
        bare = at_merge(pr=failed_pr("mode", seen=dict(FAILED_SEEN, failed=[])))
        title = asks.ready("checks-failed", {"names": [], "more": 0, "verified": False},
                           "merge")["title"]
        self.assertEqual(pr_alerts([bare])[self.FAILED_KEY].split("\n")[0],
                         f"proj: BL-001 Add the guide: {title}")
        # An entry with no ask at all: the same title.
        for ask in (None, "x", {}, {"look": "x"}, {"look": [None, {"about": "checks-failed"}]}):
            with self.subTest(ask=ask):
                self.assertEqual(notify._failed_title({"ask": ask}), title)

    def test_a_local_record_never_takes_the_failed_checks_key(self):
        # A hand edit, or a row that arrived with a pull: nothing was read
        # from GitHub for a record that is not pushed.
        row = at_merge(pr=local_pr(why=["mode", "checks-failed"]))
        self.assertEqual(list(pr_alerts([row], exec_config(build="report"))), [self.KEY])

    def test_one_not_pushed_waits_for_you_to_push_it(self):
        row = at_merge()
        for build in ("report", "off"):
            with self.subTest(build=build):
                self.assertEqual(pr_alerts([row], exec_config(build=build)), {
                    self.KEY: "proj: BL-001 Add the guide is built and ready for you to push."})
                self.assertEqual(pr_alerts([row], exec_config(build=build, detail="minimal")),
                                 {self.KEY: "A pull request is waiting on BL-001."})
        # A local record of the factory's, in build mode report: the operator pushes it.
        mine = at_merge(pr=local_pr(who="factory", why=[]))
        self.assertIn("is built and ready for you to push.",
                      pr_alerts([mine], exec_config(build="report"))[self.KEY])
        # With something to look at first: the number, and "push", not "merge".
        odd = at_merge(pr=local_pr(why=["mode", "escalated"]), reviewed=ESCALATED)
        self.assertEqual(pr_alerts([odd], exec_config(build="report"))[self.KEY],
                         "proj: BL-001 Add the guide is built. 1 thing to look at before you "
                         "push it.")

    def test_none_while_the_tick_pushes_it_itself(self):
        # Build mode on and nothing holds it: the next tick pushes it, so it
        # is not yet the operator's to push, whoever merges it later.
        for who, why in (("operator", ["mode"]), ("factory", [])):
            with self.subTest(who=who):
                row = at_merge(pr=local_pr(who=who, why=why))
                self.assertEqual(pr_alerts([row], exec_config(build="on")), {})

    def test_none_for_one_the_factory_will_merge(self):
        row = at_merge(pr=opened_pr(who="factory", why=[]))
        self.assertEqual(pr_alerts([row], exec_config(merge="on")), {})
        self.assertEqual(pr_alerts([row], exec_config(build="off", merge="on")), {})

    def test_a_local_record_that_cannot_be_pushed_is_never_called_ready(self):
        said = "proj: BL-001 Add the guide is built. 1 thing to look at before you push it."
        for reason in ("tip-moved", "branch-exists", "taken-over"):
            for build in ("on", "report"):
                with self.subTest(reason=reason, build=build):
                    row = at_merge(pr=local_pr(why=["mode", reason]))
                    self.assertEqual(pr_alerts([row], exec_config(build=build)), {self.KEY: said})
                    minimal = pr_alerts([row], exec_config(build=build, detail="minimal"))
                    self.assertEqual(minimal, {self.KEY: "A pull request is waiting on BL-001."})
        # Taken over with no such reason: the push is refused all the same.
        taken = at_merge(pr=local_pr(takenOver=True, why=["mode"]))
        self.assertEqual(pr_alerts([taken], exec_config(build="report")), {self.KEY: said})

    def test_none_away_from_merge_or_once_shipped(self):
        for row in (at_merge(pr=opened_pr(), stage="build"),
                    at_merge(pr=opened_pr(), stage="done", status="shipped"),
                    at_merge(pr=opened_pr(), status="shipped"),
                    at_merge(pr=opened_pr(state="merged"))):
            with self.subTest(row=row["factory"]["stage"]):
                self.assertEqual(pr_alerts([row]), {})

    def test_the_key_follows_the_records_since_else_the_stage_since(self):
        row = at_merge(pr=opened_pr(since=RAISED))
        self.assertEqual(list(pr_alerts([row])), [f"pr:BL-001:{RAISED}"])
        bare = opened_pr()
        del bare["since"]
        self.assertEqual(list(pr_alerts([at_merge(pr=bare)])), [f"pr:BL-001:{SINCE}"])

    def test_the_address_line_survives_plain_and_a_bad_one_is_left_out(self):
        self.assertEqual(notify.plain(PR_URL, core.URL_MAX, keep_links=True), PR_URL)
        long = "https://github.com/" + "o" * 120 + "/" + "r" * 120 + "/pull/123456789"
        self.assertEqual(notify.plain(long, core.URL_MAX, keep_links=True), long)
        row = at_merge(pr=opened_pr(number=123456789, url=long))
        self.assertEqual(pr_alerts([row])[self.KEY].split("\n")[1], long)
        for bad in ("javascript:alert(1)", "https://evil.example/o/r/pull/5",
                    "https://github.com/o/r/pull/6", "https://github.com/o/r/pull/5?x=1",
                    "https://github.com/o/r/pull/5‮", "http://github.com/o/r/pull/5",
                    "/Users/someone/pull/5"):
            with self.subTest(bad=bad):
                text = pr_alerts([at_merge(pr=opened_pr(url=bad))])[self.KEY]
                self.assertEqual(text, f"proj: BL-001 Add the guide {READY}")

    def test_a_hostile_name_stays_on_the_first_line(self):
        names = ["Fix\nhttps://evil.example/pull/1\n‮exe.txt",
                 "https://github.com/o/r/pull/9",
                 "x y ``` /Users/someone/secret/plan.md"]
        for name in names:
            with self.subTest(name=name):
                text = pr_alerts([at_merge(name=name, pr=opened_pr())])[self.KEY]
                lines = text.split("\n")
                self.assertEqual(len(lines), 2)
                self.assertEqual(lines[1], PR_URL)
                self.assertTrue(lines[0].startswith("proj: BL-001 "))
                self.assertTrue(lines[0].endswith(" " + READY))
                self.assertNotIn("‮", text)
                self.assertNotIn("```", text)
                self.assertNotIn("someone", text)
        minimal = pr_alerts([at_merge(name=names[0], pr=opened_pr())],
                            exec_config(detail="minimal"))
        self.assertEqual(list(minimal.values()), ["A pull request is waiting on BL-001."])

    def test_the_longest_alert_fits_in_utf16_units(self):
        row = at_merge(name="\U0001F680" * 200, pr=opened_pr(
            number=123456789,
            url="https://github.com/" + "o" * 135 + "/" + "r" * 125 + "/pull/123456789"))
        like = board_like([row], cfg=exec_config(), project="\U0001F680" * 200)
        text = notify.alerts(like)[self.KEY]
        self.assertLessEqual(units(text), notify.MESSAGE_MAX)
        self.assertEqual(text.split("\n")[1], row["factory"]["pr"]["url"])


class DeployAlertTest(unittest.TestCase):
    def state(self, name, run=7):
        return a_state(deploy={"state": name, "since": RAISED, "workflow": "Deploy", "runs": [run],
                               "item": "BL-001", "number": 5, "repo": "o/r"})

    def said(self, like):
        return {k: v for k, v in notify.alerts(like).items() if k.startswith("deploy-")}

    def test_one_alert_for_each_run_that_stands(self):
        for name, start in (("failed", "proj: BL-001 did not go live: Deploy failed on GitHub."),
                            ("overdue", "proj: BL-001 is not live yet: Deploy on GitHub")):
            said = self.said(board_like([], self.state(name)))
            self.assertEqual(list(said), [f"deploy-{name}:7"])
            self.assertTrue(said[f"deploy-{name}:7"].startswith(start), said)
            self.assertTrue(f"deploy-{name}:7".startswith(notify.MARKED_AFTER_QUIET))
            self.assertEqual(list(self.said(board_like([], self.state(name, 8)))),
                             [f"deploy-{name}:8"])
            short = self.said(board_like([], self.state(name), config(detail="minimal")))
            self.assertEqual(short, {f"deploy-{name}:7": notify.DEPLOY_SHORT[name]})
        for name in ("waiting", "fine", None):
            self.assertEqual(self.said(board_like([], self.state(name))), {})


class MergeErrorAlertTest(unittest.TestCase):
    def test_a_merge_error_is_one_alert_keyed_on_when_it_began(self):
        failed = a_state(mergeError={"reason": "could not reach GitHub: see "
                                               "/Users/someone/proj/x.log", "since": RAISED})
        self.assertEqual({k: v for k, v in notify.alerts(board_like([], failed)).items()
                          if k.startswith("merge:")},
                         {f"merge:{RAISED}": "proj: The factory could not finish its work on "
                                             "pull requests: could not reach GitHub: see "
                                             "…/x.log. It tries again by itself."})
        minimal = notify.alerts(board_like([], failed, config(detail="minimal")))
        self.assertEqual(minimal, {f"merge:{RAISED}": "The merge step failed."})
        for none in (None, {}, {"reason": "r"}, "x"):
            with self.subTest(none=none):
                self.assertEqual(notify.alerts(board_like([], a_state(mergeError=none))), {})


class PullRequestPlanTest(unittest.TestCase):
    plan = PlanTest.plan
    notified = PlanTest.notified
    KEY = PullRequestAlertTest.KEY

    def run_plan(self, items, notified=None, cfg=None, **state):
        return notify.plan({"items": items}, cfg or exec_config(digest={"at": "23:00",
                                                                        "tz": "UTC"}),
                           a_state(notified, **state), NOW, project="proj", key=KEY)

    def test_said_once_with_no_buttons_and_forgotten_when_it_stops_being_yours(self):
        row = at_merge(pr=opened_pr())
        for detail in ("full", "minimal"):
            with self.subTest(detail=detail):
                cfg = exec_config(detail=detail, digest={"at": "23:00", "tz": "UTC"})
                [action] = self.run_plan([row], cfg=cfg)
                self.assertEqual((action["do"], action["kind"], action["key"], action["item"]),
                                 ("send", "alert", self.KEY, "BL-001"))
                self.assertIsNone(action["buttons"])
        said = self.notified(alerts={self.KEY: RAISED})
        self.assertEqual(self.run_plan([row], said), [])
        gone = [
            at_merge(pr=opened_pr(who="factory", why=[])),          # the factory's now
            at_merge(pr=opened_pr(), stage="done", status="shipped"),   # it shipped
            at_merge(pr=opened_pr(), stage="build"),                # it left merge
        ]
        for after in gone:
            with self.subTest(stage=after["factory"]["stage"]):
                cfg = exec_config(merge="on", digest={"at": "23:00", "tz": "UTC"})
                self.assertEqual(self.run_plan([after], said, cfg=cfg),
                                 [{"do": "forget", "key": self.KEY, "kind": "alert",
                                   "text": None}])

    FAILED_KEY = PullRequestAlertTest.FAILED_KEY

    def keys(self, actions):
        return [(a["do"], a["key"]) for a in actions]

    def test_a_failed_check_on_the_factorys_pull_request_is_said_once(self):
        cfg = exec_config(merge="on", digest={"at": "23:00", "tz": "UTC"})
        mine = at_merge(pr=opened_pr(who="factory", why=[]))
        self.assertEqual(self.run_plan([mine], cfg=cfg), [])
        failed = at_merge(pr=failed_pr())
        [action] = self.run_plan([failed], cfg=cfg)
        self.assertEqual((action["do"], action["kind"], action["key"], action["item"],
                          action["buttons"]),
                         ("send", "alert", self.FAILED_KEY, "BL-001", None))
        self.assertEqual(action["text"].split("\n")[0],
                         f"proj: BL-001 Add the guide: {CHECK_WORDS}")
        said = self.notified(alerts={self.FAILED_KEY: RAISED})
        self.assertEqual(self.run_plan([failed], said, cfg=cfg), [])
        # Another check's name on the same record is the same state of it.
        other = at_merge(pr=failed_pr(seen=dict(FAILED_SEEN, failed=["ci / tests", "lint"])))
        self.assertEqual(self.run_plan([other], said, cfg=cfg), [])
        # The check passes: the factory's again, and nothing more is said.
        self.assertEqual(self.run_plan([mine], said, cfg=cfg),
                         [{"do": "forget", "key": self.FAILED_KEY, "kind": "alert",
                           "text": None}])

    def test_a_failed_check_is_said_for_a_pull_request_already_said_to_be_ready(self):
        # A why that changes keeps the record's since, so its key: without a
        # key of its own the failed check was never said for a pull request
        # the operator had been told was ready to merge.
        ready = at_merge(pr=opened_pr())
        said = self.notified(alerts={self.KEY: RAISED})
        self.assertEqual(self.run_plan([ready], said), [])
        failed = at_merge(pr=failed_pr("mode"))
        actions = self.run_plan([failed], said)
        self.assertEqual(self.keys(actions), [("forget", self.KEY), ("send", self.FAILED_KEY)])
        self.assertIn(CHECK_WORDS, actions[1]["text"])
        told = self.notified(alerts={self.FAILED_KEY: RAISED})
        self.assertEqual(self.run_plan([failed], told), [])
        # It passes later: ready to merge again, said once more.
        actions = self.run_plan([ready], told)
        self.assertEqual(self.keys(actions), [("forget", self.FAILED_KEY), ("send", self.KEY)])
        self.assertEqual(actions[1]["text"].split("\n")[0],
                         f"proj: BL-001 Add the guide {READY}")

    def test_any_other_reason_that_comes_later_keeps_the_records_key(self):
        # As before: one alert per state of the record (not pushed, open).
        said = self.notified(alerts={self.KEY: RAISED})
        for why in (["mode", "refused"], ["mode", "checks-timeout"], ["mode", "base-moved"]):
            with self.subTest(why=why):
                self.assertEqual(self.run_plan([at_merge(pr=opened_pr(why=why))], said), [])

    def test_pushed_by_the_operator_it_is_said_again_with_its_address(self):
        local = at_merge()
        cfg = exec_config(build="report", digest={"at": "23:00", "tz": "UTC"})
        [first] = self.run_plan([local], cfg=cfg)
        self.assertIn("is built and ready for you to push.", first["text"])
        opened = at_merge(pr=opened_pr(since=store.iso(NOW)))
        actions = self.run_plan([opened], self.notified(alerts={first["key"]: RAISED}), cfg=cfg)
        self.assertEqual([(a["do"], a["key"]) for a in actions],
                         [("forget", first["key"]), ("send", f"pr:BL-001:{store.iso(NOW)}")])
        self.assertTrue(actions[1]["text"].endswith("\n" + PR_URL))

    def test_a_merge_error_is_forgotten_when_it_clears(self):
        error = {"reason": "gh is not logged in", "since": RAISED}
        [action] = self.run_plan([], mergeError=error)
        self.assertEqual((action["do"], action["key"]), ("send", f"merge:{RAISED}"))
        said = self.notified(alerts={f"merge:{RAISED}": RAISED})
        self.assertEqual(self.run_plan([], said, mergeError=error), [])
        self.assertEqual([(a["do"], a["key"]) for a in self.run_plan([], said, mergeError=None)],
                         [("forget", f"merge:{RAISED}")])


class PullRequestQuietTest(unittest.TestCase):
    NIGHT = QuietPlanTest.NIGHT
    AFTER = QuietPlanTest.AFTER
    KEY = PullRequestAlertTest.KEY

    def cfg(self):
        return exec_config(quiet=self.NIGHT, digest={"at": "08:00", "tz": "UTC"})

    def test_first_seen_in_quiet_hours_it_is_only_in_the_digest(self):
        row = at_merge(pr=opened_pr())
        error = {"reason": "gh is not logged in", "since": RAISED}
        inside = notify.plan({"items": [row]}, self.cfg(), a_state(None, mergeError=error),
                             NOW, project="proj", key=KEY)
        self.assertEqual(by_do(inside, "send", "edit"), [])
        self.assertEqual(sorted(a["key"] for a in by_do(inside, "hold-back")),
                         [f"merge:{RAISED}", self.KEY])
        seen = {"decisions": {}, "alerts": {}, "quietSeen": [self.KEY, f"merge:{RAISED}"]}
        after = notify.plan({"items": [row]}, self.cfg(), a_state(seen, mergeError=error),
                            self.AFTER, project="proj", key=KEY)
        self.assertEqual(sorted((a["do"], a["key"]) for a in after if a["do"] != "send"),
                         sorted([("mark", self.KEY), ("mark", f"merge:{RAISED}"),
                                 ("unquiet", None)]))
        [digest] = by_do(after, "send")
        self.assertEqual(digest["kind"], "digest")
        self.assertIn("- BL-001 Add the guide: pull request #5 to merge.", digest["text"])

    def test_a_check_that_failed_in_quiet_hours_is_counted_in_the_digest(self):
        key = PullRequestAlertTest.FAILED_KEY
        row = at_merge(pr=failed_pr("mode"))
        said = {"decisions": {}, "alerts": {self.KEY: RAISED}}
        inside = notify.plan({"items": [row]}, self.cfg(), a_state(said), NOW, project="proj",
                             key=KEY)
        self.assertEqual(by_do(inside, "send", "edit"), [])
        self.assertEqual([a["key"] for a in by_do(inside, "hold-back")], [key])
        seen = {"decisions": {}, "alerts": {}, "quietSeen": [key]}
        after = notify.plan({"items": [row]}, self.cfg(), a_state(seen), self.AFTER,
                            project="proj", key=KEY)
        self.assertEqual(sorted((a["do"], a["key"]) for a in after if a["do"] != "send"),
                         sorted([("mark", key), ("unquiet", None)]))
        [digest] = by_do(after, "send")
        self.assertEqual(digest["kind"], "digest")
        self.assertIn("- BL-001 Add the guide: pull request #5, 1 thing to look at.",
                      digest["text"].split("\n"))

    def test_in_minimal_detail_the_digest_counts_the_check_that_failed_at_night(self):
        # The alert is held back, then marked as said: the digest is the only
        # place the failure is told, so it must not count it under "to merge".
        key = PullRequestAlertTest.FAILED_KEY
        cfg = exec_config(quiet=self.NIGHT, digest={"at": "08:00", "tz": "UTC"},
                          detail="minimal")
        row = at_merge(pr=failed_pr("mode"))
        said = {"decisions": {}, "alerts": {self.KEY: RAISED}}
        inside = notify.plan({"items": [row]}, cfg, a_state(said), NOW, project="proj", key=KEY)
        self.assertEqual(by_do(inside, "send", "edit"), [])
        self.assertEqual([a["key"] for a in by_do(inside, "hold-back")], [key])
        seen = {"decisions": {}, "alerts": {}, "quietSeen": [key]}
        after = notify.plan({"items": [row]}, cfg, a_state(seen), self.AFTER, project="proj",
                            key=KEY)
        self.assertEqual(sorted((a["do"], a["key"]) for a in after if a["do"] != "send"),
                         sorted([("mark", key), ("unquiet", None)]))
        [digest] = by_do(after, "send")
        self.assertEqual(digest["kind"], "digest")
        self.assertIn("0 pull requests to merge, 1 with a failed check, 0 to push, "
                      "0 to look at.", digest["text"])
        self.assertNotIn("deploy", digest["text"])


PR_EVENTS = [
    an_event("pr-merged", item="BL-030", number=3, by="factory"),
    an_event("pr-merged", item="BL-031", number=4, by="operator"),
    an_event("sent-back-to-build", item="BL-032", **{"from": "verify", "count": 1}),
    an_event("pr-sent-back", item="BL-033"),
    an_event("pr-closed", item="BL-034", number=6,
             reason="the pull request was closed without merging"),
    an_event("pr-left", item="BL-035", number=7, url="https://github.com/o/r/pull/7",
             branch="factory/BL-035-x", closed=False),
    an_event("pr-left", item="BL-036", number=None, url=None, branch="factory/BL-036-y",
             closed=False),
    an_event("pr-left", item="BL-037", number=8, url="https://evil.example/pull/8",
             branch="factory/BL-037-z", closed=True),
]


class PullRequestDigestTest(unittest.TestCase):
    def setUp(self):
        self.items = [
            at_merge("BL-001", "Merge me\n/Users/someone/x/y.md", pr=opened_pr()),
            at_merge("BL-002", "Push me", pr=local_pr(since=RAISED)),
            at_merge("BL-003", "Look at me", pr=local_pr(why=["mode", "tip-moved"])),
            at_merge("BL-004", "The factory's", pr=opened_pr(who="factory", why=[]))]
        self.like = board_like(self.items, cfg=exec_config(build="report", merge="on"))

    def test_needs_you_and_done_in_full(self):
        text = notify.digest_text("proj", self.like, PR_EVENTS, "full")
        self.assertEqual(text, "\n".join([
            "proj: daily digest.",
            "Needs you:",
            "- BL-001 Merge me …/y.md: pull request #5 to merge.",
            "- BL-002 Push me: built, waits for you to push it.",
            "- BL-003 Look at me: built, 1 thing to look at before you push it.",
            "Done in the last 24 hours:",
            "- Runs: 0.",
            "- BL-030: shipped, merged by the factory.",
            "- BL-031: shipped, merged by you.",
            "- BL-032: sent back to build from verify.",
            "- BL-033: sent back to build by you.",
            "- BL-034: pull request #6 was closed; it stays parked.",
            "- BL-035: left the factory. Its pull request #7 from factory/BL-035-x stays open "
            "on GitHub: merge or close it there.",
            "- BL-036: left the factory. Its branch factory/BL-036-y stays on GitHub: delete "
            "it there if you do not want it.",
            "- BL-037: left the factory. Its pull request #8 was closed; its branch "
            "factory/BL-037-z is still on GitHub: delete it there if you do not want it.",
            "In place of asking:",
            "- Assumed: 0. Settled by default or precedent: 0."]))
        self.assertNotIn("evil", text)

    def test_an_open_one_with_something_to_look_at_says_how_many_things(self):
        # What the alert counts: a failed check, a refused merge, a review
        # that asked for a person, a pull request changed by someone else.
        cases = ((failed_pr("mode"), {}, "1 thing", True),
                 (failed_pr("mode", "base-moved"), {}, "2 things", True),
                 (opened_pr(why=["mode", "refused"]), {}, "1 thing", False),
                 (opened_pr(why=["mode", "escalated"]), {"reviewed": ESCALATED}, "1 thing",
                  False),
                 (opened_pr(takenOver=True, why=["taken-over"]), {}, "1 thing", False))
        for pr, records, things, failed in cases:
            with self.subTest(why=pr["why"]):
                like = board_like([at_merge(pr=pr, **records)], cfg=exec_config())
                lines = notify.digest_text("proj", like, [], "full").split("\n")
                self.assertIn(f"- BL-001 Add the guide: pull request #5, {things} to look at.",
                              lines)
                self.assertFalse([line for line in lines if "to merge." in line])
                # Minimal: counts and fixed words only. A failed check is
                # counted apart, and not under "to merge".
                minimal = notify.digest_text("proj", like, [], "minimal")
                counts = ("0 pull requests to merge, 1 with a failed check, 0 to push, "
                          "0 to look at." if failed else
                          "1 pull request to merge, 0 with a failed check, 0 to push, "
                          "0 to look at.")
                self.assertIn(counts, minimal)
                for word in ("deploy", "BL-0", "GitHub"):
                    self.assertNotIn(word, minimal)

    def test_one_to_push_with_something_to_look_at_first(self):
        row = at_merge(pr=local_pr(why=["mode", "escalated"]), reviewed=ESCALATED)
        like = board_like([row], cfg=exec_config(build="report"))
        self.assertIn("- BL-001 Add the guide: built, 1 thing to look at before you push it.",
                      notify.digest_text("proj", like, [], "full").split("\n"))
        self.assertIn("1 to push, 0 to look at.",
                      notify.digest_text("proj", like, [], "minimal"))

    def test_minimal_counts_a_failed_check_by_the_alerts_own_test(self):
        # Two open with a failed check, one open without, and a record not
        # pushed that holds the reason by hand: nothing was read from GitHub
        # for it, so it is not one (the alert's key says the same).
        items = [at_merge("BL-001", "A", pr=failed_pr("mode")),
                 at_merge("BL-002", "B", pr=failed_pr("mode", "escalated")),
                 at_merge("BL-003", "C", pr=opened_pr()),
                 at_merge("BL-004", "D", pr=local_pr(why=["mode", "checks-failed"]))]
        like = board_like(items, cfg=exec_config(build="report"))
        self.assertIn("1 pull request to merge, 2 with a failed check, 1 to push, "
                      "0 to look at.", notify.digest_text("proj", like, [], "minimal"))
        keys = sorted(k for k in notify.alerts(like) if k.endswith(":checks-failed"))
        self.assertEqual(keys, [f"pr:BL-001:{PR_SINCE}:checks-failed",
                                f"pr:BL-002:{PR_SINCE}:checks-failed"])

    def test_minimal_is_counts_only(self):
        text = notify.digest_text("proj", self.like, PR_EVENTS, "minimal")
        self.assertEqual(text, "\n".join([
            "Daily digest.",
            "Needs you: 0 open decisions, 0 waiting for Continue, 0 review cards, 0 parked, "
            "0 operator holds, 1 pull request to merge, 0 with a failed check, 1 to push, "
            "1 to look at.",
            "Last 24 hours: 0 runs, 0 advanced, 2 shipped (1 merged by the factory, 1 by you), "
            "2 sent back to build, 1 pull request closed, 3 left with a pull request or "
            "branch.",
            "In place of asking: 0 assumed, 0 settled by default or precedent."]))
        for word in ("BL-0", "Merge me", "proj", "github"):
            self.assertNotIn(word, text)

    def test_hostile_event_fields_stay_one_plain_line_each(self):
        hostile = [an_event("pr-merged", item="BL-1\nforged line", by="x‮"),
                   an_event("sent-back-to-build", item="BL-2", **{"from": "a\nb" * 50}),
                   an_event("pr-closed", item="BL-3", number="7\n- forged"),
                   an_event("pr-left", item="BL-4", number=True, url=3, branch="b\n- forged",
                            closed="yes"),
                   an_event("pr-left", item="BL-5")]
        text = notify.digest_text("proj", board_like([]), hostile, "full")
        lines = text.split("\n")
        self.assertFalse([line for line in lines if line.startswith("- forged")])
        self.assertNotIn("‮", text)
        self.assertIn("- BL-1 forged line: shipped.", lines)
        self.assertIn("- BL-3: the pull request was closed; it stays parked.", lines)
        self.assertIn("- BL-5: left the factory.", lines)


class InstructionDigestTest(unittest.TestCase):
    """The digest names what the factory merged whose build edited an
    instruction file: with stages.build.instructions `edit`, a line a model
    wrote can reach main unread, and this is where the operator hears."""

    EDITED = [
        an_event("pr-merged", item="BL-040", number=9, by="factory",
                 instructions=["CLAUDE.md"]),
        an_event("pr-merged", item="BL-041", number=10, by="operator",
                 instructions=["AGENTS.md"]),
        an_event("pr-merged", item="BL-042", number=11, by="factory"),
        an_event("pr-merged", item="BL-043", number=12, by="factory", instructions=[])]

    def full(self, found):
        return notify.digest_text("proj", board_like([]), found, "full").split("\n")

    def test_full_names_the_files_under_the_items_shipped_line(self):
        lines = self.full(self.EDITED)
        at = lines.index("- BL-040: shipped, merged by the factory.")
        self.assertEqual(lines[at + 1], "- BL-040 changed CLAUDE.md.")
        self.assertEqual(lines[at + 2], "- BL-041: shipped, merged by you.")
        self.assertEqual([line for line in lines if " changed " in line],
                         ["- BL-040 changed CLAUDE.md."])

    def test_a_merge_by_the_operator_is_not_named(self):
        lines = self.full([self.EDITED[1]])
        self.assertIn("- BL-041: shipped, merged by you.", lines)
        self.assertFalse([line for line in lines if "changed" in line])

    def test_several_files_are_joined_and_the_rest_counted(self):
        def merged(n):
            return [an_event("pr-merged", item="BL-040", number=9, by="factory",
                             instructions=[f"d{i}/CLAUDE.md" for i in range(n)])]

        shown = notify.INSTRUCTION_FILES_SHOWN
        self.assertEqual(shown, 3)
        self.assertIn("- BL-040 changed d0/CLAUDE.md, d1/CLAUDE.md, d2/CLAUDE.md.",
                      self.full(merged(shown)))                 # at the bound
        self.assertIn("- BL-040 changed d0/CLAUDE.md, d1/CLAUDE.md, d2/CLAUDE.md and 1 more.",
                      self.full(merged(shown + 1)))             # one past it
        self.assertIn("- BL-040 changed d0/CLAUDE.md, d1/CLAUDE.md, d2/CLAUDE.md and 7 more.",
                      self.full(merged(10)))

    def test_minimal_is_the_count_in_a_fixed_sentence(self):
        text = notify.digest_text("proj", board_like([]), self.EDITED, "minimal")
        self.assertIn("Last 24 hours: 0 runs, 0 advanced, 4 shipped (3 merged by the factory, "
                      "1 by you), 1 changed an instruction file, 0 sent back to build, "
                      "0 pull requests closed, 0 left with a pull request or branch.", text)
        for word in ("CLAUDE", "AGENTS", "BL-0"):
            self.assertNotIn(word, text)
        two = self.EDITED + [an_event("pr-merged", item="BL-044", number=13, by="factory",
                                      instructions=["docs/AGENTS.md"])]
        self.assertIn("2 changed an instruction file, ",
                      notify.digest_text("proj", board_like([]), two, "minimal"))

    def test_with_none_the_digest_has_no_new_word(self):
        # The mode notes: no event carries the files, and both details read
        # as in 0.18.1 (PullRequestDigestTest compares each whole text).
        plain = [self.EDITED[1], self.EDITED[2], self.EDITED[3]]
        for detail in ("full", "minimal"):
            with self.subTest(detail=detail):
                self.assertNotIn("changed", notify.digest_text("proj", board_like([]), plain,
                                                               detail))

    def test_hostile_files_stay_on_the_items_one_plain_line(self):
        hostile = [an_event("pr-merged", item="BL-040", number=9, by="factory",
                            instructions=["CLAUDE.md\n- forged line", 7, None, "",
                                          "/srv/checkout/AGENTS.md", "x\u202e" * 100]),
                   an_event("pr-merged", item="BL-041", number=10, by="factory",
                            instructions="CLAUDE.md"),
                   an_event("pr-merged", item="BL-042", number=11, by="factory",
                            instructions=[7, None, ""])]
        lines = self.full(hostile)
        self.assertFalse([line for line in lines if line.startswith("- forged")])
        [line] = [line for line in lines if " changed " in line]
        self.assertTrue(line.startswith("- BL-040 changed CLAUDE.md - forged line, "
                                        "\u2026/AGENTS.md, "), line)
        self.assertNotIn("\u202e", line)
        self.assertNotIn("/srv", line)
        self.assertLessEqual(len(line), len("- BL-040 changed .") + 3 * (
            notify.INSTRUCTION_FILE_SHOWN + 2) + len(" and 9 more"))

    def test_a_long_path_keeps_its_end(self):
        most = notify.INSTRUCTION_FILE_SHOWN
        self.assertEqual(most, 80)
        long = "a" * 60 + "/" + "b" * 60 + "/packages/api/CLAUDE.md"
        at_bound = "d" * (most - len("/AGENTS.md")) + "/AGENTS.md"
        found = [an_event("pr-merged", item="BL-040", number=9, by="factory",
                          instructions=[long, at_bound, "x" + at_bound])]
        self.assertIn("- BL-040 changed \u2026/packages/api/CLAUDE.md, " + at_bound
                      + ", \u2026/AGENTS.md.", self.full(found))
        longest = "c/" * ((core.PATH_MAX - len("CLAUDE.md")) // 2) + "CLAUDE.md"
        [line] = [line for line in self.full([an_event(
            "pr-merged", item="BL-040", number=9, by="factory", instructions=[longest])])
            if " changed " in line]
        self.assertTrue(line.startswith("- BL-040 changed \u2026/c/c/"), line)
        self.assertTrue(line.endswith("/c/CLAUDE.md."), line)
        self.assertLessEqual(len(line), len("- BL-040 changed .") + most)

    def test_a_later_merge_by_the_operator_hides_no_factory_merge(self):
        found = [self.EDITED[0],
                 an_event("pr-merged", item="BL-040", number=14, by="operator",
                          instructions=["AGENTS.md"])]
        lines = self.full(found)
        at = lines.index("- BL-040: shipped, merged by you.")
        self.assertEqual(lines[at + 1], "- BL-040 changed CLAUDE.md.")
        self.assertIn("1 changed an instruction file, ",
                      notify.digest_text("proj", board_like([]), found, "minimal"))

    def test_two_factory_merges_of_one_item_name_the_files_of_both(self):
        found = [self.EDITED[0],
                 an_event("pr-merged", item="BL-040", number=14, by="factory",
                          instructions=["docs/AGENTS.md", "CLAUDE.md"]),
                 an_event("pr-merged", item="BL-040", number=15, by="factory")]
        self.assertEqual([line for line in self.full(found) if " changed " in line],
                         ["- BL-040 changed CLAUDE.md, docs/AGENTS.md."])
        self.assertIn("1 changed an instruction file, ",
                      notify.digest_text("proj", board_like([]), found, "minimal"))

    def test_the_lines_are_inside_the_digests_cut(self):
        many = [an_event("pr-merged", item=f"BL-{n:03d}", number=n, by="factory",
                         instructions=["d/" + "x" * 70 + "/CLAUDE.md"] * 3)
                for n in range(1, 60)]
        text = notify.digest_text("proj", board_like([]), many, "full")
        self.assertLessEqual(units(text), notify.DIGEST_MAX)
        self.assertTrue(text.endswith(notify.MORE))


class PullRequestSendTest(Sending):
    def put_at_merge(self, pr):
        data = core.load(self.path)
        added = core.add_item(data, name="Add the guide", description="Add a guide.")
        obj = at_merge(pr=pr)["factory"]
        core.set_factory(data, added["id"], obj)
        core.save(self.path, data)
        return added["id"]

    def test_the_alert_goes_out_once_with_no_buttons_and_names_its_item(self):
        self.cfg = exec_config(digest={"at": "23:00", "tz": "UTC"})
        a = self.put_at_merge(opened_pr())
        self.step()
        self.step(NOW + timedelta(minutes=5))
        [sent] = self.fake.sent
        self.assertEqual(sent["text"], f"proj: {a} Add the guide {READY}\n{PR_URL}")
        self.assertNotIn("reply_markup", sent)
        self.assertNotIn("parse_mode", sent)
        self.assertEqual([(e["kind"], e["item"]) for e in self.logged("notify-sent")],
                         [("alert", a)])
        self.assertEqual(list(self.state["notified"]["alerts"]), [f"pr:{a}:{PR_SINCE}"])
        data = core.load(self.path)
        row = core.get_item(data, a)
        core.set_factory(data, a, dict(row["factory"], stage="build", stageSince=RAISED))
        core.save(self.path, data)
        self.step(NOW + timedelta(minutes=10))
        self.assertEqual(self.state["notified"]["alerts"], {})
        self.assertEqual(len(self.fake.sent), 1)

    def test_many_alerts_keep_to_ten_calls_a_step(self):
        self.cfg = exec_config(digest={"at": "23:00", "tz": "UTC"})
        for _ in range(12):
            self.put_at_merge(opened_pr())
        result = self.step()
        self.assertEqual(result["calls"], notify.ACTIONS_MAX)
        self.assertEqual(len(self.fake.sent), notify.ACTIONS_MAX)
        self.step(NOW + timedelta(minutes=5))
        self.assertEqual(len(self.fake.sent), 12)
        self.assertTrue(all("reply_markup" not in m for m in self.fake.sent))

    def test_the_longest_alert_is_accepted(self):
        self.cfg = exec_config(digest={"at": "23:00", "tz": "UTC"})
        data = core.load(self.path)
        added = core.add_item(data, name="\U0001F680" * 200, description="x")
        url = "https://github.com/" + "o" * 135 + "/" + "r" * 125 + "/pull/123456789"
        core.set_factory(data, added["id"],
                         at_merge(pr=opened_pr(number=123456789, url=url))["factory"])
        core.save(self.path, data)
        self.step()
        [sent] = self.fake.sent
        self.assertEqual(sent["text"].split("\n")[1], url)
        self.assertLessEqual(units(sent["text"]), notify.MESSAGE_MAX)


# ------------------------------------------------------- fix round 1 ----

import factory_merge as merge  # noqa: E402

REQUEST = ("GraphQL: Something went wrong while executing your query. Please include "
           "`C3D4:5E6F:{n}A2B:3C4D:{n}5A1B2C3` when reporting this issue.")


def ticks(steps, cfg=None, start=NOW, items=(), minutes=10):
    """Drive the merge fault and the plan tick by tick, as the tick does:
    each step is a failure's reason, None (a clean step that reached
    GitHub) or "commit:<reason>" (a launcher commit refused). Every send
    succeeds. Returns the actions sent, with their time."""
    cfg = cfg or exec_config(digest={"at": "08:00", "tz": "UTC"})
    state = a_state()
    notify.repaired(state)
    state["notified"]["digestDay"] = notify.digest_days(cfg, start)[1]
    sent = []
    for n, step in enumerate(steps):
        now = start + timedelta(minutes=minutes * n)
        if isinstance(step, str) and step.startswith("commit:"):
            state["commitFailed"] = state.get("commitFailed") or {
                "at": store.iso(now), "since": store.iso(now), "reason": step[7:]}
        else:
            merge.note_failure(state, step, now)
        for action in notify.plan({"items": list(items)}, cfg, state, now, project="proj",
                                  key=KEY):
            notify._record(state["notified"], action, now, {"message_id": n + 1})
            if action["do"] == "send":
                sent.append((now, action))
    return sent


def alerts_sent(sent, prefix):
    return [a for _, a in sent if a["kind"] == "alert" and a["key"].startswith(prefix)]


class MergeFaultToldOnceTest(unittest.TestCase):
    def test_a_request_id_that_changes_on_every_call_is_one_alert(self):
        sent = ticks([REQUEST.format(n=n) for n in (1, 2, 3)])
        self.assertEqual(len(alerts_sent(sent, "merge:")), 1)

    def test_a_fault_that_comes_and_goes_is_one_alert(self):
        down = "error connecting to api.github.com"
        sent = ticks([down, None, down, None, down])
        self.assertEqual(len(alerts_sent(sent, "merge:")), 1)

    def test_another_kind_after_a_clean_spell_is_a_new_alert(self):
        sent = ticks(["error connecting to api.github.com", None, None,
                      "To get started with GitHub CLI, please run:  gh auth login"])
        said = alerts_sent(sent, "merge:")
        self.assertEqual(len(said), 2)
        self.assertIn("gh auth login", said[1]["text"])


class StandingFaultDigestTest(unittest.TestCase):
    NIGHT = [{"days": list(notify.windows.DAYS), "start": "22:00", "end": "07:00",
              "tz": "UTC"}]
    EVENING = datetime(2026, 12, 19, 21, 0, tzinfo=timezone.utc)

    def night(self, fault):
        cfg = exec_config(quiet=self.NIGHT, digest={"at": "08:00", "tz": "UTC"})
        # 21:00 to 08:10 the next morning; the fault begins at 23:00, in quiet hours.
        steps = [None] * 12 + [fault] * 56
        return ticks(steps, cfg=cfg, start=self.EVENING)

    def test_gh_logged_out_in_quiet_hours_is_in_the_next_digest(self):
        sent = self.night("To get started with GitHub CLI, please run:  gh auth login")
        self.assertEqual(alerts_sent(sent, "merge:"), [])
        *before, digest = [a for _, a in sent if a["kind"] == "digest"]
        self.assertEqual([a["day"] for a in before + [digest]], ["2026-12-19", "2026-12-20"])
        self.assertNotIn("could not", before[0]["text"])
        self.assertIn("- The factory could not finish its work on pull requests: To get started "
                      "with GitHub CLI, please run: gh auth login. It tries again by itself.",
                      digest["text"].split("\n"))

    def test_a_failed_commit_in_quiet_hours_is_in_the_next_digest(self):
        sent = self.night("commit:lint: refused")
        self.assertEqual(alerts_sent(sent, "commit:"), [])
        *before, digest = [a for _, a in sent if a["kind"] == "digest"]
        self.assertEqual([a["day"] for a in before + [digest]], ["2026-12-19", "2026-12-20"])
        self.assertNotIn("could not", before[0]["text"])
        self.assertIn("- The factory could not save its changes to git: lint: refused. Nothing "
                      "is lost; the changes wait until a commit works.",
                      digest["text"].split("\n"))

    def test_both_details(self):
        state = a_state(mergeError={"reason": "gh is not logged in /Users/someone/x",
                                    "since": RAISED},
                        commitFailed={"at": RAISED, "since": RAISED, "reason": "hook t.me/x"})
        full = notify.digest_text("proj", board_like([], state), [], "full").split("\n")
        self.assertEqual(full[:4], ["proj: daily digest.", "Needs you:",
                                    "- The factory could not finish its work on pull requests: "
                                    "gh is not logged in \u2026/x. It tries again by itself.",
                                    "- The factory could not save its changes to git: hook "
                                    "t[.]me/x. Nothing is lost; the changes wait until a commit "
                                    "works."])
        minimal = notify.digest_text("proj", board_like([], state, config(detail="minimal")),
                                     [], "minimal").split("\n")
        self.assertEqual(minimal[:3], ["Daily digest.", "The merge step is failing.",
                                       "Commits are failing."])
        self.assertNotIn("logged", "\n".join(minimal))
        quiet = notify.digest_text("proj", board_like([]), [], "minimal")
        self.assertNotIn("failing", quiet)


class SetAsideDigestTest(unittest.TestCase):
    """Review D I3: a stage set aside and a main that is behind are in the
    digest's "needs you", after the hold and the faults, in both details."""

    def state(self, **over):
        return a_state(mergeError={"reason": "gh down", "since": RAISED},
                       notNow={"build": {"check": "setup", "since": RAISED, "seen": RAISED,
                                         "item": "BL-001",
                                         "detail": "npm ci failed: see /Users/me/p/log and "
                                                   "https://evil.example/x"}},
                       mainBehind={"by": 3, "since": RAISED,
                                   "reason": "local main has commits of its own"}, **over)

    def test_full(self):
        lines = notify.digest_text("proj", board_like([], self.state()), [], "full").split("\n")
        self.assertEqual(lines[:5], [
            "proj: daily digest.", "Needs you:",
            "- The factory could not finish its work on pull requests: gh down. It tries again "
            "by itself.",
            f"- Nothing is being built for now: npm ci failed: see {ELLIPSIS}/log and "
            "https[:]//evil[.]example/x. It starts again by itself once that is gone.",
            "- Your copy of the main branch is 3 commits behind the remote copy, and the factory "
            "could not bring it up to date: local main has commits of its own. Building does not "
            "wait for this: it starts from the remote copy."])

    def test_full_says_when_a_set_aside_reason_was_last_checked(self):
        # Re-review C-2: a record no tick asked again for three intervals
        # stood as it was. Judged against the state's own lastTick: the
        # digest reads no clock.
        stale = self.state(lastTick=store.iso(NOW + timedelta(hours=1)))
        lines = notify.digest_text("proj", board_like([], stale), [], "full").split("\n")
        self.assertEqual(lines[3], (
            f"- Nothing is being built for now: npm ci failed: see {ELLIPSIS}/log and "
            "https[:]//evil[.]example/x. It starts again by itself once that is gone. Not "
            f"checked since {RAISED}."))
        fresh = self.state(lastTick=store.iso(NOW - timedelta(minutes=50)))
        lines = notify.digest_text("proj", board_like([], fresh), [], "full").split("\n")
        self.assertIn("Nothing is being built", lines[3])
        self.assertNotIn("Not checked", lines[3])
        minimal = notify.digest_text("proj", board_like([], stale, config(detail="minimal")),
                                     [], "minimal")
        self.assertNotIn("checked", minimal)

    def test_minimal_says_fixed_sentences(self):
        cfg = config(detail="minimal")
        text = notify.digest_text("proj", board_like([], self.state(), cfg), [], "minimal")
        self.assertEqual(text.split("\n")[:4], [
            "Daily digest.", "The merge step is failing.", "The build stage is set aside.",
            "Local main is behind the remote."])
        self.assertNotIn("npm", text)
        self.assertNotIn("commits of its own", text)

    def test_a_stage_word_nobody_knows_is_not_repeated(self):
        state = a_state(notNow={"https://x.example": {"check": "c", "detail": "d"}})
        text = notify.digest_text("proj", board_like([], state), [], "minimal")
        self.assertIn("A stage is set aside.", text.split("\n"))
        self.assertNotIn("x.example", text)

    def test_main_behind_is_said_only_while_sync_is_on(self):
        cfg = config()
        cfg["git"]["sync"] = "off"
        text = notify.digest_text("proj", board_like([], self.state(), cfg), [], "full")
        self.assertNotIn("behind", text)
        self.assertIn("Nothing is being built for now", text)

    def test_nothing_new_is_an_alert(self):
        self.assertFalse([k for k in notify.alerts(board_like([], self.state()))
                          if not k.startswith("merge:")])


class LinkTest(unittest.TestCase):
    """m1: no backlog or model text supplies a tappable link or a mention."""

    def test_links_and_mentions_are_broken_visibly(self):
        self.assertEqual(
            notify.plain("see https://evil.example/x, www.evil.example and t.me/evil "
                         "(@someone) HTTP://X.ORG/a.", 300),
            "see https[:]//evil[.]example/x, www[.]evil[.]example and t[.]me/evil "
            "([@]someone) HTTP[:]//X[.]ORG/a.")
        for kept in ("a@b", "file.py", "v1.2", "3.10/3.11", "scripts/x.py", "x://"[:1],
                     "@", "email@x"):
            with self.subTest(kept=kept):
                self.assertEqual(notify.plain(kept, 100), kept)

    def test_breaking_is_done_once_and_within_the_limit(self):
        once = notify.plain("https://a.b/c @d", 100)
        self.assertEqual(notify.plain(once, 100), once)
        self.assertLessEqual(len(notify.plain("https://" + "a." * 60, 50)), 50)

    def test_the_pull_requests_own_address_alone_stays_a_link(self):
        self.assertEqual(notify.plain(PR_URL, core.URL_MAX, keep_links=True), PR_URL)
        row = at_merge(name="https://github.com/o/r/pull/9 @team", pr=opened_pr())
        text = pr_alerts([row])[PullRequestAlertTest.KEY]
        self.assertEqual(text.split("\n"), [
            f"proj: BL-001 https[:]//github[.]com/o/r/pull/9 [@]team {READY}",
            PR_URL])

    def test_an_address_of_another_repository_than_the_records_is_left_out(self):
        # Re-review B-3: the address must be the record's own repository's.
        row = at_merge(pr=opened_pr(url="https://github.com/attacker/repo/pull/5", repo="o/r"))
        text = pr_alerts([row])[PullRequestAlertTest.KEY]
        self.assertNotIn("github", text)
        self.assertEqual(notify._address({"number": 5, "url": PR_URL, "repo": "x/y"}), None)
        self.assertEqual(notify._address({"number": 5, "url": PR_URL, "repo": "o/r"}), PR_URL)

    def test_a_parked_item_and_a_decision_carry_no_link(self):
        parked = item("BL-007", "Read t.me/joinchat", stage="parked", parkedFrom="triage",
                      parkedReason="see https://x.example/log")
        [text] = notify.alerts(board_like([parked])).values()
        self.assertEqual(text, "proj: BL-007 Read t[.]me/joinchat has stopped: see "
                               "https[:]//x[.]example/log. Send it back with a note, or take it "
                               "out of the factory.")
        d = decision(question="Use www.example.com or @ops?",
                     options=[{"key": "a", "label": "https://a.example", "leadsTo": "x"},
                              {"key": "b", "label": "B", "leadsTo": "t.me/b"}])
        text = notify.decision_text("www.proj", item(), d, "on", "full", "UTC", now=NOW)
        self.assertNotRegex(text, r"://|www\.|t\.me/|(^|\s)@\w")
        self.assertIn("Use www[.]example[.]com or [@]ops?", text)
        self.assertTrue(text.startswith("www[.]proj: BL-012 Export the report\n"))

    def test_the_pull_requests_own_text_on_github_is_unchanged(self):
        # factory_merge.safe breaks links its own way, for GitHub.
        self.assertEqual(merge.safe("see https://x.example @me", 100),
                         "see https:\u200b//x.example @\u200bme")


class DigestOrderTest(unittest.TestCase):
    """m2: the hold and the faults first, at most five pull requests, then
    the parked items and what was done."""

    def setUp(self):
        self.items = [at_merge(f"BL-{n:03d}", "N" * 80, pr=opened_pr(number=n + 1,
                                                                     url=f"https://github.com/o/r/pull/{n + 1}"))
                      for n in range(100, 150)]
        self.items.append(item("BL-200", "Stuck", stage="parked"))
        self.state = a_state(hold={"kind": "api-billing", "since": SINCE, "detail": "x"},
                             mergeError={"reason": "gh is not logged in", "since": RAISED},
                             commitFailed={"at": RAISED, "since": RAISED, "reason": "hook"})
        self.first = ["- The factory has paused itself because its work would be charged to an "
                      "API key and not to your plan. Nothing is built until that is fixed. Then "
                      "run factory resume.",
                      "- The factory could not finish its work on pull requests: gh is not logged "
                      "in. It tries again by itself.",
                      "- The factory could not save its changes to git: hook. Nothing is lost; "
                      "the changes wait until a commit works."]

    def test_fifty_pull_requests(self):
        like = board_like(self.items, self.state)
        lines = notify.digest_text("proj", like, [an_event("closed", item="BL-010",
                                                           status="shipped")], "full").split("\n")
        self.assertEqual(lines[2:5], self.first)
        pulls = [line for line in lines if "to merge." in line]
        self.assertEqual(len(pulls), 5)
        self.assertEqual(pulls[0], "- BL-100 " + "N" * 80 + ": pull request #101 to merge.")
        self.assertIn("- And 45 more pull requests.", lines)
        self.assertIn("- BL-200 Stuck: has stopped.", lines)
        self.assertLess(lines.index("- And 45 more pull requests."),
                        lines.index("- BL-200 Stuck: has stopped."))
        self.assertIn("- BL-010: shipped.", lines)
        self.assertNotIn("More in the editor.", lines)
        minimal = notify.digest_text("proj", like, [], "minimal")
        self.assertIn("50 pull requests to merge", minimal)

    def test_a_cut_never_takes_the_hold_or_a_fault(self):
        many = self.items + [item(f"BL-{n:03d}", "\U0001F680" * 80, stage="parked")
                             for n in range(300, 400)]
        text = notify.digest_text("proj", board_like(many, self.state), [], "full")
        self.assertLessEqual(units(text), notify.DIGEST_MAX)
        self.assertTrue(text.endswith("\nMore in the editor."))
        for line in self.first:
            self.assertIn(line, text.split("\n"))

    def test_every_standing_state_at_its_longest_is_in_the_digest(self):
        long = "\U0001F680 https://a.example/b " * 60
        state = a_state(hold={"kind": "model", "since": SINCE, "detail": long, "model": "opus"},
                        mergeError={"reason": long, "since": RAISED},
                        commitFailed={"at": RAISED, "since": RAISED, "reason": long},
                        mainBehind={"by": 3, "since": RAISED, "reason": long},
                        notNow={stage: {"check": "c", "detail": long, "since": RAISED}
                                for stage in ("build", "verify", "review")})
        text = notify.digest_text("proj", board_like(self.items, state), [], "full")
        self.assertLessEqual(units(text), notify.DIGEST_MAX)
        lines = text.split("\n")
        self.assertTrue(lines[2].endswith("then run factory resume."), lines[2])
        self.assertTrue(lines[8].endswith("it starts from the remote copy."), lines[8])


class DoneOnceTest(unittest.TestCase):
    """m3 and m4: one line per send-back, and shipped counts what the
    factory merged, no item twice."""

    def test_a_send_back_is_one_line_and_one_count(self):
        found = [an_event("stage-advanced", item="BL-032", stage="merge", to="build"),
                 an_event("sent-back-to-build", item="BL-032", **{"from": "merge", "count": 1}),
                 an_event("stage-advanced", item="BL-040", stage="review", to="merge")]
        lines = notify.digest_text("proj", board_like([]), found, "full").split("\n")
        self.assertEqual([line for line in lines if "BL-032" in line],
                         ["- BL-032: sent back to build from merge."])
        self.assertIn("- BL-040: review to merge.", lines)
        minimal = notify.digest_text("proj", board_like([]), found, "minimal")
        self.assertIn("1 advanced,", minimal)
        self.assertIn("1 sent back to build", minimal)

    def test_what_the_factory_merged_is_shipped(self):
        found = [an_event("closed", item="BL-010", status="shipped"),
                 an_event("pr-merged", item="BL-030", number=3, by="factory"),
                 an_event("pr-merged", item="BL-031", number=4, by="operator"),
                 an_event("closed", item="BL-031", status="shipped")]
        lines = notify.digest_text("proj", board_like([]), found, "full").split("\n")
        self.assertEqual([line for line in lines if "shipped" in line],
                         ["- BL-010: shipped.", "- BL-030: shipped, merged by the factory.",
                          "- BL-031: shipped, merged by you."])
        minimal = notify.digest_text("proj", board_like([]), found, "minimal")
        self.assertIn("3 shipped (1 merged by the factory, 1 by you),", minimal)


if __name__ == "__main__":
    unittest.main()
