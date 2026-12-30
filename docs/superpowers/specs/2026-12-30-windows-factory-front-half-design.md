# The factory that ranks, checks and asks, on Windows

The second of three releases that bring the plugin to a Windows PC. The first
(`2026-12-29-windows-backlog-and-editor-design.md`) brought the backlog and its editor. This one brings the
factory without its build: it ranks, picks, checks and sorts items, asks its questions, draws new screens,
writes the weekly note and uses Telegram. Planned release: **0.32.0**. The maintainer approved the split on
2026-12-29 and asked for this release without a further approval.

The rule stays: native Windows, no WSL, no installs, and on a Mac nothing changes.

## Why this part can come first

Everything here starts one read-only run at a time: `Read`, `Grep` and `Glob`, no shell, no write. Such a run
needs no sandbox on a Mac either. What it needs from the computer is four things: something that starts a tick
every ten minutes, a way to end a run with all it started, locks, and a run's prompt that arrives whole.

## 1. The job: Task Scheduler in place of launchd

| | On a Mac | On Windows |
|---|---|---|
| The job | A file in `~/Library/LaunchAgents`, loaded by `launchctl` | A task of the same name in Task Scheduler, made by `schtasks` |
| Kept beside it | | The same facts as a file in `~/.claude/product-backlog-factory/jobs/`, so `doctor` and `/backlog-setup` can compare without asking |
| Runs as | The account, while signed in | The same: no administrator, no stored password, no window (`pythonw`) |
| Its environment | Written into the job | Made by the launcher from the account's own, by a list of names, so an API key in it never reaches a run |
| Its log | launchd writes it | The launcher writes `launchd.log` (the name stays) and keeps it short |
| The Telegram reader | Kept alive by launchd | Started every minute, and Task Scheduler starts no second one |

- The commands keep their names: `factory launchd <path> install` works on both.
- `schtasks` answers in the PC's own language, so its words are never read: only its exit code, the task's XML
  and one column by its place.
- On battery it runs as on mains. A tick that was missed while the PC slept is made up for once.

## 2. A run and all it started

A process group and a signal are what ends a run on a Mac. Windows has neither, so a run goes into a **job
object** named after its session:

- the program is put into it before its first instruction, so nothing it starts is outside;
- the stop switch, the time limit and the size limit end the whole of it at once;
- another tick can ask by the name whether it is still there, and end it. No number is trusted.
- When the tick dies, its run ends with it. (On a Mac the next tick ends it.)

The launcher holds its tick in the same way, because Task Scheduler ends only the program it started.

## 3. A run's command line

- `claude.exe` is found where its installers put it. The `.cmd` file npm makes is never started: it reads
  characters of an argument as commands.
- The prompt goes in through standard input: a Windows command line holds 32,767 characters.
- The environment is a list of names, as on a Mac, with those Windows itself needs (`SYSTEMROOT` and the like).

## 4. Locks and files

- The machine's run slot, the tick's lock and the reader's lock use `compat.try_lock`.
- `mode 0600` means nothing on Windows. The Telegram secret is in the account's own folder, which other accounts
  cannot open, and the check of its mode is left out there.
- A path a model gives with `\` is read as `/`, as git and the flags' patterns have it.

## 5. No build on this computer

- `store.builds_here` is the one question. Where it says no, the modes of build, verify, review and merge
  are `off` whatever the settings say, so a project shared with a Mac goes on building there and not here.
- One sentence says it wherever a project has building on: `factory status`, the Factory tab, and the settings
  of "Build it" and "Merge it".
- What the Mac built can be looked at, and its questions answered, on the PC.

## 6. Telegram's set-up

The token is typed unseen. Windows' own terminals can do that; the window of Git Bash cannot, and set-up then
says so and names the ones that can.

## 7. `/backlog-setup`

It offers the factory on a PC too, says that this PC ranks, checks and asks but does not build, and leaves the
settings of the build out.

## 8. Tests

The factory's test files run on GitHub's Windows machines too, except the seven about a build. New there: a
program ended with all it started, by its holder, by another process and by its holder's death; a task from
install to uninstall in the **real** Task Scheduler of the test machine; the launcher's environment and log.
`tests/windows/claude_facts.py` asks the real `claude.exe`, with a stand-in for the API.

## 9. What this does not do, and what nobody has seen

- No build, no merge: release 3.
- Nobody has seen a real login, a paid run or a day of ticks on a Windows PC, or the reader against the
  real Telegram there. `factory doctor --probe` is the first thing to run on yours.
- A PC that is signed out, asleep or switched off runs nothing.
- A virus scanner can hold a file for a moment; a save tries again for two seconds.

## Settled while building

These override the text above.

1. **The prompt goes in through standard input**, and the job's launcher trims the log: Task Scheduler starts a
   program without a console, so nothing else could keep what the tick said.
2. **A run is ended through its job object, never by a signal.** The first run of the tests on Windows showed the
   runner still naming `SIGKILL` after a run had ended, which Windows does not have: every run would have ended in
   an error. `compat.KILL` is the one name for it now.
3. **A path is cut from a text by Windows' rules first, then by the usual ones.** Without that
   `C:\Users\me\project\x.py` was shortened only in part, and the account's name could have reached a page.
4. **`NUL` calls itself a terminal.** Telegram's set-up therefore waited ten minutes for a keyboard that was not
   there when another program had started it. `compat.is_terminal` asks for a real console.
5. **A tick that needs a signal to end it is not tested on Windows**: Task Scheduler ends the launcher, and the job
   object ends the rest. That is tested with the real Task Scheduler instead.
6. **A git that a test starts does no upkeep of its own** (`gc.auto`, `maintenance.auto`): on GitHub's Macs it wrote
   into folders the tests were removing. The factory's own git calls never did.
