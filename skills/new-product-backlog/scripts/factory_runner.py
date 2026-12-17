# skills/new-product-backlog/scripts/factory_runner.py
"""Start one headless Claude Code run and report what happened. Pure stdlib.
Knows nothing about the backlog: the launcher hands it a spec and gets a
result. Tests replace the function `run` with a fake.

Checked against Claude Code 2.1.327 on 2026-12-14 and 2026-12-15:
  claude -p <prompt> --output-format stream-json --verbose prints one JSON object
  per line. The ones read here:
    {"type": "system", "subtype": "init", "apiKeySource": "none",
     "mcp_servers": [{"name": "...", "status": "connected"}], ...}
    {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed",
     "rateLimitType": "seven_day", "resetsAt": 1797746400, "isUsingOverage": false,
     "overageStatus": "rejected",
     "unifiedWindows": {"seven_day": {"utilization": 0.12, "resetsAt": 1797746400,
                                      "status": "allowed"}}}}
    {"type": "result", "subtype": "success", "is_error": false, "result": "<text>",
     "total_cost_usd": 0.01, "num_turns": 1, "session_id": "...",
     "credential_expires_at": "2027-01-08T12:06:03.698Z",
     "modelUsage": {"<model id>": {"inputTokens": n, "outputTokens": n,
        "cacheReadInputTokens": n, "cacheCreationInputTokens": n, "costUSD": x, ...}}}
  apiKeySource is "none" on the subscription login. utilization is a fraction of
  the window; resetsAt is epoch seconds. --output-format json carries no meter.
  modelUsage includes sub-agents. stdin must be closed, or the CLI waits 3 s.
  Measured size of a lean run: the "OK" probe used 3,705 tokens with
  `--setting-sources project --strict-mcp-config --mcp-config '{"mcpServers":{}}'`,
  against 58,984 cached + 17,922 written tokens when the operator's whole set-up
  (67 tools, 85 skills, 39 plugins, a hook, three connectors) was loaded.
  --disable-slash-commands also removes the built-in skills.

Three things here keep a run on the subscription and under control:
  - the environment is rebuilt from a short allow-list, so ANTHROPIC_API_KEY
    (which would switch the run to API billing) and project secrets never
    reach it, and claude.ai connectors are switched off
    (ENABLE_CLAUDEAI_MCP_SERVERS=false);
  - --bare is never passed: it cannot use the subscription login;
  - --permission-prompts none: nothing waits for a person who is not there.
A run also starts lean: only project settings, no MCP servers beyond the ones the
spec names, optionally no skills and only the plugin directories the spec lists.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
import uuid
from decimal import Decimal
from pathlib import Path

import factory_store as store

ENV_KEEP = ("HOME", "PATH", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE",
            "TMPDIR", "TERM", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CONFIG_DIR")
# Tests set this (to anything non-empty) before they import the factory. While it
# is set, `run` starts nothing unless the spec names the binary, so a test that
# forgets to pass a fake cannot start a paid run with the real claude.
NO_REAL_RUNS_ENV = "BACKLOG_FACTORY_NO_REAL_RUNS"
MAX_OUTPUT_BYTES = 200 * 1024 * 1024   # a run whose output passes this is killed
MAX_LINE_BYTES = 1024 * 1024           # a longer line is skipped, never held
POLL_SECONDS = 2.0                     # how often the stream is read
KILL_GRACE = 10.0     # seconds between SIGTERM and SIGKILL
_FALLBACK_BINARIES = (".local/bin/claude",)
_SYSTEM_BINARIES = ("/opt/homebrew/bin/claude", "/usr/local/bin/claude")


def scrubbed_env(environ=None) -> dict:
    """Only the variables a run needs. Everything else is dropped."""
    environ = os.environ if environ is None else environ
    env = {k: environ[k] for k in ENV_KEEP if k in environ}
    env["ENABLE_CLAUDEAI_MCP_SERVERS"] = "false"   # no claude.ai connectors
    return env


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
            "--output-format", "stream-json", "--verbose",
            "--model", spec["model"],
            "--max-turns", str(spec["maxTurns"]),
            "--max-budget-usd", _plain_decimal(spec["maxBudgetUsd"]),
            "--permission-mode", spec.get("permissionMode", "manual"),
            "--permission-prompts", "none",
            "--session-id", spec["sessionId"],
            "--setting-sources", "project",
            "--strict-mcp-config",
            "--mcp-config", spec.get("mcpConfig") or '{"mcpServers":{}}']
    if spec.get("noSkills"):
        argv += ["--disable-slash-commands"]
    for plugin_dir in spec.get("pluginDirs") or []:
        argv += ["--plugin-dir", str(plugin_dir)]
    if "tools" in spec:
        argv += ["--tools", spec["tools"]]
    if spec.get("settings"):
        argv += ["--settings", str(spec["settings"])]
    return argv


class StreamReader:
    """Reads the CLI's stream-json output from a growing file, by its own offset,
    and keeps only what the launcher needs."""

    def __init__(self):
        self.api_key_source = None
        self.mcp_servers = None      # names, or None before the init line
        self.first_meter = None
        self.meter = None
        self.result = None
        self._offset = 0
        self._partial = b""
        self._skipping = False       # inside a line that passed MAX_LINE_BYTES

    def feed(self, f) -> None:
        """Read what has been appended to `f` since the last call. Complete
        lines only; a partial last line waits for the next call."""
        fd = f.fileno()
        while True:
            chunk = os.pread(fd, 256 * 1024, self._offset)
            if not chunk:
                return
            self._offset += len(chunk)
            while chunk:
                newline = chunk.find(b"\n")
                if newline < 0:
                    if not self._skipping:
                        self._partial += chunk
                        if len(self._partial) > MAX_LINE_BYTES:
                            self._partial = b""
                            self._skipping = True
                    break
                piece, chunk = chunk[:newline], chunk[newline + 1:]
                if self._skipping:
                    self._skipping = False
                else:
                    line, self._partial = self._partial + piece, b""
                    if len(line) <= MAX_LINE_BYTES:
                        self._line(line)

    def _line(self, line: bytes) -> None:
        try:
            obj = json.loads(line)
        except (ValueError, RecursionError):    # deep nesting fits under the size limit
            return
        if not isinstance(obj, dict):
            return
        kind = obj.get("type")
        if kind == "system" and obj.get("subtype") == "init":
            if self.mcp_servers is None:
                self.api_key_source = obj.get("apiKeySource")
                self.mcp_servers = [s.get("name") for s in obj.get("mcp_servers") or []
                                    if isinstance(s, dict)]
        elif kind == "rate_limit_event":
            info = obj.get("rate_limit_info")
            if isinstance(info, dict):
                self.meter = info
                if self.first_meter is None:
                    self.first_meter = info
        elif kind == "result":
            self.result = obj


def violation(reader, spec):
    """A reason this run must not go on, or None."""
    source = reader.api_key_source
    if isinstance(source, str) and source != "none":
        return {"kind": "api-billing",
                "detail": f"the run would be billed to an API key (apiKeySource: {source})"}
    for meter in (reader.meter, reader.first_meter):
        if meter is not None and meter.get("isUsingOverage") is True:
            return {"kind": "overage", "detail": "the run is spending extra-usage credits"}
    allowed = spec.get("mcpServers") or []
    extra = [str(n) for n in reader.mcp_servers or [] if n not in allowed]
    if extra:
        return {"kind": "connectors",
                "detail": "the run loaded MCP server(s) it was not given: " + ", ".join(extra)}
    return None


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


def _plain_decimal(value) -> str:
    """0.25 -> '0.25', 1e-05 -> '0.00001'; never an exponent."""
    text = format(Decimal(str(value)), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _killpg(proc, sig):
    try:
        os.killpg(proc.pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def _kill(proc):
    """End the run's whole process group and reap the leader."""
    _killpg(proc, signal.SIGTERM)
    try:
        proc.wait(timeout=KILL_GRACE)
    except subprocess.TimeoutExpired:
        pass
    _killpg(proc, signal.SIGKILL)    # also ends anything that ignored SIGTERM
    proc.wait()


def _read_tail(f) -> str:
    f.seek(0, os.SEEK_END)
    f.seek(max(0, f.tell() - 4 * 500))
    return f.read().decode("utf-8", "replace")


def run(spec: dict, on_start=None, on_heartbeat=None, heartbeat_seconds: float = 30.0) -> dict:
    """Run one headless session to its end or its time limit. Never raises
    for a run that fails; the error is in the returned dict. An exception from
    a callback (or Ctrl-C) ends the run's process group and then propagates."""
    if os.environ.get(NO_REAL_RUNS_ENV) and not spec.get("binary"):
        raise RuntimeError(f"refusing to start a real run: {NO_REAL_RUNS_ENV} is set")
    started = time.monotonic()

    reader = StreamReader()

    def done(exit_code, timed_out, result, error, stderr, found=None, too_large=False):
        return {"exitCode": exit_code, "timedOut": timed_out,
                "durationMs": int((time.monotonic() - started) * 1000),
                "result": result, "error": error, "stderr": _tail(stderr),
                "meter": reader.meter, "firstMeter": reader.first_meter,
                "violation": found, "tooLarge": too_large}

    # Files, not pipes: the run is over when the process is, whatever a
    # descendant that kept an inherited descriptor does afterwards. The reader
    # reads the same file by its own offset (pread), so the child's is untouched.
    with tempfile.TemporaryFile() as out_f, tempfile.TemporaryFile() as err_f:
        try:
            proc = subprocess.Popen(
                build_argv(spec), cwd=str(spec["cwd"]), env=scrubbed_env(spec.get("env")),
                stdin=subprocess.DEVNULL, stdout=out_f, stderr=err_f,
                start_new_session=True)   # its own group, so it can be ended whole
        except OSError as e:
            return done(None, False, None, f"could not start claude: {e}", "")
        try:
            if on_start is not None:
                on_start(proc.pid)
            deadline = started + float(spec["timeoutSeconds"])
            beat = max(heartbeat_seconds, 0.1)
            next_beat = time.monotonic() + beat
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    _kill(proc)
                    reader.feed(out_f)          # what arrived since the last poll
                    return done(proc.returncode, True, None,
                                f"timed out after {spec['timeoutSeconds']}s", _read_tail(err_f),
                                violation(reader, spec))
                try:
                    proc.wait(timeout=min(POLL_SECONDS, beat, remaining))
                    break
                except subprocess.TimeoutExpired:
                    pass
                reader.feed(out_f)
                found = violation(reader, spec)
                if found is not None:
                    _kill(proc)
                    return done(proc.returncode, False, reader.result, found["detail"],
                                _read_tail(err_f), found)
                if os.fstat(out_f.fileno()).st_size > MAX_OUTPUT_BYTES:
                    _kill(proc)
                    return done(proc.returncode, False, reader.result,
                                "the run's output passed 200 MB", _read_tail(err_f),
                                too_large=True)
                if on_heartbeat is not None and time.monotonic() >= next_beat:
                    next_beat = time.monotonic() + beat
                    on_heartbeat()
            # The leader is reaped, so its pid could in theory be reused before
            # this signal; the window is microseconds and a group id outlives
            # its leader while any member remains, so it is accepted.
            _killpg(proc, signal.SIGKILL)
            reader.feed(out_f)
            err = _read_tail(err_f)
        except BaseException:
            _kill(proc)
            raise

    result = reader.result
    found = violation(reader, spec)
    error = None
    if result is None:
        error = "claude printed no result"
        if proc.returncode != 0:
            error = f"claude exited {proc.returncode}: {_tail(err) or error}"
    elif proc.returncode != 0 or result.get("is_error") or result.get("subtype") != "success":
        subtype = result.get("subtype")
        error = f"run failed: {subtype if subtype != 'success' and subtype else 'exit ' + str(proc.returncode)}"
    if found is not None and error is None:
        error = found["detail"]
    return done(proc.returncode, False, result, error, err, found)   # tooLarge: only when killed
