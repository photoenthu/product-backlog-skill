# Questions, review cards and alerts a person can read at a glance: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A question asked before a build, a review card and every standing alert read as plain product-manager language. The questions run and the groom write in the voice. Code keeps what is well-formed, writes every headline, every "If you accept" sentence, every reason a decision waits and every alert as a ready-made sentence, and sends the same words to the Factory tab, the command line, doctor's notes and Telegram.

**Architecture:** `factory_asks.py` stays the one module that owns the words. It gains what is kept of a question entry and of a groom's ask (`kept_entry`, `kept_groom`), the sentences that say why a decision waits (`WAITS`, `waits`), the decision card and its lines (`decision_card`, `decision_lines`), the review card (`CARDS`, `card`) and the alerts (`ALERTS`, `alert`, `standing`). A question entry gains the optional fields `detail`, `says` and `notice`; a groom result gains the optional field `ask`. Nothing in them can fail a run. `factory.status` sends the ready-made words; the tab shows what it is sent. No gate, no route, no stage, no deadline rule and no alert key changes. The one decision this plan touches is the door check, which reads one more text (`detail`) and so can only find more doors.

**Tech Stack:** Python 3 standard library, plain ES5-flavoured JavaScript in one HTML file, git, the `claude` CLI (never started by a test)

**Spec:** `docs/superpowers/specs/2026-12-25-factory-asks-design.md`, its sections "The voice", "Part 2" and "Both parts". It is the authority on behaviour. "Settled while planning" at the end of this plan decides what the spec leaves open. Where this plan and the spec differ on anything else, stop and ask the controller. Part 1 of the spec shipped in 0.20.0 and is not changed by this plan.

**Builds on:** 0.20.0 (`main` at `a6144a6`). The release this plan makes is 0.21.0.

## Global Constraints

- Work directly on `main` of the clone the controller names. No branches, no pull requests. Never push: the controller pushes.
- Never `git stash`. Never `git add -A`, `git add .` or `git commit -a`. Add and commit by explicit path: `git add -- <paths>` then `git commit -m "<message>" -- <paths>`.
- End every commit message with a `Co-Authored-By:` line that names your own model.
- No test and no command starts a real `claude`, calls the real `launchctl`, reaches the network or runs the real `gh`. Every test module that imports the factory sets `BACKLOG_FACTORY_NO_REAL_RUNS` before the import. A test that ticks or touches a machine-folder file sets `BACKLOG_FACTORY_MACHINE_DIR` to a temporary directory, and one that makes work folders uses `support.temporary_work_dir`.
- A model is started in exactly one place, the one `Popen` in `factory_runner.run`, with its two callers. Nothing in this plan adds another.
- A handler's `next` runs inside `core.write_lock`: no git, no lock, nothing slow there. `factory_asks` runs no git, opens no file and takes no lock anywhere.
- **The words change no decision.** `factory_merge.gates`, `would_merge`, `decide`, every route, every stage change, `factory_intake._accept` and its plan, `factory_decisions._takes_defaults`, `_default_due`, `_close_doors`, `tick_step`, the cap on questions and `TOO_MANY` are untouched by this plan. The one exception is the next bullet. A task that finds it must change any other of them stops and asks the controller.
- **Nothing a model wrote and no plainer wording can take a door away.** `factory_decisions._door` reads `detail` beside the question, the context and the options' texts. It reads the `detail` the run wrote, also when that `detail` is then left out for its form. The item's recorded door still wins first. Code never makes a decision reversible that is one-way today.
- **One-way doors are settled only by the operator.** No sentence, no default and no Telegram button of this plan settles one.
- **The screen still writes no decision text.** `SCREEN_SCHEMA`, `screen_validate` and `screen_next` do not change. The screen reads the new fields as data and writes none of them.
- **A bad part is dropped part by part, never the run.** `questions_validate` reports no problem for `detail`, `says` or `notice`, whatever they hold. `groom_validate` reports no problem for `ask`, whatever it holds. No validator REQUIRES any new field. `core` stays strict about what is stored: the leniency is `asks.kept_entry` and `asks.kept_groom`, before the row is written. Nothing in this plan turns a questions run or a groom that passes today into a failed attempt.
- **The result schema given to the CLI holds shapes and no limits for these parts.** The new properties in `QUESTIONS_SCHEMA` and `GROOM_SCHEMA` carry a type and nothing else: no `required`, `enum`, `maxLength`, `minLength`, `maxItems`, `minItems` or `additionalProperties` on them or inside them. Measured on 2026-12-25: the CLI refuses a structured result that breaks a limit of the schema, and the run can end with no result. The prompt names the values and the limits; code enforces them.
- **No hash moves.** `detail` enters the brief only through `factory_decisions.sections` and `stages.with_sections`, inside the factory block. `stages.without_brief`, `basis.item`, `input_hash` and `intake.stale` give the same values for the same item before and after a `detail` is written. A test holds this.
- **Precedents keep the question and the answer as written.** `factory_precedents` does not change. `says` and `detail` never reach a precedent or the payload a run is given of one.
- **A Telegram message's key and its once-per-state rule never change, only its text.** `factory_decisions.digest` gains no field: not `context`, not `detail`, not `says`. The alert keys (`parked:<item>:<stageSince>`, `hold:<kind>:<since>`, `commit:<since>`, `pr:<item>:<since>`, `merge:<since>`) keep their form, and `MARKED_AFTER_QUIET` and the rule for which holds are sent stay.
- **`factory_asks` never raises on a row** and imports `core` and `factory_store` and nothing else of the factory. `T/new_product_backlog_factory_modules_test.py` holds this.
- **Every ready-made sentence is bounded for any row.** It is built with the module's own helpers (`_fill`, `_start`, `_end`, `_listed`, `_cause`, `_count`), holds its stated limit whatever the row holds, and says only what code knows.
- **The voice** (the spec's section of that name) binds every sentence an operator reads that this plan writes: everyday words, no factory word. The factory words are one tuple, `factory_asks.FACTORY_WORDS = ("one-way door", "door", "route", "hands-off", "gate", "hold", "triage", "groom", "screen", "stage", "class ")`. A test holds every template of `WAITS`, `CARDS` and `ALERTS`, and every other ready-made sentence this plan adds, free of them (case-folded, as whole words where the entry has no space at its end). A text code fills in from a record (a reason, a detail of a hold) is not a template and is shown as it is.
- **The tests that tie the tab to Python keep their promise.** `DeadlineWordingTest` still ties every sentence of `factory_notify.DEADLINE_TEXTS` to `dxDeadlineText`. `PullRequestWordingTest` and `AskLinesTabTest` still pass unchanged. A task that changes a sentence changes both sides in the same commit, and never loosens the test to make it pass.
- Text that reaches a row, an event, the pull request or Telegram is plain (`stages.plain_line_problem`; `factory_asks` uses `core.is_plain_line`, `store.plain_text`, `store.one_line` and its own check, since it may not import `factory_stages`) and bounded. Pull-request text goes through `factory_merge.safe`, and every line of the text starts with a mark code wrote (`LINE_STARTS`). What the command line prints from the backlog goes through `backlog._shown`. The tab puts text in `textContent`.
- `editor.html`: build DOM with `h()` and `textContent` only, never `innerHTML`; `function () {}`, no arrow functions; two-space indent; a pure helper sits between `// <name>` and `// </name>` and references nothing outside them.
- Python is the only writer of a backlog file. Row writes go through `core.set_factory` inside `core.write_lock`.
- No absolute path that names a home folder, no person's name, no email address of a person and no private repository name in any committed file.
- Docs, comments, prompts and messages: short plain sentences, no em dash, no dash used as punctuation.
- Exact names. The entry's new fields: `detail`, `says`, `notice`. The values of `notice`: `user`, `engineering`. The decision's new key: `detail`. The assumption's new keys: `detail`, `says`, `notice`. The groom result's new field and the groom record's new key: `ask`, with the keys `proposes` and `why`. The board entry's new keys: `ask` (the review card) and `questionsAsk` (the decision card). The status's new key: `alerts`. The one new prompt mark in use: `{voice}` (it exists; `questions.md` and `groom.md` gain it).
- Limits, all in `S/core.py`: `DETAIL_MAX` 400, `SAYS_MAX` 160, `GROOM_PROPOSES_MAX` 160, `GROOM_WHY_MAX` 300. Nothing is cut to fit: a text over its limit is left out. The limits of code's own sentences are in `S/factory_asks.py`: `WAITS_MAX` 300, `CARD_LINE_MAX` 300, `ALERT_MAX` 500.
- Every "replace this text" in this plan was cut from the code at `a6144a6` with the earlier tasks of this plan applied. Where an old text no longer matches because an earlier task came out differently, make the same change to the text as it now stands, keep the earlier task's change, and say so in your report. A count of tests a step expects is the count its writer saw; a different count with no failure is not a failure.
- TDD: write the failing test, see it fail, write the code, see it pass. Before every commit run the task's covering modules and read the result. Never pipe a test run into `tail` before `&&`. The controller runs all four suites after each task:
  `node tests/editor_filters.test.mjs && node tests/editor_prompts.test.mjs && node tests/parse_feature_cell.test.mjs && python3 -m unittest discover -s tests -p "*_test.py"`
- One module is run with `python3 -m unittest discover -s tests -p "<file name>"`, one class of it by adding `-k <ClassName>`.
- Tasks run in their number order, one at a time. Versions change only in Task 14. `backlog.py`'s `__version__` goes from `1.6` to `1.7` in Task 11 (the flag `--full` is added to `factory decisions`), with `SKILL.md`, `README.md`, `CLAUDE.md` and `test_version_flag`.

## Paths

Every path below is from the repository's root. `S/` stands for `skills/new-product-backlog/scripts/`, `T/` for `tests/`, `E` for `skills/new-product-backlog/templates/editor.html`.

## How the tasks fit

| # | Task | Makes, for later tasks |
|---|---|---|
| 1 | The records: limits, stored shapes, schema version 10 | `core.DETAIL_MAX`, `SAYS_MAX`, `NOTICES`, `GROOM_PROPOSES_MAX`, `GROOM_WHY_MAX`, `PLAIN_SCHEMA_VERSION`; rows with the new keys validate and need version 10 |
| 2 | What is kept of a question's entry and of a groom's ask | `asks.kept_entry`, `asks.kept_groom` |
| 3 | The questions run writes in the voice, and the door check reads the detail | `stages.voiced`; the result fields `detail`, `says`, `notice`; stored entries, decisions and assumptions that carry them |
| 4 | The exact meaning reaches the brief, the build, the review and the pull request | `decisions.detail_of`, `decisions.given`, `asks.joined`; brief lines with the detail; `detail` in the build's and the review's input; the pull request's detail lines |
| 5 | Why a decision waits, and the decision card | `asks.WAITS`, `asks.waits`, `asks.CARD_LINE_MAX`, `decisions.waits_text`, `asks.decision_card`, `asks.decision_lines`; the board entry's `questionsAsk` |
| 6 | The groom writes `ask` | the result field `ask`; `groom.ask` on the row |
| 7 | The review card | `asks.CARDS`, `asks.card`; the board entry's `ask` |
| 8 | The alerts | `asks.ALERTS`, `asks.STAGE_WORDS`, `asks.hold_facts`, `asks.alert`, `asks.standing`; `factory.hold_summary` from the table; the status's `alerts` |
| 9 | The alert readers in Python | `factory status`, doctor's notes, Telegram's alerts and the digest say the ready-made sentences |
| 10 | What a review was not shown, in everyday words | `asks.WITHHELD_WORDS`, `asks.withheld_words`; the `withheld` point of a pull request's ask says them |
| 11 | The command line's questions, and the context line on Telegram | `factory decisions [<id>] [--full]`; `__version__` 1.7; the decision message with its context line |
| 12 | The tab's questions and review cards, and the switch of the deadline sentences | `dxAskLines`; `dxDeadlineText` and `factory_notify.DEADLINE_TEXTS` in the voice; `fxReviewCard` without `REASONS`; `support.run_tab` |
| 13 | The tab says every alert in the server's words | the tab shows `status.alerts` |
| 14 | The isolation walk, the documents and release 0.21.0 | 0.21.0 |

Writers: A writes Tasks 1 to 5, B Tasks 6 to 10, C Tasks 11 to 14.

## Interfaces between tasks

A task's implementer sees only that task. These are the names every task uses, exactly.

**Task 1, in `S/core.py` and `skills/new-product-backlog/schema/product-backlog.schema.json`**

- `DETAIL_MAX = 400`, `SAYS_MAX = 160`, `NOTICES = ("user", "engineering")`, `GROOM_PROPOSES_MAX = 160`, `GROOM_WHY_MAX = 300`.
- `PLAIN_SCHEMA_VERSION = 10`, added to `SCHEMA_VERSIONS`. `_needs_version_10(factory)` is true when an entry of `questions.entries` holds `detail`, `says` or `notice`, when a decision holds `detail`, when an assumption holds `detail`, `says` or `notice`, or when `groom` holds `ask`. Version checks are cut at each version's own index, as for 9. The message becomes `schemaVersion: must be 1, 2, 3, 4, 5, 6, 7, 8, 9 or 10`. `set_factory` picks 10 when it is needed.
- `_validate_entry` accepts the optional `detail` (a plain line of at most `DETAIL_MAX`, `core.is_plain_line`), `says` (a plain line of at most `SAYS_MAX`) and `notice` (one of `NOTICES`).
- `_validate_decision` accepts the optional `detail`, same form.
- `_validate_assumptions`: an assumption has `question`, `answer` and `source` as today, and may have `detail`, `says` and `notice`, same forms, and no other key.
- `_validate_groom` accepts the optional `ask`: an object with at least one of `proposes` (a plain line of at most `GROOM_PROPOSES_MAX`) and `why` (a plain line of at most `GROOM_WHY_MAX`), and no other key.
- Anything else is a validation problem of the row. The JSON schema says the same shapes and lists version 10.

**Task 2, in `S/factory_asks.py`**

- `ENTRY_PARTS = ("detail", "says", "notice")`.
- `kept_entry(entry) -> tuple`: `(entry_copy, dropped)`. The copy is the entry without each part of `ENTRY_PARTS` that Task 1's shape would refuse. Every other key is returned as it is. `dropped` is the list of the names left out, in `ENTRY_PARTS`' order. An entry that is not an object is returned as it is with `[]`. Never raises.
- `kept_groom(ask) -> tuple`: `(kept_ask_or_None, dropped)`. The kept ask holds `proposes` and `why`, each only when Task 1's shape accepts it, and is `None` when neither is kept. `dropped` counts every part left out; an `ask` that is not an object counts 1; an unknown key counts 1. The kept ask satisfies Task 1's shape exactly.
- Both use the module's `_plain(text, most)`.

**Task 3, in `S/factory_questions.py`, `S/factory_decisions.py`, `S/factory_stages.py`, `S/factory_prompts/`**

- `stages.voiced(name: str) -> str`: the text of prompt `name` with its `{voice}` line replaced by `voice.md`; a prompt without the line is returned as it is. `_questions_spec` uses it in place of `stages.prompt`.
- `QUESTIONS_SCHEMA`'s entry properties gain `"detail": {"type": "string"}`, `"says": {"type": "string"}`, `"notice": {"type": "string"}` and nothing else. They are not in `required`.
- `questions.md` gains one `{voice}` line and says what the spec's first three bullets of "A question before a build" say, with the limits and the two values of `notice`. It asks for `says` and `notice` on every entry, since code or the screen can turn any entry into an assumption. `VoiceTest`'s list of carriers gains `questions`.
- `questions_validate` reports no problem for the three fields, whatever they hold.
- `questions_next` stores `asks.kept_entry(entry)[0]` for each entry. Before that, for an entry whose `detail` is a string that `kept_entry` leaves out: when `doors.word_match(detail, door_list)` finds a door, the stored entry gets `"irreversible": True`. The `questions-listed` event gains `"dropped": <total parts left out>` when the total is above 0. A row that would leave less than `questions.DETAIL_ROOM` (4096 bytes) of its bound free with every `detail` (see "Settled while planning") is stored without them, each read for a door word first; when that is not enough, without every `says` and `notice` too. All of them are counted in `dropped`.
- `factory_decisions._door`: the texts matched gain `entry.get("detail") or ""`.
- `_decision` copies `detail` from the entry when it has one. `build` copies `detail`, `says` and `notice` onto an assumption at each of its three places, each only when the entry has it, but not `says` and `notice` when the screen's option is not the entry's recommended one. `dispute` copies the assumption's `detail` onto the decision it makes, and not `says` or `notice`.
- `screen.md`: the bullet that describes `entries` names the three fields as data. No screen code changes.

**Task 4, in `S/factory_decisions.py`, `S/factory_asks.py`, `S/factory_build.py`, `S/factory_review.py`, `S/factory_merge.py`, `S/factory_prompts/review.md`**

- `decisions.sections`: a line ends with ` Detail: <detail>` when the record has one: `<question> Answer: <answer> (<who>) Detail: <detail>` and `<question> Assumed: <answer> (<source>) Detail: <detail>`. A record without `detail` gives today's line exactly.
- `decisions.detail_of(record) -> str`: the record's `detail`, or `""`. `decisions.given(obj) -> {"decisions": [...], "assumptions": [...]}`: what the build's and the review's input hold, each object `{"question", "answer"}` and `"detail"` when the record has one. No other key.
- `asks.joined(question, answer) -> str`: one space after a question that ends with `?`, else a colon and a space.
- `review.md` says each decision and assumption comes "with its `question`, its `answer` and, when it has one, its `detail`: the exact technical meaning". Its fixture under `T/fixtures/prompts_notes/` moves with it. `build.md`, `build_full.md` and the build agents' prompts do NOT change and their fixtures under `T/fixtures/prompts_0_18_1/` stay.
- `factory_merge._recorded`: a decision or an assumption with a `detail` gains one more line under it, `Detail: <detail>`, written through `say`. A question and its answer are joined by `asks.joined`, in the choices the build made too. A row with neither gives the text 0.19.0 gave; `DETAIL_0_19_0` keeps its promise for such a row.

**Task 5, in `S/factory_asks.py`, `S/factory_decisions.py`, `S/factory.py`**

- `asks.WAITS`: the sentences as data, with the keys `on`, `on-passed`, `on-stopped`, `report`, `report-passed`, `waits`, `doubted`, `door`, `door-stated`, `door-plain`. "Settled while planning" holds the exact texts. Marks: `{label}`, `{when}`, `{name}`, `{cause}`.
- `asks.waits(key, label="", when="", door=None) -> str`: the sentence of `key`, filled and bounded by `WAITS_MAX`. `door` is the row's door record (`{"name", "matched"}`) or `None`. The key `door` without a `matched` text on the record is said as `door-plain`. An unknown key, or a sentence whose option or time is missing, gives the `waits` sentence. Never raises.
- `factory_notify` does not change here. `DEADLINE_TEXTS`, `DOOR_END` and the page's `dxDeadlineText` change together, in Task 12.
- `decisions.waits_text(item, decision, cfg, now, when, stopped=False) -> dict`: `{"key": <a key of WAITS>, "text": <the sentence>, "clock": bool}`. `when` is the decision's deadline as the caller shows a time; with `""` it is said in UTC as `YYYY-MM-DD HH:MM UTC`. `clock` is true when the sentence changes with the time (`on`, `on-passed`, `on-stopped`, `report`, `report-passed`). It chooses the key by the rules `deadline_text` and `_takes_defaults` hold today, and reads the door from the decision and from `factory.triage.door` of the row: `door-stated` when the decision's door is `decisions.STATED`, `door` when the row's record has the name the decision's door has and a `matched` text, else `door-plain`. A reversible decision at `decide` on a row with a recorded door is said as a door too.
- `asks.decision_card(item, waits) -> dict | None`: `None` when the row has no open decision and no assumption. Else exactly the keys:
  - `headline`: while the item is at `decide`, `"One question needs your answer before this can be built"` or `"<n> questions need your answer before this can be built"`; at any other stage, or with no readable stage, `"One question on this item is still open"` or `"<n> questions on this item are still open"`; `""` with none open.
  - `open`: for each open decision `{"id", "context", "question", "options": [{"key", "label", "leadsTo", "recommended": bool}], "waits": str, "clock": bool, "detail": str}`. `waits` and `clock` come from `waits[<decision id>]` (`{"text", "clock"}`), `""` and `False` when absent.
  - `goes`: `"The factory will go ahead on these unless you say otherwise"`; `""` with no assumption.
  - `user` and `engineering`: lists of `{"index": int, "text": str, "question": str, "answer": str, "detail": str}`. `index` is the assumption's place in the stored list, from 0. An assumption is in `user` when its `notice` is `user` and it has a `says`; then `text` is its `says`. Every other one is in `engineering`, and its `text` is its `says` when it has one, else `asks.joined(question, answer)`. `question` is as stored.
- `asks.decision_lines(card, full=False) -> list`: the card as `[kind, text]` pairs in display order. Kinds: `head` (the headline), `context`, `question`, `option` (`a) <label>`, the stored key, with `  (recommended)` after the recommended one), `leads`, `waits`, `head` (the `goes` line), `count` (`What users will notice (2)`, `Engineering choices (5)`), `says` (`- <text>`), `detail`. Without `full`: no `detail` line, and the engineering choices are the `count` line only. With `full`: each open decision's `detail` after its `waits`, every engineering `says` line, and each assumption's `detail` under its line. A section with nothing in it has no line. Never raises; `[]` for a non-object.
- `factory.status`: a board entry with an open decision or an assumption gains `"questionsAsk": asks.decision_card(row, waits)`, with `waits` from `decisions.waits_text` for each open decision and `when` in UTC as the tab shows a time.

**Task 6, in `S/factory_stages.py`, `S/factory_prompts/groom.md`**

- `GROOM_SCHEMA["properties"]["ask"] = {"type": "object", "properties": {"proposes": {"type": "string"}, "why": {"type": "string"}}}` and nothing else. Not in `required`.
- `groom.md` gains one `{voice}` line and asks for `ask`: `proposes`, one sentence of at most 160 characters that says what the factory suggests; `why`, at most 300, the reason in everyday words. `_groom_spec` uses `stages.voiced("groom")`. `VoiceTest`'s list of carriers gains `groom`.
- `groom_validate` reports no problem for `ask`, whatever it holds.
- `groom_next`, when the result holds the key `ask`: `kept, dropped = _kept_ask(...)`, which is `asks.kept_groom` and leaves out the whole ask when the row would keep less than `stages.ASK_ROOM` (4096 bytes) of its bound free with it; `record["ask"] = kept` when `kept` is not `None`; the `groomed` event gains `"dropped": dropped` when `dropped` is above 0 (the same key as the `questions-listed` event's).

**Task 7, in `S/factory_asks.py`, `S/factory.py`**

- `asks.CARDS`: `{<review reason>: {"headline": <template>, "accept": <template or None>}}` for the twelve reasons `groom-report`, `groom-pending`, `groom-done`, `groom-retire`, `groom-split`, `groom-merge`, `triage-report`, `triage-not-evaluated`, `triage-send-back`, `triage-sent-back-again`, `too-many-questions`, `build-blocked`. `asks.CARD_ORDER`: the same twelve, the order in which a card with several reasons picks its headline. `asks.CARD_NOTES`: the note sentences (`split-flag`, `merge-flag`, `refused-flag`, and one for each case the card can see in which Accept is refused: `too-many-questions`, `build-blocked`, `parts`, `changed`, `changed-text`, `no-basis`, `no-target`, `nothing`, `no-plan`). `asks.CARD_UNKNOWN` and `asks.ID_SHOWN` (20) stand beside them. "Settled while planning" holds the exact texts.
- `asks.card(item, plan=None, stale=None) -> dict | None`: `None` when the row has no `review` record. Else exactly `{"headline": str, "proposes": str | None, "why": str | None, "accept": str | None, "notes": [str]}`. `headline` is code's, from the first of the card's reasons in `CARD_ORDER`; a card with no known reason gets `asks.CARD_UNKNOWN`, `"This item needs your decision before the factory goes on."`. `proposes` and `why` are the stored `groom.ask`'s, only for a card whose headline reason starts with `groom-`. `accept` is the "If you accept" sentence, `None` where Accept is refused. `stale` is what `intake.stale` answered for the row. `notes` holds the other reasons' headlines (never `triage-report`'s), then the door sentence from `plan` (what `intake.one_click_plan(item, cfg)` returned, or `None`), then any reason Accept cannot be used. Each text is bounded by `CARD_LINE_MAX`. Never raises.
- `factory.status`: every board entry at `decide` whose row has a `review` record gains `"ask": asks.card(row, plan, entry["stale"])`. No other stage keeps such a record. `oneClickDoor`, `oneClickDoorCarried` and `oneClickDoorNote` are sent as today.
- `intake.door_sentence` and the refusal `_accept` raises do not change: the first is what the door check reads in the notes.

**Task 8, in `S/factory_asks.py`, `S/factory.py`**

- `asks.ALERTS`: `{<kind>: <template>}` for the kinds `hold-login`, `hold-limit`, `hold-start`, `hold-service`, `hold-model`, `hold-api-billing`, `hold-overage`, `hold-connectors`, `hold-unverified`, `hold-other`, `parked`, `parked-other`, `commit`, `merge`, `not-now`, `main-behind`, `stopped`, `stopped-everywhere`, `off`. "Settled while planning" holds the exact texts.
- `asks.STAGE_WORDS`: `{<stage>: <everyday words>}`, for example `"build": "building it"`; used wherever a sentence would name a stage.
- `asks.hold_facts(hold) -> dict`: `{"detail", "model", "item", "job", "next", "leave": bool}`, the facts of a hold's record for `alert`. `job` is the daily job whose own run raised it.
- `asks.alert(kind, facts, most=ALERT_MAX) -> str`: the entry of `kind` filled from `facts` and bounded by `most`; a hold the factory ends by itself adds the clauses of `asks.ALERT_CLAUSES`. Facts: a hold's are `hold_facts`'; `parked` and `parked-other` `{"id", "name", "reason"}`, the name at most `asks.NAME_SHOWN` (80) characters (the form `<stage> failed N times: <why>` is read from `reason`, code's own form; any other reason is `parked-other`); `commit` and `merge` `{"reason"}`; `not-now` `{"stage", "detail"}`; `main-behind` `{"count", "reason"}`; `stopped` and `stopped-everywhere` `{"by"}`; `off` `{}`. A missing fact leaves its clause out, and a missing reason or detail reads `asks.REASONLESS`. An unknown kind gives `asks.ALERT_UNKNOWN`, `"Something about the factory needs a look. Run factory doctor."`. Never raises.
- `asks.standing(like, most=ALERT_MAX) -> list`: every standing state of a status (or of a record shaped like one) as `[{"kind", "key", "text", "item"}]`, in the order: off, stopped, the hold, commit, merge, main behind, each not-now, each parked row. `key` is Telegram's key for the state where it has one, in its form of today, else `<kind>` or `<kind>:<stage>`. `item` is the item's id or `None`. Never raises.
- `factory.hold_summary(hold, cfg)` keeps its signature and returns `asks.alert` for the hold's kind, with `hold_facts(hold)`. `cfg` is no longer read.
- `factory.status` gains `"alerts": asks.standing(<the status>)`.

**Task 9, in `S/backlog.py`, `S/factory_install.py`, `S/factory_notify.py`**

- `backlog._factory_lines`: the head line and the lines for a failed commit, a set-aside stage, the merge step and `main` print the texts of `status["alerts"]`, with since when and when it was last checked beside them. There is no line for a parked item. States that are not in `ALERTS` keep their lines.
- `factory_install`: the notes for a set-aside stage, the merge fault, `main` behind, the hold and the refused commit say the same sentence; what doctor adds (since when, how to check it, the remote's name) stands beside it.
- `factory_notify.alerts(like)`: each alert's text is the sentence of `asks.standing(like)` with the same key; at the detail `minimal` the short texts stay. Which states are sent, and each key, do not change. `HELD_END` goes. `_faults(like, said)` and `digest_text` use the same sentences for what needs the operator, each of at most `factory_notify.FAULT_MAX` (300) characters; the digest keeps its form, and a parked item stays one short line there (`<id> <name>: has stopped.`).

**Task 10, in `S/factory_asks.py`**

- A follow-up of 0.20.0, on Part 1's surface. `reviewed.withheld` holds texts `factory_review.change_view` wrote for a model and a log (`cut: 1 file(s) with lines cut at 2000 characters: CLAUDE.md`), and the ask's `withheld` point shows them as they are after "What it missed: ".
- `asks.WITHHELD_WORDS`: a pattern and a template for each form `change_view` writes (`binary`, `cut`, the five `left out` forms, `not listed`). "Settled while planning" holds the exact texts.
- `asks.withheld_words(text) -> str`: the stored text said in everyday words: the count and the names are read from the stored text (which may have been cut at `core.WITHHELD_TEXT_MAX`), and a text in no known form is returned as it is, one plain line. Never raises.
- The facts of the `withheld` concern keep `what` as stored (the review's input and the rows do not change); `asks._sentence` passes each text through `withheld_words` when it fills the point. `factory_review.py` does not change, and neither does anything the review is given.
- The tab's detail, `factory prs --full` and the pull request's fold show the stored texts as today.

**Task 11, in `S/backlog.py`, `S/factory_notify.py`**

- `factory decisions <path> [<id>] [--full]`: under an item's first line, the lines of `asks.decision_lines(card, full)`, with `card` built as `factory.status` builds `questionsAsk` and `when` as the command line shows a time. The door check of today stays (`backlog._decision_card`): at `decide`, a reversible decision of an item that has a door today says `asks.waits("door", door=<that record>)`. A question carries its id and an assumption the number `index + 1`. The earlier answer a decision was matched with (`backlog._suggested_line`) and, with `--full`, an assumption's source (`backlog._source_line`) are printed beside them. The settled decisions, the hint to continue and `--json` stay as they are. `--full` prints a long line whole: the cut of `backlog._shown` does not apply to a line of a decision or of an assumption there (and no longer to those lines of `factory prs --full`): `backlog._shown(value, most=SHOWN_MAX)`, with `None` for no cut; a line is still one line of plain text.
- `__version__ = "1.7"`.
- In `T/new_product_backlog_factory_cli_test.py` the tuple of words the short `factory prs` output must not hold lists `"left out (docs"`, which no code prints since 0.20.0: replace it with a text `--full` does print, so the assertion means something again.
- `notify.decision_text`: at the detail that sends the question, one line with the decision's `context` stands before the question. When the message is too long, the context is left out first, then each `leadsTo`, then the item's name, as today. The closing sentences stay as they are here: Task 12 changes them. The detail `minimal` is unchanged. `decision_buttons`, `plan` and `digest` do not change.

**Task 12, in `E`, `S/factory_notify.py`, `T/editor_prompts.test.mjs`, `T/support.py`, `T/new_product_backlog_factory_cli_test.py`, `T/new_product_backlog_factory_notify_test.py`, `T/new_product_backlog_factory_tick_test.py`**

- `dxAskLines(card, full)`: between `// <dxAskLines>` and `// </dxAskLines>`, returns the same pairs as `asks.decision_lines` for the same card. `DecisionLinesTabTest` runs both on the same cases through node and compares them.
- One commit switches the deadline sentences: `factory_notify.DEADLINE_TEXTS = {key: asks.WAITS[key] for key in ("on", "on-passed", "report", "report-passed", "waits", "doubted")}`, `deadline_text` as it is, `DOOR_END` gone (a flagged decision's message says the sentence of `decisions.waits_text`, then `NO_BUTTONS_END`), and the page's helper.
- `dxDeadlineText` says the six sentences of `DEADLINE_TEXTS` and the `on-stopped` and `door-plain` sentences. `dxCards(board, nowMs, mode, waits, deadlineText, askLines)` is handed the two helpers and builds its card from `questionsAsk` when the entry has one; a line whose `clock` is true is worded by `dxDeadlineText` and refreshed on the clock as today; a line whose `clock` is false shows the sent `waits`. The engineering choices and every `detail` sit in closed `details` elements. Disputing an assumption still sends its stored `question`.
- The card's one selector shows everyday words for its three values, which stay as they are when sent: `hands-off` "The factory merges it", `operator-merges` "You merge it", `needs-decisions` "Ask me questions first". The tag that says the groom's verdict ("Groom verdict: split", "No groom verdict") goes: the headline says it. The form that disputes an assumption shows the assumption's stored `question` and its `detail` before it is sent.
- In `T/support.py`: `run_tab(helpers, call, cases)` runs the page's helpers through node, and `requires_node` skips without it.
- `REASONS` is removed. `fxReviewCard` returns `headline`, `proposes`, `why`, `acceptLine` and `notes` from `entry.ask`, and `route.words`; `reasons`, `verdictText` and `acceptNote` go, and every key that drives a control stays. A split or a merge whose `ask.accept` is `null` has no Accept. `CardWordsTabTest` holds that the tab's text holds no sentence of `asks.CARDS` and that `fxReviewCard` returns what it is sent.

**Task 13, in `E`, `T/editor_prompts.test.mjs`, `T/new_product_backlog_factory_cli_test.py`**

- `factoryHealth(status, nowMs)`, `fxParkedRows(board, alerts)` (its rows have `text` in place of `reason`), `fxNotNowLines(notNow, alerts)`, `fxMergeErrorText(alerts)` and `fxMainText(main, alerts)` show the text of the entry of `status.alerts` for their state. `AlertsTabTest` runs them through node on statuses built in Python and compares each text with `asks.alert`'s. The states that are not in `ALERTS` keep the tab's own lines.

**Task 14**

- `FullDayIsolationTest`: its fake results gain `detail`, `says`, `notice` and a groom `ask`; the walk checks the stored records, the brief's lines, the build's input and the three new status keys.
- `CLAUDE.md`, `README.md`, `SKILL.md`; the spec gains its "Settled while planning" and "Settled while building" lists for Part 2.
- `.claude-plugin/plugin.json` `version`, `.claude-plugin/marketplace.json` `metadata.version` and `plugins[0].version`: `0.21.0`.

## What a task may not assume

- A row written before this release has no `detail`, `says`, `notice` or `groom.ask`. Every function gives a complete card for it from the question, the answer, the summary and the ready-made sentences. A backlog at schema version 9 stays at 9 until a row needs 10.
- Any entry can become an assumption: the screen can turn an open question into one, and an entry answered from a file, a commit or an item becomes one without a verdict. `says` and `notice` are read wherever an assumption is made, not only on entries of the kind `assumption`.
- An assumption with no `notice` is not hidden. It is counted with the engineering choices, and the tab and `--full` show it.
- The item's door found today is not on the decision. `waits_text` reads the decision's own `door` and the row's `factory.triage.door`; it runs no door check of its own.
- `factory.status` runs on every request of the tab: `decision_card`, `card`, `alert` and `standing` must be cheap (no git, no file).
- The tab's clock is the browser's. Python cannot send a sentence that says a time has passed and trust it to stay true: such a line carries `clock` and the tab words it.
- A server older than the tab is not supported, and neither is the reverse: the tab and the scripts ship together. No fallback table of sentences stays in the tab.
- `plan["refusal"]` and `intake.door_sentence` hold factory words on purpose. They are not shown on the card as they are; the card's note is `asks.CARD_NOTES`'.
- A hold's `detail`, a parked row's reason and a set-aside stage's `detail` are texts code or a tool wrote for another reader. They are shown inside the ready-made sentence, bounded, and are not rewritten.
- A Telegram message that was sent before the upgrade is not sent again because its words changed: the keys and the digest do not move.

---

### Task 1: The records: limits, stored shapes, schema version 10

**Files:**
- Modify: `S/core.py` (`SCHEMA_VERSIONS`, line 39; the constants after `ASK_ABOUT`, line 211; `_validate_groom`, line 481; `_validate_entry`, line 662; `_validate_decision`, line 698; `_validate_assumptions`, line 761; `validate`, line 1229; `set_factory`, line 1448; new `_validate_groom_ask`, `_line_problems`, `_part_problems`, `_needs_version_10`)
- Modify: `skills/new-product-backlog/schema/product-backlog.schema.json` (the version list; the groom record; an entry, a decision, an assumption)
- Test: `T/new_product_backlog_factory_row_test.py`, `T/new_product_backlog_core_test.py`, `T/new_product_backlog_schema_test.py`

**Interfaces:**
- Consumes: nothing from this plan. From the code of today: `core.is_plain_line(text, most)`, `core._object_problems`.
- Produces, in `core`:
  - `PLAIN_SCHEMA_VERSION = 10`, the last of `SCHEMA_VERSIONS`.
  - `DETAIL_MAX = 400`, `SAYS_MAX = 160`, `NOTICES = ("user", "engineering")`, `GROOM_PROPOSES_MAX = 160`, `GROOM_WHY_MAX = 300`.
  - `_needs_version_10(factory) -> bool`.
  - `_validate_groom_ask(ask, p) -> list` and `_part_problems(record, p) -> list` (Task 2's tests ask them).
  - Rows with the new keys validate: an entry of `questions.entries` with `detail`, `says`, `notice`; a decision with `detail`; an assumption with `detail`, `says`, `notice`; a groom record with `ask`.

**What this does and why.** The questions run and the groom will write a few more texts (the spec's "A question before a build" and "The review card"). They are stored on the row, so `core` and the JSON schema must know them first. A plugin older than 0.21.0 does not know them. So a file that holds one says schema version 10, and an older copy then reports an unsupported version and not a damaged file.

`core` is strict on purpose: it refuses a text over its limit or with a line break. The leniency towards a model is Task 2's (`asks.kept_entry`, `asks.kept_groom`), before a row is written.

**What must not change.**
- The older versions' own checks. `validate` cuts `SCHEMA_VERSIONS` at each version's own index, never from the end. The new check is added after the one for version 9, and the others stay as they are.
- A row with none of the new keys stays at the version it has. A version is never lowered.
- `core.FACTORY_RECORD_KEYS` and the other key tuples. The new texts are parts of records that exist (`questions`, `decisions`, `assumptions`, `groom`), not records of their own.

- [ ] **Step 1: Write the failing tests for the rows.**

The first edits move six tests that name today's last version from 9 to 10, and the sentence that lists the versions. The last one adds `PlainRecordsTest`. It uses the helpers this module already has.

Edits of `tests/new_product_backlog_factory_row_test.py`, top to bottom. Each old text occurs once in the file.

1. (line 35) Replace

```python
        for version in (0, 10, "5", None):
            problems = core.validate({"schemaVersion": version, "items": []})
            self.assertIn("schemaVersion: must be 1, 2, 3, 4, 5, 6, 7, 8 or 9", problems)
        for version in (3, 4, 5, 6, 7, 8, 9):
```

with

```python
        for version in (0, 11, "5", None):
            problems = core.validate({"schemaVersion": version, "items": []})
            self.assertIn("schemaVersion: must be 1, 2, 3, 4, 5, 6, 7, 8, 9 or 10", problems)
        for version in (3, 4, 5, 6, 7, 8, 9, 10):
```

2. (line 127) Replace

```python
        self.assertEqual(core.SCHEMA_VERSIONS, (1, 2, 3, 4, 5, 6, 7, 8, 9))
        self.assertEqual(core.FRONT_HALF_SCHEMA_VERSION, 3)
```

with

```python
        self.assertEqual(core.SCHEMA_VERSIONS, (1, 2, 3, 4, 5, 6, 7, 8, 9, 10))
        self.assertEqual(core.FRONT_HALF_SCHEMA_VERSION, 3)
```

3. (line 865) Replace

```python
        self.assertEqual(core.SCHEMA_VERSIONS, (1, 2, 3, 4, 5, 6, 7, 8, 9))
        self.assertEqual(core.BUILD_METHODS, ("direct", "full"))
```

with

```python
        self.assertEqual(core.SCHEMA_VERSIONS, (1, 2, 3, 4, 5, 6, 7, 8, 9, 10))
        self.assertEqual(core.BUILD_METHODS, ("direct", "full"))
```

4. (line 1057) Replace

```python
        self.assertEqual(core.SCHEMA_VERSIONS, (1, 2, 3, 4, 5, 6, 7, 8, 9))
        self.assertEqual(core.CHECKS_FAILED_SCHEMA_VERSION, 7)      # 0.18.1's stays
```

with

```python
        self.assertEqual(core.SCHEMA_VERSIONS, (1, 2, 3, 4, 5, 6, 7, 8, 9, 10))
        self.assertEqual(core.CHECKS_FAILED_SCHEMA_VERSION, 7)      # 0.18.1's stays
```

5. (line 1203) Replace

```python
        data["schemaVersion"] = 10
        self.assertEqual(core.validate(data),
                         ["schemaVersion: must be 1, 2, 3, 4, 5, 6, 7, 8 or 9"])
        with self.assertRaises(core.BacklogError) as caught:
            core.set_factory(data, "BL-001", dict(F))
        self.assertIn("schemaVersion: must be 1, 2, 3, 4, 5, 6, 7, 8 or 9", str(caught.exception))
```

with

```python
        data["schemaVersion"] = 11
        self.assertEqual(core.validate(data),
                         ["schemaVersion: must be 1, 2, 3, 4, 5, 6, 7, 8, 9 or 10"])
        with self.assertRaises(core.BacklogError) as caught:
            core.set_factory(data, "BL-001", dict(F))
        self.assertIn("schemaVersion: must be 1, 2, 3, 4, 5, 6, 7, 8, 9 or 10", str(caught.exception))
```

6. (line 1233) Replace

```python
        self.assertEqual(core.SCHEMA_VERSIONS, (1, 2, 3, 4, 5, 6, 7, 8, 9))
        self.assertEqual(core.INSTRUCTIONS_SCHEMA_VERSION, 8)       # 0.19.0's stays
```

with

```python
        self.assertEqual(core.SCHEMA_VERSIONS, (1, 2, 3, 4, 5, 6, 7, 8, 9, 10))
        self.assertEqual(core.INSTRUCTIONS_SCHEMA_VERSION, 8)       # 0.19.0's stays
```

7. (line 1348) Replace

```python
if __name__ == "__main__":
```

with

```python

DETAIL = "Which hook runs `python3 app.py build` after a sync: post-commit or the timer?"
SAYS = "The dashboard refreshes right after a sync."
PARTS = {"detail": DETAIL, "says": SAYS, "notice": "user"}
GROOM_ASK = {"proposes": "Close it: the export button is already there.",
             "why": "It came in with the history page last month."}
NEEDS_10 = ("schemaVersion: must be 10 when a question, a decision or an assumption has detail, "
            "says or notice, or a groom record has ask")


class PlainRecordsTest(unittest.TestCase):
    """The words of 0.21.0 (detail, says and notice on a question, a decision
    or an assumption, and groom.ask) need schema version 10: a plugin older
    than that knows none of the keys, and must report an unsupported version,
    not a damaged file."""
    set = DecisionRecordsTest.set
    refused = DecisionRecordsTest.refused

    def entries(self, **parts):
        return {"questions": _with(QUESTIONS, entries=[dict(ENTRY, **parts)])}

    def carriers(self):
        """(what, a record that needs version 10 for one key alone)."""
        for key, value in PARTS.items():
            yield f"entry {key}", self.entries(**{key: value})
            yield f"assumption {key}", {"assumptions": [ASSUMPTIONS[0],
                                                        dict(ASSUMPTIONS[1], **{key: value})]}
        yield "decision detail", {"decisions": [dict(DECISIONS[0], detail=DETAIL), DECISIONS[1]]}
        for key, value in GROOM_ASK.items():
            yield f"groom ask {key}", {"groom": dict(G, ask={key: value})}

    def test_the_version_and_the_limits(self):
        self.assertEqual(core.PLAIN_SCHEMA_VERSION, 10)
        self.assertEqual(core.SCHEMA_VERSIONS, (1, 2, 3, 4, 5, 6, 7, 8, 9, 10))
        self.assertEqual(core.ASK_SCHEMA_VERSION, 9)        # 0.20.0's stays
        self.assertEqual((core.DETAIL_MAX, core.SAYS_MAX, core.GROOM_PROPOSES_MAX,
                          core.GROOM_WHY_MAX), (400, 160, 160, 300))
        self.assertEqual(core.NOTICES, ("user", "engineering"))

    def test_each_new_key_moves_the_file_to_version_10(self):
        for what, records in self.carriers():
            with self.subTest(what=what):
                data = self.set(**records)
                self.assertEqual(data["schemaVersion"], 10)
                self.assertEqual(core.validate(data), [])
                for older in range(1, 10):
                    data["schemaVersion"] = older
                    self.assertEqual(core.validate(data).count(NEEDS_10), 1, older)

    def test_without_a_new_key_nothing_moves(self):
        self.assertEqual(self.set(**DECISION_RECORDS, **GOOD_RECORDS)["schemaVersion"], 4)
        self.assertEqual(self.set(reviewed=dict(REVIEWED, ask=ASK))["schemaVersion"], 9)

    def test_a_version_is_never_lowered(self):
        data = self.set(groom=dict(G, ask=GROOM_ASK))
        core.set_factory(data, "BL-001", dict(F, groom=dict(G)))
        self.assertEqual(data["schemaVersion"], 10)
        core.set_factory(data, "BL-001", None)
        self.assertEqual(data["schemaVersion"], 10)
        self.assertEqual(core.validate(data), [])

    def test_the_older_versions_ask_for_what_they_asked_before(self):
        asked = self.set(reviewed=dict(REVIEWED, ask=ASK))          # needs 9, no more
        for version, wanted in ((8, [NEEDS_9]), (9, []), (10, [])):
            with self.subTest(needs=9, version=version):
                asked["schemaVersion"] = version
                self.assertEqual(core.validate(asked), wanted)
        plain = self.set(reviewed=dict(REVIEWED, ask=ASK), groom=dict(G, ask=GROOM_ASK))
        for version, wanted in ((4, [NEEDS_5, NEEDS_9, NEEDS_10]), (8, [NEEDS_9, NEEDS_10]),
                                (9, [NEEDS_10]), (10, [])):
            with self.subTest(needs=10, version=version):
                plain["schemaVersion"] = version
                self.assertEqual(core.validate(plain), wanted)

    def test_a_damaged_row_never_raises_in_the_version_check(self):
        for damaged in (None, [], "x", 5, {}, {"questions": None}, {"questions": []},
                        {"questions": {"entries": None}}, {"questions": {"entries": ["x", None]}},
                        {"decisions": "detail"}, {"decisions": [None, 5]}, {"decisions": 5},
                        {"assumptions": {"detail": 1}}, {"assumptions": ["says"]},
                        {"groom": "ask"}, {"groom": None}):
            with self.subTest(damaged=damaged):
                self.assertIs(core._needs_version_10(damaged), False)

    def test_limits_are_inclusive(self):
        most = {"detail": "d" * 400, "says": "s" * 160, "notice": "engineering"}
        data = self.set(questions=self.entries(**most)["questions"],
                        decisions=[dict(DECISION, detail="d" * 400)],
                        assumptions=[dict(ASSUMPTIONS[0], **most)],
                        groom=dict(G, ask={"proposes": "p" * 160, "why": "w" * 300}))
        self.assertEqual(core.validate(data), [])

    def test_a_text_one_past_its_limit_or_not_plain_is_refused(self):
        entry, decision, assumption = (
            lambda key, value: ("questions", self.entries(**{key: value})["questions"]),
            lambda key, value: ("decisions", [dict(DECISION, **{key: value})]),
            lambda key, value: ("assumptions", [dict(ASSUMPTIONS[0], **{key: value})]))
        for record, key, most in ((entry, "detail", 400), (decision, "detail", 400),
                                  (assumption, "detail", 400), (entry, "says", 160),
                                  (assumption, "says", 160)):
            for bad in ("x" * (most + 1), "", "  ", "two\nlines", "a\u202eb", "a\ud800b", "```",
                        None, 5, ["x"]):
                with self.subTest(key=key, bad=repr(bad)[:20]):
                    self.assertIn(f"[0].{key}: must be a plain line of 1 to {most} characters",
                                  self.refused(*record(key, bad)))
        for bad in ("", "User", "operator", None, 5, ["user"], True):
            for record in (entry, assumption):
                with self.subTest(notice=bad):
                    self.assertIn("[0].notice: must be one of user, engineering",
                                  self.refused(*record("notice", bad)))
        for key, most in (("proposes", 160), ("why", 300)):
            for bad in ("x" * (most + 1), "", "a\tb", None, 5):
                with self.subTest(key=key, bad=repr(bad)[:20]):
                    self.assertIn(f"groom.ask.{key}: must be a plain line of 1 to {most} "
                                  "characters", self.refused("groom", dict(G, ask={key: bad})))

    def test_a_shape_that_is_not_the_records_is_refused(self):
        self.assertIn("unknown field(s): says",
                      self.refused("decisions", [dict(DECISION, says=SAYS)]))
        self.assertIn("unknown field(s): notice",
                      self.refused("decisions", [dict(DECISION, notice="user")]))
        self.assertIn("assumptions[0]: must have question, answer and source, and may have "
                      "detail, says and notice",
                      self.refused("assumptions", [dict(ASSUMPTIONS[0], extra=1)]))
        self.assertIn("groom.ask: must have at least one of proposes, why",
                      self.refused("groom", dict(G, ask={})))
        self.assertIn("groom.ask: unknown field(s): extra",
                      self.refused("groom", dict(G, ask=dict(GROOM_ASK, extra=1))))
        for bad in (None, [], "x", 5):
            with self.subTest(ask=bad):
                self.assertIn("groom.ask: must be an object",
                              self.refused("groom", dict(G, ask=bad)))


if __name__ == "__main__":
```

Edit of `tests/new_product_backlog_core_test.py`. The old text occurs once in the file.

(line 85) Replace

```python
        problems = core.validate({"schemaVersion": 10, "items": []})
        self.assertIn("schemaVersion: must be 1, 2, 3, 4, 5, 6, 7, 8 or 9", problems)
```

with

```python
        problems = core.validate({"schemaVersion": 11, "items": []})
        self.assertIn("schemaVersion: must be 1, 2, 3, 4, 5, 6, 7, 8, 9 or 10", problems)
```

- [ ] **Step 2: Write the failing test that ties the JSON schema to `core`.**

Edits of `tests/new_product_backlog_schema_test.py`, top to bottom. Each old text occurs once in the file.

1. (line 60) Replace

```python
                          "pending", "basis"})
```

with

```python
                          "pending", "basis", "ask"})
```

2. (line 168) Replace

```python
        self.assertEqual(SCHEMA["properties"]["schemaVersion"]["enum"][-1],
                         core.ASK_SCHEMA_VERSION)
```

with

```python
        self.assertIn(core.ASK_SCHEMA_VERSION, SCHEMA["properties"]["schemaVersion"]["enum"])

    def test_the_plain_words_match_core(self):
        # What 0.21.0 added: detail, says and notice, and the groom's ask.
        props = ITEM["properties"]["factory"]["properties"]
        line = lambda most: {"type": "string", "minLength": 1, "maxLength": most}  # noqa: E731
        entry = resolve(props["questions"]["properties"]["entries"]["items"])
        decision = resolve(props["decisions"]["items"])
        assumption = resolve(props["assumptions"]["items"])
        for name, record, keys in (("entry", entry, ("detail", "says", "notice")),
                                   ("decision", decision, ("detail",)),
                                   ("assumption", assumption, ("detail", "says", "notice"))):
            shapes = {"detail": line(core.DETAIL_MAX), "says": line(core.SAYS_MAX),
                      "notice": {"type": "string", "enum": list(core.NOTICES)}}
            for key in keys:
                with self.subTest(record=name, key=key):
                    self.assertEqual(record["properties"][key], shapes[key])
                    self.assertNotIn(key, record["required"])
        self.assertEqual(props["groom"]["properties"]["ask"], {
            "type": "object", "additionalProperties": False, "minProperties": 1,
            "properties": {"proposes": line(core.GROOM_PROPOSES_MAX),
                           "why": line(core.GROOM_WHY_MAX)}})
        self.assertNotIn("ask", props["groom"]["required"])
        self.assertEqual(SCHEMA["properties"]["schemaVersion"]["enum"][-1],
                         core.PLAIN_SCHEMA_VERSION)
```

3. (line 191) Replace

```python
                          "source", "irreversible"})
```

with

```python
                          "source", "irreversible", "detail", "says", "notice"})
```

4. (line 209) Replace

```python
                          "context", "recommended", "door", "deadline", "suggested", "answer"})
```

with

```python
                          "context", "recommended", "door", "deadline", "suggested", "answer",
                          "detail"})
```

5. (line 241) Replace

```python
        self.assertEqual(set(assumption["properties"]), {"question", "answer", "source"})
```

with

```python
        self.assertEqual(set(assumption["properties"]),
                         {"question", "answer", "source", "detail", "says", "notice"})
```

- [ ] **Step 3: Run them and see them fail.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_row_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_core_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_schema_test.py"
```

Expected: all three fail. The row module gives many errors and failures: `module 'core' has no attribute 'PLAIN_SCHEMA_VERSION'` and `'_needs_version_10'`, version lists that end at 9, and `unknown field(s): detail` (and `says`, `notice`, `ask`). The core module fails once, on the sentence `must be 1, 2, 3, 4, 5, 6, 7, 8, 9 or 10`. The schema module fails on the version list and on `DETAIL_MAX`.

- [ ] **Step 4: Teach `core` the new shapes.**

Edits of `skills/new-product-backlog/scripts/core.py`, top to bottom. Each old text occurs once in the file.

1. (line 39) Replace

```python
SCHEMA_VERSIONS = (SCHEMA_VERSION, FACTORY_SCHEMA_VERSION, FRONT_HALF_SCHEMA_VERSION,
                   DECISIONS_SCHEMA_VERSION, EXECUTION_SCHEMA_VERSION, METHOD_SCHEMA_VERSION,
                   CHECKS_FAILED_SCHEMA_VERSION, INSTRUCTIONS_SCHEMA_VERSION,
                   ASK_SCHEMA_VERSION)
```

with

```python
PLAIN_SCHEMA_VERSION = 10      # required once a question, a decision or an assumption carries
                               # `detail`, `says` or `notice`, or a groom record `ask`, keys
                               # 0.20.0 does not know
SCHEMA_VERSIONS = (SCHEMA_VERSION, FACTORY_SCHEMA_VERSION, FRONT_HALF_SCHEMA_VERSION,
                   DECISIONS_SCHEMA_VERSION, EXECUTION_SCHEMA_VERSION, METHOD_SCHEMA_VERSION,
                   CHECKS_FAILED_SCHEMA_VERSION, INSTRUCTIONS_SCHEMA_VERSION,
                   ASK_SCHEMA_VERSION, PLAIN_SCHEMA_VERSION)
```

2. (line 212) Replace

```python
             "unreviewed-end", "replayed", "escalated", "not-plain", "unfinished", ASK_OWN)

```

with

```python
             "unreviewed-end", "replayed", "escalated", "not-plain", "unfinished", ASK_OWN)
# What the questions run and the groom write for the operator (0.21.0).
# `detail` is the exact technical meaning of a question, kept apart from its
# everyday words; `says` and `notice` are what an assumption says and who
# would notice it. factory_asks keeps only what fits these limits; nothing is
# cut to fit.
DETAIL_MAX = 400               # detail, on an entry, a decision or an assumption
SAYS_MAX = 160                 # says, on an entry or an assumption
NOTICES = ("user", "engineering")
GROOM_PROPOSES_MAX = 160       # groom.ask.proposes: what the groom suggests
GROOM_WHY_MAX = 300            # groom.ask.why

```

3. (line 483) Replace

```python
                                ("evidence", "applied", "pending", "basis"))
```

with

```python
                                ("evidence", "applied", "pending", "basis", "ask"))
```

4. (line 514) Replace

```python
                            "two strings, a string or null, a list of strings")
    return problems

```

with

```python
                            "two strings, a string or null, a list of strings")
    if "ask" in groom:
        problems.extend(_validate_groom_ask(groom["ask"], f"{p}.ask"))
    return problems


def _validate_groom_ask(ask, p: str) -> list[str]:
    """What the groom wrote for the operator: `proposes` and `why`, at least
    one of them. Strict: factory_asks.kept_groom leaves out what is not
    well-formed before the row is written."""
    problems = _object_problems(ask, p, (), ("proposes", "why"))
    if problems:
        return problems
    if not ask:
        return [f"{p}: must have at least one of proposes, why"]
    return _line_problems(ask, p, {"proposes": GROOM_PROPOSES_MAX, "why": GROOM_WHY_MAX})

```

5. (line 662) Replace

```python
def _validate_entry(entry, p: str) -> list[str]:
    problems = _object_problems(
        entry, p, ("id", "question", "kind"),
        ("why", "options", "recommended", "answer", "source", "irreversible"))
```

with

```python
def _line_problems(record: dict, p: str, limits: dict) -> list[str]:
    """Each key of `limits` that `record` has must be one plain line
    (is_plain_line) of at most that many characters."""
    return [f"{p}.{k}: must be a plain line of 1 to {most} characters"
            for k, most in limits.items() if k in record and not is_plain_line(record[k], most)]


def _part_problems(record: dict, p: str) -> list[str]:
    """`detail`, `says` and `notice` of an entry or an assumption, each
    optional. factory_asks.kept_entry leaves out what is refused here."""
    problems = _line_problems(record, p, {"detail": DETAIL_MAX, "says": SAYS_MAX})
    if "notice" in record and record["notice"] not in NOTICES:
        problems.append(f"{p}.notice: must be one of {', '.join(NOTICES)}")
    return problems


def _validate_entry(entry, p: str) -> list[str]:
    problems = _object_problems(
        entry, p, ("id", "question", "kind"),
        ("why", "options", "recommended", "answer", "source", "irreversible",
         "detail", "says", "notice"))
```

6. (line 678) Replace

```python
        problems.append(f"{p}.irreversible: must be true or false")
    return problems
```

with

```python
        problems.append(f"{p}.irreversible: must be true or false")
    problems.extend(_part_problems(entry, p))
    return problems
```

7. (line 701) Replace

```python
        ("context", "recommended", "door", "deadline", "suggested", "answer"))
```

with

```python
        ("context", "recommended", "door", "deadline", "suggested", "answer", "detail"))
```

8. (line 708) Replace

```python
    problems.extend(_validate_options(decision, p))
```

with

```python
    problems.extend(_line_problems(decision, p, {"detail": DETAIL_MAX}))
    problems.extend(_validate_options(decision, p))
```

9. (line 768) Replace

```python
                and set(assumption) == {"question", "answer", "source"}):
            problems.append(f"{q}: must have exactly question, answer and source")
            continue
        problems.extend(_text_problems(assumption, q, {"question": QUESTION_MAX,
                                                       "answer": ENTRY_ANSWER_MAX}))
```

with

```python
                and set(assumption) - {"detail", "says", "notice"}
                == {"question", "answer", "source"}):
            problems.append(f"{q}: must have question, answer and source, and may have "
                            "detail, says and notice")
            continue
        problems.extend(_text_problems(assumption, q, {"question": QUESTION_MAX,
                                                       "answer": ENTRY_ANSWER_MAX}))
        problems.extend(_part_problems(assumption, q))
```

10. (line 1229) Replace

```python
def validate(data: object) -> list[str]:
```

with

```python
def _needs_version_10(factory) -> bool:
    """A factory object that only schema version 10 can hold: an entry of its
    questions record or an assumption with `detail`, `says` or `notice`, a
    decision with `detail`, or a groom record with `ask`. A plugin older than
    0.21.0 knows none of them. Asked of a row in any shape: what is not an
    object or a list holds none."""
    if not isinstance(factory, dict):
        return False
    questions, groom = factory.get("questions"), factory.get("groom")
    entries = questions.get("entries") if isinstance(questions, dict) else None
    parts = ("detail", "says", "notice")
    for records, keys in ((entries, parts), (factory.get("assumptions"), parts),
                          (factory.get("decisions"), ("detail",))):
        if isinstance(records, list) and any(
                isinstance(record, dict) and any(k in record for k in keys)
                for record in records):
            return True
    return isinstance(groom, dict) and "ask" in groom


def validate(data: object) -> list[str]:
```

11. (line 1240) Replace

```python
        problems.append("schemaVersion: must be 1, 2, 3, 4, 5, 6, 7, 8 or 9")
```

with

```python
        problems.append("schemaVersion: must be 1, 2, 3, 4, 5, 6, 7, 8, 9 or 10")
```

12. (line 1281) Replace

```python
    problems.extend(_validate_integrity(items))
```

with

```python
    if version in SCHEMA_VERSIONS[:SCHEMA_VERSIONS.index(PLAIN_SCHEMA_VERSION)] and any(
            isinstance(it, dict) and _needs_version_10(it.get("factory")) for it in items):
        problems.append("schemaVersion: must be 10 when a question, a decision or an "
                        "assumption has detail, says or notice, or a groom record has ask")
    problems.extend(_validate_integrity(items))
```

13. (line 1457) Replace

```python
    `notPlain`, or 9 if its reviewed record carries `ask`. A version is never
    lowered. Raises (leaving `data` untouched) if the result would be
    invalid. Returns the item."""
```

with

```python
    `notPlain`, 9 if its reviewed record carries `ask`, or 10 if a question,
    a decision or an assumption carries `detail`, `says` or `notice` or its
    groom record `ask`. A version is never lowered. Raises (leaving `data`
    untouched) if the result would be invalid. Returns the item."""
```

14. (line 1467) Replace

```python
        if _needs_version_9(factory):
```

with

```python
        if _needs_version_10(factory):
            wanted = PLAIN_SCHEMA_VERSION
        elif _needs_version_9(factory):
```

- [ ] **Step 5: Say the same in the JSON schema.**

Edits of `skills/new-product-backlog/schema/product-backlog.schema.json`, top to bottom. Each old text occurs once in the file.

1. (line 9) Replace

```json
    "schemaVersion": { "type": "integer", "enum": [1, 2, 3, 4, 5, 6, 7, 8, 9] },
```

with

```json
    "schemaVersion": { "type": "integer", "enum": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10] },
```

2. (line 123) Replace

```json
                    "paths": { "type": "array", "items": { "type": "string" } }
                  }
```

with

```json
                    "paths": { "type": "array", "items": { "type": "string" } }
                  }
                },
                "ask": {
                  "type": "object",
                  "additionalProperties": false,
                  "minProperties": 1,
                  "properties": {
                    "proposes": { "type": "string", "minLength": 1, "maxLength": 160 },
                    "why": { "type": "string", "minLength": 1, "maxLength": 300 }
                  }
```

3. (line 559) Replace

```json
        "irreversible": { "type": "boolean" }
```

with

```json
        "irreversible": { "type": "boolean" },
        "detail": { "type": "string", "minLength": 1, "maxLength": 400 },
        "says": { "type": "string", "minLength": 1, "maxLength": 160 },
        "notice": { "type": "string", "enum": ["user", "engineering"] }
```

4. (line 588) Replace

```json
        "answer": { "$ref": "#/$defs/answer" }
```

with

```json
        "answer": { "$ref": "#/$defs/answer" },
        "detail": { "type": "string", "minLength": 1, "maxLength": 400 }
```

5. (line 617) Replace

```json
        "source": { "anyOf": [{ "type": "null" }, { "$ref": "#/$defs/source" }] }
```

with

```json
        "source": { "anyOf": [{ "type": "null" }, { "$ref": "#/$defs/source" }] },
        "detail": { "type": "string", "minLength": 1, "maxLength": 400 },
        "says": { "type": "string", "minLength": 1, "maxLength": 160 },
        "notice": { "type": "string", "enum": ["user", "engineering"] }
```

- [ ] **Step 6: Run the tests and see them pass.**

Run the three commands of Step 3 again, and `python3 -m unittest discover -s tests -p "new_product_backlog_factory_decisions_test.py"` (it saves rows of every shape). Expected: `OK` four times (88 tests in the row module, 57 in core, 12 in schema).

- [ ] **Step 7: Commit.**

```bash
git add -- skills/new-product-backlog/scripts/core.py skills/new-product-backlog/schema/product-backlog.schema.json tests/new_product_backlog_factory_row_test.py tests/new_product_backlog_core_test.py tests/new_product_backlog_schema_test.py
git commit -F - -- skills/new-product-backlog/scripts/core.py skills/new-product-backlog/schema/product-backlog.schema.json tests/new_product_backlog_factory_row_test.py tests/new_product_backlog_core_test.py tests/new_product_backlog_schema_test.py <<'MSG'
feat(factory): a row can hold the plain words and the exact meaning of a question

- an entry, a decision and an assumption may have detail; an entry and an
  assumption may have says and notice; a groom record may have ask
- core refuses a text over its limit or not on one plain line
- a file that holds one of them is schema version 10; every older check stays

Co-Authored-By: <your model> <noreply@anthropic.com>
MSG
```

---

### Task 2: What is kept of a question's entry and of a groom's ask

**Files:**
- Modify: `S/factory_asks.py` (the module's docstring; new `ENTRY_PARTS`, `kept_entry`, `kept_groom` after `kept`, line 696)
- Test: `T/new_product_backlog_factory_asks_test.py` (new `NOT_PLAIN_LINES`, `KeptEntryTest`, `KeptGroomTest` after `KeptTest`)

**Interfaces:**
- Consumes, from Task 1, in `core`: `DETAIL_MAX` (400), `SAYS_MAX` (160), `NOTICES` (`("user", "engineering")`), `GROOM_PROPOSES_MAX` (160), `GROOM_WHY_MAX` (300), `_validate_entry`, `_validate_groom_ask`. From this module: `_plain(text, most)`.
- Produces, in `factory_asks`:
  - `ENTRY_PARTS = ("detail", "says", "notice")`.
  - `kept_entry(entry) -> (entry_copy, dropped_names)`. `dropped_names` is in the order of `ENTRY_PARTS`. What is not an object is returned as it is, with `[]`.
  - `kept_groom(ask) -> (kept_ask_or_None, dropped_count)`.

**What this does and why.** A questions run or a groom that passed was paid for. A sentence that is too long, or that holds a line break, is no reason to throw the run away ("Settled while planning", item 1). So these two functions leave out the one part that is not well-formed and keep everything else, as `kept` does for a review's ask. Nothing is cut to fit, because half a sentence can say the opposite of the whole one.

`_plain` asks a little more than `core.is_plain_line`: a line of joiners or fillers alone would show as a blank. So what is kept is always accepted by `core`. A test holds that.

**What must not change.** `kept`, which keeps a review's ask. The module imports `re`, `core` and `factory_store` and nothing else (a test holds it), and no function in it raises on a value of any shape.

- [ ] **Step 1: Write the failing tests.**

Edits of `tests/new_product_backlog_factory_asks_test.py`, top to bottom. Each old text occurs once in the file.

1. (line 2) Replace

```python
what is kept of the ask a review wrote, and the ask as it is shown."""
```

with

```python
what is kept of what a review, a questions run or a groom wrote, and the ask
as it is shown."""
```

2. (line 739) Replace

```python
class PullAskTest(unittest.TestCase):
```

with

```python
NOT_PLAIN_LINES = ("", "  ", "two\nlines", "a\tb", "a\u202eb", "\ud800", "```", "\u200d", "...",
                   None, 5, True, [], ["a"], {})


class KeptEntryTest(unittest.TestCase):
    ENTRY = {"id": "E1", "question": "Who sees it?", "kind": "assumption", "answer": "Admins.",
             "irreversible": False}
    PARTS = {"detail": "Is `GET /export` behind `require_admin`?",
             "says": "Only admins see the export.", "notice": "user"}

    def test_an_entry_with_good_parts_is_kept_whole(self):
        entry = dict(self.ENTRY, **self.PARTS)
        given = copy.deepcopy(entry)
        found, dropped = asks.kept_entry(entry)
        self.assertEqual((found, dropped), (given, []))
        self.assertIsNot(found, entry)
        self.assertEqual(entry, given)                      # nothing given is changed
        self.assertEqual(asks.kept_entry(self.ENTRY), (self.ENTRY, []))
        self.assertEqual(asks.ENTRY_PARTS, ("detail", "says", "notice"))

    def test_a_part_at_its_limit_is_kept_and_one_past_is_left_out(self):
        for part, most in (("detail", 400), ("says", 160)):
            with self.subTest(part=part):
                full = dict(self.ENTRY, **{part: "x" * most})
                self.assertEqual(asks.kept_entry(full), (full, []))
                self.assertEqual(asks.kept_entry(dict(full, **{part: "x" * (most + 1)})),
                                 (self.ENTRY, [part]))

    def test_a_part_that_is_not_plain_is_left_out_alone(self):
        whole = dict(self.ENTRY, **self.PARTS)
        for part in ("detail", "says"):
            for bad in NOT_PLAIN_LINES:
                with self.subTest(part=part, bad=ascii(bad)):
                    found, dropped = asks.kept_entry(dict(whole, **{part: bad}))
                    self.assertEqual(dropped, [part])
                    self.assertEqual(found, {k: v for k, v in whole.items() if k != part})

    def test_only_the_two_values_of_notice_are_kept(self):
        for value in core.NOTICES:
            entry = dict(self.ENTRY, notice=value)
            self.assertEqual(asks.kept_entry(entry), (entry, []))
        for bad in ("", "User", "user ", "operator", None, 5, True, ["user"], {"user": 1}):
            with self.subTest(bad=bad):
                self.assertEqual(asks.kept_entry(dict(self.ENTRY, notice=bad)),
                                 (self.ENTRY, ["notice"]))

    def test_the_names_left_out_are_in_the_order_of_the_parts(self):
        bad = {"notice": 1, "says": 1, "id": "E1", "detail": 1}
        self.assertEqual(asks.kept_entry(bad), ({"id": "E1"}, ["detail", "says", "notice"]))

    def test_what_is_not_an_entry_is_returned_as_it_is(self):
        for value in (None, [], "x", 5, ["detail"]):
            self.assertEqual(asks.kept_entry(value), (value, []))

    def test_core_accepts_whatever_is_kept(self):
        for value in (*WRONG, *NOT_PLAIN_LINES, "x", "x" * 161, "x" * 401, "user"):
            entry = {"id": "E1", "question": "Q?", "kind": "open",
                     **dict.fromkeys(asks.ENTRY_PARTS, value)}
            with self.subTest(value=ascii(value)[:40]):
                self.assertEqual(core._validate_entry(asks.kept_entry(entry)[0], "e"), [])


class KeptGroomTest(unittest.TestCase):
    ASK = {"proposes": "Close it: the export is already there.", "why": "It came in May."}

    def test_a_well_formed_ask_is_kept_whole(self):
        given = copy.deepcopy(self.ASK)
        self.assertEqual(asks.kept_groom(self.ASK), (given, 0))
        self.assertEqual(self.ASK, given)
        for key in given:
            self.assertEqual(asks.kept_groom({key: given[key]}), ({key: given[key]}, 0))

    def test_a_text_at_its_limit_is_kept_and_one_past_is_left_out(self):
        for key, most, other in (("proposes", 160, "why"), ("why", 300, "proposes")):
            with self.subTest(key=key):
                full = dict(self.ASK, **{key: "x" * most})
                self.assertEqual(asks.kept_groom(full), (full, 0))
                self.assertEqual(asks.kept_groom(dict(full, **{key: "x" * (most + 1)})),
                                 ({other: self.ASK[other]}, 1))

    def test_a_text_that_is_not_plain_is_left_out_alone(self):
        for bad in NOT_PLAIN_LINES:
            with self.subTest(bad=ascii(bad)):
                self.assertEqual(asks.kept_groom(dict(self.ASK, why=bad)),
                                 ({"proposes": self.ASK["proposes"]}, 1))
                self.assertEqual(asks.kept_groom({"proposes": bad, "why": bad}), (None, 2))

    def test_every_unknown_key_counts_and_is_not_kept(self):
        self.assertEqual(asks.kept_groom({**self.ASK, "more": "x", 5: "y"}), (self.ASK, 2))
        self.assertEqual(asks.kept_groom({"more": "x"}), (None, 1))

    def test_nothing_to_keep(self):
        self.assertEqual(asks.kept_groom({}), (None, 0))
        for value in (None, [], "text", 5, True):
            self.assertEqual(asks.kept_groom(value), (None, 1))

    def test_core_accepts_whatever_is_kept(self):
        for value in (*WRONG, *NOT_PLAIN_LINES, "x", "x" * 161, "x" * 301):
            for ask in (value, {"proposes": value, "why": value}):
                with self.subTest(ask=ascii(ask)[:60]):
                    found, dropped = asks.kept_groom(ask)
                    self.assertGreaterEqual(dropped, 0)
                    if found is not None:
                        self.assertEqual(core._validate_groom_ask(found, "ask"), [])


class PullAskTest(unittest.TestCase):
```

- [ ] **Step 2: Run them and see them fail.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_asks_test.py"
```

Expected: errors only, `module 'factory_asks' has no attribute 'kept_entry'` (and `'kept_groom'`, `'ENTRY_PARTS'`). No test that was there before fails.

- [ ] **Step 3: Write the two functions.**

Edits of `skills/new-product-backlog/scripts/factory_asks.py`, top to bottom. Each old text occurs once in the file.

1. (line 2) Replace

```python
"""The words of the factory's asks: what the operator of a pull request is
told, and in which order.
```

with

```python
"""The words of the factory's asks: what the operator is told about a pull
request and about the questions of an item, and in which order.
```

2. (line 742) Replace

```python
# ----------------------------------------------------------- what is shown ----
```

with

```python
ENTRY_PARTS = ("detail", "says", "notice")
"""What a questions run may write on an entry beside its question and answer:
the exact technical meaning, what an assumption says in everyday words, and
who would notice it (core.NOTICES)."""


def kept_entry(entry) -> tuple:
    """(the entry of a questions run as it is stored, the names of the parts
    left out, in the order of ENTRY_PARTS). A copy of the entry without each
    part core would refuse (core._validate_entry); every other key is as it
    was. As for `kept`: the run passed and was paid for, so a text over its
    limit costs that text and not the run, and nothing is cut to fit. What
    is not an object is returned as it is. Never raises."""
    if not isinstance(entry, dict):
        return entry, []
    good = {"detail": lambda text: _plain(text, core.DETAIL_MAX),
            "says": lambda text: _plain(text, core.SAYS_MAX),
            "notice": lambda value: value in core.NOTICES}
    dropped = [part for part in ENTRY_PARTS if part in entry and not good[part](entry[part])]
    return {key: value for key, value in entry.items() if key not in dropped}, dropped


def kept_groom(ask) -> tuple:
    """(what is stored of the `ask` a groom returned, or None when nothing
    is, how many parts were left out): `proposes` and `why`, each when core
    would accept it (core._validate_groom_ask). An unknown key is a part left
    out, and so is an `ask` that is not an object. Never raises."""
    if not isinstance(ask, dict):
        return None, 1
    limits = {"proposes": core.GROOM_PROPOSES_MAX, "why": core.GROOM_WHY_MAX}
    found = {key: ask[key] for key, most in limits.items()
             if key in ask and _plain(ask[key], most)}
    return found or None, len(ask) - len(found)


# ----------------------------------------------------------- what is shown ----
```

- [ ] **Step 4: Run the tests and see them pass.**

Run the command of Step 2 again, and `python3 -m unittest discover -s tests -p "new_product_backlog_factory_modules_test.py"`. Expected: `OK` twice (84 tests in the asks module).

- [ ] **Step 5: Commit.**

```bash
git add -- skills/new-product-backlog/scripts/factory_asks.py tests/new_product_backlog_factory_asks_test.py
git commit -F - -- skills/new-product-backlog/scripts/factory_asks.py tests/new_product_backlog_factory_asks_test.py <<'MSG'
feat(factory): a bad sentence of a question or a groom is left out by itself

- kept_entry leaves out a detail, says or notice core would refuse
- kept_groom does the same for what a groom proposes and why
- nothing is cut to fit, and a run is never lost over a sentence

Co-Authored-By: <your model> <noreply@anthropic.com>
MSG
```

---

### Task 3: The questions run writes in the voice, and the door check reads the detail

**Files:**
- Modify: `S/factory_stages.py` (new `voiced` after `_voiced`, line 119)
- Modify: `S/factory_questions.py` (the module's docstring and imports; new `DETAIL_ROOM`; `QUESTIONS_SCHEMA`, line 51; `questions_validate`'s docstring, line 299; new `_fits`, `_stored_entries`; `questions_next`, line 328; `_questions_spec`, line 355)
- Modify: `S/factory_decisions.py` (the module's docstring; `_door`, line 118; `_decision`, line 136; new `_assumption`; `build`, line 161; `dispute`, line 798)
- Modify: `S/factory_prompts/questions.md`, `S/factory_prompts/screen.md`
- Test: `T/new_product_backlog_factory_questions_test.py`, `T/new_product_backlog_factory_decisions_test.py`, `T/new_product_backlog_factory_stages_test.py`

**Interfaces:**
- Consumes:
  - From Task 1: rows with `detail`, `says` and `notice` validate; `core.DETAIL_MAX` (400), `core.SAYS_MAX` (160), `core.NOTICES`.
  - From Task 2: `asks.kept_entry(entry) -> (entry_copy, dropped_names)`, `asks.ENTRY_PARTS`.
  - From the code of today: `stages._voiced(name, lines)`, `stages.prompt(name)`, `S/factory_prompts/voice.md`, `doors.word_match(text, door_list)`, `doors.active(cfg)`, `core.FACTORY_MAX_BYTES`.
- Produces:
  - `stages.voiced(name) -> str`: a prompt with its `{voice}` line replaced by `voice.md`. Task 6 uses it for the groom.
  - `questions.DETAIL_ROOM = 4096`.
  - Stored entries, decisions (`detail`) and assumptions (`detail`, `says`, `notice`) that carry the texts.
  - The `questions-listed` event's `"dropped"`: how many parts were left out, only when some were.

**What this does and why.** The operator reads these questions before anything is built. The run now writes them as a product manager would be asked, and puts the exact names in `detail` for the builder. For every entry it also writes what the factory would do (`says`) and who would notice it (`notice`), because code or the screen can turn any entry into an assumption.

Four rules hold it:

- **The new schema fields carry a type and no limit.** The CLI refuses a result that breaks a limit of its schema, and the run can end with no result. The prompt names the limits; `asks.kept_entry` holds them.
- **`questions_validate` never complains about the three fields.** A run that passes today must still pass.
- **No plainer wording may take a door away.** A door word that stood in the question may now stand only in `detail`. So `_door` reads `detail` too. And when a `detail` is left out (too long, or the row is full), it is read for a door word first, and a match makes the entry irreversible.
- **A row that would not fit loses the new texts, never the run** ("Settled while planning", item 20). `_stored_entries` leaves out every `detail` first. When that is not enough it leaves out every `says` and `notice` too: without the three, the row is what 0.20.0 stored. `DETAIL_ROOM` is left free because the screen then turns the entries into decisions, which hold a door, two times and a precedent more.

An assumption takes `says` and `notice` only when its answer is the first run's own. The screen can find that another option is what the project does. `says` would then speak of the option that was not taken, and would tell the operator something untrue. `detail` speaks of the question and all its options, so it is kept.

**What must not change.**
- `SCREEN_SCHEMA`, `screen_validate`, `screen_next`. Only the screen's prompt changes: it names the three fields as data. The screen writes no text an operator reads.
- The order in `_door`: the item's recorded door first, then a door word, then what a run stated.
- The cap (`core.ASK_MAX`), the precedents, `digest`, the deadline rules.
- `questions_next` runs inside the backlog's write lock: no git, no file. `_stored_entries` only measures and matches text.
- The other prompts. `questions.md` has no `{instructions}` line, so it is filled by `voiced` and not by `filled`.

- [ ] **Step 1: Write the failing tests for the prompt, the schema and what is stored.**

Edits of `tests/new_product_backlog_factory_questions_test.py`, top to bottom. Each old text occurs once in the file.

1. (line 128) Replace

```python
                                  "answer", "source", "irreversible"})
```

with

```python
                                  "answer", "source", "irreversible", "detail", "says",
                                  "notice"})
        # A type and nothing else: the CLI refuses a result that breaks a
        # limit of the schema, and these three never cost a run.
        for name in ("detail", "says", "notice"):
            self.assertEqual(p[name], {"type": "string"})
```

2. (line 153) Replace

```python
                                 "irreversible"})
```

with

```python
                                 "irreversible", "detail", "says", "notice"})
```

3. (line 170) Replace

```python
            self.assertIn(words, text)

```

with

```python
            self.assertIn(words, text)

    def test_the_prompt_asks_for_everyday_words_and_the_exact_ones_apart(self):
        raw = stages.prompt("questions")
        self.assertEqual(raw.split("\n").count(stages.VOICE_MARK), 1)
        text = " ".join(raw.split())
        for words in ("the situation in everyday words, so that the question reads on its own",
                      "the question a product manager would be asked",
                      "what somebody who uses the product gets",
                      "None of these names a file, a function",
                      f"`detail`: optional, {core.DETAIL_MAX} characters at most",
                      f"`says`: {core.SAYS_MAX} characters at most. Give it for every entry",
                      "Give it for every entry.", "is left out by itself"):
            self.assertIn(words, text)
        self.assertEqual(core.NOTICES, ("user", "engineering"))
        for value in core.NOTICES:
            self.assertIn(f"`{value}`", text)

    def test_the_run_is_sent_the_voice(self):
        spec = stages.STAGES["questions"]["spec"]({"id": "BL-001"}, config(questions="on"),
                                                  Path("/x/runs/r-1/result.json"), {})
        self.assertIn(stages.prompt("voice").strip(), spec["prompt"])
        self.assertNotIn(stages.VOICE_MARK, spec["prompt"])

```

4. (line 532) Replace

```python
class InputTest(Backlog):
```

with

```python
class PlainPartsTest(Backlog):
    """detail, says and notice never cost a run."""

    def test_whatever_they_hold_is_no_problem(self):
        self.repo()
        self.at_questions()
        for value in ("x" * 5000, "", "two\nlines", "```", "a\u202eb", None, 5, True, [], {},
                      "user", ["x"]):
            for part in ("detail", "says", "notice"):
                for entry in (open_entry(1), answered_entry(1)):
                    with self.subTest(part=part, value=ascii(value)[:20], kind=entry["kind"]):
                        self.assertEqual(self.problems_of(dict(entry, **{part: value})), [])


class InputTest(Backlog):
```

5. (line 692) Replace

```python
    def test_nothing_to_screen_survives_an_unreadable_precedents_file(self):
```

with

```python
    PARTS = {"detail": "Is it `csv.writer` or `json.dump` in src/report.py?",
             "says": "The export is a file any spreadsheet opens.", "notice": "user"}

    def entries_of(self, *entries, mode="on"):
        placed = stages.STAGES["questions"]["next"](
            self.item(), {"entries": copy.deepcopy(list(entries))}, self.ctx(mode))
        self.assertEqual(placed["stage"], "screen")
        self.assertEqual(self.apply(placed)["factory"]["questions"],
                         placed["factory"]["questions"])        # core takes what is stored
        return placed["factory"]["questions"]["entries"], placed["event"][1]

    def test_the_three_parts_are_stored_with_the_entry(self):
        self.at_questions()
        entry = open_entry(1, **self.PARTS)
        stored, event = self.entries_of(entry)
        self.assertEqual(stored, [entry])
        self.assertNotIn("dropped", event)
        self.assertEqual(self.data()["schemaVersion"], core.PLAIN_SCHEMA_VERSION)

    def test_a_part_over_its_limit_is_left_out_and_counted(self):
        self.at_questions()
        most = open_entry(1, detail="d" * 400, says="s" * 160, notice="engineering")
        stored, event = self.entries_of(most)
        self.assertEqual((stored, event.get("dropped")), ([most], None))
        self.at_questions()
        past = open_entry(1, detail="d" * 401, says="s" * 161, notice="nobody")
        stored, event = self.entries_of(past, open_entry(2, detail="two\nlines"))
        self.assertEqual(stored, [open_entry(1), open_entry(2)])
        self.assertEqual(event["dropped"], 4)

    def test_a_detail_that_is_left_out_is_read_for_a_door_word_first(self):
        self.at_questions()
        long = "It needs a migration of the saved reports. " + "x" * 400
        stored, event = self.entries_of(open_entry(1, detail=long),
                                        open_entry(2, detail="A migration.\nTwo lines."),
                                        open_entry(3, detail="No such word. " + "x" * 400),
                                        open_entry(4, detail=["migration"]))
        self.assertEqual(stored, [open_entry(1, irreversible=True),
                                  open_entry(2, irreversible=True), open_entry(3),
                                  open_entry(4)])
        self.assertEqual(event["dropped"], 4)
        # One that is kept is the door check's to read, not a run's word.
        self.at_questions()
        self.assertEqual(self.entries_of(open_entry(1, detail="A migration.")),
                         ([open_entry(1, detail="A migration.")],
                          {"run": self.RUN, "entries": 1, "open": 1, "assumed": 0,
                           "answered": 0}))

    def full(self, letter, choices=len(core.OPTION_KEYS)):
        """Twelve entries of `choices` options with every text at its limit."""
        opts = [{"key": key, "label": letter * core.LABEL_MAX,
                 "leadsTo": letter * core.LEADS_TO_MAX} for key in core.OPTION_KEYS[:choices]]
        return [open_entry(n, question=letter * core.QUESTION_MAX, why=letter * core.CONTEXT_MAX,
                           options=opts, detail=letter * core.DETAIL_MAX,
                           says=letter * core.SAYS_MAX, notice="user")
                for n in range(1, core.ENTRIES_MAX + 1)]

    def test_a_row_with_every_text_at_its_limit_is_stored_whole(self):
        self.at_questions()
        entries = self.full("x")
        stored, event = self.entries_of(*entries)
        self.assertEqual(stored, entries)
        self.assertNotIn("dropped", event)

    def test_a_row_that_would_not_fit_is_stored_without_the_details(self):
        self.at_questions()
        entries = self.full("\u65e5", choices=3)        # three bytes a character
        entries[4]["detail"] = "migration " + "\u65e5" * 390
        stored, event = self.entries_of(*entries)
        self.assertEqual(event["dropped"], 12)
        wanted = [{k: v for k, v in e.items() if k != "detail"} for e in entries]
        wanted[4]["irreversible"] = True                # read for a door word before it went
        self.assertEqual(stored, wanted)

    def test_a_row_that_still_would_not_fit_loses_every_part_and_never_the_run(self):
        self.at_questions()
        entries = self.full("\u65e5")
        stored, event = self.entries_of(*entries)
        self.assertEqual(event["dropped"], 36)
        self.assertEqual(stored, [{k: v for k, v in e.items() if k not in self.PARTS}
                                  for e in entries])

    def test_the_room_left_free_is_exact_and_enough_for_what_the_screen_writes(self):
        entries = [{k: v for k, v in e.items() if k != "detail"}
                   for e in self.full("\u65e5", choices=3)]

        def filled(more):
            """At questions, on a row that leaves DETAIL_ROOM less `more` bytes free."""
            groom = dict(groom_record(), evidence=[{"kind": "file", "ref": "a", "note": ""}])
            self.at_questions(groom=groom)
            record = {"at": at(NOW), "run": self.RUN, "entries": entries}
            size = len(json.dumps(dict(self.item()["factory"], questions=record),
                                  separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
            groom["evidence"][0]["note"] = "n" * (core.FACTORY_MAX_BYTES - questions.DETAIL_ROOM
                                                  - size + more)
            self.at_questions(groom=groom)
            return self.entries_of(*entries)

        self.assertEqual(filled(1)[1]["dropped"], 24)       # one byte past: no says, no notice
        stored, event = filled(0)
        self.assertEqual((stored, event.get("dropped")), (entries, None))
        # The largest row stored with a part in it is screened, and the row still fits.
        verdicts = [{"id": e["id"], "verdict": "assume" if n > core.ASK_MAX else "ask",
                     "reason": "It matters."} for n, e in enumerate(stored, 1)]
        placed = stages.STAGES["screen"]["next"](self.item(), {"verdicts": verdicts},
                                                 self.ctx("report"))
        self.assertEqual(self.apply(placed)["factory"]["stage"], "decide")

    def test_nothing_to_screen_keeps_the_parts_on_the_assumption(self):
        self.at_questions()
        placed = self.next({"entries": [answered_entry(1, **self.PARTS)]})
        self.assertEqual(placed["stage"], "build")
        self.assertEqual(placed["factory"]["assumptions"], [dict({
            "question": "Where does the export live?", "answer": "Beside the report module.",
            "source": {"kind": "file", "ref": "src/report.py"}}, **self.PARTS)])
        self.apply(placed)

    def test_nothing_to_screen_survives_an_unreadable_precedents_file(self):
```

6. (line 823) Replace

```python
        text = stages.prompt("screen")
        names, enums = set(), set()
```

with

```python
        text = stages.prompt("screen")
        self.assertNotIn(stages.VOICE_MARK, text)       # it writes nothing the operator reads
        for name in ("detail", "says", "notice"):       # what an entry may bring with it
            self.assertIn(f"`{name}`", text)
        self.assertIn("read `detail` for the exact meaning", " ".join(text.split()))
        names, enums = set(), set()
```

- [ ] **Step 2: Write the failing tests for the decisions and the assumptions.**

Edits of `tests/new_product_backlog_factory_decisions_test.py`, top to bottom. Each old text occurs once in the file.

1. (line 213) Replace

```python
    def test_the_deadline_follows_the_config(self):
```

with

```python
    PARTS = {"detail": "`csv.writer` or `json.dump`?", "says": "The export opens in a "
             "spreadsheet.", "notice": "user"}

    def test_a_decision_takes_the_detail_and_not_what_an_assumption_would_say(self):
        entry = open_entry(1, **self.PARTS)
        [decision] = build([entry], [verdict(1, "ask")])["decisions"]
        self.assertEqual(decision, opened(open_entry(1), detail=self.PARTS["detail"]))

    def test_an_assumption_takes_the_three_parts_at_each_place_one_is_made(self):
        source = {"kind": "file", "ref": "src/report.py"}
        for name, entry, verdicts, answer, source in (
                ("answered from a file", answered_entry(1), [], "Beside the report module.",
                 source),
                ("assumed", open_entry(1), [verdict(1, "assume")],
                 "Option a. The build does a.", None),
                ("answered by the screen", open_entry(1),
                 [verdict(1, "answered", option="a", source=source)],
                 "Option a. The build does a.", source)):
            with self.subTest(name=name):
                bare = {"question": entry["question"], "answer": answer, "source": source}
                self.assertEqual(build([entry], verdicts)["assumptions"], [bare])
                self.assertEqual(build([dict(entry, **self.PARTS)], verdicts)["assumptions"],
                                 [dict(bare, **self.PARTS)])

    def test_what_the_first_run_would_do_is_not_said_of_another_option(self):
        # The entry recommends option a; the screen found that b is what the
        # project does. `says` speaks of a, so it would be untrue here.
        [assumed] = build([open_entry(1, **self.PARTS)], [verdict(
            1, "answered", option="b", source={"kind": "item", "ref": "BL-002"})])["assumptions"]
        self.assertEqual(assumed, {
            "question": "Which format does export 1 use?", "answer": "Option b. The build does b.",
            "source": {"kind": "item", "ref": "BL-002"}, "detail": self.PARTS["detail"]})

    def test_the_deadline_follows_the_config(self):
```

2. (line 268) Replace

```python
                 open_entry(1, question="Should we drop the column?",
```

with

```python
                 open_entry(1, detail="It needs a migration of the reports table."),
                 open_entry(1, question="Should we drop the column?",
```

3. (line 1314) Replace

```python
    def test_a_dispute_with_nothing_open_moves_the_item_on(self):
```

with

```python
    def test_a_disputed_assumption_keeps_its_detail_and_loses_what_it_said(self):
        a = self.put([], assumed=[dict(ASSUMED, detail="In `src/report.py`?",
                                       says="The export sits beside the report.",
                                       notice="engineering")])
        self.dispute(a, 0, precedent=False)
        decision = self.decision(a, "Q1")
        self.assertEqual(decision["detail"], "In `src/report.py`?")
        self.assertEqual({"says", "notice"} & set(decision), set())

    def test_a_dispute_with_nothing_open_moves_the_item_on(self):
```

- [ ] **Step 3: Write the failing tests for `voiced` and for who carries the voice.**

Edits of `tests/new_product_backlog_factory_stages_test.py`, top to bottom. Each old text occurs once in the file.

1. (line 3038) Replace

```python
    def test_an_unknown_mode_is_refused(self):
```

with

```python
    def test_voiced_fills_the_voice_alone(self):
        self.write("voice", "V\n")
        self.write("p", f"one\n{VOICE}\ntwo\n")
        self.write("q", "one\ntwo")
        self.assertEqual(stages.voiced("p"), "one\nV\ntwo\n")
        self.assertEqual(stages.voiced("q"), "one\ntwo")      # as it is; no other file is read
        self.write("p", f"{VOICE}\n{VOICE}\n")
        with self.assertRaises(ValueError):
            stages.voiced("p")

    def test_an_unknown_mode_is_refused(self):
```

2. (line 3131) Replace

```python
                    self.assertEqual(stages.filled(name, mode), stages.prompt(name))
```

with

```python
                    self.assertEqual(stages.filled(name, mode), stages.voiced(name))
                    if VOICE not in stages.prompt(name).split("\n"):
                        self.assertEqual(stages.voiced(name), stages.prompt(name))
```

3. (line 3163) Replace

```python
        self.assertEqual(carriers, ["review"])
```

with

```python
        self.assertEqual(carriers, ["questions", "review"])
```

- [ ] **Step 4: Run them and see them fail.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_questions_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_decisions_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_stages_test.py"
```

Expected: the questions module fails because the schema's field set lacks the three names, `questions_validate` reports `unknown field(s)` for `detail`, `says` and `notice`, the prompt holds no voice, and `core` refuses to store a part over its limit. The decisions module gives six failures and one error, `KeyError: 'detail'`. The stages module gives `module 'factory_stages' has no attribute 'voiced'`, and the carriers of the voice are `['review']` and not `['questions', 'review']`.

- [ ] **Step 5: Write `voiced`.**

Edit of `skills/new-product-backlog/scripts/factory_stages.py`. The old text occurs once in the file.

(line 134) Replace

```python
    return lines[:at] + voice + lines[at + 1:]

```

with

```python
    return lines[:at] + voice + lines[at + 1:]


def voiced(name: str) -> str:
    """The text of prompt `name` with its VOICE_MARK line, when it has one,
    replaced by voice.md: for a prompt that has no part about the project's
    instruction files, so no mode (filled is for one that has). A prompt
    without the line is returned as it is."""
    return "\n".join(_voiced(name, prompt(name).split("\n")))

```

- [ ] **Step 6: Carry the texts into the decisions and the assumptions.**

Edits of `skills/new-product-backlog/scripts/factory_decisions.py`, top to bottom. Each old text occurs once in the file.

1. (line 7) Replace

```python
  factory.decisions    [{id, question, context?, options, recommended,
                         reversible, door, raisedAt, raisedBy, deadline,
                         suggested?, answer?}]
  factory.assumptions  [{question, answer, source}]
```

with

```python
  factory.decisions    [{id, question, context?, detail?, options,
                         recommended, reversible, door, raisedAt, raisedBy,
                         deadline, suggested?, answer?}]
  factory.assumptions  [{question, answer, source, detail?, says?, notice?}]
```

2. (line 125) Replace

```python
    texts = [entry["question"], entry.get("why") or ""]
```

with

```python
    # The detail is read too: plain words match fewer door words, and it
    # holds the names the question no longer says.
    texts = [entry["question"], entry.get("why") or "", entry.get("detail") or ""]
```

3. (line 144) Replace

```python
    decision.update(
```

with

```python
    if "detail" in entry:
        decision["detail"] = entry["detail"]
    decision.update(
```

4. (line 149) Replace

```python
    return decision

```

with

```python
    return decision


def _assumption(entry: dict, answer: str, source, own=True) -> dict:
    """An assumption from the first run's entry, with its `detail`, `says` and
    `notice` when it has them. `own` is whether `answer` is the entry's own
    (its answer, or its recommended option). When it is not, because the
    screen found another option already chosen, `says` and `notice` are left
    out: they describe the option the first run recommended, and would tell
    the operator something the factory will not do."""
    made = {"question": entry["question"], "answer": answer, "source": source}
    for part in ("detail", "says", "notice") if own else ("detail",):
        if part in entry:
            made[part] = entry[part]
    return made

```

5. (line 206) Replace

```python
            assumptions.append({"question": entry["question"], "answer": entry["answer"],
                                "source": _source(entry["source"])})
```

with

```python
            assumptions.append(_assumption(entry, entry["answer"], _source(entry["source"])))
```

6. (line 224) Replace

```python
            assumptions.append({"question": entry["question"],
                                "answer": option_answer(_option(entry, entry["recommended"])),
                                "source": None})
```

with

```python
            assumptions.append(_assumption(
                entry, option_answer(_option(entry, entry["recommended"])), None))
```

7. (line 233) Replace

```python
                assumptions.append({"question": entry["question"],
                                    "answer": option_answer(option),
                                    "source": _source(source)})
```

with

```python
                assumptions.append(_assumption(entry, option_answer(option), _source(source),
                                               own=option["key"] == entry["recommended"]))
```

8. (line 803) Replace

```python
    the operator's written `text` (so only in the tab or the CLI). On an
    item with a door (item_door_record) it is a one-way door naming it. Precedent, events and the brief as for
```

with

```python
    the operator's written `text` (so only in the tab or the CLI). It keeps the
    assumption's `detail`, not its `says` and `notice`, which say what the
    factory would have done. On an item with a door (item_door_record) it is a one-way door naming it. Precedent, events and the brief as for
```

9. (line 843) Replace

```python
    obj["assumptions"] = assumptions
```

with

```python
    if "detail" in disputed:
        decision["detail"] = disputed["detail"]
    obj["assumptions"] = assumptions
```

- [ ] **Step 7: Take the three fields from the run and store what is well-formed.**

Edits of `skills/new-product-backlog/scripts/factory_questions.py`, top to bottom. Each old text occurs once in the file.

1. (line 10) Replace

```python
moves on to screen, the second run.

```

with

```python
moves on to screen, the second run.

The operator reads the entries' texts, so the run writes them in everyday
words (factory_prompts/voice.md) and puts the exact names in `detail`. It
also writes `says` and `notice`, for the entries that become assumptions.
These three are words, never a reason to refuse a run: questions_validate is
silent about them and questions_next leaves out what is not well-formed,
after reading a detail it leaves out for a door word.

```

2. (line 29) Replace

```python
from pathlib import Path

import core
import factory_decisions as decisions
```

with

```python
import json
from pathlib import Path

import core
import factory_asks as asks
import factory_decisions as decisions
import factory_doors as doors
```

3. (line 42) Replace

```python
CHOICE_KINDS = ("open", "assumption")      # carry options, a recommendation and a why

```

with

```python
CHOICE_KINDS = ("open", "assumption")      # carry options, a recommendation and a why
DETAIL_ROOM = 4 * 1024
"""Bytes of the row's bound (core.FACTORY_MAX_BYTES) the questions record must
leave free while it holds a `detail`, `says` or `notice`: the screen turns
the entries into decisions, which hold a door, two times and a precedent
more. A run that fits the row without those three must not fail for them."""

```

4. (line 94) Replace

```python
                    "irreversible": {"type": "boolean"},
                },
```

with

```python
                    "irreversible": {"type": "boolean"},
                    "detail": {"type": "string"},
                    "says": {"type": "string"},
                    "notice": {"type": "string"},
                },
```

5. (line 101) Replace

```python
rule a schema cannot say, is checked again in questions_validate."""
```

with

```python
rule a schema cannot say, is checked again in questions_validate. The last
three fields hold a type and no limit: the CLI refuses a result that breaks
a limit of its schema, and a run that was paid for is not lost over a
sentence. The prompt names their limits and factory_asks.kept_entry holds
them."""
```

6. (line 305) Replace

```python
    real. A git that fails makes a problem, never a raise."""
```

with

```python
    real. `detail`, `says` and `notice` are never a problem, whatever they
    hold: questions_next leaves out what is not well-formed. A git that fails
    makes a problem, never a raise."""
```

7. (line 328) Replace

```python
def questions_next(item, result, ctx) -> dict:
    """The questions record and the move to screen, from a result that
    passed questions_validate. A file source is stored as the path the
    validator checked. When no entry needs a verdict there is nothing to
```

with

```python
def _fits(item, record) -> bool:
    """Whether the item's factory object with this questions `record` stays
    DETAIL_ROOM below core.FACTORY_MAX_BYTES, measured as core measures it."""
    obj = dict(item.get("factory") or {}, questions=record)
    text = json.dumps(obj, separators=(",", ":"), ensure_ascii=False)
    return len(store.plain_text(text).encode("utf-8")) <= core.FACTORY_MAX_BYTES - DETAIL_ROOM


def _stored_entries(item, record, cfg) -> tuple:
    """(the entries of `record` as they are stored, how many parts were left
    out). First each `detail`, `says` and `notice` that is not well-formed
    (factory_asks.kept_entry). Then, when the row would not fit with them,
    every `detail`, and when that is not enough every `says` and `notice`.

    A `detail` that is left out is read for a door word first, and a match
    makes the entry irreversible (its decision is then a one-way door):
    leaving out the one text that names the door must not take it away."""
    door_list = doors.active(cfg)

    def without(entry, parts):
        left = {key: value for key, value in entry.items() if key not in parts}
        if "detail" in parts and doors.word_match(entry.get("detail"), door_list):
            left["irreversible"] = True
        return left

    entries, dropped = [], 0
    for entry in record["entries"]:
        parts = asks.kept_entry(entry)[1]
        entries.append(without(entry, parts))
        dropped += len(parts)
    for parts in (("detail",), asks.ENTRY_PARTS):
        if _fits(item, dict(record, entries=entries)):
            break
        dropped += sum(1 for entry in entries for part in parts if part in entry)
        entries = [without(entry, parts) for entry in entries]
    return entries, dropped


def questions_next(item, result, ctx) -> dict:
    """The questions record and the move to screen, from a result that
    passed questions_validate. A file source is stored as the path the
    validator checked, and of `detail`, `says` and `notice` what is well-formed
    and fits the row (_stored_entries); the event's "dropped" says how many of
    them were left out, when any was. When no entry needs a verdict there is nothing to
```

8. (line 345) Replace

```python
    if any(map(decisions.needs_verdict, entries)):
```

with

```python
    entries, dropped = _stored_entries(item, record, ctx["cfg"])
    record["entries"] = entries
    if dropped:
        listed[1]["dropped"] = dropped
    if any(map(decisions.needs_verdict, entries)):
```

9. (line 356) Replace

```python
    text = stages.prompt("questions").replace("{input}",
```

with

```python
    text = stages.voiced("questions").replace("{input}",
```

- [ ] **Step 8: Ask for them in the prompts.**

The `{voice}` line stands alone on its line: `_voiced` replaces a line that is exactly that.

Edits of `skills/new-product-backlog/scripts/factory_prompts/questions.md`, top to bottom. Each old text occurs once in the file.

1. (line 68) Replace

```markdown
Every text is a single line: no line break, no control character. Write no code and no
file contents in any text, and never three backquotes in a row. Name a file by its path instead. These texts
may be shown to the operator outside the repository.
```

with

```markdown
The operator reads your questions before anything is built, and answers them. This is how
to write to them, in every `question`, `why`, `label`, `leadsTo`, `answer` and `says`:

{voice}

For a question that means:

- `why` is the situation in everyday words, so that the question reads on its own.
- `question` is the question a product manager would be asked.
- A `label` and a `leadsTo` say what somebody who uses the product gets.
- `says` is one sentence of what the factory will do when nobody says otherwise: what the
  recommended option means, or the `answer` of an entry that has one.

None of these names a file, a function, a field or any other name from the code. The exact
names go in `detail`: what the question and its options mean technically. The build and
the review read it beside the answer, and the operator only on asking for it. Code reads it
too, to see whether a choice may be hard to undo, so say there in the exact words what the
choice touches.

Every text is a single line: no line break, no control character. Write no code and no
file contents in any text, and never three backquotes in a row. In `detail`, name a file by
its path instead. These texts may be shown to the operator outside the repository.
```

2. (line 99) Replace

```markdown

No other field is allowed. Code checks that every file, commit, item and precedent you
```

with

```markdown
  - `detail`: optional, 400 characters at most: the exact technical meaning, with the
    names. Give it whenever the everyday words leave out a name the builder needs.
  - `says`: 160 characters at most. Give it for every entry, whatever its `kind`: any of
    them can end as something the factory does without asking.
  - `notice`: `user` when somebody who uses the product would notice what `says` says,
    else `engineering`. Give it for every entry.

A `detail` or a `says` that is too long or not a single line, and a `notice` with another
value, is left out by itself: the operator is then shown the question and the answer
alone. Nothing is cut to fit.

No other field is allowed. For the other fields, code checks that every file, commit, item and precedent you
```

Edit of `skills/new-product-backlog/scripts/factory_prompts/screen.md`. The old text occurs once in the file.

(line 21) Replace

```markdown
   - `door`: the one-way door code found for this item (a schema change, deleting data,
```

with

```markdown
     An entry may also have three texts about it: `detail`, its exact technical meaning
     with the names, `says`, what the factory would do in everyday words, and `notice`,
     who would notice that (`user` or `engineering`). The questions are written in everyday
     words and older precedents are not: read `detail` for the exact meaning when you
     compare a question with a precedent, with the code or with the item.
   - `door`: the one-way door code found for this item (a schema change, deleting data,
```

- [ ] **Step 9: Run the tests and see them pass.**

Run the three commands of Step 4 again, and `python3 -m unittest discover -s tests -p "new_product_backlog_factory_modules_test.py"`. Expected: `OK` four times (83 tests in questions, 140 in decisions, 210 in stages, 2 in modules).

- [ ] **Step 10: Commit.**

```bash
git add -- skills/new-product-backlog/scripts/factory_stages.py skills/new-product-backlog/scripts/factory_questions.py skills/new-product-backlog/scripts/factory_decisions.py skills/new-product-backlog/scripts/factory_prompts/questions.md skills/new-product-backlog/scripts/factory_prompts/screen.md tests/new_product_backlog_factory_questions_test.py tests/new_product_backlog_factory_decisions_test.py tests/new_product_backlog_factory_stages_test.py
git commit -F - -- skills/new-product-backlog/scripts/factory_stages.py skills/new-product-backlog/scripts/factory_questions.py skills/new-product-backlog/scripts/factory_decisions.py skills/new-product-backlog/scripts/factory_prompts/questions.md skills/new-product-backlog/scripts/factory_prompts/screen.md tests/new_product_backlog_factory_questions_test.py tests/new_product_backlog_factory_decisions_test.py tests/new_product_backlog_factory_stages_test.py <<'MSG'
feat(factory): questions before a build are written in everyday words

- the questions run writes in the voice and puts the exact names in detail;
  it says what the factory would do, and who would notice
- the check for what is hard to undo reads the detail too, also one that is
  left out
- a text that is not well-formed, or does not fit the row, is left out by
  itself; no run fails for it

Co-Authored-By: <your model> <noreply@anthropic.com>
MSG
```

---

### Task 4: The exact meaning reaches the brief, the build, the review and the pull request

**Files:**
- Modify: `S/factory_decisions.py` (new `detail_of`; `sections`, line 304 before this plan; new `given`)
- Modify: `S/factory_build.py` (`build_input`, line 2389)
- Modify: `S/factory_review.py` (`review_input`, line 856)
- Modify: `S/factory_asks.py` (new `joined`; `_detail`'s docstring)
- Modify: `S/factory_merge.py` (`_recorded`, line 562)
- Modify: `S/factory_prompts/review.md` and its fixture `T/fixtures/prompts_notes/review.md`
- Test: `T/new_product_backlog_factory_decisions_test.py`, `T/new_product_backlog_factory_stages_test.py`, `T/new_product_backlog_factory_build_test.py`, `T/new_product_backlog_factory_review_test.py`, `T/new_product_backlog_factory_asks_test.py`, `T/new_product_backlog_factory_merge_test.py`, `T/new_product_backlog_factory_cli_test.py`

**Interfaces:**
- Consumes, from Tasks 1 and 3: decisions and assumptions on the row may have `detail`.
- Produces:
  - `decisions.detail_of(record) -> str`: the record's `detail`, or `""`.
  - `decisions.given(obj) -> {"decisions": [...], "assumptions": [...]}`: what a build and a review are given, each entry `{"question", "answer"}` and `"detail"` when it has one.
  - `asks.joined(question, answer) -> str`: `Which name? x`, and `Which name: x` when the question has no question mark at its end. Task 5 uses it.
  - Brief lines that end with ` Detail: <detail>`; one more line, `Detail: <detail>`, under a decision or an assumption in the pull request's detail.

**What this does and why.** The questions are now in plain words. Whoever builds and whoever reviews needs the exact ones, so `detail` goes with the answer into the brief, into the build's and the review's `input.json`, and into the pull request's detail ("Settled while planning", items 6 to 8). `says` and `notice` do not: they are written for the operator.

The build and the review read the decisions through the same two list expressions today, once in each module. They become one function, so that the two cannot be given different texts.

**What must not change.**
- **No hash moves.** `without_brief`, `basis.item`, `input_hash` and `intake.stale` must give what they gave. They do, because the lines stand inside the factory block of the description (`brief_edit`). `test_no_hash_moves_with_a_detail_in_the_lines` holds it.
- A record with no `detail` gives today's brief line, byte for byte.
- `build.md`, `build_full.md` and the build agents' prompts, and `T/fixtures/prompts_0_18_1/`. The build gets `detail` as a key of its input and reads it in the brief.
- `DETAIL_0_19_0` in the merge test stays the text of 0.19.0. Its row has a question that ends in a question mark ("Where?"), and that joint is what this task changes on purpose. So the test compares with `DETAIL_NOW`, which is that text with the one joint changed. A second row, whose questions have no question mark, still gives exactly what 0.19.0 gave.
- `asks._detail`'s counts. They count records. The line `Detail: ...` is no record.
- Every text of the pull request goes through `say` (`factory_merge.safe` for GitHub), the new line too, and each line of the body starts with a mark code wrote.

- [ ] **Step 1: Write the failing tests for the brief, what a run is given, and the hashes.**

Edit of `tests/new_product_backlog_factory_decisions_test.py`. The old text occurs once in the file.

(line 546) Replace

```python
        ])

```

with

```python
        ])

    def test_a_line_ends_with_the_detail_when_the_record_has_one(self):
        obj = {"decisions": [dict(self.OBJ["decisions"][1], detail="`report.csv` or by week?")],
               "assumptions": [dict(self.OBJ["assumptions"][0], detail="`require_admin`.",
                                    says="Only admins see it.", notice="user")]}
        self.assertEqual(decisions.sections(obj), (
            ["Which name? Answer: report-<week>.csv (you) Detail: `report.csv` or by week?"],
            ["Who sees it? Assumed: Admins only. (file src/auth.py) Detail: `require_admin`."]))
        # A row can arrive with a pull: what is not a text adds nothing.
        for bad in (None, "", "  ", 5, ["x"], {}):
            with self.subTest(bad=bad):
                odd = {key: [dict(record, detail=bad) for record in records]
                       for key, records in self.OBJ.items()}
                self.assertEqual(decisions.sections(odd), decisions.sections(self.OBJ))

    def test_what_a_run_is_given_is_the_question_the_answer_and_the_detail(self):
        obj = {"decisions": [dict(self.OBJ["decisions"][0], detail="CSV as RFC 4180."),
                             self.OBJ["decisions"][1], self.OBJ["decisions"][4], "x"],
               "assumptions": [dict(self.OBJ["assumptions"][0], detail="`require_admin`.",
                                    says="Only admins see it.", notice="user"),
                               self.OBJ["assumptions"][1], None]}
        self.assertEqual(decisions.given(obj), {
            "decisions": [{"question": "Which format?", "answer": "Option b. The build does b.",
                           "detail": "CSV as RFC 4180."},
                          {"question": "Which name?", "answer": "report-<week>.csv"}],
            "assumptions": [{"question": "Who sees it?", "answer": "Admins only.",
                             "detail": "`require_admin`."},
                            {"question": "When?", "answer": "Weekly."}]})
        self.assertEqual(decisions.given({}), {"decisions": [], "assumptions": []})

```

Edits of `tests/new_product_backlog_factory_stages_test.py`, top to bottom. Each old text occurs once in the file.

1. (line 28) Replace

```python
import factory_events as events  # noqa: E402
```

with

```python
import factory_decisions as decisions  # noqa: E402
import factory_events as events  # noqa: E402
```

2. (line 1514) Replace

```python
                self.edit(item_id, description=stages.without_sections(text))
                self.assertEqual(self.hashes(), before)
```

with

```python
                self.edit(item_id, description=stages.without_sections(text))
                self.assertEqual(self.hashes(), before)

    def test_no_hash_moves_with_a_detail_in_the_lines(self):
        before = self.hashes()
        decided, assumed = decisions.sections({
            "decisions": [{"question": "Which format?", "detail": "`csv.writer`, RFC 4180.",
                           "answer": {"text": "CSV", "by": "operator"}}],
            "assumptions": [{"question": "Who?", "answer": "Admins.", "source": None,
                             "detail": "d" * core.DETAIL_MAX}]})
        self.assertTrue(decided[0].endswith(" Detail: `csv.writer`, RFC 4180."))
        for item_id in (self.a, self.b):
            with self.subTest(item_id):
                text = core.get_item(self.data(), item_id)["description"]
                self.edit(item_id, description=stages.with_sections(text, decided, assumed, DAY))
                written = core.get_item(self.data(), item_id)["description"]
                self.assertIn("Detail: `csv.writer`", written)
                self.assertIn("Detail: " + "d" * core.DETAIL_MAX, written)      # whole
                self.assertEqual(self.hashes(), before)
```

- [ ] **Step 2: Write the failing tests for the two inputs and the review's prompt.**

Edit of `tests/new_product_backlog_factory_build_test.py`. The old text occurs once in the file.

(line 3651) Replace

```python
        self.assertEqual(payload["triage"], {"taskType": "feature", "complexity": "moderate",
```

with

```python
        # A record with a detail brings it, and nothing written for the operator.
        decisions[0]["detail"] = "`json.dump`."
        assumptions[0].update(detail="`require_admin`.", says="Only admins.", notice="user")
        payload = build.build_input(item, self.cfg, core.load(self.backlog), self.ctx())
        self.assertEqual(payload["decisions"], [{"question": "Which format?", "answer":
                                                 "JSON. An object.", "detail": "`json.dump`."}])
        self.assertEqual(payload["assumptions"], [{"question": "Who?", "answer": "Admins.",
                                                   "detail": "`require_admin`."}])
        self.assertEqual(payload["triage"], {"taskType": "feature", "complexity": "moderate",
```

Edits of `tests/new_product_backlog_factory_review_test.py`, top to bottom. Each old text occurs once in the file.

1. (line 387) Replace

```python
            self.assertIn(words, text)

    def test_the_prompt_names_every_key_of_the_input(self):
```

with

```python
            self.assertIn(words, text)

    def test_it_names_the_detail_of_a_decision_and_of_an_assumption(self):
        self.assertEqual(self.text().count("its `question`, its `answer` and, when it has one, "
                                           "its `detail`: the exact technical meaning"), 2)

    def test_the_prompt_names_every_key_of_the_input(self):
```

2. (line 1148) Replace

```python
        self.assertEqual(payload["assumptions"], [{"question": "Where?", "answer": "In src/."}])

```

with

```python
        self.assertEqual(payload["assumptions"], [{"question": "Where?", "answer": "In src/."}])
        decided[0]["detail"] = "`json.dump`."
        assumed[0].update(detail="Beside src/thing.py.", says="It sits with the rest.",
                          notice="engineering")
        payload = self.payload(item)
        self.assertEqual(payload["decisions"], [{"question": "Which format?", "answer":
                                                 "JSON. A JSON file.", "detail": "`json.dump`."}])
        self.assertEqual(payload["assumptions"], [{"question": "Where?", "answer": "In src/.",
                                                   "detail": "Beside src/thing.py."}])

```

Edit of `tests/fixtures/prompts_notes/review.md`. The old text occurs once in the file.

(line 20) Replace

```markdown
     its `question` and `answer`. The change must follow them.
   - `assumptions`: the questions answered by what the project plainly does, each with
     its `question` and `answer`. The change must follow them too.
```

with

```markdown
     its `question`, its `answer` and, when it has one, its `detail`: the exact technical
     meaning. The change must follow them.
   - `assumptions`: the questions answered by what the project plainly does, each with
     its `question`, its `answer` and, when it has one, its `detail`: the exact technical
     meaning. The change must follow them too.
```

- [ ] **Step 3: Write the failing tests for the pull request's detail.**

Edit of `tests/new_product_backlog_factory_asks_test.py`. The old text occurs once in the file.

(line 1140) Replace

```python
    def test_an_ask_of_a_wrong_shape_raises_nothing(self):
```

with

```python
    def test_a_question_and_its_answer_on_one_line(self):
        self.assertEqual(asks.joined("Which name?", "x"), "Which name? x")
        self.assertEqual(asks.joined("Which name", "x"), "Which name: x")

    def test_an_ask_of_a_wrong_shape_raises_nothing(self):
```

Edits of `tests/new_product_backlog_factory_merge_test.py`, top to bottom. Each old text occurs once in the file.

1. (line 164) Replace

```python
FOLD = "<details>\n<summary>"
```

with

```python
# What stands there now. One thing moved in 0.21.0: a question that ends with
# "?" is joined to what follows by a space, where 0.19.0 wrote "Where?: ".
DETAIL_NOW = DETAIL_0_19_0.replace("- Where?: docs/", "- Where? docs/")
FOLD = "<details>\n<summary>"
```

2. (line 721) Replace

```python
        self.assertEqual(detail_of(body_of(item())), DETAIL_0_19_0)
```

with

```python
        # The one thing that did is how a question that ends with "?" is
        # joined, so a row without one gives 0.19.0's text to the letter.
        self.assertNotEqual(DETAIL_NOW, DETAIL_0_19_0)
        self.assertEqual(detail_of(body_of(item())), DETAIL_NOW)
        plain = item()
        plain["factory"]["build"]["choices"][0]["question"] = "The folder"
        self.assertEqual(detail_of(body_of(plain)),
                         DETAIL_0_19_0.replace("- Where?: ", "- The folder: "))
```

3. (line 733) Replace

```python
                         + DETAIL_0_19_0 + LAST)
```

with

```python
                         + DETAIL_NOW + LAST)
```

4. (line 845) Replace

```python
        self.assertEqual(detail_of(got), DETAIL_0_19_0)
```

with

```python
        self.assertEqual(detail_of(got), DETAIL_NOW)
```

5. (line 1070) Replace

```python
    def test_the_fold_without_a_count_says_full_detail(self):
```

with

```python
    def test_a_detail_stands_on_a_line_of_its_own_under_its_record(self):
        it = item(decisions=[{"id": "Q1", "question": "Which one?", "options": [],
                              "detail": "`a.py` or `b.py`, see #7?",
                              "answer": {"by": "operator", "text": "The first"}}],
                  assumptions=[{"question": "Who reads it", "answer": "Everybody.",
                                "detail": "d" * core.DETAIL_MAX},
                               {"question": "When?", "answer": "Weekly."}])
        zwsp = merge.ZWSP
        self.assertIn("## Decisions\n\n"
                      "- Which one? The first (answered by the operator)\n"
                      f"- Detail: \\`a.py\\` or \\`b.py\\`, see #{zwsp}7?\n\n"
                      "## Assumptions\n\n"
                      "- Who reads it: Everybody.\n"
                      "- Detail: " + "d" * core.DETAIL_MAX + "\n"
                      "- When? Weekly.\n", body_of(it))
        self.assertEqual([s for s in merge.detail_sections(it) if s["head"] == "Decisions"],
                         [{"head": "Decisions", "lines": [
                             "Which one? The first (answered by the operator)",
                             "Detail: `a.py` or `b.py`, see #7?"]}])
        # The count in the fold's title is of the records.
        self.assertIn("1 decision, 2 assumptions", body_of(it))

    def test_the_fold_without_a_count_says_full_detail(self):
```

6. (line 1076) Replace

```python
        self.assertIn("- Where?: docs/. Why: The convention.", text)
```

with

```python
        self.assertIn("- Where? docs/. Why: The convention.", text)
```

7. (line 3794) Replace

```python
                 "lines": ["Where?: docs/. Why: The convention."]},
                {"head": "Left out on purpose", "lines": ["Link it from the README."]}]})

    def test_the_sections_hold_what_the_ask_counts(self):
        # On rows of any shape, the lines of each section are as many as the
        # ask's detail says, and the same as in the pull request's text.
```

with

```python
                 "lines": ["Where? docs/. Why: The convention."]},
                {"head": "Left out on purpose", "lines": ["Link it from the README."]}]})

    def test_the_sections_hold_what_the_ask_counts(self):
        # On rows of any shape, the records of each section are as many as the
        # ask's detail says (a record's own detail is one line more under it),
        # and the lines the same as in the pull request's text.
```

8. (line 3818) Replace

```python
                decisions=some(lambda: dict(said("question"), answer=rng.choice(
                    [None, "x", {"text": rng.choice(texts), "by": rng.choice(["operator", []])},
                     {"option": rng.choice(["a", []]), "by": "default"}]),
                    options=rng.choice([None, [{"key": "a", "label": rng.choice(texts)}]]))),
                assumptions=some(lambda: said("question", "answer")))
```

with

```python
                decisions=some(lambda: dict(said("question", "detail"), answer=rng.choice(
                    [None, "x", {"text": rng.choice(texts), "by": rng.choice(["operator", []])},
                     {"option": rng.choice(["a", []]), "by": "default"}]),
                    options=rng.choice([None, [{"key": "a", "label": rng.choice(texts)}]]))),
                assumptions=some(lambda: said("question", "answer", "detail")))
```

9. (line 3827) Replace

```python
                self.assertEqual({key: len(sections.get(head, [])) for key, head in heads},
                                 counts)
```

with

```python
                more = {key: sum(1 for r in row["factory"][key] if isinstance(r, dict)
                                 and isinstance(r.get("detail"), str) and r["detail"])
                        for key in ("decisions", "assumptions")}
                self.assertEqual({key: len(sections.get(head, [])) - more.get(key, 0)
                                  for key, head in heads}, counts)
```

10. (line 3845) Replace

```python
            {"head": "Choices the build made", "lines": ["Where?: docs/. Why: The convention."]},
            {"head": "Decisions",
             "lines": ["Which?: option b, The blue one (answered by the operator)"]},
            {"head": "Assumptions", "lines": ["Who reads it?: Mail @team, see #7."]},
```

with

```python
            {"head": "Choices the build made", "lines": ["Where? docs/. Why: The convention."]},
            {"head": "Decisions",
             "lines": ["Which? option b, The blue one (answered by the operator)"]},
            {"head": "Assumptions", "lines": ["Who reads it? Mail @team, see #7."]},
```

Edit of `tests/new_product_backlog_factory_cli_test.py`. The old text occurs once in the file.

(line 1895) Replace

```python
            "      - Where?: docs/guide.md. Why: The convention.",
```

with

```python
            "      - Where? docs/guide.md. Why: The convention.",
```

- [ ] **Step 4: Run them and see them fail.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_decisions_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_stages_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_asks_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_build_test.py" -k InputTest -k PromptTest
python3 -m unittest discover -s tests -p "new_product_backlog_factory_cli_test.py" -k Pr
python3 -m unittest discover -s tests -p "new_product_backlog_factory_review_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_merge_test.py"
```

The last two take a minute or two each. Expected: `module 'factory_decisions' has no attribute 'given'` and a brief line without its ` Detail: ` in the decisions module; the same missing ending in the stages module; `module 'factory_asks' has no attribute 'joined'`; no `detail` in the build's and the review's input; a filled `review.md` that differs from its fixture; `Where?: docs/` where `Where? docs/` is expected, and no `Detail: ` line, in the merge and the command line modules.

- [ ] **Step 5: End the brief's lines with the detail, and give it to both runs.**

Edit of `skills/new-product-backlog/scripts/factory_decisions.py`. The old text occurs once in the file.

(line 319) Replace

```python
def sections(obj: dict) -> tuple:
    """(decisions lines, assumptions lines) for the brief: one line per
    settled decision, "<question> Answer: <answer> (<who settled it>)", and
    one per assumption, "<question> Assumed: <answer> (<source>)"."""
    decided = [f"{d['question']} Answer: {answer_text(d)} ({who(d['answer'])})"
               for d in obj.get("decisions") or [] if isinstance(d, dict) and "answer" in d]
    assumed = [f"{a['question']} Assumed: {a['answer']} ({source_words(a.get('source'))})"
               for a in obj.get("assumptions") or [] if isinstance(a, dict)]
    return decided, assumed
```

with

```python
def detail_of(record: dict) -> str:
    """The `detail` of a decision or an assumption: the exact technical
    meaning of its question, or "" when it has none. What is not a text, on
    a row that arrived with a pull, is none."""
    detail = record.get("detail")
    return detail if isinstance(detail, str) and detail.strip() else ""


def sections(obj: dict) -> tuple:
    """(decisions lines, assumptions lines) for the brief: one line per
    settled decision, "<question> Answer: <answer> (<who settled it>)", and
    one per assumption, "<question> Assumed: <answer> (<source>)", each with
    " Detail: <detail>" at its end when the record has one. The lines stand
    inside the factory block (brief_edit), so no hash moves with a detail."""
    def ending(record):
        return f" Detail: {detail_of(record)}" if detail_of(record) else ""

    decided = [f"{d['question']} Answer: {answer_text(d)} ({who(d['answer'])}){ending(d)}"
               for d in obj.get("decisions") or [] if isinstance(d, dict) and "answer" in d]
    assumed = [f"{a['question']} Assumed: {a['answer']} ({source_words(a.get('source'))})"
               f"{ending(a)}" for a in obj.get("assumptions") or [] if isinstance(a, dict)]
    return decided, assumed


def given(obj: dict) -> dict:
    """{"decisions", "assumptions"}: what a build and a review are given of
    the factory object `obj`: the question and the answer of each settled
    decision and of each assumption, and its `detail` when it has one. Not
    `says` or `notice`: they are written for the operator."""
    def told(record, answer):
        found = {"question": record.get("question"), "answer": answer}
        if detail_of(record):
            found["detail"] = detail_of(record)
        return found

    return {"decisions": [told(d, answer_text(d)) for d in obj.get("decisions") or []
                          if isinstance(d, dict) and "answer" in d],
            "assumptions": [told(a, a.get("answer")) for a in obj.get("assumptions") or []
                            if isinstance(a, dict)]}
```

Edit of `skills/new-product-backlog/scripts/factory_build.py`. The old text occurs once in the file.

(line 2410) Replace

```python
        "decisions": [{"question": d["question"], "answer": decisions.answer_text(d)}
                      for d in obj.get("decisions") or []
                      if isinstance(d, dict) and "answer" in d],
        "assumptions": [{"question": a.get("question"), "answer": a.get("answer")}
                        for a in obj.get("assumptions") or [] if isinstance(a, dict)],
```

with

```python
        **decisions.given(obj),
```

Edit of `skills/new-product-backlog/scripts/factory_review.py`. The old text occurs once in the file.

(line 874) Replace

```python
        "decisions": [{"question": d["question"], "answer": decisions.answer_text(d)}
                      for d in obj.get("decisions") or []
                      if isinstance(d, dict) and "answer" in d],
        "assumptions": [{"question": a.get("question"), "answer": a.get("answer")}
                        for a in obj.get("assumptions") or [] if isinstance(a, dict)],
```

with

```python
        **decisions.given(obj),
```

Edit of `skills/new-product-backlog/scripts/factory_prompts/review.md`. The old text occurs once in the file.

(line 20) Replace

```markdown
     its `question` and `answer`. The change must follow them.
   - `assumptions`: the questions answered by what the project plainly does, each with
     its `question` and `answer`. The change must follow them too.
```

with

```markdown
     its `question`, its `answer` and, when it has one, its `detail`: the exact technical
     meaning. The change must follow them.
   - `assumptions`: the questions answered by what the project plainly does, each with
     its `question`, its `answer` and, when it has one, its `detail`: the exact technical
     meaning. The change must follow them too.
```

- [ ] **Step 6: Write it under its record in the pull request's detail.**

Edits of `skills/new-product-backlog/scripts/factory_asks.py`, top to bottom. Each old text occurs once in the file.

1. (line 792) Replace

```python
def _changed(built, said) -> tuple:
```

with

```python
def joined(question, answer) -> str:
    """A question and what was answered, on one line: "Which name: x", and
    after a question mark no colon, "Which name? x"."""
    return f"{question} {answer}" if question.endswith("?") else f"{question}: {answer}"


def _changed(built, said) -> tuple:
```

2. (line 819) Replace

```python
    factory_merge._recorded lists it."""
```

with

```python
    factory_merge._recorded lists it (a record's own `detail` is a line
    there and no record)."""
```

Edits of `skills/new-product-backlog/scripts/factory_merge.py`, top to bottom. Each old text occurs once in the file.

1. (line 566) Replace

```python
    factory_asks._detail counts. The one reading of them: the pull request's
```

with

```python
    factory_asks._detail counts. A decision or an assumption with a `detail`
    (the exact technical meaning of its question) has one line more under
    it, "Detail: <detail>", which counts as no record. The one reading of them: the pull request's
```

2. (line 571) Replace

```python
    decided = []
    for decision in _list(obj.get("decisions")):
        said, by = _answered(decision)
        decided.append(f"{say(decision.get('question'), core.QUESTION_MAX)}: "
                       f"{say(said, core.WRITTEN_ANSWER_MAX)}"
                       + (f" (answered by {by})" if by else ""))
    return [
        ("Choices the build made", [
            f"{say(c.get('question'), core.QUESTION_MAX)}: {say(c.get('choice'), core.CHOICE_MAX)}"
            f". Why: {say(c.get('why'), core.WHY_MAX)}" for c in _list(built.get("choices"))]),
        ("Decisions", decided),
        ("Assumptions", [
            f"{say(a.get('question'), core.QUESTION_MAX)}: "
            f"{say(a.get('answer'), core.ENTRY_ANSWER_MAX)}"
            for a in _list(obj.get("assumptions"))]),
```

with

```python
    decided, assumed = [], []

    def add(lines, record, answer, by=None):
        lines.append(asks.joined(say(record.get("question"), core.QUESTION_MAX), answer)
                     + (f" (answered by {by})" if by else ""))
        detail = record.get("detail")
        if isinstance(detail, str) and store.one_line(detail):
            lines.append("Detail: " + say(detail, core.DETAIL_MAX))

    for decision in _list(obj.get("decisions")):
        said, by = _answered(decision)
        add(decided, decision, say(said, core.WRITTEN_ANSWER_MAX), by)
    for assumption in _list(obj.get("assumptions")):
        add(assumed, assumption, say(assumption.get("answer"), core.ENTRY_ANSWER_MAX))
    return [
        ("Choices the build made", [
            asks.joined(say(c.get("question"), core.QUESTION_MAX),
                        say(c.get("choice"), core.CHOICE_MAX))
            + f". Why: {say(c.get('why'), core.WHY_MAX)}" for c in _list(built.get("choices"))]),
        ("Decisions", decided),
        ("Assumptions", assumed),
```

- [ ] **Step 7: Run the tests and see them pass.**

Run the seven commands of Step 4 again, and `python3 -m unittest discover -s tests -p "new_product_backlog_factory_modules_test.py"`. Expected: `OK` eight times (142 tests in decisions, 211 in stages, 85 in asks, 174 in review, 290 in merge).

- [ ] **Step 8: Commit.**

```bash
git add -- skills/new-product-backlog/scripts/factory_decisions.py skills/new-product-backlog/scripts/factory_build.py skills/new-product-backlog/scripts/factory_review.py skills/new-product-backlog/scripts/factory_asks.py skills/new-product-backlog/scripts/factory_merge.py skills/new-product-backlog/scripts/factory_prompts/review.md tests/fixtures/prompts_notes/review.md tests/new_product_backlog_factory_decisions_test.py tests/new_product_backlog_factory_stages_test.py tests/new_product_backlog_factory_build_test.py tests/new_product_backlog_factory_review_test.py tests/new_product_backlog_factory_asks_test.py tests/new_product_backlog_factory_merge_test.py tests/new_product_backlog_factory_cli_test.py
git commit -F - -- skills/new-product-backlog/scripts/factory_decisions.py skills/new-product-backlog/scripts/factory_build.py skills/new-product-backlog/scripts/factory_review.py skills/new-product-backlog/scripts/factory_asks.py skills/new-product-backlog/scripts/factory_merge.py skills/new-product-backlog/scripts/factory_prompts/review.md tests/fixtures/prompts_notes/review.md tests/new_product_backlog_factory_decisions_test.py tests/new_product_backlog_factory_stages_test.py tests/new_product_backlog_factory_build_test.py tests/new_product_backlog_factory_review_test.py tests/new_product_backlog_factory_asks_test.py tests/new_product_backlog_factory_merge_test.py tests/new_product_backlog_factory_cli_test.py <<'MSG'
feat(factory): the exact meaning of a question reaches the build and the review

- the brief's line, the build's and the review's input and the pull request's
  detail carry a decision's or an assumption's detail
- a build and a review are given the answers by one function
- a question that ends in a question mark is joined to its answer without a
  colon

Co-Authored-By: <your model> <noreply@anthropic.com>
MSG
```

---

### Task 5: Why a decision waits, and the decision card

**Files:**
- Modify: `S/factory_asks.py` (the module's docstring; new `WAITS_MAX`, `CARD_LINE_MAX`, `WHEN_MAX`, `WAITS`, `GOES` before `_CARRIED`, line 458; a new section at the end of the file: `waits`, `_open`, `_assumption`, `_open_headline`, `decision_card`, `decision_lines`)
- Modify: `S/factory_decisions.py` (the imports; new `waits_text` before `_due`)
- Modify: `S/factory.py` (the imports; `status`, line 2911, and its docstring; new `_questions_ask` before `_shown_entry`, line 3069)
- Test: `T/new_product_backlog_factory_asks_test.py` (new `WaitsTest`, `DecisionCardTest`, `DecisionLinesTest`), `T/new_product_backlog_factory_decisions_test.py` (new `WaitsTextTest`; `StatusTest`)

**Interfaces:**
- Consumes:
  - From Task 1, in `core`: `DETAIL_MAX`, `SAYS_MAX`. From Task 3: rows whose decisions hold `detail` and whose assumptions hold `detail`, `says`, `notice`. From Task 4: `asks.joined(question, answer)`.
  - From the code of today: `asks._cause(why, room)`, `asks._fill`, `asks._number`, `decisions.doubted`, `decisions._screened_here`, `decisions.STATED`, `decisions.UNNAMED`, `triage._recorded_door(obj)`, `store.stage_mode(cfg, name)`, `store.stopped(path)`.
- Produces:
  - `asks.WAITS`, with the keys `on`, `on-passed`, `on-stopped`, `report`, `report-passed`, `waits`, `doubted`, `door`, `door-stated`, `door-plain`; `asks.WAITS_MAX` (300); `asks.CARD_LINE_MAX` (300); `asks.GOES`.
  - `asks.waits(key, label="", when="", door=None) -> str`.
  - `decisions.waits_text(item, decision, cfg, now, when, stopped=False) -> {"key", "text", "clock"}`. `when` is the deadline as the caller shows a time; with `""` it is said in UTC as `YYYY-MM-DD HH:MM UTC`.
  - `asks.decision_card(item, waits) -> dict | None`, with exactly the keys `headline`, `open`, `goes`, `user`, `engineering`. Each of `open` is `{"id", "context", "question", "options", "waits", "clock", "detail"}`, each option `{"key", "label", "leadsTo", "recommended"}`, each of `user` and `engineering` `{"index", "text", "question", "answer", "detail"}`.
  - `asks.decision_lines(card, full=False) -> [[kind, text]]`, with the kinds `head`, `context`, `question`, `option`, `leads`, `waits`, `count`, `says`, `detail`.
  - A board entry of `factory.status` with an open decision or an assumption has `questionsAsk`.

**What this does and why.** One function in Python says why an open question waits, and one card holds what the operator is asked and told before a build ("Settled while planning", items 9 and 21). The tab, the command line and Telegram read them in later tasks.

**Each sentence rests on the code that settles a decision at its deadline** (`_due`: the item is at `decide`, `_takes_defaults`, `_default_due`):

| Key | True because |
|---|---|
| `on`, `on-passed`, `on-stopped` | mode `on`, `_screened_here`, reversible, no doubted precedent, a recommended option and a deadline: exactly what `_apply` settles, at the first tick after the deadline. A factory that is off or stopped has no tick, so it says "once it is running again" |
| `report`, `report-passed` | in any other mode `tick_step` settles nothing |
| `waits` | not at `decide`, put there by hand, or no option or deadline: `_takes_defaults` or `_default_due` says no |
| `doubted` | `decisions.doubted` |
| `door`, `door-stated`, `door-plain` | `reversible` is not true. `door-stated` only for `STATED`, a run's own word. A cause is named only when the row's record is the flag the decision names |

One case is stricter than the decision's own record. A reversible decision at `decide` on a row whose recorded flag came later (a merge can write one, `intake._door_onto`) takes no default, and the next tick closes it. So it is said as a door at once.

**The headline is true of where the item is.** Only at `decide` does an item wait for its answers (`ready_to_leave` needs none open). An item moved by hand to `build` is built with its question open, because the build waits for no answer. So at `decide` the headline is "One question needs your answer before this can be built" (or "<n> questions need ..."), and at any other stage, or with a stage that cannot be read, it is "One question on this item is still open" (or "<n> questions on this item are still open").

`waits_text` does not run the door check on the item's text. The status asks it for every open decision on each refresh of the tab. An item that gained a door through an edit is closed by the next tick, and the sentence is right from then on. The tab's sentence has that same gap today.

**What must not change.**
- **`factory_notify.DEADLINE_TEXTS`, `DOUBTED_TEXT`, `DOOR_END`, `deadline_text`, and `dxDeadlineText` in `E`.** `DeadlineWordingTest` ties the Python sentences to the tab's. They change together, in one commit, in Task 12. Do not touch them here, and do not touch that test.
- `_default_due`, `_takes_defaults`, `_close_doors`, `tick_step`, `digest`. This task reads the same records and decides nothing.
- `factory.status` never fails on a row. `oneClickDoor` and its two companions are sent as they are.
- `factory_asks` imports no further module.

- [ ] **Step 1: Write the failing tests for the sentences, the card and its lines.**

Edit of `tests/new_product_backlog_factory_asks_test.py`. The old text occurs once in the file.

(line 1156) Replace

```python
if __name__ == "__main__":
```

with

```python
# ------------------------------------------------ the questions of an item ----

FLAG = {"name": "publish", "matched": WHY}
WAITS_SAID = {
    "on": "If you do not answer by 2026-12-22 15:00 UTC, the factory goes with Keep it.",
    "on-passed": "The time to answer has passed. The factory goes with Keep it the next time "
                 "it runs.",
    "on-stopped": "The time to answer has passed. The factory goes with Keep it once it is "
                  "running again.",
    "report": "This waits for your answer. The factory chooses nothing by itself in this "
              "project. Left to itself it would go with Keep it at 2026-12-22 15:00 UTC.",
    "report-passed": "This waits for your answer. The factory chooses nothing by itself in this "
                     "project. Left to itself it would have gone with Keep it by now.",
    "waits": "This waits for your answer. Nothing is chosen for you.",
    "doubted": "An earlier answer of yours may fit here, but the factory is not sure it does. "
               "This waits for your answer.",
    "door": "This one waits for you, with no deadline: it was flagged as possibly hard to undo "
            'because of the word "publish" in the notes.',
    "door-stated": "This one waits for you, with no deadline: the factory judged that it may be "
                   "hard to undo.",
    "door-plain": "This one waits for you, with no deadline: it was flagged as possibly hard to "
                  "undo.",
}


class WaitsTest(unittest.TestCase):
    def said(self, key, label="Keep it", when="2026-12-22 15:00 UTC", door=FLAG):
        return asks.waits(key, label, when, door)

    def test_every_sentence_word_for_word(self):
        self.assertEqual(set(asks.WAITS), set(WAITS_SAID))
        for key, sentence in WAITS_SAID.items():
            with self.subTest(key=key):
                self.assertEqual(self.said(key), sentence)

    def test_every_sentence_is_in_the_voice_and_within_its_limit(self):
        # The longest label, and a cause far over the room it has.
        for key in asks.WAITS:
            for door in (FLAG, {"name": "deploy", "matched": "path " + "folder/" * 80 + "ci.yml"},
                         {"name": "x", "matched": f"carried from {'n' * 300} by a merge: {WHY}"}):
                with self.subTest(key=key, door=door["name"]):
                    text = self.said(key, label="w" * core.LABEL_MAX, door=door)
                    self.assertTrue(core.is_plain_line(text, asks.WAITS_MAX), (len(text), text))
                    self.assertNotRegex(text, r"[{}]|\s\s|None")
            self.assertEqual(factory_words(asks.WAITS[key]), [], key)

    def test_a_flag_with_no_cause_on_record_names_none(self):
        for door in (None, {}, {"name": "publish"}, {"name": "publish", "matched": "  "},
                     {"matched": 5}, "publish"):
            with self.subTest(door=door):
                self.assertEqual(self.said("door", door=door), WAITS_SAID["door-plain"])

    def test_what_cannot_be_said_whole_says_that_it_waits(self):
        for key in (None, 5, [], {}, "nothing"):
            self.assertEqual(self.said(key), WAITS_SAID["waits"])
        self.assertEqual(self.said("on", label=""), WAITS_SAID["waits"])
        self.assertEqual(self.said("report", when=""), WAITS_SAID["waits"])
        # The sentences that hold no time need none.
        self.assertEqual(self.said("on-passed", when=""), WAITS_SAID["on-passed"])

    def test_values_of_every_wrong_kind_raise_nothing(self):
        for key in asks.WAITS:
            for value in WRONG:
                with self.subTest(key=key, value=repr(value)):
                    text = asks.waits(key, value, value, value)
                    self.assertTrue(core.is_plain_line(text, asks.WAITS_MAX), text)


def choice(key, label=None, leads=None) -> dict:
    return {"key": key, "label": label or f"Option {key}", "leadsTo": leads or f"It does {key}."}


def question(n=1, **over) -> dict:
    """An open decision, as decisions.build stores one."""
    return {"id": f"Q{n}", "question": f"Which format does export {n} use?",
            "context": "The format decides what the reader can open.",
            "options": [choice("b"), choice("a")], "recommended": "b", "reversible": True,
            "door": None, "raisedAt": "2026-12-20T15:00:00Z", "raisedBy": "factory",
            "deadline": "2026-12-22T15:00:00Z", **over}


def assumed(n=1, **over) -> dict:
    return {"question": f"Where does part {n} live?", "answer": f"In place {n}.",
            "source": None, **over}


def asked(decided=(), assumed_=()) -> dict:
    return {"id": "BL-012", "name": "Export", "factory": {
        "stage": "decide", "decisions": copy.deepcopy(list(decided)),
        "assumptions": copy.deepcopy(list(assumed_))}}


class DecisionCardTest(unittest.TestCase):
    SAID = {"Q1": {"key": "on", "text": "It waits until noon.", "clock": True}}

    def test_an_open_question(self):
        card = asks.decision_card(asked([question(detail="`csv.writer` or `json.dump`?")]),
                                  self.SAID)
        self.assertEqual(card, {
            "headline": "One question needs your answer before this can be built",
            "open": [{"id": "Q1", "context": "The format decides what the reader can open.",
                      "question": "Which format does export 1 use?",
                      "options": [{"key": "b", "label": "Option b", "leadsTo": "It does b.",
                                   "recommended": True},
                                  {"key": "a", "label": "Option a", "leadsTo": "It does a.",
                                   "recommended": False}],
                      "waits": "It waits until noon.", "clock": True,
                      "detail": "`csv.writer` or `json.dump`?"}],
            "goes": "", "user": [], "engineering": []})

    def test_a_question_nothing_is_said_of_has_no_reason_to_wait(self):
        for said in ({}, None, [], {"Q1": None}, {"Q1": {"text": 5, "clock": 1}}):
            with self.subTest(said=said):
                [shown] = asks.decision_card(asked([question()]), said)["open"]
                self.assertEqual((shown["waits"], shown["clock"], shown["detail"]),
                                 ("", False, ""))

    def test_the_headline_counts_the_open_ones_alone(self):
        settled = question(3, answer={"option": "a", "by": "operator", "at": "x"})
        card = asks.decision_card(asked([question(1), settled, question(2)]), {})
        self.assertEqual(card["headline"],
                         "2 questions need your answer before this can be built")
        self.assertEqual([d["id"] for d in card["open"]], ["Q1", "Q2"])
        self.assertIsNone(asks.decision_card(asked([settled]), {}))

    def test_only_where_the_item_waits_does_the_headline_say_the_build_waits(self):
        # Moved on by hand, an item is built with its question still open.
        forms = {1: ("One question needs your answer before this can be built",
                     "One question on this item is still open"),
                 2: ("2 questions need your answer before this can be built",
                     "2 questions on this item are still open")}
        for count, (waiting, elsewhere) in forms.items():
            item = asked([question(n + 1) for n in range(count)])
            self.assertEqual(asks.decision_card(item, {})["headline"], waiting)
            for stage in ("groom", "questions", "build", "merge", "parked"):
                with self.subTest(count=count, stage=stage):
                    item["factory"]["stage"] = stage
                    self.assertEqual(asks.decision_card(item, {})["headline"], elsewhere)
        for text in (*forms[1], *forms[2]):
            self.assertTrue(core.is_plain_line(text, asks.CARD_LINE_MAX), text)
            self.assertEqual(factory_words(text), [], text)

    def test_a_row_with_no_readable_stage_claims_less(self):
        item = asked([question()])
        del item["factory"]["stage"]
        self.assertEqual(asks.decision_card(item, {})["headline"],
                         "One question on this item is still open")
        for value in WRONG:
            with self.subTest(stage=repr(value)):
                item["factory"]["stage"] = value
                self.assertEqual(asks.decision_card(item, {})["headline"],
                                 "One question on this item is still open")

    def test_the_assumptions_are_told_apart_by_who_would_notice(self):
        card = asks.decision_card(asked((), [
            assumed(1),                                                 # stored before 0.21.0
            assumed(2, says="The export opens in a spreadsheet.", notice="user", detail="CSV."),
            assumed(3, says="It is kept beside the report.", notice="engineering"),
            assumed(4, notice="user"),                                  # nothing to say of it
            assumed(5, says="It keeps the old name."),                  # nobody said who notices
            assumed(6, question="Its name")]), {})
        self.assertEqual((card["headline"], card["open"]), ("", []))
        self.assertEqual(card["goes"],
                         "The factory will go ahead on these unless you say otherwise")
        self.assertEqual(card["user"], [{
            "index": 1, "text": "The export opens in a spreadsheet.",
            "question": "Where does part 2 live?", "answer": "In place 2.", "detail": "CSV."}])
        self.assertEqual([(a["index"], a["text"]) for a in card["engineering"]], [
            (0, "Where does part 1 live? In place 1."), (2, "It is kept beside the report."),
            (3, "Where does part 4 live? In place 4."), (4, "It keeps the old name."),
            (5, "Its name: In place 6.")])
        self.assertEqual(card["engineering"][0], {
            "index": 0, "text": "Where does part 1 live? In place 1.",
            "question": "Where does part 1 live?", "answer": "In place 1.", "detail": ""})

    def test_an_index_is_the_place_in_the_stored_list(self):
        # A dispute names the assumption by it, so what is left out still counts.
        card = asks.decision_card(asked((), [assumed(1), assumed(2)]), {})
        self.assertEqual([a["index"] for a in card["engineering"]], [0, 1])
        broken = asked()
        broken["factory"]["assumptions"] = [None, {"question": 5}, assumed(3)]
        self.assertEqual([a["index"] for a in
                          asks.decision_card(broken, {})["engineering"]], [2])

    def test_a_row_with_neither_has_no_card(self):
        for item in (asked(), {"id": "BL-1"}, {"factory": None}, None, [], "x"):
            self.assertIsNone(asks.decision_card(item, {}))

    def test_a_damaged_row_raises_nothing(self):
        for value in WRONG:
            damaged = [
                {"factory": value}, {"factory": {"decisions": value, "assumptions": value}},
                asked([dict.fromkeys(question(), value)], [dict.fromkeys(assumed(), value)]),
                asked([{"id": value, "question": "Which one?", "options": value,
                        "recommended": value}],
                      [{"question": "Where?", "answer": "Here.", "says": value, "notice": value,
                        "detail": value}]),
                asked([question(options=[{"key": value, "label": value, "leadsTo": value}])])]
            for item in damaged:
                for said in (value, {"Q1": value}):
                    with self.subTest(item=str(item)[:70], said=str(said)[:20]):
                        card = asks.decision_card(item, said)
                        json.dumps(card)
                        for full in (False, True):
                            asks.decision_lines(card, full)


class DecisionLinesTest(unittest.TestCase):
    def card(self) -> dict:
        return asks.decision_card(
            asked([question(1, detail="`csv` or `json`?"), question(2)],
                  [assumed(1, says="The page keeps its name.", notice="user", detail="`title`."),
                   assumed(2, detail="`src/report.py`."), assumed(3)]),
            {"Q1": {"text": "It waits.", "clock": False}})

    FIRST = [["head", "2 questions need your answer before this can be built"],
             ["context", "The format decides what the reader can open."],
             ["question", "Which format does export 1 use?"],
             ["option", "b) Option b  (recommended)"], ["leads", "It does b."],
             ["option", "a) Option a"], ["leads", "It does a."],
             ["waits", "It waits."]]
    SECOND = [["context", "The format decides what the reader can open."],
              ["question", "Which format does export 2 use?"],
              ["option", "b) Option b  (recommended)"], ["leads", "It does b."],
              ["option", "a) Option a"], ["leads", "It does a."]]

    def test_the_card_in_order(self):
        self.assertEqual(asks.decision_lines(self.card()), self.FIRST + self.SECOND + [
            ["head", "The factory will go ahead on these unless you say otherwise"],
            ["count", "What users will notice (1)"], ["says", "- The page keeps its name."],
            ["count", "Engineering choices (2)"]])

    def test_in_full_every_detail_and_every_engineering_choice(self):
        self.assertEqual(asks.decision_lines(self.card(), full=True),
                         self.FIRST + [["detail", "`csv` or `json`?"]] + self.SECOND + [
            ["head", "The factory will go ahead on these unless you say otherwise"],
            ["count", "What users will notice (1)"], ["says", "- The page keeps its name."],
            ["detail", "`title`."],
            ["count", "Engineering choices (2)"],
            ["says", "- Where does part 2 live? In place 2."], ["detail", "`src/report.py`."],
            ["says", "- Where does part 3 live? In place 3."]])

    def test_a_section_with_nothing_in_it_has_no_line(self):
        only = asks.decision_card(asked([question(1)]), {})
        self.assertEqual([kind for kind, _ in asks.decision_lines(only)],
                         ["head", "context", "question", "option", "leads", "option", "leads"])
        only = asks.decision_card(asked((), [assumed(1)]), {})
        self.assertEqual(asks.decision_lines(only), [
            ["head", "The factory will go ahead on these unless you say otherwise"],
            ["count", "Engineering choices (1)"]])

    def test_the_fixed_words_are_in_the_voice(self):
        for kind, text in asks.decision_lines(self.card(), full=True):
            if kind in ("head", "count"):
                self.assertEqual(factory_words(text), [], text)
                self.assertTrue(core.is_plain_line(text, asks.CARD_LINE_MAX), text)

    def test_a_card_of_a_wrong_shape_raises_nothing(self):
        for value in WRONG:
            for card in (value, dict.fromkeys(self.card(), value),
                         dict(self.card(), open=[dict.fromkeys(self.card()["open"][0], value)],
                              user=[{"text": value, "detail": value}], engineering=value)):
                for full in (False, True):
                    with self.subTest(card=repr(card)[:60], full=full):
                        for pair in asks.decision_lines(card, full):
                            self.assertTrue(isinstance(pair, list) and len(pair) == 2
                                            and all(isinstance(t, str) for t in pair), pair)
        for card in (None, [], "x", 5):
            self.assertEqual(asks.decision_lines(card), [])


if __name__ == "__main__":
```

- [ ] **Step 2: Write the failing tests for which sentence is chosen, and for the status.**

`WaitsTextTest` and the new cases of `StatusTest` use the module's `Disk` base class: a backlog in a temporary folder, with `BACKLOG_FACTORY_MACHINE_DIR` and the work folder set to temporary ones. No tick and no run starts.

Edits of `tests/new_product_backlog_factory_decisions_test.py`, top to bottom. Each old text occurs once in the file.

1. (line 26) Replace

```python
import factory_decisions as decisions  # noqa: E402
```

with

```python
import factory_asks as asks  # noqa: E402
import factory_decisions as decisions  # noqa: E402
```

2. (line 1641) Replace

```python
class TickStepTest(Disk):
```

with

```python
class WaitsTextTest(Disk):
    """Which sentence says why an open decision waits, and what it is filled
    with. The rules are those of the deadline step (_default_due,
    _takes_defaults), but for the door check, which is the tick's."""
    AT = NOW + timedelta(hours=48)
    BEFORE = AT - timedelta(seconds=1)

    def said(self, decision, now=BEFORE, mode="on", stopped=False, when="", **put):
        """(key, text, clock) for the open decision `decision` on an item."""
        item = self.item(self.put([decision], **put))
        found = decisions.waits_text(item, item["factory"]["decisions"][0], config(mode), now,
                                     when, stopped)
        self.assertEqual(set(found), {"key", "text", "clock"})
        return found["key"], found["text"], found["clock"]

    def test_the_deadline_in_each_mode_before_and_at_it(self):
        label = "Option a"
        when = "2026-12-22 15:00 UTC"
        for mode, stopped, now, key in (
                ("on", False, self.BEFORE, "on"), ("on", True, self.BEFORE, "on"),
                ("on", False, self.AT, "on-passed"), ("on", True, self.AT, "on-stopped"),
                ("report", False, self.BEFORE, "report"), ("report", True, self.AT,
                                                           "report-passed"),
                ("off", False, self.BEFORE, "report"), ("off", False, self.AT, "report-passed")):
            with self.subTest(mode=mode, stopped=stopped, key=key):
                self.assertEqual(self.said(waiting_decision(1), now, mode, stopped),
                                 (key, asks.waits(key, label, when), True))

    def test_the_time_is_said_as_the_caller_shows_one(self):
        _key, text, _clock = self.said(waiting_decision(1), when="2026-12-22 10:00 EST")
        self.assertIn("by 2026-12-22 10:00 EST,", text)

    def test_what_takes_no_default_waits(self):
        cases = {
            "no deadline": (waiting_decision(1, deadline=None), {}),
            "put there by hand": (waiting_decision(1), {"screened": False}),
            "being worked on": (waiting_decision(1), {"stage": "build"})}
        for name, (decision, put) in cases.items():
            for mode in ("on", "report"):
                with self.subTest(name=name, mode=mode):
                    self.assertEqual(self.said(decision, self.AT, mode, **put),
                                     ("waits", asks.waits("waits"), False))
        # Exactly what the deadline step would settle, no more and no less.
        a = self.put([waiting_decision(1)])
        factory.set_stage(self.path, a, "decide", now=NOW + timedelta(hours=1))
        item = self.item(a)
        self.assertEqual(decisions.waits_text(item, item["factory"]["decisions"][0], config(),
                                              self.AT, "")["key"], "waits")

    def test_a_doubted_precedent(self):
        d = waiting_decision(1, suggested={"precedent": "D-001", "option": "b", "fits": False})
        self.assertEqual(self.said(d), ("doubted", asks.waits("doubted"), False))
        d["suggested"]["fits"] = True
        self.assertEqual(self.said(d)[0], "on")

    def test_a_door_says_why_when_the_row_says_why(self):
        one_way = waiting_decision(1, reversible=False)
        self.assertEqual(self.said(one_way, door=DOOR), (
            "door", 'This one waits for you, with no deadline: it was flagged as possibly hard '
            'to undo because of the word "invoice" in the name.', False))
        # Without a record, or with another flag's record, no cause is named.
        plain = ("door-plain", asks.waits("door-plain"), False)
        self.assertEqual(self.said(one_way), plain)
        self.assertEqual(self.said(one_way, door=dict(DOOR, name="schema")), plain)
        self.assertEqual(self.said(one_way, door=dict(DOOR, matched="")), plain)
        # A flag with no name is stored on the decision as UNNAMED.
        self.assertEqual(self.said(waiting_decision(1, reversible=False, door=decisions.UNNAMED),
                                   door=dict(DOOR, name=""))[0], "door")
        self.assertEqual(self.said(waiting_decision(1, reversible=False, door=decisions.STATED),
                                   door=DOOR),
                         ("door-stated", asks.waits("door-stated"), False))

    def test_a_door_comes_before_everything_else(self):
        for put in ({"stage": "build"}, {"screened": False}):
            self.assertEqual(self.said(waiting_decision(1, reversible=False), **put)[0],
                             "door-plain")

    def test_a_flag_on_the_row_promises_no_default(self):
        # The deadline step takes none here, and the next tick closes the
        # decision (_close_doors): saying "the factory goes with" is untrue.
        self.assertEqual(self.said(waiting_decision(1), door=DOOR)[0], "door")

    def test_a_damaged_row_raises_nothing(self):
        for value in (None, True, 0, "text", "\ud800", [], {}, [None], {"door": 5}):
            good = waiting_decision(1)
            for d in (value, dict.fromkeys(good, value), dict(good, options=value),
                      dict(good, reversible=True, deadline=value), dict(good, door=value,
                                                                       reversible=False)):
                for item in (value, {"factory": value},
                             {"factory": {"stage": "decide", "stageSince": SINCE,
                                          "questions": {"screenedAt": RAISED}, "triage": value}},
                             {"factory": {"stage": "decide", "questions": value}}):
                    with self.subTest(d=str(d)[:50], item=str(item)[:50]):
                        found = decisions.waits_text(item, d, config(), NOW, "")
                        self.assertIn(found["key"], asks.WAITS)


class TickStepTest(Disk):
```

3. (line 2079) Replace

```python
    def test_a_precedents_file_that_cannot_be_read_is_reported(self):
```

with

```python
    def shown(self, item_id, now=NOW) -> dict:
        """The board entry of an item."""
        board = factory.status(self.path, now)["board"]
        return next(e for entries in board.values() for e in entries if e["id"] == item_id)

    def test_a_board_entry_carries_the_card_of_its_questions(self):
        a = self.put([waiting_decision(1), waiting_decision(2, reversible=False)], door=DOOR)
        b = self.put([waiting_decision(1)], assumed=())
        c = self.put([], stage="build")
        none = self.put([], assumed=())
        card = self.shown(a)["questionsAsk"]
        self.assertEqual(card["headline"],
                         "2 questions need your answer before this can be built")
        self.assertEqual([(d["id"], d["clock"]) for d in card["open"]],
                         [("Q1", False), ("Q2", False)])
        self.assertIn('because of the word "invoice" in the name.', card["open"][1]["waits"])
        [q] = self.shown(b)["questionsAsk"]["open"]
        self.assertEqual((q["waits"], q["clock"]), (
            "This waits for your answer. The factory chooses nothing by itself in this project. "
            "Left to itself it would go with Option a at 2026-12-22 15:00 UTC.", True))
        moved = self.put([waiting_decision(1)], stage="build")
        self.assertEqual(self.shown(moved)["questionsAsk"]["headline"],
                         "One question on this item is still open")
        # Assumed and nothing asked, at any stage: the assumptions alone.
        card = self.shown(c)["questionsAsk"]
        self.assertEqual((card["headline"], card["open"], len(card["engineering"])), ("", [], 1))
        self.assertNotIn("questionsAsk", self.shown(none))

    def test_a_passed_deadline_says_what_the_factory_does_next(self):
        self.set_mode("on")
        a = self.put([waiting_decision(1)])
        late = NOW + timedelta(days=3)

        def waits():
            return self.shown(a, late)["questionsAsk"]["open"][0]["waits"]
        again = asks.waits("on-stopped", "Option a")
        self.assertEqual(waits(), again)                        # switched off, as a new config is
        cfg = store.load_config(self.path)
        store.save_config(self.path, dict(cfg, enabled=True))
        self.assertEqual(waits(), asks.waits("on-passed", "Option a"))
        store.set_stop(self.path, "tab", NOW)
        self.assertEqual(waits(), again)

    def test_a_card_that_cannot_be_made_is_left_out(self):
        a = self.put([waiting_decision(1)])
        with mock.patch.object(asks, "decision_card", side_effect=TypeError("x")):
            self.assertNotIn("questionsAsk", self.shown(a))

    def test_a_precedents_file_that_cannot_be_read_is_reported(self):
```

- [ ] **Step 3: Run them and see them fail.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_asks_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_decisions_test.py"
```

Expected: errors only from the new classes and the three new cases of `StatusTest`: `module 'factory_asks' has no attribute 'WAITS'` (and `'waits'`, `'decision_card'`, `'decision_lines'`), `module 'factory_decisions' has no attribute 'waits_text'`, `KeyError: 'questionsAsk'`.

- [ ] **Step 4: Write the sentences, the card and its lines.**

Edits of `skills/new-product-backlog/scripts/factory_asks.py`, top to bottom. Each old text occurs once in the file.

1. (line 14) Replace

```python
file name only where the reader must open that file.

```

with

```python
file name only where the reader must open that file.

`waits`, `decision_card` and `decision_lines` do the same for what an item
is asked before it is built: the open questions, and what is assumed.

```

2. (line 456) Replace

```python
instruction files (build.docNotes)."""

```

with

```python
instruction files (build.docNotes)."""

WAITS_MAX = 300                 # a sentence of WAITS, filled
CARD_LINE_MAX = 300             # a sentence of code's own on a card
WHEN_MAX = 40                   # a time as a surface shows it
WAITS = {
    "on": "If you do not answer by {when}, the factory goes with {label}.",
    "on-passed": ("The time to answer has passed. The factory goes with {label} the next time it "
                  "runs."),
    "on-stopped": ("The time to answer has passed. The factory goes with {label} once it is "
                   "running again."),
    "report": ("This waits for your answer. The factory chooses nothing by itself in this "
               "project. Left to itself it would go with {label} at {when}."),
    "report-passed": ("This waits for your answer. The factory chooses nothing by itself in this "
                      "project. Left to itself it would have gone with {label} by now."),
    "waits": "This waits for your answer. Nothing is chosen for you.",
    "doubted": ("An earlier answer of yours may fit here, but the factory is not sure it does. "
                "This waits for your answer."),
    "door": ("This one waits for you, with no deadline: it was flagged as possibly hard to undo "
             "because of {cause}."),
    "door-stated": ("This one waits for you, with no deadline: the factory judged that it may be "
                    "hard to undo."),
    "door-plain": ("This one waits for you, with no deadline: it was flagged as possibly hard to "
                   "undo."),
}
"""Why an open question waits, one sentence for each way it can. Which one
is true is factory_decisions.waits_text's to say: it reads the record as the
step does that settles a question at its deadline. None says that something
cannot be undone: code knows only that a flag matched."""

GOES = "The factory will go ahead on these unless you say otherwise"

```

3. (line 950) Replace

```python
    return out
```

with

```python
    return out


# ------------------------------------------------ the questions of an item ----

def waits(key, label="", when="", door=None) -> str:
    """The sentence of WAITS that `key` names, filled, of at most WAITS_MAX
    characters. `label` is the option the factory would go with, `when` the
    deadline as the caller shows a time, `door` the row's record of the flag
    ({"name", "matched"}) or None. The key `door` without a cause on record
    is said as `door-plain`: no cause is made up. An unknown key, or a
    sentence whose option or time is missing, is said as `waits`. Never
    raises."""
    label = store.one_line(label, core.LABEL_MAX)
    when = store.one_line(when, WHEN_MAX)
    cause = store.one_line(_rec({"door": door}, "door").get("matched"), core.REVIEWED_REASON_MAX)
    if key == "door" and not cause:
        key = "door-plain"
    template = WAITS.get(key) if isinstance(key, str) else None
    if template is None or ("{label}" in template and not label) \
            or ("{when}" in template and not when):
        template = WAITS["waits"]
    return _fill(template, WAITS_MAX, "cause", lambda room: _cause(cause, room),
                 label=label, when=when)


def _open(decision, said) -> dict:
    """An open question as the card shows it. `said` is what
    factory_decisions.waits_text gave for it."""
    options = [{"key": store.one_line(option.get("key"), 1),
                "label": store.one_line(option.get("label"), core.LABEL_MAX),
                "leadsTo": store.one_line(option.get("leadsTo"), core.LEADS_TO_MAX),
                "recommended": option.get("key") == decision.get("recommended")}
               for option in _dicts(decision.get("options"))
               if _text(option.get("key")) and _text(option.get("label"))]
    return {"id": _text(decision.get("id")),
            "context": store.one_line(decision.get("context"), core.CONTEXT_MAX),
            "question": store.one_line(decision.get("question"), core.QUESTION_MAX),
            "options": options, "waits": store.one_line(said.get("text"), WAITS_MAX),
            "clock": said.get("clock") is True,
            "detail": store.one_line(decision.get("detail"), core.DETAIL_MAX)}


def _assumption(place, record) -> dict:
    """An assumption as the card shows it. `index` and `question` are as
    stored: a dispute sends both, and is refused when they no longer fit."""
    question = record["question"]
    answer = store.one_line(record["answer"], core.ENTRY_ANSWER_MAX)
    says = store.one_line(record.get("says"), core.SAYS_MAX)
    return {"index": place,
            "text": says or joined(store.one_line(question, core.QUESTION_MAX), answer),
            "question": question, "answer": answer,
            "detail": store.one_line(record.get("detail"), core.DETAIL_MAX)}


def _open_headline(count, stage) -> str:
    """How many questions of an item are open; "" with none. Only an item at
    `decide` waits there for its answers. One moved on by hand can be built
    with a question open, so at any other stage, or with none that can be
    read, the line says only that they are open."""
    if not count:
        return ""
    if stage == "decide":
        return ("One question needs" if count == 1 else f"{_number(count)} questions need") \
            + " your answer before this can be built"
    return ("One question on this item is" if count == 1
            else f"{_number(count)} questions on this item are") + " still open"


def decision_card(item, waits) -> dict:
    """What the operator is asked and told before an item is built, or None
    for a row with no open question and no assumption:

      headline     how many questions are open, and that the build waits for
                   them where it does (_open_headline); "" with none
      open         [{id, context, question, options, waits, clock, detail}],
                   each option {key, label, leadsTo, recommended}
      goes         the line above the assumptions; "" with none
      user         the assumptions a user would notice, [{index, text,
                   question, answer, detail}]
      engineering  every other one, in the same form

    `waits` is {decision id: factory_decisions.waits_text's answer}: which
    sentence is true needs the config and the clock, and this module has
    neither. An assumption counts as one a user would notice only when the
    run said so (`notice`) and said what (`says`); any other is counted with
    the engineering choices, so none is hidden. A record that holds no
    question is left out. Never raises."""
    obj = _obj(item)
    waits = waits if isinstance(waits, dict) else {}
    shown = [_open(d, _rec(waits, _text(d.get("id")))) for d in _dicts(obj.get("decisions"))
             if "answer" not in d and store.one_line(d.get("question"))]
    user, engineering = [], []
    held = obj.get("assumptions")
    for place, record in enumerate(held if isinstance(held, list) else []):
        if not (isinstance(record, dict) and store.one_line(record.get("question"))
                and store.one_line(record.get("answer"))):
            continue
        noticed = record.get("notice") == "user" and store.one_line(record.get("says"))
        (user if noticed else engineering).append(_assumption(place, record))
    if not (shown or user or engineering):
        return None
    return {"headline": _open_headline(len(shown), obj.get("stage")), "open": shown,
            "goes": GOES if user or engineering else "",
            "user": user, "engineering": engineering}


def decision_lines(card, full=False) -> list:
    """The card of decision_card as [kind, text] pairs in the order they are
    shown, for the command line and the tab: `head`, then per open question
    `context`, `question`, `option` and `leads` for each option, `waits`;
    then `head` (what the factory goes ahead on), and per list `count` and
    `says`. The engineering choices are the `count` alone. With `full`, they
    are listed too, and a `detail` follows whatever has one. A part with
    nothing in it has no line. Never raises: what has a wrong shape is left
    out."""
    if not isinstance(card, dict):
        return []
    out = []

    def add(kind, text, before="", after=""):
        if _text(text):
            out.append([kind, before + text + after])

    add("head", card.get("headline"))
    for asked in _dicts(card.get("open")):
        add("context", asked.get("context"))
        add("question", asked.get("question"))
        for option in _dicts(asked.get("options")):
            if _text(option.get("key")):
                add("option", option.get("label"), option["key"] + ") ",
                    "  (recommended)" if option.get("recommended") is True else "")
                add("leads", option.get("leadsTo"))
        add("waits", asked.get("waits"))
        if full:
            add("detail", asked.get("detail"))
    add("head", card.get("goes"))
    for name, heading in (("user", "What users will notice"),
                          ("engineering", "Engineering choices")):
        held = [record for record in _dicts(card.get(name)) if _text(record.get("text"))]
        if held:
            out.append(["count", f"{heading} ({_number(len(held))})"])
        for record in held if full or name == "user" else []:
            add("says", record["text"], "- ")
            if full:
                add("detail", record.get("detail"))
    return out
```

- [ ] **Step 5: Choose the sentence.**

Edits of `skills/new-product-backlog/scripts/factory_decisions.py`, top to bottom. Each old text occurs once in the file.

1. (line 53) Replace

```python
import factory_doors as doors
```

with

```python
import factory_asks as asks
import factory_doors as doors
```

2. (line 950) Replace

```python
def _due(data: dict, now, cfg) -> list:
```

with

```python
def waits_text(item: dict, decision: dict, cfg: dict, now, when, stopped=False) -> dict:
    """Why the open `decision` of `item` waits, in the words of asks.WAITS:
    {"key", "text", "clock"}. `when` is its deadline as the caller shows a
    time ("" for UTC, as the tab shows one); `stopped` says the factory is
    switched off or stopped. `clock` is true for a sentence the clock alone
    can make untrue, so that a page may say it again by its own.

    The key follows the step that settles a decision at its deadline
    (_default_due, _takes_defaults), so nothing is promised that the step
    would not do. One thing it does not repeat is the door check of the
    item's text: the status asks this for every open decision on each
    refresh, and an item that gained a door is closed by the next tick
    (_close_doors). The flag's cause is the row's own record, and only when
    that is the flag the decision names. Never raises."""
    obj = item.get("factory") if isinstance(item, dict) else None
    obj = obj if isinstance(obj, dict) else {}
    decision = decision if isinstance(decision, dict) else {}
    recorded = triage._recorded_door(obj)
    here = obj.get("stage") == "decide" and _screened_here(obj)

    def said(key, label="", at="", door=None, clock=False):
        return {"key": key, "text": asks.waits(key, label, at, door), "clock": clock}

    if decision.get("reversible") is not True or (here and recorded):
        if decision.get("reversible") is not True:
            if decision.get("door") == STATED:
                return said("door-stated")
            if recorded and decision.get("door") != (recorded["name"] or UNNAMED):
                recorded = None
        if recorded and store.one_line(recorded["matched"]):
            return said("door", door=recorded)
        return said("door-plain")
    if not here:
        return said("waits")
    if doubted(decision):
        return said("doubted")
    options = decision.get("options")
    label = next((o.get("label") for o in options if isinstance(o, dict)
                  and o.get("key") == decision.get("recommended")), None) \
        if isinstance(options, list) else None
    try:
        at = store.parse_iso(decision.get("deadline"))
    except (TypeError, ValueError):
        at = None
    if at is None or not store.one_line(label):
        return said("waits")
    key = "on" if store.stage_mode(cfg, "questions") == "on" else "report"
    if now >= at:
        key += "-stopped" if stopped and key == "on" else "-passed"
    return said(key, label, when or at.strftime("%Y-%m-%d %H:%M UTC"), clock=True)


def _due(data: dict, now, cfg) -> list:
```

- [ ] **Step 6: Send the card with the board entry.**

Edits of `skills/new-product-backlog/scripts/factory.py`, top to bottom. Each old text occurs once in the file.

1. (line 76) Replace

```python
import factory_decisions as decisions
```

with

```python
import factory_asks as asks
import factory_decisions as decisions
```

2. (line 2917) Replace

```python
    `review` is the two shares of settled reviews (intake.shares).
```

with

```python
    An entry with an open decision or an assumption carries `questionsAsk`:
    what the operator is asked and told, in words (asks.decision_card).
    `review` is the two shares of settled reviews (intake.shares).
```

3. (line 2969) Replace

```python
    for item in data["items"]:
```

with

```python
    halted = not cfg["enabled"] or store.stopped(path) is not None
    for item in data["items"]:
```

4. (line 2988) Replace

```python
        board.setdefault(state["stage"], []).append(entry)
```

with

```python
        card = _questions_ask(item, cfg, now, halted)
        if card:
            entry["questionsAsk"] = card
        board.setdefault(state["stage"], []).append(entry)
```

5. (line 3069) Replace

```python
def _shown_entry(entry: dict) -> dict:
```

with

```python
def _questions_ask(item: dict, cfg: dict, now, halted: bool):
    """The card of an item's open decisions and assumptions
    (asks.decision_card), or None. Neither function raises on a row of any
    shape; should one, the status is for looking and goes on without it."""
    try:
        said = {d["id"]: decisions.waits_text(item, d, cfg, now, "", halted)
                for d in decisions.open_ones(item["factory"]) if isinstance(d.get("id"), str)}
        return asks.decision_card(item, said)
    except (TypeError, ValueError, AttributeError, KeyError):
        return None


def _shown_entry(entry: dict) -> dict:
```

- [ ] **Step 7: Run the tests and see them pass.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_asks_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_decisions_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_notify_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_modules_test.py"
```

Expected: `OK` four times (104 tests in asks, 153 in decisions, 181 in notify, 2 in modules). The notify module holds `DeadlineWordingTest`: it passes because this task left both sides alone.

- [ ] **Step 8: Run the isolation test.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_isolation_test.py"
```

Expected: `OK`. It walks an item through build, verify, review and merge with a status in between.

- [ ] **Step 9: Commit.**

```bash
git add -- skills/new-product-backlog/scripts/factory_asks.py skills/new-product-backlog/scripts/factory_decisions.py skills/new-product-backlog/scripts/factory.py tests/new_product_backlog_factory_asks_test.py tests/new_product_backlog_factory_decisions_test.py
git commit -F - -- skills/new-product-backlog/scripts/factory_asks.py skills/new-product-backlog/scripts/factory_decisions.py skills/new-product-backlog/scripts/factory.py tests/new_product_backlog_factory_asks_test.py tests/new_product_backlog_factory_decisions_test.py <<'MSG'
feat(factory): one card says what is asked before a build and why it waits

- why an open question waits is one of ten plain sentences, chosen by the
  rules that settle a question at its deadline
- assumptions a user would notice stand apart from the engineering choices
- the status sends the card with the item; a damaged row costs the card only

Co-Authored-By: <your model> <noreply@anthropic.com>
MSG
```

### Task 6: The groom writes `ask`

**Files:**

- Modify: `S/factory_stages.py` (the imports; `GROOM_SCHEMA` and its docstring; `groom_validate`'s docstring; a new constant `ASK_ROOM` and a new function `_kept_ask` before `groom_next`; `groom_next`; `_groom_spec`)
- Modify: `S/factory_prompts/groom.md` (the end of the file)
- Test: `T/new_product_backlog_factory_stages_test.py` (`GroomSchemaTest`, `GroomValidateTest`, `GroomNextTest`, `VoiceTest`)

**Interfaces:**

- Consumes, from Task 1: `core.GROOM_PROPOSES_MAX = 160`, `core.GROOM_WHY_MAX = 300`, `core.PLAIN_SCHEMA_VERSION = 10`; a row whose `groom.ask` holds at least one of `proposes` and `why` validates, and `core.set_factory` moves its file to version 10.
- Consumes, from Task 2: `asks.kept_groom(ask) -> tuple`: `(kept_ask_or_None, dropped)`. An `ask` that is not an object counts 1, each part or unknown key left out counts 1.
- Consumes, from Task 3: `stages.voiced(name: str) -> str`, the prompt with its `{voice}` line replaced by `voice.md`.
- Produces: `GROOM_SCHEMA["properties"]["ask"]`; `groom.ask` on the row, `{"proposes": str, "why": str}` with one or both keys; the `groomed` event's `dropped` when it is above 0; `stages.ASK_ROOM = 4096`.

**What this does and why.** The spec's "The review card" (Part 2): the groom also writes, for the operator, one sentence that says what it suggests and why, in the voice. Nothing in it can fail a run: the schema gives the CLI a bare shape (the CLI refuses a structured result that breaks a limit of its schema, and the run can then end with no result), `groom_validate` reports nothing about it, and `groom_next` keeps what is well-formed and counts the rest. `_kept_ask` guards one more case: a groom that fits its row without the ask must not be refused at the row's 64 KiB bound because of it. The review's ask has the same guard (`factory_review._ask_fits`).

**What must not change.** `ask` moves no hash: `basis.item` and `input_hash` read the item's text, not the groom record. It changes no verdict, no route, no placement and no edit. A groom without `ask` writes the row and the event it writes today, at the schema version it has today. The front half's runs stay read-only (`stage_spec`). `summary` keeps its meaning.

- [ ] **Step 1: Write the failing tests.**

In `T/new_product_backlog_factory_stages_test.py`:

In `GroomSchemaTest.walk`, replace

```python
            "addDependencies", "removeDependencies", "commit", "duplicateOf", "parts"})
```

with

```python
            "addDependencies", "removeDependencies", "commit", "duplicateOf", "parts",
            "ask", "proposes", "why"})
```

In `GroomSchemaTest.walk`, replace

```python
        self.assertNotIn("—", text)                # no em dash
```

with

```python
        self.assertNotIn("—", text)                # no em dash

    def test_ask_is_a_bare_shape_the_cli_can_refuse_nothing_in(self):
        self.assertEqual(stages.GROOM_SCHEMA["properties"]["ask"],
                         {"type": "object", "properties": {"proposes": {"type": "string"},
                                                           "why": {"type": "string"}}})
        self.assertNotIn("ask", stages.GROOM_SCHEMA["required"])

    def test_the_prompt_says_how_to_write_the_ask(self):
        text = " ".join(stages.prompt("groom").split())
        for words in (f"`proposes`: one sentence, {core.GROOM_PROPOSES_MAX} characters at most",
                      f"`why`: the reason in everyday words, {core.GROOM_WHY_MAX} characters at "
                      "most",
                      "Write them last, for every verdict",
                      "Only `ask` is different: a text in it that breaks a rule is left out, and "
                      "the rest of your answer stands.",
                      "Do not say what happens when the operator accepts"):
            self.assertIn(words, text)

    def test_the_run_gets_the_voice_and_no_mark(self):
        spec = stages.STAGES["groom"]["spec"]({"id": "BL-001"}, config(groom="on"),
                                              Path("/x/runs/r-1/result.json"), {})
        self.assertIn("\n" + stages.prompt("voice").rstrip("\n") + "\n", spec["prompt"])
        self.assertIn("/x/runs/r-1/input.json", spec["prompt"])
        for mark in (VOICE, "{input}"):
            self.assertNotIn(mark, spec["prompt"])
        self.assertIs(spec["jsonSchema"], stages.GROOM_SCHEMA)
```

In `GroomValidateTest.test_a_good_result_has_no_problems`, replace

```python
        self.assertEqual(self.validate(stands(evidence=[])), [])
```

with

```python
        self.assertEqual(self.validate(stands(evidence=[])), [])

    def test_no_ask_can_fail_a_groom(self):
        for ask in (None, True, 7, "text", [], {}, {"proposes": 5}, {"proposes": "x" * 5000},
                    {"why": "two\nlines"}, {"other": 1}, {"proposes": "\ud800"}):
            with self.subTest(ask=repr(ask)[:40]):
                self.assertEqual(self.validate(stands(ask=ask)), [])
```

In `GroomNextTest.test_the_stored_paths_are_the_clean_ones`, replace

```python
                                     ["src/app.py", "src/report.py"])
```

with

```python
                                     ["src/app.py", "src/report.py"])

    ASK = {"proposes": "Build it as it is written, with a check that the file opens.",
           "why": "People still copy the numbers out by hand every week."}

    def test_the_ask_is_stored_whole_in_both_modes_and_for_every_verdict(self):
        self.at_groom()
        results = [stands(), stands(verdict="revise", changes={"name": "Export it as CSV"}),
                   stands(verdict="retire", brief=None),
                   stands(verdict="merge", brief=None, duplicateOf=self.c),
                   stands(verdict="split", brief=None,
                          parts=[{"name": "A", "description": "a"},
                                 {"name": "B", "description": "b"}])]
        for result in results:
            for mode in ("on", "report"):
                with self.subTest(verdict=result["verdict"], mode=mode):
                    answer = self.next(dict(result, ask=copy.deepcopy(self.ASK)), mode=mode)
                    self.assertEqual(answer["factory"]["groom"]["ask"], self.ASK)
                    self.assertNotIn("dropped", answer["event"][1])

    def test_a_row_with_an_ask_is_saved_at_the_version_that_holds_it(self):
        self.at_groom()
        item = self.apply(self.next(stands(ask=self.ASK)))
        self.assertEqual(item["factory"]["groom"]["ask"], self.ASK)
        self.assertEqual(self.data()["schemaVersion"], core.PLAIN_SCHEMA_VERSION)

    def test_a_groom_without_an_ask_writes_what_it_wrote_before(self):
        self.at_groom()
        answer = self.next(stands())
        self.assertNotIn("ask", answer["factory"]["groom"])
        self.assertEqual(answer["event"], ["groomed", {"verdict": "stands", "applied": True,
                                                       "run": self.RUN}])
        self.apply(answer)
        self.assertLess(self.data()["schemaVersion"], core.PLAIN_SCHEMA_VERSION)

    def test_each_text_at_its_limit_is_kept_and_one_past_is_left_out_and_counted(self):
        self.at_groom()
        most = {"proposes": "p" * core.GROOM_PROPOSES_MAX, "why": "w" * core.GROOM_WHY_MAX}
        answer = self.next(stands(ask=most))
        self.assertEqual(answer["factory"]["groom"]["ask"], most)
        self.apply(answer)
        for key in most:
            with self.subTest(past=key):
                answer = self.next(stands(ask=dict(most, **{key: most[key] + "x"})))
                kept = {k: v for k, v in most.items() if k != key}
                self.assertEqual(answer["factory"]["groom"]["ask"], kept)
                self.assertEqual(answer["event"][1]["dropped"], 1)

    def test_an_ask_with_nothing_to_keep_stores_none_and_is_counted(self):
        self.at_groom()
        for ask, dropped in ((None, 1), ("text", 1), ([], 1),
                             ({"proposes": 5, "why": "a\nb"}, 2), ({"other": "x"}, 1)):
            with self.subTest(ask=ask):
                answer = self.next(stands(ask=ask))
                self.assertNotIn("ask", answer["factory"]["groom"])
                self.assertEqual(answer["event"][1]["dropped"], dropped)
        answer = self.next(stands(ask={}))              # nothing in it: nothing left out
        self.assertNotIn("ask", answer["factory"]["groom"])
        self.assertNotIn("dropped", answer["event"][1])

    def test_a_groom_that_fits_its_row_never_fails_for_its_ask(self):
        self.at_groom()
        placed = self.next(stands(ask=self.ASK))["factory"]
        obj = dict(self.item()["factory"], **{k: v for k, v in placed.items() if v is not None})
        size = len(json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
        with mock.patch.object(core, "FACTORY_MAX_BYTES", size + stages.ASK_ROOM):
            self.assertEqual(self.next(stands(ask=self.ASK))["factory"]["groom"]["ask"],
                             self.ASK)
        with mock.patch.object(core, "FACTORY_MAX_BYTES", size + stages.ASK_ROOM - 1):
            answer = self.next(stands(ask=self.ASK))
        self.assertNotIn("ask", answer["factory"]["groom"])
        self.assertEqual(answer["event"][1]["dropped"], 2)

    def test_the_ask_moves_nothing_that_decides_when_to_groom_again(self):
        self.at_groom()
        plain, asked = self.next(stands()), self.next(stands(ask=self.ASK))
        self.assertEqual(asked["stage"], plain["stage"])
        self.assertEqual(asked["edits"], plain["edits"])
        self.assertEqual(dict(asked["factory"]["groom"], ask=None),
                         dict(plain["factory"]["groom"], ask=None))
```

In `VoiceTest.test_the_prompts_that_carry_it_carry_it_whole_and_once`, replace

```python
        self.assertEqual(carriers, ["questions", "review"])
```

with

```python
        self.assertEqual(carriers, ["groom", "questions", "review"])
```

One test needs no edit: Task 3 made `test_every_other_prompt_holds_no_mark_and_is_left_as_it_is` compare with `stages.voiced(name)`, which is right for `groom` too.

- [ ] **Step 2: Run them and see them fail.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_stages_test.py"
```

Expected: `FAILED`. The writer saw 15 failures and 19 errors, among them `unknown field(s): ask`, `KeyError: 'ask'`, `KeyError: 'dropped'` and `module 'factory_stages' has no attribute 'ASK_ROOM'`.

- [ ] **Step 3: Write the code.**

In `S/factory_stages.py`:

Replace

```python
import core
```

with

```python
import core
import factory_asks as asks
```

Replace

```python
    },
}
"""The groom result table of the spec, as the run's --json-schema. The
```

with

```python
        "ask": {"type": "object", "properties": {"proposes": {"type": "string"},
                                                 "why": {"type": "string"}}},
    },
}
"""The groom result table of the spec, as the run's --json-schema. `ask` is a
bare shape with no limit: the CLI refuses a result that breaks a limit of its
schema, and a groom must not be lost over a sentence for the operator. The
```

In `groom_validate`, replace

```python
    backlog's folder. Git is run with an argument list and a time limit; a
    git that fails makes a problem, never a raise."""
```

with

```python
    backlog's folder. `ask` is never a problem, whatever it holds: groom_next
    leaves out what is not well-formed. Git is run with an argument list and a
    time limit; a git that fails makes a problem, never a raise."""
```

In `_seen_basis`, replace

```python
    return _item_hash(seen["item"], own), _near_hash(near)


def groom_next(item, result, ctx) -> dict:
```

with

```python
    return _item_hash(seen["item"], own), _near_hash(near)


ASK_ROOM = 4096
"""Bytes of the row's bound (core.FACTORY_MAX_BYTES) a groom's ask must leave
free, or it is not stored: the next stages write to the same row, and a groom
that fits without the ask must not fail because of it."""


def _kept_ask(item, record, factory, ask) -> tuple:
    """(the ask to store or None, how many parts were left out) of what a
    groom wrote for the operator. `factory` is what the groom writes to the
    row, `record` in it."""
    kept, dropped = asks.kept_groom(ask)
    if kept is None:
        return None, dropped
    obj = dict(item.get("factory") or {}, **factory)
    obj = {k: v for k, v in dict(obj, groom=dict(record, ask=kept)).items() if v is not None}
    size = len(store.plain_text(json.dumps(obj, separators=(",", ":"), ensure_ascii=False))
               .encode("utf-8"))
    if size > core.FACTORY_MAX_BYTES - ASK_ROOM:
        return None, dropped + len(kept)
    return kept, dropped


def groom_next(item, result, ctx) -> dict:
```

In `groom_next`, replace

```python
    work.
```

with

```python
    work. What the groom wrote for the operator (`ask`) is kept part by part
    on the record, and the event says how many parts were left out.
```

In `groom_next`, replace

```python
    placed["factory"].update(build=None, verify=None, reviewed=None, rework=None)
```

with

```python
    placed["factory"].update(build=None, verify=None, reviewed=None, rework=None)
    dropped = 0
    if "ask" in result:
        kept, dropped = _kept_ask(item, record, placed["factory"], result["ask"])
        if kept is not None:
            record["ask"] = kept    # the record is the one placed["factory"] holds
```

In `groom_next`, replace

```python
        fields["commit"] = result["commit"]
```

with

```python
        fields["commit"] = result["commit"]
    if dropped:
        fields["dropped"] = dropped
```

In `_groom_spec`, replace

```python
    text = prompt("groom").replace("{input}", str(Path(result_path).parent / "input.json"))
```

with

```python
    text = voiced("groom").replace("{input}", str(Path(result_path).parent / "input.json"))
```

- [ ] **Step 4: Write the prompt.** The `{voice}` line stands alone on its line.

In `S/factory_prompts/groom.md`:

Replace

```text
  characters at most) and a `description` (2000 characters at most).

No other field is allowed. Code checks that every commit, file and item id exists, that
paths stay inside the repository, and that each text is within its limit. A result that
fails a check is thrown away.
```

with

```text
  characters at most) and a `description` (2000 characters at most).
- `ask`: for every verdict, what the operator reads when the item waits for them. "What the
  operator reads" below says how to write it.

No other field is allowed. Code checks that every commit, file and item id exists, that
paths stay inside the repository, and that each text is within its limit. A result that
fails a check is thrown away. Only `ask` is different: a text in it that breaks a rule is
left out, and the rest of your answer stands.

## What the operator reads

When the item waits for the operator, they see a card. Its headline is written by code from
your verdict. Under it stand the two texts of `ask`. Write them last, for every verdict: you
cannot know whether the item will wait. They change nothing about your verdict.

This is how to write them:

{voice}

The example above is about a finished change. You write about an item nobody has built from
your answer yet:

- `proposes`: one sentence, 160 characters at most, that says what you suggest. For `stands`,
  that the item is right as it is and what your brief adds. For `revise`, what would be
  different about it. For `done`, what already does this. For `retire`, that it be dropped.
  For `split`, what the pieces are. For `merge`, which other work it repeats, in words and
  not by its id.
- `why`: the reason in everyday words, 300 characters at most. Say what somebody who uses the
  product gains or loses, not what you read.

Each is one line of plain text with no line break. A text over its limit is left out, not
shortened, so stay well under it. Do not say what happens when the operator accepts: code
says that. `summary` stays as it is, with the verdict's reason and the evidence: do not copy
it here.
```

- [ ] **Step 5: Run the tests.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_stages_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_modules_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_intake_test.py"
```

Expected: `OK` for each (222 tests in the first, 2 in the second).

- [ ] **Step 6: Commit.**

```bash
git add -- skills/new-product-backlog/scripts/factory_stages.py skills/new-product-backlog/scripts/factory_prompts/groom.md tests/new_product_backlog_factory_stages_test.py
git commit -m "feat(factory): the groom says in everyday words what it suggests and why

- the result gains the optional field ask, with proposes and why
- a text that breaks a rule is left out and counted, and never fails the groom
- a groom that fits its row without the ask is stored without it when the ask would not fit

Co-Authored-By: <your own model> <noreply@anthropic.com>" -- skills/new-product-backlog/scripts/factory_stages.py skills/new-product-backlog/scripts/factory_prompts/groom.md tests/new_product_backlog_factory_stages_test.py
```

### Task 7: The review card

**Files:**

- Modify: `S/factory_asks.py` (a new section at the end of the file)
- Modify: `S/factory.py` (`status`: its docstring and the block that builds the entries at `decide`)
- Test: `T/new_product_backlog_factory_asks_test.py` (a new section with `CardTest`), `T/new_product_backlog_factory_intake_test.py` (a new class `CardWordsTest`), `T/new_product_backlog_factory_ops_test.py` (`StatusTest.test_the_board_shows_the_record_keys_when_present`)

**Interfaces:**

- Consumes, from Task 1: the limits `core.GROOM_PROPOSES_MAX`, `core.GROOM_WHY_MAX`. From Task 2: `asks.kept_groom(ask) -> (kept or None, dropped)`. From Task 6: `groom.ask` on the row.
- Consumes, in `factory_asks.py` as it is: `_obj`, `_rec`, `_start`, `_fill`, `_cause`, `CUT`, `FACTORY_WORDS`.
- Consumes, from Task 5: `asks.CARD_LINE_MAX = 300` in `factory_asks.py`, and the import `import factory_asks as asks` in `factory.py`.
- Consumes, unchanged: `intake.one_click_plan(item, cfg)`, which gives `None` or `{"door": {"name", "matched"} or None, "sentences": [...], "refusal": str or None, ...}`, and `intake.stale(...)`, whose answer `status` already sends as `entry["stale"]`.
- Produces: `asks.CARDS`, `asks.CARD_ORDER`, `asks.CARD_NOTES`, `asks.CARD_UNKNOWN`, `asks.ID_SHOWN = 20`; `asks.card(item, plan=None, stale=None) -> dict | None`: `{"headline": str, "proposes": str | None, "why": str | None, "accept": str | None, "notes": [str]}`; the board entry's `ask`.

**What this does and why.** The spec's "The review card": a waiting card gets a headline and an "If you accept" sentence written by code, with the groom's own words under them. Accept acts on the verdict, not on a model's sentence, so the headline is never the model's ("Settled while planning" item 10). Each sentence is true of one branch of `factory_intake._accept`, and `CardWordsTest` accepts a real card of each kind and looks at what was done:

| Card | What makes its "If you accept" true |
|---|---|
| `groom-report`, `groom-pending` | `_accept` applies `groom.pending` and places the item by the route the operator chose |
| `groom-done`, `groom-retire` | `_accept` closes the item and takes it out of the factory |
| `groom-split` | `_split` adds the parts with the item's priority and dependencies, in one save |
| `groom-merge` | `_merge` writes a notes line on the target and re-points the dependents |
| the four `triage-` reasons | `_accept` places the item by the route the operator chose |
| `too-many-questions`, `build-blocked` | `_accept` refuses them: no sentence |

Where the card can see that Accept would be refused, `accept` is `None` and the last note says why. It gets `stale` for that: Accept refuses a split, and a new name or description, when the item changed since the groom read it.

**What must not change.** `factory_intake._accept`, `_split`, `_merge`, `one_click_plan`, `door_sentence` and every refusal they raise. `oneClickDoor`, `oneClickDoorCarried` and `oneClickDoorNote` are sent as today. No route, no stage and no event changes. `factory_asks` still imports only `core`, `factory_store` and `re`, runs no git, and raises on no row.

- [ ] **Step 1: Write the failing tests of the words.** In `T/new_product_backlog_factory_asks_test.py`, put this before the last two lines (`if __name__ == "__main__":` and `unittest.main()`), with two empty lines on each side:

```python
# ------------------------------------------------------------ the review card ----

PARTS = [{"name": "Export as CSV", "description": "One button."},
         {"name": "Export as PDF", "description": "Another button."}]
PASSED_ON = {"door": {"name": "deploy", "matched": WHY}, "sentences": ["s"], "refusal": None}
REFUSED = {"door": {"name": "deploy", "matched": WHY}, "sentences": [], "refusal": "no"}
VERDICTS = {"groom-report": "stands", "groom-pending": "revise", "groom-done": "done",
            "groom-retire": "retire", "groom-split": "split", "groom-merge": "merge"}


def waiting(*reasons, verdict=None, pending=None, triage=True, ask=None, **more) -> dict:
    """A row whose review card waits for `reasons`, whole enough to be accepted."""
    verdict = verdict or VERDICTS.get(reasons[0] if reasons else None, "stands")
    if pending is None:
        pending = {"split": {"parts": copy.deepcopy(PARTS)},
                   "merge": {"duplicateOf": "BL-004"}}.get(verdict, {})
    groom = {"verdict": verdict, "summary": "A reason.", "pending": pending,
             "basis": {"item": "x"}}
    if ask is not None:
        groom["ask"] = ask
    obj = {"stage": "decide", "review": {"since": "2026-12-20T10:00:00Z",
                                         "reasons": list(reasons)}, "groom": groom}
    if triage:
        obj["triage"] = {"route": "operator-merges"}
    return {"id": "BL-012", "name": "Export", "description": "Export it.",
            "factory": {**obj, **more}}


CARD_SAID = {
    "groom-report": ("The factory suggests changes to this item and has not made them",
                     "The changes below are made to BL-012, and it goes on to be built the way "
                     "you choose."),
    "groom-pending": ("The factory suggests changes to this item that need your go-ahead",
                      "The changes below are made to BL-012, and it goes on to be built the way "
                      "you choose."),
    "groom-done": ("The factory thinks this is already built",
                   "BL-012 is closed as already done. Nothing is built."),
    "groom-retire": ("The factory suggests dropping this item",
                     "BL-012 is closed. Nothing is built."),
    "groom-split": ("The factory suggests splitting this into 2 items",
                    "BL-012 is closed and 2 new items take its place, with its priority and what "
                    "it depends on."),
    "groom-merge": ("The factory thinks this repeats BL-004",
                    "BL-012 is closed and noted on BL-004. Items that depend on BL-012 will "
                    "depend on BL-004."),
    "triage-report": ("The factory has looked at this item and waits for your go-ahead",
                      "BL-012 goes on to be built the way you choose below."),
    "triage-not-evaluated": ("The factory could not work out how to handle this item",
                             "BL-012 goes on to be built the way you choose below."),
    "triage-send-back": ("The factory thinks this item is not ready to be built yet",
                         "BL-012 goes on to be built anyway, the way you choose below."),
    "triage-sent-back-again": ("The factory still thinks this item is not ready to be built",
                               "BL-012 goes on to be built anyway, the way you choose below."),
    "too-many-questions": ("This item is too open to build: it would need more than five answers "
                           "from you", None),
    "build-blocked": ("Building this stopped on a question the factory could not settle", None),
}


class CardTest(unittest.TestCase):
    KEYS = {"headline", "proposes", "why", "accept", "notes"}

    def sound(self, text):
        self.assertTrue(core.is_plain_line(text, asks.CARD_LINE_MAX), (len(text), text))
        self.assertEqual(factory_words(text), [], text)
        self.assertNotRegex(text, r"[{}]|\s\s|\.\.\.\.|None|^[a-z]")

    def test_every_card_word_for_word(self):
        self.assertEqual(set(CARD_SAID), set(asks.CARDS))
        for reason, (headline, accept) in CARD_SAID.items():
            with self.subTest(reason=reason):
                found = asks.card(waiting(reason))
                self.assertEqual(set(found), self.KEYS)
                self.assertEqual((found["headline"], found["accept"]), (headline, accept))
                self.assertEqual((found["proposes"], found["why"]), (None, None))

    def test_the_words_hold_the_numbers_the_code_holds(self):
        self.assertEqual(core.ASK_MAX, 5)           # "more than five answers"
        self.assertEqual(set(asks.CARD_ORDER), set(asks.CARDS))
        self.assertEqual(len(asks.CARD_ORDER), len(asks.CARDS))

    def test_only_the_two_that_accept_always_refuses_have_no_sentence(self):
        self.assertEqual([r for r in asks.CARD_ORDER if asks.CARDS[r]["accept"] is None],
                         ["too-many-questions", "build-blocked"])
        self.assertEqual(asks.card(waiting("too-many-questions"))["notes"],
                         ["Send it back with a note that makes it specific, or remove it."])
        self.assertEqual(asks.card(waiting("build-blocked"))["notes"],
                         ["Send it back with a note that answers the question, or remove it."])

    def test_a_row_with_no_review_has_no_card(self):
        self.assertIsNone(asks.card(row()))
        for item in (None, 5, {}, {"factory": None}, {"factory": {"review": "x"}}):
            self.assertIsNone(asks.card(item))

    def test_a_reason_nobody_knows_gets_the_general_headline(self):
        for reasons in ([], ["new-reason"], [None, 7, []]):
            found = asks.card(waiting(*reasons))
            self.assertEqual((found["headline"], found["accept"]),
                             ("This item needs your decision before the factory goes on.", None))

    def test_the_first_reason_in_the_order_is_the_headline_and_the_others_are_notes(self):
        for n, first in enumerate(asks.CARD_ORDER):
            for second in asks.CARD_ORDER[n + 1:]:
                with self.subTest(first=first, second=second):
                    # Whatever the order on the row.
                    found = asks.card(waiting(second, first, verdict=VERDICTS.get(first)))
                    self.assertEqual(found["headline"], CARD_SAID[first][0])
                    # That the card waits is no news beside another reason.
                    self.assertEqual(asks.CARDS[second]["headline"].partition("{")[0]
                                     in " ".join(found["notes"]), second != "triage-report")

    def test_suggested_changes_are_named_before_anything_about_building_it(self):
        # Accept makes the changes: the sentence of the headline's reason must say so.
        for reason in ("triage-not-evaluated", "triage-send-back", "triage-sent-back-again",
                       "triage-report"):
            for changes in ("groom-report", "groom-pending"):
                self.assertIn("The changes below are made",
                              asks.card(waiting(changes, reason))["accept"])

    def test_the_grooms_words_stand_only_under_its_own_verdict(self):
        ask = {"proposes": "Drop it.", "why": "Nobody uses it any more."}
        for reason in asks.CARD_ORDER:
            with self.subTest(reason=reason):
                found = asks.card(waiting(reason, ask=ask))
                said = (found["proposes"], found["why"])
                self.assertEqual(said, ("Drop it.", "Nobody uses it any more.")
                                 if reason.startswith("groom-") else (None, None))
        one = asks.card(waiting("groom-retire", ask={"proposes": "Drop it.", "why": "a\nb"}))
        self.assertEqual((one["proposes"], one["why"]), ("Drop it.", None))

    def test_a_flag_is_passed_on(self):
        cause = '(the word "publish" in the notes)'
        self.assertEqual(asks.card(waiting("groom-split"), PASSED_ON)["notes"], [
            f"This work was flagged as possibly hard to undo {cause}. Each new item carries a "
            "note of that flag."])
        self.assertEqual(asks.card(waiting("groom-merge"), PASSED_ON)["notes"], [
            f"This work was flagged as possibly hard to undo {cause}. BL-004 gets a note of that "
            "flag."])
        for reason in ("groom-split", "groom-merge"):
            self.assertIsNotNone(asks.card(waiting(reason), PASSED_ON)["accept"])
        bare = dict(PASSED_ON, door={"name": "deploy", "matched": None})
        self.assertEqual(asks.card(waiting("groom-split"), bare)["notes"], [
            "This work was flagged as possibly hard to undo. Each new item carries a note of that "
            "flag."])

    def test_a_flag_that_cannot_be_passed_on_refuses_the_accept(self):
        for reason in ("groom-split", "groom-merge"):
            found = asks.card(waiting(reason), REFUSED)
            self.assertIsNone(found["accept"])
            self.assertEqual(found["notes"], [
                "BL-012 cannot be accepted this way: it was flagged as possibly hard to undo (the "
                'word "publish" in the notes), and a flag on it cannot be passed on here. Send it '
                "back or remove it."])
        # Of two flags one is passed on: the plan names the first, which may be that one.
        both = dict(REFUSED, sentences=["s"])
        self.assertIn("possibly hard to undo, and a flag on it",
                      asks.card(waiting("groom-split"), both)["notes"][0])

    def test_why_an_accept_is_refused(self):
        cases = [
            ("The suggested items cannot be used as they are. Send it back or remove it.",
             waiting("groom-split", pending={"parts": PARTS[:1]}), None),
            ("The factory kept no record of what BL-012 said when it looked at it. Send it back "
             "or remove it.",
             waiting("groom-split", groom={"verdict": "split", "pending": {"parts": PARTS}}),
             None),
            ("BL-012 has changed since the factory looked at it. Have it looked at again, or "
             "remove it.", waiting("groom-split"), "the item changed"),
            ("The factory did not say which other item this repeats. Send it back or remove it.",
             waiting("groom-merge", pending={}), None),
            ("The factory did not say which other item this repeats. Send it back or remove it.",
             waiting("groom-merge", pending={"duplicateOf": "BL-012"}), None),
            ("There is nothing to accept for BL-012 yet. Send it back or remove it.",
             waiting("triage-report", groom=None), None),
            ("There is nothing to accept for BL-012 yet. Send it back or remove it.",
             waiting("groom-retire", verdict="stands"), None),
            ("The factory has not yet worked out how to build BL-012. Send it back or remove it.",
             waiting("groom-report", triage=False), None),
            ("BL-012 has changed since the factory looked at it, so the suggested name or "
             "description cannot replace what is there now. Accept it without the changes, have "
             "it looked at again, or remove it.",
             waiting("groom-pending", pending={"changes": {"name": "Other"}}),
             "the item changed")]
        for note, item, stale in cases:
            with self.subTest(note=note):
                found = asks.card(item, None, stale)
                self.assertIsNone(found["accept"])
                self.assertEqual(found["notes"][-1], note)

    def test_a_change_elsewhere_or_with_no_rewrite_refuses_nothing(self):
        for item, stale in ((waiting("groom-split"), "an adjacent item changed"),
                            (waiting("groom-merge"), "the item changed"),
                            (waiting("groom-pending", pending={"changes": {
                                "addDependencies": ["BL-001"]}}), "the item changed"),
                            (waiting("groom-pending", pending={"changes": {"name": "Export"}}),
                             "the item changed")):
            self.assertIsNotNone(asks.card(item, None, stale)["accept"])

    def test_headlines_without_the_number_or_the_item(self):
        self.assertEqual(asks.card(waiting("groom-split", pending={}))["headline"],
                         "The factory suggests splitting this into several items")
        self.assertEqual(asks.card(waiting("groom-merge", pending={}))["headline"],
                         "The factory thinks this repeats another item")

    def test_every_text_is_in_the_voice_and_within_its_limit(self):
        ids = ("BL-012", "BL-" + "9" * 400, None, 5)
        for reason in asks.CARD_ORDER:
            for item_id in ids:
                for plan in (None, PASSED_ON, REFUSED,
                             dict(PASSED_ON, door={"name": "d", "matched": "path " + P}),
                             dict(REFUSED, door={"name": "d", "matched": "x" * 900})):
                    for stale in (None, "the item changed"):
                        item = dict(waiting(reason), id=item_id)
                        found = asks.card(item, plan, stale)
                        for text in [found["headline"], found["accept"], *found["notes"]]:
                            if text is not None:
                                self.sound(text)
        for text in asks.CARD_NOTES.values():
            self.assertEqual(factory_words(text), [], text)

    def test_rows_and_plans_of_wrong_shapes_raise_nothing(self):
        for value in WRONG:
            items = [value, {"factory": value}, {"factory": {"review": value}},
                     {"factory": {"review": {"reasons": value}}}, dict(waiting(), id=value)]
            for reason in asks.CARD_ORDER:
                items += [waiting(reason, groom=value), waiting(reason, triage=value),
                          waiting(reason, pending=value), waiting(reason, ask=value),
                          waiting(reason, pending={"parts": value, "duplicateOf": value,
                                                   "changes": value}),
                          waiting(reason, groom={"verdict": value, "basis": value})]
            for item in items:
                for plan in (None, value, {"door": value, "sentences": value, "refusal": value}):
                    with self.subTest(item=repr(item)[:90], plan=repr(plan)[:40]):
                        found = asks.card(item, plan, value)
                        if found is not None:
                            self.assertEqual(set(found), self.KEYS)
                            for text in [found["headline"], *found["notes"]]:
                                self.sound(text)
```

- [ ] **Step 2: Write the failing tests that each sentence is what Accept does, and that the status sends the card.**

In `T/new_product_backlog_factory_intake_test.py`:

Replace

```python
import factory  # noqa: E402
```

with

```python
import factory  # noqa: E402
import factory_asks as asks  # noqa: E402
```

Replace

```python
ALL_TWOS = {k: 2 for k in SCORES}


class ExecutionAcceptTest(Review):
```

with

```python
ALL_TWOS = {k: 2 for k in SCORES}


class CardWordsTest(Review):
    """What a card says of Accept is what Accept does: each card is built as
    the status builds it, and then accepted."""

    def card(self, item_id):
        for entries in factory.status(self.path, NOW)["board"].values():
            for entry in entries:
                if entry["id"] == item_id:
                    return entry.get("ask")

    def test_the_status_sends_a_card_only_where_a_review_waits(self):
        a = self.waiting()
        b = self.waiting(stage="questions")
        self.assertEqual(self.card(a)["headline"],
                         "The factory suggests changes to this item and has not made them")
        self.assertIsNone(self.card(b))

    def test_accepting_makes_the_changes_and_sends_it_on(self):
        for reasons in (("groom-report", "triage-report"), ("groom-pending",)):
            with self.subTest(reasons=reasons):
                a = self.waiting(verdict="revise", reasons=reasons,
                                 pending={"changes": {"name": "Export it as CSV"}})
                self.assertEqual(self.card(a)["accept"],
                                 f"The changes below are made to {a}, and it goes on to be built "
                                 "the way you choose.")
                self.review(a, "accept", route="operator-merges")
                self.assertEqual(self.item(a)["name"], "Export it as CSV")
                self.assertEqual(self.item(a)["factory"]["stage"], "build")

    def test_accepting_one_the_factory_would_not_build_yet_builds_it_anyway(self):
        for reason in ("triage-report", "triage-not-evaluated", "triage-send-back",
                       "triage-sent-back-again"):
            with self.subTest(reason=reason):
                a = self.waiting(reasons=(reason,), pending={}, applied=True)
                self.assertTrue(self.card(a)["accept"].startswith(f"{a} goes on to be built"))
                self.review(a, "accept", route="operator-merges")
                self.assertEqual(self.item(a)["factory"]["stage"], "build")

    def test_accepting_a_retire_or_a_done_closes_it(self):
        a = self.waiting(verdict="retire", reasons=("groom-retire",), triage=None,
                         pending={"notes": NOTE_LINE, "status": "discarded"})
        self.assertEqual(self.card(a)["accept"], f"{a} is closed. Nothing is built.")
        self.review(a, "accept")
        self.assertEqual(self.item(a)["status"], "discarded")
        b = self.waiting(verdict="done", reasons=("groom-done",), triage=None,
                         pending={"notes": NOTE_LINE, "status": "shipped", "commit": "a" * 40})
        self.assertEqual(self.card(b)["accept"],
                         f"{b} is closed as already done. Nothing is built.")
        self.review(b, "accept")
        self.assertEqual(self.item(b)["status"], "shipped")

    def one_click(self, verdict, pending, **kw):
        return self.waiting(**dict({"verdict": verdict, "triage": None, "paths": (),
                                    "reasons": (f"groom-{verdict}",), "pending": pending}, **kw))

    def test_accepting_a_split_or_a_repeat_does_what_its_card_says(self):
        a = self.one_click("split", {"parts": copy.deepcopy(PARTS)}, priority="high",
                           deps=[self.b], description="Needs a database change.")
        said = self.card(a)
        self.assertEqual(said["accept"],
                         f"{a} is closed and {len(PARTS)} new items take its place, with its "
                         "priority and what it depends on.")
        self.assertIn("Each new item carries a note of that flag.", said["notes"][0])
        new = self.review(a, "accept")["split"]
        self.assertEqual((len(new), self.item(a)["status"]), (len(PARTS), "discarded"))
        for part in new:
            self.assertEqual((self.item(part)["priority"], self.item(part)["dependencies"]),
                             ("high", [self.b]))
            self.assertIn("one-way door", self.item(part)["notes"])
        m = self.one_click("merge", {"duplicateOf": self.c})
        d = self.add("Mail the export", deps=[m])
        self.assertEqual(self.card(m)["accept"],
                         f"{m} is closed and noted on {self.c}. Items that depend on {m} will "
                         f"depend on {self.c}.")
        self.review(m, "accept")
        self.assertEqual((self.item(m)["status"], self.item(d)["dependencies"]),
                         ("discarded", [self.c]))
        self.assertIn(f"Also covers {m}", self.item(self.c)["notes"])

    def test_a_card_that_offers_no_accept_is_refused_when_accepted(self):
        door = {"name": "ledger", "matched": 'word "journal" in the description'}
        stale = self.one_click("split", {"parts": copy.deepcopy(PARTS)})
        rewrite = self.waiting(verdict="revise", reasons=("groom-pending",),
                               pending={"changes": {"description": "Another text."}})
        data = self.data()
        for item_id in (stale, rewrite):
            core.edit_item(data, item_id, description="Changed by hand.")
        core.save(self.path, data)
        rows = [stale, rewrite, self.waiting(reasons=("too-many-questions",)),
                self.waiting(reasons=("build-blocked",)),
                self.one_click("split", {"parts": PARTS[:1]}),
                self.one_click("merge", {}),
                self.one_click("split", {"parts": copy.deepcopy(PARTS)},
                               triage=triage_record(door=door)),
                self.waiting(triage=None, reasons=("groom-report",))]
        for item_id in rows:
            with self.subTest(reasons=self.item(item_id)["factory"]["review"]["reasons"]):
                said = self.card(item_id)
                self.assertIsNone(said["accept"])
                self.assertTrue(said["notes"])
                with self.assertRaises(core.BacklogError):
                    self.review(item_id, "accept")
        # The one whose note offers it: accepted without the suggested changes.
        self.review(rewrite, "accept", groom=False, route="operator-merges")
        self.assertEqual(self.item(rewrite)["description"], "Changed by hand.")

    def test_the_shape_of_a_part_is_the_one_accept_asks_for(self):
        self.assertEqual((asks.PARTS_MIN, asks.PARTS_MAX), (stages.PARTS_MIN, stages.PARTS_MAX))
        self.assertEqual(asks.PART_TEXTS, {"name": stages.NAME_MAX,
                                           "description": stages.PART_DESCRIPTION_MAX})
        part = {"name": "A", "description": "b"}
        for parts in (None, "x", [], [part], [part] * 2, [part] * 5, [part] * 6, [part, None],
                      [part, {"name": "A"}], [part, dict(part, more="x")],
                      [part, dict(part, name=" ")], [part, dict(part, name="a\nb")],
                      [part, dict(part, name=5)], [part, dict(part, name="n" * 200)],
                      [part, dict(part, name="n" * 201)],
                      [part, dict(part, description="d" * 2000)],
                      [part, dict(part, description="d" * 2001)]):
            with self.subTest(parts=repr(parts)[:60]):
                self.assertEqual(asks._usable_parts(parts), not stages._parts_problems(parts))


class ExecutionAcceptTest(Review):
```

In `T/new_product_backlog_factory_ops_test.py`:

In `StatusTest.test_the_board_shows_the_record_keys_when_present`, replace

```python
            "lastError": None, "parkedFrom": None, "parkedReason": None, "stale": None})])
```

with

```python
            "lastError": None, "parkedFrom": None, "parkedReason": None, "stale": None,
            # A review with a reason nobody knows: code's own headline, and no promise.
            "ask": {"headline": "This item needs your decision before the factory goes on.",
                    "proposes": None, "why": None, "accept": None, "notes": []}})])
```

- [ ] **Step 3: Run them and see them fail.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_asks_test.py" -k CardTest
python3 -m unittest discover -s tests -p "new_product_backlog_factory_intake_test.py" -k CardWordsTest
python3 -m unittest discover -s tests -p "new_product_backlog_factory_ops_test.py" -k StatusTest
```

Expected: `FAILED (errors=...)` for the first two, each with `AttributeError: module 'factory_asks' has no attribute 'CARDS'` or another of the new names; one failure in the third, `Lists differ`, because the entry has no `ask`.

- [ ] **Step 4: Write the words.** Append to the end of `S/factory_asks.py`, after two empty lines:

```python
# -------------------------------------------------------- the review card ----

ID_SHOWN = 20                   # characters of an item's id in a sentence
PARTS_MIN, PARTS_MAX = 2, 5     # what factory_stages asks of a split; a test keeps them equal
PART_TEXTS = {"name": 200, "description": 2000}     # a part's two texts and their limits, likewise

CARDS = {
    "groom-report": {
        "headline": "The factory suggests changes to this item and has not made them",
        "accept": "The changes below are made to {id}, and it goes on to be built the way you "
                  "choose."},
    "groom-pending": {
        "headline": "The factory suggests changes to this item that need your go-ahead",
        "accept": "The changes below are made to {id}, and it goes on to be built the way you "
                  "choose."},
    "groom-done": {
        "headline": "The factory thinks this is already built",
        "accept": "{id} is closed as already done. Nothing is built."},
    "groom-retire": {
        "headline": "The factory suggests dropping this item",
        "accept": "{id} is closed. Nothing is built."},
    "groom-split": {
        "headline": "The factory suggests splitting this into {n} items",
        "accept": "{id} is closed and {n} new items take its place, with its priority and what "
                  "it depends on."},
    "groom-merge": {
        "headline": "The factory thinks this repeats {target}",
        "accept": "{id} is closed and noted on {target}. Items that depend on {id} will depend "
                  "on {target}."},
    "triage-report": {
        "headline": "The factory has looked at this item and waits for your go-ahead",
        "accept": "{id} goes on to be built the way you choose below."},
    "triage-not-evaluated": {
        "headline": "The factory could not work out how to handle this item",
        "accept": "{id} goes on to be built the way you choose below."},
    "triage-send-back": {
        "headline": "The factory thinks this item is not ready to be built yet",
        "accept": "{id} goes on to be built anyway, the way you choose below."},
    "triage-sent-back-again": {
        "headline": "The factory still thinks this item is not ready to be built",
        "accept": "{id} goes on to be built anyway, the way you choose below."},
    "too-many-questions": {
        "headline": "This item is too open to build: it would need more than five answers from "
                    "you",
        "accept": None},
    "build-blocked": {
        "headline": "Building this stopped on a question the factory could not settle",
        "accept": None},
}
"""A waiting card's words, one entry per reason a review record can hold. An
`accept` says what factory_intake._accept does for that reason's verdict,
and is None where it always refuses. The headline is code's and never the
model's: Accept acts on the verdict, not on a sentence."""

CARD_ORDER = ("too-many-questions", "build-blocked", "groom-done", "groom-retire", "groom-split",
              "groom-merge", "groom-report", "groom-pending", "triage-not-evaluated",
              "triage-sent-back-again", "triage-send-back", "triage-report")
"""The first of a card's reasons in this order gives the headline and the
"If you accept" sentence. The two that cannot be accepted come first. Then
the verdicts that end the item. Then the suggested changes, before anything
about how to build it: Accept makes those changes, and its sentence must
say so. `triage-report` is last and never a note, because it says no more
than that the card waits."""

CARD_UNKNOWN = "This item needs your decision before the factory goes on."
"""The headline of a card none of whose reasons is known (a row of a later
release)."""

CARD_NOTES = {
    "split-flag": "This work was flagged as possibly hard to undo{cause}. Each new item carries a "
                  "note of that flag.",
    "merge-flag": "This work was flagged as possibly hard to undo{cause}. {target} gets a note of "
                  "that flag.",
    "refused-flag": "{id} cannot be accepted this way: it was flagged as possibly hard to "
                    "undo{cause}, and a flag on it cannot be passed on here. Send it back or "
                    "remove it.",
    "too-many-questions": "Send it back with a note that makes it specific, or remove it.",
    "build-blocked": "Send it back with a note that answers the question, or remove it.",
    "parts": "The suggested items cannot be used as they are. Send it back or remove it.",
    "changed": "{id} has changed since the factory looked at it. Have it looked at again, or "
               "remove it.",
    "changed-text": "{id} has changed since the factory looked at it, so the suggested name or "
                    "description cannot replace what is there now. Accept it without the changes, "
                    "have it looked at again, or remove it.",
    "no-basis": "The factory kept no record of what {id} said when it looked at it. Send it back "
                "or remove it.",
    "no-target": "The factory did not say which other item this repeats. Send it back or remove "
                 "it.",
    "nothing": "There is nothing to accept for {id} yet. Send it back or remove it.",
    "no-plan": "The factory has not yet worked out how to build {id}. Send it back or remove it.",
}
"""What a card says beside its headline: the flag a split or a repeat passes
on, and each case code can see on the row in which Accept is refused."""

_VERDICT_OF = {"groom-done": "done", "groom-retire": "retire", "groom-split": "split",
               "groom-merge": "merge"}


def _marks(obj, item_id) -> dict:
    """The marks of the card's sentences that code fills: {id}, {n}, {target}."""
    pending = _rec(_rec(obj, "groom"), "pending")
    parts, target = pending.get("parts"), pending.get("duplicateOf")
    usable = isinstance(parts, list) and PARTS_MIN <= len(parts) <= PARTS_MAX
    named = (isinstance(target, str) and core.ID_RE.fullmatch(target) and target != item_id)
    return {"id": _start(store.one_line(item_id, core.PATH_MAX), ID_SHOWN) or "this item",
            "n": len(parts) if usable else "several",
            "target": _start(target, ID_SHOWN) if named else "another item"}


def _said(template, marks, cause="") -> str:
    """One text of a card: its marks filled, the cause of a flag fitted to
    what the rest leaves, the first letter a capital, never over
    CARD_LINE_MAX."""
    def fit(room):
        return f" ({_cause(cause, room - 3)})" if cause and room > 20 else ""

    text = _start(_fill(template, CARD_LINE_MAX, "cause", fit, **marks), CARD_LINE_MAX)
    return text[:1].upper() + text[1:]


def _usable_parts(parts) -> bool:
    """Whether a split's parts have the shape factory_stages._parts_problems
    asks for. (Accept refuses one thing more: a part that says nothing
    outside a planted brief.)"""
    return (isinstance(parts, list) and PARTS_MIN <= len(parts) <= PARTS_MAX
            and all(isinstance(part, dict) and set(part) == set(PART_TEXTS)
                    and all(isinstance(part[key], str) and part[key].strip()
                            and len(part[key]) <= most for key, most in PART_TEXTS.items())
                    and "\n" not in part["name"] for part in parts))


def _refused(item, reason, verdict, stale):
    """The key of CARD_NOTES that says why an Accept with the suggested
    changes is refused now, or None. In the order factory_intake._accept,
    _split and _merge refuse in."""
    obj = _obj(item)
    groom, pending = _rec(obj, "groom"), _rec(_rec(obj, "groom"), "pending")
    if reason in ("too-many-questions", "build-blocked"):
        return reason
    if not groom or verdict not in core.GROOM_VERDICTS \
            or _VERDICT_OF.get(reason, verdict) != verdict:
        return "nothing"
    if verdict == "split":
        if not _usable_parts(pending.get("parts")):
            return "parts"
        if not isinstance(groom.get("basis"), dict):
            return "no-basis"
        return "changed" if stale == "the item changed" else None
    if verdict == "merge":
        return "no-target" if _marks(obj, item.get("id"))["target"] == "another item" else None
    if verdict in ("done", "retire"):
        return None
    if not isinstance(obj.get("triage"), dict):
        return "no-plan"
    changes = _rec(pending, "changes")
    rewrites = any(isinstance(changes.get(key), str) and changes[key] != item.get(key)
                   for key in ("name", "description"))
    return "changed-text" if rewrites and stale == "the item changed" else None


def card(item, plan=None, stale=None):
    """The words of an item's review card, or None when its row has no
    review record: {"headline", "proposes", "why", "accept", "notes"}.

    `headline` is code's, from the first of the card's reasons in
    CARD_ORDER. `proposes` and `why` are what the groom wrote, and only
    under a headline that is about the groom's verdict. `accept` says what
    happens on Accept, None where it is refused; the last note then says
    why. `notes`: the headlines of the other reasons, the flag a split or a
    repeat passes on (`plan`, what factory_intake.one_click_plan gave), why
    Accept is refused. `stale` is factory_intake.stale's answer for the row.

    Pure and cheap (the tab asks for it on every refresh); never raises,
    because a row can arrive with a pull. A repeat whose target has since
    been closed cannot be seen here: the backlog is not at hand, and the
    page says it from the items it holds."""
    obj = _obj(item)
    review = obj.get("review")
    if not isinstance(review, dict):
        return None
    given = review.get("reasons")
    reasons = [r for r in CARD_ORDER if r in given] if isinstance(given, list) else []
    reason = reasons[0] if reasons else None
    marks = _marks(obj, item.get("id"))
    groom, plan = _rec(obj, "groom"), plan if isinstance(plan, dict) else {}
    verdict = groom.get("verdict") if isinstance(groom.get("verdict"), str) else None
    kept = {}
    if reason and reason.startswith("groom-"):
        kept = kept_groom(groom.get("ask"))[0] or {}
    notes = [_said(CARDS[other]["headline"], marks) for other in reasons[1:]
             if other != "triage-report"]
    refused = _refused(item, reason, verdict, stale)
    flag = _rec(plan, "door")
    if flag and verdict in ("split", "merge") and refused not in ("too-many-questions",
                                                                  "build-blocked", "nothing"):
        cause = store.one_line(flag.get("matched"), core.PATH_MAX + 100)
        name = "refused-flag" if plan.get("refusal") else f"{verdict}-flag"
        if plan.get("refusal") and plan.get("sentences"):
            # Of two flags one can be passed on and the other cannot, and the
            # plan names the first of them: whose cause it is cannot be told.
            cause = ""
        notes.append(_said(CARD_NOTES[name], marks, cause))
    if refused is not None:
        notes.append(_said(CARD_NOTES[refused], marks))
    can = refused is None and not plan.get("refusal")
    accept = CARDS[reason]["accept"] if reason else None
    return {"headline": _said(CARDS[reason]["headline"], marks) if reason else CARD_UNKNOWN,
            "proposes": kept.get("proposes"), "why": kept.get("why"),
            "accept": _said(accept, marks) if accept and can else None,
            "notes": notes}
```

- [ ] **Step 5: Send the card.** Task 5 already imports `factory_asks as asks` there.

In `S/factory.py`:

In `status`, replace

```python
    is at most one HEAD read for the whole board, under one short deadline.
```

with

```python
    is at most one HEAD read for the whole board, under one short deadline.
    An entry with a review record carries `ask`, the words of its card
    (asks.card).
```

In `status`, replace

```python
                    entry["oneClickDoorNote"] = plan["refusal"]
```

with

```python
                    entry["oneClickDoorNote"] = plan["refusal"]
            card = asks.card(item, plan, entry["stale"])
            if card is not None:
                entry["ask"] = card
```

- [ ] **Step 6: Run the tests.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_asks_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_intake_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_ops_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_modules_test.py"
```

Expected: `OK` for each.

- [ ] **Step 7: Commit.**

```bash
git add -- skills/new-product-backlog/scripts/factory_asks.py skills/new-product-backlog/scripts/factory.py tests/new_product_backlog_factory_asks_test.py tests/new_product_backlog_factory_intake_test.py tests/new_product_backlog_factory_ops_test.py
git commit -m "feat(factory): a waiting review card says in everyday words what it is and what accepting does

- factory_asks.card builds the headline, the If you accept sentence and the notes from the row
- the status sends it as ask on every entry whose item waits for a review
- a card that cannot be accepted promises nothing and says why

Co-Authored-By: <your own model> <noreply@anthropic.com>" -- skills/new-product-backlog/scripts/factory_asks.py skills/new-product-backlog/scripts/factory.py tests/new_product_backlog_factory_asks_test.py tests/new_product_backlog_factory_intake_test.py tests/new_product_backlog_factory_ops_test.py
```

### Task 8: The alerts

**Files:**

- Modify: `S/factory_asks.py` (a new section at the end of the file)
- Modify: `S/factory.py` (`hold_summary`; `_hold_job`, which goes; `status`: its docstring and its last lines)
- Test: `T/new_product_backlog_factory_asks_test.py` (a new section with `AlertTest` and `StandingTest`), and the tests that quote the text of a hold or the keys of the status: `T/new_product_backlog_factory_ops_test.py`, `T/new_product_backlog_server_test.py`, `T/new_product_backlog_factory_cli_test.py`, `T/new_product_backlog_factory_install_test.py`, `T/new_product_backlog_factory_tick_test.py`, `T/new_product_backlog_factory_build_test.py`

**Interfaces:**

- Consumes, in `factory_asks.py`: `_rec`, `_dicts`, `_whole`, `_number`, `_count`, `_start`, `_fill`, `CUT`, `FACTORY_WORDS`, and `ID_SHOWN = 20` from Task 7.
- Produces:
  - `asks.ALERTS`, `asks.ALERT_CLAUSES`, `asks.STAGE_WORDS`, `asks.ALERT_UNKNOWN`, `asks.ALERT_MAX = 500`.
  - `asks.hold_facts(hold) -> dict`: `{"detail", "model", "item", "job", "next", "leave"}` for `alert`.
  - `asks.alert(kind, facts, most=ALERT_MAX) -> str`. The facts of `parked` and `parked-other` are `{"id", "name", "reason"}`: the item is named by its id and its name, the name on one line and at most `asks.NAME_SHOWN = 80` characters. Without a name only the id stands.
  - `asks.standing(like, most=ALERT_MAX) -> list` of `{"kind", "key", "text", "item"}`. The keys: `off`, `stopped`, `stopped-everywhere`, `hold:<kind>:<since>`, `commit:<since, else at>`, `merge:<since>`, `main-behind`, `not-now:<stage>`, `parked:<id>:<stageSince>`.
  - `factory.hold_summary(hold, cfg) -> str`, same signature, the sentence of `asks.alert`.
  - `factory.status(...)["alerts"]`: `asks.standing` of the whole status.

**What this does and why.** The spec's "Alerts": every standing state of the factory is one ready-made sentence, made in one place, said the same everywhere. Each sentence says only what code knows. The code behind each:

| Kind | What makes it true |
|---|---|
| the four probe holds | `factory_governor.PROBE_HOLDS`: the tick probes again once `nextProbeAt` has passed (`_probe_due`), or, with the probe off, an item's run stands in for it (`_passes_hold`), so "tries again by itself after" |
| the item's clause | `factory leave` alone clears no hold: `resume` does (`_clear_operator_hold` ends a hold on a model) |
| `model`, `api-billing`, `overage`, `connectors`, `unverified`, any other | only `factory resume` ends them (`governor.OPERATOR_HOLDS`, and a kind nothing knows) |
| `merge` | `factory_merge.tick_step` runs on every tick; a fault of one item leaves the others moving, so nothing is said about them |
| `main-behind` | `fgit.sync_main` tries on every tick; a build fetches from the remote (`fetch_base`), so it does not wait |
| `not-now` | `NotNow` is asked again on every tick |
| `parked`, `parked-other` | the row's own `parkedReason`; the operator can put the item back at a stage or take it out (`factory leave`). The name is the item's as the status has it (`standing` reads it from the board entry) |
| `commit` | the changes stay in the working tree until the committer succeeds |

`cfg` stays in `hold_summary`'s signature because its callers pass it.

**What must not change.** What sets, ends or counts a hold. `held_model`, `_held_key`, `_held_again`. `stop_summary`, which is what a refused tick and its event say. `state`, `board` and every key `status` sends today. The Telegram keys: `standing` uses their form and never makes a new one for a state Telegram sends. `alert`, `hold_facts` and `standing` never raise.

- [ ] **Step 1: Write the failing tests of the words.** In `T/new_product_backlog_factory_asks_test.py`, put this before the last two lines (`if __name__ == "__main__":` and `unittest.main()`), with two empty lines on each side:

```python
# ---------------------------------------------------------------- the alerts ----

PAUSE = {"since": "2026-12-14T15:00:00Z", "detail": "the reason", "until": None, "tries": 1,
         "nextProbeAt": "2026-12-14T16:00:00Z"}
AGAIN = " It tries again by itself after 2026-12-14 16:00 UTC."
LOGIN = ("The factory has paused itself because it could not use its Claude login (the reason). "
         "Nothing is built until it can. If you are logged out, run claude and type /login.")
ALERT_SAID = [
    ("hold-login", asks.hold_facts(dict(PAUSE, kind="login")),
     LOGIN + AGAIN + " To check now, run factory doctor with --probe."),
    ("hold-limit", asks.hold_facts(dict(PAUSE, kind="limit")),
     "The factory has paused itself because the plan's usage limit was reached." + AGAIN),
    ("hold-start", asks.hold_facts(dict(PAUSE, kind="start")),
     "The factory has paused itself because it could not start Claude on this computer (the "
     "reason). If it keeps happening, run factory doctor." + AGAIN),
    ("hold-service", asks.hold_facts(dict(PAUSE, kind="service")),
     "The factory has paused itself because it could not get an answer from Claude's service (the "
     "reason)." + AGAIN),
    ("hold-model", asks.hold_facts(dict(PAUSE, kind="model", model="opus", nextProbeAt=None)),
     "The factory has paused itself because the model it is set to use (opus) cannot be used: the "
     "reason. Choose another model in the settings, then run factory resume."),
    ("hold-api-billing", {}, "The factory has paused itself because its work would be charged to "
     "an API key and not to your plan. Nothing is built until that is fixed. Then run factory "
     "resume."),
    ("hold-overage", {}, "The factory has paused itself because its work started to spend "
     "extra-usage credits. Nothing is built until you have decided about that. Then run factory "
     "resume."),
    ("hold-connectors", {"detail": "gmail"}, "The factory has paused itself because a run loaded "
     "tools it was not given: gmail. Nothing is built until they are gone. Then run factory "
     "resume."),
    ("hold-unverified", {"detail": "no start line"}, "The factory has paused itself because it "
     "could not confirm that its last run kept to its rules: no start line. Nothing is built until "
     "you have checked. Then run factory resume."),
    ("hold-other", {"detail": "by hand"}, "The factory has paused itself: by hand. Nothing is "
     "built until it is fixed. Then run factory resume."),
    ("parked", {"id": "BL-012", "name": "Export the report",
                "reason": "build failed 3 times: npm ci failed"},
     "BL-012 Export the report has stopped: building it failed 3 times. Last problem: npm ci "
     "failed. Send it back with a note, or take it out of the factory."),
    ("parked-other", {"id": "BL-012", "name": "Export the report",
                      "reason": "the pull request was closed without merging"},
     "BL-012 Export the report has stopped: the pull request was closed without merging. Send it "
     "back with a note, or take it out of the factory."),
    ("commit", {"reason": "lint: refused"}, "The factory could not save its changes to git: lint: "
     "refused. Nothing is lost; the changes wait until a commit works."),
    ("merge", {"reason": "HTTP 502"}, "The factory could not finish its work on pull requests: "
     "HTTP 502. It tries again by itself."),
    ("not-now", {"stage": "verify", "detail": "npm ci failed"}, "Nothing is being tested for now: "
     "npm ci failed. It starts again by itself once that is gone."),
    ("main-behind", {"count": 4, "reason": "the merge would conflict"}, "Your copy of the main "
     "branch is 4 commits behind the remote copy, and the factory could not bring it up to date: "
     "the merge would conflict. Building does not wait for this: it starts from the remote copy."),
    ("stopped", {"by": "editor"}, "The factory is stopped: the Factory tab stopped it. Nothing "
     "runs until you resume it."),
    ("stopped-everywhere", {"by": "telegram"}, "Every factory on this computer is stopped: a "
     "Telegram message stopped them. Nothing runs until you resume them."),
    ("off", {}, "The factory is switched off for this project. Nothing runs until it is switched "
     "on."),
]


class AlertTest(unittest.TestCase):
    def sound(self, text, most=asks.ALERT_MAX):
        self.assertTrue(core.is_plain_line(text, most), (len(text), text))
        self.assertEqual(factory_words(text), [], text)
        self.assertNotRegex(text, r"[{}]|\s\s|\.\.\.\.|None|^[a-z]")

    def test_every_alert_word_for_word(self):
        self.assertEqual([said[0] for said in ALERT_SAID], list(asks.ALERTS))
        for kind, given, text in ALERT_SAID:
            with self.subTest(kind=kind):
                self.assertEqual(asks.alert(kind, given), text)
                self.sound(text)

    def test_what_is_repeated_here_is_what_the_governor_holds(self):
        import factory
        import factory_governor as governor
        self.assertEqual(asks.PROBE_HOLDS, governor.PROBE_HOLDS)
        self.assertEqual(asks.FAMILIES, governor.FAMILIES)
        for kind in governor.PROBE_HOLDS + governor.OPERATOR_HOLDS:
            self.assertIn(f"hold-{kind}", asks.ALERTS)
        for value in ("opus", "claude-fable-5-2", "Sonnet", "--no-such-flag", "", " ", None, 5):
            self.assertEqual(bool(asks._model(value)), factory._known_model(value) is not None,
                             value)
        self.assertEqual(set(asks.STAGE_WORDS),
                         (set(core.FACTORY_STAGES) - {"done", "parked"}) | {"prioritize"})

    def test_a_pause_an_items_run_raised_names_the_item_and_the_way_out(self):
        hold = dict(PAUSE, kind="login", model="opus", item="BL-007", stage="review")
        self.assertEqual(asks.alert("hold-login", asks.hold_facts(hold)), LOGIN + AGAIN +
                         " It happened while working on BL-007 with the model opus. To go on "
                         "without that item, run factory leave BL-007, then factory resume. "
                         "Choosing another model for it and then factory resume works too.")

    def test_a_pause_the_daily_job_raised_says_how_to_switch_the_job_off(self):
        hold = dict(PAUSE, kind="service", model="opus", item=None, stage="prioritize")
        said = asks.alert("hold-service", asks.hold_facts(hold))
        self.assertTrue(said.endswith(
            AGAIN + " It happened while putting the backlog in order with the model opus. To go on "
            'without that, set stages.prioritize.mode to "off" in factory/config.json or choose '
            "another model for it, then run factory resume."), said)

    def test_a_pause_on_a_model_alone_ends_by_resume(self):
        hold = dict(PAUSE, kind="limit", model="opus", item=None, stage=None)
        self.assertTrue(asks.alert("hold-limit", asks.hold_facts(hold)).endswith(
            AGAIN + " It happened with the model opus. To try again now, run factory resume."))
        # Without a model resume does not end it, so it is not offered.
        for model in (None, "--no-such-flag"):
            self.assertNotIn("resume", asks.alert("hold-limit",
                                                  asks.hold_facts(dict(hold, model=model))))

    def test_who_raised_it_is_not_said_of_a_pause_only_the_operator_ends(self):
        hold = dict(PAUSE, kind="overage", model="opus", item="BL-007", stage="build")
        self.assertEqual(asks.alert("hold-overage", asks.hold_facts(hold)),
                         dict((s[0], s[2]) for s in ALERT_SAID)["hold-overage"])

    def test_a_missing_fact_leaves_its_clause_out(self):
        self.assertNotIn("again by itself", asks.alert("hold-limit", {}))
        self.assertIn("(no reason was recorded)", asks.alert("hold-service", {}))
        self.assertIn("is set to use cannot be used", asks.alert("hold-model", {}))
        self.assertIn("is some way behind the remote copy", asks.alert("main-behind", {}))
        self.assertIn("working on BL-007.",
                      asks.alert("hold-service", {"item": "BL-007", "leave": False}))

    def test_a_time_that_is_none_is_shown_as_it_is(self):
        self.assertIn("after tomorrow.", asks.alert("hold-limit", {"next": "tomorrow"}))

    def test_an_item_that_stopped(self):
        def said(reason):
            return asks.alert("parked", {"id": "BL-012", "reason": reason})
        self.assertIn("working out how to build it failed once. Last problem: x.",
                      said("triage failed 1 times: x"))
        self.assertIn("failed 2 times. Last problem: a b.", said("review failed 2 times: a\nb"))
        self.assertIn("working on it failed 2 times", said("elsewhere failed 2 times: x"))
        self.assertIn("BL-012 has stopped: verify: the tests failed. Send",
                      said("verify: the tests failed"))
        # A text cut before it was stored keeps its mark, and gets no fourth dot.
        self.assertIn("Last problem: the end was cut... Send",
                      said("build failed 3 times: the end was cut..."))
        self.assertIn("no reason was recorded", said(None))

    def test_an_item_that_stopped_is_named_by_its_id_and_its_name(self):
        def said(name, reason="build failed 2 times: x"):
            return asks.alert("parked", {"id": "BL-012", "name": name, "reason": reason})
        most = "n" * asks.NAME_SHOWN
        self.assertTrue(said(most).startswith(f"BL-012 {most} has stopped: building it"))
        self.assertTrue(said(most + "n").startswith(f"BL-012 {most[:-3]}... has stopped: "))
        self.assertTrue(said("Two\nlines").startswith("BL-012 Two lines has stopped: "))
        for missing in (None, "", " \n", 7, ["x"]):
            for reason in ("build failed 2 times: x", "it was closed"):
                self.assertTrue(said(missing, reason).startswith("BL-012 has stopped: "), missing)

    def test_every_alert_holds_its_limit_and_its_way_out_however_long_its_texts_are(self):
        long = "word " * 400
        for kind, _given, text in ALERT_SAID:
            for most in (asks.ALERT_MAX, 300):
                for hold in ({}, {"model": "opus" * 50, "item": "BL-" + "9" * 90, "leave": True},
                             {"model": "opus", "job": "prioritize"}):
                    given = {"detail": long, "reason": long, "id": "BL-" + "9" * 90,
                             "name": long, "count": 10 ** 9, "by": long, "stage": "build",
                             "next": long if hold else PAUSE["nextProbeAt"], **hold}
                    said = asks.alert(kind, given, most)
                    with self.subTest(kind=kind, most=most, hold=hold):
                        self.sound(said, most)
                        if not hold:
                            self.assertTrue(said.endswith(text[-25:]), said)
        # The longest: a login that failed on an item's run, or on the daily job's.
        for hold, end in (({"item": "BL-007", "leave": True}, "works too."),
                          ({"job": "prioritize"}, "then run factory resume.")):
            said = asks.alert("hold-login", dict(hold, detail=long, model="opus",
                                                 next=PAUSE["nextProbeAt"]))
            self.sound(said)
            self.assertTrue(said.endswith(end), said)

    def test_a_kind_nobody_knows_sends_the_reader_to_doctor(self):
        for kind in ("hold-new", "", None, 7, [], "blackout"):
            self.assertEqual(asks.alert(kind, {}),
                             "Something about the factory needs a look. Run factory doctor.")

    def test_facts_of_wrong_shapes_raise_nothing(self):
        names = ("detail", "reason", "id", "name", "count", "by", "stage", "next", "model", "item",
                 "job", "leave")
        for kind in asks.ALERTS:
            for value in WRONG:
                for given in (value, dict.fromkeys(names, value)):
                    with self.subTest(kind=kind, given=repr(given)[:60]):
                        self.sound(asks.alert(kind, given))
        for value in WRONG:
            facts = asks.hold_facts(value)
            self.assertEqual(set(facts), {"detail", "model", "item", "job", "next", "leave"})
            asks.hold_facts(dict.fromkeys(("kind", "model", "item", "stage"), value))


class StandingTest(unittest.TestCase):
    AT = "2026-12-22T09:00:00Z"

    def like(self, **more):
        cfg = config()
        cfg["enabled"] = True
        return {"config": cfg, "state": {}, "board": {}, **more}

    def full(self):
        state = {"hold": dict(PAUSE, kind="overage"),
                 "commitFailed": {"at": "2026-12-22T09:30:00Z", "since": self.AT, "reason": "lint"},
                 "mergeError": {"reason": "HTTP 502", "since": self.AT},
                 "mainBehind": {"by": 2, "reason": "a conflict", "since": self.AT},
                 "notNow": {"verify": {"check": "setup", "detail": "npm", "since": self.AT},
                            "build": {"check": "fetch", "detail": "no answer", "since": self.AT}}}
        parked = [{"id": "BL-002", "name": "Export", "stageSince": self.AT,
                   "parkedReason": "build failed 3 times: x"},
                  {"id": "BL-003", "stageSince": self.AT, "parkedReason": "it was closed"}]
        like = self.like(state=state, board={"parked": parked},
                         stopped={"at": self.AT, "by": "cli"},
                         stoppedEverywhere={"at": self.AT, "by": "telegram"})
        like["config"]["enabled"] = False
        return like

    def test_a_quiet_factory_has_none(self):
        self.assertEqual(asks.standing(self.like()), [])
        self.assertEqual(asks.standing(self.like(stopped=None, stoppedEverywhere=None)), [])

    def test_all_of_them_in_order_with_their_keys(self):
        found = asks.standing(self.full())
        self.assertEqual([(a["kind"], a["key"], a["item"]) for a in found], [
            ("off", "off", None), ("stopped", "stopped", None),
            ("stopped-everywhere", "stopped-everywhere", None),
            ("hold-overage", "hold:overage:2026-12-14T15:00:00Z", None),
            ("commit", f"commit:{self.AT}", None), ("merge", f"merge:{self.AT}", None),
            ("main-behind", "main-behind", None), ("not-now", "not-now:build", None),
            ("not-now", "not-now:verify", None), ("parked", f"parked:BL-002:{self.AT}", "BL-002"),
            ("parked-other", f"parked:BL-003:{self.AT}", "BL-003")])
        self.assertEqual({a["key"]: a["text"] for a in found}["not-now:build"],
                         "Nothing is being built for now: no answer. It starts again by itself "
                         "once that is gone.")
        self.assertTrue(found[-2]["text"].startswith("BL-002 Export has stopped: building it"))
        self.assertTrue(found[-1]["text"].startswith("BL-003 has stopped: it was closed."))
        for alert in found:
            self.assertEqual(set(alert), {"kind", "key", "text", "item"})

    def test_a_shorter_limit_reaches_every_text(self):
        like = self.full()
        like["state"]["commitFailed"]["reason"] = "word " * 200
        said = {a["key"]: a["text"] for a in asks.standing(like, 200)}
        self.assertTrue(all(len(text) <= 200 for text in said.values()))
        self.assertTrue(said[f"commit:{self.AT}"].endswith("until a commit works."))

    def test_a_stop_for_every_factory_is_said_once(self):
        both = {"at": self.AT, "by": "telegram"}
        found = asks.standing(self.like(stopped=dict(both, everywhere=True),
                                        stoppedEverywhere=both))
        self.assertEqual([a["kind"] for a in found], ["stopped-everywhere"])

    def test_main_behind_is_no_fault_while_nothing_brings_it_up(self):
        like = self.like(state={"mainBehind": {"by": 2, "reason": "r"}})
        self.assertEqual([a["kind"] for a in asks.standing(like)], ["main-behind"])
        like["config"]["git"]["sync"] = "off"
        self.assertEqual(asks.standing(like), [])

    def test_an_older_commit_record_is_keyed_by_its_last_time(self):
        found = asks.standing(self.like(state={"commitFailed": {"at": "T1", "reason": "x"}}))
        self.assertEqual(found[0]["key"], "commit:T1")
        self.assertEqual(asks.standing(self.like(state={"mergeError": {"reason": "x"}}))[0]["key"],
                         "merge")

    def test_records_of_wrong_shapes_raise_nothing(self):
        for value in WRONG:
            state = dict.fromkeys(("hold", "commitFailed", "mergeError", "mainBehind", "notNow"),
                                  value)
            inner = {"hold": {"kind": value, "model": value, "item": value, "stage": value},
                     "commitFailed": {"reason": value, "since": value},
                     "mergeError": {"reason": value, "since": value},
                     "mainBehind": {"by": value, "reason": value}, "notNow": {"build": value}}
            for like in (value, self.like(state=value), self.like(state=state),
                         self.like(state=inner), self.like(board=value),
                         self.like(board={"parked": value}), {"config": value},
                         self.like(board={"parked": [{"id": value, "name": value,
                                                "parkedReason": value}]}),
                         self.like(stopped=value, stoppedEverywhere=value),
                         self.like(stopped={"by": value})):
                with self.subTest(like=repr(like)[-90:]):
                    for alert in asks.standing(like):
                        self.assertTrue(core.is_plain_line(alert["text"], asks.ALERT_MAX))
```

- [ ] **Step 2: Move the tests that quote a hold's text or the status's keys.** None is loosened: each still compares the whole sentence, or its start and its end.

In `T/new_product_backlog_factory_ops_test.py`:

In `StatusTest.test_a_fresh_project`, replace

```python
        self.assertEqual(sorted(status), ["blackout", "board", "budget", "config", "counts",
                                          "daily", "days", "decisions", "main", "mergeError",
                                          "notNow", "now", "precedents", "prs", "recent",
                                          "review", "state", "stopped", "stoppedEverywhere",
                                          "telegram"])
        self.assertIsNone(status["stoppedEverywhere"])
```

with

```python
        self.assertEqual(sorted(status), ["alerts", "blackout", "board", "budget", "config", "counts",
                                          "daily", "days", "decisions", "main", "mergeError",
                                          "notNow", "now", "precedents", "prs", "recent",
                                          "review", "state", "stopped", "stoppedEverywhere",
                                          "telegram"])
        self.assertIsNone(status["stoppedEverywhere"])
        self.assertEqual(status["alerts"], [{
            "kind": "off", "key": "off", "item": None,
            "text": "The factory is switched off for this project. Nothing runs until it is "
                    "switched on."}])
```

In `ExecutionStatusTest.test_no_absolute_path_reaches_the_status`, replace

```python
        # The row on disk is as it was: only what is shown is cut.
        self.assertIn(work, core.get_item(core.load(self.path), a)["factory"]["lastError"])
```

with

```python
        # The ready-made sentences are built from the texts as they are shown.
        said = {alert["kind"]: alert["text"] for alert in status["alerts"]}
        self.assertEqual(list(said), ["off", "hold-login", "commit", "merge", "not-now", "parked"])
        self.assertIn("could not use its Claude login (refused: …/notes.txt).", said["hold-login"])
        self.assertEqual(said["parked"], f"{b} B has stopped: building it failed 2 times. Last "
                                         "problem: …/notes.txt. Send it back with a note, or "
                                         "take it out of the factory.")
        # The row on disk is as it was: only what is shown is cut.
        self.assertIn(work, core.get_item(core.load(self.path), a)["factory"]["lastError"])

    def test_a_path_in_a_parked_items_name_is_cut_in_its_alert(self):
        a = self.add("Fix " + os.path.join(os.path.expanduser("~"), "secret", "notes.txt"))
        self.put(a, {"stage": "parked", "stageSince": "s", "attempts": {},
                     "parkedFrom": "build", "parkedReason": "it was closed"})
        [alert] = [x for x in factory.status(self.path, NOW)["alerts"] if x["item"] == a]
        self.assertEqual(alert["text"], f"{a} Fix …/notes.txt has stopped: it was closed. Send it "
                                        "back with a note, or take it out of the factory.")
```

In `T/new_product_backlog_server_test.py`:

In `ServerCommitTest.test_failed_write_records_nothing`, replace

```python
STATUS_KEYS = ["blackout", "board", "budget", "config", "counts", "daily", "days", "decisions",
```

with

```python
STATUS_KEYS = ["alerts", "blackout", "board", "budget", "config", "counts", "daily", "days", "decisions",
```

In `T/new_product_backlog_factory_cli_test.py`:

In `FactoryCliTest.test_status_head_on_hold_by_a_probe_kind`, replace

```python
                         "factory: on hold (limit): the plan's limit; "
                         "next check at 2026-12-14T16:00:00Z")
```

with

```python
                         "factory: The factory has paused itself because the plan's usage limit "
                         "was reached. It tries again by itself after 2026-12-14 16:00 UTC.")
```

In `FactoryCliTest.test_status_head_on_hold_with_the_probe_switched_off`, replace

```python
                         "factory: on hold (login): refused; "
                         "an item run will test it after 2026-12-14T16:00:00Z")

    def test_status_head_names_the_model_of_a_hold_and_how_it_ends(self):
        hold = {"kind": "login", "since": "2026-12-14T15:00:00Z", "detail": "refused",
                "until": None, "nextProbeAt": "2026-12-14T16:00:00Z", "tries": 1,
                "model": "claude-fable-5-2", "item": "BL-001", "stage": "groom"}
        self.assertEqual(self.lines(state={"hold": hold})[0],
                         'factory: on hold (login, model claude-fable-5-2): refused; '
                         'raised by BL-001 at groom; next check at 2026-12-14T16:00:00Z; '
                         'to end it, take BL-001 out ("factory leave BL-001") or change the '
                         'model its stage uses, then run "factory resume"')
        del hold["item"]                                 # raised by a probe: no item
        self.assertEqual(self.lines(state={"hold": hold})[0],
                         'factory: on hold (login, model claude-fable-5-2): refused; '
                         'next check at 2026-12-14T16:00:00Z; "factory resume" ends it')
        hold["model"] = "--no-such-flag"                 # a hand edit names no model
        self.assertEqual(self.lines(state={"hold": hold})[0],
                         "factory: on hold (login): refused; "
                         "next check at 2026-12-14T16:00:00Z")
```

with

```python
                         "factory: The factory has paused itself because it could not use its "
                         "Claude login (refused). Nothing is built until it can. If you are "
                         "logged out, run claude and type /login. It tries again by itself after "
                         "2026-12-14 16:00 UTC. To check now, run factory doctor with --probe.")

    def test_status_head_names_the_model_of_a_hold_and_how_it_ends(self):
        hold = {"kind": "login", "since": "2026-12-14T15:00:00Z", "detail": "refused",
                "until": None, "nextProbeAt": "2026-12-14T16:00:00Z", "tries": 1,
                "model": "claude-fable-5-2", "item": "BL-001", "stage": "groom"}
        start = ("factory: The factory has paused itself because it could not use its Claude "
                 "login (refused). Nothing is built until it can. If you are logged out, run "
                 "claude and type /login. It tries again by itself after 2026-12-14 16:00 UTC. ")
        self.assertEqual(self.lines(state={"hold": hold})[0], start +
                         "It happened while working on BL-001 with the model claude-fable-5-2. "
                         "To go on without that item, run factory leave BL-001, then factory "
                         "resume. Choosing another model for it and then factory resume works "
                         "too.")
        del hold["item"]                                 # raised by a probe: no item
        self.assertEqual(self.lines(state={"hold": hold})[0], start +
                         "It happened with the model claude-fable-5-2. To try again now, run "
                         "factory resume.")
        hold["model"] = "--no-such-flag"                 # a hand edit names no model
        self.assertEqual(self.lines(state={"hold": hold})[0], start +
                         "To check now, run factory doctor with --probe.")
```

In `FactoryCliTest.test_status_head_on_hold_on_a_model_with_the_probe_switched_off`, replace

```python
                         'factory: on hold (service, model opus): HTTP 529; an item run will '
                         'test it after 2026-12-14T16:00:00Z; "factory resume" ends it')

    def test_status_head_on_hold_by_an_operator_kind(self):
        hold = {"kind": "overage", "since": "2026-12-14T15:00:00Z", "detail": "overage is on",
                "until": None, "nextProbeAt": None, "tries": 1}
        self.assertEqual(self.lines(state={"hold": hold})[0],
                         'factory: on hold (overage): overage is on; '
                         'run "factory resume" when it is fixed')

    def test_status_head_ranks_a_hold_below_running_and_above_an_error(self):
        hold = {"kind": "login", "since": "x", "detail": "d", "until": None,
                "nextProbeAt": "t", "tries": 1}
        head = self.lines(state={"hold": hold, "lastOutcome": "error"})[0]
        self.assertTrue(head.startswith("factory: on hold (login)"), head)
```

with

```python
                         "factory: The factory has paused itself because it could not get an "
                         "answer from Claude's service (HTTP 529). It tries again by itself after "
                         "2026-12-14 16:00 UTC. It happened with the model opus. To try again "
                         "now, run factory resume.")

    def test_status_head_on_hold_by_an_operator_kind(self):
        hold = {"kind": "overage", "since": "2026-12-14T15:00:00Z", "detail": "overage is on",
                "until": None, "nextProbeAt": None, "tries": 1}
        self.assertEqual(self.lines(state={"hold": hold})[0],
                         "factory: The factory has paused itself because its work started to "
                         "spend extra-usage credits. Nothing is built until you have decided "
                         "about that. Then run factory resume.")

    def test_status_head_ranks_a_hold_below_running_and_above_an_error(self):
        hold = {"kind": "login", "since": "x", "detail": "d", "until": None,
                "nextProbeAt": "t", "tries": 1}
        head = self.lines(state={"hold": hold, "lastOutcome": "error"})[0]
        self.assertTrue(head.startswith("factory: The factory has paused itself because it could "
                                        "not use its Claude login (d)."), head)
```

In `T/new_product_backlog_factory_install_test.py`:

In `DoctorTest.test_login_fails_while_the_factory_is_on_hold`, replace

```python
        self.assertTrue(check["detail"].startswith("on hold (connectors): the run loaded gmail"),
                        check["detail"])
```

with

```python
        self.assertTrue(check["detail"].startswith(
            "The factory has paused itself because a run loaded tools it was not given: the run "
            "loaded gmail. Nothing is built until they are gone."), check["detail"])
```

In `ProbeRecordingTest.test_the_login_check_names_the_holds_model_and_how_it_ends`, replace

```python
            'on hold (login, model claude-fable-5-2): x; next check at 2026-12-16T01:00:00Z; '
            '"factory resume" ends it; '), check["detail"])
```

with

```python
            "The factory has paused itself because it could not use its Claude login (x). "),
            check["detail"])
        self.assertIn("It tries again by itself after 2026-12-16 01:00 UTC. It happened with the "
                      "model claude-fable-5-2. To try again now, run factory resume.",
                      check["detail"])
```

In `ProbeRecordingTest.test_the_measured_failures_set_the_same_holds_as_a_ticks_probe`, replace

```python
        self.assertIn("fix the probe's model in the settings", self.doctor()["login"]["detail"])
```

with

```python
        self.assertIn("(haiku) cannot be used: the probe's model haiku does not exist, or this "
                      "account cannot use it. Choose another model in the settings, then run "
                      "factory resume.", self.doctor()["login"]["detail"])
```

In `T/new_product_backlog_factory_tick_test.py`:

In `HoldOnModelTest.test_a_refused_model_holds_until_resume_and_nothing_is_charged`, replace

```python
        self.assertTrue(status.startswith("on hold (login, model fable): "), status)
        self.assertIn(f"raised by {self.a} at groom", status)
        self.assertTrue(status.endswith(f'to end it, take {self.a} out ("factory leave {self.a}") '
                                        'or change the model its stage uses, then run '
                                        '"factory resume"'), status)
```

with

```python
        self.assertTrue(status.startswith("The factory has paused itself because it could not "
                                          "use its Claude login ("), status)
        self.assertTrue(status.endswith(
            f"It happened while working on {self.a} with the model fable. To go on without that "
            f"item, run factory leave {self.a}, then factory resume. Choosing another model for "
            "it and then factory resume works too."), status)
```

In `MeasuredSignalsTest.test_an_item_run_on_a_missing_model_waits_for_the_operator`, replace

```python
                         "on hold (model): " + hold["detail"] + "; fix the model of the groom "
                         'stage in the settings, then run "factory resume"')
```

with

```python
                         "The factory has paused itself because the model it is set to use "
                         "(opus) cannot be used: " + hold["detail"] + ". Choose another model in "
                         "the settings, then run factory resume.")
```

In `MeasuredSignalsTest.test_a_probe_on_a_missing_model_names_the_probes_model`, replace

```python
                         "on hold (model): the probe's model haiku-0 does not exist, or this "
                         "account cannot use it; fix the probe's model in the settings, then "
                         'run "factory resume"')
```

with

```python
                         "The factory has paused itself because the model it is set to use "
                         "(haiku-0) cannot be used: the probe's model haiku-0 does not exist, or "
                         "this account cannot use it. Choose another model in the settings, then "
                         "run factory resume.")
```

In `MeasuredSignalsTest.test_a_job_run_on_a_missing_model_names_its_stage`, replace

```python
            'fix the model of the prioritize stage in the settings, then run "factory resume"'))
```

with

```python
            hold["detail"] + ". Choose another model in the settings, then run factory resume."))
```

In `JobHoldBoundTest.test_the_hold_text_names_the_job_and_how_to_switch_it_off`, replace

```python
                         'on hold (service, model opus): the service returned HTTP 503; raised '
                         'by the prioritize job; next check at 2026-12-14T01:10:00Z; to end it, '
                         'switch the prioritize job off (stages.prioritize.mode "off" in '
                         'factory/config.json) or change its model, then run "factory resume"')
```

with

```python
                         "The factory has paused itself because it could not get an answer from "
                         "Claude's service (the service returned HTTP 503). It tries again by "
                         "itself after 2026-12-14 01:10 UTC. It happened while putting the "
                         "backlog in order with the model opus. To go on without that, set "
                         'stages.prioritize.mode to "off" in factory/config.json or choose '
                         "another model for it, then run factory resume.")
```

In `T/new_product_backlog_factory_build_test.py`:

In `TickTest.run`, replace

```python
                         f'on hold (unverified): {detail}; run "factory resume" when it is fixed')
```

with

```python
                         "The factory has paused itself because it could not confirm that its "
                         f"last run kept to its rules: {detail}. Nothing is built until you have "
                         "checked. Then run factory resume.")
```

- [ ] **Step 3: Run them and see them fail.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_asks_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_ops_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_tick_test.py" -k test_the_hold_text_names_the_job
```

Expected: the first cannot be loaded (`AttributeError: module 'factory_asks' has no attribute 'hold_facts'`); the second has one failure and two errors (`KeyError: 'alerts'`); the third fails on the text.

- [ ] **Step 4: Write the words.** Append to the end of `S/factory_asks.py`, after two empty lines:

```python
# ------------------------------------------------------------ the alerts ----

ALERT_MAX = 500                 # characters of one alert
PROBE_HOLDS = ("limit", "login", "start", "service")
"""The holds the factory ends by itself (factory_governor.PROBE_HOLDS; a test
keeps the two equal, because this module imports no other)."""
NAME_SHOWN = 80                 # characters of an item's name in an alert, as on Telegram
FAMILIES = ("fable", "opus", "sonnet", "haiku")     # factory_governor.FAMILIES, likewise
REASONLESS = "no reason was recorded"
"""What stands where a record holds no reason."""

STAGE_WORDS = {
    "groom": "checking it against the code", "triage": "working out how to build it",
    "questions": "listing what needs an answer", "screen": "sorting its questions",
    "decide": "waiting for your answers", "build": "building it", "verify": "testing it",
    "review": "reviewing it", "merge": "merging it", "docs": "writing its documents",
    "prioritize": "putting the backlog in order",
}
"""A stage, or the daily job, as a person says it. A stage that is not here is
"working on it"."""
NOT_NOW_WORDS = {"build": "Nothing is being built", "verify": "Nothing is being tested",
                 "review": "Nothing is being reviewed"}
BY_WORDS = {"cli": "a command", "editor": "the Factory tab", "telegram": "a Telegram message",
            "file": "a stop file"}
"""Who set a stop, by the word the stop file holds (factory_store.stopped)."""

ALERTS = {
    "hold-login": "The factory has paused itself because it could not use its Claude login "
                  "({detail}). Nothing is built until it can. If you are logged out, run claude "
                  "and type /login.",
    "hold-limit": "The factory has paused itself because the plan's usage limit was reached.",
    "hold-start": "The factory has paused itself because it could not start Claude on this "
                  "computer ({detail}). If it keeps happening, run factory doctor.",
    "hold-service": "The factory has paused itself because it could not get an answer from "
                    "Claude's service ({detail}).",
    "hold-model": "The factory has paused itself because the model it is set to use{model} "
                  "cannot be used: {detail}. Choose another model in the settings, then run "
                  "factory resume.",
    "hold-api-billing": "The factory has paused itself because its work would be charged to an "
                        "API key and not to your plan. Nothing is built until that is fixed. "
                        "Then run factory resume.",
    "hold-overage": "The factory has paused itself because its work started to spend "
                    "extra-usage credits. Nothing is built until you have decided about that. "
                    "Then run factory resume.",
    "hold-connectors": "The factory has paused itself because a run loaded tools it was not "
                       "given: {detail}. Nothing is built until they are gone. Then run factory "
                       "resume.",
    "hold-unverified": "The factory has paused itself because it could not confirm that its last "
                       "run kept to its rules: {detail}. Nothing is built until you have "
                       "checked. Then run factory resume.",
    "hold-other": "The factory has paused itself: {detail}. Nothing is built until it is fixed. "
                  "Then run factory resume.",
    "parked": "{id}{name} has stopped: {doing} failed {times}. Last problem: {reason}. Send it "
              "back with a note, or take it out of the factory.",
    "parked-other": "{id}{name} has stopped: {reason}. Send it back with a note, or take it out of "
                    "the factory.",
    "commit": "The factory could not save its changes to git: {reason}. Nothing is lost; the "
              "changes wait until a commit works.",
    "merge": "The factory could not finish its work on pull requests: {reason}. It tries again "
             "by itself.",
    "not-now": "{opening} for now: {detail}. It starts again by itself once that is gone.",
    "main-behind": "Your copy of the main branch is {count} behind the remote copy, and the "
                   "factory could not bring it up to date: {reason}. Building does not wait for "
                   "this: it starts from the remote copy.",
    "stopped": "The factory is stopped: {by} stopped it. Nothing runs until you resume it.",
    "stopped-everywhere": "Every factory on this computer is stopped: {by} stopped them. Nothing "
                          "runs until you resume them.",
    "off": "The factory is switched off for this project. Nothing runs until it is switched on.",
}
"""Every standing state of the factory as one sentence or two: what is wrong,
and what the reader can do. What stands in a mark is a text code or a tool
wrote for another reader; it is shown as it is and shortened to fit."""

ALERT_CLAUSES = {
    "again": " It tries again by itself after {next}.",
    "item": " It happened while working on {item} with the model {model}. To go on without that "
            "item, run factory leave {item}, then factory resume. Choosing another model for it "
            "and then factory resume works too.",
    "item, no model": " It happened while working on {item}.",
    "job": " It happened while {job} with the model {model}. To go on without that, set "
           "stages.{name}.mode to \"off\" in factory/config.json or choose another model for it, "
           "then run factory resume.",
    "model": " It happened with the model {model}. To try again now, run factory resume.",
    "login": " To check now, run factory doctor with --probe.",
}
"""What an alert for a pause the factory ends by itself adds, in this order:
when it tries again, then the way out that is true for what raised it. A
pause raised on a model may never end by itself, because only that model's
answer ends it."""

ALERT_UNKNOWN = "Something about the factory needs a look. Run factory doctor."

_FAILED = re.compile(r"([a-z]+) failed (\d+) times: (.+)", re.S)    # factory.py, a parked row


def _model(value) -> str:
    """The model a pause names when it is one that could be asked (its name
    holds a known family), else "": what factory._known_model accepts."""
    known = isinstance(value, str) and any(name in value.lower() for name in FAMILIES)
    return _start(store.one_line(value, 1000), 60) if known else ""


def _when(value) -> str:
    """A stored time as a reader takes it in, in UTC as the Factory tab
    shows one; a text that is no time is shown as it is, "" for no text."""
    try:
        return store.parse_iso(value).strftime("%Y-%m-%d %H:%M UTC")
    except (TypeError, ValueError):
        return _start(store.one_line(value, 1000), 40)


def hold_facts(hold) -> dict:
    """The facts of a pause for `alert`, from its record in the state:
    {"detail", "model", "item", "job", "next", "leave"}. What raised it is
    said only for one the factory ends by itself and that names a model: the
    only one that taking the item out, or switching the job off, lets it get
    past. `job` is the daily job whose own run raised it."""
    hold = hold if isinstance(hold, dict) else {}
    ends = isinstance(hold.get("kind"), str) and hold["kind"] in PROBE_HOLDS
    model = _model(hold.get("model")) if ends or hold.get("kind") == "model" else ""
    item, stage = hold.get("item"), hold.get("stage")
    by_item = ends and bool(model) and isinstance(item, str) and bool(item)
    by_job = (ends and bool(model) and item is None and isinstance(stage, str) and bool(stage)
              and stage != "probe" and stage not in core.FACTORY_STAGES)
    return {"detail": hold.get("detail"), "model": model, "item": item if by_item else None,
            "job": stage if by_job else None, "next": hold.get("nextProbeAt") if ends else None,
            "leave": by_item}


def _hold_end(kind, facts) -> str:
    """The clauses of ALERT_CLAUSES a pause's alert ends with: none for one
    only the operator ends, whose own sentence says how."""
    if kind[len("hold-"):] not in PROBE_HOLDS:
        return ""
    model = _model(facts.get("model"))
    item = _start(store.one_line(facts.get("item"), core.PATH_MAX), ID_SHOWN)
    job = _start(store.one_line(facts.get("job"), core.PATH_MAX), ID_SHOWN)
    when, said = _when(facts.get("next")), ""
    if when:
        said += ALERT_CLAUSES["again"].format(next=when)
    if item and model and facts.get("leave") is True:
        said += ALERT_CLAUSES["item"].format(item=item, model=model)
    elif item:
        said += ALERT_CLAUSES["item, no model"].format(item=item)
    elif job and model:
        said += ALERT_CLAUSES["job"].format(job=STAGE_WORDS.get(job, "working on it"), name=job,
                                            model=model)
    elif model:
        said += ALERT_CLAUSES["model"].format(model=model)
    elif kind == "hold-login":
        said += ALERT_CLAUSES["login"]
    return said


def alert(kind, facts, most=ALERT_MAX) -> str:
    """One standing state in ready-made words, at most `most` characters.
    `kind` is a key of ALERTS, `facts` what its marks need; for `parked` and
    `parked-other` alike the reason decides which of the two is said. The
    text in a mark is what is shortened; at ALERT_MAX the way out that stands
    after it is always whole. A kind nobody knows (a state of a later
    release) sends the reader to doctor. Never raises."""
    facts = facts if isinstance(facts, dict) else {}
    found = None
    if kind == "parked" or kind == "parked-other":
        reason = facts.get("reason")
        found = _FAILED.fullmatch(reason) if isinstance(reason, str) else None
        kind = "parked" if found else "parked-other"
    if not (isinstance(kind, str) and kind in ALERTS):
        return ALERT_UNKNOWN
    marks = {}
    text = store.one_line(facts.get("detail") if kind.startswith("hold-") or kind == "not-now"
                          else facts.get("reason"), 1000).strip()
    if kind.startswith("parked"):
        marks["id"] = _start(store.one_line(facts.get("id"), core.PATH_MAX), ID_SHOWN) or "An item"
        name = _start(store.one_line(facts.get("name"), 1000), NAME_SHOWN)
        marks["name"] = f" {name}" if name else ""      # as a person knows it: id and name
    if kind == "parked":
        times = int(found.group(2)[:9])
        marks["doing"] = STAGE_WORDS.get(found.group(1), "working on it")
        marks["times"] = "once" if times == 1 else f"{_number(times)} times"
        text = store.one_line(found.group(3), 1000).strip()
    if kind == "not-now":
        stage = facts.get("stage")
        marks["opening"] = NOT_NOW_WORDS.get(stage if isinstance(stage, str) else None,
                                             "Nothing new is being started")
    if kind == "main-behind":
        count = facts.get("count")
        marks["count"] = _count(count, "commit") if _whole(count) and count else "some way"
    if kind.startswith("stopped"):
        by = _start(store.one_line(facts.get("by"), 1000), 40)
        marks["by"] = BY_WORDS.get(by, by) or "a stop file"
    template = ALERTS[kind]
    if kind.startswith("hold-"):
        model = _model(facts.get("model"))
        marks["model"] = f" ({model})" if model else ""
        marks["end"] = _hold_end(kind, facts)
        template += "{end}"
    mark = next((name for name in ("detail", "reason") if "{" + name + "}" in template), None)
    if text.endswith(".") and not text.endswith(CUT):
        text = text.rstrip(".")     # the sentence has its own full stop
    text = text or REASONLESS
    said = _start(_fill(template, most, mark, lambda room: _start(text, room), **marks), most)
    return said[:1].upper() + said[1:]


def standing(like, most=ALERT_MAX) -> list:
    """Every standing state of a status, as [{"kind", "key", "text", "item"}],
    in the order they are worth reading: switched off, stopped, paused, a
    commit that git refuses, the work on pull requests, main behind, what is
    set aside, and each item that has stopped.

    `like` is what factory.status returns, or the smaller record the notifier
    builds (factory_notify.status_like): only config, state, board and the
    two stops are read. `key` is Telegram's own for a state it sends, so its
    form never changes with the words. Never raises: what has a wrong shape
    is left out."""
    like = like if isinstance(like, dict) else {}
    cfg, state = _rec(like, "config"), _rec(like, "state")
    found = []

    def add(kind, key, facts, item=None):
        found.append({"kind": kind, "key": key, "text": alert(kind, facts, most), "item": item})

    if cfg.get("enabled") is False:
        add("off", "off", {})
    own, machine = _rec(like, "stopped"), _rec(like, "stoppedEverywhere")
    if own and own.get("everywhere") is not True:
        add("stopped", "stopped", own)
    if machine or own.get("everywhere") is True:
        add("stopped-everywhere", "stopped-everywhere", machine or own)
    hold = _rec(state, "hold")
    if hold:
        kind = hold.get("kind")
        name = f"hold-{kind}" if isinstance(kind, str) and f"hold-{kind}" in ALERTS else "hold-other"
        add(name, f"hold:{kind}:{hold.get('since')}", hold_facts(hold))
    for kind, name in (("commit", "commitFailed"), ("merge", "mergeError")):
        fault = _rec(state, name)
        if fault:
            since = fault.get("since") or (fault.get("at") if kind == "commit" else None)
            add(kind, f"{kind}:{since}" if since else kind, fault)
    behind = _rec(state, "mainBehind")
    if behind and _rec(cfg, "git").get("sync") not in (None, "off"):
        add("main-behind", "main-behind", {"count": behind.get("by"),
                                           "reason": behind.get("reason")})
    aside = _rec(state, "notNow")
    for stage in sorted(name for name in aside if isinstance(name, str)):
        if isinstance(aside[stage], dict):
            add("not-now", f"not-now:{stage}", {"stage": stage,
                                                "detail": aside[stage].get("detail")})
    for entry in _dicts(_rec(like, "board").get("parked")):
        item = entry.get("id") if isinstance(entry.get("id"), str) else None
        reason = entry.get("parkedReason")
        kind = "parked" if isinstance(reason, str) and _FAILED.fullmatch(reason) else "parked-other"
        add(kind, f"parked:{entry.get('id')}:{entry.get('stageSince')}",
            {"id": item, "name": entry.get("name"), "reason": reason}, item)
    return found
```

- [ ] **Step 5: Use them in `S/factory.py`.**

In `S/factory.py`:

In `hold_summary`, replace

```python
    """One line for `factory status` and `doctor`: the hold, the model it was
    raised on and the item run that raised it, and how it ends. For a hold an
    item run raised on a model, `resume` alone only retries: the same item
    raises it again if its model never answers, so the exit names the item.
    For one a job's run raised, the exit is switching the job off."""
    item, stage = hold.get("item"), hold.get("stage")
    if hold.get("kind") == "model":     # the operator fixes the config, then resumes
        where = (f"the model of the {stage} stage" if isinstance(stage, str) and stage
                 else "the probe's model")
        return (f"on hold (model): {hold.get('detail')}; fix {where} in the settings, "
                'then run "factory resume"')
    model = held_model(hold)
    by_item = bool(model) and isinstance(item, str) and bool(item)
    job = _hold_job(hold) if model else None
    text = f"on hold ({hold.get('kind')}" + (f", model {model}" if model else "") + \
        f"): {hold.get('detail')}"
    if hold.get("kind") not in governor.PROBE_HOLDS:
        return text + '; run "factory resume" when it is fixed'
    if by_item:
        text += f"; raised by {item} at {stage}"
    elif job:
        text += f"; raised by the {job} job"
    if cfg["probe"]["enabled"]:
        text += f"; next check at {hold.get('nextProbeAt')}"
    else:                           # nothing probes: an item run tests it
        text += f"; an item run will test it after {hold.get('nextProbeAt')}"
    if by_item:
        return text + (f'; to end it, take {item} out ("factory leave {item}") or change the '
                       'model its stage uses, then run "factory resume"')
    if job:
        return text + (f'; to end it, switch the {job} job off (stages.{job}.mode "off" in '
                       'factory/config.json) or change its model, then run "factory resume"')
    return text + ('; "factory resume" ends it' if model else "")
```

with

```python
    """The sentence for a hold (asks.ALERTS), for `factory status` and
    `doctor`: why the factory paused itself, when it tries again and how the
    pause ends. For a hold an item's run raised on a model, `resume` alone
    only retries: the same item raises it again if its model never answers,
    so the sentence names the item. For one a job's run raised, the way out
    is switching the job off. (`cfg` is not read today: with the probe
    switched off an item's run makes the next try, at the same time.)"""
    kind = hold.get("kind") if isinstance(hold, dict) else None
    known = isinstance(kind, str) and f"hold-{kind}" in asks.ALERTS
    return asks.alert(f"hold-{kind}" if known else "hold-other", asks.hold_facts(hold))
```

In `_held_key`, replace

```python
    return None


def _hold_job(hold):
    """The job whose own run raised this hold, else None."""
    key = _held_key(hold.get("item"), hold.get("stage"))
    return key[len(JOB_KEY):] if key is not None and key.startswith(JOB_KEY) else None
```

with

```python
    return None
```

In `status`, replace

```python
    passes through factory_git.cut_paths. The config is returned as it is:
```

with

```python
    passes through factory_git.cut_paths. `alerts` is asks.standing of all
    this: every standing state in ready-made words, for the tab and the
    command line alike. The config is returned as it is:
```

In `status`, replace

```python
            out[key] = _no_paths(out[key])
```

with

```python
            out[key] = _no_paths(out[key])
    # Last: the texts it reads have their paths cut, but for a parked item's name.
    out["alerts"] = _no_paths(asks.standing(out))
```

Then check that nothing else used the function that went: `grep -rn "_hold_job" skills tests` prints nothing.

- [ ] **Step 6: Run the tests.** The CLI, tick and server modules take between half a minute and a minute and a half each. The build module takes about five minutes: run the one class of it that quotes the text.

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_asks_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_modules_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_ops_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_cli_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_install_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_tick_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_server_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_build_test.py" -k nobody_measured
```

Expected: `OK` for each (137 tests in the first).

- [ ] **Step 7: Commit.**

```bash
git add -- skills/new-product-backlog/scripts/factory_asks.py skills/new-product-backlog/scripts/factory.py tests/new_product_backlog_factory_asks_test.py tests/new_product_backlog_factory_ops_test.py tests/new_product_backlog_server_test.py tests/new_product_backlog_factory_cli_test.py tests/new_product_backlog_factory_install_test.py tests/new_product_backlog_factory_tick_test.py tests/new_product_backlog_factory_build_test.py
git commit -m "feat(factory): every standing state of the factory is one ready-made sentence

- factory_asks.ALERTS says what is wrong and what the reader can do, without factory words
- factory_asks.standing lists them for a status, keyed as Telegram keys them
- the text of a hold comes from the table, and the status sends the list as alerts

Co-Authored-By: <your own model> <noreply@anthropic.com>" -- skills/new-product-backlog/scripts/factory_asks.py skills/new-product-backlog/scripts/factory.py tests/new_product_backlog_factory_asks_test.py tests/new_product_backlog_factory_ops_test.py tests/new_product_backlog_server_test.py tests/new_product_backlog_factory_cli_test.py tests/new_product_backlog_factory_install_test.py tests/new_product_backlog_factory_tick_test.py tests/new_product_backlog_factory_build_test.py
```

### Task 9: The alert readers in Python

**Files:**

- Modify: `S/backlog.py` (`_factory_lines`, `_main_line`)
- Modify: `S/factory_install.py` (the imports; `_not_now_check`; `_merge_fault`; `_main_check`; the `login` and `commit` lines of `doctor`)
- Modify: `S/factory_notify.py` (`REASON_MAX`'s comment; `FAULT_MAX`, new; `HELD_END`, which goes; `_standing` and `_hold_key`, new; `alerts`; `_faults`; `digest_text`)
- Test: `T/new_product_backlog_factory_cli_test.py`, `T/new_product_backlog_factory_tick_test.py` (`test_factory_status_prints_the_last_failure`), `T/new_product_backlog_factory_install_test.py`, `T/new_product_backlog_factory_notify_test.py`

**Interfaces:**

- Consumes, from Task 8: `asks.alert(kind, facts, most=ALERT_MAX) -> str`; `asks.standing(like, most=ALERT_MAX) -> list` of `{"kind", "key", "text", "item"}` (`like` needs only `config`, `state`, `board` and the two stops, so `factory_notify.status_like`'s record will do); `asks.ALERT_MAX = 500`; `asks.ALERT_UNKNOWN`; `status["alerts"]`; `factory.hold_summary(hold, cfg)`, already the sentence.
- Produces: `factory_notify._faults(like, said) -> [(short, full)]`; `factory_notify._standing(like, most) -> {key: sentence}`; `backlog._main_line(status)` keeps its signature. `factory_notify.HELD_END` no longer exists.

**What this does and why.** The spec's "Alerts": "the same words everywhere". The command line, doctor, Telegram's alerts and the digest stop making sentences of their own and print the ones of Task 8. What only one surface says stays outside the sentence: since when, when it was last checked, when git last refused, doctor's advice, the name of the remote.

**What must not change.**

- The lines for states that are not in `ALERTS`: running, a failed last tick, a blackout window, waiting, idle, the probe, the account, `prs:`, `items:`. Their order too.
- On Telegram: which states are sent (a pause the factory ends by itself is still never sent), every key, `MARKED_AFTER_QUIET`, the once-per-state rule, and every text at the detail `minimal`. A key that changed would send every standing alert again on the upgrade.
- In the digest: its form, the order (the hold, the faults, then the rest), `DIGEST_MAX`, and that a cut never takes the hold or a fault. That is why a sentence there holds `FAULT_MAX` (300) characters and not 500, and why a parked item stays one short line: its reason was told by its own alert.
- In doctor: which lines fail and which are notes.
- What is printed goes through `backlog._shown`; what doctor says of a file's text through `fgit.clean`; what Telegram is sent through `plain`. `plain` breaks links and mentions, which makes a text longer: it runs after the sentence was fitted, with room to spare, so it can never cut the end, which says what to do.

#### The command line

- [ ] **Step 1: Move the tests.**

In `T/new_product_backlog_factory_cli_test.py`:

In `FactoryCliTest`, replace

```python
class FactoryCliTest(_Cli):

    def test_status_on_a_fresh_project(self):
        self.assertEqual(self.ok("status").splitlines(), [
            "factory: off", "last tick: never", "login probe: not run yet",
```

with

```python
OFF_LINE = ("factory: The factory is switched off for this project. Nothing runs until it is "
            "switched on.")
STOPPED = "The factory is stopped: a command stopped it. Nothing runs until you resume it."
ALL_STOPPED = ("Every factory on this computer is stopped: a Telegram message stopped them. "
               "Nothing runs until you resume them.")


class FactoryCliTest(_Cli):

    def test_status_on_a_fresh_project(self):
        self.assertEqual(self.ok("status").splitlines(), [
            OFF_LINE, "last tick: never", "login probe: not run yet",
```

In `FactoryCliTest.test_status_names_the_machine_stop_beside_the_projects_own`, replace

```python
        everywhere = ("stop: stopped by telegram (the stop applies to every factory on this "
                      "computer)")
        lines = self.ok("status").splitlines()
        self.assertEqual(lines[0], "factory: stopped by cli")
        self.assertIn(everywhere, lines)
        self.ok("disable")                                  # switched off: both are said
        lines = self.ok("status").splitlines()
        self.assertEqual(lines[:3], ["factory: off", "stop: stopped by cli", everywhere])
```

with

```python
        everywhere = "stop: " + ALL_STOPPED
        lines = self.ok("status").splitlines()
        self.assertEqual(lines[:2], ["factory: " + STOPPED, everywhere])
        self.ok("disable")                                  # switched off: both are said
        lines = self.ok("status").splitlines()
        self.assertEqual(lines[:3], [OFF_LINE, "stop: " + STOPPED, everywhere])
```

In `FactoryCliTest.test_status_names_each_stage_set_aside`, replace

```python
            f"not now: build: fetch: the remote could not be reached (since {began})",
            "not now: docs: x: no time",
            f"not now: merge: gh: no login (since {began}; not checked since {began})",
            f"not now: verify: setup: npm ci failed: [2Jgone (since {began}; not checked "
            f"since {long_ago})"])
```

with

```python
            "not now: Nothing is being built for now: the remote could not be reached. It starts "
            f"again by itself once that is gone. (since {began})",
            "not now: Nothing new is being started for now: no time. It starts again by itself "
            "once that is gone.",
            "not now: Nothing new is being started for now: no login. It starts again by itself "
            f"once that is gone. (since {began}; not checked since {began})",
            "not now: Nothing is being tested for now: npm ci failed: [2Jgone. It starts again by "
            f"itself once that is gone. (since {began}; not checked since {long_ago})"])
```

In `FactoryCliTest.test_stop_and_resume`, replace

```python
        self.assertEqual(self.ok("status").splitlines()[0], "factory: stopped by cli")
```

with

```python
        self.assertEqual(self.ok("status").splitlines()[0], "factory: " + STOPPED)
```

In `FactoryCliTest.test_a_stop_for_every_factory_is_shown_and_resumed`, replace

```python
        self.assertEqual(self.ok("status").splitlines()[0],
                         "factory: stopped by telegram (the stop applies to every factory on "
                         "this computer)")
```

with

```python
        self.assertEqual(self.ok("status").splitlines()[0], "factory: " + ALL_STOPPED)
```

In `FactoryTelegramCliTest.test_factory_status_cleans_the_stop_files_words`, replace

```python
        self.assertEqual(head, "factory: stopped by tele [31mgram (the stop applies to every "
                               "factory on this computer)")
```

with

```python
        self.assertEqual(head, "factory: Every factory on this computer is stopped: tele "
                               "[31mgram stopped them. Nothing runs until you resume them.")
```

In `FactoryTelegramCliTest.test_factory_status_names_only_the_machine_stop_once_while_enabled`, replace

```python
        self.assertEqual(lines[0], "factory: stopped by telegram (the stop applies to every "
                                   "factory on this computer)")
```

with

```python
        self.assertEqual(lines[0], "factory: " + ALL_STOPPED)
```

In `FactoryTelegramCliTest.test_factory_status_names_a_stop_for_every_factory_while_switched_off`, replace

```python
        self.assertEqual(lines[:2], ["factory: off",
                                     "stop: stopped by telegram (the stop applies to every "
                                     "factory on this computer)"])
```

with

```python
        self.assertEqual(lines[:2], [OFF_LINE, "stop: " + ALL_STOPPED])
```

In `FactoryPrsCliTest.test_the_main_line_when_main_is_behind`, replace

```python
        for by, words in ((3, " by 3 commits"), (1, " by 1 commit"), (None, "")):
            with self.subTest(by=by):
                self.state(mainBehind={"by": by, "since": "2026-12-22T09:00:00Z",
                                       "reason": "a merge is in progress here"})
                self.assertEqual(self.ok("prs").splitlines(), [
                    "no pull requests",
                    f"main: behind origin/main{words} (a merge is in progress here)"])
```

with

```python
        for by, words in ((3, "3 commits"), (1, "1 commit"), (None, "some way")):
            with self.subTest(by=by):
                self.state(mainBehind={"by": by, "since": "2026-12-22T09:00:00Z",
                                       "reason": "a merge is in progress here"})
                self.assertEqual(self.ok("prs").splitlines(), [
                    "no pull requests",
                    f"main: Your copy of the main branch is {words} behind the remote copy, and "
                    "the factory could not bring it up to date: a merge is in progress here. "
                    "Building does not wait for this: it starts from the remote copy."])
```

In `HostileTextTest.test_nothing_printed_holds_a_path_or_a_control_character`, replace

```python
                         "main: behind origin/main by 2 commits (could not merge …/index)")
        status = self.ok("status").splitlines()
        self.assertIn("merge: gh failed: …/x.log [31m", status)
```

with

```python
                         "main: Your copy of the main branch is 2 commits behind the remote copy, "
                         "and the factory could not bring it up to date: could not merge "
                         "…/index. Building does not wait for this: it starts from the remote "
                         "copy.")
        status = self.ok("status").splitlines()
        self.assertIn("merge: The factory could not finish its work on pull requests: gh failed: "
                      "…/x.log [31m. It tries again by itself.", status)
```

In `FactoryStatusPullRequestLinesTest.test_the_main_line`, replace

```python
                         ["main: behind origin/main by 4 commits (the merge stopped on a "
                          "conflict)"])
```

with

```python
                         ["main: Your copy of the main branch is 4 commits behind the remote "
                          "copy, and the factory could not bring it up to date: the merge "
                          "stopped on a conflict. Building does not wait for this: it starts "
                          "from the remote copy."])
        [alert] = self.status()["alerts"][1:]           # the same words, after `off`
        self.assertEqual(self.lines("main:"), ["main: " + alert["text"]])
```

In `FactoryStatusPullRequestLinesTest.test_the_merge_line`, replace

```python
        self.assertEqual(self.lines("merge:"), ["merge: BL-001: HTTP 502: Bad Gateway"])
```

with

```python
        self.assertEqual(self.lines("merge:"), [
            "merge: The factory could not finish its work on pull requests: BL-001: HTTP 502: Bad "
            "Gateway. It tries again by itself."])
```

In `FactoryStatusPullRequestLinesTest.test_the_lines_come_before_the_items_line`, replace

```python
                                      "merge: down", "items: merge 1"])
```

with

```python
                                      "merge: The factory could not finish its work on pull "
                                      "requests: down. It tries again by itself.",
                                      "items: merge 1"])
```

In `T/new_product_backlog_factory_tick_test.py`:

In `CommitFailedTest.test_factory_status_prints_the_last_failure`, replace

```python
        self.assertTrue(any(line.startswith("commit: FAILED") and "lint: refused" in line
                            for line in lines), lines)
```

with

```python
        [line] = [line for line in lines if line.startswith("commit: ")]
        self.assertTrue(line.startswith("commit: The factory could not save its changes to git: "),
                        line)
        self.assertIn("lint: refused", line)
        self.assertTrue(line.endswith("Nothing is lost; the changes wait until a commit works. "
                                      f"(last refused at {store.iso(NOW)})"), line)
```

- [ ] **Step 2: Run them and see them fail.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_cli_test.py"
```

Expected: `FAILED (failures=15)`: each prints today's text (`factory: off`, `factory: stopped by cli`, `main: behind origin/main by 3 commits (...)`).

- [ ] **Step 3: Write the code.**

In `S/backlog.py`:

In `_factory_lines`, replace

```python
    the items."""
    import factory
    cfg, state = status["config"], status["state"]
    run = state.get("run")
    if not cfg["enabled"]:
        head = "off"
    elif status["stopped"]:
        head = factory.stop_summary(status["stopped"])
    elif run and not factory.failed_past_a_run(state):
        head = f"running {run['stage']}" + (f" for {run['item']}" if run.get("item") else "")
    elif state.get("hold"):
        head = factory.hold_summary(state["hold"], cfg)
```

with

```python
    the items. A standing state (off, stopped, paused, a refused commit, a
    stage set aside, the work on pull requests, main behind) is said in the
    ready-made sentence the tab shows too (status()'s `alerts`)."""
    import factory
    cfg, state = status["config"], status["state"]
    run = state.get("run")
    said = {alert["key"]: _shown(alert["text"]) for alert in status["alerts"]}

    def sentence(kind):     # the one state of a kind: "" when there is none
        return next((text for key, text in said.items() if key.split(":")[0] == kind), "")

    if not cfg["enabled"]:
        head = sentence("off")
    elif status["stopped"]:
        head = sentence("stopped") or sentence("stopped-everywhere")
    elif run and not factory.failed_past_a_run(state):
        head = f"running {run['stage']}" + (f" for {run['item']}" if run.get("item") else "")
    elif state.get("hold"):
        head = sentence("hold")
```

In `_factory_lines`, replace

```python
    if status["stopped"] and head != factory.stop_summary(status["stopped"]):
        lines.append("stop: " + factory.stop_summary(status["stopped"]))
    machine = status.get("stoppedEverywhere")
    if machine and not status["stopped"].get("everywhere"):
        # The project's own stop is named first: the machine's is said here.
        lines.append("stop: " + factory.stop_summary(dict(machine, everywhere=True)))
```

with

```python
    for text in (sentence("stopped"), sentence("stopped-everywhere")):
        if text and text != head:       # each stop the head does not name, the project's first
            lines.append(f"stop: {text}")
```

In `_factory_lines`, replace

```python
    failed = state.get("commitFailed")
    if failed:
        lines.append(f"commit: FAILED at {failed.get('at')}: {failed['reason']} (the backlog's "
                     "changes stay uncommitted until a launcher commit succeeds)")
    for stage, record in sorted((status.get("notNow") or {}).items()):
        lines.append(f"not now: {_shown(stage)}: {_shown(record.get('check'))}: "
                     f"{_shown(record.get('detail'))}" + _not_now_times(record))
```

with

```python
    if sentence("commit"):
        lines.append(f"commit: {sentence('commit')} (last refused at "
                     f"{_shown(state['commitFailed'].get('at'))})")
    for stage, record in sorted((status.get("notNow") or {}).items()):
        lines.append(f"not now: {said.get(f'not-now:{stage}', '')}" + _not_now_times(record))
```

In `_factory_lines`, replace

```python
    error = status.get("mergeError")
    if isinstance(error, dict) and error.get("reason"):
        lines.append(f"merge: {_shown(error['reason'])}")
```

with

```python
    if sentence("merge"):
        lines.append(f"merge: {sentence('merge')}")
```

In `_main_line`, replace

```python
    """`main: behind <remote>/<branch> by <n> commits (<reason>)` while
    local main is marked behind (status' main.behind; None while git.sync is
    off), without the count when git could not count."""
    behind = (status.get("main") or {}).get("behind")
    if not isinstance(behind, dict):
        return []
    git = status["config"]["git"]
    by = behind.get("by")
    count = f" by {by} commit{'' if by == 1 else 's'}" if type(by) is int else ""
    return [f"main: behind {_shown(git['remote'])}/{_shown(git['branch'])}{count} "
            f"({_shown(behind.get('reason'))})"]
```

with

```python
    """The `main:` line while local main is marked behind (status'
    main.behind; None while git.sync is off): the sentence `alerts` holds
    for it. Built here from the record, because `factory prs` prints this
    line too and computes no whole status."""
    import factory_asks
    behind = (status.get("main") or {}).get("behind")
    if not isinstance(behind, dict):
        return []
    return ["main: " + _shown(factory_asks.alert("main-behind", {
        "count": behind.get("by"), "reason": behind.get("reason")}))]
```

- [ ] **Step 4: Run the tests.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_cli_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_tick_test.py" -k test_factory_status_prints_the_last_failure
```

Expected: `OK` for both.

- [ ] **Step 5: Commit.**

```bash
git add -- skills/new-product-backlog/scripts/backlog.py tests/new_product_backlog_factory_cli_test.py tests/new_product_backlog_factory_tick_test.py
git commit -m "feat(factory): factory status prints the ready-made sentence of each standing state

- off, stopped, paused, a refused commit, a stage set aside, the work on pull requests, main behind
- since when and when it was last checked stay beside the sentence

Co-Authored-By: <your own model> <noreply@anthropic.com>" -- skills/new-product-backlog/scripts/backlog.py tests/new_product_backlog_factory_cli_test.py tests/new_product_backlog_factory_tick_test.py
```

#### Doctor

- [ ] **Step 6: Move the tests.**

In `T/new_product_backlog_factory_install_test.py`:

In `DoctorTest.test_a_launcher_commit_that_failed_fails_the_commit_line`, replace

```python
        self.assertIn("lint: refused", check["detail"])
        self.assertIn("2026-12-14T15:00:00Z", check["detail"])
```

with

```python
        self.assertEqual(check["detail"],
                         "The factory could not save its changes to git: lint: refused. Nothing "
                         "is lost; the changes wait until a commit works. Last refused at "
                         "2026-12-14T15:00:00Z. Check the project's git hooks and commit signing "
                         "under launchd")
```

In `BuildDoctorTest.test_a_standing_merge_fault_fails_the_gh_line`, replace

```python
        self.assertEqual(check["detail"], "gh is logged in and sees owner/repo; the merge "
                         "step's fault since 2026-12-22T08:00:00Z: gh: HTTP 502")
```

with

```python
        self.assertEqual(check["detail"], "gh is logged in and sees owner/repo; The factory "
                         "could not finish its work on pull requests: gh: HTTP 502. It tries "
                         "again by itself. (since 2026-12-22T08:00:00Z)")
```

In `BuildDoctorTest.test_one_pull_requests_fault_is_a_note`, replace

```python
        self.assertEqual(check["detail"], "gh is logged in and sees owner/repo; the merge "
                         "step's fault since 2026-12-22T08:00:00Z: BL-004: the pull request "
                         "is not mergeable")
        self.run.gh_auth = (1, "", "You are not logged into any GitHub hosts.\n")
        check = self.line("gh")
        self.assertFalse(check["ok"])               # the login fails it, not the note
        self.assertTrue(check["detail"].endswith("BL-004: the pull request is not mergeable"))
```

with

```python
        self.assertEqual(check["detail"], "gh is logged in and sees owner/repo; The factory "
                         "could not finish its work on pull requests: BL-004: the pull request "
                         "is not mergeable. It tries again by itself. (since "
                         "2026-12-22T08:00:00Z)")
        self.run.gh_auth = (1, "", "You are not logged into any GitHub hosts.\n")
        check = self.line("gh")
        self.assertFalse(check["ok"])               # the login fails it, not the note
        self.assertIn("BL-004: the pull request is not mergeable. It tries", check["detail"])
```

In `BuildDoctorTest.test_main_behind_fails`, replace

```python
        self.assertEqual(check["detail"], "main is behind origin/main by 3 commits: the merge "
                                          "would conflict")
        self.set_state(mainBehind={"by": 1, "since": "x", "reason": "r"})
        self.assertIn("by 1 commit: r", self.line("main")["detail"])
        self.set_state(mainBehind={"by": None, "since": "x", "reason": "r"})
        self.assertIn("by an unknown number of commits: r", self.line("main")["detail"])
```

with

```python
        self.assertEqual(check["detail"],
                         "Your copy of the main branch is 3 commits behind the remote copy, and "
                         "the factory could not bring it up to date: the merge would conflict. "
                         "Building does not wait for this: it starts from the remote copy. The "
                         "remote copy is origin/main")
        self.set_state(mainBehind={"by": 1, "since": "x", "reason": "r"})
        self.assertIn("is 1 commit behind the remote copy", self.line("main")["detail"])
        self.set_state(mainBehind={"by": None, "since": "x", "reason": "r"})
        self.assertIn("is some way behind the remote copy", self.line("main")["detail"])
```

In `BuildDoctorTest.test_a_stage_set_aside_is_a_note`, replace

```python
        self.assertEqual(check["detail"], "build is set aside since 2026-12-22T08:00:00Z "
                                          "(setup): npm ci failed in \u2026/x: nothing runs "
                                          "at that stage until the reason is gone")
```

with

```python
        self.assertEqual(check["detail"],
                         "Nothing is being built for now: npm ci failed in \u2026/x. It starts "
                         "again by itself once that is gone. (since 2026-12-22T08:00:00Z)")
```

In `BuildDoctorTest.test_long_texts_keep_their_end`, replace

```python
        self.assertTrue(self.line("main")["detail"].endswith("docs/guide.md"))
```

with

```python
        self.assertIn("docs/guide.md. Building does not wait", self.line("main")["detail"])
```

- [ ] **Step 7: Run them and see them fail.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_install_test.py"
```

Expected: `FAILED (failures=6)`, each on the old text.

- [ ] **Step 8: Write the code.**

In `S/factory_install.py`:

Replace

```python
import factory
import factory_build
```

with

```python
import factory
import factory_asks as asks
import factory_build
```

In `_not_now_check`, replace

```python
    line can be ok. No line when nothing is set aside."""
```

with

```python
    line can be ok. The sentence is the tab's and the command line's
    (asks.alert). No line when nothing is set aside."""
```

In `_not_now_check`, replace

```python
        notes.append(f"{fgit.clean(stage, 40)} is set aside"
                     + (f" since {fgit.clean(since, 40)}" if isinstance(since, str) else "")
                     + f" ({fgit.clean(record.get('check'), 40)}): "
                     + fgit.clean(record.get("detail") or "no reason was given", 200)
                     + ": nothing runs at that stage until the reason is gone")
    if notes:
        add("not now", True, "; ".join(notes), note=True)
```

with

```python
        notes.append(fgit.clean(asks.alert("not-now", {"stage": stage,
                                                       "detail": record.get("detail")}),
                                asks.ALERT_MAX)
                     + (f" (since {fgit.clean(since, 40)})" if isinstance(since, str) else ""))
    if notes:
        add("not now", True, " ".join(notes), note=True)
```

In `_merge_fault`, replace

```python
    """The merge step's standing fault as (text, its own item's) or None.
    factory_merge names a fault that is one item's "<id>: ..." (settled item
    30); any other (GitHub, the network, the login, the remote) stops the
    step for every item."""
    error = state.get("mergeError") if isinstance(state, dict) else None
    if not isinstance(error, dict) or not error.get("reason"):
        return None
    reason = store.one_line(error["reason"], TEXT_SHOWN)
    head = re.match(r"(BL-\d{3,}): ", reason)
    return (f"the merge step's fault since {store.one_line(error.get('since'), 32)}: "
            f"{fgit.clean(reason)}", bool(head and core.ID_RE.fullmatch(head.group(1))))
```

with

```python
    """The merge step's standing fault as (its sentence and since when, its
    own item's) or None. factory_merge names a fault that is one item's "<id>: ..." (settled item
    30); any other (GitHub, the network, the login, the remote) stops the
    step for every item."""
    error = state.get("mergeError") if isinstance(state, dict) else None
    if not isinstance(error, dict) or not error.get("reason"):
        return None
    head = re.match(r"(BL-\d{3,}): ", store.one_line(error["reason"], TEXT_SHOWN))
    said = fgit.clean(asks.alert("merge", {"reason": error["reason"]}), asks.ALERT_MAX)
    return (f"{said} (since {store.one_line(error.get('since'), 32)})",
            bool(head and core.ID_RE.fullmatch(head.group(1))))
```

In `_main_check`, replace

```python
        by = behind.get("by")
        count = (f"by {_plural(by, 'commit', 'commits')}"
                 if isinstance(by, int) and not isinstance(by, bool)
                 else "by an unknown number of commits")
        reason = fgit.clean(store.one_line(behind.get("reason"), TEXT_SHOWN)
                            or "git did not say why")
        problems.append(f"main is behind {where} {count}: {reason}")
```

with

```python
        problems.append(fgit.clean(asks.alert("main-behind", {
            "count": behind.get("by"), "reason": behind.get("reason")}), asks.ALERT_MAX)
            + f" The remote copy is {where}")
```

In `add`, replace

```python
        ok, detail = False, factory.hold_summary(hold, cfg) + "; " + detail
    add("login", ok, detail)

    failed = state.get("commitFailed")
    if failed:
        add("commit", False,
            f"the launcher's last commit was refused at {failed.get('at')}: {failed['reason']}; "
            "the backlog's changes stay uncommitted until one succeeds (check the project's "
            "git hooks and commit signing under launchd)")
```

with

```python
        ok, detail = False, factory.hold_summary(hold, cfg) + " " + detail
    add("login", ok, detail)

    failed = state.get("commitFailed")
    if failed:
        add("commit", False,
            asks.alert("commit", {"reason": failed.get("reason")})
            + f" Last refused at {failed.get('at')}. Check the project's git hooks and commit "
              "signing under launchd")
```

- [ ] **Step 9: Run the tests.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_install_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_modules_test.py"
```

Expected: `OK` for both.

- [ ] **Step 10: Commit.**

```bash
git add -- skills/new-product-backlog/scripts/factory_install.py tests/new_product_backlog_factory_install_test.py
git commit -m "feat(factory): doctor says each standing state in the same sentence, then its own advice

- the hold, the refused commit, a stage set aside, the merge step and main behind

Co-Authored-By: <your own model> <noreply@anthropic.com>" -- skills/new-product-backlog/scripts/factory_install.py tests/new_product_backlog_factory_install_test.py
```

#### Telegram's alerts and the digest

- [ ] **Step 11: Move the tests and add three.** `test_every_alert_says_the_sentence_of_the_same_key_as_the_tab` ties the two lists by their keys; `test_every_standing_state_at_its_longest_is_in_the_digest` holds the digest's bound.

In `T/new_product_backlog_factory_notify_test.py`:

In `AlertsTest.test_a_parked_item`, replace

```python
                                 "proj: BL-007 Import is parked (it was at triage): triage "
                                 "failed 3 times: see \u2026/result.json."})

    def test_an_operator_hold_and_not_a_probe_hold(self):
        held = a_state(hold={"kind": "connectors", "since": SINCE,
                             "detail": "the run had an MCP server it was not given"})
        self.assertEqual(notify.alerts(board_like([], held)), {
            f"hold:connectors:{SINCE}": "proj: the factory is held: connectors. The run had an "
                                        "MCP server it was not given. Nothing runs until you "
                                        "fix it and press Resume."})
```

with

```python
                                 "proj: BL-007 Import has stopped: working out how to build it "
                                 "failed 3 times. Last problem: see \u2026/result.json. Send it back "
                                 "with a note, or take it out of the factory."})

    def test_an_operator_hold_and_not_a_probe_hold(self):
        held = a_state(hold={"kind": "connectors", "since": SINCE,
                             "detail": "the run had an MCP server it was not given"})
        self.assertEqual(notify.alerts(board_like([], held)), {
            f"hold:connectors:{SINCE}": "proj: The factory has paused itself because a run "
                                        "loaded tools it was not given: the run had an MCP "
                                        "server it was not given. Nothing is built until they "
                                        "are gone. Then run factory resume."})
```

In `AlertsTest.test_an_unverified_hold_for_an_unmeasured_stream_says_its_cause_and_its_exit`, replace

```python
                    f"hold:unverified:{SINCE}": f"proj: the factory is held: unverified. "
                                                f"{detail}. Nothing runs until you fix it and "
                                                "press Resume."})

    def test_a_failed_commit(self):
        failed = a_state(commitFailed={"at": SINCE, "reason": "hook /repo/.git/hooks/pre-commit "
                                                              "exited 1"})
        self.assertEqual(notify.alerts(board_like([], failed)), {
            f"commit:{SINCE}": "proj: a commit failed: hook \u2026/pre-commit exited 1."})
```

with

```python
                    f"hold:unverified:{SINCE}": "proj: The factory has paused itself because "
                                                "it could not confirm that its last run kept to "
                                                f"its rules: {detail}. Nothing is built until "
                                                "you have checked. Then run factory resume."})

    def test_a_failed_commit(self):
        failed = a_state(commitFailed={"at": SINCE, "reason": "hook /repo/.git/hooks/pre-commit "
                                                              "exited 1"})
        self.assertEqual(notify.alerts(board_like([], failed)), {
            f"commit:{SINCE}": "proj: The factory could not save its changes to git: hook "
                               "\u2026/pre-commit exited 1. Nothing is lost; the changes wait "
                               "until a commit works."})

    def test_every_alert_says_the_sentence_of_the_same_key_as_the_tab(self):
        # A long text with links in it: it is shortened, and what to do is whole.
        long = "see https://a.example/b @me " * 60
        state = a_state(hold={"kind": "model", "since": SINCE, "detail": long},
                        commitFailed={"at": SINCE, "since": RAISED, "reason": long},
                        mergeError={"since": RAISED, "reason": long})
        parked = item("BL-007", "Import", stage="parked", parkedReason=f"build failed 3 times: {long}")
        like = board_like([parked], state)
        found = notify.alerts(like)
        said = {alert["key"]: alert["text"] for alert in notify.asks.standing(like)}
        self.assertEqual(set(found), set(said))
        ends = {"hold": "then run factory resume.", "commit": "wait until a commit works.",
                "merge": "tries again by itself.", "parked": "take it out of the factory."}
        for key, text in found.items():
            with self.subTest(key=key):
                self.assertEqual(text, "proj: " + notify.plain(said[key], 5000))
                self.assertTrue(text.endswith(ends[key.split(":")[0]]), text)
                self.assertNotIn("https:/", text)
                self.assertLessEqual(units(text), notify.MESSAGE_MAX)

    def test_a_record_of_a_wrong_shape_still_says_something(self):
        # The key is Telegram's; a sentence standing() keys otherwise is not looked for.
        odd = a_state(mergeError={"since": "", "reason": "r"})
        self.assertEqual(notify.alerts(board_like([], odd)), {
            "merge:": "proj: Something about the factory needs a look. Run factory doctor."})
```

In `DigestTextTest.test_needs_you_then_done_then_assumed`, replace

```python
            "- The factory is held: overage.",
            "- BL-012 Export: 2 open decisions.",
            "- BL-013 Continue me: waiting for Continue.",
            "- BL-014 Review me: a review card waits.",
            "- BL-015 Stuck: parked.",
```

with

```python
            "- The factory has paused itself because its work started to spend extra-usage "
            "credits. Nothing is built until you have decided about that. Then run factory "
            "resume.",
            "- BL-012 Export: 2 open decisions.",
            "- BL-013 Continue me: waiting for Continue.",
            "- BL-014 Review me: a review card waits.",
            "- BL-015 Stuck: has stopped.",
```

In `CommitAlertTest.test_five_failures_with_one_reason_are_one_alert`, replace

```python
        self.assertEqual(len(client.texts("commit failed")), 1)
```

with

```python
        self.assertEqual(len(client.texts("could not save its changes to git")), 1)
```

In `CommitAlertTest.test_five_failures_with_one_reason_are_one_alert`, replace

```python
        self.assertEqual(len(client.texts("commit failed")), 2)
```

with

```python
        self.assertEqual(len(client.texts("could not save its changes to git")), 2)
```

In `CommitAlertTest.test_five_failures_with_one_reason_are_one_alert`, replace

```python
        self.assertEqual(len(client.texts("commit failed")), 3)
```

with

```python
        self.assertEqual(len(client.texts("could not save its changes to git")), 3)
```

In `PendingBeforeQuietTest.test_a_pending_alert_is_sent_after_quiet_hours`, replace

```python
        self.assertIn("is parked", self.fake.sent[0]["text"])
```

with

```python
        self.assertIn("has stopped: failed three times.", self.fake.sent[0]["text"])
```

In `PathTest.test_git_and_governor_words_follow_the_same_rule`, replace

```python
                         [f"proj: a commit failed: error: scripts/x.py and {ELLIPSIS}/index.lock."])
```

with

```python
                         ["proj: The factory could not save its changes to git: error: "
                          f"scripts/x.py and {ELLIPSIS}/index.lock. Nothing is lost; the changes "
                          "wait until a commit works."])
```

In `MergeErrorAlertTest.test_a_merge_error_is_one_alert_keyed_on_when_it_began`, replace

```python
                         {f"merge:{RAISED}": "proj: the merge step failed: could not reach "
                                             "GitHub: see …/x.log."})
```

with

```python
                         {f"merge:{RAISED}": "proj: The factory could not finish its work on "
                                             "pull requests: could not reach GitHub: see "
                                             "…/x.log. It tries again by itself."})
```

In `StandingFaultDigestTest.test_gh_logged_out_in_quiet_hours_is_in_the_next_digest`, replace

```python
        self.assertNotIn("failing", before[0]["text"])
        self.assertIn("- The merge step is failing: To get started with GitHub CLI, please "
                      "run: gh auth login.", digest["text"].split("\n"))
```

with

```python
        self.assertNotIn("could not", before[0]["text"])
        self.assertIn("- The factory could not finish its work on pull requests: To get started "
                      "with GitHub CLI, please run: gh auth login. It tries again by itself.",
                      digest["text"].split("\n"))
```

In `StandingFaultDigestTest.test_a_failed_commit_in_quiet_hours_is_in_the_next_digest`, replace

```python
        self.assertNotIn("failing", before[0]["text"])
        self.assertIn("- Commits are failing: lint: refused.", digest["text"].split("\n"))
```

with

```python
        self.assertNotIn("could not", before[0]["text"])
        self.assertIn("- The factory could not save its changes to git: lint: refused. Nothing "
                      "is lost; the changes wait until a commit works.",
                      digest["text"].split("\n"))
```

In `StandingFaultDigestTest.test_both_details`, replace

```python
                                    "- The merge step is failing: gh is not logged in \u2026/x.",
                                    "- Commits are failing: hook t[.]me/x."])
```

with

```python
                                    "- The factory could not finish its work on pull requests: "
                                    "gh is not logged in \u2026/x. It tries again by itself.",
                                    "- The factory could not save its changes to git: hook "
                                    "t[.]me/x. Nothing is lost; the changes wait until a commit "
                                    "works."])
```

In `SetAsideDigestTest.test_full`, replace

```python
            "proj: daily digest.", "Needs you:", "- The merge step is failing: gh down.",
            f"- The build stage is set aside: setup: npm ci failed: see {ELLIPSIS}/log and "
            "https[:]//evil[.]example/x.",
            "- Local main is behind the remote: local main has commits of its own."])
```

with

```python
            "proj: daily digest.", "Needs you:",
            "- The factory could not finish its work on pull requests: gh down. It tries again "
            "by itself.",
            f"- Nothing is being built for now: npm ci failed: see {ELLIPSIS}/log and "
            "https[:]//evil[.]example/x. It starts again by itself once that is gone.",
            "- Your copy of the main branch is 3 commits behind the remote copy, and the factory "
            "could not bring it up to date: local main has commits of its own. Building does not "
            "wait for this: it starts from the remote copy."])
```

In `SetAsideDigestTest.test_full_says_when_a_set_aside_reason_was_last_checked`, replace

```python
            f"- The build stage is set aside: setup: npm ci failed: see {ELLIPSIS}/log and "
            f"https[:]//evil[.]example/x; not checked since {RAISED}."))
        fresh = self.state(lastTick=store.iso(NOW - timedelta(minutes=50)))
        lines = notify.digest_text("proj", board_like([], fresh), [], "full").split("\n")
        self.assertNotIn("not checked", lines[3])
        minimal = notify.digest_text("proj", board_like([], stale, config(detail="minimal")),
                                     [], "minimal")
        self.assertNotIn("not checked", minimal)
```

with

```python
            f"- Nothing is being built for now: npm ci failed: see {ELLIPSIS}/log and "
            "https[:]//evil[.]example/x. It starts again by itself once that is gone. Not "
            f"checked since {RAISED}."))
        fresh = self.state(lastTick=store.iso(NOW - timedelta(minutes=50)))
        lines = notify.digest_text("proj", board_like([], fresh), [], "full").split("\n")
        self.assertIn("Nothing is being built", lines[3])
        self.assertNotIn("Not checked", lines[3])
        minimal = notify.digest_text("proj", board_like([], stale, config(detail="minimal")),
                                     [], "minimal")
        self.assertNotIn("checked", minimal)
```

In `SetAsideDigestTest.test_main_behind_is_said_only_while_sync_is_on`, replace

```python
        self.assertIn("set aside", text)
```

with

```python
        self.assertIn("Nothing is being built for now", text)
```

In `LinkTest.test_a_parked_item_and_a_decision_carry_no_link`, replace

```python
        self.assertEqual(text, "proj: BL-007 Read t[.]me/joinchat is parked (it was at "
                               "triage): see https[:]//x[.]example/log.")
```

with

```python
        self.assertEqual(text, "proj: BL-007 Read t[.]me/joinchat has stopped: see "
                               "https[:]//x[.]example/log. Send it back with a note, or take it "
                               "out of the factory.")
```

In `DigestOrderTest.setUp`, replace

```python
                             commitFailed={"at": RAISED, "since": RAISED, "reason": "hook"})

    def test_fifty_pull_requests(self):
        like = board_like(self.items, self.state)
        lines = notify.digest_text("proj", like, [an_event("closed", item="BL-010",
                                                           status="shipped")], "full").split("\n")
        self.assertEqual(lines[2:5], ["- The factory is held: api-billing.",
                                      "- The merge step is failing: gh is not logged in.",
                                      "- Commits are failing: hook."])
        pulls = [line for line in lines if "to merge." in line]
        self.assertEqual(len(pulls), 5)
        self.assertEqual(pulls[0], "- BL-100 " + "N" * 80 + ": pull request #101 to merge.")
        self.assertIn("- And 45 more pull requests.", lines)
        self.assertIn("- BL-200 Stuck: parked.", lines)
        self.assertLess(lines.index("- And 45 more pull requests."),
                        lines.index("- BL-200 Stuck: parked."))
```

with

```python
                             commitFailed={"at": RAISED, "since": RAISED, "reason": "hook"})
        self.first = ["- The factory has paused itself because its work would be charged to an "
                      "API key and not to your plan. Nothing is built until that is fixed. Then "
                      "run factory resume.",
                      "- The factory could not finish its work on pull requests: gh is not logged "
                      "in. It tries again by itself.",
                      "- The factory could not save its changes to git: hook. Nothing is lost; "
                      "the changes wait until a commit works."]

    def test_fifty_pull_requests(self):
        like = board_like(self.items, self.state)
        lines = notify.digest_text("proj", like, [an_event("closed", item="BL-010",
                                                           status="shipped")], "full").split("\n")
        self.assertEqual(lines[2:5], self.first)
        pulls = [line for line in lines if "to merge." in line]
        self.assertEqual(len(pulls), 5)
        self.assertEqual(pulls[0], "- BL-100 " + "N" * 80 + ": pull request #101 to merge.")
        self.assertIn("- And 45 more pull requests.", lines)
        self.assertIn("- BL-200 Stuck: has stopped.", lines)
        self.assertLess(lines.index("- And 45 more pull requests."),
                        lines.index("- BL-200 Stuck: has stopped."))
```

In `DigestOrderTest.test_a_cut_never_takes_the_hold_or_a_fault`, replace

```python
        for line in ("- The factory is held: api-billing.",
                     "- The merge step is failing: gh is not logged in.",
                     "- Commits are failing: hook."):
            self.assertIn(line, text.split("\n"))
```

with

```python
        for line in self.first:
            self.assertIn(line, text.split("\n"))

    def test_every_standing_state_at_its_longest_is_in_the_digest(self):
        long = "\U0001F680 https://a.example/b " * 60
        state = a_state(hold={"kind": "model", "since": SINCE, "detail": long, "model": "opus"},
                        mergeError={"reason": long, "since": RAISED},
                        commitFailed={"at": RAISED, "since": RAISED, "reason": long},
                        mainBehind={"by": 3, "since": RAISED, "reason": long},
                        notNow={stage: {"check": "c", "detail": long, "since": RAISED}
                                for stage in ("build", "verify", "review")})
        text = notify.digest_text("proj", board_like(self.items, state), [], "full")
        self.assertLessEqual(units(text), notify.DIGEST_MAX)
        lines = text.split("\n")
        self.assertTrue(lines[2].endswith("then run factory resume."), lines[2])
        self.assertTrue(lines[8].endswith("it starts from the remote copy."), lines[8])
```

- [ ] **Step 12: Run them and see them fail.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_notify_test.py"
```

Expected: `FAILED (failures=30)` with subtests, each on the old text (`the factory is held: connectors`, `a commit failed: ...`, `- The merge step is failing: ...`).

- [ ] **Step 13: Write the code.**

In `S/factory_notify.py`:

Replace

```python
REASON_MAX = 200                   # a hold's detail, a parked item's or a commit's reason
```

with

```python
REASON_MAX = 200                   # a failed check's title; why a send or a read failed
FAULT_MAX = 300                    # characters of a standing state's sentence in the digest
```

Replace

```python
NO_BUTTONS_END = "Answer in the Decisions tab."
HELD_END = "Nothing runs until you fix it and press Resume."
```

with

```python
NO_BUTTONS_END = "Answer in the Decisions tab."
```

In `_pr_alert`, replace

```python
    return said + (f"\n{address}" if address else "")


def alerts(like: dict) -> dict:
```

with

```python
    return said + (f"\n{address}" if address else "")


def _standing(like: dict, most: int = asks.ALERT_MAX) -> dict:
    """{key: sentence} of every standing state (asks.standing), in the words
    of the tab and the command line. Each is cleaned here: it holds a text
    of a file or of a tool. Breaking a link or a mention makes a text
    longer, so the limit is asks' own (`most`) and never cuts the end of the
    sentence, which says what to do."""
    return {alert["key"]: plain(alert["text"], 3 * most) for alert in asks.standing(like, most)}


def alerts(like: dict) -> dict:
```

In `alerts`, replace

```python
    began, factory_merge.note_failure)."""
    project = plain(like.get("project"), PROJECT_MAX)
    minimal = _detail(like) == "minimal"
    state = like.get("state") or {}
```

with

```python
    began, factory_merge.note_failure). But for a pull request's, the text
    is the state's sentence (_standing); minimal has short ones of its own,
    which repeat nothing of the files."""
    project = plain(like.get("project"), PROJECT_MAX)
    minimal = _detail(like) == "minimal"
    state = like.get("state") or {}
    said = {} if minimal else _standing(like)
```

In `alerts`, replace

```python
        text = f"{_id(entry.get('id'))} {plain(entry.get('name'), NAME_MAX)}".rstrip()
        text += " is parked"
        if entry.get("parkedFrom"):
            text += f" (it was at {plain(entry['parkedFrom'], KIND_MAX)})"
        reason = _reason(entry.get("parkedReason") or "")
        found[key] = _prefixed(project, _sentence(f"{text}: {reason}" if reason else text))
    hold = _operator_hold(state)
    if hold is not None:
        kind = plain(hold.get("kind"), KIND_MAX)
        key = f"hold:{hold.get('kind')}:{hold.get('since')}"
        if minimal:
            found[key] = f"The factory is held: {kind}."
        else:
            detail = _reason(hold.get("detail") or "")
            text = f"the factory is held: {kind}."
            if detail:
                text += " " + _sentence(detail[:1].upper() + detail[1:])
            found[key] = _prefixed(project, f"{text} {HELD_END}")
    failed = state.get("commitFailed")
    if isinstance(failed, dict) and (failed.get("since") or failed.get("at")):
        # When this run of failures began: one alert until the reason changes.
        key = f"commit:{failed.get('since') or failed['at']}"
        if minimal:
            found[key] = "A commit failed."
        else:
            reason = _reason(failed.get("reason") or "")
            found[key] = _prefixed(project, _sentence(f"a commit failed: {reason}" if reason
                                                      else "a commit failed"))
```

with

```python
        found[key] = _prefixed(project, said.get(key, asks.ALERT_UNKNOWN))
    hold = _operator_hold(state)
    if hold is not None:
        key = _hold_key(hold)
        found[key] = (f"The factory is held: {plain(hold.get('kind'), KIND_MAX)}." if minimal
                      else _prefixed(project, said.get(key, asks.ALERT_UNKNOWN)))
    failed = state.get("commitFailed")
    if isinstance(failed, dict) and (failed.get("since") or failed.get("at")):
        # When this run of failures began: one alert until the reason changes.
        key = f"commit:{failed.get('since') or failed['at']}"
        found[key] = ("A commit failed." if minimal
                      else _prefixed(project, said.get(key, asks.ALERT_UNKNOWN)))
```

In `alerts`, replace

```python
        if minimal:
            found[key] = "The merge step failed."
        else:
            reason = _reason(error.get("reason") or "")
            found[key] = _prefixed(project, _sentence(f"the merge step failed: {reason}"
                                                      if reason else "the merge step failed"))
    return found
```

with

```python
        found[key] = ("The merge step failed." if minimal
                      else _prefixed(project, said.get(key, asks.ALERT_UNKNOWN)))
    return found


def _hold_key(hold: dict) -> str:
    return f"hold:{hold.get('kind')}:{hold.get('since')}"
```

In `_faults`, replace

```python
def _faults(state: dict, cfg=None) -> list:
    """[(sentence, reason)] of the standing faults the digest names: the
    merge step failing (state["mergeError"]), then launcher commits
    (state["commitFailed"]), then each stage set aside (state["notNow"],
    its reason "<check>: <detail>"), then local main behind the remote
    (state["mainBehind"], only while git.sync is on). An alert first seen
    in quiet hours is marked as said; this is where the operator hears of
    it. Every sentence is fixed words: a stage is named only when it is
    one of core.FACTORY_STAGES, so minimal repeats nothing of the files. A
    stage's reason no prepare has given for factory.NOT_NOW_STALE_TICKS
    tick intervals, judged against the state's own lastTick (the digest
    reads no clock), adds "not checked since <seen>", as status does."""
    from factory import _unchecked          # here: factory.py imports this module
    found = []
    try:
        last = store.parse_iso(state.get("lastTick"))
    except (TypeError, ValueError):
        last = None
    for key, sentence in (("mergeError", "The merge step is failing"),
                          ("commitFailed", "Commits are failing")):
        fault = state.get(key)
        if isinstance(fault, dict) and isinstance(fault.get("reason"), str):
            found.append((sentence, fault["reason"]))
    aside = state.get("notNow")
    for stage, record in sorted(aside.items() if isinstance(aside, dict) else []):
        if not isinstance(record, dict):
            continue
        sentence = (f"The {stage} stage is set aside" if stage in core.FACTORY_STAGES
                    else "A stage is set aside")
        parts = [record.get(k) for k in ("check", "detail")]
        reason = ": ".join(p for p in parts if isinstance(p, str) and p)
        if last is not None and isinstance((cfg or {}).get("tickMinutes"), int) \
                and _unchecked(record, cfg, last):
            seen = record.get("seen") if isinstance(record.get("seen"), str) else record["since"]
            reason += f"; not checked since {seen}"
        found.append((sentence, reason))
    behind = state.get("mainBehind")
    sync = ((cfg or {}).get("git") or {}).get("sync")
    if isinstance(behind, dict) and sync not in (None, "off"):
        reason = behind.get("reason")
        found.append(("Local main is behind the remote", reason if isinstance(reason, str) else ""))
```

with

```python
def _faults(like: dict, said: dict) -> list:
    """[(short, full)] of the standing faults the digest names: the
    merge step failing (state["mergeError"]), then launcher commits
    (state["commitFailed"]), then each stage set aside (state["notNow"]),
    then local main behind the remote
    (state["mainBehind"], only while git.sync is on). An alert first seen
    in quiet hours is marked as said; this is where the operator hears of
    it. `full` is the state's sentence, from `said` (_standing). `short` is
    minimal's, fixed words: a stage is named only when it is
    one of core.FACTORY_STAGES, so minimal repeats nothing of the files. A
    stage's reason no prepare has given for factory.NOT_NOW_STALE_TICKS
    tick intervals, judged against the state's own lastTick (the digest
    reads no clock), adds "Not checked since <seen>.", as status does."""
    from factory import _unchecked          # here: factory.py imports this module
    state, cfg = like.get("state") or {}, like.get("config")
    found = []

    def add(key, short, more=""):
        full = next((text for name, text in said.items()
                     if name == key or name.startswith(key + ":")), asks.ALERT_UNKNOWN)
        found.append((short, full + more))

    try:
        last = store.parse_iso(state.get("lastTick"))
    except (TypeError, ValueError):
        last = None
    for name, key, short in (("mergeError", "merge", "The merge step is failing."),
                             ("commitFailed", "commit", "Commits are failing.")):
        fault = state.get(name)
        if isinstance(fault, dict) and isinstance(fault.get("reason"), str):
            add(key, short)
    aside = state.get("notNow")
    for stage, record in sorted(aside.items() if isinstance(aside, dict) else []):
        if not isinstance(record, dict):
            continue
        more = ""
        if last is not None and isinstance((cfg or {}).get("tickMinutes"), int) \
                and _unchecked(record, cfg, last):
            seen = record.get("seen") if isinstance(record.get("seen"), str) else record["since"]
            more = f" Not checked since {plain(seen, KIND_MAX)}."
        add(f"not-now:{stage}", f"The {stage} stage is set aside."
            if stage in core.FACTORY_STAGES else "A stage is set aside.", more)
    behind = state.get("mainBehind")
    sync = ((cfg or {}).get("git") or {}).get("sync")
    if isinstance(behind, dict) and sync not in (None, "off"):
        add("main-behind", "Local main is behind the remote.")
```

In `digest_text`, replace

```python
    faults = _faults(state, like.get("config"))
```

with

```python
    said = {} if detail == "minimal" else _standing(like, FAULT_MAX)
    faults = _faults(like, said)
```

In `digest_text`, replace

```python
        return "\n".join(["Daily digest."] + [f"{sentence}." for sentence, _ in faults] + [
```

with

```python
        return "\n".join(["Daily digest."] + [short for short, _ in faults] + [
```

In `named`, replace

```python
    needs = [f"- The factory is held: {plain(hold.get('kind'), KIND_MAX)}."] if hold else []
    needs += [f"- {sentence}: {_sentence(_reason(reason))}" if _reason(reason)
              else f"- {sentence}." for sentence, reason in faults]
```

with

```python
    needs = [f"- {said.get(_hold_key(hold), asks.ALERT_UNKNOWN)}"] if hold else []
    needs += [f"- {full}" for _, full in faults]
```

In `named`, replace

```python
    needs += [f"- {named(e)}: parked." for e in parked]
```

with

```python
    needs += [f"- {named(e)}: has stopped." for e in parked]
```

Then `grep -rn "HELD_END" skills tests` prints nothing.

- [ ] **Step 14: Run the tests.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_notify_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_telegram_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_isolation_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_cli_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_install_test.py"
```

Expected: `OK` for each.

- [ ] **Step 15: Commit.**

```bash
git add -- skills/new-product-backlog/scripts/factory_notify.py tests/new_product_backlog_factory_notify_test.py
git commit -m "feat(factory): Telegram's alerts and the digest say the ready-made sentences

- which alerts are sent, their keys and the texts at detail minimal are unchanged
- a sentence in the digest is held to 300 characters, so a cut never takes a fault

Co-Authored-By: <your own model> <noreply@anthropic.com>" -- skills/new-product-backlog/scripts/factory_notify.py tests/new_product_backlog_factory_notify_test.py
```

### Task 10: What a review was not shown, in everyday words

**Files:**

- Modify: `S/factory_asks.py` (new `WITHHELD_WORDS` and `withheld_words` before `_sentence`; the `withheld` branch of `_sentence`)
- Test: `T/new_product_backlog_factory_asks_test.py` (the `withheld` entry of `SAID`; a new class `WithheldWordsTest`), `T/new_product_backlog_factory_review_test.py` (`WithheldTest`)

**Interfaces:**

- Consumes, in `factory_asks.py`: `_count`, `_lines`, `_listed`, `CUT`; `core.WITHHELD_TEXT_MAX = 200`; `store.one_line`.
- Consumes, unchanged: the texts `factory_review.change_view` puts in `withheld`.
- Produces: `asks.WITHHELD_WORDS`, `asks.withheld_words(text) -> str`.

**What this does and why.** A follow-up of 0.20.0 ("Settled while planning" item 19). The row keeps texts `change_view` wrote for a model and a log (`cut: 1 file(s) with lines cut at 2000 characters: CLAUDE.md`), and the pull request's point showed them after "What it missed: ". Now the point says them in everyday words. The count and the names are read from the stored text. That text is cut at 200 characters, so at that length the last name may be half a name: it is left out for "and others". A test in the review's module drives `change_view` through each form it can write and gives the result to `withheld_words`, so a form that changes there fails here.

**What must not change.** `factory_review.py`: the stored texts, what the review is given, `reviewed.withheld` on the row. The facts of the `withheld` concern keep `what` as stored. The tab's detail, `factory prs --full` and the fold of the pull request show the stored texts. The level of the point (always "look") and the gate.

- [ ] **Step 1: Write the failing tests.**

In `T/new_product_backlog_factory_asks_test.py`:

Replace

```python
    ("withheld", "withheld", {"what": ["binary: 1 file(s): a.png", "cut: 1 file(s): b.csv"]},
     "look", "The reviewer was not shown the whole change.",
     "What it missed: binary: 1 file(s): a.png; cut: 1 file(s): b.csv. Read those parts "
     "yourself before you {verb}."),
```

with

```python
    ("withheld", "withheld", {"what": [
        "binary: 1 file(s) git counts as binary, not shown: a.png",
        "cut: 1 file(s) with lines cut at 2000 characters: b.csv"]},
     "look", "The reviewer was not shown the whole change.",
     "What it missed: 1 file that cannot be read as text (a.png); the ends of very long lines in "
     "b.csv. Read those parts yourself before you {verb}."),
```

Then put this before the line `# ---------------------------------------------------------------- the alerts ----`, with two empty lines on each side:

```python
class WithheldWordsTest(unittest.TestCase):
    """The stored texts themselves come from factory_review.change_view: a
    test beside it runs every form it writes through withheld_words."""
    FORMS = (
        ("binary: {} file(s) git counts as binary, not shown: {}",
         "1 file that cannot be read as text (a.py)",
         "2 files that cannot be read as text (a.py, b.py)"),
        ("cut: {} file(s) with lines cut at 2000 characters: {}",
         "the ends of very long lines in a.py", "the ends of very long lines in a.py, b.py"),
        ("left out: {} file(s) whose diff did not fit in the budget: {}",
         "all of a.py: the change was too large to show whole",
         "all of a.py, b.py: the change was too large to show whole"),
        ("left out: {} file(s) git took longer than its time limit on: {}",
         "all of a.py: it took too long to prepare",
         "all of a.py, b.py: they took too long to prepare"),
        ("left out: {} file(s) not diffed within 600 seconds: {}",
         "all of a.py: it took too long to prepare",
         "all of a.py, b.py: they took too long to prepare"),
        ("left out: {} file(s) whose name git cannot be given: {}",
         "1 file whose name could not be read", "2 files whose names could not be read"),
        ("left out: {} file(s) git gave no diff for that shows the change: {}",
         "all of a.py: its change could not be shown",
         "all of a.py, b.py: their change could not be shown"),
    )

    def test_each_form_for_one_file_and_for_several(self):
        self.assertEqual(len(self.FORMS) + 1, len(asks.WITHHELD_WORDS))
        for form, one, two in self.FORMS:
            with self.subTest(form=form):
                self.assertEqual(asks.withheld_words(form.format(1, "a.py")), one)
                self.assertEqual(asks.withheld_words(form.format(2, "a.py, b.py")), two)
                self.assertEqual(factory_words(one + " " + two), [])
        rest = "not listed: {} more changed file(s), neither listed nor shown"
        self.assertEqual(asks.withheld_words(rest.format(1)), "1 more file that is not even listed")
        self.assertEqual(asks.withheld_words(rest.format(5)),
                         "5 more files that are not even listed")

    def test_a_text_cut_when_it_was_stored_names_only_whole_names(self):
        most = core.WITHHELD_TEXT_MAX
        form = "left out: 9 file(s) whose diff did not fit in the budget: "
        room = most - len(form)
        whole = form + "a" * (room - 5) + ", b.p"       # exactly at the limit
        self.assertEqual(len(whole), most)
        end = ": the change was too large to show whole"
        self.assertEqual(asks.withheld_words(whole),
                         "all of " + "a" * (room - 5) + " and others" + end)
        # The cut fell on the space between two names: the last one is left out too.
        between = (form + "a.py, " + "b" * (room - 8) + ", c.py")[:most]
        self.assertTrue(between.endswith(", "))
        self.assertEqual(asks.withheld_words(between), "all of a.py and others" + end)
        # One name alone that did not fit is shown as far as it goes.
        self.assertEqual(asks.withheld_words((form + "a" * 500)[:most]),
                         "all of " + "a" * room + "..." + end)
        # Two under the limit nothing was cut.
        self.assertEqual(asks.withheld_words(form + "a" * (room - 7) + ", b.p"),
                         "all of " + "a" * (room - 7) + ", b.p" + end)

    def test_a_text_of_no_known_form_is_shown_as_it_is(self):
        for text in ("binary: 1 file(s): a.png", "binary: 2 file(s) git counts as binary, not sho",
                     "a.png", ""):
            self.assertEqual(asks.withheld_words(text), text)
        self.assertEqual(asks.withheld_words("two\nlines\x1b[2J"), "two lines [2J")
        for value in WRONG:
            self.assertIsInstance(asks.withheld_words(value), str)

    def test_the_point_lists_them_and_the_facts_stay_as_stored(self):
        stored = [self.FORMS[2][0].format(1, "a.py"), self.FORMS[1][0].format(1, "b.csv")]
        item = row(reviewed={"withheld": stored})
        found = [c for c in asks.concerns(item, config()) if c["key"] == "withheld"]
        self.assertEqual(found[0]["facts"], {"what": stored})
        self.assertEqual(asks.ready("withheld", found[0]["facts"], "merge")["text"],
                         "What it missed: all of a.py: the change was too large to show whole; "
                         "the ends of very long lines in b.csv. Read those parts yourself before "
                         "you merge.")
```

In `T/new_product_backlog_factory_review_test.py`:

In `WithheldTest.test_many_marks_stay_within_the_real_budget`, replace

```python
        self.assertIn(review.MARK + "5 more", patch)

    def test_control_and_format_characters_from_git_are_cleaned(self):
```

with

```python
        self.assertIn(review.MARK + "5 more", patch)

    def test_every_text_it_writes_has_everyday_words(self):
        # factory_asks says these to the operator, by the form they have here.
        files = {f"{name}.txt": "x\n" for name in "bcdefgh"}
        files["a.bin"] = "\x00"
        self.make_branch(files, remove=())
        answers = {"b.txt": ("+x\n", True), "c.txt": (None, False), "e.txt": ("", False),
                   "d.txt": fgit.GitError("timeout", "too slow"), "f.txt": ValueError("a name")}

        def diff_file(root, base, head, paths, *args):
            found = answers[paths[-1]]
            if isinstance(found, Exception):
                raise found
            return found

        # Read once for the deadline and once for each file that is not binary.
        clock = mock.Mock(side_effect=[0.0] * 6 + [review.DIFF_SECONDS + 1.0])
        with mock.patch.object(fgit, "diff_file", diff_file), \
                mock.patch.object(review, "_shown_whole", lambda text, *args: bool(text)), \
                mock.patch.object(review, "FILES_MAX", 7):
            stored = review.change_view(self.root, self.base, self.head, clock=clock)["withheld"]
        self.assertEqual([asks.withheld_words(text) for text in stored], [
            "1 file that cannot be read as text (a.bin)",
            "the ends of very long lines in b.txt",
            "all of c.txt: the change was too large to show whole",
            "all of d.txt: it took too long to prepare",
            "all of g.txt: it took too long to prepare",
            "1 file whose name could not be read",
            "all of e.txt: its change could not be shown",
            "1 more file that is not even listed"])
        self.assertEqual(len(stored), len(asks.WITHHELD_WORDS))

    def test_control_and_format_characters_from_git_are_cleaned(self):
```

- [ ] **Step 2: Run them and see them fail.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_asks_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_review_test.py" -k test_every_text_it_writes_has_everyday_words
```

Expected: `AttributeError: module 'factory_asks' has no attribute 'withheld_words'` in both, and `test_every_sentence_word_for_word` fails on the stored text in the point.

- [ ] **Step 3: Write the code.**

In `S/factory_asks.py`:

In `_fill`, replace

```python
    return template.format(**marks).replace(CUT + ".", CUT)


def _sentence(key, facts) -> tuple:
```

with

```python
    return template.format(**marks).replace(CUT + ".", CUT)


WITHHELD_WORDS = (
    (r"binary: (?P<n>\d+) file\(s\) git counts as binary, not shown: (?P<names>.+)",
     "{n} that cannot be read as text ({names})"),
    (r"cut: (?P<n>\d+) file\(s\) with lines cut at \d+ characters: (?P<names>.+)",
     "the ends of very long lines in {names}"),
    (r"left out: (?P<n>\d+) file\(s\) whose diff did not fit in the budget: (?P<names>.+)",
     "all of {names}: the change was too large to show whole"),
    (r"left out: (?P<n>\d+) file\(s\) git took longer than its time limit on: (?P<names>.+)",
     "all of {names}: {they} took too long to prepare"),
    (r"left out: (?P<n>\d+) file\(s\) not diffed within \d+ seconds: (?P<names>.+)",
     "all of {names}: {they} took too long to prepare"),
    (r"left out: (?P<n>\d+) file\(s\) whose name git cannot be given: (?P<names>.+)",
     "{n} whose {name} could not be read"),
    (r"left out: (?P<n>\d+) file\(s\) git gave no diff for that shows the change: "
     r"(?P<names>.+)",
     "all of {names}: {their} change could not be shown"),
    (r"not listed: (?P<n>\d+) more changed file\(s\), neither listed nor shown",
     "{more} that {are} not even listed"),
)
"""What a review was not shown, said to a person: each form
factory_review.change_view writes (a test there runs every one of them
through here), and its everyday words. The stored texts are for the
reviewer's log and stay as they are on the row; only the pull request's own
point says these."""


def withheld_words(text) -> str:
    """One stored text of reviewed.withheld in everyday words; a text of no
    known form as it is, on one line. The count is the stored one. A stored
    text is cut at core.WITHHELD_TEXT_MAX (and one_line drops a space the
    cut left at its end), so at that length the last name may be half a
    name: it is left out for "and others" or, alone, shown with CUT. Never
    raises."""
    said = store.one_line(text, core.WITHHELD_TEXT_MAX)
    for form, words in WITHHELD_WORDS:
        found = re.fullmatch(form, said)
        if not found:
            continue
        count, one = int(found["n"]), int(found["n"]) == 1
        names = found.groupdict().get("names") or ""
        if len(said) >= core.WITHHELD_TEXT_MAX - 1:
            whole = names.rpartition(", ")[0]
            names = f"{whole} and others" if whole else names.rstrip(".") + CUT
        return words.format(n=_count(count, "file"), more=_count(count, "more file"), names=names,
                            they="it" if one else "they", their="its" if one else "their",
                            name="name" if one else "names", are="is" if one else "are")
    return said


def _sentence(key, facts) -> tuple:
```

In `whole`, replace

```python
        what = [said.rstrip(".") for said in _lines(facts.get("what"), core.WITHHELD_TEXT_MAX)]
```

with

```python
        what = [withheld_words(stored) for stored in _lines(facts.get("what"),
                                                            core.WITHHELD_TEXT_MAX)]
        # The sentence has its own full stop; a text that was cut keeps its mark.
        what = [said if said.endswith(CUT) else said.rstrip(".") for said in what]
```

- [ ] **Step 4: Run the tests.** The review and merge modules take between one and two minutes each.

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_asks_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_review_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_merge_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_cli_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_notify_test.py"
node tests/editor_prompts.test.mjs
```

Expected: `OK` for each, and the node suite ends with no error.

- [ ] **Step 5: Commit.**

```bash
git add -- skills/new-product-backlog/scripts/factory_asks.py tests/new_product_backlog_factory_asks_test.py tests/new_product_backlog_factory_review_test.py
git commit -m "feat(factory): a pull request says in everyday words what its review was not shown

- each form the review writes has its words; a text of no known form is shown as it is
- the stored texts, the review's input and the full detail are unchanged

Co-Authored-By: <your own model> <noreply@anthropic.com>" -- skills/new-product-backlog/scripts/factory_asks.py tests/new_product_backlog_factory_asks_test.py tests/new_product_backlog_factory_review_test.py
```

### Task 11: The command line's questions, and the context line on Telegram

**Files:**

- Modify: `S/backlog.py` (the module docstring; `__version__`; `_pull_detail`; `_shown`; the stretch from `_deadline_line` to the end of `_decision_lines`; the branch `action == "decisions"` of `_factory`; the parsers of `decisions` and of `decide`)
- Modify: `S/factory_notify.py` (the module docstring; `decision_text`)
- Test: `T/new_product_backlog_factory_cli_test.py` (`FactoryDecisionsCliTest`, up to `test_status_names_the_waiting_decisions_while_the_stage_is_on`; `FactoryPrsCliTest`)
- Test: `T/new_product_backlog_factory_notify_test.py` (`DecisionTextTest`)
- Test: `T/new_product_backlog_core_test.py` (`test_version_flag`)
- Modify: `README.md`, `skills/new-product-backlog/SKILL.md`, `CLAUDE.md` (the CLI's version only; Task 14 writes the rest)

**Interfaces:**

- Consumes, from Task 5:
  - `asks.decision_card(item, waits) -> dict | None`, with the keys `headline`, `open`, `goes`, `user`, `engineering`. An entry of `user` and `engineering` has `index`, its place in the stored list from 0.
  - `asks.decision_lines(card, full=False) -> [[kind, text]]`, with the kinds `head`, `context`, `question`, `option`, `leads`, `waits`, `count`, `says`, `detail`.
  - `decisions.waits_text(item, decision, cfg, now, when, stopped=False) -> {"key", "text", "clock"}`.
  - `asks.waits(key, label="", when="", door=None) -> str`.
- Consumes, from today's code: `decisions.item_door_record(item, cfg)` (the door found on the item today, `{"name", "matched"}`, or `None`), `decisions.open_ones`, `decisions.source_words`, `decisions.answer_text`, `decisions.who`, `store.one_line(text, most)` (`most` `None` is no cut).
- Produces: `factory decisions <path> [<id>] [--full] [--json]`; `backlog._shown(value, most=SHOWN_MAX)`; `backlog._suggested_line(d)` and `backlog._source_line(assumption)`, whose words Task 12's tab repeats; `backlog._decision_card(item, cfg, now, stopped)`; `backlog.DECISION_INDENT`; `backlog.__version__` `"1.7"`; in the CLI test the constant `MEANING`.

**What this does and why.** `factory decisions` prints the decision card in the words the tab shows, so the operator reads one text wherever they look (the spec's Part 2, "A question before a build"; "Settled while planning", items 4, 18, 21 and 22). `--full` adds what the card keeps closed: the exact technical meaning, every engineering choice and where each assumption comes from. A line of a decision under `--full` is printed whole, because its end is where the answer is. On Telegram a decision gains one line, why the question matters, before the question.

**Each sentence, and the code that makes it true:**

| Printed | True because |
|---|---|
| the `waits` sentences | `decisions.waits_text` follows `_default_due` and `_takes_defaults`, the rules of the step that settles a decision |
| the flagged sentence for an item that gained a door today | `item_door_record`, run by `_decision_card`: `_takes_defaults` refuses a default for such an item, and the next tick closes the decision |
| "An earlier answer of yours (D-003) would choose: ..." | the decision's own `suggested` record: it names the precedent and its option, and nothing is applied by it |
| "No source: the factory assumed it." | an assumption whose `source` is `null` was made from an `assume` verdict |
| the number before an assumption | `index + 1`, what `decisions.dispute` counts from |

**What must not change.**

- `--json` of `factory decisions`: the same keys as today. The items listed and their order (`_decision_items`: at `decide`, then at `build`), so the line "The factory will go ahead on these unless you say otherwise" is only ever printed where it is true.
- The settled decisions' lines and the hint to continue.
- The check for a door found today stays in `factory decisions`. `waits_text` does not run it, because the status asks that function on every refresh of the tab.
- On Telegram the deadline sentences, `DEADLINE_TEXTS` and `DOOR_END` stay as they are here: `DeadlineWordingTest` ties them to the page, and Task 12 changes both sides in one commit.
- `decisions.digest` gains no field, `decision_buttons` and `plan` do not change, and the detail `minimal` sends what it sent.

- [ ] **Step 1: Write the failing tests of the command line.**

In `tests/new_product_backlog_factory_cli_test.py`:

Replace everything from the line

```python
class FactoryDecisionsCliTest(_Decisions):
```

up to, and not including, the line

```python
    def test_status_names_the_waiting_decisions_while_the_stage_is_on(self):
```

with this and one empty line after it

```python
MEANING = "The writer flushes after 20 rows or 2 seconds."


class FactoryDecisionsCliTest(_Decisions):
    """`factory decisions <backlog> [<id>] [--full] [--json]`."""

    def more(self, item_id):
        """The line that names the command for the rest."""
        return f"  Full detail: factory decisions {shlex.quote(str(self.path))} {item_id} --full"

    def test_nothing_waiting(self):
        self.assertEqual(self.ok("decisions").strip(), "no decisions are waiting")
        self.assertEqual(json.loads(self.ok("decisions", "--json")), [])

    def test_open_settled_and_assumed_in_mode_report(self):
        settled = a_decision(4, answer={"option": "b", "by": "operator", "via": "tab",
                                        "at": "2026-12-18T11:00:00Z"})
        by_default = a_decision(5, answer={"option": "a", "by": "default",
                                           "at": "2026-12-18T11:00:00Z"})
        a = self.put([a_decision(1), a_decision(2, reversible=False),
                      a_decision(3, suggested={"precedent": "D-003", "option": "b",
                                               "fits": False}),
                      settled, by_default], [ASSUMED, CITED])
        why = "  The format decides what the downstream tool can read."
        options = ["      a) CSV (recommended)", "         Spreadsheets open it.",
                   "      b) JSON", "         Scripts read it."]
        self.assertEqual(self.ok("decisions").splitlines(), [
            f"{a}  decide  Export",
            "  3 questions need your answer before this can be built:",
            why,
            "  Q1  Which format does export 1 use?",
            *options,
            "      This waits for your answer. The factory chooses nothing by itself in this "
            f"project. Left to itself it would go with CSV at {DEADLINE}.",
            why,
            "  Q2  Which format does export 2 use?",
            *options,
            "      This one waits for you, with no deadline: it was flagged as possibly hard to "
            "undo.",
            why,
            "  Q3  Which format does export 3 use?",
            *options,
            "      An earlier answer of yours may fit here, but the factory is not sure it does. "
            "This waits for your answer.",
            "      An earlier answer of yours (D-003) would choose: JSON.",
            "  The factory will go ahead on these unless you say otherwise:",
            "    Engineering choices (2)",
            "  Q4  Which format does export 4 use?  ->  JSON. Scripts read it. (you)",
            "  Q5  Which format does export 5 use?  ->  CSV. Spreadsheets open it. "
            "(the default at the deadline)",
            self.more(a),
        ])

    def test_what_users_notice_is_listed_and_the_rest_counted(self):
        a = self.put([], [ASSUMED,
                          dict(CITED, notice="user", says="Only admins see the export.",
                               detail="GET /export answers 403 to every other role."),
                          dict(ASSUMED, question="Which module owns it?", notice="engineering",
                               says="The report module owns it.")])
        self.assertEqual(self.ok("decisions").splitlines(), [
            f"{a}  decide  Export",
            "  The factory will go ahead on these unless you say otherwise:",
            "    What users will notice (1)",
            "    2. Only admins see the export.",       # its number in the stored list
            "    Engineering choices (2)",
            self.more(a),
            f'  nothing to ask: run "factory decide <path> {a} --continue"'])

    def test_full_lists_every_line_with_its_number_its_source_and_its_detail(self):
        a = self.put([a_decision(1, detail=MEANING)],
                     [ASSUMED,
                      dict(CITED, notice="user", says="Only admins see the export.",
                           detail="GET /export answers 403 to every other role.")])
        self.assertNotIn(MEANING, self.ok("decisions"))
        self.assertEqual(self.ok("decisions", "--full").splitlines(), [
            f"{a}  decide  Export",
            "  One question needs your answer before this can be built:",
            "  The format decides what the downstream tool can read.",
            "  Q1  Which format does export 1 use?",
            "      a) CSV (recommended)", "         Spreadsheets open it.",
            "      b) JSON", "         Scripts read it.",
            "      This waits for your answer. The factory chooses nothing by itself in this "
            f"project. Left to itself it would go with CSV at {DEADLINE}.",
            "      Detail: " + MEANING,
            "  The factory will go ahead on these unless you say otherwise:",
            "    What users will notice (1)",
            "    2. Only admins see the export.",
            "      Source: file src/auth.py.",
            "      Detail: GET /export answers 403 to every other role.",
            "    Engineering choices (1)",
            "    1. Where does the export live? Beside the report module.",
            "      No source: the factory assumed it."])

    def test_a_number_that_is_shown_disputes_that_assumption(self):
        a = self.put([], [ASSUMED, dict(CITED, notice="user", says="Only admins see it.")])
        number = next(line.split(".")[0].strip() for line in self.ok("decisions").splitlines()
                      if line.endswith(". Only admins see it."))
        self.ok("decide", a, "--assumption", number, "--text", "Everyone sees it.")
        self.assertEqual(self.obj(a)["decisions"][0]["question"], CITED["question"])
        self.assertEqual([x["question"] for x in self.obj(a)["assumptions"]],
                         [ASSUMED["question"]])

    def test_one_item_by_its_id(self):
        a = self.put([a_decision(1)], [])
        b = self.put([a_decision(1)], [], name="Import")
        lines = self.ok("decisions", b).splitlines()
        self.assertEqual([line for line in lines if not line.startswith(" ")],
                         [f"{b}  decide  Import"])
        self.assertEqual([x["id"] for x in json.loads(self.ok("decisions", a, "--json"))], [a])
        c = self.put([], [], stage="build")                    # there, and nothing waits on it
        self.assertEqual(self.ok("decisions", c).strip(), "no decisions are waiting")
        gone = self.factory("decisions", "BL-999")
        self.assertEqual(gone.returncode, 1)
        self.assertIn("BL-999", gone.stderr)

    def test_full_prints_a_long_line_whole_and_the_short_form_cuts_it(self):
        long = "x" * (core.WRITTEN_ANSWER_MAX - 5) + " END."
        a = self.put([a_decision(1, options=[], recommended=None,
                                 answer={"text": long, "by": "operator", "via": "cli",
                                         "at": "2026-12-18T11:00:00Z"})], [])
        data = core.load(self.path)
        whole = f"  Q1  Which format does export 1 use?  ->  {long} (you)"
        self.assertIn(whole, self.ok("decisions", "--full").splitlines())
        # The cut is per text, and None is no cut.
        self.assertEqual(len(backlog._shown("y" * 5000)), backlog.SHOWN_MAX)
        self.assertEqual(backlog._shown("y" * 5000, None), "y" * 5000)
        self.assertEqual(backlog._shown("a\x1b[2J\nb", None), "a [2J b")
        with mock.patch.object(backlog, "SHOWN_MAX", 40):
            row = core.get_item(data, a)
            cfg = factory_store.load_config(self.path)
            self.assertIn(whole, backlog._decision_lines(row, cfg, full=True))
            self.assertNotIn(whole, backlog._decision_lines(row, cfg))

    def test_in_mode_on_the_deadline_names_the_option_the_factory_uses(self):
        self.set_mode("on")
        self.put([a_decision(1, recommended="b")], [])
        out = self.ok("decisions")
        self.assertIn(f"      If you do not answer by {DEADLINE}, the factory goes with JSON.",
                      out.splitlines())
        self.assertNotIn("unless you say otherwise", out)

    PASSED = "2026-12-01T10:00:00Z"
    WAITS = "      This waits for your answer. Nothing is chosen for you."

    def waits_line(self):
        """The line under the last option: why the first question waits."""
        lines = self.ok("decisions").splitlines()
        return lines[lines.index("         Scripts read it.") + 1]

    def test_a_passed_deadline_in_mode_report_says_what_would_have_been_used(self):
        self.put([a_decision(1, deadline=self.PASSED)], [])
        self.assertEqual(self.waits_line(),
                         "      This waits for your answer. The factory chooses nothing by "
                         "itself in this project. Left to itself it would have gone with CSV by "
                         "now.")

    def test_a_passed_deadline_in_mode_on_waits_for_a_factory_that_does_not_run(self):
        self.set_mode("on")
        self.put([a_decision(1, deadline=self.PASSED)], [])
        later = ("      The time to answer has passed. The factory goes with CSV once it is "
                 "running again.")
        self.assertEqual(self.waits_line(), later)                 # switched off
        self.ok("enable")                                          # enable only: no tick
        self.assertEqual(self.waits_line(),
                         "      The time to answer has passed. The factory goes with CSV the "
                         "next time it runs.")
        self.ok("stop")
        self.assertEqual(self.waits_line(), later)                 # stopped

    def test_an_item_at_build_promises_no_default(self):
        # The deadline settles only items at decide: one put at build by
        # hand with an open decision is told so, in either mode.
        a = self.put([a_decision(1, deadline=self.PASSED), a_decision(2),
                      a_decision(3, reversible=False)], [], stage="build")
        for mode in ("on", "report"):
            with self.subTest(mode=mode):
                self.set_mode(mode)
                lines = self.ok("decisions").splitlines()
                self.assertEqual(lines[0], f"{a}  build  Export")
                # A build waits for no answer, so the headline does not say that one does.
                self.assertEqual(lines[1], "  3 questions on this item are still open:")
                self.assertEqual(lines.count(self.WAITS), 2)
                self.assertEqual(sum("goes with" in line or "go with" in line for line in lines),
                                 0)
                self.assertIn("      This one waits for you, with no deadline: it was flagged as "
                              "possibly hard to undo.", lines)

    def test_an_item_that_gained_a_door_shows_no_deadline(self):
        # The next tick makes its decisions one-way instead.
        self.set_mode("on")
        cfg = factory_store.load_config(self.path)
        cfg["oneWayDoors"] = [{"name": "reports", "words": ["report"], "paths": []}]
        factory_store.save_config(self.path, cfg)
        self.put([a_decision(1, deadline=self.PASSED)], [])
        self.assertEqual(self.waits_line(),
                         "      This one waits for you, with no deadline: it was flagged as "
                         "possibly hard to undo because of the word \"report\" in the description.")

    def test_an_item_put_at_decide_by_hand_promises_no_default(self):
        # Screened in an earlier stay, its deadline long passed: the tick
        # applies no default to it (_takes_defaults), and nothing says one.
        self.set_mode("on")
        a = self.put([a_decision(1, deadline=self.PASSED)], [], stage="groom")
        self.ok("set-stage", a, "decide")
        self.ok("enable")
        self.assertIn(f"{a}  decide  Export", self.ok("decisions"))
        self.assertEqual(self.waits_line(), self.WAITS)
        self.assertIsNone(self.obj(a)["decisions"][0]["deadline"])

    def test_texts_from_the_backlog_are_printed_one_clean_line_each(self):
        dirty = "Evil\x1b[2K\rname\u2028forged"
        settled = a_decision(2, answer={"text": "Fine\x1b[31m\rred", "by": "operator",
                                        "via": "cli", "at": "2026-12-18T11:00:00Z"},
                             options=[], recommended=None)
        a = self.put([a_decision(1, question="Which\x1b[2J\rformat\u2028now?",
                                 context="Be\x1b[1A\rcause.",
                                 options=[{"key": "a", "label": "C\x1bSV", "leadsTo": "x\ry"},
                                          {"key": "b", "label": "JSON", "leadsTo": "z\u2028w"}]),
                      settled],
                     [{"question": "Where\x1b[1A\r?", "answer": "Here\u2028there.",
                       "source": {"kind": "file", "ref": "src/\x1b[0mapp.py"}}],
                     name=dirty)
        for args in ((), ("--full",)):
            with self.subTest(args=args):
                out = self.ok("decisions", *args)
                for bad in ("\x1b", "\r", "\u2028"):
                    self.assertNotIn(bad, out)
        self.assertEqual(self.ok("decisions", "--full").splitlines(), [
            f"{a}  decide  Evil [2K name forged",
            "  One question needs your answer before this can be built:",
            "  Be [1A cause.",
            "  Q1  Which [2J format now?",
            "      a) C SV (recommended)", "         x y",
            "      b) JSON", "         z w",
            "      This waits for your answer. The factory chooses nothing by itself in this "
            f"project. Left to itself it would go with C SV at {DEADLINE}.",
            "  The factory will go ahead on these unless you say otherwise:",
            "    Engineering choices (1)",
            "    1. Where [1A ? Here there.",
            "      Source: file src/ [0mapp.py.",
            "  Q2  Which format does export 2 use?  ->  Fine [31m red (you)"])

    def test_the_lines_are_the_cards_in_the_cards_order(self):
        # Every pair of factory_asks.decision_lines is one printed line that
        # holds its text, so this surface can leave none out.
        self.assertEqual(set(backlog.DECISION_INDENT) | {"question", "says"},
                         {"head", "context", "question", "option", "leads", "waits", "count",
                          "says", "detail"})
        a = self.put([a_decision(1, detail=MEANING), a_decision(2, reversible=False)],
                     [ASSUMED, dict(CITED, notice="user", says="Only admins see it.")])
        row = core.get_item(core.load(self.path), a)
        cfg = factory_store.load_config(self.path)
        for full in (False, True):
            with self.subTest(full=full):
                card = backlog._decision_card(row, cfg, factory_store.now_utc(), False)
                printed = iter(backlog._decision_lines(row, cfg, full=full))
                for kind, text in factory_asks.decision_lines(card, full):
                    # As printed: spaces that follow each other are one.
                    text = backlog._shown(text[2:] if kind == "says" else text)
                    self.assertTrue(any(text in line for line in printed), (kind, text))
```

Replace

```python
        for words in ("results:", "to add to", "left out (docs", "unfinished:",
                      "why the factory"):
            self.assertNotIn(words, short)
        lines = self.ok("prs", "--full").splitlines()
```

with

```python
        full = self.ok("prs", "--full")
        for words in ("results:", "to add to", "Left out on purpose:", "unfinished:",
                      "why the factory"):
            self.assertNotIn(words, short)
            self.assertIn(words, full)          # a word no form prints would prove nothing
        lines = full.splitlines()
```

Replace

```python
        self.assertEqual(shown["method"], "full")
```

with

```python
        self.assertEqual(shown["method"], "full")

    def test_full_prints_a_long_decision_whole(self):
        # A written answer may hold 1,000 characters, and its line holds the
        # question too: printed under SHOWN_MAX it lost its end.
        answer = "x" * (core.WRITTEN_ANSWER_MAX - 5) + " END."
        self.put("Add the guide", merge_object(
            pr=open_record(who="operator", why=["mode"]),
            decisions=[a_decision(1, options=[], recommended=None, answer={
                "text": answer, "by": "operator", "via": "cli", "at": "2026-12-18T11:00:00Z"})]))
        line = next(line for line in self.ok("prs", "--full").splitlines()
                    if "Which format does export 1 use?" in line)
        self.assertGreater(len(line), backlog.SHOWN_MAX)
        self.assertIn(answer, line)
```

`test_an_item_that_gained_a_door_shows_no_deadline` reads the cause from the item's description, because the fixture's description is where the matcher finds the word first.

In `tests/new_product_backlog_core_test.py`:

Replace

```python
        self.assertEqual(r.stdout.strip(), "new-product-backlog 1.6")
```

with

```python
        self.assertEqual(r.stdout.strip(), "new-product-backlog 1.7")
```

- [ ] **Step 2: Write the failing tests of Telegram's message.**

In `tests/new_product_backlog_factory_notify_test.py`:

Replace everything from the line

```python
class DecisionTextTest(unittest.TestCase):
```

up to, and not including, the line

```python
class DeadlineWordingTest(unittest.TestCase):
```

with this and two empty lines after it

````python
class DecisionTextTest(unittest.TestCase):
    CONTEXT = "SECRET CONTEXT that never leaves the computer."      # decision()'s

    def setUp(self):
        self.item = item()

    def text(self, d=None, mode="on", detail="full", tz="UTC", now=NOW, buttons=True,
             project="proj"):
        return notify.decision_text(project, self.item, d or decision(), mode, detail, tz,
                                    now=now, buttons=buttons)

    def test_full(self):
        self.assertEqual(self.text(decision(context="It decides what can read the file.")),
                         "\n".join([
                             "proj: BL-012 Export the report",
                             "It decides what can read the file.",
                             "Which format does export 1 use?",
                             "A: Option a. The build does a.",
                             "B: Option b. The build does b.",
                             "Recommended: A.",
                             "If nobody answers by 2026-12-21 14:00 UTC, the factory uses "
                             "Option a."]))

    def test_a_decision_with_no_context_has_no_line_for_it(self):
        bare = decision()
        del bare["context"]
        for d in (bare, decision(context=""), decision(context=None)):
            with self.subTest(context=d.get("context")):
                self.assertEqual(self.text(d).split("\n")[:2],
                                 ["proj: BL-012 Export the report",
                                  "Which format does export 1 use?"])

    def test_minimal_and_the_digest_hold_no_context(self):
        # The digest is what says whether a message is sent again: a context
        # in it would send every open question again after an upgrade.
        self.assertNotIn(self.CONTEXT, self.text(detail="minimal"))
        self.assertEqual(decisions.digest(decision()),
                         decisions.digest(decision(context="Something else.")))
        self.assertEqual(decisions.digest(decision()),
                         decisions.digest(decision(detail="The exact meaning.")))

    def test_the_deadline_in_the_configured_zone_and_each_mode(self):
        self.assertTrue(self.text(tz="America/New_York").endswith(
            "If nobody answers by 2026-12-21 09:00 EST, the factory uses Option a."))
        self.assertTrue(self.text(tz="No/Such_Zone").endswith("14:00 UTC, the factory uses "
                                                              "Option a."))
        self.assertTrue(self.text(mode="report").endswith(
            "Waits for your answer. In mode on the factory would use Option a at "
            "2026-12-21 14:00 UTC."))
        late = DEADLINE + timedelta(seconds=1)
        self.assertTrue(self.text(now=late).endswith(
            "The deadline passed: the factory uses Option a on its next tick."))
        self.assertTrue(self.text(mode="report", now=late).endswith(
            "The deadline passed: the factory would have used Option a."))
        self.assertTrue(self.text(decision(recommended="z")).endswith("Waits for your answer."))

    def test_a_doubted_precedent_waits_for_the_operator(self):
        doubted = decision(deadline=None, suggested={"precedent": "D-001", "option": "a",
                                                     "fits": False})
        for mode in ("on", "report"):
            with self.subTest(mode=mode):
                self.assertTrue(self.text(doubted, mode=mode).endswith(
                    "\nThe screen doubts the precedent fits: it waits for you."))
        # A row from before, still holding a deadline, says the same.
        older = dict(doubted, deadline=store.iso(DEADLINE))
        self.assertTrue(self.text(older, now=DEADLINE + timedelta(seconds=1)).endswith(
            "\nThe screen doubts the precedent fits: it waits for you."))
        fits = decision(suggested={"precedent": "D-001", "option": "a", "fits": True})
        self.assertTrue(self.text(fits).endswith("the factory uses Option a."))

    def test_a_one_way_door(self):
        text = self.text(decision(reversible=False))
        self.assertTrue(text.endswith("\nA one-way door: answer in the Decisions tab."))
        self.assertNotIn("deadline", text)

    def test_without_buttons_it_says_where_to_answer(self):
        self.assertTrue(self.text(buttons=False).endswith("\nAnswer in the Decisions tab."))
        self.assertNotIn("Answer in the Decisions tab.", self.text())

    def test_minimal(self):
        self.assertEqual(self.text(detail="minimal"), "A decision is waiting on BL-012.")
        self.assertEqual(self.text(decision(reversible=False), detail="minimal"),
                         "A decision is waiting on BL-012.")

    def test_four_options_at_their_limits_fit_and_nothing_is_cut_but_the_name(self):
        self.item = item(name="N" * 200)
        long = decision(question="Q" * core.QUESTION_MAX, context="C" * core.CONTEXT_MAX, options=[
            {"key": k, "label": k.upper() * core.LABEL_MAX, "leadsTo": "L" * core.LEADS_TO_MAX}
            for k in core.OPTION_KEYS])
        text = self.text(long, project="P" * 300)
        self.assertLessEqual(len(text), notify.MESSAGE_MAX)
        self.assertIn("\n" + "C" * core.CONTEXT_MAX + "\n" + "Q" * core.QUESTION_MAX + "\n", text)
        for k in core.OPTION_KEYS:
            self.assertIn(f"{k.upper()}: {k.upper() * core.LABEL_MAX}. {'L' * core.LEADS_TO_MAX}",
                          text)
        self.assertIn("N" * 77 + "...", text)
        self.assertNotIn("N" * 78, text)

    def test_over_the_limit_the_context_goes_first_then_leads_to_then_the_name(self):
        whole = self.text()
        parts = (self.CONTEXT, "The build does a.", "Export the report")
        self.assertTrue(all(part in whole for part in parts))
        # Each message is made too long for its limit by one unit: one more
        # part goes, and no other. The question and the labels never go.
        for kept in (3, 2, 1, 0):
            with self.subTest(kept=kept):
                self.assertEqual([part in whole for part in parts],
                                 [n >= 3 - kept for n in range(3)])
                self.assertIn("Which format does export 1 use?", whole)
                self.assertIn("A: Option a.", whole)
                size = units(whole)
                with mock.patch.object(notify, "MESSAGE_MAX", size):
                    self.assertEqual(self.text(), whole)           # at the bound: whole
                if kept:
                    with mock.patch.object(notify, "MESSAGE_MAX", size - 1):
                        whole = self.text()

    def test_the_context_is_counted_in_utf16_units(self):
        rocket = decision(context="\U0001F680" * 100)
        size = units(self.text(rocket))
        with mock.patch.object(notify, "MESSAGE_MAX", size):
            self.assertIn("\U0001F680", self.text(rocket))
        with mock.patch.object(notify, "MESSAGE_MAX", size - 1):
            self.assertNotIn("\U0001F680", self.text(rocket))

    def test_text_from_files_is_one_plain_line_and_holds_no_path(self):
        self.item = item(name="Export\nthe ```report```\x1b[2J")
        d = decision(question="Which\u2028format?",
                     context="See ~/notes/plan.txt\nor www.example.com\x1b[1A")
        text = self.text(d, project="my\nproj")
        lines = text.split("\n")
        self.assertEqual(lines[0], "my proj: BL-012 Export the ``report`` [2J")
        self.assertNotIn("```", text)
        self.assertNotRegex(text, "[\x00-\x09\x0b-\x1f\u2028\u2029]")
        self.assertEqual(lines[1], "See \u2026/plan.txt or www[.]example[.]com [1A")
        self.assertEqual(lines[2], "Which format?")
        self.assertNotIn("~/", text)
````

- [ ] **Step 3: Run them and see them fail.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_cli_test.py" -k FactoryDecisionsCliTest
python3 -m unittest discover -s tests -p "new_product_backlog_factory_cli_test.py" -k FactoryPrsCliTest
python3 -m unittest discover -s tests -p "new_product_backlog_factory_notify_test.py" -k DecisionTextTest
python3 -m unittest discover -s tests -p "new_product_backlog_core_test.py" -k VersionTest
```

Expected: 16 failures and errors in the first (`list.index(x): x not in list`, `module 'backlog' has no attribute 'DECISION_INDENT'`, and `usage: backlog.py` with exit code 2 where a test passes `--full` or an id); `test_full_prints_a_long_decision_whole` in the second (the line lost its ` END.`); five in the third (no context in the message); `'new-product-backlog 1.6' != 'new-product-backlog 1.7'` in the last.

- [ ] **Step 4: Print the card.**

In `skills/new-product-backlog/scripts/backlog.py`:

Replace everything from the line

```python
def _deadline_line(d: dict, mode: str, now, waits: bool):
```

up to, and not including, the line

```python
def _precedent_line(p: dict) -> str:
```

with this and two empty lines after it

```python
# What stands in front of each kind of line factory_asks.decision_lines gives,
# under an item's first line. A `question` and a `says` line are made in
# _card_lines: they carry the name `factory decide` takes.
DECISION_INDENT = {"head": "  ", "context": "  ", "option": "      ", "leads": "         ",
                   "waits": "      ", "count": "    ", "detail": "      Detail: "}


def _decision_card(item: dict, cfg: dict, now, stopped: bool):
    """The item's decision card as factory.status builds a board entry's
    `questionsAsk`, with two differences. Each deadline is said as the row
    stores it: the command line knows no zone of the operator's. And the
    door check runs (item_door_record), which the status, asked on every
    refresh of the tab, leaves to the next tick: an item at decide that has
    a door today takes no default, so no sentence promises one."""
    import factory_asks
    import factory_decisions as fd
    obj, waits = item["factory"], {}
    door = fd.item_door_record(item, cfg) if obj.get("stage") == "decide" else None
    for d in fd.open_ones(obj):
        when = d.get("deadline") if isinstance(d.get("deadline"), str) else ""
        waits[d.get("id")] = fd.waits_text(item, d, cfg, now, when, stopped)
        if door is not None and d.get("reversible") is True:
            waits[d.get("id")] = {"text": factory_asks.waits("door", door=door), "clock": False}
    return factory_asks.decision_card(item, waits)


def _suggested_line(d: dict) -> str:
    """The earlier answer an open decision was matched with, in the words of
    the tab's card (dxCards; SuggestedLineTabTest ties them)."""
    s = d["suggested"]
    label = next((o.get("label") for o in d.get("options") or []
                  if isinstance(o, dict) and o.get("key") == s.get("option")), s.get("option"))
    return f"An earlier answer of yours ({s.get('precedent')}) would choose: {label}."


def _source_line(assumption: dict) -> str:
    """Where an assumption comes from, in the words of the tab's card."""
    import factory_decisions as fd
    if not isinstance(assumption.get("source"), dict):
        return "No source: the factory assumed it."
    return f"Source: {fd.source_words(assumption['source'])}."


def _card_lines(obj: dict, card, full: bool) -> list:
    """The item's decision card as `factory decisions` prints it: the lines
    of factory_asks.decision_lines, which the tab's dxAskLines equals. A
    question is shown with its id and an assumption with its number, counted
    from 1 in the stored list: `factory decide` takes those. Two facts of
    the row that the card does not hold stand beside them: the earlier
    answer a decision was matched with and, with `full`, where an assumption
    comes from. Every text through _shown, with `full` whole."""
    import factory_asks
    if card is None:
        return []
    most = None if full else SHOWN_MAX
    row = {d["id"]: d for d in obj.get("decisions") or [] if isinstance(d, dict)}
    asked = iter([row[d["id"]] for d in card["open"]])
    assumed = iter(card["user"] + (card["engineering"] if full else []))
    lines, current = [], {}
    for kind, text in factory_asks.decision_lines(card, full):
        if kind == "question":
            current = next(asked)
            lines.append(f"  {_shown(current['id'])}  {_shown(text, most)}")
        elif kind == "says":
            index = next(assumed)["index"]
            lines.append(f"    {index + 1}. " + _shown(text[2:], most))     # after its "- "
            if full:
                lines.append("      " + _shown(_source_line(obj["assumptions"][index]), most))
        else:
            lines.append(DECISION_INDENT[kind] + _shown(text, most)
                         + (":" if kind == "head" else ""))
        if kind == "waits" and isinstance(current.get("suggested"), dict):
            lines.append("      " + _shown(_suggested_line(current), most))
    return lines


def _decision_lines(item: dict, cfg: dict, now=None, stopped: bool = False,
                    full: bool = False, path=None) -> list:
    """One item for `factory decisions`: its first line, its decision card
    (_card_lines), its settled decisions, the command that prints the rest
    (`path` as it was typed; None, or `full`, prints none) and the Continue
    hint. `now` is the clock (store.now_utc by default); `stopped` says the
    factory is switched off or stopped. Every text from the backlog is
    printed through _shown, whole with `full`."""
    import factory_decisions as fd
    import factory_store
    obj, most = item["factory"], None if full else SHOWN_MAX
    now = now or factory_store.now_utc()
    lines = [f"{_shown(item['id'])}  {_shown(obj['stage'])}  {_shown(item['name'])}"]
    card = _decision_card(item, cfg, now, stopped)
    lines += _card_lines(obj, card, full)
    for d in obj.get("decisions") or []:
        if isinstance(d, dict) and "answer" in d:
            lines.append(f"  {_shown(d['id'])}  {_shown(d['question'], most)}  ->  "
                         f"{_shown(fd.answer_text(d), most)} ({_shown(fd.who(d['answer']))})")
    if path is not None and not full and card is not None and (
            card["user"] or card["engineering"] or any(d["detail"] for d in card["open"])):
        lines.append(f"  Full detail: factory decisions {shlex.quote(str(path))} "
                     f"{_shown(item['id'])} --full")
    if _awaits_continue(obj):
        lines.append(f'  nothing to ask: run "factory decide <path> {_shown(item["id"])} '
                     '--continue"')
    return lines
```

Replace

```python
  factory decisions <path> [--json]    (the decisions and assumptions waiting on you)
```

with

```python
  factory decisions <path> [<id>] [--full] [--json]   (the decisions and assumptions waiting on you)
```

Replace

```python
__version__ = "1.6"
```

with

```python
__version__ = "1.7"
```

Replace

```python
        lines += ["      - " + _shown(line) for line in section["lines"]]
```

with

```python
        # Whole: each text in it was bounded when the section was made, and a
        # decision with a long written answer is longer than SHOWN_MAX.
        lines += ["      - " + _shown(line, None) for line in section["lines"]]
```

Replace

```python
def _shown(value) -> str:
```

with

```python
def _shown(value, most=SHOWN_MAX) -> str:
```

Replace

```python
    arrive with a pull. Anything but text is shown as text first."""
    import factory_store
    return factory_store.one_line(value if isinstance(value, str) else str(value), SHOWN_MAX)
```

with

```python
    arrive with a pull. Anything but text is shown as text first. At most
    `most` characters; None, for what --full prints whole, is no cut: the
    line is still one plain line."""
    import factory_store
    return factory_store.one_line(value if isinstance(value, str) else str(value), most)
```

Replace

```python
        items = _decision_items(core.load(path))
```

with

```python
        data = core.load(path)
        items = _decision_items(data)
        if args.id is not None:
            core.get_item(data, args.id)        # an unknown id is an error, not "nothing waits"
            items = [item for item in items if item["id"] == args.id]
```

Replace

```python
        mode = factory_store.stage_mode(cfg, "questions")
        waits = not cfg["enabled"] or factory_store.stopped(path) is not None
        now = factory_store.now_utc()
        lines = [line for item in items
                 for line in _decision_lines(item, mode, now, waits, cfg)]
```

with

```python
        stopped = not cfg["enabled"] or factory_store.stopped(path) is not None
        now = factory_store.now_utc()
        # The path as it was typed: a command the operator can type again.
        lines = [line for item in items
                 for line in _decision_lines(item, cfg, now, stopped, args.full, path)]
```

Replace

```python
    fp = fsub.add_parser("decisions"); fp.add_argument("path")
```

with

```python
    fp = fsub.add_parser(
        "decisions", help="list the questions that wait for you and what was assumed",
        description="List the questions that wait for you, with what each choice leads to and "
                    "what happens if you do not answer, and what the factory goes ahead on "
                    "unless you say otherwise.")
    fp.add_argument("path")
    fp.add_argument("id", nargs="?", help="only this item")
    fp.add_argument("--full", action="store_true",
                    help="also print the exact technical meaning of each question and "
                         "assumption, every engineering choice with its number, and where each "
                         "assumption comes from; long lines are printed whole")
```

Replace

```python
                    help="dispute assumption N, as numbered by factory decisions")
```

with

```python
                    help="dispute assumption N, as numbered by factory decisions --full")
```

- [ ] **Step 5: Send the context.**

In `skills/new-product-backlog/scripts/factory_notify.py`:

Replace

```python
its own line. No message sets parse_mode. A decision's context is never sent, and no text holds the
token or a path beyond a file name.
```

with

```python
its own line. No message sets parse_mode. No text holds the token or a path
beyond a file name. A decision's context is sent at the detail full, as the
line before its question, and is the first thing left out of a message that
is too long. It is no part of the decision's digest, so no message is sent
again because of it.
```

Replace

```python
    item's id and name, the question, one line per option ("A: <label>.
    <leadsTo>"), the recommendation and the deadline sentence; a one-way
    door ends with DOOR_END, and a reversible decision sent with no buttons
    with NO_BUTTONS_END. Within MESSAGE_MAX: the options' leadsTo go first,
    then the item's name; never the question or a label. Minimal: "A
    decision is waiting on <id>." The decision's context is never sent."""
```

with

```python
    item's id and name, the decision's context as one line (when it has
    one), the question, one line per option ("A: <label>. <leadsTo>"), the
    recommendation and the deadline sentence; a one-way door ends with
    DOOR_END, and a reversible decision sent with no buttons with
    NO_BUTTONS_END. Within MESSAGE_MAX: the context goes first, then the
    options' leadsTo, then the item's name; never the question or a label.
    Minimal: "A decision is waiting on <id>."."""
```

Replace

```python

    def build(leads: bool, name: bool) -> str:
        lines = [_heading(project, item, name),
                 plain(decision.get("question"), core.QUESTION_MAX)]
```

with

```python
    context = plain(decision.get("context"), core.CONTEXT_MAX)

    def build(why: bool, leads: bool, name: bool) -> str:
        lines = [_heading(project, item, name)]
        if why and context:
            lines.append(context)
        lines.append(plain(decision.get("question"), core.QUESTION_MAX))
```

Replace

```python
    for leads, name in ((True, True), (False, True), (False, False)):
        text = build(leads, name)
```

with

```python
    for parts in ((True, True, True), (False, True, True), (False, False, True),
                  (False, False, False)):
        text = build(*parts)
```

- [ ] **Step 6: The version in the three documents.** `test_version_flag` holds the code to it, and a reader finds it in these. Only the number changes here.

In `CLAUDE.md` replace `` own interface version (`1.6`) `` with `` own interface version (`1.7`) ``. In `README.md` replace `` `new-product-backlog 1.6` `` with `` `new-product-backlog 1.7` `` and `(CLI 1.6) are the launcher` with `(CLI 1.7) are the launcher`. In `skills/new-product-backlog/SKILL.md` replace `` `backlog.py factory ...` (CLI 1.6) `` with `` `backlog.py factory ...` (CLI 1.7) `` and `` `new-product-backlog 1.6` `` with `` `new-product-backlog 1.7` ``. Leave the "What is new in 0.20.0" texts, which say what was true then.

- [ ] **Step 7: Run the tests and see them pass.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_cli_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_notify_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_core_test.py" -k VersionTest
```

Expected: `OK` three times (the writer saw 190 tests in the first and 186 in the second). `DeadlineWordingTest` is in the second and passes untouched. See that the new test can fail: in `_pull_detail` put `_shown(line)` for `_shown(line, None)`, run `-k test_full_prints_a_long_decision_whole`, see it fail, and put it back.

- [ ] **Step 8: Commit.**

```bash
git add -- skills/new-product-backlog/scripts/backlog.py skills/new-product-backlog/scripts/factory_notify.py tests/new_product_backlog_factory_cli_test.py tests/new_product_backlog_factory_notify_test.py tests/new_product_backlog_core_test.py README.md CLAUDE.md skills/new-product-backlog/SKILL.md
git commit -m "feat(factory): factory decisions prints the questions as the tab says them" -m "- each question with why it matters, what each choice leads to and why it waits; what users
  will notice is listed and the engineering choices are counted
- an item's id and --full: the exact meaning, every choice and its source, long lines whole
  (factory prs --full prints a long decision whole too)
- Telegram sends the line on why a question matters, at the detail full
- the CLI is 1.7" -m "Co-Authored-By: YOUR MODEL NAME <noreply@anthropic.com>" -- skills/new-product-backlog/scripts/backlog.py skills/new-product-backlog/scripts/factory_notify.py tests/new_product_backlog_factory_cli_test.py tests/new_product_backlog_factory_notify_test.py tests/new_product_backlog_core_test.py README.md CLAUDE.md skills/new-product-backlog/SKILL.md
```

### Task 12: The tab's questions and review cards, and the switch of the deadline sentences

**Files:**

- Modify: `E` (the CSS line `.dx-door`; `fxReviewCard`; `fxMergeTarget`; `fxReadyRows`; the new block `dxAskLines` before `dxDeadlineText`; `dxDeadlineText`; `dxCards`; the DOM code: `fxNoteField`, `fxGroomAgainButton`, `fxReviewCardEl`, `fxParkedRowEl`, the Ready table's head, the line under "Waiting on you" in `dxWaitingPanel`, `dxUI`, `dxCardsNow`, `dxRefreshDeadlines`, `dxFold`, `dxOpenEl`, `dxAssumedEls`, `dxAssumptionEl`, `dxCardEl` and the callers of `dxCards`)
- Modify: `S/factory_notify.py` (`DOOR_END`, `DEADLINE_TEXTS`, `decision_text`)
- Test: `T/editor_prompts.test.mjs` (the review-card sections; everything from the section `dxDeadlineText` to the section `dxCount`)
- Test: `T/support.py` (`EDITOR_PAGE`, `requires_node`, `run_tab`)
- Test: `T/new_product_backlog_factory_cli_test.py` (new `DecisionLinesTabTest`, `SuggestedLineTabTest`, `CardWordsTabTest`)
- Test: `T/new_product_backlog_factory_notify_test.py` (`DecisionTextTest`, `DeadlineWordingTest`)
- Test: `T/new_product_backlog_factory_tick_test.py` (`test_a_decision_that_becomes_one_way_replaces_its_message`)

**Interfaces:**

- Consumes, from Task 5: a board entry's `questionsAsk` (the card of `asks.decision_card`), `asks.WAITS` with its ten keys, `asks.decision_lines`, `decisions.waits_text`. From Task 7: a board entry's `ask`, `{"headline", "proposes", "why", "accept", "notes"}`; `asks.CARDS`, `asks.CARD_NOTES`, `asks.card(item, plan=None, stale=None)`; the entry has `ask` only at `decide`. From Task 11: `backlog._suggested_line`, `backlog._source_line`.
- Produces: in the page `dxAskLines(card, full)`; `dxDeadlineText(decision, nowMs, mode, waits)` in the new words; `dxCards(board, nowMs, mode, waits, deadlineText, askLines)`; `fxReviewCard(entry)` with `headline`, `proposes`, `why`, `acceptLine`, `notes` and `route.words`, and without `REASONS`, `reasons`, `verdictText` and `acceptNote`. In Python `factory_notify.DEADLINE_TEXTS` as a view of `asks.WAITS`; `DOOR_END` is gone. In `T/support.py` `run_tab(helpers, call, cases)` and `requires_node`, which Task 13 uses.

**What this does and why.** The tab draws the words the server sends, and holds none of its own for a review card. A question shows why it matters, the question, what each choice leads to and why it waits; its exact meaning and the engineering choices are in closed parts. A review card says what the factory suggests, why, and what Accept does ("Settled while planning", items 9 to 13).

**The switch is one commit.** `DeadlineWordingTest` ties `factory_notify.DEADLINE_TEXTS` to `dxDeadlineText`, so the sentences on Telegram, the page's helper, the page's second copy inside `dxCards` (which goes: the helper is handed in) and every test that quotes an old sentence change together. Never commit a part of this task alone.

**When the page says a sentence itself.** Only when the sent line has `clock` true, because a page stays open after a deadline and the server's sentence would then be untrue. Every other line is shown as sent: only Python names the cause of a flag.

**Each sentence the page adds, and the code that makes it true:**

| Sentence | True because |
|---|---|
| "This was flagged as possibly hard to undo (...), so the factory will not merge it by itself." | the triage record holds a door; `intake._accept` lowers a proposed `hands-off` to `operator-merges` for such an item and refuses an explicit one |
| "What flagged it: ..." | the decision's own `door` |
| "An earlier answer of yours (D-003) would choose: ..." | the decision's `suggested`; the same words as `backlog._suggested_line` |
| "... send this item back to be looked at again, or remove it." on a merge whose target is gone or closed | the page's own items: the server's card does not see the target's status, and `_merge` refuses such a target |
| no assumptions and no "go ahead" line on an item away from `decide` and `build` | nothing goes ahead on them there, and a groom clears them; today's rule that an open decision is still shown stays, under the headline the server sends ("... on this item is still open") |
| "When a question has a time to answer by and you do not answer by then, the factory goes with the answer it suggested." (mode `on`) | `decisions._default_due`: only an open, reversible decision with a deadline takes its recommended option. One without a deadline says for itself why it waits |
| "The factory chooses nothing by itself in this project. An item goes on only when you have answered its questions or pressed Continue." (mode `report`) | `ready_to_leave` needs no open decision and `confirmedAt` in this mode, and no default is applied |
| "The factory asks no new questions in this project. What is here was asked before." (mode `off`) | the questions run is not started while its mode is `off` |
| the Ready table's "The factory merges it", "You merge it", "Ask me questions first" | the route on the triage record, in the review card's three words; a value no choice has is shown as it is, and no record is "not chosen yet" |

**When Accept is offered.** By the page's own rules, as today, with one more: a split or a merge whose card says nothing of Accept (`ask.accept` is `null`) has no Accept, because the server sees a refusal the page cannot (no record of what the groom read, an item that names itself). Every other card keeps its button when `accept` is `null`: for a new name on an item that changed since, the same button with "Without the suggested changes" ticked still works, and the server's note above it says so.

**What must not change.** The values the controls send (`hands-off`, `operator-merges`, `needs-decisions`; the note "Groom again: ...", which is the next groom's input), every body `dxDecideBody` and the review actions build, the stored `question` a dispute sends, `dxCount`, the refresh every 30 seconds, and the push, link and send-back of a pull request's row. DOM is built with `h()` and `textContent`.

- [ ] **Step 1: Write the failing tests of the page.**

In `tests/editor_prompts.test.mjs`:

Replace everything from the line

```js
/* ---------- The Decisions tab: dxDeadlineText ---------- */
```

up to, and not including, the line

```js
/* ---------- dxCount: the tab's badge and the Factory tab's "Needs you" line ---------- */
```

with this and one empty line after it

```js
/* ---------- The Decisions tab: dxDeadlineText ---------- */
const DNOW = Date.parse("2026-12-19T12:00:00Z");
const storeOpts = [
  { key: "b", label: "Use SQLite", leadsTo: "One file, no server to run." },
  { key: "a", label: "Use Postgres", leadsTo: "A server to run and back up." }];
const dOpen = { id: "Q1", question: "Which store keeps the rows?", context: "BL-020 keeps rows " + IMG,
  options: storeOpts, recommended: "b", reversible: true, door: null,
  raisedAt: "2026-12-18T12:00:00Z", raisedBy: "factory", deadline: "2026-12-20T12:00:00Z" };
const dDoor = { id: "Q2", question: "Drop the old table?",
  options: [{ key: "a", label: "Drop it", leadsTo: "The data is gone." },
            { key: "b", label: "Keep it", leadsTo: "Two tables for a while." }],
  recommended: "a", reversible: false, door: "database", raisedAt: "2026-12-18T12:00:00Z",
  raisedBy: "factory", deadline: null };
const dSuggested = { id: "Q3", question: "Which port?",
  options: [{ key: "a", label: "8080", leadsTo: "The usual one." },
            { key: "b", label: "9090", leadsTo: "Free on CI." }],
  recommended: "a", reversible: true, door: null, raisedAt: "2026-12-18T12:00:00Z",
  raisedBy: "factory", deadline: "2026-12-19T06:00:00Z",
  suggested: { precedent: "D-003", option: "b", fits: false } };
const dByCli = { id: "Q4", question: "Which log level?",
  options: [{ key: "a", label: "Info", leadsTo: "Quiet." }, { key: "b", label: "Debug", leadsTo: "Loud." }],
  recommended: "a", reversible: true, door: null, raisedAt: "2026-12-18T12:00:00Z", raisedBy: "factory",
  deadline: "2026-12-20T12:00:00Z",
  answer: { option: "b", by: "operator", via: "cli", at: "2026-12-18T13:00:00Z", note: "we need traces",
            matched: false } };
const dWritten = { id: "Q5", question: "Is the cache right?", context: "The factory assumed: yes.",
  options: [], reversible: true, raisedAt: "2026-12-18T14:00:00Z", raisedBy: "operator", deadline: null,
  answer: { text: "No: keep both caches " + IMG, by: "operator", via: "tab", at: "2026-12-18T14:00:00Z" } };
const dByPrecedent = { id: "Q1", question: "Which queue?",
  options: [{ key: "a", label: "Redis", leadsTo: "Another server." }, { key: "b", label: "SQLite", leadsTo: "One file." }],
  recommended: "b", reversible: true, door: null, raisedAt: "2026-12-19T08:00:00Z", raisedBy: "factory",
  deadline: "2026-12-21T08:00:00Z",
  answer: { option: "b", by: "precedent", at: "2026-12-19T08:00:00Z", precedent: "D-001" } };
const dByDefault = { id: "Q2", question: "Retry how often?",
  options: [{ key: "a", label: "Three times", leadsTo: "Then give up." }, { key: "b", label: "Forever", leadsTo: "Never give up." }],
  recommended: "a", reversible: true, door: null, raisedAt: "2026-12-17T08:00:00Z", raisedBy: "factory",
  deadline: "2026-12-19T08:00:00Z", answer: { option: "a", by: "default", at: "2026-12-19T09:00:00Z" } };
const dByTelegram = { id: "Q3", question: "Ship on Friday?",
  options: [{ key: "a", label: "Yes", leadsTo: "Ships now." }, { key: "b", label: "No", leadsTo: "Waits." }],
  recommended: "b", reversible: true, door: null, raisedAt: "2026-12-18T08:00:00Z", raisedBy: "factory",
  deadline: "2026-12-20T08:00:00Z",
  answer: { option: "zz", by: "operator", via: "telegram", at: "2026-12-19T10:00:00Z" } };

// The sentences are factory_asks.WAITS. DeadlineWordingTest compares them with Python's.
const FLAGGED = "This one waits for you, with no deadline: it was flagged as possibly hard to undo.";
const DOUBTED = "An earlier answer of yours may fit here, but the factory is not sure it does. " +
  "This waits for your answer.";
const WAITING = "This waits for your answer. Nothing is chosen for you.";
const BY_ITSELF = "This waits for your answer. The factory chooses nothing by itself in this project. " +
  "Left to itself it would ";
assert.equal(dxDeadlineText(dOpen, DNOW, "on"),
  "If you do not answer by 2026-12-20 12:00 UTC, the factory goes with Use SQLite.");
assert.equal(dxDeadlineText(dOpen, DNOW, "report"),
  BY_ITSELF + "go with Use SQLite at 2026-12-20 12:00 UTC.");
// An earlier answer the factory doubts fits: no default, whatever the deadline says.
for (const mode of ["on", "report", undefined]) {
  assert.equal(dxDeadlineText(dSuggested, DNOW, mode), DOUBTED);
  assert.equal(dxDeadlineText(Object.assign({}, dSuggested, { deadline: null }), DNOW, mode), DOUBTED);
}
const dFits = Object.assign({}, dSuggested, { suggested: { precedent: "D-003", option: "b", fits: true } });
assert.equal(dxDeadlineText(dFits, DNOW, "report"), BY_ITSELF + "have gone with 8080 by now.");
assert.equal(dxDeadlineText(dFits, DNOW, "on"),
  "The time to answer has passed. The factory goes with 8080 the next time it runs.");
// A flagged one stays flagged, doubted or not.
assert.equal(dxDeadlineText(Object.assign({}, dSuggested, { reversible: false }), DNOW, "on"), FLAGGED);
assert.equal(dxDeadlineText(dDoor, DNOW, "on"), FLAGGED);
assert.equal(dxDeadlineText(dDoor, DNOW, "report"), FLAGGED);
// A reversible decision with nothing to fall back on waits too.
assert.equal(dxDeadlineText(Object.assign({}, dOpen, { recommended: "zz" }), DNOW, "on"), WAITING);
assert.equal(dxDeadlineText(Object.assign({}, dOpen, { deadline: null }), DNOW, "on"), WAITING);
assert.equal(dxDeadlineText(null, DNOW, "on"), FLAGGED);
// Mode off (or no mode) speaks as report does.
assert.equal(dxDeadlineText(dOpen, DNOW, undefined), dxDeadlineText(dOpen, DNOW, "report"));

// The deadline instant itself has passed.
const atDeadline = Date.parse(dOpen.deadline);
const NEXT = "The time to answer has passed. The factory goes with Use SQLite the next time it runs.";
assert.equal(dxDeadlineText(dOpen, atDeadline, "on"), NEXT);
assert.equal(dxDeadlineText(dOpen, atDeadline, "report"), BY_ITSELF + "have gone with Use SQLite by now.");
assert.equal(dxDeadlineText(dOpen, atDeadline - 1, "on"),
  "If you do not answer by 2026-12-20 12:00 UTC, the factory goes with Use SQLite.");
// Waits: a passed deadline is then used once the factory runs again, in mode on only.
assert.equal(dxDeadlineText(dOpen, atDeadline, "on", true),
  "The time to answer has passed. The factory goes with Use SQLite once it is running again.");
assert.equal(dxDeadlineText(dOpen, atDeadline, "on", false), NEXT);
assert.equal(dxDeadlineText(dOpen, atDeadline, "report", true),
  dxDeadlineText(dOpen, atDeadline, "report", false));
// A decision that does not say it is reversible (missing, or not the boolean true) is flagged.
for (const reversible of [undefined, null, "true", 1, false]) {
  const d = Object.assign({}, dOpen);
  if (reversible === undefined) delete d.reversible; else d.reversible = reversible;
  assert.equal(dxDeadlineText(d, DNOW, "on"), FLAGGED, String(reversible));
}

/* ---------- dxAskLines: the decision card as lines ---------- */
// DecisionLinesTabTest runs it beside factory_asks.decision_lines; here, its shape.
const askCard = { headline: "One question needs your answer before this can be built",
  open: [{ id: "Q1", context: "Rows are kept " + IMG, question: "Which store?",
    options: [{ key: "b", label: "SQLite", leadsTo: "One file.", recommended: true },
              { key: "a", label: "Postgres", leadsTo: "", recommended: false }],
    waits: "It waits.", clock: false, detail: "rows.py keeps them" }],
  goes: "The factory will go ahead on these unless you say otherwise",
  user: [{ index: 1, text: "Reports are kept.", question: "q", answer: "a", detail: "" }],
  engineering: [{ index: 0, text: "Which folder? src/db.", question: "q", answer: "a", detail: "src/db" }] };
assert.deepEqual(dxAskLines(askCard, true), [
  ["head", "One question needs your answer before this can be built"],
  ["context", "Rows are kept " + IMG], ["question", "Which store?"],
  ["option", "b) SQLite  (recommended)"], ["leads", "One file."], ["option", "a) Postgres"],
  ["waits", "It waits."], ["detail", "rows.py keeps them"],
  ["head", "The factory will go ahead on these unless you say otherwise"],
  ["count", "What users will notice (1)"], ["says", "- Reports are kept."],
  ["count", "Engineering choices (1)"], ["says", "- Which folder? src/db."], ["detail", "src/db"]]);
assert.deepEqual(dxAskLines(askCard, false), dxAskLines(askCard, true).filter(function (l, i) {
  return l[0] !== "detail" && i !== 12;           // no detail, and the engineering choices are a count
}));
for (const none of [undefined, null, {}, [], "x", { open: "x", user: [null, 7], engineering: {} }]) {
  assert.deepEqual(dxAskLines(none, true), [], JSON.stringify(none));
}

/* ---------- dxCards: one card per item that has something for the Decisions tab ---------- */
const deciding = {
  id: "BL-020", name: "Keep the rows", priority: "high", stageSince: "2026-12-18T12:00:00Z", attempts: {},
  questions: { at: "2026-12-18T11:00:00Z", run: "r1", screenedAt: "2026-12-18T12:00:00Z", screenRun: "r2",
               asked: 3, assumed: 1, answered: 1, dropped: 0 },
  decisions: [dOpen, dDoor, dSuggested, dByCli, dWritten, "junk"],
  assumptions: [{ question: "Which folder?", answer: "src/db. Where the rest lives.",
                  source: { kind: "file", ref: "src/db/__init__.py" } },
                "junk",
                { question: "Log in JSON?", answer: "Yes. Machines read it.", source: null }],
};
const waitingOnly = { id: "BL-021", name: "Only Continue", priority: "low", stageSince: "2026-12-17T09:00:00Z",
  attempts: {}, questions: { at: "t", screenedAt: "2026-12-17T09:00:00Z", asked: 0, assumed: 0, answered: 0, dropped: 0 } };
const vagueItem = { id: "BL-022", name: "Too vague", stageSince: "2026-12-16T09:00:00Z",
  questions: { screenedAt: "t", tooMany: ["a", "b", "c", "d", "e", "f"] },
  review: { since: "t", reasons: ["too-many-questions"] } };
const confirmed = { id: "BL-023", name: "Confirmed", stageSince: "2026-12-16T10:00:00Z",
  questions: { screenedAt: "t" }, confirmedAt: "2026-12-16T11:00:00Z" };
const notScreened = { id: "BL-027", name: "Not screened", stageSince: "2026-12-16T12:00:00Z",
  questions: { at: "t", run: "r" } };
const building = { id: "BL-024", name: "Being built", stageSince: "2026-12-19T09:00:00Z",
  questions: { screenedAt: "t" }, decisions: [dByPrecedent, dByDefault, dByTelegram], assumptions: [],
  confirmedAt: "2026-12-19T09:00:00Z", triage: { route: "needs-decisions" } };
const verifying = { id: "BL-025", name: "Past build", stageSince: "2026-12-15T09:00:00Z",
  decisions: [dByDefault], assumptions: [{ question: "q", answer: "a", source: null }] };
const dxBoard = {
  decide: [deciding, waitingOnly, vagueItem, confirmed, notScreened],
  build: [building], verify: [verifying],
  questions: [{ id: "BL-026", name: "Asking", stageSince: "2026-12-14T09:00:00Z" }],
};
// questionsAsk as the server sends it (factory_asks.decision_card, whose real texts
// CardWordsTabTest and DecisionLinesTabTest run through the tab): a line that changes
// with the time carries clock.
const asked = (it, clock) => Object.assign({}, it, { questionsAsk: {
  headline: "Headline of " + it.id,
  open: (it.decisions || []).filter((d) => d && d.id && !d.answer).map((d) => ({ id: d.id,
    context: d.context || "", question: d.question, options: [], detail: d.detail || "",
    waits: "Sent for " + d.id + ".", clock: (clock || []).indexOf(d.id) >= 0 })),
  goes: "Goes ahead.",
  user: (it.assumptions || []).map((a, i) => ({ a: a, i: i })).filter((x) => x.a.notice === "user")
    .map((x) => ({ index: x.i, text: x.a.says, question: x.a.question, answer: x.a.answer, detail: x.a.detail || "" })),
  engineering: (it.assumptions || []).map((a, i) => ({ a: a, i: i }))
    .filter((x) => x.a.question && x.a.notice !== "user")
    .map((x) => ({ index: x.i, text: x.a.question + " " + x.a.answer, question: x.a.question,
      answer: x.a.answer, detail: x.a.detail || "" })) } });
const cardsOf = (board, now, mode, waits) => dxCards(board, now, mode, waits, dxDeadlineText, dxAskLines);
const askedBoard = Object.assign({}, dxBoard, { decide: [asked(deciding, ["Q1"])].concat(dxBoard.decide.slice(1)),
  build: [building] });
const cards = cardsOf(askedBoard, DNOW, "on");
assert.deepEqual(cards.map((c) => c.id), ["BL-021", "BL-020", "BL-024"]);    // oldest stageSince first

assert.deepEqual(cards[0], { id: "BL-021", name: "Only Continue", since: "2026-12-17T09:00:00Z",
  stage: "decide", headline: "", goes: "", open: [], settled: [], user: [], userHead: "",
  engineering: [], engineeringHead: "", canContinue: true });

const c20 = cards[1];
assert.equal(c20.since, "2026-12-18T12:00:00Z");
assert.equal(c20.stage, "decide");
assert.equal(c20.headline, "Headline of BL-020");
assert.equal(c20.canContinue, false);                       // decisions are still open
assert.deepEqual(c20.open[0], {
  id: "Q1", question: "Which store keeps the rows?", context: "BL-020 keeps rows " + IMG,
  options: [{ key: "b", label: "Use SQLite", leadsTo: "One file, no server to run.", recommended: true,
              line: "b) Use SQLite  (recommended)" },
            { key: "a", label: "Use Postgres", leadsTo: "A server to run and back up.", recommended: false,
              line: "a) Use Postgres" }],
  flagged: false, door: null, detail: "",
  deadlineText: "If you do not answer by 2026-12-20 12:00 UTC, the factory goes with Use SQLite.",
  suggestion: null });
assert.equal(c20.open[1].flagged, true);
assert.equal(c20.open[1].door, "database");
assert.equal(c20.open[1].context, "");
assert.equal(c20.open[1].deadlineText, "Sent for Q2.");       // its words do not change with the time
assert.equal(c20.open[2].deadlineText, "Sent for Q3.");
assert.deepEqual(c20.open[2].suggestion, { precedent: "D-003", option: "b",
  text: "An earlier answer of yours (D-003) would choose: 9090." });
assert.deepEqual(c20.settled, [
  { id: "Q4", question: "Which log level?", answerText: "Debug. Loud.", byText: "you (command line)",
    canChange: true, at: "2026-12-18T13:00:00Z", note: "we need traces",
    options: [{ key: "a", label: "Info", leadsTo: "Quiet.", recommended: true, line: "a) Info  (recommended)" },
              { key: "b", label: "Debug", leadsTo: "Loud.", recommended: false, line: "b) Debug" }] },
  { id: "Q5", question: "Is the cache right?", answerText: "No: keep both caches " + IMG,
    byText: "you (in the editor)", canChange: true, at: "2026-12-18T14:00:00Z", note: "", options: [] }]);
// Numbered as the server counts them: the objects only, from 1 (the second record is junk).
assert.deepEqual(c20.engineering, [
  { index: 1, text: "Which folder? src/db. Where the rest lives.", question: "Which folder?",
    answer: "src/db. Where the rest lives.", detail: "", source: "file src/db/__init__.py" },
  { index: 2, text: "Log in JSON? Yes. Machines read it.", question: "Log in JSON?",
    answer: "Yes. Machines read it.", detail: "", source: null }]);
assert.equal(c20.engineeringHead, "Engineering choices (2)");
assert.deepEqual([c20.user, c20.userHead], [[], ""]);

// What a user would notice is its own list; a dispute still names the stored question and number.
const noticing = asked({ id: "BL-040", name: "n", stageSince: "s", assumptions: [
  { question: "Which folder?", answer: "src/db.", source: null, detail: "src/db holds the rows" },
  { question: "Keep warnings?", answer: "Yes.", source: null, says: "Warnings are kept " + IMG, notice: "user",
    detail: "report.warnings" }] });
const seen = cardsOf({ build: [noticing] }, DNOW, "on")[0];
assert.deepEqual(seen.user, [{ index: 2, text: "Warnings are kept " + IMG, question: "Keep warnings?",
  answer: "Yes.", detail: "report.warnings", source: null }]);
assert.equal(seen.userHead, "What users will notice (1)");
assert.equal(seen.engineeringHead, "Engineering choices (1)");
assert.equal(seen.engineering[0].detail, "src/db holds the rows");
assert.equal(seen.goes, "Goes ahead.");
// An index that names nothing stored is left out, never thrown on.
const lost = Object.assign({}, noticing, { questionsAsk: Object.assign({}, noticing.questionsAsk,
  { user: [{ index: 9, text: "t" }, { text: "t" }, null] }) });
assert.deepEqual(cardsOf({ build: [lost] }, DNOW, "on")[0].user, []);

const c24 = cards[2];
assert.equal(c24.stage, "build");
assert.deepEqual(c24.open, []);                             // settled only: no questionsAsk, still a card
assert.equal(c24.canContinue, false);
assert.deepEqual(c24.settled.map((s) => [s.id, s.answerText, s.byText, s.canChange]), [
  ["Q1", "SQLite. One file.", "precedent D-001", true],
  ["Q2", "Three times. Then give up.", "the default at its deadline", true],
  ["Q3", "zz", "you (Telegram)", true]]);                   // an option that is gone: its key

// A line that changes with the time is dxDeadlineText's, in either mode, running or not.
for (const mode of ["on", "report"]) {
  for (const now of [DNOW, atDeadline]) {
    for (const waits of [true, false]) {
      const got = cardsOf({ decide: [asked(deciding, ["Q1", "Q2", "Q3"])] }, now, mode, waits)[0].open
        .map((o) => o.deadlineText);
      assert.deepEqual(got, [dOpen, dDoor, dSuggested].map((d) => dxDeadlineText(d, now, mode, waits)),
        mode + " " + waits);
      // One that does not is the sent sentence, whatever the clock and the mode say.
      const still = cardsOf({ decide: [asked(deciding, [])] }, now, mode, waits)[0].open.map((o) => o.deadlineText);
      assert.deepEqual(still, ["Sent for Q1.", "Sent for Q2.", "Sent for Q3."], mode + " " + waits);
    }
  }
}
// A build item keeps its card in "Waiting on you" with its settled answers changeable.
const buildCard = cardsOf({ build: [asked(Object.assign({}, deciding, { decisions: [dOpen, dByCli] }))] },
  DNOW, "on")[0];
assert.equal(buildCard.open.length, 1);
assert.equal(buildCard.settled[0].canChange, true);
// Reversible missing or not a boolean is flagged.
for (const reversible of [undefined, null, "true", 1]) {
  const d = Object.assign({}, dOpen);
  if (reversible === undefined) delete d.reversible; else d.reversible = reversible;
  const o = cardsOf({ decide: [asked(Object.assign({}, deciding, { decisions: [d] }))] }, DNOW, "on")[0].open[0];
  assert.equal(o.flagged, true, String(reversible));
}

// An item with a review card, a confirmed one, an unscreened one, one past build: no card.
assert.deepEqual(cardsOf({ decide: [vagueItem, confirmed, notScreened], verify: [verifying] }, DNOW, "on"), []);
// An open decision is shown wherever the item stands; it cannot be changed there, and nothing
// goes ahead on the item's assumptions there, so the lists are not shown; the headline is.
for (const stage of ["review", "groom", "parked"]) {
  const board = {};
  board[stage] = [asked({ id: "BL-028", name: "Stray", stageSince: "s", decisions: [dOpen, dByCli],
    assumptions: [{ question: "q", answer: "a", source: null }] })];
  const stray = cardsOf(board, atDeadline, "on");
  assert.equal(stray.length, 1);
  assert.equal(stray[0].stage, stage);
  assert.equal(stray[0].settled[0].canChange, false);
  assert.equal(stray[0].canContinue, false);
  assert.equal(stray[0].open[0].deadlineText, "Sent for Q1.");      // it promises nothing there
  assert.deepEqual([stray[0].headline, stray[0].goes, stray[0].user, stray[0].engineering],
    ["Headline of " + stray[0].id, "", [], []]);
}
// Assumptions alone make a card at decide (after Continue they can still be disputed) and at build.
assert.equal(cardsOf({ build: [asked({ id: "BL-029", name: "n", stageSince: "s",
  assumptions: [{ question: "q", answer: "a", source: { kind: "commit", ref: "abc1234" } }] })] }, DNOW, "on")[0]
  .engineering[0].source, "commit abc1234");
// A damaged option (a row can arrive with a pull) has no words, and draws no error.
const bare = Object.assign({}, dOpen, { options: [{ key: "a" }, { label: "No key" }, { key: "b", label: "Fine" }] });
assert.deepEqual(cardsOf({ decide: [asked({ id: "BL-030", name: "n", stageSince: "s", decisions: [bare] })] }, DNOW, "on")[0]
  .open[0].options.map((o) => o.line), ["", "", "b) Fine  (recommended)"]);
for (const none of [undefined, null, {}, { decide: "x" }, { decide: [null, 7] }]) {
  assert.deepEqual(cardsOf(none, DNOW, "on"), [], JSON.stringify(none));
}
```

Replace

```js
const dxDeadlineText = extract("dxDeadlineText");
```

with

```js
const dxDeadlineText = extract("dxDeadlineText");
const dxAskLines = extract("dxAskLines");
```

Replace

```js
                    "dxCards", "dxDeadlineText", "dxCount", "dxShareText", "dxPrecedentRows",
```

with

```js
                    "dxCards", "dxDeadlineText", "dxAskLines", "dxCount", "dxShareText", "dxPrecedentRows",
```

Replace

```js
  review: { since: "2026-12-17T09:00:00Z", reasons: ["groom-report", "triage-report"] },
```

with

```js
  review: { since: "2026-12-17T09:00:00Z", reasons: ["groom-report", "triage-report"] },
  // What the server says (factory_asks.card). Not its real sentences: the tab
  // holds none of them, so any text must come through as it is.
  ask: { headline: "Headline " + IMG, proposes: "Proposes this.", why: "For that reason.",
         accept: "What accept does.", notes: ["First note.", "Second note."] },
```

Replace

```js
assert.equal(full.verdictText, "Groom verdict: revise");
assert.equal(full.summary, "The item is right but vague.");
assert.deepEqual(full.reasons, [
  "The groom ran in report mode: its changes wait for you.",
  "Triage ran in report mode: its route waits for you.",
]);
```

with

```js
assert.equal(full.summary, "The item is right but vague.");
// The words are the server's, untouched.
assert.equal(full.headline, "Headline " + IMG);
assert.equal(full.proposes, "Proposes this.");
assert.equal(full.why, "For that reason.");
assert.equal(full.acceptLine, "What accept does.");
assert.deepEqual(full.notes, ["First note.", "Second note."]);
for (const gone of ["verdictText", "reasons", "acceptNote"]) assert.equal(gone in full, false, gone);
// A part the server sent as nothing, or did not send, is null; a note that is no text is left out.
const quietAsk = fxReviewCard(reviewEntry({ ask: { headline: "H", proposes: null, why: "", accept: null,
  notes: ["n", 7, null] } }));
assert.deepEqual([quietAsk.headline, quietAsk.proposes, quietAsk.why, quietAsk.acceptLine, quietAsk.notes],
  ["H", null, null, null, ["n"]]);
for (const noAsk of [undefined, null, "x", []]) {
  const c = fxReviewCard(reviewEntry({ ask: noAsk }));
  assert.deepEqual([c.headline, c.acceptLine, c.notes], [null, null, []], String(noAsk));
  assert.equal(c.actions.accept, true);              // no ask at all takes no control away
}
```

Replace

```js
assert.equal(full.door, "Matched the one-way door database (word \"migration\" in the description), " +
  "so it is never routed hands-off.");
assert.deepEqual(full.route, { proposed: "operator-merges", selected: "operator-merges",
  options: ["operator-merges", "needs-decisions"] });
assert.deepEqual(full.actions, { accept: true, route: true, withoutGroom: true, sendBack: true, remove: true,
  groomAgain: false });
assert.equal(full.acceptNote, null);
```

with

```js
assert.equal(full.door, "This was flagged as possibly hard to undo (word \"migration\" in the description), " +
  "so the factory will not merge it by itself.");
// The selector's words are everyday ones; the values are what the server takes.
const WORDS = { "hands-off": "The factory merges it", "operator-merges": "You merge it",
  "needs-decisions": "Ask me questions first" };
assert.deepEqual(full.route, { proposed: "operator-merges", selected: "operator-merges",
  options: ["operator-merges", "needs-decisions"], words: WORDS });
assert.deepEqual(full.actions, { accept: true, route: true, withoutGroom: true, sendBack: true, remove: true,
  groomAgain: false });
```

Replace

```js
assert.deepEqual(open.route, { proposed: "hands-off", selected: "hands-off",
  options: ["hands-off", "operator-merges", "needs-decisions"] });
```

with

```js
assert.deepEqual(open.route, { proposed: "hands-off", selected: "hands-off",
  options: ["hands-off", "operator-merges", "needs-decisions"], words: WORDS });
```

Replace

```js
  options: ["hands-off", "operator-merges", "needs-decisions"] });
assert.equal(noRoute.actions.accept, true);
assert.deepEqual(noRoute.reasons, ["Triage would send it back to groom a second time."]);
```

with

```js
  options: ["hands-off", "operator-merges", "needs-decisions"], words: WORDS });
assert.equal(noRoute.actions.accept, true);
```

Replace

```js
// The signal of an item that may be out of date is on its card, with "Groom again"
```

with

```js
// The signal of an item that may be out of date is on its card, with "Look at it again"
```

Remove

```js
assert.equal(split.acceptNote, "Accept creates 2 new items from the parts above, with BL-008's priority " +
  "and dependencies, and discards BL-008.");
```

Remove

```js
assert.deepEqual(split.reasons, ["The groom proposes to split it."]);
```

Replace

```js
// Parts the server would refuse: no Accept, and the note says why and what is left.
```

with

```js
// Parts the server would refuse: no Accept (the server's note says why).
```

Remove

```js
  assert.equal(c.acceptNote, "The groom's parts cannot be used. Send it back or remove it.");
```

Remove

```js
assert.equal(merge.acceptNote, "Accept discards BL-007 and notes it on BL-002. Items that depend on BL-007 " +
  "will depend on BL-002.");
```

Replace

```js
  assert.equal(c.acceptNote, "The groom names no item it duplicates. Send it back or remove it.");
}
// A split or merge card shows the door it would carry (the server's oneClickDoor) and where
// Accept carries it: such a card has no route.
const doorSplit = fxReviewCard(reviewEntry({ triage: undefined,
  oneClickDoor: { name: "schema", matched: "word \"database\" in the description" },
  oneClickDoorCarried: true,
  groom: { verdict: "split", summary: "s", evidence: [], pending: { parts: five.slice(0, 2) } } }));
assert.equal(doorSplit.door, "Matched the one-way door schema (word \"database\" in the description): " +
  "Accept carries it to every part.");
assert.equal(doorSplit.actions.accept, true);
const doorMerge = fxReviewCard(reviewEntry({ triage: undefined, oneClickDoor: { name: "money" },
  groom: { verdict: "merge", summary: "s", evidence: [], pending: { duplicateOf: "BL-002" } } }));
assert.equal(doorMerge.door, "Matched the one-way door money: Accept carries it to BL-002.");
// A triage record's door on a split card (no oneClickDoor from an older server) is said the same way.
const triagedSplit = fxReviewCard(reviewEntry({
  triage: Object.assign({}, reviewEntry({}).triage, { door: { name: "schema", matched: "m" } }),
  groom: { verdict: "split", summary: "s", evidence: [], pending: { parts: five.slice(0, 2) } } }));
assert.equal(triagedSplit.door, "Matched the one-way door schema (m): Accept carries it to every part.");
assert.equal(triagedSplit.route, null);
// A door the server says Accept cannot carry: no Accept, and the server's own sentence.
const gone = "BL-007 carries the one-way door \"ledger\", which is no longer in the factory's config, " +
  "so its parts cannot carry it: put the door back in the config, or clear it (factory clear-door), " +
  "then accept again; or send it back or remove it";
const goneSplit = fxReviewCard(reviewEntry({ id: "BL-007", triage: undefined,
  oneClickDoor: { name: "ledger", matched: "word \"journal\" in the description" },
  oneClickDoorCarried: false, oneClickDoorNote: gone,
  groom: { verdict: "split", summary: "s", evidence: [], pending: { parts: five.slice(0, 2) } } }));
assert.equal(goneSplit.actions.accept, false);
assert.equal(goneSplit.acceptNote, gone + ".");
assert.equal(goneSplit.door, "Matched the one-way door ledger (word \"journal\" in the description).");
const goneMerge = fxReviewCard(reviewEntry({ id: "BL-007", triage: undefined, oneClickDoor: { name: "ledger" },
  oneClickDoorCarried: false,
  groom: { verdict: "merge", summary: "s", evidence: [], pending: { duplicateOf: "BL-002" } } }));
assert.equal(goneMerge.actions.accept, false);
assert.equal(goneMerge.acceptNote, "BL-007 carries a one-way door Accept cannot carry. Send it back or " +
  "remove it.");
for (const bad of [null, "schema", { matched: "x" }, { name: "" }]) {
  assert.equal(fxReviewCard(reviewEntry({ triage: undefined, oneClickDoor: bad,
    groom: { verdict: "split", summary: "s", evidence: [], pending: { parts: five.slice(0, 2) } } })).door, null);
}
// Only a split or merge card reads oneClickDoor.
assert.equal(fxReviewCard(reviewEntry({ triage: Object.assign({}, reviewEntry({}).triage, { door: null }),
  oneClickDoor: { name: "schema", matched: "m" } })).door, null);
```

with

```js
}
// The flag a split or merge carries is said in the server's notes: the card adds no line of its own.
for (const over of [{ triage: undefined, oneClickDoor: { name: "schema", matched: "m" }, oneClickDoorCarried: true },
                    { triage: Object.assign({}, reviewEntry({}).triage, { door: { name: "schema", matched: "m" } }) }]) {
  for (const groom of [{ verdict: "split", pending: { parts: five.slice(0, 2) } },
                       { verdict: "merge", pending: { duplicateOf: "BL-002" } }]) {
    const c = fxReviewCard(reviewEntry(Object.assign({}, over,
      { groom: Object.assign({ summary: "s", evidence: [] }, groom) })));
    assert.equal(c.door, null, groom.verdict);
    assert.equal(c.route, null);
    assert.equal(c.actions.accept, true);
    assert.deepEqual(c.notes, ["First note.", "Second note."]);
  }
}
// A flag the server says Accept cannot carry: no Accept, and the server's refusal (written
// for the command line) is not shown.
for (const groom of [{ verdict: "split", pending: { parts: five.slice(0, 2) } },
                     { verdict: "merge", pending: { duplicateOf: "BL-002" } }]) {
  const c = fxReviewCard(reviewEntry({ triage: undefined, oneClickDoor: { name: "ledger" },
    oneClickDoorCarried: false, oneClickDoorNote: "BL-007 carries the one-way door \"ledger\"",
    groom: Object.assign({ summary: "s", evidence: [] }, groom) }));
  assert.equal(c.actions.accept, false, groom.verdict);
  assert.doesNotMatch(JSON.stringify(c), /one-way door/);
}
// Only a routed card says a flag by itself, and only one with a name.
for (const door of [null, "schema", { matched: "x" }, { name: "" }]) {
  assert.equal(fxReviewCard(reviewEntry({ triage: Object.assign({}, reviewEntry({}).triage, { door: door }) })).door,
    null);
}
assert.equal(fxReviewCard(reviewEntry({ triage: Object.assign({}, reviewEntry({}).triage,
  { door: { name: "money" } }) })).door,
  "This was flagged as possibly hard to undo, so the factory will not merge it by itself.");
```

Replace

```js
assert.equal(changedSplit.acceptNote, "BL-008 changed since it was groomed. Send it back to be groomed " +
  "again (Groom again), or remove it.");
// Another stale signal leaves the split's Accept: the server refuses only a changed item.
assert.equal(fxReviewCard(reviewEntry({ triage: undefined, stale: "an adjacent item changed",
  groom: { verdict: "split", summary: "s", evidence: [], pending: { parts: five.slice(0, 2) } } })).actions.accept, true);
```

with

```js
// Another stale signal leaves the split's Accept: the server refuses only a changed item.
assert.equal(fxReviewCard(reviewEntry({ triage: undefined, stale: "an adjacent item changed",
  groom: { verdict: "split", summary: "s", evidence: [], pending: { parts: five.slice(0, 2) } } })).actions.accept, true);
// A split or merge whose ask says nothing of Accept has none: the server sees a refusal the
// page cannot. On any other card the same button also accepts without the changes, and stays.
for (const groom of [{ verdict: "split", summary: "s", evidence: [], pending: { parts: five.slice(0, 2) } },
                     { verdict: "merge", summary: "s", evidence: [], pending: { duplicateOf: "BL-002" } }]) {
  for (const [ask, offered] of [[{ headline: "H", accept: null }, false], [{ headline: "H", accept: "A" }, true]]) {
    assert.equal(fxReviewCard(reviewEntry({ triage: undefined, groom: groom, ask: ask })).actions.accept, offered);
  }
}
assert.equal(quietAsk.actions.accept, true);
```

Replace

```js
  text: "BL-003 Old export is discarded: it is no longer open. Send this item back to be groomed again, or remove it." });
assert.deepEqual(fxMergeTarget("BL-004", items).open, false);
assert.deepEqual(fxMergeTarget("BL-009", items), { open: false,
  text: "BL-009 is not in the backlog: send this item back to be groomed again, or remove it." });
```

with

```js
  text: "BL-003 Old export is discarded: it is no longer open. Send this item back to be looked at again, or remove it." });
assert.deepEqual(fxMergeTarget("BL-004", items).open, false);
assert.deepEqual(fxMergeTarget("BL-009", items), { open: false,
  text: "BL-009 is not in the backlog: send this item back to be looked at again, or remove it." });
```

Remove

```js
assert.equal(noTriage.acceptNote, "BL-007 has no triage record to accept. Send it back or remove it.");
```

Replace

```js
assert.equal(noGroom.acceptNote, "BL-007 has no groom record to accept. Send it back or remove it.");
// An unknown reason is shown as it is; damaged parts never throw.
assert.deepEqual(fxReviewCard(reviewEntry({ review: { since: "x", reasons: ["something-new"] } })).reasons,
  ["something-new"]);
```

with

```js
// A reason nothing knows leaves the controls as they are; damaged parts never throw.
assert.equal(fxReviewCard(reviewEntry({ review: { since: "x", reasons: ["something-new"] } })).actions.accept, true);
assert.equal(fxReviewCard(reviewEntry({ review: { since: "x", reasons: 7 } })).actions.accept, true);
```

Replace

```js
  { id: "BL-010", name: "A", stage: "build", route: "hands-off", decisions: 0, assumptions: 0 },
  { id: "BL-011", name: "B", stage: "build", route: "no route recorded", decisions: 0, assumptions: 0 },
  { id: "BL-012", name: "C", stage: "questions", route: "needs-decisions", decisions: 0, assumptions: 0 },
```

with

```js
  { id: "BL-010", name: "A", stage: "build", route: "The factory merges it", decisions: 0, assumptions: 0 },
  { id: "BL-011", name: "B", stage: "build", route: "not chosen yet", decisions: 0, assumptions: 0 },
  { id: "BL-012", name: "C", stage: "questions", route: "Ask me questions first", decisions: 0, assumptions: 0 },
```

Replace

```js
  { id: "BL-030", name: "E", stage: "build", route: "no route recorded", decisions: 2, assumptions: 1 },
  { id: "BL-031", name: "F", stage: "build", route: "no route recorded", decisions: 0, assumptions: 0 }]);
assert.deepEqual(fxReadyRows({}), []);
assert.deepEqual(fxReadyRows(undefined), []);
assert.deepEqual(fxReadyRows({ build: [{ id: "BL-1", name: "x", triage: { route: 7 } }] })[0].route,
  "no route recorded");
```

with

```js
  { id: "BL-030", name: "E", stage: "build", route: "not chosen yet", decisions: 2, assumptions: 1 },
  { id: "BL-031", name: "F", stage: "build", route: "not chosen yet", decisions: 0, assumptions: 0 }]);
assert.deepEqual(fxReadyRows({}), []);
assert.deepEqual(fxReadyRows(undefined), []);
assert.deepEqual(fxReadyRows({ build: [{ id: "BL-1", name: "x", triage: { route: 7 } }] })[0].route,
  "not chosen yet");
// The words are the review card's own; a value of another release is shown as it is.
for (const [value, words] of Object.entries(WORDS).concat([["later", "later"], ["constructor", "constructor"]])) {
  assert.equal(fxReadyRows({ build: [{ id: "BL-1", name: "x", triage: { route: value } }] })[0].route, words);
}
```

Replace

```js
  { id: "BL-002", name: "Old build", stage: "build", route: "no route recorded", decisions: 0,
```

with

```js
  { id: "BL-002", name: "Old build", stage: "build", route: "not chosen yet", decisions: 0,
```

Replace

```js
assert.equal(vague.title, "Too many open questions: BL-007 Frobnicate the widget");
```

with

```js
assert.equal(vague.title, "BL-007 Frobnicate the widget");       // the headline says what it is
```

Remove

```js
assert.match(vague.acceptNote, /more than five questions/);
assert.match(vague.reasons[0], /more than five questions/);
```

Replace

```js
const SECTIONS = [{ head: "Choices the build made", lines: ["Where?: " + IMG + ". Why: The convention."] },
```

with

```js
const SECTIONS = [{ head: "Choices the build made", lines: ["Where? " + IMG + ". Why: The convention."] },
```

Replace

```js
assert.equal(blockedCard.title, "The build stopped on a question: BL-007 Frobnicate the widget");
assert.match(blockedCard.acceptNote, /stopped on a question/);
assert.equal(blockedCard.reasons[0], "The build stopped on a question it could not settle.");
assert.equal(blockedCard.verdictText, null);             // no groom tag on a stopped build
assert.equal(blockedCard.sendBackText, "Send back with a note");
assert.equal(fxReviewCard(reviewEntry({})).sendBackText, "Send back");
assert.equal(fxReviewCard(reviewEntry({})).verdictText, "Groom verdict: revise");
```

with

```js
assert.equal(blockedCard.title, "BL-007 Frobnicate the widget");
assert.equal(blockedCard.sendBackText, "Send back with a note");
assert.equal(fxReviewCard(reviewEntry({})).sendBackText, "Send back");
```

- [ ] **Step 2: Write the failing tests that run the page and Python on the same cases.** `run_tab` goes into the shared test helpers because Task 13 and two modules use it.

In `tests/support.py`:

Replace

```python
import os
```

with

```python
import json
import os
import shutil
```

Replace

```python
        return [json.loads(line) for line in f.read().splitlines()]
```

with

```python
        return [json.loads(line) for line in f.read().splitlines()]


EDITOR_PAGE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills",
                           "new-product-backlog", "templates", "editor.html")
requires_node = unittest.skipUnless(shutil.which("node"), "node is not installed")


def run_tab(helpers, call: str, cases: list) -> list:
    """What the page's own pure helpers give for `cases`, one answer per
    case: the blocks between `// <name>` and `// </name>` for each name of
    `helpers`, then `call`, a JavaScript expression in which `c` is the
    case. A test compares the answers with Python's, so the page and Python
    cannot come to say different things."""
    with open(EDITOR_PAGE, encoding="utf-8") as f:
        html = f.read()
    blocks = [html.split(f"// <{name}>")[1].split(f"// </{name}>")[0] for name in helpers]
    script = "\n".join(blocks) + (
        "\nconst cases = JSON.parse(require('fs').readFileSync(0, 'utf8'));\n"
        "process.stdout.write(JSON.stringify(cases.map(function (c) {\n"
        f"  return {call};\n"
        "})));\n")
    done = subprocess.run(["node", "-e", script], input=json.dumps(cases),
                          capture_output=True, text=True, timeout=60)
    if done.returncode:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)
```

In `tests/new_product_backlog_factory_cli_test.py`:

Replace

```python
                     fixture_git, temporary_work_dir)
```

with

```python
                     fixture_git, requires_node, run_tab, temporary_work_dir)
```

Replace

```python

HOSTILE_HOME = "/Users/somebody/secret/plans"
```

with

```python

@requires_node
class DecisionLinesTabTest(unittest.TestCase):
    """The tab's dxAskLines and factory_asks.decision_lines are two copies of
    one rule, in two languages. Both run here on the same cards, so the tab
    and the command line cannot come to say different things."""

    OPEN = {"id": "Q1", "context": "Rows are kept.", "question": "Which store?",
            "options": [{"key": "a", "label": "Postgres", "leadsTo": "A server.", "recommended": False},
                        {"key": "b", "label": "SQLite", "leadsTo": "One file.", "recommended": True}],
            "waits": "This waits for your answer.", "clock": False, "detail": "rows.py keeps them"}
    TOLD = {"index": 0, "text": "Reports are kept.", "question": "Keep?", "answer": "Yes.",
            "detail": "report.keep"}

    def cards(self):
        """Cards as decision_card builds them from rows, then cards with
        parts missing, empty and of a wrong shape."""
        asked = {"id": "Q1", "question": "Which store?", "context": "Rows are kept.",
                 "options": [{"key": "a", "label": "Postgres", "leadsTo": "A server."},
                             {"key": "b", "label": "SQLite", "leadsTo": "One file."}],
                 "recommended": "b", "reversible": True, "deadline": "2026-12-20T12:00:00Z"}
        assumed = [{"question": "Which folder?", "answer": "src/db.", "source": None},
                   {"question": "Keep?", "answer": "Yes.", "source": None, "says": "Reports are kept.",
                    "notice": "user", "detail": "report.keep"},
                   {"question": "Log?", "answer": "JSON.", "source": None, "says": "Logs are JSON.",
                    "notice": "engineering"}]
        said = {"Q1": {"text": "If you do not answer, SQLite.", "clock": True}}
        rows = [{"decisions": [asked], "assumptions": assumed}, {"decisions": [asked]},
                {"decisions": [asked, dict(asked, id="Q2", detail="rows.py")], "assumptions": assumed[:1]},
                {"assumptions": assumed}, {"assumptions": assumed[1:2]}, {"decisions": [], "assumptions": []}]
        cards = [factory_asks.decision_card({"id": "BL-001", "name": "Export", "factory": row}, said)
                 for row in rows]
        self.assertEqual(sum(card is None for card in cards), 1)
        whole = {"headline": "One question.", "open": [self.OPEN], "goes": "Goes ahead.",
                 "user": [self.TOLD], "engineering": [dict(self.TOLD, detail="")] * 5}
        broken = [None, "x", 7, [], {}, {"text": 7}, dict(self.TOLD, text=""), dict(self.TOLD, detail=7)]
        cards += [
            whole, dict(whole, open=[self.OPEN] * 5), dict(whole, user=[]), dict(whole, engineering=[]),
            dict(whole, user=[], engineering=[]), dict(whole, headline="", open=[]),
            dict(whole, headline=7, goes=None), dict(whole, open="x", user=7, engineering={}),
            dict(whole, open=[None, 7, {}, dict(self.OPEN, options="x", waits=7, detail=[])]),
            dict(whole, open=[dict(self.OPEN, options=[None, {}, {"key": "a", "label": 7},
                                                       {"key": "a", "label": "L", "recommended": 1}])]),
            dict(whole, user=broken, engineering=broken),
            dict(whole, open=[dict(self.OPEN, question="<b>Which</b> \u201cone\u201d \U0001F680")]),
            {}, [], "x", 7, True]
        return cards

    def test_the_tab_and_the_command_line_give_the_same_lines(self):
        cases = [[card, full] for card in self.cards() for full in (False, True)]
        said = [factory_asks.decision_lines(card, full) for card, full in cases]
        said = [[list(pair) for pair in lines] for lines in said]
        self.assertEqual(run_tab(["dxAskLines"], "dxAskLines(c[0], c[1])", cases), said)
        self.assertEqual({kind for lines in said for kind, _ in lines},
                         {"head", "context", "question", "option", "leads", "waits", "count", "says",
                          "detail"})


@requires_node
class SuggestedLineTabTest(unittest.TestCase):
    """An earlier answer that a decision was matched with is said in the same
    words on the tab's card and by `factory decisions`: it is not part of
    the card the server sends."""

    def test_the_tab_and_the_command_line_say_the_same_sentence(self):
        base = {"id": "Q1", "question": "Which port?", "recommended": "a", "reversible": True,
                "options": [{"key": "a", "label": "8080", "leadsTo": "Usual."},
                            {"key": "b", "label": "9090", "leadsTo": "Free."}]}
        rows = [dict(base, suggested={"precedent": "D-003", "option": option, "fits": fits})
                for option in ("a", "b", "gone") for fits in (True, False)]
        cases = [{"decide": [{"id": "BL-001", "name": "n", "stageSince": "s", "decisions": [d]}]}
                 for d in rows]
        got = run_tab(["dxDeadlineText", "dxAskLines", "dxCards"],
                      'dxCards(c, 0, "on", false, dxDeadlineText, dxAskLines)[0].open[0].suggestion.text',
                      cases)
        self.assertEqual(got, [backlog._suggested_line(d) for d in rows])
        self.assertEqual(got[2], "An earlier answer of yours (D-003) would choose: 9090.")


class CardWordsTabTest(unittest.TestCase):
    """What a review card says is written once, in factory_asks: the page
    holds none of its sentences, shows the ones it is sent, and offers
    Accept exactly where they say what Accept does."""

    BRIEF = {"acceptance": ["It works."], "notInScope": [], "paths": [], "check": "Run it.", "size": "small"}
    TRIAGE = {"route": "operator-merges", "evaluated": True, "door": None}
    PARTS = [{"name": "One", "description": "First."}, {"name": "Two", "description": "Second."}]

    def entries(self):
        """A board entry per card, as factory.status sends it."""
        def groom(verdict, **pending):
            return {"verdict": verdict, "summary": "A summary.", "evidence": [], "applied": False,
                    "basis": {"item": "h"}, "pending": dict({"notes": "n"}, **pending),
                    "ask": {"proposes": "Say it better.", "why": "It is vague."}}
        revise, split = groom("revise", brief=self.BRIEF), groom("split", parts=self.PARTS)
        merge = groom("merge", duplicateOf="BL-002")
        renamed = groom("revise", brief=self.BRIEF, changes={"name": "Export as CSV"})
        flag = {"door": {"name": "migrations", "matched": 'word "migration" in the description'},
                "sentences": ["s"], "refusal": None}
        rows = [(["groom-report", "triage-report"], revise, self.TRIAGE, None, None),
                (["groom-pending"], revise, self.TRIAGE, None, None),
                (["groom-done"], groom("done", commit="abc1234"), None, None, None),
                (["groom-retire"], groom("retire"), None, None, None),
                (["groom-split"], split, None, None, None),
                (["groom-split"], split, None, flag, None),
                (["groom-split"], split, None, dict(flag, refusal="no way"), None),
                (["groom-split"], split, None, None, "the item changed"),
                (["groom-split"], split, None, None, "an adjacent item changed"),
                (["groom-split"], groom("split", parts=self.PARTS[:1]), None, None, None),
                (["groom-merge"], merge, None, None, None),
                (["groom-merge"], merge, None, flag, None),
                (["groom-split"], dict(split, basis=None), None, None, None),
                (["groom-merge"], groom("merge"), None, None, None),
                (["groom-merge"], groom("merge", duplicateOf="BL-001"), None, None, None),
                (["groom-pending"], renamed, self.TRIAGE, None, None),
                (["groom-pending"], renamed, self.TRIAGE, None, "the item changed"),
                (["triage-report"], revise, self.TRIAGE, None, None),
                (["triage-not-evaluated"], revise, dict(self.TRIAGE, route=None), None, None),
                (["triage-send-back"], revise, dict(self.TRIAGE, route=None), None, None),
                (["triage-sent-back-again"], revise, dict(self.TRIAGE, route=None), None, None),
                (["triage-report"], revise, None, None, None),
                (["triage-report"], None, None, None, None),
                (["too-many-questions"], revise, self.TRIAGE, None, None),
                (["build-blocked"], revise, self.TRIAGE, None, None)]
        out = []
        for reasons, record, triage, plan, stale in rows:
            obj = {"stage": "decide", "review": {"since": "s", "reasons": reasons}}
            if record:
                obj["groom"] = record
            if triage:
                obj["triage"] = triage
            entry = dict({k: v for k, v in obj.items() if k != "stage"}, id="BL-001", name="Export",
                         stageSince="s", stale=stale)
            entry["ask"] = factory_asks.card({"id": "BL-001", "name": "Export", "factory": obj}, plan,
                                             stale)
            if plan:
                entry.update(oneClickDoor=plan["door"], oneClickDoorCarried=plan["refusal"] is None)
            out.append(entry)
        self.assertEqual({r for row in rows for r in row[0]}, set(factory_asks.CARDS))
        return out

    @requires_node
    def test_the_card_shows_the_words_it_is_sent(self):
        entries = self.entries()
        cards = run_tab(["fxReviewCard"], "fxReviewCard(c)", entries)
        for entry, card in zip(entries, cards):
            sent, reasons = entry["ask"], entry["review"]["reasons"]
            with self.subTest(reasons=reasons, headline=sent["headline"]):
                self.assertEqual([card[k] for k in ("headline", "proposes", "why", "acceptLine", "notes")],
                                 [sent[k] for k in ("headline", "proposes", "why", "accept", "notes")])
                # "If you accept" stands exactly where there is an Accept, but for a new
                # name on an item that changed: Accept still works without the changes.
                without = (entry["stale"] is not None and "changes" in entry["groom"]["pending"]
                           if entry.get("groom") else False)
                self.assertEqual(card["actions"]["accept"], sent["accept"] is not None or without)
                if without:
                    self.assertIsNone(sent["accept"])
                    self.assertTrue(card["actions"]["withoutGroom"])

    @requires_node
    def test_a_card_without_an_ask_still_has_its_controls(self):
        for ask in (None, {}, "x", {"headline": 7, "notes": "n"}):
            entry = dict(self.entries()[0], ask=ask)
            card = run_tab(["fxReviewCard"], "fxReviewCard(c)", [entry])[0]
            self.assertEqual([card["headline"], card["acceptLine"], card["notes"]], [None, None, []])
            self.assertTrue(card["actions"]["accept"])

    def test_the_page_holds_none_of_the_sentences(self):
        html = re.sub(r'"\s*\+\s*"', "", EDITOR.read_text(encoding="utf-8"))
        sentences = [s for entry in factory_asks.CARDS.values() for s in entry.values() if s]
        sentences += list(factory_asks.CARD_NOTES.values())
        looked = 0
        for sentence in sentences:
            for piece in re.split(r"\{[a-z]+\}", sentence):
                if len(piece.strip()) < 16:
                    continue
                looked += 1
                self.assertNotIn(piece.strip(), html)
        self.assertGreaterEqual(looked, len(sentences))
        self.assertNotIn("REASONS", html.split("// <fxReviewCard>")[1].split("// </fxReviewCard>")[0])

    def test_the_selector_says_who_does_what(self):
        block = EDITOR.read_text(encoding="utf-8").split("// <fxReviewCard>")[1]
        for value, words in (("hands-off", "The factory merges it"), ("operator-merges", "You merge it"),
                             ("needs-decisions", "Ask me questions first")):
            self.assertIn(f'"{value}": "{words}"', block)
        self.assertEqual(set(core.ROUTES), {"hands-off", "operator-merges", "needs-decisions"})

    def test_the_labels_beside_a_card_are_everyday_words(self):
        html = EDITOR.read_text(encoding="utf-8")
        for words, times in (("How the factory rated it (0 to 2)", 1), ("Look at it again\")", 1),
                             ("What should the factory look at this time? (1 to 500 characters)", 2)):
            self.assertEqual(html.count(words), times, words)
        for old in ("Triage scores", "next groom look at", "next groom should look at", '"Groom again")', '"Mode on', '"Mode report',
                    "no route recorded"):
            self.assertNotIn(old, html)


HOSTILE_HOME = "/Users/somebody/secret/plans"
```

- [ ] **Step 3: Change the tests that quote an old sentence.**

In `tests/new_product_backlog_factory_notify_test.py`:

Replace everything from the line

```python
    def test_the_deadline_in_the_configured_zone_and_each_mode(self):
```

up to, and not including, the line

```python
    def test_without_buttons_it_says_where_to_answer(self):
```

with this and one empty line after it

```python
    def test_the_deadline_in_the_configured_zone_and_each_mode(self):
        self.assertTrue(self.text(tz="America/New_York").endswith(
            "If you do not answer by 2026-12-21 09:00 EST, the factory goes with Option a."))
        self.assertTrue(self.text(tz="No/Such_Zone").endswith("14:00 UTC, the factory goes with "
                                                              "Option a."))
        self.assertTrue(self.text(mode="report").endswith(
            "\nThis waits for your answer. The factory chooses nothing by itself in this "
            "project. Left to itself it would go with Option a at 2026-12-21 14:00 UTC."))
        late = DEADLINE + timedelta(seconds=1)
        self.assertTrue(self.text(now=late).endswith(
            "\nThe time to answer has passed. The factory goes with Option a the next time it "
            "runs."))
        self.assertTrue(self.text(mode="report", now=late).endswith(
            "Left to itself it would have gone with Option a by now."))
        self.assertTrue(self.text(decision(recommended="z")).endswith(
            "\nThis waits for your answer. Nothing is chosen for you."))

    def test_a_doubted_precedent_waits_for_the_operator(self):
        said = ("\nAn earlier answer of yours may fit here, but the factory is not sure it does. "
                "This waits for your answer.")
        doubted = decision(deadline=None, suggested={"precedent": "D-001", "option": "a",
                                                     "fits": False})
        for mode in ("on", "report"):
            with self.subTest(mode=mode):
                self.assertTrue(self.text(doubted, mode=mode).endswith(said))
        # A row from before, still holding a deadline, says the same.
        older = dict(doubted, deadline=store.iso(DEADLINE))
        self.assertTrue(self.text(older, now=DEADLINE + timedelta(seconds=1)).endswith(said))
        fits = decision(suggested={"precedent": "D-001", "option": "a", "fits": True})
        self.assertTrue(self.text(fits).endswith("the factory goes with Option a."))

    WAITS = "This one waits for you, with no deadline: "

    def test_a_flagged_decision_says_why_it_waits_and_where_to_answer(self):
        matched = {"name": "database", "matched": 'word "migration" in the description'}
        cases = [
            ({"triage": {"door": matched}}, "database",
             'it was flagged as possibly hard to undo because of the word "migration" in the '
             "description."),
            ({}, decisions.STATED, "the factory judged that it may be hard to undo."),
            ({}, "money", "it was flagged as possibly hard to undo."),
            ({"triage": {"door": {"name": "database"}}}, "database",
             "it was flagged as possibly hard to undo.")]
        cfg = copy.deepcopy(store.DEFAULT_CONFIG)
        for obj, door, said in cases:
            with self.subTest(door=door, obj=obj):
                self.item = item(**obj)
                d = decision(reversible=False, door=door)
                text = self.text(d)
                self.assertTrue(text.endswith(
                    "\n" + self.WAITS + said + "\nAnswer in the Decisions tab."), text)
                # The words of the tab and the command line, by their own function.
                self.assertIn("\n" + decisions.waits_text(self.item, d, cfg, NOW, "")["text"]
                              + "\n", text)
                self.assertNotIn("goes with", text)
                self.assertIsNone(notify.decision_buttons(KEY, "BL-012", d))

    def test_a_damaged_row_still_says_that_it_waits(self):
        d = decision(reversible=False)
        for obj in ({"triage": 7}, {"triage": {"door": "x"}}, {"triage": {"door": {"matched": 7}}}):
            with self.subTest(obj=obj):
                self.item = item(**obj)
                self.assertIn(self.WAITS, self.text(d))
        self.item = {"id": "BL-012", "name": "Export the report", "factory": None}
        self.assertIn(self.WAITS, self.text(d))
```

Replace everything from the line

```python
class DeadlineWordingTest(unittest.TestCase):
```

up to, and not including, the line

```python
class ButtonsTest(unittest.TestCase):
```

with this and two empty lines after it

```python
class DeadlineWordingTest(unittest.TestCase):
    """The deadline sentence has the Decisions tab's words: every sentence of
    DEADLINE_TEXTS, and the two only the tab and the server say. The first
    two tests read the page, so they hold where node is missing. The others
    run dxDeadlineText beside Python's own functions on the same decisions."""

    def block(self):
        """dxDeadlineText with its joined strings as one."""
        html = EDITOR.read_text(encoding="utf-8")
        block = html.split("// <dxDeadlineText>")[1].split("// </dxDeadlineText>")[0]
        return re.sub(r'"\s*\+\s*"', "", block)

    def in_order(self, sentence, block):
        """Whether the fragments of `sentence` of at least four characters
        occur in `block` in the same order. Returns the missing one or None."""
        at = 0
        for piece in re.split(r"\{[a-z]+\}", sentence):
            if len(piece) < 4:
                continue
            found = block.find(piece, at)
            if found < 0:
                return piece
            at = found + len(piece)
        return None

    def test_each_sentence_is_in_dxDeadlineText_in_order(self):
        block = self.block()
        self.assertEqual(len(notify.DEADLINE_TEXTS), 6)
        texts = dict(notify.DEADLINE_TEXTS, **{k: asks.WAITS[k] for k in ("on-stopped", "door-plain")})
        for name, sentence in texts.items():
            with self.subTest(name=name):
                self.assertIsNone(self.in_order(sentence, block))

    def test_the_check_sees_a_changed_or_reordered_sentence(self):
        block = self.block()
        self.assertEqual(self.in_order("If nobody replies by {when}, the factory goes with {label}.",
                                       block), "If nobody replies by ")
        self.assertEqual(self.in_order("If you do not answer by {when}. The time to answer has passed. "
                                       "The factory goes with {label}.", block),
                         ". The time to answer has passed. The factory goes with ")

    AT = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
    OPTIONS = [{"key": "a", "label": "Use SQLite", "leadsTo": "One file."},
               {"key": "b", "label": 'Two "rows" <b>', "leadsTo": "Two."}]

    def decision(self, **over):
        return dict({"id": "Q1", "question": "Which?", "options": self.OPTIONS, "recommended": "a",
                     "reversible": True, "door": None, "deadline": "2026-12-20T12:00:00Z"}, **over)

    def cases(self):
        """Every sentence, on both sides of the deadline and at its second."""
        kinds = [{}, {"recommended": "b"}, {"recommended": "zz"}, {"options": []}, {"deadline": None},
                 {"suggested": {"precedent": "D-1", "option": "a", "fits": False}},
                 {"suggested": {"precedent": "D-1", "option": "a", "fits": True}}]
        return [(self.decision(**over), mode, self.AT + timedelta(seconds=s))
                for over in kinds for mode in ("on", "report", "off") for s in (-60, -1, 0, 60)]

    def tab(self, decision, mode, now, waits=False):
        return [decision, int(now.timestamp() * 1000), mode, waits]

    CALL = "dxDeadlineText(c[0], c[1], c[2], c[3])"

    @requires_node
    def test_the_tab_says_what_telegram_says(self):
        cases = self.cases()
        said = [notify.deadline_text(d, mode, "UTC", now) for d, mode, now in cases]
        self.assertEqual(run_tab(["dxDeadlineText"], self.CALL,
                                 [self.tab(*case) for case in cases]), said)
        # Each of the six is among them: fill the marks and look for the rest.
        for name, sentence in notify.DEADLINE_TEXTS.items():
            pieces = [p for p in re.split(r"\{[a-z]+\}", sentence) if p]
            self.assertTrue(any(all(p in text for p in pieces) for text in said), name)

    @requires_node
    def test_a_line_that_changes_with_the_time_is_the_servers_sentence_at_that_moment(self):
        """The server words such a line too (questionsAsk's waits, which the
        command line prints): at the same moment the tab says the same."""
        cfg = json.loads(json.dumps(store.DEFAULT_CONFIG))
        cases, said = [], []
        for d, mode, now in self.cases():
            if mode == "off":
                continue
            cfg["stages"]["questions"]["mode"] = mode
            item = {"id": "BL-001", "name": "n", "factory": {
                "stage": "decide", "stageSince": "2026-12-18T12:00:00Z", "attempts": {},
                "questions": {"screenedAt": "2026-12-18T12:00:00Z"}, "decisions": [d]}}
            for stopped in (False, True):
                got = decisions.waits_text(item, d, cfg, now, "2026-12-20 12:00 UTC", stopped)
                if got["clock"]:
                    cases.append(self.tab(d, mode, now, stopped))
                    said.append(got["text"])
        self.assertGreater(len(said), 20)
        self.assertIn("The time to answer has passed. The factory goes with Use SQLite once it is "
                      "running again.", said)
        self.assertEqual(run_tab(["dxDeadlineText"], self.CALL, cases), said)

    @requires_node
    def test_a_flagged_decision_is_said_without_a_reason_the_tab_does_not_know(self):
        flagged = [self.decision(reversible=value) for value in (False, None, "true", 1)]
        got = run_tab(["dxDeadlineText"], self.CALL, [self.tab(d, "on", self.AT) for d in flagged])
        self.assertEqual(set(got), {asks.WAITS["door-plain"]})
```

Replace

```python
from support import temporary_work_dir  # noqa: E402
```

with

```python
from support import requires_node, run_tab, temporary_work_dir  # noqa: E402
```

Replace

```python
                             "If nobody answers by 2026-12-21 14:00 UTC, the factory uses "
                             "Option a."]))
```

with

```python
                             "If you do not answer by 2026-12-21 14:00 UTC, the factory goes "
                             "with Option a."]))
```

If the module's import line of `support` was changed by an earlier task, keep both sets of names. `asks`, `core`, `copy` and `json` must be imported at the top of the module: add the ones that are missing.

In `tests/new_product_backlog_factory_tick_test.py`:

Replace

```python
        self.assertIn("the factory would use CSV", old["text"])
```

with

```python
        self.assertIn("it would go with CSV", old["text"])
```

Replace

```python
        self.assertTrue(new["text"].endswith(factory_notify.DOOR_END), new["text"])
        self.assertNotIn("would use", new["text"])
```

with

```python
        self.assertTrue(new["text"].endswith(
            "\nThis one waits for you, with no deadline: it was flagged as possibly hard to undo."
            "\n" + factory_notify.NO_BUTTONS_END), new["text"])
        self.assertNotIn("would go with", new["text"])
```

- [ ] **Step 4: Run them and see them fail.**

```bash
node tests/editor_prompts.test.mjs
python3 -m unittest discover -s tests -p "new_product_backlog_factory_cli_test.py" -k TabTest
python3 -m unittest discover -s tests -p "new_product_backlog_factory_notify_test.py" -k DecisionTextTest
python3 -m unittest discover -s tests -p "new_product_backlog_factory_notify_test.py" -k DeadlineWordingTest
python3 -m unittest discover -s tests -p "new_product_backlog_factory_tick_test.py" -k becomes_one_way
```

Expected: `dxAskLines sentinel block not found in editor.html`; in the second `KeyError: 'headline'` for every kind of card, and an `IndexError` or a failure for the lines; in the others the old sentence where the new one is looked for (`'If nobody answers by ...' != 'If you do not answer by ...'`). If the classes that need node are skipped, install node or say so in your report: they are what holds the two languages together.

- [ ] **Step 5: The page.** The blocks below are in the order of the file but for the first two, which each replace a whole stretch.

In `skills/new-product-backlog/templates/editor.html`:

Replace everything from the line

```js
// <dxDeadlineText>
```

up to, and not including, the line

```js
// <dxCount>
```

with this and one empty line after it

```js
// <dxAskLines>
/* The decision card of one item (a board entry's questionsAsk,
   factory_asks.decision_card) as [kind, text] pairs in the order they are
   shown. The same pairs as factory_asks.decision_lines gives, which the
   command line prints: DecisionLinesTabTest runs both on the same cards, so
   change both. Without full there is no "detail", and the engineering
   choices are their count alone. A section with nothing in it has no line.
   Every string is returned as it is: the DOM code puts it in textContent
   only. [] for anything but an object. */
function dxAskLines(card, full) {
  const isObj = function (v) { return !!v && typeof v === "object" && !Array.isArray(v); };
  if (!isObj(card)) return [];
  const text = function (o, k) { return typeof o[k] === "string" ? o[k] : ""; };
  const objects = function (v) { return Array.isArray(v) ? v.filter(isObj) : []; };
  const lines = [];
  const add = function (kind, t) { if (t) lines.push([kind, t]); };
  add("head", text(card, "headline"));
  objects(card.open).forEach(function (d) {
    add("context", text(d, "context"));
    add("question", text(d, "question"));
    objects(d.options).forEach(function (o) {
      if (!text(o, "key")) return;
      if (text(o, "label")) {
        add("option", o.key + ") " + o.label + (o.recommended === true ? "  (recommended)" : ""));
      }
      add("leads", text(o, "leadsTo"));
    });
    add("waits", text(d, "waits"));
    if (full) add("detail", text(d, "detail"));
  });
  const said = function (v) { return objects(v).filter(function (a) { return text(a, "text") !== ""; }); };
  const user = said(card.user), engineering = said(card.engineering);
  add("head", text(card, "goes"));
  [["What users will notice", user, true], ["Engineering choices", engineering, !!full]].forEach(function (s) {
    if (s[1].length) add("count", s[0] + " (" + s[1].length + ")");
    if (!s[2]) return;
    s[1].forEach(function (a) {
      add("says", "- " + text(a, "text"));
      if (full) add("detail", text(a, "detail"));
    });
  });
  return lines;
}
// </dxAskLines>

// <dxDeadlineText>
/* Why an open decision waits, for a line whose words change with the time:
   the server sends no sentence that says a time has passed, since the page
   stays open after it. The sentences are factory_asks.WAITS, and
   DeadlineWordingTest runs this beside Python on the same decisions, so
   change both. mode is the questions mode (status.decisions.mode); any mode
   but "on" settles nothing by itself. A decision that cannot be taken back
   has no deadline (this helper does not know what flagged it: the server's
   own line says that), and one whose earlier answer the factory doubts takes
   no default (factory_decisions.doubted). waits says the factory is switched
   off or stopped: in mode on a passed deadline is then used once it runs
   again. The time is said in UTC, as the server keeps it. */
function dxDeadlineText(decision, nowMs, mode, waits) {
  const d = decision && typeof decision === "object" ? decision : {};
  if (d.reversible !== true) {
    return "This one waits for you, with no deadline: it was flagged as possibly hard to undo.";
  }
  if (d.suggested && typeof d.suggested === "object" && d.suggested.fits === false) {
    return "An earlier answer of yours may fit here, but the factory is not sure it does. " +
      "This waits for your answer.";
  }
  let label = null;
  (Array.isArray(d.options) ? d.options : []).forEach(function (o) {
    if (label === null && o && typeof o === "object" && o.key === d.recommended &&
        typeof o.label === "string") label = o.label;
  });
  const at = typeof d.deadline === "string" ? Date.parse(d.deadline) : NaN;
  if (label === null || isNaN(at)) return "This waits for your answer. Nothing is chosen for you.";
  const pad = function (n) { return (n < 10 ? "0" : "") + n; };
  const t = new Date(at);
  const when = t.getUTCFullYear() + "-" + pad(t.getUTCMonth() + 1) + "-" + pad(t.getUTCDate()) + " " +
    pad(t.getUTCHours()) + ":" + pad(t.getUTCMinutes()) + " UTC";
  const passed = nowMs >= at;
  if (mode === "on") {
    return passed
      ? "The time to answer has passed. The factory goes with " + label +
        (waits ? " once it is running again." : " the next time it runs.")
      : "If you do not answer by " + when + ", the factory goes with " + label + ".";
  }
  return passed
    ? "This waits for your answer. The factory chooses nothing by itself in this project. " +
      "Left to itself it would have gone with " + label + " by now."
    : "This waits for your answer. The factory chooses nothing by itself in this project. " +
      "Left to itself it would go with " + label + " at " + when + ".";
}
// </dxDeadlineText>

// <dxCards>
/* The cards of the Decisions tab, from the status's board: one per item at
   decide or build that has decisions, assumptions, or waits for Continue,
   and one per item anywhere else that has an open decision. Oldest stageSince
   first. A decision or an assumption is answered only at decide or build
   (canChange). What the operator reads comes from the entry's questionsAsk
   (factory_asks.decision_card): the headline, each open decision's texts and
   why it waits, and the assumptions in their two lists. The controls come
   from the stored records. deadlineText (dxDeadlineText) and askLines
   (dxAskLines) are handed in, because this helper calls nothing outside
   itself. A line marked clock is worded by deadlineText, since it changes
   with the time; any other line is the sent one. waits is dxDeadlineText's.
   Away from decide and build an item shows its headline and its open
   decisions, and no assumptions, since nothing goes ahead on them there.
   An assumption's index is its number for a dispute: from 1 among the
   records that are objects, as the server counts them.
   Every string a model or the operator wrote is returned as it is. */
function dxCards(board, nowMs, mode, waits, deadlineText, askLines) {
  const isObj = function (v) { return !!v && typeof v === "object" && !Array.isArray(v); };
  const isText = function (v) { return typeof v === "string" && v !== ""; };
  const text = function (v) { return typeof v === "string" ? v : ""; };
  const objects = function (v) { return Array.isArray(v) ? v.filter(isObj) : []; };
  const options = function (d) {
    return objects(d.options).map(function (o) {
      const one = { key: o.key, label: text(o.label), leadsTo: text(o.leadsTo), recommended: o.key === d.recommended };
      // The button's words are the line the command line prints for the option.
      const line = askLines({ open: [{ options: [one] }] }).filter(function (l) { return l[0] === "option"; })[0];
      one.line = line ? line[1] : "";
      return one;
    });
  };
  const VIA = { tab: "you (in the editor)", cli: "you (command line)", telegram: "you (Telegram)" };
  const byText = function (a) {
    if (a.by === "precedent") return "precedent " + text(a.precedent);
    if (a.by === "default") return "the default at its deadline";
    if (a.by === "operator") return Object.prototype.hasOwnProperty.call(VIA, a.via) ? VIA[a.via] : "you";
    return text(a.by);
  };
  const answerText = function (d) {
    const a = d.answer;
    if (typeof a.text === "string") return a.text;
    let found = null;
    (Array.isArray(d.options) ? d.options : []).forEach(function (o) {
      if (found === null && isObj(o) && o.key === a.option) found = text(o.label) + ". " + text(o.leadsTo);
    });
    return found !== null ? found : String(a.option);
  };
  const cards = [];
  Object.keys(isObj(board) ? board : {}).forEach(function (stage) {
    (Array.isArray(board[stage]) ? board[stage] : []).forEach(function (it) {
      if (!isObj(it)) return;
      const decisions = objects(it.decisions);
      const open = decisions.filter(function (d) { return !isObj(d.answer); });
      const settled = decisions.filter(function (d) { return isObj(d.answer); });
      const stored = Array.isArray(it.assumptions) ? it.assumptions : [];
      const settling = stage === "decide" || stage === "build";
      const questions = isObj(it.questions) ? it.questions : {};
      const canContinue = stage === "decide" && !it.review && isText(questions.screenedAt) &&
        !open.length && !isText(it.confirmedAt);
      if (!open.length && !(settling && (decisions.length || objects(stored).length || canContinue))) return;
      const ask = isObj(it.questionsAsk) ? it.questionsAsk : {};
      const sent = {};
      objects(ask.open).forEach(function (d) { sent[d.id] = d; });
      const assumed = function (list) {
        return objects(list).filter(function (a) { return isObj(stored[a.index]); }).map(function (a) {
          const src = stored[a.index].source;
          return { index: objects(stored.slice(0, a.index)).length + 1, text: text(a.text),
            question: text(a.question), answer: text(a.answer), detail: text(a.detail),
            source: isObj(src) ? text(src.kind) + " " + text(src.ref) : null };
        });
      };
      const counts = askLines(ask, false).filter(function (l) { return l[0] === "count"; })
        .map(function (l) { return l[1]; });
      // Elsewhere nothing goes ahead on them and none can be answered.
      const user = settling ? assumed(ask.user) : [], engineering = settling ? assumed(ask.engineering) : [];
      cards.push({
        id: String(it.id), name: text(it.name), since: it.stageSince, stage: stage,
        headline: text(ask.headline), goes: settling ? text(ask.goes) : "",
        open: open.map(function (d) {
          const s = isObj(d.suggested) ? d.suggested : null;
          const say = isObj(sent[d.id]) ? sent[d.id] : {};
          let suggestion = null;
          if (s) {
            let label = String(s.option);
            options(d).forEach(function (o) { if (o.key === s.option) label = o.label; });
            suggestion = { precedent: text(s.precedent), option: s.option,
              text: "An earlier answer of yours (" + text(s.precedent) + ") would choose: " + label + "." };
          }
          return { id: d.id, question: text(d.question), context: text(d.context), options: options(d),
            flagged: d.reversible !== true, door: isText(d.door) ? d.door : null, detail: text(d.detail),
            deadlineText: say.clock === true ? deadlineText(d, nowMs, mode, waits) : text(say.waits),
            suggestion: suggestion };
        }),
        settled: settled.map(function (d) {
          return { id: d.id, question: text(d.question), answerText: answerText(d), byText: byText(d.answer),
            canChange: settling, at: text(d.answer.at), note: text(d.answer.note), options: options(d) };
        }),
        user: user, userHead: user.length ? counts[0] : "",
        engineering: engineering, engineeringHead: engineering.length ? counts[counts.length - 1] : "",
        canContinue: canContinue,
      });
    });
  });
  cards.sort(function (a, b) {
    const x = String(a.since), y = String(b.since);
    if (x !== y) return x < y ? -1 : 1;
    return a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
  });
  return cards;
}
// </dxCards>
```

Replace everything from the line

```js
function dxOpenEl(card, d, ui) {
```

up to, and not including, the line

```js
function dxCardEl(card) {
```

with this and one empty line after it

```js
/* One open decision: the situation, the question, the options, why it waits.
   Its exact technical meaning and the name of what flagged it are in the
   fold. */
function dxOpenEl(card, d, ui) {
  const settling = card.stage === "decide" || card.stage === "build";
  const controls = settling ? dxAnswerControls(card, d, ui, false) : [];
  const exact = [d.detail ? h("div", { class: "fx-pre dx-detail" }, d.detail) : null,
    d.door ? h("div", { class: "fx-detail fx-pre" }, "What flagged it: " + d.door + ".") : null];
  return h("div", { class: "dx-decision", "data-decision": d.id },
    d.context ? h("p", { class: "fx-pre dx-context" }, d.context) : null,
    h("strong", { class: "fx-pre dx-question" }, d.question),
    controls[0],
    h("div", { class: "fx-detail dx-deadline" + (d.flagged ? " fx-door" : ""), "data-id": card.id,
      "data-decision": d.id }, d.deadlineText),
    d.suggestion ? h("div", { class: "fx-detail fx-pre dx-suggestion" }, d.suggestion.text) : null,
    settling ? controls.slice(1)
      : h("div", { class: "fx-detail dx-readonly" }, "It can be answered when " + card.id +
          " is at decide or build. It is at " + card.stage + " now."),
    d.detail || d.door ? dxFold("decision:" + card.id + ":" + d.id, "Exact meaning", exact) : null);
}

/* What the factory goes ahead on: what someone using the product would
   notice as a list, the engineering choices counted on a closed fold.
   No assumption is left out: one the run did not sort is in the fold. */
function dxAssumedEls(card, ui, canChange) {
  const list = function (rows) {
    return h("ul", { class: "fx-list dx-assumptions" },
      rows.map(function (a) { return dxAssumptionEl(card, a, ui, canChange); }));
  };
  if (!card.user.length && !card.engineering.length) return null;
  return [h("div", { class: "fx-ask-head dx-goes" }, card.goes),
    card.user.length ? [h("div", { class: "fx-subhead" }, card.userHead), list(card.user)] : null,
    card.engineering.length
      ? dxFold("engineering:" + card.id, card.engineeringHead, list(card.engineering)) : null];
}

/* One assumption, with its question, its answer, its exact meaning and where
   it comes from in a fold, and "That is wrong" opening a box for the right
   answer: the assumption becomes a decision settled by that answer. The box
   shows the stored question and the exact meaning first, because the answer
   is recorded against those and not against the everyday sentence. */
function dxAssumptionEl(card, a, ui, canChange) {
  // Keyed by the question too: after the assumptions shift, a text typed for
  // one is never shown under another.
  const base = card.id + ":A" + a.index + ":" + a.question;
  const key = "wrong:" + base;
  const kids = [h("div", { class: "fx-pre dx-says" }, a.text),
    dxFold("assumption:" + base, "Exact meaning", [
      h("div", { class: "fx-pre dx-question" }, a.question),
      h("div", { class: "fx-pre dx-assumed" }, "Assumed: " + a.answer),
      a.detail ? h("div", { class: "fx-pre dx-detail" }, a.detail) : null,
      h("div", { class: "fx-detail fx-pre" }, a.source ? "Source: " + a.source + "."
        : "No source: the factory assumed it.")])];
  if (canChange) {
    const text = dxField(key, "What is right instead, for " + card.id + " assumption " + a.index,
      "What is right instead? One line (up to 1,000 characters)", 1000);
    const extras = dxExtras(base, ui.controls);
    // A dispute renumbers the item's assumptions: what was typed for any of them is spent.
    const prefix = ":" + card.id + ":A";
    const forget = function (k) { return k.indexOf(card.id + ":A") === 0 || k.indexOf(prefix) >= 0; };
    const send = h("button", { class: "btn small primary", type: "button", "data-action": "send-wrong",
      onClick: function () {
        const t = dxLine(text.value);
        if (!t) { ui.say("Say what is right instead first."); return; }
        dxSend(card.id, "/api/factory/decide", dxDecideBody(card.id, card.since, "dispute",
          { assumption: a.index, question: a.question, text: t }, extras.values()), ui, forget);
      } }, "Send");
    ui.controls.push(text, send);
    // Open while it holds text: a hidden box never holds any (dxCloseBox).
    const open = dxUI.shown[key] || dxUI.drafts[key] || dxUI.drafts["note:" + base];
    const box = h("div", { class: "dx-write", hidden: !open },
      h("div", { class: "fx-detail fx-pre dx-disputed" }, "You are answering: " + a.question),
      a.detail ? h("div", { class: "fx-detail fx-pre dx-disputed-detail" }, a.detail) : null,
      h("div", { class: "fx-card-actions" }, text, send), extras.el);
    const toggle = h("button", { class: "btn small ghost", type: "button", "data-action": "wrong",
      onClick: function () {
        box.hidden = !box.hidden;
        if (box.hidden) dxCloseBox(box, [key, "note:" + base]);
        else { dxUI.shown[key] = true; text.focus(); }
      } }, "That is wrong");
    ui.controls.push(toggle);
    kids.push(h("div", { class: "fx-card-actions" }, toggle), box);
  }
  return h("li", { class: "dx-assumption", "data-index": String(a.index) }, kids);
}
```

Remove

```js
.dx-door { border-color: var(--block); color: var(--block); }
```

Replace

```js
   too-many-questions), whose card offers no Accept. A split or merge card's
   Accept carries the verdict out (acceptText says what it does, acceptNote
   what it writes); its parts or its duplicate, when the server would refuse
   them, and a split of an item that changed since its groom, leave no
   Accept. Such a card has no route: the door it would carry comes from the
   server (oneClickDoor, else the triage record's), and its line says where
   Accept carries it; a door the server says Accept cannot carry
   (oneClickDoorCarried false) leaves no Accept and shows the server's
   sentence (oneClickDoorNote). mergeTarget is the id a merge names, which
   the DOM code looks up in the page's items (fxMergeTarget). */
```

with

```js
   too-many-questions), whose card offers no Accept. What the card says is
   the server's (entry.ask, factory_asks.card): headline, proposes and why
   (what a model suggests, null without one), acceptLine ("If you accept",
   null where Accept is refused) and notes. This helper holds none of those
   sentences: it decides only which controls the card has. A split or merge
   card's Accept carries the verdict out (acceptText is its button); its
   parts or its duplicate, when the server would refuse them, a split of an
   item that changed since its groom, a door the server says Accept cannot
   carry (oneClickDoorCarried false) and a card whose ask says nothing of
   Accept leave no Accept. Such a card has no route. door says why a routed card does not offer to merge by itself.
   mergeTarget is the id a merge names, which the DOM code looks up in the
   page's items (fxMergeTarget). */
```

Replace

```js
  const REASONS = {
    "groom-report": "The groom ran in report mode: its changes wait for you.",
    "groom-pending": "The groom proposed changes that only you can make.",
    "groom-done": "The groom found it already done.",
    "groom-retire": "The groom proposes to retire it.",
    "groom-split": "The groom proposes to split it.",
    "groom-merge": "The groom found that it duplicates another item.",
    "triage-report": "Triage ran in report mode: its route waits for you.",
    "triage-not-evaluated": "Triage could not evaluate the item.",
    "triage-send-back": "Triage would send it back to groom.",
    "triage-sent-back-again": "Triage would send it back to groom a second time.",
    "too-many-questions": "The factory would have to ask more than five questions about it, " +
      "a second time. Send it back with a note that makes it specific, or remove it.",
    "build-blocked": "The build stopped on a question it could not settle.",
  };
  const SCORES = [["selfContained", "Self-contained"], ["narrow", "Narrow"],
                  ["unambiguous", "Unambiguous"], ["checkable", "Checkable"]];
  const id = String(entry.id);
```

with

```js
  const ROUTE_WORDS = { "hands-off": "The factory merges it", "operator-merges": "You merge it",
                        "needs-decisions": "Ask me questions first" };
  const SCORES = [["selfContained", "Self-contained"], ["narrow", "Narrow"],
                  ["unambiguous", "Unambiguous"], ["checkable", "Checkable"]];
  const id = String(entry.id);
  const ask = isObj(entry.ask) ? entry.ask : {};
  const sent = function (key) { return isText(ask[key]) ? ask[key] : null; };
```

Replace

```js
      door = "Matched the one-way door " + triage.door.name +
        (isText(triage.door.matched) ? " (" + triage.door.matched + ")" : "") +
        ", so it is never routed hands-off.";
    }
  }
  // The door a split carries to its parts, or a merge to its target: such a card has no
  // route. The server says whether Accept can carry it (oneClickDoorCarried).
  const target = isText(pending.duplicateOf) ? pending.duplicateOf : null;
  const oneDoor = !oneClick ? null
    : isObj(entry.oneClickDoor) && isText(entry.oneClickDoor.name) ? entry.oneClickDoor
    : triage && isObj(triage.door) && isText(triage.door.name) ? triage.door : null;
  const uncarried = oneClick && entry.oneClickDoorCarried === false;
  if (oneDoor) {
    doorFound = true;
    door = "Matched the one-way door " + oneDoor.name +
      (isText(oneDoor.matched) ? " (" + oneDoor.matched + ")" : "") +
      (uncarried ? "." : verdict === "split" ? ": Accept carries it to every part."
        : ": Accept carries it to " + (target || "the item it merges into") + ".");
  }
```

with

```js
      door = "This was flagged as possibly hard to undo" +
        (isText(triage.door.matched) ? " (" + triage.door.matched + ")" : "") +
        ", so the factory will not merge it by itself.";
    }
  }
  const target = isText(pending.duplicateOf) ? pending.duplicateOf : null;
  // The flag a split or merge carries is said in the server's notes (ask.notes).
  const uncarried = oneClick && entry.oneClickDoorCarried === false;
  // The server sees what the page cannot (a split with no record of what was read).
  const refused = oneClick && sent("headline") !== null && sent("accept") === null;
```

Replace

```js
  let acceptNote = null;
  if (tooVague) {
    acceptNote = id + " would need more than five questions answered before it could be built. " +
      "Send it back with a note that makes it specific, or remove it.";
  } else if (blocked) {
    acceptNote = "The build of " + id + " stopped on a question. " +
      "Send it back with a note that answers it, or remove it.";
  } else if (verdict === "split" && !parts) {
    acceptNote = "The groom's parts cannot be used. Send it back or remove it.";
  } else if (verdict === "split" && entry.stale === "the item changed") {
    acceptNote = id + " changed since it was groomed. Send it back to be groomed again " +
      "(Groom again), or remove it.";
  } else if (verdict === "merge" && !target) {
    acceptNote = "The groom names no item it duplicates. Send it back or remove it.";
  } else if (uncarried) {
    // The server's own refusal, as the accept would raise it.
    const why = isText(entry.oneClickDoorNote) ? entry.oneClickDoorNote
      : id + " carries a one-way door Accept cannot carry. Send it back or remove it";
    acceptNote = /[.!?]$/.test(why) ? why : why + ".";
  } else if (!groom) {
    acceptNote = id + " has no groom record to accept. Send it back or remove it.";
  } else if (!noRoute && !triage) {
    acceptNote = id + " has no triage record to accept. Send it back or remove it.";
  }
  const accept = acceptNote === null;
  let acceptText = "Accept";
  if (accept && verdict === "split") {
    acceptText = "Accept: split into " + parts.length + " items";
    acceptNote = "Accept creates " + parts.length + " new items from the parts above, with " + id +
      "'s priority and dependencies, and discards " + id + ".";
  } else if (accept && verdict === "merge") {
    acceptText = "Accept: merge into " + target;
    acceptNote = "Accept discards " + id + " and notes it on " + target + ". Items that depend on " +
      id + " will depend on " + target + ".";
  }
```

with

```js
  // Each case below is one the server's accept refuses; the card's notes say why.
  const accept = !(tooVague || blocked || (verdict === "split" && (!parts || entry.stale === "the item changed")) ||
    (verdict === "merge" && !target) || uncarried || refused || !groom || (!noRoute && !triage));
  let acceptText = "Accept";
  if (accept && verdict === "split") acceptText = "Accept: split into " + parts.length + " items";
  else if (accept && verdict === "merge") acceptText = "Accept: merge into " + target;
```

Replace

```js
    route = { proposed: proposed, selected: selected, options: options };
```

with

```js
    route = { proposed: proposed, selected: selected, options: options, words: ROUTE_WORDS };
```

Replace

```js
    title: (tooVague ? "Too many open questions: " : blocked ? "The build stopped on a question: " : "") +
      (shown(entry.name) ? id + " " + shown(entry.name) : id),
    verdict: verdict,
    // A stopped build is about the build, not the groom: no verdict tag.
    verdictText: blocked ? null : verdict ? "Groom verdict: " + verdict : "No groom verdict",
    sendBackText: blocked ? "Send back with a note" : "Send back",
    summary: groom && isText(groom.summary) ? groom.summary : "",
    reasons: texts(review.reasons).map(function (r) {
      return Object.prototype.hasOwnProperty.call(REASONS, r) ? REASONS[r] : r;
    }),
```

with

```js
    title: shown(entry.name) ? id + " " + shown(entry.name) : id,
    headline: sent("headline"),
    proposes: sent("proposes"),
    why: sent("why"),
    acceptLine: sent("accept"),
    notes: texts(ask.notes),
    verdict: verdict,
    sendBackText: blocked ? "Send back with a note" : "Send back",
    summary: groom && isText(groom.summary) ? groom.summary : "",
```

Replace

```js
    // What "Groom again" sends: the note a stale row sends for the same signal.
    groomAgainNote: stale ? ("Groom again: " + stale).slice(0, 500) : null,
    acceptNote: acceptNote,
```

with

```js
    // What "Look at it again" sends: the note a stale row sends for the same signal.
    groomAgainNote: stale ? ("Groom again: " + stale).slice(0, 500) : null,
```

Replace

```js
  const way = "send this item back to be groomed again, or remove it.";
```

with

```js
  const way = "send this item back to be looked at again, or remove it.";
```

Replace

```js
/* The "Ready" list: items waiting at build, then at questions, with the
   route triage recorded and how many decisions and assumptions the item
   carries. A board without them (an older server) gives []. */
function fxReadyRows(board) {
  const rows = [];
```

with

```js
/* The "Ready" list: items waiting at build, then at questions, with how the
   item goes on (the recorded route, in the words of the review card's
   choice; one no choice has is shown as it is) and how many decisions and assumptions the item
   carries. A board without them (an older server) gives []. */
function fxReadyRows(board) {
  const rows = [];
  // fxReviewCard's words for the same three (a test keeps them equal).
  const WORDS = { "hands-off": "The factory merges it", "operator-merges": "You merge it",
                  "needs-decisions": "Ask me questions first" };
```

Replace

```js
        ? it.triage.route : "no route recorded";
      const count = function (v) {
        return Array.isArray(v) ? v.filter(function (x) { return !!x && typeof x === "object"; }).length : 0;
      };
      rows.push({ id: it.id, name: it.name, stage: stage, route: route,
```

with

```js
        ? it.triage.route : "not chosen yet";
      const count = function (v) {
        return Array.isArray(v) ? v.filter(function (x) { return !!x && typeof x === "object"; }).length : 0;
      };
      rows.push({ id: it.id, name: it.name, stage: stage,
        route: Object.prototype.hasOwnProperty.call(WORDS, route) ? WORDS[route] : route,
```

Replace

```js
   "Groom again" sends, cut to 500. */
```

with

```js
   "Look at it again" sends, cut to 500. */
```

Replace

```js
    "aria-label": label, placeholder: "What should the next groom look at? (1 to 500 characters)" });
```

with

```js
    "aria-label": label, placeholder: "What should the factory look at this time? (1 to 500 characters)" });
```

Replace

```js
/* "Groom again" sends the item back to groom with the stale signal as its note,
```

with

```js
/* "Look at it again" sends the item back to groom with the stale signal as its note,
```

Replace

```js
    } }, "Groom again");
```

with

```js
    } }, "Look at it again");
```

Replace

```js
    h("strong", { class: "fx-card-title" }, card.title),
    card.verdictText ? h("span", { class: "fx-tag" }, card.verdictText) : null)];
  if (card.summary) kids.push(h("p", { class: "fx-pre fx-summary" }, card.summary));
  if (card.reasons.length) {
    kids.push(h("ul", { class: "fx-list fx-reasons" },
      card.reasons.map(function (r) { return h("li", null, r); })));
```

with

```js
    h("strong", { class: "fx-card-title" }, card.title))];
  if (card.headline) kids.push(h("div", { class: "fx-ask-head fx-headline" }, card.headline));
  if (card.proposes) kids.push(h("p", { class: "fx-pre fx-summary fx-proposes" }, card.proposes));
  if (card.why) kids.push(h("p", { class: "fx-pre fx-summary fx-why" }, card.why));
  // Without a suggestion in the voice, the summary the look at the item left.
  if (!card.proposes && !card.why && card.summary) {
    kids.push(h("p", { class: "fx-pre fx-summary" }, card.summary));
```

Replace

```js
      card.actions.accept ? "What Accept would write" : "What the groom proposes"));
```

with

```js
      card.actions.accept ? "What Accept would write" : "What the factory suggests"));
```

Replace

```js
    kids.push(h("div", { class: "fx-subhead" }, "Triage scores (0 to 2)"));
```

with

```js
    kids.push(h("div", { class: "fx-subhead" }, "How the factory rated it (0 to 2)"));
```

Replace

```js
  // Accept, with the route and the "without the groom changes" box.
```

with

```js
  // What Accept does and what else to know, in the server's words, above the controls.
  if (offered && card.acceptLine) {
    kids.push(h("div", { class: "fx-ask-head" }, "If you accept"));
    kids.push(h("p", { class: "fx-pre fx-summary fx-accept-line" }, card.acceptLine));
  }
  card.notes.forEach(function (n) { kids.push(h("div", { class: "fx-detail fx-pre fx-card-note" }, n)); });

  // Accept, with the way it goes on and the "without the suggested changes" box.
```

Replace

```js
      sel = h("select", { class: "fx-route", "aria-label": "Route for " + card.id },
        card.route.selected ? null : h("option", { value: "" }, "Choose a route"),
        card.route.options.map(function (r) {
          return h("option", { value: r }, r + (r === card.route.proposed ? " (proposed)" : ""));
        }));
      sel.value = card.route.selected;
      ui.controls.push(sel);
      accept.push(h("label", { class: "fx-inline" }, "Route ", sel));
```

with

```js
      sel = h("select", { class: "fx-route", "aria-label": "How " + card.id + " goes on" },
        card.route.selected ? null : h("option", { value: "" }, "Choose one"),
        card.route.options.map(function (r) {
          return h("option", { value: r }, card.route.words[r] + (r === card.route.proposed ? " (suggested)" : ""));
        }));
      sel.value = card.route.selected;
      ui.controls.push(sel);
      accept.push(h("label", { class: "fx-inline" }, "How it goes on ", sel));
```

Replace

```js
      accept.push(h("label", { class: "fx-inline" }, box, " Without the groom changes"));
```

with

```js
      accept.push(h("label", { class: "fx-inline" }, box, " Without the suggested changes"));
```

Replace

```js
          if (!sel.value) { say("Choose a route first."); return; }
```

with

```js
          if (!sel.value) { say("Choose how it goes on first."); return; }
```

Remove

```js
  // Why there is no Accept, or what a split's or merge's Accept writes.
  if (card.acceptNote && (offered || !card.actions.accept)) {
    accept.push(h("div", { class: "fx-detail fx-accept-note" }, card.acceptNote));
  }
```

Replace

```js
        say("Send back needs a note of 1 to 500 characters" +
          (text ? " (this one has " + text.length + ")" : "") + ": what the next groom should look at.");
```

with

```js
        say("Send back needs a note of 1 to 500 characters" +
          (text ? " (this one has " + text.length + ")" : "") + ": what the factory should look at this time.");
```

Replace

```js
        err.say("Send back needs a note of 1 to 500 characters" +
          (text ? " (this one has " + text.length + ")" : "") + ": what the next groom should look at.");
```

with

```js
        err.say("Send back needs a note of 1 to 500 characters" +
          (text ? " (this one has " + text.length + ")" : "") + ": what the factory should look at this time.");
```

Replace

```js
          h("th", null, "Route"), h("th", null, "Decisions"), h("th", null, ""))),
```

with

```js
          h("th", null, "How it goes on"), h("th", null, "Decisions"), h("th", null, ""))),
```

Replace

```js
// scrollTo: an item id to bring into view on the next draw.
const dxUI = { msgs: {}, busy: {}, drafts: {}, shown: {}, noPrecedent: {}, notice: null, error: null,
```

with

```js
// details: {key: true}, the folds that are open (dxFold): a redraw keeps them open.
// folds: {key: true}, the folds drawn now, so a gone one is forgotten.
// scrollTo: an item id to bring into view on the next draw.
const dxUI = { msgs: {}, busy: {}, drafts: {}, shown: {}, noPrecedent: {}, details: {}, folds: {},
               notice: null, error: null,
```

Replace

```js
/* Rewrite each drawn deadline line from the decision as the status has it now. */
function dxRefreshDeadlines() {
  const root = document.getElementById("decisions-root");
  const fx = state.fx;
  if (!root || !fx) return;
  const lines = root.querySelectorAll(".dx-deadline");
  for (let i = 0; i < lines.length; i++) {
    const id = lines[i].getAttribute("data-id"), qid = lines[i].getAttribute("data-decision");
    Object.keys(fx.board || {}).forEach(function (stage) {
      // Elsewhere the line says nothing is applied (dxCards): it does not follow the clock.
      if (stage !== "decide") return;
      (Array.isArray(fx.board[stage]) ? fx.board[stage] : []).forEach(function (it) {
        if (!it || String(it.id) !== id || !Array.isArray(it.decisions)) return;
        it.decisions.forEach(function (d) {
          if (d && d.id === qid && !d.answer) {
            lines[i].textContent = dxDeadlineText(d, Date.now(), fx.decisions && fx.decisions.mode, dxWaits(fx));
          }
        });
      });
    });
```

with

```js
/* The tab's cards from a status, as of now. */
function dxCardsNow(fx) {
  return dxCards(fx.board, Date.now(), fx.decisions && fx.decisions.mode, dxWaits(fx),
    function (d, nowMs, mode, waits) { return dxDeadlineText(d, nowMs, mode, waits); },
    function (ask, full) { return dxAskLines(ask, full); });
}
/* Rewrite each drawn line that says why a decision waits, as the status and
   the clock have it now. One whose words do not change with the time is
   written again with the same text. */
function dxRefreshDeadlines() {
  const root = document.getElementById("decisions-root");
  if (!root || !state.fx) return;
  const said = {};
  dxCardsNow(state.fx).forEach(function (card) {
    card.open.forEach(function (d) { said[card.id + ":" + d.id] = d.deadlineText; });
  });
  const lines = root.querySelectorAll(".dx-deadline");
  for (let i = 0; i < lines.length; i++) {
    const text = said[lines[i].getAttribute("data-id") + ":" + lines[i].getAttribute("data-decision")];
    if (typeof text === "string") lines[i].textContent = text;
```

Replace

```js
  for (let i = 0; i < fields.length; i++) fields[i].value = "";
```

with

```js
  for (let i = 0; i < fields.length; i++) fields[i].value = "";
}
/* A closed part of a card, opened by the operator and kept open across
   redraws. It does not close over a text box that holds text: a hidden box
   never holds any (dxCloseBox). */
function dxFold(key, summary, kids) {
  dxUI.folds[key] = true;
  const el = h("details", { class: "fx-pr-detail dx-fold", open: !!dxUI.details[key] },
    h("summary", null, summary), kids);
  el.addEventListener("toggle", function () {
    const fields = el.querySelectorAll(".dx-field");
    for (let i = 0; i < fields.length && !el.open; i++) if (fields[i].value) el.open = true;
    if (el.open) dxUI.details[key] = true;
    else delete dxUI.details[key];
  });
  return el;
```

Replace

```js
   button per option, the recommended one marked; "Write an answer"; the
```

with

```js
   button per option with the option's line; "Write an answer"; the
```

Replace

```js
    const suggested = d.suggestion && d.suggestion.option === o.key;
    const btn = h("button", { class: "btn small" + (o.recommended ? " primary" : ""), type: "button",
      "data-action": "option", "data-decision": d.id, "data-option": o.key,
      onClick: function () { send({ option: o.key }); } },
      o.label + (o.recommended ? " (recommended)" : "") +
        (suggested ? " (precedent " + d.suggestion.precedent + " suggests it)" : ""));
```

with

```js
    const btn = h("button", { class: "btn small" + (o.recommended ? " primary" : ""), type: "button",
      "data-action": "option", "data-decision": d.id, "data-option": o.key,
      onClick: function () { send({ option: o.key }); } },
      o.line);
```

Replace

```js
    kids.push(h("div", { class: "fx-subhead" }, card.open.length === 1 ? "Open decision" : "Open decisions"));
    kids.push(h("div", { class: "dx-decisions" }, card.open.map(function (d) { return dxOpenEl(card, d, ui); })));
  }
  if (card.assumptions.length) {
    kids.push(h("div", { class: "fx-subhead" }, "What the factory assumed"));
    kids.push(h("ul", { class: "fx-list dx-assumptions" },
      card.assumptions.map(function (a) { return dxAssumptionEl(card, a, ui, canChange); })));
  }
```

with

```js
    kids.push(h("div", { class: "fx-ask-head dx-headline" }, card.headline));
    kids.push(h("div", { class: "dx-decisions" }, card.open.map(function (d) { return dxOpenEl(card, d, ui); })));
  }
  kids.push(dxAssumedEls(card, ui, canChange));
```

Replace

```js
    "What should the next groom look at? (1 to 500 characters)", 500);
```

with

```js
    "What should the factory look at this time? (1 to 500 characters)", 500);
```

Replace

```js
        ui.say("Send back needs a note of 1 to 500 characters" +
          (text ? " (this one has " + text.length + ")" : "") + ": what the next groom should look at.");
```

with

```js
        ui.say("Send back needs a note of 1 to 500 characters" +
          (text ? " (this one has " + text.length + ")" : "") + ": what the factory should look at this time.");
```

Replace

```js
    ? "Mode on: a reversible decision takes its recommended answer at its deadline."
    : mode === "report"
      ? "Mode report: nothing is settled without you, and an item leaves decide only when you answer or press Continue."
      : "The questions stage is switched off. What is here was asked before.";
```

with

```js
    ? "When a question has a time to answer by and you do not answer by then, the factory goes with the answer it suggested."
    : mode === "report"
      ? "The factory chooses nothing by itself in this project. An item goes on only when you have answered its questions or pressed Continue."
      : "The factory asks no new questions in this project. What is here was asked before.";
```

Replace

```js
    return !c.open.length && !c.canContinue && c.assumptions.length;
```

with

```js
    return !c.open.length && !c.canContinue && c.user.length + c.engineering.length;
```

Replace

```js
      h("ul", { class: "fx-list dx-assumptions" },
        card.assumptions.map(function (a) { return dxAssumptionEl(card, a, ui, canChange); })),
      err.box);
```

with

```js
      dxAssumedEls(card, ui, canChange), err.box);
```

Replace

```js
  const cards = dxCards(fx.board, Date.now(), fx.decisions && fx.decisions.mode, dxWaits(fx));
  const panels = [dxWaitingPanel(fx, cards), dxSettledPanel(cards), dxPrecedentsPanel(fx), dxSharesPanel(fx)];
```

with

```js
  dxUI.folds = {};
  const cards = dxCardsNow(fx);
  const panels = [dxWaitingPanel(fx, cards), dxSettledPanel(cards), dxPrecedentsPanel(fx), dxSharesPanel(fx)];
  Object.keys(dxUI.details).forEach(function (key) { if (!dxUI.folds[key]) delete dxUI.details[key]; });
```

- [ ] **Step 6: The sentences on Telegram.**

In `skills/new-product-backlog/scripts/factory_notify.py`:

Replace

```python
DOOR_END = "A one-way door: answer in the Decisions tab."
NO_BUTTONS_END = "Answer in the Decisions tab."
# The tab's dxDeadlineText says the same, in the same words (a test ties them).
DEADLINE_TEXTS = {
    "on": "If nobody answers by {when}, the factory uses {label}.",
    "on-passed": "The deadline passed: the factory uses {label} on its next tick.",
    "report": "Waits for your answer. In mode on the factory would use {label} at {when}.",
    "report-passed": "The deadline passed: the factory would have used {label}.",
    "waits": "Waits for your answer.",
    # A decision whose suggested precedent the screen doubts fits takes no default.
    "doubted": "The screen doubts the precedent fits: it waits for you.",
}
```

with

```python
NO_BUTTONS_END = "Answer in the Decisions tab."
# The words are factory_asks.WAITS'. The tab's dxDeadlineText says the same (a
# test runs both).
DEADLINE_TEXTS = {key: asks.WAITS[key] for key in ("on", "on-passed", "report", "report-passed",
                                                  "waits", "doubted")}
# A decision whose suggested precedent the screen doubts fits takes no default.
```

Replace

```python
    recommendation and the deadline sentence; a one-way door ends with
    DOOR_END, and a reversible decision sent with no buttons with
    NO_BUTTONS_END. Within MESSAGE_MAX: the context goes first, then the
    options' leadsTo, then the item's name; never the question or a label.
```

with

```python
    recommendation and why it waits: the deadline sentence for a reversible
    decision, and for one flagged as hard to undo the sentence the tab shows
    (decisions.waits_text). A message with no buttons ends with
    NO_BUTTONS_END, and a flagged decision never has any. Within
    MESSAGE_MAX: the context goes first, then the options' leadsTo, then
    the item's name; never the question or a label.
```

Replace

```python
        if not reversible:
            lines.append(DOOR_END)
        else:
            lines.append(deadline_text(decision, mode, tz, now))
            if not buttons:
                lines.append(NO_BUTTONS_END)
```

with

```python
        if reversible:
            lines.append(deadline_text(decision, mode, tz, now))
        else:
            # Its sentence is chosen from the row alone: no config and no clock.
            lines.append(plain(decisions.waits_text(item, decision, {}, now, "")["text"],
                               asks.WAITS_MAX))
        if not (reversible and buttons):
            lines.append(NO_BUTTONS_END)
```

- [ ] **Step 7: Run the tests and see them pass.**

```bash
node tests/editor_filters.test.mjs
node tests/editor_prompts.test.mjs
node tests/parse_feature_cell.test.mjs
python3 -m unittest discover -s tests -p "new_product_backlog_factory_cli_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_notify_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_tick_test.py"
python3 -m unittest discover -s tests -p "new_product_backlog_factory_decisions_test.py"
grep -rn "DOOR_END\|dx-door\|If nobody answers\|Waits for your answer\.\|on its next tick\.\|Groom verdict: " skills/new-product-backlog/templates/editor.html skills/new-product-backlog/scripts/factory_notify.py tests/
```

Expected: `all assertions passed` three times, `OK` four times (the writer saw 197, 190, 458 and 153 tests), and nothing from the `grep`.

- [ ] **Step 8: Look at the page in headless Chrome.** Everything is in a temporary folder and on ports 8793 and 9333. Run this from the repository's root, in one shell:

```bash
T=$(mktemp -d)
mkdir -p "$T/home" "$T/tmp"
export BACKLOG_FACTORY_NO_REAL_RUNS=1
export BACKLOG_FACTORY_MACHINE_DIR="$T/machine"
export BACKLOG_FACTORY_WORK_DIR="$T/work"
export BACKLOG_FACTORY_TMP_DIR="$T/tmp"
F="$T/proj/docs/backlog/product-backlog.json"
CLI=skills/new-product-backlog/scripts/backlog.py
python3 "$CLI" add "$F" --name "Checks for the weekly report"
python3 "$CLI" add "$F" --name "Export the history"
python3 "$CLI" add "$F" --name "Shorten the guide"
python3 - "$F" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, "skills/new-product-backlog/scripts")
import core
import factory_stages as stages
import factory_store as store
path = Path(sys.argv[1])
data = core.load(path)
at = "2026-12-22T09:40:00Z"


def asked(**over):
    return dict({"id": "Q1", "question": "Which checks may an edit switch off?",
                 "context": "Two edits against a check can switch it off. <img src=x onerror=alert(1)>",
                 "options": [{"key": "a", "label": "Only the length check", "leadsTo": "The others stay on."},
                             {"key": "b", "label": "Every new check", "leadsTo": "Any of them can go."}],
                 "recommended": "a", "reversible": True, "door": None, "raisedAt": at,
                 "raisedBy": "factory", "deadline": "2026-12-23T09:40:00Z",
                 "detail": "checks.switchable in checks.py"}, **over)


def groomed(verdict, ask=None, **pending):
    record = {"at": at, "run": "r-g", "verdict": verdict, "summary": "The summary.", "evidence": [],
              "applied": False, "pending": dict({"notes": "n"}, **pending)}
    return dict(record, ask=ask) if ask else record


core.set_factory(data, "BL-001", {
    "stage": "decide", "stageSince": at, "attempts": {},
    "questions": {"at": at, "run": "r-q", "screenedAt": at, "screenRun": "r-s", "asked": 2,
                  "assumed": 2, "answered": 0, "dropped": 0},
    "decisions": [asked(), asked(id="Q2", question="Drop the old table?", context="It is not read.",
                                 reversible=False, door="schema", deadline=None, detail="table old_rows")],
    "assumptions": [
        {"question": "Which folder?", "answer": "src/checks.", "source": None},
        {"question": "Are warnings saved?", "answer": "Yes, in the history.", "source": None,
         "says": "Warnings are saved with the report.", "notice": "user", "detail": "report.warnings"}]})
mine, near = stages.basis_hashes(data["items"][1], data)
core.set_factory(data, "BL-002", {
    "stage": "decide", "stageSince": at, "attempts": {},
    "review": {"since": at, "reasons": ["groom-split"]},
    # A split is accepted only while the item reads as the groom read it.
    "groom": dict(groomed("split", {"proposes": "Build the export first, then the email.",
                               "why": "The email needs a decision the export does not."},
                     parts=[{"name": "The export", "description": "A button."},
                            {"name": "The email", "description": "Sent on Monday."}]),
        basis={"item": mine, "neighbours": near, "head": None, "paths": []})})
core.set_factory(data, "BL-003", {
    "stage": "decide", "stageSince": at, "attempts": {},
    "review": {"since": at, "reasons": ["triage-report"]},
    "groom": groomed("stands"),
    "triage": {"at": at, "run": "r-t", "door": None, "evaluated": True, "route": "hands-off",
               "scores": {"selfContained": 2, "narrow": 2, "unambiguous": 2, "checkable": 2},
               "reasons": {"selfContained": "r", "narrow": "r", "unambiguous": "r", "checkable": "r"},
               "taskType": "docs", "complexity": "simple", "couldNotCheck": [], "questions": [],
               "confirmedBy": None}})
core.save(path, data)
cfg = store.load_config(path)
cfg["stages"]["questions"]["mode"] = "on"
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
const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));
const until = async (expression) => {
  for (let i = 0; i < 50 && !(await page(expression)); i += 1) await wait(200);
};
const show = (name, value) => console.log(name + ": " + JSON.stringify(value, null, 1));
const CARD = `document.querySelector('#dx-waiting [data-id="BL-001"]')`;
await until("!!" + CARD);
show("decisions", await page(`(function () {
  const card = ${CARD};
  const texts = function (el, q) { return [...el.querySelectorAll(q)].map(function (n) { return n.textContent; }); };
  return {
    headline: texts(card, ".dx-headline"),
    open: [...card.querySelectorAll(".dx-decision")].map(function (d) {
      return texts(d, ".dx-context, .dx-question, .dx-option > button, .dx-leads, .dx-deadline");
    }),
    goes: texts(card, ".dx-goes"), counts: texts(card, ".fx-subhead, .dx-fold > summary"),
    user: [...card.querySelectorAll(".dx-assumptions")].map(function (u) { return texts(u, ".dx-says"); }),
    openFolds: card.querySelectorAll("details[open]").length, images: card.querySelectorAll("img").length };
})()`));
// Open the engineering fold as a click does, draw the tab again, and look at it.
const FOLD = `[...${CARD}.querySelectorAll("details")].find(function (d) {
  return d.querySelector("summary").textContent.indexOf("Engineering") === 0; })`;
await page(FOLD + `.querySelector("summary").click()`);
await wait(200);
await page(`window.oldFold = ${FOLD}; loadDecisions()`);
await wait(1000);
show("drawn again, the fold is open", await page(`[window.oldFold !== ${FOLD}, ${FOLD}.open]`));
// Dispute the assumption a user would notice: its stored question and meaning are shown first.
const TOLD = `${CARD}.querySelector(".dx-assumption")`;
await page(TOLD + `.querySelector('[data-action="wrong"]').click()`);
show("the dispute form", await page(`[...${TOLD}.querySelectorAll(".dx-disputed, .dx-disputed-detail")]
  .map(function (n) { return n.offsetParent ? n.textContent : "hidden"; })`));
if (process.argv[2]) {
  const shot = await call("Page.captureScreenshot", { captureBeyondViewport: true });
  (await import("node:fs")).writeFileSync(process.argv[2] + "/decisions.png", Buffer.from(shot.result.data, "base64"));
}
await page(`(function () {
  const box = ${TOLD}.querySelector("textarea.dx-field:not(.dx-why)");
  box.value = "No, only in the log.";
  box.dispatchEvent(new Event("input"));
  ${TOLD}.querySelector('[data-action="send-wrong"]').click();
})()`);
await until(`document.querySelectorAll("#dx-settled .dx-settled").length === 1`);
show("settled", await page(`[...document.querySelectorAll("#dx-settled .fx-pre")]
  .map(function (n) { return n.textContent; })`));
// The review cards in the Factory tab.
await page(`setView("factory")`);
await until(`document.querySelectorAll("#fx-reviews .fx-card").length === 2`);
show("review cards", await page(`[...document.querySelectorAll("#fx-reviews .fx-card")].map(function (c) {
  return [...c.querySelectorAll(".fx-card-title, .fx-tag, .fx-headline, .fx-summary, .fx-accept-line, .fx-card-note, " +
    "option, [data-action=accept]")].map(function (n) { return n.textContent; });
})`));
if (process.argv[2]) {
  const shot = await call("Page.captureScreenshot", { captureBeyondViewport: true });
  (await import("node:fs")).writeFileSync(process.argv[2] + "/cards.png", Buffer.from(shot.result.data, "base64"));
}
socket.close();
JS
HOME="$T/home" python3 "$CLI" serve "$F" --port 8793 --no-commit > "$T/serve.log" 2>&1 &
SERVER=$!
sleep 2
HOME="$T/home" "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --disable-gpu \
  --remote-debugging-port=9333 --user-data-dir="$T/chrome" --window-size=1200,1800 \
  --no-first-run --disable-background-networking --disable-component-update --disable-sync \
  --use-mock-keychain --host-resolver-rules="MAP * ~NOTFOUND , EXCLUDE 127.0.0.1" \
  "http://127.0.0.1:8793/#decisions" > "$T/chrome.log" 2>&1 &
CHROME=$!
node "$T/drive.mjs" "$T"
kill "$CHROME" "$SERVER"
unset BACKLOG_FACTORY_NO_REAL_RUNS BACKLOG_FACTORY_MACHINE_DIR BACKLOG_FACTORY_WORK_DIR BACKLOG_FACTORY_TMP_DIR
echo "pictures: $T/decisions.png $T/cards.png"
```

Expected, but for the last line, which names two pictures to look at:

```text
BL-001
BL-002
BL-003
rows written, schema 10
decisions: {
 "headline": [
  "2 questions need your answer before this can be built"
 ],
 "open": [
  [
   "Two edits against a check can switch it off. <img src=x onerror=alert(1)>",
   "Which checks may an edit switch off?",
   "a) Only the length check  (recommended)",
   "The others stay on.",
   "b) Every new check",
   "Any of them can go.",
   "The time to answer has passed. The factory goes with Only the length check once it is running again."
  ],
  [
   "It is not read.",
   "Drop the old table?",
   "a) Only the length check  (recommended)",
   "The others stay on.",
   "b) Every new check",
   "Any of them can go.",
   "This one waits for you, with no deadline: it was flagged as possibly hard to undo."
  ]
 ],
 "goes": [
  "The factory will go ahead on these unless you say otherwise"
 ],
 "counts": [
  "Exact meaning",
  "Exact meaning",
  "What users will notice (1)",
  "Exact meaning",
  "Engineering choices (1)",
  "Exact meaning"
 ],
 "user": [
  [
   "Warnings are saved with the report."
  ],
  [
   "Which folder? src/checks."
  ]
 ],
 "openFolds": 0,
 "images": 0
}
drawn again, the fold is open: [
 true,
 true
]
the dispute form: [
 "You are answering: Are warnings saved?",
 "report.warnings"
]
settled: [
 "BL-001 Q3Are warnings saved?",
 "Answer: No, only in the log."
]
review cards: [
 [
  "BL-002 Export the history",
  "The factory suggests splitting this into 2 items",
  "Build the export first, then the email.",
  "The email needs a decision the export does not.",
  "BL-002 is closed and 2 new items take its place, with its priority and what it depends on.",
  "Accept: split into 2 items"
 ],
 [
  "BL-003 Shorten the guide",
  "The factory has looked at this item and waits for your go-ahead",
  "The summary.",
  "BL-003 goes on to be built the way you choose below.",
  "The factory merges it (suggested)",
  "You merge it",
  "Ask me questions first",
  "Accept"
 ]
]
```

Read in it: the hostile `<img` is text and `images` is 0; no part is open at first; the part that was opened is open after the page was drawn again (`true, true`: a new element, still open); the form that corrects an assumption shows its stored question and exact meaning; the first card is a split with its own Accept, the second offers the three ways to go on in everyday words. Look at both pictures: nothing overlaps and no line is cut.

- [ ] **Step 9: Commit.** One commit for all of it.

```bash
git add -- skills/new-product-backlog/templates/editor.html skills/new-product-backlog/scripts/factory_notify.py tests/editor_prompts.test.mjs tests/support.py tests/new_product_backlog_factory_cli_test.py tests/new_product_backlog_factory_notify_test.py tests/new_product_backlog_factory_tick_test.py
git commit -m "feat(factory): the tab's questions and review cards say what the factory suggests and what a click does" -m "- a question shows why it matters, what each choice leads to and why it waits; its exact
  meaning and the engineering choices are in closed parts that stay open over a redraw
- a review card shows the server's headline, reason and what Accept does; the page holds none
  of those sentences, and its own labels are in everyday words
- the deadline sentences change in the page and on Telegram together, and the tests run both
  on the same cases" -m "Co-Authored-By: YOUR MODEL NAME <noreply@anthropic.com>" -- skills/new-product-backlog/templates/editor.html skills/new-product-backlog/scripts/factory_notify.py tests/editor_prompts.test.mjs tests/support.py tests/new_product_backlog_factory_cli_test.py tests/new_product_backlog_factory_notify_test.py tests/new_product_backlog_factory_tick_test.py
```

### Task 13: The tab says every alert in the server's words

**Files:**

- Modify: `E` (`factoryHealth`; `fxParkedRows`; `fxMainText`; `fxMergeErrorText`; `fxNotNowLines`; their callers `fxHealthPanel`, `fxActionIds`, `fxNeedsYouPanel`; `fxParkedRowEl`)
- Test: `T/editor_prompts.test.mjs` (the sections on `factoryHealth`, `fxParkedRows`, `fxMainText`, `fxMergeErrorText`, `fxNotNowLines`)
- Test: `T/new_product_backlog_factory_cli_test.py` (new `AlertsTabTest`, before `HOSTILE_HOME`)

**Interfaces:**

- Consumes, from Task 8: `status["alerts"]`, a list of `{"kind", "key", "text", "item"}` with the kinds of `asks.ALERTS`; the key of a stage that is set aside is `not-now:<stage>`; `asks.standing(like)`, which reads `config`, `state`, `board` and the two stops. From Task 12: `support.run_tab(helpers, call, cases)`, `support.requires_node`.
- Produces: `factoryHealth(status, nowMs)` (the third parameter goes), `fxParkedRows(board, alerts)` whose rows have `text` in place of `reason`, `fxMainText(main, alerts)`, `fxMergeErrorText(alerts)`, `fxNotNowLines(notNow, alerts)`.

**Which sentence goes where, by its key.** The health line: `off`, `stopped`, `stopped-everywhere`, `hold:<kind>:<since>`, `commit:<since>`. The lines under it: `main-behind`, `merge:<since>`, `not-now:<stage>`. A stopped item's row: `parked:<id>:<stageSince>`, found by the entry's `item`.

**What this does and why.** A paused factory, a stopped item, a refused commit, trouble with pull requests, a stage that is set aside and a `main` that is behind are said in one sentence each, made in one place ("Settled while planning", items 14 to 16). The page keeps words only for what depends on its own clock (is the launcher running, how long ago) and for states of the moment.

**Each word the page adds, and the code that makes it true:**

| Words | True because |
|---|---|
| label "Paused" | `state.hold` is set, and a hold is what the governor raises to stop runs by itself |
| label "Changes are not saved to git" | `state.commitFailed` is set by `factory._commit` when git refused, and cleared by a clean commit |
| "Resume ends it for all of them." and "Resume ends both." | `factory resume` clears the project's stop and the machine's |
| "Not checked since ..." | the server marked the record `unchecked` (`factory._unchecked`); its `seen` is that time |
| "A stopped item still counts towards the number of items the factory takes on, until you send it back (with a note that says what to change) or remove it." | selection counts a parked item against `stages.select.limit` until it leaves |

**What must not change.** The order in which `factoryHealth` looks at the states, its `state` values (they pick the colour and whether Resume is shown), `fxHoldResumable`, `fxResumeNotice`, the line about commits that are not on the remote, Telegram's own lines, and what the buttons of a stopped item send.

- [ ] **Step 1: Write the failing tests of the page.**

In `tests/editor_prompts.test.mjs`:

Replace everything from the line

```js
/* ---------- factoryHealth: holds and the budget ---------- */
```

up to, and not including, the line

```js
/* ---------- fxHoldResumable: when the tab offers Resume for a hold ---------- */
```

with

```js
/* ---------- factoryHealth: holds and the budget ---------- */
const TICK = "2026-12-14T14:55:00Z";
const withHold = (kind, detail, extra) => fx({ state: Object.assign({ lastTick: TICK, run: null,
  hold: { kind: kind, since: TICK, detail: detail, until: null, nextProbeAt: "2026-12-14T15:30:00Z", tries: 1 } },
  extra || {}) });
for (const kind of ["login", "limit", "start", "service", "model", "api-billing", "overage", "connectors",
                    "unverified", "other"]) {
  const held = factoryHealth(Object.assign(withHold(kind, "x"), { alerts: sent("off-ish", "hold-" + kind, "commit") }), T);
  assert.equal(held.state, "hold");
  assert.equal(held.label, "Paused");
  assert.equal(held.detail, "Sent <b>hold-" + kind + "</b>.");      // the server's sentence, whole
}
// A hold outranks a failed tick and suppresses the login-check error; running outranks a hold.
assert.equal(factoryHealth(withHold("limit", "x", { lastOutcome: "error" }), T).state, "hold");
assert.equal(factoryHealth(withHold("limit", "x", { probe: { at: "x", ok: false, error: "no" } }), T).state, "hold");
assert.equal(factoryHealth(withHold("limit", "x", { run: runningNow }), T).state, "running");
assert.equal(factoryHealth(fx({ stopped: { by: "editor" }, state: withHold("limit", "x").state }), T).state, "stopped");
assert.equal(factoryHealth(fx({ state: Object.assign({}, withHold("limit", "x").state, { hold: null }) }), T).state, "idle");
```

Replace everything from the line

```js
/* ---------- fxMainText: local main in the health area ---------- */
```

up to, and not including, the line

```js
/* ---------- fxBlockedCard and the build-blocked review card ---------- */
```

with this and one empty line after it

```js
/* ---------- fxMainText: local main in the health area ---------- */
for (const none of [undefined, null, {}, "x", { sync: "off", behind: null, unpushed: null },
                    { sync: "merge", behind: null, unpushed: 0 }, { unpushed: -1 }, { unpushed: 1.5 },
                    { unpushed: "2" }]) {
  assert.deepEqual(fxMainText(none, sent("merge", "off")), [], JSON.stringify(none));
}
const TWO = "2 local commits are not on the remote: a build does not include them.";
assert.deepEqual(fxMainText({ sync: "merge", unpushed: 2 }, []), [TWO]);
assert.deepEqual(fxMainText({ sync: "merge", unpushed: 1 }, undefined),
  ["1 local commit is not on the remote: a build does not include it."]);
assert.deepEqual(fxMainText({ sync: "merge", unpushed: 2 }, sent("main-behind")), ["Sent <b>main-behind</b>.", TWO]);
assert.deepEqual(fxMainText(null, sent("main-behind")), ["Sent <b>main-behind</b>."]);

/* ---------- fxMergeErrorText: what stops the work on pull requests ---------- */
assert.equal(fxMergeErrorText(sent("off", "merge")), "Sent <b>merge</b>.");
for (const none of [undefined, null, {}, "x", [], sent("commit"), [null, 7, { kind: "merge", text: 7 }]]) {
  assert.equal(fxMergeErrorText(none), null, JSON.stringify(none));
}
```

Replace everything from the line

```js
/* ---------- fxNotNowLines: the stages set aside ---------- */
```

up to, and not including, the line

```js
/* ---------- fxEventText: the execution stages' events ---------- */
```

with this and one empty line after it

```js
/* ---------- fxNotNowLines: the stages set aside ---------- */
const aside = (over) => Object.assign({ check: "sandbox", detail: "sandbox-exec is missing.",
  since: "2026-12-20T10:00:00Z", seen: "2026-12-21T10:00:00Z", item: "BL-001", unchecked: false }, over || {});
const setAside = (...stages) => stages.map((s) => ({ kind: "not-now", key: "not-now:" + s,
  text: "Sent for " + s + ".", item: null }));
assert.deepEqual(fxNotNowLines({ build: aside(), verify: aside() }, sent("merge").concat(setAside("build", "verify"))),
  ["Sent for build.", "Sent for verify."]);
// A reason nothing has looked at for a while says so: the sentence may be out of date.
assert.deepEqual(fxNotNowLines({ build: aside({ unchecked: true }) }, setAside("build")),
  ["Sent for build. Not checked since 2026-12-21T10:00:00Z."]);
assert.deepEqual(fxNotNowLines({ build: aside({ unchecked: true, seen: undefined }) }, setAside("build")),
  ["Sent for build. Not checked since 2026-12-20T10:00:00Z."]);
assert.deepEqual(fxNotNowLines({ build: aside({ unchecked: true, seen: 7, since: null }) }, setAside("build")),
  ["Sent for build. Not checked for a while."]);
for (const records of [undefined, null, "x", {}, { build: null }]) {
  assert.deepEqual(fxNotNowLines(records, setAside("build")), ["Sent for build."], JSON.stringify(records));
}
for (const none of [undefined, null, {}, [], "x", [null, 7, { kind: "not-now", text: 7 }]]) {
  assert.deepEqual(fxNotNowLines({ build: aside() }, none), [], JSON.stringify(none));
}
```

Replace

```js
const never = { lastTick: null, run: null };
```

with

```js
const never = { lastTick: null, run: null };
// What the server sends for the standing states (factory_asks.standing). Not its real
// sentences: AlertsTabTest runs those through the page. Any text must come through whole.
const sent = (...kinds) => kinds.map((k) => ({ kind: k, key: k, text: "Sent <b>" + k + "</b>.", item: null }));
```

Replace

```js
assert.match(factoryHealth(fx({ stopped: { by: "editor", at: null } }), T).detail, /editor/);
assert.doesNotMatch(factoryHealth(fx({ stopped: { by: "editor", at: null } }), T).detail, /every factory/);
// The machine's stop (Telegram's /stop) says it holds every factory, and that Resume ends it for all.
const everywhere = factoryHealth(fx({ stopped: { by: "telegram", at: null, everywhere: true } }), T);
assert.equal(everywhere.state, "stopped");
assert.equal(everywhere.detail, "Stopped by telegram. The stop applies to every factory on this " +
  "computer. Nothing runs until you resume, and Resume ends it for all of them.");
// The project's own stop hides the machine's in status.stopped: stoppedEverywhere names it.
const both = factoryHealth(fx({ stopped: { by: "cli", at: null },
  stoppedEverywhere: { by: "telegram", at: null } }), T);
assert.equal(both.state, "stopped");
assert.equal(both.detail, "Stopped by cli. Nothing runs until you resume. Every factory on this " +
  "computer is stopped too (by telegram). Resume ends both.");
// The same everywhere it can be: switched off, and not ticking.
assert.match(factoryHealth(fx({ config: { enabled: false, tickMinutes: 10 }, stopped: { by: "cli" },
  stoppedEverywhere: { by: "telegram" } }), T).detail,
  / Every factory on this computer is stopped too \(by telegram\)\. Resume ends both\.$/);
assert.match(factoryHealth(fx({ state: never, stopped: { by: "cli" },
  stoppedEverywhere: { by: "telegram" } }), T).detail, /stopped too \(by telegram\)\. Resume ends both\.$/);
// Only the machine's stop, while switched off: it is said, without "both".
assert.match(factoryHealth(fx({ config: { enabled: false, tickMinutes: 10 },
  stopped: { by: "telegram", everywhere: true }, stoppedEverywhere: { by: "telegram" } }), T).detail,
  / Every factory on this computer is stopped \(by telegram\)\. Resume ends it for all of them\.$/);
// Stopped by the machine alone: said once.
assert.equal(factoryHealth(fx({ stopped: { by: "telegram", at: null, everywhere: true },
  stoppedEverywhere: { by: "telegram", at: null } }), T).detail, everywhere.detail);
// No machine stop (null, or an older server that sends none): nothing more.
assert.equal(factoryHealth(fx({ stopped: { by: "cli" }, stoppedEverywhere: null }), T).detail,
  "Stopped by cli. Nothing runs until you resume.");
```

with

```js
assert.equal(factoryHealth(fx({ stopped: { by: "editor", at: null }, alerts: sent("stopped") }), T).detail,
  "Sent <b>stopped</b>.");
// The machine's stop (Telegram's /stop): the server's sentence, and that Resume ends it for all.
const machineStop = { by: "telegram", at: null };
const everywhere = factoryHealth(fx({ stopped: { by: "telegram", at: null, everywhere: true },
  stoppedEverywhere: machineStop, alerts: sent("stopped-everywhere") }), T);
assert.equal(everywhere.state, "stopped");
assert.equal(everywhere.detail, "Sent <b>stopped-everywhere</b>. Resume ends it for all of them.");
// The project's own stop hides the machine's in status.stopped: stoppedEverywhere names it.
const both = factoryHealth(fx({ stopped: { by: "cli", at: null }, stoppedEverywhere: machineStop,
  alerts: sent("stopped") }), T);
assert.equal(both.state, "stopped");
assert.equal(both.detail, "Sent <b>stopped</b>. Every factory on this computer is stopped too " +
  "(by telegram). Resume ends both.");
// The same everywhere it can be: switched off, and not ticking.
const offConfig = { enabled: false, tickMinutes: 10 };
assert.equal(factoryHealth(fx({ config: offConfig, stopped: { by: "cli" }, stoppedEverywhere: machineStop,
  alerts: sent("off", "stopped") }), T).detail, "Sent <b>off</b>. The launcher is ticking. Every factory " +
  "on this computer is stopped too (by telegram). Resume ends both.");
assert.match(factoryHealth(fx({ state: never, stopped: { by: "cli" },
  stoppedEverywhere: machineStop, alerts: sent("stopped") }), T).detail, /stopped too \(by telegram\)\. Resume ends both\.$/);
// Only the machine's stop, while switched off: it is said, without "both".
assert.equal(factoryHealth(fx({ config: offConfig, stopped: { by: "telegram", everywhere: true },
  stoppedEverywhere: machineStop, alerts: sent("off", "stopped-everywhere") }), T).detail,
  "Sent <b>off</b>. The launcher is ticking. Sent <b>stopped-everywhere</b>. Resume ends it for all of them.");
// Switched off and not ticking: both are said, the page's own words for its clock.
assert.equal(factoryHealth(fx({ config: offConfig, state: never, alerts: sent("off") }), T).detail,
  "Sent <b>off</b>. The launcher is not running here either. Install the launchd job before you switch on.");
// No machine stop (null, or none sent): nothing more.
assert.equal(factoryHealth(fx({ stopped: { by: "cli" }, stoppedEverywhere: null, alerts: sent("stopped") }), T)
  .detail, "Sent <b>stopped</b>.");
// Alerts of a wrong shape never throw, and are not shown.
for (const alerts of [undefined, null, "x", [null, 7, {}, { kind: 7, text: "t" }, { kind: "stopped", text: 7 }]]) {
  assert.equal(factoryHealth(fx({ stopped: { by: "cli" }, alerts: alerts }), T).detail, "", String(alerts));
}
```

Replace

```js
const h3 = factoryHealth(fx({ state: refusedCommit }), T);
assert.equal(h3.state, "error");
assert.equal(h3.label, "The launcher could not commit");
assert.match(h3.detail, /lint: refused/);
assert.match(h3.detail, /2026-12-14T14:50:00Z/);
assert.match(h3.detail, /uncommitted/);
```

with

```js
const h3 = factoryHealth(fx({ state: refusedCommit, alerts: sent("commit") }), T);
assert.equal(h3.state, "error");
assert.equal(h3.label, "Changes are not saved to git");
assert.equal(h3.detail, "Sent <b>commit</b>.");
```

Replace

```js
  blackout: { active: true, until: "u", next: null } }), T).label, "The launcher could not commit");
```

with

```js
  blackout: { active: true, until: "u", next: null } }), T).label, "Changes are not saved to git");
```

Replace

```js
/* ---------- factoryHealth: a hold raised by a job's run ---------- */
// A job (no item, a stage that is not an item's) raised it: Resume alone only
// retries, so the exit is switching the job off, as factory.hold_summary says.
// The item stages come from the tab's one list, FX_STAGES, which must be core.FACTORY_STAGES.
```

with

```js
/* ---------- the stage list ---------- */
// The tab's one list, FX_STAGES, must be core.FACTORY_STAGES.
```

Replace

```js
// No second copy of the list in the script: a pure helper is given it.
assert.equal(scriptSource.split('"groom", "triage", "questions"').length - 1, 1,
  "the stage list is written more than once in editor.html");
const holdWith = (model, stage, item, probeOn) => {
  const status = withHold("login", "the login was refused (HTTP 403)");
  status.state.hold.model = model;
  status.state.hold.item = item === undefined ? null : item;
  status.state.hold.stage = stage;
  if (probeOn === false) status.config = { enabled: true, tickMinutes: 10, probe: { enabled: false } };
  return status;
};
const jobHold = (model, stage, item, probeOn) =>
  factoryHealth(holdWith(model, stage, item, probeOn), T, FX_STAGES).detail;
assert.equal(jobHold("opus", "prioritize"),
  "Unattended runs cannot log in: the login was refused (HTTP 403). It was raised by the " +
  "prioritize job on model opus. The factory checks again at 2026-12-14T15:30:00Z. To end it, " +
  "switch the prioritize job off (stages.prioritize.mode \"off\" in factory/config.json) or " +
  "change its model, then press Resume.");
assert.equal(jobHold("opus", "prioritize", null, false),
  "Unattended runs cannot log in: the login was refused (HTTP 403). It was raised by the " +
  "prioritize job on model opus. An item run will test it after 2026-12-14T15:30:00Z. To end it, " +
  "switch the prioritize job off (stages.prioritize.mode \"off\" in factory/config.json) or " +
  "change its model, then press Resume.");
// The probe, or an item's stage with no item (a hand edit), is no job: Resume ends it.
for (const stage of ["probe", "groom", "build", "", null]) {
  assert.equal(jobHold("opus", stage),
    "Unattended runs cannot log in: the login was refused (HTTP 403). It was raised on model opus. " +
    "The factory checks again at 2026-12-14T15:30:00Z. Press Resume to end it.", String(stage));
}
// No known model: no job is named, as hold_summary does.
assert.equal(jobHold("--no-such-flag", "prioritize"),
  "Unattended runs cannot log in: the login was refused (HTTP 403). The factory checks again at 2026-12-14T15:30:00Z.");
// An item run still wins over the stage name.
assert.match(jobHold("opus", "groom", "BL-007"), /It was raised by BL-007 at groom on model opus\./);
// The stage list is the caller's: a stage in it is no job, and with no list no job is named.
const notAJob = "Unattended runs cannot log in: the login was refused (HTTP 403). It was raised on model opus. " +
  "The factory checks again at 2026-12-14T15:30:00Z. Press Resume to end it.";
assert.equal(factoryHealth(holdWith("opus", "prioritize"), T, ["prioritize"]).detail, notAJob);
assert.equal(factoryHealth(holdWith("opus", "prioritize"), T).detail, notAJob);
```

with

```js
// No second copy of the list in the script.
assert.equal(scriptSource.split('"groom", "triage", "questions"').length - 1, 1,
  "the stage list is written more than once in editor.html");
```

Replace

```js
assert.deepEqual(fxParkedRows({ parked: [
  { id: "BL-007", name: "Weekly digest", stageSince: "2026-12-12T10:00:00Z", parkedFrom: "groom",
    parkedReason: "groom failed 2 times: evidence[0].ref: src/x.py does not exist" },
  { id: "BL-008", name: "No reason", stageSince: "2026-12-13T10:00:00Z" }] }), [
  { id: "BL-007", name: "Weekly digest", since: "2026-12-12T10:00:00Z", from: "groom",
    reason: "groom failed 2 times: evidence[0].ref: src/x.py does not exist" },
  { id: "BL-008", name: "No reason", since: "2026-12-13T10:00:00Z", from: null, reason: "parked" }]);
for (const none of [undefined, null, {}, { parked: "x" }, { parked: [null] }]) {
  assert.deepEqual(fxParkedRows(none), [], JSON.stringify(none));
}
assert.deepEqual(fxParkedRows(oldStatus.board), [
  { id: "BL-003", name: "Parked", since: "t", from: null, reason: "x" }]);
```

with

```js
const parkedBoard = { parked: [
  { id: "BL-007", name: "Weekly digest", stageSince: "2026-12-12T10:00:00Z", parkedFrom: "groom",
    parkedReason: "groom failed 2 times: evidence[0].ref: src/x.py does not exist" },
  { id: "BL-008", name: "No reason", stageSince: "2026-12-13T10:00:00Z" }] };
assert.deepEqual(fxParkedRows(parkedBoard, [
  { kind: "parked", key: "k", text: "Sent for 7 " + IMG, item: "BL-007" },
  { kind: "parked-other", key: "k", text: "Sent for 8.", item: "BL-008" },
  { kind: "not-now", key: "not-now:build", text: "Not a parked one.", item: "BL-007" }]), [
  { id: "BL-007", name: "Weekly digest", since: "2026-12-12T10:00:00Z", from: "groom", text: "Sent for 7 " + IMG },
  { id: "BL-008", name: "No reason", since: "2026-12-13T10:00:00Z", from: null, text: "Sent for 8." }]);
// Without its sentence a row is still there, with the stored reason.
for (const alerts of [undefined, null, "x", [null, 7, { kind: "parked", item: "BL-007", text: 7 }]]) {
  assert.deepEqual(fxParkedRows(parkedBoard, alerts).map((r) => r.text),
    ["groom failed 2 times: evidence[0].ref: src/x.py does not exist", "parked"]);
}
for (const none of [undefined, null, {}, { parked: "x" }, { parked: [null] }]) {
  assert.deepEqual(fxParkedRows(none, []), [], JSON.stringify(none));
}
assert.deepEqual(fxParkedRows(oldStatus.board), [
  { id: "BL-003", name: "Parked", since: "t", from: null, text: "x" }]);
```

- [ ] **Step 2: Write the failing test that runs the page on real statuses.**

In `tests/new_product_backlog_factory_cli_test.py`:

Replace

```python

HOSTILE_HOME = "/Users/somebody/secret/plans"
```

with

```python

class AlertsTabTest(_Rows):
    """What a standing state means is written once, in factory_asks: the
    health panel, the parked rows and the lines beside them show the
    sentence factory.status sends, for each kind of alert."""

    HELPERS = ["factoryHealth", "fxParkedRows", "fxNotNowLines", "fxMergeErrorText", "fxMainText"]
    CALL = ("{health: factoryHealth(c, Date.parse(c.now)), parked: fxParkedRows(c.board, c.alerts), "
            "notNow: fxNotNowLines(c.notNow, c.alerts), merge: fxMergeErrorText(c.alerts), "
            "main: fxMainText(c.main, c.alerts)}")
    NOW = "2026-12-24T10:00:00Z"

    def status(self, state=None, **over):
        """A status of a switched-on factory that ticked just now, its
        alerts as factory.status adds them."""
        cfg = json.loads(json.dumps(factory_store.DEFAULT_CONFIG))
        cfg["enabled"] = True
        out = {"now": self.NOW, "config": cfg, "stopped": None, "stoppedEverywhere": None, "board": {},
               "blackout": {"active": False, "until": None, "next": None}, "main": None,
               "state": dict({"lastTick": self.NOW, "run": None}, **(state or {}))}
        out["notNow"] = out["state"].get("notNow", {})
        out.update(over)
        if out["config"] is None:
            out["config"] = dict(cfg, enabled=False)
        out["alerts"] = factory_asks.standing(out)
        return out

    def hold(self, kind, **over):
        return {"hold": dict({"kind": kind, "since": self.NOW, "detail": "the reason", "until": None,
                              "nextProbeAt": "2026-12-24T10:30:00Z", "tries": 1, "model": None,
                              "item": None, "stage": None}, **over)}

    def cases(self):
        """(the alert's kind, the status, where the page shows it)."""
        board = {"parked": [
            {"id": "BL-007", "name": "Digest", "stageSince": self.NOW, "parkedFrom": "build",
             "parkedReason": "build failed 3 times: the tests fail"},
            {"id": "BL-008", "name": "Guide", "stageSince": self.NOW, "parkedReason": "it needs a person"}]}
        aside = {"check": "workspace", "detail": "the disk is full", "since": self.NOW, "seen": self.NOW,
                 "item": "BL-001", "unchecked": False}
        stop = {"by": "telegram", "at": None, "everywhere": True}
        cases = [("hold-" + kind, self.status(self.hold(kind)), "health") for kind in (
            "login", "limit", "start", "service", "api-billing", "overage", "connectors", "unverified")]
        return cases + [
            ("hold-model", self.status(self.hold("model", model="opus-9", item="BL-007", stage="build")),
             "health"),
            ("hold-other", self.status(self.hold("something-new")), "health"),
            ("off", self.status(config=None), "health"),
            ("stopped", self.status(stopped={"by": "editor", "at": None}), "health"),
            ("stopped-everywhere", self.status(stopped=stop, stoppedEverywhere=stop), "health"),
            ("commit", self.status({"commitFailed": {"at": self.NOW, "since": self.NOW,
                                                     "reason": "a hook refused it"}}), "health"),
            ("merge", self.status({"mergeError": {"reason": "HTTP 502", "since": self.NOW}}), "merge"),
            ("main-behind", self.status({"mainBehind": {"by": 3, "since": self.NOW,
                                                        "reason": "a file is staged"}}), "main"),
            ("not-now", self.status({"notNow": {
                "build": aside, "verify": dict(aside, detail="no sandbox")}}), "notNow"),
            ("parked", self.status(board=board), "parked"),
            ("parked-other", self.status(board=board), "parked")]

    @requires_node
    def test_each_standing_state_is_said_in_the_servers_words(self):
        cases = self.cases()
        self.assertEqual({kind for kind, _, _ in cases}, set(factory_asks.ALERTS))
        shown = run_tab(self.HELPERS, self.CALL, [status for _, status, _ in cases])
        for (kind, status, where), page in zip(cases, shown):
            with self.subTest(kind=kind):
                texts = [a["text"] for a in status["alerts"] if a["kind"] == kind]
                self.assertTrue(texts)
                got = page[where]
                if where == "health":
                    # A stop and a switch-off are followed by what the page's own clock
                    # and its Resume button add; every other state is the sentence alone.
                    said = got["detail"]
                    if kind in ("off", "stopped-everywhere"):
                        said = said[:len(texts[0])]
                    self.assertEqual([said], texts)
                elif where == "merge":
                    self.assertEqual([got], texts)
                elif where == "parked":
                    self.assertLessEqual(set(texts), {row["text"] for row in got})
                else:
                    self.assertEqual(got, texts)

    @requires_node
    def test_the_status_of_a_real_project_reaches_the_page_in_the_same_words(self):
        """factory.status itself, with an item that stopped and the factory
        switched off: the list it sends is the one the page reads."""
        data = core.load(self.path)
        item = core.add_item(data, name="Digest", description="A weekly digest.")
        core.set_factory(data, item["id"], {
            "stage": "parked", "stageSince": self.NOW, "attempts": {"build": 3}, "parkedFrom": "build",
            "parkedReason": "build failed 3 times: the tests fail"})
        core.save(self.path, data)
        with mock.patch.dict(os.environ, self.env):
            status = json.loads(json.dumps(factory.status(self.path)))
        page = run_tab(self.HELPERS, self.CALL, [status])[0]
        said = {a["kind"]: a["text"] for a in status["alerts"]}
        self.assertEqual(set(said), {"off", "parked"})
        self.assertEqual([row["text"] for row in page["parked"]], [said["parked"]])
        self.assertTrue(page["health"]["detail"].startswith(said["off"]))

    def test_the_page_holds_none_of_the_sentences(self):
        html = re.sub(r'"\s*\+\s*"', "", EDITOR.read_text(encoding="utf-8"))
        looked = 0
        for kind, sentence in factory_asks.ALERTS.items():
            for piece in re.split(r"\{[a-z]+\}", sentence):
                if len(piece.strip()) < 24:
                    continue
                looked += 1
                self.assertNotIn(piece.strip(), html, kind)
        self.assertGreaterEqual(looked, len(factory_asks.ALERTS))


HOSTILE_HOME = "/Users/somebody/secret/plans"
```

- [ ] **Step 3: Run them and see them fail.**

```bash
node tests/editor_prompts.test.mjs
python3 -m unittest discover -s tests -p "new_product_backlog_factory_cli_test.py" -k AlertsTabTest
```

Expected: the first stops at `'Stopped by editor. Nothing runs until you resume.'` where `'Sent <b>stopped</b>.'` is looked for; the second fails for each kind with the page's old sentence beside the server's, and with `KeyError: 'text'` for the two kinds of a stopped item.

- [ ] **Step 4: The page.** The first block replaces two helpers whole.

In `skills/new-product-backlog/templates/editor.html`:

Replace everything from the line

```js
// <fxMainText>
```

up to, and not including, the line

```js
// </fxMergeErrorText>
```

with

```js
// <fxMainText>
/* Local main in the health area: the server's sentence while main is behind
   (status.alerts, kind main-behind), and, from status.main, a line while
   local commits outside the backlog folder are not on the remote. */
function fxMainText(main, alerts) {
  const lines = (Array.isArray(alerts) ? alerts : []).filter(function (a) {
    return a && typeof a === "object" && a.kind === "main-behind" && typeof a.text === "string";
  }).map(function (a) { return a.text; });
  const u = main && typeof main === "object" ? main.unpushed : null;
  if (u === 1) lines.push("1 local commit is not on the remote: a build does not include it.");
  else if (typeof u === "number" && Math.floor(u) === u && u > 1) {
    lines.push(u + " local commits are not on the remote: a build does not include them.");
  }
  return lines;
}
// </fxMainText>

// <fxMergeErrorText>
/* What stops the factory's work on pull requests: the server's sentence
   (status.alerts, kind merge). null when nothing does. */
function fxMergeErrorText(alerts) {
  const found = (Array.isArray(alerts) ? alerts : []).filter(function (a) {
    return a && typeof a === "object" && a.kind === "merge" && typeof a.text === "string";
  })[0];
  return found ? found.text : null;
}
```

Replace

```js
/* itemStages is the list of an item's stages (the tab's FX_STAGES). Without it
   no hold is put down to a job. */
function factoryHealth(status, nowMs, itemStages) {
  const cfg = status.config || {};
  const st = status.state || {};
  const run = st.run || null;
```

with

```js
/* The Factory tab's verdict: a state, its label and what it means. What a
   standing state means and how it ends is the server's sentence
   (status.alerts, factory_asks.standing), the same one the command line,
   doctor and Telegram say. The page keeps words only for what depends on its
   own clock (is the launcher running) and for states of the moment. */
function factoryHealth(status, nowMs) {
  const cfg = status.config || {};
  const st = status.state || {};
  const run = st.run || null;
  // The sentence of the first alert whose kind the test accepts, "" without one.
  const said = function (test) {
    const found = (Array.isArray(status.alerts) ? status.alerts : []).filter(function (a) {
      return a && typeof a === "object" && typeof a.kind === "string" && typeof a.text === "string" && test(a.kind);
    })[0];
    return found ? found.text : "";
  };
  const only = function (kind) { return said(function (k) { return k === kind; }); };
```

Replace

```js
    : " Every factory on this computer is stopped (by " + (machine.by || "a stop file") + "). Resume ends it for all of them.";
  if (!cfg.enabled) {
    return { state: "off", label: "Switched off", detail: (stale
      ? "The launcher is not running here either. Install the launchd job before you switch on."
      : "The launcher is ticking. It will start work when you switch the factory on.") + machineText };
```

with

```js
    : " " + only("stopped-everywhere") + " Resume ends it for all of them.";
  if (!cfg.enabled) {
    return { state: "off", label: "Switched off", detail: only("off") + (stale
      ? " The launcher is not running here either. Install the launchd job before you switch on."
      : " The launcher is ticking.") + machineText };
```

Replace

```js
    // The machine's stop (Telegram's /stop) holds every factory on this computer.
    if (status.stopped.everywhere === true) {
      return { state: "stopped", label: "Stopped",
        detail: "Stopped by " + (status.stopped.by || "a stop file") + ". The stop applies to every factory on this computer. Nothing runs until you resume, and Resume ends it for all of them." };
    }
    return { state: "stopped", label: "Stopped",
      detail: "Stopped by " + (status.stopped.by || "a stop file") + ". Nothing runs until you resume." + machineText };
```

with

```js
    return { state: "stopped", label: "Stopped",
      detail: ((ownStop ? only("stopped") : "") + machineText).trim() };
```

Replace

```js
    const hold = st.hold;
    const probeOn = !(cfg.probe && cfg.probe.enabled === false);
    const again = probeOn
      ? " The factory checks again at " + hold.nextProbeAt + "."
      : " An item run will test it after " + hold.nextProbeAt + ".";
    const why = hold.detail || "";
    // A hold raised on a model (one naming a known family) may never answer
    // its probe there: Resume ends it.
    const model = typeof hold.model === "string" && hold.model.trim() &&
      /fable|opus|sonnet|haiku/.test(hold.model.toLowerCase()) ? hold.model : null;
    // Raised by an item run, Resume alone only retries: the same item raises it
    // again if its model never answers, so name the item and the real exit.
    const item = model && typeof hold.item === "string" && hold.item ? hold.item : null;
    // Raised by a job's run (no item, a stage that is neither the probe nor an
    // item's stage): Resume alone only retries too, so the exit is the job's.
    const job = model && !item && (hold.item === null || hold.item === undefined) &&
      Array.isArray(itemStages) && typeof hold.stage === "string" && hold.stage &&
      hold.stage !== "probe" && itemStages.indexOf(hold.stage) < 0 ? hold.stage : null;
    const on = item
      ? " It was raised by " + item + " at " + hold.stage + " on model " + model + "."
      : job ? " It was raised by the " + job + " job on model " + model + "."
      : model ? " It was raised on model " + model + "." : "";
    const ends = item
      ? " To end it, take " + item + " out of the factory or change the model its stage uses, then press Resume."
      : job ? " To end it, switch the " + job + " job off (stages." + job + ".mode \"off\" in " +
        "factory/config.json) or change its model, then press Resume."
      : model ? " Press Resume to end it." : "";
    let text;
    if (hold.kind === "limit") text = "The plan's usage limit was reached." + on + again + ends;
    else if (hold.kind === "login") text = "Unattended runs cannot log in: " + why + "." + on + again + ends;
    else if (hold.kind === "start") text = "A run could not be started: " + why + "." + on + again + ends;
    else if (hold.kind === "service") text = "The service is failing: " + why + "." + on + again + ends;
    else if (hold.kind === "model") {
      // A model that does not exist: the stage's (or the probe's) model is fixed in the settings.
      const where = typeof hold.stage === "string" && hold.stage
        ? "the model of the " + hold.stage + " stage" : "the probe's model";
      text = why.charAt(0).toUpperCase() + why.slice(1) + ". Fix " + where + " in the settings, then press Resume.";
    }
    else text = why.charAt(0).toUpperCase() + why.slice(1) + ". Nothing runs until you fix it and press Resume.";
    return { state: "hold", label: "On hold", detail: text };
```

with

```js
    return { state: "hold", label: "Paused", detail: said(function (k) { return k.indexOf("hold-") === 0; }) };
```

Replace

```js
    return { state: "error", label: "The launcher could not commit",
      detail: "Git refused its last commit at " + st.commitFailed.at + ": " + st.commitFailed.reason +
        ". The backlog's changes stay uncommitted until a commit succeeds. Check the project's git hooks and commit signing under launchd." };
```

with

```js
    return { state: "error", label: "Changes are not saved to git", detail: only("commit") };
```

Replace

```js
/* Items parked after failing a stage maxAttempts times. since is what their
   Send back and Remove name (the board entry's stageSince); from is the stage
   they failed at. A board without them gives []. */
function fxParkedRows(board) {
```

with

```js
/* Items that stopped after failing a stage maxAttempts times. since is what
   their Send back and Remove name (the board entry's stageSince); from is the
   stage they failed at. text is the server's sentence for the item
   (status.alerts, kind parked or parked-other), else the stored reason. A
   board without them gives []. */
function fxParkedRows(board, alerts) {
  const said = {};
  (Array.isArray(alerts) ? alerts : []).forEach(function (a) {
    if (a && typeof a === "object" && (a.kind === "parked" || a.kind === "parked-other") &&
        typeof a.text === "string") said[a.item] = a.text;
  });
```

Replace

```js
    rows.push({ id: it.id, name: it.name, since: it.stageSince,
      from: typeof it.parkedFrom === "string" && it.parkedFrom ? it.parkedFrom : null,
      reason: typeof it.parkedReason === "string" && it.parkedReason ? it.parkedReason : "parked" });
```

with

```js
    const reason = typeof it.parkedReason === "string" && it.parkedReason ? it.parkedReason : "parked";
    rows.push({ id: it.id, name: it.name, since: it.stageSince,
      from: typeof it.parkedFrom === "string" && it.parkedFrom ? it.parkedFrom : null,
      text: Object.prototype.hasOwnProperty.call(said, it.id) ? said[it.id] : reason });
```

Replace

```js
/* The stages set aside ("not now"), from status.notNow ({stage: {check,
   detail, since, seen, item, unchecked}}), one line each by stage name.
   unchecked (the server's judgement) adds when the reason was last seen. */
function fxNotNowLines(notNow) {
  if (!notNow || typeof notNow !== "object" || Array.isArray(notNow)) return [];
  const text = function (v) { return typeof v === "string" ? v.trim().replace(/[.]+$/, "") : ""; };
  return Object.keys(notNow).sort().filter(function (stage) {
    const r = notNow[stage];
    return !!r && typeof r === "object" && !Array.isArray(r);
  }).map(function (stage) {
    const r = notNow[stage];
    const since = typeof r.since === "string" && r.since ? r.since : null;
    const seen = typeof r.seen === "string" && r.seen ? r.seen : since;
    return "Not now: " + stage + " is set aside (" + text(r.check) + "): " + text(r.detail) +
      (since ? ", since " + since + (r.unchecked === true ? "; not checked since " + seen : "") : "") + ".";
```

with

```js
/* What is not being started for now: the server's sentences (status.alerts,
   kind not-now, key "not-now:<stage>"), in the order they are sent. notNow is
   status.notNow: a record the server marks unchecked has not been looked at
   for a while, so its sentence may be out of date and the line says since
   when. */
function fxNotNowLines(notNow, alerts) {
  const records = notNow && typeof notNow === "object" ? notNow : {};
  return (Array.isArray(alerts) ? alerts : []).filter(function (a) {
    return a && typeof a === "object" && a.kind === "not-now" && typeof a.text === "string";
  }).map(function (a) {
    const r = records[String(a.key).slice("not-now:".length)];
    if (!r || typeof r !== "object" || r.unchecked !== true) return a.text;
    const seen = [r.seen, r.since].filter(function (v) { return typeof v === "string" && v; })[0];
    return a.text + (seen ? " Not checked since " + seen + "." : " Not checked for a while.");
```

Replace

```js
  const health = factoryHealth(fx, Date.now(), FX_STAGES);
```

with

```js
  const health = factoryHealth(fx, Date.now());
```

Replace

```js
  fxMainText(fx.main).forEach(function (t) {
    lines.push(h("div", { class: "fx-detail fx-tone-warn fx-main" }, t + "."));
  });
  const mergeError = fxMergeErrorText(fx.mergeError);
  if (mergeError) lines.push(h("div", { class: "fx-detail fx-tone-warn", id: "fx-merge-error" }, mergeError));
  fxNotNowLines(fx.notNow).forEach(function (t) {
```

with

```js
  fxMainText(fx.main, fx.alerts).forEach(function (t) {
    lines.push(h("div", { class: "fx-detail fx-tone-warn fx-main" }, t));
  });
  const mergeError = fxMergeErrorText(fx.alerts);
  if (mergeError) lines.push(h("div", { class: "fx-detail fx-tone-warn", id: "fx-merge-error" }, mergeError));
  fxNotNowLines(fx.notNow, fx.alerts).forEach(function (t) {
```

Replace

```js
  fxParkedRows(fx.board).forEach(function (r) { ids.push(String(r.id)); });
```

with

```js
  fxParkedRows(fx.board, fx.alerts).forEach(function (r) { ids.push(String(r.id)); });
```

Replace

```js
    row.name + ": " + row.reason,
```

with

```js
    h("span", { class: "fx-pre" }, row.name),
    h("div", { class: "fx-detail fx-pre fx-parked-text" }, row.text),
```

Replace

```js
  const parked = fxParkedRows(board);
```

with

```js
  const parked = fxParkedRows(board, fx.alerts);
```

Replace

```js
    if (pulls.length || cards.length || stale.length) body.push(h("div", { class: "fx-subhead" }, "Parked"));
    body.push(h("div", { class: "fx-detail" }, "A parked item keeps its place against the " +
      "selection limit until you send it back to groom (with a note for the next groom) or remove it."));
```

with

```js
    if (pulls.length || cards.length || stale.length) body.push(h("div", { class: "fx-subhead" }, "Stopped"));
    body.push(h("div", { class: "fx-detail" }, "A stopped item still counts towards the number of " +
      "items the factory takes on, until you send it back (with a note that says what to change) or remove it."));
```

- [ ] **Step 5: Run the tests and see them pass.**

```bash
node tests/editor_filters.test.mjs
node tests/editor_prompts.test.mjs
python3 -m unittest discover -s tests -p "new_product_backlog_factory_cli_test.py"
grep -n "On hold\|could not commit\|merge step failed\|Not now: \|main is behind\"\|FX_STAGES)" skills/new-product-backlog/templates/editor.html
```

Expected: `all assertions passed` twice, `OK` (the writer saw 200 tests), and from the `grep` no line that calls `factoryHealth` or shows one of the old texts.

- [ ] **Step 6: Look at the page in headless Chrome,** as in Task 12, on the same ports:

```bash
T=$(mktemp -d)
mkdir -p "$T/home" "$T/tmp"
export BACKLOG_FACTORY_NO_REAL_RUNS=1
export BACKLOG_FACTORY_MACHINE_DIR="$T/machine"
export BACKLOG_FACTORY_WORK_DIR="$T/work"
export BACKLOG_FACTORY_TMP_DIR="$T/tmp"
F="$T/proj/docs/backlog/product-backlog.json"
CLI=skills/new-product-backlog/scripts/backlog.py
python3 "$CLI" add "$F" --name "Weekly digest"
python3 - "$F" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, "skills/new-product-backlog/scripts")
import core
import factory_store as store
path = Path(sys.argv[1])
data = core.load(path)
now = store.iso(store.now_utc())
core.set_factory(data, "BL-001", {
    "stage": "parked", "stageSince": now, "attempts": {"build": 3}, "parkedFrom": "build",
    "parkedReason": "build failed 3 times: the tests fail <img src=x onerror=alert(1)>"})
core.save(path, data)
cfg = store.load_config(path)
cfg["enabled"] = True           # nothing ticks here: only the page is served
store.save_config(path, cfg)
state = store.load_state(path)
state.update(lastTick=now, hold={
    "kind": "overage", "since": now, "detail": "the run used extra usage", "until": None,
    "nextProbeAt": None, "tries": 1, "model": None, "item": None, "stage": None},
    mergeError={"reason": "HTTP 502", "since": now},
    notNow={"build": {"check": "workspace", "detail": "the disk is full", "since": now, "seen": now,
                      "item": "BL-001"}})
store.save_state(path, state)
print("state written")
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
const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));
const until = async (expression) => {
  for (let i = 0; i < 50 && !(await page(expression)); i += 1) await wait(200);
};
await until(`document.querySelectorAll("#fx-parked .fx-parked").length === 1`);
const texts = (query) => page(`[...document.querySelectorAll("${query}")].map(function (n) { return n.textContent; })`);
for (const query of ["#fx-health", ".fx-state + .fx-detail", "#fx-merge-error", ".fx-not-now", ".fx-parked-text"]) {
  console.log(query, JSON.stringify(await texts(query)));
}
console.log("images:", await page(`document.querySelectorAll("#view-factory img").length`),
  "resume:", await page(`!!document.getElementById("fx-resume")`));
if (process.argv[2]) {
  const shot = await call("Page.captureScreenshot", { captureBeyondViewport: true });
  (await import("node:fs")).writeFileSync(process.argv[2] + "/health.png", Buffer.from(shot.result.data, "base64"));
}
socket.close();
JS
HOME="$T/home" python3 "$CLI" serve "$F" --port 8793 --no-commit > "$T/serve.log" 2>&1 &
SERVER=$!
sleep 2
HOME="$T/home" "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --disable-gpu \
  --remote-debugging-port=9333 --user-data-dir="$T/chrome" --window-size=1200,1800 \
  --no-first-run --disable-background-networking --disable-component-update --disable-sync \
  --use-mock-keychain --host-resolver-rules="MAP * ~NOTFOUND , EXCLUDE 127.0.0.1" \
  "http://127.0.0.1:8793/#factory" > "$T/chrome.log" 2>&1 &
CHROME=$!
node "$T/drive.mjs" "$T"
kill "$CHROME" "$SERVER"
unset BACKLOG_FACTORY_NO_REAL_RUNS BACKLOG_FACTORY_MACHINE_DIR BACKLOG_FACTORY_WORK_DIR BACKLOG_FACTORY_TMP_DIR
echo "picture: $T/health.png"
```

Expected, but for the last line, which names a picture to look at:

```text
BL-001
state written
#fx-health ["Paused"]
.fx-state + .fx-detail ["The factory has paused itself because its work started to spend extra-usage credits. Nothing is built until you have decided about that. Then run factory resume."]
#fx-merge-error ["The factory could not finish its work on pull requests: HTTP 502. It tries again by itself."]
.fx-not-now ["Nothing is being built for now: the disk is full. It starts again by itself once that is gone."]
.fx-parked-text ["BL-001 Weekly digest has stopped: building it failed 3 times. Last problem: the tests fail <img src=x onerror=alert(1)>. Send it back with a note, or take it out of the factory."]
images: 0 resume: true
```

- [ ] **Step 7: Commit.**

```bash
git add -- skills/new-product-backlog/templates/editor.html tests/editor_prompts.test.mjs tests/new_product_backlog_factory_cli_test.py
git commit -m "feat(factory): the tab says every standing alert in the server's words" -m "- the health area, the stopped items and the lines on pull requests, main and a stage set
  aside show status.alerts, the sentences the command line and Telegram say
- a test runs the page on statuses built in Python and compares each text" -m "Co-Authored-By: YOUR MODEL NAME <noreply@anthropic.com>" -- skills/new-product-backlog/templates/editor.html tests/editor_prompts.test.mjs tests/new_product_backlog_factory_cli_test.py
```

### Task 14: The isolation walk, the documents and release 0.21.0

**Files:**

- Test: `T/new_product_backlog_factory_isolation_test.py` (the module docstring; the fakes `GROOM`, `entry`, `QUESTIONS`; `FullDayIsolationTest`)
- Modify: `docs/superpowers/specs/2026-12-25-factory-asks-design.md` ("Settled while planning", "Settled while building")
- Modify: `README.md`, `CLAUDE.md`, `skills/new-product-backlog/SKILL.md`
- Modify: `.claude-plugin/plugin.json` (`version`), `.claude-plugin/marketplace.json` (`metadata.version` and `plugins[0].version`)

**Interfaces:**

- Consumes: `core.DETAIL_MAX`, `core.PLAIN_SCHEMA_VERSION`, `core._needs_version_6`, `_needs_version_8`, `_needs_version_9` (Task 1 and today); the events' `dropped` (Tasks 3 and 6); the brief's ` Detail: ` and the build input's `detail` (Task 4); `questionsAsk` (Task 5); `asks.CARDS` and a board entry's `ask` (Task 7); `asks.alert` and `status["alerts"]` (Task 8).
- Produces: release 0.21.0.

**What this does and why.** The walk is the one test in which a groom's and a questions run's results go through the real engine to the brief, the cards and the build's input, beside another session's files. Each of the two fakes holds one part that is not well-formed, so the walk also shows that such a part is left out by itself and costs no attempt.

**What must not change.** Everything the walks checked before. The three walks that go on through build read the file's schema version; since the questions run now writes version 10 first, each checks that its own record would need the version it names, and that the file stays at 10. No code changes in this task: if the walk fails, stop, find the fault in the task that made it, and say so in your report.

- [ ] **Step 1: The walk's runs write plain words.**

In `tests/new_product_backlog_factory_isolation_test.py`:

Replace

```python
unstaged or untracked files. Then the same item goes on through build (the
```

with

```python
unstaged or untracked files. The groom's and the questions run's plain words
go with it: what is well-formed reaches the row, the brief, the cards the
status sends and the build's input, and one part that is not is left out by
itself. Then the same item goes on through build (the
```

Replace

```python
import factory  # noqa: E402
```

with

```python
import factory  # noqa: E402
import factory_asks as asks  # noqa: E402
```

Replace

```python
                   "paths": ["src/app.py"], "check": "Run it.", "size": "small"}}
```

with

```python
                   "paths": ["src/app.py"], "check": "Run it.", "size": "small"},
         # Its reason is two lines, so it is not well-formed: it is left out by itself.
         "ask": {"proposes": "Give the chart its own colours.", "why": "Two\nlines."}}
```

Replace

```python
            "recommended": "a"}


# Three questions for the operator, one assumption, one answered from a file.
QUESTIONS = {"entries": [entry(1), entry(2), entry(3), entry(4, "assumption"),
```

with

```python
            "recommended": "a", "detail": f"chart.part_{n}()",
            "says": f"Part {n} of the chart works way {n}a.", "notice": "user"}


# Three questions for the operator, one assumption, one answered from a file. The
# second's exact meaning is one character too long: it is left out by itself.
QUESTIONS = {"entries": [entry(1), dict(entry(2), detail="x" * (core.DETAIL_MAX + 1)), entry(3),
                         entry(4, "assumption"),
```

Replace

```python
        self.review_saw = None              # what that walk's review run found in its checkout
```

with

```python
        self.review_saw = None              # what that walk's review run found in its checkout
        self.build_saw = None               # the last build run's input
```

Replace

```python
        env = dict(os.environ, **spec["extraEnv"])
```

with

```python
        env = dict(os.environ, **spec["extraEnv"])
        self.build_saw = json.loads(Path(spec["inputCopy"]).read_text(encoding="utf-8"))
```

Replace

```python
        return core.get_item(core.load(self.path), item_id)["factory"]
```

with

```python
        return core.get_item(core.load(self.path), item_id)["factory"]

    def entry(self, item_id, now):
        """The item's entry on the board, and the status it is in, as the
        editor's server sends them at `now`."""
        status = json.loads(json.dumps(factory.status(self.path, now=now)))
        found = [e for stage in status["board"].values() for e in stage if e["id"] == item_id]
        self.assertEqual(len(found), 1)
        return found[0], status

    def last_event(self, kind):
        return [e for e in events.recent(self.path, 200) if e["type"] == kind][-1]
```

Replace

```python
        entry = core.get_item(core.load(self.path), "BL-002")["factory"]
```

with

```python
        # The groom's words: the good one is on the row, the other was left out and
        # counted. The card is triage's, so its headline is code's and stands alone.
        entry = core.get_item(core.load(self.path), "BL-002")["factory"]
        self.assertEqual(entry["groom"]["ask"], {"proposes": GROOM["ask"]["proposes"]})
        self.assertEqual(self.last_event("groomed")["dropped"], 1)
        shown, status = self.entry("BL-002", now)
        self.assertEqual(shown["ask"]["headline"], asks.CARDS["triage-report"]["headline"])
        self.assertEqual(shown["ask"]["accept"],
                         "BL-002 goes on to be built the way you choose below.")
        self.assertIsNone(shown["ask"]["proposes"])
        self.assertEqual(status["alerts"], [])                    # nothing stands in the way
```

Replace

```python

        # One answer through each surface, each checked on its own commits.
```

with

```python

        # The run's plain words, on the row and on the card the status sends.
        row = self.row("BL-002")
        self.assertEqual([d.get("detail") for d in row["decisions"]],
                         ["chart.part_1()", None, "chart.part_3()"])
        self.assertEqual(self.last_event("questions-listed")["dropped"], 1)
        self.assertEqual(json.loads(self.path.read_text())["schemaVersion"],
                         core.PLAIN_SCHEMA_VERSION)
        card = self.entry("BL-002", now)[0]["questionsAsk"]
        self.assertEqual(card["headline"], "3 questions need your answer before this can be built")
        self.assertEqual([d["id"] for d in card["open"]], ["Q1", "Q2", "Q3"])
        self.assertTrue(all(d["clock"] and d["waits"].startswith("If you do not answer by ")
                            for d in card["open"]), card["open"])
        self.assertEqual([a["text"] for a in card["user"]], ["Part 4 of the chart works way 4a."])
        self.assertEqual([a["text"] for a in card["engineering"]],
                         ["Where does the chart live? In the app module."])

        # One answer through each surface, each checked on its own commits.
```

Replace

```python
        self.assertEqual(self.stage_of("BL-002"), "build")         # mode on: nothing open
```

with

```python
        self.assertEqual(self.stage_of("BL-002"), "build")         # mode on: nothing open
        # The brief holds the exact meaning after each answer, inside the factory's block.
        text = core.get_item(core.load(self.path), "BL-002")["description"]
        lines = [line for line in text.splitlines() if "part" in line and line.startswith("- ")]
        self.assertEqual([line.rpartition(" Detail: ")[2] for line in lines if " Detail: " in line],
                         ["chart.part_1()", "chart.part_3()", "chart.part_4()"])
        self.assertEqual(len(lines), 4)                            # the second has none
        self.assertNotIn("chart.part_", stages.without_brief(text))
        # A stop is one standing state, in the words every surface shows.
        store.set_stop(self.path, "cli")
        self.assertEqual([(a["kind"], a["text"]) for a in self.entry("BL-002", now)[1]["alerts"]],
                         [("stopped", asks.alert("stopped", {"by": "cli"}))])
        store.clear_stop(self.path)
```

Replace

```python
        self.assertEqual(self.exec_tick(now, "after the build")["result"], "ok")
        record = self.row("BL-002")["build"]
        self.assertEqual(self.stage_of("BL-002"), "verify")
        branch = record["branch"]
```

with

```python
        self.assertEqual(self.exec_tick(now, "after the build")["result"], "ok")
        record = self.row("BL-002")["build"]
        # The build was given the exact meanings beside the questions and answers.
        self.assertEqual([d.get("detail") for d in self.build_saw["decisions"]],
                         ["chart.part_1()", None, "chart.part_3()"])
        self.assertEqual(sorted(a.get("detail", "") for a in self.build_saw["assumptions"]),
                         ["", "chart.part_4()"])
        self.assertFalse({"says", "notice"} & {k for part in ("decisions", "assumptions")
                                               for d in self.build_saw[part] for k in d})
        self.assertEqual(self.stage_of("BL-002"), "verify")
        branch = record["branch"]
```

Replace

```python
        self.assertEqual(json.loads(self.path.read_text())["schemaVersion"], 6)
```

with

```python
        self.assertTrue(core._needs_version_6(self.row("BL-002")))
        self.assertEqual(json.loads(self.path.read_text())["schemaVersion"],
                         core.PLAIN_SCHEMA_VERSION)        # never back from the questions run's
```

Replace

```python
        self.assertEqual(json.loads(self.path.read_text())["schemaVersion"],
                         core.INSTRUCTIONS_SCHEMA_VERSION)
```

with

```python
        self.assertTrue(core._needs_version_8(self.row("BL-002")))
        self.assertEqual(json.loads(self.path.read_text())["schemaVersion"],
                         core.PLAIN_SCHEMA_VERSION)        # never back from the questions run's
```

Replace

```python
        self.assertEqual(json.loads(self.path.read_text())["schemaVersion"],
                         core.ASK_SCHEMA_VERSION)
```

with

```python
        self.assertTrue(core._needs_version_9(self.row("BL-002")))
        self.assertEqual(json.loads(self.path.read_text())["schemaVersion"],
                         core.PLAIN_SCHEMA_VERSION)        # never back from the questions run's
```

- [ ] **Step 2: Run it.**

```bash
python3 -m unittest discover -s tests -p "new_product_backlog_factory_isolation_test.py"
```

Expected: `Ran 5 tests`, `OK`, none skipped. It passes at once, because Tasks 1 to 8 made what it checks. See that it can fail: change `self.last_event("questions-listed")["dropped"], 1` to `2`, run it, read `1 != 2`, and change it back. The walks that build need `sandbox-exec`: if they are skipped (`skipped=3`), you are inside a sandbox. Say so in your report and do not mark the step done.

- [ ] **Step 3: The spec's two lists.** "Settled while planning" of Part 2 is the section of that name in this plan, whole. This puts it into the spec under a heading of its own, after Part 1's list:

```bash
python3 - <<'PY'
from pathlib import Path
spec = Path("docs/superpowers/specs/2026-12-25-factory-asks-design.md")
plan = Path("docs/superpowers/plans/2026-12-25-factory-asks-part-2.md").read_text(encoding="utf-8")
text = spec.read_text(encoding="utf-8")
listed = plan.split("\n## Settled while planning\n", 1)[1].split("\n## ", 1)[0].strip()
if listed.endswith("---"):
    listed = listed[:-3].strip()
for old, new in (
        ("Part 2\ngets its own list with its own plan.", "Part 2's\nlist follows it."),
        ("\n## Settled while building\n",
         "\n### Part 2 (0.21.0)\n\n" + listed + "\n\n## Settled while building\n")):
    assert text.count(old) == 1, old
    text = text.replace(old, new)
spec.write_text(text, encoding="utf-8")
print(listed.splitlines()[0])
PY
grep -n "^## Settled\|^### Part 2" docs/superpowers/specs/2026-12-25-factory-asks-design.md
```

Expected: `Part 2, written with its plan (...)`, then the two `## Settled` headings with `### Part 2 (0.21.0)` between them. Where a task of this plan did something else than an item of that list says (its report names it), correct the item here.

Then "Settled while building": at the end of the spec add the heading `### Part 2 (0.21.0)` and, under it, the sentence "These override the text above them." and every numbered item of the controller's file `settled-building.md` for this part (your brief gives its path), numbered from 1. Reword each as Part 1's items are: what was settled and why, in plain sentences, with no task number, no reviewer and no folder outside the repository. If your brief says the file is empty, write no heading and say so in your report.

- [ ] **Step 4: `README.md`.** Each old text below occurs once in the file. Many paragraphs are one long line, and an old text is then a part of its line: replace that part and leave the rest. Task 11 already moved the CLI's version.

Replace

```markdown
you asked: Send back, Groom again, or
```

with

```markdown
you asked: Send back, Look at it again, or
```

Replace

```markdown
**Groom again** button, which is Send back with the signal as the note. **Ready** lists the items at `build` or `questions` with their route and
```

with

```markdown
**Look at it again** button, which is Send back with the signal as the note. **Ready** lists the items at `build` or `questions` with how each goes on ("The factory merges it", "You merge it" or "Ask me questions first") and
```

Replace

```markdown
**What 0.20.0 ships:**
```

with

```markdown
**What 0.21.0 ships:**
```

Replace

```markdown
and since 0.19.0 under [What is new in 0.20.0](#what-is-new-in-0200).
```

with

```markdown
since 0.19.0 under [What is new in 0.20.0](#what-is-new-in-0200), and since 0.20.0 under [What is new in 0.21.0](#what-is-new-in-0210).
```

Replace

```markdown
in the Factory tab with its reason and two controls: Send back (with a note for the next groom, which un-parks it and starts its attempts again)
```

with

```markdown
in the Factory tab with one sentence that says what stopped it and what you can do, and two controls: Send back (with a note for the next groom, which un-parks it and starts its attempts again)
```

Replace

```markdown
shows a card for each item waiting for you: the groom's summary and evidence, what Accept would write, the triage scores with their reasons, the route, and any one-way door. On each card:
```

with

```markdown
shows a card for each item waiting for you. It opens with one sentence that says what the factory suggests or what it needs, then the reason in plain words, what Accept would write, and "If you accept", which says what the click does. The evidence and how the factory rated the item (the triage scores with their reasons) are below, and a card whose item was flagged as possibly hard to undo (a one-way door) says so. On each card:
```

Replace

```markdown
lets the route take effect. You can change the route first. "Without the groom changes" leaves
```

with

```markdown
sends the item on. You can choose how it goes on first: "The factory merges it" (`hands-off`), "You merge it" (`operator-merges`) or "Ask me questions first" (`needs-decisions`). "Without the suggested changes" leaves
```

Replace

```markdown
Neither takes a route or "Without the groom changes".
```

with

```markdown
Neither takes a route or "Without the suggested changes".
```

Replace

```markdown
Accept is refused and the card offers none; the card says what to do: put the door back in the config
```

with

```markdown
Accept is refused and the card offers none. The card says to send the item back or remove it; the refusal of `factory review --accept` names the other ways out: put the door back in the config
```

Replace

```markdown
oldest item first. A decision has the question, a short context that names the item, two to four options with what each leads to (the recommended one marked), and either its deadline and what happens at it or "A one-way door: it waits for you". When a precedent would settle it, the tab says which precedent and which option. When the screen run doubts that the precedent fits, the decision has no deadline and says "The screen doubts the precedent fits: it waits for you." One click
```

with

```markdown
oldest item first, under a line such as "2 questions need your answer before this can be built". A decision has one or two sentences on why it matters, the question, two to four options with what each leads to (the recommended one marked), and one sentence that says why it waits: "If you do not answer by 2026-12-21 14:00 UTC, the factory goes with CSV." in mode `on`, "This waits for your answer. The factory chooses nothing by itself in this project. Left to itself it would go with CSV at 2026-12-21 14:00 UTC." in `report`, or, for a one-way door, "This one waits for you, with no deadline: it was flagged as possibly hard to undo because of the word "migration" in the description." The question is in everyday words; its exact technical meaning, when the run gave one, is under **Exact meaning**, closed until you open it. When a precedent would settle it, the tab names the precedent and the option it would choose. When the screen run doubts that the precedent fits, the decision has no deadline and says "An earlier answer of yours may fit here, but the factory is not sure it does. This waits for your answer." One click
```

Replace

```markdown
Under the decisions are the item's assumptions. **That is wrong** on an assumption opens a box for the right answer;
```

with

```markdown
Under the decisions, "The factory will go ahead on these unless you say otherwise", are the item's assumptions in two lists: "What users will notice", shown, and "Engineering choices", counted and closed until you open it. An assumption the run did not call one that users notice is with the engineering choices, so nothing is hidden. **That is wrong** on an assumption shows the exact question it answers and opens a box for the right answer;
```

Replace

```markdown
Each of its decisions says "Nothing is applied while it is at groom" (or its stage), and none of them is counted as waiting.
```

with

```markdown
Its card is headed "One question on this item is still open" (or how many are), each of its decisions says "This waits for your answer. Nothing is chosen for you.", and none of them is counted as waiting.
```

Replace

```markdown
but its decisions say "Nothing is applied while it is at build": only a deadline
```

with

```markdown
but its card and its decisions say the same: only a deadline
```

Replace

```markdown
so Telegram and the tab say "Waits for your answer." and `factory decisions` prints no deadline for it.
```

with

```markdown
so Telegram, the tab and `factory decisions` all say "This waits for your answer. Nothing is chosen for you."
```

Replace

```markdown
python3 "$B" factory decisions "$F"                          # what waits on you; --json for the records
```

with

```markdown
python3 "$B" factory decisions "$F"                          # what waits on you; --json for the records
python3 "$B" factory decisions "$F" BL-012 --full           # one item, with every exact meaning and choice
```

Replace

```markdown
`factory decisions` numbers each item's assumptions as `--assumption` takes them. It prints every text from the backlog on one line, with control characters removed. A passed deadline reads "the factory would have used CSV" in mode `report`, and in mode `on` "the factory uses CSV on its next tick", or "on the first tick after it runs again" while the factory is stopped or switched off. The Decisions tab says the same. A decision on an item anywhere but `decide` shows no deadline: it reads "Nothing is applied while it is at build" (or its stage). On the command line, neither does one on an item that has gained a one-way door since it was screened; the tab shows the old deadline until the next tick makes the decision one-way, and no default is applied. A doubted precedent reads "precedent D-003 suggests b (the screen doubts it fits: it waits for you)".
```

with

```markdown
`factory decisions` prints the card of the Decisions tab in the same words and the same order. It lists what users will notice and counts the engineering choices; `--full` lists those too, with the exact meaning of each question and assumption and where each assumption comes from, and prints long lines whole. Assumptions carry the number `--assumption` takes; the short form does not number the ones it only counts, so read them with `--full` first. Every text from the backlog is one line, with control characters removed. After a deadline a decision reads "Left to itself it would have gone with CSV by now." in mode `report`, and in mode `on` "The time to answer has passed. The factory goes with CSV the next time it runs.", or "once it is running again" while the factory is stopped or switched off. A decision nothing will settle by itself (its item is anywhere but `decide`, or was put there by hand) reads "This waits for your answer. Nothing is chosen for you." For an item that has gained a one-way door since it was screened the command line says so at once; the tab and Telegram still name the deadline until the next tick makes the decision one-way, and no default is applied. (When a merge gave the item the flag, the tab says so at once too, and only Telegram is behind.) An earlier answer that may settle it reads "An earlier answer of yours (D-003) would choose: JSON."
```

Replace

```markdown
the item's id and name, the question, each option with one line on what it leads to, the recommendation and what happens at the deadline. It never holds the decision's context, a file's contents,
```

with

```markdown
the item's id and name, one line on why the question matters, the question, each option with one line on what it leads to, the recommendation and what happens at the deadline. That one line is the first thing left out when a message is too long. It never holds the question's exact technical meaning, a file's contents,
```

Replace

```markdown
item ids and names; questions, option labels and what each leads to;
```

with

```markdown
item ids and names; questions and the line on why each matters, option labels and what each leads to;
```

Replace

```markdown
in alerts, a parked item's reason (cut to 200 characters; it can quote a check's echo of what a model wrote), a hold's kind and detail, and git's first line on a failed commit. It never sends a decision's context, a file's contents,
```

with

```markdown
in alerts, a parked item's reason (it can quote a check's echo of what a model wrote), a hold's detail and the item and model it names, and git's first line on a failed commit. It never sends a decision's exact technical meaning, a file's contents,
```

Replace

```markdown
it waits at `decide` with a "Build blocked" card showing its question.
```

with

```markdown
it waits at `decide` with a card that opens with "Building this stopped on a question the factory could not settle".
```

Replace

```markdown
`factory doctor` and the tab say "main is behind". The next tick tries again.
```

with

```markdown
`factory doctor` and the tab say how many commits your copy of the main branch is behind the remote copy, and why. The next tick tries again.
```

Replace

```markdown
`main: behind origin/main by N commits (<reason>)`, `merge: <reason>` while a merge fault stands (GitHub or the remote could not be reached, or a call about one pull request failed), and `not now: <stage>: <check>: <detail>` while a stage is set aside
```

with

```markdown
and a line each, `main:`, `merge:` and `not now:`, with one sentence, while local `main` is behind, while a merge fault stands (GitHub or the remote could not be reached, or a call about one pull request failed) and while a stage is set aside
```

Replace

```markdown
the four stages on the board, and "main is behind" in its health area. Telegram tells
```

with

```markdown
the four stages on the board, and those sentences, word for word, in its health area. Telegram tells
```

Replace

```markdown
and `factory status` gives its exit as switching the job off
```

with

```markdown
and the way out is switching the job off
```

Replace

```markdown
`factory status`, `factory doctor` and the tab name the model, the item and the stage that raised the hold, and the exit. If that model
```

with

```markdown
`factory status`, `factory doctor` and the tab say the same sentence: why the factory paused itself, which item it was working on, and `factory leave <id>`, which goes on without that item once you run `factory resume`. If that model
```

Replace

```markdown
Health reads "On hold" or "Waiting for budget" when those apply.
```

with

```markdown
Health reads "Paused" (a hold) or "Waiting for budget" when those apply.
```

Replace

```markdown
and its first line says `on hold (kind)`, or `on hold (kind, model M)` for a hold raised on a model, with the time of the next check or the reminder to run `factory resume`; a hold on a model adds `"factory resume" ends it`.
```

with

```markdown
and during a hold it says in one sentence why the factory paused itself and what ends that: the time of the next check, or what to fix before `factory resume`.
```

Replace

```markdown
### What is new in 0.20.0
```

with

```markdown
### What is new in 0.21.0

- **A question before a build is written for you, not for a programmer.** Each has one or two sentences on why it matters, one question in everyday words with no code name in it, and choices that say what each leads to. The exact technical meaning is kept beside it, under "Exact meaning" in the Decisions tab and with `factory decisions --full`. The build and the review get both, so nothing is lost on the way: the exact meaning goes into the item's brief after the answer.
- **What the factory assumed is in two lists.** "What users will notice" is shown; "Engineering choices" is a count you can open. One the run did not sort is with the engineering choices, never left out.
- **Every waiting decision says why it waits**, in one sentence that is the same in the tab, `factory decisions` and Telegram: what the factory goes with and when, or that nothing is chosen for you, or that it was flagged as possibly hard to undo and because of which words.
- **A review card opens with what the factory suggests** ("The factory suggests splitting this into 3 items"), then the reason in plain words, then "If you accept", which says what the click does. The list of reasons and the tag with the groom's verdict are gone. The choice of route reads "The factory merges it", "You merge it" or "Ask me questions first".
- **Alerts say what happened, what it means for you and what to do.** A paused factory, a stopped item, a commit git refused, trouble with pull requests, a stage that is set aside and a local `main` that is behind each have one sentence, the same wherever you read it. Telegram's `minimal` texts stay as they were.
- **What the review was not shown** is said in everyday words in a pull request's ask ("the ends of very long lines in CLAUDE.md"). The stored text is still in the full detail.
- **The command line.** `factory decisions` takes an item's id and `--full`, so the CLI is 1.7. `factory decisions --full` and `factory prs --full` print a long decision whole. A script that read the old lines should read `--json`.
- **Telegram** sends the line on why a question matters, before the question, with `detail: full`. `minimal` sends what it sent. No message is sent again because of the upgrade, and when you are told, and how often, is unchanged.
- **One more text is read for one-way doors.** The exact meaning is matched against your door words too, because a plainer question may no longer hold the word that names the danger. So a decision can become one-way that was not before, never the other way round.
- **What did not change.** The rules for what is asked and what is assumed, the limit of five, every deadline, precedents, routes, what Accept does, which pull requests the factory merges, and the settings. There is nothing to switch on.
- **Upgrade every copy of the plugin together, and restart every running editor.** The first questions run or groom that writes one of the new texts moves a project's backlog file to schema version 10 (`schemaVersion` 10), which 0.20.0 and older report as unsupported. That happens by itself, in every project with the groom or the questions switched on. So upgrade every copy on this computer (the plugin, and a clone the launchd job runs from) and on every other machine that edits the backlog. A question or a card from before the upgrade needs nothing: it is shown from what it holds, with the ready-made sentences.
- **Stated limits.** The question and what a choice leads to are a model's words, and nothing checks that they are plain or that they mean the same as the exact meaning beside them; read it when much hangs on the answer. An exact meaning that is too long or not one plain line is left out, never cut, so a question can have none. An alert's sentence is ready-made, but the reason inside it is what git, GitHub or the factory's own check wrote. When an item gains a one-way door after a question was sent, through a merge for example, Telegram's message names the old deadline until the next tick replaces it; no default is applied in between.
- **What was measured, and what was not.** Seen in a real browser on a sample project: the Decisions tab, its closed parts and that an open one stays open when the tab refreshes, the form that corrects an assumption, a split card and an ordinary one, and the health area with a pause, a merge fault, a stage set aside and a stopped item. Not measured: how plain a real questions run or groom writes, how often code leaves out a part of it, whether plainer questions change how often a decision gets a door or how well a build follows the answer, and the new messages on the real Telegram service.
- `factory/.gitignore`, the launchers and the launchd jobs are unchanged: nothing needs installing again.

### What is new in 0.20.0
```

- [ ] **Step 5: `skills/new-product-backlog/SKILL.md`.** Each old text below occurs once in the file. Many paragraphs are one long line, and an old text is then a part of its line: replace that part and leave the rest.

Replace

```markdown
(Send back, Groom again,
```

with

```markdown
(Send back, Look at it again,
```

Replace

```markdown
**Groom again** button, which is Send back with the signal as the note. **Ready** lists the items at `build` or `questions` with their route and
```

with

```markdown
**Look at it again** button, which is Send back with the signal as the note. **Ready** lists the items at `build` or `questions` with how each goes on ("The factory merges it", "You merge it" or "Ask me questions first") and
```

Replace

```markdown
This release (0.20.0)
```

with

```markdown
This release (0.21.0)
```

Replace

```markdown
- `factory decisions <path> [--json]`,
```

with

```markdown
- `factory decisions <path> [<id>] [--full] [--json]`,
```

Replace

```markdown
and `on hold (kind)` as its first line (with the next check, or with the probe off when an item run will test it);
```

with

```markdown
and, during a hold, one sentence that says why the factory paused itself and what ends that (`status.alerts`, the same words in the tab, doctor and Telegram);
```

Replace

```markdown
or a review the added lines it did not find plain (`notPlain`);
```

with

```markdown
or a review the added lines it did not find plain (`notPlain`), 9 the first time a review writes an `ask`, and 10 the first time a question, a decision, an assumption or a groom record carries one of the plain-words fields (`detail`, `says`, `notice`, `ask`);
```

Replace

```markdown
`checks-failed`, and 8 the first time
```

with

```markdown
`checks-failed`, 8 the first time
```

Replace

```markdown
one older than 0.19.0 a version-8 file and one older than 0.20.0 a version-9 file (a reviewed record with an `ask`),
```

with

```markdown
one older than 0.19.0 a version-8 file, one older than 0.20.0 a version-9 file (a reviewed record with an `ask`) and one older than 0.21.0 a version-10 file (a question, a decision or an assumption with a `detail`, an assumption's `says` and `notice`, or a groom record's `ask`),
```

Replace

```markdown
waiting at `decide`: the groom's summary and evidence, what Accept would write, the triage scores with their reasons, the route and any one-way door.
```

with

```markdown
waiting at `decide`: a headline that says what the factory suggests or needs, the reason, what Accept would write, "If you accept" (what the click does), the evidence and how the factory rated it (the triage scores; the words are `factory_asks.card`'s, on the board entry as `ask`).
```

Replace

```markdown
lets the route take effect; the route can be changed first, and "Without the groom changes" leaves
```

with

```markdown
lets the route take effect; the route can be changed first (shown as "The factory merges it", "You merge it" and "Ask me questions first" for `hands-off`, `operator-merges` and `needs-decisions`), and "Without the suggested changes" leaves
```

Replace

```markdown
with a sentence naming the ways out (`oneClickDoorNote` on the board entry; the card offers no Accept);
```

with

```markdown
with a sentence naming the ways out (`oneClickDoorNote` on the board entry; the card offers no Accept and says to send the item back or remove it);
```

Replace

```markdown
(`set-stage` clears the deadline of each open decision, so Telegram and the tab say "Waits for your answer.", `factory decisions` prints no deadline, and a Telegram message
```

with

```markdown
(`set-stage` clears the deadline of each open decision, so Telegram, the tab and `factory decisions` say "This waits for your answer. Nothing is chosen for you.", and a Telegram message
```

Replace

```markdown
Only a deadline at `decide` settles anything: `factory decisions` and the tab show "Nothing is applied while it is at <stage>." for an open decision anywhere else (at `build` too). `factory decisions` also prints no deadline for an item that has gained a door since it was screened; the tab shows the old one until the next tick makes the decision one-way, and no default is applied.
```

with

```markdown
Only a deadline at `decide` settles anything: `factory decisions` and the tab say "This waits for your answer. Nothing is chosen for you." for an open decision anywhere else (at `build` too). For an item that has gained a door since it was screened `factory decisions` says at once that it was flagged; the tab names the deadline until the next tick makes the decision one-way, and no default is applied.
```

Replace

```markdown
disputes the Nth assumption that `factory decisions` lists:
```

with

```markdown
disputes the Nth assumption that `factory decisions --full` lists:
```

Replace

```markdown
`factory decisions` prints every text from the backlog on one line (control characters removed); a passed deadline reads "would have used <label>" in `report`, and in `on` "uses <label> on its next tick", or "on the first tick after it runs again" while the factory is stopped or switched off.
```

with

```markdown
`factory decisions` prints the Decisions tab's card in the same words: per question why it matters, the question, the options and what each leads to, and one sentence on why it waits, then what users will notice and a count of the engineering choices. `--full` adds the exact technical meaning (`detail`) of each, every engineering choice with its number and where each assumption comes from. Read an item with `--full` before you help the operator answer: the exact meaning is what the build is held to. Every text from the backlog is on one line (control characters removed).
```

Replace

```markdown
with the options, the recommendation, the door or the deadline and what happens at it, a precedent's suggestion, Write an answer, the precedent tick box and a note; the item's assumptions with That is wrong; Continue)
```

with

```markdown
with why each matters, the options, the recommendation, one sentence on why it waits, a precedent's suggestion, the exact meaning in a closed part, Write an answer, the precedent tick box and a note; the item's assumptions as what users will notice and engineering choices, the second closed, each with That is wrong; Continue)
```

Replace

```markdown
(project, item id and name, question, options with one line each, recommendation, deadline; never the context or a path beyond its last part)
```

with

```markdown
(project, item id and name, the line on why it matters, question, options with one line each, recommendation, deadline; never the exact technical meaning or a path beyond its last part)
```

Replace

```markdown
item ids and names, questions, option labels and what they lead to,
```

with

```markdown
item ids and names, questions and why each matters, option labels and what they lead to,
```

Replace

```markdown
a parked item's reason (cut to 200 characters; it can quote a validator's echo of model output), a hold's kind and detail, and git's first line on a failed commit; never a decision's context, file contents,
```

with

```markdown
a parked item's reason (it can quote a validator's echo of model output), a hold's detail and the item and model it names, and git's first line on a failed commit; never a decision's exact technical meaning, file contents,
```

Replace

```markdown
it waits at `decide` with a "Build blocked" card;
```

with

```markdown
it waits at `decide` with a card headed "Building this stopped on a question the factory could not settle";
```

Replace

```markdown
then nothing changes and status, doctor and the tab say "main is behind", and a later tick tries again.
```

with

```markdown
then nothing changes and status, doctor and the tab say how many commits it is behind and why, and a later tick tries again.
```

Replace

```markdown
`main: behind <remote>/<branch> by N commits (<reason>)`, `merge: <reason>` while a merge fault stands, and `not now: <stage>: <check>: <detail>` while a stage is set aside (never an attempt); `--json` adds `prs`, `main`, `mergeError`, `notNow` and `counts`.
```

with

```markdown
and a line each, `main:`, `merge:` and `not now:`, with one sentence, while local `main` is behind, while a merge fault stands and while a stage is set aside (never an attempt); `--json` adds `prs`, `main`, `mergeError`, `notNow`, `counts` and `alerts` (every standing state as `{kind, key, text, item}`: read `text` to the operator as it is).
```

Replace

```markdown
**What is new in 0.20.0.** 
```

with

```markdown
**What is new in 0.21.0.** Questions, review cards and alerts read in everyday words, the same in the tab, `factory decisions`, `factory status`, doctor and Telegram. A question has one or two sentences on why it matters and keeps its exact technical meaning beside it (`detail`: "Exact meaning" in the tab, `factory decisions <path> <id> --full`), which the brief, the build and the review also get. What the factory assumed is split into what users will notice (`notice`, `says`) and engineering choices, which are counted and can be opened. A review card has a headline, a reason and "If you accept". `factory status --json` gains `alerts` and, on a board entry, `ask` and `questionsAsk`. No rule about what is asked, settled, routed or merged changes, except that `detail` is also searched for one-way door words. The first questions run or groom that writes one of the new texts moves the file to schema version 10, so upgrade every copy of the plugin together and restart running editors. The CLI is 1.7.

**What is new in 0.20.0.** 
```

- [ ] **Step 6: `CLAUDE.md`.** The older sentences this release makes untrue, then the new sub-section before the last section of the file.

Replace

```markdown
`dxCards` repeats
  `dxDeadlineText`'s logic on purpose (a test keeps the two equal): change both.
```

with

```markdown
A helper that
  needs another is handed it (`dxCards` takes `dxDeadlineText` and `dxAskLines` as
  arguments), never a copy of it.
```

Replace

```markdown
  status, the tab and `doctor` (`hold_summary`, `factoryHealth`) name the model, the item
  and its stage, and give the exit as `factory leave <id>` (or a change of the stage's
  model), then `factory resume`.
```

with

```markdown
  status, the tab and `doctor` say one sentence (`hold_summary`, which is `asks.alert`)
  that names the item and gives the exit as `factory leave <id>` or another
  model for it, then `factory resume`.
```

Replace

```markdown
and a reviewed record's `ask` to 9
  (`ASK_SCHEMA_VERSION`; not a record key of its own either), so an
```

with

```markdown
a reviewed record's `ask` to 9
  (`ASK_SCHEMA_VERSION`; not a record key of its own either), and a `detail`, `says` or
  `notice` on an entry, a decision or an assumption, or a groom record's `ask`, to 10
  (`PLAIN_SCHEMA_VERSION`; none is a record key of its own), so an
```

Replace

```markdown
  and the tab withholds Accept on it. A merge also writes
```

with

```markdown
  and the tab withholds Accept on it (the card's own note is `asks.CARD_NOTES`'; the refusal
  is the command line's). A merge also writes
```

Replace

```markdown
  `factory_notify.DEADLINE_TEXTS["doubted"]`, and the wording test ties every
  `DEADLINE_TEXTS` sentence to `dxDeadlineText`. Add a sentence on both sides at once.
```

with

```markdown
  `factory_notify.DEADLINE_TEXTS["doubted"]` (six of `asks.WAITS`), and the wording test ties
  every `DEADLINE_TEXTS` sentence to `dxDeadlineText`. Add a sentence on both sides at once.
```

Replace

```markdown
It is the
first half of sub-project 6's second part; Part 2 of that spec (the question before a
build, the review card and the alerts) is planned as 0.21.0. Two parts remain after it: a
wireframe review
```

with

```markdown
0.21.0
does the same for the question before a build, the review card and the alerts (Part 2 of that
spec, with its own lists in the same two sections). Two parts of sub-project 6 remain: a
wireframe review
```

Replace

```markdown
## `gitsync.py`: commit by explicit path, only ever
```

with

```markdown
### Questions, review cards and alerts in plain words

- **Where things live.** `factory_asks.py` owns these words too: why a decision waits
  (`WAITS`, `waits`), the decision card and its lines (`decision_card`, `decision_lines`), the
  review card (`CARDS`, `CARD_ORDER`, `CARD_NOTES`, `card`), the alerts (`ALERTS`,
  `STAGE_WORDS`, `alert`, `standing`) and what a review was not shown (`WITHHELD_WORDS`). It
  still imports `core` and `factory_store` only, runs no git, opens no file and never raises on
  a row. The questions run and the groom write in the voice (`{voice}`, `stages.voiced`); the
  screen does not, and still writes nothing an operator reads.
- **The words change no decision.** No gate, route, stage, deadline rule, cap or Accept reads
  `detail`, `says`, `notice` or `groom.ask`, with one exception, the next bullet.
- **The door check reads `detail` beside the question** (`factory_decisions._door`). A
  `detail` that is left out is matched against the door words first, and a match makes its
  entry `irreversible` (`_stored_entries`): its decision is one-way, and an entry the screen
  would have assumed becomes a question. It can only find more doors. Why: a question without
  code names no longer holds the word that would have flagged it, and no plainer wording may
  take a door away.
- **Kept part by part, never refused.** `questions_validate` and `groom_validate` report no
  problem for the new fields, whatever they hold. `asks.kept_entry` and `asks.kept_groom` leave
  out what is not well-formed before the row is written, cut nothing, and the
  `questions-listed` and `groomed` events count it (`dropped`). The result schemas give the
  fields a type and no limit (see "The ask" for what the CLI does with a limit). Core is strict
  about what is stored. A row too full for them loses every `detail`, and if that is not
  enough every `says` and `notice`: `_fits` keeps `DETAIL_ROOM` (4 KiB) free for what the
  screen adds, and `_kept_ask` leaves out a groom's `ask` that would leave less than
  `ASK_ROOM` (4 KiB) of the row's bound. Why: a run that
  passes without the three must not fail for them.
- **`detail` travels with the answer.** It is on the decision or the assumption, at the end of
  its line in the brief (` Detail: ...`, inside the factory block, so no hash moves), in the
  build's and the review's input (`decisions.given`, which never holds `says` or `notice`),
  and on a line `Detail: ...` of its own in the pull request's fold, so a section there can
  hold more lines than the ask counts. A question and its answer are joined by
  `asks.joined` (no colon after a question mark). When the screen answered with another
  option than the recommended one, the assumption keeps its `detail` and not its `says` and
  `notice`: they describe the option that was not taken. A disputed
  assumption's `detail` goes onto the decision it becomes; `says` and `notice` do not.
  `factory_precedents` keeps the question and the answer only.
- **An assumption nobody sorted is with the engineering choices, never hidden.** Only one with
  `notice` `user` and a `says` is in "What users will notice". The count is always shown, and
  the tab's fold and `--full` list every one with the number `--assumption` takes.
- **A review card's headline is code's.** The groom's `proposes` and `why` stand under it, and
  only when the headline's reason is the groom's. Why: Accept acts on the verdict, not on a
  model's sentence. Each "If you accept" sentence is what `intake._accept` does for that card:
  change one and read the other. The card's `accept` is null where the tab offers no
  Accept (`CardWordsTabTest`), with two exceptions. A new name or
  description on an item that changed since: its Accept works only "Without the suggested
  changes", so the button stays and the card's note says so. And a card whose reasons
  are all unknown to this release (a row from a later one): `accept` is null and the
  button still shows, since the server decides.
- **One function picks why a decision waits** (`decisions.waits_text`), by the rules of the
  step that settles it at its deadline, and `asks.WAITS` holds the sentences: Telegram's
  `DEADLINE_TEXTS` is six of them. A cause is named only when the row's flag is the one the
  decision names. It runs no door check on the item's text, because the status asks it on
  every refresh of the tab; `factory decisions` runs that check itself (`_decision_card`), as
  it did before. Never promise a default there that `_default_due` or `_takes_defaults` refuses.
  Stated limit: Telegram's `deadline_text` sees the decision and not the row, so after a merge
  gave an item a flag its message names the old deadline until the next tick closes the
  decision and replaces the message. No default is applied meanwhile.
- **The card is on every board entry with an open decision or an assumption
  (`questionsAsk`), but it is shown whole only at decide and build.** Elsewhere the tab shows
  the headline and the open decisions, and no assumptions, since nothing goes ahead on them
  there. The headline is sent and has two forms (`asks._open_headline`): "... needs your
  answer before this can be built" at decide only, since a build waits for no answer, and
  "... on this item is still open" anywhere else. An assumption's `index` counts from 0 in
  the stored list; the command line prints and `--assumption` takes `index + 1`.
- **An alert is a sentence and a key, and only the sentence is new.** `asks.standing` lists
  every standing state of a status, and `factory.status` sends it as `alerts`; Telegram's keys,
  what it sends and when are as before. A state of the moment (idle, running, a blackout
  window, waiting for budget, a launcher that is not ticking) is not in `ALERTS`: it depends on
  a clock and keeps its own line. A new standing state goes into `ALERTS`, not into a surface.
  A time in a sentence is in UTC and says so. `hold_facts` is how a hold becomes the facts of
  its sentence. No surface shows the detail of an `api-billing` or `overage` hold or the
  `check` of a stage set aside any more (the state and the events hold them), and
  `hold_summary` takes `cfg` only because its callers pass it. The digest has one short line
  per parked item, not the sentence.
- **A sentence that says a time has passed is never sent as true.** Such a line of the card
  carries `clock`, and the tab words it itself (`dxDeadlineText`) and again as time goes by;
  every other line is shown as sent. Why: the page stays open after the deadline.
- **Some facts of the row stand beside the card's lines.** `factory decisions` adds a
  decision's id and an assumption's number, because `factory decide` takes them. It and
  the tab both add the earlier answer that would settle a decision and where an assumption
  comes from, in the same words (`SuggestedLineTabTest`).
- **`backlog._shown(value, None)` is no cut, not no cleaning.** `--full` prints the lines of
  decisions and assumptions so. Every other text keeps `SHOWN_MAX`.
- **Telegram sends a decision's context at the detail `full` only**, before the question, and
  leaves it out first when the message is too long. It never sends `detail`.
  `decisions.digest` holds neither, so an upgrade sends nothing again. Keep it so.
- **The tests that tie the surfaces run the page's code** through node (`support.run_tab`,
  skipped without node): `DecisionLinesTabTest` (`dxAskLines` and `decision_lines`),
  `SuggestedLineTabTest`, `DeadlineWordingTest` (`dxDeadlineText`, `deadline_text` and
  `waits_text`), `CardWordsTabTest` (the page holds no sentence of `CARDS` and shows what it is
  sent) and `AlertsTabTest`. Change both sides in one commit; never loosen the test.
- **No factory word in a template** (`FACTORY_WORDS`, one tuple, one test). What a record fills
  in (a hold's detail, a parked reason, a door's `matched`) is shown as it is, bounded. Stated
  limit: such a text can hold a factory word or a tool's own error text. A few labels of the
  tab keep theirs too (the stage names on the board, the settled lines "accepted, route ...").
  The note the button "Look at it again" sends still starts "Groom again: ", because it is
  the next groom's input and not an operator's text. The three choices of a card and the Ready
  table's words are the same (a node test).
- **What is measured and what is not.** Seen while building: the Decisions tab, two review
  cards and the health area in headless Chrome on a temporary project (closed parts, one kept
  open over a redraw, a hostile `<img` shown as text), and the isolation test's walk, where a
  fake groom's and a fake questions run's words, one bad part in each, reach the row, the
  brief, the cards and the build's input. Not measured: a real run writing them (how well it
  keeps to the voice, how much is dropped, whether `notice` is right), whether a plainer
  question changes how often a decision gets a door or how well a build follows the answer,
  and the new texts on the real Telegram service. Stated limits: nothing checks that a question
  and its `detail` say the same; `accept` refuses a split with a part that says nothing outside
  a planted brief, and the card does not see that.

## `gitsync.py`: commit by explicit path, only ever
```

Replace

```markdown
`backlog._shown`** (`store.one_line`, 1000 characters). Why:
```

with

```markdown
`backlog._shown`** (`store.one_line`, 1000 characters, or no cut for the lines of a
  decision under `--full`). Why:
```

- [ ] **Step 7: Look for a sentence this release made untrue.**

```bash
grep -n 'Waits for your answer\.\|If nobody answers\|would have used\|Nothing is applied while\|The screen doubts the precedent\|Without the groom changes\|on hold (kind\|"main is behind"\|never the context\|Build blocked\|1\.6' README.md CLAUDE.md skills/new-product-backlog/SKILL.md | cut -c1-90
grep -rn "HELD_END\|DOOR_END\|DEADLINE_TEXTS\|REASONS\|_deadline_line" CLAUDE.md skills/new-product-backlog/scripts skills/new-product-backlog/templates | cut -c1-140
```

Expected of the first: three lines, all in release notes of older versions (`README.md` twice, in the notes of 0.20.0 and 0.17.0, and `SKILL.md` once, "What is new in 0.20.0"). They say what was true then and stay. Of the second: `DEADLINE_TEXTS` in `CLAUDE.md` and `factory_notify.py`, `REASONS` only inside other names (`PR_REASONS`), and nothing of `DOOR_END` or `_deadline_line`. Then read the new `CLAUDE.md` sub-section once against the code: every name in it must exist (`grep -rn` each one), and where an earlier task's report says a name or a rule came out differently, write what the code does.

- [ ] **Step 8: The three version fields.** They move together: `marketplace.json` is what an installed copy reads to see an update.

In `.claude-plugin/plugin.json`:

Replace

```json
  "version": "0.20.0",
```

with

```json
  "version": "0.21.0",
```

In `.claude-plugin/marketplace.json`:

Replace both

```json
"version": "0.20.0"
```

with

```json
"version": "0.21.0"
```

Then the check `CLAUDE.md` gives, and the CLI's own version (Task 11 moved it):

```bash
python3 -c '
import json
pv = json.load(open(".claude-plugin/plugin.json"))["version"]
m  = json.load(open(".claude-plugin/marketplace.json"))
assert pv == m["metadata"]["version"] == m["plugins"][0]["version"], "version fields out of sync"
print("all three in sync at", pv)'
grep -rn "0\.20\.0" .claude-plugin/
python3 skills/new-product-backlog/scripts/backlog.py --version
```

Expected: `all three in sync at 0.21.0`, nothing from the `grep`, `new-product-backlog 1.7`.

- [ ] **Step 9: Nothing private in the release.** Over everything this plan added:

```bash
git diff a6144a6 -- . | grep '^+' | grep -nE '/Users/|/home/[a-z]|/private/|[A-Za-z0-9._-]+@[A-Za-z0-9-]+\.[a-z]{2,}' | grep -v 'noreply@anthropic.com\|example\.\|@example'
```

Expected: nothing but the plan's own copy of this command and of made-up paths in tests. If another line shows, read it: a made-up path in a test that checks such a path is cut (`/Users/somebody/...`) is fine. A real home folder, a person's name, a person's address or a private repository's name is a fault: take it out and say so in your report.

- [ ] **Step 10: All four suites.** The Python suite takes about 13 minutes: run it in the background with its output in a file, wait for it to end, and read the result. No pipe to `tail` before a commit: a pipe hides a failing exit code.

```bash
node tests/editor_filters.test.mjs
node tests/editor_prompts.test.mjs
node tests/parse_feature_cell.test.mjs
LOG=$(mktemp); python3 -m unittest discover -s tests -p "*_test.py" > "$LOG" 2>&1; echo "exit $?"; tail -5 "$LOG"
```

Expected: `all assertions passed` three times, then `exit 0` and `OK`. Tests skipped for want of `sandbox-exec`, `ps` or `node` mean the run did not check what it should: say so, and do not mark the step done.

- [ ] **Step 11: Commit.** Two commits, by path: the walk, then the release.

```bash
git add -- tests/new_product_backlog_factory_isolation_test.py
git commit -m "test(factory): the isolation walk carries the plain words to the brief, the cards and the build" -m "- the groom and the questions run each write one part that is not well-formed: it is left out
  and counted, and the rest reaches the row, the brief, the status and the build's input" -m "Co-Authored-By: YOUR MODEL NAME <noreply@anthropic.com>" -- tests/new_product_backlog_factory_isolation_test.py
```

```bash
git add -- .claude-plugin/plugin.json .claude-plugin/marketplace.json README.md CLAUDE.md skills/new-product-backlog/SKILL.md docs/superpowers/specs/2026-12-25-factory-asks-design.md
git commit -m "feat(factory): questions, review cards and alerts in plain words (0.21.0)" -m "- a question before a build is in everyday words with its exact meaning beside it; the brief,
  the build and the review get both
- a review card says what the factory suggests and what Accept does; an alert says what
  happened, what it means and what to do, the same on every surface
- the first questions run or groom that writes one of the new texts moves a project's backlog
  file to schema version 10: upgrade every copy of the plugin together and restart the editors" -m "Co-Authored-By: YOUR MODEL NAME <noreply@anthropic.com>" -- .claude-plugin/plugin.json .claude-plugin/marketplace.json README.md CLAUDE.md skills/new-product-backlog/SKILL.md docs/superpowers/specs/2026-12-25-factory-asks-design.md
```

```bash
git status --short
```

Expected: nothing of this plan's files is left.

- [ ] **Step 12: Hand over.** The controller pushes. Say in your report what is left for the maintainer, as the spec's "The trial" has it:

1. Upgrade every copy of the plugin on the computer (the installed plugin, and a clone a launchd job runs from) before the next groom or questions run, and restart every running editor: the first of the new texts moves the backlog file to schema version 10.
2. Read the next three real questions and the next review card: could they decide from it, and is there a word they would not use? Open "Exact meaning" and see that it says the same. The `dropped` of the `questions-listed` and `groomed` events says how much was left out.
3. Look at one decision message on Telegram: the line on why it matters stands before the question.

---

## Settled while planning

Part 2, written with its plan (`docs/superpowers/plans/2026-12-25-factory-asks-part-2.md`).
These decide what the spec's Part 2 leaves open, and override it where they differ.

1. **No validator requires a new field.** `detail`, `says`, `notice` and the groom's `ask`
   are in the result schemas as bare types. `questions_validate` and `groom_validate`
   report no problem for them, whatever they hold. `asks.kept_entry` and `asks.kept_groom`
   leave out what is not well-formed before the row is written, and core stays strict
   about what is stored. The `questions-listed` and `groomed` events count what was left
   out (`dropped`, only when it is above 0). Why: a questions run or a groom that passes
   today must still pass, and the CLI enforces a limit it is given (measured on
   2026-12-25).
2. **A `detail` that is left out is still read for a door word.** `questions_next`
   matches the raw string against the door list first, and a match sets the stored
   entry's `irreversible` to true. That also turns an entry the screen would have assumed
   into a question. It is stricter, never looser, and happens only when a `detail` is left
   out. Why: nothing a model wrote may take a door away, and leaving out the one text that
   named it would.
3. **The run is asked for `says` and `notice` on every entry**, since code or the screen
   can turn any entry into an assumption. They are read wherever an assumption is made.
   The prompt asks for the voice in `answer` too. Why: the operator reads the `answer` in
   every assumption that has no `says`.
4. **An assumption without a `notice`, or with `notice` `user` and no `says`, is counted
   with the engineering choices.** Nothing is hidden: the count is shown, and the tab's
   fold and `--full` list every one. One with no `says` is shown as its question and its
   answer (`asks.joined`). The two lists are headed "What users will notice ({n})" and
   "Engineering choices ({n})".
5. **The screen changes in its prompt only.** `screen.md` names the three fields as data
   and says to read `detail` for the exact meaning when it compares a question with a
   precedent. It gets no `{voice}` line and writes nothing an operator reads.
6. **`detail` in the brief** is the end of the record's own line: ` Detail: <detail>`.
   A record without one gives today's line exactly, and no hash moves.
7. **The build's prompts do not change.** `build.md`, `build_full.md` and the build
   agents' prompts stay pinned to `tests/fixtures/prompts_0_18_1/`. The build gets
   `detail` as a key of its input and in the brief's lines. `review.md` names it. One
   function (`decisions.given`) makes what the build and the review are given, and it never
   holds `says` or `notice`.
8. **In the pull request's detail** a decision or an assumption with a `detail` has one
   more line under it, `Detail: <detail>`. Each line there is a bullet, and a bare text
   would read as one more decision. The ask's counts count records, so a section can hold
   more lines than its count. A question that ends with a question mark is joined to its
   answer by one space and no colon (`asks.joined`), on GitHub, in the tab's detail and in
   `--full`. The choices the build made are joined the same way.
9. **Why a decision waits** is one of these sentences (`asks.WAITS`), chosen by one
   function in Python (`decisions.waits_text`), with the tab's `dxDeadlineText` beside it
   under the wording test:

   | Key | Sentence |
   |---|---|
   | `on` | If you do not answer by {when}, the factory goes with {label}. |
   | `on-passed` | The time to answer has passed. The factory goes with {label} the next time it runs. |
   | `on-stopped` | The time to answer has passed. The factory goes with {label} once it is running again. |
   | `report` | This waits for your answer. The factory chooses nothing by itself in this project. Left to itself it would go with {label} at {when}. |
   | `report-passed` | This waits for your answer. The factory chooses nothing by itself in this project. Left to itself it would have gone with {label} by now. |
   | `waits` | This waits for your answer. Nothing is chosen for you. |
   | `doubted` | An earlier answer of yours may fit here, but the factory is not sure it does. This waits for your answer. |
   | `door` | This one waits for you, with no deadline: it was flagged as possibly hard to undo because of {cause}. |
   | `door-stated` | This one waits for you, with no deadline: the factory judged that it may be hard to undo. |
   | `door-plain` | This one waits for you, with no deadline: it was flagged as possibly hard to undo. |

   `{cause}` is the row's flag record said as Part 1 says it (`asks._cause`). No sentence
   says that something cannot be undone: code knows only that a flag matched. A decision
   on an item that is not waiting at its questions (put there by hand, or being worked
   on) takes the `waits` sentence. On Telegram a decision with no buttons, and a flagged
   one never has any, ends with "Answer in the Decisions tab." after its sentence. Items
   25 and 26 say more about which sentence is chosen.
10. **A review card's headline is always code's.** The groom's `proposes` and `why` stand
    under it, and only on a card whose headline reason is a groom's. Why: Accept acts on
    the verdict, not on a model's sentence. A card with several reasons takes its headline
    from the first of them in `CARD_ORDER`; the others' headlines are notes. The order is
    `too-many-questions`, `build-blocked`, `groom-done`, `groom-retire`, `groom-split`,
    `groom-merge`, `groom-report`, `groom-pending`, `triage-not-evaluated`,
    `triage-sent-back-again`, `triage-send-back`, `triage-report`.
    The two that cannot be accepted come first, then the verdicts that end the item, then
    the suggested changes. `triage-report` is last and never a note, because it says no
    more than that the card waits. A card none of whose reasons is known is headed
    "This item needs your decision before the factory goes on."
11. **The cards' sentences** (`asks.CARDS`; `{id}`, `{n}` and `{target}` are code's):

    | Reason | Headline | If you accept |
    |---|---|---|
    | `groom-report` | The factory suggests changes to this item and has not made them | The changes below are made to {id}, and it goes on to be built the way you choose. |
    | `groom-pending` | The factory suggests changes to this item that need your go-ahead | The changes below are made to {id}, and it goes on to be built the way you choose. |
    | `groom-done` | The factory thinks this is already built | {id} is closed as already done. Nothing is built. |
    | `groom-retire` | The factory suggests dropping this item | {id} is closed. Nothing is built. |
    | `groom-split` | The factory suggests splitting this into {n} items | {id} is closed and {n} new items take its place, with its priority and what it depends on. |
    | `groom-merge` | The factory thinks this repeats {target} | {id} is closed and noted on {target}. Items that depend on {id} will depend on {target}. |
    | `triage-report` | The factory has looked at this item and waits for your go-ahead | {id} goes on to be built the way you choose below. |
    | `triage-not-evaluated` | The factory could not work out how to handle this item | {id} goes on to be built the way you choose below. |
    | `triage-send-back` | The factory thinks this item is not ready to be built yet | {id} goes on to be built anyway, the way you choose below. |
    | `triage-sent-back-again` | The factory still thinks this item is not ready to be built | {id} goes on to be built anyway, the way you choose below. |
    | `too-many-questions` | This item is too open to build: it would need more than five answers from you | (none: it cannot be accepted) |
    | `build-blocked` | Building this stopped on a question the factory could not settle | (none: it cannot be accepted) |

    `{n}` is "several" when the parts cannot be used, and `{target}` is "another item" when
    none is named. Each "If you accept" sentence is true of `intake._accept`'s own branch
    for that card. Accept makes the pending changes itself, so `groom-pending` says what
    `groom-report` says. `triage-report` does not say that the item is ready to be built,
    because its route may ask for answers first. Where Accept is refused for the item as it
    is now, the sentence is left out and the last note says why.
12. **The cards' notes** (`asks.CARD_NOTES`):

    | Key | Case | Sentence |
    |---|---|---|
    | `split-flag` | a flag passed on by a split | This work was flagged as possibly hard to undo{cause}. Each new item carries a note of that flag. |
    | `merge-flag` | a flag passed on by a merge | This work was flagged as possibly hard to undo{cause}. {target} gets a note of that flag. |
    | `refused-flag` | a flag that refuses the accept | {id} cannot be accepted this way: it was flagged as possibly hard to undo{cause}, and a flag on it cannot be passed on here. Send it back or remove it. |
    | `too-many-questions` | too many questions | Send it back with a note that makes it specific, or remove it. |
    | `build-blocked` | a build that stopped on a question | Send it back with a note that answers the question, or remove it. |
    | `parts` | a split whose parts cannot be used | The suggested items cannot be used as they are. Send it back or remove it. |
    | `changed` | a split of an item that changed since | {id} has changed since the factory looked at it. Have it looked at again, or remove it. |
    | `changed-text` | a new name or description for an item that changed since | {id} has changed since the factory looked at it, so the suggested name or description cannot replace what is there now. Accept it without the changes, have it looked at again, or remove it. |
    | `no-basis` | a split with no record of what the groom read | The factory kept no record of what {id} said when it looked at it. Send it back or remove it. |
    | `no-target` | a repeat with no other item named | The factory did not say which other item this repeats. Send it back or remove it. |
    | `nothing` | nothing to accept yet | There is nothing to accept for {id} yet. Send it back or remove it. |
    | `no-plan` | no plan for building it yet | The factory has not yet worked out how to build {id}. Send it back or remove it. |

    `{cause}` brings its own space and brackets, " (<the cause>)", and is left out when no
    cause is on record. In `refused-flag` it is also left out when the item has two flags
    and one of them can be passed on, because the plan names only the first. The flag notes
    speak of a note and not of a flag that is kept: a flag found only by a path is written
    down on a part or a target, but is not always found there again. `no-target` covers an
    item that names itself.

    `intake.door_sentence` and the refusals `_accept` raises keep their texts: the first is
    what the flag check reads in the notes, the second is the command line's.
13. **The card's selector and tag.** The selector shows "The factory merges it", "You
    merge it" and "Ask me questions first" for `hands-off`, `operator-merges` and
    `needs-decisions`; the values sent do not change. The Ready table uses the same three,
    under the heading "How it goes on", and "not chosen yet" for an item with no route on
    record. The tag that names the groom's verdict goes. The form that disputes an
    assumption shows its stored question ("You are answering: <question>") and its `detail`
    before it is sent.
14. **The alerts** (`asks.ALERTS`). Nineteen kinds, everything the status record holds as
    a standing state:

    | Kind | Sentence |
    |---|---|
    | `hold-login` | The factory has paused itself because it could not use its Claude login ({detail}). Nothing is built until it can. If you are logged out, run claude and type /login. |
    | `hold-limit` | The factory has paused itself because the plan's usage limit was reached. |
    | `hold-start` | The factory has paused itself because it could not start Claude on this computer ({detail}). If it keeps happening, run factory doctor. |
    | `hold-service` | The factory has paused itself because it could not get an answer from Claude's service ({detail}). |
    | `hold-model` | The factory has paused itself because the model it is set to use{model} cannot be used: {detail}. Choose another model in the settings, then run factory resume. |
    | `hold-api-billing` | The factory has paused itself because its work would be charged to an API key and not to your plan. Nothing is built until that is fixed. Then run factory resume. |
    | `hold-overage` | The factory has paused itself because its work started to spend extra-usage credits. Nothing is built until you have decided about that. Then run factory resume. |
    | `hold-connectors` | The factory has paused itself because a run loaded tools it was not given: {detail}. Nothing is built until they are gone. Then run factory resume. |
    | `hold-unverified` | The factory has paused itself because it could not confirm that its last run kept to its rules: {detail}. Nothing is built until you have checked. Then run factory resume. |
    | `hold-other` | The factory has paused itself: {detail}. Nothing is built until it is fixed. Then run factory resume. |
    | `parked` | {id}{name} has stopped: {doing} failed {times}. Last problem: {reason}. Send it back with a note, or take it out of the factory. |
    | `parked-other` | {id}{name} has stopped: {reason}. Send it back with a note, or take it out of the factory. |
    | `commit` | The factory could not save its changes to git: {reason}. Nothing is lost; the changes wait until a commit works. |
    | `merge` | The factory could not finish its work on pull requests: {reason}. It tries again by itself. |
    | `not-now` | {opening} for now: {detail}. It starts again by itself once that is gone. |
    | `main-behind` | Your copy of the main branch is {count} behind the remote copy, and the factory could not bring it up to date: {reason}. Building does not wait for this: it starts from the remote copy. |
    | `stopped` | The factory is stopped: {by} stopped it. Nothing runs until you resume it. |
    | `stopped-everywhere` | Every factory on this computer is stopped: {by} stopped them. Nothing runs until you resume them. |
    | `off` | The factory is switched off for this project. Nothing runs until it is switched on. |

    Some marks are optional. `{model}` in `hold-model` is " (<model>)", or nothing when no
    known model is named. `{name}` is a space and the item's name, at most 80 characters
    (`asks.NAME_SHOWN`), or nothing, so a stopped item is named as "BL-012 Export the
    history has stopped". `{times}` is "once" or "<n> times". `{count}` is "1 commit",
    "<n> commits", or "some way" when git could not count. `{by}` is "a command", "the
    Factory tab", "a Telegram message" or "a stop file". A missing reason or detail reads
    "no reason was recorded". A kind nobody knows reads "Something about the factory needs a look. Run factory doctor."

    The four pauses the factory ends by itself (`hold-login`, `hold-limit`, `hold-start`,
    `hold-service`) add clauses (`asks.ALERT_CLAUSES`): `again` first, when the time of the
    next try is known, then at most one of the others:

    | Clause | When | Text |
    |---|---|---|
    | `again` | the time of the next try is known | It tries again by itself after {next}. |
    | `item` | an item's run raised it on a known model | It happened while working on {item} with the model {model}. To go on without that item, run factory leave {item}, then factory resume. Choosing another model for it and then factory resume works too. |
    | `item, no model` | an item is named and no known model | It happened while working on {item}. |
    | `job` | the daily job's run raised it on a known model | It happened while {job} with the model {model}. To go on without that, set stages.{name}.mode to "off" in factory/config.json or choose another model for it, then run factory resume. |
    | `model` | it was raised on a known model, by neither | It happened with the model {model}. To try again now, run factory resume. |
    | `login` | `hold-login` with no known model | To check now, run factory doctor with --probe. |

    `{doing}`, and `{job}` in the clause for the daily job, are the stage in everyday
    words (`asks.STAGE_WORDS`): groom "checking it against the code", triage "working out
    how to build it", questions "listing what needs an answer", screen "sorting its
    questions", decide "waiting for your answers", build "building it", verify "testing
    it", review "reviewing it", merge "merging it", docs "writing its documents",
    prioritize "putting the backlog in order"; any other is "working on it". `{opening}`
    is "Nothing is being built", "Nothing is being tested", "Nothing is being reviewed"
    for build, verify and review, and "Nothing new is being started" for any other stage.

    Each sentence is true of the code that raises the state. `hold-login` says that the
    login could not be used, not that it has expired: code sees a refusal, not its cause.
    The limit's pause does not simply end at a time: the factory tries first. `factory
    leave` alone ends no pause, so the clause for an item adds `factory resume`. A pull
    request fault of one item does not stop the others, so `merge` does not say that they
    wait, and it differs from the spec's sentence on purpose: such a fault is not always
    GitHub's. `main-behind` says "the remote copy", because the remote may be another than
    GitHub, and that building does not wait for it.
15. **What an alert fills in is shown as it is.** A hold's `detail`, a parked row's reason
    and a set-aside stage's `detail` are texts code or a tool wrote; they stand inside the
    ready-made sentence, bounded, and are not rewritten in this release. The words test
    covers the templates.
16. **The states that stay as they are:** the launcher not running, a failed last tick, a
    failed login check, a blackout window, waiting for its turn or for budget, idle,
    running, Telegram's own troubles, unpushed commits, an editor's port. They depend on
    the clock or are states of the moment, and are not in `ALERTS`.
17. **Telegram's alert for a hold is the sentence alone.** The sentence says what to do,
    so `HELD_END` is gone. Which holds are sent, each key, the texts at the detail
    `minimal` and the rule for quiet hours do not change. Doctor says the same sentences,
    and what only doctor knows (since when, its own advice, the name of the remote) stands
    beside them. In the digest a sentence is held to 300 characters
    (`factory_notify.FAULT_MAX`), so that a cut never takes one.
18. **Telegram's decision message** gains the decision's context as one line before the
    question, at the detail `full` only, and it is the first thing left out when the
    message is too long (then each `leadsTo`, then the item's name, as today). The detail
    `minimal` is unchanged. This reverses decision 11 of the decisions spec for `full`,
    as Part 2 of this spec says. `detail` is never sent. The digest of a decision gains no
    field, so no message is sent again because of the upgrade.
19. **What a review was not shown, in everyday words** (`asks.WITHHELD_WORDS`, a follow-up
    of 0.20.0). The stored texts stay; the ask's point says:

    | Stored form | In the ask |
    |---|---|
    | `binary: N file(s) git counts as binary, not shown: <names>` | {n} that cannot be read as text ({names}) |
    | `cut: N file(s) with lines cut at 2000 characters: <names>` | the ends of very long lines in {names} |
    | `left out: N file(s) whose diff did not fit in the budget: <names>` | all of {names}: the change was too large to show whole |
    | `left out: N file(s) git took longer than its time limit on: <names>` | all of {names}: {they} took too long to prepare |
    | `left out: N file(s) not diffed within N seconds: <names>` | all of {names}: {they} took too long to prepare |
    | `left out: N file(s) whose name git cannot be given: <names>` | {n} whose {name} could not be read |
    | `left out: N file(s) git gave no diff for that shows the change: <names>` | all of {names}: {their} change could not be shown |
    | `not listed: N more changed file(s), neither listed nor shown` | {more} that {are} not even listed |

    `{n}` is the count with its noun ("1 file", "3 files") and `{more}` the same for "more
    file". The other marks are the singular or the plural by that count: "it" or "they",
    "its" or "their", "name" or "names", "is" or "are". The point's text stays "What it
    missed: {what}. Read those parts yourself before you {verb}." with the parts joined by
    "; ". A stored text is cut at 200 characters, so at that length the last name may be
    half a name: it is left out for "and others", or, when it is the only one, shown with
    "...". A stored text in no known form, or cut before its names, is shown as it is.
20. **A row that would not fit.** When the row with every `detail` would leave less than
    4 KiB free (`questions.DETAIL_ROOM`, for what the screen adds), `questions_next` stores
    it without the details, each read for a door word first. When that is not enough, every
    `says` and `notice` goes too. What is left out is counted in the event's `dropped`. Why:
    with every entry at its limits those two can be what makes the row too large, and a run
    that passes today would then fail. A test builds a result with every text at its limit.
21. **Names and forms.** A board entry's review card is `ask`, its decision card
    `questionsAsk`; the status's list is `alerts`. An option is printed with its stored
    key and `)`: `a) CSV`. Each surface keeps its own form for a decision's deadline (the
    tab UTC, Telegram the configured zone, the command line the stored time). A time inside
    an alert's sentence is in UTC on every surface, with "UTC" written.
22. **Three small follow-ups of 0.20.0 are in this plan** beside item 19:
    `factory prs --full` and `factory decisions --full` print a decision's or an
    assumption's line whole; the test word no code prints is replaced;
    the joint after a question mark (item 8).
23. **The decision card's headline follows the item's stage** (`asks._open_headline`). At
    `decide` it is "One question needs your answer before this can be built" or "{n}
    questions need your answer before this can be built". At any other stage, or with none
    that can be read, it is "One question on this item is still open" or "{n} questions on
    this item are still open". Why: only at `decide` does an item wait for its answers. One
    moved on by hand is built with its question open. The line above the assumptions is
    "The factory will go ahead on these unless you say otherwise".
24. **`says` and `notice` are not copied when the screen chose another option than the
    recommended one.** `detail` is copied always. Why: `says` describes the option that was
    not taken, and would tell the operator something the factory will not do. A disputed
    assumption's `detail` goes onto the decision it becomes; its `says` and `notice` do not.
25. **What a flag on the row changes in the sentence.** A reversible decision at `decide`
    on a row with a recorded flag gets a door sentence at once. Why: no default is taken
    there, so "the factory goes with" would be untrue until the next tick closes the
    decision. A cause is named only when the row's flag is the one the decision names;
    otherwise the sentence is `door-plain`. Why: a decision can be flagged through a word of
    its own while the row's record speaks of another flag, or of none.
26. **Who says a sentence that depends on the time.** Each sentence comes with `clock`.
    When it is true the tab words the line itself (`dxDeadlineText`) and again as time goes
    by; when it is false the tab shows the sent text, because only Python knows a flag's
    cause. Before the deadline the `on` sentence is also used while the factory is stopped
    or switched off; once the time has passed it is `on-stopped`. `asks.waits` says the
    `waits` sentence for a key nobody knows and for a sentence whose option or time is
    missing.
27. **Shapes the code needed.** `asks.card(item, plan=None, stale=None)`: `stale` is what
    `intake.stale` answered, because Accept refuses a split, or a new name or description,
    on an item that changed since. `asks.alert` and `asks.standing` take an optional last
    argument `most`, the limit of one sentence. `asks.hold_facts(hold)` turns a hold into
    the facts of its sentence. A board entry has `ask` only at `decide`, the only stage at
    which a row keeps a review record. `hold_summary` keeps its argument `cfg` for its
    callers and no longer reads it.
28. **A groom's `ask` that would crowd the row is left out** (`stages._kept_ask`): the row
    must keep 4 KiB free with it (`stages.ASK_ROOM`). Its parts are counted in `dropped`.
    Why: a groom that fits without the ask must not fail because of it.
29. **What is no longer shown:** the stage a parked item was at, in Telegram's alert, when
    its reason does not name it; the details of the `api-billing` and `overage` pauses; the
    `check` of a stage set aside. The state and the events still hold them.
30. **Parked items in the digest and in `factory status`.** The digest keeps one short line
    for each ("BL-015 Stuck: has stopped."), because its own alert told the reason.
    `factory status` prints no line for them, as today; `--json` has them in `alerts`.
31. **The switch of the deadline sentences is one commit, the tab's.** `asks.WAITS` comes
    first, and `factory_notify.DEADLINE_TEXTS` becomes six of its sentences only
    together with the page's `dxDeadlineText`; `DOOR_END` goes in the same commit. Why: the
    wording test ties the two sides.
32. **What `factory decisions` adds to the card.** It keeps its own door check: at `decide`
    a reversible decision of an item that has a door today gets the door sentence, which
    `waits_text` does not see from the item's text (the status asks it on every refresh of
    the tab). It prints a decision's id, and an assumption's number as `index` + 1, because
    `factory decide` takes those. It says the earlier answer a decision was matched with
    ("An earlier answer of yours (D-003) would choose: <label>.") and, with `--full`, where
    an assumption comes from ("Source: <source>." or "No source: the factory assumed it.").
    The tab says the same words. Without `--full` it ends with the command that prints the
    rest ("Full detail: factory decisions <path> <id> --full") when there is more.
33. **Where the decision card is shown.** `questionsAsk` is on every board entry with an
    open decision or an assumption. `factory decisions` lists the items at `decide` and
    `build`, as today. The tab shows the whole card at those two stages. Anywhere else it
    shows the headline and the open decisions, without the "go ahead" line and the
    assumptions, since nothing goes ahead on them there.
34. **When the tab offers Accept.** By its own rules, as today, with one more: a split or a
    repeat whose `ask.accept` is `None` has no Accept, because the server sees a refusal the
    page cannot. In the `changed-text` case `ask.accept` is `None` and the button stays:
    Accept still works with "Without the suggested changes" ticked, and the note says so.
35. **The page's words around a card** are everyday words too. On a review card: "If you
    accept", "What the factory suggests", "How the factory rated it (0 to 2)", "Look at it
    again", "What should the factory look at this time? (1 to 500 characters)", "How it goes
    on", "Choose one", "Choose how it goes on first.", "(suggested)" and "Without the
    suggested changes". On a decision: "Exact meaning" (the closed part) and "What flagged
    it: <name>.". Under "Waiting on you" stands one line by the questions mode:

    | Mode | Line |
    |---|---|
    | `on` | When a question has a time to answer by and you do not answer by then, the factory goes with the answer it suggested. |
    | `report` | The factory chooses nothing by itself in this project. An item goes on only when you have answered its questions or pressed Continue. |
    | `off` | The factory asks no new questions in this project. What is here was asked before. |

    The health area is labelled "Paused" for a hold and "Changes are not saved to git" for
    a refused commit, and the parked items stand under "Stopped".
36. **Sentences the page adds by itself**, beside the server's:
    - a repeat whose target was closed or deleted since: "<id> is not in the backlog: send
      this item back to be looked at again, or remove it.", or "<id> <name> is <status>: it
      is no longer open. Send this item back to be looked at again, or remove it.";
    - a flag on a card with a choice of how it goes on: "This was flagged as possibly hard
      to undo (<cause>), so the factory will not merge it by itself.";
    - both stops at once: "Every factory on this computer is stopped too (by <who>). Resume
      ends both.";
    - a set-aside stage not looked at lately: "Not checked since <time>.", or "Not checked
      for a while.";
    - above the stopped items: "A stopped item still counts towards the number of items the
      factory takes on, until you send it back (with a note that says what to change) or
      remove it."
37. **Factory words that remain, as records and not as asks:** the line after a review card
    is settled ("accepted, route hands-off, now at build"), the two shares ("Groom verdicts
    accepted unchanged", "Routes accepted unchanged") and the stage names on the board. The
    note the button "Look at it again" sends still starts "Groom again: ", because it is the
    next groom's input.
38. **Stated limits.** Accept refuses a split with a part that says nothing outside a
    planted brief, and the card does not see that. After a merge gave an item a flag,
    Telegram's message names the old deadline until the next tick closes the decision and
    replaces the message. An item that gained a flag through an edit of its text is in the
    same case, and there the tab names the old deadline too. No default is applied in
    between.
