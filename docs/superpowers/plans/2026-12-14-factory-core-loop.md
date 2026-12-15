# Backlog Factory, Sub-project 1: Core Loop and Factory Tab — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A launcher (`backlog.py factory tick`) that launchd runs every ten minutes, with a lock, a stop switch, blackout windows, a run slot shared by every factory on the machine, an event log that rotates and purges itself, per-item factory state on the backlog row, a daily headless login probe, and a Factory tab in the editor that shows all of it.

**Architecture:** Plain Python decides everything; a model is started only through one injected `runner` function, so the whole loop is unit-tested with a fake. Seven small stdlib modules sit beside `core.py`, each with one job (windows, store, events, runner, tick, install, machine). The editor server gains read and write routes over the same modules, and `editor.html` gains a third tab. No real stage skill exists yet: this sub-project ships the engine, the daily probe as its one real run, and the stage-handler contract that sub-projects 3 to 6 plug into.

**Tech Stack:** Python 3.9+ stdlib only (`fcntl`, `zoneinfo`, `plistlib`, `gzip`, `subprocess`), the existing `editor.html` (vanilla JS, `h()` helper), Node's built-in test style (`node tests/*.mjs`), `unittest`, macOS launchd.

**Spec:** `docs/superpowers/specs/2026-12-14-agentic-factory-design.md`. Evidence: `reports/Agentic software factory best practices.md`.

## Global Constraints

- Pure stdlib on both sides. No pip, no npm, no test-runner config.
- Work directly on `main` (project rule). Commit after every task. Push only at the end of Task 15, after all four suites pass.
- `skills/new-product-backlog/` is symlinked into the maintainer's live editors (ports 8770 and 8780). An edit to `editor.html` is served to them at once; a `server.py` change is not, until they restart. Never leave `editor.html` in a state that throws at load. Do not restart those services; Task 15 tells the maintainer they need one.
- The backlog JSON is written only through `core`. Never Edit, Write or `sed` it.
- Commit the factory's own files by explicit path only, through `gitsync.Committer`. Never `git add -A`, `git add .`, `commit -a`, never push from code, never `--no-verify`.
- `backlog.py` subcommands take the backlog path as a positional argument. For the new group the shape is `backlog.py factory <action> <path> [...]`.
- `editor.html`: build DOM with `h()` and `textContent`, never `innerHTML` with data. `function () {}`, not arrows. Two-space indent. A pure helper between `// <name>` and `// </name>` sentinels must reference nothing outside itself.
- All factory timestamps are UTC, written `YYYY-MM-DDTHH:MM:SSZ`.
- Never start a real `claude` run from a test. Tests pass a fake runner or a fake binary.
- From Task 14 on, a test that ticks sets `BACKLOG_FACTORY_MACHINE_DIR` to a temporary directory, so it never touches the real machine folder or a real factory's place in the queue.
- CLI interface version goes `1.1` → `1.2`. Plugin version goes `0.12.0` → `0.13.0` in all three fields.
- Tests to run before the push (all four):
  ```bash
  node tests/editor_filters.test.mjs && node tests/editor_prompts.test.mjs && \
  node tests/parse_feature_cell.test.mjs && \
  python3 -m unittest discover -s tests -p "*_test.py"
  ```
  Do not pipe the test command into `tail` before a commit; a pipe hides the exit code.

## Decisions settled here (the spec left them to this sub-project)

**File names.** With `D` the directory holding `product-backlog.json`:

| Path | In git? | Holds |
|---|---|---|
| `D/factory/config.json` | committed | the project's factory settings |
| `D/factory/.gitignore` | committed | ignores everything below |
| `D/factory/state.json` | ignored | last tick, current run, last refusal, last probe |
| `D/factory/events-YYYY-MM.jsonl` | ignored | the event log, one file per UTC month |
| `D/factory/events-YYYY-MM.jsonl.gz` | ignored | a compressed month |
| `D/factory/summary.json` | ignored | per-day totals rolled up before compression; kept |
| `D/factory/tick.lock` | ignored | the project's tick lock (`flock`) |
| `D/factory/stop` | ignored | the stop switch; exists means stopped |
| `D/factory/runs/<run-id>/result.json` | ignored | a stage run's result file; removed after 7 days |
| `D/factory/launchd.log` | ignored | launchd's stdout and stderr for the job; trimmed at 1 MB |

**The machine folder.** One folder per user, outside every project: `~/.claude/product-backlog-factory/` (or `$BACKLOG_FACTORY_MACHINE_DIR`). It is shared by every factory on the computer and holds nothing a project owns.

| Path | Holds |
|---|---|
| `config.json` | optional, written by hand: `{"maxConcurrentRuns": 1}` |
| `queue.json` | which factories are waiting for a run slot and since when; which hold one |
| `queue.lock` | a lock held for milliseconds around `queue.json` |
| `slot-1.lock` … `slot-N.lock` | the run slots; a tick holds one for a whole run (`flock`) |

**Several factories on one computer.** One model run at a time across all of them, taken in turn (spec decision 12). The launchd jobs are not staggered: every job is loaded at login, so ticks fire together, and that is harmless because a tick that starts no run costs one short Python process. The limit is on runs.

**Schema version.** A new backlog file is still written as version 1. The file becomes version 2 the first time an item is given a `factory` object, and stays 2. A project that never uses the factory keeps a file every older copy of the CLI can read.

**The login test.** A daily probe: one `claude -p "Reply with exactly: OK"` on the cheapest model with no tools, started by the tick like any other run. Its outcome, usage and the login's expiry date are recorded. One probe started by the launchd job is the test (spec decision 13; a week of probes was asked for at first); `factory doctor` reports it.

**What a headless run returns** (checked on 2026-12-14 against Claude Code 2.1.327 with one live run): `--output-format json` prints one object with `type: "result"`, `subtype`, `is_error`, `result`, `total_cost_usd`, `num_turns`, `duration_ms`, `session_id`, `credential_expires_at`, and `modelUsage`, a map of model id to `inputTokens`, `outputTokens`, `cacheReadInputTokens`, `cacheCreationInputTokens`, `costUSD`. The flags `--max-turns`, `--max-budget-usd`, `--permission-mode`, `--permission-prompts none`, `--session-id`, `--tools ""` and `--settings` are all accepted. Stdin must be closed or the CLI waits three seconds for it.

**Out of this sub-project:** the governor's account-reserve and project-share checks (sub-project 2), every real stage skill, the daily selection, decisions, Telegram, worktrees, the `/backlog-setup` factory step, and the auditor.

## File Structure

All new Python lives in `skills/new-product-backlog/scripts/`, flat, like the modules already there.

| File | Responsibility |
|---|---|
| `core.py` (modify) | The optional `factory` object on an item, schema versions 1 and 2, `set_factory`, and `write_lock`, a cross-process lock for one load-modify-save. |
| `schema/product-backlog.schema.json` (modify) | The same shape, for the editor. |
| `factory_windows.py` (new) | Blackout windows: validate, is one active, when does the next start, may a run of N seconds start now. Pure functions of a datetime. |
| `factory_store.py` (new) | Paths, the `.gitignore`, config (defaults, validation, load, save), the state file, the stop switch, the tick lock, UTC time helpers. |
| `factory_events.py` (new) | Append an event, read recent ones, per-day totals, and upkeep: roll into the summary, compress, delete. |
| `factory_runner.py` (new) | Start one `claude -p` run with a scrubbed environment and a hard timeout; parse its result. Knows nothing about the backlog. |
| `factory.py` (new) | The tick: lock, recover, upkeep, admission, pick work, run, judge, settle. Also `stop`, `resume`, `set_stage`, `leave`, `status`. |
| `factory_install.py` (new) | The launchd job (label, plist, install, uninstall) and `doctor`. |
| `factory_machine.py` (new) | The run slot and waiting list shared by every factory on the machine. Knows nothing about the backlog. |
| `backlog.py` (modify) | The `factory` subcommand group; version 1.2; mutating commands take `core.write_lock`. |
| `prioritize.py` (modify) | `owned_paths()` gains the factory's two committed files. |
| `server.py` (modify) | `GET /api/factory`, `POST /api/factory/stop`, `POST /api/factory/resume`, `PUT /api/factory/config`; handlers take `core.write_lock`. |
| `templates/editor.html` (modify) | The Factory tab, `factoryHealth()` pure helper, generalised `setView()`. |

Tests, one file per module: `tests/new_product_backlog_factory_row_test.py`, `..._write_lock_test.py`, `..._factory_windows_test.py`, `..._factory_store_test.py`, `..._factory_events_test.py`, `..._factory_runner_test.py`, `..._factory_tick_test.py`, `..._factory_ops_test.py`, `..._factory_cli_test.py`, `..._factory_install_test.py`, `..._factory_machine_test.py`; additions to `tests/new_product_backlog_server_test.py`, `tests/new_product_backlog_schema_test.py`, `tests/new_product_backlog_prioritize_test.py`, `tests/new_product_backlog_core_test.py` and `tests/editor_prompts.test.mjs`.

Every new Python test file starts with this header (shown once here, repeated in each task):

```python
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))
```

---

### Task 1: The `factory` object on a backlog row

**Files:**
- Modify: `skills/new-product-backlog/scripts/core.py`
- Modify: `skills/new-product-backlog/schema/product-backlog.schema.json`
- Modify: `tests/new_product_backlog_schema_test.py`
- Modify: `tests/new_product_backlog_core_test.py:84-86`
- Test: `tests/new_product_backlog_factory_row_test.py` (create)

**Interfaces:**
- Consumes: nothing new.
- Produces:
  - `core.SCHEMA_VERSION = 1`, `core.FACTORY_SCHEMA_VERSION = 2`, `core.SCHEMA_VERSIONS = (1, 2)`
  - `core.OPTIONAL_ITEM_KEYS = ("factory",)`
  - `core.FACTORY_STAGES = ("groom", "triage", "questions", "decide", "build", "verify", "review", "merge", "docs", "done", "parked")`
  - `core.FACTORY_REQUIRED = ("stage", "stageSince", "attempts")`, `core.FACTORY_OPTIONAL = ("lastError", "parkedFrom", "parkedReason")`
  - `core.set_factory(data: dict, item_id: str, factory: dict | None, _updated_at: str | None = None) -> dict` — sets or removes the object, sets `data["schemaVersion"] = 2` when setting, validates, returns the item. Raises `BacklogError` and leaves `data` untouched if invalid.

- [ ] **Step 1: Write the failing tests**

Create `tests/new_product_backlog_factory_row_test.py`:

```python
"""The optional `factory` object on a backlog item, and the schema version it
requires."""
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import core  # noqa: E402

F = {"stage": "groom", "stageSince": "2026-12-14T15:00:00Z", "attempts": {}}


def _data():
    data = {"schemaVersion": 1, "items": []}
    core.add_item(data, name="A", _now="2026-12-14T10:00:00-05:00")
    return data


class FactoryRowTest(unittest.TestCase):
    def test_set_factory_bumps_the_schema_version(self):
        data = _data()
        item = core.set_factory(data, "BL-001", dict(F))
        self.assertEqual(data["schemaVersion"], 2)
        self.assertEqual(item["factory"], F)
        self.assertEqual(list(item)[-1], "factory")
        self.assertEqual(core.validate(data), [])

    def test_versions_1_and_2_are_valid_without_factory_objects(self):
        self.assertEqual(core.validate({"schemaVersion": 1, "items": []}), [])
        self.assertEqual(core.validate({"schemaVersion": 2, "items": []}), [])

    def test_unknown_version_is_a_problem(self):
        problems = core.validate({"schemaVersion": 3, "items": []})
        self.assertTrue(any("schemaVersion" in p for p in problems))

    def test_a_factory_object_needs_version_2(self):
        data = _data()
        data["items"][0]["factory"] = dict(F)
        self.assertTrue(any("must be 2" in p for p in core.validate(data)))

    def test_edit_keeps_the_factory_object(self):
        data = _data()
        core.set_factory(data, "BL-001", dict(F))
        item = core.edit_item(data, "BL-001", priority="high")
        self.assertEqual(item["factory"], F)
        self.assertEqual(core.validate(data), [])

    def test_removing_the_object_keeps_version_2(self):
        data = _data()
        core.set_factory(data, "BL-001", dict(F))
        item = core.set_factory(data, "BL-001", None)
        self.assertNotIn("factory", item)
        self.assertEqual(data["schemaVersion"], 2)
        self.assertEqual(core.validate(data), [])

    def test_optional_fields(self):
        data = _data()
        parked = dict(F, stage="parked", parkedFrom="groom", parkedReason="x",
                      lastError="y", attempts={"groom": 2})
        self.assertEqual(core.set_factory(data, "BL-001", parked)["factory"], parked)

    def test_bad_objects_are_refused_and_change_nothing(self):
        bad = [
            "text",
            {"stage": "groom"},
            dict(F, stage="nope"),
            dict(F, extra=1),
            dict(F, stageSince=""),
            dict(F, attempts={"groom": -1}),
            dict(F, attempts={"nope": 1}),
            dict(F, attempts={"groom": True}),
            dict(F, parkedFrom="nope"),
            dict(F, lastError=3),
        ]
        for factory in bad:
            data = _data()
            with self.assertRaises(core.BacklogError, msg=repr(factory)):
                core.set_factory(data, "BL-001", factory)
            self.assertNotIn("factory", data["items"][0])
            self.assertEqual(data["schemaVersion"], 1)

    def test_unknown_item(self):
        with self.assertRaises(core.BacklogError):
            core.set_factory(_data(), "BL-999", dict(F))


if __name__ == "__main__":
    unittest.main()
```

In `tests/new_product_backlog_schema_test.py`, replace `test_schema_properties_cover_exactly_the_item_keys` and add one test after it:

```python
    def test_schema_properties_cover_exactly_the_item_keys(self):
        self.assertEqual(set(ITEM["properties"].keys()),
                         set(core.ITEM_KEYS) | set(core.OPTIONAL_ITEM_KEYS))

    def test_factory_object_matches_core(self):
        factory = ITEM["properties"]["factory"]
        self.assertEqual(factory["properties"]["stage"]["enum"], list(core.FACTORY_STAGES))
        self.assertEqual(factory["properties"]["parkedFrom"]["enum"], list(core.FACTORY_STAGES))
        self.assertEqual(set(factory["required"]), set(core.FACTORY_REQUIRED))
        self.assertEqual(set(factory["properties"]),
                         set(core.FACTORY_REQUIRED) | set(core.FACTORY_OPTIONAL))
        self.assertIs(factory["additionalProperties"], False)
        self.assertEqual(SCHEMA["properties"]["schemaVersion"]["enum"],
                         list(core.SCHEMA_VERSIONS))
```

In `tests/new_product_backlog_core_test.py`, `test_bad_schema_version` uses version 2, which becomes valid. Change the `2` to `3`:

```python
    def test_bad_schema_version(self):
        problems = core.validate({"schemaVersion": 3, "items": []})
        self.assertTrue(any("schemaVersion" in p for p in problems))
```

- [ ] **Step 2: Run the tests to see them fail**

Run: `python3 -m unittest tests/new_product_backlog_factory_row_test.py tests/new_product_backlog_schema_test.py -v`
Expected: errors such as `AttributeError: module 'core' has no attribute 'set_factory'` and `AttributeError: ... 'OPTIONAL_ITEM_KEYS'`.

- [ ] **Step 3: Implement in `core.py`**

Replace the line `SCHEMA_VERSION = 1` with:

```python
SCHEMA_VERSION = 1            # what a new file is created with
FACTORY_SCHEMA_VERSION = 2    # required once any item carries a factory object
SCHEMA_VERSIONS = (SCHEMA_VERSION, FACTORY_SCHEMA_VERSION)
```

After the `ITEM_KEYS = (...)` block, add:

```python
# Present only on items the backlog factory is working on. Written after the
# ITEM_KEYS, in this order.
OPTIONAL_ITEM_KEYS = ("factory",)
FACTORY_STAGES = ("groom", "triage", "questions", "decide", "build", "verify",
                  "review", "merge", "docs", "done", "parked")
FACTORY_REQUIRED = ("stage", "stageSince", "attempts")
FACTORY_OPTIONAL = ("lastError", "parkedFrom", "parkedReason")
```

In `_validate_item`, replace the `extra = ...` line and add the factory check just before `return problems`:

```python
    extra = [k for k in item if k not in ITEM_KEYS and k not in OPTIONAL_ITEM_KEYS]
```

```python
    if "factory" in item:
        problems.extend(_validate_factory(item["factory"], prefix))

    return problems
```

Add this function directly after `_validate_item`:

```python
def _validate_factory(factory: object, prefix: str) -> list[str]:
    p = f"{prefix}.factory"
    if not isinstance(factory, dict):
        return [f"{p}: must be an object"]
    problems: list[str] = []
    missing = [k for k in FACTORY_REQUIRED if k not in factory]
    if missing:
        problems.append(f"{p}: missing required field(s): {', '.join(missing)}")
    extra = [k for k in factory if k not in FACTORY_REQUIRED and k not in FACTORY_OPTIONAL]
    if extra:
        problems.append(f"{p}: unknown field(s): {', '.join(extra)}")
    if "stage" in factory and factory["stage"] not in FACTORY_STAGES:
        problems.append(f"{p}.stage: must be one of {', '.join(FACTORY_STAGES)}")
    if "stageSince" in factory and not (
            isinstance(factory["stageSince"], str) and factory["stageSince"]):
        problems.append(f"{p}.stageSince: must be a non-empty string")
    if "attempts" in factory:
        attempts = factory["attempts"]
        ok = isinstance(attempts, dict) and all(
            k in FACTORY_STAGES and isinstance(v, int) and not isinstance(v, bool) and v >= 0
            for k, v in attempts.items())
        if not ok:
            problems.append(f"{p}.attempts: must map stage names to whole counts")
    for k in ("lastError", "parkedReason"):
        if k in factory and not isinstance(factory[k], str):
            problems.append(f"{p}.{k}: must be a string")
    if "parkedFrom" in factory and factory["parkedFrom"] not in FACTORY_STAGES:
        problems.append(f"{p}.parkedFrom: must be one of {', '.join(FACTORY_STAGES)}")
    return problems
```

In `validate`, replace the two `schemaVersion` lines and add the version-2 rule after the per-item loop:

```python
    version = data.get("schemaVersion")
    if version not in SCHEMA_VERSIONS:
        problems.append("schemaVersion: must be 1 or 2")
    items = data.get("items")
    if not isinstance(items, list):
        return problems + ["items: must be an array"]
    for i, item in enumerate(items):
        problems.extend(_validate_item(item, i))
    if version == SCHEMA_VERSION and any(
            isinstance(it, dict) and "factory" in it for it in items):
        problems.append("schemaVersion: must be 2 when an item has a factory object")
    problems.extend(_validate_integrity(items))
    return problems
```

Replace `_ordered`:

```python
def _ordered(item: dict) -> dict:
    """Return the item with keys in canonical order: ITEM_KEYS, then any
    optional keys it has."""
    out = {k: item[k] for k in ITEM_KEYS}
    for k in OPTIONAL_ITEM_KEYS:
        if k in item:
            out[k] = item[k]
    return out
```

Add after `discard_item`:

```python
def set_factory(data: dict, item_id: str, factory: dict | None,
                _updated_at: str | None = None) -> dict:
    """Set an item's factory object, or remove it with None. Setting one makes
    the file schema version 2. Raises (leaving `data` untouched) if the result
    would be invalid. Returns the item."""
    idx = _find_index(data, item_id)
    current = dict(data["items"][idx])
    version = data.get("schemaVersion", SCHEMA_VERSION)
    if factory is None:
        current.pop("factory", None)
    else:
        current["factory"] = factory
        version = FACTORY_SCHEMA_VERSION
    current["updatedAt"] = _updated_at or now_iso()

    candidate_items = list(data["items"])
    candidate_items[idx] = current
    problems = validate({"schemaVersion": version, "items": candidate_items})
    if problems:
        raise BacklogError("cannot set factory state:\n  - " + "\n  - ".join(problems))
    data["schemaVersion"] = version
    data["items"][idx] = _ordered(current)
    return data["items"][idx]
```

- [ ] **Step 4: Update the JSON schema**

In `skills/new-product-backlog/schema/product-backlog.schema.json`, replace the `schemaVersion` line with:

```json
    "schemaVersion": { "type": "integer", "enum": [1, 2] },
```

and add a `factory` property after `"updatedAt": { "type": "string" }` (add a comma after that line):

```json
        "updatedAt": { "type": "string" },
        "factory": {
          "type": "object",
          "additionalProperties": false,
          "required": ["stage", "stageSince", "attempts"],
          "properties": {
            "stage": {
              "type": "string",
              "enum": ["groom", "triage", "questions", "decide", "build", "verify",
                       "review", "merge", "docs", "done", "parked"]
            },
            "stageSince": { "type": "string", "minLength": 1 },
            "attempts": {
              "type": "object",
              "additionalProperties": { "type": "integer", "minimum": 0 }
            },
            "lastError": { "type": "string" },
            "parkedFrom": {
              "type": "string",
              "enum": ["groom", "triage", "questions", "decide", "build", "verify",
                       "review", "merge", "docs", "done", "parked"]
            },
            "parkedReason": { "type": "string" }
          }
        }
```

- [ ] **Step 5: Run the tests to see them pass**

Run: `python3 -m unittest discover -s tests -p "*_test.py"`
Expected: `OK`. Every earlier test still passes; the new file adds 9 tests.

- [ ] **Step 6: Commit**

```bash
git add tests/new_product_backlog_factory_row_test.py
git commit -m "feat(factory): optional factory object on a backlog row, schema version 2" -- \
  skills/new-product-backlog/scripts/core.py \
  skills/new-product-backlog/schema/product-backlog.schema.json \
  tests/new_product_backlog_factory_row_test.py \
  tests/new_product_backlog_schema_test.py tests/new_product_backlog_core_test.py
```

---

### Task 2: A cross-process write lock for the backlog

The launcher and the editor server are separate processes that both do load-modify-save on the backlog. Today's only lock is inside the server process. This task adds a lock both can take.

**Files:**
- Modify: `skills/new-product-backlog/scripts/core.py`
- Modify: `skills/new-product-backlog/scripts/server.py` (five `with lock:` sites)
- Modify: `skills/new-product-backlog/scripts/backlog.py` (`add`, `edit`, `discard`, `rm`)
- Test: `tests/new_product_backlog_write_lock_test.py` (create)

**Interfaces:**
- Consumes: nothing.
- Produces: `core.write_lock(path)` — a context manager. Holds an exclusive `flock` on the backlog's **directory** (no lock file is created) for the body. Blocks until free. Not re-entrant: take it once, at the outermost level of a load-modify-save. A no-op where `fcntl` does not exist.

- [ ] **Step 1: Write the failing test**

Create `tests/new_product_backlog_write_lock_test.py`:

```python
"""core.write_lock excludes a second process for the length of a write."""
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import core  # noqa: E402

HOLDER = (
    "import sys, time\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "import core\n"
    "from pathlib import Path\n"
    "with core.write_lock(sys.argv[2]):\n"
    "    Path(sys.argv[3]).write_text('held')\n"
    "    time.sleep(0.6)\n"
)


class WriteLockTest(unittest.TestCase):
    def test_a_second_process_waits_for_the_first(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "product-backlog.json"
            core.init(path)
            marker = Path(d) / "held"
            holder = subprocess.Popen(
                [sys.executable, "-c", HOLDER, str(SCRIPTS), str(path), str(marker)])
            try:
                deadline = time.time() + 5
                while not marker.exists() and time.time() < deadline:
                    time.sleep(0.01)
                self.assertTrue(marker.exists(), "the holder never took the lock")
                started = time.time()
                with core.write_lock(path):
                    waited = time.time() - started
                self.assertGreater(waited, 0.3)
            finally:
                holder.wait()

    def test_it_creates_no_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "product-backlog.json"
            core.init(path)
            with core.write_lock(path):
                pass
            self.assertEqual([p.name for p in Path(d).iterdir()], ["product-backlog.json"])

    def test_it_can_be_taken_again_after_release(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "product-backlog.json"
            core.init(path)
            for _ in range(2):
                with core.write_lock(path):
                    pass


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run it to see it fail**

Run: `python3 -m unittest tests/new_product_backlog_write_lock_test.py -v`
Expected: `AttributeError: module 'core' has no attribute 'write_lock'`.

- [ ] **Step 3: Implement `write_lock` in `core.py`**

Change the imports at the top of `core.py` to:

```python
import json
import os
import re
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    import fcntl
except ImportError:           # not POSIX: no cross-process lock
    fcntl = None
```

Add after `save`:

```python
@contextmanager
def write_lock(path):
    """Hold an exclusive cross-process lock for one load-modify-save of the
    backlog at `path`. The lock is on the backlog's directory itself, so no
    lock file appears in the project. Blocks until free. Not re-entrant: take
    it once, at the outermost level."""
    if fcntl is None:
        yield
        return
    directory = Path(path).resolve().parent
    directory.mkdir(parents=True, exist_ok=True)
    fd = os.open(directory, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)
```

- [ ] **Step 4: Run the test to see it pass**

Run: `python3 -m unittest tests/new_product_backlog_write_lock_test.py -v`
Expected: 3 tests, `OK`.

- [ ] **Step 5: Take the lock in the server**

In `server.py`, add to the imports:

```python
from contextlib import contextmanager
```

In `make_handler`, directly after the line `base_dir = path.resolve().parent  # the backlog file's own directory`, add:

```python
    @contextmanager
    def writing():
        """The in-process write lock, then the cross-process one. `flush()`
        takes only the first, so it must not be called inside this."""
        with lock:
            with core.write_lock(path):
                yield
```

Then replace each of the five `with lock:` lines inside the handler class (`do_POST`, `do_PUT`, `do_PATCH`, and both branches of `do_DELETE`) with `with writing():`. Check none is left:

Run: `grep -n "with lock:" skills/new-product-backlog/scripts/server.py`
Expected: exactly one match, the one inside `writing()`.

- [ ] **Step 6: Take the lock in the CLI's four mutating commands**

In `backlog.py` `main`, wrap each load-modify-save. The four blocks become:

```python
        if cmd == "add":
            core.init(path)
            with core.write_lock(path):
                data = core.load(path)
                item = core.add_item(
                    data, name=args.name, description=args.description or "",
                    status=args.status or core.DEFAULT_STATUS,
                    priority=args.priority or core.DEFAULT_PRIORITY,
                    dependencies=_parse_depends(args.depends),
                    do_not_build_before=args.dnbb, notes=args.notes or "",
                    artifacts=_parse_artifacts(args.artifact),
                )
                core.save(path, data)
            print(json.dumps(item, indent=2) if args.json else item["id"]); return 0

        if cmd == "edit":
            changes = {}
            if args.name is not None: changes["name"] = args.name
            if args.description is not None: changes["description"] = args.description
            if args.status is not None: changes["status"] = args.status
            if args.priority is not None: changes["priority"] = args.priority
            if args.depends is not None: changes["dependencies"] = _parse_depends(args.depends)
            if args.notes is not None: changes["notes"] = args.notes
            if args.artifact is not None: changes["artifacts"] = _parse_artifacts(args.artifact)
            if args.clear_dnbb: changes["do_not_build_before"] = None
            elif args.dnbb is not None: changes["do_not_build_before"] = args.dnbb
            with core.write_lock(path):
                data = core.load(path)
                item = core.edit_item(data, args.id, **changes)
                core.save(path, data)
            print(json.dumps(item, indent=2) if args.json else f"edited {args.id}"); return 0

        if cmd == "discard":
            with core.write_lock(path):
                data = core.load(path)
                item = core.discard_item(data, args.id, notes=args.notes)
                core.save(path, data)
            print(json.dumps(item, indent=2) if args.json else f"discarded {args.id}"); return 0

        if cmd == "rm":
            with core.write_lock(path):
                data = core.load(path)
                core.remove_item(data, args.id, force=args.force)
                core.save(path, data)
            if args.json:
                print(json.dumps({"removed": args.id}))
            else:
                print(f"removed {args.id}")
            return 0
```

- [ ] **Step 7: Run every Python test**

Run: `python3 -m unittest discover -s tests -p "*_test.py"`
Expected: `OK`.

- [ ] **Step 8: Commit**

```bash
git add tests/new_product_backlog_write_lock_test.py
git commit -m "feat(core): cross-process write lock for the backlog; CLI and server take it" -- \
  skills/new-product-backlog/scripts/core.py skills/new-product-backlog/scripts/server.py \
  skills/new-product-backlog/scripts/backlog.py tests/new_product_backlog_write_lock_test.py
```

---

### Task 3: Blackout windows

**Files:**
- Create: `skills/new-product-backlog/scripts/factory_windows.py`
- Test: `tests/new_product_backlog_factory_windows_test.py` (create)

**Interfaces:**
- Consumes: nothing.
- Produces (a window is `{"days": ["mon", ...], "start": "HH:MM", "end": "HH:MM", "tz": "Area/City"}`; an `end` at or before `start` means the window runs past midnight):
  - `factory_windows.DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")`
  - `validate(windows) -> list[str]` — problems, each starting `blackout`.
  - `active(windows: list, when: datetime) -> tuple[dict, datetime] | None` — the window containing `when` and the moment it ends.
  - `next_start(windows: list, when: datetime) -> datetime | None` — the earliest window start after `when`, looking eight days ahead.
  - `blocks(windows: list, now: datetime, run_seconds: float) -> dict | None` — `{"reason": "inside", "until": datetime}`, or `{"reason": "too-close", "startsAt": datetime}` when a run of that length could still be going when a window opens, or `None`.
  - Every `datetime` argument must be timezone-aware.

- [ ] **Step 1: Write the failing tests**

Create `tests/new_product_backlog_factory_windows_test.py`:

```python
"""Blackout windows. 2026-12-14 and 2026-07-06 are Mondays."""
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import factory_windows as windows  # noqa: E402

MARKET = [{"days": ["mon", "tue", "wed", "thu", "fri"], "start": "09:30", "end": "16:00",
           "tz": "America/New_York"}]
LATE = [{"days": ["fri"], "start": "22:00", "end": "02:00", "tz": "UTC"}]


def utc(*parts):
    return datetime(*parts, tzinfo=timezone.utc)


class ValidateTest(unittest.TestCase):
    def test_good_windows(self):
        self.assertEqual(windows.validate([]), [])
        self.assertEqual(windows.validate(MARKET + LATE), [])

    def test_problems(self):
        for bad in (
            "x",
            [{"days": ["mon"], "start": "09:30", "end": "16:00"}],
            [dict(MARKET[0], days=[])],
            [dict(MARKET[0], days=["monday"])],
            [dict(MARKET[0], start="9:30")],
            [dict(MARKET[0], end="24:00")],
            [dict(MARKET[0], start="10:00", end="10:00")],
            [dict(MARKET[0], tz="Mars/Olympus")],
            [dict(MARKET[0], tz=5)],
            [dict(MARKET[0], extra=1)],
        ):
            problems = windows.validate(bad)
            self.assertTrue(problems, repr(bad))
            self.assertTrue(all(p.startswith("blackout") for p in problems), problems)


class ActiveTest(unittest.TestCase):
    def test_inside_and_outside_in_winter(self):
        # 09:30 EST is 14:30 UTC.
        self.assertIsNone(windows.active(MARKET, utc(2026, 12, 14, 14, 29, 59)))
        window, end = windows.active(MARKET, utc(2026, 12, 14, 14, 30))
        self.assertIs(window, MARKET[0])
        self.assertEqual(end, utc(2026, 12, 14, 21, 0))
        self.assertIsNone(windows.active(MARKET, utc(2026, 12, 14, 21, 0)))

    def test_daylight_saving_follows_the_named_zone(self):
        # 09:30 EDT is 13:30 UTC.
        self.assertIsNotNone(windows.active(MARKET, utc(2026, 7, 6, 13, 30)))
        self.assertIsNone(windows.active(MARKET, utc(2026, 7, 6, 13, 29)))

    def test_weekend_is_outside(self):
        self.assertIsNone(windows.active(MARKET, utc(2026, 12, 19, 15, 0)))

    def test_a_window_past_midnight(self):
        self.assertIsNotNone(windows.active(LATE, utc(2026, 12, 18, 23, 0)))   # Friday
        self.assertIsNotNone(windows.active(LATE, utc(2026, 12, 19, 1, 0)))    # Saturday
        self.assertIsNone(windows.active(LATE, utc(2026, 12, 19, 2, 0)))
        self.assertIsNone(windows.active(LATE, utc(2026, 12, 20, 1, 0)))       # Sunday


class NextStartTest(unittest.TestCase):
    def test_next_start(self):
        self.assertEqual(windows.next_start(MARKET, utc(2026, 12, 14, 14, 0)),
                         utc(2026, 12, 14, 14, 30))
        self.assertEqual(windows.next_start(MARKET, utc(2026, 12, 14, 15, 0)),
                         utc(2026, 12, 15, 14, 30))
        self.assertEqual(windows.next_start(MARKET, utc(2026, 12, 19, 15, 0)),
                         utc(2026, 12, 21, 14, 30))
        self.assertIsNone(windows.next_start([], utc(2026, 12, 14, 14, 0)))


class BlocksTest(unittest.TestCase):
    def test_inside(self):
        block = windows.blocks(MARKET, utc(2026, 12, 14, 15, 0), 60)
        self.assertEqual(block, {"reason": "inside", "until": utc(2026, 12, 14, 21, 0)})

    def test_a_run_that_could_reach_the_window_is_refused(self):
        block = windows.blocks(MARKET, utc(2026, 12, 14, 14, 29), 120)
        self.assertEqual(block, {"reason": "too-close", "startsAt": utc(2026, 12, 14, 14, 30)})

    def test_a_run_that_ends_first_is_allowed(self):
        self.assertIsNone(windows.blocks(MARKET, utc(2026, 12, 14, 14, 0), 1800))
        self.assertIsNone(windows.blocks(MARKET, utc(2026, 12, 14, 21, 0), 1800))
        self.assertIsNone(windows.blocks([], utc(2026, 12, 14, 15, 0), 1800))


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run them to see them fail**

Run: `python3 -m unittest tests/new_product_backlog_factory_windows_test.py -v`
Expected: `ModuleNotFoundError: No module named 'factory_windows'`.

- [ ] **Step 3: Implement**

Create `skills/new-product-backlog/scripts/factory_windows.py`:

```python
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

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_KEYS = ("days", "start", "end", "tz")
_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def validate(windows: object) -> list[str]:
    """Problems with a blackout list. Empty list == valid."""
    if not isinstance(windows, list):
        return ["blackout: must be a list"]
    problems: list[str] = []
    for i, w in enumerate(windows):
        p = f"blackout[{i}]"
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
```

- [ ] **Step 4: Run the tests to see them pass**

Run: `python3 -m unittest tests/new_product_backlog_factory_windows_test.py -v`
Expected: 10 tests, `OK`.

- [ ] **Step 5: Commit**

```bash
git add skills/new-product-backlog/scripts/factory_windows.py tests/new_product_backlog_factory_windows_test.py
git commit -m "feat(factory): blackout windows" -- \
  skills/new-product-backlog/scripts/factory_windows.py tests/new_product_backlog_factory_windows_test.py
```

---

### Task 4: The factory's files: paths, config, state, stop switch, tick lock

**Files:**
- Create: `skills/new-product-backlog/scripts/factory_store.py`
- Modify: `skills/new-product-backlog/scripts/prioritize.py` (`owned_paths`)
- Modify: `tests/new_product_backlog_prioritize_test.py` (`test_owned_paths`)
- Test: `tests/new_product_backlog_factory_store_test.py` (create)

**Interfaces:**
- Consumes: `factory_windows.validate(windows) -> list[str]`; `core.BacklogError`.
- Produces (every function takes the backlog file's path first):
  - Constants: `VERSION = 1`, `USAGE_KEYS = ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens", "costUSD")`, `DEFAULT_CONFIG`, `EMPTY_STATE`, `GITIGNORE`.
  - Paths: `factory_dir`, `config_path`, `gitignore_path`, `state_path`, `stop_path`, `lock_path`, `runs_dir`, `launchd_log_path` → `Path`; `owned_paths(p) -> [config_path, gitignore_path]`.
  - Time: `now_utc() -> datetime`, `iso(dt) -> "YYYY-MM-DDTHH:MM:SSZ"`, `parse_iso(text) -> datetime` (raises `ValueError`).
  - `write_json(path: Path, obj) -> None` — atomic.
  - `ensure_dir(p) -> Path` — creates `factory/` and its `.gitignore`.
  - `validate_config(cfg) -> list[str]`, `load_config(p) -> dict` (defaults when the file is missing; missing top-level keys filled from defaults; raises `BacklogError` if invalid), `save_config(p, cfg) -> dict` (raises `BacklogError` if invalid).
  - `load_state(p) -> dict` (a fresh copy of `EMPTY_STATE` when missing or unreadable), `save_state(p, state) -> None`.
  - `stopped(p) -> dict | None`, `set_stop(p, by: str, now=None) -> dict`, `clear_stop(p) -> bool`.
  - `tick_lock(p)` — context manager yielding `True` if this process now holds the project's tick lock, `False` if another does. Never blocks.

- [ ] **Step 1: Write the failing tests**

Create `tests/new_product_backlog_factory_store_test.py`:

```python
"""factory_store: the files the factory keeps beside the backlog."""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import core  # noqa: E402
import factory_store as store  # noqa: E402


class _Project(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.dir = Path(self._dir.name).resolve() / "docs" / "backlog"
        self.path = self.dir / "product-backlog.json"
        core.init(self.path)

    def tearDown(self):
        self._dir.cleanup()


class PathsTest(_Project):
    def test_everything_lives_in_the_factory_directory(self):
        f = self.dir / "factory"
        self.assertEqual(store.factory_dir(self.path), f)
        self.assertEqual(store.config_path(self.path), f / "config.json")
        self.assertEqual(store.state_path(self.path), f / "state.json")
        self.assertEqual(store.stop_path(self.path), f / "stop")
        self.assertEqual(store.lock_path(self.path), f / "tick.lock")
        self.assertEqual(store.runs_dir(self.path), f / "runs")
        self.assertEqual(store.launchd_log_path(self.path), f / "launchd.log")
        self.assertEqual(store.owned_paths(self.path), [f / "config.json", f / ".gitignore"])

    def test_ensure_dir_writes_the_gitignore_once(self):
        f = store.ensure_dir(self.path)
        text = (f / ".gitignore").read_text()
        for name in ("state.json", "summary.json", "events-*.jsonl", "events-*.jsonl.gz",
                     "tick.lock", "stop", "runs/", "launchd.log", "local.json"):
            self.assertIn(name + "\n", text)
        self.assertNotIn("config.json", text)
        (f / ".gitignore").write_text("mine\n")
        store.ensure_dir(self.path)
        self.assertEqual((f / ".gitignore").read_text(), store.GITIGNORE)


class TimeTest(unittest.TestCase):
    def test_iso_round_trip(self):
        when = datetime(2026, 12, 14, 15, 4, 5, tzinfo=timezone.utc)
        self.assertEqual(store.iso(when), "2026-12-14T15:04:05Z")
        self.assertEqual(store.parse_iso("2026-12-14T15:04:05Z"), when)
        with self.assertRaises(ValueError):
            store.parse_iso("yesterday")


class ConfigTest(_Project):
    def test_defaults_when_there_is_no_file(self):
        cfg = store.load_config(self.path)
        self.assertEqual(cfg, store.DEFAULT_CONFIG)
        self.assertIsNot(cfg, store.DEFAULT_CONFIG)
        self.assertIs(cfg["enabled"], False)
        self.assertEqual(store.validate_config(cfg), [])
        self.assertFalse(store.config_path(self.path).exists())

    def test_save_then_load(self):
        cfg = store.load_config(self.path)
        cfg["enabled"] = True
        cfg["blackout"] = [{"days": ["mon"], "start": "09:30", "end": "16:00",
                            "tz": "America/New_York"}]
        store.save_config(self.path, cfg)
        self.assertEqual(store.load_config(self.path), cfg)
        self.assertTrue(store.gitignore_path(self.path).exists())

    def test_a_missing_key_is_filled_from_the_defaults(self):
        store.ensure_dir(self.path)
        cfg = dict(store.DEFAULT_CONFIG)
        del cfg["probe"]
        store.config_path(self.path).write_text(json.dumps(cfg))
        self.assertEqual(store.load_config(self.path)["probe"], store.DEFAULT_CONFIG["probe"])

    def test_invalid_configs_are_refused(self):
        good = store.load_config(self.path)
        for change in (
            {"enabled": "yes"},
            {"version": 2},
            {"tickMinutes": 0},
            {"tickMinutes": 2.5},
            {"maxAttempts": 0},
            {"blackout": [{"days": ["mon"]}]},
            {"log": {"compressAfterMonths": 3}},
            {"log": {"compressAfterMonths": 3, "deleteAfterMonths": 3}},
            {"log": {"compressAfterMonths": 0, "deleteAfterMonths": 12}},
            {"probe": dict(good["probe"], model="")},
            {"probe": dict(good["probe"], timeoutSeconds=5)},
            {"probe": dict(good["probe"], maxBudgetUsd=0)},
            {"probe": dict(good["probe"], extra=1)},
            {"surprise": 1},
        ):
            cfg = dict(good, **change)
            self.assertTrue(store.validate_config(cfg), repr(change))
            with self.assertRaises(core.BacklogError):
                store.save_config(self.path, cfg)
        self.assertTrue(store.validate_config("x"))
        self.assertFalse(store.config_path(self.path).exists())

    def test_a_corrupt_file_is_an_error_not_a_reset(self):
        store.ensure_dir(self.path)
        store.config_path(self.path).write_text("{not json")
        with self.assertRaises(core.BacklogError):
            store.load_config(self.path)


class StateTest(_Project):
    def test_fresh_state(self):
        state = store.load_state(self.path)
        self.assertEqual(state, store.EMPTY_STATE)
        self.assertIsNot(state, store.EMPTY_STATE)

    def test_save_then_load(self):
        state = store.load_state(self.path)
        state["lastTick"] = "2026-12-14T15:00:00Z"
        store.save_state(self.path, state)
        self.assertEqual(store.load_state(self.path)["lastTick"], "2026-12-14T15:00:00Z")

    def test_a_corrupt_state_file_starts_fresh(self):
        store.ensure_dir(self.path)
        store.state_path(self.path).write_text("{not json")
        self.assertEqual(store.load_state(self.path), store.EMPTY_STATE)


class StopTest(_Project):
    def test_set_and_clear(self):
        self.assertIsNone(store.stopped(self.path))
        when = datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc)
        self.assertEqual(store.set_stop(self.path, "editor", when),
                         {"at": "2026-12-14T15:00:00Z", "by": "editor"})
        self.assertEqual(store.stopped(self.path), {"at": "2026-12-14T15:00:00Z", "by": "editor"})
        self.assertTrue(store.clear_stop(self.path))
        self.assertFalse(store.clear_stop(self.path))
        self.assertIsNone(store.stopped(self.path))

    def test_a_hand_made_stop_file_counts(self):
        store.ensure_dir(self.path)
        store.stop_path(self.path).write_text("")
        self.assertEqual(store.stopped(self.path), {"at": None, "by": "file"})


class TickLockTest(_Project):
    def test_only_one_holder(self):
        with store.tick_lock(self.path) as first:
            self.assertTrue(first)
            with store.tick_lock(self.path) as second:
                self.assertFalse(second)
        with store.tick_lock(self.path) as again:
            self.assertTrue(again)


if __name__ == "__main__":
    unittest.main()
```

In `tests/new_product_backlog_prioritize_test.py`, replace `test_owned_paths`:

```python
    def test_owned_paths(self):
        self.assertEqual(prioritize.owned_paths(self.path), [
            self.path, self.dir / "outcome-goals.md",
            self.dir / "auto-prioritize" / "learnings.json",
            self.dir / "auto-prioritize" / ".gitignore",
            self.dir / "factory" / "config.json",
            self.dir / "factory" / ".gitignore"])
```

- [ ] **Step 2: Run them to see them fail**

Run: `python3 -m unittest tests/new_product_backlog_factory_store_test.py -v`
Expected: `ModuleNotFoundError: No module named 'factory_store'`.

- [ ] **Step 3: Implement `factory_store.py`**

Create `skills/new-product-backlog/scripts/factory_store.py`:

```python
# skills/new-product-backlog/scripts/factory_store.py
"""The files the backlog factory keeps, and nothing else. Pure stdlib.

With D = the directory holding the backlog JSON:
  D/factory/config.json            the project's factory settings (committed)
  D/factory/.gitignore             ignores everything below (committed)
  D/factory/state.json             last tick, current run, last refusal, probe
  D/factory/events-YYYY-MM.jsonl   the event log (factory_events.py)
  D/factory/summary.json           per-day totals of compressed months
  D/factory/tick.lock              the project's tick lock
  D/factory/stop                   the stop switch: exists means stopped
  D/factory/runs/<run-id>/         a stage run's result file
  D/factory/launchd.log            launchd's output for the job

All times are UTC, written YYYY-MM-DDTHH:MM:SSZ.
"""
from __future__ import annotations

import copy
import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import core
import factory_windows

try:
    import fcntl
except ImportError:           # not POSIX: the tick lock is not enforced
    fcntl = None

VERSION = 1
USAGE_KEYS = ("inputTokens", "outputTokens", "cacheReadInputTokens",
              "cacheCreationInputTokens", "costUSD")
GITIGNORE = ("state.json\nsummary.json\nlocal.json\nevents-*.jsonl\nevents-*.jsonl.gz\n"
             "tick.lock\nstop\nlaunchd.log\nruns/\n*.tmp\n")
_ISO = "%Y-%m-%dT%H:%M:%SZ"

DEFAULT_CONFIG = {
    "version": VERSION,
    "enabled": False,          # the operator switches the factory on
    "tickMinutes": 10,         # how often launchd runs a tick
    "maxAttempts": 2,          # failures of one stage before an item is parked
    "blackout": [],            # factory_windows.py
    "log": {"compressAfterMonths": 3, "deleteAfterMonths": 12},
    "probe": {"enabled": True, "model": "haiku", "timeoutSeconds": 120,
              "maxBudgetUsd": 0.25},
}
EMPTY_STATE = {
    "version": VERSION,
    "lastTick": None,          # when a tick last held the lock
    "lastOutcome": None,       # that tick's outcome
    "run": None,               # the run in progress, if any
    "refused": None,           # {"check", "at", "detail"} while ticks are refused
    "probe": None,             # {"at", "ok", "error", "credentialExpiresAt"}
    "lastProbeDay": None,      # UTC date of the last probe
    "lastUpkeepDay": None,     # UTC date of the last log upkeep
}


# ---------------------------------------------------------------- paths ----

def factory_dir(backlog_path) -> Path:
    return Path(backlog_path).parent / "factory"


def config_path(backlog_path) -> Path:
    return factory_dir(backlog_path) / "config.json"


def gitignore_path(backlog_path) -> Path:
    return factory_dir(backlog_path) / ".gitignore"


def state_path(backlog_path) -> Path:
    return factory_dir(backlog_path) / "state.json"


def stop_path(backlog_path) -> Path:
    return factory_dir(backlog_path) / "stop"


def lock_path(backlog_path) -> Path:
    return factory_dir(backlog_path) / "tick.lock"


def runs_dir(backlog_path) -> Path:
    return factory_dir(backlog_path) / "runs"


def launchd_log_path(backlog_path) -> Path:
    return factory_dir(backlog_path) / "launchd.log"


def owned_paths(backlog_path) -> list:
    """The factory files that belong in git. prioritize.owned_paths() adds
    these to the set the editor and the launcher may commit."""
    return [config_path(backlog_path), gitignore_path(backlog_path)]


# ----------------------------------------------------------------- time ----

def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime(_ISO)


def parse_iso(text: str) -> datetime:
    return datetime.strptime(text, _ISO).replace(tzinfo=timezone.utc)


# ------------------------------------------------------------------- io ----

def write_json(path: Path, obj) -> None:
    """Atomic write: temp file in the same directory, then os.replace."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def ensure_dir(backlog_path) -> Path:
    """Create D/factory and its .gitignore. Returns the directory."""
    directory = factory_dir(backlog_path)
    directory.mkdir(parents=True, exist_ok=True)
    ignore = gitignore_path(backlog_path)
    try:
        current = ignore.read_text(encoding="utf-8")
    except OSError:
        current = None
    if current != GITIGNORE:
        ignore.write_text(GITIGNORE, encoding="utf-8")
    return directory


# --------------------------------------------------------------- config ----

def _whole(value, low: int, high: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def validate_config(cfg: object) -> list[str]:
    """Problems with a factory config. Empty list == valid."""
    if not isinstance(cfg, dict):
        return ["config: must be an object"]
    problems: list[str] = []
    extra = [k for k in cfg if k not in DEFAULT_CONFIG]
    if extra:
        problems.append(f"config: unknown field(s): {', '.join(extra)}")
    missing = [k for k in DEFAULT_CONFIG if k not in cfg]
    if missing:
        return problems + [f"config: missing field(s): {', '.join(missing)}"]

    if cfg["version"] != VERSION:
        problems.append(f"config.version: must equal {VERSION}")
    if not isinstance(cfg["enabled"], bool):
        problems.append("config.enabled: must be true or false")
    if not _whole(cfg["tickMinutes"], 1, 1440):
        problems.append("config.tickMinutes: must be a whole number from 1 to 1440")
    if not _whole(cfg["maxAttempts"], 1, 10):
        problems.append("config.maxAttempts: must be a whole number from 1 to 10")
    problems.extend("config." + p for p in factory_windows.validate(cfg["blackout"]))

    log = cfg["log"]
    if not isinstance(log, dict) or set(log) != set(DEFAULT_CONFIG["log"]):
        problems.append("config.log: must have exactly compressAfterMonths and deleteAfterMonths")
    elif not (_whole(log["compressAfterMonths"], 1, 120)
              and _whole(log["deleteAfterMonths"], 2, 240)
              and log["deleteAfterMonths"] > log["compressAfterMonths"]):
        problems.append("config.log: compressAfterMonths must be at least 1 and "
                        "deleteAfterMonths must be larger")

    probe = cfg["probe"]
    if not isinstance(probe, dict) or set(probe) != set(DEFAULT_CONFIG["probe"]):
        problems.append("config.probe: must have exactly enabled, model, timeoutSeconds "
                        "and maxBudgetUsd")
    else:
        if not isinstance(probe["enabled"], bool):
            problems.append("config.probe.enabled: must be true or false")
        if not (isinstance(probe["model"], str) and probe["model"].strip()):
            problems.append("config.probe.model: must be a model name")
        if not _whole(probe["timeoutSeconds"], 10, 3600):
            problems.append("config.probe.timeoutSeconds: must be a whole number from 10 to 3600")
        budget = probe["maxBudgetUsd"]
        if (isinstance(budget, bool) or not isinstance(budget, (int, float)) or budget <= 0):
            problems.append("config.probe.maxBudgetUsd: must be a number above 0")
    return problems


def load_config(backlog_path) -> dict:
    """The project's config. Defaults when there is no file; a key the file
    lacks is filled from the defaults, so a later release can add settings."""
    try:
        text = config_path(backlog_path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return copy.deepcopy(DEFAULT_CONFIG)
    except OSError as e:
        raise core.BacklogError(f"could not read the factory config: {e}")
    try:
        cfg = json.loads(text)
    except json.JSONDecodeError as e:
        raise core.BacklogError(f"the factory config is not valid JSON: {e}")
    if isinstance(cfg, dict):
        for key, value in DEFAULT_CONFIG.items():
            cfg.setdefault(key, copy.deepcopy(value))
    problems = validate_config(cfg)
    if problems:
        raise core.BacklogError("the factory config is invalid:\n  - " + "\n  - ".join(problems))
    return cfg


def save_config(backlog_path, cfg: dict) -> dict:
    problems = validate_config(cfg)
    if problems:
        raise core.BacklogError("cannot save the factory config:\n  - " + "\n  - ".join(problems))
    ensure_dir(backlog_path)
    write_json(config_path(backlog_path), cfg)
    return cfg


# ---------------------------------------------------------------- state ----

def load_state(backlog_path) -> dict:
    """The volatile state. Missing or unreadable means a fresh one: nothing
    in it is worth stopping the factory for."""
    state = copy.deepcopy(EMPTY_STATE)
    try:
        stored = json.loads(state_path(backlog_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return state
    if isinstance(stored, dict):
        state.update({k: v for k, v in stored.items() if k in EMPTY_STATE})
    return state


def save_state(backlog_path, state: dict) -> None:
    ensure_dir(backlog_path)
    write_json(state_path(backlog_path), state)


# ---------------------------------------------------------- stop switch ----

def stopped(backlog_path):
    """{"at", "by"} while the stop switch is set, else None. A stop file made
    by hand (`touch stop`) counts."""
    try:
        text = stop_path(backlog_path).read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        info = json.loads(text)
    except json.JSONDecodeError:
        info = None
    if not isinstance(info, dict):
        return {"at": None, "by": "file"}
    return {"at": info.get("at"), "by": info.get("by") or "file"}


def set_stop(backlog_path, by: str, now: datetime | None = None) -> dict:
    ensure_dir(backlog_path)
    info = {"at": iso(now or now_utc()), "by": by}
    write_json(stop_path(backlog_path), info)
    return info


def clear_stop(backlog_path) -> bool:
    """Clear the stop switch. True if it was set."""
    try:
        stop_path(backlog_path).unlink()
        return True
    except FileNotFoundError:
        return False


# ------------------------------------------------------------ tick lock ----

@contextmanager
def tick_lock(backlog_path):
    """Yield True when this process holds the project's tick lock, False when
    another tick does. Never waits. The descriptor is not inherited by a child
    process, so a run that outlives its tick does not keep the lock."""
    ensure_dir(backlog_path)
    fd = os.open(lock_path(backlog_path), os.O_RDWR | os.O_CREAT, 0o644)
    held = True
    try:
        if fcntl is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                held = False
        yield held
    finally:
        if held and fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
```

- [ ] **Step 4: Add the factory's committed files to the owned set**

In `prioritize.py`, replace `owned_paths`:

```python
def owned_paths(backlog_path) -> list:
    """The files the editor and the factory launcher are allowed to commit.
    Never the proposal, and never the factory's state or event log."""
    import factory_store
    return [Path(backlog_path), goals_path(backlog_path),
            learnings_path(backlog_path), gitignore_path(backlog_path)
            ] + factory_store.owned_paths(backlog_path)
```

- [ ] **Step 5: Run the tests to see them pass**

Run: `python3 -m unittest discover -s tests -p "*_test.py"`
Expected: `OK`, including `test_owned_paths` and the 14 new store tests.

- [ ] **Step 6: Commit**

```bash
git add skills/new-product-backlog/scripts/factory_store.py tests/new_product_backlog_factory_store_test.py
git commit -m "feat(factory): config, state, stop switch and tick lock beside the backlog" -- \
  skills/new-product-backlog/scripts/factory_store.py skills/new-product-backlog/scripts/prioritize.py \
  tests/new_product_backlog_factory_store_test.py tests/new_product_backlog_prioritize_test.py
```

---

### Task 5: The event log, with rotation, summary and purge

**Files:**
- Create: `skills/new-product-backlog/scripts/factory_events.py`
- Test: `tests/new_product_backlog_factory_events_test.py` (create)

**Interfaces:**
- Consumes: `factory_store.factory_dir`, `ensure_dir`, `now_utc`, `iso`, `write_json`, `USAGE_KEYS`.
- Produces:
  - `log_path(backlog_path, when: datetime) -> Path` — `D/factory/events-YYYY-MM.jsonl` for `when`'s UTC month.
  - `summary_path(backlog_path) -> Path`.
  - `append(backlog_path, type_: str, now: datetime | None = None, **fields) -> dict` — writes one JSON line `{"ts", "type", ...fields}`; fields that are `None` are left out. Returns the event.
  - `recent(backlog_path, limit: int = 50) -> list[dict]` — newest first, from uncompressed files only.
  - `add_to_days(days: dict, events: list) -> dict` — folds `run-finished` events into `{"YYYY-MM-DD": {"runs", "outcomes": {name: n}, "stages": {name: n}, "models": {model: {USAGE_KEYS...}}}}`.
  - `load_summary(backlog_path) -> {"version": 1, "rolled": ["YYYY-MM", ...], "days": {...}}`.
  - `days(backlog_path, last: int = 14, now: datetime | None = None) -> dict` — per-day totals for the last `last` days, from the summary and the uncompressed files.
  - `upkeep(backlog_path, compress_after: int, delete_after: int, now: datetime | None = None) -> list[tuple[str, str]]` — `("compressed" | "deleted", filename)` for each file acted on.
- Event types this sub-project writes: `tick-refused`, `run-started`, `run-finished`, `run-abandoned`, `stage-advanced`, `stage-failed`, `item-parked`, `stage-set`, `left`, `stopped`, `resumed`, `config-changed`, `log-compressed`, `log-deleted`.

- [ ] **Step 1: Write the failing tests**

Create `tests/new_product_backlog_factory_events_test.py`:

```python
"""factory_events: the append-only log and its archival."""
import gzip
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import core  # noqa: E402
import factory_events as events  # noqa: E402
import factory_store as store  # noqa: E402


def utc(*parts):
    return datetime(*parts, tzinfo=timezone.utc)


def finished(path, when, outcome="ok", stage="probe", cost=0.01):
    return events.append(
        path, "run-finished", now=when, run="r", stage=stage, outcome=outcome,
        usage={"claude-haiku-5-5": {"inputTokens": 10, "outputTokens": 2,
                                    "cacheReadInputTokens": 1, "cacheCreationInputTokens": 5,
                                    "costUSD": cost}})


class _Project(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.path = Path(self._dir.name).resolve() / "docs" / "backlog" / "product-backlog.json"
        core.init(self.path)
        self.dir = store.factory_dir(self.path)

    def tearDown(self):
        self._dir.cleanup()


class AppendTest(_Project):
    def test_one_json_line_per_event_in_a_monthly_file(self):
        event = events.append(self.path, "run-started", now=utc(2026, 12, 14, 15, 0),
                              run="r1", stage="probe", item=None)
        self.assertEqual(event, {"ts": "2026-12-14T15:00:00Z", "type": "run-started",
                                 "run": "r1", "stage": "probe"})
        events.append(self.path, "stopped", now=utc(2027, 1, 2, 3, 4), by="editor")
        self.assertEqual((self.dir / "events-2026-12.jsonl").read_text().count("\n"), 1)
        self.assertEqual(json.loads((self.dir / "events-2027-01.jsonl").read_text()),
                         {"ts": "2027-01-02T03:04:00Z", "type": "stopped", "by": "editor"})

    def test_recent_is_newest_first_across_files_and_skips_a_torn_line(self):
        for day in (1, 2, 3):
            events.append(self.path, "a", now=utc(2026, 11, day), n=day)
        events.append(self.path, "a", now=utc(2026, 12, 1), n=4)
        with open(self.dir / "events-2026-12.jsonl", "a") as f:
            f.write('{"ts": "2026-12-02T00:00')          # a write cut short
        self.assertEqual([e["n"] for e in events.recent(self.path)], [4, 3, 2, 1])
        self.assertEqual([e["n"] for e in events.recent(self.path, 2)], [4, 3])

    def test_recent_on_a_project_with_no_log(self):
        self.assertEqual(events.recent(self.path), [])


class DaysTest(_Project):
    def test_run_finished_events_fold_into_day_totals(self):
        finished(self.path, utc(2026, 12, 14, 1))
        finished(self.path, utc(2026, 12, 14, 2), outcome="failed", stage="groom", cost=0.5)
        finished(self.path, utc(2026, 12, 13, 2))
        events.append(self.path, "run-started", now=utc(2026, 12, 14, 3))
        days = events.days(self.path, 14, now=utc(2026, 12, 14, 12))
        self.assertEqual(sorted(days), ["2026-12-13", "2026-12-14"])
        day = days["2026-12-14"]
        self.assertEqual(day["runs"], 2)
        self.assertEqual(day["outcomes"], {"ok": 1, "failed": 1})
        self.assertEqual(day["stages"], {"probe": 1, "groom": 1})
        model = day["models"]["claude-haiku-5-5"]
        self.assertEqual(model["inputTokens"], 20)
        self.assertEqual(model["cacheCreationInputTokens"], 10)
        self.assertAlmostEqual(model["costUSD"], 0.51)

    def test_only_the_last_n_days(self):
        finished(self.path, utc(2026, 12, 1, 1))
        finished(self.path, utc(2026, 12, 14, 1))
        self.assertEqual(sorted(events.days(self.path, 14, now=utc(2026, 12, 14, 12))),
                         ["2026-12-01", "2026-12-14"])
        self.assertEqual(sorted(events.days(self.path, 13, now=utc(2026, 12, 14, 12))),
                         ["2026-12-14"])


class UpkeepTest(_Project):
    def test_old_months_are_rolled_up_then_compressed(self):
        finished(self.path, utc(2026, 8, 20, 1))
        finished(self.path, utc(2026, 9, 14, 1))      # exactly 3 months old in December
        finished(self.path, utc(2026, 10, 1, 1))      # 2 months old: left alone
        done = events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        self.assertEqual(done, [("compressed", "events-2026-08.jsonl"),
                                ("compressed", "events-2026-09.jsonl")])
        self.assertFalse((self.dir / "events-2026-08.jsonl").exists())
        self.assertTrue((self.dir / "events-2026-10.jsonl").exists())
        with gzip.open(self.dir / "events-2026-08.jsonl.gz", "rt") as f:
            self.assertEqual(json.loads(f.readline())["type"], "run-finished")
        summary = events.load_summary(self.path)
        self.assertEqual(summary["rolled"], ["2026-08", "2026-09"])
        self.assertEqual(summary["days"]["2026-08-20"]["runs"], 1)

    def test_the_summary_keeps_history_after_compression(self):
        finished(self.path, utc(2026, 8, 20, 1))
        events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        days = events.days(self.path, 365, now=utc(2026, 12, 14))
        self.assertEqual(days["2026-08-20"]["runs"], 1)

    def test_a_month_is_never_counted_twice(self):
        finished(self.path, utc(2026, 8, 20, 1))
        events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        # A crash after the roll-up but before the unlink leaves the file behind.
        finished(self.path, utc(2026, 8, 20, 1))
        events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        self.assertEqual(events.load_summary(self.path)["days"]["2026-08-20"]["runs"], 1)

    def test_compressed_months_are_deleted_after_the_limit(self):
        finished(self.path, utc(2025, 12, 1, 1))      # 12 months old: deleted
        finished(self.path, utc(2026, 1, 1, 1))       # 11 months old: kept
        events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        done = events.upkeep(self.path, 3, 12, now=utc(2026, 12, 14))
        self.assertEqual(done, [("deleted", "events-2025-12.jsonl.gz")])
        self.assertFalse((self.dir / "events-2025-12.jsonl.gz").exists())
        self.assertTrue((self.dir / "events-2026-01.jsonl.gz").exists())
        self.assertEqual(events.load_summary(self.path)["days"]["2025-12-01"]["runs"], 1)

    def test_other_files_are_never_touched(self):
        store.ensure_dir(self.path)
        (self.dir / "events-notes.jsonl").write_text("mine\n")
        (self.dir / "config.json").write_text("{}\n")
        self.assertEqual(events.upkeep(self.path, 3, 12, now=utc(2030, 1, 1)), [])
        self.assertTrue((self.dir / "events-notes.jsonl").exists())

    def test_no_factory_directory(self):
        other = Path(self._dir.name) / "elsewhere" / "product-backlog.json"
        self.assertEqual(events.upkeep(other, 3, 12), [])


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run them to see them fail**

Run: `python3 -m unittest tests/new_product_backlog_factory_events_test.py -v`
Expected: `ModuleNotFoundError: No module named 'factory_events'`.

- [ ] **Step 3: Implement**

Create `skills/new-product-backlog/scripts/factory_events.py`:

```python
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
```

- [ ] **Step 4: Run the tests to see them pass**

Run: `python3 -m unittest tests/new_product_backlog_factory_events_test.py -v`
Expected: 11 tests, `OK`.

Note on `test_compressed_months_are_deleted_after_the_limit`: the first `upkeep` compresses both months; within that same pass the sorted directory listing was taken before the `.gz` files existed, so nothing is deleted until the second pass. That is the intended behaviour: a month is compressed on one day and deleted on a later one.

- [ ] **Step 5: Commit**

```bash
git add skills/new-product-backlog/scripts/factory_events.py tests/new_product_backlog_factory_events_test.py
git commit -m "feat(factory): append-only event log with monthly rotation, summary and purge" -- \
  skills/new-product-backlog/scripts/factory_events.py tests/new_product_backlog_factory_events_test.py
```

---

### Task 6: The runner: one headless Claude Code run

**Files:**
- Create: `skills/new-product-backlog/scripts/factory_runner.py`
- Test: `tests/new_product_backlog_factory_runner_test.py` (create)

**Interfaces:**
- Consumes: `factory_store.USAGE_KEYS`.
- Produces:
  - A **run spec** is a dict. Required: `prompt` (str), `model` (str), `maxTurns` (int), `maxBudgetUsd` (number), `timeoutSeconds` (number), `cwd` (str), `sessionId` (UUID str). Optional: `tools` (str; `""` means no tools), `settings` (path), `permissionMode` (default `"manual"`), `binary` (path to `claude`), `env` (the environment to scrub; default `os.environ`). Unknown keys are ignored.
  - `run(spec, on_start=None, on_heartbeat=None, heartbeat_seconds=30.0) -> dict` with keys `exitCode` (int or None), `timedOut` (bool), `durationMs` (int), `result` (the CLI's final JSON object, or None), `error` (str or None), `stderr` (the last 500 characters). Never raises for a run that fails. `on_start(pid)` is called once the process exists; `on_heartbeat()` about every `heartbeat_seconds` while it runs.
  - `usage(result: dict | None) -> dict` — `{model: {USAGE_KEYS...}}` from `result["modelUsage"]`, sub-agents included.
  - `scrubbed_env(environ=None) -> dict`, `find_binary() -> str | None`, `build_argv(spec) -> list[str]`, `new_session_id() -> str`, `parse_result(stdout) -> (dict | None, str | None)`.

- [ ] **Step 1: Write the failing tests**

Create `tests/new_product_backlog_factory_runner_test.py`:

```python
"""factory_runner against a fake `claude` executable. No real run is started."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import factory_runner as runner  # noqa: E402

# A stand-in for the claude CLI. The prompt chooses its behaviour, because the
# runner scrubs the environment and a test cannot steer it through that.
FAKE = """#!{python}
import json, os, sys, time
args = sys.argv[1:]
prompt = args[args.index("-p") + 1]
if prompt == "sleep":
    time.sleep(60)
if prompt == "garbage":
    print("this is not json")
    sys.exit(0)
out = {"type": "result", "subtype": "success", "is_error": False, "result": "OK",
       "total_cost_usd": 0.01, "num_turns": 1,
       "credential_expires_at": "2027-01-08T12:00:00Z",
       "modelUsage": {"claude-haiku-5-5": {"inputTokens": 10, "outputTokens": 2,
                                           "cacheReadInputTokens": 0,
                                           "cacheCreationInputTokens": 5, "costUSD": 0.01,
                                           "contextWindow": 1000000}},
       "argv": args, "env": sorted(os.environ), "cwd": os.getcwd(),
       "stdin_closed": sys.stdin.read() == ""}
if prompt == "fail":
    out.update(subtype="error_max_turns", is_error=True)
    print(json.dumps(out))
    sys.exit(1)
print(json.dumps(out))
"""


class RunnerTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.dir = Path(self._dir.name).resolve()
        self.fake = self.dir / "claude"
        self.fake.write_text(FAKE.replace("{python}", sys.executable))
        self.fake.chmod(0o755)

    def tearDown(self):
        self._dir.cleanup()

    def spec(self, prompt="hello", **changes):
        spec = {"binary": str(self.fake), "prompt": prompt, "model": "haiku", "maxTurns": 1,
                "maxBudgetUsd": 0.25, "timeoutSeconds": 20, "cwd": str(self.dir),
                "sessionId": runner.new_session_id()}
        spec.update(changes)
        return spec

    def test_a_good_run(self):
        done = runner.run(self.spec())
        self.assertIsNone(done["error"])
        self.assertEqual(done["exitCode"], 0)
        self.assertFalse(done["timedOut"])
        self.assertGreaterEqual(done["durationMs"], 0)
        result = done["result"]
        self.assertEqual(result["result"], "OK")
        self.assertEqual(os.path.realpath(result["cwd"]), str(self.dir))
        self.assertTrue(result["stdin_closed"])

    def test_the_command_line(self):
        spec = self.spec(tools="", settings="/tmp/s.json", permissionMode="acceptEdits")
        argv = runner.run(spec)["result"]["argv"]
        self.assertEqual(argv[:2], ["-p", "hello"])
        for flag, value in (("--output-format", "json"), ("--model", "haiku"),
                            ("--max-turns", "1"), ("--max-budget-usd", "0.25"),
                            ("--permission-mode", "acceptEdits"),
                            ("--permission-prompts", "none"),
                            ("--session-id", spec["sessionId"]),
                            ("--tools", ""), ("--settings", "/tmp/s.json")):
            self.assertEqual(argv[argv.index(flag) + 1], value, flag)
        plain = runner.run(self.spec())["result"]["argv"]
        self.assertNotIn("--tools", plain)
        self.assertNotIn("--settings", plain)
        self.assertNotIn("--bare", plain)
        self.assertEqual(plain[plain.index("--permission-mode") + 1], "manual")

    def test_the_environment_is_scrubbed(self):
        env = dict(os.environ, ANTHROPIC_API_KEY="sk-x", MY_SECRET="s",
                   CLAUDE_CODE_OAUTH_TOKEN="t")
        seen = runner.run(self.spec(env=env))["result"]["env"]
        self.assertNotIn("ANTHROPIC_API_KEY", seen)
        self.assertNotIn("MY_SECRET", seen)
        self.assertIn("CLAUDE_CODE_OAUTH_TOKEN", seen)
        self.assertIn("PATH", seen)

    def test_scrubbed_env_keeps_only_the_named_keys(self):
        self.assertEqual(
            runner.scrubbed_env({"HOME": "/h", "PATH": "/p", "X": "1", "ANTHROPIC_API_KEY": "k"}),
            {"HOME": "/h", "PATH": "/p"})

    def test_a_run_past_its_time_limit_is_killed(self):
        beats = []
        started = time.time()
        done = runner.run(self.spec("sleep", timeoutSeconds=1),
                          on_heartbeat=lambda: beats.append(1), heartbeat_seconds=0.2)
        self.assertTrue(done["timedOut"])
        self.assertIn("timed out after 1s", done["error"])
        self.assertIsNone(done["result"])
        self.assertLess(time.time() - started, 15)
        self.assertGreaterEqual(len(beats), 2)

    def test_on_start_gets_the_process_id(self):
        pids = []
        runner.run(self.spec(), on_start=pids.append)
        self.assertEqual(len(pids), 1)
        self.assertIsInstance(pids[0], int)

    def test_output_that_is_not_json(self):
        done = runner.run(self.spec("garbage"))
        self.assertIsNone(done["result"])
        self.assertIn("not JSON", done["error"])

    def test_a_failed_run_keeps_its_result_for_the_usage(self):
        done = runner.run(self.spec("fail"))
        self.assertEqual(done["exitCode"], 1)
        self.assertEqual(done["error"], "run failed: error_max_turns")
        self.assertIn("claude-haiku-5-5", runner.usage(done["result"]))

    def test_a_missing_binary(self):
        done = runner.run(self.spec(binary=str(self.dir / "nope")))
        self.assertIsNone(done["exitCode"])
        self.assertTrue(done["error"].startswith("could not start claude"))

    def test_usage(self):
        result = runner.run(self.spec())["result"]
        self.assertEqual(runner.usage(result), {"claude-haiku-5-5": {
            "inputTokens": 10, "outputTokens": 2, "cacheReadInputTokens": 0,
            "cacheCreationInputTokens": 5, "costUSD": 0.01}})
        self.assertEqual(runner.usage(None), {})
        self.assertEqual(runner.usage({"modelUsage": None}), {})


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run them to see them fail**

Run: `python3 -m unittest tests/new_product_backlog_factory_runner_test.py -v`
Expected: `ModuleNotFoundError: No module named 'factory_runner'`.

- [ ] **Step 3: Implement**

Create `skills/new-product-backlog/scripts/factory_runner.py`:

```python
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
```

- [ ] **Step 4: Run the tests to see them pass**

Run: `python3 -m unittest tests/new_product_backlog_factory_runner_test.py -v`
Expected: 10 tests, `OK`, in a few seconds (the time-limit test takes about one).

- [ ] **Step 5: Commit**

```bash
git add skills/new-product-backlog/scripts/factory_runner.py tests/new_product_backlog_factory_runner_test.py
git commit -m "feat(factory): runner for one headless claude run, scrubbed env and hard timeout" -- \
  skills/new-product-backlog/scripts/factory_runner.py tests/new_product_backlog_factory_runner_test.py
```

---

### Task 7: The tick: lock, admission, the daily probe, recovery and upkeep

**Files:**
- Create: `skills/new-product-backlog/scripts/factory.py`
- Test: `tests/new_product_backlog_factory_tick_test.py` (create)

**Interfaces:**
- Consumes: `factory_store` (all of Task 4), `factory_events.append`, `factory_events.upkeep`, `factory_windows.blocks`, `factory_runner.run`, `factory_runner.usage`, `factory_runner.new_session_id`.
- Produces:
  - `factory.PROBE_PROMPT = "Reply with exactly: OK"`, `factory.STAGES: dict = {}`, `factory.LAUNCHD_LOG_MAX = 1_000_000`, `factory.LAUNCHD_LOG_KEEP = 200_000`.
  - `factory.probe_spec(backlog_path, cfg: dict) -> dict` — the probe's run spec, without `sessionId`.
  - `factory.tick(backlog_path, runner=None, now: datetime | None = None, stages: dict | None = None) -> dict`. `runner` has the signature of `factory_runner.run` and defaults to it. `now` fixes the clock (tests). Returns `{"outcome": "locked"}`, or `{"outcome": "disabled" | "stopped" | "blackout", "detail": str}`, or `{"outcome": "idle"}`, or `{"outcome": "ran", "run": str, "stage": str, "item": str | None, "result": "ok" | "failed" | "timeout" | "stopped" | "invalid-result"}`.
  - Private helpers later tasks extend: `_next_work`, `_judge`, `_recover`, `_run`, `_kill_run(run: dict, now: datetime) -> bool`.
  - A **work** dict: `{"kind": "probe" | "item", "stage": str, "item": str | None, "runId": str, "spec": dict}`.
  - State written: `lastTick`, `lastOutcome`, `run` (`{"id", "stage", "item", "startedAt", "heartbeat", "pid", "timeoutSeconds", "sessionId"}` while a run is going, else `None`), `refused`, `probe`, `lastProbeDay`, `lastUpkeepDay`.

- [ ] **Step 1: Write the failing tests**

Create `tests/new_product_backlog_factory_tick_test.py`:

```python
"""factory.tick: admission, the daily probe, recovery, upkeep and the stage
engine. No real run is ever started: every test hands tick a fake runner."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import core  # noqa: E402
import factory  # noqa: E402
import factory_events as events  # noqa: E402
import factory_store as store  # noqa: E402

NOW = datetime(2026, 12, 14, 15, 0, 0, tzinfo=timezone.utc)   # a Monday; 10:00 in New York
MARKET = [{"days": ["mon", "tue", "wed", "thu", "fri"], "start": "09:30", "end": "16:00",
           "tz": "America/New_York"}]
USAGE = {"claude-haiku-5-5": {"inputTokens": 3, "outputTokens": 1, "cacheReadInputTokens": 0,
                              "cacheCreationInputTokens": 9, "costUSD": 0.01}}
NO_PROBE = dict(store.DEFAULT_CONFIG["probe"], enabled=False)


def good(answer="OK"):
    """What factory_runner.run returns for a run that worked."""
    return {"exitCode": 0, "timedOut": False, "durationMs": 5, "error": None, "stderr": "",
            "result": {"type": "result", "subtype": "success", "is_error": False,
                       "result": answer, "total_cost_usd": 0.01,
                       "credential_expires_at": "2027-01-08T12:00:00Z", "modelUsage": USAGE}}


def bad(error="run failed: error_max_turns", timed_out=False):
    return {"exitCode": 1, "timedOut": timed_out, "durationMs": 5, "error": error,
            "stderr": "", "result": None}


class Project(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name).resolve()
        self.path = self.root / "docs" / "backlog" / "product-backlog.json"
        core.init(self.path)
        self.specs = []

    def tearDown(self):
        self._dir.cleanup()

    def configure(self, **changes):
        cfg = store.load_config(self.path)
        cfg.update(changes)
        return store.save_config(self.path, cfg)

    def runner(self, done=None, during=None):
        """A fake factory_runner.run. `during(spec, on_start, on_heartbeat)`
        stands in for whatever the run does while it is going."""
        def run(spec, on_start=None, on_heartbeat=None):
            self.specs.append(spec)
            if during is not None:
                during(spec, on_start, on_heartbeat)
            return done if done is not None else good()
        return run

    def tick(self, runner=None, now=NOW, stages=None):
        return factory.tick(self.path, runner=runner or self.runner(), now=now,
                            stages={} if stages is None else stages)

    def types(self):
        """Event types, oldest first."""
        return [e["type"] for e in reversed(events.recent(self.path, 200))]

    def state(self):
        return store.load_state(self.path)


class AdmissionTest(Project):
    def test_switched_off_by_default(self):
        self.assertEqual(self.tick()["outcome"], "disabled")
        self.assertEqual(self.specs, [])
        state = self.state()
        self.assertEqual(state["lastTick"], "2026-12-14T15:00:00Z")
        self.assertEqual(state["lastOutcome"], "disabled")
        self.assertEqual(state["refused"]["check"], "disabled")

    def test_a_repeated_refusal_is_logged_once(self):
        self.tick()
        self.tick(now=NOW + timedelta(minutes=10))
        self.assertEqual(self.types(), ["tick-refused"])

    def test_a_new_reason_is_logged_again(self):
        self.tick()
        self.configure(enabled=True)
        store.set_stop(self.path, "test", NOW)
        self.assertEqual(self.tick()["outcome"], "stopped")
        self.assertEqual(self.types(), ["tick-refused", "tick-refused"])
        self.assertEqual(self.specs, [])

    def test_inside_a_blackout_window(self):
        self.configure(enabled=True, blackout=MARKET)
        result = self.tick()
        self.assertEqual(result["outcome"], "blackout")
        self.assertIn("until 2026-12-14T21:00:00Z", result["detail"])
        self.assertEqual(self.specs, [])

    def test_a_run_that_could_reach_a_window_does_not_start(self):
        self.configure(enabled=True, blackout=MARKET)        # the probe may take 120 s
        result = self.tick(now=datetime(2026, 12, 14, 14, 29, tzinfo=timezone.utc))
        self.assertEqual(result["outcome"], "blackout")
        self.assertIn("opens at 2026-12-14T14:30:00Z", result["detail"])
        self.assertEqual(self.specs, [])

    def test_nothing_to_do_inside_a_window_is_just_idle(self):
        self.configure(enabled=True, blackout=MARKET, probe=NO_PROBE)
        self.assertEqual(self.tick()["outcome"], "idle")
        self.assertIsNone(self.state()["refused"])

    def test_another_tick_holds_the_lock(self):
        self.configure(enabled=True)
        with store.tick_lock(self.path) as held:
            self.assertTrue(held)
            self.assertEqual(self.tick(), {"outcome": "locked"})
        self.assertEqual(self.specs, [])
        self.assertIsNone(self.state()["lastTick"])

    def test_a_refusal_clears_once_work_runs(self):
        self.tick()
        self.configure(enabled=True)
        self.tick()
        self.assertIsNone(self.state()["refused"])


class ProbeTest(Project):
    def setUp(self):
        super().setUp()
        self.configure(enabled=True)

    def test_the_first_tick_of_the_day_runs_the_probe(self):
        result = self.tick()
        self.assertEqual((result["outcome"], result["stage"], result["item"], result["result"]),
                         ("ran", "probe", None, "ok"))
        spec = self.specs[0]
        self.assertEqual((spec["prompt"], spec["model"], spec["maxTurns"], spec["tools"]),
                         (factory.PROBE_PROMPT, "haiku", 1, ""))
        self.assertEqual(spec["timeoutSeconds"], 120)
        self.assertEqual(len(spec["sessionId"]), 36)
        state = self.state()
        self.assertEqual(state["probe"], {"at": "2026-12-14T15:00:00Z", "ok": True, "error": None,
                                          "credentialExpiresAt": "2027-01-08T12:00:00Z"})
        self.assertEqual(state["lastProbeDay"], "2026-12-14")
        self.assertIsNone(state["run"])
        self.assertEqual(self.types(), ["run-started", "run-finished"])
        finished = events.recent(self.path, 1)[0]
        self.assertEqual((finished["outcome"], finished["usage"], finished["costUsd"]),
                         ("ok", USAGE, 0.01))

    def test_once_a_day(self):
        self.tick()
        self.assertEqual(self.tick(now=NOW + timedelta(hours=1))["outcome"], "idle")
        self.assertEqual(len(self.specs), 1)
        self.assertEqual(self.tick(now=NOW + timedelta(days=1))["outcome"], "ran")
        self.assertEqual(len(self.specs), 2)

    def test_a_failed_probe_is_recorded_and_not_retried_that_day(self):
        result = self.tick(self.runner(bad("run failed: authentication_error")))
        self.assertEqual(result["result"], "failed")
        probe = self.state()["probe"]
        self.assertEqual((probe["ok"], probe["error"]),
                         (False, "run failed: authentication_error"))
        self.assertEqual(self.tick()["outcome"], "idle")

    def test_a_timeout(self):
        result = self.tick(self.runner(bad("timed out after 120s", timed_out=True)))
        self.assertEqual(result["result"], "timeout")
        self.assertFalse(self.state()["probe"]["ok"])

    def test_a_wrong_answer_fails(self):
        self.assertEqual(self.tick(self.runner(good("Sure! OK")))["result"], "failed")
        self.assertEqual(self.state()["probe"]["error"], "the probe did not answer OK")

    def test_the_run_is_visible_while_it_is_going(self):
        seen = {}

        def during(spec, on_start, on_heartbeat):
            on_start(4242)
            on_heartbeat()
            seen.update(store.load_state(self.path)["run"])

        self.tick(self.runner(during=during))
        self.assertEqual((seen["id"], seen["stage"], seen["item"], seen["pid"]),
                         ("20261214T150000Z-probe", "probe", None, 4242))
        self.assertEqual(seen["timeoutSeconds"], 120)
        self.assertIsNone(self.state()["run"])

    def test_a_probe_ended_by_the_stop_switch_is_stopped_not_failed(self):
        def during(spec, on_start, on_heartbeat):
            store.set_stop(self.path, "test", NOW)

        result = self.tick(self.runner(bad("claude exited -15: "), during=during))
        self.assertEqual(result["result"], "stopped")


class RecoverTest(Project):
    def test_a_run_left_by_a_dead_tick_is_closed(self):
        self.configure(enabled=True, probe=NO_PROBE)
        state = self.state()
        state["run"] = {"id": "20261214T140000Z-probe", "stage": "probe", "item": None,
                        "startedAt": "2026-12-14T14:00:00Z", "heartbeat": "2026-12-14T14:00:30Z",
                        "pid": None, "timeoutSeconds": 120, "sessionId": "x"}
        store.save_state(self.path, state)
        self.assertEqual(self.tick()["outcome"], "idle")
        self.assertIsNone(self.state()["run"])
        self.assertEqual(self.types(), ["run-abandoned"])


class UpkeepTest(Project):
    def old_event(self):
        events.append(self.path, "run-finished", stage="probe", outcome="ok",
                      now=datetime(2026, 8, 20, tzinfo=timezone.utc))

    def test_once_a_day_the_log_is_rolled_and_old_run_folders_go(self):
        self.old_event()
        runs = store.runs_dir(self.path)
        old, new = runs / "old", runs / "new"
        for folder in (old, new):
            folder.mkdir(parents=True)
            (folder / "result.json").write_text("{}")
        os.utime(old, (NOW.timestamp() - 8 * 86400,) * 2)
        os.utime(new, (NOW.timestamp() - 86400,) * 2)
        log = store.launchd_log_path(self.path)
        log.write_bytes(b"x" * (factory.LAUNCHD_LOG_MAX + 1))

        self.tick()                                   # switched off: upkeep still runs

        self.assertTrue((store.factory_dir(self.path) / "events-2026-08.jsonl.gz").exists())
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())
        self.assertEqual(log.stat().st_size, factory.LAUNCHD_LOG_KEEP)
        self.assertIn("log-compressed", self.types())
        self.assertEqual(self.state()["lastUpkeepDay"], "2026-12-14")

    def test_not_twice_in_a_day(self):
        self.tick()
        self.old_event()
        self.tick(now=NOW + timedelta(hours=2))
        self.assertTrue((store.factory_dir(self.path) / "events-2026-08.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run them to see them fail**

Run: `python3 -m unittest tests/new_product_backlog_factory_tick_test.py -v`
Expected: `ModuleNotFoundError: No module named 'factory'`.

- [ ] **Step 3: Implement**

Create `skills/new-product-backlog/scripts/factory.py`:

```python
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

import json
import os
import shutil
import signal
from datetime import datetime, timedelta
from pathlib import Path

import core
import factory_events as events
import factory_runner
import factory_store as store
import factory_windows as windows

PROBE_PROMPT = "Reply with exactly: OK"
RUN_DIR_DAYS = 7                # a run's result folder is kept this long
LAUNCHD_LOG_MAX = 1_000_000     # bytes; past this the job's log is trimmed
LAUNCHD_LOG_KEEP = 200_000      # bytes kept after a trim
PID_GRACE_SECONDS = 120         # a recorded pid is trusted this long past its run's limit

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

    done = runner(spec, on_start=on_start, on_heartbeat=on_heartbeat)
    finished = clock()
    outcome, error, stage_result = _judge(path, work, done)
    result = done.get("result") or {}
    events.append(path, "run-finished", now=finished, run=work["runId"], stage=work["stage"],
                  item=work["item"], model=spec["model"], outcome=outcome, error=error,
                  durationMs=done.get("durationMs"),
                  usage=factory_runner.usage(result) or None,
                  costUsd=result.get("total_cost_usd"))
    state["run"] = None
    if work["kind"] == "probe":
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


def _kill_run(run: dict, now: datetime) -> bool:
    """SIGTERM the run's process group, if it can still be alive. The recorded
    pid is trusted only until the run's own time limit (plus a grace), so a
    pid the system has since given to something else is never signalled."""
    pid = run.get("pid")
    if not pid:
        return False
    try:
        started = store.parse_iso(run["startedAt"])
    except (KeyError, TypeError, ValueError):
        return False
    limit = timedelta(seconds=(run.get("timeoutSeconds") or 0) + PID_GRACE_SECONDS)
    if now > started + limit:
        return False
    try:
        os.killpg(pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        return False
    return True


def _recover(path, cfg, state, now) -> None:
    """A run still recorded while a new tick holds the lock was left by a tick
    that died. End it and say so."""
    run = state.get("run")
    if not run:
        return
    killed = _kill_run(run, now)
    events.append(path, "run-abandoned", now=now, run=run.get("id"),
                  stage=run.get("stage"), item=run.get("item"), killed=killed)
    state["run"] = None


def _upkeep(path, cfg, state, now) -> None:
    """Once a day: roll, compress and purge the event log, drop old run
    folders, trim launchd's log."""
    today = store.iso(now)[:10]
    if state.get("lastUpkeepDay") == today:
        return
    state["lastUpkeepDay"] = today
    log = cfg["log"]
    for action, name in events.upkeep(path, log["compressAfterMonths"],
                                      log["deleteAfterMonths"], now=now):
        events.append(path, "log-" + action, now=now, file=name)
    cutoff = now.timestamp() - RUN_DIR_DAYS * 86400
    runs = store.runs_dir(path)
    if runs.is_dir():
        for entry in runs.iterdir():
            if entry.is_dir() and entry.stat().st_mtime < cutoff:
                shutil.rmtree(entry, ignore_errors=True)
    _trim(store.launchd_log_path(path))


def _trim(log_path: Path) -> None:
    try:
        if log_path.stat().st_size <= LAUNCHD_LOG_MAX:
            return
        log_path.write_bytes(log_path.read_bytes()[-LAUNCHD_LOG_KEEP:])
    except OSError:
        pass
```

- [ ] **Step 4: Run the tests to see them pass**

Run: `python3 -m unittest tests/new_product_backlog_factory_tick_test.py -v`
Expected: 18 tests, `OK`.

- [ ] **Step 5: Commit**

```bash
git add skills/new-product-backlog/scripts/factory.py tests/new_product_backlog_factory_tick_test.py
git commit -m "feat(factory): the tick: lock, admission, daily login probe, recovery, upkeep" -- \
  skills/new-product-backlog/scripts/factory.py tests/new_product_backlog_factory_tick_test.py
```

---

### Task 8: The stage engine: run an item's stage, judge it, move or park the item

No real stage exists yet. This task builds the machinery later sub-projects register handlers with, and proves it with fake handlers.

**Files:**
- Modify: `skills/new-product-backlog/scripts/factory.py`
- Modify: `tests/new_product_backlog_factory_tick_test.py` (append)

**Interfaces:**
- Consumes: Task 7's `tick`, `_run`, `_judge`, `_recover`, `_next_work`, `_run_id`; `core.set_factory`, `core.write_lock`, `core.FACTORY_STAGES`, `core.PRIORITIES`, `core.ID_RE`; `gitsync.Committer`; `prioritize.owned_paths`.
- Produces:
  - `factory.SKIP_STAGES = ("decide", "done", "parked")` — stages the launcher never runs, whatever handlers exist.
  - Item selection: among items whose `factory.stage` has a handler and is not in `SKIP_STAGES`, highest priority first, then lowest id.
  - An item **work** dict adds `"handler"` and `"resultPath"`; its spec gains `resultPath` (the same string) and a default `cwd` of the project root.
  - The failure rule: a failed, timed-out or invalid run adds one to `factory.attempts[stage]` and sets `lastError`; at `cfg["maxAttempts"]` the item becomes `parked` with `parkedFrom` and `parkedReason`. A run ended by the stop switch changes nothing.
  - Events: `stage-advanced` (`to`), `stage-failed` (`attempts`, `error`), `item-parked` (`reason`).
  - Each row change is committed by explicit path with the subject `chore(backlog): factory: <id> <what>`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/new_product_backlog_factory_tick_test.py`, above the `if __name__` line:

```python
def handler(target="triage", problems=None):
    """A stage handler as a later sub-project would register it."""
    return {
        "spec": lambda item, cfg, result_path: {
            "prompt": f"groom {item['id']} and write {result_path}", "model": "opus",
            "maxTurns": 40, "maxBudgetUsd": 5, "timeoutSeconds": 900},
        "validate": lambda result: list(problems or []),
        "next": lambda item, result: target,
    }


class StageTest(Project):
    def setUp(self):
        super().setUp()
        self.configure(enabled=True, probe=NO_PROBE)
        self.a = self.add("A")

    def add(self, name, priority="medium", stage="groom"):
        data = core.load(self.path)
        item = core.add_item(data, name=name, priority=priority)
        if stage:
            core.set_factory(data, item["id"], {
                "stage": stage, "stageSince": "2026-12-14T00:00:00Z", "attempts": {}})
        core.save(self.path, data)
        return item["id"]

    def writes(self, result=None, done=None):
        """A runner that leaves a result file, as a stage skill would."""
        def during(spec, on_start, on_heartbeat):
            Path(spec["resultPath"]).write_text(
                json.dumps({"verdict": "stands"} if result is None else result))
        return self.runner(done, during=during)

    def factory_of(self, item_id):
        return core.get_item(core.load(self.path), item_id).get("factory")

    def test_a_good_run_moves_the_item_on(self):
        result = self.tick(self.writes(), stages={"groom": handler()})
        self.assertEqual((result["outcome"], result["stage"], result["item"], result["result"]),
                         ("ran", "groom", self.a, "ok"))
        self.assertEqual(self.factory_of(self.a), {
            "stage": "triage", "stageSince": "2026-12-14T15:00:00Z", "attempts": {}})
        spec = self.specs[0]
        self.assertEqual(spec["cwd"], str(self.root))
        result_path = Path(spec["resultPath"])
        self.assertEqual(result_path.name, "result.json")
        self.assertEqual(result_path.parent.name, f"20261214T150000Z-groom-{self.a}")
        self.assertEqual(result_path.parent.parent, store.runs_dir(self.path))
        self.assertIn(str(result_path), spec["prompt"])
        self.assertEqual(self.types(), ["run-started", "run-finished", "stage-advanced"])

    def test_highest_priority_first_then_lowest_id(self):
        self.add("B")
        c = self.add("C", priority="critical")
        stages = {"groom": handler()}
        self.assertEqual(self.tick(self.writes(), stages=stages)["item"], c)
        self.assertEqual(self.tick(self.writes(), stages=stages)["item"], self.a)

    def test_stages_without_a_handler_and_the_waiting_stages_are_skipped(self):
        self.add("B", stage="build")
        self.add("C", stage="parked")
        self.add("D", stage="decide")
        self.add("E", stage=None)
        stages = {"groom": handler("build"), "parked": handler(), "decide": handler()}
        self.assertEqual(self.tick(self.writes(), stages=stages)["item"], self.a)
        self.assertEqual(self.tick(self.writes(), stages=stages)["outcome"], "idle")

    def test_no_result_file_is_a_failed_attempt(self):
        result = self.tick(stages={"groom": handler()})
        self.assertEqual(result["result"], "invalid-result")
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["attempts"], state["lastError"]),
                         ("groom", {"groom": 1}, "the run wrote no result file"))
        self.assertEqual(self.types()[-1], "stage-failed")

    def test_the_second_failure_parks_the_item(self):
        stages = {"groom": handler()}
        self.tick(stages=stages)
        self.tick(stages=stages, now=NOW + timedelta(minutes=10))
        state = self.factory_of(self.a)
        self.assertEqual((state["stage"], state["parkedFrom"], state["attempts"]),
                         ("parked", "groom", {"groom": 2}))
        self.assertIn("groom failed 2 times", state["parkedReason"])
        self.assertEqual(self.types()[-1], "item-parked")
        self.assertEqual(self.tick(stages=stages, now=NOW + timedelta(minutes=20))["outcome"],
                         "idle")

    def test_a_result_the_handler_rejects(self):
        self.tick(self.writes(), stages={"groom": handler(problems=["verdict: unknown value"])})
        self.assertEqual(self.factory_of(self.a)["lastError"], "verdict: unknown value")

    def test_a_result_that_is_not_an_object(self):
        self.tick(self.writes(result=[1]), stages={"groom": handler()})
        self.assertEqual(self.factory_of(self.a)["lastError"],
                         "the result file must hold a JSON object")

    def test_a_failed_run_then_a_timeout(self):
        stages = {"groom": handler()}
        self.assertEqual(self.tick(self.writes(done=bad()), stages=stages)["result"], "failed")
        late = self.tick(self.writes(done=bad("timed out after 900s", timed_out=True)),
                         stages=stages, now=NOW + timedelta(minutes=10))
        self.assertEqual(late["result"], "timeout")
        self.assertEqual(self.factory_of(self.a)["stage"], "parked")

    def test_an_unknown_next_stage_is_a_failure(self):
        self.tick(self.writes(), stages={"groom": handler("nowhere")})
        state = self.factory_of(self.a)
        self.assertEqual(state["stage"], "groom")
        self.assertIn("unknown stage", state["lastError"])

    def test_success_keeps_the_attempt_history_and_drops_the_error(self):
        stages = {"groom": handler()}
        self.tick(stages=stages)                                    # one failure
        self.tick(self.writes(), stages=stages, now=NOW + timedelta(minutes=10))
        self.assertEqual(self.factory_of(self.a), {
            "stage": "triage", "stageSince": "2026-12-14T15:10:00Z",
            "attempts": {"groom": 1}})

    def test_an_item_moved_during_the_run_is_left_alone(self):
        def during(spec, on_start, on_heartbeat):
            data = core.load(self.path)
            core.set_factory(data, self.a, {"stage": "decide", "stageSince": "x",
                                            "attempts": {}})
            core.save(self.path, data)

        self.tick(self.runner(during=during), stages={"groom": handler()})
        self.assertEqual(self.factory_of(self.a)["stage"], "decide")
        self.assertEqual(self.types(), ["run-started", "run-finished"])

    def test_a_run_ended_by_the_stop_switch_is_not_an_attempt(self):
        def during(spec, on_start, on_heartbeat):
            store.set_stop(self.path, "test", NOW)

        result = self.tick(self.runner(bad("claude exited -15: "), during=during),
                           stages={"groom": handler()})
        self.assertEqual(result["result"], "stopped")
        self.assertEqual(self.factory_of(self.a)["attempts"], {})

    def test_a_run_abandoned_by_a_dead_tick_counts_as_a_failure(self):
        state = self.state()
        state["run"] = {"id": "r", "stage": "groom", "item": self.a,
                        "startedAt": "2026-12-14T14:00:00Z", "heartbeat": "2026-12-14T14:00:30Z",
                        "pid": None, "timeoutSeconds": 900, "sessionId": "x"}
        store.save_state(self.path, state)
        self.tick(stages={})
        self.assertEqual(self.factory_of(self.a)["attempts"], {"groom": 1})
        self.assertEqual(self.types(), ["run-abandoned", "stage-failed"])

    def test_the_blackout_check_uses_the_stage_run_length(self):
        self.configure(blackout=MARKET)                 # the handler's run may take 15 min
        stages = {"groom": handler()}
        early = datetime(2026, 12, 14, 13, 0, tzinfo=timezone.utc)
        self.assertEqual(self.tick(self.writes(), stages=stages, now=early)["outcome"], "ran")
        b = self.add("B")
        close = datetime(2026, 12, 14, 14, 20, tzinfo=timezone.utc)
        self.assertEqual(self.tick(self.writes(), stages=stages, now=close)["outcome"],
                         "blackout")
        self.assertEqual(list(store.runs_dir(self.path).glob("*-" + b)), [])


def git(cwd, *args):
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    if r.returncode:
        raise AssertionError(f"git {' '.join(args)} failed: {r.stderr}")
    return r.stdout


class CommitTest(Project):
    """The launcher commits its own row changes, and only those. The operator
    works on the same branch, so their staged, unstaged and untracked files
    must come through a tick untouched."""

    def setUp(self):
        super().setUp()
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "config", "user.email", "factory@example.com")
        git(self.root, "config", "user.name", "Factory Test")
        git(self.root, "config", "commit.gpgsign", "false")
        git(self.root, "config", "core.hooksPath", str(self.root / ".git" / "hooks"))
        (self.root / "src").mkdir()
        (self.root / "src" / "a.py").write_text("one\n")
        (self.root / "src" / "b.py").write_text("one\n")
        self.configure(enabled=True, probe=NO_PROBE)
        data = core.load(self.path)
        self.a = core.add_item(data, name="A")["id"]
        core.set_factory(data, self.a, {"stage": "groom", "stageSince": "x", "attempts": {}})
        core.save(self.path, data)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "base")

    def test_only_the_backlog_is_committed(self):
        (self.root / "src" / "a.py").write_text("two\n")              # unstaged
        (self.root / "src" / "b.py").write_text("two\n")
        git(self.root, "add", "src/b.py")                             # staged
        (self.root / "notes.txt").write_text("mine\n")                # untracked

        def during(spec, on_start, on_heartbeat):
            Path(spec["resultPath"]).write_text("{}")

        self.tick(self.runner(during=during), stages={"groom": handler()})

        self.assertEqual(git(self.root, "log", "-1", "--format=%s").strip(),
                         f"chore(backlog): factory: {self.a} groom -> triage")
        self.assertEqual(git(self.root, "show", "--name-only", "--format=", "HEAD").split(),
                         ["docs/backlog/product-backlog.json"])
        self.assertEqual(sorted(git(self.root, "status", "--porcelain").splitlines()),
                         sorted([" M src/a.py", "M  src/b.py", "?? notes.txt"]))
```

- [ ] **Step 2: Run them to see them fail**

Run: `python3 -m unittest tests/new_product_backlog_factory_tick_test.py -v`
Expected: the 18 earlier tests pass; `StageTest` and `CommitTest` fail, most with `AssertionError: 'idle' != 'ran'` or `KeyError: 'stage'`.

- [ ] **Step 3: Implement in `factory.py`**

Add below `PID_GRACE_SECONDS`:

```python
SKIP_STAGES = ("decide", "done", "parked")   # never run: waiting on the operator, or finished
```

Replace `_next_work` with:

```python
def _project_root(path: Path) -> Path:
    """<root> when the backlog is at <root>/docs/backlog/, else its folder."""
    folder = path.parent
    if folder.name == "backlog" and folder.parent.name == "docs":
        return folder.parent.parent
    return folder


def _next_work(path, cfg, state, now, stages):
    """The probe when it is due; else the first item whose stage has a
    handler, highest priority first, then lowest id."""
    if cfg["probe"]["enabled"] and state.get("lastProbeDay") != store.iso(now)[:10]:
        return {"kind": "probe", "stage": "probe", "item": None,
                "runId": _run_id(now, "probe", None), "spec": probe_spec(path, cfg)}
    if not stages:
        return None
    ready = [item for item in core.load(path)["items"]
             if item.get("factory")
             and item["factory"]["stage"] in stages
             and item["factory"]["stage"] not in SKIP_STAGES]
    if not ready:
        return None
    ready.sort(key=lambda item: (core.PRIORITIES.index(item["priority"]),
                                 int(core.ID_RE.match(item["id"]).group(1))))
    item = ready[0]
    stage = item["factory"]["stage"]
    run_id = _run_id(now, stage, item["id"])
    result_path = store.runs_dir(path) / run_id / "result.json"
    spec = dict(stages[stage]["spec"](item, cfg, result_path))
    spec.setdefault("cwd", str(_project_root(path)))
    spec["resultPath"] = str(result_path)
    return {"kind": "item", "stage": stage, "item": item["id"], "runId": run_id,
            "handler": stages[stage], "resultPath": str(result_path), "spec": spec}
```

In `_run`, add the result folder before the run starts and the settle call after it. The start of the function becomes:

```python
def _run(path, cfg, state, runner, clock, work, now) -> dict:
    spec = dict(work["spec"])
    spec["sessionId"] = factory_runner.new_session_id()
    if work["kind"] == "item":
        # Made only now, after every admission check, so a refused tick
        # leaves no empty folder behind.
        Path(work["resultPath"]).parent.mkdir(parents=True, exist_ok=True)
```

and its last block becomes:

```python
    state["run"] = None
    if work["kind"] == "probe":
        state["lastProbeDay"] = store.iso(now)[:10]
        state["probe"] = {"at": store.iso(finished), "ok": outcome == "ok", "error": error,
                          "credentialExpiresAt": result.get("credential_expires_at")}
    else:
        _settle(path, cfg, work, outcome, error, stage_result, finished)
    return {"outcome": "ran", "run": work["runId"], "stage": work["stage"],
            "item": work["item"], "result": outcome}
```

Replace `_judge` with:

```python
def _judge(path, work, done):
    """(outcome, error, stage_result) for a finished run. The outcome is one
    of ok, failed, timeout, stopped, invalid-result. The model's own claim of
    success counts for nothing: only what it produced is checked."""
    if done.get("timedOut"):
        return "timeout", done.get("error"), None
    if done.get("error"):
        # A run ended by the stop switch dies with an error; that is not a failure.
        return ("stopped" if store.stopped(path) else "failed"), done["error"], None
    if work["kind"] == "probe":
        answer = str((done.get("result") or {}).get("result") or "").strip()
        if answer != "OK":
            return "failed", "the probe did not answer OK", None
        return "ok", None, None
    try:
        stage_result = json.loads(Path(work["resultPath"]).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return "invalid-result", "the run wrote no result file", None
    except (OSError, ValueError) as e:
        return "invalid-result", f"the result file could not be read as JSON: {e}", None
    if not isinstance(stage_result, dict):
        return "invalid-result", "the result file must hold a JSON object", None
    problems = work["handler"]["validate"](stage_result)
    if problems:
        return "invalid-result", "; ".join(problems), None
    return "ok", None, stage_result
```

Add after `_judge`:

```python
def _settle(path, cfg, work, outcome, error, stage_result, now) -> None:
    """Write what a finished run means for its item: the next stage, one more
    failed attempt, or parked. A run ended by the stop switch changes nothing.
    `work` needs only "stage" and "item" unless the outcome is ok."""
    if outcome == "stopped":
        return
    stage, item_id = work["stage"], work["item"]
    with core.write_lock(path):
        data = core.load(path)
        try:
            item = core.get_item(data, item_id)
        except core.BacklogError:
            return                                # removed while the run was going
        state = dict(item.get("factory") or {})
        if state.get("stage") != stage:
            return                                # the operator moved it meanwhile
        target = None
        if outcome == "ok":
            target = work["handler"]["next"](item, stage_result)
            if target not in core.FACTORY_STAGES:
                outcome = "invalid-result"
                error = f"the handler named an unknown stage: {target!r}"
        attempts = dict(state.get("attempts") or {})
        if outcome == "ok":
            state = {"stage": target, "stageSince": store.iso(now), "attempts": attempts}
            kind, extra = "stage-advanced", {"to": target}
            line = f"factory: {item_id} {stage} -> {target}"
        else:
            why = error or outcome
            attempts[stage] = attempts.get(stage, 0) + 1
            state["attempts"] = attempts
            state["lastError"] = why
            if attempts[stage] >= cfg["maxAttempts"]:
                reason = f"{stage} failed {attempts[stage]} times: {why}"
                state.update(stage="parked", stageSince=store.iso(now),
                             parkedFrom=stage, parkedReason=reason)
                kind, extra = "item-parked", {"reason": reason}
                line = f"factory: {item_id} parked at {stage}"
            else:
                kind, extra = "stage-failed", {"attempts": attempts[stage], "error": why}
                line = f"factory: {item_id} {stage} failed, will retry"
        core.set_factory(data, item_id, state)
        core.save(path, data)
    events.append(path, kind, now=now, item=item_id, stage=stage, **extra)
    _commit(path, [line])


def _commit(path: Path, lines: list) -> None:
    """Commit the launcher's row changes the way the editor commits its own:
    by explicit path, only the owned files, never pushed. A no-op outside a
    git work tree."""
    import gitsync
    import prioritize
    committer = gitsync.Committer(path.parent, prioritize.owned_paths(path))
    for line in lines:
        committer.note(line)
    committer.close()
```

In `_recover`, add the item's failure as the last lines of the function:

```python
    state["run"] = None
    if run.get("item"):
        _settle(path, cfg, {"stage": run["stage"], "item": run["item"]},
                "failed", "the launcher died during the run", None, now)
```

- [ ] **Step 4: Run the tests to see them pass**

Run: `python3 -m unittest tests/new_product_backlog_factory_tick_test.py -v`
Expected: 33 tests, `OK`.

- [ ] **Step 5: Commit**

```bash
git commit -m "feat(factory): stage engine: run, judge, advance, retry once, park" -- \
  skills/new-product-backlog/scripts/factory.py tests/new_product_backlog_factory_tick_test.py
```

---

### Task 9: Operator actions and the status projection

**Files:**
- Modify: `skills/new-product-backlog/scripts/factory.py`
- Test: `tests/new_product_backlog_factory_ops_test.py` (create)

**Interfaces:**
- Consumes: Task 7's `_kill_run`; `factory_store`, `factory_events`, `factory_windows.active`, `factory_windows.next_start`, `core.set_factory`, `core.write_lock`.
- Produces:
  - `factory.stop(backlog_path, by: str, now=None) -> {"stopped": True, "killed": bool}` — sets the stop switch and ends the current run's process group.
  - `factory.resume(backlog_path, by: str, now=None) -> {"stopped": False, "cleared": bool}`.
  - `factory.set_stage(backlog_path, item_id: str, stage: str, now=None) -> dict` — puts the item at a stage with empty attempt counts (entering, moving or unparking). Returns the item. Raises `BacklogError`.
  - `factory.leave(backlog_path, item_id: str, now=None) -> dict` — removes the item's factory object. Returns the item.
  - `factory.status(backlog_path, now=None) -> dict` with exactly these keys: `now` (ISO), `config`, `state`, `stopped` (`{"at", "by"}` or `None`), `blackout` (`{"active": bool, "until": ISO | None, "next": ISO | None}`), `board` (`{stage: [{"id", "name", "priority", "stageSince", "attempts", "lastError", "parkedFrom", "parkedReason"}]}`), `recent` (the 50 newest events, newest first), `days` (14 days of totals). Read-only: it creates nothing.

- [ ] **Step 1: Write the failing tests**

Create `tests/new_product_backlog_factory_ops_test.py`:

```python
"""factory: stop, resume, set_stage, leave and the status projection."""
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import core  # noqa: E402
import factory  # noqa: E402
import factory_events as events  # noqa: E402
import factory_store as store  # noqa: E402

NOW = datetime(2026, 12, 14, 15, 0, 0, tzinfo=timezone.utc)   # a Monday; 10:00 in New York
MARKET = [{"days": ["mon", "tue", "wed", "thu", "fri"], "start": "09:30", "end": "16:00",
           "tz": "America/New_York"}]
USAGE = {"claude-haiku-5-5": {"inputTokens": 3, "outputTokens": 1, "cacheReadInputTokens": 0,
                              "cacheCreationInputTokens": 9, "costUSD": 0.01}}
SLEEPER = [sys.executable, "-c", "import time; time.sleep(60)"]


class Project(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name).resolve()
        self.path = self.root / "docs" / "backlog" / "product-backlog.json"
        core.init(self.path)

    def tearDown(self):
        self._dir.cleanup()

    def add(self, name, priority="medium"):
        data = core.load(self.path)
        item = core.add_item(data, name=name, priority=priority)
        core.save(self.path, data)
        return item["id"]

    def item(self, item_id):
        return core.get_item(core.load(self.path), item_id)

    def types(self):
        return [e["type"] for e in reversed(events.recent(self.path, 200))]

    def record_run(self, pid, started_at, timeout):
        state = store.load_state(self.path)
        state["run"] = {"id": "r", "stage": "probe", "item": None, "startedAt": started_at,
                        "heartbeat": started_at, "pid": pid, "timeoutSeconds": timeout,
                        "sessionId": "x"}
        store.save_state(self.path, state)


class StopTest(Project):
    def test_stop_and_resume(self):
        self.assertEqual(factory.stop(self.path, "editor", NOW),
                         {"stopped": True, "killed": False})
        self.assertEqual(store.stopped(self.path),
                         {"at": "2026-12-14T15:00:00Z", "by": "editor"})
        self.assertEqual(factory.resume(self.path, "editor", NOW),
                         {"stopped": False, "cleared": True})
        self.assertEqual(factory.resume(self.path, "editor", NOW),
                         {"stopped": False, "cleared": False})
        self.assertIsNone(store.stopped(self.path))
        self.assertEqual(self.types(), ["stopped", "resumed"])

    def test_stop_ends_the_current_run(self):
        child = subprocess.Popen(SLEEPER, start_new_session=True)
        try:
            self.record_run(child.pid, store.iso(NOW), 600)
            result = factory.stop(self.path, "editor", NOW + timedelta(seconds=30))
            self.assertTrue(result["killed"])
            self.assertEqual(child.wait(timeout=10), -signal.SIGTERM)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()

    def test_a_pid_past_its_run_time_is_never_signalled(self):
        child = subprocess.Popen(SLEEPER, start_new_session=True)
        try:
            self.record_run(child.pid, "2026-12-14T10:00:00Z", 60)    # five hours ago
            self.assertFalse(factory.stop(self.path, "editor", NOW)["killed"])
            time.sleep(0.2)
            self.assertIsNone(child.poll())
        finally:
            child.kill()
            child.wait()


class StageTest(Project):
    def test_set_stage_enters_moves_and_unparks(self):
        a = self.add("A")
        item = factory.set_stage(self.path, a, "groom", NOW)
        self.assertEqual(item["factory"], {"stage": "groom", "stageSince": "2026-12-14T15:00:00Z",
                                           "attempts": {}})
        data = core.load(self.path)
        core.set_factory(data, a, {"stage": "parked", "stageSince": "x",
                                   "attempts": {"groom": 2}, "parkedFrom": "groom",
                                   "parkedReason": "r", "lastError": "e"})
        core.save(self.path, data)
        factory.set_stage(self.path, a, "groom", NOW + timedelta(hours=1))
        self.assertEqual(self.item(a)["factory"], {
            "stage": "groom", "stageSince": "2026-12-14T16:00:00Z", "attempts": {}})
        self.assertEqual(self.types(), ["stage-set", "stage-set"])

    def test_bad_requests_change_nothing(self):
        a = self.add("A")
        with self.assertRaises(core.BacklogError):
            factory.set_stage(self.path, a, "nowhere", NOW)
        with self.assertRaises(core.BacklogError):
            factory.set_stage(self.path, "BL-999", "groom", NOW)
        self.assertNotIn("factory", self.item(a))
        self.assertEqual(self.types(), [])

    def test_leave(self):
        a = self.add("A")
        factory.set_stage(self.path, a, "groom", NOW)
        self.assertNotIn("factory", factory.leave(self.path, a, NOW))
        self.assertNotIn("factory", self.item(a))
        self.assertEqual(self.types(), ["stage-set", "left"])


class StatusTest(Project):
    def test_a_fresh_project(self):
        status = factory.status(self.path, NOW)
        self.assertEqual(sorted(status), ["blackout", "board", "config", "days", "now",
                                          "recent", "state", "stopped"])
        self.assertEqual(status["now"], "2026-12-14T15:00:00Z")
        self.assertEqual(status["config"], store.DEFAULT_CONFIG)
        self.assertEqual(status["state"], store.EMPTY_STATE)
        self.assertIsNone(status["stopped"])
        self.assertEqual(status["blackout"], {"active": False, "until": None, "next": None})
        self.assertEqual((status["board"], status["recent"], status["days"]), ({}, [], {}))
        self.assertFalse(store.factory_dir(self.path).exists())      # it creates nothing

    def test_everything_the_tab_shows(self):
        cfg = store.load_config(self.path)
        cfg.update(enabled=True, blackout=MARKET)
        store.save_config(self.path, cfg)
        a, b = self.add("A", priority="critical"), self.add("B")
        factory.set_stage(self.path, a, "groom", NOW)
        factory.set_stage(self.path, b, "parked", NOW)
        factory.stop(self.path, "editor", NOW)
        events.append(self.path, "run-finished", now=NOW, stage="probe", outcome="ok",
                      usage=USAGE)

        status = factory.status(self.path, NOW)

        self.assertEqual(status["blackout"], {"active": True, "until": "2026-12-14T21:00:00Z",
                                              "next": "2026-12-15T14:30:00Z"})
        self.assertEqual(status["stopped"]["by"], "editor")
        self.assertEqual(status["board"]["groom"], [{
            "id": a, "name": "A", "priority": "critical",
            "stageSince": "2026-12-14T15:00:00Z", "attempts": {}, "lastError": None,
            "parkedFrom": None, "parkedReason": None}])
        self.assertEqual([entry["id"] for entry in status["board"]["parked"]], [b])
        self.assertEqual(status["days"]["2026-12-14"]["runs"], 1)
        self.assertEqual(status["recent"][0]["type"], "run-finished")

    def test_a_project_with_no_backlog_file(self):
        elsewhere = self.root / "other" / "product-backlog.json"
        self.assertEqual(factory.status(elsewhere, NOW)["board"], {})


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run them to see them fail**

Run: `python3 -m unittest tests/new_product_backlog_factory_ops_test.py -v`
Expected: `AttributeError: module 'factory' has no attribute 'stop'` (and `set_stage`, `leave`, `status`).

- [ ] **Step 3: Implement in `factory.py`**

Append to the end of the file:

```python
# ------------------------------------------------- the operator's actions ----

def stop(backlog_path, by: str, now: datetime | None = None) -> dict:
    """Set the stop switch and end the current run. Nothing starts again
    until resume()."""
    path = Path(backlog_path).resolve()
    now = now or store.now_utc()
    store.set_stop(path, by, now)
    run = store.load_state(path).get("run")
    killed = bool(run) and _kill_run(run, now)
    events.append(path, "stopped", now=now, by=by, killed=killed)
    return {"stopped": True, "killed": killed}


def resume(backlog_path, by: str, now: datetime | None = None) -> dict:
    path = Path(backlog_path).resolve()
    cleared = store.clear_stop(path)
    if cleared:
        events.append(path, "resumed", now=now or store.now_utc(), by=by)
    return {"stopped": False, "cleared": cleared}


def set_stage(backlog_path, item_id: str, stage: str, now: datetime | None = None) -> dict:
    """Put an item at a stage: entering the factory, moving it, or unparking
    it. Attempt counts start again. Returns the item."""
    path = Path(backlog_path).resolve()
    now = now or store.now_utc()
    with core.write_lock(path):
        data = core.load(path)
        item = core.set_factory(data, item_id, {
            "stage": stage, "stageSince": store.iso(now), "attempts": {}})
        core.save(path, data)
    events.append(path, "stage-set", now=now, item=item_id, stage=stage)
    return item


def leave(backlog_path, item_id: str, now: datetime | None = None) -> dict:
    """Take an item out of the factory. Returns the item."""
    path = Path(backlog_path).resolve()
    with core.write_lock(path):
        data = core.load(path)
        item = core.set_factory(data, item_id, None)
        core.save(path, data)
    events.append(path, "left", now=now or store.now_utc(), item=item_id)
    return item


# ------------------------------------------------------------- status ----

def status(backlog_path, now: datetime | None = None) -> dict:
    """Everything the Factory tab and `factory status` show. Reads only."""
    path = Path(backlog_path).resolve()
    now = now or store.now_utc()
    cfg = store.load_config(path)
    hit = windows.active(cfg["blackout"], now)
    upcoming = windows.next_start(cfg["blackout"], now)
    try:
        items = core.load(path)["items"]
    except core.BacklogError:
        items = []
    board: dict = {}
    for item in items:
        state = item.get("factory")
        if not state:
            continue
        board.setdefault(state["stage"], []).append({
            "id": item["id"], "name": item["name"], "priority": item["priority"],
            "stageSince": state["stageSince"], "attempts": state.get("attempts", {}),
            "lastError": state.get("lastError"), "parkedFrom": state.get("parkedFrom"),
            "parkedReason": state.get("parkedReason")})
    return {
        "now": store.iso(now),
        "config": cfg,
        "state": store.load_state(path),
        "stopped": store.stopped(path),
        "blackout": {"active": hit is not None,
                     "until": store.iso(hit[1]) if hit else None,
                     "next": store.iso(upcoming) if upcoming else None},
        "board": board,
        "recent": events.recent(path, 50),
        "days": events.days(path, 14, now=now),
    }
```

- [ ] **Step 4: Run the tests to see them pass**

Run: `python3 -m unittest tests/new_product_backlog_factory_ops_test.py tests/new_product_backlog_factory_tick_test.py -v`
Expected: 9 + 33 tests, `OK`.

- [ ] **Step 5: Commit**

```bash
git add tests/new_product_backlog_factory_ops_test.py
git commit -m "feat(factory): stop, resume, set-stage, leave and the status projection" -- \
  skills/new-product-backlog/scripts/factory.py tests/new_product_backlog_factory_ops_test.py
```

---

### Task 10: The `factory` command group in the CLI

**Files:**
- Modify: `skills/new-product-backlog/scripts/backlog.py`
- Modify: `tests/new_product_backlog_core_test.py` (`VersionTest`)
- Test: `tests/new_product_backlog_factory_cli_test.py` (create)

**Interfaces:**
- Consumes: `factory.tick`, `factory.status`, `factory.stop`, `factory.resume`, `factory.set_stage`, `factory.leave`; `factory_store.load_config`, `save_config`; `factory_events.append`.
- Produces these commands (exit 0 on success, 1 on a `BacklogError`, 2 on a usage error):

| Command | Prints |
|---|---|
| `factory tick <path>` | nothing, unless a run happened: then the result as one JSON line |
| `factory status <path> [--json]` | four lines starting `factory:`, `last tick:`, `login probe:`, `items:`; or the full status JSON |
| `factory stop <path>` | `stopped`, plus ` (the current run was ended)` when it was |
| `factory resume <path>` | `resumed` or `was not stopped` |
| `factory enable <path>` / `disable <path>` | `the factory is switched on` / `off` |
| `factory config <path> [--set FILE]` | the config JSON; with `--set`, `ok` after replacing it from FILE |
| `factory set-stage <path> <id> <stage>` | `<id>: <stage>` |
| `factory leave <path> <id>` | `<id>: left the factory` |

  - `backlog.__version__ == "1.2"`.

- [ ] **Step 1: Write the failing tests**

Create `tests/new_product_backlog_factory_cli_test.py`:

```python
"""`backlog.py factory ...` as a subprocess. No test here switches the factory
on and then ticks, because that would start a real probe run."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
CLI = SCRIPTS / "backlog.py"


def _run(*args):
    return subprocess.run([sys.executable, str(CLI), *args], capture_output=True, text=True)


class FactoryCliTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name).resolve()
        self.path = self.root / "docs" / "backlog" / "product-backlog.json"
        r = _run("init", str(self.path))
        self.assertEqual(r.returncode, 0, r.stderr)

    def tearDown(self):
        self._dir.cleanup()

    def factory(self, action, *args):
        return _run("factory", action, str(self.path), *args)

    def ok(self, action, *args):
        r = self.factory(action, *args)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def status(self):
        return json.loads(self.ok("status", "--json"))

    def test_status_on_a_fresh_project(self):
        self.assertEqual(self.ok("status").splitlines(), [
            "factory: off", "last tick: never", "login probe: not run yet",
            "items: none in the factory"])
        self.assertIs(self.status()["config"]["enabled"], False)

    def test_enable_and_disable(self):
        self.assertEqual(self.ok("enable").strip(), "the factory is switched on")
        self.assertIs(self.status()["config"]["enabled"], True)
        self.assertEqual(self.ok("disable").strip(), "the factory is switched off")
        self.assertIs(self.status()["config"]["enabled"], False)
        self.assertEqual([e["type"] for e in self.status()["recent"]],
                         ["config-changed", "config-changed"])

    def test_a_tick_while_switched_off_starts_nothing_and_prints_nothing(self):
        self.assertEqual(self.ok("tick"), "")
        state = self.status()["state"]
        self.assertEqual(state["lastOutcome"], "disabled")
        self.assertIsNotNone(state["lastTick"])

    def test_config_round_trip_and_validation(self):
        cfg = json.loads(self.ok("config"))
        cfg["tickMinutes"] = 5
        draft = self.root / "draft.json"
        draft.write_text(json.dumps(cfg))
        self.assertEqual(self.ok("config", "--set", str(draft)).strip(), "ok")
        self.assertEqual(json.loads(self.ok("config"))["tickMinutes"], 5)

        cfg["tickMinutes"] = 0
        draft.write_text(json.dumps(cfg))
        r = self.factory("config", "--set", str(draft))
        self.assertEqual(r.returncode, 1)
        self.assertIn("tickMinutes", r.stderr)
        self.assertEqual(json.loads(self.ok("config"))["tickMinutes"], 5)

        r = self.factory("config", "--set", str(self.root / "missing.json"))
        self.assertEqual(r.returncode, 1)

    def test_a_corrupt_config_fails_the_tick_loudly(self):
        self.ok("enable")
        (self.path.parent / "factory" / "config.json").write_text("{not json")
        r = self.factory("tick")
        self.assertEqual(r.returncode, 1)
        self.assertIn("error:", r.stderr)

    def test_set_stage_and_leave(self):
        r = _run("add", str(self.path), "--name", "A")
        item_id = r.stdout.strip()
        self.assertEqual(self.ok("set-stage", item_id, "groom").strip(), f"{item_id}: groom")
        item = json.loads(_run("get", str(self.path), item_id).stdout)
        self.assertEqual(item["factory"]["stage"], "groom")
        self.assertEqual(self.ok("status").splitlines()[-1], "items: groom 1")
        self.assertEqual(self.ok("leave", item_id).strip(), f"{item_id}: left the factory")
        item = json.loads(_run("get", str(self.path), item_id).stdout)
        self.assertNotIn("factory", item)

    def test_bad_stage_and_bad_item(self):
        _run("add", str(self.path), "--name", "A")
        self.assertEqual(self.factory("set-stage", "BL-001", "nowhere").returncode, 2)
        self.assertEqual(self.factory("set-stage", "BL-999", "groom").returncode, 1)
        self.assertEqual(self.factory("leave", "BL-999").returncode, 1)

    def test_stop_and_resume(self):
        self.ok("enable")
        self.assertEqual(self.ok("stop").strip(), "stopped")
        self.assertEqual(self.ok("status").splitlines()[0], "factory: stopped by cli")
        self.assertEqual(self.ok("resume").strip(), "resumed")
        self.assertEqual(self.ok("resume").strip(), "was not stopped")
        self.assertEqual(self.ok("status").splitlines()[0], "factory: idle")

    def test_a_missing_action_is_a_usage_error(self):
        self.assertEqual(_run("factory").returncode, 2)


if __name__ == "__main__":
    unittest.main()
```

In `tests/new_product_backlog_core_test.py`, `VersionTest.test_version_flag`: change `self.assertIn("1.1", r.stdout)` to:

```python
        self.assertIn("1.2", r.stdout)
```

- [ ] **Step 2: Run them to see them fail**

Run: `python3 -m unittest tests/new_product_backlog_factory_cli_test.py -v`
Expected: every test fails with exit code 2 and `invalid choice: 'factory'` in stderr.

- [ ] **Step 3: Implement in `backlog.py`**

In the module docstring, add these lines after the `prioritize-learn` line:

```
  factory tick <path>                  (one launcher pass; what launchd runs)
  factory status <path> [--json]
  factory stop <path> | factory resume <path>
  factory enable <path> | factory disable <path>
  factory config <path> [--set FILE]   (print the settings, or replace them)
  factory set-stage <path> <id> <stage> | factory leave <path> <id>
```

Change `__version__ = "1.1"` to:

```python
__version__ = "1.2"
```

In `build_parser`, before `return p`, add:

```python
    sp = sub.add_parser("factory")
    fsub = sp.add_subparsers(dest="action", required=True)
    for name in ("tick", "stop", "resume", "enable", "disable"):
        fsub.add_parser(name).add_argument("path")
    fp = fsub.add_parser("status"); fp.add_argument("path")
    fp.add_argument("--json", action="store_true", help="print the full status as JSON")
    fp = fsub.add_parser("config"); fp.add_argument("path")
    fp.add_argument("--set", dest="set_file", help="replace the settings from this JSON file")
    fp = fsub.add_parser("set-stage"); fp.add_argument("path"); fp.add_argument("id")
    fp.add_argument("stage", choices=core.FACTORY_STAGES)
    fp = fsub.add_parser("leave"); fp.add_argument("path"); fp.add_argument("id")
```

Add these two functions above `build_parser`:

```python
def _factory_lines(status: dict) -> list:
    """`factory status` for a person: four lines."""
    cfg, state = status["config"], status["state"]
    run = state.get("run")
    if not cfg["enabled"]:
        head = "off"
    elif status["stopped"]:
        head = f"stopped by {status['stopped']['by']}"
    elif run:
        head = f"running {run['stage']}" + (f" for {run['item']}" if run.get("item") else "")
    elif status["blackout"]["active"]:
        head = f"in a blackout window until {status['blackout']['until']}"
    else:
        head = "idle"
    lines = [f"factory: {head}", f"last tick: {state.get('lastTick') or 'never'}"]
    probe = state.get("probe")
    if not probe:
        lines.append("login probe: not run yet")
    else:
        verdict = "ok" if probe["ok"] else f"FAILED ({probe.get('error') or 'no detail'})"
        until = (f", login valid until {probe['credentialExpiresAt']}"
                 if probe.get("credentialExpiresAt") else "")
        lines.append(f"login probe: {verdict} at {probe['at']}{until}")
    counts = ", ".join(f"{stage} {len(items)}" for stage, items in status["board"].items())
    lines.append("items: " + (counts or "none in the factory"))
    return lines


def _factory(args, path: Path) -> int:
    """The `factory` command group. Raises BacklogError for main() to report."""
    import factory
    import factory_events
    import factory_store
    action = args.action

    if action == "tick":
        result = factory.tick(path)
        if result["outcome"] == "ran":      # quiet otherwise: launchd logs every line
            print(json.dumps(result))
        return 0

    if action == "status":
        status = factory.status(path)
        print(json.dumps(status, indent=2) if args.json else "\n".join(_factory_lines(status)))
        return 0

    if action == "stop":
        result = factory.stop(path, by="cli")
        print("stopped" + (" (the current run was ended)" if result["killed"] else ""))
        return 0

    if action == "resume":
        print("resumed" if factory.resume(path, by="cli")["cleared"] else "was not stopped")
        return 0

    if action in ("enable", "disable"):
        cfg = factory_store.load_config(path)
        cfg["enabled"] = action == "enable"
        factory_store.save_config(path, cfg)
        factory_events.append(path, "config-changed", by="cli", enabled=cfg["enabled"])
        print("the factory is switched " + ("on" if cfg["enabled"] else "off"))
        return 0

    if action == "config":
        if args.set_file is None:
            print(json.dumps(factory_store.load_config(path), indent=2))
            return 0
        try:
            cfg = json.loads(Path(args.set_file).read_text(encoding="utf-8"))
        except OSError as e:
            raise core.BacklogError(f"could not read the config file: {e}")
        except json.JSONDecodeError as e:
            raise core.BacklogError(f"the config file is not valid JSON: {e}")
        factory_store.save_config(path, cfg)
        factory_events.append(path, "config-changed", by="cli")
        print("ok")
        return 0

    if action == "set-stage":
        item = factory.set_stage(path, args.id, args.stage)
        print(f"{args.id}: {item['factory']['stage']}")
        return 0

    if action == "leave":
        factory.leave(path, args.id)
        print(f"{args.id}: left the factory")
        return 0

    print(f"unknown factory action: {action}", file=sys.stderr)
    return 2
```

In `main`, directly after the line `path = Path(args.path)`, add:

```python
        if cmd == "factory":
            return _factory(args, path)
```

- [ ] **Step 4: Run the tests to see them pass**

Run: `python3 -m unittest tests/new_product_backlog_factory_cli_test.py tests/new_product_backlog_core_test.py -v`
Expected: `OK`; the new file has 9 tests.

- [ ] **Step 5: Commit**

```bash
git add tests/new_product_backlog_factory_cli_test.py
git commit -m "feat(cli): factory command group; CLI interface version 1.2" -- \
  skills/new-product-backlog/scripts/backlog.py \
  tests/new_product_backlog_factory_cli_test.py tests/new_product_backlog_core_test.py
```

---

### Task 11: The launchd job and `factory doctor`

**Files:**
- Create: `skills/new-product-backlog/scripts/factory_install.py`
- Modify: `skills/new-product-backlog/scripts/backlog.py`
- Test: `tests/new_product_backlog_factory_install_test.py` (create)

**Interfaces:**
- Consumes: `factory.probe_spec`, `factory.PROBE_PROMPT`; `factory_runner.find_binary`, `run`, `new_session_id`; `factory_store.load_config`, `load_state`, `ensure_dir`, `launchd_log_path`, `DEFAULT_CONFIG`.
- Produces:
  - `factory_install.label(backlog_path) -> str` — `com.product-backlog.factory.<project-folder>-<8 hex of the path>`.
  - `plist_path(backlog_path, home=None) -> Path` — `<home>/Library/LaunchAgents/<label>.plist`.
  - `plist(backlog_path, tick_minutes=10, script=None, python=None, claude=None) -> dict`.
  - `job(backlog_path) -> dict` — the plist for this project now (interval from its config, `claude` from `find_binary()`).
  - `install(backlog_path, run=subprocess.run, home=None) -> Path` — writes the plist, `launchctl bootout` (failure ignored) then `launchctl bootstrap gui/<uid> <plist>`. Raises `BacklogError` if the job does not load.
  - `uninstall(backlog_path, run=subprocess.run, home=None) -> bool` — `True` if a plist was removed.
  - `doctor(backlog_path, probe=False, runner=None, home=None, run=subprocess.run, binary=None, environ=None) -> list[dict]` — checks named `claude`, `api-key`, `config`, `launchd`, `login`, in that order, each `{"name", "ok", "detail"}`.
  - CLI: `factory launchd <path> install|uninstall|print` and `factory doctor <path> [--probe]` (exit 1 if any check fails).

- [ ] **Step 1: Write the failing tests**

Create `tests/new_product_backlog_factory_install_test.py`:

```python
"""The launchd job and doctor. launchctl and claude are never really called:
every test passes a fake `run`, a fake home and a fake binary."""
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import core  # noqa: E402
import factory  # noqa: E402
import factory_install as install  # noqa: E402
import factory_store as store  # noqa: E402


def fake_run(calls, fail=()):
    """Stands in for subprocess.run. `fail` names second arguments (bootout,
    bootstrap, print, --version) that should exit 1."""
    def run(argv, **kwargs):
        calls.append(list(argv))
        code = 1 if argv[1] in fail else 0
        out = "2.1.327 (Claude Code)\n" if argv[-1] == "--version" else ""
        return subprocess.CompletedProcess(argv, code, out, "boom" if code else "")
    return run


class Project(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name).resolve() / "My Project"
        self.path = self.root / "docs" / "backlog" / "product-backlog.json"
        core.init(self.path)
        self.home = Path(self._dir.name).resolve() / "home"
        self.calls = []

    def tearDown(self):
        self._dir.cleanup()


class PlistTest(Project):
    def test_label(self):
        label = install.label(self.path)
        self.assertRegex(label, r"^com\.product-backlog\.factory\.my-project-[0-9a-f]{8}$")
        self.assertEqual(label, install.label(str(self.path)))
        other = self.root.parent / "Other" / "docs" / "backlog" / "product-backlog.json"
        self.assertNotEqual(label, install.label(other))

    def test_plist(self):
        job = install.plist(self.path, tick_minutes=5, script="/x/backlog.py",
                            python="/usr/bin/python3", claude="/opt/tools/claude")
        self.assertEqual(job["Label"], install.label(self.path))
        self.assertEqual(job["ProgramArguments"], [
            "/usr/bin/python3", "/x/backlog.py", "factory", "tick", str(self.path)])
        self.assertEqual(job["StartInterval"], 300)
        self.assertTrue(job["EnvironmentVariables"]["PATH"].startswith("/opt/tools:"))
        self.assertNotIn("ANTHROPIC_API_KEY", job["EnvironmentVariables"])
        self.assertEqual(job["StandardOutPath"], str(store.launchd_log_path(self.path)))
        self.assertEqual(job["StandardErrorPath"], job["StandardOutPath"])
        self.assertIs(job["RunAtLoad"], False)
        plistlib.dumps(job)                                  # it serialises

    def test_defaults_point_at_this_checkout(self):
        job = install.plist(self.path)
        self.assertEqual(job["ProgramArguments"][0], sys.executable)
        self.assertEqual(job["ProgramArguments"][1], str(SCRIPTS.resolve() / "backlog.py"))
        self.assertEqual(job["StartInterval"], 600)


class InstallTest(Project):
    def test_install_writes_the_plist_and_loads_it(self):
        target = install.install(self.path, run=fake_run(self.calls), home=self.home)
        self.assertEqual(target, self.home / "Library" / "LaunchAgents"
                         / (install.label(self.path) + ".plist"))
        job = plistlib.loads(target.read_bytes())
        self.assertEqual(job["StartInterval"], 600)
        domain = f"gui/{os.getuid()}"
        self.assertEqual(self.calls, [
            ["launchctl", "bootout", f"{domain}/{install.label(self.path)}"],
            ["launchctl", "bootstrap", domain, str(target)]])
        self.assertTrue(store.gitignore_path(self.path).exists())

    def test_the_interval_follows_the_config(self):
        cfg = store.load_config(self.path)
        cfg["tickMinutes"] = 5
        store.save_config(self.path, cfg)
        target = install.install(self.path, run=fake_run(self.calls), home=self.home)
        self.assertEqual(plistlib.loads(target.read_bytes())["StartInterval"], 300)

    def test_a_job_that_was_not_loaded_before_is_fine(self):
        install.install(self.path, run=fake_run(self.calls, fail=("bootout",)), home=self.home)

    def test_a_job_that_will_not_load_is_an_error(self):
        with self.assertRaises(core.BacklogError) as cm:
            install.install(self.path, run=fake_run(self.calls, fail=("bootstrap",)),
                            home=self.home)
        self.assertIn("boom", str(cm.exception))

    def test_uninstall(self):
        target = install.install(self.path, run=fake_run([]), home=self.home)
        self.assertTrue(install.uninstall(self.path, run=fake_run(self.calls), home=self.home))
        self.assertFalse(target.exists())
        self.assertEqual(self.calls[0][:2], ["launchctl", "bootout"])
        self.assertFalse(install.uninstall(self.path, run=fake_run([]), home=self.home))


class DoctorTest(Project):
    def setUp(self):
        super().setUp()
        self.claude = self.root / "claude"
        self.claude.write_text("")

    def doctor(self, **kwargs):
        kwargs.setdefault("run", fake_run(self.calls))
        kwargs.setdefault("home", self.home)
        kwargs.setdefault("binary", str(self.claude))
        kwargs.setdefault("environ", {})
        return {c["name"]: c for c in install.doctor(self.path, **kwargs)}

    def installed(self):
        return install.install(self.path, run=fake_run([]), home=self.home)

    def test_a_project_with_nothing_installed(self):
        checks = self.doctor()
        self.assertEqual(list(checks), ["claude", "api-key", "config", "launchd", "login"])
        self.assertTrue(checks["claude"]["ok"])
        self.assertIn("2.1.327", checks["claude"]["detail"])
        self.assertTrue(checks["api-key"]["ok"])
        self.assertTrue(checks["config"]["ok"])
        self.assertFalse(checks["launchd"]["ok"])
        self.assertIn("no job is installed", checks["launchd"]["detail"])
        self.assertFalse(checks["login"]["ok"])
        self.assertIn("--probe", checks["login"]["detail"])

    def test_installed_and_loaded(self):
        self.installed()
        check = self.doctor()["launchd"]
        self.assertTrue(check["ok"], check)

    def test_installed_but_not_loaded(self):
        self.installed()
        check = self.doctor(run=fake_run(self.calls, fail=("print",)))["launchd"]
        self.assertFalse(check["ok"])
        self.assertIn("not loaded", check["detail"])

    def test_the_interval_is_out_of_step_with_the_config(self):
        self.installed()
        cfg = store.load_config(self.path)
        cfg["tickMinutes"] = 5
        store.save_config(self.path, cfg)
        check = self.doctor()["launchd"]
        self.assertFalse(check["ok"])
        self.assertIn("tickMinutes", check["detail"])

    def test_the_script_the_job_points_at_is_gone(self):
        target = self.installed()
        job = plistlib.loads(target.read_bytes())
        job["ProgramArguments"][1] = "/nope/backlog.py"
        target.write_bytes(plistlib.dumps(job))
        check = self.doctor()["launchd"]
        self.assertFalse(check["ok"])
        self.assertIn("no longer exists", check["detail"])

    def test_claude_missing(self):
        self.assertFalse(self.doctor(binary=str(self.root / "nope"))["claude"]["ok"])

    def test_an_api_key_in_the_shell_is_noted_not_failed(self):
        check = self.doctor(environ={"ANTHROPIC_API_KEY": "k"})["api-key"]
        self.assertTrue(check["ok"])
        self.assertIn("remove it", check["detail"])

    def test_an_invalid_config(self):
        store.ensure_dir(self.path)
        store.config_path(self.path).write_text("{not json")
        self.assertFalse(self.doctor()["config"]["ok"])

    def test_login_from_the_last_probe(self):
        state = store.load_state(self.path)
        state["probe"] = {"at": "2026-12-14T15:00:00Z", "ok": True, "error": None,
                          "credentialExpiresAt": "2027-01-08T12:00:00Z"}
        store.save_state(self.path, state)
        check = self.doctor()["login"]
        self.assertTrue(check["ok"])
        self.assertIn("2027-01-08", check["detail"])
        state["probe"] = {"at": "2026-12-15T15:00:00Z", "ok": False,
                          "error": "run failed: authentication_error",
                          "credentialExpiresAt": None}
        store.save_state(self.path, state)
        check = self.doctor()["login"]
        self.assertFalse(check["ok"])
        self.assertIn("authentication_error", check["detail"])

    def test_probe_now(self):
        specs = []

        def answering(text, error=None):
            def runner(spec, on_start=None, on_heartbeat=None):
                specs.append(spec)
                return {"exitCode": 0, "timedOut": False, "durationMs": 1, "error": error,
                        "stderr": "", "result": None if error else {"result": text}}
            return runner

        self.assertTrue(self.doctor(probe=True, runner=answering("OK"))["login"]["ok"])
        self.assertEqual(specs[0]["prompt"], factory.PROBE_PROMPT)
        self.assertEqual(specs[0]["tools"], "")
        self.assertEqual(len(specs[0]["sessionId"]), 36)
        self.assertFalse(self.doctor(probe=True, runner=answering("no"))["login"]["ok"])
        failed = self.doctor(probe=True, runner=answering(
            None, "run failed: authentication_error"))["login"]
        self.assertFalse(failed["ok"])
        self.assertIn("authentication_error", failed["detail"])


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run them to see them fail**

Run: `python3 -m unittest tests/new_product_backlog_factory_install_test.py -v`
Expected: `ModuleNotFoundError: No module named 'factory_install'`.

- [ ] **Step 3: Implement `factory_install.py`**

Create `skills/new-product-backlog/scripts/factory_install.py`:

```python
# skills/new-product-backlog/scripts/factory_install.py
"""Install the factory's launchd job for one project, and check the project
is ready for it. Pure stdlib; macOS only (launchd).

The job runs `backlog.py factory tick <backlog>` every `tickMinutes`. It
points at the backlog.py beside this file. After a plugin upgrade that path
may be gone (the plugin cache is versioned): `doctor` says so, and installing
again fixes it. Changing `tickMinutes` needs a re-install for the same reason.
"""
from __future__ import annotations

import hashlib
import os
import plistlib
import re
import subprocess
import sys
from pathlib import Path

import core
import factory
import factory_runner
import factory_store as store

LABEL_PREFIX = "com.product-backlog.factory."
_SYSTEM_PATH = ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin",
                "/usr/sbin", "/sbin")


def label(backlog_path) -> str:
    """One job per backlog file: the project folder's name, plus a short hash
    of the full path so two projects with the same name never collide."""
    path = Path(backlog_path).resolve()
    folder = path.parent
    conventional = folder.name == "backlog" and folder.parent.name == "docs"
    root = folder.parent.parent if conventional else folder
    name = re.sub(r"[^a-z0-9]+", "-", root.name.lower()).strip("-") or "project"
    digest = hashlib.sha1(str(path).encode("utf-8")).hexdigest()[:8]
    return f"{LABEL_PREFIX}{name}-{digest}"


def plist_path(backlog_path, home=None) -> Path:
    base = Path(home) if home is not None else Path.home()
    return base / "Library" / "LaunchAgents" / (label(backlog_path) + ".plist")


def plist(backlog_path, tick_minutes: int = 10, script=None, python=None, claude=None) -> dict:
    """The launchd job as a dict. The environment is PATH and HOME only: no
    API key and no project secret reaches a tick."""
    path = Path(backlog_path).resolve()
    script = script or str(Path(__file__).resolve().parent / "backlog.py")
    dirs = ([str(Path(claude).parent)] if claude else []) + list(_SYSTEM_PATH)
    log = str(store.launchd_log_path(path))
    return {
        "Label": label(path),
        "ProgramArguments": [python or sys.executable, str(script),
                             "factory", "tick", str(path)],
        "StartInterval": int(tick_minutes) * 60,
        "WorkingDirectory": str(path.parent),
        "EnvironmentVariables": {"PATH": ":".join(dict.fromkeys(dirs)),
                                 "HOME": str(Path.home())},
        "StandardOutPath": log,
        "StandardErrorPath": log,
        "ProcessType": "Background",
        "RunAtLoad": False,
    }


def job(backlog_path) -> dict:
    """The plist for this project as it would be installed now."""
    cfg = store.load_config(backlog_path)
    return plist(backlog_path, tick_minutes=cfg["tickMinutes"],
                 claude=factory_runner.find_binary())


def install(backlog_path, run=subprocess.run, home=None) -> Path:
    """Write the plist and (re)load the job. Returns the plist's path."""
    path = Path(backlog_path).resolve()
    store.ensure_dir(path)                      # the job's log goes there
    target = plist_path(path, home)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(plistlib.dumps(job(path)))
    domain = f"gui/{os.getuid()}"
    # Unload an earlier copy first; failing because none was loaded is fine.
    run(["launchctl", "bootout", f"{domain}/{label(path)}"], capture_output=True, text=True)
    loaded = run(["launchctl", "bootstrap", domain, str(target)],
                 capture_output=True, text=True)
    if loaded.returncode:
        why = (loaded.stderr or loaded.stdout or "").strip() or f"exit {loaded.returncode}"
        raise core.BacklogError(f"launchctl could not load the job: {why}")
    return target


def uninstall(backlog_path, run=subprocess.run, home=None) -> bool:
    """Unload the job and remove its plist. True if there was one."""
    path = Path(backlog_path).resolve()
    run(["launchctl", "bootout", f"gui/{os.getuid()}/{label(path)}"],
        capture_output=True, text=True)
    try:
        plist_path(path, home).unlink()
        return True
    except FileNotFoundError:
        return False


def doctor(backlog_path, probe: bool = False, runner=None, home=None,
           run=subprocess.run, binary=None, environ=None) -> list:
    """Is this project ready for the factory? Five checks, each
    {"name", "ok", "detail"}. With `probe`, the login check starts one real
    headless run now; without, it reports the last daily probe."""
    path = Path(backlog_path).resolve()
    checks: list = []

    def add(name: str, ok, detail: str) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    binary = binary or factory_runner.find_binary()
    if binary and Path(binary).exists():
        version = run([binary, "--version"], capture_output=True, text=True)
        add("claude", version.returncode == 0,
            f"{(version.stdout or version.stderr or '').strip()} at {binary}")
    else:
        add("claude", False, "the claude command was not found")

    environ = os.environ if environ is None else environ
    add("api-key", True,
        "ANTHROPIC_API_KEY is set in this shell; factory runs remove it, so they stay "
        "on the subscription" if "ANTHROPIC_API_KEY" in environ
        else "ANTHROPIC_API_KEY is not set")

    try:
        cfg = store.load_config(path)
        add("config", True, "valid; the factory is switched " + ("on" if cfg["enabled"] else "off"))
    except core.BacklogError as e:
        cfg = store.DEFAULT_CONFIG
        add("config", False, str(e))

    target = plist_path(path, home)
    if not target.exists():
        add("launchd", False,
            f"no job is installed; run: backlog.py factory launchd {path} install")
    else:
        installed = plistlib.loads(target.read_bytes())
        script = Path(installed["ProgramArguments"][1])
        if not script.exists():
            add("launchd", False,
                f"the job points at {script}, which no longer exists; install it again")
        elif installed.get("StartInterval") != cfg["tickMinutes"] * 60:
            add("launchd", False,
                "the job's interval differs from tickMinutes; install it again")
        else:
            shown = run(["launchctl", "print", f"gui/{os.getuid()}/{installed['Label']}"],
                        capture_output=True, text=True)
            add("launchd", shown.returncode == 0,
                "loaded" if shown.returncode == 0
                else "installed but not loaded; install it again")

    if probe:
        spec = factory.probe_spec(path, cfg)
        spec["sessionId"] = factory_runner.new_session_id()
        done = (runner or factory_runner.run)(spec)
        answer = str((done.get("result") or {}).get("result") or "").strip()
        ok = not done.get("error") and answer == "OK"
        add("login", ok, "a headless run answered" if ok
            else (done.get("error") or "the probe did not answer OK"))
    else:
        last = store.load_state(path).get("probe")
        if not last:
            add("login", False, "no probe has run yet; run doctor with --probe")
        else:
            detail = f"last probe at {last['at']}: " + (
                "ok" if last["ok"] else (last.get("error") or "failed"))
            if last.get("credentialExpiresAt"):
                detail += f"; login valid until {last['credentialExpiresAt']}"
            add("login", last["ok"], detail)
    return checks
```

- [ ] **Step 4: Run the tests to see them pass**

Run: `python3 -m unittest tests/new_product_backlog_factory_install_test.py -v`
Expected: 18 tests, `OK`.

- [ ] **Step 5: Wire the two commands into the CLI**

In `backlog.py`'s docstring, add after the `factory set-stage` line:

```
  factory doctor <path> [--probe]      (is this project ready? --probe starts one real run)
  factory launchd <path> install|uninstall|print
```

In `build_parser`, after the `leave` parser, add:

```python
    fp = fsub.add_parser("doctor"); fp.add_argument("path")
    fp.add_argument("--probe", action="store_true",
                    help="start one real headless run now to check the login")
    fp = fsub.add_parser("launchd"); fp.add_argument("path")
    fp.add_argument("op", choices=("install", "uninstall", "print"))
```

In `_factory`, before the final `print(f"unknown factory action: ...` line, add:

```python
    if action == "doctor":
        import factory_install
        checks = factory_install.doctor(path, probe=args.probe)
        for check in checks:
            print(f"{'ok  ' if check['ok'] else 'FAIL'} {check['name']}: {check['detail']}")
        return 0 if all(check["ok"] for check in checks) else 1

    if action == "launchd":
        import plistlib
        import factory_install
        if args.op == "print":
            sys.stdout.write(plistlib.dumps(factory_install.job(path)).decode("utf-8"))
            return 0
        if args.op == "install":
            print(f"installed and loaded: {factory_install.install(path)}")
            return 0
        print("removed" if factory_install.uninstall(path) else "no job was installed")
        return 0
```

- [ ] **Step 6: Check the two commands by hand, without loading anything**

Run:

```bash
T=$(mktemp -d) && F="$T/docs/backlog/product-backlog.json" && \
python3 skills/new-product-backlog/scripts/backlog.py init "$F" && \
python3 skills/new-product-backlog/scripts/backlog.py factory launchd "$F" print | head -12; \
python3 skills/new-product-backlog/scripts/backlog.py factory doctor "$F"; echo "exit=$?"
```

Expected: an XML plist whose `Label` starts `com.product-backlog.factory.`; then five lines, `ok   claude`, `ok   api-key`, `ok   config`, `FAIL launchd: no job is installed...`, `FAIL login: no probe has run yet...`; then `exit=1`. Do **not** run `install` or `doctor --probe` here: the first loads a real job, the second starts a real run.

- [ ] **Step 7: Run every Python test, then commit**

Run: `python3 -m unittest discover -s tests -p "*_test.py"`
Expected: `OK`.

```bash
git add skills/new-product-backlog/scripts/factory_install.py tests/new_product_backlog_factory_install_test.py
git commit -m "feat(factory): launchd job install and factory doctor" -- \
  skills/new-product-backlog/scripts/factory_install.py skills/new-product-backlog/scripts/backlog.py \
  tests/new_product_backlog_factory_install_test.py
```

---

### Task 12: Server routes for the Factory tab

**Files:**
- Modify: `skills/new-product-backlog/scripts/server.py`
- Modify: `tests/new_product_backlog_server_test.py` (append two classes)

**Interfaces:**
- Consumes: `factory.status`, `factory.stop`, `factory.resume`; `factory_store.save_config`; `factory_events.append`; the `writing()` context manager from Task 2; `self._note`.
- Produces:
  - `GET /api/factory` → `factory.status(path)` (200), or `{"error"}` (400).
  - `POST /api/factory/stop` → stops with `by="editor"`, returns the status.
  - `POST /api/factory/resume` → resumes, returns the status.
  - `PUT /api/factory/config` with body `{"config": {...}}` → validates and saves, records a `config-changed` event, calls `_note("factory settings updated")`, returns the status. 400 and nothing written if invalid.

- [ ] **Step 1: Write the failing tests**

In `tests/new_product_backlog_server_test.py`, next to the existing `import gitsync  # noqa: E402` line, add:

```python
import factory  # noqa: E402
import factory_store  # noqa: E402
```

Append above the file's `if __name__ == "__main__":` line:

```python
STATUS_KEYS = ["blackout", "board", "config", "days", "now", "recent", "state", "stopped"]
MARKET = [{"days": ["mon", "tue", "wed", "thu", "fri"], "start": "09:30", "end": "16:00",
           "tz": "America/New_York"}]


class FactoryRoutesTest(_Served):
    def config(self):
        status, body = self.req("GET", "/api/factory")
        self.assertEqual(status, 200, body)
        return body["config"]

    def test_status(self):
        status, body = self.req("GET", "/api/factory")
        self.assertEqual(status, 200, body)
        self.assertEqual(sorted(body), STATUS_KEYS)
        self.assertIs(body["config"]["enabled"], False)
        self.assertEqual(body["board"], {})

    def test_the_board_shows_items_in_the_factory(self):
        a = self.add()
        factory.set_stage(self.path, a, "groom")
        status, body = self.req("GET", "/api/factory")
        self.assertEqual([entry["id"] for entry in body["board"]["groom"]], [a])

    def test_stop_and_resume(self):
        status, body = self.req("POST", "/api/factory/stop")
        self.assertEqual(status, 200, body)
        self.assertEqual(sorted(body), STATUS_KEYS)
        self.assertEqual(body["stopped"]["by"], "editor")
        status, body = self.req("POST", "/api/factory/resume")
        self.assertEqual(status, 200, body)
        self.assertIsNone(body["stopped"])
        self.assertEqual([e["type"] for e in body["recent"]], ["resumed", "stopped"])

    def test_save_config(self):
        cfg = self.config()
        cfg["enabled"] = True
        cfg["blackout"] = MARKET
        status, body = self.req("PUT", "/api/factory/config", {"config": cfg})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["config"], cfg)
        self.assertEqual(factory_store.load_config(self.path), cfg)
        self.assertEqual(body["recent"][0]["type"], "config-changed")

    def test_an_invalid_config_is_a_400_and_writes_nothing(self):
        cfg = self.config()
        cfg["tickMinutes"] = 0
        status, body = self.req("PUT", "/api/factory/config", {"config": cfg})
        self.assertEqual(status, 400)
        self.assertIn("tickMinutes", body["error"])
        status, body = self.req("PUT", "/api/factory/config", {})
        self.assertEqual(status, 400)
        self.assertFalse(factory_store.config_path(self.path).exists())

    def test_a_corrupt_config_is_a_400_on_read(self):
        factory_store.ensure_dir(self.path)
        factory_store.config_path(self.path).write_text("{not json")
        status, body = self.req("GET", "/api/factory")
        self.assertEqual(status, 400)
        self.assertIn("not valid JSON", body["error"])


class FactoryCommitTest(_Served):
    """Saved settings are committed like any other editor write: only the
    factory's two committed files, never its state or its log."""

    def git(self, *args):
        r = subprocess.run(["git", "-C", str(self.root), *args], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def prepare(self):
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "editor@example.com")
        self.git("config", "user.name", "Editor Test")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.hooksPath", str(self.root / ".git" / "hooks"))
        (self.root / "app.py").write_text("one\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        self.committer = gitsync.Committer(self.path.parent, prioritize.owned_paths(self.path),
                                           delay=3600)

    def test_saved_settings_are_committed_with_the_gitignore(self):
        status, body = self.req("GET", "/api/factory")
        cfg = body["config"]
        cfg["enabled"] = True
        status, body = self.req("PUT", "/api/factory/config", {"config": cfg})
        self.assertEqual(status, 200, body)
        self.req("POST", "/api/factory/stop")              # writes only ignored files
        status, body = self.req("POST", "/api/git/commit")
        self.assertEqual(body["state"], "clean", body)
        self.assertEqual(self.git("log", "-1", "--format=%s").strip(),
                         "chore(backlog): factory settings updated")
        self.assertEqual(sorted(self.git("show", "--name-only", "--format=", "HEAD").split()),
                         ["docs/backlog/factory/.gitignore", "docs/backlog/factory/config.json"])
        self.assertEqual(self.git("status", "--porcelain").strip(), "")
```

- [ ] **Step 2: Run them to see them fail**

Run: `python3 -m unittest tests/new_product_backlog_server_test.py -v`
Expected: the seven new tests fail with `404 != 200` (or `KeyError`); every earlier test passes.

- [ ] **Step 3: Implement in `server.py`**

Add to the module docstring's route list, after the `/api/git/commit` line:

```
  The backlog factory (formats owned by factory*.py):
  GET    /api/factory           -> status: config, state, stopped, blackout,
                                   board, recent events, 14 days of totals
  POST   /api/factory/stop      -> set the stop switch, end the current run
  POST   /api/factory/resume    -> clear the stop switch
  PUT    /api/factory/config    -> validate and save settings (body: {config})
```

Change the imports `import core` / `import prioritize` to:

```python
import core
import factory
import factory_events
import factory_store
import prioritize
```

In `do_GET`, add a branch before `elif route == "/api/git":`:

```python
            elif route == "/api/factory":
                try:
                    self._send_json(200, factory.status(path))
                except (core.BacklogError, OSError) as e:
                    self._send_json(400, {"error": str(e)})
```

In `do_POST`, extend the `handlers` dict:

```python
            handlers = {
                "/api/items": self._post_item,
                "/api/prioritize/decide": self._post_decide,
                "/api/prioritize/learnings": self._post_learning,
                "/api/factory/stop": self._post_factory_stop,
                "/api/factory/resume": self._post_factory_resume,
            }
```

Add after `_post_learning`:

```python
        def _post_factory_stop(self, body: dict) -> dict:
            factory.stop(path, by="editor")
            return factory.status(path)

        def _post_factory_resume(self, body: dict) -> dict:
            factory.resume(path, by="editor")
            return factory.status(path)
```

Replace the first two lines of `do_PUT` and add the new method after `do_PUT`:

```python
        def do_PUT(self):
            route = urlparse(self.path).path
            if route == "/api/factory/config":
                return self._put_factory_config()
            if route != "/api/prioritize/goals":
                return self._send_json(404, {"error": "not found"})
```

```python
        def _put_factory_config(self):
            try:
                with writing():
                    body = self._read_body()
                    factory_store.save_config(path, body.get("config"))
                    factory_events.append(path, "config-changed", by="editor")
                    self._note("factory settings updated")
                    self._send_json(200, factory.status(path))
            except core.BacklogError as e:
                self._send_json(400, {"error": str(e)})
```

- [ ] **Step 4: Run the tests to see them pass**

Run: `python3 -m unittest tests/new_product_backlog_server_test.py -v`
Expected: `OK`.

- [ ] **Step 5: Commit**

```bash
git commit -m "feat(server): factory status, stop, resume and settings routes" -- \
  skills/new-product-backlog/scripts/server.py tests/new_product_backlog_server_test.py
```

---

### Task 13: The Factory tab

`editor.html` is live for the maintainer's running editors the moment it is saved. Make the edits of Steps 3 to 6 in one go, then run Step 7 at once. Those editors' servers predate `/api/factory`, so until they are restarted their Factory tab shows "Could not load the factory"; that state is designed for and is not an error to fix.

**Files:**
- Modify: `skills/new-product-backlog/templates/editor.html`
- Modify: `tests/editor_prompts.test.mjs`

**Interfaces:**
- Consumes: `GET /api/factory`, `POST /api/factory/stop`, `POST /api/factory/resume`, `PUT /api/factory/config` (Task 12); the page's `h()`, `api()`, `state`, `refreshGit()`, `closeRowMenu()`, `renderPrioritize()`, `loadPrioritize()`.
- Produces:
  - A third tab, `#tab-factory` / `#view-factory`, mirrored in the hash as `#factory`.
  - `factoryHealth(status, nowMs) -> {state, label, detail}`, a pure helper between sentinels. `state` is one of `off`, `stale`, `stopped`, `running`, `blackout`, `idle`, in that order of precedence. Stale means no tick (and no run heartbeat) for more than three tick intervals.
  - Element ids the browser check uses: `fx-health`, `fx-board`, `fx-config`, `fx-save`, `fx-toggle`, `fx-stop`, `fx-resume`.

- [ ] **Step 1: Write the failing test**

In `tests/editor_prompts.test.mjs`, add `factoryHealth` to the extractions near the top:

```js
const projectedDistribution = extract("projectedDistribution");
const factoryHealth = extract("factoryHealth");
```

and add this block directly above the final `console.log(` line:

```js
/* ---------- factoryHealth: the Factory tab's one-line verdict ---------- */
const T = Date.parse("2026-12-14T15:00:00Z");
const fx = (over) => Object.assign({
  config: { enabled: true, tickMinutes: 10 },
  state: { lastTick: "2026-12-14T14:55:00Z", run: null },
  stopped: null,
  blackout: { active: false, until: null, next: null },
}, over);
const never = { lastTick: null, run: null };

assert.equal(factoryHealth(fx({}), T).state, "idle");
assert.equal(factoryHealth(fx({ config: { enabled: false, tickMinutes: 10 } }), T).state, "off");

// Stale: no tick for more than three intervals (30 minutes here).
assert.equal(factoryHealth(fx({ state: { lastTick: "2026-12-14T14:29:00Z", run: null } }), T).state, "stale");
assert.equal(factoryHealth(fx({ state: { lastTick: "2026-12-14T14:31:00Z", run: null } }), T).state, "idle");
assert.equal(factoryHealth(fx({ state: never }), T).state, "stale");
assert.match(factoryHealth(fx({ state: never }), T).detail, /never run/);
assert.match(factoryHealth(fx({ state: { lastTick: "2026-12-14T14:00:00Z", run: null } }), T).detail, /60 minutes ago/);

// During a long run other ticks leave at the lock and never touch lastTick;
// the run's own heartbeat is what shows the launcher is alive.
const running = fx({ state: { lastTick: "2026-12-14T14:00:00Z", run: {
  stage: "build", item: "BL-012", startedAt: "2026-12-14T14:00:00Z",
  heartbeat: "2026-12-14T14:59:30Z" } } });
assert.equal(factoryHealth(running, T).state, "running");
assert.equal(factoryHealth(running, T).label, "Running build for BL-012");
assert.match(factoryHealth(running, T).detail, /60 minutes ago/);
const probing = fx({ state: { lastTick: "2026-12-14T14:59:00Z", run: {
  stage: "probe", item: null, startedAt: "2026-12-14T14:59:00Z",
  heartbeat: "2026-12-14T14:59:00Z" } } });
assert.equal(factoryHealth(probing, T).label, "Running probe");

assert.equal(factoryHealth(fx({ stopped: { by: "editor", at: null } }), T).state, "stopped");
assert.match(factoryHealth(fx({ stopped: { by: "editor", at: null } }), T).detail, /editor/);
assert.equal(factoryHealth(fx({ blackout: { active: true, until: "2026-12-14T21:00:00Z", next: null } }), T).state, "blackout");

// Precedence: off, then stale, then stopped.
assert.equal(factoryHealth(fx({ config: { enabled: false, tickMinutes: 10 }, state: never }), T).state, "off");
assert.equal(factoryHealth(fx({ stopped: { by: "x" }, state: never }), T).state, "stale");
assert.equal(factoryHealth(fx({ stopped: { by: "x" }, blackout: { active: true, until: "u", next: null } }), T).state, "stopped");
```

- [ ] **Step 2: Run it to see it fail**

Run: `node tests/editor_prompts.test.mjs`
Expected: `AssertionError ... factoryHealth sentinel block not found in editor.html`.

- [ ] **Step 3: Add the tab and its panel to the markup**

In `editor.html`, inside `<nav class="tabs" ...>`, after the `tab-prioritize` button (which ends `hidden></span></button>`), add:

```html
    <button class="tab" id="tab-factory" type="button" role="tab"
            aria-controls="view-factory" aria-selected="false">Factory</button>
```

After the `view-prioritize` section's closing `</section>`, add:

```html
  <section id="view-factory" role="tabpanel" aria-labelledby="tab-factory" hidden>
    <div id="factory-root"></div>
  </section>
```

- [ ] **Step 4: Add the styles**

In the `<style>` block, directly before the comment `/* ---------- Auto-prioritize view ---------- */`, add:

```css
/* ---------- Factory view ---------- */
.fx { display: flex; flex-direction: column; gap: 20px; }
.fx-state { display: flex; align-items: center; gap: 10px; font-size: 16px; font-weight: 800; }
.fx-state .dot {
  width: 10px; height: 10px; border-radius: 50%; flex: none;
  background: var(--c, var(--faint));
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--c, var(--faint)) 22%, transparent);
}
.fx-state.running, .fx-state.idle { --c: var(--st-shipped); }
.fx-state.blackout, .fx-state.off { --c: var(--st-pending); }
.fx-state.stopped, .fx-state.stale { --c: var(--block); }
.fx-detail { color: var(--muted); font-size: 13px; margin-top: 6px; overflow-wrap: anywhere; }
table.fx-table { width: 100%; min-width: 0; border-collapse: collapse; font-size: 13px; }
.fx-table thead th { position: static; }
.fx-table th, .fx-table td {
  text-align: left; padding: 7px 10px; vertical-align: top;
  border-top: 1px solid var(--border);
}
.fx-table thead th, .fx-table tbody tr:first-child > * { border-top: 0; }
.fx-table th { color: var(--muted); font-weight: 600; white-space: nowrap; }
.fx-list { list-style: none; margin: 0; padding: 0; font-size: 12.5px; }
.fx-list li { padding: 5px 0; overflow-wrap: anywhere; }
.fx-list li + li { border-top: 1px dashed var(--border); }
.fx-list .ts { font-family: ui-monospace, monospace; color: var(--muted); margin-right: 8px; }
.fx-config {
  display: block; width: 100%; min-height: 280px; box-sizing: border-box; resize: vertical;
  font-family: ui-monospace, monospace; font-size: 12.5px; line-height: 1.5;
  padding: 10px 12px; border-radius: 10px;
  border: 1px solid var(--border); background: var(--surface-2); color: var(--text);
}
.fx-config:focus-visible { outline: 2px solid var(--focus); outline-offset: 1px; }
```

- [ ] **Step 5: Add the pure helper**

Directly after the line `// </projectedDistribution>`, add:

```js

// <factoryHealth>
function factoryHealth(status, nowMs) {
  const cfg = status.config || {};
  const st = status.state || {};
  const run = st.run || null;
  const lastTick = Date.parse(st.lastTick || "") || 0;
  const heartbeat = run ? (Date.parse(run.heartbeat || "") || 0) : 0;
  const last = Math.max(lastTick, heartbeat);
  const stale = !last || nowMs - last > 3 * (cfg.tickMinutes || 10) * 60000;
  const minutes = function (fromMs) { return Math.max(0, Math.round((nowMs - fromMs) / 60000)); };
  if (!cfg.enabled) {
    return { state: "off", label: "Switched off", detail: stale
      ? "The launcher is not running here either. Install the launchd job before you switch on."
      : "The launcher is ticking. It will start work when you switch the factory on." };
  }
  if (stale) {
    return { state: "stale", label: "The factory is not running", detail: last
      ? "The last tick was " + minutes(last) + " minutes ago. Check the launchd job."
      : "The launcher has never run here. Install the launchd job." };
  }
  if (status.stopped) {
    return { state: "stopped", label: "Stopped",
      detail: "Stopped by " + (status.stopped.by || "a stop file") + ". Nothing runs until you resume." };
  }
  if (run) {
    return { state: "running",
      label: "Running " + run.stage + (run.item ? " for " + run.item : ""),
      detail: "Started " + minutes(Date.parse(run.startedAt || "") || nowMs) + " minutes ago." };
  }
  if (status.blackout && status.blackout.active) {
    return { state: "blackout", label: "In a blackout window",
      detail: "No run starts and nothing merges until " + status.blackout.until + "." };
  }
  return { state: "idle", label: "Idle", detail: "Nothing is ready to run." };
}
// </factoryHealth>
```

- [ ] **Step 6: Wire the view, and add the tab's code**

**6a.** In the `state` object, replace the `view:` line and add `fx` after `pz`:

```js
  view: "backlog",       // "backlog" | "prioritize" | "factory" (mirrored in location.hash)
  pz: null,              // {goals, proposal, learnings} from GET /api/prioritize
  fx: null,              // the status object from GET /api/factory
```

**6b.** Replace the whole of `viewFromHash` and `setView` with:

```js
const VIEWS = ["backlog", "prioritize", "factory"];
function viewFromHash() {
  const name = location.hash.replace(/^#/, "");
  return VIEWS.indexOf(name) > 0 ? name : "backlog";
}
function setView(name) {
  state.view = VIEWS.indexOf(name) >= 0 ? name : "backlog";
  VIEWS.forEach(function (v) {
    document.getElementById("view-" + v).hidden = v !== state.view;
    document.getElementById("tab-" + v).setAttribute("aria-selected", v === state.view ? "true" : "false");
  });
  // Mirror the tab in the hash so a reload stays put.
  const want = state.view === "backlog" ? "" : "#" + state.view;
  if (location.hash !== want) {
    try { history.replaceState(null, "", location.pathname + location.search + want); } catch (_) {}
  }
  closeRowMenu();
  if (state.view === "prioritize") { renderPrioritize(); loadPrioritize(); }
  if (state.view === "factory") { renderFactory(); loadFactory(); }
  syncFactoryTimer();
}
```

**6c.** Directly above the comment `/* ---------- Boot ---------- */`, add:

```js
/* ============================================================= *
 *  Factory view. A projection of GET /api/factory, fetched on
 *  switching to the tab, on window focus, and every 30 s while
 *  the tab is showing.
 * ============================================================= */
const fxUI = { loadError: null, error: null, notice: null, configDraft: null };
let fxTimer = null;
const FX_STAGES = ["groom", "triage", "questions", "decide", "build", "verify",
                   "review", "merge", "docs", "done", "parked"];

function fxWhen(iso) {
  if (!iso) return "never";
  const d = new Date(iso);
  return isNaN(d.getTime()) ? String(iso) : d.toLocaleString();
}
function fxPanel(title, sub, actions, body) {
  return h("div", { class: "panel" },
    h("div", { class: "panel-head" },
      h("div", null, h("h2", null, title), sub ? h("div", { class: "sub" }, sub) : null),
      actions ? h("div", { class: "panel-actions" }, actions) : null),
    h("div", { class: "panel-body" }, body));
}
function syncFactoryTimer() {
  const showing = state.view === "factory";
  if (showing && !fxTimer) fxTimer = setInterval(loadFactory, 30000);
  if (!showing && fxTimer) { clearInterval(fxTimer); fxTimer = null; }
}
async function loadFactory() {
  try {
    state.fx = await api("GET", "/api/factory");
    fxUI.loadError = null;
    fxUI.notice = null;
  } catch (e) {
    fxUI.loadError = e.message;
  }
  // Don't rebuild the settings box under the operator's cursor.
  const typing = document.activeElement && document.activeElement.id === "fx-config";
  if (state.view === "factory" && !typing) renderFactory();
}
/* One operator action: send it, keep the status it returns, say what happened. */
async function fxSend(method, url, body, notice) {
  fxUI.error = null;
  fxUI.notice = null;
  try {
    state.fx = await api(method, url, body);
    fxUI.notice = notice;
    if (method === "PUT") fxUI.configDraft = null;
    refreshGit();
  } catch (e) {
    fxUI.error = e.message;
  }
  renderFactory();
}

function renderFactory() {
  const root = document.getElementById("factory-root");
  root.textContent = "";
  if (!state.fx) {
    root.append(h("div", { class: "panel" }, h("div", { class: "empty" },
      fxUI.loadError
        ? [h("div", { class: "big" }, "Could not load the factory"),
           h("div", { class: "sub" }, fxUI.loadError +
             ". If this editor was started before the factory was added, restart it."),
           h("button", { class: "btn", type: "button", onClick: loadFactory }, "Try again")]
        : h("div", { class: "sub" }, "Loading…"))));
    return;
  }
  const fx = state.fx;
  if (fxUI.loadError) root.append(h("div", { class: "band error" }, "Could not refresh. " + fxUI.loadError));
  if (fxUI.error) root.append(h("div", { class: "band error" }, fxUI.error));
  if (fxUI.notice) root.append(h("div", { class: "band ok" }, fxUI.notice));
  root.append(h("div", { class: "fx" },
    fxHealthPanel(fx), fxNeedsYouPanel(fx), fxBoardPanel(fx),
    fxRecordPanel(fx), fxEventsPanel(fx), fxSettingsPanel(fx)));
}

function fxHealthPanel(fx) {
  const health = factoryHealth(fx, Date.now());
  const cfg = fx.config;
  const st = fx.state;
  const probe = st.probe;
  const lines = [
    h("div", { class: "fx-detail" }, health.detail),
    h("div", { class: "fx-detail" }, "Last tick: " + fxWhen(st.lastTick) + "." +
      (st.refused ? " Not starting work: " + st.refused.detail + "." : "")),
    h("div", { class: "fx-detail" }, !probe
      ? "Login check: not run yet."
      : "Login check: " + (probe.ok ? "ok" : "FAILED (" + (probe.error || "no detail") + ")") +
        " at " + fxWhen(probe.at) + "." +
        (probe.credentialExpiresAt ? " Login valid until " + fxWhen(probe.credentialExpiresAt) + "." : "")),
  ];
  if (fx.blackout.next) {
    lines.push(h("div", { class: "fx-detail" },
      "Next blackout window opens " + fxWhen(fx.blackout.next) + "."));
  }
  const stop = fx.stopped
    ? h("button", { class: "btn small primary", type: "button", id: "fx-resume",
        onClick: function () { fxSend("POST", "/api/factory/resume", {}, "Resumed."); } }, "Resume")
    : h("button", { class: "btn small danger", type: "button", id: "fx-stop",
        onClick: function () {
          fxSend("POST", "/api/factory/stop", {}, "Stopped. Nothing runs until you resume.");
        } }, "Stop");
  const toggle = h("button", { class: "btn small", type: "button", id: "fx-toggle",
    onClick: function () {
      const next = JSON.parse(JSON.stringify(cfg));
      next.enabled = !cfg.enabled;
      fxSend("PUT", "/api/factory/config", { config: next },
        next.enabled ? "The factory is switched on." : "The factory is switched off.");
    } }, cfg.enabled ? "Switch off" : "Switch on");
  const refresh = h("button", { class: "btn small ghost", type: "button", onClick: loadFactory }, "Refresh");
  return fxPanel("Factory", "What the launcher is doing in this project.", [stop, toggle, refresh], [
    h("div", { class: "fx-state " + health.state },
      h("span", { class: "dot" }), h("span", { id: "fx-health" }, health.label)),
    lines]);
}

function fxNeedsYouPanel(fx) {
  const parked = fx.board.parked || [];
  const body = parked.length
    ? h("ul", { class: "fx-list" }, parked.map(function (it) {
        return h("li", null, h("span", { class: "ts" }, it.id),
          it.name + ": " + (it.parkedReason || "parked"));
      }))
    : h("div", { class: "fx-detail" }, "Nothing is waiting on you.");
  return fxPanel("Needs you", "Items the factory could not finish on its own.", null, body);
}

function fxBoardPanel(fx) {
  const rows = FX_STAGES.filter(function (s) { return (fx.board[s] || []).length; }).map(function (s) {
    return h("tr", null,
      h("th", { scope: "row" }, s),
      h("td", null, fx.board[s].map(function (it) {
        const tries = (it.attempts && it.attempts[s]) || 0;
        return h("div", null, it.id + " " + it.name +
          (tries ? " (failed " + tries + (tries === 1 ? " time)" : " times)") : ""));
      })));
  });
  const body = rows.length
    ? h("table", { class: "fx-table", id: "fx-board" }, h("tbody", null, rows))
    : h("div", { class: "fx-detail", id: "fx-board" }, "No items are in the factory.");
  return fxPanel("Board", "Items by the stage they are waiting at.", null, body);
}

function fxRecordPanel(fx) {
  const days = Object.keys(fx.days).sort().reverse();
  const sub = "Runs in the last 14 days. Cost is the list-price equivalent of the tokens used, not a charge.";
  if (!days.length) return fxPanel("Record", sub, null, h("div", { class: "fx-detail" }, "No runs yet."));
  const rows = days.map(function (day) {
    const d = fx.days[day];
    let cost = 0;
    Object.keys(d.models).forEach(function (m) { cost += d.models[m].costUSD || 0; });
    const outcomes = Object.keys(d.outcomes).sort().map(function (o) {
      return o + " " + d.outcomes[o];
    }).join(", ");
    return h("tr", null, h("td", null, day), h("td", null, String(d.runs)),
      h("td", null, outcomes), h("td", null, "$" + cost.toFixed(2)));
  });
  return fxPanel("Record", sub, null, h("table", { class: "fx-table" },
    h("thead", null, h("tr", null, h("th", null, "Day (UTC)"), h("th", null, "Runs"),
      h("th", null, "Outcomes"), h("th", null, "Cost-equivalent"))),
    h("tbody", null, rows)));
}

function fxEventsPanel(fx) {
  const shown = ["item", "stage", "outcome", "check", "to", "by", "detail", "error", "reason", "file"];
  const body = fx.recent.length
    ? h("ul", { class: "fx-list" }, fx.recent.map(function (e) {
        const parts = [e.type];
        shown.forEach(function (k) {
          if (e[k] != null && e[k] !== "") parts.push(k + " " + e[k]);
        });
        return h("li", null, h("span", { class: "ts" }, fxWhen(e.ts)), parts.join(" · "));
      }))
    : h("div", { class: "fx-detail" }, "Nothing has happened yet.");
  return fxPanel("Recent events", "The newest 50.", null, body);
}

function fxSettingsPanel(fx) {
  const stored = JSON.stringify(fx.config, null, 2);
  const ta = h("textarea", { class: "fx-config", id: "fx-config", spellcheck: "false",
    "aria-label": "Factory settings as JSON" });
  ta.value = fxUI.configDraft != null ? fxUI.configDraft : stored;
  ta.addEventListener("input", function () {
    fxUI.configDraft = ta.value === stored ? null : ta.value;
  });
  const errBox = h("div", { class: "band error", hidden: true });
  const save = h("button", { class: "btn primary small", type: "button", id: "fx-save",
    onClick: function () {
      let cfg;
      try {
        cfg = JSON.parse(ta.value);
      } catch (e) {
        errBox.hidden = false;
        errBox.textContent = "This is not valid JSON. " + e.message;
        return;
      }
      fxUI.configDraft = ta.value;      // kept if the server refuses it
      fxSend("PUT", "/api/factory/config", { config: cfg }, "Settings saved.");
    } }, "Save settings");
  return fxPanel("Settings",
    "Blackout windows, the tick interval, log retention and the login check. " +
    "Saved to docs/backlog/factory/config.json and committed.",
    [save], [errBox, ta]);
}

```

**6d.** In `boot()`, after the line that adds the `tab-prioritize` click listener, add:

```js
  document.getElementById("tab-factory").addEventListener("click", function () { setView("factory"); });
```

and replace the existing `window.addEventListener("focus", ...)` line with:

```js
  window.addEventListener("focus", function () {
    loadPrioritize(); refreshGit();
    if (state.view === "factory") loadFactory();
  });
```

- [ ] **Step 7: Run the editor suites**

Run: `node tests/editor_filters.test.mjs && node tests/editor_prompts.test.mjs && node tests/parse_feature_cell.test.mjs`
Expected: three lines ending `all assertions passed`.

- [ ] **Step 8: Check the tab in a real browser**

The DOM has no unit harness, so drive the real page. Use a fixture project and ports of its own; never the maintainer's editors.

```bash
T=$(mktemp -d) && F="$T/docs/backlog/product-backlog.json" && CLI=skills/new-product-backlog/scripts/backlog.py && \
python3 $CLI add "$F" --name "Check the tab" --priority high && \
python3 $CLI factory set-stage "$F" BL-001 groom && \
(python3 $CLI serve "$F" --port 8799 --no-commit > "$T/serve.log" 2>&1 &) && sleep 1 && \
("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new \
   --remote-debugging-port=9333 --user-data-dir="$T/chrome" \
   "http://127.0.0.1:8799/#factory" > "$T/chrome.log" 2>&1 &) && sleep 3 && \
cat > "$T/check.mjs" <<'JS'
const list = await (await fetch("http://127.0.0.1:9333/json/list")).json();
const page = list.find((t) => t.type === "page");
const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise((resolve) => ws.addEventListener("open", resolve));
let id = 0;
function evaluate(expression) {
  return new Promise((resolve) => {
    const mine = ++id;
    const on = (m) => {
      const d = JSON.parse(m.data);
      if (d.id !== mine) return;
      ws.removeEventListener("message", on);
      resolve(d.result.result.value);
    };
    ws.addEventListener("message", on);
    ws.send(JSON.stringify({ id: mine, method: "Runtime.evaluate",
      params: { expression, returnByValue: true, awaitPromise: true } }));
  });
}
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const look = () => evaluate(`JSON.stringify({
  view: typeof state !== "undefined" ? state.view : null,
  hidden: document.getElementById("view-factory").hidden,
  selected: document.getElementById("tab-factory").getAttribute("aria-selected"),
  health: (document.getElementById("fx-health") || {}).textContent || null,
  board: (document.getElementById("fx-board") || {}).textContent || null,
  settings: !!document.getElementById("fx-config"),
  stop: !!document.getElementById("fx-stop"),
  resume: !!document.getElementById("fx-resume"),
})`);
await wait(1000);
console.log("loaded  ", await look());
await evaluate(`document.getElementById("fx-toggle").click()`);
await wait(800);
console.log("on      ", await look());
await evaluate(`document.getElementById("fx-stop").click()`);
await wait(800);
console.log("stopped ", await look());
await evaluate(`document.getElementById("tab-backlog").click()`);
await wait(300);
console.log("backlog ", await evaluate(`JSON.stringify({
  view: state.view, hash: location.hash,
  factoryHidden: document.getElementById("view-factory").hidden,
  rows: document.querySelectorAll("#tbody tr").length })`));
ws.close();
JS
node "$T/check.mjs"; \
pkill -f "remote-debugging-port=9333"; pkill -f "serve $F"
```

Expected output, four lines:

- `loaded` — `"view":"factory"`, `"hidden":false`, `"selected":"true"`, `"health":"Switched off"`, `"board"` containing `BL-001 Check the tab`, `"settings":true`, `"stop":true`, `"resume":false`.
- `on` — `"health":"The factory is not running"` (it is switched on, and no launcher has ever ticked in the fixture).
- `stopped` — `"stop":false`, `"resume":true`. The health line is unchanged, because not running takes precedence over stopped.
- `backlog` — `"view":"backlog"`, `"hash":""`, `"factoryHidden":true`, and `"rows"` at least 1.

If a line differs, fix `editor.html` and run Steps 7 and 8 again. Top-level `const state` is a lexical global, so `window.state` is always `undefined`; probe it as the script does.

- [ ] **Step 9: Commit**

```bash
git commit -m "feat(editor): Factory tab: health, parked items, board, record, events, settings" -- \
  skills/new-product-backlog/templates/editor.html tests/editor_prompts.test.mjs
```

---

### Task 14: One run at a time across the machine

One computer can run a factory for each of several projects, each with its own launchd job. launchd loads every job at login, so their ticks fire in the same second, and without this task three projects would start three headless runs together. Offsetting the start times would not help: a run lasts far longer than any offset. This task limits the thing that costs CPU and memory, a model run, to one at a time across every factory of this user on this machine, taken in turn.

**Files:**
- Create: `skills/new-product-backlog/scripts/factory_machine.py`
- Modify: `skills/new-product-backlog/scripts/factory.py` (`_tick`)
- Modify: `skills/new-product-backlog/scripts/backlog.py` (`_factory_lines`)
- Modify: `skills/new-product-backlog/templates/editor.html` (`factoryHealth`, one CSS rule)
- Modify: `tests/new_product_backlog_factory_tick_test.py`, `tests/new_product_backlog_factory_cli_test.py`, `tests/editor_prompts.test.mjs`
- Test: `tests/new_product_backlog_factory_machine_test.py` (create)

**Interfaces:**
- Consumes: `factory_store.iso`, `factory_store.write_json`; in `factory.py`, `_recover`, `_upkeep`, `_refuse`, `_next_work`, `_run`, `_project_root`, `windows.blocks`.
- Produces:
  - `factory_machine.ENV == "BACKLOG_FACTORY_MACHINE_DIR"`; `machine_dir() -> Path`, which is `$BACKLOG_FACTORY_MACHINE_DIR` or `~/.claude/product-backlog-factory`.
  - `max_runs() -> int` — `maxConcurrentRuns` from `<machine dir>/config.json`; 1 when the file is missing, unreadable or out of the range 1 to 8.
  - `turn(backlog_path, name: str, now: datetime, tick_minutes: int)` — a context manager. Yields `{"held": True, "detail": None}` and holds a run slot for the `with` block, or yields `{"held": False, "detail": str}` at once. It never waits.
  - `withdraw(backlog_path) -> None` — take a factory off the waiting list.
  - `factory.tick` gains one outcome, `{"outcome": "machine", "detail": str}`, with `state["refused"]["check"] == "machine"`.
  - `factoryHealth` gains the state `waiting`, between `blackout` and `idle`.
- Files in the machine folder: `config.json` (optional, written by hand), `queue.json`, `queue.lock`, `slot-1.lock` to `slot-N.lock`.

**The rule for turns.** A factory that asks and is not given a slot goes on a waiting list with the time it first asked. A factory is not given a slot while another has been waiting since an earlier time. An entry lapses two of its factory's tick intervals plus one minute after that factory last asked. A factory whose tick decides not to ask (off, stopped, nothing to do, blackout) is taken off the list at that tick.

- [ ] **Step 1: Write the failing tests for the module**

Create `tests/new_product_backlog_factory_machine_test.py`:

```python
"""The machine-wide run slot. Every test points the machine folder at a
temporary directory: a test must never queue behind, or block, a real factory
running on the computer it runs on."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import factory_machine as machine  # noqa: E402

NOW = datetime(2026, 12, 14, 15, 0, 0, tzinfo=timezone.utc)
# A separate process that takes the slot and sits on it until it is killed.
HOLDER = """
import sys, time
from datetime import datetime, timezone
sys.path.insert(0, sys.argv[1])
import factory_machine
with factory_machine.turn(sys.argv[2], "holder", datetime.now(timezone.utc), 10) as turn:
    print("held" if turn["held"] else "refused", flush=True)
    time.sleep(60)
"""


def later(minutes):
    return NOW + timedelta(minutes=minutes)


class Machine(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        base = Path(self._dir.name).resolve()
        self.dir = base / "machine"
        self._before = os.environ.get(machine.ENV)
        os.environ[machine.ENV] = str(self.dir)
        self.a = base / "alpha" / "product-backlog.json"
        self.b = base / "beta" / "product-backlog.json"
        self.c = base / "gamma" / "product-backlog.json"

    def tearDown(self):
        if self._before is None:
            os.environ.pop(machine.ENV, None)
        else:
            os.environ[machine.ENV] = self._before
        self._dir.cleanup()

    def ask(self, path, name, now=NOW, tick=10):
        """Ask for a turn and give it straight back. Returns what turn() said."""
        with machine.turn(path, name, now, tick) as turn:
            return dict(turn)

    def queue(self):
        return json.loads((self.dir / "queue.json").read_text())


class FolderTest(Machine):
    def test_the_folder(self):
        self.assertEqual(machine.machine_dir(), self.dir)
        del os.environ[machine.ENV]
        self.assertEqual(machine.machine_dir(),
                         Path.home() / ".claude" / "product-backlog-factory")

    def test_the_limit(self):
        self.assertEqual(machine.max_runs(), 1)                 # no file
        self.dir.mkdir(parents=True)
        for text, expected in (('{"maxConcurrentRuns": 2}', 2), ('{"maxConcurrentRuns": 8}', 8),
                               ('{"maxConcurrentRuns": 0}', 1), ('{"maxConcurrentRuns": 9}', 1),
                               ('{"maxConcurrentRuns": "2"}', 1),
                               ('{"maxConcurrentRuns": true}', 1),
                               ("{}", 1), ("[2]", 1), ("{not json", 1)):
            (self.dir / "config.json").write_text(text)
            self.assertEqual(machine.max_runs(), expected, text)


class TurnTest(Machine):
    def test_a_free_machine_grants_the_turn(self):
        with machine.turn(self.a, "alpha", NOW, 10) as turn:
            self.assertEqual(turn, {"held": True, "detail": None})
            self.assertEqual(self.queue()["running"], {"1": {
                "name": "alpha", "path": str(self.a), "since": "2026-12-14T15:00:00Z"}})
        self.assertEqual(self.queue(), {"waiting": {}, "running": {}})

    def test_a_second_factory_is_refused_while_one_runs(self):
        with machine.turn(self.a, "alpha", NOW, 10):
            self.assertEqual(self.ask(self.b, "beta"), {
                "held": False,
                "detail": "another factory is running on this machine (alpha)"})
            self.assertEqual(self.queue()["waiting"], {str(self.b): {
                "name": "beta", "since": "2026-12-14T15:00:00Z",
                "expires": "2026-12-14T15:21:00Z"}})
        self.assertTrue(self.ask(self.b, "beta", later(1))["held"])
        self.assertEqual(self.queue()["waiting"], {})

    def test_the_longest_waiting_factory_goes_first(self):
        with machine.turn(self.a, "alpha", NOW, 10):
            self.ask(self.b, "beta", later(1))
            self.ask(self.c, "gamma", later(2))
        self.assertEqual(self.ask(self.c, "gamma", later(3)), {
            "held": False, "detail": "waiting for its turn on this machine, behind beta"})
        self.assertTrue(self.ask(self.b, "beta", later(4))["held"])
        self.assertTrue(self.ask(self.c, "gamma", later(5))["held"])

    def test_the_factory_that_just_ran_gives_way_to_one_that_waited(self):
        with machine.turn(self.a, "alpha", NOW, 10):
            self.ask(self.b, "beta", later(5))
        again = self.ask(self.a, "alpha", later(10))
        self.assertFalse(again["held"])
        self.assertIn("behind beta", again["detail"])
        self.assertTrue(self.ask(self.b, "beta", later(15))["held"])
        self.assertTrue(self.ask(self.a, "alpha", later(20))["held"])

    def test_a_waiting_entry_lapses_when_its_factory_stops_asking(self):
        with machine.turn(self.a, "alpha", NOW, 10):
            self.ask(self.b, "beta")                      # kept until 15:21
        self.assertFalse(self.ask(self.a, "alpha", later(20))["held"])
        self.assertTrue(self.ask(self.a, "alpha", later(21))["held"])

    def test_the_wait_is_kept_for_two_of_the_factorys_own_ticks(self):
        with machine.turn(self.a, "alpha", NOW, 10):
            self.ask(self.b, "beta", tick=30)
            self.assertEqual(self.queue()["waiting"][str(self.b)]["expires"],
                             "2026-12-14T16:01:00Z")

    def test_withdraw(self):
        with machine.turn(self.a, "alpha", NOW, 10):
            self.ask(self.b, "beta")
        machine.withdraw(self.b)
        self.assertTrue(self.ask(self.a, "alpha", later(1))["held"])
        machine.withdraw(self.c)                          # was not waiting: nothing happens

    def test_two_slots(self):
        self.dir.mkdir(parents=True)
        (self.dir / "config.json").write_text('{"maxConcurrentRuns": 2}')
        with machine.turn(self.a, "alpha", NOW, 10) as one:
            with machine.turn(self.b, "beta", NOW, 10) as two:
                self.assertTrue(one["held"] and two["held"])
                self.assertEqual(self.ask(self.c, "gamma")["detail"],
                                 "another factory is running on this machine (alpha, beta)")
            self.assertTrue(self.ask(self.c, "gamma", later(1))["held"])

    def test_an_error_inside_the_turn_still_frees_the_slot(self):
        with self.assertRaises(RuntimeError):
            with machine.turn(self.a, "alpha", NOW, 10):
                raise RuntimeError("the run blew up")
        self.assertTrue(self.ask(self.b, "beta")["held"])
        self.assertEqual(self.queue()["running"], {})

    def test_a_damaged_queue_file_is_started_again(self):
        self.dir.mkdir(parents=True)
        (self.dir / "queue.json").write_text("{not json")
        self.assertTrue(self.ask(self.a, "alpha")["held"])
        (self.dir / "queue.json").write_text(
            '{"waiting": {"x": 5, "y": {"since": 1}}, "running": []}')
        self.assertTrue(self.ask(self.a, "alpha")["held"])
        self.assertEqual(self.queue(), {"waiting": {}, "running": {}})

    def test_the_slot_is_freed_when_its_holder_is_killed(self):
        holder = subprocess.Popen([sys.executable, "-c", HOLDER, str(SCRIPTS), str(self.a)],
                                  stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "held")
            self.assertFalse(self.ask(self.b, "beta")["held"])
            holder.kill()
            holder.wait(timeout=10)
            # Nothing tidied up after the holder; the kernel freed its lock.
            self.assertTrue(self.ask(self.b, "beta", later(1))["held"])
        finally:
            if holder.poll() is None:
                holder.kill()
                holder.wait(timeout=10)
            holder.stdout.close()


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run them to see them fail**

Run: `python3 -m unittest tests/new_product_backlog_factory_machine_test.py -v`
Expected: `ModuleNotFoundError: No module named 'factory_machine'`.

- [ ] **Step 3: Implement `factory_machine.py`**

Create `skills/new-product-backlog/scripts/factory_machine.py`:

```python
# skills/new-product-backlog/scripts/factory_machine.py
"""One run at a time across every factory on this machine. Pure stdlib.

Each project has its own launchd job and its own tick lock, so three projects
could start three headless runs at once. Before a tick starts a run it must
hold one of this machine's run slots: a flock on a file in a folder that all
of this user's factories share. The kernel frees a slot when the tick's
process ends, however it ends, so a crash cannot leave one taken.

Turns are fair. A factory that asked and got no slot goes on a waiting list,
and a factory is given no slot while another has been waiting longer. A
waiting entry lapses when its factory stops asking, so nobody waits long
behind an absent one.

  <machine dir>/config.json   {"maxConcurrentRuns": 1}; optional, written by hand
  <machine dir>/queue.json    {"waiting": {...}, "running": {...}}
  <machine dir>/queue.lock    held for milliseconds around queue.json
  <machine dir>/slot-N.lock   held for a whole run

The folder is ~/.claude/product-backlog-factory, or $BACKLOG_FACTORY_MACHINE_DIR.
Every test sets that variable, so a test never touches the real folder.

Times in queue.json are the factory's UTC strings (YYYY-MM-DDTHH:MM:SSZ),
which sort as text; they are compared as text and never parsed.
"""
from __future__ import annotations

import json
import os
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

import factory_store as store

try:
    import fcntl
except ImportError:              # no flock on this platform: every turn is granted
    fcntl = None

ENV = "BACKLOG_FACTORY_MACHINE_DIR"
MAX_RUNS_LIMIT = 8


def machine_dir() -> Path:
    override = os.environ.get(ENV)
    return Path(override) if override else Path.home() / ".claude" / "product-backlog-factory"


def max_runs() -> int:
    """How many runs may be going at once on this machine. 1 unless
    config.json says otherwise; anything unreadable or out of range is 1."""
    try:
        text = (machine_dir() / "config.json").read_text(encoding="utf-8")
        value = json.loads(text)["maxConcurrentRuns"]
    except (OSError, ValueError, KeyError, TypeError):
        return 1
    if isinstance(value, bool) or not isinstance(value, int):
        return 1
    return value if 1 <= value <= MAX_RUNS_LIMIT else 1


def _load_queue(directory: Path) -> dict:
    try:
        queue = json.loads((directory / "queue.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        queue = {}
    if not isinstance(queue, dict):
        queue = {}
    for key in ("waiting", "running"):
        if not isinstance(queue.get(key), dict):
            queue[key] = {}
    return queue


@contextmanager
def _queue(directory: Path):
    """queue.json, read and written back under a lock held for milliseconds."""
    directory.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(directory / "queue.lock"), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        queue = _load_queue(directory)
        yield queue
        store.write_json(directory / "queue.json", queue)
    finally:
        os.close(fd)


def _try_slot(directory: Path, limit: int):
    """A free slot as (number, fd), or None when every slot is taken."""
    for number in range(1, limit + 1):
        fd = os.open(str(directory / f"slot-{number}.lock"), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            continue
        return number, fd
    return None


@contextmanager
def turn(backlog_path, name: str, now: datetime, tick_minutes: int):
    """Ask for a run slot. Yields {"held": True, "detail": None} and keeps the
    slot for the `with` block, or yields {"held": False, "detail": why} at
    once. It never waits: a refused factory asks again on its next tick."""
    if fcntl is None:
        yield {"held": True, "detail": None}
        return
    directory = machine_dir()
    key = str(Path(backlog_path).resolve())
    stamp = store.iso(now)
    slot = None
    detail = None
    with _queue(directory) as queue:
        # Entries still in force. A damaged or lapsed one is dropped.
        waiting = {k: v for k, v in queue["waiting"].items()
                   if isinstance(v, dict) and isinstance(v.get("since"), str)
                   and str(v.get("expires", "")) > stamp}
        mine = waiting.pop(key, None)
        since = mine["since"] if mine else stamp
        ahead = sorted((v["since"], str(v.get("name") or k))
                       for k, v in waiting.items() if v["since"] < since)
        if ahead:
            detail = f"waiting for its turn on this machine, behind {ahead[0][1]}"
        else:
            slot = _try_slot(directory, max_runs())
            if slot is None:
                names = sorted(str(v.get("name") or "?")
                               for v in queue["running"].values() if isinstance(v, dict))
                detail = "another factory is running on this machine"
                if names:
                    detail += f" ({', '.join(names)})"
        if slot is None:
            waiting[key] = {"name": name, "since": since,
                            "expires": store.iso(now + timedelta(minutes=2 * tick_minutes + 1))}
        else:
            queue["running"][str(slot[0])] = {"name": name, "path": key, "since": stamp}
        queue["waiting"] = waiting
    if slot is None:
        yield {"held": False, "detail": detail}
        return
    try:
        yield {"held": True, "detail": None}
    finally:
        os.close(slot[1])                    # this is what frees the slot
        with _queue(directory) as queue:
            # Only our own note: by now another factory may hold this slot.
            if (queue["running"].get(str(slot[0])) or {}).get("path") == key:
                del queue["running"][str(slot[0])]


def withdraw(backlog_path) -> None:
    """Take a factory off the waiting list: it is no longer asking."""
    if fcntl is None:
        return
    key = str(Path(backlog_path).resolve())
    with _queue(machine_dir()) as queue:
        queue["waiting"].pop(key, None)
```

- [ ] **Step 4: Run the tests to see them pass**

Run: `python3 -m unittest tests/new_product_backlog_factory_machine_test.py -v`
Expected: 13 tests, `OK`.

- [ ] **Step 5: Isolate the tick tests, and write the failing tick tests**

Every tick test from now on must point the machine folder at its own temporary directory. Otherwise a test that starts a run would queue behind a real factory on this computer, and block one.

In `tests/new_product_backlog_factory_tick_test.py`, add this import after `import factory_events as events  # noqa: E402`:

```python
import factory_machine as machine  # noqa: E402
```

Replace `Project.setUp` and `Project.tearDown` with:

```python
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name).resolve()
        self.path = self.root / "docs" / "backlog" / "product-backlog.json"
        core.init(self.path)
        self.specs = []
        # Never the real machine folder: see factory_machine.py.
        self.machine_dir = self.root / "machine"
        self._machine_before = os.environ.get(machine.ENV)
        os.environ[machine.ENV] = str(self.machine_dir)

    def tearDown(self):
        if self._machine_before is None:
            os.environ.pop(machine.ENV, None)
        else:
            os.environ[machine.ENV] = self._machine_before
        self._dir.cleanup()
```

Append this class above the file's `if __name__ == "__main__":` line:

```python
class MachineTest(Project):
    """Several factories on one computer take turns at the run slot."""

    def other(self):
        """Another project's backlog on the same machine."""
        return self.root / "other" / "docs" / "backlog" / "product-backlog.json"

    def test_no_run_starts_while_another_factory_has_the_slot(self):
        self.configure(enabled=True)                      # the daily probe is due
        with machine.turn(self.other(), "other", NOW, 10) as held:
            self.assertTrue(held["held"])
            result = self.tick()
        self.assertEqual(result, {
            "outcome": "machine",
            "detail": "another factory is running on this machine (other)"})
        self.assertEqual(self.specs, [])
        self.assertEqual(self.state()["refused"]["check"], "machine")
        # The slot is free on the next tick, and this factory has waited longest.
        self.assertEqual(self.tick(now=NOW + timedelta(minutes=10))["outcome"], "ran")
        self.assertEqual(len(self.specs), 1)
        self.assertIsNone(self.state()["refused"])

    def test_a_long_wait_is_one_line_in_the_log(self):
        self.configure(enabled=True)
        with machine.turn(self.other(), "other", NOW, 10):
            self.tick()
            self.tick(now=NOW + timedelta(minutes=10))
        self.assertEqual(self.types().count("tick-refused"), 1)

    def test_the_slot_is_held_for_the_whole_run(self):
        self.configure(enabled=True)
        seen = []

        def during(spec, on_start, on_heartbeat):
            with machine.turn(self.other(), "other", NOW, 10) as turn:
                seen.append(dict(turn))

        self.assertEqual(self.tick(runner=self.runner(during=during))["outcome"], "ran")
        self.assertEqual(seen, [{
            "held": False,
            "detail": f"another factory is running on this machine ({self.root.name})"}])
        # And it is given back afterwards.
        with machine.turn(self.other(), "other", NOW + timedelta(minutes=1), 10) as turn:
            self.assertTrue(turn["held"])

    def test_a_factory_that_stops_asking_leaves_the_queue(self):
        self.configure(enabled=True)
        with machine.turn(self.other(), "other", NOW, 10):
            self.assertEqual(self.tick()["outcome"], "machine")
        self.configure(enabled=False)                     # switched off while waiting
        self.assertEqual(self.tick(now=NOW + timedelta(minutes=10))["outcome"], "disabled")
        # Had it stayed on the list, the other factory would be told to wait behind it.
        with machine.turn(self.other(), "other", NOW + timedelta(minutes=11), 10) as turn:
            self.assertTrue(turn["held"])

    def test_a_tick_that_starts_nothing_never_touches_the_machine_folder(self):
        self.assertEqual(self.tick()["outcome"], "disabled")
        self.configure(enabled=True, probe=NO_PROBE)
        self.assertEqual(self.tick()["outcome"], "idle")
        # With the probe due again, and NOW inside the window.
        self.configure(probe=store.DEFAULT_CONFIG["probe"], blackout=MARKET)
        self.assertEqual(self.tick()["outcome"], "blackout")
        self.assertFalse(self.machine_dir.exists())
```

Run: `python3 -m unittest tests/new_product_backlog_factory_tick_test.py -v`
Expected: the first four `MachineTest` tests fail (the tick does not know the slot yet, so the first reports `'ran' != 'machine'`); the fifth and all 33 earlier tests pass.

- [ ] **Step 6: Take the turn in the tick**

In `skills/new-product-backlog/scripts/factory.py`, add the import after `import factory_events as events`:

```python
import factory_machine as machine
```

In the module docstring, replace steps 5 and 6 of the list with:

```
  5. refuse if a blackout window is open, or would open during the run
  6. take this machine's run slot, or leave: another project's factory is
     running, or has waited longer (factory_machine.py)
  7. start the run, wait for it, judge its result, write what changed
```

Replace the whole of `_tick` with these two functions:

```python
def _tick(path, cfg, state, runner, clock, stages) -> dict:
    now = clock()
    was_waiting = (state.get("refused") or {}).get("check") == "machine"
    result = _admit(path, cfg, state, runner, clock, stages, now)
    if was_waiting and result["outcome"] not in ("ran", "machine"):
        # It was in the machine's queue and has stopped asking. Leave the
        # queue now, so no other factory waits behind this one.
        machine.withdraw(path)
    return result


def _admit(path, cfg, state, runner, clock, stages, now) -> dict:
    """Every check between a tick and a run, in order, then the run."""
    _recover(path, cfg, state, now)
    _upkeep(path, cfg, state, now)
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
    # Last, because it is the only check shared with other projects: a
    # factory that its own checks would refuse must not take up a place.
    with machine.turn(path, _project_root(path).name, now, cfg["tickMinutes"]) as turn:
        if not turn["held"]:
            return _refuse(path, state, now, "machine", turn["detail"])
        state["refused"] = None
        return _run(path, cfg, state, runner, clock, work, now)
```

Run: `python3 -m unittest tests/new_product_backlog_factory_tick_test.py tests/new_product_backlog_factory_ops_test.py -v`
Expected: 38 + 9 tests, `OK`.

- [ ] **Step 7: Say so in `factory status`**

In `tests/new_product_backlog_factory_cli_test.py`, add this test to `FactoryCliTest`:

```python
    def test_status_says_when_it_is_waiting_for_the_machine(self):
        self.ok("enable")
        state = self.path.parent / "factory" / "state.json"
        state.write_text(json.dumps({"refused": {
            "check": "machine", "at": "2026-12-14T15:00:00Z",
            "detail": "another factory is running on this machine (nibmate)"}}))
        self.assertEqual(
            self.ok("status").splitlines()[0],
            "factory: waiting, another factory is running on this machine (nibmate)")
```

Run: `python3 -m unittest tests/new_product_backlog_factory_cli_test.py -v`
Expected: the new test fails with `'factory: idle' != 'factory: waiting, ...'`.

In `backlog.py`, in `_factory_lines`, replace:

```python
    else:
        head = "idle"
```

with:

```python
    elif (state.get("refused") or {}).get("check") == "machine":
        head = "waiting, " + state["refused"]["detail"]
    else:
        head = "idle"
```

Run the same command again. Expected: 10 tests, `OK`.

- [ ] **Step 8: Say so in the Factory tab**

`editor.html` is live for the maintainer's editors as soon as it is saved; make both edits, then run the suites at once.

In `tests/editor_prompts.test.mjs`, add directly above the final `console.log(` line:

```js
/* ---------- factoryHealth: waiting for the machine's run slot ---------- */
const queued = fx({ state: { lastTick: "2026-12-14T14:55:00Z", run: null, refused: {
  check: "machine", at: "2026-12-14T14:55:00Z",
  detail: "another factory is running on this machine (nibmate)" } } });
assert.equal(factoryHealth(queued, T).state, "waiting");
assert.equal(factoryHealth(queued, T).label, "Waiting for its turn");
// An open blackout window outranks it; a refusal for another reason is not "waiting".
assert.equal(factoryHealth(Object.assign({}, queued,
  { blackout: { active: true, until: "u", next: null } }), T).state, "blackout");
assert.equal(factoryHealth(fx({ state: { lastTick: "2026-12-14T14:55:00Z", run: null,
  refused: { check: "blackout", at: null, detail: "x" } } }), T).state, "idle");
```

Run: `node tests/editor_prompts.test.mjs`
Expected: `AssertionError`, `'idle' !== 'waiting'`.

In `editor.html`, inside `factoryHealth`, replace its last line, `return { state: "idle", label: "Idle", detail: "Nothing is ready to run." };`, with:

```js
  if (st.refused && st.refused.check === "machine") {
    return { state: "waiting", label: "Waiting for its turn",
      detail: "Another factory on this computer is running, or has waited longer. Only one runs at a time." };
  }
  return { state: "idle", label: "Idle", detail: "Nothing is ready to run." };
```

In the Factory view's CSS, replace `.fx-state.blackout, .fx-state.off { --c: var(--st-pending); }` with:

```css
.fx-state.blackout, .fx-state.waiting, .fx-state.off { --c: var(--st-pending); }
```

The health panel already prints the tick's own reason ("Not starting work: another factory is running on this machine (nibmate)."), so the tab names the factory that has the slot without further changes.

Run: `node tests/editor_filters.test.mjs && node tests/editor_prompts.test.mjs && node tests/parse_feature_cell.test.mjs`
Expected: three lines ending `all assertions passed`.

- [ ] **Step 9: Run every Python test, then commit**

Run: `python3 -m unittest discover -s tests -p "*_test.py"`
Expected: `OK`.

```bash
git add skills/new-product-backlog/scripts/factory_machine.py tests/new_product_backlog_factory_machine_test.py
git commit -m "feat(factory): one run at a time across the machine, taken in turn" -- \
  skills/new-product-backlog/scripts/factory_machine.py skills/new-product-backlog/scripts/factory.py \
  skills/new-product-backlog/scripts/backlog.py skills/new-product-backlog/templates/editor.html \
  tests/new_product_backlog_factory_machine_test.py tests/new_product_backlog_factory_tick_test.py \
  tests/new_product_backlog_factory_cli_test.py tests/editor_prompts.test.mjs
```

---

### Task 15: Docs, version bump, full test run, push, and the hand-off to the pilot

**Files:**
- Modify: `skills/new-product-backlog/SKILL.md`
- Modify: `README.md`
- Modify: `CLAUDE.md`
- Modify: `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`

**Interfaces:**
- Consumes: everything above.
- Produces: release `0.13.0`, pushed to `main`.

- [ ] **Step 1: `SKILL.md`**

In `skills/new-product-backlog/SKILL.md`, in the bullet that says `--version` prints `new-product-backlog 1.1`, change `1.1` to `1.2`. Then add this section directly above `## Integration: calling this skill from other skills`:

```markdown
## The factory launcher

`backlog.py factory ...` (CLI 1.2) is the start of an unattended factory that works backlog items on a schedule. This release ships the launcher and its status tab; it does not yet groom or build anything.

- `factory tick <path>` is one launcher pass, and is what launchd runs every ten minutes. It takes the project's lock, refuses if the factory is switched off, stopped, or in a blackout window, waits its turn if another project's factory on the same computer is running, and otherwise starts at most one headless `claude -p` run. Today the only run is a daily login probe on the cheapest model. It prints nothing unless a run happened.
- `factory status <path> [--json]`, `factory stop`, `factory resume`, `factory enable`, `factory disable`, `factory config <path> [--set FILE]`.
- `factory set-stage <path> <id> <stage>` and `factory leave <path> <id>` put an item into the factory, move it, unpark it, or take it out.
- `factory launchd <path> install|uninstall|print` manages the launchd job. `factory doctor <path> [--probe]` checks the project is ready; `--probe` starts one real run.

An item the factory is working on carries a `factory` object (`stage`, `stageSince`, `attempts`, and when parked `parkedFrom`, `parkedReason`, `lastError`). The file's `schemaVersion` becomes 2 the first time an item gets one; a project that never uses the factory stays at 1. Do not write the object yourself: use `set-stage` and `leave`.

Several projects on one computer can each run a factory. Only one run goes at a time across all of them, in turn: a factory that had to wait goes ahead of one that has just run. `factory status` says `waiting` and names the factory that has the slot. The limit can be raised by hand in `~/.claude/product-backlog-factory/config.json` (`{"maxConcurrentRuns": 2}`).

Settings live in `docs/backlog/factory/config.json` (committed). State, the event log and run results live beside it and are git-ignored. The event log is one file per month, compressed after three months and deleted after twelve, with daily totals kept in `summary.json`.
```

- [ ] **Step 2: `README.md`**

In the "Newer commands" list, change `new-product-backlog 1.1` to `new-product-backlog 1.2`, and add this bullet after the `prioritize-context` bullet:

```markdown
- **`factory tick|status|stop|resume|enable|disable|config|set-stage|leave|doctor|launchd`** (CLI 1.2) are the launcher for the [backlog factory](#the-backlog-factory).
```

Add this section directly above `## How it differs from \`product-backlog\``:

```markdown
## The backlog factory

The plan is a factory that works the backlog on a schedule and involves you only for real decisions. It is being built in stages; the design is in [`docs/superpowers/specs/2026-12-14-agentic-factory-design.md`](docs/superpowers/specs/2026-12-14-agentic-factory-design.md).

**What 0.13.0 ships:** the launcher and the editor's **Factory** tab. It does not groom, build or merge anything yet.

- **A launcher in plain Python.** launchd runs `backlog.py factory tick <backlog>` every ten minutes. It decides in code whether anything may start; a model is only ever started for one narrow job.
- **Guards.** One run at a time per project, a stop switch (the tab, the CLI, or `touch docs/backlog/factory/stop`), and blackout windows: days and hours, in a named timezone, when nothing starts and nothing would merge. A run is not started if it could still be going when a window opens.
- **Several projects, one computer.** Each project has its own factory and launchd job, and only one of them runs a model at a time. They take turns, so a project with a long queue cannot shut the others out. The Factory tab shows "Waiting for its turn" and which factory has the slot.
- **A daily login check.** One tiny headless run on the cheapest model, to prove an unattended run can log in on your subscription. The tab shows the result and when the login expires.
- **A log that looks after itself.** One event file per month, compressed after three months, deleted after twelve; daily totals are kept.
- **Off until you switch it on.**

```bash
F=docs/backlog/product-backlog.json
python3 skills/new-product-backlog/scripts/backlog.py factory doctor "$F"            # what is missing
python3 skills/new-product-backlog/scripts/backlog.py factory launchd "$F" install   # load the job
python3 skills/new-product-backlog/scripts/backlog.py factory enable "$F"            # switch on
python3 skills/new-product-backlog/scripts/backlog.py factory status "$F"
```

Factory runs never see `ANTHROPIC_API_KEY`, so they stay on your Claude subscription. Turn extra-usage credits off in your Claude account before leaving the factory unattended: a headless run can bill to them without asking.
```

In the "Repo layout" section, add the seven new scripts to the `scripts/` listing in the same style as its neighbours: `factory.py` (the launcher), `factory_store.py` (config, state, stop switch, lock), `factory_events.py` (event log), `factory_windows.py` (blackout windows), `factory_runner.py` (one headless run), `factory_install.py` (launchd job and doctor), `factory_machine.py` (the run slot shared by every factory on the computer).

- [ ] **Step 3: `CLAUDE.md`**

In the sentence about `backlog.py`'s `__version__`, change `(\`1.1\`)` to `(\`1.2\`)`. Then add this section directly above `## \`gitsync.py\`: commit by explicit path, only ever`:

```markdown
## The factory: code sequences, a model judges

`factory*.py` is the launcher for the backlog factory (umbrella spec:
`docs/superpowers/specs/2026-12-14-agentic-factory-design.md`). Sub-project 1 shipped the
core loop; real stages arrive with sub-projects 3 to 6.

- **A model is started in exactly one place:** the `runner` handed to `factory.tick()`.
  Every decision around it is code. Never add a second place that shells out to `claude`.
- **No test starts a real run.** Tests pass a fake runner, a fake binary, a fake
  `launchctl` and a fake home. `factory enable` followed by `factory tick` starts a real
  probe: never do that in a test, and not on a fixture either.
- **A run's result is judged, never trusted.** `_judge` reads the result file and the
  handler validates it. A stage reports through `factory.STAGES[name]`: `spec`, `validate`,
  `next`. Keep the model's claim of success out of every transition.
- **Row writes go through `core.set_factory` inside `core.write_lock`.** The launcher and
  the editor are separate processes; `write_lock` (a `flock` on the backlog's directory)
  is what stops one overwriting the other. It is not re-entrant: take it once, outermost.
- **`factory.SKIP_STAGES` (`decide`, `done`, `parked`) are never run**, whatever handlers
  exist. An item waiting on the operator must not be picked up by a handler by mistake.
- **One run at a time across the machine** (`factory_machine.py`). The slot is a `flock`
  held by the tick's process for the whole run, in `~/.claude/product-backlog-factory/`.
  It is the last admission check, so a factory its own checks would refuse never takes a
  place in the queue. Do not replace it with staggered launchd start times: a run
  outlasts any offset.
- **A test that ticks sets `BACKLOG_FACTORY_MACHINE_DIR`** to a temporary directory. The
  maintainer's real factories run on this computer; a test that used the real folder
  would wait behind them, or hold them up.
- **A recorded pid is trusted only inside its run's time limit** (`_kill_run`). Do not
  widen that: a stale pid may belong to something else by then.
- **Two files are committed** (`factory/config.json`, `factory/.gitignore`) and are in
  `prioritize.owned_paths()`. Everything else under `factory/` is git-ignored by that
  `.gitignore`. A new file there must be one or the other, on purpose.
- **Refusals are logged when the reason changes**, not per tick, and a tick that ran
  nothing prints nothing. Both keep the event log and `launchd.log` small; keep it so.
- **The plist points at this checkout's `backlog.py`.** A plugin upgrade can move it;
  `factory doctor` reports that and `factory launchd <path> install` repairs it.
- **Headless facts were checked on 2026-12-14 against Claude Code 2.1.327** and are
  written at the top of `factory_runner.py`. Re-check them there when the CLI changes.
```

- [ ] **Step 4: Bump the three version fields**

In `.claude-plugin/plugin.json` change `"version": "0.12.0"` to `"version": "0.13.0"`, and append this sentence to the end of its `description` string (inside the quotes): ` Also ships the first part of an unattended backlog factory: a launchd-run launcher with a stop switch, blackout windows, a daily login probe and a self-pruning event log, shown in the editor's Factory tab.`

In `.claude-plugin/marketplace.json` change both `"version": "0.12.0"` values (`metadata.version` and `plugins[0].version`) to `"0.13.0"`.

Verify:

```bash
python3 -c '
import json
pv = json.load(open(".claude-plugin/plugin.json"))["version"]
m  = json.load(open(".claude-plugin/marketplace.json"))
assert pv == m["metadata"]["version"] == m["plugins"][0]["version"], "version fields out of sync"
print("all three in sync at", pv)'
```

Expected: `all three in sync at 0.13.0`.

- [ ] **Step 5: Run all four suites and read the result**

```bash
node tests/editor_filters.test.mjs && node tests/editor_prompts.test.mjs && \
node tests/parse_feature_cell.test.mjs && \
python3 -m unittest discover -s tests -p "*_test.py"
```

Expected: three `all assertions passed` lines, then `OK`. If anything fails, stop and fix it; do not commit around it.

- [ ] **Step 6: Commit and push**

```bash
git commit -m "docs(factory): launcher docs; release 0.13.0" -- \
  skills/new-product-backlog/SKILL.md README.md CLAUDE.md \
  .claude-plugin/plugin.json .claude-plugin/marketplace.json
git push
git status --short
```

Expected: the push succeeds. `git status --short` shows nothing from this work (`reports/` and `research_notes/` are the maintainer's untracked research and stay as they are).

- [ ] **Step 7: Tell the maintainer what needs them**

These change the maintainer's machine or account, so say them and do them only on a go-ahead:

1. **Their two running editors need a restart** to serve `/api/factory`: `com.subhadip.backlog-editor` (port 8770) and `com.subhadip.nibmate-backlog-editor` (port 8780). Until then the Factory tab in those editors shows "Could not load the factory". The restart is `launchctl kickstart -k "gui/$(id -u)/<label>"`; check with `curl http://127.0.0.1:<port>/api/factory`.
2. **Factories for the other two projects.** Day Trading Bot and the news analysis app each get their own job with the same three commands as the pilot below, run with their own backlog path. Nothing has to be configured for them to share the computer: all three use the same machine folder and take turns. Note that the trading bot's blackout window stops only its own factory; the other two can still run during market hours unless they are given the same window.
3. **The pilot on this repo.** This repo has no JSON backlog yet, so the pilot starts by creating one:

   ```bash
   F=docs/backlog/product-backlog.json
   CLI=skills/new-product-backlog/scripts/backlog.py
   python3 $CLI init "$F"
   python3 $CLI factory doctor "$F" --probe      # one real run, a few cents-equivalent on haiku
   python3 $CLI factory launchd "$F" install
   python3 $CLI factory enable "$F"
   python3 $CLI factory doctor "$F"              # all five checks should now be ok
   ```

   Each day's first tick runs the login probe. `python3 $CLI factory status "$F"` and the Factory tab show whether it passed. One probe started by the launchd job is the login test (spec decision 13, which replaced the week of probes first asked for); a later failure names the reason and is an input to sub-project 2.
4. **Extra-usage credits** should be off in their Claude account before the factory does more than probe.

---

## Self-review notes (for the plan's author; nothing to execute)

**Spec coverage for sub-project 1.** The `factory` object and schema bump: Task 1. State file: Task 4. Event log with rotation and summary: Task 5; purge and its daily trigger: Tasks 5 and 7. Config: Task 4. `factory tick` with lock, stop switch, blackout windows and watchdog: Tasks 4, 3, 7 and 8 (the watchdog's parts that exist yet: abandoned runs, repeated failures, log upkeep, old run folders). The machine-wide run slot (spec decision 12): Task 14. The launchd job: Task 11. The Factory tab: Tasks 12 and 13. File names and the launchd login test: settled at the top; the probe is Task 7 and its report is Task 11. The write rule (CLI core only, explicit-path commits, `owned_paths`, `_note`): Tasks 2, 4, 8 and 12. Testing section of the spec (runner as a parameter, isolation test, CDP check): Tasks 7, 8 and 13.

**Deliberately not here**, each named in the spec as another sub-project: the governor's reserve and share checks, the Budget panel, `--auto` skills, selection, triage, decisions, Telegram, worktrees, verify, review, merge, docs upkeep, the auditor, and the `/backlog-setup` factory step. The tab's "Needs you" panel shows parked items only until decisions and merges exist.

**Names used across tasks:** `core.set_factory`, `core.write_lock`, `core.FACTORY_STAGES`; `factory_windows.validate/active/next_start/blocks`; `factory_store.*` as listed in Task 4; `factory_events.append/recent/add_to_days/load_summary/days/upkeep`; `factory_runner.run/usage/find_binary/new_session_id`; `factory.tick/probe_spec/stop/resume/set_stage/leave/status/STAGES/SKIP_STAGES/PROBE_PROMPT`; `factory_install.label/plist_path/plist/job/install/uninstall/doctor`; `factory_machine.ENV/machine_dir/max_runs/turn/withdraw`.
