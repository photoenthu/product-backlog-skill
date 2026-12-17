# skills/new-product-backlog/scripts/factory_stages.py
"""The front half's stages and jobs: the registries the tick runs from, which
of them are switched on, and the run settings they share. Pure stdlib.

The prioritise job is registered here (JOBS["prioritize"]), and so is the
groom stage (STAGES["groom"]) with its guard against grooming an item again
for nothing; the triage handler is added by a later task. Each run's
instructions are a prompt file in factory_prompts/ beside this module. This
module must not import factory.py: factory.py imports it.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path

import core
import factory_store as store
import prioritize

PROMPTS_DIR = Path(__file__).resolve().parent / "factory_prompts"
FRONT_HALF_TOOLS = "Read,Grep,Glob"     # every front-half run is read-only
RUN_SETTINGS = ("model", "maxTurns", "maxBudgetUsd", "timeoutSeconds")

STAGES: dict = {}
"""Stage name -> handler, as factory.STAGES describes it (spec, validate,
next, and the optional result, input and shortcut)."""

JOBS: dict = {}
"""Job name -> job, as factory_jobs describes it (due, spec, input,
validate, finish, and the optional result)."""


def switched_on(cfg: dict, registry: dict) -> dict:
    """The entries of `registry` whose mode in cfg["stages"] is not off. A
    name with no entry there (a test's handler, a later sub-project's stage)
    is always on."""
    modes = cfg.get("stages") or {}
    return {name: entry for name, entry in registry.items()
            if (modes.get(name) or {}).get("mode", "on") != "off"}


def stage_spec(cfg: dict, name: str, prompt: str, **extra) -> dict:
    """The run for stage or job `name`: its model and limits from
    cfg["stages"][name], read-only tools and no skills, plus `extra`
    (jsonSchema, say). `extra` may not name tools or noSkills: a front-half
    run never gets more than reading."""
    fixed = {"tools", "noSkills"} & set(extra)
    if fixed:
        raise ValueError("a front-half run may not change " + ", ".join(sorted(fixed)))
    settings = cfg["stages"][name]
    spec = {"prompt": prompt}
    spec.update({key: settings[key] for key in RUN_SETTINGS})
    spec.update(extra)
    spec.update(tools=FRONT_HALF_TOOLS, noSkills=True)
    return spec


def prompt(name: str) -> str:
    """The text of factory_prompts/<name>.md."""
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")


def project_root(path) -> Path:
    """<root> when the backlog is at <root>/docs/backlog/, else its folder."""
    folder = Path(path).parent
    if folder.name == "backlog" and folder.parent.name == "docs":
        return folder.parent.parent
    return folder


# ------------------------------------------------------- the prioritise job ----

SCORE = {"type": "integer", "minimum": 0, "maximum": 10}
PRIORITIZE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["items"],
    "properties": {"items": {"type": "array", "items": {
        "type": "object",
        "additionalProperties": False,
        "required": ["id", "goalAlignment", "urgency", "leverage", "rationale"],
        "properties": {
            "id": {"type": "string"},
            "goalAlignment": SCORE,
            "urgency": SCORE,
            "leverage": SCORE,
            "rationale": {"type": "string", "minLength": 1,
                          "maxLength": prioritize.MAX_RATIONALE},
            "reconsider": {"type": "string", "maxLength": prioritize.MAX_RATIONALE},
        }}}},
}
"""The scores file prioritize-propose takes, as the run's --json-schema."""

SCORE_KEYS = set(PRIORITIZE_SCHEMA["properties"]["items"]["items"]["properties"])
HASHED_FIELDS = ("id", "name", "description", "priority", "dependencies", "doNotBuildBefore")


def input_hash(backlog_path, data: dict) -> str:
    """sha256 over what a prioritisation reads: the outcome goals, the
    learnings file's bytes, and each open item's id, name, description,
    priority, dependencies and do-not-build-before date, in id order. A
    factory object, a timestamp or a note does not change it."""
    items = sorted(prioritize.open_items(data),
                   key=lambda item: int(core.ID_RE.match(item["id"]).group(1)))
    facts = {"goals": prioritize.read_goals(backlog_path),
             "items": [[item.get(key) for key in HASHED_FIELDS] for item in items]}
    try:
        learnings = prioritize.learnings_path(backlog_path).read_bytes()
    except FileNotFoundError:
        learnings = b""
    text = json.dumps(facts, sort_keys=True, ensure_ascii=False).encode("utf-8")
    # JSON escapes every control character, so the NUL cannot occur in `text`.
    return hashlib.sha256(text + b"\0" + learnings).hexdigest()


def _proposal_waiting(backlog_path) -> bool:
    """Whether a proposal with at least one change waits for the operator.
    The tab sends ids only and decide reads the targets from the file, so the
    job never replaces such a proposal. An unreadable file raises, as
    prioritize.load_proposal does, so it is never overwritten either."""
    pending = prioritize.load_proposal(backlog_path)
    return pending is not None and bool(pending["changes"])


def _prioritize_due(cfg, data, state, now, backlog_path):
    if not prioritize.read_goals(backlog_path).strip():
        return "no outcome goals"
    if not prioritize.open_items(data):
        return "no open items"
    if _proposal_waiting(backlog_path):
        return "a proposal is waiting"
    if input_hash(backlog_path, data) == state.get("prioritizeHash"):
        return "nothing changed"
    return None


def _prioritize_input(cfg, data, backlog_path) -> dict:
    """What prioritize-context prints, the scale, and the hash of all of it
    as the run sees it (finish reads it back from input.json)."""
    payload = prioritize.context(backlog_path, data)
    payload.update(scales={"min": 0, "max": 10}, dimensions=list(prioritize.DIMENSIONS),
                   inputHash=input_hash(backlog_path, data))
    return payload


def _prioritize_spec(cfg, result_path) -> dict:
    text = prompt("prioritize").replace("{input}", str(Path(result_path).parent / "input.json"))
    return stage_spec(cfg, "prioritize", text, jsonSchema=PRIORITIZE_SCHEMA)


def _prioritize_validate(result, data) -> list:
    """prioritize.validate_scores, and no key the schema does not name."""
    problems = prioritize.validate_scores(result, data)
    if isinstance(result, dict):
        extra = sorted(str(k) for k in result if k != "items")
        if extra:
            problems.append("unknown field(s): " + ", ".join(extra))
        for entry in result.get("items") if isinstance(result.get("items"), list) else []:
            if isinstance(entry, dict):
                extra = sorted(str(k) for k in entry if k not in SCORE_KEYS)
                if extra:
                    problems.append(f"{entry.get('id')}: unknown field(s): " + ", ".join(extra))
    return problems


def input_path(backlog_path, run_id: str) -> Path:
    """Where the engine wrote the input.json of run `run_id`."""
    return store.runs_dir(backlog_path) / run_id / "input.json"


def _seen_input(backlog_path, run_id) -> dict:
    try:
        seen = json.loads(input_path(backlog_path, run_id).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise core.BacklogError(f"could not read the run's input.json: {e}")
    if not (isinstance(seen, dict) and isinstance(seen.get("inputHash"), str)
            and isinstance(seen.get("items"), list)):
        raise core.BacklogError("the run's input.json has no inputHash or items")
    return seen


def _prioritize_finish(backlog_path, cfg, result, now, run_id) -> dict:
    """Build the proposal from the scores, as prioritize-propose does. Mode
    report saves it for the Auto-prioritize tab, when it has a change. Mode
    on cuts it to one level per item and applies it through prioritize.decide,
    the tab's Accept path. Runs inside core.write_lock (held by the engine)
    and takes no lock.

    Mode on never reverses an operator's decision: a change that would (its
    `reverses` is set, because the run wrote `reconsider`) is dropped before
    the cut, and one_level keeps the dependency rule around it. Mode report
    shows such a change to the operator, which is what `reconsider` is for.

    A proposal that is waiting for the operator is never replaced. The job is
    not due while one waits, so here it can only have appeared during the
    run: nothing is saved or applied, and the hash is not set, so the next
    day's run is due again.

    Safe to apply twice: in mode on a change is dropped when its item is no
    longer at the priority the run saw, so a second pass moves nothing. The
    state carries the hash of the input the run saw, read from input.json."""
    seen = _seen_input(backlog_path, run_id)
    data = core.load(backlog_path)
    proposal = prioritize.build_proposal(
        data, result, now=store.iso(now),
        decisions=prioritize.standing_decisions(backlog_path, data))
    held = len(proposal["held"])
    state = {"prioritizeHash": seen["inputHash"]}
    waiting = _proposal_waiting(backlog_path)
    if cfg["stages"]["prioritize"]["mode"] != "on":
        if waiting:
            return {"events": [["prioritize-proposed",
                                {"changes": 0, "held": held, "waiting": True}]],
                    "commit": None, "state": {}}
        if proposal["changes"]:
            prioritize.save_proposal(backlog_path, proposal)
        return {"events": [["prioritize-proposed", {"changes": len(proposal["changes"]),
                                                    "held": held}]],
                "commit": None, "state": state}
    counts = {"held": held,
              "notReversed": sum(1 for c in proposal["changes"] if c.get("reverses"))}
    if waiting:
        return {"events": [["prioritize-applied", dict(moved=0, **counts, waiting=True)]],
                "commit": None, "state": {}}
    was = {item.get("id"): item.get("priority") for item in seen["items"]
           if isinstance(item, dict)}
    # A reversal stays put, as does an item moved during the run. one_level
    # then keeps every dependent at or below a blocker that stays.
    keep = [c for c in proposal["changes"]
            if not c.get("reverses") and was.get(c["id"]) == c["from"]]
    cut = one_level(dict(proposal, changes=keep), data)
    if not cut["changes"]:
        return {"events": [["prioritize-applied", dict(moved=0, **counts)]],
                "commit": None, "state": state}
    prioritize.save_proposal(backlog_path, cut)
    ids = [c["id"] for c in cut["changes"]]
    applied = set(prioritize.decide(backlog_path, data, ids, [], now=store.iso(now))["applied"])
    found = [["priority-changed", {"item": c["id"], "from": c["from"], "to": c["to"],
                                   "score": c["score"], "run": run_id}]
             for c in cut["changes"] if c["id"] in applied]
    line = f"factory: prioritised {len(found)} item(s)" if found else None
    found.append(["prioritize-applied", dict(moved=len(found), **counts)])
    return {"events": found, "commit": line, "state": state}


def one_level(proposal: dict, data: dict) -> dict:
    """A copy of `proposal` whose every change moves one level toward its
    target (low < medium < high < critical), with `after` recounted. `data`
    is the backlog the proposal was built from; it gives the dependencies.

    Then the invariant: an open item is never below an open item that
    depends on it. Cutting alone keeps it when the backlog and the targets
    both keep it, but a held item, or a change dropped by the caller, stays
    at its current level. So while a dependent sits above its blocker, a
    dependent that was raised comes down to the blocker's level, and a
    blocker that was lowered goes back up to the dependent's, never past the
    item's current level. A change that no longer moves is dropped."""
    rank = {level: n for n, level in enumerate(reversed(prioritize.LEVELS))}   # low = 0
    current = {item["id"]: rank[item["priority"]] for item in prioritize.open_items(data)}
    final = dict(current)
    for change in proposal["changes"]:
        here, target = current[change["id"]], rank[change["to"]]
        final[change["id"]] = here + (target > here) - (target < here)
    edges = [(blocker, dependent)
             for blocker, dependents in prioritize.dependents_map(data).items()
             for dependent in dependents]
    moved = True
    while moved:                    # each step moves an item back toward its current level
        moved = False
        for blocker, dependent in edges:
            if final[blocker] >= final[dependent]:
                continue
            if final[dependent] > current[dependent]:
                final[dependent] = max(current[dependent], final[blocker])
                moved = True
            elif final[blocker] < current[blocker]:
                final[blocker] = min(current[blocker], final[dependent])
                moved = True
    name = {n: level for level, n in rank.items()}
    changes = [dict(change, to=name[final[change["id"]]]) for change in proposal["changes"]
               if final[change["id"]] != current[change["id"]]]
    after = {level: 0 for level in prioritize.LEVELS}
    for value in final.values():
        after[name[value]] += 1
    return dict(copy.deepcopy(proposal), changes=copy.deepcopy(changes), after=after)


JOBS["prioritize"] = {
    "due": _prioritize_due,
    "input": _prioritize_input,
    "spec": _prioritize_spec,
    "result": "structured",
    "validate": _prioritize_validate,
    "finish": _prioritize_finish,
}


# ------------------------------------------------------------ the groom stage ----

GIT_TIMEOUT = 10            # seconds, for every git call made here
GROOM_COMMITS = 300         # the newest commits since the item was created
HEX_RE = re.compile(r"[0-9a-fA-F]{7,64}")
SIZES = ("small", "medium", "large")
OPEN_STATUSES = ("new", "pending")
REF_MAX = 300               # an evidence ref or a likely file
NOTE_MAX = 200              # an evidence note
LINE_MAX = 300              # an acceptance line, a not-in-scope line, the check
ACCEPTANCE_MAX = 7
NOT_IN_SCOPE_MAX = 5
PATHS_MAX = 15
NAME_MAX = 200
DESCRIPTION_MAX = 4000
PART_DESCRIPTION_MAX = 2000
PARTS_MIN, PARTS_MAX = 2, 5
DEPENDENCIES_MAX = 20
CHANGE_KEYS = ("name", "description", "addDependencies", "removeDependencies")
BRIEF_KEYS = ("acceptance", "notInScope", "paths", "check", "size")


def _text(most: int, least: int = 1) -> dict:
    return {"type": "string", "minLength": least, "maxLength": most}


_ID = {"type": "string", "pattern": r"^BL-\d{3,}$"}
_IDS = {"type": "array", "maxItems": DEPENDENCIES_MAX, "items": _ID}

GROOM_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["verdict", "summary", "evidence"],
    "properties": {
        "verdict": {"type": "string", "enum": list(core.GROOM_VERDICTS)},
        "summary": _text(core.GROOM_SUMMARY_MAX),
        "evidence": {"type": "array", "maxItems": core.GROOM_EVIDENCE_MAX, "items": {
            "type": "object", "additionalProperties": False,
            "required": ["kind", "ref", "note"],
            "properties": {"kind": {"type": "string", "enum": list(core.EVIDENCE_KINDS)},
                           "ref": _text(REF_MAX), "note": _text(NOTE_MAX)}}},
        "brief": {
            "type": "object", "additionalProperties": False, "required": list(BRIEF_KEYS),
            "properties": {
                "acceptance": {"type": "array", "minItems": 1, "maxItems": ACCEPTANCE_MAX,
                               "items": _text(LINE_MAX)},
                "notInScope": {"type": "array", "maxItems": NOT_IN_SCOPE_MAX,
                               "items": _text(LINE_MAX)},
                "paths": {"type": "array", "maxItems": PATHS_MAX, "items": _text(REF_MAX)},
                "check": _text(LINE_MAX),
                "size": {"type": "string", "enum": list(SIZES)}}},
        "changes": {
            "type": "object", "additionalProperties": False,
            "properties": {"name": _text(NAME_MAX), "description": _text(DESCRIPTION_MAX, 0),
                           "addDependencies": _IDS, "removeDependencies": _IDS}},
        "commit": {"type": "string", "pattern": r"^[0-9a-fA-F]{7,64}$"},
        "duplicateOf": _ID,
        "parts": {"type": "array", "minItems": PARTS_MIN, "maxItems": PARTS_MAX, "items": {
            "type": "object", "additionalProperties": False,
            "required": ["name", "description"],
            "properties": {"name": _text(NAME_MAX),
                           "description": _text(PART_DESCRIPTION_MAX)}}},
    },
}
"""The groom result table of the spec, as the run's --json-schema. The
limits are checked again in groom_validate: the schema is the CLI's check,
not ours."""


# ---- git, run by code only

def _git(root, *args, timeout=GIT_TIMEOUT) -> tuple:
    """(True, stdout), (False, stderr) when git said no, or (None, why) when
    git could not be run or took longer than `timeout` seconds. An argument
    list, never a shell; a value from a model or the backlog goes after
    --end-of-options or after --."""
    try:
        done = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True,
                              errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, f"git took longer than {timeout:g} seconds"
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        return None, f"git could not be run: {e}"
    if done.returncode != 0:
        return False, done.stderr.strip()
    return True, done.stdout


def _head(root):
    """HEAD's commit hash, or None."""
    ok, out = _git(root, "rev-parse", "--verify", "HEAD")
    out = out.strip() if ok else ""
    return out if HEX_RE.fullmatch(out) else None


def _created(item):
    """The item's createdAt as an aware datetime, or None."""
    try:
        when = datetime.fromisoformat(str(item.get("createdAt")))
    except ValueError:
        return None
    return when if when.tzinfo is not None else None


def _commits_since(root, item) -> list:
    """hash, date and subject of the newest GROOM_COMMITS commits made since
    the item was created. [] when git fails."""
    args = ["log", f"-n{GROOM_COMMITS}", "--format=%H%x09%cI%x09%s"]
    created = _created(item)
    if created is not None:
        args.append("--since=" + created.isoformat())
    ok, out = _git(root, *args)
    if not ok:
        return []
    commits = []
    for line in out.splitlines():
        parts = line.split("\t", 2)
        if len(parts) == 3:
            commits.append({"hash": parts[0], "date": parts[1], "subject": parts[2]})
    return commits


# ---- the brief block in the description

BRIEF_OPEN = "--- Factory brief (proposed by the factory on {day}) ---"
BRIEF_CLOSE = "--- end of factory brief ---"
_OPEN_RE = re.compile(r"--- Factory brief \(proposed by the factory on \d{4}-\d{2}-\d{2}\) ---")


def _one_line(text) -> str:
    """Text a model wrote, on one line: no line break can start a marker."""
    return " ".join(str(text).split())


def brief_block(brief: dict, day: str) -> str:
    """The brief as the block written into the item's description."""
    def listed(values):
        return [f"- {_one_line(v)}" for v in values] or ["- none"]

    lines = [BRIEF_OPEN.format(day=day), "Acceptance:", *listed(brief["acceptance"]),
             "Not in scope:", *listed(brief["notInScope"]),
             "Likely files:", *listed(brief["paths"]),
             f"How to check: {_one_line(brief['check'])}",
             f"Size: {_one_line(brief['size'])}", BRIEF_CLOSE]
    return "\n".join(lines)


def _brief_spans(lines: list) -> list:
    """(first, last) line numbers of each well-formed block: an opening
    marker line, a body, a closing marker line, in that order. An opening
    marker with no closing one before the next opening marker is a person's
    text, and so is a closing marker with no opening one."""
    spans, start = [], None
    for n, line in enumerate(lines):
        text = line.rstrip()
        if _OPEN_RE.fullmatch(text):
            start = n
        elif text == BRIEF_CLOSE and start is not None:
            spans.append((start, n))
            start = None
    return spans


def _blank(line) -> bool:
    return not line.strip()


def _rebuild(description: str, block) -> str:
    """The description with every block cut out; `block`, if given, takes
    the place of the first. Blank lines at each cut are tidied to one."""
    lines = description.split("\n")
    spans = _brief_spans(lines)
    pieces, at = [], 0
    for n, (first, last) in enumerate(spans):
        pieces.append(lines[at:first])
        if n == 0 and block is not None:
            pieces.append(block.split("\n"))
        at = last + 1
    pieces.append(lines[at:])
    out = []
    for n, piece in enumerate(pieces):
        piece = list(piece)
        if n > 0:
            while piece and _blank(piece[0]):
                piece.pop(0)
        if n < len(pieces) - 1:
            while piece and _blank(piece[-1]):
                piece.pop()
        if piece:
            out.append("\n".join(piece))
    return "\n\n".join(out)


def with_brief(description: str, block: str) -> str:
    """`description` with `block` in place of its brief block, or appended
    when it has none. Never two blocks; a person's text stays."""
    if not _brief_spans(description.split("\n")):
        base = description.rstrip()
        return base + "\n\n" + block if base.strip() else block
    return _rebuild(description, block)


def without_brief(description: str) -> str:
    """`description` with its brief block removed, and trailing space."""
    if not _brief_spans(description.split("\n")):
        return description.rstrip()
    return _rebuild(description, None).rstrip()


# ---- the input

PROFILE = Path(".claude") / "backlog-helpers.yml"


def groom_input(item, cfg, data, backlog_path) -> dict:
    """What the groom run reads, as input.json: the item, every other item's
    id, name, status and priority, the items that depend on it, the commits
    since it was created, HEAD, the profile and goals paths (None when
    missing) and the operator's concern when the row has one."""
    root = project_root(backlog_path)
    payload = {
        "item": {key: item.get(key) for key in core.ITEM_KEYS},
        "items": [{key: other.get(key) for key in ("id", "name", "status", "priority")}
                  for other in data["items"] if other.get("id") != item["id"]],
        "dependents": [{key: other.get(key) for key in ("id", "name", "status")}
                       for other in data["items"]
                       if item["id"] in (other.get("dependencies") or [])],
        "commits": _commits_since(root, item),
        "head": _head(root),
        "profilePath": None,
        "goalsPath": None,
    }
    if (root / PROFILE).is_file():
        payload["profilePath"] = str(root / PROFILE)
    goals = prioritize.goals_path(backlog_path)
    if goals.is_file():
        payload["goalsPath"] = str(goals)
    concern = (item.get("factory") or {}).get("concern")
    if concern:
        payload["concern"] = concern
    return payload


# ---- the checks

def _is_text(value, most: int, least: int = 1) -> bool:
    return isinstance(value, str) and len(value) <= most and len(value.strip()) >= least


def _path_problem(root, path, label: str, must_exist: bool):
    """Why `path` cannot be a file of this repository, or None. Existence
    only: the file is never opened."""
    if not isinstance(path, str) or not path.strip():
        return f"{label}: must be a non-empty path"
    if len(path) > REF_MAX:
        return f"{label}: longer than {REF_MAX} characters"
    if "\0" in path:
        return f"{label}: must not hold a NUL"
    if "\n" in path or "\r" in path:
        return f"{label}: must not hold a line break"
    if Path(path).is_absolute():
        return f"{label}: {path} is absolute; give it relative to the repository"
    base = Path(root).resolve()
    try:
        full = (base / path).resolve()
    except (OSError, RuntimeError, ValueError):
        return f"{label}: {path} cannot be resolved"
    if full != base and base not in full.parents:
        return f"{label}: {path} leaves the repository"
    if must_exist and not full.exists():
        return f"{label}: {path} does not exist"
    return None


def _commit_problem(root, ref, label: str, newer_than=None):
    """Why `ref` is not a commit of this repository (made after `newer_than`,
    when given), or None."""
    if not (isinstance(ref, str) and HEX_RE.fullmatch(ref)):
        return f"{label}: must be a commit hash (7 to 64 hex digits)"
    ok, out = _git(root, "cat-file", "-e", "--end-of-options", ref + "^{commit}")
    if ok is None:
        return f"{label}: commit {ref} could not be checked: {out}"
    if not ok:
        return f"{label}: commit {ref} was not found in the repository"
    if newer_than is None:
        return None
    ok, out = _git(root, "show", "-s", "--format=%ct", "--end-of-options", ref + "^{commit}")
    try:
        made = int(out.strip()) if ok else None
    except ValueError:
        made = None
    if made is None:
        return f"{label}: the date of commit {ref} could not be checked"
    if made <= newer_than.timestamp():
        return f"{label}: commit {ref} is not newer than the item"
    return None


def _item_problem(ids, ref, label: str):
    if not (isinstance(ref, str) and core.ID_RE.match(ref) and ref in ids):
        return f"{label}: {ref!r} is not in the backlog"
    return None


def _evidence_problems(evidence, root, ids) -> list:
    if not (isinstance(evidence, list) and len(evidence) <= core.GROOM_EVIDENCE_MAX):
        return [f"evidence: must be a list of at most {core.GROOM_EVIDENCE_MAX} entries"]
    problems = []
    for n, entry in enumerate(evidence):
        label = f"evidence[{n}]"
        if not (isinstance(entry, dict) and set(entry) == {"kind", "ref", "note"}):
            problems.append(f"{label}: must have exactly kind, ref and note")
            continue
        if not _is_text(entry["note"], NOTE_MAX):
            problems.append(f"{label}.note: must be 1 to {NOTE_MAX} characters")
        kind, ref = entry["kind"], entry["ref"]
        if kind == "commit":
            found = _commit_problem(root, ref, f"{label}.ref")
        elif kind == "file":
            found = _path_problem(root, ref, f"{label}.ref", must_exist=True)
        elif kind == "item":
            found = _item_problem(ids, ref, f"{label}.ref")
        else:
            found = f"{label}.kind: must be one of {', '.join(core.EVIDENCE_KINDS)}"
        if found:
            problems.append(found)
    return problems


def _lines_problem(value, label, most_lines, least_lines=0):
    if not (isinstance(value, list) and least_lines <= len(value) <= most_lines
            and all(_is_text(v, LINE_MAX) for v in value)):
        return (f"{label}: must be {least_lines} to {most_lines} lines of 1 to "
                f"{LINE_MAX} characters")
    return None


def _brief_problems(brief, root) -> list:
    if not (isinstance(brief, dict) and set(brief) == set(BRIEF_KEYS)):
        return ["brief: must have exactly " + ", ".join(BRIEF_KEYS)]
    problems = [p for p in (
        _lines_problem(brief["acceptance"], "brief.acceptance", ACCEPTANCE_MAX, 1),
        _lines_problem(brief["notInScope"], "brief.notInScope", NOT_IN_SCOPE_MAX)) if p]
    paths = brief["paths"]
    if not (isinstance(paths, list) and len(paths) <= PATHS_MAX):
        problems.append(f"brief.paths: must be a list of at most {PATHS_MAX} paths")
    else:
        problems.extend(p for p in (_path_problem(root, path, f"brief.paths[{n}]", False)
                                    for n, path in enumerate(paths)) if p)
    if not _is_text(brief["check"], LINE_MAX):
        problems.append(f"brief.check: must be 1 to {LINE_MAX} characters")
    if brief["size"] not in SIZES:
        problems.append("brief.size: must be one of " + ", ".join(SIZES))
    return problems


def _changes_problems(changes, item, data, ids) -> list:
    if not isinstance(changes, dict):
        return ["changes: must be an object"]
    unknown = sorted(str(k) for k in changes if k not in CHANGE_KEYS)
    if unknown:
        return ["changes: unknown field(s): " + ", ".join(unknown)]
    problems = []
    if "name" in changes and not (_is_text(changes["name"], NAME_MAX)
                                  and "\n" not in changes["name"]):
        problems.append(f"changes.name: must be one line of 1 to {NAME_MAX} characters")
    if "description" in changes and not _is_text(changes["description"], DESCRIPTION_MAX, 0):
        problems.append(f"changes.description: must be at most {DESCRIPTION_MAX} characters")
    for key in ("addDependencies", "removeDependencies"):
        if key not in changes:
            continue
        found = changes[key]
        if not (isinstance(found, list) and len(found) <= DEPENDENCIES_MAX):
            problems.append(f"changes.{key}: must be a list of at most {DEPENDENCIES_MAX} ids")
            continue
        problems.extend(p for p in (_item_problem(ids, ref, f"changes.{key}")
                                    for ref in found) if p)
    added = changes.get("addDependencies")
    if not problems and added:
        if item["id"] in added:
            problems.append("changes.addDependencies: the item cannot depend on itself")
        else:
            deps = list(item.get("dependencies") or [])
            trial = copy.deepcopy(data)
            try:
                core.edit_item(trial, item["id"],
                               dependencies=deps + [d for d in added if d not in deps])
            except core.BacklogError as e:
                problems.append("changes.addDependencies: refused by the backlog (a cycle?): "
                                + " ".join(str(e).split()))
    return problems


def _parts_problems(parts) -> list:
    if not (isinstance(parts, list) and PARTS_MIN <= len(parts) <= PARTS_MAX):
        return [f"parts: must be {PARTS_MIN} to {PARTS_MAX} proposed items"]
    problems = []
    for n, part in enumerate(parts):
        if not (isinstance(part, dict) and set(part) == {"name", "description"}
                and _is_text(part["name"], NAME_MAX) and "\n" not in part["name"]
                and _is_text(part["description"], PART_DESCRIPTION_MAX)):
            problems.append(f"parts[{n}]: must be a one-line name of 1 to {NAME_MAX} "
                            f"characters and a description of 1 to {PART_DESCRIPTION_MAX}")
    return problems


def groom_validate(result, item, data, root) -> list:
    """Problems with a groom result, checked against the backlog and the
    repository at `root`. Every reference is checked (commits, files, item
    ids) and every text is held to its limit, whatever the schema said. Git
    is run with an argument list and a time limit; a git that fails makes a
    problem, never a raise."""
    if not isinstance(result, dict):
        return ["the result must be an object"]
    problems = []
    unknown = sorted(str(k) for k in result if k not in GROOM_SCHEMA["properties"])
    if unknown:
        problems.append("unknown field(s): " + ", ".join(unknown))
    verdict = result.get("verdict")
    if verdict not in core.GROOM_VERDICTS:
        problems.append("verdict: must be one of " + ", ".join(core.GROOM_VERDICTS))
    if not _is_text(result.get("summary"), core.GROOM_SUMMARY_MAX):
        problems.append(f"summary: must be 1 to {core.GROOM_SUMMARY_MAX} characters")
    ids = {other.get("id"): other for other in data["items"]}
    problems.extend(_evidence_problems(result.get("evidence"), root, ids))
    if result.get("brief") is not None:
        problems.extend(_brief_problems(result["brief"], root))
    elif verdict in ("stands", "revise"):
        problems.append("brief: required for a stands or revise verdict")
    if "changes" in result:
        if verdict != "revise":
            problems.append("changes: only a revise verdict may propose changes")
        else:
            problems.extend(_changes_problems(result["changes"], item, data, ids))
    if result.get("commit") is not None:
        newer = None
        if verdict == "done":
            newer = _created(item)
            if newer is None:
                problems.append("commit: the item's createdAt cannot be read, so the "
                                "commit cannot be shown to be newer")
        found = _commit_problem(root, result["commit"], "commit", newer)
        if found:
            problems.append(found)
    elif verdict == "done":
        problems.append("commit: required for a done verdict")
    dup = result.get("duplicateOf")
    if dup is not None:
        if dup == item["id"]:
            problems.append("duplicateOf: is the item itself")
        elif _item_problem(ids, dup, "duplicateOf"):
            problems.append(_item_problem(ids, dup, "duplicateOf"))
        elif ids[dup].get("status") not in OPEN_STATUSES:
            problems.append(f"duplicateOf: {dup} is not open")
    elif verdict == "merge":
        problems.append("duplicateOf: required for a merge verdict")
    if result.get("parts") is not None:
        problems.extend(_parts_problems(result["parts"]))
    elif verdict == "split":
        problems.append("parts: required for a split verdict")
    return problems


# ---- what the groom saw, and when to groom again

def _hash(value) -> str:
    text = json.dumps(value, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def basis_hashes(item, data) -> tuple:
    """(item hash, neighbours hash). The item: its name, its description
    outside the factory brief, its dependencies and its do-not-build-before
    date; never its priority or notes. The neighbours: each dependency's and
    each dependent's id, status, name and description (outside its brief)."""
    deps = sorted(set(item.get("dependencies") or []))
    mine = _hash([item.get("name"), without_brief(item.get("description") or "").strip(),
                  deps, item.get("doNotBuildBefore")])
    rows = {other.get("id"): other for other in data["items"]}
    near = set(deps) | {other.get("id") for other in data["items"]
                        if other.get("id") != item["id"]
                        and item["id"] in (other.get("dependencies") or [])}
    seen = []
    for near_id in sorted(near, key=str):
        other = rows.get(near_id) or {}
        seen.append([near_id, other.get("status"), other.get("name"),
                     without_brief(other.get("description") or "").strip()])
    return mine, _hash(seen)


def groom_basis(item, data, root, paths=()) -> dict:
    """What a groom saw, as the groom record keeps it: two hashes (see
    basis_hashes), HEAD (None when git fails) and the brief's likely files."""
    mine, near = basis_hashes(item, data)
    return {"item": mine, "neighbours": near, "head": _head(root), "paths": list(paths)}


def _touched(root, head, paths):
    """The first likely file a commit after `head` touched, or None (also
    when there is no head, no path, or git fails). All within one
    GIT_TIMEOUT."""
    if not (isinstance(head, str) and HEX_RE.fullmatch(head)) or not paths:
        return None
    deadline = time.monotonic() + GIT_TIMEOUT

    def found(*pathspecs):
        left = deadline - time.monotonic()
        if left <= 0:
            return None
        ok, out = _git(root, "--literal-pathspecs", "log", "--format=%H", "-n", "1",
                       "--end-of-options", f"{head}..HEAD", "--", *pathspecs, timeout=left)
        return bool(out.strip()) if ok else (None if ok is None else False)

    if not found(*paths):
        return None
    for path in paths:          # which one, in the brief's own spelling
        hit = found(path)
        if hit is None:
            return None
        if hit:
            return path
    return None


def _days(n: int) -> str:
    return "today" if n == 0 else f"{n} day ago" if n == 1 else f"{n} days ago"


def _regroom(item, cfg, data, root, now) -> tuple:
    """(reason to groom again or None, why the last groom stands)."""
    obj = item.get("factory") or {}
    groom = obj.get("groom")
    if not isinstance(groom, dict):
        return "never groomed", None
    if obj.get("concern"):
        return f"sent back: {obj['concern']}", None
    try:
        groomed_at = store.parse_iso(groom.get("at"))
    except (TypeError, ValueError):
        return "the last groom has no readable time", None
    try:
        entered = store.parse_iso(obj.get("selectedAt"))
        arrived = store.parse_iso(obj.get("stageSince"))
    except (TypeError, ValueError):
        entered = arrived = None
    if entered is None or groomed_at >= entered or arrived > entered:
        # Not here from the day's selection (which sets both times alike):
        # put back at groom by triage or by the operator (a send-back, or
        # factory set-stage <id> groom).
        return "sent back to groom", None
    age = now - groomed_at
    if age < timedelta(days=cfg["stages"]["groom"]["regroomAfterDays"]):
        return None, f"groomed {_days(max(age.days, 0))}"
    basis = groom.get("basis")
    if not isinstance(basis, dict):
        return "the last groom kept no basis", None
    mine, near = basis_hashes(item, data)
    if mine != basis.get("item"):
        return "the item changed", None
    if near != basis.get("neighbours"):
        return "an adjacent item changed", None
    paths = [p for p in basis.get("paths") or [] if isinstance(p, str)]
    path = _touched(root, basis.get("head"), paths)
    if path is not None:
        return f"a commit touched {path}", None
    return None, f"nothing changed since {groom['at'][:10]}"


def regroom_reason(item, cfg, data, root, now):
    """Why `item`, at groom, must be groomed again, or None to reuse its last
    groom. It is groomed when it never was; when it was sent back (a concern
    on the row, or it is at groom by any way but the day's selection: triage
    or the operator put it back); or when its groom is at least
    regroomAfterDays old and something it saw changed: the item, an adjacent
    item, or a commit on one of the brief's likely files."""
    return _regroom(item, cfg, data, root, now)[0]


# ---- where the item goes, and the handler

def place_after_groom(item, cfg, now=None) -> dict:
    """Where the item's groom record sends it under today's modes, new or
    reused: stands and revise to triage; a done whose item is shipped to
    done; any other done, and retire, split and merge, to the operator's
    review at decide, with a reason that names the verdict."""
    groom = item["factory"]["groom"]
    verdict = groom["verdict"]
    if verdict in ("stands", "revise"):
        return {"stage": "triage", "factory": {}}
    if verdict == "done" and item.get("status") == "shipped":
        return {"stage": "done", "factory": {}}
    since = store.iso(now or store.now_utc())
    return {"stage": "decide", "factory": {"review": {"since": since,
                                                      "reasons": [f"groom-{verdict}"]}}}


def notes_line(day: str, summary: str) -> str:
    return f"Groomed by the factory on {day}: {_one_line(summary)}"


def _with_note(notes: str, line: str) -> str:
    notes = (notes or "").rstrip()
    return notes + "\n" + line if notes else line


def _seen_head(ctx):
    """The HEAD the run's input.json recorded, or None."""
    try:
        seen = json.loads(input_path(ctx["backlog_path"], ctx["run"]).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    head = seen.get("head") if isinstance(seen, dict) else None
    return head if isinstance(head, str) and HEX_RE.fullmatch(head) else None


def groom_next(item, result, ctx) -> dict:
    """The groom record and the item's next stage, from a result that passed
    groom_validate. Mode on applies the additive part (the brief in the
    description, added dependencies, one notes line, and for a done the
    shipped status with its commit); everything else waits in the record's
    pending. Mode report applies nothing. The concern is cleared. Runs inside
    core.write_lock: no git, no lock, no slow work."""
    now, mode = ctx["now"], ctx["cfg"]["stages"]["groom"]["mode"]
    day = store.iso(now)[:10]
    verdict = result["verdict"]
    brief = result.get("brief") if verdict in ("stands", "revise") else None
    changes = copy.deepcopy(result.get("changes") or {}) if verdict == "revise" else {}
    # A change that changes nothing must not send the item to the operator.
    changes = {key: value for key, value in changes.items()
               if value != [] and value != item.get(key)}
    line = notes_line(day, result["summary"])
    deps = list(item.get("dependencies") or [])
    edits, pending = {}, {}
    if mode == "on":
        if brief:
            edits["description"] = with_brief(item.get("description") or "",
                                              brief_block(brief, day))
        added = [d for d in changes.pop("addDependencies", []) if d not in deps]
        if added:
            edits["dependencies"] = deps + added
        edits["notes"] = _with_note(item.get("notes"), line)
        if verdict == "done":
            edits["status"] = "shipped"
            edits["artifacts"] = list(item.get("artifacts") or []) + [
                {"label": "Shipped in", "url": result["commit"]}]
    else:
        if brief:
            pending["brief"] = copy.deepcopy(brief)
        pending["notes"] = line
        if verdict == "done":
            pending.update(status="shipped", commit=result["commit"])
    if changes:
        pending["changes"] = changes
    if verdict == "retire":
        pending["status"] = "discarded"
    elif verdict == "merge":
        pending["duplicateOf"] = result["duplicateOf"]
    elif verdict == "split":
        pending["parts"] = copy.deepcopy(result["parts"])
    after = dict(item, dependencies=edits.get("dependencies", deps),
                 description=edits.get("description", item.get("description")),
                 status=edits.get("status", item.get("status")))
    mine, near = basis_hashes(after, ctx["data"])
    record = {"at": store.iso(now), "run": ctx["run"], "verdict": verdict,
              "summary": result["summary"], "evidence": copy.deepcopy(result.get("evidence", [])),
              "basis": {"item": mine, "neighbours": near, "head": _seen_head(ctx),
                        "paths": list((brief or {}).get("paths", []))},
              "applied": mode == "on", "pending": pending}
    placed = place_after_groom(dict(after, factory=dict(item.get("factory") or {},
                                                        groom=record)), ctx["cfg"], now)
    placed["factory"].update(groom=record, concern=None)
    if edits:
        placed["edits"] = edits
    placed["event"] = ["groomed", {"verdict": verdict, "applied": mode == "on",
                                   "run": ctx["run"]}]
    return placed


def groom_shortcut(item, cfg, data, now, backlog_path):
    """Reuse the last groom when regroom_reason finds no reason to groom
    again: no run, the item placed where its records send it, and one
    groom-reused event. None lets the run go ahead."""
    reason, why = _regroom(item, cfg, data, project_root(backlog_path), now)
    if reason is not None:
        return None
    groom = item["factory"]["groom"]
    placed = place_after_groom(item, cfg, now)
    days = max((now - store.parse_iso(groom["at"])).days, 0)
    placed["event"] = ["groom-reused", {"at": groom["at"], "days": days, "reason": why}]
    return placed


def _groom_spec(item, cfg, result_path) -> dict:
    text = prompt("groom").replace("{input}", str(Path(result_path).parent / "input.json"))
    return stage_spec(cfg, "groom", text, jsonSchema=GROOM_SCHEMA)


STAGES["groom"] = {
    "context": True,
    "shortcut": groom_shortcut,
    "input": lambda item, cfg, data, ctx: groom_input(item, cfg, data, ctx["backlog_path"]),
    "spec": _groom_spec,
    "result": "structured",
    "validate": lambda result, item, ctx: groom_validate(result, item, ctx["data"], ctx["root"]),
    "next": groom_next,
}
