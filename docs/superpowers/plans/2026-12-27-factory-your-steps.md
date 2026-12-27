# Your steps: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An item can hold steps only the operator can do. The factory waits for those that come before a build, keeps those left after merging on a list, and each has a button that copies a prompt to be walked through it.

**Architecture:** One new module, `factory_steps.py`, owns the steps: what an entry is, adding and closing, which count now, and the tick's step. The steps are a key of the item (`yourSteps`), so they work without a factory. A build is held in one place, where the tick chooses an item: an item at `build` with an open step before it is not run. The page writes the prompt with one pure helper.

**Tech Stack:** Python 3 standard library, plain ES5-flavoured JavaScript in one HTML file, git.

**Spec:** `docs/superpowers/specs/2026-12-27-factory-your-steps-design.md`, with its "Settled while planning" (entries 1 to 14).

**Builds on:** 0.25.0. The release this plan makes is 0.26.0, and the command line's own version becomes 1.11.

## Global Constraints

- Work on `main` of a separate clone. The maintainer's checkout is live and gets the finished release and nothing before.
- Never `git add -A`, `git add .` or `git commit -a`. Commit by explicit path. Every message ends with `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`.
- No test starts a real `claude`, `launchctl` or `gh`, or reaches Telegram.
- A bad entry in a groom's `yourSteps` never fails the run. No limit and no required field inside an entry in the result schema.
- `next` and `finish` run inside `core.write_lock`: no git there, no second lock.
- Limits, exact: 10 steps on an item, 1 of them `all`; from a groom 3 before and 3 after, or 1 `all`; text 200, why 200, note 500 characters.
- Schema version 14 exactly when an item has `yourSteps`. An older file keeps its version.
- With `stages.groom.yourSteps` `off` every prompt and result schema is that of 0.25.0, and the factory adds no step. Steps that are there still hold.
- No run, deadline or Telegram button closes a step. No step's text in a commit message or an event. On Telegram it is sent at full detail only.
- What an operator reads is in everyday words, with no word of `factory_asks.FACTORY_WORDS`. No em dash.
- Test first: write it, see it fail, write the code, see it pass.

## Files

`S/` is `skills/new-product-backlog/scripts/`, `T/` is `tests/new_product_backlog_factory_`, `E` is `skills/new-product-backlog/templates/editor.html`.

| File | What changes |
|---|---|
| `S/core.py`, `skills/new-product-backlog/schema/product-backlog.schema.json` | `yourSteps`, version 14, `add_item(your_steps=)`, `edit_item(your_steps=)` |
| `S/factory_steps.py` (new) | everything about the steps |
| `S/factory_store.py` | `stages.groom.yourSteps`, `steps_on(cfg)` |
| `S/factory_prompts/your_steps.md` (new), `groom.md`, `triage.md`, `questions.md`, `screen.md`, `wireframe.md`, `build.md`, `build_full.md`, `review.md` | the text, and the line `{your steps}` |
| `S/factory_stages.py` | the groom's field, `groom_edits`, filling the prompts |
| `S/factory_triage.py`, `S/factory_questions.py`, `S/factory_wireframe.py`, `S/factory_build.py`, `S/factory_review.py` | the steps in each run's input |
| `S/factory.py` | the tick's step, the held build, `status` key `steps` |
| `S/factory_intake.py` | selection, the two counts, Accept, split and merge |
| `S/factory_asks.py`, `S/factory_notify.py`, `S/backlog.py`, `S/server.py`, `E` | words, Telegram, commands, route, page |
| `templates/backlog-helpers/.claude/skills/add-to-backlog/SKILL.md` | asks for steps |
| `T/steps_test.py` (new), and the module tests beside each change | |

---

### Task 1: The record and the setting

**Files:** Modify `S/core.py`, the JSON schema, `S/factory_store.py`. Test: `T/steps_test.py`, `T/store_test.py`, `tests/new_product_backlog_schema_test.py`.

**Interfaces, produced:**
- `core.STEPS_SCHEMA_VERSION = 14`; `core.STEP_WHEN = ("before", "after", "all")`; `core.STEP_BY = ("operator", "groom", "review", "build")`; `core.STEP_HOW = ("done", "not-needed")`; `core.STEPS_MAX = 10`, `STEP_TEXT_MAX = 200`, `STEP_WHY_MAX = 200`.
- `core.add_item(..., your_steps=None)`, `core.edit_item(..., your_steps=UNSET)`: the whole list; each raises the file to version 14 when given.
- `store.steps_on(cfg) -> bool`: True where the setting is missing.

- [ ] **Step 1: Write the failing tests.** Each part missing, unknown, too long, not plain; a second `all`; an eleventh step; two steps with one id; `closed` with a wrong `how`; version 13 refused and 14 accepted; `edit_item` for another field keeps the steps and the version of a file without them.

```python
def test_only_steps_move_the_file(self):
    data = {"schemaVersion": 1, "items": []}
    core.add_item(data, name="plain")
    self.assertEqual(data["schemaVersion"], 1)
    core.edit_item(data, "BL-001", your_steps=[STEP])
    self.assertEqual(data["schemaVersion"], 14)
    self.assertEqual(core.validate(data), [])
```

- [ ] **Step 2:** `python3 -m unittest discover -s tests -p "new_product_backlog_factory_steps_test.py"`. Expected: errors on `your_steps`.
- [ ] **Step 3: Write the code.** `OPTIONAL_ITEM_KEYS = ("origin", "yourSteps", "factory")`; `_validate_steps`; `_needs_version_14(item)`.
- [ ] **Step 4:** Run the modules. Expected: pass.
- [ ] **Step 5:** Commit `feat(backlog): an item can hold steps only the operator can do`.

### Task 2: The steps themselves

**Files:** Create `S/factory_steps.py`. Test: `T/steps_test.py`.

**Interfaces, produced** (each takes the item in any shape and never raises, but for `add` and `close`):
- `on_item(item) -> [step]`; `open_steps(item) -> [step]` (none on a discarded item, `after` only on a shipped one); `due(item) -> [step]` (what can be done now); `before(item) -> [step]` (open ones that hold the build); `whole(item) -> step | None` (the open `all`); `holds(item) -> bool` (`before` or `whole`); `held(item) -> bool` (at `build`, open, with a `before`).
- `text_key(text) -> str`; `made(item, when, text, why, by, now) -> [step]` (the new list, or the same when the text is there already).
- `kept(raw, item) -> (entries, dropped)`: a groom's field.
- `given(item) -> [{"when", "text", "why"?, "state", "note"?}]`: what a run is told.
- `add(path, item_id, when, text, why, now, via) -> {"item", "step", "summary", "line", "events"}`; `close(path, item_id, number, how, note, now, via, text=None)` likewise. Both refuse with `core.BacklogError` or `intake.Changed`. The caller holds `core.write_lock`.
- `settle(path, cfg, now) -> {"events", "lines"}`: the tick's step.
- `listed(data) -> {"due", "groups": [{"key", "title", "steps"}]}`: the list for the tab and the command line.

- [ ] **Step 1: Write the failing tests** for each of them, `settle` in Task 4.
- [ ] **Step 2:** Run. Expected: no module `factory_steps`.
- [ ] **Step 3: Write the code.** The rule everything else reads:

```python
def open_steps(item):
    status = item.get("status") if isinstance(item, dict) else None
    if status == "discarded":
        return []
    return [s for s in on_item(item) if "closed" not in s
            and (s["when"] == "after" or status != "shipped")]
```

- [ ] **Step 4:** Run. Expected: pass.
- [ ] **Step 5:** Commit `feat(factory): adding, closing and counting the operator's steps`.

### Task 3: The groom finds them, the runs are told of them

**Files:** Modify the prompts, `S/factory_stages.py`, the five stage modules, `S/factory_intake.py` (Accept), `S/factory_asks.py` (the card). Test: `T/stages_test.py`, `T/intake_test.py`, `T/asks_test.py`, and each stage's own.

**Interfaces, produced:** `stages.steps_filled(name, text, cfg)` puts the sections of `your_steps.md` at each line `{your steps}`, or takes the line out; `groom_edits` reads `changes["steps"]`; the groom record's `pending["steps"]` in mode `report`; input key `yourSteps`, only when the item has steps.

- [ ] **Step 1: Write the failing tests.** Mode `on` writes the steps, `report` keeps them for the card and Accept writes them; rubbish of any shape is dropped and counted, and the run stands; a closed step's text is not added again; an `all` that was closed does not come back; a verdict that ends the item keeps none; with the switch off the prompts equal those of 0.25.0 and the schema has no such field; an item without steps gives every run the input of 0.25.0.
- [ ] **Step 2:** Run. Expected: failures.
- [ ] **Step 3: Write the code.**
- [ ] **Step 4:** Run the modules. Expected: pass.
- [ ] **Step 5:** Commit `feat(factory): the groom names what only the operator can do`.

### Task 4: The factory waits, and remembers

**Files:** Modify `S/factory.py`, `S/factory_intake.py`, `S/factory_steps.py`. Test: `T/steps_test.py`, `T/tick_test.py`, `T/intake_test.py`.

**Interfaces, produced:** `factory._next_item` leaves out `steps.held(item)`; `intake.candidates` leaves out `steps.holds(item)`; `waiting` and `in_flight` leave out `steps.held(item)`; events `step-added` `{"item", "step", "when", "from"}`, `step-closed` `{"item", "step", "how", "via"}`, `yours` `{"item"}`.

- [ ] **Step 1: Write the failing tests.** By every way to `build` (triage, screen, Continue, an approved drawing, a reused groom, `set-stage`, a row edited by hand) no run starts while the step is open, and one starts after it is closed; the counts leave it out; an `all` takes the item out once, with its groom remembered; a review's lines become steps once, for a merge by the factory, by the operator, a hand-made "shipped", an old row, and an item opened and shipped again; ten steps are never exceeded; nothing is written when there is nothing to add.
- [ ] **Step 2:** Run. Expected: failures.
- [ ] **Step 3: Write the code,** and call `settle` in `factory._admit` right after the noticed work.
- [ ] **Step 4:** Run the modules. Expected: pass.
- [ ] **Step 5:** Commit `feat(factory): no build starts before the operator's step is done`.

### Task 5: Commands, Telegram and the pull request

**Files:** Modify `S/backlog.py`, `S/factory_asks.py`, `S/factory_notify.py`, `S/factory.py` (`status`), the `add-to-backlog` template. Test: `T/cli_test.py`, `T/notify_test.py`, `T/asks_test.py`, `T/merge_test.py`, `tests/new_product_backlog_cli_test.py`, `tests/backlog_helpers_templates_test.py`.

**Interfaces, produced:** `backlog.py step`, `backlog.py steps`, `add --before/--after/--mine`; `status()["steps"]` (`listed`); alert key `step:<item>:<id>`; `asks.STEPS` (every sentence).

- [ ] **Step 1: Write the failing tests.** The commands on a project without a factory; a step's text on Telegram at full detail only; one message for each held step, none for an item that is not in the factory; the digest's count and three names; no text in an event or a commit line; the pull request's "After merging" with the item's own steps.
- [ ] **Step 2 to 4:** Run, write, run.
- [ ] **Step 5:** Commit `feat(factory): the operator's steps on the command line and on Telegram`.

### Task 6: The page

**Files:** Modify `S/server.py`, `E`. Test: `tests/new_product_backlog_server_test.py`, `tests/editor_filters.test.mjs`, `tests/editor_prompts.test.mjs`, `T/asks_test.py` (node ties).

**Interfaces, produced:** `POST /api/step` (`{"id", "do": "add" | "done" | "not-needed", ...}`, answers `{"backlog", "summary"}`, 409 for a step that is not the one shown); in the page `stepsView(item)` (the mark, the rows and their buttons) and `stepPrompt(itemId, step, status)`, both between sentinels; `applyFilters` option `needsYou`.

- [ ] **Step 1: Write the failing tests.** The mark for each case; the filter shows a shipped item with a step left whatever the status chips say; the prompt for each kind of step, equal to the spec's text; quotation marks, line breaks and an instruction in a step stay inside one quoted line; no button for a step that is not due.
- [ ] **Step 2 to 4:** Run, write, run.
- [ ] **Step 5:** Commit `feat(editor): your steps, with a prompt that walks you through each`.

### Task 7: The whole way, and the release

- [ ] Isolation walk: a groom that finds one step before and one after, the wait, the tick with a note that reaches the build, the merge, and "Shipped, 1 step left for you".
- [ ] The page in headless Chrome on a temporary project, at 1280 and 400 pixels, with hostile text.
- [ ] An independent review of the finished code; fix what it finds.
- [ ] Mutations: take out each guard in turn (the held build, the selection, the closed `all`, the text on Telegram, the switch) and see a test fail.
- [ ] README, `SKILL.md`, `CLAUDE.md`, the spec's "Settled while building", the umbrella and front-half specs; three version fields to 0.26.0, `__version__` 1.11.
- [ ] All four suites; fast-forward the live checkout; push; restart both editors; reinstall the Telegram reader; doctor.
- [ ] Read nibmate's open items once and give the maintainer one list of marks to approve. Add nothing without their word.
