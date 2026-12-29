# skills/new-product-backlog/scripts/factory_intake.py
"""How items enter and leave the factory, in code. Pure stdlib.

- The daily selection: which open items enter at groom (candidates,
  capacity, take, select).
- The closing of finished items: shipped moves to done, discarded leaves,
  an item at done that is open again goes back to groom (close_finished).
- The memory of past grooming: an item that leaves keeps its groom and
  triage records in factory/groomed.json, keyed by its id and creation
  time, so a later selection puts them back (remember, remembered,
  forget_closed). The file is git-ignored. A failure to read or write it is
  never an error for the caller: the item is simply groomed afresh.
- The operator's review of an item waiting at decide: accept, send back,
  remove (review); an Accept of a split or merge card carries it out (new
  rows for the parts, or the item noted on the one it duplicates); the "may
  be out of date" signal on a waiting item (stale), and the two shares of
  settled reviews (shares).
- The two counts the selection's limits apply to: what waits on the
  operator and what is in flight (waiting, in_flight, capacity).
- An item marked manual only (`manualOnly`, a person builds it) is never
  selected, and an open one leaves the factory in the save that marks it
  (hand_over, handed_over); the tick takes out one that came with a git pull
  (settle_manual).
- The operator's removal of a door the door check no longer finds
  (clear_door).

The tick (factory.py) calls close_finished on every tick after the stop
switch, and select once a day after the job. It writes their events and
commits their lines. The CLI and the server call review under the write
lock and commit or note the line it returns; factory.status calls stale and
shares. This module must not import factory.py at load: factory.py imports
it.
"""
from __future__ import annotations

import copy
import sys
import threading
import time
from datetime import timedelta
from pathlib import Path

import core
import factory_asks as asks
import factory_decisions as decisions
import factory_doors as doors
import factory_events as events
import factory_git as fgit
import factory_jobs
import factory_noticed as noticed
import factory_stages as stages
import factory_steps as steps_of
import factory_store as store
import factory_triage as triage_stage

OPEN_STATUSES = ("new", "pending")
CLOSED_STATUSES = ("shipped", "discarded")
MEMORY_RECORDS = ("groom", "triage")


def _order(item) -> tuple:
    """By priority, then the operator's items before those the factory
    proposed itself, then by id."""
    return (core.PRIORITIES.index(item["priority"]), noticed.proposed(item),
            int(core.ID_RE.match(item["id"]).group(1)))


# ------------------------------------------------------------ selection ----

def candidates(data: dict, cfg: dict, today) -> list:
    """Open items that may enter the factory, highest priority first, then
    those the factory did not propose itself, then lowest id. An item qualifies
    when it has no factory object, is not marked manual only
    (core.is_manual), is not in stages.select.exclude, has every dependency shipped, has no
    do-not-build-before date after `today` (a datetime.date, the computer's
    local date), and no open step of the operator's comes before its build or
    is all of it (factory_steps.holds)."""
    exclude = set(cfg["stages"]["select"]["exclude"])
    status = {item["id"]: item.get("status") for item in data["items"]}
    day = today.isoformat()
    found = [item for item in data["items"]
             if item.get("status") in OPEN_STATUSES
             and not item.get("factory")
             and not core.is_manual(item)
             and item["id"] not in exclude
             and not steps_of.holds(item)
             and all(status.get(dep) == "shipped" for dep in item.get("dependencies") or [])
             and (not item.get("doNotBuildBefore") or item["doNotBuildBefore"] <= day)]
    found.sort(key=_order)
    return found


def _counted(item) -> bool:
    """Whether the item takes a place in the factory. One whose build waits
    for a step of the operator's (factory_steps.held) takes none: a check on
    a live site can take weeks and must not stop the rest."""
    return (bool(item.get("factory")) and item["factory"].get("stage") != "done"
            and not steps_of.held(item))


def in_factory(data: dict) -> int:
    """Items in the factory that take a place (_counted)."""
    return sum(1 for item in data["items"] if _counted(item))


NEVER_RUN = ("decide", "done", "parked")    # factory.SKIP_STAGES: no handler ever runs them


def _registry(cfg: dict, registry) -> dict:
    """The stage handlers that are switched on: `registry` as the tick gives
    it, else factory_stages.STAGES under `cfg`."""
    return stages.switched_on(cfg, stages.STAGES) if registry is None else registry


def factory_moves(pull: dict, build_mode: str) -> bool:
    """Whether the factory takes a pull request the rest of the way by
    itself: the factory's to merge (who factory), not taken over, and open
    on GitHub, or local while build mode `build_mode` is on (the tick
    pushes it then). `pull` is a factory_merge.pulls entry, or anything
    with its "state", "who" and "takenOver". The one rule: the in-flight
    count (_flying) and the command line's pull request lines read it."""
    state = pull.get("state")
    return (pull.get("who") == "factory" and pull.get("takenOver") is not True
            and (state == "open" or (state == "local" and build_mode == "on")))


def _flying(item, cfg: dict, registry: dict) -> bool:
    """Whether `item` is in flight: open, and at a stage whose handler is
    switched on, or at merge with a pull request the factory moves by
    itself (factory_moves)."""
    obj = item["factory"]
    if item.get("status") in CLOSED_STATUSES:
        return False                    # no tick runs it: the next one closes it
    stage = obj.get("stage")
    if stage == "merge":
        pr = obj.get("pr") if isinstance(obj.get("pr"), dict) else {}
        return factory_moves(pr, store.stage_mode(cfg, "build"))
    return stage in registry and stage not in NEVER_RUN


def in_flight(data: dict, cfg: dict, stages=None) -> int:
    """Items in flight (the spec's decision 13): at a stage whose handler is
    switched on (`stages`, the tick's registry; by default the real one
    under `cfg`), or at merge with a pull request the factory merges."""
    registry = _registry(cfg, stages)
    return sum(1 for item in data["items"] if _counted(item) and _flying(item, cfg, registry))


def waiting(data: dict, cfg: dict, stages=None) -> int:
    """Items waiting on the operator: every other item in the factory that
    is not done (at decide, parked, a pull request a person merges or
    pushes, an item at a stage that is switched off)."""
    registry = _registry(cfg, stages)
    return sum(1 for item in data["items"]
               if _counted(item) and not _flying(item, cfg, registry))


def two_limits(cfg: dict) -> bool:
    """Whether the in-flight limit applies: only while build is switched on.
    With build off the count is 0.16.0's (the spec's Settled 9)."""
    return store.stage_mode(cfg, "build") != "off"


def capacity(data: dict, cfg: dict, stages=None) -> int:
    """How many more items the factory takes, never below 0. While build is
    off: stages.select.limit less every item in the factory that is not
    done, as 0.16.0 counted it. While build is on: the lesser of
    stages.select.limit less what waits on the operator and
    stages.select.inFlight less what is in flight."""
    select = cfg["stages"]["select"]
    if not two_limits(cfg):
        return max(select["limit"] - in_factory(data), 0)
    return max(min(select["limit"] - waiting(data, cfg, stages),
                   select["inFlight"] - in_flight(data, cfg, stages)), 0)


def selected_on(data: dict, day) -> int:
    """Items in the factory whose selectedAt falls on UTC day `day`."""
    if not day:
        return 0
    return sum(1 for item in data["items"]
               if str((item.get("factory") or {}).get("selectedAt") or "").startswith(day))


def take(data: dict, cfg: dict, today, day=None, stages=None) -> list:
    """The items a selection takes: the first candidates, as many as the
    smallest of stages.select.perDay and the capacity (`stages` as for
    capacity). When `day` (a UTC day, YYYY-MM-DD) is given, the items
    already selected on it count against perDay, so a selection that died
    before its state was saved does not take a second batch."""
    allowed = cfg["stages"]["select"]["perDay"] - selected_on(data, day)
    count = max(min(allowed, capacity(data, cfg, stages)), 0)
    return candidates(data, cfg, today)[:count]


def _items_are(n: int) -> str:
    return f"{n} item is" if n == 1 else f"{n} items are"


def empty_reason(data: dict, cfg: dict, today, day=None, stages=None, state=None) -> str:
    """Why take() returns nothing, in a few plain words. When the capacity
    is 0 it names the limit reached: while build is off 0.16.0's "the
    factory is full", else what waits on the operator first. With the
    tick's `state`, an in-flight limit whose every place is held by items
    at stages the tick sets aside (state["notNow"]) says so, with each
    stage's detail: such an item is never an attempt, so it holds its place
    until the reason goes. Which items count does not change."""
    select = cfg["stages"]["select"]
    if capacity(data, cfg, stages) == 0:
        if not two_limits(cfg):
            return f"the factory is full ({in_factory(data)} of {select['limit']})"
        found = waiting(data, cfg, stages)
        if found >= select["limit"]:
            return f"{_items_are(found)} waiting on you (the limit is {select['limit']})"
        return (f"{_items_are(in_flight(data, cfg, stages))} in flight "
                f"(the limit is {select['inFlight']})" + _set_aside(data, cfg, stages, state))
    if select["perDay"] == 0:
        return "perDay is 0"
    if selected_on(data, day) >= select["perDay"]:
        return f"today's {select['perDay']} are taken"
    return "no open item is ready"


def _set_aside(data, cfg, stages, state) -> str:
    """"; <stage> is set aside: <detail>" for each stage the in-flight items
    are at, when every one of those stages is in state["notNow"]; else ""."""
    not_now = (state or {}).get("notNow") if isinstance(state, dict) else None
    if not isinstance(not_now, dict) or not not_now:
        return ""
    registry = _registry(cfg, stages)
    held = {item["factory"].get("stage") for item in data["items"]
            if _counted(item) and _flying(item, cfg, registry)}
    if not held or not all(isinstance(not_now.get(stage), dict) for stage in held):
        return ""
    order = [stage for stage in core.FACTORY_STAGES if stage in held]
    return "".join(f"; {stage} is set aside: "
                   + fgit.clean(str(not_now[stage].get("detail") or not_now[stage].get("check")))
                   for stage in order)


def select(backlog_path, cfg: dict, state: dict, now, today, jobs=None, stages=None):
    """The day's selection. Runs at most once per UTC day (state["daily"]
    ["selected"]), and only once the day's jobs are settled (`jobs` as for
    factory_jobs.day_settled). `stages` is the registry the tick switched
    on, for the two counts (capacity).

    Mode on: every item taken gets {"stage": "groom", "stageSince",
    "attempts": {}, "selectedAt"} plus the records remembered() returns,
    in one save under core.write_lock. Mode report: no write. Both mark the
    day selected, also when nothing was taken. Mode off: nothing at all, and
    the day stays unselected, so a switch to on or report during the day
    takes effect on the next tick.

    Returns None when nothing was taken (or nothing ran), else {"mode": "on"
    or "report", "ids": [taken ids], "event": (type, fields), "line": the
    commit line or None}. The caller saves the state, then writes the event,
    then commits the line."""
    daily = factory_jobs.today(state, now)
    if daily.get("selected") or not factory_jobs.day_settled(cfg, state, jobs):
        return None
    mode = cfg["stages"]["select"]["mode"]
    if mode == "off":
        return None
    day = store.iso(now)[:10]
    ids = []
    if mode == "report":
        ids = [item["id"] for item in take(core.load(backlog_path), cfg, today, day, stages)]
    elif mode == "on":
        with core.write_lock(backlog_path):
            data = core.load(backlog_path)
            for item in take(data, cfg, today, day, stages):
                _enter(backlog_path, data, item, now)
                ids.append(item["id"])
            if ids:
                core.save(backlog_path, data)
    daily["selected"] = True
    if not ids:
        return None
    if mode == "report":
        return {"mode": mode, "ids": ids, "event": ("selection-reported", {"items": ids}),
                "line": None}
    return {"mode": mode, "ids": ids, "event": ("selected", {"items": ids}),
            "line": "factory: selected " + ", ".join(ids)}


def _enter(backlog_path, data, item, now) -> None:
    """Put `item` at groom in `data`, with its remembered records when the
    row takes them. A remembered record the row refuses is left out.

    A row that carries no decision record also loses the brief's Decisions
    and Assumptions sections, in the same write: they are answers from an
    earlier stay (factory.leave keeps them, since an item taken out may be
    built by hand from them), and a reused groom and triage could otherwise
    send them to build."""
    at = store.iso(now)
    fresh = {"stage": "groom", "stageSince": at, "attempts": {}, "selectedAt": at}
    memory = remembered(backlog_path, item)
    entered = False
    if memory:
        try:
            core.set_factory(data, item["id"], dict(fresh, **memory))
            entered = True
        except core.BacklogError:
            pass                        # a damaged memory: groomed afresh
    if not entered:
        core.set_factory(data, item["id"], fresh)
    shed_sections(data, item["id"])


def shed_sections(data: dict, item_id: str) -> None:
    """Remove the brief's "Decisions" and "Assumptions" sections from an
    item in the factory whose row carries no decision record: no answer
    stands behind them (it left, and came back by a selection or by
    factory set-stage), and a brief that still says them would be built
    from. Writes nothing when there is nothing to remove."""
    row = core.get_item(data, item_id)
    if any(key in (row.get("factory") or {}) for key in core.DECISION_RECORD_KEYS):
        return
    described = row.get("description") or ""
    stripped = stages.without_sections(described)
    if stripped != described:
        core.edit_item(data, item_id, description=stripped)


# ------------------------------------------------------- closed items ----

REOPENED_CONCERN = "Reopened after the factory closed it as done"


def _finished(data: dict) -> list:
    return [item for item in data["items"] if item.get("factory") and (
        item.get("status") == "discarded"
        or (item.get("status") == "shipped" and item["factory"].get("stage") != "done")
        or (item.get("status") in OPEN_STATUSES and item["factory"].get("stage") == "done"))]


def close_finished(backlog_path, now) -> list:
    """Settle the items in the factory whose status closed them: a shipped
    item moves to done (its record kept), a discarded one leaves the factory
    (its groom and triage remembered first). Returns one ("closed", {"item",
    "status"}) event per item, for the caller to write.

    An item at done whose status is open again (the operator undid the
    factory's close) goes back to groom, its records kept, with the concern
    REOPENED_CONCERN, so the next groom reads it again with that concern in
    front of the model. Its event is ("reopened", {"item", "status"}).

    All rows change in one save under core.write_lock; with nothing to
    settle, no lock is taken and nothing is written."""
    if not _finished(core.load(backlog_path)):
        return []
    from factory import _entered, _staged   # here: factory.py imports this module
    from factory_wireframe import unasked   # here: factory_stages loads it
    found = []
    with core.write_lock(backlog_path):
        data = core.load(backlog_path)
        for item in _finished(data):
            gone = None
            if item["status"] == "shipped":
                drawing = item["factory"].get("wireframe")      # no request for a mock page stays
                core.set_factory(data, item["id"], _entered(
                    item["factory"], "done",
                    {"wireframe": unasked(drawing)} if isinstance(drawing, dict) else {}, now))
            elif item["status"] in OPEN_STATUSES:
                core.set_factory(data, item["id"], dict(
                    _staged(item["factory"], "groom", now), concern=REOPENED_CONCERN))
                found.append(("reopened", {"item": item["id"], "status": item["status"]}))
                continue
            else:
                remember(backlog_path, item, now)
                gone = left_on_github(item["factory"])
                core.set_factory(data, item["id"], None)
            found.append(("closed", {"item": item["id"], "status": item["status"]}))
            if gone:
                found.append(("pr-left", dict(item=item["id"], **gone)))   # as factory leave says
        if found:
            core.save(backlog_path, data)
    return found


def closed_line(found: list) -> str:
    """The commit line for what close_finished returned."""
    parts = []
    for kind in ("closed", "reopened"):
        named = [f"{fields['item']} ({fields['status']})" for type_, fields in found
                 if type_ == kind]
        if named:
            parts.append(kind + " " + ", ".join(named))
    return "factory: " + "; ".join(parts)


# --------------------------------------------------------- manual only ----

def _handed(item) -> bool:
    """Whether an item marked manual only still stands in the factory. A
    closed one keeps its record: it says how it was built."""
    return (core.is_manual(item) and bool(item.get("factory"))
            and item.get("status") in OPEN_STATUSES)


def hand_over(backlog_path, data: dict, item_id: str, now=None):
    """Take an open item that is marked manual only out of the factory in
    `data`, at whatever stage, as factory leave does: its groom and triage are
    remembered and its record goes. The caller holds core.write_lock, saves
    `data` and then calls handed_over with the answer. None when the item is
    not such an item, or not in the factory."""
    item = core.get_item(data, item_id)
    if not _handed(item):
        return None
    gone = left_on_github(item["factory"])
    core.set_factory(data, item_id, None)
    remember(backlog_path, item, now)
    return {"item": item_id, "gone": gone}


def handed_over(backlog_path, out, now=None):
    """After the save: the left event of an item hand_over took out, and the
    pr-left one when something stays on GitHub. Returns the sentence that
    tells the operator, or None when `out` is None."""
    if out is None:
        return None
    try:
        events.append(backlog_path, "left", now=now, item=out["item"], why="manual-only")
    except OSError as e:                # a log that cannot be written undoes no save
        print(f"factory: the left event was not written: {e}", file=sys.stderr)
    said = f"{out['item']} left the factory: you build it now"
    if out["gone"] is not None:
        _left_event(backlog_path, now, out["item"], out["gone"])
        said += ". " + left_words(out["gone"])
    return said


def settle_manual(backlog_path, now) -> list:
    """A step of the tick, before any other work on an item: take out each
    open item that is marked manual only and still has a factory record (it
    came with a git pull). Returns the lines to commit. One save under
    core.write_lock; with nothing to do no lock is taken."""
    if not any(_handed(item) for item in core.load(backlog_path)["items"]):
        return []
    with core.write_lock(backlog_path):
        data = core.load(backlog_path)
        found = [hand_over(backlog_path, data, item["id"], now)
                 for item in list(data["items"]) if _handed(item)]
        if found:
            core.save(backlog_path, data)
    for out in found:
        handed_over(backlog_path, out, now)
    return [f"factory: {out['item']} is manual only, out of the factory" for out in found]


# --------------------------------------------------------- groom memory ----

def remember(backlog_path, item: dict, now=None) -> None:
    """Keep `item`'s groom and triage records in groomed.json, under its id,
    before its factory object is removed. An item with neither is not
    stored. A file that cannot be written is not an error. A file that
    exists but cannot be read is left alone, so the other items' memory is
    not wiped; this item is simply groomed afresh."""
    obj = item.get("factory") or {}
    if not any(obj.get(key) for key in MEMORY_RECORDS):
        return
    try:
        memory = store.load_groomed(backlog_path, strict=True)
    except core.BacklogError:
        return                          # unreadable: never overwritten
    memory[item["id"]] = {"createdAt": item.get("createdAt"),
                          "groom": obj.get("groom"), "triage": obj.get("triage"),
                          "at": store.iso(now or store.now_utc())}
    try:
        store.save_groomed(backlog_path, memory)
    except OSError:
        pass                            # forgotten: the item is groomed afresh


def remembered(backlog_path, item: dict) -> dict:
    """The stored groom and triage records of `item`, when the entry under
    its id has its creation time. Else {}."""
    entry = store.load_groomed(backlog_path).get(item["id"])
    if not (isinstance(entry, dict) and entry.get("createdAt") == item.get("createdAt")):
        return {}
    return {key: entry[key] for key in MEMORY_RECORDS if isinstance(entry.get(key), dict)}


def forget_closed(backlog_path, data: dict) -> list:
    """Drop the entries whose item is gone (deleted, or its id now names an
    item created at another time) or closed. Returns the dropped ids. Writes
    only when something was dropped; a write that fails raises OSError."""
    memory = store.load_groomed(backlog_path)
    if not memory:
        return []
    items = {item["id"]: item for item in data["items"]}
    dropped = []
    for item_id, entry in memory.items():
        item = items.get(item_id)
        if (item is None or item.get("status") in CLOSED_STATUSES
                or not isinstance(entry, dict)
                or entry.get("createdAt") != item.get("createdAt")):
            dropped.append(item_id)
    if dropped:
        store.save_groomed(backlog_path,
                           {k: v for k, v in memory.items() if k not in dropped})
    return dropped


# ------------------------------------------------------ the operator's review ----

REVIEW_ACTIONS = ("accept", "send-back", "remove")
BUILD_BLOCKED = "build-blocked"     # the review reason of a build that stopped on a question
CLOSED_NOTE = (" Done without asking you: in this project the factory settles such questions. To "
               "keep the item, set its status back to new.")
"""On an item that the factory closed on its own word (factory_settle), in
its notes. Once it is open again, its next such card waits for the operator."""
PART_NOTE = " The factory split it without asking you, and does not split a part again."
ONE_CLICK = ("split", "merge")      # groom verdicts one Accept carries out (_split, _merge)
NO_ROUTE = ("done", "retire")       # groom verdicts that end the item's way, with no route


class PartlyDone(core.BacklogError):
    """An answer saved the row, but a later step failed. The message says
    what was and was not done; `line` is the commit line for what was saved."""

    def __init__(self, message: str, line: str):
        super().__init__(message)
        self.line = line


class Changed(core.BacklogError):
    """The item is not where the operator saw it: its stageSince is not the
    `since` the action names. Nothing was written."""


class AlreadyAnswered(Changed):
    """The decision the operator answered as an open one was answered since
    (by another way in, a default or a precedent). Nothing was written."""


def checked_note(action, route, groom, note):
    """Refuse a wrong combination of arguments. The note, stripped, and
    measured after stripping. The server calls this too, before its lock."""
    if action not in REVIEW_ACTIONS:
        raise core.BacklogError("action must be accept, send-back or remove")
    if not isinstance(groom, bool):
        raise core.BacklogError("groom must be true or false")
    if action != "accept" and (route is not None or not groom):
        raise core.BacklogError("a route and groom=false go only with accept")
    if action != "send-back" and note is not None:
        raise core.BacklogError("a note goes only with send-back")
    if route is not None and route not in core.ROUTES:
        raise core.BacklogError("route must be one of " + ", ".join(core.ROUTES))
    if action != "send-back":
        return None
    if not (isinstance(note, str) and note.strip()):
        raise core.BacklogError("a send-back needs a note: what the next groom should look at")
    note = note.strip()
    if len(note) > core.CONCERN_MAX:
        raise core.BacklogError(f"the note must be at most {core.CONCERN_MAX} characters")
    return note


def _waiting(obj: dict) -> bool:
    """Whether the item waits for the operator's review."""
    return obj.get("stage") == "decide" and isinstance(obj.get("review"), dict)


def _proposed(obj: dict) -> dict:
    """What the factory concluded about an item waiting for review: the
    groom's verdict and the route triage proposed (none for a verdict that
    takes no route). {} for an item that is not waiting for review, so the
    shares count only answers to a review."""
    if not _waiting(obj):
        return {}
    groom = obj.get("groom") if isinstance(obj.get("groom"), dict) else {}
    triage = obj.get("triage") if isinstance(obj.get("triage"), dict) else {}
    verdict = groom.get("verdict")
    route = triage.get("route")
    if verdict in NO_ROUTE + ONE_CLICK or route not in core.ROUTES:
        route = None
    return {"groomVerdict": verdict, "routeProposed": route}


def review(backlog_path, item_id: str, action: str, now, by: str, route=None, groom=True,
           note=None, since=None, stale=False) -> dict:
    """The operator's answer to what the factory concluded about an item.

    accept: only for an item waiting at decide with a review. With `groom`,
    the groom's waiting changes are applied to the row as it is now (the
    brief, the revised fields, done as shipped with its commit, retire as
    discarded with its notes line), the record's pending is removed and
    applied set. The route is `route`, else the triage record's; it is
    written to the triage record with confirmedBy `by`, and the item goes
    where it leads (questions or build). A done goes to done; a retire
    leaves the factory. A split adds one new item per part (the original's
    priority, dependencies and do-not-build-before date, a notes line, no
    factory object), points every item that depended on the original at
    every part, and discards the original; a merge discards the item, notes
    it on the item it duplicates and points its dependents there. Both leave
    the factory as a retire does, take no route and need the groom changes,
    and a split is refused when the item's text changed since the groom (its
    hash differs from the record's basis), a merge when the item it
    duplicates is no longer open.
    An item that matched a one-way door (in the triage record, the row
    before the accept or the row after it) is never routed hands-off, and
    the door is written into the triage record. Nor is one the factory
    proposed itself (its origin), unless changes are merged by their risk.
    `by` "factory" is the factory's own accept (factory_settle): what it
    closes says so in its notes. An accept that does not
    apply the groom's waiting changes lowers hands-off to operator-merges:
    the route was scored on text that was not applied. A card the build
    left (build-blocked) is refused: it is sent back with a note or removed.
    A groom record damaged so that its changes cannot be applied is
    refused, naming the way past it.
    So is a rewrite of the name or description when the item's text changed
    since the groom read it (its hash differs from the record's basis): the
    operator's change is never written over; accept without the groom
    changes, or send it back.

    Accept and send-back refuse a damaged file (decisions.refuse_damaged);
    a remove takes a damaged row out.

    send-back: any item in the factory goes to groom, with `note` as its
    concern and its review removed. remove: any item in the factory leaves
    it, its records remembered and the item marked manual only, so it is not
    selected again. An item shipped or discarded by hand is only
    removed: nothing is remembered or marked, and accept and send-back
    refuse it (the next tick closes it, unless it is already at done or no
    tick runs: the factory is switched off or stopped).

    An open item marked manual only is only removed: accept and send-back
    refuse it.

    `stale` says the operator sent the card back because it was out of date
    (the card's "Groom again"): the send-back's event records outOfDate,
    and the shares do not count it as a disagreement.

    `since`, when given, is the item's stageSince as the operator saw it.
    If the item has moved since (it entered a stage again, perhaps with a
    new review), the action raises Changed and writes nothing.

    The caller holds core.write_lock, as for every row write the server makes
    inside writing(): this function takes no lock. One save of the row,
    then one review-settled event. Returns {item,
    action, stage (None once it left), route, status, summary, line}: the
    caller commits or notes `line`; a split adds `split` (the new ids) and a
    merge `mergedInto`, which the review-settled event carries too, with
    `door` when the item had one (carried to the parts or the target). An
    item that leaves the factory (a remove, or an accept of a retire, split
    or merge) with a pull request or a branch on GitHub writes the pr-left
    event after the save and returns `left` (left_words); `line` and
    `summary` of an accept stay as they are. A send-back or remove of a
    split or merge card is marked oneClick in its event (shares). A wrong
    state or argument raises
    BacklogError, and nothing is written. Starts no run, and works whatever
    the factory's switch, stop file, hold or blackout window."""
    path = Path(backlog_path).resolve()
    note = checked_note(action, route, groom, note)
    if since is not None and not isinstance(since, str):
        raise core.BacklogError("since must be a string")
    if not isinstance(stale, bool):
        raise core.BacklogError("stale must be true or false")
    cfg = store.load_config(path)
    data = core.load(path)
    item = core.get_item(data, item_id)
    obj = item.get("factory")
    if not (isinstance(obj, dict) and obj):
        raise core.BacklogError(f"{item_id} is not in the factory")
    if since is not None and since != obj.get("stageSince"):
        raise Changed(f"{item_id} changed since you looked (it is now at "
                      f"{asks.stage_since(obj)}); look "
                      "at it again before you decide")
    closed = item.get("status") in CLOSED_STATUSES
    if closed and action != "remove" and obj.get("stage") == "done":
        raise core.BacklogError(f"{item_id} is already {item['status']} and at done: remove "
                                "takes it out of the factory")
    if closed and action != "remove":
        if cfg["enabled"] and store.stopped(path) is None:
            raise core.BacklogError(f"{item_id} is already {item['status']}: the next tick "
                                    "closes it, or remove takes it out of the factory now")
        raise core.BacklogError(f"{item_id} is already {item['status']}: no tick closes it "
                                "while the factory is switched off or stopped; remove takes "
                                "it out of the factory now")
    if action != "remove" and core.is_manual(item):
        # It came with a pull, and no tick has taken it out yet. An accept would
        # send it on, or split it into parts the factory could pick.
        raise core.BacklogError(f"{item_id} is marked manual only, so the factory leaves it "
                                "alone: remove takes it out of the factory now")
    fields = dict(_proposed(obj), groomApplied=False, agreed=False)
    trial = copy.deepcopy(data)
    gone = None
    if action == "accept":
        import factory_wireframe        # here: factory_stages loads it
        done = _accept(trial, item, cfg, now, by, route, groom, backlog_path)
        fields.update(groomVerdict=done["verdict"], groomApplied=groom,
                      routeProposed=done["proposed"], routeChosen=done["route"],
                      door=done["door"], agreed=groom and done["route"] == done["proposed"])
        if done.get("split"):
            summary = "split into " + ", ".join(done["split"])
            fields["split"] = done["split"]
        elif done.get("mergedInto"):
            summary = f"merged into {done['mergedInto']}"
            fields["mergedInto"] = done["mergedInto"]
        elif done["stage"] is None:
            summary = "accepted, discarded, left the factory"
        elif done["route"] is None:
            summary = f"accepted, shipped, {factory_wireframe.where(done['stage'], cfg)}"
        else:
            goes = "merged by its risk" if done.get("byRisk") else f"route {done['route']}"
            summary = (f"accepted, {goes}, "
                       f"{factory_wireframe.where(done['stage'], cfg)}")
            if done["lowered"]:
                summary += " (hands-off was lowered: the groom changes were not applied)"
        stage, chosen = done["stage"], done["route"]
        if stage is None:               # retire, split, merge: it left the factory
            gone = left_on_github(obj)
    elif action == "send-back":
        from factory import _staged     # here: factory.py imports this module
        decisions.refuse_damaged(data, item_id)
        sent = dict(_staged(obj, "groom", now), concern=note)
        if by == "factory":
            sent["retried"] = True      # the one more look an item gets (factory_settle)
        core.set_factory(trial, item_id, sent)
        stage, chosen, summary = "groom", None, "sent back to groom"
        card = obj.get("review")
        given = card.get("reasons") if isinstance(card, dict) else None
        answered = next((r for r in asks.CARD_ORDER
                         if isinstance(given, list) and r in given), None)
        if answered:
            fields["reason"] = answered     # which card this answers (factory_note)
        if stale:
            fields["outOfDate"] = True
        if fields.get("groomVerdict") in ONE_CLICK:
            fields["oneClick"] = True   # one Accept would have carried it out: a "no"
    else:
        if not closed:
            remember(path, item, now)
        core.set_factory(trial, item_id, None)
        # A closed item is never selected, so it is not marked either.
        if not closed:
            core.edit_item(trial, item_id, manual_only=True)
        summary = "removed" if closed else "removed and marked manual only"
        stage, chosen = None, None
        gone = left_on_github(obj)
        if gone is not None:
            summary += ". " + left_words(gone)
        if fields.get("groomVerdict") in ONE_CLICK:
            fields["oneClick"] = True   # one Accept would have carried it out: a "no"
    core.save(path, trial)
    if gone is not None:
        _left_event(path, now, item_id, gone)
    _settled_event(path, now, dict(fields, item=item_id, action=action, by=by))
    out = {"item": item_id, "action": action, "stage": stage, "route": chosen,
           "status": core.get_item(trial, item_id)["status"], "summary": summary,
           "line": f"factory: {item_id} {summary}"}
    if action == "accept" and done.get("byRisk"):
        out["byRisk"] = True
    if fields.get("split"):
        out["split"] = fields["split"]
        out["line"] = f"factory: {item_id} split into {_and(fields['split'])}"
    elif fields.get("mergedInto"):
        out["mergedInto"] = fields["mergedInto"]
    if gone is not None:
        out["left"] = left_words(gone)  # what stays on GitHub, its own line
    return out


def _and(ids) -> str:
    """"BL-033 and BL-034", "BL-033, BL-034 and BL-035"."""
    ids = list(ids)
    return ids[0] if len(ids) == 1 else ", ".join(ids[:-1]) + " and " + ids[-1]


def left_on_github(obj):
    """What an item leaving the factory leaves on GitHub, from its pull
    request record: {"number", "url" (only one own_address accepts), "branch",
    "closed"} for a pull
    request still open there (state open, or local with a number), for a
    branch pushed with none (number and url None), or for the pushed branch
    of a pull request that was closed (state closed with a pushed head:
    closed true, the branch is still there); else None. Nothing is closed
    or deleted: the operator merges, closes or deletes it there."""
    pr = obj.get("pr") if isinstance(obj, dict) else None
    if not isinstance(pr, dict) or pr.get("state") not in ("open", "local", "closed"):
        return None
    number = pr.get("number")
    has_number = isinstance(number, int) and not isinstance(number, bool) and number >= 1
    pushed = isinstance(pr.get("head"), str) and len(pr["head"]) == 40
    closed = pr.get("state") == "closed"
    if not (pushed if closed else (has_number or pushed)):
        return None                     # a closed one leaves its pushed branch, if any
    # Only an address factory_merge.own_address accepts (a GitHub pull
    # request of this number, in pr.repo when the record names it) is named:
    # the row can arrive with a pull (re-review 3, Minor 9).
    from factory_merge import own_address     # here: factory_merge imports this module
    url = pr.get("url") if has_number and isinstance(pr.get("url"), str) \
        and own_address(pr) else None
    return {"number": number if has_number else None,
            "url": store.one_line(url, core.URL_MAX) if url else None,
            "branch": store.one_line(str(pr.get("branch") or ""), core.PATH_MAX) or None,
            "closed": closed}


def left_words(gone) -> str:
    """The sentence that tells the operator what left_on_github found."""
    if gone.get("closed"):
        number = f" #{gone['number']}" if gone["number"] is not None else ""
        return (f"Its pull request{number} was closed; its branch {gone['branch']} is still "
                "on GitHub: delete it there if you do not want it")
    if gone["number"] is not None:
        where = f" ({gone['url']})" if gone["url"] else ""
        branch = f" from {gone['branch']}" if gone["branch"] else ""
        return (f"Its pull request #{gone['number']}{where}{branch} stays open on GitHub: "
                "merge or close it there")
    return (f"Its branch {gone['branch']} stays on GitHub: delete it there if you do not "
            "want it")


def removed_left(path, row, now) -> str | None:
    """For an item just removed from the backlog (a hard delete, `row` its
    row before): what it left on GitHub, as the pr-left event factory leave
    writes and the sentence to print (left_words); None, and no event, when
    it left nothing there."""
    gone = left_on_github(row.get("factory") if isinstance(row, dict) else None)
    if gone is None:
        return None
    _left_event(path, now, row["id"], gone)
    return left_words(gone)


def _left_event(path, now, item_id, gone) -> None:
    """The pr-left event. A log that cannot be written does not undo the
    saved row: it is said on stderr."""
    try:
        events.append(path, "pr-left", now=now, item=item_id, **gone)
    except OSError as e:
        print(f"factory: the pr-left event was not written: {e}", file=sys.stderr)


def _settled_event(path, now, fields) -> None:
    """The review-settled event. A log that cannot be written does not undo
    a saved review: it is said on stderr."""
    try:
        events.append(path, "review-settled", now=now, **fields)
    except OSError as e:
        print(f"factory: the review-settled event was not written: {e}", file=sys.stderr)


def _accept(data, item, cfg, now, by, route, groom, path) -> dict:
    """Write an accepted review into `data`, a copy the caller saves.
    Accepted without the groom's changes, its steps for the operator are left
    out with them, but not where the changes are refused: the operator then
    has no other way to accept, and a step replaces none of their text.
    Returns {stage, route, proposed, door, verdict}. Raises BacklogError for
    anything that cannot be accepted; `data` is then not to be saved."""
    item_id, obj = item["id"], item["factory"]
    if not _waiting(obj):
        raise core.BacklogError(f"{item_id} is not waiting for review (it is at "
                                f"{asks.stage_name(obj.get('stage'))})")
    decisions.refuse_damaged(data, item_id)
    if decisions.TOO_MANY in (obj["review"].get("reasons") or []):
        raise core.BacklogError(f"{item_id}: this item needs a rewrite: send it back with a "
                                "note, or remove it")
    if BUILD_BLOCKED in (obj["review"].get("reasons") or []):
        raise core.BacklogError(f"{item_id}: the build stopped on a question: send it back "
                                "with a note, or remove it")
    record = obj.get("groom")
    if not isinstance(record, dict):
        raise core.BacklogError(f"{item_id} has no groom record to accept; send it back or "
                                "remove it")
    verdict = record.get("verdict")
    triage = obj.get("triage")
    proposed = None
    if verdict in NO_ROUTE + ONE_CLICK:
        if route is not None:
            raise core.BacklogError(f"{item_id}: a route does not apply to a {verdict} verdict")
        if not groom:
            raise core.BacklogError(f"{item_id}: without its groom changes a {verdict} verdict "
                                    "leaves nothing to accept; send it back or remove it")
    else:
        if not isinstance(triage, dict):
            raise core.BacklogError(f"{item_id} has no triage record; send it back or remove it")
        proposed = triage.get("route") if triage.get("route") in core.ROUTES else None
        if route is None and proposed is None:
            reasons = ", ".join(map(store.one_line, obj["review"].get("reasons") or []))
            raise core.BacklogError(f"{item_id} has no route to accept ({reasons}): choose one")
    if verdict in ONE_CLICK:
        plan = one_click_plan(item, cfg)
        carried = (_split(data, item, record, now, plan, by == "factory") if verdict == "split"
                   else _merge(data, item, record, now, plan, path, by == "factory"))
        door = plan["door"] if plan else None
        return dict({"stage": None, "route": None, "proposed": None,
                     "door": store.one_line(door["name"], store.DOOR_TEXT_MAX) if door else None,
                     "verdict": verdict, "lowered": False}, **carried)
    before = stages.basis_hashes(item, data)
    refused = _rewrites(record, item) and (record.get("basis") or {}).get("item") != before[0]
    if groom and refused:
        raise core.BacklogError(
            f"{item_id}: the item's text changed since the groom read it, and the groom's "
            "rewrite of the name or description would replace that change; accept without "
            "the groom changes (--no-groom), or send it back to be groomed on the new text")
    edits = (_groom_edits(item, record, stages.project_root(path)) if groom
             else stages.step_edits(item, _pending_of(record)) if refused else {})
    if edits:
        try:
            core.edit_item(data, item_id, **edits)
        except core.BacklogError as e:
            ways = ("send it back or remove it" if verdict in NO_ROUTE
                    else "accept without them, send it back or remove it")
            raise core.BacklogError(f"{item_id}: the groom changes cannot be applied ("
                                    + " ".join(str(e).split()) + "); " + ways)
    after = core.get_item(data, item_id)
    settled = {k: v for k, v in record.items() if k != "pending"}
    if groom:
        settled["applied"] = True
    if edits:
        _refresh_basis(settled, item, after, data, before)
    result = {"stage": None, "route": None, "proposed": proposed, "door": None,
              "verdict": verdict, "lowered": False}
    if verdict == "retire":
        if by == "factory":
            core.edit_item(data, item_id, notes=str(after.get("notes") or "").rstrip() + CLOSED_NOTE)
        core.set_factory(data, item_id, None)   # discarded: nothing to remember
        return result
    fresh = dict(obj, groom=settled)
    if verdict == "done":
        placed = stages.place_after_groom(dict(after, factory=fresh), cfg, now)
    else:
        chosen = route or proposed
        by_kind = store.merge_level(cfg) == "kinds"
        # A door in any of three places is a match: the triage record, the
        # row as it was before the accept (with the groom's waiting text),
        # and the row as the accept leaves it. Accepting a rewrite that drops
        # a door's words must not open that door.
        door = (triage_stage._recorded_door(obj) or triage_stage.item_door(item, cfg)
                or triage_stage.item_door(dict(after, factory=fresh), cfg))
        if door and chosen == "hands-off":
            # Where changes are merged by their risk, "by its risk" can be
            # asked for a flagged item too: the flag counts in the rating.
            if route is not None and by_kind:
                raise core.BacklogError(
                    f"{item_id} matched the one-way door {door['name']} ({door['matched']}): it "
                    "is never routed hands-off; choose operator-merges or needs-decisions")
            chosen = "operator-merges"
        if chosen == "hands-off" and noticed.proposed(item) and by_kind:
            # The merge gates hold such an item whatever its route says; where
            # changes are merged by their risk they do not.
            if route is not None:
                raise core.BacklogError(
                    f"{item_id} is work the factory proposed itself: you merge it, so it is never "
                    "routed hands-off; choose operator-merges or needs-decisions")
            chosen = "operator-merges"
        if chosen == "hands-off" and not groom and record.get("pending"):
            # The route was scored on the item as groomed, and that text was
            # not applied: a person merges what is built from the rest.
            chosen = "operator-merges"
            result["lowered"] = route == "hands-off" and by_kind   # asked for by them: say so
        # Whether the route is the operator's own word, or the proposed one
        # taken as it was: where the factory merges by risk only the first
        # keeps the merge with them (factory_risk.chose_to_merge).
        fresh["triage"] = dict(triage, route=chosen, confirmedBy=by, chosen=route == chosen)
        if door:
            fresh["triage"]["door"] = copy.deepcopy(door)  # every later placement sees it
        placed = triage_stage.place_after_triage(dict(after, factory=fresh), cfg, now)
        result.update(route=chosen, door=door["name"] if door else None)
        if route is None and not by_kind and chosen != "needs-decisions":
            result["byRisk"] = True     # who merges it is decided on the finished change
    if placed is None or placed["stage"] not in ("questions", "wireframe", "build",
                                                    "done"):
        raise core.BacklogError(f"{item_id}: its records do not lead anywhere an accept can "
                                "put it; send it back or remove it")
    from factory import _entered        # here: factory.py imports this module
    core.set_factory(data, item_id, _entered(fresh, placed["stage"], placed["factory"], now))
    result["stage"] = placed["stage"]
    return result


# ------------------------------------------------- split and merge, one click ----

def _pending_of(record) -> dict:
    pending = record.get("pending")
    return pending if isinstance(pending, dict) else {}


def _noted(row, line: str) -> str:
    """The row's notes with `line` appended, as a groom's notes line is."""
    notes = str(row.get("notes") or "").rstrip()
    return notes + "\n" + line if notes else line


def _repoint(data, gone: str, into: list) -> None:
    """Every other item that depends on `gone` depends on `into` instead,
    in place, with no duplicate and never on itself."""
    for other in data["items"]:
        deps = other.get("dependencies") or []
        if other["id"] == gone or gone not in deps:
            continue
        moved = []
        for dep in deps:
            for new in (into if dep == gone else [dep]):
                if new not in moved and new != other["id"]:
                    moved.append(new)
        core.edit_item(data, other["id"], dependencies=moved)


def one_click_doors(item, cfg) -> list:
    """The one-way doors an item waiting with a split or merge card carries:
    the door recorded on its triage record, and the door the door check
    finds on it today when that one has another name. Both are carried,
    each by its own sentence: a recorded door may be stale (renamed in the
    config) and still hide the door the item has today. [] for any other
    card, or with no door."""
    obj = item.get("factory") if isinstance(item.get("factory"), dict) else {}
    groom = obj.get("groom") if isinstance(obj.get("groom"), dict) else {}
    if groom.get("verdict") not in ONE_CLICK:
        return []
    found = [triage_stage._recorded_door(obj), triage_stage.item_door(item, cfg)]
    found = [door for door in found if door]
    if len(found) == 2 and found[0].get("name") == found[1].get("name"):
        found = found[:1]
    return found


def one_click_plan(item, cfg):
    """What a split or merge Accept does with the item's doors, the same
    for the accept and for its card (factory.status): {"door": the door the
    card, the event and the result name (the recorded one first, else
    today's), "sentences": one per door carried (door_sentence),
    "refusal": None, or the sentence that refuses the accept when a door
    cannot be carried}. None for any other card, or with no door. No
    accept takes a door away: a door that cannot be carried refuses the
    split or merge, even when another door is carried."""
    found = one_click_doors(item, cfg)
    if not found:
        return None
    verdict = item["factory"]["groom"]["verdict"]
    sentences, refusal = [], None
    for door in found:
        sentence = door_sentence(item["id"], door, cfg)
        if sentence is None:
            refusal = refusal or _uncarried(item, door, cfg, verdict)
        else:
            sentences.append(sentence)
    return {"door": found[0], "sentences": sentences, "refusal": refusal}


def _uncarried(item, door, cfg, verdict) -> str:
    """The refusal for a door door_sentence cannot carry, naming the ways
    past it. clear-door is offered only when it would work: it refuses
    while the door check finds a door on the item."""
    name = store.one_line(door.get("name"), store.DOOR_TEXT_MAX)
    current = _current_door(door, cfg)
    if current is None:
        why, fix = "which is no longer in the factory's config", "put the door back in the config"
    else:
        why = "which the factory's config gives no word or path"
        fix = "give the door a word or a path in the config"
    cannot = "the item it merges into cannot carry it" if verdict == "merge" \
        else "its parts cannot carry it"
    clearing = "" if triage_stage.item_door(item, cfg) else ", or clear it (factory clear-door)"
    return (f'{item["id"]} carries the one-way door "{name}", {why}, so {cannot}: {fix}'
            f"{clearing}, then accept again; or send it back or remove it")


def _current_door(door, cfg):
    """The door of that name in force under `cfg` today, or None."""
    return next((d for d in doors.active(cfg) if d.get("name") == door.get("name")), None)


_MATCHED_MAX = 1000         # a pulled row's `matched` is read this far, no further


def _matched_word(matched):
    """The word a door's `matched` names ('word "<word>"', with or without
    ' in the <where>'), or None. Plain string handling, and a text longer
    than _MATCHED_MAX names no word (a pulled row's crafted text costs
    nothing): the word ends at the first quote followed by the end or by
    ' in the '."""
    if (not isinstance(matched, str) or len(matched) > _MATCHED_MAX
            or not matched.startswith('word "')):
        return None
    rest = matched[len('word "'):]
    end = rest.find('"', 1)
    while end != -1:
        if end == len(rest) - 1 or rest.startswith(" in the ", end + 1):
            return rest[:end]
        end = rest.find('"', end + 1)
    return None


def door_sentence(item_id: str, door: dict, cfg: dict):
    """The sentence that carries `door` from item_id to a row the split or
    merge writes (a part's notes, the target's), so the door check finds it
    there, or None when it cannot be carried. It names a word of the door:
    the word that matched first, then every word of the door as the config
    has it today, each kept only if the real matcher finds the door in the
    word by itself and in the sentence. A door with paths and no word that
    carries it is named with its path (the matched one, else its first
    pattern); the door check
    finds it again only from that row's own brief and finished diff (a
    stated limit). None when the door is no longer in the config, or the
    config gives it neither a word that carries it nor a path."""
    current = _current_door(door, cfg)
    if current is None:
        return None
    name = store.one_line(door.get("name"), store.DOOR_TEXT_MAX)
    words = [w.strip() for w in current.get("words") or [] if isinstance(w, str) and w.strip()]
    first = _matched_word(door.get("matched"))
    for word in list(dict.fromkeys(([first] if first else []) + words)):
        word = store.one_line(word, 200)
        sentence = f'It carries {item_id}\'s one-way door "{name}" ({word}).'
        # The word by itself, not only the door's name in the sentence, must be the door's.
        if doors.word_match(word, [current]) and doors.word_match(sentence, [current]):
            return sentence
    patterns = [p.strip() for p in current.get("paths") or []
                if isinstance(p, str) and doors._pattern_segments(p) is not None]
    if not patterns:
        return None
    matched = door.get("matched") if isinstance(door.get("matched"), str) else ""
    where = matched[len("path "):] if matched.startswith("path ") else patterns[0]
    return (f'It carries {item_id}\'s one-way door "{name}", found by path '
            f'({store.one_line(where, core.PATH_MAX)}): the door check looks for it again in '
            "this item's own brief and finished diff.")


def _doors_carried(plan) -> str:
    """The sentences a split's parts or a merge's target get, after a
    space; a door that cannot be carried refuses (no accept takes a door
    away). Called after the verdict's own checks, before anything is
    written."""
    if plan is None:
        return ""
    if plan["refusal"]:
        raise core.BacklogError(plan["refusal"])
    return " " + " ".join(plan["sentences"])


def _carried(item_id: str, verdict: str, write) -> None:
    """Run `write` (the edits that carry the verdict out, into the caller's
    copy); a refusal by core becomes one sentence naming the way past it."""
    try:
        write()
    except core.BacklogError as e:
        raise core.BacklogError(f"{item_id}: the {verdict} cannot be carried out ("
                                + " ".join(str(e).split()) + "); send it back or remove it")


def _split(data, item, record, now, plan, unasked=False) -> dict:
    """Carry out a split in `data`: one new item per part, through core's own
    add (ids from its counter), with the original's priority, dependencies,
    do-not-build-before date and origin, when it has one, and a notes line; the original's dependents
    depend on every part; the original is discarded with its notes line and
    leaves the factory, as a retire does. Every part gets the item's open
    steps of the operator's. Every one-way door the item
    carries (`plan`, one_click_plan) is carried to every part by a sentence
    of its notes line (door_sentence). Refused when the parts cannot be
    used (one whose description is empty once a planted brief is dropped
    too), when the record has no basis, or when the item's text changed
    since the groom read it (the record's basis): the parts were written
    from that text; and, after those, when a door cannot be carried.
    `unasked`: the factory accepted its own card, and the notes of the
    original and of every part say so. Returns {"split": the new ids}."""
    item_id = item["id"]
    parts = _pending_of(record).get("parts")
    problems = stages._parts_problems(parts)
    if not problems:
        problems = [f"parts[{n}]: its description is empty without the factory brief"
                    for n, part in enumerate(parts)
                    if not stages.without_brief(part["description"]).strip()]
    if problems:
        raise core.BacklogError(f"{item_id}: the groom's parts cannot be used ({problems[0]}); "
                                "send it back or remove it")
    basis = record.get("basis")
    if not isinstance(basis, dict):
        raise core.BacklogError(f"{item_id}: the groom record has no basis: send the item back "
                                "to be groomed again")
    if basis.get("item") != stages.basis_hashes(item, data)[0]:
        raise core.BacklogError(f"{item_id}: it changed since it was groomed; send it back "
                                "to be groomed again")
    day = store.iso(now)[:10]
    summary = store.one_line(record.get("summary"), core.GROOM_SUMMARY_MAX)
    carries = _doors_carried(plan)
    ids = []

    def write():
        for part in parts:
            # A model's description: marker lines planted in it are dropped,
            # as for a revise, so no part starts with a factory brief.
            name, text = part["name"].strip(), stages.without_brief(part["description"])
            ids.append(core.add_item(
                data, name=name, description=text, origin=noticed.inherited(item),
                priority=item["priority"], dependencies=list(item.get("dependencies") or []),
                do_not_build_before=item.get("doNotBuildBefore"),
                notes=f"Split from {item_id} by the factory's groom on {day}.{carries}"
                      + (PART_NOTE if unasked else ""),
                your_steps=steps_of.carried(item, {}, False, now))["id"])
        _repoint(data, item_id, ids)
        core.edit_item(data, item_id, status="discarded", notes=_noted(
            item, f"Split into {_and(ids)} by the factory's groom on {day}: {summary}"
            + (CLOSED_NOTE if unasked else "")))
        core.set_factory(data, item_id, None)   # discarded: nothing to remember

    _carried(item_id, "split", write)
    return {"split": ids}


def _merge(data, item, record, now, plan, path, unasked=False) -> dict:
    """Carry out a merge in `data`: the item is discarded with its notes
    line and leaves the factory, as a retire does; the item it duplicates
    (the target) gets one notes line and nothing else; every other item that
    depended on the item depends on the target (the target's own dependency
    on it is dropped), and the target gets the item's open steps of the
    operator's. The item's own dependencies are not copied. Every
    one-way door the item carries goes into the target's notes line
    (door_sentence), so the target may gain a door; and a target with a
    triage record that holds no door gets the card's door there too (the
    merge gate reads the records, not the notes). Refused when the target
    is the item itself, or no longer exists or is open, and then when a
    door cannot be carried or the target has no room for a step. `unasked`: as for
    _split, in the item's notes. Returns {"mergedInto": the target}."""
    import factory_build                # here: it loads the stages that load this module
    item_id = item["id"]
    target = _pending_of(record).get("duplicateOf")
    if not (isinstance(target, str) and core.ID_RE.match(target)):
        raise core.BacklogError(f"{item_id}: the groom record is damaged (duplicateOf is not "
                                "an item id); send it back or remove it")
    if target == item_id:
        raise core.BacklogError(f"{item_id}: the groom named the item itself as its "
                                "duplicate; send it back or remove it")
    rows = {other["id"]: other for other in data["items"]}
    if target not in rows or rows[target].get("status") not in OPEN_STATUSES:
        raise core.BacklogError(f"{item_id}: {target} is no longer open: send this item back "
                                "to be groomed again, or remove it")
    day = store.iso(now)[:10]
    summary = store.one_line(record.get("summary"), core.GROOM_SUMMARY_MAX)
    name = store.one_line(item.get("name"), stages.NAME_MAX)
    carries = _doors_carried(plan)

    def write():
        _repoint(data, item_id, [target])
        core.edit_item(data, target, notes=_noted(
            core.get_item(data, target),
            f"Also covers {item_id} ({name}), merged into it on {day}.{carries}"))
        # Whether its build started is asked only where it matters: a look at the disk.
        late = bool(steps_of.before(item)) and factory_build.started(rows[target], path)
        moved = steps_of.carried(item, rows[target], late, now)
        if moved != steps_of.on_item(rows[target]):
            core.edit_item(data, target, your_steps=moved)
        if plan is not None:
            _door_onto(data, target, item_id, plan["door"])
        core.edit_item(data, item_id, status="discarded", notes=_noted(
            item, f"Merged into {target} by the factory's groom on {day}: {summary}"
            + (CLOSED_NOTE if unasked else "")))
        core.set_factory(data, item_id, None)   # discarded: nothing to remember

    _carried(item_id, "merge", write)
    return {"mergedInto": target}


def _door_onto(data, target: str, item_id: str, door: dict) -> None:
    """Write `door`, carried from item_id by a merge, onto the target's
    triage record when it has one that holds no door, keeping every other
    key of its factory object: the merge gate (factory_merge.gates) and
    every later placement read the record. A target whose record has a
    door keeps its own; one with no triage record has only the notes
    sentence, which its triage will find."""
    obj = core.get_item(data, target).get("factory")
    record = obj.get("triage") if isinstance(obj, dict) else None
    if not isinstance(record, dict) or record.get("door"):
        return
    matched = store.one_line(f"carried from {item_id} by a merge: {door.get('matched')}",
                             store.DOOR_TEXT_MAX)
    carried = {"name": store.one_line(door.get("name"), store.DOOR_TEXT_MAX), "matched": matched}
    obj = dict(obj, triage=dict(record, door=carried))
    reviewed = obj.get("reviewed")
    if isinstance(reviewed, dict) and isinstance(reviewed.get("risk"), dict):
        # What a review cleared before was not this flag.
        obj["reviewed"] = dict(reviewed, risk={k: v for k, v in reviewed["risk"].items()
                                               if k != "cleared"})
    core.set_factory(data, target, obj)


def _rewrites(record, item) -> bool:
    """Whether the record's waiting changes would replace the item's name or
    description (a change equal to the row's text replaces nothing). A
    damaged record is not judged here: _groom_edits says what is wrong."""
    pending = record.get("pending")
    changes = pending.get("changes") if isinstance(pending, dict) else None
    if not isinstance(changes, dict):
        return False
    try:
        return bool({"name", "description"} & set(stages.effective_changes(changes, item)))
    except (TypeError, AttributeError, ValueError):
        return False


def _pending_problem(pending, root):
    """What is wrong with a groom record's waiting changes, by hand or
    otherwise, as a short phrase; None when Accept can apply them."""
    changes = pending.get("changes")
    if changes is not None:
        if not isinstance(changes, dict):
            return "changes is not an object"
        for key in ("name", "description"):
            if key in changes and not isinstance(changes[key], str):
                return f"changes.{key} is not text"
        for key in ("addDependencies", "removeDependencies"):
            refs = changes.get(key)
            if key in changes and not (isinstance(refs, list)
                                       and all(isinstance(r, str) for r in refs)):
                return f"changes.{key} is not a list of ids"
    if pending.get("notes") is not None and not isinstance(pending["notes"], str):
        return "notes is not text"
    if pending.get("brief") is not None and not isinstance(pending["brief"], dict):
        return "brief is not an object"
    if pending.get("brief") is not None:
        found = stages._brief_problems(pending["brief"], root)
        if found:
            return found[0]
    status = pending.get("status")
    if status not in (None, "shipped", "discarded"):
        return "status is not shipped or discarded"
    if status == "shipped" and not (isinstance(pending.get("commit"), str)
                                    and pending["commit"].strip()):
        return "a shipped status has no commit"
    return None


def _groom_edits(item, record, root) -> dict:
    """The edits that apply the record's waiting changes to the row as it is
    now, through the same code as the groom stage. A record damaged so that
    they cannot be built raises BacklogError naming the item and the way
    past it."""
    pending = record.get("pending")
    if not pending:
        return {}
    problem = (_pending_problem(pending, root) if isinstance(pending, dict)
               else "pending is not an object")
    edits = {}
    if problem is None:
        try:
            changes = pending.get("changes")
            changes = stages.effective_changes(changes, item) if changes else {}
            edits = stages.groom_edits(item, dict(pending, changes=changes),
                                       str(record["at"])[:10])
        except core.BacklogError as e:
            problem = str(e)
        except (KeyError, TypeError, AttributeError, ValueError) as e:
            problem = repr(e)
    if problem is None:
        return edits
    way = ("send it back or remove it" if record.get("verdict") in NO_ROUTE
           else "accept without the groom changes (--no-groom), send it back or remove it")
    raise core.BacklogError(f"{item['id']}: the groom record is damaged ({problem}); {way}")


def _refresh_basis(record, before_item, after_item, data, before) -> None:
    """Move the groom's basis past the changes an accept applied, so they do
    not read as "the item changed" later. A hash that already differed from
    the basis (a change the groom never saw) is left as it was: that signal
    stays. The neighbours are hashed again only when the dependencies
    changed."""
    basis = record.get("basis")
    if not isinstance(basis, dict):
        return
    basis = record["basis"] = dict(basis)
    mine, near = stages.basis_hashes(after_item, data)
    if basis.get("item") == before[0]:
        basis["item"] = mine
    if (after_item.get("dependencies") != before_item.get("dependencies")
            and basis.get("neighbours") == before[1]):
        basis["neighbours"] = near


# ---------------------------------------------------------------- doors ----

def _has_door(record) -> bool:
    """Whether a triage or build record counts as a door, as the gates read
    it (factory_merge.gates, Settled 34): a door recorded, or no door key."""
    return isinstance(record, dict) and ("door" not in record or bool(record.get("door")))


def _built(record) -> bool:
    """Whether a build record is a finished build, whose change can be read."""
    return isinstance(record, dict) and record.get("outcome") == "built"


def _changed_paths(root, item_id, built) -> list:
    """Every path the finished build changed, from its base to its head (a
    rename's old name too). Local git only, bounded by its own time limit.
    BacklogError when it cannot be read: a door is never cleared on a
    guess."""
    way = "send it back with a note to build it again"
    try:
        changed = fgit.changed(root, built.get("base"), built.get("head"))
    except (fgit.GitError, ValueError, TypeError) as e:
        why = e.text if isinstance(e, fgit.GitError) else "the record names no base and head"
        raise core.BacklogError(fgit.clean(f"{item_id}: what the build changed could not be "
                                           f"read ({why}): {way}")) from None
    return [path for entry in changed for path in (entry["path"], entry.get("old")) if path]


def doors_found(item, cfg, changed=()) -> list:
    """The name of every door in force under `cfg` that today's door check
    finds on `item` (the row as it is and as groomed, and its likely files)
    or on any path in `changed`, in the order of doors.active."""
    names = []
    likely, groomed = triage_stage.door_paths(item), triage_stage.groomed_item(item)
    for door in doors.active(cfg):
        if not isinstance(door, dict):
            continue
        hit = doors.match(item, likely, [door], groomed=groomed) is not None or any(
            doors.path_matches(pattern, path)
            for pattern in door.get("paths") or [] for path in changed)
        if hit:
            names.append(str(door.get("name")))
    return names


def _door_row(data, item_id: str, since):
    """The refusals of clear_door that need no git, in its order: (item,
    factory object, triage record or None, finished build or None, the
    records that carry a door). door_facts asks them before any git, and
    clear_door again under the lock."""
    if since is not None and not isinstance(since, str):
        raise core.BacklogError("since must be a string")
    item = core.get_item(data, item_id)
    obj = item.get("factory")
    if not obj:
        raise core.BacklogError(f"{item_id} is not in the factory")
    if since is not None and since != obj.get("stageSince"):
        raise Changed(f"{item_id} changed since you looked (it is now at "
                      f"{asks.stage_since(obj)}); look "
                      "at it again before you clear its door")
    if item.get("status") in CLOSED_STATUSES:
        raise core.BacklogError(f"{item_id} is already {item['status']}")
    triage = obj.get("triage") if isinstance(obj.get("triage"), dict) else None
    built = obj.get("build") if _built(obj.get("build")) else None
    recorded = [r for r in (triage, built) if _has_door(r)]
    if not recorded:
        raise core.BacklogError(f"{item_id} has no recorded door to clear")
    return item, obj, triage, built, recorded


def _read_for(item_id: str, built) -> dict:
    """What a door_facts reading names, the paths aside: the item, and the
    finished build (its base and head) it was read for, if any."""
    return {"item": item_id, "built": built is not None,
            "base": built.get("base") if built is not None else None,
            "head": built.get("head") if built is not None else None}


def door_facts(backlog_path, item_id: str, cfg: dict, since=None) -> dict:
    """What clear_door needs from git, read with NO lock held, before the
    caller takes core.write_lock: {"item", "built" (whether the item has a
    finished build), "base" and "head" (that build's, else None), "paths"
    (every path that build changed, a rename's old name too; [] without a
    build, and then no git is run)}. clear_door's refusals that need no git
    (since, gone, not in the factory, closed, no recorded door) are raised
    here first, before any git: so a stale `since` is intake.Changed
    whatever the state of the diff. A change that cannot be read is
    clear_door's own refusal ("what the build changed could not be read"),
    raised here. `cfg` is the config clear_door will be given; the reading
    does not depend on it today."""
    path = Path(backlog_path).resolve()
    item, obj, triage, built, recorded = _door_row(core.load(path), item_id, since)
    facts = _read_for(item_id, built)
    facts["paths"] = ([] if built is None else
                      _changed_paths(stages.project_root(path), item_id, built))
    return facts


def clear_door(backlog_path, item_id: str, cfg: dict, now, since=None, facts=None) -> dict:
    """The operator removes a door recorded on an item: the triage record's
    and, for a finished build, the build record's. A record with no door
    key counts as a door, as the gates read it, and is cleared the same
    way (the key is then written as no door). Only when today's door check
    finds no door at all can one go: over the item as it is and as
    groomed, its likely files, and every path the finished build changed
    (its base to its head), with the doors in force under `cfg`. So the
    exit is to change the item or the project's oneWayDoors first, or to
    send the item back to be built again; nothing a model wrote and no
    accept takes a door away, and a later build or triage that finds one
    writes it again (the gates read the records).

    The route is then what the triage record decides without the door: it
    can only go from operator-merges to hands-off, and only when the record
    itself says so (a route the operator confirmed stays). At merge, the
    pull request's reasons lose door and route when the gates no longer give
    them; every other reason stays as it is. The item stays where it is.

    `since` as for review. A shipped or discarded item is refused. The
    caller holds core.write_lock: this function takes no lock and runs no
    git. What the build changed comes in `facts`, which the caller read
    with door_facts before it took the lock. An item with a finished build
    and no `facts` is refused (a caller's mistake fails closed, never falls
    back to git under the lock), and so are facts read for another item
    (a BacklogError); facts read for another build than the row's (it was
    built again between the read and the lock) are intake.Changed. One
    save. Returns {"item", "line", "events"} for the caller to write and
    commit; a refusal writes nothing."""
    path = Path(backlog_path).resolve()
    data = core.load(path)
    item, obj, triage, built, recorded = _door_row(data, item_id, since)
    if facts is None:
        if built is not None:
            raise core.BacklogError(f"{item_id}: what the build changed was not read before the "
                                    "write lock: nothing was written")
        changed = []
    elif not (isinstance(facts, dict) and isinstance(facts.get("paths"), list)
              and isinstance(facts.get("built"), bool)):
        raise core.BacklogError(f"{item_id}: the door facts are not readable: nothing was "
                                "written")
    elif facts.get("item") != item_id:
        raise core.BacklogError(f"{item_id}: the door facts were read for another item: "
                                "nothing was written")
    elif {k: facts.get(k) for k in ("item", "built", "base", "head")} != _read_for(item_id,
                                                                                    built):
        raise Changed(f"{item_id} was built again since its change was read; look at it again "
                      "before you clear its door")
    else:
        changed = facts["paths"]
    found = doors_found(item, cfg, changed)
    if found:
        more = f" and {len(found) - 1} more" if len(found) > 1 else ""
        raise core.BacklogError(f"{item_id}: the door check still finds {found[0]}{more} on "
                                "this item: change the item or the project's oneWayDoors first")
    after = dict(obj)
    if triage is not None:
        record = dict(triage, door=None)
        decided = triage_stage.decision(dict(item, factory=dict(after, triage=record)), cfg)
        if record.get("route") == "operator-merges" and decided == ("route", "hands-off"):
            record["route"] = "hands-off"
        after["triage"] = record
    if built is not None:
        after["build"] = dict(built, door=None)
    pr = after.get("pr")
    if obj.get("stage") == "merge" and isinstance(pr, dict) and pr.get("why"):
        import factory_merge                # here: factory_merge imports this module
        still = factory_merge.gates(dict(item, factory=after), cfg)
        why = [r for r in pr["why"] if r in still or r not in ("door", "route")]
        if why != pr["why"]:
            after["pr"] = dict(pr, why=why, who="operator" if why else "factory")
    core.set_factory(data, item_id, after)
    core.save(path, data)
    named = [r.get("door") for r in recorded if isinstance(r.get("door"), dict)]
    name = (named[0].get("name") if named else None) or decisions.UNNAMED
    return {"item": item_id, "line": f"factory: {item_id} door cleared",
            "events": [["door-cleared", {"item": item_id, "door": name}]]}


# --------------------------------------------------------- out of date ----

# The stages where an item waits on its groom.
WAITING_STAGES = ("decide", "questions", "screen", "wireframe", "build")
STALE_GIT_SECONDS = 2.0     # all the git one status() call may spend


class StaleGit:
    """The git stale() needs for a whole board: HEAD, read at most once and
    only when an item asks, and one deadline every git call keeps to."""

    def __init__(self, root, seconds: float = STALE_GIT_SECONDS):
        self.root = root
        self.deadline = time.monotonic() + seconds
        self._head = None
        self._read = False

    def left(self) -> float:
        return self.deadline - time.monotonic()

    def head(self):
        """HEAD's commit hash, or None when git fails or time is up."""
        if not self._read:
            self._read = True
            if self.left() > 0:
                self._head = stages.current_head(self.root, timeout=self.left())
        return self._head


# The commit signals already worked out at one HEAD of one project, keyed by
# (item id, the head the groom saw, its likely files). The editor polls the
# board every 30 seconds, and its own commits are what move HEAD, so most
# polls would otherwise run the same git log again. Dropped when HEAD moves.
_SIGNALS = {"at": None, "found": {}}
_SIGNALS_LOCK = threading.Lock()


def _commit_signal(root, head, item_id, seen, paths, git):
    """stages.commit_signal for the item, worked out once per HEAD. A signal
    the deadline cut short is not kept."""
    at, key = (str(root), head), (item_id, seen, tuple(paths))
    with _SIGNALS_LOCK:
        if _SIGNALS["at"] != at:
            _SIGNALS.update(at=at, found={})
        if key in _SIGNALS["found"]:
            return _SIGNALS["found"][key]
    if git.left() <= 0:
        return None
    signal = stages.commit_signal(root, seen, paths, deadline=git.deadline)
    if git.left() > 0:
        with _SIGNALS_LOCK:
            if _SIGNALS["at"] == at:
                _SIGNALS["found"][key] = signal
    return signal


def stale(item, cfg, data, root, now, git=None):
    """Why the groom of an item waiting at decide, questions, wireframe or build may be
    out of date, or None. "the item changed" at once, whatever the groom's
    age: it starts no run, it only marks the card, which then offers "Groom
    again" (and Accept refuses a rewrite over the changed text). The other
    signals regroom_reason gives wait until the groom is at least
    regroomAfterDays old: an adjacent item changed, or a commit touched one
    of the brief's likely files (or the commit the groom saw is gone). The
    item is never groomed again by itself; the operator decides.

    Cheap, and never raises: the hashes are in memory, and the commit signal
    runs git only when HEAD (read once through `git`, a StaleGit shared by a
    whole board) differs from the commit the groom saw, only before its
    deadline, and only once per HEAD for the same item and files. Any git
    failure is no signal."""
    try:
        obj = item.get("factory") or {}
        if obj.get("stage") not in WAITING_STAGES:
            return None
        groom = obj.get("groom")
        basis = groom.get("basis") if isinstance(groom, dict) else None
        if not isinstance(basis, dict):
            return None
        groomed_at = store.parse_iso(groom.get("at"))
        signal = stages.item_signal(item, data, basis)
        if signal == "the item changed":
            return signal               # at once: it marks the card and starts nothing
        if now - groomed_at < timedelta(days=cfg["stages"]["groom"]["regroomAfterDays"]):
            return None
        if signal is not None:
            return signal
        paths = [p for p in basis.get("paths") or [] if isinstance(p, str)]
        seen = basis.get("head")
        if not paths or not (isinstance(seen, str) and stages.HEX_RE.fullmatch(seen)):
            return None
        git = git or StaleGit(root)
        head = git.head()
        if head is None or head == seen:
            return None
        return _commit_signal(root, head, item.get("id"), seen, paths, git)
    except (TypeError, ValueError, AttributeError, KeyError, OSError):
        return None


# ----------------------------------------------------------- the shares ----

def shares(found) -> dict:
    """The two shares of settled reviews, from review-settled events: groom
    verdicts whose changes were accepted as proposed, and routes accepted as
    proposed. A send-back or a remove counts in the totals as not agreed,
    except a send-back of a card that was out of date (outOfDate, the card's
    "Groom again"), which is no disagreement. A split or merge card counts
    like any other: its Accept carries the verdict out as the groom gave it
    (agreed), and a send-back or remove of it marked oneClick is a
    disagreement. One not marked predates one-click (0.17.1), when the
    operator split by hand and then disposed of the card: it is skipped.
    What the factory settled itself is no answer of the operator's, and like
    anything else in `found` it is skipped."""
    out = {"groom": {"agreed": 0, "total": 0}, "route": {"agreed": 0, "total": 0}}
    for event in found:
        if not (isinstance(event, dict) and event.get("type") == "review-settled"):
            continue
        if event.get("outOfDate") is True or event.get("by") == "factory":
            continue
        accepted = event.get("action") == "accept"
        if (not accepted and event.get("groomVerdict") in ONE_CLICK
                and event.get("oneClick") is not True):
            continue                    # before one-click: carried out by hand
        if isinstance(event.get("groomVerdict"), str):
            out["groom"]["total"] += 1
            if accepted and event.get("groomApplied") is True:
                out["groom"]["agreed"] += 1
        proposed = event.get("routeProposed")
        if isinstance(proposed, str):
            out["route"]["total"] += 1
            if accepted and event.get("routeChosen") == proposed:
                out["route"]["agreed"] += 1
    return out
