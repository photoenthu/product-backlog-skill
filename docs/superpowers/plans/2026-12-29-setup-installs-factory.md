# `/backlog-setup` installs the factory: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** `/backlog-setup` offers to install and switch on the factory on a Mac, and does it on a yes.

**Architecture:** `setup.py inspect` gains a read-only key `factory` that says what is there and which action the skill takes. The skill drives the existing `factory config`, `launchd`, `doctor` and `enable` commands. Doctor's checks of the job's file move into one function that both use.

**Tech stack:** Python 3.9+ standard library, Markdown. Spec: `docs/superpowers/specs/2026-12-29-setup-installs-factory-design.md`.

## Global constraints

- `inspect` changes nothing and calls no `launchctl`; no test reaches the real launchd, `claude` or home folder.
- `setup.py` imports `factory_install` only when `sys.platform == "darwin"`.
- The skill never switches on `build`, `merge` or a stage outside the starting set, and never sets up Telegram.
- Doctor's sentences do not change. `LAUNCHER_SOURCE` stays as pinned.
- Work in a detached worktree: the live jobs and editors run the main checkout.
- Version 0.30.0 in the three version fields; the CLI stays 1.13.

### Task 1: the job as it is on disk

**Files:** `skills/new-product-backlog/scripts/factory_install.py`, `tests/new_product_backlog_factory_install_test.py`

**Produces:** `_plist_problem(target, cfg, home) -> (str | None, dict | None)` (the sentence doctor prints, and the plist read) and `job_on_disk(backlog_path, cfg, home=None) -> "missing" | "outdated" | "current"`.

- [ ] Test `job_on_disk`: missing, current after a fake install, outdated for a damaged plist, a missing launcher and another `tickMinutes`; no call to `run`. See it fail.
- [ ] Move the checks out of `_check_job` in their order; `_check_job` adds the sentence, or asks launchctl.
- [ ] The whole install test file passes with its old sentences. Commit.

### Task 2: what `inspect` says, and the decline

**Files:** `skills/backlog-setup/scripts/setup.py`, `tests/backlog_setup_test.py`

**Consumes:** `factory_install.job_on_disk`. **Produces:** `inspect`'s `factory` object (`supported`, `reason`, `configExists`, `enabled`, `error`, `stagesOff`, `hasVerifyCommands`, `job`, `declined`, `action`) and `setup.py factory <root> --decline | --undecline`.

- [ ] Tests: every row of the action table, every reason, `nothingToDo`, nothing written, `uncommitted`. See them fail.
- [ ] `factory_state(root, store, record)`, `cmd_factory(root, declined)`, `uncommitted` with `factory_store.owned_paths`.
- [ ] The file passes. Commit.

### Task 3: the skill

**Files:** `skills/backlog-setup/SKILL.md`, `tests/backlog_setup_test.py`

- [ ] Test `SkillTextTest`: every `factory <word>` in a command exists in the CLI; the starting set equals README's first pilot and passes `validate_config`; it holds no `build` or `merge`. See it fail.
- [ ] Rewrite Step 8, the short path, the keys table, the description and Step 9. Commit.

### Task 4: documents and version

**Files:** `README.md`, `CLAUDE.md`, `skills/new-product-backlog/SKILL.md`, `.claude-plugin/*.json`

- [ ] Set-up section, factory section, "What is new in 0.30.0", the `backlog-setup` section of `CLAUDE.md`, the three version fields. Commit.

### Task 5: trials and release

- [ ] Fresh subagents on throwaway projects: a temporary HOME and stand-ins for `claude` and `launchctl` on `PATH`. Five states: empty; declined; on elsewhere; login fails; complete. Fix what they find.
- [ ] An independent review of the diff. All four test suites. Push, bring the main checkout up between two ticks, restart the editors, reinstall the reader, doctor.
