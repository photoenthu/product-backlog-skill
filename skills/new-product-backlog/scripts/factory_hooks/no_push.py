# skills/new-product-backlog/scripts/factory_hooks/no_push.py
"""The build run's PreToolUse hook. Claude Code runs it before every tool
call of a build, outside the run's sandbox, as `python3 -I no_push.py`, and
gives it the call as JSON on stdin.

A Bash call whose command matches one of PUSH_PATTERNS is refused (exit 2,
the reason on stderr): a build never pushes, never runs gh and never changes
a remote. gh is refused as a word wherever a command could run it (after
white space, a separator, a quote or a path; before white space, a
separator, a redirect or the end), so a mention such as `echo gh` is
refused as well. So is one that names launchctl as a word (LAUNCHCTL_PATTERNS):
defence in depth only, since a program the build writes can still speak to
launchd itself. Input it cannot read is refused too. Everything else passes
(exit 0).

The patterns name git's subcommand after git's own options, so
`git -C . push` and `git subtree push` are refused and `git log --grep push`
or `git stash push` passes. An alias, a remote or an included configuration
file set on the command line (`-c alias.`, `-c remote.`, `-c include.`,
`-c includeIf.`, in any case) or through GIT_CONFIG_* is refused too, but not
one in a configuration file named by GIT_CONFIG_GLOBAL, HOME or
XDG_CONFIG_HOME, which the hook cannot see. A line
that only mentions a push as git's subcommand is refused as well (a commit
message, `grep -rn "git push" docs/`): accepted. They are linear in
practice (see factory_build). Quoting gets round them (`git "push"`, a path
in quotes after -C): this hook is a first refusal with a clear message, not
the barrier. What stops a push is the sandbox's network list, which the
operator sets (stages.build.network: a git host there is reachable), and for
a plain `git push` the copy having no remote and the deny rule
Bash(git push *).

Self-contained on purpose: it imports nothing from the plugin and takes no
path or setting from the process it runs in, so nothing the run controls
can change what it runs.
A call of the sub-agent tool (Agent, or Task) is refused unless it names one of
the build's four roles (ROLES), names no model and does not ask for the
background: a full build's sub-agents run on its own model, in the foreground.
A parameter outside AGENT_KEYS is refused too: the measured calls carried only
those keys (2026-12-23), and a newer CLI's others (isolation, effort) must fail closed.
A direct build has no such tool. A sub-agent's own tool calls come here too,
with agent_id and agent_type, and are judged as any call.

A test keeps PUSH_PATTERNS and LAUNCHCTL_PATTERNS equal to factory_build's, and
ROLES equal to core.BUILD_ROLES.
"""
import json
import re
import sys

# The same pieces as factory_build's, which explains them.
_ARG = r"(?!git\s)[^\s-]\S*"
_GIT_OPTIONS = (r"(?:\s+(?:-[Cc]\s+" + _ARG
                + r"|--(?:git-dir|work-tree|namespace|super-prefix|config-env|attr-source)\s+"
                + _ARG + r"|-[-\w]+(?:=\S*)?)){0,12}")
_PUSH = (r"(?:push|send-pack|http-push)\b|subtree(?:\s+\S+){0,6}?\s+push\b")
_REMOTE = r"remote(?:\s+-[-\w]+){0,4}\s+(?:add|set-url|rename|remove|rm)\b"
_CONFIG = (r"config(?:\s+(?:set|unset|get|list|edit|rename-section|remove-section)\b)?"
           r"(?:\s+(?:-f|--file|--blob|--type|--default|--comment|--value)\s+" + _ARG
           + r"|\s+-[-\w]+(?:=\S*)?){0,12}\s+[\"']?(?i:remote)\.")
_SET_CONFIG = (r"(?:-c\s*|--config-env(?:=|\s+))[\"']?"
               r"(?i:remote|alias|include|includeif)\.")
PUSH_PATTERNS = (
    r"\bgit(?:-(?:" + _PUSH + r")|(?:[\"'](?=\s)|\b)" + _GIT_OPTIONS + r"\s+(?:"
    + "|".join((_PUSH, _REMOTE, _CONFIG, _SET_CONFIG)) + "))",
    r"(?<![^\s;&|(`'\"/])gh(?=[\s`);|&<>]|[\"']\s|$)",
    r"\bGIT_CONFIG_(?:COUNT|PARAMETERS|KEY_\d+)\b",
)
# launchctl as a word of its own, wherever it stands: plain, by its path
# (/bin/launchctl), quoted inside sh -c '...', after $( or a backquote. Not
# part of a longer name (launchctl.plist, my_launchctl). Kit step 46 measured
# `launchctl disable` working from a build's Bash; the deny rule
# Bash(launchctl *) sees only the plain form.
LAUNCHCTL_PATTERNS = (r"(?<![\w.-])launchctl(?![\w.-])",)
REFUSED = ("The factory pushes and opens the pull request. A build never pushes, never "
           "runs gh and never changes a remote.")
REFUSED_LAUNCHCTL = "A build never runs launchctl: the jobs of this account are the operator's."
# On Windows a program may be named with its ending and in any case, and the
# account's jobs are Task Scheduler's.
EXE = re.compile(r"(?i)(?<![\w.-])(git|gh|schtasks)(?:\.exe)?(?![\w-])")
SCHTASKS = re.compile(r"(?<![\w.-])schtasks(?![\w.-])")
REFUSED_SCHTASKS = "A build never touches scheduled tasks: the tasks of this account are the operator's."
UNREADABLE = "the factory's hook could not read the call"

# A full build's sub-agents (measured 2026-12-23, Claude Code 2.1.327): the
# call's tool_use names the tool Agent, the init line names it Task. A call
# may name any type and any model, and both are obeyed, so both are refused
# here. A test keeps ROLES equal to core.BUILD_ROLES.
AGENT_TOOLS = ("Agent", "Task")
ROLES = ("explorer", "architect", "implementer", "reviewer")
REFUSED_AGENT_TYPE = ("A build starts only its four roles: explorer, architect, implementer, "
                      "reviewer.")
REFUSED_AGENT_MODEL = ("A build's sub-agents run on the build's own model: start the agent "
                       "without a model.")
REFUSED_AGENT_BACKGROUND = ("A build's sub-agents run in the foreground: start the agent "
                            "without run_in_background.")


REFUSED_AGENT_UNKNOWN = ("A sub-agent call carries only subagent_type, description and prompt: "
                         "remove every other parameter.")
# Under CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1 (a full build sets it) the CLI
# drops run_in_background before this hook sees the call and the agent runs in
# the foreground (measured 2026-12-23, 2.1.327); the background rule below holds
# a run without that switch, and the switch is what holds a build with it.
# The keys every measured Agent call carried (2026-12-23, Claude Code 2.1.327).
AGENT_KEYS = ("description", "prompt", "subagent_type", "model", "run_in_background")


def agent_refusal(given):
    """Why a sub-agent call with the input `given` (an object) is refused,
    or None. The type first: a call with none would start general-purpose."""
    kind = given.get("subagent_type")
    if not (isinstance(kind, str) and kind in ROLES):
        return REFUSED_AGENT_TYPE
    if any(key not in AGENT_KEYS for key in given):
        return REFUSED_AGENT_UNKNOWN
    if given.get("model") is not None:
        return REFUSED_AGENT_MODEL
    back = given.get("run_in_background")
    if not (back is None or back is False):
        return REFUSED_AGENT_BACKGROUND
    return None


def main() -> int:
    try:
        call = json.loads(sys.stdin.buffer.read())      # bytes: Windows would read them as cp1252
    except (ValueError, UnicodeDecodeError, RecursionError):
        call = None
    if not (isinstance(call, dict) and isinstance(call.get("tool_name"), str)):
        print(UNREADABLE, file=sys.stderr)
        return 2
    if call["tool_name"] in AGENT_TOOLS:
        given = call.get("tool_input")
        if not isinstance(given, dict):
            print(UNREADABLE, file=sys.stderr)
            return 2
        refusal = agent_refusal(given)
        if refusal is not None:
            print(refusal, file=sys.stderr)
            return 2
        return 0
    if call["tool_name"] != "Bash":
        return 0
    given = call.get("tool_input")
    command = given.get("command") if isinstance(given, dict) else None
    if not isinstance(command, str):
        print(UNREADABLE, file=sys.stderr)
        return 2
    if sys.platform == "win32":
        command = EXE.sub(lambda found: found.group(1).lower(), command)
        if SCHTASKS.search(command):
            print(REFUSED_SCHTASKS, file=sys.stderr)
            return 2
    if any(re.search(pattern, command) for pattern in PUSH_PATTERNS):
        print(REFUSED, file=sys.stderr)
        return 2
    if any(re.search(pattern, command) for pattern in LAUNCHCTL_PATTERNS):
        print(REFUSED_LAUNCHCTL, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
