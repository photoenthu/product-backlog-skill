"""A whole factory day beside another session's work: selection, a groom, a
triage, the operator's review and the launcher's commits never touch
another session's staged, unstaged or untracked files. A fake runner
answers every run; no real run is ever started, and the machine folder and
HOME are temporary."""
import copy
import os
import subprocess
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
import factory_intake as intake  # noqa: E402
import factory_machine as machine  # noqa: E402
import factory_stages as stages  # noqa: E402
import factory_store as store  # noqa: E402
import prioritize  # noqa: E402

DAY = datetime(2026, 12, 18, 0, 5, 0, tzinfo=timezone.utc)
SCORES = ("selfContained", "narrow", "unambiguous", "checkable")


def good(structured):
    return {"exitCode": 0, "timedOut": False, "durationMs": 5, "error": None, "stderr": "",
            "result": {"type": "result", "subtype": "success", "is_error": False,
                       "result": "done", "total_cost_usd": 0.01, "modelUsage": {}},
            "structured": structured, "meter": None, "firstMeter": None, "violation": None,
            "tooLarge": False}


GROOM = {"verdict": "stands", "summary": "Still needed.",
         "evidence": [{"kind": "file", "ref": "src/app.py", "note": "nothing here yet"}],
         "brief": {"acceptance": ["It works."], "notInScope": ["Other things."],
                   "paths": ["src/app.py"], "check": "Run it.", "size": "small"}}
TRIAGE = {"scores": {k: 2 for k in SCORES}, "reasons": {k: f"{k} holds." for k in SCORES},
          "evaluated": True, "couldNotCheck": [], "questions": [], "taskType": "feature",
          "complexity": "simple"}


class FullDayIsolationTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        tmp = Path(self._dir.name).resolve()
        self._env = {k: os.environ.get(k) for k in (machine.ENV, "HOME")}
        os.environ[machine.ENV] = str(tmp / "machine")
        (tmp / "home").mkdir()
        os.environ["HOME"] = str(tmp / "home")
        self.root = tmp / "repo"
        (self.root / "src").mkdir(parents=True)
        (self.root / "src" / "app.py").write_text("print('app')\n")
        self.path = self.root / "docs" / "backlog" / "product-backlog.json"
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "factory@example.com")
        self.git("config", "user.name", "Factory Test")
        self.git("config", "commit.gpgsign", "false")
        self.runs = []
        core.init(self.path)
        data = core.load(self.path)
        for name, priority in (("Export the report", "high"), ("Fix the login", "critical")):
            core.add_item(data, name=name, description=f"{name}. Details.", priority=priority)
        core.save(self.path, data)
        cfg = store.load_config(self.path)
        cfg.update(enabled=True, probe=dict(cfg["probe"], enabled=False))
        cfg["stages"]["select"].update(mode="on", perDay=1)
        cfg["stages"]["groom"]["mode"] = "on"
        cfg["stages"]["triage"]["mode"] = "report"
        store.save_config(self.path, cfg)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        # Another session's work in the same tree.
        (self.root / "other_staged.txt").write_text("staged by another session\n")
        self.git("add", "other_staged.txt")
        (self.root / "src" / "app.py").write_text("print('app')\n# unstaged edit\n")
        (self.root / "scratch.txt").write_text("untracked\n")
        self.other = self.other_session()

    def tearDown(self):
        for key, value in self._env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._dir.cleanup()

    def git(self, *args):
        r = subprocess.run(["git", "-C", str(self.root), *args], capture_output=True,
                           text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def other_session(self):
        return (self.git("status", "--porcelain", "--", "other_staged.txt", "src/app.py",
                         "scratch.txt"),
                self.git("diff", "--cached", "--name-only"),
                self.git("diff", "--", "src/app.py"),
                (self.root / "other_staged.txt").read_text(),
                (self.root / "scratch.txt").read_text())

    def runner(self, spec, on_start=None, on_heartbeat=None):
        self.runs.append(Path(spec["resultPath"]).parent.name)
        return good(copy.deepcopy(GROOM if spec["jsonSchema"] is stages.GROOM_SCHEMA
                                  else TRIAGE))

    def tick(self, now):
        result = factory.tick(self.path, runner=self.runner, now=now)
        self.assertEqual(self.other_session(), self.other, f"after the tick at {now}")
        return result

    def touched(self, since):
        """Every path the commits after `since` touched."""
        out = self.git("log", "--format=", "--name-only", f"{since}..HEAD")
        return {line for line in out.splitlines() if line}

    def stage_of(self, item_id):
        return (core.get_item(core.load(self.path), item_id).get("factory") or {}).get("stage")

    def test_a_whole_day_leaves_another_sessions_files_alone(self):
        base = self.git("rev-parse", "HEAD").strip()
        seen, now = [], DAY
        for _ in range(8):
            self.tick(now)
            seen.append(self.stage_of("BL-002"))
            now += timedelta(minutes=10)
            if seen[-1] == "decide":
                break
        self.assertEqual(self.stage_of("BL-001"), None)          # perDay 1: the critical one
        self.assertIn("triage", seen)                             # groomed, then triaged
        self.assertEqual(seen[-1], "decide")                      # triage report: a card

        entry = core.get_item(core.load(self.path), "BL-002")["factory"]
        with core.write_lock(self.path):
            done = intake.review(self.path, "BL-002", "accept", now, "cli",
                                 since=entry["stageSince"])
        factory._commit(self.path.resolve(), [done["line"]])
        self.assertEqual(self.other_session(), self.other, "after the review")
        self.assertEqual(self.stage_of("BL-002"), "build")

        subjects = self.git("log", "--format=%s", f"{base}..HEAD").splitlines()
        self.assertTrue(any("selected" in s for s in subjects), subjects)
        self.assertTrue(any("BL-002" in s and "accept" in s for s in subjects), subjects)
        owned = {Path(p).resolve().relative_to(self.root).as_posix()
                 for p in prioritize.owned_paths(self.path)}
        touched = self.touched(base)
        self.assertTrue(touched)
        self.assertLessEqual(touched, owned)
        for name in ("other_staged.txt", "src/app.py", "scratch.txt"):
            self.assertNotIn(name, touched)


if __name__ == "__main__":
    unittest.main()
