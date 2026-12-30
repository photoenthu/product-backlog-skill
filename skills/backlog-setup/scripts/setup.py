#!/usr/bin/env python3
"""backlog-setup: inspect, install, record, goals and factory for a project's backlog tooling.

  setup.py inspect <root>                      what is there (JSON, writes nothing)
  setup.py install <root> [--skill NAME]...    copy missing/outdated skills, profile, store, folders
  setup.py record  <root> --skill NAME [--expect HASH]   record a skill copy as it stands (after a review)
  setup.py goals   <root> [--replace | --decline]       write outcome-goals.md from stdin, or record "none given"
  setup.py factory <root> --decline | --undecline       record that the operator wants no factory here, or forget it

Pure stdlib. It finds the repo it belongs to from its own location, so it runs the
same from the plugin cache, a clone, or a working tree. SKILL.md beside this folder
says how the skill drives it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
TEMPLATE_ROOT = REPO / "templates" / "backlog-helpers" / ".claude"
TEMPLATE_SKILLS = TEMPLATE_ROOT / "skills"
TEMPLATE_PROFILE = TEMPLATE_ROOT / "backlog-helpers.yml"
CLI = REPO / "skills" / "new-product-backlog" / "scripts" / "backlog.py"

sys.path.insert(0, str(CLI.parent))
import compat  # noqa: E402  (what differs on Windows)
import core  # noqa: E402
import factory_store  # noqa: E402  (owns the factory's config and its paths)
import prioritize  # noqa: E402  (owns the goals file's path and format)

SKILLS_REL = ".claude/skills"
PROFILE_REL = ".claude/backlog-helpers.yml"
RECORD_REL = ".claude/backlog-helpers.lock.json"
MARKDOWN_REL = "docs/backlog/product-backlog.md"
DEFAULT_STORE_REL = "docs/backlog/product-backlog.json"
DEFAULT_SPECS_REL = "docs/superpowers/specs"
DEFAULT_PLANS_REL = "docs/superpowers/plans"
CACHE_REL = ".claude/plugins/cache/product-backlog-skill/product-backlog"
CLONE_REL = ".claude/product-backlog-skill"
CLI_REL = "skills/new-product-backlog/scripts/backlog.py"
IGNORED = {"__pycache__", ".DS_Store"}


class SetupError(Exception):
    pass


def plugin_version() -> str:
    return json.loads((REPO / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]


def git_root(root) -> Path:
    r = subprocess.run(["git", "-C", str(root), "rev-parse", "--show-toplevel"],
                       capture_output=True, **compat.TEXT)
    if r.returncode != 0:
        raise SetupError(f"not a git repository: {root}")
    return Path(r.stdout.strip()).resolve()


# ------------------------------------------------------------------ files ----

def _files(base: Path) -> dict:
    """Every file under base, as {posix relative path: Path}, skipping caches."""
    out = {}
    if not base.is_dir():
        return out
    for p in sorted(base.rglob("*")):
        rel = p.relative_to(base)
        if any(part in IGNORED for part in rel.parts):
            continue
        if p.is_file():
            out[rel.as_posix()] = p
    return out


def _sha(p: Path) -> str:
    """A file's hash with its line endings read as "\n": git for Windows writes
    "\r\n" when it checks a file out, and that is no change to a skill."""
    return hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _hashes(base: Path, keys) -> dict:
    """Hashes of the files at `keys` under base; a missing file is left out."""
    out = {}
    for k in keys:
        p = base / k
        if p.is_file():
            out[k] = _sha(p)
    return out


def template_skill_names() -> list:
    return sorted(p.name for p in TEMPLATE_SKILLS.iterdir() if (p / "SKILL.md").is_file())


def template_hashes(name: str) -> dict:
    return {k: _sha(p) for k, p in _files(TEMPLATE_SKILLS / name).items()}


def tree_hash(hashes: dict) -> str:
    """One hash for a skill's whole template, for `record --expect`."""
    return hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()


# ----------------------------------------------------------------- record ----

def read_record(root: Path) -> dict:
    p = root / RECORD_REL
    if not p.exists():
        return {"schema": 1, "skills": {}}
    try:
        rec = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise SetupError(f"could not read {RECORD_REL}: {e}")
    rec.setdefault("schema", 1)
    rec.setdefault("skills", {})
    return rec


def write_record(root: Path, rec: dict) -> bool:
    """Write the record only if its text changes. Returns True if it wrote."""
    p = root / RECORD_REL
    text = json.dumps(rec, indent=2, sort_keys=True) + "\n"
    if p.exists() and p.read_text(encoding="utf-8") == text:
        return False
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    compat.write_text(tmp, text)
    compat.replace(tmp, p)
    return True


def record_entry(root: Path, name: str) -> dict:
    tpl = template_hashes(name)
    local = _hashes(root / SKILLS_REL / name, tpl)
    return {"how": "copied" if local == tpl else "reviewed", "version": plugin_version(),
            "local": local, "template": tpl}


# ----------------------------------------------------------------- states ----

def skill_state(root: Path, name: str, record: dict) -> dict:
    """Classify one skill copy. The cases and their order are the spec's table."""
    tpl = template_hashes(name)
    sdir = root / SKILLS_REL / name
    rec = record["skills"].get(name)
    e = {"name": name, "state": None, "reason": None, "editedSinceRecord": False,
         "recorded": False, "recordedVersion": rec.get("version") if rec else None,
         "templateHash": tree_hash(tpl),
         "localOnly": sorted(set(_files(sdir)) - set(tpl))}
    if not (sdir / "SKILL.md").is_file():
        e["state"] = "missing"
        e["localOnly"] = []
    elif _hashes(sdir, tpl) == tpl:
        e["state"] = "current"
        e["recorded"] = bool(rec) and rec.get("local") == tpl and rec.get("template") == tpl
    elif not rec:
        e["state"], e["reason"] = "review", "unrecorded"
    else:
        same_local = _hashes(sdir, rec["local"]) == rec["local"]
        same_tpl = rec["template"] == tpl
        if same_local and same_tpl:
            e["state"], e["recorded"] = "kept", True
        elif same_local and rec["local"] == rec["template"]:
            e["state"] = "outdated"
        elif same_local:
            e["state"], e["reason"] = "review", "template-changed"
        elif same_tpl:
            e["state"], e["editedSinceRecord"] = "kept", True
        else:
            e["state"], e["reason"] = "review", "edited-and-template-changed"
    return e


def _copy_skill(root: Path, name: str) -> None:
    """Copy the template's files over the local copy. Local-only files stay."""
    dst = root / SKILLS_REL / name
    for rel, src in _files(TEMPLATE_SKILLS / name).items():
        target = dst / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, target)
        shutil.copymode(src, target)


# ---------------------------------------------------------------- profile ----
# No YAML library in the stdlib: a line reader that knows only what set-up needs.

_TOP = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*):")
_KEY = re.compile(r"^\s+([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$")


def _scalar(raw: str):
    """A one-line YAML scalar's value; None for anything multi-line or nested."""
    raw = raw.strip()
    if raw.startswith('"'):
        m = re.match(r'"((?:[^"\\]|\\.)*)"', raw)
        return m.group(1).replace('\\"', '"').replace("\\\\", "\\") if m else None
    if raw.startswith("'"):
        m = re.match(r"'((?:[^']|'')*)'", raw)
        return m.group(1).replace("''", "'") if m else None
    if raw.startswith("#"):
        return ""
    value = re.split(r"\s+#", raw, maxsplit=1)[0].strip()
    if value in ("|", ">", "|-", ">-", "[]", "{}"):
        return None
    return value


def _walk(text: str):
    """Yield (block, key, raw value) for each indented key line, skipping comments."""
    block = None
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = _TOP.match(line)
        if m:
            block = m.group(1)
            continue
        k = _KEY.match(line)
        if k and block:
            yield block, k.group(1), k.group(2)


def top_blocks(text: str) -> list:
    return [m.group(1) for m in map(_TOP.match, text.splitlines()) if m]


def profile_scalar(text, block: str, key: str):
    if not text:
        return None
    for b, k, raw in _walk(text):
        if b == block and k == key:
            return _scalar(raw)
    return None


def todo_fields(text: str) -> list:
    return [f"{b}.{k}" for b, k, raw in _walk(text) if _scalar(raw) == "TODO"]


def comments_in_blocks(text: str) -> list:
    """Keys whose `|` or `>` block holds a line starting with `#`.

    YAML keeps such a line as part of the value, so a template example comment left
    indented under a key that now holds a block becomes part of the instructions."""
    found, block, key, indent = [], None, None, None
    for line in text.splitlines():
        width = len(line) - len(line.lstrip())
        if key is not None:
            if not line.strip() or width > indent:
                if line.lstrip().startswith("#") and f"{block}.{key}" not in found:
                    found.append(f"{block}.{key}")
                continue
            key = None
        m = _TOP.match(line)
        if m:
            block = m.group(1)
            continue
        k = _KEY.match(line)
        if k and block and re.match(r"[|>][-+0-9]*\s*(#.*)?$", k.group(2).strip()):
            key, indent = k.group(1), width
    return found


def read_profile(root: Path):
    p = root / PROFILE_REL
    return p.read_text(encoding="utf-8") if p.is_file() else None


# -------------------------------------------------------------- locations ----

def _rel(root: Path, p: Path) -> str:
    try:
        return p.relative_to(root).as_posix()
    except ValueError:
        return str(p)


def store_path(root: Path, profile) -> Path:
    return root / (profile_scalar(profile, "backlog", "path") or DEFAULT_STORE_REL)


def folder_paths(root: Path, profile) -> dict:
    return {"specs": root / (profile_scalar(profile, "artifacts", "specs_dir") or DEFAULT_SPECS_REL),
            "plans": root / (profile_scalar(profile, "artifacts", "plans_dir") or DEFAULT_PLANS_REL)}


def _home_form(p: Path) -> str:
    try:
        return "$HOME/" + p.relative_to(Path.home().resolve()).as_posix()
    except ValueError:
        return p.as_posix()             # with "/" on Windows too: Bash reads it


def _expanded(value: str) -> Path:
    """A path of the profile with ~ and variables filled in. Windows sets no
    HOME outside Git Bash, so $HOME is the account's home folder there."""
    if compat.WINDOWS and "HOME" not in os.environ:
        value = re.sub(r"\$HOME\b|\$\{HOME\}", lambda m: Path.home().as_posix(), value)
    return Path(os.path.expanduser(os.path.expandvars(value)))


def cli_info(profile) -> dict:
    value = profile_scalar(profile, "backlog", "cli_path") or ""
    in_cache = source_kind() == "plugin-cache"
    recommended = "" if in_cache else _home_form(CLI)
    if value:
        resolves = _expanded(value).is_file()
        action = "none" if resolves else "fix"
    elif in_cache or any((Path.home() / CACHE_REL).glob(f"*/{CLI_REL}")):
        action = "none"
    else:
        action = "write"
    # Judge the path the profile holds; before one is written, the one set-up would write.
    effective = value or ("" if action == "none" else recommended)
    documented = {f"{home}/{CLONE_REL}/{CLI_REL}" for home in ("$HOME", "${HOME}", "~")}
    return {"path": str(CLI), "profileValue": value, "action": action,
            "recommended": recommended,
            "machineSpecific": bool(effective) and effective not in documented}


def prerequisites() -> dict:
    try:
        data = json.loads((Path.home() / ".claude/plugins/installed_plugins.json").read_text(encoding="utf-8"))
        keys = list((data.get("plugins") or {}).keys())
    except (OSError, ValueError, AttributeError):
        keys = []

    def has(prefix):
        return any(k.startswith(prefix) for k in keys)

    out = {"productBacklogPlugin": has("product-backlog@"), "superpowers": has("superpowers@"),
           "frontendDesign": has("frontend-design@")}
    if compat.WINDOWS:              # the skills' commands are written for this Bash
        out["gitBash"] = compat.git_bash() is not None
    return out


def store_state(root: Path, store: Path) -> dict:
    out = {"path": _rel(root, store), "exists": store.is_file(), "valid": None, "error": ""}
    if out["exists"]:
        r = subprocess.run([sys.executable, str(CLI), "validate", str(store)],
                           capture_output=True, **compat.TEXT)
        out["valid"] = r.returncode == 0
        if not out["valid"]:
            lines = (r.stderr or r.stdout).strip().splitlines()
            out["error"] = lines[-1] if lines else "invalid"
    return out


def uncommitted(root: Path, profile) -> list:
    """Set-up's own paths that git shows as untracked or changed. Others are ignored."""
    store = store_path(root, profile)
    paths = [PROFILE_REL, RECORD_REL, _rel(root, store), _rel(root, prioritize.goals_path(store))]
    paths += [f"{SKILLS_REL}/{n}" for n in template_skill_names()]
    paths += [_rel(root, p) for p in folder_paths(root, profile).values()]
    paths += [_rel(root, p) for p in factory_store.owned_paths(store)]
    r = subprocess.run(["git", "-C", str(root), "status", "--porcelain=v1", "-z",
                        "--untracked-files=all", "--", *paths], capture_output=True, **compat.TEXT)
    out, tokens = [], r.stdout.split("\0")
    i = 0
    while i < len(tokens):
        entry = tokens[i]
        i += 1
        if len(entry) < 4:
            continue
        out.append(entry[3:])
        if entry[0] in "RC":
            i += 1  # a rename or copy is followed by its original path
    return sorted(out)


def goals_state(root: Path, store: Path, record: dict) -> dict:
    try:
        has_text = bool(prioritize.read_goals(store).strip())
    except core.BacklogError:
        has_text = False
    return {"path": _rel(root, prioritize.goals_path(store)), "hasText": has_text,
            "declined": not has_text and record.get("goals") == "declined"}


# ---------------------------------------------------------------- factory ----

NOT_A_MAC = "the factory runs only on a Mac for now"
NOT_ON_WINDOWS = "the factory does not run on Windows yet"
LINKED_WORKTREE = ("this folder is a linked git worktree; run set-up in the project's main "
                   "folder to install its factory")
NOT_TOP_LEVEL = "the factory needs the backlog in docs/backlog/ at the repository's top level"
OWN_CODE = ("this copy of the plugin is inside the project itself, so the job would run "
            "whatever the factory's own merges write; install it from a separate clone")


def _linked_worktree(root: Path) -> bool:
    """Whether root is a worktree made by `git worktree add` (not a submodule)."""
    r = subprocess.run(["git", "-C", str(root), "rev-parse", "--git-dir", "--git-common-dir"],
                       capture_output=True, **compat.TEXT)
    dirs = r.stdout.splitlines()
    return len(dirs) == 2 and (root / dirs[0]).resolve() != (root / dirs[1]).resolve()


def _inside(child: Path, parent: Path) -> bool:
    return parent == child or parent in child.parents


def factory_state(root: Path, store: Path, record: dict) -> dict:
    """The project's factory on this computer, and what set-up does about it
    (`action`). Reads files only: launchd is not asked, and nothing is written."""
    out = {"supported": False, "reason": "", "configExists": False, "enabled": False,
           "error": "", "stagesOff": True, "modes": {}, "hasVerifyCommands": False, "job": "missing",
           "declined": record.get("factory") == "declined", "action": "none"}
    out["configExists"] = factory_store.config_path(store).exists()
    try:
        cfg = factory_store.load_config(store)
    except core.BacklogError as e:
        cfg = None
        out["error"] = str(e)
    if cfg is not None:
        out["enabled"] = cfg["enabled"]
        out["modes"] = {name: s["mode"] for name, s in cfg["stages"].items()
                        if s.get("mode", "off") != "off"}
        out["stagesOff"] = not out["modes"]
        out["hasVerifyCommands"] = bool(cfg["stages"]["verify"]["commands"])

    if compat.WINDOWS:
        out["reason"] = NOT_ON_WINDOWS
    elif sys.platform != "darwin":
        out["reason"] = NOT_A_MAC
    elif _linked_worktree(root):
        out["reason"] = LINKED_WORKTREE
    elif store.resolve().parent != root / "docs" / "backlog":
        out["reason"] = NOT_TOP_LEVEL
    if out["reason"]:
        return out

    import factory_install      # only on a Mac: it does not import on Windows
    # A config nobody can read says nothing of the interval, so the default stands in.
    out["job"] = factory_install.job_on_disk(store, cfg or factory_store.DEFAULT_CONFIG)
    if out["job"] != "current" and _inside(REPO, root):     # an install would pin this copy
        out["reason"] = OWN_CODE
        return out
    out["supported"] = True
    if out["error"]:
        out["action"] = "fix"
    elif out["job"] == "outdated":
        out["action"] = "reinstall"
    elif out["job"] == "current" or out["declined"]:
        out["action"] = "none"
    else:
        out["action"] = "elsewhere" if out["enabled"] else "offer"
    return out


# --------------------------------------------------------------- commands ----

def cmd_inspect(root: Path) -> dict:
    record = read_record(root)
    profile = read_profile(root)
    store = store_path(root, profile)
    skills = [skill_state(root, n, record) for n in template_skill_names()]
    prof = {"path": PROFILE_REL, "exists": profile is not None, "todoFields": [], "missingBlocks": [],
            "commentsInBlocks": []}
    if profile is not None:
        have = top_blocks(profile)
        prof["todoFields"] = todo_fields(profile)
        prof["commentsInBlocks"] = comments_in_blocks(profile)
        prof["missingBlocks"] = [b for b in top_blocks(TEMPLATE_PROFILE.read_text(encoding="utf-8"))
                                 if b not in have]
    folders = {k: {"path": _rel(root, p), "exists": p.is_dir()}
               for k, p in folder_paths(root, profile).items()}
    out = {
        "version": plugin_version(),
        "source": {"repo": str(REPO), "kind": source_kind()},
        "cli": cli_info(profile),
        "prerequisites": prerequisites(),
        "skills": skills,
        "profile": prof,
        "store": store_state(root, store),
        "goals": goals_state(root, store, record),
        "factory": factory_state(root, store, record),
        "folders": folders,
        "markdownBacklog": {"path": MARKDOWN_REL, "exists": (root / MARKDOWN_REL).is_file()},
        "record": {"path": RECORD_REL, "exists": (root / RECORD_REL).exists()},
        "uncommitted": uncommitted(root, profile),
    }
    out["nothingToDo"] = (
        all(s["state"] in ("current", "kept") and s["recorded"] for s in skills)
        and prof["exists"] and not prof["todoFields"] and not prof["commentsInBlocks"]
        and out["cli"]["action"] == "none"
        and out["store"]["valid"] is True
        and (out["goals"]["hasText"] or out["goals"]["declined"])
        and out["factory"]["action"] == "none"
        and all(f["exists"] for f in folders.values()))
    return out


def cmd_install(root: Path, only: list) -> dict:
    names = template_skill_names()
    for n in only:
        if n not in names:
            raise SetupError(f"unknown skill: {n}")
    record = read_record(root)
    states = {n: skill_state(root, n, record) for n in (only or names)}
    if only:
        blocked = [n for n, e in states.items() if e["state"] == "review"]
        if blocked:
            raise SetupError(
                f"{', '.join(blocked)} needs review ({states[blocked[0]]['reason']}); "
                "review it, then run `record`")
    changed, skipped = [], []
    for n, e in states.items():
        if e["state"] == "review":
            skipped.append({"name": n, "reason": e["reason"]})
            continue
        if e["state"] in ("missing", "outdated"):
            _copy_skill(root, n)
            changed.append(f"{'copied' if e['state'] == 'missing' else 'updated'} skill {n}")
            record["skills"][n] = record_entry(root, n)
        elif not e["recorded"]:
            record["skills"][n] = record_entry(root, n)
            changed.append(f"recorded skill {n}")
    if not (root / PROFILE_REL).exists():
        (root / PROFILE_REL).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(TEMPLATE_PROFILE, root / PROFILE_REL)
        changed.append(f"copied profile {PROFILE_REL}")
    profile = read_profile(root)
    store = store_path(root, profile)
    if not store.exists():
        r = subprocess.run([sys.executable, str(CLI), "init", str(store)],
                           capture_output=True, **compat.TEXT)
        if r.returncode != 0:
            raise SetupError(f"backlog.py init failed: {(r.stderr or r.stdout).strip()}")
        changed.append(f"created store {_rel(root, store)}")
    for p in folder_paths(root, profile).values():
        if not p.is_dir():
            p.mkdir(parents=True)
            (p / ".gitkeep").write_text("")
            changed.append(f"created folder {_rel(root, p)}")
    existed = (root / RECORD_REL).exists()
    if write_record(root, record):
        if not existed:
            changed.append(f"created {RECORD_REL}")
        elif not changed:
            changed.append(f"rewrote {RECORD_REL}")
    return {"changed": changed, "skipped": skipped}


def cmd_record(root: Path, name: str, expect: str = "") -> dict:
    if name not in template_skill_names():
        raise SetupError(f"unknown skill: {name}")
    if expect and expect != tree_hash(template_hashes(name)):
        raise SetupError(f"the {name} template changed since you read it; "
                         "run inspect again and review it against the template as it is now")
    if not (root / SKILLS_REL / name / "SKILL.md").is_file():
        raise SetupError(f"{name} is not installed in {root}")
    record = read_record(root)
    record["skills"][name] = record_entry(root, name)
    write_record(root, record)
    return {"recorded": name, "how": record["skills"][name]["how"]}


def cmd_goals_decline(root: Path) -> dict:
    record = read_record(root)
    record["goals"] = "declined"
    write_record(root, record)
    return {"goals": "declined"}


def cmd_goals(root: Path, text: str, replace: bool = False) -> dict:
    if not text.strip():
        raise SetupError("no goals text on stdin; leave the file out instead of writing it empty")
    store = store_path(root, read_profile(root))
    if not replace and prioritize.read_goals(store).strip():
        raise SetupError(f"{_rel(root, prioritize.goals_path(store))} already has goals; "
                         "pass --replace only if the operator asked to replace them")
    store.parent.mkdir(parents=True, exist_ok=True)
    prioritize.write_goals(store, text)
    record = read_record(root)
    if record.pop("goals", None) is not None:
        write_record(root, record)
    return {"written": _rel(root, prioritize.goals_path(store))}


def cmd_factory(root: Path, declined: bool) -> dict:
    """Record the operator's no to a factory here, or forget it."""
    record = read_record(root)
    if declined:
        record["factory"] = "declined"
    elif record.pop("factory", None) is None:
        return {"factory": "not declined"}
    write_record(root, record)
    return {"factory": "declined" if declined else "not declined"}


def source_kind() -> str:
    cache = (Path.home() / CACHE_REL).resolve()
    try:
        REPO.relative_to(cache)
        return "plugin-cache"
    except ValueError:
        return "clone"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="setup.py", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("inspect"); sp.add_argument("root")
    sp = sub.add_parser("install"); sp.add_argument("root")
    sp.add_argument("--skill", action="append", default=[])
    sp = sub.add_parser("record"); sp.add_argument("root"); sp.add_argument("--skill", required=True)
    sp.add_argument("--expect", default="", help="templateHash from inspect: refuse if the template moved")
    sp = sub.add_parser("goals"); sp.add_argument("root")
    g = sp.add_mutually_exclusive_group()
    g.add_argument("--replace", action="store_true", help="overwrite goals that already have text")
    g.add_argument("--decline", action="store_true", help="record that the operator gave no goals")
    sp = sub.add_parser("factory"); sp.add_argument("root")
    g = sp.add_mutually_exclusive_group(required=True)
    g.add_argument("--decline", action="store_true", help="record that the operator wants no factory here")
    g.add_argument("--undecline", action="store_true", help="forget that they declined")
    compat.utf8_streams()
    args = p.parse_args(argv)
    try:
        root = git_root(args.root)
        if args.cmd == "inspect":
            out = cmd_inspect(root)
        elif args.cmd == "install":
            out = cmd_install(root, args.skill)
        elif args.cmd == "record":
            out = cmd_record(root, args.skill, args.expect)
        elif args.cmd == "factory":
            out = cmd_factory(root, args.decline)
        elif args.decline:
            out = cmd_goals_decline(root)
        else:
            out = cmd_goals(root, sys.stdin.read(), args.replace)
    except (SetupError, core.BacklogError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
