# skills/new-product-backlog/scripts/factory_install.py
"""Install the factory's launchd job for one project, and check the project
is ready for it. Pure stdlib; macOS only (launchd).

The job runs `backlog.py factory tick <backlog>` every `tickMinutes`. It
points at the backlog.py beside this file. After a plugin upgrade that path
may be gone (the plugin cache is versioned): `doctor` says so, and installing
again fixes it. Changing `tickMinutes` needs a re-install for the same reason.
Installing or uninstalling while a run is going ends the tick, and the run is
ended by the project's next tick.
"""
from __future__ import annotations

import hashlib
import os
import plistlib
import re
import subprocess
import sys
from pathlib import Path

import core
import factory
import factory_runner
import factory_store as store

LABEL_PREFIX = "com.product-backlog.factory."
_SYSTEM_PATH = ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin",
                "/usr/sbin", "/sbin")


def label(backlog_path) -> str:
    """One job per backlog file: the project folder's name, plus a short hash
    of the full path so two projects with the same name never collide."""
    path = Path(backlog_path).resolve()
    folder = path.parent
    conventional = folder.name == "backlog" and folder.parent.name == "docs"
    root = folder.parent.parent if conventional else folder
    name = re.sub(r"[^a-z0-9]+", "-", root.name.lower()).strip("-") or "project"
    digest = hashlib.sha1(str(path).encode("utf-8")).hexdigest()[:8]
    return f"{LABEL_PREFIX}{name}-{digest}"


def plist_path(backlog_path, home=None) -> Path:
    base = Path(home) if home is not None else Path.home()
    return base / "Library" / "LaunchAgents" / (label(backlog_path) + ".plist")


def plist(backlog_path, tick_minutes: int = 10, script=None, python=None, claude=None) -> dict:
    """The launchd job as a dict. The environment is PATH and HOME only: no
    API key and no project secret reaches a tick."""
    path = Path(backlog_path).resolve()
    script = script or str(Path(__file__).resolve().parent / "backlog.py")
    dirs = ([str(Path(claude).parent)] if claude else []) + list(_SYSTEM_PATH)
    log = str(store.launchd_log_path(path))
    return {
        "Label": label(path),
        "ProgramArguments": [python or sys.executable, str(script),
                             "factory", "tick", str(path)],
        "StartInterval": int(tick_minutes) * 60,
        "WorkingDirectory": str(path.parent),
        "EnvironmentVariables": {"PATH": ":".join(dict.fromkeys(dirs)),
                                 "HOME": str(Path.home())},
        "StandardOutPath": log,
        "StandardErrorPath": log,
        "ProcessType": "Background",
        "RunAtLoad": False,
    }


def job(backlog_path) -> dict:
    """The plist for this project as it would be installed now."""
    cfg = store.load_config(backlog_path)
    return plist(backlog_path, tick_minutes=cfg["tickMinutes"],
                 claude=factory_runner.find_binary())


def install(backlog_path, run=subprocess.run, home=None) -> Path:
    """Write the plist and (re)load the job. Returns the plist's path."""
    path = Path(backlog_path).resolve()
    store.ensure_dir(path)                      # the job's log goes there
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
    path = Path(backlog_path).resolve()
    run(["launchctl", "bootout", f"gui/{os.getuid()}/{label(path)}"],
        capture_output=True, text=True)
    try:
        plist_path(path, home).unlink()
        return True
    except FileNotFoundError:
        return False


def _check_job(add, run, path, cfg, target) -> None:
    """The launchd check for an installed plist: readable, this copy, a live
    interpreter, the configured interval, and loaded."""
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
    script = Path(args[1])
    here = Path(__file__).resolve().parent / "backlog.py"
    if not script.exists():
        add("launchd", False,
            f"the job points at {script}, which no longer exists; install it again")
    elif script.resolve() != here:
        add("launchd", False,
            f"the job runs {script}, not this copy ({here}); run "
            f'"factory launchd {path} install" from the copy you want')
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
                "loaded" if shown.returncode == 0
                else "installed but not loaded; install it again")


def doctor(backlog_path, probe: bool = False, runner=None, home=None,
           run=subprocess.run, binary=None, environ=None) -> list:
    """Is this project ready for the factory? Five checks, each
    {"name", "ok", "detail"}. With `probe`, the login check starts one real
    headless run now; without, it reports the last daily probe."""
    path = Path(backlog_path).resolve()
    checks: list = []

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
    add("api-key", True,
        "ANTHROPIC_API_KEY is set in this shell; factory runs remove it, so they stay "
        "on the subscription" if "ANTHROPIC_API_KEY" in environ
        else "ANTHROPIC_API_KEY is not set")

    try:
        cfg = store.load_config(path)
        add("config", True, "valid; the factory is switched " + ("on" if cfg["enabled"] else "off"))
    except core.BacklogError as e:
        cfg = store.DEFAULT_CONFIG
        add("config", False, str(e))

    target = plist_path(path, home)
    if not target.exists():
        add("launchd", False,
            f"no job is installed; run: backlog.py factory launchd {path} install")
    else:
        _check_job(add, run, path, cfg, target)

    if probe:
        spec = factory.probe_spec(path, cfg)
        spec["sessionId"] = factory_runner.new_session_id()
        done = (runner or factory_runner.run)(spec)
        answer = str((done.get("result") or {}).get("result") or "").strip()
        # The same rule as factory._judge: a timeout or an error fails, and so
        # does any answer other than OK.
        error = done.get("error") or ("the probe timed out" if done.get("timedOut") else None)
        ok = not error and answer == "OK"
        add("login", ok, "a headless run answered" if ok
            else (error or "the probe did not answer OK"))
    else:
        last = store.load_state(path).get("probe")
        if not last:
            add("login", False, "no probe has run yet; run doctor with --probe")
        else:
            detail = f"last probe at {last['at']}: " + (
                "ok" if last["ok"] else (last.get("error") or "failed"))
            if last.get("credentialExpiresAt"):
                detail += f"; login valid until {last['credentialExpiresAt']}"
            add("login", last["ok"], detail)
    return checks
