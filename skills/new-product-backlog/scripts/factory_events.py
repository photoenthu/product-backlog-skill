# skills/new-product-backlog/scripts/factory_events.py
"""The backlog factory's event log. Pure stdlib.

One JSON object per line, appended to D/factory/events-YYYY-MM.jsonl (UTC
month). Nothing ever rewrites a line. The log is kept small by `upkeep`:
a month older than `compress_after` months has its totals added to
summary.json and is gzipped; a gzipped month older than `delete_after` months
is deleted. The summary is kept, so history outlives the files.
"""
from __future__ import annotations

import copy
import gzip
import json
import os
import re
import zlib
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import compat
import factory_store as store

_LIVE = re.compile(r"^events-(\d{4})-(\d{2})\.jsonl$")
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}")
_PACKED = re.compile(r"^events-(\d{4})-(\d{2})\.jsonl\.gz$")


def log_path(backlog_path, when: datetime) -> Path:
    return store.factory_dir(backlog_path) / f"events-{when.astimezone(timezone.utc):%Y-%m}.jsonl"


def summary_path(backlog_path) -> Path:
    return store.factory_dir(backlog_path) / "summary.json"


def append(backlog_path, type_: str, now: datetime | None = None, **fields) -> dict:
    """Write one event. Fields that are None are left out."""
    now = now or store.now_utc()
    event = {"ts": store.iso(now), "type": type_}
    event.update({k: v for k, v in fields.items() if v is not None})
    store.ensure_dir(backlog_path)
    path = log_path(backlog_path, now)
    lead = ""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            if f.tell() > 0:
                f.seek(-1, os.SEEK_END)
                if f.read(1) != b"\n":
                    lead = "\n"        # a crash cut the last line short: keep it apart
    except OSError:
        pass
    # A lone surrogate (from a handler's exception text, say) cannot be
    # written as UTF-8: it is replaced, so that no event fails the tick.
    line = store.plain_text(json.dumps(event, ensure_ascii=False))
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(lead + line + "\n")
    return event


def _read_strict(path: Path) -> list:
    """Every parseable event in one file, oldest first. The file is read as
    bytes and each line decoded on its own, so a line cut short by a crash
    (even inside a multi-byte character) is skipped and costs only itself. A
    file that cannot be read raises (OSError, EOFError, zlib.error)."""
    opener = gzip.open if path.name.endswith(".gz") else open
    out = []
    with opener(path, "rb") as f:
        for raw in f:
            raw = raw.strip()
            if not raw:
                continue
            try:
                event = json.loads(raw.decode("utf-8"))
            except ValueError:        # JSONDecodeError and UnicodeDecodeError
                continue
            if isinstance(event, dict):
                out.append(event)
    return out


_UNREADABLE = (OSError, EOFError, zlib.error)


class _WriteFailed(Exception):
    """An OSError while writing, moving or removing (not while reading)."""


def _guard(func, *args):
    try:
        return func(*args)
    except OSError as exc:
        raise _WriteFailed(str(exc)) from exc


def _read(path: Path) -> list:
    """Like _read_strict, but a file that cannot be read gives []. For readers."""
    try:
        return _read_strict(path)
    except _UNREADABLE:
        return []


def _live_files(backlog_path) -> list:
    """Uncompressed monthly files, newest month first."""
    directory = store.factory_dir(backlog_path)
    if not directory.is_dir():
        return []
    return sorted((p for p in directory.iterdir() if _LIVE.match(p.name)), reverse=True)


def _packed_files(backlog_path) -> list:
    """Compressed monthly files."""
    directory = store.factory_dir(backlog_path)
    if not directory.is_dir():
        return []
    return [p for p in directory.iterdir() if _PACKED.match(p.name)]


def recent(backlog_path, limit: int = 50) -> list:
    """The newest `limit` events, newest first."""
    out: list = []
    for path in _live_files(backlog_path):
        for event in reversed(_read(path)):
            out.append(event)
            if len(out) >= limit:
                return out
    return out


def span(backlog_path, start: datetime, end: datetime, packed: bool = False) -> list:
    """Every event with start <= ts < end, from the live monthly files whose
    month the span touches, in file order (oldest month first). A line that
    cannot be read, or has no usable ts, is skipped. With `packed`, from the
    compressed months too: an event that a month's live file and its archive
    both hold (an upkeep that was interrupted) is given once."""
    start = start.astimezone(timezone.utc)
    end = end.astimezone(timezone.utc)
    first = (start.year, start.month)
    last = (end.year, end.month)
    lo, hi = store.iso(start), store.iso(end)
    out: list = []
    files = _live_files(backlog_path) + (_packed_files(backlog_path) if packed else [])
    held: Counter = Counter()           # what the live file before its archive gave
    for path in sorted(files):          # a month's live file is before its archive
        match = _LIVE.match(path.name) or _PACKED.match(path.name)
        if match is None or not first <= (int(match.group(1)), int(match.group(2))) <= last:
            continue
        archive = path.name.endswith(".gz")
        found = [e for e in _read(path) if isinstance(e.get("ts"), str) and lo <= e["ts"] < hi]
        for event in found:
            if archive and held[_key(event)] > 0:
                held[_key(event)] -= 1
                continue
            out.append(event)
        if packed and not archive:
            held = Counter(_key(e) for e in found)
    return out


def add_to_days(days: dict, events: list) -> dict:
    """Fold run-finished events into per-day totals, in place."""
    for event in events:
        if event.get("type") != "run-finished":
            continue
        ts = event.get("ts")
        if not isinstance(ts, str) or not _DAY.match(ts):
            continue
        day = days.setdefault(ts[:10],
                              {"runs": 0, "outcomes": {}, "stages": {}, "models": {}})
        day["runs"] += 1
        outcome = event.get("outcome")
        if not isinstance(outcome, str) or not outcome:
            outcome = "unknown"
        day["outcomes"][outcome] = day["outcomes"].get(outcome, 0) + 1
        stage = event.get("stage")
        if not isinstance(stage, str) or not stage:
            stage = "unknown"
        day["stages"][stage] = day["stages"].get(stage, 0) + 1
        usage = event.get("usage")
        if not isinstance(usage, dict):
            continue
        for model, used in usage.items():
            if not isinstance(used, dict):
                continue
            totals = day["models"].setdefault(model, {k: 0 for k in store.USAGE_KEYS})
            for key in store.USAGE_KEYS:
                value = used.get(key)
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    totals[key] += value
    return days


def load_summary(backlog_path) -> dict:
    summary = {"version": 1, "rolled": [], "days": {}}
    try:
        stored = json.loads(summary_path(backlog_path).read_bytes().decode("utf-8"))
    except (OSError, ValueError):
        return summary
    if isinstance(stored, dict):
        if isinstance(stored.get("rolled"), list):
            summary["rolled"] = stored["rolled"]
        if isinstance(stored.get("days"), dict):
            summary["days"] = stored["days"]
    return summary


def days(backlog_path, last: int = 14, now: datetime | None = None) -> dict:
    """Per-day totals for the last `last` days: the summary of compressed
    months plus the uncompressed files."""
    now = now or store.now_utc()
    summary = load_summary(backlog_path)
    out = copy.deepcopy(summary["days"])
    live: dict = {}
    for path in _live_files(backlog_path):
        match = _LIVE.match(path.name)
        if f"{match.group(1)}-{match.group(2)}" in summary["rolled"]:
            continue          # already in the summary; upkeep was interrupted
        add_to_days(live, _read(path))
    out.update(live)
    cutoff = (now.astimezone(timezone.utc) - timedelta(days=last - 1)).strftime("%Y-%m-%d")
    return {day: totals for day, totals in out.items() if day >= cutoff}


def _months_old(year: int, month: int, now: datetime) -> int:
    return (now.year - year) * 12 + now.month - month


def _key(event: dict) -> str:
    return json.dumps(event, sort_keys=True, ensure_ascii=False)


def _write_archive(target: Path, chunks: list) -> None:
    """Write the gzip beside the target and move it into place, so an archive
    that exists is always complete."""
    tmp = Path(str(target) + ".tmp")
    with gzip.open(tmp, "wb") as dst:
        for chunk in chunks:
            dst.write(chunk)
    compat.replace(tmp, target)


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _summary_shape_ok(stored) -> bool:
    """True if `stored` has the shape add_to_days writes and upkeep relies on."""
    if not isinstance(stored, dict):
        return False
    rolled, found = stored.get("rolled"), stored.get("days")
    if not isinstance(rolled, list) or not all(isinstance(m, str) for m in rolled):
        return False
    if not isinstance(found, dict):
        return False
    for day in found.values():
        if not isinstance(day, dict):
            return False
        if not _is_int(day.get("runs")):
            return False
        if not all(isinstance(day.get(k), dict) for k in ("outcomes", "stages", "models")):
            return False
        if not all(_is_int(v) for k in ("outcomes", "stages") for v in day[k].values()):
            return False
        for used in day["models"].values():
            if not isinstance(used, dict):
                return False
            if not all(isinstance(used.get(k), (int, float))
                       and not isinstance(used.get(k), bool) for k in store.USAGE_KEYS):
                return False
            if not all(isinstance(v, (int, float)) and not isinstance(v, bool)
                       for v in used.values()):
                return False
    return True


def _load_summary_for_upkeep(backlog_path, done: list, now: datetime) -> dict:
    """The summary. A summary.json that was read and is not valid JSON, or has
    the wrong shape, is set aside as summary.json.<UTC stamp>.bad (never over an
    earlier one) and an empty summary is used. A file that cannot be read
    (OSError other than missing) raises: nothing is changed."""
    path = summary_path(backlog_path)
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return load_summary(backlog_path)
    try:
        ok = _summary_shape_ok(json.loads(raw.decode("utf-8")))
    except ValueError:
        ok = False
    if ok:
        return load_summary(backlog_path)
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    target = path.with_name(f"summary.json.{stamp}.bad")
    n = 1
    while target.exists():
        n += 1
        target = path.with_name(f"summary.json.{stamp}-{n}.bad")
    compat.replace(path, target)
    done.append(("summary-reset", target.name))
    return load_summary(backlog_path)


def _roll_live(backlog_path, path: Path, month: str, summary: dict) -> None:
    """Fold a live month into the summary (once), archive it, remove it.
    Raises one of _UNREADABLE if a file cannot be read, before anything is
    written. A write failure later is also possible; the disk state stays
    safe because the summary is written first and the next pass completes
    the work."""
    packed = Path(str(path) + ".gz")
    live = _read_strict(path)
    if month not in summary["rolled"] and not packed.exists():
        add_to_days(summary["days"], live)
        summary["rolled"].append(month)
        _guard(store.write_json, summary_path(backlog_path), summary)
        _guard(_write_archive, packed, [path.read_bytes()])
    elif packed.exists():
        if month not in summary["rolled"]:
            # An archive with no roll-up (summary lost): count what it holds.
            add_to_days(summary["days"], _read_strict(packed))
            summary["rolled"].append(month)
            _guard(store.write_json, summary_path(backlog_path), summary)
        # Already rolled. Whatever the archive does not hold is late (a clock
        # that went backwards); a leftover from a crash is all in the archive.
        with gzip.open(packed, "rb") as f:
            old_bytes = f.read()
        held = Counter(_key(e) for e in _read_strict(packed))
        late = []
        for event in live:
            if held[_key(event)] > 0:
                held[_key(event)] -= 1
            else:
                late.append(event)
        if late:
            # Summary first, then archive, then unlink. A crash between the
            # first two can count the late events twice; accepted, it needs a
            # clock fault and a crash in the same instant.
            add_to_days(summary["days"], late)
            _guard(store.write_json, summary_path(backlog_path), summary)
            if old_bytes and not old_bytes.endswith(b"\n"):
                old_bytes += b"\n"
            tail = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in late)
            _guard(_write_archive, packed, [old_bytes, tail.encode("utf-8")])
    else:
        _guard(_write_archive, packed, [path.read_bytes()])
    _guard(path.unlink)


def upkeep(backlog_path, compress_after: int, delete_after: int,
           now: datetime | None = None) -> list:
    """Roll up and gzip months at least `compress_after` months old; delete
    gzipped months at least `delete_after` months old, once their totals are
    in the summary. Returns what was done as (action, filename) pairs; action
    is compressed, deleted, unreadable (a file that could not be read was left
    alone), failed (a write or move failed; the month is left for the next
    pass) or summary-reset (a corrupt summary.json was set aside under a
    stamped .bad name). An unreadable summary.json (OSError) raises. Safe to
    interrupt and repeat: a month is added to the summary once."""
    now = (now or store.now_utc()).astimezone(timezone.utc)
    directory = store.factory_dir(backlog_path)
    done: list = []
    if not directory.is_dir():
        return done
    summary = _load_summary_for_upkeep(backlog_path, done, now)
    for path in sorted(directory.iterdir()):
        match = _LIVE.match(path.name)
        if match:
            if _months_old(int(match.group(1)), int(match.group(2)), now) < compress_after:
                continue
            month = f"{match.group(1)}-{match.group(2)}"
            try:
                _roll_live(backlog_path, path, month, summary)
            except _WriteFailed:
                summary = load_summary(backlog_path)
                done.append(("failed", path.name))
                continue
            except _UNREADABLE:
                summary = load_summary(backlog_path)
                done.append(("unreadable", path.name))
                continue
            done.append(("compressed", path.name))
            continue
        match = _PACKED.match(path.name)
        if not match:
            continue
        month = f"{match.group(1)}-{match.group(2)}"
        if month not in summary["rolled"]:
            try:
                add_to_days(summary["days"], _read_strict(path))
            except _UNREADABLE:
                done.append(("unreadable", path.name))
                continue
            summary["rolled"].append(month)
            try:
                store.write_json(summary_path(backlog_path), summary)
            except OSError:
                summary = load_summary(backlog_path)
                done.append(("failed", path.name))
                continue
        if _months_old(int(match.group(1)), int(match.group(2)), now) >= delete_after:
            path.unlink()
            done.append(("deleted", path.name))
    return done
