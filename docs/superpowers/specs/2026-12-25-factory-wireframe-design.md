# Factory: a drawing to approve before a build that makes a new screen

Date: 2026-12-25. Status: approved by the maintainer (all eight sections). Third part of
sub-project 6 of `2026-12-14-agentic-factory-design.md`. The voice of
`2026-12-25-factory-asks-design.md` ("The voice") binds every text the maintainer reads.

Two releases: **0.22.0** (Part 1: the drawing, the card, the build and its review) and
**0.23.0** (Part 2: the mock page). Both parts are built. What the plan of Part 2 settled
(`docs/superpowers/plans/2026-12-26-factory-mock-page.md`) is under "Settled while planning", in
"For Part 2", and what its build settled is under "Settled while building", in "For Part 2".

## Why

A layout is a matter of taste, and no model can derive it from the code. Today a build picks
one, and the maintainer first sees it in a finished pull request, after the build and its
review were paid for. The manual skill `pr-from-backlog` already stops for this (its
escalation trigger 1). The factory does not.

## What the maintainer chose

1. A drawing of structure and flow for every item that needs one; a mock page only when asked.
2. Only new or reshaped screens stop. A small change that follows an existing pattern goes on,
   and the pull request says that a screen changed.
3. One drawing with a short reason, not several to choose from.
4. After approval, a real difference in the finished build goes back to the build; a small one
   is reported under "Before you merge".
5. Nothing is approved by silence. There is no deadline.
6. Off by default in each project. Another project gets it only at the maintainer's word.

## Words

"Drawing" is the word the maintainer reads. `wireframe` is the name in code: the stage, the
config block, the record. No text for the maintainer says "wireframe stage".

# Part 1: the drawing (0.22.0)

## 1. Who decides that an item needs one

- The triage result gains one required field, `screens`: `none`, `small` or `new`. `new` is a
  new screen, panel or form, or a real change of layout. `small` follows a pattern that is
  there: a field in an existing form, a value in an existing table, a reworded button, a
  keyboard or contrast fix. In doubt between the two: `new`.
- The model scores, code routes. The triage record keeps `screens` only while
  `stages.wireframe.mode` is `on` and only when it is not `none`. So a project that does not
  use drawings stays at the schema version it has, and an item sized before the switch goes on
  as it is.
- One pure function, `factory_wireframe.target(obj, cfg)`, answers where an item bound for
  `build` goes: `wireframe` when the mode is `on`, `triage.screens` is `new` and the row has no
  approved drawing; else `build`. Every placement made by code asks it: `place_after_triage`,
  `place_after_screen`, and both places that move an item out of `decide` (`_prepared` and
  `_apply`). A test finds any other place that names `build` as a target.
- `factory set-stage <id> build` by hand is the maintainer's word and is not redirected. The
  review then says what it finds (section 5).

## 2. The stage and its run

- `wireframe` is a new stage name, between `decide` and `build` in `core.FACTORY_STAGES`. Its
  handler is in `factory_wireframe.py`, built with `stage_spec`: read-only tools, no skills,
  structured result. It imports neither `factory.py` nor `factory_intake` at load.
- Config: `stages.wireframe`: `mode` (`off` or `on`; `report` is refused, because a drawing
  nobody waits for is waste), `model` `opus`, `maxTurns` 60, `maxBudgetUsd` 2.0,
  `timeoutSeconds` 1200.
- Input: the item as groomed; the answers and assumptions (`decisions.given`); triage's
  findings; the profile and goals paths; on a redraw the previous drawing and the maintainer's
  notes, newest last; `previousProblem` on a retry.
- Result, every text one plain line:

| Field | Limit | What it is |
|---|---|---|
| `headline` | 80 | "Password reset: one new screen, one changed" |
| `changes` | 200 | what changes for the user |
| `screens` | 1 to 6 | below |
| `why` | 300 | why this layout |
| `considered` | 300, optional | the real alternative, and why it lost |

- A screen: `name` (60), `state` (`new` or `changed`), `reach` (160, how the user gets there),
  `file` (optional; a file that exists in the project, checked, never opened; shown only in the
  detail), `areas` (1 to 6) and `states` (0 to 6 of `when` 60 and `shows` 160: empty, loading,
  failing and the like).
- An area: `place` (`top`, `left`, `main`, `right`, `bottom` or `over`, each at most once in a
  screen) and `parts` (1 to 24). A part: `kind` (`heading`, `text`, `field`, `choice`, `button`,
  `link`, `list`, `table`, `image`), `label` (80, the words as the user reads them), `new`
  (true or false), `beside` (optional: on the same row as the part before it), `does` (160,
  optional: what happens on use).
- The whole drawing is at most 12 KiB as compact JSON (`core.WIREFRAME_MAX_BYTES`): the row has
  a bound of 64 KiB and later records need room.
- The validator checks all of it again. A result that fails is an ordinary failed attempt.
- `next` writes the record and moves the item to `decide`, where it waits for the maintainer.
  Nothing in the result can approve anything.

## 3. The record

`factory.wireframe`: `at`, `run`, `round` (1, then one more per redraw), the five result
fields, `asked` (the maintainer's notes, at most the last 10, each `at`, `text` of at most 500,
`via`), and once approved `approved`: `at` and `via` (`tab` or `cli`).

Schema version 11 (`core.WIREFRAME_SCHEMA_VERSION`): required once a row is at stage
`wireframe`, carries a `wireframe` record or a triage `screens`, or its reviewed record carries
a key of section 5. Older checks stay as they are.

## 4. The card and what the maintainer does

- The Decisions tab shows a card for each item that waits with a drawing: headline, what
  changes for the user, each screen as boxes, what each action does, what shows when it is
  empty or failing, why, and what else was considered. New parts are marked NEW. File names are
  in the closed detail.
- The page draws the boxes with `h()` and `textContent`. `left`, `main` and `right` stand side
  by side, `top` and `bottom` span them, `over` is a box of its own marked as opening on top.
  On a narrow page they stack.
- Two buttons: **Approve** and **Ask for changes**, which needs a note. The card names what
  Approve does: "The build starts from this drawing."
- Approve records it and moves the item to `build`. A change keeps the note and moves the item
  to `wireframe` for a new drawing. There is no limit on redraws: each is the maintainer's own
  act. Neither is offered or accepted while a question of the item is open or a review waits.
- Every action names `since` (the board entry's `stageSince`), so a stale card gets 409 and
  never approves a drawing the maintainer did not see.
- `factory drawing <path> [<id>] [--approve | --change "text"] [--json]` does the same; without
  an id it lists what waits. The boxes are drawn in text, areas under one another. CLI 1.8.
- `ready_to_leave` is false while a drawing waits, so no tick, default or Continue moves the
  item past it, in any mode of questions.
- Switching the mode to `off` hides nothing: a drawing that waits still waits, and both
  actions still work. An item at `wireframe` with the mode off stays there, as at any stage
  that is off, and `factory status` says so.
- `factory_asks` owns the words and the order (`drawing_card`, `drawing_lines`), as for the
  other asks. The board sends the card ready-made as `drawingAsk`. It cleans what is stored
  again and raises on no row, however damaged.
- Telegram says once per drawing that it waits: "<name>: a drawing is ready for you to look at,
  in the Decisions tab." No button, and no part of the drawing. The digest counts them.

## 5. The build and its review

- `build_input` gives the approved drawing as `wireframe` (null without one). Both build prompts
  say: build these screens, parts, actions and states; follow the project's own components and
  styles for the look; where the code forces a departure, keep it small and record it as a
  choice.
- The review input gives the drawing and `asksScreens`. Two result fields:
  - `screens` (`none`, `small`, `new`): what the finished change does to screens. Required while
    the mode is `on`, else it is not read.
  - `offDrawing`: a list, at most 12, of `what` (160), `why` (160) and `real` (true or false);
    what goes over a limit is cut, never refused.
    Required when the row has an approved drawing (an empty list says it matches), else it is
    not read. `real`: something approved is missing or works differently.
- `pass` is refused beside a `real` entry; `changes` may rest on one alone. Real entries go
  back to the build as evidence, after unfinished work and blocking findings, inside the
  existing limit on returns.
- The reviewed record keeps `screens` when not `none`, `offDrawing` when not empty, and
  `undrawn: true` when the change makes a `new` screen and the row has no approved drawing.
- `person_merges` is true for `undrawn` and for any entry of `offDrawing`. Why the second: the
  maintainer approved something else, and a departure the factory merged alone would never be
  read.
- When the maintainer sent the pull request back with a note, that note is later than the
  drawing and wins where they differ. The review gets it (`operatorNote`).
- The ask gains three concerns: `undrawn` ("It adds a screen you have not seen a drawing of.")
  and `off-drawing` ("It differs from the drawing you approved."), both always under "Before you
  merge", and `screen-changed` for a `small` change, under "Good to know".
- `FACTORY_WORDS` forbids "screen" today, as the name of a stage. Here it is an everyday word.
  The list keeps the stage's own forms ("screened", "the screen run") and lets the word through.

## 6. When a drawing stops counting

| What happens | The drawing |
|---|---|
| The item is groomed again, or its questions are asked again | cleared, notes too |
| The maintainer changes an answer or an assumption after it was drawn | approval removed; the item goes to `wireframe`, and the run gets the old drawing, the notes and the new answers |
| Put at a stage before `build` by hand | approval removed, the drawing and the notes kept |
| Sent back to the build by verify, the review, a conflict or the maintainer | kept, approval too |
| Taken out of the factory | cleared with the other records |

An answer can be changed only before the build has started, as today.

## 7. Errors

A failed run is judged as any stage's: a failed attempt, a hold, or a wait for the probe. A
drawing the row has no room for fails the attempt. A `wireframe` record that core refuses
reports by path, as the other records do. Events: `wireframe-drawn` (screens, round),
`wireframe-approved`, `wireframe-change-asked`, `wireframe-dropped` (why). No event holds the
drawing's text or a note.

## 8. Limits stated

- The review reads code. It can see that a button is missing, not that a page looks wrong.
- Whether a change is `small` or `new` is a model's judgement. The review's own `screens` is the
  second look, and a wrong `small` found there makes the pull request the maintainer's.
- A drawing adds no flag of its own (one-way door): the finished change is checked as before.
- An item with questions and a drawing takes two visits.
- The cost of a drawing is not measured.

## Tests

As for the other stages: a fake runner, no real run, the five guards. The isolation test gains a
walk with a drawing: triage says `new`, the item waits, a change is asked, it is drawn again,
approved, built, reviewed with a small departure, and the pull request is the maintainer's. Node
tests hold the page's helpers. Damaged rows go through the card without a raise. The page is seen
in headless Chrome on a temporary project.

# Part 2: the mock page (0.23.0)

The three points below are the approved design. What they leave open is settled in "For Part 2"
under "Settled while planning", and where the two differ the entries there win.

- **Show me a mock page** on the card, and `--mock`. The item goes to `wireframe` for a run that
  returns one HTML page as text (structured result, read-only tools), then back to `decide`.
- The page is stored in the run folder, never on the row, never committed, and never put into the
  editor's own page. The editor serves it in its own tab with a `Content-Security-Policy` of
  `sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:`, so no script runs and
  nothing is fetched. Code refuses a page that holds a script, a form, a frame, a `meta`, `base`
  or `link` element, or a link out.
- The build gets the approved mock as a guide to the look. The drawing stays what was approved,
  and the review compares with the drawing only.

# Settled while planning

Entries 1 to 9 are about where an item goes, 10 to 14 about the record and the config, 15 to 20
about the build and its review, 21 to 30 about what the maintainer sees, 31 about the release.
Those are about Part 1. Entries 57 to 86 are about Part 2 and stand at the end of this section:
32 to 56 were taken by the building of Part 1.
An entry that says "the spec says" corrects the text above.

1. **More places than section 1 names can move an item to `build`.** Section 1 names four.
   `intake._accept` (a triage suggestion accepted) reaches `build` through `place_after_triage`,
   and `questions_next` places an item at once when there is nothing to screen. Both go through
   functions that ask `target`, and `wireframe` joins the stages an accept may lead to. Four
   functions still name `build` and do not ask: `factory_build.back`, `factory_merge.send_back`,
   `factory_merge._apply` (they return an item to a build that ran, section 6) and
   `factory_wireframe.approve`. A test lists these four and fails on a fifth.
2. **Approve does not go through `ready_to_leave`.** That function wants a screened item and a
   confirmation, and an item triage sent straight to a drawing has neither. `approve` checks that
   nothing is open and no review waits, and moves the item itself. It works in every mode of
   questions and writes no `confirmedAt`.
3. **`ready_to_leave` has other readers than the moves.** The digest, `backlog._awaits_continue`,
   the board's `canContinue` and the page's `dxCount` used it or its parts to list what waits for
   Continue. An item with a drawing that waits is not one of them: it is counted as a drawing.
   Continue on it is refused and says to approve the drawing or ask for changes.
4. **An answer changed after the drawing was made.** At `build`, with an approved drawing, the
   item goes to `wireframe` at once. At `decide` it goes there once nothing is open and no review
   waits. This holds with the mode off too, as section 6 reads: the item then waits at
   `wireframe`, and the summary of the action and `factory status` say why. The maintainer
   confirmed this. An item put at
   `build` by hand with a drawing nobody approved stays at `build`.
5. **Answers are refused while a drawing is being made.** The stages in which an answer may be
   given stay `decide` and `build`. The refusal names the stage as "drawing".
6. **"Asked again" happens in two places,** and both clear the drawing: when the questions move
   on to be screened, and when they are placed. "Groomed again" is a groom that ran. A groom that
   is reused clears nothing. After a clearing `round` starts at 1 again.
7. **The approval goes wherever an item is put back before `build`,** which `factory._staged`
   does: `set-stage`, a review's send-back and a done item that is open again. The last two lead
   to a groom, which then clears the rest.
8. **The brief's sections** ("Decisions" and "Assumptions") are written when an item leaves
   `decide` for a drawing, and again at the approval. They stay inside the factory block, so no
   hash moves.
9. **Events, commit lines and summaries named `build` as fixed text.** They now name the stage the
   item went to. For the stage `wireframe` they say "drawing", or that a drawing comes before the
   build.
10. **`store.stage_mode` answers `on` for a config with no such block.** An older config would
    read as switched on. `store.drawings_on` is the one reader of this mode and wants the word
    `on`.
11. **An older plugin refuses the new config block,** also with the mode `off`, because it knows no
    stage of that name. It matters only where a config is saved with the block in it. The release
    notes say so.
12. **Schema version 11 is asked for by exactly what section 3 lists.** `parkedFrom` and an attempt
    count that name `wireframe` do not ask for it. The version of a file is never lowered, as
    today. A triage record remembered from an earlier stay can bring `screens` back, and with it
    version 11, after the mode was switched off.
13. **A drawing the row has no room for.** Core refuses the row, and that is an ordinary failed
    attempt. The steps that make a full row fit drop the drawing with the other records.
14. **Which drawing is current.** An item triaged before the switch has no `screens` and goes on.
    An item put at `wireframe` by hand is drawn again, also when it had a drawing. An item that is
    triaged again as not `new` goes to the build without a drawing.
15. **The note of a send-back is kept beside the drawing** (the maintainer's rule: "if you send a
    pull request back with a note that contradicts the drawing, the build and the reviewer follow
    the note"). The rework record holds the latest return only, so the next return by verify or
    the review would lose it. The record gains one optional key, `wireframe.later`: at most the
    last 5 notes, each `at` and `text` of at most 1000 (`core.SEND_BACK_NOTE_MAX`). It is part of
    version 11.
    - A send-back writes it when the row has an approved drawing, and nothing without one.
    - The build and the review get the texts as `operatorNotes`, oldest first, in place of the
      `operatorNote` of section 5. They win over the drawing, and a later note over an earlier
      one. The rework evidence stays as it is.
    - A lost approval leaves the notes on the record. A redraw gets them among its `notes`, with
      what was asked on the card, in the order of time, and keeps them.
    - Approve clears them: the approval is then the newer word. A new groom or new questions
      clear them with the drawing.
    - A send-back never fails for them. A row with no room is written without the whole list,
      because older notes without the newest would be followed as the last word. The next build
      still has the note as evidence.
    - The card and the command line do not show them.
16. **The review is judged by what its own prepare wrote** (`asksScreens`, and whether the row had
    an approved drawing), not by the config at the end. So a switch of the mode during a run fails
    no review.
17. **The order of the evidence for a build:** unfinished work, blocking findings, real departures
    from the drawing, lines that are not plain, other findings.
18. **The pull request keeps the reason `escalated`** for all of this. Its words become "the review
    asked for a person, could not see all of the change, or found a screen that is not as you
    approved it". A reason of its own would need another schema version and changes no decision.
19. **`screen-changed` is the only outcome that is not always something to look at.** Several
    departures have a sentence of their own that names the first, a real one before a small one.
    The rest are in the full detail of the pull request (`drawingWords`). The limit of ten points
    does not move.
20. **The kept copies of two prompts move.** A project that does not let a build edit its
    instruction files reads one more bullet in `build.md` and `build_full.md`, so those copies can
    no longer be the text of 0.18.1. They move to the folder where the review's copy is.
21. **The page has no second copy of the card's lines.** The server sends every word
    (`drawingAsk`), and the page only draws the boxes. So no test has to tie two versions, as one
    does for the other asks.
22. **The name of the stage.** Where a stage is named to the maintainer, `wireframe` is shown as
    "drawing", through one function on each side. The code's name stays where it is typed
    (`set-stage`) and in the raw event log.
23. **`FACTORY_WORDS` had `screen`.** It now has `screened` and `screen run`. The voice's own list
    changes with it, and that moves the kept copy of the review's prompt.
24. **A drawing's card has the two buttons and no others.** Send back and Remove belong to the card
    of a suggestion, and are still there on the command line. While a question is open or a
    suggestion waits, the drawing is shown with a sentence in place of the buttons.
25. **File names on the command line.** Section 4 gives the command no option for the detail. The
    names are the last lines of what it prints.
26. **`factory drawing` takes `--since`,** as the other actions do.
27. **Telegram says it once per drawing** (by the time it was drawn). If an approval is taken away
    by hand, it is said once more. One that comes in quiet hours is sent when they end. The digest
    counts the drawings that wait.
28. **Damaged values.** `states` and `file` are optional and `beside` means nothing on the first
    part of an area. The card drops what it cannot read, part by part, and raises on nothing.
29. **`factory doctor` names the stage also when it is off,** as "wireframe off", and says no more.
30. **Parts are marked NEW on a changed screen only** (ruled by the maintainer). On a new screen
    every part is new and the tag "New screen" says it, so a mark on each is noise. The card
    marks none there, whatever the record holds, and the prompt tells the run to leave `new`
    false. The build prompt says that on a new screen every part is to be built.
31. **Both editors must be restarted with this release.** An editor of an older version reports a
    file of version 11 as unsupported and cannot open it. The CLI's interface version becomes 1.8.

## For Part 2

57. **The drawing stays what is approved.** No rule that lets an item go to `build` reads the mock
    page: `approved`, `drawing_waits`, `ready_to_leave` and `target` stay as they are in 0.22.0.
    Why: the page is a model's idea of a look, and the review could not compare a change with it.
58. **One stage, two runs.** The item goes to `wireframe`, as the design says, and the stage's one
    handler makes a mock page when the row asks for one and a drawing otherwise. It uses the
    settings of `stages.wireframe` (model, turns, budget, time). Why: a stage of its own would need
    a name, a place in every list of stages and a config block, for a run that differs in its prompt
    and its result only.
59. **The row says which run is meant.** `wireframe.mock` is one optional key with a `state`:
    `asked`, `made` (with the run's name) or `failed`, and the time. `asked` is needed because an
    item that is drawn again also has a drawing on its row at that stage. It lasts until the item is
    back at `decide`.
60. **Schema version 12** is asked for by `wireframe.mock` and by nothing else, in the way version
    11 was added. The first request writes it. A project that never asks for a mock page keeps its
    version.
61. **A mock page that cannot be made gives the drawing back.** The engine parks an item after its
    last failed attempt. A handler may now say what to do instead (`gaveUp`): the item goes to
    `decide` with its drawing and the state `failed`. A shortcut, the other hook the engine has,
    could not do it: with one attempt allowed the item is parked before any shortcut is asked. A
    stop, a hold and an unexplained failure are handled as for every stage. A drawing that cannot be
    made is still parked.
62. **The way back by hand.** While the factory is stopped or held, the item waits at `wireframe`
    and its drawing cannot be answered. `factory set-stage <path> <id> decide` gives the drawing
    back at once. The refusal of an answer and `factory drawing <path> <id>` name it. Putting the
    item at `wireframe` by hand asks for a new drawing, as entry 14 says, so a request that is open
    then is dropped.
63. **Approve and Ask for changes are refused while the page is made,** as answers are while a
    drawing is made (entry 5). Why: an approval would start a build beside a run whose page nobody
    has seen yet, and the operator asked to see it first.
64. **Refused with drawings off.** Nobody would make the page and the item would wait at a stage
    that is off. The refusal says so and nothing moves. When drawings are switched off after the
    request, `factory status` and the Factory tab name the item with its way back, beside the items
    of entry 55.
65. **Refused while there is a page to open.** A page that is gone or failed can be asked for again,
    as often as the operator likes. Why: one press must not pay for the same page twice, and a new
    look is asked for by a change to the drawing.
66. **The mock page belongs to one drawing.** A change asked for, a changed answer and a disputed
    assumption drop it with the approval, because each leads to a new drawing. A new groom and new
    questions clear the whole record. It is not made again by itself. An approval keeps a page that
    was made and drops the news that one failed.
67. **The page is written again by code.** The design says that code refuses a page with a script, a
    form and the like. A list of bad things is never whole, so the check has a list of harmless
    elements and attributes, and it does not keep the model's page: it writes a new one that holds
    only what the lists allow, with every text escaped again. Why: a browser may read an odd page in
    another way than Python's parser does. This way the browser never gets the odd page.
68. **What refuses a page, and what is only left out.** An element that is not on the list, any
    attribute that starts with `on`, an address anywhere but `#...` in a link and a picture inside
    the page, and a style with an unlisted rule or function refuse the page. Any other unlisted
    attribute is left out and the page is kept. Why: a stray `data-id` can do nothing, and a paid
    run must not be lost for it.
69. **Form fields and buttons may be shown,** since the page shows a screen. A `form` element may
    not, as the design says, and a button is always written as `type="button"`. So nothing on the
    page can send anything, also without the policy.
70. **Pictures.** `data:image/` of the types png, jpeg, gif and webp, in an `img` or in a style, and
    inline SVG of plain shapes. No SVG file as a picture, no gradient, filter or `use`: each of
    these can name an address.
71. **A reason never repeats the page.** It names the element from a fixed list, or says that
    something is not on the list. Why: the reason goes to the row, the events and the next run's
    input, and the page is a model's text.
72. **The size: 64 KiB.** The page comes back as one answer, and 64 KiB of HTML is about 20,000
    tokens, which one answer can hold. A build reads the file with one Read, which stops at 25,000
    tokens. It is far below what the engine takes of a result. The prompt asks for less than half of
    it. The result schema has no limit: the CLI enforces one and the run can then end with no
    result.
73. **The page is kept by the run's validation,** in the run's own folder
    (`factory/runs/<run>/mock.html`), not by the step that moves the item, because the editor waits
    on the lock that step holds.
74. **It is kept for about a week, on one computer.** The daily upkeep removes a run's folder after
    7 days, and the folder is git-ignored. So "gone" is an ordinary answer for every reader: the
    card says it and offers to make the page again, the route says one sentence, and the build goes
    on without it. The page is not kept longer for an item that waits: that would need a rule of its
    own for one file, and asking again costs one run.
75. **A name on the row opens nothing by itself.** The row can arrive with a pull. The run's name
    must have the exact shape of a drawing run of this very item, no link is followed on the way,
    and only a regular file within the size is read.
76. **The page is checked again every time it is read,** for the tab and for the build. The file on
    disk is not trusted.
77. **The route takes an item's id and nothing else.** Whatever is wrong (no such item, no page, a
    page that no longer passes) is the same 404 with one sentence. It sends the design's policy with
    `base-uri`, `form-action` and `frame-ancestors` set to `'none'`, which `default-src` does not
    cover, and `nosniff`, `no-referrer` and `no-store`. `no-store` keeps a page that was cleaned up
    from coming back out of the browser's own store.
78. **The card.** While the drawing waits it says what a mock page is and has the button. While the
    page is made the drawing stays readable in the tab, under a heading of its own, and is not
    counted as waiting. A change typed and not sent holds the button back, as it does Approve. The
    link opens the page in a new tab that knows nothing of the editor.
79. **Telegram says once that the page is ready, or that it could not be made.** The drawing's
    message was sent before, so its key gains the time of the mock page. No part of the page is sent
    and there is no button.
80. **The build reads the page as a file.** Prepare writes it into the new copy as
    `.factory/mock.html`, as it does with the patch of an earlier build, and the input names it
    (`mockPage`). Why not in the input itself: the input is indented JSON, and a page in it would be
    one line that the Read tool cuts. It is given only with an approved drawing. The prompt says
    that it is data, that it guides the look only, that its code is never copied, and that the
    drawing wins.
81. **A row names a mock page after a build only when one guided it.** When a build was not given
    the page (it was gone) and does not continue a build that was, the mock is taken off the row.
    Why: the pull request's line must be true.
82. **The reviewer is not given it and is not told of it.** The review compares with the drawing
    only.
83. **The pull request says one line in its full detail,** "A mock page guided the look of this
    build.", and nothing else of it. It is no point to look at and changes no gate.
84. **A result for a request that is gone is a failed attempt.** When the operator takes the item
    back during the run and asks for the other kind of run before the first one ends, the first
    result is refused and counted. It is rare, and counting it is the engine's ordinary rule.
85. **Two copies of the build's prompt move again.** Every project's build reads one more bullet, as
    in entry 20.
86. **Left over from Part 1, repaired in the same release:** a character no file can hold is named
    as a problem of the row and raises nothing; two readers take a damaged row; a refused result is
    said in the handler's own words, without "next raised". Two limits are said in the documents: a
    long change can leave no room for the new drawing on a nearly full row, and an address in the
    product that looks like a folder of a computer is shortened on the card.

# Settled while building

Entries 32 to 50 and 52 to 55 are what the build settled beyond the plan or against it. An entry
that changes a sentence above says which. Entries 51 and 56 list the limits that came with them.
Entries 87 to 98 are about Part 2.

32. **"What happens" follows the drawing.** On the card the actions stand in the order the parts are
    drawn in, and no action is listed for a part that is not drawn.
33. **The note of a drawing nobody is asked about** reads "Nobody approved this drawing, and nothing
    is asked of you about it now." It stands where the two buttons would be when the item is not at
    `decide`.
34. **A text with nothing a reader can see counts as empty.** The card uses the rule the pull
    request's ask has: a letter or a digit that can be seen.
35. **An earlier stage by hand, with drawings off.** The operator puts an item with an unapproved
    drawing back at an earlier stage. When its stages are done it goes on to `build`, because the
    mode is off: both acts are the operator's. A drawing that waits at `decide` still waits with the
    mode off, as section 4 says.
36. **The launcher's commit lines say "drawing" too,** everywhere they name the stage, through
    `asks.stage_name` (`factory._settle` included). Planning entry 9 named the actions only.
37. **The printed commands name their drawing.** The approve and the change command that `factory
    drawing` prints carry `--since`, so one pasted late is refused when the drawing was made again.
38. **The same answer again changes nothing about a drawing.** Same means the option, the text and
    the note alike. A different note is a change. This narrows the second row of section 6 and
    planning entry 4.
39. **An item moved away and back while its drawing is made.** The run's drawing is stored as the
    current one, although an answer changed in between. The approval is still the operator's.
40. **A send-back's note is also kept beside a drawing whose approval was lost,** when the record
    already holds such notes. Else a later build would follow an old note as the last word. This
    widens planning entry 15, which says "nothing without one".
41. **A row with no room for the notes** drops all of them, and the send-back's event says so
    (`notesDropped`). The newest is then only in the evidence of the return.
42. **Build, review and a redraw then read that newest note from the evidence**
    (`operator_notes`), while the latest return is the operator's. So it is lost only at the next
    automatic return. This narrows entry 41.
43. **The review also looks for what was added.** A whole screen the approved drawing does not show
    is a real difference, and so is a part or an action that changes what the user can do. This adds
    to the sentence of section 5 on `real` ("something approved is missing or works differently").
44. **"Nobody approved a drawing of this new screen" is read from the row** wherever a merge or an ask
    is decided (`asks.undrawn`), not only from the record's `undrawn`. A row can arrive with a pull
    and lack that word. This adds to section 5, where `person_merges` alone decides.
45. **The sentence of `undrawn` is another one.** Section 5 has "It adds a screen you have not seen a
    drawing of." That was untrue for a screen that was rearranged, and for a drawing seen but not
    approved. It is now "It has a new or rearranged screen whose drawing you have not approved." For
    the same cause the reason of planning entry 18 ends "or found a screen you have not approved as
    it is".
46. **An old note is not read as the last word.** The fallback of entry 42 skips a send-back that is
    older than the drawing's approval: the approval answered it.
47. **On a drawing only the paths of this computer are cut:** home folders (also behind a volume's
    name, as in `/System/Volumes/Data/Users/` or `/Volumes/<name>/Users/`), this account's own home
    folder wherever it is, temporary roots and the repository's root. A home folder that stands alone
    leaves no account name. An address inside the product and a file of the repository are shown whole,
    because they are part of what the operator approves. This corrects the rule the other texts of
    the board follow, where every absolute path is cut. Section 4 says only that the card cleans what
    is stored.
48. **Approve is refused on the page while an unsent change stands in the box,** so a note is never
    lost silently.
49. **An extra screen on an item with an approved drawing** is caught only when the review lists it in
    `offDrawing`. The record's `undrawn` is for a row with no approved drawing, and code cannot see
    a screen the review missed.
50. **A screen with the main area alone** is drawn without the area's label and its frame: there is
    nothing to tell it apart from.
51. **Limits stated, beside those of section 8.**
    - Entries 35, 39, 41 (as entry 42 narrows it) and 49.
    - An address inside the product that starts with `/home/<word>/` or `/root/` is shortened on
      the card, because it cannot be told from a folder of a computer. So is one that starts with a
      temporary root (`/tmp/`).
    - The drawing prompt and the review prompt of this release have never run for real.
    - Not measured: what a drawing costs, how good the drawings are, and how often a real drawing run
      goes over a limit of its result schema. The CLI enforces such a limit, and the run can then end
      with no result.
    - Telegram's message about a drawing has not been seen on the real service.
52. **An answer nobody asked for is not read.** The prompt and the result schema name `screens` and
    `offDrawing` to every review. The first version refused an answer in a project without drawings,
    so a harmless "none" would have cost a paid review and counted as a failed attempt. Now
    `review_validate` has no problem with a field that was not asked for, whatever it holds, and
    `review_next` keeps nothing of it: no key on the record, none in the event, no `undrawn`, no
    new schema version. Section 5 said it must be left out, and is corrected above.
53. **A long list of differences costs no review.** The result schema of `offDrawing` holds no
    length and no count, because the CLI enforces a limit it is given and the run can then end with
    no result. The prompt names the limits and code keeps them (`_off_kept`): a `what` or a `why`
    that is too long is cut at a word's end with "…", and of more than 12 entries the real ones are
    kept first, in order. Any other error of shape fails the attempt as before.
54. **A drawing leaves room for the answer to it.** It is stored only when at least 2,560 bytes of the
    row's bound stays free after it (`factory_wireframe.ANSWER_ROOM`). Else the run is a failed
    attempt that says the row is too full for the drawing. This narrows planning entry 13. The room
    is enough for an approval and for every change request: a note has at most 500 characters, none
    takes more than four bytes as JSON, and about 60 bytes stand around it.
55. **The Factory tab says why an item waits for a drawing while drawings are off,** with the
    sentence `factory status` prints. The server sends it ready-made
    (`status.drawings.pausedText`, from `factory_wireframe.paused_text`), with `<path>` where the
    command line has the backlog's own path. It is a line of the health area and no alert, so
    Telegram says nothing new.
56. **One more limit: a drawing can be older than an answer.** When an answer is changed on an item
    at decide that has a review card, the approval goes and the item stays, because the card comes
    first. If the operator then clears the card with `factory set-stage <id> decide`, the old drawing
    waits and can be approved, and nothing marks that an answer changed after it was made. Both acts
    are the operator's.

For Part 2:

87. **Whether there is a page is one question.** The request, the card, the route, the build and
    Telegram all ask whether the page can be read and passes the check, never whether a file exists.
    So a file that no longer passes counts as gone, and a new page can be asked for. The plan let
    the request and the card look for the file only, and such a page could be neither opened nor
    asked for again until the clean-up. This adds to planning entries 65 and 76.
88. **Whatever the parser raises, the page "cannot be read".** The check catches every error of
    Python's standard parser. The one of Python 3.9 raises an error the plan had not listed, on some
    input that starts with `<![`.
89. **A control character written as an entity** (`&#12;`) is left out before anything is checked.
    Left out later, it could join two halves of a word the check would have refused.
90. **The check reads a page of any shape in one pass.** Some of the planned patterns took many
    seconds on a page built to slow them down, and the editor waits for the check. A limit stays: on
    Python 3.9 the standard parser itself is slow on tags that do not end, up to about 34 seconds for
    64 KiB. Such a page is refused, so it costs one slow check for each attempt.
91. **The card while drawings are switched off.** The card of an item that waits for its mock page
    then gives the way back, in the sentence of `factory status`, in place of "it comes back when it
    is made". Nobody makes the page, so that promise would be false. This adds to planning entry 64.
92. **An approved drawing's card says nothing of a mock page.** The page was there to help decide, and
    it can no longer be asked for. The build still gets it.
93. **A change typed and refused stays in its box** while the item is away for its mock page, because
    the same drawing comes back. The refusal repeats the text too. It is dropped only when the item
    has no drawing card any more. This adds to planning entry 78.
94. **Telegram says a drawing once, however often it comes back from its mock page,** and says that a
    page is ready only from a computer that has it. A message must be news, and what it names must be
    there to open. This narrows planning entry 79. (Entry 99 says what a computer without the page
    says.)
95. **The route's sentence** is "This mock page cannot be shown. It is gone, or it was made on another
    computer." The plan went on to say that a new one can be asked for beside the drawing. The route
    says its sentence for any item, also where no page can be asked for.
96. **`gaveUp` may not answer "parked".** Such an answer parks the item with the ordinary reason, as
    any other wrong answer does. This adds to planning entry 61.
97. **What the policy does not do.** It keeps scripts, forms and requests off the page, whatever the
    page holds. It does not hold back a plain link to another address that a person presses (tried in
    Chrome). Only the check refuses such a link. So planning entry 69 holds for what the page sends,
    and planning entry 68 is what keeps a link on the page.
98. **Limits stated, beside those of section 8 and entries 51 and 56.**
    - Entry 90's.
    - A page is kept for about a week and on one computer (planning entry 74).
    - The mock page's prompt has never run for real. Nobody has measured what a page costs, how good
      it looks, how often one is refused, or what a build makes of one.
    - Telegram's two new messages have not been seen on the real service.
    - The page was looked at in Chrome only.
99. **A drawing is said also where its page is not.** On a computer that does not have the page,
    Telegram falls back to the drawing's own message, which goes out only when that drawing was not
    said before. At first nothing was said there, so a drawing that came with a pull, or whose page
    was gone before the first message, waited in silence. Entry 94 stays true: "ready" is still said
    only from a computer that has the page.
100. **The card while the factory does not run.** While the factory is stopped, switched off
    (`factory disable`), or held until somebody resumes it, the card of an item that waits for its mock page says that nobody is making it, with
    the command that gives the drawing back. The tab named no way back before. The server picks the
    sentence, and the command line says the same. Drawings switched off (entry 91) comes first. A hold
    that ends by itself keeps the ordinary sentence, because the page may be made soon. So does the
    item's own run that is still going when the factory is switched off: that ends no run, and its
    page is used. (Until 0.23.1 any run did, another item's too.) This adds to planning entry 62.
