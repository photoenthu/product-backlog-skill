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
import re
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import factory_store as store

_LIVE = re.compile(r"^events-(\d{4})-(\d{2})\.jsonl$")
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
    with open(log_path(backlog_path, now), "a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")
    return event


def _read(path: Path) -> list:
    """Every parseable event in one file, oldest first. A line cut short by a
    crash is skipped."""
    opener = gzip.open if path.name.endswith(".gz") else open
    out = []
    try:
        with opener(path, "rt", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(event, dict):
                    out.append(event)
    except (OSError, EOFError):
        pass
    return out


def _live_files(backlog_path) -> list:
    """Uncompressed monthly files, newest month first."""
    directory = store.factory_dir(backlog_path)
    if not directory.is_dir():
        return []
    return sorted((p for p in directory.iterdir() if _LIVE.match(p.name)), reverse=True)


def recent(backlog_path, limit: int = 50) -> list:
    """The newest `limit` events, newest first."""
    out: list = []
    for path in _live_files(backlog_path):
        for event in reversed(_read(path)):
            out.append(event)
            if len(out) >= limit:
                return out
    return out


def add_to_days(days: dict, events: list) -> dict:
    """Fold run-finished events into per-day totals, in place."""
    for event in events:
        if event.get("type") != "run-finished":
            continue
        day = days.setdefault(str(event.get("ts", ""))[:10],
                              {"runs": 0, "outcomes": {}, "stages": {}, "models": {}})
        day["runs"] += 1
        outcome = event.get("outcome") or "unknown"
        day["outcomes"][outcome] = day["outcomes"].get(outcome, 0) + 1
        stage = event.get("stage") or "unknown"
        day["stages"][stage] = day["stages"].get(stage, 0) + 1
        for model, used in (event.get("usage") or {}).items():
            totals = day["models"].setdefault(model, {k: 0 for k in store.USAGE_KEYS})
            for key in store.USAGE_KEYS:
                totals[key] += used.get(key) or 0
    return days


def load_summary(backlog_path) -> dict:
    summary = {"version": 1, "rolled": [], "days": {}}
    try:
        stored = json.loads(summary_path(backlog_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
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


def upkeep(backlog_path, compress_after: int, delete_after: int,
           now: datetime | None = None) -> list:
    """Roll up and gzip months at least `compress_after` months old; delete
    gzipped months at least `delete_after` months old. Returns what was done.
    Safe to interrupt and repeat: a month is added to the summary once."""
    now = (now or store.now_utc()).astimezone(timezone.utc)
    directory = store.factory_dir(backlog_path)
    done: list = []
    if not directory.is_dir():
        return done
    for path in sorted(directory.iterdir()):
        match = _LIVE.match(path.name)
        if match and _months_old(int(match.group(1)), int(match.group(2)), now) >= compress_after:
            month = f"{match.group(1)}-{match.group(2)}"
            summary = load_summary(backlog_path)
            if month not in summary["rolled"]:
                add_to_days(summary["days"], _read(path))
                summary["rolled"].append(month)
                store.write_json(summary_path(backlog_path), summary)
            with open(path, "rb") as src, gzip.open(str(path) + ".gz", "wb") as dst:
                shutil.copyfileobj(src, dst)
            path.unlink()
            done.append(("compressed", path.name))
            continue
        match = _PACKED.match(path.name)
        if match and _months_old(int(match.group(1)), int(match.group(2)), now) >= delete_after:
            path.unlink()
            done.append(("deleted", path.name))
    return done
