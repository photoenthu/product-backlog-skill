# The backlog factory: scheduled agents that take backlog items to merged PRs

Date: 2026-12-14. Umbrella design. Evidence base:
`reports/Agentic software factory best practices.md` (research of 2026-12-13, with its
source notes under `research_notes/`).

This spec fixes the decisions and contracts that every part of the factory shares. It is
not an implementation spec. The factory is built as six sub-projects, each with its own
spec, plan and release (see "Sub-projects"). Where this spec gives a number, it is a
default for a setting, not a constant.

## Problem

The repo can already rank a backlog (`auto-prioritize`), groom an item
(`backlog-analyzer`) and take an item to shipped (`pr-from-backlog`,
`semiauto-backlog-execution`, `master-backlog-executor`). Every one of those starts when
the operator types a command and most stop to ask the operator something. Nothing runs on
a schedule, nothing decides which items can be built without the operator, nothing caps
usage, and there is no place where questions wait for an answer while other work carries
on.

The goal is a factory that works the backlog every day on its own and involves the
operator only for real reasons: a decision that can't be undone, a design question the
repo can't answer, a merge above the lowest risk tier, and the release.

## Decisions (from the brainstorm with the maintainer)

| # | Question | Decision |
|---|---|---|
| 1 | Where does it run? | **A general plugin feature, piloted on this repo.** `/backlog-setup` installs it into any project. |
| 2 | What starts the agents? | **launchd on the operator's Mac runs a Python launcher, which starts `claude -p`.** No cloud runner. State may be local to the machine. |
| 3 | How does work reach `main`? | **A worktree, a branch and a PR per item.** The lowest-risk tier auto-merges from day one when every gate passes; the operator merges the rest. The policy is a per-project setting. |
| 4 | What does the quota mean? | **A per-model weekly percentage, enforced on the factory's own ledger**, plus an account-wide reserve. The project share blocks nothing until the governor has learned a rate (or been given one). Extra-usage credits off. |
| 5 | What is the supervisor? | **A code watchdog from the start; a read-only "CTO" auditor agent added last.** Code applies the auditor's verdicts. No agent directs another agent mid-run. |
| 6 | An unanswered question | **Reversible questions proceed on the recommended default at a deadline; one-way doors wait for the operator.** Other items carry on. |
| 7 | Telegram | **Alerts, answer buttons for closed questions, and a stop command.** Free-text answers are given in the Decisions tab. |
| 8 | Backlog changes without the operator | **Priority changes and additive edits apply at once. Retire, split and merge go through the decisions queue** with the verdict as the default. |
| 9 | Core shape | **One stage per run, driven by a state machine in the launcher.** `build` is one run of a build prompt that ships with the plugin and carries the execution skill's method; it does not run the `pr-from-backlog` skill itself (the execution spec's decision 3). |
| 10 | Event log growth | **Monthly files, compressed after three months, deleted after twelve.** Totals are rolled into a kept daily summary first. |
| 11 | Quiet hours for the project | **Blackout windows**: a per-project list of days, times and a timezone in which no run starts and no auto-merge happens. |
| 12 | Several factories on one computer | **One run at a time across the machine**, taken in turn. A tick must hold the machine's run slot before it starts a model; a factory that had to wait goes ahead of one that has just run. The limit is a machine setting, 1 by default. |
| 13 | Does a sub-project wait on an observation period? | **No.** Decided on 2026-12-15, replacing the week-long login test. A sub-project's gate is a check that can be run on the day: one probe started by the launchd job answers, and `factory doctor` passes. The daily probe keeps checking the login afterwards, and a later failure is handled when it happens. The report-only modes are how a shipped stage starts out in a project; none of them delays the next sub-project. |

Where the research argued against the plan as first stated, decisions 3, 4 and 5 are the
outcome. The fourth point, a Claude agent reviewing Claude's work, is handled under
"Isolation, verification and merging": the reviewer filters, it does not approve.

## Principles

These come from the research and from this repo's own history
(`standing_decisions()` exists because a trial agent faked scores to satisfy a prose
rule).

1. **Code sequences, a model judges.** Scheduling, selection, gating, budgets, state
   changes, pushing and merging are Python. A model is started for one narrow job and
   returns a structured result.
2. **A model never decides its own job is done.** A run's result is validated by code;
   a build is verified by commands the build could not edit; a fresh agent reviews it.
3. **Every piece of state has one writer.** The backlog row is written only through the
   CLI core. An agent in a worktree returns a result; it does not write the backlog.
4. **The operator's attention is the scarce resource.** The daily intake is limited by
   what is waiting on the operator, not by what the agents could do.
5. **Autonomy is widened by the operator, on evidence.** Nothing widens itself.

## Components

```
launchd (per project, every ~10 min)
   └─ backlog.py factory tick <backlog>        # Python, no model
        ├─ watchdog duties, log upkeep
        ├─ governor: may a run start?
        ├─ pick the next ready (item, stage)
        └─ claude -p  <one stage skill>  ──► result file ──► validated ──► row + event log

editor server (already long-running)
   ├─ Decisions tab, Factory tab, their routes
   └─ Telegram sender and poller
```

| Component | What it is | Depends on |
|---|---|---|
| Launcher | `backlog.py factory tick`. The state machine and the only starter of runs. | core, governor, event log, config |
| Stage skills | Template skills that do one job and write one result file. Existing ones gain a factory mode; new ones: triage, questions, review, docs, auditor. | the CLI, the profile |
| Governor | A module the launcher calls: usage ledger, learned rate, admission checks. | event log, config, the account meter |
| Factory state | The `factory` object on the row; a git-ignored state file; the event log; the config. | core |
| Editor server | The two tabs, their routes, Telegram. | core, event log |
| Auditor | A daily read-only stage. Added in the last sub-project. | event log, PRs |

Everything is stdlib Python and the existing `editor.html`, as the repo is now.

### A tick

1. Take the project lock, or exit if a run is in progress. One model run at a time per
   project.
2. Check the stop switch.
3. Watchdog: release expired claims, park items that have failed too often, remove
   orphaned worktrees, apply decision deadlines, rotate and purge the event log.
4. Ask the governor whether a run may start (see "Admission checks").
5. Once a day, prioritisation is the first model run that is due; the daily selection
   (code) follows it.
6. Otherwise pick the next ready item and stage. Stages that are code (`verify`,
   `merge`) are done in the tick itself.
7. For a model stage: take the machine's run slot, or leave and ask again on the next
   tick (see "Several factories on one machine"). Then start one `claude -p` run, wait
   for it within its timeout, validate its result file, write the row through the CLI
   core, append events.

Most ticks find nothing to do and use no tokens.

## Item lifecycle

An item enters the factory when the daily selection picks it. Its stage names the next
job to be done.

```
groom → triage → questions → decide → build → verify → review → merge → docs → done
                     └──(skipped when triage finds nothing to ask)──┘
any stage → parked
```

| Stage | Done by | Outcome |
|---|---|---|
| `groom` | model (`backlog-analyzer`, factory mode) | stands / revise / already done / retire / split / merge |
| `triage` | code, then model | one of three routes (see "Triage") |
| `questions` | model, two passes | assumptions recorded; zero to five decisions raised |
| `decide` | the operator, a default, or a precedent | the launcher skips the item until it is settled |
| `build` | model (the execution skill the route names), in a worktree | local commits on the item's branch |
| `verify` | code | pass, or back to `build` once |
| `review` | model, fresh context, read-only | pass / changes needed / escalate |
| `merge` | code, or the operator | PR merged; `status` becomes `shipped` |
| `docs` | model, cheaper | changelog entry; stale context docs flagged |
| `parked` | — | waits for the operator, with a reason and a notification |

The existing `status` field keeps its four values and its meaning.

**Failure rule.** A failed model stage is retried once on a later tick. A build that
fails `verify` or gets "changes needed" from `review` goes back to `build` once, with the
evidence attached. A second failure parks the item. `triage` may send an item back to
`groom` once.

## State

### On the backlog row

A new optional `factory` object on the item. The schema version is bumped; an item
without the object is simply not in the factory.

- `stage`, and when it was entered
- the triage verdict: route, merge tier, reasons, and the scores behind it
- `decisions`: each with an id, the question, a short context, the options, the
  recommendation, reversible or not, the deadline, and the answer with who gave it
  (`operator`, `default`, `precedent`)
- `assumptions`: questions the agent settled itself, each with what it cited
- attempt counts per stage and the last error
- branch and PR link

### Not on the row

- **State file** (git-ignored): the current claim, heartbeat and in-flight run. A crash
  cannot leave a committed lock, and routine ticks do not dirty the tree.
- **Event log** (git-ignored, append-only): one JSON line per event with time, run id,
  item, stage, event type, model, tokens per model, cost-equivalent, duration, outcome.
  One file per month. The tick compresses files older than three months and deletes them
  after twelve; both periods are settings. Before a file is compressed its totals are
  added to a daily summary file (runs, outcomes, tokens and cost-equivalent per model,
  per category), which is kept. The status tab's history and the per-category record read
  the summary, so they survive the purge.
- **Config** (committed, schema-checked JSON, one per project): every setting named in
  this spec. Edited from the Factory tab or the CLI. Agents cannot change it.
- **Local file** (git-ignored): machine-only values, such as where the Telegram token is
  kept.
- **Precedents** (committed): the operator's answered decisions as numbered entries.

All of these live beside the backlog. Their names are fixed in sub-project 1.

- **Machine folder** (outside every project, `~/.claude/product-backlog-factory/`): the
  run slot and the waiting list shared by every factory this user runs on this machine,
  and one optional setting, how many runs may be going at once.

### The write rule

The backlog file exists only in the main checkout. Only the launcher and the editor
server write it, through the CLI core. Their row changes are committed to `main` by
explicit path, as `gitsync.py` does now; never `git add -A`, never a push. Every file the
factory writes and commits is added to the owned set (`prioritize.owned_paths()` or its
successor), and every new server write route calls `_note()`.

## Runs

**Starting one.** The launcher builds every `claude -p` call the same way:

- model, turn limit and spend cap per stage, and a wall-clock timeout the launcher
  enforces by killing the process
- an explicit permission mode and a factory settings file with the deny rules and hooks
- the item's worktree as working directory for `build` and `review`; the main checkout
  with read-only tools for the other model stages
- a scrubbed environment: no `ANTHROPIC_API_KEY`, no project secrets
- never `--bare`, which cannot use the subscription login

**Ending one.** The skill writes its result to a path the launcher gives it. The launcher
validates it against that stage's schema. A missing or invalid result is a failed run.

**Models.** A setting per stage. Defaults: the strongest model for `groom`, `triage`,
`questions`, `build` and `review`; a cheaper one for `docs`. When a model's share is
spent, its stages wait. There is no automatic downgrade.

## The governor

**Ledger.** Each run's final output reports usage per model, sub-agents included. The
launcher records it as cost-equivalent per model. The week is aligned to the account's
weekly reset.

**Admission checks**, before every run and every auto-merge:

1. **Stop switch.** Set from the Factory tab, the Telegram command or a file. It also
   kills the current run. It stays set until the operator clears it.
2. **Blackout windows.** A list of days, start and end times and a timezone. No run
   starts inside a window, and none starts if its timeout could carry it into one, so
   nothing is killed mid-work and nothing is running when a window opens. Auto-merges are
   held. Ticks still do bookkeeping and the operator can still answer decisions. Holidays
   are not modelled.
3. **Account reserve.** The account's weekly and five-hour meters must be below their
   thresholds. (Runs only.)
4. **Project share.** This week's ledger for the stage's model, plus the stage's cap,
   must fit inside the project's percentage for that model. (Runs only.)

5. **Machine slot.** No other factory on this machine is running, and none has been
   waiting longer. (Runs only. See "Several factories on one machine".)

A refused run leaves the item where it is. The status tab shows which check refused it.
The operator gets at most one notice a day. Waiting for the machine slot is routine and
sends no notice.

### Several factories on one machine

One computer can run a factory for each of several projects. Each has its own launchd
job, config, lock, state and log, and they all start on the same clock: launchd loads
every job at login, so their ticks fire in the same second. Left alone, three projects
would start three headless runs together.

Offsetting the start times does not prevent this. A build runs for much longer than any
offset, so the runs would still overlap. What is limited is the thing that costs CPU and
memory, a model run:

- **A run slot.** Before a tick starts any run, the daily probe included, it takes a
  lock on a file in the machine folder and holds it until the run ends. The kernel frees
  it when the tick's process ends, however it ends, so a crash cannot leave it taken. A
  tick that cannot get it starts nothing, records "waiting for the machine" and asks
  again next tick. Ticks that start no run never touch the slot, so three ticks in the
  same second cost three short Python processes.
- **Turns.** A factory that was refused goes on a waiting list. A factory never starts
  while another has been waiting longer, so one project with a long queue cannot shut
  the others out: after each of its runs, whoever waited goes next. An entry lapses
  when its factory stops asking (switched off, stopped, in a blackout window, nothing
  left to do), so nobody waits behind an absent factory.
- **The limit** is one run at a time. A machine with room for more can raise it in the
  machine folder's config; it is a property of the computer, not of a project.
- **Each project's own checks come first.** A factory in a blackout window or over its
  share does not ask for the slot.

The account's usage is shared in the same way: every factory draws on one subscription.
Each project's share is its own setting, and the account reserve (check 3) is the check
that spans them.

**From a percentage to a number.** The governor samples the account meter around runs
and learns how much cost-equivalent moves it one point. Until it has a rate, check 4
logs what it would have refused and blocks nothing; checks 1 to 3 are enforced from the
first day. (This replaced a fixed two-week measuring period, per decision 13; the
governor's own spec, `2026-12-15-factory-governor-design.md`, has the detail.) If no per-model meter can be read on the operator's plan,
the general weekly meter is used for every model, and the operator can set the rate by
hand. The share is shown as an estimate, with its source.

**How hard the limit is.** It is checked at run boundaries. The most it can be exceeded
by is one run's cap, and that cap is itself a client-side estimate.

## Daily intake

**Prioritise.** `auto-prioritize` in factory mode, once a day. Changes apply through the
code path the editor's accept button uses. Standing decisions are still held in code. An
item moves at most one level per run. Every change has a log line and an undo.

**Select**, in code: the top N open items by priority, skipping any with an unshipped
dependency, a do-not-build-before date in the future, or a `parked` stage. Nothing new is
selected while the operator's queue (open decisions, PRs awaiting the operator's merge,
parked items) is above its limit. Default limit: five.

**Groom.** Additive edits apply at once: a clearer description, acceptance criteria,
corrected dependencies, "already shipped" backed by a commit. Retire, split and merge are
raised as reversible decisions with the verdict as the default.

## Triage

Three checks:

1. **Permission**, in code. The item's description, the areas grooming says it touches
   and its likely paths are matched against the project's one-way-door list: schema
   changes, deleting data, credentials, money, public interfaces, deploy configuration,
   and whatever the project adds. A match can never be auto-merged and its questions are
   never reversible.
2. **Readiness**, scored by the model: self-contained, narrow, unambiguous.
3. **Checkability**, scored by the model: there is a mechanical way to tell it worked.

Three routes:

| Route | Build skill | Merge |
|---|---|---|
| Hands-off | `pr-from-backlog` | auto, if the category is on the auto-merge list |
| Build, operator merges | `pr-from-backlog` | the operator |
| Needs decisions | goes to `questions`; then the execution skill with the answers supplied | the operator |

A borderline score takes the more cautious route. The verdict is stored and compared
later with what happened.

## Questions and decisions

**Two passes.** The first lists every design question a brainstorm would raise and
answers what it can from the repo and the precedents, citing each source. The second, in
fresh context, keeps a question for the operator only if it is relevant, is not already
answered by something citable, and its answers would lead to different builds. This is
the factory's stated substitute for the brainstorming skill's human design approval.

**Limits.** At most five decisions per item. More than five means the item is too vague
and it returns to `groom`. Code marks a question irreversible when it touches the
one-way-door list, whatever the model said.

**A decision** carries: a short context, two to four options, the recommended one, what
each leads to, reversible or not, a deadline (default 48 hours), and what happens at the
deadline.

**Settling.** A reversible decision is settled by the operator, by its default at the
deadline, or by a matching precedent. An irreversible one is settled only by the
operator. An item leaves `decide` when all its decisions are settled. Every answer the
operator gives becomes a precedent. Assumptions and defaults that were acted on are
listed in the PR description.

**Decisions tab.** Open decisions by item, oldest first, answerable by a click or in
writing. Answered ones stay visible with who answered.

**Telegram.** One message per decision, with its options as buttons and the
recommendation marked; a decision that needs a written answer links to the tab. A daily
digest: what was done, what is waiting, what is parked. Quiet hours are a setting. One
command is accepted: stop. Messages are accepted only from the operator's sender id.
Nothing sent contains source code or secrets. A reply is stored as data on the row and
is never passed to an agent as an instruction. The server uses long polling.

## Isolation, verification and merging

**Worktrees.** The launcher creates one per item, outside the main checkout, on a branch
named `factory/BL-NNN-<slug>`, and removes it after merge or parking. The operator's
working tree, and anything served from it, is never touched by a build.

**Agents never push.** A build commits locally and stops. The launcher pushes the branch
and opens the PR after `verify` passes. `git push` is denied to agent runs by rule and by
hook. This protection is local because, on a personal repository, GitHub cannot tell an
agent's push from the operator's.

**Protected paths.** A build may not change the backlog file, the factory's config and
state, `.claude/` settings, CI configuration or the version fields. The launcher checks
the diff. A violation fails the run.

**Verify.** The launcher runs the profile's verification commands in the worktree.
Existing test files are run from `main`'s copy. A build that changed or deleted an
existing test is not failed for that, but it loses auto-merge and the change is flagged
to the reviewer and the operator.

**Review.** A fresh run, read-only, given the item, its acceptance criteria, the
decisions and assumptions, the diff and the verify output, and not the build transcript.
It returns pass, changes needed, or escalate. It is a filter: it can stop a merge, and it
cannot grant one on its own.

**Auto-merge** needs all of: verify passed; review passed; the category is on the
project's auto-merge list; no protected path or existing test touched; the diff is under
the size limit; triage's permission check found no one-way door; the admission checks
pass. Default auto-merge list: docs, chores, tests-only. Changing the list is always the
operator's action.

**The release stays with the operator.** The factory never bumps a version.

**Untrusted text.** Factory runs have no web tools by default; a project may allow
package installs. Backlog text and Telegram replies reach agents as quoted data.

## Docs upkeep

Docs that describe a change are part of that item's PR, as the execution skills require.
The `docs` stage handles what spans items:

- a changelog entry under "Unreleased", written from a closed list (the merged item and
  its PR). Code rejects an entry that names an id not on the list. When the operator
  bumps the version, that section becomes the release notes.
- context docs carry a hash of the sources they were derived from. A weekly sweep finds
  stale ones and opens small fix-up PRs.
- a proposed change to CLAUDE.md arrives as a PR for the operator. Agents never append
  to it directly.

## Supervision

**Watchdog** (code, in every tick): expired claims, repeated failures, stale heartbeats,
orphaned worktrees, decision deadlines, log upkeep.

**Auditor** (model, daily, read-only, last sub-project): reads the event log, the PRs and
each item's evidence, and writes a structured verdict per finding: a process step
skipped, an item drifting from its goal, two items in conflict, a pattern of failures.
Code applies the verdicts it is allowed to: pause an item, return it to `groom`, raise a
decision. The auditor's own veto rate is shown on the status tab. (Not built. 0.24.0 has a weekly
note in its place, which only tells: `2026-12-26-factory-weekly-note-design.md`.)

## Factory tab

A view of the event log, the summary and the state:

1. **Health**: running, stopped, in blackout, waiting for the machine or
   budget-refused; the current run with
   item, stage and elapsed time. A "factory is not running" banner when the last tick is
   older than three intervals.
2. **Needs you**: decisions waiting, PRs to merge, parked items, each linked.
3. **Budget**: project share per model and the account meters, labelled as estimates.
4. **Board**: items by stage.
5. **Record**: merged, sent back and reverted, by category; the share of items finished
   without the operator.
6. **Recent events** and **settings**.

## Install and modes

`/backlog-setup` gains a factory step. It writes the config with the factory switched
off, installs the new template skills and the launchd job, and runs
`backlog.py factory doctor`, which checks: the CLI version; that a headless run can log
in; that no API key is in the environment; `gh` access; that the profile has verification
commands; and a Telegram test message. The operator switches the factory on.

Each stage group has three modes: off, report-only, on. Report-only runs the stage and
records what it would have done, changing nothing. Grooming, triage and the governor's
project-share check start in report-only.

The project rule "no feature branches, no PRs" covers the maintainer's own commits (reworded
in 0.17.0). Factory work is always on a `factory/` branch and reaches `main` by a pull
request.

## Testing

- The launcher takes its runner as a parameter. The state machine, selection, blackout
  windows, the failure rule, deadlines, log rotation and the governor's arithmetic are
  unit-tested with a fake in place of `claude -p`.
- Each stage's result schema has a contract test, as `AutoPrioritizeContractTest` does.
- An isolation test proves the operator's staged, unstaged and untracked files survive a
  full item cycle, on the model of `IsolationTest`.
- Template skill changes are trialled with fresh sub-agents on throwaway repos in several
  states.
- The tabs are checked in headless Chrome over CDP.
- New CLI subcommands bump `backlog.py`'s interface version; each sub-project is a
  release and bumps the three version fields.

## Sub-projects

Each is its own spec, plan and release, and is usable without the ones after it.

| # | Sub-project | Delivers | Must settle in its own spec |
|---|---|---|---|
| 1 | Core loop and Factory tab | The `factory` object and schema bump, state file, event log with rotation and summary, config, `factory tick` with lock, stop switch, blackout windows and watchdog, the machine-wide run slot, the launchd job, the Factory tab | File names; the launchd login test (one trivial headless prompt started by the launchd job; passed on 2026-12-15 for this repo and for nibmate) |
| 2 | Governor | Ledger, account-meter probe, rate learning, the admission checks, budget view | Which meter a headless run can read; what a run returns at the plan limit |
| 3 | Front half | Factory mode for `auto-prioritize` and `backlog-analyzer`, daily selection, triage, all report-only at first. **Done in 0.15.0** (spec: `2026-12-17-factory-front-half-design.md`): prioritise, select, groom and triage, each `off`, `report` or `on`, all shipped `off`; the stage prompts ship in the plugin instead of a factory mode of the template skills (its decision 3) | The readiness and checkability rubric; the one-way-door matcher |
| 4 | Decisions | The questions skill, decision records, precedents, the Decisions tab, Telegram. **Done in 0.16.0** (spec: `2026-12-17-factory-decisions-design.md`): two read-only stages, `questions` then `screen`, under one mode (`stages.questions.mode`, shipped `off`); decisions settled by the operator, a precedent or a deadline, and one-way doors by the operator alone; the committed `precedents.json`; the Decisions tab and the CLI's `factory decisions`, `decide` and `precedents`; Telegram (one bot and one reader job per computer, level-triggered sending, a `/stop` for every factory on the computer), shipped `off`. The questions prompt ships in the plugin, as the front half's do, not as a factory mode of a skill | Telegram details (button limits, one poller per token): `factory telegram <path> test` measures them on the operator's bot; not yet tried against the real service at release. Precedent matching: the model cites, code checks, the screen confirms the fit (its decision 4) |
| 5 | Execution | Worktrees, build with the route's skill, verify, review, push, PR, merge policy, hooks and deny rules. **Done in 0.17.0** (spec: `2026-12-20-factory-execution-design.md`): four stages, `build`, `verify`, `review` and `merge`; `stages.build.mode` (which verify and review follow) and `stages.merge.mode` are each `off`, `report` or `on`, both shipped `off`. A build runs in its own clone with no remote (not a worktree), from a prompt that ships with the plugin; verification commands run in a macOS sandbox on fresh checkouts; a read-only review on another model; a pull request on a `factory/` branch, merged by the operator, or by the launcher only for the path classes on the auto list with every gate passed; local `main` brought up to date by a fast-forward or a merge, never a rebase | Whether deny hooks reliably block writes and pushes on the installed CLI; keeping local `main` in step after a merge when the tree has uncommitted work (default: fast-forward only when clean, otherwise show "main is behind") |
| 6 | Upkeep and oversight | The `docs` stage, changelog, doc sweep, the auditor, learnings from parked items and review findings. **Done in 0.19.0 to 0.24.0**, in other parts than planned: a build may edit the instruction files in place of a `docs` stage (0.19.0), what the factory asks is in plain words (0.20.0, 0.21.0), a new screen is drawn and approved first (0.22.0, 0.23.0), and a weekly note in place of the auditor (0.24.0). No changelog and no doc sweep. Since 0.25.0 what a build or a review notices and does not fix goes onto the backlog (`2026-12-26-factory-noticed-work-design.md`), and since 0.26.0 what only the operator can do is a list on the item, which a build waits for (`2026-12-27-factory-your-steps-design.md`) | The auditor's verdict schema and which verdicts code may apply |

### The pilot

Two factories were switched on on 2026-12-15: this repo's and nibmate's (the news analysis
app, low risk, where each stage is tried before the Day Trading Bot's factory is enabled).
The trading bot has no factory yet. For both projects a tick started by launchd ran the
login probe and it answered, so a headless run can reach the login from a launchd job on
this Mac. Sub-projects 2 to 6 follow one after another, per decision 13.

One measurement from those probes belongs to sub-project 2: a run that only replies "OK"
read about 59,000 cached input tokens and wrote about 18,000 more, because a headless run
loads the operator's whole Claude Code context (instructions, skills, plugins, and the
mail and file connectors). Sub-project 2 strips that from every factory run.

### Carried forward from sub-project 1's review

Sub-project 1 shipped as 0.13.0. Its final review found these. None can bite while no stage
handler exists, and each must be settled in the spec of the sub-project named, before that
sub-project's first handler ships. Sub-project 3 shipped as 0.15.0: its spec's last section
("The carried-forward table after this sub-project") settled the rows marked 3 below and
added the four rows marked "From sub-project 3". Sub-project 4 shipped as 0.16.0: its
spec's last section ("Carried forward") settled the rows marked 4 and added the rows marked
"From sub-project 4", which it settled or moved. Sub-project 5 shipped as 0.17.0: its
spec's "Carried forward" section settled the rows marked 5 and added the rows marked "From
sub-project 5".

| Finding | Settle in |
|---|---|
| Every failure is charged to the item. "Could not start claude", an expired login, a usage limit or a full disk each count toward `maxAttempts`, so a broken login would park the whole queue. The engine needs an outcome that refuses further runs without counting, and a failed login probe should hold item runs. | 2 (done in 0.14.0) |
| The probe treats "the model said exactly OK" as "the login works". A result object already proves the login. A probe that fails once is not retried until the next UTC day. | 2 (done in 0.14.0) |
| `doctor` looks for an API key only in the shell, not in Claude Code's own settings (`env.ANTHROPIC_API_KEY`, `apiKeyHelper`). | 2 (done in 0.14.0) |
| `_settle` and `set_stage` replace the whole `factory` object on a stage change, which would wipe the triage verdict, decisions, branch and PR link. `next` can only return a stage name, `validate` does not receive the item, there is no shape for the code stages (`verify`, `merge`), and 0.13.0 rejects unknown `factory` keys. | 3 (done in 0.15.0), except the shape of a code stage, which moved to 5 (done in 0.17.0: `run` and `limit` in place of `spec`) |
| What the real CLI prints for an expired login, a reached limit and no network (result object or not, `api_error_status`, `apiKeySource` for the cloud providers) is still unmeasured; the holds recognise several signals and fail safe. Observe them on the pilot. | 3: no login, an unknown model and no network measured and built in (0.15.0). A reached limit, an overload (HTTP 529) and a model outside the plan moved to 5, and are still to observe on the pilot (6) |
| A hold raised on one model (a refused model, an outage on it, its limit) stops the whole factory until that model answers or the operator runs `factory resume`. Scope a hold to the model it was raised on once a probe on the configured model shows the account works: items on other models keep running, a refused model holds only its own items, and nothing is charged. This needs each stage's model known before its run, and the real CLI output for a refused model, an expired login and a time-out measured first. | 6 (moved by the front-half spec's decision 10: every stage defaults to `opus`, so scoping would change nothing yet) |
| The three-times bound can charge an item during a partial outage in which long item runs fail while the one-turn probe on the same model passes. | Accepted in 3: it costs one attempt, a parked item is visible, and un-parking is one command |
| An unexplained failure is counted when the outage that caused it is repaired before its probe runs (one tick; longer across a blackout). | Accepted in 3, for the same reason |
| The probe loads the project's own `CLAUDE.md` and project skills: 18k tokens in this repo and 36k in nibmate (measured 2026-12-17), against 3.7k in an empty folder. Decide whether the probe runs from a neutral folder, and budget each stage's run knowing its fixed cost is the project's context. | Accepted in 3 (the front-half spec's decision 11: the probe stays in the project folder, where it tests what an item run meets) |
| The file names for `local.json` and the precedents file are not fixed yet. | 4 (done in 0.16.0): `telegram.json` and `telegram-state.json` in the machine folder; `precedents.json` beside the backlog, committed |
| Parked items in the tab's "Needs you" panel are plain text, not links. | 4 (done in 0.16.0): the id opens the item |
| The launcher's own commit can fail silently (a busy `.git/index.lock`, a commit hook that needs a tool outside the job's short `PATH`): the row advances, the file stays modified, and no event says so. | 5 (done in 0.17.0): recorded since 0.15.0, and cleared when nothing is left to commit |
| A run's time limit does not count time the computer is asleep, so a long run can wake inside a blackout window. Check the wall clock and the windows on each heartbeat. | 5 (done in 0.17.0): the heartbeat checks both, and a run past its limit by the wall clock is interrupted |
| A tick ended by SIGTERM (`factory launchd uninstall` during a run) leaves its run to the project's next tick, and there is none after an uninstall. Handle SIGTERM in `factory tick` and end the run. | 5 (done in 0.17.0): the tick ends its run, recorded as interrupted |
| The launchd job runs at `ProcessType: Background`, and its runs inherit that priority. | 5 (done in 0.17.0): `Standard`; `doctor` says to install an older job again |
| This repo's own job is pinned to the working tree its stages will edit and merge into; the launcher would run whatever `factory.py` is on disk between two ticks. Run the job from a separate clone before the first stage that writes code. | 5 (done in 0.17.0): `doctor`'s `job` line fails while build is not `off` and the job's code is inside the repository it builds |
| The launchd job is pinned to the path of the `backlog.py` it was installed from. `doctor` now reports a job that runs another copy, but an upgrade still needs `factory launchd <path> install` again. Decide whether the job should find the newest installed copy at run time. | 2 (done in 0.14.0) |
| The brief's text reaches the build agent. A model that read backlog text proposed it, so the build stage must treat the item as data, as it must anyway. (From sub-project 3.) | 5 (done in 0.17.0): the brief reaches the build only inside `input.json`, and what a steered build can do is bounded by the sandbox and the checks on its branch |
| The one-way-door check on the finished diff, against `oneWayDoors.paths`. (From sub-project 3.) | 5 (done in 0.17.0): part of the build's checks, recorded as `build.door` |
| The intake count becomes "waiting on the operator" (decisions, PRs to merge, parked) once items can move past triage unattended. (From sub-project 3.) | 5 (done in 0.17.0): the intake counts items in flight, and the rest wait on the operator |
| A build run spends on up to three model families, because the execution skill picks `sonnet`, `opus` or `fable` for each sub-agent. The reserve and share checks look only at the run's own model, and a hold records only that one. Budget a build from triage's `complexity`, and check every family it may use. (From sub-project 3.) | 5 (done in 0.17.0): one model per build, from triage's complexity, and no sub-agents |
| Telegram notices for refusals and holds (from the governor spec). (From sub-project 4.) | 4 (done in 0.16.0): an alert for a parked item, a hold only the operator can end, and a launcher commit git refused |
| The front half's two shares count "Groom again" on an out-of-date card, and a split or merge the operator carried out by hand, as disagreements (a finding of the 0.15.0 review). (From sub-project 4.) | 4 (done in 0.16.0) |
| The Ready list does not show an item's open questions. (From sub-project 4.) | 4 (done in 0.16.0): the Ready rows show how many decisions and assumptions an item carries |
| Triage scores the item as revised; "accept without the groom changes" keeps that route. (From sub-project 4.) | 5 (done in 0.17.0): such a route is lowered to `operator-merges` |
| Records on `done` rows are never pruned. (From sub-project 4.) | 6 (retention) |
| A recorded door never goes away after the config drops it. (From sub-project 4.) | 5 (done in 0.17.0): `factory clear-door` |
| The "launcher could not commit" fact is cleared only by a later launcher commit. (From sub-project 4.) | 5 (done in 0.17.0): cleared when nothing is left to commit |
| Damping for prioritise `on`; a job that fails for a standing reason runs twice a day. (From sub-project 4.) | 6 |
| A pull request whose base moved since the build is never merged by the factory; verifying again on the new base would let it. (From sub-project 5.) | 6 |
| Comments and reviews on a pull request are not read. (From sub-project 5.) | 6, with the auditor |
| Nothing proposes the auto-merge classes from the record of what was merged unchanged. (From sub-project 5.) | 6 (done in 0.24.0): the weekly note can, after ten in a row |
| A project whose tests need the network or Docker verifies unconfined. (From sub-project 5.) | 6 |
| A pull request reopened on GitHub after its record was closed is not seen again. (From sub-project 5.) | 6 |

## Out of scope

- A cloud runner, and any requirement that factory state be reproducible from a fresh
  clone.
- More than one model run at a time per project.
- An agent that directs other agents while they run.
- Free-text answers and general commands over Telegram.
- Automatic downgrade to a cheaper model when a share is spent.
- Automatic widening of the auto-merge list.
- Hidden scenario tests kept away from the build agent. The first version relies on
  `main`'s copy of existing tests, the profile's commands and the reviewer.
- Market holidays in blackout windows.
- Staggered start times for the launchd jobs. The run slot makes ticks that fire together
  harmless, and an offset would not keep long runs apart.
- A machine-wide blackout window. Each project sets its own; a window on one project
  does not stop another project's factory on the same computer.
- Version bumps and releases by the factory.

## Not yet verified

Claude Code behaviour here comes from documentation read on 2026-12-13, not from runs.
The report's last section lists thirteen items that need a live test. Each is assigned to
the sub-project that depends on it in the table above; none is assumed by this spec to
work.
