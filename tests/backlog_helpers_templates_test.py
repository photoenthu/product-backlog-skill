# tests/backlog_helpers_templates_test.py
"""Contract tests: the backlog-helpers template scripts against the real CLI.

templates/backlog-helpers/ ships skills that users copy into their own project.
Two of them bundle scripts that drive (apply_groom.py) or read (preflight.py)
a backlog built by skills/new-product-backlog/scripts/backlog.py. Nothing else
in the suite exercises that seam, so a renamed CLI flag or a changed JSON shape
would break the templates silently. These tests run both scripts end to end
against a temp backlog built by the real CLI. Pure stdlib.
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "skills" / "new-product-backlog" / "scripts" / "backlog.py"
HELPERS = ROOT / "templates" / "backlog-helpers" / ".claude" / "skills"
GROOM = HELPERS / "backlog-analyzer" / "scripts" / "apply_groom.py"
PREFLIGHT = HELPERS / "master-backlog-executor" / "scripts" / "preflight.py"


def _run(script, *args):
    return subprocess.run([sys.executable, str(script), *map(str, args)],
                          capture_output=True, text=True)


class _Backlog(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.path = Path(self._dir.name) / "product-backlog.json"

    def tearDown(self):
        self._dir.cleanup()

    def add(self, *args):
        r = _run(CLI, "add", self.path, *args, "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)["id"]

    def get(self, item_id):
        r = _run(CLI, "get", self.path, item_id)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)


class ApplyGroomTest(_Backlog):
    def groom(self, item_id, *args):
        return _run(GROOM, CLI, self.path, item_id, *args)

    def test_revise_appends_note_and_keeps_artifacts(self):
        bid = self.add("--name", "A", "--notes", "first note", "--artifact", "plan=docs/p.md")
        r = self.groom(bid, "revise", "--note", "scope narrowed", "--priority", "high")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("ok:", r.stdout)
        item = self.get(bid)
        self.assertEqual(item["priority"], "high")
        self.assertTrue(item["notes"].startswith("first note\nGroomed "))
        self.assertIn("scope narrowed", item["notes"])
        self.assertEqual(item["artifacts"], [{"label": "plan", "url": "docs/p.md"}])

    def test_done_ships_and_merges_artifacts(self):
        bid = self.add("--name", "A", "--artifact", "plan=docs/p.md")
        r = self.groom(bid, "done", "--note", "built in abc123", "--artifact", "commit=abc123")
        self.assertEqual(r.returncode, 0, r.stderr)
        item = self.get(bid)
        self.assertEqual(item["status"], "shipped")
        self.assertEqual([a["label"] for a in item["artifacts"]], ["plan", "commit"])

    def test_retire_discards(self):
        bid = self.add("--name", "A")
        r = self.groom(bid, "retire", "--note", "obsolete")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.get(bid)["status"], "discarded")

    def test_retire_refuses_while_an_open_item_depends_on_it(self):
        base = self.add("--name", "base")
        dep = self.add("--name", "dep", "--depends", base)
        r = self.groom(base, "retire", "--note", "obsolete")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(dep, r.stderr)
        self.assertNotEqual(self.get(base)["status"], "discarded")

    def test_print_only_writes_nothing(self):
        bid = self.add("--name", "A")
        before = self.path.read_text()
        r = self.groom(bid, "revise", "--note", "x", "--print-only")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.startswith("edit "))
        self.assertEqual(self.path.read_text(), before)


class PreflightTest(_Backlog):
    def gate(self, *ids):
        return _run(PREFLIGHT, self.path, *ids)

    def test_orders_in_batch_dependencies_first(self):
        a = self.add("--name", "A")
        b = self.add("--name", "B", "--depends", a)
        r = self.gate(b, a)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"RUN_ORDER: {a} {b}", r.stdout)

    def test_skips_shipped(self):
        a = self.add("--name", "A", "--status", "shipped")
        b = self.add("--name", "B")
        r = self.gate(a, b)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn(f"SKIPPED (already shipped): {a}", r.stdout)

    def test_declines_missing_embargoed_and_unmet_dependency(self):
        base = self.add("--name", "base")
        embargoed = self.add("--name", "E", "--dnbb", "2999-01-01")
        blocked = self.add("--name", "B", "--depends", base)
        for item_id, reason in (("BL-999", "MISSING"),
                                (embargoed, "EMBARGOED"),
                                (blocked, "UNFULFILLED")):
            r = self.gate(item_id)
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertIn(reason, r.stdout)


class AutoPrioritizeContractTest(_Backlog):
    """The auto-prioritize template skill has no script of its own: it drives
    three CLI subcommands and reads their JSON. This pins the shapes it relies
    on, end to end, against a backlog built by the real CLI."""

    def test_context_then_propose(self):
        a = self.add("--name", "Foundation")
        b = self.add("--name", "Feature", "--depends", a, "--priority", "low")
        self.add("--name", "Old", "--status", "shipped")

        r = _run(CLI, "prioritize-context", self.path)
        self.assertEqual(r.returncode, 0, r.stderr)
        ctx = json.loads(r.stdout)
        for key in ("goals", "goalsPath", "items", "dependents", "distribution",
                    "closedCount", "learnings", "decisions", "pendingProposal", "defaults"):
            self.assertIn(key, ctx)
        self.assertEqual([i["id"] for i in ctx["items"]], [a, b])
        self.assertEqual(ctx["dependents"], {a: [b]})
        self.assertEqual(set(ctx["learnings"]), {"principles", "events"})
        self.assertEqual(ctx["goals"], "")

        scores = Path(self._dir.name) / "scores.json"
        scores.write_text(json.dumps({"items": [
            {"id": i["id"], "goalAlignment": 9, "urgency": 8, "leverage": 7,
             "rationale": "Needed for the launch goal."} for i in ctx["items"]]}))
        r = _run(CLI, "prioritize-propose", self.path, "--scores", scores,
                 "--critical-max", 10, "--high-max", 25, "--low-min", 20, "--weights", "5,3,2")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.startswith("ok:"), r.stdout)

        proposal = json.loads(
            (self.path.parent / "auto-prioritize" / "proposal.json").read_text())
        self.assertEqual(set(proposal), {"version", "generatedAt", "settings", "openCount",
                                         "limits", "before", "after", "changes",
                                         "unchanged", "held"})
        self.assertEqual(set(proposal["limits"]), {"criticalMax", "highMax", "lowMin"})
        self.assertTrue(r.stdout.splitlines()[3].startswith("limits: critical at most "))
        self.assertTrue(proposal["changes"])
        for change in proposal["changes"]:
            self.assertEqual(set(change), {"id", "name", "from", "to", "score",
                                           "effectiveScore", "scores", "rationale",
                                           "liftedBy", "capped", "floored",
                                           "reverses", "reconsider"})
        self.assertEqual((self.path.parent / "auto-prioritize" / ".gitignore").read_text(),
                         "proposal.json\n")
        # The skill never changes a priority: the backlog is untouched.
        self.assertEqual(self.get(b)["priority"], "low")

    def _decided_low(self):
        a = self.add("--name", "Kept low on purpose", "--priority", "low")
        learnings = self.path.parent / "auto-prioritize" / "learnings.json"
        learnings.parent.mkdir(parents=True)
        learnings.write_text(json.dumps({
            "version": 1, "counters": {"event": 1, "principle": 0}, "principles": [],
            "events": [{"id": "L-001", "at": "2026-11-02T09:00:00-05:00",
                        "source": "manual-change", "itemId": a, "itemName": "Kept low on purpose",
                        "from": "high", "proposed": None, "to": "low",
                        "reason": "Nobody asked for it.", "distilled": True}]}))
        return a

    def _propose(self, entry):
        scores = Path(self._dir.name) / "scores.json"
        scores.write_text(json.dumps({"items": [entry]}))
        r = _run(CLI, "prioritize-propose", self.path, "--scores", scores)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.splitlines()

    def test_an_operator_decision_is_held(self):
        """SKILL.md: the operator's decision on an item stands, in code. Pin the
        `decisions` the skill reads and the `held:` line it reports from."""
        a = self._decided_low()
        ctx = json.loads(_run(CLI, "prioritize-context", self.path).stdout)
        self.assertEqual(ctx["decisions"], [{
            "itemId": a, "event": "L-001", "at": "2026-11-02T09:00:00-05:00",
            "source": "manual-change", "level": "low", "reason": "Nobody asked for it."}])
        out = self._propose({"id": a, "goalAlignment": 9, "urgency": 9, "leverage": 9,
                             "rationale": "Core."})
        self.assertEqual(out[0], "ok: 0 proposed changes across 1 open items, "
                                 "1 kept where the operator put it")
        self.assertEqual(out[-1], f"held: {a} stays at low | L-001 2026-11-02 | "
                                  "you set it to low | Nobody asked for it. | "
                                  "otherwise critical")
        self.assertEqual(self.get(a)["priority"], "low")

    def test_reconsider_reopens_an_operator_decision(self):
        a = self._decided_low()
        out = self._propose({"id": a, "goalAlignment": 9, "urgency": 9, "leverage": 9,
                             "rationale": "Core.", "reconsider": "Two customers asked."})
        self.assertEqual(out[0], "ok: 1 proposed change across 1 open items")
        self.assertEqual(out[-1], f"reverses: {a} low -> critical | L-001 2026-11-02 | "
                                  "you set it to low | Nobody asked for it. | "
                                  "new: Two customers asked.")

    def test_learn(self):
        r = _run(CLI, "prioritize-learn", self.path, "--principle", "Security stays high.")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "P-001")


if __name__ == "__main__":
    unittest.main()
