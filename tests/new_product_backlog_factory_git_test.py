"""factory_git: every write-side git call and every gh call of the execution
stages, on real temporary repositories. A test's remote is a local bare
repository (support.git_project) and its gh is a fake named by
BACKLOG_FACTORY_GH_BINARY (support.fake_gh). Nothing here reaches GitHub or
any network address."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))     # support

# A test process can never start the real claude: see factory_runner.NO_REAL_RUNS_ENV.
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import factory_git as fgit  # noqa: E402
import factory_runner  # noqa: E402
import factory_store as store  # noqa: E402
from support import fake_gh, fixture_git, git_project  # noqa: E402


class Project(unittest.TestCase):
    """A git_project, with the machine folder and the work root pointed at
    temporary folders."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = {"BACKLOG_FACTORY_MACHINE_DIR": os.path.join(folder.name, "machine"),
               "BACKLOG_FACTORY_WORK_DIR": os.path.join(folder.name, "work")}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.scratch = Path(os.path.realpath(folder.name))
        p = git_project(self)
        self.root, self.backlog, self.remote = p["root"], p["backlog"], p["remote"]
        self.first = fixture_git(self.root, "rev-parse", "HEAD").strip()

    def commit(self, root=None, files=None, remove=(), message="change") -> str:
        """Write `files` ({path: text}), remove `remove`, commit, and return
        the new commit."""
        root = root or self.root
        for path, text in (files or {}).items():
            full = Path(root) / path
            full.parent.mkdir(parents=True, exist_ok=True)
            full.write_text(text)
            fixture_git(root, "add", "--", path)
        for path in remove:
            fixture_git(root, "rm", "-q", "--", path)
        fixture_git(root, "commit", "-q", "-m", message)
        return fixture_git(root, "rev-parse", "HEAD").strip()

    def other_clone(self) -> Path:
        """A second clone of the remote, as another computer would be."""
        other = self.scratch / "other"
        fixture_git(self.scratch, "clone", "-q", str(self.remote), str(other))
        fixture_git(other, "config", "user.name", "Other")
        fixture_git(other, "config", "user.email", "other@example.invalid")
        return other

    def advance_remote(self, files) -> str:
        """A commit pushed to the remote from elsewhere, then fetched here."""
        other = self.other_clone()
        head = self.commit(other, files, message="upstream")
        fixture_git(other, "push", "-q", "origin", "main")
        fixture_git(self.root, "fetch", "-q", "origin")
        return head


class GuardNameTest(unittest.TestCase):
    def test_the_guard_is_the_runner_s(self):
        self.assertEqual(store.NO_REAL_RUNS_ENV, factory_runner.NO_REAL_RUNS_ENV)
        self.assertEqual(fgit.GH_ENV, "BACKLOG_FACTORY_GH_BINARY")


class ErrorTest(unittest.TestCase):
    def test_text_is_one_short_line_without_a_home_path(self):
        home = str(Path.home())
        e = fgit.GitError("other", f"fatal: '{home}/projects/x/remote.git' is not\nthere"
                          + " word" * 200)
        self.assertNotIn("\n", e.text)
        self.assertLessEqual(len(e.text), 300)
        self.assertNotIn(home, e.text)
        self.assertIn("…/remote.git", e.text)
        self.assertEqual(str(e), e.text)

    def test_a_home_alone_and_a_file_address(self):
        e = fgit.GitError("network", "in /Users/someone and file:///Users/someone/r/bare.git")
        self.assertNotIn("someone", e.text)
        self.assertIn("file://…/bare.git", e.text)

    def test_a_web_address_and_a_relative_path_stay(self):
        e = fgit.GitError("network", "unable to access 'https://github.com/o/n/': docs/a/b.md")
        self.assertIn("https://github.com/o/n/", e.text)
        self.assertIn("docs/a/b.md", e.text)

    def test_kinds(self):
        with self.assertRaises(ValueError):
            fgit.GitError("auth", "x")
        self.assertEqual(fgit.GhError("auth", "x").kind, "auth")
        self.assertTrue(issubclass(fgit.GhError, fgit.GitError))


class RunTest(Project):
    def test_stdout_and_the_environment(self):
        self.assertEqual(fgit.run(self.root, ["rev-parse", "HEAD"]).strip(), self.first)
        seen = {}

        def fake(argv, **kw):
            seen.update(kw, argv=argv)
            return subprocess.CompletedProcess(argv, 0, "out", "")

        with mock.patch.object(fgit.subprocess, "run", fake):
            self.assertEqual(fgit.run(self.root, ["status"]), "out")
        self.assertEqual(seen["argv"], ["git", "-C", str(self.root), "status"])
        self.assertEqual(seen["env"]["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual(seen["env"]["GIT_OPTIONAL_LOCKS"], "0")
        self.assertEqual(seen["env"]["PATH"], os.environ["PATH"])
        self.assertNotIn("shell", seen)

    def test_a_refusal_is_a_git_error(self):
        with self.assertRaises(fgit.GitError) as caught:
            fgit.run(self.root, ["rev-parse", "--verify", "no-such-ref"])
        self.assertEqual(caught.exception.kind, "other")
        self.assertEqual(fgit.run(self.root, ["rev-parse", "--verify", "-q", "nope"],
                                  check=False), "")

    def test_a_timeout_and_a_missing_git(self):
        def slow(argv, **kw):
            raise subprocess.TimeoutExpired(argv, kw["timeout"])

        with mock.patch.object(fgit.subprocess, "run", slow):
            with self.assertRaises(fgit.GitError) as caught:
                fgit.run(self.root, ["status"], timeout=3)
        self.assertEqual(caught.exception.kind, "timeout")

        def gone(argv, **kw):
            raise FileNotFoundError("git")

        with mock.patch.object(fgit.subprocess, "run", gone):
            with self.assertRaises(fgit.GitError) as caught:
                fgit.run(self.root, ["status"])
        self.assertEqual(caught.exception.kind, "missing")

    def test_input_reaches_git(self):
        out = fgit.run(self.root, ["hash-object", "--stdin"], input="hello\n")
        self.assertEqual(out.strip(), "ce013625030ba8dba906f756967f9e9ca394464a")


class ReadTest(Project):
    def test_identity(self):
        self.assertEqual(fgit.identity(self.root),
                         {"name": "Test", "email": "test@example.invalid"})
        fixture_git(self.root, "config", "--unset", "user.email")
        self.assertIsNone(fgit.identity(self.root))

    def test_current_branch(self):
        self.assertEqual(fgit.current_branch(self.root), "main")
        fixture_git(self.root, "checkout", "-q", "--detach")
        self.assertIsNone(fgit.current_branch(self.root))

    def test_head_of(self):
        self.assertEqual(fgit.head_of(self.root, "main"), self.first)
        self.assertEqual(fgit.head_of(self.root, "refs/remotes/origin/main"), self.first)
        self.assertIsNone(fgit.head_of(self.root, "no-such"))
        self.assertIsNone(fgit.head_of(self.root, "--all"))

    def test_ancestry_and_count(self):
        second = self.commit(files={"a.txt": "a\n"})
        third = self.commit(files={"b.txt": "b\n"})
        self.assertTrue(fgit.is_ancestor(self.root, self.first, third))
        self.assertFalse(fgit.is_ancestor(self.root, third, self.first))
        self.assertEqual(fgit.commit_count(self.root, self.first, third), 2)
        self.assertEqual(fgit.commit_count(self.root, second, third), 1)
        self.assertEqual(fgit.commit_count(self.root, third, self.first), 0)
        with self.assertRaises(fgit.GitError):
            fgit.is_ancestor(self.root, "no-such", third)


class FetchTest(Project):
    def test_fetch_base_returns_the_remote_commit(self):
        head = self.advance_remote({"up.txt": "up\n"})
        fixture_git(self.root, "update-ref", "refs/remotes/origin/main", self.first)
        self.assertEqual(fgit.fetch_base(self.root, "origin", "main"), head)
        self.assertEqual(fgit.head_of(self.root, "refs/remotes/origin/main"), head)
        self.assertEqual(fgit.head_of(self.root, "main"), self.first)   # local main as it was

    def test_a_failed_fetch_is_a_network_error(self):
        fixture_git(self.root, "remote", "add", "gone", str(self.scratch / "missing.git"))
        with self.assertRaises(fgit.GitError) as caught:
            fgit.fetch_base(self.root, "gone", "main")
        self.assertEqual(caught.exception.kind, "network")
        self.assertNotIn(str(self.scratch), caught.exception.text)

    def test_a_file_address_passes_the_guard(self):
        fixture_git(self.root, "remote", "add", "byfile", "file://" + str(self.remote))
        self.assertEqual(fgit.fetch_base(self.root, "byfile", "main"), self.first)

    def test_a_remote_that_is_not_a_local_path_is_refused_under_the_guard(self):
        fixture_git(self.root, "remote", "add", "web", "https://example.invalid/o/n.git")
        with self.assertRaises(RuntimeError):
            fgit.fetch_base(self.root, "web", "main")
        with self.assertRaises(RuntimeError):
            fgit.fetch_base(self.root, "no-such-remote", "main")
        # A push address that is not local is refused too, though the fetch one is.
        fixture_git(self.root, "remote", "set-url", "--push", "origin",
                    "git@github.com:o/n.git")
        with self.assertRaises(RuntimeError):
            fgit.push(self.root, "origin", "factory/BL-001-x")


class ChangedTest(Project):
    def test_added_modified_deleted_renamed_with_a_space(self):
        base = self.commit(files={"keep.txt": "1\n", "gone.txt": "g\n",
                                  "old name.txt": "same text, long enough to be a rename\n"})
        fixture_git(self.root, "mv", "--", "old name.txt", "new name.txt")
        head = self.commit(files={"keep.txt": "2\n", "added file.txt": "new\n"},
                           remove=["gone.txt"])
        got = sorted(fgit.changed(self.root, base, head), key=lambda c: c["path"])
        self.assertEqual(got, [
            {"path": "added file.txt", "status": "A", "old": None},
            {"path": "gone.txt", "status": "D", "old": None},
            {"path": "keep.txt", "status": "M", "old": None},
            {"path": "new name.txt", "status": "R", "old": "old name.txt"},
        ])

    def test_sizes(self):
        base = self.commit(files={"a.txt": "1\n2\n3\n"})
        (self.root / "bin.dat").write_bytes(b"\x00\x01\x02" * 10)
        fixture_git(self.root, "add", "--", "bin.dat")
        head = self.commit(files={"a.txt": "1\nTWO\n3\n4\n", "b.txt": "b\n"})
        # a.txt: 2 added, 1 deleted; b.txt: 1 added; bin.dat: one file, no lines.
        self.assertEqual(fgit.sizes(self.root, base, head), {"files": 3, "lines": 4})

    def test_diff_text_is_bounded(self):
        head = self.commit(files={"a.txt": "line\n" * 50})
        text = fgit.diff_text(self.root, self.first, head, 100_000)
        self.assertIn("+line", text)
        self.assertIsNone(fgit.diff_text(self.root, self.first, head, 100))

    def test_changed_lines(self):
        base = self.commit(files={"package.json": '{\n  "version": "1.0.0",\n  "name": "x"\n}\n'})
        head = self.commit(files={"package.json": '{\n  "version": "1.1.0",\n  "name": "x"\n}\n',
                                  "other.txt": "o\n"})
        self.assertEqual(fgit.changed_lines(self.root, base, head, "package.json"),
                         ['-  "version": "1.0.0",', '+  "version": "1.1.0",'])
        self.assertEqual(fgit.changed_lines(self.root, base, head, "README.md"), [])
        big = self.commit(files={"big.txt": "x\n" * 3000})
        self.assertEqual(len(fgit.changed_lines(self.root, head, big, "big.txt")), 2000)

    def test_exists_in_and_show(self):
        head = self.commit(files={"dir/a.txt": "hello\n"})
        self.assertTrue(fgit.exists_in(self.root, head, "dir/a.txt"))
        self.assertFalse(fgit.exists_in(self.root, self.first, "dir/a.txt"))
        self.assertEqual(fgit.show(self.root, head, "dir/a.txt", 100), b"hello\n")
        self.assertIsNone(fgit.show(self.root, head, "dir/a.txt", 3))
        self.assertIsNone(fgit.show(self.root, self.first, "dir/a.txt", 100))

    def test_a_path_that_could_escape_is_refused(self):
        for bad in ("/etc/passwd", "-p", "a/../b", "..", "a\x00b", "a\nb", "a\rb", ""):
            with self.subTest(path=bad):
                with self.assertRaises(ValueError):
                    fgit.exists_in(self.root, self.first, bad)
                with self.assertRaises(ValueError):
                    fgit.show(self.root, self.first, bad, 10)
                with self.assertRaises(ValueError):
                    fgit.changed_lines(self.root, self.first, self.first, bad)


class PushTest(Project):
    def remote_head(self, branch):
        out = fixture_git(self.remote, "for-each-ref", "--format=%(objectname)",
                          f"refs/heads/{branch}")
        return out.strip() or None

    def test_push_a_factory_branch_then_replace_it_with_a_lease(self):
        fixture_git(self.root, "checkout", "-q", "-b", "factory/BL-001-x")
        one = self.commit(files={"a.txt": "a\n"})
        fixture_git(self.root, "checkout", "-q", "main")
        fgit.push(self.root, "origin", "factory/BL-001-x")
        self.assertEqual(self.remote_head("factory/BL-001-x"), one)
        # A rebuild: the branch is replaced, against the commit pushed last.
        fixture_git(self.root, "branch", "-f", "factory/BL-001-x", self.first)
        fixture_git(self.root, "checkout", "-q", "factory/BL-001-x")
        two = self.commit(files={"b.txt": "b\n"})
        fixture_git(self.root, "checkout", "-q", "main")
        with self.assertRaises(fgit.GitError) as caught:
            fgit.push(self.root, "origin", "factory/BL-001-x")      # not a fast-forward
        self.assertEqual(caught.exception.kind, "refused")
        with self.assertRaises(fgit.GitError):
            fgit.push(self.root, "origin", "factory/BL-001-x", lease=self.first)   # stale
        self.assertEqual(self.remote_head("factory/BL-001-x"), one)
        fgit.push(self.root, "origin", "factory/BL-001-x", lease=one)
        self.assertEqual(self.remote_head("factory/BL-001-x"), two)
        self.assertIsNone(self.remote_head("main-copy"))

    def test_only_factory_branches_are_pushed(self):
        calls = []
        with mock.patch.object(fgit, "run", lambda *a, **k: calls.append(a)):
            for bad in ("main", "feature/x", "factory", "factoryx/y", "-factory/x"):
                with self.subTest(branch=bad):
                    with self.assertRaises(ValueError):
                        fgit.push(self.root, "origin", bad)
            with self.assertRaises(ValueError):
                fgit.push(self.root, "origin", "factory/BL-001-x", lease="HEAD")
        self.assertEqual(calls, [])

    def test_delete_branch(self):
        fixture_git(self.root, "branch", "factory/BL-001-x")
        self.assertTrue(fgit.delete_branch(self.root, "factory/BL-001-x"))
        self.assertIsNone(fgit.head_of(self.root, "refs/heads/factory/BL-001-x"))
        self.assertFalse(fgit.delete_branch(self.root, "factory/BL-001-x"))
        fixture_git(self.root, "checkout", "-q", "-b", "factory/BL-002-y")
        self.assertFalse(fgit.delete_branch(self.root, "factory/BL-002-y"))   # checked out
        self.assertEqual(fgit.head_of(self.root, "refs/heads/factory/BL-002-y"), self.first)
        with self.assertRaises(ValueError):
            fgit.delete_branch(self.root, "main")


class UnpushedTest(Project):
    def test_a_backlog_only_commit_a_code_commit_and_no_tracking_ref(self):
        self.assertEqual(fgit.unpushed_outside(self.root, "origin", "main", "docs/backlog"), 0)
        self.commit(files={"docs/backlog/notes.txt": "n\n"})
        self.assertEqual(fgit.unpushed_outside(self.root, "origin", "main", "docs/backlog"), 0)
        self.commit(files={"src/code.py": "x = 1\n"})
        self.assertEqual(fgit.unpushed_outside(self.root, "origin", "main", "docs/backlog"), 1)
        self.commit(files={"src/code.py": "x = 2\n", "docs/backlog/n2.txt": "n\n"})
        self.assertEqual(fgit.unpushed_outside(self.root, "origin", "main", "docs/backlog"), 2)
        fixture_git(self.root, "update-ref", "-d", "refs/remotes/origin/main")
        self.assertIsNone(fgit.unpushed_outside(self.root, "origin", "main", "docs/backlog"))


class SlugTest(Project):
    def test_the_four_forms(self):
        for url in ("https://github.com/o/n", "https://github.com/o/n.git",
                    "git@github.com:o/n.git", "ssh://git@github.com/o/n",
                    "https://github.com/o/n/"):
            with self.subTest(url=url):
                self.assertEqual(fgit.repo_slug(url), "o/n")
        self.assertEqual(fgit.repo_slug("git@github.com:my-org/my.repo.git"), "my-org/my.repo")

    def test_other_addresses(self):
        for url in ("https://gitlab.com/o/n.git", "git@gitlab.com:o/n.git", "/srv/repo.git",
                    "https://github.com/o", "https://github.com/o/n/extra", "", None,
                    "https://github.com.evil.example/o/n", "https://github.com/../n"):
            with self.subTest(url=url):
                self.assertIsNone(fgit.repo_slug(url))

    def test_remote_slug(self):
        fixture_git(self.root, "remote", "add", "gh", "git@github.com:o/n.git")
        self.assertEqual(fgit.remote_slug(self.root, "gh"), "o/n")
        self.assertIsNone(fgit.remote_slug(self.root, "origin"))
        self.assertIsNone(fgit.remote_slug(self.root, "no-such"))


class SyncTest(Project):
    def status(self):
        return fixture_git(self.root, "status", "--porcelain", "--untracked-files=all")

    def test_off_and_elsewhere(self):
        self.advance_remote({"up.txt": "up\n"})
        self.assertEqual(fgit.sync_main(self.root, "origin", "main", "off")["result"], "off")
        fixture_git(self.root, "checkout", "-q", "-b", "feature")
        got = fgit.sync_main(self.root, "origin", "main", "merge")
        self.assertEqual(got["result"], "elsewhere")
        self.assertEqual(fgit.head_of(self.root, "main"), self.first)

    def test_level(self):
        self.assertEqual(fgit.sync_main(self.root, "origin", "main", "merge"),
                         {"result": "level", "by": 0, "reason": None})

    def test_fast_forward_keeps_an_unrelated_dirty_file(self):
        head = self.advance_remote({"up.txt": "up\n"})
        (self.root / "README.md").write_text("# Project, edited\n")
        (self.root / "scratch.txt").write_text("mine\n")
        got = fgit.sync_main(self.root, "origin", "main", "ff")
        self.assertEqual(got, {"result": "fast-forward", "by": 1, "reason": None})
        self.assertEqual(fgit.head_of(self.root, "main"), head)
        self.assertEqual((self.root / "README.md").read_text(), "# Project, edited\n")
        self.assertEqual((self.root / "scratch.txt").read_text(), "mine\n")

    def test_merged_when_diverged(self):
        upstream = self.advance_remote({"up.txt": "up\n"})
        local = self.commit(files={"local.txt": "l\n"})
        (self.root / "scratch.txt").write_text("mine\n")
        got = fgit.sync_main(self.root, "origin", "main", "merge")
        self.assertEqual(got, {"result": "merged", "by": 1, "reason": None})
        self.assertTrue(fgit.is_ancestor(self.root, upstream, "main"))
        self.assertTrue(fgit.is_ancestor(self.root, local, "main"))
        self.assertEqual((self.root / "scratch.txt").read_text(), "mine\n")

    def test_diverged_with_ff_only_is_behind(self):
        self.advance_remote({"up.txt": "up\n"})
        local = self.commit(files={"local.txt": "l\n"})
        got = fgit.sync_main(self.root, "origin", "main", "ff")
        self.assertEqual(got["result"], "behind")
        self.assertEqual(got["by"], 1)
        self.assertTrue(got["reason"])
        self.assertEqual(fgit.head_of(self.root, "main"), local)

    def test_a_staged_change_refuses_a_merge(self):
        self.advance_remote({"up.txt": "up\n"})
        local = self.commit(files={"local.txt": "l\n"})
        (self.root / "staged.txt").write_text("s\n")
        fixture_git(self.root, "add", "--", "staged.txt")
        before = self.status()
        got = fgit.sync_main(self.root, "origin", "main", "merge")
        self.assertEqual(got["result"], "behind")
        self.assertEqual(fgit.head_of(self.root, "main"), local)
        self.assertEqual(self.status(), before)

    def test_a_dirty_file_the_incoming_commit_touches_refuses_both(self):
        self.advance_remote({"README.md": "# Upstream\n"})
        (self.root / "README.md").write_text("# Mine\n")
        before = self.status()
        for mode in ("ff", "merge"):
            with self.subTest(mode=mode):
                got = fgit.sync_main(self.root, "origin", "main", mode)
                self.assertEqual(got["result"], "behind")
                self.assertEqual(fgit.head_of(self.root, "main"), self.first)
                self.assertEqual((self.root / "README.md").read_text(), "# Mine\n")
                self.assertEqual(self.status(), before)
        # Diverged as well: the merge is refused, and nothing changed.
        self.commit(files={"local.txt": "l\n"})
        got = fgit.sync_main(self.root, "origin", "main", "merge")
        self.assertEqual(got["result"], "behind")
        self.assertEqual(self.status(), before)

    def test_a_conflict_is_aborted_with_the_tree_as_before(self):
        self.advance_remote({"README.md": "# Upstream\n"})
        local = self.commit(files={"README.md": "# Local\n"})
        (self.root / "scratch.txt").write_text("mine\n")
        (self.root / "notes.txt").write_text("n\n")
        fixture_git(self.root, "add", "--", "notes.txt")
        fixture_git(self.root, "commit", "-q", "-m", "notes")
        local = fixture_git(self.root, "rev-parse", "HEAD").strip()
        (self.root / "notes.txt").write_text("dirty\n")
        before = self.status()
        got = fgit.sync_main(self.root, "origin", "main", "merge")
        self.assertEqual(got, {"result": "behind", "by": 1, "reason": "the merge would conflict"})
        self.assertEqual(self.status(), before)
        self.assertEqual(fgit.head_of(self.root, "main"), local)
        self.assertIsNone(fgit.head_of(self.root, "MERGE_HEAD"))
        self.assertEqual((self.root / "README.md").read_text(), "# Local\n")
        self.assertEqual((self.root / "notes.txt").read_text(), "dirty\n")

    def test_no_tracking_ref(self):
        fixture_git(self.root, "update-ref", "-d", "refs/remotes/origin/main")
        got = fgit.sync_main(self.root, "origin", "main", "merge")
        self.assertEqual(got["result"], "behind")
        self.assertIsNone(got["by"])
        self.assertTrue(got["reason"])

    def test_never_fetches_rebases_stashes_or_pushes(self):
        self.advance_remote({"up.txt": "up\n"})
        self.commit(files={"local.txt": "l\n"})
        seen = []
        real = fgit.run

        def spy(root, args, **kw):
            seen.append(list(args))
            return real(root, args, **kw)

        with mock.patch.object(fgit, "run", spy):
            fgit.sync_main(self.root, "origin", "main", "merge")
        words = {w for args in seen for w in args}
        for word in ("fetch", "rebase", "stash", "push", "pull"):
            self.assertNotIn(word, words)
        merges = [a for a in seen if "merge" in a]
        self.assertTrue(all("--no-autostash" in a for a in merges if "--abort" not in a))


class GhTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = mock.patch.dict(os.environ, {
            "BACKLOG_FACTORY_MACHINE_DIR": os.path.join(folder.name, "machine"),
            "BACKLOG_FACTORY_WORK_DIR": os.path.join(folder.name, "work")})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_refused_under_the_guard_without_the_variable(self):
        with mock.patch.dict(os.environ):
            os.environ.pop(fgit.GH_ENV, None)
            with mock.patch.object(fgit.subprocess, "run") as never:
                with self.assertRaises(RuntimeError):
                    fgit.gh(["pr", "list"])
            never.assert_not_called()

    def test_arguments_input_and_environment_reach_the_fake(self):
        fake_gh(self, 'echo "args:$*"\necho "prompt:$GH_PROMPT_DISABLED color:$NO_COLOR"\n'
                      'cat\n')
        out = fgit.gh(["pr", "view", "1", "--repo", "o/n"], input="body text\n")
        self.assertEqual(out, "args:pr view 1 --repo o/n\nprompt:1 color:1\nbody text\n")

    def test_each_kind(self):
        cases = (
            ("echo 'You are not logged into any GitHub hosts. To log in, run: gh auth login' >&2;"
             " exit 4", "auth"),
            ("echo 'error connecting to api.github.com' >&2; exit 1", "network"),
            ("echo 'GraphQL: Could not resolve to a PullRequest' >&2; exit 1", "other"),
        )
        for script, kind in cases:
            with self.subTest(kind=kind):
                fake_gh(self, script + "\n")
                with self.assertRaises(fgit.GhError) as caught:
                    fgit.gh(["pr", "view", "1"])
                self.assertEqual(caught.exception.kind, kind)
        fake_gh(self, "sleep 5\n")
        with self.assertRaises(fgit.GhError) as caught:
            fgit.gh(["pr", "list"], timeout=0.5)
        self.assertEqual(caught.exception.kind, "timeout")
        with mock.patch.dict(os.environ, {fgit.GH_ENV: "/nonexistent/gh"}):
            with self.assertRaises(fgit.GhError) as caught:
                fgit.gh(["pr", "list"])
        self.assertEqual(caught.exception.kind, "missing")

    def test_the_path_s_gh_outside_the_guard(self):
        with mock.patch.dict(os.environ, {"PATH": "/nonexistent"}):
            os.environ.pop(fgit.GH_ENV, None)
            os.environ.pop(store.NO_REAL_RUNS_ENV, None)
            with mock.patch.object(fgit.subprocess, "run") as never:
                with self.assertRaises(fgit.GhError) as caught:
                    fgit.gh(["pr", "list"])
            never.assert_not_called()
        self.assertEqual(caught.exception.kind, "missing")


if __name__ == "__main__":
    unittest.main()
