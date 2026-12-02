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


if __name__ == "__main__":
    unittest.main()
