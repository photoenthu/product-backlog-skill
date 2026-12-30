# tests/new_product_backlog_factory_deploy_test.py
"""Merging waits for the deploys that a push to main starts on GitHub
(factory_deploy.py): what the runs mean, what is kept, what is told, and the
operator's word to go on. No GitHub, no network. The merge step's own part is
in new_product_backlog_factory_merge_test.py."""
import copy
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

os.environ["BACKLOG_FACTORY_NO_REAL_RUNS"] = "1"        # before the factory is imported

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import core  # noqa: E402
import factory_deploy as deploy  # noqa: E402
import factory_events as events  # noqa: E402
import factory_store as store  # noqa: E402
import support  # noqa: E402

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)
SHA, OTHER = "a" * 40, "b" * 40


def config(up_to="medium", merge="on", wait=30):
    cfg = copy.deepcopy(store.DEFAULT_CONFIG)
    cfg["merge"].update(upTo=up_to, deployWaitMinutes=wait)
    cfg["stages"]["build"]["mode"] = "on"
    cfg["stages"]["merge"]["mode"] = merge
    return cfg


def run(n, conclusion="success", status="completed", workflow=1, name="Deploy", sha=OTHER, ago=60):
    """One run as gh prints it, started `ago` minutes before NOW."""
    return {"databaseId": n, "workflowDatabaseId": workflow, "workflowName": name,
            "status": status, "conclusion": conclusion, "headSha": sha,
            "createdAt": store.iso(NOW - timedelta(minutes=ago))}


def running(n, **more):
    return run(n, conclusion="", status="in_progress", **more)


def state_of(*found, state=None, cfg=None):
    return deploy.judge(deploy.cleaned(list(found)), deploy.record(state or {}),
                        cfg or config(), NOW)


@support.builds_here
class AskedTest(unittest.TestCase):
    def test_only_a_project_that_merges_by_risk_waits(self):
        for up_to, mode, expected in (("kinds", "on", False), ("low", "on", True),
                                      ("high", "on", True), ("medium", "report", False),
                                      ("medium", "off", False)):
            self.assertIs(deploy.asked(config(up_to, mode)), expected, (up_to, mode))


class CleanedTest(unittest.TestCase):
    def test_what_cannot_be_read_is_none(self):
        for found in (None, {}, "x", [1], [{}], [dict(run(1), createdAt="soon")],
                      [dict(run(1), databaseId="1")]):
            self.assertIsNone(deploy.cleaned(found), found)
        self.assertEqual(deploy.cleaned([]), [])

    def test_newest_first_with_a_plain_name(self):
        found = deploy.cleaned([run(1, ago=9), run(3, ago=1, name="a\nb"), run(2, ago=5, name=None)])
        self.assertEqual([r["id"] for r in found], [3, 2, 1])
        self.assertNotIn("\n", found[0]["workflow"])
        self.assertEqual(found[1]["workflow"], "a workflow")


class JudgeTest(unittest.TestCase):
    def test_every_conclusion(self):
        for conclusion, expected in (("success", "fine"), ("neutral", "fine"), ("skipped", "fine"),
                                     ("failure", "failed"), ("timed_out", "failed"),
                                     ("startup_failure", "failed"), ("cancelled", "fine"),
                                     ("stale", "fine"), ("action_required", "overdue"),
                                     ("something new", "overdue"), (None, "overdue")):
            self.assertEqual(state_of(run(1, conclusion))["state"], expected, conclusion)

    def test_no_run_at_all_is_fine(self):
        self.assertEqual(state_of()["state"], "fine")

    def test_a_run_that_goes_on_is_waited_for_then_overdue(self):
        self.assertEqual(state_of(running(1, ago=29))["state"], "waiting")
        self.assertEqual(state_of(running(1, ago=30))["state"], "overdue")
        self.assertEqual(state_of(running(1, ago=30), cfg=config(wait=60))["state"], "waiting")

    def test_the_newest_run_of_each_workflow_counts(self):
        later = state_of(run(1, "failure", ago=50), run(2, ago=10))
        self.assertEqual(later["state"], "fine")
        other = state_of(run(1, "failure", ago=50, name="Functions"), run(2, ago=10, workflow=2))
        self.assertEqual((other["state"], other["runs"], other["workflow"]),
                         ("failed", [1], "Functions"))

    def test_a_cancelled_run_says_nothing(self):
        self.assertEqual(state_of(run(1, "failure", ago=50), run(2, "cancelled", ago=10))["state"],
                         "failed")

    def test_a_failure_comes_before_a_run_that_goes_on(self):
        self.assertEqual(state_of(run(1, "failure"), running(2, workflow=2, ago=1))["state"],
                         "failed")

    def test_a_merge_waits_a_few_minutes_for_its_first_run(self):
        for ago, expected in ((1, "waiting"), (4, "waiting"), (5, "fine")):
            state = {}
            deploy.landed(state, "BL-001", 5, SHA, NOW - timedelta(minutes=ago))
            self.assertEqual(state_of(run(1), state=state)["state"], expected, ago)
        deploy.landed(state, "BL-001", 5, SHA, NOW)
        self.assertEqual(state_of(run(2, sha=SHA, ago=0), state=state)["state"], "fine")

    def test_a_run_passed_over_is_fine_and_the_next_failure_is_not(self):
        state = {"deploy": {"ignored": [1]}}
        self.assertEqual(state_of(run(1, "failure"), state=state)["state"], "fine")
        self.assertEqual(state_of(run(1, "failure"), run(2, "failure", ago=1),
                                  state=state)["runs"], [2])


@support.builds_here
class AfterTest(unittest.TestCase):
    def setUp(self):
        self.state = {}

    def after(self, *found, now=NOW):
        return deploy.after(self.state, deploy.cleaned(list(found)), config(), "o/r", now)

    def test_a_merge_that_goes_live_is_told_once(self):
        deploy.merged(self.state, "BL-001", 5, NOW)
        self.assertTrue(deploy.active(self.state))
        self.assertEqual(self.after(run(1)), [])                # its commit is not known yet
        self.assertEqual(self.state["deploy"]["state"], "waiting")
        deploy.landed(self.state, "BL-001", 5, SHA, NOW)
        self.assertEqual(self.after(running(2, sha=SHA, ago=1), run(1)), [])
        self.assertEqual(self.after(run(2, sha=SHA, ago=1), run(1)),
                         [["deployed", {"item": "BL-001", "number": 5}]])
        self.assertFalse(deploy.active(self.state))
        self.assertEqual(self.after(run(2, sha=SHA, ago=1), run(1)), [])

    def test_a_merge_that_started_nothing_is_forgotten_in_silence(self):
        deploy.landed(self.state, "BL-001", 5, SHA, NOW - timedelta(minutes=61))
        self.assertEqual(self.after(run(1)), [])
        self.assertFalse(deploy.active(self.state))

    def test_a_failure_is_told_once_and_ends_with_a_later_success(self):
        deploy.landed(self.state, "BL-001", 5, SHA, NOW)
        failed = run(2, "failure", sha=SHA, ago=1)
        self.assertEqual(self.after(failed), [["deploy-failed", {
            "workflow": "Deploy", "run": 2, "item": "BL-001", "number": 5}]])
        self.assertEqual(self.after(failed), [])
        self.assertTrue(deploy.active(self.state))
        self.assertEqual(deploy.shown(self.state, config()), {
            "state": "failed", "since": store.iso(NOW), "workflow": "Deploy", "item": "BL-001",
            "number": 5, "run": 2, "url": "https://github.com/o/r/actions/runs/2",
            "canGoOn": True, "goingOn": False})
        self.assertEqual(self.after(failed, run(3, ago=0)), [])
        self.assertFalse(deploy.active(self.state))
        self.assertIsNone(deploy.shown(self.state, config()))

    def test_somebody_elses_failure_names_no_item(self):
        deploy.landed(self.state, "BL-001", 5, SHA, NOW)
        self.assertEqual(self.after(run(2, "failure", ago=1)),
                         [["deploy-failed", {"workflow": "Deploy", "run": 2}]])

    def test_an_endless_run_is_told_and_may_still_go_live(self):
        deploy.landed(self.state, "BL-001", 5, SHA, NOW - timedelta(minutes=40))
        self.assertEqual([e[0] for e in self.after(running(2, sha=SHA, ago=40))],
                         ["deploy-overdue"])
        self.assertEqual([e[0] for e in self.after(run(2, sha=SHA, ago=40))], ["deployed"])

    def word(self, *found):
        """The operator goes on from what `found` meant."""
        self.after(*found)
        self.assertIsNotNone(deploy._pass(self.state, self.state["deploy"]["runs"], NOW))

    def test_an_endless_run_passed_over_can_still_fail(self):
        self.word(running(2, ago=90))
        self.assertEqual(self.after(running(2, ago=90)), [])
        self.assertEqual(self.state["deploy"]["state"], "fine")
        self.assertTrue(deploy.active(self.state))              # so it is looked at to its end
        self.assertEqual([e[0] for e in self.after(run(2, "failure", ago=90))], ["deploy-failed"])

    def test_an_endless_run_passed_over_that_ends_well_is_forgotten(self):
        self.word(running(2, ago=90))
        self.assertEqual(self.after(run(2, ago=90)), [])
        self.assertFalse(deploy.active(self.state))

    def test_a_failed_run_passed_over_that_fails_again_is_news(self):
        self.word(run(2, "failure"))
        again = dict(running(2, ago=60), startedAt=store.iso(NOW - timedelta(minutes=1)))
        self.after(again)
        self.assertEqual(self.state["deploy"]["state"], "waiting")
        self.assertEqual([e[0] for e in self.after(run(2, "failure"))], ["deploy-failed"])

    def test_a_run_started_again_is_as_old_as_its_new_start(self):
        old = running(2, ago=600)
        self.assertEqual(state_of(old)["state"], "overdue")
        self.assertEqual(state_of(dict(old, startedAt=store.iso(NOW - timedelta(minutes=1))))["state"],
                         "waiting")

    def test_a_failure_is_not_forgotten_when_its_run_is_not_read_any_more(self):
        self.after(run(2, "failure", name="Functions"))
        for found in ([], [run(3, workflow=2, ago=1)]):
            self.assertEqual(self.after(*found), [])
            self.assertEqual((self.state["deploy"]["state"], self.state["deploy"]["workflow"]),
                             ("failed", "Functions"))
        self.state = json.loads(json.dumps(self.state))
        self.after(run(4, ago=0))
        self.assertEqual((self.state["deploy"]["state"], self.state["deploy"]["failing"]),
                         ("fine", []))

    def test_a_failure_not_read_any_more_can_be_passed_over(self):
        self.word(run(2, "failure"))
        self.after(run(3, workflow=2, ago=1))
        self.assertEqual(self.state["deploy"]["state"], "fine")

    def test_an_empty_answer_forgets_no_word(self):
        self.word(run(2, "failure"))
        self.after()
        self.after(run(2, "failure"))
        self.assertEqual(self.state["deploy"]["state"], "fine")

    def test_a_run_that_appears_late_is_told_as_this_merges(self):
        deploy.landed(self.state, "BL-001", 5, SHA, NOW - timedelta(minutes=20))
        self.after(run(1))
        self.assertEqual((self.state["deploy"]["state"], deploy.active(self.state)), ("fine", True))
        self.assertEqual(self.after(run(1), run(2, "failure", sha=SHA, ago=0)), [["deploy-failed", {
            "workflow": "Deploy", "run": 2, "item": "BL-001", "number": 5}]])

    def test_no_deploy_is_shown_while_none_has_started(self):
        deploy.merged(self.state, "BL-001", 5, NOW)
        self.after(run(1))
        self.assertEqual(self.state["deploy"]["state"], "waiting")
        self.assertIsNone(deploy.shown(self.state, config()))

    def test_a_merge_never_seen_is_watched_for_a_day(self):
        deploy.merged(self.state, "BL-001", 5, NOW - timedelta(hours=23))
        self.after(run(1))
        self.assertTrue(deploy.active(self.state))
        self.after(run(1), now=NOW + timedelta(hours=2))
        self.assertFalse(deploy.active(self.state))

    def test_a_refused_merge_is_not_watched(self):
        deploy.merged(self.state, "BL-001", 5, NOW)
        deploy.dropped(self.state, "BL-002")
        self.assertTrue(deploy.active(self.state))
        deploy.dropped(self.state, "BL-001")
        self.assertFalse(deploy.active(self.state))

    def test_a_damaged_record_is_no_trouble(self):
        for bad in (5, "x", [], {"watch": 5, "runs": "x", "ignored": {}, "state": []},
                    {"watch": {"item": "BL-001", "at": "soon"}, "repo": "../x", "number": True},
                    {"failing": [5, {"id": "x"}, {"id": 1, "key": []}], "waived": "x"}):
            state = {"deploy": bad}
            self.assertFalse(deploy.active(state))
            self.assertEqual(deploy.after(state, [], config(), "o/r", NOW), [])


@support.builds_here
class GoOnTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = mock.patch.dict(os.environ, {
            "BACKLOG_FACTORY_MACHINE_DIR": os.path.join(folder.name, "machine")})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.path = Path(os.path.realpath(folder.name)) / "docs" / "backlog" / "product-backlog.json"
        self.path.parent.mkdir(parents=True)
        core.save(self.path, core.empty_backlog("p") if hasattr(core, "empty_backlog")
                  else {"schemaVersion": 1, "project": "p", "items": []})
        store.ensure_dir(self.path)

    def failing(self):
        state = store.load_state(self.path)
        deploy.after(state, deploy.cleaned([run(2, "failure")]), config(), "o/r", NOW)
        store.save_state(self.path, state)

    def test_nothing_to_go_on_from(self):
        with self.assertRaisesRegex(core.BacklogError, deploy.NOTHING):
            deploy.go_on(self.path, by="cli", now=NOW)

    def test_only_that_run_is_passed_over(self):
        self.failing()
        self.assertEqual(deploy.go_on(self.path, by="cli", now=NOW),
                         {"state": "failed", "workflow": "Deploy", "item": None, "later": False})
        state = store.load_state(self.path)
        self.assertFalse(deploy.active(state))
        self.assertEqual(events.recent(self.path, 1)[0]["type"], "deploy-passed-over")
        self.assertEqual(deploy.after(state, deploy.cleaned([run(2, "failure")]), config(),
                                      "o/r", NOW), [])
        self.assertEqual([e[0] for e in deploy.after(
            state, deploy.cleaned([run(2, "failure"), run(3, "failure", ago=1)]), config(),
            "o/r", NOW)], ["deploy-failed"])

    def test_the_word_waits_while_a_tick_has_the_lock(self):
        self.failing()
        with store.tick_lock(self.path) as held, mock.patch.object(deploy, "LOCK_TRIES", 1):
            self.assertTrue(held)
            self.assertTrue(deploy.go_on(self.path, by="cli", now=NOW)["later"])
        self.assertEqual(deploy.shown_state(self.path), "failed")
        state = store.load_state(self.path)
        said = deploy.shown(state, config(), self.path)
        self.assertEqual((said["goingOn"], said["canGoOn"]), (True, False))
        self.assertEqual(deploy.take_word(self.path, state, NOW), [["deploy-passed-over", {
            "state": "failed", "workflow": "Deploy", "item": None, "by": "cli"}]])
        self.assertFalse(deploy.active(state))
        self.assertFalse(deploy.word_path(self.path).exists())
        self.assertEqual(deploy.take_word(self.path, state, NOW), [])

    def test_a_word_that_comes_late_passes_no_other_run_over(self):
        self.failing()
        state = store.load_state(self.path)
        for text in ('{"runs": [9], "by": "cli"}', "x", '{"runs": 5}', "[]"):
            deploy.word_path(self.path).write_text(text)
            self.assertFalse(deploy.shown(state, config(), self.path)["goingOn"])
            self.assertEqual(deploy.take_word(self.path, state, NOW), [])
            self.assertEqual(state["deploy"]["state"], "failed")
            self.assertFalse(deploy.word_path(self.path).exists())

    def test_the_word_is_not_committed(self):
        self.assertIn(deploy.word_path(self.path).name, store.GITIGNORE.split("\n"))


if __name__ == "__main__":
    unittest.main()
