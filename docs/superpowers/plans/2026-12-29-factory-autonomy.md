# Factory: merging by risk and hands-free projects: implementation plan

> **For agentic workers:** built inline by the session that wrote the spec, with
> superpowers:executing-plans and test-first per task. Steps use checkbox syntax.

**Goal:** the factory merges by a rated risk up to a level the project chooses, watches each deploy,
and can settle by itself what it otherwise asks before a build.

**Architecture:** a pure module `factory_risk.py` turns the review's rating and the row's facts into
one level with its reasons; `factory_merge.gates` reads it. `factory_deploy.py` turns the workflow
runs of the base branch into one state, asked by the merge step before a merge. `factory_settle.py`
answers waiting cards through `factory_intake.review`, as the operator's Accept does.

**Tech stack:** Python 3 standard library, ES5-flavoured page script, no dependencies.

**Spec:** `docs/superpowers/specs/2026-12-29-factory-autonomy-design.md`.

## Global constraints

- With `merge.upTo` `kinds` and `decisions.settledBy` `operator` every prompt is byte for byte that
  of 0.27.1 and every gate answers as it did.
- No model starts anywhere new. Git and `gh` only outside `core.write_lock`.
- A sentence an operator reads holds none of `factory_asks.FACTORY_WORDS`.
- The rating never fails a review; malformed is "not rated", which is high.
- Schema version 15; each older check keeps its own index.
- Three version fields together: 0.28.0. The CLI gets 1.12 (`factory go-on`).
- No test starts a model, reaches GitHub or uses the real machine folder.

## Tasks

- [x] **1. Records and settings.** `core.py`: `RISK_LEVELS`, `RISK_WHY_MAX` 300, `reviewed.risk`
  `{level, why, cleared?}`, `reviewed.carried`, `triage.chosen`, `retried`, the answer `factory`,
  the reason `risk`, `AUTONOMY_SCHEMA_VERSION` 15 and `_needs_version_15`. `schema/*.json` the same.
  `factory_store.py`: `MERGE_LEVELS`, `merge.upTo`, `merge.deployWaitMinutes`,
  `decisions.settledBy`; `merge_level(cfg)` -> `kinds|low|medium|high`; `factory_settles(cfg)` ->
  bool. Tests: core, schema, store.
- [x] **2. The rating.** `factory_risk.py`: `kept(value)` -> record or None;
  `raised(item, cfg)` -> list of keys of section 2; `rated(item, cfg)` -> `{"level", "said",
  "why", "raised"}`; `over(item, cfg)` -> bool. Prompt text `factory_prompts/autonomy.md` at the
  lines `{risk}` of `review.md`; `stages.filled(..., risk=, settles=)`. The review's schema gains
  `risk` only when asked. Tests: a new module `new_product_backlog_factory_risk_test.py`, review.
- [x] **3. The gates.** `factory_merge.gates` by `merge_level`; `triage.chosen` written by
  `intake._accept`; an unfinished escalation sent back once at `high`. Tests: a table of every level
  and rating, and `kinds` compared with a kept copy of the old function.
- [x] **4. Main moved.** `decide` gives `{"do": "back", "moved": True}`; `build.MOVED_PREFIX`,
  `build.is_replayable`; the replay keeps the review for an equal patch (`carried`); the review's
  shortcut goes on to merge. Tests: merge, build, review.
- [x] **5. The deploy.** `factory_deploy.py`: `read(slug, branch)`, `judge(runs, watch, ignored,
  now)`; `_Step` asks it once before a merge and after a merge of its own;
  `state["deploy"]`; `factory.go_on(path, by)`. Tests: a new module
  `new_product_backlog_factory_deploy_test.py`, merge, ops.
- [x] **6. Settling.** `decisions.build` and `_apply` answer by `factory`; `factory_settle.step`
  in the tick, after the runs and before anything is sent; the build and questions prompts at
  `{settles}`. Tests: a new module `new_product_backlog_factory_settle_test.py`, decisions.
- [x] **7. Words.** `factory_asks` (the rating's point, the alerts, who settled), the digest, the
  command line, doctor, the weekly note's reasons. Tests: asks, notify, cli, install, note.
- [x] **8. The page.** The settings and the hands-free button, "Go on merging", "Settled by the
  factory". Tests: settings, `editor_prompts.test.mjs`, server; seen in headless Chrome.
- [x] **9. The walks** of the isolation test, the documents, an independent review of the whole
  change, the release.
