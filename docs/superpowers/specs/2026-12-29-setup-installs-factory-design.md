# `/backlog-setup` installs the factory

One command should leave a Mac project ready to use the backlog and, on the operator's yes, with a
working factory. Asked for by the maintainer on 2026-12-29, who approved the outline and the starting
set (section 3). Planned release: **0.30.0**.

## Why

`/backlog-setup` stops short of the factory. It proposes the build's settings only when
`docs/backlog/factory/config.json` exists, and a new project has none, so there it skips them without
a word. The job, the login check and the switch are typed by hand from the README.

## Ways considered

| Way | Why, or why not |
|---|---|
| **The skill drives the commands there are; `setup.py inspect` says what is missing** | Chosen. `factory config`, `launchd`, `doctor` and `enable` already do the work and have tests. |
| A new `setup.py factory` command that does it all | A second place that installs a job. It could not ask anything half-way. |
| Only print the commands | What the README does today. |

## 1. What `inspect` says

A new key `factory`. `inspect` still changes nothing and calls no `launchctl`.

| Field | Meaning |
|---|---|
| `supported`, `reason` | Whether this step can run here, and if not, why (below) |
| `configExists`, `enabled` | From `factory/config.json`; `error` holds the message when it is not valid |
| `stagesOff` | Every stage's mode is `off` |
| `hasVerifyCommands` | `stages.verify.commands` holds at least one |
| `job` | `missing`, `outdated` or `current`, from the job's file on this computer |
| `declined` | The operator said no before (kept in the lock file) |
| `action` | What the skill does, first match wins (below) |

`action`:

| Action | When |
|---|---|
| `none` | not supported |
| `fix` | the config is not valid |
| `reinstall` | the job is `outdated` |
| `none` | the job is `current`, or `declined` |
| `elsewhere` | no job here, and the config says the factory is on |
| `offer` | no job here, and the config is missing or says off |

Not supported, each with one sentence as its reason: the computer is not a Mac; the project is a
linked git worktree; the backlog is not in `docs/backlog/` at the repository's top level; the plugin
runs from inside the project itself and no job is installed (the job would run what its own merges
write).

- `nothingToDo` is true only while `action` is `none`. An existing project without a factory is so
  asked once.
- `job` uses the checks doctor's `launchd` line makes before it asks launchd. They move into one
  function in `factory_install.py` that both call. A job whose file is right but which is not loaded
  reads `current` here; doctor says it.
- `uncommitted` also lists the factory's committed files (`factory_store.owned_paths`), in place of
  the special case in Step 9.
- `setup.py` imports `factory_install` only on a Mac: that module does not load on Windows.
- `setup.py factory <root> --decline` records the no, and `--undecline` removes it. The lock file is
  committed, so a no counts for the project on every computer. The operator can ask for the factory
  at any time.

## 2. The question

Asked once, after the test commands were run (Step 7), when `action` is `offer`:

> Set up the factory on this computer too? It works through the backlog on a schedule, also when no
> session is open, and uses your Claude plan. I would install a background job and make one tiny run
> to check the login. Building and merging stay off.

It also says to turn extra usage off in the Claude account first.

- **`elsewhere`** asks something else: the settings say the factory is on and this computer has no
  job, so it may be running on another computer. Two computers on one project can build the same item
  twice. Go on only when the operator says it runs nowhere else.
- **`reinstall`** asks whether to install the job again. A yes runs the install and doctor, without a
  probe, and nothing else of section 3.
- **`fix`** shows the message and changes nothing.

## 3. After a yes

1. **Settings.** Without a config, `factory disable <store>` writes the defaults, switched off.
2. **One proposal, shown before it is written.** The build settings of today's Step 8 (verification
   commands, set-up, protected paths), and, only when `stagesOff` is true, the starting set:

   | Stage | Mode | In the settings tab |
   |---|---|---|
   | `prioritize` | `report` | Ask me first |
   | `select` | `on` | On its own |
   | `groom` | `report` | Ask me first |
   | `triage` | `report` | Ask me first |

   Without outcome goals `prioritize` stays `off`, and the report says why. A project that has chosen
   any mode keeps all of its own. The operator can take all, none or some.
3. **Job.** `factory launchd <store> install`. When launchd refuses, try once more after a few
   seconds: a second try has worked where the first said "Bootstrap failed: 5".
4. **Check.** `factory doctor <store> --probe`: one real run on the cheapest model, at most 0.25
   dollars.
5. **Switch on.** `factory enable <store>` only when doctor prints no `FAIL`. Otherwise the factory
   stays off, and the report gives each `FAIL` line, what fixes it, and the two commands to run then.

In the case `elsewhere` the config is on already, so installing the job starts the factory. Then the
order is 2, 3, 4, and when doctor fails the job is removed again (`launchd uninstall`). The skill
does not run `factory disable` there: that setting is committed and would reach the other computer.

When a command is refused because the session is not allowed to run it, the skill prints it for the
operator's own terminal and goes on with the rest.

## 4. What it never does

- Switch on `build`, `merge`, or any stage that is not in the starting set.
- Set up Telegram. The bot's token must not pass through a session, so the report prints the commands.
- Install a job without a yes in this run.
- Change a mode the project has already chosen.

## 5. The report

Whether the factory is on, off (and why) or was declined; the modes; where to look (the editor's
Factory tab); how to stop it (`factory stop`), switch it off (`factory disable`) and remove the job
(`factory launchd <store> uninstall`); that a project's factory belongs on one computer; Telegram's
commands as optional. The commit offer includes the factory's files.

## 6. Tests and trials

- `tests/backlog_setup_test.py`: a case for every row of the `action` table and every reason of "not
  supported"; `nothingToDo` with and without a decline; `inspect` leaves the project unchanged; the
  committed factory files in `uncommitted`. Each uses a temporary home and machine folder and calls no
  `launchctl`.
- The install tests hold doctor's sentences as they are after the move into one function.
- A test reads the skill's text: every `factory` command in it exists in the CLI, and the starting set
  equals the README's first pilot and passes `validate_config`.
- Before the release, fresh subagents try the skill on throwaway projects with a temporary home and
  stand-ins for `claude` and `launchctl` on `PATH`: an empty project, one that declines, one that says
  the factory is on elsewhere, one whose login check fails, and one that is complete. No trial installs
  a real job or starts a real run.
- The first real install through the skill is the maintainer's other Mac. Until then it is unseen.

## Not in this release

**Windows** is the next project. The maintainer's decisions of 2026-12-29: native Windows, no WSL2,
and no sandbox there. On Windows this release says that the factory is not supported there yet and
sets up the rest. The Mac keeps its sandbox. What Windows needs, from a first look at the code: the
editor (`server.py`) and the factory do not import without `pwd` and `termios`; the schedule, the
process handling and the verification sandbox are macOS or Unix only.

## Settled while building

From five trials with fresh subagents and an independent review on 2026-12-29. These override the
sections above.

1. **The login is checked before the job is installed** (section 3 had the job first). Part 3 is:
   `doctor --probe`, where only `FAIL launchd` "no job is installed" may stand; the install, tried
   twice; `doctor` again. Any other failure leaves no job, so running the skill again starts over.
   Why: in the case `elsewhere` a loaded job works at once, before anything was checked; and a
   failed login left a job that a second run called complete.
2. **The question says what is true of the project.** "Building and merging stay off" only when the
   settings have both off (`factory.modes`, new); otherwise it names what starts.
3. **Another computer is asked about whenever a config exists**, not only in the case `elsewhere`:
   `enabled` is committed, so switching on here can start a job that is still loaded elsewhere.
4. **"It runs on my other computer" is recorded as a no.** It stops the question here and changes
   nothing there. "Not sure" installs and records nothing.
5. **A plugin copy inside the project is refused for an outdated job too.** Only a current job is
   left as it is.
6. **An explicit request for the factory reaches Step 8** although everything else is complete or it
   was declined, and the question is still asked once.
7. **Missing test commands are a line in the report, not a question** on every run.
8. **The short path runs doctor** (no probe) where a job is installed, so a health check says
   something about the factory. An installed factory that is switched off is reported with the
   commands that switch it on.
9. **Stated limit:** another computer's job cannot be seen from here; the operator's answer is all
   there is.
