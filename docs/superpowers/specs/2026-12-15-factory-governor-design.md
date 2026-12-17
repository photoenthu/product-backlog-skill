# The governor (factory sub-project 2): design

Date: 2026-12-15. Status: draft for the maintainer's review.
Umbrella spec: `2026-12-14-agentic-factory-design.md` (sections "The governor" and
"Several factories on one machine"; decisions 4 and 13).

## What this delivers

After this sub-project the factory knows what it has spent, can read how full the account
is, and refuses to start a run when either says no. It still runs no stage: the only run
is the probe. The pieces:

1. **A usage reading** taken from every run, the probe included.
2. **A ledger**: this project's cost-equivalent per model for the account's current week.
3. **A learned rate**: how much cost-equivalent moves a usage window by one point.
4. **Two new admission checks**: the account reserve and the project share.
5. **Holds**: a failure that is not the item's fault stops further runs without counting
   against any item.
6. **Lean runs**: a factory run no longer loads the operator's personal Claude Code set-up.
7. **A budget panel** in the Factory tab, and the same figures in `factory status`.
8. Four findings carried forward from sub-project 1's review, settled below.

Release: 0.14.0. The CLI interface version stays 1.2 (no new subcommand or flag).

## Facts this design rests on

Measured on 2026-12-15 with Claude Code 2.1.327 on the maintainer's subscription login,
by eight small headless runs. They go at the top of `factory_runner.py`, with the date,
like the facts already there.

**The meter can be read.** `--output-format stream-json --verbose` prints one JSON object
per line. One of them is:

```json
{"type": "rate_limit_event",
 "rate_limit_info": {
   "status": "allowed", "rateLimitType": "seven_day", "resetsAt": 1797746400,
   "overageStatus": "rejected", "overageDisabledReason": "org_level_disabled",
   "isUsingOverage": false,
   "unifiedWindows": {
     "seven_day": {"utilization": 0.12, "resetsAt": 1797746400, "status": "allowed"},
     "seven_day_overage_included": {"utilization": 0.19, "resetsAt": 1797746400, "status": "allowed"}}}}
```

- `utilization` is a fraction of the window, to two decimal places. `resetsAt` is in
  epoch seconds.
- Runs on haiku, sonnet and opus reported one window, `seven_day`. A run on fable
  reported a second, `seven_day_overage_included`. No five-hour window was reported;
  whether one appears when it is nearly full is not known.
- `overageStatus: "rejected"` confirms that extra-usage credits are off on this account.
- `--output-format json` (what 0.13.0 uses) carries no meter. Its result object does have
  `api_error_status` and `terminal_reason`, and the stream ends with the same object.
- The stream's first line (`system`, `init`) has `apiKeySource`. It is `"none"` on the
  subscription login.

**A run loads the operator's whole set-up unless told not to.** The 0.13.0 probe, which
only replies "OK", read 58,984 cached tokens and wrote 17,922. Its `init` line listed 67
tools, 85 skills, 39 plugins, a session-start hook, and the operator's Gmail, Google
Drive and Google Calendar connectors. With these flags the same run used 3,705 tokens,
had no connectors and no user plugins or hooks, and still used the subscription login:

```
--setting-sources project --strict-mcp-config --mcp-config '{"mcpServers":{}}'
```

`--disable-slash-commands` removes the built-in skills as well. The `init` line's
`mcp_servers` list was empty in these runs.

**From the Claude Code docs, not measured:**

- A window's `status` is `allowed`, `allowed_warning` or `rejected`. When included usage
  is spent and extra usage is off, the event carries `errorCode: "credits_required"`.
- At a limit the message reads "You've hit your session limit", "…weekly limit",
  "…Opus limit" or "…Sonnet limit". Server throttling reads "Server is temporarily
  limiting requests (not your usage limit)".
- The docs name no result subtype and no exit code for a limit, and do not say what a
  `-p` run does when it meets one. It cannot be tested without reaching the limit, so
  the design below does not depend on one answer; see "Holds".
- `--strict-mcp-config` is documented as not covering claude.ai connectors, although the
  measured run listed none. `ENABLE_CLAUDEAI_MCP_SERVERS=false` is the documented switch.
- `--max-budget-usd` is a client-side estimate at list prices, counts sub-agents, and can
  be overshot. A run that hits it ends with subtype `error_max_budget_usd`; the turn
  limit gives `error_max_turns`.

## Lean runs

Every run the factory starts is built with the three flags above, and with
`ENABLE_CLAUDEAI_MCP_SERVERS=false` in its environment. The reasons, in order:

1. **Safety.** An unattended run that will later read backlog text must not hold the
   operator's mail and files. This is the larger reason.
2. **Cost.** About 77,000 tokens of fixed load per run become about 4,000.
3. **Sameness.** A run no longer changes when the operator installs a plugin.

Project settings and the project's own `.claude/skills/` still load: that is where the
stage skills live. A stage that needs a plugin names it in its spec (`pluginDirs`), and
the runner passes `--plugin-dir`. Which stages need which plugin is settled by the
sub-project that adds the stage. The probe also passes `--disable-slash-commands` and
`--tools ""`.

## Reading a run

`factory_runner` changes from `--output-format json` to `stream-json --verbose`. The
run's output already goes to a file. The runner reads that file line by line, in bytes,
while it waits for the process, and keeps only three things:

- the `init` line's `apiKeySource` and the names in its `mcp_servers`;
- every `rate_limit_info`, the latest replacing the one before;
- the last `result` object.

A line that is not JSON, or is longer than 1 MB, is skipped. Nothing else from the stream
is kept in memory. The output file is capped: a run whose file passes 200 MB is killed
(outcome `output-too-large`, an item failure).

Two things are acted on while the run is still going, at the runner's poll:

- `apiKeySource` other than `"none"`: the run is killed. It would be billed to an API key.
- `isUsingOverage: true`: the run is killed. The factory never spends extra-usage credits.
- the `init` line lists an MCP server the run's spec did not ask for: the run is killed.
  The lean flags did not take effect, and the run may hold the operator's connectors.

Each sets a hold that only the operator clears (see "Holds").

The runner's return value gains `meter` (the last `rate_limit_info`, or `None`) and
`firstMeter` (the first one). The rest is unchanged, so `_judge` and the handlers are
untouched.

## The meter

Readings are facts about the account, not about a project, so they are kept in the
machine folder: `~/.claude/product-backlog-factory/meter.json`, written under the
existing queue lock, atomically.

```json
{"version": 1,
 "windows": {"seven_day": {"utilization": 0.12, "resetsAt": "2026-12-20T06:00:00Z",
                           "status": "allowed", "at": "2026-12-15T09:53:00Z"}},
 "byModel": {"claude-fable-5-2": {"at": "…", "windows": ["seven_day", "seven_day_overage_included"]}},
 "overage": {"status": "rejected", "using": false, "at": "…"},
 "samples": []}
```

- Window names are not interpreted, except to choose a threshold: a name that starts
  with `five_hour` uses the five-hour threshold, every other name the weekly one.
- **Which windows govern a model:** the ones that model's last run reported. Until a
  model has run once, `seven_day` (or, failing that, every window on file).
- **A reading is fresh for 30 minutes** (`meterMaxAgeMinutes`). The operator's own
  sessions move the meter, so an old reading is not trusted.

**Who takes a reading.** Every run reports one as a side effect. When work is waiting and
the governing reading is stale, the tick's one run is the probe, and the work starts on
the next tick. So the probe is now "the cheapest run, which proves the login and reads
the meter", and it runs when either is due. It costs about 4,000 haiku tokens.

The probe reads the general window only. A window that only one model reports (fable's
second window) is refreshed when that model runs. Between its runs the governor adds
what the ledger says was spent on that model since, converted by the learned rate. If
the first reading of a run shows a governing window already over its threshold, the run
is left to finish and the next one is refused: the umbrella spec already accepts an
overshoot of one run.

## The ledger

The event log stays the only record. `run-finished` events already carry usage and
`costUSD` per model, sub-agents included. `factory_governor.ledger(path, start, end)`
sums them per model for a span, reading the one or two monthly files the span touches.
It is computed when a run is being considered, not on idle ticks.

- **The week** is the account's: the seven days ending at the governing window's
  `resetsAt`. With no reading on file it is the ISO week in UTC.
- **A run with no result** (killed for time, stopped, crashed) reports no usage. It is
  charged its cap (`maxBudgetUsd`), marked `estimated`. This overstates, which is the
  safe direction.
- Cost-equivalent is the CLI's own figure at list prices (`costBasis: "list"`). On a
  subscription nothing is billed; it is the unit of account.

## The rate

To turn "20% of the week" into a number the governor needs the cost-equivalent of one
point of a window.

- **A sample** is one run whose first and last readings of a window, with the same
  `resetsAt`, differ by at least 3 points: `cost of the run / points moved`.
- **The rate** of a window is the median of its last 20 samples. It exists once there
  are 5. The median is used because the operator working at the same time inflates a
  sample's points, and such samples are the minority.
- **By hand:** `governor.ratePerPoint` in the config, per window, overrides the learned
  rate. The tab shows which is in use and from how many samples.
- Samples are kept in `meter.json` (the last 50 per window), since the rate is a fact
  about the account and every factory on the machine can use it.

The probe never moves a window by 3 points, so samples come only once real stages run
(sub-project 3 onward). Until a rate exists the share cannot be computed, the tab says
"not known yet", and check 4 blocks nothing. This replaces the umbrella spec's fixed
"first two weeks": the check starts working when there is evidence, which is decision 13
applied to the governor.

## Admission checks

The order in `_admit` becomes: switched off, stop switch, is there work, **hold**,
blackout, **account reserve**, **project share**, machine slot. The machine slot stays
last.

**Account reserve (check 3).** Refuse when a governing window's fresh reading is at or
above its threshold, or its status is `rejected`. Defaults: weekly 80%, five-hour 90%.
With no fresh reading the probe runs first; if the probe returns no reading at all
(an older CLI, a plan that reports none), the check passes and the tab says the meter
cannot be read.

**Project share (check 4).** For the stage's model: `ledger this week + the stage's cap`
must be at most `share% x 100 points x rate`. The share is per model family (`fable`,
`opus`, `sonnet`, `haiku`: the first of these a model id contains), default 20%. Its
mode is `report` at first: it logs `share-would-refuse` when it would have refused, and
blocks nothing. The operator switches it to `on`. In either mode it does nothing until
a rate exists.

A refusal is recorded as now: one `tick-refused` event when the reason changes, and the
check's name in `state.refused` (`reserve`, `share`, `hold`). The tab's health line
gains "Waiting for budget". Notices to the operator arrive with Telegram in
sub-project 4.

## Holds

Sub-project 1 charges every failure to the item. That would park the whole queue on an
expired login. From now on a failed run is one of two kinds.

**The item's fault** (counted toward `maxAttempts`, as now): a missing or invalid result
file, a handler that rejects it, the turn limit, the spend cap, the time limit, output
too large.

**Not the item's fault** (not counted; the item keeps its stage and attempts): the
factory is put on hold, and no stage run starts until the hold ends.

| Hold | Recognised by | Ends |
|---|---|---|
| `limit` | a window's status is `rejected`, or the event's `errorCode` is `credits_required`, or an error result whose text starts "You've hit your" | at that window's `resetsAt` (one hour if unknown), then a probe must pass |
| `login` | the result's `api_error_status` is 401 or 403, or a failed probe | when a probe passes |
| `start` | `claude` could not be found or started; the disk is full | when a probe passes |
| `service` | `api_error_status` of 429, or of 500 or above, with no rejected window (the server is throttling; it is not the plan's limit) | when a probe passes |
| `api-billing` | `apiKeySource` is not `"none"` | the operator, with `factory resume` |
| `overage` | `isUsingOverage` is true | the operator, with `factory resume` |
| `connectors` | the run listed an MCP server it was not given | the operator, with `factory resume` |

- While a hold that "ends when a probe passes" is set, the probe is retried after 10
  minutes, then 20, doubling to a ceiling of 6 hours. A probe is never an item's attempt.
- The text match for `limit` is a fallback and is expected to be wrong sometimes. A
  limit that is not recognised becomes a `service` hold or an item failure, both of
  which are safe: nothing is retried in a tight loop.
- An unrecognised failure stays the item's fault, as in 0.13.0.
- The hold is in `state.json` (`hold`: kind, since, detail, next probe time, tries, and
  the item, stage and model of the run that raised it, with its count of failed probes on
  that model).
  `hold-set` and `hold-cleared` events are written. `factory status` and the tab show it
  as the factory's state, ahead of "error".
- `factory resume` clears the stop switch, as now, and also an `api-billing`, `overage`
  or `connectors` hold, and a hold raised on a model (below). It charges nothing.

**A hold must always be able to end.** With the probe on, no item and no model can hold
the factory for ever without the operator, and the operator always has one command that
ends a hold. The rules, as built in 0.14.0:

- A hold records the item run that raised it: its item, stage and model. The probe that
  tests the hold runs on that model, with the probe's own one turn, no tools, budget cap
  and timeout, so a passing probe means that model answers. A passing probe on another
  model (the doctor's) does not end it. A hold that has a model keeps it, and its item,
  whatever kind it changes to and whichever model the failing probe ran on.
- An item run that failed with no result and no other explanation waits for the probe
  (`awaiting-probe`). The probe runs on its model: a failing probe's hold explains it and
  the attempt is dropped (the hold records its item); a passing probe counts it, however
  long it waited. A failure left waiting 24 hours is counted by a tick that does not run
  the probe, but never while the factory is switched off, stopped or in a blackout window.
- Three times: when the same item's runs raise the same probe hold three times in a row,
  a probe on the same model passing in between, the third is the item's failed attempt.
  Only a run that started with no hold in force counts.
- The cross-check, with the probe on: a `login` or `start` hold whose model is
  not the configured probe model counts its failed probes on that model. After three in a
  row, its next probe runs on the configured model, on the same schedule. If that passes,
  the account works and the model does not: the hold ends and its item is charged one
  failed attempt at its stage (`model M refused while the account works: ...`), unless the
  item has left the factory or moved. If it fails, it is an ordinary failed probe and the
  count starts again. A `limit` or `service` hold is never cross-checked or charged: a
  window resets and an outage ends by themselves, and neither is the item's fault. Such a
  hold waits for its own model to answer, probed on that model, and stops the whole factory
  meanwhile (`factory resume` ends it). Scoping a hold to its model is carried forward.
- With the probe switched off there is no probe and no cross-check. An item run stands in
  for the probe when it would be due, and is never counted, so an outage does not park
  items. A stand-in on another model that answers clears the hold and the held count of
  the hold's item. An item whose model is refused is retried on the hold's schedule and is
  not bounded: the exits are `factory resume` and `factory leave`.
- `factory status`, `doctor` and the tab name a hold's model and say that `factory resume`
  ends it.

**The probe** (carried forward): it passes when a result object arrives that is not an
error, whatever the text says. A probe that fails is retried on the hold's schedule, not
on the next UTC day.

## Other findings carried forward

**`doctor` and API keys.** `doctor` also reads `env.ANTHROPIC_API_KEY`,
`env.ANTHROPIC_AUTH_TOKEN` and `apiKeyHelper` in `~/.claude/settings.json` and in the
project's `.claude/settings.json` and `.claude/settings.local.json`, and fails if any is
set. The `api-billing` hold is the same guard at run time.

**`doctor --probe` records what it found.** In 0.13.0 a passing `--probe` is forgotten,
and the next line of advice is still "run doctor with --probe". It now writes the probe
result and the meter reading, taking the tick lock without waiting; if a tick holds the
lock it says the result was not recorded.

**The launchd job and plugin upgrades.** The job is pinned to the copy of `backlog.py`
it was installed from, and a plugin upgrade moves that copy. `install` now writes a
small launcher, `~/.claude/product-backlog-factory/tick.py`, and points the job at it.
The launcher is given the backlog path and the copy it was installed from, and runs:

1. that copy, if it still exists and is not inside the plugin cache (a clone or a
   working tree stays pinned, which is what the maintainer's machine uses);
2. otherwise the highest-numbered version in the plugin cache that has a `backlog.py`.

It prints the copy it chose when that changes, and `doctor` reports it. `doctor` also
fails when the job's interval differs from `tickMinutes`.

## Config

A `governor` block is added; a config without it is read with these defaults, so no
migration is needed and the version stays 1.

```json
"governor": {
  "reserve": {"weekly": 80, "fiveHour": 90},
  "share": {"mode": "report", "default": 20, "models": {}},
  "ratePerPoint": {},
  "meterMaxAgeMinutes": 30
}
```

`share.mode` is `off`, `report` or `on`. The `maxConcurrentRuns` setting stays where it
is, in the machine folder.

## What the operator sees

**Factory tab, a "Budget" panel** between "Needs you" and the board:

- each account window: percent used, when it resets, how old the reading is, the
  threshold;
- each model the project has used this week: cost-equivalent, runs, and its share as
  "about 6% of 20%" with the rate's source (learned from N runs, set by hand, or not
  known yet);
- whether extra usage is off;
- the hold, if one is set, with what ends it.

Everything is labelled an estimate. `GET /api/factory` gains `budget`; a pure helper
between sentinels turns it into the panel's rows and is tested like `factoryHealth`.
`factory status` prints the same figures in a few lines. Settings gain the four
`governor` values.

## Code layout

| File | Change |
|---|---|
| `factory_governor.py` (new) | meter file, ledger, samples and rate, the two checks, failure classification, hold schedule. Pure functions wherever the clock and files can be passed in. |
| `factory_runner.py` | lean flags, stream reading, the two kill conditions, `meter` and `firstMeter` in the result |
| `factory.py` | `_admit` order, the probe's two triggers, holds in `_run` and `_settle`, `resume` |
| `factory_store.py` | `governor` defaults and validation, `hold` in the state |
| `factory_install.py` | the launcher file, the three `doctor` changes |
| `factory_machine.py` | `meter.json` beside the queue, under the queue lock |
| `server.py`, `backlog.py`, `editor.html` | `budget` in the status, the panel, the settings |

The rule in CLAUDE.md holds: `factory_runner.run` remains the only place a model is
started, with the same two callers.

## Testing

- No test starts a real run; `BACKLOG_FACTORY_NO_REAL_RUNS` and the fake binary stay. The
  fake binary learns to print a stream, including each failure in the hold table.
- Unit tests for: the stream reader (torn lines, huge lines, no result, several meter
  events); classification of every row of the hold table; the ledger across a month
  boundary and a week boundary; the rate (fewer than 5 samples, the median, the override);
  both checks in each mode; the hold schedule; the launcher's choice of copy.
- The machine folder in tests is always `BACKLOG_FACTORY_MACHINE_DIR`.
- The panel is checked in headless Chrome, as the tab was.
- After release, on the two pilot factories: `doctor --probe`, one tick under launchd, and
  a look at the tab. That is the gate (decision 13).

## Out of scope

- Telegram notices for refusals and holds (sub-project 4).
- Per-stage caps and models: they arrive with the stages (3 and 5).
- Downgrading to a cheaper model when a share is spent. The umbrella spec rules it out.
