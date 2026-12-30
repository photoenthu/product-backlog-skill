"""factory_git: every write-side git call and every gh call of the execution
stages, on real temporary repositories. A test's remote is a local bare
repository (support.git_project) and its gh is a fake named by
BACKLOG_FACTORY_GH_BINARY (support.fake_gh). Nothing here reaches GitHub or
any network address."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))     # support
from support import not_on_windows  # noqa: E402
not_on_windows("release 2: the factory's git and gh")

import os
import random
import subprocess
import sys
import tempfile
import time
import unicodedata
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
from support import fake_gh, fixture_git, git_project, plumbed_commit  # noqa: E402


def fake_binary(test, name, script) -> str:
    """A folder holding an executable `name` (a shell script), put first on
    the PATH for the rest of `test`. Returns the folder."""
    folder = tempfile.TemporaryDirectory()
    test.addCleanup(folder.cleanup)
    path = os.path.join(os.path.realpath(folder.name), name)
    with open(path, "w") as f:
        f.write("#!/bin/sh\n" + script)
    os.chmod(path, 0o755)
    patcher = mock.patch.dict(os.environ, {
        "PATH": os.path.dirname(path) + os.pathsep + os.environ["PATH"]})
    patcher.start()
    test.addCleanup(patcher.stop)
    return os.path.dirname(path)


def gone(pid, seconds=5.0) -> bool:
    """Whether process `pid` has ended (and been reaped by its new parent)
    within `seconds`."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


LINES = (2000, 20_000, "# m: ", "# c: ")     # diff_file's line_max, longest, mark and more
BY_PATH_RUNNERS = {"_run_path", "_call_path", "_stream", "_bounded"}


def path_rule_breaks(source) -> list:
    """The top-level functions of `source` (factory_git's text) that call
    check_path and reach a process other than through BY_PATH_RUNNERS: by a
    call to subprocess or os, or to a function of the module that reaches
    one (worked out from the module's own calls, so a new runner counts)."""
    import ast
    tree = ast.parse(source)
    funcs = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}

    def calls(node):
        names, direct = set(), False
        for n in ast.walk(node):
            if isinstance(n, ast.Call):
                f = n.func
                if isinstance(f, ast.Name):
                    names.add(f.id)
                elif isinstance(f, ast.Attribute):
                    root = f
                    while isinstance(root, ast.Attribute):
                        root = root.value
                    if isinstance(root, ast.Name) and root.id in ("subprocess", "os") \
                            and not (root.id == "os" and f.attr in ("devnull",)):
                        if root.id == "subprocess" or f.attr in ("system", "popen", "spawnv",
                                                                 "execv", "execvp", "killpg",
                                                                 "posix_spawn"):
                            direct = True
        return names & set(funcs), direct

    graph = {name: calls(node) for name, node in funcs.items()}
    reaches = {name for name, (_names, direct) in graph.items() if direct}
    grown = True
    while grown:
        grown = False
        for name, (names, _direct) in graph.items():
            if name not in reaches and names & reaches:
                reaches.add(name)
                grown = True
    breaks = []
    for name, (names, direct) in graph.items():
        if name == "check_path" or "check_path" not in names:
            continue
        others = (names & reaches) - BY_PATH_RUNNERS - path_helpers(graph)
        if direct or others:
            breaks.append(name)
    return breaks


def path_helpers(graph) -> set:
    """The functions that call check_path themselves: one may call another,
    since each is held to the rule on its own."""
    return {name for name, (names, _direct) in graph.items() if "check_path" in names}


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
            fgit.GitError("cosmic", "x")
        self.assertEqual(fgit.GitError("auth", "x").kind, "auth")
        self.assertEqual(fgit.GhError("auth", "x").kind, "auth")
        self.assertTrue(issubclass(fgit.GhError, fgit.GitError))


class RunTest(Project):
    def test_stdout_and_the_environment(self):
        self.assertEqual(fgit.run(self.root, ["rev-parse", "HEAD"]).strip(), self.first)
        seen = {}

        def fake(argv, timeout, env, input=None, cwd=None):
            seen.update(argv=argv, env=env)
            return subprocess.CompletedProcess(argv, 0, "out", "")

        with mock.patch.object(fgit, "_run_group", fake):
            self.assertEqual(fgit.run(self.root, ["status"]), "out")
        self.assertEqual(seen["argv"], ["git", "-C", str(self.root), "status"])
        self.assertEqual(seen["env"]["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual(seen["env"]["GIT_OPTIONAL_LOCKS"], "0")
        self.assertEqual(seen["env"]["PATH"], os.environ["PATH"])

    def test_the_variables_that_aim_git_elsewhere_are_dropped(self):
        other = self.scratch / "other-repo"
        fixture_git(self.scratch, "init", "-q", "-b", "main", str(other))
        names = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                 "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_NAMESPACE",
                 "GIT_EXEC_PATH", "GIT_EXTERNAL_DIFF", "GIT_PAGER", "GIT_EDITOR",
                 "GIT_SEQUENCE_EDITOR", "GIT_SOMETHING_NEW")
        planted = {name: str(other / ".git") for name in names}
        planted.update({"GIT_DIR": str(other / ".git"), "GIT_LITERAL_PATHSPECS": "1",
                        "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.bare",
                        "GIT_CONFIG_VALUE_0": "true",
                        "GIT_CONFIG_PARAMETERS": "'user.name'='Planted'"})
        head = self.commit(files={"src/code.py": "x = 1\n"})
        with mock.patch.dict(os.environ, planted):
            self.assertEqual(fgit.run(self.root, ["rev-parse", "HEAD"]).strip(), head)
            self.assertEqual(fgit.identity(self.root)["name"], "Test")
            # Literal pathspecs would read :(top) as a file name and count 0.
            self.assertEqual(fgit.unpushed_outside(self.root, "origin", "main", "docs"), 1)
            env = fgit._env({})
        for name in planted:
            self.assertNotIn(name, env)
        self.assertEqual(env["GIT_CONFIG_GLOBAL"], os.environ["GIT_CONFIG_GLOBAL"])

    def test_only_the_kept_git_variables_pass(self):
        kept = {name: "x" for name in fgit.ENV_KEEP}
        with mock.patch.dict(os.environ, dict(kept, GIT_SOMETHING_NEW="1", GIT_TRACE="1",
                                              SSH_ASKPASS="/bin/true", HOME="/nowhere")):
            env = fgit._env({"GIT_TERMINAL_PROMPT": "0"})
        self.assertEqual({k for k in env if k.startswith("GIT_")}, set(fgit.ENV_KEEP))
        self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual(env["SSH_ASKPASS"], "/bin/true")
        self.assertEqual(env["HOME"], "/nowhere")

    def test_the_three_that_changed_results_change_nothing(self):
        second = self.commit(files={"README.md": "# Project\nmore\n"})
        third = self.commit(files={"README.md": "# Project\nmore\nand more\n"})
        planted = self.scratch / "planted.gitconfig"
        planted.write_text("[user]\n\tname = Planted\n\temail = p@example.invalid\n")
        blob = subprocess.run(["git", "-C", str(self.root), "hash-object", "-w", "--stdin"],
                              input="*.md -diff\n", capture_output=True, text=True,
                              timeout=30).stdout.strip()
        tree = subprocess.run(["git", "-C", str(self.root), "mktree"],
                              input=f"100644 blob {blob}\t.gitattributes\n",
                              capture_output=True, text=True, timeout=30).stdout.strip()
        shallow = self.scratch / "shallow"
        shallow.write_text(third + "\n")
        with mock.patch.dict(os.environ, {"GIT_CONFIG": str(planted),
                                          "GIT_ATTR_SOURCE": tree,
                                          "GIT_SHALLOW_FILE": str(shallow)}):
            self.assertEqual(fgit.identity(self.root)["name"], "Test")
            self.assertEqual(fgit.sizes(self.root, self.first, third), {"files": 1, "lines": 2})
            self.assertEqual(fgit.commit_count(self.root, self.first, third), 2)

    def test_a_refusal_is_a_git_error(self):
        with self.assertRaises(fgit.GitError) as caught:
            fgit.run(self.root, ["rev-parse", "--verify", "no-such-ref"])
        self.assertEqual(caught.exception.kind, "other")
        self.assertEqual(fgit.run(self.root, ["rev-parse", "--verify", "-q", "nope"],
                                  check=False), "")

    def test_a_timeout_ends_git_s_whole_process_group(self):
        pidfile = self.scratch / "child.pid"
        fake_binary(self, "git", f'sleep 300 &\necho $! > "{pidfile}"\nsleep 300\n')
        started = time.monotonic()
        with self.assertRaises(fgit.GitError) as caught:
            fgit.run(self.root, ["status"], timeout=1)
        self.assertEqual(caught.exception.kind, "timeout")
        self.assertLess(time.monotonic() - started, 30)
        self.assertTrue(gone(int(pidfile.read_text())))

    def test_a_bounded_read_that_times_out_ends_the_group(self):
        pidfile = self.scratch / "child.pid"
        fake_binary(self, "git", f'sleep 300 &\necho $! > "{pidfile}"\nsleep 300\n')
        with self.assertRaises(fgit.GitError) as caught:
            fgit._stream(self.root, ["diff"], 1, lambda stream: (stream.read(), False))
        self.assertEqual(caught.exception.kind, "timeout")
        self.assertTrue(gone(int(pidfile.read_text())))

    def test_a_missing_git(self):
        with mock.patch.dict(os.environ, {"PATH": str(self.scratch / "nothing-here")}):
            with self.assertRaises(fgit.GitError) as caught:
                fgit.run(self.root, ["status"])
        self.assertEqual(caught.exception.kind, "missing")

    def test_credential_failures_are_auth(self):
        texts = (
            "fatal: unable to access 'https://github.com/o/n.git/': "
            "The requested URL returned error: 403",
            "remote: Invalid username or password.\nfatal: Authentication failed for "
            "'https://github.com/o/n.git/'",
            "git@github.com: Permission denied (publickey).\nfatal: Could not read from "
            "remote repository.",
            "fatal: could not read Username for 'https://github.com': terminal prompts disabled",
            "remote: Permission to o/n.git denied to someone.",
        )
        for text in texts:
            with self.subTest(text=text[:40]):
                fake_binary(self, "git", f"cat >&2 <<'EOF'\n{text}\nEOF\nexit 128\n")
                with self.assertRaises(fgit.GitError) as caught:
                    fgit.run(self.root, ["push", "origin", "factory/BL-001-x"])
                self.assertEqual(caught.exception.kind, "auth")
        # fetch_base keeps the auth kind, and calls every other failure network.
        remote = str(self.remote)
        fake_binary(self, "git", 'case "$*" in *get-url*) echo "' + remote + '"; exit 0;; esac\n'
                    "echo 'fatal: Authentication failed for x' >&2\nexit 128\n")
        with self.assertRaises(fgit.GitError) as caught:
            fgit.fetch_base(self.root, "origin", "main")
        self.assertEqual(caught.exception.kind, "auth")
        fake_binary(self, "git", 'case "$*" in *get-url*) echo "' + remote + '"; exit 0;; esac\n'
                    "echo 'fatal: something odd' >&2\nexit 128\n")
        with self.assertRaises(fgit.GitError) as caught:
            fgit.fetch_base(self.root, "origin", "main")
        self.assertEqual(caught.exception.kind, "network")
        fake_binary(self, "git", "echo 'fatal: unable to access: Could not resolve host: "
                                 "github.com' >&2\nexit 128\n")
        with self.assertRaises(fgit.GitError) as caught:
            fgit.run(self.root, ["fetch"])
        self.assertEqual(caught.exception.kind, "network")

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

    def test_parents_of(self):
        second = self.commit(files={"a.txt": "a\n"})
        third = self.commit(files={"b.txt": "b\n"})
        self.assertEqual(fgit.parents_of(self.root, third), [second])
        self.assertEqual(fgit.parents_of(self.root, second), [self.first])
        tree = fixture_git(self.root, "rev-parse", third + "^{tree}").strip()
        merge = fixture_git(self.root, "commit-tree", tree, "-p", third, "-p", self.first,
                            "-m", "merge").strip()
        self.assertEqual(fgit.parents_of(self.root, merge), [third, self.first])
        orphan = fixture_git(self.root, "commit-tree", tree, "-m", "root").strip()
        self.assertEqual(fgit.parents_of(self.root, orphan), [])
        with self.assertRaises(fgit.GitError):
            fgit.parents_of(self.root, "f" * 40)
        for bad in ("--all", "", "a b", 7):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                fgit.parents_of(self.root, bad)


class FetchTest(Project):
    def test_fetch_base_returns_the_remote_commit(self):
        head = self.advance_remote({"up.txt": "up\n"})
        fixture_git(self.root, "update-ref", "refs/remotes/origin/main", self.first)
        self.assertEqual(fgit.fetch_base(self.root, "origin", "main"), head)
        self.assertEqual(fgit.head_of(self.root, "refs/remotes/origin/main"), head)
        self.assertEqual(fgit.head_of(self.root, "main"), self.first)   # local main as it was

    def test_remote_tip_takes_the_exact_branch_name(self):
        # Review of wave 4, finding 8 (probe P5): ls-remote lists
        # refs/heads/a/refs/heads/main for the pattern refs/heads/main, first.
        other = plumbed_commit(self.root, self.first, {"z.md": "z\n"}, message="z")
        fixture_git(self.root, "push", "-q", "origin", f"{other}:refs/heads/a/refs/heads/main")
        self.assertEqual(fgit.remote_tip(self.root, "origin", "main"), self.first)
        self.assertIsNone(fgit.remote_tip(self.root, "origin", "nothere"))

    def test_a_failed_fetch_is_a_network_error(self):
        fixture_git(self.root, "remote", "add", "gone", str(self.scratch / "missing.git"))
        with self.assertRaises(fgit.GitError) as caught:
            fgit.fetch_base(self.root, "gone", "main")
        self.assertEqual(caught.exception.kind, "network")
        self.assertNotIn(str(self.scratch), caught.exception.text)

    def test_no_maintenance_in_the_main_repository(self):
        seen = []
        real = fgit.run

        def spy(root, args, **kw):
            seen.append(list(args))
            return real(root, args, **kw)

        self.advance_remote({"up.txt": "up\n"})
        with mock.patch.object(fgit, "run", spy):
            fgit.fetch_base(self.root, "origin", "main")
            fgit.sync_main(self.root, "origin", "main", "merge")
        acting = [a for a in seen if "fetch" in a or ("merge" in a and "--abort" not in a)]
        self.assertTrue(any("fetch" in a for a in acting))
        self.assertTrue(any("merge" in a for a in acting))
        for args in acting:
            self.assertEqual(args[:4], ["-c", "gc.auto=0", "-c", "maintenance.auto=false"])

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

    def test_sizes_counts_a_rename_once(self):
        text = "".join(f"line {n}\n" for n in range(20))
        base = self.commit(files={"old name.txt": text})
        fixture_git(self.root, "mv", "--", "old name.txt", "new name.txt")
        (self.root / "new name.txt").write_text(text + "one more\n")
        fixture_git(self.root, "add", "--", "new name.txt")
        head = self.commit(files={"c.txt": "c\n"})
        self.assertEqual(fgit.sizes(self.root, base, head), {"files": 2, "lines": 2})

    def write_bytes(self, files) -> str:
        """Write and commit `files` ({path: bytes})."""
        for path, data in files.items():
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_bytes(data)
            fixture_git(self.root, "add", "--", path)
        fixture_git(self.root, "commit", "-q", "-m", "bytes")
        return fixture_git(self.root, "rev-parse", "HEAD").strip()

    def test_diff_file_is_one_files_diff_bounded_and_cut(self):
        base = self.commit(files={"a.txt": "a\n", "b.txt": "b\n"})
        head = self.commit(files={"a.txt": "line\n" * 50, "b.txt": "B\n"})
        text, cut = fgit.diff_file(self.root, base, head, ["a.txt"], 100_000, *LINES)
        self.assertIn("+line\n", text)
        self.assertNotIn("b.txt", text)
        self.assertIs(cut, False)
        self.assertEqual(fgit.diff_file(self.root, base, head, ["a.txt"], 100, *LINES),
                         (None, False))
        long = self.commit(files={"a.txt": "y" * 100_000 + "\r\nshort\n"})
        text, cut = fgit.diff_file(self.root, head, long, ["a.txt"], 100_000,
                                   50, 120, "# m: ", "# c: ")
        self.assertIs(cut, True)
        lines = text.split("\n")
        n = next(i for i, line in enumerate(lines) if line.startswith("+yyy"))
        self.assertEqual(lines[n:n + 4], ["+" + "y" * 49, "# c: " + "y" * 45, "# c: " + "y" * 25,
                                          "# m: the line above was cut at 120 characters"])
        self.assertIn("+short", lines)
        self.assertNotIn("\r", text)

    def test_a_long_line_is_written_whole_in_pieces(self):
        # The pieces joined give the line back: random lines, characters
        # outside the basic plane, invalid bytes and what plain_text replaces.
        rng = random.Random(231)
        letters = "ab #+-@\t\\\u00e9\u200b\u2028\U0001f600\U00020000"
        texts = ["".join(rng.choice(letters) for _ in range(rng.choice((49, 50, 51, 300, 999))))
                 for _ in range(60)]
        texts += ["# c: " * 40, "# m: " * 40, "x" * 49, "x" * 50, "\U0001f600" * 999]
        base = self.commit(files={"a.txt": "a\n"})
        head = self.commit(files={"a.txt": "\n".join(texts) + "\n"})
        text, cut = fgit.diff_file(self.root, base, head, ["a.txt"], 1_000_000,
                                   50, 1000, "# m: ", "# c: ")
        self.assertIs(cut, False)
        self.assertNotIn("\n# m: ", text)
        for line in text.split("\n"):
            # The unit the reviewer's Read tool counts: UTF-16.
            self.assertLessEqual(len(line.encode("utf-16-le")) // 2, 50)
        joined = text.replace("\n# c: ", "").split("\n")
        self.assertEqual([line[1:] for line in joined if line.startswith("+")][1:],
                         [fgit.plain_text(line) for line in texts])

    def test_a_line_of_the_longest_length_is_whole_whatever_its_bytes(self):
        # 19,999 characters of four bytes are past DIFF_READ: read whole all the same.
        base = self.commit(files={"a.txt": "a\n"})
        for count, whole in ((19_999, True), (20_000, False)):
            with self.subTest(count=count):
                head = self.commit(files={"a.txt": "\U0001f600" * count + "\n"})
                text, cut = fgit.diff_file(self.root, base, head, ["a.txt"], 100_000, *LINES)
                self.assertIs(cut, not whole)
                self.assertEqual(text.count("\U0001f600"), 19_999)
                self.assertEqual("was cut at 20000 characters" in text, not whole)

    def test_the_marks_of_the_pieces_count_toward_the_limit(self):
        base = self.commit(files={"a.txt": "a\n"})
        head = self.commit(files={"a.txt": "y" * 500 + "\n"})
        args = (self.root, base, head, ["a.txt"])
        text, _cut = fgit.diff_file(*args, 100_000, 50, 1000, "# m: ", "# c: ")
        self.assertGreater(text.count("\n# c: "), 9)
        self.assertEqual(fgit.diff_file(*args, len(text), 50, 1000, "# m: ", "# c: ")[0], text)
        self.assertIsNone(fgit.diff_file(*args, len(text) - 1, 50, 1000, "# m: ", "# c: ")[0])

    def test_diff_file_finds_a_rename_from_both_names(self):
        text = "".join(f"line {n}\n" for n in range(20))
        base = self.commit(files={"old.txt": text})
        fixture_git(self.root, "mv", "--", "old.txt", "new.txt")
        head = self.commit(files={"new.txt": text + "more\n"})
        out, _cut = fgit.diff_file(self.root, base, head, ["old.txt", "new.txt"], 100_000,
                                   *LINES)
        self.assertIn("rename from old.txt", out)
        self.assertIn("+more", out)

    def test_diff_file_cleans_what_cannot_be_shown(self):
        base = self.commit(files={"a.txt": "a\n"})
        head = self.commit(files={"a.txt": "\x1b[2J \u202e \u2028 \tx\n"})
        out, _cut = fgit.diff_file(self.root, base, head, ["a.txt"], 100_000, *LINES)
        self.assertIn("+?[2J ? ? \tx\n", out)
        self.assertEqual(fgit.plain_text("a\tb\x00\u200bc"), "a\tb??c")

    def test_binary_paths_names_a_change_git_counts_as_binary(self):
        base = self.write_bytes({"text.js": b"let a = 1;\n", "keep.txt": b"k\n"})
        head = self.write_bytes({"text.js": b"let a = 1;\x00\n", "new.bin": b"\x00\x01",
                                 "keep.txt": b"K\n"})
        self.assertEqual(fgit.binary_paths(self.root, base, head), {"text.js", "new.bin"})
        self.assertEqual(fgit.binary_paths(self.root, head, head), set())

    def test_a_name_in_nfd_is_found_by_every_helper_that_names_a_path(self):
        # git init on a Mac sets core.precomposeunicode, and git then turns
        # every path on its command line into NFC: a name committed in NFD
        # would match nothing. Every helper that names a path from git's own
        # output reads it as stored.
        folder = unicodedata.normalize("NFD", "café")
        self.assertNotEqual(folder, unicodedata.normalize("NFC", folder))
        fixture_git(self.root, "config", "core.precomposeunicode", "true")
        base = plumbed_commit(self.root, self.first, {f"{folder}/a.txt": "one\n"})
        head = plumbed_commit(self.root, base, {f"{folder}/a.txt": "two\n"})
        path = f"{folder}/a.txt"
        self.assertEqual([e["path"] for e in fgit.changed(self.root, base, head)], [path])
        text, _cut = fgit.diff_file(self.root, base, head, [path], 100_000, *LINES)
        self.assertIn("-one\n+two\n", text)
        self.assertEqual(fgit.changed_lines(self.root, base, head, path), ["-one", "+two"])
        self.assertEqual(fgit.mode_of(self.root, head, path), "100644")
        self.assertEqual(fgit.names(self.root, head, folder), ["a.txt"])
        self.assertTrue(fgit.is_file(self.root, head, path))
        self.assertTrue(fgit.exists_in(self.root, head, folder))
        self.assertEqual(fgit.show(self.root, head, path, 100), b"two\n")

    def test_the_tree_helpers_take_a_path_literally(self):
        # Minor 4: a name that looks like pathspec magic or a glob is a name.
        head = plumbed_commit(self.root, self.first, {":(top)z.py": "z\n", ":(icase)Q/in.txt": "q\n",
                                                      "ab.py": "a\n"})
        self.assertEqual(fgit.mode_of(self.root, head, ":(top)z.py"), "100644")
        self.assertEqual(fgit.names(self.root, head, ":(icase)Q"), ["in.txt"])
        self.assertIsNone(fgit.mode_of(self.root, head, "a*.py"))
        self.assertIsNone(fgit.mode_of(self.root, head, ":(exclude)z.py"))

    def test_every_helper_that_names_a_path_reads_it_as_stored_and_literally(self):
        # Minor 6 of re-review 2, Minor 2 of re-review 3: a function of
        # factory_git that hands git a path (it calls check_path) may reach a
        # process only through a by-path runner, which adds AS_STORED and
        # --literal-pathspecs. Anything else that reaches one (run, _call,
        # _run_group, _batch, subprocess, os, or a new runner) is refused.
        self.assertEqual(path_rule_breaks(Path(fgit.__file__).read_text()), [])
        self.assertEqual(fgit.by_path(["x"]), [*fgit.AS_STORED, "--literal-pathspecs", "x"])

    def test_the_path_rule_catches_a_git_call_outside_the_runners(self):
        # The reviewer's mutation: show's first call made through _run_group.
        text = Path(fgit.__file__).read_text()
        old = 'done = _call_path(root, ["cat-file", "-t", "--end-of-options", spec],\n' \
              '                      _left(deadline, timeout, "cat-file"))'
        self.assertIn(old, text)
        for new in ('done = _run_group(["git", "-C", str(root), "cat-file", "-t", spec], 30, '
                    '_git_env())',
                    'done = _call(root, ["cat-file", "-t", "--end-of-options", spec], 30)',
                    'done = subprocess.run(["git", "cat-file", "-t", spec])',
                    'done = _batch(root, ["--batch-check"], [spec])'):
            with self.subTest(new=new):
                self.assertIn("show", path_rule_breaks(text.replace(old, new)))

    def test_line_counts_says_how_many_lines_changed_and_which_are_binary(self):
        base = self.write_bytes({"a.txt": b"a\n", "bin.dat": b"x\n", "same.txt": b"s\n" * 9})
        fixture_git(self.root, "mv", "--", "same.txt", "moved.txt")
        head = self.write_bytes({"a.txt": b"b\nc\n", "bin.dat": b"\x00", "empty.txt": b""})
        self.assertEqual(fgit.line_counts(self.root, base, head),
                         {"a.txt": (2, 1), "bin.dat": None, "empty.txt": (0, 0),
                          "moved.txt": (0, 0)})

    def test_listing_and_is_file(self):
        head = self.commit(files={"docs/a.md": "a\n", "b c.txt": "b\n"})
        found = dict((path, mode) for mode, path in fgit.listing(self.root, head))
        self.assertEqual((found["docs/a.md"], found["b c.txt"]), ("100644", "100644"))
        self.assertNotIn("docs", found)
        self.assertTrue(fgit.is_file(self.root, head, "docs/a.md"))
        self.assertFalse(fgit.is_file(self.root, head, "docs"))
        self.assertFalse(fgit.is_file(self.root, head, "docs/none.md"))
        with self.assertRaises(ValueError):
            fgit.is_file(self.root, head, "../x")

    def test_changed_lines(self):
        base = self.commit(files={"package.json": '{\n  "version": "1.0.0",\n  "name": "x"\n}\n'})
        head = self.commit(files={"package.json": '{\n  "version": "1.1.0",\n  "name": "x"\n}\n',
                                  "other.txt": "o\n"})
        self.assertEqual(fgit.changed_lines(self.root, base, head, "package.json"),
                         ['-  "version": "1.0.0",', '+  "version": "1.1.0",'])
        self.assertEqual(fgit.changed_lines(self.root, base, head, "README.md"), [])
        big = self.commit(files={"big.txt": "x\n" * 3000})
        self.assertEqual(len(fgit.changed_lines(self.root, head, big, "big.txt")), 2000)

    def test_changed_lines_says_when_it_was_cut(self):
        base = self.commit(files={"a.txt": "a\n"})
        head = self.commit(files={"a.txt": "b\n"})
        self.assertEqual(fgit.changed_lines_cut(self.root, base, head, "a.txt"),
                         (["-a", "+b"], False))
        exact = self.commit(files={"a.txt": "x\n" * 1999})      # 1 removed, 1999 added
        lines, cut = fgit.changed_lines_cut(self.root, head, exact, "a.txt")
        self.assertEqual((len(lines), cut), (2000, False))
        big = self.commit(files={"a.txt": "y\n" * 3000})
        lines, cut = fgit.changed_lines_cut(self.root, exact, big, "a.txt")
        self.assertEqual((len(lines), cut), (2000, True))
        self.assertEqual(fgit.changed_lines(self.root, exact, big, "a.txt"), lines)

    def test_changed_lines_ignore_the_operators_diff_attributes(self):
        (self.root / ".gitattributes").write_text("setup.py -diff\n")
        fixture_git(self.root, "add", "--", ".gitattributes")
        base = self.commit(files={"setup.py": "setup(version='1')\n"})
        head = self.commit(files={"setup.py": "setup(version='2')\n"})
        self.assertEqual(fgit.changed_lines_cut(self.root, base, head, "setup.py"),
                         (["-setup(version='1')", "+setup(version='2')"], False))

    def test_mode_of_names_exactly_the_path_asked_for(self):
        (self.root / "tools" / "claude").mkdir(parents=True)
        (self.root / "tools" / "claude" / "settings.json").write_text("{}\n")
        (self.root / "run.sh").write_text("#!/bin/sh\n")
        (self.root / "run.sh").chmod(0o755)
        os.symlink("tools/claude", self.root / ".claude")
        fixture_git(self.root, "add", "--", "tools", "run.sh", ".claude")
        head = self.commit(files={"d/f.txt": "f\n"})
        self.assertEqual(fgit.mode_of(self.root, head, ".claude"), "120000")
        self.assertIsNone(fgit.mode_of(self.root, head, ".claude/settings.json"))
        self.assertEqual(fgit.mode_of(self.root, head, "tools"), "040000")
        self.assertEqual(fgit.mode_of(self.root, head, "tools/claude/settings.json"), "100644")
        self.assertEqual(fgit.mode_of(self.root, head, "run.sh"), "100755")
        self.assertIsNone(fgit.mode_of(self.root, head, "d/nothere"))
        self.assertIsNone(fgit.mode_of(self.root, head, "nothere"))

    def test_links_lists_every_link_with_its_target(self):
        (self.root / "shared").mkdir()
        (self.root / "shared" / "guide.md").write_text("g\n")
        os.symlink("shared/guide.md", self.root / "CLAUDE.md")
        (self.root / "sub").mkdir()
        os.symlink("../shared", self.root / "sub" / "docs")
        os.symlink("café été", self.root / "odd")
        fixture_git(self.root, "add", "--", "shared", "CLAUDE.md", "sub", "odd")
        head = self.commit(files={"x.txt": "x\n"})
        self.assertEqual(fgit.links(self.root, head), {
            "CLAUDE.md": "shared/guide.md", "sub/docs": "../shared",
            "odd": "café été"})
        self.assertEqual(fgit.links(self.root, self.first), {})
        with self.assertRaises(fgit.GitError):
            fgit.links(self.root, head, limit=2)

    def test_each_call_gets_the_time_left_when_it_starts(self):
        # Minor 1 of re-review 3: a helper that makes several git calls gives
        # each what is left of `deadline` when it starts, and starts none
        # when nothing is left.
        head = plumbed_commit(self.root, self.first, {"t.md": "t\n"},
                              links={"l1": "t.md", "l2": "t.md"})
        now, seen = [1000.0], []
        real_group, real_stream = fgit._run_group, fgit._stream

        def group(argv, timeout, *args, **kwargs):
            seen.append(timeout)
            now[0] += 10
            return real_group(argv, timeout, *args, **kwargs)

        def stream(root, args, timeout, take):
            seen.append(timeout)
            now[0] += 10
            return real_stream(root, args, timeout, take)

        with mock.patch.object(fgit, "_clock", lambda: now[0]), \
                mock.patch.object(fgit, "_run_group", group), \
                mock.patch.object(fgit, "_stream", stream):
            self.assertEqual(set(fgit.links(self.root, head, deadline=1035.0)), {"l1", "l2"})
            self.assertEqual(seen, [35.0, 25.0, 15.0])
            seen.clear()
            now[0] = 1000.0
            self.assertEqual(fgit.show(self.root, head, "t.md", 100, deadline=1015.0), b"t\n")
            self.assertEqual(seen, [15.0, 5.0])
            seen.clear()
            now[0] = 1000.0
            with self.assertRaises(fgit.GitError) as caught:
                fgit.links(self.root, head, deadline=1015.0)
            self.assertEqual(caught.exception.kind, "timeout")
            self.assertEqual(seen, [15.0, 5.0])          # the third call never started

    def test_call_names_the_subcommand_when_it_times_out(self):
        # Minor 4 of re-review 3: not "-c", which by_path puts first.
        head = plumbed_commit(self.root, self.first, {"t.md": "t\n"})
        for call in (lambda: fgit.is_file(self.root, head, "t.md", timeout=1e-6),
                     lambda: fgit.mode_of(self.root, head, "t.md", timeout=1e-6)):
            with self.assertRaises(fgit.GitError) as caught:
                call()
            self.assertEqual(caught.exception.kind, "timeout")
            self.assertRegex(caught.exception.text, r"^git (cat-file|ls-tree) took longer")

    def test_a_link_larger_than_the_bound_is_refused_from_its_header(self):
        blob = self.root / "big-target"
        blob.write_text("t" * (fgit.LINK_TARGET_MAX + 1))
        oid = fixture_git(self.root, "hash-object", "-w", "--", str(blob)).strip()
        blob.unlink()
        fixture_git(self.root, "update-index", "--add", "--cacheinfo", f"120000,{oid},big")
        head = self.commit(files={"x.txt": "x\n"})
        calls = []
        real = fgit._batch

        def batch(root, args, oids, *rest):
            calls.append(args)
            return real(root, args, oids, *rest)

        with mock.patch.object(fgit, "_batch", batch):
            with self.assertRaises(fgit.GitError) as caught:
                fgit.links(self.root, head)
        self.assertIn(f"more than {fgit.LINK_TARGET_MAX} bytes", caught.exception.text)
        self.assertEqual(calls, [["--batch-check"]])      # the blob itself was never read

    def test_names_lists_one_folder_as_git_holds_it(self):
        blob = self.root / "b"
        blob.write_text("{}")
        oid = fixture_git(self.root, "hash-object", "-w", "--", str(blob)).strip()
        blob.unlink()
        for path in (".claude/Settings.json", ".claude/sub/x", ".Claude/settings.json"):
            fixture_git(self.root, "update-index", "--add", "--cacheinfo", f"100644,{oid},{path}")
        head = self.commit(files={"x.txt": "x\n"})
        self.assertIn(".Claude", fgit.names(self.root, head))
        self.assertIn(".claude", fgit.names(self.root, head))
        self.assertNotIn(".claude/Settings.json", fgit.names(self.root, head))
        self.assertEqual(sorted(fgit.names(self.root, head, ".claude")), ["Settings.json", "sub"])
        self.assertEqual(fgit.names(self.root, head, "nothere"), [])
        self.assertEqual(fgit.names(self.root, head, "x.txt"), [])

    def test_size_of_is_a_files_bytes_and_raises_for_what_is_not_there(self):
        root = git_project(self)["root"]
        base = fixture_git(root, "rev-parse", "HEAD").strip()
        head = plumbed_commit(root, base, {"a*.md": "caf\u00e9\n"})
        self.assertEqual(fgit.size_of(root, head, "a*.md"), 6)
        with self.assertRaises(fgit.GitError):
            fgit.size_of(root, base, "a*.md")
        with self.assertRaises(ValueError):
            fgit.size_of(root, head, "-x")

    def test_exists_in_and_show(self):
        head = self.commit(files={"dir/a.txt": "hello\n"})
        self.assertTrue(fgit.exists_in(self.root, head, "dir/a.txt"))
        self.assertFalse(fgit.exists_in(self.root, self.first, "dir/a.txt"))
        self.assertEqual(fgit.show(self.root, head, "dir/a.txt", 100), b"hello\n")
        self.assertIsNone(fgit.show(self.root, head, "dir/a.txt", 3))
        self.assertIsNone(fgit.show(self.root, self.first, "dir/a.txt", 100))
        self.assertIsNone(fgit.show(self.root, head, "dir", 100))     # a folder
        self.assertTrue(fgit.exists_in(self.root, head, "dir"))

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

    def test_push_a_named_commit_whatever_the_branch_is_now(self):
        fixture_git(self.root, "checkout", "-q", "-b", "factory/BL-001-x")
        one = self.commit(files={"a.txt": "a\n"})
        self.commit(files={"b.txt": "b\n"})              # the branch moved on since
        fixture_git(self.root, "checkout", "-q", "main")
        fgit.push(self.root, "origin", "factory/BL-001-x", commit=one)
        self.assertEqual(self.remote_head("factory/BL-001-x"), one)
        for bad in ("HEAD", "main", one[:12], "-" + one[1:]):
            with self.subTest(commit=bad), self.assertRaises(ValueError):
                fgit.push(self.root, "origin", "factory/BL-001-x", commit=bad)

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


AUTHOR = {"name": "Backlog Factory", "email": "factory@example.invalid"}
BRANCH = "factory/BL-001-x"


class SquashTest(Project):
    def branch(self, *changes) -> list:
        """BRANCH from `first`, one commit per dict of files; main checked
        out again. The commits, in order."""
        fixture_git(self.root, "checkout", "-q", "-b", BRANCH, self.first)
        made = [self.commit(files=files) for files in changes]
        fixture_git(self.root, "checkout", "-q", "main")
        return made

    def parsed(self, commit) -> dict:
        text = fixture_git(self.root, "cat-file", "-p", commit)
        head, _, message = text.partition("\n\n")
        fields = {}
        for line in head.splitlines():
            key, _, value = line.partition(" ")
            fields.setdefault(key, []).append(value)
        return {"fields": fields, "message": message}

    def test_one_commit_with_the_head_s_tree_on_the_base(self):
        one, two = self.branch({"a.txt": "a\n"}, {"b.txt": "b\n", "README.md": "# B\n"})
        planted = {"GIT_AUTHOR_NAME": "Leak", "GIT_COMMITTER_EMAIL": "leak@example.invalid"}
        with mock.patch.dict(os.environ, planted):
            new = fgit.squash(self.root, self.first, two, BRANCH, "Add a and b (BL-001)",
                              AUTHOR)
        got = self.parsed(new)
        self.assertEqual(got["fields"]["parent"], [self.first])
        self.assertEqual(got["fields"]["tree"],
                         [fixture_git(self.root, "rev-parse", two + "^{tree}").strip()])
        for role in ("author", "committer"):
            self.assertEqual(len(got["fields"][role]), 1)
            self.assertTrue(got["fields"][role][0].startswith(
                "Backlog Factory <factory@example.invalid> "), got["fields"][role])
        self.assertNotIn("gpgsig", got["fields"])
        self.assertEqual(got["message"], "Add a and b (BL-001)\n")
        self.assertEqual(fgit.head_of(self.root, "refs/heads/" + BRANCH), new)
        self.assertFalse(fgit.is_ancestor(self.root, two, new))
        self.assertFalse(fgit.is_ancestor(self.root, one, new))
        self.assertEqual(fgit.current_branch(self.root), "main")

    def test_a_merge_of_a_stolen_object_is_not_kept(self):
        # The main repository has a stash; a build that got hold of it (here:
        # fetched by hand into another repository) merges it with -s ours.
        (self.root / "README.md").write_text("# Project\nSECRET\n")
        fixture_git(self.root, "stash", "push", "-q")
        stash = fixture_git(self.root, "rev-parse", "refs/stash").strip()
        secret = fixture_git(self.root, "rev-parse", "refs/stash:README.md").strip()
        other = self.other_clone()
        fixture_git(other, "fetch", "-q", str(self.root), "+refs/stash:refs/stolen")
        fixture_git(other, "checkout", "-q", "-b", BRANCH)
        self.commit(other, {"build.txt": "built\n"})
        fixture_git(other, "merge", "-q", "-s", "ours", "--allow-unrelated-histories",
                    "--no-edit", "refs/stolen")
        head = fixture_git(other, "rev-parse", "HEAD").strip()
        fixture_git(self.root, "fetch", "-q", str(other),
                    f"+refs/heads/{BRANCH}:refs/heads/{BRANCH}")
        self.assertTrue(fgit.is_ancestor(self.root, stash, head))
        self.assertEqual([c["path"] for c in fgit.changed(self.root, self.first, head)],
                         ["build.txt"])               # the net diff hides it
        new = fgit.squash(self.root, self.first, head, BRANCH, "Build (BL-001)", AUTHOR)
        self.assertFalse(fgit.is_ancestor(self.root, stash, new))
        reachable = fixture_git(self.root, "rev-list", "--objects", new).split()
        self.assertNotIn(secret, reachable)
        self.assertNotIn(stash, reachable)
        self.assertEqual(self.parsed(new)["fields"]["parent"], [self.first])

    def test_an_equal_tree_is_refused(self):
        fixture_git(self.root, "checkout", "-q", "-b", BRANCH)
        fixture_git(self.root, "commit", "-q", "--allow-empty", "-m", "nothing")
        head = fixture_git(self.root, "rev-parse", "HEAD").strip()
        fixture_git(self.root, "checkout", "-q", "main")
        with self.assertRaises(ValueError) as caught:
            fgit.squash(self.root, self.first, head, BRANCH, "Nothing", AUTHOR)
        self.assertEqual(str(caught.exception), "no change")
        self.assertEqual(fgit.head_of(self.root, "refs/heads/" + BRANCH), head)

    def test_a_moved_ref_is_refused(self):
        one, two = self.branch({"a.txt": "a\n"}, {"b.txt": "b\n"})
        with self.assertRaises(fgit.GitError):
            fgit.squash(self.root, self.first, one, BRANCH, "Stale", AUTHOR)
        self.assertEqual(fgit.head_of(self.root, "refs/heads/" + BRANCH), two)

    def test_a_base_that_is_not_an_ancestor_is_refused(self):
        (two,) = self.branch({"a.txt": "a\n"})
        elsewhere = self.commit(files={"m.txt": "m\n"})          # on main
        with self.assertRaises(ValueError):
            fgit.squash(self.root, elsewhere, two, BRANCH, "Wrong base", AUTHOR)
        self.assertEqual(fgit.head_of(self.root, "refs/heads/" + BRANCH), two)

    def test_a_branch_checked_out_in_the_main_repository_is_refused(self):
        (two,) = self.branch({"a.txt": "a\n"})
        fixture_git(self.root, "checkout", "-q", BRANCH)
        with self.assertRaises(fgit.GitError):
            fgit.squash(self.root, self.first, two, BRANCH, "Checked out", AUTHOR)
        self.assertEqual(fgit.head_of(self.root, "refs/heads/" + BRANCH), two)

    def test_a_tag_named_like_the_branch_does_not_hide_it(self):
        (two,) = self.branch({"a.txt": "a\n"})
        fixture_git(self.root, "checkout", "-q", BRANCH)
        fixture_git(self.root, "tag", BRANCH)
        # The short name git gives is now ambiguous: "heads/factory/BL-001-x".
        self.assertEqual(fixture_git(self.root, "symbolic-ref", "--short", "HEAD").strip(),
                         "heads/" + BRANCH)
        self.assertEqual(fgit.current_branch(self.root), BRANCH)
        with self.assertRaises(fgit.GitError):
            fgit.squash(self.root, self.first, two, BRANCH, "Checked out", AUTHOR)
        self.assertEqual(fgit.head_of(self.root, "refs/heads/" + BRANCH), two)
        self.assertFalse(fgit.delete_branch(self.root, BRANCH))

    def test_a_branch_held_by_a_linked_worktree_is_refused(self):
        (two,) = self.branch({"a.txt": "a\n"})
        fixture_git(self.root, "worktree", "add", "-q", str(self.scratch / "wt"), BRANCH)
        self.assertEqual(fgit.current_branch(self.root), "main")
        self.assertTrue(fgit.checked_out(self.root, BRANCH))
        self.assertFalse(fgit.checked_out(self.root, "factory/BL-002-y"))
        with self.assertRaises(fgit.GitError) as caught:
            fgit.squash(self.root, self.first, two, BRANCH, "Held", AUTHOR)
        self.assertIn("worktree", caught.exception.text)
        self.assertEqual(fgit.head_of(self.root, "refs/heads/" + BRANCH), two)
        self.assertFalse(fgit.delete_branch(self.root, BRANCH))
        self.assertEqual(fgit.head_of(self.root, "refs/heads/" + BRANCH), two)

    def test_a_replace_ref_does_not_change_the_tree_kept(self):
        one, two = self.branch({"a.txt": "a\n"}, {"b.txt": "b\n"})
        fixture_git(self.root, "replace", two, one)
        real = fixture_git(self.root, "--no-replace-objects", "rev-parse",
                           two + "^{tree}").strip()
        self.assertNotEqual(fixture_git(self.root, "rev-parse", two + "^{tree}").strip(), real)
        new = fgit.squash(self.root, self.first, two, BRANCH, "Both files", AUTHOR)
        self.assertEqual(self.parsed(new)["fields"]["tree"], [real])

    def test_a_foreign_commit_encoding_writes_no_encoding_header(self):
        (two,) = self.branch({"a.txt": "a\n"})
        fixture_git(self.root, "config", "i18n.commitEncoding", "ISO-8859-1")
        new = fgit.squash(self.root, self.first, two, BRANCH, "Caf\u00e9 (BL-001)", AUTHOR)
        raw = subprocess.run(["git", "-C", str(self.root), "cat-file", "commit", new],
                             capture_output=True, check=True, timeout=30).stdout
        header, _, message = raw.partition(b"\n\n")
        self.assertNotIn(b"\nencoding ", b"\n" + header)
        self.assertEqual(message, "Caf\u00e9 (BL-001)\n".encode("utf-8"))

    def test_refusals_before_git_is_called(self):
        good = (self.root, self.first, "1" * 40, BRANCH, "Fine", AUTHOR)
        bad = [dict(branch="main"), dict(branch="feature/x"), dict(message=""),
               dict(message="   "), dict(message="x" * 201), dict(message="one\ntwo"),
               dict(message="one\r"), dict(author={"name": "N"}),
               dict(author={"name": "N", "email": "a\nb"}), dict(author="N <e>"),
               dict(base="main"), dict(head="HEAD"), dict(message="\x1b[31mred"),
               dict(message="a\u202eb"), dict(message="a\x7fb"), dict(message="a\u200bb"),
               dict(message="a\tb"), dict(author={"name": "N\x1b]0;x", "email": "e@x"})]
        names = ("root", "base", "head", "branch", "message", "author")
        calls = []
        with mock.patch.object(fgit, "_call", lambda *a, **k: calls.append(a)):
            for change in bad:
                with self.subTest(change=change):
                    args = dict(zip(names, good), **change)
                    with self.assertRaises(ValueError):
                        fgit.squash(**args)
        self.assertEqual(calls, [])
        self.assertEqual(len("x" * fgit.SQUASH_MESSAGE_MAX), 200)


class ReplayTest(Project):
    """replay, in a second clone standing in for a build's new copy."""
    REF = "refs/heads/factory/BL-001-x"
    QUIET = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}

    def setUp(self):
        super().setUp()
        self.change = plumbed_commit(self.root, self.first, {"src/a.py": "one\n"},
                                     message="BL-001: the build")
        fixture_git(self.root, "update-ref", self.REF, self.change)
        self.copy = self.other_clone()

    def take(self):
        fixture_git(self.copy, "fetch", "-q", str(self.root), self.REF)
        (self.copy / ".git" / "FETCH_HEAD").unlink()

    def clean(self):
        self.assertEqual(fixture_git(self.copy, "status", "--porcelain").strip(), "")
        self.assertFalse((self.copy / ".git" / "CHERRY_PICK_HEAD").exists())

    def test_a_change_that_fits_is_one_new_commit(self):
        tip = self.commit(self.copy, {"other.txt": "x\n"}, message="the base moved")
        self.take()
        self.assertIsNone(fgit.replay(self.copy, self.change))
        head = fixture_git(self.copy, "rev-parse", "HEAD").strip()
        self.assertEqual(fixture_git(self.copy, "rev-list", "--parents", "-n", "1",
                                     "HEAD").split(), [head, tip])
        self.assertEqual((self.copy / "src" / "a.py").read_text(), "one\n")
        self.assertTrue((self.copy / "other.txt").is_file())
        self.clean()

    def test_a_conflict_is_listed_and_nothing_is_left_half_done(self):
        tip = self.commit(self.copy, {"src/a.py": "two\n"}, message="the base moved")
        self.take()
        self.assertEqual(fgit.replay(self.copy, self.change), ["src/a.py"])
        self.assertEqual(fixture_git(self.copy, "rev-parse", "HEAD").strip(), tip)
        self.assertEqual((self.copy / "src" / "a.py").read_text(), "two\n")
        self.clean()

    def test_a_change_the_base_already_holds_is_an_error(self):
        tip = self.commit(self.copy, {"src/a.py": "one\n"}, message="the same change")
        self.take()
        with self.assertRaises(fgit.GitError):
            fgit.replay(self.copy, self.change)
        self.assertEqual(fixture_git(self.copy, "rev-parse", "HEAD").strip(), tip)
        self.clean()

    def test_it_needs_no_identity_and_runs_no_hook(self):
        self.take()
        for key in ("user.name", "user.email"):
            fixture_git(self.copy, "config", "--unset", key)
        marker = self.scratch / "hook-ran"
        for name in ("pre-commit", "prepare-commit-msg", "commit-msg", "post-commit"):
            hook = self.copy / ".git" / "hooks" / name
            hook.parent.mkdir(exist_ok=True)
            hook.write_text(f"#!/bin/sh\ntouch '{marker}'\n")
            hook.chmod(0o755)
        self.assertIsNone(fgit.replay(self.copy, self.change, env=self.QUIET))
        self.assertFalse(marker.exists())
        who = fixture_git(self.copy, "log", "-1", "--format=%cn <%ce>").strip()
        self.assertEqual(who, "factory <factory@example.invalid>")

    def test_only_a_full_commit_id_is_taken(self):
        for bad in ("HEAD", "--abort", "abc", None, self.change[:12]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                fgit.replay(self.copy, bad)

    def test_a_commit_the_copy_lacks_is_an_error(self):
        with self.assertRaises(fgit.GitError):
            fgit.replay(self.copy, self.change)             # never fetched
        self.clean()

    def test_the_same_change_on_another_base(self):
        # Read by git's object ids: the files, modes and contents before and after.
        def tree(base, files, **kw):
            return plumbed_commit(self.root, base, files, **kw)
        base = tree(self.first, {"a.txt": "one\n", "b.txt": "two\n"})
        head = tree(base, {"a.txt": "ONE\n"})
        elsewhere = tree(base, {"c.txt": "new\n"})
        beside = tree(base, {"a.txt": "one\nmore\n"})
        same = lambda *more: fgit.same_change(self.root, base, head, *more)
        self.assertTrue(same(elsewhere, tree(elsewhere, {"a.txt": "ONE\n"})))
        self.assertFalse(same(elsewhere, tree(elsewhere, {"a.txt": "ONE!\n"})))
        self.assertFalse(same(elsewhere, tree(elsewhere, {"a.txt": "ONE\n", "d.txt": "x\n"})))
        self.assertFalse(same(elsewhere, elsewhere))
        self.assertFalse(same(beside, tree(beside, {"a.txt": "ONE\n"})))
        with self.assertRaises(fgit.GitError):
            same(elsewhere, "9" * 40)

    def test_the_patch_of_a_change_applies_elsewhere(self):
        patch = fgit.patch_bytes(self.root, self.first, self.change, 100000)
        self.assertIn(b"diff --git a/src/a.py b/src/a.py", patch)
        self.assertIn(b"+one", patch)
        done = subprocess.run(["git", "-C", str(self.copy), "apply", "--check", "-"],
                              input=patch, capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIsNone(fgit.patch_bytes(self.root, self.first, self.change, 10))

    def test_the_patch_keeps_its_format_whatever_the_config_says(self):
        # The operator's global config, as the launcher's git reads it
        # (GIT_CONFIG_GLOBAL passes): settings that would change the headers.
        config = self.scratch / "operator.gitconfig"
        config.write_text("[diff]\n\tnoprefix = true\n\tmnemonicPrefix = true\n"
                          "\trelative = true\n\tsubmodule = log\n")
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(config)}):
            patch = fgit.patch_bytes(self.root, self.first, self.change, 100000)
        self.assertIn(b"diff --git a/src/a.py b/src/a.py", patch)
        self.assertIn(b"+++ b/src/a.py", patch)
        done = subprocess.run(["git", "-C", str(self.copy), "apply", "--check", "-"],
                              input=patch, capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_the_patch_keeps_three_lines_of_context_whatever_the_config_says(self):
        # diff.context = 0 would leave a hunk no line to be placed by, and
        # diff.interHunkContext would join hunks: both are pinned by flags.
        lines = [f"line {n}\n" for n in range(1, 31)]
        before = plumbed_commit(self.root, self.first, {"src/long.txt": "".join(lines).encode()})
        lines[9], lines[19] = "line ten\n", "line twenty\n"
        after = plumbed_commit(self.root, before, {"src/long.txt": "".join(lines).encode()})
        plain = fgit.patch_bytes(self.root, before, after, 100000)
        for name, text in (("context", "[diff]\n\tcontext = 0\n"),
                           ("wide", "[diff]\n\tcontext = 9\n"),
                           ("joined", "[diff]\n\tinterHunkContext = 20\n")):
            with self.subTest(config=name):
                config = self.scratch / f"{name}.gitconfig"
                config.write_text(text)
                with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(config)}):
                    patch = fgit.patch_bytes(self.root, before, after, 100000)
                self.assertEqual(patch, plain)
        self.assertIn(b"@@ -7,7 +7,7 @@", plain)
        self.assertIn(b"@@ -17,7 +17,7 @@", plain)
        self.assertIn(b"\n line 9\n-line 10\n+line ten\n line 11\n", plain)

    def test_a_binary_file_is_in_the_patch(self):
        change = plumbed_commit(self.root, self.first, {"logo.bin": b"\x00\x01\x02" * 50})
        patch = fgit.patch_bytes(self.root, self.first, change, 100000)
        self.assertIn(b"GIT binary patch", patch)

    def test_a_patch_of_something_that_is_no_commit_is_an_error(self):
        with self.assertRaises((fgit.GitError, ValueError)):
            fgit.patch_bytes(self.root, self.first, "0" * 40, 100000)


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


class IsolationTest(Project):
    def test_a_per_user_ignore_file_has_no_effect(self):
        home = self.scratch / "home"
        for folder in (home / ".config" / "git", Path(os.environ["XDG_CONFIG_HOME"]) / "git"):
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "ignore").write_text("*.txt\n")
            (folder / "attributes").write_text("*.md -diff\n")
        (self.root / "note.txt").write_text("n\n")
        with mock.patch.dict(os.environ, {"HOME": str(home)}):
            status = fixture_git(self.root, "status", "--porcelain")
            self.assertIn("?? note.txt", status)
            head = self.commit(files={"README.md": "# Changed\n"})
            self.assertEqual(fgit.changed_lines(self.root, self.first, head, "README.md"),
                             ["-# Project", "+# Changed"])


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

    def test_a_tag_named_main_is_not_another_branch(self):
        fixture_git(self.root, "tag", "main")
        head = self.advance_remote({"up.txt": "up\n"})
        self.assertEqual(fgit.sync_main(self.root, "origin", "main", "ff"),
                         {"result": "fast-forward", "by": 1, "reason": None})
        self.assertEqual(fgit.head_of(self.root, "refs/heads/main"), head)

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

    def test_the_reason_names_the_files_in_the_way(self):
        # git lists them on the indented lines after its error: line; the
        # operator needs them (final review C, m-10).
        self.advance_remote({"README.md": "# Upstream\n", "up.txt": "up\n"})
        (self.root / "README.md").write_text("# Mine\n")
        (self.root / "up.txt").write_text("mine\n")
        got = fgit.sync_main(self.root, "origin", "main", "ff")
        self.assertEqual(got["result"], "behind")
        self.assertIn("would be overwritten by merge: README.md", got["reason"])
        self.assertIn("up.txt", got["reason"])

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

    def operator_merge(self):
        """The operator's own merge of a topic branch on main, stopped on a
        conflict in README.md, while origin/main is one commit ahead."""
        self.advance_remote({"up.txt": "up\n"})
        fixture_git(self.root, "checkout", "-q", "-b", "topic")
        self.commit(files={"README.md": "# Topic\n", "t.txt": "t\n"})
        fixture_git(self.root, "checkout", "-q", "main")
        self.commit(files={"README.md": "# Mine\n"})
        done = subprocess.run(["git", "-C", str(self.root), "merge", "--no-edit", "topic"],
                              capture_output=True, text=True, timeout=60)
        self.assertNotEqual(done.returncode, 0)
        self.assertIsNotNone(fgit.head_of(self.root, "MERGE_HEAD"))

    def snapshot(self):
        git = self.root / ".git"
        return {"status": self.status(),
                "readme": (self.root / "README.md").read_bytes(),
                "merge_head": (git / "MERGE_HEAD").read_bytes()
                if (git / "MERGE_HEAD").exists() else None,
                "index": (git / "index").read_bytes(),
                "head": fgit.head_of(self.root, "HEAD")}

    def test_an_operator_s_resolved_merge_is_left_alone(self):
        self.operator_merge()
        (self.root / "README.md").write_text("RESOLVED BY OPERATOR\n")
        fixture_git(self.root, "add", "--", "README.md")
        before = self.snapshot()
        for mode in ("ff", "merge"):
            with self.subTest(mode=mode):
                got = fgit.sync_main(self.root, "origin", "main", mode)
                self.assertEqual(got, {"result": "behind", "by": 1,
                                       "reason": "a merge is in progress here"})
                self.assertEqual(self.snapshot(), before)

    def test_an_operator_s_unresolved_merge_is_left_alone(self):
        self.operator_merge()
        before = self.snapshot()
        got = fgit.sync_main(self.root, "origin", "main", "merge")
        self.assertEqual(got["reason"], "a merge is in progress here")
        self.assertEqual(self.snapshot(), before)

    def test_a_cherry_pick_a_revert_and_a_rebase_in_progress(self):
        self.advance_remote({"up.txt": "up\n"})
        fixture_git(self.root, "checkout", "-q", "-b", "topic")
        picked = self.commit(files={"README.md": "# Topic\n"})
        fixture_git(self.root, "checkout", "-q", "main")
        mine = self.commit(files={"README.md": "# Mine\n"})
        cases = (
            (["cherry-pick", picked], "a cherry-pick is in progress here", "cherry-pick"),
            (["revert", "--no-edit", mine], None, "revert"),
            (["rebase", "topic"], "a rebase is in progress here", "rebase"),
        )
        for args, reason, abort in cases:
            with self.subTest(what=abort):
                if abort == "revert":
                    # A revert that stops: revert a commit a later one touches.
                    self.commit(files={"README.md": "# Mine, again\n"})
                    args = ["revert", "--no-edit", mine]
                    reason = "a revert is in progress here"
                done = subprocess.run(["git", "-C", str(self.root), *args],
                                      capture_output=True, text=True, timeout=60)
                self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)
                state = self.status()
                index = (self.root / ".git" / "index").read_bytes()
                got = fgit.sync_main(self.root, "origin", "main", "merge")
                self.assertEqual(got["result"], "behind")
                self.assertEqual(got["reason"], reason)
                self.assertEqual(self.status(), state)
                self.assertEqual((self.root / ".git" / "index").read_bytes(), index)
                fixture_git(self.root, abort, "--abort")

    def message_files(self):
        git = self.root / ".git"
        return {name: (git / name).read_bytes() if (git / name).exists() else None
                for name in ("MERGE_MSG", "SQUASH_MSG")}

    def prepared_states(self):
        """Yield a name for each uncommitted prepared commit, set up in turn
        with origin/main one commit ahead, and put back afterwards."""
        self.advance_remote({"up.txt": "up\n"})
        fixture_git(self.root, "checkout", "-q", "-b", "topic")
        topic = self.commit(files={"README.md": "# Topic\n", "t.txt": "t\n"})
        fixture_git(self.root, "checkout", "-q", "main")
        mine = self.commit(files={"README.md": "# Mine\n"})
        later = self.commit(files={"other.txt": "o\n"})
        cases = (("squash", ["merge", "--squash", "topic"]),
                 ("cherry-pick -n", ["cherry-pick", "-n", topic]),
                 ("revert -n", ["revert", "-n", later]))
        for name, args in cases:
            subprocess.run(["git", "-C", str(self.root), *args], capture_output=True,
                           text=True, timeout=60)
            if name == "squash":
                (self.root / "README.md").write_text("RESOLVED\n")
                fixture_git(self.root, "add", "--", "README.md")
                with open(self.root / ".git" / "SQUASH_MSG", "a") as f:
                    f.write("The operator's own words.\n")
            yield name
            fixture_git(self.root, "reset", "-q", "--hard", later)
            for leftover in ("MERGE_MSG", "SQUASH_MSG"):
                (self.root / ".git" / leftover).unlink(missing_ok=True)
        self.assertTrue(mine)

    def test_a_prepared_commit_message_holds_main_back(self):
        for name in self.prepared_states():
            files = self.message_files()
            self.assertTrue(any(files.values()), name)
            before = (self.status(), (self.root / ".git" / "index").read_bytes(), files)
            for mode in ("ff", "merge"):
                with self.subTest(state=name, mode=mode):
                    got = fgit.sync_main(self.root, "origin", "main", mode)
                    self.assertEqual(got["result"], "behind")
                    # git 2.50.1 writes REVERT_HEAD for a revert -n as well.
                    expected = {"squash": "a commit message is waiting in .git/SQUASH_MSG",
                                "cherry-pick -n": "a commit message is waiting in "
                                                  ".git/MERGE_MSG",
                                "revert -n": "a revert is in progress here"}[name]
                    self.assertIn(expected, got["reason"])
                    self.assertEqual((self.status(),
                                      (self.root / ".git" / "index").read_bytes(),
                                      self.message_files()), before)

    def test_a_prepared_message_holds_back_a_fast_forward(self):
        # origin/main strictly ahead and nothing of local's own: mode ff would
        # fast-forward, and that fast-forward deleted the waiting MERGE_MSG.
        fixture_git(self.root, "checkout", "-q", "-b", "topic")
        topic = self.commit(files={"t.txt": "t\n"})
        fixture_git(self.root, "checkout", "-q", "main")
        head = self.advance_remote({"up.txt": "up\n"})
        fixture_git(self.root, "cherry-pick", "-n", topic)
        files = self.message_files()
        self.assertIsNotNone(files["MERGE_MSG"])
        before = (self.status(), (self.root / ".git" / "index").read_bytes(), files)
        for mode in ("ff", "merge"):
            with self.subTest(mode=mode):
                got = fgit.sync_main(self.root, "origin", "main", mode)
                self.assertEqual(got["result"], "behind")
                self.assertEqual(got["by"], 1)
                self.assertIn("a commit message is waiting in .git/MERGE_MSG", got["reason"])
                self.assertEqual((self.status(), (self.root / ".git" / "index").read_bytes(),
                                  self.message_files()), before)
                self.assertEqual(fgit.head_of(self.root, "main"), self.first)
        # The fast-forward path is open here: without the check it is taken.
        with mock.patch.object(fgit, "MESSAGE_FILES", ()):
            got = fgit.sync_main(self.root, "origin", "main", "ff")
        self.assertEqual(got["result"], "fast-forward")
        self.assertEqual(fgit.head_of(self.root, "main"), head)

    def test_level_whatever_is_in_progress(self):
        fixture_git(self.root, "checkout", "-q", "-b", "topic")
        topic = self.commit(files={"t.txt": "t\n"})
        fixture_git(self.root, "checkout", "-q", "main")
        level = {"result": "level", "by": 0, "reason": None}

        def files():
            git = self.root / ".git"
            return {name: (git / name).read_bytes() for name in sorted(os.listdir(git))
                    if name.startswith(("BISECT_", "MERGE_", "SQUASH_", "CHERRY_PICK_"))}

        def held(name):
            before = (self.status(), (self.root / ".git" / "index").read_bytes(), files(),
                      fgit.head_of(self.root, "HEAD"))
            self.assertTrue(name == "detached" or before[2], name)
            for mode in ("ff", "merge"):
                with self.subTest(state=name, mode=mode):
                    self.assertEqual(fgit.sync_main(self.root, "origin", "main", mode), level)
                    self.assertEqual((self.status(),
                                      (self.root / ".git" / "index").read_bytes(), files(),
                                      fgit.head_of(self.root, "HEAD")), before)

        fixture_git(self.root, "bisect", "start")
        held("bisect")
        fixture_git(self.root, "bisect", "reset")
        fixture_git(self.root, "cherry-pick", "-n", topic)
        self.assertTrue((self.root / ".git" / "MERGE_MSG").exists())
        held("MERGE_MSG")
        fixture_git(self.root, "reset", "-q", "--hard")
        (self.root / ".git" / "MERGE_MSG").unlink(missing_ok=True)
        fixture_git(self.root, "checkout", "-q", "--detach")
        held("detached")

    def test_a_bisect_holds_main_back(self):
        self.advance_remote({"up.txt": "up\n"})
        second = self.commit(files={"a.txt": "a\n"})
        self.commit(files={"b.txt": "b\n"})
        for start in (["bisect", "start"], ["bisect", "start", "--no-checkout"]):
            with self.subTest(start=start):
                fixture_git(self.root, *start)
                fixture_git(self.root, "bisect", "bad")
                head = fgit.head_of(self.root, "main")
                got = fgit.sync_main(self.root, "origin", "main", "merge")
                self.assertEqual(got["reason"], "a bisect is in progress here")
                self.assertEqual(fgit.head_of(self.root, "main"), head)
                fixture_git(self.root, "bisect", "reset")
        self.assertTrue(second)

    def test_a_stopped_am_is_named(self):
        self.advance_remote({"up.txt": "up\n"})
        fixture_git(self.root, "checkout", "-q", "-b", "topic")
        self.commit(files={"README.md": "# Topic\n"})
        patches = self.scratch / "patches"
        fixture_git(self.root, "format-patch", "-q", "-1", "-o", str(patches))
        fixture_git(self.root, "checkout", "-q", "main")
        self.commit(files={"README.md": "# Mine\n"})
        done = subprocess.run(["git", "-C", str(self.root), "am",
                               *map(str, sorted(patches.iterdir()))],
                              capture_output=True, text=True, timeout=60)
        self.assertNotEqual(done.returncode, 0)
        before = self.status()
        got = fgit.sync_main(self.root, "origin", "main", "merge")
        self.assertEqual(got["reason"], "an am is in progress here")
        self.assertEqual(self.status(), before)
        fixture_git(self.root, "am", "--abort")

    def test_a_failed_lock_lookup_says_so(self):
        self.advance_remote({"up.txt": "up\n"})
        real = fgit.run

        def failing(root, args, **kw):
            if list(args) == ["rev-parse", "--git-path", "index.lock"]:
                raise fgit.GitError("other", "fatal: no")
            return real(root, args, **kw)

        with mock.patch.object(fgit, "run", failing):
            got = fgit.sync_main(self.root, "origin", "main", "merge")
        self.assertEqual(got, {"result": "behind", "by": 1,
                               "reason": "git could not tell where index.lock would be"})
        self.assertEqual(fgit.head_of(self.root, "main"), self.first)

    def test_a_lookup_that_fails_changes_nothing(self):
        self.advance_remote({"up.txt": "up\n"})
        real = fgit.run

        def failing(root, args, **kw):
            if "--git-path" in args:
                raise fgit.GitError("other", "fatal: no")
            return real(root, args, **kw)

        with mock.patch.object(fgit, "run", failing):
            got = fgit.sync_main(self.root, "origin", "main", "merge")
        self.assertEqual(got["result"], "behind")
        self.assertIn("could not tell", got["reason"])
        self.assertEqual(fgit.head_of(self.root, "main"), self.first)

    def test_an_index_lock_is_never_touched(self):
        self.advance_remote({"up.txt": "up\n"})
        lock = self.root / ".git" / "index.lock"
        lock.write_text("someone else's")
        got = fgit.sync_main(self.root, "origin", "main", "merge")
        self.assertEqual(got["result"], "behind")
        self.assertIn("index.lock", got["reason"])
        self.assertEqual(lock.read_text(), "someone else's")

    def test_an_abort_that_fails_is_reported_not_raised(self):
        self.advance_remote({"README.md": "# Upstream\n"})
        self.commit(files={"README.md": "# Local\n"})
        real = fgit.run

        def no_abort(root, args, **kw):
            if "--abort" in args:
                raise fgit.GitError("other", "fatal: could not abort")
            return real(root, args, **kw)

        with mock.patch.object(fgit, "run", no_abort):
            got = fgit.sync_main(self.root, "origin", "main", "merge")
        self.assertEqual(got["result"], "behind")
        self.assertIn("could not undo it", got["reason"])
        self.assertIn("could not abort", got["reason"])

    def test_a_time_out_is_reported_not_raised(self):
        self.advance_remote({"up.txt": "up\n"})
        self.commit(files={"local.txt": "l\n"})
        real = fgit.run
        calls = []

        def slow(root, args, **kw):
            if "merge" in args:
                calls.append(list(args))
                raise fgit.GitError("timeout", "git merge took longer than 60 seconds")
            return real(root, args, **kw)

        with mock.patch.object(fgit, "run", slow):
            got = fgit.sync_main(self.root, "origin", "main", "merge")
        self.assertEqual(got["result"], "behind")
        self.assertIn("partly updated", got["reason"])
        self.assertEqual(len(calls), 1)            # no second merge after a time-out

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
            with mock.patch.object(fgit.subprocess, "Popen") as never:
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
        pidfile = Path(tempfile.mkdtemp()) / "child.pid"
        self.addCleanup(lambda: pidfile.unlink(missing_ok=True) or pidfile.parent.rmdir())
        fake_gh(self, f'sleep 300 &\necho $! > "{pidfile}"\nsleep 300\n')
        with self.assertRaises(fgit.GhError) as caught:
            fgit.gh(["pr", "list"], timeout=1)
        self.assertEqual(caught.exception.kind, "timeout")
        self.assertTrue(gone(int(pidfile.read_text())))     # the whole group ended
        with mock.patch.dict(os.environ, {fgit.GH_ENV: "/nonexistent/gh"}):
            with self.assertRaises(fgit.GhError) as caught:
                fgit.gh(["pr", "list"])
        self.assertEqual(caught.exception.kind, "missing")

    def test_the_path_s_gh_outside_the_guard(self):
        with mock.patch.dict(os.environ, {"PATH": "/nonexistent"}):
            os.environ.pop(fgit.GH_ENV, None)
            os.environ.pop(store.NO_REAL_RUNS_ENV, None)
            with mock.patch.object(fgit.subprocess, "Popen") as never:
                with self.assertRaises(fgit.GhError) as caught:
                    fgit.gh(["pr", "list"])
            never.assert_not_called()
        self.assertEqual(caught.exception.kind, "missing")


class CutLocalPathsTest(unittest.TestCase):
    """cut_local_paths: what is shown of a drawing keeps the product's own
    addresses and files, and shows no folder of this computer."""

    def test_an_address_of_the_product_and_a_file_of_the_project_stay_whole(self):
        for text in ("/settings/account", "/admin/users/7/edit", "/users/7/edit", "/home/tiles",
                     "/tmp", "/home", "/root", "https://example.com/Users/me/x",
                     "src/app/(auth)/reset/page.tsx", "app/users/[id]/edit/page.tsx",
                     "It opens at /settings/account, from /login/help."):
            with self.subTest(text=text):
                self.assertEqual(fgit.cut_local_paths(text, "/srv/work/shop"), text)

    def test_a_path_on_this_computer_is_cut_to_its_last_segment(self):
        for text, shown in (
                ("/Users/somebody/x/plan.md", "\u2026/plan.md"),
                ("See /Users/somebody/x/plan.md today.", "See \u2026/plan.md today."),
                ("/Users/somebody", "\u2026"), ("/Users/somebody/", "\u2026"),
                ("/home/somebody/plan.md", "\u2026/plan.md"), ("/root/a/plan.md", "\u2026/plan.md"),
                ("/tmp/plan.md", "\u2026/plan.md"), ("/private/tmp/a/plan.md", "\u2026/plan.md"),
                ("/var/folders/ab/T/plan.md", "\u2026/plan.md"),
                ("/private/var/db/plan.md", "\u2026/plan.md"),
                ("/srv/work/my shop/src/a.py", "\u2026/a.py"),
                ("(/srv/work/my shop)", "(\u2026/my shop)"),
                ("/srv/work/my shopping/list", "/srv/work/my shopping/list")):
            with self.subTest(text=text):
                self.assertEqual(fgit.cut_local_paths(text, "/srv/work/my shop"), shown)

    def test_without_a_root_only_the_known_folders_are_cut(self):
        self.assertEqual(fgit.cut_local_paths("/srv/shop/a.py /tmp/b/c.py"),
                         "/srv/shop/a.py \u2026/c.py")
        self.assertEqual(fgit.cut_local_paths("/settings/account", "/"), "/settings/account")

    def test_the_accounts_own_home_folder_is_cut_wherever_it_is(self):
        # "/home/tiles" may be an address of the product; the folder this
        # account lives in is not, alone or with something in it.
        for home in ("/home/somebody", "/srv/people/somebody", "/Users/somebody"):
            with self.subTest(home=home), mock.patch.dict(os.environ, {"HOME": home}):
                for text, shown in ((home, "\u2026"), (home + "/", "\u2026"),
                                    (f"In {home} now", "In \u2026 now"),
                                    (f"In {home}/a/plan.md now", "In \u2026/plan.md now"),
                                    ("/home/tiles", "/home/tiles"),
                                    ("/srv/people", "/srv/people")):
                    self.assertEqual(fgit.cut_local_paths(text, "/srv/work/shop"), shown, text)
                self.assertEqual(fgit.cut_local_paths(home, home), "\u2026")
        with mock.patch.dict(os.environ, {"HOME": "/srv/people/somebody"}):
            for text in ("/srv/people/somebody-else/x", "/srv/people/other"):
                self.assertEqual(fgit.cut_local_paths(text), text)
        for home in ("/", ""):
            with mock.patch.dict(os.environ, {"HOME": home}):
                self.assertEqual(fgit.cut_local_paths("/settings/account"), "/settings/account")

    def test_a_home_folder_behind_a_volume_is_cut(self):
        for volume in ("/System/Volumes/Data", "/Volumes/Backup", "/Volumes/Macintosh HD"):
            for path, shown in (("/Users/somebody", "\u2026"), ("/Users/somebody/", "\u2026"),
                                ("/Users/somebody/x/plan.md", "\u2026/plan.md")):
                with self.subTest(volume=volume, path=path):
                    self.assertEqual(fgit.cut_local_paths(f"See {volume}{path} today."),
                                     f"See {shown} today.")
        for text in ("/Volumes/7/chapters", "/system/volumes/data", "/shop/Users/7/edit"):
            self.assertEqual(fgit.cut_local_paths(text), text)


if __name__ == "__main__":
    unittest.main()
