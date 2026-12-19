# skills/new-product-backlog/scripts/core.py
"""Core data model, persistence, validation, and mutations for the
new-product-backlog skill. Pure stdlib. This module is the ONLY writer of the
backlog JSON file; the CLI and the local server both go through it.

Python 3.9+ (zoneinfo).
"""
from __future__ import annotations

import json
import os
import re
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    import fcntl
except ImportError:           # not POSIX: no cross-process lock
    fcntl = None

ET = ZoneInfo("America/New_York")
SCHEMA_VERSION = 1            # what a new file is created with
FACTORY_SCHEMA_VERSION = 2    # required once any item carries a factory object
FRONT_HALF_SCHEMA_VERSION = 3  # required once a factory object carries a record key
DECISIONS_SCHEMA_VERSION = 4   # required once one carries a decision record or is at screen
SCHEMA_VERSIONS = (SCHEMA_VERSION, FACTORY_SCHEMA_VERSION, FRONT_HALF_SCHEMA_VERSION,
                   DECISIONS_SCHEMA_VERSION)
STATUSES = ("new", "pending", "shipped", "discarded")
PRIORITIES = ("critical", "high", "medium", "low")
DEFAULT_STATUS = "new"
DEFAULT_PRIORITY = "medium"
ID_RE = re.compile(r"^BL-(\d{3,})$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Order matters: item dicts are written with these keys in this order.
ITEM_KEYS = (
    "id", "name", "description", "status", "priority", "dependencies",
    "doNotBuildBefore", "artifacts", "notes", "createdAt", "updatedAt",
)

# Present only on items the backlog factory is working on. Written after the
# ITEM_KEYS, in this order.
OPTIONAL_ITEM_KEYS = ("factory",)
FACTORY_STAGES = ("groom", "triage", "questions", "screen", "decide", "build", "verify",
                  "review", "merge", "docs", "done", "parked")
FACTORY_REQUIRED = ("stage", "stageSince", "attempts")
# The front half's records. Any of them on a row makes the file version 3.
FRONT_HALF_RECORD_KEYS = ("selectedAt", "groom", "triage", "review", "sentBack", "concern")
# The decisions' records. Any of them, or the stage screen, makes it version 4.
DECISION_RECORD_KEYS = ("questions", "decisions", "assumptions", "confirmedAt", "tooVague")
FACTORY_RECORD_KEYS = FRONT_HALF_RECORD_KEYS + DECISION_RECORD_KEYS
FACTORY_OPTIONAL = ("lastError", "parkedFrom", "parkedReason") + FACTORY_RECORD_KEYS
GROOM_VERDICTS = ("stands", "revise", "done", "retire", "split", "merge")
ROUTES = ("hands-off", "operator-merges", "needs-decisions")
TASK_TYPES = ("docs", "test", "chore", "bugfix", "feature", "refactor", "performance", "ui")
COMPLEXITIES = ("simple", "moderate", "complex")
FACTORY_MAX_BYTES = 64 * 1024
CONCERN_MAX = 500
GROOM_SUMMARY_MAX = 600
GROOM_EVIDENCE_MAX = 12
EVIDENCE_KINDS = ("commit", "file", "item")
TRIAGE_SCORE_KEYS = ("selfContained", "narrow", "unambiguous", "checkable")
TRIAGE_QUESTIONS_MAX = 8
REVIEW_REASONS_MAX = 8
# Decisions: the questions run's entries, the decisions built from them, the
# assumptions recorded, and an answer's shape.
ENTRY_KINDS = ("open", "assumption", "answered")
SOURCE_KINDS = ("file", "commit", "item", "precedent")
OPTION_KEYS = ("a", "b", "c", "d")
ANSWER_BY = ("operator", "default", "precedent")
ANSWER_VIA = ("tab", "cli", "telegram")
RAISED_BY = ("factory", "operator")
SCREEN_VERDICTS = ("ask", "assume", "answered", "drop")
SCREEN_REASON_MAX = 200        # a screen verdict's reason, kept only in an event
ENTRIES_MAX = 12
DECISIONS_MAX = 12
ASSUMPTIONS_MAX = 12
ASK_MAX = 5                    # more ask verdicts than this: the item is too vague
QUESTION_MAX = 160
LABEL_MAX = 60
LEADS_TO_MAX = 160
CONTEXT_MAX = 400
ENTRY_ANSWER_MAX = 400
WRITTEN_ANSWER_MAX = 1000
NOTE_MAX = 500
ENTRY_ID_RE = re.compile(r"^E([1-9]|1[0-2])$")
DECISION_ID_RE = re.compile(r"^Q([1-9]|1[0-2])$")
PRECEDENT_ID_RE = re.compile(r"^D-\d{3,}$")


class BacklogError(Exception):
    """User-facing validation or integrity failure. The message is safe to
    show verbatim to the user or return over the API."""


def now_iso() -> str:
    """Current time in ISO-8601 with the America/New_York offset."""
    return datetime.now(ET).isoformat(timespec="seconds")


def init(path: Path) -> bool:
    """Create an empty backlog file if missing. Returns True if it created it."""
    path = Path(path)
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_raw(path, {"schemaVersion": SCHEMA_VERSION, "items": []})
    return True


def load(path: Path) -> dict:
    """Read and JSON-parse the backlog file. Raises BacklogError on bad JSON."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise BacklogError(f"backlog file not found: {path}")
    except json.JSONDecodeError as e:
        raise BacklogError(f"backlog file is not valid JSON: {e}")


def _write_raw(path: Path, data: dict) -> None:
    """Atomic write: temp file in the same dir, then os.replace."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def save(path: Path, data: dict) -> None:
    """Validate, then atomically write. Refuses to write invalid data."""
    problems = validate(data)
    if problems:
        raise BacklogError("cannot save invalid backlog:\n  - " + "\n  - ".join(problems))
    _write_raw(path, data)


@contextmanager
def write_lock(path):
    """Hold an exclusive cross-process lock for one load-modify-save of the
    backlog at `path`. The lock is on the backlog's directory itself, so no
    lock file appears in the project. Blocks until free. Not re-entrant: take
    it once, at the outermost level.

    The lock is an addition, never a new way to fail: where the directory is
    missing or the filesystem cannot lock it (some network mounts), the block
    runs unlocked, as it did before the lock existed. That fallback covers only
    taking the lock, never an exception from the caller's block. Nothing is
    created here: a mistyped path leaves no folders behind."""
    fd = None
    if fcntl is not None:
        try:
            fd = os.open(Path(path).resolve().parent, os.O_RDONLY)
        except OSError:
            fd = None
        if fd is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
            except OSError:
                os.close(fd)
                fd = None
    if fd is None:
        yield
        return
    try:
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def next_id(data: dict) -> str:
    """Return the next free BL-NNN id (max + 1), never reusing ids."""
    highest = 0
    for item in data.get("items", []):
        m = ID_RE.match(item.get("id", ""))
        if m:
            highest = max(highest, int(m.group(1)))
    return f"BL-{highest + 1:03d}"


def _is_valid_date(value: str) -> bool:
    if not DATE_RE.match(value):
        return False
    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


def _validate_item(item: object, index: int) -> list[str]:
    prefix = f"item[{index}]"
    if not isinstance(item, dict):
        return [f"{prefix}: must be an object"]
    problems: list[str] = []

    missing = [k for k in ITEM_KEYS if k not in item]
    if missing:
        problems.append(f"{prefix}: missing required field(s): {', '.join(missing)}")
    extra = [k for k in item if k not in ITEM_KEYS and k not in OPTIONAL_ITEM_KEYS]
    if extra:
        problems.append(f"{prefix}: unknown field(s): {', '.join(extra)}")

    def is_str(k):
        return isinstance(item.get(k), str)

    if "id" in item and not (is_str("id") and ID_RE.match(item["id"])):
        problems.append(f"{prefix}.id: must match BL-NNN (>=3 digits)")
    if "name" in item and not (is_str("name") and item["name"].strip() != ""):
        problems.append(f"{prefix}.name: must be a non-empty string")
    for k in ("description", "notes", "createdAt", "updatedAt"):
        if k in item and not is_str(k):
            problems.append(f"{prefix}.{k}: must be a string")
    if "status" in item and item.get("status") not in STATUSES:
        problems.append(f"{prefix}.status: must be one of {', '.join(STATUSES)}")
    if "priority" in item and item.get("priority") not in PRIORITIES:
        problems.append(f"{prefix}.priority: must be one of {', '.join(PRIORITIES)}")

    if "dependencies" in item:
        deps = item["dependencies"]
        if not isinstance(deps, list) or not all(
            isinstance(d, str) and ID_RE.match(d) for d in deps
        ):
            problems.append(f"{prefix}.dependencies: must be a list of BL-NNN ids")

    if "doNotBuildBefore" in item:
        dnbb = item["doNotBuildBefore"]
        if dnbb is not None and not (isinstance(dnbb, str) and _is_valid_date(dnbb)):
            problems.append(f"{prefix}.doNotBuildBefore: must be null or a YYYY-MM-DD date")

    if "artifacts" in item:
        arts = item["artifacts"]
        ok = isinstance(arts, list) and all(
            isinstance(a, dict)
            and set(a.keys()) == {"label", "url"}
            and isinstance(a.get("label"), str) and a["label"] != ""
            and isinstance(a.get("url"), str) and a["url"] != ""
            for a in arts
        )
        if not ok:
            problems.append(f"{prefix}.artifacts: must be a list of {{label, url}} non-empty strings")

    if "factory" in item:
        problems.extend(_validate_factory(item["factory"], prefix))

    return problems


def _validate_factory(factory: object, prefix: str) -> list[str]:
    p = f"{prefix}.factory"
    if not isinstance(factory, dict):
        return [f"{p}: must be an object"]
    problems: list[str] = []
    missing = [k for k in FACTORY_REQUIRED if k not in factory]
    if missing:
        problems.append(f"{p}: missing required field(s): {', '.join(missing)}")
    extra = [k for k in factory if k not in FACTORY_REQUIRED and k not in FACTORY_OPTIONAL]
    if extra:
        problems.append(f"{p}: unknown field(s): {', '.join(extra)}")
    if "stage" in factory and factory["stage"] not in FACTORY_STAGES:
        problems.append(f"{p}.stage: must be one of {', '.join(FACTORY_STAGES)}")
    if "stageSince" in factory and not (
            isinstance(factory["stageSince"], str) and factory["stageSince"]):
        problems.append(f"{p}.stageSince: must be a non-empty string")
    if "attempts" in factory:
        attempts = factory["attempts"]
        ok = isinstance(attempts, dict) and all(
            k in FACTORY_STAGES and isinstance(v, int) and not isinstance(v, bool) and v >= 0
            for k, v in attempts.items())
        if not ok:
            problems.append(f"{p}.attempts: must map stage names to whole counts")
    for k in ("lastError", "parkedReason"):
        if k in factory and not isinstance(factory[k], str):
            problems.append(f"{p}.{k}: must be a string")
    if "parkedFrom" in factory and factory["parkedFrom"] not in FACTORY_STAGES:
        problems.append(f"{p}.parkedFrom: must be one of {', '.join(FACTORY_STAGES)}")
    problems.extend(_validate_factory_records(factory, p))
    return problems


def _is_str(value) -> bool:
    return isinstance(value, str)


def _is_whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _is_str_list(value, most: int | None = None, least: int = 0) -> bool:
    return (isinstance(value, list) and all(isinstance(v, str) for v in value)
            and least <= len(value) and (most is None or len(value) <= most))


def _object_problems(value, p: str, required: tuple, optional: tuple) -> list[str]:
    """Shape of a record object: it is an object, has its required keys and no
    key outside required and optional."""
    if not isinstance(value, dict):
        return [f"{p}: must be an object"]
    problems = []
    missing = [k for k in required if k not in value]
    if missing:
        problems.append(f"{p}: missing required field(s): {', '.join(missing)}")
    extra = [k for k in value if k not in required and k not in optional]
    if extra:
        problems.append(f"{p}: unknown field(s): {', '.join(extra)}")
    return problems


def _validate_factory_records(factory: dict, p: str) -> list[str]:
    problems: list[str] = []
    if "selectedAt" in factory and not (_is_str(factory["selectedAt"]) and factory["selectedAt"]):
        problems.append(f"{p}.selectedAt: must be a non-empty string")
    if "sentBack" in factory and not _is_whole(factory["sentBack"]):
        problems.append(f"{p}.sentBack: must be a whole number, 0 or more")
    if "concern" in factory and not (
            _is_str(factory["concern"]) and len(factory["concern"]) <= CONCERN_MAX):
        problems.append(f"{p}.concern: must be a string of at most {CONCERN_MAX} characters")
    if "review" in factory:
        review = factory["review"]
        found = _object_problems(review, f"{p}.review", ("since", "reasons"), ())
        problems.extend(found)
        if not found:
            if not _is_str(review["since"]):
                problems.append(f"{p}.review.since: must be a string")
            if not _is_str_list(review["reasons"], REVIEW_REASONS_MAX, 1):
                problems.append(f"{p}.review.reasons: must be a list of "
                                f"1 to {REVIEW_REASONS_MAX} strings")
    if "groom" in factory:
        problems.extend(_validate_groom(factory["groom"], f"{p}.groom"))
    if "triage" in factory:
        problems.extend(_validate_triage(factory["triage"], f"{p}.triage"))
    if "confirmedAt" in factory and not (
            _is_str(factory["confirmedAt"]) and factory["confirmedAt"]):
        problems.append(f"{p}.confirmedAt: must be a non-empty string")
    if "tooVague" in factory and not _is_whole(factory["tooVague"]):
        problems.append(f"{p}.tooVague: must be a whole number, 0 or more")
    if "questions" in factory:
        problems.extend(_validate_questions(factory["questions"], f"{p}.questions"))
    if "decisions" in factory:
        problems.extend(_validate_decisions(factory["decisions"], f"{p}.decisions"))
    if "assumptions" in factory:
        problems.extend(_validate_assumptions(factory["assumptions"], f"{p}.assumptions"))
    if not problems:
        size = len(json.dumps(factory, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
        if size > FACTORY_MAX_BYTES:
            problems.append(f"{p}: is {size} bytes as JSON, at most {FACTORY_MAX_BYTES} allowed")
    return problems


def _validate_groom(groom: object, p: str) -> list[str]:
    problems = _object_problems(groom, p, ("at", "run", "verdict", "summary"),
                                ("evidence", "applied", "pending", "basis"))
    if problems or not isinstance(groom, dict):
        return problems
    for k in ("at", "run"):
        if not _is_str(groom[k]):
            problems.append(f"{p}.{k}: must be a string")
    if groom["verdict"] not in GROOM_VERDICTS:
        problems.append(f"{p}.verdict: must be one of {', '.join(GROOM_VERDICTS)}")
    if not (_is_str(groom["summary"]) and len(groom["summary"]) <= GROOM_SUMMARY_MAX):
        problems.append(f"{p}.summary: must be a string of at most {GROOM_SUMMARY_MAX} characters")
    if "evidence" in groom:
        ev = groom["evidence"]
        ok = (isinstance(ev, list) and len(ev) <= GROOM_EVIDENCE_MAX and all(
            isinstance(e, dict) and set(e) == {"kind", "ref", "note"}
            and e["kind"] in EVIDENCE_KINDS and _is_str(e["ref"]) and _is_str(e["note"])
            for e in ev))
        if not ok:
            problems.append(f"{p}.evidence: must be a list of at most {GROOM_EVIDENCE_MAX} "
                            "{kind, ref, note} objects, kind one of "
                            + ", ".join(EVIDENCE_KINDS))
    if "applied" in groom and not isinstance(groom["applied"], bool):
        problems.append(f"{p}.applied: must be true or false")
    if "pending" in groom and not isinstance(groom["pending"], dict):
        problems.append(f"{p}.pending: must be an object")
    if "basis" in groom:
        b = groom["basis"]
        ok = (isinstance(b, dict) and set(b) == {"item", "neighbours", "head", "paths"}
              and _is_str(b["item"]) and _is_str(b["neighbours"])
              and (b["head"] is None or _is_str(b["head"])) and _is_str_list(b["paths"]))
        if not ok:
            problems.append(f"{p}.basis: must be {{item, neighbours, head, paths}}: "
                            "two strings, a string or null, a list of strings")
    return problems


def _validate_triage(triage: object, p: str) -> list[str]:
    problems = _object_problems(
        triage, p, ("at", "run", "route"),
        ("door", "scores", "reasons", "taskType", "complexity", "evaluated",
         "couldNotCheck", "questions", "confirmedBy"))
    if problems or not isinstance(triage, dict):
        return problems
    for k in ("at", "run"):
        if not _is_str(triage[k]):
            problems.append(f"{p}.{k}: must be a string")
    if triage["route"] is not None and triage["route"] not in ROUTES:
        problems.append(f"{p}.route: must be null or one of {', '.join(ROUTES)}")
    if "door" in triage:
        d = triage["door"]
        if not (d is None or (isinstance(d, dict) and set(d) == {"name", "matched"}
                              and _is_str(d["name"]) and _is_str(d["matched"]))):
            problems.append(f"{p}.door: must be null or {{name, matched}} strings")
    if "scores" in triage:
        sc = triage["scores"]
        if not (isinstance(sc, dict) and set(sc) == set(TRIAGE_SCORE_KEYS)
                and all(isinstance(v, int) and not isinstance(v, bool) and v in (0, 1, 2)
                        for v in sc.values())):
            problems.append(f"{p}.scores: must have exactly {', '.join(TRIAGE_SCORE_KEYS)}, "
                            "each 0, 1 or 2")
    if "reasons" in triage:
        r = triage["reasons"]
        if not (isinstance(r, dict) and all(_is_str(k) and _is_str(v) for k, v in r.items())):
            problems.append(f"{p}.reasons: must be an object of strings")
    if "taskType" in triage and triage["taskType"] not in TASK_TYPES:
        problems.append(f"{p}.taskType: must be one of {', '.join(TASK_TYPES)}")
    if "complexity" in triage and triage["complexity"] not in COMPLEXITIES:
        problems.append(f"{p}.complexity: must be one of {', '.join(COMPLEXITIES)}")
    if "evaluated" in triage and not isinstance(triage["evaluated"], bool):
        problems.append(f"{p}.evaluated: must be true or false")
    if "couldNotCheck" in triage and not _is_str_list(triage["couldNotCheck"]):
        problems.append(f"{p}.couldNotCheck: must be a list of strings")
    if "questions" in triage and not _is_str_list(triage["questions"], TRIAGE_QUESTIONS_MAX):
        problems.append(f"{p}.questions: must be a list of at most "
                        f"{TRIAGE_QUESTIONS_MAX} strings")
    if "confirmedBy" in triage and not (
            triage["confirmedBy"] is None or _is_str(triage["confirmedBy"])):
        problems.append(f"{p}.confirmedBy: must be a string or null")
    return problems


def _is_text(value, most: int) -> bool:
    return isinstance(value, str) and len(value) <= most


def _text_problems(record: dict, p: str, limits: dict) -> list[str]:
    """A problem for each key of `limits` present in `record` whose value is
    not a string within its limit."""
    return [f"{p}.{k}: must be a string of at most {most} characters"
            for k, most in limits.items() if k in record and not _is_text(record[k], most)]


def _validate_source(source, p: str) -> list[str]:
    if not (isinstance(source, dict) and set(source) == {"kind", "ref"}
            and source["kind"] in SOURCE_KINDS and _is_str(source["ref"])):
        return [f"{p}: must be {{kind, ref}}, kind one of {', '.join(SOURCE_KINDS)} "
                "and ref a string"]
    return []


def _validate_options(record: dict, p: str) -> list[str]:
    """`options` (zero, or two to four {key, label, leadsTo} with unique keys
    from OPTION_KEYS) and `recommended` (null, or one of their keys)."""
    problems: list[str] = []
    options = record.get("options", [])
    keys: list = []
    if not (isinstance(options, list) and (len(options) == 0
                                           or 2 <= len(options) <= len(OPTION_KEYS))):
        problems.append(f"{p}.options: must be a list of no options or of 2 to "
                        f"{len(OPTION_KEYS)}")
    else:
        for n, option in enumerate(options):
            q = f"{p}.options[{n}]"
            if not (isinstance(option, dict) and set(option) == {"key", "label", "leadsTo"}):
                problems.append(f"{q}: must have exactly key, label and leadsTo")
                continue
            if option["key"] not in OPTION_KEYS:
                problems.append(f"{q}.key: must be one of {', '.join(OPTION_KEYS)}")
            elif option["key"] in keys:
                problems.append(f"{q}.key: {option['key']!r} is used twice")
            else:
                keys.append(option["key"])
            problems.extend(_text_problems(option, q, {"label": LABEL_MAX,
                                                       "leadsTo": LEADS_TO_MAX}))
    recommended = record.get("recommended")
    if recommended is not None and not (isinstance(recommended, str) and recommended in keys):
        problems.append(f"{p}.recommended: must be null or the key of one of its options")
    return problems


def _option_keys(record: dict) -> list:
    options = record.get("options")
    return [o.get("key") for o in options if isinstance(o, dict)] \
        if isinstance(options, list) else []


def _validate_questions(questions, p: str) -> list[str]:
    problems = _object_problems(
        questions, p, ("at", "run"),
        ("entries", "screenedAt", "screenRun", "asked", "assumed", "answered", "dropped",
         "tooMany"))
    if problems:
        return problems
    for k in ("at", "run", "screenedAt", "screenRun"):
        if k in questions and not _is_str(questions[k]):
            problems.append(f"{p}.{k}: must be a string")
    for k in ("asked", "assumed", "answered", "dropped"):
        if k in questions and not _is_whole(questions[k]):
            problems.append(f"{p}.{k}: must be a whole number, 0 or more")
    if "tooMany" in questions and not (
            _is_str_list(questions["tooMany"], ENTRIES_MAX)
            and all(len(q) <= QUESTION_MAX for q in questions["tooMany"])):
        problems.append(f"{p}.tooMany: must be a list of at most {ENTRIES_MAX} strings "
                        f"of at most {QUESTION_MAX} characters")
    if "entries" in questions:
        entries = questions["entries"]
        if not (isinstance(entries, list) and len(entries) <= ENTRIES_MAX):
            problems.append(f"{p}.entries: must be a list of at most {ENTRIES_MAX} entries")
        else:
            seen: set = set()
            for n, entry in enumerate(entries):
                q = f"{p}.entries[{n}]"
                found = _validate_entry(entry, q)
                problems.extend(found)
                if not found:
                    if entry["id"] in seen:
                        problems.append(f"{q}.id: {entry['id']} is used twice")
                    seen.add(entry["id"])
    return problems


def _validate_entry(entry, p: str) -> list[str]:
    problems = _object_problems(
        entry, p, ("id", "question", "kind"),
        ("why", "options", "recommended", "answer", "source", "irreversible"))
    if problems:
        return problems
    if not (_is_str(entry["id"]) and ENTRY_ID_RE.match(entry["id"])):
        problems.append(f"{p}.id: must be E1 to E{ENTRIES_MAX}")
    if entry["kind"] not in ENTRY_KINDS:
        problems.append(f"{p}.kind: must be one of {', '.join(ENTRY_KINDS)}")
    problems.extend(_text_problems(entry, p, {"question": QUESTION_MAX, "why": CONTEXT_MAX,
                                              "answer": ENTRY_ANSWER_MAX}))
    problems.extend(_validate_options(entry, p))
    if "source" in entry:
        problems.extend(_validate_source(entry["source"], f"{p}.source"))
    if "irreversible" in entry and not isinstance(entry["irreversible"], bool):
        problems.append(f"{p}.irreversible: must be true or false")
    return problems


def _validate_decisions(decisions, p: str) -> list[str]:
    if not (isinstance(decisions, list) and len(decisions) <= DECISIONS_MAX):
        return [f"{p}: must be a list of at most {DECISIONS_MAX} decisions"]
    problems: list[str] = []
    seen: set = set()
    for n, decision in enumerate(decisions):
        q = f"{p}[{n}]"
        found = _validate_decision(decision, q)
        problems.extend(found)
        if not found:
            if decision["id"] in seen:
                problems.append(f"{q}.id: {decision['id']} is used twice")
            seen.add(decision["id"])
    return problems


def _validate_decision(decision, p: str) -> list[str]:
    problems = _object_problems(
        decision, p, ("id", "question", "options", "reversible", "raisedAt", "raisedBy"),
        ("context", "recommended", "door", "deadline", "suggested", "answer"))
    if problems:
        return problems
    if not (_is_str(decision["id"]) and DECISION_ID_RE.match(decision["id"])):
        problems.append(f"{p}.id: must be Q1 to Q{DECISIONS_MAX}")
    problems.extend(_text_problems(decision, p, {"question": QUESTION_MAX,
                                                 "context": CONTEXT_MAX}))
    problems.extend(_validate_options(decision, p))
    if not isinstance(decision["reversible"], bool):
        problems.append(f"{p}.reversible: must be true or false")
    if not _is_str(decision["raisedAt"]):
        problems.append(f"{p}.raisedAt: must be a string")
    if decision["raisedBy"] not in RAISED_BY:
        problems.append(f"{p}.raisedBy: must be one of {', '.join(RAISED_BY)}")
    for k in ("door", "deadline"):
        if k in decision and not (decision[k] is None or _is_str(decision[k])):
            problems.append(f"{p}.{k}: must be a string or null")
    keys = _option_keys(decision)
    if "suggested" in decision:
        s = decision["suggested"]
        if not (isinstance(s, dict) and set(s) == {"precedent", "option", "fits"}
                and _is_str(s["precedent"]) and PRECEDENT_ID_RE.match(s["precedent"])
                and isinstance(s["option"], str) and s["option"] in keys
                and isinstance(s["fits"], bool)):
            problems.append(f"{p}.suggested: must be {{precedent, option, fits}}: a precedent "
                            "id D-NNN, the key of one of its options, true or false")
    if "answer" in decision:
        problems.extend(_validate_answer(decision["answer"], f"{p}.answer", keys))
    return problems


def _validate_answer(answer, p: str, keys: list) -> list[str]:
    problems = _object_problems(answer, p, ("by", "at"),
                                ("option", "text", "via", "precedent", "note", "matched"))
    if problems:
        return problems
    if answer["by"] not in ANSWER_BY:
        problems.append(f"{p}.by: must be one of {', '.join(ANSWER_BY)}")
    if not _is_str(answer["at"]):
        problems.append(f"{p}.at: must be a string")
    if ("option" in answer) == ("text" in answer):
        problems.append(f"{p}: must have exactly one of option and text")
    elif "option" in answer:
        if not (isinstance(answer["option"], str) and answer["option"] in keys):
            problems.append(f"{p}.option: must be the key of one of the decision's options")
    problems.extend(_text_problems(answer, p, {"text": WRITTEN_ANSWER_MAX, "note": NOTE_MAX}))
    if answer["by"] == "operator":
        if answer.get("via") not in ANSWER_VIA:
            problems.append(f"{p}.via: must be one of {', '.join(ANSWER_VIA)} "
                            "when the operator answered")
    elif "via" in answer:
        problems.append(f"{p}.via: is only for an answer by the operator")
    if "precedent" in answer and not (
            _is_str(answer["precedent"]) and PRECEDENT_ID_RE.match(answer["precedent"])):
        problems.append(f"{p}.precedent: must be a precedent id D-NNN")
    if "matched" in answer and not isinstance(answer["matched"], bool):
        problems.append(f"{p}.matched: must be true or false")
    return problems


def _validate_assumptions(assumptions, p: str) -> list[str]:
    if not (isinstance(assumptions, list) and len(assumptions) <= ASSUMPTIONS_MAX):
        return [f"{p}: must be a list of at most {ASSUMPTIONS_MAX} assumptions"]
    problems: list[str] = []
    for n, assumption in enumerate(assumptions):
        q = f"{p}[{n}]"
        if not (isinstance(assumption, dict)
                and set(assumption) == {"question", "answer", "source"}):
            problems.append(f"{q}: must have exactly question, answer and source")
            continue
        problems.extend(_text_problems(assumption, q, {"question": QUESTION_MAX,
                                                       "answer": ENTRY_ANSWER_MAX}))
        if assumption["source"] is not None:
            problems.extend(_validate_source(assumption["source"], f"{q}.source"))
    return problems


def _needs_version_4(factory) -> bool:
    """A factory object that only schema version 4 can hold: one that carries
    a decision record, or is at the stage screen."""
    return isinstance(factory, dict) and (
        factory.get("stage") == "screen" or any(k in factory for k in DECISION_RECORD_KEYS))


def validate(data: object) -> list[str]:
    """Return a list of human-readable problems. Empty list == valid.

    Covers structural shape, enums, id/date patterns, AND referential
    integrity (unique ids, deps exist, no self-deps, no cycles — added in
    Task 4)."""
    problems: list[str] = []
    if not isinstance(data, dict):
        return ["top level: must be an object"]
    version = data.get("schemaVersion")
    if version not in SCHEMA_VERSIONS:
        problems.append("schemaVersion: must be 1, 2, 3 or 4")
    items = data.get("items")
    if not isinstance(items, list):
        return problems + ["items: must be an array"]
    for i, item in enumerate(items):
        problems.extend(_validate_item(item, i))
    if version == SCHEMA_VERSION and any(
            isinstance(it, dict) and "factory" in it for it in items):
        problems.append("schemaVersion: must be 2 when an item has a factory object")
    if version in (SCHEMA_VERSION, FACTORY_SCHEMA_VERSION) and any(
            isinstance(it, dict) and isinstance(it.get("factory"), dict)
            and any(k in it["factory"] for k in FRONT_HALF_RECORD_KEYS) for it in items):
        problems.append("schemaVersion: must be 3 when a factory object has "
                        "selectedAt, groom, triage, review, sentBack or concern")
    if version in (SCHEMA_VERSION, FACTORY_SCHEMA_VERSION, FRONT_HALF_SCHEMA_VERSION) and any(
            isinstance(it, dict) and _needs_version_4(it.get("factory")) for it in items):
        problems.append("schemaVersion: must be 4 when a factory object has questions, "
                        "decisions, assumptions, confirmedAt or tooVague, or is at screen")
    problems.extend(_validate_integrity(items))
    return problems


def _validate_integrity(items: list) -> list[str]:
    problems: list[str] = []
    ids = [it.get("id") for it in items if isinstance(it, dict)]
    valid_ids = [i for i in ids if isinstance(i, str) and ID_RE.match(i)]

    seen: set[str] = set()
    for i in valid_ids:
        if i in seen:
            problems.append(f"duplicate id: {i}")
        seen.add(i)

    id_set = set(valid_ids)
    graph: dict[str, list[str]] = {}
    for it in items:
        if not isinstance(it, dict):
            continue
        iid = it.get("id")
        deps = it.get("dependencies")
        if not (isinstance(iid, str) and ID_RE.match(iid)) or not isinstance(deps, list):
            continue
        clean: list[str] = []
        for d in deps:
            if not (isinstance(d, str) and ID_RE.match(d)):
                continue  # shape error already reported by _validate_item
            if d == iid:
                problems.append(f"{iid} cannot depend on itself")
            elif d not in id_set:
                problems.append(f"{iid} depends on {d}, which does not exist")
            else:
                clean.append(d)
        graph[iid] = clean

    # Cycle detection via DFS coloring.
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {n: WHITE for n in graph}
    cyclic: set[str] = set()

    def visit(node: str, stack: list[str]) -> None:
        color[node] = GRAY
        stack.append(node)
        for nxt in graph.get(node, []):
            if color.get(nxt) == GRAY:
                # Found a back-edge; mark the members of the cycle.
                if nxt in stack:
                    cyclic.update(stack[stack.index(nxt):])
            elif color.get(nxt) == WHITE:
                visit(nxt, stack)
        stack.pop()
        color[node] = BLACK

    for n in graph:
        if color[n] == WHITE:
            visit(n, [])
    if cyclic:
        problems.append(f"dependency cycle involving: {', '.join(sorted(cyclic))}")

    return problems


def _find_index(data: dict, item_id: str) -> int:
    for i, item in enumerate(data.get("items", [])):
        if item.get("id") == item_id:
            return i
    raise BacklogError(f"no item with id {item_id}")


def _ordered(item: dict) -> dict:
    """Return the item with keys in canonical order: ITEM_KEYS, then any
    optional keys it has."""
    out = {k: item[k] for k in ITEM_KEYS}
    for k in OPTIONAL_ITEM_KEYS:
        if k in item:
            out[k] = item[k]
    return out


def add_item(
    data: dict,
    *,
    name: str,
    description: str = "",
    status: str = DEFAULT_STATUS,
    priority: str = DEFAULT_PRIORITY,
    dependencies: list | None = None,
    do_not_build_before: str | None = None,
    notes: str = "",
    artifacts: list | None = None,
    _now: str | None = None,
) -> dict:
    """Build, validate, and append a new item. Raises BacklogError (leaving
    `data` untouched) if the result would be invalid. Returns the new item."""
    stamp = _now or now_iso()
    item = {
        "id": next_id(data),
        "name": name,
        "description": description,
        "status": status,
        "priority": priority,
        "dependencies": list(dependencies or []),
        "doNotBuildBefore": do_not_build_before,
        "artifacts": list(artifacts or []),
        "notes": notes,
        "createdAt": stamp,
        "updatedAt": stamp,
    }
    candidate = {"schemaVersion": data.get("schemaVersion", SCHEMA_VERSION),
                 "items": list(data.get("items", [])) + [item]}
    problems = validate(candidate)
    if problems:
        raise BacklogError("cannot add item:\n  - " + "\n  - ".join(problems))
    data["items"].append(_ordered(item))
    return data["items"][-1]


_EDITABLE = {
    "name": "name", "description": "description", "status": "status",
    "priority": "priority", "dependencies": "dependencies",
    "do_not_build_before": "doNotBuildBefore", "notes": "notes",
    "artifacts": "artifacts",
}
_UNSET = object()


def edit_item(
    data: dict,
    item_id: str,
    *,
    name=_UNSET, description=_UNSET, status=_UNSET, priority=_UNSET,
    dependencies=_UNSET, do_not_build_before=_UNSET, notes=_UNSET, artifacts=_UNSET,
    _updated_at: str | None = None,
) -> dict:
    """Apply only the passed fields to an existing item, bump updatedAt,
    validate the whole file, and commit the change in memory. Raises on unknown
    id or if the edit would make the file invalid (item left unchanged)."""
    idx = _find_index(data, item_id)
    current = dict(data["items"][idx])
    changes = {
        "name": name, "description": description, "status": status,
        "priority": priority, "dependencies": dependencies,
        "do_not_build_before": do_not_build_before, "notes": notes,
        "artifacts": artifacts,
    }
    for kwarg, value in changes.items():
        if value is not _UNSET:
            current[_EDITABLE[kwarg]] = value
    current["updatedAt"] = _updated_at or now_iso()

    candidate_items = list(data["items"])
    candidate_items[idx] = current
    problems = validate({"schemaVersion": data.get("schemaVersion", SCHEMA_VERSION), "items": candidate_items})
    if problems:
        raise BacklogError("cannot edit item:\n  - " + "\n  - ".join(problems))
    data["items"][idx] = _ordered(current)
    return data["items"][idx]


def discard_item(data: dict, item_id: str, notes: str | None = None, _now: str | None = None) -> dict:
    kwargs = {"status": "discarded", "_updated_at": _now}
    if notes is not None:
        kwargs["notes"] = notes
    return edit_item(data, item_id, **kwargs)


def set_factory(data: dict, item_id: str, factory: dict | None,
                _updated_at: str | None = None) -> dict:
    """Set an item's factory object, or remove it with None. Setting one makes
    the file schema version 2, 3 if the object carries a front-half record key,
    or 4 if it carries a decision record key or is at the stage screen. A
    version is never lowered. Raises (leaving `data` untouched) if the result
    would be invalid. Returns the item."""
    idx = _find_index(data, item_id)
    current = dict(data["items"][idx])
    version = data.get("schemaVersion", SCHEMA_VERSION)
    if factory is None:
        current.pop("factory", None)
    else:
        current["factory"] = factory
        if _needs_version_4(factory):
            wanted = DECISIONS_SCHEMA_VERSION
        elif isinstance(factory, dict) and any(k in factory for k in FACTORY_RECORD_KEYS):
            wanted = FRONT_HALF_SCHEMA_VERSION
        else:
            wanted = FACTORY_SCHEMA_VERSION
        if not isinstance(version, int) or version < wanted:
            version = wanted
    current["updatedAt"] = _updated_at or now_iso()

    candidate_items = list(data["items"])
    candidate_items[idx] = current
    problems = validate({"schemaVersion": version, "items": candidate_items})
    if problems:
        raise BacklogError("cannot set factory state:\n  - " + "\n  - ".join(problems))
    data["schemaVersion"] = version
    data["items"][idx] = _ordered(current)
    return data["items"][idx]


def remove_item(data: dict, item_id: str, force: bool = False) -> None:
    """Hard-delete an item. Refuses if other items depend on it unless force."""
    idx = _find_index(data, item_id)
    dependents = [
        it["id"] for it in data["items"]
        if it["id"] != item_id and item_id in it.get("dependencies", [])
    ]
    if dependents and not force:
        raise BacklogError(
            f"cannot remove {item_id}: depended on by {', '.join(dependents)} "
            f"(use force to override)"
        )
    if force:
        # Strip the id from every other item's dependencies so the result
        # stays savable (no dangling references).
        for it in data["items"]:
            deps = it.get("dependencies")
            if isinstance(deps, list) and item_id in deps:
                it["dependencies"] = [d for d in deps if d != item_id]
    del data["items"][idx]


def get_item(data: dict, item_id: str) -> dict:
    return data["items"][_find_index(data, item_id)]


def list_items(data: dict, status: str | None = None, priority: str | None = None) -> list:
    out = data.get("items", [])
    if status is not None:
        out = [i for i in out if i.get("status") == status]
    if priority is not None:
        out = [i for i in out if i.get("priority") == priority]
    return list(out)


def find_items(
    data: dict,
    *,
    name_contains: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    artifact_url: str | None = None,
    depends_on: str | None = None,
) -> list:
    """Return items matching ALL provided filters (AND). Omitted filters (None)
    are ignored. name_contains: case-insensitive substring of name.
    status/priority: exact match. artifact_url: case-insensitive substring of
    any artifact's url. depends_on: the given id is in the item's
    dependencies."""
    out = data.get("items", [])
    if name_contains is not None:
        needle = name_contains.lower()
        out = [i for i in out if needle in i.get("name", "").lower()]
    if status is not None:
        out = [i for i in out if i.get("status") == status]
    if priority is not None:
        out = [i for i in out if i.get("priority") == priority]
    if artifact_url is not None:
        needle = artifact_url.lower()
        out = [
            i for i in out
            if any(needle in a.get("url", "").lower() for a in i.get("artifacts", []))
        ]
    if depends_on is not None:
        out = [i for i in out if depends_on in i.get("dependencies", [])]
    return list(out)
