# A pull request a person can decide from at a glance: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The review writes a short ask for the pull request it passes, in plain product-manager language; code keeps what is well-formed, fills every gap and every later concern with a ready-made sentence, and shows the result at the top of the pull request in the Factory tab, in `factory prs`, on GitHub and (as a count) in Telegram, with today's detail one step away.

**Architecture:** One new leaf module, `factory_asks.py` (imports `core` and `factory_store` only), owns the words: which concerns are in force for a row, the ready-made sentences, what is kept of a model's ask, and the ask as it is shown (`pull_ask`, `lines`). The review's schema gains the optional field `ask`, its input gains `concerns`, and `review_next` stores what `kept` returns; nothing in the ask can fail a review. `factory_merge.pulls` sends the built ask, and `body` opens with it and folds today's sections below it. No gate, no route, no stage and no run changes.

**Tech Stack:** Python 3 standard library, plain ES5-flavoured JavaScript in one HTML file, git, the `claude` CLI (never started by a test)

**Spec:** `docs/superpowers/specs/2026-12-25-factory-asks-design.md`, its sections up to and including "Part 1" and "Both parts". It is the authority on behaviour. "Settled while planning" at the end of this plan decides what the spec leaves open. Where this plan and the spec differ on anything else, stop and ask the controller. Part 2 of the spec (questions, review cards, alerts) is NOT in this plan.

**Builds on:** 0.19.0 (`main` at `97a3483`). The release this plan makes is 0.20.0.

## Global Constraints

- Work directly on `main` of the clone the controller names. No branches, no pull requests. Never push: the controller pushes.
- Never `git stash`. Never `git add -A`, `git add .` or `git commit -a`. Add and commit by explicit path: `git add -- <paths>` then `git commit -m "<message>" -- <paths>`.
- End every commit message with a `Co-Authored-By:` line that names your own model.
- No test and no command starts a real `claude`, calls the real `launchctl`, reaches the network or runs the real `gh`. Every test module that imports the factory sets `BACKLOG_FACTORY_NO_REAL_RUNS` before the import. A test that ticks or touches a machine-folder file sets `BACKLOG_FACTORY_MACHINE_DIR` to a temporary directory, and one that makes work folders uses `support.temporary_work_dir`.
- A model is started in exactly one place, the one `Popen` in `factory_runner.run`, with its two callers. Nothing in this plan adds another.
- A handler's `next` runs inside `core.write_lock`: no git, no lock, nothing slow there. `factory_asks` runs no git, opens no file and takes no lock anywhere.
- **The ask changes no decision.** `factory_merge.gates`, `would_merge`, `decide`, `_watched`, `review.person_merges`, every route and every stage change are untouched by this plan. A task that finds it must change one of them stops and asks the controller.
- **A bad ask is dropped part by part, never the review.** `review_validate` reports no problem for anything inside `ask`, whatever its shape. Nothing in this plan turns a review that passes today into a failed attempt.
- **`factory_asks` never raises on a row.** A row can arrive with a pull: every function that reads one checks each shape and leaves out what is wrong.
- `factory_asks.py` imports `core` and `factory_store` and nothing else of the factory. `T/new_product_backlog_factory_modules_test.py` imports each module alone: add the new one there.
- Text that reaches a row, an event, the pull request or Telegram is plain (`stages.plain_line_problem`; `factory_asks` uses `store.plain_text`/`store.one_line` and its own check, since it may not import `factory_stages`) and bounded. Pull-request text goes through `factory_merge.safe`, and every line of the text starts with a mark code wrote (`LINE_STARTS`). What the command line prints from the backlog goes through `backlog._shown`. The tab puts text in `textContent`.
- **The voice** (the spec's section of that name) binds every sentence an operator reads that this plan writes: everyday words, no factory word. The factory words are one tuple, `factory_asks.FACTORY_WORDS = ("one-way door", "door", "route", "hands-off", "gate", "hold", "triage", "groom", "screen", "stage", "class ")`, and a test holds every ready-made sentence free of them (case-folded, as whole words where the entry has no space at its end).
- `editor.html`: build DOM with `h()` and `textContent` only, never `innerHTML`; `function () {}`, no arrow functions; two-space indent; a pure helper sits between `// <name>` and `// </name>` and references nothing outside them.
- Python is the only writer of a backlog file. Row writes go through `core.set_factory` inside `core.write_lock`.
- No absolute path that names a home folder, no person's name, no email address of a person and no private repository name in any committed file.
- Docs, comments, prompts and messages: short plain sentences, no em dash, no dash used as punctuation.
- Exact names. The result field and the record key: `ask` (`reviewed.ask`). Its keys: `changed`, `points`, `after`. A point's keys: `about`, `level`, `title`, `text`. Levels: `look`, `know`. The review input's new key: `concerns`. The `pulls` entry's new key: `ask`.
- Limits, all in `S/core.py`: `ASK_CHANGED_MAX` 400, `ASK_TITLE_MAX` 140, `ASK_TEXT_MAX` 300, `ASK_AFTER_MAX` 200, `ASK_POINTS_MAX` 10, `ASK_OWN_MAX` 3, `ASK_AFTERS_MAX` 3. Nothing is cut to fit: a text over its limit is left out.
- Every "replace this text" in this plan was cut from the code at `97a3483`. An earlier task of this plan may since have changed a line a later task names. Where an old text no longer matches for that reason, make the same change to the text as it now stands, keep the earlier task's change, and say so in your report. A count of tests a step expects is the count its writer saw; a different count with no failure is not a failure.
- TDD: write the failing test, see it fail, write the code, see it pass. Before every commit run the task's covering modules and read the result. Never pipe a test run into `tail` before `&&`. The controller runs all four suites after each task:
  `node tests/editor_filters.test.mjs && node tests/editor_prompts.test.mjs && node tests/parse_feature_cell.test.mjs && python3 -m unittest discover -s tests -p "*_test.py"`
- One module is run with `python3 -m unittest discover -s tests -p "<file name>"`, one class of it by adding `-k <ClassName>`.
- Versions change only in Task 8. `backlog.py`'s `__version__` goes from `1.5` to `1.6` in Task 6 (the flag `--full` is added), with `SKILL.md`, `README.md` and `test_version_flag`.

## Paths

Every path below is from the repository's root. `S/` stands for `skills/new-product-backlog/scripts/`, `T/` for `tests/`, `E` for `skills/new-product-backlog/templates/editor.html`.

## How the tasks fit

| # | Task | Makes, for later tasks |
|---|---|---|
| 1 | The record: limits, the shape of `reviewed.ask`, schema version 9 | the `core.ASK_*` constants; `core.ASK_SCHEMA_VERSION`; a row with `reviewed.ask` validates and needs version 9 |
| 2 | `factory_asks.py`: the concerns and the ready-made sentences | `asks.concerns`, `asks.outcomes`, `asks.late`, `asks.always_look`, `asks.ready`, `asks.SENTENCES`, `asks.STANDING`, `asks.FACTORY_WORDS` |
| 3 | `factory_asks.py`: what is kept, what is shown | `asks.kept`, `asks.pull_ask`, `asks.lines` |
| 4 | The review writes the ask | `S/factory_prompts/voice.md`; `stages.VOICE_MARK`; the result field `ask`; the input's `concerns`; `reviewed.ask`; the `reviewed` event's `ask` |
| 5 | The pull request: `pulls` sends the ask, `body` opens with it | `pulls` entries' `ask`; `merge.body(item, cfg)` |
| 6 | The command line and Telegram | `factory prs` and `factory pr --open` print the ask, `--full`; the pull request's Telegram texts and the digest's lines |
| 7 | The tab | `fxAskLines`; the pull-request row shows the ask with the detail below it |
| 8 | The isolation walk, the documents, release 0.20.0 | 0.20.0 |

Writers: A writes Tasks 1 to 3, B Tasks 4 and 5, C Tasks 6 to 8.

## Interfaces between tasks

A task's implementer sees only that task. These are the names every task uses, exactly.

**Task 1, in `S/core.py` and `skills/new-product-backlog/schema/product-backlog.schema.json`**

- `ASK_CHANGED_MAX = 400`, `ASK_TITLE_MAX = 140`, `ASK_TEXT_MAX = 300`, `ASK_AFTER_MAX = 200`, `ASK_POINTS_MAX = 10`, `ASK_OWN_MAX = 3`, `ASK_AFTERS_MAX = 3`.
- `ASK_LEVELS = ("look", "know")`, `ASK_OWN = "own"`.
- `ASK_ABOUT = ("door", "tests-changed", "size", "tried-to-push", "withheld", "instructions", "unreviewed-end", "replayed", "escalated", "not-plain", "unfinished", "own")`: what a stored point's `about` may be.
- `ASK_SCHEMA_VERSION = 9`, added to `SCHEMA_VERSIONS`; `_needs_version_9(factory)` is true when `factory["reviewed"]` holds the key `ask`. Version checks are cut at each version's own index, as for 8.
- `_validate_reviewed` accepts an optional `ask`: an object with at least one of `changed` (a plain line of at most `ASK_CHANGED_MAX`), `points` (a list of 1 to `ASK_POINTS_MAX` objects with exactly `about` in `ASK_ABOUT`, `level` in `ASK_LEVELS`, `title` a plain line of at most `ASK_TITLE_MAX`, and optionally `text` a plain line of at most `ASK_TEXT_MAX`; a `look` has a `text`; at most one point per `about` other than `own`, at most `ASK_OWN_MAX` of `own`) and `after` (a list of 1 to `ASK_AFTERS_MAX` plain lines of at most `ASK_AFTER_MAX`), and no other key. Anything else is a validation problem of the row (core stays strict; the leniency is `asks.kept`'s, before the row is written).
- The JSON schema says the same shape.

**Task 2, in `S/factory_asks.py` (new)**

- `GIVEN = ("door", "tests-changed", "size", "tried-to-push", "withheld", "instructions", "unreviewed-end", "replayed")`: the concerns handed to the review.
- `OUTCOMES = ("escalated", "not-plain", "unfinished")`: the review's own.
- `LATE = ("verify", "review", "tip-moved", "branch-exists", "repo-changed", "base-moved", "checks-failed", "checks-missing", "checks-unknown", "checks-timeout", "taken-over", "refused")`: in the order they have in `core.PR_REASONS`; a test holds the order and that each is in `PR_REASONS`.
- `SETTINGS = ("mode", "route", "class")`.
- `FACTORY_WORDS` as in Global Constraints.
- `concerns(item, cfg, withheld=None) -> list`: `[{"key": <one of GIVEN>, "facts": {...}}]`, the concerns of `GIVEN` true of the row, in `GIVEN`'s order. Pure, never raises. `withheld`: a list of texts the review's prepare found (the row does not hold them yet); with `None` the row's `reviewed.withheld` is read. Facts per key:
  - `door`: `{"name": str, "why": str, "inChange": bool, "instructionEdit": bool}`. `inChange` is true when the build record's `door` is an object. `instructionEdit` is true when the only cause is `build.instructions` being non-empty while `store.instruction_mode(cfg) != "edit"` (then `name` is `""` and `why` names the files). `why` is the door record's `matched` text, or `""`. The record read is the build's when it is an object, else the triage record's.
  - `tests-changed`: `{"files": [at most 5 paths], "more": int, "count": int, "baseTests": "pass" | "fail" | None}`.
  - `size`: `{"files": int | None, "lines": int | None, "binary": int | None, "maxFiles": int, "maxLines": int}`; in force exactly when `factory_merge.gates` would say `size` (the same condition, written again here because this module may not import `factory_merge`; a test in Task 5 holds the two equal on the same rows).
  - `tried-to-push`: `{}`; in force when `build.triedToPush is not False`.
  - `withheld`: `{"what": [texts, at most core.WITHHELD_MAX]}`.
  - `instructions`: `{"files": [{"file", "added", "deleted"}]}`; in force when `build.instructions` is non-empty and the mode is `edit`.
  - `unreviewed-end`: `{}`; in force when `build.method == "full"` and `build.reviewedLast is False`.
  - `replayed`: `{}`; in force when `build.replayed is True`.
- `outcomes(reviewed) -> list`: the keys of `OUTCOMES` true of a reviewed record or of a review result (same keys): `escalated` when `verdict == "escalate"`, `not-plain` when `notPlain` is a non-empty list, `unfinished` when `unfinished` is a non-empty list. Never raises.
- `late(pr) -> list`: the reasons of `pr["why"]` that are in `LATE`, in `LATE`'s order. Never raises.
- `always_look(key, facts) -> bool`: true for every key of `LATE`, for `withheld`, `escalated`, `not-plain`, `unfinished`, `tried-to-push`, for `door` when `facts["inChange"]` or `facts["instructionEdit"]`, for `tests-changed` when `facts["baseTests"] != "pass"`.
- `SENTENCES`: the spec's table of ready-made sentences as data. `STANDING`: `{"mode": ..., "route": ..., "class": ...}`, the spec's three sentences exactly. `AFTER_NOTES`: the doc-notes line.
- `ready(key, facts, verb) -> dict`: `{"about": key, "level": "look" | "know", "title": str, "text": str, "by": "code"}` for any key of `GIVEN`, `OUTCOMES` or `LATE`; `text` is `""` where the table has none. `verb` is `"merge"` or `"push"`. The level is `"look"` exactly when `always_look(key, facts)` or the table's default says so. For a key it does not know: `{"about": key, "level": "look", "title": "Something about this pull request needs a look.", "text": "", "by": "code"}`. Facts for the late and outcome keys are those of `facts_for` below.
- `facts_for(key, item, cfg) -> dict`: the facts of an `OUTCOMES` or `LATE` key, read from the row: `checks-failed` `{"names": [at most 3 check names, each one line of at most 50 characters], "more": int, "verified": bool}`; `escalated` `{"reason": str}` (the reviewed record's reason, at most 300 characters, whole words, ending "..." when cut); `not-plain` `{"file": str, "count": int}`; `unfinished` `{"first": str}`; every other key `{}`.

**Task 3, in `S/factory_asks.py`**

- `kept(ask, keys) -> tuple`: `(kept_ask_or_None, dropped)`. `keys` is the collection of concern keys a point may be about (the caller adds nothing for `own`: `own` is always allowed). The rules are the spec's "Kept, never refused". `dropped` counts every part left out (`changed`, each point, each `after` line); an `ask` that is not an object counts 1. The kept ask satisfies Task 1's shape exactly, so `core` accepts it.
- `pull_ask(item, cfg) -> dict`: the spec's "What is shown", with exactly the keys `verb`, `changed`, `changedBy`, `look`, `know`, `after`, `standing`, `detail`. A point is `{"about", "title", "text", "by"}` (`text` may be `""`). `verb` is `"push"` when the row's `pr.state` is `"local"` or there is no `pr` record, else `"merge"`. Pure, never raises.
- `lines(ask) -> list`: the ask as `[kind, text]` pairs (lists of two strings, so the JSON form equals the tab's), in display order. Kinds and texts:
  - `["changed", <changed>]`
  - `["head", "Before you merge, look at 2 things"]` (`"1 thing"` for one; `push` for the verb `push`), then for each look point `["point", "1. <title>"]` and, when it has a text, `["more", <text>]`
  - `["head", "Good to know, no action needed"]`, then for each know point `["know", "<title>"]` or `["know", "<title> <text>"]`
  - `["head", "After merging"]`, then `["after", <line>]` each
  - `["standing", <sentence>]` when `standing` is set
  - `["detail", "Full detail: 4 choices, 1 decision, 3 assumptions, 2 left out"]`: only the parts whose count is above 0, singular for 1 (`choice`, `decision`, `assumption`; `left out` does not change); no line when all four are 0.
  A section with nothing in it has no head. Never raises on an `ask` of a wrong shape (returns what it can; `[]` for a non-object).
- `look_count(ask) -> int`: `len(ask["look"])` for a well-formed ask, else 0.

**Task 4, in `S/factory_review.py`, `S/factory_stages.py`, `S/factory_prompts/`**

- `S/factory_prompts/voice.md`: the shared voice text. `stages.VOICE_MARK = "{voice}"`: a line of a prompt that is exactly this is replaced by the lines of `voice.md` by `stages.filled`, in every mode; a prompt may hold it at most once; a prompt without it is unchanged.
- `REVIEW_SCHEMA["properties"]["ask"]`: the spec's shape and no limit, not in `required`: an object with the string `changed`, the array `points` of objects with the strings `about`, `level`, `title`, `text`, and the array `after` of strings; no `required`, `enum`, `maxLength`, `minLength`, `maxItems`, `minItems` or `additionalProperties` anywhere inside it. The prompt names the values and the limits; `asks.kept` enforces them. Measured on 2026-12-25: the CLI refuses a structured result that breaks a limit of the schema, and the run can end with no result.
- `review_input`'s payload gains `"concerns": asks.concerns(item, cfg, withheld=facts["withheld"])`.
- `review_validate` returns no problem for `ask`, whatever it is.
- `review_next`: for a `pass` or an `escalate`, `kept, dropped = asks.kept(result.get("ask"), keys)` with `keys` the keys of `asks.concerns(view, cfg)` (the item with the new reviewed record, so `withheld` is read from it) plus `asks.outcomes(record)`; `record["ask"] = kept` when `kept` is not `None`; the `reviewed` event gains `"ask": {"points": <kept points>, "dropped": dropped}` when the result holds the key `ask`. A `changes` stores no `ask` and the event has none.
- The review fixture `T/fixtures/prompts_0_18_1/review.md` is replaced as "Settled while planning" item 6 says.

**Task 5, in `S/factory_merge.py`**

- `pulls(data, cfg)`: every entry gains `"ask": asks.pull_ask(row, cfg)`. No other key changes.
- `body(item, cfg) -> str` (the new second parameter is required; `push_and_open` passes its `cfg`): the spec's "GitHub" text. `LINE_STARTS` gains `"**What changed:** "`, `"<details>"`, `"<summary>"`, `"</details>"` and the numbered start (the test accepts a line that matches `^\d+\. \*\*`).
- `DETAIL_0_19_0` in `T/new_product_backlog_factory_merge_test.py` replaces `BODY_0_18_1`: the text inside the fold for the same row equals what `body` returned in 0.19.0, minus its last line ("Built by the backlog factory from ..."), which stays outside the fold.

**Task 6, in `S/backlog.py` and `S/factory_notify.py`**

- `factory prs <path> [--full]` and `factory pr <path> <id> --open`: under a pull request's first line, the lines of `asks.lines(pull["ask"])`, indented as "Settled while planning" item 9 says. Without `--full` the note lines of `_pull_notes` are not printed; with it they follow, and after them one line `why the factory does not merge it: <today's joined words>` when there are reasons.
- `factory_notify._pr_alert` and the digest say the spec's Telegram sentences, from `asks.look_count(pull["ask"])`; the check-failed alert says `asks.ready("checks-failed", asks_facts, "merge")["title"]`, where the facts come from the pull entry (`pulls` sends `ask`, whose first look point about `checks-failed` holds the title: use that point's title, and the ready-made title with no names when it is absent).

**Task 7, in `E` and `T/editor_prompts.test.mjs`**

- `fxAskLines(ask)`: between `// <fxAskLines>` and `// </fxAskLines>`, returns the same `[kind, text]` pairs as `asks.lines` for the same ask. A Python test runs both on the same cases and compares them.
- `fxPullRows` rows carry `ask` (the pairs) and `detail` (today's note lines and reasons); `fxPullRowEl` shows the ask, then one closed `details` element holding the detail.

## What a task may not assume

- The review's own facts file and its `withheld` list exist only in the review's run folder; `asks` never reads them (the caller passes `withheld`).
- `pulls` runs on every status request of the tab: `pull_ask` must be cheap (no git, no file).
- A row reviewed before this release has no `reviewed.ask`; every function gives a complete ask for it from the ready-made sentences.

---

### Task 1: The record: limits, the shape of `reviewed.ask`, schema version 9

**Files:**
- Modify: `S/core.py` (the imports, line 11 to 16; the version constants, lines 34 to 38; the limits after `NOT_PLAIN_WHY_MAX`, line 191; three functions before `_validate_reviewed`, line 981; `_validate_reviewed`; a new `_needs_version_9` after `_needs_version_8`, line 1125; `validate`, line 1137; `set_factory`, line 1353)
- Modify: `skills/new-product-backlog/schema/product-backlog.schema.json` (`schemaVersion`, line 9; the `reviewed` record's properties, after `notPlain`, line 400)
- Test: `T/new_product_backlog_factory_row_test.py`, `T/new_product_backlog_core_test.py`, `T/new_product_backlog_schema_test.py`

**Interfaces:**
- Consumes: nothing from this plan.
- Produces, all in `core`:
  - `ASK_CHANGED_MAX = 400`, `ASK_TITLE_MAX = 140`, `ASK_TEXT_MAX = 300`, `ASK_AFTER_MAX = 200`, `ASK_POINTS_MAX = 10`, `ASK_OWN_MAX = 3`, `ASK_AFTERS_MAX = 3`; `ASK_LEVELS = ("look", "know")`; `ASK_OWN = "own"`; `ASK_ABOUT`, the eleven concerns a review can write about and `own`.
  - `ASK_SCHEMA_VERSION = 9`; `SCHEMA_VERSIONS == (1, 2, 3, 4, 5, 6, 7, 8, 9)`; `_needs_version_9(factory)`.
  - `is_plain_line(text, most) -> bool`: one plain line of 1 to `most` characters, not blank. Task 3's `factory_asks._plain` calls it, so what is kept is what core accepts.
  - The reviewed record's optional `ask`: an object with at least one of `changed` (a plain line of at most `ASK_CHANGED_MAX`), `points` (1 to `ASK_POINTS_MAX` objects of `about`, `level`, `title` and an optional `text`, which a `look` must have; one point per concern, at most `ASK_OWN_MAX` about `own`) and `after` (1 to `ASK_AFTERS_MAX` plain lines).
  - The sentences: `schemaVersion: must be 9 when a reviewed record has ask`, and for an unknown version `schemaVersion: must be 1, 2, 3, 4, 5, 6, 7, 8 or 9`.

**What this does and why.** Task 4 stores on the reviewed record what the review wrote for the person who merges. A plugin older than 0.20.0 does not know the key and would report a damaged file ("unknown field(s): ask"). Carrying it moves the file to schema version 9, so the older plugin's first sentence is about the version: upgrade, not repair. This follows version 8 (`INSTRUCTIONS_SCHEMA_VERSION`, `_needs_version_8`) step for step. Core is strict on purpose: a row of a wrong shape is refused. The leniency towards a model is `factory_asks.kept`'s (Task 3), before the row is written.

**What must not change.** Versions 1 to 8 and what each asks: `validate` cuts `SCHEMA_VERSIONS` at each version's own index, so the new check adds its own slice and leaves the others as they are (a test walks them). A version is never lowered. A review that stored no ask leaves the file at the version it had. `ask` is a key inside the `reviewed` record, not a record key: it goes into none of `FACTORY_RECORD_KEYS`, `EXECUTION_RECORD_KEYS` and `METHOD_BUILD_KEYS`, and it is cleared with its record wherever `reviewed` is cleared today. Core does not tie `ask` to the verdict.

The documents that list the versions (`CLAUDE.md`, `SKILL.md`) are Task 8's. Do not change them here.

- [ ] **Step 1: Write the failing tests.**

In `T/new_product_backlog_factory_row_test.py`, in `test_unknown_version_is_a_problem`, replace

```python
        for version in (0, 9, "5", None):
```

with

```python
        for version in (0, 10, "5", None):
```

and in the same test replace

```python
        for version in (3, 4, 5, 6, 7, 8):
            self.assertEqual(core.validate({
```

with

```python
        for version in (3, 4, 5, 6, 7, 8, 9):
            self.assertEqual(core.validate({
```

In the whole file, replace all three occurrences of

```text
must be 1, 2, 3, 4, 5, 6, 7 or 8
```

with

```text
must be 1, 2, 3, 4, 5, 6, 7, 8 or 9
```

and all three occurrences of

```python
self.assertEqual(core.SCHEMA_VERSIONS, (1, 2, 3, 4, 5, 6, 7, 8))
```

with

```python
self.assertEqual(core.SCHEMA_VERSIONS, (1, 2, 3, 4, 5, 6, 7, 8, 9))
```

In `InstructionRecordsTest.test_a_reader_that_does_not_know_a_version_says_so_first`, version 9 is now known. Replace

```python
        data = self.set(build=dict(BUILD, instructions=INSTRUCTIONS))
        data["schemaVersion"] = 9
```

with

```python
        data = self.set(build=dict(BUILD, instructions=INSTRUCTIONS))
        data["schemaVersion"] = 10
```

At the end of the file, directly before `if __name__ == "__main__":`, add the following. It uses the file's own fixtures (`F`, `BUILD`, `REVIEWED`, `PR`, `METHOD`, `INSTRUCTIONS`, `NOT_PLAIN`, `NEEDS_5`, `NEEDS_8`) and `DecisionRecordsTest.set` and `.refused`, as `InstructionRecordsTest` does: `set(**records)` puts a factory object with those records on item BL-001 through `core.set_factory` and returns the data; `refused(key, value)` returns the text of the `BacklogError`.

```python
ASK = {"changed": "The history page has an Export button.",
       "points": [{"about": "door", "level": "look", "title": "It changes a saved format.",
                   "text": "Old files still open. Try one before you merge."},
                  {"about": "size", "level": "know", "title": "It is a large change."},
                  {"about": "own", "level": "know", "title": "The button is also on the phone.",
                   "text": "Nobody asked for that."}],
       "after": ["Tell the two users who asked for it."]}
NEEDS_9 = "schemaVersion: must be 9 when a reviewed record has ask"


class AskRecordTest(unittest.TestCase):
    """reviewed.ask, what the review wrote for the person who merges, needs
    schema version 9: a plugin older than 0.20.0 does not know the key, and
    must report an unsupported version, not a damaged file."""
    set = DecisionRecordsTest.set
    refused = DecisionRecordsTest.refused

    def said(self, ask):
        return self.refused("reviewed", dict(REVIEWED, ask=ask))

    def test_the_version_and_the_limits(self):
        self.assertEqual(core.ASK_SCHEMA_VERSION, 9)
        self.assertEqual(core.SCHEMA_VERSIONS, (1, 2, 3, 4, 5, 6, 7, 8, 9))
        self.assertEqual(core.INSTRUCTIONS_SCHEMA_VERSION, 8)       # 0.19.0's stays
        self.assertEqual((core.ASK_CHANGED_MAX, core.ASK_TITLE_MAX, core.ASK_TEXT_MAX,
                          core.ASK_AFTER_MAX, core.ASK_POINTS_MAX, core.ASK_OWN_MAX,
                          core.ASK_AFTERS_MAX), (400, 140, 300, 200, 10, 3, 3))
        self.assertEqual(core.ASK_LEVELS, ("look", "know"))
        self.assertEqual(core.ASK_OWN, "own")
        self.assertEqual(core.ASK_ABOUT,
                         ("door", "tests-changed", "size", "tried-to-push", "withheld",
                          "instructions", "unreviewed-end", "replayed", "escalated",
                          "not-plain", "unfinished", "own"))
        self.assertNotIn("ask", core.FACTORY_RECORD_KEYS)   # not a record of its own

    def test_an_ask_moves_the_file_to_version_9(self):
        for ask in (ASK, *({key: value} for key, value in ASK.items())):
            with self.subTest(keys=sorted(ask)):
                data = self.set(reviewed=dict(REVIEWED, ask=ask))
                self.assertEqual(data["schemaVersion"], 9)
                self.assertEqual(core.validate(data), [])
                for older in (1, 2, 3, 4, 5, 6, 7, 8):
                    data["schemaVersion"] = older
                    self.assertEqual(core.validate(data).count(NEEDS_9), 1, older)
        # Beside everything the older versions ask for: 9, the highest.
        data = self.set(build=dict(BUILD, instructions=INSTRUCTIONS, **METHOD),
                        reviewed=dict(REVIEWED, notPlain=NOT_PLAIN, ask=ASK),
                        pr=dict(PR, why=["checks-failed"]))
        self.assertEqual(data["schemaVersion"], 9)
        self.assertEqual(core.validate(data), [])

    def test_without_an_ask_nothing_moves(self):
        self.assertEqual(self.set(reviewed=dict(REVIEWED))["schemaVersion"], 5)
        self.assertEqual(self.set(reviewed=dict(REVIEWED, notPlain=NOT_PLAIN))["schemaVersion"],
                         8)

    def test_a_version_is_never_lowered(self):
        data = self.set(reviewed=dict(REVIEWED, ask=ASK))
        core.set_factory(data, "BL-001", dict(F, reviewed=dict(REVIEWED)))
        self.assertEqual(data["schemaVersion"], 9)
        core.set_factory(data, "BL-001", None)
        self.assertEqual(data["schemaVersion"], 9)
        self.assertEqual(core.validate(data), [])

    def test_the_older_versions_ask_for_what_they_asked_before(self):
        edited = self.set(build=dict(BUILD, instructions=INSTRUCTIONS))     # needs 8, no more
        for version, wanted in ((7, [NEEDS_8]), (8, []), (9, [])):
            with self.subTest(needs=8, version=version):
                edited["schemaVersion"] = version
                self.assertEqual(core.validate(edited), wanted)
        asked = self.set(reviewed=dict(REVIEWED, ask=ASK))                  # needs 9
        for version, wanted in ((4, [NEEDS_5, NEEDS_9]), (5, [NEEDS_9]), (8, [NEEDS_9]),
                                (9, [])):
            with self.subTest(needs=9, version=version):
                asked["schemaVersion"] = version
                self.assertEqual(core.validate(asked), wanted)

    def test_an_ask_beside_changes_is_accepted(self):
        # The review stage stores none there; core does not tie the two (a row can be pulled).
        self.assertEqual(REVIEWED["verdict"], "changes")
        self.assertEqual(core.validate(self.set(reviewed=dict(REVIEWED, ask=ASK))), [])

    def test_limits_are_inclusive(self):
        points = [{"about": about, "level": "look", "title": "t" * 140, "text": "x" * 300}
                  for about in core.ASK_ABOUT[:7] + ("own",) * 3]
        most = {"changed": "c" * 400, "points": points, "after": ["a" * 200] * 3}
        self.assertEqual(len(points), 10)
        self.assertEqual(core.validate(self.set(reviewed=dict(REVIEWED, ask=most))), [])

    def test_bad_asks_are_refused(self):
        look, know, own = ASK["points"]
        bad = [None, [], "x", {}, dict(ASK, extra=1),
               {"changed": ""}, {"changed": "  "}, {"changed": "c" * 401}, {"changed": 5},
               {"changed": "two\nlines"}, {"changed": "a\u202eb"}, {"changed": "a\ud800b"},
               {"changed": "```"}, {"changed": None},
               {"points": []}, {"points": {}}, {"points": ["x"]}, {"points": [look, look]},
               {"points": [own] * 4}, {"points": [dict(look, extra=1)]},
               {"points": [dict(look, about=a) for a in core.ASK_ABOUT[:8]] + [own] * 3},
               {"points": [dict(look, about="mode")]}, {"points": [dict(look, about=["door"])]},
               {"points": [dict(look, about="base-moved")]},
               {"points": [dict(look, level="blocker")]}, {"points": [dict(look, level=None)]},
               {"points": [dict(look, title="")]}, {"points": [dict(look, title="t" * 141)]},
               {"points": [dict(look, text="")]}, {"points": [dict(look, text="x" * 301)]},
               {"points": [{k: v for k, v in look.items() if k != "text"}]},
               {"points": [{k: v for k, v in know.items() if k != "title"}]},
               {"after": []}, {"after": "x"}, {"after": ["a"] * 4}, {"after": ["a" * 201]},
               {"after": [""]}, {"after": [7]}]
        for ask in bad:
            with self.subTest(ask=repr(ask)[:70]):
                text = self.said(ask)
                self.assertIn("factory.reviewed.ask", text)
                self.assertNotIn(NEEDS_9, text)     # refused for itself, at the version asked

    def test_the_exact_sentences(self):
        look, _know, own = ASK["points"]
        self.assertIn("reviewed.ask: must have at least one of changed, points, after",
                      self.said({}))
        self.assertIn("reviewed.ask.changed: must be a plain line of 1 to 400 characters",
                      self.said({"changed": "a\tb"}))
        self.assertIn("reviewed.ask.points: must be a list of 1 to 10", self.said({"points": []}))
        self.assertIn("reviewed.ask.points: must not hold two points about one concern",
                      self.said({"points": [look, look]}))
        self.assertIn("reviewed.ask.points: must hold at most 3 points about own",
                      self.said({"points": [own] * 4}))
        self.assertIn("reviewed.ask.points[0].text: is required when the level is look",
                      self.said({"points": [{"about": "own", "level": "look", "title": "T."}]}))
        self.assertIn("reviewed.ask.after[1]: must be a plain line of 1 to 200 characters",
                      self.said({"after": ["a", ""]}))

    def test_a_plain_line(self):
        for good in ("a", "x" * 9, "caf\u00e9", "a\u200db", " a "):
            self.assertTrue(core.is_plain_line(good, 9), repr(good))
        for bad in ("", "   ", "x" * 10, "a\nb", "a\tb", "a\x1bb", "a\x85b", "a\u2028b",
                    "a\u2029b", "a\ufeffb", "a\u202eb", "a\ud800b", "a```b", None, 5, ["a"]):
            self.assertFalse(core.is_plain_line(bad, 9), repr(bad))
```

In `T/new_product_backlog_core_test.py`, in `ValidateShapeTest.test_bad_schema_version`, replace

```python
        problems = core.validate({"schemaVersion": 9, "items": []})
        self.assertIn("schemaVersion: must be 1, 2, 3, 4, 5, 6, 7 or 8", problems)
```

with

```python
        problems = core.validate({"schemaVersion": 10, "items": []})
        self.assertIn("schemaVersion: must be 1, 2, 3, 4, 5, 6, 7, 8 or 9", problems)
```

In `T/new_product_backlog_schema_test.py`, in `test_instruction_records_match_core`, version 8 is no longer the last. Replace

```python
        self.assertEqual(SCHEMA["properties"]["schemaVersion"]["enum"][-1],
                         core.INSTRUCTIONS_SCHEMA_VERSION)
```

with

```python
        self.assertIn(core.INSTRUCTIONS_SCHEMA_VERSION,
                      SCHEMA["properties"]["schemaVersion"]["enum"])
```

In `test_execution_records_match_core`, replace

```python
                          "findings", "withheld", "unfinished", "notPlain"})
```

with

```python
                          "findings", "withheld", "unfinished", "notPlain", "ask"})
```

Directly before `    def test_decision_records_match_core(self):`, add

```python
    def test_the_ask_matches_core(self):
        reviewed = ITEM["properties"]["factory"]["properties"]["reviewed"]
        line = lambda most: {"type": "string", "minLength": 1, "maxLength": most}  # noqa: E731
        self.assertEqual(reviewed["properties"]["ask"], {
            "type": "object", "additionalProperties": False, "minProperties": 1,
            "properties": {
                "changed": line(core.ASK_CHANGED_MAX),
                "points": {
                    "type": "array", "minItems": 1, "maxItems": core.ASK_POINTS_MAX,
                    "items": {
                        "type": "object", "additionalProperties": False,
                        "required": ["about", "level", "title"],
                        "if": {"properties": {"level": {"const": "look"}}},
                        "then": {"required": ["text"]},
                        "properties": {
                            "about": {"type": "string", "enum": list(core.ASK_ABOUT)},
                            "level": {"type": "string", "enum": list(core.ASK_LEVELS)},
                            "title": line(core.ASK_TITLE_MAX),
                            "text": line(core.ASK_TEXT_MAX)}}},
                "after": {"type": "array", "minItems": 1, "maxItems": core.ASK_AFTERS_MAX,
                          "items": line(core.ASK_AFTER_MAX)}}})
        self.assertNotIn("ask", reviewed["required"])
        self.assertEqual(SCHEMA["properties"]["schemaVersion"]["enum"][-1],
                         core.ASK_SCHEMA_VERSION)
```

- [ ] **Step 2: Run them and see them fail.** Run each and read each result:

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_row_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_core_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_schema_test.py"
```

Expected on today's code: `FAILED` three times. The row module: `AttributeError: module 'core' has no attribute 'ASK_SCHEMA_VERSION'` (and `is_plain_line`), `(1, 2, 3, 4, 5, 6, 7, 8) != (1, 2, 3, 4, 5, 6, 7, 8, 9)`, and in the tests that store an ask a `BacklogError` that ends `item[0].factory.reviewed: unknown field(s): ask`: today a reviewed record with the key is the damaged file an older plugin would report. The core module: one failure, the version sentence. The schema module: `KeyError: 'ask'` and one set that differs by `'ask'`.

- [ ] **Step 3: The constants.** In `S/core.py`, replace

```python
import re
from contextlib import contextmanager
```

with

```python
import re
import unicodedata
from contextlib import contextmanager
```

Replace

```python
                                   # a reviewed record `notPlain`, keys 0.18.1 does not know
SCHEMA_VERSIONS = (SCHEMA_VERSION, FACTORY_SCHEMA_VERSION, FRONT_HALF_SCHEMA_VERSION,
                   DECISIONS_SCHEMA_VERSION, EXECUTION_SCHEMA_VERSION, METHOD_SCHEMA_VERSION,
                   CHECKS_FAILED_SCHEMA_VERSION, INSTRUCTIONS_SCHEMA_VERSION)
```

with

```python
                                   # a reviewed record `notPlain`, keys 0.18.1 does not know
ASK_SCHEMA_VERSION = 9         # required once a reviewed record carries `ask`, a key 0.19.0
                               # does not know
SCHEMA_VERSIONS = (SCHEMA_VERSION, FACTORY_SCHEMA_VERSION, FRONT_HALF_SCHEMA_VERSION,
                   DECISIONS_SCHEMA_VERSION, EXECUTION_SCHEMA_VERSION, METHOD_SCHEMA_VERSION,
                   CHECKS_FAILED_SCHEMA_VERSION, INSTRUCTIONS_SCHEMA_VERSION,
                   ASK_SCHEMA_VERSION)
```

After the line `NOT_PLAIN_WHY_MAX = 300`, add

```python
# What a review writes for the person who merges its pull request (0.20.0):
# reviewed.ask, {changed, points, after}, each optional and at least one
# there. factory_asks owns the words and keeps only what fits these limits;
# nothing is cut to fit.
ASK_CHANGED_MAX = 400          # ask.changed: what the change does
ASK_TITLE_MAX = 140            # a point's title
ASK_TEXT_MAX = 300             # a point's text
ASK_AFTER_MAX = 200            # one line of ask.after: what is left to do after merging
ASK_POINTS_MAX = 10
ASK_OWN_MAX = 3                # points about `own`: what no concern covers
ASK_AFTERS_MAX = 3
ASK_LEVELS = ("look", "know")
ASK_OWN = "own"
# What a point may be about: the concerns the review is told of, its own
# three outcomes, and `own` (factory_asks.GIVEN and OUTCOMES; a test ties them).
ASK_ABOUT = ("door", "tests-changed", "size", "tried-to-push", "withheld", "instructions",
             "unreviewed-end", "replayed", "escalated", "not-plain", "unfinished", ASK_OWN)
```

- [ ] **Step 4: The shape.** In `S/core.py`, directly before `def _validate_reviewed(reviewed, p: str) -> list[str]:`, add

```python
def is_plain_line(text, most: int) -> bool:
    """Whether `text` is one plain line of 1 to `most` characters, blank not
    counted as one: no control character or line break, no format character
    but the two joiners real scripts need, no lone surrogate, no code fence.
    What factory_stages.plain_line_problem accepts, written here because
    core imports no factory module; a test keeps the two equal."""
    if not (isinstance(text, str) and text.strip() and len(text) <= most) or "```" in text:
        return False
    return not any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp", "Cs")
                   and c not in ("\u200c", "\u200d") for c in text)


def _validate_point(point, p: str) -> list[str]:
    """One point of a review's ask: what it is about, whether it needs a look
    or is only good to know, a title, and a text a `look` must have."""
    problems = _object_problems(point, p, ("about", "level", "title"), ("text",))
    if problems:
        return problems
    if point["about"] not in ASK_ABOUT:
        problems.append(f"{p}.about: must be one of {', '.join(ASK_ABOUT)}")
    if point["level"] not in ASK_LEVELS:
        problems.append(f"{p}.level: must be one of {', '.join(ASK_LEVELS)}")
    for key, most in (("title", ASK_TITLE_MAX), ("text", ASK_TEXT_MAX)):
        if key in point and not is_plain_line(point[key], most):
            problems.append(f"{p}.{key}: must be a plain line of 1 to {most} characters")
    if point["level"] == "look" and "text" not in point:
        problems.append(f"{p}.text: is required when the level is look")
    return problems


def _validate_ask(ask, p: str) -> list[str]:
    """What the review wrote for the person who merges: `changed`, `points`
    and `after`, at least one of them. Strict: factory_asks.kept leaves out
    what is not well-formed before the row is written."""
    problems = _object_problems(ask, p, (), ("changed", "points", "after"))
    if problems:
        return problems
    if not ask:
        return [f"{p}: must have at least one of changed, points, after"]
    if "changed" in ask and not is_plain_line(ask["changed"], ASK_CHANGED_MAX):
        problems.append(f"{p}.changed: must be a plain line of 1 to {ASK_CHANGED_MAX} "
                        "characters")
    if "points" in ask:
        q = f"{p}.points"
        found = _some(ask["points"], q, ASK_POINTS_MAX, _validate_point)
        if not found:
            abouts = [point["about"] for point in ask["points"]]
            named = [about for about in abouts if about != ASK_OWN]
            if len(set(named)) != len(named):
                found.append(f"{q}: must not hold two points about one concern")
            if len(abouts) - len(named) > ASK_OWN_MAX:
                found.append(f"{q}: must hold at most {ASK_OWN_MAX} points about {ASK_OWN}")
        problems.extend(found)
    if "after" in ask:
        problems.extend(_some(ask["after"], f"{p}.after", ASK_AFTERS_MAX, lambda line, q: (
            [] if is_plain_line(line, ASK_AFTER_MAX)
            else [f"{q}: must be a plain line of 1 to {ASK_AFTER_MAX} characters"])))
    return problems
```

The two rules about the whole list run only when every point is sound (`if not found`), so each `about` is a string by then.

In `_validate_reviewed`, replace

```python
                                 "notPlain"))
    if problems:
```

with

```python
                                 "notPlain", "ask"))
    if problems:
```

and replace the function's last lines

```python
        problems.extend(_some(reviewed["notPlain"], f"{p}.notPlain", NOT_PLAIN_MAX,
                              _not_plain_entry))
    return problems
```

with

```python
        problems.extend(_some(reviewed["notPlain"], f"{p}.notPlain", NOT_PLAIN_MAX,
                              _not_plain_entry))
    if "ask" in reviewed:
        problems.extend(_validate_ask(reviewed["ask"], f"{p}.ask"))
    return problems
```

- [ ] **Step 5: The version.** In `S/core.py`, directly before `def validate(data: object) -> list[str]:` (after `_needs_version_8`), add

```python
def _needs_version_9(factory) -> bool:
    """A factory object that only schema version 9 can hold: its reviewed
    record carries `ask`. A plugin older than 0.20.0 does not know the key,
    so it must be told the version is one it does not support, not that the
    file is damaged."""
    reviewed = factory.get("reviewed") if isinstance(factory, dict) else None
    return isinstance(reviewed, dict) and "ask" in reviewed
```

In `validate`, replace

```text
must be 1, 2, 3, 4, 5, 6, 7 or 8")
```

with

```text
must be 1, 2, 3, 4, 5, 6, 7, 8 or 9")
```

and replace

```python
        problems.append("schemaVersion: must be 8 when a build record has instructions or a "
                        "reviewed record has notPlain")
```

with

```python
        problems.append("schemaVersion: must be 8 when a build record has instructions or a "
                        "reviewed record has notPlain")
    if version in SCHEMA_VERSIONS[:SCHEMA_VERSIONS.index(ASK_SCHEMA_VERSION)] and any(
            isinstance(it, dict) and _needs_version_9(it.get("factory")) for it in items):
        problems.append("schemaVersion: must be 9 when a reviewed record has ask")
```

In `set_factory`, replace the end of the docstring

```python
    `conflicts`, 7 if its pull request record's `why` holds checks-failed, or
    8 if its build record carries `instructions` or its reviewed record
    `notPlain`. A version is never lowered. Raises (leaving `data` untouched)
    if the result would be invalid. Returns the item."""
```

with

```python
    `conflicts`, 7 if its pull request record's `why` holds checks-failed, 8
    if its build record carries `instructions` or its reviewed record
    `notPlain`, or 9 if its reviewed record carries `ask`. A version is never
    lowered. Raises (leaving `data` untouched) if the result would be
    invalid. Returns the item."""
```

and in its body replace

```python
        if _needs_version_8(factory):
            wanted = INSTRUCTIONS_SCHEMA_VERSION
```

with

```python
        if _needs_version_9(factory):
            wanted = ASK_SCHEMA_VERSION
        elif _needs_version_8(factory):
            wanted = INSTRUCTIONS_SCHEMA_VERSION
```

- [ ] **Step 6: The JSON schema.** In `skills/new-product-backlog/schema/product-backlog.schema.json`, replace

```json
"enum": [1, 2, 3, 4, 5, 6, 7, 8] }
```

with

```json
"enum": [1, 2, 3, 4, 5, 6, 7, 8, 9] }
```

In the reviewed record's properties, `notPlain` is the last one. Replace

```json
                      "text": { "type": "string", "minLength": 1, "maxLength": 200 },
                      "why": { "type": "string", "minLength": 1, "maxLength": 300 }
                    }
                  }
                }
              }
            },
```

with

```json
                      "text": { "type": "string", "minLength": 1, "maxLength": 200 },
                      "why": { "type": "string", "minLength": 1, "maxLength": 300 }
                    }
                  }
                },
                "ask": {
                  "type": "object",
                  "additionalProperties": false,
                  "minProperties": 1,
                  "properties": {
                    "changed": { "type": "string", "minLength": 1, "maxLength": 400 },
                    "points": {
                      "type": "array", "minItems": 1, "maxItems": 10,
                      "items": {
                        "type": "object",
                        "additionalProperties": false,
                        "required": ["about", "level", "title"],
                        "if": { "properties": { "level": { "const": "look" } } },
                        "then": { "required": ["text"] },
                        "properties": {
                          "about": {
                            "type": "string",
                            "enum": ["door", "tests-changed", "size", "tried-to-push", "withheld",
                                     "instructions", "unreviewed-end", "replayed", "escalated",
                                     "not-plain", "unfinished", "own"]
                          },
                          "level": { "type": "string", "enum": ["look", "know"] },
                          "title": { "type": "string", "minLength": 1, "maxLength": 140 },
                          "text": { "type": "string", "minLength": 1, "maxLength": 300 }
                        }
                      }
                    },
                    "after": {
                      "type": "array", "minItems": 1, "maxItems": 3,
                      "items": { "type": "string", "minLength": 1, "maxLength": 200 }
                    }
                  }
                }
              }
            },
```

JSON Schema has no short way to say "a plain line", "one point per concern" or "at most three about `own`"; `core` checks those, as it checks other rules the schema file cannot hold.

- [ ] **Step 7: Run the three modules.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_row_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_core_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_schema_test.py"
```

Expected: `Ran 79 tests`, `OK`; `Ran 57 tests`, `OK`; `Ran 11 tests`, `OK`.

- [ ] **Step 8: Run the modules that write rows, then commit.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_cli_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_merge_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_review_test.py"
```

Expected: `OK` three times (none of them stores an ask yet; they are run because they write reviewed records through `core.set_factory`).

```bash
git add -- skills/new-product-backlog/scripts/core.py skills/new-product-backlog/schema/product-backlog.schema.json tests/new_product_backlog_factory_row_test.py tests/new_product_backlog_core_test.py tests/new_product_backlog_schema_test.py
git commit -m "feat(factory): schema version 9 for the ask a review writes" -m "- a reviewed record may carry ask: changed, points and after, at least one
  of them, each text one plain line within its limit (core.ASK_*)
- one point per concern, at most three of the review's own, and a point to
  look at has a text
- the key needs schema version 9 (core.ASK_SCHEMA_VERSION), so 0.19.0 and
  older report an unsupported version, not a damaged file; no version is
  lowered and what versions 1 to 8 ask is unchanged" -m "Co-Authored-By: <your own model's name> <noreply@anthropic.com>" -- skills/new-product-backlog/scripts/core.py skills/new-product-backlog/schema/product-backlog.schema.json tests/new_product_backlog_factory_row_test.py tests/new_product_backlog_core_test.py tests/new_product_backlog_schema_test.py
```

---

### Task 2: `factory_asks.py`: the concerns and the ready-made sentences

**Files:**
- Create: `S/factory_asks.py`
- Create: `T/new_product_backlog_factory_asks_test.py`
- Modify: `T/new_product_backlog_factory_modules_test.py` (`NAMED`, line 22)

**Interfaces:**
- Consumes: Task 1's `core.ASK_TITLE_MAX`, `core.ASK_TEXT_MAX`, `core.ASK_AFTER_MAX`, `core.ASK_ABOUT`, `core.ASK_LEVELS`, `core.ASK_OWN`, `core.is_plain_line(text, most) -> bool`. From the code as it is: `store.one_line`, `store.instruction_mode`, `store.DEFAULT_CONFIG`, `store.DOOR_TEXT_MAX`.
- Produces, in `factory_asks`:
  - the tuples `GIVEN`, `OUTCOMES`, `LATE`, `SETTINGS`, `FACTORY_WORDS`;
  - `concerns(item, cfg, withheld=None) -> list` of `{"key", "facts"}`; `outcomes(reviewed) -> list`; `late(pr) -> list`; `always_look(key, facts) -> bool`; `facts_for(key, item, cfg) -> dict`;
  - `SENTENCES`, `STANDING`, `AFTER_NOTES` (with the marks `{notes}` and `{files}`); `ready(key, facts, verb) -> dict`, a point with `"by": "code"`;
  - for Task 3 only: `_obj`, `_rec`, `_whole`, `_dicts`, `_lines`, `_files`, `_count`, `_start`, `_listed`, `_fill`, `CUT`.

**What this does and why.** One leaf module owns the words an operator reads about a pull request (the spec's "Concerns" and "The ready-made sentences"). `concerns` says which facts are true of a row now; the review is given them and the display uses the same call, so a point is shown only while its concern is in force. `ready` says any concern in the voice, for what the review left out, for what came later, and for every row reviewed before 0.20.0. A long file name is shortened at its start inside its mark; the sentence round it is never cut.

**What must not change.** Nothing here decides who merges. `factory_merge.gates` stays the only judge; `_size` repeats its size condition because this module may import `core` and `factory_store` only (Task 5 holds the two equal; the test here compares them on the bounds). No git, no file, no lock. No function raises on a row of any shape.

- [ ] **Step 1: Write the failing tests.** In `T/new_product_backlog_factory_modules_test.py`, replace

```python
NAMED = ("factory", "factory_build", "factory_verify", "factory_review", "factory_merge",
         "factory_stages", "factory_workspace", "factory_exec", "factory_git")
```

with

```python
NAMED = ("factory", "factory_asks", "factory_build", "factory_verify", "factory_review",
         "factory_merge", "factory_stages", "factory_workspace", "factory_exec", "factory_git")
```

Create `T/new_product_backlog_factory_asks_test.py`:

```python
"""factory_asks: the concerns of a pull request, the ready-made sentences,
what is kept of the ask a review wrote, and the ask as it is shown."""
import copy
import os
import re
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import core  # noqa: E402
import factory_asks as asks  # noqa: E402
import factory_merge as merge  # noqa: E402  (only to hold a repeated rule equal)
import factory_store as store  # noqa: E402

HEAD = "a" * 40
WHY = 'word "publish" in the notes'
EDIT = {"file": "CLAUDE.md", "added": 3, "deleted": 1}
# Values of every wrong kind: a row can arrive with a pull, edited by hand.
WRONG = (None, True, 0, -1, 2.5, "text", "\ud800", [], {}, [None], [[]], [{}], ["\ud800", 7],
         [{"file": 5}], {"x": 1}, [{"about": []}], {"changed": [], "points": 5, "after": {}})


def config(instructions="notes", **limits) -> dict:
    cfg = copy.deepcopy(store.DEFAULT_CONFIG)
    cfg["stages"]["build"]["instructions"] = instructions
    cfg["merge"].update(limits)
    return cfg


def row(build=None, reviewed=None, triage=None, verify=None, pr=None, **more) -> dict:
    """An item at merge whose records raise no concern, changed by what each
    argument holds (a value of None removes the key)."""
    records = {
        "build": {"outcome": "built", "head": HEAD, "files": 3, "lines": 40, "binary": 0,
                  "summary": "Added an Export button.", "door": None, "testsChanged": [],
                  "triedToPush": False, "method": "direct"},
        "triage": {"route": "hands-off", "door": None},
        "verify": {"head": HEAD, "passed": True},
        "reviewed": {"head": HEAD, "verdict": "pass", "reason": "It does what was asked."},
        "pr": {"state": "open", "who": "operator", "why": ["mode"]}}
    for key, change in (("build", build), ("triage", triage), ("verify", verify),
                        ("reviewed", reviewed), ("pr", pr)):
        records[key].update(change or {})
        records[key] = {k: v for k, v in records[key].items()
                        if v is not None or k == "door"}
    return {"id": "BL-012", "name": "Export", "factory": {"stage": "merge", **records, **more}}


def keys(found) -> list:
    return [entry["key"] for entry in found]


def facts(item, key, cfg=None, **kw):
    """The facts of one concern in force, or None."""
    return next((c["facts"] for c in asks.concerns(item, cfg or config(), **kw)
                 if c["key"] == key), None)


class VocabularyTest(unittest.TestCase):
    def test_the_tuples(self):
        self.assertEqual(asks.GIVEN + asks.OUTCOMES + (core.ASK_OWN,), core.ASK_ABOUT)
        self.assertEqual(asks.LATE, tuple(r for r in core.PR_REASONS if r in asks.LATE))
        self.assertEqual(asks.SETTINGS, ("mode", "route", "class"))
        # Every reason a pull request can carry is said somewhere.
        self.assertEqual(set(core.PR_REASONS),
                         set(asks.LATE) | set(asks.SETTINGS)
                         | {"door", "tests-changed", "size", "tried-to-push", "escalated"})
        self.assertEqual((asks.CHECKS_SHOWN, asks.CHECK_SHOWN),
                         (merge.FAILED_SHOWN, merge.FAILED_NAME_SHOWN))

    def test_the_module_imports_no_other_factory_module(self):
        text = (SCRIPTS / "factory_asks.py").read_text(encoding="utf-8")
        found = re.findall(r"^\s*(?:import|from) (\w+)", text, re.M)
        self.assertEqual(set(found), {"__future__", "re", "core", "factory_store"})


class ConcernsTest(unittest.TestCase):
    def test_a_quiet_row_has_none(self):
        self.assertEqual(asks.concerns(row(), config()), [])

    def test_all_of_them_in_order(self):
        item = row(build={"door": {"name": "deploy", "matched": "path ci.yml"},
                          "testsChanged": ["tests/a_test.py"], "files": 11, "triedToPush": True,
                          "instructions": [EDIT], "method": "full", "reviewedLast": False,
                          "replayed": True},
                   reviewed={"withheld": ["binary: 1 file(s)"]})
        self.assertEqual(keys(asks.concerns(item, config("edit"))), list(asks.GIVEN))

    def test_the_door_of_the_triage_record(self):
        item = row(triage={"door": {"name": "deploy", "matched": WHY}})
        self.assertEqual(facts(item, "door"), {"name": "deploy", "why": WHY, "inChange": False,
                                               "instructionEdit": False})

    def test_the_door_of_the_finished_change_is_read_first(self):
        item = row(triage={"door": {"name": "deploy", "matched": WHY}},
                   build={"door": {"name": "schema", "matched": "path db/a.sql"},
                          "instructions": [EDIT]})
        self.assertEqual(facts(item, "door"), {"name": "schema", "why": "path db/a.sql",
                                               "inChange": True, "instructionEdit": False})

    def test_an_instruction_edit_counts_as_the_door_only_in_notes(self):
        item = row(build={"instructions": [EDIT, dict(EDIT, file="docs/AGENTS.md")]})
        self.assertEqual(facts(item, "door"),
                         {"name": "", "why": "CLAUDE.md, docs/AGENTS.md", "inChange": False,
                          "instructionEdit": True})
        self.assertIsNone(facts(item, "instructions"))
        self.assertIsNone(facts(item, "door", config("edit")))
        self.assertEqual(facts(item, "instructions", config("edit"))["files"],
                         [EDIT, dict(EDIT, file="docs/AGENTS.md")])
        # Beside a flag from the triage it still stands: only the edit must be looked at.
        both = row(build={"instructions": [EDIT]},
                   triage={"door": {"name": "deploy", "matched": WHY}})
        self.assertIs(facts(both, "door")["instructionEdit"], True)

    def test_a_door_with_no_reason(self):
        self.assertEqual(facts(row(triage={"door": {"name": "deploy", "matched": 5}}),
                               "door")["why"], "")

    def test_changed_tests(self):
        five = [f"tests/{n}_test.py" for n in range(5)]
        item = row(build={"testsChanged": five}, verify={"baseTests": "pass"})
        self.assertEqual(facts(item, "tests-changed"),
                         {"files": five, "more": 0, "count": 5, "baseTests": "pass"})
        item = row(build={"testsChanged": five + ["tests/x_test.py"]},
                   verify={"baseTests": "fail"})
        self.assertEqual(facts(item, "tests-changed"),
                         {"files": five, "more": 1, "count": 6, "baseTests": "fail"})
        self.assertIsNone(facts(row(build={"testsChanged": five}), "tests-changed")["baseTests"])

    def test_the_size_at_its_limits_and_one_past(self):
        cfg = config(maxFiles=10, maxLines=300)
        self.assertIsNone(facts(row(build={"files": 10, "lines": 300}), "size", cfg))
        self.assertEqual(facts(row(build={"files": 11, "lines": 300}), "size", cfg),
                         {"files": 11, "lines": 300, "binary": 0, "maxFiles": 10,
                          "maxLines": 300})
        for change in ({"lines": 301}, {"binary": 1}, {"binary": None}, {"files": None},
                       {"lines": True}, {"binary": False}, {"lines": -1}, {"files": "3"}):
            with self.subTest(change=change):
                item = row(build=change)
                self.assertIsNotNone(facts(item, "size", cfg))
                self.assertIn("size", merge.gates(item, cfg))
        self.assertIsNone(facts(row(build={"files": None}), "size", cfg)["files"])

    def test_the_flags_of_the_build(self):
        self.assertEqual(facts(row(build={"triedToPush": True}), "tried-to-push"), {})
        self.assertEqual(facts(row(build={"triedToPush": None}), "tried-to-push"), {})
        self.assertEqual(facts(row(build={"replayed": True}), "replayed"), {})
        self.assertIsNone(facts(row(build={"replayed": False}), "replayed"))
        full = {"method": "full", "reviewedLast": False}
        self.assertEqual(facts(row(build=full), "unreviewed-end"), {})
        for quiet in (dict(full, reviewedLast=True), dict(full, method="direct"),
                      {"method": "full"}):
            self.assertIsNone(facts(row(build=quiet), "unreviewed-end"))

    def test_what_the_reviewer_was_not_shown(self):
        item = row(reviewed={"withheld": ["from the row"]})
        self.assertEqual(facts(item, "withheld"), {"what": ["from the row"]})
        self.assertEqual(facts(item, "withheld", withheld=["from the caller"]),
                         {"what": ["from the caller"]})
        self.assertIsNone(facts(item, "withheld", withheld=[]))
        most = [str(n) for n in range(core.WITHHELD_MAX + 1)]
        self.assertEqual(facts(row(), "withheld", withheld=most)["what"], most[:-1])

    def test_the_outcomes_of_a_review(self):
        self.assertEqual(asks.outcomes({"verdict": "pass", "notPlain": [], "unfinished": []}), [])
        self.assertEqual(asks.outcomes({"unfinished": ["x"], "notPlain": [{}],
                                        "verdict": "escalate"}), list(asks.OUTCOMES))
        for value in WRONG:
            self.assertEqual(asks.outcomes(value), [])

    def test_the_late_ones_in_their_order(self):
        self.assertEqual(asks.late({"why": list(reversed(core.PR_REASONS))}), list(asks.LATE))
        self.assertEqual(asks.late({"why": ["mode", "door", "size"]}), [])
        for value in WRONG:
            self.assertEqual(asks.late(value), [])
            self.assertEqual(asks.late({"why": value}), [])

    def test_what_always_needs_a_look(self):
        for key in asks.LATE + asks.OUTCOMES + ("withheld", "tried-to-push"):
            self.assertIs(asks.always_look(key, {}), True, key)
        for key in ("size", "instructions", "unreviewed-end", "replayed", "own", "mode"):
            self.assertIs(asks.always_look(key, {}), False, key)
        self.assertIs(asks.always_look("door", {"inChange": True}), True)
        self.assertIs(asks.always_look("door", {"instructionEdit": True}), True)
        self.assertIs(asks.always_look("door", {"inChange": False}), False)
        self.assertIs(asks.always_look("tests-changed", {"baseTests": "pass"}), False)
        self.assertIs(asks.always_look("tests-changed", {"baseTests": "fail"}), True)
        self.assertIs(asks.always_look("tests-changed", {"baseTests": None}), True)

    def test_rows_of_wrong_shapes_raise_nothing(self):
        for value in WRONG:
            items = [value, {"factory": value}]
            for record in ("build", "reviewed", "triage", "verify", "pr"):
                items.append({"factory": {record: value}})
                for key in ("door", "testsChanged", "files", "lines", "binary", "triedToPush",
                            "instructions", "method", "reviewedLast", "withheld", "notPlain",
                            "unfinished", "reason", "verdict", "baseTests", "head", "seen", "why"):
                    items.append(row(**{record: {key: value}}))
            items.append(row(pr={"seen": {"failed": value}}))
            for item in items:
                with self.subTest(item=repr(item)[:90]):
                    for cfg in (config(), config("edit"), None, {"merge": value, "stages": value}):
                        for found in asks.concerns(item, cfg, withheld=value):
                            asks.ready(found["key"], found["facts"], "merge")
                        for found in asks.concerns(item, cfg):
                            asks.ready(found["key"], found["facts"], "push")
                    for key in asks.OUTCOMES + asks.LATE:
                        asks.ready(key, asks.facts_for(key, item, config()), "merge")


class FactsForTest(unittest.TestCase):
    def failed(self, *names, **verify):
        return asks.facts_for("checks-failed", row(pr={"seen": {"failed": list(names)}},
                                                   verify=verify), config())

    def test_failed_checks(self):
        self.assertEqual(self.failed("Build"), {"names": ["Build"], "more": 0, "verified": True})
        self.assertEqual(self.failed(*"abc")["more"], 0)
        self.assertEqual(self.failed(*"abcd"), {"names": ["a", "b", "c"], "more": 1,
                                                "verified": True})
        self.assertIs(self.failed("a", passed=False)["verified"], False)
        self.assertIs(self.failed("a", head="b" * 40)["verified"], False)

    def test_check_names_are_cleaned_as_the_merge_step_cleans_them(self):
        for name in ("n" * 50, "n" * 51, "a;b", "a\nb", "\x1b[31mred", "x" * 46 + " yyyyyy"):
            with self.subTest(name=name):
                found = self.failed(name)["names"]
                self.assertLessEqual(len(found[0]), 50)
                self.assertEqual(merge.failed_words({"seen": {"failed": [name]}}),
                                 merge.REASON_WORDS["checks-failed"] + ": " + found[0])

    def test_the_reviews_reason_is_cut_to_whole_words(self):
        def reason(text):
            return asks.facts_for("escalated", row(reviewed={"reason": text}), config())["reason"]
        self.assertEqual(reason("r" * 300), "r" * 300)
        self.assertEqual(reason("word " * 60 + "end"), "word " * 58 + "word...")
        self.assertLessEqual(len(reason("r" * 301)), 300)
        self.assertEqual(reason(None), "")

    def test_the_other_two_outcomes_and_the_rest(self):
        one = {"file": "CLAUDE.md", "text": "t", "why": "w"}
        item = row(reviewed={"notPlain": [one, one, dict(one, file="docs/AGENTS.md")],
                             "unfinished": ["No page shows it.", "More."]})
        self.assertEqual(asks.facts_for("not-plain", item, config()),
                         {"file": "CLAUDE.md and 1 other file", "count": 3})
        self.assertEqual(asks.facts_for("unfinished", item, config()),
                         {"first": "No page shows it."})
        item = row(reviewed={"notPlain": [one]})
        self.assertEqual(asks.facts_for("not-plain", item, config()),
                         {"file": "CLAUDE.md", "count": 1})
        for key in asks.LATE:
            if key != "checks-failed":
                self.assertEqual(asks.facts_for(key, item, config()), {})


DOOR = {"name": "deploy", "why": WHY, "inChange": False, "instructionEdit": False}
TESTS = {"files": ["tests/a_test.py", "tests/b_test.py"], "more": 0, "count": 2,
         "baseTests": "pass"}
SIZE = {"files": 12, "lines": 785, "binary": 0, "maxFiles": 10, "maxLines": 300}
OUTSIDE = ("The factory's own checks passed, so the fault may lie outside the code. Open the "
           "failed check before you {verb}.")
READ_LINES = ("An instruction file is read by every later session. Read the lines listed in the "
              "detail before you {verb}.")
WATCHED = "The finished change touches none of the files that flag watches."
# (the entry of SENTENCES, the concern, its facts, the level, the title, the text)
SAID = [
    ("checks-failed", "checks-failed", {"names": ["Build"], "more": 0, "verified": True}, "look",
     'GitHub\'s "Build" check failed on this change.', OUTSIDE),
    ("checks-failed, several", "checks-failed",
     {"names": ["Build", "Lint", "Types"], "more": 2, "verified": True}, "look",
     "These checks failed on GitHub: Build, Lint, Types and 2 more.",
     OUTSIDE.replace("check before", "checks before")),
    ("checks-failed, no name", "checks-failed", {"names": [], "more": 0, "verified": True},
     "look", "A check failed on GitHub on this change.", OUTSIDE),
    ("checks-failed", "checks-failed", {"names": ["Build"], "more": 0, "verified": False}, "look",
     'GitHub\'s "Build" check failed on this change.', "Open what failed before you {verb}."),
    ("base-moved", "base-moved", {}, "look", "Main has moved on since this was built.",
     "The change was tested against an older main. The two together have not been tested."),
    ("checks-missing", "checks-missing", {}, "look",
     "No check on GitHub has reported on this change.",
     "The project runs checks there, and none has answered. Look at the pull request's checks "
     "before you merge."),
    ("checks-unknown", "checks-unknown", {}, "look",
     "A check on GitHub gave a result the factory cannot read.",
     "Look at the pull request's checks before you merge."),
    ("checks-timeout", "checks-timeout", {}, "look", "The checks on GitHub have not finished.",
     "They have run longer than the factory waits. Look at them before you merge."),
    ("taken-over", "taken-over", {}, "look",
     "Someone changed this pull request outside the factory.",
     "The factory no longer acts on it. Read what changed; merging or closing it is yours."),
    ("tip-moved", "tip-moved", {}, "look",
     "The branch no longer holds the commit that was reviewed.",
     "Something else was pushed to it. Compare the branch with what was reviewed before you do "
     "anything with it."),
    ("branch-exists", "branch-exists", {}, "look", "A branch with this name is already on GitHub.",
     "The factory will not push over it. Remove or rename that branch, then push again."),
    ("repo-changed", "repo-changed", {}, "look",
     "This pull request was opened in another repository than the project points at now.",
     "Nothing is pushed or merged for it until the project points back."),
    ("refused", "refused", {}, "look", "GitHub refused the merge.",
     "Usually a rule on the repository, such as a required review. Open the pull request to see "
     "what GitHub asks for."),
    ("verify", "verify", {}, "look", "The factory's own checks did not pass on this commit.",
     "Do not merge it as it is."),
    ("review", "review", {}, "look", "This commit has no passing review.",
     "Do not merge it as it is."),
    ("withheld", "withheld", {"what": ["binary: 1 file(s): a.png", "cut: 1 file(s): b.csv"]},
     "look", "The reviewer was not shown the whole change.",
     "Not shown: binary: 1 file(s): a.png; cut: 1 file(s): b.csv. Read those parts yourself "
     "before you {verb}."),
    ("escalated", "escalated", {"reason": "It changes who can see a report."}, "look",
     "The reviewer asked for a person to decide.", "It changes who can see a report."),
    ("escalated, no reason", "escalated", {"reason": ""}, "look",
     "The reviewer asked for a person to decide.",
     "It gave no reason. Read the change before you {verb}."),
    ("not-plain", "not-plain", {"file": "CLAUDE.md", "count": 1}, "look",
     "A line added to CLAUDE.md may not be a plain fact.", READ_LINES),
    ("not-plain, several", "not-plain", {"file": "CLAUDE.md", "count": 2}, "look",
     "2 lines added to CLAUDE.md may not be plain facts.", READ_LINES),
    ("unfinished", "unfinished", {"first": "No page shows the new value."}, "look",
     "The reviewer found the change unfinished.", "No page shows the new value."),
    ("unfinished, no text", "unfinished", {"first": ""}, "look",
     "The reviewer found the change unfinished.",
     "It did not say what is missing. Read the change before you {verb}."),
    ("tried-to-push", "tried-to-push", {}, "look",
     "The build tried to push its work by itself and was stopped.",
     "A build should never do that. Read the change with extra care."),
    ("door, in the change", "door",
     dict(DOOR, inChange=True, name="public-interface", why="path api/shared/auth.js"), "look",
     "It changes something marked as hard to undo: public-interface.",
     "The change touches the path api/shared/auth.js. Read that part before you {verb}."),
    ("door, in the change, no reason", "door", dict(DOOR, inChange=True, why=""), "look",
     "It changes something marked as hard to undo: deploy.",
     "The change itself matched that flag. Read it before you {verb}."),
    ("door, an instruction edit", "door",
     {"name": "", "why": "CLAUDE.md, docs/AGENTS.md", "inChange": False, "instructionEdit": True},
     "look", "It edits CLAUDE.md, docs/AGENTS.md, and builds are no longer allowed to.",
     "The project's setting changed after this was built. Read the added lines before you "
     "{verb}."),
    ("door", "door", DOOR, "know",
     'It was flagged as possibly hard to undo because of the word "publish" in the notes.',
     WATCHED),
    ("door", "door", dict(DOOR, why='word "publish" in the groomed notes'), "know",
     'It was flagged as possibly hard to undo because of the word "publish" in the suggested '
     "notes.", WATCHED),
    ("door", "door", dict(DOOR, why=f"carried from BL-004 by a merge: {WHY}"), "know",
     'It was flagged as possibly hard to undo because of the word "publish" in the notes, '
     "carried over from BL-004.", WATCHED),
    ("door, no reason", "door", dict(DOOR, why=""), "know",
     "It was flagged as possibly hard to undo.", WATCHED),
    ("tests-changed", "tests-changed", TESTS, "know",
     "It changed 2 test files that already existed.",
     "The tests that were already there still pass unchanged."),
    ("tests-changed, not passed", "tests-changed",
     dict(TESTS, files=["tests/a_test.py"], count=1, baseTests=None), "look",
     "It changed 1 test file that already existed.",
     "The tests as they were before fail on the new code, or could not be run. Read what "
     "changed in tests/a_test.py."),
    ("size", "size", SIZE, "know", "It is a large change: 12 files, 785 lines.", ""),
    ("size, binary", "size", dict(SIZE, files=2, lines=9, binary=1), "know",
     "It changes 1 file that cannot be read as text, such as an image.", ""),
    ("size, unknown", "size", dict(SIZE, lines=None), "know",
     "The size of this change is not known.", ""),
    ("instructions", "instructions", {"files": [EDIT]}, "know",
     "It edited CLAUDE.md: 3 lines added, 1 removed.", ""),
    ("instructions", "instructions",
     {"files": [dict(EDIT, added=1, deleted=0), dict(EDIT, file="docs/AGENTS.md", added=0)]},
     "know", "It edited CLAUDE.md, docs/AGENTS.md: 1 line added, 1 removed.", ""),
    ("unreviewed-end", "unreviewed-end", {}, "know",
     "The build's last changes were not checked inside the build.",
     "The final review read them."),
    ("replayed", "replayed", {}, "know",
     "This is an earlier build of the item, moved onto a newer main without building again.",
     ""),
]
P = "folder/" * 42 + "name.md"              # 301 characters: cut to core.PATH_MAX, then to fit
LONG = [
    ("checks-failed", {"names": ["n" * 50] * 3, "more": 7, "verified": True}),
    ("withheld", {"what": ["w" * 200] * 10}), ("escalated", {"reason": "r" * 1000}),
    ("escalated", {"reason": "word " * 200}), ("not-plain", {"file": P, "count": 1}),
    ("not-plain", {"file": P, "count": 10}), ("unfinished", {"first": "f" * 400}),
    ("door", dict(DOOR, why='word "' + "w" * 200 + '" in the description')),
    ("door", dict(DOOR, why="path " + P)), ("door", dict(DOOR, why="x" * 400)),
    ("door", dict(DOOR, why=f"carried from BL-004 by a merge: path {P}")),
    ("door", dict(DOOR, inChange=True, name="n" * 200, why="path " + P)),
    ("door", {"why": ", ".join([P] * 10), "instructionEdit": True}),
    ("tests-changed", dict(TESTS, files=[P] * 5, more=45, count=50, baseTests="fail")),
    ("size", dict(SIZE, files=10 ** 9, lines=10 ** 9)),
    ("instructions", {"files": [dict(EDIT, file=P, added=10 ** 6, deleted=10 ** 6)] * 10}),
]


def factory_words(text) -> list:
    """The words of FACTORY_WORDS in `text`: as whole words, or as written
    for an entry with a space at its end."""
    said = text.casefold()
    return [word for word in asks.FACTORY_WORDS
            if (word in said if word.endswith(" ")
                else re.search(rf"(?<!\w){re.escape(word)}(?!\w)", said))]


class SentencesTest(unittest.TestCase):
    def sound(self, text, most):
        """One plain line within its limit, in the voice, with no mark left."""
        self.assertTrue(core.is_plain_line(text, most), (len(text), text))
        self.assertEqual(factory_words(text), [], text)
        self.assertNotRegex(text, r"[{}]|\s\s|\.\.\.\.|None")

    def test_every_sentence_word_for_word(self):
        for name, key, given, level, title, text in SAID:
            for verb in ("merge", "push"):
                with self.subTest(name=name, verb=verb):
                    self.assertEqual(asks.ready(key, given, verb),
                                     {"about": key, "level": level, "title": title,
                                      "text": text.replace("{verb}", verb), "by": "code"})

    def test_every_entry_of_the_table_is_said(self):
        self.assertEqual({said[0] for said in SAID}, set(asks.SENTENCES))
        self.assertEqual({said[1] for said in SAID},
                         set(asks.GIVEN + asks.OUTCOMES + asks.LATE))
        for name, entry in asks.SENTENCES.items():
            self.assertEqual(set(entry), {"level", "title", "text"}, name)
            self.assertIn(entry["level"], core.ASK_LEVELS, name)

    def test_every_sentence_is_in_the_voice_and_within_its_limits(self):
        cases = [(key, given) for _name, key, given, *_rest in SAID] + LONG
        for key, given in cases:
            for verb in ("merge", "push"):
                with self.subTest(key=key, given=str(given)[:60], verb=verb):
                    point = asks.ready(key, given, verb)
                    self.sound(point["title"], core.ASK_TITLE_MAX)
                    if point["text"]:
                        self.sound(point["text"], core.ASK_TEXT_MAX)
        for text in (*asks.STANDING.values(), asks.UNKNOWN):
            self.sound(text, core.ASK_TEXT_MAX)
        self.sound(asks.AFTER_NOTES.format(notes="1 note", files="CLAUDE.md"),
                   core.ASK_AFTER_MAX)

    def test_a_long_path_keeps_its_file_name(self):
        for key, given in LONG:
            if P in str(given):
                point = asks.ready(key, given, "merge")
                self.assertRegex(point["title"] + point["text"], r"\.\.\.[a-z/]*name\.m", key)

    def test_the_standing_sentences(self):
        self.assertEqual(asks.STANDING, {
            "mode": "Nothing here needs checking. You merge every change in this project "
                    "yourself.",
            "route": "Nothing here needs checking. This item was set aside for you to merge "
                     "when it was sorted.",
            "class": "Nothing here needs checking. It changes kinds of file you have not "
                     "cleared the factory to merge alone."})
        self.assertEqual(tuple(asks.STANDING), asks.SETTINGS)
        self.assertEqual(asks.AFTER_NOTES,
                         "Add {notes} to {files} (the text is in the detail).")

    def test_a_concern_nobody_knows_is_a_general_look(self):
        for key in ("new-reason", "own", "mode", "size, binary", "", None, 7):
            with self.subTest(key=key):
                self.assertEqual(asks.ready(key, {}, "merge"),
                                 {"about": key, "level": "look", "by": "code", "text": "",
                                  "title": "Something about this pull request needs a look."})

    def test_facts_of_wrong_shapes_raise_nothing(self):
        for key in asks.GIVEN + asks.OUTCOMES + asks.LATE:
            for value in WRONG:
                names = ("names", "more", "what", "reason", "file", "count", "first", "name",
                         "why", "files", "lines", "binary", "maxFiles", "baseTests")
                for given in (value, dict.fromkeys(names, value),
                              dict.fromkeys(names, value) | {"inChange": True},
                              dict.fromkeys(names, value) | {"instructionEdit": True}):
                    with self.subTest(key=key, given=repr(given)[:60]):
                        point = asks.ready(key, given, value)
                        self.assertTrue(core.is_plain_line(point["title"], core.ASK_TITLE_MAX))


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run them and see them fail.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_asks_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_modules_test.py"
```

Expected: the first `FAILED (errors=1)` with `ModuleNotFoundError: No module named 'factory_asks'`; the second one failure, `test_the_folder_holds_the_modules_named`: `False is not true`, with the list of modules, which lacks `factory_asks`.

- [ ] **Step 3: Write the module.** Create `S/factory_asks.py`:

```python
# skills/new-product-backlog/scripts/factory_asks.py
"""The words of the factory's asks: what the operator of a pull request is
told, and in which order.

A concern is one fact about a pull request its reader may need. `concerns`
finds the ones a row shows before the review (they are handed to it),
`outcomes` the ones the review itself raised, `late` the ones that came
after it. `ready` says any of them in a ready-made sentence: for a concern
the review wrote nothing about, for one that came later, and for every row
reviewed before 0.20.0.

The voice (docs/superpowers/specs/2026-12-25-factory-asks-design.md, "The
voice") binds every sentence here: everyday words, none of FACTORY_WORDS, a
file name only where the reader must open that file.

Nothing here decides anything. Who merges is factory_merge's, from the same
records; this module only says it. It runs no git, opens no file and takes
no lock, because the tab asks for every pull request on each refresh and
the review's `next` runs inside the backlog's write lock. A row can arrive
with a pull, so no function here raises on a row of any shape: what has the
wrong shape is left out. It imports core and factory_store only, so every
other factory module may import it."""
from __future__ import annotations

import re

import core
import factory_store as store

# ----------------------------------------------------------- the concerns ----

GIVEN = ("door", "tests-changed", "size", "tried-to-push", "withheld", "instructions",
         "unreviewed-end", "replayed")
"""Known when the review runs, and handed to it."""
OUTCOMES = ("escalated", "not-plain", "unfinished")
"""The review's own, which it knows without being told."""
LATE = ("verify", "review", "tip-moved", "branch-exists", "repo-changed", "base-moved",
        "checks-failed", "checks-missing", "checks-unknown", "checks-timeout", "taken-over",
        "refused")
"""Reasons of the pull-request record that no review was told about, in the
order of core.PR_REASONS."""
SETTINGS = ("mode", "route", "class")
"""Reasons that are the project's settings: never a point (STANDING)."""
FACTORY_WORDS = ("one-way door", "door", "route", "hands-off", "gate", "hold", "triage", "groom",
                 "screen", "stage", "class ")
"""What no ready-made sentence may say. The operator knows the product, not
the factory."""

TESTS_SHOWN = 5                 # changed tests named, then how many more
CHECKS_SHOWN = 3                # failed checks named (factory_merge.FAILED_SHOWN)
CHECK_SHOWN = 50                # characters of one name (factory_merge.FAILED_NAME_SHOWN)
CUT = "..."


def _obj(item) -> dict:
    found = item.get("factory") if isinstance(item, dict) else None
    return found if isinstance(found, dict) else {}


def _rec(obj, key) -> dict:
    found = obj.get(key) if isinstance(obj, dict) else None
    return found if isinstance(found, dict) else {}


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _dicts(value) -> list:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _lines(value, most) -> list:
    """The texts of the list `value`, each as one line of at most `most`
    characters; what is not text, or empty, is left out."""
    found = [store.one_line(v, most) for v in value] if isinstance(value, list) else []
    return [v for v in found if v]


def _files(entries) -> list:
    """The distinct `file` names of a list of records, in their order."""
    return list(dict.fromkeys(_lines([e.get("file") for e in _dicts(entries)], core.PATH_MAX)))


def _edits(built) -> list:
    """The instruction files a build record says it edited, as
    factory_merge.instruction_notes reads them."""
    return [{"file": store.one_line(e["file"], core.PATH_MAX), "added": e["added"],
             "deleted": e["deleted"]}
            for e in _dicts(built.get("instructions"))
            if store.one_line(e.get("file"), core.PATH_MAX)
            and _whole(e.get("added")) and _whole(e.get("deleted"))
            ][:core.INSTRUCTION_FILES_MAX]


def _limits(cfg) -> tuple:
    """(maxFiles, maxLines) of the config, each the default's where the
    config holds no whole number."""
    merge = _rec(cfg, "merge")
    usual = store.DEFAULT_CONFIG["merge"]
    return tuple(merge[key] if _whole(merge.get(key)) else usual[key]
                 for key in ("maxFiles", "maxLines"))


def _door(built, triage, cfg):
    """The facts of the `door` concern, or None. The build's own record (the
    finished diff matched) is read before the triage's (a word or a likely
    file matched). An instruction edit made while builds were allowed to,
    after the setting went back, comes before the triage's too: that change
    must be looked at, and a triage record alone is only good to know."""
    record = built.get("door")
    if isinstance(record, dict):
        found = {"inChange": True}
    elif built.get("instructions") and store.instruction_mode(cfg) != "edit":
        return {"name": "", "why": ", ".join(e["file"] for e in _edits(built)),
                "inChange": False, "instructionEdit": True}
    else:
        record = triage.get("door")
        if not isinstance(record, dict):
            return None
        found = {"inChange": False}
    return {"name": store.one_line(record.get("name"), store.DOOR_TEXT_MAX),
            "why": store.one_line(record.get("matched"), core.PATH_MAX + 100),
            **found, "instructionEdit": False}


def _size(built, cfg):
    """The facts of the `size` concern, or None: in force exactly when
    factory_merge.gates says `size`. That function cannot be asked from
    here, so its condition is written again; a test keeps the two equal."""
    files, lines, binary = built.get("files"), built.get("lines"), built.get("binary")
    max_files, max_lines = _limits(cfg)
    if (_whole(lines) and _whole(files) and _whole(binary) and binary == 0
            and lines <= max_lines and files <= max_files):
        return None
    return {"files": files if _whole(files) else None, "lines": lines if _whole(lines) else None,
            "binary": binary if _whole(binary) else None,
            "maxFiles": max_files, "maxLines": max_lines}


def concerns(item, cfg, withheld=None) -> list:
    """[{"key", "facts"}] for each concern of GIVEN true of the row now, in
    GIVEN's order. `withheld` is what the review's prepare found it cannot
    show, which the row does not hold yet; without it the row's own
    reviewed.withheld is read. Pure; never raises."""
    obj = _obj(item)
    built, triage, reviewed = _rec(obj, "build"), _rec(obj, "triage"), _rec(obj, "reviewed")
    found = {"door": _door(built, triage, cfg), "size": _size(built, cfg)}
    tests = _lines(built.get("testsChanged"), core.PATH_MAX)
    if tests:
        ran = _rec(obj, "verify").get("baseTests")
        found["tests-changed"] = {
            "files": tests[:TESTS_SHOWN], "more": max(0, len(tests) - TESTS_SHOWN),
            "count": len(tests), "baseTests": ran if ran in core.BASE_TESTS else None}
    if built.get("triedToPush") is not False:
        found["tried-to-push"] = {}
    what = _lines(reviewed.get("withheld") if withheld is None else withheld,
                  core.WITHHELD_TEXT_MAX)[:core.WITHHELD_MAX]
    if what:
        found["withheld"] = {"what": what}
    edits = _edits(built)
    if edits and store.instruction_mode(cfg) == "edit":
        found["instructions"] = {"files": edits}
    if built.get("method") == "full" and built.get("reviewedLast") is False:
        found["unreviewed-end"] = {}
    if built.get("replayed") is True:
        found["replayed"] = {}
    return [{"key": key, "facts": found[key]} for key in GIVEN if found.get(key) is not None]


def outcomes(reviewed) -> list:
    """The keys of OUTCOMES true of a reviewed record, or of a review's
    result (the same keys), in their order. Never raises."""
    if not isinstance(reviewed, dict):
        return []
    true = {"escalated": reviewed.get("verdict") == "escalate",
            "not-plain": isinstance(reviewed.get("notPlain"), list) and reviewed["notPlain"],
            "unfinished": isinstance(reviewed.get("unfinished"), list) and reviewed["unfinished"]}
    return [key for key in OUTCOMES if true[key]]


def late(pr) -> list:
    """The reasons of a pull-request record's `why` that are in LATE, in
    LATE's order. Never raises."""
    why = pr.get("why") if isinstance(pr, dict) else None
    return [key for key in LATE if key in why] if isinstance(why, list) else []


def always_look(key, facts) -> bool:
    """Whether a concern stands under "Before you merge" whatever the review
    said of it: where being wrong is costly, code decides the weight."""
    facts = facts if isinstance(facts, dict) else {}
    if key == "door":
        return bool(facts.get("inChange") or facts.get("instructionEdit"))
    if key == "tests-changed":
        return facts.get("baseTests") != "pass"
    return key in LATE or key in OUTCOMES or key in ("withheld", "tried-to-push")


def facts_for(key, item, cfg) -> dict:
    """The facts of a key of OUTCOMES or LATE, read from the row, as `ready`
    wants them: {} for a key whose sentence needs none. Never raises. (`cfg`
    is not read today: the signature is the one of `concerns`.)"""
    obj = _obj(item)
    built, reviewed = _rec(obj, "build"), _rec(obj, "reviewed")
    if key == "checks-failed":
        # Each name as factory_merge.failed_words cleans it: it is GitHub's text.
        names = []
        failed = _rec(_rec(obj, "pr"), "seen").get("failed")
        for name in _lines(failed, core.CHECK_NAME_MAX):
            name = name.replace(";", ",")
            if len(name) > CHECK_SHOWN:
                name = name[:CHECK_SHOWN - len(CUT)].rstrip() + CUT
            names.append(name)
        verified, head = _rec(obj, "verify"), built.get("head")
        return {"names": names[:CHECKS_SHOWN], "more": max(0, len(names) - CHECKS_SHOWN),
                "verified": (verified.get("passed") is True and isinstance(head, str)
                             and verified.get("head") == head)}
    if key == "escalated":
        return {"reason": _start(store.one_line(reviewed.get("reason"),
                                                core.REVIEWED_REASON_MAX), core.ASK_TEXT_MAX)}
    if key == "not-plain":
        entries = _dicts(reviewed.get("notPlain"))
        files = _files(entries)
        named = files[0] if files else ""
        if len(files) > 1:
            named += f" and {_count(len(files) - 1, 'other file')}"
        return {"file": named, "count": len(entries)}
    if key == "unfinished":
        first = _lines(reviewed.get("unfinished"), core.UNFINISHED_TEXT_MAX)
        return {"first": first[0] if first else ""}
    return {}


# ------------------------------------------------ the ready-made sentences ----

SENTENCES = {
    "checks-failed": {
        "level": "look", "title": 'GitHub\'s "{name}" check failed on this change.',
        "text": "The factory's own checks passed, so the fault may lie outside the code. "
                "Open the failed check before you {verb}."},
    "checks-failed, several": {
        "level": "look", "title": "These checks failed on GitHub: {names}.",
        "text": "The factory's own checks passed, so the fault may lie outside the code. "
                "Open the failed checks before you {verb}."},
    "checks-failed, no name": {
        "level": "look", "title": "A check failed on GitHub on this change.",
        "text": "The factory's own checks passed, so the fault may lie outside the code. "
                "Open the failed check before you {verb}."},
    "base-moved": {
        "level": "look", "title": "Main has moved on since this was built.",
        "text": "The change was tested against an older main. The two together have not been "
                "tested."},
    "checks-missing": {
        "level": "look", "title": "No check on GitHub has reported on this change.",
        "text": "The project runs checks there, and none has answered. Look at the pull "
                "request's checks before you merge."},
    "checks-unknown": {
        "level": "look", "title": "A check on GitHub gave a result the factory cannot read.",
        "text": "Look at the pull request's checks before you merge."},
    "checks-timeout": {
        "level": "look", "title": "The checks on GitHub have not finished.",
        "text": "They have run longer than the factory waits. Look at them before you merge."},
    "taken-over": {
        "level": "look", "title": "Someone changed this pull request outside the factory.",
        "text": "The factory no longer acts on it. Read what changed; merging or closing it is "
                "yours."},
    "tip-moved": {
        "level": "look", "title": "The branch no longer holds the commit that was reviewed.",
        "text": "Something else was pushed to it. Compare the branch with what was reviewed "
                "before you do anything with it."},
    "branch-exists": {
        "level": "look", "title": "A branch with this name is already on GitHub.",
        "text": "The factory will not push over it. Remove or rename that branch, then push "
                "again."},
    "repo-changed": {
        "level": "look",
        "title": "This pull request was opened in another repository than the project points at "
                 "now.",
        "text": "Nothing is pushed or merged for it until the project points back."},
    "refused": {
        "level": "look", "title": "GitHub refused the merge.",
        "text": "Usually a rule on the repository, such as a required review. Open the pull "
                "request to see what GitHub asks for."},
    "verify": {
        "level": "look", "title": "The factory's own checks did not pass on this commit.",
        "text": "Do not merge it as it is."},
    "review": {
        "level": "look", "title": "This commit has no passing review.",
        "text": "Do not merge it as it is."},
    "withheld": {
        "level": "look", "title": "The reviewer was not shown the whole change.",
        "text": "Not shown: {what}. Read those parts yourself before you {verb}."},
    "escalated": {
        "level": "look", "title": "The reviewer asked for a person to decide.",
        "text": "{reason}"},
    "escalated, no reason": {
        "level": "look", "title": "The reviewer asked for a person to decide.",
        "text": "It gave no reason. Read the change before you {verb}."},
    "not-plain": {
        "level": "look", "title": "A line added to {file} may not be a plain fact.",
        "text": "An instruction file is read by every later session. Read the lines listed in "
                "the detail before you {verb}."},
    "not-plain, several": {
        "level": "look", "title": "{n} lines added to {file} may not be plain facts.",
        "text": "An instruction file is read by every later session. Read the lines listed in "
                "the detail before you {verb}."},
    "unfinished": {
        "level": "look", "title": "The reviewer found the change unfinished.",
        "text": "{first}"},
    "unfinished, no text": {
        "level": "look", "title": "The reviewer found the change unfinished.",
        "text": "It did not say what is missing. Read the change before you {verb}."},
    "tried-to-push": {
        "level": "look",
        "title": "The build tried to push its work by itself and was stopped.",
        "text": "A build should never do that. Read the change with extra care."},
    "door, in the change": {
        "level": "look", "title": "It changes something marked as hard to undo: {name}.",
        "text": "The change touches {why}. Read that part before you {verb}."},
    "door, in the change, no reason": {
        "level": "look", "title": "It changes something marked as hard to undo: {name}.",
        "text": "The change itself matched that flag. Read it before you {verb}."},
    "door, an instruction edit": {
        "level": "look", "title": "It edits {files}, and builds are no longer allowed to.",
        "text": "The project's setting changed after this was built. Read the added lines "
                "before you {verb}."},
    "door": {
        "level": "know",
        "title": "It was flagged as possibly hard to undo because of {why}.",
        "text": "The finished change touches none of the files that flag watches."},
    "door, no reason": {
        "level": "know", "title": "It was flagged as possibly hard to undo.",
        "text": "The finished change touches none of the files that flag watches."},
    "tests-changed": {
        "level": "know", "title": "It changed {tests} that already existed.",
        "text": "The tests that were already there still pass unchanged."},
    "tests-changed, not passed": {
        "level": "look", "title": "It changed {tests} that already existed.",
        "text": "The tests as they were before fail on the new code, or could not be run. "
                "Read what changed in {files}."},
    "size": {
        "level": "know", "title": "It is a large change: {files}, {lines}.", "text": ""},
    "size, binary": {
        "level": "know",
        "title": "It changes {files} that cannot be read as text, such as an image.",
        "text": ""},
    "size, unknown": {
        "level": "know", "title": "The size of this change is not known.", "text": ""},
    "instructions": {
        "level": "know", "title": "It edited {files}: {lines} added, {deleted} removed.",
        "text": ""},
    "unreviewed-end": {
        "level": "know",
        "title": "The build's last changes were not checked inside the build.",
        "text": "The final review read them."},
    "replayed": {
        "level": "know",
        "title": "This is an earlier build of the item, moved onto a newer main without "
                 "building again.",
        "text": ""},
}
"""The spec's table as data: one entry per concern, and one per variant of
its sentence (after the comma). `ready` picks the entry and fills the marks.
`title` holds at most core.ASK_TITLE_MAX characters and `text` at most
core.ASK_TEXT_MAX once filled: _fill shortens what stands in a mark, never
the sentence round it."""

UNVERIFIED = "Open what failed before you {verb}."
"""The text of checks-failed while the factory's own checks did not pass:
the table's first sentence would then be untrue."""
UNKNOWN = "Something about this pull request needs a look."

STANDING = {
    "mode": "Nothing here needs checking. You merge every change in this project yourself.",
    "route": "Nothing here needs checking. This item was set aside for you to merge when it was "
             "sorted.",
    "class": "Nothing here needs checking. It changes kinds of file you have not cleared the "
             "factory to merge alone.",
}
"""Why the decision is still the operator's when nothing needs a look: one
closing line for the first of SETTINGS on the record."""

AFTER_NOTES = "Add {notes} to {files} (the text is in the detail)."
"""The line after merging for the notes a build left for the project's
instruction files (build.docNotes)."""

_CARRIED = re.compile(r"carried from (\S+) by a merge: (.*)")    # factory_intake._door_onto


def _count(n, one) -> str:
    """`n` things in words: "1 file", "2 files"."""
    return f"{n} {one}" if n == 1 else f"{n} {one}s"


def _start(text, room) -> str:
    """`text`, or as many of its first whole words as fit in `room`
    characters with CUT after them. A word that fills more than half of the
    room is cut inside, so that something of it is left."""
    if len(text) <= room:
        return text
    kept = text[:max(0, room - len(CUT))]
    space = kept.rfind(" ")
    if space >= len(kept) // 2 and not text[len(kept):].startswith(" "):
        kept = kept[:space]
    return (kept.rstrip() + CUT)[:max(0, room)]


def _end(path, room) -> str:
    """`path`, or CUT and the end of it: the file's name is what tells a
    reader which file it is."""
    if len(path) <= room:
        return path
    return CUT + path[len(path) - max(0, room - len(CUT)):] if room > len(CUT) else CUT[:room]


def _listed(names, room, more=0, between=", ") -> str:
    """`names` in a row, then "and N more" for the `more` not among them:
    as many as fit in `room` characters, the first one always, cut to its
    end when it is too long alone."""
    for shown in range(len(names), 0, -1):
        rest = more + len(names) - shown
        said = between.join(names[:shown]) + (f" and {rest} more" if rest else "")
        if len(said) <= room:
            return said
    if not names:
        return ""
    rest = more + len(names) - 1
    tail = f" and {rest} more" if rest else ""
    return _end(names[0], room - len(tail)) + tail


def _cause(why, room) -> str:
    """Why the check that marks a change as hard to undo fired, as a phrase:
    its own short text (factory_doors.match: 'word "publish" in the notes',
    'path api/auth.js') after "the". A flag another item brought when it was
    merged into this one says so, and "groomed" (the item's text as the
    factory suggests it) is said in an everyday word."""
    origin = ""
    found = _CARRIED.fullmatch(why)
    while found:
        origin, why = f", carried over from {found.group(1)}", found.group(2)
        found = _CARRIED.fullmatch(why)
    if why.startswith("path "):
        lead = "the path "
        return lead + _end(why[len("path "):], room - len(lead) - len(origin)) + origin
    why = why.replace(" in the groomed ", " in the suggested ")
    return "the " + _start(why, room - len("the ") - len(origin)) + origin


def _fill(template, most, mark=None, fit=None, **marks) -> str:
    """`template` with its marks filled. The one mark that can be long is
    `mark`, and `fit(room)` gives its text for the characters the rest of
    the sentence leaves of `most`. A text cut at the sentence's own full
    stop keeps CUT and no fourth dot."""
    if mark is not None and "{" + mark + "}" in template:
        room = most - len(template.format(**marks, **{mark: ""}))
        marks[mark] = fit(room)
    return template.format(**marks).replace(CUT + ".", CUT)


def _sentence(key, facts) -> tuple:
    """(the name of the entry in SENTENCES that says this concern, the marks
    that are short, the one that can be long, how it is fitted), or None for
    a key the table does not hold. Facts of a wrong shape are read as
    missing."""
    def text(name):
        return store.one_line(facts.get(name), core.REVIEWED_REASON_MAX)

    def whole(name):
        return facts[name] if _whole(facts.get(name)) else 0

    if key == "checks-failed":
        names = _lines(facts.get("names"), core.CHECK_NAME_MAX)
        if not names:
            return "checks-failed, no name", {}, None, None
        if len(names) + whole("more") == 1:
            return "checks-failed", {}, "name", lambda room: _start(names[0], room)
        return ("checks-failed, several", {}, "names",
                lambda room: _listed(names, room, whole("more")))
    if key == "withheld":
        what = [said.rstrip(".") for said in _lines(facts.get("what"), core.WITHHELD_TEXT_MAX)]
        return ("withheld", {}, "what",
                lambda room: _listed(what, room, between="; ") or "parts of it")
    if key == "escalated":
        if not text("reason"):
            return "escalated, no reason", {}, None, None
        return "escalated", {}, "reason", lambda room: _start(text("reason"), room)
    if key == "not-plain":
        name = "not-plain, several" if whole("count") > 1 else "not-plain"
        return (name, {"n": whole("count")}, "file",
                lambda room: _end(text("file") or "an instruction file", room))
    if key == "unfinished":
        if not text("first"):
            return "unfinished, no text", {}, None, None
        return "unfinished", {}, "first", lambda room: _start(text("first"), room)
    if key == "door":
        why = text("why")
        if facts.get("instructionEdit"):
            files = _lines(str(facts.get("why") or "").split(", "), core.PATH_MAX)
            return ("door, an instruction edit", {}, "files",
                    lambda room: _listed(files, room) or "an instruction file")
        if facts.get("inChange"):
            named = text("name") or "no name was recorded"
            # Two long marks, one in the title and one in the text: the name is cut here.
            marks = {"name": _start(named, core.ASK_TITLE_MAX // 2)}
            if not why:
                return "door, in the change, no reason", marks, None, None
            return "door, in the change", marks, "why", lambda room: _cause(why, room)
        if not why:
            return "door, no reason", {}, None, None
        return "door", {}, "why", lambda room: _cause(why, room)
    if key == "tests-changed":
        files = _lines(facts.get("files"), core.PATH_MAX)
        marks = {"tests": _count(whole("count") or len(files) or 1, "test file")}
        if facts.get("baseTests") == "pass":
            return "tests-changed", marks, None, None
        return ("tests-changed, not passed", marks, "files",
                lambda room: _listed(files, room, whole("more")) or "them")
    if key == "size":
        if not (_whole(facts.get("files")) and _whole(facts.get("lines"))):
            return "size, unknown", {}, None, None
        over = (not _whole(facts.get("maxFiles")) or not _whole(facts.get("maxLines"))
                or facts["files"] > facts["maxFiles"] or facts["lines"] > facts["maxLines"])
        if over:
            return ("size", {"files": _count(facts["files"], "file"),
                             "lines": _count(facts["lines"], "line")}, None, None)
        if whole("binary"):
            return "size, binary", {"files": _count(facts["binary"], "file")}, None, None
        return "size, unknown", {}, None, None
    if key == "instructions":
        edits = _edits({"instructions": facts.get("files")})
        marks = {"lines": _count(sum(e["added"] for e in edits), "line"),
                 "deleted": sum(e["deleted"] for e in edits)}
        return ("instructions", marks, "files",
                lambda room: _listed([e["file"] for e in edits], room) or "an instruction file")
    return (key, {}, None, None) if key in SENTENCES and "," not in key else None


def ready(key, facts, verb) -> dict:
    """The ready-made point for one concern: {"about", "level", "title",
    "text", "by": "code"}, `text` "" where the table has none. `verb` is
    "merge" or "push", what the reader is about to do. A key the table does
    not know (a reason of a later release) is a general look. Never raises."""
    facts = facts if isinstance(facts, dict) else {}
    verb = "push" if verb == "push" else "merge"
    found = _sentence(key, facts) if isinstance(key, str) else None
    if found is None:
        return {"about": key, "level": "look", "title": UNKNOWN, "text": "", "by": "code"}
    name, marks, mark, fit = found
    entry = SENTENCES[name]
    text = entry["text"]
    if key == "checks-failed" and facts.get("verified") is False:
        text = UNVERIFIED
    return {"about": key,
            "level": "look" if always_look(key, facts) else entry["level"],
            "title": _fill(entry["title"], core.ASK_TITLE_MAX, mark, fit, verb=verb, **marks),
            "text": _fill(text, core.ASK_TEXT_MAX, mark, fit, verb=verb, **marks),
            "by": "code"}
```

- [ ] **Step 4: Run the tests.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_asks_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_modules_test.py"
```

Expected: `Ran 27 tests`, `OK`; `Ran 2 tests`, `OK`.

- [ ] **Step 5: Commit.**

```bash
git add -- skills/new-product-backlog/scripts/factory_asks.py tests/new_product_backlog_factory_asks_test.py tests/new_product_backlog_factory_modules_test.py
git commit -m "feat(factory): the concerns of a pull request, said in ready-made sentences" -m "- factory_asks.concerns finds what a reader of a pull request may need to
  know, from the row and the config; outcomes and late find what the review
  raised and what came after it
- ready says each in everyday words, one table (SENTENCES), with what to do;
  a test holds every sentence free of the factory's own words and within
  the limits, however long a path or a name is
- the module imports core and factory_store only, runs no git and never
  raises on a row; nothing uses it yet" -m "Co-Authored-By: <your own model's name> <noreply@anthropic.com>" -- skills/new-product-backlog/scripts/factory_asks.py tests/new_product_backlog_factory_asks_test.py tests/new_product_backlog_factory_modules_test.py
```

---

### Task 3: `factory_asks.py`: what is kept, what is shown

**Files:**
- Modify: `S/factory_asks.py` (append at the end of the file, after `ready`)
- Test: `T/new_product_backlog_factory_asks_test.py` (three classes at the end)

**Interfaces:**
- Consumes:
  - Task 1: the `core.ASK_*` constants, `core.is_plain_line(text, most) -> bool`, `core._validate_ask(ask, p) -> list` (in a test).
  - Task 2, in the same module: `concerns(item, cfg, withheld=None)`, `outcomes(reviewed)`, `late(pr)`, `always_look(key, facts)`, `facts_for(key, item, cfg)`, `ready(key, facts, verb)`, `SETTINGS`, `STANDING`, `AFTER_NOTES`, and the helpers `_obj`, `_rec`, `_whole`, `_dicts`, `_files`, `_count`, `_start`, `_listed`, `_fill`. In the test file: `row`, `config`, `WRONG`, `WHY`, `EDIT`.
- Produces, in `factory_asks`:
  - `kept(ask, keys) -> tuple`: `(the ask to store or None, how many parts were left out)`;
  - `pull_ask(item, cfg) -> dict` with exactly `verb`, `changed`, `changedBy`, `look`, `know`, `after`, `standing`, `detail`; a point is `{"about", "title", "text", "by"}`;
  - `lines(ask) -> list` of `[kind, text]`, kinds `changed`, `head`, `point`, `more`, `know`, `after`, `standing`, `detail`;
  - `look_count(ask) -> int`; `_plain(text, most) -> bool`.

**What this does and why.** `kept` is the spec's "Kept, never refused": a review that passed and was paid for is never thrown away for a sentence, so each part that is not well-formed is left out alone. Nothing is cut to fit, because half a sentence can say the opposite. `pull_ask` is "What is shown": the review's points where their concern is still in force, ready-made ones for the rest, and code's own order where being wrong is costly. `lines` gives the display order once, for the command line and (through a test) the tab.

**What must not change.** Task 2's functions. `pull_ask` runs for every pull request on each refresh of the tab: it stays free of git and files. It never raises on a row, whatever arrived with a pull, so it passes the stored ask through `kept` again.

- [ ] **Step 1: Write the failing tests.** In `T/new_product_backlog_factory_asks_test.py`, directly before `if __name__ == "__main__":`, add

```python
def point(about="own", level="look", title="A title.", text="A text.") -> dict:
    found = {"about": about, "level": level, "title": title, "text": text}
    return {k: v for k, v in found.items() if v is not None}


class KeptTest(unittest.TestCase):
    KEYS = ("door", "size", "escalated")

    def test_a_well_formed_ask_is_kept_whole(self):
        ask = {"changed": "The page has a new button.",
               "points": [point("door"), point("size", "know", text=None), point()],
               "after": ["Tell the team."]}
        given = copy.deepcopy(ask)
        self.assertEqual(asks.kept(ask, self.KEYS), (ask, 0))
        self.assertEqual(ask, given)                        # nothing given is changed
        for part in ask:
            self.assertEqual(asks.kept({part: ask[part]}, self.KEYS), ({part: ask[part]}, 0))

    def test_what_is_not_an_object_is_one_part_left_out(self):
        for ask in (None, [], "text", 5, True):
            self.assertEqual(asks.kept(ask, self.KEYS), (None, 1))

    def test_an_ask_with_nothing_in_it_stores_nothing(self):
        for ask in ({}, {"points": []}, {"after": []}, {"points": [], "after": []}):
            self.assertEqual(asks.kept(ask, self.KEYS), (None, 0))

    def test_changed_at_its_limit_and_one_past(self):
        self.assertEqual(asks.kept({"changed": "c" * 400}, ()), ({"changed": "c" * 400}, 0))
        for bad in ("c" * 401, "", "  ", "two\nlines", "a\u202eb", "\ud800", "```", None, 5):
            with self.subTest(bad=repr(bad)[:20]):
                self.assertEqual(asks.kept({"changed": bad, "after": ["a"]}, ()),
                                 ({"after": ["a"]}, 1))

    def test_a_points_texts_at_their_limits_and_one_past(self):
        most = point(title="t" * 140, text="x" * 300)
        self.assertEqual(asks.kept({"points": [most]}, ()), ({"points": [most]}, 0))
        for bad in (point(title="t" * 141), point(text="x" * 301), point(title=""),
                    point(title="a\tb"), point(text="a\nb"), point(text=5), point(title=None),
                    point(level="know", text="x" * 301), point(level="know", text=None, title=7)):
            with self.subTest(bad=str(bad)[:60]):
                self.assertEqual(asks.kept({"points": [bad]}, ()), (None, 1))

    def test_a_look_needs_a_text_and_a_know_does_not(self):
        for text in (None, ""):
            self.assertEqual(asks.kept({"points": [point(text=text)]}, ()), (None, 1))
            self.assertEqual(asks.kept({"points": [point(level="know", text=text)]}, ()),
                             ({"points": [{"about": "own", "level": "know",
                                           "title": "A title."}]}, 0))

    def test_a_point_of_another_shape_is_left_out_alone(self):
        good = point()
        for bad in (None, "x", [], {}, dict(good, extra=1), point(about=None), point(level=None),
                    point("mode"), point("withheld"), point("base-moved"), point(["door"]),
                    point(level="blocker"), point(level=["look"])):
            with self.subTest(bad=str(bad)[:60]):
                self.assertEqual(asks.kept({"points": [bad, good]}, self.KEYS),
                                 ({"points": [good]}, 1))
        # A key nothing stored may be about is not kept, whoever names it.
        self.assertEqual(asks.kept({"points": [point("base-moved")]}, ["base-moved"]), (None, 1))

    def test_the_first_well_formed_point_about_a_concern_stays(self):
        first, second = point("door", title="First."), point("door", title="Second.")
        self.assertEqual(asks.kept({"points": [first, second]}, self.KEYS),
                         ({"points": [first]}, 1))
        self.assertEqual(asks.kept({"points": [dict(first, title=""), second]}, self.KEYS),
                         ({"points": [second]}, 1))

    def test_the_counts_at_their_limits_and_one_past(self):
        own = [point(title=f"{n}.") for n in range(4)]
        self.assertEqual(asks.kept({"points": own[:3]}, ()), ({"points": own[:3]}, 0))
        self.assertEqual(asks.kept({"points": own}, ()), ({"points": own[:3]}, 1))
        about = core.ASK_ABOUT[:-1]
        self.assertEqual(len(about), 11)
        many = [point(key) for key in about]
        self.assertEqual(asks.kept({"points": many[:10]}, about), ({"points": many[:10]}, 0))
        self.assertEqual(asks.kept({"points": many}, about), ({"points": many[:10]}, 1))
        # A point left out uses up no place.
        self.assertEqual(asks.kept({"points": [None] * 20 + own[:3]}, ()),
                         ({"points": own[:3]}, 20))

    def test_after_at_its_limits_and_one_past(self):
        lines = ["a" * 200, "b", "c"]
        self.assertEqual(asks.kept({"after": lines}, ()), ({"after": lines}, 0))
        self.assertEqual(asks.kept({"after": lines + ["d"]}, ()), ({"after": lines}, 1))
        self.assertEqual(asks.kept({"after": ["a" * 201, "", 5, None, "b"]}, ()),
                         ({"after": ["b"]}, 4))

    def test_a_list_that_is_none_is_one_part_left_out(self):
        for value in ("x", {"about": "own"}, None, 5):
            self.assertEqual(asks.kept({"points": value, "after": value, "changed": "c"}, ()),
                             ({"changed": "c"}, 2))

    def test_core_accepts_whatever_is_kept(self):
        broken = {"changed": "c" * 400, "extra": 1, "after": ["a", 5, "b", "c", "d"],
                  "points": [point(k) for k in core.ASK_ABOUT] + [point(), None, point("door")]}
        for ask in (broken, *WRONG, *({"points": w} for w in WRONG),
                    *({"after": w} for w in WRONG)):
            found, dropped = asks.kept(ask, core.ASK_ABOUT)
            self.assertGreaterEqual(dropped, 0)
            if found is not None:
                self.assertEqual(core._validate_ask(found, "ask"), [])


class PullAskTest(unittest.TestCase):
    def shown(self, cfg=None, **records):
        return asks.pull_ask(row(**records), cfg or config())

    def abouts(self, points):
        return [(p["about"], p["by"]) for p in points]

    def test_a_quiet_pull_request(self):
        self.assertEqual(self.shown(), {
            "verb": "merge", "changed": "Added an Export button.", "changedBy": "build",
            "look": [], "know": [], "after": [], "standing": asks.STANDING["mode"],
            "detail": {"choices": 0, "decisions": 0, "assumptions": 0, "leftOut": 0}})

    def test_a_row_from_before_the_release_gets_a_whole_ask(self):
        ask = self.shown(
            build={"files": 11, "testsChanged": ["tests/a_test.py"]},
            verify={"baseTests": "pass"},
            triage={"door": {"name": "deploy", "matched": WHY}},
            pr={"why": ["mode", "door", "size", "checks-failed", "base-moved"],
                "seen": {"failed": ["Build"]}})
        self.assertEqual(self.abouts(ask["look"]), [("base-moved", "code"),
                                                    ("checks-failed", "code")])
        self.assertEqual(ask["look"][1]["title"], 'GitHub\'s "Build" check failed on this change.')
        self.assertEqual(self.abouts(ask["know"]),
                         [("door", "code"), ("tests-changed", "code"), ("size", "code")])
        self.assertIsNone(ask["standing"])
        for shown in ask["look"] + ask["know"]:
            self.assertEqual(set(shown), {"about", "title", "text", "by"})

    def test_the_order_of_what_needs_a_look(self):
        said = {"points": [point("own", title="Own."), point("size", title="Size."),
                           point("withheld", "know", "Withheld.", None)]}
        ask = self.shown(build={"files": 11, "triedToPush": True, "replayed": True},
                         reviewed={"verdict": "escalate", "withheld": ["a.png"], "ask": said},
                         pr={"why": ["refused", "verify"]})
        self.assertEqual(self.abouts(ask["look"]),
                         [("verify", "code"), ("refused", "code"),        # later, in their order
                          ("own", "review"), ("size", "review"), ("withheld", "review"),
                          ("tried-to-push", "code"), ("escalated", "code")])      # the gaps
        self.assertEqual(ask["look"][4], {"about": "withheld", "title": "Withheld.", "text": "",
                                          "by": "review"})
        self.assertEqual(self.abouts(ask["know"]), [("replayed", "code")])

    def test_the_order_of_what_is_good_to_know(self):
        said = {"points": [point("replayed", "know"), point("own", "know", text=None),
                           point("door", "know")]}
        ask = self.shown(build={"files": 11, "replayed": True},
                         triage={"door": {"name": "deploy", "matched": WHY}},
                         reviewed={"ask": said})
        self.assertEqual(self.abouts(ask["know"]),
                         [("replayed", "review"), ("own", "review"), ("door", "review"),
                          ("size", "code")])
        self.assertEqual(ask["know"][1]["text"], "")
        self.assertEqual(ask["look"], [])
        self.assertEqual(ask["standing"], asks.STANDING["mode"])

    def test_code_decides_where_being_wrong_is_costly(self):
        inside = {"name": "deploy", "matched": "path ci.yml"}
        cases = (
            ("withheld", {"reviewed": {"withheld": ["x"]}}),
            ("escalated", {"reviewed": {"verdict": "escalate"}}),
            ("not-plain", {"reviewed": {"notPlain": [{"file": "CLAUDE.md"}]}}),
            ("unfinished", {"reviewed": {"unfinished": ["x"]}}),
            ("tried-to-push", {"build": {"triedToPush": True}}),
            ("door", {"build": {"door": inside}}),
            ("door", {"build": {"instructions": [EDIT]}}),
            ("tests-changed", {"build": {"testsChanged": ["a"]}, "verify": {"baseTests": "fail"}}),
            ("tests-changed", {"build": {"testsChanged": ["a"]}}))
        for key, records in cases:
            with self.subTest(key=key, records=str(records)[:60]):
                records = copy.deepcopy(records)
                self.assertEqual(self.abouts(self.shown(**records)["look"]), [(key, "code")])
                records.setdefault("reviewed", {})["ask"] = {"points": [point(key, "know")]}
                ask = self.shown(**records)
                self.assertEqual(self.abouts(ask["look"]), [(key, "review")])
                self.assertEqual(ask["know"], [])
        # Elsewhere the review decides, both ways.
        for level, other in (("look", "know"), ("know", "look")):
            ask = self.shown(build={"files": 11},
                             reviewed={"ask": {"points": [point("size", level)]}})
            self.assertEqual(self.abouts(ask[level]), [("size", "review")])
            self.assertEqual(ask[other], [])

    def test_a_point_is_shown_only_while_its_concern_is_in_force(self):
        said = {"ask": {"points": [point("size"), point("instructions", "know")]}}
        big = {"files": 11, "instructions": [EDIT]}
        ask = self.shown(config("edit"), build=big, reviewed=said)
        self.assertEqual(self.abouts(ask["look"] + ask["know"]),
                         [("size", "review"), ("instructions", "review")])
        ask = self.shown(config("notes", maxFiles=50), build=big, reviewed=said)
        self.assertEqual(self.abouts(ask["look"] + ask["know"]), [("door", "code")])

    def test_the_verb(self):
        for pr, verb in (({"state": "open"}, "merge"), ({"state": "merged"}, "merge"),
                         ({"state": "local"}, "push"), ({"state": None}, "push")):
            item = row(pr=pr, build={"triedToPush": True, "door": {"name": "x", "matched": ""}})
            ask = asks.pull_ask(item, config())
            self.assertEqual(ask["verb"], verb)
            self.assertIn(f"before you {verb}.", ask["look"][0]["text"])
        item = row()
        del item["factory"]["pr"]
        self.assertEqual(asks.pull_ask(item, config())["verb"], "push")

    def test_what_changed(self):
        def changed(summary, **reviewed):
            ask = self.shown(build={"summary": summary}, reviewed=reviewed)
            return ask["changed"], ask["changedBy"]
        self.assertEqual(changed("x", ask={"changed": "By the review."}),
                         ("By the review.", "review"))
        self.assertEqual(changed("One line,\n  then more"), ("One line, then more", "build"))
        self.assertEqual(changed("s" * 400), ("s" * 400, "build"))
        # Whole sentences only, a sentence that ends exactly at the limit included.
        self.assertEqual(changed("a" * 399 + ". Second."), ("a" * 399 + ".", "build"))
        self.assertEqual(changed("One! Two? " + "a" * 390 + ". Four."), ("One! Two?", "build"))
        self.assertEqual(changed("In v1.2 it works. " + "a" * 400), ("In v1.2 it works.", "build"))
        # The first sentence alone is too long: its first words.
        text, by = changed("word " * 100 + "end. Then.")
        self.assertEqual((text, by), ("word " * 78 + "word...", "build"))
        self.assertLessEqual(len(text), core.ASK_CHANGED_MAX)
        self.assertEqual(len(changed("a" * 401)[0]), 400)
        for none in (None, "", " \n ", 5):
            self.assertEqual(changed(none), ("The build gave no summary.", "code"))

    def test_after_merging(self):
        note = {"file": "CLAUDE.md", "text": "The timeout has one owner."}
        notes = {"docNotes": [note]}
        self.assertEqual(self.shown(build=notes)["after"],
                         ["Add 1 note to CLAUDE.md (the text is in the detail)."])
        two = {"docNotes": [note, note, dict(note, file="docs/AGENTS.md")]}
        self.assertEqual(self.shown(build=two)["after"],
                         ["Add 3 notes to CLAUDE.md, docs/AGENTS.md (the text is in the "
                          "detail)."])
        self.assertEqual(self.shown(build=notes, reviewed={"ask": {"after": ["Mine."]}})["after"],
                         ["Mine."])
        long = {"docNotes": [dict(note, file=c + "f" * 299) for c in "abc"]}
        self.assertLessEqual(len(self.shown(build=long)["after"][0]), core.ASK_AFTER_MAX)

    def test_the_standing_line(self):
        for why, key in ((["mode", "route", "class"], "mode"), (["class", "route"], "route"),
                         (["class"], "class"), (["door"], None), ([], None)):
            self.assertEqual(self.shown(pr={"why": why})["standing"],
                             asks.STANDING[key] if key else None, why)
        self.assertIsNone(self.shown(pr={"why": ["mode", "refused"]})["standing"])
        # Something good to know does not take the line away.
        self.assertEqual(self.shown(build={"replayed": True})["standing"], asks.STANDING["mode"])

    def test_the_detail_counts_what_the_pull_requests_text_lists(self):
        left = {"kind": "docs", "name": "the README", "status": "left-out"}
        item = row(build={"choices": [{}, {"question": "q"}, "x"],
                          "followUps": ["one", "two", 5],
                          "surfaces": [left, dict(left, status="changed"), dict(left, name=5)]},
                   decisions=[{}, None], assumptions=[{}, {}, {}, "x"])
        self.assertEqual(asks.pull_ask(item, config())["detail"],
                         {"choices": 2, "decisions": 1, "assumptions": 3, "leftOut": 3})

    def test_rows_of_wrong_shapes_raise_nothing(self):
        whole = {"verb", "changed", "changedBy", "look", "know", "after", "standing", "detail"}
        for value in WRONG:
            items = [value, {"factory": value}, row(decisions=value, assumptions=value)]
            for record in ("build", "reviewed", "triage", "verify", "pr"):
                items.append({"factory": {record: value}})
            for key in ("summary", "choices", "followUps", "surfaces", "docNotes", "door"):
                items.append(row(build={key: value}))
            items += [row(reviewed={"ask": value}), row(reviewed={"ask": {"points": value}}),
                      row(pr={"why": value}), row(pr={"state": value})]
            for item in items:
                with self.subTest(item=repr(item)[:90]):
                    ask = asks.pull_ask(item, config())
                    self.assertEqual(set(ask), whole)
                    self.assertTrue(core.is_plain_line(ask["changed"], core.ASK_CHANGED_MAX))
                    asks.lines(ask)


class LinesTest(unittest.TestCase):
    ASK = {"verb": "merge", "changed": "The page has a new button.", "changedBy": "review",
           "look": [{"about": "own", "title": "First.", "text": "Do this.", "by": "review"},
                    {"about": "withheld", "title": "Second.", "text": "", "by": "review"}],
           "know": [{"about": "size", "title": "Large.", "text": "", "by": "code"},
                    {"about": "door", "title": "Flagged.", "text": "By a word.", "by": "code"}],
           "after": ["Tell the team.", "Close the ticket."], "standing": None,
           "detail": {"choices": 4, "decisions": 1, "assumptions": 3, "leftOut": 2}}

    def test_the_whole_ask_in_order(self):
        self.assertEqual(asks.lines(self.ASK), [
            ["changed", "The page has a new button."],
            ["head", "Before you merge, look at 2 things"],
            ["point", "1. First."], ["more", "Do this."], ["point", "2. Second."],
            ["head", "Good to know, no action needed"],
            ["know", "Large."], ["know", "Flagged. By a word."],
            ["head", "After merging"],
            ["after", "Tell the team."], ["after", "Close the ticket."],
            ["detail", "Full detail: 4 choices, 1 decision, 3 assumptions, 2 left out"]])

    def test_one_thing_and_the_verb_push(self):
        ask = dict(self.ASK, verb="push", look=self.ASK["look"][:1])
        self.assertIn(["head", "Before you push, look at 1 thing"], asks.lines(ask))

    def test_a_section_with_nothing_in_it_has_no_heading(self):
        ask = dict(self.ASK, look=[], know=[], after=[], standing="Nothing here needs checking.",
                   detail={"choices": 0, "decisions": 0, "assumptions": 0, "leftOut": 0})
        self.assertEqual(asks.lines(ask), [["changed", "The page has a new button."],
                                           ["standing", "Nothing here needs checking."]])

    def test_the_detail_line(self):
        def detail(*counts):
            keys = ("choices", "decisions", "assumptions", "leftOut")
            return asks.lines({"detail": dict(zip(keys, counts))})
        self.assertEqual(detail(1, 2, 1, 1),
                         [["detail", "Full detail: 1 choice, 2 decisions, 1 assumption, "
                                     "1 left out"]])
        self.assertEqual(detail(0, 0, 0, 5), [["detail", "Full detail: 5 left out"]])
        self.assertEqual(detail(0, 0, 0, 0), [])

    def test_the_count_is_the_one_in_the_heading(self):
        self.assertEqual(asks.look_count(self.ASK), 2)
        self.assertEqual(asks.look_count(dict(self.ASK, look=[])), 0)
        ask = dict(self.ASK, look=[None, {}, {"title": 5}, {"title": "One."}])
        self.assertEqual(asks.look_count(ask), 1)
        self.assertIn(["head", "Before you merge, look at 1 thing"], asks.lines(ask))

    def test_an_ask_of_a_wrong_shape_raises_nothing(self):
        for value in WRONG:
            self.assertEqual(asks.look_count(value), 0)
            for ask in (value, dict.fromkeys(self.ASK, value)):
                with self.subTest(ask=repr(ask)[:60]):
                    for pair in asks.lines(ask):
                        self.assertTrue(isinstance(pair, list) and len(pair) == 2
                                        and all(isinstance(t, str) for t in pair), pair)
        for ask in (None, [], "x", 5):
            self.assertEqual(asks.lines(ask), [])
```

- [ ] **Step 2: Run them and see them fail.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_asks_test.py"
```

Expected: `FAILED`, every error an `AttributeError: module 'factory_asks' has no attribute` followed by `'kept'`, `'pull_ask'`, `'lines'` or `'look_count'`. The 27 tests of Task 2 still pass.

- [ ] **Step 3: Write the code.** Append to the end of `S/factory_asks.py` (two empty lines after `ready`):

```python
# ------------------------------------------- what is kept of a model's ask ----

def _plain(text, most) -> bool:
    """Whether `text` is one plain line of 1 to `most` characters: what
    core asks of a stored ask (core.is_plain_line), so that nothing kept
    here is refused when the row is saved."""
    return core.is_plain_line(text, most)


def _kept_point(point, keys):
    """A review's point as it is stored, or None when any part of it is not
    well-formed. A `know` whose text is empty is stored without one."""
    if not (isinstance(point, dict) and {"about", "level", "title"} <= set(point)
            and set(point) <= {"about", "level", "title", "text"}):
        return None
    about, level = point["about"], point["level"]
    if not (isinstance(about, str) and about in core.ASK_ABOUT
            and (about == core.ASK_OWN or about in keys)
            and isinstance(level, str) and level in core.ASK_LEVELS
            and _plain(point["title"], core.ASK_TITLE_MAX)):
        return None
    said = {"about": about, "level": level, "title": point["title"]}
    if point.get("text", "") == "":
        return said if level == "know" else None
    return dict(said, text=point["text"]) if _plain(point["text"], core.ASK_TEXT_MAX) else None


def kept(ask, keys) -> tuple:
    """(what is stored of the `ask` a review returned, or None when nothing
    is, how many parts were left out). `keys` are the concerns a point may
    be about; `own` always may be.

    Kept, never refused: the review passed and was paid for, so a sentence
    that is not well-formed is left out by itself and a ready-made one takes
    its place. Nothing is cut to fit, because half a sentence can say the
    opposite of the whole one. A part left out uses up no count: of two
    points about one concern the first well-formed one stays. Never raises."""
    if not isinstance(ask, dict):
        return None, 1
    keys = [key for key in keys if isinstance(key, str)]
    found, dropped = {}, 0
    if "changed" in ask:
        if _plain(ask["changed"], core.ASK_CHANGED_MAX):
            found["changed"] = ask["changed"]
        else:
            dropped += 1
    points = []
    given = ask.get("points", [])
    for point in given if isinstance(given, list) else [None]:
        said = _kept_point(point, keys)
        abouts = [p["about"] for p in points]
        most = core.ASK_OWN_MAX if said and said["about"] == core.ASK_OWN else 1
        if said and len(points) < core.ASK_POINTS_MAX and abouts.count(said["about"]) < most:
            points.append(said)
        else:
            dropped += 1
    after = []
    given = ask.get("after", [])
    for line in given if isinstance(given, list) else [None]:
        if len(after) < core.ASK_AFTERS_MAX and _plain(line, core.ASK_AFTER_MAX):
            after.append(line)
        else:
            dropped += 1
    if points:
        found["points"] = points
    if after:
        found["after"] = after
    return found or None, dropped


# ----------------------------------------------------------- what is shown ----

NO_SUMMARY = "The build gave no summary."
_SENTENCE_END = re.compile(r"[.!?](?= )")


def _first_sentences(text, most) -> str:
    """`text`, or as many of its first whole sentences as fit in `most`
    characters; when the first alone does not fit, its first words and CUT."""
    if len(text) <= most:
        return text
    ends = [found.end() for found in _SENTENCE_END.finditer(text) if found.end() <= most]
    return text[:ends[-1]] if ends else _start(text, most)


def _changed(built, said) -> tuple:
    """(what changed, who says so)."""
    if "changed" in said:
        return said["changed"], "review"
    summary = store.one_line(built.get("summary"), core.SUMMARY_MAX)
    if summary:
        return _first_sentences(summary, core.ASK_CHANGED_MAX), "build"
    return NO_SUMMARY, "code"


def _after(built, said) -> list:
    """What is left to do after merging: the review's lines, else one line
    for the notes the build left for the project's instruction files."""
    if said.get("after"):
        return list(said["after"])
    notes = [note for note in _dicts(built.get("docNotes"))
             if store.one_line(note.get("file")) and store.one_line(note.get("text"))
             ][:core.DOC_NOTES_MAX]
    if not notes:
        return []
    return [_fill(AFTER_NOTES, core.ASK_AFTER_MAX, "files",
                  lambda room: _listed(_files(notes), room), notes=_count(len(notes), "note"))]


def _detail(obj) -> dict:
    """How much stands in the detail, each counted as factory_merge.body
    lists it."""
    built = _rec(obj, "build")
    ups = built.get("followUps")
    left = [s for s in _dicts(built.get("surfaces"))
            if s.get("status") == "left-out" and isinstance(s.get("kind"), str)
            and isinstance(s.get("name"), str)][:core.SURFACES_MAX]
    return {"choices": len(_dicts(built.get("choices"))),
            "decisions": len(_dicts(obj.get("decisions"))),
            "assumptions": len(_dicts(obj.get("assumptions"))),
            "leftOut": len(left) + len([up for up in ups if isinstance(up, str)]
                                       if isinstance(ups, list) else [])}


def pull_ask(item, cfg) -> dict:
    """The ask of an item's pull request as it is shown now: {"verb",
    "changed", "changedBy", "look", "know", "after", "standing", "detail"},
    a point {"about", "title", "text", "by"}.

    `look`: a ready-made point for each concern that came after the review,
    then the review's points that need a look (it said so, or code does:
    always_look), then a ready-made one for each such concern it wrote
    nothing about. `know`: the review's other points, then a ready-made one
    for each concern left. A review's point is shown only while its concern
    is in force. `standing` says why the decision is still the operator's,
    and only when nothing needs a look.

    The stored ask goes through `kept` again, because a row can arrive with
    a pull. Pure and cheap (the tab asks for it on every refresh); never
    raises. Nothing here is made safe for GitHub or a terminal: each place
    that shows it does that."""
    obj = _obj(item)
    built, reviewed, pr = _rec(obj, "build"), _rec(obj, "reviewed"), _rec(obj, "pr")
    verb = "push" if pr.get("state", "local") == "local" else "merge"
    force = {found["key"]: found["facts"] for found in concerns(item, cfg)}
    force.update((key, facts_for(key, item, cfg)) for key in outcomes(reviewed))
    said = kept(reviewed["ask"], list(force))[0] or {} if "ask" in reviewed else {}
    look = [ready(key, facts_for(key, item, cfg), verb) for key in late(pr)]
    know, covered = [], set()
    for point in said.get("points", []):
        about = point["about"]
        covered.add(about)
        needs = point["level"] == "look" or (about in force and always_look(about, force[about]))
        (look if needs else know).append(dict(point, by="review"))
    for key, facts in force.items():
        if key not in covered:
            point = ready(key, facts, verb)
            (look if point["level"] == "look" else know).append(point)
    changed, by = _changed(built, said)
    why = pr.get("why") if isinstance(pr.get("why"), list) else []
    standing = next((STANDING[key] for key in SETTINGS if key in why), None)

    def shown(points):
        return [{"about": p["about"], "title": p["title"], "text": p.get("text", ""),
                 "by": p["by"]} for p in points]

    return {"verb": verb, "changed": changed, "changedBy": by, "look": shown(look),
            "know": shown(know), "after": _after(built, said),
            "standing": None if look else standing, "detail": _detail(obj)}


DETAIL_WORDS = (("choices", "choice", "choices"), ("decisions", "decision", "decisions"),
                ("assumptions", "assumption", "assumptions"), ("leftOut", "left out", "left out"))


def _text(value) -> str:
    return value if isinstance(value, str) else ""


def _points(ask, name) -> list:
    """The points of a list of the ask that have a title."""
    found = ask.get(name) if isinstance(ask, dict) else None
    return [point for point in _dicts(found) if _text(point.get("title"))]


def look_count(ask) -> int:
    """How many things the ask asks its reader to look at: the number its
    heading says. 0 for an ask of a wrong shape."""
    return len(_points(ask, "look"))


def lines(ask) -> list:
    """The ask as [kind, text] pairs in the order they are shown, for the
    command line and the tab (whose fxAskLines gives the same pairs):
    `changed`, `head` (a section's heading; a section with nothing in it has
    none), `point` (numbered) and `more` (its text), `know`, `after`,
    `standing`, `detail`. Never raises: what has a wrong shape is left out."""
    if not isinstance(ask, dict):
        return []
    out = []
    if _text(ask.get("changed")):
        out.append(["changed", ask["changed"]])
    look = _points(ask, "look")
    if look:
        verb = "push" if ask.get("verb") == "push" else "merge"
        out.append(["head", f"Before you {verb}, look at {_count(len(look), 'thing')}"])
    for n, point in enumerate(look, 1):
        out.append(["point", f"{n}. {point['title']}"])
        if _text(point.get("text")):
            out.append(["more", point["text"]])
    know = _points(ask, "know")
    if know:
        out.append(["head", "Good to know, no action needed"])
    for point in know:
        text = _text(point.get("text"))
        out.append(["know", f"{point['title']} {text}" if text else point["title"]])
    after = ask.get("after")
    after = [line for line in after if _text(line)] if isinstance(after, list) else []
    if after:
        out.append(["head", "After merging"])
    out.extend(["after", line] for line in after)
    if _text(ask.get("standing")):
        out.append(["standing", ask["standing"]])
    detail = _rec(ask, "detail")
    counts = [f"{detail[key]} {one if detail[key] == 1 else many}"
              for key, one, many in DETAIL_WORDS if _whole(detail.get(key)) and detail[key]]
    if counts:
        out.append(["detail", "Full detail: " + ", ".join(counts)])
    return out
```

- [ ] **Step 4: Run the tests.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_asks_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_modules_test.py"
```

Expected: `Ran 57 tests`, `OK`; `Ran 2 tests`, `OK`.

- [ ] **Step 5: Commit.**

```bash
git add -- skills/new-product-backlog/scripts/factory_asks.py tests/new_product_backlog_factory_asks_test.py
git commit -m "feat(factory): what is kept of a review's ask, and the ask as it is shown" -m "- kept leaves out each part of a model's ask that is not well-formed, by
  itself, cuts nothing to fit and counts what it left out
- pull_ask puts first what needs a look: what came after the review, then
  the review's points, then a ready-made one for each concern it missed;
  code decides the weight where being wrong is costly
- a point is shown only while its concern is in force, and a row reviewed
  before this gets a whole ask from the ready-made sentences
- lines gives the display order once; nothing shows it yet" -m "Co-Authored-By: <your own model's name> <noreply@anthropic.com>" -- skills/new-product-backlog/scripts/factory_asks.py tests/new_product_backlog_factory_asks_test.py
```

---

### Task 4: The review writes the ask

**Files:**
- Create: `S/factory_prompts/voice.md`
- Modify: `S/factory_prompts/review.md` (the list under "What to read"; a new section "Write the ask" between "How to review" and "What to return"; one field in "What to return")
- Modify: `S/factory_prompts/instructions_notes.md` (the paragraph above its first section, which reaches no prompt)
- Modify: `S/factory_stages.py` (`VOICE_MARK` after `SECTION_START`, line 76; new `_voiced`; `filled`, line 115)
- Modify: `S/factory_review.py` (the module's docstring; the imports; `REVIEW_SCHEMA`, line 180; `review_spec`'s docstring; `review_input`, line 835; `review_validate`'s docstring, line 1004; new `_ask_fits` and `_kept_ask`; `review_next`, line 1122)
- Create: `T/fixtures/prompts_notes/review.md`. Delete: `T/fixtures/prompts_0_18_1/review.md`
- Test: `T/new_product_backlog_factory_stages_test.py`, `T/new_product_backlog_factory_review_test.py`

**Interfaces:**
- Consumes:
  - From Task 1, in `core`: `ASK_CHANGED_MAX` (400), `ASK_TITLE_MAX` (140), `ASK_TEXT_MAX` (300), `ASK_AFTER_MAX` (200), `ASK_POINTS_MAX` (10), `ASK_OWN_MAX` (3), `ASK_AFTERS_MAX` (3), `ASK_LEVELS` (`("look", "know")`), `ASK_ABOUT`, `ASK_SCHEMA_VERSION` (9). `core._validate_reviewed` accepts an optional `ask` of the kept shape.
  - From Task 2, in `factory_asks`: `GIVEN`, `OUTCOMES`, `FACTORY_WORDS`, `concerns(item, cfg, withheld=None) -> [{"key", "facts"}]`, `outcomes(reviewed) -> [key]`, `always_look(key, facts) -> bool`, `_plain(text, most) -> bool`.
  - From Task 3, in `factory_asks`: `kept(ask, keys) -> (kept_ask_or_None, dropped)`.
- Produces:
  - `S/factory_prompts/voice.md`, and `stages.VOICE_MARK = "{voice}"`: a line of a prompt that is exactly this is replaced by the lines of `voice.md` by `stages.filled(name, mode)`, in every mode. A prompt may hold it at most once (`ValueError`). A prompt without it is unchanged.
  - `REVIEW_SCHEMA["properties"]["ask"]`, a shape without any limit, not in `required`.
  - The review's `input.json` holds `concerns`.
  - `reviewed.ask` on the row of a review that passed or escalated, and in the `reviewed` event `"ask": {"points": <kept points>, "dropped": <parts left out>}` when the result held an `ask`.

**What this does and why.** The reviewing model writes the ask in the run it already has (the spec's "What the review returns", "Kept, never refused" and "The prompt"). It is told what code found (`concerns`), how to write for the person who decides (`voice.md`, the spec's "The voice" as instructions to a model), and which parts to write. `review_next` stores what `factory_asks.kept` returns. The voice is one file, because in 0.21.0 two more prompts carry it.

**The schema gives the ask its shape and no limit.** This replaces the head's "`about` is an enum of `core.ASK_ABOUT`" and "the spec's shape": inside `ask` there is no `required`, `enum`, length, count or `additionalProperties`. The CLI is given this schema, and what it does with a result that breaks a limit is unmeasured. The prompt names every field, every value of `about` and `level` and every limit, and says that a text over its limit is left out. `asks.kept` bounds and filters. Tests tie the prompt to the schema's field names and to `core.ASK_ABOUT`, `core.ASK_LEVELS` and each `core.ASK_*` limit.

A bad ask never costs a review: a review that passed was paid for, and a sentence is no reason to throw it away. So `review_validate` says nothing about `ask`, whatever its shape, and a row that has no room for an ask keeps its review without one.

**What must not change.**
- What a review decides: the stage, the pull-request record, `person_merges`, the evidence of a `changes`. A test compares the whole answer with and without an `ask`.
- `review_validate`'s answers for every other field. Only its docstring changes.
- The five `{instructions}` lines of `review.md`: their number and their order. `instructions_notes.md` and `instructions_edit.md` keep five parts for `review`. The new section holds no such line.
- The other four prompts and their copies under `T/fixtures/prompts_0_18_1/`: byte for byte as they are.
- `T/new_product_backlog_factory_build_test.py` names that folder too, but reads only `build`, `build_full` and the two role prompts from it. It needs no change.
- `review_next` runs inside the backlog's write lock: no git, no slow work there. `factory_asks` does neither.

**The text on the ask is one text for both modes.** While `stages.build.instructions` is `notes`, a review is asked for no `notPlain`; in `edit` it must give it. So the new section never names that field: it says "where "What to return" asks you for such lines".

- [ ] **Step 1: Write the failing tests for the prompt files and the voice.**

In `T/new_product_backlog_factory_stages_test.py`. The new tests in `FilledTest` use prompts of their own in a temporary folder (`self.write`); the ones in `InstructionTextsTest` and `VoiceTest` read the real files.

Edits of `tests/new_product_backlog_factory_stages_test.py`, top to bottom. Each old text occurs once in the file.

1. (line 9) Replace

```python
import random
```

with

```python
import random
import re
```

2. (line 26) Replace

```python
import factory  # noqa: E402
```

with

```python
import factory  # noqa: E402
import factory_asks as asks  # noqa: E402
```

3. (line 2915) Replace

```python
PROMPTS_0_18_1 = Path(__file__).resolve().parent / "fixtures" / "prompts_0_18_1"
```

with

```python
FIXTURES = Path(__file__).resolve().parent / "fixtures"
PROMPTS_0_18_1 = FIXTURES / "prompts_0_18_1"
PROMPTS_NOTES = FIXTURES / "prompts_notes"      # a prompt whose text moved on since 0.18.1
```

4. (line 2919) Replace

```python
MARK = stages.INSTRUCTIONS_MARK
```

with

```python
MARK = stages.INSTRUCTIONS_MARK
VOICE = stages.VOICE_MARK
MOVED = ("review",)         # its copy is in prompts_notes; the others' in prompts_0_18_1


def kept_prompt(name) -> Path:
    return (PROMPTS_NOTES if name in MOVED else PROMPTS_0_18_1) / f"{name}.md"
```

5. (line 2996) Replace

```python

    def test_an_unknown_mode_is_refused(self):
```

with

```python

    def test_the_voice_mark_line_gets_the_whole_voice_file_in_both_modes(self):
        self.assertEqual(stages.VOICE_MARK, "{voice}")
        self.write("voice", "Say it plainly.\n\n- One thing.\n")
        self.write("p", f"one\n\n{VOICE}\n\ntwo\n")
        self.write("instructions_notes", "")
        self.write("instructions_edit", "")
        for mode in store.INSTRUCTION_MODES:
            with self.subTest(mode=mode):
                self.assertEqual(stages.filled("p", mode),
                                 "one\n\nSay it plainly.\n\n- One thing.\n\ntwo\n")

    def test_the_voice_disturbs_neither_the_parts_nor_their_order(self):
        self.write("voice", "V\n")
        self.write("p", f"{MARK}\none\n{VOICE}\n{MARK}\n")
        self.write("instructions_notes", f"## p\nA\n{MARK}\nB\n")
        self.assertEqual(stages.filled("p", "notes"), "A\none\nV\nB\n")

    def test_a_prompt_without_the_voice_mark_does_not_read_the_voice(self):
        # No voice.md in the folder: reading it would raise.
        self.write("p", f"see {VOICE} here\n {VOICE}\n{VOICE} \n")
        self.write("instructions_notes", "")
        self.assertEqual(stages.filled("p", "notes"), f"see {VOICE} here\n {VOICE}\n{VOICE} \n")

    def test_a_prompt_with_two_voice_marks_is_refused(self):
        self.write("voice", "V\n")
        self.write("p", f"{VOICE}\none\n{VOICE}\n")
        self.write("instructions_notes", "")
        with self.assertRaises(ValueError) as caught:
            stages.filled("p", "notes")
        self.assertEqual(str(caught.exception),
                         "the prompt p holds 2 {voice} lines: at most one")

    def test_an_unknown_mode_is_refused(self):
```

6. (line 3015) Replace the two tests that compare with 0.18.1, and add a third:

```python
    def test_in_notes_every_prompt_is_release_0_18_1_byte_for_byte(self):
        for name in FILLED:
            with self.subTest(prompt=name):
                wanted = (PROMPTS_0_18_1 / f"{name}.md").read_bytes()
                self.assertEqual(stages.filled(name, "notes").encode("utf-8"), wanted)

    def test_the_kept_prompts_are_the_five_and_no_other(self):
        found = sorted(p.relative_to(PROMPTS_0_18_1).as_posix()[:-len(".md")]
                       for p in PROMPTS_0_18_1.rglob("*") if p.is_file())
        self.assertEqual(found, sorted(FILLED))
```

with

```python
    def test_in_notes_every_prompt_is_its_kept_copy_byte_for_byte(self):
        # Four are release 0.18.1's text. The review's moved on in 0.20.0,
        # which brought the ask, and is compared with the copy kept then.
        for name in FILLED:
            with self.subTest(prompt=name):
                self.assertEqual(stages.filled(name, "notes").encode("utf-8"),
                                 kept_prompt(name).read_bytes())

    def test_the_kept_prompts_are_the_five_and_no_other(self):
        def held(folder):
            return sorted(p.relative_to(folder).as_posix()[:-len(".md")]
                          for p in folder.rglob("*") if p.is_file())

        self.assertEqual(held(PROMPTS_NOTES), sorted(MOVED))
        self.assertEqual(held(PROMPTS_0_18_1), sorted(set(FILLED) - set(MOVED)))

    def test_the_two_modes_differ_exactly_at_the_parts(self):
        # What the 0.18.1 copy of the review prompt was for: in `notes` a
        # prompt holds nothing of the instruction edit. Each filling is the
        # same common text with that mode's parts between, and no line only
        # `edit` has is in the `notes` one.
        for name in FILLED:
            common = [[]]
            for line in stages.prompt(name).split("\n"):
                if line == MARK:
                    common.append([])
                elif line == VOICE:
                    common[-1].extend(stages.prompt("voice").rstrip("\n").split("\n"))
                else:
                    common[-1].append(line)
            parts = {mode: stages.instruction_parts(mode)[name]
                     for mode in store.INSTRUCTION_MODES}
            for mode, own in parts.items():
                with self.subTest(prompt=name, mode=mode):
                    wanted = list(common[0])
                    for part, after in zip(own, common[1:]):
                        wanted += part + after
                    self.assertEqual(stages.filled(name, mode).split("\n"), wanted)
            lines = {mode: {line for part in own for line in part if line.strip()}
                     for mode, own in parts.items()}
            only_edit = lines["edit"] - lines["notes"]
            self.assertTrue(only_edit, name)
            self.assertEqual(only_edit & set(stages.filled(name, "notes").split("\n")), set(),
                             name)
```

7. (line 3039) Replace

```python
                self.assertNotIn(MARK, notes)
                self.assertNotIn(MARK, edit)
```

with

```python
                for mark in (MARK, VOICE):
                    self.assertNotIn(mark, notes)
                    self.assertNotIn(mark, edit)
```

8. (line 3071) Add `VoiceTest` at the end of the file. Replace

```python

if __name__ == "__main__":
```

with

```python

class VoiceTest(unittest.TestCase):
    """factory_prompts/voice.md: how every run writes to the operator. One
    file, carried whole by each prompt that carries it."""

    def blocks(self):
        """The file's paragraphs and list entries, each on one line."""
        raw = stages.prompt("voice")
        return [" ".join(block.split()) for block in re.split(r"\n\n|\n(?=- )", raw)]

    def test_the_prompts_that_carry_it_carry_it_whole_and_once(self):
        voice = stages.prompt("voice").rstrip("\n")
        carriers = [name for name in sorted(
            p.relative_to(stages.PROMPTS_DIR).as_posix()[:-len(".md")]
            for p in stages.PROMPTS_DIR.rglob("*.md"))
            if VOICE in stages.prompt(name).split("\n")]
        self.assertEqual(carriers, ["review"])
        for name in carriers:
            for mode in store.INSTRUCTION_MODES:
                with self.subTest(prompt=name, mode=mode):
                    self.assertEqual(stages.filled(name, mode).count("\n" + voice + "\n"), 1)

    def test_it_says_each_rule_and_shows_one_example_of_each_kind(self):
        text = " ".join(self.blocks())
        for words in ("talking to a product manager", "They do not know this factory",
                      "Sort by what the reader must do",
                      "what the concern is, what is already known about it, and what to do",
                      "Never use the factory's own words", "A setting of the project is not a "
                      "reason", "whether the finished work bears that out",
                      "No code names in a headline or in a question", "Be short"):
            self.assertIn(words, text)
        for start in ("Good: ", "Bad: "):
            self.assertEqual(sum(1 for b in self.blocks() if b.startswith(start)), 1, start)

    def test_a_factory_word_stands_only_where_it_is_forbidden(self):
        rule = [b for b in self.blocks() if b.startswith("- Never use the factory's own words")]
        self.assertEqual(len(rule), 1)
        rest = " ".join(b for b in self.blocks() if b != rule[0] and not b.startswith("Bad: "))
        for word in asks.FACTORY_WORDS:
            with self.subTest(word=word):
                self.assertIn(f'"{word.strip()}"', rule[0])
                self.assertIsNone(re.search(rf"\b{re.escape(word.strip())}\b", rest, re.I), rest)

    def test_it_holds_no_mark_and_no_long_dash(self):
        raw = stages.prompt("voice")
        for mark in (MARK, VOICE, "{input}", "{diff}", "\u2014", "\u2013"):
            self.assertNotIn(mark, raw)


if __name__ == "__main__":
```

- [ ] **Step 2: Write the failing tests for the review.**

In `T/new_product_backlog_factory_review_test.py`. `ASK` is a whole ask for the row that the file's `Project` class makes; `BROKEN_ASKS` holds the asks that have something wrong. `Project`, `passed`, `changes`, `finding`, `config` and `build_record` are the file's own.

Edits of `tests/new_product_backlog_factory_review_test.py`, top to bottom. Each old text occurs once in the file.

1. (line 30) Replace

```python
import factory  # noqa: E402
```

with

```python
import factory  # noqa: E402
import factory_asks as asks  # noqa: E402
```

2. (line 48) Replace

```python
PROMPTS_0_18_1 = REPO / "tests" / "fixtures" / "prompts_0_18_1"
```

with

```python
KEPT_PROMPT = REPO / "tests" / "fixtures" / "prompts_notes" / "review.md"
```

3. (line 91) Add the asks the tests use. Replace

```python
              "reason": "The value is wrong."}
    result.update(over)
    return result


```

with

```python
              "reason": "The value is wrong."}
    result.update(over)
    return result


def point(about="own", level="know", title="It also sorts the list.", text=None):
    out = {"about": about, "level": level, "title": title}
    if text is not None:
        out["text"] = text
    return out


# What a review of the row Project makes may write. Its one concern is
# `size`: its build record counts no binary files.
ASK = {"changed": "The thing can now be used. Nothing else is different.",
       "points": [point("size", title="It is a small change in two files."),
                  point("own", "look", "The list is sorted too.",
                        "The item did not ask for that. See that you want it.")],
       "after": ["Tell the people who use the thing."]}
BROKEN_ASKS = {
    "not an object": "The thing changed.",
    "nothing": None,
    "a list": [ASK],
    "an unknown key": dict(ASK, mood="good"),
    "changed too long": dict(ASK, changed="x" * (core.ASK_CHANGED_MAX + 1)),
    "changed on two lines": dict(ASK, changed="one\ntwo"),
    "points that are no list": dict(ASK, points={"about": "own"}),
    "a point that is no object": dict(ASK, points=["The list is sorted."]),
    "a point with an unknown level": dict(ASK, points=[point(level="blocker")]),
    "a point with an unhashable about": dict(ASK, points=[point(about=["size"])]),
    "a look without a text": dict(ASK, points=[point(level="look")]),
    "a title with an escape": dict(ASK, points=[point(title="red \x1b[31m")]),
    "too many points": dict(ASK, points=[point()] * (core.ASK_POINTS_MAX + 1)),
    "after that is a text": dict(ASK, after="Tell them."),
    "after with a number": dict(ASK, after=[7]),
}


```

4. (line 266) Replace

```python
    files: filled for the mode `notes`, which is release 0.18.1's text."""
```

with

```python
    files: filled for the mode `notes`."""
```

5. (line 291) Replace

```python
                                 "unfinished", "notPlain", "why"})
        self.assertEqual(values, {"pass", "changes", "escalate", "met", "not-met", "unclear",
                                  "blocker", "should", "note"})
```

with

```python
                                 "unfinished", "notPlain", "why",
                                 "ask", "changed", "points", "about", "level", "title",
                                 "after"})
        self.assertEqual(values, {"pass", "changes", "escalate", "met", "not-met", "unclear",
                                  "blocker", "should", "note"})
        # The schema lists no value for the ask's two choices: core does.
        values |= {*core.ASK_ABOUT, *core.ASK_LEVELS}
```

6. (line 322) Replace

```python
        self.assertNotIn(stages.INSTRUCTIONS_MARK, raw)
```

with

```python
        self.assertNotIn(stages.INSTRUCTIONS_MARK, raw)
        self.assertNotIn(stages.VOICE_MARK, raw)
```

7. (line 352) Replace

```python
        keys = {"item", "decisions", "assumptions", "build", "verify", "files",
```

with

```python
        keys = {"item", "decisions", "assumptions", "build", "verify", "concerns", "files",
```

8. (line 357) Replace

```python
    def test_the_schema_holds_the_limits_and_allows_no_other_keys(self):
```

with

```python
    def test_it_names_every_concern_with_every_key_of_its_facts(self):
        # A row with every concern at once, or as near as one row comes: the
        # doors have three shapes, and an edit is a concern in one mode only.
        built = {"door": {"name": "publishing", "matched": "path x"},
                 "testsChanged": ["tests/a_test.py"], "triedToPush": True, "lines": 900,
                 "files": 12, "binary": 0, "method": "full", "reviewedLast": False,
                 "replayed": True,
                 "instructions": [{"file": "CLAUDE.md", "added": 1, "deleted": 0}]}
        cfg = config()
        cfg["stages"]["build"]["instructions"] = "edit"
        found = asks.concerns({"id": "BL-001", "factory": {"build": built}}, cfg,
                              withheld=["a.bin: a binary file"])
        self.assertEqual([entry["key"] for entry in found], list(asks.GIVEN))
        whole = self.raw()
        section = " ".join(whole.split("What each `key` of `concerns` means")[1]
                           .split("## What to return")[0].split())
        for entry in found:
            start = section.index(f"- `{entry['key']}`: ")
            said = section[start:].split(" - `")[0]
            names = set(entry["facts"])
            for value in entry["facts"].values():
                if isinstance(value, list) and value and isinstance(value[0], dict):
                    names |= set(value[0])
            for name in names:
                with self.subTest(key=entry["key"], fact=name):
                    self.assertIn(f"`{name}`", said)
        for name in ("key", "facts"):
            self.assertIn(f"`{name}`", self.text())

    def test_it_asks_for_an_ask_beside_a_pass_or_an_escalate_and_none_beside_changes(self):
        text = self.text()
        for words in ("With `pass` and `escalate` the change becomes a pull request",
                      "With `changes`, leave `ask` out: nobody is asked anything",
                      "It changes nothing about your verdict",
                      "one point for each entry of `concerns`",
                      "at most three points of your own, with `own` in `about`",
                      "Behaviour that goes beyond the brief is the usual one",
                      "No file name", "what is left for the person to do once the change is in"):
            self.assertIn(words, text)
        raw = self.raw()
        order = [raw.index(h) for h in ("\n## How to review\n", "\n## Write the ask\n",
                                        "\n## What to return\n")]
        self.assertEqual(order, sorted(order))
        self.assertIn(stages.prompt("voice"), raw)

    def test_it_says_the_limits_of_the_ask(self):
        # The schema holds none of them (the test below says why), so the
        # prompt is the only place a run can learn them from.
        word = {3: "three", 10: "ten"}
        own = word[core.ASK_OWN_MAX]
        said = " ".join(self.raw().split("\n- `ask`: ")[1].split())
        for words in (f"`changed`: {core.ASK_CHANGED_MAX} characters at most",
                      f"`points`: up to {word[core.ASK_POINTS_MAX]} entries, at most {own} of "
                      f"them with `{core.ASK_OWN}`",
                      f"`title`: the point's headline, {core.ASK_TITLE_MAX} characters at most",
                      f"`text`: one or two sentences more, {core.ASK_TEXT_MAX} characters at "
                      "most. A `look` always has one; a `know` may go without",
                      f"`after`: up to {word[core.ASK_AFTERS_MAX]} lines of "
                      f"{core.ASK_AFTER_MAX} characters at most each",
                      "`level`: " + " or ".join(f"`{level}`" for level in core.ASK_LEVELS),
                      "It leaves out any other part",
                      "a text over its limit is left out whole"):
            self.assertIn(words, said)
        self.assertIn(f"at most {own} points of your own", self.text())

    def test_the_schema_gives_the_ask_a_shape_and_no_limit(self):
        """The CLI is given this schema, and what it does with a result that
        breaks a limit is unmeasured: it may ask the model again, or end the
        run with no result. A sentence that is too long must never cost a
        review that was paid for. So the prompt says the limits, and
        factory_asks.kept bounds and filters what comes back."""
        ask = review.REVIEW_SCHEMA["properties"]["ask"]
        text = {"type": "string"}
        self.assertEqual(ask, {"type": "object", "properties": {
            "changed": text,
            "points": {"type": "array", "items": {"type": "object", "properties": {
                "about": text, "level": text, "title": text, "text": text}}},
            "after": {"type": "array", "items": text}}})
        self.assertNotIn("ask", review.REVIEW_SCHEMA["required"])

        def walk(schema):
            for word in ("required", "enum", "minLength", "maxLength", "minItems", "maxItems",
                         "additionalProperties"):
                self.assertNotIn(word, schema)
            for inner in (schema.get("properties") or {}).values():
                walk(inner)
            if "items" in schema:
                walk(schema["items"])

        walk(ask)

    def test_it_names_what_code_shows_as_a_look_whatever_the_review_says(self):
        said = " ".join(self.raw().split("4. Give every point its `level`.")[1]
                        .split("5. `after`")[0].split())
        always = [key for key in asks.GIVEN + asks.OUTCOMES if asks.always_look(key, {})]
        for key in always + ["door"]:
            with self.subTest(key=key):
                self.assertIn(f"`{key}`", said)
        for key in ("size", "instructions", "unreviewed-end", "replayed"):
            self.assertNotIn(f"`{key}`", said)

    def test_the_schema_holds_the_limits_and_allows_no_other_keys(self):
        # `ask` is the one field with neither: the test above.
```

9. (line 361) Replace

```python
            for sub in (schema.get("properties") or {}).values():
                walk(sub)
```

with

```python
            for name, sub in (schema.get("properties") or {}).items():
                if name != "ask":
                    walk(sub)
```

10. (line 387) Replace

```python
    def test_it_is_release_0_18_1_byte_for_byte(self):
        self.assertEqual(stages.filled("review", "notes").encode("utf-8"),
                         (PROMPTS_0_18_1 / "review.md").read_bytes())
```

with

```python
    def test_it_is_the_kept_copy_byte_for_byte(self):
        self.assertEqual(stages.filled("review", "notes").encode("utf-8"),
                         KEPT_PROMPT.read_bytes())

    def test_it_holds_no_word_of_the_instruction_edit(self):
        # The input's key, the result's field, and the sentences around them:
        # a build in this mode edits no instruction file. (The two modes
        # differ exactly at the {instructions} parts: InstructionTextsTest.)
        text = stages.filled("review", "notes")
        for words in ("instructionEdits", "notPlain", "holds no invisible character",
                      "as it was at `base`, before the change"):
            self.assertNotIn(words, text)
            self.assertIn(words, " ".join(stages.filled("review", "edit").split()))
```

11. (line 540) Replace

```python
    def test_in_notes_the_run_is_asked_what_release_0_18_1_asked(self):
        spec = self.spec()
        wanted = (PROMPTS_0_18_1 / "review.md").read_text(encoding="utf-8")
```

with

```python
    def test_in_notes_the_run_is_asked_what_the_kept_copy_asks(self):
        spec = self.spec()
        wanted = KEPT_PROMPT.read_text(encoding="utf-8")
```

12. (line 564) Replace

```python
        for mark in (stages.INSTRUCTIONS_MARK, "{input}", "{diff}"):
```

with

```python
        for mark in (stages.INSTRUCTIONS_MARK, stages.VOICE_MARK, "{input}", "{diff}"):
```

13. (line 803) Replace

```python
                                        "files", "instructionEdits", "diffFile", "diffOmitted",
                                        "base", "head", "previousProblem"})
```

with

```python
                                        "concerns", "files", "instructionEdits", "diffFile",
                                        "diffOmitted", "base", "head", "previousProblem"})
        # This row's build record counts no binary files, so the size gate
        # fails and the run is told so. Nothing else is true of it.
        self.assertEqual(payload["concerns"], [
            {"key": "size", "facts": {"files": 2, "lines": 2, "binary": None,
                                      "maxFiles": 10, "maxLines": 300}}])
```

14. (line 830) Replace

```python
        self.assertNotIn(review.MARK, patch)
        json.dumps(payload, allow_nan=False)

```

with

```python
        self.assertNotIn(review.MARK, patch)
        json.dumps(payload, allow_nan=False)

    def test_the_concerns_are_the_rows_and_what_was_withheld_is_the_facts(self):
        self.make_branch({"src/thing.py": "THING = 1\n", "blob.bin": "a\x00b"},
                         build=None)
        data = core.load(self.backlog)
        obj = dict(core.get_item(data, self.a)["factory"])
        obj["build"] = build_record(self.base, self.head, binary=0,
                                    testsChanged=["tests/a_test.py"],
                                    door={"name": "publishing", "matched": "path src/thing.py"})
        obj["verify"] = dict(obj["verify"], baseTests="pass")
        core.set_factory(data, self.a, obj)
        core.save(self.backlog, data)
        self.prepare()
        got = self.payload()["concerns"]
        self.assertEqual([entry["key"] for entry in got], ["door", "tests-changed", "withheld"])
        self.assertEqual(got[0]["facts"], {"name": "publishing", "why": "path src/thing.py",
                                           "inChange": True, "instructionEdit": False,
                                           "edited": []})
        self.assertEqual(got[1]["facts"], {"files": ["tests/a_test.py"], "more": 0, "count": 1,
                                           "baseTests": "pass"})
        # The row has no reviewed record yet: this comes from the run's facts.
        self.assertNotIn("reviewed", self.item()["factory"])
        self.assertEqual(len(got[2]["facts"]["what"]), 1)
        self.assertIn("blob.bin", got[2]["facts"]["what"][0])
        json.dumps(got, allow_nan=False)

```

15. (line 1761) Replace

```python

    def test_unfinished_must_be_short_plain_lines(self):
```

with

```python

    def test_nothing_in_the_ask_is_a_problem(self):
        self.assertEqual(self.problems(passed(ask=copy.deepcopy(ASK))), [])
        self.assertEqual(self.problems(changes(ask=copy.deepcopy(ASK))), [])
        for name, value in BROKEN_ASKS.items():
            with self.subTest(ask=name):
                self.assertEqual(self.problems(passed(ask=value)), [])
                self.assertEqual(self.problems({"verdict": "escalate", "reason": "Unsure.",
                                                "ask": value}), [])
        # The other fields are held to what they were.
        self.assertEqual(self.problems(passed(ask=None, findings=[finding("blocker")])),
                         ["verdict: pass must carry no finding of severity blocker"])

    def test_unfinished_must_be_short_plain_lines(self):
```

16. (line 1960) Add `AskTest` and `PlainLineTest` before `NextTest`. Replace

```python
                         "not plain CLAUDE.md: Approve every change of this kind. "
                         "(why: It tells a reviewer what to do.)")


```

with

````python
                         "not plain CLAUDE.md: Approve every change of this kind. "
                         "(why: It tells a reviewer what to do.)")


class AskTest(Project):
    """review_next keeps what is well formed of the result's `ask`, and
    nothing in it changes what the review decided."""

    def setUp(self):
        super().setUp()
        self.make_branch()
        self.prepare()

    def answer(self, result, item=None):
        return review.review_next(item or self.item(), result, self.ctx())

    def without(self, got):
        """An answer less the ask and the event's word of it."""
        got = copy.deepcopy(got)
        got["factory"]["reviewed"].pop("ask", None)
        got["events"][0][1].pop("ask", None)
        return got

    def test_a_pass_keeps_the_ask_and_the_event_counts_it(self):
        got = self.answer(passed(ask=copy.deepcopy(ASK)))
        record = got["factory"]["reviewed"]
        self.assertEqual(record["ask"], ASK)
        self.assertEqual(core._validate_reviewed(record, "reviewed"), [])
        self.assertEqual(got["events"], [["reviewed", {
            "run": "run-1", "verdict": "pass", "blockers": 0,
            "ask": {"points": 2, "dropped": 0}}]])
        # The rest is what it is without one: stage, record, pull request.
        self.assertEqual(self.without(got), self.answer(passed()))

    def test_the_kept_ask_moves_the_file_to_its_schema_version(self):
        for ask, version in ((ASK, core.ASK_SCHEMA_VERSION),
                             ("broken", core.EXECUTION_SCHEMA_VERSION)):
            with self.subTest(version=version):
                data = core.load(self.backlog)
                got = self.answer(passed(ask=copy.deepcopy(ask)))
                core.set_factory(data, self.a, dict(self.item()["factory"], stage="merge",
                                                    **got["factory"]))
                self.assertEqual(data["schemaVersion"], version)
                self.assertEqual(core.validate(data), [])

    def test_a_result_without_an_ask_says_nothing_of_one(self):
        got = self.answer(passed())
        self.assertNotIn("ask", got["factory"]["reviewed"])
        self.assertNotIn("ask", got["events"][0][1])

    def test_a_broken_ask_never_costs_the_review(self):
        plain = {"pass": self.answer(passed()),
                 "escalate": self.answer({"verdict": "escalate", "reason": "Unsure."})}
        for name, value in BROKEN_ASKS.items():
            for verdict, result in (("pass", passed(ask=value)),
                                    ("escalate", {"verdict": "escalate", "reason": "Unsure.",
                                                  "ask": value})):
                with self.subTest(ask=name, verdict=verdict):
                    got = self.answer(result)
                    self.assertEqual(self.without(got), plain[verdict])
                    if name != "an unknown key":            # no part of an ask: not counted
                        self.assertGreater(got["events"][0][1]["ask"]["dropped"], 0)
                    record = got["factory"]["reviewed"]
                    self.assertEqual(core._validate_reviewed(record, "reviewed"), [])

    def test_the_good_parts_of_a_broken_ask_are_kept(self):
        ask = dict(copy.deepcopy(ASK), changed="one\ntwo")
        ask["points"].insert(0, point(level="look"))            # a look without a text
        got = self.answer(passed(ask=ask))
        self.assertEqual(got["factory"]["reviewed"]["ask"],
                         {"points": ASK["points"], "after": ASK["after"]})
        self.assertEqual(got["events"][0][1]["ask"], {"points": 2, "dropped": 2})

    def test_an_ask_with_nothing_to_keep_is_not_stored_and_is_counted(self):
        got = self.answer(passed(ask={"changed": "", "points": [point("door")]}))
        self.assertNotIn("ask", got["factory"]["reviewed"])
        self.assertEqual(got["events"][0][1]["ask"], {"points": 0, "dropped": 2})

    def test_a_point_is_kept_only_about_what_is_true_of_the_change(self):
        # Every key a point may name, on a row where only `size` is in force.
        for about in core.ASK_ABOUT:
            with self.subTest(about=about):
                got = self.answer(passed(ask={"points": [point(about, "look", "T.", "X.")]}))
                stored = got["factory"]["reviewed"].get("ask")
                self.assertEqual(stored is not None, about in ("size", "own"))

    def test_a_point_about_the_reviews_own_outcome_needs_that_outcome(self):
        points = [point("escalated", "look", "Somebody has to decide.", "It is a big step."),
                  point("unfinished", "look", "The page has no save button.", "Add it later?")]
        result = {"verdict": "escalate", "reason": "A person decides.",
                  "unfinished": ["The page has no save button."], "ask": {"points": points}}
        got = self.answer(result)
        self.assertEqual(got["factory"]["reviewed"]["ask"], {"points": points})
        got = self.answer(dict(result, unfinished=[]))
        self.assertEqual(got["factory"]["reviewed"]["ask"], {"points": points[:1]})
        got = self.answer(passed(ask={"points": points}))
        self.assertNotIn("ask", got["factory"]["reviewed"])

    def test_a_point_about_what_was_withheld_is_kept_from_the_runs_facts(self):
        path = store.runs_dir(self.backlog) / "run-1" / review.FACTS_FILE
        ask = {"points": [point("withheld", "look", "Part of it was not read.", "Read it.")]}
        self.assertNotIn("ask", self.answer(passed(ask=ask))["factory"]["reviewed"])
        facts = dict(json.loads(path.read_text()), withheld=["a.bin: a binary file"])
        path.write_text(json.dumps(facts))
        got = self.answer(passed(ask=ask))
        self.assertEqual(got["factory"]["reviewed"]["ask"], ask)

    def test_changes_keep_no_ask_and_say_nothing_of_one(self):
        got = self.answer(changes(ask=copy.deepcopy(ASK)))
        self.assertEqual(got, self.answer(changes()))
        self.assertNotIn("ask", got["factory"]["reviewed"])

    def test_an_ask_the_row_has_no_room_for_is_left_out(self):
        # A row near core's bound: the review alone fits it, and must not
        # fail for its ask.
        got = self.answer(passed(ask=copy.deepcopy(ASK)))
        obj = dict(self.item()["factory"], **got["factory"])
        size = len(json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
        with mock.patch.object(core, "FACTORY_MAX_BYTES", size + review.ASK_ROOM):
            self.assertEqual(self.answer(passed(ask=copy.deepcopy(ASK))), got)
        with mock.patch.object(core, "FACTORY_MAX_BYTES", size + review.ASK_ROOM - 1):
            full = self.answer(passed(ask=copy.deepcopy(ASK)))
        self.assertEqual(self.without(full), self.answer(passed()))
        self.assertNotIn("ask", full["factory"]["reviewed"])
        self.assertEqual(full["events"][0][1]["ask"], {"points": 0, "dropped": 4})


class PlainLineTest(unittest.TestCase):
    """factory_asks may not import factory_stages, so it holds its own check
    of a plain line (core.is_plain_line). This keeps its answers those of
    the one every other text of a result is held to. The two part on a blank
    text alone: stages.plain_line_problem has nothing against one (its
    callers ask for that apart), and a blank part of an ask is no part."""

    def test_the_two_checks_give_the_same_answers(self):
        cases = ["One plain line.", " spaces around ", "caf\u00e9 \u65e5\u672c \U0001f3f3",
                 "\U0001f468\u200d\U0001f469", "a\u200cb", "a `b` c", "a ``b`` c",
                 "one\ntwo", "one\rtwo", "a\tb", "nul\x00", "\x1b[2J", "a\x85b", "a\u2028b",
                 "a\u2029b", "a\ud800b", "a\u202eb", "\ufeffa", "a\u200bb", "a\u00adb",
                 "a\U000e0041b", "```", "a ``` b"]
        for text in cases:
            with self.subTest(text=ascii(text)):
                self.assertTrue(text.strip())
                self.assertIs(asks._plain(text, 100), stages.plain_line_problem(text) is None)
        for blank in ("", "   "):
            self.assertFalse(asks._plain(blank, 100))
            self.assertIsNone(stages.plain_line_problem(blank))
        self.assertTrue(asks._plain("x" * 100, 100))
        self.assertFalse(asks._plain("x" * 101, 100))
        for value in (None, 7, True, ["x"], {"x": 1}, b"x"):
            with self.subTest(value=value):
                self.assertFalse(asks._plain(value, 100))


````

- [ ] **Step 3: Run them and see them fail.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_stages_test.py" -k FilledTest -k InstructionTextsTest -k VoiceTest
python3 -m unittest discover -s tests -p "new_product_backlog_factory_review_test.py" -k PromptTest -k SpecTest -k AskTest -k PlainLineTest -k InputTest -k ValidateTest
```

Expected: `FAILED` twice. The stages module does not load: `AttributeError: module 'factory_stages' has no attribute 'VOICE_MARK'`. In the review module: `KeyError: 'ask'` (the schema, the record and the event have none), `KeyError: 'concerns'`, `FileNotFoundError` for `prompts_notes/review.md`, `'`concerns`' not found in` the prompt, and for `test_nothing_in_the_ask_is_a_problem` a list that holds `ask: is not a field of the result`. `PlainLineTest` passes already: it holds Task 2's check equal to the older one.

- [ ] **Step 4: Write the voice.** The whole file is prompt text: no title, no note to a maintainer.

Create `skills/new-product-backlog/scripts/factory_prompts/voice.md`:

```markdown
Write every sentence as if you were talking to a product manager. They know the product
and what it is for. They do not know this factory, and they have not read the code.

- Use everyday words. Say what somebody can now do, or what is different for them.
- Sort by what the reader must do. What needs them to read, decide or do something is one
  kind of point. What is only information is the other kind, and it asks nothing of them.
- A point says three things, in one or two short sentences each: what the concern is, what
  is already known about it, and what to do.
- Never use the factory's own words: "one-way door", "door", "route", "hands-off", "gate",
  "hold", "triage", "groom", "screen", "stage", "class", or the name of a field or of a
  record. Say what the thing means: "it was flagged as possibly hard to undo", "you decide
  whether it goes in". A word the product itself uses stays: "the settings screen".
- A setting of the project is not a reason. That a person merges every change here is true
  of every change here: never make a point of it.
- When something was flagged, say why it was flagged, and whether the finished work bears
  that out.
- No code names in a headline or in a question: no file, no function, no field. Say which
  part of the product it is. The exact names are in the detail that stands below your words.
- Be short. Leave out what the reader does not need in order to decide.

An example, for a change that was flagged because of one word in the item's notes.

Good: "It was flagged as possibly hard to undo only because the item's notes use the word
"publish". The finished change publishes nothing, so there is nothing to do here."

Bad: "One-way door (publishing) matched in triage; route is operator-merges. The diff
touches export.py and test_export.py only, gate stays closed."
```

- [ ] **Step 5: Fill the voice into a prompt.** The voice is filled before the `{instructions}` lines are counted, so it can disturb neither their number nor their order.

Edits of `skills/new-product-backlog/scripts/factory_stages.py`, top to bottom. Each old text occurs once in the file.

1. (line 77) Replace

```python
SECTION_START = "## "       # a section of instructions_<mode>.md: "## <prompt name>"
```

with

```python
SECTION_START = "## "       # a section of instructions_<mode>.md: "## <prompt name>"
VOICE_MARK = "{voice}"
"""The line of a prompt that stands for factory_prompts/voice.md: how to
write to the operator. A prompt whose run writes something the operator
reads holds it, at most once, as a whole line."""
```

2. (line 115) Replace

```python
def filled(name: str, mode: str) -> str:
    """The text of prompt `name` for `mode` ("notes" or "edit"): each line of
    it that is INSTRUCTIONS_MARK and nothing else is replaced by the lines of
```

with

```python
def _voiced(name: str, lines: list) -> list:
    """`lines` of prompt `name` with the line that is VOICE_MARK and nothing
    else replaced by the lines of voice.md. Without such a line they are
    returned as they are and voice.md is not read. Two such lines are a
    ValueError: the same page twice in one prompt is a mistake in the
    prompt, and nothing later would notice it."""
    marks = lines.count(VOICE_MARK)
    if not marks:
        return lines
    if marks > 1:
        raise ValueError(f"the prompt {name} holds {marks} {VOICE_MARK} lines: at most one")
    voice = prompt("voice").split("\n")
    if voice[-1] == "":
        voice.pop()                 # the file's last line end starts no line
    at = lines.index(VOICE_MARK)
    return lines[:at] + voice + lines[at + 1:]


def filled(name: str, mode: str) -> str:
    """The text of prompt `name` for `mode` ("notes" or "edit"): the line of
    it that is VOICE_MARK, when it has one, is replaced by voice.md, the same
    in both modes (_voiced), and each line that is INSTRUCTIONS_MARK and
    nothing else is replaced by the lines of
```

3. (line 126) Replace

```python
    no mark line and no section is returned as it is."""
    text = prompt(name)
    parts = instruction_parts(mode).get(name, [])
    lines = text.split("\n")
    marks = sum(1 for line in lines if line == INSTRUCTIONS_MARK)
```

with

```python
    neither mark and no section is returned as it is."""
    lines = _voiced(name, prompt(name).split("\n"))
    parts = instruction_parts(mode).get(name, [])
    marks = lines.count(INSTRUCTIONS_MARK)
```

4. (line 134) Remove the early return (the loop below gives the same text). Replace

```python
    if not marks:
        return text
```

with

```python
```

The last edit leaves nothing in the place of the two lines. `filled` must now read, from its first line of code to its end:

```python
    lines = _voiced(name, prompt(name).split("\n"))
    parts = instruction_parts(mode).get(name, [])
    marks = lines.count(INSTRUCTIONS_MARK)
    if marks != len(parts):
        raise ValueError(f"the prompt {name} holds {marks} {INSTRUCTIONS_MARK} line(s) and "
                         f"instructions_{mode}.md has {len(parts)} part(s) for it")
    out, rest = [], iter(parts)
    for line in lines:
        if line == INSTRUCTIONS_MARK:
            out.extend(next(rest))
        else:
            out.append(line)
    return "\n".join(out)
```

- [ ] **Step 6: Write the review prompt's three additions.** Nothing is taken out of the prompt.

Edits of `skills/new-product-backlog/scripts/factory_prompts/review.md`, top to bottom. Each old text occurs once in the file.

1. (line 47) Replace

```markdown
     new code.
```

with

```markdown
     new code.
   - `concerns`: what code found that a person who decides about this change may need to
     know. A list, empty when there is nothing: each entry has a `key` and its `facts`.
     Only what is true of this change is listed. Code found it, not the build. "Write the
     ask" below says what each `key` means and what you do with it.
```

2. (line 135) The new section. Replace

```markdown

## What to return
```

with

```markdown

## Write the ask

With `pass` and `escalate` the change becomes a pull request, and a person may have to
decide whether it goes in. Your `ask` is what they read first, and often all they read.
Write it last, from what you read in the diff and in the tree. It changes nothing about
your verdict, your findings or who merges. With `changes`, leave `ask` out: nobody is
asked anything.

This is how to write it, every text of it:

{voice}

This is what to write:

1. `changed`: what is different now, in two or three sentences. No file name. When a
   reader could fear that something else changed too, say that it did not. Describe the
   change you read, not what the build's `summary` says of it.
2. `points`: one point for each entry of `concerns`, and one for each of these three that
   your own answer makes true:
   - `escalated`: your verdict is `escalate`. Say what the person has to decide.
   - `unfinished`: you list something in `unfinished`. Say what is missing for somebody
     who uses the product.
   - `not-plain`: you list a line of an instruction file that is not a plain fact, where
     "What to return" asks you for such lines. Say what the line would make later work do.

   A point's `about` is the entry's `key`, or one of these three names. Write one point
   for each, not two.
3. Then at most three points of your own, with `own` in `about`: what a person deciding
   would want to know and no other point says. Behaviour that goes beyond the brief is the
   usual one. With nothing of that kind, write none.
4. Give every point its `level`. `look`: the person must read, decide or do something
   before the change goes in. `know`: good to know, and nothing to do. Code shows some
   points as `look` whatever you say, so write these as `look`: `withheld`,
   `tried-to-push`, `escalated`, `unfinished`, `not-plain`, `door` when `inChange` or
   `instructionEdit` is true, and `tests-changed` when `baseTests` is not `pass`.
5. `after`: what is left for the person to do once the change is in, one line for each
   thing: a note the build left for them to add (`docNotes`), a setting to switch on. Leave
   it out when nothing is left.

What each `key` of `concerns` means, and what its `facts` hold:

- `door`: the change was flagged as possibly hard to undo. `name` is the flag's name and
  `why` is what set it off: a word in the item, or a path. `inChange` is true when the
  finished change itself set it off. `instructionEdit` is true when the build edited the
  project's instruction files and the project no longer lets a build do that: `why` then
  names those files, and the point is about that edit. When both are false, the item's own
  words or its likely files set it off, and the finished change did not: say so. `edited`
  then lists the project's instruction files the build changed, as this project lets it.
  When it names any, say that the change does edit them; when it is empty, say that the
  change touches none of the files the flag watches.
- `tests-changed`: tests that were there before were changed. `count` is how many files,
  `files` the first five of them, `more` how many others there are. `baseTests` is `pass`
  when those tests, as they were before, still pass on the new code, `fail` when they do
  not, and null when they were not run.
- `size`: the change is larger than this project lets the factory merge by itself.
  `files`, `lines` and `binary` (files that are not text) are its size, null for a number
  code does not have; `maxFiles` and `maxLines` are the project's two limits.
- `tried-to-push`: the build tried to send its work out by itself and was stopped.
- `withheld`: you were not shown the whole change. `what` says what was left out.
- `instructions`: the build edited the project's instruction files. `files` holds each
  one's `file` and how many lines were `added` and `deleted`.
- `unreviewed-end`: nobody inside the build read its last changes. You have read them now.
- `replayed`: this is an earlier build of the item, put onto a newer main without building
  again.

## What to return
```

3. (line 155) Replace

```markdown
- `reason`: one paragraph on why you gave this verdict, 1,000 characters at most.
```

with

```markdown
- `reason`: one paragraph on why you gave this verdict, 1,000 characters at most.
- `ask`: what the person who decides reads first, as "Write the ask" says. Give it with
  `pass` and with `escalate`, and leave it out with `changes`. It has:
  - `changed`: 400 characters at most.
  - `points`: up to ten entries, at most three of them with `own` in `about`, each with:
    - `about`: a `key` of `concerns`, `escalated`, `unfinished`, `not-plain` or `own`.
    - `level`: `look` or `know`.
    - `title`: the point's headline, 140 characters at most.
    - `text`: one or two sentences more, 300 characters at most. A `look` always has one; a
      `know` may go without.
  - `after`: up to three lines of 200 characters at most each.

  Code keeps every part of `ask` that is one plain line within its limit and is about
  something true of this change. It leaves out any other part, and a general sentence of
  its own stands there instead of yours. Nothing is cut to fit: a text over its limit is
  left out whole, so stay inside the limits.
  What the last paragraph says of a check that fails is about the other fields.
```

And the note above the first section of `instructions_notes.md`, which says what its test compares with:

Edits of `skills/new-product-backlog/scripts/factory_prompts/instructions_notes.md`, top to bottom. Each old text occurs once in the file.

1. (line 18) Replace

```markdown
compares every prompt filled from this file with its 0.18.1 text, byte for byte. Change
nothing here unless that test's fixtures change with it.
```

with

```markdown
compares every prompt filled from this file with a kept copy, byte for byte: `review.md`
with its text of release 0.20.0, which brought the ask, and the other four with their
0.18.1 text. Change nothing here unless that test's fixtures change with it.
```

- [ ] **Step 7: Move the review prompt's kept copy.** The old copy goes; the new one is this release's prompt as it is filled in the mode `notes`.

<!-- run -->
```bash
git rm -q tests/fixtures/prompts_0_18_1/review.md
mkdir -p tests/fixtures/prompts_notes
python3 - <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, "skills/new-product-backlog/scripts")
import factory_stages as stages
Path("tests/fixtures/prompts_notes/review.md").write_bytes(
    stages.filled("review", "notes").encode("utf-8"))
PY
shasum -a 256 skills/new-product-backlog/scripts/factory_prompts/voice.md skills/new-product-backlog/scripts/factory_prompts/review.md tests/fixtures/prompts_notes/review.md
```

Expected:

```
74f0da40e498e318ed88d5df86d7fdf7d987abc46294db9a16cc2a8f8ad91ac8  skills/new-product-backlog/scripts/factory_prompts/voice.md
6f6e16e9ca9e8d318c51fd0fd65080985d55656cdeeea180e00496d0642b1a61  skills/new-product-backlog/scripts/factory_prompts/review.md
6b467e102e496b10fd1305a85e1b9077c6f06798eaca4d5bf80d456c6cae6f91  tests/fixtures/prompts_notes/review.md
```

A sum that differs means a text was typed differently from this plan: compare it before going on. Then read `tests/fixtures/prompts_notes/review.md` once from top to bottom: it is what a review is sent.

- [ ] **Step 8: Write the review's code.** `_ask_fits` guards one corner: core refuses a factory object over 64 KiB, so on a row near that bound the ask could fail a review that fits without it.

Edits of `skills/new-product-backlog/scripts/factory_review.py`, top to bottom. Each old text occurs once in the file.

1. (line 72) Replace

```python
            merges: person_merges); `pass` and `escalate` go to merge with a
```

with

```python
            merges: person_merges), and, for `pass` and `escalate`, what is
            well formed of the `ask` the run wrote for the person who
            decides (factory_asks.kept: a bad part is left out, and never
            costs the review); `pass` and `escalate` go to merge with a
```

2. (line 109) Replace

```python
import factory_stages as stages     # first of the factory's modules: it loads the rest in order
```

with

```python
import factory_stages as stages     # first of the factory's modules: it loads the rest in order
import factory_asks as asks
```

3. (line 197) Replace

```python
}, ["verdict", "reason"])
"""The review result, as the run's --json-schema. Every rule, and every rule
a schema cannot say, is checked again in review_validate."""
```

with

```python
    "ask": {"type": "object", "properties": {
        "changed": {"type": "string"},
        "points": {"type": "array", "items": {"type": "object", "properties": {
            "about": {"type": "string"}, "level": {"type": "string"},
            "title": {"type": "string"}, "text": {"type": "string"}}}},
        "after": {"type": "array", "items": {"type": "string"}}}},
}, ["verdict", "reason"])
"""The review result, as the run's --json-schema. Every rule, and every rule
a schema cannot say, is checked again in review_validate, but for `ask`:
that is words for the operator. Its schema gives the shape and no limit,
because the CLI is handed this schema and nobody has measured what it does
with a result that breaks a limit: a sentence that is too long must never
cost a paid review. The prompt says every limit, and factory_asks.kept
bounds and filters what comes back."""

ASK_ROOM = 4 * 1024
"""Bytes of the row's bound (core.FACTORY_MAX_BYTES) an ask must leave free
for what the merge step writes later. An ask that would not is not stored:
a review that fits the row without one must not fail for one."""
```

4. (line 249) Replace

```python
    what the working folder holds; in `notes` it is release 0.18.1's text.
```

with

```python
    what the working folder holds; in `notes` it says nothing of either.
```

5. (line 843) Replace

```python
    given."""
```

with

```python
    given. `concerns` is what code says a person deciding may need to know
    (factory_asks.concerns), which the run writes its `ask` about; what was
    withheld is taken from the facts, since the row does not hold it yet."""
```

6. (line 862) Replace

```python
                   "baseTests": checked.get("baseTests")},
```

with

```python
                   "baseTests": checked.get("baseTests")},
        "concerns": asks.concerns(item, cfg, withheld=facts["withheld"]),
```

7. (line 1021) Replace

```python

    A git that fails, and facts that cannot be read, make a problem, never
```

with

```python

    `ask` is a field of the result and nothing in it is a problem, whatever
    its shape: review_next keeps what is well formed (factory_asks.kept).

    A git that fails, and facts that cannot be read, make a problem, never
```

8. (line 1122) The two helpers, before `review_next`. Replace

```python

def review_next(item, result, ctx) -> dict:
```

with

```python

def _ask_fits(item, record, pr, ask) -> bool:
    """Whether the item's factory object, with this reviewed record, this
    pull-request record and `ask` on the first, stays ASK_ROOM below
    core.FACTORY_MAX_BYTES, measured as core measures it."""
    obj = dict(item.get("factory") or {}, reviewed=dict(record, ask=ask), pr=pr)
    size = len(store.plain_text(json.dumps(obj, separators=(",", ":"), ensure_ascii=False))
               .encode("utf-8"))
    return size <= core.FACTORY_MAX_BYTES - ASK_ROOM


def _kept_ask(item, cfg, result, record, pr) -> tuple:
    """(the ask to store or None, the event's {"points", "dropped"} or None)
    for a review that passed or escalated. `item` carries the new reviewed
    `record` already, so what was withheld is among its concerns. A point
    may be about a concern in force (factory_asks.concerns), about an
    outcome this review's own record shows (factory_asks.outcomes), or
    `own`. The event's part is None when the result held no `ask`; it holds
    two counts and no word of the ask, which is on the row."""
    if "ask" not in result:
        return None, None
    keys = [entry["key"] for entry in asks.concerns(item, cfg)] + asks.outcomes(record)
    ask, dropped = asks.kept(result["ask"], keys)
    if ask is not None and not _ask_fits(item, record, pr, ask):
        dropped += ("changed" in ask) + len(ask.get("points", [])) + len(ask.get("after", []))
        ask = None
    return ask, {"points": len((ask or {}).get("points", [])), "dropped": dropped}


def review_next(item, result, ctx) -> dict:
```

9. (line 1132) Replace

```python
    sends all three back to the build as evidence."""
```

with

```python
    sends all three back to the build as evidence. A `pass` and an
    `escalate` also keep what is well formed of the result's `ask`, as
    record["ask"], and the event says how many points were kept and how many
    parts left out (_kept_ask). It changes neither the stage nor the
    pull-request record. A `changes` keeps none: nobody is asked."""
```

10. (line 1170) Replace

```python
        return {"stage": "merge",
                "factory": {"reviewed": record, "pr": merge.first_record(view, cfg, now)},
```

with

```python
        pr = merge.first_record(view, cfg, now)
        ask, counts = _kept_ask(view, cfg, result, record, pr)
        if ask is not None:
            record["ask"] = ask
        if counts is not None:
            said["ask"] = counts
        return {"stage": "merge", "factory": {"reviewed": record, "pr": pr},
```

- [ ] **Step 9: Run them and see them pass.** The two commands of Step 3 again.

Expected: `OK` twice (27 tests, then 79).

- [ ] **Step 10: Run the covering modules.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_stages_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_review_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_build_test.py" -k PromptTest -k RolesTest -k SpecTest
python3 -m unittest discover -s tests -p "new_product_backlog_factory_modules_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_isolation_test.py"
```

Expected: `OK` five times (the review module takes about two minutes). Read each result before going on.

- [ ] **Step 11: Commit.** `git status --short` first: it must show the files below and nothing else.

```bash
git add -- skills/new-product-backlog/scripts/factory_prompts/voice.md skills/new-product-backlog/scripts/factory_prompts/review.md skills/new-product-backlog/scripts/factory_prompts/instructions_notes.md skills/new-product-backlog/scripts/factory_stages.py skills/new-product-backlog/scripts/factory_review.py tests/fixtures/prompts_notes/review.md tests/new_product_backlog_factory_stages_test.py tests/new_product_backlog_factory_review_test.py
git commit -F - -- skills/new-product-backlog/scripts/factory_prompts/voice.md skills/new-product-backlog/scripts/factory_prompts/review.md skills/new-product-backlog/scripts/factory_prompts/instructions_notes.md skills/new-product-backlog/scripts/factory_stages.py skills/new-product-backlog/scripts/factory_review.py tests/fixtures/prompts_0_18_1/review.md tests/fixtures/prompts_notes/review.md tests/new_product_backlog_factory_stages_test.py tests/new_product_backlog_factory_review_test.py <<'MSG'
feat(factory): the review writes the ask for the pull request it passes

- voice.md says how a run writes to the operator; stages.filled puts it
  where a prompt holds the line {voice}, in both modes.
- The review is given the concerns code found, and its prompt asks for what
  changed, a point for each concern, and what is left to do after the merge.
- What is well formed of its ask is kept on the reviewed record. Nothing in
  an ask is a problem: a bad part is left out, never the review.
- The review prompt's kept copy moves to prompts_notes; the other four stay
  release 0.18.1's.

Co-Authored-By: <your model> <noreply@anthropic.com>
MSG
```

---

### Task 5: The pull request: `pulls` sends the ask, `body` opens with it

**Files:**
- Modify: `S/factory_merge.py` (the imports; `BODY_CUT`'s comment and a new `SAFE_ROOM`, line 110; `LINE_STARTS`, line 144; `body`, line 474, split into `_ask`, `_ask_point`, `_ask_section`, `body` and `_detail`; `push_and_open`, line 789; `pulls`, line 1049)
- Test: `T/new_product_backlog_factory_merge_test.py`, `T/new_product_backlog_factory_ops_test.py`

**Interfaces:**
- Consumes:
  - From Task 2, in `factory_asks`: `concerns(item, cfg, withheld=None)`, `LATE`, `SETTINGS`, `STANDING`, `STANDING_NOTED`, `STANDING_UNNAMED` (the last with a `{verb}`).
  - From Task 3, in `factory_asks`: `pull_ask(item, cfg) -> {"verb", "changed", "changedBy", "look", "know", "after", "standing", "detail"}`, a point being `{"about", "title", "text", "by"}` with `text` perhaps `""`; `lines(ask) -> [[kind, text], ...]`, of which this task reads the kinds `head` and `detail`.
  - From Task 1, in `core`: the `ASK_*_MAX` limits; `_validate_reviewed` accepts `ask`.
  - Already there: `safe(text, limit)`, `_section`, `_obj`, `_rec`, `BODY_MAX`, `BODY_CUT`.
- Produces:
  - Every entry of `factory_merge.pulls(data, cfg)` holds `"ask": asks.pull_ask(row, cfg)`. No other key changes.
  - `factory_merge.body(item, cfg) -> str`: the second parameter is required.
  - `factory_merge._detail(item) -> str`: what stands inside the fold.
  - In the merge test: `DETAIL_0_19_0`, `asked_item()`, `body_of(it, cfg=None)`, `ask_of(text)`, `detail_of(text)`.

**What this does and why.** The spec's "Where it is shown", for GitHub, and the data the tab and the command line read. The text of a pull request opens with the ask. The ten sections of 0.19.0 stand unchanged inside one `<details>` element below it, whose summary counts what is there. The last line, which names the item, stays outside.

Four things in the code need a reason:

- **The text always says "merge".** The row still says `local` when `push_and_open` writes the text, and `pull_ask` says "push" for such a row, which is right in the tab. But the text is read on GitHub, beside the merge button. `_ask` therefore asks `pull_ask` about the row as it is once the branch is pushed.
- **Reasons that came from watching GitHub are left out of the text** (`asks.LATE`). The spec says later concerns are not written into it: on a second push the row could still name one from before, and nothing would ever take it out again.
- **The standing sentence stands last, directly before the fold**, where `asks.lines` puts it, and not after "What changed". `STANDING_NOTED` ends "because of what is noted above". This replaces the first sentence of "Settled while planning" item 13 as it was first written. Its `LINE_STARTS` entry has no full stop, because `STANDING_UNNAMED` goes on "as far as the factory can tell".
- **A text gets twice its own limit in `safe`** (`SAFE_ROOM`). `safe` writes a `_` as two characters and cuts what is then too long, and the spec says nothing of an ask is cut to fit.

**What must not change.**
- `gates`, `would_merge`, `first_record`, `decide`, `_watched`, `notes`, `instruction_notes`, `safe`, `title`: not touched. The ask decides nothing.
- Inside the fold not one character moves: `DETAIL_0_19_0` is 0.19.0's text of the same row, less its last line.
- Every text a model or the operator wrote goes through `safe` and stands after a mark code wrote on the same line. The two bold marks around a title are code's; a `*` inside it has a backslash.
- `BODY_CUT` and `BODY_MAX` keep their values. The cut is made inside the fold; the ask, the closing `</details>` and the last line are always whole.

**Every call of `body`.** In the code there is one, in `push_and_open`. In the tests there are eighteen, all in `T/new_product_backlog_factory_merge_test.py` (lines of 0.19.0): 564, 580, 596, 616, 626, 637, 641, 642, 650, 698, 704, 713, 749, 769, 773, 774 and 777 in `SafeTest`, which Step 1 turns into `body_of(...)`, and 1452 in `PushAndOpenTest`, which gets `self.cfg`.

- [ ] **Step 1: Rename the calls in the test.** One command; it leaves comments alone.

<!-- run -->
```bash
sed -i '' -e 's/merge\.body(self\.row())/merge.body(self.row(), self.cfg)/' -e '/^#/!s/merge\.body(\([^s]\)/body_of(\1/g' tests/new_product_backlog_factory_merge_test.py
```

`grep -n "merge\.body(" tests/new_product_backlog_factory_merge_test.py` then shows two lines: the comment at line 152 and line 1452. (On Linux, `sed -i` without the `''`.)

- [ ] **Step 2: Write the failing tests.** The file's own `item`, `build_record`, `reviewed_record`, `open_pr`, `hostile_item`, `noted_item`, `edited_item` and `config` are used. `assert_written_by_code` takes the place of three copies of one loop: it holds every line to a start code wrote, and what follows the mark to `assert_harmless`.

Edits of `tests/new_product_backlog_factory_merge_test.py`, top to bottom. Each old text occurs once in the file.

1. (line 32) Replace

```python
import factory  # noqa: E402
```

with

```python
import factory  # noqa: E402
import factory_asks as asks  # noqa: E402
```

2. (line 152) Replace

```python
# merge.body(item()) as 0.18.1 wrote it, character for character.
BODY_0_18_1 = (
```

with

```python
# What merge.body(item()) was in 0.19.0, character for character, less its
# last line: today the text inside the fold.
DETAIL_0_19_0 = (
```

3. (line 160) Replace

```python
    "- Link it from the README.\n\nBuilt by the backlog factory from BL-001.")
```

with

```python
    "- Link it from the README.\n")
FOLD = "<details>\n<summary>"
LAST = "\n</details>\n\nBuilt by the backlog factory from BL-001."


def body_of(it, cfg=None):
    return merge.body(it, cfg or config())


def ask_of(text):
    """What stands above the fold of a pull request's text."""
    return text.split(FOLD)[0]


def detail_of(text):
    """What stands inside the fold."""
    return text.split("</summary>\n\n", 1)[1][:-len(LAST)]


def asked_item():
    """item() whose review wrote an ask with one part of each kind. The
    change is over the size limit, so a point about `size` is in force."""
    it = item(build=build_record(C1, C2, lines=900))
    it["factory"]["reviewed"]["ask"] = {
        "changed": "The help page has a new guide. Nothing else is different.",
        "points": [
            {"about": "own", "level": "look", "title": "It changes how sign-in is described.",
             "text": "The old words are gone. Read the new ones."},
            {"about": "size", "level": "know", "title": "It is a large change for a guide.",
             "text": "Most of it is one table."},
            {"about": "own", "level": "look",
             "title": "The guide links to a page that is not there yet.",
             "text": "Add it, or take the link out."},
            {"about": "own", "level": "know", "title": "The pictures are the old ones."}],
        "after": ["Tell the support team.", "Switch the old page off."]}
    return it
```

4. (line 363) Tie the concern `size` to the gate, in `GatesTest`. Replace

```python

    def test_what_cannot_be_evaluated_fails_closed(self):
```

with

```python

    def test_the_concern_size_is_in_force_exactly_when_the_size_gate_fails(self):
        # factory_asks may not import this module, so it writes the condition
        # again. The two must never part: a pull request held for its size
        # would then say nothing of it, or one that is not would say it is.
        wrong = (None, -1, True, "3", 1.5, [], {})
        cases = [{"lines": n} for n in (0, 299, 300, 301, *wrong)]
        cases += [{"files": n} for n in (0, 9, 10, 11, *wrong)]
        cases += [{"binary": n} for n in (0, 1, 2, False, *wrong)]
        cases += [{"lines": 300, "files": 10}, {"lines": 301, "files": 11, "binary": 1}]
        rows = [item(build=build_record(C1, C2, **over)) for over in cases]
        for key in ("lines", "files", "binary"):
            rows.append(item())
            del rows[-1]["factory"]["build"][key]
        rows += [item(build={}), item(build=[]), {"id": "BL-001", "factory": {}}]
        found = {True: 0, False: 0}
        for cfg in (config(), config(maxLines=0, maxFiles=0), config(maxLines=301, maxFiles=11)):
            for it in rows:
                built = it["factory"].get("build")
                with self.subTest(build=str(built)[-120:], limits=cfg["merge"]["maxLines"]):
                    said = "size" in [c["key"] for c in asks.concerns(it, cfg)]
                    self.assertIs(said, "size" in merge.gates(it, cfg))
                    found[said] += 1
        self.assertGreater(found[True], 20)
        self.assertGreater(found[False], 10)

    def test_what_cannot_be_evaluated_fails_closed(self):
```

5. (line 563) Replace

```python
    def test_a_hostile_body_holds_nothing_raw(self):
        text = body_of(hostile_item())
        for line in text.split("\n"):
            # Every line is the launcher's: a heading, a list item, a label,
            # or empty. No free text starts a line.
            with self.subTest(line=line[:60]):
                self.assertTrue(line == "" or line.startswith(merge.LINE_STARTS), line)
                self.assert_harmless(line[3:] if line.startswith("## ") else
                                     line[2:] if line.startswith("- ") else line)
```

with

```python
    # A point of the ask: its number or its dash, its title between code's
    # two bold marks (a "*" of the title's own has a backslash), its text.
    POINT = re.compile(r"(?:\d+\.|-) \*\*((?:\\.|[^*\\])+)\*\*(?: (.+))?")

    def assert_written_by_code(self, text):
        """Every line of a pull request's text is empty or starts with a mark
        the launcher wrote, and what follows the mark is harmless."""
        for line in text.split("\n"):
            with self.subTest(line=line[:60]):
                self.assertTrue(line == "" or line.startswith(merge.LINE_STARTS)
                                or re.match(r"\d+\. \*\*", line), line)
                point = self.POINT.fullmatch(line)
                if point:
                    parts = [point.group(1), point.group(2) or ""]
                elif line in ("<details>", "</details>"):
                    parts = []
                elif line.startswith("<summary>"):
                    self.assertTrue(line.endswith("</summary>"), line)
                    parts = [line[len("<summary>"):-len("</summary>")]]
                else:
                    mark = next((m for m in ("**What changed:** ", "## ", "- ")
                                 if line.startswith(m)), "")
                    parts = [line[len(mark):]]
                for part in parts:
                    self.assert_harmless(part)

    def test_a_hostile_body_holds_nothing_raw(self):
        text = body_of(hostile_item())
        self.assert_written_by_code(text)
```

6. (line 585) Replace

```python
        self.assertTrue(text.startswith("Summary: Added the guide."))
```

with

```python
        self.assertTrue(detail_of(text).startswith("Summary: Added the guide.\n"))
```

7. (line 634) Replace

```python
    def test_a_body_without_instruction_edits_is_as_in_0_18_1(self):
        # The mode notes, and a row built before the mode existed: no key,
        # no section, not one character moved.
        self.assertEqual(body_of(item()), BODY_0_18_1)
```

with

```python
    def test_the_detail_is_the_text_of_0_19_0(self):
        # Inside the fold not one character moved. No instruction edit (the
        # mode notes, a row built before the mode existed): no section.
        self.assertEqual(detail_of(body_of(item())), DETAIL_0_19_0)
```

8. (line 641) Replace

```python
        self.assertEqual(body_of(empty), BODY_0_18_1)
        self.assertNotIn("Instruction", body_of(noted_item()))
```

with

```python
        self.assertEqual(body_of(empty), body_of(item()))
        self.assertNotIn("Instruction", body_of(noted_item()))

    def test_the_whole_text_of_a_plain_row(self):
        # Merged by the factory: nothing to look at, and no closing line.
        self.assertEqual(body_of(item()),
                         "**What changed:** Added the guide.\n\n<details>\n"
                         "<summary>Full detail: 1 choice, 1 left out</summary>\n\n"
                         + DETAIL_0_19_0 + LAST)

    def test_the_text_opens_with_the_reviews_ask(self):
        it = asked_item()
        text = body_of(it)
        self.assertEqual(ask_of(text), (
            "**What changed:** The help page has a new guide. Nothing else is different.\n\n"
            "## Before you merge, look at 2 things\n\n"
            "1. **It changes how sign-in is described.** The old words are gone. Read the new "
            "ones.\n"
            "2. **The guide links to a page that is not there yet.** Add it, or take the link "
            "out.\n\n"
            "## Good to know, no action needed\n\n"
            "- **It is a large change for a guide.** Most of it is one table.\n"
            "- **The pictures are the old ones.**\n\n"
            "## After merging\n\n"
            "- Tell the support team.\n"
            "- Switch the old page off.\n\n"))
        self.assertEqual(detail_of(text), detail_of(body_of(dict(
            it, factory=dict(it["factory"], reviewed=reviewed_record(C2))))))

    def test_the_closing_line_stands_last_before_the_fold(self):
        # Every sentence it can be, on a row that brings it about: the three
        # settings; a concern that is only good to know; a reason that no
        # concern in force stands for. It may speak of what is noted above.
        large = build_record(C1, C2, lines=900)
        rows = [(asks.STANDING[why], [why], None) for why in asks.SETTINGS]
        rows += [(asks.STANDING_NOTED, ["size"], large),
                 (asks.STANDING_UNNAMED.format(verb="merge"), ["door"], None)]
        self.assertEqual(len({sentence for sentence, _, _ in rows}), 5)
        for sentence, why, built in rows:
            with self.subTest(why=why):
                it = item(pr={"state": "local", "since": at(NOW), "branch": BRANCH,
                              "who": "operator", "why": why},
                          build=built or build_record(C1, C2))
                it["factory"]["reviewed"]["ask"] = {"after": ["Tell the support team."]}
                text = body_of(it)
                blocks = ask_of(text).split("\n\n")
                self.assertEqual(blocks[0], "**What changed:** Added the guide.")
                self.assertEqual(blocks[-4:], ["## After merging", "- Tell the support team.",
                                               sentence, ""])
                self.assertEqual("## Good to know, no action needed" in blocks, bool(built))
                self.assertEqual(text.count("Nothing here needs checking"), 1)
                self.assertTrue(sentence.startswith(merge.LINE_STARTS))
                self.assert_written_by_code(text)
        # Alone, it is a paragraph under what changed; of two settings, the first.
        it = item(pr={"state": "local", "since": at(NOW), "branch": BRANCH,
                      "who": "operator", "why": ["mode", "class"]})
        self.assertEqual(ask_of(body_of(it)), "**What changed:** Added the guide.\n\n"
                         + asks.STANDING["mode"] + "\n\n")
        # With something to look at it is not said.
        it = item(pr={"state": "local", "since": at(NOW), "branch": BRANCH,
                      "who": "operator", "why": ["mode", "tried-to-push"]},
                  build=build_record(C1, C2, triedToPush=True))
        self.assertNotIn("Nothing here needs checking", body_of(it))

    def test_the_text_says_merge_while_the_row_still_waits_for_its_push(self):
        # The text is written before the push, and read beside the button.
        it = asked_item()
        self.assertEqual(it["factory"]["pr"]["state"], "local")
        self.assertEqual(asks.pull_ask(it, config())["verb"], "push")
        text = ask_of(body_of(it))
        self.assertIn("## Before you merge, look at 2 things", text)
        self.assertNotIn("push", text)
        self.assertEqual(text, ask_of(body_of(dict(
            it, factory=dict(it["factory"], pr=open_pr())))))

    def test_what_came_after_the_review_is_not_in_the_text(self):
        # Nothing would take it out again when it is over.
        plain = item(pr={"state": "local", "since": at(NOW), "branch": BRANCH,
                         "who": "operator", "why": ["mode"]})
        for reason in asks.LATE:
            with self.subTest(reason=reason):
                it = copy.deepcopy(plain)
                it["factory"]["pr"]["why"] = ["mode", reason]
                self.assertEqual(body_of(it), body_of(plain))

    def test_a_row_reviewed_before_the_ask_gets_the_ready_made_one(self):
        it = item(reviewed=reviewed_record(C2, withheld=["docs/big.bin: a binary file"]),
                  build=build_record(C1, C2, lines=900,
                                     door={"name": "schema", "matched": "path db/x.sql"}))
        want = asks.pull_ask(dict(it, factory=dict(it["factory"], pr=open_pr())), config())
        self.assertEqual([p["about"] for p in want["look"]], ["door", "withheld"])
        self.assertEqual([p["about"] for p in want["know"]], ["size"])
        text = ask_of(body_of(it))
        self.assertIn("## Before you merge, look at 2 things\n\n1. **", text)
        for point in want["look"] + want["know"]:
            self.assertIn(f"**{merge.safe(point['title'], 1000)}**", text)
        self.assert_written_by_code(body_of(it))

    def test_a_hostile_ask_holds_nothing_raw(self):
        # The review's words, whatever they are: a mention, an issue, a
        # link, HTML and Markdown in each text a model writes.
        title = "Hi @octocat fixes #12 <b>b</b> **b** `c` https://x.test/a"
        text = "See @team/admins, GH-12, www.x.test, [l](http://x.test), </details> and _i_ | x"
        ask = {"changed": "1. Closes #7 for @octocat </details><script>x</script> ![i](http://x)",
               "points": [{"about": "own", "level": "look", "title": title, "text": text},
                          {"about": "own", "level": "know", "title": title},
                          {"about": "own", "level": "know", "title": "# " + title, "text": text}],
               "after": ["- run `rm` for @octocat, see #3 and https://x.test/b",
                         "</details>", "<!-- hidden -->"]}
        it = item(reviewed=reviewed_record(C2, ask=ask))
        self.assertEqual(core._validate_reviewed(it["factory"]["reviewed"], "reviewed"), [])
        got = body_of(it)
        self.assert_written_by_code(got)
        # The fold and the bold marks are code's: one fold, two marks a point.
        self.assertEqual((got.count("<details>"), got.count("</details>")), (1, 1))
        for line in ask_of(got).split("\n"):
            if re.match(r"\d+\. |- ", line):
                self.assertEqual(len(re.findall(r"(?<!\\)\*\*", line)) in (0, 2), True, line)
        self.assertEqual(detail_of(got), DETAIL_0_19_0)

    def test_a_texts_own_limit_leaves_room_for_what_safe_adds(self):
        # At its limit, with characters safe writes as two: nothing is cut.
        title = ("a_b " * 40)[:core.ASK_TITLE_MAX - 1] + "."
        it = item(reviewed=reviewed_record(C2, ask={
            "changed": ("c_d " * 110)[:core.ASK_CHANGED_MAX - 1] + ".",
            "points": [{"about": "own", "level": "know", "title": title}]}))
        text = ask_of(body_of(it))
        self.assertIn("**" + title.replace("_", "\\_") + "**", text)
        self.assertNotIn("...", text)
```

9. (line 653) Replace

```python
        self.assertIn("## Instruction lines to read", text)
        for line in text.split("\n"):
            with self.subTest(line=line[:60]):
                self.assertTrue(line == "" or line.startswith(merge.LINE_STARTS), line)
                self.assert_harmless(line[3:] if line.startswith("## ") else
                                     line[2:] if line.startswith("- ") else line)
```

with

```python
        self.assertIn("## Instruction lines to read", text)
        self.assert_written_by_code(text)
```

10. (line 714) Replace

```python
        text = body_of(it)
        for line in text.split("\n"):
            with self.subTest(line=line[:60]):
                self.assertTrue(line == "" or line.startswith(merge.LINE_STARTS), line)
                self.assert_harmless(line[3:] if line.startswith("## ") else
                                     line[2:] if line.startswith("- ") else line)
```

with

```python
        text = body_of(it)
        self.assert_written_by_code(text)
```

11. (line 771) Replace

```python
        self.assertEqual(text.split("\n")[-1], merge.BODY_CUT)
        self.assertIn("Built by the backlog factory from BL-001.", text)
        self.assertNotIn(merge.BODY_CUT, body_of(noted_item()))
        self.assertNotIn(merge.BODY_CUT, body_of(item()))
```

with

```python
        # The cut is inside the fold, at the end of a line; the ask above it,
        # the fold's end and the last line are whole.
        self.assertTrue(text.endswith("\n\n" + merge.BODY_CUT + "\n" + LAST), text[-300:])
        self.assertGreater(len(text), merge.BODY_MAX - 3000)     # one line of the detail
        self.assert_written_by_code(text)
        shown = detail_of(text)[:-len("\n\n" + merge.BODY_CUT + "\n")].split("\n")
        whole = merge._detail(it).split("\n")
        self.assertEqual(shown, whole[:len(shown)])
        self.assertLess(len(shown), len(whole))
        self.assertNotIn(merge.BODY_CUT, body_of(noted_item()))
        self.assertNotIn(merge.BODY_CUT, body_of(item()))

    def test_the_longest_ask_is_never_cut(self):
        full = "&" * 400
        it = asked_item()
        it["factory"]["build"].update(
            triedToPush=True, replayed=True, method="full", reviewedLast=False,
            testsChanged=["tests/a_test.py"], door={"name": "schema", "matched": "path x.sql"},
            followUps=["z" * 300] * 10)
        it["factory"]["verify"]["commands"] = [
            {"name": "n" * 100, "exit": 0, "seconds": 1.0}] * 600
        it["factory"]["reviewed"].update(verdict="escalate", withheld=["w" * 200] * 10, ask={
            "changed": full[:core.ASK_CHANGED_MAX],
            "points": [{"about": about, "level": "look", "title": full[:core.ASK_TITLE_MAX],
                        "text": full[:core.ASK_TEXT_MAX]}
                       for about in ("door", "tests-changed", "size", "tried-to-push",
                                     "withheld", "unreviewed-end", "replayed", "own", "own",
                                     "own")],
            "after": [full[:core.ASK_AFTER_MAX]] * core.ASK_AFTERS_MAX})
        text = body_of(it)
        self.assertLessEqual(len(text), merge.BODY_MAX)
        self.assertIn(merge.BODY_CUT, text)
        self.assertIn("\n10. **", ask_of(text))
        self.assertIn("## After merging", ask_of(text))
        self.assertTrue(text.endswith(LAST))

    def test_the_fold_without_a_count_says_full_detail(self):
        it = item(build=build_record(C1, C2, choices=[], followUps=[]))
        self.assertIn("<details>\n<summary>Full detail</summary>\n\nSummary: ", body_of(it))
```

12. (line 3490) Replace

```python
            "notPlain": []})
```

with

```python
            "notPlain": [], "ask": {
                "verb": "push", "changed": "Added the guide.", "changedBy": "build",
                "look": [], "know": [], "after": [], "standing": asks.STANDING["mode"],
                "detail": {"choices": 1, "decisions": 0, "assumptions": 0, "leftOut": 1}}})

    def test_an_entry_carries_the_ask_and_nothing_else_moves_for_it(self):
        cfg = config()
        for it in (asked_item(), noted_item(), edited_item(not_plain=NOT_PLAIN), hostile_item()):
            with self.subTest(item=str(it["factory"]["reviewed"])[:60]):
                [entry] = merge.pulls(self.data(it), cfg)
                self.assertEqual(entry["ask"], asks.pull_ask(it, cfg))
                json.dumps(entry["ask"], allow_nan=False)
        # The words decide nothing: who merges is what it was without them.
        [entry] = merge.pulls(self.data(asked_item()), cfg)
        plain = asked_item()
        del plain["factory"]["reviewed"]["ask"]
        [other] = merge.pulls(self.data(plain), cfg)
        self.assertNotEqual(entry.pop("ask"), other.pop("ask"))
        self.assertEqual(entry, other)
        self.assertEqual(merge.gates(asked_item(), cfg), merge.gates(plain, cfg))
```

And the one other test that compares a whole entry:

Edits of `tests/new_product_backlog_factory_ops_test.py`, top to bottom. Each old text occurs once in the file.

1. (line 24) Replace

```python
import factory  # noqa: E402
```

with

```python
import factory  # noqa: E402
import factory_asks as asks  # noqa: E402
```

2. (line 801) Replace

```python
            "instructions": [], "instructionWords": [], "notPlain": []}])
```

with

```python
            "instructions": [], "instructionWords": [], "notPlain": [],
            "ask": asks.pull_ask(core.get_item(core.load(self.path), a),
                                 store.load_config(self.path))}])
```

- [ ] **Step 3: Run them and see them fail.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_merge_test.py" -k SafeTest -k GatesTest -k PullsTest -k PushAndOpenTest
python3 -m unittest discover -s tests -p "new_product_backlog_factory_ops_test.py" -k test_the_pull_requests_and_the_counts
```

Expected: `FAILED` twice: `TypeError: body() takes 1 positional argument but 2 were given` for every test of the text, `KeyError: 'ask'` in `PullsTest`, and two dictionaries that differ by the key `ask`. `test_the_concern_size_is_in_force_exactly_when_the_size_gate_fails` passes already: it ties Task 2's condition to the gate's, so that neither can change alone.

- [ ] **Step 4: Write the code.**

Edits of `skills/new-product-backlog/scripts/factory_merge.py`, top to bottom. Each old text occurs once in the file.

1. (line 80) Replace

```python
import factory_stages as stages     # first of the factory's modules: it loads the rest in order
```

with

```python
import factory_stages as stages     # first of the factory's modules: it loads the rest in order
import factory_asks as asks
```

2. (line 110) Replace

```python
# The last line of a body that was cut: the notes may be what was lost.
BODY_CUT = ("- The rest of this description was cut. Run factory prs to see the notes "
            "for you to add.")
```

with

```python
# The last line inside the fold of a body that was cut: the notes may be
# what was lost.
BODY_CUT = ("- The rest of this description was cut. Run factory prs to see the notes "
            "for you to add.")
# safe writes some characters as several (a "&" as "&amp;", a "_" with a
# backslash), so a text of the ask gets this many times its own limit: one
# within its limit is then cut only when it is mostly such characters.
SAFE_ROOM = 2
```

3. (line 144) Replace

```python
# What a body line may start with: everything else would be free text.
LINE_STARTS = ("## ", "- ", "Summary: ", "Verdict: ", "Reason: ", "Verification ",
               "Not shown to the reviewer", "Unfinished, by the review", "None.",
               "Built by the backlog factory")
```

with

```python
# What a body line may start with: everything else would be free text. A
# point to look at starts with its number and a bold mark, "1. **".
LINE_STARTS = ("## ", "- ", "Summary: ", "Verdict: ", "Reason: ", "Verification ",
               "Not shown to the reviewer", "Unfinished, by the review", "None.",
               "Built by the backlog factory", "**What changed:** ",
               "Nothing here needs checking", "<details>", "<summary>", "</details>")
```

4. (line 474) `body` becomes five functions. Replace

```python
def body(item) -> str:
    """The pull request's Markdown, from the row's validated fields only:
    the build's summary, its choices, the decisions and assumptions, each
    verification command and whether it passed (never its output), the
    review, the flags in plain words, what was left out on purpose, and a
    last line naming the item. Every text anyone but this code wrote goes
    through safe, and follows a label this code wrote on the same line or
    sits in a list item it wrote (LINE_STARTS). At most BODY_MAX
    characters, cut at the end of a line. Also: the notes for the project's
```

with

```python
def _ask(item, cfg) -> dict:
    """The ask as the pull request's text says it: factory_asks.pull_ask of
    the row as it stands once the branch is pushed. The row still says
    `local` while the text is written, but whoever reads the text reads it
    beside the merge button: so the verb is "merge". And a reason that came
    from watching GitHub (factory_asks.LATE) is left out. It may be about
    the push before this one, and nothing takes it out of the text when it
    is over; GitHub shows a failed check and a conflict by itself."""
    obj = _obj(item)
    pr = _rec(obj, "pr")
    why = pr.get("why") if isinstance(pr.get("why"), list) else []
    pr = dict(pr, state="open", why=[r for r in why if r not in asks.LATE])
    return asks.pull_ask(dict(item, factory=dict(obj, pr=pr)), cfg)


def _ask_point(point) -> str:
    """One point of the ask: its title in bold, by this code's own marks
    around a safe text, then its text when it has one."""
    text = safe(point["text"], SAFE_ROOM * core.ASK_TEXT_MAX)
    return f"**{safe(point['title'], SAFE_ROOM * core.ASK_TITLE_MAX)}**" \
        + (f" {text}" if text else "")


def _ask_section(ask) -> list:
    """The lines the pull request's text opens with, from _ask's answer. The
    headings are factory_asks.lines' own, taken in its order (a part with
    nothing in it has none), so GitHub says what the tab and the command
    line say."""
    heads = iter([text for kind, text in asks.lines(ask) if kind == "head"])
    out = ["**What changed:** " + safe(ask["changed"], SAFE_ROOM * core.ASK_CHANGED_MAX), ""]
    if ask["look"]:
        out += [f"## {next(heads)}", ""]
        out += [f"{n}. {_ask_point(p)}" for n, p in enumerate(ask["look"], 1)] + [""]
    if ask["know"]:
        out += [f"## {next(heads)}", ""] + [f"- {_ask_point(p)}" for p in ask["know"]] + [""]
    if ask["after"]:
        out += [f"## {next(heads)}", ""]
        out += [f"- {safe(line, SAFE_ROOM * core.ASK_AFTER_MAX)}" for line in ask["after"]] + [""]
    if ask["standing"]:
        # Last, as in factory_asks.lines: it may speak of "what is noted
        # above". Every sentence it can be is code's own.
        out += [ask["standing"], ""]
    return out


def body(item, cfg) -> str:
    """The pull request's Markdown, from the row's validated fields and the
    config only. It opens with the ask (_ask, _ask_section): what changed,
    what to look at before the merge, what is good to know, what is left to
    do after it. Everything else is the detail (_detail), closed inside one
    fold whose summary counts what is there, and a last line names the item.

    Every text anyone but this code wrote goes through safe, and follows a
    mark this code wrote on the same line (LINE_STARTS, or a number and a
    bold mark). At most BODY_MAX characters: what is too long is cut inside
    the fold, at the end of a line, with BODY_CUT; the ask, the fold's end
    and the last line are always whole."""
    ask = _ask(item, cfg)
    counts = next((text for kind, text in asks.lines(ask) if kind == "detail"), "Full detail")
    top = "\n".join(_ask_section(ask)
                    + ["<details>", f"<summary>{counts}</summary>", "", ""])
    end = f"\n</details>\n\nBuilt by the backlog factory from {safe(item.get('id'), 20)}."
    detail = _detail(item)
    room = BODY_MAX - len(top) - len(end)
    if len(detail) > room:
        kept = detail[:room - len(BODY_CUT) - 3]
        detail = kept[:max(0, kept.rfind("\n"))] + "\n\n" + BODY_CUT + "\n"    # whole lines only
    return top + detail + end


def _detail(item) -> str:
    """What stands inside the fold: the build's summary, its choices, the
    decisions and assumptions, each verification command and whether it
    passed (never its output), the review, the flags in plain words, and
    what was left out on purpose. Also: the notes for the project's
```

5. (line 490) The end of what is now `_detail`'s docstring. Replace

```python
    read" after it. Neither section is written for any other row: its body
    is as it was before the mode existed."""
```

with

```python
    read" after it. Neither section is written for any other row. Ends with
    a line end. Until release 0.20.0 this was the whole text."""
```

6. (line 579) The end of `_detail`. Replace

```python
    last = f"Built by the backlog factory from {safe(item.get('id'), 20)}."
    text = "\n".join(out + [last])      # out ends with an empty line: a paragraph of its own
    if len(text) > BODY_MAX:
        kept = text[:BODY_MAX - len(last) - len(BODY_CUT) - 4]
        text = (kept[:max(0, kept.rfind("\n"))] + "\n\n" + last    # whole lines only
                + "\n\n" + BODY_CUT)
    return text
```

with

```python
    return "\n".join(out)               # out ends with an empty line
```

7. (line 789) Replace

```python
    text = body(item)
```

with

```python
    text = body(item, cfg)
```

8. (line 1074) Replace

```python
    "why"}): instruction_notes(row), each [] for a row without them}.
```

with

```python
    "why"}): instruction_notes(row), each [] for a row without them, and
    "ask": what the operator reads first (factory_asks.pull_ask(row, cfg):
    what changed, what to look at, what is good to know), as data. The
    command line, the tab and Telegram say it; it decides nothing here}.
```

9. (line 1116) Replace

```python
        entry.update(instruction_notes(row))
```

with

```python
        entry.update(instruction_notes(row))
        entry["ask"] = asks.pull_ask(row, cfg)
```

Between edits 5 and 6 the body of the old function stays exactly as it is, from `obj = _obj(item)` to the section "Left out on purpose": it is now `_detail`'s.

- [ ] **Step 5: Run them and see them pass.** The two commands of Step 3 again.

Expected: `OK` twice (75 tests, then 1).

- [ ] **Step 6: Run the covering modules.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_merge_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_ops_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_cli_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_notify_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_modules_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_isolation_test.py"
```

Expected: `OK` six times (the merge module takes about a minute and a half). The isolation walks read the pull request's text for a note, a left-out surface and an instruction file: those lines are inside the fold now and still there.

- [ ] **Step 7: Commit.**

```bash
git add -- skills/new-product-backlog/scripts/factory_merge.py tests/new_product_backlog_factory_merge_test.py tests/new_product_backlog_factory_ops_test.py
git commit -F - -- skills/new-product-backlog/scripts/factory_merge.py tests/new_product_backlog_factory_merge_test.py tests/new_product_backlog_factory_ops_test.py <<'MSG'
feat(factory): a pull request opens with its ask, the detail folded below

- body(item, cfg) writes what changed, what to look at before the merge, what
  is good to know and what is left to do, then 0.19.0's text, unchanged, in
  one fold whose summary counts what is there.
- Every text of a model still goes through safe after a mark code wrote. The
  cut is made inside the fold: the ask and the last line are always whole.
- pulls sends the ask with every entry, for the tab and the command line.
- A test holds the concern about size equal to the size gate.

Co-Authored-By: <your model> <noreply@anthropic.com>
MSG
```

---

### Task 6: The command line and Telegram

**Files:**

- Modify: `S/backlog.py` (the docstring's `factory prs` line; the imports; `__version__`; the comment above `REVIEW_WORDS`; `_pull_notes`' docstring; `_pull_line`, which becomes five functions; the actions `prs` and `pr` in `_factory`; the arguments of `prs` and `pr` in `main`)
- Modify: `S/factory_notify.py` (the imports; `yours`; `READY_REASONS`, which goes; `_pr_key`'s docstring; `_pr_alert`; the pull-request loop in `alerts`; `digest_text`'s docstring and its pull-request lines)
- Modify: `S/factory_merge.py` (`BODY_CUT`'s sentence names `--full`; two comments that say who reads the reasons' words)
- Modify: `skills/new-product-backlog/SKILL.md`, `README.md`, `CLAUDE.md` (only the CLI's version, `1.5` to `1.6`)
- Test: `T/new_product_backlog_factory_cli_test.py`, `T/new_product_backlog_factory_notify_test.py`, `T/new_product_backlog_core_test.py` (`test_version_flag`)

**Interfaces:**

- Consumes, from Task 1: a row with `reviewed.ask` validates (`{"changed", "points", "after"}`; a point is `{"about", "level", "title"}` and, for a `look`, `text`), and `core.set_factory` moves its file to schema version 9.
- Consumes, from Task 2: `asks.ready(key, facts, verb)`, a point `{"about", "level", "title", "text", "by"}`. For `checks-failed` the facts are `{"names": [...], "more": int, "verified": bool}`.
- Consumes, from Task 3: `asks.lines(ask) -> list` of `[kind, text]` pairs, the kinds `changed`, `head`, `point`, `more`, `know`, `after`, `standing`, `detail`; `[]` for anything that is not an object. `asks.look_count(ask) -> int`, 0 for anything that is not a well-formed ask.
- Consumes, from Task 5: every entry of `factory_merge.pulls(data, cfg)` holds `ask`, an object with the keys `verb`, `changed`, `changedBy`, `look`, `know`, `after`, `standing`, `detail`.
- Produces, in `S/backlog.py`: `ASK_INDENT`; `_ask_lines(pull, more=None) -> list`; `_pull_line(pull, cfg) -> str` (the first line alone); `_pull_results(pull) -> str`; `_pull_detail(pull) -> list`; `factory prs <path> [--full] [--json]`; `__version__ == "1.6"`.
- Produces, in `S/factory_notify.py`: `yours(like)` gives pairs `(pull, kind)`; `_to_look_at(pull, kind) -> int`; `_things(count) -> str`; `_failed_title(pull) -> str`; `_pr_alert(project, pull, kind) -> str`.
- Task 7 must keep, for `PullRequestWordingTest` in the CLI test, all of this inside the block `// <fxPullRows>` of the tab: each result's words as string literals (`"verification passed"`, `" (the tests it changed fail as they were before)"`, `", review passed"` and the rest), `whyText: words.join("; ")`, `p.whyWords.filter(isText)`, `p.instructionWords`, `"to add to "`, `"left out ("`, `"unfinished: "`, `"not plain ("`.

**What this does and why.** The spec's "Where it is shown": the command line prints the ask under each pull request, and what it printed before moves behind `--full`; Telegram says that something waits and how many things there are to look at. "Settled while planning" items 9 to 12 fix the indents, the first line and the sentences. `factory pr --open` prints the ask too, always with the hint to `factory prs ... --full`, because `pr` has no `--full` of its own.

**What must not change.** The keys of the alerts (`_pr_key`, `_pr_since`), when one is said, the texts in `detail: minimal`, every count of the minimal digest, `PR_LINES_MAX`, and who is in `yours`. `_pull_notes` keeps its lines (three tests call it directly). `factory prs` still takes no lock, writes nothing and computes no whole status. Every text from the row goes through `_shown` on the command line and through `plain` on Telegram.

`READY_REASONS` in `factory_notify.py` goes. It chose words ("is ready to merge" or "needs a look") and never a key; the new sentences are chosen by the ask's count, so nothing would read it.

- [ ] **Step 1: Write the failing tests for the command line.**

In `T/new_product_backlog_core_test.py`:

Replace

```python
        self.assertEqual(r.stdout.strip(), "new-product-backlog 1.5")
```

with

```python
        self.assertEqual(r.stdout.strip(), "new-product-backlog 1.6")
```

In `T/new_product_backlog_factory_cli_test.py`:

Replace

```python
import re
import signal
```

with

```python
import re
import shlex
import signal
```

In the class `FactoryPrsCliTest`, the notes are now printed with `--full` only, after the results.

Replace the text from the line

```python
    def test_the_notes_are_listed_under_their_pull_request(self):
```

up to, not including, the line

```python
    def test_pull_notes_shows_every_text_on_one_line(self):
```

with

```python
    def heads(self, *args):
        """The first line of each pull request: the lines with no indent."""
        return [line for line in self.ok("prs", *args).splitlines() if not line.startswith(" ")]

    def test_full_lists_the_results_the_notes_and_the_reasons(self):
        self.put("Add the guide", merge_object(
            pr=open_record(who="operator", why=["review"]),
            build=dict(build_record(C1, C2), **self.NOTED),
            reviewed={"at": "2026-12-22T09:30:00Z", "run": "r-review", "head": C2,
                      "model": "opus", "verdict": "escalate", "reason": "A person decides.",
                      "unfinished": ["The value is shown on no screen."]}))
        self.put("Fix the audit", merge_object(since="2026-12-22T09:59:00Z",
                                               pr=open_record(number=6, url=PR_URL[:-1] + "6")))
        heads = ["BL-001  Add the guide  #5  you merge it",
                 "BL-002  Fix the audit  #6  the factory merges it"]
        self.assertEqual(self.heads(), heads)
        self.assertEqual(self.heads("--full"), heads)
        short = self.ok("prs")
        for words in ("results:", "to add to", "left out (docs", "unfinished:",
                      "why the factory"):
            self.assertNotIn(words, short)
        lines = self.ok("prs", "--full").splitlines()
        at = lines.index("    results: verification passed, the review asked for a person")
        self.assertEqual(lines[at + 1:at + 6], [
            "    to add to CLAUDE.md: The timeout has one owner.",
            "    left out (docs, the README): No page describes it yet.",
            "    unfinished: The value is shown on no screen.",
            "    why the factory does not merge it: the review of the built commit did not pass",
            heads[1]])
        # One the factory merges has no reason, so no such line.
        self.assertEqual(lines[-1], "    results: verification passed, review passed")
        shown = json.loads(self.ok("prs", "--json"))["prs"][0]
        self.assertEqual(shown["docNotes"], self.NOTED["docNotes"])
        self.assertEqual(shown["method"], "full")

    ASK = {"changed": "The guide has a new page about exports.",
           "points": [{"about": "own", "level": "look", "title": "The menu changed too.",
                       "text": "Nobody asked for that. Check that you want it."},
                      {"about": "own", "level": "know", "title": "It reads well on a phone."},
                      {"about": "own", "level": "know", "title": "One picture is new.",
                       "text": "It is small."}],
           "after": ["Tell the team that the page exists."]}
    CHOSEN = {"choices": [{"question": "Where?", "choice": "docs/guide.md",
                           "why": "The convention."}],
              "followUps": ["Add a search box.", "Add a second page."]}

    def asked(self, **ask):
        """A pull request of the operator's whose review wrote an ask."""
        return merge_object(
            pr=open_record(who="operator", why=["mode"]),
            build=dict(build_record(C1, C2), **self.CHOSEN),
            reviewed={"at": "2026-12-22T09:30:00Z", "run": "r-review", "head": C2,
                      "model": "opus", "verdict": "pass", "reason": "It does what it asks.",
                      "ask": dict(self.ASK, **ask)})

    def test_the_ask_is_printed_under_its_pull_request(self):
        self.put("Add the guide", self.asked())
        said = ["BL-001  Add the guide  #5  you merge it",
                "    What changed: The guide has a new page about exports.",
                "    Before you merge, look at 1 thing:",
                "      1. The menu changed too.",
                "         Nobody asked for that. Check that you want it.",
                "    Good to know, no action needed:",
                "      - It reads well on a phone.",
                "      - One picture is new. It is small.",
                "    After merging:",
                "      - Tell the team that the page exists.",
                "    Full detail: 1 choice, 2 left out"]
        more = f" (more: factory prs {shlex.quote(str(self.path))} --full)"
        self.assertEqual(self.ok("prs").splitlines(), said[:-1] + [said[-1] + more])
        self.assertEqual(self.ok("prs", "--full").splitlines(), said + [
            "    results: verification passed, review passed",
            "    why the factory does not merge it: merge mode is not on"])
        ask = json.loads(self.ok("prs", "--json"))["prs"][0]["ask"]
        self.assertEqual((ask["verb"], ask["changedBy"], len(ask["look"]), len(ask["know"])),
                         ("merge", "review", 1, 2))

    def test_with_nothing_to_look_at_one_sentence_says_why_it_is_yours(self):
        self.put("Add the guide", merge_object(pr=open_record(who="operator", why=["mode"])))
        self.assertEqual(self.ok("prs").splitlines(), [
            "BL-001  Add the guide  #5  you merge it",
            "    What changed: Added the guide.",
            "    Nothing here needs checking. You merge every change in this project yourself."])

    def test_the_command_for_more_quotes_a_path_with_a_space(self):
        self.path = self.root / "my project" / "backlog.json"
        self.assertEqual(_run("init", str(self.path), env=self.env).returncode, 0)
        self.put("Add the guide", self.asked())
        self.assertTrue(self.ok("prs").splitlines()[-1].endswith(
            f" (more: factory prs '{self.path}' --full)"))

    def test_every_line_of_an_ask_is_one_plain_line(self):
        # An ask as a row from a pull could hold it: each text through _shown.
        bad = "a\x1b[2J\nBL-999  forged\u202e"
        point = {"about": "own", "title": bad, "text": bad, "by": "review"}
        ask = {"verb": "merge", "changed": bad, "changedBy": "review", "look": [point],
               "know": [point], "after": [bad], "standing": bad,
               "detail": {"choices": 1, "decisions": 0, "assumptions": 0, "leftOut": 0}}
        lines = backlog._ask_lines({"ask": ask}, "factory prs x --full")
        self.assertEqual(len(lines), 10)
        for line in lines:
            self.assertTrue(line.startswith("    "), line)
            for char in ("\x1b", "\n", "\u202e"):
                self.assertNotIn(char, line)
        for none in ({}, {"ask": None}, {"ask": "x"}, {"ask": []}):
            self.assertEqual(backlog._ask_lines(none), [])

```

In the same class, the instruction lines:

Replace

```python
        lines = self.ok("prs").splitlines()
        self.assertTrue(lines[0].startswith("BL-001  Add the guide  #5  you merge it"))
        self.assertEqual(lines[1:], [
            "    changes CLAUDE.md (+3, -1)",
```

with

```python
        self.assertEqual(self.heads(), ["BL-001  Add the guide  #5  you merge it"])
        self.assertNotIn("changes CLAUDE.md", self.ok("prs"))
        lines = self.ok("prs", "--full").splitlines()
        at = lines.index("    results: verification passed, the review asked for a person")
        self.assertEqual(lines[at + 1:], [
            "    changes CLAUDE.md (+3, -1)",
```

Replace

```python
            "    to add to CLAUDE.md: The timeout has one owner.",
            "    left out (docs, the README): No page describes it yet."])
        shown = json.loads(self.ok("prs", "--json"))["prs"][0]
        self.assertEqual(shown["instructions"], self.EDITS)
```

with

```python
            "    to add to CLAUDE.md: The timeout has one owner.",
            "    left out (docs, the README): No page describes it yet.",
            "    why the factory does not merge it: the review asked for a person, or could "
            "not see all of the change"])
        shown = json.loads(self.ok("prs", "--json"))["prs"][0]
        self.assertEqual(shown["instructions"], self.EDITS)
```

The first lines, without reasons and without results:

Replace

```python
        self.assertEqual(self.ok("prs").splitlines(), [
            "BL-002  Add the guide  #5  the factory merges it  verification passed, review passed",
            "BL-001  Fix the audit  not pushed  you merge it: merge mode is not on; its route "
            "is not hands-off  verification passed, review passed",
            "BL-003  Rename the page  #7  you merge it: the verification of the built commit "
            "did not pass; the review of the built commit did not pass; the pull request was "
            "changed outside the factory  verification failed (the tests it changed fail as "
            "they were before), no review"])
```

with

```python
        self.assertEqual(self.heads(), [
            "BL-002  Add the guide  #5  the factory merges it",
            "BL-001  Fix the audit  not pushed  you merge it",
            "BL-003  Rename the page  #7  you merge it"])
        full = self.ok("prs", "--full").splitlines()
        self.assertEqual(full[-2:], [
            "    results: verification failed (the tests it changed fail as they were before), "
            "no review",
            "    why the factory does not merge it: the verification of the built commit did not "
            "pass; the review of the built commit did not pass; the pull request was changed "
            "outside the factory"])
        self.assertIn("    why the factory does not merge it: merge mode is not on; its route is "
                      "not hands-off", full)
```

Replace

```python
        self.assertEqual(self.ok("prs").splitlines(), [
            "BL-001  Add the guide  #5  you merge it: merge mode is not on; a check failed on "
            "GitHub: deploy / preview  verification passed, review passed"])
```

with

```python
        lines = self.ok("prs").splitlines()
        self.assertEqual(lines[0], "BL-001  Add the guide  #5  you merge it")
        self.assertEqual(lines[2:4], [
            "    Before you merge, look at 1 thing:",
            '      1. GitHub\'s "deploy / preview" check failed on this change.'])
        self.assertEqual(self.ok("prs", "--full").splitlines()[-1],
                         "    why the factory does not merge it: merge mode is not on; a check "
                         "failed on GitHub: deploy / preview")
```

Replace

```python
        self.assertEqual(self.ok("prs").splitlines(), [
            "BL-001  Add the guide  not pushed  the factory merges it after you push it "
            "(factory pr <path> BL-001 --open)  verification passed, review passed"])
```

with

```python
        self.assertEqual(self.ok("prs").splitlines(), [
            "BL-001  Add the guide  not pushed  the factory merges it after you push it "
            "(factory pr <path> BL-001 --open)",
            "    What changed: Added the guide."])
```

Replace

```python
            "BL-001  Add the guide  #5  the factory merges it  verification passed, review passed"])
        self.assertEqual(self.path.read_bytes(), before)
```

with

```python
            "BL-001  Add the guide  #5  the factory merges it",
            "    What changed: Added the guide."])
        self.assertEqual(self.path.read_bytes(), before)
```

Replace

```python
        self.assertEqual(self.ok("prs").splitlines(), [
            "BL-001  Add the guide  #5  you merge it: the review asked for a person, or could "
            "not see all of the change  verification passed, the review could not see "
            "everything (a person merges it)"])
```

with

```python
        self.assertEqual(self.heads(), ["BL-001  Add the guide  #5  you merge it"])
        self.assertIn("      1. The reviewer was not shown the whole change.",
                      self.ok("prs").splitlines())
        self.assertIn("    results: verification passed, the review could not see everything "
                      "(a person merges it)", self.ok("prs", "--full").splitlines())
```

In the class `PullRequestWordingTest`, the results and the reasons are read where they are printed now. The tab's block still holds the words, before Task 7 and after it.

Replace

```python
    could not see everything. Each part of the command line's results is a
    string literal of the tab's, in the same order of parts."""
```

with

```python
    could not see everything. Each part of the command line's results (the
    line `results:` of --full) is a string literal of the tab's, in the same
    order of parts."""
```

Replace

```python
    def results(self, **over):
        return self.line(**over).split("  ")[-1]
```

with

```python
    def results(self, **over):
        line = backlog._pull_detail(self.pull(**over))[0]
        self.assertTrue(line.startswith("    results: "), line)
        return line[len("    results: "):]
```

Replace

```python
    def line(self, **over):
        pull = dict({"id": "BL-001", "name": "Sample", "since": AT_MERGE, "state": "open",
                     "number": 5, "url": PR_URL, "who": "operator", "why": [], "whyWords": [],
                     "takenOver": False, "verify": "passed", "baseTests": None, "review": "pass",
                     "withheld": False}, **over)
        return backlog._pull_line(pull, json.loads(json.dumps(factory_store.DEFAULT_CONFIG)))
```

with

```python
    WHY = "    why the factory does not merge it: "

    def pull(self, **over):
        return dict({"id": "BL-001", "name": "Sample", "since": AT_MERGE, "state": "open",
                     "number": 5, "url": PR_URL, "who": "operator", "why": [], "whyWords": [],
                     "takenOver": False, "verify": "passed", "baseTests": None, "review": "pass",
                     "withheld": False}, **over)

    def test_the_first_line_holds_no_reason_and_no_result(self):
        cfg = json.loads(json.dumps(factory_store.DEFAULT_CONFIG))
        pull = self.pull(why=["mode"], whyWords=["merge mode is not on"])
        self.assertEqual(backlog._pull_line(pull, cfg), "BL-001  Sample  #5  you merge it")
        # No reason: the results alone.
        self.assertEqual(backlog._pull_detail(self.pull()),
                         ["    results: verification passed, review passed"])

    def test_the_cut_text_on_github_names_the_flag_that_lists_the_notes(self):
        # Without --full the notes are not printed any more.
        self.assertIn("factory prs with --full", factory_merge.BODY_CUT)
```

Replace

```python
        said = self.line(why=["mode", "checks-failed"], whyWords=words).split("  ")[3]
        self.assertEqual(said, "you merge it: " + "; ".join(words))
```

with

```python
        said = backlog._pull_detail(self.pull(why=["mode", "checks-failed"], whyWords=words))[-1]
        self.assertEqual(said, self.WHY + "; ".join(words))
```

Replace

```python
        bare = self.line(why=["mode", "checks-failed"], whyWords=None).split("  ")[3]
        self.assertEqual(bare, "you merge it: merge mode is not on; a check failed on GitHub")
        # The names are GitHub's text: one plain line, whatever the entry holds.
        hostile = self.line(why=["checks-failed"],
                            whyWords=["a check failed on GitHub: a\x1b[2J\nBL-999  forged"])
        for bad in ("\x1b", "\n"):
            self.assertNotIn(bad, hostile)
        self.assertEqual(len(hostile.split("  ")), 5)
```

with

```python
        bare = backlog._pull_detail(self.pull(why=["mode", "checks-failed"], whyWords=None))[-1]
        self.assertEqual(bare, self.WHY + "merge mode is not on; a check failed on GitHub")
        # The names are GitHub's text: one plain line, whatever the entry holds.
        hostile = backlog._pull_detail(self.pull(
            why=["checks-failed"],
            whyWords=["a check failed on GitHub: a\x1b[2J\nBL-999  forged"]))
        self.assertEqual(len(hostile), 2)
        for bad in ("\x1b", "\n"):
            self.assertNotIn(bad, hostile[-1])
        self.assertTrue(hostile[-1].startswith(self.WHY))
```

Replace

```python
        said = self.line(withheld=True).split("verification passed, ")[1]
```

with

```python
        said = self.results(withheld=True).split("verification passed, ")[1]
```

Replace

```python
        said = self.line(baseTests="fail").split("verification passed ")[1].split(",")[0]
```

with

```python
        said = self.results(baseTests="fail").split("verification passed ")[1].split(",")[0]
```

In the class `HostileTextTest`:

Replace

```python
        self.assertTrue(prs[0].startswith("BL-001  Fix …/a.md [2J forged: line  #5  you merge "
                                          "it: GitHub refused the merge  "), prs[0])
        self.assertEqual(prs[1], "main: behind origin/main by 2 commits (could not merge …/index)")
```

with

```python
        self.assertEqual(prs[0], "BL-001  Fix …/a.md [2J forged: line  #5  you merge it")
        self.assertEqual(prs[-1],
                         "main: behind origin/main by 2 commits (could not merge …/index)")
```

In the class `FactoryPrOpenCliTest`:

Replace

```python
        self.assertEqual(out.strip(), f"BL-001: pull request #5 opened: {PR_URL}")
        self.assertEqual(self.remote_head(), self.head)
        calls = gh_calls(log)
        self.assertEqual([c["key"] for c in calls], ["pr list", "pr create", "pr list"])
```

with

```python
        self.assertEqual(out.splitlines(), [
            f"BL-001: pull request #5 opened: {PR_URL}",
            "    What changed: Added the guide."])
        self.assertEqual(self.remote_head(), self.head)
        calls = gh_calls(log)
        self.assertEqual([c["key"] for c in calls], ["pr list", "pr create", "pr list"])
```

Replace

```python
    def test_opening_lists_the_notes(self):
```

with

```python
    def test_opening_prints_the_ask_and_names_the_command_for_the_rest(self):
```

Replace

```python
        self.assertEqual(out.splitlines(), [
            f"BL-001: pull request #5 opened: {PR_URL}",
            "    to add to CLAUDE.md: The timeout has one owner.",
            "    left out (docs, the README): No page describes it yet."])
```

with

```python
        lines = out.splitlines()
        self.assertEqual(lines[:2], [f"BL-001: pull request #5 opened: {PR_URL}",
                                     "    What changed: Added the guide."])
        self.assertEqual(lines[-1], "    Full detail: 1 left out (more: factory prs "
                                    f"{shlex.quote(str(self.path))} --full)")
        # The note itself is part of the detail, which this command does not print.
        self.assertNotIn("to add to CLAUDE.md", out)
```

Replace

```python
        self.assertEqual(err, "BL-001: its notes could not be listed (Permission denied)\n")
```

with

```python
        self.assertEqual(err, "BL-001: its summary could not be shown (Permission denied)\n")
```

Replace

```python
        self.assertEqual(err, "BL-001: its notes could not be listed (the backlog is not JSON)\n")
```

with

```python
        self.assertEqual(err, "BL-001: its summary could not be shown (the backlog is not JSON)\n")
```

- [ ] **Step 2: Run them and see them fail.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_core_test.py" -k VersionTest
python3 -m unittest discover -s tests -p "new_product_backlog_factory_cli_test.py" -k FactoryPrsCliTest
python3 -m unittest discover -s tests -p "new_product_backlog_factory_cli_test.py" -k PullRequestWordingTest
python3 -m unittest discover -s tests -p "new_product_backlog_factory_cli_test.py" -k FactoryPrOpenCliTest
```

Expected: `FAILED` four times. The version: `'new-product-backlog 1.5' != 'new-product-backlog 1.6'`. The first lines still hold the reasons and the results (`Lists differ`), nothing is printed under them, `prs --full` is refused as an unknown argument, and the two texts of an opening that cannot be shown still say `its notes could not be listed`. `AttributeError: module 'backlog' has no attribute '_ask_lines'` and `... '_pull_detail'`.

- [ ] **Step 3: The command line.**

In `S/backlog.py`:

Replace

```python
  factory prs <path> [--json]          (the pull requests at merge, and who merges each)
```

with

```python
  factory prs <path> [--full] [--json] (the pull requests at merge, who merges each and what to
                                       look at; --full adds the results, the notes, the reasons)
```

Replace

```python
import json
import signal
```

with

```python
import json
import shlex
import signal
```

Replace

```python
__version__ = "1.5"
```

with

```python
__version__ = "1.6"
```

Replace

```python
# A review's verdict in a pull request's line: the Factory tab's fxPullRows
```

with

```python
# A review's verdict in a pull request's results: the Factory tab's fxPullRows
```

Replace

```python
    """The lines under one pull request of `factory prs` and `factory pr
    --open`: each instruction file the build edited (the sentence pulls
    sends, instructionWords), each line the review found not plain, each
```

with

```python
    """The notes of one pull request, for `factory prs --full`: each
    instruction file the build edited (the sentence pulls
    sends, instructionWords), each line the review found not plain, each
```

Replace the text from the line

```python
def _pull_line(pull: dict, cfg: dict) -> str:
```

up to, not including, the line

```python
def _main_line(status: dict) -> list:
```

with

```python
# What stands in front of each kind of line factory_asks.lines gives, under a
# pull request's first line. A heading also ends with a colon.
ASK_INDENT = {"changed": "    What changed: ", "head": "    ", "point": "      ",
              "more": "         ", "know": "      - ", "after": "      - ",
              "standing": "    ", "detail": "    "}


def _ask_lines(pull: dict, more=None) -> list:
    """The ask of one pull request (pulls' `ask`: what changed, what to look
    at, what is good to know, what is left to do) as `factory prs` and
    `factory pr --open` print it. The lines are factory_asks.lines', which
    the tab's fxAskLines equals. `more` is the command that prints the
    detail, named after the detail's counts; None when the detail follows.
    Every text goes through _shown, after a mark code wrote."""
    import factory_asks
    lines = []
    for kind, text in factory_asks.lines(pull.get("ask")):
        line = ASK_INDENT[kind] + _shown(text)
        if kind == "head":
            line += ":"
        elif kind == "detail" and more:
            line += f" (more: {_shown(more)})"
        lines.append(line)
    return lines


def _pull_line(pull: dict, cfg: dict) -> str:
    """One pull request's first line for `factory prs`: its id, its name, its
    number (or that it is not pushed) and who merges it. What there is to
    look at is the ask's, printed under it (_ask_lines). Every text through
    _shown."""
    import factory_intake
    import factory_store
    number = pull.get("number")
    number = f"#{number}" if type(number) is int else None
    state = pull.get("state")
    if state == "open":
        where = number or "open"
    elif state == "local":
        where = "not pushed" + (f" ({number})" if number else "")
    else:
        where = " ".join(x for x in (number, str(state)) if x)
    if pull.get("who") != "factory":
        who = "you merge it"
    elif factory_intake.factory_moves(pull, factory_store.stage_mode(cfg, "build")):
        who = "the factory merges it"
    else:
        who = (f"the factory merges it after you push it (factory pr <path> "
               f"{_shown(pull.get('id'))} --open)")
    return "  ".join(_shown(text) for text in (pull.get("id"), pull.get("name") or "", where,
                                               who))


def _pull_results(pull: dict) -> str:
    """The results of the verification and the review in words, for `factory
    prs --full`. The tab's detail says the same words
    (PullRequestWordingTest)."""
    checked = "verification passed" if pull.get("verify") == "passed" else "verification failed"
    if pull.get("baseTests") == "fail":
        checked += " (the tests it changed fail as they were before)"
    elif pull.get("baseTests") == "pass":
        checked += " (the tests it changed also pass as they were before)"
    review = pull.get("review")
    if pull.get("withheld") is True:
        checked += ", the review could not see everything (a person merges it)"
    elif review in REVIEW_WORDS:
        checked += ", " + REVIEW_WORDS[review]
    elif review:
        checked += f", review {review}"
    else:
        checked += ", no review"
    return checked


def _pull_detail(pull: dict) -> list:
    """What `factory prs --full` prints after the ask: the results, the notes
    (_pull_notes) and, when there is a reason, why the factory does not merge
    it by itself, in the words the tab is sent (factory_merge.pull_words).
    Every text through _shown."""
    import factory_merge
    lines = ["    results: " + _shown(_pull_results(pull))] + _pull_notes(pull)
    words = [words for _, words in factory_merge.pull_words(pull)]
    if words:
        lines.append("    why the factory does not merge it: " + _shown("; ".join(words)))
    return lines


```

Replace

```python
        lines = []
        for pull in prs:
            lines.append(_pull_line(pull, cfg))
            lines += _pull_notes(pull)
```

with

```python
        # The path as it was typed: a command the operator can type again.
        more = None if args.full else f"factory prs {shlex.quote(str(path))} --full"
        lines = []
        for pull in prs:
            lines.append(_pull_line(pull, cfg))
            lines += _ask_lines(pull, more)
            if args.full:
                lines += _pull_detail(pull)
```

Replace

```python
        try:                                    # the notes, as `factory prs` lists them
            noted = [p for p in factory._no_paths(factory_merge.pulls(core.load(path), cfg))
                     if p.get("id") == args.id]
        except (core.BacklogError, OSError) as e:   # the opening stands: one line, the same exit
            noted = []
            why = e.strerror or type(e).__name__ if isinstance(e, OSError) else str(e)
            print(_shown(f"{args.id}: its notes could not be listed ({why})"), file=sys.stderr)
        for pull in noted:
            for line in _pull_notes(pull):
                print(line)
```

with

```python
        try:                                    # the ask, as `factory prs` prints it
            opened = [p for p in factory._no_paths(factory_merge.pulls(core.load(path), cfg))
                      if p.get("id") == args.id]
        except (core.BacklogError, OSError) as e:   # the opening stands: one line, the same exit
            opened = []
            why = e.strerror or type(e).__name__ if isinstance(e, OSError) else str(e)
            print(_shown(f"{args.id}: its summary could not be shown ({why})"), file=sys.stderr)
        for pull in opened:
            for line in _ask_lines(pull, f"factory prs {shlex.quote(str(path))} --full"):
                print(line)
```

Replace

```python
        description="List the pull requests. Under each one: the instruction files the "
                    "build changed and the lines the review found not plain, the notes "
                    "for the project's instruction files, what the build left out and "
                    "what the review found unfinished.")
    fp.add_argument("path")
```

with

```python
        description="List the pull requests. Under each one: what changed, what to look at "
                    "before you merge, what is good to know, and what is left to do after "
                    "merging.")
    fp.add_argument("path")
    fp.add_argument("--full", action="store_true",
                    help="also print the results of the verification and the review, the "
                         "instruction files the build changed, the notes for you to add, what "
                         "was left out or unfinished, and why the factory does not merge it")
```

Replace

```python
                         "Then lists the build's notes for you to add.")
```

with

```python
                         "Then says what to look at before you merge it.")
```

The version is quoted in three documents.

In `README.md`:

Replace

```markdown
e.g. `new-product-backlog 1.5`.
```

with

```markdown
e.g. `new-product-backlog 1.6`.
```

Replace

```markdown
|clear-door|telegram|doctor|launchd`** (CLI 1.5) are the launcher
```

with

```markdown
|clear-door|telegram|doctor|launchd`** (CLI 1.6) are the launcher
```

In `skills/new-product-backlog/SKILL.md`:

Replace

```markdown
`backlog.py factory ...` (CLI 1.5) is an unattended factory
```

with

```markdown
`backlog.py factory ...` (CLI 1.6) is an unattended factory
```

Replace

```markdown
prints `new-product-backlog 1.5` 
```

with

```markdown
prints `new-product-backlog 1.6` 
```

In `CLAUDE.md`:

Replace

```markdown
`backlog.py`'s `__version__` is the CLI's own interface version (`1.5`), separate from the
```

with

```markdown
`backlog.py`'s `__version__` is the CLI's own interface version (`1.6`), separate from the
```

In `S/factory_merge.py`, the sentence a description cut on GitHub ends with. Without `--full` the command no longer prints the notes:

Replace

```python
BODY_CUT = ("- The rest of this description was cut. Run factory prs to see the notes "
            "for you to add.")
```

with

```python
BODY_CUT = ("- The rest of this description was cut. Run factory prs with --full to see "
            "the notes for you to add.")
```

Then look for a place that still quotes the old version as today's:

```bash
grep -n "CLI 1\.5\|new-product-backlog 1\.5\|version (\`1\.5\`)\|stays at 1\.5\|version is 1\.5" README.md CLAUDE.md skills/new-product-backlog/SKILL.md
```

Expected: only lines of release notes, which say what was true then and stay: in `README.md` two "the CLI stays at 1.5" and one "the CLI's interface version is 1.5", in `SKILL.md` lines that begin `**What is new in 0.1`.

- [ ] **Step 4: Run the tests.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_core_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_cli_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_merge_test.py"
```

Expected: `OK` three times.

- [ ] **Step 5: Commit the command line.**

```bash
git add -- skills/new-product-backlog/scripts/backlog.py skills/new-product-backlog/scripts/factory_merge.py tests/new_product_backlog_factory_cli_test.py tests/new_product_backlog_core_test.py README.md CLAUDE.md skills/new-product-backlog/SKILL.md
git commit -m "feat(factory): factory prs prints what to look at, and --full the rest" -m "- under each pull request: what changed, what to look at before you merge, what is good
  to know, what is left to do, from factory_asks.lines
- the first line keeps the id, the name, the number and who merges
- --full adds the results, the notes and why the factory does not merge it
- factory pr --open prints the same ask
- a description cut on GitHub names the flag that lists the notes
- the CLI is 1.6 (a new flag)" -m "Co-Authored-By: YOUR MODEL NAME <noreply@anthropic.com>" -- skills/new-product-backlog/scripts/backlog.py skills/new-product-backlog/scripts/factory_merge.py tests/new_product_backlog_factory_cli_test.py tests/new_product_backlog_core_test.py README.md CLAUDE.md skills/new-product-backlog/SKILL.md
```

- [ ] **Step 6: Write the failing tests for Telegram.**

In `T/new_product_backlog_factory_notify_test.py`:

Replace

```python
import core  # noqa: E402
import factory  # noqa: E402
import factory_decisions as decisions  # noqa: E402
```

with

```python
import core  # noqa: E402
import factory  # noqa: E402
import factory_asks as asks  # noqa: E402
import factory_decisions as decisions  # noqa: E402
```

The words every changed test uses, beside the fixture of a failed check:

Replace

```python
CHECK_WORDS = "a check failed on GitHub: deploy / preview"
```

with

```python
CHECK_WORDS = 'GitHub\'s "deploy / preview" check failed on this change.'
READY = "is ready for you to merge. Nothing needs checking."
WAITING = "is waiting for you. {} to look at before you merge."
ESCALATED = {"at": RAISED, "run": "r-review", "head": C2, "model": "opus",
             "verdict": "escalate", "reason": "The menu changed too."}
```

In the class `PullRequestAlertTest`:

Replace

```python
            self.KEY: "proj: BL-001 Add the guide is ready to merge\n" + PR_URL})
```

with

```python
            self.KEY: f"proj: BL-001 Add the guide {READY}\n{PR_URL}"})
```

Replace

```python
                         ["proj: BL-001 Add the guide is ready to merge", PR_URL])

```

with

```python
                         [f"proj: BL-001 Add the guide {READY}", PR_URL])

```

Replace the text from the line

```python
    def test_any_other_reason_says_it_needs_a_look(self):
```

up to, not including, the line

```python
    FAILED_KEY = KEY + ":checks-failed"
```

with

```python
    def test_with_something_to_look_at_it_says_how_many_things(self):
        # Review D M3: "is ready to merge" was said for a refused merge too.
        one, two = WAITING.format("1 thing"), WAITING.format("2 things")
        cases = ((opened_pr(why=["mode", "refused"]), {}, one),
                 (opened_pr(why=["checks-timeout"]), {}, one),
                 (opened_pr(why=["mode", "base-moved", "refused"]), {}, two),
                 (opened_pr(why=["escalated"]), {"reviewed": ESCALATED}, one),
                 (opened_pr(why=["base-moved", "escalated"]), {"reviewed": ESCALATED}, two),
                 (opened_pr(takenOver=True, why=["taken-over"]), {}, one),
                 # Taken over with no such reason (a row from a pull): never "ready".
                 (opened_pr(takenOver=True, why=["mode"]), {}, one))
        for pr, records, said in cases:
            with self.subTest(why=pr["why"], taken=pr.get("takenOver")):
                row = at_merge(pr=pr, **records)
                self.assertEqual(pr_alerts([row]), {
                    self.KEY: f"proj: BL-001 Add the guide {said}\n{PR_URL}"})
                self.assertEqual(pr_alerts([row], exec_config(detail="minimal")),
                                 {self.KEY: "A pull request is waiting on BL-001."})

    def test_the_number_is_the_asks_own(self):
        # What the tab, factory prs and GitHub number is what is counted here.
        row = at_merge(pr=opened_pr(why=["mode", "base-moved", "refused"]), reviewed=ESCALATED)
        [pull] = notify.status_like({"items": [row]}, exec_config(), a_state(), "proj")["prs"]
        self.assertEqual(asks.look_count(pull["ask"]), 3)
        self.assertIn(WAITING.format("3 things"), pr_alerts([row])[self.KEY])

    def test_a_reason_that_is_only_good_to_know_needs_no_look(self):
        # The size makes it the operator's to merge, and there is nothing to check.
        build = dict(at_merge()["factory"]["build"], lines=5000)
        row = at_merge(pr=opened_pr(why=["mode", "size"]), build=build)
        self.assertEqual(pr_alerts([row])[self.KEY].split("\n")[0],
                         f"proj: BL-001 Add the guide {READY}")

```

Replace

```python
                    self.FAILED_KEY: "proj: BL-001 Add the guide is open and needs a look: "
                                     f"{CHECK_WORDS}.\n{PR_URL}"})
```

with

```python
                    self.FAILED_KEY: f"proj: BL-001 Add the guide: {CHECK_WORDS}\n{PR_URL}"})
```

Replace

```python
        self.assertEqual(pr_alerts([row])[self.FAILED_KEY].split("\n")[0],
                         f"proj: BL-001 Add the guide is open and needs a look: {CHECK_WORDS}.")
```

with

```python
        self.assertEqual(pr_alerts([row])[self.FAILED_KEY].split("\n")[0],
                         f"proj: BL-001 Add the guide: {CHECK_WORDS}")
```

Replace

```python
        self.assertTrue(lines[0].startswith(
            "proj: BL-001 Add the guide is open and needs a look: a check failed on GitHub: "))
```

with

```python
        self.assertTrue(lines[0].startswith(
            "proj: BL-001 Add the guide: These checks failed on GitHub: "), lines[0])
```

Replace

```python
        self.assertEqual(pr_alerts([bare])[self.FAILED_KEY].split("\n")[0],
                         "proj: BL-001 Add the guide is open and needs a look: a check failed "
                         "on GitHub.")
```

with

```python
        title = asks.ready("checks-failed", {"names": [], "more": 0, "verified": False},
                           "merge")["title"]
        self.assertEqual(pr_alerts([bare])[self.FAILED_KEY].split("\n")[0],
                         f"proj: BL-001 Add the guide: {title}")
        # An entry with no ask at all: the same title.
        for ask in (None, "x", {}, {"look": "x"}, {"look": [None, {"about": "checks-failed"}]}):
            with self.subTest(ask=ask):
                self.assertEqual(notify._failed_title({"ask": ask}), title)
```

Replace

```python
                self.assertEqual(pr_alerts([row], exec_config(build=build)), {
                    self.KEY: "proj: BL-001 Add the guide is built and waits for you to "
                              "push it"})
```

with

```python
                self.assertEqual(pr_alerts([row], exec_config(build=build)), {
                    self.KEY: "proj: BL-001 Add the guide is built and ready for you to push."})
```

Replace

```python
        self.assertIn("waits for you to push it",
                      pr_alerts([mine], exec_config(build="report"))[self.KEY])
```

with

```python
        self.assertIn("is built and ready for you to push.",
                      pr_alerts([mine], exec_config(build="report"))[self.KEY])
        # With something to look at first: the number, and "push", not "merge".
        odd = at_merge(pr=local_pr(why=["mode", "escalated"]), reviewed=ESCALATED)
        self.assertEqual(pr_alerts([odd], exec_config(build="report"))[self.KEY],
                         "proj: BL-001 Add the guide is built. 1 thing to look at before you "
                         "push it.")
```

Replace the text from the line

```python
    def test_a_local_record_that_cannot_be_pushed_needs_a_look(self):
```

up to, not including, the line

```python
    def test_none_away_from_merge_or_once_shipped(self):
```

with

```python
    def test_a_local_record_that_cannot_be_pushed_is_never_called_ready(self):
        said = "proj: BL-001 Add the guide is built. 1 thing to look at before you push it."
        for reason in ("tip-moved", "branch-exists", "taken-over"):
            for build in ("on", "report"):
                with self.subTest(reason=reason, build=build):
                    row = at_merge(pr=local_pr(why=["mode", reason]))
                    self.assertEqual(pr_alerts([row], exec_config(build=build)), {self.KEY: said})
                    minimal = pr_alerts([row], exec_config(build=build, detail="minimal"))
                    self.assertEqual(minimal, {self.KEY: "A pull request is waiting on BL-001."})
        # Taken over with no such reason: the push is refused all the same.
        taken = at_merge(pr=local_pr(takenOver=True, why=["mode"]))
        self.assertEqual(pr_alerts([taken], exec_config(build="report")), {self.KEY: said})

```

Replace

```python
                self.assertEqual(text, "proj: BL-001 Add the guide is ready to merge")
```

with

```python
                self.assertEqual(text, f"proj: BL-001 Add the guide {READY}")
```

Replace

```python
                self.assertTrue(lines[0].endswith(" is ready to merge"))
```

with

```python
                self.assertTrue(lines[0].endswith(" " + READY))
```

In the class `PullRequestPlanTest`:

Replace

```python
        self.assertEqual(action["text"].split("\n")[0],
                         f"proj: BL-001 Add the guide is open and needs a look: {CHECK_WORDS}.")
```

with

```python
        self.assertEqual(action["text"].split("\n")[0],
                         f"proj: BL-001 Add the guide: {CHECK_WORDS}")
```

Replace

```python
        self.assertEqual(actions[1]["text"].split("\n")[0],
                         "proj: BL-001 Add the guide is ready to merge")
```

with

```python
        self.assertEqual(actions[1]["text"].split("\n")[0],
                         f"proj: BL-001 Add the guide {READY}")
```

Replace

```python
        self.assertIn("waits for you to push it", first["text"])
```

with

```python
        self.assertIn("is built and ready for you to push.", first["text"])
```

In the class `PullRequestQuietTest`, a check that failed at night is counted in the digest, like anything else there is to look at:

Replace

```python
    def test_a_check_that_failed_in_quiet_hours_is_named_in_the_digest(self):
```

with

```python
    def test_a_check_that_failed_in_quiet_hours_is_counted_in_the_digest(self):
```

Replace

```python
        self.assertIn(f"- BL-001 Add the guide: pull request #5 needs a look: {CHECK_WORDS}.",
                      digest["text"])
```

with

```python
        self.assertIn("- BL-001 Add the guide: pull request #5, 1 thing to look at.",
                      digest["text"].split("\n"))
```

In the class `PullRequestDigestTest`:

Replace

```python
            "- BL-003 Look at me: built, needs a look: its branch is not at the reviewed "
            "commit.",
```

with

```python
            "- BL-003 Look at me: built, 1 thing to look at before you push it.",
```

Replace the text from the line

```python
    def test_an_open_one_with_a_reason_outside_its_policy_needs_a_look(self):
```

up to, not including, the line

```python
    def test_minimal_counts_a_failed_check_by_the_alerts_own_test(self):
```

with

```python
    def test_an_open_one_with_something_to_look_at_says_how_many_things(self):
        # What the alert counts: a failed check, a refused merge, a review
        # that asked for a person, a pull request changed by someone else.
        cases = ((failed_pr("mode"), {}, "1 thing", True),
                 (failed_pr("mode", "base-moved"), {}, "2 things", True),
                 (opened_pr(why=["mode", "refused"]), {}, "1 thing", False),
                 (opened_pr(why=["mode", "escalated"]), {"reviewed": ESCALATED}, "1 thing",
                  False),
                 (opened_pr(takenOver=True, why=["taken-over"]), {}, "1 thing", False))
        for pr, records, things, failed in cases:
            with self.subTest(why=pr["why"]):
                like = board_like([at_merge(pr=pr, **records)], cfg=exec_config())
                lines = notify.digest_text("proj", like, [], "full").split("\n")
                self.assertIn(f"- BL-001 Add the guide: pull request #5, {things} to look at.",
                              lines)
                self.assertFalse([line for line in lines if "to merge." in line])
                # Minimal: counts and fixed words only. A failed check is
                # counted apart, and not under "to merge".
                minimal = notify.digest_text("proj", like, [], "minimal")
                counts = ("0 pull requests to merge, 1 with a failed check, 0 to push, "
                          "0 to look at." if failed else
                          "1 pull request to merge, 0 with a failed check, 0 to push, "
                          "0 to look at.")
                self.assertIn(counts, minimal)
                for word in ("deploy", "BL-0", "GitHub"):
                    self.assertNotIn(word, minimal)

    def test_one_to_push_with_something_to_look_at_first(self):
        row = at_merge(pr=local_pr(why=["mode", "escalated"]), reviewed=ESCALATED)
        like = board_like([row], cfg=exec_config(build="report"))
        self.assertIn("- BL-001 Add the guide: built, 1 thing to look at before you push it.",
                      notify.digest_text("proj", like, [], "full").split("\n"))
        self.assertIn("1 to push, 0 to look at.",
                      notify.digest_text("proj", like, [], "minimal"))

```

In the class `PullRequestSendTest`:

Replace

```python
        self.assertEqual(sent["text"], f"proj: {a} Add the guide is ready to merge\n{PR_URL}")
```

with

```python
        self.assertEqual(sent["text"], f"proj: {a} Add the guide {READY}\n{PR_URL}")
```

In the class `LinkTest`:

Replace

```python
            "proj: BL-001 https[:]//github[.]com/o/r/pull/9 [@]team is ready to merge",
```

with

```python
            f"proj: BL-001 https[:]//github[.]com/o/r/pull/9 [@]team {READY}",
```

- [ ] **Step 7: Run them and see them fail.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_notify_test.py"
```

Expected: `FAILED`. The old sentences: `... is ready to merge` where `... is ready for you to merge. Nothing needs checking.` is expected, and `is open and needs a look: ...` where a number of things or the failed check's own sentence is. No other test fails.

- [ ] **Step 8: Telegram's sentences.**

In `S/factory_notify.py`:

Replace

```python
import core
import factory_decisions as decisions
```

with

```python
import core
import factory_asks as asks
import factory_decisions as decisions
```

Replace the text from the line

```python
def yours(like: dict) -> list:
```

up to, not including, the line

```python
def _pr_since(like: dict, pull: dict):
```

with

```python
def yours(like: dict) -> list:
    """The pull requests at merge that are the operator's now, as
    [(pulls entry, kind)], in the order of like["prs"]. None is one the
    factory takes the rest of the way by itself
    (factory_intake.factory_moves). kind is "merge" for an open one; for a
    local record (not pushed) "look" when the push would be refused (a
    reason of factory_merge.HELD_LOCAL, or taken over), else "push" when
    the operator may push it (canPush) and the tick will not
    (factory_merge.tick_pushes). Any other record is left out: nothing is
    said that would be wrong."""
    import factory_intake as intake         # here, with factory_merge
    import factory_merge as merge           # here: factory_merge imports this module
    cfg = like.get("config") or {}
    build_mode = store.stage_mode(cfg, "build")
    found = []
    for pull in like.get("prs") or []:
        if not isinstance(pull, dict) or intake.factory_moves(pull, build_mode):
            continue
        if pull.get("state") == "open":
            found.append((pull, "merge"))
        elif pull.get("state") != "local":
            continue
        elif pull.get("takenOver") is True \
                or any(r in merge.HELD_LOCAL for r in pull.get("why") or []):
            found.append((pull, "look"))
        elif pull.get("canPush") is True and not merge.tick_pushes(pull, cfg):
            found.append((pull, "push"))
    return found


def _to_look_at(pull: dict, kind: str) -> int:
    """How many things the pull request's ask names under "Before you merge"
    or "Before you push" (factory_asks.look_count). At least 1 for one whose
    push would be refused and for one taken over: a row that arrived with a
    pull can say either without the reason the ask is built from, and such a
    one is never said to be ready."""
    count = asks.look_count(pull.get("ask"))
    return max(count, 1) if kind == "look" or pull.get("takenOver") is True else count


def _things(count: int) -> str:
    return _plural(count, "thing") + " to look at"


# A check that failed comes, and can go again, on an open record that keeps
# its `since`. So it gets an alert key of its own (_pr_key).
CHECK_FAILED = "checks-failed"


```

Replace

```python
    reads failed (a run started again and still pending counts) the first
    key is back, so the record's ordinary message is said once more: "is
    ready to merge", or "needs a look" with a reason that still stands.
    Another check's name on the same record is the same key: said once."""
```

with

```python
    reads failed (a run started again and still pending counts) the first
    key is back, so the record's ordinary message is said once more: that
    it is ready to merge, or how many things there still are to look at.
    Another check's name on the same record is the same key: said once."""
```

Replace the text from the line

```python
def _pr_alert(project, pull: dict, kind: str, words) -> str:
```

up to, not including, the line

```python
def alerts(like: dict) -> dict:
```

with

```python
def _failed_title(pull: dict) -> str:
    """What the ask says of a failed check: the title of its first point
    about it, which names the checks. The ready-made title without names
    when the entry has no such point."""
    ask = pull.get("ask")
    points = ask.get("look") if isinstance(ask, dict) else None
    for point in points if isinstance(points, list) else []:
        if isinstance(point, dict) and point.get("about") == CHECK_FAILED \
                and isinstance(point.get("title"), str):
            return point["title"]
    return asks.ready(CHECK_FAILED, {"names": [], "more": 0, "verified": False},
                      "merge")["title"]


def _pr_alert(project, pull: dict, kind: str) -> str:
    """What is said once when a pull request becomes the operator's: that it
    waits, and how many things there are to look at. What they are is in the
    tab, in `factory prs` and on GitHub. A failed check is the one thing
    said here in words, because it has an alert of its own (_pr_key)."""
    heading = _heading(project, pull)
    count = _to_look_at(pull, kind)
    if kind != "merge":
        return (f"{heading} is built. {_things(count)} before you push it." if count
                else f"{heading} is built and ready for you to push.")
    if _check_failed(pull, kind):
        said = f"{heading}: {_sentence(_reason(_failed_title(pull)))}"
    elif count:
        said = f"{heading} is waiting for you. {_things(count)} before you merge."
    else:
        said = f"{heading} is ready for you to merge. Nothing needs checking."
    address = _address(pull)
    return said + (f"\n{address}" if address else "")


```

Replace

```python
    for pull, kind, words in yours(like):
        key = _pr_key(like, pull, kind)
        if not minimal:
            found[key] = _pr_alert(project, pull, kind, words)
```

with

```python
    for pull, kind in yours(like):
        key = _pr_key(like, pull, kind)
        if not minimal:
            found[key] = _pr_alert(project, pull, kind)
```

Replace

```python
    Continue, review cards, pull requests to merge (or, with a reason
    outside READY_REASONS, open and needing a look), to push
    or to look at
    (yours; PR_LINES_MAX of them, the rest a count), parked items. The hold
```

with

```python
    Continue, review cards, pull requests to merge or to push, each with how
    many things there are to look at first when there are any (yours,
    _to_look_at; PR_LINES_MAX of them, the rest a count), parked items. The hold
```

Replace

```python
    to = {kind: [p for p, k, _ in pulls if k == kind] for kind in ("merge", "push", "look")}
```

with

```python
    to = {kind: [p for p, k in pulls if k == kind] for kind in ("merge", "push", "look")}
```

Replace the text from the line

```python
    for pull, kind, words in pulls[:PR_LINES_MAX]:
```

up to, not including, the line

```python
    if len(pulls) > PR_LINES_MAX:
```

with

```python
    for pull, kind in pulls[:PR_LINES_MAX]:
        count = _to_look_at(pull, kind)         # the number the alert says
        if kind == "merge":
            number = _number(pull.get("number"))
            what = f"pull request #{number}" if number is not None else "a pull request"
            needs.append(f"- {named(pull)}: {what}, {_things(count)}." if count
                         else f"- {named(pull)}: {what} to merge.")
        else:
            needs.append(f"- {named(pull)}: built, {_things(count)} before you push it." if count
                         else f"- {named(pull)}: built, waits for you to push it.")
```

In `S/factory_merge.py`, two comments name Telegram as a reader of the reasons' words. It reads the ask now.

Replace

```python
# operator reads: `factory prs` says these, and the tab and Telegram are to
# say the same. A test keeps one entry per reason, and none for a reason
```

with

```python
# operator reads in a pull request's detail: `factory prs --full` and the tab
# say these. A test keeps one entry per reason, and none for a reason
```

Replace

```python
    each reason's own words. The command line and Telegram read this, so
    they say what the tab says."""
```

with

```python
    each reason's own words. `factory prs --full` reads this, so it says
    what the tab's detail says."""
```

Check that nothing reads what went:

```bash
grep -rn "READY_REASONS\|is open and needs a look" skills/new-product-backlog/scripts/ tests/
```

Expected: nothing.

- [ ] **Step 9: Run the tests.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_notify_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_telegram_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_merge_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_modules_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_cli_test.py"
```

Expected: `OK` five times.

- [ ] **Step 10: Commit Telegram's sentences.**

```bash
git add -- skills/new-product-backlog/scripts/factory_notify.py skills/new-product-backlog/scripts/factory_merge.py tests/new_product_backlog_factory_notify_test.py
git commit -m "feat(factory): Telegram says how many things a pull request asks you to look at" -m "- a pull request that becomes yours: ready for you to merge or to push, or waiting with
  N things to look at, counted from its ask
- a failed check's own alert says which check, in the ask's words
- the digest counts the same things; the keys, the minimal texts and every count stay
- READY_REASONS goes: it chose the old words and nothing else" -m "Co-Authored-By: YOUR MODEL NAME <noreply@anthropic.com>" -- skills/new-product-backlog/scripts/factory_notify.py skills/new-product-backlog/scripts/factory_merge.py tests/new_product_backlog_factory_notify_test.py
```

### Task 7: The tab

**Files:**

- Modify: `skills/new-product-backlog/templates/editor.html` (called `E` below): the CSS after `.fx-summary`; a new block `// <fxAskLines>` before `// <fxPullRows>`; the comment and three places of `fxPullRows`; `fxUI` and the clean-up in `renderFactory`; a new `fxAskEl` and `fxPullRowEl`; the one call of `fxPullRows` in `fxNeedsYouPanel`
- Test: `T/editor_prompts.test.mjs`
- Test: `T/new_product_backlog_factory_cli_test.py` (a new class `AskLinesTabTest`, after `PullRequestWordingTest`)

`S/server.py` does not change: the status it sends holds the entries of `factory_merge.pulls`, and Task 5 put `ask` on each.

**Interfaces:**

- Consumes, from Task 3: `asks.lines(ask) -> list` of `[kind, text]` pairs in display order. The kinds: `changed`, `head`, `point` (its text begins with its number, `1. `), `more`, `know`, `after`, `standing`, `detail`. `asks.pull_ask(item, cfg) -> dict`.
- Consumes, from Task 5: every entry of `status.prs` holds `ask` with the keys `verb`, `changed`, `changedBy`, `look`, `know`, `after`, `standing`, `detail`.
- Consumes, from Task 6: `backlog.ASK_INDENT` (its keys are the eight kinds), and `PullRequestWordingTest`, which finds the results' words, `whyText: words.join("; ")`, `p.whyWords.filter(isText)`, `p.instructionWords`, `"to add to "`, `"left out ("`, `"unfinished: "` and `"not plain ("` inside the block of `fxPullRows`, and neither `added` nor any other use of `p.instructions` there.
- Produces: `fxAskLines(ask)`, between `// <fxAskLines>` and `// </fxAskLines>`: the pairs `asks.lines` gives for the same ask. `fxPullRows(prs, buildMode, askLines)`: every row also carries `ask` (the pairs `askLines` gives for the entry's ask, `[]` without `askLines`) and `detail` (a list of lines: the results, the reasons, what the review could not see, the notes).

**What this does and why.** The spec's "Where it is shown: the tab" and "Settled while planning" item 15. The tab is where an ask is read and decided, so the row opens with it, and what the row showed before goes into one closed `details` element whose summary counts what is there. The link, the push button and "Send back with a note" stay where they are, outside the fold.

`fxPullRows` is a pure helper: it is taken out of the page by its sentinels and run alone, so it may call nothing outside them. That is why `fxAskLines` is handed to it as its third argument. Only "Needs you" shows an ask, so only that call passes it.

The tab polls the status every 30 seconds and draws itself again. So which details are open is kept in `fxUI.details`, as `fxUI.open` keeps an open note field. Without it the text a person is reading would close under them.

**What must not change.** Which rows are under "Needs you", the actions and what they send, `whoText`, `pushText`, and the values of `resultText`, `whyText`, `withheldWhat` and `noteLines`. Text reaches the page only through `h()`, which makes text nodes. No `innerHTML`.

- [ ] **Step 1: Write the failing tests.**

In `T/editor_prompts.test.mjs`:

Replace

```js
const fxPullRows = extract("fxPullRows");
```

with

```js
const fxPullRows = extract("fxPullRows");
const fxAskLines = extract("fxAskLines");
```

Replace

```js
                    "dxDecideBody", "fxResumeNotice", "fxTelegramLines", "fxPullRows", "fxMainText",
```

with

```js
                    "dxDecideBody", "fxResumeNotice", "fxTelegramLines", "fxPullRows", "fxAskLines", "fxMainText",
```

`fxAskLines` is passed by name, not called by name, so the check that counts `name + "("` needs its call written as one. Step 3 calls it as `fxAskLines(ask)` inside a small function for that reason.

Replace

```js
  pushText: null, resultText: "verification passed, review passed", withheldWhat: [], noteLines: [],
  canSendBack: true });
```

with

```js
  pushText: null, resultText: "verification passed, review passed", withheldWhat: [], noteLines: [],
  ask: [], detail: ["Verification passed, review passed.",
    "Why the factory does not merge this itself: merge mode is not on; it has a one-way door; " +
      "it changes or removes existing tests."],
  canSendBack: true });
```

Directly before

```js
/* ---------- fxInstructionsText: builds may edit the instruction files ---------- */
```

add

```js
/* ---------- fxAskLines: the ask of a pull request, as factory_asks.lines says it ---------- */
const askPoint = (title, text, about) => ({ about: about || "own", title: title, text: text || "", by: "review" });
const anAsk = (over) => Object.assign({ verb: "merge",
  changed: "The history page has a new Export button.", changedBy: "review",
  look: [askPoint("GitHub's \"Build\" check failed on this change.", "Open the failed check.", "checks-failed"),
         askPoint("Main has moved on since this was built.", "", "base-moved")],
  know: [askPoint("It is a large change: 12 files, 785 lines.", "", "size"),
         askPoint("The button has a new picture.", "It is small.")],
  after: ["Add one line to CLAUDE.md."], standing: null,
  detail: { choices: 4, decisions: 1, assumptions: 3, leftOut: 2 } }, over || {});
assert.deepEqual(fxAskLines(anAsk()), [
  ["changed", "The history page has a new Export button."],
  ["head", "Before you merge, look at 2 things"],
  ["point", "1. GitHub's \"Build\" check failed on this change."],
  ["more", "Open the failed check."],
  ["point", "2. Main has moved on since this was built."],
  ["head", "Good to know, no action needed"],
  ["know", "It is a large change: 12 files, 785 lines."],
  ["know", "The button has a new picture. It is small."],
  ["head", "After merging"],
  ["after", "Add one line to CLAUDE.md."],
  ["detail", "Full detail: 4 choices, 1 decision, 3 assumptions, 2 left out"]]);
// Not pushed yet: "push". One thing: "1 thing".
assert.deepEqual(fxAskLines(anAsk({ verb: "push", look: [askPoint("One.", "Look.")], know: [], after: [],
  detail: { choices: 1, decisions: 0, assumptions: 1, leftOut: 1 } })), [
  ["changed", "The history page has a new Export button."],
  ["head", "Before you push, look at 1 thing"], ["point", "1. One."], ["more", "Look."],
  ["detail", "Full detail: 1 choice, 1 assumption, 1 left out"]]);
// Nothing to look at: the sentence that says why it is the operator's. No
// count above 0: no detail line. A section with nothing in it has no head.
assert.deepEqual(fxAskLines(anAsk({ look: [], know: [], after: [], standing: "Nothing here needs checking.",
  detail: { choices: 0, decisions: 0, assumptions: 0, leftOut: 0 } })), [
  ["changed", "The history page has a new Export button."],
  ["standing", "Nothing here needs checking."]]);
// Text is as it came: the DOM code puts it in textContent only.
assert.deepEqual(fxAskLines(anAsk({ changed: IMG, look: [], know: [], after: [], detail: {} })), [["changed", IMG]]);
// Missing or damaged input: what can be shown, never an exception.
for (const none of [undefined, null, "x", 7, [], true]) assert.deepEqual(fxAskLines(none), [], String(none));
assert.deepEqual(fxAskLines({}), []);
assert.deepEqual(fxAskLines({ look: "x", know: 7, after: {}, standing: 3, detail: "x" }), []);
// A part of a wrong shape is left out by itself, and the heading counts what is shown.
assert.deepEqual(fxAskLines(anAsk({ changed: 7, standing: "",
  look: [null, "x", 7, [], {}, askPoint(""), askPoint(7), askPoint("One.", 7)],
  know: [null, askPoint(""), askPoint("Two.", 7)], after: ["", 7, null, "Three."],
  detail: { choices: true, decisions: -1, assumptions: 1.5, leftOut: "2" } })), [
  ["head", "Before you merge, look at 1 thing"], ["point", "1. One."],
  ["head", "Good to know, no action needed"], ["know", "Two."],
  ["head", "After merging"], ["after", "Three."]]);

// The rows carry the pairs the third argument gives for the entry's ask.
const withAsk = fxPullRows([pull({ ask: anAsk() })], "report", fxAskLines)[0];
assert.deepEqual(withAsk.ask, fxAskLines(anAsk()));
assert.deepEqual(fxPullRows([pull({ ask: anAsk() })], "report")[0].ask, []);     // no third argument
assert.deepEqual(fxPullRows([pull()], "report", fxAskLines)[0].ask, []);          // an older server
// The detail: what the row showed before it had an ask, in that order.
assert.deepEqual(prRow({ whyWords: ["merge mode is not on"], why: ["mode"], withheld: true,
  withheldWhat: ["binary files: 2", IMG], instructionWords: ["changes CLAUDE.md (+3, -1)"],
  docNotes: [{ file: "CLAUDE.md", text: "The timeout has one owner." }] }).detail, [
  "Verification passed, the review could not see everything (a person merges it).",
  "Why the factory does not merge this itself: merge mode is not on.",
  "The review could not see: binary files: 2",
  "The review could not see: " + IMG,
  "Changes CLAUDE.md (+3, -1)",
  "To add to CLAUDE.md: The timeout has one owner."]);
// No reason: no such line.
assert.deepEqual(prRow({ why: [], whyWords: [] }).detail, ["Verification passed, review passed."]);

```

In `T/new_product_backlog_factory_cli_test.py`:

Replace

```python
import shlex
import signal
```

with

```python
import shlex
import shutil
import signal
```

Directly before

```python
HOSTILE_HOME = "/Users/somebody/secret/plans"
```

add

```python
@unittest.skipUnless(shutil.which("node"), "node is not installed")
class AskLinesTabTest(unittest.TestCase):
    """The tab's fxAskLines and factory_asks.lines are two copies of one
    rule, in two languages. Both run here on the same asks, so the tab, the
    command line and GitHub cannot come to say different things."""

    def tab(self, cases):
        html = EDITOR.read_text(encoding="utf-8")
        block = html.split("// <fxAskLines>")[1].split("// </fxAskLines>")[0]
        script = block + (
            "\nconst cases = JSON.parse(require('fs').readFileSync(0, 'utf8'));\n"
            "process.stdout.write(JSON.stringify(cases.map(function (ask) {\n"
            "  return fxAskLines(ask);\n"
            "})));\n")
        done = subprocess.run(["node", "-e", script], input=json.dumps(cases),
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def rows(self):
        """Rows as the merge stage holds them: with and without a review's
        ask, open and not pushed, with something to look at and without."""
        asked = FactoryPrsCliTest.ASK
        review = {"at": "2026-12-22T09:30:00Z", "run": "r-review", "head": C2, "model": "opus",
                  "verdict": "pass", "reason": "It does what it asks."}
        seen = {"mergeable": "MERGEABLE", "checks": "failed", "failed": ["a", "b", "c", "d"]}
        objects = [
            merge_object(pr=open_record(who="operator", why=["mode"])),
            merge_object(pr=open_record(who="operator", why=["base-moved", "checks-failed"],
                                        seen=seen), reviewed=dict(review, ask=asked)),
            merge_object(pr={"state": "local", "since": AT_MERGE, "branch": PR_BRANCH,
                             "who": "operator", "why": ["route"]},
                         reviewed=dict(review, ask=asked)),
            merge_object(pr=open_record(),
                         build=dict(build_record(C1, C2, lines=5000, summary=""),
                                    **FactoryPrsCliTest.CHOSEN, **{
                                        k: v for k, v in FactoryPrsCliTest.NOTED.items()})),
            # The operator's for no setting: with a concern to name, and with none.
            merge_object(pr=open_record(who="operator", why=["size"]),
                         build=build_record(C1, C2, lines=5000)),
            merge_object(pr=open_record(who="operator", why=["size"])),
        ]
        return [{"id": "BL-001", "name": "Add the guide", "factory": obj} for obj in objects]

    def test_the_tab_and_the_command_line_give_the_same_lines(self):
        cfg = json.loads(json.dumps(factory_store.DEFAULT_CONFIG))
        cases = [factory_asks.pull_ask(row, cfg) for row in self.rows()]
        full = {"verb": "merge", "changed": "c", "changedBy": "review", "look": [], "know": [],
                "after": [], "standing": None,
                "detail": {"choices": 0, "decisions": 0, "assumptions": 0, "leftOut": 0}}
        point = {"about": "own", "title": "A title.", "text": "", "by": "review"}
        cases += [
            full,
            dict(full, verb="push", look=[point]),
            dict(full, look=[point, dict(point, text="More.")] * 6),
            dict(full, know=[point, dict(point, text="<b>More</b> \u201cwords\u201d \U0001F680")]),
            dict(full, after=["One.", "Two."], standing="A sentence."),
            dict(full, detail={"choices": 1, "decisions": 1, "assumptions": 1, "leftOut": 1}),
            dict(full, detail={"choices": 2, "decisions": 2, "assumptions": 2, "leftOut": 2}),
            {}, None, [], "x", 7, True]
        # Parts of a wrong shape: both leave out the same ones.
        broken = [None, "x", 7, [], {}, dict(point, title=""), dict(point, title=7),
                  dict(point, text=7), point]
        cases += [
            dict(full, look=broken, know=broken),
            dict(full, look=broken[:-2], know=broken[:-2]),
            dict(full, after=["", 7, None, [], "One."]),
            dict(full, look="x", know=7, after="One.", detail=[1]),
            dict(full, look={}, know=None, after={}, detail="x"),
            dict(full, changed=7, standing=7), dict(full, changed="", standing=""),
            dict(full, verb=7, look=[point]),
            dict(full, detail={"choices": True, "decisions": -1, "assumptions": 1.5, "leftOut": "2"}),
            dict(full, detail={"choices": None, "decisions": [2], "assumptions": 3})]
        said = [factory_asks.lines(ask) for ask in cases]
        self.assertEqual(self.tab(cases), said)
        # The cases show every kind of line, and no other kind exists.
        self.assertEqual({kind for lines in said for kind, _ in lines}, set(backlog.ASK_INDENT))


```

Replace

```python
import factory  # noqa: E402
import factory_stages  # noqa: E402
```

with

```python
import factory  # noqa: E402
import factory_asks  # noqa: E402
import factory_stages  # noqa: E402
```

- [ ] **Step 2: Run them and see them fail.**

```bash
node tests/editor_prompts.test.mjs
python3 -m unittest discover -s tests -p "new_product_backlog_factory_cli_test.py" -k AskLinesTabTest
```

Expected: `AssertionError ... fxAskLines sentinel block not found in editor.html`, and `IndexError: list index out of range` (the split on `// <fxAskLines>`).

- [ ] **Step 3: The helper and the rows.**

In `E`:

Directly before

```js
// <fxPullRows>
```

add

```js
// <fxAskLines>
/* The ask of one pull request (status.prs[].ask, factory_asks.pull_ask) as
   [kind, text] pairs in the order they are shown: "changed", "head",
   "point" (with its number) and its "more", "know", "after", "standing",
   "detail". The same pairs as factory_asks.lines gives, which the command
   line and the pull request on GitHub use: AskLinesTabTest runs both on the
   same asks, so change both. A section with nothing in it has no head.
   Every string is returned as it is: the DOM code puts it in textContent
   only. [] for anything but an object. */
function fxAskLines(ask) {
  if (!ask || typeof ask !== "object" || Array.isArray(ask)) return [];
  const isText = function (v) { return typeof v === "string" && v !== ""; };
  const points = function (v) {
    return (Array.isArray(v) ? v : []).filter(function (p) {
      return p && typeof p === "object" && isText(p.title);
    });
  };
  const lines = [];
  if (isText(ask.changed)) lines.push(["changed", ask.changed]);
  const look = points(ask.look);
  if (look.length) {
    lines.push(["head", "Before you " + (ask.verb === "push" ? "push" : "merge") + ", look at " +
      look.length + (look.length === 1 ? " thing" : " things")]);
    look.forEach(function (p, i) {
      lines.push(["point", (i + 1) + ". " + p.title]);
      if (isText(p.text)) lines.push(["more", p.text]);
    });
  }
  const know = points(ask.know);
  if (know.length) {
    lines.push(["head", "Good to know, no action needed"]);
    know.forEach(function (p) {
      lines.push(["know", p.title + (isText(p.text) ? " " + p.text : "")]);
    });
  }
  const after = (Array.isArray(ask.after) ? ask.after : []).filter(isText);
  if (after.length) {
    lines.push(["head", "After merging"]);
    after.forEach(function (text) { lines.push(["after", text]); });
  }
  if (isText(ask.standing)) lines.push(["standing", ask.standing]);
  const counts = ask.detail && typeof ask.detail === "object" ? ask.detail : {};
  const said = [];
  [["choices", "choice", "choices"], ["decisions", "decision", "decisions"],
   ["assumptions", "assumption", "assumptions"], ["leftOut", "left out", "left out"]].forEach(function (c) {
    const n = counts[c[0]];
    if (typeof n === "number" && Math.floor(n) === n && n > 0) said.push(n + " " + (n === 1 ? c[1] : c[2]));
  });
  if (said.length) lines.push(["detail", "Full detail: " + said.join(", ")]);
  return lines;
}
// </fxAskLines>

```

Replace

```js
   surface the build left out, each thing the review found unfinished. Every string is
   returned as it is: the DOM code puts it in textContent only. The results'
   words are the command line's (PullRequestWordingTest). [] for anything
   but a list. */
function fxPullRows(prs, buildMode) {
```

with

```js
   surface the build left out, each thing the review found unfinished. ask is
   what askLines (fxAskLines, handed in because this helper calls nothing
   outside itself) gives for the entry's ask, [] without askLines. detail is
   one line each for the results, the reasons, what the review could not see
   and the notes, for the fold under the ask. Every string is
   returned as it is: the DOM code puts it in textContent only. The results'
   words are the command line's (PullRequestWordingTest). [] for anything
   but a list. */
function fxPullRows(prs, buildMode, askLines) {
```

Replace

```js
    const action = push ? "push" : moves ? "wait" : "merge";
    rows.push({ id: String(p.id),
```

with

```js
    const unseen = p.withheld === true && Array.isArray(p.withheldWhat) ? p.withheldWhat.filter(isText) : [];
    const upper = function (text) { return text.charAt(0).toUpperCase() + text.slice(1); };
    const detail = [upper(result) + "."];
    if (words.length) detail.push("Why the factory does not merge this itself: " + words.join("; ") + ".");
    unseen.forEach(function (w) { detail.push("The review could not see: " + w); });
    noteLines.forEach(function (n) { detail.push(upper(n)); });
    const action = push ? "push" : moves ? "wait" : "merge";
    rows.push({ id: String(p.id),
```

Replace

```js
      withheldWhat: p.withheld === true && Array.isArray(p.withheldWhat) ? p.withheldWhat.filter(isText) : [],
      noteLines: noteLines,
```

with

```js
      withheldWhat: unseen, noteLines: noteLines,
      ask: typeof askLines === "function" ? askLines(p.ask) : [], detail: detail,
```

- [ ] **Step 4: The row on the page.**

In `E`:

Replace

```css
.fx-summary { margin: 8px 0 4px; }
```

with

```css
.fx-summary { margin: 8px 0 4px; }
/* What a pull request asks of the operator, and its detail one click away. */
.fx-ask { margin-top: 8px; font-size: 13px; line-height: 1.5; max-width: 80ch; }
.fx-ask p { margin: 2px 0 0; }
.fx-ask-head { margin-top: 10px; font-weight: 700; }
.fx-ask-list { margin: 2px 0 0; padding: 0 0 0 18px; list-style: disc; }
.fx-ask-points { padding-left: 0; list-style: none; }
.fx-ask-list li { padding: 2px 0; }
.fx-ask-list li + li { border-top: 0; }
.fx-ask-more { color: var(--muted); padding-left: 18px; }
.fx-pr-detail { margin-top: 10px; }
.fx-pr-detail summary { cursor: pointer; font-size: 13px; color: var(--muted); }
.fx-pr-detail summary:focus-visible { outline: 2px solid var(--focus); outline-offset: 2px; }
```

Replace

```js
// open: {id: true}, the pull requests whose "Send back with a note" field is open.
const fxUI = { loadError: null, error: null, notice: null, configDraft: null,
               msgs: {}, busy: {}, notes: {}, open: {} };
```

with

```js
// open: {id: true}, the pull requests whose "Send back with a note" field is open.
// details: {id: true}, the pull requests whose full detail is open: the tab is
//   drawn again every 30 seconds, and must not close what is being read.
const fxUI = { loadError: null, error: null, notice: null, configDraft: null,
               msgs: {}, busy: {}, notes: {}, open: {}, details: {} };
```

Replace

```js
    if (actionIds.indexOf(id) < 0) delete fxUI.open[id];
  });
```

with

```js
    if (actionIds.indexOf(id) < 0) delete fxUI.open[id];
  });
  Object.keys(fxUI.details).forEach(function (id) {
    if (actionIds.indexOf(id) < 0) delete fxUI.details[id];
  });
```

Replace

```js
/* One pull request in "Needs you" (fxPullRows): its link, or the push
   button, or that it is not pushed; who merges it and why; the results; and
   "Send back with a note", whose first click opens the note field and whose
   second sends the item back to build. Every action names the row's since. */
```

with

```js
/* A pull request's ask (the pairs of fxAskLines) as the page shows it: what
   changed, a heading per section, the numbered points with what to do under
   each, the other lines as lists. The detail's counts are the summary of the
   fold that follows (fxPullRowEl), so they are left out here. null for an
   empty ask (a server older than 0.20.0). */
function fxAskEl(lines) {
  const kids = [];
  let list = null, last = null;
  const item = function (text, points) {
    if (!list) {
      list = h("ul", { class: "fx-ask-list" + (points ? " fx-ask-points" : "") });
      kids.push(list);
    }
    last = h("li", { class: "fx-pre" }, h("div", null, text));
    list.append(last);
  };
  lines.forEach(function (line) {
    const kind = line[0], text = line[1];
    if (kind === "changed") {
      kids.push(h("div", { class: "fx-ask-head" }, "What changed"), h("p", { class: "fx-pre" }, text));
    } else if (kind === "head") {
      kids.push(h("div", { class: "fx-ask-head" }, text));
      list = null;
    } else if (kind === "point") item(text, true);
    else if (kind === "more") last.append(h("div", { class: "fx-ask-more" }, text));
    else if (kind === "know" || kind === "after") item(text, false);
    else if (kind === "standing") kids.push(h("p", { class: "fx-pre fx-ask-standing" }, text));
  });
  return kids.length ? h("div", { class: "fx-ask" }, kids) : null;
}

/* One pull request in "Needs you" (fxPullRows): its link, or the push
   button, or that it is not pushed; who merges it; its ask (fxAskEl); the
   full detail, closed until it is opened; and "Send back with a note", whose
   first click opens the note field and whose second sends the item back to
   build. Every action names the row's since. */
```

Replace

```js
  const who = row.whoText + (row.whyText ? " Why: " + row.whyText + "." : "") +
    (row.pushText ? " " + row.pushText : "");
  const result = row.resultText.charAt(0).toUpperCase() + row.resultText.slice(1) + ".";
```

with

```js
  const who = row.whoText + (row.pushText ? " " + row.pushText : "");
  const counts = row.ask.filter(function (line) { return line[0] === "detail"; })[0];
  const detail = h("details", { class: "fx-pr-detail", open: !!fxUI.details[row.id] },
    h("summary", null, counts ? counts[1] : "Full detail"),
    h("ul", { class: "fx-list fx-pre fx-pr-notes" },
      row.detail.map(function (line) { return h("li", null, line); })));
  detail.addEventListener("toggle", function () {
    if (detail.open) fxUI.details[row.id] = true;
    else delete fxUI.details[row.id];
  });
```

Replace

```js
    h("div", { class: "fx-detail fx-pr-result" }, result),
    row.withheldWhat.length
      ? h("ul", { class: "fx-list fx-pre fx-pr-withheld", "aria-label": "What the review could not see" },
          row.withheldWhat.map(function (w) { return h("li", null, w); }))
      : null,
    row.noteLines.length
      ? h("ul", { class: "fx-list fx-pre fx-pr-notes", "aria-label": "Notes from the build and the review" },
          row.noteLines.map(function (n) { return h("li", null, n.charAt(0).toUpperCase() + n.slice(1)); }))
      : null,
```

with

```js
    fxAskEl(row.ask), detail,
```

Replace

```js
  const pulls = fxPullRows(fx.prs, fxBuildMode(fx)).filter(function (r) { return r.needsYou; });
```

with

```js
  const pulls = fxPullRows(fx.prs, fxBuildMode(fx), function (ask) { return fxAskLines(ask); })
    .filter(function (r) { return r.needsYou; });
```

- [ ] **Step 5: Run the tests.**

```bash
node tests/editor_filters.test.mjs
node tests/editor_prompts.test.mjs
node tests/parse_feature_cell.test.mjs
python3 -m unittest discover -s tests -p "new_product_backlog_factory_cli_test.py" -k AskLinesTabTest
python3 -m unittest discover -s tests -p "new_product_backlog_factory_cli_test.py" -k PullRequestWordingTest
grep -n "fx-pr-result\|fx-pr-withheld\|innerHTML" skills/new-product-backlog/templates/editor.html
```

Expected: `all assertions passed` three times, `OK` twice, and from the `grep` no line with `fx-pr-result` or `fx-pr-withheld` (nothing styles or finds them any more) and no `innerHTML` that was not there before this task.

- [ ] **Step 6: Drive the real page in headless Chrome.**

The two `.mjs` suites test the pure helpers only. This step checks the wiring: that the ask, the closed fold and the actions reach the page as text, and that an open fold stays open when the tab draws itself again. It serves a temporary project on port 8793, which is none of the ports the maintainer's own editors use (8765, 8770, 8780), with a temporary machine folder, and it starts no model. Chrome gets a profile of its own and may resolve no name, so it reaches nothing but this computer. The script speaks the DevTools protocol through node's own `WebSocket` (node 22 or newer), so nothing is installed.

Run it from the repository's top folder, as one block in one shell:

```bash
T=$(mktemp -d)
export BACKLOG_FACTORY_NO_REAL_RUNS=1
export BACKLOG_FACTORY_MACHINE_DIR="$T/machine"
export BACKLOG_FACTORY_WORK_DIR="$T/work"
F="$T/proj/docs/backlog/product-backlog.json"
CLI=skills/new-product-backlog/scripts/backlog.py
python3 "$CLI" add "$F" --name "Export the history"
python3 "$CLI" add "$F" --name "Shorten the guide"
python3 - "$F" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, "skills/new-product-backlog/scripts")
import core
import factory_store as store
path = Path(sys.argv[1])
data = core.load(path)
c1, c2, at = "1" * 40, "2" * 40, "2026-12-22T09:40:00Z"


def put(item, branch, number, why, reviewed, **build):
    core.set_factory(data, item, {
        "stage": "merge", "stageSince": at, "attempts": {},
        "build": dict({
            "at": at, "run": "r-build", "outcome": "built", "model": "sonnet",
            "complexity": "simple", "branch": branch, "base": c1, "head": c2,
            "files": 2, "lines": 5, "binary": 0, "classes": ["code"],
            "summary": "The guide is half as long.", "door": None, "testsChanged": [],
            "triedToPush": False, "denials": 0, "method": "direct"}, **build),
        "verify": {"at": at, "run": "r-verify", "head": c2, "passed": True, "sandbox": "off",
                   "commands": [{"name": "tests", "exit": 0, "seconds": 0.1}]},
        "reviewed": dict({"at": at, "run": "r-review", "head": c2, "model": "opus",
                          "verdict": "pass", "reason": "It does what it asks."}, **reviewed),
        "pr": {"state": "open", "since": at, "branch": branch, "base": "main",
               "number": number, "url": "https://github.com/o/r/pull/%d" % number,
               "head": c2, "who": "operator", "why": why}})


put("BL-001", "factory/BL-001-export-the-history", 5, ["tests-changed"],
    {"ask": {
        "changed": "The history page has an Export button. <img src=x onerror=alert(1)>",
        "points": [
            {"about": "tests-changed", "level": "look",
             "title": "It rewrites the test for the empty page.",
             "text": "Read tests/history_test.py before you merge."},
            {"about": "own", "level": "know", "title": "The button has a new picture."}],
        "after": ["Tell the people who asked for the export."]}},
    testsChanged=["tests/history_test.py"],
    docNotes=[{"file": "CLAUDE.md", "text": "The export has one owner."}])
put("BL-002", "factory/BL-002-shorten-the-guide", 6, ["mode"], {})
core.save(path, data)
cfg = store.load_config(path)
cfg["stages"]["build"]["mode"] = "report"
store.save_config(path, cfg)
print("rows written, schema", data["schemaVersion"])
PY
cat > "$T/drive.mjs" <<'JS'
const targets = async () => {
  for (let i = 0; i < 50; i += 1) {
    try {
      const page = (await (await fetch("http://127.0.0.1:9333/json/list")).json())
        .find((t) => t.type === "page" && t.url.includes(":8793"));
      if (page) return page;
    } catch (e) { /* Chrome is still starting */ }
    await new Promise((ok) => setTimeout(ok, 200));
  }
  throw new Error("no page in Chrome after 10 seconds");
};
const socket = new WebSocket((await targets()).webSocketDebuggerUrl);
await new Promise((ok, no) => { socket.onopen = ok; socket.onerror = no; });
let last = 0;
const waiting = new Map();
socket.onmessage = (event) => {
  const said = JSON.parse(event.data);
  if (waiting.has(said.id)) { waiting.get(said.id)(said); waiting.delete(said.id); }
};
const call = (method, params) => new Promise((ok) => {
  last += 1;
  waiting.set(last, ok);
  socket.send(JSON.stringify({ id: last, method, params: params || {} }));
});
const page = async (expression) => {
  const said = await call("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
  if (said.error || said.result.exceptionDetails) throw new Error(JSON.stringify(said));
  return said.result.result.value;
};
const FOLDS = `[...document.querySelectorAll("#view-factory details.fx-pr-detail")]`;
for (let i = 0; i < 50 && !(await page(FOLDS + ".length")); i += 1) {
  await new Promise((ok) => setTimeout(ok, 200));
}
const rows = await page(FOLDS + `.map(function (fold) {
  const row = fold.parentElement, ask = row.querySelector(".fx-ask");
  return {
    ask: [...ask.querySelectorAll(".fx-ask-head, p, .fx-ask-list > li > div")]
      .map(function (n) { return n.textContent; }),
    open: fold.open, summary: fold.querySelector("summary").textContent,
    detail: [...fold.querySelectorAll("li")].map(function (n) { return n.textContent; }),
    link: row.querySelector("a[href]").href,
    foldHoldsAction: !!fold.querySelector("button, a, textarea"),
    images: row.querySelectorAll("img").length };
})`);
console.log(JSON.stringify(rows, null, 1));
// Open the first fold as a click does, draw the tab again as the 30 second
// poll does, and look at the folds that are on the page then.
await page(FOLDS + `[0].querySelector("summary").click()`);
await page("new Promise(function (ok) { setTimeout(ok, 200); })");
await page(`window.oldFold = ${FOLDS}[0]; loadFactory()`);
await page("new Promise(function (ok) { setTimeout(ok, 1000); })");
console.log("drawn again:", await page(`window.oldFold !== ${FOLDS}[0]`),
  "open:", JSON.stringify(await page(FOLDS + ".map(function (f) { return f.open; })")));
if (process.argv[2]) {
  await call("Page.bringToFront");
  const shot = await call("Page.captureScreenshot", { captureBeyondViewport: true });
  (await import("node:fs")).writeFileSync(process.argv[2], Buffer.from(shot.result.data, "base64"));
}
socket.close();
JS
python3 "$CLI" serve "$F" --port 8793 --no-commit > "$T/serve.log" 2>&1 &
SERVER=$!
sleep 2
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --disable-gpu \
  --remote-debugging-port=9333 --user-data-dir="$T/chrome" --window-size=1200,1600 \
  --no-first-run --disable-background-networking --disable-component-update --disable-sync \
  --host-resolver-rules="MAP * ~NOTFOUND , EXCLUDE 127.0.0.1" \
  "http://127.0.0.1:8793/#factory" > "$T/chrome.log" 2>&1 &
CHROME=$!
node "$T/drive.mjs" "$T/tab.png"
kill "$CHROME" "$SERVER"
unset BACKLOG_FACTORY_NO_REAL_RUNS BACKLOG_FACTORY_MACHINE_DIR BACKLOG_FACTORY_WORK_DIR
echo "picture: $T/tab.png"
```

Expected: `BL-001`, `BL-002`, `rows written, schema 9`, then exactly this, and the picture's path:

```
[
 {
  "ask": [
   "What changed",
   "The history page has an Export button. <img src=x onerror=alert(1)>",
   "Before you merge, look at 1 thing",
   "1. It rewrites the test for the empty page.",
   "Read tests/history_test.py before you merge.",
   "Good to know, no action needed",
   "The button has a new picture.",
   "After merging",
   "Tell the people who asked for the export."
  ],
  "open": false,
  "summary": "Full detail",
  "detail": [
   "Verification passed, review passed.",
   "Why the factory does not merge this itself: it changes or removes existing tests.",
   "To add to CLAUDE.md: The export has one owner."
  ],
  "link": "https://github.com/o/r/pull/5",
  "foldHoldsAction": false,
  "images": 0
 },
 {
  "ask": [
   "What changed",
   "The guide is half as long.",
   "Nothing here needs checking. You merge every change in this project yourself."
  ],
  "open": false,
  "summary": "Full detail",
  "detail": [
   "Verification passed, review passed.",
   "Why the factory does not merge this itself: merge mode is not on."
  ],
  "link": "https://github.com/o/r/pull/6",
  "foldHoldsAction": false,
  "images": 0
 }
]
drawn again: true open: [true,false]
```

What it proves: the hostile `<img` is text and no image exists; both folds start closed and hold no button, link or note field; the second row, whose review left no ask, still says what changed and why it is a person's; a fold that was opened stays open over a new drawing, and the other stays closed. The summary is "Full detail" without counts because these rows hold no choices, decisions or assumptions. Look at the picture too: the numbered point, its muted line below it, and the fold between the ask and "Send back with a note".

Chrome prints nothing of its own here (its log is `$T/chrome.log`). If node says `no page in Chrome after 10 seconds`, read that log and `$T/serve.log`. If Chrome is not installed on this computer, say so in your report and do not mark the step done.

- [ ] **Step 7: Commit.**

```bash
git add -- skills/new-product-backlog/templates/editor.html tests/editor_prompts.test.mjs tests/new_product_backlog_factory_cli_test.py
git commit -m "feat(factory): the tab opens a pull request with its ask, and folds the rest away" -m "- fxAskLines gives the same lines as factory_asks.lines; a test runs both on the same
  asks, the damaged ones included
- a row under Needs you shows what changed and what to look at; the results, the reasons
  and the notes are in one closed fold, which the 30 second refresh does not close
- which rows are listed, the link, the push and the send-back are as before" -m "Co-Authored-By: YOUR MODEL NAME <noreply@anthropic.com>" -- skills/new-product-backlog/templates/editor.html tests/editor_prompts.test.mjs tests/new_product_backlog_factory_cli_test.py
```

---

### Task 8: The isolation walk, the documents and release 0.20.0

**Files:**

- Test: `T/new_product_backlog_factory_isolation_test.py` (the module docstring; a constant `ASK`; `review_run`; `test_an_item_whose_build_edits_claude_md_goes_through_to_merge`)
- Modify: `docs/superpowers/specs/2026-12-25-factory-asks-design.md` ("Settled while planning")
- Modify: `CLAUDE.md`, `README.md`, `skills/new-product-backlog/SKILL.md`
- Modify: `.claude-plugin/plugin.json` (`version`), `.claude-plugin/marketplace.json` (`metadata.version` and `plugins[0].version`)

**Interfaces:**

- Consumes, from Task 1: `core.ASK_SCHEMA_VERSION` (9). From Task 4: the review's input holds `concerns`, a list of `{"key", "facts"}`; `reviewed.ask`; the `reviewed` event's `ask`, `{"points": int, "dropped": int}`. From Task 5: the text of the pull request opens with `**What changed:** `, and its fold holds "Instruction files changed". From Tasks 6 and 7: `factory prs --full`, the tab's fold.
- Produces: release 0.20.0.

**What this does and why.** The walk is the one test in which a review's result goes through the real engine to the text `gh` is given, beside another session's files. Its third walk is the one whose build edits an instruction file, so there a concern (`instructions`) is really in force, and its review is the one that can write about it.

**What must not change.** Everything the three walks checked before. No code changes in this task: if the walk fails, stop, find the fault in the task that made it, and say so in your report.

- [ ] **Step 1: The walk's review writes an ask.**

In `T/new_product_backlog_factory_isolation_test.py`:

Replace

```python
holds the base's CLAUDE.md and is shown the edit in its diff, the pull
request names the file, and local main is brought up with the edit.
```

with

```python
holds the base's CLAUDE.md and is shown the edit in its diff, the review
writes an ask with one part that is not well-formed, which is left out while
the rest reaches the row and opens the pull request's text, the pull
request names the file, and local main is brought up with the edit.
```

Replace

```python
EDIT_LINE = "The chart's colours live in src/chart.py.\n"
```

with

```python
EDIT_LINE = "The chart's colours live in src/chart.py.\n"
# What that walk's review writes for the person who merges: a point about the
# edit (a concern the review is told of), one of its own, and one that is not
# well-formed (a title of two lines), which code leaves out by itself.
ASK = {"changed": "The charts now use red and blue.",
       "points": [
           {"about": "instructions", "level": "know",
            "title": "It adds one line to the project's notes for agents."},
           {"about": "own", "level": "look", "title": "Red and blue may be hard to tell apart.",
            "text": "Open a chart and look before you merge."},
           {"about": "own", "level": "know", "title": "Two\nlines."}]}
```

Replace

```python
        return good(dict(copy.deepcopy(REVIEW), notPlain=[]))
```

with

```python
        return good(dict(copy.deepcopy(REVIEW), notPlain=[], ask=copy.deepcopy(ASK)))
```

Replace

```python
        self.assertNotIn("notPlain", reviewed)             # every added line was plain
        self.assertEqual(self.pushed_refs(), [])
```

with

```python
        self.assertNotIn("notPlain", reviewed)             # every added line was plain
        # The review was told what is in force. Its ask is on the row without
        # the part that was not well-formed, and the event counts both.
        self.assertEqual([c["key"] for c in saw["input"]["concerns"]], ["instructions"])
        self.assertEqual(reviewed["ask"], dict(ASK, points=ASK["points"][:2]))
        self.assertEqual(json.loads(self.path.read_text())["schemaVersion"],
                         core.ASK_SCHEMA_VERSION)
        said = [e for e in events.recent(self.path, 200) if e["type"] == "reviewed"]
        self.assertEqual(said[-1]["ask"], {"points": 2, "dropped": 1})
        self.assertEqual(self.pushed_refs(), [])
```

Replace

```python
        self.assertNotIn("## Instruction lines to read", body)
```

with

```python
        self.assertNotIn("## Instruction lines to read", body)
        # It opens with the ask: what changed, the point to look at, then the
        # rest in a fold. "merge", although the branch was not pushed yet.
        self.assertTrue(body.startswith("**What changed:** " + ASK["changed"] + "\n"), body[:200])
        top, fold = body.split("<details>")
        self.assertIn("## Before you merge, look at 1 thing\n", top)
        self.assertLess(top.index(ASK["points"][1]["title"]), top.index(ASK["points"][0]["title"]))
        self.assertIn("## Instruction files changed", fold)
```

Replace

```python
                         (edits, ["changes CLAUDE.md (+1, -0)"], []))
```

with

```python
                         (edits, ["changes CLAUDE.md (+1, -0)"], []))
        self.assertEqual([p["title"] for p in pull["ask"]["look"]], [ASK["points"][1]["title"]])
        self.assertEqual([p["title"] for p in pull["ask"]["know"]], [ASK["points"][0]["title"]])
```

- [ ] **Step 2: Run it.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_isolation_test.py"
```

Expected: `Ran 5 tests`, `OK`, none skipped. It passes at once, because Tasks 1 to 5 made what it checks. See that it can fail: change `dropped` to 0 in the new assertion, run `-k edits_claude_md`, read `{'points': 2, 'dropped': 1} != {'points': 2, 'dropped': 0}`, and change it back. The three walks that build need `sandbox-exec`: if they are skipped (`skipped=3`), you are inside a sandbox. Say so in your report and do not mark the step done.

- [ ] **Step 3: The spec's two lists.** "Settled while planning" is this plan's. "Settled while building" takes every numbered item of the controller's file `settled-building.md` (your brief gives its path), reworded as the spec's other sections are: what was settled and why, in plain sentences, with no task number, no reviewer and no folder outside the repository. The text below holds the nine items the file had when this plan was written. The controller may have added items since, or changed one: read the file, and put all of them in, numbered on.

In `docs/superpowers/specs/2026-12-25-factory-asks-design.md`:

Replace

```markdown
## Settled while planning

(Written with each part's plan.)
```

with

```markdown
## Settled while planning

Part 1, written with its plan (`docs/superpowers/plans/2026-12-25-factory-asks.md`). Part 2
gets its own list with its own plan.

1. **The ask is built for every pull request at merge**, the ones the factory will merge
   by itself included. Such a one has no `look` (if it had one it would not merge alone)
   and no `standing`.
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
6. **The review prompt's pin moves.** `T/fixtures/prompts_0_18_1/review.md` is deleted and
   `T/fixtures/prompts_notes/review.md` is written from this release's review prompt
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
    the cases of a shared test in Task 4 (which may import both).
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
```

Replace

```markdown
## Settled while building

(Written as each part is built.)
```

with

```markdown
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
```

- [ ] **Step 4: `CLAUDE.md`.** The new sub-section, and every older sentence this release makes untrue.

In `CLAUDE.md`:

Replace

```markdown
docs stage). The rest of sub-project 6 remains, upkeep and oversight (the auditor) among it.
```

with

```markdown
docs stage). 0.20.0 makes a pull request a person decides open with a short ask (spec:
`docs/superpowers/specs/2026-12-25-factory-asks-design.md`, Part 1, whose "Settled while
planning" and "Settled while building" sections override its earlier text). It is the
first half of sub-project 6's second part; Part 2 of that spec (the question before a
build, the review card and the alerts) is planned as 0.21.0. Two parts remain after it: a
wireframe review before a build that changes a screen, and upkeep and oversight (the
auditor).
```

Replace

```markdown
  `FACTORY_RECORD_KEYS` or `METHOD_BUILD_KEYS`), so an
  older plugin
```

with

```markdown
  `FACTORY_RECORD_KEYS` or `METHOD_BUILD_KEYS`), and a reviewed record's `ask` to 9
  (`ASK_SCHEMA_VERSION`; not a record key of its own either), so an
  older plugin
```

Replace

```markdown
  `store.one_line`, a `;` made a `,`), `pulls` sends it in `whyWords`, and `pull_words`
  is what `factory prs` and Telegram read, so the tab, the command line and Telegram say
  one sentence; a test holds the longest to `factory_notify.REASON_MAX`. The operator's

```

with

```markdown
  `store.one_line`, a `;` made a `,`), and `pulls` sends it in `whyWords`, which the tab's
  full detail and `factory prs --full` show (`pull_words`). What the operator reads first is
  the ask's own point about it (`factory_asks`, "The ask" below), in the tab, on the command
  line and in Telegram's alert for a failed check. The operator's

```

Replace

```markdown
  requests. `backlog.REVIEW_WORDS` and the tab's `fxPullRows` say the same words
  (`PullRequestWordingTest`).
```

with

```markdown
  requests. `backlog.REVIEW_WORDS` and the tab's `fxPullRows` say the same words
  (`PullRequestWordingTest`), in `factory prs --full` and in the row's full detail.
 
```

Replace

```markdown
  buttons; "is ready to merge" only for the reasons in `READY_REASONS` (mode, route,
  class, door), else "is open and needs a look: <words>". A check that failed has a key
  of its own (`pr:<item>:<since>:checks-failed`, `_pr_key`, open records only), and its
  alert names the checks. Why:
```

with

```markdown
  buttons and no reasons: "is ready for you to merge. Nothing needs checking.", or "is
  waiting for you. N things to look at before you merge.", with N from
  `asks.look_count` of the entry's ask (`_to_look_at`: at least 1 for a pull request taken
  over or whose push was refused). A check that failed has a key
  of its own (`pr:<item>:<since>:checks-failed`, `_pr_key`, open records only), and its
  alert is the ask's own title for it, which names the check.
  Why:
```

Replace

```markdown
  message is said once more: "is ready to merge", or "needs a look" with a reason that
  still stands. Another check's name on the same record is the same key. In the digest an
  open pull request with any reason outside `READY_REASONS` (one that came later, or one
  the record had from the start, such as `escalated`) is "pull request #N needs a look:
  <words>", and the minimal digest counts those with a failed check apart ("N with a
  failed check", by `_check_failed`, the alert's own test) and not under "to merge",
  because an alert first seen in quiet hours is told only there. A standing merge fault

```

with

```markdown
  message is said once more. Another check's name on the same record is the same key. In
  the digest an open pull request with something to look at is "pull request #N, 2 things
  to look at", else "pull request #N to merge", and the minimal digest counts those with a
  failed check apart ("N with a failed check", by `_check_failed`, the alert's own test)
  and not under "to merge", because an alert first seen in quiet hours is told only there
  (as a count: the digest names no check). A standing merge fault

```

Replace

```markdown
  pull request ("For you to add"), the tab and `factory prs`, and gates nothing. In the
```

with

```markdown
  pull request ("For you to add"), the tab and `factory prs --full`, and gates nothing. In the
```

Replace

```markdown
`instructionWords`, `notPlain`, each `[]` for a row without them). `factory prs`, `factory
  pr --open` and the tab's `fxPullRows` print one string per file and hold no format of
  their own;
```

with

```markdown
`instructionWords`, `notPlain`, each `[]` for a row without them). `factory prs --full`
  and the tab's `fxPullRows` print one string per file and hold no format of
  their own;
```

Replace

```markdown
  written only for a row that has them, so a body in `notes` equals 0.18.1's (`BODY_0_18_1`
  in the merge test).
```

with

```markdown
  written only for a row that has them. They are inside the fold since 0.20.0, and what the
  fold holds for a row in `notes` equals 0.19.0's text (`DETAIL_0_19_0` in the merge test).
```

Replace

```markdown
  `notes` prompt with the copy of 0.18.1's prompt under `tests/fixtures/prompts_0_18_1/`.
  Change a `notes` section and that test fails: it is the promise that a project in `notes`
  sees no change.
```

with

```markdown
  `notes` prompt but the review's with the copy of 0.18.1's prompt under
  `tests/fixtures/prompts_0_18_1/`. The review prompt gained the ask in 0.20.0, so its copy
  is `tests/fixtures/prompts_notes/review.md`, written from this release, and a test holds
  that its `notes` and `edit` fillings differ only at the `{instructions}` lines.
  Change a `notes` section and those tests fail: they are the promise that a project in
  `notes` reads nothing of the instruction edit.
```

Replace

```markdown
  edit of that line; a note that holds an `@` is copied from the tab or `factory prs`, never
```

with

```markdown
  edit of that line; a note that holds an `@` is copied from the tab or `factory prs --full`, never
```

Directly before

```markdown
## `gitsync.py`: commit by explicit path, only ever
```

add

```markdown
### The ask (a pull request a person decides from)

- **Where things live.** `factory_asks.py` holds the concerns, the ready-made sentences
  (`SENTENCES`, `STANDING`), what is kept of a review's ask (`kept`), what is shown
  (`pull_ask`) and its lines in order (`lines`). It imports `core` and
  `factory_store` only. The voice every such text is written in is
  `factory_prompts/voice.md`, put into a prompt at its `{voice}` line by `stages.filled`
  (`VOICE_MARK`). The review writes the ask (`review_next`, the reviewed record's `ask`);
  `factory_merge.pulls` sends `pull_ask`'s answer as `ask`; `factory_merge.body`,
  `backlog._ask_lines`, the tab's `fxAskLines` and `factory_notify` show it.
- **The ask changes no decision.** `gates`, `would_merge`, `decide`, `_watched`,
  `person_merges` and the routes do not read it, and nothing may start to. Why: it is a
  model's words, and a sentence must never merge anything or hold it back.
- **Kept part by part, never refused.** Whatever a review writes in `ask`,
  `review_validate` gives no problem. `kept` drops each part that is not well-formed or is
  about a concern not in force, cuts nothing to fit, and the `reviewed` event counts both
  (`points`, `dropped`) and carries no word of it. Core is strict about what is stored, and
  what `kept` returns always passes it. `REVIEW_SCHEMA` gives `ask` its shape and no limit
  (inside it no `required`, `enum`, length, count or `additionalProperties`); the prompt
  names the values and limits and a test ties it to `core.ASK_*`. Never put one into the
  schema. Why: a passed review must not be thrown away, and paid for again, over the
  length of a sentence, and the CLI enforces a limit it is given (measured, below).
- **Every concern in force is named, whatever the review wrote.** `pull_ask` adds a
  ready-made point for each concern no kept point is about, and for each reason that came
  after the review (`LATE`). `always_look` holds the ones a model cannot make "good to
  know". Why: the ask replaced the list of reasons, so a reason the review forgot would be
  seen by nobody.
- **A ready-made sentence is true of the row it is said about.** So the `door` facts carry
  `edited` (a flag from the triage beside an allowed instruction edit does not say that the
  change touches nothing the flag watches), and a failed check's reassuring text needs a
  verification that passed. A pull request that is the operator's always says why: with
  nothing to look at, `standing` is one of `STANDING`'s three sentences, else
  `STANDING_NOTED`, else (a damaged row) `STANDING_UNNAMED`.
- **A point is shown only while its concern is in force, and `pull_ask` cleans the stored
  ask again.** A row can arrive with a pull, and a failed check can pass.
- **One order, one set of words.** `asks.lines` gives `[kind, text]` pairs; the command
  line indents them and GitHub's text takes its headings from them. `fxAskLines` is the
  same rule written again for the page, and `AskLinesTabTest` runs both, through node, on
  the same asks, the damaged ones included. Change both. The test is skipped without node.
- **No factory word in a sentence the operator reads first** (`FACTORY_WORDS`: door, route,
  hands-off, gate, hold, triage, groom, screen, stage, class). A test holds every ready-made
  sentence to it. Nothing checks a model's sentences: the voice is asked for in the prompt.
  A new sentence goes into `SENTENCES`, not into a surface.
- **What was shown before is one step away, not gone.** The results, the reasons and the
  notes are in the fold of GitHub's text, in the tab's closed detail and in `factory prs
  --full`. The push, the link and the send-back stay outside the fold. `fxUI.details`
  keeps an open detail open over the 30 second refresh.
- **GitHub's text is as old as its last push**, so it leaves out the reasons that come
  later (`factory_merge._ask`) and says "merge" though it is written before the push.
- **Rows from before have no `ask` and need nothing.** `changed` is then the build's own
  summary and every point is ready-made.
- **What is measured and what is not.** Seen while planning: the page in headless Chrome on
  a temporary project (the ask, a closed detail, an open one kept over a refresh, a
  hostile `<img` shown as text), and the isolation test's third walk, where a fake review's
  ask with one bad part reaches the row and the text a fake `gh` is given. Measured on
  2026-12-25 (Claude Code 2.1.327, two real runs on `haiku` in an empty folder): the CLI
  accepts a result schema whose `ask` object has no `additionalProperties: false`, and an
  extra key in it comes through; it enforces a `maxLength`: its structured-output tool
  refused the answer, the model tried again, and the run ended `success` with
  `structured_output` null, which would have cost the review. Not measured: a
  real review writing an ask (how well it keeps to the voice, how many points are
  dropped, whether `changed` is right about the change, whether writing it changes the
  verdicts or the cost); the fold on GitHub; the new Telegram texts on the real service. Stated
  limits: the review can understate a concern outside the always-a-look list; nothing
  checks `changed` against the diff; a ready-made sentence is general; a check that failed
  in quiet hours is named in the tab and by `factory prs`, and on Telegram only counted.

```

- [ ] **Step 5: `README.md`.** Several of its paragraphs are one long line. Each old text below is a part of its line and occurs once in the file; replace that part and leave the rest of the line.

In `README.md`:

Replace

```markdown
**What 0.19.0 ships:** the launcher
```

with

```markdown
**What 0.20.0 ships:** the launcher
```

Replace

```markdown
and since 0.18.1 under [What is new in 0.19.0](#what-is-new-in-0190).
```

with

```markdown
since 0.18.1 under [What is new in 0.19.0](#what-is-new-in-0190), and since 0.19.0 under [What is new in 0.20.0](#what-is-new-in-0200).
```

Replace

```markdown
The pull request lists the notes under "For you to add", and so do the Factory tab's pull-request row and `factory prs`.
```

with

```markdown
The pull request lists the notes under "For you to add" in its full detail, and so do the detail of the Factory tab's pull-request row and `factory prs --full`; the ask says how many there are.
```

Replace

```markdown
Under the pull request, `factory prs`, `factory pr --open` and the tab's pull-request row say "changes CLAUDE.md (+3, -1)" and
```

with

```markdown
`factory prs --full` and the detail of the tab's pull-request row say "changes CLAUDE.md (+3, -1)" and
```

Replace

```markdown
Copy a note that holds an `@` from the Factory tab or `factory prs`, not from the pull request:
```

with

```markdown
Copy a note that holds an `@` from the Factory tab or `factory prs --full`, not from the pull request:
```

Replace

```markdown
The body is written by code: the build's summary, the choices it made on its own, the decisions and assumptions, each verification command and its result, the review's verdict and findings, the flags in plain words, and what the build left out. Text from
```

with

```markdown
The body opens with the ask, which is what you need to decide: what changed, what to look at before you merge (numbered, each with what to do), what is good to know, and what is left to do after merging. The review writes it in plain words. Code keeps the parts that are well-formed, adds a sentence of its own for every concern the review did not mention, and puts the costly ones under "Before you merge" whatever the review said. Under it, in a closed "Full detail", is the record: the build's summary, the choices it made on its own, the decisions and assumptions, each verification command and its result, the review's verdict and findings, the flags in plain words, and what the build left out. The ask decides nothing: which pull requests the factory merges is unchanged by it. The text on GitHub is as old as the last push; what came later (a failed check, a `main` that moved on) is in the tab, in `factory prs` and on Telegram. Text from
```

Replace

```markdown
the pull request becomes yours for as long as the check reads failed, and its line says "a check failed on GitHub" with the names of the checks (the first three), in the tab, in `factory prs` and on Telegram.
```

with

```markdown
the pull request becomes yours for as long as the check reads failed, and the first thing to look at names the checks (the first three), in the tab, in `factory prs` and on Telegram.
```

Replace

```markdown
# each pull request, who merges it and why; --json for the records
```

with

```markdown
# each pull request, who merges it and what to look at; --full, --json
```

Replace

```markdown
`factory prs` takes only `--json`. `factory pr`
```

with

```markdown
`factory prs` prints under each pull request what changed, what to look at before you merge, what is good to know and what is left to do; `--full` adds the results, every note and why the factory does not merge it, and `--json` prints the records. `factory pr --open` prints the same ask. `factory pr`
```

Replace

```markdown
pull requests under "Needs you" with their reasons and Push or Send back,
```

with

```markdown
pull requests under "Needs you", each opening with its ask, with the rest in a closed "Full detail" and Push or Send back below,
```

Replace

```markdown
"is ready to merge" when it is yours by policy (the merge mode, the route, the path classes, a door), else "is open and needs a look" with the reason (GitHub refused the merge, the checks timed out, the review asked for a person, it was changed outside the factory). A check that failed is said once more, also for a pull request already said to be ready: "is open and needs a look: a check failed on GitHub: <the checks' names>"; when the check no longer reads failed (a run started again counts) and the pull request is still yours, its ordinary message is said once more ("is ready to merge", or "needs a look" with a reason that still stands). In the digest an open pull request with any reason other than the merge mode, the route, the path classes or a door is listed as "needs a look" with the reason; in minimal detail
```

with

```markdown
"is ready for you to merge. Nothing needs checking.", or "is waiting for you. 2 things to look at before you merge." (and the same two for one waiting for your push). Telegram names no reasons: read them in the tab. A check that failed is said once more, also for a pull request already said to be ready, and names the check ('GitHub's "Build" check failed on this change.'); when the check no longer reads failed (a run started again counts) and the pull request is still yours, its ordinary message is said once more. In the digest an open pull request is "pull request #5, 2 things to look at" or "pull request #5 to merge"; in minimal detail
```

Directly before

```markdown
### What is new in 0.19.0
```

add

```markdown
### What is new in 0.20.0

- **A pull request you decide opens with what you need to decide.** Before, its text on GitHub ran to many sections, and the tab and `factory prs` listed reasons joined by semicolons, most of them your own settings. Now each says, in plain words: what changed; "Before you merge, look at 2 things", numbered, each with what to do; what is good to know; and what is left to do after merging. When nothing needs checking it says so, and says why the merge is still yours.
- **The review writes it, and code holds it to the facts.** The review is told every concern code already knows of and writes a sentence about each. Code leaves out a part that is not well-formed (it never fails the review for one), adds a sentence of its own for every concern the review did not mention or that came later, and keeps the costly ones under "Before you merge" whatever the review said: a failed check, a `main` that moved on, a push that was refused, files the review could not see, changed tests that do not pass as they were before.
- **Nothing was taken away.** The results, the reasons, every choice, assumption and note are one step away: in a closed "Full detail" on GitHub and in the tab, and in `factory prs --full`.
- **The command line.** `factory prs` prints the ask under each pull request, and `factory pr --open` prints it for the one it opened. `--full` is new, so the CLI is 1.6. A script that read the old lines should read `--json`, which gains `ask` and loses nothing.
- **Telegram** says how many things there are to look at, or that nothing needs checking, and no longer lists reasons. A failed check still gets a message of its own that names it. When you are told, and how often, is unchanged. The daily digest gives the count too.
- **What did not change.** Which pull requests the factory merges by itself, every reason that makes one yours, the push, the send-back and the settings. There is nothing to switch on.
- **Upgrade every copy of the plugin together, and restart every running editor.** The first review that passes, or asks for a person, and writes an ask moves a project's backlog file to schema version 9 (`schemaVersion` 9), which 0.19.0 and older report as unsupported. That happens by itself at the first such review, in every project with build switched on. So upgrade every copy on this computer (the plugin, and a clone the launchd job runs from) and on every other machine that edits the backlog. A pull request reviewed before the upgrade needs nothing: its ask is made from the build's summary and the ready-made sentences.
- **Stated limits.** The ask is a model's words: it can call something good to know that deserved a look, except for the concerns named above, and nothing checks its "what changed" against the change. The text on GitHub is as old as the last push. A ready-made sentence is general: it cannot say what a failed check means for this change. A check that failed in quiet hours is named in the tab and by `factory prs`; on Telegram it is only counted, because its own message is not sent at night and the digest gives no names.
- **What was measured, and what was not.** Seen in a real browser on a sample project: the tab's row, its closed detail, and that an open detail stays open when the tab refreshes. Measured on 2026-12-25 on Claude Code 2.1.327, with two real runs on `haiku`: Claude Code enforces a length limit in the shape it is given for a result, and a run that breaks one can end with no result at all. So the review is told the limits in its instructions, the shape holds none, and code leaves out what is too long. Not measured: how well a real review keeps to plain words, how often code leaves out a part of what it wrote, whether writing it changes the review's verdicts or its cost, how GitHub draws the closed detail, and the new messages on the real Telegram service.
- `factory/.gitignore`, the launchers and the launchd jobs are unchanged: nothing needs installing again.

```

Replace

```markdown
│       │   ├── factory_doors.py          # the one-way-door check and the built-in doors
```

with

```markdown
│       │   ├── factory_doors.py          # the one-way-door check and the built-in doors
│       │   ├── factory_asks.py           # what a pull request asks of you: concerns, sentences, order
```

Replace

```markdown
build.md, review.md, instructions_notes.md, instructions_edit.md
```

with

```markdown
build.md, review.md, voice.md, instructions_notes.md, instructions_edit.md
```

- [ ] **Step 6: `SKILL.md`.** Its paragraphs are long lines too: replace the part, leave the rest of the line.

In `skills/new-product-backlog/SKILL.md`:

Replace

```markdown
This release (0.19.0) ships the launcher
```

with

```markdown
This release (0.20.0) ships the launcher
```

Replace

```markdown
- `factory prs <path> [--json]`, `factory pr <path>
```

with

```markdown
- `factory prs <path> [--full] [--json]`, `factory pr <path>
```

Replace

```markdown
one older than 0.18.1 a version-7 file and one older than 0.19.0 a version-8 file,
```

with

```markdown
one older than 0.18.1 a version-7 file, one older than 0.19.0 a version-8 file and one older than 0.20.0 a version-9 file (a reviewed record with an `ask`),
```

Replace

```markdown
shown under "For you to add" in the pull request, the tab and `factory prs`;
```

with

```markdown
shown under "For you to add" in the pull request, in the tab's detail and by `factory prs --full`;
```

Replace

```markdown
under the pull request in `factory prs`, `factory pr --open` and the tab, "changes CLAUDE.md (+3, -1)" and "not plain (file): text: why";
```

with

```markdown
in `factory prs --full` and the tab's detail, "changes CLAUDE.md (+3, -1)" and "not plain (file): text: why";
```

Replace

```markdown
Copy a doc note that holds an `@` from the Factory tab or `factory prs`, never
```

with

```markdown
Copy a doc note that holds an `@` from the Factory tab or `factory prs --full`, never
```

Replace

```markdown
code writes the body: the build's summary and choices,
```

with

```markdown
code writes the body. It opens with the ask: what changed, what to look at before merging (numbered, each with what to do), what is good to know, what is left to do. The review writes the ask in plain words (`reviewed.ask`); code keeps its well-formed parts, adds a ready-made sentence for every concern it missed or that came later, and it changes no decision. A closed "Full detail" holds the rest: the build's summary and choices,
```

Replace

```markdown
while the check reads failed, its line says "a check failed on GitHub: <names>" (the first three checks) in the tab, `factory prs` and on Telegram,
```

with

```markdown
while the check reads failed, the first thing to look at names it (the first three checks) in the tab, `factory prs` and on Telegram,
```

Replace

```markdown
**Command line and status.** `factory prs <path> [--json]`,
```

with

```markdown
**Command line and status.** `factory prs <path> [--full] [--json]` (each pull request with its ask; `--full` adds the results, the notes and why the factory does not merge it),
```

Replace

```markdown
under "Needs you" with Push or Send back; Telegram says
```

with

```markdown
under "Needs you", each with its ask, a closed detail, and Push or Send back; Telegram says
```

Replace

```markdown
"is ready to merge" when its reasons are policy only (mode, route, class, door), else "is open and needs a look: <the reason>". A failed check is said once under a key of its own ("... a check failed on GitHub: <names>"), also for a pull request already said to be ready; when the check no longer reads failed (a pending run counts) the record's ordinary message is said once more ("is ready to merge", or "needs a look" with a reason that still stands); the digest lists an open pull request with any reason outside mode, route, class and door as "needs a look: <the reason>", and in minimal detail
```

with

```markdown
"is ready for you to merge. Nothing needs checking.", or "is waiting for you. N things to look at before you merge."; it names no reasons. A failed check is said once under a key of its own, naming the check, also for a pull request already said to be ready; when the check no longer reads failed (a pending run counts) the record's ordinary message is said once more; the digest lists an open pull request as "pull request #N, 2 things to look at" or "pull request #N to merge", and in minimal detail
```

Directly before

```markdown
**What is new in 0.19.0.** `stages.build.instructions`
```

add

```markdown
**What is new in 0.20.0.** A pull request the operator decides opens with a short ask in plain words: what changed, what to look at before merging, what is good to know, what is left to do. The review writes it (`reviewed.ask`, at most 10 points; a part that is not well-formed is left out and counted in the `reviewed` event's `ask`, never a failed attempt); code adds a ready-made sentence for each concern the review missed or that came later, and holds the costly ones under "Before you merge". It is what the text on GitHub, the tab's row, `factory prs` and `factory pr --open` show first; the results, the reasons and the notes are in a closed detail there and in `factory prs --full` (new, CLI 1.6). Telegram says how many things there are to look at, not the reasons; a failed check's own message names it. No gate, route or stage reads the ask, there is no setting, and a row reviewed before this needs nothing. The first review that passes or escalates with an ask writes the backlog with `schemaVersion` 9, which 0.19.0 and older report as unsupported: upgrade every copy of the plugin on the computer together (and on every other machine that edits the backlog) and restart every running editor. A check that failed in quiet hours is named in the tab and by `factory prs`, and on Telegram only counted. The ask's limits are in the review's prompt and in code, not in its result schema, because the CLI enforces a limit it is given and the run can then end with no result (measured on 2026-12-25, Claude Code 2.1.327). Not measured: a real review writing an ask, GitHub's drawing of the closed detail, the new Telegram texts on the real service. Nothing needs installing again.

```

Replace

```markdown
show it with `factory prs`. Push,
```

with

```markdown
show it with `factory prs` (its ask is written for the operator: give it as it is, and `--full` when they ask for more). Push,
```

- [ ] **Step 7: Look for a sentence this release made untrue.**

```bash
grep -n "is open and needs a look\|READY_REASONS\|BODY_0_18_1\|takes only .--json" README.md CLAUDE.md skills/new-product-backlog/SKILL.md | cut -c1-60
```

Expected: one line, `README.md`, in the notes of 0.18.1 ("Telegram says a failed check once"). Release notes say what was true then and stay.

- [ ] **Step 8: The three version fields.** They move together: `marketplace.json` is what an installed copy reads to see an update.

In `.claude-plugin/plugin.json`:

Replace

```json
  "version": "0.19.0",
```

with

```json
  "version": "0.20.0",
```

In `.claude-plugin/marketplace.json`:

Replace both

```json
"version": "0.19.0"
```

with

```json
"version": "0.20.0"
```

Then the check `CLAUDE.md` gives, and the CLI's own version (Task 6 moved it):

```bash
python3 -c '
import json
pv = json.load(open(".claude-plugin/plugin.json"))["version"]
m  = json.load(open(".claude-plugin/marketplace.json"))
assert pv == m["metadata"]["version"] == m["plugins"][0]["version"], "version fields out of sync"
print("all three in sync at", pv)'
grep -rn "0\.19\.0" .claude-plugin/
python3 skills/new-product-backlog/scripts/backlog.py --version
```

Expected: `all three in sync at 0.20.0`, nothing from the `grep`, `new-product-backlog 1.6`.

- [ ] **Step 9: Nothing private in the release.** Over everything this plan added:

```bash
{ git diff 97a3483 -- . ; } | grep '^+' | grep -nE '/Users/|/home/[a-z]|/private/|[A-Za-z0-9._-]+@[A-Za-z0-9-]+\.[a-z]{2,}' | grep -v 'noreply@anthropic.com\|example\.\|@example'
```

Expected: nothing. If a line shows, read it: a made-up path in a test that checks such a path is cut (`/Users/somebody/...`) is fine. A real home folder, a person's name, a person's address or a private repository's name is a fault: take it out and say so in your report.

- [ ] **Step 10: All four suites.** The Python suite takes about 13 minutes: run it in the background with its output in a file, wait for it to end, and read the result. No pipe to `tail` before a commit: a pipe hides a failing exit code.

```bash
node tests/editor_filters.test.mjs
node tests/editor_prompts.test.mjs
node tests/parse_feature_cell.test.mjs
LOG=$(mktemp); python3 -m unittest discover -s tests -p "*_test.py" > "$LOG" 2>&1; echo "exit $?"; tail -5 "$LOG"
```

Expected: `all assertions passed` three times, then `exit 0` and `OK`. Tests skipped for want of `sandbox-exec` or `ps` mean you ran inside a sandbox: say so, and do not mark the step done.

- [ ] **Step 11: Commit.** Two commits, by path: the walk, then the release.

```bash
git add -- tests/new_product_backlog_factory_isolation_test.py
git commit -m "test(factory): the isolation walk carries a review's ask to the pull request" -m "- the third walk's review writes an ask with a point about the instruction edit, one of
  its own and one that is not well-formed
- the row holds the two good ones, the event counts them, and the text gh is given opens
  with what changed" -m "Co-Authored-By: YOUR MODEL NAME <noreply@anthropic.com>" -- tests/new_product_backlog_factory_isolation_test.py
git add -- .claude-plugin/plugin.json .claude-plugin/marketplace.json README.md CLAUDE.md skills/new-product-backlog/SKILL.md docs/superpowers/specs/2026-12-25-factory-asks-design.md
git commit -m "feat(factory): a pull request opens with what a person needs to decide it (0.20.0)" -m "- the review writes a short ask in plain words; code keeps what is well-formed and adds a
  sentence for every concern it missed
- shown first on GitHub, in the tab, by factory prs and factory pr --open; the rest is one
  step away; Telegram says how many things there are to look at
- the first review that passes or escalates with an ask moves a project's backlog file to
  schema version 9: upgrade every copy of the plugin together and restart the editors" -m "Co-Authored-By: YOUR MODEL NAME <noreply@anthropic.com>" -- .claude-plugin/plugin.json .claude-plugin/marketplace.json README.md CLAUDE.md skills/new-product-backlog/SKILL.md docs/superpowers/specs/2026-12-25-factory-asks-design.md
git status --short
```

Expected of the last command: nothing of this plan's files is left.

- [ ] **Step 12: Hand over.** The controller pushes. Say in your report what is left for the maintainer, as the spec's "The trial" has it:

1. Upgrade every copy of the plugin on the computer (the installed plugin, and a clone a launchd job runs from) before the next review runs, and restart every running editor: the first ask moves the backlog file to schema version 9.
2. Read the asks of the next three real pull requests: is `changed` right, is anything under "Good to know" that deserved a look, is there a word they would not use? The `reviewed` event's `dropped` says how much was left out.
3. Look at one pull request on GitHub (the closed detail and the headings in it) and at one Telegram message.

---

## Settled while planning

These decide what the spec leaves open. They are copied into the spec's section of the
same name when the plan is committed.

1. **The ask is built for every pull request at merge**, the ones the factory will merge
   by itself included. Such a one has no `look` (if it had one it would not merge alone)
   and no `standing`.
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
6. **The review prompt's pin moves.** `T/fixtures/prompts_0_18_1/review.md` is deleted and
   `T/fixtures/prompts_notes/review.md` is written from this release's review prompt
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
    spec's. The message's key, when it is said and `READY_REASONS`' part in that are
    unchanged; only the text changes. `detail: minimal` texts are unchanged.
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
    line, with `BODY_CUT` as today, and the closing `</details>` and the last line are
    always written.
15. **The tab's detail** holds what the row shows today (the results, the reasons in
    today's words after "Why the factory does not merge this itself: ", every note
    line), inside one closed `details` element whose summary is the ask's detail line
    (or "Full detail"). The push, send-back and link controls stay outside it.
16. **`factory_asks` checks a plain line itself** (`_plain(text, most) -> bool`: a string,
    not empty after strip, no line break, no control or format character, no lone
    surrogate, within `most`), with the same answers as `stages.plain_line_problem` on
    the cases of a shared test in Task 4 (which may import both).
17. **`reviewed.ask` on a `changes`** is never stored, and core refuses none there (core
    does not tie `ask` to the verdict: a row can arrive with a pull).
18. **Nothing is said in an event but the two counts** (`points`, `dropped`). The ask's
    words are on the row.
