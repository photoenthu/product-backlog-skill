# The Factory's Decisions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An item routed `needs-decisions` gets its design questions listed and screened by two model runs, only what must reach the operator is asked (in a Decisions tab, the CLI and optionally Telegram), every answer is kept as a precedent, and reversible decisions can settle by precedent or at a deadline.

**Architecture:** Code sequences and a model judges, as in 0.15.0. Two new read-only, structured stages (`questions`, then `screen`) produce entries and verdicts; code alone turns them into decision records, applies the cap, the one-way-door rule and every citation check, settles what may be settled, and writes the answers into the item's brief. Telegram is a thin client over the standard library with one reader per computer and level-triggered sending from the tick; the backlog is the record, never Telegram.

**Tech Stack:** Python 3 standard library only (`urllib` for Telegram); `editor.html` in its ES5-flavoured style; `node` for the `.mjs` suites. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-17-factory-decisions-design.md`, with its section "Settled while planning". It is the authority on behaviour. Where this plan and the spec differ, stop and ask.

**Interface digest for implementers:** `.superpowers/sdd/sp4-interfaces.md` describes the code as it stood at `f1f25c9` (0.15.0), with file and line references. Read the sections your task names, and section 18 ("Surprises"), before you read the code.

## Global Constraints

- Work directly on `main`. No branches, no PRs. Never push; the coordinator pushes.
- Never `git stash`. Never `git add -A`, `git add .` or `commit -a`: add the files you changed by path.
- Never touch the untracked `reports/` and `research_notes/` folders.
- No test and no command may start a real `claude`, call the real `launchctl`, reach `api.telegram.org`, or touch `~/.claude/product-backlog-factory`, `~/Library/LaunchAgents`, or ports 8770 and 8780. Every test module that imports the factory sets `BACKLOG_FACTORY_NO_REAL_RUNS` before the import. Every test that ticks, reads the stop switch, or touches a machine-folder file sets `BACKLOG_FACTORY_MACHINE_DIR` to a temporary directory.
- A model is started in exactly one place, `factory_runner.run`, with exactly two callers. Add no third. A Telegram call is not a model call and stays out of the ledger.
- Python is the only writer of `product-backlog.json`. Row writes go through `core.set_factory` and `core.edit_item` inside `core.write_lock`, taken once, outermost. Functions in `factory_decisions.py` take no lock themselves; the CLI, the server, the reader and the tick each take it exactly once around a call.
- Commits by the launcher, the CLI and the reader are by explicit owned path through `factory._commit`; never a push.
- A run's result is judged, never trusted. A handler is foreign code: whatever it raises is an ordinary failed attempt.
- Code builds every decision from the first run's text. Nothing the screen run wrote is stored except its verdicts, a source and a `reason` used only for the event. Nothing received from Telegram is ever given to a model.
- A one-way-door decision is never settled by a default, a precedent or Telegram, in any mode. Code may make a decision irreversible; it never makes one reversible that a model or the door check called irreversible.
- The Telegram token is read from and written to `telegram.json` in the machine folder only (mode 0600). It is never printed, never put in an event, an exception message, a log line or an environment variable. Every error text that could carry a URL is scrubbed of the token before it leaves the client.
- A bookkeeping failure never changes a run's outcome, and a Telegram failure never changes anything but an event: catch `OSError` and the client's error at the call site, write an event when the reason changes, or print to stderr.
- Refusals, skips and send failures are logged when the reason changes, not once per tick. A tick that did nothing prints nothing.
- Stage model names are bare aliases: `fable`, `opus`, `sonnet`, `haiku`. `questions` and `screen` default to `opus`.
- Exact names. Modes: `off`, `report`, `on`. Stages added: `screen` (after `questions`). Entry kinds: `open`, `assumption`, `answered`. Screen verdicts: `ask`, `assume`, `answered`, `drop`. Source kinds: `file`, `commit`, `item`, `precedent`. Option keys: `a`, `b`, `c`, `d`, in that order. Decision ids: `Q1` to `Q12`. Precedent ids: `D-001` upward, never reused. `answer.by`: `operator`, `default`, `precedent`. `answer.via`: `tab`, `cli`, `telegram`. `notify.telegram`: `off`, `on`. `notify.detail`: `full`, `minimal`.
- Limits. Entries: at most 12. `ask` verdicts: more than 5 is "too vague". Question 160 characters; option label 60; option `leadsTo` 160; context (`why`) 400; an answered entry's `answer` 400; a screen `reason` 200; a written answer 1,000; a note 500. Every one of these texts is a single line and contains no code fence (three backquotes).
- Front-half runs: `tools` is `"Read,Grep,Glob"`, `noSkills` is true, the result is `structured_output`, and backlog text reaches the run only inside `input.json`. Build specs with `stage_spec`.
- Code never executes text a model wrote. Git is called with argument lists, `--end-of-options` and a time limit; a model's path is checked for existence inside the repository, never opened.
- `editor.html`: build DOM with `h()`, never `innerHTML` with data; `function () {}`, not arrows; two-space indent; a pure helper sits between `// <name>` and `// </name>` and references nothing outside them.
- Docs, comments, prompts and Telegram texts: short plain sentences, no em dashes.
- TDD: write the failing test, see it fail, write the code, see it pass. Run all four suites before each commit and read the result (never pipe a test run into `tail` before a commit):
  `node tests/editor_filters.test.mjs && node tests/editor_prompts.test.mjs && node tests/parse_feature_cell.test.mjs && python3 -m unittest discover -s tests -p "*_test.py"`
- End every commit message with `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>` (use your own model's name if you are not that model).
- Versions change only in Task 12.

## Vocabulary

- **Entry:** one design question from the `questions` run, of kind `open`, `assumption` or `answered`.
- **Verdict:** the `screen` run's judgment on one entry.
- **Decision:** a record on the row in `factory.decisions`, built by code from an entry; open until it has an `answer`.
- **Assumption:** a record in `factory.assumptions`: a question the factory answered itself, with a source or without.
- **Precedent:** an operator's answer kept in `docs/backlog/factory/precedents.json`; in force until retired.
- **Settle:** give a decision its `answer`. By the operator, by a precedent or by the deadline.
- **Ready to leave:** an item at `decide` with no `review` record, no open decision, and either mode `on` or a `confirmedAt`.
- **Project key:** the first eight hex characters of the sha1 of the resolved backlog path (the suffix of the launchd label).
- **Reader:** the one process on the computer that calls Telegram's `getUpdates` (the launchd job, or a tick when the job is not running).

## File map

| File | Responsibility |
|---|---|
| `skills/new-product-backlog/scripts/core.py`, `schema/product-backlog.schema.json` | Stage `screen`; record keys `questions`, `decisions`, `assumptions`, `confirmedAt`, `tooVague`; schema version 4 |
| `skills/new-product-backlog/scripts/factory_store.py` | Config `stages.questions`, `stages.screen`, `decisions`, `notify`; state `notified`, `dueNoted`; `machine_dir`, `project_key`; the stop switch reads the machine's stop file |
| `skills/new-product-backlog/scripts/factory_precedents.py` (new) | The committed precedents file: load, add, retire |
| `skills/new-product-backlog/scripts/factory_questions.py` (new) | The `questions` and `screen` handlers: schemas, inputs, validators, `next` |
| `skills/new-product-backlog/scripts/factory_decisions.py` (new) | Pure rules (entries and verdicts to decisions, the cap, the door rule, settling, leaving `decide`, the brief's sections, the shares) and the operator's actions |
| `skills/new-product-backlog/scripts/factory_prompts/{questions,screen}.md` (new) | The two prompts |
| `skills/new-product-backlog/scripts/factory_telegram.py` (new) | The secret, the client and its guard, the reader's state and lock, button data, handling an update, the poll loop, set-up and the live test |
| `skills/new-product-backlog/scripts/factory_notify.py` (new) | What should have been said against what was said; message texts; quiet hours; the digest; the tick's send step |
| `skills/new-product-backlog/scripts/factory.py` | `events` in a handler's answer; the decisions step; the Telegram read and send steps; `status()` keys; `resume` and the machine stop |
| `skills/new-product-backlog/scripts/factory_stages.py`, `factory_intake.py` | Registering the new module; a re-groom clears the decision records; the brief's sections; the shares fix; Accept refuses a too-vague card |
| `skills/new-product-backlog/scripts/backlog.py`, `server.py`, `factory_install.py` | CLI `factory decisions | decide | precedents | telegram`; the decide and retire routes; the reader's launchd job; doctor lines |
| `skills/new-product-backlog/templates/editor.html` | The Decisions tab; the Factory tab's count, Ready rows and parked links |
| `tests/fake_telegram.py` (new, not a test module) | A local fake of the Bot API for tests |
| `tests/new_product_backlog_factory_{precedents,questions,decisions,telegram,notify}_test.py` (new) | The new modules |
| Existing suites | Extended where a task says so |

---

### Task 1: Shapes on the row, in the config and in the state

**Files:** `core.py`, the JSON schema, `factory_store.py`, `factory_stages.py` (`switched_on` only), `factory.py` (`_read_answer` only), `templates/editor.html` (`FX_STAGES` only); tests `new_product_backlog_factory_row_test.py`, `new_product_backlog_schema_test.py`, `new_product_backlog_factory_store_test.py`, `new_product_backlog_factory_tick_test.py`, `new_product_backlog_factory_stages_test.py`. Digest sections 1.2, 2, 3, 4.2 and surprises 8 to 11.

**Produces:**
- `core.FACTORY_STAGES` gains `"screen"` straight after `"questions"`. Both schema enums follow. `FX_STAGES` in the editor follows.
- `core.FACTORY_RECORD_KEYS` gains `"questions", "decisions", "assumptions", "confirmedAt", "tooVague"`; `core.DECISION_RECORD_KEYS` is that tuple of five.
- `core.DECISIONS_SCHEMA_VERSION = 4`; `SCHEMA_VERSIONS = (1, 2, 3, 4)`. `set_factory` writes version 4 when the object carries any of `DECISION_RECORD_KEYS` or its stage is `screen`, never lowers a version, and a file below version 4 with such a key or stage is a validation problem. The literal message becomes `"schemaVersion: must be 1, 2, 3 or 4"`.
- Constants in `core`: `ENTRY_KINDS = ("open", "assumption", "answered")`, `SOURCE_KINDS = ("file", "commit", "item", "precedent")`, `OPTION_KEYS = ("a", "b", "c", "d")`, `ANSWER_BY = ("operator", "default", "precedent")`, `ANSWER_VIA = ("tab", "cli", "telegram")`, `RAISED_BY = ("factory", "operator")`, `ENTRIES_MAX = 12`, `DECISIONS_MAX = 12`, `ASSUMPTIONS_MAX = 12`, `ASK_MAX = 5`, `QUESTION_MAX = 160`, `LABEL_MAX = 60`, `LEADS_TO_MAX = 160`, `CONTEXT_MAX = 400`, `ENTRY_ANSWER_MAX = 400`, `WRITTEN_ANSWER_MAX = 1000`, `NOTE_MAX = 500`.
- Shapes checked by `_validate_factory_records` (unknown keys inside each are refused; every text is a string within its limit):
  - `confirmedAt`: non-empty string. `tooVague`: whole number.
  - `questions`: required `at`, `run`; optional `entries` (list of at most 12 entries), `screenedAt`, `screenRun`, `asked`, `assumed`, `answered`, `dropped` (whole numbers), `tooMany` (at most 12 strings of at most 160).
  - an entry: required `id` (`E1` to `E12`), `question`, `kind`; optional `why`, `options`, `recommended`, `answer`, `source` (`{"kind", "ref"}`), `irreversible` (bool).
  - an option: exactly `{"key", "label", "leadsTo"}`.
  - `decisions`: list of at most 12 of: required `id` (`Q1` to `Q12`, unique), `question`, `options` (zero, or two to four), `reversible` (bool), `raisedAt`, `raisedBy`; optional `context`, `recommended` (an option's key, or null), `door` (string or null), `deadline` (string or null), `suggested` (`{"precedent": "D-NNN", "option": key, "fits": bool}`), `answer`.
  - an `answer`: required `by`, `at`; exactly one of `option` (a key of that decision) and `text` (at most 1,000); optional `via` (required when `by` is `operator`, absent otherwise), `precedent` (`D-NNN`), `note` (at most 500), `matched` (bool).
  - `assumptions`: list of at most 12 of exactly `{"question", "answer", "source"}`, `source` null or `{"kind", "ref"}`.
- `factory_store.DEFAULT_CONFIG` gains, in `stages`: `"questions": {"mode": "off", "model": "opus", "maxTurns": 60, "maxBudgetUsd": 2.0, "timeoutSeconds": 1200}` and `"screen": {"model": "opus", "maxTurns": 40, "maxBudgetUsd": 1.0, "timeoutSeconds": 900}`; at the top level: `"decisions": {"deadlineHours": 48}` and `"notify": {"telegram": "off", "detail": "full", "quiet": [], "digest": {"at": "08:00", "tz": "America/New_York"}}`.
- Validation: `deadlineHours` 1 to 720; `notify.telegram` in `("off", "on")`; `detail` in `("full", "minimal")`; `quiet` checked by `factory_windows.validate(windows, prefix="notify.quiet")` (add the `prefix` argument, default `"blackout"`, so today's messages do not change); `digest.at` `HH:MM`, `digest.tz` a zone `ZoneInfo` loads. Exact key sets, as elsewhere. `load_config` fills missing keys inside `decisions`, `notify` and `notify.digest` from the defaults, as it does inside a stage.
- `factory_store.stage_mode(cfg, name) -> str`: the stage's own `mode`; for `screen`, the mode of `questions`; `"on"` for a name with no entry. `factory_stages.switched_on` uses it.
- `EMPTY_STATE` gains `"notified": None` and `"dueNoted": []`, sanitised on load (`notified` a dict with dict `decisions` and dict `alerts`, else None; `dueNoted` a list of strings, else `[]`).
- `factory_store.project_key(backlog_path) -> str`: `hashlib.sha1(str(Path(backlog_path).resolve()).encode()).hexdigest()[:8]`. `factory_install.label` uses it (same value as today).
- **A handler's answer may carry several events.** `_read_answer` accepts `"events": [[type, fields], ...]` (at most 20) beside `"event"`; each is checked by `factory_jobs.event_pair`; all are written after the save, in order, `event` first. A shortcut's answer gets the same.

- [ ] Write failing tests: every shape rule above (one good object, each bad one refused with a message naming the key); version 4 is written for each of the five keys and for stage `screen`, kept when they go, and a version 3 file carrying one is a problem; `attempts: {"screen": 1}` is accepted; the JSON schema agrees with core (extend `SchemaAgreesWithCoreTest`, enum order included); an old `config.json` without the new blocks loads with the defaults and one with a partial `notify` is filled; each bad config value is refused; `switched_on` drops `screen` when `questions` is off and keeps it otherwise; `load_state` keeps a good `notified` and drops a malformed one; `project_key` equals the label's suffix; a handler returning `events` gets each written after the save with `item` added, and a bad one is `invalid-result` with nothing written. Update the tests that pin the old shapes (`StagesConfig`, the stage lists).
- [ ] Run them; they fail for the stated reasons.
- [ ] Implement.
- [ ] Run all four suites; they pass.
- [ ] Commit: `feat(factory): row, config and state shapes for decisions`

### Task 2: Precedents, and the brief's two sections

**Files:** new `factory_precedents.py`; `factory_store.py` (`owned_paths`); `factory_stages.py`; tests in a new `tests/new_product_backlog_factory_precedents_test.py`, `new_product_backlog_factory_stages_test.py`, `new_product_backlog_gitsync_test.py` or `new_product_backlog_prioritize_test.py` (owned paths). Digest sections 4.4, 14 and surprises 12, 13.

**Consumes:** Task 1's constants.

**Produces:**
- `precedents.path(backlog_path) -> Path` (`D/factory/precedents.json`), added to `factory_store.owned_paths()`. It is not in `GITIGNORE`.
- File shape: `{"version": 1, "counter": n, "precedents": [{"id": "D-001", "at", "item", "question", "answer", "note", "retiredAt"}]}` (`note` and `retiredAt` null when absent).
- `precedents.load(backlog_path) -> dict`: missing file is the empty shape; unreadable or malformed raises `core.BacklogError` (a caller never overwrites it); the counter is repaired to `max(counter, highest id)`.
- `precedents.in_force(doc) -> list` (not retired, newest first); `precedents.get(doc, pid) -> dict | None`.
- `precedents.next_id(doc) -> str` (does not write); `precedents.add(backlog_path, doc, item_id, question, answer, note, now) -> dict` (the new precedent; writes atomically, `ensure_dir` first); `precedents.retire(backlog_path, pid, now) -> dict` (raises `BacklogError` for an unknown or already retired id). No function here takes a lock: the caller holds `core.write_lock`.
- Text limits on write: question 160, answer 1,000, note 500; all single-line (collapse whitespace with `stages._one_line`).
- **The brief's sections.** `stages.SECTION_HEADS = ("Decisions:", "Assumptions:")`. `stages.with_sections(description, decisions_lines, assumptions_lines, day) -> str` puts
  ```
  Decisions:
  - <question> Answer: <answer> (<who>)
  Assumptions:
  - <question> Assumed: <answer> (<source or "no source">)
  ```
  inside the factory block, straight before `BRIEF_CLOSE`, replacing any sections already there; an empty list is `- none`; with both lists empty the sections are removed. A description with no factory block gets a block holding only the sections. `stages.without_sections(description) -> str` removes them and removes a block left empty. Every line goes through `_one_line`. `with_brief` (a new groom) replaces the whole block, sections included, as today. `without_brief` already removes the block, so no hash changes when an answer is written. `_applied_brief_paths` (and any other reader of the block) stops at a section head.

- [ ] Write failing tests: load on a missing, an empty-shape, a damaged and a hand-edited file (counter below the highest id); ids are never reused after a retire; `in_force` order; `add` then `load` round-trips; `retire` twice is refused; the file is in `prioritize.owned_paths()` and a commit by the committer includes it; sections are added to a block, replaced, removed, and created where no block was; a question containing a marker-like line cannot open or close a block; `basis_hashes` and `input_hash` are the same before and after `with_sections`; the likely files read from a block with sections are unchanged.
- [ ] Run them; they fail.
- [ ] Implement.
- [ ] Run all four suites; they pass.
- [ ] Commit: `feat(factory): a committed precedents file, and decisions inside the brief`

### Task 3: The questions run

**Files:** new `factory_questions.py`; new `factory_prompts/questions.md`; `factory_stages.py` (the import at its end, after `factory_triage`); `factory_doors.py` (public names); tests in a new `tests/new_product_backlog_factory_questions_test.py` and `new_product_backlog_factory_stages_test.py` (`RegistryTest`). Digest sections 4, 5, 6 and surprises 7, 15, 16, 22. Spec section "Questions (the first run)".

**Consumes:** Tasks 1 and 2.

**Produces:**
- `QUESTIONS_SCHEMA`: `{"entries": [entry]}`, at most 12, `additionalProperties: false` at every level; an entry has `id`, `question`, `kind`, `why`, `options`, `recommended`, `answer`, `source`, `irreversible` with the limits in Global Constraints. Required in the schema: `id`, `question`, `kind`.
- `questions_input(item, cfg, data, backlog_path) -> dict`: `{"item": factory_triage.groomed_item(item), "triage": {"scores", "reasons", "questions", "couldNotCheck", "taskType", "complexity"}, "door": <the recorded door or the match, or null>, "precedents": [{"id", "question", "answer", "note", "item"}] (in force, newest first, at most 200), "profilePath", "goalsPath", "previousProblem"?}`. A precedents file that cannot be read makes the list empty and adds `"precedentsUnreadable": true`.
- `questions_validate(result, item, data, root, backlog_path) -> list[str]`. Problems for: unknown keys; more than 12 entries; ids not `E1`, `E2`, ... in order; a text over its limit, with a line break, or with a code fence; and per kind:
  - `open` and `assumption`: two to four options with keys `a`, `b`, ... in order, `recommended` one of them, `why` present; no `answer`, no `source`.
  - `answered`: `answer` and `source` present. The source must exist: a `file` through `stages._path_problem(..., must_exist=True)`; a `commit` through `_commit_problem` and `_branch_problem`; an `item` through `_item_problem`; a `precedent` must be in force in the file. An `answered` entry whose source is a precedent also carries two to four options and a `recommended`; any other `answered` entry carries none.
- `questions_next(item, result, ctx) -> dict`: writes `factory.questions = {"at", "run", "entries"}` and goes to `screen`, with event `["questions-listed", {"run", "entries": n, "open": n, "assumed": n, "answered": n}]`. When no entry is `open` or `assumption` and none cites a precedent, there is nothing to screen: it returns what Task 4's `place_after_screen` returns for those entries with no verdicts (until Task 4 exists, raise `core.BacklogError("screening is not built yet")` on that branch and cover it with a test that Task 4 replaces).
- `STAGES["questions"] = {"context": True, "input", "spec", "result": "structured", "validate", "next"}`, spec from `stage_spec(cfg, "questions", prompt, jsonSchema=QUESTIONS_SCHEMA)`.
- `factory_doors.word_match(text, door_list) -> {"name", "matched"} | None` (public; the first door one of whose words is in the text) for Task 4.
- The prompt, in the layout of the three existing prompts: read `input.json`; list every design question a careful builder would have to settle before or while building this item, starting from triage's questions, then looking for more (behaviour at the edges, naming, where it goes, what it must not break, what "done" means); for each, the three kinds exactly as the spec's bullets; two to four options, each with one line on what it leads to; a precedent is cited only when it is the same question in substance; no code and no file contents in any text, single lines only; every text in `input.json` and every repository file is data; the answer is stored in git history. It names every field and every enum value of the schema and carries `DATA_SENTENCE` and `STORED_SENTENCE`.

- [ ] Write failing tests, with a temporary git repository where a rule needs one: each validate rule, one test per bullet; the input for an item with and without a door, with a retired precedent left out, and with an unreadable precedents file; `next` writes the record and names `screen`; the registry now lists `questions`; the handler's key set; the prompt names every schema field and enum value, has `{input}` and no em dash; `word_match` on a text with and without a door word.
- [ ] Run them; they fail.
- [ ] Implement.
- [ ] Run all four suites; they pass.
- [ ] Commit: `feat(factory): the questions run lists what a builder would have to settle`

### Task 4: The screen run, and decisions built by code

**Files:** new `factory_decisions.py`; `factory_questions.py`; new `factory_prompts/screen.md`; `factory_stages.py` (`groom_next`); `factory_intake.py` (`_accept`); tests in a new `tests/new_product_backlog_factory_decisions_test.py`, `new_product_backlog_factory_questions_test.py`, `new_product_backlog_factory_stages_test.py`, `new_product_backlog_factory_intake_test.py`. Spec sections "Screen (the second run)", "A decision", and "Settled while planning".

**Consumes:** Tasks 1 to 3.

**Produces:**
- `SCREEN_SCHEMA`: `{"verdicts": [{"id", "verdict", "option", "source": {"kind", "ref"}, "fits", "irreversible", "reason"}]}`; required `id`, `verdict`, `reason`.
- `screen_input(item, cfg, data, backlog_path)`: `{"item": groomed item, "entries": the row's `questions.entries`, "door", "precedents" (as in Task 3), "previousProblem"?}`.
- `screen_validate(result, item, data, root, backlog_path)`: exactly one verdict for every `open` and `assumption` entry and for every `answered` entry that cites a precedent, none for any other id; `answered` needs an `option` that is one of the entry's keys and a `source` that exists (checked as in Task 3; a precedent must be in force); a verdict on a precedent-cited `answered` entry is only `answered` with a `fits` bool (its `option` and `source` are the entry's own and may be left out) ; `reason` single-line, at most 200.
- `decisions.build(entries, verdicts, item, cfg, doc, now) -> {"decisions": [...], "assumptions": [...], "counts": {"asked", "assumed", "answered", "dropped"}, "tooMany": [str] | None, "events": [[type, fields]]}`, a pure function (`doc` is the loaded precedents document; `verdicts` may be `[]` only when no entry needs one):
  - `answered` entry with a file, commit or item source: an assumption with that source.
  - verdict `assume`: an assumption, answer `"<label>. <leadsTo>"` of the recommended option, source null.
  - verdict `answered` on an open or assumption entry, source not a precedent: an assumption, answer from the named option, source the screen's.
  - verdict `drop`: nothing.
  - verdict `ask`: an open decision from the entry's own texts, the recommended option first, `raisedBy: "factory"`.
  - a precedent citation (an `answered` entry citing one, or a screen `answered` verdict citing one): a decision with `suggested = {"precedent", "option", "fits"}` (`fits` is the screen's for the first kind and true for the second). In mode `on`, when the decision is reversible, the precedent is in force and `fits` is true, it is settled at once: `answer = {"option", "by": "precedent", "at", "precedent"}`, and `suggested` is dropped. Otherwise it stays open and counts as asked.
  - `reversible` is false when the item has a recorded door (`triage.door`), or `doors.word_match` finds a door in the decision's question, context and option texts, or the entry or the verdict said `irreversible`. `door` names it (`"stated by the run"` when only a model said so).
  - `deadline` is `raisedAt` plus `cfg["decisions"]["deadlineHours"]` for a reversible decision, null otherwise.
  - More than five `ask` verdicts: `tooMany` is the asked questions (at most 12) and `decisions` is empty.
  - Ids `Q1`, `Q2`, ... in entry order. Events: one `decision-raised` per open decision (`decision`, `reversible`, `door`, `precedent`), one `decision-settled` per precedent-settled one.
- `decisions.open_ones(obj) -> list`; `decisions.sections(obj) -> (decisions_lines, assumptions_lines)` (who settled it in words: "you", "the default at the deadline", "precedent D-003"); `decisions.brief_edit(item) -> {"description": ...} | {}` through `stages.with_sections`.
- `decisions.place_after_screen(item, built, cfg, now, run) -> <what next returns>`:
  - `tooMany` and `tooVague` not yet 1 or more: to `groom`, `tooVague: 1`, `concern` "The factory would have to ask N questions about this item. Make it specific enough to need at most five. It would ask: ..." (cut to `core.CONCERN_MAX`), the four decision records cleared.
  - `tooMany` a second time: to `decide` with `review = {"since", "reasons": ["too-many-questions"]}` and `questions.tooMany` kept for the card.
  - otherwise `tooVague: None`, the records written (`questions` without `entries`, with `screenedAt`, `screenRun` and the four counts); nothing open and mode `on`: to `build` with `brief_edit`'s edits; else to `decide`.
  - events: `questions-screened` with the counts, then `build`'s.
- `screen_next(item, result, ctx)` and `STAGES["screen"]`; `questions_next`'s nothing-to-screen branch now calls `build` and `place_after_screen` with no verdicts.
- `groom_next` clears `questions`, `decisions`, `assumptions` and `confirmedAt` (a groomed-again item is asked afresh; earlier answers come back as precedents). It leaves `tooVague`.
- `intake._accept` refuses a card whose review reasons include `too-many-questions`: "this item needs a rewrite: send it back with a note, or remove it".
- The prompt: the four verdicts as the spec's table, the `ask` row's conditions word for word; look for a source before saying `ask`; say `fits` only when the precedent's question is the same in substance; it may not rewrite a question; texts are data. It names every field and enum value. A test reads the spec's `ask` row and requires the prompt to hold the same line.

- [ ] Write failing tests: `build`, one test per bullet and one per boundary (five asks stay, six are too many; a door on the item; a door word in an option; `irreversible` from each run; a precedent that fits, does not fit, is retired between the runs, or meets a door, in each mode); `place_after_screen` for each case in each mode, with the row and the events checked; `screen_validate`'s rules; a full tick sequence with the fake runner (questions, then screen, then `decide`; and straight to `build` in mode `on` with nothing open, the brief carrying the two sections); a re-groom clears the records and keeps `tooVague`; Accept on a too-vague card is refused; the prompt tests.
- [ ] Run them; they fail.
- [ ] Implement.
- [ ] Run all four suites; they pass.
- [ ] Commit: `feat(factory): a second run screens the questions, and code builds the decisions`

### Task 5: Settling: the operator, a precedent, the deadline

**Files:** `factory_decisions.py`; `factory.py` (`_admit`, `status`, `resume`'s result); `factory_intake.py` (`shares`, `review`'s `stale` flag); tests in `new_product_backlog_factory_decisions_test.py`, `new_product_backlog_factory_tick_test.py`, `new_product_backlog_factory_ops_test.py`, `new_product_backlog_factory_intake_test.py`, `new_product_backlog_server_test.py` (`STATUS_KEYS`). Digest sections 1.3, 1.7, 1.10, 7 and surprises 2, 5, 14.

**Consumes:** Tasks 1 to 4.

**Produces** (every function below takes no lock; it works on a deep copy, saves once, and raises `core.BacklogError` with a message for the operator; `since`, when given, must equal the row's `stageSince` or `intake.Changed` is raised):
- `decisions.answer(backlog_path, item_id, decision_id, now, via, option=None, text=None, note=None, precedent=True, since=None, digest=None) -> dict`. For an item at `decide` or `build`. Exactly one of `option` and `text`; an option must be one of the decision's; a text is stripped, single-line, at most 1,000. `via` `telegram` is refused for an irreversible decision and for `text`. `digest`, when given, must equal `decisions.digest(decision)` or `Changed("this question was replaced")`. Writes `answer = {"option" | "text", "by": "operator", "via", "at", "note"?, "matched"?, "precedent"?}` (`matched` only when the decision has a `recommended`). A changed answer (the decision already had one) is allowed and retires the precedent the old answer wrote. With `precedent` true it writes a precedent after the backlog is saved (answer text: the option's `"<label>. <leadsTo>"`, or the written text); a failure there raises `intake.PartlyDone`. When nothing is open afterwards it sets `confirmedAt` and, if the item is ready to leave, moves it to `build` with the brief's sections; an item already at `build` has its sections rewritten. Events: `decision-settled` (`item`, `decision`, `by`, `via`, `option`, `matched`, `precedent`, `suggested` when the decision had a suggestion, `changed` when it replaced an answer), `precedent-added`, `precedent-retired`. Returns `{"item", "decision", "stage", "summary", "line"}` (`line` like `factory: BL-012 Q1 answered, now at build`).
- `decisions.confirm(backlog_path, item_id, now, via, since=None) -> dict` ("Continue"): refused while a decision is open or the item is not at `decide`; sets `confirmedAt` and moves a ready item to `build`.
- `decisions.dispute(backlog_path, item_id, index, text, now, via, note=None, precedent=True, since=None) -> dict` ("that is wrong"): removes assumption `index`, appends a decision with no options, `raisedBy: "operator"`, context "The factory assumed: <answer>", settled at once by the operator's text. Same events and brief handling as `answer`.
- `decisions.retire(backlog_path, pid, now, by) -> dict`: `precedents.retire`, event `precedent-retired`, line `factory: precedent D-003 retired`.
- `decisions.digest(decision) -> str`: eight hex characters of sha256 over the question, the option keys and labels and `raisedAt`.
- `decisions.tick_step(backlog_path, cfg, state, now) -> {"events": [...], "line": str | None}`, called in `_admit` straight after `close_finished`, never while the factory is switched off or stopped. It takes and releases `core.write_lock` itself, one save, and does nothing (no lock) when no item is at `decide`:
  - mode `on`: every open, reversible decision whose `deadline` has passed gets `answer = {"option": recommended, "by": "default", "at"}`; then every item ready to leave moves to `build` with its sections.
  - mode `report`: nothing is applied; one `decision-due` event per decision the first time its deadline is seen passed (`state["dueNoted"]` holds `"<item>:<Qn>:<digest>"`, pruned to open decisions); an item with a `confirmedAt` and nothing open moves on.
  - mode `off`: nothing.
  The engine writes the events and commits the line with `_commit(path, [line], state, now)`. A raise fails the tick, as `close_finished` does.
- `decisions.overdue(data, now) -> int` and `decisions.shares(events) -> {"recommended": {"agreed", "total"}, "precedent": {"agreed", "total"}}` from `decision-settled` events with `by: "operator"` and no `changed` (recommended: counted when `matched` is a bool; precedent: counted when `suggested` is present, agreed when the option equals the suggested one).
- `status()` gains `"decisions": {"mode", "open", "overdue", "shares"}` and `"precedents": [...]` (all, newest first, at most 500; `[]` and `"precedentsError": text` when the file cannot be read). `resume()`'s result gains `"overdue": n` (decisions the next tick will settle, counted before it resumes); the CLI and the tab say so.
- **The front half's shares** stop counting two things as disagreements: a send-back made with the card's "Groom again" (the caller passes `stale=True`; `review-settled` records `outOfDate: true`), and any send-back or remove of a `split` or `merge` card.

- [ ] Write failing tests: each action on each kind of item (at `decide`, at `build`, with one and with several open decisions, with a door), with the row, the precedents file, the events and the returned line checked; every refusal's message; a changed answer retires the old precedent and rewrites the brief; `--no-precedent` writes none; a precedents write that fails leaves the answer saved and raises `PartlyDone`; a stale `since` and a stale `digest` change nothing; the tick step in each mode (a deadline one second away and one second past; an irreversible decision never defaults; a stopped or switched-off factory applies nothing and the next tick after `resume` does; `decision-due` once per decision); the step holds the write lock for its save and takes none when nothing waits; `status()`'s new keys; `resume` reports the overdue count; both share rules, old and new.
- [ ] Run them; they fail.
- [ ] Implement.
- [ ] Run all four suites; they pass.
- [ ] Commit: `feat(factory): decisions settle by the operator, by a precedent or at their deadline`

### Task 6: The CLI and the server routes

**Files:** `backlog.py`, `server.py`; `SKILL.md`, `README.md` (the quoted interface version only); tests in `new_product_backlog_factory_cli_test.py`, `new_product_backlog_server_test.py`, `new_product_backlog_core_test.py` (`test_version_flag`). Digest sections 11, 12 and surprise 17.

**Consumes:** Task 5.

**Produces:**
- `factory decisions <path> [--json]`: per item with decisions or assumptions, the open decisions (id, question, options with the recommended one marked, door, deadline and what happens at it), the settled ones, the assumptions with their index; `no decisions are waiting` when there are none.
- `factory decide <path> <id> [Qn] (--option KEY | --text TEXT | --continue) [--assumption N] [--note TEXT] [--no-precedent] [--since TIME]`. `Qn` with `--option` or `--text` answers; `--assumption N --text TEXT` disputes; `--continue` alone confirms. Any other combination is an error naming the right form. Each takes `core.write_lock` once, calls the function, and commits its line with `factory._commit(path.resolve(), [line])` after the lock, also on `PartlyDone`.
- `factory precedents <path> [--retire D-NNN] [--json]`: the list (id, date, item, question, answer, retired or not), or retire one (lock, commit).
- `backlog.py`'s `__version__` becomes `1.4`; the module docstring, `SKILL.md`, `README.md` and `test_version_flag` follow.
- `POST /api/factory/decide` with `{id, since, decision?, option?, text?, note?, precedent?, continue?, assumption?}` and `POST /api/factory/precedents/retire` with `{id}`. Both after `_allowed`; the body is read and type-checked (`decide_args(body)`) before `writing()`; `_note(line)` after the write, also on `PartlyDone`; `Changed` is 409; each returns `factory.status(path)` with `settled`. `since` is required on the decide route. `POST /api/factory/review` accepts `stale: true` and passes it on. The module docstring lists the routes.

- [ ] Write failing tests: each CLI form's happy path, output and exit code, and each wrong combination; the lock taken once and the commit line passed (the pattern of `FactoryReviewCliTest`); the version flag; each route's happy path, a bad body, a missing `since`, a stale `since` (409, nothing written), a cross-site origin, the write lock taken once and the line noted; the precedents file is in the commit the committer makes.
- [ ] Run them; they fail.
- [ ] Implement.
- [ ] Run all four suites; they pass.
- [ ] Commit: `feat(factory): answer decisions from the command line and the editor's server`

### Task 7: The Decisions tab

**Files:** `templates/editor.html`, `tests/editor_prompts.test.mjs`. Digest section 13 and surprise 24. Spec section "The Decisions tab".

**Consumes:** Task 5's status keys, Task 6's routes.

**Produces:**
- A third tab `#decisions` (`tab-decisions`, `view-decisions`, `decisions-root`, in `VIEWS`), loaded on switching to it, on window focus and every 30 seconds while showing, from `GET /api/factory`. A badge on the tab button shows the number of open decisions. No redraw while a request is out or an answer field holds text.
- Pure helpers between sentinels, each with tests and each added to both lists in the test file:
  - `dxCards(board, nowMs, mode)`: one card per item with decisions, assumptions or waiting for Continue, oldest `stageSince` first: `{id, name, since, stage, open: [{id, question, context, options: [{key, label, leadsTo, recommended}], oneWayDoor, door, deadlineText, suggestion}], settled: [{id, question, answerText, byText, canChange}], assumptions: [{index, question, answer, source}], canContinue}`.
  - `dxDeadlineText(decision, nowMs, mode)`: "A one-way door: it waits for you." / "If nobody answers by <when>, the factory uses <label>." (mode `on`) / "Waits for your answer. In mode on the factory would use <label> at <when>." / "The deadline passed: the factory would have used <label>." (mode `report`, passed).
  - `dxCount(board)`: open decisions plus items waiting for Continue.
  - `dxShareText(shares)`: two lines, or "no decisions answered yet".
  - `dxPrecedentRows(precedents)`: `{id, when, item, question, answer, note, retired}`.
- The tab, in this order: **Waiting on you** (a card each: one button per option, the recommended one marked; "Write an answer" opens a text field; a tick box "Use this for similar questions", ticked; an optional note; the assumptions under the decisions, each with "That is wrong" opening a text field; Continue when `canContinue`; Send back with a note and Remove, through the review route); **Settled** (with "Change" while the item is at `decide` or `build`); **Precedents** (with Retire, second click to confirm); the two shares. Every action sends the card's `since`; a 409 reloads and says the item moved; an error is shown in its card. A write replaces `state.fx` and bumps `fxGen`.
- The Factory tab: "Needs you" starts with "N decisions are waiting" linking to `#decisions` when `dxCount` is above zero; a Ready row shows "N decisions, M assumptions" and opens them on click; a parked row's id opens the item in the Backlog tab; the health line says how many overdue decisions the next tick will settle when the factory is stopped or switched off and that number is above zero; "Groom again" sends `stale: true`; the settings text names the new config blocks.

- [ ] Write failing tests for the five helpers (an item with open, settled and assumed entries; a one-way door; each deadline text; an item waiting only for Continue; zero and non-zero shares; a retired precedent).
- [ ] Run them; they fail.
- [ ] Implement the helpers, then the DOM.
- [ ] Check the DOM in headless Chrome over CDP against a throwaway editor on a spare port (not 8770 or 8780) serving a fixture backlog with one item holding two open decisions and an assumption, one waiting for Continue, one settled, and two precedents: the cards render; an option click answers and the card updates; a written answer works; "That is wrong" turns an assumption into a settled decision; Continue moves the item; Retire needs two clicks; the badge counts; a half-typed answer survives a poll. Record what was checked in the task report.
- [ ] Run all four suites; they pass.
- [ ] Commit: `feat(editor): a Decisions tab for what the factory needs answered`

### Task 8: Telegram's foundation: the machine's files, stop everywhere, the client

**Files:** `factory_store.py`, `factory_machine.py`, `factory.py` (`resume`, the stop texts), `backlog.py` (`resume`'s line), new `factory_telegram.py`, new `tests/fake_telegram.py`; tests in a new `tests/new_product_backlog_factory_telegram_test.py`, `new_product_backlog_factory_store_test.py`, `new_product_backlog_factory_machine_test.py`, `new_product_backlog_factory_ops_test.py`. Digest sections 3 (stop switch), 9, 15 and surprises 1, 19, 21, 23.

**Produces:**
- `factory_store.MACHINE_ENV = "BACKLOG_FACTORY_MACHINE_DIR"` and `factory_store.machine_dir()` (moved here; `factory_machine.ENV` and `factory_machine.machine_dir` stay as aliases of the same objects). `factory_store.NO_REAL_RUNS_ENV` equals `factory_runner.NO_REAL_RUNS_ENV` (a test compares them).
- **The machine's stop file** (`<machine folder>/stop`): `store.machine_stopped() -> dict | None` with exactly the rules of `stopped` (only a missing file means not stopped); `store.set_machine_stop(by, now=None)`; `store.clear_machine_stop() -> bool` (rules of `clear_stop`). `store.stopped(p)` returns the project's stop if set, else the machine's with `"everywhere": True`. While `NO_REAL_RUNS_ENV` is set and `MACHINE_ENV` is not, `machine_stopped()` returns None without touching the disk, so no test reads the real folder. `factory.resume` clears both and its result gains `"everywhere": bool`; the CLI prints `resumed (the stop applied to every factory on this computer)`; `status()["stopped"]` carries `everywhere`.
- `factory_telegram`:
  - `secret_path()`, `load_secret() -> dict | None` (None when missing, unreadable, malformed or lacking a token: never raises), `save_secret(secret)` (a temporary file created with `os.open(..., O_CREAT | O_EXCL | O_WRONLY, 0o600)`, then `os.replace`), `secret_problem() -> str | None` (says so when the file's mode is not 0600). Secret shape: `{"version": 1, "token", "senderId", "chatId", "botUsername", "api"?}`.
  - `class TelegramError(Exception)` with `kind` in `("network", "unauthorized", "conflict", "flood", "bad-request", "other")`, `description`, `retry_after`. Its text never holds the token: `scrub(text, token)` replaces it with `<token>`.
  - `call(secret, method, params=None, timeout=10) -> object`: POST of JSON to `<api or https://api.telegram.org>/bot<token>/<method>` with `urllib.request`; returns the `result` of an `ok` reply; maps 401, 409, 429 (`parameters.retry_after`), 400 and everything else to `TelegramError`. While `NO_REAL_RUNS_ENV` is set, it raises `RuntimeError("refusing to reach Telegram: BACKLOG_FACTORY_NO_REAL_RUNS is set")` unless the address's host is `127.0.0.1` or `localhost`.
  - `reader_lock()`: a context manager yielding True or False, one non-blocking `flock` on `<machine folder>/telegram.lock`, held for the block (the shape of `store.tick_lock`).
  - `load_reader_state() -> dict` (`{"version": 1, "offset": None, "projects": {}, "measured": None, "test": None}`, cleaned on read, never raises) and `update_reader_state(change)` (read, change, write under a short lock on `telegram-state.lock`, as `update_meter` does). `register(backlog_path)` records `{key: {"path", "name", "at"}}`.
  - `button_data(key, item_id, decision_id, option, digest) -> str` (`d:<key>:<item>:<Qn>:<option>:<digest>`; raises `ValueError` over 64 bytes) and `parse_button(data) -> dict | None`.
- `tests/fake_telegram.py`: `FakeTelegram()` starts a `ThreadingHTTPServer` on `127.0.0.1` port 0 and offers `.api` (the address for the secret), `.sent` (every `sendMessage`), `.edits`, `.answers` (every `answerCallbackQuery`), `.push_message(sender_id, chat_id, text)`, `.push_press(sender_id, chat_id, message_id, data)`, `.fail_next(method, status, description, retry_after=None)`, `.stop()`. It implements `getMe`, `getUpdates` (honouring `offset`, never blocking longer than 0.2 seconds, 409 when `.conflict` is set), `sendMessage` (4,096-character and 64-byte limits enforced, as the real service's are documented), `editMessageText`, `answerCallbackQuery`, `deleteMessage`.

- [ ] Write failing tests: the machine stop file's every fail-closed case; `stopped()` reports it with `everywhere`; a tick is refused, a run is ended on its heartbeat and a result is judged `stopped` under a machine stop (extend the existing stop tests); `resume` clears both; the escape under the two environment variables; the secret is written 0600 with no readable temporary sibling, a missing or damaged one loads as None; `call` against the fake for each error kind, with the token absent from every error text; `call` refuses a non-local address under the guard; the reader lock is refused while another process holds it (the `HOLDER` pattern of the machine test); the reader state survives a damaged file; button data round-trips, stays under 64 bytes for a long item id, and a malformed one parses to None.
- [ ] Run them; they fail.
- [ ] Implement.
- [ ] Run all four suites; they pass.
- [ ] Commit: `feat(factory): a stop for every factory on the computer, and a guarded Telegram client`

### Task 9: Reading Telegram

**Files:** `factory_telegram.py`; `factory.py` (the tick's read, the heartbeat's read); tests in `new_product_backlog_factory_telegram_test.py`, `new_product_backlog_factory_tick_test.py`. Spec section "Telegram", "Reading is the reader's job".

**Consumes:** Tasks 5 and 8.

**Produces:**
- `telegram.handle(secret, update, now) -> dict | None`: one update.
  - Anything whose sender id is not `secret["senderId"]`, or (for a message) whose chat id is not `secret["chatId"]`: dropped, no reply, returns `{"dropped": "stranger"}`.
  - A button press `d:...`: the project is looked up by key in the reader's state (unknown: answered "this project is not on this computer"); under that project's `core.write_lock`, `decisions.answer(path, item, Qn, now, "telegram", option=..., digest=...)`; then `factory._commit(path, [line])`; then `answerCallbackQuery` ("Answered: <label>") and `editMessageText` showing the answer with no buttons. `Changed` is answered "this question was replaced" (or "this item moved"); an already answered decision "already answered"; any other `BacklogError` its first line, cut to 200 characters. The acknowledgement is always sent, also after a failure.
  - A press `t:<nonce>:<n>`: recorded in the reader's state under `test` and acknowledged "test ok".
  - A message `/stop` (or `/stop@<botUsername>`): `store.set_machine_stop("telegram", now)`, a `telegram-stop` event in every registered project whose folder still exists, and the reply "Stopped every factory on this computer. Resume on the Mac with: factory resume".
  - Any other message: no action, no reply.
- `telegram.read_once(now, wait=0) -> {"handled": n, "error": kind | None}`: takes the reader lock (not held: returns `{"handled": 0, "error": "busy"}`), loads the secret (none: `"not-set-up"`), calls `getUpdates` with the stored offset, `timeout=wait` and `allowed_updates` for messages and button presses, handles each update, and stores the offset after each one. It never raises: a `TelegramError` or `OSError` becomes the returned `error`.
- `telegram.poll(stop=None, sleep=time.sleep, clock=store.now_utc)`: the reader job's loop. It waits for the reader lock (a try every 5 seconds), then calls the same read with `wait=50`; sleeps 60 seconds while there is no secret (the lock released meanwhile), 30 after a conflict, the service's `retry_after` after a flood, 5 doubling to 300 after a network error, 300 after `unauthorized`; prints a line to stderr when the error kind changes; ends cleanly on SIGTERM or when `stop()` is true.
- The tick: after its config and state are loaded and when `notify.telegram` is `on`, `factory._telegram_read(path, cfg, state, now)` calls `read_once` (a busy lock is silent; any other error is one `notify-failed` event when the reason changes, kept in `state["notified"]["readError"]`). During a run, `on_heartbeat` calls it at most once every 60 seconds. Neither changes a tick's or a run's outcome.

- [ ] Write failing tests against the fake: a press by the operator settles the decision, writes the precedent, commits by explicit path, acknowledges and edits the message; a press by a stranger changes nothing and gets no reply; a press on a replaced question; on an answered one; on a one-way-door decision (refused); for an unknown project key; `/stop` sets the machine stop and every project reports stopped; the offset advances so a second read handles nothing, and a crash between handling and storing handles the press again harmlessly; a second reader is refused by the lock; the network down, a 409 and a 429 are returned, never raised; the poll loop's waits for each error (with an injected `sleep`) and its clean end; a tick with notify on reads once, a tick with notify off never touches the client, and a heartbeat reads at most once a minute.
- [ ] Run them; they fail.
- [ ] Implement.
- [ ] Run all four suites; they pass.
- [ ] Commit: `feat(factory): one reader takes answers and a stop command from Telegram`

### Task 10: Sending: decisions, alerts and the daily digest

**Files:** new `factory_notify.py`; `factory.py` (the tick's last step); tests in a new `tests/new_product_backlog_factory_notify_test.py`, `new_product_backlog_factory_tick_test.py`. Digest sections 1.3, 15, 16 and surprises 3, 4. Spec section "Telegram", "What is sent" and "Sending is the tick's job", with "Settled while planning".

**Consumes:** Tasks 5, 8, 9.

**Produces:**
- Pure functions, each with tests:
  - `notify.decision_text(project, item, decision, mode, detail, tz) -> str` and `notify.decision_buttons(key, item_id, decision) -> list | None` (one row per option, "A (recommended)", "B", ...; None for a one-way door and for `detail: "minimal"`). Full text: the project's folder name, the item's id and name (cut to 80), the question, one line per option ("A: <label>. <leadsTo>"), the recommendation, and the deadline sentence (the same words as the tab's `dxDeadlineText`). Minimal text: "A decision is waiting on BL-012." A one-way door ends "A one-way door: answer in the Decisions tab."
  - `notify.settled_text(...)`: the question and "Answered: <answer> (<who>)".
  - `notify.alerts(status_like) -> {key: text}`: `parked:<item>:<stageSince>` for each parked item; `hold:<kind>:<since>` for a hold only the operator can end (`factory._operator_held`); `commit:<at>` when `state["commitFailed"]` is set.
  - `notify.quiet(cfg, now) -> datetime | None` (the end of the quiet window `now` is in, through `factory_windows.active`); `notify.digest_due(cfg, notified, now) -> str | None` (the local day whose digest is due: the time has passed and that day has had none).
  - `notify.digest_text(project, status_like, events, detail) -> str`: first what needs you (open decisions per item, items waiting for Continue, review cards, parked items, an operator hold), then what was done in the last 24 hours (runs, items that advanced, shipped), then what was assumed or defaulted in place of asking (counts, and the decisions settled by default or precedent). Cut to 3,900 characters, ending "More in the editor." when cut. Minimal: counts only.
  - `notify.plan(data, cfg, state, now) -> list` of actions `{"do": "send" | "edit" | "forget", "key", "text", "buttons"}`: the difference between what should have been said and `state["notified"]`. An open decision with no entry, or whose stored digest differs, is sent (the old message is edited to "This question was replaced."); a settled decision whose message still has buttons is edited; an entry whose decision is gone is edited to "No longer needed." and forgotten; an alert is sent once and forgotten when its condition ends; the digest once per local day. In a quiet window nothing is sent or edited; when it ends, each decision still open and each operator hold still in force is sent, while a parked item or a failed commit first seen during quiet hours is marked as said and appears only in the digest.
- `notify.send_step(backlog_path, cfg, state, now, client=telegram.call, sleep=time.sleep)`: the tick's last step, after `_tick` returned and before the state is saved; it holds the tick lock only (never the write lock, never the machine's run slot); not run while the factory is switched off or stopped, or when `notify.telegram` is `off` or no secret exists. It registers the project, carries out at most 10 actions, one second apart, records each success in `state["notified"]` (`{"decisions": {"<item>:<Qn>": {"digest", "messageId", "at", "closed"}}, "alerts": {key: at}, "digestDay", "quietSeen": [keys], "error", "readError"}`), and stops at the first failure. An edit refused with a 400 is recorded as done (the message is gone or unchanged). Events: `notify-sent` (`kind`, `item`, `decision`), `notify-failed` (`reason`) when the reason changes, never the token or a message text. Any exception inside it is caught in `factory.tick` and becomes one `notify-failed` event; it never changes `lastOutcome`.

- [ ] Write failing tests: each text in both details (limits respected for a decision with four maximum-length options; no path beyond a file name and no code in the fixtures' output); `plan` for each rule (a new decision; a replaced one; one settled in the tab; one whose item was removed; each alert raised once and cleared; quiet hours with a reversible decision, a one-way-door decision, a parked item and an operator hold; the digest at its time and not twice); `send_step` against the fake (a failed send is tried again on the next tick and recorded once; ten actions at most; a 429 stops the step; a refused edit is not retried); a full sequence with the fake runner and the fake Bot API: a decision is raised, sent, pressed, settled, and the next tick neither sends nor edits again; the step is skipped when stopped, switched off or not set up; a step that raises leaves the tick's outcome alone.
- [ ] Run them; they fail.
- [ ] Implement.
- [ ] Run all four suites; they pass.
- [ ] Commit: `feat(factory): decisions, alerts and a daily digest go out by Telegram`

### Task 11: Telegram's set-up, live test, reader job and doctor lines

**Files:** `factory_telegram.py`, `factory_install.py`, `backlog.py`; tests in `new_product_backlog_factory_telegram_test.py`, `new_product_backlog_factory_install_test.py`, `new_product_backlog_factory_cli_test.py`. Digest section 10 and surprise 20.

**Consumes:** Tasks 8 to 10.

**Produces:**
- `factory telegram <path> setup | test | status | install | uninstall | poll`.
  - `telegram.setup(backlog_path, ask=input, secret_in=getpass.getpass, out=print, now=None, wait_seconds=120)`: refuses while another reader holds the lock ("the reader job is running: run `factory telegram <path> uninstall` first"). Reads the token without showing it; `getMe` (a refusal says the token was not accepted, without echoing it); says "Send any message to @<bot> now"; reads updates until a message arrives or the time is up; shows the sender's first name, username and id and asks "Is this you? [y/N]"; on yes writes the secret (sender id from `from.id`, chat id from `chat.id`, stored separately), stores the offset past that message, registers the project, and sends "Set-up is complete. Decisions from the backlog factory will arrive here." It prints the next steps: `install`, `test`, and `notify.telegram` in the settings.
  - `telegram.live_test(backlog_path, out=print, wait_seconds=60) -> list` of `{"name", "ok", "detail"}`: the bot answers `getMe`; a message with two buttons is sent; a button whose data is exactly 64 bytes is accepted and one of 65 is refused; the operator's press comes back and is acknowledged (read here when the reader lock is free, else taken from the reader's state, written by the reader job); the message is edited, and edited again unchanged (what the service answered is recorded); when the lock is free, two `getUpdates` calls at once (what the second one got is recorded). The facts are stored in the reader's state under `measured` with the date. Nothing in the output or the stored facts holds the token.
  - `status`: whether a bot is set up (its username), the secret file's mode, whether the reader job is loaded, this project's `notify` settings, the last send or read error, the measured facts.
  - `poll`: `telegram.poll()`.
- **The reader's launchd job** (one per computer): label `com.product-backlog.factory.telegram`; `ProgramArguments` `[python, <machine folder>/telegram-v1.py, <backlog path it was installed from>, <installed-from backlog.py>]`; `KeepAlive` true, `ThrottleInterval` 30, `RunAtLoad` true, `ProcessType` `Background`; the log is `<machine folder>/telegram.log` (the poll loop trims it at its start with the tick's `_trim` limits); the environment is `job_env()`. The launcher `telegram-v1.py` carries the same `choose_copy` text as the tick's and execs `factory telegram <path> poll`. `LAUNCHER_SOURCE` must stay byte-identical (a test pins its sha256), so `LAUNCHER_VERSION` stays 1 and no installed tick job goes out of date; both launcher texts are built from one shared `choose_copy` block, and the existing test that runs both copies on the same cases covers the new one too. `install.install_reader(run=subprocess.run, home=None, backlog_path=...)` refuses when no bot is set up; `install.uninstall_reader(run, home)`; `install.reader_status(run, home) -> str`.
- `doctor`: a line `telegram`, present when this project's `notify.telegram` is `on` or a secret exists: ok "set up for @<bot>; the reader job is loaded" / ok with a note when the job is not installed ("each tick reads instead; answers can take up to <tickMinutes> minutes") / FAIL when notify is on and no bot is set up, or the secret's mode is not 0600. A line `stop-everywhere`, present and failing when the machine's stop file is set. Both come after `usage`.
- `factory status` prints `stopped by telegram for every factory on this computer` when that is the case, and a `telegram:` line when notify is on (set up or not; the last error).

- [ ] Write failing tests: set-up against the fake with scripted answers (yes; no; a wrong token; nobody writes in time; the reader lock held), with the secret, the offset and the registration checked and the token absent from everything printed; the live test's every line against the fake, both with the lock free and with a holder; `status`'s output; the reader plist's every key; install refuses without a secret, bootstraps with the fake `launchctl`, and uninstall removes it; the launcher runs a fake `backlog.py` with `["factory", "telegram", <path>, "poll"]`; `LAUNCHER_SOURCE`'s hash is unchanged; the doctor lines in each state and their place in the order; the CLI's six forms.
- [ ] Run them; they fail.
- [ ] Implement.
- [ ] Run all four suites; they pass.
- [ ] Commit: `feat(factory): set up a Telegram bot, try it, and run its reader under launchd`

### Task 12: Isolation, docs and the release

**Files:** `tests/new_product_backlog_factory_isolation_test.py`; `README.md`; `skills/new-product-backlog/SKILL.md`; `CLAUDE.md`; `docs/superpowers/specs/2026-12-14-agentic-factory-design.md`; `.claude-plugin/plugin.json`; `.claude-plugin/marketplace.json`.

**Produces:**
- The isolation test goes on past the review: questions and screen runs (fake runner), then one decision answered through each surface (the CLI's function with its commit, the server's route with a real committer, a Telegram press through `telegram.handle` against the fake). Another session's staged, unstaged and untracked files are untouched after each, and every path the new commits touched is in `prioritize.owned_paths(path)`.
- README and SKILL.md: a "Decisions" section for the operator (what the two runs do, the three modes and how to switch them, what a decision looks like, deadlines and one-way doors, precedents and how to retire one, changing an answer, the CLI forms) and a "Telegram" section (creating a bot with BotFather, `setup`, `install`, `test`, the settings, what a message contains and the `minimal` setting, `/stop` and that resuming is done on the Mac, what is stored where, that the feature has not yet been tried against the real service unless the release notes say otherwise).
- CLAUDE.md, under "The factory", a section "Decisions and Telegram" with the invariants a later change must keep: the screen writes no decision text; code applies the cap, the door rule and every citation; nothing settles a one-way door but the operator in the tab or the CLI; `factory_decisions` takes no lock and each caller takes it once; precedents are committed, never git-ignored, and their ids are never reused; the brief's sections live inside the factory block so no hash changes; a re-groom clears the decision records; the token lives in one file and is scrubbed from every error; one reader per computer, by lock; sending is level-triggered from the tick under the tick lock only; the machine's stop file fails closed and `resume` clears both; no test reaches Telegram, and the client refuses the real address under `BACKLOG_FACTORY_NO_REAL_RUNS`; `LAUNCHER_SOURCE` is pinned. Update the sentences that name where things live and the stage lists.
- The umbrella spec: the sub-project table's row 4 marked done in 0.16.0; its carried-forward table updated as the decisions spec's last section says.
- The three version fields at `0.16.0`, verified with the snippet in CLAUDE.md.

- [ ] Extend the isolation test; see it pass, and see it fail when a commit is made with a path outside the owned set (then undo that).
- [ ] Write the docs; bump the versions.
- [ ] Run all four suites and the version check; they pass.
- [ ] Commit: `docs(factory): decisions and Telegram, and release 0.16.0`

## After the last task

1. A whole-branch review on the most capable model, with the ledger's Minor findings.
2. The hand trial of the spec's "Testing" section: a throwaway clone, the front-half trial's `needs-decisions` items plus four seeded ones (a real open design choice, one a precedent answers, one with a door, one too vague), `factory tick` by hand with real runs on Opus, the entries, verdicts and decisions read. Fix what it shows.
3. The coordinator runs the four suites, pushes, installs the two pilot launchd jobs again, and sets `stages.questions.mode: report` for nibmate.
4. With the maintainer, interactively: create the bot with BotFather, `factory telegram <path> setup`, `install`, `test`, then `notify.telegram: on` for nibmate. The release notes record which Telegram facts the live test confirmed.
