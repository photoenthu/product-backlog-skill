# skills/new-product-backlog/scripts/factory_install.py
"""Install the factory's job for one project, and check the project is ready
for it. Pure stdlib. The job is launchd's on a Mac and Task Scheduler's on
Windows (win_tasks); "launchd job" below means either.

The job runs a small launcher file (`tick-v<LAUNCHER_VERSION>.py` in the
machine folder) every `tickMinutes`; the launcher finds the right copy of `backlog.py` and runs
`factory tick <backlog>` with it. The plugin cache is versioned, so a plugin
upgrade moves the copy: the launcher follows it, the job does not break.
Changing `tickMinutes` needs a re-install.
Installing or uninstalling while a run is going ends the tick, and the run is
ended by the project's next tick.

The Telegram reader has one job per computer (READER_LABEL), kept alive by
launchd. Its launcher (`telegram-v<LAUNCHER_VERSION>.py`) carries the same
choose_copy text as the tick's and runs `factory telegram <backlog> poll`.

On Windows the same dict that is a Mac's plist is written to JOBS_DIR as our
own record of what was installed, and Task Scheduler gets a task made of it.
A task can set no environment, start nothing without a window and keep no log,
so the launcher there (_windows_launcher) does these three things itself.
"""
from __future__ import annotations

import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import compat
import core
import factory
import factory_asks as asks
import factory_build
import factory_doors as doors
import factory_events as events
import factory_exec as fexec
import factory_git as fgit
import factory_machine as machine
import factory_runner
import factory_stages
import factory_store as store
import factory_telegram as telegram
import factory_workspace as ws
import prioritize

LABEL_PREFIX = "com.product-backlog.factory."
_SYSTEM_PATH = ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin",
                "/usr/sbin", "/sbin")
SCHEDULER = "Task Scheduler" if compat.WINDOWS else "launchctl"
JOBS_PATH = f"the {'scheduled' if compat.WINDOWS else 'launchd'} job's PATH"
JOB_CHECK = "task" if compat.WINDOWS else "launchd"        # the name of doctor's line
TICK_PROCESS_TYPE = "Standard"      # the tick job's; doctor reports a job with any other


LAUNCHER_VERSION = 1
# Versioned, so that a later launcher never rewrites the one other projects' jobs run.
LAUNCHER_NAME = f"tick-v{LAUNCHER_VERSION}.py"

# The launchers are what find the plugin, so they import nothing from it and
# carry their own copy of choose_copy(), the one block below; a test runs
# every copy on the same cases. The tick's text is pinned by a test (its
# sha256): installed jobs run it, so it changes only with LAUNCHER_VERSION.
CHOOSE_COPY_SOURCE = '''\
import hashlib
import os
import re
import sys
from pathlib import Path

LAUNCHER_VERSION = 1


def choose_copy(installed_from, home):
    cache = os.path.realpath(os.path.join(str(home), ".claude", "plugins", "cache"))
    exists = bool(installed_from) and os.path.exists(installed_from)
    if exists and not (os.path.realpath(installed_from) + os.sep).startswith(cache + os.sep):
        return installed_from
    best = None
    pattern = "product-backlog-skill/product-backlog/*/skills/new-product-backlog/scripts/backlog.py"
    for found in Path(cache).glob(pattern):
        version = found.parents[3].name
        if re.fullmatch(r"\\d+(\\.\\d+)*", version):
            key = tuple(int(part) for part in version.split("."))
            if best is None or key > best[0]:
                best = (key, str(found))
    return best[1] if best else (installed_from if exists else None)
'''

LAUNCHER_SOURCE = '''\
"""The factory's launchd entry point. Run as: tick-v1.py <backlog> <installed_from>.
Finds the right backlog.py (it moves when the plugin upgrades) and runs
`factory tick <backlog>` with it. Written by `factory launchd ... install`."""
''' + CHOOSE_COPY_SOURCE + '''

def main():
    backlog, installed_from = sys.argv[1], sys.argv[2]
    chosen = choose_copy(installed_from, Path.home())
    if chosen is None:
        print('factory launcher: no copy of backlog.py was found; run "factory launchd '
              + backlog + ' install" again', file=sys.stderr)
        sys.exit(1)
    note = Path(__file__).resolve().parent / (
        "chosen-" + hashlib.sha1(backlog.encode("utf-8")).hexdigest()[:8] + ".txt")
    try:
        if not note.exists() or note.read_text(encoding="utf-8") != chosen:
            print("factory launcher: running " + chosen, flush=True)
            note.write_text(chosen, encoding="utf-8")
    except OSError:
        pass
    os.execv(sys.executable, [sys.executable, chosen, "factory", "tick", backlog])


if __name__ == "__main__":
    main()
'''

READER_LABEL = LABEL_PREFIX + "telegram"
READER_LAUNCHER_NAME = f"telegram-v{LAUNCHER_VERSION}.py"
READER_LOG_NAME = "telegram.log"
READER_THROTTLE_SECONDS = 30       # launchd waits this long before starting it again

READER_LAUNCHER_SOURCE = '''\
"""The Telegram reader's launchd entry point. Run as: telegram-v1.py <backlog>
<installed_from>. Trims telegram.log beside it, finds the right backlog.py
(it moves when the plugin upgrades) and runs `factory telegram <backlog>
poll` with it. Written by `factory telegram ... install`."""
''' + CHOOSE_COPY_SOURCE + f'''
LOG_MAX = {factory.LAUNCHD_LOG_MAX}
LOG_KEEP = {factory.LAUNCHD_LOG_KEEP}


def trim_log():
    """Keep the tail of telegram.log, so a backlog.py that fails at once
    cannot grow it for ever (launchd starts the job again and again)."""
    log = Path(__file__).resolve().parent / "telegram.log"
    try:
        if log.stat().st_size > LOG_MAX:
            with open(log, "rb") as handle:
                handle.seek(-LOG_KEEP, 2)
                tail = handle.read()
            log.write_bytes(tail)
    except OSError:
        pass
''' + '''

def main():
    trim_log()
    backlog, installed_from = sys.argv[1], sys.argv[2]
    chosen = choose_copy(installed_from, Path.home())
    if chosen is None:
        print('factory telegram launcher: no copy of backlog.py was found; run "factory '
              + 'telegram ' + backlog + ' install" again', file=sys.stderr)
        sys.exit(1)
    print("factory telegram launcher: running " + chosen, flush=True)
    os.execv(sys.executable, [sys.executable, chosen, "factory", "telegram", backlog, "poll"])


if __name__ == "__main__":
    main()
'''


JOBS_DIR = (".claude", "product-backlog-factory", "jobs")      # under the home folder, on Windows
READER_MINUTES = 1                 # how often Windows starts a reader that has ended
JOB_KEEP = ("PATH", "LANG") + factory_runner.WINDOWS_KEEP      # the job's environment there


def _windows_launcher(what: str, command: str, first: str) -> str:
    """The launcher of a job on Windows. pythonw.exe runs it (no window), it
    keeps the job's log, and it stays until the tick or the reader has ended,
    so that Task Scheduler starts no second one meanwhile."""
    return f'''\
"""{what} on Windows. Run by Task Scheduler as:
<this file> <backlog> <installed_from> <log>. Finds the right backlog.py (it
moves when the plugin upgrades) and runs it. Written by `factory launchd ...
install` and `factory telegram ... install`."""
import subprocess
''' + CHOOSE_COPY_SOURCE + f'''
LOG_MAX = {factory.LAUNCHD_LOG_MAX}
LOG_KEEP = {factory.LAUNCHD_LOG_KEEP}
KEEP = {JOB_KEEP!r}
NO_WINDOW = 0x08000000


def trim_log(log):
    """Keep the tail of the log, while nothing writes to it."""
    try:
        if os.path.getsize(log) > LOG_MAX:
            with open(log, "rb") as handle:
                handle.seek(-LOG_KEEP, 2)
                tail = handle.read()
            with open(log, "wb") as handle:
                handle.write(tail)
    except OSError:
        pass


def end_together():
    """Put this process in a job of its own that ends with it: Task Scheduler
    ends only the launcher, and a tick or a reader that lived on would keep
    its lock. Without the job the work still runs."""
    try:
        import ctypes
        kernel = ctypes.WinDLL("kernel32")
        kernel.CreateJobObjectW.restype = ctypes.c_void_p
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        info = ctypes.create_string_buffer(144 if ctypes.sizeof(ctypes.c_void_p) == 8 else 112)
        info[16:20] = (0x2000).to_bytes(4, "little")        # KILL_ON_JOB_CLOSE
        job = ctypes.c_void_p(kernel.CreateJobObjectW(None, None))
        kernel.SetInformationJobObject(job, 9, info, len(info))
        kernel.AssignProcessToJobObject(job, ctypes.c_void_p(kernel.GetCurrentProcess()))
        return job                      # never closed by hand: it closes with the process
    except (OSError, AttributeError):
        return None


def main():
    backlog, installed_from, log = sys.argv[1:4]
    trim_log(log)
    end_together()
    env = dict((k, v) for k, v in os.environ.items() if k.upper() in KEEP)
    python = os.path.join(os.path.dirname(sys.executable), "python.exe")
    python = python if os.path.exists(python) else sys.executable
    with open(log, "ab", buffering=0) as out:
        def say(text):
            out.write((text + "\\n").encode("utf-8", "replace"))
        chosen = choose_copy(installed_from, Path.home())
        if chosen is None:
            say("factory launcher: no copy of backlog.py was found; install the job again")
            return 1
{first}
        try:
            return subprocess.call([python, chosen, "factory", {command}], env=env,
                                   stdin=subprocess.DEVNULL, stdout=out,
                                   stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
        except OSError as e:
            say("factory launcher: " + python + " could not be started: " + str(e))
            return 1


if __name__ == "__main__":
    sys.exit(main())
'''


WINDOWS_LAUNCHER_SOURCE = _windows_launcher("The factory's tick", '"tick", backlog', '''\
        note = Path(__file__).resolve().parent / (
            "chosen-" + hashlib.sha1(backlog.encode("utf-8")).hexdigest()[:8] + ".txt")
        try:
            if not note.exists() or note.read_text(encoding="utf-8") != chosen:
                say("factory launcher: running " + chosen)
                note.write_text(chosen, encoding="utf-8")
        except OSError:
            pass''')
WINDOWS_READER_SOURCE = _windows_launcher("The Telegram reader", '"telegram", backlog, "poll"', '''\
        say("factory telegram launcher: running " + chosen)''')


def tick_launcher() -> str:
    return WINDOWS_LAUNCHER_SOURCE if compat.WINDOWS else LAUNCHER_SOURCE


def reader_launcher() -> str:
    return WINDOWS_READER_SOURCE if compat.WINDOWS else READER_LAUNCHER_SOURCE


def _jobs_dir(home=None) -> Path:
    base = Path(home) if home is not None else Path.home()
    return base.joinpath(*JOBS_DIR) if compat.WINDOWS else base / "Library" / "LaunchAgents"


def _start_job(run, target, made) -> str | None:
    """Hand the job `made` (written at `target`) to the computer, in place of
    an earlier one of its label. None, or why it was refused."""
    if compat.WINDOWS:
        import win_tasks
        minutes = made.get("StartInterval", READER_MINUTES * 60) // 60
        why = win_tasks.load(run, made["Label"], win_tasks.xml(
            made["ProgramArguments"], minutes, made["WorkingDirectory"],
            "The backlog factory. Installed by backlog.py; remove it with the same command."))
        if why is None and made.get("RunAtLoad"):
            win_tasks.start(run, made["Label"])
        return why
    domain = f"gui/{compat.uid()}"
    # Unload an earlier copy first; failing because none was loaded is fine.
    run(["launchctl", "bootout", f"{domain}/{made['Label']}"], capture_output=True, text=True)
    loaded = run(["launchctl", "bootstrap", domain, str(target)],
                 capture_output=True, text=True)
    if loaded.returncode:
        return (loaded.stderr or loaded.stdout or "").strip() or f"exit {loaded.returncode}"
    return None


def _stop_job(run, name) -> None:
    if compat.WINDOWS:
        import win_tasks
        win_tasks.unload(run, name)
        return
    run(["launchctl", "bootout", f"gui/{compat.uid()}/{name}"], capture_output=True, text=True)


TASK_GONE = "installed, but Task Scheduler does not know it"
TASK_OFF = "switched off in Task Scheduler: switch it on there"


def _task_problem(seen) -> str | None:
    """What is wrong with a task, from win_tasks.state's answer: None when
    nothing is. A last result with its top bit set is Windows' own error: it
    could not start the program."""
    if seen is None:
        return TASK_GONE
    if not seen["enabled"]:
        return TASK_OFF
    if (seen["result"] or 0) & 0x80000000:
        return f"Windows could not start it at its last time (0x{seen['result']:08X})"
    return None


def launcher_path() -> Path:
    return machine.machine_dir() / LAUNCHER_NAME


def reader_launcher_path() -> Path:
    return machine.machine_dir() / READER_LAUNCHER_NAME


def choose_copy(installed_from, home):
    """The backlog.py a tick should run: a copy outside the plugin cache stays
    pinned; one in the cache follows the highest installed version; else the
    remembered path if it exists; else None. Same logic as in LAUNCHER_SOURCE."""
    cache = os.path.realpath(os.path.join(str(home), ".claude", "plugins", "cache"))
    exists = bool(installed_from) and os.path.exists(installed_from)
    if exists and not (os.path.realpath(installed_from) + os.sep).startswith(cache + os.sep):
        return installed_from
    best = None
    pattern = ("product-backlog-skill/product-backlog/*/skills/new-product-backlog/"
               "scripts/backlog.py")
    for found in Path(cache).glob(pattern):
        version = found.parents[3].name
        if re.fullmatch(r"\d+(\.\d+)*", version):
            key = tuple(int(part) for part in version.split("."))
            if best is None or key > best[0]:
                best = (key, str(found))
    return best[1] if best else (installed_from if exists else None)


def _write_launcher(target=None, source=LAUNCHER_SOURCE) -> Path:
    """A launcher file (the tick's by default), written atomically (a tick
    may be reading it)."""
    target = target or launcher_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    prefix = "." + target.name.split("-")[0] + "-"
    fd, temp = tempfile.mkstemp(dir=str(target.parent), prefix=prefix, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(source)
        os.chmod(temp, 0o644)
        compat.replace(temp, target)
    except BaseException:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise
    return target


def _python() -> str:
    """`python3` on PATH when it is the interpreter running now (that path
    survives a minor-version upgrade), else the running interpreter. On
    Windows the pythonw.exe beside it, which opens no window."""
    if compat.WINDOWS:
        quiet = Path(sys.executable).with_name("pythonw.exe")
        return str(quiet) if quiet.exists() else sys.executable
    found = shutil.which("python3")
    if found and os.path.realpath(found) == os.path.realpath(sys.executable):
        return found
    return sys.executable


def label(backlog_path) -> str:
    """One job per backlog file: the project folder's name, plus a short hash
    of the full path so two projects with the same name never collide."""
    path = Path(backlog_path).resolve()
    folder = path.parent
    conventional = folder.name == "backlog" and folder.parent.name == "docs"
    root = folder.parent.parent if conventional else folder
    name = re.sub(r"[^a-z0-9]+", "-", root.name.lower()).strip("-") or "project"
    return f"{LABEL_PREFIX}{name}-{store.project_key(path)}"


def plist_path(backlog_path, home=None) -> Path:
    return _jobs_dir(home) / (label(backlog_path) + ".plist")


def job_env(claude=None) -> dict:
    """The job's environment: PATH and HOME only, and on Windows what a
    program there cannot do without (JOB_KEEP). No API key, no login token
    and no project secret reaches a tick."""
    if compat.WINDOWS:
        env = {k: v for k, v in os.environ.items() if k.upper() in JOB_KEEP}
        dirs = ([str(Path(claude).parent)] if claude else []) + [compat.account_path()]
        return {**{k: v for k, v in env.items() if k.upper() != "PATH"}, "PATH": ";".join(dirs)}
    dirs = ([str(Path(claude).parent)] if claude else []) + list(_SYSTEM_PATH)
    return {"PATH": ":".join(dict.fromkeys(dirs)), "HOME": str(Path.home())}


def plist(backlog_path, tick_minutes: int = 10, script=None, python=None, claude=None) -> dict:
    """The launchd job as a dict, with job_env() as its environment."""
    path = Path(backlog_path).resolve()
    script = script or str(Path(__file__).resolve().parent / "backlog.py")
    log = str(store.launchd_log_path(path))
    return {
        "Label": label(path),
        "ProgramArguments": [python or _python(), str(launcher_path()),
                             str(path), str(script), *([log] if compat.WINDOWS else [])],
        "StartInterval": int(tick_minutes) * 60,
        "WorkingDirectory": str(path.parent),
        # A task can set none: the launcher keeps to JOB_KEEP itself.
        "EnvironmentVariables": {} if compat.WINDOWS else job_env(claude),
        "StandardOutPath": log,
        "StandardErrorPath": log,
        # Standard, not Background: Background throttles a build and its tests.
        "ProcessType": TICK_PROCESS_TYPE,
        "RunAtLoad": False,
    }


def job(backlog_path) -> dict:
    """The plist for this project as it would be installed now."""
    cfg = store.load_config(backlog_path)
    return plist(backlog_path, tick_minutes=cfg["tickMinutes"],
                 claude=factory_runner.find_binary())


def _real_home(home) -> bool:
    """Whether `home` (None: Path.home(), which follows $HOME) is the
    account's own home folder, as the password database names it. A lookup
    that fails counts as yes."""
    try:
        own = Path(compat.account_home()).resolve()
        return Path(home if home is not None else Path.home()).resolve() == own
    except (KeyError, OSError, RuntimeError):
        return True


def _no_real_launchctl(run, what: str, home=None) -> None:
    """Raise RuntimeError in a test process (store.NO_REAL_RUNS_ENV set)
    that left `run` at the real subprocess.run, or that works in the
    account's real home folder (`home`, None meaning Path.home(); compared
    with the password database's home, not $HOME): either would reach the
    real launchctl or the real job files (the label of the reader job is
    the same on every computer), or that left the machine folder at the real
    one (store.machine_escaped: the launchers are written there). Called
    before any file is written, removed or read and before launchctl; only a
    refusal that reads (no bot is set up) or a plist that is not there may
    come first. A test passes a fake `run`, a temporary `home` and sets
    store.MACHINE_ENV."""
    if not os.environ.get(store.NO_REAL_RUNS_ENV):
        return
    if run is subprocess.run:
        raise RuntimeError(f"refusing to {what} with the real launchctl: "
                           f"{store.NO_REAL_RUNS_ENV} is set")
    if _real_home(home):
        raise RuntimeError(f"refusing to {what} in the account's own home folder: "
                           f"{store.NO_REAL_RUNS_ENV} is set (pass a temporary home)")
    if store.machine_escaped():
        raise RuntimeError(f"refusing to {what} in the real machine folder: "
                           f"{store.NO_REAL_RUNS_ENV} is set and {store.MACHINE_ENV} is not")


def install(backlog_path, run=subprocess.run, home=None) -> Path:
    """Write the launcher and the plist and (re)load the job. Returns the
    plist's path."""
    _no_real_launchctl(run, "install the tick job", home)
    path = Path(backlog_path).resolve()
    store.ensure_dir(path)                      # the job's log goes there
    _write_launcher(source=tick_launcher())
    target = plist_path(path, home)
    target.parent.mkdir(parents=True, exist_ok=True)
    made = job(path)
    target.write_bytes(plistlib.dumps(made))
    why = _start_job(run, target, made)
    if why is not None:
        raise core.BacklogError(f"{SCHEDULER} could not load the job: {why}")
    return target


def uninstall(backlog_path, run=subprocess.run, home=None) -> bool:
    """Unload the job and remove its plist. True if there was one."""
    _no_real_launchctl(run, "remove the tick job", home)
    path = Path(backlog_path).resolve()
    _stop_job(run, label(path))
    try:
        plist_path(path, home).unlink()
        return True
    except FileNotFoundError:
        return False


# ------------------------------------------------- the Telegram reader's job ----

def reader_plist_path(home=None) -> Path:
    return _jobs_dir(home) / (READER_LABEL + ".plist")


def reader_log_path() -> Path:
    return machine.machine_dir() / READER_LOG_NAME


def reader_plist(backlog_path, script=None, python=None) -> dict:
    """The reader's launchd job as a dict: one per computer, kept alive,
    started again no sooner than READER_THROTTLE_SECONDS after it ends (on
    Windows within READER_MINUTES: the task is asked for that often and
    starts nothing while the reader runs).
    `backlog_path` is only the path its command line carries (the reader
    serves every registered project); it need not exist."""
    script = script or str(Path(__file__).resolve().parent / "backlog.py")
    log = str(reader_log_path())
    return {
        "Label": READER_LABEL,
        "ProgramArguments": [python or _python(), str(reader_launcher_path()),
                             str(Path(backlog_path).resolve()), str(script),
                             *([log] if compat.WINDOWS else [])],
        **({"WorkingDirectory": str(machine.machine_dir())} if compat.WINDOWS else {}),
        "KeepAlive": True,
        "ThrottleInterval": READER_THROTTLE_SECONDS,
        "RunAtLoad": True,
        "ProcessType": "Background",
        "StandardOutPath": log,
        "StandardErrorPath": log,
        "EnvironmentVariables": {} if compat.WINDOWS else job_env(),
    }


def install_reader(run=subprocess.run, home=None, backlog_path=None) -> Path:
    """Write the reader's launcher and plist and (re)load the job. Refused
    while no bot is set up. Touches no tick job. Returns the plist's path."""
    if backlog_path is None:
        raise core.BacklogError("install_reader needs the backlog path")
    if telegram.load_secret() is None:
        raise core.BacklogError(f"no Telegram bot is set up: run `factory telegram "
                                f"{backlog_path} setup` first")
    _no_real_launchctl(run, "install the reader job", home)   # before any file or launchctl
    _write_launcher(reader_launcher_path(), reader_launcher())
    target = reader_plist_path(home)
    target.parent.mkdir(parents=True, exist_ok=True)
    made = reader_plist(backlog_path)
    target.write_bytes(plistlib.dumps(made))
    why = _start_job(run, target, made)
    if why is not None:
        raise core.BacklogError(f"{SCHEDULER} could not load the reader job: {why}")
    return target


def uninstall_reader(run=subprocess.run, home=None) -> bool:
    """Unload the reader's job and remove its plist. True if there was one.
    The launcher file and the secret stay. The reader's standing read error
    is forgotten: with no job, nothing would ever clear it."""
    _no_real_launchctl(run, "remove the reader job", home)
    _stop_job(run, READER_LABEL)
    if telegram.load_reader_state().get("readerError") is not None:
        try:
            telegram.update_reader_state(lambda state: state.update(readerError=None))
        except (OSError, RuntimeError):
            pass
    try:
        reader_plist_path(home).unlink()
        return True
    except FileNotFoundError:
        return False


READER_LOADED = "loaded"
READER_ABSENT = "not installed"
READER_IDLE = "installed but not loaded"


SIGTERM = 15
HEALTHY_STATES = ("running", "spawning")          # a bad last run here is no crash loop
FAILED_STATES = ("languishing", "SIGKILLed")      # a problem whatever the last run


def _job_state(printed) -> tuple:
    """(state, last exit code, last terminating signal, its number) from
    `launchctl print`'s top-level lines (one tab deep; nested blocks carry
    their own). Each is None when it cannot be read; "(never exited)" is no
    exit code, and a signal without a number at its end has no number."""
    state, code, signal, number = None, None, None, None
    for line in printed.splitlines() if isinstance(printed, str) else ():
        if not line.startswith("\t") or line.startswith("\t\t"):
            continue
        name, _, value = line.strip().partition(" = ")
        value = value.strip()
        if name == "state" and value:
            state = store.one_line(value, 64)  # launchctl's text: it reaches doctor's line
        elif name == "last exit code":
            found = re.match(r"-?\d+", value)
            code = int(found.group()) if found else None
        elif name == "last terminating signal" and value:
            signal = store.one_line(value, 64)
            found = re.search(r"(\d+)$", value)
            number = int(found.group(1)) if found else None
    return state, code, signal, number


def _judged(printed, log) -> tuple:
    """(level, text) for a loaded job from `launchctl print`'s output:
    "problem" for a job that keeps ending (a state other than running and
    spawning after a failed run, or languishing or SIGKILLed whatever the
    run), "note" for a running job whose last run failed (one bad run, as
    during an upgrade), else ("ok", READER_LOADED). An output that cannot
    be read is "ok"."""
    state, code, signal, number = _job_state(printed)
    if state is None:
        return "ok", READER_LOADED
    bad_code = code is not None and code != 0
    bad_signal = number is not None and number != SIGTERM
    ending = (f"last exit code {code}" if bad_code
              else f"last terminating signal {signal}" if bad_signal else None)
    if state in FAILED_STATES or (ending and state not in HEALTHY_STATES):
        said = f"state {state}" + (f", {ending}" if ending else "")
        return "problem", f"keeps ending ({said}); see {log}"
    if ending and state == "running":
        last = f"exit code {code}" if bad_code else f"signal {signal}"
        return "note", f"running; its last run ended with {last}; see {log}"
    return "ok", READER_LOADED


def reader_check(run=subprocess.run, home=None) -> tuple:
    """(level, text) for the reader job. level is "absent" (READER_ABSENT;
    launchctl is not asked), "ok" (READER_LOADED), "note" (running, but its
    last run failed) or "problem": its plist, launcher, copy of backlog.py
    or Python, a job launchd does not know, or one that keeps ending (read
    from `launchctl print` by _judged)."""
    target = reader_plist_path(home)
    if not target.exists():
        return "absent", READER_ABSENT
    _no_real_launchctl(run, "look at the reader job", home)   # before the plist and launchctl
    try:
        installed = plistlib.loads(target.read_bytes())
        args = installed["ProgramArguments"]
        usable = (isinstance(args, list) and len(args) >= 4
                  and all(isinstance(a, str) for a in args))
    except Exception:                       # any damage means "install it again"
        usable = False
    if not usable:
        return "problem", "installed, but its plist cannot be read"
    try:
        text = Path(args[1]).read_text(encoding="utf-8")
    except OSError:
        text = None
    if text != reader_launcher():
        return "problem", "installed, but its launcher file is missing or out of date"
    if choose_copy(args[3], Path(home) if home is not None else Path.home()) is None:
        return "problem", "installed, but no copy of backlog.py can be found"
    if not (os.path.isfile(args[0]) and os.access(args[0], os.X_OK)):
        return "problem", f"installed, but its Python ({args[0]}) no longer exists or cannot be run"
    if compat.WINDOWS:
        import win_tasks
        seen = win_tasks.state(run, READER_LABEL)
        problem = _task_problem(seen)
        if problem is not None:
            return "problem", problem
        if seen["result"]:              # it ends with 0, and is started again within a minute
            return "problem", (f"keeps ending (last exit code {seen['result']}); "
                               f"see {reader_log_path()}")
        return "ok", READER_LOADED
    try:
        shown = run(["launchctl", "print", f"gui/{compat.uid()}/{READER_LABEL}"],
                    capture_output=True, text=True, timeout=10)
    except subprocess.TimeoutExpired:
        return "problem", "installed, but launchctl print did not answer within 10 seconds"
    except OSError as e:
        return "problem", (f"installed, but launchctl could not be run "
                           f"({e.strerror or type(e).__name__})")
    if shown.returncode != 0:
        return "problem", READER_IDLE
    return _judged(shown.stdout, reader_log_path())


def reader_status(run=subprocess.run, home=None) -> str:
    """The reader job in a few words (reader_check's text)."""
    return reader_check(run, home)[1]


def reader_installed(home=None) -> bool:
    """Whether the reader job's plist is there (launchctl is not asked)."""
    return reader_plist_path(home).exists()


def reader_error(home=None):
    """The reader job's standing read error as (kind, "<kind> since <at>"),
    one line each, or None. None too while no reader job is installed: the
    tick reads then, and its own readError is the truth."""
    if not reader_installed(home):
        return None
    error = telegram.load_reader_state().get("readerError")
    if not isinstance(error, dict):
        return None
    kind = store.one_line(error.get("kind"), 32)
    return kind, f"{kind} since {store.one_line(error.get('at'), 32)}"


REVOKED_RE = re.compile(r": (unauthorized|401\b)")   # a send or read error of a revoked token


def _telegram_checks(add, path, cfg, config_ok, state, run, home) -> None:
    """The `telegram` line, when this project's notify.telegram is on or a
    secret exists, and the `stop-everywhere` line, when the stop for every
    factory on this computer is set. Neither reaches Telegram. The line
    fails while notify is on and the reader job is installed but not
    working or keeps ending, or a revoked token shows (`unauthorized` in
    the reader's state, read only while the job is installed, or in this
    project's errors), or no read has completed for READER_QUIET (15
    minutes) with the job installed; other standing errors, a running job's
    one bad run, and no read for three tick intervals with the job absent
    (the ticks read), are notes.
    Every text read from a file is one line."""
    notify_on = config_ok and cfg["notify"]["telegram"] == "on"
    try:
        exists = not store.machine_escaped() and telegram.secret_path().exists()
    except OSError:
        exists = True                       # secret_problem names it
    if notify_on or exists:
        problem = telegram.secret_problem()
        secret = telegram.load_secret()
        if problem is not None:
            add("telegram", False, problem)
        elif secret is None:
            add("telegram", False, f"notify.telegram is on but no bot is set up; run: "
                                   f"backlog.py factory telegram {path} setup")
        else:
            ok = True
            detail = f"set up for @{store.one_line(secret.get('botUsername')) or 'the bot'}; "
            level, job = reader_check(run, home)
            if level == "ok":
                detail += "the reader job is loaded"
            elif level == "absent":
                detail += (f"the reader job is {job}: each tick reads instead; answers can "
                           f"take up to {cfg['tickMinutes']} minutes (install it with: "
                           f"backlog.py factory telegram {path} install)")
            elif level == "note":
                detail += f"the reader job is {job}"
            elif job.startswith("keeps ending"):
                ok = not notify_on
                detail += f"the reader job {job}"
            else:
                ok = not notify_on
                detail += (f"the reader job is not working: {job} (install it again with: "
                           f"backlog.py factory telegram {path} install)")
            if not notify_on:
                detail += "; notify.telegram is off in this project"
            notified = state.get("notified") if isinstance(state, dict) else None
            notified = notified if isinstance(notified, dict) else {}
            refused = notified.get("refused")
            if isinstance(refused, dict) and refused:
                count = len(refused)
                detail += f"; {count} send{'s' if count != 1 else ''} refused by Telegram"
            for key, name in (("error", "last send error"), ("readError", "last read error")):
                if isinstance(notified.get(key), str):
                    text = store.one_line(notified[key], 200)
                    detail += f"; {name}: {text}"
                    ok = ok and not REVOKED_RE.search(text)
            error = reader_error(home)
            if error is not None:
                detail += f"; the reader's reads fail: {error[1]}"
                ok = ok and error[0] != "unauthorized"
            if notify_on:
                # A held reader lock (an abandoned set-up prompt, a hung
                # reader) means a /stop is never read: say so.
                installed = level != "absent"
                silent = telegram.reader_silence(cfg, state, store.now_utc(), installed)
                if silent is not None:
                    detail += f"; {telegram.silence_words(silent)}"
                    ok = ok and not installed
            add("telegram", ok, detail)
    stop = store.machine_stopped()
    if stop is not None:
        add("stop-everywhere", False,
            f"stopped by {store.one_line(stop.get('by'))} at "
            f"{store.one_line(stop.get('at'), 32) or 'an unknown time'} for every "
            f"factory on this computer; nothing starts until: backlog.py factory resume {path}")


def _plist_problem(target, cfg, home):
    """What is wrong with the installed plist at `target`, read from the disk
    alone: (a sentence, None), or (None, the plist) when it is readable, made
    by this version, has the launcher in place, a copy to run, a live
    interpreter and the configured interval. Whether launchd has loaded it is
    _check_job's question."""
    try:
        installed = plistlib.loads(Path(target).read_bytes())
        args = installed["ProgramArguments"]
        usable = (isinstance(args, list) and len(args) >= 2
                  and all(isinstance(a, str) for a in args))
    except Exception:                       # any damage means "install it again"
        usable = False
    if not usable:
        return "the plist could not be read; install it again", None
    launcher = launcher_path()
    try:
        launcher_text = launcher.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        launcher_text = None
    problem = None
    if Path(args[1]).resolve() != launcher.resolve():
        problem = "the job was installed by an older version; install it again"
    elif launcher_text is None or f"LAUNCHER_VERSION = {LAUNCHER_VERSION}\n" not in launcher_text:
        problem = "the launcher file is missing or out of date; install it again"
    elif installed.get("ProcessType") != TICK_PROCESS_TYPE:
        problem = ("the job was installed by an older version (it does not run "
                   "at standard priority); install it again")
    elif len(args) < 4:
        problem = "the job's arguments are incomplete; install it again"
    elif choose_copy(args[3], home) is None:
        problem = "no copy of backlog.py can be found; install it again"
    elif not Path(args[0]).exists():
        problem = f"the job's Python ({args[0]}) no longer exists; install it again"
    elif installed.get("StartInterval") != cfg["tickMinutes"] * 60:
        problem = "the job's interval differs from tickMinutes; install it again"
    return (problem, None) if problem else (None, installed)


def job_on_disk(backlog_path, cfg, home=None) -> str:
    """The project's tick job as its file on this computer has it: "missing",
    "outdated" (doctor would say to install it again) or "current". It asks
    launchd nothing, so a job that is there and not loaded is "current".
    /backlog-setup's inspect reads it."""
    home = Path(home) if home is not None else Path.home()
    target = plist_path(backlog_path, home)
    if not target.exists():
        return "missing"
    return "outdated" if _plist_problem(target, cfg, home)[0] else "current"


def _check_job(add, run, path, cfg, target, home=None) -> None:
    """The launchd check for an installed plist: what its file says
    (_plist_problem), then whether launchd has it loaded."""
    _no_real_launchctl(run, "look at the tick job", home)
    home = Path(home) if home is not None else Path.home()
    problem, installed = _plist_problem(target, cfg, home)
    if problem:
        add(JOB_CHECK, False, problem)
        return
    label_ = installed.get("Label") or label(path)
    if compat.WINDOWS:
        import win_tasks
        problem = _task_problem(win_tasks.state(run, label_))
        copy = choose_copy(installed["ProgramArguments"][3], home)
        again = "" if problem == TASK_OFF else "; install it again"
        add(JOB_CHECK, problem is None, f"loaded; runs {copy}" if problem is None
            else problem + again)
        return
    try:
        shown = run(["launchctl", "print", f"gui/{compat.uid()}/{label_}"],
                    capture_output=True, text=True, timeout=10)
    except subprocess.TimeoutExpired:
        add("launchd", False, "launchctl print did not answer within 10 seconds")
    except OSError as e:
        add("launchd", False, f"launchctl could not be run: {e}")
    else:
        copy = choose_copy(installed["ProgramArguments"][3], home)
        add("launchd", shown.returncode == 0,
            f"loaded; runs {copy}" if shown.returncode == 0
            else "installed but not loaded; install it again")


ELSEWHERE_KEYS = ("CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX",
                  "CLAUDE_CODE_USE_FOUNDRY", "ANTHROPIC_BASE_URL")


def _settings_problems(path, home) -> list:
    """Settings that could take a factory run off the subscription: one message
    per key found, naming its file. A lean run loads only the project's
    settings.json (--setting-sources project); a key in the other two files
    should not reach it, but fails the check all the same, worded so."""
    root = factory._project_root(path)
    project = root / ".claude" / "settings.json"
    files = (Path(home) / ".claude" / "settings.json", project,
             root / ".claude" / "settings.local.json")
    problems = []
    for file in files:
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        env = data.get("env") if isinstance(data.get("env"), dict) else {}
        keys = [k for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
                if isinstance(env.get(k), str)]
        if isinstance(data.get("apiKeyHelper"), str) and data["apiKeyHelper"]:
            keys.append("apiKeyHelper")
        if file == project:
            problems += [f"{file}: {key} is set; a factory run would be billed to it"
                         for key in keys]
            problems += [f"{file}: {key} is set; a factory run would not use the subscription"
                         for key in ELSEWHERE_KEYS if env.get(key) not in (None, "")]
        else:
            problems += [f"{file}: {key} is set; a factory run should not load this file, "
                         "but remove the doubt" for key in keys]
    return problems


def _record_probe(path, cfg, done, spec) -> str:
    """Fold a probe's run into the ledger, the machine's meter and the
    project's state, like a tick's probe does. Returns text to append to the
    check's detail: the probe was paid for, so a failure to record it is a
    note, never a traceback. A ledger line that cannot be written does not
    stop the meter and the state being recorded. The state is loaded as the
    tick loads it (strict), so a damaged file is set aside, not overwritten."""
    now = store.now_utc()
    ok, error = factory.probe_verdict(done)
    result = done.get("result") if isinstance(done.get("result"), dict) else {}
    started = not (done.get("exitCode") is None and not done.get("timedOut"))
    note = ""
    try:
        events.append(path, "run-finished", now=now, stage="probe", by="doctor",
                      model=spec["model"], outcome="ok" if ok else (
                          "timeout" if done.get("timedOut") else "failed"),
                      error=error, durationMs=done.get("durationMs"),
                      usage=factory_runner.usage(result) or None,
                      costUsd=result.get("total_cost_usd"),
                      capUsd=spec["maxBudgetUsd"] if started else None)
    except OSError as e:
        note = f" (not in the ledger: {e})"
    try:
        with store.tick_lock(path) as held:
            if not held:
                # The meter is the account's, and needs only the machine's queue lock.
                factory._take_reading(path, None, done, spec["model"], now)
                return note + " (state not recorded: a tick is running)"
            state = store.load_state(path, strict=True)
            set_aside = state.pop(store.RESET_NOTE, None)
            if set_aside:
                factory._quiet_event(path, "state-reset", now, file=set_aside)
            factory.absorb(path, cfg, state, done, spec["model"], now, True)
            state["lastProbeDay"] = store.iso(now)[:10]
            state["probe"] = factory.probe_record(done, now, error)
            store.save_state(path, state)
    except (OSError, core.BacklogError) as e:
        return note + f" (not recorded: {e})"
    return note


def _waiting_notes(stages) -> list:
    """The mode combinations under which items wait without a word: a note
    on the stages line, never a failure (the operator may want it so)."""
    notes = []
    if stages["select"]["mode"] == "on" and stages["groom"]["mode"] == "off":
        notes.append("selected items wait at groom while groom is off")
    if stages["groom"]["mode"] != "off" and stages["triage"]["mode"] == "off":
        notes.append("items groomed as stands or revise wait at triage while triage "
                     "is off, with no review card")
    return notes


def _stage_checks(add, path, cfg, binary) -> None:
    """The front half's lines: one with every stage's mode (and a note for
    a combination under which items wait, _waiting_notes), then two that
    appear only when something is wrong. The outcome goals are read as the
    prioritise job's `due` reads them (prioritize.read_goals), and git is
    looked for on the PATH the launchd job gets (job_env). Neither starts a
    model or runs git."""
    stages = cfg["stages"]
    # A stage with no mode of its own (screen follows questions) has no entry.
    named = [name for name, defaults in store.DEFAULT_CONFIG["stages"].items()
             if "mode" in defaults]
    # Beside build's mode, only when builds may edit the instruction files:
    # in the mode notes the line reads as it always did.
    edit = store.instruction_mode(cfg) == "edit"
    # "note" is this line's own word for a remark, so the weekly note has two.
    more = {"build": ", instructions edit" if edit else ""}
    if store.merge_level(cfg) != "kinds":
        more["merge"] = f", up to {store.merge_level(cfg)}"
    if store.factory_settles(cfg, "questions"):
        more["questions"] = ", settled by the factory"
    detail = ", ".join(f"{'weekly note' if name == 'note' else name} {stages[name]['mode']}"
                       + more.get(name, "") for name in named)
    notes = _waiting_notes(stages)
    if store.builds_note(cfg):
        notes.append(store.builds_note(cfg))
    add("stages", True, detail + "".join("; note: " + note for note in notes))
    mode = stages["prioritize"]["mode"]
    if mode != "off":
        try:
            empty = not prioritize.read_goals(path).strip()
        except core.BacklogError as e:
            add("goals", False, str(e))
        else:
            if empty:
                add("goals", False,
                    f"prioritize is in mode {mode} but the outcome goals are empty "
                    f"({prioritize.goals_path(path)}); it does not run until they are written "
                    "(the editor's Auto-prioritize tab)")
    if any(stages[name]["mode"] != "off" for name in named):
        job_path = job_env(binary)["PATH"]
        if shutil.which("git", path=job_path) is None:
            add("git", False,
                f"git is not on {JOBS_PATH} ({job_path}); the stages read the "
                "history with it and the launcher commits with it")


BLIND = "the last probe returned no usage reading: the account reserve is not being enforced"


def _usage_check(add, last_probe) -> None:
    try:
        meter = machine.read_meter()
    except OSError:
        meter = {"windows": {}, "overage": None}
    windows = meter.get("windows") or {}
    blind = isinstance(last_probe, dict) and last_probe.get("ok") and last_probe.get("meter") is False
    parts = []
    for name, window in windows.items():
        try:
            parts.append(f"{name} {round(float(window['utilization']) * 100)}%")
        except (KeyError, TypeError, ValueError):
            continue
    if blind:
        add("usage", False, BLIND + ("; on file: " + ", ".join(parts) if parts else ""))
        return
    if not windows:
        add("usage", True, "no reading yet; the next probe takes one")
        return
    detail = ", ".join(parts)
    overage = meter.get("overage")
    ok = True
    if isinstance(overage, dict) and overage.get("status") is not None:   # None: not reported
        if overage.get("status") == "rejected":
            detail += "; extra usage is off"
        else:
            ok = False
            detail += "; extra usage is ON: switch it off in your Claude account"
    add("usage", ok, detail)


# ------------------------------------------------- what a build needs ----

VERSION_RE = re.compile(r"\d+\.\d+\.\d+")
MEASURE_KIT = "tests/fixtures/build_sandbox"   # in this plugin's repository
GH_SECONDS = 20
REMOTE_SECONDS = 20
UNPUSHED_SECONDS = 5            # a few seconds; factory status gives the same count two
LAUNCHCTL_SECONDS = 10
# Apple's tool shims: each prints cache errors under a sandbox until it has
# been run once outside one (factory_exec's notes). Doctor runs none of them.
SHIMS = ("/usr/bin/git", "/usr/bin/python3", "/usr/bin/pip3", "/usr/bin/make",
         "/usr/bin/clang", "/usr/bin/clang++", "/usr/bin/cc", "/usr/bin/c++",
         "/usr/bin/xcrun")
_DISABLED_RE = re.compile(r'^\s*"([^"]+)"\s*=>\s*(\S+)\s*$')


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _listed(names) -> str:
    names = list(names)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _short_path(value: str) -> str:
    """A PATH for a doctor line: each entry in the home folder (as $HOME and
    as the password database name it) written ~/..."""
    homes = {str(Path.home()).rstrip(os.sep)}
    try:
        homes.add(compat.account_home().rstrip(os.sep))
    except KeyError:
        pass
    out = []
    for entry in value.split(os.pathsep):
        for home in homes:
            if home and (entry == home or entry.startswith(home + os.sep)):
                entry = "~" + entry[len(home):]
                break
        out.append(entry)
    return os.pathsep.join(out)


def _first_line(*texts) -> str:
    for text in texts:
        if isinstance(text, bytes):
            text = text.decode("utf-8", "replace")
        for line in (text or "").splitlines():
            if line.strip():
                return fgit.clean(line.strip())
    return ""


def _verdict(add, name, problems, notes, passed) -> None:
    """One line: failed with its problems (and notes), else passed, a note
    when there are notes."""
    if problems:
        add(name, False, "; ".join(problems + notes))
    else:
        add(name, True, "; ".join([passed] + notes), note=bool(notes))


def _real_run_refused(run) -> bool:
    """In a test process (store.NO_REAL_RUNS_ENV) given the real
    subprocess.run: gh and the network are never reached then."""
    return bool(os.environ.get(store.NO_REAL_RUNS_ENV)) and run is subprocess.run


# How much of a git, gh or exception text a build line shows: enough for
# the file names git puts at the end of its message.
TEXT_SHOWN = 200


def _guarded(add, name, check, *args) -> None:
    """check(add, *args), its lines kept until it returns. One that raises
    says only "could not be checked: <ExceptionName>: <message>" under
    `name` (the message one line, its absolute paths cut, as every error
    here), and doctor goes on with the next check."""
    said = []
    try:
        check(lambda *a, **k: said.append((a, k)), *args)
    except Exception as e:                  # noqa: BLE001 - one check, never doctor
        message = fgit.clean(store.one_line(str(e), TEXT_SHOWN)) if str(e) else ""
        add(name, False, f"could not be checked: {type(e).__name__}"
                         + (f": {message}" if message else ""))
        return
    for a, k in said:
        add(*a, **k)


def _build_checks(add, path, cfg, state, run, home, binary, version) -> None:
    """The lines a build needs, after every other, while stages.build.mode
    is not off: sandbox, editors, gh, remote, verify, main, job and workspace, then
    `not now` (a note) for a stage set aside. While build is off only four
    can appear, and none fails: `not now`, `verify` when a
    set-up or verification command is set (a note, so that set-up can read
    the preflight before build is switched on), `workspace` when a work
    folder is left over, and `method` (a note, before workspace, whatever
    build's mode) for a level that builds by the full method under a cap
    below the default, then `instructions` (a note too, whatever build's
    mode) while stages.build.instructions is `edit`. Every program goes
    through `run` with the launchd
    job's environment (job_env); git runs itself only in the project, for
    main's count. None starts a model, and none writes or removes anything."""
    build_on = store.stage_mode(cfg, "build") != "off"
    root = factory_stages.project_root(path)
    env = job_env(binary)
    if build_on:
        _guarded(add, "sandbox", _sandbox_check, path, root, version, run)
        if not compat.WINDOWS:          # nothing closes a port there
            _guarded(add, "editors", _editors_check)
        _guarded(add, "gh", _gh_check, root, cfg, state, run, env)
        _guarded(add, "remote", _remote_check, root, cfg, run, env, path)
    if build_on or cfg["stages"]["verify"]["commands"] or cfg["workspace"]["setup"]:
        _guarded(add, "verify", _verify_check, path, root, cfg, env, build_on)
    if build_on:
        _guarded(add, "main", _main_check, path, root, cfg, state)
        _guarded(add, "job", _job_check, run, path, root, home)
    _guarded(add, "method", _method_check, cfg)
    _guarded(add, "instructions", _instructions_check, cfg)
    _guarded(add, "workspace", _workspace_check, path, build_on, root)
    _guarded(add, "not now", _not_now_check, state)


def _method_check(add, cfg) -> None:
    """A note, never a failure, and only when there is one: each level that
    builds by the full method under a budget or a time below this release's
    default for it. A config saved by 0.17.x keeps its own figures, and a
    full build under a direct build's cap ends at the cap. The operator may
    want it so. Shown whatever build's mode: the operator who upgrades
    reads it while build is off, before switching it back on."""
    usual = store.DEFAULT_CONFIG["stages"]["build"]["byComplexity"]
    notes = []
    for name, level in cfg["stages"]["build"]["byComplexity"].items():
        cap, least = (level["maxBudgetUsd"], level["timeoutSeconds"]), usual[name]
        if level["method"] == "full" and (cap[0] < least["maxBudgetUsd"]
                                          or cap[1] < least["timeoutSeconds"]):
            notes.append(f"{name} builds by the full method under a cap of {cap[0]:g} dollars "
                         f"and {cap[1] // 60} minutes (the defaults are "
                         f"{least['maxBudgetUsd']:g} and {least['timeoutSeconds'] // 60})")
    if notes:
        add("method", True, "; ".join(notes), note=True)


INSTRUCTIONS_EDIT = "builds may edit CLAUDE.md and AGENTS.md; "
INSTRUCTIONS_BUILT_IN = "the built-in agent-settings door does not name them"
INSTRUCTIONS_OWN_DOOR = "this project's own agent-settings door is used as written"


def _instructions_check(add, cfg) -> None:
    """A note, never a failure, and only while stages.build.instructions is
    `edit`: builds may change the project's CLAUDE.md and AGENTS.md files,
    and which agent-settings door is in force. The built-in one then names
    neither file (factory_doors.active), so an allowed edit trips no door.
    A config door of that name replaces the built-in one and is used
    exactly as written: a project that names CLAUDE.md there means it, and
    its edits stay the operator's to merge. Shown whatever build's mode,
    as the method note is: the operator reads it before switching build on."""
    if store.instruction_mode(cfg) != "edit":
        return
    own = any(isinstance(door, dict) and door.get("name") == doors.INSTRUCTION_DOOR
              for door in cfg.get("oneWayDoors") or [])
    add("instructions", True,
        INSTRUCTIONS_EDIT + (INSTRUCTIONS_OWN_DOOR if own else INSTRUCTIONS_BUILT_IN), note=True)


NOT_NOW_MAX = 280        # a sentence of this note: three stages fit the 1,000 doctor prints


def _not_now_check(add, state) -> None:
    """A note per stage the tick sets aside (state["notNow"]: a prepare's
    not-now reason, factory.NotNow), whatever build's mode: the factory
    runs nothing at that stage while the reason stands, and every other
    line can be ok. The sentence is the tab's and the command line's
    (asks.alert). No line when nothing is set aside."""
    aside = state.get("notNow") if isinstance(state, dict) else None
    notes = []
    for stage, record in sorted(aside.items() if isinstance(aside, dict) else []):
        if not isinstance(record, dict):
            continue
        since = record.get("since")
        notes.append(fgit.clean(asks.alert("not-now", {"stage": stage,
                                                       "detail": record.get("detail")},
                                           NOT_NOW_MAX), NOT_NOW_MAX)
                     + (f" (since {fgit.clean(since, 40)})" if isinstance(since, str) else ""))
    if notes:
        add("not now", True, " ".join(notes), note=True)


TMP_UNREAD = "the temporary folders could not be read: "
NO_SANDBOX = ("nothing holds a build on Windows: it and the commands that check it can read every "
              "file of this account, use its logins and reach the internet (stages.build.unsandboxed)")


def _sandbox_check(add, path, root, version, run) -> None:
    """sandbox-exec applies a profile (factory_exec.sandbox_problem), the
    work root is not under a .claude folder and both roots can be used
    (factory_workspace.root_problem, and tmp_root_problem for a temporary
    root that is there: no verification pass can run in one of another
    user or another mode); a note when Claude Code is not the release the
    build's sandbox was measured on. On Windows there is no sandbox to measure:
    the line looks for the Bash the commands run in and says what a build there
    can reach."""
    problems, notes = [], []
    problem = fexec.shell_problem() if compat.WINDOWS else fexec.sandbox_problem(run)
    if problem is not None:
        problems.append(fgit.clean(problem))
    try:
        if ws.under_claude(store.work_dir()):
            problems.append("the work root is under a .claude folder, where Claude Code "
                            "refuses a build's writes: move it outside")
        problem = ws.root_problem(path, root, "build")
        if problem is None:
            tmp = ws.tmp_root_problem()
            problem = None if tmp is None else TMP_UNREAD + fgit.clean(tmp)
    except (RuntimeError, OSError) as e:
        problem = fgit.clean(e)
    if problem is not None:
        problems.append(problem)
    measured = factory_build.MEASURED_CLI
    if compat.WINDOWS:
        return _verdict(add, "sandbox", problems, [NO_SANDBOX],
                        "the Bash of Git for Windows is there")
    if version is None:
        notes.append(f"the version of Claude Code here could not be read; the sandbox facts "
                     f"were measured on {measured}")
    elif version != measured:
        notes.append(f"Claude Code here is {version}; the sandbox facts were measured on "
                     f"{measured}: run the measurement again ({MEASURE_KIT})")
    passed = "sandbox-exec applies a profile"
    if not notes:
        passed += f"; the build's sandbox facts were measured on Claude Code {measured}"
    _verdict(add, "sandbox", problems, notes, passed)


def _editors_check(add) -> None:
    """The editors' ports the command sandbox closes to verification
    commands, read by the reader the profile reads
    (store.registered_editor_ports, under store.editor_ports). Passes naming
    them when an editor has registered, the one on store.EDITOR_PORT
    included; a note when none has (only store.EDITOR_PORT is closed) or the
    list cannot be read (every local TCP connection is refused: the safe
    side, which breaks a test that serves and connects on this computer).
    Never fails: an editor this computer does not run is not a fault, and
    the operator compares the ports with the editors they run."""
    registered = store.registered_editor_ports()
    if registered is None:
        add("editors", True, "the list of editors' ports cannot be read, so verification "
                             "commands are refused every local TCP connection (the safe "
                             "side): a test that starts its own server on this computer and "
                             "connects to it fails", note=True)
        return
    restart = "restart it on 0.17.0 or later"
    ports = sorted({store.EDITOR_PORT} | set(registered))
    if not registered:
        add("editors", True, f"no editor has registered its port: verification commands "
                             f"cannot reach {store.EDITOR_PORT}, and can reach an editor on "
                             f"any other port: {restart}", note=True)
        return
    shown = [str(port) for port in ports]
    named = shown[0] if len(shown) == 1 else ", ".join(shown[:-1]) + " or " + shown[-1]
    add("editors", True, f"verification commands cannot reach an editor on {named}; an editor "
                         "on any other port is not registered (started before 0.17.0, or its "
                         f"registration failed) and can be reached: {restart}")


GH_LOGIN = ["auth", "status", "--active", "--hostname", "github.com"]
# An account's block in `gh auth status` (gh's words since accounts came; a
# gh before them says "Logged in to github.com as ..."), and its active line.
_GH_ACCOUNT = re.compile(r"(logged in to|failed to log in to) github\.com\b", re.I)
_GH_ACTIVE = re.compile(r"^-?\s*active account:\s*(true|false)\s*$", re.I)


def _gh_accounts(text) -> list:
    """The github.com accounts plain `gh auth status` lists: [{"line", "ok",
    "active"}], "active" None when the block does not say (a gh of one
    account)."""
    accounts = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        found = _GH_ACCOUNT.search(line)
        if found:
            accounts.append({"line": fgit.clean(line[found.start():]), "active": None,
                             "ok": found.group(1).lower() == "logged in to"})
        elif accounts and _GH_ACTIVE.match(line):
            accounts[-1]["active"] = line.lower().endswith("true")
    return accounts


def _merge_fault(state):
    """The merge step's standing fault as (its sentence and since when, its
    own item's) or None. factory_merge names a fault that is one item's
    "<id>: ..." (settled item 30); any other (GitHub, the network, the login,
    the remote) stops the step for every item."""
    error = state.get("mergeError") if isinstance(state, dict) else None
    if not isinstance(error, dict) or not error.get("reason"):
        return None
    head = re.match(r"(BL-\d{3,}): ", store.one_line(error["reason"], TEXT_SHOWN))
    said = fgit.clean(asks.alert("merge", {"reason": error["reason"]}), asks.ALERT_MAX)
    return (f"{said} (since {store.one_line(error.get('since'), 32)})",
            bool(head and core.ID_RE.fullmatch(head.group(1))))


def _gh_check(add, root, cfg, state, run, env) -> None:
    """gh on the job's PATH (or the one store's GH_ENV names), the remote on
    github.com, `gh auth status` for the active account (GH_LOGIN; a gh that
    has no --active is asked without it, and the active account's block
    decides) and `gh repo view <slug>`, in that order, stopping at the first
    that fails. gh is started as factory_git.gh starts it: in a session of
    its own (no terminal), stdin closed, in /, the job's environment with
    GH_PROMPT_DISABLED and NO_COLOR. A standing merge fault is said here: it
    fails the line unless it is one item's (_merge_fault), which is a note."""
    remote = cfg["git"]["remote"]
    tail, notes = [], []
    fault = _merge_fault(state)
    if fault is not None:
        (notes if fault[1] else tail).append(fault[0])

    def fail(text):
        add("gh", False, "; ".join([text] + tail + notes))

    binary = os.environ.get(fgit.GH_ENV) or shutil.which("gh", path=env["PATH"])
    if not binary:
        return fail(f"gh is not on {JOBS_PATH} ({_short_path(env['PATH'])}): "
                    "the factory pushes and opens pull requests with it")
    if _real_run_refused(run) and not os.environ.get(fgit.GH_ENV):
        return fail(f"not checked: refusing to run the real gh: {store.NO_REAL_RUNS_ENV} is "
                    f"set and {fgit.GH_ENV} is not")
    if not fgit._remote_urls(root, remote):
        return fail(f"there is no remote named {remote} (git.remote)")
    slug = fgit.remote_slug(root, remote)
    if slug is None or slug.startswith("-"):
        return fail(f"the remote {remote} is not on github.com: the factory opens pull "
                    "requests only there")
    gh_env = dict(env, GH_PROMPT_DISABLED="1", NO_COLOR="1")

    def ask(args):
        """(gh's answer, None) or (None, why there is none)."""
        try:
            return run([binary, *args], capture_output=True, **compat.TEXT, timeout=GH_SECONDS,
                       env=gh_env, cwd="/", stdin=subprocess.DEVNULL,
                       start_new_session=True), None
        except subprocess.TimeoutExpired:
            return None, f"gh {args[0]} {args[1]} did not answer within {GH_SECONDS} seconds"
        except OSError as e:
            return None, f"gh could not be started: {e.strerror or type(e).__name__}"

    done, problem = ask(GH_LOGIN)
    if problem:
        return fail(problem)
    text = f"{done.stdout or ''}\n{done.stderr or ''}"
    logged_in = done.returncode == 0
    if not logged_in and "unknown flag: --active" in text:
        done, problem = ask([a for a in GH_LOGIN if a != "--active"])
        if problem:
            return fail(problem)
        text = f"{done.stdout or ''}\n{done.stderr or ''}"
        active = [a for a in _gh_accounts(text) if a["active"]]
        # A stale account that is not the active one does not count.
        logged_in = done.returncode == 0 or bool(active and active[0]["ok"])
    if not logged_in:
        accounts = _gh_accounts(text)
        shown = ([a for a in accounts if a["active"]] or [a for a in accounts if not a["ok"]])
        said = (shown[0]["line"] if shown else _first_line(
            "\n".join(ln for ln in text.splitlines() if ln.strip() != "github.com"))
            or f"exit {done.returncode}")
        return fail(f"gh is not logged in in the job's environment (gh auth status: {said})")
    done, problem = ask(["repo", "view", slug, "--json", "name"])
    if problem:
        return fail(problem)
    if done.returncode != 0:
        said = _first_line(done.stderr, done.stdout) or f"exit {done.returncode}"
        return fail(f"gh cannot see {slug} (gh repo view: {said})")
    passed = "; ".join([f"gh is logged in and sees {slug}"] + tail + notes)
    add("gh", not tail, passed, note=bool(notes))


# An ssh address: ssh://, git+ssh:// or ssh+git://, or scp's [user@]host:path.
_SSH_URL = re.compile(r"^(ssh|git\+ssh|ssh\+git)://|^[^/:]+:(?!//)")
NO_AGENT = ("the job has no terminal and its own variables name no ssh agent, and doctor "
            "asks the same way")


def _elsewhere(path, root, remote) -> str | None:
    """The sentence for the pull requests the remote no longer names: each
    open item whose pull-request record has a number opened in another
    repository than the one `remote` names today (factory_merge.opened_in),
    which the merge step leaves alone (repo-changed). None when there is
    none, or the remote is not on github.com (the gh line says so)."""
    import factory_merge as merge   # here: it is the merge step's rule
    slug = fgit.remote_slug(root, remote)
    if slug is None:
        return None
    try:
        items = core.load(path)["items"]
    except (core.BacklogError, OSError):
        return None
    found = []
    for item in items:
        obj = item.get("factory")
        pr = obj.get("pr") if isinstance(obj, dict) else None
        if not (isinstance(pr, dict) and pr.get("state") in ("open", "local")
                and isinstance(pr.get("number"), int) and pr["number"] >= 1
                and item.get("status") not in ("shipped", "discarded")):
            continue
        where = merge.opened_in(pr)
        if where is not None and where.lower() != slug.lower():
            found.append((item["id"], where))
    if not found:
        return None
    shown = ", ".join(f"{i} was opened in {store.one_line(w, 100)}" for i, w in found[:5])
    more = f" and {len(found) - 5} more" if len(found) > 5 else ""
    many = len(found) > 1
    return (f"the remote changed: {remote} now names {slug}, but the pull "
            f"request{'s' if many else ''} of {shown}{more}: nothing is viewed, pushed or merged "
            f"for {'them' if many else 'it'} until git.remote names that repository again or "
            f"the item leaves the factory")


def _remote_check(add, root, cfg, run, env, path=None) -> None:
    """`git ls-remote --heads <remote> <branch>` answers within
    REMOTE_SECONDS in the job's environment, naming the branch. git is
    started as factory_git starts it: in a session of its own (so neither
    ssh nor a credential helper has a terminal to prompt on, as under
    launchd), stdin closed, with GIT_TERMINAL_PROMPT, GIT_OPTIONAL_LOCKS and
    NO_REWRITES added to the job's environment and nothing from this shell
    (no SSH_AUTH_SOCK, no GIT_SSH_COMMAND). A failure on an ssh remote says
    so (NO_AGENT). It also fails while an open item's pull request was
    opened in another repository than the remote names now (_elsewhere)."""
    remote, branch = cfg["git"]["remote"], cfg["git"]["branch"]
    moved = _elsewhere(path, root, remote) if path is not None else None

    def say(ok, text):
        add("remote", ok and moved is None, text + (f"; {moved}" if moved else ""))

    if _real_run_refused(run):
        try:
            fgit._guard_remote(root, remote)
        except RuntimeError as e:
            say(False, f"not checked: {e}")
            return
    argv = ["git", "-C", str(root), "ls-remote", "--heads", "--end-of-options", remote, branch]
    try:
        done = run(argv, capture_output=True, **compat.TEXT, timeout=REMOTE_SECONDS,
                   env=dict(env, GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0",
                            **fgit.NO_REWRITES, **fgit.NO_WINDOW),
                   stdin=subprocess.DEVNULL, start_new_session=True)
    except subprocess.TimeoutExpired:
        say(False, f"git ls-remote {remote} did not answer within {REMOTE_SECONDS} "
                   "seconds in the job's environment")
        return
    except OSError as e:
        say(False, f"git could not be started: {e.strerror or type(e).__name__}")
        return
    if done.returncode != 0:
        said = _first_line(done.stderr, done.stdout) or f"exit {done.returncode}"
        ssh = any(_SSH_URL.match(url) and not os.path.splitdrive(url)[0]      # C:\... is a folder
                  for url in fgit._remote_urls(root, remote))
        say(False, f"git ls-remote {remote} failed in the job's environment: {said}"
                   + (f"; {NO_AGENT}" if ssh else ""))
    elif not any(line.rstrip().endswith(f"\trefs/heads/{branch}")
                 for line in (done.stdout or "").splitlines()):
        say(False, f"{remote} has no branch {branch} (git.branch)")
    else:
        say(True, f"git ls-remote answered in the job's environment: "
                  f"{remote}/{branch} is there")


def _shims(lines, path) -> list:
    """Apple's tool shims (SHIMS) the programs of `lines` resolve to on
    `path`, each once, in line order. Nothing is run."""
    found = []
    for line in lines:
        name = fexec.program_of(line)
        where = shutil.which(name, path=path) if name else None
        if where and os.path.abspath(where) in SHIMS and os.path.abspath(where) not in found:
            found.append(os.path.abspath(where))
    return found


def _verify_check(add, path, root, cfg, env, build_on=True) -> None:
    """At least one verification command; with the sandbox on, the
    preflight the build and verify stages run (factory_workspace.
    program_problem, metadata only) over the set-up and verification
    commands on the job's PATH; a note for verification unconfined and for
    a program that is one of Apple's tool shims. While build is off it
    never fails: what would fail is said as a note ("once build is on")."""
    verify = cfg["stages"]["verify"]
    commands, setup = verify["commands"], cfg["workspace"]["setup"]
    if not commands:
        text = ("no verification command is set (stages.verify.commands): a build does not "
                "start without one")
        if build_on:
            add("verify", False, text)
        else:
            add("verify", True, f"once build is on: {text}", note=True)
        return
    problems, notes = [], []
    said_path = f"the commands get {JOBS_PATH} ({_short_path(env['PATH'])})"
    if not store.sandboxed(cfg):
        if not compat.WINDOWS:          # there the sandbox line says it
            notes.append("stages.verify.sandbox is off: the build's code is verified unconfined")
    else:
        for group in (setup, commands):
            if not group:
                continue
            try:
                problem = ws.program_problem(path, cfg, [c["run"] for c in group],
                                             hide=[os.fspath(root)], path=env["PATH"])
            except (RuntimeError, OSError, ValueError) as e:
                problem = fgit.clean(e)
            if problem is not None:
                problems.append(problem)
    shims = _shims([c["run"] for c in setup + commands], env["PATH"])
    if shims:
        notes.append(f"{_listed(shims)} {'is one of' if len(shims) == 1 else 'are'} Apple's "
                     "tool shims, which print cache errors under the sandbox until each has "
                     "been run once outside it: run each once in a terminal")
    names = ", ".join(c["name"] for c in commands)
    if problems and build_on:
        problems.append(said_path)
    elif problems:                      # build is off: what it would refuse, as a note
        notes = ["once build is on, it would refuse: " + "; ".join(problems)] + notes
        problems = []
    _verdict(add, "verify", problems, notes,
             f"{_plural(len(commands), 'command', 'commands')}: {names}; {said_path}")


def _main_check(add, path, root, cfg, state) -> None:
    """Fails while local main is marked behind (state["mainBehind"]) and
    git.sync is on; notes git.sync off, and commits of local main outside
    the backlog's folder that the remote lacks (factory_git.
    unpushed_outside, UNPUSHED_SECONDS), or that their count is unknown."""
    git = cfg["git"]
    where = f"{git['remote']}/{git['branch']}"
    problems, notes = [], []
    behind = state.get("mainBehind") if isinstance(state, dict) else None
    if git["sync"] == "off":
        notes.append("git.sync is off: the launcher does not bring local main up to date")
    elif isinstance(behind, dict):
        problems.append(fgit.clean(asks.alert("main-behind", {
            "count": behind.get("by"), "reason": behind.get("reason")}), asks.ALERT_MAX)
            + f" The remote copy is {where}")
    try:
        folder = Path(path).parent.relative_to(root).as_posix()
    except ValueError:
        folder = None
    unpushed = (fgit.unpushed_outside(root, git["remote"], git["branch"], folder,
                                      timeout=UNPUSHED_SECONDS) if folder is not None else None)
    if unpushed is None:
        notes.append(f"whether local main has commits {where} lacks could not be told")
    elif unpushed > 0:
        notes.append(f"{_plural(unpushed, 'local commit is', 'local commits are')} not on "
                     f"{where}: a build does not include {'it' if unpushed == 1 else 'them'}")
    _verdict(add, "main", problems, notes, f"local main is not behind {where}, and every "
                                           "commit outside the backlog's folder is on it")


def _launchd_disabled(run, name, problems, notes) -> None:
    """Whether launchd has the job's label disabled. On Windows the line
    above this one says it (win_tasks.state's "enabled")."""
    try:
        shown = run(["launchctl", "print-disabled", f"gui/{compat.uid()}"],
                    capture_output=True, text=True, timeout=LAUNCHCTL_SECONDS)
    except subprocess.TimeoutExpired:
        notes.append(f"launchctl print-disabled did not answer within {LAUNCHCTL_SECONDS} "
                     "seconds")
    except OSError as e:
        notes.append(f"launchctl could not be run ({e.strerror or type(e).__name__})")
    else:
        for line in (shown.stdout or "").splitlines() if shown.returncode == 0 else ():
            found = _DISABLED_RE.match(line)
            if found and found.group(1) == name and found.group(2) in ("disabled", "true"):
                problems.append(f"launchd has {name} disabled, so it is not loaded at the next "
                                f"login; run: launchctl enable gui/{compat.uid()}/{name}")
        if shown.returncode != 0:
            notes.append("launchctl print-disabled failed: "
                         + (_first_line(shown.stderr, shown.stdout) or f"exit {shown.returncode}"))


def _job_check(add, run, path, root, home) -> None:
    """The copy of backlog.py the job runs (the installed plist's, through
    choose_copy; with none installed, the one a job installed from here
    would run) is outside the project's repository, and launchd does not
    have the job's label disabled (`launchctl print-disabled`, which a
    sandboxed command could have caused). Says the plist's ProcessType.
    _no_real_launchctl comes first, before the plist is read."""
    try:
        _no_real_launchctl(run, "read launchd's disabled jobs", home)
    except RuntimeError as e:
        add("job", False, f"not checked: {e}")
        return
    problems, notes = [], []
    installed = None
    target = plist_path(path, home)
    if target.exists():
        try:
            installed = plistlib.loads(target.read_bytes())
        except Exception:                   # the launchd line names a damaged plist
            installed = None
    args = installed.get("ProgramArguments") if isinstance(installed, dict) else None
    if isinstance(args, list) and len(args) >= 4 and isinstance(args[3], str):
        source, who = args[3], "the job runs"
    else:
        source = str(Path(__file__).resolve().parent / "backlog.py")
        who = "a job installed from here would run"
    copy = choose_copy(source, home)
    passed = f"{who} a copy outside this repository"
    repo = os.path.realpath(root)
    if copy is None:
        problems.append(f"no copy of backlog.py can be found for the job: "
                        f"{_short_path(source)} is not there and the plugin cache holds none")
    elif (os.path.realpath(copy) + os.sep).startswith(repo.rstrip(os.sep) + os.sep):
        inside = os.path.relpath(os.path.realpath(copy), repo)
        problems.append(f"this job runs code its own builds change ({inside} in this "
                        "repository): install it from a separate clone or the plugin cache")
    if not compat.WINDOWS:
        _launchd_disabled(run, label(path), problems, notes)
    if not compat.WINDOWS and isinstance(installed, dict) and "ProcessType" in installed:
        kind = f"ProcessType {store.one_line(str(installed['ProcessType']), 32)}"
        if problems:
            problems.append(kind)
        else:
            passed += f"; {kind}"
    _verdict(add, "job", problems, notes, passed)


def _workspace_check(add, path, build_on, root=None) -> None:
    """The work folders no item claims (factory_workspace.orphans, the
    sweep's own list) and the folders set aside that are still there, as a
    note; doctor only lists them. While build is off the line is there only
    when something is left over. While it is not off, a project whose folder
    `root` is not its repository's top level fails the line with the
    sentence build_prepare refuses with (factory_build.top_level_problem)."""
    if build_on and root is not None:
        problem = factory_build.top_level_problem(root)
        if problem is not None:
            add("workspace", False, problem)
            return
    try:
        data = core.load(path)
        orphans = ws.orphans(path, data)
        gone = [p.name for p in ws._gone_items(path)]
    except (core.BacklogError, RuntimeError, OSError) as e:
        if build_on:
            add("workspace", True, f"the work folders could not be read: {fgit.clean(e)}",
                note=True)
        return
    problem = None                      # the temporary root's, said beside the rest
    try:
        for item in data.get("items", []):
            item_id = item.get("id")
            if isinstance(item_id, str) and core.ID_RE.fullmatch(item_id):
                gone += [f"tmp/{p.name}" for p in ws._pass_tmps(path, item_id)
                         if ws.GONE in p.name]
    except (core.BacklogError, RuntimeError, OSError) as e:
        problem = TMP_UNREAD + fgit.clean(e)
    if problem and build_on and ws.tmp_root_problem() is not None:
        problem = None                  # the sandbox line fails with it
    notes = []
    if orphans:
        notes.append(f"work folders no item claims: {', '.join(orphans)}")
    if gone:
        notes.append(f"set aside and not yet removed: {', '.join(gone)}")
    if problem and (notes or build_on):
        notes.append(problem)
    if notes:
        add("workspace", True, "; ".join(notes), note=True)
    elif build_on:
        add("workspace", True, "no work folder is left without an item")


def doctor(backlog_path, probe: bool = False, runner=None, home=None,
           run=subprocess.run, binary=None, environ=None) -> list:
    """Is this project ready for the factory? Six checks, each
    {"name", "ok", "detail"} (and "note": True on a line that passes with
    something to say), and with a valid config the front half's lines
    after the config check: `stages` always, `goals` and `git` only when they
    fail (see _stage_checks). After login, `commit` only when the launcher's
    last commit was refused (state["commitFailed"]). After usage, `telegram`
    and `stop-everywhere` when they apply (_telegram_checks), then the
    build's seven while stages.build.mode is not off (_build_checks; while
    it is off only `workspace`, when a work folder is left over, and
    `verify` as a note, when a set-up or verification command is set). A
    check that raises is that line's failure, and the rest still run
    (_guarded). With `probe`, the login check starts one real
    headless run now, in the launchd job's environment (job_env), and records
    it like a tick's probe; without, it reports the last probe. The login
    check fails while the factory is on hold."""
    path = Path(backlog_path).resolve()
    checks: list = []
    home_dir = Path(home) if home is not None else Path.home()

    def add(name: str, ok, detail: str, note: bool = False) -> None:
        check = {"name": name, "ok": bool(ok), "detail": detail}
        if ok and note:
            check["note"] = True
        checks.append(check)

    binary = binary or factory_runner.find_binary()
    cli_version = None                  # Claude Code's version, for the sandbox line
    if binary and Path(binary).exists():
        try:
            version = run([binary, "--version"], capture_output=True, text=True, timeout=10)
        except subprocess.TimeoutExpired:
            add("claude", False, f"{binary} --version did not answer within 10 seconds")
        except OSError as e:
            add("claude", False, f"{binary} could not be run: {e}")
        else:
            add("claude", version.returncode == 0,
                f"{(version.stdout or version.stderr or '').strip()} at {binary}")
            if version.returncode == 0:
                found = VERSION_RE.search(version.stdout or "")
                cli_version = found.group(0) if found else None
    else:
        add("claude", False, "the claude command was not found")

    environ = os.environ if environ is None else environ
    problems = _settings_problems(path, home_dir)
    if problems:
        add("api-key", False, "; ".join(problems))
    else:
        add("api-key", True,
            "ANTHROPIC_API_KEY is set in this shell; factory runs remove it, so they stay "
            "on the subscription" if "ANTHROPIC_API_KEY" in environ
            else "ANTHROPIC_API_KEY is not set")

    config_ok = True
    try:
        cfg = store.load_config(path)
        add("config", True, "valid; the factory is switched " + ("on" if cfg["enabled"] else "off"))
    except core.BacklogError as e:
        cfg = store.DEFAULT_CONFIG
        config_ok = False
        add("config", False, str(e))
    if config_ok:
        _guarded(add, "stages", _stage_checks, path, cfg, binary)

    target = plist_path(path, home)
    if not target.exists():
        add(JOB_CHECK, False,
            f"no job is installed; run: backlog.py factory launchd {path} install")
    else:
        _guarded(add, JOB_CHECK, _check_job, run, path, cfg, target, home_dir)

    if probe:
        spec = factory.probe_spec(path, cfg)
        spec["sessionId"] = factory_runner.new_session_id()
        # The job's environment, not this shell's: a login token or a config
        # folder only the shell has must not make the probe pass.
        spec["env"] = dict(job_env(binary), **{k: environ[k] for k in ("USER", "LOGNAME")
                                               if k in environ})
        done = (runner or factory_runner.run)(spec)
        ok, error = factory.probe_verdict(done)
        detail = "a headless run answered" if ok else error
        if config_ok:
            detail += _record_probe(path, cfg, done, spec)
    else:
        last = store.load_state(path).get("probe")
        ok = bool(last and last["ok"])
        if not last:
            detail = "no probe has run yet; run doctor with --probe"
        else:
            detail = f"last probe at {last['at']}: " + (
                "ok" if last["ok"] else (last.get("error") or "failed"))
            if last.get("credentialExpiresAt"):
                detail += f"; login valid until {last['credentialExpiresAt']}"
    state = store.load_state(path)
    hold = state.get("hold")
    if hold:
        ok = False
        detail = (fgit.clean(factory.hold_summary(hold, cfg), asks.ALERT_MAX) + " "
                  + fgit.clean(detail, asks.ALERT_MAX))
    add("login", ok, detail)

    failed = state.get("commitFailed")
    if failed:
        add("commit", False,
            fgit.clean(asks.alert("commit", {"reason": failed.get("reason")}), asks.ALERT_MAX)
            + f" Last refused at {failed.get('at')}. Check the project's git hooks and commit "
              "signing under launchd")

    _guarded(add, "usage", _usage_check, state.get("probe"))
    _guarded(add, "telegram", _telegram_checks, path, cfg, config_ok, state, run, home)
    if config_ok:
        _build_checks(add, path, cfg, state, run, home_dir, binary, cli_version)
    return checks
