# skills/new-product-backlog/scripts/factory_install.py
"""Install the factory's launchd job for one project, and check the project
is ready for it. Pure stdlib; macOS only (launchd).

The job runs a small launcher file (`tick.py` in the machine folder) every
`tickMinutes`; the launcher finds the right copy of `backlog.py` and runs
`factory tick <backlog>` with it. The plugin cache is versioned, so a plugin
upgrade moves the copy: the launcher follows it, the job does not break.
Changing `tickMinutes` needs a re-install.
Installing or uninstalling while a run is going ends the tick, and the run is
ended by the project's next tick.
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

import core
import factory
import factory_machine as machine
import factory_runner
import factory_store as store

LABEL_PREFIX = "com.product-backlog.factory."
_SYSTEM_PATH = ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin",
                "/usr/sbin", "/sbin")


LAUNCHER_VERSION = 1
LAUNCHER_NAME = "tick.py"

# The launcher is what finds the plugin, so it imports nothing from it and
# carries its own copy of choose_copy(); a test runs both on the same cases.
LAUNCHER_SOURCE = '''\
"""The factory's launchd entry point. Run as: tick.py <backlog> <installed_from>.
Finds the right backlog.py (it moves when the plugin upgrades) and runs
`factory tick <backlog>` with it. Written by `factory launchd ... install`."""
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


def launcher_path() -> Path:
    return machine.machine_dir() / LAUNCHER_NAME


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


def _write_launcher() -> Path:
    """The launcher file, written atomically (a tick may be reading it)."""
    target = launcher_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=str(target.parent), prefix=".tick-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(LAUNCHER_SOURCE)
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
        "ProgramArguments": [python or _python(), str(launcher_path()),
                             str(path), str(script)],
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
    """Write the launcher and the plist and (re)load the job. Returns the
    plist's path."""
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
    path = Path(backlog_path).resolve()
    run(["launchctl", "bootout", f"gui/{os.getuid()}/{label(path)}"],
        capture_output=True, text=True)
    try:
        plist_path(path, home).unlink()
        return True
    except FileNotFoundError:
        return False


def _check_job(add, run, path, cfg, target, home=None) -> None:
    """The launchd check for an installed plist: readable, made by this
    version, the launcher in place, a copy to run, a live interpreter, the
    configured interval, and loaded."""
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


def _settings_problems(path, home) -> list:
    """Settings that would bill a factory run to an API key instead of the
    subscription: one message per key found, naming its file."""
    root = factory._project_root(path)
    files = (Path(home) / ".claude" / "settings.json",
             root / ".claude" / "settings.json",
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
        problems += [f"{file}: {key} is set; a factory run would be billed to it"
                     for key in keys]
    return problems


def _record_probe(path, cfg, done, model) -> str:
    """Fold a probe's run into the project's state and the machine's meter,
    like a tick's probe does. Returns text to append to the check's detail."""
    with store.tick_lock(path) as held:
        if not held:
            return " (not recorded: a tick is running)"
        now = store.now_utc()
        state = store.load_state(path)
        factory.absorb(path, cfg, state, done, model, now, True)
        ok, error = factory.probe_verdict(done)
        result = done.get("result") if isinstance(done.get("result"), dict) else {}
        state["lastProbeDay"] = store.iso(now)[:10]
        state["probe"] = {"at": store.iso(now), "ok": ok, "error": error,
                          "credentialExpiresAt": result.get("credential_expires_at")}
        store.save_state(path, state)
    return ""


def _usage_check(add) -> None:
    try:
        meter = machine.read_meter()
    except OSError:
        meter = {"windows": {}, "overage": None}
    windows = meter.get("windows") or {}
    if not windows:
        add("usage", True, "no reading yet; the next probe takes one")
        return
    parts = []
    for name, window in windows.items():
        try:
            parts.append(f"{name} {round(float(window['utilization']) * 100)}%")
        except (KeyError, TypeError, ValueError):
            continue
    detail = ", ".join(parts)
    overage = meter.get("overage")
    ok = True
    if isinstance(overage, dict):
        if overage.get("status") == "rejected":
            detail += "; extra usage is off"
        else:
            ok = False
            detail += "; extra usage is ON: switch it off in your Claude account"
    add("usage", ok, detail)


def doctor(backlog_path, probe: bool = False, runner=None, home=None,
           run=subprocess.run, binary=None, environ=None) -> list:
    """Is this project ready for the factory? Six checks, each
    {"name", "ok", "detail"}. With `probe`, the login check starts one real
    headless run now and records it like a tick's probe; without, it reports
    the last daily probe."""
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

    target = plist_path(path, home)
    if not target.exists():
        add("launchd", False,
            f"no job is installed; run: backlog.py factory launchd {path} install")
    else:
        _check_job(add, run, path, cfg, target, home_dir)

    if probe:
        spec = factory.probe_spec(path, cfg)
        spec["sessionId"] = factory_runner.new_session_id()
        done = (runner or factory_runner.run)(spec)
        ok, error = factory.probe_verdict(done)
        detail = "a headless run answered" if ok else error
        if config_ok:
            detail += _record_probe(path, cfg, done, spec["model"])
        add("login", ok, detail)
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

    _usage_check(add)
    return checks
