# The backlog factory: asks a person can decide from at a glance

**Status:** approved by the maintainer on 2026-12-25, all eight sections of the design as
presented, with the word to write the spec and go on to the build.
**Direction chosen by the maintainer on 2026-12-25:** the reviewing model writes the whole
ask ("Being friendly to the user is the most important goal"); a concern that appears
after the review gets a ready-made sentence, added at once; the Factory tab is where an
ask is read and decided, and Telegram only says that something waits.
**Builds on:** 0.19.0 (`2026-12-24-factory-instruction-files-design.md`). Where this text
differs from the execution spec's "The pull request's text", from the decisions spec's
texts for a decision and from the front-half spec's review card, this text replaces them.
**Part of:** sub-project 6, as its second of four parts. The other two still to come (a
wireframe review before a build that changes a screen, upkeep and oversight) each get
their own spec, and both must follow "The voice" below.
**Delivered in two releases:** 0.20.0, the pull request (Part 1); 0.21.0, the question
before a build, the review card and the alerts (Part 2). Part 2 gets its own plan after
0.20.0 has shipped, and its own "Settled while planning".

## Why

The maintainer's words, when asking for this part: "The review ask need to use more
concise and reviewer friendly language. Currently it is too verbose. The goal should be
such that the reviewer won't have to read a lot to understand the change and be able to
glance through a concise summary to decide to approve or not."

Measured on 2026-12-25 on one real pull request of the pilot project:

| What the operator was shown | Size |
|---|---|
| The pull request's text on GitHub | 1,894 words in ten sections: 9 choices, 1 decision, 9 assumptions, 4 review notes, 8 things left out |
| The same pull request in `factory prs` and the tab | eight reasons joined by semicolons, three of them the project's settings |
| A waiting decision of another item | one question of code names, then ten assumptions at full length |

The eight reasons read "merge mode is not on; its route is not hands-off; it changes files
the factory may not merge alone; it has a one-way door; it changes or removes existing
tests; it is larger than the merge limits; the base branch moved since the build; a check
failed on GitHub". Two of the eight needed the operator to do something. None said which.
The "one-way door" had fired on one word in the item's notes, and the finished change
touched no file that door watches; nothing said so.

Shown a first shorter version, the maintainer said its main section "is still not
friendly ... full of factory jargon. Instead, present this like you are talking to a
Product Manager." Shown the second, they said: "Yes, this is the voice and shape I want.
Make sure - all factory asks including brainstorm questions use this voice and shape."

## The voice

This section is the rule for every text the factory puts in front of its operator to get
a decision or an action. It is written once, here; the prompts hold it as one shared
text (`factory_prompts/voice.md`), and the ready-made sentences are written to it.

1. **Write as if talking to a product manager.** Everyday words. The reader knows the
   product and does not know the factory.
2. **Sort by what the reader must do.** What needs an action comes first and is
   numbered. What is only information comes after it, marked as needing no action.
3. **A point says three things:** what the concern is, what is already known about it,
   and what to do. One or two sentences each.
4. **No factory words.** Not "one-way door", "route", "class", "gate", "hold", "triage",
   "groom", "screen", nor a stage's or a record's name. Say what the thing means: "it
   was flagged as possibly hard to undo", "the factory has paused itself".
5. **A setting is not a reason.** "Merge mode is not on" is true of every pull request
   in the project. It is never a point. When nothing else needs the reader, one closing
   line says why the decision is still theirs.
6. **A flag says why it fired, and whether the finished work bears it out.** "It was
   flagged only because the item's notes use the word "publish". The change touches
   none of the files that flag watches."
7. **No code names in a headline or a question.** A file, a function or an identifier
   belongs in the detail, where the person who builds reads it.
8. **Short, and the detail one step away.** The ask fits one screen. Everything else is
   behind one fold, one expand or one flag, with a count of what is there.

## What this adds

- **Part 1.** The review writes an **ask** for the pull request it passes: what changed,
  one point for each concern code hands it, up to three points of its own, and what is
  left to do after merging. Code keeps what is well-formed, fills every gap with a
  ready-made sentence, adds a ready-made point for each concern that appears later, and
  shows the result at the top of the pull request's row in the tab, of `factory prs` and
  of the pull request on GitHub. The ten sections of today move below a fold. Telegram
  says what waits and how many things there are to look at.
- **Part 2.** The run that prepares an item's questions writes each question, option and
  assumption in the voice, with the exact technical wording in a new detail field the
  builder reads, and marks each assumption as something a user will notice or an
  engineering choice. The grooming run writes what it proposes and why, in the voice;
  code says what Accept will do. The alerts (the factory paused, an item parked, a
  commit or the merge step failing) become ready-made sentences in the voice, sent
  ready-made by the server so the tab, the command line and Telegram say the same.
- **One module owns the words** (`factory_asks.py`): the limits, the ready-made
  sentences, the function that keeps a model's ask, and the functions that build what is
  shown. It imports `core` and `factory_store` only.

## What it does not add

- No gate, no route and no merge rule changes. Who merges is decided exactly as in
  0.19.0, by the same code from the same records. The ask is words.
- No new run and no new stage. The review, the questions run and the groom write their
  asks in the run they already have.
- No rewrite of an ask when a concern appears later (decision 3), and no edit of an open
  pull request's text on GitHub for it: the text is written when the branch is pushed, as
  today.
- No check by code that a model kept to the voice. The prompt holds it; the trial
  measures it (see "Not yet measured").
- No change to what a build is given beyond the new detail field (Part 2).
- The commit on `main` keeps its one-line message. The ask is not copied into it.

## Facts this rests on

- The pull request's text is built by `factory_merge.body(item)` from the row alone, and
  sent when the branch is pushed or pushed again (`push_and_open`: `gh pr create`, or
  `gh pr edit` for one that exists). Nothing edits it afterwards.
- The reasons are `core.PR_REASONS`. `factory_merge.gates` gives the first ten from the
  row and the config; the rest come from what GitHub and git answer later (`_watched`,
  `STICKY`, `HELD_LOCAL`). `factory_notify.READY_REASONS` already treats `mode`, `route`,
  `class` and `door` as policy.
- The review run is given `input.json` with the item, the decisions and assumptions, the
  build's own account and code's facts about it (`door`, `testsChanged`, `triedToPush`,
  `files`, `lines`), the verification's results and the diff. It returns
  `REVIEW_SCHEMA`: `verdict`, `acceptance`, `findings`, `unfinished`, `notPlain`,
  `reason`. A `pass` or an `escalate` moves the item to its pull request; a `changes`
  sends it back to build.
- `factory_merge.safe` makes any text harmless in a pull request, and a test holds every
  line of the text to a start code wrote (`LINE_STARTS`).
- A row's `factory` object is at most 64 KiB (`core.FACTORY_MAX_BYTES`).
- A decision's door is found by matching door words in its question, its context and its
  options' texts (`factory_decisions._door`). Plainer words match fewer door words.
- A stored assumption has exactly `question`, `answer` and `source`, and a stored
  decision a closed list of keys (`core._validate_assumptions`, `_validate_decision`).
- The tab words a review card from its own table (`REASONS` in `editor.html`), and no
  test ties the tab's words for a hold, a parked item or a failing step to Python's.
- The review prompt in the mode `notes` is pinned to 0.18.1's text by a test, and the
  pull request's text for a row without instruction edits to 0.18.1's (`BODY_0_18_1`).

## Decisions

1. **The voice above is the rule for every ask**, the questions before a build included
   (the maintainer). "Brainstorm questions" is read as those questions.
2. **The reviewing model writes the whole ask** for a pull request, not code (the
   maintainer, over the recommendation that code write the points).
3. **A concern that appears after the review gets a ready-made sentence, at once** (the
   maintainer). No run rewrites the ask.
4. **The Factory tab is where an ask is read.** GitHub opens with the same ask because
   that is where the merge button is. Telegram says in one or two lines that something
   waits (the maintainer).
5. **A bad ask is dropped part by part, never the review.** A review that passed and was
   paid for is not thrown away for a sentence. Ready-made sentences fill what is
   missing. Presented to the maintainer as a correction and approved with the design.
6. **Code decides the order of weight where being wrong is costly.** The reviewer says
   whether a point needs a look or is only good to know, except for the concerns in
   "Always a look" below.
7. **Assumptions are split by who cares** (the maintainer): the ones a user will notice
   are shown one line each, the engineering ones are counted and folded away.
8. **Two releases, one spec** (the maintainer).
9. **What Accept will do is said by code.** The design as presented had the grooming run
   write all three parts of its card. Code knows exactly what its own Accept does, and a
   model's sentence about it could be wrong; the grooming run writes what it proposes
   and why. Settled while writing this spec; told to the maintainer with the release.

# Part 1: the pull request (0.20.0)

## The shape

```
BL-012 · Export the history as a CSV file

What changed
  The history page has a new Export button that downloads every entry
  as a CSV file. Nothing else on the page changed.

Before you merge, look at 2 things

  1. GitHub's "Build" check failed on this change.
     The factory's own tests and type check passed, so the fault may
     lie outside the code. Open the failed check before you merge.

  2. Main has moved on since this was built.
     The change was tested against an older main. The two together
     have not been tested.

Good to know, no action needed

  - It is a large change: 12 files, 785 lines.
  - It added tests to two existing test files. The tests that were
    already there still pass unchanged.
  - It was flagged as possibly hard to undo only because the item's
    notes use the word "publish". The change touches none of the files
    that flag watches.

After merging
  Add one line to CLAUDE.md (the text is in the detail).

Full detail: 4 choices · 1 decision · 3 assumptions · 2 left out
```

The headings, the numbers and the last line are code's. With one thing to look at the
heading is "Before you merge, look at 1 thing". With none, the section is left out and
the closing line of "A setting is not a reason" stands in its place. For a pull request
that is built and not yet pushed (build mode `report`), "merge" reads "push".

## Concerns

A **concern** is one fact about a pull request that its reader may need. Each has a key,
facts code can state, and a ready-made sentence. `factory_asks.CONCERNS` lists them.

Known when the review runs, and handed to it (`input.json`'s new `concerns`, a list of
`{"key", "facts"}`; only the ones true of this row):

| Key | True when | Facts given |
|---|---|---|
| `door` | the triage record or the build record holds a door, or the build edited an instruction file and the mode is not `edit` | the door's name, why it fired (the record's `matched`), `inChange` (the finished diff itself matched it: the build record's door) |
| `tests-changed` | `build.testsChanged` is not empty | the files (at most 5, and how many more), whether the tests as they were before still pass (`verify.baseTests`) |
| `size` | the size gate fails | files, lines, binary files, the two limits |
| `tried-to-push` | `build.triedToPush` is not false | none |
| `withheld` | the review was not shown the whole diff | what was withheld |
| `instructions` | the build edited instruction files (mode `edit`) | each file with its two counts |
| `unreviewed-end` | a full build whose last changes no reviewer inside the build saw | none |
| `replayed` | the commit is an earlier build replayed onto a newer base | none |

The review's own, which it knows without being told: `escalated` (its verdict is
`escalate`), `not-plain` (it lists a line in `notPlain`), `unfinished` (it lists
something in `unfinished`).

Appearing later, never handed to the review: `base-moved`, `checks-failed`,
`checks-missing`, `checks-unknown`, `checks-timeout`, `taken-over`, `tip-moved`,
`branch-exists`, `repo-changed`, `refused`, and the gates `verify` and `review` (a record
that cannot be read). These are the pull-request record's reasons of the same names.

Settings, never a point: `mode`, `route`, `class`.

`factory_asks.concerns(item, cfg)` gives the concerns in force for a row now, in the
order above, from the row and the config and nothing else. The review's prepare and the
display both call it, so a point is shown only while its concern is in force.

**Always a look.** Whatever the reviewer says, these are shown under "Before you merge":
`withheld`, `escalated`, `not-plain`, `unfinished`, `tried-to-push`, `door` when
`inChange` is true or the cause is an instruction edit, `tests-changed` when the tests
as they were before fail or were not run, and every later concern.

## What the review returns

`REVIEW_SCHEMA` gains one optional field:

```
"ask": {
  "changed": "<one plain line, at most ASK_CHANGED_MAX (400)>",
  "points": [ { "about": "<a concern's key, or own>",
                "level": "look" | "know",
                "title": "<one plain line, at most ASK_TITLE_MAX (140)>",
                "text":  "<one plain line, at most ASK_TEXT_MAX (300); optional for know>" } ],
  "after":  [ "<one plain line, at most ASK_AFTER_MAX (200)>" ]
}
```

At most `ASK_POINTS_MAX` (10) points, of which at most `ASK_OWN_MAX` (3) are about `own`;
at most `ASK_AFTERS_MAX` (3) lines in `after`. The limits are in `core.py`.

The prompt asks for an `ask` beside a `pass` or an `escalate`, and for none beside a
`changes` (that item goes back to build; nobody is asked anything).

## Kept, never refused

`review_validate` checks nothing in `ask` and never fails for it. `review_next` calls
`factory_asks.kept(result.get("ask"), keys)`, where `keys` are the concerns in force plus
the review's own three as its result shows them, and stores what it returns as
`reviewed.ask`:

- `changed` is kept when it is one plain line within its limit, else left out.
- A point is kept when it is an object with exactly the known keys, its `about` is one of
  `keys` or `own`, its `level` is one of the two, its `title` and `text` are plain lines
  within their limits, a `look` has a `text`, it is the first point about its concern,
  and it is within the two counts. Any other point is left out.
- A line of `after` is kept when it is a plain line within its limit and its count.
- An `ask` that is not an object, or of which nothing is kept, stores no `ask` key.

Plain means what `stages.plain_line_problem` accepts. Nothing is cut to fit: a text over
its limit is left out and the ready-made sentence takes its place.

The `reviewed` event gains `ask`: `{"points": kept, "dropped": left out}`, written only
when the result held an `ask`. A `changes` never stores one.

## What is shown

`factory_asks.pull_ask(item, cfg)` builds the ask from the row and the config, pure, and
never raises on a row of any shape (a row can arrive with a pull):

```
{"verb": "merge" | "push",
 "changed": <text>, "changedBy": "review" | "build" | "code",
 "look": [ {"about", "title", "text", "by": "review" | "code"} ],
 "know": [ {"about", "title", "text", "by"} ],
 "after": [ <text> ],
 "standing": <text or None>,
 "detail": {"choices": n, "decisions": n, "assumptions": n, "leftOut": n}}
```

- **`changed`** is the review's; without one, the start of the build's summary (whole
  sentences, at most `ASK_CHANGED_MAX` characters); without that, "The build gave no
  summary."
- **`look`**, in this order: a ready-made point for each later concern on the
  pull-request record, in the order of `core.PR_REASONS`; then the review's points whose
  concern is in force and that are `look` or always a look, in the review's order; then a
  ready-made point for each always-a-look concern in force that no kept point covers.
- **`know`**: the review's other points whose concern is in force (an `own` point is
  always in force), in its order; then a ready-made point for each remaining concern in
  force that no kept point covers.
- **`after`**: the review's lines; without any, and with doc notes on the build record,
  the ready-made line for them.
- **`standing`** is set only when `look` is empty and the pull request is the
  operator's: the sentence for the first of `mode`, `route`, `class` among the record's
  reasons.
- **`detail`** counts the build's choices, the decisions, the assumptions, and what was
  left out (follow-ups and left-out surfaces together).

Nothing here is made safe. `body` does that for GitHub; the command line prints through
`_shown` and the tab puts text in `textContent`, as today.

## The ready-made sentences

One table, `factory_asks.SENTENCES`: for each concern a default level, a title and a
text, as templates code fills from the same facts the review was given. They serve the
later concerns, the gaps, and every pull request reviewed before 0.20.0. A test holds
each to the voice's rule 4 (none of the factory words) and to the limits.

| Concern | Level | Title | Text |
|---|---|---|---|
| `checks-failed` | look | GitHub's "{name}" check failed on this change. (two or more: These checks failed on GitHub: {names}.) | The factory's own checks passed, so the fault may lie outside the code. Open the failed check before you {verb}. |
| `base-moved` | look | Main has moved on since this was built. | The change was tested against an older main. The two together have not been tested. |
| `checks-missing` | look | No check on GitHub has reported on this change. | The project runs checks there, and none has answered. Look at the pull request's checks before you merge. |
| `checks-unknown` | look | A check on GitHub gave a result the factory cannot read. | Look at the pull request's checks before you merge. |
| `checks-timeout` | look | The checks on GitHub have not finished. | They have run longer than the factory waits. Look at them before you merge. |
| `taken-over` | look | Someone changed this pull request outside the factory. | The factory no longer acts on it. Read what changed; merging or closing it is yours. |
| `tip-moved` | look | The branch no longer holds the commit that was reviewed. | Something else was pushed to it. Compare the branch with what was reviewed before you do anything with it. |
| `branch-exists` | look | A branch with this name is already on GitHub. | The factory will not push over it. Remove or rename that branch, then push again. |
| `repo-changed` | look | This pull request was opened in another repository than the project points at now. | Nothing is pushed or merged for it until the project points back. |
| `refused` | look | GitHub refused the merge. | Usually a rule on the repository, such as a required review. Open the pull request to see what GitHub asks for. |
| `verify` | look | The factory's own checks did not pass on this commit. | Do not merge it as it is. |
| `review` | look | This commit has no passing review. | Do not merge it as it is. |
| `withheld` | look | The reviewer was not shown the whole change. | Not shown: {what}. Read those parts yourself before you {verb}. |
| `escalated` | look | The reviewer asked for a person to decide. | {the review's reason, at most 300 characters} |
| `not-plain` | look | A line added to {file} may not be a plain fact. ({n} lines ...) | An instruction file is read by every later session. Read the lines listed in the detail before you {verb}. |
| `unfinished` | look | The reviewer found the change unfinished. | {the first thing it listed} |
| `tried-to-push` | look | The build tried to push its work by itself and was stopped. | A build should never do that. Read the change with extra care. |
| `door`, in the change | look | It changes something marked as hard to undo: {name}. | The change touches {why}. Read that part before you {verb}. |
| `door`, an instruction edit | look | It edits {files}, and builds are no longer allowed to. | The project's setting changed after this was built. Read the added lines before you {verb}. |
| `door`, otherwise | know | It was flagged as possibly hard to undo because of {why}. | The finished change touches none of the files that flag watches. |
| `tests-changed`, old tests pass | know | It changed {n} test files that already existed. | The tests that were already there still pass unchanged. |
| `tests-changed`, otherwise | look | It changed {n} test files that already existed. | The tests as they were before fail on the new code, or could not be run. Read what changed in {files}. |
| `size` | know | It is a large change: {files} files, {lines} lines. | |
| `instructions` | know | It edited {files}: {added} lines added, {deleted} removed. | |
| `unreviewed-end` | know | The build's last changes were not checked inside the build. | The final review read them. |
| `replayed` | know | This is an earlier build of the item, moved onto a newer main without building again. | |

"Settled while building" overrides this table for `door` otherwise, `tip-moved`,
`verify`, `review`, `withheld`, `door` in the change and `unreviewed-end`, and the `route`
sentence below (its items 1, 4, 11, 14, 16 and 19).

`{verb}` is "merge" or "push". The standing sentences:

- `mode`: "Nothing here needs checking. You merge every change in this project yourself."
- `route`: "Nothing here needs checking. This item was set aside for you to merge when
  it was sorted."
- `class`: "Nothing here needs checking. It changes kinds of file you have not cleared
  the factory to merge alone."

After merging, for doc notes: "Add {n} notes to {files} (the text is in the detail)."

A door's `why` is the record's `matched` text as the door check wrote it ("word
"publish" in the notes", a path). It is the factory's own short phrase, not a model's.

## Where it is shown

**The tab.** `factory_merge.pulls` sends `ask` (the object above) for every entry. The
row shows the ask in the shape above; the detail (today's note lines, and the reasons in
today's words under "Why the factory does not merge this itself") opens below it. A new
pure helper `fxAskLines(ask)` gives the lines, between sentinels, tested by
`editor_prompts.test.mjs`; `fxPullRows` uses it. The push, send-back and link controls
are unchanged.

**`factory prs`** prints, under each pull request's first line, the same lines
(`factory_asks.lines(ask)`), and ends with the detail's counts. `--full` adds today's
note lines and reasons. The first line keeps its id, name, number and "you merge it" or
"the factory merges it", without the joined reasons. `factory pr --open` prints the same.
A test ties `fxAskLines` to `factory_asks.lines` on the same cases.

**GitHub.** `factory_merge.body` opens with the ask and puts today's sections, unchanged,
inside one fold:

```
**What changed:** <changed>

## Before you merge, look at 2 things

1. **<title>** <text>
2. **<title>** <text>

## Good to know, no action needed

- **<title>** <text>

## After merging

- <line>

<details>
<summary>Full detail: 4 choices, 1 decision, 3 assumptions, 2 left out</summary>

Summary: ...
## Choices the build made
...
</details>

Built by the backlog factory from BL-012.
```

Every model text goes through `safe` and stands after a mark code wrote on the same
line; `LINE_STARTS` gains the new starts and the same test holds. A point's title is
bold by code's own marks around a safe text. The body is cut as today, inside the fold
first. A pull request that is pushed again gets the text of that moment, as today; later
concerns are not written into it (GitHub shows a failed check and a base that moved by
itself), and no line of the text claims to be current.

**Telegram.** The pull request's message becomes one of:

- "<project>: <id> <name> is waiting for you. {n} things to look at before you merge."
- "<project>: <id> <name> is ready for you to merge. Nothing needs checking."
- "<project>: <id> <name> is built. {n} things to look at before you push it."
- "<project>: <id> <name> is built and ready for you to push."

each followed by the address when there is one. `n` is the length of `look`. The alert
for a failed check keeps its own key and says the ready-made title for `checks-failed`.
The keys, the once-per-state rule and `READY_REASONS`' part in choosing the key are
unchanged. In the digest, a pull request with something to look at is "<id>: pull
request #N, {n} things to look at", and one without is "<id>: pull request #N to merge".

## The prompt

`factory_prompts/review.md` gains a section "Write the ask", which holds the shared voice
text (`{voice}`, filled from `factory_prompts/voice.md` by `stages.filled`) and says:
write `changed` for a product manager in two or three sentences, with no file name; write
one point for each entry of `concerns` and for each of your own three outcomes; say for
each whether it needs a look or is good to know; add at most three points of your own for
what a person deciding would want to know and no concern covers (behaviour beyond the
brief is the usual one); write `after` for what is left to the person. It names every
field of `ask`, and a test ties the prompt to the schema as for every stage.

The review prompt's pin to 0.18.1 moves: the fixture for `review` is written again from
this release's prompt in the mode `notes`, and the test's promise becomes what it was
for: in `notes` the prompt holds no word of the instruction edit. The build prompts'
pins stay.

## Schema

`reviewed.ask` needs schema version 9 (`core.ASK_SCHEMA_VERSION`). It is not a record
key of its own. A row whose review stored no ask stays at its version, so a project
moves to 9 at its first passed review on 0.20.0. Both pilots run one copy of the plugin.

## Rows from before

A row reviewed before 0.20.0 has no `reviewed.ask`. Its ask is built entirely from the
ready-made sentences and the build's summary, in the same shape, everywhere. Nothing is
migrated.

# Part 2: the question, the card and the alerts (0.21.0)

Part 2's plan is written after 0.20.0 has shipped and been read on real pull requests.
What follows is the design it starts from.

## A question before a build

```
BL-017 · Checks for the weekly report

One question needs your answer before this can be built

  When your edits go against a writing check twice, the app can stop
  enforcing that check. None of the new report checks can be switched
  off this way today. Which ones should your edits be able to switch off?

  a) Only the paragraph-length check  (recommended)
     The checks on wording always stay on.
  b) Every new report check
     Two disagreeing edits switch off any of them.
  c) None for now
     The switch is built but does nothing until a later item.

  This one waits for you, with no deadline: the item mentions CLAUDE.md,
  which was treated as sensitive when the item was sorted.

The factory will go ahead on these unless you say otherwise

  What users will notice (2)
  - Test runs are checked too; declined topics are not.
  - Warnings are saved with the report in its history.

  Engineering choices (5)
```

- **The questions run writes in the voice.** Its prompt gains the shared voice text and
  says: `why` is the situation in everyday words, so the question reads on its own;
  `question` is the question a product manager would be asked; a `label` and a `leadsTo`
  say what the user of the product gets. None of them names a file, a function or an
  identifier.
- **A new field, `detail`** (optional, at most `core.DETAIL_MAX`, 400), on an entry: the
  exact technical meaning, with the names. It is stored on the decision and on the
  assumption, given to the build and the review beside the question and the answer,
  written into the brief's "Decisions" and "Assumptions" sections after the answer, and
  shown to the operator only in the detail.
- **The door check reads `detail` too.** `factory_decisions._door` matches door words in
  the question, the context, the options' texts and the detail. Why: plain words match
  fewer door words, and nothing a model wrote may take a door away.
- **An assumption gains `says` and `notice`.** `says` (at most `core.SAYS_MAX`, 160) is
  one sentence of what the factory will do, in the voice. `notice` is `user` (someone
  using the product would notice) or `engineering`. Both are required of the run for an
  assumption; an entry without them is shown by its question and answer and counted as
  engineering.
- **Code writes why it waits.** One sentence from the decision's own record: a deadline
  and what happens at it, or that it waits for the operator with no deadline and why
  (the flag's name and why it fired, when the row records it). The six sentences of
  `factory_notify.DEADLINE_TEXTS` are written again in the voice, with the tab's
  `dxDeadlineText` beside them as today.
- **Where it is shown.** The Decisions tab's card takes the shape above (`dxCards`);
  `factory decisions` prints the same lines, and `--full` adds the engineering choices
  and the details. Telegram's decision message keeps its options and its buttons (they
  are how a decision is answered away from the desk) and gains the context line before
  the question; its closing sentences are written in the voice.
- **Schema.** `detail` on a decision or an assumption, and `says` and `notice`, need
  schema version 10 (`core.PLAIN_SCHEMA_VERSION`).
- **Precedents** keep the question and the answer as written. A precedent written before
  0.21.0 stays as it is.

## A review card

```
BL-021 · Export the history as a CSV file

The factory suggests splitting this into two items
  The export and the scheduled email are separate pieces of work, and
  the email needs a decision the export does not.

If you accept
  BL-021 is closed and two new items take its place.
```

- **The grooming run writes `ask`:** `{"proposes": <at most 160>, "why": <at most
  300>}`, in the voice, kept or left out as in Part 1 and never a reason to refuse the
  groom. Without one, the card shows the ready-made headline for its verdict and the
  groom's `summary`.
- **Code writes the headline and "If you accept"**, from the card's reason and from the
  accept's own plan (`intake.one_click_plan` for a split or a merge), one sentence per
  kind of card. A door that will be carried, and one that refuses the accept, are said
  there in the voice.
- **The server sends the words.** `factory.status` sends each card's `ask`
  (`{"headline", "proposes", "why", "accept", "notes"}`), built by `factory_asks.card`.
  The tab's `REASONS` table goes; `fxReviewCard` shows what it is sent. The cards with
  no groom behind them (a route waiting in report mode, an item triage could not
  evaluate, too many questions, a build that stopped on a question) get ready-made
  headlines and their existing texts.
- **Schema.** `groom.ask` needs version 10 as well.

## Alerts

No model is behind an alert. Each becomes one ready-made entry of
`factory_asks.ALERTS`: what happened, what it means, what to do.

| Today | In the voice |
|---|---|
| "on hold (login): claude is not logged in ...; run "factory resume" when it is fixed" | "The factory has paused itself because its Claude login has expired. Nothing is built until you log in again (run claude and type /login), then run factory resume." |
| "on hold (limit) ...; next check at ..." | "The factory has paused itself because the plan's usage limit was reached. It starts again by itself after {time}." |
| "<id> is parked (it was at build): build failed 3 times: ..." | "<id> has stopped: building it failed 3 times. Last problem: {reason}. Send it back with a note, or take it out of the factory." |
| "a commit failed: ..." | "The factory could not save its changes to git: {reason}. Nothing is lost; the changes wait until a commit works." |
| "the merge step failed: ..." | "The factory cannot reach GitHub or was refused there: {reason}. Pull requests wait until it can." |
| "Not now: build is set aside (workspace): ..." | "Nothing is being built for now: {detail}." |

- **One source.** `factory.status` sends each standing state's sentence ready-made; the
  tab's health panel, `factory status`, `doctor`'s notes and Telegram's alerts read it.
  `hold_summary` builds from the table. A test ties the tab to Python for each.
- **The detail a kind carries** (a model's name, an item, a time) is filled from the
  same facts as today. The exits stay what they are: `factory resume`, `factory leave`,
  a setting.
- **The digest** keeps its form; its sentences for what needs the operator are the same
  ready-made ones.

# Both parts

## Testing

- The limits, `kept` on every malformed shape, and "never refused": a review result with
  a broken `ask` passes validation and stores what is well-formed.
- `concerns` and `pull_ask` on rows for each concern, each always-a-look rule, a point
  whose concern is no longer in force, a row from before, a row of a wrong shape.
- Every ready-made sentence: filled without a leftover mark, within the limits, and free
  of the factory words of the voice's rule 4 (one list, in the test).
- The pull request's text: the ask on top, the fold, `LINE_STARTS`, the cut inside the
  fold, and the detail equal to 0.19.0's text for the same row.
- The tab's `fxAskLines` against `factory_asks.lines`; the Telegram texts and their
  keys; the digest.
- The prompt names every field of `ask` and holds the voice text; the voice text is one
  file, and every prompt that carries it carries it whole.
- The isolation walk passes a review result with an `ask` and reads it back at the pull
  request.
- Part 2: the same for `detail`, `says`, `notice`, the door check on `detail`, the
  card's ask and each alert.

## The trial

After 0.20.0: the maintainer reads the next three real pull requests' asks in the tab
and says for each whether they could decide from it. After 0.21.0: the same for the next
three questions and the next review card. What they say is written under "Settled while
building".

## Not yet measured

- How well a review keeps to the voice, and how often its points are kept.
- Whether a review's `changed` is right about the change.
- Whether writing the ask changes the review's verdicts or its cost.
- The fold on GitHub (`<details>` with headings inside) as the real service draws it.
- The new Telegram texts on the real service.
- Whether plainer questions change how often a decision gets a door, or how well a
  build follows the answer (Part 2).

## Stated limits

- **The ask is a model's words.** The reviewer can understate a concern or call
  something good to know that deserved a look, outside the always-a-look list. Code
  guarantees only that every concern in force is named, and where the costly ones stand.
- **`changed` is not checked against the diff.** Nothing verifies that it describes what
  the change does.
- **A ready-made sentence is general.** It cannot say what a failed check means for this
  change.
- **The pull request's text on GitHub is as old as its last push.** A concern that came
  later is in the tab and the command line. On Telegram a failed check has its own
  message, and anything else is at most counted.
- **A reviewer's words can still mislead.** Where code holds a point under "Before you
  merge" its words are the reviewer's own, except for the two concerns code always says
  itself (item 13 of "Settled while building").
- **Nothing checks the voice.** A model may still use a factory word or a code name.
- **A reviewer's point outlives its facts only until they change:** a point is dropped
  when its concern leaves, but a point's own sentence is not rewritten when a fact
  inside it changes (a size after a rebuild is a new review, so a new ask).

## Settled while planning

Part 1, written with its plan (`docs/superpowers/plans/2026-12-25-factory-asks.md`). Part 2's
list follows it.

1. **The ask is built for every pull request at merge**, the ones the factory will merge
   by itself included. Such a one has no `look` (if it had one it would not merge alone)
   and no `standing`. Overridden: it can carry a reviewer's `look`, which nobody reads
   before the merge (item 12 of "Settled while building").
2. **`standing`** is set only when `look` is empty and the pull-request record's `why`
   holds one of `mode`, `route`, `class`: the sentence of the first of the three, in that
   order.
3. **A reviewer's `know` point about an always-a-look concern is shown under "Before you
   merge"** as it was written (its `text` may be empty). Nothing rewrites a model's
   sentence.
4. **A reviewer's point about a concern that is no longer in force is not shown.** It
   stays on the row.
5. **`changed` without a review's:** the build's `summary` as one plain line, cut to whole
   sentences (a sentence ends at ". ", "! " or "? " or at the end) that fit
   `ASK_CHANGED_MAX`; when the first sentence alone is longer, its first
   `ASK_CHANGED_MAX - 3` characters cut back to a whole word, then "...". `changedBy` is
   `build`. With no summary: "The build gave no summary.", `changedBy` `code`.
6. **The review prompt's pin moves.** `tests/fixtures/prompts_0_18_1/review.md` is deleted and
   `tests/fixtures/prompts_notes/review.md` is written from this release's review prompt
   filled in the mode `notes`. The tests that compared the review prompt with the 0.18.1
   copy compare with the new file; their promise is what it was for: in `notes` the review
   prompt holds no text of the instruction edit (the test also checks that the filled
   `notes` prompt holds none of `instructionEdits`' edit-mode sentences, by comparing with
   the `edit` filling: the two differ exactly at the `{instructions}` parts). The other
   four pinned prompts stay in `prompts_0_18_1` and stay equal.
7. **`detail` counts:** `choices` is the number of `build.choices`, `decisions` of the
   row's `decisions`, `assumptions` of its `assumptions`, `leftOut` the number of
   `build.followUps` plus the build's surfaces whose status is `left-out` (what
   `factory_merge.notes` calls `leftOut`). Each counts only well-formed entries, as
   `factory_merge.body` reads them.
8. **A door's `why` in a sentence.** The door check writes `matched` as a short phrase
   (`word "publish" in the notes`, `path api/shared/auth.js`: read
   `factory_doors.py` for the exact forms). The ready-made title is "It was flagged as
   possibly hard to undo because of the {why}." and, with no `why`, "It was flagged as
   possibly hard to undo." The in-the-change text is "The change touches the {why}."
   and, with none, "The change itself matched that flag."
9. **The command line's indent.** Under a pull request's first line: `changed` as
   `    What changed: <text>`; a `head` as `    <text>:`; a `point` as `      <text>`; a
   `more` as `         <text>`; a `know` and an `after` as `      - <text>`; `standing`
   and `detail` as `    <text>`. Without `--full` the detail line ends
   ` (more: factory prs <path> --full)`, with the path through `shlex.quote`.
10. **The first line of `factory prs`** keeps the id, the name, the number or "not
    pushed", and who merges ("you merge it", "the factory merges it", "the factory merges
    it after you push it (...)"), without the joined reasons and without the results
    (verification, review): those move to `--full`, on a line `results: <today's words>`.
    `PullRequestWordingTest` keeps tying those words to the tab's detail.
11. **Telegram.** `n` things: "1 thing to look at" for one. The four sentences are the
    spec's. The message's key and when it is said are unchanged; only the text changes.
    `READY_REASONS` goes: it chose the old words and nothing else. `detail: minimal`
    texts are unchanged.
12. **The digest.** A pull request with `look_count` above 0 is "<id>: pull request #N,
    {n} things to look at" ("1 thing"); with 0, "<id>: pull request #N to merge". The
    lines for one waiting to be pushed keep their form with the same count wording. The
    minimal digest's counts are unchanged.
13. **In the pull request's text** the standing sentence is a paragraph of its own after
    the "Good to know" and "After merging" sections, directly before the fold (where
    `asks.lines` puts it); `LINE_STARTS` gains "Nothing here needs checking" (no full stop). The summary of the
    fold is "Full detail: ..." as `lines` gives it, or "Full detail" when every count is
    0. The fold is always written.
14. **The cut.** A text longer than `BODY_MAX` is cut inside the fold, at the end of a
    line, with `BODY_CUT` (which now names `factory prs` with `--full`), and the closing
    `</details>` and the last line are always written.
15. **The tab's detail** holds what the row shows today (the results, the reasons in
    today's words after "Why the factory does not merge this itself: ", every note
    line), inside one closed `details` element whose summary is the ask's detail line
    (or "Full detail"). The push, send-back and link controls stay outside it.
16. **`factory_asks` checks a plain line itself** (`_plain(text, most) -> bool`: a string,
    not empty after strip, no line break, no control or format character, no lone
    surrogate, within `most`), with the same answers as `stages.plain_line_problem` on
    the cases of a test the two share.
17. **`reviewed.ask` on a `changes`** is never stored, and core refuses none there (core
    does not tie `ask` to the verdict: a row can arrive with a pull).
18. **Nothing is said in an event but the two counts** (`points`, `dropped`). The ask's
    words are on the row.
19. **A flag on the item beside an instruction edit nobody cleared is a thing to look
    at**, though the flag alone would be good to know.
20. **A pull request that was changed outside the factory, or whose push was refused, says
    at least "1 thing to look at" on Telegram and in the digest**, whatever its ask counts.
21. **The digest names no failed check**, only how many things there are to look at. A
    check that failed in quiet hours is named in the tab and by `factory prs`, and on
    Telegram only counted.
22. **An opened detail stays open** when the tab draws itself again (every 30 seconds).

### Part 2 (0.21.0)

Part 2, written with its plan (`docs/superpowers/plans/2026-12-25-factory-asks-part-2.md`).
These decide what the spec's Part 2 leaves open, and override it where they differ.

1. **No validator requires a new field.** `detail`, `says`, `notice` and the groom's `ask`
   are in the result schemas as bare types. `questions_validate` and `groom_validate`
   report no problem for them, whatever they hold. `asks.kept_entry` and `asks.kept_groom`
   leave out what is not well-formed before the row is written, and core stays strict
   about what is stored. The `questions-listed` and `groomed` events count what was left
   out (`dropped`, only when it is above 0). Why: a questions run or a groom that passes
   today must still pass, and the CLI enforces a limit it is given (measured on
   2026-12-25).
2. **A `detail` that is left out is still read for a door word.** `questions_next`
   matches the raw string against the door list first, and a match sets the stored
   entry's `irreversible` to true. That also turns an entry the screen would have assumed
   into a question. It is stricter, never looser, and happens only when a `detail` is left
   out. Why: nothing a model wrote may take a door away, and leaving out the one text that
   named it would.
3. **The run is asked for `says` and `notice` on every entry**, since code or the screen
   can turn any entry into an assumption. They are read wherever an assumption is made.
   The prompt asks for the voice in `answer` too. Why: the operator reads the `answer` in
   every assumption that has no `says`.
4. **An assumption without a `notice`, or with `notice` `user` and no `says`, is counted
   with the engineering choices.** Nothing is hidden: the count is shown, and the tab's
   fold and `--full` list every one. One with no `says` is shown as its question and its
   answer (`asks.joined`). The two lists are headed "What users will notice ({n})" and
   "Engineering choices ({n})".
5. **The screen changes in its prompt only.** `screen.md` names the three fields as data
   and says to read `detail` for the exact meaning when it compares a question with a
   precedent. It gets no `{voice}` line and writes nothing an operator reads.
6. **`detail` in the brief** is the end of the record's own line: ` Detail: <detail>`.
   A record without one gives today's line exactly, and no hash moves.
7. **The build's prompts do not change.** `build.md`, `build_full.md` and the build
   agents' prompts stay pinned to `tests/fixtures/prompts_0_18_1/`. The build gets
   `detail` as a key of its input and in the brief's lines. `review.md` names it. One
   function (`decisions.given`) makes what the build and the review are given, and it never
   holds `says` or `notice`.
8. **In the pull request's detail** a decision or an assumption with a `detail` has one
   more line under it, `Detail: <detail>`. Each line there is a bullet, and a bare text
   would read as one more decision. The ask's counts count records, so a section can hold
   more lines than its count. A question that ends with a question mark is joined to its
   answer by one space and no colon (`asks.joined`), on GitHub, in the tab's detail and in
   `--full`. The choices the build made are joined the same way.
9. **Why a decision waits** is one of these sentences (`asks.WAITS`), chosen by one
   function in Python (`decisions.waits_text`), with the tab's `dxDeadlineText` beside it
   under the wording test:

   | Key | Sentence |
   |---|---|
   | `on` | If you do not answer by {when}, the factory goes with {label}. |
   | `on-passed` | The time to answer has passed. The factory goes with {label} the next time it runs. |
   | `on-stopped` | The time to answer has passed. The factory goes with {label} once it is running again. |
   | `report` | This waits for your answer. The factory chooses nothing by itself in this project. Left to itself it would go with {label} at {when}. |
   | `report-passed` | This waits for your answer. The factory chooses nothing by itself in this project. Left to itself it would have gone with {label} by now. |
   | `waits` | This waits for your answer. Nothing is chosen for you. |
   | `doubted` | An earlier answer of yours may fit here, but the factory is not sure it does. This waits for your answer. |
   | `door` | This one waits for you, with no deadline: it was flagged as possibly hard to undo because of {cause}. |
   | `door-stated` | This one waits for you, with no deadline: the factory judged that it may be hard to undo. |
   | `door-plain` | This one waits for you, with no deadline: it was flagged as possibly hard to undo. |

   `{cause}` is the row's flag record said as Part 1 says it (`asks._cause`). No sentence
   says that something cannot be undone: code knows only that a flag matched. A decision
   on an item that is not waiting at its questions (put there by hand, or being worked
   on) takes the `waits` sentence. On Telegram a decision with no buttons, and a flagged
   one never has any, ends with "Answer in the Decisions tab." after its sentence. Items
   25 and 26 say more about which sentence is chosen.
10. **A review card's headline is always code's.** The groom's `proposes` and `why` stand
    under it, and only on a card whose headline reason is a groom's. Why: Accept acts on
    the verdict, not on a model's sentence. A card with several reasons takes its headline
    from the first of them in `CARD_ORDER`; the others' headlines are notes. The order is
    `too-many-questions`, `build-blocked`, `groom-done`, `groom-retire`, `groom-split`,
    `groom-merge`, `groom-report`, `groom-pending`, `triage-not-evaluated`,
    `triage-sent-back-again`, `triage-send-back`, `triage-report`.
    The two that cannot be accepted come first, then the verdicts that end the item, then
    the suggested changes. `triage-report` is last and never a note, because it says no
    more than that the card waits. A card none of whose reasons is known is headed
    "This item needs your decision before the factory goes on."
11. **The cards' sentences** (`asks.CARDS`; `{id}`, `{n}` and `{target}` are code's):

    | Reason | Headline | If you accept |
    |---|---|---|
    | `groom-report` | The factory suggests changes to this item and has not made them | The changes below are made to {id}, and it goes on to be built the way you choose. |
    | `groom-pending` | The factory suggests changes to this item that need your go-ahead | The changes below are made to {id}, and it goes on to be built the way you choose. |
    | `groom-done` | The factory thinks this is already built | {id} is closed as already done. Nothing is built. |
    | `groom-retire` | The factory suggests dropping this item | {id} is closed. Nothing is built. |
    | `groom-split` | The factory suggests splitting this into {n} items | {id} is closed and {n} new items take its place, with its priority and what it depends on. |
    | `groom-merge` | The factory thinks this repeats {target} | {id} is closed and noted on {target}. Items that depend on {id} will depend on {target}. |
    | `triage-report` | The factory has looked at this item and waits for your go-ahead | {id} goes on to be built the way you choose below. |
    | `triage-not-evaluated` | The factory could not work out how to handle this item | {id} goes on to be built the way you choose below. |
    | `triage-send-back` | The factory thinks this item is not ready to be built yet | {id} goes on to be built anyway, the way you choose below. |
    | `triage-sent-back-again` | The factory still thinks this item is not ready to be built | {id} goes on to be built anyway, the way you choose below. |
    | `too-many-questions` | This item is too open to build: it would need more than five answers from you | (none: it cannot be accepted) |
    | `build-blocked` | Building this stopped on a question the factory could not settle | (none: it cannot be accepted) |

    `{n}` is "several" when the parts cannot be used, and `{target}` is "another item" when
    none is named. Each "If you accept" sentence is true of `intake._accept`'s own branch
    for that card. Accept makes the pending changes itself, so `groom-pending` says what
    `groom-report` says. `triage-report` does not say that the item is ready to be built,
    because its route may ask for answers first. A reason that is not a verdict's own
    (`groom-report`, `groom-pending`, every `triage-` one) goes with the verdicts `stands`
    and `revise` only; under another verdict there is nothing to accept. Where Accept is
    refused for the item as it is now, the sentence is left out and the last note says why.
12. **The cards' notes** (`asks.CARD_NOTES`):

    | Key | Case | Sentence |
    |---|---|---|
    | `closed` | an item already shipped or discarded | {id} is already marked {status} in the backlog, so there is nothing to accept. Remove it. |
    | `split-flag` | a flag passed on by a split | This work was flagged as possibly hard to undo{cause}. Each new item carries a note of that flag. |
    | `merge-flag` | a flag passed on by a merge | This work was flagged as possibly hard to undo{cause}. {target} gets a note of that flag. |
    | `refused-flag` | a flag that refuses the accept | {id} cannot be accepted this way: it was flagged as possibly hard to undo{cause}, and a flag on it cannot be passed on here. Send it back or remove it. |
    | `too-many-questions` | too many questions | Send it back with a note that makes it specific, or remove it. |
    | `build-blocked` | a build that stopped on a question | Send it back with a note that answers the question, or remove it. |
    | `parts` | a split whose parts cannot be used | The suggested items cannot be used as they are. Send it back or remove it. |
    | `changed` | a split of an item that changed since | {id} has changed since the factory looked at it. Have it looked at again, or remove it. |
    | `changed-text` | a new name or description for an item that changed since | {id} has changed since the factory looked at it, so the suggested name or description cannot replace what is there now. Accept it without the changes, have it looked at again, or remove it. |
    | `no-basis` | a split, or a new name or description, with no record of what the groom read | The factory kept no record of what {id} said when it looked at it. Send it back or remove it. |
    | `no-target` | a repeat with no other item named | The factory did not say which other item this repeats. Send it back or remove it. |
    | `target-gone` | a repeat of an item the backlog no longer holds | {target} is not in the backlog. Send this item back to be looked at again, or remove it. |
    | `target-closed` | a repeat of an item that is no longer open | {target}{name} is {status}: it is no longer open. Send this item back to be looked at again, or remove it. |
    | `nothing` | nothing to accept yet | There is nothing to accept for {id} yet. Send it back or remove it. |
    | `no-plan` | no plan for building it yet | The factory has not yet worked out how to build {id}. Send it back or remove it. |

    `{cause}` brings its own space and brackets, " (<the cause>)", and is left out when no
    cause is on record. In `refused-flag` it is also left out when the item has two flags
    and one of them can be passed on, because the plan names only the first. That a flag is
    passed on is said only where Accept is offered. The flag notes
    speak of a note and not of a flag that is kept: a flag found only by a path is written
    down on a part or a target, but is not always found there again. `no-target` covers an
    item that names itself.

    `intake.door_sentence` and the refusals `_accept` raises keep their texts: the first is
    what the flag check reads in the notes, the second is the command line's.
13. **The card's selector and tag.** The selector shows "The factory merges it", "You
    merge it" and "Ask me questions first" for `hands-off`, `operator-merges` and
    `needs-decisions`; the values sent do not change. The Ready table uses the same three,
    under the heading "How it goes on", and "not chosen yet" for an item with no route on
    record. The tag that names the groom's verdict goes. The form that disputes an
    assumption shows its stored question ("You are answering: <question>") and its `detail`
    before it is sent.
14. **The alerts** (`asks.ALERTS`). Nineteen kinds, everything the status record holds as
    a standing state:

    | Kind | Sentence |
    |---|---|
    | `hold-login` | The factory has paused itself because it could not use its Claude login ({detail}). Nothing is built until it can. If you are logged out, run claude and type /login. |
    | `hold-limit` | The factory has paused itself because the plan's usage limit was reached. |
    | `hold-start` | The factory has paused itself because it could not start Claude on this computer ({detail}). If it keeps happening, run factory doctor. |
    | `hold-service` | The factory has paused itself because it could not get an answer from Claude's service ({detail}). |
    | `hold-model` | The factory has paused itself because the model it is set to use{model} cannot be used: {detail}. Choose another model in the settings, then run factory resume. |
    | `hold-api-billing` | The factory has paused itself because its work would be charged to an API key and not to your plan. Nothing is built until that is fixed. Then run factory resume. |
    | `hold-overage` | The factory has paused itself because its work started to spend extra-usage credits. Nothing is built until you have decided about that. Then run factory resume. |
    | `hold-connectors` | The factory has paused itself because a run loaded tools it was not given: {detail}. Nothing is built until they are gone. Then run factory resume. |
    | `hold-unverified` | The factory has paused itself because it could not confirm that its last run kept to its rules: {detail}. Nothing is built until you have checked. Then run factory resume. |
    | `hold-other` | The factory has paused itself: {detail}. Nothing is built until it is fixed. Then run factory resume. |
    | `parked` | {id}{name} has stopped: {doing} failed {times}. Last problem: {reason}. Send it back with a note, or take it out of the factory. |
    | `parked-other` | {id}{name} has stopped: {reason}. Send it back with a note, or take it out of the factory. |
    | `commit` | The factory could not save its changes to git: {reason}. Nothing is lost; the changes wait until a commit works. |
    | `merge` | The factory could not finish its work on pull requests: {reason}. It tries again by itself. |
    | `not-now` | {opening} for now: {detail}. It starts again by itself once that is gone. |
    | `main-behind` | Your copy of the main branch {behind} the remote copy, and the factory could not bring it up to date: {reason}. Building does not wait for this: it starts from the remote copy. |
    | `stopped` | The factory is stopped: {by} stopped it. Nothing runs until you resume it. |
    | `stopped-everywhere` | Every factory on this computer is stopped: {by} stopped them. Nothing runs until you resume them. |
    | `off` | The factory is switched off for this project. Nothing runs until it is switched on. |

    Some marks are optional. `{model}` in `hold-model` is " (<model>)", or nothing when no
    known model is named. `{name}` is a space and the item's name, at most 80 characters
    (`asks.NAME_SHOWN`), or nothing, so a stopped item is named as "BL-012 Export the
    history has stopped". `{times}` is "once" or "<n> times". `{behind}` is "is
    1 commit behind" or "is <n> commits behind", or "may be behind" when nothing was
    counted (another branch is checked out, say). `{by}` is "a command", "the
    Factory tab", "a Telegram message" or "a stop file". A missing reason or detail reads
    "no reason was recorded", also after "Last problem: " of an item that stopped. A kind nobody knows reads "Something about the factory needs a look. Run factory doctor."

    The four pauses the factory ends by itself (`hold-login`, `hold-limit`, `hold-start`,
    `hold-service`) add clauses (`asks.ALERT_CLAUSES`): `again` first, when the time of the
    next try is known, then at most one of the others:

    | Clause | When | Text |
    |---|---|---|
    | `again` | the time of the next try is known | It tries again by itself after {next}. |
    | `item` | an item's run raised it on a known model | It happened while working on {item} with the model {model}. To try again now, run factory resume. If only that item keeps causing it, run factory leave {item} first, or choose another model for it. |
    | `item, no model` | an item is named and no known model | It happened while working on {item}. |
    | `job` | the daily job's run raised it on a known model | It happened while {job} with the model {model}. To try again now, run factory resume. If only that keeps causing it, first set stages.{name}.mode to "off" in factory/config.json or change its model. |
    | `model` | it was raised on a known model, by neither | It happened with the model {model}. To try again now, run factory resume. |
    | `login` | `hold-login` with no known model | To check now, run factory doctor with --probe. |

    `{doing}`, and `{job}` in the clause for the daily job, are the stage in everyday
    words (`asks.STAGE_WORDS`): groom "checking it against the code", triage "working out
    how to build it", questions "listing what needs an answer", screen "sorting its
    questions", decide "waiting for your answers", build "building it", verify "testing
    it", review "reviewing it", merge "merging it", docs "writing its documents",
    prioritize "putting the backlog in order"; any other is "working on it". `{opening}`
    is "Nothing is being built", "Nothing is being tested", "Nothing is being reviewed"
    for build, verify and review, and "Nothing new is being started" for any other stage.

    Each sentence is true of the code that raises the state. `hold-login` says that the
    login could not be used, not that it has expired: code sees a refusal, not its cause.
    The limit's pause does not simply end at a time: the factory tries first. `factory
    leave` alone ends no pause, and the cause may be the whole account, so the clauses for
    an item and for the daily job say `factory resume` first. A pull
    request fault of one item does not stop the others, so `merge` does not say that they
    wait, and it differs from the spec's sentence on purpose: such a fault is not always
    GitHub's. `main-behind` says "the remote copy", because the remote may be another than
    GitHub, and that building does not wait for it.
15. **What an alert fills in is shown as it is.** A hold's `detail`, a parked row's reason
    and a set-aside stage's `detail` are texts code or a tool wrote; they stand inside the
    ready-made sentence, bounded, and are not rewritten in this release. The words test
    covers the templates.
16. **The states that stay as they are:** the launcher not running, a failed last tick, a
    failed login check, a blackout window, waiting for its turn or for budget, idle,
    running, Telegram's own troubles, unpushed commits, an editor's port. They depend on
    the clock or are states of the moment, and are not in `ALERTS`.
17. **Telegram's alert for a hold is the sentence alone.** The sentence says what to do,
    so `HELD_END` is gone. Which holds are sent, each key, the texts at the detail
    `minimal` and the rule for quiet hours do not change. Doctor says the same sentences,
    and what only doctor knows (since when, its own advice, the name of the remote) stands
    beside them. In the digest a sentence is held to 300 characters
    (`factory_notify.FAULT_MAX`), so that a cut never takes one.
18. **Telegram's decision message** gains the decision's context as one line before the
    question, at the detail `full` only, and it is the first thing left out when the
    message is too long (then each `leadsTo`, then the item's name, as today). The detail
    `minimal` is unchanged. This reverses decision 11 of the decisions spec for `full`,
    as Part 2 of this spec says. `detail` is never sent. The digest of a decision gains no
    field, so no message is sent again because of the upgrade.
19. **What a review was not shown, in everyday words** (`asks.WITHHELD_WORDS`, a follow-up
    of 0.20.0). The stored texts stay; the ask's point says:

    | Stored form | In the ask |
    |---|---|
    | `binary: N file(s) git counts as binary, not shown: <names>` | {n} that cannot be read as text ({names}) |
    | `cut: N file(s) with lines cut at 2000 characters: <names>` | the ends of very long lines in {names} |
    | `left out: N file(s) whose diff did not fit in the budget: <names>` | all of {names}: the change was too large to show whole |
    | `left out: N file(s) git took longer than its time limit on: <names>` | all of {names}: {they} took too long to prepare |
    | `left out: N file(s) not diffed within N seconds: <names>` | all of {names}: {they} took too long to prepare |
    | `left out: N file(s) whose name git cannot be given: <names>` | {n} whose {name} could not be read |
    | `left out: N file(s) git gave no diff for that shows the change: <names>` | all of {names}: {their} change could not be shown |
    | `not listed: N more changed file(s), neither listed nor shown` | {more} that {are} not even listed |

    `{n}` is the count with its noun ("1 file", "3 files") and `{more}` the same for "more
    file". The other marks are the singular or the plural by that count: "it" or "they",
    "its" or "their", "name" or "names", "is" or "are". The point's text stays "What it
    missed: {what}. Read those parts yourself before you {verb}." with the parts joined by
    "; ". A stored text is cut at 200 characters, so at that length the last name may be
    half a name: it is left out for "and others", or, when it is the only one, shown with
    "..." (without the comma, when the cut fell right after it). Parts that do not fit in the
    point are said as "; and other parts", with no number, because a number there would be
    read as files. A stored text in no known form, or cut before its names, is shown as it is.
20. **A row that would not fit.** When the row with every `detail` would leave less than
    4 KiB free (`questions.DETAIL_ROOM`, for what the screen adds), `questions_next` stores
    it without the details, each read for a door word first. When that is not enough, every
    `says` and `notice` goes too. What is left out is counted in the event's `dropped`. Why:
    with every entry at its limits those two can be what makes the row too large, and a run
    that passes today would then fail. A test builds a result with every text at its limit.
21. **Names and forms.** A board entry's review card is `ask`, its decision card
    `questionsAsk`; the status's list is `alerts`. An option is printed with its stored
    key and `)`: `a) CSV`. Each surface keeps its own form for a decision's deadline (the
    tab UTC, Telegram the configured zone, the command line the stored time). A time inside
    an alert's sentence is in UTC on every surface, with "UTC" written.
22. **Three small follow-ups of 0.20.0 are in this plan** beside item 19:
    `factory prs --full` and `factory decisions --full` print a decision's or an
    assumption's line whole; the test word no code prints is replaced;
    the joint after a question mark (item 8).
23. **The decision card's headline follows the item's stage** (`asks._open_headline`). At
    `decide` it is "One question needs your answer before this can be built" or "{n}
    questions need your answer before this can be built". At any other stage, or with none
    that can be read, it is "One question on this item is still open" or "{n} questions on
    this item are still open". Why: only at `decide` does an item wait for its answers. One
    moved on by hand is built with its question open. The line above the assumptions is
    "The factory will go ahead on these unless you say otherwise".
24. **`says` and `notice` are not copied when the screen chose another option than the
    recommended one.** `detail` is copied always. Why: `says` describes the option that was
    not taken, and would tell the operator something the factory will not do. A disputed
    assumption's `detail` goes onto the decision it becomes; its `says` and `notice` do not.
25. **What a flag on the row changes in the sentence.** A reversible decision at `decide`
    on a row with a recorded flag gets a door sentence at once. Why: no default is taken
    there, so "the factory goes with" would be untrue until the next tick closes the
    decision. A cause is named only when the row's flag is the one the decision names;
    otherwise the sentence is `door-plain`. Why: a decision can be flagged through a word of
    its own while the row's record speaks of another flag, or of none.
26. **Who says a sentence that depends on the time.** Each sentence comes with `clock`.
    When it is true the tab words the line itself (`dxDeadlineText`) and again as time goes
    by; when it is false the tab shows the sent text, because only Python knows a flag's
    cause. Before the deadline the `on` sentence is also used while the factory is stopped
    or switched off; once the time has passed it is `on-stopped`. `asks.waits` says the
    `waits` sentence for a key nobody knows and for a sentence whose option or time is
    missing.
27. **Shapes the code needed.** `asks.card(item, plan=None, stale=None, target=None)`: `target`
    is a repeat's target (item 10 of Part 2's "Settled while building"), and `stale` is what
    `intake.stale` answered, because Accept refuses a split, or a new name or description,
    on an item that changed since. Beside its words it returns `offerAccept` and
    `removeOnly` (item 34). `asks.alert` and `asks.standing` take an optional last
    argument `most`, the limit of one sentence. `asks.hold_facts(hold)` turns a hold into
    the facts of its sentence. A board entry has `ask` only at `decide`, the only stage at
    which a row keeps a review record. `hold_summary` keeps its argument `cfg` for its
    callers and no longer reads it.
28. **A groom's `ask` that would crowd the row is left out** (`stages._kept_ask`): the row
    must keep 4 KiB free with it (`stages.ASK_ROOM`). Its parts are counted in `dropped`.
    Why: a groom that fits without the ask must not fail because of it.
29. **What is no longer shown:** the stage a parked item was at, in Telegram's alert, when
    its reason does not name it; the `check` of a stage set aside. The state and the events
    still hold them. No alert's sentence shows the detail of a `limit`, `api-billing` or
    `overage` pause (`factory resume`, the events and `--json` still do).
30. **Parked items in the digest and in `factory status`.** The digest keeps one short line
    for each ("BL-015 Stuck: has stopped."), because its own alert told the reason.
    `factory status` prints no line for them, as today; `--json` has them in `alerts`.
31. **The switch of the deadline sentences is one commit, the tab's.** `asks.WAITS` comes
    first, and `factory_notify.DEADLINE_TEXTS` becomes six of its sentences only
    together with the page's `dxDeadlineText`; `DOOR_END` goes in the same commit. Why: the
    wording test ties the two sides. For a flagged decision Telegram says the sentence of
    `decisions.waits_text`, but `door-plain` where the key is `door` (item 11 of Part 2's
    "Settled while building").
32. **What `factory decisions` adds to the card.** It keeps its own door check: at `decide`
    a reversible decision of an item that has a door today gets the door sentence, which
    `waits_text` does not see from the item's text (the status asks it on every refresh of
    the tab). It prints a decision's id, and an assumption's number as `index` + 1, because
    `factory decide` takes those. It says the earlier answer a decision was matched with
    ("An earlier answer of yours (D-003) would choose: <label>.") and, with `--full`, where
    an assumption comes from ("Source: <source>." or "No source: the factory assumed it.").
    The tab says the same words. Without `--full` it ends with the command that prints the
    rest ("Full detail: factory decisions <path> <id> --full") when there is more.
33. **Where the decision card is shown.** `questionsAsk` is on every board entry with an
    open decision or an assumption. `factory decisions` lists the items at `decide` and
    `build`, as today. The tab shows the whole card at those two stages. Anywhere else it
    shows the headline and the open decisions, without the "go ahead" line and the
    assumptions, since nothing goes ahead on them there.
34. **When the tab offers Accept.** The server says it: `asks.card` returns two bools.
    `offerAccept` is true when `accept` is a sentence; when Accept goes through only with
    "Without the suggested changes" ticked (`changed-text`, or `no-basis` on a new name or
    description), where `accept` is `None` and a note says why; and when none of the card's
    reasons is known to this release and the card says of no refusal. It is never true for a
    closed item, or for a split or a repeat whose flag cannot be passed on. `removeOnly` is true for an item already shipped or
    discarded, whose card offers Remove alone. The page reads those two and holds no list
    of its own; without a boolean `offerAccept` (an older server) it goes by `accept` being
    a sentence. A repeat whose target is gone or closed has no Accept either, and the server
    says so (`target-gone`, `target-closed`); an open target is named in the card's key
    `target` ("Merges into BL-004 <name> (<status>)."), from what `factory.status` hands
    `asks.card`.
35. **The page's words around a card** are everyday words too. On a review card: "If you
    accept" (right after the card's opening, above the changes), "What Accept would write"
    (over the changes, or "What the factory suggests" when no "If you accept" is shown), "How the factory rated it (0 to 2)", "Look at it
    again", "What should the factory look at this time? (1 to 500 characters)", "How it goes
    on", "Choose one", "Choose how it goes on first.", "(suggested)" and "Without the
    suggested changes". On a decision: "Exact meaning" (the closed part), with the server's
    line on what flagged it (item 12 of Part 2's "Settled while building"). Under "Waiting on you" stands one line by the questions mode:

    | Mode | Line |
    |---|---|
    | `on` | When a question has a time to answer by and you do not answer by then, the factory goes with the answer it suggested. |
    | `report` | The factory chooses nothing by itself in this project. An item goes on only when you have answered its questions or pressed Continue. |
    | `off` | The factory asks no new questions in this project. What is here was asked before. |

    The health area is labelled "Paused" for a hold and "Changes are not saved to git" for
    a refused commit, and the parked items stand under "Stopped".
36. **Sentences the page adds by itself**, beside the server's:
    - a flag on a card with a choice of how it goes on: "This was flagged as possibly hard
      to undo (<cause>), so the factory will not merge it by itself.";
    - both stops at once: "Every factory on this computer is stopped too (by <who>). Resume
      ends both.";
    - a set-aside stage not looked at lately: "Not checked since <time>." (the time as the
      server's sentences write one, "2026-12-21 10:00 UTC"), or "Not checked for a while.";
    - above the stopped items: "A stopped item still counts towards the number of items the
      factory takes on, until you send it back (with a note that says what to change) or
      remove it."
37. **Factory words that remain, as records and not as asks:** the line after a review card
    is settled ("accepted, route hands-off, now at build"), the two shares ("Groom verdicts
    accepted unchanged", "Routes accepted unchanged") and the stage names on the board. The
    note the button "Look at it again" sends still starts "Groom again: ", because it is the
    next groom's input.
38. **Stated limits.** Accept refuses a split with a part that says nothing outside a
    planted brief, and the card does not see that (item 4 of Part 2's "Settled while
    building" has the others). After a merge gave an item a flag,
    Telegram's message names the old deadline until the next tick closes the decision and
    replaces the message. An item that gained a flag through an edit of its text is in the
    same case, and there the tab names the old deadline too. No default is applied in
    between.
    The last fallback of a questions row that is full can be up to 240 bytes larger than the
    row 0.20.0 stored, since each dropped `detail` that names a flag adds the flag to its
    entry; the flag is never dropped to make it fit.
    The new texts stay on the row for the item's life, and room is kept only when they are
    written (`DETAIL_ROOM`, `ASK_ROOM`).
    An assumed entry whose kept `detail` names a flag word stays an assumption, while an entry
    whose `detail` was dropped and named one becomes a question only the operator settles; both
    are intended.
    A page of this release served by an editor process started before it shows no
    assumptions, an empty health area and no Accept: every editor is restarted when the
    release arrives.

## Settled while building

Part 1 (0.20.0). These override the text above them.

1. **A flag set earlier never denies an instruction edit.** When the item was flagged
   before the build and the build then edited an instruction file it was allowed to edit,
   the point says "The finished change matched no such flag itself. It does edit {files},
   which this project lets a build do." The table's sentence ("touches none of the files
   that flag watches") was untrue for such a change. The concern's facts name the files
   (`edited`).
2. **A ready-made title or text is within its limit for any row.** What goes into it is
   bounded, a count above 999,999 is written "many", and a last guard cuts to a whole word
   and "...". "Nothing is cut to fit" is the rule for a model's text, not for code's own.
3. **The reassuring text about a failed check** ("The factory's own checks passed ...") is
   used only when verification is known to have passed.
4. **What the reviewer missed** reads "What it missed: {what}. Read those parts yourself
   before you {verb}."
5. **A pull request that is the operator's always says why.** With nothing to look at and
   none of the three settings among its reasons, the closing sentence is "Nothing here
   needs checking. The factory leaves this one to you because of what is noted above."
   With nothing noted either (a damaged row) it is "Nothing here needs checking as far as
   the factory can tell. It still leaves this one to you, so read the change before you
   {verb}."
6. **The review's result schema gives the ask its shape and no limit:** nothing inside
   `ask` is required, no value is listed, and no length, count or other key is refused.
   The prompt names the values and the limits, and code enforces them on the result. Why:
   a limit in the schema can cost the whole review (item 8), and a long sentence must not.
7. **On GitHub the ask always says "merge"**, because the text is written while the row
   still says the branch is not pushed. An ask is not stored on a row with no room for it
   (4 KiB below the row's limit); its parts count as dropped and the review stands. A text
   made safe for GitHub may take twice its own limit, because it is cut after it is
   escaped.
8. **Measured on 2026-12-25** (Claude Code 2.1.327, two real runs on `haiku` in an empty
   folder, about half a cent). A result schema whose `ask` object does not forbid other
   keys is accepted, and an extra key in a point comes through. A `maxLength` is enforced
   by the CLI: its structured-output tool refused the answer, the model tried again, and
   the run ended as a success with no structured result.
9. **On GitHub the closing sentence stands last**, directly before the fold, where the tab
   and the command line have it too.
10. **The review prompt says how to write the ask more exactly.** A large change has three
    cases (over a limit; a binary file within the limits; a number that is not known), and
    only the first is called large. A point is shown as its two fields, with one worked
    example. When the points would pass ten, the reviewer's own are left out first; then the
    order is the concerns it was handed, `escalated`, `unfinished`, `not-plain`. A flag
    that came over in a merge is said as carried over. The voice asks for a headline and one
    or two sentences in all.
11. **A flag set before the build is a thing to look at, and code claims only what it did.**
    The point reads "The factory compared only the names of the changed files with that
    flag, and none matched. It cannot tell whether the change itself is hard to undo, so
    read it with that in mind before you {verb}." Beside an allowed instruction edit it
    reads "By the names of its files the finished change did not match that flag, and the
    factory cannot tell more. It does edit {files}, which this project lets a build do. Read
    it with that in mind before you {verb}." This overrides item 1. Why: the check on the finished change compares paths only, and a flag
    may watch no path at all, so the earlier sentence reassured about something nobody had
    checked. The reviewer has read the change, so its own point about such a flag may be
    good to know (the point in the example near the top of this document is a reviewer's).
    When something was withheld from the review, its point about any flag is a thing to look
    at, whatever level it gave (the fact `withheld` of `door`), because it has not read the
    whole change.
12. **A reviewer's `look` holds nothing back.** With `pass` the factory may merge the change
    by itself, and then nobody reads the ask first. The prompt says so, and asks for
    `escalate` when a person must decide before the change goes in. Why no more than that:
    whether a `look` should hold a merge is a change of the gates, and the ask changes no
    decision.
13. **Code always says two concerns itself: `withheld` and `tried-to-push`.** A review's
    point about either is left out and counted as dropped. This departs from "Settled while
    planning" item 3 for these two: a kept point covers its concern everywhere else. Why: a
    build chooses how large its diff is, so it can cause the first and then speak to the
    reviewer in the part that is shown. And every part of an ask needs a letter or a digit
    that can be seen, because a title of invisible characters was shown as a blank point.
14. **The build's unread last changes are a thing to look at when something was withheld.**
    The point then reads "The final review was not shown the whole change either. Read the
    whole change yourself before you {verb}." It is always code's: a review's point about
    them is left out and counted as dropped while `withheld` is in force. Why: "The final
    review read them." is untrue there, in the review's words as much as in code's. And a
    build is one commit on the branch, so nobody can find "its last changes".
15. **The notes a build left are always the first line under "After merging"**, and the
    review's lines follow, so there can be four. Why: any line of the review's replaced
    that one, and a note the operator has to add went unsaid.
16. **The closing line says nothing untrue of an item that was never sorted.** The `route`
    sentence is "Nothing here needs checking. This item was not cleared for the factory to
    merge by itself, so the merge is yours." When a flag is the reason and the row has no
    record of one (an item put at build by hand), the closing line is the last one of item
    5, whatever setting is among the reasons.
17. **The detail holds what its line counts, on every surface.** The tab's detail and
    `factory prs --full` list the choices, the decisions, the assumptions and what was left
    out, as plain text (`detailSections`), read by the same code as GitHub's sections. What
    was left out stands there only: the older "left out (" note is gone from `factory prs
    --full`, and the tab keeps it only for a server that sends no `detailSections`. And
    `factory prs` always names `--full`, with "Full detail" alone when nothing is counted.
    Why: the line counted things only GitHub's text showed, and a row with one note and no
    count never said where its text was.
18. **GitHub's text says how old it is.** Its last line ends "This text is from when the pull
    request was last pushed. The checks and comments on this page are newer."
19. **No code name in a headline, and no commit.** The point about a change that itself
    matched a flag is titled "It changes something marked as hard to undo.", and its text
    names the flag. When the record holds no name, the text names no flag: "The change
    touches {why}, which the project flags as hard to undo. Read that part before you
    {verb}." The titles for a branch that moved, a verification that did not pass
    and a missing review speak of the version of the change.

### Part 2 (0.21.0)

These override the text above them.

1. **A review card on an item already shipped or discarded offers no Accept.** Its note is
   the one named `closed`: "{id} is already marked {status} in the backlog, so there is
   nothing to accept. Remove it." It is checked before every other refusal. Why: for such
   an item the review refuses every action but remove, and the card promised an Accept.
2. **A reason that is not a verdict's own goes with two verdicts only.** Under
   `groom-report`, `groom-pending` and every `triage-` reason a card offers Accept only when
   the groom's verdict is `stands` or `revise`; with any other there is nothing to accept.
   Why: a row that arrived with a pull could hold the verdict `retire` under
   `triage-report`. Its card read "goes on to be built", and Accept discarded the item.
3. **The card refuses what Accept would refuse about a rewrite.** A new name or description
   on a groom record that kept no basis gets the note `no-basis`, and a suggested text is
   compared with its outer spaces removed, as Accept compares it. That a flag is passed on
   is said only when Accept is offered. Why: the card promised an Accept that was then
   refused, and spoke of new items that no click could make.
4. **What the review card cannot see** (stated limits). A suggested dependency that now
   makes a cycle or names an item since removed; a `done` commit that is no longer on the
   branch; a part of a split that is empty outside a planted brief. Accept refuses these
   clearly and writes nothing. And a suggested description that equals the item's text only
   once the factory's brief block is left out: on an item that changed since, the card then
   says the changes cannot be made although Accept would go through. Nor does the card see a
   brief that names a file since gone (refused with the changes, accepted without), an
   explicit "The factory merges it" on a flagged item (refused), or an item with no route on
   record ("no route to accept: choose one"). On a row edited by hand or arrived with a pull:
   where the reason and the verdict disagree, the card says there is nothing to accept although
   the command line's accept can go through; and a `done` or `retire` card whose `pending`
   record lost its status promises a close that does not happen. Why they stay: seeing
   them needs the whole backlog, git or another module, and the tab asks for the card on
   every refresh.
5. **A pause's alert says how to try again before how to leave an item out.** For an item:
   "It happened while working on {item} with the model {model}. To try again now, run
   factory resume. If only that item keeps causing it, run factory leave {item} first, or
   choose another model for it." For the daily job: "It happened while {job} with the model
   {model}. To try again now, run factory resume. If only that keeps causing it, first set
   stages.{name}.mode to "off" in factory/config.json or change its model." Why: leaving
   the item out does not help when the cause is the whole account (the plan's limit, the
   login, the service), and the first text never said that `factory resume` alone tries
   again.
6. **An alert does not claim what was not counted or recorded.** `main-behind` says "may be
   behind" when nothing was counted: another branch or a detached HEAD was checked out, a
   fetch failed after a merge, or git could not count. An item that stopped with nothing
   after the colon of its reason says "no reason was recorded".
7. **The alert for the plan's limit leaves out the pause's detail.** The detail is the names
   of the windows that were used up, such as `five_hour`, which mean nothing to a reader.
   `factory status --json` keeps it.
8. **The server says which buttons a review card offers.** `asks.card` returns `offerAccept`
   and `removeOnly`, always bools, by the rule in item 34 of "Settled while planning". The
   page reads them and consults no list of its own. Why: the page's list of items is not
   loaded again by the 30 second refresh, so an item shipped from the command line kept a
   live Accept beside "there is nothing to accept".
9. **"If you accept" and its sentence stand right after the card's opening**, above the
   changes, the evidence and the scores. Why: the sentence says "The changes below", and it
   was drawn under them. The list of changes is headed "What the factory suggests" when
   they cannot be applied.
10. **A repeat's target is the server's to judge.** `asks.card` takes a fourth argument,
    `target`: the id, name and status `factory.status` found in the backlog it loaded, False
    when there is no such item, None when nobody looked. A target that is gone or not open
    refuses the Accept, as the accept does, with the note `target-gone` or `target-closed`;
    an open one is named in the card's key `target`. The page draws that sentence and reads
    nothing of its own list of items for a card. Why: that list is not loaded again by the
    30 second refresh, so a target added or shipped from the command line gave a false
    sentence and a wrong button.
11. **Telegram says that a question was flagged as possibly hard to undo, never why.**
    `factory_notify.decision_text` says the sentence of `door-plain` where the key of
    `decisions.waits_text` is `door`; `door-stated` and `door-plain` are said as they are. The
    tab and the command line keep the cause. Why: the cause is the check's own text, a matched
    word and where it was found or a path of the project in full, and it has no place outside
    the computer; the operator reads it at the desk. The question itself is sent, and it can
    hold the same word.
12. **What flagged a question is said by the server.** Each open question of
    `asks.decision_card` has `flaggedBy`, a line or None, by the `door` stored on it
    (`asks.FLAGGED_BY`), and the page prints it under "Exact meaning" as it is:

    | Stored `door` | Line |
    |---|---|
    | "stated by the run" | No check flagged this. The factory itself judged that it may be hard to undo. |
    | "a recorded door" | A check flagged this item, and its name was not kept. |
    | any other | The check that flagged it is called {door}. |
    | none | (no line) |

    The stored values do not change. Why: the page printed them, and the first two hold words
    the voice rules out.
13. **An option's label loses the full stops at its end** where a sentence puts its own after
    it: in the sentences of `asks.WAITS`, in the page's `dxDeadlineText`, and in Telegram's
    deadline sentence and option lines. The label shown as an option's own text is unchanged.
    Why: "the factory goes with Keep it.." had two.
14. **A card says "Merges into ..." only where nothing on it refuses the Accept.** A flag that
    cannot be passed on, which only the plan refuses, leaves the line. Why: it stood under
    "There is nothing to accept".
