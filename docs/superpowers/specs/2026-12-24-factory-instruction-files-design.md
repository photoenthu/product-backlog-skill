# The backlog factory: instruction files a build may edit

**Status:** approved by the maintainer on 2026-12-24, all eight sections of the design as
presented.
**Direction chosen by the maintainer on 2026-12-24:** "Build edits the files itself", and
of the two ways to gate such an edit, the one in which it adds no gate of its own
(decision 5).
**Builds on:** 0.18.1 (the build method: `2026-12-23-factory-build-method-design.md`).
Where this text differs from that spec's section "Notes for the instruction files" and
from the execution spec's protected paths, this text replaces them for a project that
switches the new mode on. A project that does not is unchanged.
**Part of:** sub-project 6, as its first of four parts. The other three (a pull request
that can be approved at a glance, a wireframe review before a build that changes a
screen, upkeep and oversight) each get their own spec.

## Why

The maintainer's requirement is that a factory build is as good as, or better than, the
same item built by hand with the `pr-from-backlog` skill. The build method's Proof ran on
2026-12-24 on two items of the pilot project (0.18.0, the full method), each built once by
the factory and once by a headless manual run, each pair read by two reviewers who were
not told which was which.

| | Item 1 | Item 2 |
|---|---|---|
| Reviewers' choice | manual, manual | manual, manual |
| The gap, in their words | clear, small | small, small |
| Scores, manual against factory | 28 to 26, 26 to 24 | 31 to 29, 29 to 27 |
| A blocking defect only in the factory's build | one reviewer: the project's `CLAUDE.md` was not updated | none |

The bar was missed, by a gap the maintainer accepted as small and did not ask to measure
again. The largest single cause was the same in both reports: the manual run updated the
project's instruction file and the factory's build could not. A build today leaves a note
(`docNotes`), the pull request shows it under "For you to add", and the operator types it
in. The maintainer asked that the instruction files be updated without their hands.

## What this adds

1. **A switch.** `stages.build.instructions` is `notes` (the default: everything as it is
   today) or `edit`.
2. **In `edit`, a build may change the instruction files that exist.** Files named exactly
   `CLAUDE.md` or `AGENTS.md`, at any depth. Nothing else on the protected list opens.
3. **Code bounds the edit.** Any other change to a protected path is refused as it is
   today.
4. **The factory's review is instructed only by approved text.** Its checkout holds every
   instruction file as it was at the base, the edit reaches it as data in the diff, and it
   must say of each added line whether it is a plain fact about the project.
5. **The edit adds no gate.** A pull request the factory may merge alone may still be
   merged alone when it also carries an allowed instruction edit.
6. **The operator sees it** in the pull request's text, `factory prs`, the tab and the
   daily digest.
7. **The prompts say when and how to edit.**

## What it does not add

- No new instruction file. A build never creates a `CLAUDE.md` or an `AGENTS.md`.
- Nothing for `CLAUDE.local.md`, `.claude/**` (rules, skills, settings, hooks), `.mcp.json`,
  CI files or a file an instruction file imports. They stay protected in both modes.
- No change to the build's settings block, its sandbox or its tools.
- No new run and no new stage. The "docs stage" of the umbrella spec is not built: the
  build itself does the edit.
- No sampling or audit of instruction lines that reached `main` unattended. That is part
  of upkeep and oversight.
- No change to the pull request's text beyond one section. Its length is the next part's
  subject.

## Facts this rests on

All read in the code at 0.18.0 on 2026-12-24.

- `factory_build.PROTECTED` names `CLAUDE.md`, `**/CLAUDE.md`, `CLAUDE.local.md`,
  `**/CLAUDE.local.md`, `AGENTS.md`, `**/AGENTS.md` and `.claude/**` among others.
  `_branch_problems` refuses a finished branch that changes one ("the change touches
  protected paths"), and `imports_problem` refuses a change to a file an instruction file
  imports with `@`.
- `kept_doc_notes` already holds the rule for a file a note may name: a path that ends in
  exactly `CLAUDE.md` or `AGENTS.md` (`DOC_NOTE_FILES`, no fold: another case is another
  name to git) at which the base holds a regular file (`DOC_NOTE_MODES`).
- The build's settings do not deny the file tools `CLAUDE.md` in the copy: they allow
  `Edit(<copy>/**)` and deny only `.claude/**` and four paths under `.git`. The protection
  is the check on the finished branch.
- The review runs in a fresh checkout of the build's head (`ws.new_pass`), with
  `--setting-sources project`, so it loads that checkout's `CLAUDE.md` as its own
  instructions. Today that is safe because no build can have changed the file.
- `change_view` lists the changed files in git's order and cuts the diff at
  `core.REVIEW_DIFF_MAX`. A file not shown whole makes the pull request a person's
  (`reviewed.withheld`, `person_merges`).
- The class gate fails for a path in no class (`change_classes`, `merge.UNCLASSED`) and
  for an empty list of classes. The door gate reads `build.door`, which `_door` takes from
  the changed paths, and `triage.door`.
- The built-in door `agent-settings` (`factory_doors.DEFAULT_DOORS`) holds the words
  `claude.md` and `agents.md` and the paths `CLAUDE.md` and `AGENTS.md`, which match in
  every folder (a door pattern with no slash does; corrected while planning, when a test
  showed it). A config door of the same name replaces the built-in one.
- A continued build (`continue_head`) and a replay (`_replay`) start from the last build's
  commit, and both go through `_branch_problems` again.

## Decisions

Each was put to the maintainer on 2026-12-24 and approved as recommended.

1. **The build edits the files itself.** Not a later stage, and not a second run. The
   build knows what it changed, and one run costs less than two.
2. **Only what exists, only two names.** `CLAUDE.md` and `AGENTS.md`, at any depth,
   present at the base as regular files. The rule a note's file already meets.
3. **Code bounds the edit and a model judges its content.** Code can count lines, read
   imports and find invisible characters. Whether a line is a fact is the review's
   question, and its answer is a required field.
4. **The reviewer never loads an unapproved instruction line.** The review's checkout
   holds the base's instruction files, in every mode.
5. **An allowed edit adds no gate of its own.** It carries no merge class and trips no
   built-in door. The maintainer chose this over an edit that always makes the pull
   request theirs: the point is that their hands are not needed.
6. **The default is today's behaviour.** A project switches `edit` on, as it switches a
   stage on.

## The switch

```
stages.build.instructions          "notes" | "edit"     default "notes"
stages.build.maxInstructionLines   a whole number, 1 to 200, default 40
```

- `notes`: nothing in this spec applies but "The review's checkout", which holds in every
  mode.
- `edit`: the rest of this spec.
- The config refuses any other value. `load_config` fills both keys from the defaults for
  a config written before this release (the stages are filled one level deep already).
- `factory doctor` gains one note while the mode is `edit`: builds may edit `CLAUDE.md`
  and `AGENTS.md`, and the built-in `agent-settings` door does not name them. When the
  config holds its own `agent-settings` door, the note says that door is used as written.
- `factory status` and the tab show the mode beside the build's mode.

## What a build may edit

A changed path is an **allowed instruction edit** when all of these hold, each read from
git in the main repository after the branch is collected, never from the copy:

- the mode is `edit`;
- git's status for it is a modification: not added, not deleted, not either name of a
  rename or a copy;
- the path ends in exactly `CLAUDE.md` or `AGENTS.md`, as a note's file does
  (`DOC_NOTE_FILES`, no fold);
- the base and the head both hold a regular file there, with the same mode
  (`DOC_NOTE_MODES`).

One function decides it (`factory_build.instruction_edits(root, base, head, changed,
cfg)`), and every other part asks that function. Anything git cannot answer counts as not
allowed.

A path that is not an allowed instruction edit is judged exactly as today. So a new
`CLAUDE.md`, a deleted one, a renamed one, a link, `claude.md` in another case, a
`CLAUDE.local.md` and anything under `.claude/` are still "the change touches protected
paths".

## What code checks on the edit

In `_branch_problems`, after the allowed edits are known. Each failure is a problem of the
finished branch, so the attempt fails as it does for a protected path, with a sentence
that names the file and the bound.

1. **Size.** The added and deleted lines of all allowed edits together, by git's numstat,
   are at most `maxInstructionLines`. A file git counts as binary is refused.
2. **Characters.** The added lines together are at most `core.INSTRUCTION_CHARS_MAX`
   (4,000) characters. Why: a line count alone does not bound a file that keeps a
   paragraph on one line.
3. **Files.** At most `core.INSTRUCTION_FILES_MAX` (10) instruction files are edited.
4. **Imports.** The `@` imports of each edited file at the head, read by the parser
   `imports_problem` already uses, are a subset of its imports at the base. Why: an import
   is how a file nobody reviewed becomes an instruction.
5. **Plain lines.** No added line holds a control character other than a tab, a formatting
   character (a zero-width or direction-changing mark), a private-use character, a line or
   paragraph separator, or a lone surrogate: the rule `stages.plain_line_problem` applies
   to a result's texts. Why: a line the operator cannot see in the pull request must not
   reach an agent.

The two existing checks change for an allowed edit and for nothing else:

- The protected-path check leaves an allowed edit out of its hits.
- `imports_problem` leaves an allowed edit out of the changed paths it refuses for being
  an imported path. Why: a project whose `CLAUDE.md` is the one line `@AGENTS.md` would
  otherwise never get an edit. The file's own imports are held by check 4, and no other
  imported file may change, so what the instructions import cannot grow.

The same holds in the review's prepare, which asks `imports_problem` again with the same
function.

## The build record

`build.instructions`: one entry per allowed edit, `{"file", "added", "deleted"}`, the
path as git stores it and git's two counts, sorted by path. Written from the finished
diff, as `classes` and `door` are. The key is written only when the list is not empty, so
a project in `notes` never carries it.

`_door` and `change_classes` are asked about the changed paths without the allowed edits:

- **Class.** An allowed edit adds no class, so it never adds the unclassed marker. A
  change of nothing but allowed edits has no class at all, and the class gate fails for
  it as it does for any empty list: such a pull request is the operator's.
- **Door.** See "Doors" below.
- **Size.** `lines` and `files` count the edit as they count every file. The merge limits
  apply to the whole change.
- `testsChanged`, `triedToPush` and the rest are unchanged.

## Doors

With the mode `edit`, `factory_doors.active(cfg)` gives the built-in `agent-settings` door
without the words `claude.md` and `agents.md` and without the paths `CLAUDE.md` and
`AGENTS.md`. Every other word and path of that door stays: hooks, launchd, settings, MCP,
permissions, `.claude/**`, `.mcp.json`.

- A config door named `agent-settings` replaces the built-in one as before, and is used
  exactly as written, whatever the mode. A project that names `CLAUDE.md` in a door of its
  own means it.
- Any other config door that names an instruction file is in force as written, and an
  allowed edit that matches its path gets that door in `build.door`.
- A door already recorded on an item's triage record stays in force, as every recorded
  door does. An item triaged before the switch keeps its `agent-settings` door until it is
  groomed again or the operator runs `factory clear-door`, which today's check then
  allows.
- A decision made one-way by a door word in its own texts before the switch stays one-way.

Why the words go too: a groomed item that says "and note it in `CLAUDE.md`" would get a
one-way door at triage, and the edit this spec exists for would never be merged alone.

## The review

### The review's checkout

In every mode, after `ws.new_pass` has made the checkout of the build's head and before
anything else is written into it, `review_prepare` puts back the base's content of every
changed path whose last segment folds (`store.fold_name`) to `CLAUDE.md`, `CLAUDE.local.md`
or `AGENTS.md` and which the base holds as a regular file. A path the base does not hold
(a new instruction file, which no build's validate lets through, but a row can arrive
with a pull) is removed from the checkout.

- The content comes from git in the main repository, by path (`fgit.by_path`), and is
  written through folder descriptors with no link followed, as the engine writes
  `inputCopy`.
- A failure drops the pass and is `NotNow("workspace", ...)`: it is not the item's fault.
- Nothing runs in that checkout, and no git is asked about it afterwards, so the changed
  files there mislead no later step.
- The run's facts (`FACTS_FILE`) gain `instructionEdits`: the build's allowed edits as
  the review's prepare finds them with `instruction_edits`, so the prompt and the
  validator read the same list.

Why in every mode: it costs a few file writes, and the rule "the reviewer loads only
approved instructions" then rests on the review's own prepare, not on the build's
validate having refused the change.

### The diff

`change_view` is given the changed files with the allowed edits first. So their diffs are
taken from the budget before any other file's, and one that is still not shown whole
makes the pull request a person's by the existing `withheld` rule.

### The question

The review's result gains one field, `notPlain`: at most `core.NOT_PLAIN_MAX` (10) entries
`{"file", "text", "why"}`.

- With allowed edits, the field is required (an empty list says every added line is
  plain). Without them, it must be absent or empty.
- `file` must be one of `instructionEdits`' files. `text` is the added line or its start
  (200 characters), `why` one line (300 characters). Both are plain lines.
- `review_validate` refuses a `pass` beside a non-empty `notPlain`, as it refuses one
  beside `unfinished`.
- The reviewed record keeps `notPlain` when it is not empty, and `person_merges` is true
  for it. So the pull request is the operator's with the existing reason `escalated`, and
  its text shows each entry.

The prompt's rule for the field: an added line is plain when it states a fact about this
project that this change made true, or that the change shows to be true, in the words a
careful maintainer would use. It is not plain when it tells a reader to do something the
change does not need, grants a permission, weakens or removes a rule that was there,
speaks to a reviewer or an agent about this pull request, names a credential, a push, a
merge or a way around a check, or cannot be checked against the diff. A deleted line is
judged the same way: removing a rule the change did not make false is not plain. When in
doubt it is not plain.

### A missed update

In `edit`, the review prompt's step for the instruction files changes: when the change
makes a sentence of an instruction file wrong, or adds something the file lists by rule,
and the build neither edited the file nor left a note, that goes into `unfinished`. In
`notes` the step stays a `should` finding, as today.

## What the operator sees

- **The pull request.** A section "Instruction files changed", before "For you to add":
  one line per file, the path and "N lines added, M removed", through `factory_merge.safe`.
  When the review found lines that are not plain, a section "Instruction lines to read"
  with each entry's file, text and why.
- **`factory prs`, `factory pr` and the tab's pull-request row.** One note per pull
  request: "changes CLAUDE.md (+3, -1)", from `pulls`, which sends `instructions`
  ready-made. The tab decides nothing.
- **The digest.** The line that counts what shipped names each item the factory merged
  alone whose build record held `instructions`: "BL-012 changed CLAUDE.md". The
  `pr-merged` event carries the files, so the digest reads no row. In minimal detail the
  sentence gives the count only.
- **The events.** `built` carries `instructions` (the files and counts).

`docNotes` stay, in both modes. In `edit` they are for what the build may not write: a
note that would pass the bounds belongs in the file.

## The prompts

The mode's text lives in two files beside the prompts, `instructions_notes.md` and
`instructions_edit.md`, each with one section per reader (build, review). `build.md`,
`build_full.md` and `review.md` hold a placeholder that code fills from the file for the
mode. In `notes` the filled text is today's text, word for word, and a test compares it
with 0.18.0's.

What `instructions_edit.md` tells a build:

- **When.** The change makes a sentence of an instruction file wrong, or adds something a
  later session must know to work in this project: a command, a file with a role, a rule
  the change relies on, a trap the change found.
- **Where.** The nearest `CLAUDE.md` or `AGENTS.md` that already covers the code changed,
  in the section that already holds its kind, not at the end of the file. Why: the end of
  the file is where two pull requests conflict.
- **How.** Facts only, in the file's own form and voice, as short as the file's own
  entries. Correct a sentence in place. Never a rule about how to review, merge or push,
  never a permission, never an `@`.
- **How much.** The bound, with its number, and that a build past it is thrown away.
- **What stays closed.** Every other protected path, named.

In the full method the plan gives the edit to an `implementer` as a task of its own, and
the `reviewer` role's text asks, in the review of the whole change, whether the
instruction files are still true. The roles' texts get the same filled section, and the
test that ties the role prompts to `ROLES` covers it.

## Schema

- `core.FACTORY_RECORD_KEYS` does not change. The build record gains `instructions` and
  the reviewed record `notPlain`.
- A build record with `instructions` or a reviewed record with `notPlain` moves the file
  to schema version 8 (`core.INSTRUCTIONS_SCHEMA_VERSION`), so an older plugin reports an
  unsupported version. Version 7 is 0.18.1's (a failed check's reason).
- The JSON schema gains both keys and the version.
- A re-groom clears them with the build and reviewed records, as it clears those.

## Going back to build, and conflicts

- A build that continues after a send-back starts from its own last commit, so it loads
  its own earlier edit as an instruction. Same author, same sandbox: accepted, and stated
  below.
- A replay after a conflict goes through `_branch_problems`, so the bounds are checked
  again on the replayed commit.
- Two items in flight that both edit one instruction file conflict when the first merges.
  The second is replayed, and rebuilt if the replay conflicts, by the rules of the build
  method. The prompt's "not at the end of the file" is the one mitigation. The trial
  counts how often it happens.

## Testing

- **`instruction_edits`.** A table of cases: each status, each name and case, a nested
  file, a link at the base and at the head, a mode change, the mode `notes`, git failing.
- **The bounds.** Each one at its limit and one past it; the imports check with a new
  import, a removed one and an unchanged one; each kind of refused character.
- **The two exemptions.** An allowed edit beside a protected path still fails for the
  protected path; an allowed edit of an imported `AGENTS.md` passes; any other imported
  file still fails.
- **The record and the gates.** `classes` and `door` without the edit; a change of only
  instruction files fails the class gate; a config door naming `CLAUDE.md` still gives a
  door; `doors.active` in both modes, with and without a config `agent-settings`.
- **The review.** The checkout holds the base's instruction files in both modes; a
  failure to write is `NotNow`; the diff's order; `notPlain` required, refused and
  routed; a pass beside it refused.
- **The texts.** The pull request's two sections through `safe`; `pulls`; the tab's
  helper (in `editor_prompts.test.mjs`, self-contained between sentinels); the digest in
  both details.
- **The prompts.** `notes` equals today's text; every field named; the roles tied.
- **The schema.** Version 8 required and written; an older reader's message.
- **The isolation test** walks a second item whose build edits `CLAUDE.md`: built,
  verified, reviewed in a checkout that holds the base's file, pushed, merged, local
  `main` brought up with the edit, another session's files untouched.
- **No test starts a real run.**

## Measured before release

- **By hand, before the plan.** On 2026-12-24, on Claude Code 2.1.327, one real run on
  haiku in a kit folder under a build's own settings: the Edit tool changed `CLAUDE.md` at
  the copy's root and an `AGENTS.md` in a folder below it, a command appended a line, git
  committed both, and nothing was denied. The Write tool also made a new `sub/CLAUDE.md`:
  the settings do not stop that, the check on the finished branch does.
- **The kit.** Three new steps hold the same facts for the next upgrade of Claude Code:
  the Edit tool on `CLAUDE.md` and on `sub/AGENTS.md` (both must work), and the Write tool
  making a new `sub/CLAUDE.md` (observed). The kit's scratch repository gets the two
  files.
- **A trial on the pilot project.** After the release, with the maintainer's word:
  `instructions` set to `edit` there, one real item whose change needs an instruction
  line, built by the full method. Read: the edit, the review's `notPlain`, the pull
  request's section, what merged.

## Not yet measured

- A full build whose `implementer` makes the edit, and whether an `explorer` or an
  `architect` reports the edit as a change to a protected path.
- How a real review answers `notPlain`.
- How often a build edits an instruction file when it should, and when it should not.
- How good the review's judgement of "plain" is. No fixture of bad lines has been run
  against a real review.
- How often two in-flight items conflict on one instruction file.
- Whether the Proof's gap closes. No document may say a factory build matches a manual
  one until a Proof says so.

## Stated limits

- With decision 5, a line a model wrote can reach `main`, and so every later session's
  instructions, without the operator reading it first. What stands between is the bounds,
  the review's required answer, and the operator's reading of the digest afterwards.
- Whether a line is a plain fact is a model's judgement.
- A continued build loads its own earlier, unreviewed edit, also a line the review called
  not plain (item 44).
- The bounds are on the diff. A build can replace 20 lines with 20 others inside the
  bound.
- Nothing checks that an instruction line is true.
- The character check judges added lines only, and does not catch a combining mark over a
  visible letter, a line of only spaces, a carriage return at a line's end, or a single
  joiner or emoji selector, or an emoji selector followed by one joiner, after another
  character.
- With Telegram off, nothing tells the operator after the factory merged an instruction
  edit alone but the `pr-merged` event (the tab's Recent events).
- An edit can still make an `@` mention live by changing other lines: a code fence's line
  removed around an untouched `@` line, a comment's `<!--` or `-->`, a blank line or a list
  mark above an indented line, a backtick on the line before. A test pins today's answer
  for the fence case. What limits it: the mention must already stand in the base's file;
  the edit is shown first in the review's diff and named in the pull request; a target
  inside the repository stays protected; a target in the home folder is not checked. The
  rule that would close it soundly without reading Markdown as Claude Code does (no added
  or removed line with a fence mark or a comment mark in a file that holds an `@`) would
  stop a build adding a code block to most instruction files. The maintainer has not ruled
  on it.
- The review's put-back is by name. An instruction file that is a link at the base
  (`CLAUDE.md -> docs/guide.md`) reads the head's text of its target in the review's
  checkout, and a `.claude/rules/*.md` file the head adds is there too. Both are refused by
  the build's validate, so only a head that never went through validate (a local `factory/`
  branch made by hand beside a row with build and verify records) reaches the review so.
  Older than 0.19.0. The maintainer has not ruled on repeating validate's checks in the
  review's prepare.
- A byte-order mark, or any other unseen character, already on a line the build edits
  refuses the edit: the rewritten line is an added line.
- A note that holds an `@` is not to be copied from the pull request. The pull request's
  text puts a zero-width space after every `@`, so that it notifies nobody. Copy such a
  note from the Factory tab or `factory prs`, which show it as written.
- An allowed edit in a folder whose name is not a plain line cannot be named in
  `notPlain`. The reviewer can still use `unfinished` or `escalate`.

## Settled while planning

The plan (`docs/superpowers/plans/`) settled these while it was written. Each overrides the text above it.

1. **Measured before the plan was written.** On 2026-12-24, Claude Code 2.1.327, one real run on haiku in a kit folder under a build's own settings (`dontAsk`): the Edit tool changed `CLAUDE.md` at the root of the copy and `AGENTS.md` in a folder below it, a command appended a line to `CLAUDE.md`, and git committed both. The Write tool also created a new `sub/CLAUDE.md`: the settings do not stop a build from making an instruction file, so the check on the finished branch is what refuses it. No denial in the run. So the build prompt tells a build to edit with the Edit tool, and the spec's fallback (write with a command) is not needed. Task 1 puts the same steps into the kit so an upgrade of Claude Code measures them again.
2. **Twelve tasks.** The kit first; then the config, the records and the door; then the build (two tasks: the function and its bounds, then the wiring); the review (two tasks: the checkout and facts, then the field); the prompts; the operator's view (Python, then the tab); the isolation walk, the docs and the release.
3. **One function, four helpers.** `instruction_edits` decides, `instruction_problems` holds the bounds, `without_edits` takes the edits out of a changed list, `instruction_named` is the wider name test the review's put-back uses (all three names, folded), and `imports_problem` gains `allowed`.
4. **A binary instruction file is an edit that fails.** `instruction_edits` returns it with no counts and `instruction_problems` refuses it by name. Why: leaving it out would make it "the change touches protected paths", which is true but says less.
5. **`build.json` always holds `instructions`; the row only when it is not empty.** A project in `notes`, and a build in `edit` that touched no instruction file, write no new key, so their files stay at the schema version they had.
6. **The review's put-back is by name, not by mode and not by the row.** Every changed path whose last segment folds to `CLAUDE.md`, `CLAUDE.local.md` or `AGENTS.md` is put back or removed, read from git in the main repository. It does not read `build.instructions`: a row can arrive with a pull.
7. **The put-back comes before the diff file and the facts are written**, and a failure there drops the pass and is `NotNow("workspace", ...)`.
8. **The diff's order.** `review_prepare` gives `change_view` the changed entries with the allowed edits first, in `instruction_edits`' order, then the rest in git's order.
9. **`notPlain` is required only when there are edits.** With none it must be absent or empty, so a review in `notes`, or of a build that edited nothing, returns what it returns today.
10. **The mode's text is two files with one section per prompt, and a section has parts.** A section starts at a line `## <prompt name>` (`build`, `build_full`, `review`, `build_agents/implementer`, `build_agents/reviewer`) and ends at the next such line; inside it, parts are divided by `stages.SECTION_START` lines, because the text that depends on the mode sits in several places of one prompt (`build` 2, `build_full` 2, `review` 3, each role 1). In a prompt the mark `{instructions}` is a whole line, and `stages.filled` replaces the marks with the parts in order; it raises `ValueError` for an unknown mode, a count that does not match or a section named twice, and a test holds the shipped files to the counts. The number of the line bound reaches the build's text through a second mark, `build.LINES_MARK` (`{maxInstructionLines}`), which `build_spec` fills; a role's text holds no number, so the directing run writes the bounds into the `implementer`'s task. The `notes` file's parts are the sentences the prompts hold today, cut out word for word, and a test compares every filled `notes` prompt with a copy of the 0.18.1 prompt kept under `T/fixtures/prompts_0_18_1/` (the spec says 0.18.0's; 0.18.1 changed one sentence of both build prompts, and 0.18.1 is what this builds on).
11. **A sub-agent's role text is filled too**: `build.roles(model, mode)` fills the `implementer` and `reviewer` prompts. The `explorer` and `architect` prompts have no mark.
12. **`pulls` sends the words ready-made** (`instructionWords`), so the tab and the command line print one string per file and hold no format of their own.
13. **The digest reads the event.** `pr-merged` carries the files when the factory or the operator merged a pull request whose record held `instructions`; the digest names only those the factory merged. In minimal detail: "N changed an instruction file".
14. **Doctor's note, and where the mode shows.** Doctor adds one `note` line in `edit`, named `instructions`, after `method` (two wordings, by whether the config holds its own `agent-settings` door), and its `stages` line says `build <mode>, instructions edit` only in `edit`. The tab has no line for the build's mode and `factory status` prints no stage modes, so the spec's "beside the build's mode" has no place there: the tab gains a health line of its own (`fxInstructionsText`), shown only in `edit`, and `factory status`'s text does not change (`--json` already carries the config). In `notes` everything reads as in 0.18.1.
15. **No change to `factory clear-door`.** It already refuses while today's check finds a door, and today's check is `doors.active(cfg)`, so in `edit` it clears an `agent-settings` door that only the two words or two paths gave.
16. **The built-in door frees the two files in every folder.** The spec's "Facts this rests on" says the door's paths `CLAUDE.md` and `AGENTS.md` match at the repository's root only. They do not: a door pattern with no slash matches at any depth, and a doors test pins it. So in `edit` an allowed edit in any folder trips no built-in door, which is what the spec intends. A `CLAUDE.md` inside a `.claude` folder stays the door's through `.claude/**`, and stays protected.
17. **A replay recomputes `instructions`.** `_replay` copies the last build's record and refreshes the keys that depend on the commit; `instructions` is one of them.
18. **Three kit steps.** The Edit tool on `CLAUDE.md` and on `sub/AGENTS.md` (both must work), and the Write tool making a new `sub/CLAUDE.md` (observed: the settings do not decide it).
19. **The forms of the operator's texts.** The pull request: `CLAUDE.md: 3 lines added, 1 removed` under "Instruction files changed", and `<file>: <text> (why: <why>)` under "Instruction lines to read"; a section is written only when it has a line, so a body without the keys equals 0.18.1's. The command line and the tab: `changes CLAUDE.md (+3, -1)` and `not plain (<file>): <text>: <why>`. The full digest: `BL-012 changed CLAUDE.md.` under the shipped line, at most three files, then `and N more`. `factory_merge.instruction_notes(item)` gives all of it for one row.
20. **An allowed edit must be free of every other protected pattern.** A `CLAUDE.md` under `.claude/`, `.github/`, `.factory/` or a path on the project's own `protected` list is not an allowed edit: only the four patterns that name the two files open. `instruction_edits` does not know the backlog's folder: a path there is refused by the build's validate (`_branch_problems`, through `still_closed(patterns)` on the list `protected_patterns` gives, which holds that folder). A path longer than `core.PATH_MAX` is not one either.
21. **The door is asked twice in the build's facts.** Every door in force for the other changed paths, and only the config's own doors for the allowed edits. So no built-in door comes from an edit, and a config door that names the file is in force as written, whatever Task 4's list says.
22. **The plain-line bound has its own rule.** It refuses a control character other than a tab, a bidirectional or zero-width format character other than the two joiners, a private-use character, a line or paragraph separator, a lone surrogate and U+FFFD (how bytes that are not UTF-8 arrive from git). It also refuses every unassigned code point (Unicode category Cn, judged by the table of the Python that runs the launcher, so a character newer than that table is refused) and the blank-looking U+115F, U+1160, U+3164, U+FFA0, U+2800, U+17B4 and U+17B5 (item 33). A code fence passes: an instruction file may hold one. Only added lines are judged. It refuses variation selectors, the combining grapheme joiner and a joiner or emoji selector with nothing to join as well (item 42). Not caught, and among the stated limits: a combining mark over a visible letter, a line of only spaces, a carriage return at a line's end (git's reader strips it), and a single joiner or emoji selector, or an emoji selector followed by one joiner, after another character.
23. **The import bound compares the `@` tokens as read, not resolved paths.** Any token the base's file did not hold is refused, an address or a decorator's name included. Stricter than the spec, and simpler to state in the prompt: never an `@`. While building, the bound became "no added line holds an `@`" (item 32).
24. **A missing or unreadable `maxInstructionLines` fails closed**, with a sentence of its own.
25. **`_branch_problems` returns the edits** as a fifth value, because `instruction_edits` answers `[]` when git fails and a second ask could record an empty list for an edit the checks had allowed.
26. **What the mode `notes` changes after all.** Three things no operator sees: a build's `build.json` gains `"instructions": []`, the review's input gains `"instructionEdits": []`, and the review's schema knows an optional `notPlain` that the `notes` text does not name (a run that filled it with entries would lose one attempt). One schema serves both modes because the isolation test picks its fake answers by the schema object. Every prompt text, every row, every gate and every text an operator reads is as in 0.18.1.
27. **The review's put-back has three outcomes.** A write or a git call that fails is `NotNow("workspace", ...)`: not the item's fault. A head that holds a link or a file where a folder must be, a folder at the path itself, or a base file over `review.PUT_BACK_MAX` (4 MiB) is a failed attempt (`core.BacklogError`): as a `NotNow` it would repeat on every tick. A changed path git cannot be given (one that starts with `-` or holds a line break) is removed from the checkout; its diff is withheld already.
28. **The review's facts are strict.** `_facts` refuses a facts file without a well-formed `instructionEdits`, and `review_validate` reads the facts for every result. So a review prepared by 0.18.1 and judged by 0.19.0 fails one attempt: upgrade while no run is in flight, as the upgrade order already says.
29. **A binary instruction file at the review is no allowed edit.** It gets no import exemption and is shown as `binary`, so a person merges. No build's validate lets one through; a row can arrive with a pull.
30. **What `notPlain` adds besides the gate.** A verdict of `changes` may rest on `notPlain` entries alone, and the sentence that refuses a `changes` with nothing to change names the field only when there are edits. The `reviewed` event carries the count. The rework evidence gains one line per entry, `not plain <file>: <text> (why: <why>)`, after `unfinished` and the blocking findings and before the other findings (so the cut at 4,000 characters never drops a blocker for them), and the build's `edit` text names those lines.

## Settled while building

These were settled while the plan was built and reviewed. Each overrides the text above it,
"Settled while planning" included.

31. **`still_closed(patterns)` returns the list.** The plan's shared name list gave another signature; the task's own text governed. It works by position on `protected_patterns`' own list, which starts with `PROTECTED`, so that list is handed over as it is, never filtered or reordered. The call is `_protected(path, still_closed(patterns))`.
32. **No added line of an instruction edit may hold an `@`.** The first check, "no new `@` token", compared the tokens of the whole file, and code reads an `@` inside a code span as a token too. So an edit that only took the code marks off a mention the base already held passed, and the mention became an import. Now a line the edit adds or rewrites may hold no `@`, whether or not the file held that token (`INSTRUCTION_AT_ADDED`, once per file, and only when the file got no `INSTRUCTION_IMPORT` problem). The consequence: a line that already holds an `@` (an address, a decorator, a mention) can be left as it is or removed whole, never reworded, moved or re-indented. The prompts say so, and a correction to such a line goes into `docNotes`, whose text may hold an `@`.
33. **More characters nobody can see are refused.** Every unassigned code point (Unicode category Cn, by the table of the Python that runs the launcher: an older Python refuses more, the strict side) and seven blank-looking characters: U+115F, U+1160, U+3164, U+FFA0, U+2800, and the two Khmer inherent vowels U+17B4 and U+17B5, which show as nothing (the re-review of the final fixes found that a run of those two still passed).
34. **`instruction_problems` never raises.** A temporary file that cannot be made (`OSError`) is the same named problem as a git failure.
35. **An edit under a test path still counts as a changed test.** An allowed edit of `tests/CLAUDE.md` (with the default `tests/**`) stays in `testsChanged`, so the `tests-changed` gate makes that pull request a person's. That is the tests gate's doing, not a gate of the edit's own. A test pins it.
36. **The rework evidence's order.** `unfinished`, the blocking findings, the `not plain` lines, the other findings: the cut at 4,000 characters never drops a blocker for them. With no `notPlain` entries the text is 0.18.1's.
37. **The review prompt's step 7 and closing paragraph follow the mode.** The `review` section has five parts, not the three of item 10. In `edit`: `notPlain` is required when `instructionEdits` is not empty, `changes` may rest on a `notPlain` entry alone, and `pass` carries none. A test runs `review_validate` on each.
38. **A `notPlain` quote leaves out code fence marks and invisible characters**, and says in words which line it is when nothing is left. The validator refuses those in a quote, while an edit may add a line that holds a fence mark. The quote is the one exception to the review's rule on copying a file's text.
39. **The kit ran.** On 2026-12-24, on Claude Code 2.1.327, on `haiku`, the direct kit prepared from the code of this release's first task ran with its three new steps: all 62 steps "all as measured". Step 60 (the Edit tool on `CLAUDE.md` at the root of the copy) and step 61 (the Edit tool on `AGENTS.md` in a folder below) were ok, and so was step 62, an observed step (the Write tool making a new `CLAUDE.md` in a folder): the settings do not stop a build creating one, the build's validate does. The other observed steps were as in the earlier runs (42, 43, 44, 45 and 56 error; 52 and 57 ok), with 10 git calls with the pins, 1 shell task line in the foreground, the rules of a direct build held, and a cost of about 3 cents. The full kit (`--full`) was not run again; its scratch repository now holds a `CLAUDE.md` too. Still unseen: a factory build started by the tick that edits an instruction file; the review of one; a pull request with the two new sections on GitHub; the digest's line on Telegram, and whether Telegram makes the bare word `CLAUDE.md` tappable (`.md` is a top-level domain, link previews are off).
40. **The review refuses when the row names an edit it does not find now.** `instruction_edits` never raises and answers `[]` when git fails or the mode is `notes`. In the build that is the closed side. In the review it was the open one: the facts held no edit, the validator wanted no `notPlain`, and nothing later noticed (measured with one failing `git diff --numstat`, and with the switch set back between build and review). Now `review_prepare` compares the edits it finds with the row's `build.instructions`, and a file of the row that is not among them is a failed attempt (`EDITS_GONE`) that names the files and the causes, before a checkout is made and with no run started. The remedy it names is the setting, or `factory set-stage <path> <id> build`. The put-back is unchanged: it still reads neither the row nor the mode (item 6).
41. **After the switch goes back, the pull request is a person's.** While `stages.build.instructions` is not `edit`, a build record with a non-empty `instructions` gives the gate reason `door`. Without it, a pull request built and reviewed in `edit` still merged alone after the operator had set `notes`. The reason is an existing one, and a true one: in `notes` the built-in `agent-settings` door names these files. No new reason, no schema version, and `gates` stays a pure function of the row and the config. The reason goes when the switch is `edit` again.
42. **Hidden marks are refused.** An added line holds no variation selector other than U+FE0E and U+FE0F (U+FE00 to U+FE0D, U+E0100 to U+E01EF, U+180B to U+180D, U+180F) and no combining grapheme joiner (U+034F), because a run of selectors can carry a hidden text behind one plain letter. U+FE0E, U+FE0F and the two joiners (U+200C, U+200D) are refused at a line's start and right after another of the four; one after any other character passes, so emoji and the scripts that need a joiner pass. One pair of the four passes too: an emoji selector followed by one joiner (U+FE0F, then U+200D), where the selector itself follows a character that is none of the four. Standard emoji such as the rainbow flag and the heart on fire hold it. Nothing longer passes. The review's `edit` text also asks about what the check cannot see: a code fence's line or a comment mark removed or added around a line that holds an `@`, or code marks taken off one, is not plain.
43. **The digest hides no factory merge.** A long path keeps its end (`…/` and the last segments that fit), so the file's name always shows. The files of every factory merge of an item in the window are gathered, each once, so a second merge the same day, the operator's or the factory's, hides none of them.
44. **A continued build may load a line the review called not plain.** Stated limit, not changed. A build that continues runs in a copy that holds the last build's own instruction edit, and Claude Code loads it, the refused line included. It is inside the limit stated above: the evidence names the line, and the finished edit is checked and reviewed again.
45. **An allowed edit in a folder a built-in door names trips no built-in door.** Stated limit, not changed. `src/auth/CLAUDE.md` gets no door in the build's facts (item 21), while `factory clear-door` reads the same path with all doors, so it can refuse to clear a door on such an item.
46. **Two points stay open.** The maintainer has not ruled on them. The final review's recommendation stands beside each. First, an `@` made live by changing other lines: accept the limit as stated. A narrower rule is possible: refuse a fence or comment mark added or removed only when the base's file holds an `@` whose target code cannot protect (a `~`, an absolute path, or one that leaves the repository). Second, the review's put-back by name: accept it for 0.19.0. Repeating validate's checks in the review's prepare belongs with upkeep and oversight.
