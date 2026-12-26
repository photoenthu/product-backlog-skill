"""What a build or a review came across and did not fix.

A run hands such work over as entries (`noticed` in its result). Code keeps
the ones that are well formed on the item's row, in a record of their own,
and when the item has shipped the tick adds them to the backlog as new items.
No run ever writes the backlog.

    look    in a stage's validate, where git may be asked: what is kept of a
            result goes into the run's folder as noticed.json
    onto    in a stage's next, under the write lock: from there onto the row
    settle  a step of the tick: from the row into the backlog

Nothing here ever fails a run: an entry that is not well formed is left out
and counted. A new item carries `origin`, which says that the factory proposed
it. Three places read it: the selection (proposed), the groom (untouched) and
the merge gates (proposed)."""
from __future__ import annotations

import json

import core
import factory_store as store

FIELD = "noticed"               # the field of a result, and the key of the row's record
FILE = "noticed.json"           # in the run's folder
KEYS = ("kind", "name", "problem", "where", "seen", "whyNot")
TEXTS = {"name": core.NOTICED_NAME_MAX, "problem": core.NOTICED_PROBLEM_MAX,
         "seen": core.NOTICED_SEEN_MAX, "whyNot": core.NOTICED_WHY_NOT_MAX}
PRIORITY = {"defect": "medium", "gap": "low"}
OPEN_STATUSES = ("new", "pending")
LOOK_MAX = 20                   # entries of a result that are looked at
WHERE_LOOK_MAX = 10             # files of an entry that are looked for
ROOM = 4 * 1024
"""Bytes of the row's bound (core.FACTORY_MAX_BYTES) the entries must leave
free: the next stages write to the same row, and a result that fits without
them must not fail because of them."""

SCHEMA = {"type": "array", "items": {"type": "object", "properties": {
    "kind": {"type": "string"}, "name": {"type": "string"}, "problem": {"type": "string"},
    "where": {"type": "array", "items": {"type": "string"}},
    "seen": {"type": "string"}, "whyNot": {"type": "string"}}}}
"""The field's shape in a result's schema. It names no limit, no choice of
values and no required part: the CLI enforces what it is given, and a run can
then end with no result. The prompts say the limits; kept applies them."""


def schema(whole: dict, cfg) -> dict:
    """The result schema `whole` for a run under `cfg`: with the field while
    the switch is on, else as it is."""
    if not store.noticed_on(cfg):
        return whole
    return dict(whole, properties=dict(whole["properties"], **{FIELD: SCHEMA}))


def name_key(text) -> str:
    """A name as two names are compared: without case and spacing."""
    return "".join(store.fold_name(text).split()) if isinstance(text, str) else ""


def others(item, data) -> list:
    """Every other item of the backlog, as the runs are told of it."""
    return [{"id": row["id"], "name": row["name"], "status": row["status"]}
            for row in data["items"] if row["id"] != item["id"]]


# ------------------------------------------------------------ what is kept ----

def _marker(text) -> bool:
    """Whether `text` imitates a marker line of the factory's brief."""
    import factory_stages as stages     # here: it loads the stages that load this module
    return bool(stages._OPEN_RE.search(text)) or stages.BRIEF_CLOSE in text


def _path(value):
    """`value` as a path from the repository's root, or None."""
    import factory_review               # here, as above
    path = factory_review.normal_path(value)
    return path if path and core.is_plain_line(path, core.PATH_MAX) else None


def _kept_entry(raw, there):
    """The entry as the row keeps it, or None. A file that is not there is
    left out; with none left the entry is."""
    if not (isinstance(raw, dict) and set(raw) == set(KEYS)):
        return None
    if not (isinstance(raw["kind"], str) and raw["kind"] in core.NOTICED_KINDS):
        return None
    texts = {key: raw[key].strip() if isinstance(raw[key], str) else None for key in TEXTS}
    if any(not core.is_plain_line(texts[key], most) or _marker(texts[key])
           for key, most in TEXTS.items()):
        return None
    if not isinstance(raw["where"], list):
        return None
    where: list = []
    for value in raw["where"][:WHERE_LOOK_MAX]:
        path = _path(value)
        if path and path not in where and there(path):
            where.append(path)
    if not where:
        return None
    return {"kind": raw["kind"], "name": texts["name"], "problem": texts["problem"],
            "where": where[:core.NOTICED_WHERE_MAX], "seen": texts["seen"],
            "whyNot": texts["whyNot"]}


def _by_kind(entries) -> list:
    """Defects before gaps, otherwise in the order they came."""
    return sorted(entries, key=lambda entry: core.NOTICED_KINDS.index(entry["kind"]))


def kept(raw, there, names=()) -> tuple:
    """(entries, dropped) of a result's `noticed`, whatever shape it has.
    `there(path)` says whether the finished change holds that file; `names`
    are the names that are taken. At most core.NOTICED_RUN_MAX are kept, the
    defects first. Never raises but for what `there` raises."""
    if raw is None:
        return [], 0
    if not isinstance(raw, list):
        return [], 1
    taken = {name_key(name) for name in names}
    found: list = []
    for value in raw[:LOOK_MAX]:
        entry = _kept_entry(value, there)
        if entry is None or name_key(entry["name"]) in taken:
            continue
        taken.add(name_key(entry["name"]))
        found.append(entry)
    found = _by_kind(found)[:core.NOTICED_RUN_MAX]
    return found, len(raw) - len(found)


def before(item, who) -> list:
    """What earlier runs of `who` (build or review) left on the row and nobody
    has settled, without the row's own keys: the run is told of it, and its
    answer takes the place of it (look)."""
    return [{key: entry[key] for key in KEYS} for entry in pending(item) if entry["from"] == who]


def _answered(item, who) -> tuple:
    """(kept, replaced): the row's entries as a new answer of `who` leaves
    them, and those it takes the place of."""
    held = on_row(item)
    gone = [e for e in held if e["from"] == who and "item" not in e and "skipped" not in e]
    return [e for e in held if e not in gone], gone


def look(result, item, ctx, commit, who=None) -> None:
    """Write what is kept of `result` into the run's folder, for onto. Asked
    once the result has passed its stage's checks. `commit` is the commit
    whose files count. The names that are taken come from the run's own
    input.json (what it was told of the backlog), the item's name and its
    row. Never raises: whatever goes wrong here costs the entries, never the
    run.

    With `who` (build or review) a list in the result takes the place of what
    earlier runs of that kind left on the row: the run was told of those
    (before), and one that a rebuild has fixed since must not be added. A
    result without a list replaces nothing, and so does a build that ended
    blocked, which gives no `who`."""
    try:
        if not store.noticed_on(ctx["cfg"]) or FIELD not in result:
            return
        import factory_git as fgit
        folder = store.runs_dir(ctx["backlog_path"]) / ctx["run"]
        try:
            told = json.loads((folder / "input.json").read_text(encoding="utf-8"))
            told = told.get("backlogItems") if isinstance(told, dict) else None
        except (OSError, ValueError, RecursionError):
            told = None
        names = [row.get("name") for row in told if isinstance(row, dict)
                 and row.get("status") != "shipped"] if isinstance(told, list) else []
        replaces = who is not None and isinstance(result[FIELD], list)
        held = _answered(item, who)[0] if replaces else on_row(item)
        names += [item.get("name")] + [entry["name"] for entry in held]

        def there(path) -> bool:
            try:
                return fgit.mode_of(ctx["root"], commit, path) in ("100644", "100755")
            except (ValueError, fgit.GitError):
                return False

        entries, dropped = kept(result[FIELD], there, names)
        store.write_json(folder / FILE, {"entries": entries, "dropped": dropped,
                                         "replaces": replaces})
    except Exception:
        return


def on_row(item) -> list:
    """The entries on the item's row; [] for a row in another shape."""
    obj = item.get("factory") if isinstance(item, dict) else None
    found = obj.get(FIELD) if isinstance(obj, dict) else None
    return found if isinstance(found, list) and not core._validate_noticed(found, "") else []


def pending(item) -> list:
    """The entries nobody has settled yet, in the order they are added."""
    return in_order(on_row(item))


def in_order(entries) -> list:
    """The entries nobody has settled yet, in the order they are added: the
    defects first, and of each kind the build's before the review's."""
    found = [e for e in entries if "item" not in e and "skipped" not in e]
    return sorted(found, key=lambda e: (core.NOTICED_KINDS.index(e["kind"]),
                                        core.NOTICED_FROM.index(e["from"])))


def _looked(ctx) -> tuple:
    """(entries, dropped, replaces) that look wrote for this run; nothing for
    a file that is missing or in another shape."""
    try:
        found = json.loads((store.runs_dir(ctx["backlog_path"]) / ctx["run"] / FILE)
                           .read_text(encoding="utf-8"))
        entries, dropped = found["entries"], found["dropped"]
    except (OSError, ValueError, RecursionError, KeyError, TypeError):
        return [], 0, False
    if not (isinstance(entries, list) and store._whole(dropped, 0, 10 ** 6)):
        return [], 0, False
    good = [entry for entry in entries if isinstance(entry, dict) and set(entry) == set(KEYS)]
    return good, dropped + len(entries) - len(good), found.get("replaces") is True


def _size(obj) -> int:
    text = json.dumps(obj, separators=(",", ":"), ensure_ascii=False)
    return len(store.plain_text(text).encode("utf-8"))


def onto(item, answer, ctx, who) -> dict:
    """A stage's `answer` with what its run noticed added to the row's
    record, and a `noticed` event with how many were kept and dropped. `who`
    is build or review. What the row holds already stays as it is, first, but
    for what this answer takes the place of (look), which the event counts as
    `replaced`. On a row that is nearly full the new entries are dropped from
    the end, never the answer. Runs under the write lock: it reads one small
    file."""
    if not store.noticed_on(ctx["cfg"]):
        return answer
    entries, dropped, replaces = _looked(ctx)
    held, gone = _answered(item, who) if replaces else (list(on_row(item)), [])
    if not entries and not dropped and not gone:
        return answer
    known = {name_key(entry["name"]) for entry in held}
    fresh = [dict(entry, **{"from": who, "run": ctx["run"]}) for entry in entries
             if name_key(entry["name"]) not in known]
    fresh = fresh[:max(0, core.NOTICED_MAX - len(held))]
    row = dict(item.get("factory") or {}, **(answer.get("factory") or {}))
    row = {key: value for key, value in row.items() if value is not None}
    while fresh and (core._validate_noticed(held + fresh, "") or _size(
            dict(row, noticed=held + fresh)) > core.FACTORY_MAX_BYTES - ROOM):
        fresh.pop()
    dropped += len(entries) - len(fresh)
    said = {"run": ctx["run"], "from": who, "kept": len(fresh), "dropped": dropped}
    if gone:
        said["replaced"] = len(gone)
    out = dict(answer, events=list(answer.get("events") or []) + [["noticed", said]])
    if fresh or gone:
        out["factory"] = dict(answer.get("factory") or {}, noticed=(held + fresh) or None)
    return out


def shed(obj) -> tuple:
    """(the row without the entries nobody has settled, how many they were).
    For a stage's answer the row has no room for: what a run noticed must
    never cost another run's paid result (factory._settle)."""
    held = on_row({"factory": obj})
    left = [e for e in held if "item" in e or "skipped" in e]
    if len(left) == len(held):
        return obj, 0
    out = {key: value for key, value in obj.items() if key != FIELD}
    return dict(out, noticed=left) if left else out, len(held) - len(left)


# ---------------------------------------------------- an item of this origin ----

def text_hash(name, description) -> str:
    """A hash of an item's name and its description outside the factory's
    brief, which a groom adds: what `origin.text` holds."""
    import factory_stages as stages     # here, as above
    return stages._hash([name, stages.without_brief(description or "").strip()])


def origin(source, who, name, description, now) -> dict:
    """The `origin` of an item the factory adds, noticed in item `source`."""
    return {"by": "factory", "item": source, "from": who, "at": store.iso(now),
            "text": text_hash(name, description)}


ACCEPTED = "accepted"
"""`origin.text` of an item whose text the operator has accepted. It is no
hash, so the item never counts as untouched."""


def inherited(item) -> dict | None:
    """The `origin` of a part of `item`, or None when the item has none. The
    operator accepted the split, so no groom drops a part by itself."""
    return dict(item["origin"], text=ACCEPTED) if proposed(item) else None


def proposed(item) -> bool:
    """Whether the factory proposed the item itself."""
    found = item.get("origin") if isinstance(item, dict) else None
    return isinstance(found, dict) and found.get("by") == "factory"


def untouched(item) -> bool:
    """Whether the item still has the text the factory gave it."""
    return proposed(item) and item["origin"].get("text") == text_hash(
        item.get("name"), item.get("description"))


def open_count(data) -> int:
    """How many items the factory proposed are open."""
    return sum(1 for item in data["items"]
               if proposed(item) and item.get("status") in OPEN_STATUSES)


# ----------------------------------------------------------- onto the backlog ----

DESCRIPTION = """{problem}

Where: {where}
How it was seen: {seen}
Why it was not done then: {whyNot}

{by}"""
BY = {"build": "Noticed by the factory while building {item}, \"{name}\".",
      "review": "Noticed by the factory while reviewing {item}, \"{name}\"."}
SOURCE_NAME_MAX = 120


def described(entry, source) -> str:
    """The new item's description: the entry's texts in a frame of code's."""
    return DESCRIPTION.format(
        problem=entry["problem"], where=", ".join(entry["where"]), seen=entry["seen"],
        whyNot=entry["whyNot"], by=BY[entry["from"]].format(
            item=source["id"], name=store.one_line(source["name"], SOURCE_NAME_MAX)))


def _due(data) -> list:
    """The shipped items at done with entries nobody has settled."""
    return [item for item in data["items"] if item.get("status") == "shipped"
            and isinstance(item.get("factory"), dict)
            and item["factory"].get("stage") == "done" and pending(item)]


def settle(backlog_path, cfg, now) -> dict:
    """Add what was noticed on each shipped item to the backlog: {"events",
    "lines"}, for the caller to write and commit. The items and the marks on
    the entries are one save, so a crash loses nothing and adds nothing twice.

    At most perItem of one shipped item become items, defects first and the
    build's before the review's, and none while openMax items of this origin
    are open. An entry that is passed over says why (core.NOTICED_SKIPPED) and
    is not tried again. An entry core refuses is one of them. With the switch
    or builds off nothing is touched, and what waits then is added once it is
    on again."""
    out = {"events": [], "lines": []}
    if not store.noticed_on(cfg) or not _due(core.load(backlog_path)):
        return out
    per_item, open_max = store.noticed_limits(cfg)
    with core.write_lock(backlog_path):
        data = core.load(backlog_path)
        for item in _due(data):
            added = _add(data, item, per_item, open_max, now, out["events"])
            if added:
                out["lines"].append(f"factory: {', '.join(added)} added, noticed in {item['id']}")
        core.save(backlog_path, data)
    return out


def _add(data, item, per_item, open_max, now, events) -> list:
    """The ids of the items added for `item`, whose row is marked in `data`."""
    source, entries = item["id"], [dict(entry) for entry in on_row(item)]
    count = sum(1 for e in entries if "item" in e)
    added, why = [], {}
    for entry in in_order(entries):
        reason = None
        if name_key(entry["name"]) in {name_key(row["name"]) for row in data["items"]
                                       if row["status"] != "shipped"}:
            reason = "repeat"
        elif count >= per_item:
            reason = "per-item"
        elif open_count(data) >= open_max:
            reason = "open-limit"
        else:
            text = described(entry, item)
            try:
                new = core.add_item(
                    data, name=entry["name"], description=text, priority=PRIORITY[entry["kind"]],
                    origin=origin(source, entry["from"], entry["name"], text, now))
            except core.BacklogError:
                reason = "refused"
            else:
                entry["item"] = new["id"]
                count += 1
                added.append(new["id"])
                events.append(["noticed-added", {
                    "item": new["id"], "source": source, "from": entry["from"],
                    "kind": entry["kind"], "name": entry["name"]}])
        if reason:
            entry["skipped"] = reason
            why[reason] = why.get(reason, 0) + 1
    if why:
        events.append(["noticed-skipped", {"item": source, "count": sum(why.values()),
                                           "why": why}])
    row = dict(item["factory"], noticed=entries)
    try:
        core.set_factory(data, source, row)
    except core.BacklogError:       # a row with no room for the marks: they must not come back
        row.pop(FIELD)
        core.set_factory(data, source, row)
    return added
