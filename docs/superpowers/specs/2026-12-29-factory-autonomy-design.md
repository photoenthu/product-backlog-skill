# Factory: merging by risk, and a project that runs hands-free

The factory rates the risk of a finished change and merges it by itself up to a level the project
chooses. It watches the deploy each merge starts. A project may also let the factory settle the
questions it otherwise asks before a build. The maintainer approved both halves on 2026-12-29.
Release **0.28.0**.

## Why

With merging switched on, the factory merges only changes that hold nothing but documentation and
new tests. nibmate's record shows what that comes to: of 13 pull requests, none could have merged.

| What held them | Pull requests |
|---|---|
| Files outside docs and new tests | 13 |
| A route other than hands-off (questions, or a judgement, before the build) | 12 |
| Existing tests changed | 12 |
| Over 300 lines or 10 files | 10 |
| A flag for something hard to undo | 8 |
| Main moved since the build | 5 |

Those rules measure the shape of a change and not what it can break. There is no rating of risk.

A merge there already deploys: a push to `main` starts two GitHub workflows, which end about two
minutes later. Nothing looks at whether they succeeded.

## What the maintainer chose

1. **The review rates the finished change, and code can only raise the rating.** A flag that rests
   on a word, and on no changed file, can be cleared by a review that read the whole change.
2. **The project says up to which level the factory merges:** as today, low, medium or high. High
   is for a project with nothing to lose, such as a small game.
3. **A failed deploy stops further merges and tells the operator.** Nothing is undone by itself.
4. **Work the factory proposed itself is treated as any other item** at these levels. This replaces
   the rule of 0.25.0 that its pull request is always the operator's.
5. **A second setting lets the factory settle what it asks before a build,** hard-to-undo questions
   included.
6. **One button in the settings fills in a hands-free project.**

## Ways considered for the rating

| Way | Why not, or why |
|---|---|
| **The review that runs anyway gives it** | Chosen. It has read the finished change in a fresh context, on another model than the builder, at next to no cost. |
| A run of its own | A second opinion, for another paid run on every change. |
| Triage gives it before the build | It would judge the plan. What was built can differ. |

# Part 1: merging by risk

## 1. The setting

`merge.upTo`: `kinds` (the default, and what a config without the key gets), `low`, `medium` or
`high`. With `kinds` every rule of 0.27.1 stands, every prompt is that of 0.27.1 byte for byte, and
nothing below applies. It matters only while `stages.merge.mode` is `on` (or `report`).

## 2. The rating

The review's result gains `risk`: `level` (`low`, `medium`, `high`), `why` (one sentence for the
operator, 300 characters at most) and, where the item was flagged, `cleared`.

- **low:** easy to undo, and little harm if it is wrong: wording, logging, an internal fix.
- **medium:** somebody who uses the product meets different behaviour, and undoing the change
  restores the state before it.
- **high:** undoing the change does not repair what it did (stored data, money, a message sent), or
  it touches login, security, private data or a public interface, or being wrong would stop the
  whole product, or it can be checked only once it is live. In doubt between two, the higher.

The rating never costs a review. One that is missing or malformed counts as not rated.

**Code raises it to high** when one of these holds, and says which:

| Key | When |
|---|---|
| `not-rated` | the review gave no usable rating |
| `files` | the finished change touches a file on the project's list of flags (`build.door`), or the build edited an instruction file that it may not edit now |
| `flag` | the item carries a flag (a word, a likely file, one carried over), or a decision on it was hard to undo, and the review did not say `cleared` |
| `unseen` | the review was not shown the whole change |
| `not-plain` | an added instruction line is not a plain fact |
| `drawing` | the change differs from the approved drawing, or makes a new screen nobody approved |
| `pushed` | the build tried to push |

`cleared` counts only when the review saw the whole change. Code never lowers a rating.

## 3. What merges

With `upTo` at a level, the gates are:

- `mode`: merging is switched on;
- `route`: the operator chose, for this item, to merge it themselves;
- `risk`: the rating is above `upTo`;
- `escalated`: the review says a person must decide, or something is unfinished;
- `verify` and `review`: both passed on the commit that is pushed.

The kind of file, the size, changed tests, the origin and earlier questions no longer hold a merge.
The review is told of them and weighs them. Everything after the gates is as before: green checks,
ten minutes, the reviewed commit only, a pull request nobody else touched, the stop switch.

**Whose choice a route was.** A card's Accept used to write `confirmedBy` whether the operator
picked a route or took the proposed one, and code can lower a route by itself. Triage's record now
also says `chosen`: true only when the operator named the route. A confirmed record without the key
counts as chosen, which is the careful side.

**`escalate` narrows.** With a rating asked for, the prompt says that `escalate` is for an item that
itself looks wrong or a change that should not go in as it is. How dangerous a change is belongs in
the rating.

**Unfinished work at `high`.** An `escalate` that lists something unfinished goes back to the build
once, with that list as the evidence, within `maxRework`. If it is still unfinished it is the
operator's. At `low` and `medium` it is the operator's at once, because there somebody is expected
to look, and a rebuild costs more than a look.

## 4. When main has moved

A pull request whose only reason is that main moved goes back by itself (at any level of `upTo` but
`kinds`): the replay of 0.18.0 puts the same change on the new main, with no build, and it is
verified again.

- **The review is kept when the replayed change is byte for byte the same patch.** git's patch names
  the file versions it starts from, so an equal patch means that main changed none of the same
  files. Otherwise the review runs again.
- **It is counted with the conflicts,** at most five for one item. After that the pull request stays
  the operator's, with `base-moved` as the reason. It is never parked for this.

Without it each merge would hand every other open pull request to the operator.

## 5. The deploy

**A merge deploys through what the project has on GitHub.** The factory gets no access to a host. It
reads the workflow runs that pushes to `git.branch` started (`gh run list`), and takes the newest
run of each workflow that was not cancelled.

- **failed** when one of them failed, timed out or could not start;
- **waiting** when one is not finished, or when the factory's last merge is under five minutes old
  and no run for it has appeared;
- **fine** otherwise, also when the project has no workflow on a push.

Before a merge the state must be fine, and only one merge is asked for in one tick. So two changes
are never in one deploy, and a failure can be told from the change before it.

- **A failure stops merging, not building.** It is an alert (Telegram, the Factory tab, `factory
  status`) that names the workflow and, when it was the factory's merge, the item. It ends when a
  newer run of that workflow succeeds, or when the operator says to go on: **Go on merging** in the
  tab, `factory go-on <path>`. That word covers those runs only: the next failure stops it again.
- **It covers the operator's own pushes,** because merging onto a broken deploy is the same mistake.
- **A deploy that has not ended after `merge.deployWaitMinutes` (60)** is an alert too, and merging
  waits until it ends or the operator says to go on.
- **The digest** says of each merge its rating and whether it deployed.
- With `upTo` at `kinds` nothing of this runs.

# Part 2: who settles questions before a build

## 6. The setting

`decisions.settledBy`: `operator` (the default) or `factory`. It is separate from `merge.upTo`. It
acts only where the stage in question has the mode `on`: a stage in `report` is one the operator
asked to look at.

## 7. What it does

| Where the factory stops today | With `factory` |
|---|---|
| A question, hard to undo or not | The recommended answer, at once, recorded as the factory's |
| More than five questions | Groomed once more, as today; the second time the recommended answers are taken |
| A rewrite of the item | Applied |
| A split or a repeat | Carried out. A part of such a split is never split again |
| Dropping an item, or closing one as built | Done, with the reason in its notes |
| An item it could not judge, or that is not ready | Groomed once more, then parked |
| A question in the middle of a build | The build is told to choose and to record the choice. If it stops all the same, it is groomed once more with that question, then parked |

- **It goes through the operator's own Accept** (`intake.review` with `by` `factory`), so every
  refusal there holds. A card whose Accept is refused is sent back once, then parked.
- **One further try for each item,** counted on the row (`retried`). It ends with a parked item and
  its alert, never with a loop.
- **An item the operator opened again is not dropped a second time:** its card waits for them.
- **The factory's answers are no precedents,** and they are shown as its own.
- **The prompts are told.** Where nobody will answer, the questions run is asked to recommend the
  option that is easiest to undo.
- **A hard-to-undo answer still flags the change** for the rating (section 2, `flag`).

An answer can be changed until the build starts, as any answer. After that it takes a new item.

## 8. What still waits for the operator

The steps only they can do (the item waits, the others go on), a drawing while drawings are
switched on, a parked item, and a pull request section 3 leaves to them.

# Part 3: what the operator sees

- **The settings tab:** "Merge by itself up to" under "Merge it", with a sentence for each level,
  and "Who settles questions" under the questions. The rules by kind and size say that they apply
  only to the first choice.
- **"Make this project hands-free"** at the top of that tab fills in the form: every stage on,
  `upTo` high, `settledBy` factory, drawings off. It saves nothing. The master switch is left
  alone.
- **A pull request that waits** opens with the rating and why it is above the limit, in a point of
  its own that is always the first to look at.
- **The Decisions tab** says "Settled by the factory" on such an answer.
- **The digest:** each merge with its rating; how many questions the factory settled; what it split,
  combined or dropped.
- **`factory doctor`:** `merge on, up to medium` and `questions settled by the factory` on its
  `stages` line.

## 9. What stays in force at every level

The spending limits, the sandbox, the protected files (a build cannot touch the workflows that
deploy), one build at a time, the caps on proposed work, `/stop` from Telegram.

## 10. Records

Schema version 15, required once a reviewed record has `risk` or `carried`, a triage record
`chosen`, a pull-request record's `why` `risk`, a decision an answer by `factory`, or a factory
object `retried`. A project that switches nothing on keeps its version, but for `chosen`, which any
Accept writes.

## 11. Limits stated

- **The line between medium and high is a model's judgement.** The lists of files are the only hard
  stop. A project's own list must be read before it is set to medium.
- A review can be misled by the change it reads. That is why the words cannot clear a file, and why
  the reviewer is another model than the builder.
- A deploy that succeeds can still leave a broken product. Nothing looks at the live site.
- What a workflow does is not known: one that only runs tests on a push counts as a deploy.
- At `high` with `settledBy` `factory`, work nobody asked for can be found, built and shipped. What
  bounds it is three ideas for each shipped item, fifteen open at once, and the budget.
- A drop, a split or a merge the factory carried out can be undone only by hand.

## Left out

Undoing a failed merge, a check of the live site, a second rating by another run, Telegram buttons
for "go on", a level for each kind of file.

## Before nibmate is switched

The review with the rating is run on nibmate's 13 past pull requests, read-only, and the ratings are
shown to the maintainer beside what they did with each. nibmate's list of flags is read with them.
Neither is part of the release.

## Tests

- **The rating:** each raising reason alone and together; a rating missing, malformed, too long; a
  `cleared` beside a file, beside an incomplete review, with no flag.
- **The gates:** each level against each rating; `kinds` equal to 0.27.1 for every combination; a
  route the operator chose, one they accepted, one code lowered, one from before the key.
- **Main moved:** sent back only when it is the only reason; the review kept for an equal patch and
  run again otherwise; five times, then the operator's.
- **The deploy:** every state; the newest run of each workflow; a cancelled one passed over; two
  ready pull requests in one tick; a failure, a later success, "go on", another failure; GitHub not
  answering merges nothing.
- **Settling:** each row of the table in section 7, each with the setting at `operator` unchanged;
  the second try and the parking; a part that is not split again; a reopened item.
- **The prompts:** with both settings at their defaults, those of 0.27.1.
- **Isolation:** one walk of a hands-free project from a groom to a merged item with a one-way
  question and an unfinished first build, and one at `medium` where a second pull request waits for
  the first one's deploy, is put on the new main without a review, and merges.
