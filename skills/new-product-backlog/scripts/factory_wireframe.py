# skills/new-product-backlog/scripts/factory_wireframe.py
"""The drawing the operator approves before a build that makes a new screen
(the word they read is "drawing"; `wireframe` is the name in code). Pure
stdlib.

One pure function, target, says where an item bound for build goes. The
stage is a read-only structured run that draws the screens as lists of
parts; next stores the drawing on the row (factory.wireframe) and the item
waits at decide. Only the operator approves it: approve and ask_change are
their two answers. Those take no lock; each caller (the server's route, the
command line) takes core.write_lock once around one call.

Registered as factory_stages.STAGES["wireframe"] when this module is
loaded, which factory_stages does at its end. factory.py and factory_intake
are imported inside the functions that need them: factory.py imports this
module, and factory_intake imports factory_stages, which loads it.
"""
from __future__ import annotations

import copy
import json
import shlex
from pathlib import Path

import factory_stages as stages     # first: it loads this module at its end

import core
import factory_asks as asks
import factory_decisions as decisions
import factory_mock
import factory_steps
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


def mock_of(obj) -> dict:
    """The facts of the drawing's mock page (wireframe.mock), or {}."""
    found = (drawing(obj) or {}).get("mock")
    return found if isinstance(found, dict) else {}


def mock_guided(obj) -> bool:
    """Whether a mock page guided the build on the row: the drawing is
    approved and the row still names a page that was made. A build that was
    not given it took it off the row (factory_build._mock_not_used)."""
    return approved(obj) is not None and mock_of(obj).get("state") == "made"


def mock_asked(obj) -> bool:
    """Whether the row's drawing waits for a mock page: the stage's next run
    then makes that page and not a drawing."""
    return mock_of(obj).get("state") == "asked"


def state(obj) -> str:
    """What the operator can do with the row's drawing: "" without one;
    "approved"; "mock" while the item waits for a mock page of it; "elsewhere"
    when nobody approved it and the item is not at decide; at decide "review"
    or "open" while a suggestion or a question comes first, else "waits": it
    can be approved or sent back. Never raises."""
    if drawing(obj) is None:
        return ""
    if approved(obj) is not None:
        return "approved"
    if obj.get("stage") == "wireframe" and mock_asked(obj):
        return "mock"
    if obj.get("stage") != "decide":
        return "elsewhere"
    if obj.get("review"):
        return "review"
    asked = isinstance(obj.get("decisions"), list) and decisions.open_ones(obj)
    return "open" if asked else "waits"


def item_state(item) -> str:
    """state of an item's row, and "closed" for one that is shipped or
    discarded and has a drawing: nothing is asked about it any more, whatever
    its row says. What shows or counts a drawing asks this, not state alone.
    Never raises."""
    item = item if isinstance(item, dict) else {}
    found = state(item.get("factory"))
    return "closed" if found and item.get("status") in decisions.CLOSED else found


def mock_shown(item, cfg, backlog_path, idle=False) -> tuple:
    """(what there is to say of the drawing's mock page, whether one can be
    asked for now), for asks.drawing_card: "offer" while none was asked for,
    "ready" while there is a page to open, "gone" when there is not (its run's
    folder was cleaned up, another computer made it, or the file no longer
    passes the check), "failed", "paused" while one is awaited and drawings
    are switched off, "idle" while one is awaited and the factory does not run
    until somebody starts it again (`idle`: factory.not_running), or "". One
    can be asked for while the drawing waits and drawings are on. An approved
    drawing has nothing to say of one: the page was there to help decide, and
    the build has it. Never raises."""
    found, facts = item_state(item), mock_of(item.get("factory") if isinstance(item, dict) else 0)
    can_ask = found == "waits" and store.drawings_on(cfg)
    if found == "mock":
        return ("paused" if not store.drawings_on(cfg) else "idle" if idle else ""), False
    if found in ("waits", "open", "review") and facts.get("state") == "made":
        if factory_mock.read(backlog_path, item) is not None:
            return "ready", False
        return ("gone" if found == "waits" else ""), can_ask
    if found == "waits" and facts.get("state") == "failed":
        return "failed", can_ask
    return ("offer" if can_ask else ""), can_ask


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


def redrawn(record: dict) -> dict:
    """The record of a drawing that is to be made again: no approval, and no
    mock page, which belongs to this drawing and not to the next."""
    return {key: value for key, value in unapproved(record).items() if key != "mock"}


def unasked(record: dict) -> dict:
    """The record without a mock page that was not made: a request, or the
    news that it failed. One that was made stays with its drawing."""
    if mock_of({"wireframe": record}).get("state") == "made":
        return record
    return {key: value for key, value in record.items() if key != "mock"}


def _notes(record, key) -> list:
    """The well-formed notes of `asked` or `later`, as they are stored."""
    found = record.get(key) if isinstance(record, dict) else None
    return [note for note in found if isinstance(note, dict) and isinstance(note.get("at"), str)
            and isinstance(note.get("text"), str)] if isinstance(found, list) else []


def operator_notes(obj) -> list:
    """What the operator wrote after they approved the drawing, oldest first:
    the texts of _later_notes. The build and the review get them: they are
    later than the drawing and win where they differ, through every later
    return (`rework` keeps the latest return only)."""
    return [note["text"] for note in _later_notes(obj)]


def _later_notes(obj) -> list:
    """The notes of the operator's send-backs, each with `at` and `text`,
    oldest first.

    A row that had no room for the notes (factory_merge.send_back) holds
    none of them. The newest is then read from the return itself, while that
    is the operator's and not older than the approval, which would be the
    newer word."""
    record = drawing(obj)
    notes = _notes(record, "later")
    rework = obj.get("rework") if record is not None else None
    if notes or not isinstance(rework, dict) or rework.get("from") != "operator":
        return notes
    text, sent = rework.get("evidence"), rework.get("at")
    since = record["approved"].get("at") if approved(obj) is not None else None
    if not (isinstance(text, str) and text.strip()):
        return []
    if isinstance(since, str) and isinstance(sent, str) and sent < since:
        return []
    return [{"at": sent if isinstance(sent, str) else "", "text": text}]


def kept_note(obj, text, now):
    """The row's record with `text`, the note of a send-back, as the newest
    of `later` (the last core.DRAWING_LATER_MAX), a copy. None when there is
    nothing for a note to be later than: no drawing, or one nobody approved
    beside which no note is kept. One whose approval was lost still holds
    the notes of before, and without the newest a later build would follow
    an old one as the last word."""
    record = drawing(obj)
    kept = _notes(record, "later")
    if approved(obj) is None and not kept:
        return None
    return dict(record, later=(kept + [{"at": store.iso(now), "text": text}]
                               )[-core.DRAWING_LATER_MAX:])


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


def paused_text(item_id, path="<path>", mock=False) -> str:
    """The sentence on an item that waits for a drawing, or with `mock` for a
    mock page, that nobody makes because drawings are switched off, with the
    way on. `path` is the backlog's as it is typed: the command line gives
    its own, the tab shows "<path>"."""
    if mock:
        return asks.mock_paused(item_id, path)
    shown = store.one_line(item_id if isinstance(item_id, str) else str(item_id), 1000)
    return (f"{shown} waits for a drawing, but drawings are switched off "
            "(stages.wireframe.mode); switch them on, or go on without one: "
            f"factory set-stage {path} {shlex.quote(shown)} build")


# ---- the operator

def _acting(backlog_path, item_id, via, since) -> tuple:
    """(path, config, data, item, a copy of its factory object) of an item
    whose drawing waits for the operator. Refused, before anything is
    written: an item that moved since the operator saw it (intake.Changed,
    409 in the tab), one that is closed, one with no drawing or an approved
    one, one not at decide, and one with a suggestion or a question that
    comes first; and last a damaged file (decisions.refuse_damaged). What a
    refusal says of the row is one plain line.
    The mode of the stage has no say: a drawing that waits is answered in any
    mode."""
    from factory_intake import Changed      # here: factory_intake imports this module's callers
    if via not in core.DRAWING_VIA:
        raise core.BacklogError("via must be one of " + ", ".join(core.DRAWING_VIA))
    if since is not None and not isinstance(since, str):
        raise core.BacklogError("since must be a string")
    path = Path(backlog_path).resolve()
    cfg = store.load_config(path)
    data = core.load(path)
    item = core.get_item(data, item_id)
    obj = item.get("factory")
    if not (isinstance(obj, dict) and obj):
        raise core.BacklogError(f"{item_id} is not in the factory")
    at = asks.stage_name(obj.get("stage"))
    if since is not None and since != obj.get("stageSince"):
        raise Changed(f"{item_id} changed since you looked (it is now at "
                      f"{asks.stage_since(obj)}); look at the drawing again before you answer")
    if item.get("status") in decisions.CLOSED:
        raise core.BacklogError(f"{item_id} is already {item['status']}: its drawing is no "
                                "longer asked about")
    found = state(obj)
    if found == "":
        raise core.BacklogError(f"{item_id} has no drawing")
    if found == "approved":
        raise core.BacklogError(f"the drawing of {item_id} was approved already")
    if found == "mock":
        shown = store.one_line(str(item_id), 1000)
        raise core.BacklogError(asks.MOCK_REFUSED["waits"].format(item=shown,
                                                                  typed=shlex.quote(shown)))
    if found == "elsewhere":
        raise core.BacklogError(f"{item_id} is at {at}: a drawing is approved or changed only "
                                "while the item waits for you")
    if found == "review":
        raise core.BacklogError(f"{item_id} has a suggestion that waits for you: settle it first")
    if found == "open":
        raise core.BacklogError(f"{item_id} has an open question: answer it first")
    decisions.refuse_damaged(data, item_id)
    return path, cfg, data, item, copy.deepcopy(obj)


def _saved(path, data, item, obj, now, summary, kind) -> dict:
    """Write the row once, with the brief's sections when it goes to build,
    and say what was done. The caller holds core.write_lock, commits `line`
    and writes the events. No event holds the drawing's text or a note."""
    item_id = item["id"]
    if obj["stage"] == "build":
        edits = decisions.brief_edit(dict(item, factory=obj), store.iso(now)[:10])
        if edits:
            core.edit_item(data, item_id, **edits)
    core.set_factory(data, item_id, obj)
    core.save(path, data)
    return {"item": item_id, "stage": obj["stage"], "summary": summary,
            "line": f"factory: {item_id} {summary}",
            "events": [[kind, {"item": item_id, "round": obj["wireframe"].get("round")}],
                       ["stage-advanced", {"item": item_id, "stage": "decide",
                                           "to": obj["stage"]}]]}


def approve(backlog_path, item_id, now, via, since=None) -> dict:
    """The operator approves the drawing they saw: the build starts from it.
    The item goes straight to build and not through decisions.ready_to_leave:
    nothing is open and no review waits (_acting), and an item that came here
    from triage has no questions record and no confirmation to ask for. The
    notes of earlier send-backs (`later`) go: the approval is the newer word.
    Returns {item, stage, summary, line, events}."""
    from factory import _entered            # here: factory.py imports this module
    path, cfg, data, item, obj = _acting(backlog_path, item_id, via, since)
    record = {key: value for key, value in unasked(obj["wireframe"]).items() if key != "later"}
    record["approved"] = {"at": store.iso(now), "via": via}
    obj = _entered(obj, "build", {"wireframe": record}, now)
    return _saved(path, data, item, obj, now, "the drawing is approved, now at build",
                  "wireframe-approved")


def ask_change(backlog_path, item_id, text, now, via, since=None) -> dict:
    """The operator asks for changes: the note is kept with the last
    core.DRAWING_NOTES_MAX and the item goes to `wireframe` for a new
    drawing. There is no limit on redraws: each is the operator's own act.
    Returns as approve does."""
    from factory import _entered            # here: factory.py imports this module
    text = stages.operator_line("note", text, core.DRAWING_NOTE_MAX)
    path, cfg, data, item, obj = _acting(backlog_path, item_id, via, since)
    record = redrawn(obj["wireframe"])
    record["asked"] = (_notes(record, "asked")
                       + [{"at": store.iso(now), "text": text, "via": via}]
                       )[-core.DRAWING_NOTES_MAX:]
    obj = _entered(obj, "wireframe", {"wireframe": record}, now)
    after = ("a new drawing comes before the build" if store.drawings_on(cfg)
             else where("wireframe", cfg))
    return _saved(path, data, item, obj, now, f"changes asked for, {after}",
                  "wireframe-change-asked")


def ask_mock(backlog_path, item_id, now, via, since=None) -> dict:
    """The operator asks to see a mock page of the drawing that waits. The
    item goes to `wireframe` with the drawing as it is, and comes back to
    decide when the page is made or could not be made: nothing is approved
    and nothing about the drawing changes. Refused, with nothing moved, while
    drawings are switched off (nobody would make it) and while there is a
    page to open. Returns as approve does."""
    from factory import _entered            # here: factory.py imports this module
    path, cfg, data, item, obj = _acting(backlog_path, item_id, via, since)
    if not store.drawings_on(cfg):
        raise core.BacklogError(asks.MOCK_REFUSED["off"])
    if factory_mock.read(path, item) is not None:
        raise core.BacklogError(asks.MOCK_REFUSED["there"].format(item=item_id))
    record = dict(obj["wireframe"], mock={"state": "asked", "at": store.iso(now)})
    obj = _entered(obj, "wireframe", {"wireframe": record}, now)
    return _saved(path, data, item, obj, now,
                  "a mock page is asked for, the drawing comes back to you with it",
                  "wireframe-mock-asked")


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
    notes = sorted(_notes(old, "asked") + _later_notes(obj), key=lambda note: note["at"])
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
        **factory_steps.told({}, item),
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


ANSWER_ROOM = 2560
"""Bytes of the row's bound (core.FACTORY_MAX_BYTES) a drawing must leave free
for the operator's answer to it: an approval, or a note on what to change. A
drawing nobody could answer would hold its item until somebody took it out by
hand. Every allowed answer fits: no character of a note takes more than four
bytes as JSON (a quote and a backslash take two, a control character is
refused), so the longest note, core.DRAWING_NOTE_MAX characters, is 2,000
bytes, and the rest is for the fields around it."""


TOO_FULL = ("the drawing is too large for this item's record: it leaves no room for the answer "
            "to it. A smaller drawing would fit.")
"""Why a drawing was not kept: the run's next try reads it, and so does the
operator when the item stops."""


def _fits(obj, record, now) -> bool:
    """Whether the row, with this drawing on it and the item at decide, stays
    ANSWER_ROOM below core.FACTORY_MAX_BYTES, measured as core measures it."""
    from factory import _entered            # here: factory.py imports this module
    text = json.dumps(_entered(obj, "decide", {"wireframe": record}, now),
                      separators=(",", ":"), ensure_ascii=False)
    return len(store.plain_text(text).encode("utf-8")) <= core.FACTORY_MAX_BYTES - ANSWER_ROOM


def wireframe_next(item, result, ctx) -> dict:
    """The drawing on the row, from a result that passed wireframe_validate,
    and the item at decide, where it waits for the operator. The notes they
    gave stay; `round` is one more than the drawing before. Nothing here
    approves anything, whatever the result says. A row that would have no
    room left for the operator's answer (_fits) is a core.BacklogError, so an
    ordinary failed attempt. Runs inside core.write_lock: no git, no lock, no
    slow work."""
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
    if not _fits(item.get("factory") or {}, record, ctx["now"]):
        raise core.BacklogError(TOO_FULL)
    return {"stage": "decide", "factory": {"wireframe": record},
            "event": ["wireframe-drawn", {"run": ctx["run"], "round": record["round"],
                                          "screens": len(record["screens"])}]}


# ---- the mock page

MOCK_SCHEMA = {"type": "object", "required": ["page"], "properties": {"page": {"type": "string"}}}
"""No limit and no additionalProperties: the CLI enforces what a schema says
and the run can then end with no result. factory_mock.checked holds the page
to its size."""
MOCK_CHANGED = "the item changed while this run was going, so its result was not used"


def mock_input(item, cfg, data, backlog_path) -> dict:
    """What the run that makes a mock page reads, as input.json: the item, the
    answers and assumptions, the drawing it shows, the profile path (None
    when missing), and on a retry the previous problem."""
    obj = item.get("factory") or {}
    profile = stages.project_root(backlog_path) / stages.PROFILE
    return dict({
        "item": triage.groomed_item(item),
        **decisions.given(obj),
        "drawing": _fields(drawing(obj) or {}),
        "profilePath": str(profile) if profile.is_file() else None,
    }, **stages.previous_problem(item))


def mock_prompt() -> str:
    """The prompt with the lists the check goes by, so the two cannot differ."""
    text = stages.prompt("mock")
    for mark, words in (
            ("{elements}", sorted(factory_mock.ELEMENTS)),
            ("{shapes}", sorted(factory_mock.SHAPES)),
            ("{inputs}", sorted(factory_mock.INPUT_TYPES)),
            ("{rules}", [f"@{name}" for name in factory_mock.AT_RULES]),
            ("{functions}", sorted(factory_mock.FUNCTIONS - {"url", *factory_mock.AT_RULES}))):
        text = text.replace(mark, ", ".join(f"`{word}`" for word in words))
    return text.replace("{bytes}", f"{factory_mock.PAGE_MAX:,}")


def mock_validate(result, ctx) -> list:
    """Problems with the page, none of which repeats it. One without any is
    written again by the check and kept in the run's own folder: here and not
    in next, which runs while the editor waits on the lock."""
    page, problems = factory_mock.checked(result.get("page") if isinstance(result, dict) else None)
    if problems:
        return ["the mock page was not used: " + problem for problem in problems]
    factory_mock.keep(ctx["backlog_path"], ctx["run"], page)
    return []


def _mocked(record, now, **facts) -> dict:
    """The drawing as it was, with what became of its mock page."""
    return {"wireframe": dict(copy.deepcopy(record), mock=dict(facts, at=store.iso(now)))}


def mock_next(item, ctx) -> dict:
    """The item back at decide with its drawing as it was, and which run made
    the page. Nothing here approves anything."""
    record = drawing(item.get("factory"))
    return {"stage": "decide",
            "factory": _mocked(record, ctx["now"], state="made", run=ctx["run"]),
            "event": ["wireframe-mock-made", {"run": ctx["run"], "round": record.get("round")}]}


def _gave_up(item, now):
    """A mock page that could not be made costs nothing: the item goes back to
    decide with its drawing, and the card says so. None for a drawing that
    could not be made: that item is parked."""
    obj = item.get("factory")
    if not mock_asked(obj):
        return None
    record = drawing(obj)
    return {"stage": "decide", "factory": _mocked(record, now, state="failed"),
            "event": ["wireframe-mock-failed", {"round": record.get("round")}]}


# ---- the stage: one entry for both runs. The row says which one it is.

def _input(item, cfg, data, ctx) -> dict:
    make = mock_input if mock_asked(item.get("factory")) else wireframe_input
    return make(item, cfg, data, ctx["backlog_path"])


def _spec(item, cfg, result_path, ctx) -> dict:
    text, schema = ((mock_prompt(), MOCK_SCHEMA) if mock_asked(item.get("factory"))
                    else (stages.voiced("wireframe", store.steps_on(cfg)), WIREFRAME_SCHEMA))
    text = text.replace("{input}", str(Path(result_path).parent / "input.json"))
    return stages.stage_spec(cfg, "wireframe", text, jsonSchema=schema)


def _validate(result, item, ctx) -> list:
    """`item` is the row the run was started for."""
    return (mock_validate(result, ctx) if mock_asked(item.get("factory"))
            else wireframe_validate(result, item, ctx["root"]))


def _next(item, result, ctx) -> dict:
    """`item` is the row as it is now. A result of the other kind means that
    the operator took the item away and asked for something else meanwhile."""
    asked = mock_asked(item.get("factory"))
    if asked != ("page" in result):
        raise core.BacklogError(MOCK_CHANGED)
    return mock_next(item, ctx) if asked else wireframe_next(item, result, ctx)


stages.STAGES["wireframe"] = {
    "context": True,
    "input": _input,
    "spec": _spec,
    "result": "structured",
    "verbatim": ("page",),              # a mock page's HTML
    "validate": _validate,
    "next": _next,
    "gaveUp": _gave_up,
}
