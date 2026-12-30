# skills/new-product-backlog/scripts/factory_stages.py
"""The front half's stages and jobs: the registries the tick runs from, which
of them are switched on, and the run settings they share. Pure stdlib.

The prioritise job is registered here (JOBS["prioritize"]), and so is the
groom stage (STAGES["groom"]) with its guard against grooming an item again
for nothing. The triage stage is factory_triage.py, the questions stage
factory_questions.py, the drawing stage factory_wireframe.py and the build
stage factory_build.py, all loaded at the end of this module, which register
STAGES["triage"], STAGES["questions"] (and "screen"), STAGES["wireframe"] and
STAGES["build"]. The weekly note is a job in factory_note.py, loaded there
too, which registers JOBS["note"]. Each run's instructions are a prompt file in
factory_prompts/ beside this module. This module must not import factory.py:
factory.py imports it.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import subprocess
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

import compat
import core
import factory_asks as asks
import factory_steps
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


ON_ONLY = {"wireframe": store.drawings_on, "note": store.note_on}
"""A stage or job that is off unless the config says "on" in so many words:
its block missing is off too."""


def switched_on(cfg: dict, registry: dict) -> dict:
    """The entries of `registry` whose mode (store.stage_mode: screen follows
    questions) is not off. A name with no entry in cfg["stages"] (a test's
    handler, a later sub-project's stage) is always on, but for those of
    ON_ONLY: each is on only when its own function says so."""
    return {name: entry for name, entry in registry.items()
            if (ON_ONLY[name](cfg) if name in ON_ONLY
                else store.stage_mode(cfg, name) != "off")}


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


INSTRUCTIONS_MARK = "{instructions}"
"""The line of a prompt that stands for what the prompt says about the
project's instruction files. A prompt holds it once for each part of its
section in instructions_<mode>.md, as a whole line."""
SECTION_START = "## "       # a section of instructions_<mode>.md: "## <prompt name>"
VOICE_MARK = "{voice}"
"""The line of a prompt that stands for factory_prompts/voice.md: how to
write to the operator. A prompt whose run writes something the operator
reads holds it, at most once, as a whole line."""


NOTICED_MARK = "{noticed}"
"""The line of a prompt that stands for what the prompt says about work a run
came across and did not do (noticed.md), read as INSTRUCTIONS_MARK is. With
the switch off every such line is taken out and noticed.md is not read."""


STEPS_MARK = "{your steps}"
"""The line of a prompt that stands for what the prompt says about the steps
only the operator can do (your_steps.md), read as NOTICED_MARK is."""


RISK_MARK = "{risk}"
"""The line of a prompt that stands for what the prompt says about rating the
risk of a change (risk.md), read as NOTICED_MARK is."""


SETTLES_MARK = "{settles}"
"""The line of a prompt that stands for what the prompt says where nobody will
answer a question (settles.md), read as NOTICED_MARK is."""


def _switched(name: str, lines: list, mark: str, file: str, on: bool) -> list:
    """`lines` of prompt `name` with the lines that are `mark` replaced by its
    parts of <file>.md, or, with the switch off, taken out: the prompt is then
    what it was before the switch existed, and the file is not read."""
    if on:
        return _put(name, lines, mark, file, _parts(file, mark).get(name, []))
    return [line for line in lines if line != mark]


def _stepped(name: str, lines: list, steps: bool) -> list:
    """`lines` of prompt `name` with the lines that are STEPS_MARK replaced by
    its parts of your_steps.md (`steps`: factory_store.steps_on), else
    taken out."""
    if steps:
        return _put(name, lines, STEPS_MARK, "your_steps",
                    _parts("your_steps", STEPS_MARK, STEP_PROMPTS).get(name, []))
    return [line for line in lines if line != STEPS_MARK]


STEP_PROMPTS = ("groom", "triage", "questions", "screen", "wireframe", "build", "build_full",
                "review")
"""The prompts with a section in your_steps.md. The groom's part has a heading
of its own, so only these names start a section there."""


def instruction_parts(mode: str) -> dict:
    """Prompt name -> the parts of its section in instructions_<mode>.md
    (_parts). ValueError for a mode there is none of."""
    if mode not in store.INSTRUCTION_MODES:
        raise ValueError(f"{mode!r} is not a mode of the instruction files: "
                         + ", ".join(store.INSTRUCTION_MODES))
    return _parts(f"instructions_{mode}", INSTRUCTIONS_MARK)


def _parts(file: str, mark: str, names=None) -> dict:
    """Prompt name -> the parts of its section in <file>.md, each part a list
    of lines, separated by a line that is `mark`.

    A section starts at a line "## <prompt name>" and ends at the next line
    that starts with "## ". Inside it a line that is `mark` and
    nothing else separates one part from the next, so a section always has
    one part more than it has such lines. Every other line belongs to a part,
    a blank one too: the notes file must give back release 0.18.1's prompts
    byte for byte, and a reader that dropped or added a blank line could not.
    With `names` only a line with one of those names starts a section, so a
    part may hold a heading of its own.
    What stands before the first section is for the maintainer and reaches no
    prompt. A name that heads two sections is refused: the second would
    replace the first without a word."""
    lines = prompt(file).split("\n")
    if lines[-1] == "":
        lines.pop()                 # the file's last line end starts no line
    sections: dict = {}
    parts = None
    for line in lines:
        name = line[len(SECTION_START):].strip() if line.startswith(SECTION_START) else None
        if name is not None and (names is None or name in names):
            if name in sections:
                raise ValueError(f"{file}.md has two sections named {name!r}")
            parts = sections[name] = [[]]
        elif parts is None:
            continue
        elif line == mark:
            parts.append([])
        else:
            parts[-1].append(line)
    return sections


def _voiced(name: str, lines: list) -> list:
    """`lines` of prompt `name` with the line that is VOICE_MARK and nothing
    else replaced by the lines of voice.md. Without such a line they are
    returned as they are and voice.md is not read. Two such lines are a
    ValueError: the same page twice in one prompt is a mistake in the
    prompt, and nothing later would notice it."""
    marks = lines.count(VOICE_MARK)
    if not marks:
        return lines
    if marks > 1:
        raise ValueError(f"the prompt {name} holds {marks} {VOICE_MARK} lines: at most one")
    voice = prompt("voice").split("\n")
    if voice[-1] == "":
        voice.pop()                 # the file's last line end starts no line
    at = lines.index(VOICE_MARK)
    return lines[:at] + voice + lines[at + 1:]


def voiced(name: str, steps: bool = False, settles: bool = False) -> str:
    """The text of prompt `name` with its VOICE_MARK line, when it has one,
    replaced by voice.md: for a prompt that has no part about the project's
    instruction files, so no mode (filled is for one that has). A prompt
    without the line is returned as it is. `steps` and `settles` as for
    filled."""
    lines = _stepped(name, _voiced(name, prompt(name).split("\n")), steps)
    return "\n".join(_switched(name, lines, SETTLES_MARK, "settles", settles))


WINDOWS_PROMPTS = ("build", "build_full", "build_agents/implementer")


def filled(name: str, mode: str, noticed: bool = False, steps: bool = False,
           risk: bool = False, settles: bool = False) -> str:
    """The text of prompt `name` for `mode` ("notes" or "edit"): the line of
    it that is VOICE_MARK, when it has one, is replaced by voice.md, the same
    in both modes (_voiced), and each line that is INSTRUCTIONS_MARK and
    nothing else is replaced by the lines of
    one part of the prompt's section in instructions_<mode>.md, the first such
    line by the first part, the second by the second. A part with no line
    removes the line.

    Raises ValueError when the prompt's mark lines and the section's parts are
    not the same number, a missing section included: a prompt sent with a mark
    left in it, or with a part left out, would tell a build the wrong thing
    about what it may write, and no later check reads a prompt. A prompt with
    neither mark and no section is returned as it is.

    With `noticed` (factory_store.noticed_on) the lines that are NOTICED_MARK
    get their parts from noticed.md by the same rules; without it they are
    taken out, so the prompt says nothing of work it came across. With
    `steps` (factory_store.steps_on) the lines that are STEPS_MARK get theirs
    from your_steps.md, with `risk` (factory_risk.asked) those that are
    RISK_MARK from risk.md, and with `settles` (factory_store.factory_settles)
    those that are SETTLES_MARK from settles.md, likewise.

    The prompts of the runs that have Bash (WINDOWS_PROMPTS) end with
    windows.md on Windows, where no sandbox holds a build and its commands are checked by
    other rules."""
    lines = _stepped(name, _voiced(name, prompt(name).split("\n")), steps)
    lines = _put(name, lines, INSTRUCTIONS_MARK, f"instructions_{mode}",
                 instruction_parts(mode).get(name, []))
    if noticed:
        lines = _put(name, lines, NOTICED_MARK, "noticed",
                     _parts("noticed", NOTICED_MARK).get(name, []))
    lines = _switched(name, lines, RISK_MARK, "risk", risk)
    lines = _switched(name, lines, SETTLES_MARK, "settles", settles)
    text = "\n".join(line for line in lines if line != NOTICED_MARK)
    if compat.WINDOWS and name in WINDOWS_PROMPTS:
        text = text.rstrip("\n") + "\n\n" + prompt("windows")
    return text


def _put(name: str, lines: list, mark: str, file: str, parts: list) -> list:
    """`lines` of prompt `name` with the n-th line that is `mark` replaced by
    the n-th of `parts`, the lines <file>.md holds for it. ValueError when
    there are not as many of one as of the other."""
    marks = lines.count(mark)
    if marks != len(parts):
        raise ValueError(f"the prompt {name} holds {marks} {mark} line(s) and "
                         f"{file}.md has {len(parts)} part(s) for it")
    out, rest = [], iter(parts)
    for line in lines:
        if line == mark:
            out.extend(next(rest))
        else:
            out.append(line)
    return out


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
HASHED_FIELDS = ("id", "name", "description", "dependencies", "doNotBuildBefore")


def input_hash(backlog_path, data: dict) -> str:
    """sha256 over what a prioritisation reads: the outcome goals, the
    learnings file's bytes, and each open item's id, name, description
    outside the factory brief, dependencies and do-not-build-before date, in
    id order. A factory object, a timestamp or a note does not change it.

    The factory's own work does not either, so it never buys the job a run
    that can only confirm: the brief a groom or an Accept writes is left out
    (without_brief), and so is the priority, which the job's own apply and
    an accepted proposal change. A rejected proposal and a priority changed
    in the editor write a learning event, and the learnings file is in the
    hash, so the operator's own decisions still make the job due."""
    items = sorted(prioritize.open_items(data),
                   key=lambda item: int(core.ID_RE.match(item["id"]).group(1)))

    def fact(item, key):
        if key == "description":
            return without_brief(item.get("description") or "")
        return item.get(key)

    facts = {"goals": prioritize.read_goals(backlog_path),
             "items": [[fact(item, key) for key in HASHED_FIELDS] for item in items]}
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


# prioritize.context keys a prioritise run is not given: the prompt names
# none of them.
DROPPED_CONTEXT_KEYS = ("distribution", "defaults", "closedCount", "pendingProposal")


def _prioritize_input(cfg, data, backlog_path) -> dict:
    """What prioritize-context prints, cut to what the prompt names, the
    scale, and the hash of all of it as the run sees it (finish reads it back
    from input.json).

    Each item is cut to `core.ITEM_KEYS`: the `factory` object is the
    launcher's bookkeeping, not something to score. The spread, the defaults,
    the closed count and the pending flag are the copy-in skill's business;
    the prompt names none of them. `prioritize.context` itself is unchanged.
    """
    payload = prioritize.context(backlog_path, data)
    for key in DROPPED_CONTEXT_KEYS:
        payload.pop(key, None)
    payload["items"] = [{k: item.get(k) for k in core.ITEM_KEYS} for item in payload["items"]]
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

    The proposal is built over the open items the run saw that are still
    open (_as_seen): an item added, shipped or discarded during the run does
    not throw the run away. The new item is scored on the next due run, since
    the stored hash is the one the run saw. Mode on cuts and applies against
    the backlog as it is, so the dependency rule holds around a new item too.

    A proposal that is waiting for the operator is never replaced. The job is
    not due while one waits, so here it can only have appeared during the
    run: nothing is saved or applied, and the hash is not set, so the next
    day's run is due again. When decide fails in mode on, the proposal finish
    saved for it is removed again and the failure raises: one failed attempt.

    Safe to apply twice: in mode on a change is dropped when its item is no
    longer at the priority the run saw, so a second pass moves nothing. The
    state carries the hash of the input the run saw, read from input.json,
    except in mode on when an applied change was cut short of its target by
    one_level: then prioritizeHash is unset, so the next day's run is due and
    does the rest (the priority is not in the hash, so nothing else would
    make it due)."""
    seen = _seen_input(backlog_path, run_id)
    data = core.load(backlog_path)
    view, scores = _as_seen(seen, data, result)
    proposal = prioritize.build_proposal(
        view, scores, now=store.iso(now),
        decisions=prioritize.standing_decisions(backlog_path, view))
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
    try:
        applied = set(prioritize.decide(backlog_path, data, ids, [],
                                        now=store.iso(now))["applied"])
    except Exception:
        _drop_own_proposal(backlog_path, cut)
        raise
    found = [["priority-changed", {"item": c["id"], "from": c["from"], "to": c["to"],
                                   "score": c["score"], "run": run_id}]
             for c in cut["changes"] if c["id"] in applied]
    line = f"factory: prioritised {len(found)} item(s)" if found else None
    found.append(["prioritize-applied", dict(moved=len(found), **counts)])
    target = {c["id"]: c["to"] for c in proposal["changes"]}
    if any(c["to"] != target[c["id"]] for c in cut["changes"] if c["id"] in applied):
        # Cut short of where the scores put it: the priority is not in the
        # hash, so only an unset hash makes the next day's run do the rest.
        state = {"prioritizeHash": None}
    return {"events": found, "commit": line, "state": state}


def _as_seen(seen, data, result) -> tuple:
    """(backlog view, scores) for build_proposal: the backlog without the open
    items the run did not see (added, or reopened, during it), and the scores
    without the items that are no longer open (closed or deleted during it).
    Both are copies; prioritize.py itself is unchanged."""
    seen_ids = {item.get("id") for item in seen["items"] if isinstance(item, dict)}
    view = dict(data, items=[item for item in data["items"]
                             if item.get("status") not in prioritize.OPEN_STATUSES
                             or item.get("id") in seen_ids])
    open_now = {item["id"] for item in prioritize.open_items(view)}
    entries = result.get("items") if isinstance(result, dict) else None
    if not isinstance(entries, list):
        return view, result         # build_proposal says what is wrong
    kept = [e for e in entries if not isinstance(e, dict) or e.get("id") in open_now]
    return view, dict(result, items=kept)


def _drop_own_proposal(backlog_path, proposal) -> None:
    """Remove the proposal finish saved when decide failed to apply it, so
    an unattended mode does not wait for ever on its own leftovers. Only
    while the file still holds that proposal. A removal that fails is
    ignored: the caller raises the original error."""
    try:
        if prioritize.load_proposal(backlog_path) == json.loads(json.dumps(proposal)):
            prioritize.proposal_path(backlog_path).unlink()
    except (OSError, ValueError, core.BacklogError):
        pass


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
            "properties": {"name": _text(NAME_MAX), "description": _text(DESCRIPTION_MAX),
                           "addDependencies": _IDS, "removeDependencies": _IDS}},
        "commit": {"type": "string", "pattern": r"^[0-9a-fA-F]{7,64}$"},
        "duplicateOf": _ID,
        "parts": {"type": "array", "minItems": PARTS_MIN, "maxItems": PARTS_MAX, "items": {
            "type": "object", "additionalProperties": False,
            "required": ["name", "description"],
            "properties": {"name": _text(NAME_MAX),
                           "description": _text(PART_DESCRIPTION_MAX)}}},
        "ask": {"type": "object", "properties": {"proposes": {"type": "string"},
                                                 "why": {"type": "string"}}},
    },
}
"""The groom result table of the spec, as the run's --json-schema. `ask` is a
bare shape with no limit: the CLI refuses a result that breaks a limit of its
schema, and a groom must not be lost over a sentence for the operator. The
limits are checked again in groom_validate: the schema is the CLI's check,
not ours."""


# ---- git, run by code only

def _git_run(root, *args, timeout=GIT_TIMEOUT) -> tuple:
    """(exit code, stdout, stderr), or (None, why, why) when git could not be
    run or took longer than `timeout` seconds. An argument list, never a shell."""
    try:
        done = subprocess.run(["git", *args], cwd=root, capture_output=True, encoding="utf-8",
                              errors="replace", timeout=timeout, **compat.QUIET)
    except subprocess.TimeoutExpired:
        why = f"git took longer than {timeout:g} seconds"
        return None, why, why
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        why = f"git could not be run: {e}"
        return None, why, why
    return done.returncode, done.stdout, done.stderr.strip()


def _git(root, *args, timeout=GIT_TIMEOUT) -> tuple:
    """(True, stdout), (False, stderr) when git said no, or (None, why) when
    git could not be run or took longer than `timeout` seconds. A value from
    a model or the backlog goes after --end-of-options or after --."""
    code, out, err = _git_run(root, *args, timeout=timeout)
    if code is None:
        return None, out
    if code != 0:
        return False, err
    return True, out


def current_head(root, timeout=GIT_TIMEOUT):
    """HEAD's commit hash, or None (git failed, or took longer than
    `timeout` seconds)."""
    ok, out = _git(root, "rev-parse", "--verify", "HEAD", timeout=timeout)
    out = out.strip() if ok else ""
    return out if HEX_RE.fullmatch(out) else None


def _created(item):
    """The item's createdAt as an aware datetime, or None."""
    try:
        when = datetime.fromisoformat(str(item.get("createdAt")))
    except ValueError:
        return None
    return when if when.tzinfo is not None else None


def backlog_folder(root, backlog_path):
    """The backlog's folder relative to the project root (POSIX), or None
    when it is the root itself or lies outside it."""
    try:
        rel = Path(backlog_path).resolve().parent.relative_to(Path(root).resolve())
    except (OSError, ValueError):
        return None
    return rel.as_posix() if rel.parts else None


def _outside(folder) -> list:
    """The pathspec of everything but `folder` (taken literally), for git
    log: a commit that touches only the backlog's folder is left out."""
    return [".", f":(exclude,literal){folder}"] if folder else []


def _commits_since(root, item, folder=None) -> list:
    """hash, date and subject of the newest GROOM_COMMITS commits made since
    the item was created, leaving out those that touch nothing outside the
    backlog's `folder` (the factory's own commits, and the editor's). [] when
    git fails."""
    args = ["log", f"-n{GROOM_COMMITS}", "--format=%H%x09%cI%x09%s"]
    created = _created(item)
    if created is not None:
        args.append("--since=" + created.isoformat())
    args += ["--end-of-options", "--", *_outside(folder)]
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


FENCE = "```"
_FENCES = re.compile("`{3,}")
# Control characters, line and paragraph separators, and lone surrogates
# (which no UTF-8 file can hold: the save would raise).
NOT_ONE_LINE = ("Cc", "Zl", "Zp", "Cs")
JOINERS = ("\u200c", "\u200d")    # format characters a plain line may hold


def without_fences(value, verbatim=()):
    """A copy of `value` (what JSON holds) in which every run of three or more
    backticks in a text is one backtick, so that no text of a run's result can
    open a code block where it is shown or sent. What stands under a key named
    in `verbatim`, at any depth, is as it was. RecursionError for a value
    nested deeper than Python goes."""
    if isinstance(value, str):
        return _FENCES.sub("`", value)
    if isinstance(value, list):
        return [without_fences(v, verbatim) for v in value]
    if isinstance(value, dict):
        return {k: v if k in verbatim else without_fences(v, verbatim)
                for k, v in value.items()}
    return value


def plain_line_problem(value: str):
    """Why the text `value` is not one plain line, or None. A plain line holds
    no control character (a line break, a tab, NUL, ESC, U+0085), no line or
    paragraph separator, no lone surrogate, and no code fence. Such a text may be shown in a
    terminal or sent to a phone, so nothing in it may start a line or an
    escape sequence. Nor a format character (category Cf: a directional mark
    or override, a byte-order mark, a tag), which can make a line read as
    something else; the two joiners (U+200C, U+200D) stay, as real scripts
    and emoji need them. A run's result reaches this with its fences gone
    (without_fences, which the engine calls): a fence found here came another
    way."""
    if any(unicodedata.category(char) in NOT_ONE_LINE for char in value):
        return "must be a single line with no control character"
    for char in value:
        if unicodedata.category(char) == "Cf" and char not in JOINERS:
            return f"must not contain the format character U+{ord(char):04X}"
    if FENCE in value:
        return f"must not contain a code fence ({FENCE})"
    return None


def operator_line(field: str, value, most: int, required: bool = True):
    """Text the operator wrote, as it is stored: collapsed to one line, then
    held to plain_line_problem, then to `most` characters. Never cut: a text
    that fails is refused with a BacklogError naming `field`. An empty text
    is refused when `required`, else None."""
    text = _one_line(value) if value is not None else ""
    if not text:
        if required:
            raise core.BacklogError(f"{field}: must not be empty")
        return None
    problem = plain_line_problem(text)
    if problem:
        raise core.BacklogError(f"{field}: {problem}")
    if len(text) > most:
        raise core.BacklogError(f"{field}: must be at most {most} characters, not {len(text)}")
    return text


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


# ---- the brief's Decisions and Assumptions sections

SECTION_HEADS = ("Decisions:", "Assumptions:")


def _before_sections(body: list) -> list:
    """The lines of a block's body above its first section head."""
    for n, line in enumerate(body):
        if line.strip() in SECTION_HEADS:
            return body[:n]
    return body


def _with_section_lines(description: str, section: list, day: str) -> str:
    """`description` with `section` (ready lines, or [] for none) as the
    sections of its factory block, in place of any there. A block left with
    nothing in it is removed; with no block, one is made to hold them."""
    lines = description.split("\n")
    spans = _brief_spans(lines)
    if not spans:
        if not section:
            return description
        return with_brief(description, "\n".join(
            [BRIEF_OPEN.format(day=day), *section, BRIEF_CLOSE]))
    first, last = spans[0]
    body = lines[first + 1:last]
    kept = _before_sections(body)
    if not section and len(kept) == len(body):
        return description                  # no sections to remove
    if not section and all(_blank(line) for line in kept):
        return _rebuild(description, None)
    return _rebuild(description, "\n".join([lines[first], *kept, *section, lines[last]]))


def with_sections(description: str, decisions_lines: list, assumptions_lines: list,
                  day: str) -> str:
    """`description` with the Decisions and Assumptions sections inside its
    factory block, straight before the closing line, in place of any there.
    Each line is a ready text, written as "- <line>" on one line, so no line
    can open or close a block or start a section; an empty list is "- none".
    Both lists empty remove the sections. With no block, one dated `day`
    holds only the sections. without_brief removes them with the block, so
    writing an answer changes no hash that decides whether an item changed."""
    if not decisions_lines and not assumptions_lines:
        return _with_section_lines(description, [], day)

    def listed(values):
        return [f"- {_one_line(v)}" for v in values] or ["- none"]

    section = ["Decisions:", *listed(decisions_lines),
               "Assumptions:", *listed(assumptions_lines)]
    return _with_section_lines(description, section, day)


def without_sections(description: str) -> str:
    """`description` without the brief's sections, and without a block that
    held nothing else."""
    return _with_section_lines(description, [], "")


# ---- the input

PROFILE = Path(".claude") / "backlog-helpers.yml"


def groom_input(item, cfg, data, backlog_path) -> dict:
    """What the groom run reads, as input.json: the item, every other item's
    id, name, status and priority, the items that depend on it, the commits
    since it was created, HEAD, the profile and goals paths (None when
    missing), the operator's concern when the row has one, and on a retry
    the previous problem (previous_problem).

    Also `groomBasis`, for next and not for the model: the item hash, the
    neighbours hash and each neighbour's own hash, as the run sees them."""
    root = project_root(backlog_path)
    near = _near(item, data)
    payload = {
        "item": {key: item.get(key) for key in core.ITEM_KEYS},
        "items": [{key: other.get(key) for key in ("id", "name", "status", "priority")}
                  for other in data["items"] if other.get("id") != item["id"]],
        "dependents": [{key: other.get(key) for key in ("id", "name", "status")}
                       for other in data["items"]
                       if item["id"] in (other.get("dependencies") or [])],
        "commits": _commits_since(root, item, backlog_folder(root, backlog_path)),
        "head": current_head(root),
        "profilePath": None,
        "goalsPath": None,
        "groomBasis": {"item": _item_hash(item), "neighbours": _near_hash(near), "near": near},
    }
    if (root / PROFILE).is_file():
        payload["profilePath"] = str(root / PROFILE)
    goals = prioritize.goals_path(backlog_path)
    if goals.is_file():
        payload["goalsPath"] = str(goals)
    concern = (item.get("factory") or {}).get("concern")
    if concern:
        payload["concern"] = concern
    payload.update(previous_problem(item))
    return factory_steps.told(payload, item, waiting=False)


def previous_problem(item) -> dict:
    """{"previousProblem": why the last answer at this stage was thrown away}
    for a retry (the row's lastError, which a stage change clears), else {}."""
    why = (item.get("factory") or {}).get("lastError")
    return {"previousProblem": why} if isinstance(why, str) and why.strip() else {}


# ---- the checks

def _is_text(value, most: int, least: int = 1) -> bool:
    return isinstance(value, str) and len(value) <= most and len(value.strip()) >= least


_LINE_SUFFIX_RE = re.compile(r":\d+(?:-\d+)?$")


def clean_path(path):
    """A model's path as it is checked and stored: surrounding spaces and a
    trailing line number (":12" or ":3-9") taken off, and on Windows with "/"
    between its names, as git and the door patterns have it. Anything that is
    not text is returned as it is, for the check to refuse."""
    if not isinstance(path, str):
        return path
    path = _LINE_SUFFIX_RE.sub("", path.strip())
    return path.replace("\\", "/") if compat.WINDOWS else path


def _clean_paths(result) -> dict:
    """A copy of a groom result whose file evidence refs and likely files are
    clean_path()ed, so the record, the brief, the door patterns and the commit
    signal all see the path the validator checked."""
    out = copy.deepcopy(result)
    for entry in out.get("evidence") or []:
        if isinstance(entry, dict) and entry.get("kind") == "file":
            entry["ref"] = clean_path(entry.get("ref"))
    brief = out.get("brief")
    if isinstance(brief, dict) and isinstance(brief.get("paths"), list):
        brief["paths"] = [clean_path(p) for p in brief["paths"]]
    return out


def _path_problem(root, path, label: str, must_exist: bool, must_be_file: bool = False):
    """Why `path` cannot be a file of this repository, or None. With
    `must_be_file`, one that exists must be a file, not a folder. Checked as
    clean_path() leaves it; a path with a backquote, a comma or a note in
    brackets is refused. Existence only: the file is never opened. The path
    is a model's text: every message quotes it with repr, so no control
    character or line separator in it reaches lastError or a terminal."""
    if not isinstance(path, str) or not path.strip():
        return f"{label}: must be a non-empty path"
    if len(path) > REF_MAX:
        return f"{label}: longer than {REF_MAX} characters"
    path = clean_path(path)
    if not path:
        return f"{label}: must be a non-empty path"
    if "`" in path or "," in path or " (" in path:
        return (f"{label}: {path!r} is not a bare path; give the path only: no line number, "
                "no note, no quotes, one path per entry")
    if "\0" in path:
        return f"{label}: must not hold a NUL"
    if "\n" in path or "\r" in path:
        return f"{label}: must not hold a line break"
    if path.startswith("/") or Path(path).is_absolute():    # Windows calls "/etc" relative
        return f"{label}: {path!r} is absolute; give it relative to the repository"
    base = Path(root).resolve()
    try:                # the existence checks too: a name too long for the disk can raise
        full = (base / path).resolve()
        if full != base and base not in full.parents:
            return f"{label}: {path!r} leaves the repository"
        if must_exist and not full.exists():
            return f"{label}: {path!r} does not exist"
        if must_be_file and full.exists() and not full.is_file():
            return f"{label}: {path!r} is not a file"
    except (OSError, RuntimeError, ValueError):
        return f"{label}: {path!r} cannot be resolved"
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


def _backlog_only_problem(root, ref, folder, label: str):
    """Why commit `ref` cannot have shipped an item because it touches
    nothing outside the backlog's `folder`, or None (also when git cannot
    say: the other checks already ran git on this commit)."""
    if not folder:
        return None
    # --relative: paths as seen from `root`, which may be a subfolder of the
    # repository; a path outside it is left out.
    ok, out = _git(root, "diff-tree", "-r", "-m", "--root", "--no-commit-id", "--name-only",
                   "--relative", "--end-of-options", ref)
    if not ok:
        return None
    paths = [line for line in out.splitlines() if line.strip()]
    if paths and all(p == folder or p.startswith(folder + "/") for p in paths):
        return f"{label}: commit {ref} touches nothing outside {folder}, so it shipped no item"
    return None


def _branch_problem(root, ref, label: str):
    """Why commit `ref`, already found, is not part of the current branch
    (reachable from HEAD), or None. A done ships only on such a commit."""
    code, _, err = _git_run(root, "merge-base", "--is-ancestor", "--end-of-options", ref, "HEAD")
    if code == 0:
        return None
    if code == 1:
        return f"{label}: commit {ref} is not on the current branch (not reachable from HEAD)"
    return f"{label}: whether commit {ref} is on the current branch could not be checked: {err}"


def _item_problem(ids, ref, label: str):
    if not (isinstance(ref, str) and core.ID_RE.fullmatch(ref) and ref in ids):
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


def effective_changes(changes, item) -> dict:
    """`changes` without the fields that change nothing: a name or a
    description (outside the brief) equal to the item's, a dependency added
    that it has, one removed that it lacks, a repeated id, an empty list.
    Pure. Both the validator and the handler use it, so what is judged is
    what is applied. Call it on changes whose types passed validation."""
    kept = {}
    if "name" in changes and str(changes["name"]).strip() != str(item.get("name") or "").strip():
        kept["name"] = changes["name"]
    if "description" in changes and (without_brief(changes["description"]).strip()
                                     != without_brief(item.get("description") or "").strip()):
        kept["description"] = changes["description"]
    current = list(item.get("dependencies") or [])
    for key, wanted in (("addDependencies", False), ("removeDependencies", True)):
        found = []
        for ref in changes.get(key) or []:
            if (ref in current) == wanted and ref not in found:
                found.append(ref)
        if found:
            kept[key] = found
    return kept


def _changes_problems(changes, item, data, ids) -> list:
    if not isinstance(changes, dict):
        return ["changes: must be an object"]
    unknown = sorted(str(k) for k in changes if k not in CHANGE_KEYS)
    if unknown:
        return ["changes: unknown field(s): " + ", ".join(unknown)]
    problems = []
    if "name" in changes:
        name = changes["name"]
        if not (_is_text(name, NAME_MAX) and "\n" not in name):
            problems.append(f"changes.name: must be one line of 1 to {NAME_MAX} characters")
    if "description" in changes:
        text = changes["description"]
        if not (isinstance(text, str) and without_brief(text).strip()):
            problems.append("changes.description: must not be empty")
        elif len(text) > DESCRIPTION_MAX:
            problems.append(f"changes.description: must be at most {DESCRIPTION_MAX} characters")
    lists = {}
    for key in ("addDependencies", "removeDependencies"):
        if key not in changes:
            continue
        found = changes[key]
        if not (isinstance(found, list) and len(found) <= DEPENDENCIES_MAX):
            problems.append(f"changes.{key}: must be a list of at most {DEPENDENCIES_MAX} ids")
            continue
        bad = [p for p in (_item_problem(ids, ref, f"changes.{key}") for ref in found) if p]
        problems.extend(bad)
        if bad:
            continue
        lists[key] = set(found)
    adding = lists.get("addDependencies", set())
    removing = lists.get("removeDependencies", set())
    problems.extend(f"changes: {ref} is both added and removed"
                    for ref in sorted(adding & removing))
    kept = effective_changes(changes, item) if not problems else {}
    if not problems and not kept:
        problems.append("changes: changes nothing; a revise must change the name, the "
                        "description or the dependencies (leave out fields that stay the "
                        "same; if nothing changes the verdict is stands)")
    added = kept.get("addDependencies")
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


def _changes_something(changes, item) -> bool:
    """Whether `changes` holds a field that would change the item. Anything
    that is not a plain changes object counts as changing something."""
    if not isinstance(changes, dict) or any(k not in CHANGE_KEYS for k in changes):
        return True
    try:
        return bool(effective_changes(changes, item))
    except (TypeError, AttributeError, ValueError):
        return True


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


def groom_validate(result, item, data, root, backlog_path=None) -> list:
    """Problems with a groom result, checked against the backlog and the
    repository at `root`. Every reference is checked (commits, files, item
    ids) and every text is held to its limit, whatever the schema said. A
    done's commit must be part of the current branch, and a revise must
    change something (a missing changes changes nothing). A changes that
    changes nothing counts as absent for the other verdicts. Given the
    backlog's path, a done's commit must touch something outside the
    backlog's folder. `ask` and `yourSteps` are never a problem, whatever they
    hold: groom_next leaves out what is not well-formed. Git is run with an argument list and a
    time limit; a git that fails makes a problem, never a raise."""
    if not isinstance(result, dict):
        return ["the result must be an object"]
    problems = []
    unknown = sorted(str(k) for k in result if k not in GROOM_SCHEMA["properties"]
                     and k != factory_steps.FIELD)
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
    if verdict == "revise":
        # No changes at all is a revise that changes nothing: refused below.
        problems.extend(_changes_problems(result.get("changes", {}), item, data, ids))
    elif "changes" in result and _changes_something(result["changes"], item):
        # A changes with no effective field counts as absent, for any verdict.
        problems.append("changes: only a revise verdict may propose changes")
    if result.get("commit") is not None:
        newer = None
        if verdict == "done":
            newer = _created(item)
            if newer is None:
                problems.append("commit: the item's createdAt cannot be read, so the "
                                "commit cannot be shown to be newer")
        found = _commit_problem(root, result["commit"], "commit", newer)
        if found is None and verdict == "done":
            found = _branch_problem(root, result["commit"], "commit")
        if found is None and verdict == "done" and backlog_path is not None:
            found = _backlog_only_problem(root, result["commit"],
                                          backlog_folder(root, backlog_path), "commit")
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


def _item_hash(item, added=()) -> str:
    """The item's name, its description outside the factory brief, its
    dependencies (with `added`) and its do-not-build-before date."""
    deps = sorted(set(item.get("dependencies") or []) | set(added))
    return _hash([item.get("name"), without_brief(item.get("description") or "").strip(),
                  deps, item.get("doNotBuildBefore")])


def _row_hash(row) -> str:
    """A neighbour's status, name and description outside its brief."""
    return _hash([row.get("status"), row.get("name"),
                  without_brief(row.get("description") or "").strip()])


def _near(item, data) -> dict:
    """id -> _row_hash of each item `item` depends on and each item that
    depends on it."""
    rows = {other.get("id"): other for other in data["items"]}
    near = set(item.get("dependencies") or []) | {
        other.get("id") for other in data["items"]
        if other.get("id") != item["id"] and item["id"] in (other.get("dependencies") or [])}
    return {near_id: _row_hash(rows.get(near_id) or {}) for near_id in near}


def _near_hash(near: dict) -> str:
    return _hash(sorted(([str(near_id), row] for near_id, row in near.items()),
                        key=lambda pair: pair[0]))


def basis_hashes(item, data) -> tuple:
    """(item hash, neighbours hash). The item: its name, its description
    outside the factory brief, its dependencies and its do-not-build-before
    date; never its priority or notes. The neighbours: each dependency's and
    each dependent's id, status, name and description (outside its brief)."""
    return _item_hash(item), _near_hash(_near(item, data))


def groom_basis(item, data, root, paths=()) -> dict:
    """What a groom saw, as the groom record keeps it: two hashes (see
    basis_hashes), HEAD (None when git fails) and the brief's likely files."""
    mine, near = basis_hashes(item, data)
    return {"item": mine, "neighbours": near, "head": current_head(root), "paths": list(paths)}


def item_signal(item, data, basis):
    """"the item changed" or "an adjacent item changed" when the item, or an
    item it depends on or that depends on it, differs from what the groom
    saw (`basis`, the groom record's), else None. In memory: no git."""
    mine, near = basis_hashes(item, data)
    if mine != basis.get("item"):
        return "the item changed"
    if near != basis.get("neighbours"):
        return "an adjacent item changed"
    return None


def commit_signal(root, head, paths, deadline=None):
    """Why the project changed where the item lives since `head`, or None.
    "a commit touched <path>" names the first likely file a commit after
    `head` touched ("one of the likely files" when time ran out naming it);
    "the history changed" when `head` is no longer in the repository. None
    when there is no head or no path, or git fails for any other reason.
    All within one GIT_TIMEOUT, and before `deadline` (a time.monotonic()
    value) when one is given."""
    if not (isinstance(head, str) and HEX_RE.fullmatch(head)) or not paths:
        return None
    deadline = min(time.monotonic() + GIT_TIMEOUT,
                   deadline if deadline is not None else float("inf"))

    def run(*args):
        left = deadline - time.monotonic()
        if left <= 0:
            return None, "out of time"
        return _git(root, *args, timeout=left)

    def touched(*pathspecs):
        return run("--literal-pathspecs", "log", "--format=%H", "-n", "1",
                   "--end-of-options", f"{head}..HEAD", "--", *pathspecs)

    ok, out = touched(*paths)
    if ok is False:
        # The history changed only if git works here and the head is gone.
        if run("rev-parse", "--verify", "HEAD")[0] and \
                run("cat-file", "-e", "--end-of-options", head + "^{commit}")[0] is False:
            return "the history changed"
        return None
    if not (ok and out.strip()):
        return None
    for path in paths:          # which one, in the brief's own spelling
        ok, out = touched(path)
        if not ok:
            break
        if out.strip():
            return f"a commit touched {path}"
    return "a commit touched one of the likely files"


def _groomed_when(groomed_at, now) -> str:
    """The reuse text for a young groom. "today" only for the same UTC day;
    a groom less than a day old made on an earlier UTC day gives its date."""
    day = groomed_at.astimezone(timezone.utc).date()
    if day == now.astimezone(timezone.utc).date():
        return "groomed today"
    days = max((now - groomed_at).days, 0)
    if days == 0:
        return f"groomed on {day.isoformat()}"
    return f"groomed {days} day ago" if days == 1 else f"groomed {days} days ago"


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
        return None, _groomed_when(groomed_at, now)
    basis = groom.get("basis")
    if not isinstance(basis, dict):
        return "the last groom kept no basis", None
    signal = item_signal(item, data, basis)
    if signal is not None:
        return signal, None
    paths = [p for p in basis.get("paths") or [] if isinstance(p, str)]
    signal = commit_signal(root, basis.get("head"), paths)
    if signal is not None:
        return signal, None
    return None, f"nothing changed since {groom['at'][:10]}"


def regroom_reason(item, cfg, data, root, now):
    """Why `item`, at groom, must be groomed again, or None to reuse its last
    groom. It is groomed when it never was; when it was sent back (a concern
    on the row, or it is at groom by any way but the day's selection: triage
    or the operator put it back); or when its groom is at least
    regroomAfterDays old and something it saw changed: the item, an adjacent
    item, a commit on one of the brief's likely files, or the history (the
    commit the groom saw is gone)."""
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


GROOM_EDITED = ("name", "description", "dependencies", "notes")


def groom_edits(item, changes, day: str) -> dict:
    """The item edits that apply a groom's changes to `item` as it is now.
    `changes` has the shape of the groom record's pending: the brief, the
    notes line, the revised fields under "changes", and "status" (shipped
    with its "commit", or discarded). The revised fields are applied as
    factory_triage.groomed_item shows them: a model's description goes
    through without_brief, and the brief (dated `day`) replaces the block.
    A shipped status adds the commit as an artifact. Only fields that change
    are returned. The steps only the operator can do (`steps`, with the time
    they were named, `at`) join the item's own. The groom stage in mode on and the operator's Accept both
    apply through here. A brief that cannot be written raises BacklogError."""
    if changes.get("brief") is not None:
        try:
            brief_block(changes["brief"], day)
        except (KeyError, TypeError, AttributeError) as e:
            raise core.BacklogError(f"the waiting brief is damaged: {e!r}")
    view = dict(item, factory={"groom": {"at": day, "pending": changes}})
    seen = factory_triage.groomed_item(view)
    edits = {key: seen[key] for key in GROOM_EDITED if seen[key] != item.get(key)}
    if changes.get("status") == "shipped":
        edits["status"] = "shipped"
        edits["artifacts"] = list(item.get("artifacts") or []) + [
            {"label": "Shipped in", "url": changes["commit"]}]
    elif changes.get("status") == "discarded":
        edits["status"] = "discarded"
    edits.update(step_edits(item, changes))
    return edits


def step_edits(item, changes) -> dict:
    """The edit that adds a groom's steps for the operator (the `steps` of
    `changes`), or {}. Judged again against the row: the operator may have
    added one meanwhile."""
    steps = factory_steps.kept(changes.get("steps"), item)[0]
    if not steps:
        return {}
    try:
        at = store.parse_iso(changes["at"])
    except (KeyError, TypeError, ValueError):
        raise core.BacklogError("the waiting steps are damaged: they hold no time") from None
    found = factory_steps.with_entries(item, steps, "groom", at)
    return {"your_steps": found} if found != factory_steps.on_item(item) else {}


def notes_line(day: str, summary: str) -> str:
    return f"Groomed by the factory on {day}: {_one_line(summary)}"


DIGEST_RE = re.compile(r"[0-9a-f]{64}")


def _is_digest(value) -> bool:
    return isinstance(value, str) and DIGEST_RE.fullmatch(value) is not None


def _groom_seen(ctx) -> dict:
    """The run's input.json: the item, HEAD and the basis as the run saw
    them. A missing or damaged file raises BacklogError, so next fails the
    attempt rather than guess what the run saw."""
    try:
        seen = json.loads(input_path(ctx["backlog_path"], ctx["run"]).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as e:
        raise core.BacklogError(f"could not read the run's input.json: {e}")
    basis = seen.get("groomBasis") if isinstance(seen, dict) else None
    near = basis.get("near") if isinstance(basis, dict) else None
    if not (isinstance(seen, dict) and isinstance(seen.get("item"), dict)
            and isinstance(basis, dict) and _is_digest(basis.get("item"))
            and _is_digest(basis.get("neighbours")) and isinstance(near, dict)
            and all(_is_digest(row) for row in near.values())):
        raise core.BacklogError("the run's input.json has no readable item and groomBasis")
    return seen


def _seen_basis(seen, own, data) -> tuple:
    """(item hash, neighbours hash) of what the run saw. With the groom's
    own added dependencies (`own`, mode on), the item is hashed as the run
    saw it with them, and a dependency it adds joins the neighbours as it
    stands in `data` (the backlog next got): the run saw no text of it."""
    basis = seen["groomBasis"]
    if not own:
        return basis["item"], basis["neighbours"]
    rows = {other.get("id"): other for other in data["items"]}
    near = dict(basis["near"])
    for dep in own:
        near.setdefault(dep, _row_hash(rows.get(dep) or {}))
    return _item_hash(seen["item"], own), _near_hash(near)


ASK_ROOM = 4096
"""Bytes of the row's bound (core.FACTORY_MAX_BYTES) a groom's ask must leave
free, or it is not stored: the next stages write to the same row, and a groom
that fits without the ask must not fail because of it."""


STEPS_ROOM = 512        # bytes left free beside a groom's waiting steps: the stage and its counts


def _kept_ask(item, record, factory, ask) -> tuple:
    """(the ask to store or None, how many parts were left out) of what a
    groom wrote for the operator. `factory` is what the groom writes to the
    row, `record` in it."""
    kept, dropped = asks.kept_groom(ask)
    if kept is None:
        return None, dropped
    if _row_size(item, factory, dict(record, ask=kept)) > core.FACTORY_MAX_BYTES - ASK_ROOM:
        return None, dropped + len(kept)
    return kept, dropped


def _row_size(item, factory, record) -> int:
    """The bytes the item's row takes with `factory` and the groom `record`."""
    obj = dict(item.get("factory") or {}, **factory)
    obj = {k: v for k, v in dict(obj, groom=record).items() if v is not None}
    return len(store.plain_text(json.dumps(obj, separators=(",", ":"), ensure_ascii=False))
               .encode("utf-8"))


DROPPED_NOTE = (" Discarded without asking, because the factory had proposed it itself. To keep it, "
                "set its status back to new.")


def _drops(item, verdict, data) -> bool:
    """Whether a groom in mode on discards the item itself, with no card: it
    found the item not worth doing or a repeat, the factory proposed the item
    and nobody has changed its text since (factory_noticed.untouched), no
    item depends on it, and nobody has ruled on it: it was not sent back (its
    concern) and the operator accepted no card of it. Nobody asked for such an item, so a card for each
    false alarm would cost the operator more than the item is worth. Once
    only: an item that was dropped before (DROPPED_NOTE in its notes, or
    CLOSED_NOTE of a card the factory accepted itself) and is
    open again is one the operator wants, so it gets its card."""
    import factory_noticed          # here: this module loads the ones that load it
    from factory_intake import CLOSED_NOTE
    obj = item.get("factory") or {}
    triage = obj.get("triage") if isinstance(obj.get("triage"), dict) else {}
    if any(step["by"] == "operator" for step in factory_steps.on_item(item)):
        return False                # they wrote down what they will do for it: they want it
    if obj.get("concern") or triage.get("confirmedBy") not in (None, "factory") \
            or obj.get("confirmedAt"):      # the factory's own accept is nobody's ruling
        return False
    return (verdict in ("retire", "merge") and factory_noticed.untouched(item)
            and not any(note.strip() in (item.get("notes") or "")
                        for note in (DROPPED_NOTE, CLOSED_NOTE))
            and not any(item["id"] in (other.get("dependencies") or [])
                        for other in data["items"]))


def groom_next(item, result, ctx) -> dict:
    """The groom record and the item's next stage, from a result that passed
    groom_validate. Mode on applies the additive part (the brief in the
    description, added dependencies, one notes line, and for a done the
    shipped status with its commit); everything else waits in the record's
    pending. Mode report applies nothing. The concern, the four decision
    records (questions, decisions, assumptions, confirmedAt), the drawing
    (wireframe) and the four execution records (build, verify, reviewed,
    rework) are cleared;
    tooVague and pr stay. Runs inside core.write_lock: no git, no lock, no slow
    work. What the groom wrote for the operator (`ask`) is kept part by part
    on the record, and the event says how many parts were left out.

    One verdict is carried out without the operator (_drops): a retire or a
    merge of an item the factory proposed itself. It is discarded with the
    notes line and a noticed-dropped event.

    The basis is what the run saw, read from its input.json, never the
    backlog as it is now: an edit made while the run was going is a reason
    to groom again later. Only the groom's own added dependencies join it."""
    seen = _groom_seen(ctx)
    result = _clean_paths(result)
    now, mode = ctx["now"], ctx["cfg"]["stages"]["groom"]["mode"]
    day = store.iso(now)[:10]
    verdict = result["verdict"]
    brief = result.get("brief") if verdict in ("stands", "revise") else None
    changes = {}
    if verdict == "revise":
        # A field that changes nothing is dropped, as the validator judged it.
        changes = copy.deepcopy(effective_changes(result.get("changes") or {}, item))
    drops = mode == "on" and _drops(item, verdict, ctx["data"])
    steps, steps_dropped = [], 0
    if store.steps_on(ctx["cfg"]):
        steps, steps_dropped = factory_steps.kept(result.get(factory_steps.FIELD), item)
        if verdict not in ("stands", "revise"):     # the item ends, or others replace it
            steps, steps_dropped = [], steps_dropped + len(steps)
    line = notes_line(day, result["summary"])
    if drops and verdict == "merge":
        line += f" It repeats {result['duplicateOf']}."
    if drops:
        line += DROPPED_NOTE
    deps = list(item.get("dependencies") or [])
    edits, pending = {}, {}
    if mode == "on":
        additive = {"notes": line,
                    "changes": {"addDependencies": changes.pop("addDependencies", [])}}
        if brief:
            additive["brief"] = brief
        if verdict == "done":
            additive.update(status="shipped", commit=result["commit"])
        if drops:
            additive["status"] = "discarded"
        if steps:
            additive.update(steps=steps, at=store.iso(now))
        edits = groom_edits(item, additive, day)
    else:
        if steps:
            pending.update(steps=steps, at=store.iso(now))
        if brief:
            pending["brief"] = copy.deepcopy(brief)
        pending["notes"] = line
        if verdict == "done":
            pending.update(status="shipped", commit=result["commit"])
    if changes:
        pending["changes"] = changes
    # A dropped item keeps it too: once it is open again its groom is reused,
    # and the card must then have something to accept.
    if verdict == "retire":
        pending["status"] = "discarded"
    elif verdict == "merge":
        pending["duplicateOf"] = result["duplicateOf"]
    elif verdict == "split":
        pending["parts"] = copy.deepcopy(result["parts"])
    after = dict(item, dependencies=edits.get("dependencies", deps),
                 description=edits.get("description", item.get("description")),
                 status=edits.get("status", item.get("status")))
    own = []
    if mode == "on" and verdict == "revise":
        own = list(effective_changes(result.get("changes") or {}, item)
                   .get("addDependencies") or [])
    mine, near = _seen_basis(seen, own, ctx["data"])
    head = seen.get("head")
    record = {"at": store.iso(now), "run": ctx["run"], "verdict": verdict,
              "summary": result["summary"], "evidence": copy.deepcopy(result.get("evidence", [])),
              "basis": {"item": mine, "neighbours": near,
                        "head": head if isinstance(head, str) and HEX_RE.fullmatch(head) else None,
                        "paths": list((brief or {}).get("paths", []))},
              "applied": mode == "on", "pending": pending}
    placed = place_after_groom(dict(after, factory=dict(item.get("factory") or {},
                                                        groom=record)), ctx["cfg"], now)
    if drops:
        placed = {"stage": "done", "factory": {}}   # discarded: the next tick takes it out
    # A groomed-again item is asked afresh: its earlier answers come back as
    # precedents. tooVague stays, so a second too-vague screen reaches the operator.
    placed["factory"].update(groom=record, concern=None, questions=None, decisions=None,
                             assumptions=None, confirmedAt=None, wireframe=None)
    # So do the execution records: a rebuilt item starts afresh. pr stays, so
    # it goes back onto its own pull request.
    placed["factory"].update(build=None, verify=None, reviewed=None, rework=None)
    import factory_wireframe        # here: this module loads it at its end
    gone = factory_wireframe.dropped(item.get("factory"), "groomed-again")
    if gone:
        placed["events"] = list(placed.get("events") or []) + gone
    if drops:
        said = {"name": item["name"], "verdict": verdict}
        if verdict == "merge":
            said["duplicateOf"] = result["duplicateOf"]
        placed["events"] = list(placed.get("events") or []) + [["noticed-dropped", said]]
    if "steps" in pending and (_row_size(item, placed["factory"], record)
                               > core.FACTORY_MAX_BYTES - STEPS_ROOM):
        # Before the ask is judged, so of the two the ask goes first.
        del pending["steps"], pending["at"]
        steps, steps_dropped = [], steps_dropped + len(steps)
    dropped = 0
    if "ask" in result:
        kept, dropped = _kept_ask(item, record, placed["factory"], result["ask"])
        if kept is not None:
            record["ask"] = kept    # the record is the one placed["factory"] holds
    # The brief's Decisions and Assumptions sections go with the records they
    # were written from, in every mode.
    described = edits.get("description", item.get("description") or "")
    if without_sections(described) != described:
        edits["description"] = without_sections(described)
    if edits:
        placed["edits"] = edits
    fields = {"verdict": verdict, "applied": mode == "on", "run": ctx["run"]}
    if verdict == "done":
        fields["commit"] = result["commit"]
    if steps:
        fields["steps"] = len(steps)
    if steps_dropped:
        fields["stepsDropped"] = steps_dropped
    if dropped:
        fields["dropped"] = dropped
    placed["event"] = ["groomed", fields]
    return placed


def _triage_reusable(groom, triage) -> bool:
    """Whether a triage record was made on this groom: its time is readable
    and not older than the groom's."""
    if not isinstance(triage, dict):
        return False
    try:
        return store.parse_iso(triage.get("at")) >= store.parse_iso(groom.get("at"))
    except (TypeError, ValueError):
        return False


def groom_shortcut(item, cfg, data, now, backlog_path):
    """Reuse the last groom when regroom_reason finds no reason to groom
    again: no run, the item placed where its records send it, and one
    groom-reused event. None lets the run go ahead.

    When the item would go to triage and a triage record made on this groom
    is on the row (both restored by the day's selection, say), the item is
    placed by place_after_triage instead, with no triage run, unless triage
    is off or the record decides nothing or sends the item back to groom:
    then it goes to triage and waits or runs there."""
    reason, why = _regroom(item, cfg, data, project_root(backlog_path), now)
    if reason is not None:
        return None
    obj = item["factory"]
    groom = obj["groom"]
    placed = place_after_groom(item, cfg, now)
    days = max((now - store.parse_iso(groom["at"])).days, 0)
    fields = {"at": groom["at"], "days": days, "reason": why}
    triage_on = (cfg.get("stages") or {}).get("triage", {}).get("mode", "off") != "off"
    if placed["stage"] == "triage" and triage_on and _triage_reusable(groom, obj.get("triage")):
        after = factory_triage.place_after_triage(item, cfg, now)
        if after is not None and after["stage"] != "groom":
            placed = after
            fields["triageAt"] = obj["triage"]["at"]
    placed["event"] = ["groom-reused", fields]
    return placed


def _groom_spec(item, cfg, result_path, ctx) -> dict:
    text = voiced("groom", store.steps_on(cfg)).replace(
        "{input}", str(Path(result_path).parent / "input.json"))
    return stage_spec(cfg, "groom", text, jsonSchema=factory_steps.schema(GROOM_SCHEMA, cfg))


STAGES["groom"] = {
    "context": True,
    "shortcut": groom_shortcut,
    "input": lambda item, cfg, data, ctx: groom_input(item, cfg, data, ctx["backlog_path"]),
    "spec": _groom_spec,
    "result": "structured",
    # An item's own texts: a description may hold a code block, and one that
    # was altered here would be a change the run did not propose.
    "verbatim": ("changes", "description"),
    "validate": lambda result, item, ctx: groom_validate(result, item, ctx["data"], ctx["root"],
                                                         backlog_path=ctx["backlog_path"]),
    "next": groom_next,
}


# ----------------------------------------------------------- the triage stage ----
# In its own module, which registers STAGES["triage"] when it loads. Its
# public names are also reachable from here (factory_stages.route, say).

import factory_triage  # noqa: E402

# The questions stage, likewise in its own module, which registers
# STAGES["questions"] when it loads.

import factory_questions  # noqa: E402,F401

# The drawing stage, likewise in its own module, which registers
# STAGES["wireframe"] when it loads.

import factory_wireframe  # noqa: E402,F401

# The build stage, likewise in its own module, which registers STAGES["build"]
# when it loads.

import factory_build  # noqa: E402,F401

# The verify stage, a stage done by code, likewise in its own module, which
# registers STAGES["verify"] when it loads.

import factory_verify  # noqa: E402,F401

# The review stage, a read-only run, likewise in its own module, which
# registers STAGES["review"] when it loads.

import factory_review  # noqa: E402,F401

# The weekly note, a job, likewise in its own module, which registers
# JOBS["note"] when it loads.

import factory_note  # noqa: E402,F401

TRIAGE_NAMES = ("TRIAGE_SCHEMA", "triage_input", "route", "place_after_triage")


def __getattr__(name):
    if name in TRIAGE_NAMES:
        return getattr(factory_triage, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
