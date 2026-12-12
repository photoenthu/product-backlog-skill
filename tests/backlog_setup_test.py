# tests/backlog_setup_test.py
"""Tests for skills/backlog-setup/scripts/setup.py.

Each test copies the parts of this checkout setup.py needs into a temp "fake repo",
so a test can change a template without touching the real one, and runs setup.py
from there with HOME pointed at a temp folder. Destination projects are temp git repos.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PARTS = ("skills/backlog-setup", "skills/new-product-backlog", "templates", ".claude-plugin")
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}


def _ignore(_dir, names):
    return [n for n in names if n in ("__pycache__", ".DS_Store")]


def make_repo(dst):
    for rel in PARTS:
        shutil.copytree(ROOT / rel, dst / rel, ignore=_ignore)
    return dst


class _Setup(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.home = self.tmp / "home"
        self.home.mkdir()
        loc = self.repo_location()
        loc.parent.mkdir(parents=True, exist_ok=True)
        self.repo = make_repo(loc)
        self.proj = self.tmp / "proj"
        self.proj.mkdir()
        self.git("init", "-q", "-b", "main")
        self.skill_names = sorted(
            p.name for p in (self.repo / "templates/backlog-helpers/.claude/skills").iterdir()
            if (p / "SKILL.md").is_file())

    def repo_location(self):
        return self.tmp / "repo"

    def git(self, *args):
        env = dict(os.environ, HOME=str(self.home), **GIT_ENV)
        return subprocess.run(["git", "-C", str(self.proj), *args], env=env,
                              capture_output=True, text=True, check=True).stdout

    def run_setup(self, *args, stdin=None, check=True):
        env = dict(os.environ, HOME=str(self.home))
        r = subprocess.run(
            [sys.executable, str(self.repo / "skills/backlog-setup/scripts/setup.py"), *args],
            input=stdin, capture_output=True, text=True, env=env)
        if check and r.returncode != 0:
            self.fail(f"setup.py {' '.join(args)} failed: {r.stderr}")
        return r

    def inspect(self):
        return json.loads(self.run_setup("inspect", str(self.proj)).stdout)

    def install(self, *skills):
        args = ["install", str(self.proj)]
        for s in skills:
            args += ["--skill", s]
        return json.loads(self.run_setup(*args).stdout)

    def skill(self, name):
        return next(s for s in self.inspect()["skills"] if s["name"] == name)

    def tpl(self, name):
        return self.repo / "templates/backlog-helpers/.claude/skills" / name

    def local(self, name):
        return self.proj / ".claude/skills" / name

    def append(self, path, text):
        with open(path, "a", encoding="utf-8") as f:
            f.write(text)


class SkillStateTest(_Setup):
    S = "pr-from-backlog"

    def test_empty_project_every_skill_missing(self):
        out = self.inspect()
        self.assertEqual([s["name"] for s in out["skills"]], self.skill_names)
        self.assertEqual({s["state"] for s in out["skills"]}, {"missing"})
        self.assertFalse(out["record"]["exists"])
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_fresh_install_makes_every_skill_current_and_recorded(self):
        out = self.install()
        self.assertEqual(len([c for c in out["changed"] if c.startswith("copied skill")]), 7)
        for s in self.inspect()["skills"]:
            self.assertEqual((s["state"], s["recorded"]), ("current", True), s["name"])
        rec = json.loads((self.proj / ".claude/backlog-helpers.lock.json").read_text())
        self.assertEqual(rec["schema"], 1)
        self.assertEqual(rec["skills"][self.S]["how"], "copied")
        self.assertEqual(rec["skills"][self.S]["local"], rec["skills"][self.S]["template"])

    def test_second_install_writes_nothing(self):
        self.install()
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "setup")
        lock = self.proj / ".claude/backlog-helpers.lock.json"
        before = lock.stat().st_mtime_ns
        out = self.install()
        self.assertEqual(out, {"changed": [], "skipped": []})
        self.assertEqual(lock.stat().st_mtime_ns, before)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_unrecorded_identical_copy_is_current_and_install_records_it(self):
        shutil.copytree(self.tpl(self.S), self.local(self.S))
        s = self.skill(self.S)
        self.assertEqual((s["state"], s["recorded"]), ("current", False))
        self.install(self.S)
        self.assertTrue(self.skill(self.S)["recorded"])

    def test_unrecorded_differing_copy_needs_review(self):
        shutil.copytree(self.tpl(self.S), self.local(self.S))
        self.append(self.local(self.S) / "SKILL.md", "\nproject note\n")
        s = self.skill(self.S)
        self.assertEqual((s["state"], s["reason"]), ("review", "unrecorded"))

    def test_record_after_review_makes_it_kept(self):
        shutil.copytree(self.tpl(self.S), self.local(self.S))
        self.append(self.local(self.S) / "SKILL.md", "\nproject note\n")
        out = json.loads(self.run_setup("record", str(self.proj), "--skill", self.S).stdout)
        self.assertEqual(out, {"recorded": self.S, "how": "reviewed"})
        s = self.skill(self.S)
        self.assertEqual((s["state"], s["recorded"]), ("kept", True))

    def test_pristine_copy_of_older_template_is_outdated_and_replaced(self):
        self.install()
        (self.local(self.S) / "scripts").mkdir()
        (self.local(self.S) / "scripts/gate.py").write_text("local only\n")
        self.append(self.tpl(self.S) / "SKILL.md", "\nnew template step\n")
        s = self.skill(self.S)
        self.assertEqual(s["state"], "outdated")
        self.assertEqual(s["localOnly"], ["scripts/gate.py"])
        out = self.install()
        self.assertIn(f"updated skill {self.S}", out["changed"])
        self.assertEqual((self.local(self.S) / "SKILL.md").read_text(),
                         (self.tpl(self.S) / "SKILL.md").read_text())
        self.assertEqual((self.local(self.S) / "scripts/gate.py").read_text(), "local only\n")
        self.assertEqual(self.skill(self.S)["state"], "current")

    def test_reviewed_copy_with_changed_template_needs_review(self):
        self.install()
        self.append(self.local(self.S) / "SKILL.md", "\nproject note\n")
        self.run_setup("record", str(self.proj), "--skill", self.S)
        self.append(self.tpl(self.S) / "SKILL.md", "\nnew template step\n")
        s = self.skill(self.S)
        self.assertEqual((s["state"], s["reason"]), ("review", "template-changed"))

    def test_edit_with_unchanged_template_is_kept_and_rerecorded(self):
        self.install()
        self.append(self.local(self.S) / "SKILL.md", "\nproject note\n")
        s = self.skill(self.S)
        self.assertEqual((s["state"], s["editedSinceRecord"], s["recorded"]), ("kept", True, False))
        out = self.install()
        self.assertIn(f"recorded skill {self.S}", out["changed"])
        s = self.skill(self.S)
        self.assertEqual((s["state"], s["editedSinceRecord"], s["recorded"]), ("kept", False, True))

    def test_edit_and_changed_template_needs_review(self):
        self.install()
        self.append(self.local(self.S) / "SKILL.md", "\nproject note\n")
        self.append(self.tpl(self.S) / "SKILL.md", "\nnew template step\n")
        s = self.skill(self.S)
        self.assertEqual((s["state"], s["reason"]), ("review", "edited-and-template-changed"))

    def test_deleted_skill_md_is_missing(self):
        self.install()
        (self.local(self.S) / "SKILL.md").unlink()
        self.assertEqual(self.skill(self.S)["state"], "missing")

    def test_install_skips_review_skill_and_refuses_it_by_name(self):
        self.install()
        self.append(self.local(self.S) / "SKILL.md", "\nproject note\n")
        self.append(self.tpl(self.S) / "SKILL.md", "\nnew template step\n")
        mine = (self.local(self.S) / "SKILL.md").read_text()
        r = self.run_setup("install", str(self.proj), "--skill", self.S, check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("needs review", r.stderr)
        out = self.install()
        self.assertEqual(out["skipped"], [{"name": self.S, "reason": "edited-and-template-changed"}])
        self.assertEqual((self.local(self.S) / "SKILL.md").read_text(), mine)

    def test_unknown_skill_refused(self):
        r = self.run_setup("install", str(self.proj), "--skill", "nope", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("unknown skill", r.stderr)

    def test_record_refuses_a_missing_skill(self):
        r = self.run_setup("record", str(self.proj), "--skill", self.S, check=False)
        self.assertEqual(r.returncode, 1)

    def test_not_a_git_repository(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        r = self.run_setup("inspect", str(plain), check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("not a git repository", r.stderr)


if __name__ == "__main__":
    unittest.main()
