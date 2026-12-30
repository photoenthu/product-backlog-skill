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
            a new attempt on the fetched base, every time (a copy under a
            fresh token the spec chose, factory_workspace.make), and the
            set-up commands;
  spec      the run: model and limits by the item's level, the settings
            block, the author, the copy of input.json inside the clone;
  input     the item, its decisions and assumptions, triage's facts, the
            verification commands, the protected patterns, the branch and
            base, any evidence from an earlier attempt;
  validate  the model's claim decides nothing. The attempt's folder is
            moved where no profile ever named (factory_workspace.hold), the
            branch is collected from it into the main repository (the one
            git contact with a used clone), made one commit on the base,
            and every
            question about the change is answered there: commits on top of
            the base, protected paths, version fields; then the facts are
            written to the run folder as build.json;
  next      (inside the write lock: no git, no slow work) built goes to
            verify with its build record, blocked to decide with a card.

`back` is how verify, review and merge send an item back to build, and
`started` says whether the build has started (decision 14).

Registered as factory_stages.STAGES["build"] when this module loads, which
factory_stages does at its end. Its shortcut (build_shortcut) replays a
conflicting pull request's commit onto the new base with no run. This
module must not import factory.py at load (factory.py imports
factory_stages); prepare takes NotNow from it at call time.
"""
from __future__ import annotations

import copy
import fnmatch
import hashlib
import json
import os
import posixpath
import re
import shlex
import shutil
import stat
import sys
import time
import unicodedata
import uuid
from datetime import timedelta
from pathlib import Path

try:                                    # Python 3.11 and later; 3.9 and 3.10 read lines
    import tomllib
except ImportError:                     # pragma: no cover - depends on the interpreter
    tomllib = None

import compat
import core
import factory_steps
import factory_store as store
import prioritize
import factory_stages as stages     # first of the factory's modules: it loads the rest in order
import factory_doors as doors
import factory_events as events
import factory_exec as fexec
import factory_git as fgit
import factory_noticed as noticed
import factory_risk
import factory_governor as governor
import factory_mock
import factory_runner
import factory_workspace as ws

TOOLS = "Bash,Edit,Write,Read,Glob,Grep"
# The full method (measured 2026-12-23 on MEASURED_CLI): the run that directs
# the work gets the Agent tool and four roles, written by code into the run
# folder for each run (roles). No role has the Agent tool. The built-in types
# a session of this CLI lists are denied by rule, each by name.
TOOLS_FULL = TOOLS + ",Agent"
BUILTIN_AGENT_TYPES = ("general-purpose", "Explore", "Plan", "claude", "statusline-setup",
                       "web-fetch")
_READ_ONLY = ("Read", "Grep", "Glob")
ROLES = {
    "explorer": {"tools": _READ_ONLY, "maxTurns": 60, "description": (
        "Reads only. Traces one surface or one question through the code and reports what "
        "it found, with paths.")},
    "architect": {"tools": _READ_ONLY, "maxTurns": 60, "description": (
        "Reads only. Reviews the build's spec against the code: correctness, failure modes, "
        "fit, and what the spec missed.")},
    "implementer": {"tools": tuple(TOOLS.split(",")), "maxTurns": 200, "description": (
        "Builds one task of the plan: the failing test first, then the code, then its "
        "commit.")},
    "reviewer": {"tools": _READ_ONLY, "maxTurns": 80, "description": (
        "Reads only. Reviews one task's change, or the whole change, against the spec, and "
        "reports findings. Changes nothing.")},
}
AGENTS_FOLDER = "build_agents"
LINES_MARK = "{maxInstructionLines}"
"""Where the build's text for the mode `edit` holds the config's bound on an
instruction edit (stages.build.maxInstructionLines). build_spec fills it. A
role's text holds no number: the directing run writes it into the task."""
FULL_ENV = {factory_runner.BACKGROUND_OFF_ENV: "1", factory_runner.SPAWN_DEPTH_ENV: "1"}
PROTECTED = (".factory/**", ".claude/**", "**/.claude/**", "CLAUDE.md", "**/CLAUDE.md",
             "CLAUDE.local.md", "**/CLAUDE.local.md", "AGENTS.md", "**/AGENTS.md", ".mcp.json",
             ".github/**", ".gitlab-ci.yml", ".circleci/**", "Jenkinsfile",
             "azure-pipelines.yml", "bitbucket-pipelines.yml", ".gitmodules", ".gitattributes",
             "**/.gitattributes", ".husky/**", ".githooks/**")
# File names matched in any case (Package.JSON is package.json).
VERSION_FILES = ("package.json", "pyproject.toml", "Cargo.toml", "setup.py", "setup.cfg",
                 "plugin.json", "marketplace.json", "VERSION", "version.txt")
VERSION_NAMES = ("version", "version.txt")          # any change to these is a version change
# The manifests whose version is read as a value, at the base and at the
# head, and the keys compared ("*" is each element of a list). The three of
# marketplace.json are this repository's own release rule.
JSON_VERSION_KEYS = {
    "package.json": (("version",),),
    "plugin.json": (("version",),),
    "marketplace.json": (("version",), ("metadata", "version"), ("plugins", "*", "version")),
}
TOML_VERSION_KEYS = {
    name: (("project", "version"), ("tool", "poetry", "version"), ("package", "version"),
           ("workspace", "package", "version"))
    for name in ("pyproject.toml", "cargo.toml")
}
LINE_MANIFESTS = ("setup.py", "setup.cfg")         # read as changed lines only
TOML_BY_LINES = " (read by lines: Python 3.11 or later reads it as TOML)"
MANIFEST_MAX = 1024 * 1024      # bytes of a manifest parsed at most; a larger one is read as lines
_MISSING = object()
# Searched anywhere in a changed line, where a manifest cannot be parsed
# (setup.py, setup.cfg, a file that is not valid JSON or TOML at either end,
# one over MANIFEST_MAX, TOML on a Python before 3.11).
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
# What may follow them: a push (send-pack, http-push and `subtree push` push
# too), a change of a remote, git config naming a remote's key, and -c or
# --config-env setting one, defining an alias (`git -c alias.p=push p`) or
# including another configuration file (include., includeIf.).
_PUSH = (r"(?:push|send-pack|http-push)\b|subtree(?:\s+\S+){0,6}?\s+push\b")
_REMOTE = r"remote(?:\s+-[-\w]+){0,4}\s+(?:add|set-url|rename|remove|rm)\b"
_CONFIG = (r"config(?:\s+(?:set|unset|get|list|edit|rename-section|remove-section)\b)?"
           r"(?:\s+(?:-f|--file|--blob|--type|--default|--comment|--value)\s+" + _ARG
           + r"|\s+-[-\w]+(?:=\S*)?){0,12}\s+[\"']?(?i:remote)\.")
# git reads a configuration key's section in any case (Alias.p is alias.p).
_SET_CONFIG = (r"(?:-c\s*|--config-env(?:=|\s+))[\"']?"
               r"(?i:remote|alias|include|includeif)\.")
# Searched in a shell command. factory_hooks/no_push.py holds the same list
# (a test keeps them equal). The first names git's subcommand after git's
# own options, so `git log --grep push` and `git stash push` pass and
# `git -C . push` does not; the second is gh as a word (after white space,
# a separator, a quote, `(`, a backquote or a path's `/`; before white
# space, a separator, a redirect, `)`, a backquote, a quote then a space,
# or the end), so `echo gh` is refused too: it cannot tell a mention from
# a call, and the build prompt says so; the third is git's
# configuration given through the environment (GIT_CONFIG_COUNT and its
# keys, GIT_CONFIG_PARAMETERS), which can define an alias or a remote.
# They still refuse a line that only mentions a push as git's subcommand
# (`grep -rn "git push" docs/`, a commit message, `git -c alias.st=status`):
# accepted, and each such refusal sets triedToPush. They do not see a
# configuration file named by GIT_CONFIG_GLOBAL, HOME or XDG_CONFIG_HOME, nor
# an alias written into another repository's config: accepted. Quoting gets round them (`git "push"`). What
# stops a push is the sandbox's network list (stages.build.network, set by
# the operator: a git host there is reachable), and for a plain `git push`
# the copy having no remote and the deny rule Bash(git push *); not these.
PUSH_PATTERNS = (
    r"\bgit(?:-(?:" + _PUSH + r")|(?:[\"'](?=\s)|\b)" + _GIT_OPTIONS + r"\s+(?:"
    + "|".join((_PUSH, _REMOTE, _CONFIG, _SET_CONFIG)) + "))",
    r"(?<![^\s;&|(`'\"/])gh(?=[\s`);|&<>]|[\"']\s|$)",
    r"\bGIT_CONFIG_(?:COUNT|PARAMETERS|KEY_\d+)\b",
)
_PUSH_RES = tuple(re.compile(p) for p in PUSH_PATTERNS)
# A Bash command that names launchctl as a word: the hook refuses it apart
# from a push (it does not set triedToPush). The same list is in the hook.
LAUNCHCTL_PATTERNS = (r"(?<![\w.-])launchctl(?![\w.-])",)
HOOK_PATH = Path(__file__).resolve().parent / "factory_hooks" / "no_push.py"
# The Claude Code release the build's sandbox facts were measured on (the
# settings block, the denials, the CLI's own git calls). factory doctor's
# sandbox line notes another; tests/fixtures/build_sandbox measures again.
MEASURED_CLI = "2.1.358"
# The measured block's denyRead; the command sandbox's hidden list and the
# items' temporary root follow it (settings).
MEASURED_DENY_READ = ("~/.config/gh", "~/.ssh", "~/.netrc")
# The entries of a copy's .git that nothing run in it may write: the hooks
# folder and the three files git reads configuration from (commondir names a
# folder whose config git reads). One list for the build's denyWrite and its
# Edit deny rules (settings), and the set-up's profile (SETUP_DENIED), so
# they cannot drift apart: a "folder" is denied with all it holds.
PROTECTED_GIT = (("hooks", "folder"), ("config", "file"), ("config.worktree", "file"),
                 ("commondir", "file"))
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
# Both are read when committed: whether --setting-sources project loads a
# tracked settings.local.json is unmeasured, so it is checked too.
SETTINGS_FILES = (SETTINGS_PATH, ".claude/settings.local.json")
_MODES = {"040000": "a folder", "100644": "a file", "100755": "a file",
          "120000": "a symbolic link", "160000": "a submodule"}
SETTINGS_MAX = 65536            # bytes read of it at most
# How a value of each allowed key must look (Claude Code's own kinds).
_SETTINGS_KINDS = {
    "$schema": lambda v: isinstance(v, str),
    "includeCoAuthoredBy": lambda v: isinstance(v, bool),
    "attribution": lambda v: isinstance(v, dict) and all(isinstance(x, str) for x in v.values()),
}
# The names the settings check reads; a name that equals one of them in
# another case or Unicode form would be read as it on a disk that ignores
# case (macOS's default), so it is refused.
_SETTINGS_NAMES = (".claude", "settings.json", "settings.local.json")
SETTINGS_EXIT = "or switch the build stage off"
HISTORY_GROWTH_MAX = 500 * 1024 * 1024   # bytes the copy's .git may grow by during a build
LINK_STEPS_MAX = 40             # links followed for one target, at most (as the kernel)
FALLBACK_NAME = "backlog-factory"
FALLBACK_EMAIL = "factory@localhost"
SETUP_FAILURE_MINUTES = 60      # a set-up that failed on a base is not tried again sooner
HEARTBEAT_SECONDS = ws.SETUP_HEARTBEAT_SECONDS
NAMED_MAX = 5                   # paths named in one problem
PROFILE_PATH = ".claude/backlog-helpers.yml"
SKILL_PATH = ".claude/skills/pr-from-backlog/SKILL.md"
INPUT_COPY = store.INPUT_COPY
FACTS_FILE = "build.json"
FACT_KEYS = ("branch", "base", "head", "files", "lines", "classes", "door", "testsChanged",
             "triedToPush", "denials")
DETAIL_MAX = 200
_COMMIT = re.compile(r"[0-9a-f]{40}")
CONTINUE_FROM = ("verify", "review", "operator")   # the returns a build continues from
CONFLICT_PREFIX = "the pull request conflicts with "    # the merge step's evidence for a conflict
MOVED_PREFIX = "nothing is wrong with the change, but the base branch has moved on since it was built: "
# Why a conflict's return parks an item: only after core.CONFLICTS_MAX earlier
# ones. A base that moved is not the build's fault, so maxRework never does.
CONFLICT_PARK = "the pull request conflicted with {branch} more than {most} times"
REPLAY_KEY = "replay"           # meta.json: the replay tried for the row's present return
REPLAY_SAME_BASE = "the base has not moved since the last build"
REPLAY_BRANCH_MOVED = "the item's branch no longer names the last build's commit"
REPLAY_NOT_FETCHED = "the last build's commit could not be fetched into the copy: {said}"
LAST_PATCH = ".factory/last.patch"      # in the copy, from its root: the last build's change
LAST_PATCH_MAX = 2 * 1024 * 1024        # bytes of it, at most
MOCK_PAGE = ".factory/mock.html"        # in the copy, from its root: the approved drawing's mock page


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


def method_of(item, cfg) -> str:
    """The item's build method, `direct` or `full`: its level's."""
    return cfg["stages"]["build"]["byComplexity"][level(item, cfg)]["method"]


def role_prompt(name, mode="notes", asked=False) -> str:
    """The text of factory_prompts/build_agents/<name>.md, filled for the
    instruction files' `mode` (stages.filled) and, with `asked`, saying that
    a sub-agent names a defect or gap it came across. Only the implementer's and the
    reviewer's texts hold a mark: the explorer and the architect change
    nothing and judge no finished change, so neither is told of the mode."""
    return stages.filled(f"{AGENTS_FOLDER}/{name}", mode, asked)


def roles(model, mode="notes", asked=False) -> dict:
    """The roles file of one full build: each of ROLES with its prompt for
    the instruction files' `mode`, its tools, its turn limit and the build's
    own `model`. A new object every time: the engine writes it into the run
    folder. The defaults give release 0.18.1's file, which is what the
    measuring kit asks for."""
    return {name: {"description": role["description"], "prompt": role_prompt(name, mode, asked),
                   "tools": list(role["tools"]), "model": model, "maxTurns": role["maxTurns"]}
            for name, role in ROLES.items()}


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


def _fold(path) -> str:
    """`path` as a disk that ignores case and Unicode form compares it
    (macOS's default): factory_store.fold_name, the one fold."""
    return store.fold_name(path)


def _parts(target) -> list:
    """A link target's components, in order (empty ones dropped)."""
    return [part for part in target.split("/") if part]


def _walk(link, targets, folded) -> tuple:
    """(visited, end) of the symbolic link `link`, resolved as the kernel
    does: one component at a time from the link's folder, a component that
    is a link replaced by its target where it is met (read from the folder
    reached so far), and ".." applied to the folder reached, never to the
    text. `visited` is every path looked up on the way (each folder, link
    and file named, links included), folded (_fold), in order and once
    each; `end` the path reached as written, "." for the repository's root,
    or None when the walk leaves the repository (an absolute target, or ".."
    above the root) or passes LINK_STEPS_MAX links (the kernel refuses
    that). `targets` maps each link to its target as text; `folded` each
    folded link path to the link (a component is found in any case)."""
    visited, seen = [], set()
    folder = [part for part in posixpath.dirname(link).split("/") if part]
    target = targets[link]
    if not target or target.startswith("/"):
        return visited, None
    todo = list(reversed(_parts(target)))
    steps = 1
    while todo:
        part = todo.pop()
        if part == ".":
            continue
        if part == "..":
            if not folder:
                return visited, None
            folder.pop()
            continue
        path = "/".join(folder + [part])
        key = _fold(path)
        if key not in seen:
            seen.add(key)
            visited.append(key)
        found = folded.get(key)
        if found is None:
            folder.append(part)
            continue
        if steps >= LINK_STEPS_MAX:
            return visited, None
        steps += 1
        target = targets[found]
        if not target or target.startswith("/"):
            return visited, None
        todo.extend(reversed(_parts(target)))
    return visited, ("/".join(folder) or ".")


def base_links(root, base, step=None) -> list:
    """[(link, visited, end)] for every symbolic link at `base` (_walk):
    `visited` every path looked up while resolving it, folded, and `end`
    where it leads as written ("." the root; None outside the repository,
    or past LINK_STEPS_MAX links). Changing, replacing or pointing elsewhere
    any visited path changes what the link reads. A loop is no refusal: it
    reads nothing, and its walk stops at the bound with everything visited
    kept. factory_git.GitError when the links cannot be read (more than
    factory_git.LINKS_MAX of them included). `step` (no argument), when
    given, is called first and returns the seconds left: each of the reads
    gets what is left of that when it starts."""
    targets = fgit.links(root, base) if step is None else fgit.links(
        root, base, deadline=_clock() + step())
    folded = {}
    for link in targets:
        folded.setdefault(_fold(link), link)
    out = []
    for link in targets:
        visited, end = _walk(link, targets, folded)
        out.append((link, visited, end))
    return out


def _under_protected(path, patterns) -> bool:
    """Whether some pattern can match a path strictly under `path` (as
    factory_doors.path_matches reads a pattern: fnmatch per segment, in any
    case and Unicode form, ** for any number of folders)."""
    parts = [s for s in _fold(posixpath.normpath(path)).split("/") if s]
    for pattern in patterns:
        if not isinstance(pattern, str):
            continue
        pat = [s for s in _fold(pattern).split("/") if s]
        seen = {}

        def walk(i, j):
            key = (i, j)
            if key not in seen:
                if j == len(parts):
                    seen[key] = i < len(pat)
                elif i == len(pat):
                    seen[key] = False
                elif pat[i] == "**":
                    seen[key] = walk(i + 1, j) or walk(i, j + 1)
                else:
                    try:
                        ok = fnmatch.fnmatchcase(parts[j], pat[i])
                    except (re.error, ValueError, TypeError):
                        ok = False
                    seen[key] = ok and walk(i + 1, j + 1)
            return seen[key]

        if walk(0, 0):
            return True
    return False


def linked_protected(root, base, changed, patterns, links=None, step=None) -> list:
    """The changed paths (a rename's old name too) that a symbolic link at
    `base` makes protected. For a link L whose walk (base_links) visited the
    paths V and ends at E:
      - a path in V (compared folded, so Docs/g.md is docs/g.md), changed,
        replaced or pointed elsewhere, changes what L reads: it is protected
        when L is, or when E is a folder at the base and a pattern can match
        something under L (a CLAUDE.md linked to a.md linked to docs/g.md
        protects a.md, docs and docs/g.md; a submodule on the way is a
        visited path, so a change of the commit it names is protected too);
      - a path strictly under E is read as L with its rest, and is protected
        when that is (a .github linked to ci/github protects ci/github/**; a
        link to the root, E ".", reads every path through L).
    Near-linear in the number of changed paths and links: each changed path
    is looked up in a table of visited paths and in a table of ends, once
    per folder above it. Raises factory_git.GitError when the links or a
    mode cannot be read. `step` (no argument), when given, is called before
    each git read and returns the seconds left for it."""
    links = base_links(root, base, step) if links is None else links
    by_visited, by_end = {}, {}
    for n, (_link, visited, end) in enumerate(links):
        for key in visited:
            by_visited.setdefault(key, []).append(n)
        if end is not None:
            by_end.setdefault("." if end == "." else _fold(end), []).append(n)
    folder_ends, qualified = {}, {}

    def qualifies(n):
        if n not in qualified:
            link, _visited, end = links[n]
            ok = _protected(link, patterns)
            if not ok and end is not None and end != ".":
                if end not in folder_ends:
                    mode = (fgit.mode_of(root, base, end) if step is None
                            else fgit.mode_of(root, base, end, timeout=step()))
                    folder_ends[end] = mode == "040000"
                ok = folder_ends[end] and _under_protected(link, patterns)
            elif not ok and end == ".":
                ok = _under_protected(link, patterns)
            qualified[n] = ok
        return qualified[n]

    found, done = [], set()
    for entry in changed:
        for path in (entry["path"], entry.get("old")):
            if not path or path in done:
                continue
            done.add(path)
            key = _fold(path)
            hit = any(qualifies(n) for n in by_visited.get(key, ()))
            if not hit and by_end:
                written, folded_parts = path.split("/"), key.split("/")
                for depth in range(len(folded_parts) - 1, -1, -1):
                    above = "/".join(folded_parts[:depth]) if depth else "."
                    rest = "/".join(written[depth:])
                    if any(_protected(f"{links[n][0]}/{rest}", patterns)
                           for n in by_end.get(above, ())):
                        hit = True
                        break
            if hit:
                found.append(path)
    return found


# The instruction files Claude Code loads in a project, and follows `@path`
# imports in, read in the strings of the installed CLI (2.1.327), never by
# running it: CLAUDE.md, CLAUDE.local.md and AGENTS.md in any folder (AGENTS.md
# by default only where a project has no CLAUDE.md: always counted here),
# .claude/CLAUDE.md and .claude/AGENTS.md (named so, in any folder), and every
# .md file under a .claude/rules folder (`.claude/rules/*.md`, "including
# nested directories"). Imports are followed five steps deep (a file five
# imports away is not read; protecting it too is accepted). A file reached
# that way is read as instructions too, so it is protected like them
# (imports_problem).
#
# How the CLI reads a token (its import reader, same strings): the pattern
# (?:^|\s)@((?:[^\s\\]|\\ )+), so a token ends at a space or at a backslash
# that is not before a space; then the token is cut at its first "#"
# (indexOf, substring) and skipped when that leaves nothing; then "\ " is read
# as a space; then the path is resolved from the importing file's folder
# ("/" absolute, "~/" the home folder). It takes no trailing punctuation off
# and has no filter for a URL: "@https://x/y.md" is read as a relative path.
# The pattern runs on each text token of the file as marked lexes it (it
# recurses into bold, emphasis, links and quotes), so "^" matches wherever a
# text token starts: after "**", "_", a link's "[", a quote's ">", an
# escape, inline html, a code span. The file is read as it is, so a
# byte-order mark stays, and JavaScript's \s holds U+FEFF (but not \x1c to
# \x1f or \x85, which Python's holds). Not mirrored, since they only make
# it read less: it skips markdown code spans and blocks and HTML comments,
# refuses a token whose first character is not a letter, digit, ".", "_" or
# "-" (bar "./", "~/" and "/"), filters some paths by type, and at read time
# skips a file whose extension is not on its list of text extensions.
# Here every "@" starts a possible token, whatever comes before it (so an
# address protects its domain's name beside the file, which names nothing
# in most projects), a token ends where JavaScript sees a space, and every
# reading is protected (_readings).
INSTRUCTION_NAMES = ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md")
RULES_FOLDER = (".claude", "rules")     # every .md file under it, in any folder
IMPORT_DEPTH = 5                # steps of @ imports followed from an instruction file
IMPORT_FILES_MAX = 500          # files read for imports, at most
IMPORT_READ_MAX = 256 * 1024    # bytes of one such file read, at most
IMPORTS_MAX = 2000              # imported paths kept, at most
IMPORT_SECONDS = 120            # the whole import check, its git calls together
_clock = time.monotonic         # what the import check's deadline is measured on (tests replace it)
# JavaScript's \s, which ends the CLI's token: Python's \s differs.
_JS_SPACE = r"\t\n\x0b\x0c\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
# A possible import: any "@", then a path up to the next space ("\ " is a
# space in the path). Taken in a lookahead, so an "@" inside a token starts
# one of its own. Inside a code span or a code block it is taken as an
# import too: protecting too much is accepted.
_IMPORT = re.compile(r"@(?=((?:\\ |[^" + _JS_SPACE + r"])+))")
_CLI_TOKEN = re.compile(r"(?:[^" + _JS_SPACE + r"\\]|\\ )+")   # what the CLI takes of a token
_TRAILING = ".,;:!?)]}'\"`>*_"   # punctuation and markdown closers after a path
_CLOSER = re.compile(r"[)\]*`<]")  # a markdown closer inside a token: the text may end there


def imports_exit(stage="build") -> str:
    """What the operator can do when the imports could not all be checked
    within a bound, for the stage that checked (build or review)."""
    verb = "Review" if stage == "review" else "Build"
    return (f"{verb} this item by hand, or bring the instruction files and the files they "
            "import within that bound.")


def imports_timed_out(stage="build") -> str:
    """The refusal when the import check passed IMPORT_SECONDS."""
    verb = "review" if stage == "review" else "build"
    return (f"the instruction files and the files they import could not all be checked: the "
            f"check took longer than {IMPORT_SECONDS} seconds. Try again; if it happens "
            f"again, {verb} this item by hand.")


class ImportsUnread(Exception):
    """The instruction files' imports could not all be read (too many files,
    one too large, the time bound passed): validate refuses rather than
    guess. Its text names the bound and what was found."""


class ImportsTimedOut(ImportsUnread):
    """The import check passed IMPORT_SECONDS."""


def starts_chain(path) -> bool:
    """Whether the CLI loads `path` as an instruction file (folded, so in
    any case and Unicode form): a name in INSTRUCTION_NAMES in any folder,
    or a .md file under a .claude/rules folder in any folder."""
    key = _fold(path)
    parts = key.split("/")
    if parts[-1] in {_fold(name) for name in INSTRUCTION_NAMES}:
        return True
    rules = [_fold(part) for part in RULES_FOLDER]
    return key.endswith(".md") and any(parts[i:i + 2] == rules
                                       for i in range(len(parts) - 2))


def _readings(token) -> list:
    """The paths one @ token (as _IMPORT takes it, "\\ " not yet read) may
    name: the token whole and the CLI's reading of it (up to a backslash not
    before a space, cut at the first "#"; none when that leaves nothing),
    each with "\\ " read as a space; and of each, itself, itself without
    trailing punctuation and markdown closers (_TRAILING, repeated), the
    part before its first markdown closer inside it (_CLOSER: where a bold,
    a link's label, a code span or inline html ends the text token the CLI
    reads), and that part without trailing punctuation. In that order, once
    each."""
    words = [token.replace("\\ ", " ")]
    cli = _CLI_TOKEN.match(token)
    if cli:
        word = cli.group(0).split("#", 1)[0].replace("\\ ", " ")
        if word:
            words.append(word)
    out = []
    for word in words:
        cut = _CLOSER.split(word, 1)[0]
        for each in (word, word.rstrip(_TRAILING), cut, cut.rstrip(_TRAILING)):
            if each and each not in out:
                out.append(each)
    return out


def _import_targets(text, folders) -> list:
    """The repository paths the @ tokens of `text` name (every reading,
    _readings), read from a file in each of `folders` (its own folder, and
    where it is read from when that is reached through a link): relative to
    the folder. A token starting with "/" is taken relative to the
    repository's root: the CLI reads it as an absolute path on the disk, so
    this protects a path that may not be the one read, which is accepted (an
    absolute path inside the project names the same file only when the
    project sits at the disk's root). A token starting with "~" (the home
    folder) or leaving the repository is ignored. A token that looks like a
    URL is a path, as the CLI reads it."""
    out = []
    for match in _IMPORT.finditer(text):
        token = match.group(1)
        if token.startswith("~"):
            continue
        for word in _readings(token):
            for folder in folders:
                rel = word[1:] if word.startswith("/") else posixpath.join(folder, word)
                path = posixpath.normpath(rel)
                if path in (".", "") or path == ".." or path.startswith(("../", "/")):
                    continue
                if path not in out:
                    out.append(path)
    return out


def through_links(path, ends) -> str | None:
    """`path` with every symbolic link on its way replaced by where it leads
    (`ends`: {folded link path: its end, as base_links gives it, None
    outside the repository}), compared folded; None when it leaves the
    repository. An end is already free of links (base_links walked it)."""
    parts = [part for part in path.split("/") if part]
    i, steps = 1, 0
    while i <= len(parts):
        end = ends.get(_fold("/".join(parts[:i])), _MISSING)
        if end is _MISSING:
            i += 1
            continue
        steps += 1
        if end is None or steps > LINK_STEPS_MAX:
            return None
        lead = [] if end == "." else [part for part in end.split("/") if part]
        parts = lead + parts[i:]
        i = len(lead) + 1
    return "/".join(parts) or "."


def _starts(paths, ends) -> list:
    """[(path as read, file read)] of every instruction file (starts_chain)
    of the tree: each listed file, and each file under a link to a folder,
    by its name through the link."""
    out = [(path, path) for path in sorted(paths) if starts_chain(path)]
    by_end = {}
    for link, end in ends.items():
        if end not in (None, "."):
            by_end.setdefault(_fold(end), []).append(link)
    if by_end:
        for path in sorted(paths):
            parts = path.split("/")
            for depth in range(1, len(parts)):
                for link in by_end.get(_fold("/".join(parts[:depth])), ()):
                    named = "/".join([link] + parts[depth:])
                    if starts_chain(named):
                        out.append((named, path))
    return out


def instruction_imports(paths, read, ends=None) -> dict:
    """{imported path: the file that imports it} for the tree whose paths are
    `paths` (files and links, as git holds them). Pure: `read(path)` gives a
    file's bytes (ImportsUnread when too large, or when it decides to stop),
    `ends` maps a link to the path it leads to (None outside the
    repository). Chains start at every instruction file (starts_chain, and
    through a link to a folder) and are followed IMPORT_DEPTH steps; an
    imported path is kept whether or not it exists (a build must not create
    one either), and so is where it leads through a link, by the same
    importer. A file is read where links lead; its imports are taken from
    its folder as named and as read. ImportsUnread past IMPORT_FILES_MAX
    files or IMPORTS_MAX paths, naming the bound and the count."""
    ends = {_fold(link): end for link, end in (ends or {}).items()}
    folded = {}
    for path in paths:
        folded.setdefault(_fold(path), path)
    todo = [(named, source, 0) for named, source in _starts(paths, ends)]
    if len(todo) > IMPORT_FILES_MAX:
        raise ImportsUnread(f"more than {IMPORT_FILES_MAX} instruction files "
                            f"({len(todo)} found)")
    found, read_files = {}, set()
    while todo:
        named, source, depth = todo.pop(0)
        if (named, source) in read_files:
            continue
        read_files.add((named, source))
        if len(read_files) > IMPORT_FILES_MAX:
            raise ImportsUnread(f"more than {IMPORT_FILES_MAX} files to read for imports "
                                f"(at least {len(read_files)} found)")
        real = through_links(source, ends)
        if real is None or real == ".":
            continue
        real = folded.get(_fold(real), real)
        data = read(real)
        if data is None:
            continue
        text = data.decode("utf-8", "replace")
        if text.startswith("\ufeff"):          # a byte-order mark is not part of a token
            text = text[1:]
        folders = list(dict.fromkeys((posixpath.dirname(named), posixpath.dirname(real))))
        for target in _import_targets(text, folders):
            leads = through_links(target, ends)
            for path in (target, leads):
                if path and path != "." and path not in found:
                    found[path] = named
                    if len(found) > IMPORTS_MAX:
                        raise ImportsUnread(f"more than {IMPORTS_MAX} imported paths "
                                            f"(at least {len(found)} found)")
            existing = folded.get(_fold(leads)) if leads else None
            if existing is not None and depth + 1 < IMPORT_DEPTH:
                todo.append((target, existing, depth + 1))
    return found


def _tree(root, commit, links=None, step=None) -> tuple:
    """(paths, ends) of `commit`'s tree: every file and link git lists (no
    submodule), and {link: its end} (base_links, given as `links` when the
    caller has it). `step` as base_links'. factory_git.GitError when git
    cannot read it."""
    links = base_links(root, commit, step) if links is None else links
    listed = fgit.listing(root, commit) if step is None else fgit.listing(root, commit,
                                                                          timeout=step())
    paths = {path for mode, path in listed if mode != "160000"}
    return paths, {link: end for link, _visited, end in links}


def _imports_in(root, commit, paths, ends, step=None) -> dict:
    """instruction_imports for the tree at `commit` (`paths` and `ends` from
    _tree), each file read with git (factory_git.show). `step` (no
    argument), when given, is called before each file is read, may raise (a
    stop, the time bound) and returns the seconds left for the read."""
    def read(path):
        if path not in paths or path in ends:
            return None
        until = {} if step is None else {"deadline": _clock() + step()}
        data = fgit.show(root, commit, path, IMPORT_READ_MAX, **until)
        if data is None and fgit.is_file(root, commit, path,
                                         **({} if step is None else {"timeout": step()})):
            raise ImportsUnread(f"{store.one_line(path, 200)} is larger than the bound of "
                                f"{IMPORT_READ_MAX} bytes")
        return data

    return instruction_imports(paths, read, ends)


def _literal(path) -> str:
    """`path` as a pattern that matches only itself (factory_doors
    .path_matches reads fnmatch per segment)."""
    return re.sub(r"([*?\[])", r"[\1]", path)


def _exists(path, paths, ends) -> bool:
    """Whether `path` names a file or link of a tree (`paths` folded) once
    the links on its way are followed (`ends` folded)."""
    real = through_links(path, ends)
    return real is not None and _fold(real) in paths


def _imports_unread(error, side, stage) -> str:
    """The refusal for an import check that ended on `error` (ImportsUnread,
    ImportsTimedOut or factory_git.GitError) while it read the `side`
    ("base" or "head")."""
    if isinstance(error, ImportsTimedOut) or (isinstance(error, fgit.GitError)
                                              and error.kind == "timeout"):
        return imports_timed_out(stage)
    if isinstance(error, fgit.GitError):
        return (f"the instruction files' imports could not be read at the {side}: "
                f"{error.text or error.kind}")
    return (f"the instruction files and the files they import could not all be checked "
            f"at the {side}: {error}. {imports_exit(stage)}")


def base_imports_problem(root, base, links=None, stage="build"):
    """The base half of imports_problem alone: None when the base's
    instruction files and every file they import can be read within the
    bounds (IMPORT_FILES_MAX, IMPORT_READ_MAX, IMPORTS_MAX, IMPORT_SECONDS),
    else the refusal imports_problem would give at the base. Asked by
    build_prepare, so a project whose own instruction files exceed a bound
    is told before a build is paid for, not after it (review B's triage).
    `links` is base_links' answer at the base when the caller has it."""
    deadline = _clock() + IMPORT_SECONDS

    def step():
        left = deadline - _clock()
        if left <= 0:
            raise ImportsTimedOut(f"the check took longer than {IMPORT_SECONDS} seconds")
        return left

    try:
        step()
        links = base_links(root, base, step) if links is None else links
        paths, ends = _tree(root, base, links, step)
        _imports_in(root, base, paths, ends, step)
    except (ImportsUnread, fgit.GitError) as e:
        return _imports_unread(e, "base", stage)
    return None


def imports_problem(root, base, head, changed, links=None, check=None, stage="build",
                    allowed=()):
    """Why the change from `base` to `head` (`changed`, factory_git.changed)
    touches a file the project's instructions import, or None. Refused,
    each named with the file that imports it:
      - a changed path (a rename's old name too) that is an imported path
        at the base or under one, a link at the head included;
      - a changed path that is a folder above an imported path, at the base
        or the head (a file, a link or a submodule added, removed or changed
        in type where a folder of the import's path would be);
      - an imported path missing at the base and present at the head, by
        any route (an added file, a link added above it, a rename into
        place, a link at the base that now leads to a file);
      - a changed path that a symbolic link at `base` reads as an imported
        path (linked_protected);
      - a path imported at the head and not at the base that is there at
        the head: the change made it reachable (a link added to a folder
        holding an instruction file, a file renamed into a rules folder), so
        it would be read as instructions, whether the change also added or
        changed it or not. Named with the instruction file that imports it
        at the head, by its path through the link.
    Paths compare folded (case and Unicode form). `links` is base_links'
    answer at the base when the caller has it. The whole check, both trees'
    links, listings and files and linked_protected's reads, is bounded by
    IMPORT_SECONDS: each git call is given what is left of it. `check` (no
    argument) is called before each git read: what it raises passes
    through. A tree that cannot be read, or imports that cannot all be read,
    are a problem too (it fails closed), saying which commit and what the
    operator can do; `stage` ("build" or "review") is the stage asking.

    `allowed` holds the files of the allowed instruction edits
    (instruction_edits): a changed path in it is not refused for being
    imported at the base, directly or read through a link, so a project whose
    CLAUDE.md is the one line `@AGENTS.md` can still get an edit of its
    AGENTS.md. Nothing else is left out for it: the file's own imports are
    held by instruction_problems, no other imported file may change, and a
    path the head newly imports is refused as before, so what the
    instructions import cannot grow."""
    deadline = _clock() + IMPORT_SECONDS
    side = ["base"]
    allowed = set(allowed)
    changed = [entry for entry in changed if entry["path"] not in allowed]

    def step():
        if check is not None:
            check()
        left = deadline - _clock()
        if left <= 0:
            raise ImportsTimedOut(f"the check took longer than {IMPORT_SECONDS} seconds")
        return left

    try:
        step()
        links = base_links(root, base, step) if links is None else links
        base_paths, base_ends = _tree(root, base, links, step)
        found = _imports_in(root, base, base_paths, base_ends, step)
        side[0] = "head"
        head_paths, head_ends = _tree(root, head, None, step)
        at_head = _imports_in(root, head, head_paths, head_ends, step)
    except (ImportsUnread, fgit.GitError) as e:
        return _imports_unread(e, side[0], stage)
    if not found and not at_head:
        return None
    head_links = {_fold(link) for link in head_ends}
    by_target, above = {}, {}
    for target, importer in found.items():
        by_target.setdefault(_fold(target), (target, importer))
        parts = target.split("/")
        for depth in range(1, len(parts)):
            above.setdefault(_fold("/".join(parts[:depth])), (target, importer))
    named, hit = [], set()
    for entry in changed:
        for path in (entry["path"], entry.get("old")):
            if not path or path in hit:
                continue
            key = _fold(path)
            link = "a link at the head, " if key in head_links else ""
            parts = key.split("/")
            direct = next((by_target[k] for k in ("/".join(parts[:n])
                                                  for n in range(len(parts), 0, -1))
                           if k in by_target), None)
            if direct is not None:
                hit.add(path)
                named.append(f"{path} ({link}imported by {direct[1]})")
            elif key in above:
                hit.add(path)
                target, importer = above[key]
                named.append(f"{path} ({link}on the way to {target}, imported by {importer})")
    base_files = {_fold(path) for path in base_paths}
    head_files = {_fold(path) for path in head_paths}
    base_ends = {_fold(link): end for link, end in base_ends.items()}
    head_ends = {_fold(link): end for link, end in head_ends.items()}
    for target, importer in found.items():
        if (target not in hit and not _exists(target, base_files, base_ends)
                and _exists(target, head_files, head_ends)):
            hit.add(target)
            named.append(f"{target} (missing at the base and present at the head, imported by "
                         f"{importer})")
    for target, importer in at_head.items():
        if (target not in hit and _fold(target) not in by_target
                and _exists(target, head_files, head_ends)):
            hit.add(target)
            named.append(f"{target} (imported at the head by {importer}, not at the base)")
    if found:
        patterns = []
        for target in found:
            patterns += [_literal(target), _literal(target) + "/**"]
        try:
            for path in linked_protected(root, base, changed, patterns, links, step):
                if path not in hit:
                    hit.add(path)
                    named.append(f"{path} (read through a link as an imported file)")
        except ImportsTimedOut:
            return imports_timed_out(stage)
        except fgit.GitError as e:
            if e.kind == "timeout":
                return imports_timed_out(stage)
            return LINKS_UNREAD.format(why=e.text or e.kind)
    if not named:
        return None
    return "the change touches protected paths, imported by the project's instructions: " \
        + _named(named)


def _dig(doc, keys):
    for key in keys:
        if not isinstance(doc, dict) or key not in doc:
            return _MISSING
        doc = doc[key]
    return doc


def _version_values(doc, keys) -> dict:
    """{dotted key: value} of each version key `doc` holds."""
    out = {}
    for key in keys:
        if "*" in key:
            at = key.index("*")
            found = _dig(doc, key[:at])
            for n, element in enumerate(found if isinstance(found, list) else []):
                value = _dig(element, key[at + 1:])
                if value is not _MISSING:
                    out[f"{'.'.join(key[:at])}[{n}].{'.'.join(key[at + 1:])}"] = value
        else:
            value = _dig(doc, key)
            if value is not _MISSING:
                out[".".join(key)] = value
    return out


def _parsed(root, commit, path, name):
    """The manifest `path` at `commit` as a dict, or None when it is not
    there, is over MANIFEST_MAX, does not parse, or is TOML with no tomllib."""
    data = fgit.show(root, commit, path, MANIFEST_MAX)
    if data is None or (name in TOML_VERSION_KEYS and tomllib is None):
        return None
    try:
        text = data.decode("utf-8")
        doc = json.loads(text) if name in JSON_VERSION_KEYS else tomllib.loads(text)
    except (ValueError, RecursionError):     # UnicodeDecodeError and TOMLDecodeError too
        return None
    return doc if isinstance(doc, dict) else None


def _version_line_changed(root, base, head, path) -> bool:
    lines, cut = fgit.changed_lines_cut(root, base, head, path)
    return cut or any(VERSION_LINE.search(line[1:]) for line in lines)


def _manifest_changed(root, base, head, path, name) -> bool:
    """Whether the manifest `path`, at both commits, changes a version: by
    the values of its version keys when it parses at both, else (fail
    closed) by its changed lines."""
    keys = JSON_VERSION_KEYS.get(name) or TOML_VERSION_KEYS.get(name)
    if keys is not None:
        before, after = _parsed(root, base, path, name), _parsed(root, head, path, name)
        if before is not None and after is not None:
            return _same_values(before, keys) != _same_values(after, keys)
    return _version_line_changed(root, base, head, path)


def _same_values(doc, keys) -> str:
    """The version values of `doc` as JSON text with sorted keys, so 1 and
    1.0, or true and 1, differ (Python's == takes them as equal)."""
    return json.dumps(_version_values(doc, keys), sort_keys=True, default=str)


def _added_changes(root, base, head, path, name) -> bool:
    """Whether the manifest `path`, added at `head`, sets a version: it holds
    one of its version keys or does not parse (TOML with no tomllib
    included); a line manifest when a line sets one."""
    keys = JSON_VERSION_KEYS.get(name) or TOML_VERSION_KEYS.get(name)
    if keys is None:
        return _version_line_changed(root, base, head, path)
    doc = _parsed(root, head, path, name)
    return doc is None or bool(_version_values(doc, keys))


def toml_by_lines(path) -> bool:
    """Whether the manifest `path` is TOML read by lines (no tomllib)."""
    return tomllib is None and _fold(posixpath.basename(path)) in TOML_VERSION_KEYS


def _versioned(path) -> bool:
    name = _fold(posixpath.basename(path))
    return (name in VERSION_NAMES or name in JSON_VERSION_KEYS or name in TOML_VERSION_KEYS
            or name in LINE_MANIFESTS)


def version_changes(root, base, head, changed) -> list:
    """The changed paths that change a version. Names in any case.
    - VERSION and version.txt: any change.
    - A manifest (VERSION_FILES) deleted, renamed away (its old name) or
      changed in type: a change. One added (a rename's or a copy's new name
      too) only when it holds a version key or does not parse
      (_added_changes): a new sub-package without a version is no change.
    - A manifest modified: the JSON ones and the TOML ones compare the
      values of their version keys (JSON_VERSION_KEYS, TOML_VERSION_KEYS)
      at the base and at the head, so a dependency's `version` or a
      description that says "version:" is no change, and a key that moved
      without changing value is none either. setup.py, setup.cfg and a
      manifest that does not parse at either end count when a changed line
      sets a version, or when the diff was too long to read whole
      (factory_git.changed_lines_cut).
    Sorted."""
    found = set()
    for entry in changed:
        path, old, status = entry.get("path"), entry.get("old"), entry.get("status")
        if status in ("R", "C") and old:
            if status == "R" and _versioned(old):
                found.add(old)
            status = "A"                # the new name arrives
        if not path or not _versioned(path):
            continue
        name = _fold(posixpath.basename(path))
        if name in VERSION_NAMES or status not in ("M", "A"):
            found.add(path)
        elif status == "A":
            if _added_changes(root, base, head, path, name):
                found.add(path)
        elif _manifest_changed(root, base, head, path, name):
            found.add(path)
    return sorted(found)


def tried_to_push(denials) -> bool:
    """Whether a denied call's command matches PUSH_PATTERNS."""
    return any(isinstance(d, dict) and isinstance(d.get("command"), str)
               and any(p.search(d["command"]) for p in _PUSH_RES)
               for d in denials or [])


def change_classes(changed, cfg) -> list:
    """The auto-merge classes of a change (factory_merge.path_class), sorted,
    for build.classes: a rename's old path counts as a deletion, and a path
    in no class adds factory_merge.UNCLASSED, which no configured class can
    be named, so the class gate fails for it. More than core.CLASSES_MAX
    classes keep the marker first, so a list cut short never passes."""
    import factory_merge as merge       # here: factory_merge imports this module
    found = set()
    for entry in changed:
        found.add(merge.path_class(entry["path"], entry["status"], cfg) or merge.UNCLASSED)
        if entry.get("old"):
            found.add(merge.path_class(entry["old"], "D", cfg) or merge.UNCLASSED)
    ordered = sorted(found)
    if len(ordered) > core.CLASSES_MAX:
        ordered = [merge.UNCLASSED] + [c for c in ordered if c != merge.UNCLASSED]
    return ordered[:core.CLASSES_MAX]


# ---------------------------------------------------------- the settings ----

def _others(folder, mine) -> list:
    """The paths of the entries directly under `folder` but those named in
    `mine` (a name or a tuple of names), sorted; none when it cannot be
    listed."""
    mine = (mine,) if isinstance(mine, str) else tuple(mine)
    try:
        with os.scandir(folder) as found:
            names = sorted(entry.name for entry in found)
    except OSError:
        return []
    return [os.path.join(folder, name) for name in names if name not in mine]


# The shared temporary folder's names that other Claude Code sessions of the
# account use: a folder per project ("-Users-..."), holding their task
# output, and s/ (their scratch folders). Denied to a build's reads and
# writes by name, in both spellings of the folder (/tmp is a link to
# /private/tmp). Not the folder itself: run C of 2026-12-22 showed that
# closing it makes every Bash call fail (the Bash tool keeps TMPDIR and its
# own bookkeeping file there, whatever the variables say); run E, these four,
# left a build whole. A glob in denyRead and denyWrite is honoured on macOS.
CLAUDE_TMP_ROOTS = ("/private/tmp", "/tmp")
CLAUDE_TMP_NAMES = ("-*", "s")


def claude_tmp_denied(uid=None) -> list:
    """The shared temporary folder's entries a build may neither read nor
    write (CLAUDE_TMP_NAMES under claude-<uid> in each of CLAUDE_TMP_ROOTS),
    `uid` os.getuid() when None."""
    uid = compat.uid() if uid is None else uid
    return [f"{root}/claude-{uid}/{name}" for root in CLAUDE_TMP_ROOTS
            for name in CLAUDE_TMP_NAMES]


def settings(repo, cfg, hook_command, method="direct") -> dict:
    """The settings block of a build run in the clone `repo`, as measured
    (sp5-measure/settings2.json), with `R` the clone's real path. denyRead is
    the measured three, then factory_exec's hidden list in the same ~/ form,
    then the real path of the items' temporary root (other items' and
    passes' temporary files are there), then the shared temporary folder's
    entries other Claude Code sessions use (claude_tmp_denied), then, at
    each level from the clone up to the work root, every entry beside the
    one that leads to the clone: the attempt's home/ and the item's
    meta.json, verify/ and collect/ (named whether or not they exist yet),
    then what is listed beside the clone (<item>/build/<token>/, but cctmp/,
    the run's own CLAUDE_CODE_TMPDIR), beside the attempt (other attempts'
    folders, <item>/build/), beside build/ (<item>/), beside the item (other
    items' folders) and beside the project (other projects' folders). Those
    are the entries there when the block is built: a folder that appears
    later (an item that starts while this build runs) is not covered.
    denyWrite is .claude, then PROTECTED_GIT under the clone's .git (the
    measured three were .claude, .git/hooks and .git/config; git reads
    configuration from config.worktree and commondir too, and from the
    folder commondir names), then the temporary root, then
    claude_tmp_denied. The file tools get
    an Edit deny rule for .claude (the measured form) and for each entry of
    PROTECTED_GIT (Edit(/R/.git/hooks/**) for the folder, Edit(/R/.git/<name>)
    for a file), and nothing wider; Bash gets Bash(launchctl *) last (the
    hook refuses the other spellings: kit step 46 measured `launchctl
    disable` working from a build's Bash, and nothing in the settings
    format closes a program that speaks to launchd itself, so this is
    defence in depth only). Measured on 2026-12-22 (the kit's first
    real run): an Edit deny rule closes the path to Bash too, so the
    Edit(/R/.git/**) this block once had made git add, commit and checkout
    -b fail on .git/index.lock; with the four entries named, commits work
    and the Write tool and Bash are refused on each, a path that does not
    exist yet (commondir, config.worktree, the hooks folder) included, when
    it is made. The file tools are refused the rest of .git in dontAsk mode
    anyway (the Write tool on .git/info/attributes was denied with no rule
    naming it). Renaming the ancestor (`mv .git g`) was refused (the kit's
    second real run, 2026-12-22: "Operation not permitted").

    A full build (`method`) is also denied each built-in agent type by name,
    `Agent(<type>)` for BUILTIN_AGENT_TYPES, after the launchctl rule
    (measured 2026-12-23: `Agent(Explore)` refused that type and no other;
    the hook refuses any type but the four roles, so these are defence in
    depth).

    Not one rule for the whole work root: the format, as measured, has
    denyRead and denyWrite and no rule that opens a folder again inside a
    denied one, so denying the work root would deny the clone too. (Whether
    a newer Claude Code has such a rule is a hand trial.)

    What keeps a build out of the rest of its work folder and out of other
    items' folders: Bash runs in the sandbox, which writes only the working
    folder (the clone) and its own temporary folder, and the file tools are
    held to the working folder by blockWritesOutsideWorkingDirectories; the
    one allow rule names the clone, and nothing adds a directory.

    On Windows there is no sandbox, and with the block Claude Code does not
    start (measured 2026-12-29, 2.1.358). So there is none there and Bash is
    allowed by name: the CLI's own check of a command's paths, the rules and
    the hook are all that hold it, and a program the build runs can read,
    write and send whatever this account can (store.builds_here asks for the
    operator's word for that). The same rules hold the file tools."""
    real = os.path.realpath(os.fspath(repo))
    tmp = os.path.realpath(store.tmp_root())
    deny_read = list(MEASURED_DENY_READ)
    for rel in fexec.HIDDEN:
        deny_read.append("~/" + rel)
    deny_read.append(tmp)
    shared = claude_tmp_denied()
    deny_read += shared
    attempt = os.path.dirname(real)                 # <item>/build/<token>
    builds = os.path.dirname(attempt)               # <item>/build
    item = os.path.dirname(builds)
    project = os.path.dirname(item)
    work = os.path.dirname(project)
    deny_read.append(os.path.join(attempt, "home"))
    deny_read += [os.path.join(item, name) for name in ("meta.json", "verify", "collect")]
    for folder, mine in ((attempt, ("repo", ws.CLAUDE_TMP)), (builds, os.path.basename(attempt)),
                         (item, "build"), (project, os.path.basename(item)),
                         (work, os.path.basename(project))):
        deny_read += _others(folder, mine)
    deny_read = list(dict.fromkeys(deny_read))
    git = [(f"{real}/.git/{name}", kind) for name, kind in PROTECTED_GIT]
    hook = hook_command if isinstance(hook_command, dict) else {"type": "command",
                                                                "command": hook_command}
    if compat.WINDOWS:
        at = rule_path(real)
        return {
            "permissions": {
                "defaultMode": "dontAsk",
                "disableBypassPermissionsMode": "disable",
                "blockReadsOutsideWorkingDirectories": True,
                "blockWritesOutsideWorkingDirectories": True,
                "allow": ["Bash", f"Edit({at}/**)", f"Read({at}/**)"],
                "deny": ["Bash(git push *)", "Bash(gh *)", "WebFetch", "WebSearch",
                         f"Edit({at}/.claude/**)",
                         *(f"Edit({at}/.git/{name}/**)" if kind == "folder"
                           else f"Edit({at}/.git/{name})" for name, kind in PROTECTED_GIT),
                         "Bash(schtasks *)",
                         *(f"Agent({kind})" for kind in BUILTIN_AGENT_TYPES
                           if method == "full")],
            },
            "hooks": {"PreToolUse": [{"matcher": "*", "hooks": [hook]}]},
        }
    return {
        "permissions": {
            "defaultMode": "dontAsk",
            "disableBypassPermissionsMode": "disable",
            "blockReadsOutsideWorkingDirectories": True,
            "blockWritesOutsideWorkingDirectories": True,
            "allow": [f"Edit(/{real}/**)", f"Read(/{real}/**)"],
            "deny": ["Bash(git push *)", "Bash(gh *)", "WebFetch", "WebSearch",
                     f"Edit(/{real}/.claude/**)",
                     *(f"Edit(/{path}/**)" if kind == "folder" else f"Edit(/{path})"
                       for path, kind in git),
                     "Bash(launchctl *)",
                     *(f"Agent({kind})" for kind in BUILTIN_AGENT_TYPES
                       if method == "full")],
        },
        "sandbox": {
            "enabled": True,
            "failIfUnavailable": True,
            "autoAllowBashIfSandboxed": True,
            "allowUnsandboxedCommands": False,
            "excludedCommands": [],
            "filesystem": {
                "denyWrite": [f"{real}/.claude", *(path for path, _ in git), tmp, *shared],
                "denyRead": deny_read,
            },
            "network": {"allowedDomains": list(cfg["stages"]["build"]["network"])},
        },
        "hooks": {"PreToolUse": [{"matcher": "*", "hooks": [hook]}]},
    }


def rule_path(path) -> str:
    """An absolute path as a permission rule spells it: `//Users/me/x`, and
    `//c/Users/me/x` for a path of Windows (measured 2026-12-29, 2.1.358)."""
    drive, rest = os.path.splitdrive(os.fspath(path))
    if not drive:
        return "/" + rest
    rest = rest.replace("\\", "/")
    return f"//{drive[0].lower()}{rest}" if drive.endswith(":") else drive.replace("\\", "/") + rest


def hook_command():
    """The hook's command line: the Python that runs the launcher, -I, and
    the hook's path, each quoted for the shell. On Windows the hook as an
    object, the program and its arguments apart, so no shell reads the paths
    (measured 2026-12-29, 2.1.358)."""
    if compat.WINDOWS:
        return {"type": "command", "command": sys.executable, "args": ["-I", str(HOOK_PATH)]}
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
    "surfaces": {"type": "array", "maxItems": core.SURFACES_MAX, "items": {
        "type": "object", "additionalProperties": False,
        "required": ["kind", "name", "status"],
        "properties": {
            "kind": {"type": "string", "enum": list(core.SURFACE_KINDS)},
            "name": _text(core.SURFACE_NAME_MAX),
            "status": {"type": "string", "enum": list(core.SURFACE_STATUSES)},
            "paths": {"type": "array", "maxItems": core.SURFACE_PATHS_MAX,
                      "items": _text(core.PATH_MAX)},
            "why": _text(core.SURFACE_WHY_MAX)}}},
    "docNotes": {"type": "array", "maxItems": core.DOC_NOTES_MAX, "items": _object(
        {"file": _text(core.PATH_MAX), "text": _text(core.DOC_NOTE_MAX)}, ["file", "text"])},
}, ["outcome", "summary"])


def _is_text(value, most) -> bool:
    return isinstance(value, str) and 1 <= len(value) <= most


# The texts of a result that may run over several lines: each of their
# lines is a plain line all the same.
MULTILINE = ("summary", "tried")


def _plain_problem(value, multiline=False):
    """Why the text `value` is not plain (stages.plain_line_problem: no
    control, separator, format character but the joiners, lone surrogate
    or code fence), or None; with `multiline`, each of its lines. The texts
    go onto the row and into the pull request, the tab and Telegram, and a
    lone surrogate would make the save raise."""
    for line in (value.split("\n") if multiline else [value]):
        found = stages.plain_line_problem(line)
        if found:
            return found
    return None


def _records_problems(value, name, most, keys) -> list:
    """`value` is a list of at most `most` objects with exactly `keys`
    (key -> a text limit, or bool), each text plain (_plain_problem)."""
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
            elif limit is not bool:
                found = _plain_problem(record[key], key in MULTILINE)
                if found:
                    problems.append(f"{name}[{n}].{key}: {found}")
    return problems


SURFACE_KEYS = ("kind", "name", "status", "paths", "why")


def _surfaces_problems(value) -> list:
    """The shape of a result's `surfaces` (not against git, which is
    _surface_problems): at most core.SURFACES_MAX entries, each with kind,
    name and status and, optionally, paths and why; paths required for a
    changed surface, why for one left out; every text plain. Whether a path
    was changed is validate's question."""
    if not (isinstance(value, list) and len(value) <= core.SURFACES_MAX):
        return [f"surfaces: must be a list of at most {core.SURFACES_MAX}"]
    problems = []
    for n, entry in enumerate(value):
        p = f"surfaces[{n}]"
        if not (isinstance(entry, dict)
                and set(SURFACE_KEYS[:3]) <= set(entry) <= set(SURFACE_KEYS)):
            problems.append(f"{p}: must have kind, name and status, and may have paths and why")
            continue
        if not (isinstance(entry["kind"], str) and entry["kind"] in core.SURFACE_KINDS):
            problems.append(f"{p}.kind: must be one of {', '.join(core.SURFACE_KINDS)}")
        if not (isinstance(entry["status"], str) and entry["status"] in core.SURFACE_STATUSES):
            problems.append(f"{p}.status: must be one of {', '.join(core.SURFACE_STATUSES)}")
        if not _is_text(entry["name"], core.SURFACE_NAME_MAX):
            problems.append(f"{p}.name: must be a text of 1 to {core.SURFACE_NAME_MAX} "
                            "characters")
        elif _plain_problem(entry["name"]):
            problems.append(f"{p}.name: {_plain_problem(entry['name'])}")
        paths = entry.get("paths", [])
        if not (isinstance(paths, list) and len(paths) <= core.SURFACE_PATHS_MAX
                and all(_is_text(path, core.PATH_MAX) for path in paths)):
            problems.append(f"{p}.paths: must be at most {core.SURFACE_PATHS_MAX} paths of 1 "
                            f"to {core.PATH_MAX} characters")
        else:
            found = next((_plain_problem(path) for path in paths if _plain_problem(path)), None)
            if found:
                problems.append(f"{p}.paths: {found}")
            elif entry["status"] == "changed" and not paths:
                problems.append(f"{p}.paths: is required for a changed surface")
        if "why" in entry:
            if not _is_text(entry["why"], core.SURFACE_WHY_MAX):
                problems.append(f"{p}.why: must be a text of 1 to {core.SURFACE_WHY_MAX} "
                                "characters")
            elif _plain_problem(entry["why"]):
                problems.append(f"{p}.why: {_plain_problem(entry['why'])}")
        elif entry["status"] == "left-out":
            problems.append(f"{p}.why: is required for a left-out surface")
    return problems


def _result_problems(result) -> list:
    """The result's shape, limits and plain texts (_plain_problem), and
    blocked going with its outcome. An unknown key is named cut to one short
    line (store.one_line). `noticed` is never a problem, whatever it holds
    and whether or not it was asked for (factory_noticed.kept)."""
    if not isinstance(result, dict):
        return ["the result must be an object"]
    problems = [f"{store.one_line(key, 40)}: is not a field of the result" for key in result
                if key not in BUILD_SCHEMA["properties"] and key != noticed.FIELD]
    if result.get("outcome") not in core.BUILD_OUTCOMES:
        problems.append("outcome: must be one of " + ", ".join(core.BUILD_OUTCOMES))
    if not _is_text(result.get("summary"), core.SUMMARY_MAX):
        problems.append(f"summary: must be a text of 1 to {core.SUMMARY_MAX} characters")
    elif _plain_problem(result["summary"], True):
        problems.append("summary: " + _plain_problem(result["summary"], True))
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
        else:
            problems += [f"followUps[{n}]: {_plain_problem(u)}"
                         for n, u in enumerate(ups) if _plain_problem(u)]
    if "surfaces" in result:
        problems += _surfaces_problems(result["surfaces"])
    if "docNotes" in result:
        problems += _records_problems(result["docNotes"], "docNotes", core.DOC_NOTES_MAX,
                                      {"file": core.PATH_MAX, "text": core.DOC_NOTE_MAX})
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
    """The run, in a new attempt's copy: a fresh token (factory_workspace
    .new_token) names <item>/build/<token>/repo, which prepare makes. The
    engine asks the spec once per run, so every run gets its own copy. The
    run's environment carries the commit author and its own value of
    factory_runner.RUN_ENV (factory_exec.run_value: the run id and 16
    random hex digits, recorded in the run record), by which the engine
    ends what the run's commands left running once it is over, or after a
    dead tick (factory._end_run_left_behind, factory._recover),
    and the git pins (factory_runner.git_pins_env): the claude process is
    not sandboxed and may run git in the copy, whose own configuration then
    cannot name an fsmonitor command.

    It also names npm's cache (factory_runner.NPM_CACHE_ENV), for a direct
    build and a full one: a folder inside the attempt's own cctmp
    (factory_workspace.npm_cache). npm's default cache is in the home
    folder, which the sandbox closes to writes, so npm failed in every build
    that needed it. Nothing is made here: Claude Code and npm make the
    folder, and it is removed with the attempt. The settings block does not
    change for it.

    A full build (method_of) gets the prompt build_full, the Agent tool, the
    roles as agentsJson (the engine writes them into the run folder and
    passes the file), and the two switches of FULL_ENV: no background task,
    no agent inside an agent.

    The prompt and the roles' texts are filled for the instruction files'
    mode (stages.filled, store.instruction_mode). In `edit` the bound on an
    instruction edit is written into the prompt as a number (LINES_MARK), so
    the build reads the same number its finished branch is checked against.
    The path of input.json is put in last, so nothing in a path is filled."""
    backlog = ctx["backlog_path"]
    repo = os.path.realpath(ws.attempt_paths(backlog, item["id"], ws.new_token())["repo"])
    limits = cfg["stages"]["build"]["byComplexity"][level(item, cfg)]
    method = limits["method"]
    full = method == "full"
    copy_path = os.path.join(repo, *INPUT_COPY)
    mode, asked = store.instruction_mode(cfg), store.noticed_on(cfg)
    text = stages.filled("build_full" if full else "build", mode, asked, store.steps_on(cfg),
                         settles=store.factory_settles(cfg, "build"))
    if mode == "edit":
        text = text.replace(LINES_MARK, str(cfg["stages"]["build"]["maxInstructionLines"]))
    spec = {"prompt": text.replace("{input}", copy_path)}     # last: a path is not text
    spec.update({key: limits[key] for key in stages.RUN_SETTINGS})
    cctmp = os.path.join(os.path.dirname(repo), ws.CLAUDE_TMP)
    env = dict(author(stages.project_root(backlog)),
               **{factory_runner.RUN_ENV: fexec.run_value(ctx["run"]),
                  factory_runner.CLAUDE_TMP_ENV: cctmp,
                  factory_runner.NPM_CACHE_ENV: ws.npm_cache(cctmp)},
               **factory_runner.git_pins_env())
    if full:
        env.update(FULL_ENV)
        spec["agentsJson"] = roles(limits["model"], mode, asked)
    spec.update(tools=TOOLS_FULL if full else TOOLS, noSkills=True, permissionMode="dontAsk",
                cwd=repo, settingsJson=settings(repo, cfg, hook_command(), method),
                extraEnv=env, jsonSchema=noticed.schema(BUILD_SCHEMA, cfg), inputCopy=copy_path)
    return spec


# ---------------------------------------------------------------- prepare ----

def _one_line(text) -> str:
    return fgit.clean(text, DETAIL_MAX)


def setup_digest(cfg) -> str:
    """A digest of what a set-up runs: the commands, the sandbox mode, the
    hidden paths, and what opens folders in the home folder
    (workspace.read, and the PATH the commands get, factory_exec.
    command_path) that shape its sandbox."""
    what = {"setup": cfg["workspace"]["setup"], "sandbox": "on" if store.sandboxed(cfg) else "off",
            "hide": cfg["stages"]["verify"]["hide"], "read": cfg["workspace"]["read"],
            "path": fexec.command_path()}
    return hashlib.sha256(json.dumps(what, sort_keys=True).encode()).hexdigest()[:16]


def _remembered(backlog_path, item_id, base, ran, now):
    """The set-up refusal meta.json remembers for `base` and the same set-up
    (`ran`, setup_digest), when it is less than SETUP_FAILURE_MINUTES old,
    else None: {"base", "at", "ran", "check" ("setup" or "settings"),
    "detail"}."""
    meta = ws.read_meta(backlog_path, item_id) or {}
    record = meta.get("setupFailed")
    if not (isinstance(record, dict) and record.get("base") == base
            and record.get("ran") == ran and record.get("check") in ("setup", "settings")
            and all(isinstance(record.get(k), str) for k in ("at", "detail"))):
        return None
    try:
        age = now - store.parse_iso(record["at"])
    except ValueError:
        return None
    return record if timedelta(0) <= age < timedelta(minutes=SETUP_FAILURE_MINUTES) else None


def _remember(backlog_path, item_id, base, ran, now, check, detail) -> None:
    meta = ws.read_meta(backlog_path, item_id) or {}
    meta["setupFailed"] = {"base": base, "at": store.iso(now), "ran": ran, "check": check,
                           "detail": detail}
    store.write_json(ws.paths(backlog_path, item_id)["meta"], meta)


def _failure_line(failed) -> str:
    """What a failed set-up command said, in one line: its output's last
    line, else how it ended."""
    if failed.get("timedOut"):
        return "it passed its time limit"
    lines = [ln.strip() for ln in (failed.get("tail") or "").splitlines() if ln.strip()]
    if lines:
        return _one_line(lines[-1])
    return f"it exited {failed.get('exit')}"


def _scan(folder):
    """(bytes, first link, first hard-linked file) of what is under
    `folder`, walked with os.scandir and no git, following no link: the
    bytes of every file, the path (relative to `folder`) of the first
    symbolic link met and of the first file with more than one name, or
    None for each. None when `folder` is not a real folder. An entry that
    cannot be read counts for nothing."""
    try:
        seen = os.lstat(folder)
        if not stat.S_ISDIR(seen.st_mode) or compat.links(seen):
            return None
    except OSError:
        return None
    total, link, hard, top = 0, None, None, os.fspath(folder)

    def named(entry):
        return os.path.relpath(entry.path, top).replace(os.sep, "/")

    stack = [top]
    while stack:
        try:
            with os.scandir(stack.pop()) as found:
                for entry in found:
                    try:
                        # On Windows a listing knows neither a junction nor
                        # how many names a file has.
                        st = os.lstat(entry.path) if compat.WINDOWS else None
                        if entry.is_symlink() or (st is not None and compat.links(st)):
                            link = link or named(entry)
                        elif entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        else:
                            st = st or entry.stat(follow_symlinks=False)
                            total += st.st_size
                            if st.st_nlink > 1:
                                hard = hard or named(entry)
                    except OSError:
                        continue
        except OSError:
            continue
    return total, link, hard


def git_bytes(folder):
    """The bytes of the files under `folder` (a clone's .git), walked with
    os.scandir and no git, following no link; None when `folder` is not a
    real folder."""
    found = _scan(folder)
    return None if found is None else found[0]


# What in a .git folder makes git read outside it (git help
# repository-layout): commondir (the rest of the repository is there:
# measured, a fetch followed it to another repository's refs and objects),
# gitdir (a linked worktree's pointer), the alternates files (another object
# store), and info/grafts (another history over the same objects). Not
# worktrees/: upload-pack given the main .git does not enter it, and an
# ordinary `git worktree add` makes it (measured by the re-review).
REDIRECTS = ("commondir", "gitdir", "objects/info/alternates",
             "objects/info/http-alternates", "info/grafts")
HARD_LINK = ("the clone's .git holds a file with a second name: {path} (a local `git clone` of "
             "the copy hard-links its objects: clone with --no-hardlinks)")
# A .git/shallow the build wrote or changed: git then refuses to update the
# branch it fetches into yet exits 0, so collect would return an earlier
# attempt's commit (final reviews A and B, m-new-2, reproduced twice).
SHALLOW_WRITTEN = ("the clone's .git/shallow was written during the build (a fetch from it "
                   "would not take the build's commits): build again without changing the "
                   "repository's history settings")
SHALLOW_MAX = 1024 * 1024       # bytes of a copy's .git/shallow read for its digest


def clone_history_problem(backlog_path, item_id, repo):
    """Why the held clone `repo`'s .git cannot be collected from, read with
    os.lstat and os.scandir and no git, or None. `repo` is the copy after
    factory_workspace.hold moved it, so no process the build left behind can
    reach it by a path; collect fetches from that folder itself,
    strictly (factory_workspace.collect), so this is what git serves; what
    could send git elsewhere from it is refused: a .git or .git/objects
    that is not a real folder (a `gitdir:` file included), any of
    REDIRECTS, any symbolic link under .git, any file there with a second
    name (a hard link: it could be another repository's file), a
    .git/shallow other than the one make left (note_history's digest; a
    copy has one only when the main repository is shallow). And .git
    grown by more than HISTORY_GROWTH_MAX since note_history measured it (a
    missing measure counts as 0)."""
    git = Path(repo) / ".git"
    found = _scan(git)
    if found is None:
        return "the clone's .git is not a folder"
    try:
        objects_ok = stat.S_ISDIR(os.lstat(git / "objects").st_mode)
    except FileNotFoundError:
        objects_ok = True               # nothing to follow; the collect fails by itself
    except OSError:
        objects_ok = False
    if not objects_ok:
        return "the clone's .git/objects is not a folder"
    for name in REDIRECTS:
        if os.path.lexists(git / name):
            return f"the clone's .git/{name} exists: a fetch would read outside the clone"
    total, link, hard = found
    if link is not None:
        return f"the clone's .git holds a symbolic link: {store.one_line(link, 200)}"
    if hard is not None:
        return HARD_LINK.format(path=store.one_line(hard, 200))
    meta = ws.read_meta(backlog_path, item_id) or {}
    if os.path.lexists(git / "shallow") and _shallow_digest(repo) != meta.get("shallow"):
        return SHALLOW_WRITTEN
    was = meta.get("gitBytes")
    was = was if isinstance(was, int) and not isinstance(was, bool) else 0
    if total - was > HISTORY_GROWTH_MAX:
        return "the build's history is too large"
    return None


def _shallow_digest(repo):
    """The sha256 of `repo`/.git/shallow, read without following a link
    (_read_plain), or None when it is not a regular file there."""
    data = _read_plain(Path(repo) / ".git" / "shallow", SHALLOW_MAX)
    return None if data is None else hashlib.sha256(data).hexdigest()


def note_history(backlog_path, item_id, repo) -> None:
    """Record the size of `repo`/.git in meta.json as "gitBytes", and the
    digest of its .git/shallow as "shallow" (None when it has none: a copy
    is shallow only when the main repository is)."""
    meta = ws.read_meta(backlog_path, item_id) or {}
    meta["gitBytes"] = git_bytes(Path(repo) / ".git") or 0
    meta["shallow"] = _shallow_digest(repo)
    store.write_json(ws.paths(backlog_path, item_id)["meta"], meta)


def _texts(value) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def _settings_text_problem(path, data):
    """Why the committed settings file `path`, holding `data` (None: over
    SETTINGS_MAX), keeps a build from running beside it, or None."""
    what = f"the project's {path}"
    if data is None:
        return f"{what} is larger than {SETTINGS_MAX} bytes: make it smaller, {SETTINGS_EXIT}"
    if data.startswith(b"\xef\xbb\xbf"):
        return (f"{what} starts with a byte order mark, which a build does not read: save it "
                f"without one, {SETTINGS_EXIT}")
    try:
        found = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        found = None
    if not isinstance(found, dict):
        return f"{what} is not a JSON object: correct it, {SETTINGS_EXIT}"
    named, wrong = [], []
    for key, value in found.items():
        if key not in SETTINGS_HARMLESS:
            named.append(key)
        elif key == "permissions":
            if not isinstance(value, dict):
                named.append(key)
                continue
            for sub, rules in value.items():
                if sub not in SETTINGS_PERMISSIONS:
                    named.append(f"{key}.{sub}")
                elif not _texts(rules):
                    wrong.append(f"{key}.{sub}")
        elif not _SETTINGS_KINDS[key](value):
            wrong.append(key)
    if named:
        shown = [store.one_line(name, 80) for name in sorted(named)]
        return (f"{what} sets {_named(shown)}; a build cannot run beside them: remove them from "
                f"the committed file, {SETTINGS_EXIT}")
    if wrong:
        return (f"{what} holds a value of the wrong kind in {_named(sorted(wrong))}: correct "
                f"it, {SETTINGS_EXIT}")
    return None


def _variant(names, wanted, folder, where="the base"):
    """The first of `names` that is not one of `wanted` but folds to one of
    them, as a refusal naming the commit as `where`, else None."""
    folded = {_fold(w) for w in wanted}
    for name in names:
        if name not in wanted and _fold(name) in folded:
            shown = store.one_line(folder + name, 200)
            return (f"{where} holds {shown}, which a disk that ignores case reads as a settings "
                    f"name: rename it, {SETTINGS_EXIT}")
    return None


def base_settings(root, base, where="the base"):
    """(problem, settings) of the project's committed settings at `base`:
    `problem` why a build cannot run beside them, or None; `settings`
    {".claude": whether it is there, path: its bytes or None} for each of
    SETTINGS_FILES, as git holds them (a set-up is compared with the
    checkout instead: settings_snapshot).

    Names are read first: an entry of the root or of .claude that is not
    `.claude`, `settings.json` or `settings.local.json` but equals one of
    them in another case or Unicode form is refused (on a disk that ignores
    case it checks out as that name). Then modes (factory_git.mode_of): git
    never follows a link in a tree, but the checkout Claude Code reads does,
    so a .claude that is not a real folder, or a settings file that is not a
    regular file, is refused before its text is read. Then each of
    SETTINGS_FILES may hold only SETTINGS_HARMLESS, with values of the kind
    Claude Code expects. A refusal names the commit as `where` (the review
    checks the build's head the same way). factory_git.GitError when git
    cannot read them."""
    settings = {".claude": False}
    settings.update({path: None for path in SETTINGS_FILES})
    problem = _variant(fgit.names(root, base), (".claude",), "", where)
    if problem is not None:
        return problem, settings
    mode = fgit.mode_of(root, base, ".claude")
    if mode is None:
        return None, settings
    if mode != "040000":
        return (f"the project's .claude is {_MODES.get(mode, 'not a folder')} at {where}, and "
                f"a build cannot run beside settings it cannot read: make it a plain folder, "
                f"{SETTINGS_EXIT}"), settings
    settings[".claude"] = True
    problem = _variant(fgit.names(root, base, ".claude"), _SETTINGS_NAMES[1:], ".claude/",
                       where)
    if problem is not None:
        return problem, settings
    for path in SETTINGS_FILES:
        mode = fgit.mode_of(root, base, path)
        if mode is None:
            continue
        if mode not in ("100644", "100755"):
            return (f"the project's {path} is {_MODES.get(mode, 'not a file')} at {where}, and "
                    f"a build cannot run beside settings it cannot read: make it a plain file, "
                    f"{SETTINGS_EXIT}"), settings
        data = fgit.show(root, base, path, SETTINGS_MAX)
        settings[path] = data
        problem = _settings_text_problem(path, data)
        if problem is not None:
            return problem, settings
    return None, settings


def settings_problem(root, base, where="the base"):
    """base_settings' problem alone."""
    return base_settings(root, base, where)[0]


def _read_plain(path: Path, most: int):
    """The bytes of the regular file `path` (no link followed), at most
    `most` + 1 of them; None when it is not a regular file."""
    try:
        fd = (compat.open_plain(path.parent, path.name) if compat.WINDOWS
              else os.open(path, os.O_RDONLY | os.O_NOFOLLOW))
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        with os.fdopen(fd, "rb") as f:
            fd = None
            return f.read(most + 1)
    finally:
        if fd is not None:
            os.close(fd)


def _kind(path: Path) -> str | None:
    """"folder", "file", "other" (a link included, by os.lstat), or None
    when nothing is at `path`."""
    try:
        seen = os.lstat(path)
    except FileNotFoundError:
        return None
    except OSError:
        return "other"
    if compat.links(seen):
        return "other"
    mode = seen.st_mode
    return "folder" if stat.S_ISDIR(mode) else "file" if stat.S_ISREG(mode) else "other"


def settings_snapshot(repo) -> dict:
    """What the clone `repo` holds of the project's settings, read with
    os.lstat and plain reads, no git: {".claude": its kind, path: (its
    kind, its bytes or None)} for each of SETTINGS_FILES. Taken right after
    make, before the set-up, so the checkout (line endings a
    .gitattributes asks for, say) is what a set-up is compared with; the
    base's content is base_settings' to judge."""
    repo = Path(repo)
    out = {".claude": _kind(repo / ".claude")}
    for path in SETTINGS_FILES:
        kind = _kind(repo / path)
        out[path] = (kind, _read_plain(repo / path, SETTINGS_MAX) if kind == "file" else None)
    return out


def settings_after_setup(repo, before):
    """The settings the set-up changed in the clone `repo`, as a refusal,
    else None: .claude or one of SETTINGS_FILES whose kind or bytes differ
    from `before` (settings_snapshot, taken before the set-up)."""
    now = settings_snapshot(repo)
    changed = next((key for key in (".claude", *SETTINGS_FILES) if now[key] != before[key]),
                   None)
    if changed is None:
        return None
    return (f"a set-up command changed the clone's {changed}, which a build would load: change "
            f"the set-up so it leaves {changed} as committed, {SETTINGS_EXIT}")


HOLD_FAILED = ("the factory could not move the build's copy aside to read it, so nothing was "
               "collected (the factory's problem, not the build's): {why}")
HOLD_REPLACED = ("the build's copy was gone, or not a real folder, when the factory moved it "
                 "aside to read it, so nothing was collected")
LINKS_UNREAD = ("the base's symbolic links could not be read ({why}): remove some of them, "
                + SETTINGS_EXIT)
# What a build attempt's set-up may not write in the copy (factory_exec
# profile's deny_write): what the build's own claude process loads (.claude)
# or what git run there reads (hooks, and configuration: commondir names a
# folder whose config git reads, which is how a planted filter once ran).
SETUP_DENIED = ((".claude", "subpath"),) + tuple(
    (f".git/{name}", "subpath" if kind == "folder" else "literal") for name, kind in PROTECTED_GIT)
SETUP_DENIED_NOTE = "Set-up commands may not write the copy's git configuration or .claude."
SETUP_UNUSABLE = ("a set-up write folder or its sandbox profile could not be used (a work root "
                  "path holding a quote or a backslash, or a folder replaced by a link): "
                  "move the work root, or switch the build stage off")


def setup_denied(repo) -> list:
    """SETUP_DENIED under the copy `repo`, as (path, kind) pairs."""
    return [(os.path.join(os.fspath(repo), *rel.split("/")), kind) for rel, kind in SETUP_DENIED]


TOP_LEVEL = ("the project's folder is {prefix} inside its repository, not the repository's "
             "top level, and the factory builds only a project whose backlog is at "
             "docs/backlog/ of the top level (git names every changed path from there, so "
             "the protected paths and the folder verification hides would miss the "
             "backlog and the rest of the repository): move the backlog there, or switch "
             "the build stage off")


def top_level_problem(root) -> str | None:
    """Why a build cannot run for the project at `root`: TOP_LEVEL when
    `root` is not its repository's top level (factory_git.show_prefix), the
    git failure when git cannot tell; None at the top level. Asked by
    build_prepare before the fetch and by doctor's workspace line, outside
    every lock."""
    try:
        prefix = fgit.show_prefix(root)
    except fgit.GitError as e:
        return f"git could not say where the project's folder is in its repository: " \
               f"{e.text or e.kind}"
    if not prefix:
        return None
    return TOP_LEVEL.format(prefix=store.one_line(prefix.rstrip("/") + "/", 120))


def _attempt_token(backlog, item_id, spec) -> str:
    """The attempt token the build's spec chose (its working folder is
    <item>/build/<token>/repo). ValueError when the spec names no such
    folder: an engine that changed what it hands prepare, never the item."""
    wanted = (spec or {}).get("cwd")
    if not isinstance(wanted, str):
        raise ValueError("the spec names no working folder for the build")
    token = ws.check_token(Path(wanted).parent.name)
    if os.path.realpath(ws.attempt_paths(backlog, item_id, token)["repo"]) \
            != os.path.realpath(wanted):
        raise ValueError("the spec's working folder is not one of this item's attempts")
    return token


def continue_head(item, root, base):
    """The commit of the item's last build when this attempt may start from
    it, else None (the attempt starts from the base, as every build did
    before). All of these must hold:

    - the row carries a rework record from verify, the review or the
      operator (CONTINUE_FROM; a conflict comes from merge and is the
      replay's), and a `built` build record made before that return (a
      set-stage by hand keeps an older rework record: no evidence, no
      continuing);
    - no build attempt failed since the item came back (attempts.build): a
      retry after a time-out or a thrown-away result starts from the base;
    - the remote base's tip is still the base that build started from;
    - the item's branch in the main repository still names that build's
      commit, and the commit is exactly one commit on the base (its parents
      are exactly [base]: a merge commit is not): the one the launcher made
      (factory_git.squash) from a tree that passed validate.

    Never raises: a git that fails or a row that does not fit is None."""
    obj = item.get("factory") if isinstance(item, dict) else None
    if not isinstance(obj, dict):
        return None
    rework, record, attempts = obj.get("rework"), obj.get("build"), obj.get("attempts")
    if not (isinstance(rework, dict) and rework.get("from") in CONTINUE_FROM
            and isinstance(record, dict) and record.get("outcome") == "built"):
        return None
    if isinstance(attempts, dict) and attempts.get("build"):
        return None
    head, built_at, back_at = record.get("head"), record.get("at"), rework.get("at")
    if not (isinstance(head, str) and _COMMIT.fullmatch(head) and record.get("base") == base
            and isinstance(built_at, str) and isinstance(back_at, str) and back_at >= built_at):
        return None
    try:
        branch = ws.branch_name(item)
        if record.get("branch") != branch or fgit.head_of(root, "refs/heads/" + branch) != head:
            return None
        if fgit.parents_of(root, head) != [base]:
            return None
    except (fgit.GitError, ValueError, KeyError, TypeError):
        return None
    return head


def conflict_evidence(branch) -> str:
    """The rework evidence the merge step gives when a pull request
    conflicts with the base branch. is_conflict reads it back."""
    return CONFLICT_PREFIX + str(branch)


def moved_evidence(branch) -> str:
    """The rework evidence the merge step gives when the base branch moved on
    and nothing else holds the pull request. is_moved reads it back."""
    return MOVED_PREFIX + str(branch)


def _from_merge(rework, prefix) -> bool:
    return (isinstance(rework, dict) and rework.get("from") == "merge"
            and isinstance(rework.get("evidence"), str)
            and rework["evidence"].startswith(prefix))


def is_conflict(rework) -> bool:
    """Whether a rework record is the merge step's return for a conflict."""
    return _from_merge(rework, CONFLICT_PREFIX)


def is_moved(rework) -> bool:
    """Whether a rework record is the merge step's return because the base
    branch moved on (factory_merge.decide, while the project merges by risk)."""
    return _from_merge(rework, MOVED_PREFIX)


def _replay_memo(backlog_path, item):
    """meta.json's note of a replay already tried for the row's present
    return ({"for": <rework.at>, "head", "base", "result", "files"}), or
    None. A note for an earlier return does not count."""
    obj = item.get("factory") if isinstance(item, dict) else None
    rework = obj.get("rework") if isinstance(obj, dict) else None
    if not (isinstance(rework, dict) and isinstance(item.get("id"), str)):
        return None
    memo = (ws.read_meta(backlog_path, item["id"]) or {}).get(REPLAY_KEY)
    if (isinstance(memo, dict) and isinstance(memo.get("for"), str)
            and memo["for"] == rework.get("at") and memo.get("result") in ("conflict", "failed")):
        return memo
    return None


def _replay_noted(backlog_path, item, now, base, result, why=None, files=()) -> None:
    """Remember that the replay for the row's present return was tried and
    how it ended (meta.json, REPLAY_KEY), then say so once: a
    replay-conflicted event with the files, or a replay-failed event with
    the reason. The note comes first, so an event is never written on every
    tick. Returns None, the shortcut's "run the stage"."""
    obj = item["factory"]
    shown = [store.one_line(p, core.PATH_MAX) for p in files if isinstance(p, str)]
    ws.note(backlog_path, item["id"], REPLAY_KEY,
            {"for": obj["rework"]["at"], "head": obj["build"]["head"], "base": base,
             "result": result, "files": shown[:fgit.CONFLICT_PATHS_MAX]})
    if result == "conflict":
        events.append(backlog_path, "replay-conflicted", now=now, item=item["id"],
                      head=obj["build"]["head"], base=base, files=shown[:20])
    else:
        events.append(backlog_path, "replay-failed", now=now, item=item["id"],
                      why=fgit.clean(str(why), 300))
    return None


def build_shortcut(item, cfg, data, now, backlog_path):
    """Replay the last build onto the base's new tip when the merge step
    sent the item back because its pull request conflicts (is_conflict) or
    because the base only moved on (is_moved),
    with no run and no attempt. None means "run the build".

    The engine asks this on every tick, before admission, and counts a
    shortcut that raises as a failed attempt. So it never raises (a failure
    is remembered and said once: _replay_noted), and it tries at most once
    for one return: what it found is in meta.json, and a tick that finds
    the note declines without touching git. It runs outside the run slot
    and outside the blackout windows: it starts no model, and each git call
    has its own limit.

    A failure after the note was written (the event of a conflict, say)
    keeps that note: the conflict's files are what the build needs. An
    OSError is said by its kind and strerror, never str(e), which names a
    path in the work folder."""
    try:
        return _replay(item, cfg, now, backlog_path)
    except Exception as e:              # Terminated is a BaseException and passes
        try:
            if _replay_memo(backlog_path, item) is None:
                _replay_noted(backlog_path, item, now, None, "failed", why=_failure_why(e))
        except Exception:               # a row that does not fit, a disk that is full
            pass
        return None


def _failure_why(e) -> str:
    """How build_shortcut says an unexpected failure, with no path."""
    if isinstance(e, OSError):          # never str(e): it names the path
        return type(e).__name__ + (f": {e.strerror}" if e.strerror else "")
    return f"{type(e).__name__}: {e}"


def _memo_kept(backlog_path, item, memo) -> None:
    """Write the replay's note back after a copy that could not be made.
    make starts meta.json again before it can fail, and without the note
    the next tick would replay the same return again, and say so again, on
    every tick while the copy cannot be made. A note that cannot be written
    either changes nothing: the refusal that follows is the same."""
    if memo is None:
        return
    try:
        ws.note(backlog_path, item["id"], REPLAY_KEY, memo)
    except Exception:                   # the work folder itself is what failed
        pass


def _replay(item, cfg, now, backlog):
    """build_shortcut's work. The replay's git runs in a copy nothing has
    run in: ws.make made it in this call, and no build, set-up command or
    verification command is started there. The replayed commit reaches the
    main repository the way a build's does (ws.hold, the history check,
    ws.collect, factory_git.squash, the checks on the finished branch).

    The return must be later than the build record (a strict comparison):
    a clean replay renews the record's time to the tick's, which is the
    merge step's return's when both happen in one tick, and an item put
    back at build by hand after it is no fresh return.

    collect and squash move the item's branch in the main repository before
    the rule checks finish and before the row is written, so a replay that
    gives up leaves the branch at a commit no row names. That is safe:
    continue_head, REPLAY_BRANCH_MOVED and the reviewed-head check of a
    push all decline on the mismatch, and the cost is a full rebuild."""
    obj = item.get("factory") if isinstance(item, dict) else None
    if not isinstance(obj, dict):
        return None
    rework, record, attempts = obj.get("rework"), obj.get("build"), obj.get("attempts")
    if not ((is_conflict(rework) or is_moved(rework)) and isinstance(record, dict)
            and record.get("outcome") == "built"):
        return None
    if isinstance(attempts, dict) and attempts.get("build"):
        return None                     # a retry builds from the base
    head, old_base = record.get("head"), record.get("base")
    built_at, back_at = record.get("at"), rework.get("at")
    if not (all(isinstance(v, str) and _COMMIT.fullmatch(v) for v in (head, old_base))
            and isinstance(built_at, str) and isinstance(back_at, str)
            and back_at > built_at):
        return None
    branch = ws.branch_name(item)
    if record.get("branch") != branch or _replay_memo(backlog, item) is not None:
        return None
    root = stages.project_root(backlog)
    # What prepare refuses the tick for is prepare's to say: no replay, no note.
    if (not cfg["stages"]["verify"]["commands"]
            or ws.under_claude(ws.paths(backlog, item["id"])["dir"])
            or ws.root_problem(backlog, root) is not None
            or top_level_problem(root) is not None):
        return None
    try:
        base = fgit.fetch_base(root, cfg["git"]["remote"], cfg["git"]["branch"])
        problem, _settings = base_settings(root, base)
        if problem is None:
            problem = base_imports_problem(root, base, base_links(root, base))
    except fgit.GitError:
        return None
    if problem is not None:
        return None
    if base == old_base:
        return _replay_noted(backlog, item, now, base, "failed", why=REPLAY_SAME_BASE)
    if fgit.head_of(root, "refs/heads/" + branch) != head:
        return _replay_noted(backlog, item, now, base, "failed", why=REPLAY_BRANCH_MOVED)
    token = ws.new_token()
    try:
        made = ws.make(backlog, item, base, cfg, token)
    except (ws.CopyMoved, ws.CopyEmpty):
        return None                     # the base moved while the copy was made: the next tick
    repo = made["repo"]
    fetched, said = fgit.fetch_one(repo, root, "refs/heads/" + branch, ws.CLONE_TIMEOUT,
                                   config=fgit.NO_HOOKS, env=ws.COPY_GIT_ENV)
    (repo / ".git" / "FETCH_HEAD").unlink(missing_ok=True)
    if fetched != head:
        return _replay_noted(backlog, item, now, base, "failed",
                             why=REPLAY_NOT_FETCHED.format(said=said))
    note_history(backlog, item["id"], repo)
    conflicts = fgit.replay(repo, head, env=ws.COPY_GIT_ENV)
    if conflicts is not None:
        return _replay_noted(backlog, item, now, base, "conflict", files=conflicts)
    if store.stopped(backlog):          # the last point with nothing in the main repository:
        return None                     # no note, so the tick after resume replays
    held = ws.hold(backlog, item["id"], token)
    try:
        problems, new, changed, tests, edits = _branch_problems(item, cfg, backlog, root,
                                                                branch, base, held / "repo")
        if problems or new is None:
            return _replay_noted(backlog, item, now, base, "failed",
                                 why=problems[0] if problems else "nothing was kept")
        facts = _diff_facts(cfg, root, branch, base, new, changed, tests, [], edits)
        reviewed = _carried(obj, cfg, root, old_base, head, base, new)
    finally:
        ws.release(backlog, item["id"], held, token)
    renewed = copy.deepcopy(record)
    renewed.update({key: facts[key] for key in ("base", "head", "files", "lines", "binary",
                                                "classes", "door", "testsChanged")})
    if facts["instructions"]:           # as build_next writes it: only when there is one
        renewed["instructions"] = facts["instructions"]
    else:                               # the record copied above may hold the last build's
        renewed.pop("instructions", None)
    renewed.update(at=store.iso(now), replayed=True)
    return {"stage": "verify",
            "factory": {"build": renewed, "verify": None, "reviewed": reviewed},
            "events": [["build-replayed", {"from": head, "head": new, "base": base,
                                           "files": facts["files"], "lines": facts["lines"]}]]}


def _carried(obj, cfg, root, old_base, head, base, new):
    """The reviewed record a replayed change keeps, naming the new commit and
    marked `carried`, or None when the review has to run again. Only while the
    project merges by risk; only a pass of the very commit that was replayed,
    with a usable rating; and only when the replayed change is the same
    (factory_git.same_change: the base changed none of its files). Then the
    review stage does not run again (factory_review.review_shortcut), and the
    verification does, on the new tree."""
    record = obj.get("reviewed")
    if not (factory_risk.asked(cfg) and isinstance(record, dict)
            and record.get("verdict") == "pass" and record.get("head") == head
            and factory_risk.kept(record.get(factory_risk.FIELD)) is not None):
        return None
    try:
        if not fgit.same_change(root, old_base, head, base, new):
            return None
    except fgit.GitError:
        return None
    return dict(copy.deepcopy(record), head=new, carried=True)


def _leave_patch(backlog_path, item, root, repo, memo) -> None:
    """After a replay that conflicted (`memo`, _replay_memo's): write the
    last build's whole change into the new copy `repo` as LAST_PATCH, a
    patch against the base that build started from, and note in meta.json
    the files that conflicted ("conflicts") and the patch ("lastPatch"), for
    build_input.

    Nothing is written, and the build starts from the base with its
    evidence alone, when the row no longer names the commit the replay
    tried, when git cannot make the patch, when it is longer than
    LAST_PATCH_MAX, when the base's own tree holds a .factory that is not
    a real folder, or when it already holds a .factory/last.patch (never a
    refusal: a refused "workspace" would set the stage aside for every item
    on every tick of this return). The file is new (O_EXCL) and no link is
    followed. Raises OSError or GitError when the copy or meta.json cannot
    be written; the caller refuses the tick."""
    record = (item.get("factory") or {}).get("build")
    if not isinstance(record, dict):
        return
    old_base, head = record.get("base"), record.get("head")
    if head != memo.get("head") or not all(isinstance(v, str) and _COMMIT.fullmatch(v)
                                           for v in (old_base, head)):
        return
    try:
        data = fgit.patch_bytes(root, old_base, head, LAST_PATCH_MAX)
    except (fgit.GitError, ValueError):
        return
    if data is None:
        return
    folder = Path(repo) / ".factory"
    try:
        os.mkdir(folder, 0o755)
    except FileExistsError:             # the base's own tree holds one
        if compat.is_link(folder) or not folder.is_dir():
            return
    try:
        fd = os.open(folder / "last.patch",
                     os.O_WRONLY | os.O_CREAT | os.O_EXCL | compat.O_NOFOLLOW, 0o644)
    except FileExistsError:             # the base's own tree holds one: it is the base's
        return
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    files = [p for p in memo.get("files") or [] if isinstance(p, str)]
    ws.note(backlog_path, item["id"], "conflicts", files[:fgit.CONFLICT_PATHS_MAX])
    ws.note(backlog_path, item["id"], "lastPatch", LAST_PATCH)


def _leave_mock(backlog_path, item, repo) -> None:
    """Write the mock page of the drawing the operator approved into the new
    copy `repo` as MOCK_PAGE, checked again (factory_mock.read), and note it
    in meta.json ("mockPage") for build_input. Nothing is written, and the
    build goes on without it, when there is none, when it is no longer on
    this computer, or when the base's own tree holds a .factory that is not a
    real folder or a file of that name. The file is new (O_EXCL) and no link
    is followed. Raises OSError as _leave_patch does."""
    import factory_wireframe
    if factory_wireframe.approved(item.get("factory")) is None:
        return
    page = factory_mock.read(backlog_path, item)
    if page is None:
        return
    folder = Path(repo) / ".factory"
    try:
        os.mkdir(folder, 0o755)
    except FileExistsError:
        if compat.is_link(folder) or not folder.is_dir():
            return
    try:
        fd = os.open(folder / Path(MOCK_PAGE).name,
                     os.O_WRONLY | os.O_CREAT | os.O_EXCL | compat.O_NOFOLLOW, 0o644)
    except FileExistsError:
        return
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(page)
    ws.note(backlog_path, item["id"], "mockPage", MOCK_PAGE)


def build_prepare(item, cfg, ctx) -> None:
    """Refuse the tick (factory.NotNow, never an attempt) when the build
    cannot start now; else make a new attempt on the fetched base and run
    the set-up commands there.

    Every attempt is new: the spec chose a fresh token (factory_workspace
    .new_token) and named <item>/build/<token>/repo as the run's working
    folder, and make removes whatever the item's work folder held and
    makes that copy, its home and its TMPDIR, none of which an earlier
    profile named. So a process an earlier attempt left running cannot
    write where git runs. A retry after a time-out, a stop, an interruption
    or a thrown-away result gets a copy of the base. A return from verify,
    from the review or from the operator gets a copy that also holds the
    last build's one commit, when that is safe (continue_head): the copy is
    as new, and what it holds beyond the base is a commit the launcher made.

    The set-up commands' log and profile go in ctx["runDir"], outside the
    work folder. Whatever leaves here by an exception (a refusal, a stop or
    a SIGTERM through ctx["check"], a failure) removes the run folder this
    made first, so a refused tick leaves none. ctx["check"] is called before
    the fetch, before the copy is made and after it (and is the set-up's
    heartbeat); what it raises passes.

    With the sandbox on, a set-up command whose program on PATH the profile
    would not let run (factory_workspace.program_problem: a link into a
    folder it closes, a uv tool's or pipx's in ~/.local/bin) refuses the
    tick ("setup") before the fetch, naming the folder to add to
    workspace.read.

    The project's committed settings are read at the base, in the main
    repository (base_settings): anything a build cannot run beside refuses
    the tick ("settings"), and so does git failing to read them. The base's
    symbolic links are read (base_links): more than factory_git.LINKS_MAX,
    or a link git cannot read, refuses the tick ("workspace"), so no build
    is spent on a base validate cannot check; for the same reason so do
    instruction files whose imports cannot all be read at the base within
    the bounds (base_imports_problem, "imports"). A project folder that is
    not its repository's top level refuses it before the fetch
    (top_level_problem, "workspace"). A copy that moved or came
    empty is "fetch"; any other failure to make the work folder, or to use
    a set-up write folder or profile (a ValueError from the set-up, said
    without its path), is "workspace". The size of the copy's .git is
    recorded in meta.json ("gitBytes", note_history) for validate.

    A set-up that failed on a base, or that changed the clone's settings
    (settings_after_setup, against a snapshot taken right after make), is
    remembered in meta.json ("setupFailed": {"base", "at", "ran", "check",
    "detail"}; make rewrites the file) and refused again at once, without a
    clone, while the base and what the set-up runs (setup_digest) are the
    same and the refusal is less than an hour old. With the sandbox on, the
    set-up runs with the main repository hidden and may not write the
    copy's .claude, .git/hooks or git configuration (setup_denied): the
    build's own claude process is not sandboxed and loads the one and may
    run git over the other after the last check. So a set-up that installs
    hooks or writes the copy's config (git submodule init, git lfs install
    --local, a hook installer setting core.hooksPath) fails, and a set-up
    failure's detail ends with SETUP_DENIED_NOTE and
    factory_workspace.HOME_CLOSED_NOTE. The snapshot comparison stays: it is
    the guard when the sandbox is off.

    A note that the replay of a conflicting pull request was tried for this
    return (build_shortcut) is read before make and written back after it,
    so the shortcut does not try again. After a replay that conflicted, the
    last build's change is left in the new copy as .factory/last.patch
    (_leave_patch), on every attempt of that return: the copy itself is at
    the base. The mock page of the approved drawing, when there is one, is
    left there as .factory/mock.html (_leave_mock), on every attempt.

    However the set-up ends, what its commands left running is ended
    (factory_workspace.end_left_behind), and make ends what earlier
    attempts and passes left before it removes their folders."""
    import factory                      # at call time: factory imports this module's registry
    NotNow = factory.NotNow
    backlog, root, now = ctx["backlog_path"], ctx["root"], ctx["now"]
    if not cfg["stages"]["verify"]["commands"]:
        raise NotNow("verify", "no verification command is set (stages.verify.commands)")
    p = ws.paths(backlog, item["id"])
    if ws.under_claude(p["dir"]):
        raise NotNow("workspace", "the work folder is under a .claude folder, where Claude "
                                  "Code refuses a build's writes")
    token = _attempt_token(backlog, item["id"], ctx.get("spec"))
    problem = ws.root_problem(backlog, root)
    if problem is not None:
        raise NotNow("workspace", problem)
    problem = top_level_problem(root)
    if problem is not None:
        raise NotNow("workspace", problem)
    problem = fexec.shell_problem() if compat.WINDOWS else fexec.sandbox_problem()
    if problem is not None:
        raise NotNow("shell" if compat.WINDOWS else "sandbox", _one_line(problem))
    if store.sandboxed(cfg) and cfg["workspace"]["setup"]:
        problem = ws.program_problem(backlog, cfg, [c["run"] for c in cfg["workspace"]["setup"]],
                                     hide=[os.fspath(root)])
        if problem is not None:
            raise NotNow("setup", _one_line(problem))
    ctx["check"]()
    try:
        base = fgit.fetch_base(root, cfg["git"]["remote"], cfg["git"]["branch"])
    except fgit.GitError as e:
        raise NotNow("fetch", e.text or e.kind) from None
    try:
        problem, _settings = base_settings(root, base)
    except fgit.GitError as e:
        raise NotNow("settings", f"the project's settings could not be read at the base: "
                                 f"{e.text or e.kind}") from None
    if problem is not None:
        raise NotNow("settings", problem)
    try:
        links = base_links(root, base)
    except fgit.GitError as e:
        raise NotNow("workspace", LINKS_UNREAD.format(why=e.text or e.kind)) from None
    problem = base_imports_problem(root, base, links)
    if problem is not None:
        raise NotNow("imports", problem)
    ran = setup_digest(cfg)
    remembered = _remembered(backlog, item["id"], base, ran, now)
    if remembered is not None:
        raise NotNow(remembered["check"], remembered["detail"])
    memo = _replay_memo(backlog, item)      # read now: make starts meta.json again
    ctx["check"]()
    run_dir = Path(ctx["runDir"])
    made_here = not run_dir.exists()
    ready = False
    try:                                # never an except BaseException: Terminated passes
        try:
            made = ws.make(backlog, item, base, cfg, token,
                           head=continue_head(item, root, base))
            note_history(backlog, item["id"], made["repo"])
            if memo is not None:
                ws.note(backlog, item["id"], REPLAY_KEY, memo)
                if memo["result"] == "conflict":
                    _leave_patch(backlog, item, root, made["repo"], memo)
            _leave_mock(backlog, item, made["repo"])
        except (ws.CopyMoved, ws.CopyEmpty) as e:    # the base moved: the next tick tries again
            _memo_kept(backlog, item, memo)
            raise NotNow("fetch", e.text or e.kind) from None
        except fgit.GitError as e:      # a grafts file, a disk that is full
            _memo_kept(backlog, item, memo)
            raise NotNow("workspace", e.text or e.kind) from None
        except (RuntimeError, OSError) as e:     # a temporary root another user made, a full disk
            _memo_kept(backlog, item, memo)
            raise NotNow("workspace", _one_line(e)) from None
        ctx["check"]()
        commands = cfg["workspace"]["setup"]
        if commands:
            before = settings_snapshot(made["repo"])
            run_dir.mkdir(parents=True, exist_ok=True)
            folders = {"checkout": made["repo"], "home": made["home"], "tmp": made["tmp"],
                       "token": token}
            try:
                failed = ws.setup(backlog, item["id"], cfg, made["repo"], run_dir / "setup.log",
                                  uuid.uuid4().hex,
                                  time.monotonic() + sum(c["timeoutSeconds"] for c in commands),
                                  on_heartbeat=ctx["check"], heartbeat_seconds=HEARTBEAT_SECONDS,
                                  hide=[os.fspath(root)], folders=folders,
                                  deny_write=setup_denied(made["repo"]))
            except RuntimeError as e:
                raise NotNow("workspace", _one_line(e)) from None
            except ValueError:
                raise NotNow("workspace", SETUP_UNUSABLE) from None
            finally:                    # whatever ended the set-up: nothing is swallowed
                ws.end_left_behind(backlog, item["id"], "build", made)
            if failed is not None:
                detail = f"{failed['name']} failed: {_failure_line(failed)}"
                if store.sandboxed(cfg):
                    detail += " " + SETUP_DENIED_NOTE + " " + ws.HOME_CLOSED_NOTE
                _remember(backlog, item["id"], base, ran, now, "setup", detail)
                raise NotNow("setup", detail)
            detail = settings_after_setup(made["repo"], before)
            if detail is not None:
                _remember(backlog, item["id"], base, ran, now, "settings", detail)
                raise NotNow("settings", detail)
        ready = True
    finally:
        if not ready and made_here:
            shutil.rmtree(run_dir, ignore_errors=True)


# ------------------------------------------------------------------ input ----

def build_input(item, cfg, data, ctx) -> dict:
    """What the build run reads as input.json. The branch and base are the
    work folder's (meta.json, written by prepare's make). The profile and
    the project's build notes are named only when they exist at the base.
    `continues` says whether the earlier build's work is here: as the copy's
    one commit (meta.json's "continues", written by make), or as the patch
    prepare left after a replay that conflicted (`lastPatch`, with the files
    in `conflicts`). `wireframe` is the drawing the operator approved, or
    null: a drawing nobody approved is never given. `mockPage` names its mock
    page in the copy when prepare left one there, or is null: the page itself
    is never in the input. `backlogItems` is every other item of the backlog
    (id, name and status), only while the build is asked for what it noticed
    (factory_noticed). `operatorNotes` is what
    they wrote after that, when they sent a finished build back, oldest
    first."""
    import factory_decisions as decisions
    import factory_wireframe
    backlog, root = ctx["backlog_path"], ctx["root"]
    meta = ws.read_meta(backlog, item["id"]) or {}
    branch, base = meta.get("branch"), meta.get("base")
    if not (isinstance(branch, str) and isinstance(base, str)):
        raise core.BacklogError("the item's work folder has no branch and base")
    obj = item.get("factory") or {}
    triage = obj.get("triage") if isinstance(obj.get("triage"), dict) else {}
    rework = obj.get("rework") if isinstance(obj.get("rework"), dict) else {}
    patch = meta.get("lastPatch") == LAST_PATCH
    conflicts = meta.get("conflicts") if patch and isinstance(meta.get("conflicts"), list) else []
    payload = {
        "item": {key: item.get(key) for key in ("id", "name", "description")},
        **decisions.given(obj),
        "wireframe": factory_wireframe.approved(obj),
        "mockPage": MOCK_PAGE if meta.get("mockPage") == MOCK_PAGE else None,
        "operatorNotes": factory_wireframe.operator_notes(obj),
        "triage": {key: triage.get(key) for key in ("taskType", "complexity", "door")},
        "verify": [{"name": c["name"], "run": c["run"]}
                   for c in cfg["stages"]["verify"]["commands"]],
        "protected": protected_patterns(cfg, backlog, root),
        "branch": branch,
        "base": base,
        "evidence": rework.get("evidence"),
        "evidenceFrom": rework.get("from"),
        "continues": meta.get("continues") is True or patch,
        "conflicts": [path for path in conflicts if isinstance(path, str)],
        "lastPatch": LAST_PATCH if patch else None,
        "profilePath": PROFILE_PATH if fgit.exists_in(root, base, PROFILE_PATH) else None,
        "skillPath": SKILL_PATH if fgit.exists_in(root, base, SKILL_PATH) else None,
    }
    if store.noticed_on(cfg):
        payload["backlogItems"] = noticed.others(item, data)
        payload["noticedBefore"] = noticed.before(item, "build")
    payload.update(stages.previous_problem(item))
    return factory_steps.told(payload, item)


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


def _door(changed, cfg, own=False):
    """{"name", "matched"} of the first door in force one of whose paths
    matches a changed path (a rename's old name too), else None. With
    `own`, only the doors the config itself holds (oneWayDoors) are asked,
    one that replaces a built-in door by name included: what an allowed
    instruction edit is held to, since it trips no built-in door and a
    project's own door is in force as written."""
    names = [p for entry in changed for p in (entry["path"], entry.get("old")) if p]
    mine = {door.get("name") for door in (cfg or {}).get("oneWayDoors") or []
            if isinstance(door, dict)}
    for door in doors.active(cfg):
        if own and door.get("name") not in mine:
            continue
        for pattern in door.get("paths") or []:
            for path in names:
                if doors.path_matches(pattern, path):
                    return {"name": str(door.get("name")),
                            "matched": store.one_line(f"path {path}", core.PATH_MAX)}
    return None


FOLDED = ("two paths of the branch's tree are one name on a disk that ignores case and Unicode "
          "form (macOS's), so a checkout would hold only one of them: {names}. Rename one")
LINK_OUT = ("the change adds or retargets a symbolic link that leads out of the repository "
            "(an absolute target, one that climbs above the root, or one whose target climbs "
            "after a name, as in d/../x): {names}")


def _names_folded(listing) -> dict:
    """{folded name: the names as written} of every path of a tree listing
    (factory_git.listing) and every folder above one."""
    out = {}
    for _mode, path in listing:
        parts = path.split("/")
        for n in range(1, len(parts) + 1):
            name = "/".join(parts[:n])
            out.setdefault(_fold(name), set()).add(name)
    return out


def fold_collisions(root, base, head) -> list:
    """Each set of paths (files, links, submodules, and the folders above
    them) of `head`'s tree that fold to one name (_fold) and did not already
    at `base`, as "<a> and <b>", sorted. On macOS's disk such paths check out
    as one file, so verify and review would read one name's content under
    the other's (final review B, I-1: a build's testſ/test_core.py replaced
    tests/test_core.py on disk while the diff showed a new file). Names that
    already fold together at the base (a project made on Linux) are the
    project's, not the build's. factory_git.GitError when a tree cannot be
    listed."""
    at_head = _names_folded(fgit.listing(root, head))
    clashing = {key: names for key, names in at_head.items() if len(names) > 1}
    if not clashing:
        return []
    at_base = _names_folded(fgit.listing(root, base))
    return [" and ".join(sorted(names)) for key, names in sorted(clashing.items())
            if not names <= at_base.get(key, set())]


def _leaves(link, target) -> bool:
    """Whether the link `link` (a path in the tree) with `target` leads out
    of the repository: an empty or absolute target, one in which a `..`
    comes after a name (`d/../x`), or one that climbs above the root, read
    lexically from the link's own folder. Why the second: the name may be
    another link, which the kernel follows before it applies the `..`
    (re-review B-1: `d -> ../../..` beside `peek -> d/../../../x`). With
    it, a target is some `..` then names, so the text is what the kernel
    does: a tree holds no entry below a link."""
    if not target or target.startswith("/"):
        return True
    named = False
    for part in target.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if named:
                return True
        else:
            named = True
    path = posixpath.normpath(posixpath.join(posixpath.dirname(link), target))
    return path == ".." or path.startswith("../")


def links_out(root, base, head) -> list:
    """The symbolic links of `head`'s tree, added or retargeted since `base`
    (a path that was a file there included), that lead out of the
    repository (_leaves), sorted. Each target is read from git's object
    (factory_git.links: cat-file), never by opening the checkout's path.
    Why: the review's Read tool and verify's commands would read through
    such a link, and what they read can reach the pull request's text. A
    link that stays inside is allowed, and so is one the base already had.
    factory_git.GitError when the links cannot be read."""
    at_base = fgit.links(root, base)
    return [link for link, target in sorted(fgit.links(root, head).items())
            if at_base.get(link) != target and _leaves(link, target)]


TEST_PATH_LONG = ("the change modifies, deletes or renames away a test whose path is longer "
                  f"than {core.PATH_MAX} characters, which verify could not restore by name: "
                  "{names}. Leave it as it was, or move it to a shorter path first")


def _tests_changed(root, base, changed, patterns) -> list:
    """Each path under the test patterns that existed at the base and was
    modified, type-changed, deleted or renamed away, sorted, whole: one
    longer than core.PATH_MAX is refused by the caller (TEST_PATH_LONG),
    never kept cut, as verify restores these by name. The caller keeps at
    most core.TESTS_CHANGED_MAX."""
    found = set()
    for entry in changed:
        status = entry["status"]
        path = entry.get("old") if status == "R" else entry["path"] if status in "MTD" else None
        if path and any(doors.path_matches(p, path) for p in patterns) \
                and fgit.exists_in(root, base, path):
            found.add(path)
    return sorted(found)


# What GitHub reads in a commit message pushed to it: an issue (#12, the
# full-width \uff0312, GH-12, or its address, so "fixes #12" or "fixes
# https://github.com/o/r/issues/12" closes it once on main) and a mention
# (@name). Spelled out instead, and an address loses its scheme (re-review
# B-7): the title's zero-width breaks (factory_merge.safe's link rule) are
# format characters, which factory_git.squash refuses, and factory_merge
# imports this module.
_REFERENCES = ((re.compile(r"[#\uff03](?=\d)"), "no. "), (re.compile(r"@(?=[A-Za-z0-9])"), "(at)"),
               (re.compile(r"\b(GH)-(?=\d)", re.I), r"\1 "),
               (re.compile(r"\b[A-Za-z][A-Za-z0-9+.-]*://"), ""))


def squash_message(item) -> str:
    """The kept commit's message, built by code from the row, never from the
    result: `<id>: <name>` as one line with no control or format character,
    no issue reference and no mention (_REFERENCES), cut to
    factory_git.SQUASH_MESSAGE_MAX characters."""
    name = item.get("name") or ""
    for pattern, spelled in _REFERENCES:
        name = pattern.sub(spelled, name)
    return store.one_line(f"{item['id']}: {name}", fgit.SQUASH_MESSAGE_MAX)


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


# ------------------------------------------------- the method, after the run ----

NO_STREAM = "method: the run reported no sub-agent facts, so the method cannot be checked"
STREAM_CUT = ("method: the run's list of tasks is not whole (more than {most}, or a start "
              "line too long to read), so the method cannot be checked")
DIRECT_AGENT = "method: a direct build started a sub-agent"
OTHER_TYPES_NAMED = 5


def _tasks(stream) -> list:
    tasks = stream.get("tasks") if isinstance(stream, dict) else None
    return [t for t in tasks if isinstance(t, dict)] if isinstance(tasks, list) else []


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _depth_one(task) -> bool:
    depth = task.get("depth")
    return _whole(depth) and depth == 1


def _shown(name) -> str:
    """A sub-agent type, a task type or a model family from the stream as
    one plain short line (store.one_line): the runner cuts a type but does
    not make it plain, and these reach the row, an event and Telegram.
    `unnamed` for none."""
    text = store.one_line(name, 60) if isinstance(name, str) else ""
    return text or "unnamed"


def _is_shell(task) -> bool:
    """A shell command's task line (measured 2026-12-23, Claude Code 2.1.327:
    a command that runs 2 seconds or more prints one where the background
    switch is not set): the task type, and no sub-agent type."""
    return task.get("taskType") == factory_runner.SHELL_TASK and task.get("type") is None


def _is_agent(task) -> bool:
    return task.get("taskType") == factory_runner.AGENT_TASK


def _above(stats, key, least) -> bool:
    """Whether the result line's own total `key` is a whole number above
    `least`. A total the runner could not read (None) says nothing."""
    value = stats.get(key) if isinstance(stats, dict) else None
    return _whole(value) and value > least


def stream_problems(stream, model, method, outcome, continues=False) -> list:
    """What the run's own record (the engine's _stream_facts: the runner's
    task_started facts, its count of result lines, the result line's own
    totals, the bill's model ids) shows against the method. Each sentence
    throws the result away, and every text taken from the stream in it is
    one plain line (_shown).

    A direct build has no sub-agent tool, and no facts at all is no
    problem. It is thrown away only for a line that is positively a
    sub-agent's: an entry with a sub-agent type or a sub-agent's task type.
    It is judged by its lines only: the result's totals are never read for
    it. A shell command's task line, in the background too (a 0.17.x build
    could start one, and what it leaves is ended by the run's mark), a line
    of a kind nobody measured and a cut list are not sub-agents. Why:
    charging a direct build for a new kind of CLI line threw away every
    build whose commands ran 2 seconds (final review A, C-1), and nobody
    has seen the totals of a long run that compacted.

    A full build fails closed: without the facts, or with a list that is
    not whole (a missing value is not "whole"), nothing can be shown, so
    nothing passes. A shell command's line in the foreground is no problem
    (the runner does not list it). Then, in this order: no task of a kind
    nobody measured (the runner's hold comes first in a real tick; this
    stays closed for a result that reaches validate another way); only the
    four roles ran; no sub-agent in the background (the fact must be False)
    and no command either; exactly one result line (a background agent
    that ends late prints a second); every sub-agent at depth 1; the bill
    names one model family, the build's (factory_governor.family); and,
    for a `built` outcome, an architect and a reviewer ran. A `blocked`
    build may have stopped before either, and a build that continues an
    earlier one (`continues`) fixes what the evidence shows without a new
    spec: it needs a reviewer and no architect.

    For a full build the result line's totals (`subagentStats`) are a
    second net under the lines, in the same sentences: an agent started in
    the background, a depth above 1, a type outside the four roles with a
    count above 0. They are the closed fallback, as the rule on a task of an
    unknown kind is: in a real tick, totals that count what no line shows
    are the runner's `unverified` hold (factory_runner._unseen) and never
    reach validate, so the totals charge no item by themselves; these rules
    hold a result that reaches validate another way. A total that is None
    is ignored, and `spawned` is never compared with the number of lines
    (one measured stream had 12 lines and `spawned` 11)."""
    raw = stream.get("tasks") if isinstance(stream, dict) else None
    stats = stream.get("subagentStats") if isinstance(stream, dict) else None
    if method != "full":
        named = any(isinstance(task.get("type"), str) or _is_agent(task)
                    for task in _tasks(stream))
        return [DIRECT_AGENT] if named else []
    if not (isinstance(raw, list) and _whole(stream.get("resultLines"))
            and isinstance(stream.get("models"), list)
            and (stats is None or isinstance(stats, dict))):
        return [NO_STREAM]
    tasks = _tasks(stream)
    if len(tasks) != len(raw):                      # an entry that is not an object
        return [NO_STREAM]
    if stream.get("tasksCut") is not False:
        return [STREAM_CUT.format(most=factory_runner.TASKS_MAX)]
    stats = stats or {}
    shells = [task for task in tasks if _is_shell(task)]
    agents = [task for task in tasks if _is_agent(task)]
    problems = []
    unknown = []
    for task in tasks:
        if not (_is_shell(task) or _is_agent(task)):
            shown = _shown(task.get("taskType"))
            if shown not in unknown:
                unknown.append(shown)
    if unknown:
        more = len(unknown) - OTHER_TYPES_NAMED
        problems.append("method: the run started a task of a kind nobody measured: "
                        + ", ".join(unknown[:OTHER_TYPES_NAMED])
                        + (f" and {more} more" if more > 0 else ""))
    by_type = stats.get("by_type")
    others = []
    counted = ([name for name, number in by_type.items() if _whole(number) and number > 0]
               if isinstance(by_type, dict) else [])    # a pair that counts nothing names none
    for kind in [task.get("type") for task in agents] + counted:
        if not (isinstance(kind, str) and kind in core.BUILD_ROLES):
            shown = _shown(kind)
            if shown not in others:
                others.append(shown)
    if others:
        more = len(others) - OTHER_TYPES_NAMED
        problems.append("method: a sub-agent of another type than the four roles ran: "
                        + ", ".join(others[:OTHER_TYPES_NAMED])
                        + (f" and {more} more" if more > 0 else ""))
    if (any(task.get("backgrounded") is not False for task in agents)
            or _above(stats, "started_in_background", 0)):
        problems.append("method: a sub-agent ran in the background")
    if any(task.get("backgrounded") is not False for task in shells):
        problems.append("method: a command ran as a background task")
    if stream["resultLines"] != 1:
        problems.append(f"method: the run printed {stream['resultLines']} result lines, not one")
    off = next((task for task in agents if not _depth_one(task)), None)
    if off is not None:
        depth = off.get("depth")
        problems.append("method: a sub-agent ran at "
                        + (f"depth {depth}" if _whole(depth) else "an unknown depth") + ", not 1")
    elif _above(stats, "max_depth", 1):
        problems.append(f"method: a sub-agent ran at depth {stats['max_depth']}, not 1")
    families = sorted({_shown(str(governor.family(name))) for name in stream["models"]})
    own = governor.family(model)
    if not families:
        problems.append("method: the run's bill names no model")
    elif families != [own]:
        problems.append(f"method: the run's bill names another model family than {model}: "
                        + ", ".join(f for f in families if f != own))
    if outcome == "built":
        ran = {task.get("type") for task in agents if isinstance(task.get("type"), str)}
        needed = ("reviewer",) if continues else ("architect", "reviewer")
        problems += [f"method: no {role} ran" for role in needed if role not in ran]
    return problems


def agent_counts(stream) -> dict:
    """How many sub-agents of each role the run started, for the row (each
    at most core.AGENTS_MAX)."""
    tasks = _tasks(stream)
    return {role: min(sum(1 for task in tasks if task.get("type") == role), core.AGENTS_MAX)
            for role in core.BUILD_ROLES}


def reviewed_last(stream) -> bool:
    """Whether a reviewer started after the last implementer did (and at
    all): recorded, and given to the factory's review."""
    kinds = [task.get("type") for task in _tasks(stream)]
    if "reviewer" not in kinds:
        return False
    last = len(kinds) - 1 - kinds[::-1].index("reviewer")
    return "implementer" not in kinds[last + 1:]


def row_surfaces(surfaces) -> list:
    """A result's surfaces as the row keeps them: kind, name and status, and
    why (cut to core.SURFACE_WHY_ROW_MAX) for one left out. The full
    entries stay in the run folder's build.json."""
    out = []
    for surface in surfaces or []:
        entry = {key: surface[key] for key in ("kind", "name", "status")}
        if surface["status"] == "left-out":
            entry["why"] = surface["why"][:core.SURFACE_WHY_ROW_MAX]
        out.append(entry)
    return out


FIXED_KINDS_MISSING = ("surfaces: a full build must carry an entry for each of "
                       + ", ".join(core.SURFACE_FIXED_KINDS) + "; missing: {kinds}")
DOC_NOTE_FILES = ("CLAUDE.md", "AGENTS.md")
DOC_NOTE_MODES = ("100644", "100755")     # a regular file in git's tree, never a link


def _surface_problems(result, changed, method) -> list:
    """The result's surfaces against git (not their shape, which is
    _surfaces_problems): every path of a `changed` surface is a path the
    finished diff `changed` (factory_git.changed) touched (a rename's old
    name too), compared as the disk compares names (store.fold_name), as
    text, never opened; and a full build answers each of
    core.SURFACE_FIXED_KINDS."""
    surfaces = result.get("surfaces") or []
    touched = {store.fold_name(path) for entry in changed
               for path in (entry["path"], entry.get("old")) if path}
    problems = []
    for n, surface in enumerate(surfaces):
        if surface["status"] != "changed":
            continue
        problems += [f"surfaces[{n}].paths: {store.one_line(path, 200)} is not a path the "
                     "change touched"
                     for path in surface.get("paths") or []
                     if store.fold_name(path) not in touched]
    if method == "full":
        have = {surface["kind"] for surface in surfaces}
        missing = [kind for kind in core.SURFACE_FIXED_KINDS if kind not in have]
        if missing:
            problems.append(FIXED_KINDS_MISSING.format(kinds=", ".join(missing)))
    return problems


def _note_file_mode(root, commit, path):
    """The mode of `path` at `commit` when it is a file a note may name and
    a build in the mode `edit` may edit: a path inside the repository
    (factory_git.check_path) that ends in exactly CLAUDE.md or AGENTS.md
    (DOC_NOTE_FILES, no fold: another case is another name to git) at which
    `commit` holds a regular file (DOC_NOTE_MODES: not a folder, not a
    link; factory_git.mode_of, by path). Else None, also for anything git
    cannot answer."""
    try:
        fgit.check_path(path)
        if posixpath.basename(path) not in DOC_NOTE_FILES:
            return None
        mode = fgit.mode_of(root, commit, path)
    except (ValueError, fgit.GitError):
        return None
    return mode if mode in DOC_NOTE_MODES else None


def kept_doc_notes(result, root, base) -> tuple:
    """Which of a result's docNotes are kept, as (kept, dropped): a note is
    kept when its path, a path inside the repository (factory_git.check_path),
    ends in exactly CLAUDE.md or AGENTS.md (no fold: another case is another
    name to git) and `base` holds a regular file there (DOC_NOTE_MODES: not
    a folder, not a link; factory_git.mode_of, by path). Anything git cannot
    answer counts as not there. A note that fails is dropped, never a
    problem: a note is advice to the operator that code never applies, so
    its file's spelling does not throw a build away. `dropped` is how many."""
    kept = []
    notes = result.get("docNotes") or []
    for note in notes:
        if _note_file_mode(root, base, note["file"]) is not None:
            kept.append(copy.deepcopy(note))
    return kept, len(notes) - len(kept)


# ------------------------------------------------ the instruction edits ----

# What the mode `edit` (stages.build.instructions) opens of PROTECTED: the
# two names a note may name (DOC_NOTE_FILES), at any depth. Every other
# pattern stays closed, so a CLAUDE.md under .claude, .github or .factory is
# protected in both modes.
INSTRUCTION_OPENED = ("CLAUDE.md", "**/CLAUDE.md", "AGENTS.md", "**/AGENTS.md")
# What an added line of an instruction file may not hold, by Unicode
# category: a reader of the pull request cannot see it, and an agent would
# read it. A tab passes, and so does one of the two joiners a plain line may
# hold (factory_stages.JOINERS) after another character (INSTRUCTION_JOINERS
# below). A code fence passes too, which a result's text
# may not hold (factory_stages.plain_line_problem): an instruction file
# shows its commands in fenced blocks. Cn is what Python's Unicode data does
# not know, so a character newer than that data is refused too.
INSTRUCTION_UNSEEN = {"Cc": "a control character", "Cf": "a format character",
                      "Co": "a private-use character", "Zl": "a line separator",
                      "Zp": "a paragraph separator", "Cs": "a lone surrogate",
                      "Cn": "an unassigned character"}
# Characters of a letter's, a symbol's or a mark's category that show as
# blank space or as nothing: the Hangul fillers, the empty braille pattern
# and the two Khmer inherent vowels.
INSTRUCTION_BLANK = ("\u115f", "\u1160", "\u3164", "\uffa0", "\u2800", "\u17b4", "\u17b5")
# Characters of a mark's category that show as nothing. A run of variation
# selectors can carry a hidden text after one letter, so every one is refused
# but the two that say how an emoji is drawn (U+FE0E, U+FE0F). Those two and
# the two joiners are needed, one at a time, by emoji and by real scripts:
# one passes after any other character, and is refused at a line's start and
# right after another of the four, but for one pair: U+FE0F and then one
# U+200D, which joins emoji such as the rainbow flag (EMOJI_PAIR).
INSTRUCTION_SELECTORS = (("\ufe00", "\ufe0d"), ("\U000e0100", "\U000e01ef"),
                         ("\u180b", "\u180d"), ("\u180f", "\u180f"))
GRAPHEME_JOINER = "\u034f"
INSTRUCTION_JOINERS = stages.JOINERS + ("\ufe0e", "\ufe0f")
EMOJI_PAIR = ("\ufe0f", "\u200d")
NOT_UTF8 = "bytes that are not UTF-8 text (U+FFFD)"
INSTRUCTIONS_TOO_MANY = ("the change edits {n} instruction files, and a build may edit at most "
                         "{most}: {names}")
INSTRUCTION_BINARY = ("{file}: git counts the file as binary, and a build may edit an "
                      "instruction file only as text")
INSTRUCTIONS_NO_BOUND = ("stages.build.maxInstructionLines is not a whole number, so the size "
                         "of the instruction edit cannot be checked")
INSTRUCTIONS_TOO_LONG = ("the change adds and removes {n} lines of instruction files, and "
                         "stages.build.maxInstructionLines allows {most}: {names}")
INSTRUCTIONS_TOO_MANY_CHARS = ("the lines the change adds to instruction files hold {n} "
                               "characters together, and a build may add at most {most}: {names}")
INSTRUCTION_UNREAD = ("{file}: the file could not be read at the {side} (it is larger than "
                      "{most} bytes, or git could not show it), so its edit cannot be checked")
INSTRUCTION_IMPORT = ("{file}: the change adds an @ import, and a build may add none to an "
                      "instruction file: {names}")
INSTRUCTION_AT_ADDED = ("{file}: added line {n} holds an @, and a build may add no line with one "
                        "to an instruction file: where an @ stands decides whether it is an "
                        "import")
INSTRUCTION_NOT_PLAIN = ("{file}: added line {n} holds {what}, which a reader of the pull "
                         "request cannot see")
INSTRUCTION_LINES_UNREAD = "{file}: git could not show the lines of the edit: {why}"


def instruction_named(path) -> bool:
    """Whether the last segment of `path` folds (factory_store.fold_name) to
    one of INSTRUCTION_NAMES: a file Claude Code loads as instructions by
    its name, in any folder, in any case and Unicode form. Wider than what
    a build may edit (instruction_edits) on purpose: the review puts back
    every file it would load."""
    if not isinstance(path, str) or not path:
        return False
    return _fold(path).split("/")[-1] in {_fold(name) for name in INSTRUCTION_NAMES}


def still_closed(patterns) -> list:
    """`patterns` (protected_patterns' list, which starts with PROTECTED)
    without what the mode `edit` opens: PROTECTED's own INSTRUCTION_OPENED
    entries. What comes after PROTECTED (the backlog's folder, the project's
    own `protected` list) stays whole, so a project that writes CLAUDE.md
    into its own list keeps it closed."""
    return [pattern for n, pattern in enumerate(patterns)
            if n >= len(PROTECTED) or pattern not in INSTRUCTION_OPENED]


def instruction_edits(root, base, head, changed, cfg) -> list:
    """The allowed instruction edits among `changed` (factory_git.changed's
    list for `base` to `head`), each {"file", "added", "deleted"}: the path
    as git stores it and git's two counts (factory_git.line_counts), sorted
    by `file`. The one place that decides it: the build's validate, its
    record, the review's prepare and the pull request all ask here.

    A changed path is an allowed edit when all of these hold, each read
    from git in the main repository, never from a copy:

    - the mode is `edit` (factory_store.instruction_mode);
    - git's status for it is a modification: not added, not deleted, not a
      change of type, and neither name of a rename or a copy;
    - it ends in exactly CLAUDE.md or AGENTS.md, and `base` and `head` both
      hold a regular file there, with the same mode (_note_file_mode);
    - no pattern that stays closed matches it (still_closed of PROTECTED and
      the config's own `protected` list): .claude/CLAUDE.md is under
      .claude/**, which the mode does not open;
    - it is at most core.PATH_MAX characters, so a row can hold it.

    A file git counts as binary is returned with both counts None, so that
    instruction_problems refuses it by name. Never raises: a path git cannot
    answer about is not allowed, and when git cannot count the lines nothing
    is. Two git calls for each path that passes the tests on its text, and
    one for the counts: a base holds at most IMPORT_FILES_MAX instruction
    files (base_imports_problem refuses more before a build starts)."""
    if store.instruction_mode(cfg) != "edit":
        return []
    try:
        closed = still_closed(list(PROTECTED) + list(cfg.get("protected") or []))
        other_names = {entry.get("old") for entry in changed if entry.get("old")}
        found = []
        for entry in changed:
            path = entry.get("path")
            if (entry.get("status") != "M" or entry.get("old") or not isinstance(path, str)
                    or path in other_names or len(path) > core.PATH_MAX
                    or _protected(path, closed)):
                continue
            mode = _note_file_mode(root, base, path)
            if mode is not None and _note_file_mode(root, head, path) == mode:
                found.append(path)
        counts = fgit.line_counts(root, base, head) if found else {}
    except (fgit.GitError, ValueError, TypeError, AttributeError):
        return []
    edits = []
    for path in sorted(found):
        if path in counts:
            added, deleted = counts[path] or (None, None)
            edits.append({"file": path, "added": added, "deleted": deleted})
    return edits


def without_edits(changed, edits) -> list:
    """`changed` (factory_git.changed's list) without the entries whose
    path is an allowed instruction edit's file (instruction_edits)."""
    files = {edit["file"] for edit in edits}
    return [entry for entry in changed if entry["path"] not in files]


def _import_tokens(text) -> list:
    """Each @ token of `text` as imports_problem's parser takes it (_IMPORT),
    with its readings (_readings), in order: [(token, [reading])]. Nothing
    is left out for where it leads, so a token for the home folder or for a
    path outside the repository counts too."""
    return [(match.group(1), _readings(match.group(1))) for match in _IMPORT.finditer(text)]


def _unseen_kind(char, before):
    """In words, what a reader cannot see of `char` after the character
    `before` ("" at a line's start), or None. `before` passed already
    (_unseen stops at the first character that does not), so a U+FE0F there
    follows a character that is none of INSTRUCTION_JOINERS. See _unseen."""
    if char in INSTRUCTION_JOINERS:
        if (before, char) == EMOJI_PAIR or (before and before not in INSTRUCTION_JOINERS):
            return None
        return ("a joiner or an emoji selector at the start of the line or right after "
                "another one")
    if any(first <= char <= last for first, last in INSTRUCTION_SELECTORS):
        return "a variation selector"
    if char == GRAPHEME_JOINER:
        return "a combining grapheme joiner"
    if char in INSTRUCTION_BLANK:
        return "a blank character"
    return None if char == "\t" else INSTRUCTION_UNSEEN.get(unicodedata.category(char))


def _unseen(line):
    """What `line` holds that a reader of the pull request cannot see, in
    words with the character's number, or None: the first character of a
    category in INSTRUCTION_UNSEEN (a tab passes), in INSTRUCTION_BLANK or
    INSTRUCTION_SELECTORS, the combining grapheme joiner, one of
    INSTRUCTION_JOINERS at the line's start or right after another of them
    (but for EMOJI_PAIR),
    or U+FFFD, which is what git's output holds where the file's bytes are
    not UTF-8 (a lone surrogate written to a file is such bytes). Not found:
    a combining mark over a visible letter, a line of only spaces, a
    carriage return at a line's end (git's reader strips it), and a single
    joiner or emoji selector, or EMOJI_PAIR, after another character."""
    before = ""
    for char in line:
        if char == "\ufffd":
            return NOT_UTF8
        what = _unseen_kind(char, before)
        if what is not None:
            return f"{what} (U+{ord(char):04X})"
        before = char
    return None


def _instruction_text(root, commit, path):
    """The text of the instruction file `path` at `commit` as the import
    reader reads it (UTF-8, a byte that is not replaced, a byte-order mark
    dropped), or None when it is larger than IMPORT_READ_MAX bytes or git
    cannot show it."""
    try:
        data = fgit.show(root, commit, path, IMPORT_READ_MAX)
    except (fgit.GitError, ValueError, OSError):    # OSError: no temporary file for git
        return None
    if data is None:
        return None
    text = data.decode("utf-8", "replace")
    return text[1:] if text.startswith("\ufeff") else text


def _edit_problems(root, base, head, path) -> tuple:
    """(problems, characters) for one allowed edit that git counts as text:
    its file read at both commits (INSTRUCTION_UNREAD), no @ token at the
    head with a reading the base's tokens do not give (INSTRUCTION_IMPORT),
    else no added line with an @ at all (INSTRUCTION_AT_ADDED, the first
    such line: the token check compares whole files, so it does not see a
    code span taken off a token the file held), and no added line with
    something unseen (INSTRUCTION_NOT_PLAIN, the first such line). Stated
    limit: a change of other lines that makes an untouched @ line an import
    (a fence line removed around it) is not seen. `characters` is how many
    the added lines hold, without their line ends. The lines come from git
    by path (factory_git.changed_lines_cut)."""
    shown = store.one_line(path, 200)
    texts = {}
    for side, commit in (("base", base), ("head", head)):
        texts[side] = _instruction_text(root, commit, path)
        if texts[side] is None:
            return [INSTRUCTION_UNREAD.format(file=shown, side=side, most=IMPORT_READ_MAX)], 0
    problems = []
    known = {reading for _token, readings in _import_tokens(texts["base"])
             for reading in readings}
    new = []
    for token, readings in _import_tokens(texts["head"]):
        if any(reading not in known for reading in readings) and "@" + token not in new:
            new.append("@" + token)
    if new:
        problems.append(INSTRUCTION_IMPORT.format(file=shown, names=_named(new)))
    try:
        lines, cut = fgit.changed_lines_cut(root, base, head, path)
    except (fgit.GitError, ValueError, OSError) as e:
        why = (e.text or e.kind) if isinstance(e, fgit.GitError) else _one_line(e)
        return problems + [INSTRUCTION_LINES_UNREAD.format(file=shown, why=why)], 0
    if cut:
        return problems + [INSTRUCTION_LINES_UNREAD.format(
            file=shown, why=f"more than {fgit.CHANGED_LINES_MAX} changed lines")], 0
    added = [line[1:] for line in lines if line.startswith("+")]
    at = next((n for n, line in enumerate(added, 1) if "@" in line), None)
    if at is not None and not new:
        problems.append(INSTRUCTION_AT_ADDED.format(file=shown, n=at))
    for n, line in enumerate(added, 1):
        what = _unseen(line)
        if what is not None:
            problems.append(INSTRUCTION_NOT_PLAIN.format(file=shown, n=n, what=what))
            break
    return problems, sum(len(line) for line in added)


def instruction_problems(root, base, head, edits, cfg) -> list:
    """The sentences for the bounds the allowed instruction edits `edits`
    (instruction_edits' list) break, each naming the file and the bound; []
    when all hold or there is no edit. In this order:

    - more than core.INSTRUCTION_FILES_MAX files (alone: nothing more is
      read);
    - a file git counts as binary (its counts are None);
    - the added and deleted lines of the others together, by git's numstat,
      above stages.build.maxInstructionLines (a config without that whole
      number is a problem too: it fails closed);
    - the added lines together above core.INSTRUCTION_CHARS_MAX characters
      (a line count alone does not bound a paragraph kept on one line);
    - then for each file (_edit_problems): an @ import the base's file does
      not hold, or else an added line with any @, and an added line with a
      character nobody can see.

    Never raises: what git cannot answer is a problem."""
    if not edits:
        return []
    names = [edit["file"] for edit in edits]
    if len(edits) > core.INSTRUCTION_FILES_MAX:
        return [INSTRUCTIONS_TOO_MANY.format(n=len(edits), most=core.INSTRUCTION_FILES_MAX,
                                             names=_named(names))]
    text = [edit for edit in edits if _whole(edit["added"]) and _whole(edit["deleted"])]
    problems = [INSTRUCTION_BINARY.format(file=store.one_line(edit["file"], 200))
                for edit in edits if edit not in text]
    try:
        most = cfg["stages"]["build"]["maxInstructionLines"]
    except (KeyError, TypeError):
        most = None
    counted = [f"{edit['file']} (+{edit['added']}, -{edit['deleted']})" for edit in text]
    total = sum(edit["added"] + edit["deleted"] for edit in text)
    if not _whole(most):
        problems.append(INSTRUCTIONS_NO_BOUND)
    elif total > most:
        problems.append(INSTRUCTIONS_TOO_LONG.format(n=total, most=most, names=_named(counted)))
    later, characters = [], 0
    for edit in text:
        found, held = _edit_problems(root, base, head, edit["file"])
        later += found
        characters += held
    if characters > core.INSTRUCTION_CHARS_MAX:
        problems.append(INSTRUCTIONS_TOO_MANY_CHARS.format(
            n=characters, most=core.INSTRUCTION_CHARS_MAX,
            names=_named([edit["file"] for edit in text])))
    return problems + later


PAPERS = ("spec.md", "plan.md")
PAPER_MAX = 512 * 1024          # bytes of one of them kept


def keep_papers(repo, folder) -> list:
    """Copies a full build's spec and plan (.factory/spec.md and
    .factory/plan.md of the held copy `repo`) into the run folder `folder`,
    for a person who asks what the build decided. Nothing reads them back:
    the factory's review never sees them. Opened by descriptors with no
    link followed, regular files with one name only (a hard link may be a
    file outside the copy), at most PAPER_MAX bytes of each.
    Returns the names kept. Never a failure: what cannot be read or written
    is left out."""
    kept = []
    if compat.WINDOWS:
        for name in PAPERS:
            try:
                with os.fdopen(compat.open_plain(repo, INPUT_COPY[0], name), "rb") as f:
                    if os.fstat(f.fileno()).st_nlink == 1:
                        (Path(folder) / name).write_bytes(f.read(PAPER_MAX))
                        kept.append(name)
            except OSError:
                continue
        return kept
    flags = os.O_RDONLY | os.O_NOFOLLOW
    try:
        top = os.open(os.fspath(repo), flags | os.O_DIRECTORY)
    except OSError:
        return kept
    try:
        try:
            inner = os.open(INPUT_COPY[0], flags | os.O_DIRECTORY, dir_fd=top)
        except OSError:
            return kept
        try:
            for name in PAPERS:
                try:
                    fd = os.open(name, flags | os.O_NONBLOCK, dir_fd=inner)
                except OSError:
                    continue
                try:
                    seen = os.fstat(fd)
                    if not stat.S_ISREG(seen.st_mode) or seen.st_nlink != 1:
                        continue                # a second name may be a file elsewhere
                    data = b""
                    while len(data) < PAPER_MAX:
                        chunk = os.read(fd, PAPER_MAX - len(data))
                        if not chunk:
                            break
                        data += chunk
                    (Path(folder) / name).write_bytes(data)
                    kept.append(name)
                except OSError:
                    continue
                finally:
                    os.close(fd)
        finally:
            os.close(inner)
    finally:
        os.close(top)
    return kept


def build_validate(result, item, ctx) -> list:
    """Problems with a build's result. The branch and the base are read
    from the run folder's input.json, never from the work folder.

    First of all, for `built` and `blocked` alike, the run's own record is
    held against the item's method (stream_problems, from ctx["stream"]): a
    full build in which another type of sub-agent ran, one ran in the
    background or inside another, a second model was billed, or (for
    `built`) no architect or no reviewer ran (no architect is needed when
    the run folder's input.json says the build `continues` an earlier one),
    and a direct build that started any, is thrown away before anything is
    collected. The method is
    the config's for the row the run was started for (method_of), the same
    the spec was built from. Later, on the kept commit: every path of a
    `changed` surface is a path the change touched, a full build answers
    each fixed kind (_surface_problems). A doc note that does not name a
    CLAUDE.md or AGENTS.md file at the base is dropped, never a problem
    (kept_doc_notes), and build.json counts the drop (docNotesDropped). A
    full build's spec and plan are copied into the run folder (keep_papers).

    For `built`, in this order: the attempt's folder (named by meta.json's
    token, which no profile can write) is moved where no profile ever named
    (factory_workspace.hold), and everything after reads it there, so a
    process the build left behind cannot reach it by a path (a write through
    a descriptor it opened before the move can change a file's content, but
    cannot create a file, a link or a folder: a stated limit); a move that
    fails is a problem and nothing is collected, worded as the factory's
    when it is (HOLD_FAILED: the move, a full disk, a work folder that is
    not right) and as the build's when the copy it worked in is gone or
    replaced (HOLD_REPLACED). Either way it is a failed attempt: validate
    cannot put the item back without one, and it fails closed. Then the held clone's .git
    holds nothing a fetch would follow elsewhere and has not grown by more
    than HISTORY_GROWTH_MAX since prepare made it (clone_history_problem, no
    git); the branch is collected from the held clone (the one git contact
    with it); it has a commit
    on top of the base, which is its ancestor; it is made one commit on the
    base (factory_git.squash: the build's tree, the factory's author, a
    message built from the row), so nothing else the build's history holds
    is kept or pushed (the pre-squash head stays only in the main
    repository's reflog of the branch, until it expires); no two paths of
    its tree fold to one name that did not at the base (fold_collisions); no
    changed path is protected, directly or through a link at the base
    (linked_protected), but an allowed instruction edit (instruction_edits:
    there is one only with stages.build.instructions set to `edit`), which
    is held to the patterns that stay closed and to its own bounds instead
    (instruction_problems); no version changes; no link added or retargeted
    that leads out of the repository (links_out); no test it changed has a
    path longer than core.PATH_MAX (TEST_PATH_LONG). Every git call after the
    collect runs in the main repository on
    the kept commit: no git is ever run in the used clone, and uncommitted
    work there counts for nothing. Then the facts are written to the run
    folder as build.json, its head the kept commit.

    The held folder, and the attempt's TMPDIR, are removed once validate is
    done, whether it passed or not (factory_workspace.release; what cannot
    be removed is a workspace-leftover event): nothing later reads a build's
    copy (verify checks out the branch from the main repository, and a
    return to build makes a new attempt)."""
    problems = _result_problems(result)
    if problems:
        return problems
    limits = ctx["cfg"]["stages"]["build"]["byComplexity"][level(item, ctx["cfg"])]
    seen, continues = None, False
    if limits["method"] == "full" and result["outcome"] == "built":
        # The run folder's input.json is the engine's: the build cannot write it.
        seen = _run_file(ctx["backlog_path"], ctx["run"], "input.json")
        continues = seen.get("continues") is True
    problems = stream_problems(ctx.get("stream"), limits["model"], limits["method"],
                               result["outcome"], continues)
    if problems:
        return problems
    if result["outcome"] == "blocked":
        noticed.look(result, item, ctx, _blocked_base(ctx))
        return []
    backlog, root, cfg = ctx["backlog_path"], ctx["root"], ctx["cfg"]
    if seen is None:
        seen = _run_file(backlog, ctx["run"], "input.json")
    branch, base = seen.get("branch"), seen.get("base")
    token = (ws.read_meta(backlog, item["id"]) or {}).get("token")
    try:
        held = ws.hold(backlog, item["id"], token)
    except OSError as e:                # never str(e): it names the path
        return [HOLD_FAILED.format(why=_one_line(e.strerror or type(e).__name__))]
    except ValueError:
        return [HOLD_FAILED.format(why="meta.json names no attempt")]
    except ws.HeldReplaced:
        return [HOLD_REPLACED]
    except RuntimeError:
        return [HOLD_FAILED.format(why="its work folder is not a real folder of this user's")]
    try:
        return _validate_held(result, item, ctx, branch, base, held / "repo")
    finally:
        left = ws.release(backlog, item["id"], held, token)
        if left:
            try:
                events.append(backlog, "workspace-leftover", item=item["id"],
                              left=[fgit.clean(f"{x['path']}: {x['reason']}", 300)
                                    for x in left][:20])
            except OSError:
                pass


def _blocked_base(ctx):
    """The commit a blocked build started from, from the run's input.json, or
    None: nothing of the build itself is kept."""
    try:
        return _run_file(ctx["backlog_path"], ctx["run"], "input.json").get("base")
    except core.BacklogError:
        return None


def _branch_problems(item, cfg, backlog, root, branch, base, repo) -> tuple:
    """(problems, head, changed, tests, edits) for the branch in the held
    copy `repo`: the copy's history checked without git, the branch
    collected into the main repository, made one commit on `base` and
    checked there, as build_validate's docstring says. `head` is the kept
    commit, `changed` factory_git.changed's list for it, `tests` the test
    files it changed and `edits` its allowed instruction edits
    (instruction_edits, asked once, here). `head` is None (with one
    problem) when nothing could be kept or read; a kept commit with
    problems is one that broke a rule. Used by validate and by the replay,
    on a copy held by factory_workspace.hold.

    An allowed instruction edit is held to less and to more than another
    path. Less: of the protected patterns only those that stay closed
    (still_closed) count for it, directly and through a link at the base,
    and imports_problem does not refuse it for being imported. More: its
    bounds (instruction_problems). In the mode `notes` there is no allowed
    edit and every check is as it was."""
    problems = []
    problem = clone_history_problem(backlog, item["id"], repo)
    if problem is not None:
        return [problem], None, None, None, None
    try:
        head = ws.collect(backlog, item, branch, repo)
    except (fgit.GitError, ValueError, RuntimeError) as e:
        return ([f"the branch {store.one_line(str(branch), 120)} could not be collected from the "
                 f"clone: {_one_line(e)}"], None, None, None, None)
    if not fgit.is_ancestor(root, base, head):
        return ([f"the base {base[:12]} is not its ancestor: the branch does not start from it"],
                None, None, None, None)
    if fgit.commit_count(root, base, head) < 1:
        return ([f"the branch has no commit on top of the base {base[:12]}"],
                None, None, None, None)
    try:
        head = fgit.squash(root, base, head, branch, squash_message(item), squash_author(root))
    except ValueError as e:
        if str(e) == "no change":
            return ["the build changed nothing"], None, None, None, None
        return [f"the branch could not be made one commit: {_one_line(e)}"], None, None, None, None
    except fgit.GitError as e:
        return ([f"the branch could not be made one commit: {e.text or e.kind}"],
                None, None, None, None)
    try:
        folded = fold_collisions(root, base, head)
    except fgit.GitError as e:
        return ([f"the branch's tree could not be listed: {e.text or e.kind}"],
                None, None, None, None)
    if folded:
        return [FOLDED.format(names=_named(folded))], None, None, None, None
    changed = fgit.changed(root, base, head)
    patterns = protected_patterns(cfg, backlog, root)
    edits = instruction_edits(root, base, head, changed, cfg)
    files = {edit["file"] for edit in edits}
    closed = still_closed(patterns)
    hit = []
    for entry in changed:
        for path in (entry["path"], entry.get("old")):
            if path and path not in hit and _protected(path,
                                                       closed if path in files else patterns):
                hit.append(path)
    try:
        links = base_links(root, base)
        linked = linked_protected(root, base, without_edits(changed, edits), patterns, links)
        if edits:       # through a link, an edit is still held to what stays closed
            linked += linked_protected(root, base,
                                       [entry for entry in changed if entry["path"] in files],
                                       closed, links)
        hit += [path for path in linked if path not in hit]
    except fgit.GitError as e:
        return [LINKS_UNREAD.format(why=e.text or e.kind)], None, None, None, None
    if hit:
        problems.append("the change touches protected paths: " + _named(hit))
    problems += instruction_problems(root, base, head, edits, cfg)
    imported = imports_problem(root, base, head, changed, links, allowed=files)
    if imported is not None:
        problems.append(imported)
    versions = [path + (TOML_BY_LINES if toml_by_lines(path) else "")
                for path in version_changes(root, base, head, changed)]
    if versions:
        problems.append("the change touches a version field or file: " + _named(versions))
    try:
        out = links_out(root, base, head)
    except fgit.GitError as e:
        problems.append(f"the branch's symbolic links could not be read: {e.text or e.kind}")
    else:
        if out:
            problems.append(LINK_OUT.format(names=_named(out)))
    tests = _tests_changed(root, base, changed, cfg["stages"]["verify"]["testPaths"])
    long = [path for path in tests if len(path) > core.PATH_MAX]
    if long:
        problems.append(TEST_PATH_LONG.format(names=_named(long)))
    return problems, head, changed, tests, edits


def _diff_facts(cfg, root, branch, base, head, changed, tests, denials, edits) -> dict:
    """What code records of a kept commit from its finished diff: the
    sizes, the classes, the door, the tests it changed, what the run was
    refused (`denials`, [] when there was no run), and its allowed
    instruction edits (`edits`, _branch_problems' answer) as `instructions`,
    always, an empty list when there is none.

    An allowed edit adds no gate of its own. The classes are those of the
    other changed paths, so a change of nothing but allowed edits has no
    class and the class gate fails for it. The door is the first one a
    path other than an edit trips, else the first of the config's own doors
    an edit trips (_door with `own`): no built-in door is tripped by an
    allowed edit. The sizes count the edit as they count every file."""
    rest = without_edits(changed, edits)
    edited = [entry for entry in changed if entry not in rest]
    sizes = fgit.sizes(root, base, head)
    return {"branch": branch, "base": base, "head": head, "files": sizes["files"],
            "lines": sizes["lines"], "binary": len(fgit.binary_paths(root, base, head)),
            "classes": change_classes(rest, cfg),
            "door": _door(rest, cfg) or _door(edited, cfg, own=True),
            "testsChanged": tests[:core.TESTS_CHANGED_MAX],
            "triedToPush": tried_to_push(denials), "denials": len(denials),
            "instructions": copy.deepcopy(list(edits))}


def _validate_held(result, item, ctx, branch, base, repo) -> list:
    """build_validate's checks from the held clone `repo` on."""
    backlog, root, cfg = ctx["backlog_path"], ctx["root"], ctx["cfg"]
    method = method_of(item, cfg)
    if method == "full":
        keep_papers(repo, store.runs_dir(backlog) / ctx["run"])
    problems, head, changed, tests, edits = _branch_problems(item, cfg, backlog, root, branch,
                                                             base, repo)
    if head is None:
        return problems
    problems += _surface_problems(result, changed, method)
    if problems:
        return problems
    facts = _diff_facts(cfg, root, branch, base, head, changed, tests,
                        ctx.get("denials") or [], edits)
    facts["method"] = method
    if method == "full":
        facts["agents"] = agent_counts(ctx.get("stream"))
        facts["reviewedLast"] = reviewed_last(ctx.get("stream"))
    if result.get("surfaces"):
        facts["surfaces"] = copy.deepcopy(result["surfaces"])
    notes, dropped = kept_doc_notes(result, root, base)
    if notes:
        facts["docNotes"] = notes
    if dropped:
        facts["docNotesDropped"] = dropped
    store.write_json(store.runs_dir(backlog) / ctx["run"] / FACTS_FILE, facts)
    noticed.look(result, item, ctx, head, "build")
    return []


# ------------------------------------------------------------------- next ----

def _mock_not_used(item, backlog_path, run):
    """{"wireframe": the row's drawing without its mock page} when this build
    was not given the page and continues no earlier build, else {}. So after a
    build the row names a mock page only when one guided the build, which is
    what the pull request says of it. A build that continues an earlier one
    keeps what the earlier one left on the row."""
    import factory_wireframe
    obj = item.get("factory") or {}
    if factory_wireframe.mock_of(obj).get("state") != "made":
        return {}
    try:
        seen = _run_file(backlog_path, run, "input.json")
    except core.BacklogError:
        seen = {}
    if seen.get("mockPage") == MOCK_PAGE or seen.get("continues") is True:
        return {}
    return {"wireframe": {k: v for k, v in obj["wireframe"].items() if k != "mock"}}


def build_next(item, result, ctx) -> dict:
    """The item's next stage from a result that passed build_validate. Runs
    inside core.write_lock: no git and no slow work. It reads only the
    run's build.json (what validate found), from the run folder ctx["run"]
    names, and the run's input.json for a row with a mock page
    (_mock_not_used).

    The record says the method, and for a full build the sub-agents the
    run's record showed and whether a reviewer came last (from build.json);
    the result's surfaces as the row keeps them (row_surfaces) and the doc
    notes validate kept (build.json's, never the result's). What the run
    noticed and did not fix goes onto the row beside it, for a blocked build
    too (factory_noticed.onto). Any of these
    moves the file to schema version 6 (core). The built event says how many
    notes were dropped (docNotesDropped, only when some were).

    The allowed instruction edits validate found (build.json's
    `instructions`) are written to the record and to the built event only
    when there are some. So a project in the mode `notes`, and a build that
    edited no instruction file, write no new key, and their file stays at
    the schema version it had."""
    now, cfg, run = ctx["now"], ctx["cfg"], ctx["run"]
    complexity = level(item, cfg)
    model = cfg["stages"]["build"]["byComplexity"][complexity]["model"]
    if result["outcome"] == "blocked":
        return noticed.onto(item, {
            "stage": "decide",
            "factory": {"build": {"at": store.iso(now), "run": run, "outcome": "blocked",
                                  "model": model,
                                  "blocked": copy.deepcopy(result["blocked"])},
                        "review": {"since": store.iso(now), "reasons": ["build-blocked"]},
                        "verify": None, "reviewed": None},
            "events": [["build-blocked", {"run": run}]]}, ctx, "build")
    facts = _run_file(ctx["backlog_path"], run, FACTS_FILE)
    missing = [key for key in FACT_KEYS if key not in facts]
    if missing:
        raise core.BacklogError("the run's build.json lacks " + ", ".join(missing))
    record = {"at": store.iso(now), "run": run, "outcome": "built", "model": model,
              "complexity": complexity}
    record.update({key: facts[key] for key in ("branch", "base", "head", "files", "lines",
                                                "classes")})
    if "binary" in facts:       # an older build.json has none: the size gate then fails
        record["binary"] = facts["binary"]
    record["summary"] = result["summary"]
    for key in ("choices", "checks", "followUps"):
        if key in result:
            record[key] = copy.deepcopy(result[key])
    record.update({key: copy.deepcopy(facts[key])
                   for key in ("door", "testsChanged", "triedToPush", "denials")})
    method = facts.get("method") if facts.get("method") in core.BUILD_METHODS else "direct"
    record["method"] = method
    for key in ("agents", "reviewedLast"):
        if key in facts:
            record[key] = copy.deepcopy(facts[key])
    if result.get("surfaces"):
        record["surfaces"] = row_surfaces(result["surfaces"])
    if facts.get("docNotes"):
        record["docNotes"] = copy.deepcopy(facts["docNotes"])
    said = {"run": run, "head": facts["head"], "files": facts["files"],
            "lines": facts["lines"], "door": facts["door"],
            "testsChanged": len(facts["testsChanged"]), "triedToPush": facts["triedToPush"],
            "method": method}
    if facts.get("instructions"):   # an older build.json has none; an empty list writes no key
        record["instructions"] = copy.deepcopy(facts["instructions"])
        said["instructions"] = copy.deepcopy(facts["instructions"])
    dropped = facts.get("docNotesDropped")
    if isinstance(dropped, int) and not isinstance(dropped, bool) and dropped > 0:
        said["docNotesDropped"] = dropped
    return noticed.onto(item, {
        "stage": "verify",
        "factory": {"build": record, "verify": None, "reviewed": None,
                    **_mock_not_used(item, ctx["backlog_path"], run)},
        "events": [["built", said]]}, ctx, "build")


# ---------------------------------------------------------- going back ----

def _counted(value, most) -> int:
    """A count read from a row: 0 for anything but a whole number, and at
    most `most`."""
    whole = isinstance(value, int) and not isinstance(value, bool) and value >= 0
    return min(value, most) if whole else 0


def back(item, cfg, origin, evidence, now, conflict=False, moved=False) -> dict:
    """The answer that sends an item back to build from `origin` (verify,
    review, merge) with `evidence`. The rework record keeps the latest
    return's origin, time and evidence (cut to core.EVIDENCE_MAX), and two
    counts.

    An ordinary return raises `count` (the parking one too). Once count has
    reached stages.build.maxRework the item is parked instead, with the
    evidence as the reason. A `conflicts` already on the record is carried
    over as it is.

    A conflict's return (`conflict=True`: the merge step found the pull
    request conflicting with the base branch) is counted apart, in
    `conflicts`, and leaves `count` as it was (0 when there was no record).
    The base moved, which is not the build's fault, so maxRework is never
    asked. It parks only when core.CONFLICTS_MAX earlier ones are on the
    record, with CONFLICT_PARK as the reason. Its event carries `conflicts`
    in place of `count`. With `moved` too the base only moved on, and nothing
    went wrong: the event is `base-moved-on`, which no count of troubles
    reads. (The merge step asks for that only while there is room for it.)"""
    rework = (item.get("factory") or {}).get("rework")
    rework = rework if isinstance(rework, dict) else {}
    count = _counted(rework.get("count"), core.REWORK_MAX)
    text = evidence if isinstance(evidence, str) else str(evidence)
    record = {"count": count if conflict else min(count + 1, core.REWORK_MAX),
              "from": origin, "at": store.iso(now), "evidence": text[:core.EVIDENCE_MAX]}
    if conflict:
        conflicts = _counted(rework.get("conflicts"), core.CONFLICTS_MAX)
        if conflicts >= core.CONFLICTS_MAX:
            record["conflicts"] = core.CONFLICTS_MAX
            reason = CONFLICT_PARK.format(
                branch=store.one_line(str(cfg["git"]["branch"]), 100), most=core.CONFLICTS_MAX)
            return {"park": f"{origin}: {reason}", "factory": {"rework": record}}
        record["conflicts"] = conflicts + 1
        return {"stage": "build", "factory": {"rework": record},
                "events": [["base-moved-on" if moved else "sent-back-to-build",
                            {"from": origin, "conflicts": record["conflicts"]}]]}
    kept = rework.get("conflicts")
    if (isinstance(kept, int) and not isinstance(kept, bool)
            and 0 <= kept <= core.CONFLICTS_MAX):
        record["conflicts"] = kept
    if count >= cfg["stages"]["build"]["maxRework"]:
        return {"park": f"{origin}: {store.one_line(text, 300)}", "factory": {"rework": record}}
    return {"stage": "build", "factory": {"rework": record},
            "events": [["sent-back-to-build", {"from": origin, "count": record["count"]}]]}


def started(item, backlog_path) -> bool:
    """Whether the item's build has started: the row carries a build or a
    rework record, or the item's work folder exists. A work folder that
    cannot be looked at is BacklogError("could not tell whether <id>'s
    build started: <reason>"), so every caller (the tab, the command line,
    the Telegram reader) refuses with that sentence."""
    obj = item.get("factory") or {}
    if "build" in obj or "rework" in obj:
        return True
    try:
        return ws.exists(backlog_path, item["id"])
    except OSError as e:
        raise core.BacklogError(fgit.clean(f"could not tell whether {item['id']}'s build "
                                           f"started: {e}")) from None


stages.STAGES["build"] = {
    "context": True,
    "prepare": build_prepare,
    "shortcut": build_shortcut,
    "spec": build_spec,
    "input": build_input,
    "result": "structured",
    "validate": build_validate,
    "next": build_next,
}
