# skills/new-product-backlog/scripts/factory_precedents.py
"""The operator's past answers, kept as precedents. Pure stdlib.

D/factory/precedents.json is committed (factory_store.owned_paths()):

  {"version": 1, "counter": n,
   "precedents": [{"id": "D-001", "at", "item", "question", "answer",
                   "note", "retiredAt"}]}

`note` and `retiredAt` are null when absent. Each text is held on load to
the rule and the limits add() holds a written one to (one plain line), and
`item` to the backlog's id pattern: the file is committed and can arrive
with a pull. A precedent is in force until
it is retired. Ids come from the counter and are never reused: a retired or
deleted precedent keeps its number, and a counter that lags behind the ids
in the file (a hand edit) is repaired on load. A file that cannot be read
raises, so a caller never overwrites it with a fresh one.

No function here takes a lock: the caller holds core.write_lock.
"""
from __future__ import annotations

import copy
import json

import core
import factory_stages as stages
import factory_store as store

VERSION = 1
NAME = "precedents.json"


def path(backlog_path):
    return store.precedents_path(backlog_path)


def _empty() -> dict:
    return {"version": VERSION, "counter": 0, "precedents": []}


def _number(pid) -> int:
    return int(pid[2:])


def _damaged(why: str) -> core.BacklogError:
    return core.BacklogError(f"{NAME} {why}; fix or remove it by hand")


def _optional_text(value) -> bool:
    return value is None or isinstance(value, str)


# The texts of a precedent, with the limit a written one is held to. A file
# that arrives with a pull is read by the same rule as one this module wrote.
TEXT_LIMITS = {"question": core.QUESTION_MAX, "answer": core.WRITTEN_ANSWER_MAX,
               "note": core.NOTE_MAX}


def _text_problem(value, most: int):
    """Why a precedent's text read from the file is not what add() would
    write (one plain line of 1 to `most` characters), or None."""
    if not value.strip():
        return "is empty"
    if len(value) > most:
        return f"is longer than {most} characters"
    return stages.plain_line_problem(value)


def _checked(raw) -> dict:
    """`raw` as the document, or BacklogError naming what is wrong."""
    if not (isinstance(raw, dict) and isinstance(raw.get("precedents"), list)):
        raise _damaged("is not an object with a list of precedents")
    if raw.get("version", VERSION) != VERSION:
        raise _damaged(f"has version {raw.get('version')!r}, this plugin reads {VERSION}")
    counter = raw.get("counter", 0)
    if not (isinstance(counter, int) and not isinstance(counter, bool) and counter >= 0):
        raise _damaged("has a counter that is not a whole number")
    seen = set()
    for n, entry in enumerate(raw["precedents"]):
        if not isinstance(entry, dict):
            raise _damaged(f"has precedents[{n}] that is not an object")
        pid = entry.get("id")
        if not (isinstance(pid, str) and core.PRECEDENT_ID_RE.match(pid)):
            raise _damaged(f"has precedents[{n}] without an id D-NNN")
        if pid in seen:
            raise _damaged(f"has {pid} twice")
        seen.add(pid)
        for key in ("at", "item", "question", "answer"):
            if not isinstance(entry.get(key), str):
                raise _damaged(f"has {pid} without a text {key}")
        for key in ("note", "retiredAt"):
            entry.setdefault(key, None)
            if not _optional_text(entry[key]):
                raise _damaged(f"has {pid} with a {key} that is not text or null")
        if not core.ID_RE.fullmatch(entry["item"]):
            raise _damaged(f"has {pid} with an item that is not an item id BL-NNN")
        for key, most in TEXT_LIMITS.items():
            if entry[key] is None:
                continue
            problem = _text_problem(entry[key], most)
            if problem:
                raise _damaged(f"has {pid} whose {key} {problem}")
    highest = max((_number(e["id"]) for e in raw["precedents"]), default=0)
    raw["version"] = VERSION
    raw["counter"] = max(counter, highest)
    return raw


def load(backlog_path) -> dict:
    """The precedents document. A missing file is the empty shape; one that
    cannot be read, is not JSON or has the wrong shape raises BacklogError."""
    try:
        raw = json.loads(path(backlog_path).read_bytes().decode("utf-8"))
    except FileNotFoundError:
        return _empty()
    except OSError as e:
        raise core.BacklogError(f"could not read {NAME}: {e}")
    except ValueError as e:                  # UnicodeDecodeError and JSONDecodeError
        raise _damaged(f"is not valid JSON ({e})")
    except RecursionError:                   # nested deeper than the decoder goes
        raise _damaged("is not valid JSON (it is nested too deeply)") from None
    return _checked(raw)


def _write(backlog_path, doc: dict) -> None:
    try:
        store.ensure_dir(backlog_path)
        store.write_json(path(backlog_path), doc)
    except OSError as e:
        raise core.BacklogError(f"could not write {NAME}: {e}")


def in_force(doc: dict) -> list:
    """The precedents not retired, newest first."""
    live = [p for p in doc["precedents"] if not p.get("retiredAt")]
    return sorted(live, key=lambda p: _number(p["id"]), reverse=True)


def get(doc: dict, pid):
    for entry in doc["precedents"]:
        if entry.get("id") == pid:
            return entry
    return None


def _counter(doc: dict) -> int:
    highest = max((_number(e["id"]) for e in doc["precedents"]), default=0)
    return max(doc.get("counter") or 0, highest)


def next_id(doc: dict) -> str:
    """The id add() would give the next precedent. Writes nothing."""
    return f"D-{_counter(doc) + 1:03d}"


def _text(field: str, value, most: int, required: bool = True):
    """`value` on one line, a plain line (no control character, no line or
    paragraph separator, no code fence), held to `most` characters. Never
    cut: a text that fails is refused, naming the field."""
    return stages.operator_line(field, value, most, required)


def reserve(backlog_path, doc: dict) -> str:
    """Take the next id for a precedent and write the raised counter, before
    anything names the id. Returns the id. `doc` is changed only when the
    write succeeded. An id reserved and never written by add is burned: it
    is never handed out again."""
    pid = next_id(doc)
    updated = dict(doc, version=VERSION, counter=_number(pid))
    _write(backlog_path, updated)
    doc.update(updated)
    return pid


def add(backlog_path, doc: dict, item_id, question, answer, note, now, pid=None) -> dict:
    """Record a precedent in `doc` and write the file. Returns the new
    precedent. With `pid` (an id reserve gave), the precedent takes it and
    the counter does not move again; without, it takes the next id. `doc` is
    changed only when the write succeeded."""
    if not (isinstance(item_id, str) and core.ID_RE.fullmatch(item_id)):
        raise core.BacklogError(f"item: must be an item id BL-NNN, not {item_id!r}")
    if pid is None:
        pid = next_id(doc)
    elif not (isinstance(pid, str) and core.PRECEDENT_ID_RE.match(pid)):
        raise core.BacklogError(f"id: must be a precedent id D-NNN, not {pid!r}")
    elif get(doc, pid) is not None:
        raise core.BacklogError(f"precedent {pid} is already in {NAME}")
    entry = {"id": pid, "at": store.iso(now), "item": item_id,
             "question": _text("question", question, core.QUESTION_MAX),
             "answer": _text("answer", answer, core.WRITTEN_ANSWER_MAX),
             "note": _text("note", note, core.NOTE_MAX, required=False),
             "retiredAt": None}
    updated = dict(doc, version=VERSION, counter=max(_counter(doc), _number(pid)),
                   precedents=list(doc["precedents"]) + [entry])
    _write(backlog_path, updated)
    doc.update(updated)
    return copy.deepcopy(entry)


def retire(backlog_path, pid, now) -> dict:
    """Retire precedent `pid`: it stays in the file, out of force. Returns
    it. An unknown or already retired id raises BacklogError."""
    doc = load(backlog_path)
    entry = get(doc, pid)
    if entry is None:
        raise core.BacklogError(f"no precedent {pid}")
    if entry.get("retiredAt"):
        raise core.BacklogError(f"precedent {pid} is already retired "
                                f"(since {entry['retiredAt']})")
    entry["retiredAt"] = store.iso(now)
    _write(backlog_path, doc)
    return copy.deepcopy(entry)
