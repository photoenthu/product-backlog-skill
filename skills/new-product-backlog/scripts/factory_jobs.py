# skills/new-product-backlog/scripts/factory_jobs.py
"""Jobs: model runs that belong to no item (the daily prioritisation). Pure
stdlib. The tick (factory.py) chooses, admits and runs a job exactly as it
does an item run; this module keeps the day's record of each job and
applies a job's result.

A job is a dict:

  "due":      (cfg, data, state, now, backlog_path) -> None | str
              None when a run is due now, else a short reason it is not
              ("no outcome goals", "nothing changed"). Asked on every tick
              until the job has succeeded or given up today.
  "spec":     (cfg, result_path) -> dict
              The run to start, as a stage handler's spec.
  "input":    optional. (cfg, data, backlog_path) -> dict, asked after
              admission and written by the engine as input.json beside
              result_path. A raise or a value plain JSON cannot carry is a
              failed attempt of the job, with no run. On a retry the engine
              adds previousProblem, today's last failure of the job.
  "result":   optional, as for a stage handler: "structured" takes the
              run's structured_output (the spec sets jsonSchema), its code
              fences made one backtick; "verbatim" as there.
  "validate": (result, data) -> list[str]
  "finish":   (backlog_path, cfg, result, now, run_id) -> dict
              Applies an accepted result. Called inside core.write_lock,
              which the engine holds: finish loads and saves the backlog
              itself (core.load, core.save) and must not take the lock
              again (it is not re-entrant). Returns {"events": [[type,
              fields]], "commit": line or None, "state": {...}}; the engine
              writes the events, commits the line and merges the state keys
              named in JOB_STATE_KEYS into the tick's state.
              finish must be safe to apply twice: a tick that dies after
              finish saved the backlog and before the state save runs the
              job again.
  "context":  optional, True: "input" takes one more argument, the context an
              item handler gets (factory._context), for a job that needs the
              tick's time.
  "shortcut": optional. (cfg, data, state, now, backlog_path) -> None | dict
              Asked once `due` said a run is due, before the run is chosen and
              whatever the hold, the blackout windows or the budget say: it
              starts no run. None means the run is needed. Otherwise it is
              what `finish` returns, applied the same way (settle_in_code),
              and the job has succeeded for now with no run. The engine holds
              no lock here: a shortcut that writes takes core.write_lock
              itself, once. One that raises is a failed attempt of the job.
  "gaveUp":   optional. (backlog_path, cfg, now) -> None
              Called when the job has used up its tries for the day, wherever
              job-gave-up comes from: a run, a shortcut, a due, a spec or an
              input that failed, or a run whose tick died. It is for a job
              that must remember it for longer than the day. Called before the
              tick's state is saved, with no lock held: one that writes takes
              core.write_lock itself, once. It must be safe to call twice,
              because a tick can die before that save. What it raises is said
              at the end of the job-gave-up event's error and changes nothing
              else.
  "apart":    optional, True: a job the day's work never waits for.
              - day_settled leaves it out, so the selection never waits.
              - It is asked after the ordinary jobs and the selection, before
                the items.
              - When a hold, a blackout window or the budget refuses its run,
                the tick goes on without it (factory._admit) and an item may
                still run.
              - `due` is asked on every tick until the job has given up today,
                also after it succeeded, and a reason not to run is recorded
                nowhere: `due` must be cheap, and the job tells the operator
                itself. Once the job's work is recorded, `due` must give a
                reason: a job apart goes ahead of the items, so one that
                stayed due would take every tick's run from them.

A job belongs to no item, so nothing is ever parked. Its failures are
counted for the day in state["daily"]:

  {"day": "YYYY-MM-DD", "selected": bool,
   "<job>": {"outcome": None | "ok" | "skipped" | "gave-up",
             "attempts": int, "error": str | None}}

`error` is the last failure, or for `skipped` the reason. A job therefore
may not be named "day" or "selected". The record is
replaced when the UTC day changes; the tick does that before it asks any
job whether it is due, so day_settled() reads today's record.
"""
from __future__ import annotations

import copy
import json

import core
import factory_events as events
import factory_git as fgit
import factory_stages
import factory_store as store

JOB_STATE_KEYS = ("prioritizeHash",)     # state keys a job's finish may set
SETTLED = ("ok", "skipped", "gave-up")   # today's work for the job is over
# A run ended from outside changes nothing: factory.ENDED_OUTCOMES, which this
# module cannot import at load (a test keeps the two equal).
ENDED_OUTCOMES = ("stopped", "interrupted")
MAX_ERROR = 500                          # as factory.MAX_ROW_TEXT
RESERVED_FIELDS = ("ts", "type", "now", "type_")   # events.append owns these


class BadFinish(Exception):
    """What a job's finish returned cannot be applied."""


def today(state: dict, now) -> dict:
    """state["daily"] for the UTC day of `now`, made afresh on a new day."""
    day = store.iso(now)[:10]
    daily = state.get("daily")
    if not (isinstance(daily, dict) and daily.get("day") == day):
        daily = {"day": day, "selected": False}
        state["daily"] = daily
    return daily


def entry(state: dict, name: str, now) -> dict:
    """Today's record of job `name`. One that a hand damaged starts again."""
    daily = today(state, now)
    record = daily.get(name)
    attempts = record.get("attempts") if isinstance(record, dict) else None
    if not (isinstance(record, dict) and record.get("outcome") in (None,) + SETTLED
            and isinstance(attempts, int) and not isinstance(attempts, bool) and attempts >= 0):
        record = {"outcome": None, "attempts": 0, "error": None}
        daily[name] = record
    return record


def is_apart(job: dict) -> bool:
    """Whether the day's work never waits for `job` (its "apart" is True)."""
    return isinstance(job, dict) and job.get("apart") is True


def open_today(state: dict, name: str, now, apart: bool = False) -> bool:
    """Whether `due` is asked: the job has not succeeded or given up today.
    A skipped job is asked again, so goals written later in the day count.
    A job apart is asked again after it succeeded, too."""
    outcome = entry(state, name, now)["outcome"]
    return outcome != "gave-up" if apart else outcome in (None, "skipped")


def skipped(path, state: dict, name: str, reason: str, now) -> None:
    """Record that `name` is not due today, and why. The event
    `<name>-skipped` is written when the reason changes, not per tick."""
    record = entry(state, name, now)
    if not (record["outcome"] == "skipped" and record["error"] == reason):
        events.append(path, f"{name}-skipped", now=now, reason=reason)
    record.update(outcome="skipped", error=reason)


def failed(cfg: dict, state: dict, name: str, error: str, now):
    """Count one failed attempt of `name` today. At cfg["maxAttempts"] it
    gives up until tomorrow: returns the job-gave-up event to write, else
    None."""
    record = entry(state, name, now)
    record["attempts"] += 1
    record["error"] = _cap(error)
    if record["attempts"] >= cfg["maxAttempts"]:
        record["outcome"] = "gave-up"
        return ("job-gave-up", {"job": name, "attempts": record["attempts"],
                                "error": record["error"]})
    record["outcome"] = None
    return None


def give_up(path, cfg: dict, job, event, now):
    """`event`, what `failed` returned, after `job` was told that it gave up
    (its "gaveUp"): the event with what that raised added to its error. None
    stays None, and a job without the key is told nothing. The caller holds
    no lock."""
    if event is None or not (isinstance(job, dict) and "gaveUp" in job):
        return event
    try:                            # a copy: a job is foreign code
        job["gaveUp"](path, copy.deepcopy(cfg), now)
    except Exception as e:
        type_, fields = event
        raised = _cap(f"{type(e).__name__}: {e}")
        return type_, dict(fields, error=f"{fields['error']}; gaveUp raised: {raised}")
    return event


def day_settled(cfg: dict, state: dict, jobs: dict | None = None) -> bool:
    """True when every job that is not off has an outcome today: it
    succeeded, was not needed, or gave up. True when no job is on. A job
    apart is left out: nothing waits for it."""
    jobs = factory_stages.JOBS if jobs is None else jobs
    daily = state.get("daily") if isinstance(state.get("daily"), dict) else {}
    for name, job in factory_stages.switched_on(cfg, jobs).items():
        if is_apart(job):
            continue
        record = daily.get(name)
        if not (isinstance(record, dict) and record.get("outcome") in SETTLED):
            return False
    return True


def settle(path, cfg: dict, state: dict, work: dict, outcome, error, result, now):
    """What a finished job run means for the day. ok: finish applies the
    result, and the job is done for today. Anything else an item run would
    count as an attempt (a finish that raises or returns something unusable
    included): one failed attempt of the job. A stopped run, and an
    interrupted one (ENDED_OUTCOMES), changes nothing.
    The caller has already handled a hold.

    Returns (outcome, error, note): note is (events, commit line) to write
    once the state is saved, or None. Mutates `state`; the caller saves it."""
    if outcome in ENDED_OUTCOMES:
        return outcome, error, None
    name = work["stage"]
    if outcome == "ok":
        try:
            found, line, updates = finish(path, cfg, work["handler"], result, now, work["runId"])
        except BadFinish as e:
            outcome, error = "invalid-result", str(e)
        except Exception as e:      # a job is foreign code: its failure is the job's
            outcome, error = "invalid-result", f"finish raised: {type(e).__name__}: {e}"
        else:
            record = entry(state, name, now)
            record.update(outcome="ok", error=None)
            state.update(updates)
            return "ok", None, (found, line)
    gave_up = give_up(path, cfg, work["handler"],
                      failed(cfg, state, name, error or outcome, now), now)
    return outcome, error, ([gave_up] if gave_up else [], None)


def settle_in_code(path, cfg: dict, state: dict, name: str, job: dict, data: dict, now):
    """Ask the job's shortcut whether it can be settled with no run. (False,
    None) when it has none or declined: the run is needed. (True, note) when
    it was settled, or the shortcut failed (one failed attempt); `note` is
    (events, commit line), to write once the state is saved. Mutates
    `state`; the caller saves it."""
    if "shortcut" not in job:
        return False, None
    try:                            # copies: a job is foreign code
        answer = job["shortcut"](cfg, copy.deepcopy(data), copy.deepcopy(state), now, path)
        if answer is None:
            return False, None
        found, line, updates = read_finish(answer, "shortcut")
    except BadFinish as e:
        error = str(e)
    except Exception as e:
        error = f"shortcut raised: {type(e).__name__}: {e}"
    else:
        entry(state, name, now).update(outcome="ok", error=None)
        state.update(updates)
        return True, (found, line)
    gave_up = give_up(path, cfg, job, failed(cfg, state, name, error, now), now)
    return True, ([gave_up] if gave_up else [], None)


def finish(path, cfg: dict, job: dict, result, now, run_id):
    """Call the job's finish inside the backlog's write lock. Returns
    (events, commit line, state updates). Raises BadFinish when what it
    returned cannot be applied; anything finish raises goes through."""
    with core.write_lock(path):
        answer = job["finish"](path, cfg, result, now, run_id)
    return read_finish(answer)


def read_finish(answer, who: str = "finish"):
    """(events, commit line, state updates) from what finish, or a shortcut
    (`who`), returned. State keys outside JOB_STATE_KEYS are left out."""
    if not isinstance(answer, dict):
        raise BadFinish(f"{who} must return an object")
    unknown = sorted(str(k) for k in answer if k not in ("events", "commit", "state"))
    if unknown:
        raise BadFinish(f"{who} returned unknown key(s): " + ", ".join(unknown))
    found = answer.get("events", [])
    if not isinstance(found, list):
        raise BadFinish(f"{who}'s events must be a list")
    found = [event_pair(value, who) for value in found]
    line = answer.get("commit")
    if line is not None and not (isinstance(line, str) and line.strip()):
        raise BadFinish(f"{who}'s commit must be a line of text or None")
    updates = answer.get("state", {})
    if not isinstance(updates, dict):
        raise BadFinish(f"{who}'s state must be an object")
    updates = {k: v for k, v in updates.items() if k in JOB_STATE_KEYS}
    return found, line, plain(updates, who)


# Event types the engine writes itself, and the ledger or recovery reads.
ENGINE_EVENTS = ("run-started", "run-finished", "run-abandoned", "attempt-dropped",
                 "state-reset", "hold-set", "hold-cleared", "commit-failed")


def event_pair(value, who: str):
    """(type, fields) from [type, fields], checked so that writing it cannot
    fail: a non-empty type that is not one of ENGINE_EVENTS, fields that are
    plain JSON and do not name a key the event log owns. Raises BadFinish
    naming `who`."""
    if not (isinstance(value, (list, tuple)) and len(value) == 2
            and isinstance(value[0], str) and value[0].strip() and isinstance(value[1], dict)):
        raise BadFinish(f"{who}'s event must be [type, fields]")
    if value[0] in ENGINE_EVENTS:
        raise BadFinish(f"{who}'s event may not be {value[0]}, which the engine writes")
    fields = plain(value[1], who)
    taken = [k for k in fields if k in RESERVED_FIELDS]
    if taken:
        raise BadFinish(f"{who}'s event may not set " + ", ".join(taken))
    return value[0], fields


def plain(value, who: str):
    """A detached copy of `value` if it is plain JSON, else BadFinish."""
    try:
        return json.loads(json.dumps(value, allow_nan=False))
    except (TypeError, ValueError, RecursionError):
        raise BadFinish(f"{who} returned data that is not plain JSON") from None


def _cap(text: str) -> str:
    """A job's error as it is stored: every real absolute path cut to its
    last segment (factory_git.cut_paths: a run's working folder, the tmp
    root, a home folder are nobody's business in state.json or on a
    screen), then cut to MAX_ERROR."""
    text = fgit.cut_paths(str(text))
    return text if len(text) <= MAX_ERROR else text[:MAX_ERROR] + "..."
