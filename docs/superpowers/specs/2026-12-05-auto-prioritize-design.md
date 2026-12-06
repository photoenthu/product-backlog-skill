# Auto-prioritize, and an editor that commits its own work — Design

_Date: 2026-12-05 · Status: Approved and implemented in 0.11.0_

## Problem

Priorities in the JSON backlog are set by hand, one item at a time, in the
editor's edit modal. Over months they drift: everything urgent at the time it
was logged stays `high`, nothing is ever demoted, and the four levels stop
meaning anything. Re-ranking a whole backlog by hand against what the project is
actually trying to achieve is slow enough that it doesn't happen.

This design adds an **auto-prioritize** skill that proposes a new priority for
every open item, a **review tab** in the editor where the operator accepts or
rejects each proposed change, and a **learnings store** that records why the
operator disagreed, so later runs prioritize more like the operator does.

It also fixes a long-standing irritation that this feature would make worse.
The editor writes files and never commits them. Its edits sit in the working
tree until a later, unrelated coding session sweeps them into one of its own
commits. Auto-prioritize adds two more such files. So the editor's server now
**commits its own files itself**, shortly after the operator stops editing.

## Scope

- **In scope:**
  - a new copy-in template skill, `auto-prioritize`, under
    `templates/backlog-helpers/.claude/skills/`;
  - a new plugin module `prioritize.py` holding all deterministic logic, and
    three new `backlog.py` subcommands that expose it;
  - new server routes for goals, the proposal, and learnings;
  - an **Auto-prioritize** tab and header button in `editor.html`, plus a
    "Why?" prompt when a priority is changed by hand in the edit modal;
  - a `prioritization:` block in the `backlog-helpers.yml` template;
  - a new plugin module `gitsync.py`: the server commits the files it owns, in
    one batched commit per sitting, for every kind of editor write (existing
    item edits included);
  - tests, docs, and a version bump to `0.11.0`.
- **Out of scope:**
  - changing any field other than `priority`;
  - ordering items within a level;
  - pushing from the editor (it commits, and never pushes);
  - committing anything the editor does not own, or on behalf of the CLI and
    the skills (they keep committing their own writes, as today);
  - the older markdown-table `product-backlog` skill;
  - logging accepted proposals as learnings (only disagreement is recorded);
  - priority changes made through the CLI or other skills (only changes made in
    the editor prompt for a reason).

## Decisions

| Decision | Choice | Rationale |
|---|---|---|
| Who writes accepted changes | **The editor's server**, through `core.edit_item` + `core.save` | Operator's choice. The server is already a validated writer; no second trip to Claude. Python stays the sole writer. |
| AI / code split | **AI scores, code buckets** | Operator's choice. Scores are explainable per item; the cut into levels is reproducible and testable. |
| Where outcome goals live | **`outcome-goals.md` next to the backlog JSON** | Operator's choice. The server is pure stdlib and has no YAML parser, so it cannot safely rewrite `backlog-helpers.yml`. A markdown file is trivially read and written, and reads well in git. |
| Goals path configurable? | **No. Fixed: `<backlog dir>/outcome-goals.md`** | One resolver function shared by the server and the CLI. A path in the yml would be invisible to the server. |
| Where the deterministic code lives | **In the plugin** (`skills/new-product-backlog/scripts/prioritize.py`), not in the template skill | The server and the skill must share one implementation of the proposal and learnings formats. The template is then a `SKILL.md` that calls the CLI, like `add-to-backlog`. |
| Which items are ranked | **Open items only** (`new`, `pending`) | `shipped` and `discarded` items have no meaningful priority. |
| Unblocking value | **Computed by code from the dependency graph**, not scored by the AI | It is a fact about the graph. A blocker inherits the score of anything that depends on it. |
| Distribution rule | **Score thresholds, then ceilings on Critical and High, then a floor on Low** | Thresholds stop an item being promoted just to fill a quota. Ceilings stop "everything is critical". The floor guarantees a real bottom tier. |
| Distribution defaults | Critical ≤ 10%, High ≤ 25%, Low ≥ 20% of open items | Configurable in the profile. |
| Accept all | **One click, applies every non-stale change at once** | Operator asked for a bulk command. The proposal is already on screen; a second confirm step adds nothing. |
| Unticked row on Apply selected | **Counts as rejected** | Matches "check or uncheck each change to accept or not accept". There is no third "undecided" state. |
| Rejection reason | **Asked, optional** | A forced reason on twelve rejections trains the operator to type junk. A rejection with no reason is still recorded as a weaker signal. |
| Manual priority change reason | **Asked after a successful save, optional**; Skip still records the bare change | Same reasoning. The change itself is true evidence of how the operator ranks. |
| Stale proposal rows | **Marked stale, cannot be accepted, dropped on the next decision** | If an item's priority changed, or it closed, after the proposal was made, applying the old proposal would overwrite a newer decision. |
| A second run while a proposal is pending | **Overwrites it** | The newest scoring is the one worth reviewing. |
| Learnings shape | **Raw events plus distilled principles**, both deletable in the tab | Raw events are few-shot examples; principles keep the context small as events accumulate. Deletion lets the operator undo a wrong lesson. |
| Model dependence | **None.** The skill uses no Claude-only tool | The operator may run it under another model. |
| Who commits editor writes | **The server, automatically** | Operator's choice. Uncommitted editor edits were piling up and landing in unrelated commits of later coding sessions. |
| Commit timing | **Batched: 15 seconds after the last write, and on shutdown** | Operator's choice. One sitting becomes one commit. A commit per save would litter the history. |
| What a commit may contain | **Only the files the editor owns, named explicitly** (`git commit -- <paths>`); never `git add -A` or `commit -a` | The operator works on `main` alongside coding sessions. A path-limited commit leaves another session's staged, unstaged and untracked files exactly as they were (verified by experiment, and pinned by a test). |
| Push | **Never** | A timer pushing to a remote is outward-facing and not what was asked for. The commit rides along with the next push. |
| Hooks | **Run normally** (no `--no-verify`) | The project's hooks are the project's rules. A failing hook holds the commit and shows why. |
| Pending proposal and git | **`proposal.json` is git-ignored** by a `.gitignore` written beside it | A pending proposal must not dirty the tree, which is the very problem being fixed. |

## Files in the adopting project

With `D` = the directory holding `product-backlog.json` (normally `docs/backlog/`):

| File | Purpose | Written by | In git |
|---|---|---|---|
| `D/outcome-goals.md` | What the project is trying to achieve. Free text. | Editor tab, or by hand | Yes |
| `D/auto-prioritize/proposal.json` | The pending proposal. Deleted when no undecided change remains. | `prioritize-propose`; trimmed by the server | No (ignored) |
| `D/auto-prioritize/.gitignore` | One line, `proposal.json`. Created with the directory. | Whichever of the CLI or server first creates the directory | Yes |
| `D/auto-prioritize/learnings.json` | Events and principles. | Server (events), `prioritize-learn` (principles) | Yes |
| `.claude/backlog-helpers.yml` | New optional `prioritization:` block: distribution limits and weights. | By hand | Yes |

All three data files are written atomically (temp file, then `os.replace`), the
same way `core._write_raw` writes the backlog.

The files marked "Yes", plus `product-backlog.json` itself, are the files the
editor **owns** for the purpose of committing (see *The editor commits its own
work*).

### `backlog-helpers.yml` addition

```yaml
# ---------------------------------------------------------------------------
# Auto-prioritize: re-ranking every open item against the project's goals.
# The goals themselves are NOT here. They live in outcome-goals.md next to the
# backlog JSON; edit them in the backlog editor's Auto-prioritize tab.
# Everything below is optional; the defaults shown are used when a key is absent.
prioritization:
  distribution:
    critical_max_pct: 10   # at most this share of open items may be critical
    high_max_pct: 25       # at most this share may be high
    low_min_pct: 20        # at least this share must be low (0 turns the floor off)
  weights:
    goal_alignment: 5
    urgency: 3
    leverage: 2
```

The skill reads these and passes them to `prioritize-propose` as flags. The
server never reads the yml.

For grounding, the skill uses profile keys that already exist:
`grooming.value_context`, `grooming.evidence`, `grooming.off_limits`,
`research.*` (only when `research.enabled` is true), `artifacts.specs_dir`,
`artifacts.plans_dir`, `artifacts.research_dir`, and `observability.surfaces`.

## `prioritize.py` (plugin, pure stdlib)

One module, imported by both `backlog.py` and `server.py`. Pure functions take
and return plain dicts; the few functions that touch disk take the backlog path.

### Paths

```python
goals_path(backlog_path)      -> <D>/outcome-goals.md
proposal_path(backlog_path)   -> <D>/auto-prioritize/proposal.json
learnings_path(backlog_path)  -> <D>/auto-prioritize/learnings.json
```

### Scores input

The AI writes one file:

```json
{"items": [
  {"id": "BL-012", "goalAlignment": 9, "urgency": 6, "leverage": 7,
   "rationale": "Gates the launch goal; nothing else can ship without it."}
]}
```

`validate_scores(scores, data)` returns a list of problems (empty means valid):

- every open item appears exactly once; the error names each missing id;
- no id that is unknown, shipped, or discarded;
- each of the three scores is an integer from 0 to 10;
- `rationale` is a non-empty string of at most 300 characters.

### Bucketing: `build_proposal(data, scores, settings, now)`

1. **Own score.** `score = (wg·goalAlignment + wu·urgency + wl·leverage) / (wg + wu + wl)`,
   rounded to two decimals. Range 0 to 10.
2. **Blockers inherit.** For each open item, `effectiveScore` is the maximum of
   its own score and the `effectiveScore` of every open item that depends on
   it, transitively. When the maximum comes from a dependent, `liftedBy` names
   that dependent's id. The graph is acyclic, which `core.validate` guarantees.
3. **Rank.** Sort by `effectiveScore` descending; ties broken by the number of
   open transitive dependents (descending), then own score (descending), then
   id. The second key puts a blocker ahead of the items it blocks when their
   effective scores are equal.
4. **Thresholds.** `≥ 8.0` critical, `≥ 6.0` high, `≥ 3.5` medium, otherwise low.
5. **Ceilings.** With `n` open items, `criticalCap = max(1, floor(n · critical_max_pct / 100))`
   and `highCap = max(1, floor(n · high_max_pct / 100))`. Walking the ranking
   top-down, an item that would exceed a cap takes the next level down, and is
   marked `capped`.
6. **Floor.** `lowFloor = floor(n · low_min_pct / 100)`. If fewer items are low,
   the lowest-ranked non-low items become low until the floor is met, and are
   marked `floored`.

Every step assigns levels monotonically along the ranking, and step 3 ranks a
blocker at or ahead of its dependents. So the invariant holds by construction:
**an open item is never at a lower level than an open item that depends on it.**

### Proposal file

```json
{
  "version": 1,
  "generatedAt": "2026-12-05T10:15:00-05:00",
  "settings": {"criticalMaxPct": 10, "highMaxPct": 25, "lowMinPct": 20,
               "weights": {"goalAlignment": 5, "urgency": 3, "leverage": 2}},
  "openCount": 42,
  "before": {"critical": 9, "high": 20, "medium": 11, "low": 2},
  "after":  {"critical": 4, "high": 10, "medium": 19, "low": 9},
  "changes": [
    {"id": "BL-012", "name": "…", "from": "medium", "to": "high",
     "score": 7.6, "effectiveScore": 7.6,
     "scores": {"goalAlignment": 9, "urgency": 6, "leverage": 7},
     "rationale": "…", "liftedBy": null, "capped": false, "floored": false}
  ],
  "unchanged": [
    {"id": "BL-003", "priority": "low", "score": 2.1, "rationale": "…"}
  ]
}
```

`changes` holds only items whose level would change. `after` is the
distribution if every change were accepted. When the server returns a proposal
it recomputes `before` from the backlog as it is now, and `after` from the
changes that are not stale, so the counts stay true after a partial decision.

### Learnings file

```json
{
  "version": 1,
  "principles": [
    {"id": "P-001", "text": "Security fixes never drop below high.",
     "createdAt": "…", "fromEvents": ["L-002", "L-005"]}
  ],
  "events": [
    {"id": "L-001", "at": "…", "source": "proposal-rejected",
     "itemId": "BL-044", "itemName": "…",
     "from": "high", "proposed": "low", "to": "high",
     "reason": "Customer X is waiting on this.", "distilled": false},
    {"id": "L-002", "at": "…", "source": "manual-change",
     "itemId": "BL-051", "itemName": "…",
     "from": "medium", "proposed": null, "to": "critical",
     "reason": "", "distilled": false}
  ]
}
```

- `from` is the priority before, `to` is what the operator ended with,
  `proposed` is what the skill suggested (`null` for a manual change).
- Ids are never reused, even after a deletion: the file keeps a
  `"counters": {"event": n, "principle": n}` object holding the last number
  issued in each series.
- A missing file reads as `{"version": 1, "principles": [], "events": []}`.

### Other functions

- `context(backlog_path, data)`: the JSON the skill scores from (below).
- `annotate_stale(proposal, data)`: sets `stale: true` on a change whose item is
  missing, closed, or whose current priority differs from `from`.
- `decide(backlog_path, data, accept_ids, rejections, now)`: applies accepted
  non-stale changes with `core.edit_item`, appends a `proposal-rejected` event
  per rejection, removes decided and stale changes from the proposal, and
  deletes the proposal file when `changes` is empty. Returns
  `{applied, skipped, rejected}`. It saves the backlog itself, once, before it
  writes the learnings or the proposal, so a backlog that fails validation
  leaves all three files untouched.
- `add_event`, `add_principle`, `delete_learning`, `read_goals`, `write_goals`.

## CLI: three new `backlog.py` subcommands

Path first, as with every other subcommand.

```bash
python3 "$BL" prioritize-context "$BACKLOG"
python3 "$BL" prioritize-propose "$BACKLOG" --scores scores.json \
        [--critical-max 10] [--high-max 25] [--low-min 20] [--weights 5,3,2]
python3 "$BL" prioritize-learn   "$BACKLOG" --principle "TEXT" [--from L-001,L-004]
```

- **`prioritize-context`** prints JSON:
  `goals` (the text of `outcome-goals.md`, `""` if missing), `goalsPath`,
  `items` (every open item, all fields), `dependents` (id → ids that depend on
  it), `distribution` (current counts), `learnings` (all principles, plus events
  with `distilled: false`), and `pendingProposal` (boolean).
- **`prioritize-propose`** validates the scores, builds the proposal, writes it,
  and prints `ok:` followed by the before and after distributions and the count
  of changes. Invalid scores exit 1 with each problem on stderr and write
  nothing. `--weights` is `goalAlignment,urgency,leverage`.
- **`prioritize-learn`** adds one principle and marks the `--from` events
  `distilled: true`. An unknown event id exits 1 and writes nothing.

### Standing decisions (added after trialling the skill)

Two trial runs of the skill by a fresh agent changed the design here. In the
first, a re-run proposed undoing decisions the operator had already made and
explained. Telling the skill, in prose, to honour them made the second agent
bend its scores until items landed where the operator had put them, so the
scores shown in the tab were no longer honest. The rule therefore moved into
code:

- `standing_decisions(backlog_path, data)`: for each open item, its latest
  learning event, if the item is still at that event's `to` level. A distilled
  event still counts.
- `build_proposal(..., decisions=…)` step 7: a change to such an item goes to a
  new `held` list (`id`, `name`, `priority`, `wouldBe`, `score`, `rationale`,
  `liftedBy`, `capped`, `floored`, `decision`) instead of `changes`, unless its scores entry carries
  `reconsider`, the fact that is new since the decision. A reopened change
  carries `reverses` (the decision) and `reconsider`. `after` counts a held
  item where it stays, so holds can take a level past its ceiling and can break
  the blocker invariant, exactly as a rejected row can.
- `prioritize-context` gains `decisions`. `prioritize-propose` prints a
  `held:` line per held item and a `reverses:` line per reopened decision.
- The proposal also records `limits` (`criticalMax`, `highMax`, `lowMin`, in
  whole items), printed by `prioritize-propose` as a `limits:` line.
- The tab lists held items under the table ("kept where you put them") and
  shows the earlier decision and the new fact on a reopened row.
- Releasing a decision: delete the learning in the tab, or move the item.

`backlog.py`'s `__version__` goes from `1.0` to `1.1`.

## Server routes (`server.py`)

| Route | Body | Does |
|---|---|---|
| `GET /api/prioritize` | none | Returns `{goals: {text, path}, proposal, learnings}`. `proposal` is `null` when there is none; otherwise each change carries `stale`. `path` is relative to the project root. |
| `PUT /api/prioritize/goals` | `{text}` | Writes `outcome-goals.md`, creating it if missing. Returns the same shape as the GET. |
| `POST /api/prioritize/decide` | `{accept: [id], reject: [{id, reason}]}` | Under the existing lock: applies, records, trims, saves once. Returns `{backlog, prioritize, applied, skipped}`. An id that is not in the proposal's `changes` is a 400, and nothing is written. |
| `POST /api/prioritize/learnings` | `{itemId, from, to, reason}` | Appends a `manual-change` event. Validates that the item exists and both priorities are valid. |
| `DELETE /api/prioritize/learnings/<id>` | none | Deletes one event (`L-…`) or principle (`P-…`). |

`do_POST` currently accepts only `/api/items`; it becomes a small route switch.
`do_PUT` is new. All errors follow the existing convention: `{"error": msg}`
with status 400.

## The editor commits its own work (`gitsync.py`)

A new plugin module, pure stdlib, used only by the server. It applies to every
editor write, not only the new routes.

### Behaviour

- Every successful mutating route records one summary line and (re)starts a
  quiet-period timer, 15 seconds by default.
- When the timer fires, on **Commit now**, and when the server shuts down, the
  committer makes **one** commit of the owned files.
- Owned files: `product-backlog.json`, `outcome-goals.md`,
  `auto-prioritize/learnings.json`, `auto-prioritize/.gitignore`. Those that are
  git-ignored are skipped. If none of them differs from `HEAD`, there is nothing
  to commit and the recorded lines are dropped.
- The commit is path-limited:

  ```bash
  git add -- <owned paths that are untracked>
  git commit -m "<message>" -- <owned paths that changed>
  ```

  Nothing else in the index or the working tree is touched. Whole files are
  committed, so a backlog change written by a skill but not yet committed rides
  along; that is backlog data, never code.
- The committer takes the server's existing write lock while it commits, so a
  commit never captures the backlog and the learnings file half-way through a
  decision.
- It commits to whatever branch is checked out, uses the repository's configured
  identity, adds no trailer, and never pushes.

### Message

Each write contributes one line:

| Write | Line |
|---|---|
| Add | `BL-051: added` |
| Edit | `BL-012: priority medium -> high` (status and priority show values; other fields are listed by name, e.g. `BL-012: description, notes`) |
| Discard / hard delete | `BL-012: discarded` / `BL-012: deleted` |
| Goals saved | `outcome goals updated` |
| Decision | `auto-prioritize: accepted 7, rejected 2` |
| Learning added / deleted | `BL-012: priority reason recorded` / `learning L-003 deleted` |

One line gives the subject `chore(backlog): <line>`. Several give
`chore(backlog): N edits in the editor` with the lines as the body. Identical
lines are collapsed.

### When it holds

The commit is held, the lines are kept, and the reason is reported, when:

- the backlog is not inside a git work tree, or `--no-commit` was passed
  (state `off`; nothing is ever attempted);
- a merge, rebase, cherry-pick, revert or bisect is in progress, or `HEAD` is
  detached (rechecked every 60 seconds);
- another git process holds `index.lock` (retried after 5 seconds, three times);
- `git commit` fails for any other reason, such as a rejecting hook or a missing
  identity (the first line of git's error is shown; retried on the next write,
  on **Commit now**, and on shutdown, not on a timer, so a slow hook is not
  re-run in a loop).

### Interfaces

```python
Committer(root, owned_paths, lock, delay=15.0, enabled=True)
  .note(line)   # record a line, arm the timer
  .flush()      # commit now; returns status()
  .status()     # {state, branch, commit, pending, reason}
  .close()      # cancel the timer and flush; called on shutdown
```

`state` is `clean`, `pending`, `held` or `off`. `pending` is the number of
recorded lines; `commit` is the short hash of the last commit this server made.

| Route | Does |
|---|---|
| `GET /api/git` | Returns `status()`. |
| `POST /api/git/commit` | Calls `flush()`, returns `status()`. |

`serve` gains two flags: `--no-commit`, and `--commit-delay SECONDS`.
`make_handler` takes an optional `committer`; with none, nothing is recorded,
which keeps the existing server tests unchanged.

### In the editor

A status readout in the header, beside the theme toggle:

- `Committed a1b2c3d on main`
- `3 changes · committing shortly` with a **Commit now** button
- `Not committed: rebase in progress` with **Commit now** to retry
- nothing at all when the state is `off`

It is refreshed after every write, and every 5 seconds only while the state is
`pending` or `held`.

### Known limit

The commit lands on the shared branch between whatever commits a coding session
is making. A session that commits and immediately amends could, if the editor's
commit lands in that gap of a few seconds, amend the editor's commit instead of
its own. The operator accepted this in exchange for not having to remember to
commit. `--no-commit` restores today's behaviour.

## Editor (`templates/editor.html`)

### Tabs and header

- A tab strip under the header: **Backlog** and **Auto-prioritize**. The second
  shows a count badge when a proposal has undecided changes.
- The existing toolbar and table move inside `#view-backlog`. The new content is
  in `#view-prioritize`. Only one is displayed.
- The active tab is mirrored in `location.hash` (`#prioritize`), so a reload
  stays on the tab.
- The prioritize state is fetched on boot, on switching to the tab, on window
  focus, and from a **Refresh** button. This state is never polled on a timer.
- A new header button, **Auto-prioritize** (`#prioritize-btn`, plain `.btn`),
  copies the prompt and flashes `Copied` / `Copy failed`, like **Implement**.

### Prompt contract

`// <prioritizePrompt> … // </prioritizePrompt>`:

```
Run the /auto-prioritize skill.
```

### The tab, top to bottom

1. **Outcome goals.** A textarea bound to `outcome-goals.md`, with **Save** and
   the file's path shown beneath. Save is disabled until the text differs from
   what is stored. The placeholder suggests what to write: the outcomes the
   project must reach, for whom, by when, and what is explicitly not a goal.
2. **Proposed changes.**
   - No proposal: an empty state that says to click **Auto-prioritize** in the
     header and paste the prompt into Claude, and warns when goals are empty.
   - With a proposal: when it was generated, the before and projected
     distributions as two rows of four counts, and three buttons:
     - **Accept all**: applies every non-stale change in one click.
     - **Reject all**: opens a small modal with one optional shared reason, then
       rejects every change.
     - **Apply selected**: ticked rows are accepted, unticked rows are rejected.
   - One row per change: checkbox (ticked by default), id, name, `from → to` as
     priority tags, the rationale, the score, and a marker when the item was
     `liftedBy` a dependent, `capped` by a ceiling, or `floored`.
   - Unticking a row reveals an inline **Why not?** text input for that row.
   - A stale row is greyed, its checkbox disabled, with the reason shown.
   - The projected distribution updates as rows are ticked and unticked.
3. **What I've learned.** Principles first, then events newest first (item id,
   `from → to`, what was proposed, the reason). Each has a delete button.

After any decision the tab re-renders from the server's response, and
`state.items` is replaced from the returned backlog so the Backlog tab is
current.

### Pure helpers (sentinel blocks, tested)

- `// <proposalDecisions>`: `proposalDecisions(changes, acceptedIds, reasons, sharedReason)`
  returns `{accept, reject}`. Stale changes are left out of both lists. A
  rejected row uses its own reason, else `sharedReason`, else `""`. Reasons are
  trimmed.
- `// <projectedDistribution>`: `projectedDistribution(before, changes, acceptedIds)`
  returns the four counts if only the accepted changes were applied.

Both are self-contained, like `applyFilters`.

### Manual priority change

In `saveModal`, when an existing item is edited, its priority differs from the
stored value, and its new status is `new` or `pending`: after the `PATCH`
succeeds and the edit modal closes, a small modal opens.

- Head: `Priority changed`, then `BL-NNN: medium → high`.
- Body: one textarea, label `Why?`, hint *"Auto-prioritize learns from this."*
- Foot: **Skip** and primary **Save reason**. Both `POST /api/prioritize/learnings`;
  Skip sends an empty reason. Escape and scrim-click behave as Skip.
- A failed POST shows the inline `.modal-error` band and keeps the modal open.

It uses the shared `modalState` with `kind: "why"`, so it cannot overlap the
edit or Groom modals.

All new DOM is built with `h()` and `textContent`. No `innerHTML` with item or
learning text.

## The `auto-prioritize` template skill

`templates/backlog-helpers/.claude/skills/auto-prioritize/SKILL.md`. No bundled
script: every deterministic step is a CLI call.

**The rule that matters most:** the skill ends with a proposal in the editor,
not a change. It never edits a priority, and it leaves the working tree as clean
as it found it.

Steps:

1. **Read the profile** (`.claude/backlog-helpers.yml`). A missing file or
   missing `prioritization:` block means defaults; say so once.
2. **Locate the CLI and the backlog**, as the other template skills do. If
   `prioritize-context` is not a known subcommand, the plugin is too old: say
   so and stop.
3. **`prioritize-context`.** If `goals` is empty, stop and tell the operator to
   write the outcome goals in the editor's Auto-prioritize tab. Never invent
   goals, and never draft them unasked. If there are no open items, say so and
   stop.
4. **Gather grounding, read-only.** The goals; `grooming.value_context`; specs,
   plans, and research directories; `research.procedure` within the matching
   `research.scopes` entry when `research.enabled` is true (no new research is
   commissioned); any `grooming.evidence` entry whose `when` applies. Touch
   nothing in `grooming.off_limits`.
5. **Apply learnings.** Read every principle and every undistilled event. A
   principle is a standing rule from the operator. An event with a reason is a
   worked example; an event without one is weak evidence of preference. When
   ten or more undistilled events exist, group them into general principles and
   record each with `prioritize-learn --principle … --from …`. Do not
   generalize from a single event, and do not record a principle that
   contradicts the outcome goals: report the conflict instead.
6. **Score every open item** on the rubric below and write the scores file to a
   temporary path outside the repository. For more than about forty items,
   score in batches, carrying three anchor items (a clear high, middle, and low)
   between batches so the scale does not drift.
7. **`prioritize-propose`**, passing the profile's distribution and weights. If
   it rejects the scores, fix exactly what it names and run it again.
8. **Commit what the skill itself wrote.** `prioritize-learn` changes
   `learnings.json`, and the first `prioritize-propose` creates
   `auto-prioritize/.gitignore`. If either differs from `HEAD`, commit exactly
   those paths (`git commit -m "chore(backlog): auto-prioritize learnings" -- <paths>`,
   after `git add --` for a new file), then follow `project.push_policy` and
   `project.commit_trailer` as the other template skills do. Never `git add -A`.
   The proposal itself is git-ignored and is not committed.
9. **Report.** The before and after distributions, the number of proposed
   changes, the three largest moves with their reasons, and what could not be
   checked. Then tell the operator to open the editor's **Auto-prioritize** tab
   to accept or reject each change, with the `serve` command if it is not
   running.

Rubric, each 0 to 10:

| Dimension | 0 | 10 |
|---|---|---|
| `goalAlignment` | Advances no stated outcome goal | A stated goal cannot be reached without it |
| `urgency` | Nothing is lost by waiting a year | Value is lost every week it waits, or a fixed date is near |
| `leverage` | Affects only itself | Removes a major risk or makes much other work cheaper |

The skill does not score how many items an item unblocks; the code derives that
from the dependency graph. A future `doNotBuildBefore` date lowers `urgency`.

The editor's prompt names the skill. Rename one, update the other.

## Error handling

- **Empty goals:** the skill stops with instructions. The tab's empty state warns.
- **Bad scores:** `prioritize-propose` writes nothing and lists every problem.
- **Stale change:** skipped on apply and reported in `skipped`; removed from the
  proposal.
- **Corrupt `proposal.json` or `learnings.json`:** a `BacklogError` naming the
  file; the route returns 400 and the tab shows the message. The file is not
  overwritten.
- **Backlog validation failure on apply:** nothing is saved (one `core.save`
  after all edits), the proposal is left untouched, and no event is recorded.
- **Goals write failure:** 400 with the OS error; the textarea keeps its text.
- **Commit failure:** never fails the write that triggered it. The write has
  already succeeded and returned; the failure appears in the header readout.

## Testing

**Python** (`python3 -m unittest discover -s tests -p "*_test.py"`):

- `tests/new_product_backlog_prioritize_test.py` (new):
  - weighted score, custom weights, rounding;
  - blocker inheritance, including a three-deep chain and `liftedBy`;
  - thresholds; ceilings with cascade and `capped`; the low floor; `low_min_pct: 0`;
  - small backlogs (1, 3, and 5 open items);
  - the invariant, checked over several generated graphs: no open item sits
    below an open item that depends on it;
  - closed items are ignored and are rejected in a scores file;
  - `validate_scores`: missing id, duplicate id, out-of-range, non-integer,
    empty or over-long rationale;
  - `annotate_stale` for a changed priority, a closed item, a deleted item;
  - `decide`: accept, reject with and without reason, stale skip, proposal
    deleted when empty;
  - learnings ids, `add_principle` marking events distilled, unknown event id,
    deletion, missing file;
  - goals read and write, missing file.
- `tests/new_product_backlog_server_test.py` (extended): each new route, the
  400 paths, and that a decide call changes the backlog file and the learnings
  file together.
- `tests/new_product_backlog_gitsync_test.py` (new), each against a real
  temporary git repository:
  - **isolation:** with another file staged, another modified and another
    untracked, the commit contains only the owned files and the other three are
    left exactly as they were;
  - a new, untracked owned file is added and committed;
  - several lines make one commit with the expected subject and body; one line
    makes a one-line subject; identical lines collapse;
  - nothing to commit drops the lines and makes no commit;
  - a git-ignored owned file is skipped;
  - `proposal.json` is never committed, and the generated `.gitignore` is;
  - holds: not a repository, merge in progress, detached `HEAD`, a rejecting
    `pre-commit` hook (with the reason reported and the lines kept);
  - `close()` flushes; `enabled=False` never runs git;
  - the server integration: a `PATCH` through a handler with a committer leaves
    the tree clean after `flush()`.
- `tests/backlog_helpers_templates_test.py` (extended): the three subcommands
  end to end against a temp backlog built by the real CLI.
- `tests/skill_frontmatter_test.py`: unchanged. It globs the template skills
  directory, so it checks the new `SKILL.md` automatically.

**Node** (`tests/editor_prompts.test.mjs`, extended):

- `prioritizePrompt()` returns the exact sentence and names exactly one skill;
- `proposalDecisions`: all accepted, all rejected, mixed, per-row reason beats
  shared reason, stale rows omitted, reasons trimmed;
- `projectedDistribution`: none accepted equals `before`; all accepted equals
  the proposal's `after`.

**DOM wiring** (headless Chrome over CDP, per CLAUDE.md), against a served temp
backlog with a generated proposal:

1. the tab switches and the hash follows; a reload stays on the tab;
2. saving goals writes `outcome-goals.md`;
3. **Accept all** changes the priorities and empties the proposal;
4. unticking a row reveals **Why not?**, and **Apply selected** writes a
   rejection event with that reason;
5. **Reject all** records the shared reason on every event;
6. changing a priority in the edit modal opens the **Why?** modal, and both
   Skip and Save reason write a `manual-change` event;
7. deleting a learning removes it from the file;
8. the header button copies the prompt;
9. the header readout shows the pending count after an edit, and the commit
   hash after **Commit now**; `git status` in the served repository is clean.

## Documentation and versioning

- `skills/new-product-backlog/SKILL.md`: the new subcommands, the new routes,
  the tab, the prompt in the *Execution prompts* table, and the three files.
  Also that the editor now commits its own writes (so the skill must not offer
  to commit editor edits again), the two new `serve` flags, and the header
  readout.
- `templates/backlog-helpers/README.md`: the seventh skill, its install line,
  the `prioritization:` block, and `outcome-goals.md`.
- `README.md`: the feature and the updated tree.
- `CLAUDE.md`: "Six execution skills" becomes seven; a note that
  `prioritizePrompt()` names `/auto-prioritize`; a note that `prioritize.py`
  owns the proposal and learnings formats for both the server and the CLI; a
  note that `gitsync.py` must only ever commit by explicit path.
- `.claude-plugin/plugin.json` and both fields in `.claude-plugin/marketplace.json`:
  `0.10.0` → `0.11.0`. The plugin description gains the new skill.

## Backward compatibility

- No change to `product-backlog.json` or its schema.
- No existing route, subcommand, or flag changes its inputs or outputs.
- **One behaviour change:** `serve` now commits the editor's writes. A project
  that is not a git repository, or that ignores its backlog directory, sees no
  difference. `--no-commit` turns it off.
- A project without `outcome-goals.md`, the yml block, or the `auto-prioritize/`
  directory sees the new tab with an empty state, and nothing else differs.
- A project that has the new plugin but has not copied the new skill can still
  edit goals and record manual-change reasons; the prompt simply triggers
  nothing until the skill is copied in.
- A project that copied the new skill but runs an older plugin is told to
  update the plugin (step 2 of the skill).
