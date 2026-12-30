# skills/new-product-backlog/scripts/factory_store.py
"""The files the backlog factory keeps, and nothing else. Pure stdlib.

With D = the directory holding the backlog JSON:
  D/factory/config.json            the project's factory settings (committed)
  D/factory/.gitignore             ignores everything below (committed)
  D/factory/precedents.json        the operator's past answers (committed; factory_precedents.py)
  D/factory/state.json             last tick, current run, last refusal, probe
  D/factory/groomed.json           what the last groom of each item saw (git-ignored)
  D/factory/events-YYYY-MM.jsonl   the event log (factory_events.py)
  D/factory/summary.json           per-day totals of compressed months
  D/factory/tick.lock              the project's tick lock
  D/factory/stop                   the stop switch: exists means stopped
  D/factory/runs/<run-id>/         a stage run's result file
  D/factory/launchd.log            launchd's output for the job

and, in the machine folder that every factory on this computer shares
(~/.claude/product-backlog-factory, or $BACKLOG_FACTORY_MACHINE_DIR):
  <machine dir>/stop               the stop for every factory: exists means stopped
  <machine dir>/editors/<port>     an editor serving on that port (its pid inside)

and, outside every project, in the work root
(~/.product-backlog-factory/work, or $BACKLOG_FACTORY_WORK_DIR):
  <work root>/<project key>/<BL-NNN>/   an item's work folder (item_work_dir)

All times are UTC, written YYYY-MM-DDTHH:MM:SSZ.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import compat
import core
import factory_windows

try:
    import fcntl
except ImportError:           # not POSIX: the tick lock is not enforced
    fcntl = None

# The machine folder every factory on this computer shares (factory_machine,
# factory_telegram). Every test sets this variable to a temporary folder.
MACHINE_ENV = "BACKLOG_FACTORY_MACHINE_DIR"
# The guard a test process sets (factory_runner.NO_REAL_RUNS_ENV is the same
# string; a test ties the two). Its own literal here: the store imports no
# other factory module.
NO_REAL_RUNS_ENV = "BACKLOG_FACTORY_NO_REAL_RUNS"
# The root of the execution stages' work folders. Every test that ticks or
# touches a work folder sets this variable to a temporary folder.
WORK_ENV = "BACKLOG_FACTORY_WORK_DIR"
# The root of the items' short temporary folders (tmp_root). Every test that
# sets WORK_ENV sets this too (tests/support.temporary_work_dir).
TMP_ENV = "BACKLOG_FACTORY_TMP_DIR"
EDITOR_PORT = 8765          # `backlog.py serve`'s default port
EDITORS_MAX = 1024          # more entries than this in editors/: the ports are unknown
EDITORS_LOCK_SECONDS = 5    # register_editor waits this long for the editors folder's flock

VERSION = 1
MODES = ("off", "report", "on")
DRAWING_MODES = ("off", "on")      # stages.wireframe.mode
NOTE_MODES = ("off", "on")         # stages.note.mode
NOTICED_MODES = ("off", "on")      # stages.build.noticed.mode
STEPS_MODES = ("off", "on")        # stages.groom.yourSteps
NOTICED_PER_ITEM_MAX = 6
NOTICED_OPEN_MAX = 100
TELEGRAM_MODES = ("off", "on")
DETAIL_LEVELS = ("full", "minimal")
_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
MODEL_ALIASES = ("fable", "opus", "sonnet", "haiku")
SYNC_MODES = ("merge", "ff", "off")            # git.sync
MERGE_METHODS = ("squash", "merge", "rebase")  # merge.method
# merge.upTo (0.28.0): which changes the factory merges by itself. "kinds" are
# the rules by kind and size (classes, auto, maxLines, maxFiles), as before; a
# level merges every change whose rated risk is not above it (factory_risk).
MERGE_LEVELS = ("kinds",) + core.RISK_LEVELS
SETTLERS = ("operator", "factory")             # decisions.settledBy
SANDBOX_MODES = ("on", "off")                  # stages.verify.sandbox
# stages.build.instructions (0.19.0): a build leaves a note for the project's
# instruction files (notes, as before) or may edit the ones that exist (edit).
# stages.build.maxInstructionLines bounds such an edit: the lines it adds and
# deletes, all its files together.
INSTRUCTION_MODES = ("notes", "edit")
INSTRUCTION_LINES_MIN = 1
INSTRUCTION_LINES_MAX = 200
# Where a stage's input is copied inside an item's checkout. Here, not in
# factory_build, so factory_review can read it at load: factory_build is still
# half-loaded when factory_stages loads factory_review on factory_build's behalf.
INPUT_COPY = (".factory", "input.json")
# The stages with no mode of their own, and the stage whose mode they follow.
FOLLOWS = {"screen": "questions", "verify": "build", "review": "build"}
NEED_BUILDS = ("build", "verify", "review", "merge")        # off where builds_here says no
_REMOTE = re.compile(r"[A-Za-z0-9._-]{1,60}")      # fullmatch, as every pattern below
_BRANCH = re.compile(r"[A-Za-z0-9._/-]{1,100}")
_COMMAND_NAME = re.compile(r"[a-z0-9-]{1,40}")
_CLASS_NAME = _COMMAND_NAME
_HOST = re.compile(r"[A-Za-z0-9.*-]{1,200}")
VERIFY_COMMANDS_MAX = 20       # stages.verify.commands
SETUP_MAX = 10                 # workspace.setup
RUN_MAX = 2000                 # a command's shell line
PATTERNS_MAX = 100             # protected, stages.verify.testPaths
PATTERN_MAX = 200
HIDE_MAX = 50
HIDE_TEXT_MAX = 300
NETWORK_MAX = 20
MERGE_CLASSES_MAX = 20         # merge.classes
CLASS_PATTERNS_MAX = 50
USAGE_KEYS = ("inputTokens", "outputTokens", "cacheReadInputTokens",
              "cacheCreationInputTokens", "costUSD")
GITIGNORE = ("state.json\nsummary.json\nlocal.json\nevents-*.jsonl\nevents-*.jsonl.gz\n"
             "tick.lock\nstop\nlaunchd.log\nruns/\ngroomed.json\nnote.json\ngo-on.json\n"
             "*.tmp\n*.bad\n")
_ISO = "%Y-%m-%dT%H:%M:%SZ"


def one_line(value, limit: int = 64) -> str:
    """`value` as one line of plain text: no control, format or separator
    character (nothing can move the terminal's cursor or forge a line) and
    no lone surrogate (which no UTF-8 file or terminal can take), spaces
    collapsed, cut to `limit`. Anything but text is "". Used for every text
    read from a file or the network before it is printed."""
    text = value if isinstance(value, str) else ""
    text = "".join(" " if unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp", "Cs") else c
                   for c in text)
    return " ".join(text.split())[:limit]


def fold_name(text) -> str:
    """`text` (a path, a name or a pattern) as a disk that ignores case and
    Unicode form compares it (APFS, macOS's default): NFD, full Unicode case
    folding, NFD again (casefold can undo a decomposition), then NFC, so
    that one accented letter is one character again for a pattern's `?` or
    `[...]` (re-review B-5: `caf?.md` stopped matching `caf\u00e9.md`). Not
    lower(): the disk reads AGENTſ.md as AGENTS.md and straße as strasse.
    The one fold every comparison of a path with a pattern or with another
    path uses (factory_doors.path_matches, factory_build, factory_exec). On
    a disk that does not fold, it protects a little too much, which is
    accepted."""
    folded = unicodedata.normalize("NFD", unicodedata.normalize("NFD", os.fspath(text)).casefold())
    return unicodedata.normalize("NFC", folded)


DEFAULT_CONFIG = {
    "version": VERSION,
    "enabled": False,          # the operator switches the factory on
    "tickMinutes": 10,         # how often launchd runs a tick
    "maxAttempts": 2,          # failures of one stage before an item is parked
    "blackout": [],            # factory_windows.py
    "log": {"compressAfterMonths": 3, "deleteAfterMonths": 12},
    "probe": {"enabled": True, "model": "haiku", "timeoutSeconds": 120,
              "maxBudgetUsd": 0.25},
    # factory_governor: the account reserve, the project's share, what a point costs
    "governor": {"reserve": {"weekly": 80, "fiveHour": 90},
                 "share": {"mode": "report", "default": 20, "models": {}},
                 "ratePerPoint": {}, "meterMaxAgeMinutes": 30},
    # Each stage's mode and run limits. A missing key is filled from here on
    # load, so a later release can add one.
    "stages": {
        "prioritize": {"mode": "off", "model": "opus", "maxTurns": 60,
                       "maxBudgetUsd": 3.0, "timeoutSeconds": 1800},
        "select": {"mode": "off", "perDay": 3, "limit": 5, "exclude": [], "inFlight": 3},
        "groom": {"mode": "off", "model": "opus", "maxTurns": 60,
                  "maxBudgetUsd": 2.0, "timeoutSeconds": 1200, "regroomAfterDays": 3,
                  # Whether the groom names what only the operator can do, and a
                  # shipped item's review leaves such steps (factory_steps.py).
                  "yourSteps": "on"},
        "triage": {"mode": "off", "model": "opus", "maxTurns": 40,
                   "maxBudgetUsd": 1.0, "timeoutSeconds": 900},
        "questions": {"mode": "off", "model": "opus", "maxTurns": 60,
                      "maxBudgetUsd": 2.0, "timeoutSeconds": 1200},
        # No mode of its own: screen follows questions (stage_mode).
        "screen": {"model": "opus", "maxTurns": 40, "maxBudgetUsd": 1.0,
                   "timeoutSeconds": 900},
        "wireframe": {"mode": "off", "model": "opus", "maxTurns": 60, "maxBudgetUsd": 2.0,
                      "timeoutSeconds": 1200},
        # The execution stages. A build's method, model and limits follow the item's
        # complexity; verify and review follow the mode of build (stage_mode).
        "build": {"mode": "off", "maxRework": 1, "network": [], "instructions": "notes",
                  "maxInstructionLines": 40,
                  # Whether a computer that has no sandbox for a build (Windows)
                  # may build all the same (builds_here). Nothing on a Mac.
                  "unsandboxed": False,
                  # What a build or a review came across and did not fix goes onto the
                  # backlog when its item ships (factory_noticed.py).
                  "noticed": {"mode": "on", "perItem": 3, "openMax": 15}, "byComplexity": {
            "simple": {"method": "direct", "model": "sonnet", "maxTurns": 150,
                       "maxBudgetUsd": 6.0, "timeoutSeconds": 2700},
            "moderate": {"method": "full", "model": "opus", "maxTurns": 250,
                         "maxBudgetUsd": 30.0, "timeoutSeconds": 7200},
            "complex": {"method": "full", "model": "fable", "maxTurns": 400,
                        "maxBudgetUsd": 80.0, "timeoutSeconds": 10800}}},
        "verify": {"commands": [], "testPaths": ["tests/**", "**/*_test.*", "**/*.test.*"],
                   "sandbox": "on", "hide": [], "timeoutSeconds": 1800},
        "review": {"model": "opus", "modelAfterOpus": "fable", "maxTurns": 60,
                   "maxBudgetUsd": 3.0, "timeoutSeconds": 1200},
        "merge": {"mode": "off"},
        # The weekly note on what keeps going wrong (factory_note.py): a job.
        "note": {"mode": "off", "model": "opus", "maxTurns": 40, "maxBudgetUsd": 2.0,
                 "timeoutSeconds": 900},
    },
    # One-way doors: [{"name", "words", "paths"}]. Empty means the built-in list.
    "oneWayDoors": [],
    # A reversible decision's deadline is raisedAt plus this. settledBy: who
    # answers what the factory asks before a build (factory_settle.py).
    "decisions": {"deadlineHours": 48, "settledBy": "operator"},
    # Telegram: off or on, full or minimal texts, quiet hours in the shape of
    # blackout, and the daily digest's time.
    "notify": {"telegram": "off", "detail": "full", "quiet": [],
               "digest": {"at": "08:00", "tz": "America/New_York"}},
    # The execution stages: the remote and branch a build starts from and a
    # pull request targets, set-up commands for a fresh checkout, paths a
    # build may not change, and the rules for merging without the operator.
    # workspace.read: folders a set-up or verification command may read
    # (tools that are not on PATH, and the folder a program on PATH under
    # ~/.local or ~/.config links to), each written ~/... (never absolute:
    # the config is committed), in the home folder, which is otherwise
    # closed to every command (factory_exec.read_problem).
    "git": {"remote": "origin", "branch": "main", "sync": "merge"},
    "workspace": {"setup": [], "read": []},
    "protected": [],
    "merge": {"method": "squash", "auto": ["docs", "tests"],
              "classes": {"docs": ["docs/**", "README.md", "CHANGELOG.md"]},
              "maxLines": 300, "maxFiles": 10, "checksWaitMinutes": 60,
              # Up to which rated risk the factory merges, and how long a deploy
              # may take before the operator is told (factory_deploy.py).
              "upTo": "kinds", "deployWaitMinutes": 60},
}
# The blocks inside which load_config fills a missing key from the defaults,
# so a later release can add one. A parent comes before its child. The
# stages are filled one level deep by load_config itself.
FILLED_BLOCKS = (("decisions",), ("notify",), ("notify", "digest"), ("git",), ("workspace",),
                 ("merge",), ("stages", "build", "noticed"), ("stages", "build", "byComplexity"),
                 ("stages", "build", "byComplexity", "simple"),
                 ("stages", "build", "byComplexity", "moderate"),
                 ("stages", "build", "byComplexity", "complex"))
DOORS_MAX = 50
DOOR_LIST_MAX = 100
DOOR_TEXT_MAX = 200
EMPTY_STATE = {
    "version": VERSION,
    "lastTick": None,          # when a tick last held the lock
    "lastOutcome": None,       # that tick's outcome
    "run": None,               # the run in progress, if any
    "refused": None,           # {"check", "at", "detail"} while ticks are refused
    "probe": None,             # {"at", "ok", "error", "credentialExpiresAt", "meter"}
    "lastProbeDay": None,      # UTC date of the last probe
    "lastUpkeepDay": None,     # UTC date of the last log upkeep
    "hold": None,              # factory_governor hold record while the factory pauses itself
    "shareReported": None,     # the week a share overrun was last logged
    "heldItems": {},           # {item id or "job:<name>": {"kind", "count"}}: own runs' holds
    "suspect": None,           # {"item", "stage", "error", "run", "at"}: a failure the probe judges
    "pendingMeter": None,      # {"reading", "model", "at"}: a reading the meter file did not take
    "daily": None,             # {"day", ...}: what the day's front-half cycle has done
    "prioritizeHash": None,    # the backlog hash the last prioritisation saw
    "commitFailed": None,      # {"at", "reason"}: the last launcher commit git refused
    "notified": None,          # {"decisions": {...}, "alerts": {...}, ...}: what was sent
    "dueNoted": [],            # the decisions whose passed deadline was already logged
    "mainBehind": None,        # {"by", "since", "reason"}: local main is behind the remote
    "mergeError": None,        # {"reason", "since", "clean"}: the merge step's standing fault
    "sweepNoted": [],          # the work-folder sweep's problems already logged
    "mergeUnclear": {},        # {item id: text}: a gh pr merge failure not yet understood
    "mergeRetries": {},        # {item id: n}: gh pr merge failures GitHub could not answer
    # {stage: {"check", "detail", "since", "seen", "item"}}: a stage whose
    # prepare said not now, set aside for its tick. `since` is when the reason
    # began, `seen` when a prepare last gave it. Cleared when its prepare
    # returns, or when the stage is switched off or has no item left.
    "notNow": {},
    "plugin": None,            # the plugin's version at the last tick (plugin_version)
    "cardsNoted": [],          # items whose card could not be settled, already logged
    "deploy": None,            # what the last merges' workflow runs did (factory_deploy)
}
PLUGIN_FILE = Path(__file__).resolve().parents[3] / ".claude-plugin" / "plugin.json"
RETRIES_HIGH = 100              # mergeRetries: a count above this is not one
RESET_NOTE = "setAside"        # load_state(strict=True): the name a damaged file was set aside as


def is_plugin_version(value) -> bool:
    """Whether `value` can be a plugin's version: short, and safe to show."""
    return isinstance(value, str) and re.fullmatch(r"[0-9A-Za-z.+-]{1,40}", value) is not None


def plugin_version(path=PLUGIN_FILE):
    """The version of the plugin this code belongs to, or None when it cannot
    be told (a copy of the skill's folder alone has no plugin.json)."""
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))["version"]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None
    return value if is_plugin_version(value) else None


# ---------------------------------------------------------------- paths ----

def factory_dir(backlog_path) -> Path:
    return Path(backlog_path).parent / "factory"


def config_path(backlog_path) -> Path:
    return factory_dir(backlog_path) / "config.json"


def gitignore_path(backlog_path) -> Path:
    return factory_dir(backlog_path) / ".gitignore"


def state_path(backlog_path) -> Path:
    return factory_dir(backlog_path) / "state.json"


def stop_path(backlog_path) -> Path:
    return factory_dir(backlog_path) / "stop"


def lock_path(backlog_path) -> Path:
    return factory_dir(backlog_path) / "tick.lock"


def runs_dir(backlog_path) -> Path:
    return factory_dir(backlog_path) / "runs"


def launchd_log_path(backlog_path) -> Path:
    return factory_dir(backlog_path) / "launchd.log"


def project_key(backlog_path) -> str:
    """Eight hex characters naming the project on this computer: the sha1 of
    the resolved backlog path. The suffix of the launchd label."""
    return hashlib.sha1(str(Path(backlog_path).resolve()).encode()).hexdigest()[:8]


def precedents_path(backlog_path) -> Path:
    return factory_dir(backlog_path) / "precedents.json"


def owned_paths(backlog_path) -> list:
    """The factory files that belong in git. prioritize.owned_paths() adds
    these to the set the editor and the launcher may commit."""
    return [config_path(backlog_path), gitignore_path(backlog_path),
            precedents_path(backlog_path)]


def machine_dir() -> Path:
    """The folder every factory on this computer shares. Read from the
    environment on every call, so a test sets the variable before the call,
    not before the import."""
    override = os.environ.get(MACHINE_ENV)
    return Path(override) if override else Path.home() / ".claude" / "product-backlog-factory"


def machine_stop_path() -> Path:
    return machine_dir() / "stop"


def work_dir() -> Path:
    """The root of every work folder on this computer. Read from the
    environment on every call, as machine_dir is."""
    override = os.environ.get(WORK_ENV)
    return Path(override) if override else Path.home() / ".product-backlog-factory" / "work"


def work_escaped() -> bool:
    """True in a test process (NO_REAL_RUNS_ENV set) that named no work root:
    the real one must then never be read or written."""
    return bool(os.environ.get(NO_REAL_RUNS_ENV)) and not os.environ.get(WORK_ENV)


NO_BUILDS_HERE = ("Windows has no sealed-off area for a build, so building, reviewing and merging stay "
                  "off on this computer until you allow it in the settings of \u201cBuild it\u201d.")


def builds_here(cfg) -> bool:
    """Whether the factory may build on this computer. A build runs what a
    model wrote, and Windows has no sandbox to hold it, so there it takes the
    operator's own word (stages.build.unsandboxed). A config with no such
    block, as stage_mode may be given, has none."""
    if not compat.WINDOWS:
        return True
    stages = cfg.get("stages") if isinstance(cfg, dict) else None
    build = stages.get("build") if isinstance(stages, dict) else None
    return isinstance(build, dict) and build.get("unsandboxed") is True


def sandboxed(cfg) -> bool:
    """Whether the set-up and verification commands run in the sandbox."""
    return cfg["stages"]["verify"]["sandbox"] == "on" and not compat.WINDOWS


def builds_note(cfg):
    """The sentence for a project that builds, on a computer that may not;
    else None."""
    mode = cfg["stages"]["build"]["mode"]
    return None if mode == "off" or builds_here(cfg) else NO_BUILDS_HERE


def tmp_root() -> Path:
    """The root of the items' temporary folders: /private/tmp/pbf-<uid>, or
    what TMP_ENV names. Short on purpose: a unix socket's path is limited to
    104 bytes, and a command's TMPDIR under the home folder was too long for
    Python's multiprocessing inside the sandbox (measured: it fails from 72
    characters). Read from the environment on every call."""
    override = os.environ.get(TMP_ENV)
    if not override and compat.WINDOWS:     # beside the work root, in the account's own folder
        return Path.home() / ".product-backlog-factory" / "tmp"
    return Path(override) if override else Path("/private/tmp") / f"pbf-{compat.uid()}"


def tmp_escaped() -> bool:
    """True in a test process (NO_REAL_RUNS_ENV set) that named no
    temporary root: the real one must then never be created or touched."""
    return bool(os.environ.get(NO_REAL_RUNS_ENV)) and not os.environ.get(TMP_ENV)


def item_tmp_dir(backlog_path, item_id) -> Path:
    """The temporary folder of item `item_id` of this project: tmp_root()
    and 12 hex characters of a hash of the project key and the id. Raises
    ValueError for anything that is not an item id."""
    if not (isinstance(item_id, str) and core.ID_RE.fullmatch(item_id)):
        raise ValueError(f"not an item id: {item_id!r}")
    name = hashlib.sha256(f"{project_key(backlog_path)}/{item_id}".encode()).hexdigest()[:12]
    return tmp_root() / name


def item_work_dir(backlog_path, item_id) -> Path:
    """The work folder of item `item_id` of this project. Raises ValueError for
    anything that is not an item id, so no path can step outside the root."""
    if not (isinstance(item_id, str) and core.ID_RE.fullmatch(item_id)):
        raise ValueError(f"not an item id: {item_id!r}")
    return work_dir() / project_key(backlog_path) / item_id


# ----------------------------------------------------------------- time ----

def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime(_ISO)


def parse_iso(text: str) -> datetime:
    return datetime.strptime(text, _ISO).replace(tzinfo=timezone.utc)


# ------------------------------------------------------------------- io ----

# A lone surrogate (from an exception's text, say) cannot be written as
# UTF-8. Every JSON file the factory writes (write_json) and every event line
# replace it with U+FFFD, so that no text fails a save or the tick (review of
# wave 4, finding 6).
SURROGATES = re.compile("[\ud800-\udfff]")


def plain_text(text: str) -> str:
    """`text` with each lone surrogate replaced by U+FFFD."""
    return SURROGATES.sub("\ufffd", text)


def write_json(path: Path, obj) -> None:
    """Atomic write: temp file in the same directory, then os.replace. A
    lone surrogate in any text is written as U+FFFD (plain_text)."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    compat.write_text(tmp, plain_text(json.dumps(obj, indent=2, ensure_ascii=False)) + "\n")
    compat.replace(tmp, path)


def groomed_path(backlog_path) -> Path:
    return factory_dir(backlog_path) / "groomed.json"


def load_groomed(backlog_path, strict: bool = False) -> dict:
    """The groom memory. A missing file is {}. Anything else unreadable is {}
    too, unless `strict`: then it raises BacklogError, so a writer can leave
    a file it could not read alone."""
    try:
        data = json.loads(groomed_path(backlog_path).read_bytes().decode("utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        if strict:
            raise core.BacklogError(f"could not read the groom memory: {e}")
        return {}
    if not isinstance(data, dict):
        if strict:
            raise core.BacklogError("the groom memory is not a JSON object")
        return {}
    return data


def note_path(backlog_path) -> Path:
    """The weekly note (factory_note.py): git-ignored, as the event log it is
    made from."""
    return factory_dir(backlog_path) / "note.json"


def save_groomed(backlog_path, data: dict) -> None:
    ensure_dir(backlog_path)
    write_json(groomed_path(backlog_path), data)


def ensure_dir(backlog_path) -> Path:
    """Create D/factory and its .gitignore. Returns the directory."""
    directory = factory_dir(backlog_path)
    directory.mkdir(parents=True, exist_ok=True)
    ignore = gitignore_path(backlog_path)
    try:
        current = compat.read_text(ignore)
    except OSError:
        current = None
    if current != GITIGNORE:
        compat.write_text(ignore, GITIGNORE)
    return directory


# --------------------------------------------------------------- config ----

def _whole(value, low: int, high: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def validate_config(cfg: object) -> list[str]:
    """Problems with a factory config. Empty list == valid."""
    if not isinstance(cfg, dict):
        return ["config: must be an object"]
    problems: list[str] = []
    extra = [k for k in cfg if k not in DEFAULT_CONFIG]
    if extra:
        problems.append(f"config: unknown field(s): {', '.join(extra)}")
    missing = [k for k in DEFAULT_CONFIG if k not in cfg]
    if missing:
        return problems + [f"config: missing field(s): {', '.join(missing)}"]

    if cfg["version"] != VERSION:
        problems.append(f"config.version: must equal {VERSION}")
    if not isinstance(cfg["enabled"], bool):
        problems.append("config.enabled: must be true or false")
    if not _whole(cfg["tickMinutes"], 1, 1440):
        problems.append("config.tickMinutes: must be a whole number from 1 to 1440")
    if not _whole(cfg["maxAttempts"], 1, 10):
        problems.append("config.maxAttempts: must be a whole number from 1 to 10")
    problems.extend("config." + p for p in factory_windows.validate(cfg["blackout"]))

    log = cfg["log"]
    if not isinstance(log, dict) or set(log) != set(DEFAULT_CONFIG["log"]):
        problems.append("config.log: must have exactly compressAfterMonths and deleteAfterMonths")
    elif not (_whole(log["compressAfterMonths"], 1, 120)
              and _whole(log["deleteAfterMonths"], 2, 240)
              and log["deleteAfterMonths"] > log["compressAfterMonths"]):
        problems.append("config.log: compressAfterMonths must be at least 1 and "
                        "deleteAfterMonths must be larger")

    probe = cfg["probe"]
    if not isinstance(probe, dict) or set(probe) != set(DEFAULT_CONFIG["probe"]):
        problems.append("config.probe: must have exactly enabled, model, timeoutSeconds "
                        "and maxBudgetUsd")
    else:
        if not isinstance(probe["enabled"], bool):
            problems.append("config.probe.enabled: must be true or false")
        if not (isinstance(probe["model"], str) and probe["model"].strip()):
            problems.append("config.probe.model: must be a model name")
        if not _whole(probe["timeoutSeconds"], 10, 3600):
            problems.append("config.probe.timeoutSeconds: must be a whole number from 10 to 3600")
        budget = probe["maxBudgetUsd"]
        if (isinstance(budget, bool) or not isinstance(budget, (int, float))
                or not math.isfinite(budget) or budget <= 0):
            problems.append("config.probe.maxBudgetUsd: must be a finite number above 0")
    problems.extend(_validate_governor(cfg["governor"]))
    problems.extend(_validate_stages(cfg["stages"]))
    problems.extend(_validate_doors(cfg["oneWayDoors"]))
    problems.extend(_validate_decisions(cfg["decisions"]))
    problems.extend(_validate_notify(cfg["notify"]))
    problems.extend(_validate_git(cfg["git"]))
    workspace = cfg["workspace"]
    if not isinstance(workspace, dict) or set(workspace) != set(DEFAULT_CONFIG["workspace"]):
        problems.append("config.workspace: must have exactly setup and read")
    else:
        problems.extend(_validate_commands(workspace["setup"], "config.workspace.setup",
                                           SETUP_MAX))
        verify = cfg["stages"].get("verify") if isinstance(cfg["stages"], dict) else None
        problems.extend(_validate_read(workspace["read"],
                                       verify.get("hide") if isinstance(verify, dict) else []))
    if not _strings(cfg["protected"], PATTERNS_MAX, PATTERN_MAX):
        problems.append(f"config.protected: must be a list of at most {PATTERNS_MAX} "
                        f"patterns of at most {PATTERN_MAX} characters")
    problems.extend(_validate_merge(cfg["merge"]))
    return problems


def _validate_read(read, hide) -> list[str]:
    """workspace.read: at most HIDE_MAX strings of at most HIDE_TEXT_MAX
    characters, each one factory_exec.read_problem accepts against the
    account's home folder and stages.verify.hide (written ~/..., plain,
    neither the home folder itself nor in or above a hidden path). A
    problem never names the entry: it can name the account."""
    p = "config.workspace.read"
    if not _strings(read, HIDE_MAX, HIDE_TEXT_MAX):
        return [f"{p}: must be a list of at most {HIDE_MAX} strings of at most "
                f"{HIDE_TEXT_MAX} characters"]
    import factory_exec                 # at call time: it imports this module
    try:
        home = compat.account_home()
    except KeyError:
        home = str(Path.home())
    hide = [h for h in hide if isinstance(h, str)] if isinstance(hide, list) else []
    problems = []
    for n, entry in enumerate(read):
        why = factory_exec.read_problem(entry, home, hide)
        if why is not None:
            problems.append(f"{p}[{n}]: {why}")
    return problems


def _strings(value, most: int, length: int | None = None) -> bool:
    """A list of at most `most` strings, each of at most `length` characters
    when a length is given."""
    return (isinstance(value, list) and len(value) <= most
            and all(isinstance(v, str) and (length is None or len(v) <= length)
                    for v in value))


def _one_line(text) -> bool:
    """A non-empty line of plain text: no line break, control or separator
    character other than a tab."""
    return (isinstance(text, str) and text.strip() != ""
            and all(c == "\t" or unicodedata.category(c) not in ("Cc", "Zl", "Zp")
                    for c in text))


def _validate_git(git) -> list[str]:
    if not isinstance(git, dict) or set(git) != set(DEFAULT_CONFIG["git"]):
        return ["config.git: must have exactly remote, branch and sync"]
    problems: list[str] = []
    remote, branch = git["remote"], git["branch"]
    if not (isinstance(remote, str) and _REMOTE.fullmatch(remote)
            and not remote.startswith("-") and remote.strip(".")):
        # Only dots is a path to git ("." is this repository), not a remote.
        problems.append("config.git.remote: must be 1 to 60 letters, digits, '.', '_' or '-', "
                        "not starting with '-' and not only dots")
    if not (isinstance(branch, str) and _BRANCH.fullmatch(branch) and ".." not in branch
            and not branch.startswith(("-", "/"))):
        problems.append("config.git.branch: must be 1 to 100 letters, digits, '.', '_', '/' "
                        "or '-', with no '..' and not starting with '-' or '/'")
    if git["sync"] not in SYNC_MODES:
        problems.append(f"config.git.sync: must be one of {', '.join(SYNC_MODES)}")
    return problems


def _validate_commands(commands, p: str, most: int) -> list[str]:
    """A list of at most `most` commands, each exactly {name, run,
    timeoutSeconds}, names unique. A run holds no format character (Cf: a
    right-to-left override or a zero-width space would make the line the
    operator reads differ from the one that runs)."""
    if not isinstance(commands, list) or len(commands) > most:
        return [f"{p}: must be a list of at most {most} commands"]
    problems: list[str] = []
    names: set = set()
    for n, command in enumerate(commands):
        q = f"{p}[{n}]"
        if not (isinstance(command, dict) and set(command) == {"name", "run", "timeoutSeconds"}):
            problems.append(f"{q}: must have exactly name, run and timeoutSeconds")
            continue
        name = command["name"]
        if not (isinstance(name, str) and _COMMAND_NAME.fullmatch(name)):
            problems.append(f"{q}.name: must be 1 to 40 lower-case letters, digits or '-'")
        elif name in names:
            problems.append(f"{q}.name: {name!r} is used twice")
        else:
            names.add(name)
        run = command["run"]
        if not (_one_line(run) and len(run) <= RUN_MAX
                and not any(unicodedata.category(ch) == "Cf" for ch in run)):
            problems.append(f"{q}.run: must be one non-empty line of at most "
                            f"{RUN_MAX} characters, with no format character")
        if not _whole(command["timeoutSeconds"], 5, 7200):
            problems.append(f"{q}.timeoutSeconds: must be a whole number from 5 to 7200")
    return problems


def _validate_merge(merge) -> list[str]:
    defaults = DEFAULT_CONFIG["merge"]
    if not isinstance(merge, dict) or set(merge) != set(defaults):
        return ["config.merge: must have exactly " + ", ".join(defaults)]
    problems: list[str] = []
    if merge["method"] not in MERGE_METHODS:
        problems.append(f"config.merge.method: must be one of {', '.join(MERGE_METHODS)}")
    classes = merge["classes"]
    if not (isinstance(classes, dict) and len(classes) <= MERGE_CLASSES_MAX and all(
            isinstance(k, str) and _CLASS_NAME.fullmatch(k) and k != "tests" for k in classes)):
        problems.append(f"config.merge.classes: must map at most {MERGE_CLASSES_MAX} "
                        "class names (1 to 40 lower-case letters, digits or '-', not 'tests') "
                        "to lists of patterns")
        classes = None              # auto is then checked for shape only
    for name, patterns in (classes or {}).items():
        if not _strings(patterns, CLASS_PATTERNS_MAX, PATTERN_MAX):
            problems.append(f"config.merge.classes.{name}: must be a list of at most "
                            f"{CLASS_PATTERNS_MAX} patterns of at most {PATTERN_MAX} characters")
    auto = merge["auto"]
    if not (isinstance(auto, list) and all(
            isinstance(a, str) and (a == "tests" or classes is None or a in classes)
            for a in auto)):
        problems.append("config.merge.auto: must be a list of names, each tests or a "
                        "class of merge.classes")
    if not _whole(merge["maxLines"], 1, 100000):
        problems.append("config.merge.maxLines: must be a whole number from 1 to 100000")
    if not _whole(merge["maxFiles"], 1, 1000):
        problems.append("config.merge.maxFiles: must be a whole number from 1 to 1000")
    if not _whole(merge["checksWaitMinutes"], 0, 1440):
        problems.append("config.merge.checksWaitMinutes: must be a whole number from 0 to 1440")
    if merge["upTo"] not in MERGE_LEVELS:
        problems.append(f"config.merge.upTo: must be one of {', '.join(MERGE_LEVELS)}")
    if not _whole(merge["deployWaitMinutes"], 5, 1440):
        problems.append("config.merge.deployWaitMinutes: must be a whole number from 5 to 1440")
    return problems


def _validate_decisions(decisions) -> list[str]:
    if not isinstance(decisions, dict) or set(decisions) != set(DEFAULT_CONFIG["decisions"]):
        return ["config.decisions: must have exactly deadlineHours and settledBy"]
    problems = []
    if not _whole(decisions["deadlineHours"], 1, 720):
        problems.append("config.decisions.deadlineHours: must be a whole number from 1 to 720")
    if decisions["settledBy"] not in SETTLERS:
        problems.append(f"config.decisions.settledBy: must be {' or '.join(SETTLERS)}")
    return problems


def _validate_notify(notify) -> list[str]:
    defaults = DEFAULT_CONFIG["notify"]
    if not isinstance(notify, dict) or set(notify) != set(defaults):
        return ["config.notify: must have exactly telegram, detail, quiet and digest"]
    problems: list[str] = []
    if notify["telegram"] not in TELEGRAM_MODES:
        problems.append("config.notify.telegram: must be off or on")
    if notify["detail"] not in DETAIL_LEVELS:
        problems.append("config.notify.detail: must be full or minimal")
    problems.extend("config." + p
                    for p in factory_windows.validate(notify["quiet"], prefix="notify.quiet"))
    digest = notify["digest"]
    if not isinstance(digest, dict) or set(digest) != set(defaults["digest"]):
        problems.append("config.notify.digest: must have exactly at and tz")
        return problems
    if not (isinstance(digest["at"], str) and _HHMM.match(digest["at"])):
        problems.append("config.notify.digest.at: must be HH:MM on a 24-hour clock")
    try:
        if not isinstance(digest["tz"], str):
            raise ValueError
        ZoneInfo(digest["tz"])
    except (KeyError, ValueError, OSError):
        problems.append("config.notify.digest.tz: must be a timezone name such as "
                        "America/New_York")
    return problems


def stage_mode(cfg: dict, name: str) -> str:
    """The mode of stage or job `name`: its own; for screen, the mode of
    questions; for verify and review, the mode of build (FOLLOWS); "on" for a
    name the config has no entry for. On a computer that may not build
    (builds_here), "off" for the build, what follows it and the merge."""
    if name in NEED_BUILDS and not builds_here(cfg):
        return "off"
    stages = cfg.get("stages") if isinstance(cfg, dict) else None
    stages = stages if isinstance(stages, dict) else {}
    entry = stages.get(FOLLOWS.get(name, name))
    return entry.get("mode", "on") if isinstance(entry, dict) else "on"


def drawings_on(cfg) -> bool:
    """Whether this project draws new screens before it builds them:
    stages.wireframe.mode is "on". False for a config it cannot read and for
    one with no such block, where stage_mode would say "on": anything unclear
    is the side on which nothing changes. Never raises."""
    stages = cfg.get("stages") if isinstance(cfg, dict) else None
    entry = stages.get("wireframe") if isinstance(stages, dict) else None
    return isinstance(entry, dict) and entry.get("mode") == "on"


def note_on(cfg) -> bool:
    """Whether this project gets the weekly note: stages.note.mode is "on".
    As drawings_on: False for anything it cannot read. Never raises."""
    stages = cfg.get("stages") if isinstance(cfg, dict) else None
    entry = stages.get("note") if isinstance(stages, dict) else None
    return isinstance(entry, dict) and entry.get("mode") == "on"


def noticed_on(cfg) -> bool:
    """Whether what a build or a review noticed goes onto the backlog:
    stages.build.noticed.mode is "on" and builds are not off. As drawings_on:
    False for anything it cannot read. Never raises."""
    stages = cfg.get("stages") if isinstance(cfg, dict) else None
    build = stages.get("build") if isinstance(stages, dict) else None
    entry = build.get("noticed") if isinstance(build, dict) else None
    return (isinstance(entry, dict) and entry.get("mode") == "on"
            and build.get("mode") in ("report", "on"))


def steps_on(cfg) -> bool:
    """Whether the factory adds steps only the operator can do:
    stages.groom.yourSteps is not "off". True for anything it cannot read,
    unlike the switches above: missing means on. A step that is there holds
    whatever this says. Never raises."""
    stages = cfg.get("stages") if isinstance(cfg, dict) else None
    groom = stages.get("groom") if isinstance(stages, dict) else None
    return not (isinstance(groom, dict) and groom.get("yourSteps") == "off")


def merge_level(cfg) -> str:
    """Up to which rated risk the factory merges by itself (merge.upTo): a
    level of core.RISK_LEVELS, or "kinds", the rules by kind and size. Also
    "kinds" for a config it cannot read: the side on which nothing changes.
    Never raises."""
    merge = cfg.get("merge") if isinstance(cfg, dict) else None
    level = merge.get("upTo") if isinstance(merge, dict) else None
    return level if isinstance(level, str) and level in core.RISK_LEVELS else "kinds"


def factory_settles(cfg, stage=None) -> bool:
    """Whether the factory answers what it asks before a build by itself:
    decisions.settledBy is "factory" and, with `stage`, that stage's mode is
    "on": a stage in `report` is one the operator asked to look at. False for
    anything it cannot read. Never raises."""
    entry = cfg.get("decisions") if isinstance(cfg, dict) else None
    if not (isinstance(entry, dict) and entry.get("settledBy") == "factory"):
        return False
    return stage is None or stage_mode(cfg, stage) == "on"


def noticed_limits(cfg) -> tuple:
    """(how many items one shipped item may bring, how many of them may be
    open). The defaults for what it cannot read. Never raises."""
    defaults = DEFAULT_CONFIG["stages"]["build"]["noticed"]
    stages = cfg.get("stages") if isinstance(cfg, dict) else None
    build = stages.get("build") if isinstance(stages, dict) else None
    entry = build.get("noticed") if isinstance(build, dict) else None
    entry = entry if isinstance(entry, dict) else {}
    return tuple(entry[key] if _whole(entry.get(key), 1, most) else defaults[key]
                 for key, most in (("perItem", NOTICED_PER_ITEM_MAX),
                                   ("openMax", NOTICED_OPEN_MAX)))


def _validate_noticed(noticed, p: str) -> list[str]:
    keys = DEFAULT_CONFIG["stages"]["build"]["noticed"]
    if not isinstance(noticed, dict) or set(noticed) != set(keys):
        return [f"{p}: must have exactly " + ", ".join(keys)]
    problems: list[str] = []
    if noticed["mode"] not in NOTICED_MODES:
        problems.append(f"{p}.mode: must be off or on")
    if not _whole(noticed["perItem"], 1, NOTICED_PER_ITEM_MAX):
        problems.append(f"{p}.perItem: must be a whole number from 1 to {NOTICED_PER_ITEM_MAX}")
    if not _whole(noticed["openMax"], 1, NOTICED_OPEN_MAX):
        problems.append(f"{p}.openMax: must be a whole number from 1 to {NOTICED_OPEN_MAX}")
    return problems


def instruction_mode(cfg) -> str:
    """Whether a build may edit the project's instruction files: "edit" when
    stages.build.instructions says so, else "notes". Also "notes" for a
    config it cannot read (not an object, no stages, no build block, another
    value): the doors, the build, the review and the operator's views all ask
    this, some with a config a reader or a test put together, so it never
    raises and anything unclear is the closed side."""
    stages = cfg.get("stages") if isinstance(cfg, dict) else None
    build = stages.get("build") if isinstance(stages, dict) else None
    mode = build.get("instructions") if isinstance(build, dict) else None
    return "edit" if isinstance(mode, str) and mode == "edit" else "notes"


def _number(value, high: float) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and 0 < value <= high)


def _validate_stages(stages) -> list[str]:
    defaults = DEFAULT_CONFIG["stages"]
    if not isinstance(stages, dict) or set(stages) != set(defaults):
        return ["config.stages: must have exactly " + ", ".join(defaults)]
    problems: list[str] = []
    for name, stage in stages.items():
        p = f"config.stages.{name}"
        keys = defaults[name]
        if not isinstance(stage, dict) or set(stage) != set(keys):
            problems.append(f"{p}: must have exactly " + ", ".join(keys))
            continue
        if name == "wireframe":
            if stage["mode"] not in DRAWING_MODES:
                problems.append(f"{p}.mode: must be off or on (a drawing nobody waits for would "
                                "be paid for and never looked at)")
        elif name == "note":
            if stage["mode"] not in NOTE_MODES:
                problems.append(f"{p}.mode: must be off or on (the note only tells, so there "
                                "is nothing to report first)")
        elif "mode" in keys and stage["mode"] not in MODES:
            problems.append(f"{p}.mode: must be off, report or on")
        if "model" in keys and stage["model"] not in MODEL_ALIASES:
            problems.append(f"{p}.model: must be one of {', '.join(MODEL_ALIASES)} "
                            "(a bare alias, not a versioned id)")
        if "maxTurns" in keys and not _whole(stage["maxTurns"], 1, 500):
            problems.append(f"{p}.maxTurns: must be a whole number from 1 to 500")
        if "maxBudgetUsd" in keys and not _number(stage["maxBudgetUsd"], 100):
            problems.append(f"{p}.maxBudgetUsd: must be a finite number above 0, at most 100")
        if "timeoutSeconds" in keys and not _whole(stage["timeoutSeconds"], 30, 14400):
            problems.append(f"{p}.timeoutSeconds: must be a whole number from 30 to 14400")
        if "perDay" in keys and not _whole(stage["perDay"], 0, 50):
            problems.append(f"{p}.perDay: must be a whole number from 0 to 50")
        if "limit" in keys and not _whole(stage["limit"], 1, 200):
            problems.append(f"{p}.limit: must be a whole number from 1 to 200")
        if "regroomAfterDays" in keys and not _whole(stage["regroomAfterDays"], 0, 365):
            problems.append(f"{p}.regroomAfterDays: must be a whole number from 0 to 365")
        if "yourSteps" in keys and stage["yourSteps"] not in STEPS_MODES:
            problems.append(f"{p}.yourSteps: must be off or on")
        if "exclude" in keys:
            ex = stage["exclude"]
            if not (isinstance(ex, list) and all(
                    isinstance(i, str) and core.ID_RE.fullmatch(i) for i in ex)
                    and len(set(ex)) == len(ex)):
                problems.append(f"{p}.exclude: must be a list of item ids with no duplicates")
        if "inFlight" in keys and not _whole(stage["inFlight"], 1, 50):
            problems.append(f"{p}.inFlight: must be a whole number from 1 to 50")
        if "modelAfterOpus" in keys and stage["modelAfterOpus"] not in MODEL_ALIASES:
            problems.append(f"{p}.modelAfterOpus: must be one of {', '.join(MODEL_ALIASES)} "
                            "(a bare alias, not a versioned id)")
        if "maxRework" in keys and not _whole(stage["maxRework"], 0, 5):
            problems.append(f"{p}.maxRework: must be a whole number from 0 to 5")
        if "network" in keys:
            hosts = stage["network"]
            if not (isinstance(hosts, list) and len(hosts) <= NETWORK_MAX and all(
                    isinstance(h, str) and _HOST.fullmatch(h) for h in hosts)):
                problems.append(f"{p}.network: must be a list of at most {NETWORK_MAX} host "
                                "names of letters, digits, '.', '*' or '-'")
        if "instructions" in keys and stage["instructions"] not in INSTRUCTION_MODES:
            problems.append(f"{p}.instructions: must be one of "
                            f"{', '.join(INSTRUCTION_MODES)}")
        if "maxInstructionLines" in keys and not _whole(
                stage["maxInstructionLines"], INSTRUCTION_LINES_MIN, INSTRUCTION_LINES_MAX):
            problems.append(f"{p}.maxInstructionLines: must be a whole number from "
                            f"{INSTRUCTION_LINES_MIN} to {INSTRUCTION_LINES_MAX}")
        if "unsandboxed" in keys and not isinstance(stage["unsandboxed"], bool):
            problems.append(f"{p}.unsandboxed: must be true or false")
        if "noticed" in keys:
            problems.extend(_validate_noticed(stage["noticed"], f"{p}.noticed"))
        if "byComplexity" in keys:
            problems.extend(_validate_levels(stage["byComplexity"], f"{p}.byComplexity",
                                             defaults[name]["byComplexity"]))
        if "commands" in keys:
            problems.extend(_validate_commands(stage["commands"], f"{p}.commands",
                                               VERIFY_COMMANDS_MAX))
        if "testPaths" in keys and not _strings(stage["testPaths"], PATTERNS_MAX, PATTERN_MAX):
            problems.append(f"{p}.testPaths: must be a list of at most {PATTERNS_MAX} "
                            f"patterns of at most {PATTERN_MAX} characters")
        if "hide" in keys:
            if not _strings(stage["hide"], HIDE_MAX, HIDE_TEXT_MAX):
                problems.append(f"{p}.hide: must be a list of at most {HIDE_MAX} strings "
                                f"of at most {HIDE_TEXT_MAX} characters")
            else:
                import factory_exec     # at call time: it imports this module
                for n, entry in enumerate(stage["hide"]):
                    why = factory_exec.hide_problem(entry)
                    if why is not None:
                        problems.append(f"{p}.hide[{n}]: {why}")
        if "sandbox" in keys and stage["sandbox"] not in SANDBOX_MODES:
            problems.append(f"{p}.sandbox: must be on or off")
    return problems


def _validate_levels(levels, p: str, defaults: dict) -> list[str]:
    """A build's byComplexity: exactly one block per complexity, each exactly a
    method, a model and run limits, under the rules of every stage."""
    if not isinstance(levels, dict) or set(levels) != set(core.COMPLEXITIES):
        return [f"{p}: must have exactly " + ", ".join(core.COMPLEXITIES)]
    problems: list[str] = []
    for level in core.COMPLEXITIES:
        q = f"{p}.{level}"
        block, keys = levels[level], defaults[level]
        if not isinstance(block, dict) or set(block) != set(keys):
            problems.append(f"{q}: must have exactly " + ", ".join(keys))
            continue
        if block["method"] not in core.BUILD_METHODS:
            problems.append(f"{q}.method: must be one of {', '.join(core.BUILD_METHODS)}")
        if block["model"] not in MODEL_ALIASES:
            problems.append(f"{q}.model: must be one of {', '.join(MODEL_ALIASES)} "
                            "(a bare alias, not a versioned id)")
        if not _whole(block["maxTurns"], 1, 500):
            problems.append(f"{q}.maxTurns: must be a whole number from 1 to 500")
        if not _number(block["maxBudgetUsd"], 100):
            problems.append(f"{q}.maxBudgetUsd: must be a finite number above 0, at most 100")
        if not _whole(block["timeoutSeconds"], 30, 14400):
            problems.append(f"{q}.timeoutSeconds: must be a whole number from 30 to 14400")
    return problems


def _door_strings(value) -> bool:
    return (isinstance(value, list) and len(value) <= DOOR_LIST_MAX
            and all(isinstance(v, str) and len(v) <= DOOR_TEXT_MAX for v in value))


def _validate_doors(doors) -> list[str]:
    if not isinstance(doors, list) or len(doors) > DOORS_MAX:
        return [f"config.oneWayDoors: must be a list of at most {DOORS_MAX} doors"]
    problems: list[str] = []
    names: set = set()
    for n, door in enumerate(doors):
        p = f"config.oneWayDoors[{n}]"
        if not (isinstance(door, dict) and set(door) == {"name", "words", "paths"}):
            problems.append(f"{p}: must have exactly name, words and paths")
            continue
        if not (isinstance(door["name"], str) and door["name"].strip()):
            problems.append(f"{p}.name: must be a non-empty string")
        elif door["name"] in names:
            problems.append(f"{p}.name: {door['name']!r} is used twice")
        else:
            names.add(door["name"])
        for key in ("words", "paths"):
            if not _door_strings(door[key]):
                problems.append(f"{p}.{key}: must be a list of at most {DOOR_LIST_MAX} "
                                f"strings of at most {DOOR_TEXT_MAX} characters")
    return problems


def _validate_governor(gov) -> list[str]:
    defaults = DEFAULT_CONFIG["governor"]
    if not isinstance(gov, dict) or set(gov) != set(defaults):
        return ["config.governor: must have exactly reserve, share, ratePerPoint "
                "and meterMaxAgeMinutes"]
    problems: list[str] = []
    reserve = gov["reserve"]
    if not isinstance(reserve, dict) or set(reserve) != set(defaults["reserve"]):
        problems.append("config.governor.reserve: must have exactly weekly and fiveHour")
    elif not (_whole(reserve["weekly"], 1, 100) and _whole(reserve["fiveHour"], 1, 100)):
        problems.append("config.governor.reserve: weekly and fiveHour must be whole "
                        "numbers from 1 to 100")
    share = gov["share"]
    if not isinstance(share, dict) or set(share) != set(defaults["share"]):
        problems.append("config.governor.share: must have exactly mode, default and models")
    else:
        if share["mode"] not in ("off", "report", "on"):
            problems.append("config.governor.share.mode: must be off, report or on")
        if not _whole(share["default"], 0, 100):
            problems.append("config.governor.share.default: must be a whole number "
                            "from 0 to 100")
        models = share["models"]
        if not isinstance(models, dict) or not all(
                isinstance(k, str) and _whole(v, 0, 100) for k, v in models.items()):
            problems.append("config.governor.share.models: must map a model family "
                            "to a whole number from 0 to 100")
    rates = gov["ratePerPoint"]
    if not isinstance(rates, dict) or not all(
            isinstance(k, str) and isinstance(v, (int, float)) and not isinstance(v, bool)
            and math.isfinite(v) and v > 0 for k, v in rates.items()):
        problems.append("config.governor.ratePerPoint: must map a window name to a "
                        "finite number above 0")
    if not _whole(gov["meterMaxAgeMinutes"], 1, 1440):
        problems.append("config.governor.meterMaxAgeMinutes: must be a whole number "
                        "from 1 to 1440")
    return problems


def load_config(backlog_path) -> dict:
    """The project's config. Defaults when there is no file; a key the file
    lacks is filled from the defaults, so a later release can add settings."""
    try:
        text = compat.read_text(config_path(backlog_path))
    except FileNotFoundError:
        return copy.deepcopy(DEFAULT_CONFIG)
    except OSError as e:
        raise core.BacklogError(f"could not read the factory config: {e}")
    except UnicodeDecodeError:
        raise core.BacklogError("the factory config is not UTF-8 text")
    try:
        cfg = json.loads(text)
    except json.JSONDecodeError as e:
        raise core.BacklogError(f"the factory config is not valid JSON: {e}")
    if isinstance(cfg, dict):
        for key, value in DEFAULT_CONFIG.items():
            cfg.setdefault(key, copy.deepcopy(value))
        stages = cfg["stages"]
        if isinstance(stages, dict):    # a stage or a key a later release added
            for name, defaults in DEFAULT_CONFIG["stages"].items():
                stage = stages.setdefault(name, copy.deepcopy(defaults))
                if isinstance(stage, dict):
                    for key, value in defaults.items():
                        stage.setdefault(key, copy.deepcopy(value))
        merge = cfg["merge"]
        if isinstance(merge, dict) and "auto" not in merge and isinstance(
                merge.get("classes"), dict):
            # The default auto names docs: with classes of its own that hold
            # no docs class, it would make the config impossible to load.
            merge["auto"] = [a for a in DEFAULT_CONFIG["merge"]["auto"]
                             if a == "tests" or a in merge["classes"]]
        for path in FILLED_BLOCKS:
            block, defaults = cfg, DEFAULT_CONFIG
            for key in path:
                block = block.get(key) if isinstance(block, dict) else None
                defaults = defaults[key]
            if isinstance(block, dict):
                for key, value in defaults.items():
                    block.setdefault(key, copy.deepcopy(value))
    problems = validate_config(cfg)
    if problems:
        raise core.BacklogError("the factory config is invalid:\n  - " + "\n  - ".join(problems))
    return cfg


def _as_kept(cfg: dict) -> dict:
    """`cfg` as the file holds it: without stages.build.unsandboxed while that
    is false. The file is shared by git, and a copy of the plugin older than
    0.33.0 refuses a config with a key it does not know: one that nobody
    switched on must not stop the factory on another computer."""
    build = cfg["stages"]["build"]
    if build.get("unsandboxed") is not False:
        return cfg
    build = {key: value for key, value in build.items() if key != "unsandboxed"}
    return dict(cfg, stages=dict(cfg["stages"], build=build))


def save_config(backlog_path, cfg: dict) -> dict:
    problems = validate_config(cfg)
    if problems:
        raise core.BacklogError("cannot save the factory config:\n  - " + "\n  - ".join(problems))
    ensure_dir(backlog_path)
    write_json(config_path(backlog_path), _as_kept(cfg))
    return cfg


# ---------------------------------------------------------------- state ----

def load_state(backlog_path, strict: bool = False) -> dict:
    """The volatile state. A missing file means a fresh one.

    Readers (status, resume, doctor) load leniently: a file that cannot be
    read or decoded gives a fresh state. The tick loads strictly, because it
    writes the state back and the state carries holds and run records: a file
    it cannot read raises BacklogError (the tick fails, nothing is
    overwritten), and a file that is not a JSON object is set aside as
    state.json.<UTC stamp>.bad and a fresh state is used, with the set-aside
    name under RESET_NOTE for the tick to report and remove."""
    state = copy.deepcopy(EMPTY_STATE)
    path = state_path(backlog_path)
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return state
    except OSError as e:
        if strict:
            raise core.BacklogError(f"could not read the factory state: {e}")
        return state
    try:
        stored = json.loads(raw.decode("utf-8"))
    except ValueError:              # not UTF-8, or not JSON
        stored = None
    if not isinstance(stored, dict):
        if strict:
            state[RESET_NOTE] = _set_aside(path)
        return state
    state.update({k: v for k, v in stored.items() if k in EMPTY_STATE})
    for key in ("refused", "run", "probe"):   # a bad hand edit must not fail every tick
        if not isinstance(state[key], dict):
            state[key] = None
    hold = state["hold"]
    # A hold with no kind cannot be checked or cleared; an unknown kind is
    # kept, for the operator's resume to clear.
    state["hold"] = hold if isinstance(hold, dict) and isinstance(hold.get("kind"), str) else None
    if not isinstance(state["shareReported"], str):
        state["shareReported"] = None
    if not is_plugin_version(state["plugin"]):
        state["plugin"] = None
    held = state["heldItems"]
    state["heldItems"] = {k: v for k, v in held.items() if _held_entry(k, v)} \
        if isinstance(held, dict) else {}
    suspect = state["suspect"]
    if not (isinstance(suspect, dict) and isinstance(suspect.get("item"), str)
            and isinstance(suspect.get("stage"), str)):
        state["suspect"] = None
    pending = state["pendingMeter"]
    reading = pending.get("reading") if isinstance(pending, dict) else None
    if not (isinstance(reading, dict) and isinstance(reading.get("windows"), dict)
            and isinstance(reading.get("overage"), dict)
            and isinstance(pending.get("model"), str) and isinstance(pending.get("at"), str)):
        state["pendingMeter"] = None
    daily = state["daily"]
    if not (isinstance(daily, dict) and isinstance(daily.get("day"), str)):
        state["daily"] = None
    if not isinstance(state["prioritizeHash"], str):
        state["prioritizeHash"] = None
    failed = state["commitFailed"]
    if not (isinstance(failed, dict) and isinstance(failed.get("reason"), str)):
        state["commitFailed"] = None
    notified = state["notified"]
    if not (isinstance(notified, dict) and isinstance(notified.get("decisions"), dict)
            and isinstance(notified.get("alerts"), dict)):
        state["notified"] = None
    due = state["dueNoted"]
    if not (isinstance(due, list) and all(isinstance(d, str) for d in due)):
        state["dueNoted"] = []
    behind = state["mainBehind"]
    # `by` None: git could not count the commits (factory_git.sync_main).
    if not (isinstance(behind, dict) and "by" in behind
            and (behind["by"] is None or _whole(behind["by"], 0, 10**9))
            and isinstance(behind.get("since"), str) and isinstance(behind.get("reason"), str)):
        state["mainBehind"] = None
    noted = state["sweepNoted"]
    if not (isinstance(noted, list) and all(isinstance(n, str) for n in noted)):
        state["sweepNoted"] = []
    unclear = state["mergeUnclear"]
    if not (isinstance(unclear, dict) and all(
            isinstance(k, str) and core.ID_RE.fullmatch(k) and isinstance(v, str) and v
            for k, v in unclear.items())):
        state["mergeUnclear"] = {}
    retries = state["mergeRetries"]
    if not (isinstance(retries, dict) and all(
            isinstance(k, str) and core.ID_RE.fullmatch(k) and _whole(v, 1, RETRIES_HIGH)
            for k, v in retries.items())):
        state["mergeRetries"] = {}
    error = state["mergeError"]
    if not (isinstance(error, dict) and isinstance(error.get("reason"), str)
            and isinstance(error.get("since"), str)):
        state["mergeError"] = None
    aside = state["notNow"]
    state["notNow"] = {k: v for k, v in aside.items()
                       if isinstance(v, dict) and isinstance(v.get("check"), str)
                       and isinstance(v.get("detail"), str)} if isinstance(aside, dict) else {}
    return state


def _set_aside(path: Path) -> str:
    """Rename a damaged file (state.json, note.json) to <name>.<UTC stamp>.bad,
    never over an earlier one. Returns the new name; raises BacklogError if it
    cannot."""
    stamp = now_utc().strftime("%Y%m%dT%H%M%SZ")
    target = path.with_name(f"{path.name}.{stamp}.bad")
    n = 1
    while target.exists():
        n += 1
        target = path.with_name(f"{path.name}.{stamp}-{n}.bad")
    try:
        compat.replace(path, target)
    except OSError as e:
        raise core.BacklogError(f"could not set the damaged {path.name} aside: {e}")
    return target.name


def _held_entry(item, entry) -> bool:
    return (isinstance(item, str) and isinstance(entry, dict)
            and isinstance(entry.get("kind"), str) and _whole(entry.get("count"), 1, 10**6))


def save_state(backlog_path, state: dict) -> None:
    ensure_dir(backlog_path)
    write_json(state_path(backlog_path), state)


# ---------------------------------------------------------- stop switch ----

def _read_stop(path: Path):
    """{"at", "by"} when the stop file at `path` is there, else None. Fails
    closed: only a missing file means "not stopped"; anything that cannot be
    read or decoded means stopped."""
    try:
        text = compat.read_text(path)
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError):
        return {"at": None, "by": "file"}
    try:
        info = json.loads(text)
    except (ValueError, RecursionError):    # RecursionError: nested too deeply to decode
        info = None
    if not isinstance(info, dict):
        return {"at": None, "by": "file"}
    return {"at": info.get("at"), "by": info.get("by") or "file"}


def stopped(backlog_path):
    """{"at", "by"} while the project's stop switch is set; else, while the
    stop for every factory on this computer is set, its {"at", "by"} with
    "everywhere": True; else None. Every stop check calls this, so each one
    sees both files. A stop file made by hand (`touch stop`) counts, and both
    fail closed (_read_stop)."""
    own = _read_stop(stop_path(backlog_path))
    if own is not None:
        return own
    everywhere = machine_stopped()
    if everywhere is not None:
        return dict(everywhere, everywhere=True)
    return None


def set_stop(backlog_path, by: str, now: datetime | None = None) -> dict:
    ensure_dir(backlog_path)
    info = {"at": iso(now or now_utc()), "by": by}
    write_json(stop_path(backlog_path), info)
    return info


def clear_stop(backlog_path) -> bool:
    """Clear the stop switch. True if it was set."""
    return _clear(stop_path(backlog_path), "the stop switch")


def _clear(path: Path, what: str) -> bool:
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False
    except OSError as e:
        raise core.BacklogError(f"could not clear {what} at {path} ({e}); remove it by hand")


def machine_escaped() -> bool:
    """True in a test process (NO_REAL_RUNS_ENV set) that named no machine
    folder: the real one is then never read or written. A test that wants a
    machine-folder file (the stop, the Telegram files) sets MACHINE_ENV to a
    temporary folder."""
    return bool(os.environ.get(NO_REAL_RUNS_ENV)) and not os.environ.get(MACHINE_ENV)


def editors_dir() -> Path:
    return machine_dir() / "editors"


def _port(value):
    """`value` as a port (a whole number from 1 to 65535), else None."""
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 65535:
        return None
    return value


def _is_port_name(name) -> bool:
    """True for a file name that is a port written plainly: ASCII digits, no
    sign, no leading zero, from 1 to 65535."""
    return (isinstance(name, str) and name.isascii() and name.isdigit()
            and str(int(name)) == name and _port(int(name)) is not None)


def _prune_editors(folder: Path) -> None:
    """Remove the notes in `folder` whose recorded pid is certainly gone
    (os.kill(pid, 0) raises ProcessLookupError). A note that cannot be read,
    that holds no positive whole number, or whose check fails any other way
    (a pid of another user's process gives PermissionError) is left. Called
    only by register_editor: never by the tick and never by a profile."""
    for name in os.listdir(folder):
        if not _is_port_name(name):
            continue
        note = folder / name
        try:
            text = note.read_text(encoding="utf-8").strip()
        except (OSError, ValueError):
            continue
        if not (text.isascii() and text.isdigit()) or int(text) <= 0:
            continue
        try:
            os.kill(int(text), 0)
        except ProcessLookupError:
            try:
                note.unlink()
            except OSError:
                pass
        except (OSError, OverflowError, ValueError):
            pass


def register_editor(port) -> bool:
    """Note that an editor serves on `port` on this computer: the file
    <machine dir>/editors/<port>, holding the pid, written atomically. The
    command sandbox refuses connections to every port noted here
    (factory_exec.profile). First the notes of editors that are certainly
    gone are removed (_prune_editors), with the folder's flock held across
    the prune and the write (_lock_editors; not got in time, no prune). False, and nothing written, for a
    port that is not one, in a test process that named no machine folder
    (machine_escaped), or when anything fails. Never raises an Exception."""
    if _port(port) is None or machine_escaped() or compat.WINDOWS:
        return False                    # on Windows no sandbox reads the notes
    tmp = fd = None
    try:
        folder = editors_dir()
        folder.mkdir(parents=True, exist_ok=True)
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        if _lock_editors(fd):
            try:
                _prune_editors(folder)
            except Exception:
                pass                    # a note left behind closes a port nobody uses
        target = folder / str(port)
        tmp = target.with_name(f".{port}.{os.getpid()}.tmp")
        tmp.write_text(f"{os.getpid()}\n", encoding="utf-8")
        os.replace(tmp, target)
    except Exception:
        if tmp is not None:
            try:
                tmp.unlink()
            except Exception:
                pass
        return False
    finally:
        if fd is not None:
            os.close(fd)                # releases the flock
    return True


def _lock_editors(fd) -> bool:
    """Take the flock on the editors folder (open as `fd`), trying for
    EDITORS_LOCK_SECONDS. register_editor holds it across its prune and its
    write: without it, one editor's prune could read a dead pid, a second
    editor write its own note on that port, and the first remove that note,
    leaving a live editor's port open to a command. False when it was not
    got: the caller then writes its note without pruning."""
    import fcntl
    import time
    deadline = time.monotonic() + EDITORS_LOCK_SECONDS
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)
        except OSError:
            return False


def unregister_editor(port) -> bool:
    """Remove the note register_editor wrote for `port`. False when there
    was none, it could not be removed, or in a test process that named no
    machine folder. Never raises an Exception. A note left by an editor that
    was killed closes a port nobody listens on, until the next editor
    registers and prunes it."""
    if _port(port) is None or machine_escaped():
        return False
    try:
        (editors_dir() / str(port)).unlink()
    except Exception:
        return False
    return True


def registered_editor_ports():
    """The ports editors registered here, sorted: every name in <machine
    dir>/editors that is a port written plainly (_is_port_name). [] when
    none did: a machine folder or an editors folder that does not exist, and
    a test process that named no machine folder (nothing is read).

    None means the ports are unknown, and the caller must treat every port
    on this computer as an editor's: the editors folder exists but cannot be
    listed (or is not a folder), the machine folder cannot be named, or it
    holds more than EDITORS_MAX entries. Never raises an Exception. The one
    reader: editor_ports (the profile's) and doctor's editors line use it."""
    if machine_escaped():
        return []
    try:
        names = os.listdir(editors_dir())
    except FileNotFoundError:
        return []
    except Exception:
        return None
    if len(names) > EDITORS_MAX:
        return None
    return sorted({int(name) for name in names if _is_port_name(name)})


def editor_ports():
    """The ports an editor may serve on here, sorted: EDITOR_PORT, which is
    always closed, and every registered one (registered_editor_ports). None
    when those are unknown."""
    found = registered_editor_ports()
    return None if found is None else sorted({EDITOR_PORT} | set(found))


def machine_stopped():
    """{"at", "by"} while the stop for every factory on this computer is set
    (the machine folder's `stop`), else None. The rules of the project's own
    stop: only a missing file means "not stopped"."""
    if machine_escaped():
        return None
    return _read_stop(machine_stop_path())


def set_machine_stop(by: str, now: datetime | None = None) -> dict:
    """Stop every factory on this computer. Creates the machine folder. When
    the stop cannot be written whole (a full disk), an empty `stop` file is
    made instead, or one there is emptied: it reads as stopped too (by
    "file"). Raises only when that fails as well."""
    if machine_escaped():
        raise RuntimeError(f"refusing to write the machine's stop file: {NO_REAL_RUNS_ENV} "
                           f"is set and {MACHINE_ENV} is not")
    directory = machine_dir()
    directory.mkdir(parents=True, exist_ok=True)
    info = {"at": iso(now or now_utc()), "by": by}
    target = directory / "stop"
    try:
        write_json(target, info)
    except OSError:
        try:
            target.with_name(target.name + ".tmp").unlink()     # what the write left
        except OSError:
            pass
        with open(target, "w", encoding="utf-8"):            # creates, or empties one there
            pass
    return info


def clear_machine_stop() -> bool:
    """Clear the stop for every factory on this computer. True if it was set;
    anything there that cannot be removed raises BacklogError naming the path."""
    if machine_escaped():
        return False
    return _clear(machine_stop_path(), "the stop for every factory on this computer")


# ------------------------------------------------------------ tick lock ----

@contextmanager
def tick_lock(backlog_path):
    """Yield True when this process holds the project's tick lock, False when
    another tick does. Never waits. The descriptor is not inherited by a child
    process, so a run that outlives its tick does not keep the lock."""
    ensure_dir(backlog_path)
    fd = os.open(lock_path(backlog_path), os.O_RDWR | os.O_CREAT, 0o644)
    held = True
    try:
        try:
            compat.try_lock(fd)
        except BlockingIOError:
            held = False                # any other error propagates, after the close below
        yield held
    finally:
        if held:
            try:
                compat.unlock(fd)
            except OSError:
                pass
        os.close(fd)
