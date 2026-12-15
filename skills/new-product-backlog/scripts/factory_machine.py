# skills/new-product-backlog/scripts/factory_machine.py
"""One run at a time across every factory on this machine. Pure stdlib.

Each project has its own launchd job and its own tick lock, so three projects
could start three headless runs at once. Before a tick starts a run it must
hold one of this machine's run slots: a flock on a file in a folder that all
of this user's factories share. The kernel frees a slot when the tick's
process ends, however it ends, so a crash cannot leave one taken.

Turns are fair. A factory that asked and got no slot goes on a waiting list,
and a factory is given no slot while another has been waiting longer. A
waiting entry lapses when its factory stops asking, so nobody waits long
behind an absent one.

  <machine dir>/config.json   {"maxConcurrentRuns": 1}; optional, written by hand
  <machine dir>/queue.json    {"waiting": {...}, "running": {...}}
  <machine dir>/queue.lock    held for milliseconds around queue.json
  <machine dir>/slot-N.lock   held for a whole run

The folder is ~/.claude/product-backlog-factory, or $BACKLOG_FACTORY_MACHINE_DIR.
Every test sets that variable, so a test never touches the real folder.

Times in queue.json are the factory's UTC strings (YYYY-MM-DDTHH:MM:SSZ),
which sort as text; they are compared as text and never parsed.
"""
from __future__ import annotations

import json
import os
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

import factory_store as store

try:
    import fcntl
except ImportError:              # no flock on this platform: every turn is granted
    fcntl = None

ENV = "BACKLOG_FACTORY_MACHINE_DIR"
MAX_RUNS_LIMIT = 8


def machine_dir() -> Path:
    override = os.environ.get(ENV)
    return Path(override) if override else Path.home() / ".claude" / "product-backlog-factory"


def max_runs() -> int:
    """How many runs may be going at once on this machine. 1 unless
    config.json says otherwise; anything unreadable or out of range is 1."""
    try:
        text = (machine_dir() / "config.json").read_text(encoding="utf-8")
        value = json.loads(text)["maxConcurrentRuns"]
    except (OSError, ValueError, KeyError, TypeError):
        return 1
    if isinstance(value, bool) or not isinstance(value, int):
        return 1
    return value if 1 <= value <= MAX_RUNS_LIMIT else 1


def _load_queue(directory: Path) -> dict:
    try:
        queue = json.loads((directory / "queue.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        queue = {}
    if not isinstance(queue, dict):
        queue = {}
    for key in ("waiting", "running"):
        if not isinstance(queue.get(key), dict):
            queue[key] = {}
    return queue


@contextmanager
def _queue(directory: Path):
    """queue.json, read and written back under a lock held for milliseconds."""
    directory.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(directory / "queue.lock"), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        queue = _load_queue(directory)
        yield queue
        store.write_json(directory / "queue.json", queue)
    finally:
        os.close(fd)


def _try_slot(directory: Path, limit: int):
    """A free slot as (number, fd), or None when every slot is taken."""
    for number in range(1, limit + 1):
        fd = os.open(str(directory / f"slot-{number}.lock"), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            continue
        return number, fd
    return None


@contextmanager
def turn(backlog_path, name: str, now: datetime, tick_minutes: int):
    """Ask for a run slot. Yields {"held": True, "detail": None} and keeps the
    slot for the `with` block, or yields {"held": False, "detail": why} at
    once. It never waits: a refused factory asks again on its next tick."""
    if fcntl is None:
        yield {"held": True, "detail": None}
        return
    directory = machine_dir()
    key = str(Path(backlog_path).resolve())
    stamp = store.iso(now)
    slot = None
    detail = None
    with _queue(directory) as queue:
        # Entries still in force. A damaged or lapsed one is dropped.
        waiting = {k: v for k, v in queue["waiting"].items()
                   if isinstance(v, dict) and isinstance(v.get("since"), str)
                   and str(v.get("expires", "")) > stamp}
        mine = waiting.pop(key, None)
        since = mine["since"] if mine else stamp
        ahead = sorted((v["since"], str(v.get("name") or k))
                       for k, v in waiting.items() if v["since"] < since)
        if ahead:
            detail = f"waiting for its turn on this machine, behind {ahead[0][1]}"
        else:
            slot = _try_slot(directory, max_runs())
            if slot is None:
                names = sorted(str(v.get("name") or "?")
                               for v in queue["running"].values() if isinstance(v, dict))
                detail = "another factory is running on this machine"
                if names:
                    detail += f" ({', '.join(names)})"
        if slot is None:
            waiting[key] = {"name": name, "since": since,
                            "expires": store.iso(now + timedelta(minutes=2 * tick_minutes + 1))}
        else:
            queue["running"][str(slot[0])] = {"name": name, "path": key, "since": stamp}
        queue["waiting"] = waiting
    if slot is None:
        yield {"held": False, "detail": detail}
        return
    try:
        yield {"held": True, "detail": None}
    finally:
        os.close(slot[1])                    # this is what frees the slot
        with _queue(directory) as queue:
            # Only our own note: by now another factory may hold this slot.
            if (queue["running"].get(str(slot[0])) or {}).get("path") == key:
                del queue["running"][str(slot[0])]


def withdraw(backlog_path) -> None:
    """Take a factory off the waiting list: it is no longer asking."""
    if fcntl is None:
        return
    key = str(Path(backlog_path).resolve())
    with _queue(machine_dir()) as queue:
        queue["waiting"].pop(key, None)
