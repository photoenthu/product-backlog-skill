# skills/new-product-backlog/scripts/factory_questions.py
"""The questions and screen stages: the two decision runs. Pure stdlib.

A read-only run lists the design questions a careful builder would have to
settle for an item routed needs-decisions. Each is an entry: open (with
options and a recommendation), an assumption (the same, plus a reason), or
answered (with a source code can check: a file, a commit, an item or a
precedent). Code checks every entry and every source; nothing the run says
is trusted. The entries go on the row as factory.questions, and the item
moves on to screen, the second run.

The operator reads the entries' texts, so the run writes them in everyday
words (factory_prompts/voice.md) and puts the exact names in `detail`. It
also writes `says` and `notice`, for the entries that become assumptions.
These three are words, never a reason to refuse a run: questions_validate is
silent about them and questions_next leaves out what is not well-formed,
after reading a detail it leaves out for a door word.

The screen run sees the item and the entries, and nothing of how they were
arrived at. It gives one verdict per open entry, per assumption and per
entry answered by a precedent: ask, assume, answered (with one of the
entry's options and a source) or drop. Code checks every verdict and every
source, then factory_decisions builds the decisions and the assumptions
from the first run's texts and places the item. When no entry needs a
verdict there is no second run: questions_next places the item itself.

Registered as factory_stages.STAGES["questions"] and STAGES["screen"] when
this module is loaded, which factory_stages does at its end, after
factory_triage. This module must not import factory.py. At load it uses
only core and factory_stages.STAGES; everything else, factory_decisions
included, is used at call time.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import core
import factory_asks as asks
import factory_decisions as decisions
import factory_doors as doors
import factory_precedents as precedents
import factory_stages as stages
import factory_steps
import factory_store as store
import factory_triage as triage
import prioritize

PRECEDENTS_MAX = 200            # precedents given to the run, newest first
TRIAGE_KEYS = ("scores", "reasons", "questions", "couldNotCheck", "taskType", "complexity")
PRECEDENT_KEYS = ("id", "question", "answer", "note", "item")
CHOICE_KINDS = ("open", "assumption")      # carry options, a recommendation and a why
DETAIL_ROOM = 4 * 1024
"""Bytes of the row's bound (core.FACTORY_MAX_BYTES) the questions record must
leave free while it holds a `detail`, `says` or `notice`: the screen turns
the entries into decisions, which hold a door, two times and a precedent
more. A run that fits the row without those three must not fail for them."""


def _text(most: int) -> dict:
    return {"type": "string", "minLength": 1, "maxLength": most}


_KEY = {"type": "string", "enum": list(core.OPTION_KEYS)}

QUESTIONS_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["entries"],
    "properties": {
        "entries": {
            "type": "array",
            "maxItems": core.ENTRIES_MAX,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "question", "kind"],
                "properties": {
                    "id": {"type": "string", "pattern": r"^E([1-9]|1[0-2])$"},
                    "question": _text(core.QUESTION_MAX),
                    "kind": {"type": "string", "enum": list(core.ENTRY_KINDS)},
                    "why": _text(core.CONTEXT_MAX),
                    "options": {
                        "type": "array",
                        "minItems": 2,
                        "maxItems": len(core.OPTION_KEYS),
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["key", "label", "leadsTo"],
                            "properties": {
                                "key": _KEY,
                                "label": _text(core.LABEL_MAX),
                                "leadsTo": _text(core.LEADS_TO_MAX),
                            },
                        },
                    },
                    "recommended": _KEY,
                    "answer": _text(core.ENTRY_ANSWER_MAX),
                    "source": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["kind", "ref"],
                        "properties": {
                            "kind": {"type": "string", "enum": list(core.SOURCE_KINDS)},
                            "ref": _text(stages.REF_MAX),
                        },
                    },
                    "irreversible": {"type": "boolean"},
                    "detail": {"type": "string"},
                    "says": {"type": "string"},
                    "notice": {"type": "string"},
                },
            },
        },
    },
}
"""The questions result, as the run's --json-schema. Every limit, and every
rule a schema cannot say, is checked again in questions_validate. The last
three fields hold a type and no limit: the CLI refuses a result that breaks
a limit of its schema, and a run that was paid for is not lost over a
sentence. The prompt names their limits and factory_asks.kept_entry holds
them."""

ENTRY_FIELDS = tuple(QUESTIONS_SCHEMA["properties"]["entries"]["items"]["properties"])


# ---- the input

def _door(item: dict, cfg: dict):
    """The door recorded on the triage record, else today's check, else None."""
    return triage._recorded_door(item.get("factory") or {}) or triage.item_door(item, cfg)


def _precedents_payload(backlog_path) -> dict:
    """{"precedents": the precedents in force, newest first, at most
    PRECEDENTS_MAX, each cut to PRECEDENT_KEYS}, or, when the file cannot be
    read, no precedents and "precedentsUnreadable": true."""
    try:
        doc = precedents.load(backlog_path)
    except core.BacklogError:
        return {"precedents": [], "precedentsUnreadable": True}
    return {"precedents": [{key: entry.get(key) for key in PRECEDENT_KEYS}
                           for entry in precedents.in_force(doc)[:PRECEDENTS_MAX]]}


def _precedents_doc(backlog_path) -> dict:
    """The precedents document; an unreadable file is an empty one, so no
    precedent is in force and a run is never failed for it."""
    try:
        return precedents.load(backlog_path)
    except core.BacklogError:
        return {"version": precedents.VERSION, "counter": 0, "precedents": []}


def questions_input(item, cfg, data, backlog_path) -> dict:
    """What the questions run reads, as input.json: the item as groomed, the
    triage record's findings, the door, the precedents in force (newest
    first, at most PRECEDENTS_MAX, each cut to PRECEDENT_KEYS), the profile
    and goals paths (None when missing), and on a retry the previous
    problem. A precedents file that cannot be read gives no precedents and
    "precedentsUnreadable": true. Writes nothing."""
    root = stages.project_root(backlog_path)
    record = (item.get("factory") or {}).get("triage")
    record = record if isinstance(record, dict) else {}
    payload = {
        "item": triage.groomed_item(item),
        "triage": {key: copy.deepcopy(record.get(key)) for key in TRIAGE_KEYS},
        "door": _door(item, cfg),
        "precedents": [],
        "profilePath": None,
        "goalsPath": None,
    }
    payload.update(_precedents_payload(backlog_path))
    if (root / stages.PROFILE).is_file():
        payload["profilePath"] = str(root / stages.PROFILE)
    goals = prioritize.goals_path(backlog_path)
    if goals.is_file():
        payload["goalsPath"] = str(goals)
    payload.update(stages.previous_problem(item))
    return factory_steps.told(payload, item)


# ---- the checks

def _line_problem(value, most: int, label: str):
    """Why `value` is not one plain line (stages.plain_line_problem) of 1 to
    `most` characters, or None. Such a text may leave the computer."""
    if not (isinstance(value, str) and value.strip()):
        return f"{label}: must be a non-empty text"
    if len(value) > most:
        return f"{label}: must be at most {most} characters, not {len(value)}"
    found = stages.plain_line_problem(value)
    return f"{label}: {found}" if found else None


def _options_problems(entry: dict, label: str) -> list:
    """Two to four options, keyed a, b, ... in order, each a label and what it
    leads to, and a recommendation that is one of them."""
    opts = entry.get("options")
    if not (isinstance(opts, list) and 2 <= len(opts) <= len(core.OPTION_KEYS)):
        return [f"{label}.options: must be 2 to {len(core.OPTION_KEYS)} options"]
    problems = []
    for n, option in enumerate(opts):
        where = f"{label}.options[{n}]"
        if not (isinstance(option, dict) and set(option) == {"key", "label", "leadsTo"}):
            problems.append(f"{where}: must have exactly key, label and leadsTo")
            continue
        for key, most in (("label", core.LABEL_MAX), ("leadsTo", core.LEADS_TO_MAX)):
            found = _line_problem(option[key], most, f"{where}.{key}")
            if found:
                problems.append(found)
    if problems:
        return problems
    wanted = list(core.OPTION_KEYS[:len(opts)])
    if [option["key"] for option in opts] != wanted:
        return [f"{label}.options: keys must be {', '.join(wanted)} in that order"]
    if entry.get("recommended") not in wanted:
        return [f"{label}.recommended: must be one of {', '.join(wanted)}"]
    return []


class _Precedents:
    """The precedents file, read once per validation and only when an entry
    cites one."""

    def __init__(self, backlog_path):
        self.backlog_path = backlog_path
        self.doc = None
        self.unreadable = False

    def problem(self, ref, label: str):
        if self.doc is None and not self.unreadable:
            try:
                self.doc = precedents.load(self.backlog_path)
            except core.BacklogError:
                self.unreadable = True
        if self.unreadable:
            return f"{label}: the precedents file cannot be read"
        entry = precedents.get(self.doc, ref) if isinstance(ref, str) else None
        if entry is None:
            return f"{label}: precedent {ref!r} is not in the precedents file"
        if entry.get("retiredAt"):
            return f"{label}: precedent {ref} is retired"      # a real id: D-NNN
        return None


def _source_problems(source, root, ids, cited: _Precedents, label: str) -> list:
    """The source's shape, then that what it names exists: a file inside the
    repository, a commit on the current branch, an item in the backlog, a
    precedent in force. Git runs with an argument list and a time limit."""
    if not (isinstance(source, dict) and set(source) == {"kind", "ref"}):
        return [f"{label}: must have exactly kind and ref"]
    kind, ref = source["kind"], source["ref"]
    if kind not in core.SOURCE_KINDS:
        return [f"{label}.kind: must be one of {', '.join(core.SOURCE_KINDS)}"]
    where = f"{label}.ref"
    if not (isinstance(ref, str) and ref.strip() and len(ref) <= stages.REF_MAX):
        return [f"{where}: must be a non-empty text of at most {stages.REF_MAX} characters"]
    if kind == "file":
        found = stages._path_problem(root, ref, where, must_exist=True, must_be_file=True)
    elif kind == "commit":
        found = stages._commit_problem(root, ref, where) or stages._branch_problem(root, ref,
                                                                                  where)
    elif kind == "item":
        found = stages._item_problem(ids, ref, where)
    else:
        found = cited.problem(ref, where)
    return [found] if found else []


def _entry_problems(entry, n: int, root, ids, cited: _Precedents) -> list:
    label = f"entries[{n}]"
    if not isinstance(entry, dict):
        return [f"{label}: must be an object"]
    unknown = sorted(str(k) for k in entry if k not in ENTRY_FIELDS)
    if unknown:
        return [f"{label}: unknown field(s): " + ", ".join(map(repr, unknown))]
    problems = []
    if entry.get("id") != f"E{n + 1}":
        problems.append(f"{label}.id: must be E{n + 1} (ids are E1, E2, ... in order)")
    found = _line_problem(entry.get("question"), core.QUESTION_MAX, f"{label}.question")
    if found:
        problems.append(found)
    for key, most in (("why", core.CONTEXT_MAX), ("answer", core.ENTRY_ANSWER_MAX)):
        if key in entry:
            found = _line_problem(entry[key], most, f"{label}.{key}")
            if found:
                problems.append(found)
    if "irreversible" in entry and not isinstance(entry["irreversible"], bool):
        problems.append(f"{label}.irreversible: must be true or false")
    kind = entry.get("kind")
    if kind in CHOICE_KINDS:
        problems.extend(_options_problems(entry, label))
        if "why" not in entry:
            problems.append(f"{label}.why: required")
        for key in ("answer", "source"):
            if key in entry:
                problems.append(f"{label}.{key}: not allowed for kind {kind}")
    elif kind == "answered":
        for key in ("answer", "source"):
            if key not in entry:
                problems.append(f"{label}.{key}: required")
        if "source" in entry:
            problems.extend(_source_problems(entry["source"], root, ids, cited,
                                             f"{label}.source"))
        source = entry.get("source")
        source_kind = source.get("kind") if isinstance(source, dict) else None
        if source_kind == "precedent":
            problems.extend(_options_problems(entry, label))
        elif source_kind in core.SOURCE_KINDS:
            for key in ("options", "recommended"):
                if key in entry:
                    problems.append(f"{label}.{key}: not allowed for an answer from a "
                                    f"{source_kind}")
    else:
        problems.append(f"{label}.kind: must be one of {', '.join(core.ENTRY_KINDS)}")
    return problems


def questions_validate(result, item, data, root, backlog_path) -> list:
    """Problems with a questions result, checked against the backlog, the
    repository at `root` and the precedents file, whatever the schema said:
    no unknown key, at most core.ENTRIES_MAX entries with ids E1, E2, ... in
    order, every text within its limit, on one line and without a code
    fence, the options and the source each kind requires, and every source
    real. `detail`, `says` and `notice` are never a problem, whatever they
    hold: questions_next leaves out what is not well-formed. A git that fails
    makes a problem, never a raise."""
    if not isinstance(result, dict):
        return ["the result must be an object"]
    problems = []
    unknown = sorted(str(k) for k in result if k not in QUESTIONS_SCHEMA["properties"])
    if unknown:
        problems.append("unknown field(s): " + ", ".join(map(repr, unknown)))
    if "entries" not in result:
        return problems + ["entries: required"]
    entries = result["entries"]
    if not isinstance(entries, list):
        return problems + ["entries: must be a list"]
    if len(entries) > core.ENTRIES_MAX:
        problems.append(f"entries: at most {core.ENTRIES_MAX} entries, not {len(entries)}")
    ids = {other.get("id"): other for other in data["items"]}
    cited = _Precedents(backlog_path)
    for n, entry in enumerate(entries):
        problems.extend(_entry_problems(entry, n, root, ids, cited))
    return problems


# ---- the handler

def _fits(item, record) -> bool:
    """Whether the item's factory object with this questions `record` stays
    DETAIL_ROOM below core.FACTORY_MAX_BYTES, measured as core measures it."""
    obj = dict(item.get("factory") or {}, questions=record)
    text = json.dumps(obj, separators=(",", ":"), ensure_ascii=False)
    return len(store.plain_text(text).encode("utf-8")) <= core.FACTORY_MAX_BYTES - DETAIL_ROOM


def _stored_entries(item, record, cfg) -> tuple:
    """(the entries of `record` as they are stored, how many parts were left
    out). First each `detail`, `says` and `notice` that is not well-formed
    (factory_asks.kept_entry). Then, when the row would not fit with them,
    every `detail`, and when that is not enough every `says` and `notice`.

    A `detail` that is left out is read for a door word first, and a match
    makes the entry irreversible (its decision is then a one-way door):
    leaving out the one text that names the door must not take it away."""
    door_list = doors.active(cfg)

    def without(entry, parts):
        left = {key: value for key, value in entry.items() if key not in parts}
        if "detail" in parts and doors.word_match(entry.get("detail"), door_list):
            left["irreversible"] = True
        return left

    entries, dropped = [], 0
    for entry in record["entries"]:
        parts = asks.kept_entry(entry)[1]
        entries.append(without(entry, parts))
        dropped += len(parts)
    for parts in (("detail",), asks.ENTRY_PARTS):
        if _fits(item, dict(record, entries=entries)):
            break
        dropped += sum(1 for entry in entries for part in parts if part in entry)
        entries = [without(entry, parts) for entry in entries]
    return entries, dropped


def questions_next(item, result, ctx) -> dict:
    """The questions record and the move to screen, from a result that
    passed questions_validate. A file source is stored as the path the
    validator checked, and of `detail`, `says` and `notice` what is well-formed
    and fits the row (_stored_entries); the event's "dropped" says how many of
    them were left out, when any was. When no entry needs a verdict there is nothing to
    screen: the item is placed at once, as after a screen with no verdicts.
    Either way a drawing made for the earlier questions is cleared.
    Runs inside core.write_lock: no git, no lock, no slow work (the
    precedents file is read when the item is placed at once)."""
    entries = copy.deepcopy(result["entries"])
    for entry in entries:
        source = entry.get("source")
        if isinstance(source, dict) and source.get("kind") == "file":
            source["ref"] = stages.clean_path(source["ref"])
    counts = {kind: sum(1 for e in entries if e["kind"] == kind) for kind in core.ENTRY_KINDS}
    record = {"at": store.iso(ctx["now"]), "run": ctx["run"], "entries": entries}
    listed = ["questions-listed", {"run": ctx["run"], "entries": len(entries),
                                   "open": counts["open"], "assumed": counts["assumption"],
                                   "answered": counts["answered"]}]
    entries, dropped = _stored_entries(item, record, ctx["cfg"])
    record["entries"] = entries
    if dropped:
        listed[1]["dropped"] = dropped
    if any(map(decisions.needs_verdict, entries)):
        import factory_wireframe    # here: factory_stages loads it after this module
        return {"stage": "screen", "factory": {"questions": record, "wireframe": None},
                "event": listed,
                "events": factory_wireframe.dropped(item.get("factory"), "asked-again")}
    view = dict(item, factory=dict(item.get("factory") or {}, questions=record))
    built = decisions.build(entries, [], view, ctx["cfg"],
                            _precedents_doc(ctx["backlog_path"]), ctx["now"])
    placed = decisions.place_after_screen(view, built, ctx["cfg"], ctx["now"], ctx["run"])
    placed["event"] = listed
    return placed


def _questions_spec(item, cfg, result_path, ctx) -> dict:
    text = stages.voiced("questions", store.steps_on(cfg),
                         store.factory_settles(cfg, "questions")).replace("{input}",
                                              str(Path(result_path).parent / "input.json"))
    return stages.stage_spec(cfg, "questions", text, jsonSchema=QUESTIONS_SCHEMA)


stages.STAGES["questions"] = {
    "context": True,
    "input": lambda item, cfg, data, ctx: questions_input(item, cfg, data, ctx["backlog_path"]),
    "spec": _questions_spec,
    "result": "structured",
    "validate": lambda result, item, ctx: questions_validate(result, item, ctx["data"],
                                                             ctx["root"], ctx["backlog_path"]),
    "next": questions_next,
}


# ================================================================ screen ====

SCREEN_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["verdicts"],
    "properties": {
        "verdicts": {
            "type": "array",
            "maxItems": core.ENTRIES_MAX,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "verdict", "reason"],
                "properties": {
                    "id": {"type": "string", "pattern": r"^E([1-9]|1[0-2])$"},
                    "verdict": {"type": "string", "enum": list(core.SCREEN_VERDICTS)},
                    "option": _KEY,
                    "source": copy.deepcopy(QUESTIONS_SCHEMA["properties"]["entries"]["items"]
                                            ["properties"]["source"]),
                    "fits": {"type": "boolean"},
                    "irreversible": {"type": "boolean"},
                    "reason": _text(core.SCREEN_REASON_MAX),
                },
            },
        },
    },
}
"""The screen result, as the run's --json-schema. Every rule, and every rule
a schema cannot say, is checked again in screen_validate."""

VERDICT_FIELDS = tuple(SCREEN_SCHEMA["properties"]["verdicts"]["items"]["properties"])
NO_ENTRIES = "the item has no questions entries to screen"


def _entries(item):
    """The row's questions entries, or None when it has none (a hand edit)."""
    record = (item.get("factory") or {}).get("questions")
    entries = record.get("entries") if isinstance(record, dict) else None
    return entries if isinstance(entries, list) else None


def screen_input(item, cfg, data, backlog_path) -> dict:
    """What the screen run reads, as input.json: the item as groomed, the
    row's entries as they are, the door, the precedents in force (as the
    questions run gets them) and on a retry the previous problem. Nothing of
    how the entries were arrived at. A row without entries raises
    BacklogError, which the engine counts as a failed attempt."""
    entries = _entries(item)
    if entries is None:
        raise core.BacklogError(NO_ENTRIES)
    payload = {"item": triage.groomed_item(item), "entries": copy.deepcopy(entries),
               "door": _door(item, cfg)}
    payload.update(_precedents_payload(backlog_path))
    payload.update(stages.previous_problem(item))
    return factory_steps.told(payload, item)


def _cited_problems(v: dict, entry: dict, label: str) -> list:
    """A verdict on an entry answered by a precedent: answered, with fits,
    and the entry's own option and source if it names them."""
    problems = []
    if v.get("verdict") != "answered":
        problems.append(f"{label}.verdict: must be answered for an entry that cites a "
                        "precedent")
    if not isinstance(v.get("fits"), bool):
        problems.append(f"{label}.fits: must be true or false")
    if "option" in v and v["option"] != entry.get("recommended"):
        problems.append(f"{label}.option: must be the entry's own "
                        f"({entry.get('recommended')}) or left out")
    if "source" in v and v["source"] != entry.get("source"):
        problems.append(f"{label}.source: must be the entry's own or left out")
    return problems


def _choice_problems(v: dict, entry: dict, label: str, root, ids, cited) -> list:
    """A verdict on an open entry or an assumption. Answered names one of the
    entry's options and a real source; no other verdict names either, and
    none says fits."""
    problems = []
    if "fits" in v:
        problems.append(f"{label}.fits: only for an entry that cites a precedent")
    kind = v.get("verdict")
    if kind == "answered":
        keys = [o.get("key") for o in entry.get("options") or [] if isinstance(o, dict)]
        if v.get("option") not in keys:
            problems.append(f"{label}.option: must be one of {', '.join(keys)}")
        if "source" not in v:
            problems.append(f"{label}.source: required")
        else:
            problems.extend(_source_problems(v["source"], root, ids, cited,
                                             f"{label}.source"))
    elif kind in core.SCREEN_VERDICTS:
        for key in ("option", "source"):
            if key in v:
                problems.append(f"{label}.{key}: not allowed for verdict {kind}")
    return problems


def _verdict_problems(v, n: int, needing: dict, seen: set, root, ids, cited) -> list:
    label = f"verdicts[{n}]"
    if not isinstance(v, dict):
        return [f"{label}: must be an object"]
    vid = v.get("id")
    if not (isinstance(vid, str) and vid in needing):
        return [f"{label}.id: {vid!r} is not an entry that needs a verdict"]
    if vid in seen:
        return [f"{label}.id: {vid} has a verdict already"]
    seen.add(vid)
    unknown = sorted(str(k) for k in v if k not in VERDICT_FIELDS)
    if unknown:
        return [f"{label}: unknown field(s): " + ", ".join(map(repr, unknown))]
    problems = []
    if v.get("verdict") not in core.SCREEN_VERDICTS:
        problems.append(f"{label}.verdict: must be one of {', '.join(core.SCREEN_VERDICTS)}")
    found = _line_problem(v.get("reason"), core.SCREEN_REASON_MAX, f"{label}.reason")
    if found:
        problems.append(found)
    if "irreversible" in v and not isinstance(v["irreversible"], bool):
        problems.append(f"{label}.irreversible: must be true or false")
    entry = needing[vid]
    if decisions.cites_precedent(entry):
        problems.extend(_cited_problems(v, entry, label))
    else:
        problems.extend(_choice_problems(v, entry, label, root, ids, cited))
    return problems


def screen_validate(result, item, data, root, backlog_path) -> list:
    """Problems with a screen result, checked against the row's entries, the
    backlog, the repository at `root` and the precedents file: no unknown
    key, exactly one verdict for every entry that needs one and none for any
    other, a reason on one plain line, and for answered one of the entry's
    options and a source that is real (a precedent in force). A verdict on
    an entry answered by a precedent is answered, with fits. A git that
    fails makes a problem, never a raise."""
    if not isinstance(result, dict):
        return ["the result must be an object"]
    problems = []
    unknown = sorted(str(k) for k in result if k not in SCREEN_SCHEMA["properties"])
    if unknown:
        problems.append("unknown field(s): " + ", ".join(map(repr, unknown)))
    if "verdicts" not in result:
        return problems + ["verdicts: required"]
    verdicts = result["verdicts"]
    if not isinstance(verdicts, list):
        return problems + ["verdicts: must be a list"]
    entries = _entries(item)
    if entries is None:
        return problems + [NO_ENTRIES]
    needing = {e["id"]: e for e in entries if isinstance(e, dict) and isinstance(e.get("id"), str)
               and decisions.needs_verdict(e)}
    ids = {other.get("id"): other for other in data["items"]}
    cited, seen = _Precedents(backlog_path), set()
    for n, v in enumerate(verdicts):
        problems.extend(_verdict_problems(v, n, needing, seen, root, ids, cited))
    missing = [eid for eid in needing if eid not in seen]
    if missing:
        problems.append("verdicts: no verdict for " + ", ".join(missing))
    return problems


def screen_next(item, result, ctx) -> dict:
    """The decisions, the assumptions and the item's next stage, from a
    result that passed screen_validate and the entries on the row as it is
    re-read for the write. A precedent retired since the check, or a
    precedents file that cannot be read, suggests and settles nothing.
    Runs inside core.write_lock: no git, no lock, no slow work."""
    entries = _entries(item)
    if entries is None:
        raise core.BacklogError(NO_ENTRIES)
    built = decisions.build(entries, result["verdicts"], item, ctx["cfg"],
                            _precedents_doc(ctx["backlog_path"]), ctx["now"])
    return decisions.place_after_screen(item, built, ctx["cfg"], ctx["now"], ctx["run"],
                                        verdicts=result["verdicts"])


def _screen_spec(item, cfg, result_path, ctx) -> dict:
    text = stages.voiced("screen", store.steps_on(cfg)).replace("{input}",
                                           str(Path(result_path).parent / "input.json"))
    return stages.stage_spec(cfg, "screen", text, jsonSchema=SCREEN_SCHEMA)


stages.STAGES["screen"] = {
    "context": True,
    "input": lambda item, cfg, data, ctx: screen_input(item, cfg, data, ctx["backlog_path"]),
    "spec": _screen_spec,
    "result": "structured",
    "validate": lambda result, item, ctx: screen_validate(result, item, ctx["data"],
                                                          ctx["root"], ctx["backlog_path"]),
    "next": screen_next,
}
