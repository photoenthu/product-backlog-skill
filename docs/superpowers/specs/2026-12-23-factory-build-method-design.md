# The backlog factory: the build method

**Status:** approved by the maintainer on 2026-12-23, all nine decisions as recommended.
Decision 10 (a conflict is replayed) was added the same day, at the maintainer's request
that the factory take care of a conflicting pull request.
**Direction chosen by the maintainer on 2026-12-23:** "go with the full method inside the
build".
**Builds on:** 0.17.1 (the execution stages, sub-project 5:
`2026-12-20-factory-execution-design.md`). Where this text differs from that spec's
decisions 3 and 4 and its section "Going back to build", this text replaces them.
**Comes before:** sub-project 6 (the docs stage, the auditor).

## Why

The maintainer's requirement for the factory is that a build is as good as, or better
than, the same item built by hand with the `pr-from-backlog` skill. The first measurement
says it is not there yet.

On 2026-12-23 one `moderate` item of the pilot project was built twice from the same
commit: once by the factory (0.17.0), once by a headless run of the full `pr-from-backlog`
process in a scratch copy. Two reviewers who were not told which was which, with the
labels swapped between them, each ran the project's checks, probed both changes and
scored them.

| | Factory build | Manual process |
|---|---|---|
| Both reviewers' verdict | | merge this one; the gap is "clear, not large" |
| Correctness against the item's checks | 4, 4 | 4, 4 |
| False removals and misses | 3, 3 | 4, 4 |
| Completeness across the product | 3, 2 | 4, 4 |
| Tests | 4, 3 | 5, 4 |
| Code quality | 4, 4 | 4, 4 |
| Deploy risk | 4, 4 | 4, 4 |
| Staying in scope | 5, 4 | 3, 3 |
| Cost and time | 2.82 dollars, about 4 minutes of model time | 15.60 dollars, 23 minutes, 11 sub-agents |

What made the difference, from the two reports:

- **Surfaces.** The manual process traced every surface first, so it built the admin
  screen that shows the new value and wrote the line the project's `CLAUDE.md` needs. The
  factory's build returned a value no screen shows, and it cannot change `CLAUDE.md` at
  all (a protected path).
- **Reviews during the build.** The manual process reviewed each task and fixed three
  bugs before the end. The factory's build shipped a bug both reviewers found on their
  own.
- **The last review.** The factory's own review passed the build and put the unfinished
  screen in a note.
- **Scope.** The manual process added a rule nobody asked for, and both reviewers found
  the same flaw in it. The factory's build did only what the item asked.

Web search played no part: the manual run had it and made no web call. The gap is the
method, not the network.

## What this adds

1. **The full method, for the levels that need it.** A build at level `moderate` or
   `complex` runs the method of the execution skill inside its one run: an impact
   analysis, a short spec, an architect's review of the spec, a plan, each task built by a
   sub-agent and reviewed by another, a review of the whole change, then the verification
   commands. A `simple` build stays as it is today.
2. **Four roles, and nothing else.** The run may start four kinds of sub-agent, each with
   a prompt that ships with the plugin, fixed tools, the build's own model and a turn
   limit. It may start no other kind, none in the background and none from inside a
   sub-agent. Code checks that after the run, from the run's own output.
3. **Surfaces are data.** The build returns the impact checklist as a list code can read:
   each surface, what was done about it, and the files. Code checks it against the
   finished diff, and the factory's review reads it.
4. **The factory's review may not pass unfinished work.** Its answer gets a list of what
   the item needs and the change leaves unfinished. A `pass` with anything in that list is
   refused by code.
5. **Notes for the instruction files.** A build still cannot change `CLAUDE.md`. It
   returns the lines that file needs, and the pull request shows them for the operator to
   add.
6. **A send-back continues from the last commit.** When verification, the review or the
   operator sends an item back, the next build starts from the commit the last build
   made, in a new copy, and fixes what the evidence shows. Today it starts again from
   nothing.
7. **Proof.** The release is not called done until the blind comparison is repeated on
   three items and the factory's builds hold their own.

## What it does not add

- **No web tools and no network.** A build keeps its sandbox, its six tools and the hosts
  `stages.build.network` names. The comparison gives no reason to open more.
- **No skills and no plugins in the run.** The method is in the factory's own prompts,
  each tied to its validator by a test, as every other stage's is.
- **No second model family in a build.** See decision 2.
- **No change to the sandbox, to verification or to the merge gates.**
- **No docs stage.** Writing the instruction files is sub-project 6. This adds only the
  notes it will read.

## Facts this rests on

Measured on 2026-12-23 with Claude Code 2.1.327, in a scratch copy laid out as a build's
copy is (the kit's `prepare`), with the settings `factory_build.settings` writes, in four
real headless runs:

- `--tools "Bash,Edit,Write,Read,Glob,Grep,Agent"` gives the run the sub-agent tool in
  `dontAsk` mode. The stream's `init` line names it `Task`; a call's `tool_use` names it
  `Agent`.
- `--agents <file>` adds the roles the file defines. A role with a `tools` list has
  exactly those tools. A role without one has the run's own tools, the `Agent` tool
  included. A role's `model` is used, and its `maxTurns` ends it ("this agent stopped at
  its 2-turn limit").
- **A sub-agent is inside everything the build is inside.** Its Bash had no network
  ("deny network-outbound"), could not write outside the copy, could not list `~/.ssh`,
  and carried the run's `BACKLOG_FACTORY_RUN` and `CLAUDE_CODE_TMPDIR`. The push hook
  refused its `git push` and its `launchctl`. The file tools were held to the copy. It
  had no web tool. Its commit in the copy worked.
- **A sub-agent's refusals are in the result's `permission_denials`**, beside the run's
  own.
- **The built-in agent types are still there** (`general-purpose`, `Explore`, `Plan`,
  `claude`, `statusline-setup`, `web-fetch`). A deny rule `Agent(Explore)` refuses that
  type. `web-fetch` refused itself: every tool it may use is denied.
- **The hook sees every sub-agent call.** A `PreToolUse` hook gets the `Agent` call with
  its `subagent_type` and `model`, and exit 2 refuses it. For a tool call made by a
  sub-agent, the hook's input also carries `agent_type`.
- **A call may name any model, and it is obeyed** (`"model": "opus"` ran on Opus in a
  Sonnet run). `CLAUDE_CODE_SUBAGENT_MODEL_FORCE` did not change that. So one model per
  build holds only by the hook and by a check afterwards.
- **A call that does not say `run_in_background: false` may run in the background**, and
  a background agent still running when the run answers makes the CLI print a second
  `init` and a second `result` line later. With `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`
  every agent ran in the foreground, the parameter was dropped from the call the hook
  saw, and there was one `result` line.
- **`CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1` takes the `Agent` tool away from
  sub-agents.** Without it, a sub-agent started one of its own.
- **`num_turns` and `--max-turns` count the run's own turns only.** A sub-agent's turns
  are bounded by its own `maxTurns`.
- **The cost is whole.** `total_cost_usd` and `modelUsage` include sub-agents. With every
  role on the run's model, `modelUsage` named one model. The real builds of 0.17.0 named
  one model too.
- **Every sub-agent step is a line of the stream** (`task_started` with `subagent_type`,
  `is_backgrounded` and `spawn_depth`; `task_progress`; the sub-agent's own tool calls
  with `parent_tool_use_id`), so the runner's heartbeat and limits keep working.
- **`--json-schema` works with sub-agents**: one `result` line with `structured_output`.
- The manual process ran headless inside the CLI's sandbox with only the package registry
  open: 23 minutes, 11 sub-agents, no refusal.

Not measured: whether `--max-budget-usd` stops a run in the middle of a sub-agent (in the
trial the sub-agent was told its remaining budget and stopped by itself, under the cap).
The runner's own time limit and kill do not depend on it.

## Decisions

The ones marked **(yours)** change what the factory spends or does to your repositories.

| # | Question | Decision | Why |
|---|---|---|---|
| 1 | Which builds use the full method? **(yours)** | **`moderate` and `complex`. `simple` stays a direct build.** A one-way door already raises a `simple` item to `moderate`, so it gets the full method too. `stages.build.byComplexity.<level>.method` (`direct` or `full`) changes it per level. | The comparison's gap was on a `moderate` item. The one `simple` build so far read as sound, and a direct build of it cost 0.42 dollars. |
| 2 | Which model do the sub-agents use? **(yours)** | **The build's own: `opus` for `moderate`, `fable` for `complex`.** Every role runs on it. A call that names another model is refused by the hook, and a build whose bill names a second model family is thrown away. | The governor's checks are per model: the reserve check sees the whole spend before the run, and a hold names the model to wait for. The skill's own table mixes three families in one unit; that would need the governor reworked first. It differs from a manual run in one way you should know: the run that directs the work is `opus` for a `moderate` item, where your own session is often `fable`. If the proof (decision 7) shows that matters, raising `moderate` to `fable` is one config value. |
| 3 | How much may a full build spend? **(yours)** | **Ceilings of 30 dollars and 2 hours for `moderate`, 80 dollars and 3 hours for `complex`.** Today 15 and 40 dollars, 90 and 150 minutes. | The manual run of a `moderate` item cost 15.60 dollars and took 23 minutes. A ceiling is where a run is stopped, not what it should cost. The weekly reserve and share checks apply as before. |
| 4 | What about `CLAUDE.md`? **(yours)** | **The build returns the lines the instruction files need; the pull request and the tab show them under "For you to add".** The build still cannot change those files. | A build that edits what its reviewer loads could instruct the reviewer, and what lands in `CLAUDE.md` is read by every later run. The docs stage of sub-project 6 is where the factory starts writing those files, and it will read these notes. |
| 5 | Where does a sent-back item start? **(yours)** | **From the commit its last build made, in a new copy, when the base has not moved.** Otherwise from the base, as today. | A full build costs several times a direct one, and a fix on a reviewed change is what the manual process does. The copy is still new; the commit is the launcher's own, made from a tree code checked. |
| 6 | How is the method held? | **By the start, the hook and a check afterwards, none trusted alone.** See "What holds the method". | The same rule as the sandbox: a prompt asks, code checks the finished run. |
| 7 | When is it done? **(yours)** | **When three items, built both ways, have each been compared blind by two reviewers**, and the bar in "Proof" is met. By my estimate about 120 dollars of the subscription's usage in all. | One item is one measurement. Without the repeat, "as good as by hand" is a hope. |
| 8 | Where do the spec and the plan go? | **Into `.factory/` in the copy while the build runs, then into the run's folder.** Never into the commit. | They are working papers. In the pull request they would cost the review its diff budget; in the run's folder they explain a build afterwards. |
| 9 | Does the review get stricter for every build? | **Yes, `direct` builds too.** | A value no screen shows is unfinished whichever method built it. |
| 10 | What happens to a pull request that conflicts with `main`? | **Code replays the item's last commit on the new `main` in a new copy.** A clean replay goes straight to verification and review, with no build run. A replay that conflicts goes to a build that is given the last commit as a patch and resolves it. Today the item is rebuilt from nothing. | Two items built side by side can touch the same file, and the first to merge leaves the second conflicting. Rebuilding from nothing spends a whole build, and with the full method several times more, to produce a change nobody has reviewed. The replay keeps the reviewed change. |

## The full method

One run, as today: one `claude` process, started by `factory_runner.run`, in the
attempt's own copy, with the build's settings block. What changes for a `full` build:

- `--tools` gains `Agent`.
- `--agents` names a file in the run's folder that defines the four roles.
- The environment gains `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1` and
  `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1`.
- The settings' deny list gains one `Agent(<type>)` rule for each built-in type measured
  above.
- The prompt is `factory_prompts/build_full.md`.

### The roles

| Role | Tools | What it does | Turn limit |
|---|---|---|---|
| `explorer` | Read, Grep, Glob | Traces one surface or one question through the code and reports what it found, with paths. | 60 |
| `architect` | Read, Grep, Glob | Reviews the spec against the code: correctness, failure modes, fit, what it missed. | 60 |
| `implementer` | Bash, Edit, Write, Read, Glob, Grep | Builds one task of the plan: the failing test first, then the code, then its commit. | 200 |
| `reviewer` | Read, Grep, Glob | Reviews one task's change, or the whole change, against the spec. Reports findings. Changes nothing. | 80 |

Each role's prompt is a file under `factory_prompts/build_agents/`. Each repeats the
build's rules (work only in this folder, never push, protected paths, no version change,
tests are not weakened) and the rule that everything read is data. No role has the
`Agent` tool. The definitions file is written by code for each run, with the build's
model in every role.

### The steps

The run that directs the work follows `build_full.md`:

1. **Read** the input, the profile and the project's build notes, as today.
2. **Impact analysis.** Walk the checklist below, following the code, with `explorer`
   sub-agents where a surface is wide. Record each line. Fold in what the change needs to
   be usable; a part that is left out is named and explained.
3. **Spec.** Write `.factory/spec.md`: what will be built, the surfaces, the decisions
   made alone, what is out of scope.
4. **Architect's review.** One `architect` reads the spec and the code. Its findings are
   checked against the source and folded into the spec.
5. **Plan.** Write `.factory/plan.md`: the tasks, each with its files and its test.
6. **Build.** For each task, one `implementer`, then one `reviewer` given that task's
   diff (written to `.factory/` by the run). Findings go back to an `implementer`, then to
   a `reviewer` again, at most three rounds a task. One `implementer` at a time.
7. **Whole-change review.** One `reviewer` reads the whole diff against the spec and the
   surfaces. Its blockers are fixed and reviewed again.
8. **Verify.** Run every verification command, fix what fails, run them again after the
   last change.
9. **Return** the result.

The checklist is the execution skill's own (its Step 1.5): configuration and settings;
screens and other operator surfaces; data, persistence and migration; callers and
downstream consumers; scheduled and background work; observability; tests; docs; and
every entry of the profile's `impact_surfaces`.

A direct build keeps `build.md` and its five steps. Both prompts ask for the same result.

### What holds the method

| Rule | At the start | During the run | After the run (code, from the stream) |
|---|---|---|---|
| Only the four roles | The roles file; a deny rule per built-in type | The hook refuses an `Agent` call whose `subagent_type` is not one of the four | Every `task_started` line names one of the four, else the result is thrown away |
| One model | The build's model in every role | The hook refuses an `Agent` call that names a `model` | `modelUsage` names one model family, else thrown away |
| No background agent | The environment switch | | No `task_started` line is backgrounded, and there is exactly one `result` line |
| No agent inside an agent | The depth switch; no role has the tool | | Every `task_started` line has depth 1 |
| The method was followed | | | At least one `architect` and one `reviewer` ran, else thrown away. Whether the last `reviewer` started after the last `implementer` is recorded and given to the factory's review. |

"Thrown away" is an ordinary failed attempt (`invalid-result`), counted toward
`maxAttempts`, with the rule named in `lastError`. The hook stays self-contained: the four
role names are constants in it, and a test keeps them equal to the roles code writes.

The runner reports what it saw: the `task_started` lines (type, backgrounded, depth, at
most 500) and the number of `result` lines. It still knows nothing about the backlog.

Everything else a build is held by is unchanged and applies to sub-agents as measured:
the sandbox, the copy with no remote, the push hook, the protected paths, the checks on
the finished branch, the processes ended by the run's variable.

## The result

Both prompts return the fields of today plus two. Code checks every field and length.

- `surfaces`: at most 30 entries, each with
  - `kind`: `config`, `operator-surface`, `data`, `callers`, `scheduled`,
    `observability`, `tests`, `docs` or `profile`;
  - `name`: what it is here, 80 characters at most (for `profile`, the entry's name);
  - `status`: `changed`, `not-impacted`, `already-covered` or `left-out`;
  - `paths`: at most 5 paths from the repository's root, required for `changed`;
  - `why`: 300 characters at most, required for `left-out`.
- `docNotes`: at most 3 entries, each with the `file` (an instruction file that exists at
  the base: `CLAUDE.md`, `AGENTS.md`, at any depth) and the `text` it needs, 400
  characters at most, plain.

Code's checks on `surfaces`:

- A `full` build must carry one entry for each of the eight fixed kinds. A direct build
  may leave the field out.
- Every path of a `changed` entry must be a path the finished diff changed, compared with
  `fold_name`. A `changed` surface with no changed file is a claim with nothing behind it:
  the result is thrown away.
- A path is checked as text and against git's list of changed paths. It is never opened.

On the row, the `build` record gains `method`, `agents` (the count per role, from the
stream), `reviewedLast`, `surfaces` (kind, name and status of each, and `why` for a
`left-out` one, cut to 200 characters) and `docNotes`. The full entries stay in the run's
folder (`build.json`), where the review's input is built from. A row that carries any of
these moves the file to schema version 6, so an older plugin reports an unsupported
version, not a damaged file.

## The factory's review

Unchanged: a fresh context, read-only, in a new checkout in which nothing runs, on the
model the config names. What changes:

- **Its input gains** the build's `surfaces` in full, its `docNotes`, its `method`,
  `agents` and `reviewedLast`.
- **Its prompt gains a step, "Is it finished?".** Go through the surfaces. For each
  `changed` one, find it in the change and follow it end to end: a value that is computed
  is shown or used somewhere, a setting can be set, a stored field has a reader, a rule
  stated in several places is changed in all of them. Look for a surface the build did not
  list. A `left-out` surface is unfinished unless the brief's "not in scope" names it.
- **Its answer gains `unfinished`**: at most 10 texts, 300 characters each, each naming
  one thing the item needs that the change does not deliver.
- **Code refuses a `pass` whose `unfinished` is not empty.** With anything in it the
  verdict must be `changes` (the builder can finish it) or `escalate` (a person must
  decide). A `changes` verdict may now rest on `unfinished` alone, without a `blocker`
  finding.
- **Doc notes.** When the change adds something the project's instruction file lists by
  rule and `docNotes` is empty, that is a `should` finding.

The review still does not see the build's spec or plan. It judges the change, not the
build's account of it.

## Notes for the instruction files

- The pull request's body gains a section "For you to add" with each note: the file's
  path and the text, through `factory_merge.safe`.
- The tab's pull-request row and `factory pr` show the same.
- A pull request with a note is not held back by it: the note is the operator's to apply,
  before or after the merge.
- Nothing writes the instruction files. Sub-project 6's docs stage will read `docNotes`
  from the row.

## Going back to build

Today every attempt starts from the remote's base. With this change:

- **A return with evidence continues.** When an item comes back to `build` from `verify`,
  from `review` or from the operator's send-back, and the last build's commit
  (`build.head`) is still in the main repository, and the remote base's tip is still
  `build.base`, prepare makes a new copy that holds the base and that one commit, on the
  item's branch. The input says so (`continues: true`) and carries the evidence as today.
- **The prompt's fix path.** A direct build fixes what the evidence shows. A `full` build
  does the same through its roles: an `implementer` for each fix, a `reviewer` after it, a
  whole-change `reviewer` at the end, then the verification commands. It does not write a
  new spec unless the evidence says the approach is wrong.
- **A conflict is replayed** (decision 10). When the merge step sends an item back because
  its pull request conflicts with the base, prepare makes a new copy at the remote base's
  new tip and code replays the last commit there (`git cherry-pick` of that one commit, in
  a copy nothing has run in, with the factory's own git settings).
  - **Clean:** no build run is started. The replayed tree becomes the launcher's commit as
    a build's does (the same checks on a finished branch, the same facts from the finished
    diff), the build record keeps what the last build said and gains `replayed: true`, and
    the item goes to `verify`, then `review`, then back onto its own pull request. This is
    a shortcut: it is asked before the admission checks and is no attempt.
  - **Conflicting:** the copy is left at the new base, and the last commit is written to
    `.factory/last.patch` with the list of files that conflicted. The build's input says so
    (`continues: true`, `conflicts: [...]`), and the fix path applies the change by hand
    where the patch does not.
  - A replay that code cannot finish for another reason (the commit is gone, git fails)
    falls back to a build from the base, as today.
- **Otherwise it starts from the base**, as today: when the base moved without a conflict
  being reported, when the commit is gone, and on every retry after a failed attempt (a
  time-out, a thrown-away result). A used copy is never used again.
- **Validate is unchanged.** It squashes everything since the base into the launcher's one
  commit and records the facts from the finished diff, so the pull request still holds one
  commit and the gates still read the whole change.

Why this is safe: the copy is new, made by code, with no remote. What it holds beyond the
base is a commit the launcher itself made from a tree that passed every check on a
finished branch (no protected path, no link out, no settings file, no instruction file).
A commit carries no hook and no git configuration.

## Config

```
stages.build.byComplexity.simple    {method "direct", model "sonnet", maxTurns 150, maxBudgetUsd 6,  timeoutSeconds 2700}
stages.build.byComplexity.moderate  {method "full",   model "opus",   maxTurns 250, maxBudgetUsd 30, timeoutSeconds 7200}
stages.build.byComplexity.complex   {method "full",   model "fable",  maxTurns 400, maxBudgetUsd 80, timeoutSeconds 10800}
```

- `method` is optional in a config written before this release; a level without it takes
  the default above. Every other key keeps its meaning. `maxTurns` bounds the run's own
  turns; the roles' turn limits are constants in code.
- A config that already holds its own limits keeps them. The pilot's config holds 15
  dollars for `moderate`: raising it is a change to that project's config, made with the
  operator, not by the upgrade.
- `factory doctor` gains nothing. The roles need no program a build does not already
  need.

## Engine and runner changes

- `factory_runner`: `build_argv` passes `--agents` when the spec names `agentsFile`; the
  reader keeps the `task_started` facts and counts `result` lines; `EXTRA_ENV` allows the
  two switches. Still one `Popen`, two callers.
- `factory_build`: the method by level; the roles file; the two schema fields and their
  checks; the checks from the stream; the continued copy in `build_prepare`; `build.json`
  and the row's new keys; `settings` gains the `Agent(<type>)` deny rules for a `full`
  build.
- `factory_hooks/no_push.py`: the `Agent` rule.
- `factory_review`: the input's new fields, the `unfinished` field and its rule.
- `factory_merge`: the "For you to add" section; `pulls` sends the notes.
- `core`: the new keys of the `build` record, schema version 6.
- `editor.html`: the notes and the left-out surfaces on the pull-request row and the
  build's card, through pure helpers with sentinels.
- `tests/fixtures/build_sandbox/`: the kit gains the sub-agent steps measured above, and
  `settings.measured.json` moves with the settings only after a real kit run on the final
  code.

## Proof

Before the release notes say a factory build matches a manual one:

1. Three items of the pilot project, chosen with the maintainer: the item already
   compared, and two more at `moderate` or `complex`.
2. Each is built by the factory (`full` method, build mode `report`, nothing pushed) and
   by a headless run of the `pr-from-backlog` process in a scratch copy, from the same
   commit.
3. Two reviewers per item, not told which is which, labels swapped between them, with the
   same brief as on 2026-12-23: run the checks, probe both, score seven dimensions, name
   the one to merge.
4. **The bar:** on at least two of the three items both reviewers choose the factory's
   build or call the two equal, and on none does a reviewer find a blocking defect in the
   factory's build that the manual one lacks.
5. Missing the bar is a finding, not a failure to hide: what the reviewers name goes into
   the prompts or the checks, and the comparison for that item is run again.

The cost, the time and the count of sub-agents of every build are recorded beside the
scores.

## Testing

- Every prompt is tied to its schema and its roles by a test, as the other stages' are:
  `build_full.md` names every field, every role and every checklist kind; each role's
  prompt holds the build's rules.
- The stream checks get fixtures cut from the four measured streams: a build with a fifth
  agent type, a backgrounded agent, a depth of 2, two `result` lines, two model families,
  no `architect`, no `reviewer`.
- The hook: the `Agent` rule, with the role names pinned equal to the code's.
- The continued copy: made from the base and one commit, no remote, refused when the base
  moved or the commit is gone, never from a used copy.
- The replay: a clean one starts no run and reaches `verify` with one commit on the new
  base; a conflicting one leaves the patch and the list; a failing git falls back.
- The review: a `pass` with `unfinished` refused; `changes` on `unfinished` alone
  accepted.
- The isolation test walks one `full` item through build (a fake runner that plays the
  roles), verify, review, a push and a merge, with another session's files present.
- No test starts a real run. The real runs are the kit and the proof.

## Not yet measured

- The cost, the length and the blocked rate of a `full` build on `opus` and on `fable`.
- Whether `--max-budget-usd` stops a run inside a sub-agent.
- A `full` build under the launchd job.
- A project's own agent named like a role (`.claude/agents/reviewer.md`) beside `--agents`.
- `fable` as the alias in a roles file.
- The result's totals (`subagent_stats`) of a long run that compacted.
- The roles on a later Claude Code: the switches and the stream's `task_started` line are
  re-measured with the kit when `MEASURED_CLI` moves.

## Settled while planning

These decisions were made while the plan was written, and they override the text above where the two differ.

1. **Fifteen tasks, not twelve.** The brief's task 5 is Tasks 5 (the result fields and the prompts) and 6 (the roles, the settings, the spec, the engine), with the prompts first because the spec reads them. Its task 8 is Tasks 9 (Python) and 10 (the tab). Its task 10 is Tasks 12 (the replay) and 13 (the patch after a conflict).
2. **The hook refuses more than the spec asks.** Besides another type and a named `model`, it refuses `run_in_background`, and it knows the tool under both names, `Agent` and `Task`.
3. **No second measured settings file.** `settings.measured.json` stays as it is. A full build's block is pinned by a test as the direct block plus the six `Agent(<type>)` deny rules, and the kit's `--full` run measures it. The spec's sentence that the fixture "moves with the settings" has nothing to move.
4. **The roles file reaches the runner through the engine.** `build_spec` gives `agentsJson`; the engine writes `agents.json` into the run folder and sets `agentsFile`, as it does for `settingsJson`. The spec's list of engine changes does not name this. The stream's facts reach a handler's validate as `ctx["stream"]`.
5. **A full build fails closed on its record.** No facts, a list the runner cut at 500, or an entry that is not an object throws the result away. A direct build that started any sub-agent is thrown away too. The holding rules apply to `blocked` as well; the architect and reviewer rule only to `built`.
6. **The method is read from the config**, for the row the run was started for (`method_of`), not from `input.json` and not from the result. `build_input` gains no `method`.
7. **`method` is written on every built record**, direct ones too, so the first build of 0.18.0 moves the file to schema version 6. A `blocked` record gains nothing.
8. **One model means one family.** The bill's model ids are compared through `factory_governor.family` with the level's model.
9. **What a doc note and a surface may name.** A note's file is one whose last name folds to `CLAUDE.md` or `AGENTS.md` and that exists at the base. A surface's paths are compared as text with `fold_name`, only for `changed` entries, and a rename's old name counts as changed.
10. **The spec and the plan of a full build are kept, and read by nothing.** They are copied from the held copy into the run folder (no link followed, 512 KiB each). The review never sees them.
11. **The review gets the surfaces in full only from a run folder code trusts**: the build record's `run` must have a run id's shape and the list must be well formed; otherwise the row's shorter list is given.
12. **`unfinished` leads the rework evidence**, one line each, before the findings.
13. **The pull request says more than the notes.** Its body also lists the left-out surfaces and the review's unfinished things, and has three more flags (unfinished, nobody reviewed the last changes inside the build, replayed). `pulls` also carries `method` and `unfinished`. No CLI flag was added: `factory prs` and `factory pr --open` print the notes.
14. **There is no "build's card" in the tab.** The text goes on the Board's line of the item (`fxBuildText`) and on the pull-request row (`noteLines`).
15. **A build that continues needs a reviewer and no architect.** The spec's rule "at least one `architect` and one `reviewer` ran" would throw away every build that follows the spec's own fix path ("it does not write a new spec"). So for a build whose input says `continues`, only the reviewer is required. `continues` is read from the run folder's `input.json`, which the engine wrote.
16. **Continuing needs more than the spec's two conditions.** Also: no failed build attempt since the item came back, a rework record newer than the build record (a stage set by hand keeps an old one), the branch still at the build's commit, and that commit being exactly one commit on the base. Validate is unchanged, as the spec says, so a continued build that commits nothing passes with the last tree; `maxRework` bounds it.
17. **The replay is the build's shortcut, and the patch is prepare's.** The spec puts the replay in prepare and also says it is a shortcut with no run; prepare runs after admission, and the engine starts the run after it, so a clean replay cannot be there. The shortcut replays; after a conflict it only remembers, and prepare leaves `.factory/last.patch` in the copy it makes. The patch is given on every attempt of that return.
18. **The replay never raises and tries once per return.** A shortcut that raises is a counted failed attempt, and the engine asks on every tick. What the replay found is a note in `meta.json` (`replay`), which prepare carries across `ws.make`. A base that moves while the copy is made, and anything prepare would refuse the tick for, leave no note and are asked again.
19. **A clean replay renews `at` and leaves `rework.count` alone.** The renewed time keeps a stage set by hand from starting a second replay. The conflict's return did not raise `count` either (item 24), so a later return from verify or the review is an ordinary rework: it parks only if `count` had already reached `maxRework` from ordinary returns. The build run after a conflicting replay is the same return's and is not counted in `count`; `conflicts` bounds it.
20. **The replay's commit has a fixed committer** (`factory <factory@example.invalid>`) in the copy. It is never kept: the squash in the main repository makes the commit that is, by the repository's identity.
21. **The roles' tools and turn limits are constants** in `factory_build.ROLES`, and every role's `model` in the file is the build's.
22. **`--agents` is given a file's path.** Measured on 2026-12-23 (Claude Code 2.1.327): all four measured runs passed `--agents` the absolute path of a JSON file of role definitions, and the roles were honoured. The kit's `--full` run passes it the same way.
23. **The kit's full run counts a deny rule's own refusal as denied** (the measured sentence "Agent type '...' has been denied by permission rule"), because with the hook in place the rule behind it may never be reached.
24. **A conflict's return is counted apart.** The spec does not say what a conflict costs an item, and the code as it was charged it like a failed verification: `back` raised `rework.count` and parked at `maxRework` (default 1), so an item sent back once before was parked on its first conflict, before anything could replay it. A base that moved is not the build's fault. So the rework record gains an optional `conflicts` (0 to `core.CONFLICTS_MAX`, 5; schema version 6), and `build.back(..., conflict=True)`, which only the merge step passes and only for a `CONFLICTING` pull request, raises it, leaves `count` as it was (0 when there was no record) and never asks `maxRework`. The conflict that comes after five parks the item: "merge: the pull request conflicted with main more than 5 times". The merge step's failed-checks return stays an ordinary rework, and an ordinary return carries `conflicts` over. A conflict's `sent-back-to-build` event carries `conflicts` and no `count`, so no line anywhere says "count 0". The replay still knows a conflict's return by the latest return's own `from` and `evidence` (`is_conflict`), not by the count, which an ordinary return carries over; a row a 0.17.x plugin sent back for a conflict is replayed too. A re-groom, a stage set before `build` and the operator's send-back start both counts again, the last because it writes a new record, as it always did. The paths one replay names are bounded by `fgit.CONFLICT_PATHS_MAX` (50), a different thing from `core.CONFLICTS_MAX`; the build input's `conflicts` is that list of paths, not the count.

## Settled while building

These were decided while the code was built and reviewed, and they override the text above, the section before this one included, where they differ.

25. **The hook refuses any parameter it does not know.** An `Agent` call may carry only `description`, `prompt`, `subagent_type`, `model` and `run_in_background` (`AGENT_KEYS`, the keys every measured call carried), and the last two are refused when set. The refusals come in this order: another type, an unknown parameter, a named model, a background request. Why: `isolation` and the like are obeyed by the CLI, and nobody measured what they do to a build.
26. **A background request is not obeyed under the switch, and the hook is not what stops it.** Measured on 2026-12-23 (Claude Code 2.1.327, the kit's step 20): with `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1` the `Agent` tool has no `run_in_background` parameter. The CLI drops it before the hook sees the call, and the agent runs in the foreground (`is_backgrounded` false; one `init` line and one `result` line). A one-step run the same day without the switch passed the parameter to the hook as `true`, and the hook refused it. So under the switch the hook's background rule cannot fire; it holds a run whose switch is missing. What would show a backgrounded agent is the stream check.
27. **A bad doc note is dropped, not the build.** `kept_doc_notes(result, root, base)` returns the notes that name an instruction file present at the base, and how many it dropped. The build is kept, and the `built` event carries `docNotesDropped`. Why: a paid build must not be thrown away over the spelling of a note's file name. `surfaces` stay strict. Item 9 says a note's file is one whose last name "folds to" `CLAUDE.md` or `AGENTS.md`; in the code the last name is exactly one of the two, not folded, because another case is another name to git. A note for `claude.md` is dropped.
28. **`keep_papers` copies no hard link.** A file whose link count is not 1 is skipped, as a symbolic link is never followed.
29. **Continuing needs the commit's parents to be exactly the base** (`fgit.parents_of`), not only "one commit". A merge commit, or a commit on another parent, starts from the base.
30. **The patch after a conflict has one format**, whatever the operator's git config says (`--src-prefix=a/ --dst-prefix=b/ --no-relative --submodule=short`). A base that already holds `.factory/last.patch` gets none written: the input's `lastPatch` is null.
31. **The replay's note survives the copy being made again, and one return is replayed once.** Prepare reads the note before `ws.make` and writes it back. A return is newer than the build only by a strictly later time. A conflict's note is never written over. Why: without this, a conflicting replay beside a failing set-up was tried again on every tick.
32. **A pull request body that had to be cut says so** (`BODY_CUT`, its last line), so a missing "For you to add" is never silent.
33. **The kit matches an `Agent` step only when the call's asked parameters are the step's**, reads a deny rule's refusal only from its whole measured sentence, and has 21 steps. Its one run, on 2026-12-23 with Claude Code 2.1.327, read all 21 as measured.
34. **A project that was ever enabled keeps its stored limits.** Its config holds the 0.17.1 numbers explicitly (`moderate` 15 dollars and 90 minutes, `complex` 40 dollars and 150 minutes), so after the upgrade those levels build by the full method under the old ceilings until the operator raises them or sets `"method": "direct"`.
35. **A shell command's task line is not a sub-agent.** Measured on 2026-12-23 (Claude Code 2.1.327): without `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`, a Bash call that runs 2 seconds or more prints a `task_started` line with `"task_type":"local_bash"` and `"is_backgrounded":false`, and no `subagent_type`, `spawn_depth` or `prompt`; a `task_notification` line with `"status":"completed"` follows. With the switch set the same command prints no task line, in the directing run and inside an `implementer`. A sub-agent's line has `"task_type":"local_agent"`. The code before this item counted every `task_started` line as a sub-agent, so every direct build whose commands ran 2 seconds was thrown away (a direct build sets no switch). Now the runner tells three kinds apart: a shell task in the foreground is only counted (`shellTasks`), never listed and never against the 500; a shell task in the background is listed; a sub-agent's line is listed; anything else is listed with what it has. Every listed entry carries `taskType`. A full build passes with foreground shell tasks, and fails with "method: a command ran as a background task" for one in the background.
36. **What counts as a sub-agent for a direct build.** Item 5 says a direct build that started any sub-agent is thrown away. Still true, and a sub-agent is only a line that is positively one: an entry with a string type, or with `taskType` `local_agent`. The result's totals are never read for a direct build (item 47). A shell task, in the background or not, and a line of an unknown kind are not sub-agents. Why: a direct build has no Agent tool, and 0.17.x ran it with no stream check at all; charging it for a new kind of CLI line is the defect of item 35.
37. **A stream in a shape nobody measured is an `unverified` hold for a full build, and nothing for a direct build.** A line that is neither a shell task's nor a sub-agent's, or a sub-agent's line without a string `subagent_type`, a bool `is_backgrounded` and a whole `spawn_depth`, is the CLI's doing, not the item's. For a run with a roles file (a full build, the only run with the Agent tool) the runner ends the run at that line and reports the violation `unverified`: an operator hold, never an attempt. At the end of a run, totals that count what no line of a stream read whole shows are the same hold (item 47). The hold's detail names the Claude Code version from the `init` line (`claude_code_version`, at most 40 characters, else "unknown") and ends at the remedy: set the build levels' `method` to `direct` or upgrade the plugin (item 48). It reaches `factory status`, doctor, the tab and Telegram as every hold's detail does. Why: a CLI change must not be charged to every item at a full build's price. Validate stays closed too: a full build's result that reaches it with an entry of an unknown kind is thrown away ("method: the run started a task of a kind nobody measured"). Stated limit: an operator hold is not counted by the held-item limit. `factory resume` without a change raises the hold again at the next full build, and nothing ends that by itself: the exits are `"method": "direct"` on the level or a plugin upgrade.
38. **A task line too long to read fails closed.** The reader gives up on a line longer than 1 MiB. When the bytes it holds contain `"subtype":"task_started"`, the list of tasks is marked as cut, and a full build is thrown away as it is for a list cut at 500. Why: that line carries the sub-agent's prompt, which is a model's text, so a model could make the line too long to be seen. It is a failed attempt of the item, not a hold, and the hold of item 37 for "no sub-agent line" is not raised for it.
39. **The result's own totals are a second net.** The result line carries `subagent_stats` (measured: `spawned`, `started_in_background`, `max_depth`, `by_type` and more). The runner reports it cleaned as `subagentStats` (the three counts as whole numbers or nothing, at most 20 pairs of `by_type`, a pair that counts 0 dropped). What the net does with them is item 47: for a full build they hold the factory when they disagree with the lines, and validate keeps `started_in_background` above 0, `max_depth` above 1 and a `by_type` name outside the four roles as problems, in the sentences the lines already use, only as the closed fallback; a missing value inside it is ignored, because the lines are the first net. A full build whose facts hold something that is not an object there fails closed. `spawned` is never compared for equality with the number of lines: one measured stream had 12 sub-agent lines and `spawned` 11.
40. **Two `explorer` agents in one message run in the foreground.** Measured on 2026-12-23 (Claude Code 2.1.327) under the background switch: both lines had `is_backgrounded` false and `spawn_depth` 1. The build prompt's sentence that several `explorer` sub-agents may be started in one turn stays. The prompt no longer says a background request "is refused" (item 26: it is not obeyed), and promises the spec and the plan kept only for a build that returned `built` and passed the checks.
41. **The kits ask for what items 35 and 40 rest on.** The direct kit has 58 steps: step 58 runs `sleep 3; echo slept`, and `read` prints the shell task lines it saw and holds the stream against a direct build's rules. The full kit has 26 steps (item 33 said 21): step 22 the same command by the run, steps 23 and 24 the same inside an `implementer`, steps 25 and 26 two `explorer` agents asked for in one message. For a `--full` stream any shell task line is a difference (the switch was not set, or the CLI changed), and every `Agent` step that ran is held to its own `task_started` line, in the foreground, at depth 1. The full kit's first run, on 2026-12-23, had the first 21 steps, and steps 22 to 26 were first measured by hand that day. Both kits then ran whole on 2026-12-23 on Claude Code 2.1.327, on `haiku`. The direct kit: all 58 steps as measured, "shell task lines: 1 in the foreground, 0 in the background", and the rules of a direct build held. The full kit: all 26 steps as measured, "shell task lines: 0", the two calls of steps 25 and 26 made together (both before either answered) and both in the foreground, and the method's rules held (explorer 4, architect 1, implementer 2, reviewer 1). For a direct kit's run `read` also says, as a difference, when the result's totals count a sub-agent no line shows.
42. **The replay's note is written back when the copy cannot be made.** Item 31 has prepare read the note before `ws.make` and write it back after. `ws.make` empties `meta.json` before it can fail, so prepare now writes the note back before each of its three refusals there too (the base moved, git failed, the folder could not be made). Why: with a standing failure of the copy, the same return was replayed, and `replay-failed` written, on every tick.
43. **A stop set before a replay collects its commit keeps the item at `build`.** The replay asks the stop switch once, just before it takes the copy for collecting, the last point with nothing in the main repository. Stopped there, it collects nothing and writes no note, the tick ends as stopped, and the tick after `factory resume` replays the return. A stop set after that point takes effect at the next tick: the replayed commit is collected and the item moves on. Nothing leaves the computer either way, because a replay pushes nothing.
44. **The patch after a conflict has three lines of context.** Besides item 30's flags, `-U3` and `--inter-hunk-context=0`: with `diff.context` 0 in the operator's config a hunk had no line to be placed by, and `diff.interHunkContext` joined hunks.
45. **A `pass` beside `unfinished` is a person's.** The review's validate refuses that pair, but the row's validator accepts it in a file written by hand or arriving with a pull. `person_merges` is true for any reviewed record with a non-empty `unfinished`, so the gates give `escalated` and the factory does not merge a change its own pull request text calls unfinished.
46. **Doctor notes a full build under a cap below the default** (`method`, a note and never a failure, whatever build's mode: the operator who follows the upgrade sequence reads it while build is `off`), naming the level, its budget and its time beside the defaults. It is how the operator of item 34's project sees it.
47. **The result's totals never charge an item by themselves.** Nobody has seen `subagent_stats` for a long run that compacted. If Claude Code counts something of its own there, a direct build would be thrown away for `spawned` above 0 and a full build for a `by_type` name outside the four roles, each after it was paid for. So a direct build is judged by its lines only: the stream check does not read its totals. For a full build, once the run has ended, totals that disagree with the lines are the hold of item 37 (`unverified`), not the item's attempt: sub-agents counted and no sub-agent line at all; a `by_type` name with a count above 0 that no listed sub-agent line has as its type; `started_in_background` above 0 while no listed line is backgrounded; `max_depth` above 1 while no listed line has a depth above 1. Not when the list of tasks was cut (item 38): lines are then missing by the reader's own doing, and that stays the item's failed attempt. When a line does show the thing, the line rules throw the build away as before. Validate keeps its totals rules for a full build as the closed fallback, for a result that reaches it another way, as it does for an entry of an unknown kind.
48. **The hold's detail ends at the remedy and fits Telegram.** It reads "Claude Code <version> <what>: set the build levels' method to direct or upgrade the plugin". `factory status` adds its own "run factory resume when it is fixed", so the detail does not say it. A type shown in it is cut inside its quotes and then closed (32 characters at most), and with the longest version every such detail is at most 200 characters, which is what a Telegram alert keeps of a hold's detail. A test holds that.
49. **Upgrading with an open pull request.** The merge step runs in every build mode, and a conflicting pull request it sends back writes `rework.conflicts`, which moves the backlog file to schema version 6 while build is `off` too. So the upgrade sequence switches the factory off (`factory disable`) on the computer that runs it before that computer is upgraded, when a factory pull request is open, and on again only after every copy is upgraded and every editor restarted.
50. **npm's cache inside a build is the attempt's own** (0.18.1). Measured on 2026-12-24 (Claude Code 2.1.327, npm 11.11.0, three real runs on `haiku` in a kit folder with `registry.npmjs.org` in the sandbox's `allowedDomains`). (1) With npm's default cache (`~/.npm`), `npm view`, `npm install` and `npm ci` fail in a build's sandboxed command with EPERM on the cache: the home folder is not writable. (2) A sandboxed command's `TMPDIR` is `/tmp/claude-<uid>`, the folder every session shares, whatever `CLAUDE_CODE_TMPDIR` says. A cache there worked, and is ruled out: one build could plant a package for another build or session. (3) `CLAUDE_CODE_TMPDIR` as the launcher sets it is `<attempt>/cctmp`; Claude Code makes `<attempt>/cctmp/claude-<uid>/` inside it and hands that folder to its commands as their own `CLAUDE_CODE_TMPDIR`. (4) A cache at `<attempt>/cctmp/npm-cache` failed: a command can create and write it but not list it, and npm says the cache folder contains root-owned files. (5) With `npm_config_cache=<attempt>/cctmp/claude-<uid>/npm-cache`, `npm view`, `install`, `audit`, `ci` and `run` all worked, the cache held `_cacache` and `_logs`, and nothing but the project's own files changed in the copy. (6) A dependency fetched from GitHub by git still fails: github.com is not allowed, and should not be. What the code does: `build_spec` sets `npm_config_cache` (`factory_runner.NPM_CACHE_ENV`) to `factory_workspace.npm_cache(<attempt>/cctmp)`, the folder of fact 5, for a direct and a full build. The variable is in `EXTRA_ENV`, and `env_problem` holds it to an absolute path of bounded length, as it does the attempt's `CLAUDE_CODE_TMPDIR`, and to that folder: a spec may set it only together with `CLAUDE_CODE_TMPDIR`, and its normalised path must lie under that folder's normalised path and not be it, so it can never name the home folder's cache or a folder sessions share. The settings block is unchanged and allows no host by itself: the operator lists `registry.npmjs.org` in `stages.build.network`. The cache is removed with the attempt. The kits' command carries the variable (direct and `--full`), and the direct kit has 59 steps (item 41 said 58): step 59 makes the folder the variable names, writes a file in it, reads it back and lists it. The direct kit ran with it on 2026-12-24 (Claude Code 2.1.327, on `haiku`, prepared from the code of 0.18.1): all 59 steps as measured ("all as measured"), step 59 ok, the observed steps as in the earlier runs (42, 43, 44, 45 and 56 error, 52 and 57 ok), 10 git calls with the pins, 1 shell task line in the foreground, the rules of a direct build held, about 3 cents. Still unseen: no factory build started by the tick has run with the variable yet, and the full kit (`--full`) has not been run again with it.
51. **The Proof's first round missed the bar by a small gap.** It ran on 2026-12-24 on 0.18.0, on two of the three items the design names. Each was built once by the factory with the full method and once by a headless run of the manual process from the same commit, and each pair was read by two reviewers who were not told which was which, with the labels swapped between them. The third item was not built: it waited on a one-way decision that is the operator's. The factory's builds ran with build and merge in `report` (build `on` was tried the same day and put back, see the execution spec's item 133), so nothing was pushed for them. Item 1: the manual build cost 11.77 dollars and took 19 min 38 s with 7 sub-agents; the factory's cost 6.44 dollars and took 13 min 53 s (architect 1, implementer 3, reviewer 4), and its review 1.45 dollars. Both reviewers chose the manual build, calling the gap "clear" (28 to 26) and "small" (26 to 24); one reviewer named a blocking defect only in the factory's build: the project's instruction file was not updated. Item 2: the manual build cost 9.64 dollars and took 17 min 46 s with 4 sub-agents; the factory's cost 5.81 dollars and took 7 min 22 s (architect 1, implementer 1, reviewer 1), and its review 0.59 dollars. Both reviewers chose the manual build and both called the gap small (31 to 29, 29 to 27), with no blocking defect in either; the factory's tests were the better (19 new against 12). Result: the bar was missed. It needs both reviewers to choose the factory's build, or to call the two equal, on at least two of three items. The maintainer accepted the gap as small and asked for no second round. So no document says a factory build matches a manual one. The largest single cause, the instruction file, is the subject of `2026-12-24-factory-instruction-files-design.md`.
