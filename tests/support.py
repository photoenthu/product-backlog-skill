"""Shared helpers for the test modules. Not a test module itself: its name
does not end in _test.py, so discovery never collects it. A test file imports
it the way it imports fake_telegram, with the tests folder on sys.path.

Two skips. This repository's own suite is run by the factory inside a
sandbox-exec profile (factory_exec.profile), where two things cannot work:
`ps`, a setuid program a sandbox will not run, and a nested sandbox-exec.
A test that needs either one carries the decorator below and is skipped
there, and run everywhere else."""
from __future__ import annotations

import functools
import io
import json
import os
import pathlib
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
import zipfile

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
TRY_SECONDS = 10
WORK_ENV = "BACKLOG_FACTORY_WORK_DIR"     # factory_store.WORK_ENV
TMP_ENV = "BACKLOG_FACTORY_TMP_DIR"       # factory_store.TMP_ENV


@functools.lru_cache(maxsize=None)
def ps_works() -> bool:
    """True when `ps` can be started and reports this process. Tried once."""
    try:
        done = subprocess.run(["ps", "-o", "command=", "-p", str(os.getpid())],
                              capture_output=True, text=True, timeout=TRY_SECONDS)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0 and bool(done.stdout.strip())


@functools.lru_cache(maxsize=None)
def sandbox_works() -> bool:
    """True when sandbox-exec can apply a profile here. Tried once."""
    try:
        done = subprocess.run([SANDBOX_EXEC, "-p", "(version 1)(allow default)", "/usr/bin/true"],
                              capture_output=True, timeout=TRY_SECONDS)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


requires_ps = unittest.skipUnless(
    ps_works(), "ps cannot be started here (a sandbox will not run a setuid program)")
requires_sandbox = unittest.skipUnless(
    sandbox_works(), "sandbox-exec cannot be applied here (sandboxes do not nest)")


# A test about what only a Mac or Linux has (a file's mode, launchd, a link that
# needs a right on Windows): the reason is what the report shows.
def requires_unix(reason: str):
    return unittest.skipIf(os.name == "nt", reason)


# A test whose commands run in the sandbox on a Mac, and with nothing around them
# on Windows, where there is none. SANDBOXED is what their record then says.
requires_commands = unittest.skipUnless(
    os.name == "nt" or sandbox_works(),
    "sandbox-exec cannot be applied here (sandboxes do not nest)")
SANDBOXED = "off" if os.name == "nt" else "on"


def allow_builds() -> tuple:
    """(setUpModule, tearDownModule) for a test file about a build: on Windows
    the operator has to allow one first (factory_store.builds_here)."""
    allowed = mock.patch("factory_store.builds_here", lambda cfg: True)
    return allowed.start, allowed.stop


# What a folder of mode 0700 shows: Windows has no such mode.
PRIVATE = 0o777 if os.name == "nt" else 0o700
# A test that compares a prompt with its file: on Windows three of them have a
# part of their own (factory_stages.WINDOWS_PROMPTS).
same_prompts = mock.patch("factory_stages.WINDOWS_PROMPTS", ())


# A test about a step that only runs where the factory may build: on Windows the
# operator has to allow that first (factory_store.builds_here).
builds_here = mock.patch("factory_store.builds_here", lambda cfg: True)


def unix_lines() -> None:
    """For a test file whose fixtures are compared byte for byte, or by git:
    from here on Path.write_text writes a line's end as it is on Windows too."""
    if os.name == "nt":
        def write_text(self, data, encoding=None, errors=None, newline=None):
            return self.write_bytes(data.encode(encoding or "utf-8", errors or "strict"))
        pathlib.Path.write_text = write_text


def remove_tree(folder) -> None:
    """shutil.rmtree, also on Windows, where git's own files are read-only
    and a read-only file cannot be removed."""
    def writable(act, path, _error):
        os.chmod(path, stat.S_IWRITE)
        act(path)

    shutil.rmtree(folder, onerror=writable)


def clean_up(folder: tempfile.TemporaryDirectory, seconds: float = 10.0) -> None:
    """folder.cleanup(), waiting on Windows for a process that was just ended to
    let go of it: a folder a process stands in cannot be removed there."""
    until = time.monotonic() + (seconds if os.name == "nt" else 0)
    while True:
        try:
            return folder.cleanup()
        except PermissionError:
            if time.monotonic() >= until:
                raise
            time.sleep(0.1)


def group_gone(pid) -> bool:
    """Whether nothing is left of the process group `pid`, waiting up to 5
    seconds: a member that was just ended is briefly a zombie, for which macOS
    answers EPERM. Windows has no such group: there it is the process."""
    if os.name == "nt":
        return pid_gone(pid)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            os.killpg(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            pass
        time.sleep(0.02)
    return False


def pid_gone(pid: int, seconds: float = 5.0) -> bool:
    """Whether process `pid` has ended (and been reaped by its new parent)
    within `seconds`."""
    if os.name == "nt":                 # os.kill(pid, 0) would press Ctrl-C there
        import ctypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = kernel.OpenProcess(0x100000, False, pid)           # SYNCHRONIZE
        if not handle:
            return True
        try:
            return kernel.WaitForSingleObject(ctypes.c_void_p(handle), int(seconds * 1000)) == 0
        finally:
            kernel.CloseHandle(ctypes.c_void_p(handle))
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


def running(pid: int) -> bool:
    """Whether process `pid` is there now."""
    return not pid_gone(pid, 0 if os.name == "nt" else 0.01)


def hangs(pidfile) -> str:
    """A program (for `program`) that starts a child, notes the child's pid in
    `pidfile` and never ends by itself; nor does the child."""
    return (f"#!{sys.executable}\nimport subprocess, sys, time\n"
            "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)'])\n"
            f"open({str(pidfile)!r}, 'w').write(str(child.pid))\ntime.sleep(300)\n")


def from_bash(path: str) -> str:
    """A path as Git's Bash prints it on Windows (/c/Users/x), as this computer
    writes it."""
    if os.name == "nt" and path[:1] == "/" and path[2:3] == "/":
        return f"{path[1].upper()}:{path[2:]}".replace("/", "\\")
    return path


def home_env(folder) -> dict:
    """The variables that make `folder` the account's home for Path.home():
    HOME, and on Windows USERPROFILE too."""
    named = {"HOME": str(folder)}
    if os.name == "nt":
        named["USERPROFILE"] = str(folder)
    return named


def folder_locked(folder) -> bool:
    """Whether anyone holds the backlog's write lock (core.write_lock) on
    `folder` now."""
    if os.name == "nt":
        import compat
        path = compat.folder_lock_path(folder)
        if not path.exists():
            return False
        fd = os.open(path, os.O_RDWR)
        take, free = compat.try_lock, compat.unlock
    else:
        import fcntl
        fd = os.open(folder, os.O_RDONLY)

        def take(fd):
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

        def free(fd):
            fcntl.flock(fd, fcntl.LOCK_UN)
    try:
        try:
            take(fd)
        except BlockingIOError:
            return True
        free(fd)
        return False
    finally:
        os.close(fd)


def not_on_windows(reason: str) -> None:
    """Called at the top of a test file about something Windows does not have
    yet: there, the whole file is reported as skipped with `reason`. The list
    of these files is held by new_product_backlog_on_windows_test.py."""
    if os.name == "nt":
        raise unittest.SkipTest(reason)


def program(path, source: str) -> str:
    """An executable at `path` whose text is the Python program `source`, or a
    shell script when it starts with "#!/bin/sh". Returns the path to start it
    by. Windows runs no file for its first line,
    and a .cmd would read characters of an argument as commands, so there it is
    a real .exe: the starter pip puts in front of every command it installs,
    then the interpreter's path, then the program in a zip."""
    if source.startswith("#!/bin/sh"):
        if os.name != "nt":
            with open(path, "w", encoding="utf-8") as f:
                f.write(source)
            os.chmod(path, 0o755)
            return str(path)
        import compat
        source = ("import subprocess, sys\n"
                  f"sys.exit(subprocess.run([{compat.git_bash()!r}, '-c', {source!r}, 'sh',"
                  " *sys.argv[1:]]).returncode)\n")
    lines = source.split("\n")
    body = "\n".join(lines[1:] if lines[0].startswith("#!") else lines)
    if os.name != "nt":
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"#!{sys.executable}\n{body}")
        os.chmod(path, 0o755)
        return str(path)
    from pip._vendor import distlib
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as z:
        z.writestr("__main__.py", body.encode("utf-8"))
    with open(os.path.join(os.path.dirname(distlib.__file__), "t64.exe"), "rb") as f:
        starter = f.read()
    path = f"{path}.exe"
    with open(path, "wb") as f:
        f.write(starter + f'#!"{sys.executable}"\r\n'.encode() + packed.getvalue())
    return path


SHORT_TMP_MAX = 40


def short_tmp() -> str | None:
    """A folder for the tmp root as short as the real one's parent: the
    usual temporary folder when it is short (inside the factory's sandbox
    it is the item's own short folder), else /tmp. None means tempfile's
    default. A unix socket's path holds at most 104 bytes, and the macOS
    default (/var/folders/...) leaves too little room."""
    usual = os.path.realpath(tempfile.gettempdir())
    if len(usual) <= SHORT_TMP_MAX or not os.access("/tmp", os.W_OK):
        return None
    return os.path.realpath("/tmp")


def temporary_work_dir(test: unittest.TestCase) -> str:
    """Point the factory's work root, and the root of the items' temporary
    folders, at two temporary folders for `test`, and put the environment
    back after it. Every test that ticks calls this from its setUp, so no
    tick can reach the real work folders or /private/tmp/pbf-<uid>. The tmp
    root is made by tempfile (mode 0700, this user's), as the real one must
    be, in a short folder (short_tmp). Returns the work root."""
    for name in (TMP_ENV, WORK_ENV):
        folder = tempfile.TemporaryDirectory(dir=short_tmp() if name == TMP_ENV else None)
        before = os.environ.get(name)
        os.environ[name] = os.path.realpath(folder.name)

        def restore(name=name, before=before, folder=folder):
            if before is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = before
            folder.cleanup()

        test.addCleanup(restore)
    return os.environ[WORK_ENV]


GH_ENV = "BACKLOG_FACTORY_GH_BINARY"      # factory_git.GH_ENV
GIT_TIMEOUT = 60
# The whole global git config of a git_project test: git's default per-user
# ignore and attributes files (under XDG_CONFIG_HOME or ~/.config/git) are
# read even with an empty GIT_CONFIG_GLOBAL, unless these name another file.
# No upkeep either: git starts it in the background, where it writes into a folder
# the test is copying or removing.
GLOBAL_CONFIG = ("[core]\n\texcludesFile = /dev/null\n\tattributesFile = /dev/null\n"
                 + ("\tlongpaths = true\n" if os.name == "nt" else "") +
                 "[gc]\n\tauto = 0\n[maintenance]\n\tauto = false\n")


def _set_env(test: unittest.TestCase, name: str, value: str) -> None:
    """Set one environment variable for `test`, and put it back after it."""
    before = os.environ.get(name)
    os.environ[name] = value

    def restore():
        if before is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = before

    test.addCleanup(restore)


def fixture_git(root, *args) -> str:
    """Run git in `root` to build a fixture, and return its output. The
    environment is the test's own, which git_project has cut off from this
    computer's global and system git settings."""
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                          timeout=GIT_TIMEOUT, stdin=subprocess.DEVNULL)
    if done.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {done.stderr.strip()}")
    return done.stdout


def plumbed_commit(root, parent, files=None, remove=(), links=None, message="plumbed") -> str:
    """A commit on `parent` made with git's plumbing, never through the
    working tree or the index: `files` ({path: text or bytes}) and `links`
    ({path: target}) are added, `remove` removed, each path exactly as given,
    with core.precomposeunicode off, so a name in Unicode NFD is committed in
    NFD whatever this disk does with names. Returns the commit; no branch
    moves."""
    with tempfile.TemporaryDirectory() as folder:
        env = dict(os.environ, GIT_INDEX_FILE=os.path.join(folder, "index"))

        def git(*args, data=None):
            done = subprocess.run(["git", "-C", str(root), "-c", "core.precomposeunicode=false",
                                   "-c", "core.protectNTFS=false",
                                   "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                                   *args], capture_output=True, env=env, input=data,
                                  timeout=GIT_TIMEOUT)
            if done.returncode != 0:
                raise AssertionError(f"git {' '.join(args)} failed: {done.stderr!r}")
            return done.stdout.decode("utf-8").strip()

        git("read-tree", parent)
        for path in remove:
            git("update-index", "--force-remove", "--", path)
        for path, text in (files or {}).items():
            blob = git("hash-object", "-w", "--stdin",
                       data=text if isinstance(text, bytes) else text.encode("utf-8"))
            git("update-index", "--add", "--cacheinfo", f"100644,{blob},{path}")
        for path, target in (links or {}).items():
            blob = git("hash-object", "-w", "--stdin", data=target.encode("utf-8"))
            git("update-index", "--add", "--cacheinfo", f"120000,{blob},{path}")
        tree = git("write-tree")
        return git("commit-tree", tree, "-p", parent, "-m", message)


def git_project(test: unittest.TestCase) -> dict:
    """A temporary project for `test`: a git repository on `main` with one
    commit holding a README and an empty backlog at docs/backlog/, and a
    local bare repository as `origin`, pushed. Returns {"root", "backlog",
    "remote"} (real paths). For the rest of the test, git reads no global or
    system settings (GIT_CONFIG_GLOBAL names a file holding only
    GLOBAL_CONFIG, GIT_CONFIG_NOSYSTEM) and no per-user ignore or attributes
    file (XDG_CONFIG_HOME is an empty temporary folder, and the global file
    points core.excludesFile and core.attributesFile at /dev/null), so a
    hook, a signing rule, a template or an ignore rule on this computer
    cannot change a result; the identity is set in the repository's own
    config."""
    import core                       # the test module put the scripts on sys.path

    folder = tempfile.TemporaryDirectory()
    test.addCleanup(folder.cleanup)
    base = os.path.realpath(folder.name)
    empty = os.path.join(base, "gitconfig")
    with open(empty, "w") as f:
        f.write(GLOBAL_CONFIG)
    xdg = os.path.join(base, "xdg")
    os.mkdir(xdg)
    _set_env(test, "GIT_CONFIG_GLOBAL", empty)
    _set_env(test, "GIT_CONFIG_NOSYSTEM", "1")
    _set_env(test, "XDG_CONFIG_HOME", xdg)
    root = os.path.join(base, "project")
    remote = os.path.join(base, "remote.git")
    os.mkdir(root)
    fixture_git(root, "init", "-q", "-b", "main")
    fixture_git(root, "config", "user.name", "Test")
    fixture_git(root, "config", "user.email", "test@example.invalid")
    with open(os.path.join(root, "README.md"), "w", newline="\n") as f:
        f.write("# Project\n")
    backlog = os.path.join(root, "docs", "backlog", "product-backlog.json")
    core.init(backlog)
    fixture_git(root, "add", "--", "README.md", "docs/backlog/product-backlog.json")
    fixture_git(root, "commit", "-q", "-m", "first")
    fixture_git(base, "init", "-q", "--bare", "-b", "main", remote)
    fixture_git(root, "remote", "add", "origin", remote)
    fixture_git(root, "push", "-q", "origin", "main")
    fixture_git(root, "fetch", "-q", "origin")
    from pathlib import Path
    return {"root": Path(root), "backlog": Path(backlog), "remote": Path(remote)}


def fake_gh(test: unittest.TestCase, script: str) -> str:
    """An executable standing in for gh, whose text is `script` (a shell
    script; #!/bin/sh is put first when it names no interpreter), named by
    BACKLOG_FACTORY_GH_BINARY for the rest of `test`. Returns its path."""
    folder = tempfile.TemporaryDirectory()
    test.addCleanup(folder.cleanup)
    path = os.path.join(os.path.realpath(folder.name), "gh")
    path = program(path, script if script.startswith("#!") else "#!/bin/sh\n" + script)
    _set_env(test, GH_ENV, path)
    return path


def planned_gh(test: unittest.TestCase, plan: dict, lock_dir) -> str:
    """A fake gh (fake_gh) that answers from `plan` and logs each call: its
    arguments, its stdin and whether the backlog's write lock (a flock on
    `lock_dir`, the backlog's folder) was free while it ran. `plan` maps
    "<gh's first two arguments>" to one answer ({"out", "err", "code"}) or
    to a list of answers for the first, second, ... call. Returns the log's
    path; gh_calls reads it."""
    scripts = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "skills", "new-product-backlog", "scripts")
    folder = tempfile.TemporaryDirectory()
    test.addCleanup(folder.cleanup)
    base = os.path.realpath(folder.name)
    plan_path, log_path = os.path.join(base, "plan.json"), os.path.join(base, "calls.jsonl")
    with open(plan_path, "w") as f:
        json.dump(plan, f)
    fake_gh(test, f"""#!{sys.executable}
import json, os, sys
sys.path.insert(0, {scripts!r})
import compat
PLAN, LOG, LOCKDIR = {plan_path!r}, {log_path!r}, {str(lock_dir)!r}
args = sys.argv[1:]
data = sys.stdin.read() if "--body-file" in args else ""
free = True
if compat.WINDOWS:
    path = compat.folder_lock_path(LOCKDIR)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT)
else:
    fd = os.open(LOCKDIR, os.O_RDONLY)
try:
    compat.try_lock(fd)
    compat.unlock(fd)
except BlockingIOError:
    free = False
os.close(fd)
key = " ".join(args[:2])
seen = 0
if os.path.exists(LOG):
    with open(LOG) as f:
        seen = sum(1 for line in f if json.loads(line)["key"] == key)
with open(LOG, "a") as f:
    f.write(json.dumps({{"key": key, "args": args, "stdin": data, "lockFree": free}}) + "\\n")
with open(PLAN) as f:
    answer = json.load(f).get(key, {{}})
if isinstance(answer, list):
    answer = answer[min(seen, len(answer) - 1)]
sys.stderr.write(answer.get("err", ""))
sys.stdout.write(answer.get("out", ""))
sys.exit(answer.get("code", 0))
""")
    return log_path


def gh_calls(log_path) -> list:
    """The calls a planned_gh logged, in order."""
    import json
    if not os.path.exists(log_path):
        return []
    with open(log_path) as f:
        return [json.loads(line) for line in f.read().splitlines()]


EDITOR_PAGE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills",
                           "new-product-backlog", "templates", "editor.html")
requires_node = unittest.skipUnless(shutil.which("node"), "node is not installed")


def run_tab(helpers, call: str, cases: list) -> list:
    """What the page's own pure helpers give for `cases`, one answer per
    case: the blocks between `// <name>` and `// </name>` for each name of
    `helpers`, then `call`, a JavaScript expression in which `c` is the
    case. A test compares the answers with Python's, so the page and Python
    cannot come to say different things."""
    with open(EDITOR_PAGE, encoding="utf-8") as f:
        html = f.read()
    blocks = [html.split(f"// <{name}>")[1].split(f"// </{name}>")[0] for name in helpers]
    script = "\n".join(blocks) + (
        "\nconst cases = JSON.parse(require('fs').readFileSync(0, 'utf8'));\n"
        "process.stdout.write(JSON.stringify(cases.map(function (c) {\n"
        f"  return {call};\n"
        "})));\n")
    done = subprocess.run(["node", "-e", script], input=json.dumps(cases),
                          capture_output=True, text=True, timeout=60)
    if done.returncode:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)
