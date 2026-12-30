---
name: backlog-setup
description: Use when a project needs the product-backlog tooling set up, upgraded or checked. Installs the seven backlog-helpers template skills into the project's .claude/skills/, fills in .claude/backlog-helpers.yml by exploring the repo and asking only what it cannot find out, records the operator's outcome goals in their own words, creates the JSON backlog store, offers to install the backlog factory, and reports what was done and what was left empty. Running it again is the upgrade and the health check, and says "nothing to do" when that is true. A skill copy the project has changed is never overwritten; set-up reads it beside the template and proposes only generic improvements, keeping every project-specific instruction. Triggers include "/backlog-setup", "set up the backlog", "configure the backlog from this repo", "set up the backlog from github.com/photoenthu/product-backlog-skill", "install the backlog helpers", "upgrade the backlog skills", "set up the factory", "install the factory" and "check my backlog setup". Not for adding items (add-to-backlog) or ranking them (auto-prioritize).
---

# Backlog set-up

One command that leaves a project ready to use the backlog: the seven template skills in
`.claude/skills/`, a profile that is true for this repo, the outcome goals in the
operator's words, a valid backlog store, the backlog factory if they want it, and a short
report. The same command is the upgrade and the health check.

**The three rules that matter most:**

1. **Never override a project's own instructions.** A skill copy that differs from the
   template may hold years of project knowledge (how to research, how to deploy, what
   gates apply). You never replace it. You propose generic improvements, one at a time,
   and change only what the operator approves.
2. **Never invent.** Not a command, not a deploy step, not a goal. An empty field is
   safe: every skill documents its fallback. A wrong command is not: the skills will run
   it faithfully.
3. **Never start the factory without a yes in this run.** It works on its own, in the
   background, after this session has ended (Step 8).

The deterministic work (what is installed, copying, the record of what was installed) is
done by `scripts/setup.py`. You do the reasoning: the review, the interview and the report.
Don't edit `.claude/backlog-helpers.lock.json` by hand, and don't copy skills with `cp`.

## Step 0: find the script and the project

```bash
ROOT="$(git rev-parse --show-toplevel)"
```

If that fails, the folder is not a git repository. The backlog skills need one (they find
their scripts at the git root and commit their work), so ask the operator whether to run
`git init`. Don't run it without a yes.

The script is `scripts/setup.py` in this skill's own folder:

- Run as a plugin skill, it is `<this skill's base directory>/scripts/setup.py`.
- Followed from a clone, it is
  `"$HOME/.claude/product-backlog-skill/skills/backlog-setup/scripts/setup.py"` (or
  wherever the operator cloned the repo; it is beside this file).

On Windows, run these commands in Bash. Where a command says `python3`, use the first of
`python3`, `py -3` and `python` that answers `--version` with 3.9 or later, and use it for all
of them, also in a command you print for the operator. In a file that is committed (the profile's
commands) write the name the project already uses there; in a new one, the name that works here.

Below, `SETUP` stands for that path. Every subcommand takes the project root first and
prints JSON. If your shell doesn't keep variables between commands, set `ROOT` and
`SETUP` again in each one.

## Step 1: inspect

First note `git status --porcelain` as a baseline, before any other command runs (Step 7
compares against it). Then:

```bash
python3 "$SETUP" inspect "$ROOT"
```

It changes nothing. If `nothingToDo` is true, take the short path at the end of this
step. Otherwise tell the operator in a few plain lines what is already there: which
skills are installed and in what state, whether there is a profile and how complete it
is, whether there is a backlog and goals. The keys:

| Key | Meaning |
|---|---|
| `skills[]` | One entry per template skill: `state` is `missing`, `current` (same as the template), `outdated` (an untouched copy of an older template, safe to replace), `kept` (differs from the template, already reviewed, nothing new to bring in) or `review` (differs, and needs you). `reason` says why a review is due; `localOnly` lists files only this project has; `templateHash` (one hash over all of the template's files for that skill) is what Step 4 passes to `record`; `recorded` is false when `install` still has to note the copy |
| `profile` | `exists`, `todoFields` (fields still `TODO`), `missingBlocks` (optional blocks added to the template since this profile was written), `commentsInBlocks` (multi-line values that have swallowed comment lines; see Step 5) |
| `cli` | Where the backlog CLI is. `action` is `none`, `write` (set `backlog.cli_path` to `recommended`) or `fix` (the profile's `cli_path` points nowhere) |
| `prerequisites` | Whether the `product-backlog` plugin, `superpowers` and `frontend-design` are installed; on Windows also `gitBash` |
| `store`, `goals`, `folders` | The backlog JSON (`valid`), `outcome-goals.md` (`hasText`, or `declined` when the operator chose to give none; the decline is kept in the lock file), the specs and plans folders |
| `factory` | The backlog factory on this computer. `action` says what Step 8 does: `none`, `offer` (not installed here), `elsewhere` (switched on in the settings, with no job on this computer), `reinstall` (the job is out of date) or `fix` (the settings cannot be read; `error` says why). `supported` is false with a `reason` where it cannot run; `job` is `missing`, `outdated` or `current`; `modes` holds every stage that is not off, `stagesOff` and `hasVerifyCommands` say what else the settings hold; `declined` is a no from before |
| `uncommitted` | Set-up's own files (profile, lock file, the seven skills, store, goals, folders, the factory's settings) that git shows as untracked or changed. Nothing else in the project is listed |
| `markdownBacklog` | The older markdown backlog, if this project has one |
| `nothingToDo` | True when there is nothing for set-up to do |

**The short path.** When `nothingToDo` is true, run Step 7 (the health check) and give a
short report: "nothing to do", the verification results, and one line for each of these
that applies:

- a machine-specific `cli_path`;
- a missing `superpowers`;
- goals `declined` ("auto-prioritize has no goals to rank against; ask set-up to add
  them, or write them in the editor's Auto-prioritize tab");
- `missingBlocks`, by name (no question; the operator can ask for them);
- **the factory**, one of these:
  - `job` is `current`: run `factory doctor` without `--probe` (Step 8 says what `<cli>` and
    `<store>` are). When it is on, say so with any `FAIL` line; when `enabled` is false, say that
    it is installed and switched off, and how to switch it on: `factory doctor ... --probe`, then
    `factory enable ...`, as whole commands;
  - `declined`: "you chose not to have the factory here; ask for it at any time";
  - `supported` is false: its `reason`;
- `factory.supported`, `factory.builds`, `configExists`, no `error`, and `hasVerifyCommands` false: "the factory
  has no test commands, which it needs before it can build; ask set-up to add them" (no question;
  on their word run Step 8, part 2, for the build settings alone);
- `uncommitted` files: list them and offer to commit them, under the rules at the end of
  Step 9.

That is the whole run, unless the operator asked for the factory itself ("install the factory",
"set up the factory", "I changed my mind"). Then skip the report here, and do Steps 8 and 9.

## Step 2: prerequisites

- **`gitBash` is false** (only there on Windows)**:** name this first. The backlog skills'
  commands are written for the Bash of Git for Windows, and Claude Code uses it once it is
  installed. Point the operator to https://git-scm.com/downloads/win, and ask them to restart
  Claude Code afterwards. Carry on with what works, and make this the report's first line. When
  `uname` answers `MINGW...` or `MSYS...`, that Bash is there and only its folder was not found:
  say nothing about it.
- **`superpowers` missing:** the execution skills (`semiauto-backlog-execution`,
  `no-research-backlog-execution`, `pr-from-backlog`, `master-backlog-executor`) call its
  skills. Tell the operator to type `/plugin marketplace add obra/superpowers-marketplace`
  and `/plugin install superpowers@superpowers-marketplace`. You cannot run `/plugin`
  commands yourself. Carry on: the store, `add-to-backlog`, `backlog-analyzer` and
  `auto-prioritize` work without it.
- **`frontend-design` missing:** mention it as optional (used when a unit reshapes a
  user-facing surface).
- **The `product-backlog` plugin missing:** fine when you are running from a clone; Step 5
  sets `backlog.cli_path`.

## Step 3: install

```bash
python3 "$SETUP" install "$ROOT"
```

It copies every `missing` and `outdated` skill, copies the profile template if there is
no profile, creates the backlog store and the specs and plans folders if they are
missing, and updates the record. It never touches a skill in state `review` (those are
listed under `skipped`), never overwrites a profile, and never touches a file listed in
`localOnly`. Tell the operator what `changed` lists.

## Step 4: review each skill that differs

Take the skills in state `review` one at a time. For each:

1. **Read the two copies**: `$ROOT/.claude/skills/<name>/SKILL.md` and the template at
   `templates/backlog-helpers/.claude/skills/<name>/SKILL.md` in the repo the script lives
   in (`source.repo` in the inspect output), plus any script both have. Start with
   `diff -u <local> <template>`. When the copies share their structure and differ in a
   few places, read each differing region within its section. When they are structured
   differently (typically a copy written before the profile existed), read both in full.
   Note the `reason`: `unrecorded` (never reviewed), `template-changed` (reviewed before;
   the template has moved on since) or `edited-and-template-changed`.
2. **Sort every difference into one of three kinds:**
   - **Project-specific.** Knowledge of this project: its research sources and how to
     route them, its deploy steps and gates, its modes and accounts, its own scripts, its
     vocabulary. **Kept exactly as it is.** You don't edit, move, shorten or "generalize" it.
   - **A generic improvement the template has and the local copy lacks.** A step,
     safeguard or rule that would help any project (for example a pre-ship verification
     pass, asking before filing a new backlog row, a log of decisions made without asking).
     **Proposed**, written in the local copy's own terms and placed in its own section
     structure, not pasted from the template.
   - **A generic improvement the local copy has and the template lacks.** **Reported** as a
     possible upstream change to the template. Nothing is touched.
3. **Rules for proposals:**
   - Never replace the file wholesale, and never reorganize it to match the template.
   - Never port a template step that would read the profile in place of an instruction
     the local copy already states. A copy written before the profile existed keeps its
     own inline deploy steps, research routing and gates as the authority. A template
     step that conflicts with a project-specific one is reported, not applied.
   - If the local copy doesn't read the profile at all (it never mentions
     `backlog-helpers.yml`), don't add anything that reads it. A template feature that
     depends on a profile key is reported as not applicable, not proposed.
   - Never touch a file in `localOnly`.
   - Leave out differences that are only wording, ordering or formatting. A proposal may
     make a small consequential edit to the local text around it (a count, a list of
     headings) only if the proposal names that edit.
4. **Show the proposals** for that skill as a numbered list. For each one: what it adds,
   why it helps here, and where it would go. Ask which to apply (all, none, or by number).
   If there are many, group them by theme. Apply only the approved ones, by editing the
   local file in place. If there are none, say so in one line and go straight to
   recording; there is nothing to ask.
5. **Record it**, whatever the outcome, including "nothing worth porting" and "none
   approved", passing the `templateHash` that `inspect` gave for this skill:

   ```bash
   python3 "$SETUP" record "$ROOT" --skill <name> --expect <templateHash>
   ```

   That is what makes the next run quiet: the skill becomes `kept` and is not reviewed
   again until either the local copy or the template changes. If `record` refuses
   because the template changed since you read it, run `inspect` again and review the
   skill against the template as it is now.
6. **Note what the kept copy says about how this project works** when it doesn't read the
   profile: how it pushes, deploys, gates and finds the CLI. For that skill its own text
   wins over the profile. List each contradiction with the profile in the report, so the
   operator knows which one applies where.

## Step 5: the profile

`.claude/backlog-helpers.yml` is the one file the skills read for everything about this
project. **Run the interview below only if the profile was copied in Step 3 or has
`todoFields`.** An existing profile with no `TODO` fields is not interviewed: its empty
fields are taken as deliberate. Outside an interview, never change a filled-in value
unless the operator asks. In an interview, a value still at its template default (such
as `push_policy: "ask"` or `expertise: "novice"`) may be set from the operator's answers.

Whether or not you interview:

- **`cli.action` is `write`:** set `backlog.cli_path` to the `recommended` value, written
  exactly (keep `$HOME`; the skills put it inside double quotes, so the shell expands it).
  If `cli.machineSpecific` is true, the path only works on this machine; say so in the
  report.
- **`cli.action` is `fix`:** the profile's `cli_path` points nowhere. Tell the operator,
  suggest `recommended`, and change it only with their yes.
- **`profile.missingBlocks`:** offer each one once (for example `prioritization`, which
  sets the spread `auto-prioritize` keeps). Every such block is optional, with defaults.
  Copy it from the template only on a yes, comments included.
- **`profile.commentsInBlocks` is not empty:** those values have swallowed comment lines
  (see "Multi-line values" below). Remove the comment lines if you wrote that value in
  this run; otherwise report it and fix it only with a yes.

### The interview

1. **Explore first, ask second.** Before asking anything, investigate the repo and note
   what you found:
   - The project's name and one-line description (manifest, README), for `project.name`
     and `project.description`.
   - Language, package manager and build tooling (read the manifest: `package.json`,
     `pyproject.toml`, `go.mod`, `Cargo.toml`, `Gemfile` and so on).
   - The real test, lint, format-check, typecheck and build commands. Prefer what CI
     actually runs (`.github/workflows`, `.gitlab-ci.yml`, `Makefile`, the manifest's
     scripts) over what a README claims. Run at least the test command. If CI's literal
     command doesn't run on this machine (`python` where only `python3` exists, say), use
     the equivalent that does and note the difference in the report.
   - Where configuration and settings live, and how many environments there are.
   - Whether there is a UI, an admin surface or a CLI where a human sets or sees things,
     and where its code lives. This is the surface that gets missed most often, so find it
     explicitly.
   - Where persistence and migrations live.
   - Any scheduled or background work (cron, workers, queues, timers).
   - How the project logs, reports or alerts: where a human would go to see that a new
     feature works.
   - The default branch, and whether the repo looks trunk-based or PR-based.
   - Project-specific instructions already present (`CLAUDE.md`, `AGENTS.md`, existing
     skills): the profile must agree with them.
2. **Then ask, in one batch, only what you could not determine:**
   - How code gets deployed, step by concrete step (or "it doesn't; pushing is shipping").
   - How to verify that a deploy landed.
   - How to undo a deploy.
   - Times or conditions when deploying is unsafe.
   - Which paths are safety-critical: where a bug is expensive or hard to undo.
   - Whether pushes should happen automatically, after asking, or through PRs.
   - Whether the project has a real subject-matter domain where correctness is an expert
     question rather than a software question. The default is no.
   - Who gains from this project's work today, and who later (`grooming.value_context`).
   - What outcomes the project is trying to achieve, in their own words (Step 6). Skip
     this when `goals.hasText` is true.
   - Anything a fully autonomous run must never do without asking first. This goes in
     `escalation.extra_triggers`, which only `pr-from-backlog` and
     `master-backlog-executor` read; say so in the report.
   - Whether the closing checklists should be plain and jargon-free (`novice`) or may be
     terse and use project vocabulary (`expert`), for `operator.expertise`.
3. **Write the profile.** Fill in every field you can justify from what you found or were
   told. Leave a field empty rather than guess. Keep the explanatory comments. The
   `deployment`, `observability` and `grooming` fields are instructions to an agent, so
   plain sentences are fine there. "It doesn't deploy; pushing is shipping" is written as
   an empty `deployment.procedure`: that is exactly what empty means to the skills.

   **Multi-line values.** The template keeps example comments indented under some keys
   (`# e.g. |` under `procedure`, for one). YAML treats any line inside a `|` or `>` block
   as part of the value, so if you turn such a key into a block, delete the indented
   example lines under it first, or the example becomes part of the instructions. Delete
   examples only under a key you turn into a block; keep every other comment. After
   writing, run `inspect` again: `profile.commentsInBlocks` must be empty. If a YAML parser
   happens to be available (`python3 -c "import yaml"`, or `ruby -ryaml`), parse the file
   once as well.

   **When the repo and an answer disagree**, or two answers conflict (a revert step that
   an escalation trigger forbids, say), point it out and ask once. Write what the operator
   confirms; if they stand by the answer, write it and note the mismatch in the report.
4. **Fill in `impact_surfaces` carefully.** It pays off most. One entry per layer of this
   codebase a change might touch, each with a concrete `where` path and a one-line note on
   what is easy to miss there. Base it on what you found, not on a generic checklist.
5. **Research.** If the operator said yes to a domain, set `research.enabled: true` and
   write `research.procedure` as literal instructions: where the corpus lives, how to
   search it, when to commission new research and with what tool, where new output goes,
   what a citation looks like. List separately governed sub-areas in `research.scopes`. If
   they said no, leave the block as it is, switched off.

Don't modify any skill's `SKILL.md` in this step. Everything project-specific that is new
belongs in the profile.

## Step 6: the outcome goals

`auto-prioritize` ranks the backlog against what the project is trying to achieve. If
`goals.hasText` is false, ask for the goals in the Step 5 batch (or on their own when
there was no interview). Write what the operator gives you, in their words. Tidying means
formatting only: list markers, line breaks, obvious capitalisation ("i" to "I"). Never add,
drop, merge, reword or sharpen a goal.

```bash
python3 "$SETUP" goals "$ROOT" <<'GOALS'
<the operator's goals, as they gave them>
GOALS
```

`goals` refuses to overwrite goals that already have text. Pass `--replace` only when the
operator asked to replace them.

If they give none, record that, so later runs don't ask again, and say so in the report:

```bash
python3 "$SETUP" goals "$ROOT" --decline
```

**Never draft goals for them**, not even as a suggestion to edit. They can write them
later in the backlog editor's Auto-prioritize tab, or by running set-up again and asking
to add goals.

## Step 7: verify

Run every non-empty command under `verification:` (`tests`, `lint`, `format_check`,
`typecheck`, `build`, then each `extra`) once, from `$ROOT`, and show the result.

- **A profile written in this run:** a command that doesn't run is fixed or emptied
  before you keep it. A profile with a command that doesn't work is worse than an empty
  one.
- **An existing profile:** report a failing command and leave it as it is. The operator
  decides. On Windows, when it fails only because `python3` is not there and the same command
  with the name you use works, say so and offer that change. Say with it that the profile is
  committed: on a Mac or a build server of the same project the new name may be the one that is
  missing.

Compare `git status --porcelain` with the Step 1 baseline. Files the commands created (caches,
build output) are not set-up's: leave them in place, mention them in one line (a
`.gitignore` entry may be worth suggesting), and keep them out of the commit list.

## Step 8: the factory

The backlog factory works through the backlog on a schedule, also when no session is open.
This step offers it and, on a yes, sets it up. Run it after Step 7, so that only commands
that ran are proposed. `<store>` is `store.path` of `inspect`; `<cli>` is the profile's
`cli_path` (keep `$HOME`; the double quotes let the shell expand it) or, when that is empty,
`cli.path`. In a command you print for the operator, write both as full paths. Run `inspect` again first: Steps 3 to 7 changed what it says.

### Part 1: whether to go on

If `factory.supported` is false, give `factory.reason` in one line of the report and skip
this step. Otherwise go by `factory.action`:

| `action` | What to do |
|---|---|
| `offer` | Ask the question below. On a yes, parts 2 to 4 |
| `elsewhere` | The settings say this project's factory is on, and this computer has no job for it, so it may be running on another computer. Say so, then ask the question below. On a yes, parts 2 to 4 |
| `reinstall` | Run `factory doctor` without `--probe` and read its `launchd` line (on Windows its name is `task`), which says why the job here is out of date. Tell the operator, and ask whether to install it again. On a yes, install it (part 3, number 2), run `factory doctor` without `--probe` once more and report any `FAIL` line. Change no setting, whatever it says |
| `fix` | Show `factory.error`. Change nothing: the file is the operator's to repair |
| `none` | The factory is installed here, or was declined. When the operator asked for it and `declined` is true, see "asked for the factory" below. Otherwise go to Step 9 |

The question, in these words or close to them. Ask it on its own and wait for the answer:

> Set up the factory on this computer too? It works through the backlog on a schedule, also
> when no session is open, and uses your Claude plan. I would check the login with one tiny
> run and install a background job. Before you say yes, turn off extra usage in your Claude
> account, so that nothing is billed beyond your plan.

Add what is true of this project:

- **Only a part of it**, when `factory.builds` is false (a Windows PC)**:** "On this computer the
  factory ranks the backlog, checks each item and asks you its questions, as far as this
  project's settings have them on. It builds and merges nothing here until you allow that in
  its settings, because Windows has no sealed-off area for a build." Leave out the next
  point then.
- **What it will do.** With `build` and `merge` both absent from `factory.modes`: "Building and
  merging stay off." Otherwise name them: "This project's settings already let it build" (or
  "merge", or both), "and it starts doing that as soon as it is on."
- **Another computer**, whenever `configExists` is true: "Does this project's factory run on
  another computer? Two computers on one project can build the same item twice." (When
  `factory.builds` is false, the last words are "can check the same item twice, and each run
  counts against your plan".) When `enabled` is false, add: "and switching it on here switches it on there too", because the switch is in a
  committed file.

What the answers mean:

- **No, or "it runs on my other computer":** record it, so later runs don't ask again:
  `python3 "$SETUP" factory "$ROOT" --decline`. It counts for this project on every computer
  and changes nothing on one where the factory is installed.
- **"Yes, and it also runs on my other computer":** say once more what two computers do to one
  project, and ask which one it shall be. This one: they first remove the job on the other
  (`factory launchd "<store>" uninstall`, typed there), then you go on here.
- **Not sure, or no answer:** install nothing and record nothing.
- **A yes to set-up as a whole** is not a yes to this question.
- **They also ask for building, when `factory.builds` is false:** go on with the factory, and say
  before you install it that you leave building to them, what it means on Windows, and what it
  still needs (Step 9 has all three). "Switch it all on" or "whatever it needs" is no yes to that.
- **The operator asked for the factory in their own words:** that brings the question back even
  after a no. When `declined` is true, run `python3 "$SETUP" factory "$ROOT" --undecline`, then
  `inspect`. Still ask the question once and wait: it tells them what to switch off first.

### Part 2: the settings

When `configExists` is false, create them, switched off:

```bash
python3 "<cli>" factory disable "<store>"
```

1. **Read the config as it is:** `python3 "<cli>" factory config "<store>"` prints it as
   JSON. Keep that output: it is what you change and write back.
2. **Propose three build settings, from the profile's `verification:` block and the repo.**
   They are for later: nothing builds until the operator switches building on. Leave all
   three out when `factory.builds` is false.
   Never invent one: an empty value is safe, a wrong command makes every build fail.
   - `stages.verify.commands`: one entry per `verification:` command that passed in
     Step 7 (`tests`, `lint`, `format_check`, `typecheck`, `build`, each `extra`), as
     `{"name": ..., "run": ..., "timeoutSeconds": ...}`. The name is 1 to 40 lower-case
     letters, digits or `-` (`format-check`, not `format_check`); `run` is the command,
     one line, run from the repository's root; `timeoutSeconds` is a whole number from 5
     to 7200, about three times what Step 7 took and at least 60. The factory runs them
     on a fresh checkout of the build's branch, with no network and the home folder
     closed: a command that downloads something, or needs a tool that is not on `PATH`,
     fails there. Say so beside any command that looks like it would.
   - `workspace.setup`: the install command a fresh checkout needs before the commands
     can run (`npm ci`, `uv sync --frozen`, `pip install -e .`, `bundle install`), as a
     list of the same `{"name": ..., "run": ..., "timeoutSeconds": ...}` objects as
     `stages.verify.commands`, when the repo has a lock file or CI runs one. An empty list
     when the project needs none.
   - `protected`: path patterns a build must never change, written as globs from the
     repository's root: the files that carry a version the operator bumps by hand (the
     ones a release changes), and deploy configuration outside the CI folders (`fly.toml`,
     `vercel.json`, `netlify.toml`, `Procfile`, infrastructure folders). The factory
     already protects these (`PROTECTED` in `factory_build.py`), and refuses a change to a
     common manifest's version field: don't list them again.
     - its own `.factory/**`, and `.mcp.json`
     - `.claude/**`, `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md` and `.gitattributes`,
       each at any depth
     - CI: `.github/**`, `.gitlab-ci.yml`, `.circleci/**`, `Jenkinsfile`,
       `azure-pipelines.yml`, `bitbucket-pipelines.yml`
     - git: `.gitmodules`, and the hook folders `.husky/**` and `.githooks/**`

3. **Propose the starting set, only when `stagesOff` is true.** These modes, and no others:

   ```json
   {"prioritize": "report", "select": "on", "groom": "report", "triage": "report"}
   ```

   In the operator's words: the factory ranks the backlog, checks each item and works out how
   to handle it, and asks before anything counts ("Ask me first"); it picks the items to look
   at itself ("On its own"). It uses some of their Claude plan every day.
   Leave `prioritize` at `off` when `goals.hasText` is false, because ranking needs the goals,
   and say so in the report. When `stagesOff` is false the project has chosen its modes: keep
   every one as it is.
4. **Show it all once**, the build settings and the modes, as a short table (setting, now,
   proposed), and ask whether to write them (all, none, or which). Leave out a row that
   changes nothing, and don't ask when no row is left.
   Keep a build setting the operator already set unless they ask to change it; show it beside
   your proposal instead.
5. **On a yes, write only the approved keys:** take the whole config from 1, change those
   keys and nothing else (a stage's `mode`, never its other keys), write it to a temporary
   file outside the repository, and run `python3 "<cli>" factory config "<store>" --set <file>`.
   It checks the whole config first; when it refuses, show its message and change only what it
   names. A no, or no answer, changes no setting here and does not take back the yes of part 1.
   When every mode stays `off`, the factory will be on and do nothing: say so, and that the
   editor's Factory settings tab is where to switch its parts on.

### Part 3: the check, then the job

One command at a time: each decides whether the next one runs. The rule behind the order is
that a job is on this computer only when every check passed. So whatever goes wrong, the
operator repairs it and runs `/backlog-setup` again.

1. **Check first.** One real run on the cheapest model, at most 0.25 dollars. It can take three
   minutes and exits 1 when any line says `FAIL`.

   ```bash
   python3 "<cli>" factory doctor "<store>" --probe
   ```

   `FAIL launchd` (`FAIL task` on Windows) with "no job is installed" is expected here. **Any other `FAIL`: stop.** Install
   nothing, switch nothing on, and report as in part 4.

   With verification commands, read the `verify` line too. It says whether each command's
   program can start under the sandbox a build is tested in. When it says a program is in a
   folder the sandbox closes and names a `"~/..."` folder to add to `workspace.read`, propose
   that entry, show it, and write it only on a yes, the same way as in part 2. Never propose a
   folder the config would refuse as too wide (the home folder itself, `~/Library`, `~/.config`,
   `~/.local`, `~/.cache` and the other standard folders): when `--set` refuses an entry, drop
   it and say why. When the line says no folder can open the program ("install it elsewhere, or
   take its folder off PATH"), report that instead. This line stops nothing.
2. **Install the job.**

   ```bash
   python3 "<cli>" factory launchd "<store>" install
   ```

   On a Mac it can fail once with "Bootstrap failed: 5: Input/output error". Wait about five seconds and
   run it once more.
3. **Check the job**, without another run: `python3 "<cli>" factory doctor "<store>"`.

If the second install fails too, or this last check says `FAIL`, remove the job again and report
as in part 4: `python3 "<cli>" factory launchd "<store>" uninstall`.

**When this session may not run one of these commands** (a refused permission, a sandbox), don't
look for a way around it. Print the commands that are left, in order and with the real paths, for
the operator's own terminal, and say in the report that the factory is not on yet.

### Part 4: switching it on

Every check passed and the job is installed. Where the action was `elsewhere`, the settings say
"on" already and the factory is running now. Otherwise:

```bash
python3 "<cli>" factory enable "<store>"
```

**When something failed**, the factory does not run on this computer. Report each `FAIL` line, what
fixes it, and "then run `/backlog-setup` again". Doctor may say that the factory tries again by
itself: without a job it does not, so leave that out. When the line is about building (`gh`,
`remote`, `main` and the like), the other way out is to switch building and merging off in the
editor's Factory settings tab. Don't fix a login, a key, a remote or an account setting yourself.
The settings written in part 2 stay, and are committed with the rest. If the operator asks you to
switch it on anyway, say what would go wrong and leave it to them: with that `FAIL` an unattended
run cannot work, or may cost money. Never run `factory
disable` to undo anything: that setting is committed and reaches other computers.

### What this step never does

- Switch on `build`, `merge`, or any stage outside the starting set. The operator does that in
  the editor's Factory settings tab, and runs `factory doctor` again: with building on it also
  checks the sandbox, `gh`, the remote, local `main` and the job's copy of the code. When
  `factory.builds` is false, building here takes one more switch there, "Build on Windows, with
  nothing sealed off". Never set it (`stages.build.unsandboxed`) yourself: with it a build can read
  every file of the account, use its logins and reach the internet. Say that when it comes up.
- Set up Telegram. The bot's token must never pass through a session. The report names the
  commands for the operator's own terminal (on Windows: PowerShell or Windows Terminal, not Git
  Bash, where the token could not be typed unseen).
- Install a job, or switch the factory on, without a yes to its question in this run.

## Step 9: finish

Run `install` once more (it creates any folder the interview renamed, and otherwise
changes nothing), then `inspect`:

```bash
python3 "$SETUP" install "$ROOT"
python3 "$SETUP" inspect "$ROOT"
```

Then report, briefly:

- **Done:** skills copied, updated or reviewed (and which proposals were applied), the
  profile fields written, the goals and the store.
- **The factory**, when Step 8 ran: whether it is on, not installed (and why) or declined, and
  what it may do now. After a first install, also, each as a whole command they can paste
  (`python3 "<cli>" factory ... "<store>"`, with the real paths):
  - where to look: the editor's Factory tab;
  - how to stop it (`factory stop`), switch it off (`factory disable`, which is committed and so
    also switches it off on another computer of this project) and remove its job
    (`factory launchd "<store>" uninstall`, which is about this computer alone);
  - that a project's factory belongs on one computer;
  - that building and merging are switched on in the editor's Factory settings tab, when they
    are off;
  - when `factory.builds` is false, how this computer comes to build: the operator sets "Build on
    Windows, with nothing sealed off" there, after which a build can read every file of the
    account, use its logins and reach the internet, so first on a project they can afford to lose
    and with merging off. Every computer of the project needs plugin 0.33.0 or later before
    that. Name what is still missing: a git remote called what `git.remote` in the factory's
    settings says, test commands in those settings, and a command there that Step 7 found does
    not run on this PC (often `python3`; the settings are shared, so the Mac has to have the new
    name too). The switch comes last: where the settings have `build` on already, it starts
    building. Then `factory doctor` checks the rest;
  - that Telegram is optional and is set up in their own terminal (on Windows, PowerShell or
    Windows Terminal, not Git Bash): `factory telegram "<store>"
    setup`, then `test`, then `install`, with a new bot for each computer.
- **Left empty, and why:** each profile field you didn't fill, goals if none were given.
- **Kept with local changes:** each skill in state `kept`, any upstream suggestions from
  Step 4, and, for a kept copy that doesn't read the profile, where it and the profile
  disagree.
- **Warnings:** a machine-specific `cli_path`; a missing `superpowers`; failing
  verification commands.
- **The markdown backlog**, if `markdownBacklog.exists`: "this project also has a markdown
  backlog at `docs/backlog/product-backlog.md`. The seven skills use only the JSON store,
  so the markdown one was left as it is."
- **The editor:** `python3 "<cli>" serve "<store>"`, where `<cli>` is the profile's
  `cli_path` (keep `$HOME`; the double quotes let the shell expand it) or, with the
  plugin installed, `cli.path`. Then open the address it prints. It commits its own edits
  to the backlog files 15 seconds after the last one; add `--no-commit` to turn that off.
- **Where to start:** usually `add-to-backlog` to put work on the backlog, then
  `auto-prioritize` once there are a few items and goals.

Last, list the files set-up created or changed (the final inspect's `uncommitted`; not the
verification byproducts) and ask whether to commit them (recommend yes: the other people and
computers of the project then have the same set-up). Name apart any file that was already
changed in the Step 1 baseline: that change is the operator's, and it goes in only when they say
so. A factory that is on commits its own files, so they may be gone from the list. On a yes,
commit **by explicit path** (`git add -- <paths>` then `git commit -- <paths>`; never
`git add -A`, `git add .` or `commit -a`). Push only when `project.push_policy` is `auto`;
otherwise ask (for `branch`, offer a branch and a PR instead of pushing to the primary branch).
Without a remote there is nothing to push: don't ask.
