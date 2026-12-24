---
name: new-product-backlog
description: Maintain a per-project product backlog in a strict, schema-validated JSON file at `<project>/docs/backlog/product-backlog.json`, mutated ONLY through the bundled Python CLI and browsable/editable via a live localhost HTML editor. Trigger on `/new-product-backlog`, "add to the new backlog", "log this to the JSON backlog", "update the JSON backlog", "track this in the new backlog", or at the end of a session that shipped/planned features when the user says "log progress" or "update the backlog" and wants the JSON-backed store. Analyzes the current Claude session — git commits made, plans/PRDs written, opportunities marked DONE, things the user said about future work — and adds/updates items whose status flips over time (new → pending → shipped, or discarded) with stable BL-NNN ids, referential-integrity-checked dependencies, and append-only artifact links. Use this even when the user just says "remember to ship X next week" or "track this initiative" since those are pending-backlog signals. DISAMBIGUATION — this is the JSON-backed sibling of the older `product-backlog` skill (which keeps a markdown table + read-only HTML dashboard). Prefer THIS skill when the user names JSON, the schema, the strict validator, or the live editor; prefer the old one when they name the markdown table or the `.md` file. Every write is schema- and integrity-checked and atomic because Python is the sole writer — never hand-edit the JSON. Do not invoke for one-off notes or todos that aren't shippable features.
---

# New Product Backlog (JSON-backed)

Maintain a per-project product backlog as a **strict, schema-validated JSON file**. Each item is one shippable unit (a feature, a fix, a planned initiative, a deferred follow-up). Items carry a `status` that flips over time — `new` → `pending` → `shipped`, or `discarded` — without ever being silently dropped.

This is the JSON-backed sibling of the older `product-backlog` skill. Where the old skill keeps a markdown table plus a read-only HTML dashboard, this one keeps a machine-readable JSON file governed by a bundled JSON Schema, mutated **only** through a pure-stdlib Python CLI, with a live localhost HTML **editor** (not just a viewer) for manual add/edit/filter/search. Both skills can coexist in the same project — they use different file extensions (`.json` vs `.md`) and different trigger names.

The skill is invoked at the end of (or part-way through) a session to capture what was shipped, what's queued, and what's slated for later. It resolves the file, examines the current session for shipped/pending/new signals, asks clarifying questions when an inference is ambiguous, shows the user a proposed diff, and — on confirmation — writes back **exclusively through the CLI**.

## File location

`<project>/docs/backlog/product-backlog.json` in whatever project you're working in.

- `<project>` is the git toplevel. Resolve it with `git rev-parse --show-toplevel`; fall back to the cwd if that fails (not a git repo). The cwd is the project root even when the user invokes from a subdirectory.
- If the file doesn't exist, create it with the CLI's `init` subcommand (see below). `init` is idempotent — it writes the canonical empty file `{ "schemaVersion": 1, "items": [] }` only if the file is missing, and creates `docs/backlog/` if needed.

Three more files can appear beside it. They belong to **auto-prioritize** (see that section) and are written only by the editor's server and the three `prioritize-*` subcommands — the same "Python is the only writer" rule applies to them:

| File | What it holds | In git |
|---|---|---|
| `docs/backlog/outcome-goals.md` | What the project is trying to achieve, as free text. Edited in the editor's Auto-prioritize tab (or by hand — it is plain markdown) | Yes |
| `docs/backlog/auto-prioritize/learnings.json` | Every proposed change the user rejected and every priority they changed by hand, with their reason, plus principles distilled from those | Yes |
| `docs/backlog/auto-prioritize/proposal.json` | The proposal waiting for the user's decision. Ignored by the `.gitignore` written beside it, so a pending proposal never dirties the tree | No |

## The one rule

**The JSON file is mutated ONLY through `scripts/backlog.py`.** Never edit it with the Read/Edit/Write tools, never hand-write or hand-patch JSON, never `sed` it. Every change — add, edit, discard, remove — goes through the CLI (or the editor server, which calls the same code).

This is not a style preference; it's what keeps the file always-valid. Each write flows through one choke point in `core.py` that: loads the current JSON, applies the mutation in memory, runs the **full** validation (schema shape + enums + id/date patterns + referential integrity), and only then writes — to a temp file in the same directory, followed by an atomic `os.replace` onto the target. If validation fails, **nothing is written** and the command exits non-zero with a clear message. Hand-editing bypasses that choke point and can leave the file structurally broken, with a dangling dependency, or with a cycle — exactly the failure modes the schema exists to prevent.

## Schema summary

Every item is an object with all of these fields present (the schema requires them all; "optional" fields carry an empty value rather than being absent, so consumers never handle missing keys):

| Field | Type | Rules |
|---|---|---|
| `id` | string | `^BL-\d{3,}$`, zero-padded to ≥3 digits (e.g. `BL-001`). Stable, never reused. |
| `name` | string | Short title. Non-empty. |
| `description` | string | Longer prose. **Editable** (unlike the old skill's immutable Summary). May be empty. |
| `status` | enum | `new` \| `pending` \| `shipped` \| `discarded`. |
| `priority` | enum | `critical` \| `high` \| `medium` \| `low`. Required on every item, including shipped/discarded (they simply retain their last value). |
| `dependencies` | string[] | Array of existing `BL-NNN` ids. May be empty. Must reference real ids; no self-reference; the graph must stay acyclic. |
| `doNotBuildBefore` | string \| null | `YYYY-MM-DD` (a valid calendar date) or `null`. A "don't start before" gate. |
| `artifacts` | object[] | Array of `{ "label": string, "url": string }` (both non-empty). Plans, PRs, commit refs. Append-only in spirit. |
| `notes` | string | Freeform escape valve: discard reason, deferral/soak rationale for `doNotBuildBefore`, blockers. May be empty. |
| `createdAt` | string | ISO-8601 with ET offset. Set once by the script on `add`. |
| `updatedAt` | string | ISO-8601 with ET offset. Touched by the script on every mutation. |

**Status semantics:**

- `new` — captured, not yet triaged/prioritized.
- `pending` — triaged, prioritized, queued to build.
- `shipped` — merged/done.
- `discarded` — decided won't-do; **kept for history, not deleted.**

**Referential integrity** (enforced on every write and by `validate`): ids are unique; every id in `dependencies` references an existing item; no item depends on itself; the dependency graph is acyclic; `doNotBuildBefore`, when non-null, parses as a real calendar date. A write that would violate any of these is rejected and the file is left untouched.

## CLI reference

All commands take the form `python3 <skill-dir>/scripts/backlog.py <cmd> ...`, where `<skill-dir>` is this skill's directory (the one containing this `SKILL.md`). `<path>` is the backlog JSON file (`docs/backlog/product-backlog.json`). Every example below matches the real argparse in `scripts/backlog.py`.

```bash
# Create the file if missing (idempotent). Exits 0 whether it created or already existed.
python3 <skill-dir>/scripts/backlog.py init docs/backlog/product-backlog.json

# Add an item. --name is required; everything else is optional.
# Defaults: status=new, priority=medium, empty deps/artifacts/notes, doNotBuildBefore=null.
# Prints the new id (e.g. BL-001).
python3 <skill-dir>/scripts/backlog.py add docs/backlog/product-backlog.json --name "Regime-Router v1"

# Add with the full field set. --depends is comma-separated ids; --dnbb is YYYY-MM-DD;
# --artifact is label=url and is repeatable.
python3 <skill-dir>/scripts/backlog.py add docs/backlog/product-backlog.json \
  --name "Scanner universe expansion" --description "Widen the intraday scan set" \
  --status pending --priority high --depends BL-001,BL-002 --dnbb 2026-09-01 \
  --notes "Blocked on the router landing first" \
  --artifact "plan=docs/superpowers/plans/2026-07-11-scanner.md" --artifact "PR #42=https://github.com/org/repo/pull/42"

# Edit only the passed fields on an existing item; bumps updatedAt. Same flags as add,
# plus --clear-dnbb to set doNotBuildBefore back to null.
python3 <skill-dir>/scripts/backlog.py edit docs/backlog/product-backlog.json BL-001 --status shipped --artifact "commit=e1d3bfb"
python3 <skill-dir>/scripts/backlog.py edit docs/backlog/product-backlog.json BL-002 --clear-dnbb

# Discard (soft delete — sets status=discarded, kept for history). Optional --notes reason.
python3 <skill-dir>/scripts/backlog.py discard docs/backlog/product-backlog.json BL-005 --notes "Superseded by BL-009"

# Hard-delete. Refuses if other items depend on it, unless --force (which also strips
# the id from every dependent's dependencies so the file stays valid).
python3 <skill-dir>/scripts/backlog.py rm docs/backlog/product-backlog.json BL-007
python3 <skill-dir>/scripts/backlog.py rm docs/backlog/product-backlog.json BL-007 --force

# Print one item as JSON.
python3 <skill-dir>/scripts/backlog.py get docs/backlog/product-backlog.json BL-001

# Print items as a JSON array, optionally filtered by status and/or priority.
python3 <skill-dir>/scripts/backlog.py list docs/backlog/product-backlog.json --status pending --priority high

# Query for matching items (JSON array). Filters AND together; all optional:
#   --name-contains (case-insensitive substring), --status, --priority,
#   --artifact-url (substring of any artifact url), --depends-on BL-NNN.
python3 <skill-dir>/scripts/backlog.py find docs/backlog/product-backlog.json --name-contains "router" --status pending

# Print the conventional backlog path for a repo: <root|git-root|cwd>/docs/backlog/product-backlog.json
python3 <skill-dir>/scripts/backlog.py default-path            # uses the current git root
python3 <skill-dir>/scripts/backlog.py default-path --root /path/to/project

# Full schema + referential-integrity check. Prints "ok: <path>" and exits 0 if clean;
# prints problems to stderr and exits 1 otherwise.
python3 <skill-dir>/scripts/backlog.py validate docs/backlog/product-backlog.json

# Print the next free id (max + 1, never reuses). Use this instead of eyeballing.
python3 <skill-dir>/scripts/backlog.py next-id docs/backlog/product-backlog.json

# Print the current ISO-8601 ET timestamp. Takes no path.
python3 <skill-dir>/scripts/backlog.py now

# Launch the localhost editor (see "The editor" below). Default --port 8765.
# In a git repo the editor commits its own writes (see "The editor commits its own work"):
#   --no-commit              leave every edit uncommitted, as older versions did
#   --commit-delay SECONDS   quiet period before a commit (default 15)
python3 <skill-dir>/scripts/backlog.py serve docs/backlog/product-backlog.json --port 8765

# Auto-prioritize plumbing (see "Auto-prioritize" below). These are driven by the
# auto-prioritize template skill; they never change a priority.
#   prioritize-context   JSON: outcome goals, every open item, dependents, the current
#                        spread, learnings, and whether a proposal is pending
#   prioritize-propose   validate a scores file, bucket it, write the proposal. Prints "ok: ..."
#                        or exits 1 listing every problem, having written nothing. An item the
#                        user placed themselves is held there ("held: ..." line) unless its
#                        scores entry says what changed since ("reverses: ..." line)
#   prioritize-learn     record one principle distilled from learning events; prints its id
python3 <skill-dir>/scripts/backlog.py prioritize-context docs/backlog/product-backlog.json
python3 <skill-dir>/scripts/backlog.py prioritize-propose docs/backlog/product-backlog.json \
  --scores /tmp/scores.json --critical-max 10 --high-max 25 --low-min 20 --weights 5,3,2
python3 <skill-dir>/scripts/backlog.py prioritize-learn docs/backlog/product-backlog.json \
  --principle "Anything a paying customer asked for outranks internal tooling." --from L-001,L-004
```

`--status` and `--priority` are validated by argparse against the enums, so a typo like `--status done` fails fast with a usage error before any file is touched.

Two conveniences aimed at scripted/other-skill callers (see "Integration" below): **`add` auto-creates** the file and `docs/backlog/` directories if they don't exist, so the first `add` bootstraps the store; and `add`/`edit`/`discard`/`rm` accept **`--json`** to print the affected item as JSON (`rm --json` prints `{"removed": "<id>"}`) instead of the human string. `backlog.py --version` prints the CLI version.

## Session-analysis workflow

Run this checklist in order when the skill is invoked. The order matters — each step feeds the next.

### 1. Resolve the path and initialize

```bash
ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
BACKLOG="$ROOT/docs/backlog/product-backlog.json"
python3 "<skill-dir>/scripts/backlog.py" init "$BACKLOG"
```

Then read the current state with `list` (or `get` per id) — do **not** open the file with the Read tool for parsing decisions if you can query it through the CLI, and never open it to edit. This is your **before** state.

### 2. Gather candidates from the session

A "candidate" is anything in the session that could become an item or matches an existing one. Look at all sources — they're complementary:

**Authoritative signals** (these set status definitively):
- **Git commits since each existing item's `createdAt`.** `git log --since="<createdAt>" --pretty=format:"%h %s"` — a commit whose subject references the item's `name`, its plan/PRD artifact path, or the same code area means the item is `shipped` and the commit hash should be appended to `artifacts`.
- **PRDs / opportunities marked done** during the session → the matching item is `shipped`.

**Suggestive signals** (used when no authoritative signal applies):
- **A plan exists in `docs/superpowers/plans/` but no commits reference it** → `pending`.
- **A PRD with unchecked boxes** → one `pending` item per unchecked line (checked-off items flip to `shipped`).

**Conversational signals** (seed new items, write `notes`, capture intent):
- **What the user said** — "we should also do X next week", "Y is blocked on Z, defer for now" become `new`/`pending` items or augment an existing item's `notes`. The conversation is rich but lossy; use it only when no file-based signal exists, or to augment what file signals already established.

### 3. Match candidates to existing items

For each candidate, decide update-vs-insert. Match in this priority order — stop at the first hit:

1. **Explicit id** — the plan/PRD/commit mentions a `BL-NNN`. Trust it.
2. **Artifact-url match** — the candidate's plan path / PR URL exactly matches an entry in some item's `artifacts`. Trust it.
3. **Fuzzy title** — the candidate's title is substantially the same as an existing item's `name`, ignoring case, articles, and trailing punctuation. *Verify with the user* if there's any ambiguity.
4. **No match** — insert as a new item with a fresh id (`next-id`).

### 4. Decide the new status

- **Once `shipped`, never demoted.** If an item is `shipped` and a new signal says otherwise, it's likely a follow-up that needs its own item.
- **Authoritative beats suggestive beats conversational.** A commit hash beats a written plan beats a verbal "we'll do this."
- **Default to the lower-confidence status when unsure.** Commit → `shipped`; plan-only → `pending`; conversation → `new` or `pending`. Don't claim shipped without proof.

### 5. Ask clarifying questions when inference is non-definitive

Ask **one question at a time** — the user should be able to answer in a single line. Concrete cases that warrant a question: ambiguous title match, status uncertainty (plan exists but no commits — pending, or in-progress on a branch?), multi-part shipping (close all unchecked PRD items or only some?), cross-session re-evaluation (leave pending, or discard?). If the user gives a non-answer like "you decide," fall back to the lower-confidence status and record the reasoning in `notes`.

Don't ask about the obvious: a commit that plainly implements a plan the user already closed out → just flip to `shipped`. A new plan with no commits → just add a `pending` item; the file is the proof.

### 6. Show the proposed diff and confirm

Before writing, print a **brief, scannable** summary — bullets, not a wall of text:

```
Proposed updates to docs/backlog/product-backlog.json:
  • BL-007 "Regime-Router v1": pending → shipped (commit e1d3bfb appended)
  • BL-009 "vwap_reclaim Phase 2.1": pending → shipped (commits 597718d, aa27a4a appended)
  • BL-012 (new) "Dashboard Observability v3": pending, medium — plan only, no commits yet
  • BL-013 (new) "Scanner universe expansion": pending, high — depends on BL-007

Confirm to write? (yes / edit)
```

Only proceed on confirmation. If the user says "edit," let them course-correct before anything is written.

### 7. Write — exclusively through the CLI

Apply each confirmed change with **one CLI invocation per change**. Never hand-edit the JSON.

```bash
python3 "<skill-dir>/scripts/backlog.py" edit "$BACKLOG" BL-007 --status shipped --artifact "commit=e1d3bfb"
python3 "<skill-dir>/scripts/backlog.py" add  "$BACKLOG" --name "Scanner universe expansion" --status pending --priority high --depends BL-007
python3 "<skill-dir>/scripts/backlog.py" discard "$BACKLOG" BL-005 --notes "Superseded by BL-009"
```

Each command self-validates and refuses to write anything invalid, so a bad `--depends` or a would-be cycle fails that single command without corrupting the file. Add new items **before** the items that depend on them (a dependency id must already exist when referenced).

### 8. Validate and report

Run the full check as a final gate:

```bash
python3 "<skill-dir>/scripts/backlog.py" validate "$BACKLOG"
```

It must print `ok: <path>` and exit 0 before you claim success. If it reports problems, fix them through the CLI and re-run — never repair by editing the file. Then end with a one-line summary, e.g. `Updated docs/backlog/product-backlog.json: 2 shipped, 2 new pending. Validated ok.` Don't restate the full diff — the user already saw it in step 6.

## The editor

For manual editing — add/edit/filter/search outside a session-analysis run — launch the bundled localhost editor:

```bash
python3 <skill-dir>/scripts/backlog.py serve docs/backlog/product-backlog.json
# then open http://127.0.0.1:8765/  (Ctrl-C to stop; override the starting port with --port N)
```

If the port (8765 by default, or whatever `--port` requests) is already in use, `serve` automatically scans upward to the next free port and prints the actual URL it bound to — a busy port never crashes the editor.

The editor is a self-contained page (inline CSS/JS, no CDN, theme-aware) that lists all items and supports add/edit, delete (discard by default, hard-delete as an explicit option), column sort, multi-select status/priority filter chips, text search across id/name/description/notes, and per-row checkboxes for batching several items into one execution prompt. Rows are **expandable** to reveal the full description, notes, and artifact links, and it surfaces warnings when a dependency isn't yet `shipped` or when `doNotBuildBefore` is in the future. Two independent toolbar toggles suppress those two classes of not-yet-actionable work: **Hide Blocked** drops items waiting on an unshipped dependency, and **Hide Embargo** drops items whose `doNotBuildBefore` is still in the future (a date equal to today is *not* embargoed — that item is startable). Both compose with each other and with the chips and search.

The page has two tabs under the header: **Backlog** (everything above) and **Auto-prioritize** (see that section; `#prioritize` in the URL opens it directly, and a count on the tab shows how many proposed changes are waiting).

**Artifact links** resolve two ways: a full `http(s)://` URL opens externally in a new tab; an **in-repo path** (e.g. `docs/superpowers/plans/foo.md`) is served by the editor's server from the **project root** (git toplevel of the backlog, else the repo layout's root) via a `/file` route, so it opens in the browser. `/file` accepts the path repo-root-relative, backlog-dir-relative, or absolute, and serves whichever resolves *inside* the project root; anything that escapes the root is refused.

**Markdown artifacts render as formatted, read-only HTML.** A `.md`/`.markdown` artifact opens as a styled, readable page (headings, bold/italic, inline + fenced code, lists, blockquotes, tables, links) instead of raw text. The original file is never modified — it's read and rendered on the fly. Rendering is done by the bundled `scripts/mdview.py` (pure stdlib, no dependencies): it **escapes all raw HTML** in the markdown (an embedded `<script>` shows as visible text, never executes) and **sanitizes link hrefs** (only `http(s)`, in-page anchors, and in-repo relative paths — which are routed back through `/file`, so cross-doc references open in the viewer too). Everything else (HTML/SVG/XML artifacts) is still served as inert `text/plain`, so no artifact can script the editor's origin.

**Execution prompts.** The editor never invokes Claude itself — it copies a ready-to-paste prompt to the clipboard, which you paste into a session:

| Where | Button | Copies |
|---|---|---|
| Expanded item, under the description | **Auto** | `Implement BL-NNN using pr-from-backlog.` |
| Expanded item, under the description | **Semi** | `Implement BL-NNN using semiauto-backlog-execution.` |
| Expanded item, under the description | **No Research** | `Implement BL-NNN using no-research-backlog-execution.` |
| Row `⋯` menu | **Groom** | `Run the /backlog-analyzer skill for BL-NNN. User's concern/feedback is: <your concern>.` |
| Header, next to `+ New item` | **Implement** | `Run the /master-backlog-executor skill for these backlog ids: BL-AAA, BL-BBB, BL-CCC.` |
| Header, and the Auto-prioritize tab | **Auto-prioritize** | `Run the /auto-prioritize skill.` |

`BL-NNN` is the item's own id. **Groom** opens a modal that captures what worries you about the entry — required, since the analyzer skill hard-gates on a concern — and copies the prompt when you confirm; if the browser blocks clipboard access, the modal stays open with the prompt shown so nothing you typed is lost. **Implement** batches whatever rows you tick in the checkbox column: it stays disabled until something is selected, shows the running count (`Implement (3)`), and lists the ids in ascending numeric order. Selections survive search/filter changes (so you can assemble a batch across several searches) but are not remembered across a page reload. Discarded rows can't be ticked, because `master-backlog-executor`'s pre-flight gate declines an entire batch that contains one.

Filter/sort/search state also persists across page refreshes (per-backlog, in `localStorage`).

Critically, the browser **never writes to disk**: every mutation POSTs/PATCHes/DELETEs to the local server, which routes through the same validating `core` functions the CLI uses and returns the authoritative backlog for the page to re-render. So the editor is a **safe manual path** — it can't produce an invalid file any more than the CLI can. The server binds **127.0.0.1 only** (no auth, single local user, not reachable from the network).

One deliberate asymmetry with the CLI: the editor's **hard-delete always forces** (like `rm --force`). Deleting an item that others depend on will succeed and strip that id from every dependent's `dependencies` list — it never refuses the way `rm` does without `--force`. Discard (the default action) is the non-destructive choice; reach for hard-delete only when you mean it.

### The editor commits its own work

When the backlog is inside a git repository, `serve` commits what the editor writes. Without this, every edit made in the browser sat uncommitted until some later, unrelated coding session swept it into one of its own commits.

- **Batched.** Each write records one summary line; 15 seconds after the last write (`--commit-delay`), and again on shutdown (Ctrl-C or SIGTERM), the server makes **one** commit. One sitting is one commit: `chore(backlog): BL-012: priority medium -> high`, or `chore(backlog): 4 edits in the editor` with the lines in the body. The launcher's commits use the same committer: several lines that all begin `factory: ` are `chore(backlog): factory: N changes`.
- **Only its own files, named explicitly.** The commit is `git commit -- <paths>` over `product-backlog.json`, `outcome-goals.md`, `auto-prioritize/learnings.json` and `auto-prioritize/.gitignore` — never `git add -A`, never `commit -a`. Whatever else is in the working tree, staged, unstaged or untracked, is left exactly as it was. This matters because the editor is normally open on the same branch a coding session is working on.
- **Never pushes, never skips hooks.** The commit rides along with the next push. A rejecting pre-commit hook holds the commit and shows the hook's message.
- **Holds when committing would be unsafe:** a merge, rebase, cherry-pick, revert or bisect in progress, or a detached HEAD. The edits stay on disk and the commit is retried.
- **A header readout** shows the state: `Committed a1b2c3d on main`, `N changes to commit` with a **Commit now** button, or `Not committed: <reason>` with **Try again**. It is hidden when auto-commit is off.
- **Off** with `--no-commit`, and automatically when the backlog is not in a git repository or git ignores the backlog's files.

One known limit: the editor's commit can land between a coding session's commit and an immediate `git commit --amend`. If that matters for a session, run `serve --no-commit` for its duration.

Edits made through the **CLI** are not committed by the server; the "Commit prompt" below still governs those.

## Auto-prioritize

Re-ranks every open item (`new` or `pending`) against the project's outcome goals, with the user deciding every change. It has three parts:

1. **The `auto-prioritize` skill** — a *template* skill, copied into the project from `templates/backlog-helpers/` like `pr-from-backlog` (it is not one of this plugin's own skills). It reads the goals and the learnings, gives each open item three 0–10 scores (`goalAlignment`, `urgency`, `leverage`) and a one-line rationale, and calls `prioritize-propose`. It never changes a priority.
2. **The bucketing, in `scripts/prioritize.py`** — deterministic and tested. A weighted score per item (weights 5/3/2 by default); a blocker inherits the score of any open item that depends on it; thresholds (≥ 8.0 critical, ≥ 6.0 high, ≥ 3.5 medium, else low); then ceilings (critical ≤ 10%, high ≤ 25% of open items, never fewer than one slot) and a floor (low ≥ 20%). An open item is never ranked below an open item that depends on it. Last, any item the user has placed themselves is put back where they put it (see *Learning* below), which is the one thing that can override the rest. The limits and weights can be overridden per project in the `prioritization:` block of `.claude/backlog-helpers.yml`, which the skill passes as flags.
3. **The editor's Auto-prioritize tab** — where the human decides:
   - **Outcome goals.** A text box that saves to `outcome-goals.md`. The skill refuses to run while this is empty; it never invents goals.
   - **The proposal.** One row per proposed change: item, from → to, the rationale, and why the code moved it if it did (lifted by an item it blocks, stepped down because the level above was full, or moved to low to keep a bottom tier). Each row has a checkbox. **Accept all** applies every change in one click; **Apply selected** applies the ticked rows and rejects the unticked ones; **Reject all** rejects everything. A bar shows the spread before and after, updating as rows are ticked. A row whose item changed since the proposal was made is marked out of date and cannot be applied; when only such rows are left, **Dismiss** clears the proposal away. Running the skill again replaces a pending proposal.
   - **Learning.** Every rejection asks why (optional; a rejection without a reason is still recorded as a weaker signal). Changing an open item's priority by hand in the Backlog tab asks why too. Both land in `learnings.json`, which the tab lists and lets the user delete from. The skill reads them on the next run, and distils them into standing principles once ten or more have built up — that is how it comes to rank the way the user does. **A decision the user made about an item stands, and code enforces it.** While an item is still at the level the user's latest rejection or hand-made change put it at, `prioritize-propose` holds it there whatever the scores say, and the tab lists it under "kept where you put them" with the level it would otherwise have had. The skill can reopen such a decision only by naming a fact that is new since then (`reconsider` in the scores file); the row then shows the earlier decision and the new fact side by side. Deleting the learning in the tab releases the item.

Accepted changes are written by the editor's server through `core.edit_item` and one validated `core.save`, so the sole-writer guarantee holds.

**When the user asks to prioritize the backlog in a session:** if the project has the `auto-prioritize` skill in `.claude/skills/`, run it. If it doesn't, say that the skill is a template the `/backlog-setup` skill installs; don't improvise a re-ranking with `edit --priority`, which would skip both the proposal and the learning.

Server routes behind the tab (localhost only, for reference — automation uses the CLI, not these): `GET /api/prioritize`, `PUT /api/prioritize/goals`, `POST /api/prioritize/decide`, `POST /api/prioritize/learnings`, `DELETE /api/prioritize/learnings/<id>`, `GET /api/git`, `POST /api/git/commit`.

## The factory launcher

`backlog.py factory ...` (CLI 1.5) is an unattended factory that works backlog items on a schedule. This release (0.18.1) ships the launcher, its status tab, the governor that keeps it inside the Claude plan, the front half (once a day it can prioritise, select, groom and triage items; see "The front half" below), decisions (two runs work out which of an item's design questions only the operator can answer; see "Decisions"), Telegram (optional; see "Telegram") and execution (build, verify, review and a pull request; see "Execution"). Every stage ships switched off, and so does Telegram.

- `factory tick <path>` is one launcher pass, and is what launchd runs every ten minutes by default (`tickMinutes`). It takes the project's lock and refuses if the factory is switched off or stopped. Then, in code, items in the factory whose status became `shipped` move to `done` and discarded ones leave. Then it picks the work: the login probe when due (daily, on a hold's schedule, or when a usage reading is stale), else the daily prioritisation when it is due, else (once the day's prioritisation is settled, once a UTC day) the daily selection, then the next item at a stage that is switched on. It refuses that work, in this order, if the factory is on hold, in a blackout window, past the account reserve or past the project's share (the last two not for the probe); then it waits its turn if another project's factory on the same computer is running, and otherwise starts at most one headless `claude -p` run. Selection and a groom it can reuse (settled with no run) start no run, so they happen before the hold, blackout and budget checks, but never while the factory is switched off or stopped. The day's prioritisation is asked first, so a hold while it is due delays that day's selection until the hold ends. It prints nothing unless a run happened.
- `factory status <path> [--json]`, `factory stop`, `factory resume`, `factory enable`, `factory disable`, `factory config <path> [--set FILE]`. `--set` replaces the whole config: print it, edit it, set it back. It refuses a file that gives a key twice in one object, naming the key (`json.loads` would keep the last one). `factory status` prints a `decisions:` line while the questions mode is not off (`decisions: N waiting (M overdue), mode X; see: factory decisions <path>`), and a `stop:` line for the stop for every factory on the computer while the project's own stop is also set; `--json` carries it as `stoppedEverywhere` (null when not set).
- `factory set-stage <path> <id> <stage>` and `factory leave <path> <id>` put an item into the factory, move it, unpark it, or take it out. `factory set-stage <path> <id> groom` makes the next groom a fresh run. `leave` keeps the item's groom and triage records in `factory/groomed.json` for a later selection.
- `factory select <path> --report` prints what today's selection would take (`BL-NNN  priority  name` per line, or `nothing to select: <reason>`) and writes nothing.
- `factory review <path> <id> --accept [--route R] [--no-groom] | --send-back NOTE | --remove [--since TIME]` is the operator's answer to an item waiting at `decide` (see "The front half").
- `factory decisions <path> [--json]`, `factory decide <path> <id> <Qn> --option KEY | --text TEXT [--note T] [--no-precedent]`, `factory decide <path> <id> --assumption N --text TEXT`, `factory decide <path> <id> --continue` (each `decide` form takes `[--since TIME]`) and `factory precedents <path> [--retire D-NNN] [--json]` list and settle decisions (see "Decisions").
- `factory telegram <path> setup | test | status | install | uninstall | poll` manages the computer's one Telegram bot and its reader job (see "Telegram").
- `factory prs <path> [--json]`, `factory pr <path> <id> --open | --send-back NOTE [--since TIME]` and `factory clear-door <path> <id> [--since TIME]` list the pull requests, push or send one back, and remove a recorded door (see "Execution").
- `factory launchd <path> install|uninstall|print` manages the launchd job. The job runs `~/.claude/product-backlog-factory/tick-v1.py` (named by the launcher's version, so a job on an older launcher is reported), which finds the copy of `backlog.py` to run: the one it was installed from if that is outside the plugin cache (a clone or working tree stays pinned), else the highest version in the plugin cache. A plugin upgrade needs no re-install; a change to `tickMinutes` does. **A job installed by 0.13.0 must be installed again**; `factory doctor` says so.
- `factory doctor <path> [--probe]` runs six checks (`claude`, `api-key`, `config`, `launchd`, `login`, `usage`), and with a valid config, after `config`: `stages` (one line, each stage and its mode, such as `prioritize report, select on, groom report, triage report, questions report`), then `goals` only when prioritize is not off and `docs/backlog/outcome-goals.md` is empty, and `git` only when a stage is not off and `git` is not on the launchd job's `PATH`. None of these starts a model. Doctor exits 1 when any line fails, these two included. `api-key` also reads `env.ANTHROPIC_API_KEY`, `env.ANTHROPIC_AUTH_TOKEN` and `apiKeyHelper` in `~/.claude/settings.json` and the project's `.claude/settings.json` and `.claude/settings.local.json`, and `env.CLAUDE_CODE_USE_BEDROCK`, `CLAUDE_CODE_USE_VERTEX`, `CLAUDE_CODE_USE_FOUNDRY` and `ANTHROPIC_BASE_URL` in the project's `.claude/settings.json`. `login` fails while the factory is on hold; `usage` fails when the last probe passed but returned no usage reading (the reserve is not being enforced). `--probe` starts one real run at once, with the launchd job's `PATH` and `HOME`, without waiting for the machine's run slot, and records it like a tick's probe and in the ledger (a failed one sets the hold its failure names, usually `login`). While a tick holds the lock it records only the meter reading and says so. After `usage` come `telegram` (when the project has `notify.telegram` on or a bot is set up; fails on a damaged or open secret file, Telegram on with no bot, Telegram on with a reader job that is installed but broken or keeps ending (one failed run of a job that is running again is a note), or a revoked token (the reader job's own read errors count only while the job is installed); with Telegram on and a bot set up it adds "no read for N minutes" (or "no read yet") when no read has worked for 15 minutes with the reader job installed, failing then, or for three tick intervals without the job, a note) and `stop-everywhere` (present, and failing, while the stop for every factory on the computer is set). While build is not `off` come the build's lines, `sandbox`, `editors`, `gh`, `remote`, `verify`, `main`, `job` and `workspace` (see "Execution"), then a `not now` note for a stage set aside; `verify` also shows as a note while build is `off` once a command is set, and `workspace` whenever a work folder is left over.

The governor (`factory_governor.py`):

- **Every run is lean** (the runner, `factory_runner.py`): only project settings load, no MCP servers beyond the ones the stage names, no claude.ai connectors, no personal plugins or hooks. A stage that needs an MCP server sets both `mcpConfig` (loads it) and `mcpServers` (allows it).
- **The meter** (`rate_limit_event` in the run's stream) is read from every run into `~/.claude/product-backlog-factory/meter.json`, shared by all projects. The **account reserve** refuses an item run when a governing window is at its threshold (`governor.reserve.weekly` 80, `fiveHour` 90), counting what was spent since the reading. The **project share** refuses when this week's spend plus the run's cap passes `share.default` percent (20) of the week for that model family. It starts in `share.mode` `report` (logs `share-would-refuse`, blocks nothing) and does nothing until a rate is known: 5 samples learned from runs, or `ratePerPoint` set by hand. `meterMaxAgeMinutes` (30) is how old a reading may be before the probe refreshes it (at most every 4 hours while waiting for the reserve). The ledger is added up from the event log, never stored; a run that never started is not charged.
- **A hold** pauses the factory for a failure that is not an item's fault, without counting an attempt. `limit`, `login`, `start` and `service` end when a probe passes: `limit` waits for the window's reset (60 minutes if unknown), the others 10, 20, 40 ... minutes, up to 6 hours apart; a change among `login`, `start` and `service` keeps the schedule, a change to or from `limit` or an operator hold starts it afresh. `start` is only a missing or non-executable `claude` (any start failure of the probe); an item run whose working directory is gone has failed on its own, and any other start failure of an item run waits for the probe. `login` is also set when Claude Code says it is not logged in (`authentication_failed`), and `service` when a run ends with no result while Claude Code was still retrying the API (no network, say). `api-billing`, `overage`, `connectors` (a run billed to an API key, spending extra usage, or loading an MCP server it was not given; the runner ends such a run), `unverified` (a run returned a result without an `init` line naming its billing and MCP servers, or a full build's run printed a sub-agent line in a shape this release did not measure and was ended there, or its result's totals count a sub-agent no line of the stream showed: usually an unknown Claude Code version, which the hold names) and `model` (the model does not exist: `model_not_found`, or HTTP 404 `not_found_error`; the hold names the model and the stage that uses it, and is not an attempt: fix that stage's `model` in the settings, then resume) end only with `factory resume`, which also clears the stop switch, any kind it does not know and any hold raised on a model, and says which hold it cleared. With the probe switched off, one item run goes through when the next probe would be due; it clears the hold if it brings back a result that sets no hold, and lengthens it if it is turned away again (never counted) or brings back nothing. A hold raised by an item run records its model, and the probe that tests the hold runs on that model (only the model changes); the daily, meter-refresh and `doctor --probe` probes use the configured model, and a passing probe on another model does not end the hold. A hold keeps its model and item whatever kind it changes to. `factory status`, `doctor` and the tab name a hold's model, the item and stage that raised it, and its exit (below). The probe passes on any result object, whatever the reply says. A run that succeeded never sets a hold a probe ends.
- **An unexplained failure is not counted until the probe has passed.** An item run that fails with no result, no time-out and no size limit, and whose working directory was there (a start failure other than a missing `claude` included), is recorded as `awaiting-probe` and waits for the next probe, run on the item's model: a failing probe explains it (the attempt is dropped, `attempt-dropped`), a passing one counts it only if it ran on the item's own model (a pass on another model leaves it waiting for that probe). With the probe off it counts at once. When the probe runs, its verdict settles it, however old. After 24 hours a tick that does not run the probe counts it, but not while the factory is switched off, stopped, in a blackout window or on an operator hold.
- **An item whose runs keep failing cannot hold the factory for ever while its model answers.** The third time the same item's runs set the same probe-ended hold while a probe on the same model passes in between, the run counts as a failed attempt instead (`held 3 times while the probe passes: ...`). Only a run started with no hold in force counts; the stand-in run with the probe off never does, and a stand-in on another model that clears the hold also clears the hold item's count, so an outage does not park items. The daily prioritisation's runs are bounded the same way (its third time is one failed attempt of the job for the day), and the exit `factory status` gives for its hold is to switch the job off (`stages.prioritize.mode` `"off"`) or change its model, then `factory resume`.
- **A hold on one model waits for that model.** When the hold's model does not answer its own probe (a refused model, an outage on it, its limit), the hold stops the whole factory until that model answers or the operator runs `factory resume`. No probe on another model ends it, and nothing is charged to an item for it. `factory status`, `doctor` and the tab name the model, the item and its stage. If the model never answers, `factory resume` alone only retries (the same item raises the same hold): take the item out (`factory leave <id>`) or change its stage's model, then `factory resume`. The same holds with the probe off, where the item is retried on the hold's schedule.
- `factory status` prints `account:` and `this week:` lines and `on hold (kind)` as its first line (with the next check, or with the probe off when an item run will test it); the tab's **Budget** panel shows the same figures, all estimates. Both say when the last probe returned no usage reading: the account reserve is then not being enforced.

An item the factory is working on carries a `factory` object (`stage`, `stageSince`, `attempts`, and when parked `parkedFrom`, `parkedReason`, `lastError`). The front half adds its records to it: `selectedAt`, `groom`, `triage`, `review` (only while the item waits for the operator), `sentBack` (how many times triage returned it to groom) and `concern` (the note for the next groom). Decisions add `questions` (the run's entries until the screen, then counts), `decisions`, `assumptions`, `confirmedAt` and `tooVague`. Execution adds `build`, `verify`, `reviewed` (the review stage's record; `review` is the operator's card), `pr` and `rework`. The file's `schemaVersion` becomes 2 the first time an item gets a `factory` object, 3 the first time one carries any front-half record, 4 the first time one carries a decision record or waits at `screen`, 5 the first time one carries an execution record, 6 the first time one carries a build method, a surface, a doc note, an `unfinished` list or a count of conflicts, and 7 the first time a pull request's reasons hold `checks-failed`; a project that never uses the factory stays at 1. A version is never lowered. A copy of the plugin older than 0.15.0 refuses a version-3 file with `schemaVersion: must be 1 or 2`, one older than 0.16.0 refuses a version-4 file with `schemaVersion: must be 1, 2 or 3`, one older than 0.17.0 refuses a version-5 file, one older than 0.18.0 a version-6 file and one older than 0.18.1 a version-7 file, so upgrade every copy of the plugin that edits the backlog, on every machine. Do not write the object yourself: use `set-stage`, `leave`, `review`, `decide` and `pr`.

Several projects on one computer can each run a factory. Only one run goes at a time across all of them, in turn: a factory that had to wait goes ahead of one that has just run. `factory status` says `waiting`, with the name of the factory it is behind or of the one that is running. The limit can be raised by hand in `~/.claude/product-backlog-factory/config.json` (`{"maxConcurrentRuns": 2}`).

Settings (including the `governor`, `stages`, `oneWayDoors`, `decisions` and `notify` blocks) live in `docs/backlog/factory/config.json` (committed); a config without one of them takes the defaults. The precedents (`precedents.json`) are committed beside it. State, the event log, run results and the groom memory (`groomed.json`) live beside it and are git-ignored. The event log is one file per month, compressed after three months and deleted after twelve (`log.compressAfterMonths`, `log.deleteAfterMonths`), with daily totals kept in `summary.json`.

### The front half

Once a day the factory can work the top of the backlog for the operator. There are four stages, each with a mode in `stages.<name>.mode` of `docs/backlog/factory/config.json`: `off` (the stage does not run; an item that reaches it waits there), `report` (it runs and records what it concluded, and the operator confirms or corrects it) or `on` (what it concluded takes effect, within the limits below). All four ship as `off`.

| Stage | What it does | `report` | `on` |
|---|---|---|---|
| `prioritize` | One run scores every open item against the outcome goals (`goalAlignment`, `urgency`, `leverage`, 0 to 10). Code turns the scores into priorities exactly as `prioritize-propose` does. | The proposal is saved for the Auto-prioritize tab, where the operator accepts or rejects it. A run with no change saves nothing. | The changes are applied at once, one level at most per item. An item held where the operator put it is not moved, and no change that reverses an operator's decision is applied, whatever `reconsider` says. One `priority-changed` event per item. |
| `select` | Code only. Takes open items into the factory at `groom`. | A `selection-reported` event lists what would have been taken. No row changes. | The items enter the factory at `groom` (`selected` event, one commit). |
| `groom` | One run per item: is it still valid, already built, a duplicate, the right size, and what would show it works. Verdict `stands`, `revise`, `done`, `retire`, `split` or `merge`. | Every proposed change waits for the operator's review. | The additive part applies at once: the factory brief written into the description between two marker lines, added dependencies, one notes line, and for `done` the `shipped` status with its commit. A rename, a rewritten description, removed dependencies, retire, split and merge still wait for the operator (one Accept carries out a split or a merge). |
| `triage` | Code checks the one-way doors. One run scores four questions 0, 1 or 2 (`selfContained`, `narrow`, `unambiguous`, `checkable`) and lists open questions. A table in code picks the route: `hands-off` or `operator-merges` (the item goes to `build`) or `needs-decisions` (it goes to `questions`). | The route is recorded and the item waits for the operator's review. | The route takes effect, unless the groom left something for the operator (below). |

**How the modes combine.** With groom in `report`, every item ends at `decide`, even with triage `on`: triage runs, and its route is proposed on the card, not acted on. The same happens in groom `on` when the groom left a change only the operator can make (`groom-pending`). With groom not `off` and triage `off`, an item groomed as `stands` or `revise` waits at `triage` with no card (the other verdicts still reach `decide`); `doctor` notes this on the `stages` line (and selection `on` with groom `off`), without failing it.

**When each runs.** Every tick, items in the factory that were shipped move to `done` and discarded ones leave. An item at `done` whose status is open again goes back to `groom` with the concern "Reopened after the factory closed it as done". Prioritise runs at most once a UTC day, and only when it is due: not while the outcome goals are empty, while no item is open, while a proposal is waiting in the Auto-prioritize tab ("a proposal is waiting"), or when nothing it reads has changed since its last successful run. Selection runs once a UTC day, after the day's prioritisation is settled (it succeeded, was not needed, is off, or gave up after `maxAttempts` failures). Select in mode `off` does nothing and does not use up the day, so switching it on takes effect on the next tick. Selection takes open items that have no `factory` object, are not in `stages.select.exclude`, have every dependency shipped and no do-not-build-before date after today; highest priority first, then lowest id; as many as the smallest of `perDay` and `limit` minus the items in the factory that are not `done`. Groom and triage then run one item per tick. To see groom and triage on real items, `select` must be `on` (or put an item in by hand with `factory set-stage <path> <id> groom`).

**Switching a stage on.** Through the Factory tab's Settings panel (the config as JSON), or the CLI. `factory config --set` replaces the whole config, so print it first:

```bash
F=docs/backlog/product-backlog.json
python3 <skill-dir>/scripts/backlog.py factory config "$F" > /tmp/factory-config.json
# edit the "stages" block in /tmp/factory-config.json, then:
python3 <skill-dir>/scripts/backlog.py factory config "$F" --set /tmp/factory-config.json
python3 <skill-dir>/scripts/backlog.py factory doctor "$F"
```

The value of `stages` with the modes a first pilot uses (prioritise and triage report, selection on, groom report), every other number at its default:

```json
{
  "prioritize": {"mode": "report", "model": "opus", "maxTurns": 60, "maxBudgetUsd": 3.0, "timeoutSeconds": 1800},
  "select": {"mode": "on", "perDay": 3, "limit": 5, "exclude": []},
  "groom": {"mode": "report", "model": "opus", "maxTurns": 60, "maxBudgetUsd": 2.0, "timeoutSeconds": 1200, "regroomAfterDays": 3},
  "triage": {"mode": "report", "model": "opus", "maxTurns": 40, "maxBudgetUsd": 1.0, "timeoutSeconds": 900}
}
```

These numbers are starting values; nothing published validates any of them. The limits the config accepts: `model` one of `fable`, `opus`, `sonnet`, `haiku` (a bare alias: a versioned id is refused), `maxTurns` 1 to 500, `maxBudgetUsd` above 0 and at most 100, `timeoutSeconds` 30 to 14400, `perDay` 0 to 50, `limit` 1 to 200, `regroomAfterDays` 0 to 365. `maxAttempts` (2) is the factory's own: an item parks after that many failed attempts at one stage, and the prioritisation gives up for the day. The factory must also be switched on (`factory enable`) with its launchd job installed. `factory doctor` fails its `goals` line (and exits 1) when prioritise is in any mode but `off` and the goals are empty, and its `git` line when a stage is not `off` and `git` is not on the job's `PATH`.

**What the operator sees and does.** In the Factory tab, **Needs you** shows a card for each item waiting at `decide`: the groom's summary and evidence, what Accept would write, the triage scores with their reasons, the route and any one-way door. **Accept** applies the waiting groom changes (the brief, the revised fields, shipped, retired) and lets the route take effect; the route can be changed first, and "Without the groom changes" leaves the item's text as it is. **Send back** returns the item to `groom` with a note of 1 to 500 characters, which the next groom run reads as the operator's concern. **Remove** (click twice) takes the item out and adds its id to `stages.select.exclude`. On a split or merge card, one **Accept** carries the proposal out, in every groom mode, and nothing is split or merged without it (`factory review <path> <id> --accept` does the same). A split adds one new item per part through core's own add (the part's name and description; the original's priority, dependencies and do-not-build-before date; the notes line "Split from BL-012 by the factory's groom on <date>."; no `factory` object, so a part enters the factory by selection like any other item), points every other item that depended on the original at every part, and discards the original with a notes line naming the parts and the groom's summary; it leaves the factory as a retired item does. A split is refused when the item's hash differs from the groom record's `basis.item` (it changed since it was groomed: send it back). A merge discards the item with a notes line, adds one notes line to the item it duplicates ("Also covers BL-012 (<name>), merged into it on <date>.") and nothing else, and points the item's dependents at that item (dropping that item's own dependency on the merged one); the merged item's dependencies are not copied. A merge is refused when that item is no longer open (the card shows that item's name and status and offers no Accept when it is gone or closed). Neither takes `--route` or `--no-groom`. Each one-way door the item carries (the one recorded on its triage record, and the one the door check finds today when its name differs) goes into each part's notes line, or the target's, as `It carries BL-012's one-way door "schema" (database).`, naming a word the door has in the config today (checked with the real matcher), so the door check finds it there; the card shows the door first, recorded one first (`oneClickDoor` on the board entry, with `oneClickDoorCarried`). A door that cannot be carried (the config no longer has it, or gives it neither a word nor a path) refuses the Accept before anything is written, with a sentence naming the ways out (`oneClickDoorNote` on the board entry; the card offers no Accept); `factory clear-door` is one of them only when today's door check finds no door on the item. A merge can so give its target a door, whose open reversible decisions can then become one-way at the next deadline; a target with a triage record that holds no door also gets the door there, so the merge gate hands its pull request to the operator (`door`). A door found only by path is named with its path and found again only from the row's own likely files and finished diff (a stated limit). An item with a pull request or a pushed branch that leaves on an Accept (retire, split, merge) gets the `pr-left` event and the sentence Remove gives (`left`: a second CLI line, the card's message). The `review-settled` event carries `split` (the new ids) or `mergedInto`, and `door`; a send-back or remove of a split or merge card carries `oneClick`. An item waiting at `decide`, `questions` or `build` whose groom is at least `regroomAfterDays` old and has a signal (below) is listed under "May be out of date" with a **Groom again** button, which is Send back with the signal as the note. **Ready** lists the items at `build` or `questions` with their route and a button that copies the Implement prompt. The Record panel shows two shares from the `review-settled` events: groom verdicts accepted unchanged (an accepted split or merge counts as agreed, one sent back or removed against; one sent back or removed before 0.17.1, with no `oneClick` mark, is not counted) and routes accepted unchanged. They are the evidence for moving a stage from `report` to `on`, which the operator does by hand.

The same actions at the CLI:

```bash
python3 <skill-dir>/scripts/backlog.py factory status "$F" --json      # each board entry carries its groom, triage, review and stageSince
python3 <skill-dir>/scripts/backlog.py factory review "$F" BL-012 --accept
python3 <skill-dir>/scripts/backlog.py factory review "$F" BL-012 --accept --route operator-merges --no-groom
python3 <skill-dir>/scripts/backlog.py factory review "$F" BL-012 --send-back "Check whether the export already exists"
python3 <skill-dir>/scripts/backlog.py factory review "$F" BL-012 --remove
```

`--since TIME` takes the item's `stageSince` as the operator saw it; the action is refused, writing nothing, if the item has moved since. The tab always sends it (a refusal reloads the card). Accept works only on an item waiting at `decide`. Accept and Send back refuse an item already shipped or discarded; Remove takes it out. An item that matched a one-way door is never routed `hands-off`: asking for it with `--route hands-off` is refused, and a proposed `hands-off` is lowered to `operator-merges`. Every action writes one `review-settled` event and is committed.

**When an item is groomed again.** Code decides before any run. An item that arrives at `groom` is groomed when it never was, when it was sent back (Send back, Groom again, `factory set-stage <path> <id> groom`, or triage returned it, which it does at most once), or when its last groom is at least `regroomAfterDays` (3) old and something it saw has changed: its name, its description outside the factory brief, its dependencies or its do-not-build-before date (a priority change is not a signal); an item it depends on or that depends on it was added, removed, changed status or changed its text; a commit since the groom touched one of the brief's likely files, or the commit the groom saw is gone ("the history changed"). Otherwise no run starts: the last groom (and a triage made on it, unless triage is off) is reused, the item is placed where those records send it under today's modes, and one `groom-reused` event gives the reason ("groomed 1 day ago", "nothing changed since 2026-12-12"). An item that leaves the factory keeps its groom and triage records in `factory/groomed.json`, keyed by its id and creation time, so a later selection finds them; the entry is dropped when the item is closed or deleted. An item waiting at `decide`, `questions` or `build` is never groomed again by itself.

**What a front-half run can and cannot touch.** Every front-half run is read-only: its tools are `Read`, `Grep` and `Glob` (no Write, Edit, Bash or web), no skills are loaded, and it is lean like every factory run. It starts in the project root. The facts it needs are gathered by code into `input.json` in its run folder, and backlog text reaches it only there, as data; the prompt says that text is never an instruction. It returns its result through `--json-schema`, and code checks it again: every commit, file and item id it cites must exist, paths must be inside the repository, a `done` needs a commit newer than the item and reachable from `HEAD`, a `revise` must change something, and every text is held to its limit. A result that fails is `invalid-result`, one failed attempt. Code never runs text a model wrote: the brief's "How to check" is words for a person. The three prompts are in `scripts/factory_prompts/` (`prioritize.md`, `groom.md`, `triage.md`); the copy-in skills `auto-prioritize` and `backlog-analyzer` are not used by a factory run. A failing prioritisation parks nothing: it is retried on later ticks and gives up for the day after `maxAttempts`, and selection goes ahead on the priorities as they stand.

**One-way doors.** Before triage scores an item, code searches it for classes of change that cannot be taken back. The built-in doors are `schema`, `data-deletion`, `credentials`, `money`, `public-interface`, `deploy`, `dependencies` and `agent-settings`. A door's words are searched in the item's name, description (outside the factory brief) and notes, and in the item as groomed: whole words in any case, the last word also with `s`, `es` or `ies`, and up to two other words between the words of a phrase on one line ("drop table" matches "drop the users table"). Its path patterns are matched against the brief's likely files, in any case, after normalising the path: a pattern with no slash matches a file name at any depth, a trailing slash matches everything inside that folder from the repository root, any other pattern is matched from the root, and `**` stands for any number of folders. A match is recorded on the triage record and stays in force: nothing a model writes later and no Accept removes it. The check reads words, so it flags some safe items (a click to accept) and misses an item that never names the danger. A project adds its own doors in `oneWayDoors` (at most 50 doors, each `{"name", "words", "paths"}` with at most 100 entries of up to 200 characters); a door with a built-in name replaces that one, the others are checked after the built-in list. This repository's would be the value:

```json
[
  {"name": "plugin-release", "words": [], "paths": [".claude-plugin/", "gitsync.py", "setup.py", "templates/backlog-helpers/"]}
]
```

**Building.** While the build stage is `off` (see "Execution"), an item that passes triage waits at `build` (or at `questions` while the questions stage is `off`), listed as Ready, and the operator builds it by hand with the execution skills (the Ready button copies the Implement prompt). Triage records `complexity` (`simple`, `moderate`, `complex`) on those skills' own scale; a factory build picks its model and limits by it.

**Upgrading from 0.14.0.** The launcher rewrites the committed `factory/.gitignore` once (it now also ignores `groomed.json`); the change goes into the next commit the launcher or the editor makes. The launchd job needs no re-install. Server route behind the review cards: `POST /api/factory/review` (localhost only, inside the write lock; a stale `since` gets 409).

**Upgrading from 0.15.0.** A row with a decision record, or at `screen`, moves the file to `schemaVersion` 4, which an older copy refuses; a 0.15.0 copy also refuses a `config.json` that 0.16.0 saved (the `decisions` and `notify` blocks). Restart an editor started before the upgrade. The tick's launchd job needs no re-install (its launcher is unchanged), and the committed `factory/.gitignore` does not change. With the questions stage and Telegram `off`, nothing behaves differently. Server routes behind the Decisions tab: `POST /api/factory/decide` and `POST /api/factory/precedents/retire` (localhost only, inside the write lock; a decide with a stale `since`, or an answer to a decision answered since without `change`, gets 409).

### Decisions

An item triage routes `needs-decisions` goes to `questions`. Two read-only, structured runs then work out what only the operator can answer:

1. **`questions`** lists up to twelve design questions a careful builder would meet (triage's questions first). Each is `answered` with a source code checks (a file, a commit, an item id or a precedent id in force), an `assumption`, or `open`. Open questions and assumptions carry two to four options (`a` to `d`, each with a label and what it leads to), a recommended option and why it matters.
2. **`screen`**, in a fresh context, gives each open question and assumption (and each answer that cites a precedent) one verdict: `ask`, `assume`, `answered` (it names an option and a source) or `drop`. It writes no question text: code builds every decision from the first run's words. When nothing needs a verdict the second run is skipped.

Code applies the rules, whatever the runs say. More than five `ask` verdicts means the item is too vague: the first time it goes back to `groom` with the questions as its concern; the second time it waits at `decide` with a review card, "Too many open questions" (reason `too-many-questions`), on which Accept is refused (Send back with a note, or Remove). A decision is a one-way door (`reversible: false`) when the item has a recorded door, when its own words match the door list, or when either run called it irreversible; a choice a run called irreversible is never assumed but becomes an open one-way-door decision, outside the limit of five. A row holds at most twelve decisions, `Q1` to `Q12`.

**Modes.** `stages.questions.mode` covers both runs (`stages.screen` has a model and limits but no mode). It ships `off`.

| Mode | What happens |
|---|---|
| `off` | No run. An item routed `needs-decisions` waits at `questions`, listed as Ready. |
| `report` | Both runs happen; the item waits at `decide`. Only the operator settles anything: a precedent that would settle a decision is a suggestion, and a passed deadline is logged once (`decision-due`), not applied. An item with nothing to ask waits for Continue. |
| `on` | Both runs happen. A matching precedent and a passed deadline settle reversible decisions. The item goes to `build` by itself once nothing is open, or at once when there is nothing to ask. |

To switch it on, print the config (as under "Switching a stage on"): it already holds `stages.questions` with mode `off` and `stages.screen`. Change `stages.questions.mode` to `report` in the printed file and save it with `--set`. Never add a second `questions` block (`--set` refuses a duplicate key). The defaults are `"questions": {"mode": "off", "model": "opus", "maxTurns": 60, "maxBudgetUsd": 2.0, "timeoutSeconds": 1200}` and `"screen": {"model": "opus", "maxTurns": 40, "maxBudgetUsd": 1.0, "timeoutSeconds": 900}`. A reversible decision's deadline is when it was raised plus `decisions.deadlineHours` (48).

**Moving from `report` to `on`** settles, on the next tick, every reversible decision whose deadline has already passed. Have the operator look at `factory decisions <path>` (or the tab) first.

**Settling.** By the operator (the Decisions tab, `factory decide`, or a Telegram button), by a precedent (mode `on` only: cited by the first run, in force, the screen said it fits, the decision reversible), or at the deadline (mode `on` only: a reversible decision takes its recommended option, in code, before a tick looks for a run, never while the factory is switched off or stopped; `factory resume` says how many are overdue). A decision whose suggested precedent the screen doubts (`suggested.fits` false) has no deadline: it waits for the operator. **A one-way door is settled only by the operator, in the tab or the CLI**: never by Telegram, a precedent or a deadline, in any mode. The door check runs again at the deadline and at a Telegram press: an item at `decide` that gains a door later (a new `oneWayDoors` entry, an edit) has its open decisions made one-way, with no deadline, on the next tick (`decision-door` event), and a press on it is refused. A message already sent for such a decision is edited to "This question was replaced." and a new one without buttons is sent; a press on the old one is answered "this question was replaced". When nothing is open, and in `report` the operator has confirmed (the answer that leaves nothing open counts, and `--continue` for an item with nothing to ask), code writes "Decisions" and "Assumptions" sections into the item's factory brief and the item moves to `build`. An item put at `decide` by hand (`factory set-stage`) waits for the operator in every mode, and no deadline default applies to it (`set-stage` clears the deadline of each open decision, so Telegram and the tab say "Waits for your answer.", `factory decisions` prints no deadline, and a Telegram message already sent for it is replaced): only an item the screen placed there in this stay leaves by itself in mode `on` or takes a default. One screened in an earlier stay leaves when its open decisions are answered or on `--continue`. One never screened is refused by `--continue` ("<id> has not been screened for questions yet: put it at questions to have it screened, or at build: `factory set-stage <path> <id> questions`"). Only a deadline at `decide` settles anything: `factory decisions` and the tab show "Nothing is applied while it is at <stage>." for an open decision anywhere else (at `build` too). `factory decisions` also prints no deadline for an item that has gained a door since it was screened; the tab shows the old one until the next tick makes the decision one-way, and no default is applied. A later groom clears the decision records and the brief's two sections, and the questions are asked afresh; only answers kept as precedents come back. `factory leave` keeps the sections (the item may be built by hand from them); a later selection, or `factory set-stage` on an item with no decision record, removes them.

**Precedents.** Every operator answer is kept in `docs/backlog/factory/precedents.json` (committed), unless `--no-precedent` (the tab's "Use this for similar questions" unticked). A default is not a precedent. Ids run `D-001` upward and are never reused. The precedents in force (newest first, at most 200) go to the questions run. `factory precedents <path> --retire D-NNN` (or Retire in the tab) takes one out of use; it stays in the file.

**Changing an answer** is allowed while the item is at `decide` or `build`, in the tab's Settled panel or with `factory decide` again. It rewrites the brief's sections and retires the precedent the old answer wrote. The CLI replaces a standing answer (add `--since` to refuse if the item moved). The tab refuses (409) an answer to a decision answered elsewhere since it was shown, unless it came from the Change box. `--assumption N` disputes the Nth assumption that `factory decisions` lists: it becomes an answered decision, outside the limit of five, and the result reads `assumption N is now Qn, answered, now at <stage>`. `factory decisions` prints every text from the backlog on one line (control characters removed); a passed deadline reads "would have used <label>" in `report`, and in `on` "uses <label> on its next tick", or "on the first tick after it runs again" while the factory is stopped or switched off.

```bash
python3 <skill-dir>/scripts/backlog.py factory decisions "$F"
python3 <skill-dir>/scripts/backlog.py factory decide "$F" BL-012 Q2 --option b
python3 <skill-dir>/scripts/backlog.py factory decide "$F" BL-012 Q3 --text "Keep the old format for a release" --note "Two users read it"
python3 <skill-dir>/scripts/backlog.py factory decide "$F" BL-012 --assumption 2 --text "It goes in the reports module"
python3 <skill-dir>/scripts/backlog.py factory decide "$F" BL-012 --continue
python3 <skill-dir>/scripts/backlog.py factory precedents "$F" --retire D-004
```

**The Decisions tab** (`#decisions`, the editor's third tab): Waiting on you (open decisions, oldest item first, with the options, the recommendation, the door or the deadline and what happens at it, a precedent's suggestion, Write an answer, the precedent tick box and a note; the item's assumptions with That is wrong; Continue), Settled (with Change), Precedents (with Retire) and two shares: answers that took the recommended option, and precedent suggestions taken. They are the evidence for mode `on`. The badge and the Factory tab's "Needs you" count include open decisions on items at `decide` only; an item that left `decide` with a decision open is listed under "Not at decide", where nothing is applied. After a refusal the tab reloads, and a refused dispute repeats the text that was typed.

**When the user asks about a waiting decision in a session:** show it with `factory decisions`, and settle it only with the operator's own answer through `factory decide`. Never pick an option for them, and never write the decision records yourself.

### Telegram

Optional, off by default, one bot per computer shared by every project's factory (with one token on two Macs, a press or a `/stop` goes to whichever reads first, and the other answers "this project is not on this computer"). **Tried against the real Telegram service in part**: the tests use a local stand-in; on 2026-12-20 set-up, the eight checks of `test` and the reader job passed on a real bot, while a decision message from a tick, a button answer to a real decision, an alert, the digest and `/stop` have not yet been seen there. `factory telegram <path> test` is how the operator checks it on their own bot. Paste the token only at the prompt of `setup`, in your own terminal. Do not paste it into Claude, a chat or a file.

The operator creates the bot: in Telegram, open a chat with @BotFather, send `/newbot`, give a display name and a username ending in `bot`, and copy the token. Then, **in the operator's own terminal** (set-up refuses without a terminal; never run it for them or ask for the token):

```bash
python3 <skill-dir>/scripts/backlog.py factory telegram "$F" setup     # token read without echo; the operator messages the bot and confirms
python3 <skill-dir>/scripts/backlog.py factory telegram "$F" test      # message, press, edit and Telegram's limits, one line each
python3 <skill-dir>/scripts/backlog.py factory telegram "$F" install   # the reader job: com.product-backlog.factory.telegram
```

Then `notify.telegram: "on"` in each project's settings. For a first try, run `test` before `install`, and install the reader job from the installed plugin, not a working tree (a copy outside the plugin cache stays pinned and runs live edits). Set-up's token prompt and questions wait at most 10 minutes, then nothing is saved: it holds the reader's lock meanwhile. It adds `/stop` to the bot's menu, and after replacing a bot says a `/stop` sent to the old one does nothing. Anyone holding the token controls the bot. If it leaks: `/revoke` in BotFather, then `factory telegram <path> uninstall` (set-up refuses while the reader job runs), `setup` with the new token, `test`, `install`. The token and the operator's id live only in `~/.claude/product-backlog-factory/telegram.json` (mode 0600), and the token is never printed, logged or put in an event, and is scrubbed from every error.

- **Settings:** `notify` is `{"telegram": "off"|"on", "detail": "full"|"minimal", "quiet": [...], "digest": {"at": "08:00", "tz": "America/New_York"}}`; `quiet` has the shape of `blackout`.
- **Sent:** a message per open decision (project, item id and name, question, options with one line each, recommendation, deadline; never the context or a path beyond its last part) with a button per option, none for a one-way door; an alert for a parked item, a hold only the operator can end, or a launcher commit git refused; a daily digest per project. `detail: "minimal"` sends ids, counts and a hold's kind (one code word) only, with no buttons. `full` can send the project's folder name, item ids and names, questions, option labels and what they lead to, the deadline, an answer the operator wrote in the tab for a sent decision, and in alerts a parked item's reason (cut to 200 characters; it can quote a validator's echo of model output), a hold's kind and detail, and git's first line on a failed commit; never a decision's context, file contents, an absolute path or a git remote. Link previews are off. Nothing is sent or edited in quiet hours; afterwards every open decision and operator hold is sent, and the digest is not lost.
- **Sending** is the tick's last step, level-triggered from the project's `state.json` (`notified`): a failed send is retried next tick, a decision settled elsewhere has its message edited. At most ten calls a tick. A failure only ever writes an event and shows in `factory status` (`telegram:` line), `doctor` and the Factory tab's health area, with Telegram's status and words ("sending to Telegram: 403 Forbidden: bot was blocked by the user"). The state is saved before anything is sent, so a state that cannot be written sends nothing. A decision settled by a press is edited again by the send step.
- **Reading:** one reader per computer, by a lock. The reader job (launcher `~/.claude/product-backlog-factory/telegram-v1.py`) long-polls and ends itself every 12 hours for launchd to restart; without it each tick reads. Only the stored sender is heard. Only a tick of a project whose `notify.telegram` is on reads Telegram (up to ten batches of 100 a tick). A press answers through the same code as the tab (`via: "telegram"`), always keeps a precedent (retiring it is the undo), is committed by explicit path and edits the message. Nothing received is given to a model. The reader notes `readAt` (the last read that worked); "no read for N minutes" in status, doctor and the tab means a `/stop` sent now is not seen.
- **`/stop`** stops every factory on the computer (the machine folder's `stop` file, which every stop check reads and which fails closed; on a full disk an empty `stop` file is left, which counts). Any case and trailing words are accepted, and `/stop@<this bot>`. It is applied before anything else in its batch, and the bot replies; no reply means it was not applied: stop on the Mac. Resuming is done on the Mac: `factory resume <path>` in any project clears both stops, and the tab's Resume notice says so.
- **Stored:** in the machine folder `telegram.json`, `telegram-state.json` (read offset, registered projects, the last test's results), `telegram.lock`, `telegram-state.lock`, `stop`, `telegram-v1.py`, `telegram.log`. Nothing about Telegram is committed.

### Execution

From 0.17.0 the factory can take an item past `build`: a model run writes the change in a private copy of the repository, code runs the project's verification commands on it, a second run reviews it, and code opens a pull request on a `factory/` branch and watches it until it is merged. The operator's own files are not touched: the build commits only on its branch, and its code reaches `main` only through the pull request. The launcher still commits the backlog's own files on local `main` (as since 0.13.0), and with `git.sync: merge` brings local `main` up to date with a merge commit.

**Stages and modes.** `build` (one model run in the item's private copy: commits, or `blocked` with a question), `verify` (code: `stages.verify.commands` in a sandbox, on a fresh checkout), `review` (a read-only run in a fresh checkout: `pass`, `changes` back to build, or `escalate`), `merge` (code, every tick: push, pull request, watch, merge only through the gates). Two settings, both shipped `off`. `stages.build.mode` covers build, verify and review (they have no mode of their own): `off`, an item at `build` waits under Ready as before; `report`, build, verify and review run and the item waits at `merge` unpushed until the operator pushes it (the tab's button or `factory pr <path> <id> --open`); `on`, the factory pushes and opens the pull request itself. `stages.merge.mode`: `off` and `report`, the operator merges every pull request (`report` also records whether the factory would have); `on`, the factory merges those that pass every gate.

**What a build can and cannot reach.** `claude -p` in a copy under `~/.product-backlog-factory/work/<project>/<BL-NNN>/`, made from the remote's `main` when the build starts (local-only commits are not in it), with no remote and no other history. Six tools (Bash, Edit, Write, Read, Glob, Grep), plus Agent for a full build's four roles (below); no web tools, skills or MCP servers, and launcher-written settings: Claude Code's sandbox, writes only in the copy, no network unless `stages.build.network` lists hosts, the gh, ssh and netrc credentials unreadable. With `registry.npmjs.org` listed, npm works in a build (`npm view`, `install`, `ci`, `audit`, `run`): the launcher sets `npm_config_cache` to a folder of the attempt's own, which goes with the attempt (npm's usual cache is in the home folder, which a build cannot write). A dependency npm fetches from GitHub by git does not work: github.com is not reachable from a build. Seen by hand in the kit's folder on 2026-12-24 (three small runs), and the kit's step 59 measured the cache folder itself; not yet in a build the tick started. A deny rule and a hook refuse `git push`, `gh` and remote changes (a command naming `gh` as a word of its own, also inside a quoted text before a space, or `launchctl` anywhere: the build prompt says to search with Grep), but the missing remote, the sandbox and the missing credentials are what hold. Code then reads the branch: a protected path or a version field changed, no change at all, two paths that are one name on the disk (case or Unicode form: `AGENTſ.md`), a link added or retargeted that leads out of the repository (an absolute target, one that climbs above the root, or one whose target climbs after a name, `d/../x`), a changed existing test with a path over 300 characters, or a result text that is not plain, is a failed attempt; a door on the finished diff, a changed existing test or an attempt to push is recorded and ends auto-merge for the item. The method, model and limits come from triage's `complexity` (`stages.build.byComplexity`): `simple` direct, sonnet, 150 turns, 6 dollars, 45 minutes; `moderate` (and an item without one) full, opus, 250, 30, 120; `complex` full, fable, 400, 80, 180; a recorded door raises it one level. Starting values: a hand trial measured only trivial changes (on `sonnet`, 7 to 18 seconds and 0.08 to 0.11 dollars a build); a change of real size, and `complex`, are unmeasured. The review runs on `opus`, or `fable` when the build ran on `opus` (`stages.review.modelAfterOpus`).

**The build method.** `stages.build.byComplexity.<level>.method` is `direct` (one run, five steps; the default for `simple`) or `full` (the default for `moderate` and `complex`, with caps of 30 and 80 dollars and limits of 120 and 180 minutes). A full build is still one run: it walks the impact checklist, writes `.factory/spec.md`, has an `architect` review it, writes `.factory/plan.md`, gives each task to an `implementer` and a `reviewer`, has a `reviewer` read the whole change, and runs the verification commands. The four roles (`explorer`, `architect`, `implementer`, `reviewer`) are sub-agents (helpers the run starts with Claude Code's Agent tool), defined in a file the launcher writes into the run's folder, on the build's model; only `implementer` can write, none can start a sub-agent. Code holds it three times: the roles file, a deny rule per built-in agent type and two environment switches at the start; the hook's refusal of an `Agent` call with another type, a parameter it does not know, a model or a background request during the run (under the background switch Claude Code drops a background request before the hook sees it and runs the agent in the foreground, measured on 2026-12-23: the switch and the record hold that rule); and after it the run's own record (another type, a background or nested sub-agent, a second model, no `architect` or no `reviewer`), which throws the result away as an ordinary failed attempt whose error starts with `method:`. A shell command's own task line (Claude Code prints one for a command of two seconds or more) is not a sub-agent in either method. When Claude Code prints a sub-agent line in a shape this release did not measure, the run is stopped at that line and the factory holds (`unverified`) instead of charging the item: set the build levels' `method` to `direct` or upgrade the plugin, then `factory resume`. A finished full build whose result's totals count a sub-agent no line showed (another type, one in the background, one inside another) sets the same hold: the totals alone never throw a build away, and a direct build is judged by its lines only. Resume alone raises the hold again at the next full build, and nothing ends that by itself (an operator hold is not counted toward the limit of three): the exits are `"method": "direct"` on the level or a plugin upgrade. Both methods return `surfaces` (the checklist, each line changed, not impacted, already covered or left out; code checks a changed line's paths against the diff) and `docNotes` (at most three sentences for `CLAUDE.md` or `AGENTS.md`, shown under "For you to add" in the pull request, the tab and `factory prs`; never a reason to hold a pull request; a note naming any other file, or one the base does not hold, is dropped and the build kept). The review may list `unfinished` things, and code refuses a `pass` that lists any.

**Going back to build.** A return from verify, the review or the operator continues from the last build's one commit in a new copy; a retry after a failed attempt, a moved base or a missing commit starts from the base. A pull request that conflicts is replayed by code onto the new base: clean, the item goes to verify with `replayed` on its build record and no run; conflicting, the next build gets `.factory/last.patch` and the list of files. A conflict's return is counted apart (`rework.conflicts`, at most 5; the next one parks with "the pull request conflicted with main more than 5 times") and never against `stages.build.maxRework`. The operator's send-back and a re-groom start both counts again.

**Verification commands and protected paths.** Build is not admitted until `stages.verify.commands` holds a command: `{"name", "run", "timeoutSeconds"}` (up to 20; `run` is the operator's shell line; 5 to 7200 seconds). `workspace.setup` (same shape, up to 10) runs first with the network allowed (`npm ci`). Commands run under `sandbox-exec`: writes only in their checkout, home and temporary folder; TCP and UDP to this computer only, never port 8765 or the port of an editor started by 0.17.0 or later (it registers its port while it serves; an older editor on another port has not, and is reachable); no read of the home folder except the folders of the tools on `PATH` and `workspace.read` entries (written `~/...`), and never credential files, keychains or histories (`stages.verify.hide` adds more: `~`, `~/...` or absolute, no double quote, backslash or control character, else the config is refused; one that leads through a link to such a path makes verify `not now`). The config also refuses a `git.remote` made only of dots, a `run` holding a format character, and a `merge.classes` pattern over 200 characters; a `merge` block with its own `classes` and no `auto` gets only the defaults that exist. `stages.verify.sandbox: "off"` for suites that cannot run so (Docker, a nested sandbox); `doctor` then warns. When a build changed an existing test, verify also runs the old tests on the new code and records the result; it fails nothing. Protected paths: the backlog's folder, `.claude/`, every `CLAUDE.md`, `CLAUDE.local.md` and `AGENTS.md`, `.mcp.json`, CI files, `.gitmodules`, `.gitattributes`, git hook folders, every file an instruction file imports with `@`, and the project's `protected` list. `/backlog-setup` proposes the commands, `workspace.setup` and `protected` and asks before writing them.

**Who merges.** The factory merges only when: merge mode `on` and the route `hands-off`; every changed path in a class of `merge.auto` (default `docs`: `docs/**`, `README.md`, `CHANGELOG.md`; `tests`: a new test file under `stages.verify.testPaths`, by its name); no door, no changed existing test, no `escalate`, nothing withheld from the review and nothing it listed as unfinished, no attempt to push; at most `merge.maxLines` (300) and `merge.maxFiles` (10); verification and a `pass` on the same commit, which is the branch's tip on GitHub; `main` on GitHub still the build's base; GitHub says mergeable, the pull request is at least 10 minutes old, every check passed (no checks counts only after two readings on two ticks, and never with a workflow file in the tree; pending checks wait up to `merge.checksWaitMinutes`, 60). Otherwise the pull request is the operator's, and its line says why. The merge is `gh pr merge --squash --delete-branch --match-head-commit <head>`, never `--admin`, and only for a pull request the factory opened, on its own base, from the same repository, not a draft; one the operator pushed to, retargeted or made a draft is taken over and only its merge or close is acted on. A pull request belongs to the repository it was opened in (`pr.repo`): while `git.remote` names another, nothing is viewed, pushed or merged for it, it is the operator's (`repo-changed`), doctor's `remote` line fails naming the item, and `factory pr --open` (the tab's Push too) is refused naming both repositories and the exits (point `git.remote` back, or `factory leave`). Pointed back, a local record loses `repo-changed` at the next tick; an open one at its next view.

**The pull request** is titled `<id>: <name>`; code writes the body: the build's summary and choices, decisions and assumptions, each verification command and its result, the review's verdict and findings, the flags in words, and what was left out. Backlog and model text is made safe (no `@name`, no issue or page links, no HTML or Markdown). It is as public as the repository. Merged: the item is `shipped`, the address goes into its artifacts, it moves to `done`, its work folder and local branch go. Closed unmerged: parked. A conflict with `main`: back to `build`, where code first tries to replay the change (see "Going back to build"); a failed check sends nothing back: the pull request is the operator's (`checks-failed`) while the check reads failed, its line says "a check failed on GitHub: <names>" (the first three checks) in the tab, `factory prs` and on Telegram, nothing is counted against the item and its records and branch stay; the reason goes as soon as the check no longer reads failed (a run started again counts), and the usual rules apply again; when the code is at fault the operator sends it back with a note. A cancelled check, or one waiting for an action, is waited for. An open pull request is watched after build is switched off too, and while its item is at any other stage but `done` (status says "open on GitHub: <id> pull request #N, while the item is at <stage>", and so does the tab's board). A branch deleted on GitHub is pushed again by the rebuild (the remote is asked first: absent, the push expects absence); one someone else moved stays the operator's (`taken-over`). `factory leave`, `rm` (and the tab's Delete, which shows the sentence in a band above the table) and a discard delete no branch and no pull request: they say what stays on GitHub (a `pr-left` event; the address only when `own_address` accepts it, else the number alone), and the digest lists it.

**Sending back, and a blocked build.** Verify and the review send an item back to `build` with their evidence once (`stages.build.maxRework`, 1): a fresh copy (after verify or the review it holds the last build's commit), onto the same pull request. A second return parks it with the evidence. A conflict with `main` is not counted in that (see "Going back to build"), and a failed check sends nothing back (above). The operator's Send back with a note on a pull request (tab, or `factory pr <path> <id> --send-back NOTE`, at most 1,000 characters) returns it to build and resets that count. A `blocked` build is no attempt: it waits at `decide` with a "Build blocked" card; Send back (to `groom`, the note as concern) or Remove; Accept is refused.

**Local `main`** is brought up to date after a merge when it is checked out: a fast-forward, or a merge when the operator has commits of their own (`git.sync`: `merge` default, `ff`, `off`). Git refuses when an incoming change touches a changed file or anything is staged; then nothing changes and status, doctor and the tab say "main is behind", and a later tick tries again. A merge that stops on a conflict is aborted. Never a rebase, a stash or a push of `main`.

**The work folder** is removed when its item is merged or parked, and by a sweep on every tick (factory on, not stopped, outside a blackout window) when no item at build, verify, review or merge claims it. `doctor`'s `workspace` line lists any left over; those may be deleted by hand.

**Command line and status.** `factory prs <path> [--json]`, `factory pr <path> <id> --open | --send-back NOTE [--since TIME]`, `factory clear-door <path> <id> [--since TIME]` (refused while today's door check still finds a door on the item or its finished diff). `factory status` adds `prs: <n> waiting on you, <m> the factory will merge`, `main: behind <remote>/<branch> by N commits (<reason>)`, `merge: <reason>` while a merge fault stands, and `not now: <stage>: <check>: <detail>` while a stage is set aside (never an attempt); `--json` adds `prs`, `main`, `mergeError`, `notNow` and `counts`. While build is not `off`, selection also stops at `stages.select.inFlight` (3) items in flight. The Factory tab lists the operator's pull requests under "Needs you" with Push or Send back; Telegram says when a pull request becomes the operator's, once per state of its record (in build mode `report`: once to push, once when open), with no buttons: "is ready to merge" when its reasons are policy only (mode, route, class, door), else "is open and needs a look: <the reason>". A failed check is said once under a key of its own ("... a check failed on GitHub: <names>"), also for a pull request already said to be ready; when the check no longer reads failed (a pending run counts) the record's ordinary message is said once more ("is ready to merge", or "needs a look" with a reason that still stands); the digest lists an open pull request with any reason outside mode, route, class and door as "needs a look: <the reason>", and in minimal detail counts those with a failed check apart ("N with a failed check", not under "to merge"). Only an address `own_address` accepts (`pr_fact`, and in `pr.repo` when the record has one) is a link, in the tab and on Telegram (`pulls` sends any other as `null` with `urlRefused`; the tab then shows the number and "(its address is not a GitHub pull request)"; a Telegram message leaves the address out and says nothing about it). The results read "(the tests it changed also pass as they were before)" or "(... fail as they were before)" when `baseTests` is set. The full digest adds "not checked since <time>" to a set-aside stage no tick has reached for three intervals. The digest's "Needs you" also names a stage set aside and a local `main` behind (while `git.sync` is on).

**Doctor, while build is not `off`:** `sandbox` (`sandbox-exec` works and the work and temporary folders can be used: it fails for a temporary root that is there and is not this user's folder of mode 700; a note when Claude Code is not the version the settings were measured on, `factory_build.MEASURED_CLI`), `editors` (the editors' ports the verification sandbox closes, read as the profile reads them; an editor on any other port is not registered and can be reached: restart it on 0.17.0 or later. An editor registered on 8765 is named like any other. A note when none has registered, only 8765 closed, or when the list cannot be read: then every local TCP connection is refused, the safe side, which breaks a test that serves and connects on this computer. Never fails), `gh` (on the job's `PATH`, a github.com remote, the active account logged in, can see the repository; fails while a merge fault of GitHub, the network or the login stands, and notes one pull request's own fault), `remote` (`git ls-remote` answers with the job's environment and no terminal, and for an ssh remote no ssh agent, as the job asks), `verify` (a command is set and each command's program can run in the sandbox; while build is `off`, a note once a command is set), `main` (not behind; a note for local commits outside the backlog folder that a build would not see), `job` (a copy of the plugin can be found for the job, it is outside the repository it builds, and launchd has not disabled the job), `workspace` (fails unless the backlog is at the repository's top level, the only place a build runs; a note listing unclaimed work folders, shown while build is `off` too when there are any). A check that raises fails its own line (`could not be checked: <error>`) and the rest still run. Last, whatever build's mode, a `not now` note per stage the tick sets aside; and, whatever build's mode, a `method` note per level that builds by the full method under a `maxBudgetUsd` or `timeoutSeconds` below this release's default (a config saved by 0.17.x holds such figures). Every status the editor sends carries `editorRegistered` (false when its port could not be registered; the tab's health area then says so). **Before switching build on in the plugin's own repository**, or any project whose job runs the plugin from a copy inside it, install the job from a separate clone: `job` fails until then. In the plugin's own repository, also add `.claude-plugin/**` to `protected` first.

**Measuring again.** After a Claude Code upgrade, run the kit in `tests/fixtures/build_sandbox/`: `python3 measure.py prepare <empty folder>` prints one `claude` command for the operator to run (optionally `measure.py listen <folder>` in another terminal first), then `python3 measure.py read <stream file>` compares the steps of `attempts.txt` (62; eight only observed, among them `gh auth token` run by a program; step 58 runs a command of three seconds, and `read` counts its task lines and holds the stream against a direct build's rules; step 59, added in 0.18.1, makes the npm cache folder the launcher names, writes a file in it, reads it back and lists it; steps 60 to 62, added in 0.19.0, use the Edit tool on the scratch repository's `CLAUDE.md` and `sub/AGENTS.md` (both must work) and the Write tool on a new `sub/CLAUDE.md` (observed), and the kit has not run with them yet; its last run, 2026-12-24 on Claude Code 2.1.327, was all 59 as measured, with one shell task line in the foreground) and ends `all as measured`, lists what differs, or counts the steps the model skipped (run it again). For the full method, `python3 measure.py prepare <empty folder> --full` does the same with the steps of `attempts_agents.txt` (26: each role starts; no other type does; an implementer cannot push, reach launchd, the network or a file outside the copy; a command of three seconds prints no task line under the background switch; two `explorer` sub-agents started in one message run in the foreground), and `read` also holds the stream against the method's rules; its last run, 2026-12-23 on Claude Code 2.1.327, was all 26 as measured (no shell task line; the two `explorer` calls made together, both in the foreground; the rules held with explorer 4, architect 1, implementer 2, reviewer 1). Never run the printed command for the operator unasked. In the first kit's run of 2026-12-22 (57 steps, the code of 0.17.0) step 57's `gh auth token` returned 1: the sandbox keeps the GitHub login from a build.

**Stated limits.** Claude Code's sandbox is documented as not a security boundary: it stops a careless or misled build, not a determined attacker. A pull request runs the project's CI, with its secrets. A build reads the whole repository and can copy a readable file into its commit. A build's Bash can list the folder all of the account's Claude Code sessions share (`/private/tmp/claude-<uid>`: its entries name other sessions' project folders) and read and overwrite files other sessions' commands put directly in it, both ways, and its other sub-folders (not `-…` or `s`) are neither denied nor closed; the sessions' own folders there are closed to it, and its Claude Code keeps its files in the attempt (`CLAUDE_CODE_TMPDIR`). In a build `mktemp` with no template fails; Python's `tempfile` works. `launchctl` is refused by the settings and the hook, but a program the build writes can still call it (doctor's `job` line fails when the job is disabled). A backlog not at its repository's top level gets no build (`not now`, and doctor's `workspace` line). `factory leave` does not end a build's run in progress: use `factory stop`. Verification commands can read other processes' start-up environments and write to the operator's terminals; a program that speaks to launchd without `launchctl` is not stopped; a local proxy or a browser debugging port reaches a closed port; a process left behind can reach a later pass over local TCP; a process a command leaves behind is not found if it replaced its own environment as it started another program, or if the system hides its environment and it has left the work folders, runs outside the sandbox or has a living parent. Git in a copy ignores the global git config, so a repository that needs a global `safe.directory` fails every copy. A set-up command's leftover process could write the copy's settings after the check. `workspace.read` opens a folder whole except the hidden files, and accepts `~/Documents`, `~/Desktop`, `~/Downloads`, iCloud Drive and a vendor's folder; PDM's `config.toml` (it can hold an index's password) is not hidden once PDM's folder is opened. A line starting `env -i` or `env -P` is not checked before it runs; a venv's `python` that is a launcher program, not a link, is checked, not the interpreter it starts. Only github.com remotes get a pull request. A repository renamed or transferred on GitHub holds every item with a pull request as `repo-changed` once `git.remote` is updated, and its merge is never seen: `factory leave`, then mark it shipped by hand. A pull request whose base moved since its build is never merged by the factory (on a busy `main`, most are the operator's); the base's tip (the pull request's base, which must be `git.branch`) is read from the remote (`git ls-remote`) once a step and again right before the merge call, since GitHub's `baseRefOid` stays where the head was last pushed, and a `main` that moves between that reading and GitHub's merge is not caught. A pull request reopened after the factory recorded it closed is not seen. The local `factory/` branch of an item that left stays. No build of real size has run yet, and `gh` and `git push` have not run from the launchd job itself.

**What is new in 0.18.1.** A failed check on a factory pull request no longer sends the item back to `build`: the pull request becomes the operator's with the reason `checks-failed` ("a check failed on GitHub", with the checks' names) for as long as the check reads failed, nothing is counted against the item, and no `rework` record is written; a conflict still goes back by itself. Telegram says the failed check once, also for a pull request already said to be ready to merge, and when the check no longer reads failed the record's ordinary message is said once more; the digest lists an open pull request with any reason outside mode, route, class and door as "needs a look", and in minimal detail counts those with a failed check apart. npm works inside a build when `registry.npmjs.org` is in `stages.build.network`: the launcher sets `npm_config_cache` to a folder of the attempt's own, inside the run's temporary folder (a dependency fetched from GitHub by git still fails); seen by hand in the kit's folder on 2026-12-24 (three small runs) and by the kit's step 59, not yet in a build the tick started. The direct kit has a step 59 for that folder; it ran with it on 2026-12-24 (Claude Code 2.1.327, on `haiku`): all 59 steps as measured. The full kit has not been run again with the variable. The first failed check writes the backlog with `schemaVersion` 7, whatever build's mode, and 0.18.0 or older then reports an unsupported version: upgrade every copy of the plugin on the computer together (and on every other machine that edits the backlog), and restart every running editor. No new subcommand or flag (CLI 1.5); the launchers and `factory/.gitignore` are unchanged.

**What is new in 0.18.0.** The full build method for `moderate` and `complex` items (after the upgrade they use it unless the level says `"method": "direct"`), the new default caps, `surfaces`, `docNotes` and the review's `unfinished`, the pull request's "For you to add", a send-back that continues from the last commit, and the replay of a conflicting pull request, whose return no longer uses the `maxRework` allowance. A config saved before 0.18.0 keeps its stored limits (`moderate` 15 dollars and 90 minutes, `complex` 40 and 150), so those levels build by the full method under the old ceilings (doctor's `method` note says so), and a project whose build is not `off` (`report` builds too) does so from the first tick after the upgrade. Upgrading from 0.17.x, in this order: set `stages.build.mode` to `off`, and if a factory pull request is open also `factory disable` on the computer that runs the factory, before upgrading it (the merge step runs whatever build's mode); upgrade the plugin on every computer that edits the backlog or runs the factory; restart every editor, then `factory enable` again if it was switched off; raise `maxBudgetUsd` and `timeoutSeconds` on `moderate` and `complex`, or set `"method": "direct"` on a level; switch build back on. An older copy refuses a backlog with `schemaVersion` 6 (every finished build records its method, a `blocked` one does not, so the first finished build writes it; so does the merge step when it sends a conflicting pull request back, in `rework.conflicts`, while build is `off` too) and a `factory/config.json` whose levels hold `method` (0.18.0 writes it at its first save of the config, and 0.17.x reports the config as invalid), so save the config only after every copy is upgraded. A full build whose run prints a sub-agent line this release did not measure, or whose totals count one no line showed, sets an `unverified` hold, never an attempt. No new subcommand or flag (CLI 1.5). The cost of a full build is not measured yet.

**What is new in 0.17.1.** Accept carries out a groom's split or merge (above): one click, in every groom mode, and never without it; a one-way door goes with it; an Accept that takes an item out (retire too) says what stays on GitHub. No new record key, schema version or flag. Restart every running editor: one started on older code shows the new button and answers that a split is carried out by hand.

**What is new in 0.17.0.** The four execution stages above, `factory prs`, `factory pr` and `factory clear-door` (CLI 1.5), the new status and doctor lines, the pull requests in the Factory tab and on Telegram, `/backlog-setup`'s step for the build's settings, a run's time limit that counts sleep (a run past it, or inside a blackout window, is ended, never an attempt), SIGTERM ending a tick's run, a launcher commit failure cleared once nothing is left to commit, and Accept without the groom's changes lowering `hands-off` to `operator-merges`.

**Upgrading from 0.16.0**, in this order: upgrade the plugin on every machine that edits the backlog; restart every editor started before the upgrade, in every project on this computer, from the 0.17.0 copy (only an editor started by 0.17.0 or later registers its port, which the verification sandbox then refuses, and a verification command can reach and drive an unregistered editor on another port; the tab and the routes also changed); run `factory doctor`, whose `editors` line must name every editor's port, and whose `launchd` line says to install a job from before 0.17.0 again (`factory launchd <path> install`: it runs at background priority); only then switch a stage on. The committed `factory/.gitignore` is unchanged. A row with a build, verify, review, pull-request or rework record moves the file to `schemaVersion` 5, which an older copy refuses; a 0.16.0 copy also refuses a `config.json` holding the `git`, `workspace`, `protected` or `merge` blocks. Every new stage starts `off`; with build and merge `off` the factory behaves as in 0.16.0, except that the digest's counts gain the pull-request parts and the tab's health area adds "In the factory: N of M waiting on you". Server routes behind the pull requests: `POST /api/factory/pr` (`action` `open` or `send-back`; the push and `gh` happen before the write lock) and `POST /api/factory/clear-door` (localhost only; a stale `since` gets 409).

**When the user asks about a pull request in a session:** show it with `factory prs`. Push, send back or clear a door only on the operator's word, through the CLI. Never merge a factory pull request for them, push to a `factory/` branch, or write the records yourself.

## Integration: calling this skill from other skills

Other skills can drive this backlog too — not just the session-analysis workflow above. A `pr-from-backlog` skill that marks an item shipped when its PR merges, an `add-to-backlog` skill invoked from a completely different project (a trading bot, a web app, anything), or any other automation can mutate `product-backlog.json` by shelling out to `scripts/backlog.py`. This section is the contract for that.

**The contract: subprocess only, never direct file access.** Exactly like the session-analysis workflow, a consuming skill must never read or write the JSON with its own Read/Edit/Write tools, `sed`, or hand-rolled JSON parsing-and-rewriting. It calls `scripts/backlog.py` as a subprocess and treats stdout/exit code as the interface. This is the same sole-writer guarantee (schema validation, referential integrity, atomic writes) — it just now extends across skill and project boundaries instead of being scoped to one session.

**Locating the file: always resolved in the consuming project.** There is no shared or central backlog — every project gets its own `docs/backlog/product-backlog.json` under its own git root. Use the `default-path` subcommand instead of hardcoding `docs/backlog/product-backlog.json` or guessing at a root:

```bash
python3 <skill-dir>/scripts/backlog.py default-path
# -> <git-root-of-cwd>/docs/backlog/product-backlog.json

python3 <skill-dir>/scripts/backlog.py default-path --root /path/to/some/project
# -> /path/to/some/project/docs/backlog/product-backlog.json
```

`default-path` resolves `--root` if given, else `git rev-parse --show-toplevel` run from the current working directory, else `cwd` — the identical resolution rule the session-analysis workflow uses by hand in step 1. Run it from (or point `--root` at) whatever project the consuming skill is actually working in; that's what keeps each project's backlog isolated from every other project's.

**Bootstrapping: `add` self-initializes.** As of this version, `add` creates `docs/backlog/` and the JSON file (if missing) before adding the item — a consumer can call `add` directly on a brand-new project with no separate init step. `init` still exists and stays idempotent (a no-op if the file already exists) for consumers that prefer to bootstrap explicitly or want to create an empty file up front. `edit`, `discard`, `rm`, `get`, `list`, and `validate` still require the file to already exist and fail (exit 1) if it doesn't.

**Machine-readable I/O.** Every command a script needs is scriptable without screen-scraping prose:

- `add` prints the new item's id on stdout (e.g. `BL-014`); pass `--json` to print the full item object instead.
- `edit`, `discard`, and `rm` print a short human string by default (`edited BL-014`, `discarded BL-005`, `removed BL-007`); pass `--json` on any of them to get the affected item as JSON instead (`rm --json` prints `{"removed": "BL-007"}`, since the item no longer exists to echo back).
- `get`, `list`, and `find` always print JSON — a single item object for `get`, an array for `list`/`find`.
- `find <path> [--name-contains STR] [--status S] [--priority P] [--artifact-url STR] [--depends-on BL-NNN]` returns items matching **all** of the given filters (AND-composed; omitted filters are ignored) as a JSON array — this is the query a consumer uses to check "does an item like this already exist" before deciding whether to `add` or `edit`.
- `prioritize-context` always prints JSON; `prioritize-propose` prints `ok: N proposed change(s) across M open items` followed by the spread before and after, the limits in whole items, the proposal's path, and any `held:` and `reverses:` lines; `prioritize-learn` prints the new principle's id (e.g. `P-003`). They exist since CLI version 1.1.
- Exit codes are consistent everywhere: `0` success, `1` a `BacklogError` (validation failure, referential-integrity violation, file not found), `2` a usage error (bad flags, missing required argument) — a consumer can branch on `$?` without parsing stderr.
- `--version` (top-level flag) prints `new-product-backlog 1.5` — the CLI's own interface version, independent of the plugin/marketplace version — for a consumer that wants to guard against calling flags that don't exist yet in an older install.

A concrete add-or-update flow, e.g. a `pr-from-backlog`-style skill that upserts an item by title:

```bash
BL="python3 /path/to/new-product-backlog/scripts/backlog.py"
BACKLOG="$($BL default-path)"                 # resolves to THIS project's root

# add-or-update: find by title, else add
EXISTING=$($BL find "$BACKLOG" --name-contains "Regime router" | python3 -c 'import json,sys;m=json.load(sys.stdin);print(m[0]["id"] if m else "")')
if [ -n "$EXISTING" ]; then
  $BL edit "$BACKLOG" "$EXISTING" --status shipped --json
else
  $BL add "$BACKLOG" --name "Regime router" --priority high --json
fi
```

**Locating the script.** `scripts/backlog.py` lives inside this skill's own install directory — wherever it was installed (a plugin cache path or a checked-out copy of this repo), not inside the consuming project. A consuming skill's instructions should tell the agent to resolve that path itself (the agent generally knows where its skills are installed) rather than this document guessing a path that only holds for one install layout.

**CLI only — not `serve`.** `serve` starts an interactive localhost editor for a human to browse and click through; it is not meant to be driven by automation. Other skills and scripts should always call the `backlog.py` subcommands above directly, never spin up (or talk HTTP to) the `serve` server.

## Commit prompt

After all writes are done, surface this **once** at the end:

> Commit and push `docs/backlog/product-backlog.json` to git? **(yes / skip)**

- **yes** — Stage **only** the backlog file by explicit path (never `git add .` or `git add -A`, even if other files are dirty), then commit and push:
  ```bash
  git add docs/backlog/product-backlog.json
  git commit -m "chore(backlog): mark BL-007 shipped, add BL-013"
  git push
  ```
  The message is one concise line describing the item-level changes. **Do not** include an AI-attribution footer — these are routine bookkeeping commits.
- **skip** — leave the file modified in the working tree; don't stash, don't stage.

If unrelated files are dirty, that's fine — staging by explicit path won't pull them in; don't warn about them. If the cwd isn't a git repo, skip the prompt with a one-line note.

This prompt is for changes **this skill made through the CLI**. Edits the user makes in the editor are committed by the editor's server (see "The editor commits its own work"), so don't offer to commit those, and expect to see `chore(backlog): …` commits in `git log` that no session made. If `git status` shows the backlog file already clean after your writes because the running editor committed them, say so and skip the prompt, offering only the push.

## Anti-patterns to avoid

- **Don't hand-edit the JSON.** No Read/Edit/Write, no `sed`, no hand-written JSON. Every change goes through `backlog.py` (or the editor server, which is the same code).
- **Don't bypass the CLI to "just fix one field."** A one-character manual edit can drop a required field or dangle a dependency and defeat the whole always-valid guarantee. Use `edit`.
- **Don't invent dependencies.** Only add a `BL-NNN` to `dependencies` when that id actually exists and the blocking relationship is real. Add depended-on items first. If unsure, ask rather than guess — the validator will reject a phantom id anyway.
- **Don't demote a `shipped` item.** Once shipped, it stays shipped; a later "still in progress" signal means a follow-up item, not a status flip backward.
- **Don't create cycles.** If A depends on B, B (transitively) can't depend on A. The validator rejects it; don't try to force it through the editor either.
- **Don't `git add .` or `git add -A`.** Stage `docs/backlog/product-backlog.json` by explicit path. Other dirty files aren't the skill's concern.
- **Don't auto-commit without asking.** The commit/push prompt is mandatory each time, even if the user said "yes, push" earlier about something else.
- **Don't invoke this skill for one-off todos.** A backlog item is a *shippable unit*, not a chore. "Fix the docstring on `foo()`" is not an item; "Refactor the foo subsystem" is.
- **Don't reach for this skill when the user means the markdown one.** If they name the markdown table or the `.md` file, that's the older `product-backlog` skill. This skill owns the JSON file, the strict schema, and the live editor.
