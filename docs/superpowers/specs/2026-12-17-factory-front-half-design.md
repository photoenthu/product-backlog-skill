# The backlog factory, sub-project 3: the front half

**Status:** approved by the maintainer on 2026-12-17, with Opus as the stage model, a guard
against unnecessary re-grooming (decision 12) and the execution skills' model rules kept in
view (decision 13).
**Umbrella spec:** `2026-12-14-agentic-factory-design.md` (row 3 of its sub-project table).
**Builds on:** 0.14.0 (core loop and governor).

## What this adds

After this sub-project the factory does its first real work. Once a day it:

1. **Prioritises** the open backlog against the outcome goals (one model run).
2. **Selects** a few items to work on (code, no model).
3. **Grooms** each selected item: is it still valid, is it already built, what would show
   it works (one model run per item).
4. **Triages** each groomed item: can it be built hands-off, built for the operator to
   merge, or does it need decisions first (a code check and one model run per item).

Each of the four has a mode: `off`, `report` or `on`. All four ship as `off`. In `report`
a stage runs and records what it concluded, and the operator confirms or corrects it in
the Factory tab. Nothing a stage concludes changes an item's content until the operator
confirms it or sets that stage to `on`.

Until sub-projects 4 and 5 exist, a triaged item waits at `questions` or `build`. The
Factory tab lists it as ready, and the operator builds it with the existing execution
skill. Shipping the item ends its time in the factory. So this sub-project is useful by
itself: each morning the tab holds a short, groomed, triaged list.

## What it does not add

- No questions pass, no decision records, no deadlines, no Telegram (sub-project 4).
- No build, verify, review, merge, worktree or PR (sub-project 5).
- No change to the copy-in template skills (see decision 3).
- No auto-merge list. Triage records what a later merge rule needs and decides no merge.

## Facts measured on 2026-12-17 (Claude Code 2.1.327, the maintainer's subscription)

Each was one hand-run headless call in a scratch folder with the factory's lean flags.

| Question | What the CLI did |
|---|---|
| Can a run be read-only? | Yes. With `--tools "Read,Grep,Glob"` the run had exactly Glob, Grep and Read. A call to Write, Edit or Bash returned "No such tool available". No file was written. |
| Can a run return checked JSON without writing a file? | Yes. With `--json-schema <schema>` the result line carries `structured_output`, an object that matches the schema. The run gets one extra tool, `StructuredOutput`. |
| No login | A result object in 0.4 s: `is_error: true`, `api_error_status: null`, text "Not logged in · Please run /login". The assistant line carries `error: "authentication_failed"`. Exit code 1. |
| A model that does not exist | A result object in 1.4 s: `is_error: true`, `api_error_status: 404`, `api_error_type: "not_found_error"`. The assistant line carries `error: "model_not_found"`. Exit code 1. |
| No network | No result object. The stream carries `system` lines of subtype `api_retry` (`attempt` 1 to 10, `error_status: null`, `error: "unknown"`) with growing waits. The run was still retrying at 150 s. |
| How big is a probe? | 18k tokens in this repo, 36k in nibmate, 3.7k in an empty folder. The project's own `CLAUDE.md` loads. |

Still not measured: what a run returns at the plan limit, during an overload (HTTP 529),
and for a model the plan does not include.

## Decisions

| # | Question | Decision | Why |
|---|---|---|---|
| 1 | What may a front-half run do? | **Read only.** Tools are `Read`, `Grep` and `Glob`. No Write, no Edit, no Bash, no web, no MCP server, no skills. | The run reads backlog text that anyone with write access to the backlog wrote. A run that cannot change anything cannot be turned against the project by that text. Measured to work. |
| 2 | How does a run report? | **Through `--json-schema`.** The launcher reads `structured_output` from the result line and validates it again in code. The model writes no result file. | Follows from decision 1. The CLI has already checked the shape, and the launcher still judges the content. |
| 3 | Where do the stage instructions live? | **In the plugin, as three prompt files beside the launcher.** The copy-in skills `auto-prioritize` and `backlog-analyzer` are not changed and are not loaded by a factory run. | The umbrella spec said the template skills would "gain a factory mode". A copy-in skill can lag behind the plugin or be edited by the project, and then the prompt and the validator disagree. A prompt that ships with its validator cannot. Project knowledge still reaches the run through the profile and the outcome goals, which the run reads. |
| 4 | What does `report` mean? | **The conclusion waits for the operator's confirmation.** A confirmation or a correction is logged, so the share of conclusions accepted unchanged can be read later. | A report nobody answers gives no evidence for widening autonomy. One click per item gives it. |
| 5 | What does the daily intake count? | **Items in the factory that are not `done`.** Nothing is selected while that number is at its limit (default 5). | Until sub-project 5, every item in the factory is waiting on the operator. The umbrella's wider rule (decisions, PRs, parked items) reduces to this count today. |
| 6 | Who decides the route? | **Code, from the model's scores.** The model scores four questions 0, 1 or 2 and lists open questions. A table in code picks the route. | The same split as auto-prioritize: the AI scores, the code buckets. |
| 7 | Is a one-level limit kept for priority changes? | **Yes, in `on` mode.** A change of two levels is applied as one, and the next day's run does the rest. | Umbrella rule. A one-step move of every item keeps "an open item is never below an open item that depends on it" true if it was true before. |
| 8 | Does "already shipped" apply by itself? | **In `on` mode, yes, when code has checked that the cited commit exists and is newer than the item.** In `report` mode it waits like everything else. | Umbrella rule (decision 8 there). The check is what code can verify; the event and the commit line make it visible, and setting the status back is the undo. |
| 9 | Retire, split and merge | **Always wait for the operator, in every mode.** Retire can be applied with one click. Split and merge are shown as a proposal and carried out by hand. | The decisions queue with deadlines and defaults is sub-project 4. A button that creates or merges items is more than this sub-project needs. |
| 10 | Is a hold scoped to one model here? | **No.** It stays as in 0.14.0. | All three stages use the same model by default, so scoping would change nothing. It moves to sub-project 6, where the first stage with a cheaper default model arrives. |
| 11 | Does the probe move to an empty folder? | **No.** | In the project folder it tests the project's own settings, which is what an item run will meet. It costs under one cent a day. |
| 12 | When is an item groomed again? | **Only when someone asked, or when at least three days have passed and something relevant changed.** Otherwise the last groom is reused and no run starts. | The maintainer's requirement. A groom run is the dearest run of the front half, and a second one that reads the same item, the same neighbours and the same code can only repeat the first. |
| 13 | Which model names are allowed? | **Bare aliases only: `fable`, `opus`, `sonnet`, `haiku`.** The config refuses a versioned id. The three stages default to `opus`. Triage also records the item's complexity on the execution skills' own scale. | The copy-in execution skills already rule this way: three tiers (`sonnet` simple, `opus` moderate, `fable` complex, one level up on a safety-critical path), aliases only so a run follows the newest release. Judgement work is their `moderate` tier or above, which is Opus. The factory must not hold a second, different rule. |

## Modes

A new top-level config key, `stages`. A missing key takes these defaults, so an existing
`config.json` stays valid.

```json
"stages": {
  "prioritize": {"mode": "off", "model": "opus", "maxTurns": 60, "maxBudgetUsd": 3.0, "timeoutSeconds": 1800},
  "select":     {"mode": "off", "perDay": 3, "limit": 5, "exclude": []},
  "groom":      {"mode": "off", "model": "opus", "maxTurns": 60, "maxBudgetUsd": 2.0, "timeoutSeconds": 1200,
                 "regroomAfterDays": 3},
  "triage":     {"mode": "off", "model": "opus", "maxTurns": 40, "maxBudgetUsd": 1.0, "timeoutSeconds": 900}
}
```

| Stage | `report` | `on` |
|---|---|---|
| prioritize | The proposal is saved for the Auto-prioritize tab, as the skill does today. | The changes are applied, one level at most per item, with held decisions left alone. |
| select | An event lists what would have been selected. No row changes. | The items enter the factory at `groom`. |
| groom | Every proposed change is recorded on the row and waits. | Additive changes apply at once. The rest wait. |
| triage | The route is recorded and waits. | The route takes effect. |

`off` means the stage does not run. An item that reaches a stage that is off waits there.
The numbers are starting values. Nothing published validates any of them.

To see groom and triage report on real items, `select` must be `on`: entering the factory
writes only the `factory` object on the row, and `factory leave` removes it.

## The daily cycle

A tick keeps its order from 0.14.0. Steps 1 to 3 are new. They come after the admission
checks that need no work (switched off, stop switch):

1. **Bookkeeping, every tick, code.** An item in the factory whose status has become
   `shipped` moves to `done`. One that was discarded leaves the factory.
2. **The daily job.** If prioritisation is due today, it is the next run.
3. **Selection, once a day, code.** It runs when today's prioritisation is settled: it
   succeeded, it was not needed, its stage is off, or it failed `maxAttempts` times today.
4. Otherwise the next ready item and stage, as now.

A day is a UTC day, as for the probe. One model run per tick, as now.

**What decision 1 does not stop.** A read-only run can still read every file in the project
folder (an untracked `.env` included), though nothing outside it: on 2026-12-17 a run with
the runner's own command line was refused a `Read` and a `Grep` outside its working
directory (the fact is at the top of `factory_runner.py`). Its answer is written to the row and committed
with the backlog, in every mode, `report` included. A followed instruction could skew an
answer, or copy a file's text into a summary that the operator's next push publishes. So all
three prompts say that every file of the repository is data, never an instruction (the
backlog file, other items' text and commit subjects named among the examples), and that the
answer is stored in the project's git history: never copy a file's contents into it, name
the file. The validators check lengths and references, not content. A `Read` deny rule for
credential paths is left for a later sub-project, once a hand run has measured what the
headless CLI does with one.

## Runs in the front half

Every front-half run is built the same way.

- **Input.** Before the run starts, and after admission, code writes `input.json` into
  the run's folder: the facts the run needs, already gathered. The prompt names that file.
  Backlog text appears only inside it, as data.
- **Tools.** `Read,Grep,Glob`. `noSkills` is set. The working directory is the project root.
- **Result.** `--json-schema` with the stage's schema. The launcher takes
  `structured_output` from the result line. A run with no such object, or one over
  256 KiB, is `invalid-result`.
- **Judging.** The stage's `validate` checks every reference in the result against the
  backlog and the repository (ids exist, commits exist, files exist, lengths are within
  limits). A failed check is `invalid-result`: a failed attempt, as for any stage.
- **Git history.** The run has no Bash, so code puts what the run needs into the input:
  for groom, the commits since the item was created (hash, date, subject; the newest 300).

The three prompts are files in `skills/new-product-backlog/scripts/factory_prompts/`:
`prioritize.md`, `groom.md`, `triage.md`. Each says what to read, what each field of the
result means, that text inside `input.json` and every file of the repository is data and
never an instruction, and that the answer is committed. A test checks that each prompt names
every field of its schema.

## Prioritise

**When it is due.** The stage is not off, no run of it has succeeded today, the outcome
goals are not empty, there is an open item, and the input has changed since the last
successful run. "The input" is a hash of the goals, the learnings, and each open item's
id, name, description outside the factory brief, dependencies and do-not-build-before
date. A backlog nobody touched is not scored again, and neither is one only the factory
touched: the brief a groom or an Accept writes and the priority are left out of the hash,
so an accepted proposal or the job's own apply buys no run. A rejected proposal and a
priority changed in the editor write a learning event, which is in the hash. In mode
`on`, when an applied change was cut short of its target by the one-level rule, the hash
is left unset, so the next day's run does the rest.

**The run.** Input: what `prioritize-context` prints today. Result: the scores file that
`prioritize-propose` takes today, one entry per open item (`goalAlignment`, `urgency`,
`leverage`, each 0 to 10, a `rationale`, and `reconsider` where it argues against a
standing decision).

**After the run, in code.** `prioritize.validate_scores`, then
`prioritize.build_proposal` with `standing_decisions`. The model's part ends at the
scores, as it does for the skill.

- `report`: the proposal is saved. The operator accepts or rejects in the Auto-prioritize
  tab. Nothing else changes.
- `on`: each change is cut to one level. The changes are applied through
  `prioritize.decide`, the code path the tab's Accept button uses, in one write. Held
  items are not touched. Each change is an event (`priority-changed`: item, from, to,
  score, run) and the commit line says how many moved. Changing a priority back in the
  editor is the undo; the editor records it as the operator's decision, and later runs
  hold it.

The factory run does not distil principles from learnings. The interactive skill still
does.

**Failure.** The job belongs to no item, so nothing is parked. Its attempts are counted
in the state file for the day. After `maxAttempts` failures it gives up until tomorrow,
with one event, and selection goes ahead on the priorities as they stand.

## Select

Code only. Candidates are open items that:

- have no `factory` object,
- are not in `stages.select.exclude`,
- have every dependency shipped,
- have no do-not-build-before date, or one that is today or earlier.

They are ordered by priority, then by id. The number taken is the smallest of `perDay`,
the number of candidates, and `limit` minus the items in the factory that are not `done`.

In `on` mode each taken item gets `{"stage": "groom", "stageSince", "attempts": {},
"selectedAt"}` in one write, with one event (`selected`) and one commit line. In `report`
mode there is one event (`selection-reported`) and no write.

`factory select <backlog> --report` prints the same list at any time and changes nothing.

## Groom

**Input:** the item; the id, name, status and priority of every other item (to find
duplicates); the items that depend on it; the commits since it was created; the path of
the profile and of the outcome goals; and the operator's note if the item was sent back.

**Result:**

| Field | Meaning |
|---|---|
| `verdict` | `stands`, `revise`, `done`, `retire`, `split` or `merge` |
| `summary` | Two or three sentences for the operator |
| `evidence` | Up to twelve entries: a commit, a file or an item id, each with a note |
| `brief` | Required for `stands` and `revise`: `acceptance` (one to seven checks), `notInScope`, `paths` (likely files), `check` (how to tell it worked, in words), `size` (`small`, `medium`, `large`) |
| `changes` | For `revise`: any of `name`, `description`, `addDependencies`, `removeDependencies` |
| `commit` | For `done`: the commit that shipped it |
| `duplicateOf` | For `merge`: the item it duplicates |
| `parts` | For `split`: two to five proposed items, each a name and a description |

**Checks in code.** Every commit in `evidence` and `commit` exists. Every file exists.
Every item id exists. `done` needs a commit newer than the item. `duplicateOf` is another
open item. Paths are inside the repository. Text is within its length limit. `check` is
words for a person and for the next model; code never runs it.

**What is additive.** The brief, `addDependencies`, and one line appended to the item's
notes ("Groomed by the factory on <date>: <summary>"). The brief is written into the
item's description between two marker lines, so the operator and the execution skills
see it where they already look:

```
--- Factory brief (proposed by the factory on 2026-12-18) ---
Acceptance:
- ...
Not in scope:
- ...
Likely files:
- ...
How to check: ...
Size: small
--- end of factory brief ---
```

Code writes that block and replaces it when the item is groomed again. Everything else
(`name`, a rewritten `description`, `removeDependencies`, retire, split, merge) changes
what the item says or whether it exists, and waits for the operator in every mode.

**Where the item goes next.** `done`, `retire`, `split` and `merge` go to the operator's
review (or, for a verified `done` in `on` mode, straight to `done`). `stands` and
`revise` go to `triage`.

### When an item is groomed again

Code decides, before any run starts. An item that arrives at `groom` is groomed when one
of these is true:

1. It has never been groomed.
2. The operator asked: a Send back, a "Groom again", or `factory set-stage <id> groom`.
3. Triage sent it back (which it does at most once).
4. Its last groom is at least `regroomAfterDays` old (default 3) **and** something
   relevant has changed since.

In every other case the last groom is reused. No run starts, the stored groom and triage
records are put back on the row, and code places the item where those records send it
under today's modes. One event, `groom-reused`, gives the reason ("groomed 1 day ago",
"nothing changed since 2026-12-12").

"Something relevant has changed" is checked in code against what the groom saw, which
the groom record keeps as its `basis`:

| Signal | How it is detected |
|---|---|
| The item changed | Its name, its description outside the factory brief, its dependencies or its do-not-build-before date differ. A priority change is not a signal. |
| An adjacent item changed | An item it depends on, or one that depends on it, was added, removed, changed status or changed its text. |
| The project changed where the item lives | A commit made since the groom touches one of the brief's likely files. |

An item that has left the factory keeps its records in a git-ignored file,
`factory/groomed.json`, keyed by its id and creation time, so a later selection finds
them. An entry is dropped when its item is closed or deleted.

An item that is waiting at `decide`, `questions` or `build` is never groomed again by
itself. When its groom is older than the limit and a signal is present, the tab marks it
"may be out of date" with the signal and a "Groom again" button. The operator decides.

## Triage

### The one-way-door check (code)

A new top-level config key, `oneWayDoors`: a list of `{name, words, paths}`. The item's
name, description and notes are searched for each word or phrase (whole words, any case).
The brief's likely files are matched against each path pattern. The first match is
recorded with what matched.

The defaults cover: database schema and migrations; deleting data; credentials, secrets
and login; money and billing; a public interface (a CLI or API others call); deploy,
release and CI configuration; new dependencies; and the agent's own settings (`.claude/`,
hooks, the launchd job). A project adds its own. The pilot adds this repo's:
`.claude-plugin/`, `gitsync.py`, `setup.py`, and the template skills.

A matched item is never routed hands-off. Its questions will never be reversible
(sub-project 4 reads the match).

This check reads words. It will flag items that are safe, which costs a click, and it
will miss an item that never mentions the dangerous thing. The check that cannot be
talked past is on the finished diff, against the same `paths` (sub-project 5). The
config shape is fixed here so both use one list.

### The scores (model)

Input: the item as groomed (the row, plus any groom changes still waiting), the path of
the profile, and the list of the profile's verification commands as the run finds them.

Each score is 0, 1 or 2, with one sentence of reason that cites the item or a file.

| Score | 2 | 1 | 0 |
|---|---|---|---|
| `selfContained` | Everything needed is in the item and the repository | One small thing must be assumed | It needs information or a decision from outside |
| `narrow` | One behaviour, one component, about five files or fewer | One behaviour across components, or six to fifteen files | More than one behaviour that could ship separately |
| `unambiguous` | Two competent builders would build the same thing | Small choices the repository's conventions settle | A design choice is open |
| `checkable` | An existing command would fail before and pass after, or a named new automated test would | Part can be checked by a command, part needs a person | Only a person can judge it |

Also: `evaluated` (false when the run could not find the code the item is about, or could
not understand the item), `couldNotCheck` (what it did not verify), `questions` (up to
eight open design questions), `taskType` (`docs`, `test`, `chore`, `bugfix`,
`feature`, `refactor`, `performance`, `ui`) and `complexity` (`simple`, `moderate`,
`complex`). Neither of the last two decides anything here. The task type is recorded for
the merge rule of sub-project 5 and for the record by category. The complexity uses the
execution skills' own definitions, which the prompt quotes, so that sub-project 5 can
budget a build run before it starts; the execution skill still rates each of its tasks
itself and picks its sub-agents' models by its own table.

The first three scores are the ones a study of 3,180 agent pull requests found to go
with a merge (self-contained, narrow, a familiar kind of task); the fourth follows from
a brownfield backlog having no ready-made test of "done". The thresholds are this spec's
own. The record will show whether they hold.

### The route (code)

The first row that applies:

| Condition | What happens |
|---|---|
| `evaluated` is false | The operator's review |
| `narrow` is 0 or `checkable` is 0, and triage has not sent this item back before | Back to `groom` once, with the reason as a note |
| The same, a second time | The operator's review |
| Any open question, or `selfContained` below 2, or `unambiguous` below 2 | Route `needs-decisions`: the item goes to `questions` |
| A one-way door matched, or `narrow` is 1, or `checkable` is 1 | Route `operator-merges`: the item goes to `build` |
| Otherwise | Route `hands-off`: the item goes to `build` |

In `report` mode the route is recorded and the item goes to the operator's review first.

## The operator's review

An item waits at `decide` with a `review` record when something needs the operator:
a groom change that is not additive or was made in `report` mode, a retire, split or
merge, a route made in `report` mode, or one of the two review rows of the route table.
`decide` is already a stage the launcher never runs.

The Factory tab's "Needs you" panel shows each one with the groom summary, the proposed
changes, the scores with their reasons, and the route. The actions, each also a CLI
command (`factory review <backlog> <id> ...`):

| Action | What it does |
|---|---|
| **Accept** | Applies the waiting groom changes that code can apply (the brief, the revised fields, shipped, retired) and lets the route take effect. The route can be changed first. "Without the groom changes" is a tick box. |
| **Send back** | The item returns to `groom` and is groomed again. A note of up to 500 characters is given to that run as the operator's concern, as data. "Groom again" on an item marked out of date is the same action with the signal as the note. |
| **Remove** | The item leaves the factory and its id is added to `stages.select.exclude`, so it is not selected again tomorrow. |

Split and merge proposals offer Send back and Remove only: the operator carries them out
by hand.

Every action writes an event, `review-settled`, with the groom verdict, whether its
changes were applied, the route proposed and the route chosen. The Record panel shows
two shares from those events: groom verdicts accepted unchanged, and routes accepted
unchanged. They are the evidence for moving a stage from `report` to `on`, and the
operator makes that move by hand.

Items waiting at `build` or `questions` are listed under "Ready", with the route and a
button that copies the existing Implement prompt for that item.

## State

### On the row

The `factory` object gains optional keys. A file that carries any of them is written
with schema version 3, so a copy of the plugin older than this release reports an
unsupported version, not a damaged file.

| Key | Shape |
|---|---|
| `selectedAt` | time |
| `groom` | `{at, run, verdict, summary, evidence, applied, pending, basis}`; `pending` holds the changes that wait for the operator, the brief included, and is removed when they are settled; `basis` is what the groom saw (`{item, neighbours, head, paths}`: two hashes, the commit and the brief's likely files) |
| `triage` | `{at, run, door, scores, reasons, taskType, complexity, evaluated, couldNotCheck, questions, route, confirmedBy}` |
| `review` | `{since, reasons}`, present only while the item waits for the operator |
| `sentBack` | how many times triage returned it to groom |
| `concern` | the operator's note for the next groom run |

### Not on the row

- **State file:** `daily` (`{day, prioritize: {outcome, attempts, error}, selected}`) and
  `prioritizeHash`.
- **Run folder:** `input.json` beside the run's other files; pruned after seven days as now.
- **Groom memory:** `factory/groomed.json`, git-ignored, as described under Groom.
- **Config:** `stages` and `oneWayDoors`.
- **Events:** `selected`, `selection-reported`, `prioritize-proposed`,
  `priority-changed`, `prioritize-skipped`, `job-gave-up`, `groomed`, `groom-reused`,
  `triaged`, `review-settled`, `closed`.

No new committed file. `owned_paths()` does not change.

## Changes to the engine

These settle the fourth row of the umbrella's carried-forward table.

1. **A stage change keeps the record.** `_settle` and `set_stage` merge into the
   `factory` object. They clear what belongs to the stage being left (`lastError`,
   `parkedFrom`, `parkedReason`, `review`) and keep the rest. Entering a stage resets
   that stage's attempt count.
2. **`next` may return data.** A stage name as now, or `{stage, factory, edits}`:
   `factory` holds keys to merge into the object, `edits` holds item fields to change.
   Both are applied in the same write as the stage change, through `core.set_factory`
   and `core.edit_item` inside `core.write_lock`. The keys a handler may set are a fixed
   list.
3. **`validate` receives the item** as well as the result.
4. **A run that belongs to no item** (work kind `job`). It is admitted, budgeted,
   recorded in the ledger and absorbed by the governor like an item run. Its handler has
   `due`, `spec`, `validate` and `finish`. Its failures are counted per day in the state
   file.
5. **`spec` gains `jsonSchema`**, passed as `--json-schema`. The stream reader keeps
   `structured_output`. `_judge` reads it for a stage that asks for it, and the result
   file for one that does not (the build stage will).
6. **The input file is written after admission**, so a tick that is refused writes
   nothing. A failure to write it is a failed tick (`lastOutcome: "error"`), not a
   failed attempt.
7. **The stages are registered at import** from a new module, `factory_stages.py`, which
   holds the three handlers, their schemas and their validators. Selection, the closed-item
   bookkeeping and the review are in `factory_intake.py`. The door check is
   `factory_doors.py`. `factory.py` gains only the calls.
8. **A stage whose mode is `off` has no handler** for the tick, so its items wait.

The shape of a stage that is code (`verify`, `merge`) is left to sub-project 5, which
is the first to have one.

## What the measurements change in the governor

1. **Not logged in is recognised by name.** `authentication_failed` on the assistant
   line, or the result text "Not logged in", is a `login` hold. The measured stream is
   the test fixture.
2. **A model that does not exist is the operator's to fix.** `model_not_found`, or a
   result with status 404 and `not_found_error`, raises a new operator hold, `model`,
   which names the stage and the model. It is not a failed attempt, and `factory resume`
   ends it after the config is corrected.
3. **Retries are read.** The stream reader keeps the count and the last status of
   `api_retry` lines. A run that ends with retries and no result is a `service` hold,
   with the count and the status in its detail. In 0.14.0 a probe that timed out with no
   HTTP status was read as a login failure, and an outage could flip between the two.

## CLI, server and tab

- CLI: `factory review`, `factory select --report`. The interface version becomes 1.3.
- Server: `POST /api/factory/review`, inside `writing()`, with `_note()`.
  `factory.status()` adds the groom, triage and review records to each board entry, and
  the day's prioritisation outcome.
- Tab: the "Needs you" panel as described; a "Ready" list; the two shares in the Record
  panel; one line in Health for the day's prioritisation. Stage modes are edited in the
  settings panel, as the rest of the config is.
- `doctor`: one line per stage with its mode; a warning when prioritisation is on and
  the outcome goals are empty.

## Testing

- No test starts a real run. Every stage is driven with the fake runner, which returns a
  canned `structured_output`.
- A contract test per stage: the schema, the validator and the prompt agree on every field.
- The route table, the door check, selection and the one-level cut are pure functions
  with a test per row or rule.
- The engine changes: a record survives a stage change; a handler cannot set a key
  outside the list; a job's failures park nothing.
- The isolation test: another session's staged, unstaged and untracked files survive a
  full day's cycle.
- The governor fixtures are the three measured streams.
- The review panel is checked in headless Chrome.
- **A hand trial before release.** A throwaway clone with a backlog of about eight
  seeded items (one already built, one vague, one that touches a one-way door, one too
  big, some ordinary). `factory tick` is run by hand until each item has been groomed and
  triaged, and the verdicts are read. This starts real runs on the stage model, by hand,
  outside launchd, as `doctor --probe` does. Expected cost-equivalent: under 15 dollars.

## The pilot

After the release, the front half is switched on for nibmate (32 open items, outcome
goals already written) with `prioritize: report`, `select: on`, `groom: report`,
`triage: report`. The launcher then writes `factory` objects to nibmate's backlog rows
and commits them to its local `main` by explicit path. It never pushes. This repo's own
backlog is empty, so its factory has nothing to do yet. The Day Trading Bot stays without
a factory.

## The carried-forward table after this sub-project

| Finding | Outcome |
|---|---|
| A stage change replaces the whole `factory` object; `next` returns only a name; `validate` does not get the item; unknown keys are rejected | Done here, except the shape of a code stage, which moves to 5 |
| What the real CLI prints for a failed login, a limit and no network | Login, unknown model and no network measured and built in here. The limit, an overload and a model outside the plan move to 5: observe them on the pilot |
| A hold on one model stops the whole factory | Moves to 6 (decision 10) |
| The three-times bound can charge an item during a partial outage | Accepted. It costs one attempt, a parked item is visible, and un-parking is one command |
| An unexplained failure is counted when the outage is repaired before its probe | Accepted, for the same reason |
| The probe loads the project's `CLAUDE.md` | Accepted (decision 11) |

New for later sub-projects:

| Finding | Settle in |
|---|---|
| The brief's text reaches the build agent. It is proposed by a model that read backlog text, so the build stage must treat the item as data, as it must anyway | 5 |
| The one-way-door check on the finished diff, against `oneWayDoors.paths` | 5 |
| The intake count becomes "waiting on the operator" (decisions, PRs to merge, parked) once items can move past triage unattended | 5 |
| A build run spends on up to three model families, because the execution skill picks `sonnet`, `opus` or `fable` for each sub-agent. The reserve and share checks look only at the run's own model, and a hold records only that one. Budget a build from triage's `complexity`, and check every family it may use | 5 |

## Settled with the maintainer on 2026-12-17

1. **The stage model is Opus** for all three stages.
2. **The nibmate pilot and the hand trial are approved** with the spec.
3. **The stage prompts live in the plugin**; the copy-in skills are not touched.
4. **Re-grooming is guarded** (decision 12).
5. **Model names follow the execution skills' rule** (decision 13).

## Settled during the build

What the build settled that the sections above do not say, or say otherwise. The code is the
authority; each line names where.

- **A failing `input` is an attempt, not a failed tick.** An `input` function that raises, or
  returns something JSON cannot carry, is one failed attempt of the item or the job, and the
  tick ends there with no run. Only a failure to write `input.json` fails the tick
  (`lastOutcome: "error"`). (`factory._run`, `_prepared_input`.)
- **A job is bounded like an item.** A job whose runs keep raising a probe-ended hold is
  counted under `HELD_LIMIT` in `state["heldItems"]` as `job:<name>`, so it cannot run ahead
  of every item for ever. Its third time is one failed attempt of the job for the day, and
  the hold's exit is switching the job off or changing its model. (`factory._held_key`,
  `hold_summary`.)
- **Shortcuts start no run**, so they are asked before the hold, blackout and budget checks,
  and never while the factory is switched off or stopped. (`factory._next_item`.)
- **Select in mode `off` does nothing** and does not mark the day selected, so switching it
  on during the day takes effect on the next tick. Modes `report` and `on` mark the day
  selected, also when nothing was taken. (`factory_intake.select`.)
- **Prioritise and a waiting proposal.** The job is not due while a proposal with changes is
  waiting for the operator ("a proposal is waiting"), in both modes, and a proposal that
  appeared during the run is never replaced. A `report` run with no change saves nothing. Mode
  `on` never applies a change that reverses an operator's decision, whatever `reconsider` says,
  and writes one `prioritize-applied` event (`moved`, `held`, `notReversed`) besides the
  `priority-changed` events. (`factory_stages._prioritize_due`, `_prioritize_finish`.)
- **Groom.** The `basis` is what the run saw (stored in its `input.json`), not the backlog after
  the run, so an edit made while the run was going is a reason to groom again later. A `done`
  verdict needs a commit reachable from `HEAD`, in both modes. A field of `changes` that changes
  nothing is dropped, and a `revise` that changes nothing at all is refused. A stored `head`
  that no longer exists is the signal "the history changed". (`factory_stages.groom_validate`,
  `effective_changes`, `groom_next`, `commit_signal`.)
- **"Sent back" is read from the row:** a `concern`, or a `stageSince` later than `selectedAt`
  (or no `selectedAt`, or a groom made since the selection). `sentBack` is a count of
  triage's send-backs.
  (`factory_stages._regroom`.)
- **The door check.** It scans the row as it is and the item as groomed, so a waiting rewrite
  can add a door and never remove one. A door recorded in the `triage` record stays in force for
  every later placement, the operator's Accept included. An explicit `hands-off` route is
  refused for an item that matched a door; a proposed one is lowered to `operator-merges`.
  Door words match whole words in any case, with `s`, `es` or `ies` on the last word, and
  phrases with up to two words between, on one line. The brief's own text is not word-scanned;
  its likely files are path-matched. A path pattern with no slash matches a file name at any
  depth, one with a trailing slash matches everything inside that folder from the repository
  root, any other is matched from the root, after the path is normalised and case-folded. A
  config door with a built-in door's name replaces it; the others are checked after the
  built-in list. (`factory_doors`, `factory_triage.decision`, `factory_intake._accept`.)
- **The operator's review names what it answers.** Every action through the server carries
  `since`, the board entry's `stageSince`, and gets 409 when it changed; the CLI's `--since` is
  optional. Accept and send-back are refused on a shipped or discarded item (remove takes it
  out). The "may be out of date" mark shows "the item changed" at once, whatever the groom's
  age: it starts no run, it only marks the card, which then offers "Groom again". It keeps this
  spec's age gate (`regroomAfterDays`) for the neighbour and commit signals, and the re-groom
  guard (`_regroom`) keeps it for all three: an item is not groomed again by itself more often
  than that. Accept refuses a groom's rewrite of the name or description when the item's text
  changed since the groom read it (its hash differs from the record's `basis`), naming the two
  exits: accept without the groom changes, or send it back. (`server.py`,
  `factory_intake.review`, `_accept`, `stale`.)
- **A handler may ask for the tick's context** (`"context": True`): `input`, `validate` and
  `next` then get `{cfg, data, backlog_path, root, now, run}` as a last argument. The groom and
  triage handlers do. (`factory.STAGES`.)
- **`doctor`** prints one `stages` line for all four stages, a `goals` line only when prioritise
  is not off and the goals are empty, and a `git` line only when a stage is not off and `git` is
  not on the launchd job's `PATH`. A failing line makes it exit 1, as every failing check does.
  (`factory_install._stage_checks`.)
- **One exception to "always wait for the operator" (2026-12-26, 0.25.0).** A retire or a merge
  of an item the factory proposed itself, whose text nobody has changed and on which no item
  depends, is carried out by the groom in mode `on` without a card. See
  `docs/superpowers/specs/2026-12-26-factory-noticed-work-design.md`.
- **The groom also names what only the operator can do (2026-12-27, 0.26.0).** An item with such a
  step before its build is not selected, and one at build waits there and takes no place. See
  `docs/superpowers/specs/2026-12-27-factory-your-steps-design.md`.
- **Split and merge by one click (2026-12-23, 0.17.1).** The maintainer decided that one
  Accept carries out a groom's `split` or `merge`, in every groom mode; decision 9's "carried
  out by hand" no longer holds, and nothing is split or merged without that click, because a
  new backlog row is the operator's call. A split adds one new item per part through core's own
  add (the original's priority, dependencies and do-not-build-before date, a notes line, no
  `factory` object: a part enters the factory by selection like any other item), points every
  other item that depended on the original at every part, and discards the original, which
  leaves the factory as a retired item does. It is refused when the item's hash differs from the
  groom record's `basis.item`. A merge discards the item, adds one notes line to the item it
  duplicates and points the item's dependents there; it is refused when that item is no longer
  open. No record key and no schema version were added: the facts are in the notes lines and in
  the `review-settled` event (`split`, `mergedInto`). An accepted split or merge counts as agreed
  in the groom share, and a send-back or remove of one counts against.
  (`factory_intake._split`, `_merge`, `shares`.)
- **Split and merge keep the door and say what stays on GitHub (2026-12-23, 0.17.1, after
  review).** A door the item carries (its triage record's, else the door check's) goes into each
  part's notes line, or the merge target's, as a sentence holding a word of that door, so no
  accept takes a door away; a door with only paths is named by its path and found again only
  from the row's own files (a stated limit). The card shows the door first. An item with a pull
  request or a pushed branch that leaves on an Accept (retire, split, merge) writes `pr-left` and
  returns the sentence Remove gives. A send-back or remove of a split or merge card is marked
  `oneClick`, and the groom share skips such an event written before 0.17.1.
  (`factory_intake.one_click_plan`, `door_sentence`, `review`, `shares`.)
- **A door that cannot be carried refuses (2026-12-23, 0.17.1, second review).** Both the
  recorded door and the door found today (when their names differ) are carried, one sentence
  each, by any word of the door as the config has it today that the matcher finds (the matched
  word first). A door the config no longer has, or gives neither a word nor a path, refuses the
  split or merge before anything is written, naming the ways out (put the door back, or give it
  a word or a path; `factory clear-door` when today's check finds no door; send it back; remove
  it), even when the other door is carried. The card withholds Accept on the same plan
  (`oneClickDoorCarried`, `oneClickDoorNote`). A merge also writes the door onto a target's
  triage record that holds none, so a target at build, verify, review or merge meets the merge
  gate's `door` reason (`factory_merge.gates` reads the triage and build records on every view).
  The one stated limit left: a door found only by path is named by its path and found again
  only from the row's own likely files and finished diff. (`one_click_plan`, `_door_onto`.)
