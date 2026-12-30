# skills/new-product-backlog/scripts/factory_workspace.py
"""The work folder of an item: <work root>/<project key>/<BL-NNN>/, with

  build/    one folder per build attempt, <token>/ (a fresh random name),
            holding repo/ (the build's private clone and working folder)
            and home/ (the HOME of the attempt's set-up commands);
  collect/  where validate moves an attempt's folder before it reads the
            copy's history (hold), <16 hex>/, removed after;
  verify/   one folder per verification pass, <token>/ (a fresh random
            name), holding checkout/ (a checkout made by code) and home/
            (the pass's HOME); the review's checkout is made the same way
            (a pass whose home and TMPDIR nothing uses);
  meta.json {"item", "branch", "base", "madeAt", "token"}, written by make
            ("token" names the attempt's folder under build/);

and, outside it, the commands' TMPDIR: <tmp root>/<12 hex>.<token>/t for
each build attempt and each verification pass (nested, so its parent is
not a write folder; store.tmp_root, /private/tmp/pbf-<uid>, and
store.item_tmp_dir), short so a unix socket under it fits in 104 bytes.
The tmp root and the item's folders there must be real folders owned by
this user, the root with mode 0700; anything else is a RuntimeError naming
the path (another user could have made it first). remove removes them all
with the work folder. build/, collect/, verify/, each <token>/ and the item
folder itself are never write folders of anything.

Removal renames first. A folder to remove (an attempt's, a pass's, the
item's work folder, a temporary folder) is renamed to <name>.gone-<16 hex>
beside it, in a folder no profile names as a write folder, and only then
deleted. After the rename a process left behind that still writes there is
refused by its own profile, so it cannot keep the delete from finishing. A
renamed copy that still cannot be deleted is reported (a verify-leftover or
workspace-leftover event, or sweep's problems) and tried again by the next
clear_passes, remove or sweep; it never holds the item's name.

A clone holds one commit's history and nothing else of the main
repository: an empty repository (no template, so no hook from the
operator's init.templateDir), into which one ref of the main repository is
fetched by path. The main repository's stashes, unpushed branches and
commits only its reflog knows never reach it, so a build can neither read
them nor make one reachable from the branch the factory pushes. The fetch
goes through upload-pack, so objects are copied, never hard-linked (an
object file shared with the main repository could be damaged from inside
the clone), and there are no alternates and no remote. Every git call that
makes or changes a copy passes factory_git.NO_HOOKS and runs with no
per-user or system git configuration (COPY_GIT_ENV), so no filter (git-lfs
included: a project using it gets pointer files) or driver from the
operator's config can be started by a file the build wrote.

The rule: git never runs in a folder that a command's sandbox can write, or
could ever write. A command can write its folder's .git/config
(core.fsmonitor, core.hooksPath, a filter or a diff driver), its hooks, or
(a build's) its .git/commondir, and the launcher's next git call there
would run them outside any sandbox. A process a command leaves behind (one
that started its own session) is ended afterwards, best effort
(end_left_behind: by the HOME and TMPDIR its environment started with, at
the end of a pass, after a build's set-up and before earlier folders are
removed); one that replaced its own environment when it started a new
program is not found that way, and lives on, inside its sandbox, with
write access only to the folders its profile named, until it exits. So no
folder is ever named by two profiles: every
build attempt and every verification pass gets folders under a fresh token
(new_token), and
  make      fills a new attempt's repo/ from the main repository and runs
            git there only before it returns, before any command can run
            there; what earlier attempts and passes left is removed first;
  new_pass  is the one way to check out built code: it makes three folders
            no profile has ever named (a fresh token), fills checkout/
            from the main repository (never from a build's copy), restores
            files from the base there if asked, all before it returns and
            before any command runs there; what earlier passes left is
            removed first (never following a link, clearing file flags), and
            what cannot be removed is reported, never reused;
  hold      moves a used attempt's folder to collect/<16 hex>, a name no
            profile ever named, before anything reads the copy's history;
  collect   is the one contact with a used clone, and only with a held one:
            a fetch run from the main repository's side (see its
            docstring), after which every question about the commits is
            answered in the main repository;
  setup, remove, sweep run no git at all.

Every function that touches a folder refuses (RuntimeError) in a test
process that named no work root or no tmp root (store.work_escaped,
store.tmp_escaped), so a test can never reach the real folders.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import time
from pathlib import Path

import compat
import core
import factory_events as events
import factory_exec as fexec
import factory_git as fgit
import factory_store as store

CLAIMING_STAGES = ("build", "verify", "review", "merge")
SLUG_MAX = 40
EXCLUDE_LINE = ".factory/"
CLONE_TIMEOUT = 600
CHECKOUT_TIMEOUT = 300
COLLECT_TIMEOUT = 300
# The serving side of collect's fetch, run by git through the shell with the
# path quoted after it (measured with a space in the path).
UPLOAD_PACK = "git-upload-pack --strict"
SETUP_HEARTBEAT_SECONDS = 5.0
TOKEN_BYTES = 6                 # 12 hex characters: an attempt's or a pass's folders' name
PASS_TMP = "t"                  # their TMPDIR: <tmp root>/<12 hex>.<token>/t
CLAUDE_TMP = "cctmp"            # a build attempt's CLAUDE_CODE_TMPDIR: <attempt>/cctmp
GONE = ".gone-"                 # <name>.gone-<16 hex>: a folder set aside to be removed
GONE_BYTES = 8
# The environment of every git call that makes or changes a copy: no
# per-user or system configuration, so a filter (git-lfs), a diff driver or
# anything else named in the operator's config cannot be started by what a
# build wrote (.gitattributes, .lfsconfig). The copy's own config is git's
# defaults, made by init.
COPY_GIT_ENV = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
# What a copy's own configuration says on Windows: files as the repository
# holds them, whatever the computer's git does with line endings (the
# launcher's git reads no such setting in a copy, a build's own git would),
# and paths of more than 260 characters.
WINDOWS_COPY = (("core.autocrlf", "false"), ("core.longpaths", "true"))
CHFLAGS = "/usr/bin/chflags"
CHFLAGS_TIMEOUT = 120
_SLUG_RUN = re.compile(r"[^a-z0-9]+")
_HEX40 = re.compile(r"[0-9a-f]{40}")
_TOKEN = re.compile(r"[0-9a-f]{%d}" % (2 * TOKEN_BYTES))


# --------------------------------------------------------------- names ----

def slug(name) -> str:
    """`name` in lower case, each run of other characters one "-", at most
    SLUG_MAX characters, "item" when nothing is left."""
    text = _SLUG_RUN.sub("-", str(name or "").lower()).strip("-")
    return text[:SLUG_MAX].rstrip("-") or "item"


def branch_name(item) -> str:
    """The item's branch: the one recorded on the row (pr.branch, then
    build.branch), else factory/<id>-<slug of its name>."""
    factory = item.get("factory") or {}
    for key in ("pr", "build"):
        record = factory.get(key)
        if isinstance(record, dict) and isinstance(record.get("branch"), str) \
                and record["branch"]:
            return record["branch"]
    return f"factory/{item['id']}-{slug(item.get('name'))}"


def claims(item) -> bool:
    """Whether the item's stage is one that keeps a work folder."""
    factory = item.get("factory")
    return isinstance(factory, dict) and factory.get("stage") in CLAIMING_STAGES


def under_claude(path) -> bool:
    """Whether any part of `path`'s real path is a .claude folder (a work
    folder there cannot be used: Claude Code guards it)."""
    return ".claude" in Path(os.path.realpath(os.fspath(path))).parts


# --------------------------------------------------------------- paths ----

def _escaped() -> bool:
    return store.work_escaped() or store.tmp_escaped()


def _project_dir(backlog_path) -> Path:
    if _escaped():
        raise RuntimeError(f"refusing to use the real work folders: {store.NO_REAL_RUNS_ENV} "
                           f"is set and {store.WORK_ENV} or {store.TMP_ENV} is not")
    return store.work_dir() / store.project_key(backlog_path)


def paths(backlog_path, item_id) -> dict:
    """{"dir", "build", "collect", "verify", "meta"} of the item's work
    folder. A build attempt's own folders are attempt_paths'."""
    _project_dir(backlog_path)
    d = store.item_work_dir(backlog_path, item_id)
    return {"dir": d, "build": d / "build", "collect": d / "collect", "verify": d / "verify",
            "meta": d / "meta.json"}


def new_token() -> str:
    """A fresh random name for a build attempt's or a verification pass's
    folders (TOKEN_BYTES of randomness, in hex)."""
    return secrets.token_hex(TOKEN_BYTES)


def check_token(token) -> str:
    """`token` when it is one new_token could have made, else ValueError."""
    if not (isinstance(token, str) and _TOKEN.fullmatch(token)):
        raise ValueError("not a work folder token")
    return token


def _token_tmp(backlog_path, item_id, token) -> Path:
    """<tmp root>/<12 hex>.<token>/t: the TMPDIR of the attempt or pass
    `token`, nested so its parent is not a write folder."""
    mine = store.item_tmp_dir(backlog_path, item_id)
    return mine.with_name(f"{mine.name}.{token}") / PASS_TMP


def attempt_paths(backlog_path, item_id, token) -> dict:
    """{"token", "dir", "repo", "home", "cctmp", "tmp"} of the build attempt
    `token`: <item>/build/<token>/ with repo/, home/ and cctmp/ in it (cctmp
    is the run's CLAUDE_CODE_TMPDIR: Claude Code's own per-session folder,
    kept out of the folder every other session of the account shares), and
    its TMPDIR (_token_tmp). Paths only: make makes them. ValueError for a
    token that is not one."""
    check_token(token)
    folder = paths(backlog_path, item_id)["build"] / token
    return {"token": token, "dir": folder, "repo": folder / "repo", "home": folder / "home",
            "cctmp": folder / CLAUDE_TMP, "tmp": _token_tmp(backlog_path, item_id, token)}


def npm_cache(cctmp, uid=None) -> str:
    """Where npm keeps its cache in a build whose CLAUDE_CODE_TMPDIR is
    `cctmp` (attempt_paths' "cctmp"): <cctmp>/claude-<uid>/npm-cache, `uid`
    os.getuid() when None. A path only: Claude Code makes claude-<uid> when
    the run starts and npm makes the rest, so the cache is the attempt's own
    and goes when its cctmp goes.

    Why this folder and no simpler one (measured on 2026-12-24 with Claude
    Code 2.1.327 and npm 11.11.0, in three real runs):
    - A sandboxed command's TMPDIR is /tmp/claude-<uid>, the folder every
      session of the account shares, whatever CLAUDE_CODE_TMPDIR says. A
      cache there worked and is ruled out: one build could plant a package
      for another build or another session.
    - Claude Code makes <cctmp>/claude-<uid>/ inside the folder the launcher
      names and hands that folder to its commands as their own
      CLAUDE_CODE_TMPDIR.
    - A cache directly in cctmp (<cctmp>/npm-cache) failed: a command can
      create and write it but not list it, and npm then says the cache
      folder contains root-owned files.
    - With the cache here, npm view, install, audit, ci and run all worked,
      the cache held _cacache and _logs, and nothing but the project's own
      files changed in the copy."""
    if compat.WINDOWS:                  # no sandbox there, so nothing of the above holds
        return os.path.join(os.fspath(cctmp), "npm-cache")
    uid = compat.uid() if uid is None else uid
    return os.path.join(os.fspath(cctmp), f"claude-{uid}", "npm-cache")


def pass_paths(backlog_path, item_id, token) -> dict:
    """{"token", "dir", "checkout", "home", "tmp"} of the verification pass
    `token`: <item>/verify/<token>/ with checkout/ and home/ in it, and its
    TMPDIR (_token_tmp). Paths only: new_pass makes them. A stage whose spec
    must name the checkout before it exists (the review) chooses the token
    there and hands it to new_pass. ValueError for a token that is not one."""
    check_token(token)
    folder = paths(backlog_path, item_id)["verify"] / token
    return {"token": token, "dir": folder, "checkout": folder / "checkout",
            "home": folder / "home", "tmp": _token_tmp(backlog_path, item_id, token)}


def _owned_folder(path: Path, mode=None) -> None:
    """RuntimeError unless `path` is a folder (not a link) owned by this
    user, with `mode` when one is given."""
    try:
        st = os.lstat(path)
    except OSError as e:
        raise RuntimeError(f"refusing to use {path}: {e.strerror}") from None
    if not stat.S_ISDIR(st.st_mode) or compat.links(st) or st.st_uid != compat.uid() \
            or (mode is not None and not compat.WINDOWS and stat.S_IMODE(st.st_mode) != mode):
        want = f" with mode {mode:o}" if mode is not None else ""
        raise RuntimeError(f"refusing to use {path}: it must be a folder (not a link) owned "
                           f"by this user{want}")


def _made(folder: Path) -> None:
    """Make `folder` with mode 0700 whatever the umask; one already there
    is left as it is (its caller checks it)."""
    try:
        os.mkdir(folder, 0o700)
    except FileExistsError:
        return
    # Never through a link swapped in after the mkdir (lchmod semantics, which
    # this macOS has: os.chmod is in os.supports_follow_symlinks).
    compat.private(folder)


def _tmp_root(create: bool) -> Path | None:
    """The checked tmp root, made (mode 0700) when `create`; None when it
    does not exist and `create` is false."""
    root = store.tmp_root()
    if create:
        _made(root)
    elif not os.path.lexists(root):
        return None
    _owned_folder(root, 0o700)
    return root


def _unlink_other(path: Path) -> bool:
    """Unlink whatever is at `path` when it is not a folder (a link is
    removed, never followed), its file flags cleared first without following
    a link (a command can leave a flagged file, uchg, where a folder was:
    measured by Task 7's re-review, it stopped every later make). Only for
    an entry of a folder no profile names as a write folder. Whether
    something was removed."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    if stat.S_ISDIR(st.st_mode) and not compat.links(st):
        return False
    if getattr(st, "st_flags", 0):
        os.chflags(path, 0, follow_symlinks=False)
    os.unlink(path)
    return True


def _made_tree(folder: Path) -> None:
    """`folder` and each missing folder above it made with _made (mode 0700
    whatever the umask, so a strict umask cannot leave one this process
    cannot write into)."""
    missing = []
    here = Path(folder)
    while not os.path.lexists(here) and here != here.parent:
        missing.append(here)
        here = here.parent
    for path in reversed(missing):
        _made(path)


def root_problem(backlog_path, root, stage="build") -> str | None:
    """Why the work root or the temporary root cannot be used for this
    project, or None: each must be an absolute path, and the work root must
    not be inside the project's repository `root` (the repository is hidden
    from every command, and a work folder inside it would be hidden too:
    measured by Task 7's re-review, a pass there failed as the build's
    fault). Said without the paths; the exit names `stage`."""
    _project_dir(backlog_path)
    for name, path in (("work root", store.work_dir()), ("temporary root", store.tmp_root())):
        if not os.path.isabs(os.fspath(path)):
            return (f"the factory's {name} is not an absolute path: set it to one, or switch "
                    f"the {stage} stage off")
    work = os.path.realpath(store.work_dir())
    repo = os.path.realpath(os.fspath(root))
    if work == repo or work.startswith(repo.rstrip(os.sep) + os.sep):
        return ("the factory's work root is inside the project's repository, which every "
                f"command is kept out of: move it outside, or switch the {stage} stage off")
    return None


def tmp_root_problem() -> str | None:
    """Why the temporary root that is there cannot be used, as the error a
    pass would meet (_owned_folder: a folder, not a link, this user's, mode
    0700), or None. One that does not exist yet is made at its first use.
    Reads only: factory doctor's sandbox line."""
    try:
        _tmp_root(create=False)
    except RuntimeError as e:
        return str(e)
    return None


def ready_tmp_root(backlog_path) -> Path:
    """The checked tmp root, made (mode 0700) when it is missing.
    RuntimeError for one that is not this user's with mode 0700, OSError
    when it cannot be made."""
    _project_dir(backlog_path)
    return _tmp_root(create=True)


def confine_roots() -> list:
    """The roots no command may read beyond its own write folders: the work
    root and the temporary root (factory_exec.profile's `confine`)."""
    return [store.work_dir(), store.tmp_root()]


def _keep_out(backlog_path) -> list:
    """The main repository's root and the work and temporary roots, as
    written and as real paths: each has rules of its own."""
    root = os.fspath(_root(backlog_path))
    keep = [root, os.path.realpath(root)]
    for folder in confine_roots():
        keep += [os.fspath(folder), os.path.realpath(folder)]
    return keep


def home_rules(backlog_path, cfg, env) -> dict:
    """factory_exec.profile's `home`, `home_open`, `closed` and `caches`
    for a command whose environment is `env`: the account's home folder
    (real_home) closed to reading but for factory_exec.open_list's folders,
    built from env's PATH and workspace.read, keeping out the main
    repository's root and the work and temporary roots (_keep_out); and the
    shared temporary folders (factory_exec.shared_temp) closed but for the
    tool shims' cache (factory_exec.temp_caches). Nothing under the home
    folder is resolved."""
    home = real_home()
    return {"home": home, "home_open": fexec.open_list(home, env.get("PATH", ""),
                                                       cfg["workspace"]["read"],
                                                       keep_out=_keep_out(backlog_path)),
            "closed": fexec.shared_temp(), "caches": fexec.temp_caches()}


def program_problem(backlog_path, cfg, lines, hide=(), path=None) -> str | None:
    """The preflight of a stage's prepare, with the sandbox on: why one of
    `lines` (command lines) would not run its program under the profile
    home_rules builds for the PATH the commands get
    (factory_exec.command_path), found as the sandboxed shell finds it, in
    one line naming the program, the match that fails and the folders to
    add to workspace.read (factory_exec.closed_programs and
    closed_program_text), else None. `hide` adds absolute paths to the
    hidden ones, as setup's does (the main repository). `path` stands for
    the commands' PATH: factory doctor, run from a shell, gives the one the
    launchd job gets. Run by the launcher, outside any sandbox; reads no
    folder under a root."""
    path = fexec.command_path() if path is None else path
    home = real_home()
    try:
        secret = fexec.hidden(home, [*cfg["stages"]["verify"]["hide"], *hide])
    except ValueError:
        return None                     # the profile's own check reports it
    rules = home_rules(backlog_path, cfg, {"PATH": path})
    found = fexec.closed_programs(lines, home=home, path=path, home_open=rules["home_open"],
                                  hide=secret, keep_out=_keep_out(backlog_path),
                                  closed=rules["closed"])
    return fexec.closed_program_text(found) if found else None


# ------------------------------------------------- what commands left ----

LEFT_EVENT = "left-behind-ended"     # {item, stage ("build", "verify" or "sweep"), count, problem?}


def _earlier(backlog_path, item_id) -> tuple:
    """(marks, folders) of every attempt and pass the item's folders still
    name (build/<token>, verify/<token>, and the temporary folders, set
    aside or not): each one's HOME and TMPDIR as its commands' environment
    held them, and its folders, those set aside (<name>.gone-<hex>) by the
    name they have now. Only names are read, in folders no profile writes;
    nothing is resolved."""
    p = paths(backlog_path, item_id)
    named = []                                  # (token, the folder as named now)
    for parent in (p["build"], p["verify"]):
        if os.path.isdir(parent) and not os.path.islink(parent):
            with os.scandir(parent) as found:
                named += [(entry.name.split(GONE)[0], parent / entry.name) for entry in found]
    prefix = store.item_tmp_dir(backlog_path, item_id).name + "."
    named += [(path.name[len(prefix):].split(GONE)[0], path)
              for path in _pass_tmps(backlog_path, item_id)]
    named = [(token, folder) for token, folder in named if _TOKEN.fullmatch(token)]
    marks, folders = [], []
    for token in sorted({token for token, _folder in named}):
        tmp = _token_tmp(backlog_path, item_id, token)
        for parent in (p["build"], p["verify"]):
            marks.append(f"HOME={parent / token / 'home'}")
            folders.append(parent / token)
        marks.append(f"TMPDIR={tmp}")
        folders.append(tmp)
    folders += [folder for _token, folder in sorted(named) if folder not in folders]
    return marks, folders


def end_left_behind(backlog_path, item_id, stage, folders=None) -> int:
    """End what commands left running (factory_exec.end_left_behind), best
    effort, and say so in one left-behind-ended event ({"item", "stage",
    "count", "problem"?}: no command line, no path) when anything was ended
    or the process table could not be read. With `folders` ({"dir", "home",
    "tmp"} of one attempt or pass: make's or new_pass's), the processes
    whose environment holds that HOME or TMPDIR; without, those of every
    attempt and pass the item's folders still name (_earlier: what an
    earlier tick left). Never raises; returns how many were ended."""
    try:
        if folders is not None:
            marks = [f"HOME={folders['home']}", f"TMPDIR={folders['tmp']}"]
            places = [folders["dir"], folders["tmp"]]
        else:
            marks, places = _earlier(backlog_path, item_id)
        done = fexec.end_left_behind(marks, places, confine_roots())
    except (OSError, RuntimeError, ValueError, KeyError) as e:
        done = {"ended": 0, "problem": f"the item's folders could not be read "
                                       f"({type(e).__name__})"}
    if done["ended"] or done["problem"]:
        try:
            events.append(backlog_path, LEFT_EVENT, item=item_id, stage=stage,
                          count=done["ended"], problem=done["problem"])
        except OSError:
            pass
    return done["ended"]


def _set_aside(path: Path) -> Path | None:
    """Rename whatever is at `path` (a folder, a link or a file) to a fresh
    name beside it, <name>.gone-<16 hex>, and return the new path; None when
    nothing is there, and `path` itself when its name already holds GONE.

    Only for an entry of a folder no profile ever names as a write folder
    (verify/, the project's folder, the tmp root), so the entry cannot be
    swapped while this runs, and the new name is one no profile names. Once
    renamed, a process a command left behind that still writes into it is
    refused by its own profile (its subpath no longer matches), so the
    removal that follows cannot lose a race to it. A flag on the top (uchg)
    would stop the rename (on a folder, a file or a link), so it is cleared
    first, without following a link."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None
    if GONE in path.name:
        return path
    if getattr(st, "st_flags", 0):      # a flagged folder, file or link cannot be renamed
        os.chflags(path, 0, follow_symlinks=False)
    new = path.with_name(f"{path.name}{GONE}{secrets.token_hex(GONE_BYTES)}")
    compat.move(path, new)
    return new


def _discard(path: Path, shown: str, problems: list) -> bool:
    """Set `path` aside (_set_aside), then remove it. A failure to remove
    the set-aside copy is appended to `problems` as {"path", "reason"} (the
    path `shown` with the new name, the reason one clean line) and never
    raised: the next clear_passes, remove or sweep retries it. A failure to
    set it aside is raised (OSError). Whether something was there."""
    aside = _set_aside(path)
    if aside is None:
        return False
    try:
        _remove_one(aside)
    except (OSError, RuntimeError) as e:
        problems.append({"path": f"{shown.rsplit('/', 1)[0]}/{aside.name}" if "/" in shown
                         else aside.name, "reason": fgit.clean(e)})
    return True


def _remove_one(path: Path) -> bool:
    """Remove whatever is at `path`, an entry of a checked folder: a link
    or a file is unlinked, never followed; a folder goes by _rmtree. False
    when there was nothing."""
    if not os.path.lexists(path):
        return False
    if _unlink_other(path):
        return True
    _rmtree(path)
    return True


def _pass_tmps(backlog_path, item_id) -> list:
    """The paths of the item's build attempts' and verification passes'
    temporary folders, and of its folders set aside there (<12 hex>.<anything>
    under the checked tmp root), sorted; none when the root does not
    exist."""
    root = _tmp_root(create=False)
    if root is None:
        return []
    prefix = store.item_tmp_dir(backlog_path, item_id).name + "."
    with os.scandir(root) as found:
        names = sorted(entry.name for entry in found if entry.name.startswith(prefix))
    return [root / name for name in names]


def _remove_tmp(backlog_path, item_id, problems) -> bool:
    """Remove the item's attempts' and passes' temporary folders, and the
    <12 hex> folder an earlier version made for every build (or the link or
    file found at their paths), each set aside first (_discard). What cannot
    be removed once set aside goes to `problems`. False when there was
    none."""
    if _tmp_root(create=False) is None:
        return False
    folder = store.item_tmp_dir(backlog_path, item_id)
    removed = False
    for path in _pass_tmps(backlog_path, item_id):
        removed = _discard(path, f"tmp/{path.name}", problems) or removed
    if not os.path.lexists(folder):
        return removed
    if _unlink_other(folder):                # never through a link
        return True
    _owned_folder(folder)
    return _discard(folder, f"tmp/{folder.name}", problems)


def exists(backlog_path, item_id) -> bool:
    return paths(backlog_path, item_id)["dir"].exists()


def read_meta(backlog_path, item_id) -> dict | None:
    """meta.json, or None when it is missing or not a JSON object."""
    try:
        meta = json.loads(paths(backlog_path, item_id)["meta"].read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return meta if isinstance(meta, dict) else None


def note(backlog_path, item_id, key, value) -> None:
    """Set one key of the item's meta.json and keep the rest. The item's
    folder is made when it is missing, as make makes it (a real folder of
    this user's). make starts meta.json again, so a note that must outlive
    a new attempt is read before make and written back after it. Raises
    GitError (kind other) when the folder or the file cannot be written."""
    p = paths(backlog_path, item_id)
    try:
        _made_tree(p["dir"])
        _owned_folder(p["dir"])
        meta = read_meta(backlog_path, item_id) or {}
        meta[key] = value
        store.write_json(p["meta"], meta)
    except (OSError, RuntimeError) as e:
        raise _as_git_error("the work folder's note could not be written", e) from None


def _root(backlog_path) -> Path:
    import factory_stages                 # a heavy import, taken only where needed
    return factory_stages.project_root(backlog_path)


# ---------------------------------------------------------- the clones ----

def _clear_flags(path: Path) -> None:
    """Clear the file flags (chflags uchg, say: a command may set them on
    what it wrote, and an immutable file stops shutil.rmtree) of everything
    in the tree at `path`, with chflags -R -P: a physical walk that follows
    no link, the top included (measured on macOS 27.2, 2026-12-21: a link in
    the tree to a flagged file outside it left that file's flag in place).
    os.chflags takes no dir_fd, so a walk here by full paths could follow a
    folder swapped for a link. Best effort: a failure is left to the
    removal that follows to report."""
    try:
        subprocess.run([CHFLAGS, "-R", "-P", "0", os.fspath(path)], capture_output=True,
                       stdin=subprocess.DEVNULL, timeout=CHFLAGS_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        pass


def _rmtree(path: Path) -> None:
    """Remove `path` (a folder, not a link), read-only and flagged files and
    folders included. Nothing outside the tree is touched, even when a
    folder in it is swapped for a link while this runs: the top is opened
    without following a link (OSError for one), the walks follow none, and
    every chmod is made relative to the open folder, never through a link.
    On Windows, which has neither, compat.remove_tree."""
    if compat.WINDOWS:
        compat.remove_tree(path)
        return
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    os.close(fd)
    _clear_flags(path)
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fchmod(fd, stat.S_IRWXU)
        for _top, dirs, _files, top_fd in os.fwalk(".", dir_fd=fd, follow_symlinks=False):
            for name in dirs:
                os.chmod(name, stat.S_IRWXU, dir_fd=top_fd, follow_symlinks=False)
    finally:
        os.close(fd)
    shutil.rmtree(path)


class CopyMoved(fgit.GitError):
    """The ref a copy is made from is not at the commit asked for: it moved
    (a fetch in the main repository raced fetch_base, say). Not the item's
    fault; the next tick tries again."""


class CopyEmpty(fgit.GitError):
    """A fetch into a new copy brought nothing, neither by the ref's name nor
    by the commit's id. `text` holds what git said."""


def _limit(limit, deadline):
    """(seconds, cut) for a git call whose own limit is `limit`: the less of
    it and what is left before `deadline` (a time.monotonic value, or None),
    and whether the deadline was the smaller. factory_exec.TimedOut when
    nothing is left."""
    if deadline is None:
        return limit, False
    left = deadline - time.monotonic()
    if left <= 0:
        raise fexec.TimedOut("the stage passed its time limit before a git step")
    return (left, True) if left < limit else (limit, False)


def _bounded(step, limit, deadline, check):
    """Run `step(seconds)` after `check()` (when given), within _limit. A git
    time-out that the deadline caused is factory_exec.TimedOut."""
    if check is not None:
        check()
    seconds, cut = _limit(limit, deadline)
    try:
        return step(seconds)
    except fgit.GitError as e:
        if cut and e.kind == "timeout":
            raise fexec.TimedOut("the stage passed its time limit during a git step") from None
        raise


def _copy_source_check(root, deadline=None, check=None) -> str:
    """The main repository's object format, after refusing (GitError,
    "refused") one with a grafts file: git does not pass GIT_GRAFT_FILE to
    the upload-pack of a local fetch (measured on git 2.50.1), so its grafts
    would add commits, a stash say, to what the copy receives."""
    fmt = _bounded(lambda t: fgit.run(root, ["rev-parse", "--show-object-format"], timeout=t),
                   30, deadline, check).strip()
    if fmt not in ("sha1", "sha256"):
        raise fgit.GitError("other", f"an unknown object format: {fmt!r}")
    # Not `--git-path info/grafts`: that answers GIT_GRAFT_FILE, which every
    # call here sets (factory_git.NO_REWRITES). upload-pack reads the file in
    # the common folder.
    common = _bounded(lambda t: fgit.run(root, ["rev-parse", "--git-common-dir"], timeout=t),
                      30, deadline, check).strip()
    common = common if os.path.isabs(common) else os.path.join(root, common)
    if os.path.lexists(os.path.join(common, "info", "grafts")):
        raise fgit.GitError("refused", "the main repository has a grafts file (info/grafts), "
                                       "which would add other commits to a copy: convert it "
                                       "with git replace --convert-graft-file, or remove it")
    return fmt


def _clone(root, target: Path, source: str, commit: str, branch=None, deadline=None,
           check=None) -> None:
    """A private copy of `commit` and its history at `target`, and nothing
    else of the main repository: `git init` with no template and the main
    repository's object format (not the operator's init.defaultObjectFormat),
    then, from inside it and before anything else touches it, the main
    repository's ref `source` fetched by path (one ref, no tags, no
    submodules; a shallow repository gives an equally shallow copy). When
    that brings nothing (a ref hidden by uploadpack.hideRefs, say), the
    commit is fetched once by its id and `source` is read in the main
    repository instead. Then checked to be exactly `commit`, checked out (on
    `branch`, made there, or detached), FETCH_HEAD removed, and .factory/
    excluded.

    Every git call in the copy passes factory_git.NO_HOOKS and runs with
    COPY_GIT_ENV: no per-user or system git configuration, so a filter
    named in a .gitattributes the build wrote has no definition and does
    not run (a project using git-lfs gets pointer files in the copy). With
    `deadline` (a time.monotonic value) each git call is bounded by what is
    left of it as well as by its own limit (factory_exec.TimedOut when that
    runs out), and `check` is called before each.

    CopyMoved when `source` is at another commit, CopyEmpty when nothing
    came (both GitError, kind other); GitError("refused") for a main
    repository with grafts (_copy_source_check)."""
    if not (isinstance(commit, str) and _HEX40.fullmatch(commit)):
        raise ValueError(f"not a commit: {commit!r}")
    if not (isinstance(source, str) and source.startswith("refs/")
            and not any(c.isspace() or c == "\x00" for c in source)):
        raise ValueError(f"not a ref: {source!r}")
    if branch is not None:
        fgit.check_factory_branch(branch)
    fmt = _copy_source_check(root, deadline, check)
    if target.exists() or target.is_symlink():
        if target.is_symlink():
            target.unlink()
        else:
            _rmtree(target)
    target.mkdir(parents=True)
    _bounded(lambda t: fgit.run(target, [*fgit.NO_HOOKS, "init", "--quiet", "--template=",
                                         f"--object-format={fmt}"], timeout=t,
                                env=COPY_GIT_ENV),
             30, deadline, check)
    if compat.WINDOWS:                  # for every git that works here, a build's own too
        for key, value in WINDOWS_COPY:
            _bounded(lambda t, k=key, v=value: fgit.run(target, ["config", k, v], timeout=t,
                                                        env=COPY_GIT_ENV), 30, deadline, check)
    fetched, said = _bounded(lambda t: fgit.fetch_one(target, root, source, t,
                                                      config=fgit.NO_HOOKS, env=COPY_GIT_ENV),
                             CLONE_TIMEOUT, deadline, check)
    if fetched is None:
        fetched, by_id = _bounded(lambda t: fgit.fetch_one(target, root, commit, t,
                                                           config=fgit.NO_HOOKS,
                                                           env=COPY_GIT_ENV),
                                  CLONE_TIMEOUT, deadline, check)
        if fetched is None:
            raise CopyEmpty("other", f"nothing was fetched from {source} ({said}) or by "
                                     f"{commit[:12]} ({by_id})")
        now = fgit.head_of(root, source)
        if now != commit:
            raise CopyMoved("other", f"{source} is at {(now or 'nothing')[:12]}, not "
                                     f"{commit[:12]}: it moved while the copy was made")
    if fetched != commit:
        raise CopyMoved("other", f"{source} is at {fetched[:12]}, not {commit[:12]}: it moved "
                                 "while the copy was made")
    if branch is None:
        where = ["--detach", "--end-of-options", commit]
    else:
        where = ["-B", branch, "--end-of-options", commit]
    # -f: a fresh repository's index is empty, and without it git would
    # carry that emptiness over as staged deletions.
    _bounded(lambda t: fgit.run(target, [*fgit.NO_HOOKS, "checkout", "--quiet", "-f", *where],
                                timeout=t, env=COPY_GIT_ENV),
             CHECKOUT_TIMEOUT, deadline, check)
    (target / ".git" / "FETCH_HEAD").unlink(missing_ok=True)
    exclude = target / ".git" / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    text = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
    if text and not text.endswith("\n"):
        text += "\n"
    compat.write_text(exclude, text + EXCLUDE_LINE + "\n")


def _as_git_error(what: str, error: Exception) -> fgit.GitError:
    return fgit.GitError("other", f"{what}: {error}")


def _fresh_folders(backlog_path, item_id, parent: Path, token) -> tuple:
    """(folder, home, tmp) of a new attempt or pass: parent/<token> and
    parent/<token>/home, and <tmp root>/<12 hex>.<token>/t, each made with
    a plain mkdir (mode 0700) that fails if the name exists (_new_folder), so
    no folder an earlier profile named is ever used again."""
    _tmp_root(create=True)
    folder = _new_folder(parent / check_token(token))
    home = _new_folder(folder / "home")
    tmp = _token_tmp(backlog_path, item_id, token)
    _new_folder(_new_folder(tmp.parent) / tmp.name)
    return folder, home, tmp


def _ready_dir(path: Path) -> None:
    """`path` (build/, collect/, verify/: never a write folder) made when
    missing, a link or a file there removed (never followed), and checked to
    be a real folder of this user's."""
    _unlink_other(path)
    _made(path)
    _owned_folder(path)


def make(backlog_path, item, base, cfg, token, head=None) -> dict:
    """A new build attempt for the item at `base`, under `token` (new_token,
    chosen by the build's spec, which names the copy as the run's working
    folder): whatever the item's work folder held removed first (earlier
    attempts, passes, held copies; each set aside, then deleted: a leftover
    is reported in a workspace-leftover event and never blocks), then
    <item>/build/<token>/repo a private copy on the item's branch at `base`,
    <item>/build/<token>/home, <item>/build/<token>/cctmp (the run's
    CLAUDE_CODE_TMPDIR) and the attempt's TMPDIR
    (<tmp root>/<12 hex>.<token>/t), each new (a name that exists fails).
    Writes meta.json, "token" included.
    Returns {"token", "dir", "repo", "home", "cctmp", "tmp", "branch", "base"}.

    repo/ is filled from the main repository's remote-tracking ref
    refs/remotes/<git.remote>/<git.branch> of `cfg` (the one fetch_base
    updated), which must still be `base`: CopyMoved when it moved. It holds
    the base's history and nothing else (see the module's docstring). No
    profile of an earlier attempt, pass or set-up named these folders, so a
    process an earlier command left running cannot write where git runs
    here. Measured on this repository (2026-12-21, 241 commits, 2432
    objects): a `git clone --no-hardlinks` and checkout took 0.79 s, this
    init, fetch and checkout 0.39 s.

    With `head` (the commit the launcher made of the item's last build,
    which the main repository's branch refs/heads/<branch> must still name:
    CopyMoved when it moved, CopyEmpty when it is gone), the copy is filled
    from that branch instead and checked out at `head`: the base's history
    and that one commit. meta.json then says "continues": true and "head".
    The copy is as new as any other: nothing of an earlier attempt's folder
    is used.

    Raises GitError for any failure of git or of the file system (a folder
    that cannot be removed or written included, and a token whose folder
    exists), and ValueError for a base that is not a commit, a token that is
    not one, or a recorded branch that is not a factory/ branch. A caller
    handles those two. (RuntimeError only in a test process that named no
    work root.)"""
    p = paths(backlog_path, item["id"])
    if not (isinstance(base, str) and _HEX40.fullmatch(base)):
        raise ValueError(f"not a commit: {base!r}")
    if head is not None and not (isinstance(head, str) and _HEX40.fullmatch(head)):
        raise ValueError(f"not a commit: {head!r}")
    check_token(token)
    branch = fgit.check_factory_branch(branch_name(item))
    left = []
    try:
        remove(backlog_path, item["id"], left, stage="build")
        if left:                        # reported once; the next removal retries them
            events.append(backlog_path, "workspace-leftover", item=item["id"],
                          left=[fgit.clean(f"{x['path']}: {x['reason']}", 300)
                                for x in left][:20])
        _made_tree(p["dir"])
        _owned_folder(p["dir"])
        _ready_dir(p["build"])
        folder, home, tmp = _fresh_folders(backlog_path, item["id"], p["build"], token)
        cctmp = _new_folder(folder / CLAUDE_TMP)
        repo = folder / "repo"
        if head is None:
            source, commit = f"refs/remotes/{cfg['git']['remote']}/{cfg['git']['branch']}", base
        else:                           # the last build's one commit, kept by the launcher
            source, commit = f"refs/heads/{branch}", head
        _clone(_root(backlog_path), repo, source, commit, branch)
        compat.private(repo)
        meta = {"item": item["id"], "branch": branch, "base": base,
                "madeAt": store.iso(store.now_utc()), "token": token}
        if head is not None:
            meta.update(continues=True, head=head)
        store.write_json(p["meta"], meta)
    except (OSError, RuntimeError) as e:
        raise _as_git_error("the work folder could not be made", e) from None
    return {"token": token, "dir": folder, "repo": repo, "home": home, "cctmp": cctmp,
            "tmp": tmp, "branch": branch, "base": base}


def hold(backlog_path, item_id, token) -> Path:
    """Move the build attempt `token`'s folder, <item>/build/<token>, to
    <item>/collect/<16 hex> (a fresh name no profile ever named, on the same
    volume: one rename) and return the new path, whose repo/ is the copy to
    read. Done before anything reads the copy's history: a process the build
    left behind writes by the paths its profile named, and none of them
    exists after this, nor can it be made again (build/ is no write
    folder). What it can still do is write through a descriptor it opened
    before the move: that changes the content of a file it already had open,
    and cannot create a file (commondir, an alternates file), a link or a
    folder.

    Raises ValueError for a token that is not one; OSError when the folder
    cannot be moved (or collect/ made: a full disk), and RuntimeError when
    build/, collect/ or the attempt's folder is not a real folder of this
    user's, both before anything moved and none of the build's doing (no
    profile writes them); HeldReplaced (a RuntimeError) when, once moved,
    the held folder's repo/ is gone or not a real folder of this user's (the
    build may replace or remove its own working folder), after releasing
    what was moved (release). The caller fails closed on any of them."""
    p = paths(backlog_path, item_id)
    folder = p["build"] / check_token(token)
    _owned_folder(p["build"])
    _owned_folder(folder)
    _ready_dir(p["collect"])
    held = p["collect"] / secrets.token_hex(GONE_BYTES)
    compat.move(folder, held)
    try:
        _owned_folder(held)
        _owned_folder(held / "repo")
    except RuntimeError as e:
        release(backlog_path, item_id, held, token)
        raise HeldReplaced(str(e)) from None
    except BaseException:
        release(backlog_path, item_id, held, token)
        raise
    return held


class HeldReplaced(RuntimeError):
    """hold: the moved attempt's copy is gone or not a real folder."""


def release(backlog_path, item_id, held, token) -> list:
    """Remove a held attempt's folder (hold) and the attempt's TMPDIR
    folder, each set aside first (_discard); never raises. What cannot be
    removed is returned as {"path", "reason"} (one clean line) and tried
    again by the next make, remove or sweep."""
    problems = []
    tmp = None
    try:
        tmp = _token_tmp(backlog_path, item_id, check_token(token)).parent
    except ValueError:
        pass
    for path, shown in ((Path(held), f"{item_id}/collect/{Path(held).name}"),
                        (tmp, f"tmp/{tmp.name}" if tmp is not None else "")):
        if path is None:
            continue
        try:
            _discard(path, shown, problems)
        except (OSError, RuntimeError) as e:
            problems.append({"path": shown, "reason": fgit.clean(e)})
    return problems


# ---------------------------------------------------- verification passes ----

def clear_passes(backlog_path, item_id, deadline=None, check=None) -> list:
    """Remove what earlier verification passes of the item left: every entry
    under its verify/ and every one of its temporary folders, its build
    attempts' included (those set aside before too), each renamed aside
    first and then removed,
    never following a link, file flags cleared (_discard). What cannot be
    removed is left under its new name and returned as {"path", "reason"}
    (the path relative to the work root or the tmp root, the reason one
    clean line); a later pass never uses its name, and the next call tries
    it again. `check` is called before each entry, and with `deadline` (a
    time.monotonic value) factory_exec.TimedOut is raised once it has
    passed. Nothing when there is no verify/ yet. Before anything is
    renamed, what the commands of earlier attempts and passes left running
    is ended (end_left_behind)."""
    p = paths(backlog_path, item_id)
    problems = []
    end_left_behind(backlog_path, item_id, "verify")

    def gone(path, shown):
        if check is not None:
            check()
        if deadline is not None and time.monotonic() >= deadline:
            raise fexec.TimedOut("the stage passed its time limit while earlier passes "
                                 "were removed")
        try:
            _discard(path, shown, problems)
        except (OSError, RuntimeError) as e:
            problems.append({"path": shown, "reason": fgit.clean(e)})

    if os.path.isdir(p["verify"]) and not os.path.islink(p["verify"]):
        with os.scandir(p["verify"]) as found:
            names = sorted(entry.name for entry in found)
        for name in names:
            gone(p["verify"] / name, f"{item_id}/verify/{name}")
    for path in _pass_tmps(backlog_path, item_id):
        gone(path, f"tmp/{path.name}")
    return problems


def _new_folder(path: Path) -> Path:
    """Make `path`, which must not exist (FileExistsError), mode 0700, and
    check it is a real folder of this user's."""
    os.mkdir(path, 0o700)
    compat.private(path)
    _owned_folder(path)
    return path


def new_pass(backlog_path, item, commit, *, base=None, files=(), deadline=None,
             check=None, found=None, token=None) -> dict:
    """The folders of a new verification pass, with `commit` checked out:
    {"token", "dir", "checkout", "home", "tmp", "leftovers"}.

    This is the one way to make a checkout of built code. Its folders are
    made under a fresh random token (new_token, or `token` when the caller
    chose one with new_token first: the review's spec names the checkout
    before it is made), each with a plain mkdir (mode 0700)
    that fails if the name exists: <item>/verify/<token>/checkout and
    <item>/verify/<token>/home, and <tmp root>/<12 hex>.<token>/t (nested,
    so the TMPDIR's parent is not a write folder: once it is removed, a
    process left behind cannot make the name again). No profile
    of an earlier command, pass, attempt or stage names them, so nothing an
    earlier command left running can write where git is about to run, and
    nothing in HOME or TMPDIR comes from an earlier pass. verify/ and
    verify/<token>/ are never write folders.

    Before that, what earlier passes left is removed (clear_passes, given
    `deadline` and `check`); what cannot be is listed under "leftovers" and
    never fails the pass; given a list as `found`, they are also appended
    to it as soon as they are known, so a caller sees them when this raises
    later. Then
    checkout/ is filled from the main repository (never from a build's copy) through
    the item's branch there, which must be at `commit` (CopyMoved
    otherwise), and, with `base` and `files`, each of `files` is put back as
    it was at `base`. Every git call passes factory_git.NO_HOOKS; with
    `deadline` each is bounded by what is left of it too
    (factory_exec.TimedOut), and `check` is called before each. All of this
    happens before any command can run in the new folders. Every git call
    runs without the account's git configuration (COPY_GIT_ENV): a project
    using git-lfs gets pointer files in the checkout.

    Raises GitError (CopyMoved and CopyEmpty, as _clone; file-system
    failures included, and an item folder that is not a real folder
    directly under the project's work root), ValueError for a commit or a
    base that is not one, a path in `files` that is not a plain relative
    path, a token that is not one, or a branch recorded on the row that is
    not a factory/ branch. A token whose folder exists after the earlier
    passes were removed is a GitError (a name is never made twice). A pass
    that fails, or is ended by what `check` raises, removes what it made
    first (drop_pass)."""
    if not (isinstance(commit, str) and _HEX40.fullmatch(commit)):
        raise ValueError(f"not a commit: {commit!r}")
    if base is not None and not (isinstance(base, str) and _HEX40.fullmatch(base)):
        raise ValueError(f"not a commit: {base!r}")
    if token is not None:
        check_token(token)
    files = [fgit.check_path(f) for f in files]
    item_id = item["id"]
    p = paths(backlog_path, item_id)
    source = "refs/heads/" + fgit.check_factory_branch(branch_name(item))
    try:
        _check_item_dir(backlog_path, item_id)
        _made_tree(p["dir"])
        _check_item_dir(backlog_path, item_id)
        _ready_dir(p["verify"])         # a link or a file there is removed, not followed
        leftovers = clear_passes(backlog_path, item_id, deadline, check)
        if found is not None:
            found.extend(leftovers)
        token = new_token() if token is None else token
        named = pass_paths(backlog_path, item_id, token)
    except (OSError, RuntimeError) as e:
        raise _as_git_error("the pass's folders could not be made", e) from None
    # A name that is already there is not this pass's to remove.
    ours = not (os.path.lexists(named["dir"]) or os.path.lexists(named["tmp"].parent))
    try:                                # cleaned up below, then raised again
        try:
            folder, home, tmp = _fresh_folders(backlog_path, item_id, p["verify"], token)
        except (OSError, RuntimeError) as e:
            raise _as_git_error("the pass's folders could not be made", e) from None
        target = folder / "checkout"
        try:
            _clone(_root(backlog_path), target, source, commit, None, deadline, check)
            compat.private(target)
        except (OSError, RuntimeError) as e:
            raise _as_git_error("the checkout could not be made", e) from None
        if base is not None and files:
            _bounded(lambda t: fgit.run(target, [*fgit.NO_HOOKS, *fgit.AS_STORED,
                                                 "--literal-pathspecs", "checkout", "--quiet",
                                                 base, "--", *files],
                                        timeout=t, env=COPY_GIT_ENV),
                     CHECKOUT_TIMEOUT, deadline, check)
    except BaseException:
        if ours:
            drop_pass(item_id, named, found)
        raise
    return {"token": token, "dir": folder, "checkout": target, "home": home, "tmp": tmp,
            "leftovers": leftovers}


def drop_pass(item_id, named, found) -> None:
    """Remove a pass that failed: `named` is pass_paths' answer or
    new_pass's (its folder and its TMPDIR's parent are removed, each set
    aside first, by _discard). new_pass calls it for a pass that fails while
    it is made, and a caller for a pass it made and cannot use. What cannot
    be removed is appended to `found` when it is a list, and the next
    clear_passes tries it again. Never raises."""
    problems = []
    tmp = named["tmp"].parent
    for path, shown in ((named["dir"], f"{item_id}/verify/{named['token']}"),
                        (tmp, f"tmp/{tmp.name}")):
        try:
            _discard(path, shown, problems)
        except (OSError, RuntimeError) as e:
            problems.append({"path": shown, "reason": fgit.clean(e)})
    if isinstance(found, list):
        found.extend(problems)


def pass_problem(folders) -> str | None:
    """None while the pass's write folders (checkout, home, tmp) are each a
    real folder of this user's, by os.lstat; else which one is not, and why.
    A command can replace one of its own write folders (a link, say)."""
    for name in ("checkout", "home", "tmp"):
        problem = fexec.folder_problem(folders[name])
        if problem is not None:
            return f"{name} ({problem})"
    return None


def collect(backlog_path, item, branch, repo) -> str:
    """The build's branch fetched from the held copy `repo` (hold's folder's
    repo/, never an attempt's own path, which a process the build left
    behind could still write) into the main repository's branch of the same
    name, received objects checked. Returns its commit. A branch checked out
    in the main repository is a GitError (git refuses to fetch into it).

    This is the one git contact with a used clone. git runs in the main
    repository; the clone's side is `git-upload-pack <repo>`, which reads
    the clone's own config. Measured on git 2.50.1 (2026-12-21) with a clone
    whose config set core.fsmonitor, core.hooksPath (a hook for every name,
    pre-upload-pack and post-upload-pack included), uploadpack.packObjectsHook
    and core.alternateRefsCommand, each writing a marker: the fetch wrote
    none (a `git status` in the clone ran two at once). git's documentation
    says uploadpack.packObjectsHook, the one upload-pack key that names a
    command, is honoured only from protected configuration (system, global,
    command line), never from the repository's own. The other uploadpack.*
    keys (hideRefs, allow*SHA1InWant, keepAlive, allowFilter,
    allowRefInWant) and pack.* change what is sent, not what runs, and
    fetch.fsckObjects checks what arrives. The fetch runs no gc here
    (NO_MAINTENANCE).

    The fetch names repo/.git itself and runs the serving side as
    `git-upload-pack --strict` (UPLOAD_PACK): upload-pack otherwise tries
    `<path>/.git` before `<path>`, so given repo/ it served the work tree
    when repo/.git was made invalid, and given repo/.git without --strict a
    planted repo/.git/.git (both measured on git 2.50.1, 2026-12-21). With
    both, a .git that is not itself a repository is a GitError. What inside
    repo/.git could still send git elsewhere (commondir, alternates, a link)
    is the caller's to refuse before this runs: the build's validate does
    (factory_build.clone_history_problem: a .git/shallow the build wrote
    included). The fetch writes no FETCH_HEAD (--no-write-fetch-head, git
    2.29 or later): the operator's own FETCH_HEAD is left as it was, so a
    later `git merge FETCH_HEAD` there can never take the build's raw
    commit."""
    fgit.check_factory_branch(branch)
    repo = Path(repo)
    root = _root(backlog_path)
    ref = f"refs/heads/{branch}"
    fgit.run(root, [*fgit.NO_MAINTENANCE, "-c", "fetch.fsckObjects=true", "fetch", "--quiet",
                    "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head",
                    f"--upload-pack={UPLOAD_PACK}", "--", (repo / ".git").as_posix(),
                    f"+{ref}:{ref}"],
             timeout=COLLECT_TIMEOUT)
    head = fgit.head_of(root, ref)
    if head is None:
        raise fgit.GitError("other", f"{branch} has no commit after the fetch")
    return head


# ---------------------------------------------------------- set-up ----

REPLACED = "a command replaced the work folder {what}, so {name} did not start"
# Added to a set-up failure's text, and to a verification command's that
# exited 126 or 127, when its profile closed the home folder.
HOME_CLOSED_NOTE = ("Commands in the sandbox cannot read the home folder: a tool outside PATH "
                    "is opened with workspace.read, and so is the folder a program on PATH "
                    "under ~/.local or ~/.config links to.")


def real_home() -> str:
    """The account's home from the password database: HOME may point into a
    work folder."""
    try:
        return compat.account_home()
    except KeyError:
        return str(Path.home())


def under_roots(path) -> bool:
    """Whether `path` is in the work root or the temporary root, by its
    real path or as written. Only for a path outside both (a run folder's
    profile): nothing under a root is resolved here beyond the root."""
    real = os.path.realpath(os.fspath(path))
    for root in confine_roots():
        for top in (os.path.realpath(root), os.path.abspath(root)):
            if real == top or real.startswith(top.rstrip(os.sep) + os.sep) \
                    or os.path.abspath(path).startswith(top.rstrip(os.sep) + os.sep):
                return True
    return False


def setup(backlog_path, item_id, cfg, where, log, mark, deadline, on_start=None,
          on_heartbeat=None, heartbeat_seconds=SETUP_HEARTBEAT_SECONDS,
          hide=(), *, folders, deny_write=()) -> dict | None:
    """Run each workspace.setup command in `where`, in order, and return the
    first that failed as {"name", "exit", "seconds", "tail", "cut",
    "timedOut", "replaced"}, else None (`cut`: the tail is only the end of a
    longer output).

    The write folders are those of `folders`: {"checkout", "home", "tmp",
    "token"} of a build attempt (make's repo, home and tmp) or of a
    verification pass (new_pass); `where` must be its checkout. There is no
    other set: anything else is a ValueError. With stages.verify.sandbox
    `on`, every command runs under one profile, setup.<token>.sb, written
    beside `log` (never in the work
    or temporary root, so no command can change the rules the next runs
    under), before the first command and from the paths taken then: the
    verification sandbox with the network allowed, writes (and unix
    sockets) only under the write folders (so a command cannot rewrite
    meta.json or the other clone), no read of the work root or the
    temporary root but the write folders (confine_roots; nothing found
    there is listed or resolved), no read of the account's home folder but
    the tool folders on the commands' PATH and workspace.read (home_rules),
    none of /private/tmp and the account's own temporary folder
    (factory_exec.shared_temp), and the hidden paths of factory_exec.hidden
    and stages.verify.hide, then
    `hide` (absolute paths; both stages add the main repository), and no
    write to `deny_write` ((path, kind) pairs under the checkout,
    factory_exec.profile's). The build stage passes the copy's .claude, its
    .git/hooks, and its .git/config, .git/config.worktree and .git/commondir
    (factory_build.setup_denied): the build's own claude process, which is
    not sandboxed (only its Bash tool is), loads the copy's project settings
    and may run git there after the last check. Verify passes none: the
    launcher runs no git in a pass's checkout after a command has run there,
    and no model run loads it. The review stage must keep it so: its
    checkout is made by new_pass, and no command may run in it before the
    model reads it. A write folder that is not a real folder of this user's
    (a link) is a ValueError, never followed. With the sandbox `off` there
    is no profile at all.

    Before each command the write folders are checked again by os.lstat. One
    that is not a real folder before the first command is a RuntimeError;
    one that a command replaced ends the set as that failure, with
    "replaced" true and the next command not started.

    Building the profile can raise ValueError (factory_exec.profile: a
    work-root path holding a quote or a backslash, a write folder that is a
    link). Not the item's fault: the build's prepare turns it into a
    refusal.

    `deadline` (a time.monotonic value) bounds the whole set: a command gets
    the less of its own timeoutSeconds and what is left, and one that would
    start past it is reported as timed out without starting. `on_start` and
    `on_heartbeat` go to factory_exec.run, which ends the command's process
    group on any exception and lets it out; nothing here catches it. A
    command that cannot be started is a failure (exit None)."""
    commands = cfg["workspace"]["setup"]
    if not commands:
        return None
    p = paths(backlog_path, item_id)
    if Path(where) != Path(folders["checkout"]):
        raise ValueError("set-up commands run in the attempt's or the pass's checkout")
    tmp, home = folders["tmp"], folders["home"]
    env = fexec.command_env(p["dir"], tmp=tmp, home=home)
    name = f"setup.{check_token(folders['token'])}.sb"
    mine = {"checkout": where, "home": home, "tmp": tmp}
    profile = None
    if store.sandboxed(cfg):
        profile = Path(log).parent / name
        if under_roots(profile):
            raise ValueError("the set-up profile must not be written where a command can write")
        text = fexec.profile([where, home, tmp],
                             fexec.hidden(real_home(),
                                          [*cfg["stages"]["verify"]["hide"], *hide]),
                             network=True, confine=confine_roots(),
                             deny_write=deny_write, **home_rules(backlog_path, cfg, env))
        profile.write_text(text, encoding="utf-8")
    for n, command in enumerate(commands):
        problem = pass_problem(mine)
        if problem is not None:
            if n == 0:
                raise RuntimeError(f"a set-up write folder cannot be used: {problem}")
            return {"name": command["name"], "exit": None, "seconds": 0,
                    "tail": REPLACED.format(what=problem, name=command["name"]), "cut": False,
                    "timedOut": False, "replaced": True}
        left = deadline - time.monotonic()
        if left <= 0:
            return {"name": command["name"], "exit": None, "seconds": 0, "tail": "",
                    "cut": False, "timedOut": True, "replaced": False}
        try:
            done = fexec.run(command["run"], cwd=where, env=env,
                             timeout=min(float(command["timeoutSeconds"]), left), log=log,
                             mark=mark, profile=profile, on_start=on_start,
                             on_heartbeat=on_heartbeat, heartbeat_seconds=heartbeat_seconds)
        except OSError as e:            # not started, or its output could not be written
            return {"name": command["name"], "exit": None, "seconds": 0,
                    "tail": fgit.clean(f"could not be started, or its output could not be "
                                       f"written: {e}"), "cut": False,
                    "timedOut": False, "replaced": False}
        if done["exit"] != 0:
            return {"name": command["name"], "exit": done["exit"], "seconds": done["seconds"],
                    "tail": done["tail"], "cut": done.get("cut", False),
                    "timedOut": done["timedOut"], "replaced": False}
    return None


# ------------------------------------------------------------- removal ----

def _check_item_dir(backlog_path, item_id) -> bool:
    """Whether the item's work folder exists. RuntimeError when the project
    folder <work root>/<project key> exists but is not a real folder of
    this user's (a link to elsewhere, say), or when the item's folder exists
    but is not a real folder directly under it."""
    project = _project_dir(backlog_path)
    try:
        st = os.lstat(project)
    except FileNotFoundError:
        st = None
    if st is not None and (not stat.S_ISDIR(st.st_mode) or compat.links(st)
                           or st.st_uid != compat.uid()):
        raise RuntimeError(f"refusing to use {fgit.clean(str(project))}: it must be a folder "
                           "(not a link) owned by this user")
    folder = store.item_work_dir(backlog_path, item_id)
    if not folder.exists() and not folder.is_symlink():
        return False
    if compat.is_link(folder) or not folder.is_dir() \
            or os.path.realpath(folder.parent) != os.path.realpath(project) \
            or os.path.realpath(folder) != os.path.join(os.path.realpath(project), item_id):
        raise RuntimeError(f"refusing to use {fgit.clean(str(folder))}: it is not a work "
                           "folder directly under the project's work root")
    return True


def _gone_items(backlog_path, item_id=None) -> list:
    """The paths of item folders set aside in this project's folder
    (<id>.gone-<hex>), all or only `item_id`'s, sorted."""
    project = _project_dir(backlog_path)
    if not project.is_dir() or project.is_symlink():
        return []
    prefix = f"{item_id}{GONE}" if item_id is not None else None
    with os.scandir(project) as found:
        names = sorted(e.name for e in found
                       if GONE in e.name and (prefix is None or e.name.startswith(prefix)))
    return [project / name for name in names]


def remove(backlog_path, item_id, problems=None, stage=None) -> bool:
    """Remove the item's work folder (its verification passes' folders
    with it) and its temporary folders, the build's and its passes',
    read-only and flagged files included, and what earlier removals of the
    item set aside and could not remove. False when there was none.

    Each folder is renamed aside first (<name>.gone-<hex>, beside it, in a
    folder no profile names as a write folder) and only then removed, so a
    process a command left behind that is still writing there is refused
    from then on and cannot keep the removal from finishing. A set-aside
    copy that still cannot be removed is appended to `problems` (when a
    list is given) as {"path", "reason"} and never raised: the item's name
    is free, and the next remove or sweep tries the copy again.

    Refuses (RuntimeError) before removing anything in a test process that
    named no work root or tmp root, and for a work folder or project folder
    that is not a real folder where it should be (a link to elsewhere, say).
    A tmp root that is not this user's with mode 0700, or a temporary folder
    that cannot be set aside, does not keep the work folder: that goes first,
    and the problem is raised afterwards (RuntimeError or OSError).

    Before anything is renamed, what the commands of the item's attempts
    and passes left running is ended (end_left_behind, its event naming
    `stage`)."""
    problems = [] if problems is None else problems
    present = _check_item_dir(backlog_path, item_id)
    end_left_behind(backlog_path, item_id, stage)
    try:
        removed, problem = _remove_tmp(backlog_path, item_id, problems), None
    except (RuntimeError, OSError) as e:     # reported once the work folder is gone
        removed, problem = False, e
    for path in _gone_items(backlog_path, item_id):
        removed = _discard(path, path.name, problems) or removed
    if present:
        _discard(store.item_work_dir(backlog_path, item_id), item_id, problems)
    if problem is not None:
        raise problem
    return present or removed


def orphans(backlog_path, data) -> list:
    """The ids of this project's work folders that no item claims, sorted,
    with the ids of the backlog's unclaimed items whose temporary folder, or
    a pass's, is still there (a temporary folder is named by a hash, so one
    whose item is gone from the backlog and from the work root cannot be
    told apart from another project's). Nothing in a test process that
    named no work root or tmp root."""
    if _escaped():
        return []
    project = _project_dir(backlog_path)
    claimed = {item.get("id") for item in data.get("items", []) if claims(item)}
    found = set()
    if project.is_dir():
        found.update(entry.name for entry in project.iterdir()
                     if core.ID_RE.fullmatch(entry.name) and entry.name not in claimed)
    try:
        if _tmp_root(create=False) is not None:
            for item in data.get("items", []):
                item_id = item.get("id")
                if item_id in claimed or not (isinstance(item_id, str)
                                              and core.ID_RE.fullmatch(item_id)):
                    continue
                if os.path.lexists(store.item_tmp_dir(backlog_path, item_id)) \
                        or _pass_tmps(backlog_path, item_id):
                    found.add(item_id)
    except (RuntimeError, OSError):
        pass                    # a tmp root that is not ours: remove reports it per item
    return sorted(found, key=lambda i: int(core.ID_RE.match(i).group(1)))


def sweep(backlog_path, data, problems=None) -> list:
    """Remove every orphan's work folder; return the ids removed. A folder
    remove refuses, or cannot remove, is left and the rest still go; given
    a list as `problems`, each such folder is appended to it as {"id",
    "reason"} (one clean line), for the caller's event. So is an orphan
    whose work folder went but whose temporary folder did not (a tmp root
    that is not this user's, say): it is not among the ids returned. Then
    every folder set aside earlier (in the project's folder, and each
    backlog item's in the tmp root) is tried again; one that still cannot
    be removed is appended the same way."""
    removed = []

    def note(item_id, reason):
        if problems is not None:            # left for the operator; the rest still go
            problems.append({"id": item_id, "reason": fgit.clean(str(reason))})

    for item_id in orphans(backlog_path, data):
        left = []
        try:
            if remove(backlog_path, item_id, left, stage="sweep"):
                removed.append(item_id)
        except (RuntimeError, OSError) as e:
            note(item_id, e)
        for x in left:
            note(item_id, f"{x['path']}: {x['reason']}")
    left = []
    try:
        gone = _gone_items(backlog_path)
    except (RuntimeError, OSError):         # a project folder remove refused: noted above
        gone = []
    for path in gone:
        try:
            _discard(path, path.name, left)
        except OSError as e:
            left.append({"path": path.name, "reason": fgit.clean(e)})
    try:
        tmp_root = _tmp_root(create=False)
    except (RuntimeError, OSError):         # not ours: remove reports it per item
        tmp_root = None
    if tmp_root is not None:
        for item in data.get("items", []):
            item_id = item.get("id")
            if not (isinstance(item_id, str) and core.ID_RE.fullmatch(item_id)):
                continue
            for path in _pass_tmps(backlog_path, item_id):
                if GONE in path.name:
                    try:
                        _discard(path, f"tmp/{path.name}", left)
                    except OSError as e:
                        left.append({"path": f"tmp/{path.name}", "reason": fgit.clean(e)})
    for x in left:
        note(x["path"].split(GONE)[0].split("/")[-1], f"{x['path']}: {x['reason']}")
    return removed
