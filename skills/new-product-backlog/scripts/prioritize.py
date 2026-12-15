# skills/new-product-backlog/scripts/prioritize.py
"""Deterministic half of auto-prioritize. Pure stdlib.

The `auto-prioritize` skill (an AI) scores every open item; everything else is
here: validating those scores, cutting them into critical / high / medium / low
within distribution limits, writing the proposal the editor reviews, applying
the operator's decisions, and keeping the learnings store.

Both the CLI (`backlog.py prioritize-*`) and the editor's server import this
module, so the proposal and learnings formats have exactly one owner.

Files, with D = the directory holding the backlog JSON:
  D/outcome-goals.md               what the project is trying to achieve
  D/auto-prioritize/proposal.json  the pending proposal (git-ignored)
  D/auto-prioritize/learnings.json events + distilled principles
  D/auto-prioritize/.gitignore     keeps proposal.json out of git
"""
from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path

import core

VERSION = 1
OPEN_STATUSES = ("new", "pending")
LEVELS = core.PRIORITIES                      # highest first
DIMENSIONS = ("goalAlignment", "urgency", "leverage")
THRESHOLDS = (("critical", 8.0), ("high", 6.0), ("medium", 3.5))
MAX_RATIONALE = 300
MAX_REASON = 2000
SOURCES = ("proposal-rejected", "manual-change")
DEFAULT_SETTINGS = {
    "criticalMaxPct": 10,
    "highMaxPct": 25,
    "lowMinPct": 20,
    "weights": {"goalAlignment": 5, "urgency": 3, "leverage": 2},
}
_PCT_KEYS = ("criticalMaxPct", "highMaxPct", "lowMinPct")
_LEARNING_ID = re.compile(r"^([LP])-(\d+)$")


# ---------------------------------------------------------------- paths ----

def goals_path(backlog_path) -> Path:
    return Path(backlog_path).parent / "outcome-goals.md"


def state_dir(backlog_path) -> Path:
    return Path(backlog_path).parent / "auto-prioritize"


def proposal_path(backlog_path) -> Path:
    return state_dir(backlog_path) / "proposal.json"


def learnings_path(backlog_path) -> Path:
    return state_dir(backlog_path) / "learnings.json"


def gitignore_path(backlog_path) -> Path:
    return state_dir(backlog_path) / ".gitignore"


def owned_paths(backlog_path) -> list:
    """The files the editor and the factory launcher are allowed to commit.
    Never the proposal, and never the factory's state or event log."""
    import factory_store
    return [Path(backlog_path), goals_path(backlog_path),
            learnings_path(backlog_path), gitignore_path(backlog_path)
            ] + factory_store.owned_paths(backlog_path)


# ------------------------------------------------------------------- io ----

def _write_text(path: Path, text: str) -> None:
    """Atomic write: temp file in the same directory, then os.replace."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except OSError as e:
        raise core.BacklogError(f"could not write {path.name}: {e}")


def _write_json(path: Path, obj) -> None:
    _write_text(path, json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def _read_json(path: Path):
    """Parsed JSON, or None when the file is missing. A file that is present
    but unreadable raises, so a caller never overwrites it with a fresh one."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as e:
        raise core.BacklogError(f"could not read {Path(path).name}: {e}")
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise core.BacklogError(f"{Path(path).name} is not valid JSON: {e}")


def ensure_state_dir(backlog_path) -> None:
    """Create D/auto-prioritize/ with the .gitignore that keeps the pending
    proposal out of git."""
    d = state_dir(backlog_path)
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise core.BacklogError(f"could not create {d}: {e}")
    gi = gitignore_path(backlog_path)
    if not gi.exists():
        _write_text(gi, "proposal.json\n")


# ---------------------------------------------------------------- goals ----

def read_goals(backlog_path) -> str:
    try:
        return goals_path(backlog_path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""
    except OSError as e:
        raise core.BacklogError(f"could not read outcome-goals.md: {e}")


def write_goals(backlog_path, text) -> None:
    if not isinstance(text, str):
        raise core.BacklogError("goals text must be a string")
    body = text.rstrip() + "\n" if text.strip() else ""
    _write_text(goals_path(backlog_path), body)


# ------------------------------------------------------------ learnings ----

def _empty_learnings() -> dict:
    return {"version": VERSION, "counters": {"event": 0, "principle": 0},
            "principles": [], "events": []}


def _highest(entries) -> int:
    best = 0
    for e in entries:
        m = _LEARNING_ID.match(str(e.get("id", ""))) if isinstance(e, dict) else None
        if m:
            best = max(best, int(m.group(2)))
    return best


def load_learnings(backlog_path) -> dict:
    raw = _read_json(learnings_path(backlog_path))
    if raw is None:
        return _empty_learnings()
    if (not isinstance(raw, dict) or not isinstance(raw.get("principles"), list)
            or not isinstance(raw.get("events"), list)):
        raise core.BacklogError("learnings.json has an unexpected shape")
    counters = raw.get("counters") if isinstance(raw.get("counters"), dict) else {}
    # A hand-edited file may lack counters, or lag behind its own ids.
    raw["counters"] = {
        "event": max(int(counters.get("event") or 0), _highest(raw["events"])),
        "principle": max(int(counters.get("principle") or 0), _highest(raw["principles"])),
    }
    raw.setdefault("version", VERSION)
    return raw


def _save_learnings(backlog_path, learnings: dict) -> None:
    ensure_state_dir(backlog_path)
    _write_json(learnings_path(backlog_path), learnings)


def _clean_reason(reason) -> str:
    if reason is None:
        return ""
    if not isinstance(reason, str):
        raise core.BacklogError("reason must be a string")
    return reason.strip()[:MAX_REASON]


def _new_event(learnings, *, source, item_id, item_name, frm, proposed, to, reason, now) -> dict:
    if source not in SOURCES:
        raise core.BacklogError(f"source must be one of {', '.join(SOURCES)}")
    for label, value, optional in (("from", frm, False), ("to", to, False),
                                   ("proposed", proposed, True)):
        if value is None and optional:
            continue
        if value not in LEVELS:
            raise core.BacklogError(f"{label} must be one of {', '.join(LEVELS)}")
    learnings["counters"]["event"] += 1
    event = {
        "id": f"L-{learnings['counters']['event']:03d}",
        "at": now or core.now_iso(),
        "source": source,
        "itemId": item_id,
        "itemName": item_name,
        "from": frm,
        "proposed": proposed,
        "to": to,
        "reason": _clean_reason(reason),
        "distilled": False,
    }
    learnings["events"].append(event)
    return event


def add_event(backlog_path, *, source, item_id, item_name, frm, proposed, to,
              reason, now=None) -> dict:
    learnings = load_learnings(backlog_path)
    event = _new_event(learnings, source=source, item_id=item_id, item_name=item_name,
                       frm=frm, proposed=proposed, to=to, reason=reason, now=now)
    _save_learnings(backlog_path, learnings)
    return event


def record_manual_change(backlog_path, data, item_id, frm, to, reason, now=None) -> dict:
    """The operator changed a priority by hand in the editor."""
    item = core.get_item(data, item_id)          # raises on an unknown id
    if frm == to:
        raise core.BacklogError("from and to are the same priority")
    return add_event(backlog_path, source="manual-change", item_id=item_id,
                     item_name=item["name"], frm=frm, proposed=None, to=to,
                     reason=reason, now=now)


def add_principle(backlog_path, text, from_events=(), now=None) -> dict:
    """Record a general rule distilled from events, and mark those events so
    later runs read the rule instead of the raw events."""
    if not isinstance(text, str) or not text.strip():
        raise core.BacklogError("principle text is empty")
    learnings = load_learnings(backlog_path)
    wanted = list(from_events or [])
    by_id = {e["id"]: e for e in learnings["events"]}
    unknown = [i for i in wanted if i not in by_id]
    if unknown:
        raise core.BacklogError(f"no such learning event: {', '.join(unknown)}")
    learnings["counters"]["principle"] += 1
    principle = {
        "id": f"P-{learnings['counters']['principle']:03d}",
        "text": text.strip(),
        "createdAt": now or core.now_iso(),
        "fromEvents": wanted,
    }
    learnings["principles"].append(principle)
    for i in wanted:
        by_id[i]["distilled"] = True
    _save_learnings(backlog_path, learnings)
    return principle


def delete_learning(backlog_path, learning_id) -> None:
    m = _LEARNING_ID.match(str(learning_id or ""))
    if not m:
        raise core.BacklogError(f"not a learning id: {learning_id}")
    learnings = load_learnings(backlog_path)
    key = "events" if m.group(1) == "L" else "principles"
    kept = [e for e in learnings[key] if e.get("id") != learning_id]
    if len(kept) == len(learnings[key]):
        raise core.BacklogError(f"no learning with id {learning_id}")
    learnings[key] = kept
    _save_learnings(backlog_path, learnings)


# -------------------------------------------------------------- scoring ----

def open_items(data: dict) -> list:
    return [it for it in data.get("items", []) if it.get("status") in OPEN_STATUSES]


def distribution(items) -> dict:
    counts = {level: 0 for level in LEVELS}
    for it in items:
        if it.get("priority") in counts:
            counts[it["priority"]] += 1
    return counts


def dependents_map(data: dict) -> dict:
    """id -> ids of OPEN items that directly depend on it. Only open blockers
    are keys: a shipped blocker has nothing left to prioritize."""
    open_ids = {it["id"] for it in open_items(data)}
    out: dict = {}
    for it in open_items(data):
        for dep in it.get("dependencies", []):
            if dep in open_ids:
                out.setdefault(dep, []).append(it["id"])
    return out


def normalize_settings(settings) -> dict:
    """Defaults merged with `settings`, validated. Raises BacklogError."""
    out = copy.deepcopy(DEFAULT_SETTINGS)
    if settings is None:
        return out
    if not isinstance(settings, dict):
        raise core.BacklogError("settings must be an object")
    unknown = [k for k in settings if k not in DEFAULT_SETTINGS]
    if unknown:
        raise core.BacklogError(f"unknown setting(s): {', '.join(unknown)}")
    for key in _PCT_KEYS:
        if key in settings:
            v = settings[key]
            if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 100:
                raise core.BacklogError(f"{key} must be a whole number from 0 to 100")
            out[key] = v
    if "weights" in settings:
        w = settings["weights"]
        if not isinstance(w, dict) or set(w) != set(DIMENSIONS):
            raise core.BacklogError(f"weights must have exactly: {', '.join(DIMENSIONS)}")
        for dim in DIMENSIONS:
            v = w[dim]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
                raise core.BacklogError(f"weight {dim} must be a number >= 0")
        if sum(w.values()) <= 0:
            raise core.BacklogError("weights must not all be zero")
        out["weights"] = {dim: w[dim] for dim in DIMENSIONS}
    return out


def validate_scores(scores, data: dict) -> list:
    """Human-readable problems with a scores file. Empty list == valid: every
    open item scored exactly once, nothing else scored, values in range."""
    if not isinstance(scores, dict) or not isinstance(scores.get("items"), list):
        return ['scores must be an object with an "items" list']
    status_by_id = {it["id"]: it["status"] for it in data.get("items", [])}
    problems: list = []
    seen: set = set()
    for n, entry in enumerate(scores["items"]):
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
            problems.append(f"items[{n}]: must be an object with an id")
            continue
        iid = entry["id"]
        if iid in seen:
            problems.append(f"{iid}: scored more than once")
            continue
        seen.add(iid)
        if iid not in status_by_id:
            problems.append(f"{iid}: no such item")
            continue
        if status_by_id[iid] not in OPEN_STATUSES:
            problems.append(f"{iid}: is {status_by_id[iid]}; only open items are scored")
            continue
        for dim in DIMENSIONS:
            v = entry.get(dim)
            if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 10:
                problems.append(f"{iid}: {dim} must be a whole number from 0 to 10")
        why = entry.get("rationale")
        if not isinstance(why, str) or not why.strip() or len(why.strip()) > MAX_RATIONALE:
            problems.append(
                f"{iid}: rationale must be 1 to {MAX_RATIONALE} characters of text")
        again = entry.get("reconsider")
        if again is not None and (not isinstance(again, str)
                                  or len(again.strip()) > MAX_RATIONALE):
            problems.append(
                f"{iid}: reconsider must be text of at most {MAX_RATIONALE} characters")
    missing = [it["id"] for it in open_items(data) if it["id"] not in seen]
    if missing:
        problems.append(f"not scored: {', '.join(missing)}")
    return problems


def _id_number(item_id: str) -> int:
    m = core.ID_RE.match(item_id)
    return int(m.group(1)) if m else 0


def _threshold_level(score: float) -> str:
    for level, floor in THRESHOLDS:
        if score >= floor:
            return level
    return "low"


def standing_decisions(backlog_path, data: dict) -> dict:
    """item id -> the operator's own latest decision on an open item, while the
    item is still at the level that decision put it at.

    A decision is a learning event: a proposed change the operator rejected, or
    a priority they changed by hand. Its `to` is the level they chose. Once the
    item has moved off that level by another route, the decision no longer
    describes it and is not listed. A distilled event still counts: distilling
    turns the reasoning into a principle, it does not withdraw the decision."""
    latest: dict = {}
    for event in load_learnings(backlog_path)["events"]:
        if isinstance(event, dict) and isinstance(event.get("itemId"), str):
            latest[event["itemId"]] = event          # events are stored oldest first
    out: dict = {}
    for item in open_items(data):
        event = latest.get(item["id"])
        if event is None or event.get("to") != item["priority"]:
            continue
        out[item["id"]] = {"event": event.get("id"), "at": event.get("at"),
                           "source": event.get("source"), "level": item["priority"],
                           "reason": event.get("reason") or ""}
    return out


def build_proposal(data: dict, scores, settings=None, now=None, decisions=None) -> dict:
    """Turn AI scores into a proposal. Deterministic: same inputs, same output.

    1. own score      weighted mean of the three dimensions, 0..10
    2. blockers lift  an item is worth at least as much as anything that
                      depends on it (transitively)
    3. rank           by effective score; a blocker ahead of what it blocks
    4. thresholds     an item must earn its level
    5. ceilings       critical and high are capped; overflow moves down
    6. floor          the bottom of the ranking is low, at least this many

    7. decisions      an item the operator has placed themselves is HELD there
                      (`decisions`, from standing_decisions): it is listed in
                      `held`, not `changes`, unless its scores entry carries
                      `reconsider`, the fact that is new since that decision

    Steps 4-6 assign levels monotonically along the ranking, and step 3 ranks a
    blocker at or ahead of its dependents, so an open item is never at a lower
    level than an open item that depends on it. Step 7 can break that, and can
    take a level past its ceiling, exactly as a rejected row can: the operator's
    own decision outranks the arithmetic.
    """
    settings = normalize_settings(settings)
    problems = validate_scores(scores, data)
    if problems:
        raise core.BacklogError("invalid scores:\n  - " + "\n  - ".join(problems))

    items = open_items(data)
    by_id = {it["id"]: it for it in items}
    entry = {e["id"]: e for e in scores["items"]}
    weights = settings["weights"]
    total = sum(weights.values())
    own = {
        iid: round(sum(weights[d] * entry[iid][d] for d in DIMENSIONS) / total, 2)
        for iid in by_id
    }

    dependents = dependents_map(data)
    eff: dict = {}
    lifted: dict = {}
    reach: dict = {}

    def visit(iid: str) -> None:
        if iid in eff:
            return
        best, via, seen = own[iid], None, set()
        for dep in dependents.get(iid, []):
            visit(dep)
            seen.add(dep)
            seen |= reach[dep]
            if eff[dep] > best:
                best, via = eff[dep], dep
        eff[iid], lifted[iid], reach[iid] = best, via, seen

    for iid in by_id:
        visit(iid)

    rank = sorted(by_id, key=lambda i: (-eff[i], -len(reach[i]), -own[i], _id_number(i), i))

    n = len(rank)
    critical_cap = max(1, n * settings["criticalMaxPct"] // 100)
    high_cap = max(1, n * settings["highMaxPct"] // 100)
    low_floor = n * settings["lowMinPct"] // 100

    level: dict = {}
    capped: set = set()
    floored: set = set()
    counts = {lv: 0 for lv in LEVELS}
    for iid in rank:
        lv = _threshold_level(eff[iid])
        if lv == "critical" and counts["critical"] >= critical_cap:
            lv = "high"
            capped.add(iid)
        if lv == "high" and counts["high"] >= high_cap:
            lv = "medium"
            capped.add(iid)
        level[iid] = lv
        counts[lv] += 1
    for iid in reversed(rank):
        if counts["low"] >= low_floor:
            break
        if level[iid] != "low":
            counts[level[iid]] -= 1
            counts["low"] += 1
            level[iid] = "low"
            floored.add(iid)

    decisions = decisions or {}
    changes, unchanged, held = [], [], []
    for iid in rank:
        item = by_id[iid]
        why = entry[iid]["rationale"].strip()
        if level[iid] == item["priority"]:
            unchanged.append({"id": iid, "priority": item["priority"],
                              "score": own[iid], "rationale": why})
            continue
        decision = decisions.get(iid)
        again = (entry[iid].get("reconsider") or "").strip() if decision else ""
        if decision and not again:
            held.append({"id": iid, "name": item["name"], "priority": item["priority"],
                         "wouldBe": level[iid], "score": own[iid], "rationale": why,
                         "liftedBy": lifted[iid], "capped": iid in capped,
                         "floored": iid in floored, "decision": dict(decision)})
            counts[level[iid]] -= 1
            counts[item["priority"]] += 1
            continue
        changes.append({
            "id": iid,
            "name": item["name"],
            "from": item["priority"],
            "to": level[iid],
            "score": own[iid],
            "effectiveScore": eff[iid],
            "scores": {d: entry[iid][d] for d in DIMENSIONS},
            "rationale": why,
            "liftedBy": lifted[iid],
            "capped": iid in capped,
            "floored": iid in floored,
            "reverses": dict(decision) if decision else None,
            "reconsider": again,
        })

    return {
        "version": VERSION,
        "generatedAt": now or core.now_iso(),
        "settings": settings,
        "openCount": n,
        "limits": {"criticalMax": critical_cap, "highMax": high_cap, "lowMin": low_floor},
        "before": distribution(items),
        "after": counts,
        "changes": changes,
        "unchanged": unchanged,
        "held": held,
    }


# ------------------------------------------------------------- proposal ----

def load_proposal(backlog_path):
    raw = _read_json(proposal_path(backlog_path))
    if raw is None:
        return None
    if not isinstance(raw, dict) or not isinstance(raw.get("changes"), list):
        raise core.BacklogError("proposal.json has an unexpected shape")
    return raw


def save_proposal(backlog_path, proposal: dict) -> None:
    ensure_state_dir(backlog_path)
    _write_json(proposal_path(backlog_path), proposal)


def _delete_proposal(backlog_path) -> None:
    try:
        proposal_path(backlog_path).unlink()
    except FileNotFoundError:
        pass
    except OSError as e:
        raise core.BacklogError(f"could not remove proposal.json: {e}")


def _stale_reason(change: dict, by_id: dict):
    """Why a proposed change can no longer be applied, or None if it can."""
    item = by_id.get(change.get("id"))
    if item is None:
        return "item no longer exists"
    if item["status"] not in OPEN_STATUSES:
        return f"item is {item['status']}"
    if item["priority"] != change.get("from"):
        return f"priority is now {item['priority']}"
    return None


def annotate_stale(proposal: dict, data: dict) -> dict:
    """A copy of the proposal as it stands against the backlog NOW: every
    change gets `stale` (+ `staleReason`), `before` is the current
    distribution, and `after` applies only the changes that are not stale."""
    out = copy.deepcopy(proposal)
    by_id = {it["id"]: it for it in data.get("items", [])}
    before = distribution(open_items(data))
    after = dict(before)
    for change in out["changes"]:
        why = _stale_reason(change, by_id)
        change["stale"] = why is not None
        if why is not None:
            change["staleReason"] = why
        else:
            after[change["from"]] -= 1
            after[change["to"]] += 1
    out["before"], out["after"] = before, after
    return out


def decide(backlog_path, data: dict, accept_ids, rejections, now=None) -> dict:
    """Apply the operator's decisions on the pending proposal.

    Accepted changes are written to the backlog; rejected ones become learning
    events. Stale changes are skipped either way. The backlog is saved first
    and exactly once, so a backlog that fails validation leaves the learnings
    and the proposal untouched. Everything is validated before anything is
    changed, in memory or on disk."""
    proposal = load_proposal(backlog_path)
    if proposal is None:
        raise core.BacklogError("there is no pending proposal")
    if not isinstance(accept_ids, list) or not all(isinstance(i, str) for i in accept_ids):
        raise core.BacklogError("accept must be a list of item ids")
    if not isinstance(rejections, list):
        raise core.BacklogError("reject must be a list of {id, reason}")
    reasons: dict = {}
    for r in rejections:
        if not isinstance(r, dict) or not isinstance(r.get("id"), str):
            raise core.BacklogError("each rejection must be an object with an id")
        if r["id"] in reasons:
            raise core.BacklogError(f"{r['id']} is rejected more than once")
        reasons[r["id"]] = _clean_reason(r.get("reason"))
    if len(set(accept_ids)) != len(accept_ids):
        raise core.BacklogError("an id is accepted more than once")
    both = [i for i in accept_ids if i in reasons]
    if both:
        raise core.BacklogError(f"both accepted and rejected: {', '.join(both)}")
    changes = {c["id"]: c for c in proposal["changes"]}
    unknown = [i for i in list(accept_ids) + list(reasons) if i not in changes]
    if unknown:
        raise core.BacklogError(f"not in the pending proposal: {', '.join(unknown)}")

    by_id = {it["id"]: it for it in data.get("items", [])}
    stale = {cid: why for cid, c in changes.items()
             for why in [_stale_reason(c, by_id)] if why is not None}

    applied, skipped = [], []
    for iid in accept_ids:
        if iid in stale:
            skipped.append({"id": iid, "why": stale[iid]})
            continue
        core.edit_item(data, iid, priority=changes[iid]["to"], _updated_at=now)
        applied.append(iid)
    if applied:
        core.save(Path(backlog_path), data)

    rejected = 0
    if any(iid not in stale for iid in reasons):
        learnings = load_learnings(backlog_path)
        for iid, reason in reasons.items():
            if iid in stale:
                continue
            c = changes[iid]
            _new_event(learnings, source="proposal-rejected", item_id=iid,
                       item_name=c.get("name", ""), frm=c["from"], proposed=c["to"],
                       to=c["from"], reason=reason, now=now)
            rejected += 1
        _save_learnings(backlog_path, learnings)
    for iid in reasons:
        if iid in stale:
            skipped.append({"id": iid, "why": stale[iid]})

    decided = set(accept_ids) | set(reasons) | set(stale)
    proposal["changes"] = [c for c in proposal["changes"] if c["id"] not in decided]
    if proposal["changes"]:
        save_proposal(backlog_path, proposal)
    else:
        _delete_proposal(backlog_path)
    return {"applied": applied, "skipped": skipped, "rejected": rejected}


# ------------------------------------------------- views for the callers ----

def context(backlog_path, data: dict) -> dict:
    """Everything the skill needs to score the backlog, as one JSON object."""
    learnings = load_learnings(backlog_path)
    items = open_items(data)
    return {
        "goals": read_goals(backlog_path),
        "goalsPath": str(goals_path(backlog_path)),
        "items": items,
        "dependents": dependents_map(data),
        "distribution": distribution(items),
        "closedCount": len(data.get("items", [])) - len(items),
        "learnings": {
            "principles": learnings["principles"],
            "events": [e for e in learnings["events"] if not e.get("distilled")],
        },
        "decisions": [dict(itemId=iid, **d)
                      for iid, d in standing_decisions(backlog_path, data).items()],
        "pendingProposal": load_proposal(backlog_path) is not None,
        "defaults": copy.deepcopy(DEFAULT_SETTINGS),
    }


def state(backlog_path, data: dict, root=None) -> dict:
    """What the editor's Auto-prioritize tab renders."""
    gp = goals_path(backlog_path)
    shown = str(gp)
    if root is not None:
        try:
            shown = gp.resolve().relative_to(Path(root).resolve()).as_posix()
        except (ValueError, OSError):
            pass
    proposal = load_proposal(backlog_path)
    return {
        "goals": {"text": read_goals(backlog_path), "path": shown},
        "proposal": annotate_stale(proposal, data) if proposal is not None else None,
        "learnings": load_learnings(backlog_path),
    }
