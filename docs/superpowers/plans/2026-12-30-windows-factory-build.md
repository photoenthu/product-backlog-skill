# The factory that builds, on Windows: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** a Windows PC builds, verifies, reviews and merges, once its operator has allowed a build with nothing sealed off.

**Architecture:** `store.builds_here(cfg)` asks the new setting; `store.sandboxed(cfg)` is the one question about the sandbox. `factory_exec._run_held` stands in for `run` on Windows, `factory_build.settings` has a block of its own there, and `compat` gains what folders need.

**Tech stack:** Python 3.9+ standard library, Git for Windows, GitHub Actions. Spec: `docs/superpowers/specs/2026-12-30-windows-factory-build-design.md`.

## Global constraints

- On a Mac nothing changes: the build's settings equal the measured fixture, the launcher keeps its pinned hash.
- No test starts a real run, reaches GitHub or touches a real job.
- Version 0.33.0 in the three version fields; the CLI stays 1.13; no new schema version.

### Task 1: the switch

- [x] `stages.build.unsandboxed`, its validation, `builds_here`, `sandboxed`, the sentence, the settings tab's entry.

### Task 2: the build's run

- [x] The settings without a sandbox block, `rule_path`, the hook as a program with arguments, `windows.md`.
- [x] The hook reads `.exe`, any case, and `schtasks`.

### Task 3: commands

- [x] `_run_held`, `shell_problem`, `WINDOWS_ENV`; build's and verify's prepares ask for the shell.

### Task 4: folders

- [x] `compat.move`, `private`, `remove_tree`, `links`; the copy's settings; the review's put-back by name.

### Task 5: doctor, documents

- [x] The `sandbox` line, `JOBS_PATH`, README, `CLAUDE.md`, the skills' own notes.

### Task 6: tests

- [x] The seven files on Windows; the new classes in `new_product_backlog_factory_on_windows_test.py`.
- [ ] Read what the machines say and mend it until every file passes.
