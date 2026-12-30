# skills/new-product-backlog/scripts/factory_git.py
"""Every write-side git call and every gh call of the execution stages. Pure
stdlib, plus factory_store.

git is always started with an argument list and a time limit, never through
a shell, in a process group of its own (ended whole on a time-out or any
exception, so a credential helper, an ssh or a hook does not outlive it),
with the launcher's environment less every GIT_* variable but ENV_KEEP
(those only say how to reach a remote, how to authenticate, or where the
per-user config is) plus GIT_TERMINAL_PROMPT=0 and GIT_OPTIONAL_LOCKS=0. A ref or a path that came
from data goes after --end-of-options or after --. A path is checked before
git sees it (check_path). Nothing here rebases, stashes, or pushes anything
but a factory/ branch. A fetch or a merge in the operator's repository
carries NO_MAINTENANCE, so it never starts `gc --auto` there.

gh is the binary BACKLOG_FACTORY_GH_BINARY names, else gh on the PATH, with
GH_PROMPT_DISABLED=1 and NO_COLOR=1. Its callers give it --repo, so it never
needs the operator's checkout: it runs in /.

Two guards while BACKLOG_FACTORY_NO_REAL_RUNS is set (a test process): gh
refuses unless BACKLOG_FACTORY_GH_BINARY names a fake, and fetch_base and
push refuse a remote whose address is not a local path.

An error's text is one line of at most 300 characters, with every real
absolute path cut to its last segment, so it can be logged or committed
without naming a home folder.

Checked with git 2.50.1 on 2026-12-21: `git cat-file -e --end-of-options
<rev>:<path>` and `git cat-file blob --end-of-options <rev>:<path>` work (a
first note here said otherwise: that "measurement" was zsh reading `$B:a`
as its own :a modifier, not git). A path "-x" after the colon is "path '-x'
does not exist", not an option. A fast-forward goes through with an
unrelated staged change; a real merge refuses it. A rev-list pathspec of
`:(top)` with `:(top,exclude,literal)<folder>` counts the commits that touch
a path outside the folder (and so needs no --literal-pathspecs).
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unicodedata
from pathlib import Path

import compat
import factory_store as store

GH_ENV = "BACKLOG_FACTORY_GH_BINARY"
# `auth`: the remote or gh refused the credentials (or there were none). It
# is never `network`, so a caller does not read it as "cannot be reached".
KINDS = ("timeout", "network", "refused", "missing", "other", "auth")
GH_KINDS = KINDS
TEXT_MAX = 300
FETCH_TIMEOUT = 120
PUSH_TIMEOUT = 120
CHANGED_LINES_MAX = 2000
LINKS_MAX = 10000               # symbolic links links() reads in one tree, at most
LINK_TARGET_MAX = 4096          # bytes of one link's target, at most
FACTORY_PREFIX = "factory/"
SYNC_RESULTS = ("off", "elsewhere", "level", "fast-forward", "merged", "behind")
CONFLICT_REASON = "the merge would conflict"
# What sync_main finds before it merges: (the name for --git-path, what it means).
# Checked in this order; the first found is named. A rebase-apply folder
# holding `applying` is a stopped `git am` (measured with git 2.50.1). The two
# message files are what an uncommitted `merge --squash`, `cherry-pick -n` or
# `revert -n` leaves, with no other marker; a refused merge deletes them.
IN_PROGRESS = (("MERGE_HEAD", "a merge"), ("CHERRY_PICK_HEAD", "a cherry-pick"),
               ("REVERT_HEAD", "a revert"), ("rebase-merge", "a rebase"),
               ("rebase-apply/applying", "an am"), ("rebase-apply", "a rebase"),
               ("sequencer", "a cherry-pick or a revert"), ("BISECT_START", "a bisect"))
MESSAGE_FILES = ("SQUASH_MSG", "MERGE_MSG")
SQUASH_MESSAGE_MAX = 200
REPLAY_TIMEOUT = 120
CONFLICT_PATHS_MAX = 50         # conflicting paths replay names, at most
# A cherry-pick needs a committer. The copy has no identity of its own (its git
# reads no per-user configuration), and this commit is never kept: the main
# repository's squash makes the commit that is.
REPLAY_WHO = {"GIT_AUTHOR_NAME": "factory", "GIT_AUTHOR_EMAIL": "factory@example.invalid",
              "GIT_COMMITTER_NAME": "factory", "GIT_COMMITTER_EMAIL": "factory@example.invalid"}
NO_MAINTENANCE = ("-c", "gc.auto=0", "-c", "maintenance.auto=false")
# Given to every git call that makes or changes a work-folder copy
# (factory_workspace): no hook and no fsmonitor command can run, whatever a
# config file there says.
NO_HOOKS = ("-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false")
# Every variable whose name starts with GIT_ is dropped from the environment
# of a git or gh call but these: they only say how to reach a remote, how to
# authenticate, or where the per-user config is. A list of names to drop kept
# missing one (GIT_CONFIG, GIT_ATTR_SOURCE and GIT_SHALLOW_FILE each changed a
# result). (factory_runner.scrubbed_env keeps a list of what to keep; a run
# needs no git variable at all.) Left out on purpose, though they concern a
# remote: GIT_ALLOW_PROTOCOL and GIT_PROTOCOL_FROM_USER (they can refuse the
# local clones a build makes), GIT_PROTOCOL (git's own, between its
# processes), and the connection tuning of GIT_HTTP_MAX_REQUESTS,
# GIT_HTTP_KEEPALIVE_* and GIT_CURL_FTP_NO_EPSV (a connection works without
# them). Under launchd none of these is set anyway (job_env).
ENV_KEEP = ("GIT_SSH", "GIT_SSH_COMMAND", "GIT_SSH_VARIANT", "GIT_ASKPASS",
            "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM",
            "GIT_PROXY_COMMAND", "GIT_HTTP_PROXY_AUTHMETHOD",
            "GIT_PROXY_SSL_CAINFO", "GIT_PROXY_SSL_CERT", "GIT_PROXY_SSL_KEY",
            "GIT_PROXY_SSL_CERT_PASSWORD_PROTECTED",
            "GIT_SSL_CAINFO", "GIT_SSL_CAPATH", "GIT_SSL_NO_VERIFY",
            "GIT_SSL_CERT", "GIT_SSL_CERT_TYPE", "GIT_SSL_KEY", "GIT_SSL_KEY_TYPE",
            "GIT_SSL_CERT_PASSWORD_PROTECTED", "GIT_SSL_VERSION", "GIT_SSL_CIPHER_LIST",
            "GIT_HTTP_LOW_SPEED_LIMIT", "GIT_HTTP_LOW_SPEED_TIME", "GIT_HTTP_USER_AGENT",
            "GIT_TERMINAL_PROMPT", "GIT_OPTIONAL_LOCKS")
_HEX40 = re.compile(r"[0-9a-f]{40}")
_HEXOID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")     # sha1 or sha256
_BRANCH = re.compile(r"[A-Za-z0-9._/-]{1,120}")
_GIT_AUTH = re.compile(
    r"authentication failed|permission denied \(publickey|could not read (username|password)|"
    r"returned error: 40[13]|permission to \S+ denied|invalid username or password|"
    r"host key verification failed|terminal prompts disabled", re.I)
_NETWORK = re.compile(
    r"could not resolve (host|proxy)|unable to access|connection (refused|reset|timed out)|"
    r"network is unreachable|operation timed out|could not read from remote|"
    r"does not appear to be a git repository|unable to connect|no route to host|"
    r"error connecting to|dial tcp|no such host|tls handshake|i/o timeout|"
    r"the remote end hung up", re.I)
_REFUSED = re.compile(
    r"rejected|refusing|refused|not possible to fast-forward|would be overwritten|"
    r"stale info|non-fast-forward|conflict|please commit your changes", re.I)
_AUTH = re.compile(r"not logged in|gh auth login|authentication (failed|required)|"
                   r"bad credentials|http 401", re.I)
# A real absolute path of two or more segments, not part of a web address
# (a slash after ":/" is the second slash of "https://").
_PATH = re.compile(r"(?<![\w.~-])(?<!:/)(?:/[^\s/'\"`<>(),;]+){2,}/?")
_HOMES = ("Users", "home")
# The folders of this computer: a home folder (also behind the name of the
# volume it is on), root's, the temporary roots.
# Each but /Users/<name> only with something in it: "/home" and "/tmp" alone
# can be addresses of a product.
_SEGMENT = r"[^\s/'\"`<>(),;]+"
_VOLUME = rf"/System/Volumes/Data|/Volumes/{_SEGMENT}(?: {_SEGMENT})*"
_USERS = rf"(?:{_VOLUME})?/Users/{_SEGMENT}"
_LOCAL_FOLDERS = (rf"{_USERS}|/(?:home/{_SEGMENT}|root|tmp|private/tmp|var/folders|"
                  rf"private/var)(?=/{_SEGMENT})")
ELLIPSIS = "…"
_SLUG_PART = r"[A-Za-z0-9_.-]+"
_SLUG = (
    re.compile(rf"https://github\.com/({_SLUG_PART})/({_SLUG_PART}?)(?:\.git)?/?"),
    re.compile(rf"git@github\.com:({_SLUG_PART})/({_SLUG_PART}?)(?:\.git)?/?"),
    re.compile(rf"ssh://git@github\.com/({_SLUG_PART})/({_SLUG_PART}?)(?:\.git)?/?"),
)


# The same on Windows: a drive letter or a server's name first, either slash.
# The account's own home is named apart, because a folder of a person's name
# can hold a space, at which a path otherwise ends.
_WIN_SEGMENT = r"[^\s\\/'\"`<>(),;:|?*]+"
_WIN_PATH = rf"(?<![A-Za-z0-9])(?:[A-Za-z]:|\\\\{_WIN_SEGMENT})(?:[\\/]+{_WIN_SEGMENT})+[\\/]*"


def _win_paths(root=None):
    named = [str(root).rstrip("/\\") if root is not None else "", _own_home()]
    named = [re.escape(place).replace(r"\\", r"[\\/]+") for place in named
             if place and compat.WINDOWS]
    return re.compile("".join(rf"{place}(?![\w-])(?:[\\/]+{_WIN_SEGMENT})*[\\/]*|"
                              for place in named) + _WIN_PATH, re.I)


def _short(match) -> str:
    parts = [part for part in re.split(r"[\\/]+", match.group(0)) if part]
    named = parts[1:] if parts[0].endswith(":") else parts
    if len(named) == 2 and named[0] in _HOMES:
        return ELLIPSIS                       # a home folder alone: no account name
    return ELLIPSIS + "/" + parts[-1]


def cut_paths(text: str) -> str:
    """`text` with every real absolute path cut to an ellipsis and its last
    segment (a home folder alone to the ellipsis), and nothing else changed."""
    return _win_paths().sub(_short, _PATH.sub(_short, text))


def _own_home() -> str:
    """This account's home folder without a slash at its end, or "" when it
    has none that could be told from the root of the disk."""
    try:
        return str(Path.home()).rstrip("/\\")
    except RuntimeError:
        return ""


def cut_local_paths(text: str, root=None) -> str:
    """`text` with only the paths on this computer cut, as cut_paths cuts
    them: those under a home folder (also behind a volume's name), this
    account's own home wherever it is, a temporary root or `root` (the
    repository's own). A home folder alone leaves the ellipsis and no account
    name. For a drawing, where "/settings/account" is an address of the
    product and part of what the operator approves."""
    if compat.WINDOWS:                  # whole, before a part of one looks like another path
        text = _win_paths(root).sub(_short, text)
    folders, homes, home = _LOCAL_FOLDERS, _USERS, _own_home()
    if root is not None and str(root).strip("/"):
        folders = re.escape(str(root).rstrip("/")) + r"(?![\w-])|" + folders
    if home:
        folders += "|" + re.escape(home) + r"(?![\w-])"
        homes += "|" + re.escape(home)

    def short(match) -> str:
        alone = re.fullmatch(homes, match.group(0).rstrip("/"))
        return ELLIPSIS if alone else _short(match)

    text = re.sub(rf"(?<![\w.~-])(?<!:/)(?:{folders})(?:/{_SEGMENT})*/?", short, text)
    return _win_paths().sub(_short, text)     # a drive letter is never a product's address


def clean(text, limit: int = TEXT_MAX) -> str:
    """`text` as one plain line of at most `limit` characters, with every
    real absolute path cut to an ellipsis and its last segment."""
    line = store.one_line(text if isinstance(text, str) else str(text), 100_000)
    return cut_paths(line)[:limit]


class GitError(Exception):
    """git (or gh) failed. `kind` is one of KINDS; `text` is one clean line."""
    kinds = KINDS

    def __init__(self, kind: str, text):
        if kind not in self.kinds:
            raise ValueError(f"not a kind of {type(self).__name__}: {kind!r}")
        self.kind = kind
        self.text = clean(text)
        super().__init__(self.text)


class GhError(GitError):
    """gh failed: the kinds of GitError (`auth`: gh is not logged in)."""
    kinds = GH_KINDS


def _env(extra: dict) -> dict:
    """The launcher's environment less every GIT_* variable not in ENV_KEEP,
    plus `extra`."""
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("GIT_") or k in ENV_KEEP}
    env.update(extra)
    return env


_FILES_FOLLOW = re.compile(r"would be (overwritten|removed) by")    # git lists them below
FILES_SHOWN = 2                 # files named after such a line, at most


def _said(err: str, out: str = "") -> str:
    """What git said, for an error: its fatal:, error:, remote: and push
    status lines, and any line about credentials (ssh's), else its first
    line. A line saying files would be overwritten (or removed) by a merge
    keeps the first FILES_SHOWN of the indented lines that list them."""
    raw = [ln for ln in (err or "").splitlines() if ln.strip()]
    lines = [ln.strip() for ln in raw]
    marked = []
    for i, ln in enumerate(lines):
        if not (ln.startswith(("fatal:", "error:", "!", "remote:")) or _GIT_AUTH.search(ln)):
            continue
        marked.append(ln)
        if _FILES_FOLLOW.search(ln):
            listed = []
            for following in raw[i + 1:]:
                if not following[:1].isspace():
                    break
                listed.append(following.strip())
            marked += listed[:FILES_SHOWN] + (["..."] if len(listed) > FILES_SHOWN else [])
    if marked:
        return " ".join(marked)
    if lines:
        return lines[0]
    return (out or "").strip().splitlines()[0] if (out or "").strip() else "git failed"


def _kind(text: str) -> str:
    if _GIT_AUTH.search(text):
        return "auth"
    if _NETWORK.search(text):
        return "network"
    if _REFUSED.search(text):
        return "refused"
    return "other"


# Every git call here sees the objects as they are: no replace ref (a
# `git replace` could change the tree squash keeps) and no graft (an empty
# graft file; measured on git 2.50.1: /dev/null works and, in a repository
# with no info/grafts, prints nothing). git does not pass either variable to
# the upload-pack of a local fetch, so a grafts file in the main repository
# still widens what a fetch sends: factory_workspace refuses to copy from
# such a repository.
NO_REWRITES = {"GIT_NO_REPLACE_OBJECTS": "1", "GIT_GRAFT_FILE": "/dev/null"}
# Git for Windows brings a credential manager that asks in a window, which a
# job would wait for: with this it gives what it has kept or fails.
NO_WINDOW = {"GCM_INTERACTIVE": "never"} if compat.WINDOWS else {}


# A path the launcher gives git is one git printed: a name from a tree, as
# stored. git init and git clone on a Mac write core.precomposeunicode=true
# into a repository's config, and git then turns every path on its command
# line into NFC, so a name committed in NFD matches nothing: its diff is
# empty, show finds no file (measured on git 2.50.1). Every git call that
# names a path from git's own output passes AS_STORED (by_path), so the
# name is read as it is. Not on a call that reads names from a working
# tree's disk (status, add, merge), where the setting also decides how those
# names are taken. by_path adds --literal-pathspecs too: a file named
# ":(top)z.py" or "a*.py" is that name, never pathspec magic or a glob
# (measured with ls-tree on git 2.50.1: without it the first matched
# nothing and ":(icase)Q/" was refused as magic ls-tree does not support).
# Every function here that names a path goes through _run_path, _call_path
# or _stream, which apply it; a test reads this file to keep it so.
AS_STORED = ("-c", "core.precomposeunicode=false")
_clock = time.monotonic         # what a `deadline` is measured on (tests replace it)


def _subcommand(args) -> str:
    """The git subcommand in `args`: the first that is neither an option nor
    an option's value (by_path puts "-c" and its setting first)."""
    return next((a for a in args if not a.startswith("-") and "=" not in a), "")


def _left(deadline, timeout, what) -> float:
    """The seconds one git call may take: `timeout`, or less when
    `deadline` (on _clock) is nearer, measured as the call starts.
    GitError("timeout") when nothing is left, so the call never starts."""
    if deadline is None:
        return timeout
    left = deadline - _clock()
    if left <= 0:
        raise GitError("timeout", f"git {what} was not started: its time was spent")
    return min(timeout, left)


def by_path(args) -> list:
    """`args` of a git call that names a path, read as stored (AS_STORED)
    and literally (--literal-pathspecs)."""
    return [*AS_STORED, "--literal-pathspecs", *args]


def _git_env(extra=None) -> dict:
    return _env({"GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", **NO_REWRITES,
                 **NO_WINDOW, **(extra or {})})


def _end_group(proc) -> None:
    """SIGKILL to `proc`'s whole process group, then reap the leader."""
    compat.end(proc, compat.KILL)
    proc.wait()


def _run_group(argv, timeout, env, input=None, cwd=None,
               binary=False) -> subprocess.CompletedProcess:
    """Run `argv` to its end in a process group of its own. On a time-out
    (subprocess.TimeoutExpired, re-raised) or any other exception the whole
    group is ended first. OSError when it cannot be started. With `binary`
    the input and the output are bytes."""
    # No newline is translated on its way in (Windows would write "\\r\\n"), so
    # the text is made bytes and back here, as `text` would do on a Mac.
    if isinstance(input, str):
        input = input.encode("utf-8", "replace")
    proc = compat.start(argv, stdin=subprocess.PIPE if input is not None
                        else subprocess.DEVNULL, stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE, env=env, cwd=cwd)
    try:
        out, err = proc.communicate(input=input, timeout=timeout)
    except BaseException:
        _end_group(proc)
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if stream is not None:
                stream.close()
        raise
    finally:
        compat.release(proc)
    if not binary:
        out, err = (text.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")
                    for text in (out, err))
    return subprocess.CompletedProcess(argv, proc.returncode, out, err)


def _call(root, args, timeout, input=None, env=None) -> subprocess.CompletedProcess:
    """git in `root`, to its end, with `env` added to its environment after
    the allow-list. Raises GitError only for a time-out or a git that cannot
    be started."""
    argv = ["git", "-C", str(root), *args]
    what = f"git {_subcommand(args)}".strip()
    try:
        return _run_group(argv, timeout, _git_env(env), input)
    except subprocess.TimeoutExpired:
        raise GitError("timeout", f"{what} took longer than {timeout:g} seconds") from None
    except OSError as e:
        raise GitError("missing", f"git could not be started: {e}") from None


def run(root, args, timeout=30, check=True, input=None, env=None) -> str:
    """git's stdout for `args` in `root`. With `check`, an exit code other
    than 0 raises GitError (kind auth, network, refused or other, by what
    git said). Raises only GitError. `env` (a dict) is added to git's
    environment after the GIT_* allow-list, so what the caller sets passes.

    git runs in a process group of its own, so a signal to the launcher's
    group (launchd ending a stopped job, say) does not reach it: `timeout`
    is what bounds it, and on that time-out, or any exception here, its
    whole group is ended."""
    done = _call(root, list(args), timeout, input, env)
    if check and done.returncode != 0:
        text = _said(done.stderr, done.stdout)
        # The kind is read from everything git said: ssh's "Permission denied
        # (publickey)" is not on a fatal: line.
        raise GitError(_kind(f"{done.stderr}\n{text}"), text)
    return done.stdout


def _run_path(root, args, timeout=30, check=True) -> str:
    """run() of a git call that names a path (by_path)."""
    return run(root, by_path(args), timeout=timeout, check=check)


def _call_path(root, args, timeout) -> subprocess.CompletedProcess:
    """_call() of a git call that names a path (by_path)."""
    return _call(root, by_path(args), timeout)


def _commit_arg(value) -> str:
    """A revision given as data: a string that is not empty, holds no
    whitespace or NUL and does not start with "-"."""
    if not (isinstance(value, str) and value and not value.startswith("-")
            and not any(c.isspace() or c == "\x00" for c in value)):
        raise ValueError(f"not a revision: {value!r}")
    return value


def check_path(path) -> str:
    """A path inside the repository, given as data. Absolute, starting with
    "-", holding a ".." part, a NUL or a line break: ValueError."""
    if not (isinstance(path, str) and path and not path.startswith(("/", "-"))
            and not any(c in path for c in "\x00\n\r")
            and ".." not in path.split("/")):
        raise ValueError(f"not a path inside the repository: {path!r}")
    return path


def check_factory_branch(branch) -> str:
    if not (isinstance(branch, str) and branch.startswith(FACTORY_PREFIX)
            and _BRANCH.fullmatch(branch) and len(branch) > len(FACTORY_PREFIX)
            and ".." not in branch and not branch.endswith(("/", ".", ".lock"))
            and "//" not in branch):
        raise ValueError(f"not a factory/ branch: {branch!r}")
    return branch


# ------------------------------------------------------------- reading ----

def identity(root) -> dict | None:
    """The repository's user.name and user.email, or None when either is
    unset."""
    try:
        name = run(root, ["config", "--get", "user.name"], check=False).strip()
        email = run(root, ["config", "--get", "user.email"], check=False).strip()
    except GitError:
        return None
    return {"name": name, "email": email} if name and email else None


def current_branch(root) -> str | None:
    """The branch checked out in `root`'s worktree, as its name under
    refs/heads/, or None (a detached HEAD, or git could not tell). Read from
    the full ref name: `--short` gives "heads/<name>" when a tag shares the
    name."""
    try:
        done = _call(root, ["symbolic-ref", "--quiet", "HEAD"], 30)
    except GitError:
        return None
    ref = done.stdout.strip()
    if done.returncode != 0 or not ref.startswith("refs/heads/") or ref == "refs/heads/":
        return None
    return ref[len("refs/heads/"):]


def checked_out(root, branch) -> bool:
    """Whether any worktree of `root`'s repository (the main one or a linked
    one) has `branch` checked out, from `git worktree list --porcelain`.
    GitError when git cannot tell."""
    want = f"branch refs/heads/{branch}"
    out = run(root, ["worktree", "list", "--porcelain"])
    return any(line == want for line in out.splitlines())


def fetch_one(repo, source, what, timeout, config=(), env=None) -> tuple:
    """Fetch the one ref or commit `what` from the repository at path
    `source` into `repo`, to FETCH_HEAD only: no tags, no submodules, a
    shallow source's boundary taken as it is (--update-shallow; without it
    git refuses the fetch yet exits 0). Returns (the commit FETCH_HEAD
    names, or None when nothing came, what git said as one clean line).
    `config` is put before git's subcommand (NO_HOOKS, say), and `env` (a
    dict) added to git's environment as run() adds it. Raises GitError only
    for a time-out or a git that cannot start."""
    (Path(repo) / ".git" / "FETCH_HEAD").unlink(missing_ok=True)
    done = _call(repo, [*config, *NO_MAINTENANCE, "fetch", "--no-tags", "--no-recurse-submodules",
                        "--update-shallow", "--", str(source), what], timeout, None, env)
    lines = [ln.strip() for ln in (done.stderr or "").splitlines() if ln.strip()]
    marked = [ln for ln in lines if ln.startswith(("fatal:", "error:", "warning:"))]
    said = clean(" ".join(marked) if marked else (lines[0] if lines else "git said nothing"))
    fetched = head_of(repo, "FETCH_HEAD") if done.returncode == 0 else None
    return fetched, said


def head_of(root, ref, timeout=30) -> str | None:
    """The commit `ref` names, or None (also when git takes longer than
    `timeout` seconds)."""
    if not (isinstance(ref, str) and ref):
        return None
    try:
        done = _call(root, ["rev-parse", "--verify", "--quiet", "--end-of-options",
                            ref + "^{commit}"], timeout)
    except GitError:
        return None
    out = done.stdout.strip()
    return out if done.returncode == 0 and _HEX40.fullmatch(out) else None


def show_prefix(root, timeout=30) -> str:
    """Where `root` is inside its repository's work tree, as git says it
    (`rev-parse --show-prefix`): "" at the top level, "app/" below it.
    GitError when git cannot tell (not a repository, a time-out)."""
    return run(root, ["rev-parse", "--show-prefix"], timeout=timeout).rstrip("\n")


def is_ancestor(root, a, b) -> bool:
    """Whether commit `a` is an ancestor of (or is) `b`."""
    done = _call(root, ["merge-base", "--is-ancestor", "--end-of-options",
                        _commit_arg(a), _commit_arg(b)], 30)
    if done.returncode in (0, 1):
        return done.returncode == 0
    text = _said(done.stderr)
    raise GitError(_kind(text), text)


def parents_of(root, commit, timeout=30) -> list:
    """The parents of `commit`, in order ([] for a root commit). GitError
    when git cannot read it (no such commit, a time-out)."""
    out = run(root, ["rev-list", "--parents", "-n", "1", "--end-of-options",
                     _commit_arg(commit)], timeout=timeout).split()
    if not out or not all(_HEX40.fullmatch(x) for x in out):
        raise GitError("other", f"git gave no commit for {commit[:12]}")
    return out[1:]


def commit_count(root, base, head) -> int:
    """How many commits `head` has that `base` lacks."""
    out = run(root, ["rev-list", "--count", "--end-of-options",
                     f"{_commit_arg(base)}..{_commit_arg(head)}"])
    return int(out.strip())


def _remote_urls(root, remote, push=False) -> list:
    args = ["remote", "get-url", "--all"] + (["--push"] if push else []) + ["--", remote]
    try:
        out = run(root, args, timeout=10)
    except GitError:
        return []
    return [u.strip() for u in out.splitlines() if u.strip()]


def _guard_remote(root, remote, push=False) -> None:
    """In a test process, refuse a remote whose address is not a local path."""
    if not os.environ.get(store.NO_REAL_RUNS_ENV):
        return
    urls = _remote_urls(root, remote, push)
    if not urls or not all(os.path.isabs(u) or u.startswith("file://") for u in urls):
        raise RuntimeError(f"refusing to reach remote {remote!r}: {store.NO_REAL_RUNS_ENV} is "
                           "set and its address is not a local path")


def fetch_base(root, remote, branch, timeout=FETCH_TIMEOUT) -> str:
    """Fetch `branch` of `remote` into refs/remotes/<remote>/<branch> and
    return its commit, writing no FETCH_HEAD (the operator's is left as it
    was). A credential failure is GitError("auth", ...), as for push; every
    other failure is GitError("network", ...)."""
    _guard_remote(root, remote)
    _commit_arg(remote)
    _commit_arg(branch)
    tracking = f"refs/remotes/{remote}/{branch}"
    try:
        run(root, [*NO_MAINTENANCE, "fetch", "--no-tags", "--no-recurse-submodules",
                   "--no-write-fetch-head", "--end-of-options", remote,
                   f"+refs/heads/{branch}:{tracking}"],
            timeout=timeout)
    except GitError as e:
        raise GitError("auth" if e.kind == "auth" else "network", e.text) from None
    head = head_of(root, tracking)
    if head is None:
        raise GitError("network", f"the fetch of {remote}/{branch} left no commit")
    return head


def changed(root, base, head) -> list:
    """Each path changed from `base` to `head`: {"path", "status", "old"},
    `status` one letter, `old` the earlier path of a rename or a copy."""
    out = run(root, ["diff", "--no-ext-diff", "--no-textconv", "--no-color", "--name-status",
                     "-z", "-M", "--end-of-options", _commit_arg(base), _commit_arg(head),
                     "--"])
    fields = out.split("\0")
    result, i = [], 0
    while i < len(fields) and fields[i]:
        letter = fields[i][0]
        if letter in "RC":
            result.append({"path": fields[i + 2], "status": letter, "old": fields[i + 1]})
            i += 3
        else:
            result.append({"path": fields[i + 1], "status": letter, "old": None})
            i += 2
    return result


def sizes(root, base, head) -> dict:
    """{"files", "lines"} of the change from `base` to `head`: lines added
    plus deleted; a binary file is one file and no lines."""
    out = run(root, ["diff", "--no-ext-diff", "--no-textconv", "--no-color", "--numstat",
                     "-z", "-M", "--end-of-options", _commit_arg(base), _commit_arg(head),
                     "--"])
    fields = out.split("\0")
    files = lines = 0
    i = 0
    while i < len(fields) and fields[i]:
        added, deleted, path = fields[i].split("\t", 2)
        files += 1
        if added != "-":
            lines += int(added) + int(deleted)
        i += 3 if path == "" else 1          # a rename: the two paths follow
    return {"files": files, "lines": lines}


def _stream(root, args, timeout, take):
    """Start git in `root` and hand its stdout to `take(stream)`, which reads
    what it needs and returns (result, stopped_early). A git that took
    longer than `timeout` seconds raises GitError("timeout"); one that failed
    before `take` stopped it raises GitError. Returns `take`'s result. Every
    caller reads, most by path: the paths are read as stored (by_path)."""
    argv = ["git", "-C", str(root), *by_path(args)]
    with tempfile.TemporaryFile() as err:
        try:
            proc = compat.start(argv, stdout=subprocess.PIPE, stderr=err,
                                stdin=subprocess.DEVNULL, env=_git_env())
        except OSError as e:
            raise GitError("missing", f"git could not be started: {e}") from None
        fired = []

        def expire():
            fired.append(True)
            compat.end(proc, compat.KILL)

        timer = threading.Timer(timeout, expire)
        timer.start()
        early = False
        try:
            result, early = take(proc.stdout)
        finally:
            timer.cancel()
            if proc.poll() is None or early:
                compat.end(proc, compat.KILL)     # stopped early, or an exception
            proc.stdout.close()
            proc.wait()
            compat.release(proc)
        if fired and not early:
            raise GitError("timeout", f"git {_subcommand(args)} took longer than {timeout:g} "
                                      "seconds")
        if not early and proc.returncode != 0:
            err.seek(0)
            text = _said(err.read().decode("utf-8", "replace"))
            raise GitError(_kind(text), text)
    return result


def _bounded(root, args, limit, timeout=30) -> bytes | None:
    """git's stdout, or None when it is longer than `limit` bytes."""
    def take(stream):
        data = stream.read(limit + 1)
        return (None, True) if len(data) > limit else (data, False)
    return _stream(root, args, timeout, take)


def line_counts(root, base, head) -> dict:
    """{path: (added, deleted)} of each change from `base` to `head` (a
    rename's new name), as --numstat counts its lines, or None for a change
    git counts as binary (--numstat gives "-": a file holding a NUL byte at
    either end, whether or not it was text at the base). A change of mode
    only, an empty file and a rename with no edit count (0, 0)."""
    out = run(root, ["diff", "--no-ext-diff", "--no-textconv", "--no-color", "--numstat",
                     "-z", "-M", "--end-of-options", _commit_arg(base), _commit_arg(head),
                     "--"])
    fields = out.split("\0")
    found, i = {}, 0
    while i < len(fields) and fields[i]:
        added, deleted, path = fields[i].split("\t", 2)
        if path == "":                      # a rename: the two paths follow
            path, i = fields[i + 2], i + 3
        else:
            i += 1
        found[path] = None if added == "-" else (int(added), int(deleted))
    return found


def binary_paths(root, base, head) -> set:
    """The paths (a rename's new name) whose change from `base` to `head` git
    counts as binary (line_counts gives None)."""
    return {path for path, counts in line_counts(root, base, head).items() if counts is None}


DIFF_READ = 65536               # bytes of one diff line read at once, at least
_NOT_SHOWN = ("Cc", "Cf", "Cs", "Zl", "Zp")


def plain_text(line: str) -> str:
    """One line of git's output as it is shown: a tab kept, every other
    control or format character and a line or paragraph separator a ?
    (nothing can move a cursor, reorder what is read, or start a line)."""
    return "".join("?" if c != "\t" and unicodedata.category(c) in _NOT_SHOWN else c
                   for c in line)


def _units(text: str) -> int:
    """The length of `text` in UTF-16 units, a lone surrogate counted as one."""
    return len(text) + sum(1 for c in text if c > "\uffff")


def in_pieces(line: str, most: int, more: str) -> str:
    """`line` on as many lines as it needs, none longer than `most` UTF-16
    units (so never more than `most` characters): the first starts as `line`
    does, each later one with `more`, which counts in its length. Without
    each line break and the `more` after it, it is `line` again."""
    if len(line) * 2 <= most or _units(line) <= most:
        return line
    out, start, used = [], 0, 0
    for n, c in enumerate(line):
        size = 2 if c > "\uffff" else 1
        if used + size > most:
            out.append(line[start:n])
            start, used = n, _units(more)
        used += size
    return ("\n" + more).join(out + [line[start:]])


def diff_file(root, base, head, paths, limit, line_max, longest, mark, more) -> tuple:
    """(text, cut) of the diff of `paths` (a file, or a rename's old and new
    names) from `base` to `head`, with a rename found (-M), no external diff
    and no textconv. Each line is plain_text; one longer than `line_max` is
    written whole on several lines, each but the first after `more`
    (in_pieces). A line longer than `longest` characters is cut there and
    followed by a line of `mark` saying so, and `cut` is True. `text` is None
    when the whole, marks included, is longer than `limit` characters (git is
    stopped as soon as it is). Of a longer line only the start is held in
    memory: the rest is read and counted, not kept."""
    # A character is at most four bytes, so a line not read to its end in one
    # go is longer than `longest`.
    most = max(DIFF_READ, 4 * longest + 8)
    args = ["diff", "--no-ext-diff", "--no-textconv", "--no-color",
            "-M", "--end-of-options", _commit_arg(base), _commit_arg(head), "--",
            *[check_path(path) for path in paths]]

    def take(stream):
        out, size, cut = [], 0, False
        while True:
            raw = stream.readline(most)
            if not raw:
                break
            ended, extra = raw.endswith(b"\n"), 0
            while not ended:
                rest = stream.readline(DIFF_READ)
                if not rest:
                    break
                extra += len(rest)
                ended = rest.endswith(b"\n")
            line = raw.decode("utf-8", "replace").rstrip("\n")
            if line.endswith("\r"):
                line = line[:-1]
            piece = in_pieces(plain_text(line[:longest]), line_max, more) + "\n"
            if extra or len(line) > longest:
                cut = True
                piece += mark + f"the line above was cut at {longest} characters\n"
            size += len(piece)
            if size > limit:
                return (None, cut), True
            out.append(piece)
        return ("".join(out), cut), False
    return _stream(root, args, 60, take)


def changed_lines(root, base, head, path) -> list:
    """The added and removed lines (with their + or -) of `path`'s diff from
    `base` to `head`, at most CHANGED_LINES_MAX."""
    return changed_lines_cut(root, base, head, path)[0]


def changed_lines_cut(root, base, head, path) -> tuple:
    """(changed_lines, cut): `cut` is True when the diff held more added and
    removed lines than CHANGED_LINES_MAX, so the list is not all of them."""
    # --text: an attribute of the operator's (`-diff`, a NUL in the file)
    # would otherwise turn the diff into "Binary files differ", no lines.
    args = ["diff", "--no-ext-diff", "--no-textconv", "--no-color",
            "--text", "--end-of-options", _commit_arg(base), _commit_arg(head), "--",
            check_path(path)]

    def take(stream):
        out, in_hunk = [], False
        for raw in stream:
            line = raw.decode("utf-8", "replace").rstrip("\n").rstrip("\r")
            if line.startswith("@@"):
                in_hunk = True
            elif line.startswith("diff --git"):
                in_hunk = False
            elif in_hunk and line[:1] in ("+", "-"):
                if len(out) >= CHANGED_LINES_MAX:
                    return (out, True), True
                out.append(line)
        return (out, False), False
    return _stream(root, args, 30, take)


def mode_of(root, commit, path, timeout=None) -> str | None:
    """The mode of exactly `path` in `commit`'s tree ("040000" a folder,
    "100644" or "100755" a file, "120000" a symbolic link, "160000" a
    submodule), or None when it is not there. git never follows a link in a
    tree, so a path under a linked folder is not there. `timeout` seconds
    (30 when None)."""
    out = _run_path(root, ["ls-tree", "-z", "--full-tree", "--end-of-options",
                           _commit_arg(commit), "--", check_path(path)],
                    timeout=30 if timeout is None else timeout)
    for record in out.split("\0"):
        meta, tab, name = record.partition("\t")
        if tab and name == path:
            return meta.split(" ", 1)[0]
    return None


def names(root, commit, folder=None) -> list:
    """The names of the entries directly in `folder` of `commit`'s tree (the
    root when None), as git holds them, in git's order. Empty when `folder`
    is not a folder there."""
    args = ["ls-tree", "-z", "--full-tree", "--name-only", "--end-of-options",
            _commit_arg(commit)]
    if folder is not None:
        args += ["--", check_path(folder).rstrip("/") + "/"]
    out = _run_path(root, args, timeout=30)
    prefix = "" if folder is None else folder.rstrip("/") + "/"
    return [name[len(prefix):] for name in out.split("\0") if name.startswith(prefix) and name]


def _batch(root, args, oids, timeout=120) -> bytes:
    """git cat-file `args` (--batch or --batch-check) fed `oids`, as bytes."""
    argv = ["git", "-C", str(root), "cat-file", *args]
    try:
        done = _run_group(argv, timeout, _git_env(), "".join(o + "\n" for o in oids).encode(),
                          binary=True)
    except subprocess.TimeoutExpired:
        raise GitError("timeout", f"git cat-file took longer than {timeout:g} seconds") from None
    except OSError as e:
        raise GitError("missing", f"git could not be started: {e}") from None
    if done.returncode != 0:
        raise GitError("other", _said(done.stderr.decode("utf-8", "replace"), ""))
    return done.stdout


def listing(root, commit, timeout=None) -> list:
    """[(mode, path)] of every entry of `commit`'s tree, at any depth (a
    blob, a link or a submodule: ls-tree -r), as git holds them. `timeout`
    seconds (120 when None)."""
    out = run(root, ["ls-tree", "-r", "-z", "--full-tree", "--end-of-options",
                     _commit_arg(commit)], timeout=120 if timeout is None else timeout)
    found = []
    for record in out.split("\0"):
        meta, tab, name = record.partition("\t")
        if tab:
            found.append((meta.split(" ", 1)[0], name))
    return found


def links(root, commit, limit=None, timeout=None, deadline=None) -> dict:
    """{path: target} of every symbolic link in `commit`'s tree, the target
    as the link holds it (relative or absolute, never resolved). GitError
    ("other") when there are more than `limit` (LINKS_MAX, read when called,
    when None), or when a link's blob is
    larger than LINK_TARGET_MAX bytes (its size is read from git's header
    first, so no such blob is read). `timeout` bounds each of its three git
    calls (120 seconds when None), and with `deadline` (on _clock) each gets
    at most what is left of it when it starts (_left)."""
    limit = LINKS_MAX if limit is None else limit
    timeout = 120 if timeout is None else timeout
    listing = run(root, ["ls-tree", "-r", "-z", "--full-tree", "--end-of-options",
                         _commit_arg(commit)], timeout=_left(deadline, timeout, "ls-tree"))
    found = []
    for record in listing.split("\0"):
        meta, tab, name = record.partition("\t")
        parts = meta.split(" ")
        if tab and len(parts) == 3 and parts[0] == "120000" and _HEXOID.fullmatch(parts[2]):
            found.append((name, parts[2]))
    if len(found) > limit:
        raise GitError("other", f"the tree holds more than {limit} symbolic links")
    if not found:
        return {}
    headers = _batch(root, ["--batch-check"], [oid for _, oid in found],
                     _left(deadline, timeout, "cat-file")).split(b"\n")
    for (name, oid), header in zip(found, headers):
        parts = header.decode("ascii", "replace").split(" ")
        if len(parts) != 3 or parts[1] != "blob" or not parts[2].isdigit():
            raise GitError("other", f"git cat-file gave no blob for the link {name}")
        if int(parts[2]) > LINK_TARGET_MAX:
            raise GitError("other", f"the link {name} holds more than {LINK_TARGET_MAX} bytes")
    data = _batch(root, ["--batch"], [oid for _, oid in found],
                  _left(deadline, timeout, "cat-file"))
    pos, out = 0, {}
    for name, oid in found:
        end = data.find(b"\n", pos)
        header = data[pos:end].decode("ascii", "replace").split(" ")
        if end < 0 or len(header) != 3 or header[1] != "blob" or not header[2].isdigit():
            raise GitError("other", f"git cat-file gave no blob for the link {name}")
        size = int(header[2])
        out[name] = data[end + 1:end + 1 + size].decode("utf-8", "replace")
        pos = end + 1 + size + 1
    return out


def is_file(root, commit, path, timeout=30) -> bool:
    """Whether `path` is a file (a blob, a link's included) at `commit`."""
    spec = f"{_commit_arg(commit)}:{check_path(path)}"
    done = _call_path(root, ["cat-file", "-t", "--end-of-options", spec], timeout)
    return done.returncode == 0 and done.stdout.strip() == "blob"


def exists_in(root, commit, path) -> bool:
    """Whether `path` exists (a file or a folder) at `commit`."""
    spec = f"{_commit_arg(commit)}:{check_path(path)}"
    done = _call_path(root, ["cat-file", "-e", "--end-of-options", spec], 30)
    return done.returncode == 0


def size_of(root, commit, path, timeout=30) -> int:
    """How many bytes the file `path` holds at `commit`. GitError when git
    cannot say (nothing there, a time-out): it tells show's None for a file
    over the limit from its None for a git that failed."""
    out = _run_path(root, ["cat-file", "-s", "--end-of-options",
                           f"{_commit_arg(commit)}:{check_path(path)}"], timeout=timeout)
    return int(out.strip())


def show(root, commit, path, limit, timeout=30, deadline=None) -> bytes | None:
    """The bytes of file `path` at `commit`, or None when it is not there,
    is not a file (a folder, a submodule) or is longer than `limit` bytes
    (no more than that is read). `timeout` bounds each of its two git calls,
    and with `deadline` (on _clock) each gets at most what is left of it
    when it starts (_left)."""
    spec = f"{_commit_arg(commit)}:{check_path(path)}"
    done = _call_path(root, ["cat-file", "-t", "--end-of-options", spec],
                      _left(deadline, timeout, "cat-file"))
    if done.returncode != 0 or done.stdout.strip() != "blob":
        return None
    return _bounded(root, ["cat-file", "blob", "--end-of-options", spec], limit,
                    _left(deadline, timeout, "cat-file"))


# ------------------------------------------------------------- writing ----

def _one_line(value, what, limit) -> str:
    """`value` when it is one line of 1 to `limit` characters holding no
    control or format character (Unicode categories Cc and Cf: line breaks,
    ESC, NUL, bidi overrides); else ValueError."""
    if not (isinstance(value, str) and value.strip() and len(value) <= limit
            and not any(unicodedata.category(c) in ("Cc", "Cf") for c in value)):
        raise ValueError(f"{what} must be one line of 1 to {limit} characters, with no "
                         "control or format character")
    return value


def squash(root, base, head, branch, message, author) -> str:
    """Make `branch` in the main repository one commit: `head`'s tree on
    `base`, with `message` and `author` ({"name", "email"}) as author and
    committer, unsigned. Returns the new commit.

    So nothing but the build's tree is kept and pushed: a merge in the
    build's history (of an object it should never have seen) is not
    reachable from the result. Replace refs and grafts are ignored
    (NO_REWRITES), so the tree is exactly `head`'s. The commit is written as
    UTF-8 whatever the operator's i18n.commitEncoding, so it carries no
    encoding header.

    ValueError, before git is called, for a branch that is not factory/, a
    message that is empty, over SQUASH_MESSAGE_MAX characters or holds a
    control or format character (a line break, ESC, a bidi override), an
    author that is not a name and an email of the same kind, and a base or
    head that is not a full commit id; after, for a head whose tree is the
    base's ("no change") and a base that is not an ancestor of head.
    GitError for a branch that any worktree has checked out (found by its
    full name) and for a ref that moved from `head` (update-ref is given the
    old value). That last refusal comes after commit-tree, so it leaves the
    new commit object behind, dangling, for gc to prune; nothing names it."""
    check_factory_branch(branch)
    _one_line(message, "the message", SQUASH_MESSAGE_MAX)
    if not isinstance(author, dict):
        raise ValueError("the author must be {name, email}")
    name = _one_line(author.get("name"), "the author's name", 200)
    email = _one_line(author.get("email"), "the author's email", 200)
    for value in (base, head):
        if not (isinstance(value, str) and _HEX40.fullmatch(value)):
            raise ValueError(f"not a commit: {value!r}")
    if checked_out(root, branch):
        raise GitError("refused", f"{branch} is checked out in a worktree of the main "
                                  "repository")
    trees = [run(root, ["rev-parse", "--verify", "--end-of-options", f"{c}^{{tree}}"]).strip()
             for c in (base, head)]
    if trees[0] == trees[1]:
        raise ValueError("no change")
    if not is_ancestor(root, base, head):
        raise ValueError("the base is not an ancestor of the head")
    who = {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email,
           "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email}
    new = run(root, ["-c", "i18n.commitEncoding=UTF-8", "commit-tree", "--no-gpg-sign",
                     "-p", base, "-F", "-",
                     "--end-of-options", trees[1]], input=message + "\n", env=who).strip()
    if not _HEX40.fullmatch(new):
        raise GitError("other", "git commit-tree gave no commit")
    run(root, ["update-ref", "-m", "factory: squash", "--end-of-options",
               f"refs/heads/{branch}", new, head])
    return new


def replay(repo, commit, env=None, timeout=REPLAY_TIMEOUT):
    """Apply the one commit `commit`, whose objects `repo` already holds, on
    top of what is checked out in `repo` (`git cherry-pick`), as one new
    commit. `repo` must be a copy nothing has run in: git runs its merge
    there. No hook runs (NO_HOOKS), nothing is signed, no editor is asked,
    and the committer is REPLAY_WHO; `env` (a dict) is added to git's
    environment as run() adds it.

    Returns None when the commit applied. When it conflicts, the
    cherry-pick is aborted (the copy is as it was) and the conflicting paths
    are returned as git names them, at most CONFLICT_PATHS_MAX. Any other failure
    is a GitError, after the same abort: a commit the copy does not hold, a
    change the checkout already holds (git calls the pick empty), a
    time-out. ValueError, before git is called, for a `commit` that is not a
    full commit id."""
    if not (isinstance(commit, str) and _HEX40.fullmatch(commit)):
        raise ValueError(f"not a commit: {commit!r}")
    who = dict(env or {}, **REPLAY_WHO)
    quiet = [*NO_HOOKS, *NO_MAINTENANCE, "-c", "core.editor=true", "-c", "commit.gpgSign=false"]
    try:
        done = _call(repo, [*quiet, "cherry-pick", "--no-gpg-sign", commit], timeout, None, who)
    except GitError:
        _call(repo, [*quiet, "cherry-pick", "--abort"], 30, None, who)
        raise
    if done.returncode == 0:
        return None
    said = _said(done.stderr, done.stdout)
    listed = _call(repo, [*quiet, "diff", "--name-only", "--diff-filter=U", "-z"], 30, None, who)
    paths = [p for p in listed.stdout.split("\x00") if p] if listed.returncode == 0 else []
    _call(repo, [*quiet, "cherry-pick", "--abort"], 30, None, who)
    if not paths:
        raise GitError(_kind(said), said)
    return paths[:CONFLICT_PATHS_MAX]


def patch_bytes(root, base, head, limit, timeout=60) -> bytes | None:
    """The change from `base` to `head` as one patch `git apply` takes:
    binary files included, full object ids (so `git apply --3way` can find
    the blobs), no rename detection, no external diff driver, no textconv
    and no colour. The format is pinned by flags, so the operator's config
    cannot change it (diff.noprefix, diff.mnemonicPrefix, diff.relative,
    diff.submodule, diff.context, diff.interHunkContext): the a/ and b/
    prefixes, paths from the top level, a submodule as its commit ids,
    three lines of context around a change and hunks never joined (with
    diff.context = 0 a hunk has no line to be placed by). None when it is
    longer than `limit` bytes. GitError when git cannot read either
    commit."""
    return _bounded(root, ["diff", "--binary", "--full-index", "--no-renames", "--no-ext-diff",
                           "--no-textconv", "--no-color", "--src-prefix=a/", "--dst-prefix=b/",
                           "--no-relative", "--submodule=short", "-U3",
                           "--inter-hunk-context=0", "--end-of-options",
                           _commit_arg(base), _commit_arg(head), "--"], limit, timeout)


def same_change(root, base, head, other_base, other_head) -> bool:
    """Whether two changes are the very same: the same files, each from the
    same content to the same content, with the same modes. So a change put on
    another base equals the one before only when that base changed none of its
    files. By git's object ids, so it holds for a change of any size. GitError
    when git cannot read a commit."""
    def raw(a, b):
        return run(root, ["diff", "--raw", "--no-abbrev", "--no-renames", "--no-ext-diff",
                          "--no-textconv", "--no-color", "--no-relative", "-z",
                          "--end-of-options", _commit_arg(a), _commit_arg(b), "--"])
    return raw(base, head) == raw(other_base, other_head)


def push(root, remote, branch, lease=None, timeout=PUSH_TIMEOUT, commit=None) -> None:
    """Push local `branch` (a factory/ branch, else ValueError before git is
    called) to the same name on `remote`. With `lease` (a commit) the remote
    branch is replaced only while it is still at that commit; with `lease`
    "" (NO_BRANCH) it is created only while the remote has no branch of that
    name. With `commit` (a full commit id) that commit is pushed to the
    branch's name, whatever the local branch holds now."""
    check_factory_branch(branch)
    for name, value in (("lease", lease), ("commit", commit)):
        if value is not None and not (isinstance(value, str) and _HEX40.fullmatch(value)) \
                and not (name == "lease" and value == NO_BRANCH):
            raise ValueError(f"a {name} must be a commit: {value!r}")
    _commit_arg(remote)
    _guard_remote(root, remote, push=True)
    ref = f"refs/heads/{branch}"
    args = ["push", "--no-follow-tags", "--recurse-submodules=no"]
    if lease is not None:
        args.append(f"--force-with-lease={ref}:{lease}")
    run(root, args + ["--end-of-options", remote, f"{commit or ref}:{ref}"], timeout=timeout)


NO_BRANCH = ""                  # push's lease that expects the remote to have no such branch


def remote_branch(root, remote, branch, timeout=FETCH_TIMEOUT) -> str | None:
    """The commit `remote` has at refs/heads/<branch> (a factory/ branch,
    else ValueError before git is called), asked with git ls-remote; None
    when it has no such branch. Writes nothing. A credential failure is
    GitError("auth", ...), every other failure GitError("network", ...), as
    for fetch_base. Takes no lock: the caller holds none."""
    check_factory_branch(branch)
    return _ls_remote_head(root, remote, branch, timeout)


def remote_tip(root, remote, branch, timeout=FETCH_TIMEOUT) -> str | None:
    """The commit `remote` has at refs/heads/<branch> for the base branch
    (git.branch, any name a revision may be), asked with git ls-remote; None
    when it has no such branch. The merge step's gate reads the base's tip
    here: GitHub's baseRefOid stays where the pull request's head was last
    pushed, so it does not tell that the base moved (hand trial,
    2026-12-22). Failures as for remote_branch. Writes nothing, takes no
    lock: the caller holds none."""
    _commit_arg(branch)
    return _ls_remote_head(root, remote, branch, timeout)


def _ls_remote_head(root, remote, branch, timeout) -> str | None:
    _commit_arg(remote)
    _guard_remote(root, remote)
    ref = f"refs/heads/{branch}"
    try:
        out = run(root, ["ls-remote", "--end-of-options", remote, ref], timeout=timeout)
    except GitError as e:
        raise GitError("auth" if e.kind == "auth" else "network", e.text) from None
    for line in out.splitlines():
        oid, _, name = line.partition("\t")
        if name.strip() == ref and _HEXOID.fullmatch(oid.strip()):
            return oid.strip()
    return None


def delete_branch(root, branch) -> bool:
    """Delete local `branch` (a factory/ branch, else ValueError). False when
    it does not exist, when any worktree has it checked out, or when git
    cannot tell."""
    check_factory_branch(branch)
    if head_of(root, f"refs/heads/{branch}") is None:
        return False
    try:
        if checked_out(root, branch):
            return False
        run(root, ["branch", "-D", "--end-of-options", branch])
    except GitError:
        return False                         # checked out in another worktree, say
    return True


def unpushed_outside(root, remote, branch, folder, timeout=5) -> int | None:
    """How many commits of local `branch` the remote-tracking ref lacks that
    touch a path outside `folder` (relative to `root`). None when that
    cannot be told, or not within `timeout` seconds: one deadline for all
    three git calls, each given what is left of it. Never fetches."""
    deadline = _clock() + timeout
    try:
        tracking = head_of(root, f"refs/remotes/{remote}/{branch}",
                           timeout=_left(deadline, timeout, "rev-parse"))
        local = head_of(root, f"refs/heads/{branch}",
                        timeout=_left(deadline, timeout, "rev-parse"))
        if tracking is None or local is None:
            return None
        folder = str(folder).strip("/")
        if folder in ("", "."):
            return 0                         # every path is in the backlog's folder
        out = run(root, ["rev-list", "--count", "--end-of-options", f"{tracking}..{local}",
                         "--", ":(top)", f":(top,exclude,literal){folder}"],
                  timeout=_left(deadline, timeout, "rev-list"))
        return int(out.strip())
    except (GitError, ValueError):
        return None


def repo_slug(url) -> str | None:
    """"owner/name" of a GitHub address, else None."""
    if not isinstance(url, str):
        return None
    for pattern in _SLUG:
        m = pattern.fullmatch(url.strip())
        if m and m.group(2) and not {m.group(1), m.group(2)} & {".", ".."}:
            return f"{m.group(1)}/{m.group(2)}"
    return None


def remote_slug(root, remote) -> str | None:
    """repo_slug of `remote`'s address."""
    urls = _remote_urls(root, remote)
    return repo_slug(urls[0]) if urls else None


def _git_paths(root, names) -> list:
    """Where each of `names` lives in `root`'s git folder (`git rev-parse
    --git-path`, so a worktree or a .git file is handled), as paths."""
    args = ["rev-parse"]
    for name in names:
        args += ["--git-path", name]
    out = run(root, args, timeout=10).splitlines()
    if len(out) != len(names):
        raise GitError("other", "git rev-parse --git-path gave an unexpected answer")
    return [os.path.join(str(root), rel) for rel in out]


def _in_progress(root):
    """Why `root` is busy, as a reason, or None: the first of IN_PROGRESS
    found ("<what> is in progress here"), else a prepared commit message
    (MESSAGE_FILES), named by its file, since an abandoned `-n` can leave
    one behind. Raises GitError when git cannot tell."""
    names = [name for name, _what in IN_PROGRESS] + list(MESSAGE_FILES)
    found = _git_paths(root, names)
    for (_name, what), path in zip(IN_PROGRESS, found):
        if os.path.lexists(path):
            return f"{what} is in progress here"
    for name, path in zip(MESSAGE_FILES, found[len(IN_PROGRESS):]):
        if os.path.lexists(path):
            shown = Path(os.path.relpath(path, str(root))).as_posix()
            return (f"a commit message is waiting in {shown} (an uncommitted squash merge, "
                    "cherry-pick -n or revert -n): commit, or remove that file")
    return None


def _lock_exists(root) -> bool | None:
    try:
        return os.path.lexists(_git_paths(root, ["index.lock"])[0])
    except GitError:
        return None


def _own_merge(root, flags, tracking, tip, timeout):
    """One `git merge` of `tracking` (whose commit is `tip`) by this call,
    started with no merge in progress. Returns (None, False) when it went
    through, else (reason, stopped): `stopped` when git did more than refuse
    (a time-out, or a merge this call started and then aborted), so no
    second merge may follow. Aborts only this call's own merge: MERGE_HEAD
    absent before (checked by the caller) and naming `tip` now. Never
    deletes a lock file; one left behind is named in the reason. Never
    raises GitError."""
    try:
        run(root, [*NO_MAINTENANCE, "merge", *flags, "--no-autostash", "--no-stat",
                   "--end-of-options", tracking], timeout=timeout)
        return None, False
    except GitError as e:
        failure = e
    reasons, stopped = [], failure.kind == "timeout"
    if head_of(root, "MERGE_HEAD") == tip:
        stopped = True
        try:
            conflicted = run(root, ["diff", "--name-only", "--diff-filter=U"],
                             check=False).strip()
        except GitError:
            conflicted = ""
        try:
            run(root, ["merge", "--abort"], timeout=60)
            reasons.append(CONFLICT_REASON if conflicted
                           else f"git stopped the merge: {failure.text}")
        except GitError as e:
            reasons.append(f"git stopped the merge and could not undo it ({e.text}): "
                           "finish or abort it by hand")
    else:
        reasons.append(failure.text)
    if failure.kind == "timeout":
        reasons.append("the working tree may be partly updated")
    if stopped and _lock_exists(root):
        reasons.append("index.lock was left behind and was not removed")
    return "; ".join(reasons), stopped


def sync_main(root, remote, branch, mode) -> dict:
    """Bring local `branch` up to its remote-tracking ref, when `branch` is
    checked out: a fast-forward, or with mode `merge` a merge when the two
    have diverged. Returns {"result", "by", "reason"} (SYNC_RESULTS); the
    reason is one clean line. A `branch` the remote-tracking ref has no
    commit beyond is `level`, whatever is in progress and even with HEAD
    detached: nothing would be brought.

    Nothing is tried while a merge, a cherry-pick, a revert, a rebase, an am
    or a bisect is in progress (IN_PROGRESS), while a prepared commit
    message waits (MESSAGE_FILES), or while index.lock exists: that is the
    operator's work, and the result is `behind`. When git refuses, nothing
    changed. A merge this call started that stops (on a conflict) is
    aborted; nothing else is ever aborted. A git failure is never raised:
    it is `behind`, with git's words. Never fetches, rebases, stashes or
    pushes.

    Known limit: if the operator's own merge of the same commit (a `git
    pull`) starts between the check above and this call's merge and stops on
    a conflict, this call's refused merge finds MERGE_HEAD naming its own
    commit and aborts the operator's merge. The window is the few
    milliseconds between two git calls."""
    result = _sync(root, remote, branch, mode)
    if result["reason"] is not None:
        result["reason"] = clean(result["reason"])
    return result


def _sync(root, remote, branch, mode) -> dict:
    if mode == "off":
        return {"result": "off", "by": None, "reason": None}
    current = current_branch(root)
    if current is not None and current != branch:
        return {"result": "elsewhere", "by": None, "reason": f"{current} is checked out"}
    tracking = f"refs/remotes/{remote}/{branch}"
    tip = head_of(root, tracking)
    try:
        by = commit_count(root, f"refs/heads/{branch}", tracking) if tip else None
    except GitError:
        by = None
    if by == 0:                              # nothing to bring: whatever is in progress,
        return {"result": "level", "by": 0, "reason": None}   # or a detached HEAD
    try:
        busy = _in_progress(root)            # a rebase detaches HEAD: asked first
    except GitError as e:
        return {"result": "behind", "by": by,
                "reason": f"git could not tell whether a merge is in progress: {e.text}"}
    if busy:
        return {"result": "behind", "by": by, "reason": busy}
    if current is None:
        return {"result": "elsewhere", "by": None, "reason": "HEAD is detached"}
    if tip is None:
        return {"result": "behind", "by": None,
                "reason": f"{remote}/{branch} is not known here"}
    if by is None:
        return {"result": "behind", "by": None, "reason": "git could not count the commits"}
    lock = _lock_exists(root)
    if lock is None:
        return {"result": "behind", "by": by,
                "reason": "git could not tell where index.lock would be"}
    if lock:
        return {"result": "behind", "by": by,
                "reason": "another git process is running here (index.lock exists)"}
    reason, stopped = _own_merge(root, ["--ff-only"], tracking, tip, 60)
    if reason is None:
        return {"result": "fast-forward", "by": by, "reason": None}
    if stopped or mode != "merge":
        return {"result": "behind", "by": by, "reason": reason}
    reason, _stopped = _own_merge(root, ["--no-edit"], tracking, tip, 120)
    if reason is None:
        return {"result": "merged", "by": by, "reason": None}
    return {"result": "behind", "by": by, "reason": reason}


# ------------------------------------------------------------------ gh ----

def gh(args, timeout=30, input=None) -> str:
    """gh's stdout for `args`, run in /. Raises GhError: missing, auth,
    network, timeout or other.

    gh runs in a process group of its own, so a signal to the launcher's
    group does not reach it: `timeout` is what bounds it, and on that
    time-out, or any exception here, its whole group is ended."""
    binary = os.environ.get(GH_ENV)
    if not binary:
        if os.environ.get(store.NO_REAL_RUNS_ENV):
            raise RuntimeError(f"refusing to run the real gh: {store.NO_REAL_RUNS_ENV} is set "
                               f"and {GH_ENV} is not")
        binary = shutil.which("gh")
        if binary is None:
            raise GhError("missing", "gh is not installed (not on the PATH)")
    env = _env({"GH_PROMPT_DISABLED": "1", "NO_COLOR": "1"})
    try:
        # In the root of a disk: gh must not run git in the operator's checkout.
        done = _run_group([binary, *args], timeout, env, input,
                          cwd=os.path.abspath(os.sep))
    except subprocess.TimeoutExpired:
        raise GhError("timeout", f"gh took longer than {timeout:g} seconds") from None
    except OSError as e:
        raise GhError("missing", f"gh could not be started: {e}") from None
    if done.returncode != 0:
        text = _said(done.stderr, done.stdout)
        if _AUTH.search(done.stderr or "") or _AUTH.search(text):
            kind = "auth"
        elif _NETWORK.search(text):
            kind = "network"
        else:
            kind = "other"
        raise GhError(kind, text)
    return done.stdout
