# The backlog and its editor on Windows: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** a Windows PC keeps a backlog, runs the editor and `/backlog-setup`, with no WSL and no installs.

**Architecture:** what differs is in one module, `compat.py`; the code there is uses it. GitHub's Windows machines answer the open questions first and run the suites after.

**Tech stack:** Python 3.9+ standard library, GitHub Actions. Spec: `docs/superpowers/specs/2026-12-29-windows-backlog-and-editor-design.md`.

## Global constraints

- On a Mac nothing changes: the same bytes, the same calls, the same sentences.
- `compat.py` imports no module of ours. `gitsync` still commits by explicit path only.
- Work in a detached worktree: the live jobs and editors run the main checkout.
- Version 0.31.0 in the three version fields; the CLI stays 1.13.

### Task 1: ask a real Windows machine

- [x] `tests/windows/facts.py` and `.github/workflows/windows-facts.yml`: ports, signals, locks, files, git, Python.
- [x] Read the answers and change the spec where one differs.

### Task 2: the module for what differs

- [x] `compat.py` with the time zones, `try_lock`, `folder_lock`, `replace`, `read_bytes`, `write_text`, `TEXT`, `git_bash`, `account_home`, `uid`, `utf8_streams`.
- [x] `core`, `prioritize`, `factory_store`, `gitsync`, `setup.py` and the factory's modules use it; every module loads.

### Task 3: the editor and the commands

- [x] The port taken for itself, `SIGBREAK`, the served file kinds, `/file`'s new refusals, `runsHere` and the one sentence.
- [x] `NOT_ON_WINDOWS` in `backlog.py`; the server's two routes.

### Task 4: `/backlog-setup` and the skills

- [x] Hashes that read `\r\n` as `\n`, `$HOME` without `HOME`, `gitBash`, the paragraph about `python3` in nine skills, `.gitattributes`.

### Task 5: tests on Windows

- [x] `tests/new_product_backlog_on_windows_test.py`, `tests/run_all.py`, `.github/workflows/tests.yml`, the list of files left out.
- [x] Read what the machines say and mend it until every file that is not on the list passes.

### Task 6: documents, trials, release

- [x] README, `CLAUDE.md`, both `SKILL.md`, the three version fields. Set-up tried by fresh subagents. The four suites. Push, bring the main checkout up between two ticks, restart the editors, reinstall the reader, doctor.
