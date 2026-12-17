# skills/new-product-backlog/scripts/factory_intake.py
"""How items enter and leave the factory, in code. Pure stdlib.

- The daily selection: which open items enter at groom (candidates,
  capacity, take, select).
- The closing of finished items: shipped moves to done, discarded leaves
  (close_finished).
- The memory of past grooming: an item that leaves keeps its groom and
  triage records in factory/groomed.json, keyed by its id and creation
  time, so a later selection puts them back (remember, remembered,
  forget_closed). The file is git-ignored. A failure to read or write it is
  never an error for the caller: the item is simply groomed afresh.

The tick (factory.py) calls close_finished on every tick after the stop
switch, and select once a day after the job. It writes their events and
commits their lines. This module must not import factory.py at load:
factory.py imports it.
"""
from __future__ import annotations

import core
import factory_jobs
import factory_store as store

OPEN_STATUSES = ("new", "pending")
CLOSED_STATUSES = ("shipped", "discarded")
MEMORY_RECORDS = ("groom", "triage")


def _order(item) -> tuple:
    return (core.PRIORITIES.index(item["priority"]),
            int(core.ID_RE.match(item["id"]).group(1)))


# ------------------------------------------------------------ selection ----

def candidates(data: dict, cfg: dict, today) -> list:
    """Open items that may enter the factory, highest priority first, then
    lowest id. An item qualifies when it has no factory object, is not in
    stages.select.exclude, has every dependency shipped, and has no
    do-not-build-before date after `today` (a datetime.date, the computer's
    local date)."""
    exclude = set(cfg["stages"]["select"]["exclude"])
    status = {item["id"]: item.get("status") for item in data["items"]}
    day = today.isoformat()
    found = [item for item in data["items"]
             if item.get("status") in OPEN_STATUSES
             and not item.get("factory")
             and item["id"] not in exclude
             and all(status.get(dep) == "shipped" for dep in item.get("dependencies") or [])
             and (not item.get("doNotBuildBefore") or item["doNotBuildBefore"] <= day)]
    found.sort(key=_order)
    return found


def in_factory(data: dict) -> int:
    """Items in the factory that are not done."""
    return sum(1 for item in data["items"]
               if item.get("factory") and item["factory"].get("stage") != "done")


def capacity(data: dict, cfg: dict) -> int:
    """How many more items the factory takes: stages.select.limit less the
    items in it that are not done, never below 0."""
    return max(cfg["stages"]["select"]["limit"] - in_factory(data), 0)


def selected_on(data: dict, day) -> int:
    """Items in the factory whose selectedAt falls on UTC day `day`."""
    if not day:
        return 0
    return sum(1 for item in data["items"]
               if str((item.get("factory") or {}).get("selectedAt") or "").startswith(day))


def take(data: dict, cfg: dict, today, day=None) -> list:
    """The items a selection takes: the first candidates, as many as the
    smallest of stages.select.perDay and the capacity. When `day` (a UTC
    day, YYYY-MM-DD) is given, the items already selected on it count
    against perDay, so a selection that died before its state was saved
    does not take a second batch."""
    allowed = cfg["stages"]["select"]["perDay"] - selected_on(data, day)
    count = max(min(allowed, capacity(data, cfg)), 0)
    return candidates(data, cfg, today)[:count]


def empty_reason(data: dict, cfg: dict, today, day=None) -> str:
    """Why take() returns nothing, in a few plain words."""
    select = cfg["stages"]["select"]
    if capacity(data, cfg) == 0:
        return f"the factory is full ({in_factory(data)} of {select['limit']})"
    if select["perDay"] == 0:
        return "perDay is 0"
    if selected_on(data, day) >= select["perDay"]:
        return f"today's {select['perDay']} are taken"
    return "no open item is ready"


def select(backlog_path, cfg: dict, state: dict, now, today, jobs=None):
    """The day's selection. Runs at most once per UTC day (state["daily"]
    ["selected"]), and only once the day's jobs are settled (`jobs` as for
    factory_jobs.day_settled).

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
        ids = [item["id"] for item in take(core.load(backlog_path), cfg, today, day)]
    elif mode == "on":
        with core.write_lock(backlog_path):
            data = core.load(backlog_path)
            for item in take(data, cfg, today, day):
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
    row takes them. A remembered record the row refuses is left out."""
    at = store.iso(now)
    fresh = {"stage": "groom", "stageSince": at, "attempts": {}, "selectedAt": at}
    memory = remembered(backlog_path, item)
    if memory:
        try:
            core.set_factory(data, item["id"], dict(fresh, **memory))
            return
        except core.BacklogError:
            pass                        # a damaged memory: groomed afresh
    core.set_factory(data, item["id"], fresh)


# ------------------------------------------------------- closed items ----

def _finished(data: dict) -> list:
    return [item for item in data["items"] if item.get("factory") and (
        item.get("status") == "discarded"
        or (item.get("status") == "shipped" and item["factory"].get("stage") != "done"))]


def close_finished(backlog_path, now) -> list:
    """Settle the items in the factory whose status closed them: a shipped
    item moves to done (its record kept), a discarded one leaves the factory
    (its groom and triage remembered first). Returns one ("closed", {"item",
    "status"}) event per item, for the caller to write. All rows change in
    one save under core.write_lock; with nothing to close, no lock is taken
    and nothing is written."""
    if not _finished(core.load(backlog_path)):
        return []
    from factory import _entered        # here: factory.py imports this module
    found = []
    with core.write_lock(backlog_path):
        data = core.load(backlog_path)
        for item in _finished(data):
            if item["status"] == "shipped":
                core.set_factory(data, item["id"], _entered(item["factory"], "done", {}, now))
            else:
                remember(backlog_path, item, now)
                core.set_factory(data, item["id"], None)
            found.append(("closed", {"item": item["id"], "status": item["status"]}))
        if found:
            core.save(backlog_path, data)
    return found


def closed_line(found: list) -> str:
    """The commit line for what close_finished returned."""
    return "factory: closed " + ", ".join(
        f"{fields['item']} ({fields['status']})" for _, fields in found)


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
