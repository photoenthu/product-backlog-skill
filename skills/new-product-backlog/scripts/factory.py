# skills/new-product-backlog/scripts/factory.py
"""The backlog factory's launcher. Pure stdlib. No model is called from here
except through the `runner` it is handed, so every decision below is plain
code that a test can drive with a fake.

`tick()` is one pass, started by launchd every few minutes:
  1. take the project's tick lock, or leave if another tick holds it
  2. close a run that a dead tick left behind; do the day's upkeep
  3. refuse if the factory is switched off or stopped
  4. find work: the daily login probe, else the next item whose stage has a
     handler
  5. refuse if a blackout window is open, or would open during the run
  6. start the run, wait for it, judge its result, write what changed

Most ticks find nothing to do and use no tokens.
"""
from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import time
from datetime import datetime
from pathlib import Path

import factory_events as events
import factory_runner
import factory_store as store
import factory_windows as windows

PROBE_PROMPT = "Reply with exactly: OK"
RUN_DIR_DAYS = 7                # a run's result folder is kept this long
LAUNCHD_LOG_MAX = 1_000_000     # bytes; past this the job's log is trimmed
LAUNCHD_LOG_KEEP = 200_000      # bytes kept after a trim
KILL_GRACE_SECONDS = 5          # SIGTERM to SIGKILL, when ending an orphaned run

STAGES: dict = {}
"""Stage name -> handler. Empty in this release; each later sub-project
registers the stages it builds. A handler is a dict of three callables:

  "spec":     (item: dict, cfg: dict, result_path: Path) -> dict
              The run to start: prompt, model, maxTurns, maxBudgetUsd and
              timeoutSeconds, plus optional cwd, tools, settings and
              permissionMode (see factory_runner). The prompt must tell the
              skill to write its result as JSON to result_path.
  "validate": (result: dict) -> list[str]
              Problems with that result. Empty means it is acceptable.
  "next":     (item: dict, result: dict) -> str
              The stage the item moves to.
"""


def probe_spec(backlog_path, cfg: dict) -> dict:
    """The daily login probe: the cheapest possible run, with no tools."""
    probe = cfg["probe"]
    return {"prompt": PROBE_PROMPT, "model": probe["model"], "maxTurns": 1,
            "maxBudgetUsd": probe["maxBudgetUsd"], "timeoutSeconds": probe["timeoutSeconds"],
            "cwd": str(store.ensure_dir(backlog_path)), "tools": ""}


def tick(backlog_path, runner=None, now: datetime | None = None,
         stages: dict | None = None) -> dict:
    """One launcher pass. See the module docstring. `now` fixes the clock."""
    path = Path(backlog_path).resolve()
    runner = runner or factory_runner.run
    clock = (lambda: now) if now is not None else store.now_utc
    stages = STAGES if stages is None else stages
    with store.tick_lock(path) as held:
        if not held:
            return {"outcome": "locked"}
        cfg = store.load_config(path)
        state = store.load_state(path)
        state["lastTick"] = store.iso(clock())
        result = {"outcome": "error"}
        try:
            result = _tick(path, cfg, state, runner, clock, stages)
        finally:
            state["lastOutcome"] = result["outcome"]
            store.save_state(path, state)
        return result


def _tick(path, cfg, state, runner, clock, stages) -> dict:
    now = clock()
    _recover(path, cfg, state, now)
    _upkeep(path, cfg, state, now)
    now = clock()                       # recovery and upkeep can take a while
    if not cfg["enabled"]:
        return _refuse(path, state, now, "disabled", "the factory is switched off")
    stop = store.stopped(path)
    if stop is not None:
        return _refuse(path, state, now, "stopped", f"stopped by {stop['by']}")
    work = _next_work(path, cfg, state, now, stages)
    if work is None:
        state["refused"] = None
        return {"outcome": "idle"}
    block = windows.blocks(cfg["blackout"], now, work["spec"]["timeoutSeconds"])
    if block is not None:
        if block["reason"] == "inside":
            detail = "in a blackout window until " + store.iso(block["until"])
        else:
            detail = "a blackout window opens at " + store.iso(block["startsAt"])
        return _refuse(path, state, now, "blackout", detail)
    state["refused"] = None
    return _run(path, cfg, state, runner, clock, work, now)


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


def _next_work(path, cfg, state, now, stages):
    """The probe when it is due. (Task 8 adds: else the next ready item.)"""
    if cfg["probe"]["enabled"] and state.get("lastProbeDay") != store.iso(now)[:10]:
        return {"kind": "probe", "stage": "probe", "item": None,
                "runId": _run_id(now, "probe", None), "spec": probe_spec(path, cfg)}
    return None


def _run(path, cfg, state, runner, clock, work, now) -> dict:
    spec = dict(work["spec"])
    spec["sessionId"] = factory_runner.new_session_id()
    state["run"] = {"id": work["runId"], "stage": work["stage"], "item": work["item"],
                    "startedAt": store.iso(now), "heartbeat": store.iso(now), "pid": None,
                    "timeoutSeconds": spec["timeoutSeconds"], "sessionId": spec["sessionId"]}
    store.save_state(path, state)
    events.append(path, "run-started", now=now, run=work["runId"], stage=work["stage"],
                  item=work["item"], model=spec["model"])

    def on_start(pid):
        state["run"]["pid"] = pid
        store.save_state(path, state)

    def on_heartbeat():
        state["run"]["heartbeat"] = store.iso(clock())
        store.save_state(path, state)

    try:
        done = runner(spec, on_start=on_start, on_heartbeat=on_heartbeat)
    finally:
        state["run"]["pid"] = None      # the runner has ended and reaped the group
    finished = clock()
    outcome, error, stage_result = _judge(path, work, done)
    result = done.get("result") or {}
    events.append(path, "run-finished", now=finished, run=work["runId"], stage=work["stage"],
                  item=work["item"], model=spec["model"], outcome=outcome, error=error,
                  durationMs=done.get("durationMs"),
                  usage=factory_runner.usage(result) or None,
                  costUsd=result.get("total_cost_usd"))
    state["run"] = None
    if work["kind"] == "probe" and outcome != "stopped":
        state["lastProbeDay"] = store.iso(now)[:10]
        state["probe"] = {"at": store.iso(finished), "ok": outcome == "ok", "error": error,
                          "credentialExpiresAt": result.get("credential_expires_at")}
    return {"outcome": "ran", "run": work["runId"], "stage": work["stage"],
            "item": work["item"], "result": outcome}


def _judge(path, work, done):
    """(outcome, error, stage_result) for a finished run. The outcome is one
    of ok, failed, timeout, stopped, invalid-result. The model's own claim of
    success counts for nothing: only what it produced is checked."""
    if done.get("timedOut"):
        return "timeout", done.get("error"), None
    if done.get("error"):
        # A run ended by the stop switch dies with an error; that is not a failure.
        return ("stopped" if store.stopped(path) else "failed"), done["error"], None
    answer = str((done.get("result") or {}).get("result") or "").strip()
    if answer != "OK":
        return "failed", "the probe did not answer OK", None
    return "ok", None, None


def _is_the_run(pid, session_id) -> bool:
    """True only when `pid` leads its own process group and its command line
    carries this run's `--session-id`. Any doubt means no."""
    if not isinstance(pid, int) or isinstance(pid, bool) or not 0 < pid <= 2**31 - 1:
        return False
    if not isinstance(session_id, str) or not session_id:
        return False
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


def _recover(path, cfg, state, now) -> None:
    """A run still recorded while a new tick holds the lock was left by a tick
    that died. End it and say so."""
    run = state.get("run")
    if not run:
        state["run"] = None
        return
    killed = _kill_run(run, now)
    info = run if isinstance(run, dict) else {}
    events.append(path, "run-abandoned", now=now, run=info.get("id"),
                  stage=info.get("stage"), item=info.get("item"), killed=killed)
    state["run"] = None


def _upkeep(path, cfg, state, now) -> None:
    """Once a day: roll, compress and purge the event log, drop old run
    folders, trim launchd's log."""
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
        _trim(store.launchd_log_path(path))
    except OSError as e:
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
