"""factory_workspace: the private clone each build works in, the checkout
verification uses, and their removal, on real temporary repositories. The
work root is a temporary folder (BACKLOG_FACTORY_WORK_DIR) in every test.

A test that starts a sandboxed command carries requires_sandbox (sandboxes
do not nest, and this suite is itself run inside one)."""
import os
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
                             "home": d / "home", "tmp": d / "tmp", "meta": d / "meta.json"})
        self.assertFalse(ws.exists(self.backlog, "BL-001"))
        self.assertIsNone(ws.read_meta(self.backlog, "BL-001"))
        with self.assertRaises(ValueError):
            ws.paths(self.backlog, "../x")

    def test_refused_when_escaped(self):
        with mock.patch.dict(os.environ):
            os.environ.pop(store.WORK_ENV)
            with self.assertRaises(RuntimeError):
                ws.paths(self.backlog, "BL-001")
            with self.assertRaises(RuntimeError):
                ws.remove(self.backlog, "BL-001")
            self.assertEqual(ws.orphans(self.backlog, {"items": []}), [])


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
        got = ws.make(self.backlog, item(), self.base)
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
        ws.make(self.backlog, item(), self.base)
        p = ws.paths(self.backlog, "BL-001")
        (p["repo"] / "leftover.txt").write_text("old attempt\n")
        (p["tmp"]).mkdir(parents=True, exist_ok=True)
        (p["tmp"] / "x").write_text("x")
        ws.make(self.backlog, item(), self.base)
        self.assertFalse((p["repo"] / "leftover.txt").exists())
        self.assertFalse((p["tmp"] / "x").exists())

    def test_a_base_that_is_not_a_commit(self):
        with self.assertRaises(ValueError):
            ws.make(self.backlog, item(), "main")
        with self.assertRaises(fgit.GitError):
            ws.make(self.backlog, item(), "0" * 40)


class CheckoutTest(Project):
    def built(self):
        """A build's branch, made in the clone and collected."""
        made = ws.make(self.backlog, item(), self.base)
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
        # A new checkout replaces what was there.
        (verify / "stray.txt").write_text("from a command\n")
        verify = ws.checkout(self.backlog, item(), head)
        self.assertFalse((verify / "stray.txt").exists())
        self.assertEqual((verify / "tests" / "test_a.py").read_text(), "a, weakened\n")


class RemoveTest(Project):
    def test_remove_with_read_only_files_and_folders(self):
        ws.make(self.backlog, item(), self.base)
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

    def test_no_project_folder(self):
        self.assertEqual(ws.orphans(self.backlog, {"items": []}), [])
        self.assertEqual(ws.sweep(self.backlog, {"items": []}), [])


class SetupTest(Project):
    def setUp(self):
        super().setUp()
        ws.make(self.backlog, item(), self.base)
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
        self.assertIn(f'(subpath "{ws.paths(self.backlog, "BL-001")["dir"]}")', text)
        for rule in fexec.DENY_RULES:
            self.assertIn(rule, text)
        self.assertIn(".ssh", text)
        # Every editor port is closed to set-up too, network or not: the last rule.
        self.assertIn('(remote tcp "localhost:8765")', text.splitlines()[-1])
        self.assertTrue(text.splitlines()[-1].startswith("(deny network-outbound "))

    def test_the_profile_may_not_sit_where_a_command_can_write(self):
        cfg = self.with_setup([{"name": "one", "run": "true", "timeoutSeconds": 30}])
        log = ws.paths(self.backlog, "BL-001")["tmp"] / "setup.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with self.assertRaises(ValueError):
            ws.setup(self.backlog, "BL-001", cfg, self.where, log, "mark-1",
                     time.monotonic() + 60)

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
