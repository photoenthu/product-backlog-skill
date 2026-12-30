# skills/new-product-backlog/scripts/factory_windows.py
"""Blackout windows for the backlog factory: times of day when no run may
start and no auto-merge may happen. Pure functions of an aware datetime; no
files, no clock. Pure stdlib.

A window: {"days": ["mon", ...], "start": "HH:MM", "end": "HH:MM", "tz": "Area/City"}.
`days` names the day a window STARTS on, in its own timezone. An `end` at or
before `start` means the window runs past midnight into the next day.
"""
from __future__ import annotations

import re
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import compat  # noqa: F401  (finds the time zones on Windows)

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_KEYS = ("days", "start", "end", "tz")
_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def validate(windows: object, prefix: str = "blackout") -> list[str]:
    """Problems with a list of windows (blackout, or quiet hours), each named
    from `prefix`. Empty list == valid."""
    if not isinstance(windows, list):
        return [f"{prefix}: must be a list"]
    problems: list[str] = []
    for i, w in enumerate(windows):
        p = f"{prefix}[{i}]"
        if not isinstance(w, dict) or set(w) != set(_KEYS):
            problems.append(f"{p}: must have exactly days, start, end and tz")
            continue
        days = w["days"]
        if not (isinstance(days, list) and days and all(d in DAYS for d in days)):
            problems.append(f"{p}.days: must be a non-empty list from {', '.join(DAYS)}")
        times_ok = True
        for k in ("start", "end"):
            if not (isinstance(w[k], str) and _HHMM.match(w[k])):
                problems.append(f"{p}.{k}: must be HH:MM on a 24-hour clock")
                times_ok = False
        if times_ok and w["start"] == w["end"]:
            problems.append(f"{p}: start and end must differ")
        try:
            if not isinstance(w["tz"], str):
                raise ValueError
            ZoneInfo(w["tz"])
        except (KeyError, ValueError, OSError):
            problems.append(f"{p}.tz: must be a timezone name such as America/New_York")
    return problems


def _clock(text: str) -> time:
    hours, minutes = text.split(":")
    return time(int(hours), int(minutes))


def _occurrences(window: dict, when: datetime) -> list:
    """(start, end) of this window's occurrences from the day before `when`
    to a week after it."""
    tz = ZoneInfo(window["tz"])
    today = when.astimezone(tz).date()
    start_at, end_at = _clock(window["start"]), _clock(window["end"])
    out = []
    for offset in range(-1, 8):
        day = today + timedelta(days=offset)
        if DAYS[day.weekday()] not in window["days"]:
            continue
        start = datetime.combine(day, start_at, tzinfo=tz)
        end_day = day if end_at > start_at else day + timedelta(days=1)
        out.append((start, datetime.combine(end_day, end_at, tzinfo=tz)))
    return out


def active(windows: list, when: datetime):
    """(window, end) for the blackout window containing `when`, else None.
    With overlapping windows, the one that ends last."""
    best = None
    for w in windows:
        for start, end in _occurrences(w, when):
            if start <= when < end and (best is None or end > best[1]):
                best = (w, end)
    return best


def next_start(windows: list, when: datetime):
    """The earliest window start strictly after `when`, or None."""
    starts = [s for w in windows for s, _ in _occurrences(w, when) if s > when]
    return min(starts) if starts else None


def blocks(windows: list, now: datetime, run_seconds: float):
    """Why a run of up to `run_seconds` may not start at `now`, or None."""
    hit = active(windows, now)
    if hit is not None:
        return {"reason": "inside", "until": hit[1]}
    upcoming = next_start(windows, now)
    if upcoming is not None and now + timedelta(seconds=run_seconds) > upcoming:
        return {"reason": "too-close", "startsAt": upcoming}
    return None
