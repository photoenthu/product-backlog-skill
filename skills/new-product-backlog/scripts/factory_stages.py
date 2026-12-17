# skills/new-product-backlog/scripts/factory_stages.py
"""The front half's stages and jobs: the registries the tick runs from, which
of them are switched on, and the run settings they share. Pure stdlib.

The prioritise job is registered here (JOBS["prioritize"]); the groom and
triage handlers are added by later tasks. Each run's instructions are a
prompt file in factory_prompts/ beside this module. This module must not
import factory.py: factory.py imports it.
"""
from __future__ import annotations

import copy
import hashlib
import json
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


def _prioritize_due(cfg, data, state, now, backlog_path):
    if not prioritize.read_goals(backlog_path).strip():
        return "no outcome goals"
    if not prioritize.open_items(data):
        return "no open items"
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
    report saves it for the Auto-prioritize tab. Mode on cuts it to one level
    per item and applies it through prioritize.decide, the tab's Accept path.
    Runs inside core.write_lock (held by the engine) and takes no lock.

    Safe to apply twice: in mode on a change is dropped when its item is no
    longer at the priority the run saw, so a second pass moves nothing. The
    state carries the hash of the input the run saw, read from input.json."""
    seen = _seen_input(backlog_path, run_id)
    data = core.load(backlog_path)
    proposal = prioritize.build_proposal(
        data, result, now=store.iso(now),
        decisions=prioritize.standing_decisions(backlog_path, data))
    state = {"prioritizeHash": seen["inputHash"]}
    if cfg["stages"]["prioritize"]["mode"] != "on":
        prioritize.save_proposal(backlog_path, proposal)
        return {"events": [["prioritize-proposed", {"changes": len(proposal["changes"]),
                                                    "held": len(proposal["held"])}]],
                "commit": None, "state": state}
    was = {item.get("id"): item.get("priority") for item in seen["items"]
           if isinstance(item, dict)}
    proposal = dict(proposal, changes=[c for c in proposal["changes"]
                                       if was.get(c["id"]) == c["from"]])
    cut = one_level(proposal, data)
    if not cut["changes"]:
        return {"events": [], "commit": None, "state": state}
    prioritize.save_proposal(backlog_path, cut)
    ids = [c["id"] for c in cut["changes"]]
    applied = set(prioritize.decide(backlog_path, data, ids, [])["applied"])
    found = [["priority-changed", {"item": c["id"], "from": c["from"], "to": c["to"],
                                   "score": c["score"], "run": run_id}]
             for c in cut["changes"] if c["id"] in applied]
    line = f"factory: prioritised {len(found)} item(s)" if found else None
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
