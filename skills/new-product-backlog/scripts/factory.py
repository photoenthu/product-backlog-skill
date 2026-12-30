# skills/new-product-backlog/scripts/factory.py
"""The backlog factory's launcher. Pure stdlib. No model is called from here
except through the `runner` it is handed, so every decision below is plain
code that a test can drive with a fake.

`tick()` is one pass, started by launchd every few minutes:
  1. take the project's tick lock, or leave if another tick holds it; with
     notify.telegram on, read Telegram once (factory_telegram.read_once:
     answers and /stop; a run's heartbeat reads again at most once a minute)
  2. close a run that a dead tick left behind; do the day's upkeep
  3. refuse if the factory is switched off or stopped; then, in code, move
     shipped items to done and let discarded ones leave (factory_intake.py);
     settle decisions past their deadline (mode on) and move items ready
     to leave decide to build, or to a drawing first (factory_decisions.py);
     open, watch and merge pull requests and bring local main up to date
     (factory_merge.py, in every build mode); forget a commit failure once nothing owned is
     left to commit
  4. find work: the login probe when it is due (daily, on a hold's schedule,
     to read a stale meter before an item runs, or to judge an item run that
     failed without saying why), else a job that is due today (a run that
     belongs to no item, factory_jobs.py), else the next item whose stage has
     a handler and is not switched off, the furthest along first. A job
     "apart" (factory_jobs.py) is asked after the day's selection and before
     the items, and the day never waits for it. Before
     the items, once a UTC day and once the day's jobs are settled, the
     daily selection takes open items into the factory at groom
     (factory_intake.py). An item a handler's
     shortcut can settle in code is settled on the way, with no run.
     The probe for a hold an item run raised, or for that unexplained failure,
     runs on the item run's model, until that model answers; otherwise on
     the configured probe model
  5. refuse while the factory is on hold, except for the probe that can end
     the hold (with the probe switched off, an item run stands in for it
     once the probe would have been due). A stage done by code (a handler
     with `run`, factory_exec.py) uses no model: no hold, no budget and no
     meter reading apply to it
  6. refuse if a blackout window is open, or would open during the run
  7. for an item or a job: refuse if the account's reserve is reached, or
     the project's share of it is spent (factory_governor.py)
  8. take this machine's run slot, or leave: another project's factory is
     running, or has waited longer (factory_machine.py)
  9. ask an item handler's prepare (a NotNow refuses the tick, never an
     attempt), write the run's input file, start the run, wait for it (a
     heartbeat ends a run while the factory is stopped, and one past its
     time limit by the wall clock or inside a blackout window, which is
     `interrupted`: never an attempt, as is a run SIGTERM ended), judge its
     result, tell the governor what it saw (the meter, a hold), write what
     changed. An item run that failed
     with no result object and no other explanation is not counted yet: it
     waits in state["suspect"] for the probe's verdict
 10. a tick that did not run the probe, and was not switched off, stopped, in
     a blackout window or under an operator hold, counts a suspect that has
     waited SUSPECT_MAX_HOURS
 11. with notify.telegram on, a bot set up, and the factory switched on and
     not stopped: say on Telegram what should have been said (decisions,
     alerts, the daily digest; factory_notify.py), still under the tick
     lock, before the state is saved. A tick whose steps raised sends nothing

Most ticks find nothing to do and use no tokens.
"""
from __future__ import annotations

import contextlib
import copy
import json
import math
import os
import re
import shutil
import signal
import subprocess
import shlex
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import compat
import core
import factory_asks as asks
import factory_decisions as decisions
import factory_deploy
import factory_events as events
import factory_exec
import factory_git
import factory_intake as intake
import factory_merge
import factory_noticed
import factory_risk
import factory_steps
import factory_governor as governor
import factory_machine as machine
import factory_notify as notify
import factory_jobs
import factory_note
import factory_runner
import factory_settle
import factory_stages
import factory_store as store
import factory_windows as windows
import factory_wireframe
import factory_workspace

PROBE_PROMPT = "Reply with exactly: OK"
RUN_DIR_DAYS = 7                # a run's result folder is kept this long
LAUNCHD_LOG_MAX = 1_000_000     # bytes; past this the job's log is trimmed
LAUNCHD_LOG_KEEP = 200_000      # bytes kept after a trim
KILL_GRACE_SECONDS = 5          # SIGTERM to SIGKILL, when ending an orphaned run
WALL_GRACE_SECONDS = 120        # past its limit by the wall clock this long, a run is interrupted
ENDED_OUTCOMES = ("stopped", "interrupted")     # a run ended from outside: it teaches nothing
TERMINATED_REASON = "the launcher was told to end"
RESUME_LOCK_TRIES = 20          # resume() asks for the tick lock this many times...
RESUME_LOCK_PAUSE = 0.1         # ...this many seconds apart
SKIP_STAGES = ("decide", "done", "parked")   # never run: waiting on the operator, or finished
HELD_LIMIT = 3            # an item's (or a job's) own runs raise the same probe hold this
                          # often, a probe on its model passing in between: its failure
JOB_KEY = "job:"          # heldItems key of a job's count: "job:<name>", never an item id
SUSPECT_MAX_HOURS = 24    # a failure the probe has not judged by then is counted anyway
RESERVE_REPROBE_MINUTES = 240   # while refused by the reserve, the meter is re-read this seldom
BUDGET_CHECKS = ("reserve", "share")

HANDLER_KEYS = core.FACTORY_RECORD_KEYS     # factory keys a handler's next may set
HANDLER_EDITS = ("name", "description", "dependencies", "notes", "status", "artifacts",
                 "your_steps")
STAGE_KEYS = ("lastError", "parkedFrom", "parkedReason", "review")   # cleared on leaving a stage
MAX_RESULT_BYTES = 256 * 1024   # a stage result, as a file or as compact JSON
CODE_LIMIT_MIN = 30             # seconds: the shortest time limit a stage done by code may ask
CODE_LIMIT_MAX = 14_400         # and the longest (4 hours)

STAGES: dict = factory_stages.STAGES    # the production registry lives there
"""Stage name -> handler, registered in factory_stages.py. A stage whose
mode in cfg["stages"] is off has no handler for the tick, so its items wait.
A handler is a dict of three callables and some optional keys:

  "spec":     (item: dict, cfg: dict, result_path: Path[, ctx]) -> dict
              Asked once per run, when its work is chosen (ctx: see
              "context"). The run to start: prompt, model, maxTurns,
              maxBudgetUsd, timeoutSeconds and tools (a string; "" means
              no tools), plus optional cwd, settings, permissionMode (one of
              factory_runner.PERMISSION_MODES), extraEnv (the commit
              author, factory_runner.EXTRA_ENV), jsonSchema (see
              factory_runner), settingsJson (an object, written to the run
              folder as settings.json and passed as settings; not with
              settings), agentsJson (an object, written to the run folder
              as agents.json and passed as agentsFile; not with agentsFile)
              and inputCopy (an absolute path inside cwd where a
              copy of input.json is written; outside it, or not writable, is
              a failed attempt with no run).
              A stage done by code gives "run" and "limit" in its place
              (below); a handler with both spec and run, or with neither,
              is a failed attempt of its item.
  "run":      (item, cfg, ctx) -> dict, for a stage done by code. Started
              where a model run would be, after the same checks less the
              hold and the budget (it uses no model), with the same run
              record (model and capUsd null), events (no model, no cost)
              and stop switch. ctx is the context below plus "runDir" (a
              Path, made), "mark" (the run's session id, which
              factory_exec.run puts on each command's command line),
              "on_start" (call it with each command's pid), "on_heartbeat"
              and "deadline" (a time.monotonic value). What it returns is
              the stage result, judged by validate. factory_exec.TimedOut
              is a timeout, anything else it raises a failed attempt.
              A SIGTERM raises Terminated at once, wherever run is (the
              span is _running); one run catches is raised again at its
              next command start or heartbeat, and when it returns. A stop,
              a blackout window and the wall-clock limit are seen only at a
              command's start, on its heartbeat and when run returns: long
              Python work between commands is not interrupted by them, so
              run must reach a command, or return, within a heartbeat
              interval.
  "limit":    (item, cfg[, ctx]) -> seconds, with "run": the stage's time
              limit, a whole number from CODE_LIMIT_MIN to CODE_LIMIT_MAX.
              One that raises or is out of range is a failed attempt.
  "result":   optional. "structured": the result is the run's
              structured_output (the spec sets jsonSchema). Absent: the
              prompt must tell the skill to write its result as JSON to
              result_path. Either way at most MAX_RESULT_BYTES. In a
              structured result every run of three or more backticks is one
              backtick before validate and next see it
              (factory_stages.without_fences).
  "verbatim": optional, with "structured": the keys whose value, at any
              depth, is left as the run gave it (a page, a description).
  "validate": (result: dict, item: dict) -> list[str]
              Problems with that result, for the row as it was loaded for
              the run. Empty means it is acceptable.
  "next":     (item: dict, result: dict) -> str | dict
              The stage the item moves to, or {"stage": name, "factory":
              {...}, "edits": {...}, "event": [type, fields], "events":
              [[type, fields], ...]}, with "park": reason in place of
              "stage" to park the item from its stage, as its last failed
              attempt would (no attempt is counted). "factory" sets keys
              in HANDLER_KEYS on the row's factory object (None removes
              one), "edits" changes the item fields in HANDLER_EDITS. Both
              are written with the stage change, in one save. "event" is one
              more event and "events" up to MAX_HANDLER_EVENTS more, written
              after the save in that order, each with the item's id added.
              Anything else is a failed attempt, and then no event is
              written.
  "input":    optional. (item, cfg, data) -> dict, asked after admission
              and written as input.json beside result_path before the run
              starts; a refused tick never asks it. A raise, or a value
              that is not an object plain JSON can carry, is a failed
              attempt with no run, and the tick ends there. A write that
              fails is a failed tick.
  "shortcut": optional. (item, cfg, data, now, backlog_path) -> None or
              what next returns. Asked before spec; an answer settles the
              item at once with no run, exactly as a run's next would, and
              the tick goes on to the next item. At most once per item per
              tick. A raise or a bad answer is a failed attempt. A shortcut
              starts no run, so it is asked before the hold, blackout and
              budget checks (it settles items under a hold or in a blackout
              window), but never while the factory is switched off or
              stopped.
  "gaveUp":   optional. (item, now) -> None or what next returns, with a
              stage. (A job's gaveUp is another thing: factory_jobs.)
              Asked when the item's last failed
              attempt would park it: the item then goes to that stage with
              those records, the failure is logged as any other, and
              nothing is parked. None, a raise or a bad answer ("parked"
              is one) parks it as ever.
  "prepare":  optional, for a stage only (never a job or the probe).
              (item, cfg, ctx) -> None, asked once per run after every
              admission check, inside the machine's run slot, before input
              and before the run folder exists. ctx is the context below
              plus "runDir" (a Path, not made yet), "spec" (a copy of the
              spec: changing it changes nothing) and "check" (no argument;
              raises NotNow("stopped", ...) while the stop switch is set and
              NotNow("blackout", ...) while a blackout window is open, read
              from the clock each time; and Terminated once a SIGTERM was
              noted, which prepare must let pass: never catch BaseException
              there). Pass check as the heartbeat of a command prepare runs
              (factory_exec.run): it then ends the command at once. Raising
              NotNow(check, detail) is no attempt and leaves no run folder
              and no run record. With check "stopped" or "blackout" (what
              check raises) it refuses the tick. With any other check it
              sets the stage aside for the rest of the tick
              (state["notNow"], a stage-not-now event when the check or the
              detail changes) and the tick chooses again without that stage;
              when nothing else is due, the tick is refused with the first
              such check, as a refused tick always was. Anything else it raises
              (a NotNow without a name or a detail included) is a failed
              attempt and the tick ends there. The spec's cwd need not exist
              before prepare; one that does not exist after it is a failed
              attempt. A prepare may write in runDir (a set-up command's
              log); one that raises removes what it made first, and the
              refusal the engine may make after it (a blackout window the
              run would now reach) removes the folder.
  "context":  optional. True: spec (or limit), input, validate and next
              each get one more, last argument, ctx = {"cfg", "data",
              "backlog_path", "root", "now", "run"}; validate's also has
              "denials", the run's denied tool calls
              (factory_runner.denials), and what the runner saw of
              sub-agents as "stream" (_stream_facts). A spec or limit that
              does not take it raises, a failed attempt like any other.
              "data" is a deep copy of the backlog as the engine holds it
              then (as the run was chosen, for spec, input and validate; as
              loaded for the write, for next), "root" is the project root
              and "run" the run id (for spec and input, of the run about to
              start). "now" is when the work was chosen for spec and limit,
              and the run's start for input (taken again after a prepare).
              next runs inside core.write_lock: it must not take the lock,
              run git or do slow work.
"""
JOBS: dict = factory_stages.JOBS       # see factory_jobs for a job's shape
JOB_STATE_KEYS = factory_jobs.JOB_STATE_KEYS
stage_spec = factory_stages.stage_spec
day_settled = factory_jobs.day_settled


class NotNow(Exception):
    """Raised by a handler's prepare: not now, with `check` (a short name)
    and `detail` (one line) as the reason. A check in TICK_WIDE_NOT_NOW
    refuses the tick, through _refuse; any other sets the stage aside for
    the tick (see _admit). Never the item's failure and never an attempt."""

    def __init__(self, check, detail):
        super().__init__(check, detail)
        self.check, self.detail = check, detail

    def __str__(self):
        return f"{self.check}: {self.detail}"


TICK_WIDE_NOT_NOW = ("stopped", "blackout")    # what prepare's check raises: ends the tick
NOT_NOW_STALE_TICKS = 3   # a stage's not-now record unconfirmed this many tick intervals is stale


class _SetAside(Exception):
    """Raised by _begin when a prepare said not now for its stage only.
    Caught in _admit, never outside it."""

    def __init__(self, refusal):
        super().__init__(str(refusal))
        self.refusal = refusal


class Terminated(BaseException):
    """SIGTERM reached a tick that called install_sigterm (backlog.py's
    `factory tick`, as launchd runs it). A BaseException, so no `except
    Exception` swallows it. Raised in a run, the runner (or factory_exec)
    ends the run's process group on it, and _run records the run as
    interrupted before it goes on up; noted elsewhere, the tick raises it
    at its next safe point (_safe_point)."""


ENDED_TICK = "ended"        # lastOutcome of a tick SIGTERM ended: no failure

# What install_sigterm set up: its two handlers, whether a SIGTERM was noted
# outside a run, and whether a run is going (_running).
_sigterm = {"handlers": (), "noted": False, "running": False}


def install_sigterm():
    """Handle SIGTERM in the main thread, once. While a run is going (the
    runner's call, a code stage's run: _running) it raises Terminated there.
    At any other time (a git commit, a Telegram send, the row's write) it
    only notes it, and the tick raises Terminated itself at its next safe
    point, so no step outside a run's work is cut off half done. Inside the
    span the heartbeat's Telegram read and state save can still be cut off
    (both write atomically). A prepare's `check` raises a noted one too. A
    second SIGTERM, while the run is being recorded, is ignored (the handler
    stays a Python function, so a child started later gets the default
    again). It is noted on the running path too: a code stage's handler that
    catches the raise around one command meets it again at its next command
    start or heartbeat. Returns the previous handler. Only the command line calls this:
    a tick called from a test keeps the default."""
    def ignore(signum, frame):
        pass

    def terminated(signum, frame):
        signal.signal(signal.SIGTERM, ignore)
        _sigterm["noted"] = True        # a code stage that swallows the raise sees it again
        if _sigterm["running"]:
            raise Terminated()

    _sigterm.update(handlers=(terminated, ignore), noted=False, running=False)
    return signal.signal(signal.SIGTERM, terminated)


def _safe_point() -> None:
    """Raise Terminated if a SIGTERM was noted outside a run, while this
    module's handler is still the one installed. Called before work is
    chosen, before prepare, before a run starts, and once _tick returned."""
    if _sigterm["noted"] and signal.getsignal(signal.SIGTERM) in _sigterm["handlers"]:
        raise Terminated()


@contextlib.contextmanager
def _running():
    """The span in which SIGTERM raises Terminated at once: a run's work.
    One noted just before it starts ends it before anything runs."""
    _sigterm["running"] = True
    try:
        _safe_point()
        yield
    finally:
        _sigterm["running"] = False


def probe_spec(backlog_path, cfg: dict, model: str | None = None) -> dict:
    """The login probe: the cheapest possible run, with no tools, no skills and
    one turn, on the probe's own budget cap and timeout. `model` replaces the
    configured probe model (the probe of a hold or a failure on that model);
    nothing else changes."""
    probe = cfg["probe"]
    return {"prompt": PROBE_PROMPT, "model": model or probe["model"], "maxTurns": 1,
            "maxBudgetUsd": probe["maxBudgetUsd"], "timeoutSeconds": probe["timeoutSeconds"],
            "cwd": str(store.ensure_dir(backlog_path)), "tools": "", "noSkills": True}


def probe_verdict(done: dict) -> tuple:
    """(True, None) when the probe brought back a result object without an
    error, else (False, why). The reply's text is not examined: a result
    proves the login works, whatever the model said."""
    if done.get("error"):
        return False, str(done["error"])
    if done.get("timedOut"):
        return False, "the probe timed out"
    result = done.get("result")
    if not (isinstance(result, dict) and result):
        return False, "the probe returned no result"
    return True, None


def probe_record(done: dict, at, error) -> dict:
    """state["probe"] after a probe: when, whether it passed, why not, how long
    the login lasts, and whether it brought a usage reading (`meter`; False
    means the account reserve is blind)."""
    result = done.get("result") if isinstance(done.get("result"), dict) else {}
    reading = governor.normalise(done.get("meter"))
    return {"at": store.iso(at), "ok": probe_verdict(done)[0], "error": error,
            "credentialExpiresAt": result.get("credential_expires_at"),
            "meter": bool(reading and reading["windows"])}


def absorb(path, cfg, state, done, model, now, is_probe, item=None, stage=None):
    """Everything a finished run teaches the governor: the meter reading goes
    to the machine's meter file, and a failure that is not the item's sets a
    hold, which records the item run that raised it (`item`, `stage`; None
    for a probe) and the model to probe it on (see _hold_origin). A `model`
    hold records the model and the stage that uses it instead: the run's own,
    or for a probe the stage of the hold or suspect it tests (_probed_for),
    none for the configured probe model. A passing
    probe ends a hold a probe can end, if it ran on the hold's model: no probe
    on another model ends a hold on a model, and nothing is charged for one.
    With the probe switched off, an item run stands in for the probe and ends
    the hold, or lengthens it when it brought nothing back or failed the same
    way again. A stand-in on another model also clears the count of the
    hold's item or job (heldItems): a model nobody tested must not feed it.

    Returns the hold this run set or kept, else None. When an item's own runs
    have raised the same probe hold HELD_LIMIT times in a row (a probe on the
    same model passing in between), no hold is set and the return is that
    finding with "bounded": True, for the caller to count as the item's failed
    attempt. A job's own runs (no item; `stage` is the job) are bounded the
    same way, counted under JOB_KEY + name. Only a run that started with no
    hold in force is counted: a stand-in for the probe tests the hold, and an
    outage must not cost the item an attempt. Mutates `state`; the caller
    saves it."""
    _take_reading(path, state, done, model, now)
    previous = state.get("hold")
    for_item, for_stage = (item, stage) if not is_probe else _probed_for(cfg, state, model)
    found = governor.classify(done, is_probe, model=model, stage=for_stage)
    if found:
        if (isinstance(previous, dict) and previous.get("kind") in governor.OPERATOR_HOLDS
                and found["kind"] not in governor.OPERATOR_HOLDS):
            return previous         # only the operator ends it: a probe's hold must not replace it
        counted = None if is_probe else _held_key(item, stage)
        if (counted is not None and previous is None
                and found["kind"] not in governor.OPERATOR_HOLDS
                and _held_again(state, counted, found["kind"]) >= HELD_LIMIT):
            return dict(found, bounded=True)
        if found["kind"] == "model":
            # The hold says what to fix: this model, and the stage that uses
            # it (none: the configured probe's own model).
            origin_item, origin_stage, held_model = for_item, for_stage, model
        else:
            origin_item, origin_stage, held_model = _hold_origin(cfg, previous, found, model,
                                                                is_probe, item, stage)
        state["hold"] = governor.hold_after(previous, found, now)
        state["hold"].update(item=origin_item, stage=origin_stage, model=held_model)
        if not isinstance(previous, dict) or previous.get("kind") != found["kind"]:
            _quiet_event(path, "hold-set", now, kind=found["kind"],
                         detail=state["hold"]["detail"], until=state["hold"]["until"])
        return state["hold"]
    if not (isinstance(previous, dict) and previous.get("kind") in governor.PROBE_HOLDS):
        return None
    held_model = _known_model(previous.get("model"))
    if is_probe and probe_verdict(done)[0]:
        if held_model in (None, model):
            state["hold"] = None
            _quiet_event(path, "hold-cleared", now, kind=previous["kind"], by="probe")
        # Another model answered (the doctor's probe): the hold's own model is
        # still untested, so the hold stays for its probe, or `factory resume`.
    elif not is_probe and isinstance(done.get("result"), dict) and done["result"]:
        # Only with the probe switched off does an item run pass a probe hold
        # (_passes_hold). It started, reached the service and was not turned
        # away, which is what the probe would have shown.
        state["hold"] = None
        if held_model is not None and held_model != model:
            # It answered on another model: the hold's model is still untested,
            # so the runs that raised the hold on it must not count toward
            # HELD_LIMIT (an outage on that model would park its items).
            _forget_held(state, _held_key(previous.get("item"), previous.get("stage")))
        _quiet_event(path, "hold-cleared", now, kind=previous["kind"], by="run")
    elif not is_probe:
        # The stand-in brought nothing back: as a failed probe would, it
        # lengthens the hold. The run itself is settled by the caller.
        again = {"kind": previous["kind"], "detail": previous.get("detail"),
                 "until": previous.get("until")}
        state["hold"] = governor.hold_after(previous, again, now)
        state["hold"].update(item=previous.get("item"), stage=previous.get("stage"),
                             model=previous.get("model"))
    return None


def _known_model(value):
    """`value` if it can name a run's model (a non-empty string naming a known
    family, as _bad_spec_key requires of a spec), else None. A hold's or a
    suspect's model is read from the state file, which a hand can edit."""
    if isinstance(value, str) and value.strip() and governor.family(value) in governor.FAMILIES:
        return value
    return None


def _probed_for(cfg, state, model):
    """(item, stage) a probe on `model` stands for: the hold's or the
    suspect's that it tests, when that is on this model. (None, None) for
    the configured probe model, which no stage uses."""
    if model == cfg["probe"]["model"]:
        return None, None
    for record in (state.get("hold"), state.get("suspect")):
        if (isinstance(record, dict) and record.get("model") == model
                and isinstance(record.get("stage"), str) and record["stage"] != "probe"):
            return record.get("item"), record["stage"]
    return None, None


def _hold_origin(cfg, previous, found, model, is_probe, item, stage):
    """(item, stage, model) for a new or lengthened hold: the run that raised
    it and the model it is probed on. A hold that has a model keeps all three,
    whatever the kind and whichever model the failing run was on (a failing
    probe on the configured model says nothing about the hold's model). So
    does a hold without one that fails the same way again. Otherwise this
    run's item and stage, and its model: an item run's, or a probe's when that
    is not the configured probe model (it was probing a failure on that
    model), else None (the configured model)."""
    if isinstance(previous, dict):
        kept = _known_model(previous.get("model"))
        if kept is not None or previous.get("kind") == found["kind"]:
            return previous.get("item"), previous.get("stage"), kept
    if not is_probe or model != cfg["probe"]["model"]:
        return item, stage, _known_model(model)
    return item, stage, None


def held_model(hold):
    """The model a probe hold was raised on, when it names one, else None.
    Such a hold `factory resume` ends."""
    if isinstance(hold, dict) and hold.get("kind") in governor.PROBE_HOLDS:
        return _known_model(hold.get("model"))
    return None


def hold_summary(hold: dict, cfg: dict) -> str:
    """The sentence for a hold (asks.ALERTS), for `factory status` and
    `doctor`: why the factory paused itself, when it tries again and how the
    pause ends. For a hold an item's run raised on a model, `resume` alone
    only retries: the same item raises it again if its model never answers,
    so the sentence names the item. For one a job's run raised, the way out
    is switching the job off. (`cfg` is not read today: with the probe
    switched off an item's run makes the next try, at the same time.)"""
    kind = hold.get("kind") if isinstance(hold, dict) else None
    known = isinstance(kind, str) and f"hold-{kind}" in asks.ALERTS
    return asks.alert(f"hold-{kind}" if known else "hold-other", asks.hold_facts(hold))


def _probe_model(cfg, state):
    """The model the probe runs on now: a probe hold's model while one is in
    force (the configured model if it has none), else the model of the
    failure waiting for the probe (state["suspect"]), else the configured
    model. So a passing probe means that model answers."""
    hold = state.get("hold")
    if isinstance(hold, dict) and hold.get("kind") in governor.PROBE_HOLDS:
        return _known_model(hold.get("model")) or cfg["probe"]["model"]
    return _known_model((state.get("suspect") or {}).get("model")) or cfg["probe"]["model"]


def _take_reading(path, state, done, model, now) -> bool:
    """Fold the run's last meter reading into the machine's meter file. True
    when it was written. A failure is an event, never the run's outcome: the
    reading waits in state["pendingMeter"] (when a state is given) for the
    next tick to write. A reading that was written makes a pending one stale,
    so it is dropped."""
    first = governor.normalise(done.get("firstMeter"))
    last = governor.normalise(done.get("meter"))
    if last is None:
        return False
    result = done.get("result") if isinstance(done.get("result"), dict) else {}
    cost = result.get("total_cost_usd")

    def change(meter):
        governor.record(meter, last, model, now)
        governor.add_samples(meter, governor.samples_from_run(first, last, cost), model, now)
    try:
        machine.update_meter(change)
    except OSError as e:            # QueueBusy too: bookkeeping never decides a run
        _quiet_event(path, "meter-failed", now, error=str(e))
        if state is not None:
            state["pendingMeter"] = {"reading": last, "model": model, "at": store.iso(now)}
        return False
    if state is not None:
        state["pendingMeter"] = None
    _quiet_event(path, "meter-read", now, model=model,
                 windows={name: window["utilization"] for name, window in last["windows"].items()})
    return True


def _write_pending_reading(path, state, now) -> None:
    """Write the reading a run could not write (state["pendingMeter"]), stamped
    with the time it was read. Still busy: it waits for the next tick. A
    pending reading that cannot be folded in (a hand edit) is dropped."""
    pending = state.get("pendingMeter")
    if not pending:
        return
    def change(meter):
        # Never over a newer figure another run wrote meanwhile.
        newer = {name for name, window in meter["windows"].items()
                 if str(window.get("at") or "") > pending["at"]}
        reading = dict(pending["reading"], windows={
            name: window for name, window in pending["reading"]["windows"].items()
            if name not in newer})
        overage = meter.get("overage")
        governor.record(meter, reading, pending["model"], store.parse_iso(pending["at"]))
        if isinstance(overage, dict) and str(overage.get("at") or "") > pending["at"]:
            meter["overage"] = overage
    try:
        machine.update_meter(change)
    except OSError:
        return                      # still busy, say: kept for the next tick
    except Exception as e:          # damaged: never worth a tick
        state["pendingMeter"] = None
        _quiet_event(path, "meter-failed", now, error=f"{type(e).__name__}: {e}",
                     dropped=True)
        return
    state["pendingMeter"] = None
    _quiet_event(path, "meter-read", now, model=pending["model"], pending=True,
                 windows={name: window.get("utilization")
                          for name, window in pending["reading"]["windows"].items()})


def _held_key(item, stage):
    """The heldItems key of the run that raised a hold: the item's id, or for
    a job's run (no item, and a stage that is neither the probe nor an item's
    stage) JOB_KEY + the job's name. None for a probe, and for a hold that
    names no item at an item's stage (a hand edit). Read from a run or from a
    hold in the state file, which a hand can edit."""
    if isinstance(item, str) and item:
        return item
    if (item is None and isinstance(stage, str) and stage and stage != "probe"
            and stage not in core.FACTORY_STAGES):
        return JOB_KEY + stage
    return None


def _held_again(state, item: str, kind: str) -> int:
    """Count one more probe hold raised by `item`'s own run (an item id, or a
    job's JOB_KEY + name), started with no hold in force; returns the count.
    A different kind starts again at 1. At HELD_LIMIT the entry is removed."""
    held = state.setdefault("heldItems", {})
    entry = held.get(item)
    count = entry["count"] + 1 if isinstance(entry, dict) and entry.get("kind") == kind else 1
    if count >= HELD_LIMIT:
        held.pop(item, None)
    else:
        held[item] = {"kind": kind, "count": count}
    return count


def _forget_held(state, item) -> None:
    """Drop `item`'s count of probe holds (heldItems). The item is read from a
    hold in the state file, which a hand can edit."""
    held = state.get("heldItems")
    if isinstance(held, dict) and isinstance(item, str):
        held.pop(item, None)


def _note_update(path, state, now) -> None:
    """One event when this code is another version of the plugin than the last
    tick's. The weekly note tells by it whether a trouble came back since. The
    first tick, and a version nobody can read, say nothing. An event that
    could not be written is tried again on the next tick."""
    version, before = store.plugin_version(), state["plugin"]
    if version is None or version == before:
        return
    if before is not None:
        try:
            events.append(path, "plugin-updated", now=now, **{"from": before, "to": version})
        except OSError as e:
            print(f"factory: could not write the event log: {e}", file=sys.stderr)
            return
    state["plugin"] = version


def _quiet_event(path, type_: str, now, **fields) -> None:
    """An event from absorb(). It runs before the item's row is written, so a
    log that cannot be written must not end the tick there and turn the run
    into a recovered failure; the state still carries the hold. The failure
    goes to stderr, which launchd keeps in launchd.log."""
    try:
        events.append(path, type_, now=now, **fields)
    except OSError as e:
        print(f"factory: could not write the event log: {e}", file=sys.stderr)


def tick(backlog_path, runner=None, now: datetime | None = None,
         stages: dict | None = None, jobs: dict | None = None) -> dict:
    """One launcher pass. See the module docstring. `now` fixes the clock.
    `stages` and `jobs` replace the registries in factory_stages (tests)."""
    path = Path(backlog_path).resolve()
    runner = runner or factory_runner.run
    clock = (lambda: now) if now is not None else store.now_utc
    stages = factory_stages.STAGES if stages is None else stages
    jobs = factory_stages.JOBS if jobs is None else jobs
    if not path.is_file():              # before anything is created beside it
        raise core.BacklogError(f"no backlog at {path}")
    with store.tick_lock(path) as held:
        if not held:
            return {"outcome": "locked"}
        cfg = store.load_config(path)
        state = store.load_state(path, strict=True)     # unreadable: fail, overwrite nothing
        set_aside = state.pop(store.RESET_NOTE, None)
        if set_aside:
            _quiet_event(path, "state-reset", clock(), file=set_aside)
        _note_update(path, state, clock())
        state["lastTick"] = store.iso(clock())
        # A stage or job whose mode is off has no handler for this tick.
        work = (factory_stages.switched_on(cfg, stages), factory_stages.switched_on(cfg, jobs))
        result = {"outcome": "error"}
        try:
            result = _tick(path, cfg, state, runner, clock, work)
            # A SIGTERM noted after the run returned: the run is settled and
            # recorded, and nothing is sent.
            _safe_point()
            # The state is saved before anything is sent: a state that cannot
            # be written fails the tick here, with nothing sent, so a full
            # disk cannot send the same messages again on every tick.
            state["lastOutcome"] = result["outcome"]
            store.save_state(path, state)
            # Last, only once _tick returned: the tick lock is held, the write
            # lock and the machine's run slot are not, and the state is saved
            # again after it, with what was said.
            _telegram_send(path, cfg, state, clock())
        except Terminated:
            result = {"outcome": ENDED_TICK}
            raise
        finally:
            state["lastOutcome"] = result["outcome"]
            store.save_state(path, state)
        return result


SUSPECT_WAITS = ("disabled", "stopped", "blackout")   # outcomes that never count a stale suspect


def _tick(path, cfg, state, runner, clock, handlers) -> dict:
    # First: nothing of the backlog is loaded yet and the write lock is not
    # held, and a press read here may save the backlog.
    _telegram_read(path, cfg, state, clock(), reads=TICK_READS_MAX)
    was_waiting = (state.get("refused") or {}).get("check") == "machine"
    result = _admit(path, cfg, state, runner, clock, handlers)
    if not (result["outcome"] in SUSPECT_WAITS or _operator_held(state)
            or (result["outcome"] == "ran" and result["stage"] == "probe")):
        # A tick that ran the probe let its verdict settle the suspect; one
        # that may not run anything (switched off, stopped, a blackout window,
        # a hold only the operator ends) is not the failure's fault.
        _settle_stale_suspect(path, cfg, state, clock())
    if was_waiting and result["outcome"] not in ("ran", "machine"):
        # It was in the machine's queue and has stopped asking. Leave the
        # queue now, so no other factory waits behind this one.
        try:
            machine.withdraw(path)
        except OSError as e:
            events.append(path, "machine-failed", now=clock(), error=str(e))
    return result


def _admit(path, cfg, state, runner, clock, handlers) -> dict:
    """Every check between a tick and a run, in order, then the run.
    `handlers` is (stages, jobs), each holding only what is switched on.

    A prepare that says not now for its stage only (_SetAside) sets that
    stage aside: the tick chooses again as if the stage had no handler,
    through every check again, so a build that cannot start does not hold
    up a groom. Each stage is set aside at most once, so the loop ends.
    Items already looked at in this tick are not asked again, and neither
    are the jobs (all of them were asked before any item was chosen).

    A job apart (factory_jobs.is_apart) whose run a hold, a blackout window
    or the budget refuses is set aside the same way: the tick chooses again,
    and work done by code, which no hold and no budget stops, still runs. The
    refusal is the tick's only when nothing else is due.

    The machine's run slot is given back before choosing again and taken
    again for the next work, by the same rule as any work: the slot is held
    only while one piece of work is prepared and run. A factory waiting in
    the machine's queue then goes first, and this tick is refused as
    "machine". A tick that runs nothing leaves the slot free.

    Before each choice after the first, a noted SIGTERM ends the tick
    (_safe_point) and the stop switch is read again (the project's and the
    machine's): set, the tick is refused as "stopped". The stop is the
    operator's brake, so it must hold before a shortcut or a run (_begin
    reads it again after a passing prepare too). The config, `enabled`
    included, is read once per tick and not again: switching the factory off
    is a standing choice that takes effect on the next tick. So a factory
    switched off while a prepare refused can still choose and run other work
    in the same tick, which a tick that chose once never did. That is
    accepted: reading the config again would mix two configs in one tick
    (the handlers were chosen from the first) and add a way to fail mid
    choice, and the stop is there for anything that must not wait."""
    now = clock()
    _recover(path, cfg, state, now, handlers[1])
    _upkeep(path, cfg, state, now)
    _write_pending_reading(path, state, now)    # before the checks that read the meter
    now = clock()                       # recovery and upkeep can take a while
    if not cfg["enabled"]:
        return _refuse(path, state, now, "disabled", "the factory is switched off")
    stop = store.stopped(path)
    if stop is not None:
        return _refuse(path, state, now, "stopped", stop_summary(stop))
    # First of all: an open item marked manual only is a person's to build, and
    # nothing below may touch it, the merge step least of all.
    lines = intake.settle_manual(path, now)
    if lines:
        _commit(path, lines, state, now)
    # Every tick, before any work is chosen: shipped items move to done,
    # discarded ones leave, an item at done that is open again goes back to
    # groom. Code, not a handler: a failure fails the tick.
    closed = intake.close_finished(path, now)
    if closed:
        for type_, fields in closed:
            events.append(path, type_, now=now, **fields)
        _commit(path, [intake.closed_line(closed)], state, now)
    # Then, in code: decisions past their deadline settle (mode on) and items
    # ready to leave decide go to build, or to a drawing first. A failure
    # fails the tick.
    step = decisions.tick_step(path, cfg, state, now)
    for type_, fields in step["events"]:
        events.append(path, type_, now=now, **fields)
    if step["line"]:
        _commit(path, [step["line"]], state, now)
    # Then, in code: in a project where the factory settles what it would ask,
    # each card that waits is accepted, looked at once more, or parked.
    lines = factory_settle.settle(path, cfg, state, now, lambda type_, fields: events.append(
        path, type_, now=now, **fields))
    if lines:
        _commit(path, lines, state, now)
    # Then, in code and in every build mode: pull requests are opened and
    # watched, and local main is brought up to date. A git or gh failure is
    # recorded as mergeError, never the tick's; any other failure fails it.
    try:
        step = factory_merge.tick_step(path, cfg, state, now, emit=lambda type_, fields:
                                       events.append(path, type_, now=now, **fields))
    except factory_git.GitError as e:   # GhError too; tick_step keeps its own
        step = {"events": factory_merge.note_failure(state, e.text, now), "lines": []}
    for type_, fields in step["events"]:
        events.append(path, type_, now=now, **fields)
    if step["lines"]:
        _commit(path, step["lines"], state, now)
    # Then, in code: what a build or a review noticed on an item that has
    # shipped by now, whoever merged or closed it, goes onto the backlog.
    step = factory_noticed.settle(path, cfg, now)
    for type_, fields in step["events"]:
        events.append(path, type_, now=now, **fields)
    if step["lines"]:
        _commit(path, step["lines"], state, now)
    # Then, in code: an item that is all the operator's leaves the factory, and
    # what a shipped item's review left to do goes onto the operator's list.
    step = factory_steps.settle(path, cfg, now)
    for type_, fields in step["events"]:
        events.append(path, type_, now=now, **fields)
    if step["lines"]:
        _commit(path, step["lines"], state, now)
    _forget_commit_failure(path, state)
    stages, jobs = handlers
    _forget_not_now(path, state, stages)
    set_aside = []                      # this tick's refusals, in the order met
    tried = set()                       # the items looked at in this tick
    while True:
        _safe_point()                   # before work is chosen
        if set_aside:
            # A prepare can take minutes, and the operator may press stop
            # meanwhile: read again before any shortcut is asked or run started.
            stop = store.stopped(path)
            if stop is not None:
                return _refuse(path, state, now, "stopped", stop_summary(stop))
        work = _next_work(path, cfg, state, now, stages, jobs, tried=tried,
                          again=bool(set_aside))
        if work is None:
            if set_aside:
                # Nothing else is due: refused as a refused tick always was.
                return _refuse(path, state, now, set_aside[0].check, set_aside[0].detail)
            state["refused"] = None
            return {"outcome": "idle"}
        code = work.get("code") is True     # a stage done by code: no model, no hold, no budget
        hold = state.get("hold")
        refusal = None                  # (check, detail)
        if hold is not None and not code and not _passes_hold(cfg, hold, work, now):
            refusal = "hold", f"{hold.get('kind')}: {hold.get('detail')}"
        if refusal is None:
            refusal = _in_blackout(cfg, now, work["spec"]["timeoutSeconds"])
        if refusal is None and work["kind"] != "probe" and not code:
            refusal = _over_budget(path, cfg, state, now, work)
        if refusal is not None:
            if work["kind"] == "job" and factory_jobs.is_apart(work["handler"]):
                # The day's work goes on without it. The jobs and the
                # selection were asked: `again` leaves them out.
                set_aside.append(NotNow(*refusal))
                continue
            return _refuse(path, state, now, *refusal)
        try:
            # Last, because it is the only check shared with other projects: a
            # factory that its own checks would refuse must not take up a place.
            with machine.turn(path, _project_root(path).name, now, cfg["tickMinutes"],
                              alive=_is_the_run) as turn:
                if not turn["held"]:
                    return _refuse(path, state, now, "machine", turn["detail"])
                # The standing refusal is cleared in _run, once a handler's
                # prepare has not refused the tick.
                return _run(path, cfg, state, runner, clock, work, now)
        except _SetAside as aside:      # the slot is free again here
            now = clock()               # a prepare can take a while
            _note_not_now(path, state, work, aside.refusal, now)
            set_aside.append(aside.refusal)
            stages = {name: h for name, h in stages.items() if name != work["stage"]}


def _note_not_now(path, state, work, refusal, now) -> None:
    """Record that `work`'s stage is set aside: state["notNow"][stage], and
    a stage-not-now event when the check or the detail changed, so a
    refusal that stands is one line. `since` is when this reason began,
    `seen` when a prepare last gave it (NOT_NOW_STALE_TICKS)."""
    stage = work["stage"]
    record = state.setdefault("notNow", {}).get(stage)
    if (isinstance(record, dict) and record.get("check") == refusal.check
            and record.get("detail") == refusal.detail):
        record.update(item=work["item"], seen=store.iso(now))
        return
    events.append(path, "stage-not-now", now=now, stage=stage, item=work["item"],
                  check=refusal.check, detail=refusal.detail)
    state["notNow"][stage] = {"check": refusal.check, "detail": refusal.detail,
                              "since": store.iso(now), "seen": store.iso(now),
                              "item": work["item"]}


def _forget_not_now(path, state, stages) -> None:
    """Drop the refusal of a stage that is switched off or has no item left
    to run (its prepare passing clears it in _begin)."""
    if not state.get("notNow"):
        return
    data = core.load(path)
    waiting = {item["factory"]["stage"] for item in data["items"]
               if item.get("factory") and item.get("status") not in ("shipped", "discarded")
               and not factory_steps.held(item)}        # that one is not asked for either
    for stage in list(state["notNow"]):
        if stage not in stages or stage not in waiting or stage in SKIP_STAGES:
            del state["notNow"][stage]


def _blackout(path, cfg, state, now, seconds):
    """The tick's refusal when _in_blackout gives one, else None. Asked once
    a prepare has passed, with the clock then."""
    refusal = _in_blackout(cfg, now, seconds)
    return None if refusal is None else _refuse(path, state, now, *refusal)


def _in_blackout(cfg, now, seconds):
    """("blackout", why) for a run of up to `seconds` starting at `now` while
    a blackout window is open or would open during it, else None."""
    block = windows.blocks(cfg["blackout"], now, seconds)
    if block is None:
        return None
    if block["reason"] == "inside":
        detail = "in a blackout window until " + store.iso(block["until"])
    else:
        detail = "a blackout window opens at " + store.iso(block["startsAt"])
    return "blackout", detail


def _admitted(state, work) -> None:
    """Clear the tick's standing refusal: this tick goes on to its run. A
    probe passes the budget checks without meeting them: it leaves a budget
    refusal standing, so that one is logged once, not per probe."""
    if work["kind"] != "probe" or (state.get("refused") or {}).get("check") not in BUDGET_CHECKS:
        state["refused"] = None


def _hold_probe_due(hold: dict, now) -> bool:
    """True once a probe hold's next probe time has come. A time that cannot
    be read counts as come: the probe is how the hold is repaired or ended."""
    try:
        return now >= store.parse_iso(hold["nextProbeAt"])
    except (KeyError, TypeError, ValueError):
        return True


def _passes_hold(cfg, hold: dict, work: dict, now) -> bool:
    """Whether this work goes on while the factory is on hold. Only a probe
    hold is ever passed, by the run that can end it: the probe (it is work
    only when the hold's schedule makes it due). With the probe switched off,
    an item run stands in for the probe once the next probe would have been
    due; absorb() then ends the hold, or a new failure of the same kind lengthens
    it, exactly as for a probe."""
    if hold.get("kind") not in governor.PROBE_HOLDS:
        return False
    if work["kind"] == "probe":
        return True
    return not cfg["probe"]["enabled"] and _hold_probe_due(hold, now)


def _over_budget(path, cfg, state, now, work):
    """The account reserve, then the project's share, for an item's or a
    job's run: (check, detail) when one refuses it, else None. The only place
    a tick reads the ledger."""
    gov = cfg["governor"]
    meter = work["meter"]
    model = work["spec"]["model"]
    fam = governor.family(model)

    def spent_since(name, at):
        # From the second after the reading: absorb() stamps the reading with
        # the second its run finished, so that run is already in it.
        try:
            start = store.parse_iso(at) + timedelta(seconds=1)
        except (TypeError, ValueError):
            return 0.0
        return governor.ledger(path, start, now).get(fam, {}).get("costUsd", 0.0)

    problem = governor.reserve_problem(meter, gov, model, now, spent_since)
    if problem is not None:
        return "reserve", problem
    if gov["share"]["mode"] == "off":
        return None
    start, end = governor.week(meter, governor.governing(meter, model), now)
    share = governor.share_state(meter, gov, governor.ledger(path, start, end), model,
                                 work["spec"]["maxBudgetUsd"])
    if not share["over"]:
        return None
    if share["mode"] == "on":
        return "share", "%s has used $%.2f of about $%.2f this week" % (
            share["family"], share["usedUsd"], share["allowedUsd"])
    reported = f"{share['family']}:{store.iso(end)}"
    if state.get("shareReported") != reported:      # report mode: when the family or the week changes
        events.append(path, "share-would-refuse", now=now, family=share["family"],
                      usedUsd=share["usedUsd"], allowedUsd=share["allowedUsd"])
        state["shareReported"] = reported
    return None


def _refuse(path, state, now, check: str, detail: str) -> dict:
    """Record why this tick starts nothing. The event is written when the
    reason changes, not on every tick, so a long refusal is one line."""
    previous = (state.get("refused") or {}).get("check")
    if previous != check:
        events.append(path, "tick-refused", now=now, check=check, detail=detail)
        state["refused"] = {"check": check, "at": store.iso(now), "detail": detail}
    else:
        state["refused"]["detail"] = detail
    return {"outcome": check, "detail": detail}


def _run_id(now: datetime, stage: str, item) -> str:
    stamp = store.iso(now).replace("-", "").replace(":", "")
    return "-".join(part for part in (stamp, stage, item) if part)


_project_root = factory_stages.project_root


def _context(path, cfg, data, now, run) -> dict:
    """The last argument of a handler that asks for it ("context": True)."""
    return {"cfg": copy.deepcopy(cfg), "data": copy.deepcopy(data), "backlog_path": path,
            "root": _project_root(path), "now": now, "run": run}


def _with_context(handler, args, path, cfg, data, now, run) -> tuple:
    """`args`, with the context added when the handler asks for it."""
    if handler.get("context") is True:
        return args + (_context(path, cfg, data, now, run),)
    return args


def _next_work(path, cfg, state, now, stages, jobs, tried=None, again=False):
    """The probe when it is due; else a job that is due today; else, once the
    day's selection was asked, a job apart that is due; else the
    first item whose stage has a handler, furthest along first, then highest
    priority, then lowest id. Job and item work carry the meter they were
    judged by, read once here. `again`: choosing again after a stage was
    set aside, when the jobs and the day's selection were already asked;
    `tried` holds the items already looked at in this tick (see _next_item)."""
    work = None if again else _next_job(path, cfg, state, now, jobs, apart=False)
    if work is None:
        if not again:
            _select(path, cfg, state, now, jobs, stages)
            work = _next_job(path, cfg, state, now, jobs, apart=True)
        if work is None:
            work = _next_item(path, cfg, now, stages, state, tried)
    if work is not None:
        try:
            work["meter"] = machine.read_meter()
        except OSError:
            work["meter"] = copy.deepcopy(machine.EMPTY_METER)
    if cfg["probe"]["enabled"] and _probe_due(cfg, state, now, work):
        return {"kind": "probe", "stage": "probe", "item": None,
                "runId": _run_id(now, "probe", None),
                "spec": probe_spec(path, cfg, _probe_model(cfg, state))}
    return work


def _probe_due(cfg, state, now, item_work) -> bool:
    """Whether the probe runs now. A probe hold sets its own schedule, which
    replaces the daily one. Otherwise: once a day, and before an item whose
    governing readings are stale, unless a probe ran lately (a meter that
    cannot be read must not keep the queue waiting). An unexplained failure
    waiting for its verdict (state["suspect"]) makes it due at once. Work
    done by code uses no model, so it never needs a fresh reading."""
    if state.get("suspect"):
        return True
    hold = state.get("hold")
    if isinstance(hold, dict) and hold.get("kind") in governor.PROBE_HOLDS:
        return _hold_probe_due(hold, now)
    if state.get("lastProbeDay") != store.iso(now)[:10]:
        return True
    if item_work is None or hold is not None or item_work.get("code") is True:
        return False
    meter, model = item_work["meter"], item_work["spec"]["model"]
    max_age = cfg["governor"]["meterMaxAgeMinutes"]
    if governor.fresh(meter, governor.governing(meter, model), now, max_age):
        return False
    try:
        last = store.parse_iso((state.get("probe") or {})["at"])
    except (KeyError, TypeError, ValueError):
        return True
    gap = max_age
    if (state.get("refused") or {}).get("check") == "reserve":
        # Waiting for the reserve: the figure can only rise until its reset.
        gap = max(max_age, RESERVE_REPROBE_MINUTES)
    return now - last > timedelta(minutes=gap)


def _select(path, cfg, state, now, jobs, stages) -> None:
    """The day's selection (factory_intake.select), once the day's jobs are
    settled, counting with the tick's switched-on `stages`. The state that
    marks the day selected is saved before the event and the commit, as for
    a run. `today` for do-not-build-before dates is the computer's local
    date."""
    picked = intake.select(path, cfg, state, now, now.astimezone().date(), jobs, stages)
    if picked is None:
        return
    store.save_state(path, state)
    type_, fields = picked["event"]
    events.append(path, type_, now=now, **fields)
    if picked["line"]:
        _commit(path, [picked["line"]], state, now)


def _next_job(path, cfg, state, now, jobs, apart):
    """The first job that has not succeeded or given up today and is due,
    with the run it asks for: of the jobs apart, or of the others. A job
    that is not due is recorded as skipped, with its reason (a job apart is
    not: factory_jobs). One whose shortcut settles it needs no run, and the
    next is tried. A job whose due, shortcut or spec fails has failed an
    attempt; the next is tried. Rolls state["daily"] over to today first."""
    factory_jobs.today(state, now)
    data = None
    for name, job in jobs.items():
        if factory_jobs.is_apart(job) is not apart \
                or not factory_jobs.open_today(state, name, now, apart):
            continue
        if data is None:
            data = core.load(path)
        try:                        # copies: a job is foreign code
            reason = job["due"](cfg, copy.deepcopy(data), copy.deepcopy(state), now, path)
        except Exception as e:
            _job_failed(path, cfg, state, name, job, f"due raised: {type(e).__name__}: {e}", now)
            continue
        if reason is not None:
            if not (isinstance(reason, str) and reason.strip()):
                _job_failed(path, cfg, state, name, job, "due must return None or a reason", now)
            elif not apart:
                factory_jobs.skipped(path, state, name, reason, now)
            continue
        settled, note = factory_jobs.settle_in_code(path, cfg, state, name, job, data, now)
        if settled:
            # The state first, as for a run: a job that is done is recorded
            # before anything is said about it.
            store.save_state(path, state)
            _announce_job(path, note, now, state)
            data = None                 # the shortcut may have written the backlog
            continue
        run_id = _run_id(now, name, None)
        result_path = store.runs_dir(path) / run_id / "result.json"
        spec, why = _checked_spec(lambda: job["spec"](cfg, result_path), job)
        if why is not None:
            _job_failed(path, cfg, state, name, job, why, now)
            continue
        spec.setdefault("cwd", str(_project_root(path)))
        spec["resultPath"] = str(result_path)
        return {"kind": "job", "stage": name, "item": None, "runId": run_id,
                "handler": job, "resultPath": str(result_path), "spec": spec, "row": data}
    return None


def _job_failed(path, cfg, state, name, job, error, now) -> None:
    """One failed attempt of `job` (`name`) today, and the event if it gives
    up. Called with no lock held (factory_jobs, "gaveUp")."""
    gave_up = factory_jobs.give_up(path, cfg, job,
                                   factory_jobs.failed(cfg, state, name, error, now), now)
    if gave_up is not None:
        events.append(path, gave_up[0], now=now, **gave_up[1])


def _next_item(path, cfg, now, stages, state=None, tried=None):
    """The first item whose stage has a handler, with the run it asks for. A
    handler whose shortcut answers settles its item here, with no run; one
    whose shortcut or spec fails is that item's failed attempt; either way
    the next is tried. The item whose failure waits for the probe
    (state["suspect"]) is skipped, and so is every item in `tried` (a set):
    each item looked at is added to it, so choosing again in the same tick
    never asks an item's shortcut or spec twice. An item at build that waits
    for a step of the operator's (factory_steps.held) is left out: this is the
    one place that holds a build, whatever way the item came there."""
    if not stages:
        return None
    tried = set() if tried is None else tried
    waiting = ((state or {}).get("suspect") or {}).get("item")
    data = core.load(path)
    ready = [item for item in data["items"]
             if item.get("factory") and item["id"] != waiting and item["id"] not in tried
             and item["factory"]["stage"] in stages
             and item["factory"]["stage"] not in SKIP_STAGES
             and item.get("status") not in ("shipped", "discarded")
             and not factory_steps.held(item)]
    # Furthest along first: an item near merge finishes before new work starts.
    ready.sort(key=lambda item: (-_stage_rank(item["factory"]["stage"]),
                                 core.PRIORITIES.index(item["priority"]),
                                 int(core.ID_RE.match(item["id"]).group(1))))
    for item in ready:
        stage = item["factory"]["stage"]
        handler = stages[stage]
        tried.add(item["id"])
        if "shortcut" in handler and _shortcut(path, cfg, handler, item, data, now, state):
            data = core.load(path)      # the row was written: later answers see it
            continue
        run_id = _run_id(now, stage, item["id"])
        result_path = store.runs_dir(path) / run_id / "result.json"
        code = "run" in handler or "spec" not in handler
        # One context for this run's spec (or limit): the engine asks it once.
        extra = _with_context(handler, (), path, cfg, data, now, run_id)
        if code:
            spec, why = _code_spec(handler, item, cfg, extra)
        else:
            # A handler with prepare may make its working folder there.
            spec, why = _checked_spec(lambda: handler["spec"](item, cfg, result_path, *extra),
                                      handler, cwd_later="prepare" in handler, run=run_id)
        if why is not None:         # a handler is foreign code: its failure is the item's
            _item_failed(path, cfg, stage, item["id"], why, now, state)
            data = core.load(path)
            continue
        work = {"kind": "item", "stage": stage, "item": item["id"], "runId": run_id,
                "handler": handler, "resultPath": str(result_path), "spec": spec,
                "row": item, "data": data}
        if code:
            work["code"] = True
        else:
            spec.setdefault("cwd", str(_project_root(path)))
            spec["resultPath"] = str(result_path)
        return work
    return None


def _stage_rank(stage) -> int:
    """How far along `stage` is: its place in core.FACTORY_STAGES (-1 if none)."""
    try:
        return core.FACTORY_STAGES.index(stage)
    except ValueError:
        return -1


def _shortcut(path, cfg, handler, item, data, now, state=None) -> bool:
    """Ask the handler's shortcut whether `item` can be settled with no run.
    True when the item was settled (moved on, or a failed attempt); False
    when the shortcut declined and the item needs its run."""
    stage, item_id = item["factory"]["stage"], item["id"]
    try:                            # copies: a handler is foreign code
        answer = handler["shortcut"](copy.deepcopy(item), cfg, copy.deepcopy(data), now, path)
    except Exception as e:
        _item_failed(path, cfg, stage, item_id,
                     f"shortcut raised: {type(e).__name__}: {e}", now, state)
        return True
    if answer is None:
        return False
    work = {"stage": stage, "item": item_id, "who": "shortcut",
            "handler": {"next": lambda row, result: answer}}
    note = _settle(path, cfg, work, "ok", None, None, now)[2]
    _announce(path, note, item_id, stage, now, state)
    return True


def _code_spec(handler, item, cfg, extra=()):
    """(spec, None) for a stage done by code, else (None, why): the handler
    gives both spec and run, or neither, has no limit, or its limit raised
    or is not a whole number of seconds in range. The spec carries what
    admission reads: the time limit, and no model and no cap. `extra` is
    (ctx,) for a handler with "context": True, else ()."""
    if "spec" in handler and "run" in handler:
        return None, "a handler gives both spec and run"
    if "run" not in handler:
        return None, "a handler gives neither spec nor run"
    if "limit" not in handler:
        return None, "a stage done by code needs a limit"
    try:                            # a copy: a handler is foreign code
        seconds = handler["limit"](copy.deepcopy(item), cfg, *extra)
    except Exception as e:
        return None, f"limit raised: {type(e).__name__}: {e}"
    if not (isinstance(seconds, int) and not isinstance(seconds, bool)
            and CODE_LIMIT_MIN <= seconds <= CODE_LIMIT_MAX):
        return None, (f"limit must be a whole number of seconds from {CODE_LIMIT_MIN} "
                      f"to {CODE_LIMIT_MAX}")
    return {"timeoutSeconds": seconds, "model": None, "maxBudgetUsd": None}, None


def _item_failed(path, cfg, stage, item_id, why, now, state=None) -> None:
    """A failed attempt of `item_id` at `stage` found before any run."""
    note = _settle(path, cfg, {"stage": stage, "item": item_id}, "invalid-result", why,
                   None, now)[2]
    _announce(path, note, item_id, stage, now, state)


def _checked_spec(make, handler, cwd_later=False, run=None):
    """(spec, None) for the run a handler or a job asks for, else (None,
    why): its spec raised, lacks a key, is structured without a schema,
    names a working directory that is gone (a removed worktree, say: the
    item's failure, never a hold), or carries a factory_runner.RUN_ENV that
    is not a value of `run`, its own run id (factory_exec.is_run_value: the
    id, a dot and 16 random hex digits; a job's spec may carry none). With
    `cwd_later` (a handler with prepare) the directory need not exist yet:
    _run checks it after prepare."""
    try:
        spec = dict(make())
    except Exception as e:
        return None, f"spec raised: {type(e).__name__}: {e}"
    bad = _bad_spec_key(spec)
    if bad is not None:
        return None, f"spec is missing or has a bad {bad}"
    if handler.get("result") == "structured" and "jsonSchema" not in spec:
        return None, "a structured stage needs a jsonSchema in its spec"
    named = (spec.get("extraEnv") or {}).get(factory_runner.RUN_ENV)
    if named is not None and not factory_exec.is_run_value(named, run):
        return None, f"spec names a run that is not its own in {factory_runner.RUN_ENV}"
    cwd = spec.get("cwd")
    if cwd is not None and not (isinstance(cwd, (str, os.PathLike))
                                and (cwd_later or os.path.isdir(cwd))):
        return None, "spec names a working directory that does not exist"
    return spec, None


def _prepared_input(path, cfg, work, now, state=None):
    """(payload, None) for the input.json of an admitted item or job run,
    else (None, why): its input raised, or returned something that is not
    an object plain JSON can carry. (None, None) when it has no input.

    A job's retry gets previousProblem: today's last failure of the job, from
    the tick's state (daily.<job>.error), so the run is told why the earlier
    answer was thrown away. An item's handler adds the row's own."""
    make = work["handler"].get("input")
    if make is None:
        return None, None
    try:                            # copies: the run's validate sees the data unchanged
        if work["kind"] == "job":
            payload = make(*_with_context(
                work["handler"], (cfg, copy.deepcopy(work["row"]), path),
                path, cfg, work["row"], now, work["runId"]))
            record = ((state or {}).get("daily") or {}).get(work["stage"])
            if (isinstance(payload, dict) and isinstance(record, dict)
                    and record.get("outcome") is None and record.get("attempts")
                    and isinstance(record.get("error"), str)):
                payload = dict(payload, previousProblem=record["error"])
        else:
            payload = make(*_with_context(
                work["handler"], (copy.deepcopy(work["row"]), cfg, copy.deepcopy(work["data"])),
                path, cfg, work["data"], now, work["runId"]))
    except Exception as e:
        return None, f"input raised: {type(e).__name__}: {e}"
    if not isinstance(payload, dict):
        return None, "input must return an object"
    try:                            # also a copy, so the handler keeps no hold on it
        return json.loads(json.dumps(payload, allow_nan=False)), None
    except (TypeError, ValueError, RecursionError):
        return None, "input returned data that is not plain JSON"


def _bad_spec_key(spec: dict):
    """The first required key of a handler's spec that is missing or the wrong
    type, else None."""
    for key in ("prompt", "model"):
        if not (isinstance(spec.get(key), str) and spec[key].strip()):
            return key
    if governor.family(spec["model"]) not in governor.FAMILIES:
        return "model"              # the share looks spend up by family
    seconds = spec.get("timeoutSeconds")
    if not (isinstance(seconds, int) and not isinstance(seconds, bool) and seconds > 0):
        return "timeoutSeconds"
    turns = spec.get("maxTurns")           # build_argv indexes both of these
    if not (isinstance(turns, int) and not isinstance(turns, bool) and turns > 0):
        return "maxTurns"
    budget = spec.get("maxBudgetUsd")
    if not (isinstance(budget, (int, float)) and not isinstance(budget, bool)
            and math.isfinite(budget) and budget > 0):
        return "maxBudgetUsd"
    if "jsonSchema" in spec and not _plain_object(spec["jsonSchema"]):
        return "jsonSchema"         # build_argv serialises it: a set or a NaN would fail there
    if not isinstance(spec.get("tools"), str):
        return "tools"              # without --tools a run gets every tool the CLI has
    if "permissionMode" in spec and spec["permissionMode"] not in factory_runner.PERMISSION_MODES:
        return "permissionMode"
    if factory_runner.env_problem(spec) is not None:
        return "extraEnv"
    if "settingsJson" in spec and ("settings" in spec or not _plain_object(spec["settingsJson"])):
        return "settingsJson"
    if "agentsJson" in spec and ("agentsFile" in spec or not _plain_object(spec["agentsJson"])):
        return "agentsJson"
    return None


def _plain_object(value) -> bool:
    """True for a dict that plain JSON can carry."""
    if not isinstance(value, dict):
        return False
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        return False
    return True


def _input_copy_target(value, cwd):
    """(resolved path, None) for a spec's inputCopy, else (None, why): it
    must be an absolute path that resolves inside the run's working folder."""
    if not (isinstance(value, str) and os.path.isabs(value)):
        return None, "inputCopy must be an absolute path"
    try:
        target, root = Path(value).resolve(), Path(cwd).resolve()
    except (OSError, RuntimeError, ValueError) as e:
        return None, f"inputCopy could not be resolved: {e}"
    if root not in target.parents:
        return None, "inputCopy must be inside the run's working directory"
    return target, None


def _write_input_copy(source: Path, target: Path, root):
    """None once `source` (input.json) is copied to `target`, a path under
    `root` (the run's working folder, resolved), else why not. Written by
    folder descriptors from `root` down, never following a link: a folder on
    the way that is a link refuses, and a link at `target` is removed and a
    new file made in its place (O_EXCL). The target was resolved inside
    `root` (_input_copy_target), but a link made after that would otherwise
    be followed at the write."""
    flags = os.O_RDONLY | compat.O_DIRECTORY | compat.O_NOFOLLOW
    fds = []
    try:
        parts = Path(target).relative_to(Path(root)).parts
        data = Path(source).read_bytes()
        if compat.WINDOWS:              # no folder can be opened there
            compat.place_file(root, parts, data)
            return None
        fds.append(os.open(os.fspath(root), flags))
        for part in parts[:-1]:
            try:
                os.mkdir(part, 0o755, dir_fd=fds[-1])
            except FileExistsError:
                pass
            fds.append(os.open(part, flags, dir_fd=fds[-1]))
        try:
            os.unlink(parts[-1], dir_fd=fds[-1])
        except FileNotFoundError:
            pass
        fd = os.open(parts[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | compat.O_NOFOLLOW, 0o644,
                     dir_fd=fds[-1])
        with os.fdopen(fd, "wb") as out:
            out.write(data)
    except (OSError, ValueError) as e:
        return f"inputCopy could not be written: {e}"
    finally:
        for fd in fds:
            os.close(fd)
    return None


def _denials(done) -> list:
    """The runner's denied tool calls for a finished run ([] if none)."""
    found = done.get("denials")
    return copy.deepcopy(found) if isinstance(found, list) else []


def _stream_facts(done) -> dict:
    """What the runner saw of a finished run's sub-agents, for a handler's
    validate: the task_started facts (None when the runner reported none),
    whether that list was cut (the bool it is; None for anything else, so a
    missing value is never read as "not cut"), how many result lines the run
    printed (None when unknown), how many shell commands' task lines it
    counted (None when unknown), the result line's own totals as the runner
    cleaned them (None without them), and the model ids its bill names
    (None with no result)."""
    tasks, lines, result = done.get("tasks"), done.get("resultLines"), done.get("result")
    cut, shell, stats = done.get("tasksCut"), done.get("shellTasks"), done.get("subagentStats")
    used = result.get("modelUsage") if isinstance(result, dict) else None

    def whole(value):
        return isinstance(value, int) and not isinstance(value, bool)

    return {"tasks": copy.deepcopy(tasks) if isinstance(tasks, list) else None,
            "tasksCut": cut if isinstance(cut, bool) else None,
            "resultLines": lines if whole(lines) else None,
            "shellTasks": shell if whole(shell) else None,
            "subagentStats": copy.deepcopy(stats) if isinstance(stats, dict) else None,
            "models": sorted(str(name) for name in used) if isinstance(used, dict) else None}


def _prepare_check(path, cfg, clock):
    """The `check` a prepare is given: Terminated once a SIGTERM was noted
    (prepare runs outside a run's span, so the signal itself raises
    nothing); NotNow while the stop switch is set (the project's or the
    machine's) or a blackout window is open, read from the clock each time
    it is called. Given as the heartbeat of a command (factory_exec.run),
    either ends the command's group at once."""
    def check():
        _safe_point()
        stop = store.stopped(path)
        if stop is not None:
            raise NotNow("stopped", stop_summary(stop))
        hit = windows.active(cfg["blackout"], clock())
        if hit is not None:
            raise NotNow("blackout", "in a blackout window until " + store.iso(hit[1]))
    return check


def _prepare(path, cfg, clock, work, now):
    """Ask an item handler's prepare. (None, None) when it passed, (the
    NotNow, None) when it refused the tick, (None, why) when it failed. A
    NotNow without a name or a detail is a failure: a refusal must say what
    it is."""
    ctx = _context(path, cfg, work["data"], now, work["runId"])
    ctx.update(runDir=Path(work["resultPath"]).parent, spec=copy.deepcopy(work["spec"]),
               check=_prepare_check(path, cfg, clock))
    try:                            # a copy: a handler is foreign code
        work["handler"]["prepare"](copy.deepcopy(work["row"]), cfg, ctx)
    except NotNow as e:
        if (isinstance(e.check, str) and e.check.strip()
                and isinstance(e.detail, str) and e.detail.strip()):
            return NotNow(e.check.strip(), " ".join(e.detail.split())), None
        return None, f"prepare raised: NotNow: {e}"
    except Exception as e:
        return None, f"prepare raised: {type(e).__name__}: {e}"
    return None, None


def _run(path, cfg, state, runner, clock, work, now) -> dict:
    """Start the admitted work and settle it. What a model run and a stage
    done by code share is in _begin (before) and _finished_run (after); a
    stage done by code goes to _run_code, which has no governor's part."""
    begun, early = _begin(path, cfg, state, clock, work, now)
    if early is not None:
        return early
    spec, on_start, on_heartbeat, now = begun      # now: the run's own start
    if work.get("code") is True:
        return _run_code(path, cfg, state, clock, work, now, spec, on_start, on_heartbeat)
    is_item, is_job = work["kind"] == "item", work["kind"] == "job"
    entered = []                        # set once the runner is called
    try:
        with _running():
            entered.append(True)
            done = runner(spec, on_start=on_start, on_heartbeat=on_heartbeat)
    except Terminated:
        # The runner has ended the run's group. Recorded as interrupted, as
        # the heartbeat would: never an attempt, the row left alone.
        _terminated(path, state, work, spec, clock(), bool(entered))
        raise
    finally:
        if state["run"] is not None:
            state["run"]["pid"] = None  # the runner has ended and reaped the group
        if entered:                     # before validate, whatever the outcome
            _end_run_left_behind(path, work, spec)
    finished = clock()
    outcome, error, stage_result = _judge(path, work, done, cfg, finished,
                                          state["run"].get("interrupted"))
    ended = outcome in ENDED_OUTCOMES
    result = done.get("result") or {}
    hold = None
    if not ended:                       # the stop switch wins: a stopped run teaches nothing
        try:
            hold = absorb(path, cfg, state, done, spec["model"], finished,
                          work["kind"] == "probe", item=work["item"], stage=work["stage"])
        except Exception as e:          # the governor must not decide a finished run
            _quiet_event(path, "governor-failed", finished, error=f"{type(e).__name__}: {e}")
    bounded = hold is not None and hold.get("bounded")
    if bounded:
        # The item's own runs raised this hold HELD_LIMIT times while the probe
        # passed in between: the item is the cause, an ordinary failed attempt.
        outcome = "failed"
        error = f"held {HELD_LIMIT} times while the probe passes: {hold.get('detail')}"
        hold = None
    note = job_note = None
    if (is_item or is_job) and hold is not None and outcome != "ok":
        # Not the item's fault (nor the job's): its row is left alone and no
        # attempt is counted.
        outcome, error = "held", hold.get("detail")
    elif is_item and not bounded and cfg["probe"]["enabled"] and _unexplained(done, outcome):
        # Not counted until the probe has spoken (the next tick's work): it
        # passes, an ordinary failed attempt; it fails, its hold explains this.
        # The suspect replaces the run record in one state write, so a tick
        # that dies leaves one or the other, never neither.
        # Its model goes with it: the probe that judges it runs on that model.
        state["suspect"] = {"item": work["item"], "stage": work["stage"], "error": error,
                            "run": work["runId"], "at": store.iso(finished),
                            "model": spec["model"]}
        outcome = "awaiting-probe"
    elif is_item:
        # The run record stays in state until the row is written, so anything
        # that raises in here leaves it for the next tick's recovery to count.
        outcome, error, note = _settle(path, cfg, work, outcome, error, stage_result, finished)
    elif is_job and not ended:
        # No suspect for a job: an unexplained failure is counted at once. A
        # wrong count costs one retry tomorrow, and a job parks nothing. The
        # day's record is saved with the state write that clears the run.
        outcome, error, job_note = factory_jobs.settle(path, cfg, state, work, outcome, error,
                                                       stage_result, finished)
    if (is_item or is_job) and hold is None:
        state["heldItems"].pop(_held_key(work["item"], work["stage"]), None)
    verdict, dropped = None, None
    if work["kind"] == "probe" and not ended:
        state["lastProbeDay"] = store.iso(now)[:10]
        state["probe"] = probe_record(done, finished, error)
        verdict, dropped = _judge_suspect(path, cfg, state, hold, finished, spec["model"])
    started = not (done.get("exitCode") is None and not done.get("timedOut"))
    _finished_run(path, state, work, finished, model=spec["model"], outcome=outcome,
                  error=error, durationMs=done.get("durationMs"),
                  usage=factory_runner.usage(result) or None,
                  costUsd=result.get("total_cost_usd"),
                  capUsd=spec["maxBudgetUsd"] if started else None,    # never started: no cost
                  hold=hold["kind"] if hold else None,
                  denials=len(_denials(done)) if isinstance(done.get("result"), dict) else None)
    if dropped is not None:
        _quiet_event(path, "attempt-dropped", finished, **dropped)
    if verdict is not None:
        _announce(path, verdict[0], verdict[1], verdict[2], finished, state)
    _announce(path, note, work["item"], work["stage"], finished, state)  # commit last: git is slow
    _announce_job(path, job_note, finished, state)
    return {"outcome": "ran", "run": work["runId"], "stage": work["stage"],
            "item": work["item"], "result": outcome}


def _end_run_left_behind(path, work, spec) -> None:
    """End what a model run's commands left running, once the run is over
    and before its stage's validate reads anything (the build's hold): this
    user's processes whose start-up environment holds the run's own
    factory_runner.RUN_ENV (its value, the run id and a random part, which
    the spec put in extraEnv and _checked_spec checked), and orphaned
    sandboxed ones whose environment
    the kernel does not show, working in the run's working folder when that
    is inside the work or temporary root (the build's copy; a stage working
    in the main repository is matched by its variable alone)
    (_end_run_marked). Nothing for a run whose spec names none (the front
    half's runs and the probe have no Bash tool). Never raises; bounded by
    factory_exec.LEFT_SECONDS. Starts no process: the one Popen of claude
    stays in factory_runner.run."""
    value = (spec.get("extraEnv") or {}).get(factory_runner.RUN_ENV)
    if not factory_exec.is_run_value(value, work["runId"]):
        return
    _end_run_marked(path, value, work.get("item"), work.get("stage"), spec.get("cwd"))


def _end_run_marked(path, value, item, stage, cwd=None) -> None:
    """End the processes carrying factory_runner.RUN_ENV=`value`
    (factory_exec.end_left_behind, held to the work and temporary roots),
    and those in `cwd` by the folder rule when `cwd` is inside one of them,
    and write a left-behind-ended event when anything was ended or a
    problem met. Never raises."""
    try:
        roots = factory_workspace.confine_roots()
        folders = [cwd] if factory_exec.strictly_in(cwd, [os.fspath(r) for r in roots]) else []
        done = factory_exec.end_left_behind([f"{factory_runner.RUN_ENV}={value}"], folders,
                                            roots)
        if done["ended"] or done["problem"]:
            events.append(path, factory_workspace.LEFT_EVENT, item=item, stage=stage,
                          count=done["ended"], problem=done["problem"])
    except Exception as e:              # bookkeeping never decides a run
        print(f"factory: processes left behind could not be ended ({type(e).__name__})",
              file=sys.stderr)


def _begin(path, cfg, state, clock, work, now):
    """Everything between admission and the start of the work, for a model
    run and a stage done by code alike: the handler's prepare, the input
    file (and its copy), the settings file, the run record, run-started, and
    the callbacks the work is given. ((spec, on_start, on_heartbeat, now),
    None) when the work may start, else (None, the tick's result): a
    refusal, or a failed attempt found before any run. `now` is the work's
    start: taken again once a prepare has passed, so the time prepare took
    (a clone, set-up commands) never counts against the run's wall-clock
    limit. The run id and the run folder keep the admission time.

    A prepare can take minutes, so once it has passed, and before input is
    asked or anything of the run is written, three checks run again in this
    order: a noted SIGTERM ends the tick (_safe_point); the stop switch (the
    project's and the machine's, failing closed) refuses it as "stopped";
    a blackout window the run would now reach refuses it as "blackout".
    Either refusal removes the run folder and counts no attempt. So does a
    step of the operator's that was added meanwhile and comes before this
    build (factory_steps.held): they were told that the build waits. So does an
    item marked manual only meanwhile: it left the factory. Once the
    prepare has made the work folder no such step can be added any more."""
    spec = dict(work["spec"])
    settings_json = spec.pop("settingsJson", None)     # the runner gets its path instead
    agents_json = spec.pop("agentsJson", None)         # the same way: the runner gets a path
    spec["sessionId"] = factory_runner.new_session_id()
    is_item, is_job = work["kind"] == "item", work["kind"] == "job"
    code = work.get("code") is True
    _safe_point()                       # before prepare
    if is_item and "prepare" in work["handler"]:
        # After every admission check and inside the machine's run slot, before
        # input and before the run folder exists. A refusal is no attempt and
        # leaves the standing refusal as it was, so a repeated one is one line.
        refusal, why = _prepare(path, cfg, clock, work, now)
        if refusal is not None:
            # No run folder is left by a refusal. Nothing of the engine's is
            # in it yet, and a prepare should have removed what it made.
            shutil.rmtree(Path(work["resultPath"]).parent, ignore_errors=True)
            if refusal.check in TICK_WIDE_NOT_NOW:
                return None, _refuse(path, state, clock(), refusal.check, refusal.detail)
            raise _SetAside(refusal)    # _admit chooses again without this stage
        if why is None and not code and not os.path.isdir(spec["cwd"]):
            why = "prepare left no working directory"
        # Passed or failed, the stage's standing reason no longer holds its item.
        (state.get("notNow") or {}).pop(work["stage"], None)
        if why is not None:
            _admitted(state, work)
            _item_failed(path, cfg, work["stage"], work["item"], why, now, state)
            return None, {"outcome": "idle"}
        now = clock()
        # The checks after a passing prepare, in the order of the docstring.
        _safe_point()
        stop = store.stopped(path)
        if stop is None:
            # Admission's look ahead is stale after a long prepare: a window
            # the run would now reach refuses the tick, as admission would have.
            refused = _blackout(path, cfg, state, now, spec["timeoutSeconds"])
        else:
            refused = _refuse(path, state, now, "stopped", stop_summary(stop))
        if refused is not None:
            # A prepare may have written the run folder (a set-up command's
            # log); a refused tick leaves none. Nothing of the engine's is in
            # it yet.
            shutil.rmtree(Path(work["resultPath"]).parent, ignore_errors=True)
            return None, refused
        row = core.get_item(core.load(path), work["item"])
        if factory_steps.held(row) or core.is_manual(row):
            shutil.rmtree(Path(work["resultPath"]).parent, ignore_errors=True)
            return None, {"outcome": "idle"}
    _safe_point()                       # before the run starts: nothing of it is written yet
    _admitted(state, work)
    if is_item or is_job:
        # Asked only now, after every admission check, so a refused tick
        # stays cheap. Before the folder and the run record: an input that
        # fails is the item's (or the job's) failed attempt, with no run and
        # nothing left behind, and the tick ends here. So is an inputCopy
        # that is outside the run's working folder or cannot be written.
        payload, why = _prepared_input(path, cfg, work, now, state)
        copy_to = None
        if why is None and payload is not None and "inputCopy" in spec:
            copy_to, why = _input_copy_target(spec["inputCopy"], spec["cwd"])
        folder = Path(work["resultPath"]).parent
        if why is None:
            # Made only now, so a refused tick leaves no empty folder and no
            # input behind. An input, settings or roles file that cannot be
            # written fails the tick.
            folder.mkdir(parents=True, exist_ok=True)
            if payload is not None:
                store.write_json(folder / "input.json", payload)
                if copy_to is not None:
                    why = _write_input_copy(folder / "input.json", copy_to,
                                            Path(spec["cwd"]).resolve())
                    if why is not None:
                        shutil.rmtree(folder, ignore_errors=True)
        if why is not None:
            if is_job:
                _job_failed(path, cfg, state, work["stage"], work["handler"], why, now)
            else:
                _item_failed(path, cfg, work["stage"], work["item"], why, now, state)
            return None, {"outcome": "idle"}
        if settings_json is not None:
            store.write_json(folder / "settings.json", settings_json)
            spec["settings"] = str(folder / "settings.json")
        if agents_json is not None:
            store.write_json(folder / "agents.json", agents_json)
            spec["agentsFile"] = str(folder / "agents.json")
    state["run"] = {"id": work["runId"], "stage": work["stage"], "item": work["item"],
                    "startedAt": store.iso(now), "heartbeat": store.iso(now), "pid": None,
                    "timeoutSeconds": spec["timeoutSeconds"], "sessionId": spec["sessionId"],
                    "model": spec["model"], "capUsd": spec["maxBudgetUsd"]}
    if is_job:
        state["run"]["job"] = work["stage"]     # so _recover counts it against the job
    mark = (spec.get("extraEnv") or {}).get(factory_runner.RUN_ENV)
    if factory_exec.is_run_value(mark, work["runId"]):
        # So a tick's recovery ends what the run left by the same value and
        # working folder (_recover), never by the run id alone.
        state["run"]["mark"] = mark
        cwd = spec.get("cwd")
        state["run"]["cwd"] = os.fspath(cwd) if isinstance(cwd, (str, os.PathLike)) else None
    store.save_state(path, state)
    events.append(path, "run-started", now=now, run=work["runId"], stage=work["stage"],
                  item=work["item"], model=spec["model"], capUsd=spec["maxBudgetUsd"])

    def on_start(pid):
        state["run"]["pid"] = pid
        store.save_state(path, state)
        try:
            machine.note_run(path, pid, spec["sessionId"])
        except OSError:
            # The note is a second line of defence; failing to write it must
            # not end a run that has just started.
            pass
        _end_if_stopped(path, state, clock)

    last_read = [now]                   # the tick read Telegram just before

    def on_heartbeat():
        beat = clock()
        state["run"]["heartbeat"] = store.iso(beat)
        if (beat - last_read[0]).total_seconds() >= TELEGRAM_READ_SECONDS:
            last_read[0] = beat
            try:                        # a heartbeat must never end a run
                # Inside the runner's wait loop: its time, size and billing
                # checks must not wait long behind the socket. A fresh /stop
                # ends the read before the rest of its batch is handled.
                _telegram_read(path, cfg, state, beat, timeout=HEARTBEAT_READ_TIMEOUT,
                               end_on_stop=True)
            except Exception as e:
                print(f"factory: reading Telegram failed ({type(e).__name__})", file=sys.stderr)
        _end_if_stopped(path, state, clock)     # as soon as the read returns: a /stop ends the run
        _end_if_interrupted(cfg, state, clock, path)
        store.save_state(path, state)

    return (spec, on_start, on_heartbeat, now), None


class _CodeEnded(BaseException):
    """Raised by a code stage's callbacks once the stop switch is set or the
    run is interrupted. factory_exec.run ends the command's process group on
    any BaseException, so the command ends at once, whether or not `ps` can
    find its mark; and a BaseException goes through a handler's `except
    Exception`, so no further command starts."""


def _run_code(path, cfg, state, clock, work, now, spec, on_start, on_heartbeat) -> dict:
    """Do the work of a stage done by code: call its handler's run and judge
    what it returns as a run's result is judged. No hold, no suspect, no
    held-item count and no meter come from it: it used no model.

    The handler gets the shared callbacks wrapped: after each, a stop or an
    interruption raises _CodeEnded, and a noted SIGTERM raises Terminated,
    either of which ends the running command through factory_exec.run. A
    stop seen there is `stopped` even if the handler caught the exception
    and returned, or the switch was cleared since."""
    folder = Path(work["resultPath"]).parent
    folder.mkdir(parents=True, exist_ok=True)
    began = time.monotonic()
    stopped = []                        # the stop that ended it, once seen

    def end_if_due():
        # At every command start and heartbeat. Between two short commands no
        # heartbeat of the shared kind runs, so the wall clock and the
        # blackout are checked here too, and a SIGTERM the handler swallowed
        # is raised again.
        _safe_point()
        _end_if_interrupted(cfg, state, clock, path)   # saved when newly set
        stop = store.stopped(path)
        if stop is not None:
            stopped.append(stop_summary(stop))
            raise _CodeEnded()
        if state["run"].get("interrupted"):
            raise _CodeEnded()

    def code_start(pid):
        on_start(pid)
        end_if_due()

    def code_heartbeat():
        on_heartbeat()
        end_if_due()

    ctx = _context(path, cfg, work["data"], now, work["runId"])
    ctx.update(runDir=folder, mark=spec["sessionId"], on_start=code_start,
               on_heartbeat=code_heartbeat, deadline=began + spec["timeoutSeconds"])
    returned = failure = None
    entered = []                        # set once the handler's run is called
    try:                                # a copy: a handler is foreign code
        with _running():
            entered.append(True)
            returned = work["handler"]["run"](copy.deepcopy(work["row"]), cfg, ctx)
            _safe_point()               # a SIGTERM it swallowed and then returned
    except Terminated:
        # Its command's group was ended by factory_exec.run on the way out.
        _terminated(path, state, work, spec, clock(), bool(entered))
        raise
    except _CodeEnded:
        pass                            # judged below: stopped, or interrupted
    except factory_exec.TimedOut as e:
        failure = ("timeout", str(e) or "the stage passed its time limit")
    except Exception as e:
        failure = ("failed", f"run raised: {type(e).__name__}: {e}")
    finally:
        if state["run"] is not None:
            state["run"]["pid"] = None  # factory_exec.run ends and reaps each command
    finished = clock()
    if stopped:
        failure = ("stopped", stopped[0])
    outcome, error, stage_result = _judge_code(path, work, cfg, finished,
                                               state["run"].get("interrupted"), failure, returned)
    note = None
    if outcome not in ENDED_OUTCOMES:
        outcome, error, note = _settle(path, cfg, work, outcome, error, stage_result, finished)
    _finished_run(path, state, work, finished, model=None, outcome=outcome, error=error,
                  durationMs=int((time.monotonic() - began) * 1000), usage=None, costUsd=None,
                  capUsd=None, hold=None, denials=None)
    _announce(path, note, work["item"], work["stage"], finished, state)  # commit last: git is slow
    return {"outcome": "ran", "run": work["runId"], "stage": work["stage"],
            "item": work["item"], "result": outcome}


def _finished_run(path, state, work, finished, **fields) -> None:
    """Clear the run record, write run-finished (the work's run, stage and
    item, then `fields`), and save the state. The event comes before the
    save: a tick that dies in between leaves the record, and the recovery
    charges the run again. Both the ledger and the attempts err that way,
    never toward forgetting a run."""
    state["run"] = None
    _quiet_event(path, "run-finished", finished, run=work["runId"], stage=work["stage"],
                 item=work["item"], **fields)
    store.save_state(path, state)


def _terminated(path, state, work, spec, now, entered) -> None:
    """Record a run that SIGTERM ended (Terminated): interrupted, with nothing
    absorbed and nothing counted, the run record cleared, the state saved.
    Once the work was `entered` (the runner called) the cap is charged: the
    run may have started, and the ledger errs that way (a stage done by code
    has none). A SIGTERM noted before that, raised as the run's span opened,
    charges nothing: no run was started."""
    _finished_run(path, state, work, now, model=spec["model"], outcome="interrupted",
                  error=TERMINATED_REASON, durationMs=None, usage=None, costUsd=None,
                  capUsd=spec["maxBudgetUsd"] if entered else None, hold=None, denials=None)


def _announce_job(path, note, now, state=None) -> None:
    """The events and the commit of a job run, once the state is saved."""
    if note is None:
        return
    found, line = note
    for type_, fields in found:
        events.append(path, type_, now=now, **fields)
    if line:
        _commit(path, [line], state, now)


def _unexplained(done, outcome) -> bool:
    """A failed item run with nothing to say why: no result object, not a
    timeout, not cut short for size, and not a working directory that is gone
    (the one start failure that is surely the item's). An expired login can
    look like this, and must not cost the item an attempt; so can a start
    failure of another kind (startError "other"), which the probe then shows
    to be the item's (it starts) or the factory's (a `start` hold)."""
    result = done.get("result")
    return (outcome == "failed" and not (isinstance(result, dict) and result)
            and not done.get("timedOut") and not done.get("tooLarge")
            and done.get("startError") != "cwd")


def _judge_suspect(path, cfg, state, hold, now, model):
    """After the probe on `model`: settle the failure waiting in
    state["suspect"]. The probe passed on the suspect's own model: an ordinary
    failed attempt. It passed on another model (the probe of a hold with no
    model, say): the suspect's model is untested, so it keeps waiting, and the
    next probe runs on its model. The probe failed and set a hold, on whichever
    model: that explains it, and nothing is counted. It failed and no hold came
    (the governor failed): counted, the safe side. Returns (announce args or
    None, the attempt-dropped fields or None). The caller saves the state."""
    suspect = state.get("suspect")
    if not suspect:
        return None, None
    if state["probe"]["ok"] and _known_model(suspect.get("model")) not in (None, model):
        return None, None
    if state["probe"]["ok"] or hold is None:
        note = _settle(path, cfg, suspect, "failed", suspect.get("error") or "the run failed",
                       None, now)[2]
        state["heldItems"].pop(suspect["item"], None)
        state["suspect"] = None
        return (note, suspect["item"], suspect["stage"]), None
    state["suspect"] = None
    return None, {"item": suspect["item"], "stage": suspect["stage"], "hold": hold.get("kind")}


def _operator_held(state) -> bool:
    """Whether a hold no probe ends is in force (the probe cannot run under it)."""
    hold = state.get("hold")
    return isinstance(hold, dict) and hold.get("kind") not in governor.PROBE_HOLDS


def not_running(cfg, stopped, state, item_id) -> bool:
    """Whether nobody makes the mock page `item_id` waits for until somebody
    starts the factory again: it is stopped (`stopped` is store.stopped's
    answer), held by a hold no probe ends, or switched off. Switching it off
    ends no run, so not while the item's own is going: its result is still
    used."""
    run = state.get("run") or {}
    return (stopped is not None or _operator_held(state)
            or (not cfg["enabled"]
                and (run.get("item"), run.get("stage")) != (item_id, "wireframe")))


def _settle_stale_suspect(path, cfg, state, now) -> None:
    """A failure that waited SUSPECT_MAX_HOURS for the probe, or that waits
    while the probe is switched off, is counted now. Called after a tick that
    did not run the probe (whose verdict settles it, whatever its age) and
    was not switched off, stopped, in a blackout window or under a hold only
    the operator ends: while the factory may not run, the probe cannot run
    either, and the wait is not the failure's fault (SUSPECT_WAITS)."""
    suspect = state.get("suspect")
    if not suspect:
        return
    try:
        age = now - store.parse_iso(suspect.get("at"))
    except (TypeError, ValueError):
        age = None
    if cfg["probe"]["enabled"] and age is not None and age <= timedelta(hours=SUSPECT_MAX_HOURS):
        return
    note = _settle(path, cfg, suspect, "failed", suspect.get("error") or "the run failed",
                   None, now)[2]
    state["suspect"] = None
    store.save_state(path, state)
    _announce(path, note, suspect["item"], suspect["stage"], now, state)


def _end_if_stopped(path, state, clock) -> None:
    """If the stop switch is set, end the run now. A `stop` from another
    process can land before the pid was recorded; the tick knows the pid, so
    it honours the switch at its next start or heartbeat."""
    if store.stopped(path) is not None:
        _kill_run(state["run"], clock())


def _interruption(cfg, run, now):
    """Why a run must end now though it is nobody's fault, else None: its
    time limit (and WALL_GRACE_SECONDS) passed by the wall clock, which the
    runner's monotonic deadline misses while the computer sleeps; or a
    blackout window is open."""
    try:
        started = store.parse_iso(run["startedAt"])
        limit = timedelta(seconds=run["timeoutSeconds"] + WALL_GRACE_SECONDS)
    except (KeyError, TypeError, ValueError):
        started = None
    if started is not None and now - started > limit:
        return "its time limit passed while the computer slept"
    if windows.active(cfg["blackout"], now) is not None:
        return "a blackout window opened"
    return None


def _end_if_interrupted(cfg, state, clock, path=None) -> None:
    """On every heartbeat, after the stop check: end a run that must end
    (_interruption) and mark it, so _judge calls it interrupted, whether or
    not the recorded pid could be confirmed and signalled. Given `path`, a
    mark newly set is saved before the kill: a tick killed during the kill's
    grace leaves a record that _recover reads as interrupted, never as an
    attempt."""
    run = state["run"]
    now = clock()
    marked = run.get("interrupted")
    why = marked or _interruption(cfg, run, now)
    if why is None:
        return
    run["interrupted"] = why
    if path is not None and not marked:
        store.save_state(path, state)
    _kill_run(run, now)


def _judge(path, work, done, cfg, now, interrupted=None):
    """(outcome, error, stage_result) for a finished run. The outcome is one
    of ok, failed, timeout, stopped, interrupted, invalid-result. The model's
    own claim of success counts for nothing: only what it produced is
    checked. A run that returns while the stop switch is set is `stopped`,
    whatever it reported: it must never advance its item. Next, a run the
    heartbeat ended (`interrupted`, the run record's reason) is
    `interrupted`, the same way."""
    if store.stopped(path) is not None:
        return "stopped", done.get("error"), None
    if interrupted:
        return "interrupted", interrupted, None
    if done.get("timedOut"):
        return "timeout", done.get("error"), None
    if done.get("error"):
        return "failed", done["error"], None
    if work["kind"] == "probe":
        ok, why = probe_verdict(done)
        return ("ok", None, None) if ok else ("failed", why, None)
    kind = work["handler"].get("result")
    if kind == "structured":
        stage_result, why = _structured_result(done)
        if why is None:
            try:
                stage_result = factory_stages.without_fences(
                    stage_result, work["handler"].get("verbatim", ()))
            except RecursionError:
                why = "the structured result is nested too deeply"
    elif kind is None:
        stage_result, why = _result_file(work["resultPath"])
    else:
        stage_result, why = None, f"the handler names an unknown result kind: {kind!r}"
    if why is not None:
        return "invalid-result", why, None
    return _validated(path, work, cfg, now, stage_result, _denials(done), _stream_facts(done))


def _judge_code(path, work, cfg, now, interrupted, failure, returned):
    """(outcome, error, stage_result) for a stage done by code, in the order
    _judge keeps: the stop switch (set now, or `failure` is ("stopped",
    why): its callbacks saw it), an interruption, then `failure` (its run
    raised: ("timeout" or "failed", error)), then what it returned (an
    object, at most MAX_RESULT_BYTES as JSON), then validate."""
    if store.stopped(path) is not None or (failure is not None and failure[0] == "stopped"):
        return "stopped", failure[1] if failure else None, None
    if interrupted:
        return "interrupted", interrupted, None
    if failure is not None:
        return failure[0], failure[1], None
    if not isinstance(returned, dict):
        return "invalid-result", "run must return an object", None
    stage_result, why = _structured_result({"structured": returned})
    if why is not None:
        return "invalid-result", why, None
    return _validated(path, work, cfg, now, stage_result, None)


def _validated(path, work, cfg, now, stage_result, denials, stream=None):
    """(outcome, error, stage_result) once the handler's validate has looked
    at `stage_result`. An item handler with context gets it last, with the
    run's denied calls as "denials" (None for a stage done by code: none),
    and what the runner saw of sub-agents as "stream" (None for a stage done
    by code)."""
    try:
        args = (stage_result, work["row"])
        if work["kind"] == "item":
            args = _with_context(work["handler"], args, path, cfg, work["data"], now,
                                 work["runId"])
            if work["handler"].get("context") is True and denials is not None:
                args[-1]["denials"] = denials
            if work["handler"].get("context") is True and stream is not None:
                args[-1]["stream"] = stream
        problems = work["handler"]["validate"](*args)
    except Exception as e:
        return "invalid-result", f"validate raised: {type(e).__name__}: {e}", None
    if not (isinstance(problems, list) and all(isinstance(p, str) for p in problems)):
        return "invalid-result", "validate must return a list of problems", None
    if problems:
        return "invalid-result", "; ".join(problems), None
    return "ok", None, stage_result


def _result_file(result_path):
    """(result, None) from the run's result file, else (None, why). The read
    is bounded: a file past MAX_RESULT_BYTES is refused unread."""
    try:
        with open(result_path, "rb") as f:
            raw = f.read(MAX_RESULT_BYTES + 1)
    except FileNotFoundError:
        return None, "the run wrote no result file"
    except OSError as e:
        return None, f"the result file could not be read: {e}"
    if len(raw) > MAX_RESULT_BYTES:
        return None, f"the result file is over {MAX_RESULT_BYTES} bytes"
    try:
        result = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError) as e:   # deep nesting fits under the size limit
        return None, f"the result file could not be read as JSON: {e}"
    if not isinstance(result, dict):
        return None, "the result file must hold a JSON object"
    return result, None


def _structured_result(done):
    """(result, None) from the run's structured_output, else (None, why)."""
    result = done.get("structured")
    if result is None:
        return None, "the run returned no structured result"
    if not isinstance(result, dict):
        return None, "the structured result must be a JSON object"
    try:
        size = len(json.dumps(result, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    except (ValueError, TypeError, RecursionError):
        return None, "the structured result could not be measured as JSON"
    if size > MAX_RESULT_BYTES:
        return None, f"the structured result is over {MAX_RESULT_BYTES} bytes"
    return result, None


MAX_ROW_TEXT = 500      # lastError and parkedReason are committed with the row


def _cap(text: str) -> str:
    """`text` as it is stored on the row (lastError, parkedReason): every
    real absolute path cut to its last segment (a run's working folder, the
    temporary root, a home folder are nobody's business in a committed
    file), anything UTF-8 cannot encode (a lone surrogate) replaced by
    U+FFFD, so that the save cannot fail on it (re-review 3, Minor 11), then
    cut to MAX_ROW_TEXT."""
    text = store.plain_text(factory_git.cut_paths(str(text)))
    return text if len(text) <= MAX_ROW_TEXT else text[:MAX_ROW_TEXT] + "..."


def _parked(obj, stage, reason, now) -> dict:
    """The factory object `obj` parked from `stage` for `reason` (cut by
    _cap), as a new dict. The one place a parked object is built: a last
    failed attempt, a handler's park, and the merge step."""
    out = dict(obj)
    out.update(stage="parked", stageSince=store.iso(now), parkedFrom=stage,
               parkedReason=_cap(reason))
    return out


def _settle(path, cfg, work, outcome, error, stage_result, now):
    """Write what a finished run means for its item: the next stage, one more
    failed attempt, or parked (by its last failed attempt, or by a handler's
    answer). A run ended by the stop switch, or interrupted, changes nothing.
    `work` needs only "stage" and "item" unless the outcome is ok.

    `work["who"]` names what answered, for the error ("next" unless a
    shortcut did).

    Returns (outcome, error, note): the outcome that was applied (an ok run
    can turn into a failure here) and, when a row was written, the (event
    type, event fields, commit line, extra events) for `_announce`, else
    None. Writes the row only; the caller clears the run record, then
    announces."""
    if outcome in ENDED_OUTCOMES:
        return outcome, error, None
    stage, item_id = work["stage"], work["item"]
    named = asks.stage_name(stage)      # in the commit lines; the events keep the code name
    with core.write_lock(path):
        data = core.load(path)
        try:
            item = core.get_item(data, item_id)
        except core.BacklogError:
            return outcome, error, None           # removed while the run was going
        state = dict(item.get("factory") or {})
        if state.get("stage") != stage:
            return outcome, error, None           # the operator moved it meanwhile
        if outcome == "ok":
            try:
                # A copy: a handler that changed the row it was given would
                # otherwise change what is saved.
                answer = work["handler"]["next"](*_with_context(
                    work["handler"], (copy.deepcopy(item), stage_result),
                    path, cfg, data, now, work.get("runId")))
            except core.BacklogError as e:      # the handler's own words for the operator
                outcome, error = "invalid-result", " ".join(str(e).split())
            except Exception as e:
                outcome, error = "invalid-result", f"next raised: {type(e).__name__}: {e}"
            else:
                try:
                    target, record, edits, found, park = _read_answer(
                        answer, stage, work.get("who", "next"))
                except _BadAnswer as e:
                    outcome, error = "invalid-result", str(e)
        attempts = _attempts(state)
        if outcome == "ok":
            # Applied to a copy, so that a change the core refuses writes nothing.
            trial = copy.deepcopy(data)
            if park is None:
                after = _entered(state, target, record, now)
            else:   # the record keys first, then parked as a last failed attempt would be
                after = _parked(_merged(state, record), stage, park, now)
            try:
                if edits:
                    core.edit_item(trial, item_id, **edits)
                try:
                    core.set_factory(trial, item_id, after)
                except core.BacklogError:
                    # Perhaps only for want of room, and what earlier runs
                    # noticed must not cost this run's result.
                    after, shed = factory_noticed.shed(after)
                    if not shed:
                        raise
                    core.set_factory(trial, item_id, after)
                    found = list(found) + [("noticed", {"run": work.get("runId"), "from": stage,
                                                        "kept": 0, "dropped": shed})]
            except core.BacklogError as e:
                outcome = "invalid-result"
                error = "the handler's result was refused: " + " ".join(str(e).split())
            else:
                data = trial
                if park is None:
                    kind, extra, also = "stage-advanced", {"to": target}, found
                    line = f"factory: {item_id} {named} -> {asks.stage_name(target)}"
                else:
                    kind, extra, also = "item-parked", {"reason": after["parkedReason"]}, found
                    line = f"factory: {item_id} parked at {named}"
        if outcome != "ok":
            why, also = _cap(error or outcome), []
            attempts[stage] = attempts.get(stage, 0) + 1
            state["attempts"] = attempts
            state["lastError"] = why
            made = asks.run_name(stage, state)      # what failed, before the row moves on
            back = None
            if attempts[stage] >= cfg["maxAttempts"]:
                back = _gave_up(work, data, item, state, now)
                if back is None:
                    state = _parked(state, stage,
                                    f"{stage} failed {attempts[stage]} times: {why}", now)
            if back is None:
                written = _fitted_failure(data, item_id, state, stage, now)
            if back is not None:
                target, found = back
                kind, extra = "stage-failed", {"attempts": attempts[stage], "error": why}
                also = [("stage-advanced", {"stage": stage, "to": target})] + found
                line = f"factory: {item_id} {made} failed, back at {asks.stage_name(target)}"
            elif written["stage"] == "parked":
                kind, extra = "item-parked", {"reason": written["parkedReason"]}
                if written is not state:    # the row's text was replaced: the event keeps it
                    extra["error"] = store.one_line(why, EVENT_ERROR_MAX)
                line = f"factory: {item_id} parked at {named}"
            else:
                kind, extra = "stage-failed", {"attempts": attempts[stage], "error": why}
                line = f"factory: {item_id} {made} failed, will retry"
        core.save(path, data)
    return outcome, error, (kind, extra, line, also)


def _gave_up(work, data, item, state, now):
    """What a handler does with the last failed attempt of an item in place
    of parking it, or None: then the item is parked as ever. The handler's
    optional `gaveUp(item, now)` answers as its next does, with a stage, or
    None. `data` is written only when the answer can be applied: whatever is
    wrong with it, or raises, means parked. A run whose tick died is settled
    without its handler (_recover, a suspect), so the registry is asked."""
    handler = work.get("handler") or STAGES.get(work["stage"]) or {}
    if "gaveUp" not in handler:
        return None
    try:                            # a copy: a handler is foreign code
        answer = handler["gaveUp"](copy.deepcopy(item), now)
        if answer is None:
            return None
        target, record, edits, found, park = _read_answer(answer, work["stage"], "gaveUp")
        if edits or park is not None or target == "parked":     # parking says why, below
            return None
        core.set_factory(data, item["id"], _entered(state, target, record, now))
    except Exception:               # refused by core, too: set_factory then wrote nothing
        return None
    return target, found


# What a failed attempt writes when its own text does not fit the row's
# 64 KiB bound (core.FACTORY_MAX_BYTES): fixed and short. The event keeps the
# text, cut (stage-failed whole, item-parked to EVENT_ERROR_MAX on one line).
ROW_FULL_ERROR = "the row is at its size bound, so this failure's text was not kept"
ROW_FULL_PARK = ("the row is at its size bound: parked without its verification record, "
                 "so that the failure could be written")
ROW_FULL_TRIAGE = ("the row is at its size bound: parked with only its stage, its triage "
                   "record and its pull request, so that the failure could be written")
ROW_FULL_LEAST = ("the row is at its size bound: parked with only its stage and its pull "
                  "request, so that the failure could be written")
EVENT_ERROR_MAX = 1000
# What the last resort keeps: the stage's bookkeeping and the pull request;
# the rung before it keeps the triage record too (its door stays in force).
_ROW_FULL_KEPT = core.FACTORY_REQUIRED + ("lastError", "parkedFrom", "parkedReason",
                                          "selectedAt", "pr")


def _fitted_failure(data, item_id, state, stage, now) -> dict:
    """Write the failed attempt `state` to `data` and return what was
    written. When core refuses it (a row at the bound), lastError (and a
    parkedReason) become ROW_FULL_ERROR; when that is refused too, the item
    is parked with ROW_FULL_PARK and without its verify record (the bulkiest:
    kept outputs), then with only _ROW_FULL_KEPT and the triage record (its
    door, ROW_FULL_TRIAGE), and as a last resort with only _ROW_FULL_KEPT
    (ROW_FULL_LEAST). The attempt is counted in every case. Why: a refusal
    here left the run record in place, and every later tick failed in
    recovery, the queue behind the item included (re-review C-1)."""
    shorter = dict(state, lastError=ROW_FULL_ERROR)
    if shorter.get("stage") == "parked":
        shorter["parkedReason"] = ROW_FULL_ERROR
    lean = _parked({k: v for k, v in shorter.items() if k != "verify"}, stage,
                   ROW_FULL_PARK, now)
    door = dict({k: v for k, v in lean.items() if k in _ROW_FULL_KEPT + ("triage",)},
                parkedReason=ROW_FULL_TRIAGE)
    least = dict({k: v for k, v in lean.items() if k in _ROW_FULL_KEPT},
                 parkedReason=ROW_FULL_LEAST)
    for candidate in (state, shorter, lean, door):
        try:
            core.set_factory(data, item_id, candidate)
            return candidate
        except core.BacklogError:
            continue
    core.set_factory(data, item_id, least)
    return least


class _BadAnswer(Exception):
    """What a handler's next returned cannot be applied."""


MAX_HANDLER_EVENTS = 20     # the "events" of one answer, beside its "event"


ANSWER_KEYS = ("stage", "park", "factory", "edits", "event", "events")


def _read_answer(answer, stage, who="next"):
    """(target, record, edits, events, park) from what a handler's next (or
    its shortcut, `who`) returned: a stage name, or {"stage" or "park",
    "factory", "edits", "event", "events"}. `events` is the list of (type,
    fields) to write, "event" first. `park` is the reason to park the item
    (a non-empty string), and then `target` is None; else `park` is None.
    Raises _BadAnswer naming what is wrong; the core judges the values
    themselves when they are written."""
    record, edits, found, park = {}, {}, [], None
    if isinstance(answer, dict):
        unknown = [str(k) for k in answer if k not in ANSWER_KEYS]
        if unknown:
            raise _BadAnswer(f"{who} returned unknown key(s): " + ", ".join(unknown))
        if ("stage" in answer) == ("park" in answer):
            raise _BadAnswer(f"{who} must return exactly one of stage and park")
        if "park" in answer:
            park = answer["park"]
            if not (isinstance(park, str) and park.strip()):
                raise _BadAnswer(f"{who}'s park must be a reason (a non-empty string)")
        record = answer.get("factory", {})
        edits = answer.get("edits", {})
        if not isinstance(record, dict):
            raise _BadAnswer(f"{who}'s factory must be an object")
        refused = [str(k) for k in record if k not in HANDLER_KEYS]
        if refused:
            raise _BadAnswer(f"{who} may not set factory key(s): " + ", ".join(refused))
        if not isinstance(edits, dict):
            raise _BadAnswer(f"{who}'s edits must be an object")
        refused = [str(k) for k in edits if k not in HANDLER_EDITS]
        if refused:
            raise _BadAnswer(f"{who} may not edit: " + ", ".join(refused))
        for key, value in edits.items():
            wanted = list if key in ("dependencies", "artifacts", "your_steps") else str
            if not isinstance(value, wanted):
                raise _BadAnswer(f"{who}'s edit of {key} must be a "
                                 + ("list" if wanted is list else "string"))
        pairs = [answer["event"]] if "event" in answer else []
        if "events" in answer:
            more = answer["events"]
            if not (isinstance(more, list) and len(more) <= MAX_HANDLER_EVENTS):
                raise _BadAnswer(f"{who}'s events must be a list of at most "
                                 f"{MAX_HANDLER_EVENTS} [type, fields] pairs")
            pairs.extend(more)
        try:
            found = [factory_jobs.event_pair(pair, who) for pair in pairs]
        except factory_jobs.BadFinish as e:
            raise _BadAnswer(str(e)) from None
        try:    # also a copy, so the handler keeps no hold on what is written
            record, edits = json.loads(json.dumps([record, edits], allow_nan=False))
        except (TypeError, ValueError, RecursionError):
            raise _BadAnswer(f"{who} returned data that is not plain JSON") from None
        if park is not None:
            return None, record, edits, found, park
        target = answer.get("stage")
    else:
        target = answer
    if target not in core.FACTORY_STAGES:
        raise _BadAnswer(f"the handler named an unknown stage: {target!r}")
    if target == stage:
        raise _BadAnswer(f"{who} returned the item's own stage")
    return target, record, edits, found, None


def _attempts(state) -> dict:
    """The attempt counts of a factory object, a copy. A row can arrive with a
    pull: what is not a count of a stage is left out."""
    found = state.get("attempts")
    return ({k: v for k, v in found.items() if type(v) is int and v >= 0}
            if isinstance(found, dict) else {})


def _entered(state, target, record, now):
    """The factory object after a successful move to `target`: the old one,
    less what belonged to the stage left, with the target's attempt count
    reset and the handler's record keys merged in (None removes one)."""
    out = {k: v for k, v in state.items() if k not in STAGE_KEYS}
    attempts = _attempts(out)
    if target in attempts:
        attempts[target] = 0
    out.update(stage=target, stageSince=store.iso(now), attempts=attempts)
    return _merged(out, record)


def _merged(obj, record) -> dict:
    """`obj` with a handler's record keys merged in (None removes one)."""
    out = dict(obj)
    for key, value in record.items():
        if value is None:
            out.pop(key, None)
        else:
            out[key] = value
    return out


def _announce(path, note, item_id, stage, now, state=None) -> None:
    """The events and the commit for a row `_settle` has written: its own,
    then the handler's extra event, with the item's id added."""
    if note is None:
        return
    kind, extra, line, also = note
    events.append(path, kind, now=now, item=item_id, stage=stage, **extra)
    for type_, fields in also:
        events.append(path, type_, now=now, **dict(fields, item=item_id))
    _commit(path, [line], state, now)


TELEGRAM_READ_SECONDS = 60         # a run's heartbeat reads Telegram at most this often
TELEGRAM_BATCH = 100               # what one getUpdates gives at most (Telegram's default limit)
TICK_READS_MAX = 10                # a tick reads again while a read handled a full batch
HEARTBEAT_READ_TIMEOUT = 3         # seconds the heartbeat's read waits on the socket
TELEGRAM_QUIET = ("busy", "not-set-up")     # read results that are no failure


def _forget_reader_error(factory_telegram) -> None:
    """After the tick's own clean read: the reader job's standing read
    error is no longer true (and with no job running, nothing else would
    clear it). Never raises."""
    try:
        if factory_telegram.load_reader_state().get("readerError") is not None:
            factory_telegram.update_reader_state(lambda s: s.update(readerError=None))
    except Exception:                   # bookkeeping never fails a tick
        pass


def _telegram_read(path, cfg, state, now, timeout=None, end_on_stop=False, reads=1) -> None:
    """Read Telegram (factory_telegram.read_once, with the socket's
    `timeout` when given; `end_on_stop` ends the read at a fresh /stop, for
    the heartbeat) when notify.telegram is on; with it off the client is
    neither imported nor called. Once, or again while a read handled a full
    batch (TELEGRAM_BATCH), up to `reads` times: the tick's read reaches a
    /stop behind a hundred other updates; the heartbeat keeps its one.
    Nothing of the read reaches the tick's or the run's outcome. Another reader holding the lock, or no bot set up, is
    silent; any other error, a read that raised included (named by its type,
    never its text), is one notify-failed event when the reason changes,
    kept in state["notified"]["readError"]. A clean read clears it, and so
    do those two (another reader is working, or there is nothing to read):
    an old error must not stay for ever. A clean read also clears the reader
    job's readerError (_forget_reader_error). Never raises. The caller holds
    no write lock: a press may save the backlog."""
    if (cfg.get("notify") or {}).get("telegram") != "on":
        return
    try:
        import factory_telegram
        for _ in range(max(1, reads)):
            found = factory_telegram.read_once(now, timeout=timeout, end_on_stop=end_on_stop)
            error = found.get("error") if isinstance(found, dict) else "other"
            if error is not None or found.get("stopped") or not (
                    isinstance(found.get("handled"), int)
                    and found["handled"] >= TELEGRAM_BATCH):
                break
    except Exception as e:              # a read never fails a tick; the text may hold anything
        error = type(e).__name__
    notified = state.get("notified")
    if error is None:
        _forget_reader_error(factory_telegram)
    if error is None or error in TELEGRAM_QUIET:
        if isinstance(notified, dict) and notified.get("readError") is not None:
            notified["readError"] = None
        return
    reason = f"reading Telegram: {error}"
    if not isinstance(notified, dict):
        notified = state["notified"] = {"decisions": {}, "alerts": {}}
    if notified.get("readError") != reason:
        notified["readError"] = reason
        _quiet_event(path, "notify-failed", now, reason=reason)


def _telegram_send(path, cfg, state, now) -> None:
    """The tick's last step: factory_notify.send_step, which says on
    Telegram what should have been said and records it in
    state["notified"]. Nothing of it reaches the tick's outcome: any
    exception becomes notify.failed (one notify-failed event when the reason
    changes, which names only the exception's type). Never raises."""
    try:
        notify.send_step(path, cfg, state, now)
    except Exception as e:              # the text may hold anything
        try:
            notify.failed(path, state, now, f"sending failed ({type(e).__name__})")
        except Exception as again:      # bookkeeping: never the tick's failure
            print(f"factory: sending to Telegram failed ({type(e).__name__}, then "
                  f"{type(again).__name__})", file=sys.stderr)


def _commit(path: Path, lines: list, state=None, now=None) -> dict:
    """Commit the launcher's row changes the way the editor commits its own:
    by explicit path, only the owned files, never pushed. A no-op outside a
    git work tree. Returns the committer's status.

    With the tick's `state`, a commit git refused (a hook that exits 1,
    signing that needs a terminal, another git process) is recorded there as
    commitFailed, for status, doctor and the tab, with one commit-failed
    event when the reason changes; the next commit that succeeds clears it.
    Neither ever fails the tick: the rows are right on disk either way."""
    import gitsync
    import prioritize
    committer = gitsync.Committer(path.parent, prioritize.owned_paths(path))
    for line in lines:
        committer.note(line)
    committer.close()
    done = committer.status()
    if state is not None:
        _note_commit(path, state, done, now or store.now_utc())
    return done


def _forget_commit_failure(path, state) -> None:
    """Clear state["commitFailed"] once no owned path has a change left to
    commit: the operator committed by hand, or a later commit took the
    changes. Once per tick, before work is chosen. Never raises; a tree that
    cannot be read (pending() is None) clears nothing."""
    if not state.get("commitFailed"):
        return
    try:
        import gitsync
        import prioritize
        pending = gitsync.Committer(path.parent, prioritize.owned_paths(path)).pending()
    except Exception:               # bookkeeping: never the tick's failure
        return
    if pending is False:
        state["commitFailed"] = None


def _note_commit(path, state, done, now) -> None:
    """Record what a launcher commit came to in state["commitFailed"]."""
    if done.get("state") == "clean":
        state["commitFailed"] = None
        return
    if done.get("state") != "held":
        return                          # off: not a git work tree, nothing to commit
    reason = str(done.get("reason") or "git refused the commit")
    previous = state.get("commitFailed") or {}
    same = previous.get("reason") == reason
    # `since` is when this run of failures began: it changes only with the
    # reason, so a hook that keeps refusing is one Telegram alert, not one
    # per commit. A record written before `since` existed starts at its `at`.
    since = (previous.get("since") or previous.get("at")) if same else None
    state["commitFailed"] = {"at": store.iso(now), "since": since or store.iso(now),
                             "reason": reason}
    if not same:
        _quiet_event(path, "commit-failed", now, reason=reason)


def _is_the_run(pid, session_id) -> bool:
    """True only when `pid` leads its own process group and its command line
    carries this run's `--session-id`. Any doubt means no."""
    if not isinstance(pid, int) or isinstance(pid, bool) or not 0 < pid <= 2**31 - 1:
        return False
    if not isinstance(session_id, str) or not session_id:
        return False
    if compat.WINDOWS:                  # the run's job is there while it is, by its name
        import win_process
        return win_process.alive(session_id)
    try:
        if os.getpgid(pid) != pid:
            return False
        out = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True,
                             text=True, timeout=10, check=True).stdout
    except (OSError, OverflowError, ValueError, subprocess.SubprocessError):
        return False
    return re.search(r"--session-id " + re.escape(session_id) + r"(\s|$)", out) is not None


def _kill_run(run, now: datetime) -> bool:
    """End the run's process group, if the recorded pid is still the run (its
    session id is on the command line). SIGTERM, then SIGKILL after the grace.
    A pid that is anything else is never signalled."""
    if not isinstance(run, dict):
        return False
    pid, session_id = run.get("pid"), run.get("sessionId")
    if not _is_the_run(pid, session_id):
        return False
    if compat.WINDOWS:
        import win_process
        return win_process.end(session_id)
    try:
        os.killpg(pid, signal.SIGTERM)
    except OSError:
        return False
    deadline = time.monotonic() + KILL_GRACE_SECONDS
    while time.monotonic() < deadline:
        if not _is_the_run(pid, session_id):
            break
        time.sleep(0.1)
    # The group id cannot be reused while the group exists, so a final SIGKILL
    # reaches any member that ignored SIGTERM, and nothing else.
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    return True


def _recover(path, cfg, state, now, jobs) -> None:
    """A run still recorded while a new tick holds the lock was left by a tick
    that died. End it and say so. An item's run is a failed attempt of the
    item; a job's (state["run"]["job"]) one failed attempt of the job today,
    unless it started on an earlier UTC day, or a heartbeat had marked it
    interrupted: then nothing is counted. `jobs` holds what is switched on:
    a job that is not is told nothing when it gives up."""
    run = state.get("run")
    if not run:
        state["run"] = None
        return
    killed = _kill_run(run, now)
    info = run if isinstance(run, dict) else {}
    if factory_exec.is_run_value(info.get("mark"), info.get("id")) \
            and factory_exec.RUN_VALUE.fullmatch(info["mark"]):
        # What the dead tick's run left (a build's commands carry its value)
        # is ended before the run is charged, by that value and in its
        # working folder (inside a root only). A record without one (an
        # older plugin's, or a run that carried none) ends nothing.
        _end_run_marked(path, info["mark"], info.get("item"), info.get("stage"),
                        info.get("cwd") if isinstance(info.get("cwd"), str) else None)
    # A heartbeat marked it interrupted, and the tick died before judging it:
    # never an attempt, as it would not have been one.
    interrupted = info.get("interrupted") if isinstance(info.get("interrupted"), str) else None
    events.append(path, "run-abandoned", now=now, run=info.get("id"),
                  stage=info.get("stage"), item=info.get("item"), killed=killed,
                  model=info.get("model"), capUsd=info.get("capUsd"),  # the ledger charges the cap
                  interrupted=interrupted)
    item, stage, job = info.get("item"), info.get("stage"), info.get("job")
    note = gave_up = None
    if interrupted:
        pass                            # the row and the day's job record are left alone
    elif isinstance(item, str) and item and isinstance(stage, str) and stage:
        # Not wrapped, by design: if settling raises, the run record stays and
        # the next tick tries again, so the attempt is never lost. A row at
        # its size bound does not raise: _fitted_failure writes a shorter one.
        note = _settle(path, cfg, {"stage": stage, "item": item},
                       "failed", "the launcher died during the run", None, now)[2]
    elif isinstance(job, str) and job and not _earlier_day(info.get("startedAt"), now):
        # A run from an earlier UTC day is not today's attempt: dropped,
        # with the run-abandoned event above.
        gave_up = factory_jobs.failed(cfg, state, job, "the launcher died during the run", now)
        gave_up = factory_jobs.give_up(path, cfg, jobs.get(job), gave_up, now)
    state["run"] = None
    store.save_state(path, state)
    _announce(path, note, item, stage, now, state)
    _announce_job(path, ([gave_up] if gave_up else [], None), now, state)


def _earlier_day(at, now) -> bool:
    """True when the time `at` (a run record's startedAt) falls on a UTC day
    before now's. A time that cannot be read is not earlier."""
    try:
        return store.parse_iso(at).date() < now.astimezone(timezone.utc).date()
    except (TypeError, ValueError):
        return False


def _upkeep(path, cfg, state, now) -> None:
    """Once a day: roll, compress and purge the event log, drop old run
    folders, trim launchd's log, forget held counts of items that left the
    factory, and forget the remembered grooms of closed or deleted items."""
    today = store.iso(now)[:10]
    if state.get("lastUpkeepDay") == today:
        return
    state["lastUpkeepDay"] = today
    log = cfg["log"]
    try:
        done = events.upkeep(path, log["compressAfterMonths"],
                             log["deleteAfterMonths"], now=now)
    except OSError as e:
        events.append(path, "upkeep-failed", now=now, error=str(e))
        done = []
    for action, name in done:
        events.append(path, "log-" + action, now=now, file=name)
    cutoff = now.timestamp() - RUN_DIR_DAYS * 86400
    try:
        runs = store.runs_dir(path)
        if runs.is_dir():
            for entry in runs.iterdir():
                try:
                    if entry.is_dir() and entry.stat().st_mtime < cutoff:
                        shutil.rmtree(entry)
                except OSError as e:
                    events.append(path, "upkeep-failed", now=now, error=str(e))
    except OSError as e:
        events.append(path, "upkeep-failed", now=now, error=str(e))
    try:
        if not compat.WINDOWS:          # there the launcher does, while nothing writes
            _trim(store.launchd_log_path(path))
    except OSError as e:
        events.append(path, "upkeep-failed", now=now, error=str(e))
    if state.get("heldItems"):
        try:
            present = {item["id"] for item in core.load(path)["items"] if item.get("factory")}
        except (core.BacklogError, OSError) as e:
            events.append(path, "upkeep-failed", now=now, error=str(e))
        else:
            # A job's count (JOB_KEY) is no item's: kept.
            state["heldItems"] = {k: v for k, v in state["heldItems"].items()
                                  if k in present or k.startswith(JOB_KEY)}
    if store.groomed_path(path).exists():
        try:
            intake.forget_closed(path, core.load(path))
        except (core.BacklogError, OSError) as e:
            events.append(path, "upkeep-failed", now=now, error=str(e))


def _trim(log_path: Path) -> None:
    """Keep the tail of launchd's log. A missing log is fine; any other
    failure raises, for the caller to report."""
    try:
        if log_path.stat().st_size <= LAUNCHD_LOG_MAX:
            return
    except FileNotFoundError:
        return
    log_path.write_bytes(log_path.read_bytes()[-LAUNCHD_LOG_KEEP:])


# ------------------------------------------------- the operator's actions ----

def stop(backlog_path, by: str, now: datetime | None = None) -> dict:
    """Set the stop switch and end the current run. Nothing starts again
    until resume().

    `killed: False` with a run recorded means the run's process was not found
    yet (its pid is not recorded). The tick ends it at its next start or
    heartbeat check, and never advances its item."""
    path = Path(backlog_path).resolve()
    now = now or store.now_utc()
    store.set_stop(path, by, now)
    run = store.load_state(path).get("run")
    killed = bool(run) and _kill_run(run, now)
    events.append(path, "stopped", now=now, by=by, killed=killed)
    return {"stopped": True, "killed": killed}


def stop_summary(stop: dict) -> str:
    """How a stop reads in `factory status` and in the tick's refusal."""
    text = f"stopped by {store.one_line(stop.get('by'))}"
    if stop.get("everywhere"):
        text += " (the stop applies to every factory on this computer)"
    return text


def failed_past_a_run(state: dict) -> bool:
    """True when the last tick failed and the run record it left is one no
    tick waits on: its heartbeat (or a missing one) is before the last
    tick's start. A live run's heartbeat is after its own tick's start. Why:
    a tick that failed in recovery keeps the dead run's record, and status
    said "running" while every tick failed (re-review C-1). The tab's
    factoryHealth applies the same rule."""
    run = state.get("run")
    if not run or state.get("lastOutcome") != "error":
        return False
    try:
        last = store.parse_iso(state.get("lastTick"))
    except (TypeError, ValueError):
        return False
    try:
        return store.parse_iso(run.get("heartbeat")) < last
    except (AttributeError, TypeError, ValueError):
        return True


def resume(backlog_path, by: str, now: datetime | None = None) -> dict:
    """Clear the stop switch, the stop for every factory on this computer,
    and a hold that only the operator can end, or a probe hold raised on a
    model (_operator_clears).

    `cleared` says a stop was cleared, either one; `everywhere` says the stop
    for every factory was set and is now cleared. A stop file that cannot be
    removed raises BacklogError naming its path (the project's own stop is
    cleared first).

    The hold is in the state, which a running tick writes back when it ends,
    so it is cleared only under the tick lock. The lock is asked for only
    when the state, read first without it, holds such a hold. `busy: True`
    means a tick kept the lock throughout and the hold could not be cleared.
    `hold` is the hold that was cleared, else None. `overdue` is how many
    decisions the next tick will settle at their deadline (mode on and the
    factory switched on; else 0),
    counted before anything is cleared. Never takes the backlog's write lock."""
    path = Path(backlog_path).resolve()
    now = now or store.now_utc()
    overdue = _overdue_on(path, now)
    cleared = store.clear_stop(path)
    try:
        everywhere = store.clear_machine_stop()
    except core.BacklogError:
        if cleared:
            events.append(path, "resumed", now=now, by=by, everywhere=False)
        raise
    if cleared or everywhere:
        events.append(path, "resumed", now=now, by=by, everywhere=everywhere)
    hold, busy = None, False
    if _operator_clears(store.load_state(path).get("hold")):    # reads only; creates nothing
        busy = True
        for attempt in range(RESUME_LOCK_TRIES):
            with store.tick_lock(path) as held:
                if held:
                    busy = False
                    hold = _clear_operator_hold(path, by, now)
                    break
            if attempt < RESUME_LOCK_TRIES - 1:
                time.sleep(RESUME_LOCK_PAUSE)
    return {"stopped": False, "cleared": cleared or everywhere,
            "holdCleared": hold is not None, "busy": busy, "hold": hold, "overdue": overdue,
            "everywhere": everywhere}


def _overdue_on(path, now) -> int:
    """The decisions the next tick settles at their deadline: the overdue
    count in mode on with the factory switched on, else 0. A config or backlog that cannot be read is 0:
    resume must still clear the stop switch. Reads only."""
    try:
        cfg = store.load_config(path)
        if not cfg.get("enabled") or store.stage_mode(cfg, "questions") != "on":
            return 0                    # a switched-off factory's next tick applies nothing
        return decisions.overdue(core.load(path), now, cfg)
    except (core.BacklogError, OSError):
        return 0


def _operator_clears(hold) -> bool:
    """Whether resume clears this hold: any kind a probe does not end. That is
    api-billing, overage, connectors, unverified and model, and also a kind
    nothing knows (a hand edit), which nothing else would ever clear. Also a
    probe hold raised on a model (held_model): a refused model may never
    answer its probe."""
    return isinstance(hold, dict) and (hold.get("kind") not in governor.PROBE_HOLDS
                                       or held_model(hold) is not None)


def _clear_operator_hold(path, by: str, now):
    """Clear a hold that resume clears (_operator_clears), read again under
    the tick lock, which the caller holds. The hold that was cleared, else None."""
    state = store.load_state(path)
    hold = state.get("hold")
    if not _operator_clears(hold):
        return None
    state["hold"] = None
    # Nothing is charged for a hold the operator ended, and nothing counts toward it.
    _forget_held(state, _held_key(hold.get("item"), hold.get("stage")))
    store.save_state(path, state)
    events.append(path, "hold-cleared", now=now, kind=hold["kind"], by=by)
    return hold


def set_stage(backlog_path, item_id: str, stage: str, now: datetime | None = None) -> dict:
    """Put an item at a stage: entering the factory, moving it, or unparking
    it. Attempt counts start again. The record (what the stages found) is
    kept; what belonged to the stage left, the review and the operator's
    concern are cleared, and at a stage before build the records of the
    build that will be redone (_staged). An item with no decision record
    sheds the brief's Decisions and Assumptions sections
    (intake.shed_sections). Its work folder is left to the next tick's
    sweep. An item marked manual only is refused. Returns the item."""
    path = Path(backlog_path).resolve()
    now = now or store.now_utc()
    with core.write_lock(path):
        data = core.load(path)
        row = core.get_item(data, item_id)
        if core.is_manual(row):
            raise core.BacklogError(f"{item_id} is marked manual only, so the factory leaves it "
                                    "alone. To let the factory build it, clear the mark first: "
                                    f"backlog.py edit {shlex.quote(str(path))} {item_id} "
                                    "--no-manual")
        old = row.get("factory") or {}
        core.set_factory(data, item_id, _staged(old, stage, now))
        intake.shed_sections(data, item_id)
        item = core.get_item(data, item_id)
        core.save(path, data)
    events.append(path, "stage-set", now=now, item=item_id, stage=stage)
    return item


REBUILT_KEYS = ("build", "verify", "reviewed", "rework")    # cleared before a build is redone


def _before_build(stage) -> bool:
    return (stage in core.FACTORY_STAGES
            and core.FACTORY_STAGES.index(stage) < core.FACTORY_STAGES.index("build"))


def _staged(old: dict, stage: str, now) -> dict:
    """The factory object of an item the operator puts at `stage`: the
    record kept, what belonged to the stage left, the review, the concern,
    confirmedAt and retried cleared, the deadline of every open decision cleared,
    every attempt count started again. At a stage before build the build,
    verify, reviewed and rework records and a drawing's approval go too (pr
    stays, and so do the drawing and its notes). set_stage, the
    review's send-back and the reopening of a done item all use it."""
    # confirmedAt goes too: a confirmation belongs to the stay it was given
    # in, so an item put back at decide waits for Continue again.
    state = {k: v for k, v in old.items()
             if k not in STAGE_KEYS + ("concern", "confirmedAt", "retried")}
    # A stage before build means the build will be done again: its records
    # go (settled while planning, 23). pr stays, so the rebuild goes back
    # onto its own pull request.
    if _before_build(stage):
        state = {k: v for k, v in state.items() if k not in REBUILT_KEYS}
        # So does the operator's approval of a drawing: it was given for a
        # build that will not happen now. The drawing and the notes stay.
        if isinstance(state.get("wireframe"), dict):
            state["wireframe"] = factory_wireframe.unapproved(state["wireframe"])
    # Put at the review by hand, it is to be read again: a review that was
    # kept for a new base (factory_build._carried) would be taken once more.
    if isinstance(state.get("reviewed"), dict) and "carried" in state["reviewed"]:
        state["reviewed"] = {k: v for k, v in state["reviewed"].items() if k != "carried"}
    # A mock page that was not made is asked for again or not at all: an item
    # put at the drawing's stage by hand is drawn again.
    if isinstance(state.get("wireframe"), dict):
        state["wireframe"] = factory_wireframe.unasked(state["wireframe"])
    # So does a deadline: a default is applied only in the stay the screen
    # raised it in (decisions._takes_defaults), and with the deadline gone
    # Telegram, `factory decisions` and the tab all say the decision waits.
    if isinstance(state.get("decisions"), list):
        state["decisions"] = [
            dict(d, deadline=None)
            if isinstance(d, dict) and "answer" not in d and d.get("deadline") is not None
            else d
            for d in state["decisions"]]
    state.update(stage=stage, stageSince=store.iso(now), attempts={})
    return state


def leave(backlog_path, item_id: str, now: datetime | None = None) -> dict:
    """Take an item out of the factory: its whole factory record goes (an
    item out of the factory carries none). Its groom and triage records are
    remembered first, so a later selection finds them. Nothing is deleted
    or closed: a pull request still open on GitHub, or a branch pushed with
    none, stays there for the operator, and the line and a pr-left event
    {item, number, url, branch} say so. The work folder goes with the next
    tick's sweep; the local factory/ branch stays. Returns {"item" (the row),
    "line", "left" (intake.left_on_github, or None)}."""
    path = Path(backlog_path).resolve()
    now = now or store.now_utc()
    with core.write_lock(path):
        data = core.load(path)
        item = core.get_item(data, item_id)
        if not item.get("factory"):
            # Not in the factory: nothing to change.
            return {"item": item, "line": f"{item_id} is not in the factory", "left": None}
        gone = intake.left_on_github(item["factory"])
        intake.remember(path, item, now)
        item = core.set_factory(data, item_id, None)
        core.save(path, data)
    events.append(path, "left", now=now, item=item_id)
    line = f"{item_id}: left the factory"
    if gone is not None:
        events.append(path, "pr-left", now=now, item=item_id, **gone)
        line += ". " + intake.left_words(gone)
    return {"item": item, "line": line, "left": gone}


# ------------------------------------------------------------- status ----

STATUS_LOG_START = datetime(1970, 1, 1, tzinfo=timezone.utc)   # the shares read every live
STATUS_LOG_END = datetime(9999, 1, 1, tzinfo=timezone.utc)     # month of the event log


def board_entry(item: dict) -> dict:
    """An item in the factory as status() shows it on the board: its id,
    name, status (a closed item stays on the board until a tick takes it
    off), priority, stage times, attempts, last error, why it was parked,
    and every record key it carries but `noticed`, which the ask's detail
    says in words. `factoryProposed` is there, and true, only for
    one the factory proposed itself, which the operator merges whatever its route.
    factory_notify builds its board with this too."""
    state = item["factory"]
    entry = {
        "id": item.get("id"), "name": item.get("name"), "status": item.get("status"),
        "priority": item.get("priority"),
        "stageSince": state.get("stageSince"), "attempts": state.get("attempts", {}),
        "lastError": state.get("lastError"), "parkedFrom": state.get("parkedFrom"),
        "parkedReason": state.get("parkedReason")}
    if factory_noticed.proposed(item):
        entry["factoryProposed"] = True
    if factory_steps.held(item):
        entry["held"] = True
    entry.update({k: state[k] for k in core.FACTORY_RECORD_KEYS
                  if k in state and k not in core.NOTICED_RECORD_KEYS})
    return entry


TELEGRAM_TEXT_MAX = 300           # an error text in status()["telegram"]


def telegram_status(cfg: dict, state: dict, now, home=None) -> dict:
    """status()["telegram"], the one source of the command line's
    `telegram:` line and the tab's: {"on", "setUp", "bot", "error",
    "readError", "readerError", "refused", "readAt", "readerInstalled",
    "silent"}. `on` is this project's notify.telegram; with it off nothing
    else is read and the client is not imported. `bot` is the bot's
    username; `error` and `readError` this project's last send and read
    errors; `readerError` the reader job's standing read error (only while
    its plist is installed; launchctl is not asked); `refused` how many
    sends Telegram refuses; `readAt` when a read last completed; `silent`
    (factory_telegram.reader_silence) the minutes with no read, "never", or
    None, judged only with a bot set up. No token, no chat, sender or bot
    id. Every text is one line."""
    out = {"on": (cfg.get("notify") or {}).get("telegram") == "on", "setUp": False,
           "bot": None, "error": None, "readError": None, "readerError": None, "refused": 0,
           "readAt": None, "readerInstalled": False, "silent": None}
    if not out["on"]:
        return out
    import factory_install
    import factory_telegram
    secret = factory_telegram.load_secret()
    notified = state.get("notified") if isinstance(state.get("notified"), dict) else {}
    refused = notified.get("refused")
    out["refused"] = len(refused) if isinstance(refused, dict) else 0
    for key in ("error", "readError"):
        if isinstance(notified.get(key), str):
            out[key] = store.one_line(notified[key], TELEGRAM_TEXT_MAX) or None
    error = factory_install.reader_error(home)     # None while no reader job is installed
    out["readerError"] = (store.one_line(error[1], TELEGRAM_TEXT_MAX) or None) if error else None
    out["readerInstalled"] = factory_install.reader_installed(home)
    out["readAt"] = store.one_line(factory_telegram.load_reader_state().get("readAt"),
                                   32) or None
    if secret is not None:
        out.update(setUp=True, bot=store.one_line(secret.get("botUsername")) or None)
        out["silent"] = factory_telegram.reader_silence(cfg, state, now,
                                                        out["readerInstalled"])
    return out


def _repeat_target(item: dict, data: dict):
    """What `asks.card` is told of the item a repeat names: {"id", "name",
    "status"} from the backlog, False when it holds no such item, None for a
    row that is no repeat or names none."""
    groom = item["factory"].get("groom")
    if not isinstance(groom, dict) or groom.get("verdict") != "merge":
        return None
    pending = groom.get("pending")
    named = pending.get("duplicateOf") if isinstance(pending, dict) else None
    if not isinstance(named, str) or not named:
        return None
    for other in data["items"]:
        if other.get("id") == named:
            return {key: other.get(key) for key in ("id", "name", "status")}
    return False


def status(backlog_path, now: datetime | None = None) -> dict:
    """Everything the Factory tab and `factory status` show. Reads only.

    `buildsNote` is the sentence for a project that builds on a computer that
    may not (Windows), else None, and `jobName` is what this computer calls the job that ticks.
    A board entry at decide, questions, screen, wireframe or build carries
    `stale`: the reason its groom may be out of date (intake.stale), or None.
    The git this needs is at most one HEAD read for the whole board, under one
    short deadline.
    An entry with a review record carries `ask`, the words of its card
    (asks.card).
    An entry with an open decision or an assumption carries `questionsAsk`:
    what the operator is asked and told, in words (asks.decision_card).
    An entry with a drawing carries `drawingAsk`: the drawing's card
    (asks.drawing_card), whatever can be done with it now.
    `review` is the two shares of settled reviews (intake.shares).
    `decisions` is {mode, open, overdue, shares}: the questions mode, the
    open decisions and those past their deadline on items at decide, and
    the two shares of the operator's answers (decisions.shares).
    `note` is the weekly note in ready-made words (factory_note.shown).
    `drawings` is {waiting, paused, pausedText}: how many drawings wait for
    the operator, the items that wait for one to be made while drawings are
    switched off, and the sentence on each of those (_drawings).
    `noticed` is {open, text}: how many open items the factory proposed
    itself, and that in words, None with none (asks.noticed_open).
    `steps` is what only the operator can do and can do now, on every item of
    the backlog, in the factory or not (factory_steps.listed). An entry at
    build whose build waits for such a step carries `held`, true.
    `precedents` is every precedent, newest first, at most 500; when the
    file cannot be read it is [] and `precedentsError` says why.
    `telegram` is telegram_status: Telegram as this project sees it.
    `stopped` names the project's own stop first; `stoppedEverywhere` is the
    stop for every factory on this computer ({"at", "by"}, or None), so the
    tab and `factory status` can say it while the project's own hides it.
    `notNow` is state["notNow"]: {stage: {"check", "detail", "since",
    "seen", "item", "unchecked"}} for each stage whose prepare said not now;
    `unchecked` says no prepare has given the reason for NOT_NOW_STALE_TICKS
    tick intervals (seen, else since, older than that), so the tab and the
    command line read one answer.
    `state` is state.json less the run record's `cwd` (the run's working
    folder, under the work root), which only the tick's recovery reads.
    `prs` is factory_merge.pulls: every item at merge. `main` is {"sync"
    (git.sync), "behind" (state["mainBehind"], None while git.sync is off:
    nothing brings main up to date then, so it is no warning), "unpushed"
    (commits of local main outside the backlog's folder the remote lacks,
    factory_git.unpushed_outside; None while build is off or when git
    cannot tell)}. `mergeError` is state["mergeError"]. `counts` is
    {"waiting", "inFlight", "limit", "inFlightLimit"}: the two counts of
    the selection and their limits; inFlightLimit is None while build is
    off, when only the limit applies (intake.two_limits).

    All the git status() reads (the board's HEAD and main's count) keeps
    to one deadline of about UNPUSHED_SECONDS, so a git that hangs costs
    that and no more. Call it outside every lock: the server's routes and
    the command line do.

    Nothing returned holds a real absolute path (a run's working folder,
    the temporary root, a home folder): every text of the state, the day's
    jobs, the not-now records, the events, Telegram, the pull requests, main
    and the board's lastError, parkedReason and execution records passes
    through factory_git.cut_paths. A drawing and its card pass through
    factory_git.cut_local_paths, which leaves the product's own addresses
    whole. `alerts` is asks.standing of all this: every standing state in
    ready-made words, for the tab and the command line alike. The config is
    returned as it is: it is the operator's own, and the tab saves it
    back."""
    path = Path(backlog_path).resolve()
    now = now or store.now_utc()
    cfg = store.load_config(path)
    deadline = time.monotonic() + UNPUSHED_SECONDS     # main's git, read last, keeps to it
    hit = windows.active(cfg["blackout"], now)
    upcoming = windows.next_start(cfg["blackout"], now)
    try:
        data = core.load(path)
    except core.BacklogError:
        data = {"items": []}
    root = factory_stages.project_root(path)
    git = intake.StaleGit(root)
    on = factory_stages.switched_on(cfg, factory_stages.STAGES)
    board: dict = {}
    # Read once: a stop set or cleared meanwhile must not leave `stopped`,
    # `stoppedEverywhere` and the cards' sentences saying different things.
    # store.stopped reads the computer's stop too, unless the project has its own.
    stopped = store.stopped(path)
    if stopped is not None and stopped.get("everywhere") is True:
        everywhere = {k: v for k, v in stopped.items() if k != "everywhere"}
    else:
        everywhere = store.machine_stopped() if stopped is not None else None
    halted = not cfg["enabled"] or stopped is not None
    state = store.load_state(path)
    for item in data["items"]:
        obj = item.get("factory")
        if not obj:
            continue
        entry = _shown_entry(board_entry(item), root)
        if store.merge_level(cfg) != "kinds":
            entry.pop("factoryProposed", None)      # its risk decides, as for any item
            entry["mergeBy"] = "you" if factory_risk.chose_to_merge(item) else "risk"
        if store.factory_settles(cfg, "questions"):
            entry["answersItself"] = True           # "ask me first" would ask nobody
        if obj["stage"] in intake.WAITING_STAGES:
            entry["stale"] = intake.stale(item, cfg, data, root, now, git=git)
        if obj["stage"] == "decide":
            # The door a split or merge would carry, for its card (no triage record
            # there), and whether its Accept can carry every door: the accept's own plan.
            try:
                plan = intake.one_click_plan(item, cfg)
            except (TypeError, ValueError, AttributeError, KeyError):
                plan = None             # the status is for looking: never fails on a row
            if plan:
                entry["oneClickDoor"] = plan["door"]
                entry["oneClickDoorCarried"] = plan["refusal"] is None
                if plan["refusal"]:
                    entry["oneClickDoorNote"] = plan["refusal"]
            review_card = asks.card(item, plan, entry["stale"], _repeat_target(item, data),
                                    held=store.merge_level(cfg) == "kinds")
            if review_card is not None:
                entry["ask"] = review_card
        card = _questions_ask(item, cfg, now, halted)
        if card:
            entry["questionsAsk"] = card
        drawn = _drawing_ask(item, root, cfg, path, not_running(cfg, stopped, state, item["id"]))
        if drawn:
            entry["drawingAsk"] = drawn
        board.setdefault(obj["stage"], []).append(entry)
    try:
        found = events.span(path, STATUS_LOG_START, STATUS_LOG_END)
    except OSError:
        found = []                  # the status is for looking: it must still be returned
    shown, shown_error = decisions.shown_precedents(path)
    try:
        figures = governor.budget(path, cfg["governor"], machine.read_meter(), now)
    except (OSError, core.BacklogError):
        figures = None              # the status is for looking: it must still be returned
    shown_state = dict(state)
    if isinstance(state.get("run"), dict):
        # The run's working folder stays in state.json (_recover needs it)
        # and out of what is shown: a path under the work root is no one's
        # business on a screen or in a pasted status.
        shown_state["run"] = {k: v for k, v in state["run"].items() if k != "cwd"}
    out = {
        "now": store.iso(now),
        "buildsNote": store.builds_note(cfg),
        "jobName": "scheduled task" if compat.WINDOWS else "launchd job",
        "config": cfg,
        "budget": figures,
        "state": shown_state,
        "daily": state["daily"],
        "notNow": {stage: dict(record, unchecked=_unchecked(record, cfg, now))
                   for stage, record in (state["notNow"] or {}).items()
                   if isinstance(record, dict)},
        "stopped": stopped,
        "stoppedEverywhere": everywhere,
        "blackout": {"active": hit is not None,
                     "until": store.iso(hit[1]) if hit else None,
                     "next": store.iso(upcoming) if upcoming else None},
        "board": board,
        "review": intake.shares(found),
        "decisions": {
            "mode": store.stage_mode(cfg, "questions"),
            "settledBy": "factory" if store.factory_settles(cfg) else "operator",
            "open": sum(len(decisions.open_ones(item["factory"])) for item in data["items"]
                        if (item.get("factory") or {}).get("stage") == "decide"),
            "overdue": decisions.overdue(data, now, cfg),
            "shares": decisions.shares(found)},
        "drawings": _drawings(board, cfg),
        "noticed": {"open": factory_noticed.open_count(data),
                    "text": asks.noticed_open(data, cfg)},
        "steps": factory_steps.listed(data),
        "note": factory_note.shown(path, cfg, data, state, now,
                                   not not_running(cfg, stopped, state, None)),
        "precedents": shown,
        "telegram": telegram_status(cfg, state, now),
        "recent": events.recent(path, 50),
        "days": events.days(path, 14, now=now),
        "prs": factory_merge.pulls(data, cfg),
        "main": _main_status(path, cfg, state, deadline),
        "mergeError": state.get("mergeError"),
        "deploy": factory_deploy.shown(state, cfg, path),
        "counts": {"waiting": intake.waiting(data, cfg, on),
                   "inFlight": intake.in_flight(data, cfg, on),
                   "limit": cfg["stages"]["select"]["limit"],
                   "inFlightLimit": (cfg["stages"]["select"]["inFlight"]
                                     if intake.two_limits(cfg) else None)},
    }
    if shown_error is not None:
        out["precedentsError"] = shown_error
    for key in SHOWN_WITHOUT_PATHS:
        if key in out:
            out[key] = _no_paths(out[key])
    # Last: the texts it reads have their paths cut, but for a parked item's name.
    out["alerts"] = _no_paths(asks.standing(out))
    return out


# What status() passes through factory_git.cut_paths: every key but the
# config (the operator's own), the board (done per entry, _shown_entry, so
# the decision texts the tab sends back stay as they are) and the figures.
SHOWN_WITHOUT_PATHS = ("state", "daily", "notNow", "recent", "telegram", "precedentsError",
                       "prs", "main", "mergeError", "deploy", "note")
SHOWN_ENTRY_KEYS = ("lastError", "parkedReason") + core.EXECUTION_RECORD_KEYS
UNPUSHED_SECONDS = 2            # what status() gives git to count unpushed commits


def _no_paths(value, cut=factory_git.cut_paths):
    """`value` with every text in it, at any depth, passed through `cut`:
    every real absolute path cut to its last segment."""
    if isinstance(value, str):
        return cut(value)
    if isinstance(value, list):
        return [_no_paths(v, cut) for v in value]
    if isinstance(value, dict):
        return {k: _no_paths(v, cut) for k, v in value.items()}
    return value


def _no_local_paths(value, root):
    """`value` with only the paths on this computer cut from its texts
    (factory_git.cut_local_paths): what is shown of a drawing."""
    return _no_paths(value, lambda text: factory_git.cut_local_paths(text, root))


def _questions_ask(item: dict, cfg: dict, now, halted: bool):
    """The card of an item's open decisions and assumptions
    (asks.decision_card), or None. Neither function raises on a row of any
    shape; should one, the status is for looking and goes on without it."""
    try:
        said = {d["id"]: decisions.waits_text(item, d, cfg, now, "", halted)
                for d in decisions.open_ones(item["factory"]) if isinstance(d.get("id"), str)}
        return asks.decision_card(item, said)
    except (TypeError, ValueError, AttributeError, KeyError):
        return None


def _drawing_ask(item: dict, root, cfg: dict, path, idle=False):
    """The card of an item's drawing (asks.drawing_card, with what there is to
    say of its mock page: factory_wireframe.mock_shown) with the paths on
    this computer cut from its texts, as from the entry's record, or None
    without a drawing. `idle` is what not_running answers. The board's
    `drawingAsk`, and what `factory drawing` prints. As with _questions_ask, a
    row of any shape leaves the status standing."""
    try:
        return _no_local_paths(asks.drawing_card(
            item, factory_wireframe.item_state(item),
            *factory_wireframe.mock_shown(item, cfg, path, idle)), root)
    except (TypeError, ValueError, AttributeError, KeyError):
        return None


def _drawings(board: dict, cfg: dict) -> dict:
    """status()["drawings"]: how many drawings wait for the operator, and the
    items that wait for one, or for a mock page of one, to be made while
    drawings are switched off, with the sentence on each
    (factory_wireframe.paused_text). A closed item is in neither."""
    paused = [] if store.drawings_on(cfg) else [
        entry for entry in board.get("wireframe") or []
        if entry.get("status") not in decisions.CLOSED]
    return {"waiting": sum(1 for entry in board.get("decide") or []
                           if (entry.get("drawingAsk") or {}).get("state") == "waits"),
            "paused": [entry.get("id") for entry in paused],
            "pausedText": [factory_wireframe.paused_text(
                entry.get("id"), mock=factory_wireframe.mock_asked(entry)) for entry in paused]}


def _shown_entry(entry: dict, root) -> dict:
    """A board entry with the paths cut from its free texts: lastError,
    parkedReason and the execution records (a command's output, a rework's
    evidence, what a build run wrote in its working folder). From the drawing
    only the paths on this computer are cut."""
    return {k: _no_paths(v) if k in SHOWN_ENTRY_KEYS
            else _no_local_paths(v, root) if k in core.DRAWING_RECORD_KEYS else v
            for k, v in entry.items()}


def _unchecked(record: dict, cfg: dict, now) -> bool:
    """Whether no prepare has given a not-now reason for NOT_NOW_STALE_TICKS
    tick intervals: its `seen` (else its `since`) is older than that. False
    when the record has no time to judge by."""
    since, seen = record.get("since"), record.get("seen")
    if not isinstance(since, str):
        return False
    seen = seen if isinstance(seen, str) else since
    try:
        age = now - store.parse_iso(seen)
    except (TypeError, ValueError):
        return False
    return age > timedelta(minutes=NOT_NOW_STALE_TICKS * cfg["tickMinutes"])


def _main_status(path: Path, cfg: dict, state: dict, deadline=None) -> dict:
    """status()["main"]. Reads git only while build is not off, and never
    past `deadline` (time.monotonic; by default UNPUSHED_SECONDS from now):
    every git call gets what is left, and nothing left is None. Its callers
    call status() outside every lock. Any failure is None, never an error."""
    git = cfg["git"]
    unpushed = None
    if store.stage_mode(cfg, "build") != "off":
        root = factory_stages.project_root(path)
        left = (deadline if deadline is not None
                else time.monotonic() + UNPUSHED_SECONDS) - time.monotonic()
        try:
            folder = path.parent.relative_to(root).as_posix()
            if left > 0:
                unpushed = factory_git.unpushed_outside(root, git["remote"], git["branch"],
                                                        folder, timeout=left)
        except (ValueError, OSError, factory_git.GitError):
            unpushed = None
    return {"sync": git["sync"],
            "behind": state.get("mainBehind") if git["sync"] != "off" else None,
            "unpushed": unpushed}
