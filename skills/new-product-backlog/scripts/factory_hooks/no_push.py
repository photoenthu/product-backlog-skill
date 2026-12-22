# skills/new-product-backlog/scripts/factory_hooks/no_push.py
"""The build run's PreToolUse hook. Claude Code runs it before every tool
call of a build, outside the run's sandbox, as `python3 -I no_push.py`, and
gives it the call as JSON on stdin.

A Bash call whose command matches one of PUSH_PATTERNS is refused (exit 2,
the reason on stderr): a build never pushes, never runs gh and never changes
a remote. Input it cannot read is refused too. Everything else passes
(exit 0).

Self-contained on purpose: it imports nothing from the plugin and takes no
path or setting from the process it runs in, so nothing the run controls
can change what it runs.
A test keeps PUSH_PATTERNS equal to factory_build.PUSH_PATTERNS. The
patterns err toward refusing: a git line that holds the word push (a log
search, a commit message) is refused as well.
"""
import json
import re
import sys

PUSH_PATTERNS = (
    r"\bgit\b[^|;&\n]*\bpush\b",
    r"(^|[\s;&|(])gh\s",
    r"\bgit\b[^|;&\n]*\bremote\s+(add|set-url|rename|remove|rm)\b",
    r"\bgit\b[^|;&\n]*\bconfig\b[^|;&\n]*\bremote\.",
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
