#!/usr/bin/env python3
"""backlog-setup: inspect, install, record and goals for a project's backlog tooling.

  setup.py inspect <root>                      what is there (JSON, writes nothing)
  setup.py install <root> [--skill NAME]...    copy missing/outdated skills, profile, store, folders
  setup.py record  <root> --skill NAME         record a skill copy as it stands (after a review)
  setup.py goals   <root>                      write outcome-goals.md from stdin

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
import core  # noqa: E402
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
                       capture_output=True, text=True)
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
    return hashlib.sha256(p.read_bytes()).hexdigest()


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
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, p)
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


# --------------------------------------------------------------- commands ----

def cmd_inspect(root: Path) -> dict:
    record = read_record(root)
    return {
        "version": plugin_version(),
        "source": {"repo": str(REPO), "kind": source_kind()},
        "skills": [skill_state(root, n, record) for n in template_skill_names()],
        "record": {"path": RECORD_REL, "exists": (root / RECORD_REL).exists()},
    }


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
    if write_record(root, record) and not changed:
        changed.append(f"rewrote {RECORD_REL}")
    return {"changed": changed, "skipped": skipped}


def cmd_record(root: Path, name: str) -> dict:
    if name not in template_skill_names():
        raise SetupError(f"unknown skill: {name}")
    if not (root / SKILLS_REL / name / "SKILL.md").is_file():
        raise SetupError(f"{name} is not installed in {root}")
    record = read_record(root)
    record["skills"][name] = record_entry(root, name)
    write_record(root, record)
    return {"recorded": name, "how": record["skills"][name]["how"]}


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
    args = p.parse_args(argv)
    try:
        root = git_root(args.root)
        if args.cmd == "inspect":
            out = cmd_inspect(root)
        elif args.cmd == "install":
            out = cmd_install(root, args.skill)
        else:
            out = cmd_record(root, args.skill)
    except (SetupError, core.BacklogError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
