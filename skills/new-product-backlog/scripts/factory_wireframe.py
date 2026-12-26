# skills/new-product-backlog/scripts/factory_wireframe.py
"""The drawing the operator approves before a build that makes a new screen
(the word they read is "drawing"; `wireframe` is the name in code). Pure
stdlib.

One pure function, target, says where an item bound for build goes. The
stage is a read-only structured run that draws the screens as lists of
parts; next stores the drawing on the row (factory.wireframe) and the item
waits at decide. Only the operator approves it.

Registered as factory_stages.STAGES["wireframe"] when this module is
loaded, which factory_stages does at its end. factory.py and factory_intake
are imported inside the functions that need them: factory.py imports this
module, and factory_intake imports factory_stages, which loads it.
"""
from __future__ import annotations

import copy
from pathlib import Path

import factory_stages as stages     # first: it loads this module at its end

import core
import factory_asks as asks
import factory_decisions as decisions
import factory_store as store
import factory_triage as triage
import prioritize

TRIAGE_KEYS = ("scores", "reasons", "questions", "couldNotCheck", "taskType", "complexity",
               "screens")


# ---- the row

def drawing(obj):
    """The wireframe record of a factory object, or None."""
    record = obj.get("wireframe") if isinstance(obj, dict) else None
    return record if isinstance(record, dict) else None


def _fields(record) -> dict:
    """The five fields a run drew, without the facts beside them."""
    return {key: copy.deepcopy(record[key]) for key in core.DRAWING_KEYS if key in record}


def approved(obj):
    """The five fields of the drawing the operator approved, a copy, or None
    when the row has none or nobody approved it."""
    record = drawing(obj)
    if record is None or not isinstance(record.get("approved"), dict):
        return None
    return _fields(record)


def drawing_waits(obj) -> bool:
    """Whether the row has a drawing nobody approved. decide never lets such
    an item go on by itself (decisions.ready_to_leave)."""
    return drawing(obj) is not None and approved(obj) is None


def state(obj) -> str:
    """What the operator can do with the row's drawing: "" without one;
    "approved"; "elsewhere" when nobody approved it and the item is not at
    decide; at decide "review" or "open" while a suggestion or a question
    comes first, else "waits": it can be approved or sent back. Never
    raises."""
    if drawing(obj) is None:
        return ""
    if approved(obj) is not None:
        return "approved"
    if obj.get("stage") != "decide":
        return "elsewhere"
    if obj.get("review"):
        return "review"
    asked = isinstance(obj.get("decisions"), list) and decisions.open_ones(obj)
    return "open" if asked else "waits"


def target(obj, cfg) -> str:
    """Where an item bound for build goes: "wireframe" while drawings are on,
    triage said the item makes a new or reshaped screen, and the row has no
    approved drawing; else "build". Every placement made by code asks this.
    An item the operator puts at build by hand is not redirected."""
    record = obj.get("triage") if isinstance(obj, dict) else None
    if (store.drawings_on(cfg) and isinstance(record, dict) and record.get("screens") == "new"
            and approved(obj) is None):
        return "wireframe"
    return "build"


def unapproved(record: dict) -> dict:
    """The record without its approval: the drawing and every note (`asked`
    and `later`) stay, for the next run."""
    return {key: value for key, value in record.items() if key != "approved"}


def _notes(record, key) -> list:
    """The well-formed notes of `asked` or `later`, as they are stored."""
    found = record.get(key) if isinstance(record, dict) else None
    return [note for note in found if isinstance(note, dict) and isinstance(note.get("at"), str)
            and isinstance(note.get("text"), str)] if isinstance(found, list) else []


def operator_notes(obj) -> list:
    """What the operator wrote after they approved the drawing, oldest first:
    the notes of their send-backs. The build and the review get them: they
    are later than the drawing and win where they differ, through every
    later return (`rework` keeps the latest return only)."""
    return [note["text"] for note in _notes(drawing(obj), "later")]


def kept_note(obj, text, now):
    """The row's record with `text`, the note of a send-back, as the newest
    of `later` (the last core.DRAWING_LATER_MAX), a copy; or None when the
    row has no approved drawing for a note to be later than."""
    if approved(obj) is None:
        return None
    record = obj["wireframe"]
    return dict(record, later=(_notes(record, "later")
                               + [{"at": store.iso(now), "text": text}])[-core.DRAWING_LATER_MAX:])


def dropped(obj, why: str) -> list:
    """The event for a drawing that no longer counts, in the form a
    handler's `events` takes, or [] for a row that has none."""
    return [["wireframe-dropped", {"why": why}]] if drawing(obj) is not None else []


def where(stage, cfg) -> str:
    """The end of a summary that says where an item is after an action."""
    if stage != "wireframe":
        return f"now at {asks.stage_name(stage)}"
    if store.drawings_on(cfg):
        return "a drawing comes before the build"
    return "it waits for a drawing, and drawings are switched off (stages.wireframe.mode)"


# ---- the run

def _line(most: int) -> dict:
    return {"type": "string", "minLength": 1, "maxLength": most}


def _list(items: dict, most: int, least: int = 1) -> dict:
    return {"type": "array", "minItems": least, "maxItems": most, "items": items}


def _object(required, properties) -> dict:
    return {"type": "object", "additionalProperties": False, "required": list(required),
            "properties": properties}


_PART = _object(("kind", "label", "new"), {
    "kind": {"type": "string", "enum": list(core.PART_KINDS)},
    "label": _line(core.PART_LABEL_MAX), "new": {"type": "boolean"},
    "beside": {"type": "boolean"}, "does": _line(core.PART_DOES_MAX)})
_AREA = _object(("place", "parts"), {
    "place": {"type": "string", "enum": list(core.AREA_PLACES)},
    "parts": _list(_PART, core.PARTS_MAX)})
_CASE = _object(("when", "shows"), {"when": _line(core.CASE_WHEN_MAX),
                                    "shows": _line(core.CASE_SHOWS_MAX)})
_SCREEN = _object(("name", "state", "reach", "areas"), {
    "name": _line(core.SCREEN_NAME_MAX),
    "state": {"type": "string", "enum": list(core.SCREEN_STATES)},
    "reach": _line(core.SCREEN_REACH_MAX), "file": _line(core.PATH_MAX),
    "areas": _list(_AREA, core.AREAS_MAX), "states": _list(_CASE, core.SCREEN_CASES_MAX, 0)})
WIREFRAME_SCHEMA = _object(core.DRAWING_REQUIRED, {
    "headline": _line(core.DRAWING_HEADLINE_MAX), "changes": _line(core.DRAWING_CHANGES_MAX),
    "screens": _list(_SCREEN, core.DRAWING_SCREENS_MAX), "why": _line(core.DRAWING_WHY_MAX),
    "considered": _line(core.DRAWING_CONSIDERED_MAX)})


def wireframe_input(item, cfg, data, backlog_path) -> dict:
    """What the run reads, as input.json: the item as groomed, the answers
    and assumptions, triage's findings, the profile and goals paths (None
    when missing), the drawing the row already has (`previous`: a redraw)
    with the operator's notes, those on a drawing and those of a send-back
    together in the order they were written, and on a retry the previous
    problem. Writes nothing."""
    root = stages.project_root(backlog_path)
    obj = item.get("factory") or {}
    record = obj.get("triage") if isinstance(obj.get("triage"), dict) else {}
    old = drawing(obj)
    notes = sorted(_notes(old, "asked") + _notes(old, "later"), key=lambda note: note["at"])
    goals = prioritize.goals_path(backlog_path)
    profile = root / stages.PROFILE
    return dict({
        "item": triage.groomed_item(item),
        **decisions.given(obj),
        "triage": {key: copy.deepcopy(record.get(key)) for key in TRIAGE_KEYS},
        "previous": _fields(old) if old else None,
        "notes": [note["text"] for note in notes],
        "profilePath": str(profile) if profile.is_file() else None,
        "goalsPath": str(goals) if goals.is_file() else None,
    }, **stages.previous_problem(item))


def wireframe_validate(result, item, root) -> list:
    """Problems with a result: core's own check of a drawing, so nothing
    passes here that the row would refuse, then that each file named exists
    in the project. No file is opened."""
    if not isinstance(result, dict):
        return ["result: must be an object"]
    problems = core.drawing_problems(result, "result")
    if problems:
        return problems
    for n, screen in enumerate(result["screens"]):
        if "file" in screen:
            found = stages._path_problem(root, screen["file"], f"result.screens[{n}].file", True,
                                         must_be_file=True)
            if found:
                problems.append(found)
    return problems


def wireframe_next(item, result, ctx) -> dict:
    """The drawing on the row, from a result that passed wireframe_validate,
    and the item at decide, where it waits for the operator. The notes they
    gave stay; `round` is one more than the drawing before. Nothing here
    approves anything, whatever the result says. Runs inside
    core.write_lock: no git, no lock, no slow work."""
    old = drawing(item.get("factory")) or {}
    before = old.get("round")
    drawn = _fields(result)
    for screen in drawn["screens"]:
        if "file" in screen:
            screen["file"] = stages.clean_path(screen["file"])
    record = {"at": store.iso(ctx["now"]), "run": ctx["run"],
              "round": before + 1 if type(before) is int and before >= 1 else 1, **drawn}
    for key in ("asked", "later"):
        if old.get(key):
            record[key] = copy.deepcopy(old[key])
    return {"stage": "decide", "factory": {"wireframe": record},
            "event": ["wireframe-drawn", {"run": ctx["run"], "round": record["round"],
                                          "screens": len(record["screens"])}]}


def _spec(item, cfg, result_path, ctx) -> dict:
    text = stages.voiced("wireframe").replace("{input}",
                                              str(Path(result_path).parent / "input.json"))
    return stages.stage_spec(cfg, "wireframe", text, jsonSchema=WIREFRAME_SCHEMA)


stages.STAGES["wireframe"] = {
    "context": True,
    "input": lambda item, cfg, data, ctx: wireframe_input(item, cfg, data, ctx["backlog_path"]),
    "spec": _spec,
    "result": "structured",
    "validate": lambda result, item, ctx: wireframe_validate(result, item, ctx["root"]),
    "next": wireframe_next,
}
