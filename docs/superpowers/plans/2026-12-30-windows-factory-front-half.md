# The factory that ranks, checks and asks, on Windows: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** a Windows PC runs the factory without its build.

**Architecture:** two new modules hold what only Windows has (`win_process.py`, `win_tasks.py`); `compat.py` chooses. One question, `store.builds_here`, keeps the build off.

**Tech stack:** Python 3.9+ standard library (ctypes), `schtasks`, GitHub Actions. Spec: `docs/superpowers/specs/2026-12-30-windows-factory-front-half-design.md`.

## Global constraints

- On a Mac nothing changes: the launcher's text keeps its pinned hash, and no job is installed again.
- No test starts a real run or touches a real job; the real Task Scheduler is used only where `BACKLOG_TEST_REAL_TASKS` is set.
- Version 0.32.0 in the three version fields; the CLI stays 1.13.

### Task 1: a program held with all it starts

- [x] `win_process.Held`, `alive`, `end`; `compat.start`, `end`, `release`; the runner, `_is_the_run` and `_kill_run` use them.

### Task 2: the run's command line

- [x] `find_binary` for `claude.exe`, the prompt by standard input, `WINDOWS_KEEP`.
- [x] Asked of the real CLI on a Windows machine (`tests/windows/claude_facts.py`).

### Task 3: the job

- [x] `win_tasks`, the two Windows launchers, `install`, `uninstall`, `job_on_disk`, `reader_check`, doctor's `task` line.

### Task 4: locks, files, words

- [x] `factory_machine` and `factory_telegram` lock through `compat`; `clean_path`; `builds_here`, `builds_note`, `jobName`.

### Task 5: `/backlog-setup`, documents

- [x] `setup.py` (`builds`), the skill's Step 8, README, `CLAUDE.md`, the skill's own notes.
- [x] Trials of the skill as a PC would show it, with fresh sessions.

### Task 6: tests

- [x] The factory's test files on Windows; `new_product_backlog_factory_on_windows_test.py`.
- [x] Read what the machines say and mend it until every file that is not on the list passes.
