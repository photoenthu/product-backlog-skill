# skills/new-product-backlog/scripts/gitsync.py
"""The editor commits its own work. Pure stdlib; used only by the server.

Without this, every edit made in the editor sits uncommitted in the working
tree until some later, unrelated coding session sweeps it into one of its own
commits. `Committer` records one summary line per write, waits for a quiet
period, then makes ONE commit of the files the editor owns.

THE RULE THIS MODULE EXISTS TO KEEP: commit by explicit path, only ever.
Never `git add -A`, `git add .` or `git commit -a`. The operator works on the
same branch as coding sessions; a path-limited commit leaves their staged,
unstaged and untracked files exactly as they were. It also never pushes and
never skips hooks.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path

import compat

PREFIX = "chore(backlog): "
MAX_LOCK_RETRIES = 3
_GIT_TIMEOUT = 300   # seconds; a project's commit hooks may be slow

# Files/dirs inside the git dir that mean "an operation is half-way through".
_IN_PROGRESS = (
    ("MERGE_HEAD", "a merge is in progress"),
    ("CHERRY_PICK_HEAD", "a cherry-pick is in progress"),
    ("REVERT_HEAD", "a revert is in progress"),
    ("BISECT_LOG", "a bisect is in progress"),
    ("rebase-merge", "a rebase is in progress"),
    ("rebase-apply", "a rebase is in progress"),
)


FACTORY_LINE = "factory: "    # how every line the factory's launcher commits begins


def build_message(lines) -> tuple:
    """(subject, body) for one batched commit. Identical lines collapse.
    Several lines that all begin with FACTORY_LINE are the launcher's, not
    the editor's: "factory: N changes" (the hand trial saw "3 edits in the
    editor" over three of them)."""
    unique = list(dict.fromkeys(lines))
    if len(unique) == 1:
        return PREFIX + unique[0], ""
    if all(line.startswith(FACTORY_LINE) for line in unique):
        return f"{PREFIX}{FACTORY_LINE}{len(unique)} changes", "\n".join(unique)
    return f"{PREFIX}{len(unique)} edits in the editor", "\n".join(unique)


def _first_line(text: str) -> str:
    for line in (text or "").splitlines():
        if line.strip():
            return line.strip()
    return "git failed"


class Committer:
    """Batched, path-limited commits of the editor's own files.

    `lock` is the server's write lock: the server holds it for every mutation,
    and `flush()` takes it too, so a commit never captures a multi-file write
    half-way through. Never call `flush()` while holding `lock`.

    States: clean (nothing recorded), pending (lines recorded, commit due),
    held (a commit was attempted and could not be made; `reason` says why),
    off (disabled, or the backlog is not in a git work tree).
    """

    def __init__(self, workdir, owned_paths, delay: float = 15.0, enabled: bool = True,
                 retry_delay: float = 5.0, hold_delay: float = 60.0):
        self.lock = threading.Lock()
        self._mutex = threading.RLock()
        self._delay = delay
        self._retry_delay = retry_delay
        self._hold_delay = hold_delay
        self._lines: list = []
        self._timer = None
        self._reason = None
        self._commit = None
        self._lock_retries = 0
        self._closed = False
        self._root = None
        self._off_reason = None
        self._owned: list = []
        if not enabled:
            self._off_reason = "auto-commit is turned off"
            return
        root = self._discover(workdir)
        if root is None:
            self._off_reason = self._off_reason or "not a git repository"
            return
        self._root = root
        for p in owned_paths:
            try:
                rel = os.path.relpath(Path(p).resolve(), root)
                self._owned.append(rel.replace("\\", "/") if compat.WINDOWS else rel)
            except (OSError, ValueError):
                pass

    # ---- git plumbing ----

    def _run(self, cwd, *args):
        env = dict(os.environ)
        env["GIT_TERMINAL_PROMPT"] = "0"
        # Read-only commands (status) must not take the index lock: a coding
        # session may be mid-operation in the same repository.
        env["GIT_OPTIONAL_LOCKS"] = "0"
        # --literal-pathspecs: a directory called "a[b]" is a path, not a glob.
        # core.safecrlf: with the line endings git for Windows is set up with, git
        # warns about every file on stderr, ahead of what a hook has to say.
        return subprocess.run(["git", "--literal-pathspecs", "-c", "core.safecrlf=false",
                               "-C", str(cwd), *args],
                              capture_output=True, env=env, timeout=_GIT_TIMEOUT,
                              **compat.TEXT)

    def _git(self, *args):
        return self._run(self._root, *args)

    def _discover(self, workdir):
        try:
            r = self._run(workdir, "rev-parse", "--show-toplevel")
        except FileNotFoundError:
            self._off_reason = "git is not installed"
            return None
        except (OSError, subprocess.SubprocessError):
            return None
        top = r.stdout.strip()
        if r.returncode or not top:
            return None
        # Git may give a folder's short name on Windows (RUNNER~1), and an owned
        # path is resolved: both must be spelled one way to be compared.
        return Path(top).resolve() if compat.WINDOWS else Path(top)

    def _branch(self):
        try:
            r = self._git("symbolic-ref", "-q", "--short", "HEAD")
        except (OSError, subprocess.SubprocessError):
            return None
        return r.stdout.strip() or None if r.returncode == 0 else None

    def _hold_reason(self):
        """Why committing right now would be unsafe, or None."""
        r = self._git("rev-parse", "--absolute-git-dir")
        if r.returncode:
            return _first_line(r.stderr)
        git_dir = Path(r.stdout.strip())
        for name, why in _IN_PROGRESS:
            if (git_dir / name).exists():
                return why
        if self._branch() is None:
            return "HEAD is detached"
        return None

    def _changed(self):
        """Owned paths that differ from HEAD, as (status, path). Git-ignored
        files never appear here, so they are skipped without special-casing."""
        r = self._git("status", "--porcelain", "-z", "--untracked-files=all", "--", *self._owned)
        if r.returncode:
            return None, _first_line(r.stderr)
        out = []
        tokens = r.stdout.split("\0")
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            i += 1
            if len(tok) < 4:
                continue
            xy, path = tok[:2], tok[3:]
            if "R" in xy or "C" in xy:
                i += 1      # a rename/copy is followed by its source path
            out.append((xy, path))
        return out, None

    # ---- the public surface ----

    def note(self, line: str) -> None:
        """Record one summary line for the next commit and (re)start the
        quiet-period timer."""
        if self._root is None:
            return
        with self._mutex:
            self._lines.append(str(line))
            if not self._closed:
                self._arm(self._delay)

    def flush(self) -> dict:
        """Commit now if anything is recorded. Returns status()."""
        if self._root is None:
            return self.status()
        with self.lock:
            with self._mutex:
                self._cancel()
                if self._lines:
                    try:
                        self._commit_now()
                    except (OSError, subprocess.SubprocessError) as e:
                        self._reason = _first_line(str(e))
        return self.status()

    def status(self) -> dict:
        if self._root is None:
            return {"state": "off", "branch": None, "commit": None, "pending": 0,
                    "reason": self._off_reason}
        with self._mutex:
            pending = len(dict.fromkeys(self._lines))
            reason = self._reason if pending else None
            commit = self._commit
        state = "held" if reason else ("pending" if pending else "clean")
        return {"state": state, "branch": self._branch(), "commit": commit,
                "pending": pending, "reason": reason}

    def pending(self):
        """True when an owned path has a change to commit, False when none
        has, None when that cannot be told (not a git work tree, git failed).
        Commits nothing and takes no lock."""
        if self._root is None:
            return None
        if not self._owned:
            return False        # a status with no paths would read the whole tree
        try:
            changed, _err = self._changed()
        except (OSError, subprocess.SubprocessError):
            return None
        return None if changed is None else bool(changed)

    def close(self) -> None:
        """Stop the timer and make a last commit. Called on server shutdown."""
        with self._mutex:
            self._closed = True
            self._cancel()
        self.flush()

    # ---- internals (call with self._mutex held) ----

    def _arm(self, seconds: float) -> None:
        self._cancel()
        self._timer = threading.Timer(seconds, self._fire)
        self._timer.daemon = True
        self._timer.start()

    def _cancel(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def _fire(self) -> None:
        try:
            self.flush()
        except Exception as e:   # a timer thread must never die noisily
            print(f"[gitsync] commit failed: {e}", file=sys.stderr)

    def _commit_now(self) -> None:
        hold = self._hold_reason()
        if hold:
            self._reason = hold
            if not self._closed:
                self._arm(self._hold_delay)   # cheap recheck; runs no hooks
            return

        changed, err = self._changed()
        if changed is None:
            self._reason = err
            return
        if not changed:
            # The writes netted out to nothing, or someone else committed them.
            self._lines.clear()
            self._reason = None
            return

        untracked = [path for xy, path in changed if xy == "??"]
        if untracked:
            r = self._git("add", "--", *untracked)
            if r.returncode:
                return self._failed(r)

        subject, body = build_message(self._lines)
        args = ["commit", "-m", subject]
        if body:
            args += ["-m", body]
        r = self._git(*args, "--", *[path for _, path in changed])
        if r.returncode:
            return self._failed(r)

        self._lines.clear()
        self._reason = None
        self._lock_retries = 0
        head = self._git("rev-parse", "--short", "HEAD")
        self._commit = head.stdout.strip() or None

    def _failed(self, result) -> None:
        text = result.stderr or result.stdout
        if "index.lock" in text:
            # Another git process is mid-operation. Worth a few quick retries.
            self._reason = "another git process is running"
            self._lock_retries += 1
            if self._lock_retries <= MAX_LOCK_RETRIES and not self._closed:
                self._arm(self._retry_delay)
            return
        # A rejecting hook, a missing identity, ... Not retried on a timer, so
        # a slow hook is not re-run in a loop. The next write, "Commit now" or
        # shutdown tries again.
        self._reason = _first_line(text)
