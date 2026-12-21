# skills/new-product-backlog/scripts/factory_install.py
"""Install the factory's launchd job for one project, and check the project
is ready for it. Pure stdlib; macOS only (launchd).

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
"""
from __future__ import annotations

import hashlib
import json
import os
import plistlib
import pwd
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import core
import factory
import factory_events as events
import factory_machine as machine
import factory_runner
import factory_store as store
import factory_telegram as telegram
import prioritize

LABEL_PREFIX = "com.product-backlog.factory."
_SYSTEM_PATH = ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin",
                "/usr/sbin", "/sbin")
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
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(source)
        os.chmod(temp, 0o644)
        os.replace(temp, target)
    except BaseException:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise
    return target


def _python() -> str:
    """`python3` on PATH when it is the interpreter running now (that path
    survives a minor-version upgrade), else the running interpreter."""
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
    base = Path(home) if home is not None else Path.home()
    return base / "Library" / "LaunchAgents" / (label(backlog_path) + ".plist")


def job_env(claude=None) -> dict:
    """The job's environment: PATH and HOME only. No API key, no login token
    and no project secret reaches a tick."""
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
                             str(path), str(script)],
        "StartInterval": int(tick_minutes) * 60,
        "WorkingDirectory": str(path.parent),
        "EnvironmentVariables": job_env(claude),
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
        own = Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()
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
    _write_launcher()
    target = plist_path(path, home)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(plistlib.dumps(job(path)))
    domain = f"gui/{os.getuid()}"
    # Unload an earlier copy first; failing because none was loaded is fine.
    run(["launchctl", "bootout", f"{domain}/{label(path)}"], capture_output=True, text=True)
    loaded = run(["launchctl", "bootstrap", domain, str(target)],
                 capture_output=True, text=True)
    if loaded.returncode:
        why = (loaded.stderr or loaded.stdout or "").strip() or f"exit {loaded.returncode}"
        raise core.BacklogError(f"launchctl could not load the job: {why}")
    return target


def uninstall(backlog_path, run=subprocess.run, home=None) -> bool:
    """Unload the job and remove its plist. True if there was one."""
    _no_real_launchctl(run, "remove the tick job", home)
    path = Path(backlog_path).resolve()
    run(["launchctl", "bootout", f"gui/{os.getuid()}/{label(path)}"],
        capture_output=True, text=True)
    try:
        plist_path(path, home).unlink()
        return True
    except FileNotFoundError:
        return False


# ------------------------------------------------- the Telegram reader's job ----

def reader_plist_path(home=None) -> Path:
    base = Path(home) if home is not None else Path.home()
    return base / "Library" / "LaunchAgents" / (READER_LABEL + ".plist")


def reader_log_path() -> Path:
    return machine.machine_dir() / READER_LOG_NAME


def reader_plist(backlog_path, script=None, python=None) -> dict:
    """The reader's launchd job as a dict: one per computer, kept alive,
    started again no sooner than READER_THROTTLE_SECONDS after it ends.
    `backlog_path` is only the path its command line carries (the reader
    serves every registered project); it need not exist."""
    script = script or str(Path(__file__).resolve().parent / "backlog.py")
    log = str(reader_log_path())
    return {
        "Label": READER_LABEL,
        "ProgramArguments": [python or _python(), str(reader_launcher_path()),
                             str(Path(backlog_path).resolve()), str(script)],
        "KeepAlive": True,
        "ThrottleInterval": READER_THROTTLE_SECONDS,
        "RunAtLoad": True,
        "ProcessType": "Background",
        "StandardOutPath": log,
        "StandardErrorPath": log,
        "EnvironmentVariables": job_env(),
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
    _write_launcher(reader_launcher_path(), READER_LAUNCHER_SOURCE)
    target = reader_plist_path(home)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(plistlib.dumps(reader_plist(backlog_path)))
    domain = f"gui/{os.getuid()}"
    # Unload an earlier copy first; failing because none was loaded is fine.
    run(["launchctl", "bootout", f"{domain}/{READER_LABEL}"], capture_output=True, text=True)
    loaded = run(["launchctl", "bootstrap", domain, str(target)],
                 capture_output=True, text=True)
    if loaded.returncode:
        why = (loaded.stderr or loaded.stdout or "").strip() or f"exit {loaded.returncode}"
        raise core.BacklogError(f"launchctl could not load the reader job: {why}")
    return target


def uninstall_reader(run=subprocess.run, home=None) -> bool:
    """Unload the reader's job and remove its plist. True if there was one.
    The launcher file and the secret stay. The reader's standing read error
    is forgotten: with no job, nothing would ever clear it."""
    _no_real_launchctl(run, "remove the reader job", home)
    run(["launchctl", "bootout", f"gui/{os.getuid()}/{READER_LABEL}"],
        capture_output=True, text=True)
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
    if text != READER_LAUNCHER_SOURCE:
        return "problem", "installed, but its launcher file is missing or out of date"
    if choose_copy(args[3], Path(home) if home is not None else Path.home()) is None:
        return "problem", "installed, but no copy of backlog.py can be found"
    if not (os.path.isfile(args[0]) and os.access(args[0], os.X_OK)):
        return "problem", f"installed, but its Python ({args[0]}) no longer exists or cannot be run"
    try:
        shown = run(["launchctl", "print", f"gui/{os.getuid()}/{READER_LABEL}"],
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


def _check_job(add, run, path, cfg, target, home=None) -> None:
    """The launchd check for an installed plist: readable, made by this
    version, the launcher in place, a copy to run, a live interpreter, the
    configured interval, and loaded."""
    _no_real_launchctl(run, "look at the tick job", home)
    home = Path(home) if home is not None else Path.home()
    try:
        installed = plistlib.loads(target.read_bytes())
        args = installed["ProgramArguments"]
        usable = (isinstance(args, list) and len(args) >= 2
                  and all(isinstance(a, str) for a in args))
    except Exception:                       # any damage means "install it again"
        usable = False
    if not usable:
        add("launchd", False, "the plist could not be read; install it again")
        return
    launcher = launcher_path()
    try:
        launcher_text = launcher.read_text(encoding="utf-8")
    except OSError:
        launcher_text = None
    if Path(args[1]).resolve() != launcher.resolve():
        add("launchd", False, "the job was installed by an older version; install it again")
    elif launcher_text is None or f"LAUNCHER_VERSION = {LAUNCHER_VERSION}\n" not in launcher_text:
        add("launchd", False, "the launcher file is missing or out of date; install it again")
    elif installed.get("ProcessType") != TICK_PROCESS_TYPE:
        add("launchd", False, "the job was installed by an older version (it does not run "
                              "at standard priority); install it again")
    elif len(args) < 4:
        add("launchd", False, "the job's arguments are incomplete; install it again")
    elif choose_copy(args[3], home) is None:
        add("launchd", False, "no copy of backlog.py can be found; install it again")
    elif not Path(args[0]).exists():
        add("launchd", False,
            f"the job's Python ({args[0]}) no longer exists; install it again")
    elif installed.get("StartInterval") != cfg["tickMinutes"] * 60:
        add("launchd", False, "the job's interval differs from tickMinutes; install it again")
    else:
        label_ = installed.get("Label") or label(path)
        try:
            shown = run(["launchctl", "print", f"gui/{os.getuid()}/{label_}"],
                        capture_output=True, text=True, timeout=10)
        except subprocess.TimeoutExpired:
            add("launchd", False, "launchctl print did not answer within 10 seconds")
        except OSError as e:
            add("launchd", False, f"launchctl could not be run: {e}")
        else:
            add("launchd", shown.returncode == 0,
                f"loaded; runs {choose_copy(args[3], home)}" if shown.returncode == 0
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
    detail = ", ".join(f"{name} {stages[name]['mode']}" for name in named)
    notes = _waiting_notes(stages)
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
                f"git is not on the launchd job's PATH ({job_path}); the stages read the "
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


def doctor(backlog_path, probe: bool = False, runner=None, home=None,
           run=subprocess.run, binary=None, environ=None) -> list:
    """Is this project ready for the factory? Six checks, each
    {"name", "ok", "detail"}, and with a valid config the front half's lines
    after the config check: `stages` always, `goals` and `git` only when they
    fail (see _stage_checks). After login, `commit` only when the launcher's
    last commit was refused (state["commitFailed"]). After usage, `telegram`
    and `stop-everywhere` when they apply (_telegram_checks). With `probe`, the login check starts one real
    headless run now, in the launchd job's environment (job_env), and records
    it like a tick's probe; without, it reports the last probe. The login
    check fails while the factory is on hold."""
    path = Path(backlog_path).resolve()
    checks: list = []
    home_dir = Path(home) if home is not None else Path.home()

    def add(name: str, ok, detail: str) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    binary = binary or factory_runner.find_binary()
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
        _stage_checks(add, path, cfg, binary)

    target = plist_path(path, home)
    if not target.exists():
        add("launchd", False,
            f"no job is installed; run: backlog.py factory launchd {path} install")
    else:
        _check_job(add, run, path, cfg, target, home_dir)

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
        ok, detail = False, factory.hold_summary(hold, cfg) + "; " + detail
    add("login", ok, detail)

    failed = state.get("commitFailed")
    if failed:
        add("commit", False,
            f"the launcher's last commit was refused at {failed.get('at')}: {failed['reason']}; "
            "the backlog's changes stay uncommitted until one succeeds (check the project's "
            "git hooks and commit signing under launchd)")

    _usage_check(add, state.get("probe"))
    _telegram_checks(add, path, cfg, config_ok, state, run, home)
    return checks
