# skills/new-product-backlog/scripts/factory_governor.py
"""The backlog factory's governor: every rule about spending, as functions that
take their inputs. Pure stdlib.

This module never starts a run and never writes the backlog. Part one (here):
reading the account's usage meter, recording it in the machine's meter file,
totting up a project's spend from its event log (the ledger) and learning what
a point of the meter costs (the rate). The callers (the tick) own every write.

Vocabulary: a family is fable, opus, sonnet or haiku. A reading is one
rate_limit_info, normalised:
  {"windows": {name: {"utilization", "resetsAt", "status"}},
   "overage": {"status", "using"}, "errorCode": str or None}
The meter is the machine folder's meter.json (see factory_machine).
"""
from __future__ import annotations

import statistics
from datetime import datetime, timedelta, timezone

import factory_events as events
import factory_store as store

FAMILIES = ("fable", "opus", "sonnet", "haiku")
SAMPLE_MIN_POINTS = 3
SAMPLES_KEPT = 50
SAMPLES_USED = 20
SAMPLES_NEEDED = 5
MAX_UTILIZATION = 10


def family(name: str) -> str:
    """The first of FAMILIES that the lower-cased name contains, else the name."""
    lowered = str(name).lower()
    for candidate in FAMILIES:
        if candidate in lowered:
            return candidate
    return name


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _reset_iso(value):
    if not _number(value):
        return None
    try:
        return store.iso(datetime.fromtimestamp(value, tz=timezone.utc))
    except (OverflowError, OSError, ValueError):
        return None


def _window(entry: dict):
    util = entry.get("utilization")
    if not _number(util) or not 0 <= util <= MAX_UTILIZATION:
        return None
    status = entry.get("status")
    return {"utilization": float(util), "resetsAt": _reset_iso(entry.get("resetsAt")),
            "status": status if isinstance(status, str) else "allowed"}


def normalise(info) -> dict | None:
    """One rate_limit_info as a reading, or None when it is not a dict."""
    if not isinstance(info, dict):
        return None
    windows: dict = {}
    unified = info.get("unifiedWindows")
    if isinstance(unified, dict):
        for name, entry in unified.items():
            if isinstance(name, str) and isinstance(entry, dict):
                window = _window(entry)
                if window:
                    windows[name] = window
    if not windows:
        window = _window(info)
        if window:
            name = info.get("rateLimitType")
            windows[name if isinstance(name, str) and name else "unknown"] = window
    kind = info.get("rateLimitType")
    if info.get("status") == "rejected" and isinstance(kind, str) and kind and kind not in windows:
        windows[kind] = {"utilization": 1.0, "resetsAt": _reset_iso(info.get("resetsAt")),
                         "status": "rejected"}
    overage_status = info.get("overageStatus")
    code = info.get("errorCode")
    return {"windows": windows,
            "overage": {"status": overage_status if isinstance(overage_status, str) else None,
                        "using": info.get("isUsingOverage") is True},
            "errorCode": code if isinstance(code, str) else None}


def record(meter: dict, reading: dict, model: str, at: datetime) -> None:
    """Fold a reading into the meter (mutates it)."""
    stamp = store.iso(at)
    for name, window in reading["windows"].items():
        meter["windows"][name] = {"utilization": window["utilization"],
                                  "resetsAt": window["resetsAt"],
                                  "status": window["status"], "at": stamp}
    if reading["windows"]:
        meter["byModel"][family(model)] = {"at": stamp, "windows": sorted(reading["windows"])}
    overage = reading["overage"]
    meter["overage"] = {"status": overage["status"], "using": overage["using"], "at": stamp}


def governing(meter: dict, model: str) -> list:
    """The windows that govern a model: those its last reading carried, else
    seven_day if on file, else every window on file."""
    on_file = meter.get("windows", {})
    entry = meter.get("byModel", {}).get(family(model))
    names = entry.get("windows") if isinstance(entry, dict) else None
    if isinstance(names, list) and names:
        kept = [n for n in names if n in on_file]
        if kept:
            return kept
    if "seven_day" in on_file:
        return ["seven_day"]
    return sorted(on_file)


def week(meter: dict, names: list, now: datetime) -> tuple:
    """(start, end) of the weekly window: ends at the earliest coming reset of
    the named non-five-hour windows; else the ISO week (Monday, UTC)."""
    now = now.astimezone(timezone.utc)
    ends = []
    for name in names:
        if name.startswith("five_hour"):
            continue
        try:
            reset = store.parse_iso(meter["windows"][name]["resetsAt"])
        except (KeyError, TypeError, ValueError):
            continue
        if reset > now:
            ends.append(reset)
    if ends:
        end = min(ends)
        return end - timedelta(days=7), end
    monday = (now - timedelta(days=now.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0)
    return monday, monday + timedelta(days=7)


def ledger(backlog_path, start: datetime, end: datetime) -> dict:
    """What the factory spent in [start, end), by family:
    {family: {"costUsd", "estimatedUsd", "runs"}}. A run with no usage is
    charged its cap (and counted as estimated)."""
    out: dict = {}

    def row(name):
        return out.setdefault(family(name), {"costUsd": 0.0, "estimatedUsd": 0.0, "runs": 0})

    for event in events.span(backlog_path, start, end):
        kind = event.get("type")
        if kind not in ("run-finished", "run-abandoned"):
            continue
        model = event.get("model")
        usage = event.get("usage")
        if kind == "run-finished" and isinstance(usage, dict) and usage:
            for name, used in usage.items():
                cost = used.get("costUSD") if isinstance(used, dict) else None
                row(name)["costUsd"] += float(cost) if _number(cost) else 0.0
            if isinstance(model, str):
                row(model)["runs"] += 1
            continue
        cap = event.get("capUsd")
        if _number(cap) and cap > 0 and isinstance(model, str):
            entry = row(model)
            entry["costUsd"] += float(cap)
            entry["estimatedUsd"] += float(cap)
            entry["runs"] += 1
    return out


def samples_from_run(first, last, cost_usd) -> list:
    """(window, usd per point) for each window that moved at least
    SAMPLE_MIN_POINTS points between a run's first and last readings."""
    if not isinstance(first, dict) or not isinstance(last, dict):
        return []
    if not _number(cost_usd) or cost_usd <= 0:
        return []
    out = []
    for name, after in last["windows"].items():
        before = first["windows"].get(name)
        if not before or before["resetsAt"] is None or before["resetsAt"] != after["resetsAt"]:
            continue
        points = (after["utilization"] - before["utilization"]) * 100
        if points >= SAMPLE_MIN_POINTS:
            out.append((name, cost_usd / points))
    return out


def add_samples(meter: dict, samples: list, model: str, at: datetime) -> None:
    """Append rate samples to the meter (mutates it), keeping the last SAMPLES_KEPT."""
    stamp = store.iso(at)
    for name, usd in samples:
        kept = meter["samples"].setdefault(name, [])
        kept.append({"at": stamp, "usdPerPoint": usd, "model": family(model)})
        del kept[:-SAMPLES_KEPT]


def rate(meter: dict, gov_cfg: dict, window: str) -> dict:
    """What a point of a window costs: the operator's figure, else the median
    of the last SAMPLES_USED samples (once there are SAMPLES_NEEDED), else None."""
    samples = meter.get("samples", {}).get(window)
    samples = samples if isinstance(samples, list) else []
    count = len(samples)
    by_hand = (gov_cfg or {}).get("ratePerPoint")
    by_hand = by_hand.get(window) if isinstance(by_hand, dict) else None
    if _number(by_hand) and by_hand > 0:
        return {"usdPerPoint": float(by_hand), "source": "hand", "samples": count}
    values = [s["usdPerPoint"] for s in samples[-SAMPLES_USED:]
              if isinstance(s, dict) and _number(s.get("usdPerPoint"))]
    if count >= SAMPLES_NEEDED and len(values) >= SAMPLES_NEEDED:
        return {"usdPerPoint": statistics.median(values), "source": "learned", "samples": count}
    return {"usdPerPoint": None, "source": None, "samples": count}
