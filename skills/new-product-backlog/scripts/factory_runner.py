# skills/new-product-backlog/scripts/factory_runner.py
"""Start one headless Claude Code run and report what happened. Pure stdlib.
Knows nothing about the backlog: the launcher hands it a spec and gets a
result. Tests replace the function `run` with a fake.

Checked against Claude Code 2.1.327 on 2026-12-14 and 2026-12-15:
  claude -p <prompt> --output-format stream-json --verbose prints one JSON object
  per line. The ones read here:
    {"type": "system", "subtype": "init", "apiKeySource": "none",
     "mcp_servers": [{"name": "...", "status": "connected"}], ...}
    {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed",
     "rateLimitType": "seven_day", "resetsAt": 1797746400, "isUsingOverage": false,
     "overageStatus": "rejected",
     "unifiedWindows": {"seven_day": {"utilization": 0.12, "resetsAt": 1797746400,
                                      "status": "allowed"}}}}
    {"type": "result", "subtype": "success", "is_error": false, "result": "<text>",
     "total_cost_usd": 0.01, "num_turns": 1, "session_id": "...",
     "credential_expires_at": "2027-01-08T12:06:03.698Z",
     "modelUsage": {"<model id>": {"inputTokens": n, "outputTokens": n,
        "cacheReadInputTokens": n, "cacheCreationInputTokens": n, "costUSD": x, ...}}}
  apiKeySource is "none" on the subscription login. utilization is a fraction of
  the window; resetsAt is epoch seconds. --output-format json carries no meter.
  modelUsage includes sub-agents. stdin must be closed, or the CLI waits 3 s.
  Measured size of a lean run: the "OK" probe used 3,705 tokens with
  `--setting-sources project --strict-mcp-config --mcp-config '{"mcpServers":{}}'`,
  against 58,984 cached + 17,922 written tokens when the operator's whole set-up
  (67 tools, 85 skills, 39 plugins, a hook, three connectors) was loaded.
  --disable-slash-commands also removes the built-in skills.
  That 3,705 was in an empty folder. The project's own CLAUDE.md and project
  skills still load: on 2026-12-17 the probe used 18,381 tokens in this repo
  and 35,878 in a project with a 65 KB CLAUDE.md.
Checked on 2026-12-17, same version:
  with --json-schema <schema> the result line also carries
    "structured_output": {...}   (an object that matches the schema; "result"
                                  holds the same JSON as a string)
  a retry is a line {"type": "system", "subtype": "api_retry", "attempt": 1,
    "max_retries": 10, "retry_delay_ms": 569, "error_status": null, "error": "unknown"};
    error_status is null with no network, else an HTTP status
  a failing call's assistant line can carry a top-level error name:
    {"type": "assistant", "error": "authentication_failed", "message": {...}}
    ("model_not_found" for a model that does not exist)
  a run started with --tools "Read,Grep,Glob" can read only its working
    directory: a Read of a file outside it (a sibling folder, /etc/hosts) and a
    Grep on a folder outside it each gave a line {"type": "system", "subtype":
    "permission_denied", ...} and a tool result with is_error; the run went on
    and ended "success", with the calls listed in the result line's
    "permission_denials". A file inside the working directory was read.
Checked on 2026-12-20, same version, in a build-like run: permission_denials
  is a list of {"tool_name": "Bash", "tool_use_id": "...", "tool_input":
  {"command": "git push ...", "description": "..."}}; a file tool's input names
  "file_path" (or "path"). The runner reports them as `denials`.

Checked on 2026-12-23, same version: a sub-agent's start is one line
  {"type": "system", "subtype": "task_started", "subagent_type": "worker",
   "is_backgrounded": false, "spawn_depth": 1, "task_type": "local_agent",
   "task_id": "...", "tool_use_id": "...", "parent_task_id": "..." (depth 2
   only), ...}
  A background agent that ends after the run answered makes the CLI print a
  second init line and a second result line ("result_index": 1).
  --agents <file> takes the path of the roles file, a JSON file of role
  definitions (measured in all four runs: the roles were honoured). The runner
  reports `tasks`, `tasksCut` and `resultLines`.
Checked later on 2026-12-23, same version:
  a task_started line is not only a sub-agent's. A shell command that runs 2
  seconds or more prints one too, unless CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1
  is set (a full build sets it, a direct build does not):
    {"type": "system", "subtype": "task_started", "task_id": "...",
     "run_id": "...", "tool_use_id": "toolu_...", "description": "...",
     "is_backgrounded": false, "task_type": "local_bash", ...}
  with no subagent_type, no spawn_depth and no prompt; a task_notification
  line with "status": "completed" follows. With the switch set the same
  command printed no task line, in the directing run and inside a sub-agent.
  A sub-agent's line also carries "prompt", the whole text it was given.
  The result line carries the run's own totals:
    "subagent_stats": {"spawned": 5, "started_in_background": 0, "max_depth": 1,
                       "by_type": {"explorer": 2, "architect": 1, ...}, ...}
  `spawned` is not always the number of sub-agent lines (one stream had 12
  lines and `spawned` 11): the two are never compared for equality. Nobody
  has seen these totals for a long run that compacted, so they never charge
  an item by themselves (_unseen).
  The init line carries "claude_code_version" ("2.1.327").
  The runner reports `shellTasks` and `subagentStats` too.

Three things here keep a run on the subscription and under control:
  - the environment is rebuilt from a short allow-list, so ANTHROPIC_API_KEY
    (which would switch the run to API billing) and project secrets never
    reach it, and claude.ai connectors are switched off
    (ENABLE_CLAUDEAI_MCP_SERVERS=false);
  - --bare is never passed: it cannot use the subscription login;
  - --permission-prompts none: nothing waits for a person who is not there.
A run also starts lean: only project settings, no MCP servers beyond the ones the
spec names, optionally no skills and only the plugin directories the spec lists.

The guards read the stream in the shape above, and fail closed when it changes:
a run that ends with a result but without an init line carrying a string
apiKeySource and a list mcp_servers is `unverified` (an operator hold). So is
a run with a roles file (a full build) that prints a task line in a shape
nobody measured, at once, or whose result's totals count a sub-agent no line
of the stream showed. The output cap, the time limit and the heartbeat hold however far the
reader is behind the writer: it reads at most FEED_BUDGET_BYTES between two
checks.
"""
from __future__ import annotations

import copy
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
import unicodedata
import uuid
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path

import compat
import factory_store as store

ENV_KEEP = ("HOME", "PATH", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE",
            "TMPDIR", "TERM", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CONFIG_DIR")
# What a program on Windows cannot do without, and where Claude Code finds its
# login and Git's Bash there. No name here holds a secret.
WINDOWS_KEEP = ("USERPROFILE", "HOMEDRIVE", "HOMEPATH", "USERNAME", "USERDOMAIN", "COMPUTERNAME",
                "APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE",
                "COMSPEC", "PATHEXT", "PSMODULEPATH", "PROGRAMDATA", "ALLUSERSPROFILE", "PUBLIC",
                "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "COMMONPROGRAMFILES",
                "COMMONPROGRAMFILES(X86)", "COMMONPROGRAMW6432", "OS", "NUMBER_OF_PROCESSORS",
                "PROCESSOR_ARCHITECTURE", "CLAUDE_CODE_GIT_BASH_PATH")
if compat.WINDOWS:
    ENV_KEEP += WINDOWS_KEEP
# Names a build run in its process's environment, which its Bash commands
# inherit: the engine ends this user's processes that started with it once
# the run is over (factory._end_run_left_behind, factory_exec.end_left_behind).
RUN_ENV = "BACKLOG_FACTORY_RUN"
# Git configuration a build run's environment pins (git_pins_env). It is in
# git's command scope, which a repository's own configuration cannot
# override, and it reaches the claude process itself, which is not sandboxed
# and may run git in its working folder: no fsmonitor command (git status
# runs core.fsmonitor). Hooks are left alone: a build's own commits may run
# the project's hooks inside the Bash sandbox. No safe.bareRepository pin:
# Claude Code passes safe.bareRepository=explicit on its own git calls
# (measured 2026-12-22), the factory's own git calls set what they need
# themselves (factory_git.NO_HOOKS), and as an environment pin it reached
# the build's own git too, where a project's tests that use a bare
# repository failed.
GIT_PINS = (("core.fsmonitor", "false"),)


def git_pins_env() -> dict:
    """GIT_PINS as GIT_CONFIG_COUNT, GIT_CONFIG_KEY_n and GIT_CONFIG_VALUE_n."""
    env = {"GIT_CONFIG_COUNT": str(len(GIT_PINS))}
    for n, (key, value) in enumerate(GIT_PINS):
        env[f"GIT_CONFIG_KEY_{n}"] = key
        env[f"GIT_CONFIG_VALUE_{n}"] = value
    return env


# Where Claude Code keeps its own per-session files (measured 2026-12-22, run
# E: it moves <it>/claude-<uid>/..., not the Bash sandbox's TMPDIR). A build
# sets it to a folder of its attempt, so the run's own files are not in the
# folder every other session of the account shares.
CLAUDE_TMP_ENV = "CLAUDE_CODE_TMPDIR"
# Where npm keeps its cache in a build's commands. npm's default (~/.npm) is
# in the home folder, which a build's sandbox cannot write, so every npm
# command that fetches failed with EPERM (measured 2026-12-24). A build sets
# it to a folder of its attempt (factory_workspace.npm_cache says which, and
# why no other). A spec may name it only beside CLAUDE_TMP_ENV, and only as
# a folder inside that one (env_problem): never the home folder's cache, and
# never a folder sessions share, where one run could plant a package for
# another.
NPM_CACHE_ENV = "npm_config_cache"
# A full build's two switches (measured 2026-12-23, Claude Code 2.1.327):
# with the first every sub-agent runs in the foreground, so the run prints
# one result line; with the second a sub-agent has no Agent tool.
BACKGROUND_OFF_ENV = "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"
SPAWN_DEPTH_ENV = "CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH"
# The only variables a spec may add (its extraEnv): who a build's commits are
# by, RUN_ENV, CLAUDE_TMP_ENV, NPM_CACHE_ENV, a full build's two switches,
# and the git pins, which may only be given whole and exactly (env_problem).
# No other npm setting: a registry or a script shell named here would decide
# what a build installs and runs.
EXTRA_ENV = ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL",
             RUN_ENV, CLAUDE_TMP_ENV, NPM_CACHE_ENV, BACKGROUND_OFF_ENV, SPAWN_DEPTH_ENV,
             *git_pins_env())
EXTRA_ENV_MAX = 200                    # characters in one extraEnv value
EXTRA_PATH_MAX = 1024                  # characters in one of PATH_ENV's, an absolute path
PATH_ENV = (CLAUDE_TMP_ENV, NPM_CACHE_ENV)   # the variables whose value is a folder
PERMISSION_MODES = ("manual", "dontAsk")   # the modes a spec may name; "manual" by default
DENIALS_MAX = 200                      # denied calls kept from one run
DENIAL_TOOL_MAX = 60                   # characters of a denied call's tool name
DENIAL_TEXT_MAX = 500                  # characters of its command or path
TASKS_MAX = 500                        # task_started lines kept from one run
TASK_TYPE_MAX = 60                     # characters of a sub-agent's type, or a task's
SHELL_TASK = "local_bash"              # the task_type of a shell command's task line
AGENT_TASK = "local_agent"             # and of a sub-agent's
BY_TYPE_MAX = 20                       # pairs kept from subagent_stats.by_type
STAT_MAX = 1_000_000                   # the most a count of subagent_stats is kept as
VERSION_MAX = 40                       # characters of the init line's claude_code_version
# Tests set this (to anything non-empty) before they import the factory. While it
# is set, `run` starts nothing unless the spec names the binary, so a test that
# forgets to pass a fake cannot start a paid run with the real claude.
NO_REAL_RUNS_ENV = "BACKLOG_FACTORY_NO_REAL_RUNS"
MAX_OUTPUT_BYTES = 200 * 1024 * 1024   # a run whose output passes this is killed
MAX_LINE_BYTES = 1024 * 1024           # a longer line is skipped, never held
FEED_BUDGET_BYTES = 8 * 1024 * 1024    # read at most this much per pass of the wait loop
READ_CHUNK = 256 * 1024
POLL_SECONDS = 2.0                     # how often the stream is read
KILL_GRACE = 10.0     # seconds between SIGTERM and SIGKILL
UNVERIFIED_DETAIL = ("the run did not say how it is billed or which MCP servers it loaded; "
                     "check the Claude Code version against factory_runner.py")
# The second cause of `unverified`: a full build's stream in a shape nobody
# measured. Each detail is "Claude Code <version> <what>: <the remedy>" and
# ends there: factory.hold_summary adds the "run factory resume" itself. With
# the longest version (VERSION_MAX) and the longest shown type (SHOWN_MAX)
# every one fits the 200 characters Telegram keeps of a hold's detail
# (factory_notify.REASON_MAX); a test holds that.
UNMEASURED_DETAIL = "Claude Code {version} {what}: {remedy}"
UNMEASURED_EXIT = "set the build levels' method to direct or upgrade the plugin"
SHOWN_MAX = 32                         # characters of a type shown in a detail, quotes included
OTHER_SHAPE = "printed a task line this plugin did not measure ({shown})"
AGENT_SHAPE = "printed a sub-agent line without its measured fields"
NO_AGENT_LINES = "counted sub-agents in its result and showed none starting"
UNSEEN_TYPE = "counted a sub-agent of a type no line showed ({shown})"
UNSEEN_BACKGROUND = "counted a background sub-agent no line showed"
UNSEEN_DEPTH = "counted a sub-agent inside another that no line showed"
# A task_started line's own subtype, as the bytes of a line that was too long
# to parse show it. Inside a JSON string (a prompt, a model's text) the quotes
# are escaped, so only a key of the line itself matches.
_TASK_HEAD = re.compile(rb'"subtype"\s*:\s*"task_started"')
_FALLBACK_BINARIES = (".local/bin/claude",)
_SYSTEM_BINARIES = ("/opt/homebrew/bin/claude", "/usr/local/bin/claude")


def scrubbed_env(environ=None) -> dict:
    """Only the variables a run needs. Everything else is dropped."""
    environ = os.environ if environ is None else environ
    env = {k: environ[k] for k in ENV_KEEP if k in environ}
    env["ENABLE_CLAUDEAI_MCP_SERVERS"] = "false"   # no claude.ai connectors
    return env


def env_problem(spec: dict):
    """Why the spec's extraEnv cannot be used, or None (also when it has
    none). It must be an object whose keys are in EXTRA_ENV and whose values
    are one line of 1 to EXTRA_ENV_MAX characters (CLAUDE_TMP_ENV's and
    NPM_CACHE_ENV's, PATH_ENV, an absolute path of at most EXTRA_PATH_MAX:
    a relative one would be read against whatever folder a command is in),
    with no control character and
    nothing UTF-8 cannot carry (a lone surrogate, which Popen would fail on).
    The git pins (git_pins_env) come all together with exactly their values,
    or not at all: a spec cannot set other git configuration through them.

    NPM_CACHE_ENV is held to the run's own temporary folder: it may be set
    only together with CLAUDE_TMP_ENV, and its path, normalised
    (os.path.normpath, so no ".." is left), must lie under that folder's
    normalised path and not be it. Why: a spec is a handler's, and npm
    installs what its cache holds. A cache in the home folder or in a
    folder sessions share could be filled by one run for another."""
    if "extraEnv" not in spec:
        return None
    extra = spec["extraEnv"]
    if not isinstance(extra, dict):
        return "extraEnv must be an object"
    pins = git_pins_env()
    given = {key: extra[key] for key in pins if key in extra}
    if given and given != pins:
        return "extraEnv may carry the git pins only whole and as they are (GIT_PINS)"
    for key, value in extra.items():
        if key not in EXTRA_ENV:
            return f"extraEnv may not set {key!r}"
        most = EXTRA_PATH_MAX if key in PATH_ENV else EXTRA_ENV_MAX
        if not (isinstance(value, str) and 1 <= len(value) <= most):
            return f"extraEnv {key} must be a string of 1 to {most} characters"
        if key in PATH_ENV and not os.path.isabs(value):
            return f"extraEnv {key} must be an absolute path"
        if any(unicodedata.category(c) in ("Cc", "Zl", "Zp", "Cs") for c in value):
            return f"extraEnv {key} must be one line with no control character or lone surrogate"
    if NPM_CACHE_ENV in extra:
        if CLAUDE_TMP_ENV not in extra:
            return f"extraEnv {NPM_CACHE_ENV} may be set only together with {CLAUDE_TMP_ENV}"
        cache = os.path.normpath(extra[NPM_CACHE_ENV])
        folder = os.path.normpath(extra[CLAUDE_TMP_ENV])
        # With its separator: /w/cctmp-other is not inside /w/cctmp, and the
        # folder itself is not inside itself.
        if not cache.startswith(folder.rstrip(os.sep) + os.sep) or cache == folder:
            return f"extraEnv {NPM_CACHE_ENV} must be a folder inside {CLAUDE_TMP_ENV}'s"
    return None


def _text(value, limit):
    return value[:limit] if isinstance(value, str) else None


def denials(raw) -> list:
    """The denied tool calls of a result line's permission_denials, at most
    DENIALS_MAX of {"tool", "command", "path"}. `command` is the input's
    command and `path` its file_path or path, each cut to DENIAL_TEXT_MAX
    characters, None when it has none. An entry without a string tool name is
    skipped; anything but a list gives []."""
    if not isinstance(raw, list):
        return []
    out = []
    for entry in raw:
        if len(out) >= DENIALS_MAX:
            break
        if not (isinstance(entry, dict) and isinstance(entry.get("tool_name"), str)):
            continue
        given = entry.get("tool_input")
        given = given if isinstance(given, dict) else {}
        path = given.get("file_path")
        if not isinstance(path, str):
            path = given.get("path")
        out.append({"tool": entry["tool_name"][:DENIAL_TOOL_MAX],
                    "command": _text(given.get("command"), DENIAL_TEXT_MAX),
                    "path": _text(path, DENIAL_TEXT_MAX)})
    return out


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _task(obj) -> dict:
    """What a task_started line says of one task: a sub-agent's type (cut to
    TASK_TYPE_MAX), whether it runs in the background, its depth, and the
    line's task_type as `taskType` (cut the same way). A value of another
    kind than the measured one is None, so a reader of these facts can fail
    closed on it."""
    kind, back, depth = obj.get("subagent_type"), obj.get("is_backgrounded"), obj.get("spawn_depth")
    task_type = obj.get("task_type")
    return {"type": kind[:TASK_TYPE_MAX] if isinstance(kind, str) else None,
            "backgrounded": back if isinstance(back, bool) else None,
            "depth": depth if _whole(depth) else None,
            "taskType": task_type[:TASK_TYPE_MAX] if isinstance(task_type, str) else None}


def _shown_type(value) -> str:
    """A type from the stream for a hold's detail, at most SHOWN_MAX
    characters: a string through repr (so one printable line, whatever it
    holds), cut inside its quotes and then closed, so the closing quote
    survives; None and a number as they are; anything else by its kind
    only."""
    if isinstance(value, str):
        text = repr(value[:SHOWN_MAX])
        if len(text) > SHOWN_MAX:       # never ends inside an escape's backslash
            text = text[0] + text[1:SHOWN_MAX - 2].rstrip("\\") + "\u2026" + text[0]
        return text
    if value is None or isinstance(value, (bool, int, float)):
        return repr(value)[:SHOWN_MAX]
    return "<%s>" % type(value).__name__


def subagent_stats(result):
    """The run's own totals from a result line's subagent_stats, cleaned, or
    None when it has no such object: `spawned`, `started_in_background` and
    `max_depth` (a whole number from 0, at most STAT_MAX, else None) and
    `by_type` ({type: count} for at most BY_TYPE_MAX pairs of a string, cut
    to TASK_TYPE_MAX, and a whole number above 0: a pair that counts nothing
    is dropped; None when it is not an object). A second net under the
    task_started lines (see _unseen), and `spawned` is never compared with
    the number of lines."""
    raw = result.get("subagent_stats") if isinstance(result, dict) else None
    if not isinstance(raw, dict):
        return None

    def count(value):
        return min(value, STAT_MAX) if _whole(value) and value >= 0 else None

    by_type = None
    if isinstance(raw.get("by_type"), dict):
        by_type = {}
        for name, number in raw["by_type"].items():
            if len(by_type) >= BY_TYPE_MAX:
                break
            if isinstance(name, str) and (count(number) or 0) > 0:
                by_type[name[:TASK_TYPE_MAX]] = count(number)
    return {"spawned": count(raw.get("spawned")),
            "started_in_background": count(raw.get("started_in_background")),
            "max_depth": count(raw.get("max_depth")), "by_type": by_type}


def _windows_binary():
    """claude.exe, or None. Never a claude.cmd (what npm puts on the PATH):
    Windows runs one through its command prompt, which reads characters of an
    argument as commands. The program npm's file starts is looked for instead."""
    found = shutil.which("claude.exe")
    if found:
        return found
    places = [Path.home() / ".local" / "bin" / "claude.exe"]
    if os.environ.get("LOCALAPPDATA"):
        places.append(Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "WinGet" / "Links"
                      / "claude.exe")
    shims = [shutil.which("claude.cmd")]
    if os.environ.get("APPDATA"):
        shims.append(str(Path(os.environ["APPDATA"]) / "npm" / "claude.cmd"))
    places += [Path(shim).parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin"
               / "claude.exe" for shim in shims if shim]
    return next((str(place) for place in places if place.is_file()), None)


def find_binary():
    """The claude executable, or None. launchd's PATH is short, so the usual
    install locations are checked too."""
    if compat.WINDOWS:
        return _windows_binary()
    found = shutil.which("claude")
    if found:
        return found
    candidates = [Path.home() / rel for rel in _FALLBACK_BINARIES]
    candidates += [Path(p) for p in _SYSTEM_BINARIES]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return None


def new_session_id() -> str:
    return str(uuid.uuid4())


def build_argv(spec: dict) -> list:
    """The command line. On Windows it holds at most 32,767 characters, which a
    prompt and a schema can pass, so there the prompt is the run's standard
    input (`run`)."""
    argv = [spec.get("binary") or find_binary() or "claude",
            "-p", *([] if compat.WINDOWS else [spec["prompt"]]),
            "--output-format", "stream-json", "--verbose",
            "--model", spec["model"],
            "--max-turns", str(spec["maxTurns"]),
            "--max-budget-usd", _plain_decimal(spec["maxBudgetUsd"]),
            "--permission-mode", spec.get("permissionMode", "manual"),
            "--permission-prompts", "none",
            "--session-id", spec["sessionId"],
            "--setting-sources", "project",
            "--strict-mcp-config",
            "--mcp-config", spec.get("mcpConfig") or '{"mcpServers":{}}']
    if spec.get("noSkills"):
        argv += ["--disable-slash-commands"]
    for plugin_dir in spec.get("pluginDirs") or []:
        argv += ["--plugin-dir", str(plugin_dir)]
    if "tools" in spec:
        argv += ["--tools", spec["tools"]]
    if spec.get("settings"):
        argv += ["--settings", str(spec["settings"])]
    if spec.get("agentsFile"):
        argv += ["--agents", str(spec["agentsFile"])]
    if "jsonSchema" in spec:
        argv += ["--json-schema", json.dumps(spec["jsonSchema"], separators=(",", ":"), allow_nan=False)]
    return argv


class StreamReader:
    """Reads the CLI's stream-json output from a growing file, by its own offset,
    and keeps only what the launcher needs."""

    def __init__(self):
        self.api_key_source = None
        self.mcp_servers = None      # names, or None before the init line
        self.init_verified = False   # the init line had a string apiKeySource and a server list
        self.first_meter = None
        self.meter = None
        self.result = None
        self.structured = None       # the result line's structured_output, when an object
        self.retries = 0             # api_retry lines since the last assistant line
        self.retry_status = None     # the last api_retry line's error_status
        self.assistant_error = None  # the last assistant line's error name, if it had one
        self.denials = []            # the result line's denied tool calls (see denials())
        self.tasks = []              # one per listed task_started line (see _task, _on_task)
        self.tasks_cut = False       # a line was dropped at TASKS_MAX, or was too long to read
        self.shell_tasks = 0         # shell commands' task lines in the foreground: not listed
        self.agent_lines = 0         # sub-agents' task lines read, listed or not
        self.task_shape = None       # the first task line in a shape nobody measured, in words
        self.subagent_stats = None   # the last result line's totals (see subagent_stats)
        self.claude_version = "unknown"   # the first init line's claude_code_version
        self.result_lines = 0        # result lines read: 2 when a background agent ended late
        self._offset = 0
        self._partial = b""
        self._skipping = False       # inside a line that passed MAX_LINE_BYTES

    def feed(self, f, budget=None) -> bool:
        """Read what has been appended to `f` since the last call, at most
        `budget` bytes (FEED_BUDGET_BYTES by default), so that a writer that
        stays ahead never keeps the caller from its deadline and heartbeat.
        Complete lines only; a partial last line waits for the next call.
        True when the end of the file was reached."""
        budget = FEED_BUDGET_BYTES if budget is None else budget
        read = 0
        while read < budget:
            chunk = _read_at(f, min(READ_CHUNK, budget - read), self._offset)
            if not chunk:
                return True
            self._offset += len(chunk)
            read += len(chunk)
            self._take(chunk)
        return False

    def _take(self, chunk: bytes) -> None:
        """Split one chunk into lines: every piece but the last ends a line."""
        pieces = chunk.split(b"\n")
        for piece in pieces[:-1]:
            if self._skipping:
                self._skipping = False          # the end of a line that was too long
                continue
            line, self._partial = self._partial + piece, b""
            if len(line) <= MAX_LINE_BYTES:
                self._line(line)
            else:
                self._too_long(line)
        if not self._skipping:
            self._partial += pieces[-1]
            if len(self._partial) > MAX_LINE_BYTES:
                self._too_long(self._partial)
                self._partial = b""
                self._skipping = True

    def _too_long(self, held: bytes) -> None:
        """A line is given up at MAX_LINE_BYTES. If what was read of it shows
        a task_started line, the list of tasks is no longer whole: that line
        carries the sub-agent's prompt, a model's text, and a prompt padded
        past the limit must not make its sub-agent invisible to the method's
        check. Fails closed (tasks_cut)."""
        if _TASK_HEAD.search(held):
            self.tasks_cut = True

    def _on_task(self, obj: dict) -> None:
        """One task_started line, by its kind. A shell command's (task_type
        SHELL_TASK and no subagent_type) in the foreground is only counted:
        every command of 2 seconds prints one where the background switch is
        not set, and it must not use up TASKS_MAX. One in the background
        (anything but False) is listed. A sub-agent's (AGENT_TASK) is listed.
        Any other line is listed with what it has. The first line that is
        neither, or a sub-agent's without a string type, a bool background
        and a whole depth, is kept in words as task_shape: the stream is in
        a shape nobody measured (see violation)."""
        task_type = obj.get("task_type")
        shell = task_type == SHELL_TASK and obj.get("subagent_type") is None
        if shell and obj.get("is_backgrounded") is False:
            self.shell_tasks += 1
            return
        entry = _task(obj)
        shape = None
        if task_type == AGENT_TASK:
            self.agent_lines += 1
            if None in (entry["type"], entry["backgrounded"], entry["depth"]):
                shape = AGENT_SHAPE
        elif not shell:
            shape = OTHER_SHAPE
        if shape is not None and self.task_shape is None:
            self.task_shape = shape.format(shown=_shown_type(task_type))
        if len(self.tasks) < TASKS_MAX:
            self.tasks.append(entry)
        else:
            self.tasks_cut = True

    def _line(self, line: bytes) -> None:
        try:
            obj = json.loads(line)
        except (ValueError, RecursionError):    # deep nesting fits under the size limit
            return
        if not isinstance(obj, dict):
            return
        kind = obj.get("type")
        if kind == "system" and obj.get("subtype") == "init":
            if self.mcp_servers is None:
                source, servers = obj.get("apiKeySource"), obj.get("mcp_servers")
                self.init_verified = isinstance(source, str) and isinstance(servers, list)
                self.api_key_source = source
                self.mcp_servers = [s.get("name") for s in servers or []
                                    if isinstance(s, dict)] if isinstance(servers, list) else []
                version = obj.get("claude_code_version")
                if (isinstance(version, str) and 1 <= len(version) <= VERSION_MAX
                        and version.isprintable()):
                    self.claude_version = version
        elif kind == "rate_limit_event":
            info = obj.get("rate_limit_info")
            if isinstance(info, dict):
                self.meter = info
                if self.first_meter is None:
                    self.first_meter = info
        elif kind == "system" and obj.get("subtype") == "api_retry":
            self.retries += 1
            self.retry_status = obj.get("error_status")
        elif kind == "system" and obj.get("subtype") == "task_started":
            self._on_task(obj)
        elif kind == "assistant":
            self.retries = 0             # the API answered: no longer retrying
            self.retry_status = None
            error = obj.get("error")
            self.assistant_error = error if isinstance(error, str) else None
        elif kind == "result":
            self.result_lines += 1
            self.result = obj
            self.denials = denials(obj.get("permission_denials"))
            self.subagent_stats = subagent_stats(obj)
            structured = obj.get("structured_output")
            self.structured = structured if isinstance(structured, dict) else None


def _unseen(reader):
    """What the result's own totals count that no listed line shows, in
    words, or None: sub-agents and no sub-agent line at all; a type with a
    count above 0 that no sub-agent line has; an agent in the background
    while no line is backgrounded; an agent inside another while no line
    has a depth above 1. None too when the list is not whole (tasks_cut):
    lines are then missing by the reader's own doing, and the cut list fails
    the build closed instead. When a line does show the thing, the method's
    rules throw the build away (factory_build.stream_problems), and this
    says nothing. `spawned` is never compared with the number of lines.

    Why these are the CLI's doing and not the item's: nobody has seen
    subagent_stats for a long run that compacted. If Claude Code counts
    something of its own there, every build would be thrown away after it
    was paid for."""
    stats = reader.subagent_stats
    if not isinstance(stats, dict) or reader.tasks_cut:
        return None

    def above(key, least):
        return _whole(stats.get(key)) and stats[key] > least

    if above("spawned", 0) and reader.agent_lines == 0:
        return NO_AGENT_LINES
    seen = {task.get("type") for task in reader.tasks if task.get("taskType") == AGENT_TASK}
    for name, number in (stats.get("by_type") or {}).items():
        if _whole(number) and number > 0 and name not in seen:
            return UNSEEN_TYPE.format(shown=_shown_type(name))
    if above("started_in_background", 0) and not any(
            task.get("backgrounded") is True for task in reader.tasks):
        return UNSEEN_BACKGROUND
    if above("max_depth", 1) and not any(
            _whole(task.get("depth")) and task["depth"] > 1 for task in reader.tasks):
        return UNSEEN_DEPTH
    return None


def violation(reader, spec, ended: bool = False):
    """A reason this run must not go on, or None. With `ended` (the process has
    finished on its own), a run that brought a result without a readable init
    line is `unverified`: the stream's shape has changed, and the billing and
    connector checks above cannot see. Fails closed. Never mid-run: the init
    line may simply not have arrived yet.

    A spec that names `agentsFile` (a full build, the only run with the Agent
    tool) is `unverified` too, at any time, once the stream shows a task line
    in a shape nobody measured (the reader's task_shape): the wait loop asks
    this on every pass, so the run is ended before it spends more. And, with
    `ended`, when the result's own totals count what no listed line shows
    (_unseen: the totals never charge an item by themselves). The detail
    names the Claude Code version and ends at what the operator can do. Why
    a hold: a change in the CLI is not the item's doing, and as a failed
    attempt it would be charged to every item at a full build's price. A
    spec without `agentsFile` never gets this: a direct build has no Agent
    tool."""
    source = reader.api_key_source
    if isinstance(source, str) and source != "none":
        return {"kind": "api-billing",
                "detail": f"the run would be billed to an API key (apiKeySource: {source})"}
    for meter in (reader.meter, reader.first_meter):
        if meter is not None and meter.get("isUsingOverage") is True:
            return {"kind": "overage", "detail": "the run is spending extra-usage credits"}
    allowed = spec.get("mcpServers") or []
    extra = [str(n) for n in reader.mcp_servers or [] if n not in allowed]
    if extra:
        return {"kind": "connectors",
                "detail": "the run loaded MCP server(s) it was not given: " + ", ".join(extra)}
    if spec.get("agentsFile"):
        what = reader.task_shape or (_unseen(reader) if ended else None)
        if what is not None:
            return {"kind": "unverified", "detail": UNMEASURED_DETAIL.format(
                version=reader.claude_version, what=what, remedy=UNMEASURED_EXIT)}
    if ended and reader.result is not None and not reader.init_verified:
        return {"kind": "unverified", "detail": UNVERIFIED_DETAIL}
    return None


def usage(result) -> dict:
    """{model: {inputTokens, outputTokens, cacheReadInputTokens,
    cacheCreationInputTokens, costUSD}} from a result, sub-agents included."""
    out = {}
    models = (result or {}).get("modelUsage") or {}
    for model, used in models.items():
        if isinstance(used, dict):
            out[model] = {k: used.get(k) or 0 for k in store.USAGE_KEYS}
    return out


def _tail(text: str) -> str:
    return (text or "").strip()[-500:]


def _plain_decimal(value) -> str:
    """0.25 -> '0.25', 1e-05 -> '0.00001'; never an exponent."""
    text = format(Decimal(str(value)), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _read_at(f, size: int, offset: int) -> bytes:
    """`size` bytes of `f` from `offset`, leaving a writer's place alone: on
    Windows `f` is a handle of the reader's own (_outputs)."""
    if hasattr(os, "pread"):
        return os.pread(f.fileno(), size, offset)
    f.seek(offset)
    return f.read(size)


@contextmanager
def _outputs(prompt: str):
    """(stdin, stdout, stderr) for the run and (stdout, stderr) to read them
    by. Files, not pipes: the run is over when the process is, whatever a
    descendant that kept an inherited descriptor does afterwards. On a Mac the
    reader reads the same file by its own offset (pread). Windows has no such
    call, and a file handed to a program shares its place with it, so there
    each file is opened twice, and the prompt is the input (build_argv)."""
    if not compat.WINDOWS:
        with tempfile.TemporaryFile() as out_f, tempfile.TemporaryFile() as err_f:
            yield (subprocess.DEVNULL, out_f, err_f), (out_f, err_f)
        return
    folder = Path(tempfile.mkdtemp(prefix="factory-run-"))
    opened = []

    def handle(name, mode):
        opened.append(open(folder / name, mode, buffering=0))
        return opened[-1]

    try:
        (folder / "in").write_bytes(prompt.encode("utf-8"))
        written = handle("in", "rb"), handle("out", "wb"), handle("err", "wb")
        yield written, (handle("out", "rb"), handle("err", "rb"))
    finally:
        for f in opened:
            f.close()
        shutil.rmtree(folder, ignore_errors=True)


def _killpg(proc, sig):
    if hasattr(proc, "held"):
        compat.end(proc)
        return
    try:
        os.killpg(proc.pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def _kill(proc):
    """End the run's whole process group and reap the leader. On Windows
    there is no signal a program could answer: its job ends at once."""
    if hasattr(proc, "held"):
        compat.end(proc)
        return
    _killpg(proc, signal.SIGTERM)
    try:
        proc.wait(timeout=KILL_GRACE)
    except subprocess.TimeoutExpired:
        pass
    _killpg(proc, signal.SIGKILL)    # also ends anything that ignored SIGTERM
    proc.wait()


def _read_tail(f) -> str:
    f.seek(0, os.SEEK_END)
    f.seek(max(0, f.tell() - 4 * 500))
    return f.read().decode("utf-8", "replace")


def _start_error(argv, env) -> str:
    """Why Popen failed, for the governor: "binary" when the program is missing
    or cannot be executed (the factory's fault), else "other" (an argument list
    that is too long, say: the item's)."""
    program = argv[0]
    found = program if os.sep in program else shutil.which(program, path=env.get("PATH"))
    return "binary" if not found or not os.access(found, os.X_OK) else "other"


def run(spec: dict, on_start=None, on_heartbeat=None, heartbeat_seconds: float = 30.0) -> dict:
    """Run one headless session to its end or its time limit. Never raises
    for a run that fails; the error is in the returned dict. An exception from
    a callback (or Ctrl-C) ends the run's process group and then propagates.

    `startError` says why a run never started: "cwd" (its working directory
    does not exist), "binary" (claude is missing or cannot be executed) or
    "other"; None once it has started. `structured` is the result line's
    structured_output (an object, else None); `apiRetries` counts the
    api_retry lines since the last assistant line (still retrying at the end),
    `apiRetryStatus` is the last one's error_status,
    `assistantError` is the last assistant line's error name, and `denials`
    the result line's denied tool calls ([] without a result line).
    `tasks` is one entry per listed task_started line (at most TASKS_MAX;
    `tasksCut` says more came, or one was too long to read), `shellTasks`
    counts the shell commands' lines in the foreground, which are not listed,
    `subagentStats` is the result line's own totals (subagent_stats; None
    without them) and `resultLines` how many result lines were printed.

    `extraEnv` adds the commit author's variables, RUN_ENV, a build's two
    folders (PATH_ENV) and the git pins (EXTRA_ENV) to the scrubbed
    environment; a spec whose extraEnv env_problem refuses raises ValueError
    before anything starts."""
    if os.environ.get(NO_REAL_RUNS_ENV) and not spec.get("binary"):
        raise RuntimeError(f"refusing to start a real run: {NO_REAL_RUNS_ENV} is set")
    problem = env_problem(spec)
    if problem is not None:
        raise ValueError(problem)
    started = time.monotonic()

    reader = StreamReader()

    def done(exit_code, timed_out, result, error, stderr, found=None, too_large=False,
             start_error=None):
        return {"exitCode": exit_code, "timedOut": timed_out,
                "durationMs": int((time.monotonic() - started) * 1000),
                "result": result, "error": error, "stderr": _tail(stderr),
                "meter": reader.meter, "firstMeter": reader.first_meter,
                "violation": found, "tooLarge": too_large, "startError": start_error,
                "structured": reader.structured, "apiRetries": reader.retries,
                "apiRetryStatus": reader.retry_status,
                "assistantError": reader.assistant_error, "denials": list(reader.denials),
                "tasks": [dict(t) for t in reader.tasks], "tasksCut": reader.tasks_cut,
                "shellTasks": reader.shell_tasks,
                "subagentStats": copy.deepcopy(reader.subagent_stats),
                "resultLines": reader.result_lines}

    if not os.path.isdir(str(spec["cwd"])):
        return done(None, False, None,
                    f"the run's working directory does not exist: {spec['cwd']}", "",
                    start_error="cwd")
    argv = build_argv(spec)
    env = scrubbed_env(spec.get("env"))
    env.update(spec.get("extraEnv") or {})
    too_big = "the run's output passed 200 MB"
    with _outputs(spec["prompt"]) as (files, (out_f, err_f)):
        proc = None
        # Popen is inside the try that ends the run: a SIGTERM (Terminated)
        # raised on the line after it would otherwise leave the run going.
        try:
            try:
                proc = compat.start(argv, spec["sessionId"], cwd=str(spec["cwd"]), env=env,
                                    stdin=files[0], stdout=files[1], stderr=files[2])
            except OSError as e:
                return done(None, False, None, f"could not start claude: {e}", "",
                            start_error=_start_error(argv, env))
            caught_up = True
            if on_start is not None:
                on_start(proc.pid)
            deadline = started + float(spec["timeoutSeconds"])
            beat = max(heartbeat_seconds, 0.1)
            next_beat = time.monotonic() + beat
            while True:
                # Every pass checks the time, the size and the heartbeat, whether
                # or not the reader has caught up with the writer.
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    _kill(proc)
                    reader.feed(out_f)          # what arrived since the last poll (bounded)
                    return done(proc.returncode, True, None,
                                f"timed out after {spec['timeoutSeconds']}s", _read_tail(err_f),
                                violation(reader, spec))
                try:
                    # A reader that is behind does not sleep: it goes on reading.
                    proc.wait(timeout=min(POLL_SECONDS, beat, remaining) if caught_up else 0)
                    break
                except subprocess.TimeoutExpired:
                    pass
                if os.fstat(out_f.fileno()).st_size > MAX_OUTPUT_BYTES:
                    _kill(proc)
                    return done(proc.returncode, False, reader.result, too_big,
                                _read_tail(err_f), too_large=True)
                caught_up = reader.feed(out_f)
                found = violation(reader, spec)
                if found is not None:
                    _kill(proc)
                    return done(proc.returncode, False, reader.result, found["detail"],
                                _read_tail(err_f), found)
                if on_heartbeat is not None and time.monotonic() >= next_beat:
                    next_beat = time.monotonic() + beat
                    on_heartbeat()
            # The leader is reaped, so its pid could in theory be reused before
            # this signal; the window is microseconds and a group id outlives
            # its leader while any member remains, so it is accepted.
            _killpg(proc, signal.SIGKILL)
            # The rest of the output, but bounded: a descendant in a session of
            # its own may still hold the file and write.
            at_end = reader.feed(out_f)
            while not at_end and reader._offset < MAX_OUTPUT_BYTES + FEED_BUDGET_BYTES:
                at_end = reader.feed(out_f)
            err = _read_tail(err_f)
        except BaseException:
            if proc is not None:
                _kill(proc)
            raise
        finally:
            compat.release(proc)

    if not at_end:
        return done(proc.returncode, False, reader.result, too_big, err,
                    violation(reader, spec), too_large=True)
    result = reader.result
    found = violation(reader, spec, ended=True)
    error = None
    if result is None:
        error = "claude printed no result"
        if proc.returncode != 0:
            error = f"claude exited {proc.returncode}: {_tail(err) or error}"
    elif proc.returncode != 0 or result.get("is_error") or result.get("subtype") != "success":
        subtype = result.get("subtype")
        error = f"run failed: {subtype if subtype != 'success' and subtype else 'exit ' + str(proc.returncode)}"
    if found is not None and error is None:
        error = found["detail"]
    return done(proc.returncode, False, result, error, err, found)   # tooLarge: only when cut short
