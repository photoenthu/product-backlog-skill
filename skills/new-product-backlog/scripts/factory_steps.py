"""The steps only the operator can do: publish a setting, check the live site,
change a DNS record. Pure stdlib.

They are a list on the item itself (`yourSteps`), so they work in a project no
factory runs in. A step comes `before` the build, `after` merging, or it is
`all` of the item. It is closed (`done` or `not-needed`), never deleted: that is
how code knows not to add the same one again.

    kept, made      what a groom proposes, and the list with one step more
    add, close      the operator's acts, from the page or the command line
    held, holds     what the factory waits for: the tick starts no build of an
                    item that is held, and the selection takes none that holds
    settle          a step of the tick: an item that is all the operator's
                    leaves the factory, and what the review of a shipped item
                    left to do becomes steps
    listed          what can be done now, for the page and the command line

Nothing here closes a step by itself. No event and no line for a commit holds
a step's words."""
from __future__ import annotations

import core
import factory_store as store

FIELD = "yourSteps"             # the item's key, and the field of a groom's result
KEYS = ("when", "text", "why")  # a groom's entry
LOOK_MAX = 20                   # entries of a result that are looked at
GROOM_EACH_MAX = 3              # before, and after, from one groom
OPEN_STATUSES = ("new", "pending")

SCHEMA = {"type": "array", "items": {"type": "object", "properties": {
    "when": {"type": "string"}, "text": {"type": "string"}, "why": {"type": "string"}}}}
"""The field's shape in the groom's schema. It names no limit, no choice of
values and no required part: the CLI enforces what it is given, and a run can
then end with no result. The prompt says the limits; kept applies them."""


def schema(whole: dict, cfg) -> dict:
    """The result schema `whole` under `cfg`: with the field while the switch
    is on, else as it is."""
    if not store.steps_on(cfg):
        return whole
    return dict(whole, properties=dict(whole["properties"], **{FIELD: SCHEMA}))


# ------------------------------------------------------- what an item holds ----

def _damaged(item) -> bool:
    return (isinstance(item, dict) and FIELD in item
            and bool(core._validate_steps(item[FIELD], "")))


def on_item(item) -> list:
    """The item's steps; [] for an item in another shape."""
    if not isinstance(item, dict) or FIELD not in item or _damaged(item):
        return []
    return item[FIELD]


def open_steps(item) -> list:
    """The steps still to do. A discarded item has none, and on a shipped one
    only those for after merging are left."""
    status = item.get("status") if isinstance(item, dict) else None
    if status == "discarded":
        return []
    return [step for step in on_item(item) if "closed" not in step
            and (step["when"] == "after" or status != "shipped")]


def due(item) -> list:
    """The open steps that can be done now: those before the build, the whole
    item, and once it has shipped those for after merging."""
    shipped = isinstance(item, dict) and item.get("status") == "shipped"
    return [step for step in open_steps(item) if (step["when"] == "after") == shipped]


def before(item) -> list:
    """The open steps the build waits for."""
    return [step for step in open_steps(item) if step["when"] == "before"]


def whole(item):
    """The open step that says the item is all the operator's, or None."""
    return next((step for step in open_steps(item) if step["when"] == "all"), None)


def holds(item) -> bool:
    """Whether the factory must not take the item: something comes first, or
    it is all the operator's. Steps in a shape nobody can read hold too."""
    return _damaged(item) or bool(before(item)) or whole(item) is not None


def held(item) -> bool:
    """Whether the item is at build and its build waits for a step, or it is
    all the operator's (one whose build had started stays in the factory:
    settle). No build starts then, and the item counts neither as waiting nor
    as in flight."""
    obj = item.get("factory") if isinstance(item, dict) else None
    return (isinstance(obj, dict) and obj.get("stage") == "build"
            and item.get("status") in OPEN_STATUSES and holds(item))


def _waiting(item) -> list:
    """What a groom in mode report proposed and nobody has accepted yet."""
    found = item
    for key in ("factory", "groom", "pending", "steps"):
        found = found.get(key) if isinstance(found, dict) else None
    return found


def given(item, waiting=True) -> list:
    """The item's steps as a run is told of them, the closed ones too: what
    was found when one was done can change what is built. Those a groom
    proposed and that wait for the operator are told as open, as the later
    runs see the item with its other waiting changes. Not to another groom
    (`waiting` False): its record takes the place of the one they stand in,
    so it has to name them again."""
    told = []
    waiting = [dict(entry, id=0) for entry in kept(_waiting(item), item)[0]] if waiting else []
    for step in on_item(item) + waiting:
        entry = {"when": step["when"], "text": step["text"]}
        if "why" in step:
            entry["why"] = step["why"]
        closed = step.get("closed")
        entry["state"] = ("open" if closed is None else
                          "done" if closed["how"] == "done" else "not needed")
        if closed and "note" in closed:
            entry["note"] = closed["note"]
        told.append(entry)
    return told


def told(payload: dict, item, waiting=True) -> dict:
    """A run's input with the item's steps, when it has any. Without any the
    input is what it was before there were steps."""
    steps = given(item, waiting)
    if steps:
        payload[FIELD] = steps
    return payload


# ----------------------------------------------------------- one step more ----

def text_key(text) -> str:
    """A step's words as two steps are compared: without case and spacing."""
    return "".join(store.fold_name(text).split()) if isinstance(text, str) else ""


def _taken(steps) -> set:
    return {text_key(step["text"]) for step in steps}


def made(steps, when, text, why, by, now) -> list:
    """`steps` with one more. The same list when its words are there already,
    on a closed step too, or when there is no room."""
    if text_key(text) in _taken(steps) or len(steps) >= core.STEPS_MAX:
        return steps
    if when == "all" and any(step["when"] == "all" for step in steps):
        return steps
    step = {"id": max([s["id"] for s in steps], default=0) + 1, "when": when, "text": text}
    if why:
        step["why"] = why
    step.update(by=by, at=store.iso(now))
    return steps + [step]


def _kept_entry(raw):
    """A groom's entry as {"when", "text", "why"?}, or None."""
    if not (isinstance(raw, dict) and {"when", "text"} <= set(raw) <= set(KEYS)):
        return None
    if not (isinstance(raw["when"], str) and raw["when"] in core.STEP_WHEN):
        return None
    entry = {"when": raw["when"]}
    for key, most in (("text", core.STEP_TEXT_MAX), ("why", core.STEP_WHY_MAX)):
        value = raw.get(key)
        if value is None and key == "why":
            continue
        if not (isinstance(value, str) and core.is_plain_line(value.strip(), most)):
            return None
        entry[key] = value.strip()
    return entry


def kept(raw, item) -> tuple:
    """(entries, dropped) of a groom's `yourSteps`, whatever shape it has. At
    most GROOM_EACH_MAX before and as many after, or the one that says the
    whole item is the operator's, and then no other. Left out: what is not
    well formed, what the item has already, and an `all` on an item that ever
    had one, so a closed one never comes back. Never raises."""
    if raw is None:
        return [], 0
    if not isinstance(raw, list):
        return [], 1
    there = on_item(item)
    taken, had_all = _taken(there), any(step["when"] == "all" for step in there)
    found: list = []
    for value in raw[:LOOK_MAX]:
        entry = _kept_entry(value)
        if entry is None or text_key(entry["text"]) in taken:
            continue
        if entry["when"] == "all" and had_all:
            continue
        if sum(1 for e in found if e["when"] == entry["when"]) >= (
                1 if entry["when"] == "all" else GROOM_EACH_MAX):
            continue
        taken.add(text_key(entry["text"]))
        found.append(entry)
    if any(entry["when"] == "all" for entry in found):
        found = [entry for entry in found if entry["when"] == "all"]
    found = found[:max(0, core.STEPS_MAX - len(there))]
    return found, len(raw) - len(found)


def with_entries(item, entries, by, now) -> list:
    """The item's steps with a groom's kept `entries` added."""
    steps = on_item(item)
    for entry in entries:
        steps = made(steps, entry["when"], entry["text"], entry.get("why"), by, now)
    return steps


def carried(item, target, target_started, now) -> list:
    """The steps of `target` with the open ones of `item`, which is merged
    into it or whose part it is. A step comes after merging when the build of
    `target` has started, and so does one that was all of `item`: it is not
    all of `target`. One the target has with the same words comes before its
    build when either does. Raises BacklogError when one does not fit."""
    steps = on_item(target)
    for step in open_steps(item):
        when = "before" if step["when"] == "before" and not target_started else "after"
        key = text_key(step["text"])
        if key not in _taken(steps) and len(steps) >= core.STEPS_MAX:
            raise core.BacklogError(f"{target.get('id')} has {core.STEPS_MAX} steps of yours, so "
                                    f"there is no room for those of {item.get('id')}")
        if when == "before":
            steps = [dict(s, when="before") if s["when"] == "after" and "closed" not in s
                     and text_key(s["text"]) == key else s for s in steps]
        steps = made(steps, when, step["text"], step.get("why"), step["by"], now)
    return steps


# -------------------------------------------------------- the operator's acts ----

def _row(path, item_id) -> tuple:
    data = core.load(path)
    item = core.get_item(data, item_id)
    if _damaged(item):
        raise core.BacklogError(f"the steps of {item_id} cannot be read: run backlog.py validate")
    return data, item


def _said(path, item_id, summary, event, fields) -> dict:
    """What an act returns. The caller writes the events and commits the line;
    neither holds the step's words."""
    events = [[event, dict({"item": item_id}, **fields)]]
    return {"item": item_id, "step": fields["step"], "summary": summary,
            "line": f"{item_id}: {'step added' if event == 'step-added' else 'step closed'}",
            "events": events if store.factory_dir(path).is_dir() else []}


def _started(path, item) -> bool:
    import factory_build                # here: it loads the stages that load this module
    return factory_build.started(item, path)


def checked(when, text, why=None) -> tuple:
    """The operator's words for a new step, as they are stored."""
    import factory_stages as stages     # here, as above
    if when not in core.STEP_WHEN:
        raise core.BacklogError("when must be one of " + ", ".join(core.STEP_WHEN))
    return (when, stages.operator_line("step", text, core.STEP_TEXT_MAX),
            stages.operator_line("why", why, core.STEP_WHY_MAX, required=False))


def add(path, item_id, when, text, why, now) -> dict:
    """The operator adds a step. The caller holds core.write_lock."""
    when, text, why = checked(when, text, why)
    data, item = _row(path, item_id)
    steps, status = on_item(item), item.get("status")
    if status == "discarded":
        raise core.BacklogError(f"{item_id} is discarded: there is nothing left to do for it")
    if when != "after":
        if status == "shipped":
            raise core.BacklogError(f"{item_id} has shipped: a step for it comes after merging")
        if _started(path, item):
            raise core.BacklogError(f"{item_id} is being built already, so nothing can come before "
                                    "that any more: add the step for after merging")
    if text_key(text) in _taken(s for s in steps if "closed" not in s):
        raise core.BacklogError(f"{item_id} has this step already")
    if when == "all" and any(s["when"] == "all" and "closed" not in s for s in steps):
        raise core.BacklogError(f"{item_id} is marked as yours to do already")
    if len(steps) >= core.STEPS_MAX:
        raise core.BacklogError(f"{item_id} has {core.STEPS_MAX} steps, which is the most an item "
                                "can have")
    if when == "all":       # it takes the place of one the operator closed; a groom's never does
        steps = [s for s in steps if s["when"] != "all"]
    number = max([s["id"] for s in on_item(item)], default=0) + 1
    step = {"id": number, "when": when, "text": text}
    if why:
        step["why"] = why
    step.update(by="operator", at=store.iso(now))
    core.edit_item(data, item_id, your_steps=steps + [step])
    core.save(path, data)
    after = {"before": "The build of {item} waits for it.",
             "after": ("You can do it now." if status == "shipped"
                       else "It is listed for you once {item} has shipped."),
             "all": "{item} is yours to do: the factory leaves it alone."}[when]
    if when == "before" and whole(item) is not None:
        after = "All of {item} is yours to do, so no build waits for it."
    return _said(path, item_id, f"Step {number} is added to {item_id}. " + after.format(
        item=item_id), "step-added", {"step": number, "when": when, "from": "operator"})


def new(wanted, status, now) -> list:
    """The steps of an item that is being written down: `wanted` is
    [(when, text)], the operator's words."""
    steps = []
    for when, text in wanted:
        when, text, _ = checked(when, text)
        if status == "discarded":
            raise core.BacklogError("an item that is discarded has nothing left to do")
        if when != "after" and status == "shipped":
            raise core.BacklogError("an item that is shipped has nothing left to build: a step "
                                    "for it comes after merging")
        more = made(steps, when, text, None, "operator", now)
        if more is steps:
            raise core.BacklogError("a step is named twice, or there is more than one --mine, or "
                                    f"there are more than {core.STEPS_MAX} steps")
        steps = more
    return steps


def close(path, item_id, number, how, note, now, via, text=None) -> dict:
    """The operator says that a step is done, or not needed. With `text` (the
    words the page showed) nothing is closed when the step has other words
    by now: intake.Changed, 409 in the page. The caller holds
    core.write_lock."""
    import factory_intake as intake     # here, as above
    import factory_stages as stages
    if how not in core.STEP_HOW:
        raise core.BacklogError("how must be one of " + ", ".join(core.STEP_HOW))
    note = stages.operator_line("note", note, core.NOTE_MAX, required=False)
    data, item = _row(path, item_id)
    step = next((s for s in open_steps(item) if s["id"] == number), None)
    if step is None or (text is not None and step["text"] != text):
        if text is not None:
            raise intake.Changed(f"This step of {item_id} changed since you looked. Look again.")
        raise core.BacklogError(f"{item_id} has no open step {number}")
    if step["when"] == "all" and how == "done":
        raise core.BacklogError(f"all of {item_id} is yours to do: when it is done, mark the item "
                                "as shipped")
    closed = {"how": how, "at": store.iso(now)}
    if note:
        closed["note"] = note
    was_held = held(item)
    row = core.edit_item(data, item_id, your_steps=[
        dict(s, closed=closed) if s is step else s for s in on_item(item)])
    core.save(path, data)
    said = f"Step {number} of {item_id} is " + ("done." if how == "done" else "not needed.")
    if step["when"] == "all":
        said = f"The factory can take {item_id} again"
        left = len(before(row))
        said += (f", once the {left} step{'' if left == 1 else 's'} before its build "
                 f"{'is' if left == 1 else 'are'} done." if left else ".")
    elif was_held and not held(row):
        said += " Its build can start now."
    elif before(row):
        left = len(before(row))
        said += f" {left} more to do before the build." if left > 1 else \
            " 1 more to do before the build."
    return _said(path, item_id, said, "step-closed", {"step": number, "how": how, "via": via})


# ------------------------------------------------------------ the tick's step ----

def _leaves(item) -> bool:
    """Whether an item of the factory is all the operator's and can go: no
    build of it has started."""
    obj = item.get("factory")
    return (isinstance(obj, dict) and bool(obj) and item.get("status") in OPEN_STATUSES
            and whole(item) is not None and "build" not in obj and "rework" not in obj)


def _left_over(item, now) -> list:
    """The steps of a shipped item with what its build and its review left to
    do, or the same list when that is on it already. A line that is not plain
    or does not fit is passed over."""
    import factory_asks as asks         # here: it imports this module
    steps = on_item(item)
    if _damaged(item):
        return steps
    for by, text, why in asks.left_to_do(item):
        if core.is_plain_line(text, core.STEP_TEXT_MAX):
            steps = made(steps, "after", text, why, by, now)
    return steps


def _finds(data, cfg, now) -> tuple:
    """(items that leave the factory, [(item, its new steps)] of shipped ones)."""
    leaving = [item for item in data["items"] if _leaves(item)]
    grown = []
    if store.steps_on(cfg):
        for item in data["items"]:
            obj = item.get("factory")
            if item.get("status") != "shipped" or not isinstance(obj, dict) \
                    or obj.get("stage") != "done":
                continue
            steps = _left_over(item, now)
            if len(steps) > len(on_item(item)):
                grown.append((item, steps))
    return leaving, grown


def settle(path, cfg, now) -> dict:
    """Take each item that is all the operator's out of the factory, its groom
    remembered as factory leave does, and turn what the review of a shipped
    item left to do into steps, however it shipped: {"events", "lines"}, for
    the caller to write and commit. One save under core.write_lock; with
    nothing to do no lock is taken. An item core refuses to write is left as
    it is."""
    out = {"events": [], "lines": []}
    if not any(_finds(core.load(path), cfg, now)):
        return out
    import factory_intake as intake     # here, as above
    with core.write_lock(path):
        data = core.load(path)
        leaving, grown = _finds(data, cfg, now)
        for item in leaving:
            gone = intake.left_on_github(item["factory"])
            try:
                core.set_factory(data, item["id"], None)
            except core.BacklogError:
                continue
            intake.remember(path, item, now)
            out["events"].append(["yours", {"item": item["id"], "name": item["name"]}])
            if gone:
                out["events"].append(["pr-left", dict(item=item["id"], **gone)])
            out["lines"].append(f"factory: {item['id']} is the operator's, out of the factory")
        for item, steps in grown:
            fresh = steps[len(on_item(item)):]
            try:
                core.edit_item(data, item["id"], your_steps=steps)
            except core.BacklogError:
                continue
            out["events"] += [["step-added", {"item": item["id"], "step": step["id"],
                                              "when": "after", "from": step["by"]}]
                              for step in fresh]
            out["lines"].append(f"factory: {item['id']} has {len(fresh)} "
                                f"step{'' if len(fresh) == 1 else 's'} left after merging")
        if out["lines"]:
            core.save(path, data)
    return out


# ------------------------------------------------------------------ the list ----

GROUPS = (("before", "Holding up a build"), ("after", "Left after merging"),
          ("all", "Yours to do"))


def listed(data) -> dict:
    """What the operator can do now: {"count", "groups": [{"when", "title",
    "steps"}]}, a step with its item's id, name and status. The items by
    priority and then id. Never raises on a row."""
    rows = [item for item in data.get("items") or [] if isinstance(item, dict)]
    rows.sort(key=lambda item: (core.PRIORITIES.index(item["priority"])
                                if item.get("priority") in core.PRIORITIES else 9,
                                int(core.ID_RE.match(str(item.get("id"))).group(1))
                                if core.ID_RE.match(str(item.get("id"))) else 0))
    groups = []
    for when, title in GROUPS:
        steps = [dict(step, item=item["id"], name=item.get("name"), status=item.get("status"))
                 for item in rows for step in due(item) if step["when"] == when]
        if steps:
            groups.append({"when": when, "title": title, "steps": steps})
    return {"count": sum(len(group["steps"]) for group in groups), "groups": groups}


def waits(data) -> list:
    """[{"id", "name", "key", "now", "steps"}] of the items in the factory
    with a step open before the build. `now` is held: the build waits for
    nothing else. The key names the newest such step, a closed one too: it
    changes when another is added and not when one is closed, so each wait
    is said once on Telegram."""
    found = []
    for item in data.get("items") or []:
        steps = before(item)
        if steps and isinstance(item.get("factory"), dict) and item.get("status") in OPEN_STATUSES:
            newest = max(step["id"] for step in on_item(item) if step["when"] == "before")
            found.append({"id": item["id"], "name": item.get("name"), "now": held(item),
                          "key": f"step:{item['id']}:{newest}",
                          "steps": [step["text"] for step in steps]})
    return found
