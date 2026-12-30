# skills/new-product-backlog/scripts/core.py
"""Core data model, persistence, validation, and mutations for the
new-product-backlog skill. Pure stdlib. This module is the ONLY writer of the
backlog JSON file; the CLI and the local server both go through it.

Python 3.9+ (zoneinfo).
"""
from __future__ import annotations

import json
import math
import os
import re
import unicodedata
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import compat                 # first: it finds the time zones where there are none

try:
    import fcntl
except ImportError:           # not POSIX: no cross-process lock
    fcntl = None

ET = ZoneInfo("America/New_York")
SCHEMA_VERSION = 1            # what a new file is created with
FACTORY_SCHEMA_VERSION = 2    # required once any item carries a factory object
FRONT_HALF_SCHEMA_VERSION = 3  # required once a factory object carries a record key
DECISIONS_SCHEMA_VERSION = 4   # required once one carries a decision record or is at screen
EXECUTION_SCHEMA_VERSION = 5   # required once one carries an execution record
METHOD_SCHEMA_VERSION = 6      # required once a build record carries a method key, a
                               # reviewed record `unfinished` or a rework record `conflicts`
CHECKS_FAILED_SCHEMA_VERSION = 7   # required once a pull request record's why holds
                                   # checks-failed, a reason 0.18.0 and older do not know
INSTRUCTIONS_SCHEMA_VERSION = 8    # required once a build record carries `instructions` or
                                   # a reviewed record `notPlain`, keys 0.18.1 does not know
ASK_SCHEMA_VERSION = 9         # required once a reviewed record carries `ask`, a key 0.19.0
                               # does not know
PLAIN_SCHEMA_VERSION = 10      # required once a question, a decision or an assumption carries
                               # `detail`, `says` or `notice`, or a groom record `ask`, keys
                               # 0.20.0 does not know
WIREFRAME_SCHEMA_VERSION = 11  # required once an item is at the stage wireframe, or a row holds
                               # a drawing, triage's `screens` or what a review said of either,
                               # keys 0.21.0 does not know
MOCK_SCHEMA_VERSION = 12       # required once a drawing carries `mock`, a key 0.22.0 does not know
NOTICED_SCHEMA_VERSION = 13    # required once an item carries `origin` or a factory object
                               # `noticed`, keys 0.24.0 does not know
STEPS_SCHEMA_VERSION = 14      # required once an item carries `yourSteps`, a key 0.25.0 does
                               # not know
AUTONOMY_SCHEMA_VERSION = 15   # required once a reviewed record carries `risk` or `carried`, a
                               # triage record `chosen`, a pull request's why `risk`, a decision
                               # an answer by the factory, or a factory object `retried`: 0.27.1
                               # knows none of them
MANUAL_SCHEMA_VERSION = 16     # required once an item carries `manualOnly`, a key 0.28.0 does
                               # not know
SCHEMA_VERSIONS = (SCHEMA_VERSION, FACTORY_SCHEMA_VERSION, FRONT_HALF_SCHEMA_VERSION,
                   DECISIONS_SCHEMA_VERSION, EXECUTION_SCHEMA_VERSION, METHOD_SCHEMA_VERSION,
                   CHECKS_FAILED_SCHEMA_VERSION, INSTRUCTIONS_SCHEMA_VERSION,
                   ASK_SCHEMA_VERSION, PLAIN_SCHEMA_VERSION,
                   WIREFRAME_SCHEMA_VERSION, MOCK_SCHEMA_VERSION, NOTICED_SCHEMA_VERSION,
                   STEPS_SCHEMA_VERSION, AUTONOMY_SCHEMA_VERSION, MANUAL_SCHEMA_VERSION)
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

# Written after the ITEM_KEYS, in this order. `manualOnly` (only ever true) is
# on an item that a person builds: the factory never takes it. `origin` is on an item that the
# factory proposed itself, from something a build or a review noticed, and
# stays for good; `yourSteps` is what only the operator can do for the item
# (factory_steps); `factory` only while the backlog factory works on the item.
OPTIONAL_ITEM_KEYS = ("manualOnly", "origin", "yourSteps", "factory")
FACTORY_STAGES = ("groom", "triage", "questions", "screen", "decide", "wireframe",
                  "build", "verify",
                  "review", "merge", "docs", "done", "parked")
FACTORY_REQUIRED = ("stage", "stageSince", "attempts")
# The front half's records. Any of them on a row makes the file version 3.
FRONT_HALF_RECORD_KEYS = ("selectedAt", "groom", "triage", "review", "sentBack", "concern")
# The decisions' records. Any of them, or the stage screen, makes it version 4.
DECISION_RECORD_KEYS = ("questions", "decisions", "assumptions", "confirmedAt", "tooVague")
# The execution stages' records. Any of them makes it version 5. `review` is
# the operator's card, so the review stage's record is `reviewed`.
EXECUTION_RECORD_KEYS = ("build", "verify", "reviewed", "pr", "rework")
# The drawing the operator approves before a build (0.22.0). A tuple of its
# own: the two above decide versions 4 and 5, and this one needs 11.
DRAWING_RECORD_KEYS = ("wireframe",)
# What a build or a review came across and did not fix (0.25.0). Its own
# tuple for the same reason: it needs version 13.
NOTICED_RECORD_KEYS = ("noticed",)
# That the factory, settling its own questions, sent this item back for its one
# further try (0.28.0, factory_settle). Its own tuple again: it needs version 15.
SETTLE_RECORD_KEYS = ("retried",)
FACTORY_RECORD_KEYS = (FRONT_HALF_RECORD_KEYS + DECISION_RECORD_KEYS + EXECUTION_RECORD_KEYS
                       + DRAWING_RECORD_KEYS + NOTICED_RECORD_KEYS + SETTLE_RECORD_KEYS)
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
# `factory`: the recommended answer, taken at once where the project lets the
# factory settle its questions (0.28.0, decisions.settledBy).
ANSWER_BY = ("operator", "default", "precedent", "factory")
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
# Execution: the build, verify, review, pull-request and rework records.
BUILD_OUTCOMES = ("built", "blocked")
REVIEW_VERDICTS = ("pass", "changes", "escalate")
SEVERITIES = ("blocker", "should", "note")
ACCEPTANCE = ("met", "not-met", "unclear")
PR_STATES = ("local", "open", "merged", "closed")
PR_WHO = ("operator", "factory")
# The gates first (factory_merge.GATES: what the row alone says), then what
# the push found, then what GitHub showed, then who took it over or said no.
# checks-failed (0.18.1) makes the file version 7 (_needs_version_7).
# noticed (0.25.0) is on an item the factory proposed itself, whose `origin`
# already makes the file version 13.
# risk (0.28.0): the change is rated above the level the project merges up to.
PR_REASONS = ("mode", "noticed", "route", "risk", "class", "door", "tests-changed",
              "escalated", "tried-to-push", "size", "verify", "review", "tip-moved",
              "branch-exists", "repo-changed", "base-moved", "checks-failed",
              "checks-missing", "checks-unknown", "checks-timeout", "taken-over", "refused")
REWORK_FROM = ("verify", "review", "merge", "operator")
CHECK_STATES = ("none", "pending", "passed", "failed", "unknown")   # pr.seen.checks
VERIFY_SANDBOX = ("on", "off")
BASE_TESTS = ("pass", "fail")
COMMIT_RE = re.compile(r"[0-9a-f]{40}")     # used with fullmatch
SUMMARY_MAX = 2000             # build.summary
CHOICES_MAX = 20               # build.choices; a choice's question is QUESTION_MAX
CHOICE_MAX = 300
WHY_MAX = 300
FOLLOW_UPS_MAX = 10
FOLLOW_UP_MAX = 300
BLOCKED_QUESTION_MAX = 300
BLOCKED_TRIED_MAX = 600
BRANCH_MAX = 120
CLASSES_MAX = 20
CLASS_NAME_MAX = 40
CHECKS_MAX = 20                # build.checks
COMMAND_MAX = 300              # a build check's command
TESTS_CHANGED_MAX = 50
PATH_MAX = 300                 # a path in testsChanged, a finding's file
COMMANDS_MAX = 40              # verify.commands
OUTPUT_MAX = 2000              # a command's kept output; may hold line breaks
FINDINGS_MAX = 20
FINDING_TEXT_MAX = 500
REVIEWED_REASON_MAX = 1000
CRITERIA_MAX = 20              # reviewed.acceptance
CRITERION_MAX = 300
WHERE_MAX = 300
URL_MAX = 300
REPO_MAX = 200                 # pr.repo: the owner/name the pull request was opened in
# pr.repo's shape: an owner and a name in the letters, digits, ".", "-" and
# "_" GitHub allows, neither of them dots alone (factory_merge.pr_fact reads
# an address's two the same way). Why: the row can arrive with a pull, and
# the repository is printed in the merge step's line and in doctor.
REPO_PATTERN = re.compile(r"([A-Za-z0-9._-]+)/([A-Za-z0-9._-]+)", re.ASCII)
FAILED_CHECKS_MAX = 10         # pr.seen.failed
CHECK_NAME_MAX = 100
REWORK_MAX = 10                # rework.count
CONFLICTS_MAX = 5              # rework.conflicts: returns for a conflicting pull request,
                               # counted apart from rework.count (0.18.0)
EVIDENCE_MAX = 4000            # rework.evidence; may hold line breaks
SEND_BACK_NOTE_MAX = 1000      # the operator's note when sending a pull request back
REVIEW_DIFF_MAX = 200_000      # characters of diff given to the review run
WITHHELD_MAX = 10              # reviewed.withheld: what the review run was not shown
WITHHELD_TEXT_MAX = 200
# The build method (0.18.0). A build's method, its four roles, the checklist
# a build answers (the execution skill's Step 1.5; `profile` is one entry of
# the project profile's impact_surfaces), and the notes for instruction files.
BUILD_METHODS = ("direct", "full")
BUILD_ROLES = ("explorer", "architect", "implementer", "reviewer")
SURFACE_KINDS = ("config", "operator-surface", "data", "callers", "scheduled",
                 "observability", "tests", "docs", "profile")
SURFACE_FIXED_KINDS = SURFACE_KINDS[:-1]   # a full build answers each of these
SURFACE_STATUSES = ("changed", "not-impacted", "already-covered", "left-out")
SURFACES_MAX = 30
SURFACE_NAME_MAX = 80
SURFACE_PATHS_MAX = 5          # paths of one surface, in the result and in build.json
SURFACE_WHY_MAX = 300          # in the result and in build.json
SURFACE_WHY_ROW_MAX = 200      # on the row
DOC_NOTES_MAX = 3
DOC_NOTE_MAX = 400
AGENTS_MAX = 500               # sub-agents of one role counted on the row
UNFINISHED_MAX = 10            # reviewed.unfinished
UNFINISHED_TEXT_MAX = 300
METHOD_BUILD_KEYS = ("method", "agents", "reviewedLast", "surfaces", "docNotes", "replayed")
# A build that may edit the project's instruction files (0.19.0, with
# stages.build.instructions "edit"). build.instructions lists the files it
# changed, with the lines added and deleted in each; reviewed.notPlain the
# added lines the review did not find plain. Neither is in METHOD_BUILD_KEYS:
# they need schema version 8, not 6.
INSTRUCTION_FILES_MAX = 10     # build.instructions, and the files one build may edit
INSTRUCTION_CHARS_MAX = 4000   # the added lines of those files a review is shown apart
NOT_PLAIN_MAX = 10             # reviewed.notPlain
NOT_PLAIN_TEXT_MAX = 200       # the line itself, as the review quotes it
NOT_PLAIN_WHY_MAX = 300
# How dangerous a finished change is, as its review rates it (0.28.0):
# reviewed.risk, {level, why, cleared?}. `cleared` is only ever true: what the
# item was flagged for does not apply to the finished change.
RISK_LEVELS = ("low", "medium", "high")
RISK_WHY_MAX = 300
# What a review writes for the person who merges its pull request (0.20.0):
# reviewed.ask, {changed, points, after}, each optional and at least one
# there. factory_asks owns the words and keeps only what fits these limits;
# nothing is cut to fit.
ASK_CHANGED_MAX = 400          # ask.changed: what the change does
ASK_TITLE_MAX = 140            # a point's title
ASK_TEXT_MAX = 300             # a point's text
ASK_AFTER_MAX = 200            # one line of ask.after: what is left to do after merging
ASK_POINTS_MAX = 10
ASK_OWN_MAX = 3                # points about `own`: what no concern covers
ASK_AFTERS_MAX = 3
ASK_LEVELS = ("look", "know")
ASK_OWN = "own"
# What a point may be about: the concerns the review is told of, its own
# six outcomes, and `own` (factory_asks.GIVEN and OUTCOMES; a test ties them).
ASK_ABOUT = ("door", "tests-changed", "size", "tried-to-push", "withheld", "instructions",
             "unreviewed-end", "replayed", "escalated", "not-plain", "unfinished", "undrawn",
             "off-drawing", "screen-changed", ASK_OWN)
# What the questions run and the groom write for the operator (0.21.0).
# `detail` is the exact technical meaning of a question, kept apart from its
# everyday words; `says` and `notice` are what an assumption says and who
# would notice it. factory_asks keeps only what fits these limits; nothing is
# cut to fit.
DETAIL_MAX = 400               # detail, on an entry, a decision or an assumption
SAYS_MAX = 160                 # says, on an entry or an assumption
NOTICES = ("user", "engineering")
GROOM_PROPOSES_MAX = 160       # groom.ask.proposes: what the groom suggests
GROOM_WHY_MAX = 300            # groom.ask.why
# A drawing (0.22.0): what a wireframe run returns and factory.wireframe
# keeps. The words as the user of the product reads them, never the look.
SCREEN_CHANGES = ("none", "small", "new")   # what a change does to screens; a row keeps no "none"
DRAWING_REQUIRED = ("headline", "changes", "screens", "why")
DRAWING_KEYS = DRAWING_REQUIRED + ("considered",)
SCREEN_STATES = ("new", "changed")
AREA_PLACES = ("top", "left", "main", "right", "bottom", "over")
PART_KINDS = ("heading", "text", "field", "choice", "button", "link", "list", "table", "image")
DRAWING_VIA = ("tab", "cli")
WIREFRAME_MAX_BYTES = 12 * 1024     # the five keys as compact JSON: later records need room
DRAWING_HEADLINE_MAX = 80
DRAWING_CHANGES_MAX = 200
DRAWING_WHY_MAX = 300
DRAWING_CONSIDERED_MAX = 300
DRAWING_SCREENS_MAX = 6
SCREEN_NAME_MAX = 60
SCREEN_REACH_MAX = 160
AREAS_MAX = 6
SCREEN_CASES_MAX = 6           # a screen's `states`: empty, loading, failing
CASE_WHEN_MAX = 60
CASE_SHOWS_MAX = 160
PARTS_MAX = 24
PART_LABEL_MAX = 80
PART_DOES_MAX = 160
DRAWING_NOTES_MAX = 10         # wireframe.asked, the newest
DRAWING_NOTE_MAX = 500
DRAWING_LATER_MAX = 5          # wireframe.later, the newest, each at most SEND_BACK_NOTE_MAX
OFF_DRAWING_MAX = 12           # reviewed.offDrawing
OFF_DRAWING_TEXT_MAX = 160     # its `what` and its `why`
DRAWING_REVIEWED_KEYS = ("screens", "offDrawing", "undrawn")
DRAWING_AT_MAX = 40            # wireframe.approved.at and wireframe.mock.at
MOCK_STATES = ("asked", "made", "failed")   # wireframe.mock.state
MOCK_RUN_MAX = 80              # wireframe.mock.run, there exactly when it was made


# noticed: a list of what a build or a review came across. An entry with `item`
# became that backlog item; one with `skipped` was passed over, with the reason.
NOTICED_KINDS = ("defect", "gap")
NOTICED_FROM = ("build", "review")
NOTICED_SKIPPED = ("repeat", "per-item", "open-limit", "refused")
NOTICED_RUN_MAX = 3            # entries kept from one run
NOTICED_MAX = 6                # entries on one row
NOTICED_NAME_MAX = 120
NOTICED_PROBLEM_MAX = 400
NOTICED_SEEN_MAX = 300
NOTICED_WHY_NOT_MAX = 300
NOTICED_WHERE_MAX = 3
NOTICED_REQUIRED = ("kind", "name", "problem", "where", "seen", "whyNot", "from", "run")
# origin: who proposed an item, from which item, and a hash of its text then.
ORIGIN_BY = ("factory",)
ORIGIN_KEYS = ("by", "item", "from", "at", "text")
ORIGIN_TEXT_MAX = 64
ORIGIN_AT_MAX = 40
# yourSteps: what only the operator can do. `before` the build, `after`
# merging, or `all`: the whole item is theirs. A step is closed, never deleted.
STEP_WHEN = ("before", "after", "all")
STEP_BY = ("operator", "groom", "review", "build")
STEP_HOW = ("done", "not-needed")
STEP_REQUIRED = ("id", "when", "text", "by", "at")
STEPS_MAX = 10
STEP_TEXT_MAX = 200
STEP_WHY_MAX = 200
STEP_AT_MAX = 40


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
        return json.loads(compat.read_text(path))
    except FileNotFoundError:
        raise BacklogError(f"backlog file not found: {path}")
    except json.JSONDecodeError as e:
        raise BacklogError(f"backlog file is not valid JSON: {e}")


def _write_raw(path: Path, data: dict) -> None:
    """Atomic write: temp file in the same dir, then os.replace."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    compat.write_text(tmp, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    compat.replace(tmp, path)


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
    created here: a mistyped path leaves no folders behind.

    Windows cannot lock a folder, so a file outside the project stands for it
    there (compat.folder_lock), with the same promises."""
    if compat.WINDOWS:
        with compat.folder_lock(Path(path).resolve().parent):
            yield
        return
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

    if "manualOnly" in item and item["manualOnly"] is not True:
        problems.append(f"{prefix}.manualOnly: must be true, or left out")
    if "origin" in item:
        problems.extend(_validate_origin(item["origin"], f"{prefix}.origin"))
    if "yourSteps" in item:
        problems.extend(_validate_steps(item["yourSteps"], f"{prefix}.yourSteps"))
    if "factory" in item:
        problems.extend(_validate_factory(item["factory"], prefix))

    return problems


def _validate_origin(origin: object, p: str) -> list[str]:
    problems = _object_problems(origin, p, ORIGIN_KEYS, ())
    if problems:
        return problems
    if origin["by"] not in ORIGIN_BY:
        problems.append(f"{p}.by: must be {' or '.join(ORIGIN_BY)}")
    if not (_is_str(origin["item"]) and ID_RE.match(origin["item"])):
        problems.append(f"{p}.item: must match BL-NNN (>=3 digits)")
    if origin["from"] not in NOTICED_FROM:
        problems.append(f"{p}.from: must be one of {', '.join(NOTICED_FROM)}")
    problems.extend(_filled(origin, p, {"at": ORIGIN_AT_MAX, "text": ORIGIN_TEXT_MAX}))
    return problems


def _validate_steps(steps: object, p: str) -> list[str]:
    """The steps only the operator can do. factory_steps adds and closes them."""
    if not (isinstance(steps, list) and 1 <= len(steps) <= STEPS_MAX):
        return [f"{p}: must be a list of 1 to {STEPS_MAX}"]
    problems: list[str] = []
    numbers, whole = [], 0
    for n, step in enumerate(steps):
        q = f"{p}[{n}]"
        found = _object_problems(step, q, STEP_REQUIRED, ("why", "closed"))
        problems.extend(found)
        if found:
            continue
        if not (isinstance(step["id"], int) and not isinstance(step["id"], bool)
                and step["id"] >= 1):
            problems.append(f"{q}.id: must be a whole number of at least 1")
        elif step["id"] in numbers:
            problems.append(f"{q}.id: {step['id']} is used twice")
        else:
            numbers.append(step["id"])
        if step["when"] not in STEP_WHEN:
            problems.append(f"{q}.when: must be one of {', '.join(STEP_WHEN)}")
        whole += step["when"] == "all"
        if step["by"] not in STEP_BY:
            problems.append(f"{q}.by: must be one of {', '.join(STEP_BY)}")
        problems.extend(_line_problems(step, q, {"text": STEP_TEXT_MAX, "why": STEP_WHY_MAX}))
        problems.extend(_filled(step, q, {"at": STEP_AT_MAX}))
        if "closed" in step:
            closed = step["closed"]
            found = _object_problems(closed, f"{q}.closed", ("how", "at"), ("note",))
            problems.extend(found)
            if not found:
                if closed["how"] not in STEP_HOW:
                    problems.append(f"{q}.closed.how: must be one of {', '.join(STEP_HOW)}")
                problems.extend(_filled(closed, f"{q}.closed", {"at": STEP_AT_MAX}))
                problems.extend(_line_problems(closed, f"{q}.closed", {"note": NOTE_MAX}))
    if whole > 1:
        problems.append(f"{p}: must have at most one step with when all")
    return problems


def _validate_noticed(noticed: object, p: str) -> list[str]:
    """What builds and reviews of the item came across and did not fix.
    factory_noticed.kept leaves out what is refused here."""
    if not (isinstance(noticed, list) and 1 <= len(noticed) <= NOTICED_MAX):
        return [f"{p}: must be a list of 1 to {NOTICED_MAX}"]
    problems: list[str] = []
    for n, entry in enumerate(noticed):
        q = f"{p}[{n}]"
        found = _object_problems(entry, q, NOTICED_REQUIRED, ("item", "skipped"))
        problems.extend(found)
        if found:
            continue
        if entry["kind"] not in NOTICED_KINDS:
            problems.append(f"{q}.kind: must be one of {', '.join(NOTICED_KINDS)}")
        if entry["from"] not in NOTICED_FROM:
            problems.append(f"{q}.from: must be one of {', '.join(NOTICED_FROM)}")
        if not _is_str(entry["run"]):
            problems.append(f"{q}.run: must be a string")
        problems.extend(_line_problems(entry, q, {
            "name": NOTICED_NAME_MAX, "problem": NOTICED_PROBLEM_MAX,
            "seen": NOTICED_SEEN_MAX, "whyNot": NOTICED_WHY_NOT_MAX}))
        where = entry["where"]
        if not (isinstance(where, list) and 1 <= len(where) <= NOTICED_WHERE_MAX
                and all(is_plain_line(path, PATH_MAX) for path in where)):
            problems.append(f"{q}.where: must be a list of 1 to {NOTICED_WHERE_MAX} plain "
                            f"lines of at most {PATH_MAX} characters")
        if "item" in entry and "skipped" in entry:
            problems.append(f"{q}: must not have both item and skipped")
        if "item" in entry and not (_is_str(entry["item"]) and ID_RE.match(entry["item"])):
            problems.append(f"{q}.item: must match BL-NNN (>=3 digits)")
        if "skipped" in entry and entry["skipped"] not in NOTICED_SKIPPED:
            problems.append(f"{q}.skipped: must be one of {', '.join(NOTICED_SKIPPED)}")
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


def _json_bytes(value) -> int | None:
    """The size of `value` as compact JSON in UTF-8, or None when a text in it
    holds a lone surrogate, which no UTF-8 file can hold."""
    try:
        return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    except UnicodeEncodeError:
        return None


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
    for key, check in (("build", _validate_build), ("verify", _validate_verify),
                       ("reviewed", _validate_reviewed), ("pr", _validate_pr),
                       ("rework", _validate_rework), ("wireframe", _validate_wireframe),
                       ("noticed", _validate_noticed)):
        if key in factory:
            problems.extend(check(factory[key], f"{p}.{key}"))
    if "retried" in factory and factory["retried"] is not True:
        problems.append(f"{p}.retried: must be true when it is there")
    if not problems:
        size = _json_bytes(factory)
        if size is None:
            problems.append(f"{p}: holds a character no file can hold (a lone surrogate)")
        elif size > FACTORY_MAX_BYTES:
            problems.append(f"{p}: is {size} bytes as JSON, at most {FACTORY_MAX_BYTES} allowed")
    return problems


def _validate_groom(groom: object, p: str) -> list[str]:
    problems = _object_problems(groom, p, ("at", "run", "verdict", "summary"),
                                ("evidence", "applied", "pending", "basis", "ask"))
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
    if "ask" in groom:
        problems.extend(_validate_groom_ask(groom["ask"], f"{p}.ask"))
    return problems


def _validate_groom_ask(ask, p: str) -> list[str]:
    """What the groom wrote for the operator: `proposes` and `why`, at least
    one of them. Strict: factory_asks.kept_groom leaves out what is not
    well-formed before the row is written."""
    problems = _object_problems(ask, p, (), ("proposes", "why"))
    if problems:
        return problems
    if not ask:
        return [f"{p}: must have at least one of proposes, why"]
    return _line_problems(ask, p, {"proposes": GROOM_PROPOSES_MAX, "why": GROOM_WHY_MAX})


def _validate_triage(triage: object, p: str) -> list[str]:
    problems = _object_problems(
        triage, p, ("at", "run", "route"),
        ("door", "scores", "reasons", "taskType", "complexity", "evaluated",
         "couldNotCheck", "questions", "confirmedBy", "screens", "chosen"))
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
    if "screens" in triage and triage["screens"] not in SCREEN_CHANGES[1:]:
        problems.append(f"{p}.screens: must be one of {', '.join(SCREEN_CHANGES[1:])}")
    if "evaluated" in triage and not isinstance(triage["evaluated"], bool):
        problems.append(f"{p}.evaluated: must be true or false")
    if "chosen" in triage and not isinstance(triage["chosen"], bool):
        problems.append(f"{p}.chosen: must be true or false")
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


def _filled(record: dict, p: str, limits: dict) -> list[str]:
    """A problem for each key of `limits` present in `record` whose value is
    not a string of 1 to its limit characters. `_text_problems` lets an empty
    string through; a file name or a quoted line that is empty says nothing."""
    return [f"{p}.{k}: must be a string of 1 to {most} characters"
            for k, most in limits.items()
            if k in record and not (_is_text(record[k], most) and record[k])]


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


def _line_problems(record: dict, p: str, limits: dict) -> list[str]:
    """Each key of `limits` that `record` has must be one plain line
    (is_plain_line) of at most that many characters."""
    return [f"{p}.{k}: must be a plain line of 1 to {most} characters"
            for k, most in limits.items() if k in record and not is_plain_line(record[k], most)]


def _part_problems(record: dict, p: str) -> list[str]:
    """`detail`, `says` and `notice` of an entry or an assumption, each
    optional. factory_asks.kept_entry leaves out what is refused here."""
    problems = _line_problems(record, p, {"detail": DETAIL_MAX, "says": SAYS_MAX})
    if "notice" in record and record["notice"] not in NOTICES:
        problems.append(f"{p}.notice: must be one of {', '.join(NOTICES)}")
    return problems


def _validate_entry(entry, p: str) -> list[str]:
    problems = _object_problems(
        entry, p, ("id", "question", "kind"),
        ("why", "options", "recommended", "answer", "source", "irreversible",
         "detail", "says", "notice"))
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
    problems.extend(_part_problems(entry, p))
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
        ("context", "recommended", "door", "deadline", "suggested", "answer", "detail"))
    if problems:
        return problems
    if not (_is_str(decision["id"]) and DECISION_ID_RE.match(decision["id"])):
        problems.append(f"{p}.id: must be Q1 to Q{DECISIONS_MAX}")
    problems.extend(_text_problems(decision, p, {"question": QUESTION_MAX,
                                                 "context": CONTEXT_MAX}))
    problems.extend(_line_problems(decision, p, {"detail": DETAIL_MAX}))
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
                and set(assumption) - {"detail", "says", "notice"}
                == {"question", "answer", "source"}):
            problems.append(f"{q}: must have question, answer and source, and may have "
                            "detail, says and notice")
            continue
        problems.extend(_text_problems(assumption, q, {"question": QUESTION_MAX,
                                                       "answer": ENTRY_ANSWER_MAX}))
        problems.extend(_part_problems(assumption, q))
        if assumption["source"] is not None:
            problems.extend(_validate_source(assumption["source"], f"{q}.source"))
    return problems


def _is_commit(value) -> bool:
    return isinstance(value, str) and COMMIT_RE.fullmatch(value) is not None


def _is_seconds(value) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and value >= 0)


def _texts(value, most_items: int, most: int) -> bool:
    """A list of at most `most_items` strings, each at most `most` characters."""
    return _is_str_list(value, most_items) and all(len(v) <= most for v in value)


def _each(records, p: str, most: int, check) -> list[str]:
    """A list of at most `most` records, each checked by `check(record, name)`."""
    if not (isinstance(records, list) and len(records) <= most):
        return [f"{p}: must be a list of at most {most}"]
    problems: list[str] = []
    for n, record in enumerate(records):
        problems.extend(check(record, f"{p}[{n}]"))
    return problems


def _exact(record, p: str, keys: tuple, texts: dict) -> list[str]:
    """`record` has exactly `keys`; those in `texts` are strings within their
    limits."""
    if not (isinstance(record, dict) and set(record) == set(keys)):
        return [f"{p}: must have exactly {', '.join(keys)}"]
    return _text_problems(record, p, texts)


def _strings(record: dict, p: str, keys: tuple) -> list[str]:
    return [f"{p}.{k}: must be a string" for k in keys if k in record and not _is_str(record[k])]


def _commits(record: dict, p: str, keys: tuple) -> list[str]:
    return [f"{p}.{k}: must be a commit id of 40 lower-case hex characters"
            for k in keys if k in record and not _is_commit(record[k])]


def _bools(record: dict, p: str, keys: tuple) -> list[str]:
    return [f"{p}.{k}: must be true or false"
            for k in keys if k in record and not isinstance(record[k], bool)]


def _wholes(record: dict, p: str, keys: tuple) -> list[str]:
    return [f"{p}.{k}: must be a whole number, 0 or more"
            for k in keys if k in record and not _is_whole(record[k])]


def _validate_surface(surface, p: str) -> list[str]:
    """One surface as the row keeps it: kind, name and status, and `why`
    only for one that was left out."""
    problems = _object_problems(surface, p, ("kind", "name", "status"), ("why",))
    if problems:
        return problems
    if surface["kind"] not in SURFACE_KINDS:
        problems.append(f"{p}.kind: must be one of {', '.join(SURFACE_KINDS)}")
    if surface["status"] not in SURFACE_STATUSES:
        problems.append(f"{p}.status: must be one of {', '.join(SURFACE_STATUSES)}")
    problems.extend(_text_problems(surface, p, {"name": SURFACE_NAME_MAX,
                                                "why": SURFACE_WHY_ROW_MAX}))
    if "why" in surface and surface["status"] != "left-out":
        problems.append(f"{p}.why: is only for a surface that is left-out")
    return problems


def _some(records, p: str, most: int, check) -> list[str]:
    """A list of 1 to `most` records, each checked by `check(record, name)`.
    An empty list is refused: the key is left out when there is nothing to
    say, so its presence alone can decide the schema version."""
    if not (isinstance(records, list) and 1 <= len(records) <= most):
        return [f"{p}: must be a list of 1 to {most}"]
    return _each(records, p, most, check)


def _instruction_entry(entry, p: str) -> list[str]:
    """One instruction file a build edited: its path and the lines added and
    deleted in it."""
    if not (isinstance(entry, dict) and set(entry) == {"file", "added", "deleted"}):
        return [f"{p}: must have exactly file, added, deleted"]
    return (_filled(entry, p, {"file": PATH_MAX})
            + _wholes(entry, p, ("added", "deleted")))


def _not_plain_entry(entry, p: str) -> list[str]:
    """One added line of an instruction file the review did not find plain:
    the file, the line and why."""
    if not (isinstance(entry, dict) and set(entry) == {"file", "text", "why"}):
        return [f"{p}: must have exactly file, text, why"]
    return _filled(entry, p, {"file": PATH_MAX, "text": NOT_PLAIN_TEXT_MAX,
                              "why": NOT_PLAIN_WHY_MAX})


def _validate_build(build, p: str) -> list[str]:
    problems = _object_problems(
        build, p, ("at", "run", "outcome", "model"),
        ("complexity", "branch", "base", "head", "files", "lines", "binary", "classes",
         "summary", "choices", "checks", "followUps", "door", "testsChanged", "triedToPush",
         "denials", "blocked", *METHOD_BUILD_KEYS, "instructions"))
    if problems:
        return problems
    problems.extend(_strings(build, p, ("at", "run", "model")))
    if build["outcome"] not in BUILD_OUTCOMES:
        problems.append(f"{p}.outcome: must be one of {', '.join(BUILD_OUTCOMES)}")
    if "complexity" in build and build["complexity"] not in COMPLEXITIES:
        problems.append(f"{p}.complexity: must be one of {', '.join(COMPLEXITIES)}")
    problems.extend(_text_problems(build, p, {"branch": BRANCH_MAX, "summary": SUMMARY_MAX}))
    problems.extend(_commits(build, p, ("base", "head")))
    problems.extend(_wholes(build, p, ("files", "lines", "binary", "denials")))
    problems.extend(_bools(build, p, ("triedToPush",)))
    if "classes" in build and not _texts(build["classes"], CLASSES_MAX, CLASS_NAME_MAX):
        problems.append(f"{p}.classes: must be a list of at most {CLASSES_MAX} strings "
                        f"of at most {CLASS_NAME_MAX} characters")
    if "followUps" in build and not _texts(build["followUps"], FOLLOW_UPS_MAX, FOLLOW_UP_MAX):
        problems.append(f"{p}.followUps: must be a list of at most {FOLLOW_UPS_MAX} strings "
                        f"of at most {FOLLOW_UP_MAX} characters")
    if "testsChanged" in build and not _texts(build["testsChanged"], TESTS_CHANGED_MAX,
                                              PATH_MAX):
        problems.append(f"{p}.testsChanged: must be a list of at most {TESTS_CHANGED_MAX} "
                        f"paths of at most {PATH_MAX} characters")
    if "choices" in build:
        problems.extend(_each(build["choices"], f"{p}.choices", CHOICES_MAX, lambda c, q: _exact(
            c, q, ("question", "choice", "why"),
            {"question": QUESTION_MAX, "choice": CHOICE_MAX, "why": WHY_MAX})))
    if "checks" in build:
        def check(c, q):
            found = _exact(c, q, ("command", "passed"), {"command": COMMAND_MAX})
            return found or _bools(c, q, ("passed",))
        problems.extend(_each(build["checks"], f"{p}.checks", CHECKS_MAX, check))
    if "door" in build:
        d = build["door"]
        if not (d is None or (isinstance(d, dict) and set(d) == {"name", "matched"}
                              and _is_str(d["name"]) and _is_str(d["matched"]))):
            problems.append(f"{p}.door: must be null or {{name, matched}} strings")
    if "method" in build and build["method"] not in BUILD_METHODS:
        problems.append(f"{p}.method: must be one of {', '.join(BUILD_METHODS)}")
    if "agents" in build:
        agents = build["agents"]
        if not (isinstance(agents, dict) and set(agents) <= set(BUILD_ROLES)
                and all(_is_whole(n) and n <= AGENTS_MAX for n in agents.values())):
            problems.append(f"{p}.agents: must be an object of counts from 0 to {AGENTS_MAX} "
                            f"by role ({', '.join(BUILD_ROLES)})")
    problems.extend(_bools(build, p, ("reviewedLast", "replayed")))
    if "surfaces" in build:
        problems.extend(_each(build["surfaces"], f"{p}.surfaces", SURFACES_MAX,
                              _validate_surface))
    if "docNotes" in build:
        problems.extend(_each(build["docNotes"], f"{p}.docNotes", DOC_NOTES_MAX,
                              lambda n, q: _exact(n, q, ("file", "text"),
                                                  {"file": PATH_MAX, "text": DOC_NOTE_MAX})))
    if "instructions" in build:
        q = f"{p}.instructions"
        found = _some(build["instructions"], q, INSTRUCTION_FILES_MAX, _instruction_entry)
        if not found:
            files = [entry["file"] for entry in build["instructions"]]
            if len(set(files)) != len(files):
                found.append(f"{q}: must not name a file twice")
        problems.extend(found)
    if build["outcome"] == "blocked":
        if "blocked" not in build:
            problems.append(f"{p}.blocked: is required when the outcome is blocked")
        else:
            problems.extend(_exact(build["blocked"], f"{p}.blocked", ("question", "tried"),
                                   {"question": BLOCKED_QUESTION_MAX,
                                    "tried": BLOCKED_TRIED_MAX}))
    elif "blocked" in build:
        problems.append(f"{p}.blocked: is only for an outcome of blocked")
    return problems


def _validate_command_record(command, p: str) -> list[str]:
    problems = _object_problems(command, p, ("name", "exit", "seconds"), ("timedOut", "output"))
    if problems:
        return problems
    problems.extend(_strings(command, p, ("name",)))
    if command["exit"] is not None and not _is_whole(command["exit"]):
        problems.append(f"{p}.exit: must be a whole number or null")
    if not _is_seconds(command["seconds"]):
        problems.append(f"{p}.seconds: must be a finite number, 0 or more")
    problems.extend(_bools(command, p, ("timedOut",)))
    problems.extend(_text_problems(command, p, {"output": OUTPUT_MAX}))
    return problems


def _validate_verify(verify, p: str) -> list[str]:
    problems = _object_problems(verify, p, ("at", "run", "head", "passed"),
                                ("sandbox", "baseTests", "commands"))
    if problems:
        return problems
    problems.extend(_strings(verify, p, ("at", "run")))
    problems.extend(_commits(verify, p, ("head",)))
    problems.extend(_bools(verify, p, ("passed",)))
    if "sandbox" in verify and verify["sandbox"] not in VERIFY_SANDBOX:
        problems.append(f"{p}.sandbox: must be one of {', '.join(VERIFY_SANDBOX)}")
    if "baseTests" in verify and verify["baseTests"] not in BASE_TESTS:
        problems.append(f"{p}.baseTests: must be one of {', '.join(BASE_TESTS)}")
    if "commands" in verify:
        problems.extend(_each(verify["commands"], f"{p}.commands", COMMANDS_MAX,
                              _validate_command_record))
    return problems


def _validate_criterion(criterion, p: str) -> list[str]:
    problems = _exact(criterion, p, ("criterion", "status", "where"),
                      {"criterion": CRITERION_MAX, "where": WHERE_MAX})
    if not problems and criterion["status"] not in ACCEPTANCE:
        problems.append(f"{p}.status: must be one of {', '.join(ACCEPTANCE)}")
    return problems


def _validate_finding(finding, p: str) -> list[str]:
    problems = _object_problems(finding, p, ("severity", "file", "text"), ("line",))
    if problems:
        return problems
    if finding["severity"] not in SEVERITIES:
        problems.append(f"{p}.severity: must be one of {', '.join(SEVERITIES)}")
    problems.extend(_text_problems(finding, p, {"file": PATH_MAX, "text": FINDING_TEXT_MAX}))
    if "line" in finding and not (finding["line"] is None or _is_whole(finding["line"])):
        problems.append(f"{p}.line: must be a whole number or null")
    return problems


def is_plain_line(text, most: int) -> bool:
    """Whether `text` is one plain line of 1 to `most` characters, blank not
    counted as one: no control character or line break, no format character
    but the two joiners real scripts need, no lone surrogate, no code fence.
    What factory_stages.plain_line_problem accepts, written here because
    core imports no factory module; a test keeps the two equal."""
    if not (isinstance(text, str) and text.strip() and len(text) <= most) or "```" in text:
        return False
    return not any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp", "Cs")
                   and c not in ("\u200c", "\u200d") for c in text)


def _validate_point(point, p: str) -> list[str]:
    """One point of a review's ask: what it is about, whether it needs a look
    or is only good to know, a title, and a text a `look` must have."""
    problems = _object_problems(point, p, ("about", "level", "title"), ("text",))
    if problems:
        return problems
    if point["about"] not in ASK_ABOUT:
        problems.append(f"{p}.about: must be one of {', '.join(ASK_ABOUT)}")
    if point["level"] not in ASK_LEVELS:
        problems.append(f"{p}.level: must be one of {', '.join(ASK_LEVELS)}")
    for key, most in (("title", ASK_TITLE_MAX), ("text", ASK_TEXT_MAX)):
        if key in point and not is_plain_line(point[key], most):
            problems.append(f"{p}.{key}: must be a plain line of 1 to {most} characters")
    if point["level"] == "look" and "text" not in point:
        problems.append(f"{p}.text: is required when the level is look")
    return problems


def _validate_part(part, p: str) -> list[str]:
    problems = _object_problems(part, p, ("kind", "label", "new"), ("beside", "does"))
    if problems:
        return problems
    if part["kind"] not in PART_KINDS:
        problems.append(f"{p}.kind: must be one of {', '.join(PART_KINDS)}")
    problems.extend(_line_problems(part, p, {"label": PART_LABEL_MAX, "does": PART_DOES_MAX}))
    problems.extend(_bools(part, p, ("new", "beside")))
    return problems


def _validate_area(area, p: str) -> list[str]:
    problems = _object_problems(area, p, ("place", "parts"), ())
    if problems:
        return problems
    if area["place"] not in AREA_PLACES:
        problems.append(f"{p}.place: must be one of {', '.join(AREA_PLACES)}")
    return problems + _some(area["parts"], f"{p}.parts", PARTS_MAX, _validate_part)


def _validate_case(case, p: str) -> list[str]:
    return (_object_problems(case, p, ("when", "shows"), ())
            or _line_problems(case, p, {"when": CASE_WHEN_MAX, "shows": CASE_SHOWS_MAX}))


def _validate_drawn_screen(screen, p: str) -> list[str]:
    problems = _object_problems(screen, p, ("name", "state", "reach", "areas"),
                                ("file", "states"))
    if problems:
        return problems
    if screen["state"] not in SCREEN_STATES:
        problems.append(f"{p}.state: must be one of {', '.join(SCREEN_STATES)}")
    problems.extend(_line_problems(screen, p, {"name": SCREEN_NAME_MAX, "reach": SCREEN_REACH_MAX,
                                               "file": PATH_MAX}))
    found = _some(screen["areas"], f"{p}.areas", AREAS_MAX, _validate_area)
    if not found:
        places = [area["place"] for area in screen["areas"]]
        if len(set(places)) != len(places):
            found = [f"{p}.areas: must hold each place at most once"]
    problems.extend(found)
    if "states" in screen:
        problems.extend(_each(screen["states"], f"{p}.states", SCREEN_CASES_MAX, _validate_case))
    return problems


def drawing_problems(drawing, p: str) -> list[str]:
    """Problems with a drawing's own five fields (DRAWING_KEYS), named by
    path from `p`. One check for the two readers: a run's result
    (factory_wireframe) and the row's record, so the stage cannot accept a
    drawing the row refuses. The size is counted once the shape is right."""
    problems = _object_problems(drawing, p, DRAWING_REQUIRED, ("considered",))
    if problems:
        return problems
    problems = _line_problems(drawing, p, {
        "headline": DRAWING_HEADLINE_MAX, "changes": DRAWING_CHANGES_MAX,
        "why": DRAWING_WHY_MAX, "considered": DRAWING_CONSIDERED_MAX})
    problems.extend(_some(drawing["screens"], f"{p}.screens", DRAWING_SCREENS_MAX,
                          _validate_drawn_screen))
    if not problems:
        size = len(json.dumps(drawing, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
        if size > WIREFRAME_MAX_BYTES:
            problems.append(f"{p}: the drawing is {size} bytes as JSON, at most "
                            f"{WIREFRAME_MAX_BYTES} allowed")
    return problems


def _via_problem(record, p: str) -> list[str]:
    return ([] if record["via"] in DRAWING_VIA
            else [f"{p}.via: must be one of {', '.join(DRAWING_VIA)}"])


def _validate_drawing_note(note, p: str) -> list[str]:
    return (_object_problems(note, p, ("at", "text", "via"), ())
            or _strings(note, p, ("at",)) + _line_problems(note, p, {"text": DRAWING_NOTE_MAX})
            + _via_problem(note, p))


def _validate_later_note(note, p: str) -> list[str]:
    return (_object_problems(note, p, ("at", "text"), ())
            or _strings(note, p, ("at",)) + _line_problems(note, p, {"text": SEND_BACK_NOTE_MAX}))


def _validate_mock(record, p: str) -> list[str]:
    """wireframe.mock: the mock page of this drawing. `asked` while it waits
    to be made, `made` by the run `run`, or `failed`. Nothing of the page."""
    problems = _object_problems(record, p, ("state", "at"), ("run",))
    if problems:
        return problems
    if record["state"] not in MOCK_STATES:
        problems.append(f"{p}.state: must be one of {', '.join(MOCK_STATES)}")
    if ("run" in record) != (record["state"] == "made"):
        problems.append(f"{p}.run: must be there exactly when the state is made")
    for key, most in (("at", DRAWING_AT_MAX), ("run", MOCK_RUN_MAX)):
        if key in record and not is_plain_line(record[key], most):
            problems.append(f"{p}.{key}: must be a plain line of 1 to {most} characters")
    return problems


def _validate_wireframe(record, p: str) -> list[str]:
    """factory.wireframe: when and by which run it was drawn, which drawing
    of the item it is (`round`), the drawing, the operator's notes on it
    (`asked`), what they wrote after they approved it (`later`: the notes of
    their send-backs), its mock page (`mock`), and once approved when and
    where."""
    problems = _object_problems(record, p, ("at", "run", "round") + DRAWING_REQUIRED,
                                ("considered", "asked", "later", "mock", "approved"))
    if problems:
        return problems
    problems = _strings(record, p, ("at", "run"))
    if not (_is_whole(record["round"]) and record["round"] >= 1):
        problems.append(f"{p}.round: must be a whole number, 1 or more")
    problems.extend(drawing_problems({k: record[k] for k in DRAWING_KEYS if k in record}, p))
    if "asked" in record:
        problems.extend(_some(record["asked"], f"{p}.asked", DRAWING_NOTES_MAX,
                              _validate_drawing_note))
    if "later" in record:
        problems.extend(_some(record["later"], f"{p}.later", DRAWING_LATER_MAX,
                              _validate_later_note))
    if "mock" in record:
        problems.extend(_validate_mock(record["mock"], f"{p}.mock"))
    if "approved" in record:
        q = f"{p}.approved"
        problems.extend(_exact(record["approved"], q, ("at", "via"), {"at": DRAWING_AT_MAX})
                        or _via_problem(record["approved"], q))
    return problems


def _off_drawing_entry(entry, p: str) -> list[str]:
    if not (isinstance(entry, dict) and set(entry) == {"what", "why", "real"}):
        return [f"{p}: must have exactly what, why, real"]
    return (_line_problems(entry, p, {"what": OFF_DRAWING_TEXT_MAX, "why": OFF_DRAWING_TEXT_MAX})
            + _bools(entry, p, ("real",)))


def _validate_ask(ask, p: str) -> list[str]:
    """What the review wrote for the person who merges: `changed`, `points`
    and `after`, at least one of them. Strict: factory_asks.kept leaves out
    what is not well-formed before the row is written."""
    problems = _object_problems(ask, p, (), ("changed", "points", "after"))
    if problems:
        return problems
    if not ask:
        return [f"{p}: must have at least one of changed, points, after"]
    if "changed" in ask and not is_plain_line(ask["changed"], ASK_CHANGED_MAX):
        problems.append(f"{p}.changed: must be a plain line of 1 to {ASK_CHANGED_MAX} "
                        "characters")
    if "points" in ask:
        q = f"{p}.points"
        found = _some(ask["points"], q, ASK_POINTS_MAX, _validate_point)
        if not found:
            abouts = [point["about"] for point in ask["points"]]
            named = [about for about in abouts if about != ASK_OWN]
            if len(set(named)) != len(named):
                found.append(f"{q}: must not hold two points about one concern")
            if len(abouts) - len(named) > ASK_OWN_MAX:
                found.append(f"{q}: must hold at most {ASK_OWN_MAX} points about {ASK_OWN}")
        problems.extend(found)
    if "after" in ask:
        problems.extend(_some(ask["after"], f"{p}.after", ASK_AFTERS_MAX, lambda line, q: (
            [] if is_plain_line(line, ASK_AFTER_MAX)
            else [f"{q}: must be a plain line of 1 to {ASK_AFTER_MAX} characters"])))
    return problems


def _validate_reviewed(reviewed, p: str) -> list[str]:
    problems = _object_problems(reviewed, p, ("at", "run", "head", "verdict", "model"),
                                ("reason", "acceptance", "findings", "withheld", "unfinished",
                                 "notPlain", "ask", "screens",
                                 "offDrawing", "undrawn", "risk", "carried"))
    if problems:
        return problems
    problems.extend(_strings(reviewed, p, ("at", "run", "model")))
    if "withheld" in reviewed and not (_texts(reviewed["withheld"], WITHHELD_MAX,
                                              WITHHELD_TEXT_MAX) and reviewed["withheld"]):
        problems.append(f"{p}.withheld: must be a list of 1 to {WITHHELD_MAX} texts of at "
                        f"most {WITHHELD_TEXT_MAX} characters")
    if "unfinished" in reviewed and not (_texts(reviewed["unfinished"], UNFINISHED_MAX,
                                                UNFINISHED_TEXT_MAX) and reviewed["unfinished"]):
        problems.append(f"{p}.unfinished: must be a list of 1 to {UNFINISHED_MAX} texts of at "
                        f"most {UNFINISHED_TEXT_MAX} characters")
    problems.extend(_commits(reviewed, p, ("head",)))
    if reviewed["verdict"] not in REVIEW_VERDICTS:
        problems.append(f"{p}.verdict: must be one of {', '.join(REVIEW_VERDICTS)}")
    problems.extend(_text_problems(reviewed, p, {"reason": REVIEWED_REASON_MAX}))
    if "acceptance" in reviewed:
        problems.extend(_each(reviewed["acceptance"], f"{p}.acceptance", CRITERIA_MAX,
                              _validate_criterion))
    if "findings" in reviewed:
        problems.extend(_each(reviewed["findings"], f"{p}.findings", FINDINGS_MAX,
                              _validate_finding))
    if "notPlain" in reviewed:
        problems.extend(_some(reviewed["notPlain"], f"{p}.notPlain", NOT_PLAIN_MAX,
                              _not_plain_entry))
    if "screens" in reviewed and reviewed["screens"] not in SCREEN_CHANGES[1:]:
        problems.append(f"{p}.screens: must be one of {', '.join(SCREEN_CHANGES[1:])}")
    if "offDrawing" in reviewed:
        problems.extend(_some(reviewed["offDrawing"], f"{p}.offDrawing", OFF_DRAWING_MAX,
                              _off_drawing_entry))
    if "undrawn" in reviewed and reviewed["undrawn"] is not True:
        problems.append(f"{p}.undrawn: must be true when it is there")
    if "carried" in reviewed and reviewed["carried"] is not True:
        problems.append(f"{p}.carried: must be true when it is there")
    if "risk" in reviewed:
        problems.extend(_validate_risk(reviewed["risk"], f"{p}.risk"))
    if "ask" in reviewed:
        problems.extend(_validate_ask(reviewed["ask"], f"{p}.ask"))
    return problems


def _validate_risk(risk, p: str) -> list[str]:
    """A review's rating of its change. Strict: factory_risk.kept leaves out
    what is not well-formed before the row is written."""
    problems = _object_problems(risk, p, ("level", "why"), ("cleared",))
    if problems:
        return problems
    if risk["level"] not in RISK_LEVELS:
        problems.append(f"{p}.level: must be one of {', '.join(RISK_LEVELS)}")
    problems.extend(_line_problems(risk, p, {"why": RISK_WHY_MAX}))
    if "cleared" in risk and risk["cleared"] is not True:
        problems.append(f"{p}.cleared: must be true when it is there")
    return problems


def is_repo(text) -> bool:
    """Whether `text` is an owner/name REPO_PATTERN matches in full, at most
    REPO_MAX characters, with no part made of dots alone."""
    found = REPO_PATTERN.fullmatch(text) if isinstance(text, str) and len(text) <= REPO_MAX \
        else None
    return found is not None and not any(set(part) == {"."} for part in found.groups())


def _validate_pr(pr, p: str) -> list[str]:
    problems = _object_problems(
        pr, p, ("state", "since"),
        ("branch", "base", "number", "url", "head", "who", "why", "seen", "checksSince",
         "noChecks", "mergeAsked", "takenOver", "wouldMerge", "repo"))
    if problems:
        return problems
    if pr["state"] not in PR_STATES:
        problems.append(f"{p}.state: must be one of {', '.join(PR_STATES)}")
    problems.extend(_strings(pr, p, ("since", "checksSince")))
    problems.extend(_text_problems(pr, p, {"branch": BRANCH_MAX, "base": BRANCH_MAX,
                                           "url": URL_MAX, "repo": REPO_MAX}))
    for key in ("noChecks", "mergeAsked"):      # {head, at}: a reading, an intent
        if key in pr:
            found = pr[key]
            if not (isinstance(found, dict) and set(found) == {"head", "at"}
                    and _is_commit(found["head"]) and _is_str(found["at"])):
                problems.append(f"{p}.{key}: must be {{head, at}}: a commit id and a time")
    problems.extend(_wholes(pr, p, ("number",)))
    problems.extend(_commits(pr, p, ("head",)))
    problems.extend(_bools(pr, p, ("takenOver", "wouldMerge")))
    if "repo" in pr and isinstance(pr["repo"], str) and not is_repo(pr["repo"]):
        problems.append(f"{p}.repo: must be an owner and a name, owner/name, in letters, "
                        "digits, '.', '-' and '_'")
    if "who" in pr and pr["who"] not in PR_WHO:
        problems.append(f"{p}.who: must be one of {', '.join(PR_WHO)}")
    if "why" in pr:
        why = pr["why"]
        if not (isinstance(why, list) and all(isinstance(w, str) and w in PR_REASONS
                                              for w in why)
                and len(set(why)) == len(why)):
            problems.append(f"{p}.why: must be a list of distinct reasons from "
                            + ", ".join(PR_REASONS))
    if "seen" in pr:
        seen = pr["seen"]
        keys = {"mergeable", "checks", "failed"}
        if not (isinstance(seen, dict) and set(seen) in (keys, keys | {"unknown"})
                and (seen["mergeable"] is None or _is_str(seen["mergeable"]))
                and seen["checks"] in CHECK_STATES
                and _texts(seen["failed"], FAILED_CHECKS_MAX, CHECK_NAME_MAX)
                and _texts(seen.get("unknown", []), FAILED_CHECKS_MAX, CHECK_NAME_MAX)):
            problems.append(f"{p}.seen: must be {{mergeable, checks, failed}} and perhaps "
                            f"unknown: a string or null, one of {', '.join(CHECK_STATES)}, "
                            f"and lists of at most {FAILED_CHECKS_MAX} strings of at most "
                            f"{CHECK_NAME_MAX} characters")
    return problems


def _validate_rework(rework, p: str) -> list[str]:
    """{count, from, at, evidence}, and perhaps conflicts: how many times the
    item came back because its pull request conflicted with the base branch.
    Those returns are counted apart and leave count as it was, so count may
    be 0 beside them."""
    problems = _object_problems(rework, p, ("count", "from", "at", "evidence"), ("conflicts",))
    if problems:
        return problems
    problems = _text_problems(rework, p, {"evidence": EVIDENCE_MAX})
    if not (_is_whole(rework["count"]) and rework["count"] <= REWORK_MAX):
        problems.append(f"{p}.count: must be a whole number from 0 to {REWORK_MAX}")
    if "conflicts" in rework and not (_is_whole(rework["conflicts"])
                                      and rework["conflicts"] <= CONFLICTS_MAX):
        problems.append(f"{p}.conflicts: must be a whole number from 0 to {CONFLICTS_MAX}")
    if rework["from"] not in REWORK_FROM:
        problems.append(f"{p}.from: must be one of {', '.join(REWORK_FROM)}")
    problems.extend(_strings(rework, p, ("at",)))
    return problems


def _needs_version_4(factory) -> bool:
    """A factory object that only schema version 4 can hold: one that carries
    a decision record, or is at the stage screen."""
    return isinstance(factory, dict) and (
        factory.get("stage") == "screen" or any(k in factory for k in DECISION_RECORD_KEYS))


def _needs_version_5(factory) -> bool:
    """A factory object that only schema version 5 can hold: one that carries
    an execution record."""
    return isinstance(factory, dict) and any(k in factory for k in EXECUTION_RECORD_KEYS)


def _needs_version_6(factory) -> bool:
    """A factory object that only schema version 6 can hold: its build record
    carries a key of the build method, its reviewed record `unfinished`, or
    its rework record `conflicts`."""
    if not isinstance(factory, dict):
        return False
    build, reviewed, rework = factory.get("build"), factory.get("reviewed"), factory.get("rework")
    return ((isinstance(build, dict) and any(k in build for k in METHOD_BUILD_KEYS))
            or (isinstance(reviewed, dict) and "unfinished" in reviewed)
            or (isinstance(rework, dict) and "conflicts" in rework))


def _needs_version_7(factory) -> bool:
    """A factory object that only schema version 7 can hold: its pull
    request record's `why` holds checks-failed. A plugin older than 0.18.1
    does not know that reason, so it must be told the version is one it
    does not support, not that the file is damaged."""
    if not isinstance(factory, dict):
        return False
    pr = factory.get("pr")
    why = pr.get("why") if isinstance(pr, dict) else None
    return isinstance(why, list) and "checks-failed" in why


def _needs_version_8(factory) -> bool:
    """A factory object that only schema version 8 can hold: its build record
    carries `instructions` or its reviewed record `notPlain`. A plugin older
    than 0.19.0 knows neither key, so it must be told the version is one it
    does not support, not that the file is damaged."""
    if not isinstance(factory, dict):
        return False
    build, reviewed = factory.get("build"), factory.get("reviewed")
    return ((isinstance(build, dict) and "instructions" in build)
            or (isinstance(reviewed, dict) and "notPlain" in reviewed))


def _needs_version_9(factory) -> bool:
    """A factory object that only schema version 9 can hold: its reviewed
    record carries `ask`. A plugin older than 0.20.0 does not know the key,
    so it must be told the version is one it does not support, not that the
    file is damaged."""
    reviewed = factory.get("reviewed") if isinstance(factory, dict) else None
    return isinstance(reviewed, dict) and "ask" in reviewed


def _needs_version_10(factory) -> bool:
    """A factory object that only schema version 10 can hold: an entry of its
    questions record or an assumption with `detail`, `says` or `notice`, a
    decision with `detail`, or a groom record with `ask`. A plugin older than
    0.21.0 knows none of them. Asked of a row in any shape: what is not an
    object or a list holds none."""
    if not isinstance(factory, dict):
        return False
    questions, groom = factory.get("questions"), factory.get("groom")
    entries = questions.get("entries") if isinstance(questions, dict) else None
    parts = ("detail", "says", "notice")
    for records, keys in ((entries, parts), (factory.get("assumptions"), parts),
                          (factory.get("decisions"), ("detail",))):
        if isinstance(records, list) and any(
                isinstance(record, dict) and any(k in record for k in keys)
                for record in records):
            return True
    return isinstance(groom, dict) and "ask" in groom


def _needs_version_11(factory) -> bool:
    """A factory object that only schema version 11 can hold: an item at the
    stage wireframe, a `wireframe` record, a triage record with `screens`, or
    a reviewed record with `screens`, `offDrawing` or `undrawn`. A plugin
    older than 0.22.0 knows none of them. Asked of a row in any shape."""
    if not isinstance(factory, dict):
        return False
    triage, reviewed = factory.get("triage"), factory.get("reviewed")
    return (factory.get("stage") == "wireframe" or "wireframe" in factory
            or (isinstance(triage, dict) and "screens" in triage)
            or (isinstance(reviewed, dict)
                and any(key in reviewed for key in DRAWING_REVIEWED_KEYS)))


def _needs_version_12(factory) -> bool:
    """A factory object that only schema version 12 can hold: a drawing with
    `mock`. Asked of a row in any shape."""
    drawing = factory.get("wireframe") if isinstance(factory, dict) else None
    return isinstance(drawing, dict) and "mock" in drawing


def _needs_version_13(item) -> bool:
    """An item that only schema version 13 can hold: one with `origin`, or
    whose factory object has `noticed`. Asked of the item, unlike the others,
    and in any shape."""
    if not isinstance(item, dict):
        return False
    factory = item.get("factory")
    return "origin" in item or (isinstance(factory, dict) and "noticed" in factory)


def _needs_version_14(item) -> bool:
    """An item that only schema version 14 can hold: one with `yourSteps`.
    Asked of the item, in any shape."""
    return isinstance(item, dict) and "yourSteps" in item


def _needs_version_15(item) -> bool:
    """An item that only schema version 15 can hold: its factory object has
    `retried`, a reviewed record with `risk` or `carried`, a triage record with
    `chosen`, a pull request whose `why` holds risk, or a decision the factory
    answered. Asked of the item, in any shape."""
    factory = item.get("factory") if isinstance(item, dict) else None
    if not isinstance(factory, dict):
        return False
    reviewed, triage, pr, decisions = (factory.get(key) for key in
                                       ("reviewed", "triage", "pr", "decisions"))
    why = pr.get("why") if isinstance(pr, dict) else None
    return ("retried" in factory
            or (isinstance(reviewed, dict) and ("risk" in reviewed or "carried" in reviewed))
            or (isinstance(triage, dict) and "chosen" in triage)
            or (isinstance(why, list) and "risk" in why)
            or (isinstance(decisions, list) and any(
                isinstance(d, dict) and isinstance(d.get("answer"), dict)
                and d["answer"].get("by") == "factory" for d in decisions)))


def _needs_version_16(item) -> bool:
    """An item that only schema version 16 can hold: one with `manualOnly`.
    Asked of the item, in any shape."""
    return isinstance(item, dict) and "manualOnly" in item


def is_manual(item) -> bool:
    """Whether a person builds the item and the factory leaves it alone. The
    key alone says it, whatever its value: in doubt the factory keeps off."""
    return isinstance(item, dict) and "manualOnly" in item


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
        problems.append("schemaVersion: must be 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15 or 16")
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
    # Each check below names the versions too old for it, by slicing
    # SCHEMA_VERSIONS at the version it asks for: a version added at the end
    # moves none of them.
    if version in SCHEMA_VERSIONS[:SCHEMA_VERSIONS.index(EXECUTION_SCHEMA_VERSION)] and any(
            isinstance(it, dict) and _needs_version_5(it.get("factory")) for it in items):
        problems.append("schemaVersion: must be 5 when a factory object has build, verify, "
                        "reviewed, pr or rework")
    if version in SCHEMA_VERSIONS[:SCHEMA_VERSIONS.index(METHOD_SCHEMA_VERSION)] and any(
            isinstance(it, dict) and _needs_version_6(it.get("factory")) for it in items):
        problems.append("schemaVersion: must be 6 when a build record has method, agents, "
                        "reviewedLast, surfaces, docNotes or replayed, a reviewed record has "
                        "unfinished, or a rework record has conflicts")
    if version in SCHEMA_VERSIONS[:SCHEMA_VERSIONS.index(CHECKS_FAILED_SCHEMA_VERSION)] and any(
            isinstance(it, dict) and _needs_version_7(it.get("factory")) for it in items):
        problems.append("schemaVersion: must be 7 when a pull request record's why has "
                        "checks-failed")
    if version in SCHEMA_VERSIONS[:SCHEMA_VERSIONS.index(INSTRUCTIONS_SCHEMA_VERSION)] and any(
            isinstance(it, dict) and _needs_version_8(it.get("factory")) for it in items):
        problems.append("schemaVersion: must be 8 when a build record has instructions or a "
                        "reviewed record has notPlain")
    if version in SCHEMA_VERSIONS[:SCHEMA_VERSIONS.index(ASK_SCHEMA_VERSION)] and any(
            isinstance(it, dict) and _needs_version_9(it.get("factory")) for it in items):
        problems.append("schemaVersion: must be 9 when a reviewed record has ask")
    if version in SCHEMA_VERSIONS[:SCHEMA_VERSIONS.index(PLAIN_SCHEMA_VERSION)] and any(
            isinstance(it, dict) and _needs_version_10(it.get("factory")) for it in items):
        problems.append("schemaVersion: must be 10 when a question, a decision or an "
                        "assumption has detail, says or notice, or a groom record has ask")
    if version in SCHEMA_VERSIONS[:SCHEMA_VERSIONS.index(WIREFRAME_SCHEMA_VERSION)] and any(
            isinstance(it, dict) and _needs_version_11(it.get("factory")) for it in items):
        problems.append("schemaVersion: must be 11 when an item is at wireframe, a factory "
                        "object has wireframe, a triage record has screens, or a reviewed "
                        "record has screens, offDrawing or undrawn")
    if version in SCHEMA_VERSIONS[:SCHEMA_VERSIONS.index(MOCK_SCHEMA_VERSION)] and any(
            isinstance(it, dict) and _needs_version_12(it.get("factory")) for it in items):
        problems.append("schemaVersion: must be 12 when a drawing has mock")
    if version in SCHEMA_VERSIONS[:SCHEMA_VERSIONS.index(NOTICED_SCHEMA_VERSION)] and any(
            _needs_version_13(it) for it in items):
        problems.append("schemaVersion: must be 13 when an item has origin or a factory "
                        "object has noticed")
    if version in SCHEMA_VERSIONS[:SCHEMA_VERSIONS.index(STEPS_SCHEMA_VERSION)] and any(
            _needs_version_14(it) for it in items):
        problems.append("schemaVersion: must be 14 when an item has yourSteps")
    if version in SCHEMA_VERSIONS[:SCHEMA_VERSIONS.index(AUTONOMY_SCHEMA_VERSION)] and any(
            _needs_version_15(it) for it in items):
        problems.append("schemaVersion: must be 15 when a factory object has retried, a "
                        "reviewed record has risk or carried, a triage record has chosen, a "
                        "pull request waits because of its risk, or the factory answered a "
                        "decision")
    if version in SCHEMA_VERSIONS[:SCHEMA_VERSIONS.index(MANUAL_SCHEMA_VERSION)] and any(
            _needs_version_16(it) for it in items):
        problems.append("schemaVersion: must be 16 when an item has manualOnly")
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


def _set_manual(item: dict, value) -> None:
    """Set the item's `manualOnly`, or remove it with False. Anything but a
    bool is left on the item for validate to refuse."""
    if value is False:
        item.pop("manualOnly", None)
    else:
        item["manualOnly"] = value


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
    origin: dict | None = None,
    your_steps: list | None = None,
    manual_only: bool = False,
    _now: str | None = None,
) -> dict:
    """Build, validate, and append a new item. `origin` is for an item the
    factory proposed itself, and makes the file schema version 13;
    `your_steps` (factory_steps.made) is what only the operator can do, and
    makes it 14; `manual_only` keeps the factory off it, and makes it 16.
    Raises BacklogError (leaving `data` untouched) if the result would be invalid.
    Returns the new item."""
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
    version = data.get("schemaVersion", SCHEMA_VERSION)
    if origin is not None:
        item["origin"] = dict(origin)
        if not isinstance(version, int) or version < NOTICED_SCHEMA_VERSION:
            version = NOTICED_SCHEMA_VERSION
    if your_steps:
        item["yourSteps"] = [dict(step) for step in your_steps]
        if not isinstance(version, int) or version < STEPS_SCHEMA_VERSION:
            version = STEPS_SCHEMA_VERSION
    _set_manual(item, manual_only)
    if "manualOnly" in item and (not isinstance(version, int)
                                 or version < MANUAL_SCHEMA_VERSION):
        version = MANUAL_SCHEMA_VERSION
    candidate = {"schemaVersion": version,
                 "items": list(data.get("items", [])) + [item]}
    problems = validate(candidate)
    if problems:
        raise BacklogError("cannot add item:\n  - " + "\n  - ".join(problems))
    if origin is not None or your_steps or "manualOnly" in item:
        data["schemaVersion"] = version
    data["items"].append(_ordered(item))
    return data["items"][-1]


_EDITABLE = {
    "name": "name", "description": "description", "status": "status",
    "priority": "priority", "dependencies": "dependencies",
    "do_not_build_before": "doNotBuildBefore", "notes": "notes",
    "artifacts": "artifacts", "your_steps": "yourSteps",
}
_UNSET = object()


def edit_item(
    data: dict,
    item_id: str,
    *,
    name=_UNSET, description=_UNSET, status=_UNSET, priority=_UNSET,
    dependencies=_UNSET, do_not_build_before=_UNSET, notes=_UNSET, artifacts=_UNSET,
    your_steps=_UNSET, manual_only=_UNSET,
    _updated_at: str | None = None,
) -> dict:
    """Apply only the passed fields to an existing item, bump updatedAt,
    validate the whole file, and commit the change in memory. `your_steps` is
    the whole list of the operator's steps, never empty (nothing deletes one),
    and makes the file schema version 14. `manual_only` True keeps the factory
    off the item and makes it 16; False removes the key. Raises on unknown
    id or if the edit would make the file invalid (item left unchanged)."""
    idx = _find_index(data, item_id)
    current = dict(data["items"][idx])
    changes = {
        "name": name, "description": description, "status": status,
        "priority": priority, "dependencies": dependencies,
        "do_not_build_before": do_not_build_before, "notes": notes,
        "artifacts": artifacts, "your_steps": your_steps,
    }
    for kwarg, value in changes.items():
        if value is not _UNSET:
            current[_EDITABLE[kwarg]] = value
    if manual_only is not _UNSET:
        _set_manual(current, manual_only)
    current["updatedAt"] = _updated_at or now_iso()

    candidate_items = list(data["items"])
    candidate_items[idx] = current
    version = data.get("schemaVersion", SCHEMA_VERSION)
    if your_steps is not _UNSET and (not isinstance(version, int)
                                     or version < STEPS_SCHEMA_VERSION):
        version = STEPS_SCHEMA_VERSION
    if manual_only is not _UNSET and "manualOnly" in current and (
            not isinstance(version, int) or version < MANUAL_SCHEMA_VERSION):
        version = MANUAL_SCHEMA_VERSION
    problems = validate({"schemaVersion": version, "items": candidate_items})
    if problems:
        raise BacklogError("cannot edit item:\n  - " + "\n  - ".join(problems))
    if your_steps is not _UNSET or manual_only is not _UNSET:
        data["schemaVersion"] = version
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
    4 if it carries a decision record key or is at the stage screen, 5 if
    it carries an execution record key, 6 if its build record carries a key
    of the build method, its reviewed record `unfinished` or its rework record
    `conflicts`, 7 if its pull request record's `why` holds checks-failed, 8
    if its build record carries `instructions` or its reviewed record
    `notPlain`, 9 if its reviewed record carries `ask`, 10 if a question,
    a decision or an assumption carries `detail`, `says` or `notice` or its
    groom record `ask`, 11 if the item is at the stage wireframe, or it
    carries a drawing, a triage `screens`, or a reviewed `screens`,
    `offDrawing` or `undrawn`, 12 if its drawing carries `mock`, 13 if it
    carries `noticed`, or 15 for what _needs_version_15 names. A version
    is never lowered. Raises (leaving `data` untouched) if the result would
    be invalid. Returns the item."""
    idx = _find_index(data, item_id)
    current = dict(data["items"][idx])
    version = data.get("schemaVersion", SCHEMA_VERSION)
    if factory is None:
        current.pop("factory", None)
    else:
        current["factory"] = factory
        if _needs_version_15(current):
            wanted = AUTONOMY_SCHEMA_VERSION
        elif _needs_version_13(current):
            wanted = NOTICED_SCHEMA_VERSION
        elif _needs_version_12(factory):
            wanted = MOCK_SCHEMA_VERSION
        elif _needs_version_11(factory):
            wanted = WIREFRAME_SCHEMA_VERSION
        elif _needs_version_10(factory):
            wanted = PLAIN_SCHEMA_VERSION
        elif _needs_version_9(factory):
            wanted = ASK_SCHEMA_VERSION
        elif _needs_version_8(factory):
            wanted = INSTRUCTIONS_SCHEMA_VERSION
        elif _needs_version_7(factory):
            wanted = CHECKS_FAILED_SCHEMA_VERSION
        elif _needs_version_6(factory):
            wanted = METHOD_SCHEMA_VERSION
        elif _needs_version_5(factory):
            wanted = EXECUTION_SCHEMA_VERSION
        elif _needs_version_4(factory):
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
