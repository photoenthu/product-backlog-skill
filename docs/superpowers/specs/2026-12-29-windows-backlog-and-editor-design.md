# The backlog and its editor on Windows

A Windows PC should be able to keep a backlog: add and rank items, use the editor with auto-commit,
and run `/backlog-setup`. Asked for by the maintainer on 2026-12-29: native Windows, no WSL2, no
sandbox. They approved the split into three releases and the outline of this one. Planned release:
**0.31.0**.

| Release | What the PC gets | Spec |
|---|---|---|
| **1 (this one)** | The backlog, the editor, `/backlog-setup` without the factory | this file |
| 2 | The factory that ranks, checks and asks: Task Scheduler, ending a run, Telegram | to come |
| 3 | The factory that builds, reviews and merges, without a sandbox | to come |

## Why

Nothing of the plugin starts on a standard Windows PC today. Found on 2026-12-29 by simulating Windows
on a Mac (Unix-only modules and names removed, no time zone data), **not yet on Windows itself**:

| What | Where it stops |
|---|---|
| Every command, `add` included | `core.py` asks for the zone `America/New_York` when it loads. Windows has no time zone data, and Python then raises `ZoneInfoNotFoundError`. |
| The editor | `server.py` loads the factory's modules, and those load `pwd` and use `os.O_DIRECTORY`, which Windows does not have |
| Saving the factory's settings | `factory_store._validate_read` loads `pwd` |

With those three out of the way in a scratch copy, the factory's status, the settings and the operator's
steps answered in the same simulation. So the work is a few places, not a rewrite.

## Ways considered

| Way | Why, or why not |
|---|---|
| **One small module for what differs, used by the code there is** | Chosen. The Mac's code stays as it is, and what is special about Windows is in one place. |
| `if` lines for Windows wherever something differs | The same rule (a lock, a safe replace) would be written many times and would drift. |
| A separate Windows edition | Two programs to keep equal, for one user. |
| Need `pip install tzdata` | A step before the first command works, and the plugin has promised no installs. |

## 1. What the PC needs

- Windows 10 (1809) or later, which is what Claude Code asks for.
- **Git for Windows.** Auto-commit needs git, and the skills' commands are written for its Bash. Claude
  Code uses that Bash when it is there. PowerShell alone is not enough for the skills.
- Python 3.9 or later. No packages.

## 2. The module for what differs

New: `skills/new-product-backlog/scripts/compat.py`. Pure stdlib; it imports no other module of ours, so
`core.py` can load it first. It holds:

| Part | On Windows | On a Mac or Linux |
|---|---|---|
| Time zones | Uses the copy we carry when the system has no data | The system's data, as now |
| Lock for the backlog | `msvcrt.locking` on a lock file outside the project | `flock` on the folder, as now |
| Replacing a file | Tries again for up to 2 seconds when another program has the file open | `os.replace`, as now |
| Writing text | Always `\n` line endings, UTF-8 | The same bytes as now |
| Output of the commands | UTF-8 | As now |

**Time zones.** The data files of the `tzdata` package (about 600 zones, a few hundred KiB; Apache-2.0,
its licence file beside them) go into the plugin. They are used only when `ZoneInfo("America/New_York")`
cannot be found, so a Mac never reads them. All zones, not only that one, because blackout windows,
quiet hours and the digest take any zone name. The plugin carries them because it must work right after
it is installed.

**The lock.**

- One file for each backlog, in `%LOCALAPPDATA%\product-backlog\locks\`, named by a hash of the
  backlog folder's real path in Windows' own spelling (`os.path.normcase`), so `C:\Work` and `c:\work`
  are one lock. `BACKLOG_LOCK_DIR` names another folder, for tests.
- Windows cannot lock a folder, and a lock file in the project would show up in git. That is why it is
  outside.
- It waits until the lock is free, as now. Windows frees it when the process ends.
- When it cannot be made, the block runs unlocked, as `write_lock` does today: the lock is an addition,
  never a new way to fail.
- Stated limit: two Windows accounts on one PC do not share it.

**Replacing a file.** On Windows a file cannot be replaced while another program (the other writer, a
virus scanner, an indexer) has it open. Every place that writes and then replaces goes through this one
function: `core`, `prioritize`, `factory_store`, `setup.py`. After 2 seconds the error is shown and the
old file is still whole. Reading a backlog tries again in the same way, because a read can meet a replace.

## 3. The editor

| Problem on Windows | What we do |
|---|---|
| Two editors can take the same port without an error (`SO_REUSEADDR` means something else there), and the browser reaches either | Ask for the port exclusively. A port Windows refuses counts as busy, and the next one is tried. |
| Closing the window ends the program without Ctrl-C | The signal Windows sends for it (`SIGBREAK`) does what Ctrl-C does: a last commit, then the end. Windows allows only a few seconds, so with slow commit hooks the change stays uncommitted. It is saved in the file either way. |
| Git names files with `/`, Python with `\`, and a folder can have a short name (`RUNNER~1`) | `gitsync` resolves the repository's root and hands git `/` paths |
| Git's answers are read in the PC's own encoding, not UTF-8 | Every call that reads a program's text names UTF-8 |
| Which kind a served file is comes from the registry, which other programs change | Python's own list is used |
| `C:\`, `\\server\share`, `..\` and `file.txt::$DATA` are new ways to spell a path outside the project | `/file` refuses each, and tests hold it. The check on the resolved path stays the rule. |

`gitsync`'s one rule does not move: it commits by explicit path only, and `IsolationTest` runs on Windows.

## 4. The Factory tab and the factory's commands

The tab opens and shows what the project's files say, because a Mac may be running that project's factory.
One new sentence stands first: **"The factory does not run on Windows yet. What you see and change here
is for the computer that runs it."** `factory.status` sends `runsHere` (false on Windows only), and the
page's lines about installing or checking the Mac's job are left out when it is false.

| Works | Refused, with one sentence and exit code 1 |
|---|---|
| Whatever writes only the backlog and the factory's own files: answers, review cards, drawings, your steps, settings, `status`, `events`, `stop` and `resume` | What starts a program for the factory or installs a job: `tick`, `launchd`, `doctor`, `telegram`, `pr --open` and its button, `clear-door` and its button |

- `factory enable` and the tab's switch work and say the same sentence: the setting is committed, and it
  is for the computer that runs the factory.
- **A process is never asked whether it lives with `os.kill(pid, 0)` on Windows.** There, 0 is the code
  for Ctrl-C, so asking can interrupt the program. No run can be going on, so the answer is no.
- The editor does not note its port in the machine folder: the note is for the Mac's sandbox. The page
  does not complain about it.
- A mock page counts as gone: it exists only on the computer that made it.
- An item whose records a Mac's factory wrote shows as it does on the Mac.

## 5. `/backlog-setup`

It does what it does on a Mac, up to the factory step, which is skipped with one line: "the factory
does not run on Windows yet".

- **Line endings do not make a changed copy.** Git for Windows usually turns `\n` into `\r\n` when it
  checks files out. `setup.py` hashes a skill's files, so every untouched copy would look edited there.
  It now hashes with `\r\n` read as `\n`. The hash of a file with `\n` stays what it was, so records made
  on a Mac hold.
- `$HOME/...` in the profile's `cli_path` is found also when Windows sets no `HOME`.
- When `inspect` finds no Bash from Git for Windows, it says so, and the skill names it first.
- The plugin gets a `.gitattributes` with `* text=auto eol=lf`. All 210 files of the repository have `\n`
  today, so no file changes.

## 6. How the skills call Python

Python from python.org has no `python3` on Windows, and Windows may answer to that name with a page of
its Store. So the skills that name `python3` get one short paragraph near their first command:

> On Windows, run these commands in Bash. Where a command says `python3`, use the first of `python3`,
> `py -3` and `python` that answers `--version` with 3.9 or later, and use it for all of them.

The skills: `new-product-backlog`, `backlog-setup`, and the seven templates. The templates change, so the
next `/backlog-setup` in a project on any computer offers the upgrade, as with any change to them. The
README says it once and gets a section "On Windows".

## 7. Testing

No Windows PC is at hand, so GitHub runs the tests: `.github/workflows/tests.yml`, on every push to
`main` and when started by hand.

- `windows-latest` with Python 3.9 and the newest Python, `macos-latest` with the newest. The four suites
  of `CLAUDE.md`, the three `.mjs` ones included.
- It may only read the repository, holds no secret, and names each action it uses by commit.
- **It reports and blocks nothing.** The maintainer pushes to `main` directly, and the rule to run all four
  suites before a push stays.

**Tests left out on Windows.** A test file about what is not there yet says so in one line at its top
(`support.not_on_windows("release 2: ...")`), and is reported as skipped with that reason. These are the files
about runs, the tick, jobs, Telegram's reader, git copies, commands, the sandbox, verification and the
review's checkout. All others must pass, among them `core`, `schema`, `server`, `write_lock`, `gitsync`,
`prioritize`, `mdview`, `settings`, `asks`, `steps`, `manual_only`, `backlog_setup` and
`backlog_helpers_templates`. A test holds the list of left out files, so none is added in silence.

**New tests**, on Windows unless it says otherwise:

1. Every module loads. (Also on a Mac, with the simulation, so a new Unix-only import is seen before a push.)
2. `add`, `edit`, `list` and `serve` in a new project, from Git Bash, with an item name in Japanese and an emoji.
3. Two processes add 50 items each to one backlog: 100 items, no error. The same with a third that keeps
   reading it.
4. Two editors started on one port get two ports, and each answers for its own project.
5. An edit in the editor becomes one commit of the owned files alone, and the file in git has `\n`.
6. Ctrl-Break ends the editor with a last commit.
7. Each spelling of a path outside the project is refused.
8. Every read of the editor's server answers for a backlog with every factory record in it, and each
   refused action gives its sentence.
9. `/backlog-setup`'s script on a project checked out with `core.autocrlf=true`: installed copies are
   `current`, and a second run has nothing to do.
10. With the system's time zones removed, the carried copy gives the same times as the system's. (On a Mac.)

**On a Mac nothing may change.** The whole suite passes there unchanged, but for tests of the parts named above.

## 8. What this does not do

- No factory on the PC: releases 2 and 3.
- The editor does not start by itself when you sign in. It is started by hand, or by asking Claude.
- The older `product-backlog` skill (the Markdown one) is not looked at.
- A test on GitHub's machine is not your PC: its virus scanner, a OneDrive folder and the Store's Python
  are seen first on yours.

## Asked of a real Windows machine

Before the code, these were facts from documentation or memory. `tests/windows/facts.py` put them to GitHub's
`windows-latest` on 2026-12-29 and 2026-12-30 (Python 3.9 and 3.14), through `.github/workflows/windows-facts.yml`:

| Asked | Answer |
|---|---|
| Can two servers share a port? | Yes, silently. With `SO_EXCLUSIVEADDRUSE` the second is refused (error 10048 or 13). |
| Does Ctrl-Break arrive, with time for a commit? | Yes, as `SIGBREAK`. Closing a window can be tried on a PC only. |
| What does git make of paths and line endings? | It prints `/`. `core.autocrlf` is `true` for the whole system, a commit turns `\r\n` into `\n`, and git **warns about line endings ahead of whatever else it says**. |
| What answers to `python3`? | On GitHub's machine a real one. A PC without it can be tried on a PC only. |
| Is Python 3.9 there? | Yes. |
| What does a lock do? | `msvcrt` refuses at once, also to a second handle of the same process; the locked byte cannot be read by others; it is free when the process dies. |
| What is missing from Python's `os`? | `pread`, `fwalk`, `killpg`, `getuid`, `fchmod`, `O_NOFOLLOW`, `O_DIRECTORY` and every `dir_fd`. A folder cannot be opened. |

## Settled while building

These override the text above.

1. **The time zones are carried as the `tzdata` package's own wheel** (`scripts/vendor/`, 340 KiB, its licence
   inside), put on Python's path only when the computer has no zones. One file whose checksum can be compared
   with the published one, in place of 600.
2. **The lock files are in `~/.product-backlog/locks`**, not in `AppData`. A Python from the Microsoft Store gets a
   private copy of `AppData`, and two programs would hold two locks for one backlog. (From Microsoft's
   documentation, not tried.)
3. **The lock is one byte far beyond the end of the file**, because a locked byte cannot be read by anyone else.
4. **`/file` refuses every path with a backslash or a colon on Windows**, and a part that ends in a dot or a space:
   Windows reads `file.txt.` as `file.txt`. The page never makes such a path.
5. **`gitsync` passes `-c core.safecrlf=false`.** Git's warning about line endings came before a hook's own words,
   and the editor then showed the warning as the reason a commit was refused.
6. **`inspect` has `gitBash` under `prerequisites`** on every computer; it is null where nothing asks for it.
7. **`clear-door` is refused by the command and the page**, because it reads the finished change with git in a way
   that came later (release 2).
8. **The tests run in three parts on each platform**, each test class in a process of its own
   (`tests/run_all.py`), because one part took over ten minutes.
