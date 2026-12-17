# Factory governor Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The factory reads the account's usage meter from every run, keeps a ledger, refuses runs on an account reserve and a project share, pauses itself (a "hold") on failures that are not an item's fault, and starts every run without the operator's personal Claude Code set-up.

**Architecture:** One new pure-stdlib module, `factory_governor.py`, holds every rule (reading a meter, the ledger, the rate, the two checks, failure classification, the hold schedule). `factory_runner.py` switches to streamed output and reports what it saw; `factory.py` calls the governor at fixed points in the tick. Account facts (meter readings, rate samples) live in the machine folder beside the run slot; project facts stay beside the backlog.

**Tech Stack:** Python 3 stdlib only; the existing `editor.html` (ES5 style); `node` for the two `.mjs` suites; `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-15-factory-governor-design.md`. Read it before a task if anything below is unclear; where they differ, this plan governs and the difference is deliberate.

## Global Constraints

- Work directly on `main`. No branches, no PRs. Each task ends with a commit; do **not** push (the controller pushes after the final review).
- Never `git add -A`, `git add .` or `commit -a`. Add files by explicit path. The untracked folders `reports/` and `research_notes/` are the maintainer's: never add, move or edit them.
- **No test starts a real run.** Every test module that imports a factory module sets `os.environ["BACKLOG_FACTORY_NO_REAL_RUNS"] = "1"` before the import, uses a fake binary or a fake runner, and sets `BACKLOG_FACTORY_MACHINE_DIR` to a temporary directory whenever it ticks or touches the machine folder. Never run `claude`, `launchctl`, `factory doctor --probe`, `factory launchd … install` or `factory enable` + `factory tick` on a real project. Two real factories are running on this computer; do not touch `~/.claude/product-backlog-factory`, `~/Library/LaunchAgents`, or ports 8770 and 8780.
- `factory_runner.run` stays the only place a process is started for a model, with exactly two callers: `factory._run` and `factory_install.doctor` (with `--probe`).
- Pure stdlib. No new dependency, no YAML, no third-party test runner.
- Python is the only writer of `product-backlog.json` (through `core`). Never edit it by hand.
- `editor.html`: build DOM with the `h()` helper and `textContent`, never `innerHTML` with data; `function () {}` not arrows; 2-space indent; a pure helper between `// <name>` and `// </name>` must be self-contained (the test extracts and evals it alone).
- A bookkeeping failure (the meter file, an event line, a commit) must never change a run's outcome or stop a tick: catch `OSError` at the call site and record an event.
- Times are the factory's UTC strings (`store.iso`, `YYYY-MM-DDTHH:MM:SSZ`). Money is USD cost-equivalent as floats.
- Run before every commit, and read the result (do not pipe the suite into `tail` before `&&`):
  ```bash
  node tests/editor_filters.test.mjs && node tests/editor_prompts.test.mjs && \
  node tests/parse_feature_cell.test.mjs && \
  python3 -m unittest discover -s tests -p "*_test.py"
  ```
- Commit messages end with the `Co-Authored-By:` line your session gives you.
- Use TDD: write the failing test, see it fail, implement, see it pass.

## File structure

| File | Responsibility after this plan |
|---|---|
| `skills/new-product-backlog/scripts/factory_runner.py` | Build the lean command line, read the stream, kill on a violation, report `meter`, `firstMeter`, `violation`, `tooLarge` |
| `skills/new-product-backlog/scripts/factory_governor.py` (new) | Every governor rule, as functions that take their inputs |
| `skills/new-product-backlog/scripts/factory_machine.py` | Also: `read_meter`, `update_meter` (the meter file, under the queue lock) |
| `skills/new-product-backlog/scripts/factory_events.py` | Also: `span(path, start, end)` |
| `skills/new-product-backlog/scripts/factory_store.py` | `governor` config block; `hold` and `shareReported` in the state |
| `skills/new-product-backlog/scripts/factory.py` | Admission order, probe triggers, holds, `resume`, `budget` in the status |
| `skills/new-product-backlog/scripts/factory_install.py` | The launcher file, the changed `doctor` |
| `skills/new-product-backlog/scripts/backlog.py` | `factory status` lines, `resume` output |
| `skills/new-product-backlog/templates/editor.html` | Health states, the Budget panel |
| `tests/new_product_backlog_factory_governor_test.py` (new) | The governor's rules |

Shared vocabulary used by every task:

- **family(name)**: the first of `fable`, `opus`, `sonnet`, `haiku` that `name.lower()` contains, else `name`. `claude-haiku-5-5` and `haiku` are both `haiku`.
- **reading**: a normalised `rate_limit_info`:
  `{"windows": {name: {"utilization": float, "resetsAt": iso-or-None, "status": str}}, "overage": {"status": str-or-None, "using": bool}, "errorCode": str-or-None}`.
- **meter**: the machine folder's `meter.json`:
  `{"version": 1, "windows": {name: {"utilization", "resetsAt", "status", "at"}}, "byModel": {family: {"at": iso, "windows": [names]}}, "overage": {"status", "using", "at"} or None, "samples": {window: [{"at", "usdPerPoint", "model"}]}}`.
- **hold**: `state["hold"]` = `{"kind", "since", "detail", "until", "nextProbeAt", "tries"}` or `None`. Kinds: `limit`, `login`, `start`, `service` (end when a probe passes) and `api-billing`, `overage`, `connectors` (end only by the operator).

---

### Task 1: The runner reads a stream and starts lean runs

**Files:**
- Modify: `skills/new-product-backlog/scripts/factory_runner.py`
- Modify: `tests/new_product_backlog_factory_runner_test.py`
- Modify (only where the changed output format breaks them): other `tests/new_product_backlog_factory_*_test.py` that use a fake binary

**Interfaces:**
- Consumes: nothing new.
- Produces:
  - `build_argv(spec)` output changes (below). New optional spec keys: `noSkills: bool`, `pluginDirs: list[str]`, `mcpConfig: str`, `mcpServers: list[str]` (names the run is allowed to list).
  - `scrubbed_env()` always sets `ENABLE_CLAUDEAI_MCP_SERVERS` to `"false"`.
  - `class StreamReader` with `feed(f) -> None`, and attributes `api_key_source`, `mcp_servers` (list of names, or `None` before the init line), `first_meter`, `meter` (raw `rate_limit_info` dicts or `None`), `result` (the last `{"type": "result"}` object or `None`).
  - `violation(reader, spec) -> dict | None`: `{"kind": "api-billing" | "overage" | "connectors", "detail": str}`.
  - `run(...)`'s returned dict gains `"meter"`, `"firstMeter"`, `"violation"` (dict or `None`) and `"tooLarge"` (bool). Every existing key keeps its meaning.
  - Constants: `MAX_OUTPUT_BYTES = 200 * 1024 * 1024`, `MAX_LINE_BYTES = 1024 * 1024`, `POLL_SECONDS = 2.0`. `MAX_STDOUT_BYTES` is removed.

**Behaviour:**

`build_argv` produces, in this order:
```
<binary> -p <prompt> --output-format stream-json --verbose
  --model <model> --max-turns <n> --max-budget-usd <x>
  --permission-mode <mode> --permission-prompts none --session-id <id>
  --setting-sources project --strict-mcp-config --mcp-config <spec["mcpConfig"] or '{"mcpServers":{}}'>
  [--disable-slash-commands]      when spec.get("noSkills")
  [--plugin-dir <dir>]...         one per entry of spec.get("pluginDirs", [])
  [--tools <tools>]               when "tools" in spec (unchanged)
  [--settings <path>]             when spec.get("settings") (unchanged)
```

`StreamReader.feed(f)` reads from the file object `f` (opened in binary mode) starting at the reader's own offset to the current end, in chunks, and handles complete lines only; a partial last line is kept for the next call. Rules:
- A line longer than `MAX_LINE_BYTES` is skipped without being held in memory: once the pending partial passes the limit, drop it and discard bytes up to the next newline.
- A line that is not a JSON object is skipped.
- `type == "system"` and `subtype == "init"`: set `api_key_source = obj.get("apiKeySource")` and `mcp_servers = [s.get("name") for s in obj.get("mcp_servers") or [] if isinstance(s, dict)]`. Only the first init line counts.
- `type == "rate_limit_event"` with a dict `rate_limit_info`: set `meter` to it; set `first_meter` too if it is still `None`.
- `type == "result"`: set `result` to the object (the last one wins).
- Nothing else is kept.

`violation(reader, spec)`:
- `api_key_source` is a string other than `"none"` → `api-billing`, detail `"the run would be billed to an API key (apiKeySource: <value>)"`.
- `reader.meter` or `reader.first_meter` has `isUsingOverage is True` → `overage`, detail `"the run is spending extra-usage credits"`.
- `mcp_servers` holds a name not in `spec.get("mcpServers", [])` → `connectors`, detail `"the run loaded MCP server(s) it was not given: <names, comma-separated>"`.
- otherwise `None`. Check in that order.

`run()`:
- The wait loop wakes every `min(POLL_SECONDS, heartbeat_seconds, remaining)`. On each wake it calls `reader.feed(out_f)`, then:
  - a violation → `_kill(proc)` and return with `error = violation["detail"]`, `violation` set, `result` whatever the reader has (usually `None`);
  - the output file is larger than `MAX_OUTPUT_BYTES` → `_kill(proc)` and return with `error = "the run's output passed 200 MB"`, `tooLarge = True`.
  `on_heartbeat` is still called once per `heartbeat_seconds`, not once per poll.
- After the process ends: one last `reader.feed`, then `result = reader.result`. With no result object: `error = "claude printed no result"` (and, when the exit code is not 0, the existing `claude exited <n>: <stderr tail>` form). The existing rule for a result that is an error or not `success` is unchanged.
- A violation found only in that last feed (a run too short to be polled) is still reported in `violation`, with `error` set to its detail if no error is set yet.
- `MAX_STDOUT_BYTES` and `_read_head` go away; `parse_result` is removed (its three messages are no longer reachable) and its tests are replaced.
- Update the module docstring's "Checked against" block: the stream format, the `rate_limit_event` shape, the `init` line's `apiKeySource` and `mcp_servers`, the lean flags and the measured sizes, dated 2026-12-15, from the spec's "Facts this design rests on". Keep the three existing notes and add the lean flags to them.

The test file's fake binary (`FAKE`) must now print stream lines. Give it a mode switch read from the prompt (as it has now) so one script can emit: a normal run (`init` with `apiKeySource: "none"` and `mcp_servers: []`, one `rate_limit_event`, a `result`); an `init` with `apiKeySource: "ANTHROPIC_API_KEY"` then sleep; a `rate_limit_event` with `isUsingOverage: true` then sleep; an `init` listing `{"name": "claude.ai Gmail", "status": "connected"}` then sleep; two `rate_limit_event`s with different utilization; a 2 MB junk line before the result; a torn last line; no result; output that grows without end.

- [ ] **Step 1: Write the failing tests** in `tests/new_product_backlog_factory_runner_test.py`:
  - `test_argv_is_lean`: `build_argv` of a minimal spec contains `--output-format stream-json`, `--verbose`, `--setting-sources project`, `--strict-mcp-config`, and `--mcp-config` followed by `{"mcpServers":{}}`; with `noSkills` it contains `--disable-slash-commands`; with `pluginDirs: ["/a", "/b"]` it contains `--plugin-dir /a --plugin-dir /b`; with `mcpConfig: "/x.json"` that path follows `--mcp-config`.
  - `test_env_switches_connectors_off`: `scrubbed_env({"HOME": "/h", "ANTHROPIC_API_KEY": "k"})` equals `{"HOME": "/h", "ENABLE_CLAUDEAI_MCP_SERVERS": "false"}`.
  - `StreamReaderTest`: feeding a file in two halves that split a line gives the same attributes as feeding it whole; a 2 MB line is skipped and the result after it is found; a non-JSON line and a JSON array line are skipped; two meter events give `first_meter` and `meter` their own values; the last of two results wins; only the first init line counts.
  - `ViolationTest`: each of the three kinds, the order when two apply, and `None` for a clean reader; an allowed server name in `spec["mcpServers"]` is not a violation; `mcp_servers is None` (no init line yet) is not a violation.
  - Run tests against the fake binary: a normal run returns the result, `meter` and `firstMeter`, `violation is None`, `tooLarge is False`; each violating mode is killed within a few seconds (set `POLL_SECONDS` to 0.1 in the test) and returns its `violation`; the growing-output mode is killed with `tooLarge` (set `MAX_OUTPUT_BYTES` small in the test); the no-result mode gives `error == "claude printed no result"`; a short run that prints a violating init and exits at once still returns the violation.
  - Keep every existing behaviour test (timeouts, stop, heartbeat callback, missing binary, the no-real-runs guard), adapting the fake's output.
- [ ] **Step 2: Run them and see them fail**: `python3 -m unittest tests/new_product_backlog_factory_runner_test.py`
- [ ] **Step 3: Implement** in `factory_runner.py` as specified.
- [ ] **Step 4: Run the whole suite** (the command in Global Constraints). Other test files have fake binaries or canned results in the old format: update those fakes to print a stream. Do not change what those tests assert.
- [ ] **Step 5: Commit**: `git add` the files you changed by path; message `feat(factory): runs start lean and their output is read as a stream`.

---

### Task 2: Governor, part one: readings, the meter file, the ledger, the rate

**Files:**
- Create: `skills/new-product-backlog/scripts/factory_governor.py`
- Create: `tests/new_product_backlog_factory_governor_test.py`
- Modify: `skills/new-product-backlog/scripts/factory_machine.py`, `tests/new_product_backlog_factory_machine_test.py`
- Modify: `skills/new-product-backlog/scripts/factory_events.py`, `tests/new_product_backlog_factory_events_test.py`

**Interfaces:**
- Consumes: `factory_store` (`iso`, `parse_iso`, `write_json`), `factory_machine._queue`'s locking.
- Produces, in `factory_machine`:
  - `EMPTY_METER = {"version": 1, "windows": {}, "byModel": {}, "overage": None, "samples": {}}`
  - `read_meter() -> dict`: `meter.json` from `machine_dir()`; a missing, unreadable or wrongly shaped file gives a deep copy of `EMPTY_METER`. Takes no lock (the file is replaced atomically).
  - `update_meter(change) -> dict`: under the same lock as `_queue` (factor the lock-taking out of `_queue` into a helper both use; do not change `_queue`'s behaviour), read the meter, call `change(meter)` which mutates and returns nothing, write it with `store.write_json`, return it. Raises `QueueBusy` like `_queue`.
- Produces, in `factory_events`:
  - `span(backlog_path, start: datetime, end: datetime) -> list`: every event with `start <= ts < end` from the live monthly files whose month the span touches, in file order. Unreadable lines are skipped as `recent` skips them.
- Produces, in `factory_governor`:
  - `FAMILIES = ("fable", "opus", "sonnet", "haiku")`; `family(name: str) -> str`
  - `normalise(info) -> dict | None` (a reading, see vocabulary)
  - `record(meter: dict, reading: dict, model: str, at: datetime) -> None` (mutates)
  - `governing(meter: dict, model: str) -> list[str]`
  - `week(meter: dict, names: list, now: datetime) -> tuple[datetime, datetime]`
  - `ledger(backlog_path, start: datetime, end: datetime) -> dict`
  - `samples_from_run(first: dict | None, last: dict | None, cost_usd) -> list[tuple[str, float]]`
  - `add_samples(meter: dict, samples: list, model: str, at: datetime) -> None` (mutates)
  - `rate(meter: dict, gov_cfg: dict, window: str) -> dict`
  - Constants: `SAMPLE_MIN_POINTS = 3`, `SAMPLES_KEPT = 50`, `SAMPLES_USED = 20`, `SAMPLES_NEEDED = 5`

**Behaviour:**

`normalise(info)`: `None` unless `info` is a dict. Windows come from `info["unifiedWindows"]` when it is a dict: keep each entry that is a dict whose `utilization` is an int or float (not bool) from 0 to 10 (a value above 1 is real: a window can be over); `resetsAt` (epoch seconds, int or float) becomes an iso string, anything else `None`; `status` is the entry's string status or `"allowed"`. With no usable `unifiedWindows` but a top-level numeric `utilization`, make one window named `info.get("rateLimitType") or "unknown"` from the top-level `utilization`, `resetsAt` and `status`. `overage` is `{"status": info.get("overageStatus") if it is a string else None, "using": info.get("isUsingOverage") is True}`. `errorCode` is the string or `None`. A reading with no windows is still returned (its `overage` and `errorCode` matter). A top-level `status` of `"rejected"` with a `rateLimitType` naming a window that has no entry adds that window with `utilization` 1.0 and status `"rejected"`.

`record(meter, reading, model, at)`: for each window in the reading, `meter["windows"][name] = {utilization, resetsAt, status, "at": iso(at)}`; `meter["byModel"][family(model)] = {"at": iso(at), "windows": sorted(names)}` (only when the reading has at least one window); `meter["overage"] = {"status", "using", "at"}`.

`governing(meter, model)`: `meter["byModel"][family(model)]["windows"]` when present and non-empty; else `["seven_day"]` when that window is on file; else every window name on file, sorted. Names no longer in `meter["windows"]` are dropped.

`week(meter, names, now)`: among the named windows whose name does not start with `five_hour` and whose `resetsAt` parses and is after `now`, take the earliest `resetsAt` as `end`; `start = end - 7 days`. With none, the ISO week in UTC: Monday 00:00 to the next Monday.

`ledger(path, start, end)`: from `events.span`. Returns `{family: {"costUsd": float, "estimatedUsd": float, "runs": int}}`.
- A `run-finished` event with a `usage` dict: for each model id in it, add its `costUSD` (a number, else 0) to `family(model id)`'s `costUsd`. Add 1 to `runs` of `family(event["model"])`.
- A `run-finished` event without usage, or a `run-abandoned` event, that has a numeric `capUsd` above 0 and a string `model`: add `capUsd` to both `costUsd` and `estimatedUsd` of `family(model)`, and 1 to `runs`. (Task 4 adds `capUsd` to those events; events written by 0.13.0 have none and are counted as 0.)
- A `run-finished` event whose `outcome` is `"stopped"` and that has no usage is charged its cap like any other run with no result.

`samples_from_run(first, last, cost_usd)`: both are readings. For each window present in both with the same non-`None` `resetsAt`: `points = (last.utilization - first.utilization) * 100`; when `points >= SAMPLE_MIN_POINTS` and `cost_usd` is a number above 0, yield `(name, cost_usd / points)`. Otherwise nothing.

`add_samples`: append `{"at", "usdPerPoint", "model": family(model)}` to `meter["samples"][window]`, keeping the last `SAMPLES_KEPT`.

`rate(meter, gov_cfg, window)`: `gov_cfg` is the config's `governor` block. If `gov_cfg["ratePerPoint"]` has a number above 0 for the window: `{"usdPerPoint": that, "source": "hand", "samples": n}`. Else, with at least `SAMPLES_NEEDED` samples: the median of the last `SAMPLES_USED` (`statistics.median`), `"source": "learned"`. Else `{"usdPerPoint": None, "source": None, "samples": n}`. `n` is always the number of samples on file for the window.

- [ ] **Step 1: Write the failing tests.** In the governor test file (set the no-real-runs variable and a temporary machine dir in `setUp`):
  - `FamilyTest`: `claude-haiku-5-5`, `haiku`, `Claude-Fable-5-2`, and an unknown name returned as is.
  - `NormaliseTest`: the exact event from the spec's "Facts" section gives two windows with `resetsAt == "2026-12-20T06:00:00Z"`; no `unifiedWindows` but top-level utilization; a rejected top-level status naming a window with no entry; non-dict input; a boolean utilization is ignored; `isUsingOverage` true.
  - `RecordGoverningTest`: recording a haiku reading (one window) then a fable reading (two) gives `governing(meter, "claude-fable-5-2") == ["seven_day", "seven_day_overage_included"]`, `governing(meter, "sonnet") == ["seven_day"]`, and on an empty meter `[]`.
  - `WeekTest`: with a window resetting `2026-12-20T06:00:00Z` and now `2026-12-17T05:00:00Z`: `(2026-12-13T06:00:00Z, 2026-12-20T06:00:00Z)`; a `five_hour` window is ignored; a `resetsAt` in the past is ignored; the ISO-week fallback for now = Thursday 2026-12-17 is Monday 2026-12-14 00:00 to 2026-12-21 00:00.
  - `LedgerTest` (write events with `events.append(path, ..., now=...)`): usage across two models in one run lands in two families with `runs` counted once; a run with no usage and `capUsd` is charged and marked estimated; an abandoned run with `capUsd`; an event outside the span is ignored; a span across a month boundary reads both files; an old event without `capUsd` adds nothing.
  - `RateTest`: fewer than 5 samples gives `None`; 5 samples give their median; more than 20 uses the last 20; the hand value wins; `samples_from_run` with a 2-point move gives nothing, a 5-point move gives `cost / 5`, a changed `resetsAt` gives nothing; `add_samples` keeps 50.
  - In the machine test file: `read_meter` on an empty folder, on a damaged file and on a list; `update_meter` writes and returns the changed meter and a second call sees the first's change; `update_meter` raises `QueueBusy` while another descriptor holds `queue.lock` (follow the existing test for `_queue`).
  - In the events test file: `span` over one month, across two months, with a torn line.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.** `factory_governor.py` starts with a docstring that says what the module is for and that it never starts a run and never writes the backlog.
- [ ] **Step 4: Run the whole suite.**
- [ ] **Step 5: Commit**: `feat(factory): the governor's readings, meter file, ledger and rate`.

---

### Task 3: Governor, part two: the checks, failure classes, the hold schedule

**Files:**
- Modify: `skills/new-product-backlog/scripts/factory_governor.py`
- Modify: `tests/new_product_backlog_factory_governor_test.py`
- Modify: `skills/new-product-backlog/scripts/factory_store.py`, `tests/new_product_backlog_factory_store_test.py`

**Interfaces:**
- Consumes: Task 2's functions.
- Produces, in `factory_store`:
  - `DEFAULT_CONFIG["governor"] = {"reserve": {"weekly": 80, "fiveHour": 90}, "share": {"mode": "report", "default": 20, "models": {}}, "ratePerPoint": {}, "meterMaxAgeMinutes": 30}`
  - `EMPTY_STATE` gains `"hold": None` and `"shareReported": None`; `load_state` resets a non-dict `hold` to `None` and a non-string `shareReported` to `None`.
  - `validate_config` checks the block (below).
- Produces, in `factory_governor`:
  - `OPERATOR_HOLDS = ("api-billing", "overage", "connectors")`; `PROBE_HOLDS = ("limit", "login", "start", "service")`
  - `classify(done: dict, is_probe: bool) -> dict | None`: `{"kind", "detail", "until"}`
  - `hold_after(previous: dict | None, found: dict, now: datetime) -> dict` (a full hold record)
  - `probe_wait_minutes(tries: int) -> int`
  - `threshold(gov_cfg: dict, window: str) -> int`
  - `fresh(meter: dict, names: list, now: datetime, max_age_minutes: int) -> bool`
  - `reserve_problem(meter, gov_cfg, model, now, spent_since=None) -> str | None`
  - `share_state(meter, gov_cfg, ledger_now: dict, model: str, cap_usd: float) -> dict`

**Behaviour:**

Config validation (each problem string starts `config.governor`): the block is a dict with exactly the four keys; `reserve` has exactly `weekly` and `fiveHour`, whole numbers 1 to 100; `share` has exactly `mode` (one of `off`, `report`, `on`), `default` (whole number 0 to 100) and `models` (a dict of family name → whole number 0 to 100); `ratePerPoint` is a dict of window name → finite number above 0; `meterMaxAgeMinutes` is a whole number 1 to 1440. `load_config` already fills a missing top-level key from the defaults, so an 0.13.0 config file loads unchanged.

`classify(done, is_probe)`: `done` is the runner's dict. Let `result = done.get("result") or {}`, `status = result.get("api_error_status")`, and `readings = [normalise(done.get("meter")), normalise(done.get("firstMeter"))]` without the `None`s. First match wins:
1. `done.get("violation")` is a dict with a kind in `OPERATOR_HOLDS` → that kind and detail, `until: None`.
2. `limit` when any reading has a window with status `"rejected"`, or `errorCode == "credits_required"`, or `result.get("is_error")` and `str(result.get("result") or "").lstrip().startswith("You've hit your")`. `until` is the latest `resetsAt` among rejected windows, or `None`. Detail: `"the plan's usage limit was reached"` plus `" (<window names>)"` when known.
3. `login` when `status` is 401 or 403. Detail `"the login was refused (HTTP <status>)"`.
4. `start` when `done.get("exitCode") is None` and not `done.get("timedOut")` and `done.get("error")` (the process could not be started). Detail is the error.
5. `service` when `status == 429` or (`isinstance(status, int)` and `status >= 500`). Detail `"the service returned HTTP <status>"`.
6. When `is_probe` and (`done.get("error")` or `done.get("timedOut")` or no result object): `login`, detail `"the probe failed: " + (error or "it timed out")`.
7. Otherwise `None` (an item's failure, or no failure).

`probe_wait_minutes(tries)`: 10, 20, 40, 80, 160, 320, then 360 for every later try (`tries` counts from 1; below 1 is treated as 1).

`hold_after(previous, found, now)`: when `previous` has the same kind, keep its `since` and use `tries = previous["tries"] + 1`; otherwise `since = iso(now)` and `tries = 1`. `until = found["until"]`. `nextProbeAt`: `None` for an operator hold; otherwise the later of `until` (when set) and `now + probe_wait_minutes(tries)` minutes; for a `limit` hold with an `until` in the future, exactly `until`. With no `until` on a `limit` hold, `now + 60 minutes`.

`threshold(gov_cfg, window)`: `reserve["fiveHour"]` when the name starts with `five_hour`, else `reserve["weekly"]`.

`fresh(meter, names, now, max_age)`: true when `names` is non-empty and every named window's `at` is within `max_age` minutes of `now`.

`reserve_problem(meter, gov_cfg, model, now, spent_since=None)`: for each window in `governing(meter, model)` whose `resetsAt` is `None` or after `now` (a window that has reset says nothing):
- status `"rejected"` → `"<name> is at its limit until <resetsAt>"`;
- `percent = utilization * 100`; when `spent_since` is given (a function `(window_name, at_iso) -> usd`) and the window's rate is known, add `spent_since(name, window["at"]) / rate`;
- `percent >= threshold` → `"<name> is at <N>% of the account's allowance (the reserve starts at <T>%)"`, `N` rounded to a whole number.
Return the first problem, or `None`. A window whose reading is stale is still used; freshness is the tick's business (Task 4).

`share_state(meter, gov_cfg, ledger_now, model, cap_usd)`: let `fam = family(model)`, `percent = share["models"].get(fam, share["default"])`, `window` = the first name in `governing(meter, model)` that does not start with `five_hour` (or `None`), `r = rate(meter, gov_cfg, window)` when there is a window. Returns
`{"family": fam, "mode": share["mode"], "sharePercent": percent, "window": window, "rate": r-or-None, "usedUsd": ledger_now.get(fam, {}).get("costUsd", 0.0), "allowedUsd": percent * r["usdPerPoint"] if a rate is known else None, "over": bool}` where `over` is true only when `allowedUsd` is known and `usedUsd + cap_usd > allowedUsd`. (`percent` points of a 100-point window, each worth `usdPerPoint`.)

- [ ] **Step 1: Write the failing tests.**
  - Store: the default config validates; each wrong shape above yields a problem that starts `config.governor`; a config file without `governor` loads with the defaults; `load_state` resets a bad `hold`.
  - `ClassifyTest`: one test per numbered rule, plus: a violation outranks a rejected window; a rejected window outranks a 401; HTTP 429 with no rejected window is `service`; a timed-out item run is `None`; a timed-out probe is `login`; a clean run is `None`; `until` is the latest rejected `resetsAt`.
  - `HoldScheduleTest`: `probe_wait_minutes` for 1 to 8; `hold_after` for a first `login` (next probe in 10 minutes), a repeat (20, same `since`), a change of kind (tries back to 1), an operator hold (`nextProbeAt is None`), a `limit` with `until` in 3 hours (`nextProbeAt == until`), a `limit` with no `until` (60 minutes).
  - `ReserveTest`: 79% passes and 80% refuses with the default; a `five_hour_x` window uses 90; rejected status refuses whatever the number; a window whose `resetsAt` has passed is ignored; `spent_since` with a known rate pushes 78% over; an empty meter passes.
  - `ShareTest`: no rate → `allowedUsd is None` and `over is False`; rate 2.0 and share 20 → `allowedUsd == 40.0`; used 35 + cap 10 → over; used 25 + cap 10 → not over; a per-family override; `mode` is passed through.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the whole suite.** The server and CLI tests that compare a whole default config will need the new block in their expectation.
- [ ] **Step 5: Commit**: `feat(factory): the governor's checks, failure classes and hold schedule`.

---

### Task 4: The tick uses the governor

**Files:**
- Modify: `skills/new-product-backlog/scripts/factory.py`
- Modify: `tests/new_product_backlog_factory_tick_test.py`, `tests/new_product_backlog_factory_ops_test.py`
- Modify: `skills/new-product-backlog/scripts/backlog.py` (only the `resume` action's printed line), `tests/new_product_backlog_factory_cli_test.py`

**Interfaces:**
- Consumes: Tasks 1 to 3.
- Produces:
  - `factory.probe_verdict(done: dict) -> tuple[bool, str | None]`: `(True, None)` when `done` has a result object, no `error` and not `timedOut`; else `(False, <error, or "the probe timed out", or "the probe returned no result">)`. The reply's text is not examined. `_judge` uses it for probes; Task 5's doctor uses it too.
  - `factory.absorb(path, cfg, state, done, model, now, is_probe) -> dict | None`: everything a finished run teaches the governor (below). Returns the hold it set or kept, else `None`. Task 5's doctor calls it too.
  - `state["run"]` gains `"model"` and `"capUsd"`. `run-started`, `run-finished` and `run-abandoned` events gain `capUsd`; `run-abandoned` gains `model`.
  - New events: `meter-read` (`model`, `windows`: `{name: utilization}`), `meter-failed` (`error`), `hold-set` (`kind`, `detail`, `until`), `hold-cleared` (`kind`, `by`), `share-would-refuse` (`family`, `usedUsd`, `allowedUsd`).
  - `_refuse` checks `hold`, `reserve`, `share` (new), beside the existing ones.
  - `run-finished` outcome `"held"`: the run failed for a reason that is not the item's.
  - `resume()` returns `{"stopped": False, "cleared": bool, "holdCleared": bool, "busy": bool}`.

**Behaviour:**

`probe_spec` gains `"noSkills": True`.

`absorb(path, cfg, state, done, model, now, is_probe)`:
1. `first = governor.normalise(done.get("firstMeter"))`, `last = governor.normalise(done.get("meter"))`. When `last` is not `None`: `machine.update_meter` with a change that calls `governor.record(meter, last, model, now)` and `governor.add_samples(meter, governor.samples_from_run(first, last, cost), model, now)` where `cost` is the result's `total_cost_usd`; then append a `meter-read` event. An `OSError` from `update_meter` (which includes `QueueBusy`) becomes a `meter-failed` event and nothing else.
2. `found = governor.classify(done, is_probe)`. When found: `state["hold"] = governor.hold_after(state.get("hold"), found, now)`; append `hold-set` when the kind differs from the previous hold's kind (or there was none); return the hold.
3. When nothing was found, `is_probe` is true, `probe_verdict(done)[0]` is true and `state["hold"]` is a hold whose kind is in `PROBE_HOLDS`: clear it (`state["hold"] = None`), append `hold-cleared` with `by: "probe"`.
4. Return `state.get("hold")` only in case 2; otherwise `None`.
It never saves the state; its caller does.

`_next_work(path, cfg, state, now, stages)` becomes:
1. Find the item work as now (keep the existing loop, including settling a bad spec); call it `item_work` (may be `None`).
2. The probe is due, when `cfg["probe"]["enabled"]`, if any of:
   - `state["lastProbeDay"]` is not today (as now);
   - `state["hold"]` has a kind in `PROBE_HOLDS` and `now >= parse_iso(hold["nextProbeAt"])`;
   - `item_work` is not `None`, there is no hold, the windows governing the item's model are not fresh (`governor.fresh(meter, governor.governing(meter, model), now, max_age)`), and the last probe (`state["probe"]["at"]`, if any) is older than `meterMaxAgeMinutes`. The last condition stops a meter that cannot be read from starving the queue: after a recent probe the item runs on what is known.
3. Return the probe when due, else `item_work`.
`machine.read_meter()` is read once per call; an `OSError` reading it counts as an empty meter.

When the probe is disabled, a hold in `PROBE_HOLDS` is cleared by the tick itself once `now >= nextProbeAt` (`hold-cleared`, `by: "time"`), because nothing else can clear it.

`_admit` order, after recovery and upkeep: switched off → stop switch → `work = _next_work(...)`, `None` means idle → **hold** → blackout → **reserve** → **share** → machine slot.
- **Hold:** with `state["hold"]` set: if `work["kind"] == "probe"` and the hold's kind is in `PROBE_HOLDS`, go on (the probe is how the hold ends); otherwise `_refuse(..., "hold", "<kind>: <detail>")`.
- **Reserve** (item work only): `problem = governor.reserve_problem(meter, gov, model, now, spent_since)` where `spent_since(name, at)` is the family's `costUsd` from `governor.ledger(path, parse_iso(at), now)`. A problem → `_refuse(..., "reserve", problem)`.
- **Share** (item work only, `mode` not `off`): `s = governor.share_state(meter, gov, governor.ledger(path, *governor.week(meter, governor.governing(meter, model), now)), model, spec["maxBudgetUsd"])`. When `s["over"]`: in mode `on`, `_refuse(..., "share", "<family> has used $<used> of about $<allowed> this week")` (two decimals); in mode `report`, append `share-would-refuse` once per family and week (`state["shareReported"] = "<family>:<week end iso>"`; skip when it already equals that) and go on.
- The ledger is computed only on this path, never on an idle tick.

`_run`:
- The run record and the `run-started` event carry `model` (the spec's) and `capUsd` (`spec["maxBudgetUsd"]`).
- After the runner returns and `_judge` has spoken: if the outcome is `stopped`, skip the governor entirely. Otherwise `hold = absorb(path, cfg, state, done, spec["model"], finished, work["kind"] == "probe")`.
- An item run with a hold: the outcome becomes `"held"`, `error` the hold's detail, and `_settle` is **not** called: the row is untouched and no attempt is counted. The run record is cleared as usual.
- An item run without a hold whose `done["tooLarge"]` is true is an ordinary failure (`_judge` already returns `failed` because `error` is set).
- A probe: `state["probe"]` is written as now, with `ok` from `probe_verdict`. `lastProbeDay` is set as now.
- The `run-finished` event gains `capUsd` and, when a hold was set, `hold: <kind>`.

`_judge` for a probe returns `("ok", None, None)` or `("failed", <error>, None)` from `probe_verdict`.

`_recover`: the `run-abandoned` event carries the record's `model` and `capUsd` (when present).

`resume(backlog_path, by, now=None)`: clears the stop switch as now. Then tries `store.tick_lock(path)` up to 20 times, 0.1 s apart; when held, loads the state and, if its hold's kind is in `OPERATOR_HOLDS`, clears it, saves the state and appends `hold-cleared` with `by`. Returns `holdCleared` and `busy` (`True` when the lock was never obtained and so nothing could be checked). The CLI prints one more line when `holdCleared` ("the hold is cleared") or `busy` ("a tick is running, so a hold could not be checked; run resume again").

`status()`'s `state` already carries `hold`. (The `budget` key arrives in Task 6.)

Update the module docstring's numbered list to the new order.

- [ ] **Step 1: Write the failing tests** in the tick test file, with a fake runner that returns canned `done` dicts (add `meter`, `firstMeter`, `violation`, `tooLarge` to the helper that builds them) and `BACKLOG_FACTORY_MACHINE_DIR` set:
  - a probe run writes the meter file and a `meter-read` event; a meter file that cannot be written yields `meter-failed` and the probe still counts as ok;
  - `probe_verdict`: a result with any text passes; an error, a timeout and no result fail;
  - a failed probe sets a `login` hold with `nextProbeAt` 10 minutes on; a tick 5 minutes later with an item waiting is refused with check `hold`; a tick 11 minutes later runs the probe; when it passes the hold is cleared (`hold-cleared`, `by: "probe"`) and the tick after that runs the item;
  - an item run whose `done` has `api_error_status: 401` ends `held`: the row's attempts are unchanged, the event's outcome is `held`, and the state has a `login` hold;
  - an item run with a `connectors` violation sets a hold no probe clears: ticks keep refusing with `hold` until `resume()`; after `resume()` returns `holdCleared: True` the next tick runs;
  - a rejected window sets a `limit` hold with `until`; no probe runs before `until`; one runs after;
  - a stopped run sets no hold and writes no meter;
  - with an item waiting, a stale meter and no probe in the last 30 minutes, the tick runs the probe first and the item on the next tick; with a probe 5 minutes ago and still no reading, the item runs;
  - reserve: a meter at 85% with a fresh reading refuses the item with check `reserve`; the probe is not refused by it;
  - share: with a hand rate, mode `on` and the ledger over, the item is refused with `share`; in mode `report` the item runs and exactly one `share-would-refuse` event is written across two ticks; with no rate, nothing is refused in either mode;
  - the order: a switched-off factory with a hold reports `disabled`; a hold inside a blackout window reports `hold`; a reserve problem outranks the machine slot (no place is taken in the queue);
  - an abandoned run's event carries `model` and `capUsd`, and the ledger charges it;
  - an idle tick computes no ledger (patch `governor.ledger` to raise and tick with nothing to do).
  In the ops test file: `resume` clears an operator hold, leaves a `login` hold alone, and reports `busy` while another descriptor holds the tick lock.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the whole suite.** Tests that assert a probe fails when the reply is not `OK` change to the new rule (a probe with a result passes); say so in your report.
- [ ] **Step 5: Commit**: `feat(factory): the tick admits runs through the governor and holds on failures that are not an item's`.

---

### Task 5: The launcher file and the doctor

**Files:**
- Modify: `skills/new-product-backlog/scripts/factory_install.py`
- Modify: `tests/new_product_backlog_factory_install_test.py`

**Interfaces:**
- Consumes: `factory.probe_verdict`, `factory.absorb`, `machine.machine_dir`, `machine.read_meter`, `store.tick_lock`.
- Produces:
  - `LAUNCHER_VERSION = 1`, `LAUNCHER_NAME = "tick.py"`, `LAUNCHER_SOURCE` (the file's text, which contains the line `LAUNCHER_VERSION = 1`).
  - `launcher_path() -> Path`: `machine.machine_dir() / LAUNCHER_NAME`.
  - `choose_copy(installed_from: str, home: Path) -> str | None` in `factory_install`, with the **same logic** inside `LAUNCHER_SOURCE` (the launcher must not import anything from the plugin: it is what finds the plugin). A test runs both on the same cases and compares.
  - `plist(...)`: `ProgramArguments` is `[python, <launcher path>, <backlog path>, <this copy's backlog.py>]`.
  - `doctor(...)` returns the checks `claude`, `api-key`, `config`, `launchd`, `login`, `usage` (six).

**Behaviour:**

The launcher (`LAUNCHER_SOURCE`), run as `python tick.py <backlog> <installed_from>`:
1. `choose_copy(installed_from, home)`:
   - if `installed_from` exists and is **not** under `<home>/.claude/plugins/cache/`, return it (a clone or a working tree stays pinned);
   - else look at `<home>/.claude/plugins/cache/product-backlog-skill/product-backlog/*/skills/new-product-backlog/scripts/backlog.py`; among version folders whose name is dot-separated whole numbers, return the one with the highest version (compared as tuples of ints);
   - else, if `installed_from` exists, return it; else `None`.
2. `None` → print `factory launcher: no copy of backlog.py was found; run "factory launchd <backlog> install" again` to stderr, exit 1.
3. When the chosen path differs from the one remembered in `<launcher's folder>/chosen-<sha1 of the backlog path, first 8 hex>.txt`, print `factory launcher: running <path>` and rewrite that file. A failure to read or write it is ignored.
4. `os.execv(sys.executable, [sys.executable, chosen, "factory", "tick", backlog])`.
The launcher is stdlib only, has no third-party or plugin import, and is under 60 lines.

`install()`: write `LAUNCHER_SOURCE` to `launcher_path()` (create the folder; mode 0o644; atomically, via a temporary file and `os.replace`) before writing the plist. Everything else as now.

`plist()`'s interpreter: when `shutil.which("python3")` resolves (`os.path.realpath`) to the same file as `sys.executable`'s realpath, use the `which` path, which survives a minor-version upgrade; otherwise `sys.executable` as now. Keep the `python=` parameter override.

`_check_job`, for a readable plist:
- `args[1]` is not `launcher_path()` (resolved) → fail: `the job was installed by an older version; install it again`.
- the launcher file is missing, or its text does not contain `LAUNCHER_VERSION = <current>` → fail: `the launcher file is missing or out of date; install it again`.
- fewer than 4 arguments → fail, `install it again`.
- `chosen = choose_copy(args[3], home)` is `None` → fail: `no copy of backlog.py can be found; install it again`.
- the interpreter is missing, or the interval differs from `tickMinutes` → as now.
- then the `launchctl print` check as now; on success the detail is `loaded; runs <chosen>`.
`_check_job` gains a `home` parameter (default `Path.home()`), passed from `doctor`.

`doctor`'s `api-key` check: collect problems from `<home>/.claude/settings.json`, `<project root>/.claude/settings.json` and `<project root>/.claude/settings.local.json` (project root as `factory._project_root`): a string `env.ANTHROPIC_API_KEY`, a string `env.ANTHROPIC_AUTH_TOKEN`, or an `apiKeyHelper`. A file that is missing or not JSON is skipped. Any problem → not ok, detail `<file>: <key> is set; a factory run would be billed to it` (several joined with `; `). Otherwise the existing ok line about the shell.

`doctor --probe`: build the spec as now, run it, then `ok, error = factory.probe_verdict(done)`. Record it: take `store.tick_lock(path)` once, without waiting. When held: load the state, call `factory.absorb(path, cfg, state, done, spec["model"], now, True)`, set `state["probe"]` and `state["lastProbeDay"]` exactly as `factory._run` does for a probe, save the state. When not held, append ` (not recorded: a tick is running)` to the check's detail. A config that could not be loaded (the `config` check failed) skips recording.

The `usage` check (always last): from `machine.read_meter()` (an `OSError` counts as empty). No window on file → ok, `no reading yet; the next probe takes one`. Otherwise detail `"<name> <N>%"` for each window, comma-separated, then `; extra usage is off` when the overage status is `"rejected"`, `; extra usage is ON: switch it off in your Claude account` (and not ok) when the overage record exists with any other status, nothing when there is no overage record.

- [ ] **Step 1: Write the failing tests** (fake `home`, fake `run` for `launchctl`, temporary machine dir, fake runner for the probe):
  - `choose_copy`: a working-tree path that exists is returned even when the cache has versions; a cache path that still exists loses to a higher version in the cache; versions `0.9.0`, `0.13.0`, `0.14.0` → `0.14.0`; a folder named `latest` is ignored; a cache path that is gone with an empty cache → `None`; a working-tree path that is gone falls back to the cache.
  - The launcher's own copy agrees: write `LAUNCHER_SOURCE` to a temporary file, load it with `importlib.util` (guard its `main` behind `if __name__ == "__main__":`), and compare its `choose_copy` with `factory_install.choose_copy` on every case above.
  - Running the launcher with a fake `backlog.py` (a script that writes its `argv` to a file) executes it with `factory tick <backlog>`; the "running" line is printed the first time and not the second; with nothing to choose it exits 1.
  - `install` writes the launcher and a plist whose `ProgramArguments` has four entries in the stated order.
  - `_check_job`: an old-form plist (`args[1]` is a `backlog.py`) fails with "older version"; a missing or outdated launcher file fails; a good one passes with `runs <path>`.
  - `api-key`: each of the three keys in each of the three files fails the check and names the file; a damaged settings file is skipped; a key only in the shell stays ok.
  - `--probe`: a passing probe writes `state["probe"]`, `lastProbeDay` and the meter; the next `doctor` without `--probe` reports the login ok; a passing probe clears a `login` hold; when the tick lock is held the detail says it was not recorded and the state is unchanged; a probe whose reply is not "OK" still passes.
  - `usage`: no reading; a reading with extra usage off; with it on (not ok).
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the whole suite.** The CLI tests that count doctor's checks or parse the plist need the new shapes.
- [ ] **Step 5: Commit**: `feat(factory): the launchd job follows plugin upgrades; doctor checks settings files, records its probe and reports usage`.

---

### Task 6: Budget in the status and in `factory status`

**Files:**
- Modify: `skills/new-product-backlog/scripts/factory_governor.py`, `tests/new_product_backlog_factory_governor_test.py`
- Modify: `skills/new-product-backlog/scripts/factory.py` (`status`), `tests/new_product_backlog_factory_ops_test.py`
- Modify: `skills/new-product-backlog/scripts/backlog.py` (`_factory_lines`), `tests/new_product_backlog_factory_cli_test.py`
- Modify: `skills/new-product-backlog/scripts/server.py` (docstring only, unless a test shows more is needed), `tests/new_product_backlog_server_test.py`

**Interfaces:**
- Consumes: Tasks 2 to 4.
- Produces:
  - `governor.budget(backlog_path, cfg: dict, meter: dict, now: datetime) -> dict`:
    ```
    {"windows": [{"name", "percent": int, "resetsAt", "at", "ageMinutes": int, "threshold": int, "status"}],   # sorted by name
     "models":  [{"family", "costUsd", "estimatedUsd", "runs", "sharePercent", "window",
                  "usedPercent": float-or-None,      # points of the window this project has used: costUsd / usdPerPoint
                  "rate": {"usdPerPoint", "source", "samples"} or None}],                                     # sorted by family
     "overage": {"status", "using", "at"} or None,
     "shareMode": "off" | "report" | "on",
     "week": {"start": iso, "end": iso},
     "meterMaxAgeMinutes": int}
    ```
    `models` has one row per family in this week's ledger. The week is `governor.week(meter, [non-five-hour windows on file], now)`. `usedPercent` is rounded to one decimal.
  - `factory.status()` gains `"budget"`. A failure to read the meter or the ledger (`OSError`, `core.BacklogError`) gives `"budget": None`; the status must still be returned.
  - `_factory_lines(status)` (CLI): the head line and extra lines below.

**Behaviour of `_factory_lines`:** the head's order becomes: off; stopped; running; **on hold**; error; blackout; waiting for the machine; **waiting for budget**; idle.
- hold: `on hold (<kind>): <detail>` and, for a kind that a probe ends, `; next check at <nextProbeAt>`; for an operator kind, `; run "factory resume" when it is fixed`.
- waiting for budget (`refused.check` is `reserve` or `share`): `waiting for budget, <detail>`.
After the login-probe line and before `items:`:
- `account: <name> <N>% (resets <resetsAt>, read <M> min ago)` per window, or `account: no reading yet`;
- `this week: <family> $<cost> in <runs> run(s)` per family, with `, about <usedPercent>% of the week (share <sharePercent>%)` when `usedPercent` is known; nothing when the ledger is empty;
- when `budget` is `None`: `account: the budget could not be read`.
Money is printed with two decimals.

- [ ] **Step 1: Write the failing tests:** `budget` for an empty project and empty meter (empty lists, the ISO week); with a meter and a ledger (rows, `usedPercent` with a hand rate, `None` without a rate); `status()` returns `budget` and survives a meter read that raises; `_factory_lines` for each new head, each extra line, and the unchanged four-line output's order when there is no reading and no ledger (the new `account: no reading yet` line is added between the probe line and `items:`); the server's `GET /api/factory` body includes `budget` and `state.hold`, and `PUT /api/factory/config` accepts a changed `governor` block and rejects a bad one with the validator's message.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.** Add the two routes' new fields to `server.py`'s route docstring.
- [ ] **Step 4: Run the whole suite.**
- [ ] **Step 5: Commit**: `feat(factory): budget figures in the status and in factory status`.

---

### Task 7: The Budget panel and the new health states

**Files:**
- Modify: `skills/new-product-backlog/templates/editor.html`
- Modify: `tests/editor_prompts.test.mjs`

**Interfaces:**
- Consumes: `GET /api/factory`'s `budget` and `state.hold` (Task 6).
- Produces:
  - `factoryHealth(status, nowMs)`: two more states.
  - a new pure helper between `// <fxBudgetRows>` and `// </fxBudgetRows>`: `fxBudgetRows(budget, nowMs) -> {windows: [{name, text, tone}], models: [{family, text}], notes: [string]}`.
  - a panel with id `fx-budget`, placed after the "Needs you" panel and before the board.

**Behaviour:**

`factoryHealth` precedence becomes: off, stale, stopped, running, **hold**, error (last tick failed), error (login check failed), blackout, waiting (machine), **waiting (budget)**, idle.
- hold (`status.state.hold` is an object): `{state: "hold", label: "On hold", detail}`. Detail by kind:
  - `limit`: `"The plan's usage limit was reached. The factory checks again at <nextProbeAt>."`
  - `login`: `"Unattended runs cannot log in: <detail>. The factory checks again at <nextProbeAt>."`
  - `start`: `"A run could not be started: <detail>. The factory checks again at <nextProbeAt>."`
  - `service`: `"The service is failing: <detail>. The factory checks again at <nextProbeAt>."`
  - `api-billing`, `overage`, `connectors`: `"<detail>. Nothing runs until you fix it and press Resume."`, with the first letter of the detail in upper case.
  With a hold set, the "login check failed" error state is not used (the hold says it).
- waiting for budget (`refused.check` is `"reserve"` or `"share"`): `{state: "waiting", label: "Waiting for budget", detail: "Not starting work: <refused.detail>."}`.
Give the `hold` state the same visual treatment as `error` (reuse its class or add `hold` beside it in the CSS rule). The Resume button must be shown when the state is `hold` and the kind is one of the three operator kinds, as well as when stopped.

`fxBudgetRows(budget, nowMs)`:
- `budget` is null or missing (an editor server that has not been restarted since 0.13.0 sends none) → `{windows: [], models: [], notes: ["The budget could not be read."]}`.
- each window → `name` and `text`: `"<percent>% used, resets <resetsAt>, read <N> min ago (reserve at <threshold>%)"`; `N` from `at` and `nowMs` (do not trust `ageMinutes`, the page may be old); `tone`: `"bad"` when the status is `rejected` or `percent >= threshold`, `"warn"` when the reading is older than `meterMaxAgeMinutes`, else `"ok"`.
- no windows → note `"No usage reading yet. The next probe takes one."`
- each model → `text`: `"$<cost, two decimals> in <runs> run(s)"`, plus `", about <usedPercent>% of the week (share <sharePercent>%)"` when `usedPercent` is not null, else `", share not known yet (<samples> of 5 samples)"`; when `estimatedUsd > 0` add `"; $<estimated> of it is an estimate for runs that returned no usage"`; when the rate's source is `"hand"` add `"; rate set by hand"`.
- notes, in order: when `shareMode` is `"report"`: `"The project share is in report-only mode: it logs what it would refuse and blocks nothing."`; `"off"`: `"The project share is switched off."`; when `overage` exists and its status is `"rejected"`: `"Extra usage is off."`; when it exists with another status: `"Extra usage is ON. Switch it off in your Claude account."`; always last: `"All figures are estimates."`

The panel (`fxBudgetPanel(fx)`) is built with `fxPanel` and `h()`: the title "Budget", a sub-line with the week (`"This account's week: <start> to <end>"`), a table or list of the window rows (apply a class from `tone`), the model rows, and the notes as a detail list. `renderFactory` places it after "Needs you".

- [ ] **Step 1: Write the failing tests** in `tests/editor_prompts.test.mjs`, following how it extracts and evals `factoryHealth`:
  - `factoryHealth`: each of the seven hold kinds' detail text; a hold outranks "last tick failed" and suppresses "login check failed"; running outranks a hold; `refused.check` of `reserve` and of `share` give "Waiting for budget"; the existing cases still pass.
  - `fxBudgetRows`: null budget; no windows; a window at 85% with threshold 80 is `bad`; a rejected window is `bad`; a stale reading is `warn`; a fresh one is `ok` with the exact text; a model with and without `usedPercent`; the estimate clause; the hand-rate clause; the notes for each share mode and each overage state; the last note.
  Keep the `console.log("editor_prompts.test.mjs: all assertions passed");` line last.
- [ ] **Step 2: Run them and see them fail**: `node tests/editor_prompts.test.mjs`
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Check the page in a browser.** Start a server on a throwaway backlog in a temporary directory on a free port that is **not** 8770 or 8780 (`python3 skills/new-product-backlog/scripts/backlog.py serve <tmp>/docs/backlog/product-backlog.json --port <free> --no-commit`, with `BACKLOG_FACTORY_MACHINE_DIR` pointing at a temporary folder in which you have written a `meter.json` by hand, and a hand-written `state.json` with a hold). Drive it in headless Chrome over CDP as the project's CLAUDE.md describes, open `#factory`, and confirm: `#fx-budget` exists and shows the window row and the notes; `#fx-health` shows "On hold"; the Resume button is present for an operator hold. Stop the server and Chrome. Report the lines you observed.
- [ ] **Step 5: Run the whole suite, then commit**: `feat(editor): a Budget panel, and on-hold and waiting-for-budget states in the Factory tab`.

---

### Task 8: Docs and the release

**Files:**
- Modify: `README.md`, `skills/new-product-backlog/SKILL.md`, `CLAUDE.md`
- Modify: `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`
- Modify: `docs/superpowers/specs/2026-12-14-agentic-factory-design.md` (the carried-forward table only)

**Interfaces:**
- Consumes: everything above, as built. Read the code, not this plan, for the facts you document.
- Produces: version `0.14.0` in all three fields. `backlog.py`'s `__version__` stays `1.2` (no subcommand or flag was added; confirm that by reading `backlog.py`'s parser, and if one was added, stop and report it instead of bumping).

**Content:**

`README.md`, in "The backlog factory":
- what the governor does, in a short paragraph and a table of the admission checks in order (switched off, stop switch, hold, blackout, account reserve, project share, machine slot) with what each refuses on;
- holds: the table of kinds, what sets each and what ends it, and that a hold never counts against an item;
- lean runs: what a factory run does not load (personal plugins, hooks, MCP connectors) and why, and that project settings and the project's own skills still load;
- the `governor` config block with each setting's meaning and default; that the project share starts in report-only mode and does nothing until a rate is known (5 samples, or `ratePerPoint` set by hand);
- the Budget panel and the new `factory status` lines;
- the launchd job: it runs through `~/.claude/product-backlog-factory/tick.py`, follows plugin upgrades, stays pinned for a clone or a working tree; **a job installed by 0.13.0 must be installed again** (`factory launchd <path> install`), and `factory doctor` says so;
- `doctor`: the six checks.
Keep the section's existing voice; remove or correct anything the code no longer does (the probe no longer needs the reply "OK"; `doctor --probe` now records its result).

`skills/new-product-backlog/SKILL.md`, in "The factory launcher": the same facts in the brief form that file uses.

`CLAUDE.md`, in "The factory: code sequences, a model judges", add bullets (and fix any existing bullet the code no longer matches):
- every run is lean (`--setting-sources project`, `--strict-mcp-config` with an empty config, `ENABLE_CLAUDEAI_MCP_SERVERS=false`); a stage that needs a plugin names it in `pluginDirs`; never remove these to "make a skill available";
- the runner kills a run on three findings (API-key billing, extra usage, an MCP server it was not given) and those holds end only by `factory resume`;
- a failure that is not the item's fault is a hold, never an attempt; `governor.classify` is the one place that decides; an unrecognised failure stays the item's;
- the meter and the rate samples are account facts and live in the machine folder (`meter.json`), written only through `machine.update_meter`; the ledger is always computed from the event log, never stored;
- a bookkeeping failure in the governor never changes a run's outcome;
- the probe is also the meter reading; it passes on any result object;
- the launcher file `tick.py` holds its own copy of `choose_copy` on purpose (it cannot import the plugin it is finding); a test keeps the two in step; bump `LAUNCHER_VERSION` when its text changes;
- the headless facts for the stream were checked on 2026-12-15 and are at the top of `factory_runner.py`.

The umbrella spec's "Carried forward from sub-project 1's review" table: for the four rows assigned to sub-project 2, change the "Settle in" cell to `2 (done in 0.14.0)`. Change nothing else there.

- [ ] **Step 1:** Read `factory_governor.py`, `factory_runner.py`'s docstring, `factory.py`'s `_admit` and `absorb`, `factory_install.py` and `backlog.py`'s `_factory_lines` and parser.
- [ ] **Step 2:** Write the docs.
- [ ] **Step 3:** Bump the three version fields and verify:
  ```bash
  python3 -c '
  import json
  pv = json.load(open(".claude-plugin/plugin.json"))["version"]
  m  = json.load(open(".claude-plugin/marketplace.json"))
  assert pv == m["metadata"]["version"] == m["plugins"][0]["version"], "version fields out of sync"
  print("all three in sync at", pv)'
  ```
  Expected: `all three in sync at 0.14.0`.
- [ ] **Step 4:** Run the whole suite (a test may quote the version or README text).
- [ ] **Step 5: Commit**: `docs(factory): the governor; release 0.14.0`.

---

## After the last task (the controller, not a subagent)

0. Before Task 1: the two pilot launchd jobs run this working tree, so they are uninstalled for the length of the build (`factory launchd <path> uninstall`) and no half-built code is run by launchd.
1. Final whole-branch review on the most capable model; one fix round for its findings.
2. Run the four suites; push.
3. Upgrade the two pilot factories: `factory launchd <path> install` for this repo and for nibmate, `factory doctor <path> --probe` for each, start one tick under launchd for each, restart the editors so their servers send `budget`, and read `factory status` and the tab.
