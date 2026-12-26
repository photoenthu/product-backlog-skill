# Factory: a drawing to approve before a build that makes a new screen

Date: 2026-12-25. Status: approved by the maintainer (all eight sections). Third part of
sub-project 6 of `2026-12-14-agentic-factory-design.md`. The voice of
`2026-12-25-factory-asks-design.md` ("The voice") binds every text the maintainer reads.

Two releases: **0.22.0** (Part 1: the drawing, the card, the build and its review) and
**0.23.0** (Part 2: the mock page). Part 1 ships without a mock button.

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
6. Off by default in each project. nibmate gets it only at the maintainer's word.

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
    the mode is `on`, else it must be left out.
  - `offDrawing`: a list, at most 12, of `what` (160), `why` (160) and `real` (true or false).
    Required when the row has an approved drawing (an empty list says it matches), else it must
    be left out or empty. `real`: something approved is missing or works differently.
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

Planned, not settled; its own plan settles it.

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

(Filled by the plan.)

# Settled while building

(Filled by the build.)
