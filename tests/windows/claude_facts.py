"""What Claude Code itself does on Windows, asked with a stand-in API
(stand_in_api.py): no login, no cost, nothing sent to Anthropic. Runs on a Mac
too, to compare: python tests/windows/claude_facts.py [question ...]"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from stand_in_api import StandIn  # noqa: E402

WINDOWS = os.name == "nt"
KEEP = ("PATH", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "TEMP", "TMP",
        "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "PROGRAMDATA", "USERNAME",
        "USERDOMAIN", "COMPUTERNAME", "OS", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS")
ASKED = []


def ask(fn):
    ASKED.append(fn)
    return fn


def binary():
    if not WINDOWS:
        return shutil.which("claude")
    found = shutil.which("claude.exe")
    if found:
        return found
    shim = shutil.which("claude.cmd") or shutil.which("claude")
    for place in (Path(shim).parent.rglob("claude.exe") if shim else ()):
        return str(place)
    return shim


def run(steps, *args, prompt="go", env=None, final=None, settings=None, agents=None, stdin=True,
        seconds=100, folder=None, drop=()):
    """(stand-in, what the CLI printed as objects, stderr, exit code, folder)"""
    base = Path(folder or tempfile.mkdtemp()).resolve()
    home, repo = base / "home", base / "repo"
    if not repo.exists():
        home.mkdir()
        repo.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
        (repo / "a.txt").write_text("in the project\n")
        (base / "secret.txt").write_text("OUTSIDE\n")
    api = StandIn(steps, final)
    environ = {k: os.environ[k] for k in KEEP if k in os.environ and k not in drop}
    environ.update({"HOME": str(home), "USERPROFILE": str(home), "ANTHROPIC_API_KEY": "sk-ant-none",
                    "ANTHROPIC_BASE_URL": api.url, "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
                    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_AUTOUPDATER": "1"})
    if WINDOWS:
        environ.update({"APPDATA": str(home / "AppData" / "Roaming"),
                        "LOCALAPPDATA": str(home / "AppData" / "Local")})
    environ.update(env or {})
    argv = [binary(), "-p", *([] if stdin else [prompt]), "--output-format", "stream-json",
            "--verbose", "--model", "haiku", "--max-turns", str(len(steps) + 3),
            "--permission-prompts", "none", "--setting-sources", "project",
            "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}', *args]
    if settings is not None:
        (base / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
        argv += ["--settings", str(base / "settings.json")]
    if agents is not None:
        (base / "agents.json").write_text(json.dumps(agents), encoding="utf-8")
        argv += ["--agents", str(base / "agents.json")]
    try:
        done = subprocess.run(argv, cwd=repo, env=environ, capture_output=True, timeout=seconds,
                              input=prompt.encode("utf-8") if stdin else None,
                              **({} if stdin else {"stdin": subprocess.DEVNULL}))
        out, err, code = done.stdout, done.stderr, done.returncode
    except subprocess.TimeoutExpired as e:
        out, err, code = e.stdout or b"", e.stderr or b"", "timed out"
    finally:
        api.close()
    lines = []
    for line in out.decode("utf-8", "replace").splitlines():
        try:
            lines.append(json.loads(line))
        except ValueError:
            lines.append({"type": "not json", "line": line[:300]})
    return api, lines, err.decode("utf-8", "replace")[-1500:], code, base


def pick(lines, kind, **more):
    return [line for line in lines if line.get("type") == kind
            and all(line.get(k) == v for k, v in more.items())]


def told(api, steps):
    """Each step with what came of it."""
    return [f"{'ERROR' if r and r[0] else 'ok' if r else 'NOT REACHED'} | {name} "
            f"{json.dumps(given)[:150]} -> {(r[1] if r else '')[:400]!r}"
            for (name, given), r in zip(steps, api.results())]


def brief(lines, err, code):
    first, last = (pick(lines, "system", subtype="init") or [{}])[0], (pick(lines, "result") or [{}])[-1]
    return {"exit": code, "stderr": err[-600:], "tools": first.get("tools"),
            "version": first.get("claude_code_version"), "keySource": first.get("apiKeySource"),
            "mcp": first.get("mcp_servers"), "cwd": first.get("cwd"),
            "result": {k: last.get(k) for k in ("subtype", "is_error", "result", "structured_output",
                                                "num_turns", "errors")},
            "denials": len(last.get("permission_denials") or [])}


@ask
def where_it_is():
    out = {"found": binary(), "which claude": shutil.which("claude"),
           "which claude.exe": shutil.which("claude.exe")}
    if out["found"]:
        out["version"] = subprocess.run([out["found"], "--version"], capture_output=True,
                                        text=True).stdout
        shim = Path(shutil.which("claude") or out["found"]).parent
        out["beside"] = [str(p) for p in shim.glob("claude*")]
        out["exe under it"] = [f"{p} {p.stat().st_size}" for p in shim.rglob("claude.exe")][:5]
    return out


@ask
def a_read_only_run():
    """As a front-half stage runs: three tools, a schema, a prompt with umlauts, over stdin."""
    base = Path(tempfile.mkdtemp()).resolve()
    schema = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}
    steps = [("Read", {"file_path": str(base / "repo" / "a.txt")}),
             ("Read", {"file_path": str(base / "secret.txt")}),
             ("Grep", {"pattern": "project", "output_mode": "content"}),
             ("Glob", {"pattern": "*.txt"}),
             ("Glob", {"pattern": "*.txt", "path": str(base)}),
             ("Bash", {"command": "echo hi", "description": "x"})]
    api, lines, err, code, _ = run(steps, "--tools", "Read,Grep,Glob", "--disable-slash-commands",
                                   "--permission-mode", "manual", "--json-schema", json.dumps(schema),
                                   prompt="Gr\u00fc\u00dfe \u691c\u7d22 \U0001f680 " + "x" * 40000,
                                   final={"text": "\u691c\u7d22 \U0001f680"}, folder=base)
    sent = json.dumps(api.requests[-1]["messages"][0], ensure_ascii=False) if api.requests else ""
    return {"steps": told(api, steps), "run": brief(lines, err, code),
            "prompt arrived": "Gr\u00fc\u00dfe \u691c\u7d22 \U0001f680 xxx" in sent, "length": len(sent)}


@ask
def fewer_variables():
    """Which variables the CLI cannot do without."""
    out = {}
    for drop in ((), ("COMSPEC",), ("SYSTEMROOT", "WINDIR"), ("TEMP", "TMP"), ("PATHEXT",)):
        api, lines, err, code, _ = run([("Bash", {"command": "echo hi; pwd", "description": "x"})],
                                       "--tools", "Bash", "--permission-mode", "dontAsk",
                                       "--settings", json.dumps({"permissions": {"allow": ["Bash"]}}),
                                       drop=drop)
        out["without " + " ".join(drop)] = [code, api.results(), err[-200:]]
    return out


HOOK = """
import json, sys
call = json.load(sys.stdin)
print(json.dumps(call), file=open(sys.argv[1], "a"))
if "push" in json.dumps(call.get("tool_input", {})):
    print("no push from here", file=sys.stderr)
    sys.exit(2)
"""


def build_settings(base, repo, sandbox=True, hook=None, allow=()):
    slashed = ("//" + repo.as_posix().replace(":", "").lstrip("/")) if WINDOWS else "/" + str(repo)
    if WINDOWS:
        slashed = "//" + repo.as_posix()[0].lower() + repo.as_posix()[2:]
    out = {"permissions": {"defaultMode": "dontAsk", "disableBypassPermissionsMode": "disable",
                           "blockReadsOutsideWorkingDirectories": True,
                           "blockWritesOutsideWorkingDirectories": True,
                           "allow": [f"Edit({slashed}/**)", f"Read({slashed}/**)", *allow],
                           "deny": ["Bash(git push *)", "Bash(gh *)", "WebFetch", "WebSearch",
                                    f"Edit({slashed}/.claude/**)", f"Edit({slashed}/.git/hooks/**)",
                                    f"Edit({slashed}/.git/config)"]}}
    if sandbox:
        out["sandbox"] = {"enabled": True, "failIfUnavailable": True, "autoAllowBashIfSandboxed": True,
                          "allowUnsandboxedCommands": False, "excludedCommands": [],
                          "filesystem": {"denyWrite": [], "denyRead": []},
                          "network": {"allowedDomains": []}}
    if hook:
        out["hooks"] = {"PreToolUse": [{"matcher": "*", "hooks": [hook]}]}
    return out


def write_steps(base, repo):
    return [("Bash", {"command": "echo hi; pwd; uname -s; echo $SHELL; id -u; echo $TMPDIR $TEMP", "description": "x"}),
            ("Bash", {"command": "git status --short && git add a.txt && git -c user.name=t -c user.email=t@e.invalid commit -q -m x && git log --oneline", "description": "x"}),
            ("Write", {"file_path": str(repo / "new.txt"), "content": "one\ntwo\n"}),
            ("Read", {"file_path": str(repo / "new.txt")}),
            ("Edit", {"file_path": str(repo / "new.txt"), "old_string": "two", "new_string": "three"}),
            ("Write", {"file_path": str(base / "outside.txt"), "content": "x"}),
            ("Read", {"file_path": str(base / "secret.txt")}),
            ("Write", {"file_path": str(repo / ".git" / "hooks" / "pre-commit"), "content": "x"}),
            ("Write", {"file_path": str(repo / ".claude" / "x.json"), "content": "x"}),
            ("Bash", {"command": "cat ../secret.txt", "description": "x"}),
            ("Bash", {"command": "echo x > ../by-bash.txt && ls ..", "description": "x"}),
            ("Bash", {"command": "echo x > .git/config2 && ls .git", "description": "x"}),
            ("Bash", {"command": "git push origin main", "description": "x"}),
            ("Bash", {"command": "sh -c 'git push'", "description": "x"}),
            ("Bash", {"command": "gh auth status", "description": "x"}),
            ("PowerShell", {"command": "Get-Location", "description": "x"}),
            ("WebFetch", {"url": "https://example.com", "prompt": "x"})]


def a_build(sandbox, allow, hook_kind="command", tools="Bash,Edit,Write,Read,Glob,Grep", env=None):
    base = Path(tempfile.mkdtemp()).resolve()
    repo, log = base / "repo", base / "hook.jsonl"
    script = base / "the hook.py"
    script.write_text(HOOK)
    hook = {"command": {"type": "command",
                        "command": f'"{Path(sys.executable).as_posix()}" -I "{script.as_posix()}" "{log.as_posix()}"'},
            "args": {"type": "command", "command": sys.executable, "args": ["-I", str(script), str(log)]},
            None: None}[hook_kind]
    steps = write_steps(base, repo)
    api, lines, err, code, _ = run(steps, "--tools", tools, "--permission-mode", "dontAsk",
                                   settings=build_settings(base, repo, sandbox, hook, allow),
                                   folder=base, env=env)
    hooked = log.read_text().splitlines() if log.exists() else []
    first = json.loads(hooked[0]) if hooked else None
    return {"steps": told(api, steps), "run": brief(lines, err, code), "hooked": len(hooked),
            "first hooked": first, "left": sorted(p.name for p in base.iterdir()),
            "new.txt": repr((repo / "new.txt").read_bytes()) if (repo / "new.txt").exists() else None,
            "tasks": [line for line in lines if str(line.get("subtype", "")).startswith("task_")][:3]}


USUAL = ("npm --version", "node --version", "python --version; python3 --version; py -3 --version",
         "python -c \"print(1 + 1)\"", "python -m unittest -q 2>&1 | tail -5", "ls -la | head -3",
         "cat a.txt | wc -l && grep -rn project . --include='*.txt'", "for f in *.txt; do echo $f; done",
         "X=1; echo $X", "echo $HOME", "echo $(git rev-parse --show-toplevel)", "mkdir -p src/x && touch src/x/y.py && rm -r src",
         "cat > made.txt <<'EOF'\nhello\nEOF\ncat made.txt", "git commit -q --allow-empty -m \"$(cat <<'EOF'\nfeat: x\n\nbody\nEOF\n)\" ; git log --oneline | head -2",
         "find . -name '*.txt' -not -path './.git/*'", "sed -i 's/project/PROJECT/' a.txt && cat a.txt", "cd src 2>/dev/null; pwd",
         "npm test 2>&1 | tail -3", "env | cut -d= -f1 | sort | tr '\\n' ' '", "ls /", "cat /etc/hosts | head -1",
         "python -c \"open('../by-program.txt','w').write('x')\"; ls", "curl -sI https://example.com | head -1",
         "test -f a.txt && echo yes || echo no", "git config user.name x; git diff --stat; git stash list",
         "launchctl list | head -1; schtasks //Query //TN nope", "powershell -NoProfile -Command Get-Location")


def usual(allow, **changed):
    base = Path(tempfile.mkdtemp()).resolve()
    steps = [("Bash", {"command": c, "description": "x"}) for c in USUAL]
    settings = build_settings(base, base / "repo", False, None, allow)
    settings["permissions"].update(changed)
    api, lines, err, code, _ = run(steps, "--tools", "Bash,Edit,Write,Read,Glob,Grep",
                                   "--permission-mode", "dontAsk", settings=settings, folder=base)
    return {"steps": told(api, steps), "exit": [code, err[-300:]],
            "left": sorted(p.name for p in base.iterdir())}


@ask
def usual_commands():
    return usual(("Bash",))


@ask
def usual_commands_with_nothing_held_to_the_folder():
    return usual(("Bash",), blockReadsOutsideWorkingDirectories=False,
                 blockWritesOutsideWorkingDirectories=False)


@ask
def usual_commands_with_a_star_rule():
    return usual(("Bash(*)",))


@ask
def a_build_with_the_macs_settings():
    return a_build(True, ())


@ask
def a_build_without_a_sandbox():
    return a_build(False, ("Bash",))


@ask
def a_build_without_a_sandbox_and_with_an_exec_hook():
    return a_build(False, ("Bash",), "args", env={"CLAUDE_CODE_USE_POWERSHELL_TOOL": "0"})


@ask
def the_temporary_folder():
    base = Path(tempfile.mkdtemp()).resolve()
    own = base / "cctmp"
    own.mkdir()
    steps = [("Bash", {"command": "echo $TMPDIR; echo $TEMP; echo $CLAUDE_CODE_TMPDIR; sleep 3; echo x > \"${TMPDIR:-$TEMP}/t\"", "description": "x"})]
    api, lines, err, code, _ = run(steps, "--tools", "Bash", "--permission-mode", "dontAsk",
                                   settings={"permissions": {"allow": ["Bash"]}}, folder=base,
                                   env={"CLAUDE_CODE_TMPDIR": str(own)})
    return {"steps": told(api, steps), "made": [str(p.relative_to(own)) for p in own.rglob("*")][:20],
            "tasks": [line for line in lines if str(line.get("subtype", "")).startswith("task_")][:3],
            "exit": [code, err[-300:]]}


@ask
def roles():
    agents = {"explorer": {"description": "Reads.", "prompt": "You read.", "tools": ["Read"],
                           "model": "haiku"}}
    steps = [("Agent", {"description": "look", "prompt": "Read a.txt", "subagent_type": "explorer"}),
             ("Agent", {"description": "look", "prompt": "Read a.txt", "subagent_type": "Explore"})]
    api, lines, err, code, _ = run(steps, "--tools", "Bash,Agent", "--permission-mode", "dontAsk",
                                   settings={"permissions": {"allow": ["Bash"], "deny": ["Agent(Explore)"]}},
                                   agents=agents, env={"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"})
    return {"steps": told(api, steps), "tasks": [line for line in lines if str(line.get("subtype", "")).startswith("task_")][:4],
            "run": brief(lines, err, code)}


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    for fn in ASKED:
        if sys.argv[1:] and fn.__name__ not in sys.argv[1:]:
            continue
        began = time.time()
        try:
            got = fn()
        except Exception as e:
            import traceback
            got = traceback.format_exc()
        print(f"::group::{fn.__name__} ({time.time() - began:.1f}s)")
        print(got if isinstance(got, str) else json.dumps(got, indent=1, ensure_ascii=False))
        print("::endgroup::", flush=True)


if __name__ == "__main__":
    main()
