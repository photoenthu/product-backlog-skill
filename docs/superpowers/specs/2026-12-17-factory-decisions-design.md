# The backlog factory, sub-project 4: decisions

**Status:** approved by the maintainer on 2026-12-19, decisions 5, 9, 10 and 11 as recommended.
Written on 2026-12-17. The section "Settled while planning" records what the plan made precise.
**Plan:** `docs/superpowers/plans/2026-12-19-factory-decisions.md`.
**Umbrella spec:** `2026-12-14-agentic-factory-design.md` (row 4 of its sub-project table,
and its section "Questions and decisions").
**Builds on:** 0.15.0 (core loop, governor, front half).

## What this adds

Today an item that triage routes `needs-decisions` waits at `questions` until the operator
builds it by hand. After this sub-project the factory works out what actually needs the
operator, asks only that, and remembers the answer:

1. **Questions.** A model run lists the design questions a builder would meet, and answers
   each one it can from the repository or from an earlier answer of the operator's, naming
   the source.
2. **Screen.** A second run, in a fresh context, keeps a question for the operator only when
   it must. Everything else becomes a recorded assumption.
3. **Decisions.** What is kept waits on the item as decisions: a short context, two to four
   options, a recommendation, and what happens if nobody answers.
4. **Precedents.** Every answer the operator gives is kept and offered to later questions.
5. **A Decisions tab** in the editor, and the same actions in the CLI.
6. **Telegram** (optional): a message per decision with answer buttons, alerts, a daily
   digest and a stop command.

The questions stage has a mode, `off`, `report` or `on`, and ships `off`. Telegram ships
switched off and needs a bot the operator creates.

Until sub-project 5 exists, an item whose decisions are settled waits at `build` as
"Ready", as now. Its brief then carries the answers and the assumptions, so whoever builds
it, a person with the execution skill today or the build stage later, starts from them.

## What it does not add

- No build, verify, review, merge, worktree or PR (sub-project 5).
- No pass after a build that lists the choices the build made (sub-project 5, in the PR
  description).
- No free-text answers and no general commands over Telegram (out of scope in the umbrella).
- No answer to a one-way-door decision from Telegram, and none by a default or a precedent.
- No change to the route table. See decision 12.

## Facts this rests on

**Measured on 2026-12-17 (Claude Code 2.1.327), in the front-half hand trial:**

- Seventeen real Opus runs of the front half cost 3.84 dollars cost-equivalent; a groom was
  0.20 to 0.56 dollars and a triage about 0.15. Two more runs per `needs-decisions` item is
  the cost of this sub-project's stage.
- All four items that reached triage scored 1 on `unambiguous` ("small choices the
  repository's conventions settle") and listed no open question. They were routed
  `needs-decisions`. Those are the items this stage will mostly see: ones where the right
  outcome is assumptions written down, not questions asked.
- A read-only run cannot read outside its working directory.

**From the Telegram Bot API documentation, read on 2026-12-19, not yet measured here** (no
bot exists yet):

- A message holds 4,096 characters. A button's `callback_data` holds 1 to 64 bytes.
- Updates are kept for at most 24 hours and are read with `getUpdates`, which confirms
  them through its `offset`.
- Every button press must be acknowledged with `answerCallbackQuery`; until then the
  client shows a progress bar.
- In one chat, no more than one message a second. A flood refusal carries `retry_after`.

**Commonly reported, and not stated in that documentation:**

- A second `getUpdates` on the same token at the same time is refused (HTTP 409). The
  design does not lean on it: a lock on this computer guarantees one reader.
- A bot cannot write to a person who has not written to it first. Set-up asks the
  operator to write first in any case.
- A private chat's id equals the person's id. Set-up stores the two separately.
- An edit that changes nothing is refused with "message is not modified". A refused edit
  is recorded as done and never retried.

`factory telegram test` (below) measures each of these on the operator's own bot, and the
release notes will say which were confirmed.

## Decisions

These are my recommendations. The ones marked **(yours)** change what you see or do every
day, and I would like your yes or no on them in particular.

| # | Question | Decision | Why |
|---|---|---|---|
| 1 | One pass or two? | **Two runs, two stages: `questions`, then `screen`.** The second has no memory of the first. | The research is specific: the pass that wants to get on with the work under-asks or over-asks, and a separate pass that only decides ask-or-assume recovers almost all of the lost quality. The engine runs one stage per run, so the second pass is its own stage. |
| 2 | Who decides what reaches the operator? | **The screen run gives a verdict per question; code applies the limits.** The run can only keep or drop a question the first run wrote. It writes no decision text. | A fresh context that cannot rewrite the question cannot smuggle anything into it. Code enforces the cap of five, the one-way-door rule and every citation. |
| 3 | When is a question "answered"? | **Only with a source code can check:** a file, a commit, an item, or a precedent id. An answer without one is an assumption and is recorded as one. | Removing the "answered, with citation" test cost the most precision in the study the umbrella cites. |
| 4 | How is a precedent matched? | **The model cites it, code checks it exists and is in force, the screen run confirms it fits, and the mode decides whether that settles anything.** No keyword or similarity matcher. | Whether two questions are "the same in substance" is a judgment. Code's part is that a precedent is never invented, never one the operator retired, and never used on a one-way door. |
| 5 | What does `report` mean here? **(yours)** | **The runs happen and the decisions are raised, but only the operator settles anything.** A precedent that would settle a decision is shown as a suggestion. A passed deadline is shown as "would have used A". An item with nothing to ask waits for one click, "Continue". | The same meaning as in the front half: a conclusion waits for confirmation, and the confirmations are counted. The shares (below) are the evidence for moving to `on`. |
| 6 | What does `on` add? | **Three things happen without the operator:** an item with nothing to ask moves on; a matching precedent settles a reversible decision; the recommended option settles a reversible decision at its deadline. | The umbrella's decision 6. |
| 7 | What can never be settled without the operator? | **A one-way-door decision, in every mode.** Every decision on an item with a recorded door is one, and so is any decision whose own words match the door list, whatever the model said. It has no deadline action, takes no precedent, and has no Telegram button. | The front half's rule carried on: nothing a model wrote and no timer can take a door away. |
| 8 | Where do precedents live? | **`docs/backlog/factory/precedents.json`, committed.** | They are the project's design decisions. A coding session should be able to read them, and they should survive a new clone. |
| 9 | Who reads Telegram? **(yours)** | **One small launchd job for the computer, `factory telegram poll`.** It long-polls, holds a lock so there is never a second reader, starts no model, and answers a button within a second or two. If it is not installed, each tick reads once instead (slow, but nothing is lost). | The umbrella put the reader in the editor server. Two editors are already running here on one computer, and they would fight over one bot (the 409 above); a project with no editor open would get no answers. A reader in the tick alone makes a button take up to ten minutes to respond. |
| 10 | What does `/stop` stop? **(yours)** | **Every factory on this computer.** Resuming is done on the Mac, never from Telegram. | When you reach for stop from a phone you do not want to name a project first. One bot serves all the factories. |
| 11 | What goes into a Telegram message? **(yours)** | **The project, the item's id and name, the question, the options with one line each, the recommendation and the deadline.** No file contents, no paths beyond a file name, no code. A setting, `detail: "minimal"`, sends only "a decision is waiting on BL-012" for a project where even that is too much. | The message leaves the computer. The texts are written by a model that read the repository, so they are length-limited, the prompt forbids code and file contents in them, and the full context stays in the tab. |
| 12 | Does the route table change? | **No.** `unambiguous: 1` still routes `needs-decisions`. | With this stage in place that route costs two runs and produces recorded assumptions, which is what a score of 1 calls for. The shares will show whether those items ever produce a real decision; if they do not, the table can send them straight to `build` later. |
| 13 | Can an answer be changed? | **Yes, by the operator, while the item has not started building.** The brief is rewritten. | A default applied at a deadline needs an undo. Until sub-project 5 nothing builds unattended, so "not started" is always true for now. |
| 14 | Does every answer become a precedent? | **Yes, unless the operator unticks "use this for similar questions".** A default applied at a deadline is not a precedent. | The umbrella says every answer. Some answers are one-offs, and a one-off applied to a later item is worse than asking again. |
| 15 | Which model? | **`opus` for both stages**, as for every front-half stage. Each is a setting. | The research: the ask-or-assume pass belongs on the most capable model. |

## Modes

`stages.questions.mode` covers both runs.

| Mode | What happens |
|---|---|
| `off` | No run. An item routed `needs-decisions` waits at `questions`, listed as "Ready", as in 0.15.0. |
| `report` | Both runs happen. The item then waits at `decide`. Only the operator settles a decision; suggestions and passed deadlines are shown, not applied. The operator's last click ("Continue") moves the item to `build`. |
| `on` | Both runs happen. Precedents and deadlines settle reversible decisions. The item moves to `build` by itself once every decision is settled, or at once when there is nothing to ask. |

## The lifecycle after this sub-project

```
groom → triage → questions → screen → decide → build (waits, "Ready")
                                  └── nothing to ask, mode on ──┘
```

`screen` is a new stage name. `decide` is, as before, a stage the launcher never runs. An
item at `decide` may be waiting for a review (the front half's card), for decisions, or
both; it leaves when neither is open.

## Questions (the first run)

Read-only and structured, like every front-half run: `Read`, `Grep`, `Glob`, no skills,
the result through `--json-schema`, the prompt in `factory_prompts/questions.md`.

**Input** (`input.json`): the item as groomed, with its brief; the triage record (scores,
reasons, the questions triage listed, what it could not check, the door); the precedents
in force (newest first, at most 200); the paths of the outcome goals and the profile.

**The job.** List every design question a careful builder would have to settle before or
while building this item: start from triage's questions, then look for more (behaviour at
the edges, naming, where it goes, what it must not break, what "done" means). For each:

- If the repository, the item, a commit or a precedent answers it, say so and name the
  source. That is an **answered** question.
- If nothing answers it but one answer is plainly what the project's conventions imply,
  give it. That is an **assumption**.
- Otherwise it is **open**: give two to four options, each with one line on what it leads
  to, recommend one, and say why the choice matters.

**Result:** up to twelve entries, each `{id, question, kind, answer, source, options,
recommended, why}`. Text limits: question 160 characters, an option's label 60 and its
consequence 160, context 400.

**Validation (code).** Every source must exist: a file inside the repository, a commit on
the current branch, an item id in the backlog, a precedent id in force. An `answered`
entry without a source is refused. An `open` entry needs two to four options and a
recommendation that is one of them. A result that fails is a failed attempt, as in every
stage.

## Screen (the second run)

Read-only and structured; prompt `factory_prompts/screen.md`. It sees the item and the
first run's entries, and nothing of how they were arrived at.

**The job.** For each open question and each assumption, one verdict:

| Verdict | Meaning |
|---|---|
| `ask` | It must go to the operator. All of these hold: it bears on this item; nothing citable answers it (the run looks); its answers would lead to different builds; and a wrong guess is expensive to undo, or it turns on the operator's preference with no precedent, or it changes the item's scope. |
| `assume` | Build on the recommended answer and record it. |
| `answered` | The run found a source that settles it; it names the source. |
| `drop` | It does not bear on this item. |

For an `answered` entry that cites a precedent, the run also says whether the precedent
really is the same question (`fits`: yes or no).

**What code does with the verdicts.**

- More than five `ask` verdicts: the item is too vague. It goes back to `groom` with the
  reason as the concern, once; a second time it goes to the operator's review.
- An assumption may be promoted to a question (`ask`); a question may be demoted. Code
  builds each decision from the first run's text, never from the screen's.
- Each decision gets `reversible: false` if the item has a recorded door or the decision's
  own words match the door list. The model may also say a decision is irreversible; code
  never loosens what the model said.
- A precedent citation with `fits: no` becomes an open decision, with the precedent shown.
- Zero decisions: in `on` the item goes to `build`; in `report` it waits at `decide` for
  "Continue".
- Otherwise the item goes to `decide` with its decisions and its assumptions.

## A decision

On the row, in `factory.decisions` (at most five):

| Field | Meaning |
|---|---|
| `id` | `Q1` to `Q5`, per item |
| `question`, `context` | From the first run; the context stands alone and names the item |
| `options` | Two to four of `{key, label, leadsTo}`; the recommended one is first |
| `recommended` | An option's key |
| `reversible` | Set by code, as above |
| `door` | The door that made it irreversible, if one did |
| `raisedAt`, `deadline` | The deadline is `raisedAt` plus `decisions.deadlineHours` (48). An irreversible decision has none |
| `suggested` | `{precedent, option}` when a precedent would settle it and has not (mode `report`, or a doubtful fit) |
| `answer` | `{option or text, by, via, at, precedent, note}` once settled. `by` is `operator`, `default` or `precedent`; `via` is `tab`, `cli` or `telegram` |

`factory.assumptions` holds the recorded assumptions: up to twelve of `{question, answer,
source}`; `source` is null for an uncited one.

**Settling.**

- **The operator** picks an option or writes an answer (up to 1,000 characters) in the tab
  or the CLI, or picks an option in Telegram. A written answer is stored as data and
  reaches a builder only inside the brief, as data.
- **A precedent** settles a reversible decision in mode `on` when the first run cited it,
  it is in force, and the screen run said it fits. The decision is then never shown as
  open; it is listed as settled, with the precedent named, and can be changed.
- **The deadline** settles a reversible decision in mode `on` with the recommended option.
  The tick does this in code, before it looks for a run. A stopped or switched-off factory
  applies nothing; when it resumes, overdue defaults apply on the next tick, and
  `factory resume` and the tab say how many before they do.
- An irreversible decision waits for the operator, however long.

**Leaving `decide`.** When every decision has an answer (and, in `report`, the operator has
pressed Continue), code writes two sections into the item's factory brief, "Decisions"
(question, answer, who settled it) and "Assumptions", and the item goes to `build`. A
changed answer rewrites the section.

**Send back and Remove** work on an item waiting for decisions as they do on a review card.

## Precedents

`docs/backlog/factory/precedents.json`: `{version, counter, precedents: [...]}`. Each:
`{id: "D-001", at, item, question, answer, note, retiredAt}`. Ids are never reused.

- Written when the operator answers, unless they untick "use this for similar questions".
  The answer stored is the option's label and consequence, or the written text.
- The operator can add a note (why), and can retire a precedent in the tab or the CLI. A
  retired precedent is kept in the file and is no longer given to runs.
- The file is committed and is in `owned_paths()`. It is written through one function,
  inside the write lock, as the learnings file is.

## The Decisions tab

A third tab in the editor (`#decisions`).

- **Waiting on you:** items with open decisions, oldest first. Each decision shows the
  question, the context, the options with the recommendation marked, whether it is a
  one-way door, the deadline and what happens at it, and a precedent suggestion if there
  is one. One click answers; "write an answer" opens a text box; a tick box says whether
  the answer becomes a precedent. Under the decisions, the item's assumptions; "that is
  wrong" on an assumption turns it into a decision the operator answers there (it does
  not count toward the five, which limits what the factory may ask).
- **Settled:** recent decisions with who settled each (you, a default, a precedent) and a
  "change" control while the item has not started building.
- **Precedents:** the list, with retire.
- **Two shares**, from the event log: your answers that matched the recommendation, and
  precedent suggestions you confirmed. They are the evidence for `on`.

Every action names the item's `stageSince`, as review actions do, and gets 409 when it
changed. The Factory tab's "Needs you" count includes open decisions and links here; its
"Ready" rows show an item's decisions and assumptions; a parked item's id opens the item.

## CLI

All take the backlog path first. The CLI's interface version becomes 1.4.

```
factory decisions <path> [--json]
factory decide <path> <id> <Qn> (--option KEY | --text TEXT) [--note TEXT] [--no-precedent]
factory decide <path> <id> --continue
factory precedents <path> [--retire D-NNN]
factory telegram <path> setup | test | status | install | uninstall | poll
```

## Telegram

**Set-up (the operator, once per computer).** Create a bot with BotFather (two minutes),
then run `factory telegram <path> setup`. It reads the bot's token from the terminal
without showing it, asks you to send the bot any message, shows the sender it saw and asks
you to confirm it is you, and stores the token and your sender id in
`~/.claude/product-backlog-factory/telegram.json`, readable only by you. The token is
never written anywhere else, never put in an event, and never printed. `factory telegram
<path> install` installs the reader job; `test` sends a message with a button and checks
the round trip and each fact listed above; `doctor` reports all of it.

**Per project:** `notify.telegram` is `off` or `on` (ships `off`), with `detail`, quiet
hours with a timezone, and the digest's time.

**What is sent.**

| Message | When | Buttons |
|---|---|---|
| A decision | When it is raised | One per option, the recommended one marked. None for a one-way door ("answer in the Decisions tab") |
| An alert | An item parked; a hold only the operator can end; the launcher could not commit | None |
| The daily digest | Once a day per project, at the set time | None. It leads with what needs you, then what was done, then what was assumed or defaulted in place of asking |

Nothing is sent in quiet hours; what was held back is in the next digest, except a
one-way-door decision and an operator hold, which are sent when quiet hours end.

**Sending is the tick's job, and it is level-triggered.** After its other work and outside
every lock, the tick compares what should have been said (open decisions, parked items,
holds) with what `state.json` records as said, and sends the difference. A message that
fails is tried again on the next tick. A decision that was settled elsewhere has its
message edited to show the answer and lose its buttons. So a sleeping Mac, a failed
network or the 24-hour limit loses nothing: the backlog is the record, never Telegram.
A send failure never changes a run's outcome; it is an event when the reason changes.

**Reading is the reader's job.** One function reads updates; the reader job calls it in a
loop, and a tick calls it once (and during a run, at most once a minute) only when the
reader's lock is free.

- It accepts an update only from the stored sender id. Anything else is dropped without a
  reply.
- A button's data is `d:<project key>:<item>:<Qn>:<option>:<digest>`, under 64 bytes. The
  digest ties the button to the decision as it was sent; a press on an old message for a
  question that has since changed is answered "this question was replaced".
- A valid press is written through the same function as the tab's answer, inside the
  project's write lock, committed by explicit path as the CLI's review actions are, and
  recorded with `via: "telegram"`. Then the press is acknowledged and the message edited.
- `/stop` writes a stop file in the machine folder. Every factory's stop check reads it,
  and it fails closed as the project's own stop file does. `factory resume` in any project
  clears it and says that it applied to every factory.
- Nothing received is ever given to a model as an instruction.

**No test touches Telegram.** The client takes its address from the machine config; tests
point it at a local fake, and while `BACKLOG_FACTORY_NO_REAL_RUNS` is set the client
refuses the real address.

## State

**On the row** (schema version 4 when any is present, or an item is at `screen`):
`questions` (`{at, run, entries, screenedAt, screenRun, asked, assumed, answered,
dropped}`), `decisions`, `assumptions`, `confirmedAt`. All are record keys in the sense of
`core.FACTORY_RECORD_KEYS`: they survive a stage change.

**Committed files:** `precedents.json` (new, in `owned_paths()`); `config.json` gains
`stages.questions`, `stages.screen`, `decisions` and `notify`.

**Not committed:** `state.json` gains `notified` (what was sent, with message ids). The
machine folder gains `telegram.json` (the secret), `telegram-state.json` (the read offset
and the project keys), `telegram.lock` and `stop`.

**Events:** `questions-listed`, `questions-screened`, `decision-raised`,
`decision-settled` (with `by`, `via`, whether it matched the recommendation, the
precedent), `decision-due` (mode `report`: a deadline passed and nothing was applied),
`precedent-added`, `precedent-retired`, `notify-sent`, `notify-failed`, `telegram-stop`.

## What changes in the engine

- Two handlers in the registry, `questions` and `screen`, built with `stage_spec` like
  groom and triage, so the read-only rule and the prompt-beside-validator rule apply
  unchanged.
- A code step in the tick, before a run is chosen and inside the write lock: settle what
  is due (mode `on`), and move on any item at `decide` with nothing open.
- The stop check also reads the machine's stop file.
- The tick's last step sends notifications, outside every lock.
- `factory_doors`' helpers that other modules use become public names.
- The front half's two shares stop counting "Groom again" on an out-of-date card, and a
  split or merge the operator carried out by hand, as disagreements (a finding of the
  0.15.0 review).

## Testing

- No test starts a real run or reaches Telegram.
- A contract test per stage: schema, validator and prompt agree on every field; the screen
  prompt holds the four `ask` conditions word for word.
- Pure functions with a test per rule: building decisions from verdicts, the cap of five,
  the door rule, settling by precedent and by deadline in each mode, leaving `decide`, the
  brief's two sections, the button data and its digest.
- The reader against a local fake of the Bot API: a press from the operator, a press from
  a stranger, a press on a replaced question, `/stop`, a second reader refused by the lock,
  the network down.
- Level-triggered sending: a failed send is retried; a decision settled in the tab edits
  its message; nothing is sent in quiet hours.
- The Decisions tab in headless Chrome.
- The isolation test covers an answer given through each of the three surfaces.
- **A hand trial before release**, in a throwaway clone with real Opus runs: the items of
  the front-half trial that were routed `needs-decisions`, plus seeded ones (one with a
  real open design choice, one whose question an existing precedent answers, one with a
  door, one too vague). Expected cost-equivalent: under 10 dollars.
- **Telegram on the real service** is tried only after you have created the bot:
  `factory telegram <path> test`. Until then the release says "not yet tried against
  Telegram" and the feature stays off.

## The pilot

After the release: nibmate gets `stages.questions.mode: report`. Telegram is switched on
for nibmate once the bot exists. This repo's stages stay off, and the Day Trading Bot
stays without a factory.

## What I need from you

1. A yes or no on decisions 5, 9, 10 and 11 (the ones marked **(yours)**).
2. When convenient, a Telegram bot from BotFather. Nothing in the build waits for it; the
   live trial of Telegram does.

## Settled while planning

The plan made these points precise. Where one differs from the text above, this section
holds.

1. **Up to twelve decisions on a row, not five.** Every entry of the first run becomes a
   decision, an assumption or nothing, so a row holds at most twelve decisions, `Q1` to
   `Q12`. The cap of five is on what the screen run says `ask`. A decision a precedent
   suggests, and an assumption the operator disputes, come on top of it.
2. **Every open question and every assumption carries options.** The first run gives two
   to four options and a recommendation for both kinds, so an assumption the screen run
   promotes to a question can be built from the first run's text alone. An entry answered
   by a precedent carries options too; the recommended one is what the precedent implies.
3. **The screen run writes no answer.** For `answered` it names one of the entry's options
   and a source. Its `reason` goes into an event and nowhere else.
4. **Nothing to screen, no second run.** When no entry is open, assumed or answered by a
   precedent, the item is placed straight after the first run.
5. **After the screen run the row keeps counts, not the entries.** The decisions and the
   assumptions carry the text. One limit of 64 KiB covers the whole `factory` object.
6. **Too vague.** The first time, the item goes back to `groom` and `factory.tooVague`
   becomes 1. The second time it waits at `decide` with the review reason
   `too-many-questions` and the questions listed. Accept is refused on that card; the
   exits are Send back with a note, or Remove.
7. **A groomed-again item is asked afresh.** A new groom clears `questions`, `decisions`,
   `assumptions` and `confirmedAt`. Earlier answers come back as precedents.
8. **Leaving `decide`.** An item leaves when it has no review card and no open decision,
   and either the mode is `on` or it has a `confirmedAt`. The operator's answer that
   leaves nothing open sets `confirmedAt`; "Continue" sets it for an item with nothing to
   ask.
9. **Changing an answer** retires the precedent the old answer wrote. It is allowed while
   the item is at `decide` or `build`.
10. **The brief's two sections live inside the factory block**, before its closing line.
    So the hashes that decide "the item changed" do not move when an answer is written.
11. **Texts that may leave the computer** (questions, options, contexts) are single lines
    with no code fence; code refuses anything else.
12. **The project key** in a button is the eight-character suffix of the launchd label.
13. **Sending holds the project's tick lock**, because that lock guards `state.json`,
    where "what was said" is kept. It never holds the write lock or the machine's run slot.
14. **Quiet hours.** Nothing is sent or edited in them. When they end, each decision still
    open and each operator hold still in force is sent. A parked item or a failed commit
    first seen in quiet hours appears only in the next digest. (The text above sent only
    one-way-door decisions after quiet hours; a reversible decision needs its buttons too.)
15. **`detail: "minimal"`** sends no buttons, since their labels are the options.
16. **The reader's launchd job** has its own label (`com.product-backlog.factory.telegram`)
    and its own launcher file (`telegram-v1.py`). The tick's launcher text does not change,
    so no installed job goes out of date.
17. **The machine's stop file is read by the same function as the project's**, so every
    place that checks one checks both. `factory resume` clears both.
18. **Config:** `stages.screen` has no mode of its own; `notify` is
    `{telegram, detail, quiet, digest: {at, tz}}`, `quiet` in the shape of `blackout`.
19. **`status`** gains `decisions` (mode, open, overdue, the two shares) and `precedents`.
20. **A choice a run called irreversible is never assumed.** When the first run or the
    screen run flags an entry `irreversible` and the verdict is `assume` (or `answered`
    from a file, a commit or an item), the entry becomes an open one-way-door decision. It
    does not count toward the five. (Found by the review of the screen run.)
21. **A single line means no control character.** Every text a model or the operator
    writes that is stored on the row or in the precedents file may hold no control
    character and no Unicode line or paragraph separator, so nothing can forge a line in
    a Telegram message or send an escape sequence to a terminal.
22. **The door check also runs on the item as it is now** when triage recorded no door, so
    a door added to the config after triage still makes the item's decisions one-way.

## Settled while building

The reviews of each task changed or added these. Where one differs from a section above,
this list is right.

23. **A precedent id is reserved before it is used.** `precedents.reserve` raises the
    counter in the file before the backlog is saved. A write that fails afterwards burns
    the id; it is never handed out again. A changed answer retires a precedent only when
    its item and its question are this decision's.
24. **An answer names what it expects.** From the tab, an answer to a decision that
    already has one is refused (409, `AlreadyAnswered`) unless it comes from the Change
    box (`change: true`); a dispute carries the assumption's question and is refused when
    the assumption at that place is another one. A Telegram press always expects an open
    decision. The command line replaces by default.
25. **One row the store refuses does not fail the tick.** The deadline step skips that
    item, settles the others, and writes one `decision-skipped` event.
26. **The operator's `/stop` is applied before anything else in a batch**, and its offset
    is stored before its reply is sent. A press that cannot be saved is acknowledged
    ("could not save") and passed over. Nothing read from Telegram can hold a stop up,
    and a reply that fails cannot apply a stop again after a resume. On a heartbeat, the
    read ends as soon as a stop was applied, so the run is ended first.
27. **An offset that has not moved for 48 hours is not sent.** Telegram keeps updates for
    at most 24 hours and picks a random next id after a week without updates, so an old
    offset proves nothing and could hide every new update. `offsetAt` is stored beside the
    offset; one more than five minutes in the future counts as old.
28. **Every text that reaches the phone passes one function** (`factory_notify.plain`):
    one line, no control or format character (the two joiners that scripts and emoji need
    are kept), cut to its limit in UTF-16 units. A real absolute path (it starts at `/`,
    `~/` or a drive letter and has a further segment) is written `…/<last segment>`; a
    bare home folder is written `…`. Versions, dates, addresses and relative paths are
    left as they are. No message sets `parse_mode`. The reader's acknowledgements and the
    line it adds to an answered message go through the same function.
29. **A send Telegram refuses is passed over, not waited on.** It is tried last on later
    ticks (`notified.refused`); two refusals end a step. Every other failure ends the
    step at once. A message already closed is edited again when its answer changes
    (`answerAt`).
30. **One alert per failure.** A commit the launcher could not make alerts once for as
    long as the reason stays the same (`commitFailed.since`).
31. **The digest is not lost behind quiet hours.** After a quiet window, the previous
    local day's digest is due if that day had none. A late digest also stands for today
    when today's time is less than 12 hours ahead. Only a key first seen inside a quiet
    window is held back.
32. **A replaced bot starts afresh.** The secret holds the bot's id; each project's
    records hold the bot they belong to (`notified.bot`). When they differ, the records of
    sent decisions and alerts are forgotten (event `notify-reset`) and everything still
    open is sent again. No message of one bot is ever edited through another.
33. **Set-up reads what is already waiting before it asks for a message**, so the
    computer's clock plays no part in deciding which message is the operator's. Only a
    private chat is accepted. The token has the shape `digits:30 or more characters` and
    is checked before any call.
34. **The reader job ends itself every 12 hours** and launchd starts it again, so its log
    is trimmed and a new plugin version is picked up. Its launcher trims the log too. The
    reader records the kind of its last read error (`readerError`); doctor fails on a
    revoked token and on a job that keeps ending.
35. **The machine's files refuse a test's stray write.** While
    `BACKLOG_FACTORY_NO_REAL_RUNS` is set and no machine folder is named, the secret, the
    reader's lock and the reader's state cannot be written, and the readers return
    nothing without touching the disk.
36. **The tab's own rules.** A decision whose `reversible` is missing counts as a one-way
    door. An open decision on an item that is not at decide or build is shown read-only.
    A closed box forgets what was typed in it.

## Carried forward

| Finding | Settled here, or moved |
|---|---|
| The file names for `local.json` and the precedents file | Settled: `telegram.json` and `telegram-state.json` in the machine folder; `precedents.json` beside the backlog |
| Parked items in "Needs you" are plain text, not links | Settled: the id opens the item (0.15.0 already gave them Send back and Remove) |
| Telegram notices for refusals and holds (governor spec) | Settled: the alert row above |
| The shares count following the card as a disagreement | Settled: "What changes in the engine" |
| The Ready list does not show an item's open questions | Settled: the Ready rows |
| Triage scores the item as revised; "accept without the groom changes" keeps that route | Moved to 5: the route means something only when a build follows |
| Records on `done` rows are never pruned | Moved to 6 (retention) |
| A recorded door never goes away after the config drops it | Moved to 5, with the operator's exit |
| The "launcher could not commit" fact is cleared only by a later launcher commit | Moved to 5, with the rest of the launcher's git handling |
| Damping for prioritise `on`; a job that fails for a standing reason runs twice a day | Moved to 6 |
