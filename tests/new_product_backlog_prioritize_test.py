# tests/new_product_backlog_prioritize_test.py
"""prioritize.py: scoring, bucketing, the proposal, learnings and goals, plus
the three `prioritize-*` CLI subcommands. Pure stdlib."""
import json
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import core  # noqa: E402
import prioritize  # noqa: E402

CLI = SCRIPTS / "backlog.py"
RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}
NOW = "2026-12-05T10:00:00-05:00"


def make_data(specs):
    """specs: list of dicts with optional status/priority/deps. Ids are BL-001.."""
    data = {"schemaVersion": 1, "items": []}
    for i, spec in enumerate(specs, start=1):
        core.add_item(
            data, name=spec.get("name", f"Item {i}"),
            status=spec.get("status", "pending"),
            priority=spec.get("priority", "medium"),
            dependencies=spec.get("deps", []), _now=NOW,
        )
    return data


def sc(item_id, g, u, lev, why="because"):
    return {"id": item_id, "goalAlignment": g, "urgency": u, "leverage": lev, "rationale": why}


def flat(item_id, value, why="because"):
    """All three dimensions equal, so the weighted score is exactly `value`."""
    return sc(item_id, value, value, value, why)


def levels(proposal):
    out = {c["id"]: c["to"] for c in proposal["changes"]}
    out.update({u["id"]: u["priority"] for u in proposal["unchanged"]})
    return out


def change(proposal, item_id):
    return next(c for c in proposal["changes"] if c["id"] == item_id)


NO_LIMITS = {"criticalMaxPct": 100, "highMaxPct": 100, "lowMinPct": 0}


class _Tmp(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.dir = Path(self._dir.name) / "docs" / "backlog"
        self.dir.mkdir(parents=True)
        self.path = self.dir / "product-backlog.json"

    def tearDown(self):
        self._dir.cleanup()

    def save(self, data):
        core.save(self.path, data)
        return data


class ScoreTest(unittest.TestCase):
    def test_default_weights(self):
        data = make_data([{}])
        p = prioritize.build_proposal(data, {"items": [sc("BL-001", 9, 6, 7)]}, NO_LIMITS, NOW)
        # (5*9 + 3*6 + 2*7) / 10 = 7.7
        self.assertEqual(change(p, "BL-001")["score"], 7.7)

    def test_custom_weights(self):
        data = make_data([{}])
        settings = dict(NO_LIMITS, weights={"goalAlignment": 1, "urgency": 0, "leverage": 0})
        p = prioritize.build_proposal(data, {"items": [sc("BL-001", 9, 0, 0)]}, settings, NOW)
        self.assertEqual(change(p, "BL-001")["score"], 9.0)

    def test_rounds_to_two_places(self):
        data = make_data([{}])
        settings = dict(NO_LIMITS, weights={"goalAlignment": 1, "urgency": 1, "leverage": 1})
        p = prioritize.build_proposal(data, {"items": [sc("BL-001", 10, 10, 0)]}, settings, NOW)
        self.assertEqual(change(p, "BL-001")["score"], 6.67)

    def test_bad_settings_raise(self):
        data = make_data([{}])
        scores = {"items": [flat("BL-001", 5)]}
        for bad in ({"criticalMaxPct": 101}, {"lowMinPct": -1}, {"highMaxPct": "x"},
                    {"weights": {"goalAlignment": 0, "urgency": 0, "leverage": 0}},
                    {"weights": {"goalAlignment": -1, "urgency": 1, "leverage": 1}},
                    {"nope": 1}):
            with self.assertRaises(core.BacklogError, msg=str(bad)):
                prioritize.build_proposal(data, scores, bad, NOW)


class LiftTest(unittest.TestCase):
    def test_blocker_inherits_dependents_score(self):
        # BL-002 depends on BL-001. BL-001 scores low on its own.
        data = make_data([{}, {"deps": ["BL-001"]}])
        p = prioritize.build_proposal(
            data, {"items": [flat("BL-001", 2), flat("BL-002", 9)]}, NO_LIMITS, NOW)
        lv = levels(p)
        self.assertEqual(lv["BL-002"], "critical")
        self.assertEqual(lv["BL-001"], "critical")
        c = change(p, "BL-001")
        self.assertEqual(c["score"], 2.0)
        self.assertEqual(c["effectiveScore"], 9.0)
        self.assertEqual(c["liftedBy"], "BL-002")
        self.assertIsNone(change(p, "BL-002")["liftedBy"])

    def test_three_deep_chain(self):
        data = make_data([{}, {"deps": ["BL-001"]}, {"deps": ["BL-002"]}])
        p = prioritize.build_proposal(
            data, {"items": [flat("BL-001", 1), flat("BL-002", 1), flat("BL-003", 9)]},
            NO_LIMITS, NOW)
        self.assertEqual(set(levels(p).values()), {"critical"})
        self.assertEqual(change(p, "BL-001")["liftedBy"], "BL-002")
        self.assertEqual(change(p, "BL-002")["liftedBy"], "BL-003")

    def test_closed_dependent_does_not_lift(self):
        data = make_data([{}, {"deps": ["BL-001"], "status": "shipped"}])
        p = prioritize.build_proposal(data, {"items": [flat("BL-001", 2)]}, NO_LIMITS, NOW)
        self.assertEqual(levels(p)["BL-001"], "low")


class BucketTest(unittest.TestCase):
    def test_just_below_each_threshold(self):
        # weights 9/1/0 give (9g + u) / 10, so tenths are exact.
        data = make_data([{}] * 6)
        settings = dict(NO_LIMITS, weights={"goalAlignment": 9, "urgency": 1, "leverage": 0})
        pairs = [(8, 8), (8, 7), (6, 6), (6, 5), (3, 8), (3, 7)]   # 8.0 7.9 6.0 5.9 3.5 3.4
        scores = {"items": [sc(f"BL-{i:03d}", g, u, 0) for i, (g, u) in enumerate(pairs, start=1)]}
        p = prioritize.build_proposal(data, scores, settings, NOW)
        lv = levels(p)
        self.assertEqual([lv[f"BL-{i:03d}"] for i in range(1, 7)],
                         ["critical", "high", "high", "medium", "medium", "low"])

    def test_threshold_edges_exactly(self):
        data = make_data([{}] * 4)
        p = prioritize.build_proposal(
            data, {"items": [flat("BL-001", 8), flat("BL-002", 6),
                             flat("BL-003", 4), flat("BL-004", 3)]}, NO_LIMITS, NOW)
        self.assertEqual(levels(p), {"BL-001": "critical", "BL-002": "high",
                                     "BL-003": "medium", "BL-004": "low"})

    def test_critical_ceiling_cascades(self):
        # 10 items all scoring 9: critical cap 1 (10%), high cap 2 (25% -> 2).
        data = make_data([{}] * 10)
        settings = {"criticalMaxPct": 10, "highMaxPct": 25, "lowMinPct": 0}
        p = prioritize.build_proposal(
            data, {"items": [flat(f"BL-{i:03d}", 9) for i in range(1, 11)]}, settings, NOW)
        lv = levels(p)
        counts = {k: list(lv.values()).count(k) for k in RANK}
        self.assertEqual(counts, {"critical": 1, "high": 2, "medium": 7, "low": 0})
        # Ties break by id, so BL-001 keeps critical and is not capped.
        self.assertEqual(lv["BL-001"], "critical")
        self.assertEqual(p["after"], counts)
        # Only moved items are listed as changes; the seven left at medium are not.
        self.assertEqual([c["id"] for c in p["changes"] if c["capped"]], ["BL-002", "BL-003"])

    def test_low_floor(self):
        # 10 items all scoring 5 (medium). Floor 20% -> the two lowest-ranked go low.
        data = make_data([{}] * 10)
        settings = {"criticalMaxPct": 100, "highMaxPct": 100, "lowMinPct": 20}
        p = prioritize.build_proposal(
            data, {"items": [flat(f"BL-{i:03d}", 5) for i in range(1, 11)]}, settings, NOW)
        lv = levels(p)
        self.assertEqual([i for i, v in lv.items() if v == "low"], ["BL-009", "BL-010"])
        self.assertTrue(change(p, "BL-010")["floored"])
        self.assertEqual(p["after"]["low"], 2)

    def test_floor_off(self):
        data = make_data([{}] * 10)
        p = prioritize.build_proposal(
            data, {"items": [flat(f"BL-{i:03d}", 5) for i in range(1, 11)]}, NO_LIMITS, NOW)
        self.assertEqual(p["after"]["low"], 0)
        self.assertEqual(p["changes"], [])
        self.assertEqual(len(p["unchanged"]), 10)

    def test_small_backlogs(self):
        for n in (1, 3, 5):
            data = make_data([{}] * n)
            p = prioritize.build_proposal(
                data, {"items": [flat(f"BL-{i:03d}", 9) for i in range(1, n + 1)]}, None, NOW)
            lv = levels(p)
            # A cap is never below one, so a tiny backlog can still have a critical item.
            self.assertEqual(list(lv.values()).count("critical"), 1, n)
            self.assertEqual(list(lv.values()).count("high"), 1 if n > 1 else 0, n)
            self.assertEqual(list(lv.values()).count("low"), n * 20 // 100, n)

    def test_empty_backlog(self):
        p = prioritize.build_proposal(make_data([]), {"items": []}, None, NOW)
        self.assertEqual(p["changes"], [])
        self.assertEqual(p["openCount"], 0)


class InvariantTest(unittest.TestCase):
    def test_blocker_never_below_dependent(self):
        for seed in range(40):
            rng = random.Random(seed)
            n = rng.randint(2, 30)
            specs = []
            for i in range(1, n + 1):
                # Depend only on earlier items: acyclic by construction.
                earlier = [f"BL-{j:03d}" for j in range(1, i)]
                deps = rng.sample(earlier, k=min(len(earlier), rng.choice([0, 0, 1, 2])))
                specs.append({"deps": deps,
                              "status": rng.choice(["new", "pending", "pending", "shipped"]),
                              "priority": rng.choice(list(RANK))})
            data = make_data(specs)
            open_ids = [it["id"] for it in data["items"] if it["status"] in ("new", "pending")]
            scores = {"items": [sc(i, rng.randint(0, 10), rng.randint(0, 10), rng.randint(0, 10))
                                for i in open_ids]}
            settings = {"criticalMaxPct": rng.choice([5, 10, 30]),
                        "highMaxPct": rng.choice([10, 25, 50]),
                        "lowMinPct": rng.choice([0, 20, 40])}
            p = prioritize.build_proposal(data, scores, settings, NOW)
            lv = levels(p)
            self.assertEqual(sorted(lv), sorted(open_ids), seed)
            for it in data["items"]:
                if it["id"] not in lv:
                    continue
                for dep in it["dependencies"]:
                    if dep in lv:
                        self.assertLessEqual(
                            RANK[lv[dep]], RANK[lv[it["id"]]],
                            f"seed {seed}: {dep} ({lv[dep]}) blocks {it['id']} ({lv[it['id']]})")
            m = len(open_ids)
            counts = {k: list(lv.values()).count(k) for k in RANK}
            self.assertLessEqual(counts["critical"], max(1, m * settings["criticalMaxPct"] // 100), seed)
            self.assertLessEqual(counts["high"], max(1, m * settings["highMaxPct"] // 100), seed)
            self.assertGreaterEqual(counts["low"], m * settings["lowMinPct"] // 100, seed)
            self.assertEqual(p["after"], counts, seed)


class ValidateScoresTest(unittest.TestCase):
    def setUp(self):
        self.data = make_data([{}, {}, {"status": "shipped"}])
        self.good = {"items": [flat("BL-001", 5), flat("BL-002", 5)]}

    def problems(self, scores):
        return prioritize.validate_scores(scores, self.data)

    def test_valid(self):
        self.assertEqual(self.problems(self.good), [])

    def test_missing_id_is_named(self):
        p = self.problems({"items": [flat("BL-001", 5)]})
        self.assertEqual(len(p), 1)
        self.assertIn("BL-002", p[0])

    def test_duplicate_unknown_and_closed(self):
        p = self.problems({"items": [flat("BL-001", 5), flat("BL-001", 5), flat("BL-002", 5),
                                     flat("BL-999", 5), flat("BL-003", 5)]})
        text = "\n".join(p)
        self.assertIn("BL-001", text)
        self.assertIn("more than once", text)
        self.assertIn("BL-999", text)
        self.assertIn("BL-003", text)

    def test_score_values(self):
        for bad in (11, -1, 7.5, True, "7", None):
            scores = {"items": [dict(flat("BL-001", 5), urgency=bad), flat("BL-002", 5)]}
            p = self.problems(scores)
            self.assertEqual(len(p), 1, repr(bad))
            self.assertIn("urgency", p[0])

    def test_rationale(self):
        for bad in ("", "   ", "x" * 301, 5, None):
            scores = {"items": [flat("BL-001", 5, why=bad), flat("BL-002", 5)]}
            p = self.problems(scores)
            self.assertEqual(len(p), 1, repr(bad))
            self.assertIn("rationale", p[0])
        self.assertEqual(self.problems(
            {"items": [flat("BL-001", 5, why="x" * 300), flat("BL-002", 5)]}), [])

    def test_shape(self):
        for bad in (None, [], {"items": {}}, {"items": ["BL-001"]}, {}):
            self.assertTrue(self.problems(bad), repr(bad))

    def test_build_proposal_refuses_invalid_scores(self):
        with self.assertRaises(core.BacklogError):
            prioritize.build_proposal(self.data, {"items": [flat("BL-001", 5)]}, None, NOW)


class ProposalTest(_Tmp):
    def test_changes_and_unchanged(self):
        data = make_data([{"priority": "medium"}, {"priority": "low"}, {"status": "discarded"}])
        p = prioritize.build_proposal(
            data, {"items": [flat("BL-001", 9, "launch gate"), flat("BL-002", 1, "nice to have")]},
            NO_LIMITS, NOW)
        self.assertEqual([c["id"] for c in p["changes"]], ["BL-001"])
        c = p["changes"][0]
        self.assertEqual((c["from"], c["to"], c["name"]), ("medium", "critical", "Item 1"))
        self.assertEqual(c["rationale"], "launch gate")
        self.assertEqual(c["scores"], {"goalAlignment": 9, "urgency": 9, "leverage": 9})
        self.assertEqual((c["capped"], c["floored"]), (False, False))
        self.assertEqual(p["unchanged"], [
            {"id": "BL-002", "priority": "low", "score": 1.0, "rationale": "nice to have"}])
        self.assertEqual(p["before"], {"critical": 0, "high": 0, "medium": 1, "low": 1})
        self.assertEqual(p["after"], {"critical": 1, "high": 0, "medium": 0, "low": 1})
        self.assertEqual((p["version"], p["openCount"], p["generatedAt"]), (1, 2, NOW))
        self.assertEqual(p["settings"]["weights"], prioritize.DEFAULT_SETTINGS["weights"])

    def test_changes_are_in_rank_order(self):
        data = make_data([{}, {}, {}])
        p = prioritize.build_proposal(
            data, {"items": [flat("BL-001", 1), flat("BL-002", 9), flat("BL-003", 7)]},
            NO_LIMITS, NOW)
        self.assertEqual([c["id"] for c in p["changes"]], ["BL-002", "BL-003", "BL-001"])

    def test_save_and_load_round_trip_and_gitignore(self):
        data = self.save(make_data([{}]))
        self.assertIsNone(prioritize.load_proposal(self.path))
        p = prioritize.build_proposal(data, {"items": [flat("BL-001", 9)]}, NO_LIMITS, NOW)
        prioritize.save_proposal(self.path, p)
        self.assertEqual(prioritize.load_proposal(self.path), p)
        self.assertEqual(prioritize.proposal_path(self.path),
                         self.dir / "auto-prioritize" / "proposal.json")
        self.assertEqual(prioritize.gitignore_path(self.path).read_text(), "proposal.json\n")

    def test_corrupt_proposal_raises_naming_file(self):
        prioritize.proposal_path(self.path).parent.mkdir()
        prioritize.proposal_path(self.path).write_text("{nope")
        with self.assertRaises(core.BacklogError) as cm:
            prioritize.load_proposal(self.path)
        self.assertIn("proposal.json", str(cm.exception))

    def test_owned_paths(self):
        self.assertEqual(prioritize.owned_paths(self.path), [
            self.path, self.dir / "outcome-goals.md",
            self.dir / "auto-prioritize" / "learnings.json",
            self.dir / "auto-prioritize" / ".gitignore",
            self.dir / "factory" / "config.json",
            self.dir / "factory" / ".gitignore",
            self.dir / "factory" / "precedents.json"])


class StaleTest(unittest.TestCase):
    def setUp(self):
        self.data = make_data([{}, {}, {}, {}])
        self.p = prioritize.build_proposal(
            self.data, {"items": [flat(f"BL-{i:03d}", 9) for i in range(1, 5)]}, NO_LIMITS, NOW)

    def test_fresh(self):
        a = prioritize.annotate_stale(self.p, self.data)
        self.assertEqual([c["stale"] for c in a["changes"]], [False] * 4)
        self.assertNotIn("stale", self.p["changes"][0], "the input must not be mutated")

    def test_changed_closed_deleted(self):
        core.edit_item(self.data, "BL-001", priority="low")
        core.edit_item(self.data, "BL-002", status="shipped")
        core.remove_item(self.data, "BL-003", force=True)
        a = prioritize.annotate_stale(self.p, self.data)
        by = {c["id"]: c for c in a["changes"]}
        self.assertTrue(by["BL-001"]["stale"])
        self.assertIn("low", by["BL-001"]["staleReason"])
        self.assertTrue(by["BL-002"]["stale"])
        self.assertIn("shipped", by["BL-002"]["staleReason"])
        self.assertTrue(by["BL-003"]["stale"])
        self.assertFalse(by["BL-004"]["stale"])
        # before = the backlog now (BL-001 low, BL-004 medium are the open ones).
        self.assertEqual(a["before"], {"critical": 0, "high": 0, "medium": 1, "low": 1})
        # after = before with only the non-stale change applied.
        self.assertEqual(a["after"], {"critical": 1, "high": 0, "medium": 0, "low": 1})


class LearningsTest(_Tmp):
    def event(self, item_id="BL-001", reason="why"):
        return prioritize.add_event(
            self.path, source="proposal-rejected", item_id=item_id, item_name="Item",
            frm="high", proposed="low", to="high", reason=reason, now=NOW)

    def test_missing_file(self):
        self.assertEqual(prioritize.load_learnings(self.path),
                         {"version": 1, "counters": {"event": 0, "principle": 0},
                          "principles": [], "events": []})

    def test_event_shape_and_ids(self):
        e1 = self.event(reason="  customer waiting  ")
        e2 = self.event("BL-002", "")
        self.assertEqual(e1, {
            "id": "L-001", "at": NOW, "source": "proposal-rejected", "itemId": "BL-001",
            "itemName": "Item", "from": "high", "proposed": "low", "to": "high",
            "reason": "customer waiting", "distilled": False})
        self.assertEqual(e2["id"], "L-002")
        self.assertEqual([e["id"] for e in prioritize.load_learnings(self.path)["events"]],
                         ["L-001", "L-002"])

    def test_deleted_id_is_not_reused(self):
        self.event(); self.event()
        prioritize.delete_learning(self.path, "L-002")
        self.assertEqual(self.event()["id"], "L-003")

    def test_bad_event_values(self):
        with self.assertRaises(core.BacklogError):
            prioritize.add_event(self.path, source="nope", item_id="BL-001", item_name="x",
                                 frm="high", proposed=None, to="low", reason="", now=NOW)
        with self.assertRaises(core.BacklogError):
            prioritize.add_event(self.path, source="manual-change", item_id="BL-001",
                                 item_name="x", frm="urgent", proposed=None, to="low",
                                 reason="", now=NOW)
        self.assertFalse(prioritize.learnings_path(self.path).exists())

    def test_principle_marks_events_distilled(self):
        self.event(); self.event(); self.event()
        p = prioritize.add_principle(self.path, "  Security never below high.  ",
                                     ["L-001", "L-003"], now=NOW)
        self.assertEqual(p, {"id": "P-001", "text": "Security never below high.",
                             "createdAt": NOW, "fromEvents": ["L-001", "L-003"]})
        learn = prioritize.load_learnings(self.path)
        self.assertEqual([e["distilled"] for e in learn["events"]], [True, False, True])

    def test_principle_unknown_event_writes_nothing(self):
        self.event()
        before = prioritize.learnings_path(self.path).read_text()
        with self.assertRaises(core.BacklogError) as cm:
            prioritize.add_principle(self.path, "x", ["L-001", "L-009"], now=NOW)
        self.assertIn("L-009", str(cm.exception))
        self.assertEqual(prioritize.learnings_path(self.path).read_text(), before)
        with self.assertRaises(core.BacklogError):
            prioritize.add_principle(self.path, "   ", [], now=NOW)

    def test_delete_both_series_and_unknown(self):
        self.event()
        prioritize.add_principle(self.path, "rule", [], now=NOW)
        prioritize.delete_learning(self.path, "P-001")
        prioritize.delete_learning(self.path, "L-001")
        learn = prioritize.load_learnings(self.path)
        self.assertEqual((learn["principles"], learn["events"]), ([], []))
        for bad in ("L-001", "P-001", "X-1", ""):
            with self.assertRaises(core.BacklogError):
                prioritize.delete_learning(self.path, bad)

    def test_corrupt_file_raises_and_is_not_overwritten(self):
        lp = prioritize.learnings_path(self.path)
        lp.parent.mkdir()
        lp.write_text("{nope")
        with self.assertRaises(core.BacklogError) as cm:
            self.event()
        self.assertIn("learnings.json", str(cm.exception))
        self.assertEqual(lp.read_text(), "{nope")

    def test_record_manual_change(self):
        data = make_data([{"priority": "high"}])
        e = prioritize.record_manual_change(self.path, data, "BL-001", "medium", "high",
                                            "demo next week", now=NOW)
        self.assertEqual((e["source"], e["itemName"], e["from"], e["proposed"], e["to"]),
                         ("manual-change", "Item 1", "medium", None, "high"))
        for args in (("BL-009", "medium", "high"), ("BL-001", "urgent", "high"),
                     ("BL-001", "high", "high"), ("BL-001", "medium", "nope")):
            with self.assertRaises(core.BacklogError, msg=str(args)):
                prioritize.record_manual_change(self.path, data, *args, "", now=NOW)
        with self.assertRaises(core.BacklogError):
            prioritize.record_manual_change(self.path, data, "BL-001", "medium", "high", 5, now=NOW)


class DecideTest(_Tmp):
    def setUp(self):
        super().setUp()
        self.data = self.save(make_data([{}, {}, {}]))
        p = prioritize.build_proposal(
            self.data, {"items": [flat("BL-001", 9), flat("BL-002", 7), flat("BL-003", 1)]},
            NO_LIMITS, NOW)
        prioritize.save_proposal(self.path, p)

    def on_disk(self, item_id):
        return core.get_item(core.load(self.path), item_id)["priority"]

    def test_accept_and_reject(self):
        r = prioritize.decide(self.path, self.data, ["BL-001"],
                              [{"id": "BL-002", "reason": " not yet "}, {"id": "BL-003"}], now=NOW)
        self.assertEqual(r, {"applied": ["BL-001"], "skipped": [], "rejected": 2})
        self.assertEqual(self.on_disk("BL-001"), "critical")
        self.assertEqual(self.on_disk("BL-002"), "medium")
        events = prioritize.load_learnings(self.path)["events"]
        self.assertEqual([(e["itemId"], e["from"], e["proposed"], e["to"], e["reason"])
                          for e in events],
                         [("BL-002", "medium", "high", "medium", "not yet"),
                          ("BL-003", "medium", "low", "medium", "")])
        self.assertEqual({e["source"] for e in events}, {"proposal-rejected"})
        self.assertIsNone(prioritize.load_proposal(self.path))
        self.assertFalse(prioritize.proposal_path(self.path).exists())

    def test_partial_decision_keeps_the_rest(self):
        prioritize.decide(self.path, self.data, ["BL-001"], [], now=NOW)
        left = prioritize.load_proposal(self.path)
        self.assertEqual([c["id"] for c in left["changes"]], ["BL-002", "BL-003"])
        self.assertNotIn("stale", left["changes"][0])
        self.assertEqual(prioritize.load_learnings(self.path)["events"], [])

    def test_stale_is_skipped_and_dropped(self):
        core.edit_item(self.data, "BL-001", priority="low")
        core.edit_item(self.data, "BL-002", status="shipped")
        core.save(self.path, self.data)
        r = prioritize.decide(self.path, self.data, ["BL-001"],
                              [{"id": "BL-002", "reason": "x"}], now=NOW)
        self.assertEqual(r["applied"], [])
        self.assertEqual([s["id"] for s in r["skipped"]], ["BL-001", "BL-002"])
        self.assertEqual(r["rejected"], 0)
        self.assertEqual(self.on_disk("BL-001"), "low")
        self.assertEqual(prioritize.load_learnings(self.path)["events"], [])
        self.assertEqual([c["id"] for c in prioritize.load_proposal(self.path)["changes"]],
                         ["BL-003"])

    def test_undecided_stale_rows_are_dropped_too(self):
        core.edit_item(self.data, "BL-003", status="discarded")
        core.save(self.path, self.data)
        prioritize.decide(self.path, self.data, ["BL-001"], [], now=NOW)
        self.assertEqual([c["id"] for c in prioritize.load_proposal(self.path)["changes"]],
                         ["BL-002"])

    def test_bad_requests_write_nothing(self):
        before = (self.path.read_text(), prioritize.proposal_path(self.path).read_text())
        cases = [
            (["BL-009"], []),
            (["BL-001"], [{"id": "BL-001", "reason": ""}]),
            (["BL-001", "BL-001"], []),
            ("BL-001", []),
            ([], [{"reason": "x"}]),
            ([], [{"id": "BL-002", "reason": 5}]),
            ([], ["BL-002"]),
        ]
        for accept, reject in cases:
            with self.assertRaises(core.BacklogError, msg=str((accept, reject))):
                prioritize.decide(self.path, self.data, accept, reject, now=NOW)
        self.assertEqual((self.path.read_text(),
                          prioritize.proposal_path(self.path).read_text()), before)
        self.assertFalse(prioritize.learnings_path(self.path).exists())

    def test_no_proposal(self):
        prioritize.proposal_path(self.path).unlink()
        with self.assertRaises(core.BacklogError):
            prioritize.decide(self.path, self.data, [], [], now=NOW)


class GoalsTest(_Tmp):
    def test_missing_then_round_trip(self):
        self.assertEqual(prioritize.read_goals(self.path), "")
        prioritize.write_goals(self.path, "Ship v1 by March.\n\nNot a goal: mobile.")
        self.assertEqual(prioritize.goals_path(self.path), self.dir / "outcome-goals.md")
        self.assertEqual(prioritize.read_goals(self.path),
                         "Ship v1 by March.\n\nNot a goal: mobile.\n")
        self.assertEqual(list(self.dir.glob("*.tmp")), [])

    def test_rejects_non_string(self):
        with self.assertRaises(core.BacklogError):
            prioritize.write_goals(self.path, None)


class ContextAndStateTest(_Tmp):
    def test_context(self):
        data = self.save(make_data([{"priority": "high"}, {"deps": ["BL-001"]},
                                    {"status": "shipped", "deps": ["BL-001"]}]))
        prioritize.write_goals(self.path, "Goal.")
        prioritize.add_event(self.path, source="manual-change", item_id="BL-001",
                             item_name="x", frm="low", proposed=None, to="high",
                             reason="r", now=NOW)
        prioritize.add_event(self.path, source="manual-change", item_id="BL-002",
                             item_name="x", frm="low", proposed=None, to="high",
                             reason="r", now=NOW)
        prioritize.add_principle(self.path, "rule", ["L-001"], now=NOW)
        ctx = prioritize.context(self.path, data)
        self.assertEqual(ctx["goals"], "Goal.\n")
        self.assertEqual(ctx["goalsPath"], str(self.dir / "outcome-goals.md"))
        self.assertEqual([i["id"] for i in ctx["items"]], ["BL-001", "BL-002"])
        self.assertEqual(ctx["dependents"], {"BL-001": ["BL-002"]})
        self.assertEqual(ctx["distribution"], {"critical": 0, "high": 1, "medium": 1, "low": 0})
        self.assertEqual(ctx["closedCount"], 1)
        self.assertEqual([p["id"] for p in ctx["learnings"]["principles"]], ["P-001"])
        self.assertEqual([e["id"] for e in ctx["learnings"]["events"]], ["L-002"])
        self.assertFalse(ctx["pendingProposal"])
        self.assertEqual(ctx["defaults"], prioritize.DEFAULT_SETTINGS)
        json.dumps(ctx)

    def test_state(self):
        data = self.save(make_data([{}]))
        root = self.dir.parent.parent
        st = prioritize.state(self.path, data, root)
        self.assertEqual(st["goals"], {"text": "", "path": "docs/backlog/outcome-goals.md"})
        self.assertIsNone(st["proposal"])
        self.assertEqual(st["learnings"]["events"], [])
        prioritize.save_proposal(self.path, prioritize.build_proposal(
            data, {"items": [flat("BL-001", 9)]}, NO_LIMITS, NOW))
        st = prioritize.state(self.path, data, root)
        self.assertEqual(st["proposal"]["changes"][0]["stale"], False)


class StandingDecisionsTest(_Tmp):
    """The operator's latest decision on an item stands. Honest scores may say
    otherwise; the code then holds the item where the operator put it, unless
    the scores entry says what has changed since (`reconsider`)."""

    def setUp(self):
        super().setUp()
        self.data = self.save(make_data([{"priority": "high"}, {"priority": "low"},
                                         {"priority": "medium"}, {"status": "shipped"}]))

    def event(self, item_id, frm, to, source="manual-change", proposed=None, reason="why"):
        return prioritize.add_event(self.path, source=source, item_id=item_id, item_name="x",
                                    frm=frm, proposed=proposed, to=to, reason=reason, now=NOW)

    def propose(self, *entries):
        return prioritize.build_proposal(
            self.data, {"items": list(entries)}, NO_LIMITS, NOW,
            decisions=prioritize.standing_decisions(self.path, self.data))

    def test_no_learnings_no_decisions(self):
        self.assertEqual(prioritize.standing_decisions(self.path, self.data), {})
        p = self.propose(flat("BL-001", 1), flat("BL-002", 9), flat("BL-003", 5))
        self.assertEqual(p["held"], [])
        self.assertEqual([c["id"] for c in p["changes"]], ["BL-002", "BL-001"])
        self.assertTrue(all(c["reverses"] is None and c["reconsider"] == ""
                            for c in p["changes"]))

    def test_decision_is_the_latest_event_that_matches_the_current_level(self):
        self.event("BL-001", "high", "high", source="proposal-rejected", proposed="low",
                   reason="Users ask for it.")
        self.event("BL-002", "medium", "low", reason="")
        self.event("BL-003", "low", "high")          # the item has since moved on to medium
        self.event("BL-004", "low", "high")          # shipped: not ranked, so no decision
        self.assertEqual(prioritize.standing_decisions(self.path, self.data), {
            "BL-001": {"event": "L-001", "at": NOW, "source": "proposal-rejected",
                       "level": "high", "reason": "Users ask for it."},
            "BL-002": {"event": "L-002", "at": NOW, "source": "manual-change",
                       "level": "low", "reason": ""},
        })

    def test_a_later_event_replaces_an_earlier_one(self):
        self.event("BL-001", "low", "high")
        self.event("BL-001", "high", "medium")       # latest says medium; the item is at high
        self.assertEqual(prioritize.standing_decisions(self.path, self.data), {})

    def test_distilled_events_still_stand(self):
        self.event("BL-001", "low", "high")
        prioritize.add_principle(self.path, "rule", ["L-001"], now=NOW)
        self.assertEqual(list(prioritize.standing_decisions(self.path, self.data)), ["BL-001"])

    def test_held_item_is_not_proposed(self):
        self.event("BL-001", "low", "high", reason="Users ask for it.")
        p = self.propose(flat("BL-001", 1, "Nobody needs it."), flat("BL-002", 9),
                         flat("BL-003", 5))
        self.assertEqual([c["id"] for c in p["changes"]], ["BL-002"])
        self.assertEqual(p["held"], [{
            "id": "BL-001", "name": "Item 1", "priority": "high", "wouldBe": "low",
            "score": 1.0, "rationale": "Nobody needs it.",
            "liftedBy": None, "capped": False, "floored": False,
            "decision": {"event": "L-001", "at": NOW, "source": "manual-change",
                         "level": "high", "reason": "Users ask for it."}}])
        # The spread counts the held item where it stays.
        self.assertEqual(p["before"], {"critical": 0, "high": 1, "medium": 1, "low": 1})
        self.assertEqual(p["after"], {"critical": 1, "high": 1, "medium": 1, "low": 0})
        self.assertEqual(sum(p["after"].values()), p["openCount"])

    def test_scores_that_agree_with_the_decision_are_simply_unchanged(self):
        self.event("BL-001", "low", "high")
        p = self.propose(flat("BL-001", 7), flat("BL-002", 1), flat("BL-003", 5))
        self.assertEqual((p["held"], p["changes"]), ([], []))

    def test_reconsider_reopens_the_decision(self):
        self.event("BL-001", "low", "high", reason="Users ask for it.")
        entry = dict(flat("BL-001", 1), reconsider="  The goals dropped the consumer plan.  ")
        p = self.propose(entry, flat("BL-002", 1), flat("BL-003", 5))
        self.assertEqual(p["held"], [])
        c = change(p, "BL-001")
        self.assertEqual((c["from"], c["to"]), ("high", "low"))
        self.assertEqual(c["reconsider"], "The goals dropped the consumer plan.")
        self.assertEqual(c["reverses"], {"event": "L-001", "at": NOW, "source": "manual-change",
                                         "level": "high", "reason": "Users ask for it."})

    def test_reconsider_without_a_decision_is_ignored(self):
        entry = dict(flat("BL-002", 9), reconsider="Something changed.")
        p = self.propose(flat("BL-001", 7), entry, flat("BL-003", 5))
        c = change(p, "BL-002")
        self.assertEqual((c["reverses"], c["reconsider"]), (None, ""))

    def test_reconsider_must_be_short_text(self):
        for bad in (5, ["x"], "x" * 301):
            entry = dict(flat("BL-001", 1), reconsider=bad)
            problems = prioritize.validate_scores(
                {"items": [entry, flat("BL-002", 1), flat("BL-003", 5)]}, self.data)
            self.assertEqual(problems,
                             ["BL-001: reconsider must be text of at most 300 characters"])
        for fine in (None, "", "A date came close."):
            entry = dict(flat("BL-001", 1), reconsider=fine)
            self.assertEqual(prioritize.validate_scores(
                {"items": [entry, flat("BL-002", 1), flat("BL-003", 5)]}, self.data), [])

    def test_context_lists_the_decisions(self):
        self.event("BL-001", "low", "high", reason="Users ask for it.")
        prioritize.add_principle(self.path, "rule", ["L-001"], now=NOW)
        ctx = prioritize.context(self.path, self.data)
        self.assertEqual(ctx["decisions"], [{
            "itemId": "BL-001", "event": "L-001", "at": NOW, "source": "manual-change",
            "level": "high", "reason": "Users ask for it."}])
        self.assertEqual(ctx["learnings"]["events"], [], "distilled, but the decision stands")


def _cli(*args):
    return subprocess.run([sys.executable, str(CLI), *map(str, args)],
                          capture_output=True, text=True)


class CliTest(_Tmp):
    def setUp(self):
        super().setUp()
        self.save(make_data([{}, {"deps": ["BL-001"]}, {"status": "shipped"}]))
        self.scores = self.dir.parent / "scores.json"

    def write_scores(self, entries):
        self.scores.write_text(json.dumps({"items": entries}))

    def test_context(self):
        r = _cli("prioritize-context", self.path)
        self.assertEqual(r.returncode, 0, r.stderr)
        ctx = json.loads(r.stdout)
        self.assertEqual(sorted(ctx), ["closedCount", "decisions", "defaults", "dependents",
                                       "distribution", "goals", "goalsPath", "items",
                                       "learnings", "pendingProposal"])
        self.assertEqual([i["id"] for i in ctx["items"]], ["BL-001", "BL-002"])

    def test_propose_writes_the_proposal(self):
        self.write_scores([flat("BL-001", 2), flat("BL-002", 9)])
        r = _cli("prioritize-propose", self.path, "--scores", self.scores)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.startswith("ok:"), r.stdout)
        self.assertIn("2 proposed change", r.stdout)
        p = prioritize.load_proposal(self.path)
        self.assertEqual(p["settings"], prioritize.DEFAULT_SETTINGS)
        # BL-001 blocks BL-002, so it is lifted above it; the critical cap of one
        # then pushes BL-002 down to high.
        self.assertEqual({c["id"]: c["to"] for c in p["changes"]},
                         {"BL-001": "critical", "BL-002": "high"})
        self.assertTrue(json.loads(_cli("prioritize-context", self.path).stdout)["pendingProposal"])

    def test_propose_holds_an_operator_decision(self):
        prioritize.add_event(self.path, source="proposal-rejected", item_id="BL-002",
                             item_name="Item 2", frm="medium", proposed="critical",
                             to="medium", reason="Not yet.\nWait for the pilot.", now=NOW)
        self.write_scores([flat("BL-001", 2), flat("BL-002", 9)])
        r = _cli("prioritize-propose", self.path, "--scores", self.scores)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout.splitlines()
        self.assertEqual(out[0], "ok: 1 proposed change across 2 open items, "
                                 "1 kept where the operator put it")
        self.assertEqual(out[-1], "held: BL-002 stays at medium | L-001 2026-12-05 | "
                                  "you kept it at medium | Not yet. Wait for the pilot. | "
                                  "otherwise high")
        self.assertEqual(out[3], "limits: critical at most 1, high at most 1, low at least 0")
        self.assertTrue(prioritize.load_proposal(self.path)["held"][0]["capped"])
        p = prioritize.load_proposal(self.path)
        self.assertEqual([c["id"] for c in p["changes"]], ["BL-001"])
        self.assertEqual([h["id"] for h in p["held"]], ["BL-002"])

    def test_propose_reopens_a_decision_when_told_what_changed(self):
        prioritize.add_event(self.path, source="manual-change", item_id="BL-002",
                             item_name="Item 2", frm="low", proposed=None,
                             to="medium", reason="", now=NOW)
        self.write_scores([flat("BL-001", 2),
                           dict(flat("BL-002", 9), reconsider="The pilot has started.")])
        r = _cli("prioritize-propose", self.path, "--scores", self.scores)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout.splitlines()
        self.assertEqual(out[0], "ok: 2 proposed changes across 2 open items")
        self.assertEqual(out[-1], "reverses: BL-002 medium -> high | L-001 2026-12-05 | "
                                  "you set it to medium | no reason given | "
                                  "new: The pilot has started.")
        self.assertNotIn("held:", r.stdout)

    def test_propose_flags(self):
        self.write_scores([sc("BL-001", 10, 0, 0), sc("BL-002", 0, 0, 0)])
        r = _cli("prioritize-propose", self.path, "--scores", self.scores,
                 "--critical-max", 100, "--high-max", 100, "--low-min", 0, "--weights", "1,0,0")
        self.assertEqual(r.returncode, 0, r.stderr)
        p = prioritize.load_proposal(self.path)
        self.assertEqual(p["settings"], {"criticalMaxPct": 100, "highMaxPct": 100, "lowMinPct": 0,
                                         "weights": {"goalAlignment": 1, "urgency": 0,
                                                     "leverage": 0}})
        self.assertEqual({c["id"]: c["to"] for c in p["changes"]},
                         {"BL-001": "critical", "BL-002": "low"})

    def test_propose_invalid_scores_exit_1_and_write_nothing(self):
        self.write_scores([flat("BL-001", 5)])
        r = _cli("prioritize-propose", self.path, "--scores", self.scores)
        self.assertEqual(r.returncode, 1)
        self.assertIn("BL-002", r.stderr)
        self.assertFalse(prioritize.proposal_path(self.path).exists())

    def test_propose_bad_inputs(self):
        self.write_scores([flat("BL-001", 5), flat("BL-002", 5)])
        for extra in (["--weights", "1,2"], ["--weights", "a,b,c"], ["--critical-max", "101"]):
            r = _cli("prioritize-propose", self.path, "--scores", self.scores, *extra)
            self.assertEqual(r.returncode, 1, extra)
            self.assertTrue(r.stderr.strip(), extra)
        self.scores.write_text("{nope")
        r = _cli("prioritize-propose", self.path, "--scores", self.scores)
        self.assertEqual(r.returncode, 1)
        r = _cli("prioritize-propose", self.path, "--scores", self.dir / "missing.json")
        self.assertEqual(r.returncode, 1)
        self.assertFalse(prioritize.proposal_path(self.path).exists())

    def test_learn(self):
        prioritize.add_event(self.path, source="manual-change", item_id="BL-001",
                             item_name="x", frm="low", proposed=None, to="high",
                             reason="r", now=NOW)
        r = _cli("prioritize-learn", self.path, "--principle", "Blockers first.",
                 "--from", "L-001")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "P-001")
        learn = prioritize.load_learnings(self.path)
        self.assertEqual(learn["principles"][0]["text"], "Blockers first.")
        self.assertTrue(learn["events"][0]["distilled"])
        r = _cli("prioritize-learn", self.path, "--principle", "x", "--from", "L-001,L-009")
        self.assertEqual(r.returncode, 1)
        self.assertIn("L-009", r.stderr)
        r = _cli("prioritize-learn", self.path, "--principle", "No events behind this one.")
        self.assertEqual(r.stdout.strip(), "P-002")


if __name__ == "__main__":
    unittest.main()
