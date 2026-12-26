# Noticed work: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A build or a review hands over the defects and gaps it met and did not fix, and the launcher adds them to the backlog once the item has shipped.

**Architecture:** One new module, `factory_noticed.py`, owns the entries: their schema, what is kept, how they get onto the row, and the tick's step that adds items. The build and the review each call it once in `validate` and once in `next`. A new item carries `origin`, which selection, the groom and the merge gates read. No run gets a new tool or a way to the backlog.

**Tech Stack:** Python 3 standard library, plain ES5-flavoured JavaScript in one HTML file, git.

**Spec:** `docs/superpowers/specs/2026-12-26-factory-noticed-work-design.md`, with its "Settled while planning" (entries 1 to 12).

**Builds on:** 0.24.0. The release this plan makes is 0.25.0.

## Global Constraints

- Work on `main` of a separate clone. The maintainer's checkout is live: two factories, two editors and the Telegram reader run from it. It gets the finished release and nothing before.
- Never `git add -A`, `git add .` or `git commit -a`. Commit by explicit path. Every message ends with `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`.
- No test starts a real `claude`, `launchctl` or `gh`, or reaches Telegram. The guards of `CLAUDE.md` stay in place.
- Nothing in `noticed` ever fails a build or a review. No limit and no required field inside an entry in the result schemas.
- `next` runs inside `core.write_lock`: no git there. The tick's step takes the lock once, itself.
- Limits, exact: 3 entries from a run, 6 on a row, `perItem` 3 (1 to 6), `openMax` 15 (1 to 100); name 120, problem 400, seen 300, whyNot 300 characters; 1 to 3 files.
- Schema version 13 exactly when an item has `origin` or a factory object has `noticed`. An older file keeps its version.
- With `stages.build.noticed.mode` `off`, or build `off`: the prompts are those of 0.24.0, nothing is kept, nothing is added.
- GitHub's text holds a count and no word of an entry.
- What an operator reads is in everyday words, with no word of `factory_asks.FACTORY_WORDS`. No em dash in a document or a message.
- Test first: write it, see it fail, write the code, see it pass.

## Files

`S/` is `skills/new-product-backlog/scripts/`, `T/` is `tests/new_product_backlog_factory_`, `E` is `skills/new-product-backlog/templates/editor.html`.

| File | What changes |
|---|---|
| `S/core.py`, `skills/new-product-backlog/schema/product-backlog.schema.json` | `origin`, `noticed`, version 13, `add_item(origin=)`, `PR_REASONS` gains `noticed` |
| `S/factory_store.py` | `stages.build.noticed`, `noticed_on(cfg)`, `noticed_limits(cfg)` |
| `S/factory_noticed.py` (new) | everything about the entries |
| `S/factory_prompts/noticed.md` (new), `build.md`, `build_full.md`, `review.md`, `build_agents/*.md` | the text, and the line `{noticed}` |
| `S/factory_stages.py` | `filled(name, mode, noticed=False)`; the groom drops |
| `S/factory_build.py`, `S/factory_review.py` | schema, input, validate, next |
| `S/factory.py` | the tick's step; `status` key `noticed` |
| `S/factory_intake.py` | the order of selection; a split passes `origin` on |
| `S/factory_merge.py`, `S/factory_asks.py`, `S/factory_note.py`, `S/factory_notify.py`, `S/backlog.py`, `E` | the gate, the words, the digest, the command line, the page |
| `T/noticed_test.py` (new), and the module tests beside each change | |

---

### Task 1: The row and the settings

**Files:** Modify `S/core.py`, the JSON schema, `S/factory_store.py`. Test: `T/noticed_test.py`, `T/row_test.py`, `T/store_test.py`, `tests/new_product_backlog_schema_test.py`.

**Interfaces, produced:**
- `core.NOTICED_SCHEMA_VERSION = 13`; `core.NOTICED_KINDS = ("defect", "gap")`; `core.NOTICED_FROM = ("build", "review")`; `core.NOTICED_SKIPPED = ("repeat", "per-item", "open-limit", "refused")`; `core.NOTICED_MAX = 6`, `NOTICED_RUN_MAX = 3`, `NOTICED_NAME_MAX = 120`, `NOTICED_PROBLEM_MAX = 400`, `NOTICED_SEEN_MAX = 300`, `NOTICED_WHY_NOT_MAX = 300`, `NOTICED_WHERE_MAX = 3`.
- `core.add_item(..., origin: dict | None = None)`: raises the file to version 13 when given.
- `store.noticed_on(cfg) -> bool`: build is not off and `noticed.mode` is `on`; False for what it cannot read.
- `store.noticed_limits(cfg) -> (perItem, openMax)`.

- [ ] **Step 1: Write the failing tests.** An item with `origin` is refused at version 12 and accepted at 13; so is a row with `noticed`; each missing, unknown or over-long part of either is refused by name; `add_item` with an origin on a version 1 file moves it to 13 and without one leaves it; `edit_item` keeps `origin`; a config without the block loads with `{"mode": "on", "perItem": 3, "openMax": 15}`; each bad value is refused.

```python
def test_only_an_origin_moves_the_file(self):
    data = {"schemaVersion": 1, "items": []}
    core.add_item(data, name="mine")
    self.assertEqual(data["schemaVersion"], 1)
    core.add_item(data, name="found", origin=ORIGIN)
    self.assertEqual(data["schemaVersion"], 13)
    core.edit_item(data, "BL-002", name="renamed", priority="high")
    self.assertEqual(data["items"][1]["origin"], ORIGIN)
    self.assertEqual(core.validate(data), [])
```

- [ ] **Step 2:** `python3 -m unittest discover -s tests -p "new_product_backlog_factory_noticed_test.py"`. Expected: errors on `origin`.
- [ ] **Step 3: Write the code.** `OPTIONAL_ITEM_KEYS = ("origin", "factory")`; a tuple of its own for the record, `NOTICED_RECORD_KEYS = ("noticed",)`, joined into `FACTORY_RECORD_KEYS`; `_needs_version_13(item)` asked of the item, not of its factory object; in `validate` one more slice check; in `set_factory` one more rung on top.
- [ ] **Step 4:** Run the four modules. Expected: pass.
- [ ] **Step 5:** Commit `feat(backlog): an item can say that the factory proposed it`.

### Task 2: What a run hands over

**Files:** Create `S/factory_noticed.py`, `S/factory_prompts/noticed.md`. Modify the seven prompts, `S/factory_stages.py`, `S/factory_build.py`, `S/factory_review.py`. Test: `T/noticed_test.py`, `T/build_test.py`, `T/review_test.py`.

**Interfaces:**
- Consumes: Task 1's constants, `store.noticed_on`.
- Produces: `noticed.SCHEMA`; `noticed.schema(whole, cfg)` (the result schema, without the field when off); `noticed.others(item, data) -> [{"id", "name", "status"}]`; `noticed.kept(raw, there, names) -> (entries, dropped)` with `there(path) -> bool`; `noticed.look(result, ctx, root, commit)` (writes `noticed.json`, never raises); `noticed.onto(item, answer, ctx, who) -> answer`; `noticed.pending(item) -> [entry]`; `noticed.name_key(text) -> str`; `stages.filled(name, mode, noticed=False)`.

- [ ] **Step 1: Write the failing tests.** `kept`: each part missing, too long, two lines, a control character, a brief marker, a kind that is unknown, a file that is not there (the others stay), no file left, a fourth entry, defects first, a repeat by another case and spacing, a repeat of a discarded item but not of a shipped one, and `None`, a text, a number and a list of numbers in place of the list. `onto`: keeps what the row holds, at most six, drops on a row that is nearly full, says `noticed` with both counts, adds nothing when both are 0. A build and a review whose `noticed` is rubbish pass `validate`. A blocked build's entries are kept. A second build after a send-back keeps the first one's. With the switch off the prompts equal `filled(name, mode)` of 0.24.0 and the schema has no such field.
- [ ] **Step 2:** Run them. Expected: no module `factory_noticed`.
- [ ] **Step 3: Write the code.** The heart of it:

```python
def onto(item, answer, ctx, who):
    entries, dropped = _found(ctx)
    held = list(_entries(item))
    known = {name_key(e["name"]) for e in held}
    fresh = [dict(e, **{"from": who, "run": ctx["run"]}) for e in entries
             if name_key(e["name"]) not in known]
    dropped += len(entries) - len(fresh)
    room = max(0, core.NOTICED_MAX - len(held))
    dropped += len(fresh[room:])
    fresh = fresh[:room]
    ...
```

  `onto` measures the row as it will be stored (the row's object with the answer's keys, a `None` taking a key away) and drops from the end until 4 KiB stay free.
- [ ] **Step 4:** Run the modules. Expected: pass.
- [ ] **Step 5:** Commit `feat(factory): a build and a review say what they came across`.

### Task 3: The tick adds the items

**Files:** Modify `S/factory_noticed.py`, `S/factory.py`. Test: `T/noticed_test.py`, `T/tick_test.py`.

**Interfaces, produced:** `noticed.settle(backlog_path, cfg, now) -> {"events": [[type, fields]], "line": str | None}`; `noticed.origin(item_id, entry, name, description, now) -> dict`; `noticed.text_hash(name, description) -> str`; `noticed.open_count(data) -> int`; events `noticed-added` `{"item", "from", "kind", "name"}` and `noticed-skipped` `{"item", "count", "why": {reason: n}}`.

- [ ] **Step 1: Write the failing tests.** A shipped item at `done` with two entries: two new items, `medium` for the defect and `low` for the gap, `origin` right, `core.validate` clean, the entries marked, one save. A second call does nothing. `perItem`, `openMax`, a repeat of an item added meanwhile, an entry `add_item` refuses. A row that no longer takes the marks loses its `noticed` record and the items are still added once. A save that fails leaves the file as it was. Not at `done`, not shipped, parked, switched off: nothing. Through a tick: an item marked shipped by hand has its items after one tick, with one commit.
- [ ] **Step 2:** Run them. Expected: no `settle`.
- [ ] **Step 3: Write the code,** and call it in `factory._admit` after the merge step's commit.
- [ ] **Step 4:** Run the modules. Expected: pass.
- [ ] **Step 5:** Commit `feat(factory): what was noticed goes onto the backlog when its item ships`.

### Task 4: What such an item may do

**Files:** Modify `S/factory_intake.py`, `S/factory_stages.py`, `S/factory_merge.py`, `S/factory_note.py`. Test: `T/intake_test.py`, `T/stages_test.py`, `T/merge_test.py`, `T/note_test.py`.

**Interfaces, produced:** `noticed.proposed(item) -> bool` (its `origin` names the factory); `noticed.untouched(item) -> bool`; event `noticed-dropped` `{"item", "name", "verdict", "duplicateOf"?}`; reason `noticed` in `core.PR_REASONS`.

- [ ] **Step 1: Write the failing tests.** Selection takes the operator's `medium` before an older `medium` with `origin`, and a `high` with `origin` before both. A groom's `retire` and `merge` in mode `on` on an untouched item: discarded, with the summary in the notes, no card. A card, as before, for each of: mode `report`, a changed text, a dependent, no `origin`, a split. A split's parts have the origin with their own hash; a merge's target has none. The gate: every other gate passed, merge on, and `noticed` is the only reason; it stays after an Accept with `hands-off`. The weekly note counts nothing for it.
- [ ] **Step 2:** Run them. Expected: failures, no errors.
- [ ] **Step 3: Write the code.**

```python
def _order(item) -> tuple:
    return (core.PRIORITIES.index(item["priority"]), noticed.proposed(item),
            int(core.ID_RE.match(item["id"]).group(1)))
```

- [ ] **Step 4:** Run the modules. Expected: pass.
- [ ] **Step 5:** Commit `feat(factory): an item the factory proposed is the operator's to merge`.

### Task 5: What the operator sees

**Files:** Modify `S/factory_asks.py`, `S/factory_merge.py`, `S/factory_notify.py`, `S/factory.py`, `S/backlog.py`, `E`. Test: `T/asks_test.py`, `T/merge_test.py`, `T/notify_test.py`, `T/cli_test.py`, `tests/editor_prompts.test.mjs`.

**Every sentence, in `asks.NOTICED`:**

| Key | Where | Sentence |
|---|---|---|
| `after` | Under "After merging", one | The factory noticed 1 other thing along the way. It goes onto the backlog, as far as the factory's limit allows. |
| `after, several` | The same, more | The factory noticed {n} other things along the way. They go onto the backlog, as far as the factory's limit allows. |
| `own` | A point under "Good to know", title | The factory proposed this work itself. |
| `own, text` | Its text | It came up while {item} was being built. If you do not want it, close the pull request. |
| `open` | `factory status` and the Factory tab | {n} open items were proposed by the factory. |
| `full` | The same, at the limit | {n} open items were proposed by the factory. It adds no more until some of them are done. |
| `from build`, `from review` | The Backlog tab | Noticed by the factory while building {item} / while reviewing {item} |
| `added` | Digest | {id} added: {name} (noticed in {item}). |
| `dropped` | Digest | {id} dropped: {name}. It was not worth doing. / It repeats {other}. |

- [ ] **Step 1: Write the failing tests.** The two texts under "After merging"; the detail section "Noticed along the way" in `detailSections`, with "not added" on what is over `perItem`; GitHub's body with a marker word in every part of an entry holds none of them; the digest at `full` and `minimal`; `status["noticed"]`; the page's `fxAskLines` equal to `asks.lines` with the new count.
- [ ] **Step 2:** Run them. Expected: failures.
- [ ] **Step 3: Write the code.** The section is made in `detail_sections` alone and not in `_recorded`, which GitHub's text reads. `_ask` takes the count out of the detail's summary for GitHub.
- [ ] **Step 4:** Run the modules, then look at the page in headless Chrome on a temporary project: the item's line in the Backlog tab with its link, the status line, the pull request's detail.
- [ ] **Step 5:** Commit `feat(factory): the operator sees what was noticed and what came of it`.

### Task 6: One walk through all of it

**Files:** Test: `T/isolation_test.py`.

- [ ] **Step 1:** A walk with fake runs and another session's files in the tree: a build and a review notice one thing each, the item merges, both are added; the first groom retires one and it leaves without a card; the other is built and waits for the operator with merge mode on. After each step: the other session's files are as they were, every committed path is owned, no pushed branch, pull request or event but `noticed-added` and `noticed-dropped` holds a word of an entry.
- [ ] **Step 2:** Run it. Expected: pass; then break the gate by hand and see it fail.
- [ ] **Step 3:** Commit `test(factory): a walk from something noticed to a pull request`.

### Task 7: Documents and release 0.25.0

**Files:** `CLAUDE.md`, `README.md`, `skills/new-product-backlog/SKILL.md`, the front-half and umbrella specs (a pointer each), `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`.

- [ ] **Step 1:** Write the section "Noticed work" in `CLAUDE.md` and the user's text in the other two.
- [ ] **Step 2:** Bump the three version fields to `0.25.0` and run the check of `CLAUDE.md`.
- [ ] **Step 3:** A review of the whole change by fresh readers; fix what holds, and write it into the spec's "Settled while building".
- [ ] **Step 4:** All four suites. Expected: pass.
- [ ] **Step 5:** Commit `release: 0.25.0, what a build noticed goes onto the backlog`, push, then the release steps on this computer: both editors restarted, the Telegram reader installed again, doctor clean for nibmate.
