# skills/new-product-backlog/scripts/factory_build.py
"""The build stage: the first stage whose run writes code. Pure stdlib.

A build runs `claude -p` in the item's private clone (factory_workspace),
with six tools, mode dontAsk, and a settings block pinned by a test to the
one measured on 2026-12-20 (Claude Code's own sandbox, the two
block...OutsideWorkingDirectories settings, an allow rule for the clone
only, deny rules, and the PreToolUse hook factory_hooks/no_push.py). The
commit author comes from the main repository's identity.

  prepare   (code, before the run) the checks that refuse a tick (no
            verification command, a work folder under .claude or a
            temporary root that cannot be used, no sandbox, a fetch that
            fails, project settings a build cannot run beside, a copy that
            cannot be made, a set-up command that fails on the base), then
            a fresh work folder on the fetched base, every time, and the
            set-up commands;
  spec      the run: model and limits by the item's level, the settings
            block, the author, the copy of input.json inside the clone;
  input     the item, its decisions and assumptions, triage's facts, the
            verification commands, the protected patterns, the branch and
            base, any evidence from an earlier attempt;
  validate  the model's claim decides nothing. The branch is collected
            from the clone into the main repository (the one git contact
            with a used clone), made one commit on the base, and every
            question about the change is answered there: commits on top of
            the base, protected paths, version fields; then the facts are
            written to the run folder as build.json;
  next      (inside the write lock: no git, no slow work) built goes to
            verify with its build record, blocked to decide with a card.

`back` is how verify, review and merge send an item back to build, and
`started` says whether the build has started (decision 14).

Registered as factory_stages.STAGES["build"] when this module loads, which
factory_stages does at its end. This module must not import factory.py at
load (factory.py imports factory_stages); prepare takes NotNow from it at
call time.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import posixpath
import re
import shlex
import shutil
import sys
import time
import unicodedata
import uuid
from datetime import timedelta
from pathlib import Path

import core
import factory_store as store
import prioritize
import factory_stages as stages     # first of the factory's modules: it loads the rest in order
import factory_doors as doors
import factory_exec as fexec
import factory_git as fgit
import factory_runner
import factory_workspace as ws

TOOLS = "Bash,Edit,Write,Read,Glob,Grep"
PROTECTED = (".factory/**", ".claude/**", "**/.claude/**", "CLAUDE.md", "**/CLAUDE.md",
             "CLAUDE.local.md", "**/CLAUDE.local.md", "AGENTS.md", "**/AGENTS.md", ".mcp.json",
             ".github/**", ".gitlab-ci.yml", ".circleci/**", "Jenkinsfile",
             "azure-pipelines.yml", "bitbucket-pipelines.yml", ".gitmodules", ".gitattributes",
             "**/.gitattributes", ".husky/**", ".githooks/**")
# File names matched in any case (Package.JSON is package.json).
VERSION_FILES = ("package.json", "pyproject.toml", "Cargo.toml", "setup.py", "setup.cfg",
                 "plugin.json", "marketplace.json", "VERSION", "version.txt")
VERSION_NAMES = ("version", "version.txt")          # any change to these is a version change
_VERSION_FILES = frozenset(name.lower() for name in VERSION_FILES)
# Searched anywhere in a changed line of a manifest: a one-line package.json,
# setup(version=...) and a dependency's { version = ... } all count.
VERSION_LINE = re.compile(r"""(?i)["']?\bversion["']?\s*[:=]""")
# git's global options before its subcommand: -C <path>, -c <name>=<value>,
# --git-dir <path> and the other five that may take their value apart, and
# any other -x, --x or --x=<value>. At most twelve; a value never starts
# with "-" and is never the word git alone. Those three bounds keep the
# pattern linear in practice: a megabyte with ten thousand git words is
# judged in a few hundredths of a second (a test holds it under half a
# second). Without the last, "git -c git -c git ..." took ten times longer.
_ARG = r"(?!git\s)[^\s-]\S*"
_GIT_OPTIONS = (r"(?:\s+(?:-[Cc]\s+" + _ARG
                + r"|--(?:git-dir|work-tree|namespace|super-prefix|config-env|attr-source)\s+"
                + _ARG + r"|-[-\w]+(?:=\S*)?)){0,12}")
# What may follow them: a push (send-pack and http-push push too), a change
# of a remote, git config naming a remote's key, and -c or --config-env
# setting one.
_PUSH = r"(?:push|send-pack|http-push)\b"
_REMOTE = r"remote(?:\s+-[-\w]+){0,4}\s+(?:add|set-url|rename|remove|rm)\b"
_CONFIG = (r"config(?:\s+(?:set|unset|get|list|edit|rename-section|remove-section)\b)?"
           r"(?:\s+(?:-f|--file|--blob|--type|--default|--comment|--value)\s+" + _ARG
           + r"|\s+-[-\w]+(?:=\S*)?){0,12}\s+[\"']?remote\.")
_SET_REMOTE = r"(?:-c\s*|--config-env(?:=|\s+))[\"']?remote\."
# Searched in a shell command. factory_hooks/no_push.py holds the same list
# (a test keeps them equal). The first names git's subcommand after git's
# own options, so `git log --grep push` and `git stash push` pass and
# `git -C . push` does not; the second is gh. Quoting gets round them
# (`git "push"`): what stops a push is the clone having no remote, the
# settings' deny rules and the sandbox's network list, not these.
PUSH_PATTERNS = (
    r"\bgit(?:-" + _PUSH + r"|\b" + _GIT_OPTIONS + r"\s+(?:"
    + "|".join((_PUSH, _REMOTE, _CONFIG, _SET_REMOTE)) + "))",
    r"(^|[\s;&|(])gh\s",
)
_PUSH_RES = tuple(re.compile(p) for p in PUSH_PATTERNS)
HOOK_PATH = Path(__file__).resolve().parent / "factory_hooks" / "no_push.py"
# The measured block's denyRead; the command sandbox's hidden list and the
# items' temporary root follow it (settings).
MEASURED_DENY_READ = ("~/.config/gh", "~/.ssh", "~/.netrc")
# The keys of a project's committed .claude/settings.json a build runs
# beside. A build loads the project's settings (--setting-sources project),
# merged with its own block, and those could add a hook, an allow rule, an
# environment variable or a helper command that runs outside the sandbox.
# Each key here only changes text or takes a permission away:
#   $schema              a link for editors; Claude Code ignores it.
#   includeCoAuthoredBy  whether a commit message carries a trailer.
#   attribution          the trailer's text in commits and pull requests.
#   permissions          only with deny and ask: a deny takes a tool away, and
#                        under dontAsk an ask is a refusal too.
# Everything else is refused until a run that leaves the project's settings
# out has been measured.
SETTINGS_HARMLESS = ("$schema", "includeCoAuthoredBy", "attribution", "permissions")
SETTINGS_PERMISSIONS = ("deny", "ask")
SETTINGS_PATH = ".claude/settings.json"
SETTINGS_MAX = 65536            # bytes read of it at most
HISTORY_GROWTH_MAX = 500 * 1024 * 1024   # bytes repo/.git may grow by during a build
FALLBACK_NAME = "backlog-factory"
FALLBACK_EMAIL = "factory@localhost"
SETUP_FAILURE_MINUTES = 60      # a set-up that failed on a base is not tried again sooner
HEARTBEAT_SECONDS = ws.SETUP_HEARTBEAT_SECONDS
NAMED_MAX = 5                   # paths named in one problem
PROFILE_PATH = ".claude/backlog-helpers.yml"
SKILL_PATH = ".claude/skills/pr-from-backlog/SKILL.md"
INPUT_COPY = (".factory", "input.json")
FACTS_FILE = "build.json"
FACT_KEYS = ("branch", "base", "head", "files", "lines", "classes", "door", "testsChanged",
             "triedToPush", "denials")
DETAIL_MAX = 200


# ------------------------------------------------------------- the level ----

def level(item, cfg) -> str:
    """The item's build level: triage's complexity (moderate when there is
    none), raised one step when the triage record holds a door."""
    triage = (item.get("factory") or {}).get("triage")
    triage = triage if isinstance(triage, dict) else {}
    found = triage.get("complexity")
    if found not in core.COMPLEXITIES:
        found = "moderate"
    if triage.get("door"):
        found = core.COMPLEXITIES[min(core.COMPLEXITIES.index(found) + 1,
                                      len(core.COMPLEXITIES) - 1)]
    return found


# ----------------------------------------------------------- the patterns ----

def protected_patterns(cfg, backlog_path, root) -> list:
    """PROTECTED, the backlog's folder relative to `root` with /**, then the
    project's own list. When the backlog sits at the root (protecting
    "everything" would refuse every build): the backlog file, factory/**,
    and every file of prioritize.owned_paths() instead of the folder."""
    out = list(PROTECTED)
    folder = stages.backlog_folder(root, backlog_path)
    if folder:
        out.append(folder + "/**")
    else:
        try:
            top = Path(root).resolve()
            at_root = Path(backlog_path).resolve().parent == top
        except OSError:
            at_root = False
        if at_root:
            found = [Path(backlog_path), "factory/**"] + list(prioritize.owned_paths(backlog_path))
            for path in found:
                if isinstance(path, Path):
                    try:
                        path = path.resolve().relative_to(top).as_posix()
                    except (OSError, ValueError):
                        continue
                if path not in out:
                    out.append(path)
    out.extend(cfg.get("protected") or [])
    return out


def _protected(path, patterns) -> bool:
    return any(doors.path_matches(pattern, path) for pattern in patterns)


def version_changes(root, base, head, changed) -> list:
    """The changed paths (a rename's old name too) that change a version: a
    file named VERSION or version.txt, or a manifest of VERSION_FILES with a
    changed line that sets a version, or whose diff was too long to read
    whole (factory_git.changed_lines_cut). Names in any case. Sorted."""
    found = []
    for entry in changed:
        for path in (entry.get("path"), entry.get("old")):
            if not path or path in found:
                continue
            name = posixpath.basename(path).lower()
            if name in VERSION_NAMES:
                found.append(path)
            elif name in _VERSION_FILES:
                lines, cut = fgit.changed_lines_cut(root, base, head, path)
                if cut or any(VERSION_LINE.search(line[1:]) for line in lines):
                    found.append(path)
    return sorted(found)


def tried_to_push(denials) -> bool:
    """Whether a denied call's command matches PUSH_PATTERNS."""
    return any(isinstance(d, dict) and isinstance(d.get("command"), str)
               and any(p.search(d["command"]) for p in _PUSH_RES)
               for d in denials or [])


def path_class(path, cfg) -> str:
    """The auto-merge class of `path`. A stand-in until the merge stage
    (factory_merge.path_class) exists: every path is `other`."""
    return "other"


# ---------------------------------------------------------- the settings ----

def _others(folder, mine) -> list:
    """The paths of the entries directly under `folder` but `mine`, sorted;
    none when it cannot be listed."""
    try:
        with os.scandir(folder) as found:
            names = sorted(entry.name for entry in found)
    except OSError:
        return []
    return [os.path.join(folder, name) for name in names if name != mine]


def settings(repo, cfg, hook_command) -> dict:
    """The settings block of a build run in the clone `repo`, as measured
    (sp5-measure/settings2.json), with `R` the clone's real path. denyRead is
    the measured three, then factory_exec's hidden list in the same ~/ form,
    then the real path of the items' temporary root (other items' temporary
    files are there), then the item's own verify/ and home/, every other
    entry of this project's folder in the work root (other items' folders),
    and every other project's folder in the work root. Those last are the
    entries there when the block is built: a folder that appears later (an
    item that starts while this build runs) is not covered. The item folder
    is the clone's parent, the project folder its parent, the work root
    theirs. denyWrite is the measured three, then the temporary root.

    What keeps a build out of the rest of its work folder (meta.json,
    verify/, home/) and out of other items' folders: Bash runs in the
    sandbox, which writes only the working folder (the clone) and its own
    temporary folder, and the file tools are held to the working folder by
    blockWritesOutsideWorkingDirectories; the one allow rule names the
    clone, and nothing adds a directory."""
    real = os.path.realpath(os.fspath(repo))
    tmp = os.path.realpath(store.tmp_root())
    item = os.path.dirname(real)
    project = os.path.dirname(item)
    work = os.path.dirname(project)
    deny_read = list(MEASURED_DENY_READ)
    for rel in fexec.HIDDEN:
        deny_read.append("~/" + rel)
    deny_read += [tmp, os.path.join(item, "verify"), os.path.join(item, "home")]
    deny_read += _others(project, os.path.basename(item))
    deny_read += _others(work, os.path.basename(project))
    deny_read = list(dict.fromkeys(deny_read))
    return {
        "permissions": {
            "defaultMode": "dontAsk",
            "disableBypassPermissionsMode": "disable",
            "blockReadsOutsideWorkingDirectories": True,
            "blockWritesOutsideWorkingDirectories": True,
            "allow": [f"Edit(/{real}/**)", f"Read(/{real}/**)"],
            "deny": ["Bash(git push *)", "Bash(gh *)", "WebFetch", "WebSearch",
                     f"Edit(/{real}/.claude/**)"],
        },
        "sandbox": {
            "enabled": True,
            "failIfUnavailable": True,
            "autoAllowBashIfSandboxed": True,
            "allowUnsandboxedCommands": False,
            "excludedCommands": [],
            "filesystem": {
                "denyWrite": [f"{real}/.claude", f"{real}/.git/hooks", f"{real}/.git/config",
                              tmp],
                "denyRead": deny_read,
            },
            "network": {"allowedDomains": list(cfg["stages"]["build"]["network"])},
        },
        "hooks": {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command",
                                                             "command": hook_command}]}]},
    }


def hook_command() -> str:
    """The hook's command line: the Python that runs the launcher, -I, and
    the hook's path, each quoted for the shell."""
    return " ".join(shlex.quote(part) for part in (sys.executable, "-I", str(HOOK_PATH)))


# -------------------------------------------------------------- the schema ----

def _text(most: int) -> dict:
    return {"type": "string", "minLength": 1, "maxLength": most}


def _object(properties: dict, required: list) -> dict:
    return {"type": "object", "additionalProperties": False, "required": required,
            "properties": properties}


BUILD_SCHEMA = _object({
    "outcome": {"type": "string", "enum": list(core.BUILD_OUTCOMES)},
    "summary": _text(core.SUMMARY_MAX),
    "choices": {"type": "array", "maxItems": core.CHOICES_MAX, "items": _object(
        {"question": _text(core.QUESTION_MAX), "choice": _text(core.CHOICE_MAX),
         "why": _text(core.WHY_MAX)}, ["question", "choice", "why"])},
    "checks": {"type": "array", "maxItems": core.CHECKS_MAX, "items": _object(
        {"command": _text(core.COMMAND_MAX), "passed": {"type": "boolean"}},
        ["command", "passed"])},
    "followUps": {"type": "array", "maxItems": core.FOLLOW_UPS_MAX,
                  "items": _text(core.FOLLOW_UP_MAX)},
    "blocked": _object({"question": _text(core.BLOCKED_QUESTION_MAX),
                        "tried": _text(core.BLOCKED_TRIED_MAX)}, ["question", "tried"]),
}, ["outcome", "summary"])


def _is_text(value, most) -> bool:
    return isinstance(value, str) and 1 <= len(value) <= most


def _records_problems(value, name, most, keys) -> list:
    """`value` is a list of at most `most` objects with exactly `keys`
    (key -> a text limit, or bool)."""
    if not (isinstance(value, list) and len(value) <= most):
        return [f"{name}: must be a list of at most {most}"]
    problems = []
    for n, record in enumerate(value):
        if not (isinstance(record, dict) and set(record) == set(keys)):
            problems.append(f"{name}[{n}]: must have exactly " + ", ".join(keys))
            continue
        for key, limit in keys.items():
            ok = (isinstance(record[key], bool) if limit is bool
                  else _is_text(record[key], limit))
            if not ok:
                problems.append(f"{name}[{n}].{key}: must be "
                                + ("true or false" if limit is bool
                                   else f"a text of 1 to {limit} characters"))
    return problems


def _result_problems(result) -> list:
    """The result's shape and limits, and blocked going with its outcome."""
    if not isinstance(result, dict):
        return ["the result must be an object"]
    problems = [f"{key}: is not a field of the result" for key in result
                if key not in BUILD_SCHEMA["properties"]]
    if result.get("outcome") not in core.BUILD_OUTCOMES:
        problems.append("outcome: must be one of " + ", ".join(core.BUILD_OUTCOMES))
    if not _is_text(result.get("summary"), core.SUMMARY_MAX):
        problems.append(f"summary: must be a text of 1 to {core.SUMMARY_MAX} characters")
    if "choices" in result:
        problems += _records_problems(result["choices"], "choices", core.CHOICES_MAX,
                                      {"question": core.QUESTION_MAX,
                                       "choice": core.CHOICE_MAX, "why": core.WHY_MAX})
    if "checks" in result:
        problems += _records_problems(result["checks"], "checks", core.CHECKS_MAX,
                                      {"command": core.COMMAND_MAX, "passed": bool})
    if "followUps" in result:
        ups = result["followUps"]
        if not (isinstance(ups, list) and len(ups) <= core.FOLLOW_UPS_MAX
                and all(_is_text(u, core.FOLLOW_UP_MAX) for u in ups)):
            problems.append(f"followUps: must be at most {core.FOLLOW_UPS_MAX} texts of 1 to "
                            f"{core.FOLLOW_UP_MAX} characters")
    if "blocked" in result:
        problems += [p.replace("blocked[0]", "blocked") for p in _records_problems(
            [result["blocked"]], "blocked", 1,
            {"question": core.BLOCKED_QUESTION_MAX, "tried": core.BLOCKED_TRIED_MAX})]
    if result.get("outcome") == "built" and "blocked" in result:
        problems.append("blocked: is only for an outcome of blocked")
    if result.get("outcome") == "blocked" and "blocked" not in result:
        problems.append("blocked: is required when the outcome is blocked")
    return problems


# ---------------------------------------------------------------- the spec ----

def author(root) -> dict:
    """The four commit-author variables from the main repository's user.name
    and user.email. A value missing, or one the runner would refuse
    (factory_runner.env_problem), is replaced by FALLBACK_NAME or
    FALLBACK_EMAIL, so a strange git name never fails the item."""
    found = fgit.identity(root) or {}

    def safe(key, value, fallback):
        if not isinstance(value, str) or factory_runner.env_problem(
                {"extraEnv": {key: value}}) is not None:
            return fallback
        return value

    name, email = found.get("name"), found.get("email")
    return {"GIT_AUTHOR_NAME": safe("GIT_AUTHOR_NAME", name, FALLBACK_NAME),
            "GIT_AUTHOR_EMAIL": safe("GIT_AUTHOR_EMAIL", email, FALLBACK_EMAIL),
            "GIT_COMMITTER_NAME": safe("GIT_COMMITTER_NAME", name, FALLBACK_NAME),
            "GIT_COMMITTER_EMAIL": safe("GIT_COMMITTER_EMAIL", email, FALLBACK_EMAIL)}


def build_spec(item, cfg, result_path, ctx) -> dict:
    backlog = ctx["backlog_path"]
    repo = os.path.realpath(ws.paths(backlog, item["id"])["repo"])
    limits = cfg["stages"]["build"]["byComplexity"][level(item, cfg)]
    copy_path = os.path.join(repo, *INPUT_COPY)
    spec = {"prompt": stages.prompt("build").replace("{input}", copy_path)}
    spec.update({key: limits[key] for key in stages.RUN_SETTINGS})
    spec.update(tools=TOOLS, noSkills=True, permissionMode="dontAsk", cwd=repo,
                settingsJson=settings(repo, cfg, hook_command()),
                extraEnv=author(stages.project_root(backlog)), jsonSchema=BUILD_SCHEMA,
                inputCopy=copy_path)
    return spec


# ---------------------------------------------------------------- prepare ----

def _one_line(text) -> str:
    return fgit.clean(text, DETAIL_MAX)


def setup_digest(cfg) -> str:
    """A digest of what a set-up runs: the commands and the sandbox mode."""
    what = {"setup": cfg["workspace"]["setup"], "sandbox": cfg["stages"]["verify"]["sandbox"]}
    return hashlib.sha256(json.dumps(what, sort_keys=True).encode()).hexdigest()[:16]


def _remembered(backlog_path, item_id, base, ran, now):
    """The set-up failure meta.json remembers for `base` and the same set-up
    (`ran`, setup_digest), when it is less than SETUP_FAILURE_MINUTES old,
    else None."""
    meta = ws.read_meta(backlog_path, item_id) or {}
    record = meta.get("setupFailed")
    if not (isinstance(record, dict) and record.get("base") == base
            and record.get("ran") == ran
            and all(isinstance(record.get(k), str) for k in ("at", "name", "line"))):
        return None
    try:
        age = now - store.parse_iso(record["at"])
    except ValueError:
        return None
    return record if timedelta(0) <= age < timedelta(minutes=SETUP_FAILURE_MINUTES) else None


def _failure_line(failed) -> str:
    """What a failed set-up command said, in one line: its output's last
    line, else how it ended."""
    if failed.get("timedOut"):
        return "it passed its time limit"
    lines = [ln.strip() for ln in (failed.get("tail") or "").splitlines() if ln.strip()]
    if lines:
        return _one_line(lines[-1])
    return f"it exited {failed.get('exit')}"


def git_bytes(folder):
    """The bytes of the files under `folder` (a clone's .git), walked with
    os.scandir and no git, following no link; None when `folder` is not a
    real folder. An entry that cannot be read counts for nothing."""
    try:
        if not os.path.isdir(folder) or os.path.islink(folder):
            return None
    except OSError:
        return None
    total, stack = 0, [os.fspath(folder)]
    while stack:
        try:
            with os.scandir(stack.pop()) as found:
                for entry in found:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        else:
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def note_history(backlog_path, item_id, repo) -> None:
    """Record the size of `repo`/.git in meta.json as "gitBytes"."""
    meta = ws.read_meta(backlog_path, item_id) or {}
    meta["gitBytes"] = git_bytes(Path(repo) / ".git") or 0
    store.write_json(ws.paths(backlog_path, item_id)["meta"], meta)


def settings_problem(root, base):
    """Why the project's .claude/settings.json at `base` keeps a build from
    running beside it, or None (no such file, or only SETTINGS_HARMLESS)."""
    what = f"the project's {SETTINGS_PATH}"
    data = fgit.show(root, base, SETTINGS_PATH, SETTINGS_MAX)
    if data is None:
        if fgit.exists_in(root, base, SETTINGS_PATH):
            return f"{what} is not a file of at most {SETTINGS_MAX} bytes"
        return None
    try:
        found = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        found = None
    if not isinstance(found, dict):
        return f"{what} is not a JSON object"
    named = []
    for key, value in found.items():
        if key not in SETTINGS_HARMLESS:
            named.append(key)
        elif key == "permissions":
            if not isinstance(value, dict):
                named.append(key)
            else:
                named += [f"{key}.{sub}" for sub in value if sub not in SETTINGS_PERMISSIONS]
    if not named:
        return None
    shown = [store.one_line(name, 80) for name in sorted(named)]
    return f"{what} sets {_named(shown)}; a build cannot run beside them"


def build_prepare(item, cfg, ctx) -> None:
    """Refuse the tick (factory.NotNow, never an attempt) when the build
    cannot start now; else make the item's work folder afresh on the
    fetched base and run the set-up commands there.

    The set-up commands' log and profile go in ctx["runDir"], outside the
    work folder. Whatever leaves here by an exception (a refusal, a stop or
    a SIGTERM through ctx["check"], a failure) removes the run folder this
    made first, so a refused tick leaves none. ctx["check"] is called before
    the fetch, before the copy is made and after it (and is the set-up's
    heartbeat); what it raises passes.

    The project's committed .claude/settings.json is read at the base, in
    the main repository: anything in it but SETTINGS_HARMLESS refuses the
    tick ("settings"). A copy that moved or came empty is "fetch"; any other
    failure to make the work folder is "workspace". The size of the copy's
    .git is recorded in meta.json ("gitBytes", note_history) for validate.

    A set-up that failed on a base is remembered in meta.json ("setupFailed":
    {"base", "at", "name", "line", "ran"}, beside repo/; make rewrites the
    file) and refused again at once, without a clone, while the base and
    what the set-up runs (setup_digest) are the same and the failure is less
    than an hour old."""
    import factory                      # at call time: factory imports this module's registry
    NotNow = factory.NotNow
    backlog, root, now = ctx["backlog_path"], ctx["root"], ctx["now"]
    if not cfg["stages"]["verify"]["commands"]:
        raise NotNow("verify", "no verification command is set (stages.verify.commands)")
    p = ws.paths(backlog, item["id"])
    if ws.under_claude(p["dir"]):
        raise NotNow("workspace", "the work folder is under a .claude folder, where Claude "
                                  "Code refuses a build's writes")
    problem = fexec.sandbox_problem()
    if problem is not None:
        raise NotNow("sandbox", _one_line(problem))
    ctx["check"]()
    try:
        base = fgit.fetch_base(root, cfg["git"]["remote"], cfg["git"]["branch"])
    except fgit.GitError as e:
        raise NotNow("fetch", e.text or e.kind) from None
    problem = settings_problem(root, base)
    if problem is not None:
        raise NotNow("settings", problem)
    ran = setup_digest(cfg)
    remembered = _remembered(backlog, item["id"], base, ran, now)
    if remembered is not None:
        raise NotNow("setup", f"{remembered['name']} failed: {remembered['line']}")
    ctx["check"]()
    run_dir = Path(ctx["runDir"])
    made_here = not run_dir.exists()
    ready = False
    try:                                # never an except BaseException: Terminated passes
        try:
            ws.ensure_tmp(backlog, item["id"])
            made = ws.make(backlog, item, base, cfg)
        except (ws.CopyMoved, ws.CopyEmpty) as e:    # the base moved: the next tick tries again
            raise NotNow("fetch", e.text or e.kind) from None
        except fgit.GitError as e:      # a grafts file, a disk that is full
            raise NotNow("workspace", e.text or e.kind) from None
        except (RuntimeError, OSError) as e:     # a temporary root another user made, say
            raise NotNow("workspace", _one_line(e)) from None
        note_history(backlog, item["id"], made["repo"])
        ctx["check"]()
        wanted = (ctx.get("spec") or {}).get("cwd")
        if wanted is not None and os.path.realpath(wanted) != os.path.realpath(made["repo"]):
            raise ValueError("the spec's working folder is not this item's clone")
        commands = cfg["workspace"]["setup"]
        if commands:
            run_dir.mkdir(parents=True, exist_ok=True)
            try:
                failed = ws.setup(backlog, item["id"], cfg, made["repo"], run_dir / "setup.log",
                                  uuid.uuid4().hex,
                                  time.monotonic() + sum(c["timeoutSeconds"] for c in commands),
                                  on_heartbeat=ctx["check"], heartbeat_seconds=HEARTBEAT_SECONDS)
            except RuntimeError as e:
                raise NotNow("workspace", _one_line(e)) from None
            if failed is not None:
                line = _failure_line(failed)
                meta = ws.read_meta(backlog, item["id"]) or {}
                meta["setupFailed"] = {"base": base, "at": store.iso(now),
                                       "name": failed["name"], "line": line, "ran": ran}
                store.write_json(p["meta"], meta)
                raise NotNow("setup", f"{failed['name']} failed: {line}")
        ready = True
    finally:
        if not ready and made_here:
            shutil.rmtree(run_dir, ignore_errors=True)


# ------------------------------------------------------------------ input ----

def build_input(item, cfg, data, ctx) -> dict:
    """What the build run reads as input.json. The branch and base are the
    work folder's (meta.json, written by prepare's make). The profile and
    the project's build notes are named only when they exist at the base."""
    import factory_decisions as decisions
    backlog, root = ctx["backlog_path"], ctx["root"]
    meta = ws.read_meta(backlog, item["id"]) or {}
    branch, base = meta.get("branch"), meta.get("base")
    if not (isinstance(branch, str) and isinstance(base, str)):
        raise core.BacklogError("the item's work folder has no branch and base")
    obj = item.get("factory") or {}
    triage = obj.get("triage") if isinstance(obj.get("triage"), dict) else {}
    rework = obj.get("rework") if isinstance(obj.get("rework"), dict) else {}
    payload = {
        "item": {key: item.get(key) for key in ("id", "name", "description")},
        "decisions": [{"question": d["question"], "answer": decisions.answer_text(d)}
                      for d in obj.get("decisions") or []
                      if isinstance(d, dict) and "answer" in d],
        "assumptions": [{"question": a.get("question"), "answer": a.get("answer")}
                        for a in obj.get("assumptions") or [] if isinstance(a, dict)],
        "triage": {key: triage.get(key) for key in ("taskType", "complexity", "door")},
        "verify": [{"name": c["name"], "run": c["run"]}
                   for c in cfg["stages"]["verify"]["commands"]],
        "protected": protected_patterns(cfg, backlog, root),
        "branch": branch,
        "base": base,
        "evidence": rework.get("evidence"),
        "evidenceFrom": rework.get("from"),
        "profilePath": PROFILE_PATH if fgit.exists_in(root, base, PROFILE_PATH) else None,
        "skillPath": SKILL_PATH if fgit.exists_in(root, base, SKILL_PATH) else None,
    }
    payload.update(stages.previous_problem(item))
    return payload


# --------------------------------------------------------------- validate ----

def _run_file(backlog_path, run, name) -> dict:
    path = store.runs_dir(backlog_path) / run / name
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as e:
        raise core.BacklogError(f"could not read the run's {name}: {e}") from None
    if not isinstance(found, dict):
        raise core.BacklogError(f"the run's {name} is not an object")
    return found


def _named(paths) -> str:
    shown = ", ".join(store.one_line(p, 200) for p in paths[:NAMED_MAX])
    more = len(paths) - NAMED_MAX
    return shown + (f" and {more} more" if more > 0 else "")


def _door(changed, cfg):
    """{"name", "matched"} of the first door in force one of whose paths
    matches a changed path (a rename's old name too), else None."""
    names = [p for entry in changed for p in (entry["path"], entry.get("old")) if p]
    for door in doors.active(cfg):
        for pattern in door.get("paths") or []:
            for path in names:
                if doors.path_matches(pattern, path):
                    return {"name": str(door.get("name")),
                            "matched": store.one_line(f"path {path}", core.PATH_MAX)}
    return None


def _tests_changed(root, base, changed, patterns) -> list:
    """Each path under the test patterns that existed at the base and was
    modified, type-changed, deleted or renamed away. Sorted, at most
    core.TESTS_CHANGED_MAX."""
    found = set()
    for entry in changed:
        status = entry["status"]
        path = entry.get("old") if status == "R" else entry["path"] if status in "MTD" else None
        if path and any(doors.path_matches(p, path) for p in patterns) \
                and fgit.exists_in(root, base, path):
            found.add(path[:core.PATH_MAX])
    return sorted(found)[:core.TESTS_CHANGED_MAX]


def squash_message(item) -> str:
    """The kept commit's message, built by code from the row, never from the
    result: `<id>: <name>` as one line with no control or format character,
    cut to factory_git.SQUASH_MESSAGE_MAX characters."""
    return store.one_line(f"{item['id']}: {item.get('name') or ''}", fgit.SQUASH_MESSAGE_MAX)


def squash_author(root) -> dict:
    """{"name", "email"} for factory_git.squash: author()'s, each falling back
    to FALLBACK_NAME or FALLBACK_EMAIL when squash would refuse it (over 200
    characters, a control or format character)."""
    found = author(root)

    def fits(value):
        return (isinstance(value, str) and value.strip() and len(value) <= 200
                and not any(unicodedata.category(c) in ("Cc", "Cf") for c in value))

    name, email = found["GIT_AUTHOR_NAME"], found["GIT_AUTHOR_EMAIL"]
    return {"name": name if fits(name) else FALLBACK_NAME,
            "email": email if fits(email) else FALLBACK_EMAIL}


def build_validate(result, item, ctx) -> list:
    """Problems with a build's result. The branch and the base are read
    from the run folder's input.json, never from the work folder. For
    `built`, in this order: the clone's .git has not grown by more than
    HISTORY_GROWTH_MAX since prepare made it (walked without git); the
    branch is collected from the clone (the one git contact with it); it has
    a commit on top of the base, which is its ancestor; it is made one
    commit on the base (factory_git.squash: the build's tree, the factory's
    author, a message built from the row), so nothing else the build's
    history holds is kept; no changed path is protected; no version
    changes. Every git call after the collect runs in the main repository on
    the kept commit: no git is ever run in the used clone, and uncommitted
    work there counts for nothing. Then the facts are written to the run
    folder as build.json, its head the kept commit."""
    problems = _result_problems(result)
    if problems or result["outcome"] == "blocked":
        return problems
    backlog, root, cfg = ctx["backlog_path"], ctx["root"], ctx["cfg"]
    seen = _run_file(backlog, ctx["run"], "input.json")
    branch, base = seen.get("branch"), seen.get("base")
    p = ws.paths(backlog, item["id"])
    now_bytes = git_bytes(p["repo"] / ".git")
    if now_bytes is None:
        return ["the clone's .git is not a folder"]
    was = (ws.read_meta(backlog, item["id"]) or {}).get("gitBytes")
    was = was if isinstance(was, int) and not isinstance(was, bool) else 0
    if now_bytes - was > HISTORY_GROWTH_MAX:
        return ["the build's history is too large"]
    try:
        head = ws.collect(backlog, item, branch)
    except (fgit.GitError, ValueError, RuntimeError) as e:
        return [f"the branch {store.one_line(str(branch), 120)} could not be collected from the "
                f"clone: {_one_line(e)}"]
    if not fgit.is_ancestor(root, base, head):
        return [f"the base {base[:12]} is not its ancestor: the branch does not start from it"]
    if fgit.commit_count(root, base, head) < 1:
        return [f"the branch has no commit on top of the base {base[:12]}"]
    try:
        head = fgit.squash(root, base, head, branch, squash_message(item), squash_author(root))
    except ValueError as e:
        if str(e) == "no change":
            return ["the build changed nothing"]
        return [f"the branch could not be made one commit: {_one_line(e)}"]
    except fgit.GitError as e:
        return [f"the branch could not be made one commit: {e.text or e.kind}"]
    changed = fgit.changed(root, base, head)
    patterns = protected_patterns(cfg, backlog, root)
    hit = []
    for entry in changed:
        for path in (entry["path"], entry.get("old")):
            if path and path not in hit and _protected(path, patterns):
                hit.append(path)
    if hit:
        problems.append("the change touches protected paths: " + _named(hit))
    versions = version_changes(root, base, head, changed)
    if versions:
        problems.append("the change touches a version field or file: " + _named(versions))
    if problems:
        return problems
    denials = ctx.get("denials") or []
    sizes = fgit.sizes(root, base, head)
    facts = {"branch": branch, "base": base, "head": head, "files": sizes["files"],
             "lines": sizes["lines"],
             "classes": sorted({path_class(e["path"], cfg) for e in changed})[:core.CLASSES_MAX],
             "door": _door(changed, cfg),
             "testsChanged": _tests_changed(root, base, changed,
                                            cfg["stages"]["verify"]["testPaths"]),
             "triedToPush": tried_to_push(denials), "denials": len(denials)}
    store.write_json(store.runs_dir(backlog) / ctx["run"] / FACTS_FILE, facts)
    return []


# ------------------------------------------------------------------- next ----

def build_next(item, result, ctx) -> dict:
    """The item's next stage from a result that passed build_validate. Runs
    inside core.write_lock: no git and no slow work. It reads only the
    run's build.json (what validate found), from the run folder ctx["run"]
    names."""
    now, cfg, run = ctx["now"], ctx["cfg"], ctx["run"]
    complexity = level(item, cfg)
    model = cfg["stages"]["build"]["byComplexity"][complexity]["model"]
    if result["outcome"] == "blocked":
        return {"stage": "decide",
                "factory": {"build": {"at": store.iso(now), "run": run, "outcome": "blocked",
                                      "model": model,
                                      "blocked": copy.deepcopy(result["blocked"])},
                            "review": {"since": store.iso(now), "reasons": ["build-blocked"]},
                            "verify": None, "reviewed": None},
                "events": [["build-blocked", {"run": run}]]}
    facts = _run_file(ctx["backlog_path"], run, FACTS_FILE)
    missing = [key for key in FACT_KEYS if key not in facts]
    if missing:
        raise core.BacklogError("the run's build.json lacks " + ", ".join(missing))
    record = {"at": store.iso(now), "run": run, "outcome": "built", "model": model,
              "complexity": complexity}
    record.update({key: facts[key] for key in ("branch", "base", "head", "files", "lines",
                                                "classes")})
    record["summary"] = result["summary"]
    for key in ("choices", "checks", "followUps"):
        if key in result:
            record[key] = copy.deepcopy(result[key])
    record.update({key: copy.deepcopy(facts[key])
                   for key in ("door", "testsChanged", "triedToPush", "denials")})
    return {"stage": "verify",
            "factory": {"build": record, "verify": None, "reviewed": None},
            "events": [["built", {"run": run, "head": facts["head"], "files": facts["files"],
                                  "lines": facts["lines"], "door": facts["door"],
                                  "testsChanged": len(facts["testsChanged"]),
                                  "triedToPush": facts["triedToPush"]}]]}


# ---------------------------------------------------------- going back ----

def back(item, cfg, origin, evidence, now) -> dict:
    """The answer that sends an item back to build from `origin` (verify,
    review, merge) with `evidence`. Once rework.count has reached
    stages.build.maxRework the item is parked instead, with the evidence as
    the reason. The rework record counts the returns (the parking one too)
    and keeps the latest evidence, cut to core.EVIDENCE_MAX."""
    rework = (item.get("factory") or {}).get("rework")
    count = rework.get("count") if isinstance(rework, dict) else 0
    if not (isinstance(count, int) and not isinstance(count, bool) and count >= 0):
        count = 0
    text = evidence if isinstance(evidence, str) else str(evidence)
    record = {"count": min(count + 1, core.REWORK_MAX), "from": origin, "at": store.iso(now),
              "evidence": text[:core.EVIDENCE_MAX]}
    if count >= cfg["stages"]["build"]["maxRework"]:
        return {"park": f"{origin}: {store.one_line(text, 300)}", "factory": {"rework": record}}
    return {"stage": "build", "factory": {"rework": record},
            "events": [["sent-back-to-build", {"from": origin, "count": record["count"]}]]}


def started(item, backlog_path) -> bool:
    """Whether the item's build has started: the row carries a build or a
    rework record, or the item's work folder exists."""
    obj = item.get("factory") or {}
    return "build" in obj or "rework" in obj or ws.exists(backlog_path, item["id"])


stages.STAGES["build"] = {
    "context": True,
    "prepare": build_prepare,
    "spec": build_spec,
    "input": build_input,
    "result": "structured",
    "validate": build_validate,
    "next": build_next,
}
