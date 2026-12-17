"""factory_stages and factory_jobs: the registries, mode gating, the shared
run settings, the day's record of each job and what a job's finish may
return. No run is started here."""
import copy
import hashlib
import json
import os
import random
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

# A test process can never start the real claude: see factory_runner.NO_REAL_RUNS_ENV.
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import core  # noqa: E402
import factory  # noqa: E402
import factory_events as events  # noqa: E402
import factory_jobs as jobs  # noqa: E402
import factory_machine as machine  # noqa: E402
import factory_stages as stages  # noqa: E402
import factory_store as store  # noqa: E402
import prioritize  # noqa: E402

NOW = datetime(2026, 12, 14, 15, 0, 0, tzinfo=timezone.utc)


def config(**modes):
    cfg = copy.deepcopy(store.DEFAULT_CONFIG)
    for name, mode in modes.items():
        cfg["stages"][name]["mode"] = mode
    return cfg


class RegistryTest(unittest.TestCase):
    def test_the_prioritize_job_is_registered_and_factory_uses_the_registries(self):
        self.assertEqual(stages.STAGES, {})
        self.assertEqual(list(stages.JOBS), ["prioritize"])
        self.assertIs(factory.JOBS, stages.JOBS)
        self.assertIs(factory.STAGES, stages.STAGES)
        self.assertIs(factory.stage_spec, stages.stage_spec)
        self.assertIs(factory.day_settled, jobs.day_settled)

    def test_the_registered_job_is_off_until_the_config_switches_it_on(self):
        self.assertEqual(stages.switched_on(config(), stages.JOBS), {})
        self.assertTrue(jobs.day_settled(config(), {"daily": None}))
        self.assertEqual(list(stages.switched_on(config(prioritize="report"), stages.JOBS)),
                         ["prioritize"])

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


# ------------------------------------------------------- the prioritise job ----

GOALS = "1. Ship the launch.\n2. Keep the pilot customers.\n"
LEVEL = {"critical": 3, "high": 2, "medium": 1, "low": 0}


def good(structured):
    """What factory_runner.run returns for a run that worked."""
    return {"exitCode": 0, "timedOut": False, "durationMs": 5, "error": None, "stderr": "",
            "result": {"type": "result", "subtype": "success", "is_error": False,
                       "result": "done", "total_cost_usd": 0.01, "modelUsage": {}},
            "structured": structured,
            "meter": None, "firstMeter": None, "violation": None, "tooLarge": False}


def git(cwd, *args):
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    if r.returncode:
        raise AssertionError(f"git {' '.join(args)} failed: {r.stderr}")
    return r.stdout


def entry(item_id, g, u, lev, **extra):
    return dict({"id": item_id, "goalAlignment": g, "urgency": u, "leverage": lev,
                 "rationale": f"{item_id} serves goal 1."}, **extra)


class Backlog(unittest.TestCase):
    """A backlog with outcome goals, in a temporary folder."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name).resolve()
        self.path = self.root / "docs" / "backlog" / "product-backlog.json"
        core.init(self.path)
        prioritize.write_goals(self.path, GOALS)

    def tearDown(self):
        self._dir.cleanup()

    def add(self, name, priority="medium", status="new", deps=None, dnbb=None):
        data = core.load(self.path)
        item = core.add_item(data, name=name, priority=priority, status=status,
                             dependencies=deps or [], do_not_build_before=dnbb)
        core.save(self.path, data)
        return item["id"]

    def edit(self, item_id, **changes):
        data = core.load(self.path)
        core.edit_item(data, item_id, **changes)
        core.save(self.path, data)

    def data(self):
        return core.load(self.path)

    def priority(self, item_id):
        return core.get_item(self.data(), item_id)["priority"]


class InputHashTest(Backlog):
    def setUp(self):
        super().setUp()
        self.a = self.add("A", deps=[])
        self.b = self.add("B", deps=[self.a])
        self.closed = self.add("Old", status="shipped")

    def digest(self):
        return stages.input_hash(self.path, self.data())

    def test_it_changes_with_each_input_it_covers(self):
        changes = [
            lambda: prioritize.write_goals(self.path, GOALS + "3. More.\n"),
            lambda: prioritize.add_principle(self.path, "Internal work is never critical."),
            lambda: self.edit(self.a, name="A, renamed"),
            lambda: self.edit(self.a, description="Now with a description."),
            lambda: self.edit(self.a, priority="high"),
            lambda: self.edit(self.b, dependencies=[]),
            lambda: self.edit(self.b, do_not_build_before="2027-01-01"),
            lambda: self.edit(self.b, status="shipped"),
            lambda: self.add("C"),
        ]
        seen = {self.digest()}
        for change in changes:
            change()
            now = self.digest()
            self.assertNotIn(now, seen)
            seen.add(now)

    def test_it_does_not_change_with_what_it_does_not_cover(self):
        before = self.digest()
        data = self.data()
        core.set_factory(data, self.a, {"stage": "groom", "stageSince": "x", "attempts": {}})
        core.save(self.path, data)
        self.edit(self.a, notes="A note.", artifacts=[{"label": "spec", "url": "docs/x.md"}])
        self.edit(self.closed, name="Old, renamed")
        self.edit(self.b, status="pending")           # still open: status is not covered
        self.assertEqual(self.digest(), before)
        prioritize.save_proposal(self.path, {"changes": []})
        self.assertEqual(self.digest(), before)

    def test_it_is_a_sha256_hex_and_items_go_in_id_order(self):
        digest = self.digest()
        self.assertEqual(len(digest), 64)
        int(digest, 16)
        data = self.data()
        data["items"].reverse()
        self.assertEqual(stages.input_hash(self.path, data), digest)


class DueTest(Backlog):
    def due(self, state=None, cfg=None):
        return stages.JOBS["prioritize"]["due"](cfg or config(prioritize="report"), self.data(),
                                                state or {}, NOW, self.path)

    def test_each_reason(self):
        prioritize.write_goals(self.path, "  \n")
        self.add("A")
        self.assertEqual(self.due(), "no outcome goals")
        prioritize.write_goals(self.path, GOALS)
        self.assertIsNone(self.due())
        self.assertIsNone(self.due({"prioritizeHash": "something else"}))
        same = {"prioritizeHash": stages.input_hash(self.path, self.data())}
        self.assertEqual(self.due(same), "nothing changed")

    def test_no_open_items(self):
        self.assertEqual(self.due(), "no open items")
        self.add("Done", status="shipped")
        self.add("Gone", status="discarded")
        self.assertEqual(self.due(), "no open items")


class JobShapeTest(Backlog):
    def setUp(self):
        super().setUp()
        self.job = stages.JOBS["prioritize"]
        self.a = self.add("A")
        self.b = self.add("B", deps=[self.a])
        self.add("Old", status="shipped")

    def test_the_spec_is_a_read_only_structured_run_that_names_its_input(self):
        result_path = self.root / "runs" / "r1" / "result.json"
        cfg = config(prioritize="report")
        spec = self.job["spec"](cfg, result_path)
        self.assertEqual(self.job["result"], "structured")
        self.assertEqual(spec["jsonSchema"], stages.PRIORITIZE_SCHEMA)
        self.assertEqual((spec["tools"], spec["noSkills"]), ("Read,Grep,Glob", True))
        self.assertEqual((spec["model"], spec["maxTurns"], spec["maxBudgetUsd"],
                          spec["timeoutSeconds"]), ("opus", 60, 3.0, 1800))
        self.assertIn(str(result_path.parent / "input.json"), spec["prompt"])
        self.assertNotIn("{input}", spec["prompt"])
        self.assertIsNone(factory._bad_spec_key(spec))

    def test_the_input_is_the_context_plus_the_scales_and_its_hash(self):
        data = self.data()
        payload = self.job["input"](config(prioritize="report"), data, self.path)
        context = prioritize.context(self.path, data)
        for key, value in context.items():
            self.assertEqual(payload[key], value, key)
        self.assertEqual(payload["scales"], {"min": 0, "max": 10})
        self.assertEqual(payload["dimensions"], ["goalAlignment", "urgency", "leverage"])
        self.assertEqual(payload["inputHash"], stages.input_hash(self.path, data))
        self.assertEqual([item["id"] for item in payload["items"]], [self.a, self.b])
        json.dumps(payload, allow_nan=False)

    def test_validate_rejects_what_the_scores_file_may_not_hold(self):
        data = self.data()
        fine = {"items": [entry(self.a, 5, 5, 5), entry(self.b, 0, 10, 3, reconsider="New.")]}
        self.assertEqual(self.job["validate"](fine, data), [])
        bad = {
            "unknown id": {"items": fine["items"] + [entry("BL-099", 1, 1, 1)]},
            "a missing item": {"items": fine["items"][:1]},
            "a score over the scale": {"items": [entry(self.a, 11, 5, 5), fine["items"][1]]},
            "a score under the scale": {"items": [entry(self.a, 5, -1, 5), fine["items"][1]]},
            "a closed item": {"items": fine["items"] + [entry("BL-003", 1, 1, 1)]},
            "an extra key on an entry": {"items": [dict(fine["items"][0], weight=3),
                                                   fine["items"][1]]},
            "an extra top-level key": dict(fine, note="hello"),
            "not an object": ["x"],
        }
        for label, result in bad.items():
            with self.subTest(label):
                problems = self.job["validate"](result, data)
                self.assertTrue(problems and all(isinstance(p, str) for p in problems))

    def test_the_prompt_names_every_field_of_the_schema(self):
        text = stages.prompt("prioritize")
        names = set()

        def walk(schema):
            for name, sub in (schema.get("properties") or {}).items():
                names.add(name)
                walk(sub)
            if isinstance(schema.get("items"), dict):
                walk(schema["items"])

        walk(stages.PRIORITIZE_SCHEMA)
        self.assertEqual(names, {"items", "id", "goalAlignment", "urgency", "leverage",
                                 "rationale", "reconsider"})
        for name in names:
            self.assertIn(f"`{name}`", text)
        self.assertIn("{input}", text)
        self.assertIn("input.json", text)

    def test_the_schema_allows_no_other_keys(self):
        schema = stages.PRIORITIZE_SCHEMA
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(schema["required"], ["items"])
        item = schema["properties"]["items"]["items"]
        self.assertFalse(item["additionalProperties"])
        self.assertEqual(sorted(item["required"]),
                         sorted(["id", "goalAlignment", "urgency", "leverage", "rationale"]))
        for dim in prioritize.DIMENSIONS:
            self.assertEqual((item["properties"][dim]["minimum"],
                              item["properties"][dim]["maximum"]), (0, 10))


def graph_levels(data):
    return {it["id"]: it["priority"] for it in prioritize.open_items(data)}


def invariant_holds(data, level):
    """An open item is never below an open item that depends on it."""
    for blocker, dependents in prioritize.dependents_map(data).items():
        for dep in dependents:
            if LEVEL[level[blocker]] < LEVEL[level[dep]]:
                return False
    return True


def after_cut(data, proposal):
    level = graph_levels(data)
    for change in proposal["changes"]:
        level[change["id"]] = change["to"]
    return level


class OneLevelTest(unittest.TestCase):
    """one_level on hand-built graphs: each change moves one level toward its
    target, and the invariant holds afterwards whenever it held before."""

    GRAPHS = {
        "chain": {"A": [], "B": ["A"], "C": ["B"], "D": ["C"]},
        "diamond": {"A": [], "B": ["A"], "C": ["A"], "D": ["B", "C"]},
        "fan": {"A": [], "B": ["A"], "C": ["A"], "D": ["A"], "E": []},
        "two roots": {"A": [], "B": [], "C": ["A", "B"], "D": ["C"], "E": ["B"]},
    }

    def build(self, graph, levels):
        data = {"schemaVersion": 1, "items": []}
        ids = {}
        for name in graph:
            item = core.add_item(data, name=name, priority=levels[name],
                                 dependencies=[ids[dep] for dep in graph[name]])
            ids[name] = item["id"]
        return data

    def consistent_levels(self, graph, rng):
        """Random levels where every blocker is at least its dependents."""
        levels = {}
        for name in reversed(list(graph)):          # dependents come later in GRAPHS
            floor = max([LEVEL[levels[d]] for d in graph if name in graph[d]], default=0)
            levels[name] = core.PRIORITIES[3 - rng.randint(floor, 3)]
        return levels

    def test_a_property_over_hand_built_graphs(self):
        rng = random.Random(20261217)
        trials = 0
        for label, graph in self.GRAPHS.items():
            for _ in range(150):
                data = self.build(graph, self.consistent_levels(graph, rng))
                self.assertTrue(invariant_holds(data, graph_levels(data)))
                scores = {"items": [entry(it["id"], rng.randint(0, 10), rng.randint(0, 10),
                                          rng.randint(0, 10))
                                    for it in data["items"]]}
                held = {it["id"]: {"event": "L-001", "at": "x", "source": "manual-change",
                                   "level": it["priority"], "reason": ""}
                        for it in data["items"] if rng.random() < 0.25}
                proposal = prioritize.build_proposal(data, scores, decisions=held)
                cut = stages.one_level(proposal, data)
                with self.subTest(graph=label, trial=trials):
                    self.assertTrue(invariant_holds(data, after_cut(data, cut)))
                    targets = {c["id"]: c["to"] for c in proposal["changes"]}
                    for change in cut["changes"]:
                        step = LEVEL[change["to"]] - LEVEL[change["from"]]
                        aim = LEVEL[targets[change["id"]]] - LEVEL[change["from"]]
                        self.assertEqual(abs(step), 1)
                        self.assertEqual(step > 0, aim > 0)
                        self.assertNotIn(change["id"], held)
                    self.assertEqual(cut["held"], proposal["held"])
                    level = after_cut(data, cut)
                    after = {lv: 0 for lv in core.PRIORITIES}
                    for value in level.values():
                        after[value] += 1
                    self.assertEqual(cut["after"], after)
                trials += 1

    def test_a_one_level_change_is_kept_and_a_longer_one_is_cut(self):
        data = self.build({"A": [], "B": []}, {"A": "low", "B": "low"})
        proposal = {"changes": [{"id": "BL-001", "from": "low", "to": "critical"},
                                {"id": "BL-002", "from": "low", "to": "medium"}],
                    "held": [], "unchanged": [], "after": {}}
        cut = stages.one_level(proposal, data)
        self.assertEqual([(c["id"], c["to"]) for c in cut["changes"]],
                         [("BL-001", "medium"), ("BL-002", "medium")])
        self.assertEqual(proposal["changes"][0]["to"], "critical")     # not changed in place

    def test_a_dependent_never_rises_past_a_blocker_that_stays(self):
        # B depends on A. A is held at medium; B's change to high would put it above A.
        data = self.build({"A": [], "B": ["A"]}, {"A": "medium", "B": "medium"})
        proposal = {"changes": [{"id": "BL-002", "from": "medium", "to": "high"}],
                    "held": [{"id": "BL-001"}], "unchanged": [], "after": {}}
        self.assertEqual(stages.one_level(proposal, data)["changes"], [])

    def test_a_blocker_never_falls_below_a_dependent_that_stays(self):
        data = self.build({"A": [], "B": ["A"]}, {"A": "high", "B": "medium"})
        proposal = {"changes": [{"id": "BL-001", "from": "high", "to": "low"}],
                    "held": [], "unchanged": [], "after": {}}
        cut = stages.one_level(proposal, data)
        self.assertEqual([(c["id"], c["to"]) for c in cut["changes"]], [("BL-001", "medium")])
        data = self.build({"A": [], "B": ["A"]}, {"A": "medium", "B": "medium"})
        proposal["changes"][0]["from"] = "medium"
        self.assertEqual(stages.one_level(proposal, data)["changes"], [])


class JobRun(Backlog):
    """Ticks with the real prioritise job and a fake runner that answers with
    the scores `self.scores` gives each open item in input.json."""

    def setUp(self):
        super().setUp()
        self._machine_tmp = tempfile.TemporaryDirectory()
        self._machine_before = os.environ.get(machine.ENV)
        os.environ[machine.ENV] = str(Path(self._machine_tmp.name).resolve() / "machine")
        cfg = store.load_config(self.path)
        cfg.update(enabled=True, probe=dict(cfg["probe"], enabled=False))
        cfg["stages"]["prioritize"]["mode"] = "report"
        store.save_config(self.path, cfg)
        self.specs, self.inputs, self.scores = [], [], {}

    def tearDown(self):
        if self._machine_before is None:
            os.environ.pop(machine.ENV, None)
        else:
            os.environ[machine.ENV] = self._machine_before
        self._machine_tmp.cleanup()
        super().tearDown()

    def set_mode(self, mode):
        cfg = store.load_config(self.path)
        cfg["stages"]["prioritize"]["mode"] = mode
        store.save_config(self.path, cfg)

    def answer(self, payload):
        return {"items": [entry(item["id"], *self.scores.get(item["id"], (5, 5, 5)))
                          for item in payload["items"]]}

    def runner(self, answer=None):
        def run(spec, on_start=None, on_heartbeat=None):
            self.specs.append(spec)
            payload = json.loads((Path(spec["resultPath"]).parent / "input.json").read_text())
            self.inputs.append(payload)
            return good((answer or self.answer)(payload))
        return run

    def tick(self, now=NOW, answer=None):
        return factory.tick(self.path, runner=self.runner(answer), now=now, stages={},
                            jobs={"prioritize": stages.JOBS["prioritize"]})

    def of_type(self, kind):
        return [e for e in reversed(events.recent(self.path, 500)) if e["type"] == kind]

    def state(self):
        return store.load_state(self.path)


class ReportRunTest(JobRun):
    def test_a_report_run_saves_a_proposal_for_the_tab_and_changes_no_priority(self):
        a = self.add("A", priority="low")
        b = self.add("B", priority="medium")
        c = self.add("C", priority="medium")
        self.scores = {a: (9, 9, 9), b: (5, 5, 5), c: (0, 0, 0)}
        before = self.path.read_bytes()
        result = self.tick()
        self.assertEqual((result["stage"], result["result"]), ("prioritize", "ok"))
        self.assertEqual(self.path.read_bytes(), before)
        shown = prioritize.state(self.path, self.data())["proposal"]
        self.assertEqual({(ch["id"], ch["from"], ch["to"]) for ch in shown["changes"]},
                         {(a, "low", "critical"), (c, "medium", "low")})
        self.assertFalse(any(ch["stale"] for ch in shown["changes"]))
        proposed = self.of_type("prioritize-proposed")
        self.assertEqual([(e["changes"], e["held"]) for e in proposed], [(2, 0)])
        self.assertEqual(self.of_type("priority-changed"), [])
        self.assertEqual(self.state()["prioritizeHash"], self.inputs[0]["inputHash"])
        self.assertEqual(self.state()["daily"]["prioritize"],
                         {"outcome": "ok", "attempts": 0, "error": None})

    def test_the_hash_is_the_one_the_run_saw(self):
        a = self.add("A")

        def answer(payload):
            self.edit(a, name="A, renamed during the run")
            return self.answer(payload)

        self.tick(answer=answer)
        seen = self.inputs[0]["inputHash"]
        self.assertEqual(self.state()["prioritizeHash"], seen)
        self.assertNotEqual(stages.input_hash(self.path, self.data()), seen)
        self.assertEqual(self.tick(now=NOW + timedelta(days=1))["stage"], "prioritize")

    def test_a_scores_file_missing_an_item_is_invalid_and_costs_one_attempt(self):
        a = self.add("A")
        self.add("B")
        before = self.path.read_bytes()
        result = self.tick(answer=lambda payload: {"items": [entry(a, 5, 5, 5)]})
        self.assertEqual(result["result"], "invalid-result")
        self.assertEqual(self.state()["daily"]["prioritize"]["attempts"], 1)
        self.assertIn("not scored: BL-002", self.state()["daily"]["prioritize"]["error"])
        self.assertIsNone(self.state()["prioritizeHash"])
        self.assertIsNone(prioritize.load_proposal(self.path))
        self.assertEqual(self.path.read_bytes(), before)

    def test_an_item_added_during_the_run_fails_one_attempt_and_changes_nothing(self):
        self.add("A")

        def answer(payload):
            self.add("Added while the run was going")
            return self.answer(payload)

        result = self.tick(answer=answer)
        self.assertEqual(result["result"], "invalid-result")
        self.assertEqual(self.state()["daily"]["prioritize"]["attempts"], 1)
        self.assertIsNone(prioritize.load_proposal(self.path))
        self.assertIsNone(self.state()["prioritizeHash"])
        self.assertEqual(self.tick(now=NOW + timedelta(minutes=10))["result"], "ok")

    def test_a_second_tick_the_same_day_does_nothing(self):
        self.add("A")
        self.tick()
        count = len(events.recent(self.path, 500))
        self.assertEqual(self.tick(now=NOW + timedelta(hours=3))["outcome"], "idle")
        self.assertEqual(len(self.specs), 1)
        self.assertEqual(len(events.recent(self.path, 500)), count)

    def test_an_unchanged_backlog_the_next_day_is_skipped_with_one_event(self):
        self.add("A")
        self.tick()
        for hours in (24, 25, 26):
            self.assertEqual(self.tick(now=NOW + timedelta(hours=hours))["outcome"], "idle")
        self.assertEqual(len(self.specs), 1)
        skipped = self.of_type("prioritize-skipped")
        self.assertEqual([e["reason"] for e in skipped], ["nothing changed"])

    def test_no_goals_is_skipped_and_the_day_is_settled(self):
        prioritize.write_goals(self.path, "")
        self.add("A")
        self.assertEqual(self.tick()["outcome"], "idle")
        self.assertEqual(self.specs, [])
        self.assertEqual([e["reason"] for e in self.of_type("prioritize-skipped")],
                         ["no outcome goals"])
        self.assertTrue(factory.day_settled(store.load_config(self.path), self.state()))


class OnRunTest(JobRun):
    def setUp(self):
        super().setUp()
        self.set_mode("on")
        self.a = self.add("A", priority="low")          # scored high: two levels, cut to one
        self.b = self.add("B", priority="medium")       # held where the operator put it
        self.c = self.add("C", priority="medium")       # unchanged
        self.d = self.add("D", priority="low")          # one level up, kept as it is
        prioritize.record_manual_change(self.path, self.data(), self.b, "high", "medium",
                                        "Keep it at medium.")
        self.scores = {self.a: (7, 7, 7), self.b: (0, 0, 0), self.c: (5, 5, 5),
                       self.d: (4, 4, 4)}
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "config", "user.email", "factory@example.com")
        git(self.root, "config", "user.name", "Factory Test")
        git(self.root, "config", "commit.gpgsign", "false")
        git(self.root, "config", "core.hooksPath", str(self.root / ".git" / "hooks"))
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "base")

    def test_an_on_run_applies_one_level_per_item_and_leaves_a_held_item_alone(self):
        (self.root / "notes.txt").write_text("mine\n")               # untracked
        saves, real = [], core.save

        def save(path, data):
            saves.append(Path(path))
            real(path, data)

        with mock.patch.object(core, "save", save):
            result = self.tick()
        self.assertEqual((result["stage"], result["result"]), ("prioritize", "ok"))
        self.assertEqual(saves, [self.path])
        self.assertEqual([self.priority(i) for i in (self.a, self.b, self.c, self.d)],
                         ["medium", "medium", "medium", "medium"])
        changed = self.of_type("priority-changed")
        self.assertEqual(sorted((e["item"], e["from"], e["to"]) for e in changed),
                         [(self.a, "low", "medium"), (self.d, "low", "medium")])
        for event in changed:
            self.assertEqual(event["run"], result["run"])
            self.assertIsInstance(event["score"], (int, float))
        self.assertEqual(git(self.root, "log", "-1", "--format=%s").strip(),
                         "chore(backlog): factory: prioritised 2 item(s)")
        self.assertEqual(git(self.root, "show", "--name-only", "--format=", "HEAD").split(),
                         ["docs/backlog/product-backlog.json"])
        self.assertEqual(git(self.root, "status", "--porcelain").splitlines(), ["?? notes.txt"])
        self.assertEqual(len(git(self.root, "log", "--format=%s").splitlines()), 2)
        self.assertIsNone(prioritize.load_proposal(self.path))
        self.assertEqual(self.state()["prioritizeHash"], self.inputs[0]["inputHash"])

    def test_the_next_day_does_the_rest(self):
        self.tick()
        self.tick(now=NOW + timedelta(days=1))
        self.assertEqual(len(self.specs), 2)
        self.assertEqual(self.priority(self.a), "high")
        self.assertEqual(self.priority(self.b), "medium")

    def test_nothing_to_move_writes_nothing_and_keeps_a_pending_proposal(self):
        self.scores = {self.a: (0, 0, 0), self.b: (0, 0, 0), self.c: (5, 5, 5),
                       self.d: (0, 0, 0)}
        pending = {"version": 1, "changes": [{"id": self.c, "from": "medium", "to": "high"}]}
        prioritize.save_proposal(self.path, pending)
        before = self.path.read_bytes()
        self.assertEqual(self.tick()["result"], "ok")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(prioritize.load_proposal(self.path), pending)
        self.assertEqual(self.of_type("priority-changed"), [])

    def test_finish_is_safe_to_apply_twice_and_never_takes_the_write_lock(self):
        job = stages.JOBS["prioritize"]
        cfg = store.load_config(self.path)
        data = self.data()
        run_id = "20261214T150000Z-prioritize"
        folder = store.runs_dir(self.path) / run_id
        folder.mkdir(parents=True)
        payload = job["input"](cfg, data, self.path)
        store.write_json(folder / "input.json", payload)
        scores = self.answer(payload)
        self.assertEqual(job["validate"](scores, data), [])

        def no_lock(path):
            raise AssertionError("finish took the write lock")

        with mock.patch.object(core, "write_lock", no_lock):
            first = job["finish"](self.path, cfg, scores, NOW, run_id)
            after_first = self.path.read_bytes()
            second = job["finish"](self.path, cfg, scores, NOW, run_id)
        self.assertEqual(len(first["events"]), 2)
        self.assertEqual(first["commit"], "factory: prioritised 2 item(s)")
        self.assertEqual(self.path.read_bytes(), after_first)
        self.assertEqual((second["events"], second["commit"]), ([], None))
        self.assertEqual(first["state"], {"prioritizeHash": payload["inputHash"]})
        self.assertEqual(second["state"], first["state"])

    def test_an_item_moved_during_the_run_is_left_where_it_was_put(self):
        def answer(payload):
            self.edit(self.a, priority="critical")
            return self.answer(payload)

        self.tick(answer=answer)
        self.assertEqual(self.priority(self.a), "critical")
        self.assertEqual([e["item"] for e in self.of_type("priority-changed")], [self.d])


if __name__ == "__main__":
    unittest.main()
