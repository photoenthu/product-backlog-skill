# Auto-prioritize + self-committing editor Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add an `auto-prioritize` template skill, an editor tab to review its proposed priority changes, a learnings store fed by the operator's disagreements, and a server that commits the editor's own files.

**Architecture:** All deterministic logic lives in two new pure-stdlib plugin modules: `prioritize.py` (scoring, bucketing, proposal, learnings, goals) and `gitsync.py` (batched, path-limited commits). `backlog.py` and `server.py` are thin callers. The template skill is a `SKILL.md` that calls three new CLI subcommands. The editor gains a second tab, a header button, a "Why?" modal and a commit readout.

**Tech Stack:** Python 3.9+ stdlib only; vanilla ES5-flavoured JS in one HTML file; `unittest`; `node:assert`.

**Spec:** `docs/superpowers/specs/2026-12-05-auto-prioritize-design.md`

## Global Constraints

- Pure stdlib on both sides. No `pip install`, no `npm install`.
- Python is the only writer of `product-backlog.json`; every change goes through `core.edit_item` + `core.save`.
- `gitsync.py` commits **only by explicit path**. Never `git add -A`, `git add .`, or `git commit -a`. Never pushes. Never `--no-verify`.
- `editor.html`: DOM only through `h()` / `textContent`, never `innerHTML` with data. `function () {}` not arrows, 2-space indent. Sentinel blocks must be self-contained.
- Skill frontmatter: no `": "`, no `" #"`, no trailing `:` inside the unquoted description; `name` equals the directory name.
- Clipboard prompt, verbatim: `Run the /auto-prioritize skill.`
- Defaults, verbatim: critical max 10%, high max 25%, low min 20%; weights goalAlignment 5, urgency 3, leverage 2; thresholds critical ≥ 8.0, high ≥ 6.0, medium ≥ 3.5; commit delay 15 s.
- Version: `0.10.0` → `0.11.0` in `plugin.json` `version`, `marketplace.json` `metadata.version`, and `marketplace.json` `plugins[0].version`. CLI `__version__` `1.0` → `1.1`.
- Commit after each task. Push **once**, at the end, with the version bump: `main` is the release channel and must not carry a half-built feature under the old version.
- Before the push, all four suites pass:
  `node tests/editor_filters.test.mjs && node tests/editor_prompts.test.mjs && node tests/parse_feature_cell.test.mjs && python3 -m unittest discover -s tests -p "*_test.py"`

## File Structure

| File | Responsibility |
|---|---|
| `skills/new-product-backlog/scripts/prioritize.py` (new) | Paths, atomic IO, goals, learnings, score validation, bucketing, proposal, staleness, decisions, UI state |
| `skills/new-product-backlog/scripts/gitsync.py` (new) | `Committer`: record lines, debounce, path-limited commit, holds, status |
| `skills/new-product-backlog/scripts/backlog.py` | Three `prioritize-*` subcommands; `serve --no-commit --commit-delay` |
| `skills/new-product-backlog/scripts/server.py` | New routes; calls `committer.note()` after every write |
| `skills/new-product-backlog/templates/editor.html` | Tabs, header button, prioritize view, Why modal, git readout, three sentinel helpers |
| `templates/backlog-helpers/.claude/skills/auto-prioritize/SKILL.md` (new) | The skill |
| `templates/backlog-helpers/.claude/backlog-helpers.yml` | `prioritization:` block |
| `tests/new_product_backlog_prioritize_test.py` (new) | `prioritize.py` and its CLI |
| `tests/new_product_backlog_gitsync_test.py` (new) | `gitsync.py` against real temp repos |
| `tests/new_product_backlog_server_test.py`, `tests/backlog_helpers_templates_test.py`, `tests/editor_prompts.test.mjs` | Extended |
| `README.md`, `CLAUDE.md`, `templates/backlog-helpers/README.md`, `skills/new-product-backlog/SKILL.md`, `.claude-plugin/*.json` | Docs and version |

---

### Task 1: `prioritize.py`

**Files:**
- Create: `skills/new-product-backlog/scripts/prioritize.py`
- Test: `tests/new_product_backlog_prioritize_test.py`

**Interfaces (produced; later tasks rely on these exact names):**

```python
OPEN_STATUSES = ("new", "pending")
DEFAULT_SETTINGS = {"criticalMaxPct": 10, "highMaxPct": 25, "lowMinPct": 20,
                    "weights": {"goalAlignment": 5, "urgency": 3, "leverage": 2}}

goals_path(backlog_path) -> Path        # <D>/outcome-goals.md
proposal_path(backlog_path) -> Path     # <D>/auto-prioritize/proposal.json
learnings_path(backlog_path) -> Path    # <D>/auto-prioritize/learnings.json
gitignore_path(backlog_path) -> Path    # <D>/auto-prioritize/.gitignore
owned_paths(backlog_path) -> list[Path] # backlog, goals, learnings, gitignore

read_goals(backlog_path) -> str                 # "" when missing
write_goals(backlog_path, text) -> None
load_learnings(backlog_path) -> dict            # empty shape when missing
load_proposal(backlog_path) -> dict | None
save_proposal(backlog_path, proposal) -> None   # creates dir + .gitignore
normalize_settings(settings: dict | None) -> dict        # raises BacklogError
validate_scores(scores, data) -> list[str]
build_proposal(data, scores, settings=None, now=None) -> dict
annotate_stale(proposal, data) -> dict          # copy; sets stale/staleReason, before/after
context(backlog_path, data) -> dict
add_event(backlog_path, *, source, item_id, item_name, frm, proposed, to, reason, now=None) -> dict
record_manual_change(backlog_path, data, item_id, frm, to, reason, now=None) -> dict
add_principle(backlog_path, text, from_events=(), now=None) -> dict
delete_learning(backlog_path, learning_id) -> None
decide(backlog_path, data, accept_ids, rejections, now=None) -> dict  # {applied, skipped, rejected}; saves backlog itself
state(backlog_path, data, root=None) -> dict    # {goals:{text,path}, proposal, learnings}
```

All failures raise `core.BacklogError`. All files are written with a temp file plus `os.replace`.

**Bucketing, exactly:**

```python
own[i]  = round((wg*goalAlignment + wu*urgency + wl*leverage) / (wg + wu + wl), 2)
eff[i]  = max(own[i], max(eff[d] for d in open items that depend on i))   # liftedBy = that d
rank    = sorted(open ids, key=(-eff, -len(transitive open dependents), -own, numeric id))
level   = "critical" if eff >= 8.0 else "high" if eff >= 6.0 else "medium" if eff >= 3.5 else "low"
ccap, hcap, lfloor = max(1, n*cmax//100), max(1, n*hmax//100), n*lmin//100
walk rank top-down: critical over ccap -> high (capped); high over hcap -> medium (capped)
walk rank bottom-up: until low count >= lfloor, set non-low items to low (floored)
```

- [ ] **Step 1: Write the failing tests.** One `unittest` file. Classes and cases:
  - `ScoreTest`: default weights (9,6,7 → 7.7); custom weights; rounding to 2 places.
  - `LiftTest`: blocker inherits a dependent's score and `liftedBy`; three-deep chain; a shipped dependent does not lift.
  - `BucketTest`: thresholds at 8.0 / 6.0 / 3.5; critical ceiling cascades into high and sets `capped`; high ceiling cascades into medium; low floor sets `floored`; `lowMinPct: 0`; backlogs of 1, 3 and 5 items.
  - `InvariantTest`: for 40 seeded random acyclic graphs (`random.Random(seed)`), no open item sits below an open item that depends on it, and the ceilings and floor hold.
  - `ValidateScoresTest`: missing id, duplicate id, unknown id, closed id, score 11, score 7.5, score `True`, empty rationale, 301-character rationale, non-dict input.
  - `ProposalTest`: `changes` only lists moved items; `unchanged` lists the rest; `before`/`after` counts; closed items ignored; `save_proposal` creates `.gitignore` containing `proposal.json`.
  - `StaleTest`: changed priority, closed item, deleted item; `before` is recomputed from current data.
  - `LearningsTest`: missing file shape; ids `L-001`, `L-002`; a deleted id is not reused; `add_principle` marks events distilled; unknown event id raises and writes nothing; `delete_learning` for both series; unknown id raises; corrupt JSON raises naming the file; `record_manual_change` rejects an unknown item, a bad priority and `frm == to`.
  - `DecideTest`: accept changes the backlog on disk; reject with and without a reason writes an event; stale accept is skipped and dropped; an id not in the proposal raises and writes nothing; an id in both lists raises; proposal deleted when empty, kept when changes remain; no proposal raises.
  - `GoalsTest`: missing → `""`; round trip; file created with parent present.
  - `ContextTest`: keys present; only open items; `dependents`; only undistilled events.
- [ ] **Step 2: Run them, expect failure.** `python3 -m unittest tests.new_product_backlog_prioritize_test -v` → `ModuleNotFoundError: No module named 'prioritize'`.
- [ ] **Step 3: Implement `prioritize.py`** to the interfaces above.
- [ ] **Step 4: Run them, expect pass.**
- [ ] **Step 5: Commit.** `git add` the two files; `feat(prioritize): scoring, bucketing, proposal and learnings core`.

### Task 2: CLI subcommands

**Files:**
- Modify: `skills/new-product-backlog/scripts/backlog.py` (docstring, `build_parser`, `main`, `__version__`)
- Test: `tests/new_product_backlog_prioritize_test.py` (class `CliTest`), `tests/backlog_helpers_templates_test.py` (class `AutoPrioritizeContractTest`)

**Interfaces:**
- Consumes: Task 1.
- Produces:
  - `prioritize-context <path>` → JSON of `prioritize.context`.
  - `prioritize-propose <path> --scores FILE [--critical-max N --high-max N --low-min N --weights G,U,L]` → writes the proposal; stdout starts `ok:`; exit 1 with one problem per stderr line on invalid scores.
  - `prioritize-learn <path> --principle TEXT [--from L-001,L-002]` → stdout `P-NNN`.

- [ ] **Step 1: Failing tests.** `CliTest`: context prints valid JSON with the expected keys; propose writes `proposal.json` and prints `ok:`; propose with a missing id exits 1, names the id on stderr and writes nothing; `--weights 1,0,0` changes the result; `--weights 1,2` exits 1; learn prints `P-001` and marks events distilled; learn with an unknown event exits 1. `AutoPrioritizeContractTest`: build a backlog with the real CLI (`add`), call `prioritize-context`, score every returned item, call `prioritize-propose`, and assert the proposal file's top-level keys (`version`, `changes`, `unchanged`, `before`, `after`, `settings`, `openCount`) and each change's keys.
- [ ] **Step 2: Run, expect failure** (`invalid choice: 'prioritize-context'`).
- [ ] **Step 3: Implement.** Add the three subparsers and handlers; bump `__version__` to `1.1`; extend the module docstring.
- [ ] **Step 4: Run, expect pass.**
- [ ] **Step 5: Commit.** `feat(cli): prioritize-context, prioritize-propose, prioritize-learn`.

### Task 3: `gitsync.py`

**Files:**
- Create: `skills/new-product-backlog/scripts/gitsync.py`
- Test: `tests/new_product_backlog_gitsync_test.py`

**Interfaces (produced):**

```python
build_message(lines: list[str]) -> tuple[str, str]   # (subject, body); body "" for one line

class Committer:
    lock: threading.Lock                              # the server's write lock
    def __init__(self, workdir, owned_paths, delay=15.0, enabled=True): ...
    def note(self, line: str) -> None                 # record + (re)arm the timer
    def flush(self) -> dict                           # commit now; returns status()
    def status(self) -> dict                          # {state, branch, commit, pending, reason}
    def close(self) -> None                           # cancel timer, flush
```

`state` ∈ `clean | pending | held | off`. `flush()` must not be called while holding `lock`.

**Commit procedure, exactly:**

```python
# 1. off: not enabled, or `git rev-parse --show-toplevel` fails in workdir
# 2. held: MERGE_HEAD / CHERRY_PICK_HEAD / REVERT_HEAD / BISECT_LOG / rebase-merge / rebase-apply
#          exists in `git rev-parse --absolute-git-dir`, or `git symbolic-ref -q HEAD` fails
#          -> re-arm at 60 s
# 3. changed = `git status --porcelain -z --untracked-files=all -- <owned>`
#    none -> drop the lines, state clean
# 4. `git add -- <the "??" paths>`; `git commit -m <subject> [-m <body>] -- <changed paths>`
# 5. failure mentioning index.lock -> retry in 5 s, at most 3 times
#    any other failure -> held, reason = first line of stderr, no timer
```

- [ ] **Step 1: Failing tests.** Helper `_repo()` makes a temp git repo with an identity and one base commit. Cases:
  - `test_isolation`: stage `a.py`, modify `b.py`, create untracked `c.py`, change the backlog, `flush()`; the new commit lists only the owned file, and `git status --porcelain` afterwards is exactly `M  src/a.py`, ` M src/b.py`, `?? src/c.py`.
  - `test_untracked_owned_file_is_added`
  - `test_message_single_and_multi_and_dedupe` (through `build_message` and through the real log)
  - `test_nothing_to_commit_drops_lines`
  - `test_ignored_owned_file_is_skipped`
  - `test_proposal_never_committed_gitignore_is` (uses `prioritize.save_proposal`)
  - `test_off_when_not_a_repo`, `test_off_when_disabled` (no git process may run: patch `subprocess.run` to raise)
  - `test_held_during_merge` (write `MERGE_HEAD`), `test_held_on_detached_head`
  - `test_held_on_rejecting_hook` (a `pre-commit` hook that exits 1; reason reported, lines kept, then succeeds once the hook is removed)
  - `test_timer_commits_after_delay` (`delay=0.05`, poll up to 5 s)
  - `test_close_flushes`
  - `test_status_fields`
- [ ] **Step 2: Run, expect failure** (`No module named 'gitsync'`).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run, expect pass.**
- [ ] **Step 5: Commit.** `feat(gitsync): batched, path-limited commits of the editor's own files`.

### Task 4: Server routes and `serve` flags

**Files:**
- Modify: `skills/new-product-backlog/scripts/server.py`, `skills/new-product-backlog/scripts/backlog.py` (`serve` parser + handler)
- Test: `tests/new_product_backlog_server_test.py`

**Interfaces:**
- Consumes: Tasks 1 and 3.
- Produces:
  - `make_handler(path, root=None, committer=None)`; `run_server(path, port=8765, host=HOST, commit=True, commit_delay=15.0)`.
  - `GET /api/prioritize` → `prioritize.state(...)`.
  - `PUT /api/prioritize/goals` `{text}` → state.
  - `POST /api/prioritize/decide` `{accept: [id], reject: [{id, reason}]}` → `{backlog, prioritize, applied, skipped}`.
  - `POST /api/prioritize/learnings` `{itemId, from, to, reason}` → `{learnings}`.
  - `DELETE /api/prioritize/learnings/<id>` → `{learnings}`.
  - `GET /api/git` → status (`{"state": "off", ...}` with no committer); `POST /api/git/commit` → status.
  - `describe_edit(before: dict, after: dict) -> str` (module-level, for the commit line).
  - `serve <path> [--port N] [--no-commit] [--commit-delay SECONDS]`.

- [ ] **Step 1: Failing tests.** New class `PrioritizeRoutesTest` (same fixture as `ServerTest`): GET with nothing present; PUT goals writes the file; decide accept + reject changes the backlog file and the learnings file and returns both; decide with an unknown id is 400 and changes nothing; POST learnings; POST learnings with a bad priority is 400; DELETE learning; DELETE unknown learning is 400; `GET /api/git` is `off` without a committer; unknown POST and PUT routes are 404. New class `ServerCommitTest` (temp git repo + `Committer(delay=3600)`): a `PATCH` then `POST /api/git/commit` leaves `git status --porcelain` empty and the commit subject is `chore(backlog): BL-001: priority medium -> high`; add + discard + delete produce the three expected lines. `DescribeEditTest`: priority and status show values, other fields by name, no change gives `edited`.
- [ ] **Step 2: Run, expect failure** (404s; `make_handler` has no `committer`).
- [ ] **Step 3: Implement.** Route switch in `do_POST`, new `do_PUT`, extend `do_GET` / `do_DELETE`; call `committer.note(line)` inside the lock after each successful save; `run_server` builds the `Committer` and calls `close()` in a `finally`.
- [ ] **Step 4: Run the whole Python suite, expect pass.**
- [ ] **Step 5: Commit.** `feat(server): prioritize and git routes; serve commits the editor's writes`.

### Task 5: Editor

**Files:**
- Modify: `skills/new-product-backlog/templates/editor.html`
- Test: `tests/editor_prompts.test.mjs`

**Interfaces:**
- Consumes: Task 4's routes.
- Produces (sentinel blocks, each self-contained):
  - `prioritizePrompt()` → `"Run the /auto-prioritize skill."`
  - `proposalDecisions(changes, acceptedIds, reasons, sharedReason)` → `{accept: [id], reject: [{id, reason}]}`; `acceptedIds` is an array; stale changes are in neither list; a row's own trimmed reason wins, else the trimmed shared reason, else `""`.
  - `projectedDistribution(before, changes, acceptedIds)` → `{critical, high, medium, low}`; stale changes are never applied.

- [ ] **Step 1: Failing tests** in `editor_prompts.test.mjs`: the exact prompt; it differs from the other three prompts and names only `auto-prioritize`; `proposalDecisions` all-accepted, all-rejected, mixed, own reason beats shared, shared fills blanks, stale omitted, trimming, inputs not mutated; `projectedDistribution` with none accepted equals `before`, with all accepted equals the expected `after`, stale ignored, `before` not mutated; the three new names join the "defined and called" guard.
- [ ] **Step 2: Run, expect failure** (`prioritizePrompt sentinel block not found`).
- [ ] **Step 3: Implement the three helpers; run, expect pass.**
- [ ] **Step 4: Implement the UI.**
  - Markup: a `.tabs` strip after the header; wrap the toolbar and table in `#view-backlog`; add `#view-prioritize` with `#prioritize-root`; `#prioritize-btn` and `#git-status` in `.header-actions`.
  - Tabs: `setView(name)` toggles `hidden`, `aria-selected`, and `location.hash`; boot reads the hash; `hashchange` follows.
  - Data: `loadPrioritize()` (boot, tab switch, window focus, Refresh); `renderPrioritize()` builds goals card, proposal card, learnings card.
  - Decisions: `decide(payload)` posts, then replaces `state.items` and the prioritize state from the response and re-renders both views.
  - Buttons: **Accept all** posts every non-stale id as accepted; **Reject all** opens a shared-reason modal; **Apply selected** posts `proposalDecisions(...)`.
  - Why modal: in `saveModal`, capture the stored priority before the `PATCH`; on success, if editing, the priority changed and the new status is open, call `openWhyModal`. Skip, Escape and scrim-click post an empty reason.
  - Git readout: `refreshGit()` after every write; a 5 s interval that runs only while the state is `pending` or `held`.
- [ ] **Step 5: Run all three Node suites, expect pass.**
- [ ] **Step 6: Commit.** `feat(editor): Auto-prioritize tab, Why prompt and commit readout`.

### Task 6: The template skill

**Files:**
- Create: `templates/backlog-helpers/.claude/skills/auto-prioritize/SKILL.md`
- Modify: `templates/backlog-helpers/.claude/backlog-helpers.yml`, `templates/backlog-helpers/README.md`

**Interfaces:**
- Consumes: Task 2's subcommands; the prompt from Task 5.

- [ ] **Step 1:** Run `python3 -m unittest tests.skill_frontmatter_test`; note it passes with six template skills.
- [ ] **Step 2:** Write `SKILL.md` with the nine steps and the rubric from the spec. Frontmatter description without `": "`, `" #"` or a trailing colon.
- [ ] **Step 3:** Add the `prioritization:` block to the yml, between `grooming:` and `escalation:`; change "six" to "seven" in its header comment.
- [ ] **Step 4:** Update the templates README: skill list, install commands, the profile table, `outcome-goals.md`.
- [ ] **Step 5:** Run the frontmatter test and the templates test, expect pass.
- [ ] **Step 6: Commit.** `feat(templates): auto-prioritize skill`.

### Task 7: Docs and version

**Files:**
- Modify: `skills/new-product-backlog/SKILL.md`, `README.md`, `CLAUDE.md`, `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`

- [ ] **Step 1:** `SKILL.md`: subcommands, routes, the tab, the prompt row, the three files, the self-commit behaviour and the two `serve` flags; remove any instruction to offer committing editor edits.
- [ ] **Step 2:** `README.md`: the feature and the tree. `CLAUDE.md`: seven template skills; `prioritizePrompt()` ↔ `/auto-prioritize`; `prioritize.py` owns the formats; `gitsync.py` commits by explicit path only.
- [ ] **Step 3:** Bump the three version fields to `0.11.0`; extend the descriptions. Run the sync check from `CLAUDE.md`.
- [ ] **Step 4: Commit.** `docs: auto-prioritize and the self-committing editor; bump to 0.11.0`.

### Task 8: End-to-end verification and push

- [ ] **Step 1:** Run all four suites.
- [ ] **Step 2:** In a temp git repo: build a backlog with the CLI, generate a proposal with `prioritize-propose`, start `serve --commit-delay 2`, and drive the page in headless Chrome over CDP through the nine checks in the spec's *DOM wiring* list.
- [ ] **Step 3:** Fix what the run finds; re-run the suites.
- [ ] **Step 4:** `git push origin main`.
