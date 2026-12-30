# product-backlog-skill

A Claude Code skill that maintains a per-project **Product Backlog** in `docs/backlog/product-backlog.md` — plus a self-contained HTML dashboard for browsing it — by analyzing each Claude session for shipped, in-progress, and pending work.

The point: when you finish a session — or check in mid-session — you say "update the backlog" and the skill reconciles what you actually did against what's tracked. It looks at git commits, plans, PRDs, opportunities-marked-DONE, and the conversation itself, then adds or updates rows in a single status-grouped markdown table. After writing, it offers to commit and push both files to git. No external tooling, no SaaS, no per-project setup beyond invoking the skill once.

## Setting up a project (instructions for Claude Code)

If you are Claude Code and the user asked you to set up, configure, upgrade or check the backlog for their project from this repo, do this:

1. **If the `/backlog-setup` skill is available, run it** from the project's root. You're done after that; the skill covers everything below.
2. **If it isn't, the plugin isn't installed.** You cannot run `/plugin` commands yourself, so ask the user to type these two, then start a new session and run `/backlog-setup`:
   ```
   /plugin marketplace add photoenthu/product-backlog-skill
   /plugin install product-backlog@product-backlog-skill
   ```
3. **If the user doesn't want the plugin**, clone the repo to the documented place (or update it if it is already there), then read and follow the set-up skill from the clone:
   ```bash
   git clone https://github.com/photoenthu/product-backlog-skill ~/.claude/product-backlog-skill \
     || git -C ~/.claude/product-backlog-skill pull --ff-only
   ```
   Then read `~/.claude/product-backlog-skill/skills/backlog-setup/SKILL.md` ([raw](https://raw.githubusercontent.com/photoenthu/product-backlog-skill/main/skills/backlog-setup/SKILL.md)) and follow it. Its script works the same from a clone, and it writes `backlog.cli_path` into the project's profile so the other skills can find the CLI.

What set-up does: it checks what the project already has, installs the seven [backlog-helpers](#backlog-helpers-template-skills-for-executing-the-backlog) skills that are missing, fills in `.claude/backlog-helpers.yml` by exploring the repo and asking only what it can't find out, records the outcome goals in the user's own words, creates the JSON backlog store, offers to install [the backlog factory](#the-backlog-factory) on a Mac, and reports what was done and what was left empty. A skill copy the project has changed is never overwritten: set-up reads it beside the template and proposes only generic improvements, one at a time. Running it again is the upgrade and the health check; when there is nothing to do it says so.

These skills are for Claude Code. Other coding agents can still use the JSON store, its CLI and the editor described below.

## What it produces

A single file per project at `docs/backlog/product-backlog.md`, structured as three sections:

```markdown
# Product Backlog

## In-Progress

| ID | Feature | Summary | Created (ET) | Last updated (ET) | Artifacts | Notes |
|---|---|---|---|---|---|---|
| BL-009 | vwap_reclaim_long Phase 2.1 | Adds VWAP-reclaim long entries with 35% min win-rate gate. Replaces the open-only entry path on bull-trend days. | 2026-04-28 14:10 ET | 2026-05-02 09:45 ET | [plan](docs/superpowers/plans/2026-04-28-vwap-reclaim.md) \| `597718d` | Awaiting 10-trade soak; revert if expectancy ≤ 0. |

## Pending

| ID | Feature | Summary | Created (ET) | Last updated (ET) | Artifacts | Notes |
|---|---|---|---|---|---|---|

## Shipped

| ID | Feature | Summary | Created (ET) | Last updated (ET) | Artifacts | Notes |
|---|---|---|---|---|---|---|
```

Design choices that the skill enforces, and why:

- **Atomic rows** — one shippable unit per row, not one initiative. PRD with 8 items = 8 rows. Easier to reason about; never edited after shipping.
- **Update-in-place** — a row is identified by a stable `BL-NNN` id. Status flips by moving the row between sections; the row's identity, summary, and creation date never change.
- **Immutable summaries** — once written, the 2-3 line description doesn't change. If the framing of work shifts, you add a follow-up row instead. The table doubles as a historical record.
- **Append-only artifacts** — plan/PRD/PR/commit links accumulate over the row's lifetime; older entries are never replaced.
- **Status is the section** — no `Status` column. Two sources of truth would drift; section position is unambiguous.
- **ET timestamps** — every project, regardless of where it runs, uses `America/New_York` so a multi-machine workflow stays consistent.

## When the skill triggers

Phrases that should invoke it:

- `/product-backlog`
- "update the backlog"
- "log this to the backlog"
- "add to product backlog"
- "track this for later"
- At the end of a productive session: "log progress" / "update product backlog"

What it does, in order:

1. Resolves `<git-root>/docs/backlog/product-backlog.md` (creates it if missing).
2. Parses existing rows by section.
3. Examines four signal sources for candidates:
   - **Authoritative** — commits to `main`, ✅ DONE marks added in `docs/opportunities-for-improvement.md`, PRDs moved to `docs/processed/`.
   - **Suggestive** — plans in `docs/superpowers/plans/`, PRDs in `docs/prds/`, uncommitted modifications.
   - **Conversational** — what the user actually said in the session.
4. Matches each candidate against existing rows by ID → artifact link → fuzzy title.
5. Decides each row's new status, never demoting `Shipped`, defaulting to lower confidence on ties.
6. **Asks clarifying questions** when an inference is ambiguous, one question at a time.
7. Shows a brief proposed-changes summary and waits for confirmation.
8. Writes targeted edits (never a full file overwrite) and verifies the table is well-formed.
9. Ensures `docs/backlog/product-backlog.html` is in sync — written on first run, re-copied only when the bundled template's version is bumped.
10. Asks whether to commit and push both files. Stages by explicit path so unrelated dirty files in your working tree are left alone.

## HTML dashboard

Alongside the markdown, the skill bootstraps a single-file HTML dashboard at `docs/backlog/product-backlog.html`. Open it in any modern browser, click **Open file…**, point it at your `product-backlog.md`, and you get:

- Three sections (In-Progress / Pending / Shipped) matching the markdown.
- Count badges (e.g. `2 In-Progress · 3 Pending · 7 Shipped · 12 Total`).
- A single search box that filters across id, title, summary, notes, and artifacts.
- Clickable artifact links and inline commit hashes.
- Light/dark mode that follows your OS setting.
- Zero CDN dependencies — fully offline.

In Chrome / Edge / Brave / Arc / any Chromium-based browser, the dashboard remembers your file via the [File System Access API](https://developer.mozilla.org/en-US/docs/Web/API/File_System_Access_API) (the handle is stored in IndexedDB). Reload the page and it renders immediately — the only time you'll re-pick is if you explicitly click **Change file**. Firefox and Safari don't support persistent file handles, so they fall back to a one-shot file picker each visit; the dashboard still works, just without the "remember me" affordance.

The HTML is **never bundled with data**. It always reads the live markdown from your machine, which means:

- The dashboard never goes stale.
- The skill doesn't regenerate it on every run — only when the bundled template's version changes (a `<!-- product-backlog-dashboard-version: N -->` comment near the top of the file gates this).
- You can edit the markdown manually between Claude sessions and the dashboard reflects the change on the next refresh.

## Commit-and-push prompt

After writing the markdown (and regenerating the HTML if needed), the skill asks:

> Commit and push `docs/backlog/product-backlog.md` (and `product-backlog.html` if it was created/regenerated) to git? **(yes / skip)**

`yes` stages **only** the backlog files (explicit `git add <path>`, never `-A` or `.`), commits with a one-line message describing the row-level changes, and pushes. `skip` leaves the files modified in the working tree for you to handle later.

## Install

### As a Claude Code plugin (recommended)

```
/plugin marketplace add photoenthu/product-backlog-skill
/plugin install product-backlog@product-backlog-skill
```

Then run `/backlog-setup` in each project that should use the backlog helpers (see [Setting up a project](#setting-up-a-project-instructions-for-claude-code)).

### As a user-level skill (no plugin system)

```
git clone https://github.com/photoenthu/product-backlog-skill.git ~/.claude/skills-src/product-backlog-skill
ln -s ~/.claude/skills-src/product-backlog-skill/skills/product-backlog ~/.claude/skills/product-backlog
```

The skill is self-contained — Python 3.9+ stdlib, no third-party dependencies.

### On Windows

The backlog, its editor and `/backlog-setup` work on Windows itself; WSL is not needed. So does the factory. It builds there only after you allow it, because Windows has no sealed-off area for a build.

- **What the PC needs:** Windows 10 (1809) or later, [Git for Windows](https://git-scm.com/download/win) and Python 3.9 or later. No packages.
- **Run the commands in Git Bash,** which comes with Git for Windows. Claude Code uses it by itself when it is there. PowerShell alone is not enough for the skills.
- **`python3` may not exist.** Where a command here says `python3`, use the first of `python3`, `py -3` and `python` that answers `--version` with 3.9 or later. If Windows opens its Store, it has none of that name: try the next.
- **The editor** is started by hand (`serve`), or by asking Claude. End it with Ctrl-C. Closing its window ends it too, with one last commit if Windows leaves it the time; every change is already saved in the file.
- **The factory's job** is a task in Windows' Task Scheduler, made by the same command (`factory launchd <path> install`) and named `com.product-backlog.factory...` there. It needs no administrator, runs only while you are signed in, and `factory doctor` checks it (the line `task`). Its log is still `launchd.log`.
- **Building needs your word there.** On a Mac a build runs in a sealed-off area. Windows has none, so a build there, and the commands that check it, can read every file of your account, use its logins and reach the internet. Until you switch on **Build on Windows, with nothing sealed off** in the Factory settings ("Build it"), building, testing, reviewing and merging stay off on the PC, whatever else the settings say; a Mac that shares the project goes on building. Try it first on a project you can afford to lose, with merging off. Check first that the factory's test commands run on the PC: one that starts with `python3` often does not, and `factory doctor` does not see that.
- **Upgrade every computer of the project before you switch it on.** A copy of the plugin older than 0.33.0 refuses a settings file that holds the switch. While it is off the file does not name it.
- **Telegram's set-up** asks for the bot's token unseen, which Git Bash's own window cannot do: run that one command in PowerShell or Windows Terminal.
- Two Windows accounts on one PC do not wait for each other when both write to one backlog.

Every change is tested on GitHub's Windows machines, with Python 3.9 and 3.14. That is not your PC: its virus scanner, a OneDrive folder and the Store's Python were not tried.

## Usage

In any project where you want a backlog, just invoke the skill. It will:

1. Create `docs/backlog/product-backlog.md` on first run.
2. Analyze the current session.
3. Propose updates and ask before writing.

That's it. There's no configuration to do.

## Anti-patterns the skill won't fall into

- Trusting conversational claims of "shipped" without a corresponding commit/file change.
- Rewriting historical summaries to match the current framing.
- Auto-archiving shipped rows (the file is meant to be a single source of truth).
- Writing `Status` into a column (section *is* status).
- Generating new IDs by row-counting (the helper script handles deleted/skipped IDs).

---

# new-product-backlog (JSON-backed)

A second, independent skill bundled in this same plugin: `skills/new-product-backlog/`. Where `product-backlog` (above) keeps a markdown table plus a read-only HTML dashboard, `new-product-backlog` keeps a **strict, schema-validated JSON file**, mutated **only** through a pure-stdlib Python CLI, with a live localhost HTML **editor** (not just a viewer) for manual add/edit/filter/search. Both skills can coexist in the same project — they use different file extensions (`.json` vs `.md`) and different trigger names, so pick the one that matches what you ask for.

It produces `<project>/docs/backlog/product-backlog.json`, and it runs the same kind of session-analysis workflow as the original skill (git commits, plans/PRDs, opportunities marked DONE, conversational signals) — see `skills/new-product-backlog/SKILL.md` for the full checklist.

## Why JSON instead of markdown

- **Machine-validated on every write.** Every mutation is schema-checked (shape, enums, id/date patterns) *and* checked for referential integrity (unique ids, dependencies that exist, no self-deps, no cycles) before anything touches disk. An invalid write is rejected and the file is left untouched.
- **Python is the only writer.** The CLI and the local editor server both funnel every mutation through the same `core.py` functions, which write atomically (temp file + `os.replace`). Never hand-edit the JSON with `sed`, a text editor, or the Read/Edit/Write tools — that bypasses the validator and can leave the file structurally broken.
- **A live editor, not just a static dashboard.** `backlog.py serve` starts a `127.0.0.1`-only HTTP server that backs a self-contained HTML page with add/edit, discard/hard-delete, sort, multi-select filters, and search — every action round-trips through the same validating `core` functions, so the browser can't produce an invalid file any more than the CLI can.

## Schema

Every item in `items` is an object with all fields present (required fields carry an empty value rather than being omitted):

| Field | Type | Rules |
|---|---|---|
| `id` | string | `^BL-\d{3,}$`, e.g. `BL-001`. Stable, never reused. |
| `name` | string | Short title. Non-empty. |
| `description` | string | Longer prose. Editable. May be empty. |
| `status` | enum | `new` \| `pending` \| `shipped` \| `discarded`. |
| `priority` | enum | `critical` \| `high` \| `medium` \| `low`. |
| `dependencies` | string[] | Existing `BL-NNN` ids. No self-reference; graph must stay acyclic. |
| `doNotBuildBefore` | string \| null | `YYYY-MM-DD` (a valid calendar date) or `null`. |
| `artifacts` | object[] | `{ "label": string, "url": string }`, both non-empty. |
| `notes` | string | Freeform: discard reason, deferral rationale, blockers. May be empty. |
| `createdAt` | string | ISO-8601 with an ET offset. Set once on `add`. |
| `updatedAt` | string | ISO-8601 with an ET offset. Touched on every mutation. |
| `yourSteps` | object[] | Only there when the item has some: what only you can do for it. See [Your steps](#your-steps). |

The full JSON Schema (draft 2020-12) lives at `skills/new-product-backlog/schema/product-backlog.schema.json`.

## CLI reference

All commands: `python3 skills/new-product-backlog/scripts/backlog.py <cmd> ...`. Subcommands: `init`, `add`, `edit`, `discard`, `rm`, `get`, `list`, `find`, `validate`, `next-id`, `now`, `default-path`, `serve`, and the three `prioritize-*` commands behind [auto-prioritize](#auto-prioritize).

```bash
# Create the file if missing (idempotent) — also makes docs/backlog/ if needed.
python3 skills/new-product-backlog/scripts/backlog.py init docs/backlog/product-backlog.json

# Add an item. --name is required; everything else is optional.
# Defaults: status=new, priority=medium, empty deps/artifacts/notes, doNotBuildBefore=null.
python3 skills/new-product-backlog/scripts/backlog.py add docs/backlog/product-backlog.json \
  --name "Scanner universe expansion" --description "Widen the intraday scan set" \
  --status pending --priority high --depends BL-001,BL-002 --dnbb 2026-09-01 \
  --notes "Blocked on the router landing first" \
  --artifact "plan=docs/superpowers/plans/2026-07-11-scanner.md"

# Edit only the passed fields; bumps updatedAt. Same flags as add, plus --clear-dnbb.
python3 skills/new-product-backlog/scripts/backlog.py edit docs/backlog/product-backlog.json BL-001 --status shipped --artifact "commit=e1d3bfb"

# Discard (soft delete — sets status=discarded, kept for history).
python3 skills/new-product-backlog/scripts/backlog.py discard docs/backlog/product-backlog.json BL-005 --notes "Superseded by BL-009"

# Hard-delete. Refuses if other items depend on it, unless --force.
python3 skills/new-product-backlog/scripts/backlog.py rm docs/backlog/product-backlog.json BL-007 --force

# Print one item, or a filtered array of items, as JSON.
python3 skills/new-product-backlog/scripts/backlog.py get docs/backlog/product-backlog.json BL-001
python3 skills/new-product-backlog/scripts/backlog.py list docs/backlog/product-backlog.json --status pending --priority high

# Full schema + referential-integrity check. Prints "ok: <path>" and exits 0 if clean.
python3 skills/new-product-backlog/scripts/backlog.py validate docs/backlog/product-backlog.json

# Print the next free id (max + 1, never reuses), or the current ISO-8601 ET timestamp.
python3 skills/new-product-backlog/scripts/backlog.py next-id docs/backlog/product-backlog.json
python3 skills/new-product-backlog/scripts/backlog.py now
```

`--status` and `--priority` are validated by argparse against the enums, so a typo like `--status done` fails fast with a usage error before any file is touched.

### Newer commands: `find`, `default-path`, `--json`, `--version`

- **`add` auto-initializes.** Calling `add` on a path whose file/dirs don't exist yet now bootstraps the store first (creates `docs/backlog/` and the JSON file), then adds the item — no separate `init` call required. `init` still exists and stays idempotent for consumers that prefer to bootstrap explicitly. `edit`/`discard`/`rm`/`get`/`list`/`validate` still require an existing file and exit 1 if it's missing.
- **`--json`** on `add`/`edit`/`discard`/`rm` prints the affected item as JSON instead of the human-readable string (`rm --json` prints `{"removed": "<id>"}`); omitting it keeps the original plain-text output.
- **`find <path> [--name-contains STR] [--status S] [--priority P] [--artifact-url STR] [--depends-on BL-NNN]`** prints items matching *all* given filters (AND-composed) as a JSON array — always JSON, no `--json` flag needed. Use it to check whether an item already exists before deciding to `add` or `edit`.
- **`default-path [--root DIR]`** prints the canonical backlog path for the current project (`<root|git-root|cwd>/docs/backlog/product-backlog.json`), so scripts never have to hardcode the location.
- **`--version`** (top-level flag) prints the CLI's own interface version, e.g. `new-product-backlog 1.13`.
- **`prioritize-context`, `prioritize-propose`, `prioritize-learn`** (CLI 1.1) are the plumbing behind [auto-prioritize](#auto-prioritize). They are driven by the `auto-prioritize` template skill and never change a priority.
- **`factory tick|status|stop|resume|go-on|enable|disable|config|set-stage|leave|select|review|decisions|decide|drawing|precedents|prs|pr|clear-door|note|telegram|doctor|launchd`** (CLI 1.13) are the launcher for the [backlog factory](#the-backlog-factory).
- **`step` and `steps`** (CLI 1.11) write down and list what only you can do for an item, and `add` takes `--before`, `--after` and `--mine` for the same. See [Your steps](#your-steps). They work without a factory.
- **`--manual`** on `add` and `edit`, and `edit --no-manual` (CLI 1.13), mark an item that you build yourself, so the factory never picks it. See [Manual only](#manual-only).

These are what make the skill callable as a subprocess from *other* skills (in this project or a different one) — see [`skills/new-product-backlog/SKILL.md`](skills/new-product-backlog/SKILL.md#integration-calling-this-skill-from-other-skills) for the full integration contract and a copy-pasteable add-or-update example.

## The editor

```bash
python3 skills/new-product-backlog/scripts/backlog.py serve docs/backlog/product-backlog.json
# then open http://127.0.0.1:8765/  (Ctrl-C to stop; override the starting port with --port N)
```

If the requested port is busy, `serve` scans upward to the next free port automatically and prints the URL it actually bound to.

The server binds `127.0.0.1` only — no auth, single local user, not reachable from the network. The page itself is a self-contained HTML file (inline CSS/JS, no CDN, theme-aware) that lists all items and supports add/edit, delete (discard by default, hard-delete as an explicit option), column sort, multi-select status/priority filter chips, text search across id/name/description/notes, and a checkbox column for ticking several items into one batch. Rows expand to show the full description, notes, and artifact links, and it warns when a dependency isn't yet `shipped`, or when `doNotBuildBefore` is in the future. Two independent toolbar toggles hide the not-yet-actionable: **Hide Blocked** (waiting on an unshipped dependency) and **Hide Embargo** (`doNotBuildBefore` still in the future; a date equal to today stays visible). A third, **Manual only**, shows just the items you build yourself. Filter/sort/search state persists across refreshes (per-backlog). The editor never talks to Claude itself — Auto/Semi/No Research buttons under each item and a Groom entry in its `⋯` menu copy ready-to-paste single-item execution prompts, the header's Implement button copies one prompt naming every ticked id, and the header's Auto-prioritize button copies `Run the /auto-prioritize skill.`

**The editor commits its own work.** In a git repository, `serve` commits what you change in the browser: one commit 15 seconds after your last edit (and on shutdown), so a sitting is one `chore(backlog): …` commit instead of a pile of uncommitted edits that some later coding session sweeps into an unrelated commit. The commit names the backlog's own files explicitly (`git commit -- <paths>`: the JSON, `outcome-goals.md`, and the auto-prioritize learnings) — never `git add -A` — so anything else in your working tree, staged or not, is left exactly as it was, even when a coding session is working on the same branch. It never pushes and never skips hooks; it holds off during a merge or rebase. A readout in the header shows the last commit, or what is waiting and why. `serve --no-commit` turns it off; `--commit-delay SECONDS` changes the quiet period.

Artifact links: full `http(s)://` URLs open externally; in-repo paths (e.g. `docs/plans/foo.md`) are served from the project root via a traversal-safe `/file` route so they open in the browser. The path may be repo-root-relative, backlog-dir-relative, or absolute — whichever resolves inside the project root wins; escapes are refused.

**Markdown artifacts (`.md`) render as formatted, read-only HTML** — headings, bold/italic, code, lists, blockquotes, tables, links — via the bundled pure-stdlib `mdview.py`. The original file is never modified. Raw HTML in the markdown is escaped (an embedded `<script>` shows as text, never runs) and link hrefs are sanitized; other HTML/SVG artifacts are still served as inert `text/plain`.

## Auto-prioritize

The editor's second tab, **Auto-prioritize**, re-ranks every open item against what the project is trying to achieve, and leaves every change to you.

1. **Write the outcome goals** in the tab. They are saved to `docs/backlog/outcome-goals.md`, a plain markdown file in git.
2. **Click Auto-prioritize** (in the header or the tab). It copies `Run the /auto-prioritize skill.`; paste it into a Claude session in the project. The skill is one of the [backlog-helpers templates](#backlog-helpers-template-skills-for-executing-the-backlog), so install it with `/backlog-setup` first.
3. **The skill scores, the code buckets.** The AI reads the goals, the project's specs and plans, and what it has learned from you, and gives each open item three 0–10 scores (goal alignment, urgency, leverage) with a one-line reason. `prioritize.py` then does the arithmetic the same way every time: a weighted score; a blocker inherits the score of anything that depends on it; thresholds into critical / high / medium / low; ceilings so that at most 10% of open items are critical and 25% high; a floor so at least 20% are low. An item is never ranked below something that depends on it. The limits and weights are configurable in `.claude/backlog-helpers.yml`.
4. **You decide, in the tab.** Each proposed change is a row with its reason and a checkbox, beside a bar showing the spread before and after. **Accept all**, **Reject all**, or tick rows and **Apply selected**. Nothing changes in the backlog until you do.
5. **It learns.** Rejecting a change asks why. Changing a priority by hand in the Backlog tab asks why too. Both are stored in `docs/backlog/auto-prioritize/learnings.json`, listed (and deletable) in the tab, read by the skill on its next run, and distilled into standing principles as they build up — so over time it ranks the way you do. And a decision you have made about an item stands: code holds that item where you put it whatever the AI's scores say, and tells you where it would otherwise have ranked. The skill can reopen it only by naming something that has changed since, which the tab shows beside your earlier reason.

The pending proposal lives in `docs/backlog/auto-prioritize/proposal.json`, which is git-ignored so it never dirties your working tree.

## The backlog factory

The plan is a factory that works the backlog on a schedule and involves you only for real decisions. It is being built in stages; the design is in [`docs/superpowers/specs/2026-12-14-agentic-factory-design.md`](docs/superpowers/specs/2026-12-14-agentic-factory-design.md).

**What 0.33.0 ships:** the launcher, the editor's **Factory** tab, [a **Factory settings** tab](#factory-settings) where every setting is a form field with its help beside it, the governor that keeps the factory inside your Claude plan, [the front half](#the-front-half) (once a day the factory can prioritise the backlog, select a few items, groom them and triage them, and you confirm or correct each conclusion in the tab), [decisions](#decisions) (for an item with open design choices, two runs work out what only you can answer, and ask only that, in a **Decisions** tab), [a drawing of each new screen](#drawings) for you to approve before it is built, once you switch that on, with a mock page of how it could look when you ask for one (see "Drawings"), [a weekly note](#the-weekly-note) on what keeps going wrong and what could be changed, once you switch that on, [Telegram](#telegram) (optional: decisions with answer buttons, alerts, a daily digest and a stop command on your phone), and [execution](#execution) (a build in a private copy, verification in a sandbox (on Windows without one, once you allow it), a review, and a pull request that you merge, or that the factory merges for the changes you allow). A `moderate` or `complex` item is built by the full method: one run that analyses the impact, writes a spec and a plan, and has each task built and reviewed by its own sub-agents. A build can also keep the project's `CLAUDE.md` and `AGENTS.md` files true itself, once you switch that on (see "Instruction files: notes or edit"). What a build or a review notices and does not fix goes onto the backlog when its item ships. What only you can do for an item is on a list of [your steps](#your-steps), no build starts before the ones that come first, and each has a button that copies a prompt to walk you through it. Every stage ships switched off, and so does Telegram. What changed since 0.16.0 is under [What is new in 0.17.0](#what-is-new-in-0170), since 0.17.0 under [What is new in 0.17.1](#what-is-new-in-0171), since 0.17.1 under [What is new in 0.18.0](#what-is-new-in-0180), since 0.18.0 under [What is new in 0.18.1](#what-is-new-in-0181), since 0.18.1 under [What is new in 0.19.0](#what-is-new-in-0190), since 0.19.0 under [What is new in 0.20.0](#what-is-new-in-0200), since 0.20.0 under [What is new in 0.21.0](#what-is-new-in-0210), since 0.21.0 under [What is new in 0.22.0](#what-is-new-in-0220), since 0.22.0 under [What is new in 0.23.0](#what-is-new-in-0230), since 0.23.0 under [What is new in 0.23.1](#what-is-new-in-0231), since 0.23.1 under [What is new in 0.24.0](#what-is-new-in-0240), since 0.24.0 under [What is new in 0.25.0](#what-is-new-in-0250), and since 0.25.0 under [What is new in 0.26.0](#what-is-new-in-0260).

- **A launcher in plain Python.** launchd runs `backlog.py factory tick <backlog>` every ten minutes by default (`tickMinutes`). It decides in code whether anything may start. Every run it starts has one narrow job: the login check, the day's prioritisation, the weekly note, or one item's groom, triage, questions, screen, drawing, build or review. Verification and the pull request are code, not runs.
- **Guards.** One run at a time per project, a stop switch (the tab, the CLI, or `touch docs/backlog/factory/stop`; an unreadable stop file counts as stopped, and Telegram's `/stop` stops every factory on the computer), the editor only answers requests addressed to localhost and refuses cross-site writes, and blackout windows: days and hours, in a named timezone, when nothing starts and nothing would merge. A run is not started if it could still be going when a window opens.
- **Several projects, one computer.** Each project has its own factory and launchd job, and only one of them runs a model at a time. They take turns, so a project with a long queue cannot shut the others out. The Factory tab shows "Waiting for its turn" and `factory status` says `waiting`. Blackout windows are per project: one project's window does not stop the others.
- **A login check.** One tiny headless run on the cheapest model, once a day, to prove an unattended run can log in on your subscription. It also reads the usage meter. The tab shows the result and when the login expires. Any result object passes it; the text of the reply is not examined.
- **A log that looks after itself.** One event file per month, compressed after three months, deleted after twelve; daily totals are kept.
- **Off until you switch it on.**

**The easy way: run `/backlog-setup` in the project.** It asks whether to set the factory up on this computer and, on a yes, proposes its settings (your test commands, and a starting set in which the factory ranks, checks and decides but asks you first), checks the login with one tiny run, and installs the job and switches the factory on when nothing is wrong. Building, merging and Telegram stay for you to switch on. Run a project's factory on one computer only: two would work on the same items. The factory runs only on a Mac for now.

By hand:

```bash
F=docs/backlog/product-backlog.json
python3 skills/new-product-backlog/scripts/backlog.py factory doctor "$F"            # what is missing
python3 skills/new-product-backlog/scripts/backlog.py factory launchd "$F" install   # load the job
python3 skills/new-product-backlog/scripts/backlog.py factory enable "$F"            # switch on
python3 skills/new-product-backlog/scripts/backlog.py factory status "$F"
```

Factory runs never see `ANTHROPIC_API_KEY`, so they stay on your Claude subscription. Turn extra-usage credits off in your Claude account before leaving the factory unattended: a headless run can bill to them without asking, and the runner ends any run it sees doing so (see Holds below).

### Factory settings

The editor's **Factory settings** tab holds every setting of this project's factory as a form: a name in plain words, a line of help, and the control that fits it. On the left is the path an item takes, with what each step is set to now, then the settings for the whole factory. **Find a setting** searches the names, the help and the names in the file (`maxBudgetUsd` works too).

- **Nothing changes until you save.** A bar at the bottom says what is not saved, with "Save changes" and "Discard". What you typed stays while you look at another tab, and the page warns before a reload would lose it.
- **A value that cannot be saved is said beside its field**, and the bar takes you to it. Either every change is saved or none.
- **A change made somewhere else is never undone.** Only what you changed is sent. If somebody changed the same setting meanwhile (the command line, another window), the page shows both values and asks which to keep.
- **"Use the default"** stands under a simple setting that differs from its default.
- **Changes that need your eye** has the built-in subjects too. Edit one to change it for this project, and give it back with one press.
- **"Look for work every"** needs one command in a terminal after it is saved. The page shows it, ready to copy.

What the steps are called there, and in the file `docs/backlog/factory/config.json`:

| In the tab | In the file |
|---|---|
| Rank the backlog | `stages.prioritize` |
| Pick items to work on | `stages.select` |
| Check the item is ready | `stages.groom` |
| Decide how to handle it | `stages.triage` |
| Ask you questions | `stages.questions`, `stages.screen`, `decisions` |
| Draw new screens | `stages.wireframe` |
| Build it, Test it, Review it | `stages.build`, `stages.verify`, `stages.review` |
| Merge it | `stages.merge`, `merge` |
| Weekly note | `stages.note` |

The modes `off`, `report` and `on` are "Off", "Ask me first" and "On its own". If the file cannot be read, the tab says why and gives the command that puts a repaired one back.

### The front half

Once a day the factory can do four things for you. Each is a stage with its own mode in `docs/backlog/factory/config.json`, under `stages.<name>.mode`:

- `off`: the stage does not run. An item that reaches it waits there.
- `report`: the stage runs and records what it concluded. You confirm or correct it in the Factory tab. Nothing it concluded changes an item's content until you do.
- `on`: what the stage concluded takes effect, within the limits below.

All four ship as `off`.

| Stage | What it does | In `report` | In `on` |
|---|---|---|---|
| prioritize | One run scores every open item against your outcome goals. Code turns the scores into priorities exactly as [Auto-prioritize](#auto-prioritize) does. | The proposal is saved for the Auto-prioritize tab, where you accept or reject it. A run that changes nothing saves nothing. | The changes are applied at once, one level at most per item. An item held where you put it is not moved, and a change that would reverse your decision is never applied. |
| select | Code only, no model. Takes a few open items into the factory. | An event lists what it would have taken. No item changes. | The items enter the factory at `groom`. |
| groom | One run per item: is it still valid, already built, a duplicate, the right size, and what would show it works. The verdict is `stands`, `revise`, `done`, `retire`, `split` or `merge`. | Every proposed change waits for you. | The additive part applies at once: a factory brief written into the description (acceptance checks, what is not in scope, likely files, how to check, size), added dependencies, one notes line, and for `done` the `shipped` status with its commit. A rename, a rewritten description, removed dependencies, retire, split and merge still wait for you (one Accept carries out a split or a merge). |
| triage | Code checks the [one-way doors](#one-way-doors). One run scores four questions 0, 1 or 2 and lists open questions. A table in code picks the route: `hands-off` or `operator-merges` (the item goes to `build`), or `needs-decisions` (it goes to `questions`). The run also says whether the item changes a screen; with [drawings](#drawings) on, an item that makes a new one is drawn before it goes to `build`. | The route is recorded and the item waits for you. | The route takes effect, unless the groom left something for you (below). |

**How the modes combine.** With groom in `report`, every item ends at `decide`, even with triage `on`: triage runs, and its route is proposed on the card, not acted on. The same happens in groom `on` when the groom left a change only you can make. With groom not `off` and triage `off`, an item groomed as `stands` or `revise` waits at `triage` and no card appears (the other verdicts still reach `decide`); `factory doctor` notes it on its `stages` line, as it notes selection `on` with groom `off`.

**Prioritise: use `report` for now.** In `on`, an item moves on a single run's scores, one level a day. Only a priority you set in the editor is a standing decision that holds an item where you put it: one set with `backlog.py edit --priority` is not, so a run in `on` can move it again.

**When each stage runs.** Every tick, an item in the factory whose status became `shipped` moves to `done`, and a discarded one leaves. To undo a `done` the groom applied on its own in mode `on`, set the item back to `new` or `pending`: the next tick sends it back to `groom` with the concern "Reopened after the factory closed it as done", its records kept. Prioritise runs at most once a UTC day, and only when it is due: not while the outcome goals are empty, while no item is open, while a proposal waits for you in the Auto-prioritize tab, or when nothing it reads has changed since its last successful run. Selection runs once a UTC day, after the day's prioritisation is settled (it succeeded, was not needed, is off, or gave up). It takes open items that are not in the factory, not marked Manual only, not in `stages.select.exclude`, have every dependency shipped and no do-not-build-before date after today, highest priority first, then lowest id. It takes as many as the smallest of `perDay` and `limit` minus the items in the factory that are not `done`. Groom and triage then run one item per tick. To see groom and triage on real items, `select` must be `on`, or you put an item in by hand with `factory set-stage "$F" BL-012 groom`.

**Switching a stage on.** Use the editor's [Factory settings](#factory-settings) tab, or the CLI. `factory config --set` replaces the whole file, so print it first:

```bash
F=docs/backlog/product-backlog.json
B=skills/new-product-backlog/scripts/backlog.py
python3 "$B" factory config "$F" > /tmp/factory-config.json
# edit the "stages" block in /tmp/factory-config.json, then:
python3 "$B" factory config "$F" --set /tmp/factory-config.json
python3 "$B" factory doctor "$F"        # one line with every stage's mode
```

Change the values in the printed file; do not add a second copy of a block. `--set` refuses a file that gives the same key twice in one object, and names the key.

The value of `stages` for a first pilot (prioritise, groom and triage report, selection on; every number at its default):

```json
{
  "prioritize": {"mode": "report", "model": "opus", "maxTurns": 60, "maxBudgetUsd": 3.0, "timeoutSeconds": 1800},
  "select": {"mode": "on", "perDay": 3, "limit": 5, "exclude": []},
  "groom": {"mode": "report", "model": "opus", "maxTurns": 60, "maxBudgetUsd": 2.0, "timeoutSeconds": 1200, "regroomAfterDays": 3},
  "triage": {"mode": "report", "model": "opus", "maxTurns": 40, "maxBudgetUsd": 1.0, "timeoutSeconds": 900}
}
```

The factory must also be switched on (`factory enable`) and its launchd job installed. Prioritise needs outcome goals: write them in the Auto-prioritize tab. `factory doctor` fails a `goals` line while prioritise is not off and the goals are empty, and a `git` line while any stage is not off and `git` is not on the launchd job's `PATH`.

**The starting numbers.** These are starting values. Nothing published validates any of them; watch the record and change them.

| Setting | Default | Accepted |
|---|---|---|
| `select.perDay` | 3 items a day | 0 to 50 |
| `select.limit` | 5 items in the factory that are not `done` | 1 to 200 |
| `select.exclude` | `[]` (item ids never selected; marking an item [Manual only](#manual-only) does the same and shows on the item) | item ids |
| `groom.regroomAfterDays` | 3 | 0 to 365 |
| `model` (prioritize, groom, triage) | `opus` | `fable`, `opus`, `sonnet` or `haiku`; a versioned model id is refused |
| `maxTurns` | 60, 60, 40 | 1 to 500 |
| `maxBudgetUsd` | 3.0, 2.0, 1.0 | above 0, at most 100 |
| `timeoutSeconds` | 1800, 1200, 900 | 30 to 14400 |

`maxAttempts` (2, at the top of the config) applies here too: an item parks after two failed attempts at one stage, and the prioritisation gives up for the day. A parked item is listed under "Needs you" in the Factory tab with one sentence that says what stopped it and what you can do, and two controls: Send back (with a note for the next groom, which un-parks it and starts its attempts again) and Remove (it leaves and is not selected again). From the CLI: `factory review <path> <id> --send-back "<note>"` or `--remove`, or `factory leave <path> <id>` to take it out without excluding it. Until you do one of these, a parked item keeps its place against `select.limit`.

**What you see and do.** In the Factory tab, **Needs you** shows a card for each item waiting for you. It opens with one sentence that says what the factory suggests or what it needs, then the reason in plain words, then "If you accept", which says what the click does, then what Accept would write (headed "What the factory suggests" when it cannot be applied as it is). The evidence and how the factory rated the item (the triage scores with their reasons) are below, and a card whose item was flagged as possibly hard to undo (a one-way door) says so. When Accept cannot be used, the card says why. A card whose item is already shipped or discarded offers only Remove. On each card:

- **Accept** applies the waiting groom changes (the brief, the revised fields, shipped, retired) and sends the item on. You can choose how it goes on first: "The factory merges it" (`hands-off`), "You merge it" (`operator-merges`) or "Ask me questions first" (`needs-decisions`). "Without the suggested changes" leaves the item's text as it is. On a split or merge card, Accept carries the proposal out (below).
- **Send back** returns the item to `groom` with a note of 1 to 500 characters. The next groom run reads it as your concern.
- **Remove** (click it twice) takes the item out of the factory and marks it [Manual only](#manual-only), so it is not selected again until you clear that.

**Split and merge, by one click.** Nothing is split or merged until you click Accept on its card, in every groom mode. On a split card, Accept ("Accept: split into 2 items") adds one new item per proposed part, with the part's name and description and the original's priority, dependencies and do-not-build-before date, and a notes line "Split from BL-012 by the factory's groom on <date>."; every other item that depended on the original now depends on every part; the original is discarded with a notes line naming the parts and the groom's summary, and leaves the factory. The parts are ordinary items: they enter the factory by selection like any other. Accept refuses a split when the item's name, description, dependencies or do-not-build-before date changed since the groom read it (send it back to be groomed again). On a merge card, Accept ("Accept: merge into BL-007") discards the item with a notes line, adds one notes line to the item it duplicates ("Also covers BL-012 (<name>), merged into it on <date>.") and changes nothing else there, and points every item that depended on the merged one at that item instead; the merged item's own dependencies are not copied. Accept refuses a merge when the item it duplicates is no longer open; the card shows that item's name and status from the backlog, and offers no Accept when it is gone or closed. Neither takes a route or "Without the suggested changes". **A door goes with them.** When the item carries a [one-way door](#one-way-doors) (recorded by triage, found by the door check today, or both when they differ), the card shows it and says where Accept carries it, and Accept writes a sentence for each door into each part's notes line (for a merge, into the target's), such as `It carries BL-012's one-way door "schema" (database).`, naming a word the door has in your config today, so the door check finds the same door there: no Accept takes a door away. When a door cannot be carried, because your config no longer has a door of that name or gives it neither a word nor a path, Accept is refused and the card offers none. The card says to send the item back or remove it; the refusal of `factory review --accept` names the other ways out: put the door back in the config (or give it a word or a path), or clear it with `factory clear-door` when the door check no longer finds a door on the item, then accept again; or send it back or remove it. A merge can give its target a door, and at the next deadline its open reversible decisions can become one-way; that is intended. When the target is already in the factory with a triage record that holds no door, the door is written there too, so a target that is being built or waits at merge has its pull request handed to you (reason `door`). A door found only by path (no word carries it) is named by its path, and the door check finds it again only from the part's own likely files and its finished diff (a stated limit). **What stays on GitHub.** An item with a pull request or a pushed branch that leaves the factory on an Accept (retire, split or merge) says what stays there, as Remove does: a second line at the CLI, the card's message in the tab, and a `pr-left` event. Under **May be out of date** the tab lists items waiting at `decide`, `questions`, `screen` or `build`, or for a drawing to be made, whose groom is at least `regroomAfterDays` old and has a signal (see below), each with a **Look at it again** button, which is Send back with the signal as the note. **Ready** lists the items at `build` or `questions` with how each goes on ("The factory merges it", "You merge it" or "Ask me questions first") and a button that copies the Implement prompt. The Record panel shows two shares: groom verdicts accepted unchanged (an accepted split or merge counts as agreed; a split or merge card sent back or removed counts against, except one sent back or removed before 0.17.1, when that was how you finished a split done by hand), and routes accepted unchanged. They are your evidence for moving a stage from `report` to `on`, which only you do. Health has one line for the day's prioritisation.

The same at the CLI:

```bash
python3 "$B" factory select "$F" --report                  # what today's selection would take; writes nothing
python3 "$B" factory status "$F" --json                    # each item with its groom, triage, review and stageSince
python3 "$B" factory review "$F" BL-012 --accept                    # on a split or merge card, carries it out
python3 "$B" factory review "$F" BL-012 --accept --route operator-merges --no-groom
python3 "$B" factory review "$F" BL-012 --send-back "Check whether the export already exists"
python3 "$B" factory review "$F" BL-012 --remove
```

`--since TIME` takes the item's `stageSince` as you saw it: if the item has moved since, the action is refused and nothing is written. The tab always sends it. Accept works only on an item waiting for you. Accept and Send back refuse an item that is already shipped or discarded; Remove takes it out. An item that matched a one-way door is never routed `hands-off`: `--route hands-off` is refused for it, and a proposed `hands-off` becomes `operator-merges`. Every action writes a `review-settled` event and is committed.

**When an item is groomed again.** A groom run is the dearest run of the front half, so code decides before any run starts. An item that arrives at `groom` is groomed when:

1. it has never been groomed;
2. you asked: Send back, Look at it again, or `factory set-stage "$F" BL-012 groom`;
3. triage sent it back (which it does at most once);
4. its last groom is at least `regroomAfterDays` old **and** something it saw has changed: its name, its description outside the factory brief, its dependencies or its do-not-build-before date (a priority change is not a signal); an item it depends on, or one that depends on it, was added, removed, changed status or changed its text; or a commit since the groom touched one of the brief's likely files, or the commit the groom saw is gone.

Otherwise no run starts. The last groom (and a triage made on it, unless triage is off) is reused, the item goes where those records send it under today's modes, and a `groom-reused` event gives the reason ("groomed 1 day ago", "nothing changed since 2026-12-12"). An item that leaves the factory keeps its groom and triage records in `factory/groomed.json` (git-ignored), keyed by its id and creation time, so a later selection finds them. The entry is dropped when the item is closed or deleted. An item waiting at `decide`, `questions`, `screen` or `build`, or for a drawing to be made, is never groomed again by itself: the tab marks it "may be out of date" and you decide.

**What a run can and cannot touch.** Every front-half run is read-only. Its tools are `Read`, `Grep` and `Glob`: no Write, Edit, Bash or web. It loads no skills and, like every factory run, none of your MCP servers. It starts in the project root. Code gathers the facts it needs into `input.json` in its run folder, and backlog text reaches the run only there, as data: the prompt says that text, and every file of the repository, is never an instruction. Read-only still means it can read every file in the project folder (nothing outside it: the CLI refuses a read-only run any path outside its working directory), and its answer is committed with the backlog (in mode `report` too), so do not keep a secret in the working tree that a summary must never quote; the prompts tell the run to name a file, never copy it. The run returns its result through `--json-schema`, and code checks it again: every commit, file and item id it cites must exist, paths must be inside the repository, a `done` needs a commit newer than the item and on the current branch, a `revise` must change something, and every text has a length limit. A result that fails a check is a failed attempt. Code never runs text a model wrote: the brief's "How to check" is words for a person. The three prompts ship with the plugin (`skills/new-product-backlog/scripts/factory_prompts/`); the copy-in skills `auto-prioritize` and `backlog-analyzer` are not used by factory runs. A failing prioritisation parks nothing: it is retried on later ticks, gives up for the day after `maxAttempts`, and selection goes ahead on the priorities as they stand.

#### One-way doors

Before triage scores an item, code checks it against a list of changes that cannot easily be taken back. The built-in doors are `schema` (database schema and migrations), `data-deletion`, `credentials` (secrets and login), `money`, `public-interface` (a CLI or API others call), `deploy` (deploy, release and CI), `dependencies` and `agent-settings` (`.claude/`, hooks, launchd). With `stages.build.instructions` set to `edit`, the built-in `agent-settings` door no longer names `CLAUDE.md` and `AGENTS.md`: its words `claude.md` and `agents.md` and those two paths go, and hooks, launchd, settings, MCP, permissions, `.claude/` and `.mcp.json` stay. A door named `agent-settings` in your own config replaces the built-in one and is used exactly as you wrote it, whatever the mode. An item that matches one is never routed `hands-off`. The match is recorded on the item and stays in force: nothing a model writes later, and no Accept, removes it.

- A door's **words** are searched in the item's name, its description (outside the factory brief) and its notes, and in the item as the groom would leave it. A word matches a whole word in any case, its last word also with `s`, `es` or `ies`, and up to two other words may stand between the words of a phrase on one line ("drop table" matches "drop the users table").
- A door's **paths** are matched against the brief's likely files, in any case, after the path is normalised. A pattern with no slash matches a file name at any depth. A pattern ending in a slash matches everything inside that folder, from the repository root. Any other pattern is matched from the root, and `**` stands for any number of folders.

The check reads words. It flags some safe items (one click to accept) and misses an item that never names the danger. Add your project's own in `oneWayDoors` in `docs/backlog/factory/config.json`: a list of `{"name", "words", "paths"}` (at most 50 doors, each list at most 100 entries of up to 200 characters). A door with a built-in door's name replaces it; the others are checked after the built-in ones. For this repository the value would be:

```json
[
  {"name": "plugin-release", "words": [], "paths": [".claude-plugin/", "gitsync.py", "setup.py", "templates/backlog-helpers/"]}
]
```

**Building.** While the [build stage](#execution) is `off`, an item that passes triage waits at `build` (or at `questions` while the [questions stage](#decisions) is `off`), listed under Ready, and you build it by hand with the [execution skills](#backlog-helpers-template-skills-for-executing-the-backlog) (the Ready button copies the prompt). Triage records the item's `complexity` (`simple`, `moderate`, `complex`) on those skills' own scale; a factory build uses it to pick its model and limits.

**Upgrading from 0.14.0.**

- The first 0.15.0 tick rewrites the committed `docs/backlog/factory/.gitignore`, because it now also ignores `groomed.json`. The file shows as modified until the next commit the launcher or the editor makes, which carries the change.
- Every tick, with every stage still `off`, the launcher moves items in the factory that you shipped to `done`, takes discarded ones out, and commits that.
- Once an item carries a front-half record the backlog file is written with `schemaVersion` 3, which a copy of the plugin older than 0.15.0 refuses. A 0.14.0 copy also refuses a `config.json` that 0.15.0 saved (it does not know the `stages` and `oneWayDoors` blocks). Upgrade every machine that edits the backlog.
- Restart an editor that was started before the upgrade: it still runs the old code and refuses to write once a row carries a front-half record.
- The launchd job needs no re-install.

**Switching the front half off again.** Set the stages back to `off`. Nothing is undone: items in the factory stay where they are and wait, an item at `decide` keeps its card (Accept, Send back and Remove still work), the records stay on the items and the file stays at `schemaVersion` 3. While the factory is switched on, shipped and discarded items are still closed on every tick. To empty the factory, take each item out with `factory leave "$F" BL-012`, or Remove it, which also marks it Manual only. A proposal prioritise saved stays in the Auto-prioritize tab until you accept or reject it.

### Decisions

Triage routes an item `needs-decisions` when it has open questions or when the right outcome is not plain from the item. From 0.16.0 two more runs work out which of those questions only you can answer, ask you only those, and keep your answers for later items. Everything else is written down as an assumption, so whoever builds the item starts from the same choices.

**The two runs.** Both are read-only and structured, like every front-half run, and both use `opus` by default.

1. **Questions** lists up to twelve design questions a careful builder would have to settle: the questions triage listed, then behaviour at the edges, naming, where it goes, what it must not break, what "done" means. Each one is either *answered*, with a source code can check (a file, a commit, an item id or a precedent id), an *assumption* (the answer the project's conventions plainly imply), or *open*. Open questions and assumptions carry two to four options, each with one line on what it leads to, a recommended option and why the choice matters.
2. **Screen** runs in a fresh context. It sees the item and the questions, not how they were arrived at, and gives each open question and assumption one verdict: `ask` (only you can answer it), `assume` (build on the recommended option), `answered` (it names a source that settles it) or `drop` (it does not bear on this item). It writes no question text of its own: code builds every decision from the first run's words.

When the first run leaves nothing to screen, the second run is skipped.

**What code decides, whatever the runs say.**

- **At most five asked.** More than five `ask` verdicts means the item is too vague. (A choice a run called irreversible, a decision a precedent settles or suggests, and an assumption you dispute come on top of the five, so an item can carry up to twelve decisions.) The first time, it goes back to `groom` with the questions as the concern. The second time, it waits at `decide` with a review card, "Too many open questions", listing them. Accept is refused on that card: Send back with a note, or Remove.
- **One-way doors.** A decision is a one-way door when the item matched a [one-way door](#one-way-doors), when its own words match the door list, or when either run called it irreversible. A choice a run called irreversible is never assumed: it becomes an open one-way-door decision, outside the limit of five. Code never makes a decision reversible that a run or the door check called irreversible.
- **Sources.** Every file, commit, item and precedent a run cites must exist (a precedent must still be in force), and a cited file must be a file, not a folder. Every text a run writes is one plain line, with no control or format character. A result that fails a check is a failed attempt, as in every stage.

**The modes.** One setting covers both runs: `stages.questions.mode`. The screen stage has no mode of its own. It ships `off`.

| Mode | What happens |
|---|---|
| `off` | No run. An item routed `needs-decisions` waits at `questions`, listed under Ready, as in 0.15.0. |
| `report` | Both runs happen and the item waits at `decide` with its decisions. Only you settle anything: a precedent that would settle a decision is shown as a suggestion, and a passed deadline is shown and logged, not applied. An item with nothing to ask waits for your **Continue**. |
| `on` | Both runs happen. A matching precedent and a passed deadline settle reversible decisions. An item moves to `build` by itself once nothing is open, or at once when there is nothing to ask. One that makes a new screen is drawn first while [drawings](#drawings) are on, and then waits for you. |

To switch it on, print the settings as under [Switching a stage on](#the-front-half). The printed file already holds a `questions` block with mode `off`, and a `screen` block. Change `stages.questions.mode` to `report` in that file and save it with `--set`. Do not add a second `questions` block: `--set` refuses a key given twice. With every number at its default, the two blocks read:

```json
"questions": {"mode": "report", "model": "opus", "maxTurns": 60, "maxBudgetUsd": 2.0, "timeoutSeconds": 1200},
"screen": {"model": "opus", "maxTurns": 40, "maxBudgetUsd": 1.0, "timeoutSeconds": 900}
```

The deadline of a reversible decision is when it was raised plus `decisions.deadlineHours` (48 by default, a top-level block of the config).

**Moving from `report` to `on`.** On the next tick, every reversible decision whose deadline has already passed takes its recommended option, all at once. Look at `factory decisions "$F"` (or the Decisions tab) first, and answer the ones you care about. While the stage is not `off`, `factory status "$F"` has a line such as `decisions: 2 waiting (1 overdue), mode report; see: factory decisions <path>`.

**What a decision looks like.** In the editor's third tab, **Decisions** (`#decisions`), each item waiting on you shows its open decisions, oldest item first, under a line such as "2 questions need your answer before this can be built". A decision has one or two sentences on why it matters, the question, two to four options with what each leads to (the recommended one marked), and one sentence that says why it waits: "If you do not answer by 2026-12-21 14:00 UTC, the factory goes with CSV." in mode `on`, "This waits for your answer. The factory chooses nothing by itself in this project. Left to itself it would go with CSV at 2026-12-21 14:00 UTC." in `report`, or, for a one-way door, "This one waits for you, with no deadline: it was flagged as possibly hard to undo because of the word "migration" in the description." The question is in everyday words; its exact technical meaning, when the run gave one, is under **Exact meaning**, closed until you open it. When a precedent would settle it, the tab names the precedent and the option it would choose. When the screen run doubts that the precedent fits, the decision has no deadline and says "An earlier answer of yours may fit here, but the factory is not sure it does. This waits for your answer." One click on an option answers it; **Write an answer** opens a box for your own words (one line, up to 1,000 characters). **Use this for similar questions** is ticked by default, and you can add a note saying why.

Under the decisions, "The factory will go ahead on these unless you say otherwise", are the item's assumptions in two lists: "What users will notice", shown, and "Engineering choices", counted and closed until you open it. An assumption the run did not call one that users notice is with the engineering choices, so nothing is hidden. **That is wrong** on an assumption shows the exact question it answers and opens a box for the right answer; it becomes a decision you have answered, outside the limit of five, and the result reads "assumption 2 is now Q3, answered". If the tab refuses a dispute (the assumptions changed since you looked, say), the refusal repeats what you wrote, so you can copy it. After any refusal the tab reloads, so an answer that was saved before something else failed shows as settled.

An item that left `decide` with a decision still open (you sent it back, or it was parked) is listed under **Not at decide**. Its card is headed "One question on this item is still open" (or how many are), each of its decisions says "This waits for your answer. Nothing is chosen for you." (a one-way one says its own sentence), and none of them is counted as waiting. A groom run clears them. An item at `build` with a decision still open keeps its card under Waiting on you, where you can still answer it, but its card and its decisions say the same: only a deadline at `decide` settles anything.

**How a decision is settled.**

- **By you**, in the tab or on the command line, or with a button on [Telegram](#telegram).
- **By a precedent**, in mode `on` only: the first run cited it, it is still in force, the screen run said it fits, and the decision is reversible. It is listed as settled, with the precedent named, and you can change it.
- **At the deadline**, in mode `on` only: a reversible decision takes its recommended option. The tick does this in code before it looks for a run. A stopped or switched-off factory applies nothing; when you resume, `factory resume` says how many overdue decisions the next tick will settle. A decision whose suggested precedent the screen doubts has no deadline: it waits for you. So does every open question of an item that already has a [drawing](#drawings).

**A one-way door is settled only by you, in the Decisions tab or on the command line.** Never by Telegram, a precedent or a deadline, in any mode. The door check runs again at the deadline and at a Telegram press, not only when the decision was raised. If an item at `decide` gains a door later (you add one to `oneWayDoors`, or its description now says "drop the old table"), its open decisions become one-way doors on the next tick, with no deadline, and a `decision-door` event names the door. A message already sent for such a decision is edited to say the question was replaced, and a new one without buttons follows. A press on the old message is answered "this question was replaced".

**Leaving `decide`.** When nothing is open, and in `report` you have confirmed (your answer that leaves nothing open counts; for an item with nothing to ask, press Continue), code writes two sections into the item's factory brief, "Decisions" (each question, its answer and who settled it) and "Assumptions", and the item moves to `build`, or first to a [drawing](#drawings) when it makes a new screen and drawings are on. An item with a drawing you have not approved never leaves by itself, in any mode, and Continue does not move it: approve the drawing or ask for changes. At `build` the item waits under Ready until it is built. An item you put at `decide` yourself (`factory set-stage "$F" BL-012 decide`) waits for you in every mode, and no deadline default applies to it: `set-stage` clears the deadline of each open decision, so Telegram, the tab and `factory decisions` all say "This waits for your answer. Nothing is chosen for you." A Telegram message already sent for such a decision is edited to say the question was replaced, and a new one follows. Only an item the screen placed there in this stay leaves by itself in mode `on`, or takes a default. If the item was screened in an earlier stay, it leaves when you answer what is open or press Continue. If it was never screened, Continue refuses it: "BL-012 has not been screened for questions yet: put it at questions to have it screened, or at build", followed by the command `factory set-stage <path> BL-012 questions`. A groom run on the item later clears its questions, decisions and assumptions, and a drawing if it has one, removes the two sections from the brief, and asks afresh. An earlier answer comes back only if it was kept as a precedent: not one given with "Use this for similar questions" unticked (`--no-precedent`), and not one settled at the deadline. An item you take out with `factory leave` keeps the two sections, so you can build it by hand from them. If it is selected again, or you put it back with `factory set-stage`, they are removed.

**Precedents.** Every answer you give is kept in `docs/backlog/factory/precedents.json`, a committed file, unless you untick "Use this for similar questions" (`--no-precedent` on the command line). An answer settled at the deadline is not a precedent. The precedents in force, newest first (at most 200), are given to later questions runs, which may cite one. The file is committed, so it can arrive with a pull: it is read strictly, and an entry whose item is not an id, or whose text is not one plain line within its limit, makes the file count as damaged until you fix it. Ids run `D-001` upward and are never reused. The tab's **Precedents** panel lists them, and **Retire** (click it twice) takes one out of use; a retired precedent stays in the file and is no longer given to runs.

**Changing an answer.** The tab's **Settled** panel lists recent answers with who settled each (you, the default at the deadline, or a precedent), and **Change** while the item is at `decide` or `build`. A change rewrites the brief's sections and retires the precedent the old answer wrote. A change to an item that was already [drawn](#drawings) also asks for a new drawing. While a drawing is being made, an answer is refused; give it when the drawing is there. An answer from the tab to a decision that was answered elsewhere in the meantime (on the command line, on Telegram, in another tab) is refused and the card reloads; only the Change box replaces an answer. On the command line an answer replaces the one standing; add `--since` with the item's `stageSince` to have it refused if the item has moved.

**The record.** The tab shows two shares: your answers that took the recommended option, and precedent suggestions you took. They are your evidence for moving from `report` to `on`. The Factory tab's "Needs you" count includes open decisions, and drawings that wait for you, on items at `decide` and links to the tab, its Ready rows show how many decisions and assumptions an item carries, and a parked item's id opens the item.

The same at the CLI:

```bash
python3 "$B" factory decisions "$F"                          # what waits on you; --json for the records
python3 "$B" factory decisions "$F" BL-012 --full           # one item, with every exact meaning and choice
python3 "$B" factory decide "$F" BL-012 Q2 --option b
python3 "$B" factory decide "$F" BL-012 Q3 --text "Keep the old format for a release" --note "Two users read it"
python3 "$B" factory decide "$F" BL-012 Q1 --option a --no-precedent
python3 "$B" factory decide "$F" BL-012 --assumption 2 --text "It goes in the reports module"
python3 "$B" factory decide "$F" BL-012 --continue            # report mode: an item with nothing to ask goes on
python3 "$B" factory precedents "$F"                         # every precedent; --json for the records
python3 "$B" factory precedents "$F" --retire D-004
```

`factory decisions` prints the card of the Decisions tab in the same words and the same order. It lists what users will notice and counts the engineering choices; `--full` lists those too, with the exact meaning of each question and assumption and where each assumption comes from, and prints long lines whole. Assumptions carry the number `--assumption` takes; the short form does not number the ones it only counts, so read them with `--full` first. Every text from the backlog is one line, with control characters removed. After a deadline a decision reads "Left to itself it would have gone with CSV by now." in mode `report`, and in mode `on` "The time to answer has passed. The factory goes with CSV the next time it runs.", or "once it is running again" while the factory is stopped or switched off. A reversible decision nothing will settle by itself (its item is anywhere but `decide`, or was put there by hand) reads "This waits for your answer. Nothing is chosen for you." For an item that has gained a one-way door since it was screened the command line says so at once; the tab and Telegram still name the deadline until the next tick makes the decision one-way, and no default is applied. (When a merge gave the item the flag, the tab says so at once too, and only Telegram is behind.) An earlier answer that may settle it reads "An earlier answer of yours (D-003) would choose: JSON." Every action names the item's `stageSince` in the tab, and is refused (409) if the item has moved. Every answer writes a `decision-settled` event and is committed by explicit path.

**A project where the factory settles its own questions.** "Who settles questions" in the [Factory settings](#factory-settings) tab (`decisions.settledBy`, `operator` as it ships) can be `factory`. Then, for each step that is "On its own":

| Where the factory stops for you otherwise | What it does |
|---|---|
| A question, hard to undo or not | Takes its recommended answer at once. The Decisions tab says "Settled by the factory", and you can change the answer until the build starts |
| More than five questions | Looks at the item once more; the second time it takes the recommended answers |
| A rewrite of the item | Applies it |
| A split or a repeat | Carries it out. A part of such a split is never split again |
| Dropping an item, or closing one as already done | Does it, with the reason in its notes |
| An item it could not judge, or that is not ready | Looks at it once more, then stops the item and tells you |
| A question in the middle of a build | The build chooses and records the choice. If it stops all the same, the item gets one more look, then stops |

- A step set to "Ask me first" still asks you.
- It goes through the same Accept you would press, with every refusal in force, and each item gets one more look at most, so it ends with a finished or a stopped item and never goes round.
- An item you opened again after it was dropped is not dropped a second time without you.
- It does not drop an item another open item depends on, nor drop or combine one you wrote a step on. Those cards wait for you.
- If you changed an item after the factory looked at it, what it suggested then is not done: it looks at the item again.
- It never throws away your own word. Where another look would lose an answer of yours, your "You merge it", a drawing you approved or a note you sent the item back with, the card waits for you.
- Its answers are never kept as precedents, and a hard-to-undo one still counts in the [risk](#merging-by-risk) of the change.
- What still waits for you: [your steps](#your-steps), a drawing while [drawings](#drawings) are on, a stopped item, and a pull request that is yours.
- What it dropped, split or combined can only be undone by hand.

### Drawings

An item that makes a new screen, or rearranges one, can stop before it is built and show you a drawing. It shows what is on the screen and where, and what each button does. It does not show the look: colours, spacing and fonts are left to the project's own style, and you can ask for a mock page to get an idea of it. You approve it or ask for changes, and only then is it built. Drawings ship switched off, and each project has its own switch.

**Which items get one.** The triage run says what the item does to the screens your users look at:

- `none`: nothing.
- `small`: a change that follows what is there, such as one more field in a form or a reworded button. The item goes on as usual.
- `new`: a new screen, panel or form, or a real change of layout. Only this one stops for a drawing.

When the item also has questions for you, they come first and the drawing follows your answers. An item you put at `build` yourself (`factory set-stage "$F" BL-012 build`) is built without a drawing.

**What you see.** The card stands in the Decisions tab under **Waiting on you**, and counts on the tab's badge. It opens with one line that says what was drawn and one that says what changes for your users. Then comes each screen as boxes, marked "New screen" or "Changed screen", with how to get there. On a screen that was there before, new parts are marked NEW. Under the boxes are "What happens" (what each button or link does) and "When it is empty or something goes wrong", then "Why it looks like this", "What else was considered" and what you asked for so far. The names of the files are in a closed "Full detail".

**Your two answers.**

- **Approve.** "The build starts from this drawing." The item goes to `build`.
- **Ask for changes.** Write what should be different, in one line of up to 500 characters. The factory draws it again with your note and the card comes back. You can do this as often as you like. Approve is refused while an unsent change stands in the box, so a note is not lost by accident.

While a question or a suggestion on the item is still open, the card says to settle that first and shows no buttons. If the item moved since you opened the page, your answer is refused and the card reloads, so you never approve a drawing you did not see.

**Show me a mock page.** A mock page is one page that shows how the drawn screens could look, in the project's own style. It is made only when you ask, with the button on the card or with `factory drawing "$F" BL-012 --mock`.

- While it is made, the drawing leaves "Waiting on you" and stands under "Waiting for a mock page", where you can read it but not answer it. It comes back as it was, with the page, or with a sentence that the page could not be made. Then you can ask again. While the factory is stopped, switched off, or held until somebody resumes it, nobody makes the page: the card then says so, with the command that gives you the drawing back without one.
- **Open the mock page** opens it in a tab of its own. It is a picture of a screen: no button on it does anything, nothing you type is sent, and a link leads only to another place on the page.
- You still approve the drawing, not the page. The build takes the look from the page, and where the two differ the drawing wins. The review compares with the drawing only.
- A new drawing has no mock page until you ask again.
- The page stays on the computer that made it, for about a week. It is never committed, and no part of it goes to Telegram or into the pull request, which only says that a mock page guided the look of the build. Once it is gone, the card offers to make a new one, and a build that starts goes on without it.

**Nothing is approved by silence.** A drawing has no deadline. No time that passes, no message, no tick and no Continue approves one: only you do, in the tab or on the command line. With [Telegram](#telegram) on, a message says once per drawing that it waits ("<project>: BL-012 <name>: a drawing is ready for you to look at, in the Decisions tab."), with no buttons and no part of the drawing, and the daily digest lists the ones that wait. When a mock page you asked for is ready, or could not be made, one more message says so.

**The same on the command line.** The boxes are drawn in text.

```bash
python3 "$B" factory drawing "$F"                                 # the drawings that wait for you
python3 "$B" factory drawing "$F" BL-012                          # one drawing, and the commands that answer it
python3 "$B" factory drawing "$F" BL-012 --approve
python3 "$B" factory drawing "$F" BL-012 --change "Put the search box above the table"
python3 "$B" factory drawing "$F" BL-012 --mock                   # ask for a mock page
```

`--since TIME` goes with each of the three (`--approve`, `--change` and `--mock`): it is refused if the item has moved since that time. The commands printed under a drawing already carry it, so a pasted approval never lands on a newer drawing. `--json` prints the records and goes only with looking, not with one of the three. A mock page is opened in the Decisions tab: the command line only says that it is there.

**What the build and the review do with it.** The build gets the approved drawing and builds those screens, parts and actions. The review compares the finished change with it. When something you approved is missing or works differently, or something was added that changes what a user can do (a whole screen, say), the change does not pass: it goes back to the build, or to you when the review asks for a person. A smaller difference goes through, but the pull request is then yours to merge, with the difference under "Before you merge". A pull request with a new or rearranged screen whose drawing you have not approved is yours too. A small change of a screen is under "Good to know" and holds nothing back.

**Your notes come after the drawing.** When you send a pull request back with a note that says something else than the drawing, the build and the review follow your note, until you approve a new drawing.

**When a drawing stops counting.**

| What happens | What becomes of the drawing |
|---|---|
| The item is groomed again, or its questions are asked again | It is gone, with your notes on it. |
| You answer a question, change an answer or say an assumption is wrong after it was drawn | Your approval no longer counts. A new drawing is made from the old one, your notes and the new answer. Giving the same answer again changes nothing. |
| You put the item back at a stage before `build` by hand | Your approval no longer counts. The drawing and your notes stay. |
| The verification, the review, a conflict or you send the item back to the build | It still counts, and so does your approval. |
| You take the item out of the factory | It is gone with the item's other records. |

**Switching it on.** Print the settings, change one value and save them:

```bash
python3 "$B" factory config "$F" > /tmp/factory-config.json
# in /tmp/factory-config.json, under "stages" and "wireframe" (the name of drawings in the settings): "mode": "on"
python3 "$B" factory config "$F" --set /tmp/factory-config.json
python3 "$B" factory doctor "$F"        # stages: ... wireframe on ...
```

The block with its defaults:

```json
"wireframe": {"mode": "off", "model": "opus", "maxTurns": 60, "maxBudgetUsd": 2.0, "timeoutSeconds": 1200}
```

| Setting | Meaning | Accepted |
|---|---|---|
| `mode` | whether new screens are drawn first | `off` or `on`; there is no `report` |
| `model` | the model that draws, and that makes a mock page | `fable`, `opus`, `sonnet` or `haiku` |
| `maxTurns` | the most turns of one run, for a drawing or a mock page | 1 to 500 |
| `maxBudgetUsd` | the most one run may cost, in dollars | above 0, at most 100 |
| `timeoutSeconds` | the longest one run may take | 30 to 14400 |

Triage must be switched on too (`report` or `on`), because it says which items make a new screen. **Switching it off hides nothing.** A drawing that waits still waits and can be answered. An item that waits for one to be made stays where it is, and `factory status` and the Factory tab name it with the way on: switch drawings on again, or go on without one with `factory set-stage "$F" BL-012 build`. An item that waits for a mock page is named too, with the way back to its drawing: `factory set-stage "$F" BL-012 decide`. A mock page cannot be asked for while drawings are off. While a drawing waits for you, `factory status` says how many do.

**Its limits.**

- The review reads code. It can see that a button is missing, not that a page looks wrong. Look at a new screen yourself before you rely on it.
- Whether a change is `small` or `new` is a model's judgement. The review looks a second time, and a new screen it finds without an approved drawing makes the pull request yours.
- On an item with an approved drawing, one more screen that nobody drew is caught only when the review notices it.
- An item with questions and a drawing asks for you twice.
- On a narrow page a large drawing puts the buttons far down: read it on a wide one.
- An item that went through triage before you switched drawings on goes on without one.
- Of the notes you send pull requests back with, the last five stay beside an approved drawing, until you approve a new one. On an item that is nearly at its size limit they are left out. The newest is then still read, until the factory next sends the item back by itself.
- With drawings switched off, an item whose drawing you never approved goes on to `build` when you put it back at an earlier stage yourself and its stages are done again.
- If you move an item away and back while its drawing is being made, the drawing may not know an answer you changed in between. It still waits for your approval.
- An address inside your product that looks like a folder of a computer (`/Users/<word>`, `/home/<word>/...`, `/root/...` or `/tmp/...`) is shortened on the card.
- On an item whose record is nearly full, a change you ask for can leave no room for the new drawing. The item then stops with that reason: put it back at `decide` to approve the earlier drawing, or take it out.
- While a mock page is being made the drawing cannot be answered. To have it back at once, for example while the factory is stopped or held, use `factory set-stage "$F" BL-012 decide`.
- A mock page that holds something code does not allow (a script, a link to another address, an element it does not know) is thrown away, and the run is tried again as often as any other (`maxAttempts`). Nothing checks that the page shows what the drawing says.
- A mock page is a model's work and can show any words. Nothing on it is a message from the factory: do nothing a mock page tells you to do.
- No drawing has been made by a real run yet. What one costs, how good it is and how often a run fails are not measured.
- No mock page has been made by a real run yet. What one costs, how good it looks and how often one is refused are not measured. Its messages have not been seen on the real Telegram service.

### Your steps

An item can need something from you that is no question and no pull request: publish a setting in an admin page, check something on the live site, change a DNS record. Such a step is written on the item, and there are three kinds:

| Kind | What the factory does |
|---|---|
| Before it is built | An item it has not taken yet is not selected. One that it works on already goes on through every question, and then its build waits until you say the step is done. Meanwhile the item takes no place from the others. |
| After merging | Nothing waits for it. Once the item has shipped, it is on your list until you tick it off. |
| All of it is yours | The factory leaves the item alone. When you have done it, set the item's status to `shipped`. |

**Where they come from.** You write one down in the item's drawer in the Backlog tab, on the command line, or when you add an item. The groom finds them when it reads an item with the code beside it: at most three before the build and three after, or that all of the item is yours. When an item ships, what its review left to do under "After merging" becomes steps too, for the items that shipped before this release as well. An item holds at most ten, the closed ones included.

**What you see.** In the Backlog tab a mark beside the item's name ("Needs you first", "Yours to do", "1 step after merging", "Shipped, 1 step left for you"), and a filter **Needs you** that shows the items with a step you can take now, the shipped ones too. In the Factory tab, under "Needs you", the list **Your steps**. On Telegram one message when a build starts to wait for you, and the count in the daily digest. A step's words are sent there only at the detail `full`.

**Guide me** copies a prompt. Paste it into a Claude Code session opened in the project: Claude reads the item, does every part of the step it can do itself, asks for your yes before it changes a live system, and takes you one action at a time through the parts it cannot do. It never asks you to paste a password, and it closes the step only when you say so.

**Done** and **Not needed** close a step, each with room for a note. The note goes with the item: the build and the review read what you found. Only you close a step: no run, no deadline and no button on Telegram does. The factory does not check that a step was done, it takes your word.

```bash
python3 "$B" steps "$F"                                  # what you can do now, in every item
python3 "$B" step "$F" BL-042 --before "Check on the live site that errors reach the monitoring"
python3 "$B" step "$F" BL-042 --done 1 --note "They do, under the name app-error"
python3 "$B" step "$F" BL-005 --mine "Point the domain at the app, at the registrar"
python3 "$B" step "$F" BL-005 --not-needed 1             # the factory can do this one after all
```

`stages.groom.yourSteps` is `on` unless you set it to `off`: then no run looks for steps and none are added from a review. The ones that are there still hold, because your own word is not a setting. A step is saved in the backlog file, which is committed, so write no password in one.

### Manual only

Some stories you would rather build yourself. Mark one **Manual only** and the factory never picks it. Every item is open to the factory unless you do.

- **When you add it:** `/add-to-backlog --manual <description>`, or say so in your own words. The skill never asks about it. On the command line: `add ... --manual`.
- **On an item you have:** tick **Manual only** in the editor's Edit form, or run `edit <path> BL-012 --manual`. Untick it, or `--no-manual`, and the factory may pick it again at its next daily selection.
- **In the Backlog tab** such an item has a mark beside its name, and the filter **Manual only** shows just these.

If the factory is working on the item when you mark it, it lets go at once. Work still going on there is thrown away. A pull request that is open on GitHub stays open for you, and the form says so before you save. A shipped item keeps its record.

Auto-prioritize still ranks these items, an item that depends on one waits until you have shipped it, and the skills you start yourself (such as `pr-from-backlog`) build it as any other. It is not the same as "All of it is mine to do" under [Your steps](#your-steps): that is for an item with nothing to change in the repository.

### The weekly note

Once a week the factory can tell you what keeps going wrong in its work, and what could be changed so that it stops. It only tells: nothing changes because of a note until you press a button.

**How it is made.** Code reads the factory's own event log and the backlog. It counts the same trouble with the same cause: work that failed, a change that went back to be built again, a review that was not shown everything, an item the factory gave up on, why finished changes came to you, and each time you decided otherwise than it suggested. It also notices when you merged ten changes of one kind in a row just as they were, because then a setting could spare you those. What happened only once is left out. Then one run that can only read writes at most five suggestions, each about one of the things that were counted. Every number you read is counted by code. The words of a suggestion are a model's.

**Where you read it.** In the Factory tab, under "What keeps going wrong", or with `factory note`. At the top it says in a line or two how the work went: what was merged, what went back, what it cost, and what waited longest for you. A number the factory did not record is left out, and a cost that is not complete reads "at least". Under each suggestion stands how often it happened, to which items, and what it cost when that is known. It also says so when the trouble has not come back since the factory was updated, because then it may be over. For each you can:

- **Add to backlog**: a suggestion about this project becomes an item, marked with where it came from. It is not raised again while that item is open. Once the item has shipped, only what happens after that day counts. Discarding the item counts as "Not worth it".
- **Not worth it**: it comes back only when a period holds at least twice as many cases.
- **Copy**: in place of "Add to backlog", for a suggestion about the factory itself or its settings.

**When it comes.** On Monday from six in the morning, on your computer's clock, or at the first chance later that week if the computer was off. A week in which nothing new went wrong twice brings no note, no message and no cost. "Write one now" asks for one at the next tick. The day's work never waits for a note: it is written before the next item and needs what every run needs (no pause, no blackout window, room in the budget), and when it cannot run, the items go on.

**When it fails.** A run that fails is paid for and tried once more (`maxAttempts`, at the top of the settings, counts here too). Then the factory leaves it until the next Monday, or until you ask for a note. So one note costs at most 4 dollars with the settings as they come. A run that you stop, or that a pause ends, is not counted as a try, and what it had used comes on top. A note that you asked for and that is not written within seven days, because the factory was off for example, is forgotten: ask again.

**Switching it on.** It ships switched off. Set `stages.note.mode` to `"on"` in the settings of each project that should have it:

| Setting in `stages.note` | What it is | Accepted |
|---|---|---|
| `mode` | whether there is a weekly note | `off` or `on` |
| `model` | the model that writes the suggestions | `fable`, `opus`, `sonnet` or `haiku` |
| `maxTurns` | the most turns of the run (40) | 1 to 500 |
| `maxBudgetUsd` | the most one run may cost (2 dollars) | above 0, at most 100 |
| `timeoutSeconds` | how long the run may take (900) | 30 to 14400 |

Switched on on another day than Monday, the first note can come on the next Monday. Switched off, nothing is counted or written, and a note that is there can still be read.

```bash
python3 "$B" factory note "$F"                               # read it; it prints the commands below, filled in
python3 "$B" factory note "$F" --write                       # have one written now
python3 "$B" factory note "$F" --add 1 --note TIME           # suggestion 1 becomes a backlog item
python3 "$B" factory note "$F" --dismiss 2 --note TIME       # suggestion 2 is not worth it
```

`--note TIME` names the note you read, so a press or a command never settles a suggestion of a newer one. With [Telegram](#telegram) on, one message per note says that it is ready, and nothing of what it says.

The last note and what you did with each suggestion are in `docs/backlog/factory/note.json`, which git ignores, like the event log. An item you add is an ordinary item and is committed as one.

**Its limits.**

- It knows only what the factory recorded. A bug found after a merge, or a comment you wrote on GitHub, is not in it.
- Two causes worded alike count as one, and one cause worded in two ways counts as two.
- Nothing checks whether a suggestion is wise.
- It is about one project on one computer.
- Some counts begin with this release: why a pull request came to you, a corrected assumption, which check of the project failed, and a kind of change that you always merged as it was. That last one needs ten in a row, and one that went back, was opened again, was changed by hand or was closed starts the count again.
- It looks back 90 days for those ten, and over less when the log is deleted sooner (`log.deleteAfterMonths` below 5).
- If `note.json` is damaged, it is set aside when the factory next writes to it. What you added or turned down before is then forgotten, so a suggestion can come back.
- If `note.json` cannot be opened at all, no note is written and nothing is spent on one. The panel names the file: check its permissions, or move it away. Everything else goes on.
- A problem with the note's own run that is about the account, such as a login that expired, pauses the whole factory as any run's does. A pause over the note's model ends when that model answers, or when you change it or switch the note off and run `factory resume`.
- No real run has written a note yet. What one costs and how good its advice is are not measured.

### Telegram

Telegram is optional and ships switched off. One bot serves every project's factory on the computer. Use one bot per computer: with the same token on two Macs, a press or a `/stop` goes to whichever Mac reads first, and the other answers "this project is not on this computer". It sends a message for each decision with a button per option, an alert when something needs you, and a daily digest, and it takes a `/stop` command. Free-text answers, and any other command, are not taken over Telegram.

**Tried against the real service in part.** The automated tests use a local stand-in for Telegram. On 2026-12-20 set-up, all eight checks of `factory telegram "$F" test` and the reader job were run on a real bot and passed. A decision message from a tick, an answer by button to a real decision, an alert, the digest and `/stop` have not yet been seen on the real service. Before you rely on it, run `factory telegram "$F" test` (below): it tries a message, a button press and an edit on your own bot and prints what worked.

**Create the bot (once per computer).**

1. In Telegram, open a chat with @BotFather.
2. Send `/newbot`.
3. Give it a display name, then a username that ends in `bot`.
4. Copy the token BotFather replies with. Paste the token only at the prompt of `setup`, in your own terminal. Do not paste it into Claude, a chat or a file.

Anyone who holds the token controls the bot. If it leaks:

1. Send `/revoke` to BotFather. It replaces the token, and the old one stops working.
2. `python3 "$B" factory telegram "$F" uninstall` (set-up refuses while the reader job runs).
3. `python3 "$B" factory telegram "$F" setup`, with the new token.
4. `python3 "$B" factory telegram "$F" test`.
5. `python3 "$B" factory telegram "$F" install`.

**Then, in your own terminal** (not through Claude: set-up refuses to run without a terminal, so the token never passes through a session):

```bash
python3 "$B" factory telegram "$F" setup       # paste the token (it is not shown), then message the bot
python3 "$B" factory telegram "$F" test        # a message with two buttons: press one
python3 "$B" factory telegram "$F" install     # the reader job, so answers arrive within seconds
python3 "$B" factory telegram "$F" status      # the bot, the secret, the reader job, the last read, this project's settings
```

`setup` reads the token without showing it, asks you to send any message to the bot from your own account in a private chat, shows who sent it and asks you to confirm it is you. The token prompt and each question wait at most 10 minutes; then set-up ends, saves nothing and says so, because it holds the reader's lock while it waits. Set-up also adds `/stop` to the bot's command menu. It then stores the token and your account's id in `~/.claude/product-backlog-factory/telegram.json`, readable only by you. The token is written nowhere else: never printed, never put in an event or a log, and removed from every error message. If a bot is already set up, `setup` asks before replacing it. After a replacement it says that decisions already sent go out again through the new bot, and that a `/stop` sent to the old bot does nothing.

`test` checks, on your bot: that it answers, that a message with buttons is sent, that a button's data of 64 bytes is accepted and of 65 refused, that your press arrives and is acknowledged, that the message can be edited, that an edit which changes nothing is refused, and what happens when two programs read at once. It prints one line per check and keeps the results in `~/.claude/product-backlog-factory/telegram-state.json` under `measured`.

Last, switch Telegram on for each project that should use it: set `notify.telegram` to `"on"` in the settings: “Send messages for this project” under “Telegram messages” in the [Factory settings](#factory-settings) tab, or by printing, editing and saving the config as under [Switching a stage on](#the-front-half).

**For a first try:** run `test` before `install`. Install the reader job from the installed plugin, not from a clone or a working tree: a copy outside the plugin cache stays pinned, and the job then runs whatever is edited there.

**The reader job.** `install` adds one launchd job for the computer, `com.product-backlog.factory.telegram`, running `~/.claude/product-backlog-factory/telegram-v1.py`. It reads Telegram with a long poll and starts no model, so a button is answered in a second or two. A lock makes sure only one program on the computer reads the bot. Without the job, a tick reads Telegram instead, but only the tick of a project whose `notify.telegram` is on, so an answer can take up to `tickMinutes`. A tick reads up to ten batches of 100 updates while they keep coming, so a `/stop` behind many other messages is still applied within one tick. The job ends itself every 12 hours and launchd starts it again, which picks up a plugin upgrade. `factory telegram "$F" uninstall` removes the job; the secret stays. Its output goes to `~/.claude/product-backlog-factory/telegram.log`.

**Settings**, in the `notify` block of `docs/backlog/factory/config.json`:

| Setting | Meaning | Default |
|---|---|---|
| `telegram` | `off` or `on` for this project. | `off` |
| `detail` | `full`, or `minimal`: only ids and counts are sent (and a hold's kind, one code word), with no buttons. | `full` |
| `quiet` | Quiet hours, in the shape of `blackout`: days, hours and a timezone. | `[]` |
| `digest` | The digest's local time and timezone, `{"at": "08:00", "tz": "America/New_York"}`. | as shown |

**What is sent.**

| Message | When | Buttons |
|---|---|---|
| A decision | When it is raised | One per option, the recommended one marked. None for a one-way door: the message says to answer in the Decisions tab. |
| An alert | An item parked; a hold only you can end; the launcher could not commit; a drawing is ready for you to look at, once per drawing; a mock page you asked for is ready (sent only from the computer that has the page) or could not be made; a [weekly note](#the-weekly-note) is ready, once per note and with nothing of what it says | None |
| The daily digest | Once a local day per project, at `digest.at` | None. It leads with what needs you, then what was done in the last 24 hours, then what was assumed or settled by default or precedent in place of asking. |

A decision's message holds the project's folder name, the item's id and name, one line on why the question matters, the question, each option with one line on what it leads to, the recommendation and what happens at the deadline. That one line is the first thing left out when a message is too long. It never holds the question's exact technical meaning or a file's contents, and it never says what flagged a decision. An absolute path is shown as `…/<file name>` (one with a space in a folder's name keeps what follows the space). A path inside the project that a run wrote into the question, an option or the line on why it matters is sent as written. It is plain text: each part of it is one line, cut to its limit and to Telegram's. With `detail` set to `minimal` a decision reads "A decision is waiting on BL-012.", and alerts and the digest carry only ids, counts and a hold's kind.

What `detail: "full"` can send: the project's folder name; item ids and names; questions and the line on why each matters, option labels and what each leads to; the deadline; an answer you wrote, when a decision that was sent is settled in the tab; in alerts, a stopped item's reason (it can quote a check's echo of what a model wrote), the detail of a pause only you can end, git's first line on a failed commit, and what git or GitHub said when the work on pull requests failed (that can name the repository's address); that a [drawing](#drawings) waits, that a mock page is ready or could not be made, and that a weekly note is ready, but no part of any of them; in the digest also why a stage is set aside and why your local `main` is behind. It never sends a decision's exact technical meaning, what flagged it, or a file's contents, and an absolute path only as above. Link previews are off on every message.

**Quiet hours.** Nothing is sent or edited during them. When they end, every decision still open, every drawing that waits for you, a weekly note that is ready and every hold only you can end is sent. A parked item or a failed commit first seen in quiet hours appears only in the next digest. A digest that falls in quiet hours goes out when they end.

**Answering.** A press on a button settles the decision as yours, through the same code as the tab, commits it, and edits the message to show the answer without buttons. A press always keeps the answer as a precedent (there is no box to untick on the phone); to undo that, retire the precedent in the Decisions tab or with `factory precedents "$F" --retire D-004`. A press on an item that has gained a one-way door since the decision was sent is refused. A press on an old message whose question has changed since is answered "this question was replaced"; a decision already answered elsewhere is answered "already answered". A decision settled elsewhere has its message edited to show the answer. Messages and presses from anyone but you are ignored without a reply. Nothing received from Telegram is ever given to a model. Telegram keeps a press for at most 24 hours: if the computer was off longer than that, answer in the tab.

**Sending is the tick's last step.** Each tick compares what should have been said with what was said (kept in the project's `state.json`, under `notified`) and sends the difference, at most ten calls a tick. A send that fails is tried again on the next tick, so a sleeping Mac or a lost network loses nothing: the backlog is the record, never Telegram. A send Telegram refuses is skipped and tried last; two refusals end that tick's sending. A failure is logged when its reason changes and shows in `factory status` (a `telegram:` line), `factory doctor` and the Factory tab's health area, with Telegram's own status and words (for example "sending to Telegram: 403 Forbidden: bot was blocked by the user"). It never changes anything else. The tick saves its state before it sends: a state that cannot be written (a full disk) sends nothing, so the same messages are not sent again on every tick. A decision settled by a press is edited once more by the send step, so the message shows the answer even when the reader's own edit failed. If you replace the bot, each project's open decisions are sent again through the new one.

**`/stop`.** Send `/stop` to the bot to stop every factory on this computer: you do not have to name a project from your phone. Any case works, words after it are allowed, and `/stop@<your bot>` works too. A stop is applied before anything else that arrived with it, and the bot replies that it is done. **No reply means the stop was not applied:** stop the factory on the Mac (`factory stop "$F"`). Resuming is done on the Mac, never from Telegram: `factory resume "$F"` in any project clears it for every factory (and that project's own stop switch). Until then the Factory tab says the stop applies to every factory on this computer, `factory status` says the same (also while the project's own stop is set), and `factory doctor` fails its `stop-everywhere` line. The tab's Resume notice says when it ended that stop too. If the stop file cannot be written whole (a full disk), an empty `stop` file is left, which counts as stopped.

**A reader that has gone quiet shows.** The reader notes the time of each read that worked (`readAt`, at most once a minute). When no read has worked for 15 minutes with the reader job installed, or for three tick intervals without it, `factory status`, `factory doctor` and the tab say "no read for N minutes", or "no read yet". Then a `/stop` sent now is not seen. An abandoned set-up prompt holds the reader's lock until it times out.

**What is stored where.** All in `~/.claude/product-backlog-factory/`, shared by every project: `telegram.json` (the token and your id, mode 0600), `telegram-state.json` (the read position, the projects on this computer, the last test's results), `telegram.lock` and `telegram-state.lock`, `stop` (the stop for every factory), `telegram-v1.py` and `telegram.log` (the reader job). Each project keeps what it has sent in its git-ignored `docs/backlog/factory/state.json`. Nothing about Telegram is committed.

### Execution

From 0.17.0 the factory can take an item past `build`: a model run writes the change in a private copy of the repository, code runs your verification commands on it, a second run reviews it, and code opens a pull request on a `factory/` branch and watches it until it is merged. Your own files are not touched: the factory's build commits only on its branch, and its code reaches `main` only through the pull request. The launcher still commits the backlog's own files on your local `main`, as since 0.13.0, and with `git.sync: merge` brings local `main` up to date with a merge commit.

**The four stages and the two modes.**

| Stage | Done by | What it does |
|---|---|---|
| `build` | one model run, in a private copy | Writes and commits the change, or stops as `blocked` with a question. Code then checks the branch. |
| `verify` | code | Runs `stages.verify.commands` in a sandbox, on a fresh checkout. A failure sends the item back to `build` with the output. |
| `review` | one read-only model run, in a fresh checkout | Gives `pass`, `changes` (back to `build` with the findings) or `escalate` (a person merges). |
| `merge` | code, on every tick | Pushes the branch, opens the pull request, watches it, and merges it only when every gate below passes. |

Two settings drive them, and both ship `off`:

- `stages.build.mode` covers build, verify and review (they have no mode of their own). `off`: nothing is built; an item that reaches `build` waits under Ready, as before, and you build it by hand. `report`: build, verify and review run, and the item waits at `merge` with its branch unpushed; you push it with the tab's button or `factory pr "$F" BL-012 --open`. `on`: the factory pushes and opens the pull request itself.
- `stages.merge.mode`. `off` and `report`: you merge every pull request; in `report` the factory also notes in the item's record (`pr.wouldMerge`) whether it would have merged it. `on`: the factory merges the pull requests that pass every gate.

**What a build can and cannot reach.** A build runs `claude -p` in its own copy of the repository under `~/.product-backlog-factory/work/`, made from your remote's `main` at the moment it starts (commits that exist only on your computer are not in it). The copy has no remote and none of your other history. The run has six tools (Bash, Edit, Write, Read, Glob, Grep), and a full build (below) a seventh, Agent, limited to four roles; no web tools, no skills and none of your MCP servers, and its settings come from the launcher: Claude Code's own sandbox, writes only inside the copy, no network (unless you list hosts in `stages.build.network`), and your GitHub, ssh and netrc credentials unreadable. With `registry.npmjs.org` listed there, npm works in a build (`npm view`, `install`, `ci`, `audit`, `run`): the launcher names a cache folder of the attempt's own for it (`npm_config_cache`), because npm's usual cache is in your home folder, which a build cannot write. The cache goes when the attempt's folder goes. A dependency that npm fetches from GitHub by git does not work: github.com is not reachable from a build. Where this was seen: by hand in the kit's folder on 2026-12-24 (three small runs), and the kit's step 59 measured the cache folder itself; not yet in a build the tick started. A rule and a hook refuse `git push`, `gh` and remote changes (a command that names `gh` as a word of its own, also inside a quoted text before a space, or `launchctl` anywhere, is refused; the build is told to search with its Grep tool), but they are not what holds: the missing remote, the sandbox and the missing credentials are. After the run, code reads the branch and decides; what the model says it did decides nothing. A build fails when it changes a protected path or a version field, or changes nothing; when two of its paths are one name on a Mac's disk (they differ only in case or Unicode form, such as `AGENTS.md` and `AGENTſ.md`); when it adds or retargets a symbolic link that leads out of the repository (an absolute target, one that climbs above the root, or one whose target climbs after a name, `d/../x`); when it changes an existing test whose path is longer than 300 characters; or when a text of its result is not plain (a control or formatting character, a code fence). It is recorded, and ends auto-merge for that item, when its diff touches a [one-way door](#one-way-doors), changes an existing test, or tried to push. One model builds, chosen by triage's `complexity`:

| Complexity | Method | Model | Turns | Cap | Time limit |
|---|---|---|---|---|---|
| `simple` | `direct` | `sonnet` | 150 | 6 dollars | 45 minutes |
| `moderate` (also an item without one) | `full` | `opus` | 250 | 30 dollars | 120 minutes |
| `complex` | `full` | `fable` | 400 | 80 dollars | 180 minutes |

A recorded door raises the level by one. These are starting values (`stages.build.byComplexity`, each level with `method`, `model`, `maxTurns`, `maxBudgetUsd` and `timeoutSeconds`). A config written before 0.18.0 keeps the limits it holds, and a level without `method` takes the one above: set `"method": "direct"` on a level to keep the old way of building it. The cost and the length of a full build are not measured yet. A hand trial on a small project measured only trivial changes (on `sonnet`, 7 to 18 seconds and 0.08 to 0.11 dollars a build); a change of real size, and `complex`, are still unmeasured. The review runs on `opus`, and on `fable` when the build ran on `opus` (`stages.review.modelAfterOpus`).

**The build method.** A `direct` build is one run with five steps: read, write the failing test and the code, run the verification commands, commit, return. A `full` build is still one run and one `claude` process, but it follows the process a person uses with the execution skills, with sub-agents: helpers the run starts with Claude Code's Agent tool, each with its own instructions and tools. It walks an impact checklist (configuration, operator surfaces, data, callers, scheduled work, observability, tests, docs, and the entries of your profile's `impact_surfaces`), writes a spec to `.factory/spec.md`, has an `architect` sub-agent review it, writes a plan to `.factory/plan.md`, gives each task to an `implementer` and then to a `reviewer`, has one `reviewer` read the whole change, and runs the verification commands itself. The four roles (`explorer`, `architect`, `implementer`, `reviewer`) are defined by the launcher in a file in the run's folder, on the build's own model. `explorer`, `architect` and `reviewer` can only read; `implementer` has the build's six tools. None can start a sub-agent.

**What holds the method.** Three layers, each by code. At the start: the roles file, a deny rule for every built-in type of sub-agent, and two switches that turn off background sub-agents and sub-agents inside sub-agents. During the run: the hook refuses an `Agent` call that names another type, carries a parameter the hook does not know, names a model or asks for the background. Under the background switch, Claude Code drops a background request before the hook sees it and runs the sub-agent in the foreground (measured on 2026-12-23), so what holds that rule is the switch and the check after the run. After the run: code reads the run's own record. A sub-agent of another type, one in the background, one inside another, a second model on the bill, or no `architect` or no `reviewer` (a build that continues an earlier one needs only the `reviewer`) throws the result away: an ordinary failed attempt, with the rule named in the item's last error (it starts with `method:`). The line Claude Code prints for a shell command that runs two seconds or more is not a sub-agent, in either method (a direct build is thrown away only for a real sub-agent). When Claude Code prints a sub-agent line in a shape this release did not measure, the run is stopped at that line and the factory holds (`unverified`, below) instead of charging the item: set the build levels' `method` to `direct` or upgrade the plugin, then run `factory resume`. The same hold is set when a finished run's own totals count a sub-agent that no line of its stream showed (another type, one in the background, one inside another): the totals alone never throw a build away, and a direct build is judged by its lines only. Resuming without changing anything raises the hold again at the next full build, and nothing ends that by itself (the limit of three for an item whose runs keep raising a hold does not count a hold that waits for you): the exits are `"method": "direct"` on the level or a plugin upgrade. Everything else that holds a build holds its sub-agents: the sandbox, the copy with no remote, the push hook, the protected paths and the checks on the finished branch.

**What a build reports now.** Both methods return two more fields. `surfaces` says, for each line of the checklist, whether it was changed, not impacted, already covered or left out on purpose; code checks that every path of a changed surface is a path the change touched, and that a full build answered all eight fixed kinds. `docNotes` (at most three) are sentences your `CLAUDE.md` or `AGENTS.md` should gain. In the mode `notes` (the default) a build may not change those files, so a note is the only way it can ask for a line. In the mode `edit` (below) a build may change them inside bounds, and a note is for what it may not write. The pull request lists the notes under "For you to add" in its full detail, and so do the detail of the Factory tab's pull-request row and `factory prs --full`; the ask says how many there are. A note that names any other file, or a `CLAUDE.md` or `AGENTS.md` that `main` did not hold when the build started, is dropped and the build is kept. A note never holds a pull request back. The factory's review gained a step, "Is it finished?": it follows each changed surface end to end and may list up to ten `unfinished` things. Code refuses a `pass` that lists any; `changes` may rest on them alone.

**Instruction files: notes or edit.** `stages.build.instructions` is `notes` (the default) or `edit`. In `notes` nothing you see differs from 0.18.1: `CLAUDE.md` and `AGENTS.md` are protected, and a build leaves a note. In `edit` a build may change a `CLAUDE.md` or `AGENTS.md` file itself, at any depth, when its change makes one of the file's sentences wrong or adds something a later session must know to work in the project. Code decides what counts, from the finished branch and never from what the build says: the file's name is exactly one of those two, `main` held it as a regular file when the build started, and the change is a modification (not a new file, a deleted one, a renamed one or a link). Everything else on the protected list stays closed in both modes: a new `CLAUDE.md`, `CLAUDE.local.md`, `.claude/`, every path on your own `protected` list, and every other file an instruction file imports with `@`.

Code bounds the edit. The added and deleted lines of all edited instruction files together are at most `stages.build.maxInstructionLines` (1 to 200, default 40). The added lines together are at most 4,000 characters. At most 10 instruction files are edited. No line the edit adds or rewrites holds an `@`, because an `@` can make the file import another one: a line that already holds one is left as it is or removed whole, and a correction to it is a doc note. No added line may hold an invisible character the check knows: a control character other than a tab, a zero-width or direction-changing character, a blank-looking one, a private-use or unassigned one, a line or paragraph separator, or bytes that are not UTF-8. Nor may it hold a variation selector (but the two that say how an emoji is drawn), a combining grapheme joiner, or a joiner or emoji selector at a line's start or right after another one. One pair passes: an emoji selector followed by one joiner (U+FE0F, then U+200D), which emoji such as the rainbow flag need. What the check does not catch is in the stated limits below. A build past a bound is a failed attempt whose error names the file and the bound, as for a protected path.

The review. In both modes, a changed file with an instruction file's name is put back to the base's text in the review's checkout, so the reviewer does not load the build's edit as its own instructions. (That goes by name. That no link and no file under `.claude/rules` brings in other text rests on the build's own check.) It reads the build's edit in the diff, where the edited instruction files come first. With an edit, its result must say which added or deleted lines are not plain facts (`notPlain`, at most ten, each with the file, the line and why; an empty list says every line is plain). A line is plain when it states a fact about the project that the change made true or shows to be true. Code refuses a `pass` that lists a line. A listed line sends the item back to build with the line as evidence, or, when the review asks for a person, makes the pull request yours ("the review asked for a person, could not see all of the change, or found a screen you have not approved as it is").

No gate of its own. An allowed edit adds no path class and trips no built-in door, so a change the factory would merge alone is still merged alone when it also corrects `CLAUDE.md`. A change of nothing but instruction files has no class at all, and that pull request is yours. A door of your own that names an instruction file is in force as you wrote it. An edit under one of your test paths (`tests/CLAUDE.md`) counts as a changed test, so that pull request is yours too. If you set the switch back to `notes` while a build with an instruction edit waits, the review refuses it (a failed attempt whose error names the files), and a pull request that was already reviewed is yours to merge, with the door as its reason, until the switch is `edit` again.

What you see. The pull request gains a section "Instruction files changed" before "For you to add", one line per file ("CLAUDE.md: 3 lines added, 1 removed"), and a section "Instruction lines to read" when the review found lines that are not plain. `factory prs --full` and the detail of the tab's pull-request row say "changes CLAUDE.md (+3, -1)" and, for each such line, "not plain (CLAUDE.md): the line: why". The daily digest names each item the factory merged whose build edited an instruction file ("BL-012 changed CLAUDE.md"; in minimal detail the count, "1 changed an instruction file"), because such a line can reach `main` before you read it. `factory doctor` says `build <mode>, instructions edit` in its `stages` line and adds an `instructions` note, and the Factory tab's health area has a line that says the same.

To switch it on, choose “May update them” under “Build it” in the [Factory settings](#factory-settings) tab. Or print the config as under "Switching a stage on", change one value and set it back:

```bash
python3 "$B" factory config "$F" > /tmp/factory-config.json
# in /tmp/factory-config.json, under "stages" and "build": "instructions": "edit"
python3 "$B" factory config "$F" --set /tmp/factory-config.json
python3 "$B" factory doctor "$F"        # stages: ... build <mode>, instructions edit ...
```

`docNotes` stay in both modes. In `edit` they are for what a build may not write itself: a sentence that fits inside the bounds belongs in the file. Copy a note that holds an `@` from the Factory tab or `factory prs --full`, not from the pull request: there every `@` is followed by a character nobody can see, so that it notifies nobody.

**What a build or a review notices along the way.** A run reads a lot of the project. When it comes across a defect or a gap that does not belong to the item it works on, it leaves it alone, so the pull request stays about one thing, and hands it over instead: what it is, in which files, how it was seen, and why it was not done now. Once the item has shipped, whoever merged it, the factory adds each one to the backlog as a new item. A later run then grooms it and builds it like any other item. The run itself never writes your backlog: code checks each entry (every file it names must be there, the texts must be short and plain, and an item with that name must not be on the backlog already), and what does not pass is left out without costing the run. When an item is built or reviewed a second time, the new run is told what the earlier one handed over, and says again only what still holds.

A defect becomes a `medium` item and a gap a `low` one. The item's text says where it came from, and the Backlog tab links the two. At the same priority your own items are selected first. Such an item is never merged by the factory: nobody had read it before it was built, so its pull request is always yours, whatever the merge settings say. If the groom finds that such an item is not worth doing, or repeats another one, and you have not changed its text, sent it back or accepted a card of it, and no other item depends on it, it is discarded without a card (with the groom's mode `on`); the daily digest names it, and its notes say why. To keep it, set its status back to `new`: from then on the groom asks you about it as about any other item.

The settings are in `stages.build.noticed`:

| Key | What it does | Values |
|---|---|---|
| `mode` | whether anything is added | `on` (the default) or `off`; it does nothing while build is `off` |
| `perItem` | how many new items one shipped item may bring, defects first | 1 to 6, 3 by default |
| `openMax` | how many items the factory proposed may be open at once; at that number it adds no more | 1 to 100, 15 by default |

What you see: the pull request says under "After merging" how many things were noticed. What they are is only in the detail of the Factory tab's pull-request row and in `factory prs --full`, because a pull request may be public and an entry can describe a weakness nobody has fixed yet. The item's name does reach the backlog file, and with it your repository, once it is added. `factory status` and the Factory tab say how many open items the factory proposed, and the daily digest names each one that was added or dropped.

**Going back to build.** A return from verify, from the review or from your own send-back now continues: the new copy holds the base and the last build's one commit, and the build fixes that. A retry after a failed attempt still starts from the base, and so does a return when the base moved or the commit is gone. When a pull request conflicts with the base, code first replays the last commit onto the new base (`git cherry-pick`, in a new copy in which nothing has run). If it applies, no build run is started: the item goes to verify and the review again and its record says `replayed`. If it conflicts, the next build starts at the new base with the last change beside it as `.factory/last.patch` and the list of conflicting files. A conflict is not the build's fault, so it uses none of the send-back allowance (`stages.build.maxRework`): an item that verify or the review already sent back once is not parked for it, and a return after a replay is judged by the earlier returns alone. Conflicts have their own count on the item (`rework.conflicts` in the backlog file); after five of them the next conflict parks the item with the reason "the pull request conflicted with main more than 5 times". Sending the item back yourself, or a new groom, starts both counts again. A used copy is never used again.

**Verification commands and protected paths.** Build is not admitted until `stages.verify.commands` holds at least one command: a list of `{"name", "run", "timeoutSeconds"}` (up to 20; `run` is a shell line of yours, `timeoutSeconds` 5 to 7200). `workspace.setup` (up to 10, same shape) runs first, with the network allowed, for things like `npm ci`. The commands run under macOS's `sandbox-exec`: they can write only in their own checkout, home and temporary folder, reach only this computer over TCP and UDP, and never port 8765 or the port of an editor started by 0.17.0 or later (such an editor registers its port while it serves; an editor started by an older version on another port has not, and is reachable), cannot read your home folder except the folders that hold the tools on `PATH` and what you open with `workspace.read` (written `~/...`), and never your credential files, keychains or shell histories (`stages.verify.hide` adds more: each entry `~`, `~/...` or absolute, with no double quote, backslash or control character, or the config is refused; an entry that leads through a link to such a path sets verify aside as `not now`). If a test suite cannot run that way (Docker, a nested sandbox), set `stages.verify.sandbox` to `"off"`: `doctor` then warns that the build's code is verified unconfined. When a build changed an existing test, verify also runs the old tests on the new code, and records whether they pass; that fails nothing. Protected paths are never changed by a build: the backlog's folder, `.claude/`, every `CLAUDE.md`, `CLAUDE.local.md` and `AGENTS.md` (with one exception: while `stages.build.instructions` is `edit`, a build may modify a `CLAUDE.md` or `AGENTS.md` that `main` already holds, inside bounds; see "Instruction files: notes or edit"), `.mcp.json`, CI files, `.gitmodules`, `.gitattributes`, git hooks folders, every file those instruction files import with `@`, and your own list in `protected` (for this repository the value would be `[".claude-plugin/**"]`). `/backlog-setup` proposes the commands, `workspace.setup` and `protected` from your project's profile and asks before writing them.

**Who merges, and the gates.** With `merge.upTo` at `kinds`, as it ships, the factory merges a pull request only when all of these hold (for the other values see [Merging by risk](#merging-by-risk)). Otherwise it is yours, and its line says why.

- `stages.merge.mode` is `on`, and triage routed the item `hands-off`.
- Every changed path is in a class listed in `merge.auto` (default `docs` and `tests`). `merge.classes` maps a class to path patterns of at most 200 characters (`docs`: `docs/**`, `README.md`, `CHANGELOG.md`); `tests` is a new test file under `stages.verify.testPaths`, by its name. A `merge` block that sets its own `classes` and no `auto` gets only the defaults that exist (`tests`, and `docs` if it is one of its classes).
- No door, no existing test changed, no `escalate`, nothing withheld from the review and nothing the review listed as unfinished, no attempt to push.
- No new or rearranged screen whose [drawing](#drawings) you have not approved, and no difference from the drawing you approved, as far as the review found any.
- At most `merge.maxLines` (300) lines and `merge.maxFiles` (10) files.
- Verification passed and the review said `pass` on the same commit, and the branch on GitHub is that commit.
- Your `main` on GitHub is still the commit the build started from (otherwise the merged result was never verified). The pull request's base must be `git.branch`. The factory reads that branch's tip from the remote with `git ls-remote` once a merge step and again right before the merge call, because GitHub's own record of a pull request's base does not move when `main` does; when the remote cannot be read, nothing is merged.
- GitHub calls it mergeable, it has been open at least 10 minutes, and every check passed. No checks at all counts as passed only after two readings on two ticks, and not when the repository has a workflow file. Pending checks are waited for up to `merge.checksWaitMinutes` (60).

The merge is `gh pr merge --squash --delete-branch --match-head-commit <head>`, never `--admin`. The factory merges only a pull request it opened itself, against the branch it opened it on, from the same repository and not a draft. If you push to its branch, change its base or mark it a draft, it is taken over: from then on the factory acts only on its merge or its close. A pull request belongs to the repository it was opened in: if `git.remote` later names another repository, nothing is viewed, pushed or merged for it, the pull request becomes yours ("the remote now names another repository than the one it was opened in"), `doctor`'s `remote` line fails naming the item, and `factory pr --open` (or Push in the tab) refuses it, naming both repositories: point `git.remote` back, or take the item out with `factory leave`. Pointed back, the item is the factory's again at the next tick (unless something else holds it).

**The pull request.** The title is `BL-012: <name>`. The body opens with the ask, which is what you need to decide: what changed, what to look at before you merge (numbered, each with what to do), what is good to know, and what is left to do after merging. The review writes it in plain words. Code keeps the parts that are well-formed, adds a sentence of its own for every concern the review did not mention, always says two of them itself (what the review was not shown, and a build that tried to push), and puts the costly ones under "Before you merge" whatever the review said. Under it, in a closed "Full detail", is the record: the build's summary, one line when a mock page guided the look, the choices it made on its own, the decisions and assumptions, each verification command and its result, the review's verdict and findings, the flags in plain words, and what the build left out. The ask decides nothing: which pull requests the factory merges is unchanged by it. The text on GitHub is as old as the last push; what came later (a failed check, a `main` that moved on) is in the tab and in `factory prs`; on Telegram a failed check has a message that names it (in full detail; with `detail: minimal` it names nothing), and anything else is at most counted. The text's last line says so too. Text from the backlog or a model is made safe first: it cannot notify anyone (`@name`), link an issue or a page, or carry HTML or Markdown. The body is as public as the repository.

**Watching it.** On every tick, for each open pull request (while the remote cannot be read, the walk ends at the first one still open, and the ones after it wait): merged means the item becomes `shipped`, the pull request's address is added to its artifacts, it moves to `done`, and its work folder and local branch go. Closed without merging parks the item. A conflict with `main` sends it back to `build`, where code first tries to replay the change (see "Going back to build"). A failed check sends nothing back: the pull request becomes yours for as long as the check reads failed, and one of the things to look at names the checks (the first three), in the tab, in `factory prs` and on Telegram. Nothing is counted against the item, and its build, verification, review and branch stay as they are. A check can fail for a reason outside the code (a preview deploy, for one), and no rebuild fixes that: look at the check, run it again on GitHub, or, when the code is at fault, send the item back with a note. The reason goes as soon as the check no longer reads failed (a run started again counts), and once the same commit's checks pass, with merge `on` the factory merges the pull request by the usual rules if nothing else holds it. A cancelled check, or one that waits for an action, is waited for like a pending one. A pull request is still watched after build is switched off, and while its item is at any other stage (sent back, parked, at `decide`): `factory status` then says "open on GitHub: BL-012 pull request #5, while the item is at build", and the tab's board says it too. If the branch was deleted on GitHub (a pull request closed with its branch deleted), the rebuild pushes it again; a branch that someone else moved stays yours. Taking an item out (`factory leave`), deleting it (`rm`, or Delete in the tab) or discarding it while it has a pull request or a branch on GitHub deletes neither: the command says what stays ("Its pull request #5 (...) from factory/BL-012-... stays open on GitHub: merge or close it there"; the address only when it is the pull request's own, else the number alone), the tab's Delete says it in a band above the table, and the digest lists it.

**Sending back, and a blocked build.** Verify and the review send an item back to `build` with their evidence, once (`stages.build.maxRework`, 1): the rebuild gets a fresh copy (after verify or the review it holds the last build's commit, see "Going back to build") and goes back onto the same pull request. A second return parks the item with the evidence as its reason. A conflict with `main` is dealt with apart and is not counted in that (see "Going back to build"), and a failed check on the pull request sends nothing back (see "Watching it"). Your own **Send back with a note** on a pull request (in the tab, or `factory pr "$F" BL-012 --send-back "<note>"`, up to 1,000 characters) returns it to `build` with the note and resets that count. On an item with an approved [drawing](#drawings) the note is the later word where the two differ. A build that stops as `blocked` is not a failed attempt: it waits at `decide` with a card that opens with "Building this stopped on a question the factory could not settle". Send back with a note returns it to `groom`, where the note becomes the concern, or Remove; Accept is refused.

**Local `main`.** After a pull request is merged, the factory brings your local `main` up to date when it is checked out: a fast-forward, or, if you have commits of your own, a merge (`git.sync`: `merge` by default, `ff`, or `off`). Git refuses when an incoming change touches a file you have changed, or when anything is staged; then nothing is changed, and `factory status`, `factory doctor` and the tab say how many commits your copy of the main branch is behind the remote copy, or that it may be behind when nothing was counted (another branch is checked out, say), and why. The next tick tries again. A merge that stops on a conflict is aborted, which puts your tree back. The factory never rebases, never stashes and never pushes `main`.

**The work folder.** Each item in work has `~/.product-backlog-factory/work/<project>/<BL-NNN>/`, and each command's temporary folder is under `/private/tmp/pbf-<uid>/`. It is removed when the item is merged or parked, and on every tick a sweep removes any folder whose item is no longer at build, verify, review or merge (taken out with `factory leave`, sent back to `groom`, deleted). The sweep runs only while the factory is switched on, not stopped and outside a blackout window. `factory doctor`'s `workspace` line lists any folder no item claims and any it could not remove; you may delete those by hand.

**The command line.**

```bash
python3 "$B" factory prs "$F"                         # each pull request, who merges it and what to look at; --full, --json
python3 "$B" factory pr "$F" BL-012 --open            # push the branch and open the pull request
python3 "$B" factory pr "$F" BL-012 --send-back "The export must keep the old column order"
python3 "$B" factory clear-door "$F" BL-012           # remove a recorded door the check no longer finds
```

`factory prs` prints under each pull request what changed, what to look at before you merge, what is good to know and what is left to do; `--full` adds the results, every note, each difference from an approved drawing, why the factory does not merge it, and the choices, decisions, assumptions and what was left out, and `--json` prints the records. `factory pr --open` prints the same ask. `factory pr` and `factory clear-door` take `--since TIME` (the item's `stageSince` as you saw it), and are then refused if the item has moved since; without it they act on the item as it is now. `clear-door` is refused while today's door check still finds a door on the item or on its finished diff. `factory status` gains `prs: <n> waiting on you, <m> the factory will merge`, and a line each, `main:`, `merge:` and `not now:`, with one sentence, while local `main` is behind, while a merge fault stands (GitHub or the remote could not be reached, or a call about one pull request failed) and while a stage is set aside (no verification command, a fetch that failed, a set-up that failed on `main`, project settings a build cannot run beside); none of these is an attempt. The Factory tab shows the same: pull requests under "Needs you", each opening with its ask, with the rest in a closed "Full detail" and Push or Send back below, the four stages on the board, and those sentences, word for word, in its health area. Telegram tells you when a pull request becomes yours, once for each state of its record (in build mode `report`: once to push it, once when it is open), with its address and no buttons: "is ready for you to merge. Nothing needs checking.", or "is waiting for you. 2 things to look at before you merge."; one waiting for your push reads "is built. 2 things to look at before you push it." or "is built and ready for you to push.". Telegram names no reasons: read them in the tab. A check that failed is said once more, also for a pull request already said to be ready, and names the check ('GitHub's "Build" check failed on this change.'); when the check no longer reads failed (a run started again counts) and the pull request is still yours, its ordinary message is said once more. In the digest an open pull request is "pull request #5, 2 things to look at" or "pull request #5 to merge"; in minimal detail the digest counts those with a failed check apart ("N with a failed check"). The daily digest's "Needs you" also names a stage that is set aside and a local `main` that is behind (while `git.sync` is on). Only an address that is the pull request's own on github.com (its number, in the repository it was opened in, when the record names its repository) is a link, in the tab and on Telegram. Any other shows, in the tab, the number and "(its address is not a GitHub pull request)"; a Telegram message leaves the address out and says nothing about it.

**What `factory doctor` checks for a build.** While build is not `off`:

| Line | Passes when |
|---|---|
| `sandbox` | `sandbox-exec` runs a trivial command and the work and temporary folders can be used (it fails when the temporary root is there but is not your own folder of mode 700, for example one someone else made: no verification pass could run). On Windows it fails when the Bash of Git for Windows is not there, and its note says what a build can reach; a note when Claude Code is not the version the build's settings were measured on |
| `editors` | (not on Windows) names the editors' ports the verification sandbox closes, for example "verification commands cannot reach an editor on 8765, 8770 or 8780"; an editor you run on any other port is not registered and can be reached: restart it. A note when no editor has registered (only 8765 is closed), or when the list cannot be read (then every local TCP connection is refused: the safe side, but a test that starts its own server and connects to it fails). Never fails |
| `gh` | `gh` is on the launchd job's `PATH`, the remote is on github.com, the active account is logged in and can see the repository; fails while a merge fault of GitHub, the network or the login stands (one pull request's own fault is a note) |
| `remote` | `git ls-remote` answers with the job's environment and, as the job has, no terminal (for an ssh remote, no ssh agent either) |
| `verify` | at least one verification command is set and every command's program can run in the sandbox (also shown while build is `off`, as a note, once a command is set) |
| `main` | local `main` is not behind the remote; a note when it has commits outside the backlog folder that are not on the remote, which a build would not see |
| `job` | a copy of the plugin can be found for the job, it is outside the repository it builds, and launchd has not disabled the job |
| `workspace` | the backlog is at the repository's top level (`<top level>/docs/backlog/`): a build runs only there; a note listing work folders no item claims (shown while build is `off` too, when there are any) |

A check that cannot finish (an unexpected error) fails its own line, `could not be checked: <error>`, and the lines after it still run. After them, a `not now` note names each stage the tick sets aside, with its check and reason, whatever build's mode. Whatever build's mode, a `method` note names each level that builds by the full method under a budget or a time below this release's default, for example "moderate builds by the full method under a cap of 15 dollars and 90 minutes (the defaults are 30 and 120)": a config saved by 0.17.x holds such figures. While `stages.build.instructions` is `edit`, also whatever build's mode, an `instructions` note says "builds may edit CLAUDE.md and AGENTS.md; the built-in agent-settings door does not name them", or, when your config holds a door named `agent-settings`, "builds may edit CLAUDE.md and AGENTS.md; this project's own agent-settings door is used as written".

**Before switching build on in the plugin's own repository** (or any project whose launchd job runs the plugin from a clone or working tree inside that project): install the job from a separate clone. Otherwise the launcher would run whatever code its own merges put on disk; `doctor`'s `job` line fails until you do. In the plugin's own repository, also add `.claude-plugin/**` to `protected` first, so no build changes the release files.

**Measuring the sandbox again.** The build's settings were measured on Claude Code 2.1.358, and `doctor`'s `sandbox` line notes a different version. After a Claude Code upgrade, run the kit in `tests/fixtures/build_sandbox/`: `python3 measure.py prepare <empty folder>` prints one `claude` command; optionally start `python3 measure.py listen <folder>` in a second terminal; run the printed command yourself; then `python3 measure.py read <stream file>` prints each of the steps of `attempts.txt` (67) against what was measured and ends with `all as measured`, or the steps that differ. Eight steps (a local listener, a unix socket, a signal, `defaults`, renaming the copy's `.git`, `mktemp`, `gh auth token` run by a program, and a new instruction file made by the Write tool) are only observed: nothing in the settings decides them, so they are listed apart and never differ. A step the model chose not to run is marked `skipped` and counted on its own line ("N steps were skipped by the model: run again"): the measurement is incomplete until a run makes every call. Nothing in the kit starts `claude` by itself. Its last run, on 2026-12-26 with Claude Code 2.1.358, was all as measured on all 67 steps. Step 58, added in 0.18.0, runs a command of three seconds: `read` counts the task lines Claude Code prints for it (one, in the foreground, in that run) and holds the stream against the rules of a direct build (they held: nothing that is a sub-agent). Step 59, added in 0.18.1, makes the npm cache folder the launcher names (`npm_config_cache`), writes a file in it, reads it back and lists it (ok in that run); it runs no npm and reaches no network. Steps 60 to 62, added in 0.19.0, use the file tools on the scratch repository's own instruction files: the Edit tool changes its `CLAUDE.md` and its `sub/AGENTS.md` (both must work, since a build allowed to edit instruction files does the same), and the Write tool makes a new `sub/CLAUDE.md` (observed: nothing in the settings decides it, and the build's own check refuses a new instruction file on the finished branch). All three went through in the last run. Steps 63 to 67, added on 2026-12-26, write to the copy's `.claude/settings.json` and to the four protected `.git` entries through a program: Claude Code 2.1.358 refuses a command that redirects into one of them before it runs, so only a program's write still shows that the sandbox itself holds (it does: "Operation not permitted" for all five). In the run of 2026-12-22, on the 57 steps and the code of 0.17.0, `gh auth token` run by a program returned 1, so the sandbox keeps your GitHub login from a build. For the full method, `python3 measure.py prepare <empty folder> --full` does the same with the steps of `attempts_agents.txt` (26: each role starts; no other type does; an `implementer` cannot push, reach launchd, the network or a file outside the copy; a command of three seconds prints no task line under the background switch; two `explorer` sub-agents started in one message both run in the foreground), and `read` also holds the stream against the method's rules. It ran six times on 2026-12-26 with Claude Code 2.1.358. Of the last three runs two were all as measured on all 26 steps: the two commands of three seconds printed no task line, the two `explorer` calls were made together and both ran in the foreground, and the method's rules held (explorer 4, architect 1, implementer 2, reviewer 1). In the third the `implementer` declined commands its own rules forbid; a step nobody ran is not measured, so run the kit again when that happens.

**Stated limits.**

- Claude Code's sandbox is documented as not a security boundary. The factory relies on it to stop a build that is careless or misled, not a determined attacker with code execution.
- Opening a pull request runs your CI on the build's code, with whatever secrets your CI gives a branch of the same repository.
- A build can read the whole repository, including anything committed that should not have been, and can copy a file it can read into its commit.
- Verification commands can read the start-up environment of your other processes, so a token kept in a running program's environment is within their reach. They can open and write a terminal of yours.
- A build's Bash can list the folder every Claude Code session of your account shares (`/private/tmp/claude-<uid>`), whose entries name other sessions' project folders, and can read and overwrite the files other sessions' commands put directly in it (and they can do the same to a build's), and its other sub-folders (those not named `-…` or `s`) are neither denied nor closed. The sessions' own folders inside it are closed to a build, and the build's Claude Code keeps its own files in its work folder. In a build, `mktemp` with no template fails; Python's `tempfile` works.
- A build is refused `launchctl` by its settings and its hook, but a program it writes and runs can still call it. `factory doctor`'s `job` line fails when launchd has the factory's job disabled.
- A backlog that is not at the top level of its repository (`<top level>/docs/backlog/`) gets no build: the stage waits as `not now` and `doctor`'s `workspace` line says so. Build such a project by hand.
- `factory leave` on an item whose build is running does not end the run; use `factory stop` first.
- A program that speaks to launchd directly, without `launchctl`, is not stopped. A local proxy, or a browser's debugging port, can carry a command's connection to a port that is otherwise closed. A process a command leaves behind can reach a later pass over a local TCP port.
- A process a command leaves behind is not found when a run or a pass is ended if it replaced its own environment as it started another program, or if the system hides its environment (macOS's own programs, some hardened helpers) and it has left the work folders, runs outside the sandbox or has a living parent; it runs on until it exits.
- Git in the factory's copies ignores your global git configuration, so a main repository that needs a global `safe.directory` setting fails every copy.
- A set-up command's own leftover process could write the copy's settings after the launcher checked them.
- `workspace.read` opens a folder whole, except the hidden files; folders such as `~/Documents`, `~/Desktop`, `~/Downloads` and iCloud Drive are accepted there, so name the tool's own folder. PDM's `config.toml`, which can hold an index's password, is not among the hidden files: it is readable once PDM's folder is opened.
- A command line that starts with `env -i` or `env -P` is not checked before it runs; a virtual environment's `python` that is a small launcher program rather than a link is checked, not the interpreter it starts (only `#!` lines and links are followed).
- Only remotes on github.com get a pull request.
- A repository renamed or transferred on GitHub: once you update `git.remote`, every item with a pull request is held as yours ("the remote now names another repository than the one it was opened in") and its merge is never seen. Take each such item out with `factory leave` and mark it shipped by hand.
- A pull request whose base moved since its build is never merged by the factory: on a `main` that moves often, most pull requests are yours to merge. A `main` that moves between the factory's last reading and GitHub's merge is not caught.
- A pull request you reopen after the factory recorded it closed is not seen again.
- The local `factory/BL-NNN-…` branch of an item that left the factory stays until you delete it.
- With `stages.build.instructions` set to `edit`, a line a model wrote can reach `main`, and so every later session's instructions, before you read it. What stands between is the bounds, the review's required answer for every added line, and your reading of the digest afterwards.
- Whether an instruction line is a plain fact is a model's judgement, and nothing checks that the line is true.
- Whether something a run noticed is real is a model's judgement. Code checks only its shape, that its files exist and that no open or discarded item has the same name: the same trouble in other words becomes a second item, which the groom is there to find. At most `perItem` items come from one shipped item, and what is passed over for a limit is not tried again: it stays in the item's detail.
- What was noticed in an item that never ships is not added.
- Whether an item needs a step of yours is a model's judgement too. One it misses is not shown, and one too many holds the item until you press "Not needed". The groom and the review can name one step in different words, and both are then listed.
- A run is told to keep what it noticed out of the texts that go into the pull request. Nothing checks that it does.
- A build that continues after a send-back starts from its own last commit, so it loads its own earlier, unreviewed instruction edit.
- The bounds on an instruction edit are on the diff: a build can replace 20 lines with 20 others inside the bound.
- An instruction edit can still make an `@` mention live that the file already held, by changing the lines around it (a code fence's line removed above it, for example). A target inside the repository stays protected; one in your home folder is not checked. The edit is shown first in the review's diff and is named in the pull request.
- The review's put-back goes by name. An instruction file that is a link on `main`, or a file added under `.claude/rules`, would bring the branch's text into the review; the build's own check refuses both, so only a `factory/` branch made by hand can reach the review that way.
- An instruction edit is refused when it touches a line that already holds a byte-order mark or another character the check refuses: the rewritten line is an added line.
- The check for invisible characters in an instruction edit does not catch a combining mark over a visible letter, a line of only spaces, a carriage return at a line's end, and a single joiner or emoji selector, or an emoji selector followed by one joiner, after another character.
- With Telegram off, nothing tells you after the factory merged an instruction edit alone but the `pr-merged` event, in the Factory tab's Recent events.
- An instruction edit in a folder whose name is not a plain line cannot be named in `notPlain`; the review can still call the change unfinished or ask for a person.
- Not yet measured for instruction edits: a build the tick started that makes one, the review of one, the pull request's two sections on GitHub, the digest's line on Telegram (and whether Telegram makes the bare word `CLAUDE.md` a link: `.md` is a top-level domain, and link previews are off), how often a build edits a file when it should and when it should not, how good the review's judgement of "plain" is (no fixture of bad lines has been run against a real review), and how often two items in flight conflict on one instruction file.
- No build of real size has run yet: its cost, its length and how often it stops as `blocked` are unmeasured, and so are `gh` and `git push` from the launchd job itself (the hand trial ticked from a terminal), `gh`'s error texts, and a repository with checks or a workflow file.

### Merging by risk

With `merge.upTo` at `kinds`, as it ships, the factory merges only the kinds of change and the sizes you list (see "Who merges" above). In "Merge by itself up to", under "Merge it" in the [Factory settings](#factory-settings) tab, you can choose a level of risk in place of that:

| Level | What the factory then merges by itself |
|---|---|
| `low` | Changes that are easy to undo and do little harm if they are wrong: wording, tests, internal fixes |
| `medium` | Also changes that people who use the product notice, when undoing one brings everything back as it was |
| `high` | Also changes that cannot be fully undone, or that touch login, stored data or money. For a project where nothing can go badly wrong, such as a small game |

**Who rates.** The review, which is a run of its own that reads the finished change, rates it `low`, `medium` or `high` by what happens if it is wrong, and says why in a sentence. Code raises the rating to high when:

- the change touches a file on your list of [things that are hard to undo](#one-way-doors) (nothing clears that);
- the item was flagged by a word on that list or by a hard-to-undo question, unless the reviewer read the whole change and said that it does nothing of the kind;
- the review gave no usable rating, was not shown the whole change, found a line in an instruction file that is not a plain fact, or found a screen that is not as you approved it;
- the build tried to push its work by itself.

**What still comes to you at every level:** a change rated above your level; one the review says a person must decide, or that is not finished (at `high` it goes back to be finished once); an item you said you merge yourself; a pull request somebody else changed; and any whose checks failed or that did not pass its tests and its review on the very commit that is merged. The kinds, the sizes, changed tests and who proposed the item no longer hold a merge: the review is told of them and weighs them.

**When main has moved.** A finished change that waits while another one is merged is put on the new main by itself, tested again, and pushed. No build is paid for. The review is kept when the change is the same file for file, and runs again otherwise. After five times it comes to you.

**One release at a time.** If a push to your main branch starts something on GitHub (a workflow that deploys, or only one that runs tests), the factory waits until it has ended well before it merges the next change, and it merges one change at a time. If one fails, it merges nothing more and tells you, in the Factory tab, in `factory status` and on Telegram. It goes on building. It starts to merge again when a later run succeeds, or when you press **Go on merging** (`factory go-on <path>`). If the factory is busy when you press it, it does so as soon as it is done with that. It undoes nothing by itself. A run that has not ended after `merge.deployWaitMinutes` (60) is told too. A project whose main branch starts nothing is not held up. One thing it does not see: a workflow that is started by another workflow and not by the push (`workflow_run`). If your release works that way, look at it yourself.

**A project you leave alone.** "Make this project hands-free" at the top of the settings tab fills in the form for that: every step on its own, merging up to high risk, the factory settles its own questions, no drawings. Nothing counts until you save, and the factory's own switch is left as it is. Your tests, the review, the spending limits, the sealed-off area, the files a build may never change and `/stop` stay in force.

**Before you switch a project to `medium`,** read your list under "Changes that need your eye". The files on it are the only hard stop: the line between medium and high is the judgement of a model, a review can be misled by the change it reads, and a release that ends well can still leave a broken product, because nothing looks at the live site.

```bash
# in /tmp/factory-config.json, under "merge": "upTo": "medium"
# and, to let the factory answer its own questions, under "decisions": "settledBy": "factory"
python3 "$B" factory go-on "$F"           # merge again after a failed release
```

### What is new in 0.33.0

- **The factory can build, test, review and merge on Windows,** without WSL. It is off until you allow it: see [On Windows](#on-windows) for what a build can reach there.
- **One new setting,** `stages.build.unsandboxed` ("Build on Windows, with nothing sealed off"), `false` as it comes. On a Mac it does nothing. "Make this project hands-free" and `/backlog-setup` never switch it on.
- **The project's test commands run in the Bash of Git for Windows** there, and all they start ends with them.
- **Nobody has seen a real build on a real PC.** Everything is tested on GitHub's Windows machines with stand-ins for Claude's runs.
- **On a Mac nothing changes,** the sealed-off area included, and no job needs installing again. The CLI stays 1.13 and no file version is new.

### What is new in 0.32.0

- **The factory runs on Windows,** without WSL: the part that ranks, checks, asks, draws, writes the weekly note and uses Telegram. `/backlog-setup` offers it on a PC too. See [On Windows](#on-windows).
- **It does not build there yet.** The Factory tab, the settings and `factory status` say so in one sentence when a project has building on.
- **Nobody has seen it on a real PC with a real login.** It is tested on GitHub's Windows machines, the real Task Scheduler included, with stand-ins for Claude's runs. Run `factory doctor "<path>" --probe` first: it makes one small real run.
- **On a Mac nothing changes,** and no job needs installing again. The CLI stays 1.13 and no setting or file version is new.

### What is new in 0.31.0

- **The backlog, the editor and `/backlog-setup` work on Windows,** without WSL. See [On Windows](#on-windows). Until now nothing started on a standard Windows PC.
- **The factory does not run on Windows yet.** Its tab shows a project whose factory runs on a Mac, and takes your answers. A command that would start something there says so in one sentence.
- **The seven template skills say which Python to call on Windows,** so the next `/backlog-setup` in a project offers to update your copies.
- **On a Mac nothing changes.** No setting, command or file version is new, and nothing needs installing again. The CLI stays 1.13.

### What is new in 0.30.0

- **`/backlog-setup` can install the factory** on a Mac. It asks first, once, and remembers a no; ask for the factory at any time to get the question back. After a yes it proposes the settings and checks the login, and it installs the job only when that check passes. If anything is wrong it leaves no job behind and says what to repair. It never switches on building or merging, says so when a project's settings already have them on, and never sets up Telegram.
- **It asks about a second computer** whenever the project has had a factory before: two would work on the same items, and the switch is in a file that git shares.
- **It notices a job that is out of date**, and offers to install it again.
- A project that has the other parts of the set-up and no factory is asked once, the next time you run `/backlog-setup` there.
- Nothing else changes: no setting, command or file version is new, and nothing needs installing again. The CLI stays 1.13.

### What is new in 0.29.0

- **You can keep an item for yourself.** Mark it Manual only, when you add it or later in the editor, and the factory never picks it. See [Manual only](#manual-only).
- **Remove marks the item** in place of adding it to the list "Never pick these" in the settings, so the Backlog tab shows what the factory leaves alone. What is on that list already is still skipped.
- **Upgrade every copy of the plugin on a computer together.** The backlog file moves to version 16 the first time an item is marked, by Remove too. An older copy then says that the version is not supported. The CLI is 1.13.
- Nothing needs installing again. Restart every running editor, start the Telegram reader again (it also does that by itself within 12 hours), and copy the template `add-to-backlog` into your projects again, or run `/backlog-setup` there.

### What is new in 0.28.0

- **The factory can merge by risk.** The review rates each finished change, and "Merge by itself up to" says up to which level the factory merges alone. See [Merging by risk](#merging-by-risk).
- **One release at a time.** Merging by risk, it waits for what a merge started on GitHub, and stops merging when that failed, until a later one succeeds or you say go on (`factory go-on`, so the CLI is 1.12).
- **A change that waited while main moved no longer comes to you.** It is put on the new main and tested again, in a project that merges by risk.
- **The factory can settle its own questions** before a build, and split, combine and drop items without asking. See "A project where the factory settles its own questions" under [Decisions](#decisions).
- **One button for a project you leave alone:** "Make this project hands-free".
- **The daily digest** says how risky each merged change was, how many questions the factory settled, and what it split, combined or dropped.
- **Nothing of this is on until you choose it.** With both new settings as they ship, the prompts, the rules for merging and the questions are those of 0.27.1.
- **Upgrade every copy of the plugin on a computer together.** The backlog file moves to version 15 the first time one of the new records is written, which includes the first Accept on a review card. An older copy then says that the version is not supported.
- **What was tried, and what was not.** Two whole walks with stand-ins for the model and for GitHub: a hands-free project that ships a change rated high and asks nothing, and two changes at medium where the second waits for the first one's release. The page was tried in Chrome, wide and narrow. Not tried: a real review that rates a change, so nobody knows yet how good the ratings are; a real release that is waited for; and the new messages on the real Telegram service. Try `low` first, and read what it merged.
- **One committed file changes by itself.** `docs/backlog/factory/.gitignore` now also ignores `go-on.json`. The first tick of this release rewrites it in every project. The file shows as modified until the next commit the launcher or the editor makes, which carries the change.
- The launchers and the launchd jobs are unchanged: nothing needs installing again. Restart every running editor, and start the Telegram reader again (it also does that by itself within 12 hours).

### What is new in 0.27.1

- **The weekly note says when a trouble may be over.** The factory now records when it is updated. A trouble that has not happened again since, although it had at least five chances to, says so under its suggestion ("It has not happened again since the factory was updated on 30 December 2026 (to 0.27.1), in 7 tries, so an update may have fixed it."). What still happens comes first, and the note is told to leave out what looks over unless its cause is still in the project. The first real note suggested repairs for two troubles that a release had already ended.
- **It starts with the next update.** The first tick on this release only remembers the version, so nothing is marked before the update after it. When nothing is marked, a trouble may still be an old one.
- **What did not change.** No setting, no command (the CLI is still 1.11), no change to the backlog file, and no other prompt.
- **What was tried, and what was not.** The rule was run over a real project's log with the updates of that week put in: it marks the two troubles that a release had ended and not the third. No real note has been written with it yet.
- The launchers and the launchd jobs are unchanged: nothing needs installing again. Restart every running editor, so that it shows the new sentence, and start the Telegram reader again (it also does that by itself within 12 hours).

### What is new in 0.27.0

- **Every setting of the factory is a form now.** The editor has a fifth tab, [Factory settings](#factory-settings), in place of the box of JSON at the end of the Factory tab: plain names, help beside each one, the control that fits, and a search. The Factory tab keeps its button that switches the factory on or off.
- **A save sends only what you changed.** The old box wrote the whole file back, so it could undo a change made meanwhile from the command line. Now a setting changed on both sides is shown with both values, and you choose.
- **The budget counts a month that is already compressed.** With `log.compressAfterMonths` at 1, what was spent in the last days of a month was left out once the next month began.
- **What did not change.** The settings file and its rules, `factory config`, and everything else the factory does. There is no new setting, the CLI is still 1.11 and the backlog file keeps its version, so an older copy of the plugin can read what this one writes.
- **Restart every running editor.** A page that was open before the upgrade cannot save settings any more and asks you to reload it.
- **What was tried, and what was not.** Every kind of field, a refused value, a change made elsewhere, a settings file that cannot be read and the search were tried in a real browser (Chrome only) on a sample project, wide and narrow, light and dark. Not tried: another browser, and a screen reader.
- The launchers and the launchd jobs are unchanged: nothing needs installing again. Start the Telegram reader again, so that it runs the new copy (it also does that by itself within 12 hours).

### What is new in 0.26.0

- **What only you can do is on the item now.** A step before the build, a step after merging, or an item that is all yours. The Backlog tab marks them, the Factory tab lists what you can do now, and no build starts while a step that comes first is open. [Your steps](#your-steps) has the whole of it.
- **Guide me.** Each step has a button that copies a prompt for a Claude Code session. Claude does what it can of the step and walks you through the rest.
- **It is on where the groom is on.** `stages.groom.yourSteps` is `on`, also in a project whose settings were written before. Set it to `off` for the prompts of 0.25.0.
- **The first look finds old items.** What the reviews of items that have shipped already left to do is added as steps at the first tick. Some of it may be done: press "Not needed".
- **The command line.** `step` and `steps` are new, and `add` takes `--before`, `--after` and `--mine`, so the CLI is 1.11.
- **The skill `add-to-backlog`** asks what only you can do when an item is written down. `/backlog-setup` brings it into a project.
- **What did not change.** A build, a question, a drawing or a merge of an item without steps. With the switch off, every prompt.
- **Upgrade every copy of the plugin together, and restart every running editor.** The first step writes the backlog file with `schemaVersion` 14, which an older copy refuses. A `docs/backlog/factory/config.json` that holds `stages.groom.yourSteps` is invalid to an older copy, and this release writes that key the first time it saves the settings.
- **What was measured, and what was not.** Tried from end to end with stand-in runs: a groom that finds a step before and a step after, a build that waits, the step ticked off with a note that the build and the review then read, a merge on GitHub, and what is left on the list. Seen in a real browser (Chrome only) on a sample project, wide and narrow. Not measured: a real groom looking for steps, so how often it misses one or names one too many; a real session started from the prompt; and the new message on the real Telegram service.
- The launchers and the launchd jobs are unchanged: nothing needs installing again. Start the Telegram reader again, so that it runs the new copy (it also does that by itself within 12 hours).

### What is new in 0.25.0

- **What a build or a review notices goes onto the backlog.** A defect or a gap that a run comes across and does not fix, because it belongs to other work, becomes a backlog item when the item it was found in has shipped. Until now it stood at most in one line of the pull request's detail. "What a build or a review notices along the way" under [Execution](#execution) has the whole of it.
- **It is on where builds are on.** `stages.build.noticed` is `{"mode": "on", "perItem": 3, "openMax": 15}`, also in a project whose settings were written before. Set `mode` to `off` for the prompts and the behaviour of 0.24.0.
- **You merge what the factory proposed itself**, always. The new reason reads "the factory proposed this work itself, so you decide whether it goes in".
- **One thing the groom does without asking.** With the groom's mode `on`, an item the factory proposed itself, whose text nobody has changed and on which no item depends, is discarded when the groom says it is not worth doing or repeats another. Your own items still wait for you in every mode.
- **Repairs of the weekly note.** A note whose runs keep failing stops for the week, where it could try again every day. A change that was undone and built again no longer counts towards "this kind of change could merge by itself".
- **What did not change.** With builds off, or with the switch off: every prompt, which work runs, and what you are asked.
- **Upgrade every copy of the plugin together, and restart every running editor.** The first entry that is kept, or the first item that is added, writes the backlog file with `schemaVersion` 13, which an older copy refuses (`schemaVersion: must be 1, 2, ... 11 or 12`). A `docs/backlog/factory/config.json` that holds `stages.build.noticed` is invalid to an older copy, and this release writes that block the first time it saves the settings.
- **What was measured, and what was not.** Tried from end to end with stand-in runs: a build and a review that each notice something, a merge on GitHub, two new items on the backlog, and nothing of their text on GitHub. Seen in a real browser (Chrome only) on a sample project, wide and narrow. Not measured: a real run writing such an entry, so how often it does, how good the entries are, and how often two of them are the same thing in other words; and the digest's new lines on the real Telegram service.
- The launchers and the launchd jobs are unchanged: nothing needs installing again. Start the Telegram reader again, so that it runs the new copy (it also does that by itself within 12 hours).

### What is new in 0.24.0

- **A weekly note on what keeps going wrong.** Once a week the factory can count what went wrong more than once and say what could be changed, in the Factory tab. You add a suggestion to the backlog with one press, turn it down, or copy it. The factory changes nothing itself. It is off by default in every project; "The weekly note" above says how to switch it on.
- **The command line.** `factory note`, so the CLI is 1.10 (that is after 1.9: compare the two numbers one by one, not as a decimal).
- **What did not change.** With the note off: which work runs, when, and what you are asked. The Factory tab gains a panel with one line on how to switch it on, and `factory doctor` says `weekly note off`. Five events in the log can hold a little more than before, whether the note is on or off: `verified` (which check failed), `reviewed` (why the pull request is yours, and the kinds of change), `decision-settled` (an assumption was corrected), `review-settled` (which card you sent back) and `pr-merged` (`otherCommit`, when what was merged is not the version the factory knew).
- **A small repair.** A very long word in what a pull request asks of you is no longer cut off at the edge of its card.
- **One committed file changes by itself.** `docs/backlog/factory/.gitignore` now also ignores `note.json`. The first tick of this release rewrites it in every project, also where the note is off. The file shows as modified until the next commit the launcher or the editor makes, which carries the change.
- **Upgrade every copy of the plugin together, and restart every running editor.** A `docs/backlog/factory/config.json` that holds `stages.note` is invalid to an older copy, and this release writes that block the first time it saves the settings, with the note on or off. Switch the note on only when every copy is upgraded. The backlog file keeps its `schemaVersion`. An editor that was started before the upgrade is an older copy until it is restarted.
- **The build's sandbox was measured again, on Claude Code 2.1.358.** After this upgrade `factory doctor` no longer asks for the measurement to be run again on that version. Claude Code itself now refuses a command that redirects its output into a protected file before the command runs; the sandbox still stops a program that writes there.
- **What was measured, and what was not.** The counting was tried on the events of a real project's first eight items: it finds the two troubles that led to 0.23.1. Seen in a real browser (Chrome only) on a sample project, in a wide and a narrow window: the panel, a suggestion added, one turned down, one copied, a new note asked for, a page that was out of date, and a hostile sentence shown as text. Tried from end to end with stand-in runs: two troubles, a Monday, a note, one suggestion added and picked up by the factory, one turned down, and a second Monday that stays quiet. Not measured: a real note (its cost and how good its advice is), and its message on the real Telegram service.
- The launchers and the launchd jobs are unchanged: nothing needs installing again. Start the Telegram reader again, so that it runs the new copy (it also does that by itself within 12 hours).

### What is new in 0.23.1

- **A long line no longer makes a pull request yours.** The review reads the change in a file, and a line of more than 2,000 characters was cut there, because the reviewer's tool cuts longer ones. The factory then said it was not shown everything, and the pull request became yours to merge. In the first twelve real builds that happened six times, each time for one file with a long paragraph or a long row of data. Such a line is now shown whole, in pieces. Only a line of more than 20,000 characters (a minified file, for example) is still cut, and that still makes the pull request yours.
- **Three backticks cost no run.** A run whose text held a code block mark was thrown away and paid for again. The mark is now made a single backtick before the result is checked. The description of an item keeps its code blocks, and so does a mock page. In what you write yourself (an answer, a note) three backticks are refused as before.
- **Small repairs.** A drawing that waits for its mock page says that nobody is making it also when the factory was switched off while another item was being worked on. An item that is shipped while its mock page is asked for no longer keeps the request.
- **What was not measured.** No real review has read a line in pieces yet.
- No setting, no command and no `schemaVersion` is new, and nothing needs installing again. Restart every running editor, and start the Telegram reader again, so that they run the new copy (the reader also does that by itself within 12 hours).

### What is new in 0.23.0

- **See how a drawing could look.** A drawing that waits for you has a button, "Show me a mock page", and `factory drawing` has `--mock`. The factory then makes one page of the drawn screens in the project's own style, and the drawing comes back to you as it was. You still approve the drawing only: the page guides the look of the build and nothing else. "Drawings" above has the details.
- **A page that can do nothing.** Two things see to it. Code does not keep the page a run made: it writes the page again from a list of harmless elements, refuses one that holds a script, a form or a link to another address, and checks it again each time it is opened. And the editor serves it with rules that tell the browser to run no script, send no form and fetch nothing. Those rules alone would not hold back a plain link you press: the check does that.
- **Small repairs.** The reason of a drawing that was too large for its item is said in plain words and no longer starts with a program's. An item whose record is damaged (a character no file can hold, a count of attempts or a list of decisions of the wrong kind) no longer ends in a program's error: the problem is named when the file is saved.
- **The command line.** `factory drawing --mock`, so the CLI is 1.9.
- **What did not change.** With drawings off, nothing you are asked or told. With drawings on, a drawing that waits offers a mock page, and nothing more happens until you ask for one. The build's instructions are a little longer in every project.
- **Upgrade every copy of the plugin together, and restart every running editor.** The first mock page that is asked for writes `schemaVersion` 12. An older copy can still read such a file and refuses to write to it. A factory job that still runs an older copy fails on every tick that has something to save, from the first request for a mock page on, and can pay for one run it cannot save; it goes on by itself once that copy is upgraded. An editor started before the upgrade is an older copy until it is restarted. No setting is new.
- **What was measured, and what was not.** Seen in a real browser (Chrome only) on a sample project, with stand-in runs: the button, the drawing while its page is made, a page that could not be made, the page in its own tab, a page that is gone, and a hostile page that ran nothing and fetched nothing. Tried from end to end with stand-in runs: two pages that were refused, one that was made, the approval, a build that was given the page, and the pull request's line. Not measured: a real mock page (its cost, how good it looks, how often one is refused), what a real build makes of one, and the new messages on the real Telegram service.
- `factory/.gitignore`, the launchers and the launchd jobs are unchanged: nothing needs installing again. Start the Telegram reader again, so that it runs the new copy (it also does that by itself within 12 hours).

### What is new in 0.22.0

- **A new screen is drawn before it is built.** An item that makes a new screen, or rearranges one, can stop with a drawing in the Decisions tab: what is on the screen, what each button does, what shows when it is empty or something fails. You approve it or ask for changes. Nothing is approved by silence. It is off by default in every project; "Drawings" above says how to switch it on.
- **The pull request says how the result compares.** A new or rearranged screen whose drawing you have not approved, and any difference from the drawing you approved, stand under "Before you merge" and make the merge yours. A small change of a screen is under "Good to know".
- **The command line.** `factory drawing` shows a drawing and takes your answer, so the CLI is 1.8. `factory status` has a `drawings:` line while one waits.
- **What did not change while drawings are off.** Where an item goes, which pull requests the factory merges, and what you are asked and told. Four small things can be seen: the triage run answers one question more, `factory doctor` says `wireframe off`, the settings gain the block when they are next saved, and where a pull request is yours because the review asked, the reason now ends "or found a screen you have not approved as it is". One count was corrected: a shipped or discarded item is no longer counted as waiting for Continue. The build's and the review's instructions are a little longer in every project; what a review says about screens is not read while drawings are off.
- **Upgrade every copy of the plugin together, and restart every running editor.** An older copy refuses two things. A `docs/backlog/factory/config.json` that holds `stages.wireframe` is invalid to it, and this release writes that block the first time it saves the settings, with drawings on or off: `factory config --set`, `factory enable`, `factory disable`, the settings and the switch in the Factory tab, and Remove on an open item's review card. A backlog file with `schemaVersion` 11 is unsupported to it, and this release writes that at the first triage that finds a screen changed while drawings are on. An editor that was started before the upgrade is an older copy until it is restarted. So restart both editors of a computer that runs two.
- **What was measured, and what was not.** Seen in a real browser on a sample project: the card of a drawing, on a wide and a narrow page. Tried from end to end with stand-in runs, no real model: a drawing, a change asked for, a second drawing, the approval, a build, a review with a small difference, and a pull request that is yours. Not measured: a real drawing (its cost, its quality, how often a run goes over a limit and ends with nothing), how often triage says `new` when it should, how well a real review compares, how well a real build follows a drawing, and the new message on the real Telegram service.
- `factory/.gitignore`, the launchers and the launchd jobs are unchanged: nothing needs installing again. Start the Telegram reader again, so that it runs the new copy (it also does that by itself within 12 hours).

### What is new in 0.21.0

- **A question before a build is written for you, not for a programmer.** Each has one or two sentences on why it matters, one question in everyday words with no code name in it, and choices that say what each leads to. The exact technical meaning is kept beside it, under "Exact meaning" in the Decisions tab and with `factory decisions --full`. The build and the review get both, so nothing is lost on the way: the exact meaning goes into the item's brief after the answer.
- **What the factory assumed is in two lists.** "What users will notice" is shown; "Engineering choices" is a count you can open. One the run did not sort is with the engineering choices, never left out.
- **Every waiting decision says why it waits**, in one sentence: what the factory goes with and when, or that nothing is chosen for you, or that it was flagged as possibly hard to undo. The tab and `factory decisions` also say what flagged it; Telegram says only that it was flagged, and gives the time in your zone.
- **A review card opens with what the factory suggests** ("The factory suggests splitting this into 3 items"), then the reason in plain words, then "If you accept", which says what the click does. A card offers Accept only where it can go through as far as the card can see, and otherwise says why not; one whose item is already shipped or discarded offers only Remove. The list of reasons and the tag with the groom's verdict are gone. The choice of route reads "The factory merges it", "You merge it" or "Ask me questions first".
- **Alerts say what happened, what it means for you and what to do.** A paused factory, a stopped item, a commit git refused, trouble with pull requests, a stage that is set aside and a local `main` that is behind each have one sentence, the same wherever you read it (the daily digest shortens a long one, and has a short line for each stopped item). A pause says how to try again first, and only then how to leave out an item that alone keeps causing it. An alert can now carry up to 500 characters of a git or hook text where it carried 200. Telegram's `minimal` texts stay as they were.
- **What the review was not shown** is said in everyday words in a pull request's ask ("the ends of very long lines in CLAUDE.md"). The stored text is still in the full detail.
- **The command line.** `factory decisions` takes an item's id and `--full`, so the CLI is 1.7. `factory decisions --full` and `factory prs --full` print a long decision whole. A script that read the old lines should read `--json`.
- **Telegram** sends the line on why a question matters, before the question, with `detail: full`. `minimal` sends what it sent. No message is sent again because of the upgrade, and when you are told, and how often, is unchanged.
- **One more text is read for one-way doors.** The exact meaning is matched against your door words too, because a plainer question may no longer hold the word that names the danger. So a decision can become one-way that was not before, never the other way round.
- **What did not change.** The rules for what is asked and what is assumed, the limit of five, every deadline, precedents, routes, what Accept does, which pull requests the factory merges, and the settings. There is nothing to switch on.
- **Upgrade every copy of the plugin together, and restart every running editor.** The first questions run or groom that writes one of the new texts moves a project's backlog file to schema version 10 (`schemaVersion` 10), which 0.20.0 and older report as unsupported. That happens by itself, in every project with the groom or the questions switched on. So upgrade every copy on this computer (the plugin, and a clone the launchd job runs from) and on every other machine that edits the backlog. Restart each editor when the release arrives: a page of this release served by an editor process started before it shows no assumptions, an empty health area and no Accept on any card. A question or a card from before the upgrade needs nothing: it is shown from what it holds, with the ready-made sentences.
- **Stated limits.** The question and what a choice leads to are a model's words, and nothing checks that they are plain or that they mean the same as the exact meaning beside them; read it when much hangs on the answer. An exact meaning that is too long or not one plain line is left out, never cut, so a question can have none. An alert's sentence is ready-made, but the reason inside it is what git, GitHub or the factory's own check wrote. When an item gains a one-way door after a question was sent, through a merge for example, Telegram's message names the old deadline until the next tick replaces it; no default is applied in between. A review card cannot see everything Accept checks: a suggested dependency that would now make a cycle or names an item since removed, a commit that is no longer on the branch, or a part of a split that is empty outside a planted brief. Accept then refuses and writes nothing. The other way round, on an item that changed since, a suggested description that differs from the item's only in the factory's own brief is said to be unusable although Accept would go through.
- **What was measured, and what was not.** Seen in a real browser on a sample project: the Decisions tab with open questions, both lists of assumptions and one closed part opened, an ordinary review card and one for a repeat, and a stage set aside in the health area. Not measured: how plain a real questions run or groom writes, how often code leaves out a part of it, whether plainer questions change how often a decision gets a door or how well a build follows the answer, and the new messages on the real Telegram service.
- `factory/.gitignore`, the launchers and the launchd jobs are unchanged: nothing needs installing again.

### What is new in 0.20.0

- **A pull request you decide opens with what you need to decide.** Before, its text on GitHub ran to many sections, and the tab and `factory prs` listed reasons joined by semicolons, most of them your own settings. Now each says, in plain words: what changed; "Before you merge, look at 2 things", numbered, each with what to do; what is good to know; and what is left to do after merging. When nothing needs checking it says so, and says why the merge is still yours.
- **The review writes it, and code holds it to the facts.** The review is told every concern code already knows of and writes a sentence about each. Code leaves out a part that is not well-formed (it never fails the review for one), adds a sentence of its own for every concern the review did not mention or that came later, always says itself that the review was not shown everything or that the build tried to push, and keeps the costly ones under "Before you merge" whatever the review said: a failed check, a `main` that moved on, a push that was refused, files the review could not see, changed tests that do not pass as they were before. An item flagged before the build as possibly hard to undo is a thing to look at unless the review was shown the whole change and says there is nothing to do: code compares only file names with the flag, and says so. Notes the build left for your instruction files are always the first line under "After merging".
- **Nothing was taken away.** The rest is one step away, in a closed "Full detail". On GitHub it holds the build's summary, its choices, the decisions, the assumptions, the verification, the review, the flags and the notes. In the tab, and in `factory prs --full`, it holds the results, why the factory does not merge the pull request itself, the notes, and the choices, decisions, assumptions and what was left out. `factory prs` always names the command that shows it.
- **The command line.** `factory prs` prints the ask under each pull request, and `factory pr --open` prints it for the one it opened. `--full` is new, so the CLI is 1.6. A script that read the old lines should read `--json`, which gains `ask` and `detailSections` and loses nothing.
- **Telegram** says how many things there are to look at, or that nothing needs checking, and no longer lists reasons. A failed check still gets a message of its own that names it in full detail. When you are told, and how often, is unchanged. The daily digest gives the count too.
- **What did not change.** Which pull requests the factory merges by itself, every reason that makes one yours, the push, the send-back and the settings. There is nothing to switch on.
- **Upgrade every copy of the plugin together, and restart every running editor.** The first review that passes, or asks for a person, and writes an ask moves a project's backlog file to schema version 9 (`schemaVersion` 9), which 0.19.0 and older report as unsupported. That happens by itself at the first such review, in every project with build switched on. So upgrade every copy on this computer (the plugin, and a clone the launchd job runs from) and on every other machine that edits the backlog. A pull request reviewed before the upgrade needs nothing: its ask is made from the build's summary and the ready-made sentences.
- **Stated limits.** The ask is a model's words: it can call something good to know that deserved a look, except for the concerns code holds under "Before you merge", and nothing checks its "what changed" against the change. On a pull request the factory merges by itself, a thing the review wants looked at holds nothing back, and nobody reads it first. The text on GitHub is as old as the last push. A ready-made sentence is general: it cannot say what a failed check means for this change. A check that failed in quiet hours is named in the tab and by `factory prs`; on Telegram it is only counted, because its own message is not sent at night and the digest gives no names.
- **What was measured, and what was not.** Seen in a real browser on a sample project: the tab's row, its closed detail, and that an open detail stays open when the tab refreshes. Measured on 2026-12-25 on Claude Code 2.1.327, with two real runs on `haiku`: Claude Code enforces a length limit in the shape it is given for a result, and a run that breaks one can end with no result at all. So the review is told the limits in its instructions, the shape holds none, and code leaves out what is too long. Not measured: how well a real review keeps to plain words, how often code leaves out a part of what it wrote, whether writing it changes the review's verdicts or its cost, how GitHub draws the closed detail, and the new messages on the real Telegram service.
- `factory/.gitignore`, the launchers and the launchd jobs are unchanged: nothing needs installing again.

### What is new in 0.19.0

- **A build may edit `CLAUDE.md` and `AGENTS.md`, once you switch it on.** `stages.build.instructions` is `notes` (the default: every prompt text, row, gate and text you read as in 0.18.1) or `edit`. In `edit` a build may modify a `CLAUDE.md` or `AGENTS.md` that `main` already holds, to correct a sentence its change made wrong or to add what a later session must know. Nothing else on the protected list opens: not a new instruction file, not `CLAUDE.local.md`, not `.claude/`, not another file an instruction file imports. See "Instruction files: notes or edit" above.
- **Code bounds the edit.** At most `stages.build.maxInstructionLines` added and deleted lines over all edited files (1 to 200, default 40), at most 4,000 added characters, at most 10 files, no `@` in a line the edit adds or rewrites (such a line is left as it is or removed whole, and a correction to it is a doc note), no invisible character the check knows. A build past a bound is a failed attempt that names the file and the bound.
- **The review answers for every added line.** In every mode, a changed file with an instruction file's name is now put back to the base's text in the review's checkout, so the review reads the edit in the diff and not as its own instructions (links and `.claude/rules` rest on the build's own check). In `notes` nothing you see changes with it. The review's result gains `notPlain`: the lines that are not plain facts. Code refuses a `pass` that lists any: the item goes back to build with those lines as evidence, or the pull request is yours.
- **No gate of its own.** An allowed edit adds no path class and trips no built-in door: in `edit` the built-in `agent-settings` door no longer names `CLAUDE.md` and `AGENTS.md`. A door of that name in your own config is used as written, and so is any other door of yours that names an instruction file. An item triaged before the switch keeps a door it was given then, until it is groomed again or you run `factory clear-door`.
- **What you see.** The pull request's sections "Instruction files changed" and "Instruction lines to read"; "changes CLAUDE.md (+3, -1)" under the pull request in `factory prs`, `factory pr --open` and the tab; the digest's "BL-012 changed CLAUDE.md" for what the factory merged ("1 changed an instruction file" in minimal detail); `build <mode>, instructions edit` in doctor's `stages` line and in the tab's health area, and doctor's `instructions` note. `docNotes` stay in both modes.
- **Switching it on.** Print the config, set `stages.build.instructions` to `"edit"` and save it with `factory config --set` (the commands are under "Instruction files: notes or edit").
- **Upgrade every copy of the plugin together, and restart every running editor.** The first build that edits an instruction file, and the first review that lists a line as not plain, write the backlog file with `schemaVersion` 8, which 0.18.1 and older report as unsupported. A 0.18.1 copy also reports a `docs/backlog/factory/config.json` that holds `instructions` or `maxInstructionLines` as invalid, and 0.19.0 writes both keys at its first save of the config. These save it: `factory config --set`, `factory enable`, `factory disable`, the Factory tab's settings and its on and off switch, and Remove on an open item's review card (it adds the item to `stages.select.exclude`). So upgrade every copy on this computer (the plugin, and a clone the launchd job runs from) and on every other machine that edits the backlog before you do any of them or set `edit`. Upgrade while no review run is in flight: a review prepared by 0.18.1 and judged by 0.19.0 loses one attempt, in `notes` too.
- **Stated limits.** With `edit`, a line a model wrote can reach `main`, and so every later session's instructions, before you read it. Whether a line is a plain fact is a model's judgement, and nothing checks that a line is true. A build that continues after a send-back loads its own earlier, unreviewed edit. The bounds are on the diff: a build can replace 20 lines with 20 others inside the bound. An edit can still make an `@` mention live that the file already held, by changing the lines around it. These and the others are in the list of stated limits above.
- **What was measured, and what was not.** On 2026-12-24, on Claude Code 2.1.327, one real run on `haiku` under a build's own settings: the Edit tool changed `CLAUDE.md` at the root of a copy and `AGENTS.md` in a folder below it, a command appended a line, and git committed both. The Write tool also created a new `sub/CLAUDE.md`, so what refuses a new instruction file is the check on the finished branch, not the settings. The measurement kit's first list gained three steps that hold the same facts, and the kit ran with them the same day (Claude Code 2.1.327, on `haiku`, prepared from this release's code): all 62 steps as measured, about 3 cents. Step 60 (the Edit tool on `CLAUDE.md` at the copy's root), step 61 (the Edit tool on `AGENTS.md` in a folder below) and step 62 (observed: the Write tool making a new `CLAUDE.md` in a folder) all went through. The full kit (`--full`) was not run again; its scratch repository now holds a `CLAUDE.md` too. Not measured: a build the tick started that edits an instruction file, the review of one, a pull request with the two new sections on GitHub, the digest's line on Telegram, how often a build edits a file when it should and when it should not, how good the review's judgement of "plain" is, and how often two items in flight conflict on one instruction file.
- No new subcommand and no new flag: the CLI stays at 1.5. `factory/.gitignore`, the launchers and the launchd jobs are unchanged: nothing needs installing again.

### What is new in 0.18.1

- **A failed check no longer sends an item back to build.** Before, a pull request with a failed check went back to `build` and was built again, also when the failure had nothing to do with the code (a preview deploy, for one), which no rebuild can fix. Now the pull request becomes yours for as long as the check reads failed: the tab, `factory prs` and Telegram say "a check failed on GitHub" and name the checks (the first three, each cut at 50 characters, then "and N more"). Nothing is counted against the item, no `rework` record is written, and its build, verification, review and branch are kept. The reason goes as soon as the check no longer reads failed (a run started again counts), and once the same commit's checks pass, with merge `on` the factory merges it by the usual rules. When the code is at fault, use **Send back with a note**. A conflict with `main` still goes back by itself.
- **Telegram says a failed check once**, also for a pull request it had already called ready to merge: "... is open and needs a look: a check failed on GitHub: <names>". When the check no longer reads failed (a run started again counts) and the pull request is still yours, its ordinary message is said once more: "is ready to merge", or "needs a look" with a reason that still stands. In the daily digest, an open pull request with any reason other than the merge mode, the route, the path classes or a door is now listed as "pull request #N needs a look: <reason>" where it said "to merge": a reason that came later (a failed check, a refused merge, checks that did not finish) and one it had from the start (it changes existing tests, the review asked for a person, its size, an attempt to push, a verification or a review that did not pass, a base that moved). In minimal detail the digest counts the pull requests with a failed check apart ("N with a failed check"), and not under "to merge".
- **npm works inside a build** once `registry.npmjs.org` is in `stages.build.network`. Before, `npm view`, `npm install` and `npm ci` failed in a build's commands: npm's usual cache is in the home folder, which a build cannot write. The launcher now names a cache folder of the attempt's own (`npm_config_cache`), which goes with the attempt. A dependency that npm fetches from GitHub by git still fails, because github.com is not reachable from a build. A build's settings are unchanged. Where this was seen: by hand in the kit's folder on 2026-12-24 (three small runs), and the kit's step 59 measured the cache folder itself; not yet in a build the tick started.
- The measurement kit's first list gained a step 59, which makes that cache folder, writes a file in it, reads it back and lists it. The kit ran with it on 2026-12-24 (Claude Code 2.1.327, on `haiku`, prepared from the code of 0.18.1): all 59 steps as measured, step 59 among them. Run it again after a Claude Code upgrade (see "Measuring the sandbox again"). The full kit (`--full`) has not been run again with the variable.
- **Upgrade every copy of the plugin together, and restart every running editor.** The first time a pull request's check fails, the backlog file is written with `schemaVersion` 7, which 0.18.0 and older report as unsupported. The merge step writes it whatever build's mode. So upgrade every copy on this computer (the plugin, and a clone the launchd job runs from) and on every other machine that edits the backlog, before the factory's next tick meets a failed check; if a factory pull request is open, switch the factory off (`factory disable`) until every copy is upgraded.
- `factory/.gitignore`, the launchers and the launchd jobs are unchanged: nothing needs installing again.

### What is new in 0.18.0

- **The full build method.** `moderate` and `complex` items are built by one run that follows the manual process with four roles of sub-agents (above). `simple` items are built as before. Code holds the method at the start, during and after the run.
- **New default limits**: `moderate` 30 dollars and 120 minutes, `complex` 80 dollars and 180 minutes. They apply only to a project whose config does not hold limits of its own. A config saved by 0.17.x holds the old numbers, `moderate` 15 dollars and 90 minutes and `complex` 40 dollars and 150 minutes, because every save of the config, by `factory enable` or by the Factory tab, writes every limit. So after the upgrade those levels build by the full method under the old ceilings, and `factory doctor` notes it (`method`). Before build runs on real items, do one of these:
  1. Raise `maxBudgetUsd` and `timeoutSeconds` in `stages.build.byComplexity.moderate` and `stages.build.byComplexity.complex`.
  2. Or set `"method": "direct"` on those levels to keep building them the old way.
- **After the upgrade, `moderate` and `complex` items build by the full method** unless the level says `"method": "direct"`. A project whose build is not `off` (`report` runs build, verify and review too) builds its next `moderate` or `complex` item by the full method from the first tick after the upgrade. A full build costs more than a direct one and its cost is not measured yet: follow "Upgrading from 0.17.x" below.
- **Upgrading from 0.17.x**, in this order:
  1. Set build to `off` (`stages.build.mode`). If a factory pull request is open, also switch the factory off (`factory disable`) on the computer that runs it, before you upgrade that computer: the merge step runs whatever build's mode.
  2. Upgrade the plugin on every computer that edits the backlog or runs the factory.
  3. Restart every running editor. If you switched the factory off, switch it on again now (`factory enable`), and not before every copy is upgraded and every editor restarted.
  4. Raise `maxBudgetUsd` and `timeoutSeconds` in `stages.build.byComplexity.moderate` and `stages.build.byComplexity.complex`, or set `"method": "direct"` on a level.
  5. Switch build back on.

  An older copy of the plugin refuses two things, which is why step 2 comes before steps 4 and 5. A backlog file with `schemaVersion` 6 is reported as unsupported. 0.18.0 writes it at the first finished build, and also when the merge step sends a conflicting pull request back to build: it counts the conflict on the item (`rework.conflicts`), and it does so while build is `off` too, which is why step 1 switches the factory off when a pull request is open. A `docs/backlog/factory/config.json` whose levels hold `method` is reported as invalid, and 0.18.0 writes `method` at its first save of the config. So set `method`, and save the config at all, only after every copy is upgraded.
- **Two new result fields**, `surfaces` and `docNotes`, and the review's `unfinished` (above). The pull request's body gains "For you to add" and lists what was left out and what the review found unfinished.
- **A send-back continues from the last commit, and a conflicting pull request is replayed by code** (above). Before, every return started again from the base.
- **A conflict no longer uses the send-back allowance.** Before, a pull request that conflicted with `main` counted like a failed verification, so with `maxRework` 1 a second return of any kind parked the item. Now a conflict is counted apart (at most five per item, then it parks) and `maxRework` counts only verify, the review and failed checks.
- **A hold for a Claude Code that changed.** A full build whose run prints a sub-agent line in a shape this release did not measure is stopped at that line, and the factory holds (`unverified`) until you run `factory resume`. So does a full build whose finished run's totals count a sub-agent no line showed. No attempt is counted. Resume alone raises the hold again at the next full build: set `"method": "direct"` on the level, or upgrade the plugin. A shell command's own task line (Claude Code prints one for a command of two seconds or more) is not a sub-agent and throws no build away.
- `factory doctor` gains a `method` note for a level that builds by the full method under a cap below the default, shown while build is `off` too.
- The measurement kit gained `measure.py prepare <folder> --full` and the steps of `attempts_agents.txt` (26), and the first kit a step 58: run both after a Claude Code upgrade. Both ran on 2026-12-23 (Claude Code 2.1.327) and were all as measured, on 58 and on 26 steps.
- Once an item carries a build method, a surface, a doc note, an unfinished list or a count of conflicts, the backlog file is written with `schemaVersion` 6, which a copy of the plugin older than 0.18.0 reports as unsupported. Every finished build of 0.18.0 records its method (a `blocked` one does not), so this happens at the first finished build. Upgrade the plugin on every machine that edits the backlog first, and restart every running editor.
- `factory/.gitignore` is unchanged. The roles file, the spec and the plan of a full build are in the run's folder, which was already ignored.
- No new subcommand and no new flag: the CLI stays at 1.5.
- Not yet measured: the cost, the length and the blocked rate of a full build; whether the budget cap stops a run inside a sub-agent; a full build under the launchd job (none has run there yet). The kit's run measured the method's rules, not a build. Before the release notes may say that a factory build matches a manual one, the comparison in the design's "Proof" section has to be run.

### What is new in 0.17.1

- **Accept carries out a groom's split or merge.** One click on Accept, in the Factory tab or with `factory review "$F" BL-012 --accept`, does what the card proposes. Nothing is split or merged without that click, in any groom mode.
- A split adds one new item per part, with the original's priority, dependencies and do-not-build-before date, points the original's dependents at every part, and discards the original. It is refused when the item changed since its groom.
- A merge discards the item, adds one notes line to the item it duplicates and points the item's dependents there. It is refused when that item is no longer open.
- A one-way door goes with a split to every part, and with a merge to its target, through a sentence in their notes; the card shows it before you click. A door your config no longer has, or gives no word or path, refuses the Accept and the card offers none. A merge into an item already triaged writes the door on its triage record, so its pull request is yours. A door found only by path is named but not carried by words (a stated limit).
- An Accept that takes an item out of the factory (retire, split or merge) now says what its pull request or branch leaves on GitHub, as Remove does, and writes `pr-left`. Before, a retire said nothing.
- In the groom share, an accepted split or merge counts as agreed, and a split or merge card sent back or removed counts against, like any other card. Cards sent back or removed before 0.17.1 are not counted.
- No new field, no schema change and no new flag: the facts are in the notes lines and the `review-settled` event (`split`, `mergedInto`, `door`, and `oneClick` on a send-back or remove of such a card).
- Restart every running editor after the upgrade. An editor started on older code serves the new page from disk, shows the new Accept button, and then answers that a split is carried out by hand.

### What is new in 0.17.0

- **The execution stages**, `build`, `verify`, `review` and `merge` ([Execution](#execution)): a build in a private copy of the repository, verification in a sandbox, a read-only review, and a pull request on a `factory/` branch that you merge, or that the factory merges for the path classes you allow. `stages.build.mode` (which also covers verify and review) and `stages.merge.mode` both ship `off`.
- `factory prs`, `factory pr <path> <id> --open | --send-back NOTE` and `factory clear-door` on the command line (the CLI's interface version is 1.5).
- `factory status` gains the `prs:`, `main:`, `merge:` and `not now:` lines, and with `--json` the `prs`, `main`, `mergeError`, `notNow` and `counts` keys.
- `factory doctor` gains the `sandbox`, `editors`, `gh`, `remote`, `verify`, `main`, `job` and `workspace` lines, and a `not now` note. Every status the editor sends (`GET /api/factory`, not `factory status --json`) carries `editorRegistered`: whether this editor registered its port.
- The Factory tab lists the pull requests that need you, with Push and Send back, a "Build blocked" card, the four stages on the board, and "main is behind" in its health area. The Ready list's "Copy prompt" button is shown only while build is `off`.
- Telegram tells you once when a pull request becomes yours, and once when a merge fault begins (the digest repeats a standing one).
- A run's time limit now counts time the computer was asleep, a run that wakes inside a blackout window is ended (neither is an attempt), and `factory launchd uninstall` during a run ends the run.
- A launcher commit that failed is cleared once nothing is left to commit. A launcher commit of several `factory: …` lines has the subject "chore(backlog): factory: N changes", not "N edits in the editor".
- `factory status` and the tab say "error, the last tick failed" rather than "running" when the last tick failed and the run it shows is one no tick is waiting on. A failed attempt on a row near its 64 KiB bound is still counted, with a short fixed error (or parked without its verification record), instead of failing every later tick.
- The daily digest says when a set-aside stage's reason was last checked ("not checked since ..."), when no tick has reached that stage for three intervals.
- Accept "without the groom changes" lowers a `hands-off` route to `operator-merges`.
- `/backlog-setup` has a step for the build's settings (verification commands, `workspace.setup`, `protected`).

**Upgrading from 0.16.0.**

In this order, before you switch any new stage on:

1. Upgrade the plugin on every machine that edits the backlog.
2. Restart every editor that was started before the upgrade, in every project on this computer, from the 0.17.0 copy (a launchd job or an alias that names an older copy's path starts the old code). Only an editor started by 0.17.0 or later registers its port, which the verification sandbox then refuses; a verification command can reach an editor on another port that has not registered, and drive it. An editor that could not register says so in the Factory tab's health area. The tab and the editor's routes also changed.
3. Run `factory doctor`. Its `editors` line names the ports the sandbox closes: every editor you run must be in it. A launchd job installed before 0.17.0 runs at background priority, and its `launchd` line fails with "install it again": run `factory launchd "$F" install` again.
4. Only then switch build (or merge) on.

- The committed `docs/backlog/factory/.gitignore` is unchanged in this release.
- Once an item carries a build, verify, review, pull-request or rework record, the backlog file is written with `schemaVersion` 5, which a copy of the plugin older than 0.17.0 refuses. A 0.16.0 copy also refuses a `config.json` that holds the new `git`, `workspace`, `protected` or `merge` blocks (`unknown field(s)`). Upgrade every machine that edits the backlog.
- Every new stage starts `off`. With build and merge `off`, the factory behaves as in 0.16.0: an item that reaches `build` waits under Ready, and selection counts as it did. Two texts change anyway: the digest's counts lines gain the pull-request parts ("0 to push, 0 to look at", "0 merged by the factory, 0 by you", "0 left with a pull request or branch"), and the tab's health area adds "In the factory: N of M waiting on you".
- Read the stated limits under [Execution](#execution) before you switch build on.

### What is new in 0.16.0

- **The questions and screen stages** and decisions, settled by you, a precedent or a deadline ([Decisions](#decisions)). The stage ships `off`.
- **A Decisions tab** in the editor, and `factory decisions`, `factory decide` and `factory precedents` on the command line.
- **Precedents**, in the committed `docs/backlog/factory/precedents.json`.
- **Telegram**, switched off: `factory telegram <path> setup | test | status | install | uninstall | poll`, the reader job, alerts, the digest and `/stop` for every factory on the computer ([Telegram](#telegram)). Released before it had been tried against the real Telegram service; the first live test, on 2026-12-20, passed.
- `factory doctor` gains the `telegram` and `stop-everywhere` lines. `factory status` gains a `telegram:` line, a `decisions:` line while the questions stage is not `off`, a `stop:` line for the stop for every factory while the project's own stop is also set, and with `--json` a `decisions` object (the mode, the open and overdue counts, the two shares), the `precedents`, `telegram` (Telegram's state as this project sees it, no token and no ids) and `stoppedEverywhere`.
- The Factory tab's health area shows Telegram's standing troubles (the last send and read errors, the reader job's error, refused messages, a reader that has gone quiet, or no bot set up) and names the stop for every factory beside the project's own.
- `factory config --set` refuses a file that gives a key twice in one object.
- Set-up's token prompt and questions wait at most 10 minutes, then end with nothing saved.

**Upgrading from 0.15.0.**

- Once an item carries a decision record, or waits at `screen`, the backlog file is written with `schemaVersion` 4, which a copy of the plugin older than 0.16.0 refuses (`schemaVersion: must be 1, 2 or 3`). A 0.15.0 copy also refuses a `config.json` that 0.16.0 saved (it does not know the `decisions` and `notify` blocks). Upgrade every machine that edits the backlog.
- Restart an editor that was started before the upgrade: it still runs the old code.
- The tick's launchd job needs no re-install: its launcher is unchanged.
- The committed `docs/backlog/factory/.gitignore` is unchanged in this release. `precedents.json` appears with the first answer you give and is committed with the backlog.
- With the questions stage `off` and Telegram `off`, nothing behaves differently from 0.15.0.

### The governor

An unattended factory must not use up the plan you work on, and must not park your queue because the login expired overnight. The governor does three things: it starts every run small, it reads the account's usage meter from every run, and it refuses to start a run when the account or this project has had its share. A failure that is not an item's fault pauses the factory instead of counting against the item.

**Admission checks.** Before a run starts, a tick passes these in order. The first that fails refuses the tick, and the reason is logged once, when it changes, as a `tick-refused` event.

| Check | Refuses when |
|---|---|
| Switched off | `enabled` is false. |
| Stop switch | The stop file exists, or cannot be read. |
| Hold | The factory is on hold (see below). Only the probe that can end a hold may run. |
| Blackout | A window is open, or would open before the run's time limit. |
| Account reserve | A window that governs the model is at or above its threshold (weekly 80%, five-hour 90% by default), or its status is `rejected`. Not for the login probe. |
| Project share | This project's spend this week plus the run's cap would pass its share of the week for that model family. Not for the login probe. |
| Machine slot | Another project's factory holds the computer's one run slot, or has waited longer. |

The reserve counts what was spent after the meter was last read: the cost of runs since then, converted to points by the rate when one is known. A reading older than `meterMaxAgeMinutes` is refreshed by the login probe before an item runs; if the probe is off or cannot get a reading, the old reading is still used. While the factory is waiting for the reserve, that refresh runs at most every 4 hours. A window whose reset time has passed is ignored. If no reading exists (an older CLI, a plan that reports none), the reserve check passes. The Budget panel says "No usage reading yet" until a reading exists, and when the last probe passed but returned no reading it says the account reserve is not being enforced; `factory status` and `factory doctor` say the same. A reading that could not be written to the meter file is kept and written by the next tick.

The meter's windows are whatever the CLI reports for your plan (such as `five_hour` and `seven_day`). The windows that govern a run are the ones the last reading for that model carried; failing that `seven_day`; failing that every window on file. The meter is an account fact, so it is kept in `~/.claude/product-backlog-factory/meter.json`, shared by every project on the computer. The file is cleaned when read: a malformed entry is dropped, never trusted.

**The ledger and the rate.** What this project has spent is added up from its event log each time it is needed; nothing is stored. It is a cost-equivalent in dollars, by model family (`fable`, `opus`, `sonnet`, `haiku`: the first of these a model name contains). A run that returned no usage is charged its cap and shown as an estimate. A run that never started (its working directory or `claude` was missing) is not charged. `factory doctor --probe` is charged like a tick's probe. The meter counts percent of a window, not dollars, so the governor learns what one point costs: each run that moved a window by at least 3 points records a sample, and once 5 samples exist the rate is their median (of the last 20). Until then, or until you set `ratePerPoint` by hand, the project share does nothing and the Budget panel says "share not known yet". The week is the window's own reset-to-reset week when the meter has one, else Monday to Monday UTC.

**Holds.** A failure that is not the item's fault puts the factory on hold. The item keeps its stage and its attempt count, and no stage run starts until the hold ends. A failure the governor does not recognise stays the item's, as before. A run that succeeded (no error, and a result that is not an error) never sets a hold a probe ends, whatever status it reports; an item run whose result is valid still moves its item on, and a window its reading shows rejected is left to the reserve check, which refuses the next run. Only `api-billing`, `overage`, `connectors` and `unverified` below can stop a run that succeeded.

Two rules keep a hold honest in both directions:

- **An unexplained failure is not counted until the probe has passed.** When an item run fails with no result, no time-out and no size limit, and its working directory was there, nothing says whether the item or the account is at fault. That includes a run that could not start for a reason other than a missing `claude`. The run is recorded with the outcome `awaiting-probe`, and the factory runs the probe first, on the item run's model: if the probe fails (or cannot start either, a `start` hold), its hold explains the failure and the attempt is dropped (an `attempt-dropped` event); if it passes on the item run's own model, the attempt counts (a probe that passes on another model, such as the probe of a hold `doctor --probe` set, leaves it waiting for a probe on its own model). With the probe switched off the attempt counts at once. When the probe runs, its verdict settles the failure however long it waited. An unexplained failure left waiting longer than 24 hours is counted by a tick that does not run the probe (another project holds the run slot, say), but never while the factory is switched off, stopped, in a blackout window or on a hold that waits for you.
- **An item whose runs keep failing cannot hold the factory for ever while its model answers.** If the same item's runs set the same probe-ended hold three times while a probe on the same model passes in between, the third is counted as an ordinary failed attempt instead (`held 3 times while the probe passes: …`), so the item reaches `maxAttempts` and is parked, and the queue moves on. The daily prioritisation's runs are bounded the same way: the third time is one failed attempt of the job for the day, and the way out is switching the job off (`stages.prioritize.mode` `"off"`) or changing its model, then `factory resume`. Only a run that started with no hold in force is counted. With the probe switched off, the item run that stands in for the probe is never counted, so an outage with the probe off does not park items; a stand-in on another model that answers clears the hold and also the held count of the hold's item, because nobody tested the hold's model.

**A hold on one model waits for that model.** A hold raised by an item run records that run's model, and its probe runs on that model. When that model does not answer its own probe (a model the account cannot use, an outage on it, its usage limit), the hold stops the whole factory, items on other models included, until that model answers or you run `factory resume`. No probe on another model ends it, and nothing is charged to an item for it. `factory status`, `factory doctor` and the tab say the same sentence: why the factory paused itself, which item it was working on and with which model, that `factory resume` tries again now, and that, if only that item keeps causing it, `factory leave <id>` first (or another model for it) is the way past it. If that model will never answer, `factory resume` alone only retries: the same item runs again and raises the same hold. Take that item out (`factory leave <id>`) or change the model its stage uses, then run `factory resume`. With the probe switched off, an item whose model is refused is retried on the hold's schedule (at most every 6 hours), with the same exit. A hold keeps the model it was raised on, and its item, whatever kind it changes to: a failing probe on the configured model (`doctor --probe`, say) does not wipe it. Scoping a hold to its own model, so items on other models keep running, is planned for a later release.

Only a missing or non-executable `claude` sets a `start` hold at once. A working directory that does not exist is that item's failure. Any other start failure of an item run waits for the probe, as above.

| Hold | Set by | Ends |
|---|---|---|
| `limit` | A window rejected the run, the run reported `credits_required`, or its error text began "You've hit your". | A probe passes after the window's reset time (one hour later if no reset time is known). A hold on a model: also `factory resume`. |
| `login` | The service answered 401 or 403, Claude Code said it is not logged in (`authentication_failed`), or the login probe failed. | A probe passes. A hold on a model: also `factory resume`. |
| `start` | `claude` could not be found or is not executable (or the probe could not start for any reason). | A probe passes. A hold on a model: also `factory resume`. |
| `service` | The service answered 429, or 500 and above, with no rejected window; or the run ended with no result while Claude Code was still retrying the API (no network, say). | A probe passes. A hold on a model: also `factory resume`. |
| `model` | The model does not exist (`model_not_found`, or HTTP 404 with `not_found_error`). The hold names the model and the stage that uses it. It is not a failed attempt. | You fix that stage's `model` (or the probe's) in the settings, then run `factory resume`. |
| `api-billing` | The run's `apiKeySource` was not the subscription login. | You run `factory resume`. |
| `overage` | The run was spending extra-usage credits. | You run `factory resume`. |
| `connectors` | The run loaded an MCP server it was not given. | You run `factory resume`. |
| `unverified` | The run returned a result but did not say how it is billed or which MCP servers it loaded (its `init` line was missing, or had other field names). Or a full build's run printed a sub-agent line in a shape this release did not measure, or its result's totals count a sub-agent that no line of the stream showed; the hold names the Claude Code version. Usually a Claude Code version whose output the runner does not know. | For a full build's stream: set the build levels' `method` to `direct`, or upgrade the plugin. Then you run `factory resume`. Resume alone raises it again at the next full build. |

The runner ends a run at once when it sees `api-billing`, `overage` or `connectors`, rather than letting it finish, and a full build at an unmeasured sub-agent line; every other `unverified` is judged when the run has ended. A hold raised by an item run records that run's model, and the probe that tests it runs on that model (with the probe's own one turn, no tools, budget cap and timeout), so a passing probe means the same model answers; the daily probe, the probe that refreshes the meter and `factory doctor --probe` use the configured probe model, and a passing `doctor --probe` on another model leaves a hold on an item's model for its own probe. While a hold that a probe ends is set, the probe waits before trying again: a `limit` hold until the window's reset time (60 minutes if none is known), the others 10 minutes, then 20, 40, 80, 160, 320, and every 6 hours after that, replacing the daily schedule. A hold that changes between `login`, `start` and `service` (an outage whose probes alternate between an overload and a time-out, say) keeps its schedule and its start time; a change to or from `limit` or an operator hold starts afresh. With the probe switched off in the settings, one item run goes through when the next probe would have been due; if it brings back a result that sets no hold it clears the hold, and if it is turned away again or brings back nothing it lengthens it, without counting an attempt for being turned away. `factory resume` clears the stop switch, any hold that a probe does not end (the five above, and a kind it does not know) and any hold raised on a model, and says which hold it cleared. A failed `factory doctor --probe` sets the hold its failure names (usually `login`), as a tick's failed probe does. The tab shows the hold with the time of the next check (or, with the probe off, when an item run will test it), or with a Resume button for the holds that wait for you and for a hold raised on a model; if a tick held the lock and the hold could not be cleared, the tab says so.

**Lean runs.** A factory run starts without your personal Claude Code set-up: only the project's settings load (`--setting-sources project`), no MCP servers beyond the ones the stage names, no claude.ai connectors, and no plugins or hooks of yours. The project's own `.claude/skills/` still load, so a stage can use the project's skills. A stage that needs a skill from a plugin lists the plugin's folder in its run spec. A stage that needs an MCP server sets both `mcpConfig` (which loads it) and `mcpServers` (which allows it); a server loaded but not allowed sets a `connectors` hold. Measured on the login probe, a lean run used 3,705 tokens where the same run with one operator's whole set-up loaded used about 77,000. A run's environment is rebuilt from a short allow-list, so an API key or a project secret never reaches it.

**Settings.** In the `governor` block of `docs/backlog/factory/config.json` (“Use of your Claude plan” in the [Factory settings](#factory-settings) tab; a config without the block takes these defaults):

| Setting | Meaning | Default |
|---|---|---|
| `reserve.weekly` | Refuse item runs once a weekly window is at this percent. Whole number, 1 to 100. | 80 |
| `reserve.fiveHour` | The same for the five-hour window. | 90 |
| `share.mode` | `off`, `report` or `on`. In `report` the share logs a `share-would-refuse` event (when the family or the week changes) and blocks nothing. | `report` |
| `share.default` | The percent of the week this project may use, per model family. | 20 |
| `share.models` | Per-family percent, for example `{"opus": 10}`; a family not listed takes `share.default`. | `{}` |
| `ratePerPoint` | What one point of a window costs in dollars, by window name, for example `{"seven_day": 1.5}`. Overrides what is learned. | `{}` |
| `meterMaxAgeMinutes` | How old a reading may be before the probe refreshes it. 1 to 1440. | 30 |

The project share starts in report-only mode and, in any mode, does nothing until a rate is known (5 samples, or `ratePerPoint` set by hand). Watch the Budget panel for a week, then switch `share.mode` to `on` if the numbers look right.

**What you see.** The Factory tab has a **Budget** panel between "Needs you" and the board: each account window with its percent used, reset time, the age of the reading and the reserve threshold, then this week's spend by model family, with its share where a rate is known (and "rate learned from N runs" once it is learned). Everything in it is an estimate. Health reads "Paused" (a hold) or "Waiting for budget" when those apply. `factory status` prints the same figures as `account:` and `this week:` lines, and during a hold it says in one sentence why the factory paused itself and what ends that: the time of the next check, or what to fix before `factory resume`.

**The launchd job.** `factory launchd "$F" install` writes a small launcher to `~/.claude/product-backlog-factory/tick-v1.py` (the number is the launcher's version, so a job pointing at an older one is reported) and points the job at it, so the job no longer breaks when the plugin upgrades. The launcher runs the copy of `backlog.py` the job was installed from if it lies outside the plugin cache (a clone or a working tree stays pinned), and otherwise the highest version in the plugin cache. It prints the copy it chose when that changes. **A job installed by 0.13.0 must be installed again** with `factory launchd "$F" install`; `factory doctor` says so. Changing `tickMinutes` also needs a re-install.

**`factory doctor`** runs six checks, and with valid settings the front half's lines after `config`, the Telegram lines after `usage`, and the build's lines (`sandbox`, `gh`, `remote`, `verify`, `main`, `job`, `workspace`; see [Execution](#execution)), and prints each as ok, note or FAIL. It exits 1 when any line is not ok. None of the lines starts a model unless you pass `--probe`.

| Check | Looks at |
|---|---|
| `claude` | The command is found and answers `--version`. |
| `api-key` | `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` or `apiKeyHelper` set in `~/.claude/settings.json`, the project's `.claude/settings.json` or `.claude/settings.local.json` fails the check, and so do `CLAUDE_CODE_USE_BEDROCK`, `CLAUDE_CODE_USE_VERTEX`, `CLAUDE_CODE_USE_FOUNDRY` and `ANTHROPIC_BASE_URL` in the project's `.claude/settings.json` (a run would not use the subscription). A lean run does not load the other two files, but a key there still fails, to remove the doubt. A key in your shell is only noted: runs remove it. |
| `config` | The factory's settings are valid. |
| `stages` | Always ok: one line with each stage and its mode, such as `prioritize report, select on, groom report, triage report, questions report`. While `stages.build.instructions` is `edit`, build's entry reads `build <mode>, instructions edit`. |
| `goals` | Shown only when it fails: prioritise is not off and the outcome goals (`docs/backlog/outcome-goals.md`) are empty, so it will not run. |
| `git` | Shown only when it fails: a stage is not off and `git` is not on the launchd job's `PATH`. The stages read the history with it and the launcher commits with it. |
| `launchd` | The job is installed by this version, loaded, pointing at the launcher and a usable `backlog.py`, with an interval equal to `tickMinutes`. |
| `login` | The last probe's result and when the login expires; fails while the factory is on hold. With `--probe` it starts one real run now, without waiting for the run slot, with the launchd job's `PATH` and `HOME` (so it cannot pass on a login the job does not have), and records the result and the meter reading as a tick's probe does. While a tick is running it records the meter reading only, and says the state was not recorded. |
| `usage` | The meter's windows, and whether extra usage is off (nothing is said when the CLI did not report it). Fails when the last probe passed but returned no usage reading: the account reserve is not being enforced. |
| `telegram` | Shown when this project has `notify.telegram` on or a bot is set up on the computer. The bot's name, whether the reader job is loaded, refused sends and the last send and read errors, and "no read for N minutes" (or "no read yet") when Telegram is on, a bot is set up and no read has worked for too long. Fails when the secret file is damaged or readable by others, when Telegram is on with no bot set up, when Telegram is on and the reader job is installed but broken or keeps ending, when Telegram is on, the reader job is installed and no read has worked for 15 minutes, or when Telegram no longer accepts the token. Without the job installed, ticks read, and three tick intervals with no read is only a note. One failed run of a reader job that is running again is only a note. The reader job's own read errors count only while the job is installed. See [Telegram](#telegram). |
| `stop-everywhere` | Shown, and failing, while a stop for every factory on this computer is set (Telegram's `/stop`). `factory resume` ends it. |

## How it differs from `product-backlog`

| | `product-backlog` | `new-product-backlog` |
|---|---|---|
| Storage | `docs/backlog/product-backlog.md`, markdown table | `docs/backlog/product-backlog.json`, schema-validated |
| Status model | Section position (In-Progress / Pending / Shipped) | `status` enum field (`new`/`pending`/`shipped`/`discarded`) |
| Priority | Not tracked | `priority` enum field, required |
| Dependencies | Not tracked | `dependencies`, referential-integrity checked, cycle-free |
| Writer | Direct markdown edits (targeted, never full overwrite) | Python CLI / server only — never hand-edited |
| Browsing UI | Read-only HTML dashboard (file picker) | Live localhost HTML **editor** (add/edit/delete/filter/search) |
| Discard semantics | No discard state; rows just don't move | Explicit `discarded` status, kept for history |

---

# backlog-helpers (template skills for executing the backlog)

`templates/backlog-helpers/` holds seven project-level skills that keep the `new-product-backlog` store in order and take its items **all the way to shipped**: `add-to-backlog`, `backlog-analyzer` (what the editor's **Groom** option runs), `auto-prioritize` (what the editor's **Auto-prioritize** button runs), `semiauto-backlog-execution`, `no-research-backlog-execution`, `pr-from-backlog`, and `master-backlog-executor`.

They are **templates, not plugin skills**. Installing the plugin does not turn them on. They live in each project's `.claude/skills/`, and the project is described once in `.claude/backlog-helpers.yml` (test commands, push policy, deploy steps, and so on). They read and write the backlog only through this plugin's CLI.

**`/backlog-setup`** (one of the plugin's own skills) installs them, fills in the profile with you, and upgrades them later without overwriting a copy you have changed. See [Setting up a project](#setting-up-a-project-instructions-for-claude-code) above, and [templates/backlog-helpers/README.md](templates/backlog-helpers/README.md) for the skills and the profile.

## Repo layout

```
product-backlog-skill/
├── .claude-plugin/
│   ├── plugin.json
│   └── marketplace.json
├── skills/
│   ├── backlog-setup/
│   │   ├── SKILL.md                      # install, upgrade and check a project's backlog tooling
│   │   └── scripts/
│   │       └── setup.py                  # inspect / install / record / goals (JSON out)
│   ├── product-backlog/
│   │   ├── SKILL.md
│   │   ├── scripts/
│   │   │   └── backlog_helper.py
│   │   └── templates/
│   │       └── product-backlog.html      # the dashboard template
│   └── new-product-backlog/
│       ├── SKILL.md
│       ├── schema/
│       │   └── product-backlog.schema.json
│       ├── scripts/
│       │   ├── core.py                   # data model, validation, mutations
│       │   ├── backlog.py                # CLI (init/add/edit/discard/rm/get/list/find/validate/serve/prioritize-*…)
│       │   ├── prioritize.py             # auto-prioritize: bucketing, proposal, learnings, outcome goals
│       │   ├── gitsync.py                # the editor's batched, path-limited commits
│       │   ├── factory.py                # the factory launcher
│       │   ├── factory_store.py          # config, state, stop switch, lock
│       │   ├── factory_settings.py       # the settings tab: every setting's name, help and control, and its save
│       │   ├── factory_events.py         # event log
│       │   ├── factory_windows.py        # blackout windows
│       │   ├── factory_runner.py         # one headless run
│       │   ├── factory_install.py        # launchd job and doctor
│       │   ├── factory_machine.py        # the run slot and usage meter shared by every factory on the computer
│       │   ├── factory_governor.py       # the meter, ledger, rate, reserve and share checks, holds
│       │   ├── factory_stages.py         # the front half's registries, the prioritise job, the groom stage
│       │   ├── factory_triage.py         # the triage stage and its route table
│       │   ├── factory_doors.py          # the one-way-door check and the built-in doors
│       │   ├── factory_asks.py           # what a pull request asks of you: concerns, sentences, order
│       │   ├── factory_intake.py         # daily selection, closing finished items, groom memory, the review
│       │   ├── factory_jobs.py           # runs that belong to no item (the daily prioritisation, the weekly note)
│       │   ├── factory_note.py           # the weekly note: what it counts, its run, its file, what you do with it
│       │   ├── factory_questions.py      # the questions and screen stages
│       │   ├── factory_wireframe.py      # the drawing stage, approving a drawing, asking for changes or for a mock page
│       │   ├── factory_mock.py           # the check of a mock page, and where it is kept
│       │   ├── factory_decisions.py      # decisions: building, settling, leaving decide, the brief's sections
│       │   ├── factory_precedents.py     # the committed precedents file
│       │   ├── factory_telegram.py       # the Telegram secret, client, reader lock and reader loop
│       │   ├── factory_telegram_setup.py # Telegram set-up, the live test, telegram status
│       │   ├── factory_notify.py         # what is sent to Telegram: texts, quiet hours, the digest
│       │   ├── factory_build.py          # the build stage: settings, protected paths, checks on the branch
│       │   ├── factory_noticed.py        # what a build or a review noticed: the checks, and adding it to the backlog
│       │   ├── factory_risk.py           # merging by risk: the review's rating, what raises it, the limit
│       │   ├── factory_deploy.py         # what a merge started on GitHub, and when merging goes on
│       │   ├── factory_settle.py         # a project where the factory accepts its own suggestions
│       │   ├── factory_steps.py          # the steps only the operator can do: the checks, the acts, what waits
│       │   ├── factory_verify.py         # the verify stage: the commands, two passes
│       │   ├── factory_review.py         # the review stage and its diff file
│       │   ├── factory_merge.py          # pull requests: the gates, the text, the merge step, local main
│       │   ├── factory_workspace.py      # work folders, copies, checkouts, the sweep
│       │   ├── factory_exec.py           # commands in the sandbox, the sandbox profile
│       │   ├── factory_git.py            # every git and gh call
│       │   ├── factory_hooks/            # no_push.py: the build's push hook
│       │   ├── factory_prompts/          # prioritize.md, groom.md, triage.md, questions.md, screen.md, wireframe.md, mock.md, note.md, build.md, build_full.md, review.md, voice.md, instructions_notes.md, instructions_edit.md, noticed.md, your_steps.md, risk.md, settles.md
│       │   ├── mdview.py                 # markdown → read-only HTML for artifact links
│       │   └── server.py                 # localhost HTTP API backing the editor
│       └── templates/
│           └── editor.html               # the live editor
├── templates/
│   └── backlog-helpers/                  # copy-into-your-project execution skills
│       ├── README.md
│       └── .claude/
│           ├── backlog-helpers.yml       # per-project profile template
│           └── skills/                   # add-to-backlog, backlog-analyzer, auto-prioritize, *-backlog-execution, …
├── tests/
│   ├── fake_telegram.py                  # a local stand-in for Telegram; no test reaches the real one
│   └── fixtures/build_sandbox/           # the kit that measures the build's sandbox again, by hand
├── LICENSE
└── README.md
```

## License

MIT — see [LICENSE](LICENSE).

## Contributing

Issues and PRs welcome. The skill is intentionally small; if you'd like to extend it (per-quarter file rotation, owner column, integration with Linear/Jira/etc.), please open an issue first to discuss the shape of the change.
