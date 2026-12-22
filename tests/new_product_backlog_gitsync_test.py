# tests/new_product_backlog_gitsync_test.py
"""gitsync.Committer against real temporary git repositories.

The property that matters most is isolation: the operator works on `main`
alongside coding sessions, so the editor's commit must contain ONLY the files
the editor owns and must leave every other staged, unstaged or untracked change
exactly as it found it. Pure stdlib; needs `git` on PATH."""
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import core  # noqa: E402
import factory_precedents  # noqa: E402
import gitsync  # noqa: E402
import prioritize  # noqa: E402


def git(cwd, *args, check=True):
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    if check and r.returncode:
        raise AssertionError(f"git {' '.join(args)} failed: {r.stderr}")
    return r.stdout


class _Repo(unittest.TestCase):
    delay = 3600.0          # tests flush by hand unless they say otherwise

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name).resolve()
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "config", "user.email", "editor@example.com")
        git(self.root, "config", "user.name", "Editor Test")
        git(self.root, "config", "commit.gpgsign", "false")
        # Pin hooks to this repo so a global core.hooksPath can't interfere.
        git(self.root, "config", "core.hooksPath", str(self.root / ".git" / "hooks"))
        (self.root / "src").mkdir()
        (self.root / "src" / "a.py").write_text("one\n")
        (self.root / "src" / "b.py").write_text("one\n")
        self.path = self.root / "docs" / "backlog" / "product-backlog.json"
        core.init(self.path)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "base")
        self.c = self.make()

    def make(self, **kw):
        kw.setdefault("delay", self.delay)
        return gitsync.Committer(self.path.parent, prioritize.owned_paths(self.path), **kw)

    def tearDown(self):
        self.c.close()
        self._dir.cleanup()

    def edit_backlog(self, name="Item"):
        data = core.load(self.path)
        core.add_item(data, name=name)
        core.save(self.path, data)

    def commits(self):
        return int(git(self.root, "rev-list", "--count", "HEAD").strip())

    def head_files(self):
        return sorted(git(self.root, "show", "--name-only", "--format=", "HEAD").split())

    def head_message(self):
        return git(self.root, "log", "-1", "--format=%B").strip()

    def porcelain(self):
        return sorted(git(self.root, "status", "--porcelain", "--untracked-files=all").splitlines())


class IsolationTest(_Repo):
    def test_only_owned_files_are_committed(self):
        # A coding session mid-flight on the same branch.
        (self.root / "src" / "a.py").write_text("two\n")
        git(self.root, "add", "src/a.py")                    # staged
        (self.root / "src" / "b.py").write_text("two\n")     # modified, unstaged
        (self.root / "src" / "c.py").write_text("new\n")     # untracked
        # The editor writes.
        self.edit_backlog()
        prioritize.write_goals(self.path, "Ship it.")
        self.c.note("BL-001: added")
        status = self.c.flush()

        self.assertEqual(status["state"], "clean", status)
        self.assertEqual(self.commits(), 2)
        self.assertEqual(self.head_files(), ["docs/backlog/outcome-goals.md",
                                             "docs/backlog/product-backlog.json"])
        self.assertEqual(self.porcelain(), [" M src/b.py", "?? src/c.py", "M  src/a.py"])
        # The session's staged content is still exactly what it staged.
        self.assertEqual(git(self.root, "diff", "--cached", "--name-only").split(), ["src/a.py"])

    def test_untracked_owned_file_is_added(self):
        prioritize.write_goals(self.path, "Goal.")
        self.c.note("outcome goals updated")
        self.c.flush()
        self.assertIn("docs/backlog/outcome-goals.md", git(self.root, "ls-files"))
        self.assertEqual(self.porcelain(), [])

    def test_ignored_owned_file_is_skipped(self):
        (self.root / ".gitignore").write_text("docs/backlog/outcome-goals.md\n")
        git(self.root, "add", ".gitignore")
        git(self.root, "commit", "-q", "-m", "ignore goals")
        prioritize.write_goals(self.path, "Goal.")
        self.edit_backlog()
        self.c.note("BL-001: added")
        self.assertEqual(self.c.flush()["state"], "clean")
        self.assertEqual(self.head_files(), ["docs/backlog/product-backlog.json"])
        self.assertNotIn("outcome-goals.md", git(self.root, "ls-files"))

    def test_proposal_is_never_committed_but_its_gitignore_is(self):
        data = core.load(self.path)
        core.add_item(data, name="A")
        core.save(self.path, data)
        prioritize.save_proposal(self.path, prioritize.build_proposal(
            data, {"items": [{"id": "BL-001", "goalAlignment": 9, "urgency": 9,
                              "leverage": 9, "rationale": "r"}]}))
        self.c.note("BL-001: added")
        self.c.flush()
        tracked = git(self.root, "ls-files")
        self.assertIn("docs/backlog/auto-prioritize/.gitignore", tracked)
        self.assertNotIn("proposal.json", tracked)
        self.assertTrue(prioritize.proposal_path(self.path).exists())
        self.assertEqual(self.porcelain(), [], "a pending proposal must not dirty the tree")

    def test_the_precedents_file_is_committed(self):
        doc = factory_precedents.load(self.path)
        factory_precedents.add(self.path, doc, "BL-001", "Which format?", "CSV.", None,
                               datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc))
        self.c.note("precedent D-001 recorded")
        self.assertEqual(self.c.flush()["state"], "clean")
        self.assertEqual(self.head_files(), ["docs/backlog/factory/.gitignore",
                                             "docs/backlog/factory/precedents.json"])
        self.assertEqual(self.porcelain(), [])


class MessageTest(_Repo):
    def test_build_message(self):
        self.assertEqual(gitsync.build_message(["BL-001: added"]),
                         ("chore(backlog): BL-001: added", ""))
        self.assertEqual(gitsync.build_message(["a", "b", "a", "c"]),
                         ("chore(backlog): 3 edits in the editor", "a\nb\nc"))

    def test_the_factorys_own_lines_are_not_called_edits_in_the_editor(self):
        # The hand trial: three "factory: ..." lines after a merge were
        # committed as "3 edits in the editor", though no editor ran.
        lines = ["factory: BL-001 merged", "factory: BL-002 pull request #6 opened",
                 "factory: BL-003 merge -> build"]
        self.assertEqual(gitsync.build_message(lines),
                         ("chore(backlog): factory: 3 changes", "\n".join(lines)))
        mixed = ["BL-004: edited", "factory: BL-001 merged"]
        self.assertEqual(gitsync.build_message(mixed),
                         ("chore(backlog): 2 edits in the editor", "\n".join(mixed)))
        self.assertEqual(gitsync.build_message(["factory: BL-001 merged"]),
                         ("chore(backlog): factory: BL-001 merged", ""))

    def test_single_line_commit(self):
        self.edit_backlog()
        self.c.note("BL-001: added")
        self.c.flush()
        self.assertEqual(self.head_message(), "chore(backlog): BL-001: added")

    def test_batched_commit(self):
        self.edit_backlog("A")
        self.c.note("BL-001: added")
        self.edit_backlog("B")
        self.c.note("BL-002: added")
        self.c.note("BL-002: added")
        self.c.flush()
        self.assertEqual(self.commits(), 2, "one sitting is one commit")
        self.assertEqual(self.head_message(),
                         "chore(backlog): 2 edits in the editor\n\nBL-001: added\nBL-002: added")

    def test_nothing_to_commit_drops_the_lines(self):
        self.c.note("BL-001: edited")
        status = self.c.flush()
        self.assertEqual((status["state"], status["pending"]), ("clean", 0))
        self.assertEqual(self.commits(), 1)


class StatusTest(_Repo):
    def test_fields_through_a_commit(self):
        self.assertEqual(self.c.status(), {"state": "clean", "branch": "main", "commit": None,
                                           "pending": 0, "reason": None})
        self.edit_backlog()
        self.c.note("BL-001: added")
        self.assertEqual(self.c.status(), {"state": "pending", "branch": "main", "commit": None,
                                           "pending": 1, "reason": None})
        status = self.c.flush()
        self.assertEqual(status["commit"], git(self.root, "rev-parse", "--short", "HEAD").strip())
        self.assertEqual((status["state"], status["pending"]), ("clean", 0))

    def test_flush_takes_the_write_lock(self):
        self.edit_backlog()
        self.c.note("BL-001: added")
        self.assertTrue(self.c.lock.acquire(blocking=False))
        try:
            done = []
            import threading
            t = threading.Thread(target=lambda: done.append(self.c.flush()))
            t.start()
            t.join(0.3)
            self.assertTrue(t.is_alive(), "flush must wait for the server's write lock")
            self.assertEqual(self.commits(), 1)
        finally:
            self.c.lock.release()
        t.join(10)
        self.assertEqual(self.commits(), 2)


class HoldTest(_Repo):
    def held(self, word):
        self.edit_backlog()
        self.c.note("BL-001: added")
        status = self.c.flush()
        self.assertEqual(status["state"], "held", status)
        self.assertIn(word, status["reason"])
        self.assertEqual(status["pending"], 1, "the lines are kept for the retry")
        self.assertEqual(self.commits(), 1)

    def test_merge_in_progress(self):
        marker = self.root / ".git" / "MERGE_HEAD"
        marker.write_text(git(self.root, "rev-parse", "HEAD"))
        self.held("merge")
        marker.unlink()
        self.assertEqual(self.c.flush()["state"], "clean")
        self.assertEqual(self.commits(), 2)

    def test_rebase_in_progress(self):
        (self.root / ".git" / "rebase-merge").mkdir()
        self.held("rebase")

    def test_detached_head(self):
        git(self.root, "checkout", "-q", "--detach")
        self.held("detached")
        self.assertIsNone(self.c.status()["branch"])

    def test_rejecting_hook(self):
        hook = self.root / ".git" / "hooks" / "pre-commit"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\necho 'lint failed' >&2\nexit 1\n")
        hook.chmod(hook.stat().st_mode | stat.S_IXUSR)
        self.held("lint failed")
        hook.unlink()
        status = self.c.flush()
        self.assertEqual((status["state"], status["reason"]), ("clean", None))
        self.assertEqual(self.commits(), 2)

    def test_index_lock_is_retried(self):
        self.c.close()
        self.c = self.make(retry_delay=0.05)
        lock = self.root / ".git" / "index.lock"
        lock.write_text("")
        self.held("another git process")
        lock.unlink()
        deadline = time.time() + 5
        while time.time() < deadline and self.commits() < 2:
            time.sleep(0.05)
        self.assertEqual(self.commits(), 2)
        self.assertEqual(self.c.status()["state"], "clean")


class TimerTest(_Repo):
    delay = 0.05

    def test_commits_after_the_quiet_period(self):
        self.edit_backlog()
        self.c.note("BL-001: added")
        deadline = time.time() + 5
        while time.time() < deadline and self.commits() < 2:
            time.sleep(0.05)
        self.assertEqual(self.commits(), 2)
        self.assertEqual(self.porcelain(), [])


class CloseTest(_Repo):
    def test_close_flushes(self):
        self.edit_backlog()
        self.c.note("BL-001: added")
        self.c.close()
        self.assertEqual(self.commits(), 2)

    def test_note_after_close_never_arms_a_timer(self):
        self.c.close()
        self.edit_backlog()
        self.c.note("BL-001: added")
        time.sleep(0.1)
        self.assertEqual(self.commits(), 1)
        self.assertEqual(self.c.status()["pending"], 1)


class PendingTest(_Repo):
    """Whether any owned path has a change to commit, asked without committing."""

    def test_a_clean_tree_has_nothing_pending(self):
        self.assertIs(self.c.pending(), False)

    def test_an_owned_change_is_pending(self):
        self.edit_backlog()
        self.assertIs(self.c.pending(), True)
        self.assertEqual(self.commits(), 1)             # asking commits nothing

    def test_an_untracked_owned_file_is_pending(self):
        prioritize.write_goals(self.path, "Goal.")
        self.assertIs(self.c.pending(), True)

    def test_another_sessions_changes_are_not_pending(self):
        (self.root / "src" / "a.py").write_text("two\n")
        git(self.root, "add", "src/a.py")                    # staged
        (self.root / "src" / "b.py").write_text("two\n")     # modified, unstaged
        (self.root / "src" / "c.py").write_text("new\n")     # untracked
        self.assertIs(self.c.pending(), False)

    def test_git_failing_cannot_tell(self):
        with mock.patch.object(gitsync.subprocess, "run", side_effect=OSError("no git")):
            self.assertIsNone(self.c.pending())


class OffTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.path = Path(self._dir.name).resolve() / "docs" / "backlog" / "product-backlog.json"
        core.init(self.path)

    def tearDown(self):
        self._dir.cleanup()

    def test_not_a_repository(self):
        # GIT_CEILING_DIRECTORIES stops git from finding a repo above the temp dir.
        with mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": str(self.path.parent.parent.parent.parent)}):
            c = gitsync.Committer(self.path.parent, prioritize.owned_paths(self.path))
            c.note("BL-001: added")
            status = c.flush()
            c.close()
        self.assertEqual(status["state"], "off")
        self.assertIn("git", status["reason"])
        self.assertEqual(status["pending"], 0)

    def test_outside_a_git_tree_pending_cannot_tell(self):
        with mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": str(self.path.parent.parent.parent.parent)}):
            c = gitsync.Committer(self.path.parent, prioritize.owned_paths(self.path))
            self.assertIsNone(c.pending())
            c.close()

    def test_disabled_never_runs_git(self):
        with mock.patch.object(gitsync.subprocess, "run",
                               side_effect=AssertionError("git must not run")):
            c = gitsync.Committer(self.path.parent, prioritize.owned_paths(self.path),
                                  enabled=False)
            c.note("BL-001: added")
            self.assertEqual(c.flush()["state"], "off")
            self.assertEqual(c.status(), {"state": "off", "branch": None, "commit": None,
                                          "pending": 0, "reason": "auto-commit is turned off"})
            c.close()


if __name__ == "__main__":
    unittest.main()
