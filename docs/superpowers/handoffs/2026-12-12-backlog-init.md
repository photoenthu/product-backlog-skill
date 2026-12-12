# Handoff: a `backlog-init` set-up process

Written 2026-12-12 for the session that will design and build this. Nothing has
been designed or built yet. The repo is clean at `acb0dbd` (version 0.11.0), level
with `origin/main`.

Start with `superpowers:brainstorming`. The open questions below are for the
maintainer to answer, not for you to settle alone.

## The request, in the maintainer's words

> I now want to create an initialization process for this project. When someone
> downloads this, I want a backlog-init type of command that will inspect the
> destination project to see what is already installed, will install the remaining
> skills from the templates folder, walks through with the user in terms of project
> goals and other initialization settings in backlog-helpers.yml, and basically
> make sure the user is all set. The github repo readme etc should be updated
> accordingly so that if the end user uses Claude or other AI coding agents and
> asks to configure the backlog from this github repo, the agent will know what
> to do.

So there are four jobs:

1. **Inspect** the destination project: what is already there.
2. **Install** whatever template skills are missing.
3. **Walk the user through** the outcome goals and the settings in
   `.claude/backlog-helpers.yml`.
4. **Document** it so that an AI agent pointed at this GitHub repo and told
   "configure the backlog from this" knows what to do. That agent may be Claude
   Code or another coding agent.

## What set-up looks like today

All of it is manual, and described in `templates/backlog-helpers/README.md`:

- **Prerequisites** (lines 30-37): Claude Code, the `product-backlog` plugin, the
  `superpowers` plugin, and optionally `frontend-design`.
- **Install into a project** (lines 41-66): two shell snippets that `cp -R` the
  seven skills into the project's `.claude/skills/` and `cp -n` the profile. One
  copies from the plugin cache, the other from a fresh clone.
- **Setting up a new project** (lines 70-155): an eight-step prompt the user
  pastes into Claude. It explores the repo, asks the user what it could not find
  out, fills in the profile, creates the artifact folders, writes the goals and
  runs every verification command it wrote down. This prompt is most of what the
  walkthrough has to do. Read it before designing anything; the new process
  should replace it or call it, not sit beside it as a second version.

The root `README.md` covers installing the plugin (lines 94-110) and points to the
templates README (lines 257-263). It has no section addressed to an agent.

## Facts that constrain the design

Each of these was checked in the code on 2026-12-12.

- **`backlog.py init` already exists.** It creates an empty backlog JSON. The new
  thing needs a name that does not collide with it or get confused with it.
- **The plugin has no `commands/` folder.** It ships two skills,
  `skills/product-backlog` (the older markdown one) and `skills/new-product-backlog`.
  Everything users invoke by name today is a skill.
- **The seven template skills are copy-in, not plugin skills**, and must stay under
  the `.claude/` layout. `CLAUDE.md` explains why: two of them
  (`backlog-analyzer`, `master-backlog-executor`) resolve their bundled scripts at
  `<git-root>/.claude/skills/<skill>/scripts/`.
- **Every template skill finds the CLI at**
  `~/.claude/plugins/cache/product-backlog-skill/product-backlog/*/skills/new-product-backlog/scripts/backlog.py`,
  unless the profile sets `backlog.cli_path`. A user with no plugin install (a
  clone, a symlink, another agent) has nothing at that path, so set-up must either
  set `backlog.cli_path` or tell them plainly.
- **No code in this repo parses the profile.** The suite is pure stdlib and Python
  has no YAML parser in the stdlib. The skills read the YAML as text, and
  `prioritize-propose` takes the profile's values as flags (`--critical-max` and
  so on). A deterministic script that needs to read or write the profile has to
  work without a YAML library, or the reading and writing stays with the agent.
- **Copied skills carry no version stamp.** Nothing in a project's
  `.claude/skills/` says which plugin version it came from. "Is this copy out of
  date?" can only be answered today by comparing file contents with the source.
- **The profile is never overwritten on upgrade** (`cp -n`), so a block added to
  the template later, such as `prioritization:`, is missing from older profiles.
  Every such block is optional, with defaults.
- **Outcome goals live in `outcome-goals.md` beside the backlog JSON.**
  `prioritize.py` owns that path and format (`goals_path`, `read_goals`,
  `write_goals`). Only the server's route writes it today; there is no CLI command
  for it. Standing rule, already in the docs: write the goals in the user's own
  words and never draft goals for them.
- **`serve` now commits the editor's own edits** in whatever project it runs in.
  A set-up process that starts the editor, or tells the user to, should say so and
  mention `--no-commit`.
- **`tests/skill_frontmatter_test.py` checks the frontmatter of every `SKILL.md`**
  under `skills/` and the templates. A new skill is covered as soon as it exists.
- **`tests/backlog_helpers_templates_test.py`** runs the template scripts against
  the real CLI. It is the model for testing anything new in `templates/`.

## Questions to put to the maintainer

Ask one at a time. Where I have a view, it is marked as mine; none of these was
discussed with the maintainer.

1. **What form does it take?** A plugin skill, a plugin slash command, a CLI
   subcommand, or a script plus a skill. My view: this repo's pattern is "the AI
   reasons, the code decides", so a stdlib script that inspects and copies, with
   JSON output, driven by a skill that does the interview. The script is also the
   only part another agent can run without the plugin system.
2. **What does "other AI coding agents" cover?** The skills live in
   `.claude/skills/` and call `superpowers` skills, both specific to Claude Code.
   Either other agents get the backlog store, the CLI and the editor only, or the
   execution skills are meant to work for them too. That decides how much the
   README promises.
3. **Where does the CLI live for someone without the plugin?** A clone in a known
   place with `backlog.cli_path` set, or a copy vendored into the project.
4. **What counts as "already installed"?** Candidates: the plugin itself;
   `superpowers`; each of the seven skills, and whether each copy is current,
   stale or locally edited; the profile, its `TODO` fields and its missing blocks;
   the backlog JSON and whether it validates; `outcome-goals.md`; the specs and
   plans folders.
5. **What happens to a skill copy the user has edited?** Overwrite, skip, or show
   the difference and ask.
6. **Is a second run an upgrade?** My view: yes. Make it idempotent, so the same
   command is first-time set-up, a health check and the upgrade path, and report
   "nothing to do" when that is true.
7. **Should copied skills get a version stamp**, so staleness is cheap to detect?
8. **Does the paste-in prompt in the templates README go away**, or stay as the
   route for people who cannot run the new process?
9. **Does the older markdown backlog (`skills/product-backlog`) figure in this?**
   A project may already have `product-backlog.md`. My view: detect and mention
   it, and leave migration out of scope.
10. **How does an agent reading the GitHub repo find the instructions?** A section
    near the top of `README.md`, an `AGENTS.md`, or both.

## Rules of this repo that apply

`CLAUDE.md` is the authority; these are the ones this work will run into.

- Commit straight to `main`, no branches or PRs. Run all four test suites, read
  the result, then commit and push. Pushing needs no confirmation.
- Any change to skill behaviour is a release: bump the three version fields
  together (`plugin.json`, and two in `marketplace.json`) and run the sync check.
  This would be 0.12.0.
- If a subcommand or flag is added to `backlog.py`, bump its own `__version__`
  (now `1.1`). `SKILL.md`, `README.md` and `test_version_flag` all quote it.
- Python is the only writer of `product-backlog.json`. Pure stdlib on both sides.
- Trial a new or changed skill with a fresh subagent on a throwaway repo before
  releasing, with `backlog.cli_path` pointed at this checkout. For this feature,
  trial at least three starting states: an empty repo, a half-installed one, and
  one that is already complete.
- This machine has no plugin-cache install, and the working tree is served live
  to the maintainer's running editors. The memory note `live-symlinked-skill`
  has the details; read it before touching `editor.html` or a server route.

## Where to look

| For | Read |
|---|---|
| Today's install and set-up text | `templates/backlog-helpers/README.md` |
| The settings the walkthrough covers | `templates/backlog-helpers/.claude/backlog-helpers.yml` |
| How a skill locates the CLI and the profile | `templates/backlog-helpers/.claude/skills/auto-prioritize/SKILL.md`, Step 1 |
| A template skill with a bundled script | `templates/backlog-helpers/.claude/skills/master-backlog-executor/` |
| Goals file handling | `skills/new-product-backlog/scripts/prioritize.py` |
| The last feature's spec and plan, as a model | `docs/superpowers/specs/2026-12-05-auto-prioritize-design.md`, `docs/superpowers/plans/2026-12-05-auto-prioritize.md` |

## Done means

- Someone with a fresh project can run one thing and end with the skills in place,
  a profile that is true for their repo, goals written in their words, a valid
  backlog store, and a short report of what was done and what was left empty.
- Running it again on that project changes nothing and says so.
- An agent given only the GitHub URL and "set up the backlog for this project" can
  follow the README to the same result.
- Tests cover the deterministic part, a fresh-agent trial has covered the rest,
  the docs match the behaviour, and the release is pushed.
