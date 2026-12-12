# backlog-setup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One command, `/backlog-setup`, that installs, upgrades and health-checks a project's backlog tooling without overriding a project's own skill instructions.

**Architecture:** A new plugin skill `skills/backlog-setup/` with a stdlib script `scripts/setup.py` (inspect / install / record / goals, JSON out) and a `SKILL.md` that drives it and does the reasoning (reviewing differing copies, the profile interview, goals, verification, report). A committed `.claude/backlog-helpers.lock.json` in the destination project holds per-file hashes so a second run is quiet.

**Tech Stack:** Python 3.9+ stdlib, unittest, git.

**Spec:** `docs/superpowers/specs/2026-12-12-backlog-setup-design.md`

## Global Constraints

- Pure stdlib. No YAML library: the profile is read as text with a line reader.
- `setup.py` never writes `product-backlog.json` itself: `init` and `validate` go through `backlog.py` as a subprocess. Goals go through `prioritize.write_goals`.
- Every subcommand takes the project root first. Exit 0 on success, 1 on refusal or error, message on stderr prefixed `error: `.
- The root must be a git work tree; otherwise exit 1 with `not a git repository`.
- `install` run twice writes nothing the second time. The record has no timestamps.
- Local-only files are never read for state, written or deleted.
- The seven template skills and `backlog.py` (`__version__` 1.1) do not change.
- Release 0.12.0: bump `plugin.json` `version`, `marketplace.json` `metadata.version` and `plugins[0].version` together.
- Commit straight to `main`. Run all four test suites before each push.
- ES5/2-space style rules apply only to `editor.html`, which this plan does not touch.

## File structure

| File | Responsibility |
|---|---|
| `skills/backlog-setup/scripts/setup.py` | Create. All deterministic logic. |
| `skills/backlog-setup/SKILL.md` | Create. The flow the spec describes, run by Claude. |
| `tests/backlog_setup_test.py` | Create. Unit tests against fake repos copied from this checkout. |
| `templates/backlog-helpers/.claude/backlog-helpers.yml` | Modify two comments. |
| `templates/backlog-helpers/README.md` | Replace install + paste-in sections with a pointer to `/backlog-setup`. |
| `README.md` | Add the Claude Code set-up section near the top; name the skill in the helpers section and layout. |
| `skills/new-product-backlog/SKILL.md` | Point "copy the template in" to `/backlog-setup`. |
| `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json` | Description + version 0.12.0. |
| `CLAUDE.md` | A short section on `backlog-setup`. |

---

### Task 1: `setup.py` skill states, record and `inspect` of skills

**Files:**
- Create: `skills/backlog-setup/scripts/setup.py`
- Create: `tests/backlog_setup_test.py`

**Interfaces:**
- Produces: `setup.py inspect <root>` printing JSON with `version`, `source`, `skills` (list of `{name, state, reason, editedSinceRecord, recorded, recordedVersion, localOnly}`), `record`; `setup.py install <root> [--skill NAME]…` printing `{"changed": [...], "skipped": [...]}`; `setup.py record <root> --skill NAME`. Internals used by Task 2: `git_root(root) -> Path`, `read_record(root) -> dict`, `skill_state(root, name, record) -> dict`, `write_record(root, record) -> bool`, `SetupError`.

- [ ] **Step 1: Write the failing tests**

`tests/backlog_setup_test.py`:

```python
# tests/backlog_setup_test.py
"""Tests for skills/backlog-setup/scripts/setup.py.

Each test copies the parts of this checkout setup.py needs into a temp "fake repo",
so a test can change a template without touching the real one, and runs setup.py
from there with HOME pointed at a temp folder. Destination projects are temp git repos.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PARTS = ("skills/backlog-setup", "skills/new-product-backlog", "templates", ".claude-plugin")
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}


def _ignore(_dir, names):
    return [n for n in names if n in ("__pycache__", ".DS_Store")]


def make_repo(dst):
    for rel in PARTS:
        shutil.copytree(ROOT / rel, dst / rel, ignore=_ignore)
    return dst


class _Setup(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.home = self.tmp / "home"
        self.home.mkdir()
        loc = self.repo_location()
        loc.parent.mkdir(parents=True, exist_ok=True)
        self.repo = make_repo(loc)
        self.proj = self.tmp / "proj"
        self.proj.mkdir()
        self.git("init", "-q", "-b", "main")
        self.skill_names = sorted(
            p.name for p in (self.repo / "templates/backlog-helpers/.claude/skills").iterdir()
            if (p / "SKILL.md").is_file())

    def repo_location(self):
        return self.tmp / "repo"

    def git(self, *args):
        env = dict(os.environ, HOME=str(self.home), **GIT_ENV)
        return subprocess.run(["git", "-C", str(self.proj), *args], env=env,
                              capture_output=True, text=True, check=True).stdout

    def run_setup(self, *args, stdin=None, check=True):
        env = dict(os.environ, HOME=str(self.home))
        r = subprocess.run(
            [sys.executable, str(self.repo / "skills/backlog-setup/scripts/setup.py"), *args],
            input=stdin, capture_output=True, text=True, env=env)
        if check and r.returncode != 0:
            self.fail(f"setup.py {' '.join(args)} failed: {r.stderr}")
        return r

    def inspect(self):
        return json.loads(self.run_setup("inspect", str(self.proj)).stdout)

    def install(self, *skills):
        args = ["install", str(self.proj)]
        for s in skills:
            args += ["--skill", s]
        return json.loads(self.run_setup(*args).stdout)

    def skill(self, name):
        return next(s for s in self.inspect()["skills"] if s["name"] == name)

    def tpl(self, name):
        return self.repo / "templates/backlog-helpers/.claude/skills" / name

    def local(self, name):
        return self.proj / ".claude/skills" / name

    def append(self, path, text):
        with open(path, "a", encoding="utf-8") as f:
            f.write(text)


class SkillStateTest(_Setup):
    S = "pr-from-backlog"

    def test_empty_project_every_skill_missing(self):
        out = self.inspect()
        self.assertEqual([s["name"] for s in out["skills"]], self.skill_names)
        self.assertEqual({s["state"] for s in out["skills"]}, {"missing"})
        self.assertFalse(out["record"]["exists"])
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_fresh_install_makes_every_skill_current_and_recorded(self):
        out = self.install()
        self.assertEqual(len([c for c in out["changed"] if c.startswith("copied skill")]), 7)
        for s in self.inspect()["skills"]:
            self.assertEqual((s["state"], s["recorded"]), ("current", True), s["name"])
        rec = json.loads((self.proj / ".claude/backlog-helpers.lock.json").read_text())
        self.assertEqual(rec["schema"], 1)
        self.assertEqual(rec["skills"][self.S]["how"], "copied")
        self.assertEqual(rec["skills"][self.S]["local"], rec["skills"][self.S]["template"])

    def test_second_install_writes_nothing(self):
        self.install()
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "setup")
        lock = self.proj / ".claude/backlog-helpers.lock.json"
        before = lock.stat().st_mtime_ns
        out = self.install()
        self.assertEqual(out, {"changed": [], "skipped": []})
        self.assertEqual(lock.stat().st_mtime_ns, before)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_unrecorded_identical_copy_is_current_and_install_records_it(self):
        shutil.copytree(self.tpl(self.S), self.local(self.S))
        s = self.skill(self.S)
        self.assertEqual((s["state"], s["recorded"]), ("current", False))
        self.install(self.S)
        self.assertTrue(self.skill(self.S)["recorded"])

    def test_unrecorded_differing_copy_needs_review(self):
        shutil.copytree(self.tpl(self.S), self.local(self.S))
        self.append(self.local(self.S) / "SKILL.md", "\nproject note\n")
        s = self.skill(self.S)
        self.assertEqual((s["state"], s["reason"]), ("review", "unrecorded"))

    def test_record_after_review_makes_it_kept(self):
        shutil.copytree(self.tpl(self.S), self.local(self.S))
        self.append(self.local(self.S) / "SKILL.md", "\nproject note\n")
        out = json.loads(self.run_setup("record", str(self.proj), "--skill", self.S).stdout)
        self.assertEqual(out, {"recorded": self.S, "how": "reviewed"})
        s = self.skill(self.S)
        self.assertEqual((s["state"], s["recorded"]), ("kept", True))

    def test_pristine_copy_of_older_template_is_outdated_and_replaced(self):
        self.install()
        (self.local(self.S) / "scripts").mkdir()
        (self.local(self.S) / "scripts/gate.py").write_text("local only\n")
        self.append(self.tpl(self.S) / "SKILL.md", "\nnew template step\n")
        s = self.skill(self.S)
        self.assertEqual(s["state"], "outdated")
        self.assertEqual(s["localOnly"], ["scripts/gate.py"])
        out = self.install()
        self.assertIn(f"updated skill {self.S}", out["changed"])
        self.assertEqual((self.local(self.S) / "SKILL.md").read_text(),
                         (self.tpl(self.S) / "SKILL.md").read_text())
        self.assertEqual((self.local(self.S) / "scripts/gate.py").read_text(), "local only\n")
        self.assertEqual(self.skill(self.S)["state"], "current")

    def test_reviewed_copy_with_changed_template_needs_review(self):
        self.install()
        self.append(self.local(self.S) / "SKILL.md", "\nproject note\n")
        self.run_setup("record", str(self.proj), "--skill", self.S)
        self.append(self.tpl(self.S) / "SKILL.md", "\nnew template step\n")
        s = self.skill(self.S)
        self.assertEqual((s["state"], s["reason"]), ("review", "template-changed"))

    def test_edit_with_unchanged_template_is_kept_and_rerecorded(self):
        self.install()
        self.append(self.local(self.S) / "SKILL.md", "\nproject note\n")
        s = self.skill(self.S)
        self.assertEqual((s["state"], s["editedSinceRecord"], s["recorded"]), ("kept", True, False))
        out = self.install()
        self.assertIn(f"recorded skill {self.S}", out["changed"])
        s = self.skill(self.S)
        self.assertEqual((s["state"], s["editedSinceRecord"], s["recorded"]), ("kept", False, True))

    def test_edit_and_changed_template_needs_review(self):
        self.install()
        self.append(self.local(self.S) / "SKILL.md", "\nproject note\n")
        self.append(self.tpl(self.S) / "SKILL.md", "\nnew template step\n")
        s = self.skill(self.S)
        self.assertEqual((s["state"], s["reason"]), ("review", "edited-and-template-changed"))

    def test_deleted_skill_md_is_missing(self):
        self.install()
        (self.local(self.S) / "SKILL.md").unlink()
        self.assertEqual(self.skill(self.S)["state"], "missing")

    def test_install_skips_review_skill_and_refuses_it_by_name(self):
        self.install()
        self.append(self.local(self.S) / "SKILL.md", "\nproject note\n")
        self.append(self.tpl(self.S) / "SKILL.md", "\nnew template step\n")
        mine = (self.local(self.S) / "SKILL.md").read_text()
        r = self.run_setup("install", str(self.proj), "--skill", self.S, check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("needs review", r.stderr)
        out = self.install()
        self.assertEqual(out["skipped"], [{"name": self.S, "reason": "edited-and-template-changed"}])
        self.assertEqual((self.local(self.S) / "SKILL.md").read_text(), mine)

    def test_unknown_skill_refused(self):
        r = self.run_setup("install", str(self.proj), "--skill", "nope", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("unknown skill", r.stderr)

    def test_record_refuses_a_missing_skill(self):
        r = self.run_setup("record", str(self.proj), "--skill", self.S, check=False)
        self.assertEqual(r.returncode, 1)

    def test_not_a_git_repository(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        r = self.run_setup("inspect", str(plain), check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("not a git repository", r.stderr)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python3 -m unittest tests.backlog_setup_test -v 2>&1 | tail -5`
Expected: errors, because `skills/backlog-setup` does not exist (copytree fails).

- [ ] **Step 3: Write `setup.py` (skills part)**

`skills/backlog-setup/scripts/setup.py`:

```python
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
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python3 -m unittest tests.backlog_setup_test -v 2>&1 | tail -5`
Expected: `OK` (15 tests).

- [ ] **Step 5: Commit**

```bash
git add skills/backlog-setup/scripts/setup.py tests/backlog_setup_test.py
git commit -m "feat(setup): skill states, record file, inspect/install/record"
```

---

### Task 2: profile, CLI path, prerequisites, store, goals, folders, `nothingToDo`

**Files:**
- Modify: `skills/backlog-setup/scripts/setup.py`
- Modify: `tests/backlog_setup_test.py`

**Interfaces:**
- Consumes: Task 1's `cmd_inspect`, `cmd_install`, `main`.
- Produces: `inspect` gains `cli`, `prerequisites`, `profile`, `store`, `goals`, `folders`, `markdownBacklog`, `nothingToDo`. `install` also copies the profile if absent, creates the store via `backlog.py init` and the specs/plans folders with `.gitkeep`. New subcommand `goals <root>` (stdin). Internals: `profile_scalar(text, block, key) -> str | None`, `todo_fields(text) -> list`, `top_blocks(text) -> list`.

- [ ] **Step 1: Write the failing tests** (append these classes above `if __name__ == "__main__":`)

```python
PROFILE = """\
# a comment that says TODO
project:
  name: "TODO"
  description: 'A thing'   # trailing comment
  primary_branch: main
backlog:
  cli_path: ""
  path: "data/bl.json"   # where it lives
artifacts:
  specs_dir: "design/specs"
  plans_dir: ""
verification:
  tests: "true"
"""


class ProjectStateTest(_Setup):
    def write_profile(self, text):
        p = self.proj / ".claude/backlog-helpers.yml"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def test_empty_project(self):
        out = self.inspect()
        self.assertEqual(out["profile"], {"path": ".claude/backlog-helpers.yml", "exists": False,
                                          "todoFields": [], "missingBlocks": []})
        self.assertEqual(out["store"], {"path": "docs/backlog/product-backlog.json",
                                        "exists": False, "valid": None, "error": ""})
        self.assertEqual(out["goals"], {"path": "docs/backlog/outcome-goals.md", "hasText": False})
        self.assertFalse(out["folders"]["specs"]["exists"])
        self.assertFalse(out["markdownBacklog"]["exists"])
        self.assertFalse(out["nothingToDo"])

    def test_fresh_install_creates_profile_store_and_folders(self):
        out = self.install()
        self.assertIn("copied profile .claude/backlog-helpers.yml", out["changed"])
        i = self.inspect()
        self.assertTrue(i["profile"]["exists"])
        self.assertEqual(i["profile"]["todoFields"], ["project.name", "project.description"])
        self.assertEqual(i["profile"]["missingBlocks"], [])
        self.assertEqual((i["store"]["exists"], i["store"]["valid"]), (True, True))
        for f in ("specs", "plans"):
            self.assertTrue(i["folders"][f]["exists"])
            self.assertTrue((self.proj / i["folders"][f]["path"] / ".gitkeep").is_file())

    def test_install_never_overwrites_a_profile(self):
        self.write_profile(PROFILE)
        self.install()
        self.assertEqual((self.proj / ".claude/backlog-helpers.yml").read_text(), PROFILE)

    def test_profile_reader(self):
        self.write_profile(PROFILE)
        i = self.inspect()
        self.assertEqual(i["profile"]["todoFields"], ["project.name"])
        self.assertIn("prioritization", i["profile"]["missingBlocks"])
        self.assertNotIn("project", i["profile"]["missingBlocks"])
        self.assertEqual(i["store"]["path"], "data/bl.json")
        self.assertEqual(i["folders"]["specs"]["path"], "design/specs")
        self.assertEqual(i["folders"]["plans"]["path"], "docs/superpowers/plans")

    def test_invalid_store_reported(self):
        (self.proj / "docs/backlog").mkdir(parents=True)
        (self.proj / "docs/backlog/product-backlog.json").write_text("{not json")
        s = self.inspect()["store"]
        self.assertEqual((s["exists"], s["valid"]), (True, False))
        self.assertTrue(s["error"])

    def test_markdown_backlog_detected(self):
        (self.proj / "docs/backlog").mkdir(parents=True)
        (self.proj / "docs/backlog/product-backlog.md").write_text("# Product Backlog\n")
        self.assertTrue(self.inspect()["markdownBacklog"]["exists"])

    def test_goals_written_through_prioritize(self):
        self.run_setup("goals", str(self.proj), stdin="Grow paying users.\n\n")
        self.assertEqual((self.proj / "docs/backlog/outcome-goals.md").read_text(),
                         "Grow paying users.\n")
        self.assertTrue(self.inspect()["goals"]["hasText"])

    def test_empty_goals_refused(self):
        r = self.run_setup("goals", str(self.proj), stdin="  \n", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertFalse((self.proj / "docs/backlog/outcome-goals.md").exists())

    def test_prerequisites(self):
        self.assertEqual(self.inspect()["prerequisites"],
                         {"productBacklogPlugin": False, "superpowers": False, "frontendDesign": False})
        p = self.home / ".claude/plugins/installed_plugins.json"
        p.parent.mkdir(parents=True)
        p.write_text(json.dumps({"version": 2, "plugins": {"superpowers@superpowers-marketplace": []}}))
        self.assertEqual(self.inspect()["prerequisites"],
                         {"productBacklogPlugin": False, "superpowers": True, "frontendDesign": False})

    def test_nothing_to_do_after_complete_setup(self):
        self.install()
        prof = self.proj / ".claude/backlog-helpers.yml"
        text = prof.read_text().replace('name: "TODO"', 'name: "Demo"')
        text = text.replace('description: "TODO"', 'description: "A demo"')
        text = text.replace('cli_path: ""', f'cli_path: "{self.repo / "skills/new-product-backlog/scripts/backlog.py"}"')
        prof.write_text(text)
        self.run_setup("goals", str(self.proj), stdin="Ship the demo.\n")
        self.assertTrue(self.inspect()["nothingToDo"])
        self.assertEqual(self.install(), {"changed": [], "skipped": []})


class CliElsewhereTest(_Setup):
    """The repo is a clone outside HOME: cli_path must be written, as an absolute path."""

    def cli(self):
        return self.inspect()["cli"]

    def test_write_when_no_profile_value_and_no_cache(self):
        c = self.cli()
        self.assertEqual(c["action"], "write")
        self.assertEqual(c["recommended"], str(self.repo / "skills/new-product-backlog/scripts/backlog.py"))
        self.assertTrue(c["machineSpecific"])
        self.assertEqual(self.inspect()["source"]["kind"], "clone")

    def test_none_when_a_plugin_cache_cli_exists(self):
        cached = self.home / ".claude/plugins/cache/product-backlog-skill/product-backlog/0.12.0/skills/new-product-backlog/scripts/backlog.py"
        cached.parent.mkdir(parents=True)
        cached.write_text("")
        self.assertEqual(self.cli()["action"], "none")

    def test_fix_when_profile_value_does_not_resolve(self):
        self.install()
        prof = self.proj / ".claude/backlog-helpers.yml"
        prof.write_text(prof.read_text().replace('cli_path: ""', 'cli_path: "$HOME/nowhere/backlog.py"'))
        c = self.cli()
        self.assertEqual((c["action"], c["profileValue"]), ("fix", "$HOME/nowhere/backlog.py"))

    def test_none_when_profile_value_resolves_with_home(self):
        self.install()
        real = self.home / "x/backlog.py"
        real.parent.mkdir(parents=True)
        real.write_text("")
        prof = self.proj / ".claude/backlog-helpers.yml"
        prof.write_text(prof.read_text().replace('cli_path: ""', 'cli_path: "$HOME/x/backlog.py"'))
        self.assertEqual(self.cli()["action"], "none")


class CliDocumentedCloneTest(_Setup):
    def repo_location(self):
        return self.home / ".claude/product-backlog-skill"

    def test_recommended_uses_home_and_is_not_machine_specific(self):
        c = self.inspect()["cli"]
        self.assertEqual(c["recommended"],
                         "$HOME/.claude/product-backlog-skill/skills/new-product-backlog/scripts/backlog.py")
        self.assertFalse(c["machineSpecific"])
        self.assertEqual(c["action"], "write")


class CliPluginCacheTest(_Setup):
    def repo_location(self):
        return self.home / ".claude/plugins/cache/product-backlog-skill/product-backlog/0.12.0"

    def test_plugin_cache_needs_no_cli_path(self):
        out = self.inspect()
        self.assertEqual(out["source"]["kind"], "plugin-cache")
        self.assertEqual((out["cli"]["action"], out["cli"]["recommended"]), ("none", ""))
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python3 -m unittest tests.backlog_setup_test -v 2>&1 | tail -5`
Expected: FAIL / KeyError on `profile`, `cli` and friends; `goals` is an invalid choice.

- [ ] **Step 3: Implement**

Add after the `# ----- states ----` section's `_copy_skill`, a new section:

```python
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
        return str(p)


def cli_info(profile) -> dict:
    value = profile_scalar(profile, "backlog", "cli_path") or ""
    in_cache = source_kind() == "plugin-cache"
    recommended = "" if in_cache else _home_form(CLI)
    if value:
        resolves = Path(os.path.expanduser(os.path.expandvars(value))).is_file()
        action = "none" if resolves else "fix"
    elif in_cache or any((Path.home() / CACHE_REL).glob(f"*/{CLI_REL}")):
        action = "none"
    else:
        action = "write"
    documented = f"$HOME/{CLONE_REL}/{CLI_REL}"
    return {"path": str(CLI), "profileValue": value, "action": action,
            "recommended": recommended,
            "machineSpecific": bool(recommended) and recommended != documented}


def prerequisites() -> dict:
    try:
        data = json.loads((Path.home() / ".claude/plugins/installed_plugins.json").read_text())
        keys = list((data.get("plugins") or {}).keys())
    except (OSError, ValueError, AttributeError):
        keys = []
    has = lambda prefix: any(k.startswith(prefix) for k in keys)  # noqa: E731
    return {"productBacklogPlugin": has("product-backlog@"), "superpowers": has("superpowers@"),
            "frontendDesign": has("frontend-design@")}


def store_state(root: Path, store: Path) -> dict:
    out = {"path": _rel(root, store), "exists": store.is_file(), "valid": None, "error": ""}
    if out["exists"]:
        r = subprocess.run([sys.executable, str(CLI), "validate", str(store)],
                           capture_output=True, text=True)
        out["valid"] = r.returncode == 0
        if not out["valid"]:
            out["error"] = (r.stderr or r.stdout).strip().splitlines()[-1:][0] if (r.stderr or r.stdout).strip() else "invalid"
    return out


def goals_state(root: Path, store: Path) -> dict:
    try:
        has_text = bool(prioritize.read_goals(store).strip())
    except core.BacklogError:
        has_text = False
    return {"path": _rel(root, prioritize.goals_path(store)), "hasText": has_text}
```

Replace `cmd_inspect` with:

```python
def cmd_inspect(root: Path) -> dict:
    record = read_record(root)
    profile = read_profile(root)
    store = store_path(root, profile)
    skills = [skill_state(root, n, record) for n in template_skill_names()]
    tpl_blocks = top_blocks(TEMPLATE_PROFILE.read_text(encoding="utf-8"))
    prof = {"path": PROFILE_REL, "exists": profile is not None,
            "todoFields": todo_fields(profile) if profile is not None else [],
            "missingBlocks": [b for b in tpl_blocks if b not in top_blocks(profile)] if profile is not None else []}
    folders = {k: {"path": _rel(root, p), "exists": p.is_dir()} for k, p in folder_paths(root, profile).items()}
    out = {
        "version": plugin_version(),
        "source": {"repo": str(REPO), "kind": source_kind()},
        "cli": cli_info(profile),
        "prerequisites": prerequisites(),
        "skills": skills,
        "profile": prof,
        "store": store_state(root, store),
        "goals": goals_state(root, store),
        "folders": folders,
        "markdownBacklog": {"path": MARKDOWN_REL, "exists": (root / MARKDOWN_REL).is_file()},
        "record": {"path": RECORD_REL, "exists": (root / RECORD_REL).exists()},
    }
    out["nothingToDo"] = (
        all(s["state"] in ("current", "kept") and s["recorded"] for s in skills)
        and prof["exists"] and not prof["todoFields"]
        and out["cli"]["action"] == "none"
        and out["store"]["valid"] is True
        and out["goals"]["hasText"]
        and all(f["exists"] for f in folders.values()))
    return out
```

In `cmd_install`, before the final `if write_record(...)` line, insert:

```python
    if not (root / PROFILE_REL).exists():
        (root / PROFILE_REL).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(TEMPLATE_PROFILE, root / PROFILE_REL)
        changed.append(f"copied profile {PROFILE_REL}")
    profile = read_profile(root)
    store = store_path(root, profile)
    if not store.exists():
        r = subprocess.run([sys.executable, str(CLI), "init", str(store)], capture_output=True, text=True)
        if r.returncode != 0:
            raise SetupError(f"backlog.py init failed: {(r.stderr or r.stdout).strip()}")
        changed.append(f"created store {_rel(root, store)}")
    for p in folder_paths(root, profile).values():
        if not p.is_dir():
            p.mkdir(parents=True)
            (p / ".gitkeep").write_text("")
            changed.append(f"created folder {_rel(root, p)}")
```

Add `cmd_goals`:

```python
def cmd_goals(root: Path, text: str) -> dict:
    if not text.strip():
        raise SetupError("no goals text on stdin; leave the file out instead of writing it empty")
    store = store_path(root, read_profile(root))
    store.parent.mkdir(parents=True, exist_ok=True)
    prioritize.write_goals(store, text)
    return {"written": _rel(root, prioritize.goals_path(store))}
```

In `main`, add the parser `sp = sub.add_parser("goals"); sp.add_argument("root")` and the dispatch branch `elif args.cmd == "goals": out = cmd_goals(root, sys.stdin.read())` (keep `record` as the final `else`, so write it as `elif args.cmd == "record"` followed by `else: out = cmd_goals(...)` — any order works as long as each command maps to its function).

- [ ] **Step 4: Run all four suites**

Run: `node tests/editor_filters.test.mjs && node tests/editor_prompts.test.mjs && node tests/parse_feature_cell.test.mjs && python3 -m unittest discover -s tests -p "*_test.py"`
Expected: all pass; the Python run ends `OK`.

- [ ] **Step 5: Commit**

```bash
git add skills/backlog-setup/scripts/setup.py tests/backlog_setup_test.py
git commit -m "feat(setup): profile, CLI path, store, goals and folders in inspect and install"
```

---

### Task 3: `SKILL.md`

**Files:**
- Create: `skills/backlog-setup/SKILL.md`

**Interfaces:**
- Consumes: every `setup.py` subcommand and output key from Tasks 1–2, exactly as named.

- [ ] **Step 1: Write `SKILL.md`** following the spec's "The skill's flow" section step by step (1 inspect, 2 prerequisites, 3 install, 4 review, 5 profile, 6 goals, 7 verify, 8 finish, plus the nothing-to-do short path). It must:
  - locate the script: `<this skill's base directory>/scripts/setup.py` when run as a plugin skill, else `"$HOME/.claude/product-backlog-skill/skills/backlog-setup/scripts/setup.py"`; root from `git rev-parse --show-toplevel`; not a git repo → ask about `git init`.
  - carry the review rules verbatim from the spec (three kinds of difference; never wholesale; never port a profile-reading step over a stated local instruction; never touch local-only files; one approval per change; `record` afterwards, including for "nothing worth porting").
  - carry the former paste-in prompt's walkthrough content (explore list, the one-batch question list, impact surfaces, research, never invent a command) adapted to "gaps only".
  - goals: in the user's words through `setup.py goals`, never drafted.
  - final report contents and the commit-by-explicit-path offer.
  - frontmatter: `name: backlog-setup`, and a `description` that is one plain scalar with no `: `, no ` #`, no trailing colon, not starting with an indicator character; triggers include "/backlog-setup", "set up the backlog", "configure the backlog from this repo", "install the backlog helpers", "upgrade the backlog skills", "check my backlog setup".

- [ ] **Step 2: Run the frontmatter test**

Run: `python3 -m unittest tests.skill_frontmatter_test -v 2>&1 | tail -3`
Expected: `OK`.

- [ ] **Step 3: Commit**

```bash
git add skills/backlog-setup/SKILL.md
git commit -m "feat(setup): backlog-setup skill"
```

---

### Task 4: Docs, version 0.12.0

**Files:** `README.md`, `templates/backlog-helpers/README.md`, `templates/backlog-helpers/.claude/backlog-helpers.yml`, `skills/new-product-backlog/SKILL.md`, `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `CLAUDE.md`.

- [ ] **Step 1: Root `README.md`**: after the intro paragraph, add "## Setting up a project (instructions for Claude Code)" with: (1) if `/backlog-setup` is available, run it; (2) else ask the user to type `/plugin marketplace add photoenthu/product-backlog-skill` and `/plugin install product-backlog@product-backlog-skill` (a session cannot run `/plugin` itself), then restart and run `/backlog-setup`; (3) or, without the plugin system, `git clone https://github.com/photoenthu/product-backlog-skill ~/.claude/product-backlog-skill` (or `git -C ~/.claude/product-backlog-skill pull` if it exists) and read and follow `~/.claude/product-backlog-skill/skills/backlog-setup/SKILL.md`, with the raw GitHub URL of that file. Say what set-up does in four lines and that running it again is the upgrade and the health check. In the backlog-helpers section, replace the "paste-in prompt" pointer with `/backlog-setup`. In the repo layout, add `backlog-setup/` with `SKILL.md` and `scripts/setup.py`.
- [ ] **Step 2: `templates/backlog-helpers/README.md`**: replace "Install into a project" and "Setting up a new project — paste this into Claude" with one section "Install, upgrade and check — `/backlog-setup`": what it does, the clone route, that a copy you have changed is never overwritten (it proposes changes and asks), the lock file, and a warning not to `cp -R` over existing copies. Update the profile-block sentence that says "see the next section, which does it for you".
- [ ] **Step 3: Profile template**: the `FILL THIS IN FIRST` comment points to `/backlog-setup`; the `cli_path` comment says set-up writes it when the CLI is not in the plugin cache, and `$HOME` may be used (the skills quote it in double quotes).
- [ ] **Step 4: `skills/new-product-backlog/SKILL.md`**: where it says the skill is a template to copy in (line ~301), say `/backlog-setup` installs it.
- [ ] **Step 5: `CLAUDE.md`**: a section "`backlog-setup`: one owner for install state" — `setup.py` owns the lock-file format and the state table, which `tests/backlog_setup_test.py` pins; the skill never overwrites a copy in state `review`; new template files are picked up automatically; changing the templates changes every project's next `inspect` (that is the upgrade path); run `/backlog-setup` trials on three states before releasing a change to it.
- [ ] **Step 6: Version 0.12.0** in the three fields; add `backlog-setup` to the `plugin.json` description (and the marketplace description if it has one).
- [ ] **Step 7: Verify**: the version sync check from `CLAUDE.md`, then all four suites.
- [ ] **Step 8: Commit** `docs: backlog-setup; bump to 0.12.0`.

---

### Task 5: Trials, fixes, push

- [ ] **Step 1**: Build four throwaway git repos in the scratchpad: empty; half-installed (three skills `cp -R`'d from the templates, one of them with an appended project paragraph, a profile with `TODO`s); complete (run set-up's script + a filled profile + goals); pre-profile (the Day Trading Bot's `pr-from-backlog` copied in, as a fixture, never modified at its source).
- [ ] **Step 2**: For each, dispatch a fresh subagent with: the path of this checkout's `skills/backlog-setup/SKILL.md`, the repo path, scripted user answers, and the instruction to follow the skill and report every command run, every question asked and the final report. Run them in parallel.
- [ ] **Step 3**: Check each against the spec: empty → everything installed, profile written, goals in the given words; half → the edited one reviewed, not overwritten; complete → "nothing to do", no file changed; pre-profile → project-specific sections kept, local-only script untouched.
- [ ] **Step 4**: Fix what the trials find (with tests where it is the script), rerun the suites, commit.
- [ ] **Step 5**: Push to `origin main`.
