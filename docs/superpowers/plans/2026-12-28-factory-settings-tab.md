# Factory settings tab: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The factory's settings get a tab of their own: a proper control and a sentence of help for each one, a search, and a save that sends only what changed.

**Architecture:** One new module, `factory_settings.py`, owns the topics, the words and the controls, and has two functions: `shown(path)` and `apply(path, changes)`. Two routes call them. The page draws what it is sent. `factory_store.validate_config` stays the only judge of a value.

**Tech Stack:** Python 3 standard library, plain ES5-flavoured JavaScript in one HTML file, git.

**Spec:** `docs/superpowers/specs/2026-12-28-factory-settings-tab-design.md`, with its "Settled while planning" (1 to 8).

**Builds on:** 0.26.0. The release is 0.27.0. No command changes, so the command line's own version stays 1.11. No schema version is new.

## Global Constraints

- Work on `main` of a separate clone. The maintainer's checkout is live (two editors, two factory jobs, the Telegram reader) and gets the finished release and nothing before.
- Never `git add -A`, `git add .` or `git commit -a`. Commit by explicit path. Every message ends with `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`.
- No test starts a real `claude`, `launchctl` or `gh`, or reaches Telegram. A test that reads a machine-folder file sets `BACKLOG_FACTORY_MACHINE_DIR`.
- The settings file, its shape and its defaults do not change. `factory config` does not change.
- The page holds no setting's name, help or limit. All DOM through `h()`; never `innerHTML`.
- What an operator reads is in everyday words, with no word of `factory_asks.FACTORY_WORDS`. No em dash.
- `apply` takes no lock; the route takes `writing()` once around it. No git and nothing slow inside.
- Test first: write it, see it fail, write the code, see it pass.

## Files

| File | What changes |
|---|---|
| `skills/new-product-backlog/scripts/factory_settings.py` (new) | topics, words, controls, limits; `shown`, `apply` |
| `skills/new-product-backlog/scripts/server.py` | `GET` and `POST /api/factory/settings`; the old `PUT` refuses |
| `skills/new-product-backlog/templates/editor.html` | the tab, its helpers (`fs*`), the on/off button; the JSON panel goes |
| `tests/new_product_backlog_factory_settings_test.py` (new) | the module, and the page's helpers against it |
| `tests/new_product_backlog_server_test.py`, `tests/editor_prompts.test.mjs` | the routes; the helpers |
| `README.md`, `skills/new-product-backlog/SKILL.md`, `CLAUDE.md`, the three version fields | the release |

---

### Task 1: `factory_settings.py`

**Interfaces, produced:**
- A setting: `{"path": ["stages", "select", "perDay"], "label", "help", "control"}` and, by control: `number` (`min`, `max` or None, `whole`, `unit`, `prefix`, `scale`: the file's units in one shown), `switch` and `choice` (`options`: `[[value, words], ...]`), `text`, `time`, `zone`, `lines` (`add`, `placeholder`), `commands` (`limit`: a number's part), `windows` (`empty`), `pairs` (`options`, `limit`, `start`, `add`), `picks` (`from`: a path, `first`), `kinds`, `subjects`, `levels` (`rows`, `columns`). Also `more` (folded), `sub` (the run it belongs to), `wide`.
- A topic: `{"id", "name", "sum", "settings"}` and `mode` (a setting whose options are `[value, word, what it means]`), `follows` (a topic's id), `fold` (the fold's title).
- `GROUPS`: `[{"name", "path": bool, "topics": [...]}]`; `MASTER`: the on/off setting; `every() -> list` of `(topic id or None, setting)`.
- `shown(backlog_path) -> dict`: `file`, `config`, `defaults`, `groups` (with each topic's `note`), `master`, `subjects` (`[{"name", "title", "words", "paths"}]`, the built-in lists in force), `zones`, `install`, `problem` (None, or `{"text", "command"}` and then no other key but `file`).
- `apply(backlog_path, changes) -> bool`: whether anything was written. Raises `Moved` (`.keys`), `Refused` (`.problems`: `[{"key", "text"}]`, key None when it cannot be placed) or a plain `BacklogError`. A key is the path joined with dots.

- [ ] **Step 1: Failing tests.** Coverage (every leaf of `DEFAULT_CONFIG` but `version` under exactly one setting's path, every path real, a level's columns equal to a level's keys); limits (each number's lowest and highest value pass `validate_config`, one step beyond fails; every option passes); words (no `FACTORY_WORDS`, no em dash, each ends with a full stop, two settings of one topic with one label differ in `sub`, every built-in subject has a title); `shown` (defaults without a file; a broken file gives `problem` and the repair command; the bot's name and nothing else of the secret); `apply` (one, several, no change writes nothing, changed elsewhere, changed elsewhere to the same value, another setting changed elsewhere is kept, `version`, an unknown path, a path twice, a bad shape, `was: 1` against `true`, a refused value writes nothing and names its setting, a renamed kind with `auto`, without it refused, a built-in subject copied and given back).
- [ ] **Step 2: See them fail** (`python3 -m unittest tests.new_product_backlog_factory_settings_test`: no such module).
- [ ] **Step 3: The module.** `apply`: check the shape; `load_config`; compare each `was` strictly (`json.dumps` of both sides, whole floats as ints); set; `validate_config`; `save_config`.
- [ ] **Step 4: See them pass, with the modules test.** Commit.

### Task 2: The routes

**Consumes:** `shown`, `apply`, `Moved`, `Refused`.

**Interfaces, produced:** `GET /api/factory/settings` 200 `shown`. `POST` `{"changes": [...]}`: 200 `shown`; 409 `{"error", "keys", "settings": shown}`; 400 `{"error", "problems"}`. `PUT /api/factory/config`: 410 with a sentence that says to reload.

- [ ] **Step 1: Failing tests.** The old `PUT` tests move to the new route (saved, event, noted when the event cannot be written, a file that cannot be written, 400 writes nothing, the commit of the owned files only). New: 409 with the fresh settings; nothing noted when nothing changed; the answer is worked out after the lock; an unknown field in the body; cross-site refused for the new route; 410.
- [ ] **Step 2: See them fail. Step 3: Write the two methods. Step 4: Pass, commit.**

### Task 3: The page's helpers

**Interfaces, produced** (each between sentinels, self-contained):
- `fsNumber(limit, text)` -> `{"value"}` or `{"problem"}`; `fsNumberText(limit, value)` the field's text.
- `fsClean(control, value)`: lists without blank lines; `fsSame(a, b)`.
- `fsChanges(settings, config, draft, clean, same, at)` -> `[{"path", "was", "to"}]`; `fsAt(config, path)`.
- `fsProblem(setting, value, number)` -> text or "": a number typed badly is kept in the draft as the text typed.
- `fsSearch(groups, query)` -> `[{"id", "keys", "count"}]`.
- `fsRename(object, from, to)` -> a new object in the same order, or null; `fsSubjects(list, builtin, name, field, lines)` -> the new `oneWayDoors`; `fsValueText(setting, value)`.

- [ ] **Step 1: Failing tests** in `editor_prompts.test.mjs`, and in the settings test through `support.run_tab`: for every number setting, the page takes the lowest and the highest and refuses one step beyond, as `validate_config` does.
- [ ] **Step 2 to 4: fail, write, pass, commit** (with Task 4, since each helper must have a caller).

### Task 4: The tab

- [ ] **Step 1:** The tab button with its dot, `#view-settings`, `VIEWS`, `setView`, the focus listener, `beforeunload`.
- [ ] **Step 2:** The skeleton is drawn once per load: head, search and list (and the drop-down), pane, bar. A change of a value calls `fsSync()`, which redraws the list and the bar and updates the marks beside the controls, and never a control that is being typed in.
- [ ] **Step 3:** The controls, one function each. Search results with the same controls.
- [ ] **Step 4:** Save, conflict, refusal beside its field, the install command, Discard, the unreadable file, the editor that needs a restart.
- [ ] **Step 5:** The Factory tab's on/off button uses the new route. Remove `fxSettingsPanel`, `fxDraftAfterToggle`, `fxDraftAfterRemove`, `configDraft`, `.fx-config` and their tests.
- [ ] **Step 6:** Drive it in headless Chrome on a temporary project (spec, section 6, last point). Look at the pictures. Fix, commit.

### Task 5: Review and release

- [ ] An independent review of the diff against the spec; fix what holds.
- [ ] README, `SKILL.md`, `CLAUDE.md`, the three version fields to 0.27.0.
- [ ] All four suites, the Python files side by side. Commit, push.
- [ ] In the maintainer's checkout: `git pull --ff-only`, restart both editors, install the Telegram reader again, `factory doctor` for nibmate, and look at the tab there without saving anything.
