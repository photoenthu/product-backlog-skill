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

VERSION = 1
MODES = ("off", "report", "on")
TELEGRAM_MODES = ("off", "on")
DETAIL_LEVELS = ("full", "minimal")
_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
MODEL_ALIASES = ("fable", "opus", "sonnet", "haiku")
USAGE_KEYS = ("inputTokens", "outputTokens", "cacheReadInputTokens",
              "cacheCreationInputTokens", "costUSD")
GITIGNORE = ("state.json\nsummary.json\nlocal.json\nevents-*.jsonl\nevents-*.jsonl.gz\n"
             "tick.lock\nstop\nlaunchd.log\nruns/\ngroomed.json\n*.tmp\n*.bad\n")
_ISO = "%Y-%m-%dT%H:%M:%SZ"


def one_line(value, limit: int = 64) -> str:
    """`value` as one line of plain text: no control, format or separator
    character (nothing can move the terminal's cursor or forge a line),
    spaces collapsed, cut to `limit`. Anything but text is "". Used for every
    text read from a file or the network before it is printed."""
    text = value if isinstance(value, str) else ""
    text = "".join(" " if unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") else c
                   for c in text)
    return " ".join(text.split())[:limit]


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
    # The front half: each stage's mode and run limits. A missing key is filled
    # from here on load, so a later release can add one.
    "stages": {
        "prioritize": {"mode": "off", "model": "opus", "maxTurns": 60,
                       "maxBudgetUsd": 3.0, "timeoutSeconds": 1800},
        "select": {"mode": "off", "perDay": 3, "limit": 5, "exclude": []},
        "groom": {"mode": "off", "model": "opus", "maxTurns": 60,
                  "maxBudgetUsd": 2.0, "timeoutSeconds": 1200, "regroomAfterDays": 3},
        "triage": {"mode": "off", "model": "opus", "maxTurns": 40,
                   "maxBudgetUsd": 1.0, "timeoutSeconds": 900},
        "questions": {"mode": "off", "model": "opus", "maxTurns": 60,
                      "maxBudgetUsd": 2.0, "timeoutSeconds": 1200},
        # No mode of its own: screen follows questions (stage_mode).
        "screen": {"model": "opus", "maxTurns": 40, "maxBudgetUsd": 1.0,
                   "timeoutSeconds": 900},
    },
    # One-way doors: [{"name", "words", "paths"}]. Empty means the built-in list.
    "oneWayDoors": [],
    # A reversible decision's deadline is raisedAt plus this.
    "decisions": {"deadlineHours": 48},
    # Telegram: off or on, full or minimal texts, quiet hours in the shape of
    # blackout, and the daily digest's time.
    "notify": {"telegram": "off", "detail": "full", "quiet": [],
               "digest": {"at": "08:00", "tz": "America/New_York"}},
}
# The blocks inside which load_config fills a missing key from the defaults,
# so a later release can add one.
FILLED_BLOCKS = (("decisions",), ("notify",), ("notify", "digest"))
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
}
RESET_NOTE = "setAside"        # load_state(strict=True): the name a damaged file was set aside as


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


# ----------------------------------------------------------------- time ----

def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime(_ISO)


def parse_iso(text: str) -> datetime:
    return datetime.strptime(text, _ISO).replace(tzinfo=timezone.utc)


# ------------------------------------------------------------------- io ----

def write_json(path: Path, obj) -> None:
    """Atomic write: temp file in the same directory, then os.replace."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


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


def save_groomed(backlog_path, data: dict) -> None:
    ensure_dir(backlog_path)
    write_json(groomed_path(backlog_path), data)


def ensure_dir(backlog_path) -> Path:
    """Create D/factory and its .gitignore. Returns the directory."""
    directory = factory_dir(backlog_path)
    directory.mkdir(parents=True, exist_ok=True)
    ignore = gitignore_path(backlog_path)
    try:
        current = ignore.read_text(encoding="utf-8")
    except OSError:
        current = None
    if current != GITIGNORE:
        ignore.write_text(GITIGNORE, encoding="utf-8")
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
    return problems


def _validate_decisions(decisions) -> list[str]:
    if not isinstance(decisions, dict) or set(decisions) != set(DEFAULT_CONFIG["decisions"]):
        return ["config.decisions: must have exactly deadlineHours"]
    if not _whole(decisions["deadlineHours"], 1, 720):
        return ["config.decisions.deadlineHours: must be a whole number from 1 to 720"]
    return []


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
    questions; "on" for a name the config has no entry for."""
    stages = cfg.get("stages") if isinstance(cfg, dict) else None
    stages = stages if isinstance(stages, dict) else {}
    entry = stages.get("questions" if name == "screen" else name)
    return entry.get("mode", "on") if isinstance(entry, dict) else "on"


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
        if "mode" in keys and stage["mode"] not in MODES:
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
        if "exclude" in keys:
            ex = stage["exclude"]
            if not (isinstance(ex, list) and all(
                    isinstance(i, str) and core.ID_RE.fullmatch(i) for i in ex)
                    and len(set(ex)) == len(ex)):
                problems.append(f"{p}.exclude: must be a list of item ids with no duplicates")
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
        text = config_path(backlog_path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return copy.deepcopy(DEFAULT_CONFIG)
    except OSError as e:
        raise core.BacklogError(f"could not read the factory config: {e}")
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


def save_config(backlog_path, cfg: dict) -> dict:
    problems = validate_config(cfg)
    if problems:
        raise core.BacklogError("cannot save the factory config:\n  - " + "\n  - ".join(problems))
    ensure_dir(backlog_path)
    write_json(config_path(backlog_path), cfg)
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
    return state


def _set_aside(path: Path) -> str:
    """Rename a damaged state file to state.json.<UTC stamp>.bad, never over an
    earlier one. Returns the new name; raises BacklogError if it cannot."""
    stamp = now_utc().strftime("%Y%m%dT%H%M%SZ")
    target = path.with_name(f"{path.name}.{stamp}.bad")
    n = 1
    while target.exists():
        n += 1
        target = path.with_name(f"{path.name}.{stamp}-{n}.bad")
    try:
        os.replace(path, target)
    except OSError as e:
        raise core.BacklogError(f"could not set the damaged factory state aside: {e}")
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
        text = path.read_text(encoding="utf-8")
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
        if fcntl is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                held = False            # any other error propagates, after the close below
        yield held
    finally:
        if held and fcntl is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        os.close(fd)
