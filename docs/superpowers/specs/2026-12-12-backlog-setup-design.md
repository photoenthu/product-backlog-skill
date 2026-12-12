# `backlog-setup`: one command to install, upgrade and check a project's backlog tooling

Date: 2026-12-12. Release: 0.12.0. Handoff: `docs/superpowers/handoffs/2026-12-12-backlog-init.md`.

## Problem

Setting up a project for the backlog helpers is manual today. The user runs two `cp`
snippets from `templates/backlog-helpers/README.md`, then pastes an eight-step prompt
into Claude to fill in `.claude/backlog-helpers.yml`. Upgrading is the same `cp -R`,
which silently overwrites any skill copy the project has made its own. Nothing records
what was installed, so "is this copy out of date, or edited?" has no cheap answer, and
an agent pointed at the GitHub repo finds no instructions addressed to it.

## Decisions (from the brainstorm with the maintainer)

| # | Question | Decision |
|---|---|---|
| 1 | Which agents? | **Claude Code only.** The README promises nothing to other agents. |
| 2 | Plugin required? | **Plugin preferred, clone supported.** From a clone, set-up writes `backlog.cli_path`. |
| 3 | Form | **A plugin skill with its own stdlib script.** `skills/backlog-setup/`. Not `backlog.py` subcommands. |
| 4 | A copy that differs from the template | **Read both and propose; edit only on approval.** Project-specific instructions are never overridden. Local-only files are never touched. |
| 5 | Memory between runs | **A committed record file**, `.claude/backlog-helpers.lock.json`, with per-file SHA-256s. |
| 6 | A second run | **Same command for first-time set-up, upgrade and health check.** Quiet when there is nothing to do. |
| 7 | An existing profile | **Fill gaps, don't revisit answers.** Re-run the verification commands and report failures. Optional blocks are offered, never forced. |
| 8 | The paste-in prompt | **Moves into the skill**; the README points to it. |
| 9 | The markdown backlog | **Detect and mention.** No migration. |
| 10 | How an agent finds this | **A section near the top of the root `README.md`**, addressed to Claude Code. |
| 11 | Where a clone lives | **`~/.claude/product-backlog-skill`**, written into `cli_path` as `$HOME/...`. |
| — | The editor | Set-up does not start it. The report gives the command, says it commits its own edits, and mentions `--no-commit`. |
| — | `superpowers` missing | A warning, not a blocker. |

The name is `backlog-setup`, so it cannot be confused with `backlog.py init`.

## Components

```
skills/backlog-setup/
  SKILL.md            # the reasoning half: review, interview, report
  scripts/setup.py    # the deterministic half: inspect, install, record, goals
```

`setup.py` is pure stdlib. It finds the repo it belongs to from its own resolved location
(`Path(__file__).resolve().parents[3]`), so the same file works from the plugin cache, a
clone, or the maintainer's working tree. From there:

- templates: `<repo>/templates/backlog-helpers/.claude/`
- CLI: `<repo>/skills/new-product-backlog/scripts/backlog.py`
- version: `<repo>/.claude-plugin/plugin.json` → `version`

It imports `prioritize` from the CLI's folder for `goals_path`, `read_goals` and
`write_goals`, so the goals file has one owner. It calls `backlog.py` as a subprocess for
`init` and `validate`, so the store has one writer.

Nothing changes in `backlog.py` (its `__version__` stays `1.1`) or in the seven template
skills. The profile template's comments change: `cli_path` may use `$HOME`, and "fill this
in first" points to `/backlog-setup`.

## `setup.py` interface

Every subcommand takes the project root first, like `backlog.py` takes the backlog path.
Exit 0 on success, 1 on a refusal or error (message on stderr).

| Command | Writes? | Does |
|---|---|---|
| `inspect <root>` | never | Prints one JSON object describing the project (below). |
| `install <root> [--skill NAME]…` | yes | Copies `missing` and `outdated` skills, the profile if absent, creates the specs and plans folders and the backlog store if absent, records `current` and `kept` skills. Refuses a named skill whose state is `review`. |
| `record <root> --skill NAME [--expect HASH]` | yes | Records a skill's copy as it stands now. Called after a review, whatever its outcome. With `--expect` (the skill's `templateHash` from `inspect`) it refuses if the template changed since it was read. |
| `goals <root> [--replace \| --decline]` | yes | Reads the goals text on stdin and writes it with `prioritize.write_goals`, creating the store's folder if needed. Refuses empty text, and refuses to overwrite goals that have text unless `--replace`. `--decline` instead records `"goals": "declined"` in the record; writing goals later removes it. |

`install` prints `{"changed": [...], "skipped": [{"name", "reason"}]}`: one line per change
made, and each skill left alone because it needs review. `install` with no `--skill` acts
on every skill. Run twice in a row, it writes nothing the
second time: the record is rewritten only when its content changes, and holds no
timestamps that move on their own.

### Skill states

For each of the seven skills, the script compares three hash sets over the skill's
**template paths** (every file the template has for that skill, ignoring `__pycache__`
and `.DS_Store`): the local copy now (L), the record (L_R and T_R, the local and template
hashes when it was last recorded), and the template now (T).

| Case | Condition | State | `install` |
|---|---|---|---|
| 1 | no `SKILL.md` locally | `missing` | copies it |
| 2 | L == T | `current` | records it if unrecorded or stale |
| 3 | no record, L ≠ T | `review` (`reason: unrecorded`) | refuses |
| 4 | L == L_R, T == T_R | `kept` | nothing |
| 5 | L == L_R, T ≠ T_R, L_R == T_R | `outdated` | replaces the template paths |
| 6 | L == L_R, T ≠ T_R, L_R ≠ T_R | `review` (`reason: template-changed`) | refuses |
| 7 | L ≠ L_R, T == T_R | `kept` (`editedSinceRecord: true`) | re-records it |
| 8 | L ≠ L_R, T ≠ T_R | `review` (`reason: edited-and-template-changed`) | refuses |

Cases are checked in that order. Case 7 needs no review: the template has not moved, so
there is nothing to bring in. Re-recording it means a later template change is compared
against the copy as the user left it.

**Local-only files** (present locally, not a template path) are listed per skill and
never read for state, written or deleted. A replacement (case 5) overwrites template paths
only. A file the template dropped is left where it is.

### The record

`.claude/backlog-helpers.lock.json`, committed with the project:

```json
{
  "schema": 1,
  "skills": {
    "pr-from-backlog": {
      "how": "copied",
      "version": "0.12.0",
      "local": {"SKILL.md": "<sha256>"},
      "template": {"SKILL.md": "<sha256>"}
    }
  }
}
```

`how` is `copied` when local equalled the template at recording time, else `reviewed`.
`version` is the plugin version that recorded it. Written atomically (temp file and
`os.replace`), keys sorted, two-space indent, trailing newline.

### `inspect` output

```json
{
  "version": "0.12.0",
  "source": {"repo": "/abs/path", "kind": "plugin-cache" | "clone"},
  "cli": {
    "path": "/abs/.../backlog.py",
    "profileValue": "",
    "action": "none" | "write" | "fix",
    "recommended": "$HOME/.claude/product-backlog-skill/skills/new-product-backlog/scripts/backlog.py",
    "machineSpecific": false
  },
  "prerequisites": {"productBacklogPlugin": true, "superpowers": true, "frontendDesign": false},
  "skills": [
    {"name": "pr-from-backlog", "state": "review", "reason": "unrecorded",
     "editedSinceRecord": false, "recorded": false, "templateHash": "<sha256>", "recordedVersion": null, "localOnly": ["scripts/trading_hours_gate.py"]}
  ],
  "profile": {"path": ".claude/backlog-helpers.yml", "exists": true,
              "todoFields": ["project.name"], "missingBlocks": ["prioritization"],
              "commentsInBlocks": []},
  "store": {"path": "docs/backlog/product-backlog.json", "exists": true, "valid": true, "error": ""},
  "goals": {"path": "docs/backlog/outcome-goals.md", "hasText": false, "declined": false},
  "folders": {"specs": {"path": "docs/superpowers/specs", "exists": true},
              "plans": {"path": "docs/superpowers/plans", "exists": false}},
  "markdownBacklog": {"path": "docs/backlog/product-backlog.md", "exists": false},
  "record": {"path": ".claude/backlog-helpers.lock.json", "exists": true},
  "uncommitted": [".claude/backlog-helpers.yml"],
  "nothingToDo": false
}
```

Paths inside the project are relative to the root.

- **`source.kind`** is `plugin-cache` when the repo sits under
  `~/.claude/plugins/cache/product-backlog-skill/product-backlog/`, else `clone`.
- **`cli.action`**: `fix` when the profile sets `cli_path` and it does not resolve to a file
  (after expanding `$HOME` and `~`); `none` when it is set and resolves, or when it is empty
  and a plugin-cache CLI exists; else `write`. `recommended` is the CLI path with the home
  folder written as `$HOME` (an absolute path outside home), and empty when `source.kind`
  is `plugin-cache`. `machineSpecific` judges the path the profile holds (or, before one is
  written and `action` is not `none`, the one set-up would write): true unless empty or the
  documented clone location (`$HOME`, `${HOME}` or `~` form).
- **`prerequisites`** come from `~/.claude/plugins/installed_plugins.json` (keys starting
  `product-backlog@`, `superpowers@`, `frontend-design@`). A missing or unreadable file
  means all false.
- **`profile`** is read as text. A top-level block is a line matching `^[A-Za-z_]+:`.
  `missingBlocks` is the template's blocks less the profile's. `todoFields` are lines
  whose value is exactly `TODO` (quoted or not), named `block.key`. `commentsInBlocks`
  names each key whose `|` or `>` block value holds a line starting with `#`: YAML keeps
  that line as part of the value, which is how a template example indented under a key
  ends up inside the instructions (found in the trials).
- **Profile scalars** (`backlog.cli_path`, `backlog.path`, `artifacts.specs_dir`,
  `artifacts.plans_dir`) are read with a line reader: the indented `key:` line under the
  named top-level block, value quoted or bare, trailing comment dropped. If a value cannot be
  read, the template default is used.
- **`store.path`** is `backlog.path` from the profile, else `docs/backlog/product-backlog.json`
  (what `backlog.py default-path --root <root>` gives). `valid` is null when the store does
  not exist.
- **`recorded`** (per skill) is true when the record already holds what `install` would
  write for it: for `current`, an entry whose local and template hashes both equal the
  template; for `kept`, any entry unless `editedSinceRecord`. Else false. A changed plugin
  version alone does not make an entry stale.
- **`uncommitted`** lists set-up's own paths (profile, record, the seven skill folders, store,
  goals, specs and plans folders) that `git status` shows as untracked or changed, so a
  run that ends without a commit is noticed on the next run. Other files are never listed.
- **`nothingToDo`** is true when every skill is `current` or `kept` and recorded, the
  profile exists with no `todoFields` and no `commentsInBlocks`, `cli.action` is `none`, the
  store is valid, the goals have text or were declined, and both folders exist. Missing
  optional blocks and the markdown backlog do not count. (An earlier draft counted empty
  goals so that a user who declined would be asked every run; the trials showed that this
  makes a set-up project never quiet, so a decline is now recorded.)

The root must be a git work tree. If it is not, every subcommand exits 1 with
"not a git repository", and the skill asks the user whether to run `git init`.

## The skill's flow

`SKILL.md` locates the script (the skill's own folder when run as a plugin skill;
`$HOME/.claude/product-backlog-skill/skills/backlog-setup/scripts/setup.py` from a clone)
and the root (`git rev-parse --show-toplevel`), then:

1. **Inspect** and tell the user in a few plain lines what is already there.
2. **Prerequisites.** Name what is missing. For `superpowers`, give the two `/plugin`
   commands and carry on.
3. **Install** with no `--skill`. Report what was copied.
4. **Review** each skill in state `review`, one at a time. Read the local copy and the
   template, both fully. Sort each difference as:
   - *project-specific*: knowledge of this project (its research sources, deploy steps,
     gates, modes, accounts). Kept, never edited.
   - *a generic improvement the template has*: proposed, written in the local copy's own
     terms and section structure.
   - *a generic improvement the local copy has*: reported as a possible upstream change.

   Rules: never replace the file wholesale; never port a template step that would read the
   profile in place of an instruction the local copy already states (a pre-profile copy's
   inline deploy steps stay authoritative); never touch local-only files. Show each proposed
   change, apply only those approved, then run `record --skill NAME --expect <templateHash>`. "Nothing worth
   porting" is a valid outcome and is recorded the same way.
5. **Profile.** If the profile was copied this run or has `todoFields`, run the walkthrough
   (the former paste-in prompt): explore the repo, ask in one batch only what could not be
   found, write the fields that can be justified, fill `impact_surfaces` from what was
   found, add `research` only for a real domain, leave unknowns empty. An existing profile
   with no `TODO` fields is not interviewed: its empty fields are taken as deliberate.
   Either way: set `cli_path` when `cli.action` is `write` (and ask before changing it when
   `fix`); offer each missing optional block once; never change a filled value unasked.
6. **Goals.** If the goals have no text, ask for them in the step-5 batch (or alone when
   there is no interview). Write them through `setup.py goals`, in the user's words: tidy
   the formatting, never add, drop or sharpen a goal. If the user gives none, leave the
   file out and run `goals --decline`, so later runs don't ask again.
7. **Verify.** Run every non-empty `verification` command and show the result. In a new
   profile, a command that does not run is fixed or emptied before it is kept. In an
   existing profile, a failing command is reported and left as it is.
8. **Finish.** Run `install` again (creates folders the walkthrough renamed, and is
   otherwise a no-op), then `inspect`. Report: what was done; what was left empty and why;
   skills kept with local changes; upstream suggestions; a machine-specific `cli_path`
   warning; the markdown backlog if present; how to start the editor (`backlog.py serve`,
   which commits its own edits; `--no-commit` turns that off); which skill to reach for
   first. List the files set-up changed and ask whether to commit them, by explicit path,
   following `project.push_policy` for the push.

When the first `inspect` says `nothingToDo` and no skill needs review, the run is steps 1,
7 and a one-line "nothing to do" report.

## Documentation

- **Root `README.md`**: a section near the top, "Setting up a project (instructions for
  Claude Code)": check for the plugin; if absent, ask the user to type the two `/plugin`
  commands, or clone to `~/.claude/product-backlog-skill`; then run `/backlog-setup`, or
  read and follow `skills/backlog-setup/SKILL.md` from the clone (raw URL given). It says
  the session cannot run `/plugin` itself. The backlog-helpers section and the repo layout
  name the new skill.
- **`templates/backlog-helpers/README.md`**: "Install into a project" and "Setting up a new
  project" become one short section pointing to `/backlog-setup`, with a warning not to
  `cp -R` over existing copies. The paste-in prompt is removed.
- **Profile template**: the two comment changes above.
- **`plugin.json`** description and **`CLAUDE.md`**: name the skill and its rules (the
  record format is owned by `setup.py`; the state table has a test).

## Testing

`tests/backlog_setup_test.py`, unittest, stdlib. Each test builds a fake repo in a temp
folder by copying `skills/backlog-setup`, `skills/new-product-backlog`, `templates/` and
`.claude-plugin/` from this checkout, so a test can change a template without touching the
real one. `HOME` is set to a temp folder for every subprocess. Destination projects are
temp git repos.

Covered: `inspect` on an empty repo; a fresh `install` (all skills `current`, profile
copied, store created and valid, folders made, record written); a second `install` writes
nothing (record bytes and mtime unchanged); each of the eight state cases; `install`
refusing a `review` skill named with `--skill`; a replacement leaving local-only files
alone; `record` after a review turning `review` into `kept`; the profile text reader
(`todoFields`, `missingBlocks`, scalars, comments); `cli.action` and `recommended` for
plugin-cache, documented-clone and elsewhere locations; prerequisites from a fake
`installed_plugins.json`; `goals` writing through `prioritize`; markdown backlog
detection; `nothingToDo` after a complete set-up; the not-a-git-repo refusal.

The four existing suites keep passing. The frontmatter test covers the new `SKILL.md`.

**Trial** (required by `CLAUDE.md`): fresh subagents run the skill on throwaway repos,
with scripted user answers, in four starting states: empty; half-installed (some skills
copied with `cp -R`, one edited, a profile with `TODO`s); complete (expect "nothing to
do"); and a pre-profile copy of a real project-specific skill (expect project-specific
sections kept and only generic improvements proposed).

## Out of scope

Support for agents other than Claude Code; migrating a markdown backlog; moving a
project's inline instructions into the profile; deleting files the template has dropped;
starting the editor.
