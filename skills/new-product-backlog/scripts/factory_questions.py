# skills/new-product-backlog/scripts/factory_questions.py
"""The questions stage: the first of the two decision runs. Pure stdlib.

A read-only run lists the design questions a careful builder would have to
settle for an item routed needs-decisions. Each is an entry: open (with
options and a recommendation), an assumption (the same, plus a reason), or
answered (with a source code can check: a file, a commit, an item or a
precedent). Code checks every entry and every source; nothing the run says
is trusted. The entries go on the row as factory.questions, and the item
moves on to screen, the second run.

Registered as factory_stages.STAGES["questions"] when this module is loaded,
which factory_stages does at its end, after factory_triage. This module must
not import factory.py. At load it uses only factory_stages.STAGES;
everything else is used at call time.
"""
from __future__ import annotations

import copy
from pathlib import Path

import core
import factory_precedents as precedents
import factory_stages as stages
import factory_store as store
import factory_triage as triage
import prioritize

PRECEDENTS_MAX = 200            # precedents given to the run, newest first
FENCE = "```"
TRIAGE_KEYS = ("scores", "reasons", "questions", "couldNotCheck", "taskType", "complexity")
PRECEDENT_KEYS = ("id", "question", "answer", "note", "item")
CHOICE_KINDS = ("open", "assumption")      # carry options, a recommendation and a why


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
                },
            },
        },
    },
}
"""The questions result, as the run's --json-schema. Every limit, and every
rule a schema cannot say, is checked again in questions_validate."""

ENTRY_FIELDS = tuple(QUESTIONS_SCHEMA["properties"]["entries"]["items"]["properties"])


# ---- the input

def _door(item: dict, cfg: dict):
    """The door recorded on the triage record, else today's check, else None."""
    return triage._recorded_door(item.get("factory") or {}) or triage.item_door(item, cfg)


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
    try:
        doc = precedents.load(backlog_path)
    except core.BacklogError:
        payload["precedentsUnreadable"] = True
    else:
        payload["precedents"] = [{key: entry.get(key) for key in PRECEDENT_KEYS}
                                 for entry in precedents.in_force(doc)[:PRECEDENTS_MAX]]
    if (root / stages.PROFILE).is_file():
        payload["profilePath"] = str(root / stages.PROFILE)
    goals = prioritize.goals_path(backlog_path)
    if goals.is_file():
        payload["goalsPath"] = str(goals)
    payload.update(stages.previous_problem(item))
    return payload


# ---- the checks

def _line_problem(value, most: int, label: str):
    """Why `value` is not one line of 1 to `most` characters with no code
    fence, or None. Such a text may leave the computer."""
    if not (isinstance(value, str) and value.strip()):
        return f"{label}: must be a non-empty text"
    if len(value) > most:
        return f"{label}: must be at most {most} characters, not {len(value)}"
    if "\n" in value or "\r" in value:
        return f"{label}: must be a single line"
    if FENCE in value:
        return f"{label}: must not contain a code fence ({FENCE})"
    return None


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
            return f"{label}: precedent {ref} is not in the precedents file"
        if entry.get("retiredAt"):
            return f"{label}: precedent {ref} is retired"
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
        found = stages._path_problem(root, ref, where, must_exist=True)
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
        return [f"{label}: unknown field(s): " + ", ".join(unknown)]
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
    real. A git that fails makes a problem, never a raise."""
    if not isinstance(result, dict):
        return ["the result must be an object"]
    problems = []
    unknown = sorted(str(k) for k in result if k not in QUESTIONS_SCHEMA["properties"])
    if unknown:
        problems.append("unknown field(s): " + ", ".join(unknown))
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

def _cites_precedent(entry: dict) -> bool:
    return (entry["kind"] == "answered"
            and (entry.get("source") or {}).get("kind") == "precedent")


def questions_next(item, result, ctx) -> dict:
    """The questions record and the move to screen, from a result that
    passed questions_validate. A file source is stored as the path the
    validator checked. Runs inside core.write_lock: no git, no lock, no
    slow work."""
    entries = copy.deepcopy(result["entries"])
    for entry in entries:
        source = entry.get("source")
        if isinstance(source, dict) and source.get("kind") == "file":
            source["ref"] = stages.clean_path(source["ref"])
    counts = {kind: sum(1 for e in entries if e["kind"] == kind) for kind in core.ENTRY_KINDS}
    if not (counts["open"] or counts["assumption"] or any(map(_cites_precedent, entries))):
        # Nothing to screen: Task 4 places such entries with no screen run.
        raise core.BacklogError("screening is not built yet")
    record = {"at": store.iso(ctx["now"]), "run": ctx["run"], "entries": entries}
    return {"stage": "screen", "factory": {"questions": record},
            "event": ["questions-listed", {"run": ctx["run"], "entries": len(entries),
                                           "open": counts["open"],
                                           "assumed": counts["assumption"],
                                           "answered": counts["answered"]}]}


def _questions_spec(item, cfg, result_path) -> dict:
    text = stages.prompt("questions").replace("{input}",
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
