# skills/new-product-backlog/scripts/factory_machine.py
"""One run at a time across every factory on this machine. Pure stdlib.

Each project has its own launchd job and its own tick lock, so three projects
could start three headless runs at once. Before a tick starts a run it must
hold one of this machine's run slots: a flock on a file in a folder that all
of this user's factories share. The kernel frees that lock when the tick's
process ends, however it ends, so a crash cannot leave one taken for ever.
But the model runs in its own session and can outlive a killed tick, so a
slot also counts as taken while the run noted for it (pid and session id in
queue.json) is still alive; a factory's tick notes the run when it starts. Known limit: a tick killed
after its run starts but before note_run writes the note leaves that run
unprotected until the project's own next tick recovers it.

Turns are fair. A factory that asked and got no slot goes on a waiting list,
and a factory is given no slot while another has been waiting longer. A
waiting entry lapses when its factory stops asking, so nobody waits long
behind an absent one.

  <machine dir>/config.json   {"maxConcurrentRuns": 1}; optional, written by hand
  <machine dir>/queue.json    {"waiting": {...}, "running": {...}}
  <machine dir>/queue.lock    held for milliseconds around queue.json and meter.json
  <machine dir>/meter.json    the usage meter's last readings (factory_governor)
  <machine dir>/slot-N.lock   held for a whole run
  <machine dir>/stop          the stop for every factory (factory_store.machine_stopped)
  <machine dir>/telegram.json, telegram-state.json, telegram.lock, telegram-state.lock
                              Telegram's secret, the reader's state and its locks
                              (factory_telegram)

The folder is ~/.claude/product-backlog-factory, or $BACKLOG_FACTORY_MACHINE_DIR.
Every test sets that variable, so a test never touches the real folder.

Times in queue.json are the factory's UTC strings (YYYY-MM-DDTHH:MM:SSZ),
which sort as text; they are compared as text and never parsed.
"""
from __future__ import annotations

import copy
import json
import math
import os
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

import factory_store as store

try:
    import fcntl
except ImportError:              # no flock on this platform: every turn is granted
    fcntl = None

# The folder is defined in factory_store, which the stop check needs; these
# are the very same objects, so a test that sets or reads either sees both.
ENV = store.MACHINE_ENV
machine_dir = store.machine_dir
MAX_RUNS_LIMIT = 8
QUEUE_LOCK_TRIES = 20
QUEUE_LOCK_PAUSE = 0.1


def max_runs() -> int:
    """How many runs may be going at once on this machine. 1 unless
    config.json says otherwise; anything unreadable or out of range is 1."""
    try:
        text = (machine_dir() / "config.json").read_text(encoding="utf-8")
        value = json.loads(text)["maxConcurrentRuns"]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return 1
    if isinstance(value, bool) or not isinstance(value, int):
        return 1
    return value if 1 <= value <= MAX_RUNS_LIMIT else 1


def _load_queue(directory: Path) -> dict:
    try:
        queue = json.loads((directory / "queue.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):   # RecursionError: nested too deeply
        queue = {}
    if not isinstance(queue, dict):
        queue = {}
    for key in ("waiting", "running"):
        if not isinstance(queue.get(key), dict):
            queue[key] = {}
    return queue


class QueueBusy(OSError):
    """queue.lock stayed held for the whole of the retries."""


@contextmanager
def _locked(directory: Path, name: str = "queue.lock"):
    """queue.lock (or another short lock of the folder, `name`), held for the
    block. It is never waited for long: a process stopped inside it would
    otherwise hang every factory's tick. Raises QueueBusy when it stays held
    for all of the retries."""
    directory.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(directory / name), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        for attempt in range(QUEUE_LOCK_TRIES):
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if attempt == QUEUE_LOCK_TRIES - 1:
                    raise QueueBusy("the machine's queue is busy" if name == "queue.lock"
                                    else f"the machine's {name} is busy")
                time.sleep(QUEUE_LOCK_PAUSE)
        yield
    finally:
        os.close(fd)


@contextmanager
def _queue(directory: Path):
    """queue.json, read and written back under a lock held for milliseconds.
    Raises QueueBusy when the lock stays held."""
    with _locked(directory):
        queue = _load_queue(directory)
        yield queue
        store.write_json(directory / "queue.json", queue)


EMPTY_METER = {"version": 1, "windows": {}, "byModel": {}, "overage": None, "samples": {}}


def read_meter() -> dict:
    """meter.json from the machine folder: what the account's usage meter last
    said (see factory_governor). A missing or unreadable file gives an empty
    meter, and a damaged part of one is dropped (_clean_meter). Takes no
    lock: the file is replaced atomically."""
    try:
        meter = json.loads((machine_dir() / "meter.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):   # RecursionError: nested too deeply
        return copy.deepcopy(EMPTY_METER)
    return _clean_meter(meter)


def _finite_number(value) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def _text_or_none(value):
    return value if isinstance(value, str) else None


def _clean_meter(meter) -> dict:
    """The meter with everything malformed dropped or mended, so that no
    reader trusts a shape the file does not have. A hand edit or a torn
    write must not cost an item a failed attempt."""
    if not isinstance(meter, dict):
        return copy.deepcopy(EMPTY_METER)
    windows = {}
    for name, window in _dict(meter.get("windows")).items():
        if not isinstance(window, dict) or not _finite_number(window.get("utilization")):
            continue
        status = window.get("status")
        windows[name] = {"utilization": window["utilization"],
                         "resetsAt": _text_or_none(window.get("resetsAt")),
                         "status": status if isinstance(status, str) else "allowed",
                         "at": _text_or_none(window.get("at"))}
    by_model = {}
    for name, entry in _dict(meter.get("byModel")).items():
        names = entry.get("windows") if isinstance(entry, dict) else None
        if isinstance(names, list) and all(isinstance(n, str) for n in names):
            by_model[name] = entry
    samples = {}
    for name, kept in _dict(meter.get("samples")).items():
        if isinstance(kept, list):
            samples[name] = [s for s in kept if isinstance(s, dict)
                             and _finite_number(s.get("usdPerPoint")) and s["usdPerPoint"] > 0]
    overage = meter.get("overage")
    return {"version": meter.get("version", 1), "windows": windows, "byModel": by_model,
            "overage": overage if isinstance(overage, dict) else None, "samples": samples}


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def update_meter(change) -> dict:
    """Read the meter, let `change(meter)` mutate it, write it back and return
    it, all under the queue lock. Raises QueueBusy like _queue."""
    directory = machine_dir()
    with _locked(directory):
        meter = read_meter()
        change(meter)
        store.write_json(directory / "meter.json", meter)
    return meter


def _lock_held(directory: Path, number) -> bool:
    """True when someone holds slot-N.lock. Only "would block" means held."""
    fd = os.open(str(directory / f"slot-{number}.lock"), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    finally:
        os.close(fd)                 # closing also drops a lock we just took
    return False


def _in_force(directory: Path, running: dict, alive) -> dict:
    """The running notes that still mean a taken slot: the slot's lock is held,
    or the lock is free but the recorded run is alive (its tick died, the
    model did not). Everything else, damaged or stale, is dropped.

    `alive` runs while the queue lock is held and can take seconds; other
    factories then see "the machine's queue is busy" and ask again on their
    next tick."""
    kept = {}
    for key, entry in running.items():
        if not isinstance(entry, dict) or not isinstance(key, str):
            continue
        try:
            number = int(key) if key.isascii() and key.isdecimal() else None
        except ValueError:
            number = None
        if number is None:
            continue                 # not a plain slot number
        if _lock_held(directory, number):
            kept[key] = entry
            continue
        pid, session_id = entry.get("pid"), entry.get("sessionId")
        if (alive is not None and isinstance(pid, int) and not isinstance(pid, bool)
                and isinstance(session_id, str) and alive(pid, session_id)):
            kept[key] = entry
    return kept


def _try_slot(directory: Path, limit: int, taken):
    """The lowest free slot as (number, fd), or None. `taken` are numbers with
    a note in force. A lock held with no note is skipped too."""
    for number in range(1, limit + 1):
        if str(number) in taken:
            continue
        fd = os.open(str(directory / f"slot-{number}.lock"), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            continue
        except BaseException:
            os.close(fd)
            raise
        return number, fd
    return None


@contextmanager
def turn(backlog_path, name: str, now: datetime, tick_minutes: int, alive=None):
    """Ask for a run slot. Yields {"held": True, "detail": None} and keeps the
    slot for the `with` block, or yields {"held": False, "detail": why} at
    once. It never waits: a refused factory asks again on its next tick.

    A slot counts as taken while its lock is held OR its recorded run is still
    alive: the model runs in its own session, so a tick killed mid-run frees
    the lock while the run carries on. `alive(pid, session_id)` says whether
    that run is still there; with None no note is ever taken for an orphan."""
    if fcntl is None:
        yield {"held": True, "detail": None}
        return
    directory = machine_dir()
    key = str(Path(backlog_path).resolve())
    stamp = store.iso(now)
    slot = None
    detail = None
    busy = False
    try:
        with _queue(directory) as queue:
            queue["running"] = running = _in_force(directory, queue["running"], alive)
            # Entries still in force. A damaged or lapsed one is dropped.
            waiting = {k: v for k, v in queue["waiting"].items()
                       if isinstance(v, dict) and isinstance(v.get("since"), str)
                       and str(v.get("expires", "")) > stamp}
            mine = waiting.pop(key, None)
            since = mine["since"] if mine else stamp
            ahead = sorted((v["since"], str(v.get("name") or k))
                           for k, v in waiting.items() if v["since"] < since)
            limit = max_runs()
            if ahead:
                detail = f"waiting for its turn on this machine, behind {ahead[0][1]}"
            else:
                if len(running) < limit:
                    slot = _try_slot(directory, limit, running)
                if slot is None:
                    names = sorted(str(v.get("name") or "?") for v in running.values())
                    detail = "another factory is running on this machine"
                    if names:
                        detail += f" ({', '.join(names)})"
            if slot is None:
                waiting[key] = {"name": name, "since": since,
                                "expires": store.iso(now + timedelta(minutes=2 * tick_minutes + 1))}
            else:
                running[str(slot[0])] = {"name": name, "path": key, "since": stamp}
            queue["waiting"] = waiting
    except QueueBusy:
        busy = True
    if busy:
        yield {"held": False, "detail": "the machine's queue is busy"}
        return
    if slot is None:
        yield {"held": False, "detail": detail}
        return
    try:
        yield {"held": True, "detail": None}
    finally:
        os.close(slot[1])                    # this is what frees the slot
        try:
            with _queue(directory) as queue:
                # Only our own note: by now another factory may hold this slot.
                if (queue["running"].get(str(slot[0])) or {}).get("path") == key:
                    del queue["running"][str(slot[0])]
        except OSError:
            pass        # a note left behind is dropped by the next factory that asks


def note_run(backlog_path, pid: int, session_id: str) -> None:
    """Record the run's pid and session id on this factory's running note, so
    that the slot stays taken if the tick dies and the run does not."""
    if fcntl is None:
        return
    key = str(Path(backlog_path).resolve())
    try:
        with _queue(machine_dir()) as queue:
            for entry in queue["running"].values():
                if isinstance(entry, dict) and entry.get("path") == key:
                    entry["pid"] = pid
                    entry["sessionId"] = session_id
    except QueueBusy:
        pass


def withdraw(backlog_path) -> None:
    """Take a factory off the waiting list: it is no longer asking."""
    if fcntl is None:
        return
    key = str(Path(backlog_path).resolve())
    try:
        with _queue(machine_dir()) as queue:
            queue["waiting"].pop(key, None)
    except QueueBusy:
        pass            # the entry lapses by itself
