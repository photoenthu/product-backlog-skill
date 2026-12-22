# skills/new-product-backlog/scripts/factory_verify.py
"""The verify stage: the first stage done by code. Pure stdlib. No model is
started here: code runs the project's own verification commands on a fresh
checkout of what the build made, and the result decides the next stage.

  prepare   (before the run) refuses the tick (factory.NotNow, never an
            attempt) when no verification command is set, when
            stages.verify.sandbox is `on` and sandbox-exec cannot apply a
            profile, or when the item's temporary folder cannot be used;
            a row with no build head, or whose branch in the main
            repository is missing or not at that head, is a failed attempt;
  run       one pass: factory_workspace.checkout of the item's branch at the
            build's head into verify/, then the set-up commands there (with
            the network), then every verification command in order (with no
            network), stopping at the first that fails. After a first pass
            that passed, for a build that changed existing tests
            (build.testsChanged), a second pass on a new checkout with those
            files restored from the base: its result is only baseTests,
            `pass` or `fail`, and it never fails the item;
  validate  the result's shape, and its head the row's build head;
  next      (inside the write lock: no git, no slow work) all passing goes
            to review with the verify record; a failure goes back to build
            with the failing command and its output as evidence
            (factory_build.back), or parks a second return.

The order inside a pass keeps git out of a used checkout: checkout, then
(second pass only) restore, back to back and before any command runs in
that verify/; then set-up; then the commands. After the first command has
run there, the launcher runs no git with verify/ as its repository (a
command can plant core.fsmonitor or a hook in verify/.git). The second pass
gets a new checkout, which removes the old verify/ first.

The verification sandbox, with stages.verify.sandbox `on`: each command runs
under /usr/bin/sandbox-exec with a profile written to the run folder (which
no command can write) before each pass. A command writes only the checkout
(verify/), the item's home/ and its temporary folder. It cannot read
factory_exec.hidden under the account's home, stages.verify.hide, the main
repository (the operator's working files and git objects; the checkout
needs none of it), the item's repo/ and meta.json, the other entries of
this project's folder in the work root, the other projects' folders there,
or the other items' temporary folders. Those last are listed when the pass
starts: a folder that appears later is not covered. sandbox-exec reads the
profile before the sandbox applies, and the log is a descriptor the
launcher opened, so hiding the main repository hides neither (measured on
2026-12-21). Set-up commands run under the same rules with the network
allowed (factory_workspace.setup). With the sandbox `off` there is no
profile and no sandbox-exec, so none of these write, read or network rules
exist; HOME, TMPDIR and a scrubbed environment are still the item's.

Every step is bounded by the stage's time limit (ctx["deadline"]): a
command gets the less of its own timeoutSeconds and what is left. A command
cut short by what was left of the stage, or a step with nothing left before
it, is factory_exec.TimedOut (the stage's timeout, a failed attempt, never
the build's fault). Known limit: a checkout is bounded by its own git time
limits, not by the stage's. Before each step ctx["on_heartbeat"] is called,
so a stop, a blackout window or a SIGTERM noted between two commands ends
the stage before the next one starts.

Registered as factory_stages.STAGES["verify"] when this module loads, which
factory_stages does at its end. This module must not import factory.py at
load; prepare takes NotNow from it at call time.
"""
from __future__ import annotations

import os
import re
import time
import unicodedata
from pathlib import Path

import core
import factory_store as store
import factory_stages as stages     # first of the factory's modules: it loads the rest in order
import factory_build as build
import factory_exec as fexec
import factory_git as fgit
import factory_workspace as ws

LOG_NAME = "verify.log"
PROFILE_NAME = "verify.sb"
HEARTBEAT_SECONDS = 5.0
SETUP_PREFIX = "setup:"
RESULT_KEYS = ("head", "passed", "sandbox", "commands", "failed")
COMMAND_KEYS = ("name", "exit", "seconds")
COMMAND_OPTIONAL = ("timedOut", "output")
FAILED_KEYS = ("name", "exit", "output")
_HEX40 = re.compile(r"[0-9a-f]{40}")
TOO_LARGE_NOTE = "[ended: its output passed the limit]"


def verify_limit(item, cfg, ctx) -> int:
    """The whole stage's time limit: stages.verify.timeoutSeconds."""
    return cfg["stages"]["verify"]["timeoutSeconds"]


# ---------------------------------------------------------------- output ----

def kept(text) -> str:
    """The output kept with a command's result, which goes into a committed
    row: line breaks kept (a carriage return or a line separator becomes
    one), a tab a space, every other control or format character a ?, each
    real absolute path cut to its last segment (no home folder reaches the
    row), and at most core.OUTPUT_MAX characters from the end."""
    text = text if isinstance(text, str) else str(text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    out = []
    for c in text:
        kind = unicodedata.category(c)
        if c == "\n" or kind in ("Zl", "Zp"):
            out.append("\n")
        elif c == "\t":
            out.append(" ")
        elif kind in ("Cc", "Cf", "Cs"):
            out.append("?")
        else:
            out.append(c)
    lines = "".join(out).split("\n")
    return "\n".join(fgit.cut_paths(line) for line in lines)[-core.OUTPUT_MAX:]


# ------------------------------------------------------------- prepare ----

def _head(item):
    record = (item.get("factory") or {}).get("build")
    head = record.get("head") if isinstance(record, dict) else None
    if not (isinstance(head, str) and _HEX40.fullmatch(head)):
        raise core.BacklogError("the row has no build head: nothing to verify")
    return head


def verify_prepare(item, cfg, ctx) -> None:
    """Refuse the tick (NotNow, never an attempt) when no verification
    command is set ("verify"), when the sandbox is `on` and cannot be
    applied ("sandbox"), or when the item's temporary folder cannot be used
    ("workspace"). Raise core.BacklogError (a failed attempt)
    for a row with no build head, a head that is not a commit of the main
    repository, or an item branch there that is missing or not at that
    head. Writes nothing in ctx["runDir"]."""
    import factory                      # at call time: factory imports this module's registry
    NotNow = factory.NotNow
    if not cfg["stages"]["verify"]["commands"]:
        # Nothing to run would pass every build: the item waits instead.
        raise NotNow("verify", "no verification command is set (stages.verify.commands)")
    if cfg["stages"]["verify"]["sandbox"] == "on":
        problem = fexec.sandbox_problem()
        if problem is not None:
            raise NotNow("sandbox", fgit.clean(problem, build.DETAIL_MAX))
    head = _head(item)
    root = ctx["root"]
    try:
        branch = fgit.check_factory_branch(ws.branch_name(item))
    except ValueError as e:
        raise core.BacklogError(f"the item's branch cannot be used: {fgit.clean(e)}") from None
    if fgit.head_of(root, head) != head:
        raise core.BacklogError(f"the build's head {head[:12]} is not a commit of the main "
                                "repository")
    tip = fgit.head_of(root, "refs/heads/" + branch)
    if tip is None:
        raise core.BacklogError(f"the branch {branch} is not in the main repository")
    if tip != head:
        raise core.BacklogError(f"the branch {branch} is at {tip[:12]}, not the build's head "
                                f"{head[:12]}")
    try:
        ws.ensure_tmp(ctx["backlog_path"], item["id"])
    except (RuntimeError, OSError) as e:
        raise NotNow("workspace", fgit.clean(e, build.DETAIL_MAX)) from None


# ----------------------------------------------------------------- run ----

def _others(folder, mine) -> list:
    """The paths of the entries directly under `folder` but `mine`, sorted;
    none when it cannot be listed."""
    try:
        with os.scandir(folder) as found:
            names = sorted(entry.name for entry in found)
    except OSError:
        return []
    return [os.path.join(folder, name) for name in names if name != mine]


def _work_hidden(backlog_path, item_id, root) -> list:
    """The main repository's root, the item's repo/ and meta.json, the other
    entries of the project's folder in the work root, the other projects'
    folders, and the other items' temporary folders, as they are now."""
    p = ws.paths(backlog_path, item_id)
    project = p["dir"].parent
    extra = [os.fspath(root), str(p["repo"]), str(p["meta"])]
    extra += _others(project, p["dir"].name)
    extra += _others(project.parent, project.name)
    extra += _others(p["tmp"].parent, p["tmp"].name)
    return extra


def hidden_paths(backlog_path, item_id, cfg, root) -> list:
    """What a verification or set-up command may not read (see the module
    docstring), as factory_exec.hidden gives it: the entries under the
    account's home and stages.verify.hide, then _work_hidden."""
    return fexec.hidden(ws._real_home(), [*cfg["stages"]["verify"]["hide"],
                                          *_work_hidden(backlog_path, item_id, root)])


def _inside(path, folder) -> bool:
    real, top = os.path.realpath(path), os.path.realpath(folder)
    return real == top or real.startswith(top.rstrip("/") + "/")


def _step(ctx) -> float:
    """Before each step: the heartbeat (a stop, a blackout window or a
    SIGTERM noted ends the stage here), then the seconds left of the stage.
    Raises factory_exec.TimedOut when none are left."""
    ctx["on_heartbeat"]()
    left = ctx["deadline"] - time.monotonic()
    if left <= 0:
        raise fexec.TimedOut("the stage passed its time limit")
    return left


def _note(log, text) -> None:
    with open(log, "a", encoding="utf-8") as f:
        f.write(text)


def _entry(name, exit_code, seconds, timed_out, output=None) -> dict:
    entry = {"name": name, "exit": exit_code, "seconds": seconds}
    if timed_out:
        entry["timedOut"] = True
    if output is not None:
        entry["output"] = output
    return entry


def _pass(item, cfg, ctx, label, restore=None):
    """One pass on a new checkout: (commands, failed), as in verify_run."""
    backlog, item_id = ctx["backlog_path"], item["id"]
    record = item["factory"]["build"]
    run_dir = Path(ctx["runDir"])
    log = run_dir / LOG_NAME
    _step(ctx)
    try:
        where = ws.checkout(backlog, item, record["head"])
        if restore is not None:         # back to back with checkout: no command ran there
            ws.restore(backlog, item_id, restore[0], restore[1])
    except fgit.GitError as e:
        raise core.BacklogError(f"the checkout could not be made: {e.text or e.kind}") from None
    p = ws.paths(backlog, item_id)
    tmp = ws.ensure_tmp(backlog, item_id)
    env = fexec.command_env(p["dir"], tmp=tmp)
    extra, profile = [], None
    if cfg["stages"]["verify"]["sandbox"] == "on":
        extra = _work_hidden(backlog, item_id, ctx["root"])
        hide = fexec.hidden(ws._real_home(), [*cfg["stages"]["verify"]["hide"], *extra])
        profile = run_dir / PROFILE_NAME
        if any(_inside(profile, d) for d in (where, p["home"], tmp)):
            raise ValueError("the verify profile must not be written where a command can write")
        profile.write_text(fexec.profile([where, p["home"], tmp], hide, network=False),
                           encoding="utf-8")
    _note(log, f"== {label}\n")
    if cfg["workspace"]["setup"]:
        _step(ctx)
        failed = ws.setup(backlog, item_id, cfg, where, log, ctx["mark"], ctx["deadline"],
                          on_start=ctx["on_start"], on_heartbeat=ctx["on_heartbeat"],
                          heartbeat_seconds=HEARTBEAT_SECONDS, hide=extra)
        if failed is not None:
            if failed["timedOut"] and time.monotonic() >= ctx["deadline"]:
                raise fexec.TimedOut("the stage passed its time limit during set-up "
                                     f"command {failed['name']}")
            name = SETUP_PREFIX + failed["name"]
            output = kept(failed["tail"])
            return ([_entry(name, failed["exit"], failed["seconds"], failed["timedOut"],
                            output)],
                    {"name": name, "exit": failed["exit"], "output": output})
    commands = []
    for command in cfg["stages"]["verify"]["commands"]:
        left = _step(ctx)
        own = float(command["timeoutSeconds"])
        _note(log, f"== {command['name']}\n")
        done = fexec.run(command["run"], cwd=where, env=env, timeout=min(own, left), log=log,
                         mark=ctx["mark"], profile=profile, on_start=ctx["on_start"],
                         on_heartbeat=ctx["on_heartbeat"], heartbeat_seconds=HEARTBEAT_SECONDS)
        if done["timedOut"] and left < own:
            raise fexec.TimedOut(f"the stage passed its time limit during {command['name']}")
        if done["exit"] == 0:
            commands.append(_entry(command["name"], 0, done["seconds"], False))
            continue
        tail = done["tail"]
        if done["tooLarge"]:
            tail = tail.rstrip("\n") + "\n" + TOO_LARGE_NOTE + "\n"
        output = kept(tail)
        commands.append(_entry(command["name"], done["exit"], done["seconds"],
                               done["timedOut"], output))
        return commands, {"name": command["name"], "exit": done["exit"], "output": output}
    return commands, None


def verify_run(item, cfg, ctx) -> dict:
    """Verify the build's head: a first pass and, after one that passed, for
    a build that changed existing tests, a second pass with those files as
    they were at the base. Returns {"head", "passed", "sandbox", "commands",
    "failed", "baseTests"?}: each command run in the first pass as {"name",
    "exit", "seconds", "timedOut"?, "output"?} (output only for the one that
    failed; a failing set-up command is named setup:<name>), and "failed"
    {"name", "exit", "output"} of the first failure, else None.

    A factory_git.GitError from a checkout is core.BacklogError (a failed
    attempt) with its clean text; factory_exec.TimedOut is the stage's
    timeout; what the engine's callbacks raise (a stop, an interruption, a
    SIGTERM) passes, and ends the running command."""
    record = item["factory"]["build"]
    commands, failed = _pass(item, cfg, ctx, "pass 1: the build's head")
    result = {"head": record["head"], "passed": failed is None,
              "sandbox": cfg["stages"]["verify"]["sandbox"], "commands": commands,
              "failed": failed}
    changed = record.get("testsChanged") or []
    if failed is None and changed:
        _, again = _pass(item, cfg, ctx, "pass 2: the changed tests as they were at the base",
                         restore=(record["base"], list(changed)))
        result["baseTests"] = "pass" if again is None else "fail"
    return result


# ------------------------------------------------------------ validate ----

def _is_whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _command_problems(entry, p) -> list:
    if not (isinstance(entry, dict) and set(COMMAND_KEYS) <= set(entry)
            and set(entry) <= set(COMMAND_KEYS + COMMAND_OPTIONAL)):
        return [f"{p}: must have name, exit and seconds, and may have timedOut and output"]
    problems = []
    if not (isinstance(entry["name"], str) and entry["name"]):
        problems.append(f"{p}.name: must be a non-empty string")
    if entry["exit"] is not None and not _is_whole(entry["exit"]):
        problems.append(f"{p}.exit: must be a whole number or null")
    seconds = entry["seconds"]
    if not (isinstance(seconds, (int, float)) and not isinstance(seconds, bool)
            and seconds >= 0 and seconds != float("inf")):
        problems.append(f"{p}.seconds: must be a number, 0 or more")
    if "timedOut" in entry and not isinstance(entry["timedOut"], bool):
        problems.append(f"{p}.timedOut: must be true or false")
    if "output" in entry and not (isinstance(entry["output"], str)
                                  and len(entry["output"]) <= core.OUTPUT_MAX):
        problems.append(f"{p}.output: must be a string of at most {core.OUTPUT_MAX} characters")
    return problems


def verify_validate(result, item, ctx) -> list:
    """Problems with a verify result: its shape (verify_run's), its head the
    row's build head, `passed` true exactly when nothing failed, and
    baseTests only after a pass."""
    if not isinstance(result, dict):
        return ["the result must be an object"]
    keys = set(result)
    if not (set(RESULT_KEYS) <= keys <= set(RESULT_KEYS) | {"baseTests"}):
        return ["the result must have exactly " + ", ".join(RESULT_KEYS)
                + ", and may have baseTests"]
    problems = []
    build_record = (item.get("factory") or {}).get("build")
    if not (isinstance(build_record, dict) and result["head"] == build_record.get("head")):
        problems.append("head: is not the build's head")
    if not isinstance(result["passed"], bool):
        problems.append("passed: must be true or false")
    if result["sandbox"] not in core.VERIFY_SANDBOX:
        problems.append("sandbox: must be one of " + ", ".join(core.VERIFY_SANDBOX))
    commands = result["commands"]
    if not (isinstance(commands, list) and len(commands) <= core.COMMANDS_MAX):
        problems.append(f"commands: must be a list of at most {core.COMMANDS_MAX}")
    else:
        for n, entry in enumerate(commands):
            problems.extend(_command_problems(entry, f"commands[{n}]"))
    failed = result["failed"]
    if failed is not None:
        if not (isinstance(failed, dict) and set(failed) == set(FAILED_KEYS)
                and isinstance(failed["name"], str) and failed["name"]
                and (failed["exit"] is None or _is_whole(failed["exit"]))
                and isinstance(failed["output"], str)
                and len(failed["output"]) <= core.OUTPUT_MAX):
            problems.append("failed: must be null or exactly {name, exit, output}")
    if isinstance(result["passed"], bool) and result["passed"] != (failed is None):
        problems.append("passed: must be true exactly when nothing failed")
    if "baseTests" in result:
        if result["baseTests"] not in core.BASE_TESTS:
            problems.append("baseTests: must be one of " + ", ".join(core.BASE_TESTS))
        elif result["passed"] is not True:
            problems.append("baseTests: only after a first pass that passed")
    return problems


# ---------------------------------------------------------------- next ----

def _how(result) -> str:
    """How the failed command ended, for the evidence."""
    last = result["commands"][-1] if result["commands"] else {}
    if last.get("timedOut"):
        return "timed out"
    code = result["failed"]["exit"]
    return f"exit {code}" if code is not None else "ended without an exit code"


def verify_next(item, result, ctx) -> dict:
    """The answer for a result that passed verify_validate. Runs inside
    core.write_lock: no git, no slow work, no file read. The verify record
    is the result less "failed", with when and the run."""
    now, cfg, run = ctx["now"], ctx["cfg"], ctx["run"]
    record = {"at": store.iso(now), "run": run}
    record.update({key: result[key] for key in ("head", "passed", "sandbox", "commands")})
    if "baseTests" in result:
        record["baseTests"] = result["baseTests"]
    verified = ["verified", {"run": run, "passed": result["passed"],
                             "baseTests": result.get("baseTests")}]
    if result["passed"]:
        return {"stage": "review", "factory": {"verify": record}, "events": [verified]}
    failed = result["failed"]
    evidence = f"{failed['name']} failed ({_how(result)}):\n{failed['output']}"
    answer = build.back(item, cfg, "verify", evidence, now)
    answer["factory"] = dict(answer.get("factory") or {}, verify=record)
    answer["events"] = [verified] + list(answer.get("events") or [])
    return answer


stages.STAGES["verify"] = {
    "context": True,
    "prepare": verify_prepare,
    "run": verify_run,
    "limit": verify_limit,
    "validate": verify_validate,
    "next": verify_next,
}
