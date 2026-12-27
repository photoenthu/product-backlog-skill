# skills/new-product-backlog/scripts/factory_triage.py
"""The triage stage: can a groomed item be built hands-off, built for the
operator to merge, or does it need decisions first? Pure stdlib.

Code checks the one-way doors (factory_doors). A read-only run scores the
item as groomed on four questions. Code, not the model, turns the scores
into a route through ROUTE_TABLE, the spec's table as data. Placement
(place_after_triage) is the same code for a new record and for one the
groom shortcut reuses.

Registered as factory_stages.STAGES["triage"] when this module is loaded,
which factory_stages does at its end, so either module may be imported
first. This module must not import factory.py. At load it uses only
factory_stages.STAGES; everything else of factory_stages and factory_doors
is used at call time.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import core
import factory_doors as doors
import factory_stages as stages
import factory_steps
import factory_store as store

SCORE_KEYS = core.TRIAGE_SCORE_KEYS
REASON_MAX = 200            # a score's reason
LINE_MAX = 200              # a couldNotCheck entry, a question
LIST_MAX = core.TRIAGE_QUESTIONS_MAX
STAGE_OF_ROUTE = {"hands-off": "build", "operator-merges": "build",
                  "needs-decisions": "questions"}


def _text(most: int) -> dict:
    return {"type": "string", "minLength": 1, "maxLength": most}


def _lines() -> dict:
    return {"type": "array", "maxItems": LIST_MAX, "items": _text(LINE_MAX)}


TRIAGE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["scores", "reasons", "evaluated", "couldNotCheck", "questions",
                 "taskType", "complexity", "screens"],
    "properties": {
        "scores": {"type": "object", "additionalProperties": False,
                   "required": list(SCORE_KEYS),
                   "properties": {key: {"type": "integer", "minimum": 0, "maximum": 2}
                                  for key in SCORE_KEYS}},
        "reasons": {"type": "object", "additionalProperties": False,
                    "required": list(SCORE_KEYS),
                    "properties": {key: _text(REASON_MAX) for key in SCORE_KEYS}},
        "evaluated": {"type": "boolean"},
        "couldNotCheck": _lines(),
        "questions": _lines(),
        "taskType": {"type": "string", "enum": list(core.TASK_TYPES)},
        "complexity": {"type": "string", "enum": list(core.COMPLEXITIES)},
        "screens": {"type": "string", "enum": list(core.SCREEN_CHANGES)},
    },
}
"""The triage result of the spec, as the run's --json-schema. Every limit
is checked again in triage_validate."""


# ---- the item as groomed

def _groom(item):
    groom = (item.get("factory") or {}).get("groom")
    return groom if isinstance(groom, dict) else None


def _pending(item) -> dict:
    pending = (_groom(item) or {}).get("pending")
    return pending if isinstance(pending, dict) else {}


def _row_block(description: str):
    """The first well-formed factory brief block in `description`, or None."""
    lines = description.split("\n")
    spans = stages._brief_spans(lines)
    if not spans:
        return None
    first, last = spans[0]
    return "\n".join(lines[first:last + 1])


def _str_list(value) -> list:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def groomed_item(item: dict) -> dict:
    """The item's fields (core.ITEM_KEYS) with the groom's waiting changes
    applied, in memory only: a new name, a new description (outside the
    factory brief, which stays), added and removed dependencies, the waiting
    brief as the block in the description, and the waiting notes line. A
    model's description goes through without_brief first, so marker lines
    planted in it are never taken for the factory's block."""
    seen = {key: copy.deepcopy(item.get(key)) for key in core.ITEM_KEYS}
    pending = _pending(item)
    changes = pending.get("changes") if isinstance(pending.get("changes"), dict) else {}
    if isinstance(changes.get("name"), str):
        seen["name"] = changes["name"]
    description = str(seen.get("description") or "")
    if isinstance(changes.get("description"), str):
        block = _row_block(description)
        description = stages.without_brief(changes["description"])
        if block is not None:
            description = stages.with_brief(description, block)
    brief = pending.get("brief")
    if isinstance(brief, dict):
        day = str((_groom(item) or {}).get("at") or "")[:10]
        try:
            description = stages.with_brief(description, stages.brief_block(brief, day))
        except (KeyError, TypeError, AttributeError):
            pass                        # a hand-damaged brief: read without it
    seen["description"] = description
    deps = _str_list(seen.get("dependencies"))
    removed = set(_str_list(changes.get("removeDependencies")))
    deps = [d for d in deps if d not in removed]
    deps += [d for d in _str_list(changes.get("addDependencies")) if d not in deps]
    seen["dependencies"] = deps
    if isinstance(pending.get("notes"), str):
        notes = str(seen.get("notes") or "").rstrip()
        seen["notes"] = notes + "\n" + pending["notes"] if notes else pending["notes"]
    return seen


def likely_paths(item: dict) -> list:
    """The groom brief's likely files: the waiting brief's, else those the
    groom record kept in its basis. [] when there is no groom."""
    brief = _pending(item).get("brief")
    if isinstance(brief, dict) and isinstance(brief.get("paths"), list):
        return _str_list(brief["paths"])
    basis = (_groom(item) or {}).get("basis")
    return _str_list(basis.get("paths")) if isinstance(basis, dict) else []


def _applied_brief_paths(description: str) -> list:
    """The likely files listed in the brief blocks already in the row's
    description. "- none" is what an empty list is written as. Reading a
    block stops at its first section head (Decisions, Assumptions)."""
    lines = description.split("\n")
    found = []
    for first, last in stages._brief_spans(lines):
        listing = False
        for line in lines[first + 1:last]:
            text = line.strip()
            if text in stages.SECTION_HEADS:
                break
            if text == "Likely files:":
                listing = True
            elif listing and text.startswith("- "):
                found.append(text[2:].strip())
            else:
                listing = False
    return [path for path in found if path and path != "none"]


def door_paths(item: dict) -> list:
    """Every likely file the item names, for the door check: the waiting
    brief's, those of the brief already in the description, and those the
    groom record kept in its basis. No repeats."""
    groom = _groom(item) or {}
    brief = _pending(item).get("brief")
    basis = groom.get("basis")
    found = []
    found += _str_list(brief.get("paths")) if isinstance(brief, dict) else []
    found += _applied_brief_paths(str(item.get("description") or ""))
    found += _str_list(basis.get("paths")) if isinstance(basis, dict) else []
    return list(dict.fromkeys(found))


def item_door(item: dict, cfg: dict):
    """The door check, with the doors in force under `cfg`, on the row as it
    is and on the item as groomed, and on every likely file. A match in
    either text counts, so a groom's waiting rewrite can add a door but
    never take one away."""
    return doors.match(item, door_paths(item), doors.active(cfg), groomed=groomed_item(item))


# ---- the input

def triage_input(item, cfg, data, backlog_path) -> dict:
    """What the triage run reads, as input.json: the item as groomed, its
    likely files, the groom's verdict and summary, the profile's path (None
    when missing), the door check's finding, and on a retry the previous
    problem (stages.previous_problem). Writes nothing."""
    root = stages.project_root(backlog_path)
    groom = _groom(item)
    profile = root / stages.PROFILE
    return dict({
        "item": groomed_item(item),
        "paths": likely_paths(item),
        "groom": ({"verdict": groom.get("verdict"), "summary": groom.get("summary")}
                  if groom else None),
        "profilePath": str(profile) if profile.is_file() else None,
        "door": item_door(item, cfg),
        **factory_steps.told({}, item),
    }, **stages.previous_problem(item))


# ---- the checks

def _is_text(value, most: int) -> bool:
    return isinstance(value, str) and len(value) <= most and bool(value.strip())


def scores_ok(scores) -> bool:
    """Exactly the four scores, each the integer 0, 1 or 2 (a bool is not)."""
    return (isinstance(scores, dict) and set(scores) == set(SCORE_KEYS)
            and all(type(v) is int and v in (0, 1, 2) for v in scores.values()))


def _lines_ok(value) -> bool:
    return (isinstance(value, list) and len(value) <= LIST_MAX
            and all(_is_text(v, LINE_MAX) for v in value))


def triage_validate(result) -> list:
    """Problems with a triage result: every field present and no other,
    every enum and every length held, whatever the schema said."""
    if not isinstance(result, dict):
        return ["the result must be an object"]
    props = TRIAGE_SCHEMA["properties"]
    problems = []
    unknown = sorted(str(k) for k in result if k not in props)
    if unknown:
        problems.append("unknown field(s): " + ", ".join(unknown))
    problems.extend(f"{key}: required" for key in TRIAGE_SCHEMA["required"]
                    if key not in result)
    if "scores" in result and not scores_ok(result["scores"]):
        problems.append("scores: must have exactly " + ", ".join(SCORE_KEYS)
                        + ", each the integer 0, 1 or 2")
    reasons = result.get("reasons")
    if "reasons" in result and not (
            isinstance(reasons, dict) and set(reasons) == set(SCORE_KEYS)
            and all(_is_text(v, REASON_MAX) for v in reasons.values())):
        problems.append("reasons: must have exactly " + ", ".join(SCORE_KEYS)
                        + f", each 1 to {REASON_MAX} characters")
    if "evaluated" in result and not isinstance(result["evaluated"], bool):
        problems.append("evaluated: must be true or false")
    for key in ("couldNotCheck", "questions"):
        if key in result and not _lines_ok(result[key]):
            problems.append(f"{key}: must be a list of at most {LIST_MAX} entries "
                            f"of 1 to {LINE_MAX} characters")
    if "taskType" in result and result["taskType"] not in core.TASK_TYPES:
        problems.append("taskType: must be one of " + ", ".join(core.TASK_TYPES))
    if "complexity" in result and result["complexity"] not in core.COMPLEXITIES:
        problems.append("complexity: must be one of " + ", ".join(core.COMPLEXITIES))
    if "screens" in result and result["screens"] not in core.SCREEN_CHANGES:
        problems.append("screens: must be one of " + ", ".join(core.SCREEN_CHANGES))
    return problems


# ---- the route

def _zero(f) -> bool:
    return f["narrow"] == 0 or f["checkable"] == 0


ROUTE_TABLE = (
    # (the spec's condition, the test, what happens). The first row that applies.
    ("evaluated is false",
     lambda f: not f["evaluated"],
     ("review", "triage-not-evaluated")),
    ("narrow is 0 or checkable is 0, and triage has not sent this item back before",
     lambda f: _zero(f) and f["sentBack"] == 0,
     ("groom", None)),
    ("the same, a second time",
     lambda f: _zero(f),
     ("review", "triage-sent-back-again")),
    ("any open question, or selfContained below 2, or unambiguous below 2",
     lambda f: bool(f["questions"]) or f["selfContained"] < 2 or f["unambiguous"] < 2,
     ("route", "needs-decisions")),
    ("a one-way door matched, or narrow is 1, or checkable is 1",
     lambda f: bool(f["door"]) or f["narrow"] == 1 or f["checkable"] == 1,
     ("route", "operator-merges")),
    ("otherwise",
     lambda f: True,
     ("route", "hands-off")),
)
"""The spec's route table ("The route", under "Triage"), as data. Entry n
is the spec's row n, in the spec's order, and holds the spec's condition
in words, the same condition as code, and what happens. The first entry
that applies wins. A door is named only in row 5, and row 5 comes before
row 6, so an item that matched a door never reaches hands-off."""


def _zero_reason(scores) -> str:
    zeros = [key for key in ("narrow", "checkable") if scores[key] == 0]
    return " and ".join(zeros) + (" are 0" if len(zeros) > 1 else " is 0")


def route(scores, evaluated, questions, door, sent_back) -> tuple:
    """("review", reason), ("groom", reason) or ("route", name): the first
    row of ROUTE_TABLE that applies. Pure: changes nothing it is given.
    `sent_back` is how many times triage returned the item to groom."""
    facts = dict(scores, evaluated=evaluated, questions=list(questions or []), door=door,
                 sentBack=sent_back)
    for _condition, applies, outcome in ROUTE_TABLE:
        if applies(facts):
            if outcome[0] == "groom":
                return ("groom", _zero_reason(scores))
            return outcome
    raise AssertionError("the route table has no last row")      # unreachable


# ---- where the item goes

def _count(value) -> int:
    return value if type(value) is int and value >= 0 else 0


def _confirmed(record) -> bool:
    return isinstance(record.get("confirmedBy"), str) and record.get("route") in core.ROUTES


def decision(item: dict, cfg: dict):
    """What the item's triage record decides under `cfg`: route() over its
    scores, the row's sentBack and its door, or its stored route when the
    operator confirmed it or it carries no scores. None when the record
    decides nothing. The door is the record's, else today's check on the row
    and on the item as groomed: a door once recorded stays in force. A door
    never leaves the route at hands-off."""
    obj = item.get("factory") or {}
    record = obj.get("triage")
    if not isinstance(record, dict):
        return None
    door = record.get("door") or item_door(item, cfg)
    stored = record.get("route")
    if _confirmed(record):
        found = ("route", stored)
    elif scores_ok(record.get("scores")) and isinstance(record.get("evaluated"), bool):
        found = route(record["scores"], record["evaluated"], _str_list(record.get("questions")),
                      door, _count(obj.get("sentBack")))
    elif stored in core.ROUTES:
        found = ("route", stored)
    else:
        return None
    if door and found == ("route", "hands-off"):
        found = ("route", "operator-merges")
    return found


def _groom_reasons(groom) -> list:
    """Why the groom alone makes the item wait: it ran in mode report, or
    changes it proposed still wait for the operator."""
    if not isinstance(groom, dict):
        return []
    if groom.get("applied") is False:
        return ["groom-report"]
    if groom.get("pending"):
        return ["groom-pending"]
    return []


def _concern(why: str, record: dict) -> str:
    """The note for the next groom run: the reason and the run's own reason
    for each score at 0, cut to core.CONCERN_MAX."""
    reasons = record.get("reasons") if isinstance(record.get("reasons"), dict) else {}
    scores = record.get("scores") or {}
    parts = [f"Triage sent this back: {why}."]
    parts += [f"{key}: {stages._one_line(reasons[key])}" for key in ("narrow", "checkable")
              if scores.get(key) == 0 and isinstance(reasons.get(key), str)]
    return " ".join(parts)[:core.CONCERN_MAX]


def place_after_triage(item: dict, cfg: dict, now=None):
    """Where the item's triage record sends it under today's modes, new or
    reused. None when the record decides nothing.

    The operator's review at decide, with every reason that applies, when
    the groom ran in mode report or left changes waiting, when triage is in
    mode report, or for the table's two review rows. Otherwise a first send
    back returns the item to groom with sentBack one more and the reason as
    the concern (selectedAt is left alone). A route the operator confirmed
    is placed as it is, and a route moves it to questions, to build, or to
    a drawing first (factory_wireframe.target)."""
    found = decision(item, cfg)
    if found is None:
        return None
    obj = item["factory"]
    record = obj["triage"]
    kind, value = found
    reasons = []
    if not _confirmed(record):
        reasons = _groom_reasons(obj.get("groom"))
        if cfg["stages"]["triage"]["mode"] != "on":
            reasons.append("triage-report")
        if kind == "review":
            reasons.append(value)
        elif kind == "groom" and reasons:
            reasons.append("triage-send-back")
    if reasons:
        since = store.iso(now or store.now_utc())
        return {"stage": "decide", "factory": {"review": {"since": since, "reasons": reasons}}}
    if kind == "groom":
        return {"stage": "groom", "factory": {"sentBack": _count(obj.get("sentBack")) + 1,
                                              "concern": _concern(value, record)}}
    to = STAGE_OF_ROUTE[value]
    if to == "build":
        import factory_wireframe    # here: it imports this module
        to = factory_wireframe.target(obj, cfg)
    return {"stage": to, "factory": {}}


# ---- the handler

def _door_ok(door) -> bool:
    return door is None or (isinstance(door, dict) and set(door) == {"name", "matched"}
                            and all(isinstance(v, str) for v in door.values()))


def _seen_door(ctx):
    """The door the run was told about, from its input.json. A missing or
    damaged file raises BacklogError, so next fails the attempt."""
    try:
        seen = json.loads(stages.input_path(ctx["backlog_path"], ctx["run"])
                          .read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as e:
        raise core.BacklogError(f"could not read the run's input.json: {e}")
    if not (isinstance(seen, dict) and "door" in seen and _door_ok(seen["door"])):
        raise core.BacklogError("the run's input.json has no readable door")
    return seen["door"]


def _recorded_door(obj):
    """The door on the triage record already on the row (a send-back keeps
    it), or None."""
    record = obj.get("triage")
    door = record.get("door") if isinstance(record, dict) else None
    return copy.deepcopy(door) if door and _door_ok(door) else None


def triage_next(item, result, ctx) -> dict:
    """The triage record and the item's next stage, from a result that
    passed triage_validate. The door is checked again here from the row as
    loaded for the write; the door the run was told about counts too, and
    so does a door on the triage record this one replaces. The model's
    result has no say in it. Runs inside core.write_lock: no git, no lock,
    no slow work."""
    cfg, now = ctx["cfg"], ctx["now"]
    obj = item.get("factory") or {}
    seen = _seen_door(ctx)
    door = item_door(item, cfg) or seen or _recorded_door(obj)
    found = route(result["scores"], result["evaluated"], result["questions"], door,
                  _count(obj.get("sentBack")))
    record = {"at": store.iso(now), "run": ctx["run"], "door": copy.deepcopy(door),
              "scores": dict(result["scores"]), "reasons": dict(result["reasons"]),
              "taskType": result["taskType"], "complexity": result["complexity"],
              "evaluated": result["evaluated"], "couldNotCheck": list(result["couldNotCheck"]),
              "questions": list(result["questions"]),
              "route": found[1] if found[0] == "route" else None, "confirmedBy": None}
    if store.drawings_on(cfg) and result["screens"] != "none":
        # Kept only where something reads it, so a project that does not use
        # drawings keeps the schema version it has.
        record["screens"] = result["screens"]
    placed = place_after_triage(dict(item, factory=dict(obj, triage=record)), cfg, now)
    placed["factory"]["triage"] = record
    # applied: the route or the send-back took effect. An item placed at
    # decide waits for the operator, in either mode.
    placed["event"] = ["triaged", {"route": record["route"],
                                   "door": door["name"] if door else None,
                                   "applied": placed["stage"] != "decide",
                                   "run": ctx["run"]}]
    return placed


def _triage_spec(item, cfg, result_path, ctx) -> dict:
    text = stages.voiced("triage", store.steps_on(cfg)).replace("{input}", str(Path(result_path).parent / "input.json"))
    return stages.stage_spec(cfg, "triage", text, jsonSchema=TRIAGE_SCHEMA)


stages.STAGES["triage"] = {
    "context": True,
    "input": lambda item, cfg, data, ctx: triage_input(item, cfg, data, ctx["backlog_path"]),
    "spec": _triage_spec,
    "result": "structured",
    "validate": lambda result, item, ctx: triage_validate(result),
    "next": triage_next,
}
