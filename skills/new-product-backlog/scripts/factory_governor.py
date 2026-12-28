# skills/new-product-backlog/scripts/factory_governor.py
"""The backlog factory's governor: every rule about spending, as functions that
take their inputs. Pure stdlib.

This module never starts a run and never writes the backlog. Part one:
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

import math
import statistics
from datetime import datetime, timedelta, timezone

import factory_asks as asks
import factory_events as events
import factory_store as store

FAMILIES = ("fable", "opus", "sonnet", "haiku")
SAMPLE_MIN_POINTS = 3
SAMPLES_KEPT = 50
SAMPLES_USED = 20
SAMPLES_NEEDED = 5
MAX_UTILIZATION = 10
OPERATOR_HOLDS = ("api-billing", "overage", "connectors",   # end only by the operator
                  "unverified", "model")
PROBE_HOLDS = ("limit", "login", "start", "service")        # end when a probe passes
ONE_SCHEDULE = ("login", "start", "service")   # a change among these keeps the hold's schedule
PROBE_WAITS = (10, 20, 40, 80, 160, 320)
PROBE_WAIT_MAX = 360
LIMIT_WAIT_MINUTES = 60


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


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def governing(meter: dict, model: str) -> list:
    """The windows that govern a model: those its last reading carried, else
    seven_day if on file, else every window on file."""
    on_file = _dict(meter.get("windows"))
    entry = _dict(meter.get("byModel")).get(family(model))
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

    # The packed months too: last week can be in a month that is already compressed.
    for event in events.span(backlog_path, start, end, packed=True):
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
    samples = _dict(meter.get("samples")).get(window)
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


# ------------------------------------------------- failure classes, holds ----

def _limit_found(readings: list, result: dict):
    """(rejected window names, latest resetsAt) when the plan's limit was
    reached, else None."""
    names, resets, hit = [], [], False
    for one in readings:
        for name, window in one["windows"].items():
            if window["status"] == "rejected":
                hit = True
                if name not in names:
                    names.append(name)
                if window["resetsAt"]:
                    resets.append(window["resetsAt"])
        if one["errorCode"] == "credits_required":
            hit = True
    text = str(result.get("result") or "").lstrip()
    if result.get("is_error") and text.startswith("You've hit your"):
        hit = True
    return (names, max(resets) if resets else None) if hit else None


def _model_detail(model, stage) -> str:
    """What a `model` hold says: the model, and the stage that uses it (an
    item's or a job's run) as a person reads it, else the probe's."""
    if model and stage:
        which = "the model %s that the %s stage uses" % (model, asks.stage_name(stage))
    elif stage:
        which = "the model the %s stage uses" % asks.stage_name(stage)
    elif model:
        which = "the probe's model %s" % model
    else:
        which = "the model this run asked for"
    return which + " does not exist, or this account cannot use it"


def _retry_detail(count, status) -> str:
    known = isinstance(status, int) and not isinstance(status, bool)
    last = "HTTP %d" % status if known else "no HTTP status (no network?)"
    return "no result after %d API retr%s, the last with %s" % (
        count, "y" if count == 1 else "ies", last)


def classify(done: dict, is_probe: bool, model=None, stage=None):
    """What a finished run says about the factory itself, not the item:
    {"kind", "detail", "until"} or None (an item's failure, or no failure).

    Only a violation can hold a run that succeeded (no error, a result object
    that is not is_error): whatever status or rejected window it carries, the
    reserve refuses what a rejected window governs. A run that could not start
    is the factory's only when the binary is missing or cannot be run
    (startError "binary"); a probe has no item to blame, so any start failure
    of the probe counts.

    The signals measured on Claude Code 2.1.327 (the front-half spec's facts
    table): `authentication_failed` or "Not logged in" is `login`;
    `model_not_found`, or HTTP 404 with `not_found_error`, is `model`, an
    operator hold whose detail names `model` and the `stage` that uses it
    (None for the configured probe); API retries and no result object is
    `service`."""
    result = done.get("result")
    result = result if isinstance(result, dict) else {}
    status = result.get("api_error_status")
    readings = [r for r in (normalise(done.get("meter")), normalise(done.get("firstMeter")))
                if r]
    violation = done.get("violation")
    if isinstance(violation, dict) and violation.get("kind") in OPERATOR_HOLDS:
        return {"kind": violation["kind"], "detail": violation.get("detail"), "until": None}
    if not (done.get("error") or result.get("is_error") or not result):
        return None                 # it succeeded
    limit = _limit_found(readings, result)
    if limit:
        names, until = limit
        detail = "the plan's usage limit was reached"
        if names:
            detail += " (" + ", ".join(names) + ")"
        return {"kind": "limit", "detail": detail, "until": until}
    if status in (401, 403) and not isinstance(status, bool):
        return {"kind": "login", "until": None,
                "detail": "the login was refused (HTTP %d)" % status}
    named = done.get("assistantError")
    text = str(result.get("result") or "").lstrip()
    # The text counts only beside terminal_reason "api_error": a model's own
    # words never make a login hold.
    if named == "authentication_failed" or (
            result.get("is_error") and result.get("terminal_reason") == "api_error"
            and text.startswith("Not logged in")):
        return {"kind": "login", "until": None,
                "detail": "claude is not logged in: run claude and type /login"}
    if named == "model_not_found" or (status == 404 and not isinstance(status, bool)
                                      and result.get("api_error_type") == "not_found_error"):
        return {"kind": "model", "until": None, "detail": _model_detail(model, stage)}
    start = done.get("startError")
    if start == "binary" or (is_probe and start):
        return {"kind": "start", "detail": done.get("error") or "the run could not be started",
                "until": None}
    if _number(status) and (status == 429 or status >= 500):
        return {"kind": "service", "until": None,
                "detail": "the service returned HTTP %d" % status}
    retries = done.get("apiRetries")
    if not result and _number(retries) and math.isfinite(retries) and retries >= 1:
        # The CLI was still retrying the API when the run ended (no network, say;
        # the reader counts only retries since the last answer):
        # read before the probe's "no result" below, so an outage stays service.
        return {"kind": "service", "until": None,
                "detail": _retry_detail(int(retries), done.get("apiRetryStatus"))}
    if is_probe and (done.get("error") or done.get("timedOut") or not result):
        return {"kind": "login", "until": None,
                "detail": "the probe failed: " + str(done.get("error") or "it timed out")}
    return None


def probe_wait_minutes(tries: int) -> int:
    """Minutes to wait before the next probe: 10, 20, 40, 80, 160, 320, then 360."""
    tries = max(1, tries)
    return PROBE_WAITS[tries - 1] if tries <= len(PROBE_WAITS) else PROBE_WAIT_MAX


def hold_after(previous, found: dict, now: datetime) -> dict:
    """The hold record after a failure of kind found["kind"]."""
    now = now.astimezone(timezone.utc)
    kind = found["kind"]
    before_kind = previous.get("kind") if isinstance(previous, dict) else None
    # The same kind again, or a change among login, start and service (an outage
    # whose probes alternate between 529 and a time-out, say), keeps the schedule
    # lengthening. A change to or from limit or an operator hold starts afresh.
    same = before_kind == kind or (before_kind in ONE_SCHEDULE and kind in ONE_SCHEDULE)
    before = previous.get("tries") if same else None
    tries = (int(before) if _number(before) and math.isfinite(before) else 0) + 1
    since = previous["since"] if same and previous.get("since") else store.iso(now)
    until = found.get("until")
    next_probe = None
    if kind not in OPERATOR_HOLDS:
        until_at = store.parse_iso(until) if until else None
        if kind == "limit" and until_at and until_at > now:
            probe_at = until_at
        elif kind == "limit" and not until_at:
            probe_at = now + timedelta(minutes=LIMIT_WAIT_MINUTES)
        else:
            probe_at = now + timedelta(minutes=probe_wait_minutes(tries))
            if until_at and until_at > probe_at:
                probe_at = until_at
        next_probe = store.iso(probe_at)
    return {"kind": kind, "since": since, "detail": found.get("detail"), "until": until,
            "nextProbeAt": next_probe, "tries": tries}


# ------------------------------------------------------------- the checks ----

def threshold(gov_cfg: dict, window: str) -> int:
    reserve = gov_cfg["reserve"]
    return reserve["fiveHour"] if window.startswith("five_hour") else reserve["weekly"]


def _read_at(window):
    """When a window was read, or None when that is missing or unreadable (a
    reading of unknown age is stale)."""
    try:
        return store.parse_iso(window["at"])
    except (KeyError, TypeError, ValueError):
        return None


def fresh(meter: dict, names: list, now: datetime, max_age_minutes: int) -> bool:
    """True when names is not empty and every named window was read recently."""
    if not names:
        return False
    limit = timedelta(minutes=max_age_minutes)
    windows = _dict(meter.get("windows"))
    for name in names:
        at = _read_at(windows.get(name))
        if at is None or now - at > limit:
            return False
    return True


def reserve_problem(meter: dict, gov_cfg: dict, model: str, now: datetime, spent_since=None):
    """Why the account reserve forbids a run of this model, or None. A stale
    reading is still used; freshness is the caller's business. A reading of
    unknown age is used as it stands: no spend is added to it, since there is
    no time to count the spend from."""
    windows = _dict(meter.get("windows"))
    for name in governing(meter, model):
        window = windows.get(name)
        if not isinstance(window, dict):
            continue
        resets = window.get("resetsAt")
        try:
            if resets is not None and store.parse_iso(resets) <= now:
                continue            # it has reset: the reading says nothing
        except (TypeError, ValueError):
            pass
        if window.get("status") == "rejected":
            return "%s is at its limit until %s" % (name, resets)
        if not _number(window.get("utilization")):
            continue
        percent = window["utilization"] * 100
        if spent_since is not None and _read_at(window) is not None:
            usd_per_point = rate(meter, gov_cfg, name)["usdPerPoint"]
            if usd_per_point:
                percent += spent_since(name, window["at"]) / usd_per_point
        limit = threshold(gov_cfg, name)
        if percent >= limit:
            return ("%s is at %d%% of the account's allowance (the reserve starts at %d%%)"
                    % (name, round(percent), limit))
    return None


def share_state(meter: dict, gov_cfg: dict, ledger_now: dict, model: str, cap_usd: float) -> dict:
    """The project's share of the account for a model's family, this week."""
    fam = family(model)
    share = gov_cfg["share"]
    percent = share["models"].get(fam, share["default"])
    window = next((n for n in governing(meter, model) if not n.startswith("five_hour")), None)
    found = rate(meter, gov_cfg, window) if window else None
    used = ledger_now.get(fam, {}).get("costUsd", 0.0)
    per_point = found["usdPerPoint"] if found else None
    allowed = percent * per_point if per_point is not None else None
    return {"family": fam, "mode": share["mode"], "sharePercent": percent,
            "window": window, "rate": found, "usedUsd": used, "allowedUsd": allowed,
            "over": allowed is not None and used + cap_usd > allowed}


# ------------------------------------------------------------- the budget ----

def _age_minutes(window: dict, now: datetime):
    at = _read_at(window)
    return max(0, int((now - at).total_seconds() // 60)) if at is not None else None


def budget(backlog_path, gov_cfg: dict, meter: dict, now: datetime) -> dict:
    """The figures the status shows: each window on file against its threshold,
    and this week's spend by family against the project's share. Reads only."""
    now = now.astimezone(timezone.utc)
    on_file = {n: w for n, w in _dict(meter.get("windows")).items() if isinstance(w, dict)}
    start, end = week(meter, [n for n in on_file if not n.startswith("five_hour")], now)
    spent = ledger(backlog_path, start, end)
    windows = []
    for name in sorted(on_file):
        window = on_file[name]
        windows.append({
            "name": name, "percent": round(window["utilization"] * 100),
            "resetsAt": window.get("resetsAt"), "at": window.get("at"),
            "ageMinutes": _age_minutes(window, now),
            "threshold": threshold(gov_cfg, name), "status": window.get("status")})
    models = []
    for name in sorted(spent):
        row = spent[name]
        # the window and rate the share check uses, so the two cannot disagree
        shared = share_state(meter, gov_cfg, spent, name, 0.0)
        per_point = shared["rate"]["usdPerPoint"] if shared["rate"] else None
        models.append({
            "family": name, "costUsd": row["costUsd"], "estimatedUsd": row["estimatedUsd"],
            "runs": row["runs"], "sharePercent": shared["sharePercent"],
            "window": shared["window"],
            "usedPercent": round(row["costUsd"] / per_point, 1) if per_point else None,
            "rate": shared["rate"]})
    overage = meter.get("overage")
    return {"windows": windows, "models": models,
            "overage": overage if isinstance(overage, dict) else None,
            "shareMode": gov_cfg["share"]["mode"],
            "week": {"start": store.iso(start), "end": store.iso(end)},
            "meterMaxAgeMinutes": gov_cfg["meterMaxAgeMinutes"]}
