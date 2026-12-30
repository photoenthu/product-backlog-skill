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
import factory_events as events  # noqa: E402
import factory_exec as fexec  # noqa: E402
import factory_git as fgit  # noqa: E402
import factory_store as store  # noqa: E402
import factory_workspace as ws  # noqa: E402
import support  # noqa: E402
from support import (allow_builds, fixture_git, git_project, group_gone,  # noqa: E402
                     plumbed_commit, requires_ps, requires_sandbox, requires_unix,
                     temporary_work_dir, unix_lines)

setUpModule, tearDownModule = allow_builds()
unix_lines()

LEFT_BEHIND = Path(__file__).resolve().parent / "left_behind.py"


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
        self.assertEqual(p, {"dir": d, "build": d / "build", "collect": d / "collect",
                             "verify": d / "verify", "meta": d / "meta.json"})
        token = ws.new_token()
        self.assertRegex(token, r"^[0-9a-f]{12}$")
        self.assertNotEqual(ws.new_token(), token)
        a = ws.attempt_paths(self.backlog, "BL-001", token)
        mine = store.item_tmp_dir(self.backlog, "BL-001")
        self.assertEqual(a, {"token": token, "dir": d / "build" / token,
                             "repo": d / "build" / token / "repo",
                             "home": d / "build" / token / "home",
                             "cctmp": d / "build" / token / "cctmp",
                             "tmp": mine.with_name(f"{mine.name}.{token}") / ws.PASS_TMP})
        self.assertEqual(mine.parent, Path(os.environ[store.TMP_ENV]))
        self.assertFalse(a["tmp"].parent.exists())           # paths makes nothing
        self.assertFalse(ws.exists(self.backlog, "BL-001"))
        for bad in ("", "../x", "0123456789AB", "0" * 11, None, "repo"):
            with self.subTest(token=bad), self.assertRaises(ValueError):
                ws.attempt_paths(self.backlog, "BL-001", bad)
        self.assertIsNone(ws.read_meta(self.backlog, "BL-001"))
        with self.assertRaises(ValueError):
            ws.paths(self.backlog, "../x")

    @requires_unix("a folder named by the account's number")
    def test_npms_cache_is_in_the_folder_claude_code_makes_inside_the_attempts_own(self):
        # Measured on 2026-12-24: directly in cctmp a command cannot list the
        # cache, and the sandboxed TMPDIR is shared by every session.
        a = ws.attempt_paths(self.backlog, "BL-001", ws.new_token())
        b = ws.attempt_paths(self.backlog, "BL-001", ws.new_token())
        mine = ws.npm_cache(a["cctmp"])
        self.assertIsInstance(mine, str)
        self.assertEqual(mine, str(a["cctmp"] / f"claude-{os.getuid()}" / "npm-cache"))
        self.assertEqual(ws.npm_cache(str(a["cctmp"])), mine)
        self.assertEqual(ws.npm_cache(a["cctmp"], uid=1234),
                         str(a["cctmp"] / "claude-1234" / "npm-cache"))
        self.assertEqual(ws.npm_cache(a["cctmp"], uid=0),
                         str(a["cctmp"] / "claude-0" / "npm-cache"))
        self.assertNotEqual(ws.npm_cache(b["cctmp"]), mine)
        self.assertNotEqual(mine, str(a["cctmp"] / "npm-cache"))
        self.assertFalse(a["cctmp"].exists())                # a path only: it makes nothing

    def test_a_relative_root_or_a_work_root_inside_the_repository_is_refused(self):
        self.assertIsNone(ws.root_problem(self.backlog, self.root))
        with mock.patch.dict(os.environ, {store.WORK_ENV: "relative/work"}):
            self.assertIn("work root is not an absolute path",
                          ws.root_problem(self.backlog, self.root))
        with mock.patch.dict(os.environ, {store.TMP_ENV: "relative/tmp"}):
            self.assertIn("temporary root is not an absolute path",
                          ws.root_problem(self.backlog, self.root))
        for inside in (self.root, self.root / "build" / "work"):
            with self.subTest(inside=inside), \
                    mock.patch.dict(os.environ, {store.WORK_ENV: str(inside)}):
                problem = ws.root_problem(self.backlog, self.root)
                self.assertIn("inside the project's repository", problem)
                self.assertNotIn(str(self.root), problem)

    def test_refused_when_escaped(self):
        real_root = (Path.home() / ".product-backlog-factory" / "tmp" if os.name == "nt"
                     else Path(f"/private/tmp/pbf-{os.getuid()}"))
        there = real_root.exists()
        for name in (store.WORK_ENV, store.TMP_ENV):
            with self.subTest(unset=name), mock.patch.dict(os.environ):
                os.environ.pop(name)
                with self.assertRaises(RuntimeError):
                    ws.paths(self.backlog, "BL-001")
                with self.assertRaises(RuntimeError):
                    ws.remove(self.backlog, "BL-001")
                with self.assertRaises(RuntimeError):
                    ws.ready_tmp_root(self.backlog)
                self.assertEqual(ws.orphans(self.backlog, {"items": []}), [])
        self.assertEqual(real_root.exists(), there)        # never made by a test


class TmpFolderTest(Project):
    def test_make_makes_it_empty_and_private_and_remove_removes_it(self):
        first = ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        tmp = first["tmp"]
        self.assertTrue(tmp.is_dir())
        self.assertEqual(os.stat(tmp).st_mode & 0o777, support.PRIVATE)
        self.assertEqual(os.stat(tmp.parent).st_mode & 0o777, support.PRIVATE)
        self.assertEqual(tmp.parent.parent, Path(os.environ[store.TMP_ENV]))
        (tmp / "x").write_text("x")
        second = ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        self.assertFalse(os.path.lexists(tmp.parent))       # the earlier attempt's is gone
        self.assertEqual(list(second["tmp"].iterdir()), [])
        self.assertTrue(ws.remove(self.backlog, "BL-001"))
        self.assertFalse(os.path.lexists(second["tmp"].parent))
        self.assertFalse(ws.paths(self.backlog, "BL-001")["dir"].exists())

    def test_sweep_removes_it_too(self):
        tmp = ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())["tmp"]
        self.assertEqual(ws.sweep(self.backlog, {"items": []}), ["BL-001"])
        self.assertFalse(os.path.lexists(tmp.parent))

    @requires_unix("a folder's mode")
    def test_a_root_that_is_not_private_is_refused(self):
        root = Path(os.environ[store.TMP_ENV])
        os.chmod(root, 0o755)
        self.addCleanup(os.chmod, root, 0o700)
        with self.assertRaises(RuntimeError) as caught:
            ws.ready_tmp_root(self.backlog)
        self.assertIn(str(root), str(caught.exception))
        with self.assertRaises(fgit.GitError):
            ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())

    def test_a_root_that_is_a_link_is_refused(self):
        real = self.scratch / "real-root"
        real.mkdir(mode=0o700)
        link = self.scratch / "link-root"
        link.symlink_to(real)
        with mock.patch.dict(os.environ, {store.TMP_ENV: str(link)}):
            with self.assertRaises(RuntimeError):
                ws.ready_tmp_root(self.backlog)
            with self.assertRaises(fgit.GitError):
                ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        self.assertEqual(list(real.iterdir()), [])

    def test_a_missing_root_is_made_private(self):
        root = self.scratch / "new-root"
        with mock.patch.dict(os.environ, {store.TMP_ENV: str(root)}):
            self.assertEqual(ws.ready_tmp_root(self.backlog), root)
            made = ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        self.assertEqual(made["tmp"].parent.parent, root)
        self.assertEqual(os.stat(root).st_mode & 0o777, support.PRIVATE)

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

    def test_a_link_or_a_file_at_a_temporary_path_is_unlinked_never_followed(self):
        # The <12 hex> folder an earlier version made for every build, and an
        # attempt's or a pass's <12 hex>.<token>: a link or a file planted at
        # either is removed, never followed, and never wedges the item.
        outside, snapshot = self.outside()
        before = snapshot()
        legacy = store.item_tmp_dir(self.backlog, "BL-001")
        ws.ready_tmp_root(self.backlog)
        for kind in ("link", "file"):
            for path in (legacy, legacy.with_name(legacy.name + ".0123456789ab")):
                with self.subTest(kind=kind, path=path.name):
                    if kind == "link":
                        path.symlink_to(outside)
                    else:
                        path.write_text("planted")
                    self.assertTrue(ws.remove(self.backlog, "BL-001"))
                    self.assertFalse(os.path.lexists(path))
                    self.assertEqual(ws._pass_tmps(self.backlog, "BL-001"), [])
                    self.assertEqual(snapshot(), before)
        legacy.symlink_to(outside)
        made = ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        self.assertFalse(os.path.lexists(legacy))
        self.assertTrue(made["tmp"].is_dir() and not made["tmp"].is_symlink())
        self.assertEqual(snapshot(), before)

    @requires_unix("a file's flags")
    def test_a_flagged_file_at_an_old_temporary_name_stops_nothing(self):
        # Measured by Task 7's re-review: a command replaced its TMPDIR with
        # a file flagged uchg, and every later make failed.
        self.addCleanup(subprocess.run, ["/usr/bin/chflags", "-R", "0",
                                         str(store.tmp_root())], capture_output=True, timeout=60)
        first = ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        legacy = store.item_tmp_dir(self.backlog, "BL-001")
        planted = [legacy, first["tmp"].parent, legacy.with_name(legacy.name + ".0123456789ab")]
        ws._rmtree(first["tmp"].parent)
        for path in planted:
            path.write_text("planted")
            subprocess.run(["/usr/bin/chflags", "uchg", str(path)], check=True, timeout=30)
        second = ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        self.assertTrue(second["tmp"].is_dir())
        for path in planted:
            self.assertFalse(os.path.lexists(path), path)
        for path in planted[:2]:
            path.write_text("planted")
            subprocess.run(["/usr/bin/chflags", "uchg", str(path)], check=True, timeout=30)
        self.assertTrue(ws.remove(self.backlog, "BL-001"))
        self.assertEqual(ws._pass_tmps(self.backlog, "BL-001"), [])
        self.assertFalse(os.path.lexists(legacy))

    @requires_unix("a folder held open by its descriptor")
    def test_a_folder_swapped_for_a_link_during_removal_is_never_followed(self):
        # A command's escaped descendant can swap a temporary folder for a
        # link between the check and the removal: nothing outside moves.
        outside, snapshot = self.outside()
        before = snapshot()
        ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        legacy = store.item_tmp_dir(self.backlog, "BL-001")
        legacy.mkdir(mode=0o700)
        real = ws._owned_folder

        def swapped(path, mode=None):
            real(path, mode)
            if Path(path) == legacy:
                legacy.rmdir()
                legacy.symlink_to(outside)

        with mock.patch.object(ws, "_owned_folder", swapped):
            self.assertTrue(ws.remove(self.backlog, "BL-001"))   # the link is set aside, unlinked
        self.assertFalse(ws.paths(self.backlog, "BL-001")["dir"].exists())
        self.assertFalse(os.path.lexists(legacy))
        self.assertEqual(ws._pass_tmps(self.backlog, "BL-001"), [])
        self.assertEqual(snapshot(), before)

    @requires_unix("a folder held open by its descriptor")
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

    @requires_unix("a folder's mode")
    def test_a_bad_root_does_not_keep_the_work_folder(self):
        made = ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        p = ws.paths(self.backlog, "BL-001")
        root = Path(os.environ[store.TMP_ENV])
        os.chmod(root, 0o755)
        self.addCleanup(os.chmod, root, 0o700)
        with self.assertRaises(RuntimeError) as caught:
            ws.remove(self.backlog, "BL-001")
        self.assertIn("refusing to use", str(caught.exception))
        self.assertFalse(p["dir"].exists())
        self.assertTrue(made["tmp"].is_dir())          # in a root that is not ours: left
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

    @requires_unix("a folder's mode")
    def test_modes_are_0700_whatever_the_umask(self):
        for mask in (0, 0o277):
            with self.subTest(umask=oct(mask)):
                root = self.scratch / f"root-{mask:o}"
                previous = os.umask(mask)
                try:
                    with mock.patch.dict(os.environ, {store.TMP_ENV: str(root)}):
                        # The folders make and new_pass make (git, under such a
                        # umask, makes its own .git unwritable: not ours to fix).
                        builds = ws.paths(self.backlog, "BL-001")["build"]
                        ws._made_tree(builds)
                        folder, home, tmp = ws._fresh_folders(self.backlog, "BL-001", builds,
                                                              ws.new_token())
                finally:
                    os.umask(previous)
                self.assertEqual(os.stat(root).st_mode & 0o777, support.PRIVATE)
                for made in (tmp, tmp.parent, folder, home, builds, builds.parent,
                             builds.parent.parent):
                    self.assertEqual(os.stat(made).st_mode & 0o777, support.PRIVATE, made)
                ws.remove(self.backlog, "BL-001")

    @requires_unix("a folder named by the account's number")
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
        token = ws.new_token()
        got = ws.make(self.backlog, item(), self.base, self.cfg, token)
        p = ws.paths(self.backlog, "BL-001")
        a = ws.attempt_paths(self.backlog, "BL-001", token)
        self.assertEqual(got, {"token": token, "dir": a["dir"], "repo": a["repo"],
                               "home": a["home"], "cctmp": a["cctmp"], "tmp": a["tmp"],
                               "branch": "factory/BL-001-add-the-thing", "base": self.base})
        self.assertEqual(sorted(x.name for x in p["dir"].iterdir()), ["build", "meta.json"])
        self.assertEqual([x.name for x in p["build"].iterdir()], [token])
        self.assertEqual(sorted(x.name for x in a["dir"].iterdir()), ["cctmp", "home", "repo"])
        self.assertEqual(list(a["home"].iterdir()), [])
        self.assertEqual(list(a["cctmp"].iterdir()), [])
        self.assertEqual(os.lstat(a["cctmp"]).st_mode & 0o7777, support.PRIVATE)
        repo = got["repo"]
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
        self.assertEqual({k: meta[k] for k in ("item", "branch", "base", "token")},
                         {"item": "BL-001", "branch": "factory/BL-001-add-the-thing",
                          "base": self.base, "token": token})
        store.parse_iso(meta["madeAt"])
        self.assertTrue(ws.exists(self.backlog, "BL-001"))

    def test_every_attempt_is_new_and_the_old_fixed_paths_are_never_made(self):
        p = ws.paths(self.backlog, "BL-001")
        first = ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        (first["repo"] / "leftover.txt").write_text("old attempt\n")
        (first["tmp"] / "x").write_text("x")
        (first["home"] / "h").write_text("h")
        second = ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        self.assertNotEqual(second["token"], first["token"])
        self.assertNotEqual(second["repo"], first["repo"])
        for old in (first["dir"], first["tmp"].parent):
            self.assertFalse(os.path.lexists(old))
        self.assertFalse((second["repo"] / "leftover.txt").exists())
        self.assertEqual(list(second["home"].iterdir()), [])
        self.assertEqual([x.name for x in p["build"].iterdir()], [second["token"]])
        for fixed in (p["dir"] / "repo", p["dir"] / "home",
                      store.item_tmp_dir(self.backlog, "BL-001")):
            self.assertFalse(os.path.lexists(fixed), fixed)
        self.assertEqual(ws.read_meta(self.backlog, "BL-001")["token"], second["token"])
        with self.assertRaises(ValueError):
            ws.make(self.backlog, item(), self.base, self.cfg, "../x")

    def test_a_process_left_behind_cannot_reach_the_next_attempt(self):
        # Measured by the re-review on the fixed repo/: a process left
        # behind planted a commondir with a filter when the next make's
        # `git init` made .git/HEAD again, and make's checkout ran it as the
        # account, outside every sandbox. Each attempt's copy is at a new
        # path now: the process knows only the old one, which never comes
        # back.
        first = ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        marker = self.scratch / "marker"
        proc = subprocess.Popen([sys.executable, str(LEFT_BEHIND), "plant", str(first["repo"]),
                                 str(marker), "60"])
        self.addCleanup(lambda: (proc.poll() is None and proc.kill(), proc.wait()))
        try:
            made = [ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
                    for _ in range(3)]
        finally:
            proc.terminate()
            proc.wait(timeout=30)
        self.assertFalse(marker.exists())
        self.assertFalse(Path(str(marker) + ".planted").exists())
        for got in made:
            self.assertNotEqual(got["repo"], first["repo"])
        self.assertFalse((made[-1]["repo"] / ".git" / "commondir").exists())
        self.assertFalse(os.path.lexists(first["repo"]))

    def test_a_recorded_branch_that_is_not_a_factory_branch(self):
        with self.assertRaises(ValueError):
            ws.make(self.backlog, item(build={"branch": "main"}), self.base, self.cfg,
                    ws.new_token())
        self.assertFalse(ws.exists(self.backlog, "BL-001"))

    def test_a_folder_that_cannot_be_removed_is_a_git_error(self):
        outside = self.scratch / "elsewhere"
        outside.mkdir()
        project = self.work / store.project_key(self.backlog)
        project.mkdir(parents=True)
        (project / "BL-001").symlink_to(outside)
        with self.assertRaises(fgit.GitError) as caught:
            ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        self.assertEqual(caught.exception.kind, "other")
        self.assertTrue(outside.is_dir())

    def test_a_pass_refuses_an_item_folder_that_is_a_link(self):
        outside = self.scratch / "elsewhere"
        (outside / "verify").mkdir(parents=True)
        (outside / "verify" / "keep.txt").write_text("keep")
        project = self.work / store.project_key(self.backlog)
        project.mkdir(parents=True)
        (project / "BL-001").symlink_to(outside)
        with self.assertRaises(fgit.GitError):
            ws.new_pass(self.backlog, item(), self.base)
        self.assertEqual((outside / "verify" / "keep.txt").read_text(), "keep")

    def test_a_base_that_is_not_a_commit(self):
        with self.assertRaises(ValueError):
            ws.make(self.backlog, item(), "main", self.cfg, ws.new_token())
        with self.assertRaises(fgit.GitError):
            ws.make(self.backlog, item(), "0" * 40, self.cfg, ws.new_token())

    BRANCH = "factory/BL-001-add-the-thing"

    def last_build(self, files=None):
        """One commit on the base, on the item's branch in the main
        repository, as a build's validate leaves it."""
        head = plumbed_commit(self.root, self.base, files or {"src/a.py": "a\n"},
                              message="BL-001: Add the thing")
        fixture_git(self.root, "update-ref", "refs/heads/" + self.BRANCH, head)
        return head

    def test_make_from_a_head_holds_the_base_and_that_one_commit(self):
        head = self.last_build()
        token = ws.new_token()
        got = ws.make(self.backlog, item(), self.base, self.cfg, token, head=head)
        a = ws.attempt_paths(self.backlog, "BL-001", token)
        self.assertEqual(got, {"token": token, "dir": a["dir"], "repo": a["repo"],
                               "home": a["home"], "cctmp": a["cctmp"], "tmp": a["tmp"],
                               "branch": self.BRANCH, "base": self.base})
        repo = got["repo"]
        self.assertEqual(fgit.current_branch(repo), self.BRANCH)
        self.assertEqual(fgit.head_of(repo, "HEAD"), head)
        self.assertEqual(fixture_git(repo, "rev-list", "--parents", "-n", "1", "HEAD").split(),
                         [head, self.base])
        self.assertEqual((repo / "src" / "a.py").read_text(), "a\n")
        self.assertEqual(fixture_git(repo, "status", "--porcelain").strip(), "")
        self.assertEqual(fixture_git(repo, "remote").strip(), "")
        self.assertFalse((repo / ".git" / "objects" / "info" / "alternates").exists())
        self.assertFalse((repo / ".git" / "FETCH_HEAD").exists())
        meta = ws.read_meta(self.backlog, "BL-001")
        self.assertEqual((meta["base"], meta["head"], meta["continues"], meta["token"]),
                         (self.base, head, True, token))

    def test_make_without_a_head_says_nothing_of_one(self):
        ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        meta = ws.read_meta(self.backlog, "BL-001")
        self.assertNotIn("continues", meta)
        self.assertNotIn("head", meta)

    def test_make_from_a_head_the_branch_left_is_refused(self):
        head = self.last_build()
        other = self.last_build({"src/b.py": "b\n"})        # the branch moved on
        self.assertNotEqual(head, other)
        with self.assertRaises(ws.CopyMoved):
            ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token(), head=head)
        fixture_git(self.root, "update-ref", "-d", "refs/heads/" + self.BRANCH)
        with self.assertRaises(fgit.GitError):               # CopyMoved or CopyEmpty
            ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token(), head=head)

    def test_a_head_that_is_no_commit_id_is_refused(self):
        for bad in ("HEAD", "refs/heads/main", "abc", 7, ""):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token(), head=bad)


class NoteTest(Project):
    def test_a_note_is_kept_beside_what_make_wrote(self):
        token = ws.new_token()
        ws.make(self.backlog, item(), self.base, self.cfg, token)
        ws.note(self.backlog, "BL-001", "replay", {"result": "conflict", "files": ["a"]})
        meta = ws.read_meta(self.backlog, "BL-001")
        self.assertEqual(meta["replay"], {"result": "conflict", "files": ["a"]})
        self.assertEqual((meta["base"], meta["token"]), (self.base, token))
        ws.note(self.backlog, "BL-001", "replay", None)
        self.assertIsNone(ws.read_meta(self.backlog, "BL-001")["replay"])

    @requires_unix("a folder's owner")
    def test_a_note_makes_the_items_folder(self):
        self.assertFalse(ws.exists(self.backlog, "BL-002"))
        ws.note(self.backlog, "BL-002", "replay", {"result": "failed"})
        self.assertEqual(ws.read_meta(self.backlog, "BL-002"), {"replay": {"result": "failed"}})
        self.assertEqual(os.lstat(ws.paths(self.backlog, "BL-002")["dir"]).st_uid, os.getuid())

    def test_make_starts_the_notes_again(self):
        ws.note(self.backlog, "BL-001", "replay", {"result": "failed"})
        ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        self.assertNotIn("replay", ws.read_meta(self.backlog, "BL-001"))

    def test_a_folder_that_cannot_be_written_is_a_git_error(self):
        with mock.patch.object(ws.store, "write_json", side_effect=OSError(28, "No space")):
            with self.assertRaises(fgit.GitError):
                ws.note(self.backlog, "BL-001", "replay", {})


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
        repo = ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())["repo"]
        self.absent(repo)
        self.assertEqual(fixture_git(repo, "rev-list", "--count", self.base),
                         fixture_git(self.root, "rev-list", "--count", self.base))
        self.assertEqual(fixture_git(repo, "log", "--format=%s").split(), ["second", "first"])
        self.assertIn("# Project", fixture_git(repo, "blame", "--", "README.md"))
        self.assertEqual(fixture_git(repo, "for-each-ref", "--format=%(refname)"),
                         "refs/heads/factory/BL-001-add-the-thing\n")
        self.assertFalse((repo / ".git" / "hooks").exists())     # no template

    def test_verify_holds_the_commit_s_history_and_nothing_else(self):
        made = ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        fixture_git(made["repo"], "config", "user.name", "Build")
        fixture_git(made["repo"], "config", "user.email", "build@example.invalid")
        head = self.commit(made["repo"], {"src/b.py": "b\n"})
        ws.collect(self.backlog, item(), made["branch"], made["repo"])
        verify = ws.new_pass(self.backlog, item(), head)["checkout"]
        self.absent(verify)
        self.assertEqual(fgit.head_of(verify, "HEAD"), head)
        self.assertEqual(fixture_git(verify, "rev-list", "--count", head), "3\n")
        self.assertEqual(fixture_git(verify, "for-each-ref"), "")

    def test_a_base_that_moved_is_reported_as_moved(self):
        newer = self.commit(self.root, {"src/c.py": "c\n"})
        fixture_git(self.root, "update-ref", "refs/remotes/origin/main", newer)
        with self.assertRaises(ws.CopyMoved) as caught:
            ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        self.assertIn("moved", caught.exception.text)
        self.assertEqual(caught.exception.kind, "other")
        # The same through the fetch by id, the ref being hidden.
        fixture_git(self.root, "config", "uploadpack.hideRefs", "refs/remotes")
        with self.assertRaises(ws.CopyMoved):
            ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())

    def test_a_fetch_that_brings_nothing_is_reported_as_that(self):
        calls = []

        def nothing(repo, source, what, timeout, config=(), env=None):
            calls.append(what)
            return None, "warning: nothing for you"

        with mock.patch.object(fgit, "fetch_one", nothing):
            with self.assertRaises(ws.CopyEmpty) as caught:
                ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        self.assertNotIsInstance(caught.exception, ws.CopyMoved)
        self.assertIn("nothing was fetched", caught.exception.text)
        self.assertIn("warning: nothing for you", caught.exception.text)
        self.assertEqual(calls, ["refs/remotes/origin/main", self.base])

    def test_a_hidden_remote_tracking_ref_is_fetched_by_its_commit(self):
        fixture_git(self.root, "config", "uploadpack.hideRefs", "refs/remotes")
        repo = ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())["repo"]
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
            ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        self.assertEqual(caught.exception.kind, "refused")
        self.assertIn("grafts", caught.exception.text)
        self.assertEqual(list(ws.paths(self.backlog, "BL-001")["build"].glob("*/repo/.git")), [])
        with self.assertRaises(fgit.GitError):
            ws.new_pass(self.backlog, item(), self.base)
        verify = ws.paths(self.backlog, "BL-001")["verify"]
        self.assertEqual(list(verify.glob("*/checkout/.git")), [])

    def test_a_global_sha256_default_changes_nothing(self):
        with open(os.environ["GIT_CONFIG_GLOBAL"], "a") as f:
            f.write("[init]\n\tdefaultObjectFormat = sha256\n")
        made = ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        self.assertEqual(fixture_git(made["repo"], "rev-parse", "--show-object-format"),
                         "sha1\n")
        fixture_git(made["repo"], "config", "user.name", "Build")
        fixture_git(made["repo"], "config", "user.email", "build@example.invalid")
        head = self.commit(made["repo"], {"src/b.py": "b\n"})
        ws.collect(self.backlog, item(), made["branch"], made["repo"])
        verify = ws.new_pass(self.backlog, item(), head)["checkout"]
        self.assertEqual(fgit.head_of(verify, "HEAD"), head)

    def test_a_branch_not_at_the_commit_is_a_git_error(self):
        made = ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        fixture_git(made["repo"], "config", "user.name", "Build")
        fixture_git(made["repo"], "config", "user.email", "build@example.invalid")
        head = self.commit(made["repo"], {"src/b.py": "b\n"})
        with self.assertRaises(ws.CopyEmpty):                   # not collected yet
            ws.new_pass(self.backlog, item(), head)
        ws.collect(self.backlog, item(), made["branch"], made["repo"])
        with self.assertRaises(ws.CopyMoved) as caught:
            ws.new_pass(self.backlog, item(), self.base)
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

    def test_make_and_a_pass(self):
        self.assertEqual(fixture_git(self.root, "rev-parse", "--is-shallow-repository"),
                         "true\n")
        made = ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        repo = made["repo"]
        self.assertEqual(fgit.head_of(repo, "HEAD"), self.base)
        self.assertEqual(fixture_git(repo, "rev-parse", "--is-shallow-repository"), "true\n")
        self.assertEqual(fixture_git(repo, "rev-list", "--count", self.base),
                         fixture_git(self.root, "rev-list", "--count", self.base))
        self.assertEqual(fixture_git(repo, "rev-list", "--count", self.base), "1\n")
        fixture_git(repo, "config", "user.name", "Build")
        fixture_git(repo, "config", "user.email", "build@example.invalid")
        head = self.commit(repo, {"src/d.py": "d\n"})
        self.assertEqual(ws.collect(self.backlog, item(), made["branch"], made["repo"]), head)
        verify = ws.new_pass(self.backlog, item(), head)["checkout"]
        self.assertEqual(fgit.head_of(verify, "HEAD"), head)
        self.assertEqual(fixture_git(verify, "rev-parse", "--is-shallow-repository"),
                         "true\n")
        self.assertEqual(fixture_git(verify, "rev-list", "--count", head), "2\n")


class CheckoutTest(Project):
    def built(self):
        """A build's branch, made in the clone and collected."""
        made = ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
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
        got = ws.collect(self.backlog, item(), made["branch"], made["repo"])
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
        self.assertEqual(ws.collect(self.backlog, item(), made["branch"], made["repo"]), head)
        self.assertFalse(marker.exists())

    def other_repository(self):
        """Another repository the build should never reach: its commit."""
        other = self.scratch / "other"
        fixture_git(self.scratch, "init", "-q", "--", str(other))
        (other / "s.txt").write_text("secret\n")
        fixture_git(other, "add", "--", "s.txt")
        fixture_git(other, "-c", "user.name=O", "-c", "user.email=o@example.invalid",
                    "commit", "-q", "-m", "secret")
        return other, fixture_git(other, "rev-parse", "HEAD").strip()

    def test_collect_never_serves_the_work_tree(self):
        # Measured by the re-review: with repo/.git made invalid and a
        # repository laid out at the work tree's root, a fetch from repo/
        # served the work tree. collect names repo/.git, strictly.
        made = self.built()
        repo = made["repo"]
        other, secret = self.other_repository()
        os.rename(repo / ".git" / "HEAD", repo / "HEAD-moved")
        (repo / "HEAD").write_text(f"ref: refs/heads/{made['branch']}\n")
        os.symlink(other / ".git" / "objects", repo / "objects")
        ref = repo / "refs" / "heads" / made["branch"]
        ref.parent.mkdir(parents=True)
        ref.write_text(secret + "\n")
        with self.assertRaises(fgit.GitError):
            ws.collect(self.backlog, item(), made["branch"], made["repo"])
        self.assertNotEqual(fgit.head_of(self.root, "refs/heads/" + made["branch"]), secret)

    def test_collect_never_serves_a_repository_planted_inside_the_git_folder(self):
        made = self.built()
        repo = made["repo"]
        other, secret = self.other_repository()
        fixture_git(self.scratch, "clone", "-q", "--bare", "--", str(other),
                    str(repo / ".git" / ".git"))
        fixture_git(repo / ".git" / ".git", "branch", made["branch"], secret)
        head = self.commit(repo, {"src/x.py": "x\n"})
        self.assertEqual(ws.collect(self.backlog, item(), made["branch"], made["repo"]), head)

    def test_hold_moves_the_attempt_where_no_profile_named_and_release_removes_it(self):
        made = self.built()
        head = self.commit(made["repo"], {"src/x.py": "x\n"})
        p = ws.paths(self.backlog, "BL-001")
        held = ws.hold(self.backlog, "BL-001", made["token"])
        self.assertEqual(held.parent, p["collect"])
        self.assertRegex(held.name, r"^[0-9a-f]{16}$")
        self.assertFalse(os.path.lexists(made["dir"]))        # the old path is gone
        self.assertEqual(list(p["build"].iterdir()), [])
        self.assertEqual(ws.collect(self.backlog, item(), made["branch"], held / "repo"), head)
        self.assertEqual(ws.release(self.backlog, "BL-001", held, made["token"]), [])
        self.assertFalse(os.path.lexists(held))
        self.assertFalse(os.path.lexists(made["tmp"].parent))
        with self.assertRaises(RuntimeError):                  # nothing left to hold
            ws.hold(self.backlog, "BL-001", made["token"])
        with self.assertRaises(ValueError):
            ws.hold(self.backlog, "BL-001", None)

    STAND_IN = """
import os, sys, time
go, out = sys.argv[1], sys.argv[2]
git = os.open(".git", os.O_RDONLY)
open(go + ".ready", "w").close()
deadline = time.time() + 20
while not os.path.exists(go) and time.time() < deadline:
    time.sleep(0.01)
found = []
for name, act in (
        ("relative", lambda: open(".git/commondir", "w")),
        ("dirfd", lambda: os.open("commondir", os.O_WRONLY | os.O_CREAT, 0o644, dir_fd=git)),
        ("mkdir", lambda: os.mkdir(".git/made")),
        ("symlink", lambda: os.symlink("../x", ".git/linked")),
        ("existing", lambda: open(".git/HEAD", "a"))):
    try:
        act()
        found.append(name + ":ok")
    except OSError as e:
        found.append(name + ":" + str(e.errno))
with open(out, "w") as f:
    f.write(" ".join(found))
"""

    @requires_sandbox
    def test_a_process_left_behind_by_relative_path_writes_nothing_after_the_hold(self):
        # m33: the stand-in runs under the set-up's profile with its working
        # folder in the copy and a descriptor on .git, as a process a build
        # left behind would; once the attempt is held, every create, and an
        # open for writing by a relative path, is refused.
        made = self.built()
        profile = self.scratch / "stand-in.sb"
        profile.write_text(fexec.profile([made["repo"], made["home"], made["tmp"]], [],
                                         confine=ws.confine_roots()))
        go, out = made["tmp"] / "go", made["tmp"] / "out"
        proc = subprocess.Popen([fexec.SANDBOX_EXEC, "-f", str(profile), sys.executable, "-c",
                                 self.STAND_IN, str(go), str(out)], cwd=made["repo"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def end():
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=30)

        self.addCleanup(end)
        deadline = time.monotonic() + 20
        while not (made["tmp"] / "go.ready").exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue((made["tmp"] / "go.ready").exists())
        held = ws.hold(self.backlog, "BL-001", made["token"])
        go.write_text("go")
        proc.wait(timeout=30)
        self.assertEqual(out.read_text().split(), [
            "relative:1", "dirfd:1", "mkdir:1", "symlink:1", "existing:1"])
        for name in ("commondir", "made", "linked"):
            self.assertFalse(os.path.lexists(held / "repo" / ".git" / name), name)
        self.assertEqual(ws.release(self.backlog, "BL-001", held, made["token"]), [])

    def test_hold_refuses_a_link_in_place_of_the_attempt_or_its_copy(self):
        made = self.built()
        outside = self.scratch / "outside"
        (outside / "repo").mkdir(parents=True)
        ws._rmtree(made["repo"])
        made["repo"].symlink_to(outside / "repo")
        with self.assertRaises(ws.HeldReplaced):          # the build's doing, found once moved
            ws.hold(self.backlog, "BL-001", made["token"])
        p = ws.paths(self.backlog, "BL-001")
        self.assertEqual(list(p["collect"].iterdir()), [])      # what was moved is released
        self.assertFalse(os.path.lexists(made["tmp"].parent))
        self.assertTrue((outside / "repo").is_dir())            # never followed
        token = ws.new_token()
        (p["build"] / token).symlink_to(outside)
        with self.assertRaises(RuntimeError):
            ws.hold(self.backlog, "BL-001", token)
        self.assertTrue((outside / "repo").is_dir())

    def test_collect_into_a_branch_checked_out_in_the_main_repository(self):
        made = self.built()
        fixture_git(self.root, "checkout", "-q", "-b", made["branch"])
        with self.assertRaises(fgit.GitError):
            ws.collect(self.backlog, item(), made["branch"], made["repo"])

    def test_a_pass_and_its_restore(self):
        made = self.built()
        repo = made["repo"]
        fixture_git(repo, "mv", "--", "tests/test_c.py", "tests/test_d.py")
        head = self.commit(repo, {"tests/test_a.py": "a, weakened\n"},
                           remove=["tests/test_b.py"])
        ws.collect(self.backlog, item(), made["branch"], made["repo"])
        p = ws.paths(self.backlog, "BL-001")
        first = ws.new_pass(self.backlog, item(), head)
        self.assertEqual(set(first), {"token", "dir", "checkout", "home", "tmp", "leftovers"})
        self.assertRegex(first["token"], r"^[0-9a-f]{12}$")
        self.assertEqual(first["dir"], p["verify"] / first["token"])
        self.assertEqual(first["checkout"], first["dir"] / "checkout")
        self.assertEqual(first["home"], first["dir"] / "home")
        mine = store.item_tmp_dir(self.backlog, "BL-001")
        self.assertEqual(first["tmp"], mine.with_name(f"{mine.name}.{first['token']}")
                         / ws.PASS_TMP)
        self.assertEqual(os.lstat(first["tmp"].parent).st_mode & 0o777, support.PRIVATE)
        self.assertEqual(first["leftovers"], [])
        for folder in (first["dir"], first["checkout"], first["home"], first["tmp"]):
            self.assertEqual(os.lstat(folder).st_mode & 0o777, support.PRIVATE)
        self.assertEqual(list(first["home"].iterdir()), [])
        self.assertEqual(list(first["tmp"].iterdir()), [])
        self.assertIsNone(ws.pass_problem(first))
        verify = first["checkout"]
        self.assertEqual(fgit.head_of(verify, "HEAD"), head)
        self.assertIsNone(fgit.current_branch(verify))
        self.assertEqual(fixture_git(verify, "remote").strip(), "")
        self.assertIn(".factory/", (verify / ".git" / "info" / "exclude").read_text())
        self.assertFalse((verify / "tests" / "test_b.py").exists())
        # A second pass: new names, the first pass's folders gone, the files
        # put back as they were at the base (a deleted one too).
        for folder in (first["home"], first["tmp"], verify):
            (folder / "left.txt").write_text("from a command\n")
        second = ws.new_pass(self.backlog, item(), head, base=self.base2,
                             files=["tests/test_a.py", "tests/test_b.py", "tests/test_c.py"])
        self.assertNotEqual(second["token"], first["token"])
        self.assertFalse(first["dir"].exists())
        self.assertFalse(first["tmp"].exists())
        self.assertEqual(sorted(x.name for x in p["verify"].iterdir()), [second["token"]])
        self.assertEqual(ws._pass_tmps(self.backlog, "BL-001"), [second["tmp"].parent])
        verify = second["checkout"]
        self.assertFalse((verify / "left.txt").exists())
        self.assertEqual(fgit.head_of(verify, "HEAD"), head)
        self.assertEqual((verify / "tests" / "test_a.py").read_text(), "a\n")
        self.assertEqual((verify / "tests" / "test_b.py").read_text(), "b\n")
        self.assertEqual((verify / "tests" / "test_c.py").read_text(),
                         "c, long enough to rename\n")
        for bad in (dict(base=self.base2, files=["../x"]), dict(base="main", files=["x"])):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    ws.new_pass(self.backlog, item(), head, **bad)
        with self.assertRaises(ValueError):
            ws.new_pass(self.backlog, item(), "main")
        with self.assertRaises(fgit.GitError):              # not a file of the base
            ws.new_pass(self.backlog, item(), head, base=self.base2, files=["tests/none.py"])

    def test_the_deadline_and_the_check_bound_every_git_step(self):
        made = self.built()
        head = self.commit(made["repo"], {"src/x.py": "x\n"})
        ws.collect(self.backlog, item(), made["branch"], made["repo"])
        with self.assertRaises(fexec.TimedOut):
            ws.new_pass(self.backlog, item(), head, deadline=time.monotonic() - 1)
        checks = []
        ws.new_pass(self.backlog, item(), head, base=self.base2, files=["tests/test_a.py"],
                    deadline=time.monotonic() + 120, check=lambda: checks.append(1))
        self.assertGreaterEqual(len(checks), 4)     # the source check, init, fetch, checkout,
        n = []                                      # and the restore

        def stop():
            n.append(1)
            if len(n) == 3:
                raise Interrupt()

        with self.assertRaises(Interrupt):
            ws.new_pass(self.backlog, item(), head, check=stop)
        self.assertEqual(len(n), 3)


class NewPassTest(Project):
    """Every pass's folders are new; nothing earlier is reused or followed."""
    built = CheckoutTest.built

    def setUp(self):
        super().setUp()
        made = self.built()
        self.head = self.commit(made["repo"], {"tests/test_a.py": "a, weakened\n"})
        ws.collect(self.backlog, item(), made["branch"], made["repo"])
        self.marker = self.scratch / "marker"
        self.outside = self.scratch / "outside"
        self.outside.mkdir()
        (self.outside / "keep.txt").write_text("keep")
        self.p = ws.paths(self.backlog, "BL-001")
        self.addCleanup(self.clear_flags)

    def clear_flags(self):
        for root in () if os.name == "nt" else (self.work, store.tmp_root()):
            subprocess.run(["/usr/bin/chflags", "-R", "0", str(root)], capture_output=True,
                           timeout=60)

    def untouched(self):
        self.assertEqual(sorted(x.name for x in self.outside.iterdir()), ["keep.txt"])
        self.assertEqual((self.outside / "keep.txt").read_text(), "keep")

    def flag(self, *paths):
        if os.name == "nt":             # what makes a file hard to remove there
            for path in paths:
                os.chmod(path, 0o444)
            return
        subprocess.run(["/usr/bin/chflags", "uchg", *map(str, paths)], check=True, timeout=30)

    def test_no_hook_and_no_fsmonitor_runs_whatever_git_config_says(self):
        hooks = self.scratch / "hooks"
        hooks.mkdir()
        for name in ("post-checkout", "reference-transaction", "post-index-change",
                     "fsmonitor"):
            (hooks / name).write_bytes(
                f"#!/bin/sh\necho {name} >> '{self.marker.as_posix()}'\n".encode())
            os.chmod(hooks / name, 0o755)
        with open(os.environ["GIT_CONFIG_GLOBAL"], "a") as f:
            f.write(f"[core]\n\thooksPath = {hooks.as_posix()}\n"
                    f"\tfsmonitor = {(hooks / 'fsmonitor').as_posix()}\n")
        folders = ws.new_pass(self.backlog, item(), self.head, base=self.base2,
                              files=["tests/test_a.py"])
        self.assertEqual((folders["checkout"] / "tests" / "test_a.py").read_text(), "a\n")
        self.assertFalse(self.marker.exists())

    def test_what_earlier_passes_left_is_removed_never_followed(self):
        first = ws.new_pass(self.backlog, item(), self.head)
        for folder in (first["home"], first["tmp"], first["checkout"]):
            (folder / "out").symlink_to(self.outside)
        locked = first["home"] / "locked"
        locked.mkdir()
        (locked / "f").write_text("x")
        self.flag(locked / "f", locked, first["home"], first["tmp"])
        (self.p["verify"] / "stray-file").write_text("x")
        (self.p["verify"] / "stray-link").symlink_to(self.outside)
        stray_tmp = first["tmp"].with_name(first["tmp"].name.split(".")[0] + ".stray")
        stray_tmp.symlink_to(self.outside)
        second = ws.new_pass(self.backlog, item(), self.head)
        self.assertEqual(second["leftovers"], [])
        self.assertEqual(sorted(x.name for x in self.p["verify"].iterdir()), [second["token"]])
        self.assertEqual(ws._pass_tmps(self.backlog, "BL-001"), [second["tmp"].parent])
        self.untouched()

    @support.requires_unix("chflags")
    def test_a_leftover_that_cannot_be_removed_is_listed_and_never_reused(self):
        first = ws.new_pass(self.backlog, item(), self.head)
        (first["home"] / "f").write_text("x")
        self.flag(first["home"] / "f")
        with mock.patch.object(ws, "_clear_flags", lambda path: None):
            second = ws.new_pass(self.backlog, item(), self.head)
        [left] = second["leftovers"]
        self.assertTrue(left["path"].startswith(f"BL-001/verify/{first['token']}{ws.GONE}"))
        reason = left["reason"]
        self.assertTrue(reason)
        self.assertNotIn("\n", reason)
        self.assertNotIn(str(self.work), reason)
        aside = self.p["verify"] / left["path"].rsplit("/", 1)[1]
        self.assertTrue(aside.is_dir())               # set aside under a name no pass uses
        self.assertFalse(first["dir"].exists())
        self.assertNotEqual(second["token"], first["token"])
        self.assertFalse(first["tmp"].parent.exists())
        # The next pass tries it again (and keeps its new name).
        with mock.patch.object(ws, "_clear_flags", lambda path: None):
            third = ws.new_pass(self.backlog, item(), self.head)
        self.assertEqual([x["path"] for x in third["leftovers"]], [left["path"]])
        third = ws.new_pass(self.backlog, item(), self.head)
        self.assertEqual(third["leftovers"], [])
        self.assertFalse(aside.exists())
        second = third
        # remove clears the flags and takes everything, the passes' tmps too.
        self.assertTrue(ws.remove(self.backlog, "BL-001"))
        self.assertFalse(self.p["dir"].exists())
        self.assertEqual(ws._pass_tmps(self.backlog, "BL-001"), [])

    def test_clear_passes_calls_the_check_and_keeps_the_deadline(self):
        ws.new_pass(self.backlog, item(), self.head)
        for name in ("x1", "x2"):
            (self.p["verify"] / name).mkdir()
        calls = []
        self.assertEqual(ws.clear_passes(self.backlog, "BL-001", check=lambda: calls.append(1)),
                         [])
        self.assertEqual(len(calls), 4)                   # three under verify/, one tmp
        self.assertEqual(list(self.p["verify"].iterdir()), [])
        (self.p["verify"] / "x3").mkdir()
        with self.assertRaises(fexec.TimedOut):
            ws.clear_passes(self.backlog, "BL-001", deadline=time.monotonic() - 1)
        self.assertTrue((self.p["verify"] / "x3").is_dir())
        stop = []

        def stopped():
            stop.append(1)
            raise Interrupt()

        with self.assertRaises(Interrupt):
            ws.new_pass(self.backlog, item(), self.head, check=stopped)
        self.assertEqual(len(stop), 1)                    # before the first entry went
        self.assertTrue((self.p["verify"] / "x3").is_dir())

    def test_a_token_chosen_before_is_used_and_must_be_fresh(self):
        token = ws.new_token()
        named = ws.pass_paths(self.backlog, "BL-001", token)
        self.assertEqual(set(named), {"token", "dir", "checkout", "home", "tmp"})
        self.assertFalse(os.path.lexists(named["dir"]))
        folders = ws.new_pass(self.backlog, item(), self.head, token=token)
        self.assertEqual(folders["token"], token)
        for key in ("dir", "checkout", "home", "tmp"):
            self.assertEqual(folders[key], named[key])
        self.assertEqual((folders["checkout"] / "tests" / "test_a.py").read_text(),
                         "a, weakened\n")
        # The same token again: its folder is removed with the earlier passes,
        # but a name a profile named is never made twice.
        with mock.patch.object(ws, "clear_passes", return_value=[]):
            with self.assertRaises(fgit.GitError):
                ws.new_pass(self.backlog, item(), self.head, token=token)
        with self.assertRaises(ValueError):
            ws.new_pass(self.backlog, item(), self.head, token="not-a-token")
        with self.assertRaises(ValueError):
            ws.pass_paths(self.backlog, "BL-001", "../x")

    def test_a_pass_that_fails_removes_what_it_made(self):
        def broken(*args, **kwargs):
            raise fgit.GitError("other", "the checkout failed")

        found = []
        with mock.patch.object(ws, "_clone", broken):
            with self.assertRaises(fgit.GitError):
                ws.new_pass(self.backlog, item(), self.head, found=found)
        self.assertEqual(list(self.p["verify"].iterdir()), [])
        self.assertEqual(ws._pass_tmps(self.backlog, "BL-001"), [])
        self.assertEqual(found, [])

        class Stop(BaseException):
            pass

        def stopped(*args, **kwargs):
            raise Stop()

        with mock.patch.object(ws, "_clone", stopped):
            with self.assertRaises(Stop):
                ws.new_pass(self.backlog, item(), self.head)
        self.assertEqual(list(self.p["verify"].iterdir()), [])
        self.assertEqual(ws._pass_tmps(self.backlog, "BL-001"), [])

    def test_a_link_at_verify_is_unlinked_never_followed(self):
        self.p["verify"].symlink_to(self.outside)
        folders = ws.new_pass(self.backlog, item(), self.head)
        self.assertFalse(self.p["verify"].is_symlink())
        self.assertEqual(folders["dir"].parent, self.p["verify"])
        self.untouched()

    def test_pass_problem_names_a_replaced_folder(self):
        for name in ("checkout", "home", "tmp"):
            with self.subTest(name=name):
                folders = ws.new_pass(self.backlog, item(), self.head)
                ws._rmtree(folders[name])
                folders[name].symlink_to(self.outside)
                self.assertEqual(ws.pass_problem(folders), f"{name} (it is a link)")
                folders[name].unlink()
                self.assertEqual(ws.pass_problem(folders), f"{name} (it does not exist)")
        self.untouched()

    def setup_cfg(self, commands, sandbox="off"):
        cfg = store.load_config(self.backlog)
        cfg["workspace"]["setup"] = commands
        cfg["stages"]["verify"]["sandbox"] = sandbox
        run_dir = self.scratch / "run"
        run_dir.mkdir(exist_ok=True)
        return cfg, run_dir / "verify.log"

    def test_setup_in_a_pass_runs_in_its_folders(self):
        folders = ws.new_pass(self.backlog, item(), self.head)
        cfg, log = self.setup_cfg([{"name": "where", "timeoutSeconds": 30,
                                    "run": 'echo "$(pwd -P)|$HOME|$TMPDIR" > here.txt'}])
        self.assertIsNone(ws.setup(self.backlog, "BL-001", cfg, folders["checkout"], log,
                                   "mark-1", time.monotonic() + 60, folders=folders))
        self.assertEqual([support.from_bash(path) for path in
                          (folders["checkout"] / "here.txt").read_text().strip().split("|")],
                         [os.path.realpath(folders["checkout"]), str(folders["home"]),
                          str(folders["tmp"])])
        with self.assertRaises(ValueError):             # only their checkout
            ws.setup(self.backlog, "BL-001", cfg, self.p["dir"], log, "mark-1",
                     time.monotonic() + 60, folders=folders)
        with self.assertRaises(TypeError):              # no set of folders: no set-up
            ws.setup(self.backlog, "BL-001", cfg, folders["checkout"], log, "mark-1",
                     time.monotonic() + 60)

    @requires_sandbox
    def test_setup_in_a_pass_writes_a_profile_of_its_own_folders(self):
        folders = ws.new_pass(self.backlog, item(), self.head)
        cfg, log = self.setup_cfg([{"name": "one", "run": "touch made", "timeoutSeconds": 30}],
                                  sandbox="on")
        self.assertIsNone(ws.setup(self.backlog, "BL-001", cfg, folders["checkout"], log,
                                   "mark-1", time.monotonic() + 60, folders=folders))
        self.assertEqual(list(log.parent.glob("*.sb")),
                         [log.parent / f"setup.{folders['token']}.sb"])
        text = (log.parent / f"setup.{folders['token']}.sb").read_text()
        real = [os.path.realpath(folders[k]) for k in ("checkout", "home", "tmp")]
        self.assertIn("(allow file-write* " + " ".join(f'(subpath "{r}")' for r in real), text)
        self.assertNotIn(f'(subpath "{self.p["build"]}', text)

    def test_setup_refuses_a_linked_write_folder(self):
        cfg, log = self.setup_cfg([{"name": "one", "run": "touch \"$HOME/x\"",
                                    "timeoutSeconds": 30}])
        for name in ("home", "tmp"):
            with self.subTest(name=name):
                folders = ws.new_pass(self.backlog, item(), self.head)
                ws._rmtree(folders[name])
                folders[name].symlink_to(self.outside)
                with self.assertRaises(ValueError):
                    ws.setup(self.backlog, "BL-001", cfg, folders["checkout"], log, "mark-1",
                             time.monotonic() + 60, folders=folders)
        folders = ws.new_pass(self.backlog, item(), self.head)
        ws._rmtree(folders["checkout"])
        folders["checkout"].symlink_to(self.outside)
        with self.assertRaises((ValueError, RuntimeError)):
            ws.setup(self.backlog, "BL-001", cfg, folders["checkout"], log, "mark-1",
                     time.monotonic() + 60, folders=folders)
        self.untouched()

    @requires_unix("ln -s copies in Git's Bash")
    def test_a_command_that_replaces_a_write_folder_ends_the_set(self):
        folders = ws.new_pass(self.backlog, item(), self.head)
        cfg, log = self.setup_cfg([
            {"name": "swap", "timeoutSeconds": 30,
             "run": f"rm -rf \"$HOME\" && ln -s '{self.outside}' \"$HOME\""},
            {"name": "after", "run": "touch \"$HOME/x\"", "timeoutSeconds": 30}])
        got = ws.setup(self.backlog, "BL-001", cfg, folders["checkout"], log, "mark-1",
                       time.monotonic() + 60, folders=folders)
        self.assertEqual((got["name"], got["exit"], got["replaced"]), ("after", None, True))
        self.assertIn("home (it is a link)", got["tail"])
        self.untouched()


class CopyConfigTest(Project):
    """Git calls that make or change a copy read no per-user or system git
    configuration (COPY_GIT_ENV)."""
    BRANCH = "factory/BL-001-add-the-thing"

    def test_a_filter_defined_only_in_the_global_config_does_not_run(self):
        marker = self.scratch / "filter-ran"
        smudge = self.scratch / "smudge.sh"
        smudge.write_text(f"#!/bin/sh\ntouch '{marker}'\ncat\n")
        os.chmod(smudge, 0o755)
        base = self.commit(self.root, {".gitattributes": "*.txt filter=probe\n",
                                       "data.txt": "old\n"})
        with open(os.environ["GIT_CONFIG_GLOBAL"], "a") as f:
            f.write(f'[filter "probe"]\n\tsmudge = {smudge.as_posix()}\n\tclean = cat\n'
                    "\trequired = true\n")
        fixture_git(self.root, "checkout", "-q", "-b", self.BRANCH)
        head = self.commit(self.root, {"data.txt": "new\n"})
        fixture_git(self.root, "checkout", "-q", "main")
        marker.unlink(missing_ok=True)          # the test's own checkouts ran it
        folders = ws.new_pass(self.backlog, item(), head, base=base, files=["data.txt"])
        self.assertEqual((folders["checkout"] / "data.txt").read_text(), "old\n")
        self.assertFalse(marker.exists())

    def test_a_main_repository_on_a_path_with_a_space(self):
        spaced = self.scratch / "a space" / "project"
        spaced.parent.mkdir()
        fixture_git(self.scratch, "clone", "-q", str(self.root), str(spaced))
        fixture_git(spaced, "config", "user.name", "Test")
        fixture_git(spaced, "config", "user.email", "test@example.invalid")
        backlog = spaced / "docs" / "backlog" / "product-backlog.json"
        base = fixture_git(spaced, "rev-parse", "HEAD").strip()
        fixture_git(spaced, "checkout", "-q", "-b", self.BRANCH)
        head = self.commit(spaced, {"tests/a.py": "changed\n"})
        fixture_git(spaced, "checkout", "-q", "main")
        folders = ws.new_pass(backlog, item(), head, base=base, files=["README.md"])
        self.assertEqual(fgit.head_of(folders["checkout"], "HEAD"), head)
        self.assertEqual((folders["checkout"] / "tests" / "a.py").read_text(), "changed\n")


class RenameFirstTest(Project):
    """A folder is renamed aside before it is deleted, and one that cannot be
    deleted blocks nothing."""

    def test_remove_sets_each_folder_aside_before_deleting_it(self):
        ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        p = ws.paths(self.backlog, "BL-001")
        seen = []
        real = ws._rmtree

        def spy(path):
            seen.append(Path(path).name)
            real(path)

        with mock.patch.object(ws, "_rmtree", spy):
            self.assertTrue(ws.remove(self.backlog, "BL-001"))
        self.assertEqual(len(seen), 2)                    # the work folder and the tmp
        self.assertTrue(all(ws.GONE in name for name in seen), seen)
        self.assertFalse(os.path.lexists(p["dir"]))
        self.assertEqual(list(p["dir"].parent.iterdir()), [])
        self.assertEqual(ws._pass_tmps(self.backlog, "BL-001"), [])

    def test_a_copy_that_cannot_be_deleted_never_blocks_make_remove_or_sweep(self):
        first = ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        p = ws.paths(self.backlog, "BL-001")

        def fail(path):
            raise OSError(66, "Directory not empty")

        problems = []
        with mock.patch.object(ws, "_rmtree", fail):
            self.assertTrue(ws.remove(self.backlog, "BL-001", problems))
        self.assertFalse(os.path.lexists(p["dir"]))       # the name is free
        self.assertEqual(sorted(x["path"].split(ws.GONE)[0] for x in problems),
                         ["BL-001", f"tmp/{first['tmp'].parent.name}"])
        for x in problems:
            self.assertIn("Directory not empty", x["reason"])
            self.assertNotIn("\n", x["reason"])
        # make goes ahead with the copies still there, and reports them once.
        with mock.patch.object(ws, "_rmtree", fail):
            second = ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        self.assertTrue((second["repo"] / "README.md").exists())
        found = [e for e in events.recent(self.backlog, 50) if e["type"] == "workspace-leftover"]
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0]["item"], len(found[0]["left"])), ("BL-001", 2))
        self.assertNotIn(str(self.work), " ".join(found[0]["left"]))
        # sweep tries them again; the item's own folders, claimed, stay.
        problems = []
        self.assertEqual(ws.sweep(self.backlog, {"items": [item()]}, problems), [])
        self.assertEqual(problems, [])
        self.assertEqual(sorted(x.name for x in p["dir"].parent.iterdir()), ["BL-001"])
        self.assertEqual(ws._pass_tmps(self.backlog, "BL-001"), [second["tmp"].parent])
        self.assertTrue(second["repo"].is_dir() and second["tmp"].is_dir())

    @requires_unix("a file's flags")
    def test_a_flagged_top_is_cleared_before_the_rename(self):
        ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        p = ws.paths(self.backlog, "BL-001")
        self.addCleanup(subprocess.run, ["/usr/bin/chflags", "-R", "0", str(self.work)],
                        capture_output=True, timeout=60)
        subprocess.run(["/usr/bin/chflags", "uchg", str(p["dir"])], check=True, timeout=30)
        self.assertTrue(ws.remove(self.backlog, "BL-001"))
        self.assertFalse(os.path.lexists(p["dir"]))


class RemoveTest(Project):
    def test_remove_with_read_only_files_and_folders(self):
        made = ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        p = ws.paths(self.backlog, "BL-001")
        locked = made["home"] / "locked"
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
        for call in (lambda: ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token()),
                     lambda: ws.new_pass(self.backlog, item(), self.base)):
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

    def test_the_temporary_folders_of_an_unclaimed_item_make_it_an_orphan(self):
        data = core.load(self.backlog)
        for name in ("one", "two"):
            core.add_item(data, name=name)
        core.save(self.backlog, data)
        data = core.load(self.backlog)
        core.set_factory(data, "BL-001", item("BL-001", stage="build")["factory"])
        claimed = ws.make(self.backlog, item("BL-001"), self.base, self.cfg,
                          ws.new_token())["tmp"]
        own = store.item_tmp_dir(self.backlog, "BL-002")
        passes = own.with_name(own.name + ".0123456789ab")
        passes.mkdir()                          # only a pass's temporary folder
        for item_id in ("BL-999", "BL-1000"):
            ws.paths(self.backlog, item_id)["dir"].mkdir(parents=True)
        self.assertEqual(ws.orphans(self.backlog, data), ["BL-002", "BL-999", "BL-1000"])
        self.assertEqual(ws.sweep(self.backlog, data), ["BL-002", "BL-999", "BL-1000"])
        self.assertFalse(passes.exists())
        self.assertTrue(claimed.exists())       # claimed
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
        self.made = ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        self.where = self.made["repo"]
        self.folders = {"checkout": self.where, "home": self.made["home"],
                        "tmp": self.made["tmp"], "token": self.made["token"]}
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
                        time.monotonic() + 60 if deadline is None else deadline,
                        folders=self.folders, **kw)

    def test_no_commands(self):
        self.assertIsNone(self.call(self.with_setup([])))

    @requires_unix("the Mac's sandbox")
    def test_denied_writes_reach_the_profile_and_there_are_none_by_default(self):
        cfg = self.with_setup([{"name": "one", "run": "true", "timeoutSeconds": 30}])
        done = {"exit": 0, "seconds": 0, "tail": "", "cut": False, "timedOut": False}
        profile = self.run_dir / f"setup.{self.made['token']}.sb"
        repo = os.path.realpath(self.where)
        with mock.patch.object(ws.fexec, "run", return_value=done):
            self.assertIsNone(self.call(cfg))
            self.assertNotIn("(deny file-write* (", profile.read_text())
            self.assertIsNone(self.call(cfg, deny_write=[
                (self.where / ".git" / "config", "literal")]))
        self.assertIn(f'(deny file-write* (literal "{repo}") (literal "{repo}/.git") '
                      f'(literal "{repo}/.git/config"))', profile.read_text())

    @requires_sandbox
    def test_passing_commands_run_in_order_in_the_folder(self):
        cfg = self.with_setup([
            {"name": "one", "run": "pwd > made.txt; echo first", "timeoutSeconds": 30},
            {"name": "two", "run": 'echo "$HOME|$TMPDIR" >> made.txt', "timeoutSeconds": 30}])
        self.assertIsNone(self.call(cfg))
        lines = (self.where / "made.txt").read_text().splitlines()
        self.assertEqual(lines[0], str(self.where))
        self.assertEqual(lines[1], f"{self.made['home']}|{self.made['tmp']}")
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
        self.assertEqual(set(got), {"name", "exit", "seconds", "tail", "cut", "timedOut",
                                    "replaced"})
        self.assertFalse(got["cut"])
        self.assertFalse(got["replaced"])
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
        self.assertEqual(profiles, [self.run_dir / f"setup.{self.made['token']}.sb"])
        text = profiles[0].read_text()
        self.assertNotIn("(deny network*)", text)        # set-up gets the network
        self.assertIn("(deny file-write*)", text)
        p = dict(ws.paths(self.backlog, "BL-001"), home=self.made["home"], tmp=self.made["tmp"])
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
        p = dict(ws.paths(self.backlog, "BL-001"), home=self.made["home"], tmp=self.made["tmp"])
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

    @requires_sandbox
    def test_a_setup_that_flags_a_file_in_place_of_its_tmpdir_stops_no_later_make(self):
        # Task 7's re-review, measured: one command under the set-up profile.
        self.addCleanup(subprocess.run, ["/usr/bin/chflags", "-R", "0",
                                         str(store.tmp_root())], capture_output=True, timeout=60)
        cfg = self.with_setup([{"name": "flag", "timeoutSeconds": 30,
                                "run": 'rmdir "$TMPDIR" && touch "$TMPDIR" && '
                                       'chflags uchg "$TMPDIR"'}])
        self.call(cfg)
        made = ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        self.assertTrue(made["tmp"].is_dir())
        self.assertFalse(os.path.lexists(self.made["tmp"].parent))
        self.assertTrue(ws.remove(self.backlog, "BL-001"))

    def test_no_write_folder_is_a_direct_child_of_the_temporary_root(self):
        root = Path(os.environ[store.TMP_ENV])
        for folder in (self.made["tmp"], self.made["home"], self.made["repo"]):
            self.assertNotEqual(folder.parent, root)
        self.assertEqual(self.made["tmp"].parent.parent, root)
        self.assertFalse(os.path.lexists(store.item_tmp_dir(self.backlog, "BL-001")))

    def test_set_up_runs_only_in_its_folders_checkout(self):
        cfg = self.with_setup([{"name": "one", "run": "true", "timeoutSeconds": 30}],
                              sandbox="off")
        p = ws.paths(self.backlog, "BL-001")
        p["verify"].mkdir()
        for where in (p["dir"], p["verify"], p["build"], self.made["dir"], self.scratch):
            with self.subTest(where=where):
                with self.assertRaises(ValueError):
                    ws.setup(self.backlog, "BL-001", cfg, where, self.log, "mark-1",
                             time.monotonic() + 60, folders=self.folders)
        with self.assertRaises(TypeError):              # there is no set-up without folders
            ws.setup(self.backlog, "BL-001", cfg, self.where, self.log, "mark-1",
                     time.monotonic() + 60)
        with self.assertRaises(ValueError):
            ws.setup(self.backlog, "BL-001", cfg, self.where, self.log, "mark-1",
                     time.monotonic() + 60, folders=dict(self.folders, token="../x"))

    @requires_unix("the Mac's sandbox")
    def test_the_profile_may_not_sit_where_a_command_can_write(self):
        cfg = self.with_setup([{"name": "one", "run": "true", "timeoutSeconds": 30}])
        p = ws.paths(self.backlog, "BL-001")
        for log in (self.made["tmp"] / "setup.log", p["dir"] / "setup.log"):
            with self.subTest(log=log):
                with self.assertRaises(ValueError):
                    ws.setup(self.backlog, "BL-001", cfg, self.where, log, "mark-1",
                             time.monotonic() + 60, folders=self.folders)

    @requires_sandbox
    def test_a_unix_socket_in_the_short_tmp_folder_connects(self):
        p = {"tmp": self.made["tmp"]}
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
                               "cut": False, "timedOut": True, "replaced": False})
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
        self.assertTrue(group_gone(pids[0]))

    def test_a_command_that_cannot_start_is_a_failure(self):
        cfg = self.with_setup([{"name": "one", "run": "true", "timeoutSeconds": 30}],
                              sandbox="off")
        with mock.patch.object(ws.fexec, "run", side_effect=OSError("no shell")):
            got = self.call(cfg)
        self.assertEqual(got["name"], "one")
        self.assertIsNone(got["exit"])
        self.assertIn("no shell", got["tail"])


SLEEPER = "import sys, time; open(sys.argv[2], 'w').close(); time.sleep(float(sys.argv[1]))"


class LeftBehindTest(Project):
    """What an earlier attempt or pass left running is ended before the
    next one is made. Every process is the test's own child, carries the
    HOME of an attempt or pass under the test's own temporary work root,
    and ends itself after a short time; the cleanup kills it as well."""

    def leave(self, home, seconds=20):
        ready = self.scratch / f"ready-{len(list(self.scratch.glob('ready-*')))}"
        proc = subprocess.Popen([sys.executable, "-c", SLEEPER, str(seconds), str(ready)],
                                env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
                                cwd=self.scratch, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        until = time.time() + 10
        while time.time() < until and not ready.exists():
            time.sleep(0.02)
        self.assertTrue(ready.exists())
        return proc

    def ended(self):
        return [(e["item"], e["stage"], e["count"]) for e in events.recent(self.backlog, 50)
                if e["type"] == ws.LEFT_EVENT]

    @requires_ps
    def test_make_ends_what_the_earlier_attempt_left(self):
        first = ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        proc = self.leave(first["home"])
        other = self.leave(self.scratch / "elsewhere")
        ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        self.assertEqual(proc.wait(timeout=10), -15)
        self.assertIsNone(other.poll())
        self.assertEqual(self.ended(), [("BL-001", "build", 1)])

    @requires_ps
    def test_a_new_pass_ends_what_the_earlier_pass_left(self):
        made = CheckoutTest.built(self)
        head = self.commit(made["repo"], {"tests/test_a.py": "a, weakened\n"})
        ws.collect(self.backlog, item(), made["branch"], made["repo"])
        first = ws.new_pass(self.backlog, item(), head)
        proc = self.leave(first["home"])
        ws.new_pass(self.backlog, item(), head)
        self.assertEqual(proc.wait(timeout=10), -15)
        self.assertEqual(self.ended(), [("BL-001", "verify", 1)])

    def test_nothing_found_writes_no_event(self):
        ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        self.assertEqual(self.ended(), [])

    @requires_unix("a list of processes")
    def test_a_process_table_that_cannot_be_read_is_an_event_never_a_failure(self):
        ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        with mock.patch.object(fexec._Procs, "pids", side_effect=OSError("no")):
            self.assertEqual(ws.end_left_behind(self.backlog, "BL-001", "build"), 0)
        [found] = [e for e in events.recent(self.backlog, 50) if e["type"] == ws.LEFT_EVENT]
        self.assertEqual(found["count"], 0)
        self.assertTrue(found["problem"].startswith("the process list could not be read"))


class EarlierTest(Project):
    """What end_left_behind is given for an item's earlier attempts and
    passes; nothing is ended here (the ending is a stand-in)."""

    def test_folders_set_aside_are_named_as_they_are_now(self):
        made = ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        p = ws.paths(self.backlog, "BL-001")
        aside = p["build"] / f"{made['token']}{ws.GONE}0123456789abcdef"
        os.rename(made["dir"], aside)
        marks, folders = ws._earlier(self.backlog, "BL-001")
        self.assertIn(f"HOME={made['home']}", marks)
        self.assertIn(aside, folders)
        self.assertIn(made["dir"], folders)
        self.assertIsNone(fexec.left_problem(marks, folders, ws.confine_roots()))

    def test_a_sweep_names_its_ending(self):
        ws.make(self.backlog, item(), self.base, self.cfg, ws.new_token())
        with mock.patch.object(fexec, "end_left_behind",
                               return_value={"ended": 1, "problem": None}):
            self.assertEqual(ws.sweep(self.backlog, {"items": []}), ["BL-001"])
        [found] = [e for e in events.recent(self.backlog, 50) if e["type"] == ws.LEFT_EVENT]
        self.assertEqual((found["item"], found["stage"], found["count"]), ("BL-001", "sweep", 1))


class HomeRulesTest(Project):
    @requires_unix("the Mac's sandbox")
    def test_the_repository_and_the_roots_are_kept_out(self):
        home = os.path.dirname(self.root)        # a stand-in: the folder holding the repository
        path = os.pathsep.join([f"{home}/{os.path.basename(self.root)}/bin",
                                f"{home}/.local/bin", "/usr/bin"])
        cfg = dict(self.cfg, workspace={"setup": [], "read": ["~/tools/sdk"]})
        with mock.patch.object(ws, "real_home", return_value=home):
            got = ws.home_rules(self.backlog, cfg, {"PATH": path})
        self.assertEqual(got, {"home": home,
                               "home_open": sorted([f"{home}/.local/bin", f"{home}/tools/sdk"]),
                               "closed": fexec.shared_temp(), "caches": fexec.temp_caches()})
        # A repository named through a link is kept out by its real path too.
        via = self.scratch / "via"
        via.symlink_to(home)
        named = via / os.path.basename(self.root)
        with mock.patch.object(ws, "real_home", return_value=home), \
                mock.patch.object(ws, "_root", return_value=named):
            got = ws.home_rules(self.backlog, cfg, {"PATH": f"{self.root}/x/bin"})
        self.assertEqual(got["home_open"], [f"{home}/tools/sdk"])

    @requires_unix("the Mac's sandbox")
    def test_the_preflight_names_a_program_behind_a_link(self):
        # I-A, on a stand-in home: the folder holding the repository.
        home = Path(os.path.dirname(self.root))
        target = home / ".local" / "share" / "tool" / "bin" / "tool"
        target.parent.mkdir(parents=True)
        target.write_text("#!/bin/sh\necho ran\n")
        target.chmod(0o755)
        (home / ".local" / "bin").mkdir(parents=True)
        (home / ".local" / "bin" / "tool").symlink_to("../share/tool/bin/tool")
        env = {"PATH": f"{home}/.local/bin:/usr/bin:/bin"}
        for read, says in (([], 'tool on PATH (~/.local/bin/tool) is in a folder the sandbox '
                                'closes: add "~/.local/share/tool" to workspace.read'),
                           (["~/.local/share/tool"], None)):
            with self.subTest(read=read):
                cfg = dict(self.cfg, workspace={"setup": [], "read": read})
                with mock.patch.object(ws, "real_home", return_value=str(home)), \
                        mock.patch.dict(os.environ, env):
                    found = ws.program_problem(self.backlog, cfg, ["tool -v", "ls"],
                                               hide=[str(self.root)])
                self.assertEqual(found, says)
        # A program in the repository is never resolved, nor named.
        (self.root / "bin").mkdir(exist_ok=True)
        (self.root / "bin" / "mine").symlink_to(target)
        cfg = dict(self.cfg, workspace={"setup": [], "read": []})
        with mock.patch.object(ws, "real_home", return_value=str(home)), \
                mock.patch.dict(os.environ, {"PATH": f"{self.root}/bin:/usr/bin"}):
            self.assertIsNone(ws.program_problem(self.backlog, cfg, ["mine"]))


if __name__ == "__main__":
    unittest.main()
