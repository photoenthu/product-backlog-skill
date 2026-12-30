# CLAUDE.md — product-backlog-skill

## Git workflow: solo developer, work directly on `main`

Single maintainer. **No feature branches, no PRs.** Commit straight to `main` and push.
That rule is for the maintainer's own commits and an assistant's: every one goes straight
to `main`. Only the factory's builds are different: each is on a `factory/` branch and
reaches `main` by a pull request, which the maintainer merges (or the launcher, for the
path classes on its auto list).

This deliberately overrides two defaults: the harness's "if on the default branch,
branch first," and the global CLAUDE.md's deploy-from-main discipline (which is about
*production deploys* — this repo publishes a plugin, and `main` IS the release channel).
Don't create a branch unless explicitly asked.

Commit → run tests → push. Push without asking; the user has standing authorization.

## Releasing: bump THREE version fields, always together

Any change to skill behaviour is a release. Three fields must move in lockstep:

| File | Field |
|---|---|
| `.claude-plugin/plugin.json` | `version` |
| `.claude-plugin/marketplace.json` | `metadata.version` |
| `.claude-plugin/marketplace.json` | `plugins[0].version` |

**`marketplace.json` is what installed copies read to detect an update.** Bumping only
`plugin.json` ships code that other machines will never auto-update to — they'll report
"already up to date" while running the old version. Verify before pushing:

```bash
python3 -c '
import json
pv = json.load(open(".claude-plugin/plugin.json"))["version"]
m  = json.load(open(".claude-plugin/marketplace.json"))
assert pv == m["metadata"]["version"] == m["plugins"][0]["version"], "version fields out of sync"
print("all three in sync at", pv)'
```

## Tests — run all four before every push

```bash
node tests/editor_filters.test.mjs && node tests/editor_prompts.test.mjs && \
node tests/parse_feature_cell.test.mjs && \
python3 -m unittest discover -s tests -p "*_test.py"
```

Pure stdlib both sides — no npm install, no pip install, no test runner config.

Don't write `<tests> | tail -3 && git commit`: the pipe hides a failing exit code and the
commit goes through. Run the tests, read the result, then commit.

## `editor.html` gotchas

- **`applyFilters()` must stay self-contained.** It sits between `// <applyFilters>` and
  `// </applyFilters>`; `tests/editor_filters.test.mjs` extracts that block by regex and
  `eval`s it in isolation. It cannot reference anything defined outside the sentinels
  (e.g. `todayStr()`) — inject such values via `opts` instead.
- **The DOM layer has no automated harness.** Both `.mjs` suites test extracted pure
  functions only. Verify UI wiring by driving the real page in headless Chrome over CDP
  (`--headless=new --remote-debugging-port=N`, then `/json/list` → `Runtime.evaluate`).
- **Top-level `const state` is a lexical global, not `window.state`.** In `Runtime.evaluate`,
  probe with `typeof state !== "undefined"`; `window.state` is always `undefined`.
- **`Page.navigate` to the same URL with a different `#hash` does not reload** (it is a
  same-document navigation). Use `Page.reload` when a CDP check needs a fresh page.
- **Tabs are `#view-backlog`, `#view-prioritize`, `#view-factory`, `#view-decisions` and
  `#view-settings`**, switched by `setView()` and mirrored in `location.hash` (`#prioritize`,
  `#factory`, `#decisions`, `#settings`). The other pure helpers with sentinels (`prioritizePrompt`,
  `proposalDecisions`, `projectedDistribution`, `factoryHealth` and the Factory tab's `fx*`
  helpers, the Decisions tab's `dx*` helpers, the settings tab's `fs*` helpers) follow the same self-contained rule as
  `applyFilters()` and are extracted by `editor_prompts.test.mjs`. A helper that
  needs another is handed it (`dxCards` takes `dxDeadlineText` and `dxAskLines` as
  arguments), never a copy of it. A drawing's boxes are DOM (`dxDrawingEl`, no sentinels):
  look at them in a browser.
- All DOM is built via `createElement`/`textContent` (the `h()` helper). Never `innerHTML`
  with item text. Style is ES5-flavoured: `function () {}` not arrows, 2-space indent.

## `templates/backlog-helpers/`: copy-in skills, not plugin skills

Seven skills (six execution skills, formerly the separate `photoenthu/backlog-helpers`
repo and merged here with history via `git subtree`, plus `auto-prioritize`) that users
copy into **their** project's `.claude/skills/`. Keep them there, under the `.claude/` layout:

- They resolve their bundled scripts at `<git-root>/.claude/skills/<skill>/scripts/`, so
  moving them into the plugin's `skills/` would break `apply_groom.py` / `preflight.py`.
- They find the CLI at `~/.claude/plugins/cache/product-backlog-skill/product-backlog/*/…`.
  Renaming the marketplace or plugin breaks every installed copy.
- `tests/backlog_helpers_templates_test.py` runs both scripts against the real CLI. A CLI
  flag or JSON-shape change that fails it is a breaking change for these templates.
- `tests/skill_frontmatter_test.py` checks their frontmatter too.
- The editor's Groom prompt (`groomPrompt()` in `editor.html`) invokes `/backlog-analyzer`
  by name, and `prioritizePrompt()` invokes `/auto-prioritize`. Rename one, update the other.
- `auto-prioritize` has no script of its own: it drives `prioritize-context`,
  `prioritize-propose` and `prioritize-learn`. `AutoPrioritizeContractTest` in the templates
  test pins the JSON shapes and output lines its `SKILL.md` relies on.
- Changing them is a release (bump the three version fields): users copy from the plugin cache.

## `backlog-setup`: one owner for install state

`skills/backlog-setup/` is a plugin skill (not a template) that installs, upgrades and
checks a project's backlog tooling. `scripts/setup.py` is the deterministic half; the
`SKILL.md` does the reviewing, the interview and the report.

- **`setup.py` owns `.claude/backlog-helpers.lock.json`** (the per-file hashes of each
  installed skill) and the eight-case state table in the spec
  (`docs/superpowers/specs/2026-12-12-backlog-setup-design.md`). `tests/backlog_setup_test.py`
  pins every case. Change a case there and in the test together.
- **It can install the factory (0.30.0; spec:
  `docs/superpowers/specs/2026-12-29-setup-installs-factory-design.md`).** `setup.py` only
  says what is there (`inspect`'s `factory`, whose `action` is the spec's table) and keeps a
  no in the lock file; the skill's Step 8 drives `factory config`, `launchd`, `doctor` and
  `enable`. Never give `setup.py` an install of its own, and never let the skill switch on
  `build` or `merge` or run Telegram's set-up. The starting set is README's first pilot, and
  a test ties the two.
  - `inspect` asks launchd nothing: `factory_install.job_on_disk` reads the job's file, by
    the same function as doctor's `launchd` line (`_plist_problem`). `factory_install` is
    imported on a Mac and on Windows only.
  - **The login is checked before a job is installed, and a failure leaves no job.** So a second
    run starts over, and in the case `elsewhere` (on in the settings, no job here) nothing runs
    before it was checked. Never undo with `factory disable`: `enabled` is committed and reaches
    other computers. For the same reason the question names another computer whenever a config
    exists, and says "building stays off" only when `modes` says so.
  - A plugin copy inside the project installs nothing, an outdated job included: the install
    would pin that copy (`OWN_CODE`).
- **A copy in state `review` is never written by the script.** Only Claude edits it, one
  approved change at a time, then calls `record`. That is the promise to projects whose
  copies hold their own instructions (the Day Trading Bot's do). Keep it.
- **Changing a template is how an upgrade reaches projects.** The next `inspect` there
  sees `outdated` (untouched copy, replaced) or `review` (changed copy, proposed). A new
  file under a template skill is picked up automatically.
- `setup.py` finds its repo from its own path, so it runs the same from the plugin cache,
  a clone (`~/.claude/product-backlog-skill`, written into `cli_path` as `$HOME/...`) or
  this working tree. It has no YAML parser: the profile is read by a line reader that
  knows four scalars, the top-level blocks and `TODO` values. Don't grow it into a parser.
- The walkthrough that used to be a paste-in prompt in the templates README lives only in
  `SKILL.md` Step 5 now. Don't reintroduce a second copy.
- Trial a change to the skill with fresh subagents on throwaway repos in at least three
  states (empty, half-installed with an edited copy, complete) before releasing it. Give each
  a temporary `HOME`, `BACKLOG_FACTORY_MACHINE_DIR` and stand-ins for `claude` and `launchctl`
  first on `PATH`, or a trial installs a real job on this computer.

## Windows: one module for what differs

The backlog, the editor and `/backlog-setup` run on native Windows (0.31.0; spec:
`docs/superpowers/specs/2026-12-29-windows-backlog-and-editor-design.md`, whose "Settled while
building" section overrides its earlier text), and so does the factory without its build (0.32.0; spec:
`docs/superpowers/specs/2026-12-30-windows-factory-front-half-design.md`) and, once the operator allows it, with it
(0.33.0; spec: `docs/superpowers/specs/2026-12-30-windows-factory-build-design.md`). The later specs' "Settled
while building" sections override their earlier text. No WSL, no sandbox and no installs: the user's rule.

- **`compat.py` is the one place that knows the difference** and imports no module of ours. Use its
  `replace`, `read_bytes`, `write_text`, `try_lock`, `TEXT` and `QUIET`; never `fcntl`, `pwd`,
  `os.replace`, `Path.write_text` or `text=True` in new code. `text=True` reads UTF-8 as cp1252 there.
- **`os.kill(pid, 0)` interrupts a program on Windows** (0 is Ctrl-C). Never ask that way.
- **A program is held by a job object there** (`win_process`, through `compat.start`, `end`, `release`), named
  by the run's session, so `_is_the_run` and `_kill_run` ask by name and never by a pid. A tick that dies takes its
  run with it. The launcher holds its tick likewise: Task Scheduler ends only the program it started.
- **The job is a task** (`win_tasks`). Never read `schtasks`' words: they are in the PC's language. What was
  installed is kept as a plist in `~/.claude/product-backlog-factory/jobs/`, so `job_on_disk` is one function. The
  Windows launchers are texts of their own (`WINDOWS_LAUNCHER_SOURCE`): `LAUNCHER_SOURCE` stays pinned.
- **The prompt goes in through standard input** there, and only `claude.exe` is started, never npm's `.cmd`.
- **`store.builds_here(cfg)` is the one question about building there.** `stage_mode` answers `off` for
  `NEED_BUILDS` where it says no. Ask `stage_mode`, never `cfg["stages"]["build"]["mode"]`. On Windows it is
  the operator's own word, `stages.build.unsandboxed`: never set by set-up, by the hands-free list or by a run.
  The shared file names it only while it is `true` (`_as_kept`), because an older plugin refuses a key it does not know.
- **`store.sandboxed(cfg)` is the one question about the sandbox**, never `stages.verify.sandbox` alone. Nothing holds
  a build there but the CLI's rules, the hook and the checks on the finished branch, so never write that it is held.
- **A command there runs through `factory_exec._run_held`** in Git's Bash, in one job object. Its limits and its result
  are `run`'s: change both. A new check that needs a folder held open (`dir_fd`) needs a way by name beside it.
- **A test for the real Task Scheduler** runs only where `BACKLOG_TEST_REAL_TASKS` is set (GitHub's machines).
- **Git warns about line endings before it says anything else**, so `gitsync` passes
  `-c core.safecrlf=false`. A new git call that shows git's words needs it too.
- **A test file that cannot run there says so** with `support.not_on_windows("release N: ...")` and stands in
  `LEFT_OUT` in `tests/new_product_backlog_on_windows_test.py`, which fails otherwise.
- **GitHub runs the suites on Windows after each push** (`tests.yml`; it blocks nothing). Read it before a
  release. A question about Windows goes into `tests/windows/facts.py`, one about Claude Code there into
  `tests/windows/claude_facts.py` (real CLI, a stand-in for the API, no login).
- `python3 tests/run_all.py --jobs 8` is the Python suite, each class in its own process.

## `backlog.py` CLI signature

Every subcommand takes the backlog **path as a positional argument**, first:

```bash
python3 skills/new-product-backlog/scripts/backlog.py add "$F" --name "X" --dnbb 2099-01-01
python3 skills/new-product-backlog/scripts/backlog.py add "$F" --name "Y" --depends BL-001
python3 skills/new-product-backlog/scripts/backlog.py serve "$F" [--port N] [--no-commit] [--commit-delay SECONDS]
python3 skills/new-product-backlog/scripts/backlog.py prioritize-propose "$F" --scores scores.json
```

The dependency flag is `--depends`, **not** `--deps`. `add` auto-creates the file and
`docs/backlog/` if missing, so it bootstraps a fresh project with no `init` step.

**Python is the only writer** for `product-backlog.json`. Never hand-edit it with sed,
Edit, or Write — that bypasses the schema validator and atomic write.

`backlog.py`'s `__version__` is the CLI's own interface version (`1.13`; `1.10` came after
`1.9`), separate from the plugin version. Bump it when a subcommand or flag is added;
`SKILL.md`, `README.md` and `test_version_flag` all quote it.

## Auto-prioritize: one module owns the formats

`scripts/prioritize.py` is the single implementation of the outcome-goals path, the
proposal file, the learnings file and the bucketing. The CLI (`prioritize-*`) and the
server (`/api/prioritize/*`) both call it; neither parses those files itself. Change a
shape there and nowhere else, then update `AutoPrioritizeContractTest` and the tab.

- **The AI scores, the code buckets.** Thresholds, ceilings, the low floor and blocker
  inheritance are in `build_proposal`. Its invariant, an open item is never below an open
  item that depends on it, has a test; keep it true if you touch the ordering.
- **The skill never writes a priority.** Accepted changes go through the server's
  `decide` route, which calls `core.edit_item` and one `core.save`.
- **The operator's own decisions are held in code, not by prompt.** `standing_decisions()`
  finds each open item still at the level its latest learning event put it at;
  `build_proposal(..., decisions=…)` moves such an item to `held` unless its scores entry
  carries `reconsider`. This was prose in the skill at first, and a trial agent faked
  scores to comply. Keep the AI's scores honest and the hold deterministic.
- **Trial a skill change with a fresh subagent** on a throwaway repo (`backlog.cli_path`
  in the profile pointed at this checkout) before releasing it. Both rounds of that
  found problems no unit test could.
- **`proposal.json` is git-ignored on purpose** (by the `.gitignore` written beside it). A
  pending proposal must not dirty the tree.
- Learning ids (`L-NNN`, `P-NNN`) come from counters in the file and are never reused,
  unlike `BL-NNN` after a hard-delete of the highest id.

## The factory: code sequences, a model judges

`factory*.py` is the launcher for the backlog factory (umbrella spec:
`docs/superpowers/specs/2026-12-14-agentic-factory-design.md`). Sub-project 1 shipped the
core loop and sub-project 2 the governor (spec:
`docs/superpowers/specs/2026-12-15-factory-governor-design.md`) and sub-project 3 the
front half, the first real stages (0.15.0; spec:
`docs/superpowers/specs/2026-12-17-factory-front-half-design.md`) and sub-project 4 the
decisions and Telegram (0.16.0; spec:
`docs/superpowers/specs/2026-12-17-factory-decisions-design.md`, whose "Settled while
planning" and "Settled while building" (items 23 to 36) sections override its earlier
text) and sub-project 5 the execution stages, build, verify, review and merge (0.17.0;
spec: `docs/superpowers/specs/2026-12-20-factory-execution-design.md`, whose "Settled
while planning" and "Settled while building" sections override its earlier text).
The build method, direct and full (0.18.0; spec:
`docs/superpowers/specs/2026-12-23-factory-build-method-design.md`, whose "Settled while
planning" and "Settled while building" sections override its earlier text), changed how
the build stage works. 0.18.1 made a failed check the operator's (item 133 of the
execution spec's "Settled while building") and gave npm a cache inside a build (item 50
of the build method spec's). 0.19.0 lets a build edit the project's instruction files
while `stages.build.instructions` is `edit` (spec:
`docs/superpowers/specs/2026-12-24-factory-instruction-files-design.md`, whose "Settled
while planning" and "Settled while building" sections override its earlier text).
It is the first part of sub-project 6 (instruction files a build may edit, in place of a
docs stage). 0.20.0 makes a pull request a person decides open with a short ask (spec:
`docs/superpowers/specs/2026-12-25-factory-asks-design.md`, Part 1, whose "Settled while
planning" and "Settled while building" sections override its earlier text). 0.21.0
does the same for the question before a build, the review card and the alerts (Part 2 of that
spec, with its own lists in the same two sections). 0.22.0 lets an item that makes a new
screen stop for a drawing the operator approves before it is built (spec:
`docs/superpowers/specs/2026-12-25-factory-wireframe-design.md`, Part 1, whose "Settled
while planning" and "Settled while building" sections override its earlier text). 0.23.0
lets them ask for a mock page of that drawing (Part 2 of that spec, with its own lists in the
same two sections). 0.24.0 tells the operator once a week what keeps going wrong (spec:
`docs/superpowers/specs/2026-12-26-factory-weekly-note-design.md`, whose "Settled while
planning" and "Settled while building" sections override its earlier text). It takes the place
of the umbrella spec's auditor and is the last part of sub-project 6. 0.25.0 puts what a build
or a review notices and does not fix onto the backlog (spec:
`docs/superpowers/specs/2026-12-26-factory-noticed-work-design.md`, whose "Settled while
planning" and "Settled while building" sections override its earlier text). 0.26.0 gives an item
the steps only the operator can do, and no build starts before the ones that come first (spec:
`docs/superpowers/specs/2026-12-27-factory-your-steps-design.md`, whose "Settled while planning"
and "Settled while building" sections override its earlier text). 0.27.0 gives the factory's
settings a tab of their own, a form in place of a box of JSON (spec:
`docs/superpowers/specs/2026-12-28-factory-settings-tab-design.md`, whose "Settled while
planning" and "Settled while building" sections override its earlier text). 0.28.0 lets a project
be merged by the risk its review gave a change, and lets the factory settle what it would ask
(spec: `docs/superpowers/specs/2026-12-29-factory-autonomy-design.md`, whose "Settled while
planning" and "Settled while building" sections override its earlier text). 0.29.0 lets an item be
marked manual only, and the factory never builds it (spec:
`docs/superpowers/specs/2026-12-29-manual-only-design.md`).

- **A model is started in exactly one place:** the one `Popen` of `claude` is in
  `factory_runner.run`, and it has exactly two callers: the tick (`factory._run`) and
  `factory doctor --probe` (`factory_install.doctor`). The second is an operator action
  that runs outside the tick lock, the stop switch, blackout windows and the machine's run
  slot. Every decision around the tick's run is code. Never add a third caller or a second
  place that shells out to `claude`.
- **No test starts a real run.** Tests pass a fake runner, a fake binary, a fake
  `launchctl` and a fake home. `factory enable` followed by `factory tick` starts a real
  probe: never do that in a test, and not on a fixture either. The CLI test file's
  docstring states the rule.
  Every test module that imports the factory sets `BACKLOG_FACTORY_NO_REAL_RUNS`
  (`factory_runner.NO_REAL_RUNS_ENV`) before it does, and while it is set
  `factory_runner.run` refuses to start any process unless the spec names a `binary`.
- **A run's result is judged, never trusted.** `_judge` reads the result file and the
  handler validates it. A stage reports through `factory.STAGES[name]`: `spec`, `validate`,
  `next`. Keep the model's claim of success out of every transition.
- **A handler is foreign code.** Anything `spec`, `validate` or `next` raises, and a
  `next` that names an unknown stage or the item's own stage, is an ordinary failed
  attempt (`invalid-result`), counted toward `maxAttempts`. It never stops the tick or
  blocks the queue behind it. A `BacklogError` from `next` is a sentence for the operator and
  is kept in its own words, without "next raised".
- **The stop switch wins over the result.** The tick checks it when a run starts and on
  every heartbeat, kills the run, and a run that returns while the switch is set is
  `stopped`: it never advances its item and is not counted as a failed attempt.
- **The row is settled before the run record is cleared.** A tick that dies in between
  leaves the record for the next tick's recovery, so an attempt is never lost (it can be
  counted twice, which errs toward parking). The one exception is a suspect (below): its
  row is left untouched and `state["suspect"]` is saved in the same write that clears the
  run record, so the disk always holds one or the other. The `run-finished` event is
  written before that save, for the same reason.
- **Row writes go through `core.set_factory` inside `core.write_lock`.** The launcher and
  the editor are separate processes; `write_lock` (a `flock` on the backlog's directory)
  is what stops one overwriting the other. It is not re-entrant: take it once, outermost.
- **The editor only answers requests addressed to localhost, and refuses cross-site
  writes** (`Handler._allowed` in `server.py`): the `Host` header must be `127.0.0.1`,
  `localhost` or `[::1]`, and a write carrying an `Origin` must be this server's own. It
  runs first in every `do_*`, before a body is read or a lock taken. Why: a web page the
  operator visits could otherwise POST to `127.0.0.1` and plant an item, and once stage
  handlers exist a planted item is a prompt to an unattended agent. Add no CORS headers.
- **`factory_store.stopped()` fails closed.** Only a missing `stop` file means "not
  stopped"; a directory, a permission error or a file that cannot be decoded all mean
  stopped (by `file`). `clear_stop` on something it cannot remove raises `BacklogError`
  naming the path. The same function reads the machine folder's `stop` (Telegram's
  `/stop`, "everywhere") by the same rules, so every stop check sees both files.
- **`core.write_lock` is an addition, never a new way to fail.** If the backlog's directory
  is missing or cannot be locked it runs the block unlocked (and creates nothing). The
  server reads every request body before entering `writing()`, so a stalled client cannot
  hold the cross-process lock against the CLI and the launcher.
- **`lastOutcome: "error"` is what makes a failing launcher visible.** `factory.tick`
  records it when a tick fails after loading its config and state (a config that cannot be
  loaded and a missing backlog are reported by `factory status` and by the tick's one
  `error:` line instead); `factory status` and the tab's `factoryHealth` read it, ahead of
  a run record whose heartbeat is before the last tick's start (`failed_past_a_run`: a
  tick that failed in recovery keeps the dead run's record; a live run's heartbeat is
  after its tick's start). Anything that catches a tick's exception must still record it,
  or status goes back to saying "idle" (or "running") while every tick fails.
- **A failed attempt always fits its row** (`_fitted_failure`). At the 64 KiB bound its
  `lastError` becomes `ROW_FULL_ERROR`; refused again, the item is parked with
  `ROW_FULL_PARK` and without its `verify` record; then with only `_ROW_FULL_KEPT` and its
  `triage` record (the recorded door, `ROW_FULL_TRIAGE`); last, with only `_ROW_FULL_KEPT`
  (`ROW_FULL_LEAST`). Each rung's reason says what it dropped, and an `item-parked` event
  written on a rung carries the text as `error`, as the row would have held it (`_cap`,
  500 characters), on one line.
  The attempt is counted every time and the row settled before the run record is cleared.
  `_cap`, `events.append` and `store.write_json` replace a lone surrogate with U+FFFD
  (`store.plain_text`), so a text UTF-8 cannot encode fails no save and no event. Why: the refused write left the run
  record, and every later tick failed in recovery, the queue behind the item, the merge
  step and Telegram included (re-review C-1).
- **Stop and resume do not take the write lock** (server routes and CLI). `factory.stop`
  can wait `KILL_GRACE_SECONDS` for a run to end, and neither writes the backlog. `resume`
  takes the tick lock (briefly, and only when a hold needs clearing), because the hold is in
  `state.json`, which a running tick writes back. `resume` clears the project's stop and the
  machine's stop both, and says when the second applied to every factory.
- **`factory.SKIP_STAGES` (`decide`, `done`, `parked`) are never run**, whatever handlers
  exist. An item waiting on the operator must not be picked up by a handler by mistake.
  `wireframe` is an ordinary handler stage: it makes the drawing, or a mock page of it,
  and the drawing then waits at decide.
  `merge` is not a handler stage either: the merge step (`factory_merge.tick_step`) runs on
  every tick, outside the run slot.
- **One run at a time across the machine** (`factory_machine.py`). A slot is taken while
  its `flock` is held by a tick OR the run noted on it (pid and session id, checked with
  `_is_the_run`) is still alive, so a tick that is killed does not free the slot under its
  own orphaned run. It is the last admission check, so a factory its own checks would
  refuse never takes a place in the queue. The queue lock is never waited on for long
  (`QueueBusy`), and only `BlockingIOError` means "taken". Do not replace any of this with
  staggered launchd start times: a run outlasts any offset.
- **A test that ticks sets `BACKLOG_FACTORY_MACHINE_DIR`** to a temporary directory, and so
  does any test that reads the stop switch or touches a machine-folder file (the meter, the
  Telegram secret and reader state, the machine's stop). The maintainer's real factories run
  on this computer; a test that used the real folder would wait behind them, hold them up,
  or stop them.
- **A recorded pid is never trusted by itself** (`_is_the_run`, `_kill_run`). Before a
  signal is sent, the process must be its own group's leader and carry the run's
  `--session-id` on its command line. A stale pid may belong to something else; without
  that match nothing is killed. Known limit: a descendant that started its own session
  is not found this way.
- **Three files are committed** (`factory/config.json`, `factory/.gitignore`,
  `factory/precedents.json`) and are in `prioritize.owned_paths()` (through
  `factory_store.owned_paths`). Everything else under `factory/` is git-ignored by that
  `.gitignore`. A new file there must be one or the other, on purpose. A damaged
  `summary.json` is set aside as `summary.json.<stamp>.bad` (ignored too), never deleted.
  `store.ensure_dir` rewrites `.gitignore` whenever it differs from `GITIGNORE`, so a change
  to that text reaches every project's committed copy on its next tick and rides in the next
  commit the launcher or the editor makes (0.15.0 added `groomed.json`, 0.24.0
  `note.json`, 0.28.0 `go-on.json`). Say so in the release notes when you change it. The execution
  stages write nothing new under `factory/` but the run folders' files: their work folders
  are outside the repository (`BACKLOG_FACTORY_WORK_DIR`, by default
  `~/.product-backlog-factory/work/`).
- **The event log repairs itself and says so.** `append` keeps a torn last line apart
  from the new one; `upkeep` reports `log-compressed`, `log-deleted`, `log-unreadable`,
  `log-failed` and `log-summary-reset`, and a step that raises becomes an `upkeep-failed`
  event instead of ending the tick. Readers go line by line in bytes: one bad line never
  hides the rest.
- **Refusals are logged when the reason changes**, not per tick, and a tick that ran
  nothing prints nothing. Both keep the event log and `launchd.log` small; keep it so.
- **The plist points at the launcher, not at `backlog.py`.** The job runs
  `~/.claude/product-backlog-factory/tick-v<LAUNCHER_VERSION>.py` (`tick-v1.py`), which
  picks the copy of `backlog.py`: the one it was installed from if that is outside the
  plugin cache, else the highest version in the cache. A job installed by 0.13.0 points at
  `backlog.py` itself; `factory doctor` says to install it again. The plist runs at
  `ProcessType: Standard` (`TICK_PROCESS_TYPE`, since 0.17.0): a model's run and its
  commands inherit the job's priority, and `Background` throttles them. Doctor's `launchd`
  line fails a job installed with any other value and says to install it again. The plist
  is not the launcher: changing it needs no new `LAUNCHER_VERSION`, and `LAUNCHER_SOURCE`
  stays as pinned.
- **Every run is lean** (`factory_runner.py`). `build_argv` always passes
  `--setting-sources project` and `--strict-mcp-config` with an empty MCP config, and
  `scrubbed_env` sets `ENABLE_CLAUDEAI_MCP_SERVERS=false`. A stage that needs a plugin names
  its folder in `pluginDirs`; one that needs an MCP server sets both `mcpConfig` (loads it)
  and `mcpServers` (allows it). Never remove these flags to "make a skill available": a lean
  probe is about 3.7k tokens in an empty folder, a full set-up about 77k. The project's own
  `CLAUDE.md` and project skills still load: measured on 2026-12-17, the probe used 18k tokens
  in this repo and 36k in nibmate.
- **The runner's guards fail closed.** A run whose result arrived without an `init` line
  carrying a string `apiKeySource` and a list `mcp_servers` is `unverified` (an operator
  hold): if the CLI renames a field, the billing and connector checks would otherwise pass
  by default. A full build's run that prints a task line in a shape nobody measured is
  `unverified` too, and is ended at that line (see "The build method"). The size limit,
  the time limit and the heartbeat are checked on every pass of
  the wait loop, before the reader catches up, and every read is bounded
  (`FEED_BUDGET_BYTES`), so a fast writer cannot outrun them.
- **`load_state(strict=True)` is the tick's own load, and only the tick's.** An unreadable
  `state.json` fails the tick (overwriting it would lose a run record); a file that is not
  JSON is set aside as `state.json.<stamp>.bad` with a `state-reset` event. Readers
  (`status`, `resume`, `doctor`) keep the lenient load, which never raises.
- **Headless facts were checked on 2026-12-14 and 2026-12-15 against Claude Code 2.1.327** and
  are written at the top of `factory_runner.py`, the stream's lines included. Re-check them
  there when the CLI changes.

### The governor (`factory_governor.py`)

- **The runner kills a run on three findings:** API-key billing (`apiKeySource` not `none`),
  extra usage (`isUsingOverage`), and an MCP server it was not given. Those become the
  `api-billing`, `overage` and `connectors` holds; with `unverified` and `model` they end only by
  `factory resume`, which also clears a kind nothing knows (a hand edit nothing else would end)
  and a probe hold raised on a model (`held_model`), whose model may never answer its probe.
  `model` is a model that does not exist (`model_not_found` on the assistant line, or HTTP 404
  with `not_found_error`): it names the model (`hold_summary` says
  to choose another model in the settings, then resume), and it is never an attempt. No probe ends it,
  because the probe cannot fix a config. `unverified` has a second cause besides the `init`
  line: a full build whose stream shows a task line nobody measured, which the runner also
  ends at once, or whose finished run's totals count a sub-agent no line showed (its detail
  names the Claude Code version and the remedy).
- **A failure that is not the item's fault is a hold, never an attempt.** `governor.classify`
  is the one place that decides. An unrecognised failure stays the item's. A run that
  succeeded (no `error`, a result that is not `is_error`) is held only by a violation, never
  by a status or a rejected window; a window its reading shows rejected is the reserve's
  business. Only a missing or non-executable binary is `start` for an item run
  (`startError: "binary"`); a missing working directory is the item's. The measured
  signals of 2026-12-17 are recognised by name: `authentication_failed` (or "Not logged in"
  beside `terminal_reason: "api_error"`) is `login`, and a run that ended with `api_retry`
  lines and no result object is `service`, read before the probe's "no result means login",
  so an outage does not flip between the two. The three measured streams are the fixtures.
- **An unexplained failure waits for the probe** (`state["suspect"]`). An item run that
  failed with no result, no time-out, no size limit and no `startError: "cwd"` (so a start
  failure of kind `other` too) could be the item or the account; counting it would park good
  items during an outage, and holding on it would let a broken item stop the factory. So the
  run is `awaiting-probe` and the next tick probes first, on the suspect's model: a failing
  probe's hold explains it (`attempt-dropped`), whatever model it ran on; a passing probe
  counts it only if it ran on the suspect's own model (`_judge_suspect(..., model)`),
  whatever the suspect's age. A pass on another model (a hold's probe on the configured
  model, after a failing `doctor --probe`) leaves it waiting for its own probe. With the
  probe off it counts at once, and a suspect older than `SUSPECT_MAX_HOURS` (24) is counted
  by a tick that did not run the probe and was not switched off, stopped, in a blackout
  window (`SUSPECT_WAITS`) or under an operator hold (`_operator_held`); checked in `_tick`.
  `awaiting-probe` is an outcome; `unverified` is a hold.
- **An item whose runs keep failing cannot hold the factory for ever while its model
  answers** (`HELD_LIMIT` = 3, `state["heldItems"]`). The third time the same item's runs
  raise the same probe-ended hold, with a probe on the same model passing in between, the
  run is a failed attempt instead. Only a run that started with no hold in force is counted
  (`previous is None` in `absorb`): with the probe off, the item run that stands in for the
  probe tests the hold and is never counted, or an outage would park every item; a stand-in
  on another model that clears the hold also clears the hold item's count (a model nobody
  tested must not feed it). Operator holds are not counted. A job's runs (the daily
  prioritisation) are bounded the same way, counted under `job:<name>` (`JOB_KEY`,
  `_held_key`): without that, a job that keeps raising a hold would run ahead of every item
  for ever. Its third time is one failed attempt of the job for the day; the hold's exit
  (`hold_summary`) is switching the job off or changing its model, not `factory leave`.
- **A hold on one model waits for that model.** A hold whose model does not answer its own
  probe (a refused model, an outage on it, its limit) stops the whole factory until that
  model answers or the operator acts. `factory resume` ends any hold on a model and drops
  its item's count, but alone it only retries: the same item raises the same hold again. So
  status, the tab and `doctor` say one sentence (`hold_summary`, which is `asks.alert`)
  that names the item and the model, says that `factory resume` tries again now, and only
  then gives the way past an item that alone keeps causing it: `factory leave <id>` first, or
  another model for it. That order is on purpose: the cause may be the whole account.
  Nothing is charged to an item for it. Do not charge an item on the strength of a probe on
  another model: two review rounds showed how that charges an outage or a repaired login to
  a good item. The remedy is scoping the hold to its model,
  moved to sub-project 6 (front-half decision 10: every stage defaults to `opus`, so
  scoping would change nothing yet).
- **A probe proves only the model it ran on.** A hold records the item run that raised it
  and its model (`hold["item"]`, `["stage"]`, `["model"]`; `_hold_origin`). A hold that has
  a model keeps all three whatever kind it changes to and whichever model the failing probe
  ran on; None when the configured probe raised it. `_probe_model` runs the hold's probe,
  and a suspect's, on that model through `probe_spec(..., model)`: same prompt, one turn, no
  tools, the probe's budget and timeout. A suspect is counted only by a pass there. A
  passing probe on another model (the doctor's) does not end such a hold. The daily,
  meter-refresh and doctor probes use `cfg["probe"]["model"]`.
- **Account facts live in the machine folder** (`meter.json`: windows, per-family readings,
  rate samples) and are written only through `machine.update_meter`, under the queue lock.
  `read_meter` cleans what it reads and drops what is malformed. Project facts stay beside
  the backlog. **The ledger is computed from the event log every time, never stored.**
- **A bookkeeping failure in the governor never changes a run's outcome.** The meter write,
  the events and the budget figures catch `OSError` (and `QueueBusy`) at the call site and
  record an event or print to stderr; `factory.status` returns `budget: null` rather than fail.
- **The probe is also the meter reading, and passes on any result object** (`probe_verdict`),
  whatever the reply says. While a probe hold is set the probe follows the hold's schedule
  (10, 20, 40 ... minutes, at most 6 hours), not the daily one. With the probe switched off, an
  item run stands in for it once it would have been due (`_passes_hold`). A `limit` hold waits
  for the window's reset (60 minutes if unknown). `doctor --probe` runs with the launchd job's
  `PATH` and `HOME` (`job_env`), is in the ledger, and is absorbed the same way, so a failed one
  sets the hold its failure names (usually `login`). It loads the state strictly, as the tick
  does, and a ledger line it cannot write does not stop it recording the meter and the state.
- **The reserve check adds spend since the reading** (through the rate, when known), uses a stale
  reading as it stands, and passes when there is no reading. Freshness is the tick's business
  (`_probe_due`), not the check's. The share does nothing without a rate and starts in `report`.
- **The launcher holds its own copy of `choose_copy` on purpose** (`CHOOSE_COPY_SOURCE` in
  `factory_install.py`, shared by `LAUNCHER_SOURCE` and `READER_LAUNCHER_SOURCE`): a launcher
  cannot import the plugin it is finding. A test runs every copy on the same cases and keeps
  them in step. Bump `LAUNCHER_VERSION` whenever the tick's launcher text changes; that
  renames the file, and `doctor` reports a job pointing at an older one. `LAUNCHER_SOURCE`
  is pinned by its sha256 in the install test (`LAUNCHER_SHA256`), so a change to it, or to
  the shared block, fails that test: move the pin only together with a new
  `LAUNCHER_VERSION`.

### The front half (prioritise, select, groom, triage)

- **Where things live.** The registries (`STAGES`, `JOBS`), `stage_spec`, the prioritise job
  and the groom stage are in `factory_stages.py`; triage in `factory_triage.py`; the door
  check in `factory_doors.py`; job bookkeeping in `factory_jobs.py`; selection, closing,
  the groom memory and the operator's review in `factory_intake.py`. None of them imports
  `factory.py` at load (it imports them); `factory_intake` takes `_entered` and `_staged`
  from it inside the functions that need them. Keep it that way, or the import cycles. The
  decisions' modules are listed under "Decisions and Telegram" and keep the same rule.
- **Front-half runs are read-only and structured.** `stage_spec` sets `tools` to
  `Read,Grep,Glob` and `noSkills`, and raises if a caller tries to change either. The
  result is `structured_output` through `jsonSchema`; backlog text reaches the run only
  inside `input.json`. The run reads text anyone with write access to the backlog wrote: a
  run that cannot write cannot be turned against the project. Never widen the tools to make
  a stage "work".
- **A prompt lives beside its validator, and a test ties them.** `factory_prompts/*.md`
  ship with the plugin; the copy-in skills are not loaded by a factory run. Each prompt
  names every field of its schema (a test per stage). The triage prompt holds the spec's
  four score rows and the execution skills' three complexity rows and raise-one-level
  sentence exactly; the triage tests read the front-half spec and the three execution
  skills' `SKILL.md`. Change a schema field, a score row or a complexity row, and change
  the prompt and its test with it. The screen prompt's verdict table equals the decisions
  spec's table row for row (the `ask` row word for word); the questions tests read the spec.
- **The AI scores, code routes.** `factory_triage.ROUTE_TABLE` is the spec's route table as
  data, one entry per row, first match wins. Placement (`place_after_groom`,
  `place_after_triage`) is the same code for a new record and a reused one. Prioritise
  reuses `prioritize.validate_scores`, `build_proposal` with `standing_decisions`, then
  `one_level` and `prioritize.decide`. Never let a model's answer pick a stage or a route.
- **A stage change merges.** `_entered` keeps the `factory` object, clears `STAGE_KEYS`,
  resets the target stage's attempt count and merges the handler's record keys (`None`
  removes one). `set_stage` (and the review's send-back, both through `_staged`) keeps the
  records and clears `STAGE_KEYS` and `concern`. Never replace the whole object: it holds
  the groom and triage records later stages need.
- **`HANDLER_KEYS` is `core.FACTORY_RECORD_KEYS`.** A handler's `next` may set only those
  keys and edit only `HANDLER_EDITS`; anything else is a failed attempt. A new record key
  goes into `core.FACTORY_RECORD_KEYS` and the JSON schema together; carrying one moves the
  file to schema version 3 (`FRONT_HALF_SCHEMA_VERSION`), a decision record
  (`core.DECISION_RECORD_KEYS`) or the `screen` stage to 4 (`DECISIONS_SCHEMA_VERSION`), and
  an execution record (`core.EXECUTION_RECORD_KEYS`: `build`, `verify`, `reviewed`, `pr`,
  `rework`) to 5 (`EXECUTION_SCHEMA_VERSION`), a key of the build method, the review's
  `unfinished` or `rework.conflicts` to 6 (`METHOD_SCHEMA_VERSION`), a pull-request
  record whose `why` holds `checks-failed` to 7 (`CHECKS_FAILED_SCHEMA_VERSION`), and a
  build record's `instructions` or a reviewed record's `notPlain` to 8
  (`INSTRUCTIONS_SCHEMA_VERSION`; neither is a record key of its own, so neither is in
  `FACTORY_RECORD_KEYS` or `METHOD_BUILD_KEYS`), a reviewed record's `ask` to 9
  (`ASK_SCHEMA_VERSION`; not a record key of its own either), and a `detail`, `says` or
  `notice` on an entry, a decision or an assumption, or a groom record's `ask`, to 10
  (`PLAIN_SCHEMA_VERSION`; none is a record key of its own), and a drawing
  (`core.DRAWING_RECORD_KEYS`, a tuple of its own), the stage `wireframe`, `triage.screens`
  or a reviewed record's `screens`, `offDrawing` or `undrawn` to 11
  (`WIREFRAME_SCHEMA_VERSION`), a drawing's `mock` to 12 (`MOCK_SCHEMA_VERSION`; not a
  record key of its own), and `noticed` (`core.NOTICED_RECORD_KEYS`, a tuple of its own) or an
  item's `origin` (no key of the factory object at all) to 13 (`NOTICED_SCHEMA_VERSION`), and an
  item's `yourSteps` (likewise no key of the factory object) to 14 (`STEPS_SCHEMA_VERSION`), and a
  reviewed record's `risk` or `carried`, a triage record's `chosen`, a pull-request `why` with
  `risk`, an answer by `factory` or `retried` to 15 (`AUTONOMY_SCHEMA_VERSION`), and an item's
  `manualOnly` (no key of the factory object) to 16 (`MANUAL_SCHEMA_VERSION`), so an
  older plugin reports an unsupported version, not a damaged file. `validate` cuts
  `SCHEMA_VERSIONS` at each version's own index, never from the end: a new version adds
  its own check and leaves the older ones as they are.
- **Jobs park nothing.** A job belongs to no item. Its failures count per UTC day in
  `state["daily"]`; at `maxAttempts` it gives up until tomorrow (`job-gave-up`) and the
  day's selection goes ahead. A job with a `gaveUp` is told then, and may wait longer by its own
  record (the weekly note does). A job has no suspect: an unexplained failure counts at once.
  `finish` may set only `JOB_STATE_KEYS` and must be safe to apply twice (a tick can die
  after it saved and before the state did). A job may be `apart` and may have a `shortcut`
  (see "The weekly note").
- **`input` is asked only after admission.** A refused tick never asks it and leaves no run
  folder. An `input` that raises, or returns something JSON cannot carry, is one failed
  attempt of the item or the job, and the tick ends there; only a failure to write
  `input.json` fails the tick (`lastOutcome: "error"`).
- **`finish` (a job) and `next` (a handler) run inside `core.write_lock`.** No lock, no
  git, nothing slow: the editor waits on that lock. Git belongs in `validate`, `input` and
  the shortcut. `intake.review` takes no lock itself; the CLI and the server each take it
  exactly once around it.
- **A shortcut starts no run**, so `_next_item` asks it before the hold, blackout and budget
  checks, and never while the factory is switched off or stopped. At most once per item per
  tick. The groom shortcut is how a groom is reused.
- **The re-groom guard decides before any run** (`_regroom` and `regroom_reason` in
  `factory_stages.py`). An item is groomed when it never was, when it was sent back (a
  `concern` on the row, or `stageSince` later than `selectedAt`: triage or the operator put
  it back), or when its groom is at least `regroomAfterDays` old and a signal is present.
  The groom record's `basis` is what the run saw (from `input.json`'s `groomBasis`), never
  the backlog after the run, so an edit made during the run still counts later. A stored
  `head` that is gone means "the history changed". The memory of an item that left is
  `factory/groomed.json`: git-ignored, keyed by id and `createdAt`, not in `owned_paths()`,
  pruned by the daily upkeep. `intake.stale` only marks a waiting item; nothing regrooms it
  by itself.
- **A waiting proposal is never replaced, and an action names its review.** The prioritise
  job is not due while a proposal with changes waits ("a proposal is waiting"), in both
  modes, and `finish` saves and applies nothing if one appeared during the run: the tab
  sends ids and `decide` reads the targets from the file. Mode `on` never applies a change
  that reverses an operator's decision, whatever `reconsider` says. Every review action the
  server takes names `since` (the board entry's `stageSince`) and gets 409 when it changed;
  accept and send-back refuse a shipped or discarded item.
- **Nothing a model wrote and no accept can take a door away.** The door check scans the row
  as it is and the item as groomed (a rewrite can add a match, never remove one), the brief's
  likely files but not the brief's words. A door recorded on the `triage` record stays in
  force for every later placement, the operator's Accept included; an explicit hands-off
  route on such an item is refused, and a proposed one is lowered to `operator-merges`.
- **Code never runs model text.** The brief's `check` is words for a person and the next
  model. Git is called with argument lists, `--end-of-options` and a time limit; a model's
  path is checked for existence inside the repository, never opened.
- **Model names are bare aliases** (`store.MODEL_ALIASES`; the config refuses a versioned id),
  so a run follows the newest release. The complexity scale is the execution skills' own:
  triage records `complexity` and decides nothing with it. Do not grow a second model table
  in the factory.
- **Mode `off` means no handler for the tick** (`factory_stages.switched_on`). `screen` has
  no mode of its own: `store.stage_mode` gives it the mode of `questions`, and `verify` and
  `review` take `build`'s (`store.FOLLOWS`; the config refuses a `mode` key on them).
  `stages.wireframe` has two modes, `off` and `on` (`store.DRAWING_MODES`), and
  `store.drawings_on` is the one reader of it: `stage_mode` answers `on` for a config with no
  such block. `stages.note` is the same (`store.NOTE_MODES`, `store.note_on`);
  `factory_stages.ON_ONLY` names the reader of each.
  Select in mode `off` does nothing and leaves the day unselected, so switching it on takes
  effect on the next tick. A test that ticks with a mode switched on and no `stages=` or
  `jobs=` (or no patch of `factory_stages.STAGES` / `JOBS`) asks the real handlers: keep
  the stage off, or patch the registry on purpose.
- **A launcher commit that git refuses is recorded, never raised.** `factory._commit` returns
  the committer's status and, given the tick's state, sets `state["commitFailed"]` and writes
  one `commit-failed` event when the reason changes; a clean commit clears it. Status, doctor
  and the tab read it. Pass the state at every new call site, or a failing hook goes unseen.
- **`input_hash` leaves out the factory's own writes.** It hashes each item's description
  through `without_brief` and not its `priority`, so a groom's brief and the job's own applied
  priorities do not make the job due again the next day. Mode `on` stores no hash when a
  change was cut short of its target, so the next day runs again. Goals and learnings stay in.
- **Accept never writes a rewrite over the operator's text.** `_accept` refuses a pending
  name or description change when the item's hash differs from the groom record's
  `basis.item`; additive edits still go through. `intake.stale` marks a changed item at once;
  `_regroom` keeps the age gate for every signal. Different on purpose: one guards a write,
  the other decides whether to spend a run.
- **A split or merge is carried out by one Accept, never without it, in every groom mode**
  (`intake.ONE_CLICK`, `_split`, `_merge`). Why: a new backlog row is the operator's call, so
  no mode makes it unattended (one exception, for an item the factory proposed itself: see
  "Noticed work"). A split's parts are ordinary items added through
  `core.add_item` (no `factory` object; they enter by selection); the original and a merged
  item leave the factory as a retire does, in the same one save. A split is refused when the
  item's hash differs from the groom record's `basis.item`: the parts were written from the
  text the groom read. No record key and no schema version: the facts are in the notes lines
  and the `review-settled` event (`split`, `mergedInto`, `door`; `reason`, the card's, on a
  send-back; `oneClick` on a send-back or remove of such a card, and `shares` skips one without
  it: it predates one-click). Notes are outside both hashes, so a merge target's notes line does not mark it stale; a dependent
  whose dependencies were re-pointed does show "the item changed", on purpose. So does a
  target that depended on the merged item: it loses that dependency, and its own split or
  rewrite Accept is refused until it is groomed again; a target that gains re-pointed
  dependents shows "an adjacent item changed" after the age gate.
- **A split or merge never takes a door away** (`one_click_plan`, `door_sentence`). Both the
  door recorded on the item's triage record and the door the door check finds on it today (when
  its name differs) go into each part's notes line, or the target's, one sentence each, naming
  a word of the door as the config has it today (the matched word first, then every word, each
  checked with the real matcher, the word alone and the sentence). A door that cannot be
  carried (no longer in the config, or given neither a word nor a path) refuses the Accept
  before anything is written, even when the other door is carried; the refusal offers
  `factory clear-door` only when today's check finds no door (it refuses otherwise). The card,
  the event and the result name one door, the recorded one first; `factory.status` sends it
  with `oneClickDoorCarried` and the refusal as `oneClickDoorNote`, from the accept's own plan,
  and the tab withholds Accept on it (the card's own note is `asks.CARD_NOTES`'; the refusal
  is the command line's). A merge also writes the door onto a target's triage
  record that holds none (`_door_onto`, `matched` saying where it came from), because the
  merge gate reads the records, not the notes: a target at merge gets the `door` reason at the
  next view. Why: the notes are the one text the door check reads on a row with no `factory`
  object; a recorded door can be stale (renamed in the config). A merge can so give its target
  a door, and `_close_doors` may then make its open reversible decisions one-way at the next
  deadline: intended. Stated limit: a door found only by path is named with its path, and found
  again only from the row's own likely files and finished diff.
- **Every Accept that takes an item out says what stays on GitHub** (retire, split, merge, as
  Remove): `left_on_github`, the `pr-left` event after the save, and `left` in the result (a
  second CLI line, `settled.left` in the tab). The first line stays as it was.
- **A `done` item that is open again goes back to `groom`** (`close_finished`, with
  `REOPENED_CONCERN` as its concern and its records kept). That is how the operator undoes an
  unattended `done`.
- **A retry carries `previousProblem`**: the item's `lastError` (groom, triage) or the job's
  error for the day (added by the engine in `_prepared_input`, since a job's `input` gets no
  state). The prompts treat it as data.

### Decisions and Telegram (questions, screen, decide)

- **Where things live.** The `questions` and `screen` handlers (schemas, inputs, validators,
  `next`) are in `factory_questions.py`, which registers both in `STAGES` when
  `factory_stages` imports it (both are built with `stage_spec`, so the read-only rule
  holds unchanged); the rules and the operator's actions in
  `factory_decisions.py` (building decisions, the cap, the door rule, settling, leaving
  `decide`, the brief's sections, the shares, the tick's `tick_step`); the committed
  precedents file in `factory_precedents.py`; the Telegram secret, client, reader lock and
  state, button data and the reader loop in `factory_telegram.py`; set-up, the live test and
  `telegram status` in `factory_telegram_setup.py`; what should have been said, the texts,
  quiet hours, the digest and the tick's send step in `factory_notify.py`; the reader's
  launchd job in `factory_install.py`. `factory_decisions` imports none of `factory`,
  `factory_questions`, `factory_intake` and `factory_wireframe` at load, and
  `factory_telegram` no factory module beyond `factory_store` and `factory_machine` (a test
  checks it). Keep the cycles out.
- **The screen writes no decision text.** Code builds every decision and assumption from the
  first run's entry (`decisions.build`). The screen's verdict picks which entries reach the
  operator; its `reason` goes into the `questions-screened` event and nowhere else, and for
  `answered` it names an option and a source, never an answer. After the screen the row
  keeps counts, not the entries. Why: a fresh context that cannot rewrite the question
  cannot smuggle anything into it.
- **Code applies the cap, the door rule and every citation.** More than `core.ASK_MAX` (5)
  asks is too vague (back to `groom` with `tooVague` 1, then a `too-many-questions` review
  card that Accept refuses). A recorded door, a door word in a decision's own texts, or
  either run's `irreversible` makes a decision one-way; an entry flagged irreversible is
  never assumed but becomes an open one-way decision outside the cap. Code never makes a
  decision reversible that a run or the door check called irreversible. Every file, commit,
  item and precedent cited is checked by the validators; a precedent settles only in mode
  `on`, in force, with `fits`, on a reversible decision.
- **Nothing settles a one-way door but the operator, in the tab or the CLI, or the factory in a
  project whose operator set `decisions.settledBy` to `factory`** (`settled_here`, see "Merging by
  risk and settling"). No default at a
  deadline (`_default_due`), no precedent, no Telegram button (`decision_buttons` sends none,
  and `decisions.answer` refuses `via: "telegram"` on one), in any mode. Keep every new
  settling path behind the same check.
- **`factory_decisions` takes no lock; each caller takes `core.write_lock` once.** The CLI,
  the server's routes and the reader's `_answer` each wrap one call. The one exception is
  `tick_step`, the tick's own step, which takes it itself for its one save, as
  `intake.close_finished` does. The lock is not re-entrant: never call these functions from
  inside another one that took it.
- **A stale card never replaces an answer.** The tab's answer passes `expect_open=True`
  (`decisions.answer` raises `intake.AlreadyAnswered`, a `Changed`, so 409) unless it came
  from the Change box (`change: true`); a dispute names the assumption's question, and a
  changed list refuses it. The CLI replaces by default: it is the operator's latest word.
  Every tab action names `since` (the item's `stageSince`).
- **Precedents are committed, never git-ignored, and their ids are never reused.**
  `docs/backlog/factory/precedents.json` is in `owned_paths()` and outside `GITIGNORE`. Ids
  (`D-NNN`) come from the file's counter, and `precedents.reserve` writes the raised counter
  before the backlog is saved, so an id is never handed out twice; a failed write burns it.
  The file is written only through `factory_precedents`, inside the write lock. Changing an
  answer retires the precedent the old answer wrote.
- **The brief's "Decisions" and "Assumptions" sections live inside the factory block**,
  before its closing marker (`decisions.brief_edit`). So `without_brief`, and every hash
  built on it (the groom's `basis.item`, `input_hash`, `intake.stale`), does not move when
  an answer is written. Never write them outside the markers.
- **A re-groom clears the decision records and the brief's sections.** `groom_next` clears
  `questions`, `decisions`, `assumptions`, `confirmedAt` and the drawing (and the concern),
  and strips the "Decisions" and "Assumptions" sections from the description
  (`without_sections`);
  `place_after_screen` strips them where it clears the records. `tooVague` stays, so a
  second too-vague screen reaches the operator. Only answers kept as precedents come back
  (not `--no-precedent`, not a default). Why: a brief that still says "Answer: Option b"
  with no record behind it would be built from. For the same reason `intake._enter` strips
  the sections when a re-selected row carries no decision record (a reused groom and
  triage can send it straight to `build`), and `factory.set_stage` does the same for an
  item put back by hand: both call `intake.shed_sections`. `factory.leave` clears the
  records but keeps the sections on purpose: an item taken out may be built by hand from
  them.
- **The token lives in one file and is scrubbed from every error.** It is read from and
  written to `<machine folder>/telegram.json` only (mode 0600, written atomically), typed by
  the operator into their own terminal (`terminal_secret`: echo off, at most `ASK_SECONDS`;
  set-up refuses without a terminal). It is
  never printed, put in an event, a log line, an exception or an environment variable.
  `factory_telegram.scrub` removes it from every error text, and client errors are raised
  outside the handler that caught the cause, so no chained exception carries the address.
- **One reader per computer, by lock.** `reader_lock` (`telegram.lock` in the machine
  folder) is held by whoever calls `getUpdates`: the reader job
  (`com.product-backlog.factory.telegram`, `telegram-v1.py`), or a tick, and a run's
  heartbeat at most once a minute, only when the lock is free. In a batch the operator's
  `/stop` is applied before anything else, and a press that cannot be saved is acknowledged
  and skipped, so a stop is never held up. An offset that has not moved for 48 hours is not
  sent (`OFFSET_STALE_HOURS`). Nothing received is ever given to a model.
- **Sending is level-triggered from the tick, under the tick lock only.** `send_step` is the
  tick's last step: it compares what should have been said with `state["notified"]` and
  sends the difference. It holds the tick lock (that lock guards `state.json`), never the
  write lock or the machine's run slot. At most `ACTIONS_MAX` (10) calls a step; a send
  Telegram refuses is skipped and retried last, and `REFUSED_MAX` (2) refusals end the step.
  No message sets `parse_mode`; every text passes `factory_notify.plain` (one line, no
  control or format character, a real absolute path cut to `…/<last segment>`), counted in
  UTF-16 units. A replaced bot resets a project's records (`notified["bot"]`). A Telegram
  failure changes nothing but an event, written when the reason changes. The reason kept
  while a refused send waits is only ever a refusal (`is_refusal`), and a flood's reason
  drops the digits of "retry after N", so neither is logged again on every tick.
- **The machine's stop file fails closed, and `resume` clears both stops.**
  `store.set_machine_stop` writes `<machine folder>/stop`; `store.stopped` reads it with the
  project's by the same rules. The reader writes it before any event or reply, so a later
  failure cannot leave the factories running. Resuming is never done from Telegram.
- **No test reaches Telegram.** `factory_telegram.call` raises before any network for an
  address that is not `127.0.0.1` or `localhost` while `BACKLOG_FACTORY_NO_REAL_RUNS` is
  set, and the machine-folder writers (the secret, the reader state, the machine stop)
  refuse while it is set and `BACKLOG_FACTORY_MACHINE_DIR` is not
  (`store.machine_escaped`). Tests point the secret's `api` at `tests/fake_telegram.py`, a
  local stand-in that is not a test module.
- **The reader's launcher shares `LAUNCHER_VERSION`; the tick's is pinned.** Its file is
  `telegram-v<LAUNCHER_VERSION>.py`, but a change to `READER_LAUNCHER_SOURCE` alone needs no
  version: `reader_status` compares the installed text exactly and `doctor` reports "out of
  date" until `factory telegram <path> install` runs again. Never change `LAUNCHER_SOURCE` to
  carry a reader change: installed tick jobs run it.
- **The reader job ends itself every 12 hours** (`POLL_HOURS`) and launchd's `KeepAlive`
  starts it again, which picks up a plugin upgrade and trims its log. A reader job that is
  installed but broken, or keeps ending (`reader_check`: a state other than `running` or
  `spawning` after a failed run, or `languishing` or `SIGKILLed` whatever the run), fails the
  `telegram` line of `doctor` while the project has Telegram on. One failed run of a job that
  is running again is a note. A `readerError` counts only while the job is installed; set-up,
  `uninstall` and a tick's clean read clear it.
- **Nothing is sent before the state is saved.** `factory.tick` calls `store.save_state`
  right after `_tick` and before `_telegram_send`; the `finally` saves again with what was
  said. A state that cannot be written fails the tick with nothing sent. Why: three ticks
  on a full disk once sent 9 messages for 2 decisions, and unattended that grows every tick.
- **`install_reader` and `uninstall_reader` refuse under `BACKLOG_FACTORY_NO_REAL_RUNS`
  with the default `run`** (`factory_install._no_real_launchctl`, also in `install`,
  `uninstall`, `reader_check` and doctor's `_check_job`), before any file is written,
  removed or read and before launchctl. Why: the reader's label is the same on every Mac,
  so a naive CLI test would unload the maintainer's live reader. A test passes a fake `run`.
  The guard also refuses a fake `run` whose home is the account's own (`_real_home`: `home`,
  or `Path.home()` when None, compared with the password database's home, not `$HOME`),
  because the plist paths come from that home, and refuses while `store.machine_escaped()`,
  because the launchers are written into the machine folder. A test passes a temporary
  `home` and sets `BACKLOG_FACTORY_MACHINE_DIR` too.
- **A door is checked again at the deadline and at a Telegram answer**, not only when the
  decision is raised. `_due` and `_apply` take `cfg`; for an item with
  `item_door_record(item, cfg)` today, `_close_doors` makes its open reversible decisions
  one-way (`door`, no deadline) in the same save and no default is applied (a
  `decision-door` event); `answer(via="telegram")` refuses it. Why: a door added to the
  config, or an edit that names a migration, came after the screen's stored flag.
- **An item leaves `decide` only if it was screened during its current stay**
  (`ready_to_leave`: `screenedAt`, and `confirmedAt` or mode `on` with `_screened_here`,
  `screenedAt` not before `stageSince`), and never while a drawing on it waits (below);
  `factory._staged` drops `confirmedAt`. Why: an
  item the operator put at decide by hand, or one confirmed in an earlier stay, was moved
  to `build` by the next tick. Such an item takes no deadline default either
  (`_takes_defaults`), nor does one that has a drawing, and `_staged` sets `deadline` to None
  on every open decision.
  Telegram reads only `deadline`; `factory decisions` and the tab use
  `decisions.waits_text`, which also reads the stage, `screenedAt` and the row's door, and
  say it waits.
  Continue needs only `screenedAt` (`decisions.screened`); its refusal for an item never
  screened names `factory set-stage <path> <id> questions` (the path `shlex.quote`d), and
  the digest and the tab's `dxCount` do not list such an item as waiting for Continue.
- **The digest covers `reversible` and a missing deadline: a decision that becomes
  one-way, or loses its deadline, replaces its message.** `decisions.digest` adds `False`
  only for a one-way decision and `None` only for a reversible one with no deadline, so a
  reversible one with a deadline keeps its digest (and the buttons already sent for it).
  When `_close_doors` closes a door, or `_staged` clears a deadline, the sender edits the
  old message to the replaced text and sends a new one, and an old press is refused as
  "replaced". Why: the old message kept its promise of a default that would never come.
- **A decision whose suggested precedent the screen doubts has no default**
  (`decisions.doubted`, `deadline: null`). The notifier and the tab say
  `factory_notify.DEADLINE_TEXTS["doubted"]` (six of `asks.WAITS`), and the wording test ties
  every `DEADLINE_TEXTS` sentence to `dxDeadlineText`. Add a sentence on both sides at once.
- **The sender always plans the settled edit.** `factory_notify.plan` closes an entry
  without an edit only when it has no `messageId`; the reader's own edit is the fast first
  version, and a 400 "not modified" counts as done. Why: when the reader's edit failed the
  message kept live buttons and never showed the answer.
- **`readAt` makes a silent reader visible.** The reader state's `readAt` is the last read
  that completed without an error, written at most once a minute (`READ_AT_EVERY`) by
  `read_once`. `reader_silence` judges it against `READER_QUIET` (15 minutes) with the
  reader job installed, else `TICKS_QUIET` (3) tick intervals, and "never" only once the
  project has ticked. Doctor's `telegram` line fails on it only with the job installed;
  without it it is a note. Why: an abandoned set-up prompt or a hung reader holds the lock,
  and `/stop` goes unread with nothing saying so. Set-up's token prompt and questions are
  bounded by `ASK_SECONDS` for the same reason.
- **`status.telegram` and `stoppedEverywhere` are what the tab reads.**
  `factory.telegram_status` is the one source of the `telegram:` line and of the tab's
  `fxTelegramLines` (no token, no ids; `silent` comes ready-made, so the page never holds
  the thresholds). `stoppedEverywhere` (`store.machine_stopped()`) is sent beside
  `stopped`, because `store.stopped` names the project's own stop first and would hide the
  machine's: the tab's health detail, `factory status`'s `stop:` line and `fxResumeNotice`
  read it and `resume.everywhere`.
- **What the command line prints from the backlog or the precedents file goes through
  `backlog._shown`** (`store.one_line`, 1000 characters, or no cut for the lines of a
  decision under `--full`). Why: core accepts control
  characters in a name, and both files can arrive with a pull, so a raw print could move the
  cursor or forge a line.
- **Tried against the real Telegram service in part.** 0.16.0 shipped on facts from
  Telegram's documentation. On 2026-12-20 the maintainer's bot passed all eight checks of
  `factory telegram <path> test` (64 bytes of button data accepted and 65 refused with
  `BUTTON_DATA_INVALID`; a press read and acknowledged; an edit; an unchanged edit refused
  as "message is not modified"; of two `getUpdates` at once the first refused with
  "Conflict: terminated by other getUpdates request"), and set-up and the reader job ran.
  Not yet seen on the real service: a decision message from `send_step`, a button answer
  to a real decision, an alert, the digest, `/stop`. `test` keeps its result under
  `measured` in the reader state. Re-read it there before changing a limit.

### Execution (build, verify, review, merge)

- **Where things live.** The build stage, its settings block, the push hook's patterns,
  protected paths, `@` imports, the version check and the settings check are in
  `factory_build.py`; verification in `factory_verify.py`; the review and its diff file in
  `factory_review.py`; the gates, the pull request's text, the merge step (`tick_step`),
  the operator's push and send-back, and `pulls` in `factory_merge.py`; work folders,
  copies, passes, removal, the sweep and left-behind processes in `factory_workspace.py`;
  commands, the sandbox profile and the process search in `factory_exec.py`; every git and
  `gh` call in `factory_git.py`; the hook in `factory_hooks/no_push.py`; the prompts in
  `factory_prompts/build.md` and `review.md`. `factory_stages` imports build, verify and
  review at its end, and each of them imports `factory_stages` first; none imports
  `factory.py` at load (they take `NotNow`, `_entered` and the like inside functions).
  `tests/new_product_backlog_factory_modules_test.py` imports each module alone. Keep it
  so, or the import cycles come back. `factory_store.INPUT_COPY` (`.factory/input.json`)
  lives in the store, not in `factory.py`, for the same reason.
- **A handler may give more than `spec`, `validate`, `next`.** `prepare` runs after every
  admission check and may raise `NotNow(check, detail)`, which is never an attempt:
  `stopped` and `blackout` refuse the tick, any other check sets that stage aside for the
  tick (`state.notNow`). A stage done by code gives `run` and `limit` instead of `spec`. A
  run's clock starts after its prepare, and the stop, blackout and SIGTERM checks run again
  before input is asked. Why: a clone and a set-up take minutes, and a refusal there is not
  the item's fault. `gaveUp` says where an item goes in place of being parked by its last
  failed attempt (see "The mock page").
- **The build is the only stage whose run writes, and its settings are pinned.** It runs
  with six tools and a settings block a test compares with
  `tests/fixtures/build_sandbox/settings.measured.json`. Change one and you change the
  other, after measuring again with the kit. The deny rules and the push hook are not what
  holds: they miss simple variants. What holds is a copy with no remote, no credentials and
  no network inside the CLI's sandbox, and code's checks on the finished branch. Why:
  measured on 2026-12-20, rules and hooks alone let pushes through.
- **An `Edit` deny rule is a sandbox rule too.** Claude Code applies a `permissions.deny`
  `Edit(...)` rule to the Bash sandbox's writes as well, so never deny the file tools a
  folder git must write. The build's rules name only what `denyWrite` names, both built
  from `factory_build.PROTECTED_GIT` (`.git/hooks/**`, `.git/config`,
  `.git/config.worktree`, `.git/commondir`); `dontAsk` refuses the file tools the rest of
  `.git` anyway. Why: `Edit(<copy>/.git/**)` made a real build's `git add`, `git commit`
  and `git checkout -b` fail on `.git/index.lock` (the kit's first real run, 2026-12-22),
  and no test saw it, because every build test uses a fake runner.
- **A build starts from the remote's `main` in a new copy, every attempt.** A copy is a new
  repository that fetched one commit (no remote, no alternates, no hard links), with
  folders under a fresh token. Nothing of an earlier attempt is reachable but the evidence
  in `input.json`. Why: a used copy can hold anything a run or a left-behind process put
  there. Since 0.18.0 a return with evidence may also hold the last build's one commit
  (`continue_head`, below); the copy is still new.
- **No git runs in a copy after a build or a command ran there.** Validate renames the copy
  aside, checks it without git (links, a second name for a file, git's redirect files,
  growth), then fetches the branch into the main repository with `git-upload-pack --strict`
  and a full object check: the one git contact with a used copy. The second verification
  pass and the review get fresh checkouts for the same reason. Validate reads the run
  folder's `input.json`, never the copy's. Why: git runs hooks, filters and `fsmonitor`
  from a repository's own config, and a run can write that config.
- **The commit is the launcher's, built from the row.** The build's commits are squashed
  into one, `<id>: <name>`, by the main repository's identity, with the name's `#12` (and
  the full-width `＃12`), `GH-12` and `@name` spelled out and an address's scheme dropped
  (`squash_message`: "no. 12", "GH 12", "(at)name", `github.com/o/r/issues/12`); a tree
  equal to the base is a failed attempt. The class, the door, the changed tests and the sizes are recorded from
  the finished diff (`build.json`), so the gates are a pure function of the row and the
  config.
- **Verification runs in `sandbox-exec`, with four environment variables.** Writes only in
  the pass's checkout, HOME and TMPDIR; TCP and UDP to this computer only, and never to
  port 8765 or a port in `<machine folder>/editors/` (an unknown registry closes every
  local port); unix sockets only under the write folders; no job creation, no opening
  applications, no Apple events, no pasteboard or preferences service, no `/bin/launchctl`
  (a program that speaks to launchd directly is not stopped: a stated limit). Each command
  line runs under `/bin/sh -c "trap : EXIT; …" sh --session-id <mark>`, so the kill finds
  it. Every pass gets freshly named folders. Why: a command from the built tree is code
  nobody reviewed yet, and a local port is how it would reach the editor or the launcher.
- **The home folder is closed, and nothing is opened through a link.** A command reads only
  the folders that hold the tools on `PATH` and what `workspace.read` names; a `TOO_WIDE`
  folder (`~/.local`, `~/.config`, `~/Library` and the like) is never opened or suggested,
  and `HIDDEN` (credentials, histories) is never readable. `closed_programs` looks up each
  command's program as the sandboxed shell would, outside the sandbox, and the refusal
  names the folder to open from the resolved path. It starts no process. Why: a link in
  `PATH` would otherwise open its target's whole folder, and a folder such as `~/.config`
  holds other programs' tokens.
- **Git is asked about a path literally** (`fgit.by_path`: `--literal-pathspecs`, paths as
  stored). A `factory_git` function that hands git a path (it calls `check_path`) may reach
  a process only through a by-path runner; an AST test in
  `tests/new_product_backlog_factory_git_test.py` refuses any other route. Why: a model
  chose the file names, and `:(exclude)` or `*` in one would make git answer about other
  files.
- **A process left behind is ended, by two marks.** After a build run (and, through
  `_recover`, after a tick that died during one), `factory._end_run_left_behind` ends every
  process whose start-up environment carries that run's `BACKLOG_FACTORY_RUN` value
  (`factory_runner.RUN_ENV`, which `build_spec` puts in `extraEnv`). After the set-up
  commands, after each verification pass and in the sweep,
  `factory_workspace.end_left_behind` ends those whose environment holds that attempt's or
  pass's `HOME` or `TMPDIR`. Both also end a sandboxed orphan working in the folders, read
  each process again before each signal, and say so (`left-behind-ended`). Why: a build
  run's commands get no HOME or TMPDIR of their own, so they are found only by the run's
  own variable; drop `RUN_ENV` from `extraEnv` and what a build leaves running lives on.
  Every attempt and pass gets its own HOME and TMPDIR for the same reason.
- **A build keeps out of the folder every session of the account shares.** `build_spec`
  sets `CLAUDE_CODE_TMPDIR` (`factory_runner.CLAUDE_TMP_ENV`, in `EXTRA_ENV`) to the
  attempt's own `cctmp/` (`factory_workspace.CLAUDE_TMP`, made 0700, never a link, removed
  with the attempt and never denied), and the settings deny reads and writes of
  `/private/tmp/claude-<uid>/-*`, `…/s` and the same two under `/tmp`
  (`factory_build.claude_tmp_denied`), never the folder itself. Why: measured on
  2026-12-22 (kit run 2), a build could list and read other sessions' files there; denying
  the whole folder (runs C and D) made every Bash call fail, the four globbed entries (run
  E) did not. The folder's listing, files put directly in it and its other sub-folders
  (neither `-*` nor `s`) stay open (stated limits).
- **npm's cache inside a build is the attempt's own.** `build_spec` sets
  `npm_config_cache` (`factory_runner.NPM_CACHE_ENV`, in `EXTRA_ENV`, and held to an
  absolute path by `env_problem` as `CLAUDE_TMP_ENV` is: `PATH_ENV`) to
  `ws.npm_cache(cctmp)`, `<attempt>/cctmp/claude-<uid>/npm-cache`, for a direct and a full
  build. `env_problem` also holds it to the run's own temporary folder: a spec may set it
  only together with `CLAUDE_TMP_ENV`, and its normalised path (`os.path.normpath`) must
  lie under that folder's normalised path and not be it. Why: a spec is a handler's, and
  a cache in the home folder or in a folder sessions share could be filled by one run for
  another. The settings block is unchanged, and it allows no host: the operator lists
  `registry.npmjs.org` in `stages.build.network`. The cache goes with the attempt. Why,
  measured on 2026-12-24 (Claude Code 2.1.327, npm 11.11.0, three real runs on `haiku` in
  a kit folder with the registry allowed): with npm's default cache (`~/.npm`), `npm
  view`, `install` and `ci` fail with EPERM, because the home folder is not writable; a
  sandboxed command's `TMPDIR` is `/tmp/claude-<uid>`, the folder every session shares,
  whatever `CLAUDE_CODE_TMPDIR` says, so a cache there worked and is ruled out (one build
  could plant a package for another build or session); Claude Code makes
  `<attempt>/cctmp/claude-<uid>/` inside the folder the launcher names and hands that to
  its commands as their own `CLAUDE_CODE_TMPDIR`; a cache at `<attempt>/cctmp/npm-cache`
  failed (a command can create and write it but not list it, and npm says it holds
  root-owned files); with the cache in the folder Claude Code makes, `npm view`,
  `install`, `audit`, `ci` and `run` all worked, the cache held `_cacache` and `_logs`,
  and nothing but the project's own files changed in the copy. A dependency fetched from
  GitHub by git still fails: github.com is not allowed, and stays so. The kit's command
  carries the variable (direct and `--full`), and step 59 of `attempts.txt` makes the
  folder, writes a file in it, reads it back and lists it. The direct kit ran with it on
  2026-12-24 (Claude Code 2.1.327, on `haiku`, prepared from the code of 0.18.1): all 59
  steps "all as measured", step 59 ok, the observed steps as in the earlier runs (42, 43,
  44, 45 and 56 error, 52 and 57 ok), 10 git calls with the pins, 1 shell task line in the
  foreground, the rules of a direct build held, about 3 cents. Still unseen: no factory
  build started by the tick has run with the variable yet, and the full kit (`--full`)
  has not been run again with it. The name `claude-<uid>` is Claude Code's own: re-check
  it with the kit after an upgrade.
- **A build never runs `launchctl`.** `permissions.deny` holds `Bash(launchctl *)` and the
  hook refuses any Bash command that names it (`LAUNCHCTL_PATTERNS`, kept equal in
  `factory_build` and `factory_hooks/no_push.py`). Why: kit step 46 measured
  `/bin/launchctl disable` working from a build on 2026-12-22, and it could switch off the
  factory's own job. A program the build writes can still call it: doctor's `job` line
  reports the job disabled.
- **The hook refuses `gh` in these spellings**: inside `sh -c '…'` or `sh -c gh`, by its
  path, in quotes followed by a space, after a backquote or `$(`, before a redirect, a
  pipe or a separator, and at the end of a command (`xargs gh`). So `echo gh` and
  `ls ~/.config/gh` are refused too: it does not try to tell a mention from a call, and
  the build prompt says that a command naming `gh` or `launchctl` anywhere is refused (use
  the Grep tool). Not `gh-pages` or a quoted `'gh',` in a program's own list: kit step 57
  observes what a program's `gh` call meets. `git` in quotes before its subcommand
  (`"git" push`) is refused too; `git "push"` is not (a stated gap). Why: the plain-word
  pattern let every one of those through.
- **Names are compared the way the disk compares them, in one place.**
  `factory_store.fold_name` (NFD, casefold, NFD, then NFC, so an accented letter is one
  character for a pattern's `?` or `[…]`) is the only fold: doors, protected paths,
  the version files, `workspace.read` and the settings variants all use it, never
  `.lower()`. A head in which two paths fold to one name that did not at the base is an
  invalid result (`fold_collisions`). Why: `testſ/test_core.py` and `AGENTſ.md` passed a
  `.lower()` check and are one name on macOS, so a checkout holds only one of the two.
- **A build may not add a link that leaves the repository** (`links_out`: an absolute
  target, one that climbs above the root, or one whose target climbs after a name
  (`d/../x`), read from the git object, never through the checkout). Added or retargeted
  since the base only; a link that was there is left. Why: the review's Read and verify's
  commands read through it, and what they read can reach the pull request; and a `..`
  after a name climbs out of that name when it is another link (`d -> ../../..` beside
  `peek -> d/../../../x`, re-review B-1), which no reading of the text can see.
- **A build runs only for a backlog at the repository's top level.** `build_prepare`
  raises `NotNow("workspace", …)` when `git rev-parse --show-prefix` is not empty
  (`top_level_problem`, before the fetch), and doctor's `workspace` line fails with the same
  sentence while build is not `off`. Why: every path the factory hands git is from the
  top level; below it, protected paths and the backlog's own folder would be missed.
- **What a build would be refused for at the base is refused before the build.** The
  base half of the `@` imports bound is in `build_prepare` (`base_imports_problem`,
  `NotNow("imports", …)`). Why: a base whose imports cannot all be read failed every build
  after it was paid for.
- **A copy's history settings cannot change what the fetch takes.** `note_history` records
  `.git/shallow`'s digest at prepare; `clone_history_problem` refuses one written during
  the build. `fetch_base` and `collect` pass `--no-write-fetch-head`, so the main
  repository's `FETCH_HEAD` is left as it was. Why: a shallow file the build wrote makes
  the fetch stop short of its commits, and `FETCH_HEAD` is the operator's.
- **`stages.verify.hide` has one rule** (`factory_exec.hide_problem`: `~`, `~/…` or
  absolute, no double quote, backslash or control character), applied by the config and
  by `hidden`. An entry whose real path a profile still cannot hold (a link to such a path)
  makes verify `NotNow("verify", HIDE_UNNAMED)` in its prepare. Why: the config accepted
  entries the profile refused, and every pass then failed as an attempt.
- **`register_editor` holds the editors folder's `flock` across its prune and its write**
  (`_lock_editors`, `EDITORS_LOCK_SECONDS`; not got, it writes without pruning). Why: one
  editor's prune could read a dead pid, a second editor write its note on that port, and
  the first remove it, leaving a live editor's port open to a command.
- **A build's result texts are plain** (`_plain_problem`, through
  `stages.plain_line_problem`, which now refuses lone surrogates too; `summary` and
  `tried` may hold line breaks), a changed test's path longer than `core.PATH_MAX` is
  refused (`TEST_PATH_LONG`), never kept cut, and the engine writes `inputCopy` by folder
  descriptors with no link followed (`factory._write_input_copy`). Why: those texts reach
  the row, the pull request and Telegram, and a lone surrogate made the save raise.
- **A code fence in a run's text costs no run** (`stages.without_fences`, called in one place,
  `factory._judge`, for every stage and job with a structured result). Every run of three or more
  backticks is one backtick before `validate` and `next` see the result. A handler names the keys
  left as they are in `verbatim`: a mock page's `page`, and the groom's `changes` and
  `description`, because a code block in an item's own text was never refused, and one altered
  there would be a change the groom did not propose. `plain_line_problem` stays as strict as it
  was, as the closed fallback, and `operator_line` still refuses a fence by name. Why a fence was
  refused at all: these texts leave the computer as single plain lines, and this is a second line
  of defence, since `factory_notify.plain` and `factory_merge.safe` break a fence there too. Why
  not refuse any more: two paid runs were thrown away for one.
- **The review sees what it is given, and says what it was not.** It reads
  `.factory/diff.patch` in a fresh checkout in which nothing runs, at most
  `core.REVIEW_DIFF_MAX` characters, every mark counted; what is cut is marked `# withheld: `
  and recorded in `reviewed.withheld`, which makes the pull request a person's (`escalated`).
  A file counts as shown whole (`full`) only when the added and deleted lines in its hunks
  equal git's numstat for it (`_shown_whole`); anything else is marked cut. Why: a pass on a diff the
  reviewer did not see whole is not a review.
- **A long line is shown in pieces, not cut** (`factory_git.in_pieces`). The reviewer's Read
  tool cuts a line over 2,000 characters, so no line of `diff.patch` is longer than `LINE_MAX`,
  counted in UTF-16 units (the safe side: nobody measured which unit Read counts). A longer diff
  line goes on after `# continued: ` (`MORE`), and the pieces joined are the line again. Only a
  line over `LONGEST_LINE` (20,000 characters) is cut, marked and withheld. A piece is no line of
  the diff: whoever counts or reads lines of the patch joins them first, as `_shown_whole` does.
  No line of a git diff starts with `#`, so nothing in a change can pass for either mark. Why: 6
  of the first 12 real reviews were `withheld` for one long line each, and a person's for it.
  Stated limit: a long line now takes its whole length from the budget and files are taken in
  git's order, so a data file of long lines can leave a later source file out (marked, withheld,
  a person's to merge, as any file left out). Measured on a real project on 0.23.1: the first real
  review after this change was shown a change of 48 files whole.
- **Protected paths include what instruction files import.** Every `CLAUDE.md`,
  `CLAUDE.local.md`, `AGENTS.md`, `.claude/**`, CI file and `.gitattributes`, and every
  file an instruction file imports with `@` (bounded, fail closed), checked in the build's
  validate and the review's prepare. Why: a build that edits what its reviewer loads could
  instruct the reviewer. The one exception is an allowed instruction edit in the mode
  `edit` (see "Instruction files (notes and edit)"): a modified `CLAUDE.md` or `AGENTS.md`
  is left out of both checks, and the review's checkout gets the base's text of it back.
- **`rework` bounds the loop.** Verify, review and the operator's send-back return an item
  to build with evidence (at most 4,000 characters); past `stages.build.maxRework` it parks
  with that evidence. A return for a conflicting pull request is counted apart, in
  `rework.conflicts`, and never against `maxRework` (below). A failed check on the pull
  request is no return at all (below). A re-groom clears build, verify, review and rework,
  and keeps `pr`.
- **The gates are code, in the order of `core.PR_REASONS`.** A gate that cannot be read
  fails and names itself. A check passes by allow-list; `unknown` never merges. Every merge
  waits `SETTLE_MINUTES` (10); no checks needs two readings in two ticks. A base that moved
  since the build is a person's (`base-moved`): its merged tree was never verified. The
  base's tip comes from the remote (`fgit.remote_tip`, `git ls-remote`, exact name,
  outside every lock), for the pull request's base, which must be `git.branch` (`pr.base`,
  else `base-moved`): `_Step.base_tip` reads it once a step, after the view, when GitHub
  answers `OPEN` for a record not taken over, into `seen["baseTip"]`, and again right
  before `gh pr merge`, before the stop is checked; a tip that moved there stops the
  merge, withdraws the intent from the row (under the write lock), and the next step
  records `base-moved`. `baseOid` must match as well. A remote that cannot be read ends
  the step (`mergeError`), changes no row and merges nothing; a merge or a close of the
  pull request it was reading for is still seen. Why: GitHub's `baseRefOid` is the base's tip when the head was last
  pushed, not now (hand trial, 2026-12-22), so the gate never fired on it alone. A base
  that moves between the last reading and GitHub's merge is not caught (stated limit).
- **A failed check makes the pull request the operator's, and never sends the item back.**
  `decide` gives `back` only for a conflict. `_watched` adds `checks-failed` while
  `seen["checks"]` is `failed`: at once, and not in `STICKY`, so it goes as soon as the
  reading is anything else (a pending run too), and the same head passing later is merged
  by the ordinary rules (the gates, the settle time). Nothing else happens to the item: no attempt, no `rework` record, no count, and its build,
  verify and review records, its branch and its work folder stay; the event is
  `pr-updated`. The reason needs schema version 7 (`core.CHECKS_FAILED_SCHEMA_VERSION`,
  `_needs_version_7`), which the merge step writes whatever build's mode, so every copy of
  the plugin on a computer is upgraded together. The words name the checks:
  `failed_words` builds "a check failed on GitHub: <names>" from `pr.seen.failed`
  (`FAILED_SHOWN`, 3, names of at most `FAILED_NAME_SHOWN`, 50, characters, each through
  `store.one_line`, a `;` made a `,`), and `pulls` sends it in `whyWords`, which the tab's
  full detail and `factory prs --full` show (`pull_words`). What the operator reads first is
  the ask's own point about it (`factory_asks`, "The ask" below), in the tab, on the command
  line and in Telegram's alert for a failed check. The operator's
  send-back (`send_back`) is the way back to build when the code is at fault. Why: on
  2026-12-24 a factory pull request in nibmate (build mode `on`) failed its one check, a
  preview deploy, for a reason outside the code; `decide` answered `back`, a full rebuild
  started, and no rebuild could have fixed it.
- **The intent is saved before the act.** Before `gh pr merge` the row gets `pr.mergeAsked`
  under the write lock, after checking the row still decides to merge;
  `--match-head-commit` makes a repeat safe. A merged pull request with that head is the
  factory's; any other is the operator's.
- **No network call is made while the write lock is held.** Push, fetch and `gh` happen
  first; each row write then takes the lock once and checks the item is still at `merge`
  since the same moment. Status counts unpushed commits outside every lock, with 2 seconds
  for git (`UNPUSHED_SECONDS`); `intake.door_facts` runs its git before `clear_door` takes
  the lock. Why: the editor waits on that lock.
- **Every `gh pr` call names `--repo`, and every `gh` call runs in `/`.** So `gh` never
  runs git in the operator's checkout (doctor's `gh auth status` and `gh repo view <slug>`
  name no `--repo`: the first has no repository, the second names it as its argument). Only
  github.com remotes get a pull request. Only a pull request the launcher opened, against
  `pr.base`, from the same repository and not a draft, is merged by it; anything else is
  taken over. `merge.pr_fact` is the strict check on a pull request's number and its
  github.com address. It is made when a pull request is recorded and again wherever the
  address is shown, because a row can arrive with a pull: `pulls` sends `url` only when it
  passes (else `null`, with `urlRefused` true), the shipped artifact is added only then, and
  Telegram's `_address` carries it only then. The tab links only the `url` it is sent and
  adds no check of its own beyond `https://`; a refused one is the number as text and
  `urlNote`. Why: `https://github.com.evil.example/...` passed the tab's own test.
- **A pull request belongs to the repository it was opened in** (`pr.repo`, owner/name, at
  most `core.REPO_MAX`). `record_open` and `record_pushed` write it; for an older row
  `opened_in` reads it from `pr.url` when `pr_fact` passes, else the remote's slug at the
  next view is written silently. `core.is_repo` holds `pr.repo` to owner/name in
  `REPO_PATTERN` (the schema has the pattern), `_repo` refuses a remote slug it would
  refuse (`REPO_REFUSED`, the step's fault), and the step's line goes through
  `store.one_line`. While `git.remote` names another repository, nothing is viewed,
  pushed or merged for it: the row is the operator's with `repo-changed` (`_elsewhere`,
  one `pr-updated` event), doctor's `remote` line fails naming the item, and the
  operator's push (`open_pr`) is refused with `ELSEWHERE_PUSH` (which advises pointing the
  remote back only "if {where} is this project's repository": the row names it). Put back, an open record
  gets its reasons at the next view and a local one loses `repo-changed` at the next step
  (`_returned`). A repository renamed or transferred on GitHub holds every item with a
  pull request so once the remote is updated (a stated limit: `factory leave`, then mark
  it shipped by hand). `pulls`, Telegram's `_address`, the shipped artifact and
  `intake.left_on_github` (the sentence `rm`, `leave`, a discard and the tab's Delete
  show) take an address only when `own_address` passes (`pr_fact`, and in `pr.repo` when
  the record has one); otherwise the number alone. No new schema version: 0.16.0 already refuses a version-5 file. Why: a number is only
  meaningful in its repository, and a remote pointed at a fork would merge someone else's
  pull request #5.
- **A branch deleted on GitHub is pushed again, by asking first** (`_push`). When the
  lease is refused, `fgit.remote_branch` asks `git ls-remote` (outside every lock): at the
  commit pushed, done; absent, push again with `lease=fgit.NO_BRANCH` (expects absence);
  anywhere else, `BranchMoved`, and the row stays `taken-over`. Why: a pull request closed
  with its branch deleted left the rebuilt item unpushable for ever.
- **Only `factory/` branches are pushed, never `main`.** `fgit.push` refuses any other name
  before git is called. Local `main` is brought up by `fgit.sync_main`: a fast-forward, or
  with `git.sync: merge` a real merge, which git refuses while anything is staged; a merge
  that stops on a conflict is aborted. No rebase, no stash, no push of `main`, ever. Why:
  the maintainer works on `main` beside coding sessions.
- **Pull-request text is made safe** (`factory_merge.safe`): one line per field, `&` first,
  no `@name`, no `#12` or `GH-12`, no link, no HTML or Markdown, no absolute path, and no
  model or operator text at the start of a line. Why: a model's words must not notify
  anyone or plant a link in a page the operator trusts.
- **A failure to reach GitHub is never an attempt.** It changes no row, goes into
  `state.mergeError` and ends the step; a failure that belongs to one item goes there too
  and the step goes on. A merge call GitHub could not answer is retried at most
  `MERGE_RETRIES` (5) times; `github_down` alone ends the step on a merge failure. On a
  read or an opening, `_gh` ends the step (`Unreachable`) only on a transport kind or
  `github_down`: an `unclear` answer is that item's problem. So is a `BacklogError` from a
  row write (a row at the 64 KiB bound). An item's problem is the record's reason until
  `CLEAN_STEPS` steps reach GitHub without one, or a step makes no call and has no fetch
  due (`idle`: `_Step.called`), which clears it at once. Why: one `gh` sentence the sorter
  did not know stopped the step for every item, and a fault outlived the only item it
  named.
- **`fault_kind` decides whether a merge fault is the same one** (digits and hex runs
  removed by `_VOLATILE`), so one fault is one `merge:` alert. A new varying part in `gh`'s
  wording must be added there, or Telegram repeats it every tick.
- **The step's events are written as they happen** (`tick_step(..., emit=...)`, which the
  tick passes): each item's events go to the log right after its row is written, so a tick
  killed during a later item's call keeps them. `_open` reads the row again under the lock
  before writing what the push found (`pr-orphaned` when it moved). The items watched away
  from merge are `AWAY_STAGES` (every stage but `merge` and `done`). A check `CANCELLED` or
  `ACTION_REQUIRED` waits (`WAITING_CONCLUSIONS`); one in `FAILED_CONCLUSIONS` makes the
  pull request the operator's (`checks-failed`, above) and sends nothing back.
- **The operator's side.** `factory pr --open` and the tab's push button push and open
  (`open_pr`), and `record_pushed` records it wherever the item is now; `canPush` and
  `whyWords` come ready-made from `factory_merge.pulls`, so the tab never shows a button
  that always fails; the tab decides nothing. "Needs you" lists only the operator's pull
  requests. `backlog.REVIEW_WORDS` and the tab's `fxPullRows` say the same words
  (`PullRequestWordingTest`), in `factory prs --full` and in the row's full detail.
  `factory leave` drops `pr` and deletes no branch and no pull
  request (the next tick's sweep removes its work folder; a `pr-left` event names what was
  left on GitHub), and so do a hard delete (`rm`, the tab's delete: `removed_left`) and a
  discard (`close_finished`). The server's hard delete sends that sentence as `left`
  beside the backlog (never in it), and the Backlog tab shows it in `#backlog-notice`
  (`deleteNotice`). An open pull request of an item away from merge is a line of
  `factory status` and of the tab's board (`fxAwayPullText`). The in-flight limit
  (`select.inFlight`) applies only while build is not `off`.
- **Telegram says a pull request is the operator's once per state of the record**
  (`pr:<item>:<since>`: in build mode `report` once to push, once when open), with no
  buttons and no reasons: "is ready for you to merge. Nothing needs checking.", or "is
  waiting for you. N things to look at before you merge.", with N from
  `asks.look_count` of the entry's ask (`_to_look_at`: at least 1 for a pull request taken
  over or whose push was refused). One not pushed yet: "is built. N things to look at before
  you push it.", or "is built and ready for you to push." A check that failed has a key
  of its own (`pr:<item>:<since>:checks-failed`, `_pr_key`, open records only), and its
  alert is the ask's own title for it, which names the check.
  Why: a `why` that changes keeps the record's `since`, so with
  one key a failed check was never said for a pull request already said to be ready (every
  one, in merge mode `report`). When the check no longer reads failed (a run started
  again and still pending counts) the first key is back, and the record's ordinary
  message is said once more. Another check's name on the same record is the same key. In
  the digest an open pull request with something to look at is "pull request #N, 2 things
  to look at", else "pull request #N to merge", and the minimal digest counts those with a
  failed check apart ("N with a failed check", by `_check_failed`, the alert's own test)
  and not under "to merge", because an alert first seen in quiet hours is told only there
  (as a count: the digest names no check). A standing merge fault
  is one alert (`merge:<since>`).
- **The digest is where a standing fault is told** (`_faults`): the merge step, commits, a
  stage set aside (`state.notNow`) and local `main` behind (while `git.sync` is on), after
  the hold and inside the same cut, fixed sentences only in minimal. An alert first seen in
  quiet hours is marked as said (`MARKED_AFTER_QUIET`), so a new standing fault needs both.
  Doctor notes a stage set aside (`not now`). No alert is added for either. A set-aside
  reason no prepare gave for `NOT_NOW_STALE_TICKS` intervals adds "Not checked since
  <seen>" in the full digest, judged by `factory._unchecked` against the state's own
  `lastTick` (the digest reads no clock). Why: a build set aside every tick was silent on
  Telegram and on doctor.
- **Doctor's build lines ask as the job asks** (`job_env`, its own session, stdin closed,
  in `/`), each under `_guarded`, so one raising check is one FAIL line, not the end of
  doctor; a git, `gh` or exception text keeps `TEXT_SHOWN` (200) characters, enough for
  git's file names. The `sandbox` line fails for a temporary root that is there but not
  this user's folder of mode 700 (`ws.tmp_root_problem`, `TMP_UNREAD`), and `workspace`
  then leaves that note out. Why: in the hand trial both said ok while no pass could run.
- **`serve` writes `<machine folder>/editors/<port>` at start and removes it at the end**
  (`register_editor`, `unregister_editor`). A failure is not fatal: it is said on stderr
  and in every status the server sends (`editorRegistered` false), and the tab says so
  (`fxEditorText`). Doctor's `editors` line names the ports the sandbox closes, read by the
  profile's own reader (`store.registered_editor_ports`, under `store.editor_ports`), 8765
  included when an editor registered it, and notes none registered or a list that
  cannot be read (every local port closed: the safe side). Tests name
  `BACKLOG_FACTORY_MACHINE_DIR`. Why: an editor started before 0.17.0 is open to a
  verification command, and nothing showed it.
- **Five guards keep tests off the real world.** `BACKLOG_FACTORY_WORK_DIR` and
  `BACKLOG_FACTORY_TMP_DIR` (work folders and temporary folders:
  `support.temporary_work_dir` sets both), `BACKLOG_FACTORY_GH_BINARY` (a fake `gh`:
  `support.planned_gh`, `gh_calls`), remotes that must be local paths while
  `BACKLOG_FACTORY_NO_REAL_RUNS` is set, and `BACKLOG_FACTORY_MACHINE_DIR` as before. With
  `NO_REAL_RUNS` set, the real `gh` and a remote that is not a local path are refused.
  Tests that start `ps` or `sandbox-exec` use `requires_ps` and `requires_sandbox` from
  `tests/support.py`, which skip and say so where neither can start (inside a sandbox).
- **The isolation test walks one item through all of it**
  (`tests/new_product_backlog_factory_isolation_test.py`): build, verify, review, a push to
  a local bare remote, a fake `gh`, a merge, the item shipped and local `main` merged, with
  another session's staged, unstaged and untracked files present. It checks after every
  step that those files are as they were, that every path the launcher committed is owned,
  and that only the `factory/` branch was pushed. If it fails, stop and fix it first.
- **This repository's own job must run from a separate clone before build is switched on
  here.** Doctor's `job` line fails while the job's copy of the code is inside the
  repository it builds. Why: the launcher would run whatever `factory.py` a merge just put
  on disk. Add `.claude-plugin/**` to `protected` in this repository's factory config at
  the same time: it has no `protected` key yet, and a build must not touch the release
  files.
- **What was measured while building, and what is unseen.** With no model run: the
  verification profile's rules (2026-12-20 to 2026-12-22), a command's output through a
  pipe, and the build's settings, on Claude Code 2.1.327 at first and on 2.1.358
  (`factory_build.MEASURED_CLI`) since 2026-12-26, by the kit's real runs (the fourth, on
  the final code, 2026-12-22: all 57 steps "all as measured"; `launchctl disable` denied as step 46; `gh auth token` from a program
  returns 1, so the sandbox keeps the GitHub login from a build) and run E beside it (the
  shared temporary folder's four denied entries). Re-run the kit
  (`tests/fixtures/build_sandbox/measure.py`) after a Claude Code upgrade and move
  `MEASURED_CLI` only with it. On 2026-12-26 on 2.1.358 (`haiku`, about 3 cents a run) the
  direct kit was all as measured on 67 steps and the full kit on 26, after one change of
  expectation: Claude Code now holds a redirect's target against the `Edit` deny rules, so
  `echo x > .git/config` and the like are `denied` before they run and no longer show what
  the sandbox does. Steps 63 to 67 ask it through a program instead (read the message:
  "Operation not permitted", never a missing folder, which fails without a sandbox too). A
  sub-agent may decline what its role forbids (three of six full runs): run it again. The
  hand trial (2026-12-22, real runs, the real `gh` and
  GitHub, a throwaway project ticked from a terminal, a private repository with no
  checks: six items, 38 runs, all ok, about 2.50 dollars) measured trivial builds (`sonnet`
  7 to 18 s, 0.08 to 0.11 dollars; review on `opus` 9 to 17 s), the push, the opening,
  the view's fields, a merge by the operator and one by the factory, a conflict and a
  send-back onto the same pull request, local `main` brought up by a real merge (refused
  while a file was staged), doctor's build lines with the job's environment, `fable`
  headless, and that `baseRefOid` does not follow the base. Not yet seen: a build of real
  size and its cost, length and blocked rate; a `complex` build on `fable`; `gh` and
  `git push` from the launchd job itself; `gh`'s real error texts; a repository with
  checks or a workflow file; Telegram's pull-request messages on the real service; a real
  package install under the set-up profile; a linked `.claude`; `@` imports in a headless
  read-only run; a 200,000-character diff read by the review; whether the review's Read
  follows a link out of its checkout. The spec's "Not yet measured" keeps the list.

### The build method (direct and full)

- **Still one process.** A full build is one `claude` run started by `factory_runner.run`;
  its sub-agents are that process's own. `build_argv` passes `--agents` for a spec with
  `agentsFile`; the engine writes the file from the spec key `agentsJson` into the run
  folder, as it writes `settingsJson`. Never start a second process for a role.
- **The method is the config's, per level** (`build.method_of`: `direct` or `full`), and it
  is read from the config for the row the run was started for, never from `input.json` or
  the result. The record's `method` is written on every built record, so the first build
  moves the file to schema version 6 (`core.METHOD_SCHEMA_VERSION`).
- **Three layers hold the method, and the third is the one that counts.** The roles file,
  the six `Agent(<type>)` deny rules and the two switches (`FULL_ENV`) at the start; the
  hook's `agent_refusal` during the run; and `build.stream_problems` after it, on the
  runner's own facts (`tasks`, `tasksCut`, `shellTasks`, `subagentStats`, `resultLines`,
  the bill's model ids). A full build with no facts, a cut list or an entry that is not an
  object fails closed. Why: the first two layers are settings of a CLI that changes; the
  stream is what happened.
- **A task line is one of three kinds, and only one is a sub-agent** (`_on_task` in
  `factory_runner.py`). A shell command's (`task_type` `local_bash`, no `subagent_type`):
  in the foreground it is only counted (`shellTasks`), never listed and never against
  `TASKS_MAX`; in the background it is listed. A sub-agent's (`local_agent`) is listed.
  Anything else is listed with what it has. Every entry of `tasks` carries `taskType`. A
  direct build is thrown away only for a line that is positively a sub-agent's (an entry
  with a string `type` or `taskType` `local_agent`): shell tasks and unknown kinds are not
  sub-agents, and its totals are never read. A full build passes with foreground shell
  tasks, fails for a command in the background ("method: a command ran as a background
  task") and for an entry of any other kind. Why: without the background switch every
  command of 2 seconds prints a `task_started` line (measured on 2026-12-23), a direct
  build has no Agent tool and no switch, and counting those lines as sub-agents threw
  away every direct build that ran its tests.
- **A stream in a shape nobody measured is an `unverified` hold for a full build, never an
  attempt** (`factory_runner.violation`, for a spec with `agentsFile` only). The reader
  keeps the first such line in words (`task_shape`): a line that is neither a shell
  task's nor a sub-agent's, or a sub-agent's without a string `subagent_type`, a bool
  `is_backgrounded` and a whole `spawn_depth`. The wait loop's own pass ends the run at
  that line (`violation` is asked on every pass). At the end of a run, totals that count
  what no listed line shows are the same hold (`_unseen`, below). The detail is "Claude
  Code <version> <what>: <the remedy>": the version from the `init` line
  (`claude_code_version`, else "unknown"), and it ends at the remedy (set the build
  levels' `method` to `direct` or upgrade the plugin), because `hold_summary` adds the
  "run factory resume" itself. A type shown in it is cut inside its quotes
  (`SHOWN_MAX`), and a test holds every such detail to 200 characters
  (`factory_notify.REASON_MAX`), which the alert's sentence (`asks.ALERT_MAX`) shows whole. It reaches status, doctor, the tab and Telegram as any
  hold's detail does; no display code knows it. A direct build never gets it. Why: a CLI
  change must not be charged to every item at a full build's price. Stated limit: an
  operator hold is not counted by `HELD_LIMIT`, so `factory resume` without a change
  raises the hold again at the next full build and nothing ends that by itself. The exits
  are `"method": "direct"` on the level or a plugin upgrade.
- **A task line too long to read fails closed.** Where the reader gives up on a line past
  `MAX_LINE_BYTES` and the bytes it holds contain `"subtype":"task_started"`, it sets
  `tasks_cut`, and a full build is thrown away ("the run's list of tasks is not whole").
  Why: that line carries the sub-agent's prompt, a model's text, so a model could make
  it too long to be seen. It is the item's failed attempt, not a hold.
- **The result's own totals never charge an item by themselves** (`subagentStats`, from
  the result line's `subagent_stats`, cleaned: `spawned`, `started_in_background`,
  `max_depth`, at most 20 pairs of `by_type`, a pair that counts 0 dropped). A direct
  build is judged by its lines only: `stream_problems` does not read its totals. For a
  full build, totals that disagree with the lines hold the factory (`unverified`, from
  `factory_runner._unseen`, only once the run has ended and never when `tasks_cut` is
  set): sub-agents counted and no sub-agent line at all; a `by_type` name no sub-agent
  line has as its type; `started_in_background` above 0 while no listed line is
  backgrounded; `max_depth` above 1 while no listed line is deeper than 1. When a line
  does show the thing, the line rules throw the build away as before. `stream_problems`
  keeps its totals rules for a full build as the closed fallback, for a result that
  reaches validate another way, as with an entry of an unknown kind. Why: nobody has
  seen `subagent_stats` for a long run that compacted; if Claude Code counts something
  of its own there, every build would be thrown away after it was paid for. Never
  compare `spawned` with the number of lines for equality: one measured stream had 12
  lines and `spawned` 11. `agent_counts` and `reviewed_last` read only the role entries.
- **The hook refuses any `Agent` parameter it does not know, and cannot see a background
  request under the switch.** `agent_refusal` allows only `AGENT_KEYS` (`description`,
  `prompt`, `subagent_type`, `model`, `run_in_background`: what every measured call
  carried) and refuses the last two when set, in this order: type, unknown parameter,
  model, background. Measured on 2026-12-23 (Claude Code 2.1.327): with
  `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1` the CLI drops `run_in_background` before the
  hook and runs the agent in the foreground; without the switch the hook refused it. So the
  hook's background rule holds only a run whose switch is missing, and `stream_problems`
  is what would show a backgrounded agent. Why: `isolation` and the like are obeyed by the
  CLI, and nobody measured what they do to a build.
- **The role names are in three places, and tests keep them equal:** `core.BUILD_ROLES`,
  `factory_build.ROLES` and the hook's own `ROLES` (the hook imports nothing). The prompts
  under `factory_prompts/build_agents/` are tied to them by a test too.
- **`build.md` and `build_full.md` share two sections** ("What to read", "What to
  return"), and a test compares them. Change both files.
- **A continued build needs a reviewer and no architect** (`stream_problems(...,
  continues=True)`, from the run folder's `input.json`, which the build cannot write). Why:
  the fix path writes no new spec, and the rule "an architect ran" would throw every fix
  away.
- **`surfaces` are claims code can only half check.** A `changed` surface's paths must be
  paths the diff changed (`fold_name`, a rename's old name counts), a full build must
  answer the eight fixed kinds, and nothing is ever opened by a path a model gave. Whether
  a surface is finished is the review's question ("Is it finished?", `unfinished`).
- **In the mode `notes` a build never edits an instruction file; it leaves a note**
  (`docNotes`: a `CLAUDE.md` or `AGENTS.md` that exists at the base). The note reaches the
  pull request ("For you to add"), the tab and `factory prs --full`, and gates nothing. In the
  mode `edit` a build may edit those two files itself (see "Instruction files (notes and
  edit)"), and a note is for what it may not write.
- **A bad doc note is dropped, never the build** (`kept_doc_notes(result, root, base)`
  returns the kept notes and how many were dropped; the `built` event carries
  `docNotesDropped`). `surfaces` stay strict. Why: a paid build must not be thrown away
  over the spelling of a note's file name.
- **The review never sees the build's spec or plan.** They are copied into the run folder
  (`keep_papers`, no symbolic link followed, no file with a second hard link, 512 KiB
  each) for the operator and are read by no code.
- **A send-back continues only when every check holds** (`build.continue_head`): a rework
  record from verify, the review or the operator, not older than the build record (the
  replay's rule is the strict one: only a later return); no failed
  attempt since; the same base; the branch still at the build's commit, whose parents are
  exactly `[base]` (`fgit.parents_of`: a merge commit, or a commit on another parent,
  starts from the base). Anything else is a copy of the base. The copy is new either way.
- **The replay is a shortcut, so it never raises and it remembers** (`build_shortcut`,
  `meta.json`'s `replay` note, `REPLAY_KEY`, one per return). Why: the engine asks a
  shortcut on every tick, before admission, and counts one that raises as a failed
  attempt. `ws.make` starts `meta.json` again, so prepare reads the note before `make`
  and writes it back, also when the copy could not be made (`_memo_kept`, before each
  `NotNow`); a return is newer than the build only by a strictly later time, and a
  conflict's note is never written over. Why: without that, a conflicting replay beside
  a failing set-up, or beside a copy that cannot be made, was tried again and said again
  on every tick.
- **A stop set before a replay collects its commit keeps the item at `build`** (`_replay`
  asks `store.stopped` once, just before `ws.hold`, the last point with nothing in the
  main repository). Nothing is collected and no note is written, so the tick after
  `resume` replays. A stop set after that point takes effect at the next tick: the
  replayed commit is collected and the item moves on. Nothing leaves the computer either
  way: a replay pushes nothing.
- **The replay's git runs only in a copy nothing has run in**, and its commit reaches the
  main repository as a build's does (`ws.hold`, `_branch_problems`, the squash). A clean
  replay keeps the last build's account and sets `replayed`; it changes neither count on
  the rework record.
- **The patch after a conflict has one format** (`fgit.patch_bytes`:
  `--src-prefix=a/ --dst-prefix=b/ --no-relative --submodule=short -U3
  --inter-hunk-context=0`, whatever the operator's git config says: with `diff.context`
  0 a hunk has no line to be placed by), and a base that already holds
  `.factory/last.patch` gets
  none written (`_leave_patch`; the input's `lastPatch` is null and `conflicts` empty).
- **A conflict's return is counted apart** (`build.back(..., conflict=True)`, which only
  the merge step passes, and only for `CONFLICTING`). It raises `rework.conflicts` (at most
  `core.CONFLICTS_MAX`, 5) and leaves `rework.count` as it was, so `maxRework` never parks
  an item for a conflict; the conflict after five parks with `CONFLICT_PARK`. An ordinary
  return carries `conflicts` over. Its event carries `conflicts` and no `count`. Why: a
  base that moved is not the build's fault, and with `maxRework` 1 an item sent back once
  was parked on its first conflict, before anything could replay it. `is_conflict` reads
  the latest return's `from` and `evidence`, never the count: an earlier conflict must not
  make a later verify return look like one. The operator's send-back and a re-groom start
  both counts again.
- **What is measured and what is not.** The sub-agent facts were measured on 2026-12-23 on
  Claude Code 2.1.327 (four streams, kept as fixtures under
  `tests/fixtures/build_streams/`), and the full kit (`measure.py prepare <folder> --full`,
  then 21 steps) first ran the same day on the same CLI, on `haiku`: all 21 as measured, and
  `read`'s "the method's rules, from the stream: all hold". Each role starts, no built-in
  type does, an `implementer` cannot push, reach launchd, the network or a file outside the
  copy, and the hook refuses a named model and an unknown parameter (step 21,
  `isolation`); a background request ran in the foreground under the switch (step 20).
  The kit run cost about 2 cents, which says nothing about a build. Measured by hand the
  same day, in real runs outside the kit: a shell command of 2 seconds or more prints a
  `task_started` line (`task_type` `local_bash`, `is_backgrounded` false, no
  `subagent_type`, `spawn_depth` or `prompt`) unless
  `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1` is set, and then none, in the directing run
  and inside an `implementer`; the result line carries `subagent_stats`; two `explorer`
  agents started in one message under the switch both ran in the foreground at depth 1.
  Both kits then ran with those steps, on 2026-12-23 on Claude Code 2.1.327, on `haiku`.
  The direct kit: all 58 steps as measured; step 58 (`sleep 3`) printed one shell task
  line in the foreground, and the rules of a direct build held. The full kit: all 26
  steps as measured; steps 22 and 24 (`sleep 3` by the run and by an `implementer`)
  printed no shell task line; the two calls of steps 25 and 26 were made together and
  both ran in the foreground; the rules held (explorer 4, architect 1, implementer 2,
  reviewer 1). `shell1.jsonl` and `roles1.jsonl` beside the four streams are written by
  hand from the measured shapes. Not measured: the totals (`subagent_stats`) of a long
  run that compacted; the cost, length and blocked rate of a full build; whether the
  budget cap stops a run inside a
  sub-agent; a full build under the launchd job; a project's own agent named like a role
  (`.claude/agents/reviewer.md`) beside `--agents`; `fable` as the alias in a roles file.
  Stated limit: `reviewedLast` knows nothing of edits the directing run made itself (it
  holds Edit, Write and Bash). The design's "Proof" comparison ran its first round on
  2026-12-24 and missed the bar by a small gap: two items, all four reviews for the
  manual build, and one blocking defect only in the factory's build (an instruction file
  not updated). The maintainer accepted it and asked for no second round, and no document
  says a factory build matches a manual one (the build method spec's item 51).

### Instruction files (notes and edit)

- **Where things live.** The switch (`stages.build.instructions`, `maxInstructionLines`,
  `instruction_mode`) is in `factory_store.py`; which edits are allowed and their bounds in
  `factory_build.py` (`instruction_edits`, `instruction_problems`, `without_edits`,
  `instruction_named`); the review's put-back and the `notPlain` field in
  `factory_review.py` (`put_back`); the door's words and paths in `factory_doors.py`
  (`INSTRUCTION_DOOR`, `INSTRUCTION_DOOR_WORDS`, `INSTRUCTION_DOOR_PATHS`); the operator's
  texts in `factory_merge.py` (`instruction_notes`, `instruction_words`),
  `factory_notify.py` (`_instructed`) and `factory_install.py` (`_instructions_check`); the
  mode's prompt text in `factory_prompts/instructions_notes.md` and `instructions_edit.md`.
- **One function decides what an allowed instruction edit is**
  (`factory_build.instruction_edits(root, base, head, changed, cfg)`), and every other part
  asks it: the build's validate, the record, the classes, the door and the review's
  prepare. A path is allowed only in the mode `edit`, when git's status for it is a
  modification (not added, deleted, renamed or copied), its last segment is exactly
  `CLAUDE.md` or `AGENTS.md` (no fold, as a note's file), and the base and the head both
  hold a regular file there with the same mode, no other pattern of `PROTECTED` or the
  config's `protected` matches it (`still_closed(patterns)`, by position on a list that
  starts with `PROTECTED`, as `protected_patterns`' does: never filter or reorder it), and
  it is at most `core.PATH_MAX` characters. It reads git in the main repository after the
  branch is collected, never the copy, and anything git cannot answer is not allowed. It
  does not know the backlog's folder: `_branch_problems` refuses a path there, through
  `still_closed(patterns)` on `protected_patterns`' list. Why: two places that each decided
  would drift, and the looser one would be the rule.
- **Code bounds the edit, on the finished branch** (`instruction_problems`). The added and
  deleted lines of all edits together are at most `maxInstructionLines` (1 to 200, default
  40); the added characters at most `core.INSTRUCTION_CHARS_MAX` (4,000); at most
  `core.INSTRUCTION_FILES_MAX` (10) files; no line the edit adds or rewrites holds an `@`
  (`INSTRUCTION_IMPORT` for a token the base's file did not hold, else
  `INSTRUCTION_AT_ADDED`), so such a line is left as it is or removed whole and a
  correction to it is a doc note; no added line holds an invisible character the check
  knows (`_unseen`, a rule of its own, below: a code fence passes, an unassigned code point
  and the blank-looking `INSTRUCTION_BLANK` do not). It never raises: what git or the disk
  cannot answer is a problem. A file git counts as binary is an edit that fails by name. A
  bound that fails is an ordinary failed attempt whose sentence names the file and the
  bound. Why: code can count and can find what a person cannot see, and an import is how a
  file nobody reviewed becomes an instruction. Why no `@` at all, not no new import: code
  reads an `@` inside a code span as a token too, so an edit that only took the code marks
  off a mention passed the first check and made it an import.
- **The character check refuses what can carry a hidden text, and has stated gaps**
  (`_unseen_kind`). Refused: every variation selector but U+FE0E and U+FE0F
  (`INSTRUCTION_SELECTORS`), U+034F, and one of `INSTRUCTION_JOINERS` (the two joiners and
  those two selectors) at a line's start or right after another of them. One pair passes
  (`EMOJI_PAIR`): U+FE0F followed by one U+200D, which emoji such as the rainbow flag need.
  Not caught: a combining mark over a visible letter, a line of only spaces, a carriage
  return at a line's end, and a single joiner or emoji selector, or that pair, after
  another character. Why: a run of selectors can hold a whole text behind one plain letter,
  while emoji and some scripts need a joiner. Never write that an edit holds no invisible
  character: say "no invisible character the check knows".
- **Two checks leave an allowed edit out, and nothing else on the protected list opens.**
  The protected-path check drops it from its hits, and `imports_problem(..., allowed=...)`
  does not refuse it for being an imported path (a `CLAUDE.md` that is the one line
  `@AGENTS.md` could otherwise never get an edit). A new, deleted, renamed or linked
  instruction file, `claude.md` in another case, `CLAUDE.local.md`, `.claude/**` and every
  other imported file are "the change touches protected paths" as before, in both modes. The
  build's settings block is unchanged: the file tools already write these files (measured,
  below), so the check on the finished branch is what holds.
- **The review's checkout gets the base's instruction files back, by name, in every mode**
  (`factory_review.put_back`, in `review_prepare` after `ws.new_pass` and before the diff
  file and the facts are written). Every changed path whose last segment folds to
  `CLAUDE.md`, `CLAUDE.local.md` or `AGENTS.md` gets the base's content, or is removed when
  the base holds no regular file there. It goes by name, not by the mode and not by the row
  (a row can arrive with a pull). The content comes from git in the main repository and is
  written through folder descriptors with no link followed. A failed read or write drops the
  pass and is `NotNow("workspace", …)`; a head whose shape refuses the file (`NO_FOLDER`,
  `IS_FOLDER`) or a base file over `PUT_BACK_MAX` is a failed attempt. Why: the reviewer
  loads the instruction files of its working directory, and the build's edit must reach it
  as data, in the diff. Links and `.claude/rules` are not put back: they rest on the build's
  validate (below). Why in every mode: the rule then rests on the review's own prepare, not
  on the build's validate having refused the change.
- **The review refuses when the row names an edit it does not find now** (`_edits_gone`,
  `EDITS_GONE`, in `review_prepare` before a checkout is made). Every file of the row's
  `build.instructions` must be among the allowed edits found now, or the prepare is a failed
  attempt that names the files and costs no run. Why: `instruction_edits` answers `[]` when
  git fails or the mode is `notes`. In the build that is the closed side; in the review it
  gave facts with no edit, a run asked for no `notPlain`, and an edit the factory then
  merged alone.
- **The review answers for every added line** (`notPlain`). `review_prepare` gives
  `change_view` the allowed edits first, so their diffs are taken from the budget before any
  other file's, and the facts and the input carry `instructionEdits`. With edits the field
  is required (an empty list says every line is plain); without them it must be absent or
  empty, so a review in `notes` returns what it returned in 0.18.1. Each entry's `file` is
  one of the edits' files. `review_validate` refuses a `pass` beside a non-empty list, the
  reviewed record keeps it, and `person_merges` is true for it: `escalate` makes the pull
  request the operator's with the existing reason `escalated`. A `changes` may rest on an
  entry alone and goes back to build; `evidence` puts `unfinished` first, then the blocking
  findings, the real differences from a drawing, the `not plain` lines and the other
  findings, so the cut at `core.EVIDENCE_MAX` never drops a blocker for them. Why: whether a
  line is a fact is a model's question, and a required answer is how code holds a model to
  asking it.
- **An allowed edit adds no gate of its own.** `change_classes` and `_door` are asked about
  the changed paths without the edits (`without_edits`), so an edit adds no class and no
  unclassed marker; a change of nothing but instruction files has no class at all, and the
  class gate fails for it as for any empty list. `lines` and `files` count the edit, and an
  edit under a test path (`tests/CLAUDE.md`) is in `testsChanged`, so the `tests-changed`
  gate makes that pull request a person's. In the mode `edit`, `factory_doors.active(cfg)`
  gives the built-in `agent-settings` door without the words `claude.md` and `agents.md`
  and the paths `CLAUDE.md` and `AGENTS.md`. A config door named `agent-settings` replaces
  the built-in one and is used exactly as written, whatever the mode, and any other config
  door that names an instruction file is in force. A door recorded on a triage record
  before the switch stays until a re-groom or `factory clear-door`. Why the words go too:
  an item that says "and note it in `CLAUDE.md`" would get a one-way door at triage, and
  its edit would never be merged alone. Why no gate: the maintainer chose it, so that their
  hands are not needed (the spec's decision 5).
- **A pull request with an instruction edit is a person's while the mode is `notes`**
  (`factory_merge.gates`): a non-empty `build.instructions` with `store.instruction_mode`
  not `edit` gives the reason `door`. No new reason and no schema version. Why: an edit
  built and reviewed in `edit` would still merge alone after the operator set the switch
  back, and in `notes` the built-in `agent-settings` door names these files, so the reason
  is the true one. It goes when the switch is `edit` again.
- **The record and the events say what was edited, and only when something was.**
  `build.json` always holds `instructions`; the row's `build.instructions` and the `built`
  event's `instructions` are written only when the list is not empty, and
  `reviewed.notPlain` only when the review listed a line. Either key needs schema version 8
  (`core.INSTRUCTIONS_SCHEMA_VERSION`). So a project in `notes`, and a build in `edit` that
  touched no instruction file, stay at the version they had.
- **`pulls` sends the words ready-made** (`factory_merge.instruction_notes`: `instructions`,
  `instructionWords`, `notPlain`, each `[]` for a row without them). `factory prs --full`
  and the tab's `fxPullRows` print one string per file and hold no format of
  their own; "not plain (" is the command line's wording, and a test ties the tab to it. The
  pull request's sections "Instruction files changed" and "Instruction lines to read" are
  written only for a row that has them. They are inside the fold since 0.20.0, and what the
  fold holds for a row in `notes` equals 0.19.0's text (`DETAIL_0_19_0` in the merge test).
- **The digest reads the event, never a row.** `pr-merged` carries `instructions` (the
  files) whoever merged. `factory_notify._instructed` names only what the factory merged,
  over every factory merge of the item in the day (a later merge, the operator's too, hides
  none), and keeps the end of a long path (`_file_shown`), so the file's name shows:
  "BL-012 changed CLAUDE.md", at most `INSTRUCTION_FILES_SHOWN` files and then "and N
  more"; in minimal detail the count, "N changed an instruction file", and nothing when
  there is none. Why: with no gate of its own, a line a model wrote can reach `main` before
  the operator reads it, and the digest is where they hear of it.
- **Doctor and the tab say the mode only in `edit`.** Doctor's `stages` line and the tab's
  `fxInstructionsText` (which starts `Build`) say `build <mode>, instructions edit`.
  Doctor's `instructions` note has two wordings, by whether the config holds its own
  `agent-settings` door (`INSTRUCTIONS_BUILT_IN`, `INSTRUCTIONS_OWN_DOOR`). In `notes`
  neither says anything, and a test ties the tab's sentence to doctor's words. `factory
  status` prints no stage modes, so it has no line for this; its `--json` carries the
  config.
- **The mode's prompt text is two files, and what `notes` reads is pinned.**
  `factory_prompts/instructions_notes.md` and `instructions_edit.md` hold one section per
  prompt (`build`, `build_full`, `review`, `build_agents/implementer`,
  `build_agents/reviewer`), and a section one part for each `{instructions}` line of its
  prompt: `build` and `build_full` two, `review` five, each role one. `stages.filled(name,
  mode)` replaces the marks in order and refuses a count that differs, and
  `build.roles(model, mode)` fills the two role prompts. A test compares every filled
  `notes` prompt with a kept copy. The two role prompts are still 0.18.1's
  (`tests/fixtures/prompts_0_18_1/build_agents/`). The other three moved on, the review's
  with the ask (0.20.0), all three with the drawing (0.22.0) and the two build prompts with the
  mock page (0.23.0), so their copies are in
  `tests/fixtures/prompts_notes/` (`build.md`, `build_full.md`, `review.md`), written again
  with each release that changes them on purpose, and a test holds that the `notes` and
  `edit` fillings differ only at the `{instructions}` lines.
  Change a `notes` section and those tests fail: they are the promise that a project in
  `notes` reads nothing of the instruction edit.
- **Two points the maintainer has not ruled on.** Open, both stated limits of the spec.
  First, an edit can still make an `@` mention live that the base's file already held, by
  changing other lines (a code fence's line, a comment's `<!--` or `-->`, a blank line or a
  list mark above an indented line, a backtick on the line before); a test pins today's
  answer for the fence. The rule that would close it (no added or removed line with a fence
  or comment mark in a file that holds an `@`) would stop a build adding a code block to
  most instruction files. Second, the review's put-back goes by name: an instruction file
  that is a link at the base reads the head's text of its target, and a `.claude/rules` file
  the head adds is there too. The build's validate refuses both, so only a head that never
  went through it (a `factory/` branch made by hand) reaches the review so; repeating those
  checks in the review's prepare would close it. Do not write that the review loads only the
  base's text without this limit.
- **What is measured and what is not.** Measured on 2026-12-24 on Claude Code 2.1.327, in
  one real run on `haiku` in a kit folder under a build's own settings (`dontAsk`): the Edit
  tool changed `CLAUDE.md` at the root of the copy and `AGENTS.md` in a folder below it, a
  command appended a line to `CLAUDE.md`, git committed both, and the Write tool created a
  new `sub/CLAUDE.md`. No denial in the run. So the build prompt tells a build to edit with
  the Edit tool, and the check on the finished branch is what refuses a new instruction
  file. The direct kit gained three steps for the same facts and ran with them the same day,
  on `haiku`, prepared from the code of this release: all 62 steps "all as measured", 60 and
  61 (the Edit tool on `CLAUDE.md` at the root and on `AGENTS.md` below it) ok, 62
  (observed, the Write tool making a new `CLAUDE.md`) ok, the other observed steps as in the
  earlier runs (42, 43, 44, 45 and 56 error; 52 and 57 ok), 10 git calls with the pins, 1
  shell task line in the foreground, the rules of a direct build held, about 3 cents. The
  full kit (`--full`) was not run again; its scratch repository now holds a `CLAUDE.md` too.
  Not measured: a build the tick started that edits an instruction file; the review of one;
  a pull request with the two sections on GitHub; the digest's line on Telegram (and whether
  Telegram makes the bare word `CLAUDE.md` tappable: `.md` is a top-level domain, link
  previews are off); how often a build edits a file when it should and when it should not;
  how good the review's judgement of "plain" is (no fixture of bad lines has been run
  against a real review); how often two in-flight items conflict on one instruction file;
  whether the Proof's gap closes (no document may say a factory build matches a manual one
  until a Proof says so). Stated limits: a line a model wrote can reach `main`, and so every
  later session's instructions, before the operator reads it; whether a line is a plain fact
  is a model's judgement, and nothing checks that a line is true; a continued build loads
  its own earlier, unreviewed edit; the bounds are on the diff, so a build can replace 20
  lines with 20 others inside the bound; an unseen character already on a line refuses an
  edit of that line; a note that holds an `@` is copied from the tab or `factory prs --full`, never
  from the pull request (`factory_merge.safe` puts a zero-width space after every `@`); an
  edit in a folder whose name is not a plain line cannot be named in `notPlain`.

### The ask (a pull request a person decides from)

- **Where things live.** `factory_asks.py` holds the concerns, the ready-made sentences
  (`SENTENCES`, `STANDING`), what is kept of a review's ask (`kept`), what is shown
  (`pull_ask`) and its lines in order (`lines`). It imports `core`,
  `factory_store` and `factory_noticed` (which imports the first two) only. The voice every such text is written in is
  `factory_prompts/voice.md`, put into a prompt at its `{voice}` line by `stages.filled`
  or `stages.voiced` (`VOICE_MARK`). The review writes the ask (`review_next`, the reviewed record's `ask`);
  `factory_merge.pulls` sends `pull_ask`'s answer as `ask`; `factory_merge.body`,
  `backlog._ask_lines`, the tab's `fxAskLines` and `factory_notify` show it.
- **The ask changes no decision.** `gates`, `would_merge`, `decide`, `_watched`,
  `person_merges` and the routes do not read it, and nothing may start to. Why: it is a
  model's words, and a sentence must never merge anything or hold it back.
- **Kept part by part, never refused.** Whatever a review writes in `ask`,
  `review_validate` gives no problem. `kept` drops each part that is not well-formed or is
  about a concern not in force, cuts nothing to fit, and the `reviewed` event counts both
  (`points`, `dropped`) and carries no word of it. Core is strict about what is stored, and
  what `kept` returns always passes it. `REVIEW_SCHEMA` gives `ask` its shape and no limit
  (inside it no `required`, `enum`, length, count or `additionalProperties`); the prompt
  names the values and limits and a test ties it to `core.ASK_*`. Never put one into the
  schema. Why: a passed review must not be thrown away, and paid for again, over the
  length of a sentence, and the CLI enforces a limit it is given (measured, below).
- **Every concern in force has a point, the review's own or code's ready-made one.**
  `pull_ask` adds a ready-made point for each concern no kept point is about, and for each
  reason that came after the review (`LATE`). Why: the ask replaced the list of reasons, so
  a reason the review forgot would be seen by nobody. `always_look` holds a review's point
  under "Before you merge" where being wrong is costly, but its words stay the review's.
  What a review's own record can bring is `OUTCOMES`: `escalated`, `not-plain`, `unfinished`,
  `undrawn`, `off-drawing` and `screen-changed`, the last alone (`NOT_A_LOOK`) not always
  something to look at. `outcomes` takes the whole `factory` object, not the reviewed record:
  `undrawn` is read from the row.
- **`withheld` and `tried-to-push` are always code's** (`CODE_SAYS`): `kept` drops a
  review's point about either and counts it, so a stored row that holds one is cleaned too.
  Why: a build chooses how large its diff is, so it can bring `withheld` about and then
  speak to the reviewer in the part that is shown. Beside `withheld`, `unreviewed-end` is
  code's own too (`_kept_point`, from the keys), and a review's point about a flag is always
  a look (`always_look`, from the `door` fact `withheld`): it has not read the whole change.
- **A part of an ask needs a letter or a digit a reader can see** (`_plain`). `isalnum`
  alone is not enough: the Hangul fillers (`BLANK_LETTERS`) are letters to Python and
  blank on a page. Core is left as it is: what `kept` keeps still passes it.
- **The notes a build left are always the first line under "After merging"** (`_after`),
  then the review's lines, so four lines can stand there.
- **A ready-made sentence says only what code knows.** The flag set before the build taught
  it: "touches none of the files that flag watches" reassured about something code had not
  checked, because the check on the finished change compares paths only and a flag may watch
  none (the built-in `data-deletion`). So code's point for such a flag is a `look` that says
  what was compared; the reviewer, who read the change, may make it a `know` (not beside
  `withheld`). The `door` facts carry `edited` (the allowed instruction edits beside the
  flag), and a failed check's reassuring text needs a verification that passed. A pull request that is the operator's
  always says why: with nothing to look at, `standing` is one of `STANDING`'s three
  sentences, else `STANDING_NOTED`, else `STANDING_UNNAMED`; the last also whenever `door`
  is a reason and no such concern is in force (an item put at build by hand). Stated limit:
  for such an item Telegram says "Nothing needs checking." while the ask's closing line says
  only "as far as the factory can tell" and to read the change.
- **A point is shown only while its concern is in force, and `pull_ask` cleans the stored
  ask again.** A row can arrive with a pull, and a failed check can pass.
- **One order, one set of words.** `asks.lines` gives `[kind, text]` pairs; the command
  line indents them and GitHub's text takes its headings from them. `fxAskLines` is the
  same rule written again for the page, and `AskLinesTabTest` runs both, through node, on
  the same asks, the damaged ones included. Change both. The test is skipped without node.
- **No factory word in a sentence the operator reads first** (`FACTORY_WORDS`: door, route,
  hands-off, gate, hold, triage, groom, screened, screen run, stage, class). `screen` alone is
  let through since 0.22.0: it is the product's word for what a user looks at. A test holds
  every ready-made sentence to it. Nothing checks a model's sentences: the voice is asked for
  in the prompt.
  A new sentence goes into `SENTENCES`, not into a surface.
- **What was shown before is one step away, not gone.** GitHub's fold holds the build's summary,
  one line when a mock page guided the look, its choices, the decisions, the assumptions, the
  verification, the review, the flags and the notes, and never the reasons as such. The tab's
  closed detail and `factory prs --full` hold the results, why the factory does not merge it
  itself, the notes, and the choices, decisions, assumptions and what was left out. Those last
  four are `pulls`' `detailSections`: plain text, built with GitHub's sections by one helper
  (`factory_merge._recorded`), as many lines as the ask's `detail` counts. `backlog._ask_lines`
  always names `--full`, also when nothing is counted. The push, the link and the send-back stay
  outside the fold. `fxUI.details` keeps an open detail open over the 30 second refresh.
- **GitHub's text is as old as its last push**, so it leaves out the reasons that come
  later (`factory_merge._ask`) and says "merge" though it is written before the push. Its
  last line says how old it is (`BODY_AGE`).
- **Rows from before have no `ask` and need nothing.** `changed` is then the build's own
  summary and every point is ready-made.
- **What is measured and what is not.** Seen while building: the page in headless Chrome on
  a temporary project (the ask, a closed detail, an open one kept over a refresh, a
  hostile `<img` shown as text), and the isolation test's third walk, where a fake review's
  ask with one bad part reaches the row and the text a fake `gh` is given. Measured on
  2026-12-25 (Claude Code 2.1.327, two real runs on `haiku` in an empty folder): the CLI
  accepts a result schema whose `ask` object has no `additionalProperties: false`, and an
  extra key in it comes through; it enforces a `maxLength`: its structured-output tool
  refused the answer, the model tried again, and the run ended `success` with
  `structured_output` null, which would have cost the review. Not measured: a
  real review writing an ask (how well it keeps to the voice, how many points are
  dropped, whether `changed` is right about the change, whether writing it changes the
  verdicts or the cost); the fold on GitHub; the new Telegram texts on the real service. Stated
  limits: the review can understate a concern outside the always-a-look list; nothing
  checks `changed` against the diff; a ready-made sentence is general; a check that failed
  in quiet hours is named in the tab and by `factory prs`, and on Telegram only counted; a
  reviewer's `look` on a pull request the factory merges alone holds nothing back and is
  read by nobody first (the prompt says so, and asks for `escalate` when a person must
  decide); Telegram's "Nothing needs checking." is said once per state of the record, and a
  concern that comes later is said in the digest (as a count), the tab and `factory prs`; a
  local record in build mode `on` can read "before you push" for one tick, while the tick
  pushes it.

### Questions, review cards and alerts in plain words

- **Where things live.** `factory_asks.py` owns these words too: why a decision waits
  (`WAITS`, `waits`), the decision card and its lines (`decision_card`, `decision_lines`), the
  review card (`CARDS`, `CARD_ORDER`, `CARD_NOTES`, `card`), the alerts (`ALERTS`,
  `STAGE_WORDS`, `alert`, `standing`) and what a review was not shown (`WITHHELD_WORDS`). It
  still imports what "The ask" says and no more, runs no git, opens no file and never raises on
  a row. The questions run and the groom write in the voice (`{voice}`, `stages.voiced`); the
  screen does not, and still writes nothing an operator reads.
- **The words change no decision.** No gate, route, stage, deadline rule, cap or Accept reads
  `detail`, `says`, `notice` or `groom.ask`, with one exception, the next bullet.
- **The door check reads `detail` beside the question** (`factory_decisions._door`). A
  `detail` that is left out is matched against the door words first, and a match makes its
  entry `irreversible` (`_stored_entries`): its decision is one-way, and an entry the screen
  would have assumed becomes a question. It can only find more doors. Why: a question without
  code names no longer holds the word that would have flagged it, and no plainer wording may
  take a door away.
- **Kept part by part, never refused.** `questions_validate` and `groom_validate` report no
  problem for the new fields, whatever they hold. `asks.kept_entry` and `asks.kept_groom` leave
  out what is not well-formed before the row is written, cut nothing, and the
  `questions-listed` and `groomed` events count it (`dropped`). The result schemas give the
  fields a type and no limit (see "The ask" for what the CLI does with a limit). Core is strict
  about what is stored. A row too full for them loses every `detail`, and if that is not
  enough every `says` and `notice`: `_fits` keeps `DETAIL_ROOM` (4 KiB) free for what the
  screen adds, and `_kept_ask` leaves out a groom's `ask` that would leave less than
  `ASK_ROOM` (4 KiB) of the row's bound. Why: a run that
  passes without the three must not fail for them.
- **`detail` travels with the answer.** It is on the decision or the assumption, at the end of
  its line in the brief (` Detail: ...`, inside the factory block, so no hash moves), in the
  build's and the review's input (`decisions.given`, which never holds `says` or `notice`),
  and on a line `Detail: ...` of its own in the pull request's fold, so a section there can
  hold more lines than the ask counts. A question and its answer are joined by
  `asks.joined` (no colon after a question mark). When the screen answered with another
  option than the recommended one, the assumption keeps its `detail` and not its `says` and
  `notice`: they describe the option that was not taken. A disputed
  assumption's `detail` goes onto the decision it becomes; `says` and `notice` do not.
  `factory_precedents` keeps the question and the answer only.
- **An assumption nobody sorted is with the engineering choices, never hidden.** Only one with
  `notice` `user` and a `says` is in "What users will notice". The count is always shown, and
  the tab's fold and `--full` list every one with the number `--assumption` takes.
- **A review card's headline is code's.** The groom's `proposes` and `why` stand under it, and
  only when the headline's reason is the groom's. Why: Accept acts on the verdict, not on a
  model's sentence. Each "If you accept" sentence is what `intake._accept` does for that card:
  change one and read the other. A reason that is not a verdict's own (`groom-report`,
  `groom-pending`, every `triage-` one) goes with `stands` and `revise` only; under another
  verdict there is nothing to accept, because Accept would end the item its sentence says
  goes on.
- **The server says which buttons a review card has.** `asks.card` sends two bools beside
  the words. `offerAccept` is true when `accept` is a sentence; when Accept goes through only
  "Without the suggested changes" (a new name or description on an item that changed since,
  or on a groom record with no basis), where `accept` is null and a note says why; and when
  none of the card's reasons is known to this release, since the server then decides, unless
  the card itself says why Accept is refused. It is false in every case for a closed item and
  for a split or repeat whose flag cannot be passed on.
  `removeOnly` is true for an item already shipped or discarded: no Accept, no "Send back",
  no "Look at it again". `fxReviewCard` reads only those two for a card's buttons and holds
  no list of its own (`CardWordsTabTest`); without a boolean `offerAccept` (an older server)
  it falls back to `accept` being a sentence.
- **A repeat's target is the server's to judge too.** `factory.status` looks it up in the
  backlog it has loaded (`_repeat_target`) and hands it to `asks.card` as `target`: its id,
  name and status, False when the backlog holds none, None when nobody looked. A target that
  is gone or not open (`asks.OPEN_STATUSES`, which a test keeps equal to the accept's) has no
  Accept and the note `target-gone` or `target-closed`; an open one is named in the card's
  key `target`. The page reads nothing of its own list for a card. Why: that list is not
  reloaded by the 30 second refresh, so an item added, shipped or closed from the command
  line gave a false sentence and a wrong button.
- **"If you accept" and its sentence stand above the changes**, right after the headline and
  the groom's two sentences, before the evidence and the scores: the sentence says "The
  changes below". The list of changes is headed "What the factory suggests" when no such
  sentence is shown.
- **One function picks why a decision waits** (`decisions.waits_text`), by the rules of the
  step that settles it at its deadline, and `asks.WAITS` holds the sentences: Telegram's
  `DEADLINE_TEXTS` is six of them. A cause is named only when the row's flag is the one the
  decision names. It runs no door check on the item's text, because the status asks it on
  every refresh of the tab; `factory decisions` runs that check itself (`_decision_card`), as
  it did before. Never promise a default there that `_default_due` or `_takes_defaults` refuses.
  Telegram says `door-plain` where the key is `door` (`factory_notify.decision_text`), so what
  flagged a decision never leaves the computer: it is a matched word and where it was found,
  or a path of the project. Never send `waits_text`'s text there without looking at its key.
  An option's label loses the full stops at its end wherever a sentence puts its own after it
  (`asks.bare_label`, and `dxDeadlineText` likewise).
  Stated limit: Telegram's `deadline_text` sees the decision and not the row, so after a merge
  gave an item a flag its message names the old deadline until the next tick closes the
  decision and replaces the message. No default is applied meanwhile.
- **The card is on every board entry with an open decision or an assumption
  (`questionsAsk`), but it is shown whole only at decide and build.** Elsewhere the tab shows
  the headline and the open decisions, and no assumptions, since nothing goes ahead on them
  there. The headline is sent and has two forms (`asks._open_headline`): "... needs your
  answer before this can be built" at decide only, since a build waits for no answer, and
  "... on this item is still open" anywhere else. An assumption's `index` counts from 0 in
  the stored list; the command line prints and `--assumption` takes `index + 1`.
- **An alert is a sentence and a key, and only the sentence is new.** `asks.standing` lists
  every standing state of a status, and `factory.status` sends it as `alerts`; Telegram's keys,
  what it sends and when are as before. A state of the moment (idle, running, a blackout
  window, waiting for budget, a launcher that is not ticking) is not in `ALERTS`: it depends on
  a clock and keeps its own line. A new standing state goes into `ALERTS`, not into a surface.
  A time in a sentence is in UTC and says so. `hold_facts` is how a hold becomes the facts of
  its sentence. No alert's sentence shows the detail of a `limit`, `api-billing` or `overage`
  hold (`factory resume`, the events and `--json` still do) or the `check` of a stage set
  aside (the state and the events hold it), and `hold_summary` takes `cfg` only because its
  callers pass it. The digest has one short line per parked item, not the sentence. A pause's clauses (`ALERT_CLAUSES`) say how to try again
  before how to leave an item or a job out. `main-behind` says "may be behind" when nothing
  was counted (the record's `by` is None: another branch or a detached HEAD is checked out, a
  fetch failed after a merge, or git could not count).
- **`factory.status` reads the stop once** and takes `stopped`, `stoppedEverywhere` and the
  cards' "once it is running again" from that one reading. Why: a stop set or cleared between
  two readings gave the page "Stopped" with nothing under it, or "Idle" while stopped.
- **What flagged a question is the server's line** (`flaggedBy` on each open question of
  `questionsAsk`, from `asks.FLAGGED_BY`), under "Exact meaning" in the tab. The stored `door`
  can be one of two texts that are no check's name (`decisions.STATED`, `decisions.UNNAMED`);
  `factory_asks` holds them again, because it may not import that module, and a test ties them.
- **A sentence that says a time has passed is never sent as true.** Such a line of the card
  carries `clock`, and the tab words it itself (`dxDeadlineText`) and again as time goes by;
  every other line is shown as sent. Why: the page stays open after the deadline.
- **Some facts of the row stand beside the card's lines.** `factory decisions` adds a
  decision's id and an assumption's number, because `factory decide` takes them. It and
  the tab both add the earlier answer that would settle a decision and where an assumption
  comes from, in the same words (`SuggestedLineTabTest`).
- **`backlog._shown(value, None)` is no cut, not no cleaning.** `--full` prints the lines of
  decisions and assumptions so. Every other text keeps `SHOWN_MAX`.
- **Telegram sends a decision's context at the detail `full` only**, before the question, and
  leaves it out first when the message is too long. It never sends `detail`.
  `decisions.digest` holds neither, so an upgrade sends nothing again. Keep it so.
- **The tests that tie the surfaces run the page's code** through node (`support.run_tab`,
  skipped without node): `DecisionLinesTabTest` (`dxAskLines` and `decision_lines`),
  `SuggestedLineTabTest`, `DeadlineWordingTest` (`dxDeadlineText`, `deadline_text` and
  `waits_text`), `CardWordsTabTest` (the page holds no sentence of `CARDS` and shows what it is
  sent) and `AlertsTabTest`. Change both sides in one commit; never loosen the test.
- **No factory word in a template** (`FACTORY_WORDS`, one tuple, one test). What a record fills
  in (a hold's detail, a parked reason, a door's `matched`) is shown as it is, bounded. Stated
  limit: such a text can hold a factory word or a tool's own error text. A few labels of the
  tab keep theirs too (the stage names on the board, the settled lines "accepted, route ...").
  The note the button "Look at it again" sends still starts "Groom again: ", because it is
  the next groom's input and not an operator's text. The three choices of a card and the Ready
  table's words are the same (a node test).
- **What is measured and what is not.** Seen in headless Chrome on a temporary project
  (2026-12-25): the Decisions tab with open questions, both lists of assumptions and one closed
  part opened, an ordinary review card, one for a repeat of an open item, and a stage set aside
  in the health area. Seen while building: the isolation test's walk, where a
  fake groom's and a fake questions run's words, one bad part in each, reach the row, the
  brief, the cards and the build's input. Not measured: a real run writing them (how well it
  keeps to the voice, how much is dropped, whether `notice` is right), whether a plainer
  question changes how often a decision gets a door or how well a build follows the answer,
  and the new texts on the real Telegram service. Stated limits: nothing checks that a question
  and its `detail` say the same. The review card cannot see a suggested dependency that now
  makes a cycle or names an item since removed, a `done` commit no longer on the branch, a
  split part that is empty outside a planted brief, or a suggestion equal to the row's text
  only once the factory's brief block is left out. Accept refuses the first three clearly and
  writes nothing; in the last the card says the item changed although Accept would go through.
  Nor does it see a brief that names a file since gone (refused with the changes, accepted
  without them), an explicit "The factory merges it" on a flagged item (refused), or an item
  with no route on record ("no route to accept: choose one"). On a row edited by hand or
  arrived with a pull: where the reason and the verdict disagree the card says there is nothing
  to accept although `factory review --accept` can go through, and a `done` or `retire` card
  whose `pending` record lost its status promises a close that does not happen. The last
  fallback of a questions row that is full can be up to 240 bytes larger than the row 0.20.0
  stored (each dropped `detail` that names a flag adds the flag to its entry); the flag is never
  dropped to make it fit. The new texts stay on the row for the item's life, and room is kept
  only when they are written (`DETAIL_ROOM`, `ASK_ROOM`). An assumed entry whose kept `detail`
  names a flag word stays an assumption, while an entry whose `detail` was dropped and named one
  becomes a question only the operator settles: both are intended, so do not "fix" one side.

### The drawing (approved before a build that makes a new screen)

- **Where things live.** `factory_wireframe.py` holds the stage (`wireframe_input`,
  `wireframe_validate`, `wireframe_next`, built with `stage_spec`, so read-only), what reads a
  row (`target`, `approved`, `drawing_waits`, `state`, `item_state`, `operator_notes`,
  `kept_note`, `unapproved`, `dropped`, `where`) and the operator's actions (`approve`,
  `ask_change`, and `ask_mock` of the next section). `factory_stages` loads it at its end; it
  imports neither `factory` nor `factory_intake` at load. The card's words and order are
  `factory_asks.drawing_card` and `drawing_lines`; the prompt is `factory_prompts/wireframe.md`;
  what a drawing may hold is `core.drawing_problems`, which the stage's validator and the row's
  check both ask. The server's route is `POST /api/factory/drawing`, the command `factory
  drawing`.
- **"Drawing" is the reader's word, `wireframe` the code's.** `asks.stage_name` (and
  `fxStageName` in the page) is the one place that turns the stage's name into the word, the
  launcher's commit lines included. The name stays where it is typed (`set-stage`, the config)
  and in the raw event log. No text an operator reads says "wireframe stage".
- **One function decides where an item bound for `build` goes** (`target(obj, cfg)`):
  `wireframe` while drawings are on, triage said `new` and no approved drawing is on the row.
  Every placement made by code asks it. An AST test lists the only functions that may name
  `build`: `factory_build.back`, `factory_merge.send_back`, `factory_merge._apply` (each
  returns an item to a build it had) and `factory_wireframe.approve`. `factory set-stage <id>
  build` is the operator's word and is not redirected; the review then finds the screen
  `undrawn`. Why: more places moved an item to `build` than the design had counted, and one
  that forgot to ask would build a screen nobody saw.
- **Nothing but the operator approves a drawing**, in the tab or on the command line: no tick,
  no default, no Continue, no Telegram button and no field of a run's result.
  `ready_to_leave` is false while a drawing waits, in every mode of questions, and `confirm`
  refuses. An item with a drawing takes no deadline default either (`_takes_defaults`), and
  `waits_text` says so. `approve` moves the item itself: it does not ask `ready_to_leave` and
  writes no `confirmedAt`. Why: an item triage sent straight to a drawing was never screened
  and has nothing to confirm.
- **Every action refuses what the operator did not see** (`_acting`, for `ask_mock` too): a
  changed `since` (`intake.Changed`, 409), a closed item, no drawing, one approved already, an
  item not at decide, a suggestion or a question that comes first, and last a damaged file. The
  commands that `factory drawing` prints carry `--since`, so a pasted approval names the drawing
  it was printed under. The page refuses Approve and a mock page while an unsent change stands in
  the box. The actions take no lock; each caller takes `core.write_lock` once around one call.
- **A drawing is stored only when the answer to it still fits the row** (`ANSWER_ROOM`, 2,560
  bytes below `core.FACTORY_MAX_BYTES`, checked by `wireframe_next`); else the run is a failed
  attempt that says so (`TOO_FULL`). Why: on a row at its bound neither Approve nor Ask for
  changes could be saved. It covers the longest note there is (`core.DRAWING_NOTE_MAX` characters
  of four bytes, the most one takes as JSON): raise it with that limit.
- **What shows or counts a drawing asks `item_state`, not `state`.** It adds `closed`: a
  shipped or discarded item is asked nothing, whatever its row says. The board, `status`'s
  `drawings`, the digest, the alert and the page's `dxCount` agree because of it.
- **When a drawing stops counting.** A groom that ran and a new round of questions clear it
  with its notes. An answer given or changed after it was drawn, or a disputed assumption,
  takes the approval away and sends the item for a new drawing (from `build` only when it was
  approved; at decide once nothing is open and no review waits). `factory._staged` takes the
  approval away at a stage before `build` and keeps the drawing. A send-back to build keeps
  both, and `leave` clears it with the other records. `wireframe-dropped` says
  why: `groomed-again`, `asked-again`, `answer-changed`. The same answer given again (option,
  text and note alike, `_same_answer`) changes nothing.
- **The operator's note on a send-back wins over the drawing** (the maintainer's rule of
  2026-12-25). `kept_note` puts it in `wireframe.later` (the last `core.DRAWING_LATER_MAX`)
  beside an approved drawing, or beside one whose approval was lost when it already holds such
  notes, so the newest is never the one missing. Build and review get the list as
  `operatorNotes`, a redraw gets it among its `notes`, and `approve` clears it: the approval is
  then the newer word. Why not `rework` alone: it holds the latest return only, and the next
  automatic one would lose the note. A row with no room is written without the whole list
  (`notesDropped` in the event), because older notes without the newest would be followed as
  the last word; `operator_notes` then reads the newest from the operator's own return, unless
  that is older than the approval.
- **`stages.wireframe.mode` off hides nothing.** A drawing that waits still waits and both
  answers work (a mock page is refused); an item at `wireframe` stays there, and `factory status`
  and the Factory tab name it with the way on, in one sentence (`paused_text`, sent as
  `drawings.pausedText`; no alert, so nothing on Telegram). A changed answer sends an item for a
  new drawing with the mode off too. With the mode off triage keeps no `screens`, so such a
  project's file keeps its version. There is no `report`: a drawing nobody waits for would be
  paid for and never looked at.
- **The review compares by what its prepare wrote** (the facts' `asksScreens` and `drawn`),
  never by the config of the moment. `screens` is required while the project uses drawings,
  `offDrawing` when an approved drawing was there, and each is not read otherwise: whatever it
  holds, it fails no review and nothing of it is kept. Why: the prompt names both to every
  review, and a paid one must not be lost over an answer nobody asked for. An entry
  names what is missing or different, and what was added: a whole screen the drawing does not
  show is `real`. The result schema gives `offDrawing` no length and no count, and `_off_kept`
  cuts what is over core's limits, the `real` entries kept first: never put a limit into the
  schema, and never refuse the review for one. A `real` entry refuses a `pass` and goes back as
  evidence. Any entry, and `undrawn`, makes the merge a person's, with the stored reason
  `escalated` (its words in `REASON_WORDS` name the case). Why any entry: the operator approved
  something else, and a difference the factory merged alone would be read by nobody.
- **`undrawn` is read from the row** (`asks.undrawn`), wherever a merge or an ask is decided:
  the record's own word, or `screens` `new` with no approved drawing. Why: a row can arrive
  with a pull and lack the word.
- **`NEW` marks parts on a changed screen only** (`_drawn_part`), whatever the record holds: on
  a new screen the tag says it. "What happens" follows the order the parts are drawn in and
  lists no action of a part that is not drawn. A screen with the main area alone is drawn
  without the area's label and frame.
- **On a drawing only this computer's paths are cut** (`factory_git.cut_local_paths`: home
  folders, also behind a volume's name; this account's own home wherever it is, from
  `Path.home()`; temporary roots; the repository's root). An address inside the product
  ("/settings/account") and a file of the repository are shown whole: they are part of what the
  operator approves. Everything else on the board goes through `cut_paths` as before.
- **The page holds no words of a drawing** but its buttons, the field's label and the marks: the
  server sends the card ready-made (`drawingAsk`). It draws boxes with `h()`; a part of a drawing
  is never a control. Its texts on the mock page are the button's, the link's, one subhead and
  one sentence. A card of a wrong shape (`dxDrawable`) is one line that names the command, and
  never empties the tab. A change that was refused is repeated in the message when the item has
  no drawing card to answer any more (`dxRefusedText`). No event, no Telegram message and no
  commit line holds a drawing's text or a note.
- **What is measured and what is not.** Seen while building: the card in headless Chrome on a
  temporary project, wide and narrow, with hostile text, a refused stale approval, a refused
  change whose note is said again, a damaged card as one line, and the health area's line for an
  item that waits while drawings are off; and two walks of the isolation test with fake runs.
  The fourth: a change asked for on the command line, a second drawing, an approval in the tab, a
  build, a small difference that makes the merge the operator's, and a send-back whose note
  reaches the later builds and reviews. The fifth: an item with a question and a new screen, drawn
  after the answer, drawn again after the answer was changed, approved and built. Not measured:
  the drawing prompt and the new review prompt have never run for real, so neither a drawing's
  cost, its length and its quality, nor how often a run goes over a limit of its schema
  (`WIREFRAME_SCHEMA` carries limits, unlike the review's `ask` and `offDrawing`: the CLI
  enforces them and the run can then end with no result), nor how often triage says `new` when it should, nor how
  well a review compares or a build follows a drawing; and the message on the real Telegram
  service. Never write that a build with a drawing is as good as a manual one. Stated limits:
  the review reads code and cannot see a page; an extra screen on an item with an approved
  drawing is caught only when the review lists it in `offDrawing`; an item triaged before the
  switch goes on without a drawing; with drawings off, an item with an unapproved drawing that
  the operator puts back at an earlier stage goes on to `build` when its stages are done (both
  acts are the operator's); a drawing run whose item was moved away and back meanwhile is stored
  as current although an answer changed in between; an answer changed behind a review card, the
  card then cleared by `set-stage ... decide`, leaves the old drawing approvable with no mark that
  an answer changed after it; on a row with no room the notes beside the
  drawing are lost at the next automatic return; on an item whose record is nearly full a change
  asked for can leave no room for the new drawing, and the item then stops with that reason (put
  it back at decide to approve the earlier drawing, or take it out); an address inside the product
  that starts with `/Users/<word>`, `/home/<word>/`, `/root/` or a temporary root is shortened.

### The mock page (only when asked, only the look)

- **Where things live.** `factory_mock.py` holds the check (`checked`), the file (`keep`,
  `read`) and the rule for a run's name (`made_run`). It imports `core` and `factory_store`
  only. `factory_wireframe.py` holds the request (`ask_mock`), the run (`mock_input`,
  `mock_prompt`, `mock_validate`, `mock_next`), what the card says of it (`mock_shown`) and
  `mock_guided`. The words are `factory_asks`' `MOCK_*`; the prompt is
  `factory_prompts/mock.md`; the route is `GET /api/factory/mock?id=<item>`.
- **One stage, two runs.** The item goes to `wireframe` with `wireframe.mock` `{"state":
  "asked", "at": ...}`, and `mock_asked` is how the handler knows which run to make. The row
  then keeps the run's name and the time (`made`), or that it failed (`failed`). Why the state
  on the row: an item that is drawn again also has a drawing on its row at that stage, so
  nothing else tells the two apart. Both runs use the settings of `stages.wireframe`. A result
  of the other kind (`MOCK_CHANGED`) is a failed attempt.
- **A mock page never costs the drawing.** Made or not, the item comes back to `decide` with
  every other key of `wireframe` as it was. The engine's `gaveUp` does it for a run that fails
  for good: a handler's optional answer to "this attempt would park the item". It is asked in
  `_settle` only, for a stage only, and whatever is wrong with its answer (`parked` included)
  parks the item as ever. A stop and a hold count no attempt, so it is not asked; an
  unexplained failure the probe then counts, and the third same hold (`HELD_LIMIT`), are
  attempts like any other. The way back by hand is `factory set-stage <path> <id> decide`,
  which the refusal of an answer and `factory drawing <path> <id>` name.
- **A mock page approves nothing.** `approved`, `drawing_waits`, `ready_to_leave` and `target`
  do not read it, and nothing may start to.
- **It belongs to one drawing.** `redrawn` drops it with the approval wherever a new drawing is
  asked for (a change, a changed answer). `unasked` drops a request or the news of a failure, at
  an approval, in `factory._staged` and when a shipped item is closed (`close_finished`). Use
  these two, never a `pop`.
- **The page that is kept is code's own copy.** `checked` reads the model's page with
  `html.parser` and writes a new one from the lists. Why not only refuse: a browser may read an
  odd page in another way than Python does, and this way it never gets the odd page. An element
  off the list, an `on...` attribute, an address out of the page, an input of an unlisted type
  and an unlisted rule or function in a style refuse the page; any other unlisted attribute is
  left out, and so is a control character written as an entity, before anything is checked. A
  problem never repeats the page: it reaches the row and the events. The prompt prints the lists
  from the module, so add to a list there and nowhere else, and ask first what the element can
  fetch or start. Every pattern reads a page of any shape in one pass (a test bounds the time):
  the editor waits for it.
- **Two locks, and what each holds.** The check refuses a page with a script, a form or an
  address out of the page, and writes the rest again. The policy the route sends
  (`MOCK_POLICY`, with `nosniff`, `no-referrer` and `no-store`) lets a page run no script, send
  no form and fetch nothing, whatever the page holds. It does not hold back a plain link to
  another address that a person presses: only the check does. The page is never put into the
  editor's own page, never in a frame, and the link to it has `noopener noreferrer`.
- **Whether there is a page is one question: `factory_mock.read(...) is not None`.** The
  request, the card, the route, the build and Telegram all ask it, and it checks the page
  again. The file on disk is not trusted, and one that does not pass counts as gone, so a new
  one can be asked for. Never ask whether the file exists.
- **No reader opens a path a row wrote.** `made_run` holds the run's name to the shape of a
  drawing run of this very item; `_opened` follows no link at `runs/` or below it and takes only
  a regular file within the bound. A row can arrive with a pull.
- **The page lives in its run's folder**, git-ignored, for `factory.RUN_DIR_DAYS` (7) days, on
  one computer. Every reader takes "gone" for an ordinary answer: the card offers a new one, the
  route says one sentence (404), the build goes on without it.
- **What the card says** (`mock_shown`). It says "paused" for an item that waits for its mock page
  while drawings are off: the card then gives the way back (`asks.mock_paused`, which status and
  the health area say too), and not "it comes back when it is made". It says "idle" while the
  factory is stopped, switched off (`factory disable`) or under a hold only the operator ends
  (`factory.not_running`, from the status' one reading of the stop and of the state): the card says
  that nobody is making the page, with the same way back (`asks.mock_idle`). "Paused" comes first.
  The ordinary sentence stays under a hold a probe ends, and while this item's own run is still
  going after the factory was switched off, because that ends no run and its result is used
  (another item's run brings no page). The server
  picks the sentence and the page holds no copy; `factory drawing` asks the same function. An
  approved drawing says nothing of a mock page. In the tab a drawing whose page is being made
  stands under "Waiting for a mock page" and is not counted. A change typed there stays in its box
  while the item is away (`dxDrawingLeft`), because the same drawing comes back.
- **Telegram says a drawing once, however often it comes back from its mock page**
  (`_drawings_there` keeps its key), and once that a page is ready or could not be made (the key
  gains the time of the mock). "Ready" is said only from a computer that has the page
  (`has_page`, asked only for a key not said yet, because the answer reads the page). Elsewhere
  the drawing keeps its own key and sentence, so one that was never said is still said.
- **A failed mock run is called one.** `asks.run_name` gives the word of the commit lines
  "mock page failed, will retry" and "mock page failed, back at decide" from the row, so the
  engine knows nothing of the stage's two runs. The other lines name the stage, "drawing".
- **The page goes nowhere but its run's folder, the operator's browser and the build's own
  copy.** Not into the row, an event, a commit, Telegram, the pull request or the review's input. The isolation test's sixth walk looks for its
  words in the backlog, the events, every commit (the pushed branch too), the pull request and the
  review's input; what Telegram says is a fixed sentence.
- **The build reads the page as a file** (`.factory/mock.html`, `mockPage` in its input), never
  as a value of the input: Read cuts a long line. It guides the look and the drawing wins.
  `_mock_not_used` takes the mock off the row when a build was not given it and continues none,
  so `mock_guided` (one line in the closed detail of the pull request on GitHub, and nowhere
  else) speaks only of a page a build was given.
- **No limit in `MOCK_SCHEMA`**: the CLI enforces one and the run can end with no result.
  `PAGE_MAX` is 64 KiB: one answer can hold it and one Read can show it.
- **What is measured and what is not.** Seen while building, in headless Chrome on a temporary
  project with fake runs: the button (held back by a change typed and not sent), the drawing
  under "Waiting for a mock page" with no answer to give, "could not be made" after two refused
  pages, the page in a tab of its own (no script, no opener, its button and its field send
  nothing, a `#` link works), "gone" on the card and the one sentence on the route once the run's
  folder was deleted, and the paused sentence with drawings off. A hostile page served with the
  policy alone ran nothing and made no request, and the same page without the policy did both. The
  isolation test's sixth walk goes from two refused pages to the pull request with fake runs. Not
  measured: the prompt has never run for real, so neither a page's cost, its length and how good it
  looks, nor how often one is refused, nor what a build makes of it; the new messages on the real
  Telegram service; a browser other than Chrome. Stated limits: while the page is made the drawing
  cannot be answered; a harmless page that uses one unlisted element or style costs an attempt; a
  page is gone after about a week and on every other computer; a result that comes back after the
  operator moved the item away and asked for the other kind of run is a failed attempt; nothing
  checks that the page shows what the drawing says, and the operator approves the drawing; on
  Python 3.9 the standard parser itself is slow on tags that do not end (about half a minute for
  64 KiB), which costs one slow check for each attempt, and the page is refused.

### The weekly note (it tells, and does nothing)

- **Where things live.** `factory_note.py` holds the signs and the figures (`cases`, `chances`,
  `signs`, `figures`, `period`: pure, with the clock given), the file
  (`<backlog dir>/factory/note.json`: `load` for a reader, `_open` and `_save` for a writer), the
  job (`JOBS["note"]`, registered when `factory_stages` loads the module at its end), what is
  shown (`shown`) and the operator's acts (`ask`, `add`, `dismiss`). Every sentence is in
  `factory_asks` (`NOTE`, `SIGNS`, `YOURS`, `sign_words`, `sign_line`, `week_lines`). The prompt is
  `factory_prompts/note.md`, the route `POST /api/factory/note`, the command `factory note`. The
  module imports neither `factory.py` nor `factory_jobs.py`.
- **It only tells.** No gate, route, selection or stage reads the note, a sign or a suggestion, and
  nothing may start to. Only the operator's press adds an item. Why: the maintainer's first
  choice. It took the place of the umbrella spec's auditor, which could step in.
- **The day's work never waits for it: the job is `apart`** (`factory_jobs.is_apart`).
  `day_settled` leaves such a job out; the tick asks it after the day's selection and before the
  items; and when a hold, a blackout window or the budget refuses its run, `_admit` sets it aside
  and chooses again, so an item still runs, or the item's own refusal is the tick's. A job that is
  not apart behaves as before in every point. `due` of a job apart is asked on every tick until it
  gave up today, also after it succeeded, so it must stay cheap, and why it is not due is recorded
  nowhere. Once the job's work is recorded, `due` must give a reason. Why: it goes ahead of the
  items, so one that stayed due would take every tick's run from them. A hold its runs keep
  raising is bounded as any job's (`HELD_LIMIT`, `job:note`).
- **A look that finds nothing starts no run** (the job's `shortcut`, `settle_in_code`). It writes
  that code looked and says nothing. When the operator asked, it writes a note that says so in
  code's words. A shortcut is asked before the hold and the budget checks, starts no run and takes
  the write lock itself, once. One that raises is a failed attempt of the job. The note's own also
  finds out there that its file cannot be opened: that is a failed attempt before any run, never a
  paid run whose note cannot be stored.
- **A look costs at most `maxAttempts` runs, then the note waits for next Monday or for the
  operator.** `maxBudgetUsd` (2 dollars) is for one run, so one note costs at most 4 dollars with
  the settings as they come. Two things hold it. When the job uses up its tries the engine calls its
  `gaveUp` (`factory_jobs.give_up`, from every place that writes `job-gave-up`: with no lock held and
  before the state is saved; what it raises goes onto that event's error and ends nothing), and the
  note's (`_give_up`) records the week as looked at, drops the request and sets `gaveUp` in the
  file. And the shortcut counts the note's failed runs in the log (`_failed_runs`: since the request,
  or since Monday six o'clock), because the engine counts per UTC day and midnight can fall between
  two tries. Why: the engine alone tried again every day, which was up to 14 paid runs a week. A run
  that was stopped, interrupted or held is no try. A file that cannot be opened records nothing, so
  that look, which is free, is tried again every day.
- **Code counts, the model writes.** `cases`' docstring is the table of every kind counted, its
  event and its cause; `comparable` takes out what varies in an error (quoted words, paths, ids,
  numbers, the field's name) so that one trouble has one cause. A sign is a kind and a cause, its
  key a hash of both. Change `comparable` or a cause's text and every stored act stops matching its
  sign, so what the operator turned down comes back: do it only for a reason, and say so in the
  release notes. No number in a suggestion is the model's: the line under it is `sign_line`.
- **A sentence says only what the code knows.** The figures count different items for what went
  back or was given up on, not events. The cost is "all of it" for the one part there is, or "the
  largest part", never "most"; with a run of a model whose cost the log does not hold
  (`costUnknown`: its event has a `model` and a `capUsd` and no cost) it is "at least $X" and no
  part is named. A figure that cannot be read is not spoken of, so `week_lines` gives two lines,
  one or none, and every caller takes that. A count that is no whole number of at least 1 drops its
  suggestion (`_is_times`). Test events are built by the real emitter or `events.append`, which
  leaves out a field that is None: a hand-written event proved a rule the log never holds.
- **What waited longest is counted from when it became the operator's** (`_waited`). A pull request's
  wait begins at the `reviewed` with a `why` or the `pr-updated` that made it theirs, and, while
  merge is not `on`, when it came to merge. It ends with their merge or send-back, with a parking
  or a leave, and is dropped when the pull request is the factory's again. With merge `on`, one
  whose beginning the log does not hold is left out.
- **The sign `chance` errs on the side of silence** (`chances`), because it argues for less
  oversight: `CHANCE_LEAST` (10) pull requests of one class in a row that the operator merged as they
  were. For each class known of the item the row ends when it went back to be built again, was put
  at a stage before `merge` or sent back after a passing review, or was opened again after it was
  done (`reopened`; such an item never counts later either), was changed by someone else
  (`NOT_AS_IT_WAS`) or merged at another commit than the record's (`otherCommit` on `pr-merged`),
  was closed, marked as shipped by hand, discarded, removed or left without a merge, or has a
  passing review, no merge and no row any more (deleted by hand, which no event says).
  A new way for an item to leave the factory has to end the row too.
- **Answering the factory's own question is no disagreement.** A send-back of a card with nothing
  to accept (`NOTHING_TO_ACCEPT`: every reason of `asks.CARDS` with no `accept` sentence) is not
  counted, neither as a sign nor in the figures. `review-settled` of a send-back holds the card's
  `reason` for it; an event from before that is judged by the `build-blocked` in front of it.
- **A trouble that has not come back since the plugin was updated is marked (`since`), never hidden
  by code.** The tick writes `plugin-updated` (`from`, `to`) when `store.plugin_version()` is not
  `state["plugin"]`; the first sight of a version writes none. `_since` needs `TRIES_LEAST` (5)
  tries after the first update that follows the last case, counted by kind (`_tries`: ok runs of the
  same steps, `reviewed`, `built`). Such a sign comes after the others, `sign_line` says it, and the
  prompt tells the run to leave it out unless its cause is still in the repository. Why: two of the
  first real note's suggestions were about what 0.23.1 had already ended. Why not hide it: releases
  can come several a day, so an update alone proves nothing, and the sentence says "an update may
  have fixed it" because the first one is often not the one that did. Unseen: a real note with the
  mark.
- **`escalated` beside `withheld`** counts as a reason the pull request came to the operator only
  when the review's event names another cause (`offDrawing`, `undrawn`, `notPlain`, `unfinished`, or
  the verdict `escalate`). Alone it is the sign `unseen` said twice.
- **A kind that the log does not hold is not guessed.** Six facts were added to events in 0.24.0:
  `verified.failed`, `reviewed.why`, `reviewed.classes`, `decision-settled.disputed`,
  `review-settled.reason` and `pr-merged.otherCommit`. Drop one and a count goes silent, or wrong,
  with no error. A pause of the factory, a commit git refused, a stage set aside and a job that gave
  up are not counted: each has its own alert or line.
- **`YOURS` has words for every reason of `core.PR_REASONS` but `mode` and `noticed`**, and a test
  holds it: no change of the project or its settings makes those two go away. The
  reasons of `RULES` count only while merge is `on`: with it off every pull request is the
  operator's anyway.
- **Kept part by part, never refused** (`kept`), as an ask is. `_validate` refuses only a result
  with no list. A suggestion is dropped when it is about no sign that was given, about one that is
  taken, or says nothing to do; a missing `keeps` becomes the sign's own sentence; one about the
  project without a name and a description can be copied and not added. `NOTE_SCHEMA` has no limit
  and no required field inside a suggestion (see "The ask" for what the CLI does with one).
  `finish` takes the signs from the run's `input.json`, never counts again.
- **An act is written before the backlog is saved** (`add`), with the new item's id and
  `createdAt`, and it counts only while the backlog holds that very item (`added_item`). So a crash
  between the two writes leaves an act that means nothing, and pressing twice adds one item. Each
  act names the note's `at` and gets `intake.Changed` (409) when another note came, or when there
  is none any more; the two have a sentence each. The item's dates have the shape `core.now_iso`
  writes, never `Z`: Python 3.9 cannot read that back, and the day the item shipped is read from
  them.
- **What an act does to a sign:** dismissed, quiet until a period holds twice the count it was
  dismissed at; added, quiet while the item is open, and after it shipped only cases of later days
  count; its item discarded, as dismissed; its item deleted, as if nothing was done. The count
  (`_still`) and what a card shows (`_standing`) ask one rule (`_holds`), whichever note the act was
  made on.
  Why: an act pressed while the next note is being written must hold in that note.
- **The Monday is this computer's** (`_monday`, `MONDAY_HOUR`), unlike a job's day, which is UTC.
  `week` is the Monday whose look was done or given up; a week that went by is not made up for. One
  up to 7 days ahead counts as done and is never written over by an earlier one (`_week_done`): a
  clock or a time zone that moves back over Monday would pay for the same days twice. Switched on
  after a week's Monday, the first look is the next Monday's. A request older than `ASKED_DAYS` (7)
  is as if never made (`_asked`).
- **The file is git-ignored and may be lost** (`note.json` in `GITIGNORE`). It stops nothing but the
  note, and two kinds of damage are told apart. One that is not JSON: a reader shows a sentence, and
  a writer sets it aside (`note.json.<stamp>.bad`) and starts again, without the acts. One that
  cannot be opened (its permissions, a folder in its place): nothing writes over it, no run is paid
  for, every act is refused, "Write one now" is not offered, and the sentence names the file and
  what to do. It is written only inside `core.write_lock`, because the tick, the editor and the
  command line all write it.
- **The panel says a result once** (`fxNotePanel`). A success is in the card or over the note, with
  no band on top; a refusal is a band that is scrolled into view and has a Dismiss button
  (`fxUI.weekly`). A press disables the panel's own buttons and the tab is drawn again only on the
  answer; the line that says a success has `role="status"`, and the focus goes to it or to the
  panel's heading. `fxNoteView` is the pure half: every sentence, and which buttons a suggestion
  has, is the server's. `.fx-ask` breaks a long word (`overflow-wrap: anywhere`), in a pull
  request's ask and on a drawing's card too.
- **Doctor's `stages` line says `weekly note off`**, not `note off`: `note` is that line's word for
  a remark. Telegram's alert has the key `note:<at>`: once per note, one fixed sentence, nothing of
  the note at either detail.
- **What is measured and what is not.** The signs were tried while planning on the events of a first
  real project, and `RealRecordTest` keeps their shapes: the review that was not shown a line, and
  the runs lost to a code fence, are two of them, the second with its cost. Seen in headless Chrome
  on a temporary project, at 1280 and 400 pixels: five suggestions in two groups, Add with its link,
  Not worth it, Copy (through a replaced clipboard function, not the real one), Write one now, a
  page that was out of date, the panel switched off, before the first note and after a quiet Monday,
  and a hostile sentence shown as text. The isolation test's walk of the note goes from four failed
  runs, two of each of two kinds, to a quiet second Monday with fake runs. Not measured: the prompt
  has never run for real, so neither a note's cost nor how good its advice is; whether `comparable`
  groups the errors of a longer record well; the message on the real Telegram service; a note under
  the launchd job; the panel in the light theme or a browser other than Chrome. Stated limits: one
  cause worded in two ways is two signs; what the factory did not record is in no note; `chance`
  reads 90 days of the log, the compressed months too (`events.span(packed=True)`), and less when
  `log.deleteAfterMonths` is below 5; after a hard delete of the highest id its `BL-NNN` is given out
  again, and the two items' events are read as one; a tick that dies between writing `note.json` and
  saving the state loses the `note-written` event (the note is there, and no second run is paid for);
  a request made while the last failing run is going is dropped with it (the panel says that the try
  failed and offers the button); "tomorrow" in a sentence about today's tries is the next UTC day;
  a suggestion that was turned down can still be added from the command line; a hold that the note's own run raises pauses the
  whole factory, as any run's does; "Open BL-NNN" of an item added from the command line while the
  page is open finds it only after a reload.

### Noticed work (what a run came across becomes a backlog item)

- **Where things live.** `factory_noticed.py` holds what is kept of a run (`kept`, `look`, `onto`),
  the step that adds items (`settle`) and what marks such an item (`origin`, `proposed`,
  `untouched`, `inherited`). It imports `core` and `factory_store` only at load. The words are
  `factory_asks.NOTICED`, the prompt text `factory_prompts/noticed.md`, the page's half
  `noticedView`.
- **No run writes the backlog.** The run hands over entries, code checks them, the row keeps them,
  and one save of the tick adds the items and marks the entries. So a crash loses nothing and adds
  nothing twice. Why only once the item has shipped: before that the operator may send it back or
  close it, and an entry can be about code that then never reaches `main`.
- **An entry never costs a run.** `build_validate` and `review_validate` report no problem for
  `noticed`, whatever it holds and whether or not it was asked for. `look` runs at the end of a
  validate that passed (git may be asked there), catches everything, and writes `noticed.json` into
  the run's folder; `onto` reads it in `next` and drops entries from the end when the row has less
  than `ROOM` left. `noticed.SCHEMA` holds no limit and no required part (see "The ask" for what the
  CLI does with one). Never put a rule for an entry into a validator.
- **Everything reads `store.noticed_on(cfg)`**: the switch is `on` and build is not `off`. With it
  off the schema is the module's own object, the input has no `backlogItems` and every prompt is
  that of 0.24.0 byte for byte (the kept copies in `tests/fixtures/` hold it). A prompt's
  `{noticed}` lines and the parts of its section in `noticed.md` must be the same number.
- **`settle` is a step of its own, right after the merge step**, because an item ships in four ways
  and one place serves them all. An entry is tried once: added (`item`) or passed over (`skipped`:
  `repeat`, `per-item`, `open-limit`, `refused`). A name counts as taken when an open or a discarded
  item has it (`name_key`: no case, no spacing), not when a shipped one does.
- **`origin` is what is different about such an item, and it stays for good.** Four places read it:
  the selection (`_order`: the operator's items first at one priority), the groom (`_drops`), the
  merge gates (`noticed`) and a split (its parts inherit it). The gate reads the item and not a
  record, so no route, Accept or re-groom takes it away. Why a gate at all: nobody had read the
  item's text before it was built, so without it a model's own idea could reach `main` with no
  person in between.
- **The groom discards such an item itself, with no card, in one case only** (`_drops`): mode `on`,
  the verdict `retire` or `merge`, a text nobody changed (`origin.text` is a hash of name and
  description without the factory's brief), no item that depends on it, and never a second time
  (`DROPPED_NOTE` in its notes: the operator opened it again and wants it). This is the maintainer's
  exception to "a retire always waits for the operator". Do not widen it to other items.
- **GitHub gets a count and never a text.** `_after` says how many things were noticed;
  `merge._ask` takes the count out of the fold's summary, and only `detail_sections` (the tab and
  `factory prs --full`) lists them. Why: a pull request can be public and an entry can describe a
  weakness nobody has fixed. The prompts tell a run to say nothing of an entry in its other fields,
  because those do reach the pull request: code cannot check that (a stated limit). Telegram's `full` digest names an added or dropped item, as it names
  any item. Stated limit: an added item is in the backlog file, which is committed.
- **A later run answers for what earlier runs of its kind left** (`before`, `_answered`). A rebuild
  gets the unsettled entries of earlier builds as `noticedBefore`, a second review those of earlier
  reviews, and a list in its result takes their place (`replaced` in the event). Why: a rebuild may
  have fixed one since, and the item would ask for work that is done. A result without a list
  replaces nothing, and neither does a build that ended blocked.
- **What was noticed never costs another run's result either.** When core refuses a row that holds
  unsettled entries, `factory._settle` tries once more without them (`shed`). Stated limit: the
  drawing's own check of the room left for an answer (`ANSWER_ROOM`) counts them.
- **Somebody's ruling ends the groom's right to drop.** `_drops` is false for an item that was sent
  back (`concern`) or whose card the operator accepted (`confirmedBy`, `confirmedAt`), and a part of
  a split the operator accepted is never `untouched` (`ACCEPTED` stands in place of the hash). A
  dropped item keeps its groom record's `pending`, because that groom is reused once the item is
  open again and its card must have something to accept.
- **No surface offers "The factory merges it" for such an item.** The board entry says
  `factoryProposed`; the tab leaves the choice out, `_accept` refuses `hands-off` by hand and takes
  `operator-merges` for a proposed one. The gate would hold it anyway: the choice was a promise that
  nothing kept.
- **`merge.GATES` is cut at `review` by name, not by a number.** A new reason among the gates once
  pushed `review` out of the list.
- **What is measured and what is not.** Seen while building: the drawer of both items, the pull
  request's detail and the health line in headless Chrome, at 1280 and 400 pixels, with a hostile
  name shown as text; and the isolation test's first walk, where a build and a review with fake runs
  each notice one good and one bad thing, and two items appear in the tick that sees the merge; and
  a walk of its own, where one added item is dropped by its groom, put back and accepted, and another
  is built and waits for the operator with merging on and every other gate passed. Not
  measured: a real run writing entries (how many, how good, how often two say the same in other
  words), whether asking for them changes a build's cost or a review's verdict, and the digest's new
  lines on the real Telegram service. Stated limits: what is passed over for a limit is not tried
  again; an item that never ships brings nothing; code checks an entry's shape and files, never
  whether it is true.

### Your steps (what only the operator can do)

- **Where things live.** `factory_steps.py` holds what an item says (`open_steps`, `due`, `holds`,
  `held`), what is kept of a groom (`kept`), the operator's acts (`add`, `close`), the tick's step
  (`settle`) and the list (`listed`, `waits`). It imports `core` and `factory_store` only at load.
  The words are `factory_asks.STEPS`, the prompt text `factory_prompts/your_steps.md` (at the lines
  `{your steps}`), the page's half `stepsView` and `stepPrompt`, the route `POST /api/step`, the
  commands `step` and `steps`.
- **`yourSteps` is a key of the item, not of its factory record.** So it works for an item no
  factory has seen, and it outlives a leave and a re-groom. A step is closed, never deleted: that is
  how code knows not to add the same one again. Its number is never used again on that item.
- **Two places hold a build: `_next_item` leaves out an item that is `held`, and `_begin` asks again
  after the prepare,** which takes minutes in which a step can be added. Once the work folder is there
  `add` refuses a `before`, so nothing slips in later. An open `all` holds too. Every way to `build`
  stays as it was (`factory_wireframe.target`, `set-stage`, an approved drawing), and the item waits
  at `build`. Never add a lock on the ways there. A list nobody can read holds too.
- **A held item takes no place** (`intake._counted`): a check on a live site can take weeks.
- **Only the operator closes a step,** on the page or the command line. No run, no deadline, no
  Telegram button, and no field of a result. The page sends the step's number and its words, and
  other words are a 409.
- **`settle` is a step of the tick,** right after the noticed work. An `all` takes its item out
  unless a build of it has started, with the switch off too. The review's lines under "After
  merging" of every shipped row at `done` become steps, once: by their words (`text_key`), and only
  while there is room for ten.
- **A groom's bad entry never costs the run** (`kept`), and its schema part (`SCHEMA`) holds no limit
  (see "The ask" for what the CLI does with one). With `stages.groom.yourSteps` `off` the schema is
  the module's own object and every prompt is that of 0.25.0. A run's input holds `yourSteps` only
  when the item has some; the groom's leaves out those that wait on its own last card, because its
  record replaces them (`given(waiting=False)`).
- **Nothing drops a step in silence.** Accept without the changes adds the steps where the changes are
  refused; a merge with one that does not fit is refused (`carried`); a full row counts them in
  `stepsDropped`.
- **A step's words go to the backlog file, the page, the command line, the runs, and Telegram at the
  detail `full` only.** Never into an event or a commit line. The pull request lists those for after
  merging, never one for before the build or a note.
- **`stepPrompt` is pasted into a session that can do much more than a factory run,** and a model may
  have written the step. So each text is one quoted line with no quotation mark, line break or unseen
  character, and the prompt calls the texts notes. Keep it equal to the spec's, word for word: a
  node test compares them.
- **What is measured and what is not.** Seen in headless Chrome on a temporary project, at 1280 and
  400 pixels: the marks, the filter, the drawer, the Factory list, a refused clipboard, a step that
  changed meanwhile, a typed note kept over a refresh, a hostile text shown as text. A walk of the
  isolation test goes from a groom that finds two steps to a shipped item with two left, with fake
  runs. Not measured: a real groom naming steps, a real session started from the prompt, and the
  message on the real Telegram service. Stated limits: a step a run misses is not shown, one too many
  holds the item until it is closed, and nothing checks that a step was done.

### Merging by risk and settling (a project with less, or nothing, for the operator to do)

- **Where things live.** `factory_risk.py` holds the rating: what is kept of the review's `risk`
  (`kept`), what raises it (`raised`), the level that counts (`rated`), the limit (`over`),
  `chose_to_merge`, and the schema and prompt parts. `factory_deploy.py` holds what a push to the
  main branch started (`cleaned`, `judge`, `after`, `go_on`). `factory_settle.py` holds the step of
  the tick that rules on review cards. The prompt texts are `factory_prompts/risk.md` (at `{risk}`)
  and `settles.md`. The readers of the settings are `store.merge_level` and
  `store.factory_settles`: ask those, never the config. All three modules import no `factory.py`
  at load.
- **With both settings as they ship, nothing is different:** `merge.upTo` `kinds` and
  `decisions.settledBy` `operator`. The schemas are the modules' own objects, the prompts 0.27.1's
  byte for byte, the gates `_gates_by_kind`, no run list is read. The one thing that is written
  either way is `triage.chosen`.
- **The model rates, code raises and compares.** `reviewed.risk` never costs a review: a rating that
  is missing or malformed is no problem in `review_validate`, and counts as high. A changed file
  that matches a door's `paths` always raises it. A flag that rests on a word or on a one-way
  decision is cleared only by `cleared` from a reviewer who was shown the whole change. Never let a
  text a model wrote lower what a file raised.
- **By risk, the kind, the size, changed tests and the origin gate nothing** (`_gates_by_risk`): they
  are facts the review is told. `escalated`, `verify`, `review` and the route the operator chose do.
- **`chosen` says whose word a route is.** An Accept that names no route writes false, so where the
  factory merges by risk only a route the operator picked keeps the merge with them. The page sends
  a route only when it differs from the one that was preselected (`card.route.selected`): compare
  with nothing else, or every untouched card becomes the operator's own word. By risk the card calls
  the two merge routes "By its risk, once it is built" and "You merge it" (`mergeBy` on the board
  entry).
- **A base that moved on goes back by itself, by risk only** (`base-moved-on`, `rework.conflicts`,
  at most `core.CONFLICTS_MAX`). It is replayed, verified again on the new base, and its review is
  kept (`carried`) only when the same files hold the same objects on both sides. Never compare patch
  texts for that.
- **One change goes out at a time.** `_may_merge` allows one merge a step, and none while a run of a
  push to `git.branch` is going on or stands failed. What the runs mean is written once a step
  (`_Step.settle_deploy`): before a new merge takes the place of the one that is watched, else at
  the step's end. Why: a merge asked in the step that read the last release as finished lost that
  release's `deployed` event (found by the isolation walk). A project whose push starts nothing is
  not held up: no run within `START_MINUTES` (5) of a merge is no release, though one that appears
  within `LATE_MINUTES` (60) is still told as that merge's. GitHub that cannot be read merges nothing.
  A merge that only waits its turn is no clean reading: it must not `_forget` the item's failed tries.
- **A failed release stops merging, not building, and nothing is reverted.** It ends with a later
  successful run of that workflow, or with `go_on`, which passes over those run ids and no others.
  Two lists, on purpose: `ignored` holds failed runs and `waived` unfinished ones, and a run leaves
  its list when it is no longer that, so an endless run that fails after all, or one started again
  that fails again, is news. `failing` remembers a failed run once fifty newer ones hide it. While a
  tick holds its lock the word waits in `go-on.json` (git-ignored) for the next merge step
  (`take_word`).
- **The factory settles through the operator's own functions**: `decisions.answer`'s records with
  `by` `factory`, and `intake.review(..., by="factory")`, so every refusal there holds. Never write a
  second way to split, merge or retire.
- **One further look for an item** (`retried`), then parked with its alert. A new way for the step to
  send an item back must count there, or the item goes round for ever. The operator's own send-back
  and `set-stage` end the count.
- **It keeps its hands off** a stage in `report`, an item put at decide by hand, an item with a
  drawing, the operator's steps, and an item that was dropped once and opened again (`CLOSED_NOTE`,
  `DROPPED_NOTE` in its notes; `_drops` reads both too). It drops no item another open one depends
  on, and drops or merges none the operator wrote a step on. One more look clears the build's
  records, the answers and the drawing, so a row that holds the operator's own word (`_their_word`)
  keeps its card. A verdict on a text that changed since (`groom.basis.item`) is not carried out: an
  Accept by the operator checks that for a split only, because they see the item as it is.
- **The factory's rulings are no evidence.** They write no precedent, are left out of the shares and
  of the weekly note's cases, and `_drops` does not take them for the operator's ruling.
- **"Make this project hands-free"** is `factory_settings.HANDS_FREE`: the page fills in the server's
  list and holds none of it. It never switches the factory itself on. A new stage with a mode is in
  it by itself.
- **What is measured and what is not.** Seen while building, with fake runs: two walks of the
  isolation test against `LIVING_GH`, a stand-in that keeps pull requests and runs and really merges
  into the bare remote (it refuses a branch that is not on top of main); and the page in headless
  Chrome, at 1280 and 400 pixels (the levels, the button and its form, "Go on merging", an answer of
  the factory's). Not measured: a real review giving a rating, so how good the ratings are is
  unknown; what asking for one does to a review's cost or verdict; `gh run list` from the job (its
  fields were answered by gh 2.89.0 for a public repository, from a terminal, on 2026-12-29); a real release; the new texts on the real Telegram service. Never write
  that the ratings are reliable. Stated limits: the line between medium and high is a model's
  judgement; a workflow that only tests counts as a release; a workflow started by another one
  (`workflow_run`) is not a push's run and is not seen; a release that ends well can leave a
  broken product; what the factory dropped, split or combined is undone only by hand.

### Manual only (an item the factory never builds)

- **`manualOnly` is a key of the item, and its only value is `true`.** Ask `core.is_manual`, which
  goes by the key alone: in doubt the factory keeps off. No run's result has a field for it, and no
  skill sets it on its own judgement.
- **It is not a step `all`** (`factory_steps`): that says nothing in the repository changes. Do not
  merge the two.
- **An open item never has both the flag and a factory record.** Whoever sets the flag calls
  `intake.hand_over` before the save and `intake.handed_over` after it, inside one
  `core.write_lock`. A git pull can still bring both, so `intake.settle_manual` is the first step of
  the tick, before the merge step. A new way to edit an item has to call the pair too.
- **`_begin` asks again after the prepare**, as for a step of the operator's.
- **The merge step reads the row again right before `gh pr merge`** (`_still_here`), because the
  remote is asked in between and the operator was told that the item is theirs. Stated limit: an
  edit that comes after that reading is not caught.
- **`intake.review` only removes a marked item.** Accept and send-back are refused: a split accepted
  on one would make parts without the flag.
- **Remove sets the flag** and writes nothing to the config. `stages.select.exclude` is still read.
- **The page sends `manualOnly` only when the tick changed** (`manualView(...).change`): a form open
  since before a Remove would otherwise clear it.
- A shipped or discarded item keeps its factory record. Auto-prioritize ranks a manual item as any
  other, on purpose.

### The settings tab (a form for `config.json`)

- **Where things live.** `factory_settings.py` holds every setting's name, help, control and
  limits (`GROUPS`, `MASTER`), what the tab is sent (`shown`) and the save (`apply`). The page
  holds no setting's name, help or limit: `FS_CONTROLS` draws one of a few kinds of control. The
  routes are `GET` and `POST /api/factory/settings`. The rules stay in
  `factory_store.validate_config`; the tab's limits only say a mistake sooner.
- **A new config key needs an entry here** (only `version` has none): a test walks
  `DEFAULT_CONFIG` and fails for a key nobody placed, and others hold every limit and choice to
  the validator's. A help sentence says only what
  the code does, in the voice of `factory_prompts/voice.md`, with none of `FACTORY_WORDS`:
  read the code that uses the key before writing one.
- **A save sends `{path, was, to}` for what changed, all or none.** A value that is neither its
  `was` nor its `to` in the file is `Moved` (409, with the settings as they are now), and
  problems come back beside the setting they are about (`Refused`, 400). Never send the whole
  config: the old box did, and undid what the command line had changed meanwhile. The caller takes
  `core.write_lock` once around `apply`, which takes none.
- **Unsaved values live in `fsUI.draft`, and nothing redraws a control while one is typed in.**
  `fsSync` updates the marks, the list and the bar. A load is skipped while there is a draft, and
  an answer from before a save is dropped (`gen`).
- **`merge.auto` follows `merge.classes`**: a kind that is renamed or deleted is renamed or
  deleted among the ticked ones, in the same save, and "Take the other" on either drops both
  (`fsPartner`). A ticked name that is no kind any more is still drawn, or nobody could untick it.
- **A conflict is merged part by part first** (`fsMerge`), so "Keep mine" undoes nothing the
  operator did not touch; `fsDiffers` says the rest in words. A 400 carries the settings too.
  Whatever the page takes from the server drops the changes that equal it (`fsPrune`).
- **Ask for a key of a value with `hasOwnProperty`, never `in` or a bare index**: a kind of change
  may be called `constructor`.
- **A subject of "Changes that need your eye" that equals the built-in one is not stored**, so a
  later release's better list still reaches the project.

## `gitsync.py`: commit by explicit path, only ever

`serve` commits the editor's own writes (15 s after the last one, and on shutdown). The
user works on `main` alongside coding sessions, so the one rule that must never break:

- `git add -- <untracked owned paths>` then `git commit -m … -- <owned changed paths>`.
  **Never** `git add -A`, `git add .` or `commit -a`; never push; never `--no-verify`.
- `IsolationTest.test_only_owned_files_are_committed` proves another session's staged,
  unstaged and untracked files survive untouched. If it fails, stop and fix it first.
- The owned set is `prioritize.owned_paths()`. A new file the editor writes must be added
  there, or it will sit uncommitted (or, if written elsewhere, be nobody's).
- Every server route that writes calls `_note(line)` after the write succeeds. A new
  write route without it produces edits that never get committed.
- The server's write lock **is** `committer.lock`; `flush()` takes it. Never call
  `flush()` while holding it.
- `build_message`: one line is the subject; several are "N edits in the editor", unless
  every one begins `factory: ` (the launcher's `_commit` uses the same committer): then
  "factory: N changes".
