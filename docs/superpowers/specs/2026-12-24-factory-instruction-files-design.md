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
- A continued build loads its own earlier, unreviewed edit.
- The bounds are on the diff. A build can replace 20 lines with 20 others inside the
  bound.
- Nothing checks that an instruction line is true.
- The character check judges added lines only, and does not catch a variation selector
  or another combining mark, a line of only spaces, or a carriage return at a line's end.

## Settled while planning

(None yet.)

## Settled while building

(None yet.)
