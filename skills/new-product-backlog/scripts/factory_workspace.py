# skills/new-product-backlog/scripts/factory_workspace.py
"""The work folder of an item: <work root>/<project key>/<BL-NNN>/, with

  repo/     the build's private clone and working folder;
  verify/   a checkout made by code, for verification and review;
  home/     the HOME of the commands the launcher runs;
  meta.json {"item", "branch", "base", "madeAt"}, written by make;

and, outside it, the commands' TMPDIR: <tmp root>/<12 hex> (store.tmp_root,
/private/tmp/pbf-<uid>, and store.item_tmp_dir), short so a unix socket
under it fits in 104 bytes. The tmp root and the item's folder there must be
real folders owned by this user, the root with mode 0700; anything else is
a RuntimeError naming the path (another user could have made it first).
make empties it, remove removes it with the work folder.

A clone holds one commit's history and nothing else of the main
repository: an empty repository (no template, so no hook from the
operator's init.templateDir), into which one ref of the main repository is
fetched by path. The main repository's stashes, unpushed branches and
commits only its reflog knows never reach it, so a build can neither read
them nor make one reachable from the branch the factory pushes. The fetch
goes through upload-pack, so objects are copied, never hard-linked (an
object file shared with the main repository could be damaged from inside
the clone), and there are no alternates and no remote.

The rule: once a command has run in repo/ or verify/ (a build run, a set-up
command, a verification command), the launcher runs no git with that folder
as its repository. Such a command can write the clone's .git/config
(core.fsmonitor, core.hooksPath, a filter or a diff driver) or its hooks,
and the launcher's next git call there would run them outside any sandbox.
So:
  make      fills repo/ from the main repository and runs git there only
            before it returns, before any command can run there;
  checkout  fills verify/ from the main repository, never from repo/;
  restore   runs git in verify/ only right after checkout, and refuses
            (RuntimeError) unless checkout made that verify/ in this
            process and its git files (config, hooks, info, alternates)
            are as checkout left them; it also overrides core.hooksPath
            and core.fsmonitor on its command line;
  collect   is the one contact with a used clone: a fetch run from the
            main repository's side (see its docstring), after which every
            question about the commits is answered in the main repository;
  setup, remove, sweep run no git at all.

Every function that touches a folder refuses (RuntimeError) in a test
process that named no work root or no tmp root (store.work_escaped,
store.tmp_escaped), so a test can never reach the real folders.
"""
from __future__ import annotations

import hashlib
import json
import os
import pwd
import re
import shutil
import stat
import time
from pathlib import Path

import core
import factory_exec as fexec
import factory_git as fgit
import factory_store as store

CLAIMING_STAGES = ("build", "verify", "review", "merge")
SLUG_MAX = 40
EXCLUDE_LINE = ".factory/"
CLONE_TIMEOUT = 600
CHECKOUT_TIMEOUT = 300
COLLECT_TIMEOUT = 300
SETUP_HEARTBEAT_SECONDS = 5.0
PROFILE_NAME = "setup.sb"
_SLUG_RUN = re.compile(r"[^a-z0-9]+")
# verify/ folders checkout made in this process, with their git files' digest,
# until restore uses them (the rule in the module docstring).
_FRESH: dict = {}
_HEX40 = re.compile(r"[0-9a-f]{40}")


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
    """{"dir", "repo", "verify", "home", "tmp", "meta"} of the item's work
    folder; "tmp" is the item's short temporary folder outside it."""
    _project_dir(backlog_path)
    d = store.item_work_dir(backlog_path, item_id)
    return {"dir": d, "repo": d / "repo", "verify": d / "verify", "home": d / "home",
            "tmp": store.item_tmp_dir(backlog_path, item_id), "meta": d / "meta.json"}


def _owned_folder(path: Path, mode=None) -> None:
    """RuntimeError unless `path` is a folder (not a link) owned by this
    user, with `mode` when one is given."""
    try:
        st = os.lstat(path)
    except OSError as e:
        raise RuntimeError(f"refusing to use {path}: {e.strerror}") from None
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() \
            or (mode is not None and stat.S_IMODE(st.st_mode) != mode):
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
    os.chmod(folder, 0o700, follow_symlinks=False)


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
    removed, never followed). Only for an entry of the checked tmp root:
    that root is this user's with mode 0700, so nobody else put it there.
    Whether something was removed."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    if stat.S_ISDIR(st.st_mode):
        return False
    os.unlink(path)
    return True


def ensure_tmp(backlog_path, item_id) -> Path:
    """The item's temporary folder, made (mode 0700) when it is missing, and
    checked: a real folder owned by this user, directly under the checked
    tmp root. A link or a file at its path (a command can plant one) is
    unlinked first. RuntimeError for a root that is not this user's with
    mode 0700; OSError when one cannot be made."""
    _project_dir(backlog_path)
    _tmp_root(create=True)
    folder = store.item_tmp_dir(backlog_path, item_id)
    _unlink_other(folder)
    _made(folder)
    _owned_folder(folder)
    return folder


def _remove_tmp(backlog_path, item_id) -> bool:
    """Remove the item's temporary folder, or the link or file found at its
    path. False when there was none."""
    if _tmp_root(create=False) is None:
        return False
    folder = store.item_tmp_dir(backlog_path, item_id)
    if not os.path.lexists(folder):
        return False
    if _unlink_other(folder):                # never through a link
        return True
    _owned_folder(folder)
    _rmtree(folder)
    return True


def exists(backlog_path, item_id) -> bool:
    return paths(backlog_path, item_id)["dir"].exists()


def read_meta(backlog_path, item_id) -> dict | None:
    """meta.json, or None when it is missing or not a JSON object."""
    try:
        meta = json.loads(paths(backlog_path, item_id)["meta"].read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return meta if isinstance(meta, dict) else None


def _root(backlog_path) -> Path:
    import factory_stages                 # a heavy import, taken only where needed
    return factory_stages.project_root(backlog_path)


# ---------------------------------------------------------- the clones ----

def _rmtree(path: Path) -> None:
    """Remove `path` (a folder, not a link), read-only files and folders
    included. Nothing outside the tree is touched, even when a folder in it
    is swapped for a link while this runs: the top is opened without
    following a link (OSError for one), the walk follows none, and every
    chmod is made relative to the open folder, never through a link."""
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


def _copy_source_check(root) -> str:
    """The main repository's object format, after refusing (GitError,
    "refused") one with a grafts file: git does not pass GIT_GRAFT_FILE to
    the upload-pack of a local fetch (measured on git 2.50.1), so its grafts
    would add commits, a stash say, to what the copy receives."""
    fmt = fgit.run(root, ["rev-parse", "--show-object-format"]).strip()
    if fmt not in ("sha1", "sha256"):
        raise fgit.GitError("other", f"an unknown object format: {fmt!r}")
    # Not `--git-path info/grafts`: that answers GIT_GRAFT_FILE, which every
    # call here sets (factory_git.NO_REWRITES). upload-pack reads the file in
    # the common folder.
    common = fgit.run(root, ["rev-parse", "--git-common-dir"]).strip()
    common = common if os.path.isabs(common) else os.path.join(root, common)
    if os.path.lexists(os.path.join(common, "info", "grafts")):
        raise fgit.GitError("refused", "the main repository has a grafts file (info/grafts), "
                                       "which would add other commits to a copy: convert it "
                                       "with git replace --convert-graft-file, or remove it")
    return fmt


def _clone(root, target: Path, source: str, commit: str, branch=None) -> None:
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
    fmt = _copy_source_check(root)
    if target.exists() or target.is_symlink():
        if target.is_symlink():
            target.unlink()
        else:
            _rmtree(target)
    target.mkdir(parents=True)
    fgit.run(target, ["init", "--quiet", "--template=", f"--object-format={fmt}"])
    fetched, said = fgit.fetch_one(target, root, source, CLONE_TIMEOUT)
    if fetched is None:
        fetched, by_id = fgit.fetch_one(target, root, commit, CLONE_TIMEOUT)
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
    fgit.run(target, ["checkout", "--quiet", "-f", *where], timeout=CHECKOUT_TIMEOUT)
    (target / ".git" / "FETCH_HEAD").unlink(missing_ok=True)
    exclude = target / ".git" / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    text = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
    if text and not text.endswith("\n"):
        text += "\n"
    exclude.write_text(text + EXCLUDE_LINE + "\n", encoding="utf-8")


def _as_git_error(what: str, error: Exception) -> fgit.GitError:
    return fgit.GitError("other", f"{what}: {error}")


def make(backlog_path, item, base, cfg) -> dict:
    """The item's work folder made afresh: whatever was there removed, then
    repo/ a private copy on the item's branch at `base`, and an empty
    temporary folder. Writes meta.json.
    Returns {"repo", "branch", "base"}.

    repo/ is filled from the main repository's remote-tracking ref
    refs/remotes/<git.remote>/<git.branch> of `cfg` (the one fetch_base
    updated), which must still be `base`: CopyMoved when it moved. It holds
    the base's history and nothing else (see the module's docstring).
    Measured on this repository (2026-12-21, 241 commits, 2432 objects): a
    `git clone --no-hardlinks` and checkout took 0.79 s, this init, fetch
    and checkout 0.39 s.

    Raises GitError for any failure of git or of the file system (a folder
    that cannot be removed or written included), and ValueError for a base
    that is not a commit or a recorded branch that is not a factory/ branch.
    A caller handles those two. (RuntimeError only in a test process that
    named no work root.)"""
    p = paths(backlog_path, item["id"])
    if not (isinstance(base, str) and _HEX40.fullmatch(base)):
        raise ValueError(f"not a commit: {base!r}")
    branch = fgit.check_factory_branch(branch_name(item))
    try:
        remove(backlog_path, item["id"])
        p["dir"].mkdir(parents=True)
        ensure_tmp(backlog_path, item["id"])
        source = f"refs/remotes/{cfg['git']['remote']}/{cfg['git']['branch']}"
        _clone(_root(backlog_path), p["repo"], source, base, branch)
        store.write_json(p["meta"], {"item": item["id"], "branch": branch, "base": base,
                                     "madeAt": store.iso(store.now_utc())})
    except (OSError, RuntimeError) as e:
        raise _as_git_error("the work folder could not be made", e) from None
    return {"repo": p["repo"], "branch": branch, "base": base}


def _git_digest(folder: Path) -> str:
    """A digest of the git files a command could use to make the next git
    call run something: config, commondir, hooks/, info/ and the object
    alternates, names and contents."""
    git = Path(folder) / ".git"
    h = hashlib.sha256()
    entries = [git / "config", git / "commondir", git / "objects" / "info" / "alternates"]
    for sub in ("hooks", "info"):
        if (git / sub).is_dir():
            entries.extend(sorted((git / sub).rglob("*")))
    for path in entries:
        h.update(str(path.relative_to(git)).encode() + b"\0")
        if path.is_symlink():
            h.update(b"link:" + os.readlink(path).encode())
        elif path.is_file():
            h.update(path.read_bytes())
        h.update(b"\0")
    h.update(repr(sorted(p.name for p in git.iterdir())).encode())
    return h.hexdigest()


def checkout(backlog_path, item, commit) -> Path:
    """verify/ made afresh, detached at `commit`, replacing what was there.
    Returns its path. It is filled from the main repository (never from
    repo/) through the item's branch there, which must be at `commit`
    (CopyMoved otherwise): only that commit and its history reach verify/.
    Raises GitError (CopyMoved and CopyEmpty, as _clone; file-system
    failures included, and an item folder that is not a real folder
    directly under the project's work root), and ValueError for a commit
    that is not one or for a branch recorded on the row (pr.branch,
    build.branch) that is not a factory/ branch."""
    p = paths(backlog_path, item["id"])
    _FRESH.pop(os.path.realpath(p["verify"]), None)
    source = "refs/heads/" + fgit.check_factory_branch(branch_name(item))
    try:
        _check_item_dir(backlog_path, item["id"])
        _clone(_root(backlog_path), p["verify"], source, commit)
    except (OSError, RuntimeError) as e:
        raise _as_git_error("the checkout could not be made", e) from None
    _FRESH[os.path.realpath(p["verify"])] = _git_digest(p["verify"])
    return p["verify"]


def restore(backlog_path, item_id, base, files) -> None:
    """In a verify/ that checkout has just made, before any command ran in
    it: each of `files` put back as it was at `base`. Refuses
    (RuntimeError) a verify/ that checkout did not make in this process, one
    already restored, or one whose git files changed since (a command ran
    there): git is never run in a used checkout."""
    if not (isinstance(base, str) and _HEX40.fullmatch(base)):
        raise ValueError(f"not a commit: {base!r}")
    files = [fgit.check_path(f) for f in files]
    verify = paths(backlog_path, item_id)["verify"]
    made = _FRESH.pop(os.path.realpath(verify), None)
    try:
        same = made is not None and verify.is_dir() and _git_digest(verify) == made
    except OSError:                          # .git became a file, say
        same = False
    if not same:
        raise RuntimeError("restore runs only on a checkout just made, before any command "
                           "ran in it")
    if files:
        fgit.run(verify, ["-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
                          "--literal-pathspecs", "checkout", "--quiet", base, "--", *files],
                 timeout=CHECKOUT_TIMEOUT)


def collect(backlog_path, item, branch) -> str:
    """The build's branch fetched from repo/ into the main repository's
    branch of the same name, received objects checked. Returns its commit.
    A branch checked out in the main repository is a GitError (git refuses
    to fetch into it).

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
    fetch.fsckObjects checks what arrives. The fetch carries no
    --upload-pack and runs no gc here (NO_MAINTENANCE)."""
    fgit.check_factory_branch(branch)
    repo = paths(backlog_path, item["id"])["repo"]
    root = _root(backlog_path)
    ref = f"refs/heads/{branch}"
    fgit.run(root, [*fgit.NO_MAINTENANCE, "-c", "fetch.fsckObjects=true", "fetch", "--quiet",
                    "--no-tags", "--no-recurse-submodules", "--", str(repo), f"+{ref}:{ref}"],
             timeout=COLLECT_TIMEOUT)
    head = fgit.head_of(root, ref)
    if head is None:
        raise fgit.GitError("other", f"{branch} has no commit after the fetch")
    return head


# ---------------------------------------------------------- set-up ----

def _real_home() -> str:
    """The account's home from the password database: HOME may point into a
    work folder."""
    try:
        return pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        return str(Path.home())


def _inside(path: Path, folder: Path) -> bool:
    real, top = os.path.realpath(path), os.path.realpath(folder)
    return real == top or real.startswith(top.rstrip("/") + "/")


def setup(backlog_path, item_id, cfg, where, log, mark, deadline, on_start=None,
          on_heartbeat=None, heartbeat_seconds=SETUP_HEARTBEAT_SECONDS,
          hide=()) -> dict | None:
    """Run each workspace.setup command in `where`, in order, and return the
    first that failed as {"name", "exit", "seconds", "tail", "timedOut"},
    else None.

    `where` is the item's repo/ or verify/ (else ValueError). With
    stages.verify.sandbox `on`, every command runs under one profile written
    beside `log` (never where a command can write, so no command can change
    the rules the next runs under): the verification sandbox with the
    network allowed, writes (and unix sockets) only under `where`, the
    item's home/ and its temporary folder (so a command cannot rewrite
    meta.json or the other clone), and
    the hidden paths of factory_exec.hidden and stages.verify.hide, then
    `hide` (absolute paths; the verify stage adds the main repository and
    the other work folders). With the sandbox `off` there is no profile at
    all.

    Before any command starts it can raise what ensure_tmp raises:
    RuntimeError for a tmp root that is not this user's with mode 0700, and
    OSError for a temporary folder that cannot be made. Neither is the
    item's fault (the build's prepare turns the first into a refusal).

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
    if os.path.realpath(where) not in (os.path.realpath(p["repo"]),
                                       os.path.realpath(p["verify"])):
        raise ValueError("set-up commands run in the item's repo/ or verify/ only")
    tmp = ensure_tmp(backlog_path, item_id)
    env = fexec.command_env(p["dir"], tmp=tmp)          # makes home/
    profile = None
    if cfg["stages"]["verify"]["sandbox"] == "on":
        profile = Path(log).parent / PROFILE_NAME
        if _inside(profile, p["dir"]) or _inside(profile, tmp):
            raise ValueError("the set-up profile must not be written where a command can write")
        text = fexec.profile([where, p["home"], tmp],
                             fexec.hidden(_real_home(),
                                          [*cfg["stages"]["verify"]["hide"], *hide]),
                             network=True)
        profile.write_text(text, encoding="utf-8")
    for command in commands:
        left = deadline - time.monotonic()
        if left <= 0:
            return {"name": command["name"], "exit": None, "seconds": 0, "tail": "",
                    "timedOut": True}
        try:
            done = fexec.run(command["run"], cwd=where, env=env,
                             timeout=min(float(command["timeoutSeconds"]), left), log=log,
                             mark=mark, profile=profile, on_start=on_start,
                             on_heartbeat=on_heartbeat, heartbeat_seconds=heartbeat_seconds)
        except OSError as e:
            return {"name": command["name"], "exit": None, "seconds": 0,
                    "tail": fgit.clean(f"could not be started: {e}"), "timedOut": False}
        if done["exit"] != 0:
            return {"name": command["name"], "exit": done["exit"], "seconds": done["seconds"],
                    "tail": done["tail"], "timedOut": done["timedOut"]}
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
    if st is not None and (not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid()):
        raise RuntimeError(f"refusing to use {fgit.clean(str(project))}: it must be a folder "
                           "(not a link) owned by this user")
    folder = store.item_work_dir(backlog_path, item_id)
    if not folder.exists() and not folder.is_symlink():
        return False
    if folder.is_symlink() or not folder.is_dir() \
            or os.path.realpath(folder.parent) != os.path.realpath(project) \
            or os.path.realpath(folder) != os.path.join(os.path.realpath(project), item_id):
        raise RuntimeError(f"refusing to use {fgit.clean(str(folder))}: it is not a work "
                           "folder directly under the project's work root")
    return True


def remove(backlog_path, item_id) -> bool:
    """Remove the item's work folder and its temporary folder, read-only
    files included. False when there was neither.

    Refuses (RuntimeError) before removing anything in a test process that
    named no work root or tmp root, and for a work folder or project folder
    that is not a real folder where it should be (a link to elsewhere, say).
    A tmp root that is not this user's with mode 0700, or a temporary folder
    that cannot be removed, does not keep the work folder: that goes first,
    and the problem is raised afterwards (RuntimeError or OSError)."""
    present = _check_item_dir(backlog_path, item_id)
    try:
        removed, problem = _remove_tmp(backlog_path, item_id), None
    except (RuntimeError, OSError) as e:     # reported once the work folder is gone
        removed, problem = False, e
    if present:
        _rmtree(store.item_work_dir(backlog_path, item_id))
    if problem is not None:
        raise problem
    return present or removed


def orphans(backlog_path, data) -> list:
    """The ids of this project's work folders that no item claims, sorted.
    Nothing in a test process that named no work root or tmp root."""
    if _escaped():
        return []
    project = _project_dir(backlog_path)
    if not project.is_dir():
        return []
    claimed = {item.get("id") for item in data.get("items", []) if claims(item)}
    return sorted(entry.name for entry in project.iterdir()
                  if core.ID_RE.fullmatch(entry.name) and entry.name not in claimed)


def sweep(backlog_path, data, problems=None) -> list:
    """Remove every orphan's work folder; return the ids removed. A folder
    remove refuses, or cannot remove, is left and the rest still go; given
    a list as `problems`, each such folder is appended to it as {"id",
    "reason"} (one clean line), for the caller's event. So is an orphan
    whose work folder went but whose temporary folder did not (a tmp root
    that is not this user's, say): it is not among the ids returned."""
    removed = []
    for item_id in orphans(backlog_path, data):
        try:
            if remove(backlog_path, item_id):
                removed.append(item_id)
        except (RuntimeError, OSError) as e:
            if problems is not None:         # left for the operator; the rest still go
                problems.append({"id": item_id, "reason": fgit.clean(str(e))})
    return removed
