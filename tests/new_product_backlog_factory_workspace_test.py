"""factory_workspace: the private clone each build works in, the checkout
verification uses, and their removal, on real temporary repositories. The
work root is a temporary folder (BACKLOG_FACTORY_WORK_DIR) in every test.

A test that starts a sandboxed command carries requires_sandbox (sandboxes
do not nest, and this suite is itself run inside one)."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))     # support

# A test process can never start the real claude: see factory_runner.NO_REAL_RUNS_ENV.
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import core  # noqa: E402
import factory_exec as fexec  # noqa: E402
import factory_git as fgit  # noqa: E402
import factory_store as store  # noqa: E402
import factory_workspace as ws  # noqa: E402
from support import fixture_git, git_project, requires_sandbox, temporary_work_dir  # noqa: E402


def item(item_id="BL-001", name="Add the thing", stage="build", **records):
    factory = {"stage": stage, "stageSince": "2026-12-21T00:00:00Z", "attempts": {}}
    factory.update(records)
    return {"id": item_id, "name": name, "factory": factory}


class Interrupt(BaseException):
    """Stands in for factory.Terminated: a BaseException from a heartbeat."""


class Project(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.scratch = Path(os.path.realpath(folder.name))
        patcher = mock.patch.dict(os.environ, {
            "BACKLOG_FACTORY_MACHINE_DIR": str(self.scratch / "machine")})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.work = Path(temporary_work_dir(self))
        p = git_project(self)
        self.root, self.backlog = p["root"], p["backlog"]
        self.base = fixture_git(self.root, "rev-parse", "HEAD").strip()
        self.cfg = store.load_config(self.backlog)

    def commit(self, root, files=None, remove=(), message="change") -> str:
        for path, text in (files or {}).items():
            full = Path(root) / path
            full.parent.mkdir(parents=True, exist_ok=True)
            full.write_text(text)
            fixture_git(root, "add", "--", path)
        for path in remove:
            fixture_git(root, "rm", "-q", "--", path)
        fixture_git(root, "commit", "-q", "-m", message)
        return fixture_git(root, "rev-parse", "HEAD").strip()


class NamesTest(unittest.TestCase):
    def test_slug(self):
        self.assertEqual(ws.slug("Add the Thing!"), "add-the-thing")
        self.assertEqual(ws.slug("  --Fix   café/x__y-- "), "fix-caf-x-y")
        self.assertEqual(ws.slug("!!!"), "item")
        self.assertEqual(ws.slug(""), "item")
        long = ws.slug("word " * 30)
        self.assertLessEqual(len(long), 40)
        self.assertFalse(long.endswith("-"))

    def test_branch_name(self):
        self.assertEqual(ws.branch_name(item()), "factory/BL-001-add-the-thing")
        self.assertEqual(ws.branch_name(item(build={"branch": "factory/BL-001-old"})),
                         "factory/BL-001-old")
        self.assertEqual(ws.branch_name(item(pr={"branch": "factory/BL-001-pr",
                                                 "state": "local", "since": "x"},
                                             build={"branch": "factory/BL-001-old"})),
                         "factory/BL-001-pr")
        self.assertEqual(ws.branch_name({"id": "BL-002", "name": "x"}), "factory/BL-002-x")

    def test_claims(self):
        for stage in ("build", "verify", "review", "merge"):
            self.assertTrue(ws.claims(item(stage=stage)))
        for stage in ("groom", "decide", "done", "parked"):
            self.assertFalse(ws.claims(item(stage=stage)))
        self.assertFalse(ws.claims({"id": "BL-001", "name": "x"}))

    def test_under_claude(self):
        with tempfile.TemporaryDirectory() as d:
            real = Path(os.path.realpath(d))
            self.assertFalse(ws.under_claude(real / "work"))
            (real / ".claude").mkdir()
            self.assertTrue(ws.under_claude(real / ".claude" / "work" / "x"))
            (real / "link").symlink_to(real / ".claude")
            self.assertTrue(ws.under_claude(real / "link" / "x"))
            self.assertFalse(ws.under_claude(real / "claude" / ".claudex"))


class PathsTest(Project):
    def test_paths(self):
        p = ws.paths(self.backlog, "BL-001")
        d = self.work / store.project_key(self.backlog) / "BL-001"
        self.assertEqual(p, {"dir": d, "repo": d / "repo", "verify": d / "verify",
                             "home": d / "home", "tmp": store.item_tmp_dir(self.backlog, "BL-001"),
                             "meta": d / "meta.json"})
        self.assertEqual(p["tmp"].parent, Path(os.environ[store.TMP_ENV]))
        self.assertFalse(p["tmp"].exists())                  # paths makes nothing
        self.assertFalse(ws.exists(self.backlog, "BL-001"))
        self.assertIsNone(ws.read_meta(self.backlog, "BL-001"))
        with self.assertRaises(ValueError):
            ws.paths(self.backlog, "../x")

    def test_refused_when_escaped(self):
        real_root = Path(f"/private/tmp/pbf-{os.getuid()}")
        there = real_root.exists()
        for name in (store.WORK_ENV, store.TMP_ENV):
            with self.subTest(unset=name), mock.patch.dict(os.environ):
                os.environ.pop(name)
                with self.assertRaises(RuntimeError):
                    ws.paths(self.backlog, "BL-001")
                with self.assertRaises(RuntimeError):
                    ws.remove(self.backlog, "BL-001")
                with self.assertRaises(RuntimeError):
                    ws.ensure_tmp(self.backlog, "BL-001")
                self.assertEqual(ws.orphans(self.backlog, {"items": []}), [])
        self.assertEqual(real_root.exists(), there)        # never made by a test


class TmpFolderTest(Project):
    def test_make_makes_it_empty_and_private_and_remove_removes_it(self):
        ws.make(self.backlog, item(), self.base, self.cfg)
        tmp = ws.paths(self.backlog, "BL-001")["tmp"]
        self.assertTrue(tmp.is_dir())
        self.assertEqual(os.stat(tmp).st_mode & 0o777, 0o700)
        (tmp / "x").write_text("x")
        ws.make(self.backlog, item(), self.base, self.cfg)
        self.assertEqual(list(tmp.iterdir()), [])
        self.assertTrue(ws.remove(self.backlog, "BL-001"))
        self.assertFalse(tmp.exists())
        self.assertFalse(ws.paths(self.backlog, "BL-001")["dir"].exists())

    def test_sweep_removes_it_too(self):
        ws.make(self.backlog, item(), self.base, self.cfg)
        tmp = ws.paths(self.backlog, "BL-001")["tmp"]
        self.assertEqual(ws.sweep(self.backlog, {"items": []}), ["BL-001"])
        self.assertFalse(tmp.exists())

    def test_a_root_that_is_not_private_is_refused(self):
        root = Path(os.environ[store.TMP_ENV])
        os.chmod(root, 0o755)
        self.addCleanup(os.chmod, root, 0o700)
        with self.assertRaises(RuntimeError) as caught:
            ws.ensure_tmp(self.backlog, "BL-001")
        self.assertIn(str(root), str(caught.exception))
        with self.assertRaises(fgit.GitError):
            ws.make(self.backlog, item(), self.base, self.cfg)

    def test_a_root_that_is_a_link_is_refused(self):
        real = self.scratch / "real-root"
        real.mkdir(mode=0o700)
        link = self.scratch / "link-root"
        link.symlink_to(real)
        with mock.patch.dict(os.environ, {store.TMP_ENV: str(link)}):
            with self.assertRaises(RuntimeError):
                ws.ensure_tmp(self.backlog, "BL-001")
        self.assertEqual(list(real.iterdir()), [])

    def test_a_missing_root_is_made_private(self):
        root = self.scratch / "new-root"
        with mock.patch.dict(os.environ, {store.TMP_ENV: str(root)}):
            tmp = ws.ensure_tmp(self.backlog, "BL-001")
        self.assertEqual(tmp.parent, root)
        self.assertEqual(os.stat(root).st_mode & 0o777, 0o700)

    def outside(self):
        """A folder outside every root, with a file and a read-only folder,
        and a snapshot of its modes and contents."""
        outside = self.scratch / "outside"
        (outside / "sub").mkdir(parents=True)
        (outside / "keep.txt").write_text("keep")
        (outside / "sub" / "deep.txt").write_text("deep")
        os.chmod(outside / "sub", 0o555)
        os.chmod(outside, 0o755)
        self.addCleanup(os.chmod, outside / "sub", 0o755)

        def snapshot():
            return {str(path.relative_to(outside)): (os.lstat(path).st_mode,
                                                     path.read_bytes() if path.is_file() else None)
                    for path in [outside, *sorted(outside.rglob("*"))]}

        return outside, snapshot

    def test_a_link_or_a_file_at_the_item_folder_is_unlinked_never_followed(self):
        outside, snapshot = self.outside()
        before = snapshot()
        tmp = ws.paths(self.backlog, "BL-001")["tmp"]
        for kind in ("link", "file"):
            for call in ("ensure_tmp", "remove"):
                with self.subTest(kind=kind, call=call):
                    if kind == "link":
                        tmp.symlink_to(outside)
                    else:
                        tmp.write_text("planted")
                    if call == "ensure_tmp":
                        self.assertEqual(ws.ensure_tmp(self.backlog, "BL-001"), tmp)
                        self.assertFalse(tmp.is_symlink())
                        self.assertTrue(tmp.is_dir())
                        self.assertEqual(os.lstat(tmp).st_mode & 0o777, 0o700)
                        self.assertEqual(list(tmp.iterdir()), [])
                        tmp.rmdir()
                    else:
                        self.assertTrue(ws.remove(self.backlog, "BL-001"))
                        self.assertFalse(os.path.lexists(tmp))
                    self.assertEqual(snapshot(), before)
        # make, after a command planted a link: the item is not wedged.
        ws.make(self.backlog, item(), self.base, self.cfg)
        tmp.rmdir()
        tmp.symlink_to(outside)
        ws.make(self.backlog, item(), self.base, self.cfg)
        self.assertTrue(tmp.is_dir() and not tmp.is_symlink())
        self.assertEqual(snapshot(), before)

    def test_a_folder_swapped_for_a_link_during_removal_is_never_followed(self):
        # A command's escaped descendant can swap the item's temporary folder
        # for a link between the check and the removal: nothing outside moves.
        outside, snapshot = self.outside()
        before = snapshot()
        ws.make(self.backlog, item(), self.base, self.cfg)
        tmp = ws.paths(self.backlog, "BL-001")["tmp"]
        real = ws._owned_folder

        def swapped(path, mode=None):
            real(path, mode)
            if Path(path) == tmp:
                tmp.rmdir()
                tmp.symlink_to(outside)

        with mock.patch.object(ws, "_owned_folder", swapped):
            with self.assertRaises(OSError):
                ws.remove(self.backlog, "BL-001")
        self.assertFalse(ws.paths(self.backlog, "BL-001")["dir"].exists())
        self.assertEqual(snapshot(), before)

    def test_a_folder_inside_swapped_for_a_link_is_never_followed(self):
        outside, snapshot = self.outside()
        before = snapshot()
        tree = self.scratch / "tree"
        (tree / "a" / "b").mkdir(parents=True)
        os.chmod(tree / "a", 0o555)
        real = os.fchmod

        def swap_then_fchmod(fd, mode):
            real(fd, mode)
            os.chmod(tree / "a", 0o755)
            (tree / "a" / "b").rmdir()
            (tree / "a").rmdir()
            (tree / "a").symlink_to(outside)

        with mock.patch.object(os, "fchmod", swap_then_fchmod):
            ws._rmtree(tree)
        self.assertFalse(os.path.lexists(tree))
        self.assertEqual(snapshot(), before)
        # A link given as the top is refused before anything is changed.
        top = self.scratch / "top"
        top.symlink_to(outside)
        with self.assertRaises(OSError):
            ws._rmtree(top)
        self.assertEqual(snapshot(), before)

    def test_a_bad_root_does_not_keep_the_work_folder(self):
        ws.make(self.backlog, item(), self.base, self.cfg)
        p = ws.paths(self.backlog, "BL-001")
        root = Path(os.environ[store.TMP_ENV])
        os.chmod(root, 0o755)
        self.addCleanup(os.chmod, root, 0o700)
        with self.assertRaises(RuntimeError) as caught:
            ws.remove(self.backlog, "BL-001")
        self.assertIn("refusing to use", str(caught.exception))
        self.assertFalse(p["dir"].exists())
        self.assertTrue(p["tmp"].is_dir())             # in a root that is not ours: left
        ws.paths(self.backlog, "BL-002")["dir"].mkdir(parents=True)
        problems = []
        self.assertEqual(ws.sweep(self.backlog, {"items": []}, problems), [])
        self.assertEqual([x["id"] for x in problems], ["BL-002"])
        self.assertFalse(ws.paths(self.backlog, "BL-002")["dir"].exists())

    def test_a_link_swapped_in_after_the_mkdir_is_not_followed(self):
        outside, snapshot = self.outside()
        before = snapshot()
        folder = self.scratch / "made"
        real = os.mkdir

        def mkdir_then_swap(path, mode=0o777, **kw):
            real(path, mode, **kw)
            if Path(path) == folder:
                os.rmdir(path)
                os.symlink(outside, path)

        with mock.patch.object(os, "mkdir", mkdir_then_swap):
            ws._made(folder)
        self.assertTrue(folder.is_symlink())
        self.assertEqual(snapshot(), before)
        with self.assertRaises(RuntimeError):
            ws._owned_folder(folder)

    def test_modes_are_0700_whatever_the_umask(self):
        for mask in (0, 0o277):
            with self.subTest(umask=oct(mask)):
                root = self.scratch / f"root-{mask:o}"
                previous = os.umask(mask)
                try:
                    with mock.patch.dict(os.environ, {store.TMP_ENV: str(root)}):
                        tmp = ws.ensure_tmp(self.backlog, "BL-001")
                finally:
                    os.umask(previous)
                self.assertEqual(os.stat(root).st_mode & 0o777, 0o700)
                self.assertEqual(os.stat(tmp).st_mode & 0o777, 0o700)

    def test_the_production_path_is_at_most_40_characters(self):
        with mock.patch.dict(os.environ), \
                mock.patch.object(store, "project_key", return_value="0123456789abcdef" * 4):
            os.environ.pop(store.TMP_ENV)
            path = store.item_tmp_dir(self.backlog, "BL-9999")
        self.assertTrue(str(path).startswith(f"/private/tmp/pbf-{os.getuid()}/"))
        self.assertLessEqual(len(str(path)), 40)


class MakeTest(Project):
    def objects(self, root):
        out = {}
        for path in sorted((Path(root) / ".git" / "objects").rglob("*")):
            if path.is_file():
                st = path.stat()
                out[str(path.relative_to(root))] = (st.st_size, st.st_mtime_ns, st.st_ino)
        return out

    def test_make(self):
        before = self.objects(self.root)
        got = ws.make(self.backlog, item(), self.base, self.cfg)
        p = ws.paths(self.backlog, "BL-001")
        self.assertEqual(got, {"repo": p["repo"], "branch": "factory/BL-001-add-the-thing",
                               "base": self.base})
        repo = p["repo"]
        self.assertEqual(fgit.current_branch(repo), "factory/BL-001-add-the-thing")
        self.assertEqual(fgit.head_of(repo, "HEAD"), self.base)
        self.assertEqual(fixture_git(repo, "remote").strip(), "")
        self.assertEqual(fixture_git(repo, "status", "--porcelain"), "")
        self.assertTrue((repo / "README.md").exists())
        exclude = (repo / ".git" / "info" / "exclude").read_text().splitlines()
        self.assertIn(".factory/", exclude)
        (repo / ".factory").mkdir()
        (repo / ".factory" / "input.json").write_text("{}")
        self.assertEqual(fixture_git(repo, "status", "--porcelain"), "")
        # The main repository's objects are untouched, and none is shared.
        self.assertEqual(self.objects(self.root), before)
        main_inodes = {v[2] for v in before.values()}
        clone_inodes = {v[2] for v in self.objects(repo).values()}
        self.assertTrue(clone_inodes)
        self.assertFalse(main_inodes & clone_inodes)
        meta = ws.read_meta(self.backlog, "BL-001")
        self.assertEqual({k: meta[k] for k in ("item", "branch", "base")},
                         {"item": "BL-001", "branch": "factory/BL-001-add-the-thing",
                          "base": self.base})
        store.parse_iso(meta["madeAt"])
        self.assertTrue(ws.exists(self.backlog, "BL-001"))

    def test_make_replaces_an_earlier_folder(self):
        ws.make(self.backlog, item(), self.base, self.cfg)
        p = ws.paths(self.backlog, "BL-001")
        (p["repo"] / "leftover.txt").write_text("old attempt\n")
        (p["tmp"] / "x").write_text("x")
        ws.make(self.backlog, item(), self.base, self.cfg)
        self.assertFalse((p["repo"] / "leftover.txt").exists())
        self.assertFalse((p["tmp"] / "x").exists())

    def test_a_recorded_branch_that_is_not_a_factory_branch(self):
        with self.assertRaises(ValueError):
            ws.make(self.backlog, item(build={"branch": "main"}), self.base, self.cfg)
        self.assertFalse(ws.exists(self.backlog, "BL-001"))

    def test_a_folder_that_cannot_be_removed_is_a_git_error(self):
        outside = self.scratch / "elsewhere"
        outside.mkdir()
        project = self.work / store.project_key(self.backlog)
        project.mkdir(parents=True)
        (project / "BL-001").symlink_to(outside)
        with self.assertRaises(fgit.GitError) as caught:
            ws.make(self.backlog, item(), self.base, self.cfg)
        self.assertEqual(caught.exception.kind, "other")
        self.assertTrue(outside.is_dir())

    def test_checkout_refuses_an_item_folder_that_is_a_link(self):
        outside = self.scratch / "elsewhere"
        (outside / "verify").mkdir(parents=True)
        (outside / "verify" / "keep.txt").write_text("keep")
        project = self.work / store.project_key(self.backlog)
        project.mkdir(parents=True)
        (project / "BL-001").symlink_to(outside)
        with self.assertRaises(fgit.GitError):
            ws.checkout(self.backlog, item(), self.base)
        self.assertEqual((outside / "verify" / "keep.txt").read_text(), "keep")

    def test_a_base_that_is_not_a_commit(self):
        with self.assertRaises(ValueError):
            ws.make(self.backlog, item(), "main", self.cfg)
        with self.assertRaises(fgit.GitError):
            ws.make(self.backlog, item(), "0" * 40, self.cfg)


class OnlyTheBaseTest(Project):
    """A clone holds the base's history and nothing else of the main
    repository: not its stash, an unpushed branch or a dangling commit."""

    def setUp(self):
        super().setUp()
        root = self.root
        self.commit(root, {"src/a.py": "a\n"}, message="second")
        fixture_git(root, "push", "-q", "origin", "main")
        fixture_git(root, "fetch", "-q", "origin")
        self.base = fixture_git(root, "rev-parse", "refs/remotes/origin/main").strip()
        (root / "README.md").write_text("# Project\nSECRET stashed\n")
        fixture_git(root, "stash", "push", "-q")
        self.stash = fixture_git(root, "rev-parse", "refs/stash").strip()
        self.stashed_blob = fixture_git(root, "rev-parse", "refs/stash:README.md").strip()
        fixture_git(root, "checkout", "-q", "-b", "private")
        self.private = self.commit(root, {"private.txt": "SECRET unpushed\n"})
        fixture_git(root, "checkout", "-q", "main")
        self.dangling = fixture_git(root, "commit-tree", "-m", "dangling",
                                    "-p", self.base, "private^{tree}").strip()
        self.hidden = [self.stash, self.stashed_blob, self.private, self.dangling]
        for sha in self.hidden:                     # all present in the main repository
            fixture_git(root, "cat-file", "-e", sha)

    def absent(self, clone):
        for sha in self.hidden:
            done = subprocess.run(["git", "-C", str(clone), "cat-file", "-e", sha],
                                  capture_output=True, timeout=30)
            self.assertNotEqual(done.returncode, 0, sha)
        self.assertFalse((Path(clone) / ".git" / "objects" / "info" / "alternates").exists())
        self.assertFalse((Path(clone) / ".git" / "FETCH_HEAD").exists())
        self.assertEqual(fixture_git(clone, "for-each-ref", "refs/stash", "refs/remotes"), "")

    def test_repo_holds_the_base_s_history_and_nothing_else(self):
        repo = ws.make(self.backlog, item(), self.base, self.cfg)["repo"]
        self.absent(repo)
        self.assertEqual(fixture_git(repo, "rev-list", "--count", self.base),
                         fixture_git(self.root, "rev-list", "--count", self.base))
        self.assertEqual(fixture_git(repo, "log", "--format=%s").split(), ["second", "first"])
        self.assertIn("# Project", fixture_git(repo, "blame", "--", "README.md"))
        self.assertEqual(fixture_git(repo, "for-each-ref", "--format=%(refname)"),
                         "refs/heads/factory/BL-001-add-the-thing\n")
        self.assertFalse((repo / ".git" / "hooks").exists())     # no template

    def test_verify_holds_the_commit_s_history_and_nothing_else(self):
        made = ws.make(self.backlog, item(), self.base, self.cfg)
        fixture_git(made["repo"], "config", "user.name", "Build")
        fixture_git(made["repo"], "config", "user.email", "build@example.invalid")
        head = self.commit(made["repo"], {"src/b.py": "b\n"})
        ws.collect(self.backlog, item(), made["branch"])
        verify = ws.checkout(self.backlog, item(), head)
        self.absent(verify)
        self.assertEqual(fgit.head_of(verify, "HEAD"), head)
        self.assertEqual(fixture_git(verify, "rev-list", "--count", head), "3\n")
        self.assertEqual(fixture_git(verify, "for-each-ref"), "")

    def test_a_base_that_moved_is_reported_as_moved(self):
        newer = self.commit(self.root, {"src/c.py": "c\n"})
        fixture_git(self.root, "update-ref", "refs/remotes/origin/main", newer)
        with self.assertRaises(ws.CopyMoved) as caught:
            ws.make(self.backlog, item(), self.base, self.cfg)
        self.assertIn("moved", caught.exception.text)
        self.assertEqual(caught.exception.kind, "other")
        # The same through the fetch by id, the ref being hidden.
        fixture_git(self.root, "config", "uploadpack.hideRefs", "refs/remotes")
        with self.assertRaises(ws.CopyMoved):
            ws.make(self.backlog, item(), self.base, self.cfg)

    def test_a_fetch_that_brings_nothing_is_reported_as_that(self):
        calls = []

        def nothing(repo, source, what, timeout):
            calls.append(what)
            return None, "warning: nothing for you"

        with mock.patch.object(fgit, "fetch_one", nothing):
            with self.assertRaises(ws.CopyEmpty) as caught:
                ws.make(self.backlog, item(), self.base, self.cfg)
        self.assertNotIsInstance(caught.exception, ws.CopyMoved)
        self.assertIn("nothing was fetched", caught.exception.text)
        self.assertIn("warning: nothing for you", caught.exception.text)
        self.assertEqual(calls, ["refs/remotes/origin/main", self.base])

    def test_a_hidden_remote_tracking_ref_is_fetched_by_its_commit(self):
        fixture_git(self.root, "config", "uploadpack.hideRefs", "refs/remotes")
        repo = ws.make(self.backlog, item(), self.base, self.cfg)["repo"]
        self.assertEqual(fgit.head_of(repo, "HEAD"), self.base)
        self.absent(repo)

    def test_grafts_in_the_main_repository_are_refused(self):
        grafts = self.root / ".git" / "info" / "grafts"
        grafts.parent.mkdir(exist_ok=True)
        grafts.write_text(f"{self.base} {self.stash}\n")
        # git outside this module follows the graft; every call here does not.
        self.assertNotEqual(fixture_git(self.root, "rev-list", "--count", self.base), "2\n")
        self.assertEqual(fgit.run(self.root, ["rev-list", "--count", self.base]), "2\n")
        with self.assertRaises(fgit.GitError) as caught:
            ws.make(self.backlog, item(), self.base, self.cfg)
        self.assertEqual(caught.exception.kind, "refused")
        self.assertIn("grafts", caught.exception.text)
        self.assertFalse(ws.paths(self.backlog, "BL-001")["repo"].exists())
        with self.assertRaises(fgit.GitError):
            ws.checkout(self.backlog, item(), self.base)
        self.assertFalse(ws.paths(self.backlog, "BL-001")["verify"].exists())

    def test_a_global_sha256_default_changes_nothing(self):
        with open(os.environ["GIT_CONFIG_GLOBAL"], "a") as f:
            f.write("[init]\n\tdefaultObjectFormat = sha256\n")
        made = ws.make(self.backlog, item(), self.base, self.cfg)
        self.assertEqual(fixture_git(made["repo"], "rev-parse", "--show-object-format"),
                         "sha1\n")
        fixture_git(made["repo"], "config", "user.name", "Build")
        fixture_git(made["repo"], "config", "user.email", "build@example.invalid")
        head = self.commit(made["repo"], {"src/b.py": "b\n"})
        ws.collect(self.backlog, item(), made["branch"])
        verify = ws.checkout(self.backlog, item(), head)
        self.assertEqual(fgit.head_of(verify, "HEAD"), head)

    def test_a_branch_not_at_the_commit_is_a_git_error(self):
        made = ws.make(self.backlog, item(), self.base, self.cfg)
        fixture_git(made["repo"], "config", "user.name", "Build")
        fixture_git(made["repo"], "config", "user.email", "build@example.invalid")
        head = self.commit(made["repo"], {"src/b.py": "b\n"})
        with self.assertRaises(ws.CopyEmpty):                   # not collected yet
            ws.checkout(self.backlog, item(), head)
        ws.collect(self.backlog, item(), made["branch"])
        with self.assertRaises(ws.CopyMoved) as caught:
            ws.checkout(self.backlog, item(), self.base)
        self.assertIn("moved", caught.exception.text)


class ShallowTest(Project):
    """A shallow main repository (git clone --depth 1) gives a copy as
    shallow as itself."""

    def setUp(self):
        super().setUp()
        for name in ("b", "c"):
            self.commit(self.root, {f"src/{name}.py": name + "\n"})
        fixture_git(self.root, "push", "-q", "origin", "main")
        remote = fixture_git(self.root, "remote", "get-url", "origin").strip()
        shallow = self.scratch / "shallow"
        fixture_git(self.scratch, "clone", "-q", "--depth", "1", "file://" + remote,
                    str(shallow))
        fixture_git(shallow, "config", "user.name", "Test")
        fixture_git(shallow, "config", "user.email", "test@example.invalid")
        self.root = shallow
        self.backlog = shallow / "docs" / "backlog" / "product-backlog.json"
        self.cfg = store.load_config(self.backlog)
        self.base = fgit.head_of(shallow, "refs/remotes/origin/main")

    def test_make_and_checkout(self):
        self.assertEqual(fixture_git(self.root, "rev-parse", "--is-shallow-repository"),
                         "true\n")
        made = ws.make(self.backlog, item(), self.base, self.cfg)
        repo = made["repo"]
        self.assertEqual(fgit.head_of(repo, "HEAD"), self.base)
        self.assertEqual(fixture_git(repo, "rev-parse", "--is-shallow-repository"), "true\n")
        self.assertEqual(fixture_git(repo, "rev-list", "--count", self.base),
                         fixture_git(self.root, "rev-list", "--count", self.base))
        self.assertEqual(fixture_git(repo, "rev-list", "--count", self.base), "1\n")
        fixture_git(repo, "config", "user.name", "Build")
        fixture_git(repo, "config", "user.email", "build@example.invalid")
        head = self.commit(repo, {"src/d.py": "d\n"})
        self.assertEqual(ws.collect(self.backlog, item(), made["branch"]), head)
        verify = ws.checkout(self.backlog, item(), head)
        self.assertEqual(fgit.head_of(verify, "HEAD"), head)
        self.assertEqual(fixture_git(verify, "rev-parse", "--is-shallow-repository"),
                         "true\n")
        self.assertEqual(fixture_git(verify, "rev-list", "--count", head), "2\n")


class CheckoutTest(Project):
    def built(self):
        """A build's branch, made in the clone and collected."""
        made = ws.make(self.backlog, item(), self.base, self.cfg)
        repo = made["repo"]
        fixture_git(repo, "config", "user.name", "Build")
        fixture_git(repo, "config", "user.email", "build@example.invalid")
        self.base2 = self.commit(repo, {"tests/test_a.py": "a\n", "tests/test_b.py": "b\n",
                                        "tests/test_c.py": "c, long enough to rename\n"})
        return made

    def test_collect(self):
        made = self.built()
        fixture_git(made["repo"], "mv", "--", "tests/test_c.py", "tests/test_d.py")
        head = self.commit(made["repo"], {"src/x.py": "x\n"})
        got = ws.collect(self.backlog, item(), made["branch"])
        self.assertEqual(got, head)
        self.assertEqual(fgit.head_of(self.root, "refs/heads/" + made["branch"]), head)
        self.assertEqual(fgit.current_branch(self.root), "main")
        self.assertEqual(fixture_git(self.root, "status", "--porcelain"), "")

    def test_collect_runs_nothing_planted_in_the_clone(self):
        made = self.built()
        repo = made["repo"]
        marker = self.scratch / "marker"
        hooks = self.scratch / "hooks"
        hooks.mkdir()
        for name in ("pre-upload-pack", "post-upload-pack", "reference-transaction",
                     "post-checkout", "post-index-change", "fsmonitor-watchman"):
            (hooks / name).write_text(f"#!/bin/sh\necho {name} >> '{marker}'\ncat >/dev/null\n")
            os.chmod(hooks / name, 0o755)
        fixture_git(repo, "config", "core.hooksPath", str(hooks))
        fixture_git(repo, "config", "core.fsmonitor", f"echo fsmonitor >> '{marker}'; true")
        head = self.commit(repo, {"src/x.py": "x\n"})
        marker.unlink(missing_ok=True)       # the commit above ran the clone's own hooks
        self.assertEqual(ws.collect(self.backlog, item(), made["branch"]), head)
        self.assertFalse(marker.exists())

    def test_collect_into_a_branch_checked_out_in_the_main_repository(self):
        made = self.built()
        fixture_git(self.root, "checkout", "-q", "-b", made["branch"])
        with self.assertRaises(fgit.GitError):
            ws.collect(self.backlog, item(), made["branch"])

    def test_checkout_and_restore(self):
        made = self.built()
        repo = made["repo"]
        fixture_git(repo, "mv", "--", "tests/test_c.py", "tests/test_d.py")
        head = self.commit(repo, {"tests/test_a.py": "a, weakened\n"},
                           remove=["tests/test_b.py"])
        ws.collect(self.backlog, item(), made["branch"])
        verify = ws.checkout(self.backlog, item(), head)
        self.assertEqual(verify, ws.paths(self.backlog, "BL-001")["verify"])
        self.assertEqual(fgit.head_of(verify, "HEAD"), head)
        self.assertIsNone(fgit.current_branch(verify))
        self.assertEqual(fixture_git(verify, "remote").strip(), "")
        self.assertIn(".factory/", (verify / ".git" / "info" / "exclude").read_text())
        self.assertFalse((verify / "tests" / "test_b.py").exists())
        ws.restore(self.backlog, "BL-001", self.base2,
                   ["tests/test_a.py", "tests/test_b.py", "tests/test_c.py"])
        self.assertEqual((verify / "tests" / "test_a.py").read_text(), "a\n")
        self.assertEqual((verify / "tests" / "test_b.py").read_text(), "b\n")
        self.assertEqual((verify / "tests" / "test_c.py").read_text(),
                         "c, long enough to rename\n")
        with self.assertRaises(ValueError):
            ws.restore(self.backlog, "BL-001", self.base2, ["../x"])
        with self.assertRaises(RuntimeError):               # once per checkout
            ws.restore(self.backlog, "BL-001", self.base2, ["tests/test_a.py"])
        # A new checkout replaces what was there.
        (verify / "stray.txt").write_text("from a command\n")
        verify = ws.checkout(self.backlog, item(), head)
        self.assertFalse((verify / "stray.txt").exists())
        self.assertEqual((verify / "tests" / "test_a.py").read_text(), "a, weakened\n")


class RestoreRuleTest(Project):
    built = CheckoutTest.built

    def setUp(self):
        super().setUp()
        made = self.built()
        self.head = self.commit(made["repo"], {"tests/test_a.py": "a, weakened\n"})
        ws.collect(self.backlog, item(), made["branch"])
        self.marker = self.scratch / "marker"

    def test_a_checkout_a_command_changed_is_refused(self):
        verify = ws.checkout(self.backlog, item(), self.head)
        fixture_git(verify, "config", "core.fsmonitor", f"touch '{self.marker}'; true")
        with self.assertRaises(RuntimeError):
            ws.restore(self.backlog, "BL-001", self.base2, ["tests/test_a.py"])
        self.assertFalse(self.marker.exists())
        self.assertEqual((verify / "tests" / "test_a.py").read_text(), "a, weakened\n")

    def test_a_planted_hook_is_refused(self):
        verify = ws.checkout(self.backlog, item(), self.head)
        hook = verify / ".git" / "hooks" / "post-checkout"
        hook.parent.mkdir(exist_ok=True)      # no template: a command makes the folder
        hook.write_text(f"#!/bin/sh\ntouch '{self.marker}'\n")
        os.chmod(hook, 0o755)
        with self.assertRaises(RuntimeError):
            ws.restore(self.backlog, "BL-001", self.base2, ["tests/test_a.py"])
        self.assertFalse(self.marker.exists())

    def test_a_git_folder_that_became_a_file_is_refused(self):
        verify = ws.checkout(self.backlog, item(), self.head)
        ws._rmtree(verify / ".git")
        (verify / ".git").write_text("gitdir: /elsewhere\n")
        with self.assertRaises(RuntimeError):
            ws.restore(self.backlog, "BL-001", self.base2, ["tests/test_a.py"])

    def test_a_checkout_not_made_here_is_refused(self):
        verify = ws.checkout(self.backlog, item(), self.head)
        ws._FRESH.clear()                     # as in another process
        with self.assertRaises(RuntimeError):
            ws.restore(self.backlog, "BL-001", self.base2, ["tests/test_a.py"])
        self.assertTrue(verify.is_dir())


class RemoveTest(Project):
    def test_remove_with_read_only_files_and_folders(self):
        ws.make(self.backlog, item(), self.base, self.cfg)
        p = ws.paths(self.backlog, "BL-001")
        locked = p["dir"] / "home" / "locked"
        locked.mkdir(parents=True)
        (locked / "file").write_text("x")
        os.chmod(locked / "file", 0o444)
        os.chmod(locked, 0o555)
        self.assertTrue(ws.remove(self.backlog, "BL-001"))
        self.assertFalse(p["dir"].exists())
        self.assertFalse(ws.remove(self.backlog, "BL-001"))

    def test_a_link_out_is_not_followed(self):
        outside = self.scratch / "outside"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep")
        p = ws.paths(self.backlog, "BL-001")
        p["dir"].mkdir(parents=True)
        (p["dir"] / "link").symlink_to(outside)
        self.assertTrue(ws.remove(self.backlog, "BL-001"))
        self.assertEqual((outside / "keep.txt").read_text(), "keep")

    def test_a_project_folder_that_is_a_link_is_refused(self):
        elsewhere = self.scratch / "elsewhere"
        (elsewhere / "BL-001" / "verify").mkdir(parents=True)
        (elsewhere / "BL-001" / "verify" / "keep.txt").write_text("keep")
        self.work.mkdir(parents=True, exist_ok=True)
        (self.work / store.project_key(self.backlog)).symlink_to(elsewhere)
        with self.assertRaises(RuntimeError) as caught:
            ws.remove(self.backlog, "BL-001")
        self.assertNotIn(str(Path.home()), str(caught.exception))
        for call in (lambda: ws.make(self.backlog, item(), self.base, self.cfg),
                     lambda: ws.checkout(self.backlog, item(), self.base)):
            with self.assertRaises(fgit.GitError):
                call()
        problems = []
        self.assertEqual(ws.sweep(self.backlog, {"items": []}, problems), [])
        self.assertEqual([x["id"] for x in problems], ["BL-001"])
        self.assertEqual((elsewhere / "BL-001" / "verify" / "keep.txt").read_text(), "keep")
        self.assertEqual(sorted(p.name for p in elsewhere.iterdir()), ["BL-001"])

    def test_refused_for_a_folder_that_is_not_directly_under_the_project(self):
        outside = self.scratch / "elsewhere"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep")
        project = self.work / store.project_key(self.backlog)
        project.mkdir(parents=True)
        (project / "BL-009").symlink_to(outside)
        with self.assertRaises(RuntimeError):
            ws.remove(self.backlog, "BL-009")
        self.assertEqual((outside / "keep.txt").read_text(), "keep")
        with self.assertRaises(ValueError):
            ws.remove(self.backlog, "../elsewhere")


class SweepTest(Project):
    def test_orphans_and_sweep(self):
        data = core.load(self.backlog)
        for name in ("one", "two", "three", "four"):
            core.add_item(data, name=name)
        core.save(self.backlog, data)
        data = core.load(self.backlog)
        core.set_factory(data, "BL-001", item("BL-001", stage="build")["factory"])
        core.set_factory(data, "BL-002", item("BL-002", stage="parked")["factory"])
        core.set_factory(data, "BL-003", item("BL-003", stage="merge")["factory"])
        for item_id in ("BL-001", "BL-002", "BL-003", "BL-004", "BL-099"):
            ws.paths(self.backlog, item_id)["dir"].mkdir(parents=True)
        project = self.work / store.project_key(self.backlog)
        (project / "not-an-item").mkdir()
        self.assertEqual(ws.orphans(self.backlog, data), ["BL-002", "BL-004", "BL-099"])
        self.assertEqual(ws.sweep(self.backlog, data), ["BL-002", "BL-004", "BL-099"])
        self.assertEqual(sorted(p.name for p in project.iterdir()),
                         ["BL-001", "BL-003", "not-an-item"])
        self.assertEqual(ws.orphans(self.backlog, data), [])

    def test_a_folder_that_cannot_be_removed_is_reported(self):
        outside = self.scratch / "elsewhere"
        outside.mkdir()
        project = self.work / store.project_key(self.backlog)
        project.mkdir(parents=True)
        (project / "BL-009").symlink_to(outside)
        (project / "BL-010").mkdir()
        problems = []
        self.assertEqual(ws.sweep(self.backlog, {"items": []}, problems), ["BL-010"])
        self.assertEqual([p["id"] for p in problems], ["BL-009"])
        self.assertIn("refusing to use", problems[0]["reason"])
        self.assertNotIn("\n", problems[0]["reason"])
        self.assertTrue(outside.is_dir())
        self.assertEqual(ws.sweep(self.backlog, {"items": []}), [])     # no list: still fine

    def test_no_project_folder(self):
        self.assertEqual(ws.orphans(self.backlog, {"items": []}), [])
        self.assertEqual(ws.sweep(self.backlog, {"items": []}), [])


class SetupTest(Project):
    def setUp(self):
        super().setUp()
        ws.make(self.backlog, item(), self.base, self.cfg)
        self.where = ws.paths(self.backlog, "BL-001")["repo"]
        self.run_dir = self.scratch / "run"
        self.run_dir.mkdir()
        self.log = self.run_dir / "setup.log"

    def with_setup(self, commands, sandbox="on"):
        cfg = store.load_config(self.backlog)
        cfg["workspace"]["setup"] = commands
        cfg["stages"]["verify"]["sandbox"] = sandbox
        return cfg

    def call(self, cfg, deadline=None, **kw):
        return ws.setup(self.backlog, "BL-001", cfg, self.where, self.log, "mark-1",
                        time.monotonic() + 60 if deadline is None else deadline, **kw)

    def test_no_commands(self):
        self.assertIsNone(self.call(self.with_setup([])))

    @requires_sandbox
    def test_passing_commands_run_in_order_in_the_folder(self):
        cfg = self.with_setup([
            {"name": "one", "run": "pwd > made.txt; echo first", "timeoutSeconds": 30},
            {"name": "two", "run": 'echo "$HOME|$TMPDIR" >> made.txt', "timeoutSeconds": 30}])
        self.assertIsNone(self.call(cfg))
        lines = (self.where / "made.txt").read_text().splitlines()
        self.assertEqual(lines[0], str(self.where))
        p = ws.paths(self.backlog, "BL-001")
        self.assertEqual(lines[1], f"{p['home']}|{p['tmp']}")
        self.assertIn("first", self.log.read_text())

    @requires_sandbox
    def test_the_first_failure_is_returned_and_the_rest_do_not_run(self):
        cfg = self.with_setup([
            {"name": "ok", "run": "true", "timeoutSeconds": 30},
            {"name": "broken", "run": "echo nope; exit 3", "timeoutSeconds": 30},
            {"name": "after", "run": "touch after.txt", "timeoutSeconds": 30}])
        got = self.call(cfg)
        self.assertEqual(got["name"], "broken")
        self.assertEqual(got["exit"], 3)
        self.assertFalse(got["timedOut"])
        self.assertIn("nope", got["tail"])
        self.assertEqual(set(got), {"name", "exit", "seconds", "tail", "timedOut"})
        self.assertFalse((self.where / "after.txt").exists())

    @requires_sandbox
    def test_the_profile_keeps_writes_in_the_work_folder_and_lives_beside_the_log(self):
        outside = self.scratch / "outside.txt"
        cfg = self.with_setup([{"name": "escape", "run": f"echo x > '{outside}'",
                                "timeoutSeconds": 30}])
        got = self.call(cfg)
        self.assertEqual(got["name"], "escape")
        self.assertNotEqual(got["exit"], 0)
        self.assertFalse(outside.exists())
        profiles = list(self.run_dir.glob("*.sb"))
        self.assertEqual(len(profiles), 1)
        text = profiles[0].read_text()
        self.assertNotIn("(deny network*)", text)        # set-up gets the network
        self.assertIn("(deny file-write*)", text)
        p = ws.paths(self.backlog, "BL-001")
        self.assertIn(f'(allow file-write* (subpath "{self.where}") (subpath "{p["home"]}") '
                      f'(subpath "{p["tmp"]}") ', text)
        self.assertNotIn(f'(subpath "{p["dir"]}")', text)
        # Unix sockets: only under the same three folders, plus the one socket
        # name lookups need (a real install under it is checked by hand).
        for rule in fexec.UNIX_RULES:
            self.assertIn(rule, text)
        self.assertIn(f'(allow network-outbound (remote unix-socket (path-prefix "{self.where}/")) '
                      f'(remote unix-socket (path-prefix "{p["home"]}/")) '
                      f'(remote unix-socket (path-prefix "{p["tmp"]}/")))', text)
        self.assertIn(fexec.LOOKUP_RULE, text)
        for rule in fexec.DENY_RULES:
            self.assertIn(rule, text)
        self.assertIn(".ssh", text)
        # Every editor port is closed to set-up too, network or not: the last rule.
        self.assertIn('(remote tcp "localhost:8765")', text.splitlines()[-1])
        self.assertTrue(text.splitlines()[-1].startswith("(deny network-outbound "))

    @requires_sandbox
    def test_a_command_in_repo_cannot_write_verify_or_the_meta_file(self):
        p = ws.paths(self.backlog, "BL-001")
        p["verify"].mkdir()
        meta = p["meta"].read_bytes()
        cfg = self.with_setup([
            {"name": "other", "run": f"echo x > '{p['verify']}/planted'", "timeoutSeconds": 30},
        ])
        got = self.call(cfg)
        self.assertNotEqual(got["exit"], 0)
        cfg = self.with_setup([
            {"name": "meta", "run": f"echo x > '{p['meta']}'", "timeoutSeconds": 30}])
        got = self.call(cfg)
        self.assertNotEqual(got["exit"], 0)
        self.assertFalse((p["verify"] / "planted").exists())
        self.assertEqual(p["meta"].read_bytes(), meta)
        cfg = self.with_setup([
            {"name": "own", "run": 'touch here.txt "$HOME/h.txt" "$TMPDIR/t.txt"',
             "timeoutSeconds": 30}])
        self.assertIsNone(self.call(cfg))
        self.assertTrue((self.where / "here.txt").exists())
        self.assertTrue((p["home"] / "h.txt").exists())
        self.assertTrue((p["tmp"] / "t.txt").exists())

    def test_set_up_runs_only_in_repo_or_verify(self):
        cfg = self.with_setup([{"name": "one", "run": "true", "timeoutSeconds": 30}],
                              sandbox="off")
        for where in (ws.paths(self.backlog, "BL-001")["dir"], self.scratch):
            with self.subTest(where=where):
                with self.assertRaises(ValueError):
                    ws.setup(self.backlog, "BL-001", cfg, where, self.log, "mark-1",
                             time.monotonic() + 60)

    def test_the_profile_may_not_sit_where_a_command_can_write(self):
        cfg = self.with_setup([{"name": "one", "run": "true", "timeoutSeconds": 30}])
        p = ws.paths(self.backlog, "BL-001")
        for log in (p["tmp"] / "setup.log", p["dir"] / "setup.log"):
            with self.subTest(log=log):
                with self.assertRaises(ValueError):
                    ws.setup(self.backlog, "BL-001", cfg, self.where, log, "mark-1",
                             time.monotonic() + 60)

    @requires_sandbox
    def test_a_unix_socket_in_the_short_tmp_folder_connects(self):
        p = ws.paths(self.backlog, "BL-001")
        production = len(f"/private/tmp/pbf-{os.getuid()}/") + 12
        self.assertGreaterEqual(len(str(p["tmp"])), production)   # no easier than for real
        line = ("python3 -c 'from multiprocessing.connection import Listener, Client; "
                "l = Listener(); c = Client(l.address); print(\"socket ok\", l.address)'")
        cfg = self.with_setup([{"name": "socket", "run": line, "timeoutSeconds": 60}])
        self.assertIsNone(self.call(cfg))
        text = self.log.read_text()
        self.assertIn("socket ok", text)
        self.assertIn(str(p["tmp"]), text)

    def test_sandbox_off_runs_without_a_profile(self):
        cfg = self.with_setup([{"name": "plain", "run": "true", "timeoutSeconds": 30}],
                              sandbox="off")
        seen = {}
        real = fexec.run

        def spy(line, **kw):
            seen.update(kw)
            return real(line, **kw)

        with mock.patch.object(ws.fexec, "run", spy):
            self.assertIsNone(self.call(cfg))
        self.assertIsNone(seen["profile"])
        self.assertEqual(list(self.run_dir.glob("*.sb")), [])

    def test_the_deadline_bounds_the_whole_set(self):
        cfg = self.with_setup([{"name": "late", "run": "touch late.txt", "timeoutSeconds": 30}],
                              sandbox="off")
        got = self.call(cfg, deadline=time.monotonic() - 1)
        self.assertEqual(got, {"name": "late", "exit": None, "seconds": 0, "tail": "",
                               "timedOut": True})
        self.assertFalse((self.where / "late.txt").exists())
        cfg = self.with_setup([{"name": "slow", "run": "sleep 30", "timeoutSeconds": 30}],
                              sandbox="off")
        started = time.monotonic()
        got = self.call(cfg, deadline=time.monotonic() + 1)
        self.assertLess(time.monotonic() - started, 15)
        self.assertEqual(got["name"], "slow")
        self.assertTrue(got["timedOut"])

    def test_a_heartbeat_that_raises_ends_the_command_and_comes_out(self):
        cfg = self.with_setup([{"name": "long", "run": "sleep 60", "timeoutSeconds": 120}],
                              sandbox="off")
        pids = []

        def beat():
            raise Interrupt()

        with self.assertRaises(Interrupt):
            self.call(cfg, on_start=pids.append, on_heartbeat=beat, heartbeat_seconds=0.2)
        self.assertEqual(len(pids), 1)
        with self.assertRaises(ProcessLookupError):
            os.killpg(pids[0], 0)

    def test_a_command_that_cannot_start_is_a_failure(self):
        cfg = self.with_setup([{"name": "one", "run": "true", "timeoutSeconds": 30}],
                              sandbox="off")
        with mock.patch.object(ws.fexec, "run", side_effect=OSError("no shell")):
            got = self.call(cfg)
        self.assertEqual(got["name"], "one")
        self.assertIsNone(got["exit"])
        self.assertIn("no shell", got["tail"])


if __name__ == "__main__":
    unittest.main()
