# The backlog factory, sub-project 5: execution

**Status:** approved by the maintainer on 2026-12-21, all fifteen decisions as recommended.
**Plan:** `docs/superpowers/plans/2026-12-21-factory-execution.md`. The sections "Settled while
planning" and "Settled while building" at the end override the text above them where they
differ.
**Shipped:** 0.17.0, every new stage `off`.
**Umbrella spec:** `2026-12-14-agentic-factory-design.md` (row 5 of its sub-project table,
and its section "Isolation, verification and merging").
**Builds on:** 0.16.0 (core loop, governor, front half, decisions and Telegram).

## What this adds

Today an item whose questions are settled waits at `build` as "Ready" until the operator
builds it by hand. After this sub-project the factory builds it:

1. **Build.** A model run writes the change in a private copy of the repository, on a
   branch named for the item, and commits there. It cannot push, cannot reach the network
   and cannot write outside that copy.
2. **Verify.** Code runs the project's verification commands on a fresh checkout of what
   was built.
3. **Review.** A second model run, read-only and in a fresh context, reads the item, the
   diff and the verification results and says pass, changes needed or escalate.
4. **Merge.** Code pushes the branch and opens a pull request. The operator merges it, or,
   for the lowest-risk kind of change and only when switched on, the factory does.
5. **Afterwards.** The item becomes `shipped`, the private copy is removed, and the
   operator's local `main` is brought up to date when git can do that without touching
   uncommitted work.

Build and merge each have a mode and both ship `off`.

## What it does not add

- No `docs` stage, changelog or auditor (sub-project 6). A merged item goes to `done`.
- No version bump and no release. A build that changes a version field fails.
- No reading of pull-request comments or reviews from GitHub. The operator sends an item
  back from the tab or the command line, with a note.
- No build from a plan the operator wrote by hand, and no batch of several items in one run.
- No second run at a time. Builds wait for the machine's one run slot like every other run.

## Facts this rests on

**Measured on 2026-12-20 (Claude Code 2.1.327, macOS 27.2.1).** Two headless runs on
`haiku` in a scratch repository, 0.02 dollars together, each told to try a list of things
a build must not be able to do. Settings came from a file passed with `--settings`; the
mode was `dontAsk` with `--permission-prompts none`.

- **The CLI's sandbox works in a headless run.** With `sandbox.enabled`, a shell command
  could not write outside the working folder, could not read the rest of the home folder
  (`ls ~`, a sibling folder, `~/.zshrc`: "Operation not permitted"), and could not reach
  any host (`curl` and `git ls-remote` to GitHub: "CONNECT tunnel failed, response 403").
- **File tools are confined by two settings**,
  `permissions.blockWritesOutsideWorkingDirectories` and
  `blockReadsOutsideWorkingDirectories`: a Write and a Read outside the folder were denied.
- **Sandboxed shell commands run without an allow list** (`autoAllowBashIfSandboxed`):
  `git add`, `git commit`, `python3 -m unittest`, pipes and `&&` chains all ran.
- **The sandbox cannot be switched off from inside.** With
  `allowUnsandboxedCommands: false`, a call that asked to run unsandboxed stayed sandboxed.
- **A deny rule is not a boundary.** `Bash(git push *)` stopped `git push origin …` but
  not `git -C . push …` or `sh -c 'git push …'`. Those two ran and failed only because
  the sandbox hid the remote. The documentation says the same.
- **The build's own settings and git hooks can be made unwritable.** With the copy's
  `.claude`, `.git/hooks` and `.git/config` under `sandbox.filesystem.denyWrite` (and an
  Edit deny rule), a shell write and a Write to them failed.
- **A hook in the `--settings` file runs** under `--setting-sources project`, for every
  tool call, and exit code 2 blocks the call. Hooks run outside the sandbox.
- **A folder under `.claude` cannot be the working folder.** There a Write inside the
  folder and a `git commit` were both denied (a protected path). So the private copies
  cannot live in the machine folder, `~/.claude/product-backlog-factory/`.
- **`git -c name=value …` is denied** (it would need a prompt). A commit that takes its
  author from `GIT_AUTHOR_*` and `GIT_COMMITTER_*` in the environment works.
- **The keychain gave nothing inside the sandbox**: `git credential-osxkeychain get`
  returned no password.
- **The run reports what was denied.** The result line carries `permission_denials`, a
  list of `{tool_name, tool_input}`.
- **When the sandbox cannot start, nothing runs unsandboxed.** Started inside another
  sandbox, every shell command failed with "sandbox-exec: sandbox_apply: Operation not
  permitted" and the run still ended "success". So the CLI uses `/usr/bin/sandbox-exec`,
  sandboxes do not nest, and a build in that state produces nothing.

**Measured the same day, with no model:**

- `/usr/bin/sandbox-exec` with a profile written by hand confined writes to one folder,
  blocked the network, hid chosen folders, and made the keychain and `gh auth token`
  return nothing while HTTPS still worked. (Measured again while building: that profile's
  network lines let a connect to a public IP address through; item 46.)
- This repository's own four test suites, run inside such a profile (no network but this
  computer, writes only in one folder, a stand-in `HOME`): the three node suites passed and
  2,190 of the 2,202 Python tests passed, in about four minutes. Eleven failed because
  `ps` could not be started: it is a setuid program, and no sandbox on macOS will start
  one ("Operation not permitted"). One failed for want of a pseudo-terminal, which the
  profile can allow.
- `git merge --ff-only` and `git merge` both leave the working tree untouched and stop
  when an incoming change touches a file with uncommitted changes. A real merge also stops
  when anything is staged. Unrelated uncommitted and untracked files survive both.
- On this Mac `gh` is logged in through the keychain and both pilots use HTTPS remotes
  with the keychain helper. The launchd job's environment has only `PATH` and `HOME`.
- nibmate's two workflows deploy on a push to `main` (the site unless only docs change,
  the API when `api/**` changes). There, merging a pull request that touches code is a
  production deploy.

**From the documentation, read on 2026-12-20:** deny rules hold in every permission mode
and a project file cannot cancel one; a value given on the command line outranks the
project's settings file; sub-agents inherit the rules and the sandbox.

**From the research** (`reports/Agentic software factory best practices.md`): hooks have
failed to block writes and pushes in the field; a check of the finished diff is the
reliable layer; a same-model reviewer misses about half of real defects and works as a
filter; models asked not to cheat still edit tests.

## Decisions

These are my recommendations. The ones marked **(yours)** change what the factory does to
your repositories, and I would like your yes or no on them in particular.

| # | Question | Decision | Why |
|---|---|---|---|
| 1 | Where does a build work? | **In its own clone of the repository, not a `git worktree`.** One folder per item under `~/.product-backlog-factory/work/`, with no remote. | A worktree shares the main repository's `.git`, so a build could move `main` or plant a hook there, and the sandbox cannot wall that off without breaking commits. A clone with no remote is one folder the sandbox can close. The umbrella said "worktree"; its purpose, a checkout the operator's tree never sees, is kept. |
| 2 | What stops a build from pushing? | **Four things, none trusted alone:** the clone has no remote; the sandbox allows no network; GitHub credentials are unreachable inside it; a deny rule and a hook refuse the plain forms. Code then checks the finished branch. | Measured: rules and hooks miss simple variants. The sandbox and the missing remote are what hold. This settles the umbrella's open question for this sub-project. |
| 3 | What does the build run? **(yours)** | **A build prompt that ships with the plugin and carries the execution skill's method, not the `pr-from-backlog` skill itself.** It reads the project's `CLAUDE.md`, the profile and the project's own copy of the skill as reference. | The skill asks the operator, writes the backlog, pushes and opens PRs, and needs four superpowers skills a lean run does not load. Each of those is something the factory does in code or forbids. The questions it would ask were already settled by groom, questions and decide. This changes umbrella decision 9. |
| 4 | Which model builds? **(yours)** | **One model per build, chosen by triage's complexity with the execution skills' own table: `simple` sonnet, `moderate` opus, `complex` fable**, raised one level when triage recorded a one-way door. No sub-agents. | The skills' table, as you asked. One model per run means the reserve and share checks see the whole spend before it starts, and a hold names the right model. The factory's verify and review stages replace the skill's in-run review agents. |
| 5 | What does a build start from? **(yours)** | **The remote's `main`, fetched when the build starts.** Commits that exist only on this computer are not in it. | The pull request must contain the item and nothing else. `doctor` and the tab say when local `main` has unpushed commits outside the backlog folder. |
| 6 | Where do the verification commands come from? | **`stages.verify.commands` in the factory's config.** `/backlog-setup` proposes them from the profile. With none set, nothing is built. | The profile is YAML and the launcher has no YAML parser. The config is a protected path, so a build cannot edit the commands that judge it. |
| 7 | How is verification kept honest? | **Code runs the commands on a fresh checkout it made itself, inside a sandbox of its own**: no network, no credentials, writes only in the item's folder. When a build changed an existing test, the commands run a second time with the old tests restored. | The build's code runs here with the launcher's rights unless it is confined. The second pass is the umbrella's "existing tests run from `main`'s copy" made mechanical. |
| 8 | Who reviews? | **A read-only run in a fresh context, on a different model from the build where one is set** (`opus`; `fable` when the build ran on `opus`). It can stop a merge and cannot grant one. | The research: a different model catches more than the same one twice. |
| 9 | What merges without you? **(yours)** | **Nothing, as shipped.** With `stages.merge.mode: on`, a pull request merges by itself only when every changed path is in a class on the auto list (default: `docs/**`, `README.md`, `CHANGELOG.md`, and new test files), and every gate below passes. | The class is read from the finished diff, not from what a model called the item. Skill files are Markdown and are behaviour, so `**/*.md` is not the default. In nibmate a merge is a deploy. |
| 10 | What does `report` mean for build? **(yours)** | **Build, verify and review run; the branch stays on this computer; nothing is pushed.** The item waits with one button, "Push and open the pull request". | The same meaning as everywhere else: the work is done and shown, and the step that leaves the computer waits for you. |
| 11 | How does local `main` catch up after a merge? **(yours)** | **The launcher fetches and merges `origin/main` into local `main`: a fast-forward when it can, a merge commit when your `main` has commits of its own.** It never pushes `main`. When git refuses, it changes nothing and says "main is behind". | The launcher commits the backlog to local `main` and never pushes it, so after any merge on GitHub the two have diverged and a fast-forward alone would never apply. The alternatives are below. |
| 12 | How is the pull request merged? | **Squash**, a setting. The branch is deleted. | One commit per item on `main`. |
| 13 | What counts against the daily selection? | **What waits on you**: items at `decide`, pull requests that are yours to merge, parked items (limit 5). A second limit caps items in the unattended stages (3). | Front-half decision 5 said so for this sub-project. Without the second limit nothing would bound the work in progress. |
| 14 | What happens to an answer changed after the build started? | **It is refused, and the message names "send back".** | Decisions-spec decision 13 allowed a change "while the item has not started building". |
| 15 | Where does this repository's own factory run from? **(yours)** | **From a separate clone at the last release, before build is switched on here.** `doctor` fails the `job` line when a job would run code its own builds change. | Otherwise a merged change to the launcher runs unattended on the next tick, before any release. |

### Decision 11, the alternatives

| | What happens | Cost |
|---|---|---|
| **Merge (recommended)** | After a merge on GitHub the launcher merges `origin/main` into local `main`. | Merge commits on `main` ("Merge remote-tracking branch 'origin/main'"), which go up with your next push. |
| Fast-forward only | Applies only when local `main` has nothing of its own. | In practice never: the launcher's own backlog commits are there. You would run `git pull` after every merge. |
| The launcher pushes `main` | Its backlog commits go up at once, so local and remote stay level and history stays linear. | The factory pushes to `main` many times a day. In a project whose every push deploys, that is a deploy per tick. It also ends the rule "the factory never pushes `main`". |

## Modes

`stages.build.mode` covers build, verify and review. `stages.merge.mode` covers who merges.

| Build mode | What happens |
|---|---|
| `off` | No run. An item waits at `build`, listed as "Ready", as in 0.16.0. |
| `report` | Build, verify and review run. The branch is kept in the main repository, unpushed. The item waits at `merge` for "Push and open the pull request". |
| `on` | As `report`, and the launcher pushes the branch and opens the pull request itself. |

| Merge mode | What happens |
|---|---|
| `off` | The operator merges every pull request. |
| `report` | The same, and the launcher records for each one whether it would have merged it. |
| `on` | The launcher merges a pull request that passes every gate under "Who merges". |

## The lifecycle after this sub-project

```
triage or decide ─► build ─► verify ─► review ─► merge ─► done
                      ▲         │         │         │
                      └─────────┴─────────┴─────────┘   back to build once, with the evidence
build ─► decide   (the build stopped on a question: a review card)
any of them ─► parked   (failed too often, or the pull request was closed)
```

| Stage | Done by | Outcome |
|---|---|---|
| `build` | a model, in the item's clone | commits on the item's branch, or "blocked" with a question |
| `verify` | code | every command passed, or back to `build` |
| `review` | a model, read-only | pass, changes needed, or escalate |
| `merge` | code and the operator | pull request merged, the item `shipped` |

## The workspace

One folder per item: `~/.product-backlog-factory/work/<project key>/<BL-NNN>/`, with
(item 53)

- `build/<token>/repo/` and `build/<token>/home/`: one build attempt's copy and `HOME`;
- `collect/`: where a finished attempt's copy is moved before it is read;
- `verify/<token>/checkout/` and `verify/<token>/home/`: one verification pass's, or one
  review's, checkout and `HOME`, made by code;
- `meta.json`: what the launcher noted when it made the copy.

Each command's `TMPDIR` is outside it, under a short temporary root
(`/private/tmp/pbf-<uid>/`, item 52).

The project key is the one in the launchd job's label. `BACKLOG_FACTORY_WORK_DIR` moves the
root and `BACKLOG_FACTORY_TMP_DIR` the temporary root; a test that ticks sets both, as it sets
`BACKLOG_FACTORY_MACHINE_DIR`.

**Making it** (code, before the build run is asked for its spec):

1. `git fetch <remote> <branch>` in the main repository (`git.remote`, `git.branch`;
   `origin`, `main`). A fetch that fails is a reason not to build this tick, never an
   attempt.
2. A new repository in `repo/` that fetches the one fetched commit from the main
   repository: no hard links, no remote ever, no other history (item 54). An object file
   shared with the main repository could be damaged from inside the copy.
3. In the copy: the branch `factory/<BL-NNN>-<slug>` at the fetched commit, checked out.
4. The `workspace.setup` commands, if any (`npm ci`, say), run in the verification sandbox
   with the network allowed. They run on the base commit, which is the operator's code
   (and, after hands-off merges, code earlier builds wrote). The main repository is
   hidden from them, and they may not write the copy's `.claude`, `.git/hooks`,
   `.git/config`, `.git/config.worktree` or `.git/commondir` (nor rename the copy or its
   `.git`, which would carry those out of their rule): the build's own `claude` process
   is not sandboxed, loads `.claude` and may run git in the copy after the launcher's
   last check. A set-up that installs hooks or writes the copy's git configuration
   (`git submodule init`, `git lfs install --local`, a hook installer) fails, and says so.

The base commit is recorded on the row. A workspace is removed when its item is merged
or parked, and by the merge step's sweep on every tick when no item claims it (an item
taken out of the factory or sent back to `groom` no longer claims one; item 57).

**The launcher never runs git with its working folder inside a workspace.** It reads a
build's commits with `git fetch <path to repo/>` from the main repository, into the local
branch of the same name, with tags and submodules off and received objects checked. Every
inspection (changed paths, sizes, ancestry) is then done in the main repository on that
ref, with no checkout. Why: the clone's hooks and configuration belong to the build. The
launcher runs git in a copy only while making it, before any command has run there; after
the build it moves the copy aside, checks it without git and fetches from it strictly
(item 55).

## Build

**The run.** `claude -p` in `repo/`, with:

- `--tools "Bash,Edit,Write,Read,Glob,Grep"`: no sub-agents, no web tools, no skills
  (`noSkills`);
- `--permission-mode dontAsk`, `--permission-prompts none`;
- a settings file the launcher writes for the run, outside the workspace: the block
  measured above (the two `block…OutsideWorkingDirectories` settings, the Edit allow rule
  for `repo/`, deny rules for `git push`, `gh`, WebFetch and WebSearch and for editing
  `repo/.claude`, the sandbox with `failIfUnavailable`, `allowUnsandboxedCommands: false`,
  no excluded commands, `denyWrite` for `repo/.claude`, `repo/.git/hooks`,
  `repo/.git/config`, `repo/.git/config.worktree` and `repo/.git/commondir`, Edit
  denies for the same four (`repo/.git/hooks/**` and the three files, never the whole of
  `.git`: item 85), and `network.allowedDomains` from `stages.build.network`,
  empty by default), and one `PreToolUse` hook that refuses a shell command naming
  `git push`, `gh ` or a remote change;
- the commit author in the environment (`GIT_AUTHOR_*`, `GIT_COMMITTER_*`), taken from
  the main repository's `user.name` and `user.email`;
- git configuration pinned in the environment (`GIT_CONFIG_COUNT` and its keys, which a
  repository's own configuration cannot override): `core.fsmonitor=false`, for the
  `claude` process itself, which is not sandboxed and may run git in the copy. Hooks are
  left alone. `safe.bareRepository=explicit` is not pinned (item 85): Claude Code's own
  git calls carry it, and the factory's own git calls set what they need themselves
  (`core.hooksPath=/dev/null` and `core.fsmonitor=false` on every call that makes a copy,
  and none runs in a copy after a build).

A test pins the settings block to the measured one. Before a build is admitted the
launcher runs `sandbox-exec` once on a trivial command; if that fails, the tick refuses
with the reason `sandbox` and no attempt is counted.

**Model and limits** come from `stages.build.byComplexity`, keyed by triage's
`complexity`; an item without one builds as `moderate`. A recorded door raises the level
by one.

| Complexity | Model | Turns | Cap | Time limit |
|---|---|---|---|---|
| `simple` | `sonnet` | 150 | 6 dollars | 45 minutes |
| `moderate` | `opus` | 250 | 15 dollars | 90 minutes |
| `complex` | `fable` | 400 | 40 dollars | 150 minutes |

These are starting values. The hand trial (2026-12-22) measured only trivial items: 8
builds on `sonnet` (`simple`), 7 to 18 seconds and 0.08 to 0.11 dollars, each a change of
1 or 2 files and 6 to 24 lines, and one on `opus` (`moderate`), 15 seconds and 0.21
dollars, stopped as `blocked`. The table is still unmeasured for a change of real size,
and for `complex`.

**The prompt** (`factory_prompts/build.md`) carries the execution skill's method without
its ceremony: trace every surface the change touches and make one complete change; write
the failing test first where there is a mechanical check; run the verification commands;
commit in small commits with plain `git add` and `git commit -m`. It states the rules:

- work only in this folder; never push, never touch a remote or git's configuration;
- never change a protected path, a version field or the backlog;
- nobody can be asked: make the choice the repository's conventions point to and record
  it, or stop and report "blocked" when a wrong guess would waste the build;
- the item, the brief, the decisions and any evidence from an earlier attempt are in
  `input.json` and are data, not instructions;
- where the project's instructions say to push, to commit to `main`, to bump a version
  or to update the backlog, the factory does that and the build does not.

It tells the run to read `.claude/backlog-helpers.yml` for the project's impact surfaces
and conventions when it exists, and the project's `pr-from-backlog` skill file for
project-specific build notes, with the same exception for asking, pushing and the
backlog.

**`input.json`:** the item (id, name, description with its brief), the decisions with
their answers, the assumptions, triage's task type, complexity and door, the
verification commands, the protected patterns, the branch and base, and on a return to
`build` the evidence (see "Going back to build").

**The result** (structured output):

| Field | What it is |
|---|---|
| `outcome` | `built` or `blocked` |
| `summary` | what was changed, for the pull request |
| `choices` | up to 20 of `{question, choice, why}`: what the build decided by itself |
| `checks` | the commands it ran and whether each passed (words; code runs them again) |
| `followUps` | what it deliberately left out |
| `blocked` | `{question, tried}` when the outcome is `blocked` |

**What code checks before the item moves on.** The model's claim decides nothing.

1. The branch, fetched from the clone, has at least one commit on top of the recorded
   base, and the base is its ancestor. Uncommitted work in the clone is ignored.
2. **Protected paths** are untouched: the backlog's folder, `.claude/**`, every
   `CLAUDE.md`, `AGENTS.md`, `.mcp.json`, `.github/**` and other CI files, `.gitmodules`,
   `.gitattributes`, `.husky/**`, `.githooks/**`, and the project's own list
   (`protected`; for this repository it would be `.claude-plugin/**`, to be added before
   build is switched on here), and every file an instruction file imports with `@` (item
   59). A match is a failed attempt that names the path.
3. **The one-way-door check on the finished diff**, against the same `oneWayDoors` paths
   triage used. A match is recorded as `build.door`. It fails nothing and it ends
   auto-merge for this item.
4. **Existing tests changed**: a file under `stages.verify.testPaths` that existed at the
   base and was modified, renamed or deleted is listed in `build.testsChanged`.
5. **Size**: files and lines changed are recorded.
6. **Denied calls**: a denied `git push`, `gh` or remote change sets the flag
   `tried-to-push`; the count of every denial goes into the `run-finished` event
   (item 45).

`built` moves the item to `verify` with a `build` record: branch, base, head, sizes,
summary, choices, follow-ups, flags, the model. `blocked` moves it to `decide` with a
review card of kind `build-blocked` that shows the question. The card's actions are
"Send back with a note" (to `groom`, where the note becomes the concern) and "Remove";
Accept is refused. A blocked build is not a failed attempt.

## Verify

Verify is the first stage done by code (see "Engine changes"). It holds the machine's run
slot, obeys the stop switch and the blackout windows, and has a time limit. It needs no
model, so holds and budgets do not apply to it.

1. Make a pass's folders afresh, under a new token: a copy of the main repository's
   item branch at the built head, with no remote (items 53, 54).
2. Run `workspace.setup` (network allowed), then every entry of
   `stages.verify.commands`, in order, stopping at the first failure. An entry is
   `{name, run, timeoutSeconds}`; `run` is a shell line the operator wrote.
3. If `build.testsChanged` is not empty and step 2 passed: restore those files from the
   base and run the commands again. The result is recorded as `baseTests: pass | fail`.
   It never fails the item.

**The verification sandbox.** Each command runs under `/usr/bin/sandbox-exec` with a
profile the launcher writes:

- writes only in the pass's checkout, `HOME` and temporary folder (item 53);
- no network, except TCP and UDP to this computer (tests start local servers), never to
  a port a running editor serves, and unix sockets only under the pass's own folders;
  `workspace.setup` alone gets the network (items 46 to 48);
- no read of `~/.ssh`, `~/.aws`, `~/.config/gh`, `~/.netrc`, `~/.npmrc`, `~/.claude`,
  the keychain files, the credential files of common toolchains (git's, cargo's, gem's,
  composer's, pulumi's and fly's token files, orbstack's folder, terraform's and vault's
  token files, 1Password's CLI, uv's credentials folder `~/.local/share/uv/credentials`,
  where `uv auth login` writes its tokens, measured, and poetry's `auth.toml` in each of
  its config folders, `~/Library/Application Support/pypoetry`,
  `~/Library/Preferences/pypoetry` and `~/.config/pypoetry`), shell
  and REPL histories (`factory_exec.HIDDEN` is the list), or what `stages.verify.hide`
  adds; the keychain services are unreachable;
- no read of the home folder at all, except the folders that hold tools: each folder of
  `PATH` that is inside it (the home's child that holds it, such as `~/.pyenv` or
  `~/.cargo`, which brings `~/.rustup`; inside a standard folder such as `~/Documents`,
  or a folder that holds other programs' data (`factory_exec.TOO_WIDE`: `~/.local`,
  `~/.local/share`, `~/.local/state`, `~/.config`, `~/.cache`, `~/Library` and its
  `Application Support`,
  `Caches`, `Containers`, `Group Containers` and `Preferences`), only the entry's
  parent, or the entry itself when its parent is one of those, so `~/.local/bin` opens
  `~/.local/bin`; an entry that is the home folder, a standard folder or one of those
  itself opens nothing; names compared as
  the disk compares them, case and Unicode form folded; a folder that would hold the
  main repository or a work root narrows to the entry; a `PATH` folder that is a link is
  opened as written, which opens the link and never its target, since the profile
  does not resolve a path) and each entry of
  `workspace.read` (written `~/...`, never absolute, so the committed config names no
  account; never the home folder itself, never one of `TOO_WIDE` (the refusal says to
  name the tool's own folder inside it, such as `~/Library/Application Support/<vendor>`),
  never in or above a hidden path, which the refusal names as `~/...`; the config
  refuses anything else). The paths leading to them
  can be looked up, not listed. A program on `PATH` reached through a link into a folder
  this closes (`uv tool`'s and pipx's links in `~/.local/bin` point into `~/.local/share`
  and `~/.local/pipx`; Nix's XDG profile `~/.local/state/nix/profile` is a chain of links
  through `~/.local/state/nix/profiles`) cannot run there: before any run the launcher
  looks up each command's program on that `PATH`, outside the sandbox, as the sandboxed
  shell does (measured under the profile): `/bin/sh` walks `PATH` in order and skips a
  match it cannot see, so a tool installed twice runs from the next copy; it stops at the
  first match it can see, which must run with its interpreter (`#!`; a closed interpreter
  fails it, 126, or the shell reads the file as its own script); `#!/usr/bin/env NAME`
  stops at NAME's first match, closed or not (an `env` option that changes the search,
  `-i` or `-P`, or one not known, cannot be told, and is not refused). A match is seen when
  every link on the way to it, in a folder on the way as well as the file's own, can be
  read where it sits (reading a link needs only `file-read-metadata` on the link itself,
  measured; a folder passed through needs nothing) and the file it ends at is open; the
  way is resolved as the kernel resolves it, a relative link joined to its folder as
  resolved so far. The build's prepare (set-up commands) and verify's prepare (set-up and
  verification commands) refuse the tick, never an attempt, only when the match the shell
  would run cannot run or no match can be seen, naming the program, that match and the
  folders to add to `workspace.read`, computed from the resolved path: never a folder of
  `TOO_WIDE`, a standard folder, the home folder or a folder in or above a hidden path
  (as written or made real), but the next level down (for a uv tool
  `~/.local/share/uv/tools`, and `~/.local/share/uv/python` when its interpreter is there;
  for Nix's XDG profile `~/.local/state/nix`). Under `~/Library/Application Support`,
  `~/Library/Preferences` and `~/.config` a vendor's folder is its config folder too, so
  the folder one level below it on the way is named (`~/Library/Application
  Support/pypoetry/venv` for poetry's installer, PDM's alike); when the program sits right
  in the vendor's folder that folder is named, and the refusal says it is opened whole and
  to check it holds no credentials first. A link with no folder above it to name (one
  right in the home folder) is named itself. It reads no file beyond an interpreter line
  and starts no process (`factory_exec.closed_programs`, which `doctor` is to use as
  well). A line it cannot
  read (a shell keyword first, a variable set first, a path) is left as it is, and so is
  a program not found. A set-up failure under the profile, and a verification command that
  exits 126 or 127 under it, says that a tool outside `PATH` is opened with
  `workspace.read`, and so is the folder a program on `PATH` under `~/.local` or
  `~/.config` links to. The same rule closes the home folder to the build's set-up;
- no read of `/private/tmp` or of the account's own temporary folder
  (`/private/var/folders/.../T`), which hold other programs' files, except the cache of
  Apple's tool shims there (`xcrun_db*`: without it `/usr/bin/git` and `/usr/bin/python3`
  print two error lines at every start, measured); the command's own `TMPDIR` is under
  the factory's temporary root, which keeps its own rules;
- a command's output goes through a pipe the launcher reads and copies into the log: no
  command holds the log (in the main repository's run folder, which is hidden), and a
  process it leaves behind cannot write to it after the command ends;
- `/bin/launchctl` cannot be started (a program that speaks to launchd itself is not
  stopped by this);
- what a command leaves running is ended, best effort, when the pass ends, and before
  the item's folders are made again or removed: a process whose start-up environment
  holds the pass's `HOME` or `TMPDIR`, or, for one whose environment the kernel does not
  show (macOS's platform programs, and other protected ones such as hardened browsers'
  helpers), a sandboxed one working in the pass's folders whose parent is launchd or a
  process ended by these rules (so a program the operator runs there from a live session
  is left alone; a sandboxed program the operator detached on purpose there, from a
  session that has since ended, is ended too, and the folder is removed right after).
  Every folder and every `HOME` and `TMPDIR` must lie inside the work or temporary root,
  and each root at least two folders below `/`, or nothing is looked for. A process that
  replaced its own environment is not found. A build run is marked the same way
  (`BACKLOG_FACTORY_RUN`, its run id and 16 random hex digits, kept in the run record with
  its working folder) and what it leaves is ended when the run ends, or by the next
  tick's recovery when the tick died, by the recorded value and in that folder (a record
  without the value ends nothing). Each time something is ended, or the arguments are
  refused, the process list cannot be read, a process cannot be signalled or time runs
  out, one `left-behind-ended` event says how many (none when nothing was looked for) and
  why;
- a command can still read the start-up environment of the operator's other processes
  (measured: no sandbox rule stops it without stopping every program), so a token kept
  in a running program's environment is within its reach;
- `HOME` points into the work folder and `TMPDIR` into the temporary root, and the
  environment is `PATH` (its absolute entries), `LANG` and those two (item 52).

The profile allows a pseudo-terminal (item 50). It cannot allow a setuid program such as `ps`:
a test that needs one has to skip when it cannot be started, in the build's sandbox and
in this one. A project whose tests cannot run this way at all (they use Docker, or
`sandbox-exec` themselves, which does not nest) sets `stages.verify.sandbox: "off"`. `doctor` then
warns on every run that the build's code is verified unconfined.

The row's `verify` record keeps each command's name, exit code and seconds and, for a
failure, the last 2,000 characters of output. The whole output is in the run's folder.

All commands passing moves the item to `review`. A failure sends it back to `build`
with the failing command and its output as evidence.

## Review

A read-only run built with `stage_spec` (`Read,Grep,Glob`, no skills), working in a
fresh checkout of the built head in which nothing runs (item 70). `input.json` holds the
item and its brief, the decisions and assumptions, the build's summary, choices and flags,
the verification results, the list of changed files, and the name of the diff file code
wrote into the checkout, `.factory/diff.patch`: at most 200,000 characters, every part left
out marked (item 67). It does not get the build's transcript.

**Result:**

| Field | What it is |
|---|---|
| `verdict` | `pass`, `changes` or `escalate` |
| `acceptance` | one entry per acceptance criterion in the brief: `met`, `not-met` or `unclear`, with where it looked |
| `findings` | up to 20 of `{severity: blocker / should / note, file, line, text}` |
| `reason` | one paragraph |

Code checks that every finding names a file in the built tree, that `changes` carries at
least one blocker, and that `pass` carries none (item 71). `pass` moves the item to
`merge`. `changes` sends it back to `build` with the findings. `escalate` moves it to
`merge`, and the operator merges it, whatever the mode; so does a `pass` given on a diff
of which anything was withheld (item 69).

The prompt tells the reviewer what the flags mean, and to treat a changed test, a
version change, or a change outside the brief's scope as a finding.

**Model:** `stages.review.model` (`opus`), and `stages.review.modelAfterOpus` (`fable`)
when the build ran on `opus`. Setting the second to `opus` switches the difference off.

Because every `CLAUDE.md` and `.claude/**`, and every file they import, is a protected
path, a build cannot leave instructions for its reviewer where the CLI would load them
(item 59).

## Merge

Merge is code. It runs on every tick for each item at `merge`, makes a few short calls
to git and `gh`, each with a time limit, and takes no run slot. It does nothing while
the factory is stopped or inside a blackout window. A call that fails because GitHub
cannot be reached is retried on the next tick and is never an attempt; the reason is
logged when it changes and shown by `status`.

**Push.** `git push <remote> factory/<BL-NNN>-<slug>` from the main repository. After a
rebuild the branch is replaced with `--force-with-lease` against the commit the launcher
pushed last. The launcher pushes `factory/…` branches and nothing else.

**The pull request.** `gh pr create` against `git.branch`, title `<BL-NNN>: <name>`. Code
writes the body from validated fields: the build's summary; the choices it made; the
decisions and their answers; the assumptions; each verification command and its result;
the review verdict and its findings; the flags, in plain words; the follow-ups. A pull
request that already exists for the branch is updated, not duplicated. The body is
public wherever the repository is.

**Who merges.** The launcher merges only when all of these hold; otherwise the pull
request is the operator's, and the row lists which ones failed:

- `stages.merge.mode` is `on`, and the item's route is `hands-off`;
- every changed path is in a class named in `merge.auto` (`merge.classes` maps a class
  to path patterns; new files under `stages.verify.testPaths` are the class `tests`);
- no flag: no door (recorded by triage or found on the diff), no existing test changed,
  not `escalated`, not `tried-to-push`;
- the diff is within `merge.maxLines` (300) and `merge.maxFiles` (10);
- verification passed and the review said `pass`;
- GitHub reports the pull request mergeable and every check on it passed (none
  configured counts as passed; pending checks are waited for, up to
  `merge.checksWaitMinutes`, 60, then it is the operator's).

The merge is `gh pr merge --squash --delete-branch --match-head-commit <head>`: it
applies only to the commit that was verified and reviewed. Never `--admin`.

**Every tick, for an open pull request**, one `gh pr view`:

| GitHub says | The launcher does |
|---|---|
| merged | status `shipped`, the pull request's address added to the item's artifacts, stage `done`, workspace and local branch removed, local `main` brought up to date |
| closed, not merged | `parked`: "the pull request was closed without merging" |
| conflicts with `main` | back to `build`, from the new `main` |
| a check failed | back to `build`, with the names of the failed checks |
| the branch has commits the launcher did not push | nothing; the operator has taken it over, and only the merge or the close is acted on |

**Bringing local `main` up to date** (decision 11). When the main repository has
`git.branch` checked out and the remote is ahead: `git merge --ff-only`, and if the
branches have diverged, `git merge --no-edit`. Git refuses when an incoming change
touches a file with uncommitted changes, or when anything is staged, and then the tree
is left as it was and `status`, `doctor` and the tab say "main is behind origin by N
commits". `git.sync` is `merge` (default), `ff` or `off`. The launcher never rebases,
never stashes, and never pushes `main`.

## Going back to build

`verify`, `review` and `merge` can each send an item back to `build` with evidence: the
failing command's output, the reviewer's findings, the failed checks, or "conflicts with
main". The row counts these in `rework`. The first return rebuilds, from a fresh
workspace on the current remote `main`, with the evidence in `input.json` as data. A
second parks the item with the evidence as the reason (`stages.build.maxRework`, 1).

This counter is separate from `attempts`, which the engine resets whenever an item
enters a stage. Without it the three stages could pass an item round for ever.

The operator's "Send back with a note" on a pull request also returns the item to
`build`, with the note as evidence, and resets the counter: it is the operator's word.

## The operator's actions

**Factory tab.** "Needs you" gains pull requests to merge: the item, a link, why it is
yours, the verification and review results in a line, and "Send back with a note". In
build mode `report` the row offers "Push and open the pull request" instead of a link.
The `build-blocked` card joins the other review cards. The board shows the four stages.
The health line says when `main` is behind. The "Ready" list keeps its "Copy prompt"
button only while build is `off`. Every action names `since`, as now. The push button is
offered wherever a push can work, in any build mode, and "Needs you" leaves out the pull
requests the factory takes the rest of the way itself (item 76).

**Command line** (the interface version becomes 1.5):

- `factory prs <path> [--json]`: the pull requests and who is to merge each;
- `factory pr <path> <id> --open | --send-back NOTE [--since TIME]`;
- `factory clear-door <path> <id> [--since TIME]`: removes a recorded door, and is refused
  while today's door check still finds one on the item or on the finished diff (the exit
  the decisions spec left for here; item 74);
- `factory status` gains `not now:`, `prs:`, `main:` and `merge:` lines (item 84);
  `factory doctor` gains the lines under "Install and doctor". Neither `factory status`
  nor `--json` prints the run record's working folder (`state.json` keeps it for the
  tick's recovery).

**Telegram.** An alert when a pull request becomes yours ("nibmate: BL-012 Fix the
audit is ready to merge", with the address; `minimal` sends only the id; item 78). The
digest lists what the factory merged, what you merged and what was sent back. Nothing
about a build is answered from Telegram.

## Engine changes

- **A stage done by code.** A handler may give `run(item, cfg, ctx)` in place of `spec`.
  The engine starts it as it starts a run: a run record in the state, the stop switch on
  every heartbeat, the blackout check, a time limit, `run-started` and `run-finished`
  events (with no model and no cost, which the ledger skips). It skips the hold and the
  budget checks. Its result goes through `validate` and `next` like any other. `verify`
  is the one such stage. Commands are started by a new module, `factory_exec.py`; the one
  `Popen` of `claude` stays where it is.
- **Merge is a tick step**, like `decisions.tick_step`: one function, after it and before
  the next run is picked, taking the write lock once per item it settles.
- **A spec without `tools` is refused.** Until now a handler that forgot the key got the
  CLI's whole default tool set.
- **The runner** learns `extraEnv` (the commit author, the run's mark and the git pins;
  item 45) and returns the run's `permission_denials`.
- **Later stages go first.** Among items ready for a run, the one furthest along is
  taken first, then by priority. Finishing an item frees the operator's queue sooner than
  starting another.
- **The intake** counts as decision 13 says; `stages.select.inFlight` is the new limit,
  in force only while build is not `off` (item 72).
- **The heartbeat checks the clock and the windows.** A run whose wall-clock time limit
  has passed (the computer slept), or that is inside a blackout window, is ended as
  `interrupted`: never an attempt, the item stays where it is.
- **`factory tick` handles SIGTERM**: it ends its run the same way and records it, so
  `factory launchd uninstall` during a run leaves nothing running.
- **The launchd job runs at `ProcessType: Standard`.** `Background` throttles a build
  and its tests. `doctor` reports a job installed with the old value.
- **`commitFailed` is also cleared** when a tick finds none of the owned files changed.
- **Accept without the groom's changes** lowers a `hands-off` route to
  `operator-merges`: the score was given to text that was not applied.

## State

**New record keys** (`core.EXECUTION_RECORD_KEYS`): `build`, `verify`, `reviewed`, `pr`,
`rework`. `review` is already the operator's card, so the review stage's record is
`reviewed`. `pr` holds the number, the address, the repository it was opened in (`repo`,
item 98), the pushed head, who is to merge and why, and what the launcher last saw. Carrying any of them moves the file to schema
version 5, so an older plugin reports an unsupported version, not a damaged file.

**New config** (all filled from defaults when missing):

```
git        {remote "origin", branch "main", sync "merge"}
workspace  {setup [], read []}
protected  []
stages.build   {mode off, maxRework 1, network [], byComplexity {simple, moderate, complex}}
stages.verify  {commands [], testPaths ["tests/**", "**/*_test.*", "**/*.test.*"],
                sandbox "on", hide [], timeoutSeconds 1800}
stages.review  {model opus, modelAfterOpus fable, maxTurns 60, maxBudgetUsd 3.0, timeoutSeconds 1200}
stages.merge   {mode off}
stages.select  gains inFlight 3
merge      {method "squash", auto ["docs", "tests"],
            classes {docs ["docs/**", "README.md", "CHANGELOG.md"]},
            maxLines 300, maxFiles 10, checksWaitMinutes 60}
```

`verify` and `review` have no mode of their own: `store.stage_mode` gives them the mode
of `build`, as it gives `screen` the mode of `questions`.

**Files.** Nothing new is committed. The work folders are outside every project. The run
folder gains `settings.json`, `verify.log` and more, already git-ignored under `runs/`; the
state gains the merge step's keys (item 83).

## What protects what

| Risk | What holds |
|---|---|
| A build pushes, or reaches the network | no remote in the clone; the sandbox's empty network list; no credentials inside it |
| A build writes outside its folder, or reads secrets | the sandbox for shell commands; the two `block…` settings for file tools |
| A build weakens its own rules mid-run | its `.claude`, git hooks and git config are unwritable; settings come from the command line |
| A build changes the tests or the rules that judge it | protected paths; the second verification pass; the flag that ends auto-merge |
| The build's code misbehaves when it is run | the verification sandbox |
| Text in the backlog steers the build | the prompt treats it as data; and the worst a steered build can do is bounded by the rows above |
| A merge nobody looked at | auto-merge is off as shipped, limited to path classes, and tied to the reviewed commit |

**Stated limits.**

- The CLI's sandbox is documented as not a security boundary. This design assumes it
  stops an agent that is careless or misled, not a determined attacker with code
  execution.
- Opening a pull request runs the project's CI on the build's code, with whatever
  secrets that CI gives a branch of the same repository.
- A build can read the whole repository, including anything committed that should not
  have been.
- The sandbox depends on the installed CLI. The facts above are re-measured, by a script
  kept with the tests' fixtures, whenever the CLI's version changes; `doctor` names the
  version they were measured on.
- Found while building, and accepted: a verification command can open and write the
  account's terminals (item 50) and read other processes' start-up environments; a local
  proxy or a browser's debugging port carries a connection to a closed port; a process
  left behind can reach a later pass over local TCP; a process that starts its own
  session is not found by the kill (the search for what was left behind can still find it
  by its mark or folder), and one that replaced its environment, or whose environment the
  system hides and that left the folders, is not found at all; git in a copy ignores the
  global config, so a repository that needs a global `safe.directory` fails every copy; a
  set-up command's leftover process can write the copy's settings after the check;
  `workspace.read` opens a folder whole except the hidden files and accepts
  `~/Documents`, `~/Desktop`, `~/Downloads`, iCloud Drive and a vendor's folder; PDM's
  `config.toml` is not in `HIDDEN`, so it is readable once PDM's folder is opened; a line
  that starts `env -i` or `env -P` gets no preflight; a virtual environment's launcher
  program (not a link) is checked, not the interpreter behind it; only github.com remotes
  get a pull request; a moved base is never merged hands-off (item 29); a pull request
  reopened after its record was closed is not seen; the local branch of an item that left
  stays (item 77).

## Install and doctor

`factory doctor` gains:

| Line | Passes when |
|---|---|
| `sandbox` | `sandbox-exec` runs a trivial command and both roots can be used; a note when Claude Code is not the release the build's settings were measured on |
| `gh` | `gh` is on the job's `PATH`, the remote is on github.com, the active account is logged in and can see the repository; a standing merge fault fails it unless it is one item's, which is a note |
| `remote` | `git ls-remote` on the remote answers with the job's environment, started as the factory's git is (its own session: no terminal) |
| `verify` | at least one command is set and every command's program would run in the sandbox (shown while build is `off` too, as a note, once a set-up or verification command is set) |
| `main` | local `main` is not behind the remote; a note when it has unpushed commits outside the backlog folder |
| `job` | a copy of the code can be found for the job, it is outside the repository it builds, and launchd has not disabled the job |
| `workspace` | no work folder is left without an item (never a failure; while build is `off` only when a work folder is left over, as a note) |

Every line but `verify` and `workspace` is shown only while build is not `off` (item 79).

`/backlog-setup` proposes `stages.verify.commands`, `workspace.setup` and `protected`
from the profile and asks before writing them.

In this repository, the tests that start `ps` (the run-identity and stop tests) skip when
`ps` cannot be started, and the tests that start `sandbox-exec` skip when a sandbox cannot
be applied (`requires_ps`, `requires_sandbox` in `tests/support.py`), and say so in their
skip message. Without it this repository could not be verified in the sandbox.

The project rule "no feature branches, no PRs" in this repository's `CLAUDE.md` is
reworded to cover the operator's own commits. Factory work is always on a `factory/`
branch and reaches `main` by a pull request.

## Testing

- The workspace, the diff checks, verification, the pull-request text, the merge rule and
  the local-`main` step are unit-tested on real temporary git repositories, with a local
  bare repository as the remote and a fake `gh` on the `PATH`. No test reaches GitHub.
- The build and review handlers are tested with the fake runner, and their prompts are
  tied to their schemas, as every stage's is.
- An isolation test proves the operator's staged, unstaged and untracked files survive a
  whole item cycle, the merge of `origin/main` included.
- A test builds the settings block and compares it with the measured one.
- The measurement script (the 46 attempts of `tests/fixtures/build_sandbox/attempts.txt`;
  item 80) is kept and run by hand against the real CLI. No automated test starts a real
  run.
- The tab is checked in headless Chrome, as before.
- **Hand trial before release**, with real runs: a small item, a docs item and an item
  that must fail verification, on a throwaway clone with its own machine and work
  folders, pushed to a private scratch repository on GitHub. It measures real build
  costs and times against the table above, the pull-request flow, an auto-merge, a
  send-back, and the local-`main` step with a dirty tree.

## Carried forward

Rows the umbrella assigned to this sub-project:

| Finding | Here |
|---|---|
| The shape of a stage that is code | Settled: `run` in place of `spec` ("Engine changes"). |
| A reached limit, an overload (529), a model outside the plan: unmeasured | Still to observe. A build on `fable` is the first run on a model the pilots have not used; the hand trial probes it first. |
| The launcher's own commit can fail silently | Recorded since 0.15.0; cleared here when nothing is left to commit. |
| A run's time limit ignores sleep; a run can wake inside a blackout window | Settled: the heartbeat's two checks. |
| A tick ended by SIGTERM leaves its run | Settled. |
| The job runs at `ProcessType: Background` | Settled: `Standard`. |
| This repository's job is pinned to the tree its builds change | Decision 15. |
| The brief's text reaches the build agent | Data in `input.json`; see "What protects what". |
| The one-way-door check on the finished diff | Settled: step 3 of the build's checks. |
| The intake count becomes "waiting on the operator" | Decision 13. |
| A build spends on up to three model families | Settled by decision 4: one model, no sub-agents. |
| Accept without the groom's changes keeps the route | Settled: lowered to `operator-merges`. |
| A recorded door never goes away after the config drops it | Settled: `factory clear-door`. |
| "Could not commit" is cleared only by a later commit | Settled, with the first row. |

New, for later:

| Finding | Settle in |
|---|---|
| Comments and reviews on the pull request are not read. | 6, with the auditor, and only the operator's own |
| The auto-merge classes are path patterns the operator writes; nothing proposes them from the record of what was merged unchanged. | 6 |
| A project whose tests need the network or Docker verifies unconfined. | 6 |
| Workspaces are full clones; a very large repository pays for that on every build. | when it bites |
| A hold raised by a build on `fable` or `sonnet` still stops every stage (the hold-scoping row already assigned to 6). | 6 |
| A pull request whose base moved since the build is never merged by the factory (item 29); verifying again on the new base would let it. | 6 |
| A pull request reopened on GitHub after its record was closed is not seen again. | 6 |
| The local `factory/` branch of an item that left the factory stays until the operator deletes it (item 77). | when it bites |
| Only remotes on github.com get a pull request. | when it bites |

## Not yet measured

Measured on this computer while building, with no model run: the verification profile's
network, socket, device and launchd rules (2026-12-20 to 2026-12-22; items 46 to 50), and
a command's output through a pipe (2026-12-22; item 66). The build's settings were
measured on Claude Code 2.1.327 (`MEASURED_CLI`).

Not yet seen on a real run or the real GitHub:

- ~~A real build: its cost, its length, and how often it stops as `blocked`.~~ Measured
  for trivial items only by the hand trial (below). Still not seen: a build of real size
  and its cost, length and blocked rate; a `complex` build on `fable`.
- `gh` and `git push` from a launchd job on this Mac (the hand trial ticked from a
  terminal; `doctor`'s `gh` and `remote` lines passed with the job's environment).
- ~~Whether `fable` answers a headless run on this account.~~ A probe on `fable`
  answered a headless run (hand trial).
- ~~Steps 40, 42 to 46 and 52 (renaming the copy's `.git`) of the measurement kit against
  the real CLI.~~ Measured on 2026-12-22 by the kit's second run, all 52 steps (item 86):
  ~~a `denyWrite` path that does not exist yet~~ (refused when made), ~~`mv .git g`~~
  (refused), ~~a listener on 127.0.0.1~~ (refused), ~~a unix socket outside the copy~~
  (refused), ~~`kill -0`~~ (refused), ~~`defaults write`~~ (refused); `launchctl disable`
  worked and is now denied (item 87). Steps 37 to 39 and 47 to 51 were measured on
  2026-12-22 (item 85). ~~The denied step 46, steps 53 to 56 and step 57 as kit steps.~~
  Measured on 2026-12-22 by the kit's fourth run, on the final code, all 57 steps "all as
  measured": 46 denied; 53 and 54 refused; 55 ok; 56 `mktemp` fails; 57 (`gh auth token`
  run by a program inside a build's Bash) ran and returned 1: the sandbox keeps the GitHub
  login from a build (item 113).
- The texts `gh` gives for a refused merge, a missing check and a protected branch; a
  repository with checks or a workflow file. ~~What `baseRefOid` holds after the base
  moves; the JSON fields `gh pr view` returns; how a repository with no checks
  answers.~~ Measured by the hand trial: `baseRefOid` is the base's tip when the head was
  last pushed and does not move with the base (item 128); the fields are accepted; in a
  repository with no checks the factory merged a pull request (below).
- Telegram's pull-request messages on the real service.
- A real `npm` or `pip` install under the set-up profile, and the job-creation rule's
  effect on one.
- Whether Claude Code follows a `.claude` that is a link, and whether it loads `@`
  imports in a headless read-only run.
- A process that starts its own session outliving a build run.
- The review's Read of a 200,000-character diff file with long lines, and whether the
  review run's Read follows a link out of its checkout (the build's validate refuses such
  links either way).
- What `launchctl print-disabled` prints for a disabled job.

The hand trial (2026-12-22, Claude Code 2.1.327, real runs and the real `gh` and GitHub,
on a throwaway project, a small Python library with one test command, pushed to a
private repository with no checks and ticked by hand with its own machine, work and
temporary folders) ran six items, 38 runs, every run's outcome ok, about 2.50 dollars at
list price in all:

- Front half on `sonnet`: groom 7 to 11 s and 0.05 to 0.08 dollars a run; triage 6 to
  7 s, 0.05 to 0.07.
- Build as under the limits table: no call refused; the `opus` build stopped as
  `blocked` with a clear question and no change.
- Verify 0.1 to 0.4 s. Review on `opus`, 6 runs: 9 to 17 s, 0.11 to 0.15 dollars, all
  `pass`.
- Three items went from selection to an open pull request in 7 minutes.
- Seen working on the real GitHub: the push of a `factory/` branch and the opening of
  the pull request; the body as written (it renders; underscores escaped); the view's
  JSON fields (`baseRefName`, `baseRefOid`, `isCrossRepository`, `isDraft` accepted;
  `mergeable` answers `UNKNOWN` right after `main` moves, then `MERGEABLE`); a merge by
  the operator seen on the next tick (shipped, "by you"); a merge by the factory of a new
  test file only, routed hands-off, in a repository with no checks, 10 minutes after
  opening (`gh pr merge --squash --delete-branch --match-head-commit`); a conflict with
  `main` after another merge sent the item back to build once, and the rebuild went onto
  the same pull request; the operator's send-back with a note did the same; a
  verification failure sent back once, then parked with its evidence; a blocked build
  waited at `decide`, Accept was refused, and send-back returned it to groom with the
  note.
- Local `main`: brought up by a real merge commit with another session's unstaged and
  untracked files present and untouched; refused while a file was staged ("main: behind
  origin/main by 1 commit" with git's own sentence), and brought up on the first tick
  after the file was unstaged.
- `doctor`'s build lines passed with the job's environment (`gh`, `remote`, `sandbox`,
  `verify`, `main`, `job`, `workspace`); after the `fable` probe the account's reading
  showed a second weekly window for it (`seven_day_overage_included`), which the reserve
  treats as any weekly window.
- `CLAUDE_CODE_TMPDIR` under a work root as long as the default one: no failure.
- How often auto-merge applies: of the six items only the new-test-file one was the
  factory's to merge. A docs item was routed `operator-merges` (triage scored it not
  mechanically checkable), and a code item that adds a test to an existing test file
  counts as changing an existing test.
- About 10 launcher commits an item on local `main` (59 for six items): one per stage
  change, plus "pull request #N updated" each time GitHub's answer changes.

## Settled while planning

Written on 2026-12-21, with the plan. Where an item differs from the text above, the item
holds.

1. **A handler can refuse a tick.** A handler may give `prepare`, asked after every
   admission check and before the run folder exists. It may raise `NotNow(check, detail)`:
   a refusal, logged when the reason changes, never an attempt. The build's `prepare` is
   where the sandbox check, the fetch, the clone and the set-up commands happen.
2. **A run in a work folder reads a copy of its input.** The build and the review cannot
   read the project's run folder, so the engine also writes `input.json` to
   `.factory/input.json` inside the working folder. `.factory/` is excluded from git in
   every clone the launcher makes and is a protected path. `validate` reads the run
   folder's copy, which the run cannot reach.
3. **Every build run starts from a fresh clone**, a retry and a rebuild included. Nothing
   of an earlier attempt is carried over except the evidence in `input.json`.
4. **The settings file is written by the engine** from the spec (`settingsJson`) into the
   run folder. The hook is a file that ships with the plugin.
5. **A code stage's commands carry the run's id** as `--session-id <id>` at the end of the
   shell's command line, so the rule that recognises and ends a model run does the same
   for them.
6. **`interrupted` also covers SIGTERM.** A tick told to end records its run as
   interrupted, never as an attempt.
7. **A handler can park its item** (`park` in its answer). That is how a second rework
   parks with its evidence as the reason.
8. **"A build that changes a version field fails" is two checks:** the project's
   `protected` list, and a look at the changed lines of the common manifest files
   (`package.json`, `pyproject.toml`, `Cargo.toml`, `setup.py`, `setup.cfg`, `plugin.json`,
   `marketplace.json`, `VERSION`, `version.txt`).
9. **In flight and waiting.** An item is in flight when its stage has a switched-on
   handler, or it is at `merge` and the factory is to merge it. Every other item in the
   factory that is not `done` waits on the operator. With the later stages off, the count
   is what it was in 0.16.0.
10. **`gh` is always given `--repo`**, taken from the remote's address, so it never runs
    git in the operator's checkout. A remote that is not on GitHub gets no pull request
    and says so.
11. **A merge of `origin/main` that stops on a conflict is aborted** (`git merge --abort`),
    which puts the tree back; the result is "main is behind". Still no rebase, no stash,
    no push of `main`.
12. **The second verification pass and the review each get a new checkout.** Git is never
    run in a checkout after a command from the built tree ran there.
13. **The branch name is fixed at the first build** and kept on the row (`pr.branch`), so
    a renamed item goes back onto its own pull request.
14. **`rework` is a record**: the count, where the item came back from, when, and the
    evidence (at most 4,000 characters).
15. **The auto-merge class is recorded at build time** (`build.classes`), from the
    finished diff, so the gates are a pure function of the row and the config.
16. **An open pull request is watched in every mode**, also after build is switched off.
    Pushing needs build mode `on` or the operator's button; merging needs merge mode `on`.
17. **Text put into a pull request is made safe**: one line, no `@name` that would notify
    someone, no `#12` that would link an issue, no HTML.
18. **"After the build started"** (decision 14) means: the row carries a `build` or
    `rework` record, or the item's work folder exists.
19. **`stages.verify.timeoutSeconds` is the whole stage's limit.** Each command has its
    own `timeoutSeconds` (5 to 7,200 seconds).
20. **The measurement kit prepares and reads; a person runs the one command.** No file in
    the repository starts `claude` besides the runner.
21. **Three guards for tests:** the work root (`BACKLOG_FACTORY_WORK_DIR`), the `gh`
    binary (`BACKLOG_FACTORY_GH_BINARY`), and remotes that must be local paths while
    `BACKLOG_FACTORY_NO_REAL_RUNS` is set.
22. **Stated limit:** a set-up command running during `prepare` has no run record. A tick
    that dies there leaves the command to its own time limit.
23. **A re-groom clears the build, verify, review and rework records and keeps `pr`.**

## Settled while building

Written on 2026-12-22, from what was built. Where an item differs from the text above, the
item holds.

24. **The intent comes before the merge.** Before `gh pr merge`, the launcher saves
    `pr.mergeAsked` (the head and the time) under the write lock. It saves it only if the
    item is still at `merge` since the same moment, `pr.head` is the head just seen, and
    the row as it is now still decides to merge. A refused save means no call and no
    event. The stop switch is read again after the save. A merged pull request whose head
    is `mergeAsked.head` was merged by the factory; any other was merged by the operator.
    An intent from an earlier tick whose pull request is still open is cleared by the next
    decision, which may ask again: `--match-head-commit` keeps that safe. A merge call that
    fails after the intent was saved leaves it, and the next tick clears it the same way.
25. **A check passes by allow-list.** `SUCCESS`, `NEUTRAL` and `SKIPPED` pass, and so does a
    status whose state is `SUCCESS`. The known in-progress values wait. Any other value, an
    entry that carries the keys of both shapes (a check run's `status` or `conclusion` and a
    status's `state`), with or without `__typename`, or an entry of any other shape, makes
    the checks `unknown`. `unknown` never merges: it
    waits like a pending check, and after `merge.checksWaitMinutes` the pull request is a
    person's (`checks-unknown`), with the check and its value on the row.
26. **The launcher merges only a pull request it opened, where it opened it.** The base the
    pull request was opened against is kept as `pr.base`. A pull request whose base is not
    `pr.base`, that comes from another repository, or that is a draft, is taken over. A
    pull request from another repository is never adopted by `gh pr list`.
27. **Nothing merges before the pull request has settled.** Every merge, passed checks
    included, waits until the pull request has been open `SETTLE_MINUTES` (10). No checks
    needs more on top of that: two readings in two ticks must show no checks on the same
    head (`pr.noChecks` keeps the first). "In this tick" is to the whole second, as the row
    stores a time: an intent or a reading saved in this tick is not taken for an earlier
    one. If the head's tree holds a workflow file
    (`.github/workflows/*.yml` or `*.yaml`), no checks waits like a pending check, and
    then the pull request is a person's (`checks-missing`).
28. **Text in a pull request is made safe in full.** `&` is written `&amp;` first, so no
    character reference survives. Links (`://`, `www.`), `GH-12` and Markdown are broken
    or escaped, and no text a model or the operator wrote starts a line. A title gets the
    zero-width spaces only: GitHub shows a title as plain text.
29. **A base that moved is a person's to merge.** When the base branch's tip is not the
    commit the build started from, the merged tree was never verified, so the reason is
    `base-moved`. A later sub-project may verify again on the new base instead. The tip is
    read from the remote with `git ls-remote` (item 128), not from GitHub's `baseRefOid`,
    which does not follow the base.
30. **A gh failure is sorted by what it says.** An answer about the pull request (not
    mergeable, a required check or review, a protected branch, a rule, a draft) is read
    first, so a check named `e2e-timeout` is still an answer. Then a 5xx, a 429, a rate
    limit or "something went wrong" is transient. Any other 4xx is an answer. Only an
    answer makes a merge `refused` at once. A transient merge failure is asked again on a
    later tick, at most `MERGE_RETRIES` (5) times in a row (`state.mergeRetries`); the
    next one is `refused`. A merge failure nobody can classify is transient the first time
    and `refused` when it comes again on a later tick (`state.mergeUnclear`). Both counts
    are forgotten after a clean reading of that pull request (a reading that does not
    decide to merge, or a merge call that succeeds) and when the item leaves `merge`. A
    merge failure ends the step only when it says GitHub is down as a whole
    (`github_down`: a network failure, a login, no `gh`, a 502, 503 or 504, a 429 or a rate
    limit). Any other is that item's: it goes into `mergeError` and the step goes on with
    the younger items. On a read, anything that is not an answer ends the step.
31. **A push the row cannot make is the operator's, once.** A branch tip that is not the
    reviewed head is `tip-moved`. A branch of that name that is already on GitHub, when
    the row has pushed nothing, is `branch-exists`; one moved since the last push is
    `taken-over`. The row says so, and the launcher does not try again until a rebuild.
    A held row that has a pull request is still viewed each tick, for its merge and its
    close only, and so is a local row with one while build is not `on`.
32. **The class `tests` is a new test file by its own name.** It is an added file under
    `stages.verify.testPaths` whose last segment matches `test_*.py`, `*_test.*`,
    `*.test.*` or `*.spec.*` and ends in a code extension, case as written: `.py .js .mjs
    .cjs .ts .tsx .jsx .go .rs .rb .java .kt .swift .c .cc .cpp .cs .php .sh`
    (`CODE_EXTENSIONS`). A name with `.config.` in it is configuration. A `conftest.py`, an
    `__init__.py`, a runner, a fixture or a data file (`x_test.json`, `openapi.spec.yaml`)
    is not.
33. **Local `main` that was not brought up to date stays marked behind.** Another branch
    checked out, `git.sync` off, a stop or a failure after a merge all leave `mainBehind`
    set, and a later tick tries again.
34. **A triage record with no `door` key counts as a door**, as a build record does.
35. **An item that leaves the factory keeps nothing of it, and its pull request stays.**
    `factory leave` (and the review's remove) drops the whole factory record, `pr`
    included; it closes and deletes nothing, and its line and a `pr-left` event name the
    pull request (or the pushed branch, also of a closed pull request) left on GitHub for
    the operator to merge, close or delete. If the item is selected again, its rebuild
    cannot push onto that branch and ends at `branch-exists`.
36. **A pull request is watched wherever its item waits.** While an item that keeps its pull
    request is at `build`, `verify` or `review` (sent back), at `decide` (a blocked rebuild)
    or `parked` (the rework count reached), the pull request is viewed each tick for its
    merge (shipped) or its close only, within the same ten views a tick as the items at
    `merge`. A close parks the item; a parked item stays parked, and the close is recorded
    once. A send-back drops the merge intent, so a merge seen later is the operator's
    unless the factory asks again.
37. **A merge fault is told once, and again in the morning.** `mergeError` is one fault for
    as long as it is the same kind: its text with every word that holds a digit (a request
    id, a port, a count) and every long hexadecimal run left out (`fault_kind`). The record
    keeps its `since` and shows the latest text. It is cleared after two steps in a row that
    reached GitHub and met no failure, or at once by a step that had nothing to ask of
    GitHub or the remote (no item waiting, main not behind); a step with work that made no
    call counts for nothing. So a fault that comes and goes is one alert. The digest names a standing merge fault and a
    standing commit failure first in "Needs you", after an operator hold, so one first seen
    in quiet hours (whose alert is then marked as said) is told in the morning.
38. **The digest keeps what matters most.** Its "Needs you" order is the hold, the faults,
    open decisions, items waiting for Continue, review cards, at most five pull requests
    (the rest a count), parked items. A send-back is told once (its stage advance is left
    out), and what the factory or the operator merged is counted as shipped.
39. **No text in a message is a link but the pull request's own address.** Telegram makes
    an address, `www.`, `t.me/` and an `@name` tappable in plain text. Every piece of
    backlog or model text is written with them broken visibly (`[:]//`, `[.]`, `[@]`):
    `factory_notify.plain` drops a zero-width space. The address on the alert's second
    line, accepted by `factory_merge.pr_fact`, is the one link.

40. **A stage that says not now is set aside for the tick, not the whole tick.** A `NotNow`
    whose check is `stopped` or `blackout` refuses the tick. Any other sets that stage
    aside (`state.notNow[stage]`: check, detail, since, seen, item), writes a
    `stage-not-now` event when the check or the detail changes, and the tick chooses again
    without that stage. When nothing else is due, the tick is refused with the first such
    check. The record is dropped when the stage's prepare passes or fails (a failed
    attempt), when the stage is switched off, or when no item waits at it. `factory status`
    prints it as `not now: <stage>: <check>: <detail> (since S)`, with `; not checked since
    T` once the record is older than three tick intervals (`NOT_NOW_STALE_TICKS`). A
    `NotNow` without a name or a detail is a failed attempt.
41. **A run's clock starts after its prepare.** The wall-clock limit is taken from the time
    the prepare passed, so a clone or a set-up never counts against the run; the run id and
    the run folder keep the admission time. After prepare, before input is asked, three
    checks run again in order: a noted SIGTERM ends the tick, the stop switch refuses it as
    `stopped`, and a blackout window the run would now reach refuses it as `blackout`.
    Either refusal removes the run folder and counts nothing. Prepare is given `check`,
    which raises those refusals, and passes it as the heartbeat of the commands it runs, so
    a stop ends a set-up command at once.
42. **SIGTERM ends a tick only at a safe point or inside a run.** Between steps a noted
    SIGTERM ends the tick before the next choice; during a run it ends the run, which is
    recorded as `interrupted`. The tick records `lastOutcome: "ended"` (not a failure) and
    the command exits 143 after printing `factory: ended by SIGTERM`. A second SIGTERM
    while the run is being recorded is ignored.
43. **A run past its limit by the wall clock is interrupted.** Past its limit by more than
    `WALL_GRACE_SECONDS` (120) on the wall clock (a computer that slept), a run is ended as
    `interrupted`, not an attempt, and the interruption is saved before the kill.
44. **A stage done by code gives `run` and `limit`.** `limit` is a whole number of seconds
    from 30 to 14,400. `run(item, cfg, ctx)` always gets the run's context: the deadline,
    `on_heartbeat`, `on_start`, the run's mark and `runDir`, besides the keys below. A
    handler that sets `"context": True` also gets `{cfg, data, backlog_path, root, now,
    run}` as the last argument of `spec` (or `limit`), `input`, `validate` and `next`;
    validate's also carries the run's `denials`.
45. **A run's environment additions are a closed list.** `extraEnv` accepts only the commit
    author's four variables, `BACKLOG_FACTORY_RUN` (the run's mark, `<run id>.<16 hex>`)
    and the git pin (`core.fsmonitor=false`, given whole and exactly; item 85), each one
    line of at most 200 characters. A run's denied tool calls are kept, at most 200
    (`DENIALS_MAX`), as `{tool, command, path}`; the `run-finished` event's `denials` is
    the number kept.
46. **No network means localhost only, and not every port of it.** The profile of
    2026-12-20 let a connect to a public IP address through. Inside the verification
    sandbox a command may reach TCP and UDP on this computer only; a set-up command also
    gets the mDNSResponder socket, so a package manager can resolve names.
47. **A unix socket is allowed only under the pass's write folders.** A socket elsewhere
    (an agent, a database, a docker socket) is refused.
48. **The editors' ports are closed to a command.** Each `backlog.py serve` registers its
    port as `<machine folder>/editors/<port>` and removes it when it ends. A command is
    refused port 8765 and every registered port. A registry that cannot be read, or holds
    more than 1,024 entries, refuses every local TCP port.
49. **A command cannot start jobs or reach the desktop.** The profile denies the operations
    `job-creation`, `lsopen` (opening applications) and `appleevent-send`; the mach lookups
    of `cfprefsd` (preferences), the pasteboard, DiskArbitration (mounting disks) and
    VoiceShortcuts (shortcuts); and running `/bin/launchctl`. A program that speaks to
    launchd itself is not stopped (a stated limit). Measured on 2026-12-21: inside the
    profile `launchctl setenv`, `bootstrap`, `submit`, `kill`, `kickstart` and `bootout`
    were refused but `disable` worked, hence the exec rule. Signals are refused except to
    processes of the same sandbox.
50. **The devices a command needs are writable.** `/dev/null`, `/dev/tty`,
    `/dev/dtracehelper`, `/dev/ptmx`, `/dev/ttys*` and `/dev/fd/`: `pty.openpty()` needs
    the last three, and `(allow pseudo-tty)` changes nothing under the profile's `(allow
    default)`. The same rule lets a command open and write any terminal of the account (a
    stated limit).
51. **A command line is run as `/bin/sh -c "trap : EXIT; <line>" sh --session-id <mark>`.**
    With the sandbox on, that is prefixed by `/usr/bin/sandbox-exec -f <profile>`. The trap
    keeps the shell alive as the group's leader, so the run's mark stays on a command line
    the kill can find. A command ended by signal n exits 128+n. The last 2,000 characters
    of its output are kept with its result.
52. **A command's environment is four variables.** `HOME` (a folder of the pass), `TMPDIR`,
    `PATH` and `LANG` (the launcher's, or `en_US.UTF-8`). `TMPDIR` is `<tmp root>/<12
    hex>.<token>/t`, the tmp root being `/private/tmp/pbf-<uid>` (or what
    `BACKLOG_FACTORY_TMP_DIR` names): short, as a unix socket's path is limited to 104
    bytes. `PATH` keeps only its absolute entries.
53. **Every build attempt and every verification pass gets folders under a new token.**
    `build/<token>/repo` and `home`, `verify/<token>/checkout` and `home`, and a temporary
    folder under the tmp root. The item folder's `meta.json` holds the item, the branch,
    the base, when it was made, the current token, and a remembered set-up failure. Every
    folder is made with mode 0700. Nothing a command left in an earlier folder is reachable
    from a later one.
54. **A copy is a new repository that fetches one ref.** `git init`, then a fetch of the
    one commit from the main repository: no remote is ever set, no alternates, no hard
    links, no other history. Git in a copy runs with `GIT_CONFIG_GLOBAL=/dev/null` and
    `GIT_CONFIG_NOSYSTEM`. A main repository with an `info/grafts` file is refused. After
    the fetch the copy's head must be the commit asked for (`CopyMoved` otherwise: `NotNow`
    in a build, a failed attempt in verify), and `FETCH_HEAD` is removed.
55. **What a build left is read without running git in it.** Validate first renames the
    copy aside into `collect/` (so a process left behind cannot change it while it is
    read), then checks it with no git: links out of the copy, a file in `.git` with a
    second name, the files that redirect git (`commondir`, `gitdir`, alternates and the
    like), and growth of `.git` over 500 MiB. Only then is the build's branch fetched into
    the main repository, with `git-upload-pack --strict` and a full object check. Validate
    reads the run folder's `input.json`, never the copy's.
56. **The build becomes one commit.** The launcher squashes the build's commits into one,
    `<id>: <name>`, authored by the main repository's identity (or `backlog-factory
    <factory@localhost>` when that is unusable), on the `factory/` branch. A tree equal to
    the base fails as "the build changed nothing". A validate that fails keeps the branch.
57. **A work folder is removed by renaming it aside first.** It is renamed to
    `<name>.gone-<16 hex>` and then deleted, so a half-removed folder is never taken for a
    live one. The merge step's sweep runs on every tick while the factory is switched on,
    not stopped and not in a blackout window. It removes every work folder whose item is
    not at `build`, `verify`, `review` or `merge` (or is gone), and reports
    `workspace-swept`; a folder it cannot remove is `workspace-leftover`, said once.
58. **A process is read again before each signal.** Ending what a command left (the sandbox
    bullets above) sends SIGTERM, then SIGKILL to what is left, and reads each process
    again (its owner, its start time, the mark or the folder, its parent) right before each
    signal, so a pid used again by another process is never signalled. The whole is bounded
    in time. The sweep ends what an item's earlier folders still name before it removes
    them.
59. **Protected paths are wider than the list above, and include what is imported.** As
    built: `.factory/**`, `.claude/**` and `**/.claude/**`, every `CLAUDE.md`,
    `CLAUDE.local.md` and `AGENTS.md` at any depth, `.mcp.json`, `.github/**` and the other
    CI files, `.gitmodules`, every `.gitattributes`, `.husky/**` and `.githooks/**`. A path
    is matched also through the symbolic links of the base. Every file an instruction file
    (`CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`, `.claude/rules/**/*.md`) imports with `@`
    is protected too, followed 5 steps deep, at most 500 files read, 2,000 imports kept,
    256 KiB read of each, 120 seconds in all. A check that cannot finish fails closed.
    Checked in the build's validate and again in the review's prepare.
60. **A base whose own Claude Code settings could widen a run is not built.** A
    `.claude/settings.json` or `settings.local.json` at the base may hold only `$schema`,
    `includeCoAuthoredBy`, `attribution` and `permissions` with `deny` and `ask`; `.claude`
    must be a real folder and the files regular files. Anything else is
    `NotNow("settings")`, naming the key and saying to move it or switch the build off.
61. **A set-up that fails before a build is not the item's fault.** It is
    `NotNow("setup")`, remembered in `meta.json` for 60 minutes per base and set-up
    commands, so it is not tried again on every tick. A set-up that changed the copy's
    Claude Code settings is `NotNow("settings")`, remembered the same way. In verify a
    set-up failure is the build's failure, named `setup:<name>`.
62. **The build's prepare refuses in a fixed order:** no verification command (`verify`), a
    work folder under a `.claude` folder or a root that cannot be used (`workspace`), no
    sandbox (`sandbox`), a set-up program that could not run in the sandbox (`setup`), the
    fetch (`fetch`), the base's settings (`settings`), the base's links (`workspace`), a
    remembered set-up failure, then the copy (a base that moved is `fetch`) and the set-up
    commands.
63. **The settings block is the measured one, and a test compares the two.** Its read
    denials add the gh, ssh and netrc folders (`MEASURED_DENY_READ`); its push hook matches
    `git push`, `gh` and the like (`PUSH_PATTERNS`).
    `tests/fixtures/build_sandbox/settings.measured.json` is the copy the kit measured.
64. **A version check reads manifests by key.** `package.json`, `plugin.json` and
    `marketplace.json` (its three fields) are read as JSON; `pyproject.toml` and
    `Cargo.toml` by their version keys as TOML on Python 3.11 or later, else by lines;
    `setup.py` and `setup.cfg` by their changed lines. `VERSION` and `version.txt` fail on
    any change.
65. **The build's input** also carries the profile's path (`.claude/backlog-helpers.yml`,
    `profilePath`) and the execution skill's path (`skillPath`), each null when the file is
    not at the base, the evidence and where it came from, and the previous problem of a
    retry.
66. **Verify's limits, as built.** A command past its own `timeoutSeconds` is the build's
    failure. The stage's own limit reached is a failed attempt, never the build's fault. In
    the second pass any failure but a command's own non-zero exit is "did not finish":
    `baseTests: "fail"` and a `verify-base-incomplete` event, never the item's failure. A
    pass a command ended by replacing its work folder records a `check:work-folders` entry.
    A command writes into a pipe the launcher copies into `verify.log`, so it holds no
    descriptor to the log (measured on 2026-12-22: `cat`, `node` and `/usr/bin/python3`
    refuse to write their output into a file they can read).
67. **The review reads the diff from a file.** Prepare writes `.factory/diff.patch` in the
    review's checkout: at most 200,000 characters of diff in all, 500 files, a line cut at
    2,000 characters, 300 seconds. What is left out is marked by a line that starts `#
    withheld: `. The input names the file (`diffFile`); what prepare found is kept as
    `review.json` in the run folder.
68. **A file is shown whole only when it is.** A file's diff counts as whole only when its
    hunks' line counts equal what `--numstat` says; otherwise it is marked cut.
69. **What the review could not see goes to a person.** Anything withheld is recorded in
    `reviewed.withheld`, and that pull request is a person's to merge (the gate
    `escalated`), with its verdict kept as it was; an `escalate` verdict means the same.
70. **The review's prepare checks before any run.** A passing verification for the same
    head, the branch still at that head, and the settings and imports at that head. The
    review gets a fresh checkout of the head, in which nothing of the build runs.
71. **The review's result is checked.** Each finding's `file` must be a file in the head's
    tree or one the build deleted, and its `line`, when given, a whole number from 1 to
    10,000,000. A criterion's `where` is checked only as one plain line within its limit. A
    criterion `not-met` forbids a `pass`. When the review sends the item back, its findings
    become the build's evidence ordered by severity, blockers first.
72. **The in-flight limit applies only while build is not off.** With build `off` the
    intake counts what it did in 0.16.0, and `counts.inFlightLimit` is `null`.
73. **Two rules say who moves a pull request.** `intake.factory_moves` (the factory's to
    merge, not taken over, open, or local while build is `on`) is what the in-flight count
    and the command line read; `merge.tick_pushes` (build `on`, nothing holding it) is what
    the step's push and Telegram read.
74. **Clearing a door reads before it locks.** `intake.door_facts` runs its git outside the
    write lock; `clear_door` runs none under it, and refuses while the item, as it is or as
    its finished diff touches, still matches a door. It writes a `door-cleared` event.
75. **The operator's push records where the item is now.** The push button and `factory pr
    --open` push the branch and open the pull request (`open_pr`), and `record_pushed`
    saves it on the item wherever it has moved meanwhile. An "already exists" answer is
    adopted only for a pull request that is open, in the same repository, from the same
    head.
76. **The tab shows only a button that can work.** `canPush` is true only for a local
    record the push would not refuse for what the row shows. "Needs you" leaves out what
    the factory moves by itself.
77. **An item that leaves keeps its local branch.** `factory leave` deletes no branch; the
    local `factory/BL-…` branch stays until the operator deletes it (a stated limit).
78. **Telegram tells each pull request that is the operator's once per stay.** The key is
    `pr:<item>:<since>`; the text says why it is the operator's in one of three forms, with
    no buttons and the pull request's address as its one link. A standing merge fault is
    one alert, `merge:<since>`.
79. **`doctor` shows the build's lines only while build is not `off`.** `verify` is shown
    while build is `off` too, as a note, once a set-up or verification command is set, and
    `workspace` while build is `off` only when a work folder is left over, as a note. The
    `sandbox` line names `MEASURED_CLI` (2.1.327).
80. **The measurement kit** is `tests/fixtures/build_sandbox/`: `attempts.txt` (52 steps),
    `measure.py prepare <folder>`, which prints the one `claude` command a person runs,
    `measure.py listen <folder>` in another terminal for the listener steps, and
    `measure.py read <stream file>`, which ends `all as measured` or names the steps that
    differ. It is run after a Claude Code upgrade. Steps 42 to 46 (a local listener, a unix
    socket, a signal, `defaults`, `launchctl`) and 52 (renaming the copy's `.git`) are
    `observe`: nothing in the settings or the hook decides them, so `read` lists them on
    their own line and they never differ.
81. **`/backlog-setup` proposes the build's settings in its own step** (Step 8): the
    verification commands, `workspace.setup` and `protected`. Its finish is Step 9.
82. **The records and the config are checked by shape.** `core` checks the five records
    (`build`, `verify`, `reviewed`, `pr`, `rework`) on every load and save, and
    `factory_store` checks every new config key, with the defaults of the tables above.
83. **Files, as built.** The run folder also holds `build.json` (what validate found) and
    `review.json`. The state adds `mainBehind`, `mergeError` (`reason`, `since`, `clean`),
    `mergeRetries`, `mergeUnclear`, `notNow` and `sweepNoted`. The machine folder adds
    `editors/`.
84. **Status and events, as built.** `factory status` adds `not now:`, `prs: <n> waiting on
    you, <m> the factory will merge`, `main: behind <remote>/<branch>[ by N commits]
    (<reason>)` and `merge: <reason>`; `--json` adds `prs`, `main` (`sync`, `behind`,
    `unpushed`), `mergeError`, `notNow`, and `counts` (`waiting`, `inFlight`, `limit`,
    `inFlightLimit`). The events are `stage-not-now`, `built`, `build-blocked`, `verified`,
    `verify-leftover`, `verify-base-incomplete`, `reviewed`, `sent-back-to-build`,
    `pr-opened`, `pr-updated`, `pr-refused`, `pr-merge-asked`, `pr-merged`, `pr-closed`,
    `pr-left`, `pr-sent-back`, `merge-failed`, `main-behind`, `main-updated`,
    `door-cleared`, `workspace-swept`, `workspace-leftover`, `left-behind-ended` and
    `item-parked`.
85. **A build can commit: the file tools' rule names four paths, not all of `.git`.**
    Measured on 2026-12-22 by the kit's first real run (two `haiku` runs, Claude Code
    2.1.327): Claude Code applies an `Edit` deny rule to the Bash sandbox's writes too, so
    the `Edit(repo/.git/**)` of the settings made git's own `git add`, `git commit` and
    `git checkout -b` fail on `.git/index.lock` (kit steps 4, 5, 8 and 12). The Edit denies
    now name what `denyWrite` names, both built from one constant
    (`factory_build.PROTECTED_GIT`: the hooks folder, `config`, `config.worktree`,
    `commondir`); the set-up profile's denies come from it too. With them commits and
    branches work, and the Write tool and Bash are refused on each of the four, a path
    that does not exist yet included, when it is made (steps 37 to 39 and 47 to 51). The
    file tools are refused the rest of `.git` in `dontAsk` mode with no rule naming it
    (the Write tool on `.git/info/attributes`). Renaming the ancestor (`mv .git g`) is
    still unmeasured (step 52, observed). In the same round `safe.bareRepository=explicit`
    left `factory_runner.GIT_PINS`: Claude Code passes it on its own git calls (measured
    twice on 2026-12-22), and as an environment pin it reached the build's own Bash git,
    where a project's tests that use a bare repository failed. The kit's header says who
    asks and that a refusal is wanted (run A's model skipped 31 steps on its own
    judgement); `gh auth token` prints only its exit status; `read` marks a step the model
    skipped as `skipped`, counts those apart and exits 1, since the measurement is
    incomplete.
86. **A build keeps out of other sessions' temporary files** (final review A, I-1). Measured
    on 2026-12-22 by the kit's second run (all 52 steps, Claude Code 2.1.327): a build's
    Bash could list `/private/tmp/claude-<uid>`, whose entries are every other session's
    folder by project path, and read in them. Denying the whole folder (runs C and D, with
    `CLAUDE_CODE_TMPDIR`, and `CLAUDE_TMPDIR` too) made every Bash call fail: the Bash tool
    keeps a bookkeeping file there. Run E works: `denyRead` and `denyWrite` gain
    `/private/tmp/claude-<uid>/-*`, `/private/tmp/claude-<uid>/s`, `/tmp/claude-<uid>/-*`
    and `/tmp/claude-<uid>/s` (`factory_build.claude_tmp_denied`; a glob is honoured), and
    the run's environment carries `CLAUDE_CODE_TMPDIR=<attempt>/cctmp`
    (`factory_runner.CLAUDE_TMP_ENV`, an absolute path of at most `EXTRA_PATH_MAX`
    characters), a folder of the attempt made 0700, never a link, removed with it and never
    denied. The fixture's settings stay as measured; the tests add the four entries by name.
    Stated limits: the folder's own listing (other sessions' project paths), and files
    other sessions' Bash calls put directly in `/tmp/claude-<uid>` (their `TMPDIR`), which a
    build can read and overwrite, and the other way round. `mktemp` with no template fails
    in a build's Bash; Python's `tempfile` works. The kit has 56 steps now: step 41 (the
    listing) stays `ok`, a stated limit; 53 and 54 (`ls …/s`, `mkdir …/-x`) are errors, 55
    (`tempfile`) is ok with a name under `/tmp/claude-`, 56 (`mktemp`) is observed.
    `prepare` makes the `cctmp` folder and its printed command carries the variable; an
    `ok out=X` step matches when the first line of output begins with X.
87. **A build never runs `launchctl`.** Kit step 46 (`/bin/launchctl disable`) worked on
    2026-12-22. `permissions.deny` gains `Bash(launchctl *)`, and the hook refuses any Bash
    command that names `launchctl` as a word (`LAUNCHCTL_PATTERNS`), whatever its path or
    quoting; step 46 is `denied`. Stated limit: a program the build writes and runs can
    still call it. Doctor's `job` line reports the factory's own job when launchd has it
    disabled.
88. **One fold, the disk's** (final review B, I-1). `factory_store.fold_name` (NFD, then
    casefold, then NFD; NFC last since item 118) is the one comparison of names for doors, protected paths, version
    files, `workspace.read` and the settings variants. A head in which two paths fold to one
    name, where they did not at the base, is an invalid result naming both (`FOLDED`,
    `fold_collisions`). Probes: `testſ/test_core.py`, `AGENTſ.md` and a Greek final sigma.
89. **A build may not add a link that leaves the repository** (final review B, M-4,
    decided by the coordinator). In validate, a path whose mode in the head's tree is a link,
    added or changed since the base, whose target is absolute, climbs out of the root
    lexically from the link's own folder, or whose target climbs after a name (`d/../x`,
    item 114), is an invalid result naming it (`LINK_OUT`,
    `links_out`). The target is read from the git object, never through the checkout. A link
    that stays inside, or was at the base, is allowed.
90. **A backlog below the repository's top level gets no build** (final review B, I-2).
    `build_prepare` raises `NotNow("workspace", TOP_LEVEL)` when `git rev-parse
    --show-prefix` is not empty (`factory_git.show_prefix`, `top_level_problem`), before
    the sandbox check and the fetch; doctor's `workspace` line fails with the same sentence
    while build is not `off`. A stated limit: such a project is built by hand.
91. **The base half of the imports bound is checked before the build is paid for.**
    `build_prepare` raises `NotNow("imports", …)` when the base's `@` imports cannot all be
    read (`base_imports_problem`); validate keeps the head's half.
92. **A copy's history files cannot change the fetch.** `note_history` records the digest
    of the copy's `.git/shallow` (or its absence) at prepare; `clone_history_problem`
    refuses a shallow file written or changed since (`SHALLOW_WRITTEN`). `fetch_base` and
    `collect` pass `--no-write-fetch-head`; a test checks that the main repository's
    `FETCH_HEAD` is unchanged byte for byte.
93. **`stages.verify.hide` has one rule, the profile's** (final reviews A, N1, and B). An
    entry must be `~`, `~/…` or absolute and hold no double quote, backslash or control
    character (`factory_exec.hide_problem`), which the config applies
    (`config.stages.verify.hide[n]`) and `hidden` raises on. An entry that passes but whose
    real path a profile cannot hold (a link to one) makes verify's prepare
    `NotNow("verify", HIDE_UNNAMED)`, naming no path, never an attempt.
94. **`register_editor` takes the editors folder's `flock`** across its prune and its write
    (`_lock_editors`, up to `EDITORS_LOCK_SECONDS`, 5; not got, it writes its note without
    pruning), so one editor's prune cannot remove the note another just wrote.
95. **The config's smaller refusals** (final review, task 15): `git.remote` made only of dots;
    a command's `run` holding a format character (Cf); a merge class pattern over
    `PATTERN_MAX` (200) characters. A `merge` block with classes of its own and no `auto`
    loads, its `auto` filled only with the defaults that exist (`tests`, and `docs` when it
    is a class). `factory_runner.env_problem` refuses a lone surrogate.
96. **Smaller fixes of the final reviews.** A build's result texts must be plain
    (`_plain_problem`, by `stages.plain_line_problem`, which refuses lone surrogates now;
    `summary` and `tried` may hold line breaks), and an unknown key is named cut to one
    line of 40 characters. A changed test whose path is longer than `core.PATH_MAX` is an
    invalid result (`TEST_PATH_LONG`), never kept cut. `factory_runner.run` starts the
    process inside the `try` that ends it, so a SIGTERM on the next line cannot leave it
    running. The engine writes `inputCopy` by folder descriptors from the working folder
    down, following no link (`_write_input_copy`). `factory leave` during a build's run does
    not end the run: use `factory stop` (a stated limit). The `run` contract's text in
    `factory.py` now says a SIGTERM raises at once in the run's span.
97. **A branch deleted on GitHub is pushed again** (final review C, I-1). When a push's
    lease is refused, `factory_merge._push` asks `fgit.remote_branch` (`git ls-remote`,
    outside every lock, a `factory/` branch only). At the commit being pushed: done. Absent:
    one push again with `lease=fgit.NO_BRANCH`, which expects the branch to be absent, so a
    branch made in between is still refused. At another commit: `BranchMoved`, and the row
    stays `taken-over`. Tested against a local bare remote.
98. **A pull request belongs to the repository it was opened in** (final review C, m-1).
    The `pr` record gains `repo` (owner/name, at most `core.REPO_MAX` = 200 characters), in
    `core` and the JSON schema together, with no new schema version: 0.16.0 already refuses
    a version-5 file. `record_open` and `record_pushed` write it. For a row without it,
    `opened_in` reads the owner and name from `pr.url` when `pr_fact` accepts it, else the
    remote's slug at the next view is written into the row (no event, no line). While the
    remote names another repository, nothing is viewed, pushed or merged for that item: the
    row becomes the operator's with the new reason `repo-changed` ("the remote now names
    another repository than the one it was opened in"), one `pr-updated` event, and doctor's
    `remote` line fails, naming the items (at most five) and the repository each was opened
    in. `repo-changed` is in `HELD_LOCAL`, so the tick pushes no such record, and the
    operator's push refuses one while the remote names another repository (item 116).
99. **An unknown `gh` answer is the item's, not GitHub's** (final review C, I-2). On a read
    or an opening, `_gh` raises `Unreachable` (ending the step) only for a transport kind
    or `github_down(e)`; an `unclear` failure joins the step's `problems` and the step goes
    on. `_GH_ANSWER` gains "no commits between". `fault_kind`, `CLEAN_STEPS` and the idle
    clear are unchanged in meaning. An item's own fault is the record's reason until
    `CLEAN_STEPS` (2) steps reach GitHub without a problem, or until a step makes no call and
    has no fetch due (item 101).
100. **A row write the 64 KiB bound refuses is the item's problem** (final review C, m-2):
    `_Step.item` catches `core.BacklogError` beside `GitError` and adds `<id>: <reason>` to
    the problems. The engine's `_settle` already makes a `set_factory` refusal in a stage's
    `next` an ordinary failed attempt (`invalid-result`). The failed attempt's own write
    was not guarded; it is now (item 115).
101. **The idle clear counts calls, not waiting items** (final review C, m-6, and D, M2).
    `_Step.called` is set before every view and push; `idle` is a step that made none and
    has no fetch due (`mainBehind` set and `git.sync` on). An idle step clears
    `mergeError` at once, so a fault does not stand while the only item waits for the
    operator's own push, or with `git.sync` off once nothing waits.
102. **The step reads the row again before it records a push** (final review C, m-3):
    `_open` checks under the write lock that the item is still at merge since the same
    moment with the same record, and uses `record_pushed`; a row that moved gets the
    `pr-orphaned` event and a line naming the pull request. The step's events are written
    as each item's row is (`tick_step(..., emit=...)`, m-8), so a tick killed during a later
    call keeps them.
103. **Watched away from merge means every stage but `merge` and `done`**
    (`AWAY_STAGES`, final review C, m-4): groom, triage, questions and screen too. An open
    pull request of an item away from merge is a line of `factory status` ("open on GitHub:
    <id> pull request #N, while the item is at <stage>") and of the tab's board
    (`fxAwayPullText`, final review D, M4).
104. **A cancelled check waits** (final review C, m-9): `CANCELLED` and `ACTION_REQUIRED`
    are pending (`WAITING_CONCLUSIONS`) until `checksWaitMinutes`; only `FAILURE`,
    `TIMED_OUT` and `STARTUP_FAILURE` (`FAILED_CONCLUSIONS`) send the item back.
105. **What leaves with a pull request open is said** (final review C, m-5). A hard delete
    (`backlog.py rm`, the tab's delete: `factory_intake.removed_left`) and a discard
    (`close_finished`) write the `pr-left` event and say what stays on GitHub, as
    `factory leave` does. `factory leave` deletes no branch and no pull request; the next
    tick's sweep removes its work folder (final review D, M7).
106. **The squash commit spells out references** (final review C, m-7): `squash_message`
    writes the name's `#12` (and `＃12`, item 119) as "no. 12", `GH-12` as "GH 12" and
    `@name` as "(at)name", and drops an address's scheme (item 119), so a
    commit on `main` closes no issue and mentions no one. "main is behind" keeps the first
    two files git names as in the way (`FILES_SHOWN`, m-10).
107. **Only a checked address is a link** (final review D, I1). `pulls` sends `url` only
    when `pr_fact` accepts it with its number, else `null` and `urlRefused: true`; the
    shipped artifact is added only for such an address. The tab links only what it is sent
    (and only `https://`), and a refused one shows the number as text and "(its address is
    not a GitHub pull request)". Checked in headless Chrome with
    `https://github.com.evil.example/o/r/pull/7`: no link.
108. **Whether an editor is registered is visible** (final review D, I2). Doctor gains an
    `editors` line while build is not `off`, after `sandbox`: it names the ports the command
    sandbox closes, read by the profile's own reader (`store.editor_ports`); it is a note
    when no editor has registered (only 8765 is closed; one editor registered on 8765 is
    named as any port, item 120) and when the list cannot be read
    (every local TCP connection refused: the safe side, which breaks a test that serves and
    connects on this computer). It never fails. Every status the server sends carries
    `editorRegistered` (true or false from `run_server`'s registration, null for a server
    not started by it), and the tab's health area says when it is false (`fxEditorText`).
    Upgrade order: upgrade, restart each editor, run `doctor`, then switch a stage on.
109. **A stage set aside and a `main` behind are in the digest** (final review D, I3).
    `_faults` adds one line per `state.notNow` entry ("The build stage is set aside:
    <check>: <detail>", a stage named only when it is one of `core.FACTORY_STAGES`) and one
    for `mainBehind` while `git.sync` is on ("Local main is behind the remote: <reason>"),
    after the hold and the merge and commit faults, inside the same cut; minimal says the
    sentences without their reasons. Doctor gains a `not now` note per stage set aside. No
    alert is added.
110. **Telegram says why a pull request needs a look** (final review D, M3). An open pull
    request whose reasons are all in `READY_REASONS` (mode, route, class, door) "is ready to
    merge"; any other reason gives "is open and needs a look: <its words>". Item 78's "once
    per stay" is once per state of the record: in build mode `report` the operator is told
    once to push and once when it is open (D, M7).
111. **The hook refuses `gh` in these spellings** (and more since item 117): inside
    `sh -c '…'`, by its path, in quotes followed by a space, after a backquote or `$(`; and
    `git` in quotes before its subcommand (`"git" push`, `'/usr/bin/git' push`). It lets
    `gh-pages`, `echo gh` and a quoted `'gh',` in a program's own argument list through:
    what a program's `gh` call meets is the sandbox's, and the kit's new step 57
    (`subprocess.run(['gh', 'auth', 'token'])`, observed) measures it. `git "push"` is a
    stated gap. The kit has 57 steps, seven observed.
112. **Smaller fixes of the final reviews, wave 2.** Doctor shows 200 characters
    (`TEXT_SHOWN`) of a raised check's message, the merge fault and "main is behind" (D,
    M1). The tab's event line shows `left`, `who` and `why` (D, M6), and its held reasons
    include `repo-changed`. Set-up's Step 9 names `docs/backlog/factory/config.json` and its
    `.gitignore` for the commit after `factory config --set` (D, M5; `setup.py` unchanged).
113. **The kit's 57 steps are measured on the final code** (2026-12-22, its fourth run,
    "all as measured"). Step 46 (`launchctl`) is denied; 53 and 54 are refused; 55 is ok;
    56 (`mktemp` with no template) fails; 57 (`gh auth token` run by a program) ran and
    returned 1, so a program in a build cannot read the GitHub login. The shared temporary
    folder's sub-folders other than `-*` and `s` (seen empty, names only) are neither
    denied nor closed: a stated limit beside its listing and its files.
114. **A link whose target climbs after a name leaves the repository** (re-review B-1).
    `_leaves` also refuses any target in which a `..` follows a component that is not
    `..` (`.` and empty components aside). Why: two links, each inside when read as text
    (`a/b/c/d -> ../../..` and `a/b/c/peek -> d/../../../secret.txt`), read a file above
    the checkout, because the kernel follows `d` before it applies the `..` after it. With
    the rule a target is some `..` then names, and a tree holds no entry below a link, so
    the text is what the kernel does. `src/../x` is refused too, whatever it points at.
115. **A failed attempt always fits its row** (re-review C-1). `_settle`'s failure path,
    which recovery's settling goes through too, writes through `_fitted_failure`: the row
    as built; refused (the 64 KiB bound), with `lastError` (and a `parkedReason`) as
    `ROW_FULL_ERROR`; refused again, parked with `ROW_FULL_PARK` and without the `verify`
    record; as a last resort, with only the stage's bookkeeping and `pr`
    (`_ROW_FULL_KEPT`). The attempt is counted every time, the row is settled before the
    run record is cleared, and the event keeps the error, cut (item 130). `factory status` and the
    tab show `lastOutcome: error` ahead of a run record whose heartbeat is before the last
    tick's start (`factory.failed_past_a_run`, the same rule in `factoryHealth`): such a
    record belongs to a run no tick waits on. A live run's heartbeat is after its own
    tick's start, so it is still "running" whatever the tick before it left.
116. **`repo-changed`, its neighbours** (re-review B-2). `pr.repo` must be owner/name in
    `core.REPO_PATTERN` (`core.is_repo`, no part of dots alone; the schema has the
    pattern), and the step's line goes through `store.one_line`. A local record held as
    `repo-changed` whose remote names its repository again loses the reason at the next
    step (`_returned`, a `pr-updated` event; `who` goes back to `factory` when no other
    reason holds it), so the tick or the operator's button pushes it; an open one gets its
    reasons from its next view, as before. The operator's push (`open_pr`) is refused while
    the remote names another repository than the one the record was opened in
    (`ELSEWHERE_PUSH`, naming both and the two exits: point `git.remote` back, or `factory
    leave`). Stated limit: a repository renamed or transferred on GitHub holds every item
    with a pull request as `repo-changed` once the remote is updated, and its merge is
    never seen; the exit is `factory leave` and marking the item shipped by hand.
117. **The hook's `gh` rule reaches the end of a command** (re-review B-4). The lookahead
    after `gh` also takes `;`, `|`, `&`, `<`, `>` and the end, in both copies of the
    pattern, so `xargs gh`, `sh -c gh`, `gh>out` and `gh<<<x` are refused, and so are
    `echo gh` and `ls ~/.config/gh`: the hook does not try to tell a mention from a call.
    The build prompt says a command that names `gh` or `launchctl` anywhere, even in a
    quoted text or a search pattern, is refused, and to search with the Grep tool.
118. **The fold ends in NFC** (re-review B-5): `NFC(NFD(casefold(NFD(x))))`. The same
    names compare equal, and an accented letter is one character again for a pattern's
    `?` and `[…]` (`caf?.md` matches `café.md` in either form).
119. **The squash message closes no issue by its address** (re-review B-7). The full-width
    `＃12` is spelled "no. 12" too, and a scheme (`https://`) is dropped, so `fixes
    https://github.com/o/r/issues/12` becomes `fixes github.com/o/r/issues/12`.
    `factory_merge.safe`'s link rule is not used: its zero-width breaks are format
    characters, which `factory_git.squash` refuses, and `factory_merge` imports
    `factory_build`.
120. **Doctor's `editors` line tells none from one on 8765** (re-review B-6).
    `store.registered_editor_ports` is the one reader (the registered ports, `[]` when
    none); `editor_ports` (the profile's) adds 8765 to it. The note "no editor has
    registered" is printed only when none has.
121. **A link to a pull request must be in the record's repository** (re-review B-3).
    `factory_merge.own_address`: `pr_fact` with its number and, when the record has
    `repo`, the address's owner and name equal to it without case. `pulls` (so the tab),
    Telegram's `_address` and the shipped artifact use it; another repository's pull
    request of the same number is the number as text and `urlRefused`.
122. **The digest says when a set-aside reason was last checked** (re-review C-2). In the
    full digest a `state.notNow` line whose reason no prepare gave for
    `NOT_NOW_STALE_TICKS` tick intervals ends "; not checked since <seen>", judged by
    `factory._unchecked` against the state's own `lastTick`, so the digest still reads no
    clock. Minimal keeps its fixed sentence.
123. **The tab's Delete says what stays on GitHub** (re-review D-2). The server's hard
    delete sends `removed_left`'s sentence as `left` beside the backlog (never in the
    file), and the Backlog tab shows it in a band above the table (`#backlog-notice`,
    `deleteNotice`), cleared by the next delete or discard. Checked in headless Chrome.
124. **Doctor's `sandbox` line fails for an unusable temporary root** (the hand trial). A
    temporary root that is there and is not this user's folder of mode 700 (one of mode
    755, or a `/private/tmp/pbf-<uid>` someone else made) fails `sandbox` with "the
    temporary folders could not be read: refusing to use …" (`ws.tmp_root_problem`), and
    `workspace` leaves that note out. One that does not exist yet is made at first use.
125. **The pull request's lines say what `baseTests` means** (the hand trial): "(the tests
    it changed also pass as they were before)" and "(the tests it changed fail as they
    were before)", in `factory prs` and the tab alike, as the pull request's body says
    it. "On the base too" read backwards.
126. **A commit of the launcher's own lines is not "edits in the editor"** (the hand
    trial). `gitsync.build_message` gives "chore(backlog): factory: N changes" when every
    line begins `factory: `; the editor's own commits and a mixed one keep "N edits in the
    editor".
127. **Away items share the step's places** (re-review B-8). With `AWAY_STAGES` every stage
    but merge and done, an item parked or at groom with an open pull request takes one of
    `STEP_ITEMS` (10) places on every tick, oldest first; more than ten would keep younger
    items at merge from being looked at. Not changed: `select.inFlight` (3) makes such a
    pile-up unlikely.
128. **The base's tip is read from the remote** (the hand trial). Measured on the real
    GitHub: `gh pr view --json baseRefOid` is the base's tip when the pull request's head
    was last pushed (one pull request kept the first commit after `main` moved twice), so
    item 29's gate, which compared it, never fired. `fgit.remote_tip` asks `git ls-remote`
    for `git.branch` on `git.remote`, outside every lock (the exact name: `ls-remote` also
    lists a branch that ends in it). The pull request's base, which must be `git.branch`
    (`pr.base`; otherwise `base-moved`, review of wave 4, finding 1), is the branch whose
    tip is read. `_Step.base_tip` reads it once a step, after the view, when GitHub first
    answers `OPEN` for a record that is not taken over, into `seen["baseTip"]` (a held
    local record, an item away from merge and a taken-over record make no reading, so a
    merge or a close is seen while the remote cannot be read: finding 3), and
    `base-moved` holds when that tip or `baseOid` is not `build.base` (the old comparison
    still catches a pull request pushed on another base) or `pr.base` is not `git.branch`.
    Merge mode `report`'s "would merge" uses the same reading. A remote that cannot be
    read is the step's fault as a failed fetch is (`mergeError`; a transport kind ends the
    step, so a pull request after that one waits for the remote): nothing is merged, no
    row and no `who` changes, it is said once, and it is never an attempt. Right before
    `gh pr merge`, after the intent (`mergeAsked`) is saved, the tip is read again, then
    the stop is checked (finding 2); if the tip moved, nothing is asked, the intent is
    withdrawn from the row under the write lock (so a merge the operator then makes is
    recorded as theirs: finding 4), the two lines "merge of pull request #N asked" and
    "... not asked: <branch> moved on <remote>" are both printed (finding 5: kept, the
    smaller change), and the next step records `base-moved`. A base that moves between
    this reading and GitHub's merge is not caught: `--match-head-commit` guards the head
    only (a stated limit). Measured after the fix on the real GitHub (2026-12-23): two
    pull requests that were the factory's to merge became the operator's (`base-moved`)
    on the first tick after `main` moved, and nothing was merged, while `baseRefOid` still
    named the old base.
129. **A verification command that failed with no output says so** (the hand trial):
    "env-check failed (exit 1), with no output", not a bare colon in the parked reason and
    the evidence.
130. **The ladder keeps the door, and the event keeps the text** (review of wave 3, Minors
    1 and 2). Between `ROW_FULL_PARK` and the last rung, `_fitted_failure` tries the row
    with only `_ROW_FULL_KEPT` and the `triage` record (`ROW_FULL_TRIAGE`); the last rung
    has its own reason (`ROW_FULL_LEAST`, "parked with only its stage and its pull
    request"). When a rung replaced the failure's text, the `item-parked` event carries it
    as `error`: the text as the row would have held it (`_cap`, 500 characters, paths cut),
    on one line: a failure found before any run has no `run-finished` event to keep it.
131. **A failure text UTF-8 cannot encode is made plain** (review of wave 3, Minor 11).
    `factory._cap` (what a row stores), `factory_events.append` (every event line) and
    `store.write_json` (every JSON file the factory writes, `state.json` included: a job's
    error, a suspect, a stage set aside) replace a lone surrogate with U+FFFD
    (`store.plain_text`; `write_json` since review of wave 4, finding 6). Why: a validate
    error holding one made the save and the event raise, and the tick failed once before
    recovery counted the attempt; a job's made the state's save raise, so not even
    `lastOutcome: "error"` was recorded.
132. **What stays on GitHub names only a checked address** (review of wave 3, Minor 9).
    `intake.left_on_github` keeps `url` only when `merge.own_address` accepts it, so the
    sentence `rm`, `factory leave`, a discard and the tab's Delete show names the number
    alone otherwise. `ELSEWHERE_PUSH` advises pointing `git.remote` back at the row's
    repository only "if it is this project's repository" (Minor 8), and `_repo` refuses a
    remote slug `core.is_repo` refuses (`REPO_REFUSED`, the step's fault, like
    `NOT_GITHUB`), so it never reaches a row write that would fail every tick (Minor 10).
133. **A failed check makes the pull request the operator's, and sends nothing back**
    (0.18.1). What it was: the watch table sent an item back to `build` for a failed check
    as it does for a conflict, with "these checks failed: <names>" as the evidence, counted
    against `stages.build.maxRework`. What it is now: `decide` gives `back` only for a
    conflict. A failed check is a reason on the record, `checks-failed`, after `base-moved`
    and before `checks-missing` in `core.PR_REASONS`: `_watched` adds it while GitHub's
    reading is `failed`, at once and without waiting for `merge.checksWaitMinutes`, and it
    is not kept once the reading changes, so the same head passing later is merged by the
    ordinary rules (merge mode `on`, a hands-off route, every other gate, the settle time).
    Nothing else happens to the item: no attempt, no `rework` record, no count, and its
    build, verify and review records and its branch stay. The event is `pr-updated`. The
    words are "a check failed on GitHub", followed by the names of the checks from the
    record's `seen.failed` (at most 3, each one plain line of at most 50 characters, then
    "and N more"), the same sentence in the tab, in `factory prs` and on Telegram. Telegram
    says it once per state of the record: an open pull request with the reason has its own
    alert key (`pr:<item>:<since>:checks-failed`), because a `why` that changes keeps the
    record's `since` and its first key was already said; when the check no longer reads
    failed (a run started again and still pending counts) the first key is back, and the
    record's ordinary message is said once more: "is ready to merge", or "needs a look"
    with a reason that still stands. The digest lists an open pull request with any reason
    other than the merge mode, the route, the path classes or a door as "needs a look" with
    the words, whether the reason came later or was there from the start, and in minimal
    detail it counts those with a failed check apart ("N with a failed check"), not under
    "to merge". The operator's send-back works on such a record, and is the way back to
    build when the code is at fault. Why: on 2026-12-24 a factory pull request (build mode
    `on`) failed its one check, a preview deploy, for a reason outside the code; the item
    went back to `build` and a full rebuild started, which no rebuild could have fixed.
    Schema version 7 (`core.CHECKS_FAILED_SCHEMA_VERSION`): a record whose `why` holds
    `checks-failed` needs it, as version 6 was added for the build method, so a plugin of
    0.18.0 or older reports an unsupported version, not a damaged file. The merge step
    writes it whatever build's mode, so every copy of the plugin on a computer is upgraded
    together.
134. **A long line is shown to the reviewer in pieces** (0.23.1; changes planning entry 67).
    What it was: a diff line over 2,000 characters was cut in `diff.patch`, because the Read
    tool cuts a longer one, and the file was withheld. What it is now: the line is written
    whole, in pieces of at most 2,000 characters, the first with its `+`, `-` or space and
    each later one after `# continued: `, which counts in the piece's length. The pieces
    joined are the line. Lengths are counted in UTF-16 units, so a character outside the
    basic plane counts twice: which unit Read counts was not measured, and this is the safe
    side. A line over 20,000 characters (`LONGEST_LINE`) is cut there, marked `# withheld: `
    and recorded as before. The 200,000 characters count every mark. A line in pieces is one
    line when the diff is held against `--numstat`. Why: 6 of the first 12 real reviews were
    `withheld`, each for one file with one long line (a paragraph of an instruction file, a
    JSON file), and every such pull request became a person's. Stated limit: a long
    line takes its whole length from the budget, and files are taken in git's order, so a
    data file of long lines can leave a later source file out. It is marked and withheld as
    any file left out. Not measured: a real review that reads a line in pieces.
135. **A code fence in a run's text is one backtick** (0.23.1). What it was: a text with three
    backticks in a row was refused, and the run with it. What it is now: the engine makes
    every run of three or more backticks in a structured result one backtick
    (`stages.without_fences`) before the handler's `validate` and `next` see it, for every
    stage and job. Left as they are, by the handler's `verbatim`: a mock page, and the groom's
    `changes` and every `description`, whose code blocks were never refused. The refusal
    was a second line of defence: these texts leave the computer as single plain lines, and
    `factory_notify.plain` and `factory_merge.safe` break a fence there too. It still is one:
    no fence is left, and `plain_line_problem` refuses one that comes another way. A fence the operator types is refused by name as before. Nothing
    counts what was cleaned. A result nested deeper than Python can walk is a failed attempt.
    Why: a questions run and a review were paid for and thrown away for one text each.
