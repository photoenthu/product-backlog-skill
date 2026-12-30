# skills/new-product-backlog/scripts/factory_verify.py
"""The verify stage: the first stage done by code. Pure stdlib. No model is
started here: code runs the project's own verification commands on a fresh
checkout of what the build made, and the result decides the next stage.

  prepare   (before the run) refuses the tick (factory.NotNow, never an
            attempt) when no verification command is set, when
            stages.verify.sandbox is `on` and sandbox-exec cannot apply a
            profile, when the temporary root cannot be used, or when a
            command's program on PATH would not run in the sandbox
            (factory_workspace.program_problem); a row with
            no build head, or whose branch in the main repository is
            missing or not at that head, is a failed attempt;
  run       one pass: factory_workspace.new_pass (new folders, the item's
            branch checked out at the build's head), then the set-up
            commands there (with the network), then every verification
            command in order (with no network), stopping at the first that
            fails. After a first pass that passed, for a build that changed
            existing tests (build.testsChanged), a second pass in new
            folders with those files restored from the base: its result is
            only baseTests, `pass` or `fail`, and it never fails the item;
  validate  the result's shape, and its head the row's build head;
  next      (inside the write lock: no git, no slow work) all passing goes
            to review with the verify record; a failure goes back to build
            with the failing command and its output as evidence
            (factory_build.back), or parks a second return.

Every pass runs in folders nothing earlier could write. new_pass makes, under
a fresh random token, the checkout and HOME (<item>/verify/<token>/checkout
and /home) and the temporary folder (<tmp root>/<12 hex>.<token>/t), and does
all its git there (the checkout, and on the second pass the restore) before
any command runs in them. No profile of an earlier command, pass, attempt
or stage names them. A process a command leaves behind (one that started
its own session) is ended at the end of the pass, also one ended by a
time-out, a stop or an interruption (factory_workspace.end_left_behind: by
the pass's HOME and TMPDIR in its start-up environment; a left-behind-ended
event says how many). One that replaced its own environment when it started
a new program is not found that way: it lives on, inside its sandbox, with
write access only to its own pass's folders, until it exits.
What earlier passes left is renamed aside and removed at the start of a
pass; what cannot be removed is reported once in that run's next (a
verify-leftover event), never reused, and tried again by the next pass.

The verification sandbox, with stages.verify.sandbox `on`: each command runs
under /usr/bin/sandbox-exec with a profile written to the run folder (which
no command can write). Both profiles of a pass (set-up with the network,
commands without) are written before its first command, from the paths
taken then, and used for every command of the pass. A command writes only
its pass's checkout, HOME and temporary folder. Before each command, and
after the last, those three are checked by os.lstat: one a command
replaced (with a link, say) ends the pass as the build's failure (it is a
workspace problem before any command ran). A command cannot read
anything in the work root or the temporary root but its pass's three
folders (factory_exec.profile's confine: each root closed, the pass's
folders opened, file-read-metadata on the folders between), so it reads
no other pass's, item's or project's folders, and nothing a process left
behind makes there later, and nothing found there is listed or resolved to
build the profile. It cannot read the account's home folder, but for the
tool folders on its PATH and workspace.read (factory_workspace.home_rules),
nor factory_exec.hidden inside those, stages.verify.hide or the main
repository (the operator's working files and git objects; the checkout
needs none of it). The evidence of a set-up failure, or of a verification
command that exited 126 or 127, then says that a tool outside PATH is
opened with workspace.read; a program on PATH that is a link into a closed
folder is refused in prepare, naming the folder. /private/tmp and the
account's own temporary folder are closed the same way (shared_temp), but
for Apple's tool shims' cache (temp_caches).
sandbox-exec reads the profile before the sandbox applies, and a command
writes its output into a pipe the launcher reads and copies into the log
(factory_exec.run): it holds no descriptor to the log, which a program
that examines its own output would otherwise be refused (measured on
2026-12-22: cat, node, /usr/bin/python3), and a process it leaves behind
cannot grow it. With the
sandbox `off` there is no profile and no sandbox-exec, so none of these
write, read or network rules exist; HOME, TMPDIR and a scrubbed environment
are still the pass's.

Every step is bounded by the stage's time limit (ctx["deadline"]): a
command gets the less of its own timeoutSeconds and what is left, and each
git call of a checkout the less of its own limit and what is left. A
command cut short by what was left of the stage, or a step with nothing
left before it, is factory_exec.TimedOut (the stage's timeout, a failed
attempt, never the build's fault). In the second pass every failure but a
command's own non-zero exit is "did not finish": baseTests `fail` and a
verify-base-incomplete event, never the item's failure. Before each step,
and between the git steps of a checkout, ctx["on_heartbeat"] is called, so
a stop, a blackout window or a SIGTERM noted between two commands ends the
stage before the next one starts.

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
PROFILE_PREFIX = "verify."      # verify.<token>.sb in the run folder, one per pass
HEARTBEAT_SECONDS = 5.0
SETUP_PREFIX = "setup:"
# The shell's exits for a program it could not run (126: found, not runnable;
# 127: not found): under a profile that closes the home folder, often the
# sandbox, so the evidence carries factory_workspace.HOME_CLOSED_NOTE.
NOT_RUN_EXITS = (126, 127)
CHECK_NAME = "check:work-folders"   # the entry of a pass a replaced work folder ended
RESULT_KEYS = ("head", "passed", "sandbox", "commands", "failed")
RESULT_OPTIONAL = ("baseTests", "baseIncomplete", "leftovers")
COMMAND_KEYS = ("name", "exit", "seconds")
COMMAND_OPTIONAL = ("timedOut", "output")
FAILED_KEYS = ("name", "exit", "output")
NOTE_MAX = 300                  # baseIncomplete and each leftover line
LEFTOVERS_MAX = 20
_HEX40 = re.compile(r"[0-9a-f]{40}")
TOO_LARGE_NOTE = "[ended: its output passed the limit]"


def verify_limit(item, cfg, ctx) -> int:
    """The whole stage's time limit: stages.verify.timeoutSeconds."""
    return cfg["stages"]["verify"]["timeoutSeconds"]


# ---------------------------------------------------------------- output ----

def kept(text, cut=False) -> str:
    """The output kept with a command's result, which goes into a committed
    row: line breaks kept (a carriage return or a line separator becomes
    one), a tab a space, every other control or format character a ?, each
    real absolute path cut to its last segment (no home folder reaches the
    row), and at most core.OUTPUT_MAX characters from the end.

    `cut` says the text is the end of a longer output: its first line is
    then a part of a line, and a path cut there no longer starts with "/",
    so it is dropped (with no line break in the text, everything up to the
    first space; with no space either, everything)."""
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
    text = "".join(out)
    if cut:
        if "\n" in text:
            text = text.split("\n", 1)[1]
        else:
            found = re.search(r"\s", text)
            text = text[found.end():] if found else ""
    lines = text.split("\n")
    return "\n".join(fgit.cut_paths(line) for line in lines)[-core.OUTPUT_MAX:]


# ------------------------------------------------------------- prepare ----

def _head(item):
    record = (item.get("factory") or {}).get("build")
    head = record.get("head") if isinstance(record, dict) else None
    if not (isinstance(head, str) and _HEX40.fullmatch(head)):
        raise core.BacklogError("the row has no build head: nothing to verify")
    return head


def branch_at(root, item, head) -> str:
    """The item's branch, once the main repository at `root` shows that
    `head` is one of its commits and that the branch is there and at it.
    core.BacklogError (a failed attempt) otherwise. The review checks the
    build's head the same way."""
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
    return branch


def verify_prepare(item, cfg, ctx) -> None:
    """Refuse the tick (NotNow, never an attempt) when no verification
    command is set ("verify"), when the sandbox is `on` and cannot be
    applied ("sandbox"), or when the work root or the temporary root cannot
    be used (ws.root_problem: relative, or the work root inside the
    repository; or a temporary root not this user's) ("workspace"), never
    blamed on the build; and, with the sandbox on, when a set-up command's
    ("setup") or a verification command's ("verify") program would not run
    under the profile (factory_workspace.program_problem: a link on PATH
    into a folder the profile closes, named with the folder to add to
    workspace.read), or when a hidden path's real path is one a profile
    cannot name (hide_unnamed, "verify"). Raise core.BacklogError (a failed attempt) for a row with
    no build head, a head that is not a commit of the main repository, or
    an item branch there that is missing or not at that head. Writes
    nothing in ctx["runDir"]."""
    import factory                      # at call time: factory imports this module's registry
    NotNow = factory.NotNow
    if not cfg["stages"]["verify"]["commands"]:
        # Nothing to run would pass every build: the item waits instead.
        raise NotNow("verify", "no verification command is set (stages.verify.commands)")
    if store.sandboxed(cfg):
        problem = fexec.sandbox_problem()
        if problem is not None:
            raise NotNow("sandbox", fgit.clean(problem, build.DETAIL_MAX))
    problem = fexec.shell_problem()
    if problem is not None:
        raise NotNow("shell", problem)
    head = _head(item)
    root = ctx["root"]
    branch_at(root, item, head)
    try:
        problem = ws.root_problem(ctx["backlog_path"], root, "verify")
        if problem is None:             # checked first: a relative root is never made
            ws.ready_tmp_root(ctx["backlog_path"])
    except (RuntimeError, OSError) as e:
        raise NotNow("workspace", fgit.clean(e, build.DETAIL_MAX)) from None
    if problem is not None:
        raise NotNow("workspace", problem)
    if store.sandboxed(cfg):
        problem = hide_unnamed(cfg, root)
        if problem is not None:
            raise NotNow("verify", problem)
        # A program the profile would not let run is the sandbox's business,
        # never a failure charged to the build.
        for check, commands in (("setup", cfg["workspace"]["setup"]),
                                ("verify", cfg["stages"]["verify"]["commands"])):
            problem = ws.program_problem(ctx["backlog_path"], cfg,
                                         [c["run"] for c in commands], hide=[os.fspath(root)])
            if problem is not None:
                raise NotNow(check, fgit.clean(problem, build.DETAIL_MAX))


# ----------------------------------------------------------------- run ----

HIDE_UNNAMED = ("a path in stages.verify.hide (or the repository's own root) resolves to one a "
                "sandbox profile cannot name (a double quote, a backslash or a control "
                "character in its real path): hide the real path instead, or a folder above it")


def hide_unnamed(cfg, root) -> str | None:
    """HIDE_UNNAMED when a hidden path (hidden_paths) is clean as written but
    its real path is one a profile string cannot hold (fexec._real), else
    None. The config checks each entry as written; a link can still lead to
    such a path, and every pass would then fail on it. The text names no
    path: it can reach a row's lastError."""
    try:
        for path in hidden_paths(cfg, root):
            fexec._real(path)
    except ValueError:
        return HIDE_UNNAMED
    return None


def hidden_paths(cfg, root) -> list:
    """What a pass's verification and set-up commands may not read besides
    the work root and the temporary root (which the profile's confine rule
    closes but for the pass's own folders): factory_exec.hidden under the
    account's home, stages.verify.hide, and the main repository's root.
    Nothing found in either root is listed: a process a command left behind
    can make names there, and the launcher never resolves one."""
    return fexec.hidden(ws.real_home(), [*cfg["stages"]["verify"]["hide"], os.fspath(root)])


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


def _replaced(text):
    """The pass's end when a command replaced one of its work folders."""
    output = kept(text)
    return ([_entry(CHECK_NAME, None, 0, False, output)],
            {"name": CHECK_NAME, "exit": None, "output": output}, "replaced")


class _Pass:
    """One pass's outcome: `commands` (the entries recorded), `failed` (the
    first failure, or None), `kind` (None, or why it failed: "command" a
    command's own non-zero exit, "timeout" a command past its own limit,
    "setup" a set-up command, "replaced" a work folder a command replaced),
    and `leftovers` (what earlier passes left that could not be removed)."""

    def __init__(self, commands, failed, kind, leftovers):
        self.commands, self.failed, self.kind, self.leftovers = \
            commands, failed, kind, leftovers


def _pass(item, cfg, ctx, label, restore=None, found=None) -> _Pass:
    """One pass in new folders (factory_workspace.new_pass). The leftovers
    new_pass reports are also appended to `found` as soon as they are known,
    so they are not lost when the pass raises later."""
    backlog, item_id = ctx["backlog_path"], item["id"]
    record = item["factory"]["build"]
    run_dir = Path(ctx["runDir"])
    log = run_dir / LOG_NAME
    _step(ctx)
    base, files = restore if restore is not None else (None, ())
    try:
        folders = ws.new_pass(backlog, item, record["head"], base=base, files=files,
                              deadline=ctx["deadline"], check=ctx["on_heartbeat"], found=found)
    except fgit.GitError as e:
        raise core.BacklogError(f"the checkout could not be made: {e.text or e.kind}") from None
    try:
        return _commands(item, cfg, ctx, label, folders, log)
    finally:
        # After the last command and the work-folder check, and also when
        # the pass ends by a time-out, a stop or an interruption: nothing
        # is swallowed here.
        ws.end_left_behind(backlog, item_id, "verify", folders)


def _commands(item, cfg, ctx, label, folders, log) -> _Pass:
    """The set-up and verification commands of one pass in its `folders`."""
    backlog, item_id = ctx["backlog_path"], item["id"]
    run_dir = Path(ctx["runDir"])
    leftovers = folders["leftovers"]
    where = folders["checkout"]
    # Everything below that names a write folder is taken now, before the
    # pass's first command: no realpath, mkdir or profile after it.
    env = fexec.command_env(ws.paths(backlog, item_id)["dir"], tmp=folders["tmp"],
                            home=folders["home"])
    extra, profile = [os.fspath(ctx["root"])], None
    if store.sandboxed(cfg):
        profile = run_dir / f"{PROFILE_PREFIX}{folders['token']}.sb"
        if ws.under_roots(profile):
            raise ValueError("the verify profile must not be written where a command can write")
        profile.write_text(fexec.profile([where, folders["home"], folders["tmp"]],
                                         hidden_paths(cfg, ctx["root"]), network=False,
                                         confine=ws.confine_roots(),
                                         **ws.home_rules(backlog, cfg, env)), encoding="utf-8")
    _note(log, f"== {label}\n")
    ran = False                         # whether a command has run in this pass's folders
    if cfg["workspace"]["setup"]:
        _step(ctx)
        failed = ws.setup(backlog, item_id, cfg, where, log, ctx["mark"], ctx["deadline"],
                          on_start=ctx["on_start"], on_heartbeat=ctx["on_heartbeat"],
                          heartbeat_seconds=HEARTBEAT_SECONDS, hide=extra, folders=folders)
        if failed is not None:
            if failed.get("replaced"):
                commands, entry, kind = _replaced(failed["tail"])
                return _Pass(commands, entry, kind, leftovers)
            if failed["timedOut"] and time.monotonic() >= ctx["deadline"]:
                raise fexec.TimedOut("the stage passed its time limit during set-up "
                                     f"command {failed['name']}")
            name = SETUP_PREFIX + failed["name"]
            output = kept(failed["tail"], failed.get("cut", False))
            return _Pass([_entry(name, failed["exit"], failed["seconds"], failed["timedOut"],
                                 output)],
                         {"name": name, "exit": failed["exit"], "output": output}, "setup",
                         leftovers)
        ran = True
    commands = []
    for command in cfg["stages"]["verify"]["commands"]:
        left = _step(ctx)
        problem = ws.pass_problem(folders)
        if problem is not None:
            if not ran:
                raise RuntimeError(f"a work folder of the pass cannot be used: {problem}")
            entries, entry, kind = _replaced(ws.REPLACED.format(what=problem,
                                                                name=command["name"]))
            return _Pass(commands + entries, entry, kind, leftovers)
        own = float(command["timeoutSeconds"])
        _note(log, f"== {command['name']}\n")
        done = fexec.run(command["run"], cwd=where, env=env, timeout=min(own, left), log=log,
                         mark=ctx["mark"], profile=profile, on_start=ctx["on_start"],
                         on_heartbeat=ctx["on_heartbeat"], heartbeat_seconds=HEARTBEAT_SECONDS)
        ran = True
        if done["timedOut"] and left < own:
            raise fexec.TimedOut(f"the stage passed its time limit during {command['name']}")
        if done["exit"] == 0:
            commands.append(_entry(command["name"], 0, done["seconds"], False))
            continue
        tail, cut = done["tail"], done.get("cut", False)
        if done["tooLarge"]:
            tail = tail.rstrip("\n") + "\n" + TOO_LARGE_NOTE + "\n"
        output = kept(tail, cut)
        commands.append(_entry(command["name"], done["exit"], done["seconds"],
                               done["timedOut"], output))
        return _Pass(commands, {"name": command["name"], "exit": done["exit"],
                                "output": output},
                     "timeout" if done["timedOut"] else "command", leftovers)
    problem = ws.pass_problem(folders)
    if problem is not None:
        last = commands[-1]["name"] if commands else "set-up"
        entries, entry, kind = _replaced(f"a command replaced the work folder {problem} "
                                         f"by the time {last} had ended")
        return _Pass(commands + entries, entry, kind, leftovers)
    return _Pass(commands, None, None, leftovers)


def _incomplete(outcome) -> str | None:
    """Why a second pass did not finish, or None when it did (it passed, or
    a verification command exited non-zero: the base's tests failed)."""
    if outcome.kind in (None, "command"):
        return None
    if outcome.kind == "timeout":
        return f"{outcome.failed['name']} passed its own time limit"
    if outcome.kind == "setup":
        return f"set-up command {outcome.failed['name'][len(SETUP_PREFIX):]} failed"
    return "a command replaced a work folder"


def leftover_lines(found) -> list:
    """What new_pass reports it could not remove ({"path", "reason"}), as
    distinct clean lines of at most NOTE_MAX characters, at most
    LEFTOVERS_MAX of them."""
    out = []
    for entry in found:
        line = fgit.clean(f"{entry['path']}: {entry['reason']}", NOTE_MAX)
        if line not in out:
            out.append(line)
    return out[:LEFTOVERS_MAX]


def verify_run(item, cfg, ctx) -> dict:
    """Verify the build's head: a first pass and, after one that passed, for
    a build that changed existing tests, a second pass with those files as
    they were at the base. Returns {"head", "passed", "sandbox", "commands",
    "failed", "baseTests"?, "baseIncomplete"?, "leftovers"?}: each command
    of the first pass as {"name", "exit", "seconds", "timedOut"?,
    "output"?} (output only for the one that failed; a failing set-up
    command is named setup:<name>, a replaced work folder CHECK_NAME), and
    "failed" {"name", "exit", "output"} of the first failure, else None.
    "baseIncomplete" says why a second pass recorded as `fail` did not
    finish; "leftovers" lists what earlier passes left that could not be
    removed.

    In the first pass, a factory_git.GitError from the checkout is
    core.BacklogError (a failed attempt) with its clean text, and
    factory_exec.TimedOut is the stage's timeout. In the second pass any
    Exception, and any failure but a command's own non-zero exit, records
    baseTests `fail` with a reason. What the engine's callbacks raise (a
    stop, an interruption, a SIGTERM) are BaseExceptions: they pass in both,
    and end the running command. A stop is seen even when the heartbeat
    raised an OSError before reaching it (a full disk when the state is
    saved) and the second pass swallowed that: the engine's judge reads the
    stop switch itself (factory._judge_code), and an interruption is noted
    in the run record before that save."""
    record = item["factory"]["build"]
    first = _pass(item, cfg, ctx, "pass 1: the build's head")
    result = {"head": record["head"], "passed": first.failed is None,
              "sandbox": "on" if store.sandboxed(cfg) else "off", "commands": first.commands,
              "failed": first.failed}
    leftovers = list(first.leftovers)
    changed = record.get("testsChanged") or []
    if first.failed is None and changed:
        seen = []                       # the second pass's leftovers, kept if it raises
        try:
            second = _pass(item, cfg, ctx, "pass 2: the changed tests as they were at the base",
                           restore=(record["base"], list(changed)), found=seen)
        except Exception as e:          # a stop, an interruption, a SIGTERM: BaseException
            leftovers += seen
            result["baseTests"] = "fail"
            if isinstance(e, fexec.TimedOut):
                why = "the stage's time ran out"
            else:
                why = fgit.clean(f"{type(e).__name__}: {e}", NOTE_MAX)
            result["baseIncomplete"] = why
        else:
            leftovers += second.leftovers
            result["baseTests"] = "pass" if second.failed is None else "fail"
            why = _incomplete(second)
            if why is not None:
                result["baseIncomplete"] = fgit.clean(why, NOTE_MAX)
    lines = leftover_lines(leftovers)
    if lines:
        result["leftovers"] = lines
    return result


# ------------------------------------------------------------ validate ----

def _is_whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_note(value) -> bool:
    return isinstance(value, str) and 0 < len(value) <= NOTE_MAX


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
    row's build head, `passed` true exactly when nothing failed, baseTests
    only after a pass, and baseIncomplete only with baseTests `fail`."""
    if not isinstance(result, dict):
        return ["the result must be an object"]
    keys = set(result)
    if not (set(RESULT_KEYS) <= keys <= set(RESULT_KEYS) | set(RESULT_OPTIONAL)):
        return ["the result must have exactly " + ", ".join(RESULT_KEYS)
                + ", and may have " + ", ".join(RESULT_OPTIONAL)]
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
    if "baseIncomplete" in result:
        if not _is_note(result["baseIncomplete"]):
            problems.append(f"baseIncomplete: must be a string of 1 to {NOTE_MAX} characters")
        elif result.get("baseTests") != "fail":
            problems.append("baseIncomplete: only with baseTests fail")
    if "leftovers" in result:
        found = result["leftovers"]
        if not (isinstance(found, list) and 0 < len(found) <= LEFTOVERS_MAX
                and all(_is_note(line) for line in found)):
            problems.append(f"leftovers: must be a list of 1 to {LEFTOVERS_MAX} strings of at "
                            f"most {NOTE_MAX} characters")
    return problems


# ---------------------------------------------------------------- next ----

def _how(result) -> str:
    """How the failed command ended, for the evidence."""
    if result["failed"]["name"] == CHECK_NAME:
        return "a work folder was replaced"
    last = result["commands"][-1] if result["commands"] else {}
    if last.get("timedOut"):
        return "timed out"
    code = result["failed"]["exit"]
    return f"exit {code}" if code is not None else "ended without an exit code"


def verify_next(item, result, ctx) -> dict:
    """The answer for a result that passed verify_validate. Runs inside
    core.write_lock: no git, no slow work, no file read. The verify record
    is the result less "failed", "baseIncomplete" and "leftovers", with
    when and the run. A second pass that did not finish adds a
    verify-base-incomplete event, and leftovers a verify-leftover event,
    both after `verified`."""
    now, cfg, run = ctx["now"], ctx["cfg"], ctx["run"]
    record = {"at": store.iso(now), "run": run}
    record.update({key: result[key] for key in ("head", "passed", "sandbox", "commands")})
    if "baseTests" in result:
        record["baseTests"] = result["baseTests"]
    said = {"run": run, "passed": result["passed"], "baseTests": result.get("baseTests")}
    if not result["passed"]:            # which command: the weekly note counts by it
        said["failed"] = store.one_line(result["failed"]["name"], core.CHECK_NAME_MAX)
    found = [["verified", said]]
    if "baseIncomplete" in result:
        found.append(["verify-base-incomplete", {"run": run, "reason": result["baseIncomplete"]}])
    if "leftovers" in result:
        found.append(["verify-leftover", {"run": run, "left": list(result["leftovers"])}])
    if result["passed"]:
        return {"stage": "review", "factory": {"verify": record}, "events": found}
    failed = result["failed"]
    output = failed.get("output") or ""
    evidence = (f"{failed['name']} failed ({_how(result)}):\n{output}" if output.strip()
                else f"{failed['name']} failed ({_how(result)}), with no output")
    if result["sandbox"] == "on" and (failed["name"].startswith(SETUP_PREFIX)
                                      or failed["exit"] in NOT_RUN_EXITS):
        evidence += "\n" + ws.HOME_CLOSED_NOTE
    answer = build.back(item, cfg, "verify", evidence, now)
    answer["factory"] = dict(answer.get("factory") or {}, verify=record)
    answer["events"] = found + list(answer.get("events") or [])
    return answer


stages.STAGES["verify"] = {
    "context": True,
    "prepare": verify_prepare,
    "run": verify_run,
    "limit": verify_limit,
    "validate": verify_validate,
    "next": verify_next,
}
