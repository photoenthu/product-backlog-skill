# CLAUDE.md — product-backlog-skill

## Git workflow: solo developer, work directly on `main`

Single maintainer. **No feature branches, no PRs.** Commit straight to `main` and push.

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
- **Tabs are `#view-backlog` / `#view-prioritize`**, switched by `setView()` and mirrored
  in `location.hash` (`#prioritize`). The other pure helpers with sentinels
  (`prioritizePrompt`, `proposalDecisions`, `projectedDistribution`) follow the same
  self-contained rule as `applyFilters()` and are extracted by `editor_prompts.test.mjs`.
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
  states (empty, half-installed with an edited copy, complete) before releasing it.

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

`backlog.py`'s `__version__` is the CLI's own interface version (`1.2`), separate from the
plugin version. Bump it when a subcommand or flag is added; `SKILL.md`, `README.md` and
`test_version_flag` all quote it.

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
`docs/superpowers/specs/2026-12-15-factory-governor-design.md`); real stages arrive with
sub-projects 3 to 6.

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
  blocks the queue behind it.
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
  naming the path.
- **`core.write_lock` is an addition, never a new way to fail.** If the backlog's directory
  is missing or cannot be locked it runs the block unlocked (and creates nothing). The
  server reads every request body before entering `writing()`, so a stalled client cannot
  hold the cross-process lock against the CLI and the launcher.
- **`lastOutcome: "error"` is what makes a failing launcher visible.** `factory.tick`
  records it when a tick fails after loading its config and state (a config that cannot be
  loaded and a missing backlog are reported by `factory status` and by the tick's one
  `error:` line instead); `factory status` and the tab's `factoryHealth` read it.
  Anything that catches a tick's exception must still record it, or status goes back to
  saying "idle" while every tick fails.
- **Stop and resume do not take the write lock** (server routes and CLI). `factory.stop`
  can wait `KILL_GRACE_SECONDS` for a run to end, and neither writes the backlog. `resume`
  takes the tick lock (briefly, and only when a hold needs clearing), because the hold is in
  `state.json`, which a running tick writes back.
- **`factory.SKIP_STAGES` (`decide`, `done`, `parked`) are never run**, whatever handlers
  exist. An item waiting on the operator must not be picked up by a handler by mistake.
- **One run at a time across the machine** (`factory_machine.py`). A slot is taken while
  its `flock` is held by a tick OR the run noted on it (pid and session id, checked with
  `_is_the_run`) is still alive, so a tick that is killed does not free the slot under its
  own orphaned run. It is the last admission check, so a factory its own checks would
  refuse never takes a place in the queue. The queue lock is never waited on for long
  (`QueueBusy`), and only `BlockingIOError` means "taken". Do not replace any of this with
  staggered launchd start times: a run outlasts any offset.
- **A test that ticks sets `BACKLOG_FACTORY_MACHINE_DIR`** to a temporary directory. The
  maintainer's real factories run on this computer; a test that used the real folder
  would wait behind them, or hold them up.
- **A recorded pid is never trusted by itself** (`_is_the_run`, `_kill_run`). Before a
  signal is sent, the process must be its own group's leader and carry the run's
  `--session-id` on its command line. A stale pid may belong to something else; without
  that match nothing is killed. Known limit: a descendant that started its own session
  is not found this way.
- **Two files are committed** (`factory/config.json`, `factory/.gitignore`) and are in
  `prioritize.owned_paths()`. Everything else under `factory/` is git-ignored by that
  `.gitignore`. A new file there must be one or the other, on purpose. A damaged
  `summary.json` is set aside as `summary.json.<stamp>.bad` (ignored too), never deleted.
- **The event log repairs itself and says so.** `append` keeps a torn last line apart
  from the new one; `upkeep` reports `log-compressed`, `log-deleted`, `log-unreadable`,
  `log-failed` and `log-summary-reset`, and a step that raises becomes an `upkeep-failed`
  event instead of ending the tick. Readers go line by line in bytes: one bad line never
  hides the rest.
- **Refusals are logged when the reason changes**, not per tick, and a tick that ran
  nothing prints nothing. Both keep the event log and `launchd.log` small; keep it so.
- **The plist points at the launcher, not at `backlog.py`.** The job runs
  `~/.claude/product-backlog-factory/tick-v<LAUNCHER_VERSION>.py` (`tick-v1.py`), which picks the copy of `backlog.py`: the one it
  was installed from if that is outside the plugin cache, else the highest version in the cache.
  A job installed by 0.13.0 points at `backlog.py` itself; `factory doctor` says to install it again.
- **Every run is lean** (`factory_runner.py`). `build_argv` always passes
  `--setting-sources project` and `--strict-mcp-config` with an empty MCP config, and
  `scrubbed_env` sets `ENABLE_CLAUDEAI_MCP_SERVERS=false`. A stage that needs a plugin names
  its folder in `pluginDirs`; one that needs an MCP server sets both `mcpConfig` (loads it)
  and `mcpServers` (allows it). Never remove these flags to "make a skill available": a lean
  probe is about 3.7k tokens, a full set-up about 77k.
- **The runner's guards fail closed.** A run whose result arrived without an `init` line
  carrying a string `apiKeySource` and a list `mcp_servers` is `unverified` (an operator
  hold): if the CLI renames a field, the billing and connector checks would otherwise pass
  by default. The size limit, the time limit and the heartbeat are checked on every pass of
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
  `api-billing`, `overage` and `connectors` holds; with `unverified` they end only by
  `factory resume`, which also clears a kind nothing knows (a hand edit nothing else would end)
  and a probe hold raised on a model (`held_model`), whose model may never answer its probe.
- **A failure that is not the item's fault is a hold, never an attempt.** `governor.classify`
  is the one place that decides. An unrecognised failure stays the item's. A run that
  succeeded (no `error`, a result that is not `is_error`) is held only by a violation, never
  by a status or a rejected window; a window its reading shows rejected is the reserve's
  business. Only a missing or non-executable binary is `start` for an item run
  (`startError: "binary"`); a missing working directory is the item's.
- **An unexplained failure waits for the probe** (`state["suspect"]`). An item run that failed
  with no result, no time-out, no size limit and no `startError: "cwd"` (so a start failure
  of kind `other` too) could be the item or the account; counting it would park good items
  during an outage, and holding on it would let a broken item stop the factory. So the run is
  `awaiting-probe` and the next tick probes first, on the suspect's model: a failing probe's
  hold explains it (`attempt-dropped`, and the hold records the suspect's item, so the
  cross-check can charge it), a passing probe counts it, whatever the suspect's age. With the
  probe off it counts at once, and a suspect older than `SUSPECT_MAX_HOURS` (24) is counted
  by a tick that did not run the probe and was not switched off, stopped or in a blackout
  window (`SUSPECT_WAITS`, checked in `_tick`). `awaiting-probe` is an outcome; `unverified`
  is a hold.
- **An item cannot hold the factory for ever** (`HELD_LIMIT` = 3, `state["heldItems"]`). The
  third time the same item's runs raise the same probe-ended hold, with a probe on the same
  model passing in between, the run is a failed attempt instead. Only a run that started with
  no hold in force is counted (`previous is None` in `absorb`): with the probe off, the item
  run that stands in for the probe tests the hold and is never counted, or an outage would
  park every item; a stand-in on another model that clears the hold also clears the hold
  item's count (a model nobody tested must not feed it). Operator holds are not counted.
- **A hold on one model always has a way to end.** With the probe on, a `login` or `start`
  hold whose model is known and is not the configured probe model counts its failed
  probes on that model (`hold["failedOnModel"]`; a failed probe on another model resets it).
  At `HELD_LIMIT` the next probe is the cross-check, on the configured model
  (`_cross_check_due`, `work["crossCheck"]`). It passes: the hold ends and its item is
  charged one failed attempt at its stage through `_settle`, before the state is saved, as a
  suspect is (`cross-check-passed`); nothing is charged if the item left or moved, or the
  stage is in `SKIP_STAGES`. It fails: an ordinary failed probe. Never from the doctor's
  probe, never with the probe off, and never for `limit` or `service` (`CROSS_CHECK_KINDS`):
  a window resets and an outage ends by themselves, and an outage is never the item's fault,
  so such a hold waits for its own model and stops the whole factory meanwhile. Do not add
  `service` back: a stalled factory that recovers alone beats parked items the operator must
  un-park. `factory resume` ends any hold on a model and drops its item's count. With the probe off an item whose model is
  refused is not bounded; the exits are `resume` and `leave` (carried forward: scope a hold
  to its model).
- **A probe proves only the model it ran on.** A hold records the item run that raised it and
  its model (`hold["item"]`, `["stage"]`, `["model"]`; `_hold_origin`). A hold that has a
  model keeps all three whatever kind it changes to and whichever model the failing probe
  ran on; None when the configured probe raised it. `_probe_model` runs the hold's probe,
  and a suspect's, on that model through `probe_spec(..., model)`: same prompt, one turn, no
  tools, the probe's budget and timeout. A passing probe on another model (the doctor's)
  does not end such a hold; only the tick's cross-check can. The daily, meter-refresh,
  cross-check and doctor probes use `cfg["probe"]["model"]`.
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
- **The launcher holds its own copy of `choose_copy` on purpose** (`LAUNCHER_SOURCE` in
  `factory_install.py`): the launcher cannot import the plugin it is finding. A test runs both
  on the same cases and keeps them in step. Bump `LAUNCHER_VERSION` whenever its text changes;
  that renames the file, and `doctor` reports a job pointing at an older one.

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
