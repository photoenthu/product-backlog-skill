# skills/new-product-backlog/scripts/factory_runner.py
"""Start one headless Claude Code run and report what happened. Pure stdlib.
Knows nothing about the backlog: the launcher hands it a spec and gets a
result. Tests replace this whole function with a fake.

Checked against Claude Code 2.1.327 on 2026-12-14:
  claude -p <prompt> --output-format json prints ONE object:
    {"type": "result", "subtype": "success", "is_error": false, "result": "<text>",
     "total_cost_usd": 0.01, "num_turns": 1, "session_id": "...",
     "credential_expires_at": "2027-01-08T12:06:03.698Z",
     "modelUsage": {"<model id>": {"inputTokens": n, "outputTokens": n,
        "cacheReadInputTokens": n, "cacheCreationInputTokens": n, "costUSD": x, ...}}}
  modelUsage includes sub-agents. stdin must be closed, or the CLI waits 3 s.

Three things here keep a run on the subscription and under control:
  - the environment is rebuilt from a short allow-list, so ANTHROPIC_API_KEY
    (which would switch the run to API billing) and project secrets never
    reach it;
  - --bare is never passed: it cannot use the subscription login;
  - --permission-prompts none: nothing waits for a person who is not there.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import time
import uuid
from pathlib import Path

import factory_store as store

ENV_KEEP = ("HOME", "PATH", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE",
            "TMPDIR", "TERM", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CONFIG_DIR")
KILL_GRACE = 10.0     # seconds between SIGTERM and SIGKILL
_FALLBACK_BINARIES = (".local/bin/claude",)
_SYSTEM_BINARIES = ("/opt/homebrew/bin/claude", "/usr/local/bin/claude")


def scrubbed_env(environ=None) -> dict:
    """Only the variables a run needs. Everything else is dropped."""
    environ = os.environ if environ is None else environ
    return {k: environ[k] for k in ENV_KEEP if k in environ}


def find_binary():
    """The claude executable, or None. launchd's PATH is short, so the usual
    install locations are checked too."""
    found = shutil.which("claude")
    if found:
        return found
    candidates = [Path.home() / rel for rel in _FALLBACK_BINARIES]
    candidates += [Path(p) for p in _SYSTEM_BINARIES]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return None


def new_session_id() -> str:
    return str(uuid.uuid4())


def build_argv(spec: dict) -> list:
    argv = [spec.get("binary") or find_binary() or "claude",
            "-p", spec["prompt"],
            "--output-format", "json",
            "--model", spec["model"],
            "--max-turns", str(spec["maxTurns"]),
            "--max-budget-usd", str(spec["maxBudgetUsd"]),
            "--permission-mode", spec.get("permissionMode", "manual"),
            "--permission-prompts", "none",
            "--session-id", spec["sessionId"]]
    if "tools" in spec:
        argv += ["--tools", spec["tools"]]
    if spec.get("settings"):
        argv += ["--settings", str(spec["settings"])]
    return argv


def parse_result(stdout: str):
    """(result, error). The result is the CLI's final JSON object."""
    text = (stdout or "").strip()
    if not text:
        return None, "claude printed no result"
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        return None, "claude's output was not JSON"
    if not isinstance(obj, dict) or obj.get("type") != "result":
        return None, "claude's output was not a result object"
    return obj, None


def usage(result) -> dict:
    """{model: {inputTokens, outputTokens, cacheReadInputTokens,
    cacheCreationInputTokens, costUSD}} from a result, sub-agents included."""
    out = {}
    models = (result or {}).get("modelUsage") or {}
    for model, used in models.items():
        if isinstance(used, dict):
            out[model] = {k: used.get(k) or 0 for k in store.USAGE_KEYS}
    return out


def _tail(text: str) -> str:
    return (text or "").strip()[-500:]


def _kill(proc):
    """End the run's whole process group. Returns what it had printed."""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        return proc.communicate(timeout=KILL_GRACE)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        return proc.communicate()


def run(spec: dict, on_start=None, on_heartbeat=None, heartbeat_seconds: float = 30.0) -> dict:
    """Run one headless session to its end or its time limit. Never raises
    for a run that fails; the error is in the returned dict."""
    started = time.monotonic()

    def done(exit_code, timed_out, result, error, stderr):
        return {"exitCode": exit_code, "timedOut": timed_out,
                "durationMs": int((time.monotonic() - started) * 1000),
                "result": result, "error": error, "stderr": _tail(stderr)}

    try:
        proc = subprocess.Popen(
            build_argv(spec), cwd=str(spec["cwd"]), env=scrubbed_env(spec.get("env")),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, start_new_session=True)   # its own group, so it can be ended whole
    except OSError as e:
        return done(None, False, None, f"could not start claude: {e}", "")
    if on_start is not None:
        on_start(proc.pid)

    deadline = started + float(spec["timeoutSeconds"])
    while True:
        wait = max(0.0, min(heartbeat_seconds, deadline - time.monotonic()))
        try:
            out, err = proc.communicate(timeout=wait)
            break
        except subprocess.TimeoutExpired:
            if time.monotonic() >= deadline:
                out, err = _kill(proc)
                return done(proc.returncode, True, None,
                            f"timed out after {spec['timeoutSeconds']}s", err)
            if on_heartbeat is not None:
                on_heartbeat()

    result, error = parse_result(out)
    if result is not None and (proc.returncode != 0 or result.get("is_error")):
        error = f"run failed: {result.get('subtype') or 'exit ' + str(proc.returncode)}"
    elif result is None and proc.returncode != 0:
        error = f"claude exited {proc.returncode}: {_tail(err) or error}"
    return done(proc.returncode, False, result, error, err)
