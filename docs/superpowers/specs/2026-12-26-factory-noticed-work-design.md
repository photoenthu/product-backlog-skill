# Factory: work a build noticed goes onto the backlog

A build or a review that comes across a defect or a gap it does not fix hands it over, and the
launcher adds it to the backlog when the item ships. The maintainer approved the approach on
2026-12-26. Release **0.25.0**.

## Why

A build can say what it left out (`followUps`), and a review can list findings that hold nothing
back. Both end on the shipped row and in the pull request's closed detail. Nothing reads them
again.

nibmate's nine built items hold 46 such notes. None became a backlog item. A bit over half
describe real work, among them two learning windows that can overwrite each other's update
(BL-024) and a failed fallback call that is logged nowhere (BL-027). In BL-013 the review wrote
"Worth a follow-up item", and nothing followed.

The build prompt also asks only for "things you deliberately left out". A defect that has nothing
to do with the item is reported only when the model volunteers it.

## What the maintainer chose

1. **Items are added automatically,** with no click. This is an exception to the rule of 0.17.1
   that a new backlog row is always the operator's call. That rule stays for a groom's split and
   for the interactive `pr-from-backlog` skill, where somebody is there to ask.
2. **A setting switches it off.**
3. **A pull request for such an item is always the operator's to merge,** whatever the merge
   settings say.
4. **There is a cap,** because the notes average five per build and nibmate starts at most three
   items a day.

## Ways considered

| Way | Why not, or why |
|---|---|
| The build runs the backlog's `add` command | A build has no way to the real backlog, and must not get one: only the launcher's code writes it. A backlog changed in the copy is refused today, and stays so. |
| Code turns today's `followUps` into items | Many are no work for a build: a check after a deploy, a trade-off already accepted, a step only the operator can take. Code cannot tell these apart. |
| **The run returns a separate list, and code adds from it** | Chosen. The run says what is work for later, code bounds and adds it, and the groom checks it in a fresh context like any other item. |

## 1. What a run hands over

The results of the build and of the review gain one optional field, `noticed`: a list of entries.

| Field | What it holds |
|---|---|
| `kind` | `defect` (something works wrongly) or `gap` (something is missing) |
| `name` | the item's name, 120 characters at most |
| `problem` | what is wrong and who meets it, 400 at most |
| `where` | one to three files of the project |
| `seen` | how the run knows: what it read or ran, 300 at most |
| `whyNot` | why it was not done here, 300 at most |

The prompts of the build, the full build and the review say:

- **What belongs here.** A defect or gap met while working that this change does not fix, also one
  that has nothing to do with the item. The run does not go looking for some. It hands over what
  it came across.
- **What the item needs is never an entry.** It is folded in, as today. The review gets the
  build's list and names under `unfinished` whatever on it the item needs. So the list cannot be
  used to make an item smaller.
- **What does not belong here:** a step only the operator can take, a check after a deploy, a text
  for an instruction file (`docNotes`), anything a decision or an assumption settled, a matter of
  taste, and work that an item of the backlog covers. `followUps` stays for what a reader of the
  change should know and nobody has to build.

Both runs get `backlogItems` in their input: the id, name and status of every other item, as the
groom does. An item that was discarded is on it, so an idea the operator turned down is not
brought up again.

In a full build the sub-agents name what they came across in their report, and the directing run
decides what goes on the list. A build that ends `blocked` and a review that ends `changes` can
hand over entries too.

## 2. What code keeps

- **Entry by entry, never refused.** An entry with a missing or unknown part, a text over its
  limit, a text that is not one plain line, or no file that exists in the finished change (for a
  build that ended `blocked`, in the commit it started from) is dropped and counted. Neither a
  build nor a review ever fails over this list. The result schema gives the field a shape and no
  limits, as for the review's `ask`.
- **At most three entries from each run, and at most six on a row.** Defects go before gaps, and
  otherwise the run's own order holds.
- **A repeat is dropped:** one whose name, compared without case and spacing, is that of an entry
  on the row or of an item that has not shipped.
- **They are kept on the item's row, in a record of its own, `noticed`,** and not in the build's
  record, because a rebuild replaces that one. Sending an item back, a replay and a new groom
  leave the record as it is. On a row that is nearly full entries are dropped and counted, never
  the run's result.

## 3. When items are added

**When the item ships,** in the same save that moves it to `done`: at a merge the launcher made or
saw, or at the next tick after the operator marked the item as shipped by hand. One save means
that a crash can neither lose the items nor add them twice. Each entry then names the item it
became, so an item that is opened again and ships again adds only what is new.

Why not at once: much of what a build notices is about the code it just wrote, and a groom before
the merge would check it against a `main` that does not have it.

- **At most `perItem` (3) for one shipped item,** defects first, then the build's before the
  review's.
- **None while `openMax` (15) items of this origin are open.** Three new items for each one
  shipped could otherwise grow the backlog without end.
- **An entry that is not added stays on the row** and is shown as "noticed, not added". It is not
  tried again later.
- **Adding never holds back the shipping.** An entry the backlog refuses is skipped and counted.

A new item is an ordinary one: status `new`, no `factory` object, no dependencies. Code sets its
priority, `medium` for a defect and `low` for a gap, and the daily prioritisation can propose
another. Code also writes the description's frame: the problem, the files, how it was seen, why it
was not done there, and the item it was noticed in. Lines that imitate the factory's brief are
taken out.

## 4. How such an item is known

The item gets a key of its own, `origin`: `{"by": "factory", "item": "BL-027", "from": "build",
"at": ..., "text": <a hash of the name and description as added>}`.

- Only this path writes it. The editor, the command line and the weekly note's "Add to backlog"
  do not, since there a person pressed. Nothing removes it, and every edit keeps it.
- The parts of a split inherit it, with a hash of their own text. The target of a merge does not:
  its text stays its own.
- The key needs schema version 13, and so does the record `noticed`. A file without either keeps
  its version.

## 5. What happens to it then

It is selected, groomed, triaged, asked about and built like every other item, with three
differences.

1. **The operator's items come first.** At the same priority selection takes an item without
   `origin` before one with it.
2. **The groom may drop it without a card.** With `stages.groom.mode` on, a verdict `retire` or
   `merge` on such an item discards it, with a notes line that gives the reason. This holds only
   while the text outside the factory's brief is still the one that was added (the hash in
   `origin`) and nothing depends on the item. Otherwise the card comes, as today. Why: nobody
   asked for this item, and a card for each false alarm would cost the operator more than the item
   is worth. A split still waits for the operator.
3. **Its pull request is the operator's.** The merge gates add the reason `noticed` whenever the
   item has an `origin` that names the factory. The gate reads the item itself, so no route, no
   Accept and no setting takes it away. In words: "The factory proposed this work itself, so you
   decide whether it goes in."

Why the third: the text of such an item was written by a run that had read the project's files. It
becomes the instruction of a later build. Without the gate nobody would have read either before
the change is on `main`.

## 6. What the operator sees

- **The pull request in the Factory tab and `factory prs`:** one line under "After merging", "2
  things noticed along the way go onto the backlog". The closed detail and `--full` list them, and
  those that will not be added.
- **The pull request on GitHub:** the count only. An entry can describe a weakness that is not
  fixed yet, and the pull request may be public.
- **The Backlog tab:** the item says "Noticed by the factory while building BL-027", with a link.
- **The daily digest:** one line for each item added, "BL-041 added: <name> (noticed in BL-027)",
  and one for each item the groom dropped. With minimal detail the counts. No message of its own.
- **`factory status` and the Factory tab:** how many such items are open, and, when the limit is
  reached, that no more are added until some are done.
- **The launcher's commit line:** "BL-027 merged; added BL-041, BL-042".

The event log gets `noticed` (kept and dropped, by run), `noticed-added` (the item, its name, the
item it came from, its kind), `noticed-skipped` (how many, and why) and `noticed-dropped` (the
item the groom discarded, and the verdict).

## 7. Settings

```json
"stages": {"build": {"noticed": {"mode": "on", "perItem": 3, "openMax": 15}}}
```

`mode` is `on` or `off`, and `on` where the block is missing. It does nothing while the build stage
is off. `perItem` is 1 to 6, `openMax` 1 to 100. With `off` the prompts do not ask, nothing is kept
and nothing is added. Items added earlier keep their `origin` and its rules.

## 8. What it can never do

- Write the backlog from a run. The protected paths, the sandbox and the check on the finished
  branch stay as they are.
- Change the item being built, its verdict or its merge. The one gate that reads `origin` reads
  that of the item being merged.
- Add an item from a run whose item did not ship.

## 9. The notes that are there already

nibmate's 46 notes, 11 surfaces left out and 7 stronger findings are read once by hand, after the
release: drop what is no work, what later items fixed and what repeats another, then put the rest
to the maintainer as one list, and add what they choose through the command line. No code is
written for it. These items get no `origin`, since a person chose them.

## 10. Limits stated

- Whether an entry is a real defect is a model's judgement. Code checks only that the files are
  there. The groom is the first to check the rest.
- Two entries that say the same in other words both get in. The groom's `merge` verdict is what
  catches them.
- When an item is discarded, taken out of the factory or removed, what was noticed on it is lost
  with its row. While it is parked nothing is added.
- An item whose text was changed since it was added, by the operator or by an earlier groom, gets
  a card for a `retire` or `merge`, also when the change was small.
- Such items can wait on the operator like any other (a question, a pull request) and then take a
  place under `stages.select.limit`.
- The backlog is a committed file. An entry about a weakness is in the repository once the
  operator pushes.

## Left out

A filter by origin in the Backlog tab, a message for each item added, a step that checks entries
before they are added (the groom does that), adding from verification failures, and carrying
entries over from an item that never ships.

## Tests

- **The list:** each part missing, too long, not plain, a file that does not exist, a fourth
  entry, a repeat, a repeat of a discarded item, something that is no list. None fails the run.
- **The record:** kept over a send-back, a replay, a blocked build and a new groom; a row that is
  nearly full.
- **Adding:** at the launcher's merge, at the operator's, at a hand-made "shipped"; `perItem` and
  `openMax`; an entry the backlog refuses; shipped, opened again and shipped again; a save that
  fails adds nothing and ships nothing.
- **The item:** its priority, its framed description, a planted brief taken out, `origin` kept by
  every edit from the editor and the command line, inherited by a split, not by a merge.
- **Schema:** version 13 exactly when one of the two keys is there, and an older file unchanged.
- **After that:** the order of selection; the groom's `retire` and `merge` on an untouched item, a
  changed one and one that others depend on; the gate with every other gate passed and merge mode
  on.
- **What is shown:** GitHub's text holds the count and no word of an entry; the tab and the
  command line say the same; the digest at both levels.
- **The switch:** with `off` the prompts are as if the feature were not there.
- **Isolation:** one walk where a fake build and a fake review notice one thing each, the item
  merges, both are added in the same commit, one is dropped by the groom, and the other is built
  and waits for the operator with merge mode on.
- **Not covered by tests:** how well real runs choose. After the release the first ten items added
  in nibmate are read by hand: how many were real, how many the groom dropped, how many repeated
  another.

## What else changes with it

`CLAUDE.md`, `README.md` and the skill's `SKILL.md`; the one-click rule in the front-half spec
gets a pointer to this one; the weekly note's words for a pull request's reasons gain `noticed`.
The kept copies of the prompts in the tests are written again. No measurement of the CLI is
needed: no tool, flag or permission of a run changes.

# Settled while planning

Every point the design left open, or that the code decided otherwise, with its why. These win over
the text above. The plan is `docs/superpowers/plans/2026-12-26-factory-noticed-work.md`.

1. **Adding is a step of its own in the tick, right after the merge step,** and not part of the
   save that ships the item (section 3 said so). It looks for shipped items at `done` that hold
   entries nobody has settled. The new items and the marks on the entries are one save, so a crash
   still loses nothing and adds nothing twice. Why: an item ships in four ways (the launcher's
   merge, one it saw, by hand, a groom that finds it done), and one place serves them all.
2. **So the commit line is its own:** "factory: BL-041, BL-042 added, noticed in BL-027".
3. **What a run hands over is checked in `validate`, where git may be asked,** and written to the
   run's folder as `noticed.json`. `next` reads that file. A missing or damaged one means nothing
   was noticed.
4. **An entry that holds a marker of the factory's brief is dropped whole.** Cutting it out would
   leave a sentence nobody wrote.
5. **An entry that was passed over says why, in `skipped`:** `repeat`, `per-item`, `open-limit` or
   `refused`.
6. **With the switch off the result's schema does not name the field either.** Otherwise the run
   would see a field that no prompt explains.
7. **The prompts get the text at a line `{noticed}`,** filled from `factory_prompts/noticed.md` as
   the instruction files' text is. Without it a prompt is byte for byte that of 0.24.0, so the
   kept copies in the tests stay as they are.
8. **The line under "After merging" says "as far as its limit allows",** because the text on GitHub
   is written before anybody knows how many items will be open then.
9. **The pull request of such an item says so in a point of its own** under "Good to know": the
   factory proposed the work itself, and in which item it came up. The operator may meet the item
   there for the first time.
10. **The weekly note never counts the reason `noticed`,** as it never counts `mode`. No change of
    the project or of its settings could make that reason go away.
11. **An item the groom drops goes to `done` as discarded,** and the next tick takes it out of the
    factory, as it does with every discarded item.
12. **An entry kept while the switch was on, on an item that ships while it is off, is added when
    the switch is on again.**

## Settled while building

This section overrides the text above where the two differ. Points 3 to 9 came out of an
independent review of the finished code.

1. **The merge gates are cut from the list of reasons by name.** They were its first ten, so the
   new reason would have pushed the last gate, the review's, out of them.
2. **An item is dropped without a card once.** Set back to `new` it would have been dropped again,
   because its text is still untouched. The notes line of a drop says how to keep the item, and
   an item with that line is asked about.
3. **A dropped item keeps what its groom proposed.** That groom is used again when the item is
   reopened, and with nothing kept the card's Accept did nothing.
4. **An item somebody ruled on is not dropped:** one that was sent back, one whose card the operator
   accepted, and a part of a split the operator accepted.
5. **A later run answers for the entries of earlier runs of its kind.** It is given them as
   `noticedBefore`, and its list takes their place. Without this, something a rebuild had fixed
   would still have become an item. A result without a list, or a blocked build, replaces nothing.
6. **Entries never cost another run's result.** Section 2 kept 4 KiB of the row free, which a long
   later record can still use up. A row that is refused with unsettled entries on it is tried once
   more without them, and the event counts them as dropped.
7. **The prompts say that an entry is not to be told in any other field of the answer,** because
   those fields reach the pull request. Code cannot check it: a stated limit.
8. **No card offers to have the factory merge such an item.** The gate held it anyway, so the choice
   promised something that never came.
9. **The tests walk one added item to a drop and back, and one to its pull request** with merging on
   and every other gate passed.
