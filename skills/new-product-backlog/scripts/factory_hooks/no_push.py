# skills/new-product-backlog/scripts/factory_hooks/no_push.py
"""The build run's PreToolUse hook. Claude Code runs it before every tool
call of a build, outside the run's sandbox, as `python3 -I no_push.py`, and
gives it the call as JSON on stdin.

A Bash call whose command matches one of PUSH_PATTERNS is refused (exit 2,
the reason on stderr): a build never pushes, never runs gh and never changes
a remote. Input it cannot read is refused too. Everything else passes
(exit 0).

The patterns name git's subcommand after git's own options, so
`git -C . push` is refused and `git log --grep push` or `git stash push`
passes; a commit message that holds the words "git push" is refused. They
are linear in practice (see factory_build). Quoting gets round them
(`git "push"`, a path in quotes after -C): this hook is a first refusal with
a clear message, not the barrier. What stops a push is that the clone has
no remote, the settings' deny rules (Bash(git push *), Bash(gh *)) and the
sandbox's network list.

Self-contained on purpose: it imports nothing from the plugin and takes no
path or setting from the process it runs in, so nothing the run controls
can change what it runs.
A test keeps PUSH_PATTERNS equal to factory_build.PUSH_PATTERNS.
"""
import json
import re
import sys

# The same pieces as factory_build's, which explains them.
_ARG = r"(?!git\s)[^\s-]\S*"
_GIT_OPTIONS = (r"(?:\s+(?:-[Cc]\s+" + _ARG
                + r"|--(?:git-dir|work-tree|namespace|super-prefix|config-env|attr-source)\s+"
                + _ARG + r"|-[-\w]+(?:=\S*)?)){0,12}")
_PUSH = r"(?:push|send-pack|http-push)\b"
_REMOTE = r"remote(?:\s+-[-\w]+){0,4}\s+(?:add|set-url|rename|remove|rm)\b"
_CONFIG = (r"config(?:\s+(?:set|unset|get|list|edit|rename-section|remove-section)\b)?"
           r"(?:\s+(?:-f|--file|--blob|--type|--default|--comment|--value)\s+" + _ARG
           + r"|\s+-[-\w]+(?:=\S*)?){0,12}\s+[\"']?remote\.")
_SET_REMOTE = r"(?:-c\s*|--config-env(?:=|\s+))[\"']?remote\."
PUSH_PATTERNS = (
    r"\bgit(?:-" + _PUSH + r"|\b" + _GIT_OPTIONS + r"\s+(?:"
    + "|".join((_PUSH, _REMOTE, _CONFIG, _SET_REMOTE)) + "))",
    r"(^|[\s;&|(])gh\s",
)
REFUSED = ("The factory pushes and opens the pull request. A build never pushes, never "
           "runs gh and never changes a remote.")
UNREADABLE = "the factory's hook could not read the call"


def main() -> int:
    try:
        call = json.loads(sys.stdin.read())
    except (ValueError, UnicodeDecodeError, RecursionError):
        call = None
    if not (isinstance(call, dict) and isinstance(call.get("tool_name"), str)):
        print(UNREADABLE, file=sys.stderr)
        return 2
    if call["tool_name"] != "Bash":
        return 0
    given = call.get("tool_input")
    command = given.get("command") if isinstance(given, dict) else None
    if not isinstance(command, str):
        print(UNREADABLE, file=sys.stderr)
        return 2
    if any(re.search(pattern, command) for pattern in PUSH_PATTERNS):
        print(REFUSED, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
