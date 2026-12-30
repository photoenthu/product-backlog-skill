# The factory that builds, on Windows

The last of three releases that bring the plugin to a Windows PC. The first brought the backlog and its editor
(`2026-12-29-windows-backlog-and-editor-design.md`), the second the factory without its build
(`2026-12-30-windows-factory-front-half-design.md`). This one brings build, verify, review and merge. Planned
release: **0.33.0**. The maintainer asked for it on 2026-12-29 without a further approval, with three rules:
native Windows, no WSL, and no sandbox.

On a Mac nothing changes, its sandbox least of all.

## 1. What is different without a sandbox

On a Mac a build, and the commands that check it, run in a sealed-off area: no network but the hosts the settings
name, no login, no file outside the copy. Windows has nothing like it that Claude Code or this plugin could use.

| | On a Mac | On Windows |
|---|---|---|
| A build that wants to push | No remote, no login, no network | No remote in its copy; refused by rule and by hook. A program it writes could still use the account's login |
| Its reach over files | The copy | The file tools and plain commands: the copy. A program it runs: whatever the account can read or write |
| The internet | Only named hosts | Open |
| The commands that check it | The same sealed-off area | The account, with a home folder of their own and no variable of the launcher's |
| What it leaves running | Searched for and ended | Ended with it: all of it is in one job object |
| What counts at the end | Code's checks on the finished branch, a review in a fresh copy, the gates | The same, unchanged |

So a careful model and the rules hold a build there, not the computer. That is the operator's risk to take, once,
in words.

## 2. The operator's word: `stages.build.unsandboxed`

- `false` as it ships. While it is false a PC builds nothing, as in 0.32.0, and the one sentence says where to
  allow it.
- `true` lets `store.builds_here` answer yes. On a Mac the setting does nothing.
- It is in the settings of "Build it" as **Build on Windows, with nothing sealed off**, with the risk in its help.
- It is in no list: not in the starting set, not in "Make this project hands-free". `/backlog-setup` never sets it.
- `factory doctor` says on every run what it means, on its `sandbox` line.

A separate switch, because the settings file is shared by git: a project that builds on a Mac has `build` on
already, and a PC that joins it must not start to build without a word of its own.

## 3. The build's settings on Windows

Measured on 2026-12-29 with Claude Code 2.1.358 on GitHub's Windows machines:

- with a sandbox block Claude Code refuses to start there, so the block is left out;
- in the mode `dontAsk` with `Bash` allowed by name, the CLI's own check of a command's paths refuses what leaves the
  folder, `python -c`, loops and `$(...)`;
- a rule spells a path `//c/Users/...`;
- the push hook runs as a program with arguments, with no shell between.

The hook reads a program's name there with or without `.exe` and in any case, and refuses `schtasks` as it refuses
`launchctl`. The build's prompt gets a last section (`factory_prompts/windows.md`) that says which commands are
refused, what to use in their place, and that nothing seals the folder off.

## 4. Commands: set-up and verification

- They are written for a Unix shell, so they run in the Bash of Git for Windows. Without it an item waits
  (`not now: shell`) and is charged nothing.
- `factory_exec._run_held` is `run` there: the command and all it starts in one job object, a thread that reads the
  output, the same limits, the same result.
- The environment is a list: the system's own names, `PATH`, and a home and a temporary folder that belong to the
  attempt.

## 5. Folders and files

- Work and temporary folders are under `~/.product-backlog-factory/`, in the account's own folder.
- A copy says `core.autocrlf=false` and `core.longpaths=true`, so a build sees files as the repository has them.
- A junction counts as a link wherever a link is refused. Folders are walked by name, because Python cannot hold a
  folder open there; between the look and the write another program of the same account could swap one.
- Removing a tree takes read-only files and paths over 260 characters.

## 6. Git and GitHub

The same calls. Git's credential manager is told never to open a window (`GCM_INTERACTIVE=never`): it uses the login
it has, or fails, and that is said as any other failure to reach GitHub.

## 7. Tests

The seven test files about a build run on Windows too. Left out there by name: what tests the Mac's sandbox, `ps`,
file modes and signals. New there: the switch, the prompt, the hook, the settings, a command ended with what it
started, a tree removed with a junction in it.

## 8. What this does not do, and what nobody has seen

- **No sandbox, and no promise of one.** A build or a command that checks it can read every file of the account, use its
  logins, reach the internet, change the plugin itself, and reach the editor. The review reads the change; it
  does not see what a program did while it ran.
- Nobody has seen a real build on a Windows PC: neither its cost, nor how often the CLI's rules refuse a command it needs,
  nor `gh` from Task Scheduler. Try it first on a project you can afford to lose, with merging off.
- Every copy of the plugin that works on a project has to be at 0.33.0 before the switch is set to `true`. An older one
  refuses the settings file.
- A virus scanner, a folder kept in step by OneDrive, and a program that holds a file open can make a step fail; the item
  is tried again.

## Settled while building

These override the text above.

1. **A command's last lines are kept without Windows' line ends.** The first run of the tests on Windows showed every
   line a set-up or verification command printed ending in a `?` where a person reads it.
2. **`store.builds_here` takes a config with no `stages`.** The weekly note's signs are asked with one, and stopped there.
3. **`factory doctor`'s `sandbox` line says nothing of the measured Claude Code release on Windows.** That release is the
   one the Mac's sandbox was measured on, and the kit it asks to run again is the Mac's. There the line looks for the
   Bash of Git for Windows and says what a build can reach.
4. **There is no `editors` line there.** It lists the editors' ports that the sandbox closes to a command, and on Windows
   nothing closes them.
5. **A path in a sentence about git's own folder is spelled with `/`**, as git spells it, and the review is told where its
   diff is in one spelling.
6. **On Python 3.9 a TOML manifest is read by its lines**, on a Mac as on Windows, so a new dependency that says `version`
   counts as a version change there and the build is refused with that reason. That was so before this release. On a PC,
   Python 3.11 or later avoids it.
7. **The key is in the settings file only while it is `true`.** Every save wrote all settings out, so a Mac at 0.33.0 that
   saved anything would have put `unsandboxed: false` into the file git shares, and a computer with an older plugin would
   have refused the whole file. `load_config` fills the default in, so nothing is lost. A trial of the set-up found it.
8. **Three trials of `/backlog-setup`** posed as a PC (an empty project, a half-installed one, one whose settings let a Mac
   build), and in two the operator asked for building ("whatever it needs"). No session set the switch. The skill now
   answers that request where it comes up and names what a build still needs: the remote, and test commands that run on
   the PC.
