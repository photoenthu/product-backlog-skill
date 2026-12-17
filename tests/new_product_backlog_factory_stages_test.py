"""factory_stages and factory_jobs: the registries, mode gating, the shared
run settings, the day's record of each job and what a job's finish may
return. No run is started here."""
import copy
import os
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

# A test process can never start the real claude: see factory_runner.NO_REAL_RUNS_ENV.
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import factory  # noqa: E402
import factory_jobs as jobs  # noqa: E402
import factory_stages as stages  # noqa: E402
import factory_store as store  # noqa: E402

NOW = datetime(2026, 12, 14, 15, 0, 0, tzinfo=timezone.utc)


def config(**modes):
    cfg = copy.deepcopy(store.DEFAULT_CONFIG)
    for name, mode in modes.items():
        cfg["stages"][name]["mode"] = mode
    return cfg


class RegistryTest(unittest.TestCase):
    def test_the_registries_are_empty_and_factory_uses_them(self):
        self.assertEqual((stages.STAGES, stages.JOBS), ({}, {}))
        self.assertIs(factory.STAGES, stages.STAGES)
        self.assertIs(factory.stage_spec, stages.stage_spec)
        self.assertIs(factory.day_settled, jobs.day_settled)

    def test_a_stage_or_job_that_is_off_is_left_out(self):
        registry = {"prioritize": 1, "groom": 2, "triage": 3, "build": 4}
        self.assertEqual(stages.switched_on(config(), registry), {"build": 4})
        self.assertEqual(stages.switched_on(config(groom="report", triage="on"), registry),
                         {"groom": 2, "triage": 3, "build": 4})
        self.assertEqual(stages.switched_on({}, registry), registry)


class StageSpecTest(unittest.TestCase):
    def test_the_run_settings_come_from_the_stage_config(self):
        cfg = config()
        cfg["stages"]["groom"].update(model="sonnet", maxTurns=12, maxBudgetUsd=0.5,
                                      timeoutSeconds=300)
        spec = factory.stage_spec(cfg, "groom", "Read input.json", jsonSchema={"type": "object"})
        self.assertEqual(spec, {"prompt": "Read input.json", "model": "sonnet", "maxTurns": 12,
                                "maxBudgetUsd": 0.5, "timeoutSeconds": 300,
                                "jsonSchema": {"type": "object"},
                                "tools": "Read,Grep,Glob", "noSkills": True})
        self.assertIsNone(factory._bad_spec_key(spec))

    def test_the_defaults_make_a_good_spec_for_each_run_stage(self):
        for name in ("prioritize", "groom", "triage"):
            spec = stages.stage_spec(config(), name, "x")
            self.assertEqual(spec["model"], "opus")
            self.assertIsNone(factory._bad_spec_key(spec), name)

    def test_extra_may_not_widen_the_tools(self):
        for extra in ({"tools": "Read,Write"}, {"noSkills": False}):
            with self.assertRaises(ValueError):
                stages.stage_spec(config(), "groom", "x", **extra)


class DailyTest(unittest.TestCase):
    def test_the_record_is_made_for_the_day_and_replaced_on_the_next(self):
        state = {"daily": None}
        record = jobs.entry(state, "prioritize", NOW)
        self.assertEqual(state["daily"], {"day": "2026-12-14", "selected": False,
                                          "prioritize": {"outcome": None, "attempts": 0,
                                                         "error": None}})
        record["attempts"] = 1
        state["daily"]["selected"] = True
        jobs.today(state, NOW.replace(hour=23))
        self.assertTrue(state["daily"]["selected"])
        jobs.today(state, NOW.replace(day=15, hour=0))
        self.assertEqual(state["daily"], {"day": "2026-12-15", "selected": False})

    def test_a_damaged_record_starts_again(self):
        for bad in ("x", {"outcome": "won"}, {"outcome": None, "attempts": -1},
                    {"outcome": "ok", "attempts": True}):
            state = {"daily": {"day": "2026-12-14", "selected": False, "prioritize": bad}}
            self.assertEqual(jobs.entry(state, "prioritize", NOW),
                             {"outcome": None, "attempts": 0, "error": None})

    def test_failures_give_up_at_max_attempts(self):
        state, cfg = {}, config()
        self.assertIsNone(jobs.failed(cfg, state, "prioritize", "boom", NOW))
        self.assertEqual(jobs.failed(cfg, state, "prioritize", "x" * 600, NOW),
                         ("job-gave-up", {"job": "prioritize", "attempts": 2,
                                          "error": "x" * 500 + "..."}))
        self.assertEqual(state["daily"]["prioritize"]["outcome"], "gave-up")
        self.assertFalse(jobs.open_today(state, "prioritize", NOW))


class ReadFinishTest(unittest.TestCase):
    def test_a_good_answer(self):
        found, line, updates = jobs.read_finish({
            "events": [("priority-changed", {"item": "BL-001"})],
            "commit": "factory: prioritised 1 item(s)",
            "state": {"prioritizeHash": "h", "hold": None}})
        self.assertEqual(found, [("priority-changed", {"item": "BL-001"})])
        self.assertEqual(line, "factory: prioritised 1 item(s)")
        self.assertEqual(updates, {"prioritizeHash": "h"})
        self.assertEqual(jobs.read_finish({}), ([], None, {}))

    def test_bad_answers_are_refused(self):
        for answer in (None, [], {"events": {}}, {"events": [("x",)]},
                       {"events": [("x", {"now": 1})]}, {"events": [("x", {"y": {1}})]},
                       {"commit": ""}, {"commit": ["x"]}, {"state": "x"}, {"other": 1}):
            with self.subTest(answer=answer):
                with self.assertRaises(jobs.BadFinish):
                    jobs.read_finish(answer)


if __name__ == "__main__":
    unittest.main()
