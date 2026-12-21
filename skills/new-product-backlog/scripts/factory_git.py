# skills/new-product-backlog/scripts/factory_git.py
"""Every write-side git call and every gh call of the execution stages. Pure
stdlib, plus factory_store.

git is always started with an argument list and a time limit, never through
a shell, with the launcher's environment plus GIT_TERMINAL_PROMPT=0 and
GIT_OPTIONAL_LOCKS=0. A ref or a path that came from data goes after
--end-of-options or after --. A path is checked before git sees it
(check_path). Nothing here rebases, stashes, or pushes anything but a
factory/ branch.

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
<rev>:<path>` reads the argument as a path ("Not a valid object name
<cwd>/<rev>"), so cat-file gets no --end-of-options; its argument cannot
start with "-" (the commit is checked). A fast-forward goes through with an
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

import factory_store as store

GH_ENV = "BACKLOG_FACTORY_GH_BINARY"
KINDS = ("timeout", "network", "refused", "missing", "other")
GH_KINDS = KINDS + ("auth",)
TEXT_MAX = 300
FETCH_TIMEOUT = 120
PUSH_TIMEOUT = 120
CHANGED_LINES_MAX = 2000
FACTORY_PREFIX = "factory/"
SYNC_RESULTS = ("off", "elsewhere", "level", "fast-forward", "merged", "behind")
CONFLICT_REASON = "the merge would conflict"
_HEX40 = re.compile(r"[0-9a-f]{40}")
_BRANCH = re.compile(r"[A-Za-z0-9._/-]{1,120}")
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
ELLIPSIS = "…"
_SLUG_PART = r"[A-Za-z0-9_.-]+"
_SLUG = (
    re.compile(rf"https://github\.com/({_SLUG_PART})/({_SLUG_PART}?)(?:\.git)?/?"),
    re.compile(rf"git@github\.com:({_SLUG_PART})/({_SLUG_PART}?)(?:\.git)?/?"),
    re.compile(rf"ssh://git@github\.com/({_SLUG_PART})/({_SLUG_PART}?)(?:\.git)?/?"),
)


def _short(match) -> str:
    parts = match.group(0).strip("/").split("/")
    if len(parts) == 2 and parts[0] in _HOMES:
        return ELLIPSIS                       # a home folder alone: no account name
    return ELLIPSIS + "/" + parts[-1]


def clean(text, limit: int = TEXT_MAX) -> str:
    """`text` as one plain line of at most `limit` characters, with every
    real absolute path cut to an ellipsis and its last segment."""
    line = store.one_line(text if isinstance(text, str) else str(text), 100_000)
    return _PATH.sub(_short, line)[:limit]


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
    """gh failed: the kinds of GitError and `auth` (gh is not logged in)."""
    kinds = GH_KINDS


def _env(extra: dict) -> dict:
    env = dict(os.environ)
    env.update(extra)
    return env


def _said(err: str, out: str = "") -> str:
    """What git said, for an error: its fatal: and error: lines, else its
    first line."""
    lines = [ln.strip() for ln in (err or "").splitlines() if ln.strip()]
    marked = [ln for ln in lines if ln.startswith(("fatal:", "error:", "!", "remote:"))]
    if marked:
        return " ".join(marked)
    if lines:
        return lines[0]
    return (out or "").strip().splitlines()[0] if (out or "").strip() else "git failed"


def _kind(text: str) -> str:
    if _NETWORK.search(text):
        return "network"
    if _REFUSED.search(text):
        return "refused"
    return "other"


def _git_env() -> dict:
    return _env({"GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"})


def _call(root, args, timeout, input=None) -> subprocess.CompletedProcess:
    """git in `root`, to its end. Raises GitError only for a time-out or a
    git that cannot be started."""
    argv = ["git", "-C", str(root), *args]
    what = f"git {args[0] if args else ''}".strip()
    try:
        return subprocess.run(argv, capture_output=True, text=True, errors="replace",
                              timeout=timeout, env=_git_env(), input=input,
                              stdin=None if input is not None else subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise GitError("timeout", f"{what} took longer than {timeout:g} seconds") from None
    except OSError as e:
        raise GitError("missing", f"git could not be started: {e}") from None


def run(root, args, timeout=30, check=True, input=None) -> str:
    """git's stdout for `args` in `root`. With `check`, an exit code other
    than 0 raises GitError (kind network, refused or other, by what git
    said). Raises only GitError."""
    done = _call(root, list(args), timeout, input)
    if check and done.returncode != 0:
        text = _said(done.stderr, done.stdout)
        raise GitError(_kind(text), text)
    return done.stdout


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
    """The checked-out branch's short name, or None (a detached HEAD, or git
    could not tell)."""
    try:
        done = _call(root, ["symbolic-ref", "--quiet", "--short", "HEAD"], 30)
    except GitError:
        return None
    name = done.stdout.strip()
    return name if done.returncode == 0 and name else None


def head_of(root, ref) -> str | None:
    """The commit `ref` names, or None."""
    if not (isinstance(ref, str) and ref):
        return None
    try:
        done = _call(root, ["rev-parse", "--verify", "--quiet", "--end-of-options",
                            ref + "^{commit}"], 30)
    except GitError:
        return None
    out = done.stdout.strip()
    return out if done.returncode == 0 and _HEX40.fullmatch(out) else None


def is_ancestor(root, a, b) -> bool:
    """Whether commit `a` is an ancestor of (or is) `b`."""
    done = _call(root, ["merge-base", "--is-ancestor", "--end-of-options",
                        _commit_arg(a), _commit_arg(b)], 30)
    if done.returncode in (0, 1):
        return done.returncode == 0
    text = _said(done.stderr)
    raise GitError(_kind(text), text)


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
    return its commit. Any failure is GitError("network", ...)."""
    _guard_remote(root, remote)
    _commit_arg(remote)
    _commit_arg(branch)
    tracking = f"refs/remotes/{remote}/{branch}"
    try:
        run(root, ["fetch", "--no-tags", "--no-recurse-submodules", "--end-of-options",
                   remote, f"+refs/heads/{branch}:{tracking}"], timeout=timeout)
    except GitError as e:
        raise GitError("network", e.text) from None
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
    before `take` stopped it raises GitError. Returns `take`'s result."""
    argv = ["git", "-C", str(root), *args]
    with tempfile.TemporaryFile() as err:
        try:
            proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=err,
                                    stdin=subprocess.DEVNULL, env=_git_env())
        except OSError as e:
            raise GitError("missing", f"git could not be started: {e}") from None
        fired = []

        def expire():
            fired.append(True)
            proc.kill()

        timer = threading.Timer(timeout, expire)
        timer.start()
        try:
            result, early = take(proc.stdout)
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()
            proc.stdout.close()
            proc.wait()
        if fired and not early:
            raise GitError("timeout", f"git {args[0]} took longer than {timeout:g} seconds")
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


def diff_text(root, base, head, limit) -> str | None:
    """The diff from `base` to `head`, or None when it is longer than
    `limit` bytes (no more than that is read)."""
    data = _bounded(root, ["diff", "--no-ext-diff", "--no-textconv", "--no-color", "-M",
                           "--end-of-options", _commit_arg(base), _commit_arg(head), "--"],
                    limit)
    return None if data is None else data.decode("utf-8", "replace")


def changed_lines(root, base, head, path) -> list:
    """The added and removed lines (with their + or -) of `path`'s diff from
    `base` to `head`, at most CHANGED_LINES_MAX."""
    args = ["--literal-pathspecs", "diff", "--no-ext-diff", "--no-textconv", "--no-color",
            "--end-of-options", _commit_arg(base), _commit_arg(head), "--", check_path(path)]

    def take(stream):
        out, in_hunk = [], False
        for raw in stream:
            line = raw.decode("utf-8", "replace").rstrip("\n").rstrip("\r")
            if line.startswith("@@"):
                in_hunk = True
            elif line.startswith("diff --git"):
                in_hunk = False
            elif in_hunk and line[:1] in ("+", "-"):
                out.append(line)
                if len(out) >= CHANGED_LINES_MAX:
                    return out, True
        return out, False
    return _stream(root, args, 30, take)


def exists_in(root, commit, path) -> bool:
    """Whether `path` exists (a file or a folder) at `commit`."""
    spec = f"{_commit_arg(commit)}:{check_path(path)}"
    done = _call(root, ["cat-file", "-e", spec], 30)
    return done.returncode == 0


def show(root, commit, path, limit) -> bytes | None:
    """The bytes of file `path` at `commit`, or None when it is not there or
    is longer than `limit` bytes (no more than that is read)."""
    if not exists_in(root, commit, path):
        return None
    return _bounded(root, ["cat-file", "blob", f"{commit}:{path}"], limit)


# ------------------------------------------------------------- writing ----

def push(root, remote, branch, lease=None, timeout=PUSH_TIMEOUT) -> None:
    """Push local `branch` (a factory/ branch, else ValueError before git is
    called) to the same name on `remote`. With `lease` (a commit) the remote
    branch is replaced only while it is still at that commit."""
    check_factory_branch(branch)
    if lease is not None and not (isinstance(lease, str) and _HEX40.fullmatch(lease)):
        raise ValueError(f"a lease must be a commit: {lease!r}")
    _commit_arg(remote)
    _guard_remote(root, remote, push=True)
    ref = f"refs/heads/{branch}"
    args = ["push", "--no-follow-tags", "--recurse-submodules=no"]
    if lease is not None:
        args.append(f"--force-with-lease={ref}:{lease}")
    run(root, args + ["--end-of-options", remote, f"{ref}:{ref}"], timeout=timeout)


def delete_branch(root, branch) -> bool:
    """Delete local `branch` (a factory/ branch, else ValueError). False when
    it does not exist or is checked out."""
    check_factory_branch(branch)
    if current_branch(root) == branch or head_of(root, f"refs/heads/{branch}") is None:
        return False
    try:
        run(root, ["branch", "-D", "--end-of-options", branch])
    except GitError:
        return False                         # checked out in another worktree, say
    return True


def unpushed_outside(root, remote, branch, folder, timeout=5) -> int | None:
    """How many commits of local `branch` the remote-tracking ref lacks that
    touch a path outside `folder` (relative to `root`). None when that
    cannot be told. Never fetches."""
    tracking = head_of(root, f"refs/remotes/{remote}/{branch}")
    local = head_of(root, f"refs/heads/{branch}")
    if tracking is None or local is None:
        return None
    folder = str(folder).strip("/")
    if folder in ("", "."):
        return 0                             # every path is in the backlog's folder
    try:
        out = run(root, ["rev-list", "--count", "--end-of-options", f"{tracking}..{local}",
                         "--", ":(top)", f":(top,exclude,literal){folder}"], timeout=timeout)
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


def _merge_head(root) -> bool:
    return head_of(root, "MERGE_HEAD") is not None


def sync_main(root, remote, branch, mode) -> dict:
    """Bring local `branch` up to its remote-tracking ref, when `branch` is
    checked out: a fast-forward, or with mode `merge` a merge when the two
    have diverged. Returns {"result", "by", "reason"} (SYNC_RESULTS). When
    git refuses, nothing changed; a merge that stops on a conflict is
    aborted. Never fetches, rebases, stashes or pushes."""
    if mode == "off":
        return {"result": "off", "by": None, "reason": None}
    current = current_branch(root)
    if current != branch:
        return {"result": "elsewhere", "by": None,
                "reason": f"{current} is checked out" if current else "HEAD is detached"}
    tracking = f"refs/remotes/{remote}/{branch}"
    if head_of(root, tracking) is None:
        return {"result": "behind", "by": None,
                "reason": f"{remote}/{branch} is not known here"}
    by = commit_count(root, f"refs/heads/{branch}", tracking)
    if by == 0:
        return {"result": "level", "by": 0, "reason": None}
    try:
        run(root, ["merge", "--ff-only", "--no-autostash", "--no-stat", "--end-of-options",
                   tracking], timeout=60)
        return {"result": "fast-forward", "by": by, "reason": None}
    except GitError as e:
        refusal = e.text
        if e.kind == "timeout" or mode != "merge":
            return {"result": "behind", "by": by, "reason": refusal}
    try:
        run(root, ["merge", "--no-edit", "--no-autostash", "--no-stat", "--end-of-options",
                   tracking], timeout=120)
        return {"result": "merged", "by": by, "reason": None}
    except GitError as e:
        refusal = e.text
    if _merge_head(root):
        conflicted = run(root, ["diff", "--name-only", "--diff-filter=U"], check=False).strip()
        run(root, ["merge", "--abort"], timeout=60)
        reason = CONFLICT_REASON if conflicted else f"git stopped the merge: {refusal}"
        return {"result": "behind", "by": by, "reason": reason}
    return {"result": "behind", "by": by, "reason": refusal}


# ------------------------------------------------------------------ gh ----

def gh(args, timeout=30, input=None) -> str:
    """gh's stdout for `args`. Raises GhError: missing, auth, network,
    timeout or other."""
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
        done = subprocess.run([binary, *args], capture_output=True, text=True, errors="replace",
                              timeout=timeout, env=env, input=input, cwd="/",
                              stdin=None if input is not None else subprocess.DEVNULL)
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
