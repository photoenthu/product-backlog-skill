# tests/backlog_setup_test.py
"""Tests for skills/backlog-setup/scripts/setup.py.

Each test copies the parts of this checkout setup.py needs into a temp "fake repo",
so a test can change a template without touching the real one, and runs setup.py
from there with HOME pointed at a temp folder. Destination projects are temp git repos.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))

from support import remove_tree  # noqa: E402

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
        self.addCleanup(remove_tree, self.tmp)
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
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), **GIT_ENV)
        return subprocess.run(["git", "-C", str(self.proj), *args], env=env,
                              capture_output=True, text=True, check=True).stdout

    def run_setup(self, *args, stdin=None, check=True):
        # A temporary machine folder and no real launchctl, whatever a test asks for.
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), BACKLOG_FACTORY_NO_REAL_RUNS="1",
                   BACKLOG_FACTORY_MACHINE_DIR=str(self.tmp / "machine"))
        r = subprocess.run(
            [sys.executable, *self.python_args(), *args],
            input=stdin, capture_output=True, text=True, env=env)
        if check and r.returncode != 0:
            self.fail(f"setup.py {' '.join(args)} failed: {r.stderr}")
        return r

    def python_args(self):
        return [str(self.repo / "skills/backlog-setup/scripts/setup.py")]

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
        out = self.install()
        self.assertIn("created .claude/backlog-helpers.lock.json", out["changed"])
        pending = self.inspect()["uncommitted"]
        self.assertIn(".claude/backlog-helpers.lock.json", pending)
        self.assertIn(f".claude/skills/{self.S}/SKILL.md", pending)
        (self.proj / "unrelated.txt").write_text("not set-up's\n")
        self.assertNotIn("unrelated.txt", self.inspect()["uncommitted"])
        (self.proj / "unrelated.txt").unlink()
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "setup")
        lock = self.proj / ".claude/backlog-helpers.lock.json"
        before = lock.stat().st_mtime_ns
        out = self.install()
        self.assertEqual(out, {"changed": [], "skipped": []})
        self.assertEqual(lock.stat().st_mtime_ns, before)
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(self.inspect()["uncommitted"], [])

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

    def test_record_refuses_a_template_that_changed_since_inspect(self):
        shutil.copytree(self.tpl(self.S), self.local(self.S))
        self.append(self.local(self.S) / "SKILL.md", "\nproject note\n")
        seen = self.skill(self.S)["templateHash"]
        self.append(self.tpl(self.S) / "SKILL.md", "\nnew template step\n")
        r = self.run_setup("record", str(self.proj), "--skill", self.S, "--expect", seen, check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("changed since", r.stderr)
        now = self.skill(self.S)["templateHash"]
        self.assertNotEqual(now, seen)
        self.run_setup("record", str(self.proj), "--skill", self.S, "--expect", now)
        self.assertEqual(self.skill(self.S)["state"], "kept")

    def test_record_refuses_a_missing_skill(self):
        r = self.run_setup("record", str(self.proj), "--skill", self.S, check=False)
        self.assertEqual(r.returncode, 1)

    def test_not_a_git_repository(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        r = self.run_setup("inspect", str(plain), check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("not a git repository", r.stderr)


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
                                          "todoFields": [], "missingBlocks": [],
                                          "commentsInBlocks": []})
        self.assertEqual(out["store"], {"path": "docs/backlog/product-backlog.json",
                                        "exists": False, "valid": None, "error": ""})
        self.assertEqual(out["goals"], {"path": "docs/backlog/outcome-goals.md", "hasText": False,
                                        "declined": False})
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

    def test_comment_lines_inside_a_block_scalar_are_flagged(self):
        self.write_profile(
            "deployment:\n"
            "  procedure: |\n"
            "    Push to main.\n"
            "    # e.g. |\n"
            "    #   1. make deploy-infra\n"
            "  verify: \"\"\n"
            "    # e.g. \"curl -fsS https://example.internal/healthz\"\n"
            "observability:\n"
            "  surfaces: []\n")
        self.assertEqual(self.inspect()["profile"]["commentsInBlocks"], ["deployment.procedure"])

    def test_template_profile_has_no_comments_in_blocks(self):
        self.install()
        self.assertEqual(self.inspect()["profile"]["commentsInBlocks"], [])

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

    def test_existing_goals_need_replace(self):
        self.run_setup("goals", str(self.proj), stdin="Old goal.\n")
        r = self.run_setup("goals", str(self.proj), stdin="New goal.\n", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("--replace", r.stderr)
        self.assertEqual((self.proj / "docs/backlog/outcome-goals.md").read_text(), "Old goal.\n")
        self.run_setup("goals", str(self.proj), "--replace", stdin="New goal.\n")
        self.assertEqual((self.proj / "docs/backlog/outcome-goals.md").read_text(), "New goal.\n")

    def test_declined_goals_settle_until_goals_are_written(self):
        self.run_setup("goals", str(self.proj), "--decline")
        g = self.inspect()["goals"]
        self.assertEqual((g["hasText"], g["declined"]), (False, True))
        self.assertFalse((self.proj / "docs/backlog/outcome-goals.md").exists())
        self.run_setup("goals", str(self.proj), stdin="A goal.\n")
        self.assertEqual(self.inspect()["goals"]["declined"], False)
        rec = json.loads((self.proj / ".claude/backlog-helpers.lock.json").read_text())
        self.assertNotIn("goals", rec)

    def test_empty_goals_refused(self):
        r = self.run_setup("goals", str(self.proj), stdin="  \n", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertFalse((self.proj / "docs/backlog/outcome-goals.md").exists())

    def test_prerequisites(self):
        def found():
            seen = self.inspect()["prerequisites"]
            self.assertEqual("gitBash" in seen, os.name == "nt")    # asked on Windows only
            seen.pop("gitBash", None)
            return seen

        self.assertEqual(found(), {"productBacklogPlugin": False, "superpowers": False,
                                   "frontendDesign": False})
        p = self.home / ".claude/plugins/installed_plugins.json"
        p.parent.mkdir(parents=True)
        p.write_text(json.dumps({"version": 2, "plugins": {"superpowers@superpowers-marketplace": []}}))
        self.assertEqual(found(), {"productBacklogPlugin": False, "superpowers": True,
                                   "frontendDesign": False})

    def test_nothing_to_do_after_complete_setup(self):
        self.install()
        prof = self.proj / ".claude/backlog-helpers.yml"
        text = prof.read_text().replace('name: "TODO"', 'name: "Demo"')
        text = text.replace('description: "TODO"', 'description: "A demo"')
        text = text.replace('cli_path: ""', f'cli_path: "{self.repo / "skills/new-product-backlog/scripts/backlog.py"}"')
        prof.write_text(text)
        self.run_setup("goals", str(self.proj), "--decline")
        self.run_setup("factory", str(self.proj), "--decline")
        self.assertTrue(self.inspect()["nothingToDo"], "declined goals are settled")
        self.run_setup("goals", str(self.proj), stdin="Ship the demo.\n")
        self.assertTrue(self.inspect()["nothingToDo"])
        self.assertEqual(self.install(), {"changed": [], "skipped": []})
        prof.write_text(prof.read_text().replace(
            '  procedure: ""', '  procedure: |\n    Push to main.'))
        self.assertEqual(self.inspect()["profile"]["commentsInBlocks"], ["deployment.procedure"])
        self.assertFalse(self.inspect()["nothingToDo"])


class CliElsewhereTest(_Setup):
    """The repo is a clone outside HOME: cli_path must be written, as an absolute path."""

    def cli(self):
        return self.inspect()["cli"]

    def test_write_when_no_profile_value_and_no_cache(self):
        c = self.cli()
        self.assertEqual(c["action"], "write")
        self.assertEqual(c["recommended"], (self.repo / "skills/new-product-backlog/scripts/backlog.py").as_posix())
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

    def test_profile_holding_the_documented_path_is_not_machine_specific(self):
        self.install()
        prof = self.proj / ".claude/backlog-helpers.yml"
        rec = self.inspect()["cli"]["recommended"]
        prof.write_text(prof.read_text().replace('cli_path: ""', f'cli_path: "{rec}"'))
        c = self.inspect()["cli"]
        self.assertEqual((c["action"], c["machineSpecific"]), ("none", False))

    def test_machine_specific_is_judged_on_the_profile_value(self):
        self.install()
        real = self.home / "elsewhere/backlog.py"
        real.parent.mkdir(parents=True)
        real.write_text("")
        prof = self.proj / ".claude/backlog-helpers.yml"
        prof.write_text(prof.read_text().replace('cli_path: ""', 'cli_path: "$HOME/elsewhere/backlog.py"'))
        c = self.inspect()["cli"]
        self.assertEqual((c["action"], c["machineSpecific"]), ("none", True))


class CliPluginCacheTest(_Setup):
    def repo_location(self):
        return self.home / ".claude/plugins/cache/product-backlog-skill/product-backlog/0.12.0"

    def test_plugin_cache_needs_no_cli_path(self):
        out = self.inspect()
        self.assertEqual(out["source"]["kind"], "plugin-cache")
        self.assertEqual((out["cli"]["action"], out["cli"]["recommended"]), ("none", ""))


FACTORY_PY = """
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import factory_install as install, factory_store as store
from subprocess import CompletedProcess
path = Path(sys.argv[2])
if sys.argv[3] == "config":
    store.save_config(path, dict(store.load_config(path), **json.loads(sys.argv[4])))
else:
    install.install(path, run=lambda argv, **k: CompletedProcess(argv, 0, "", ""),
                    home=Path(sys.argv[4]))
"""


@unittest.skipUnless(sys.platform in ("darwin", "win32"), "the factory's job is a Mac's or a PC's")
class FactoryStateTest(_Setup):
    """inspect's `factory`: what is there, and which action the skill takes."""

    def setUp(self):
        super().setUp()
        self.platform = None
        self.store = self.proj / "docs/backlog/product-backlog.json"

    def python_args(self):
        script = str(self.repo / "skills/backlog-setup/scripts/setup.py")
        if self.platform is None:
            return [script]
        # As it runs on another system: the platform's name, and no `pwd` to import.
        return ["-c", "import sys, runpy; sys.path.insert(0, %r)\n"
                      "import core, shutil, subprocess, tempfile\n"
                      "sys.platform = %r; sys.modules['pwd'] = None\n"
                      "sys.argv = [%r] + sys.argv[1:]\n"
                      "runpy.run_path(%r, run_name='__main__')"
                % (str(self.repo / "skills/new-product-backlog/scripts"), self.platform,
                   script, script)]

    def factory(self):
        return self.inspect()["factory"]

    def in_repo(self, *args):
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), BACKLOG_FACTORY_NO_REAL_RUNS="1",
                   BACKLOG_FACTORY_MACHINE_DIR=str(self.tmp / "machine"))
        subprocess.run([sys.executable, "-c", FACTORY_PY,
                        str(self.repo / "skills/new-product-backlog/scripts"),
                        str(self.store), *args], env=env, check=True, capture_output=True, text=True)

    def config(self, **changes):
        self.in_repo("config", json.dumps(changes))

    def job(self):
        self.in_repo("job", str(self.home))

    def test_a_new_project_is_offered_one_and_inspect_writes_nothing(self):
        self.assertEqual(self.factory(), {
            "supported": True, "reason": "", "configExists": False, "enabled": False, "error": "",
            "stagesOff": True, "modes": {}, "hasVerifyCommands": False, "job": "missing",
            "declined": False, "builds": sys.platform != "win32",
            "action": "offer"})
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertFalse((self.tmp / "machine").exists())

    def test_a_no_is_remembered_and_can_be_forgotten(self):
        self.install()
        self.run_setup("factory", str(self.proj), "--decline")
        out = self.factory()
        self.assertEqual((out["declined"], out["action"]), (True, "none"))
        self.install()
        self.assertTrue(self.factory()["declined"], "an install keeps the no")
        self.run_setup("factory", str(self.proj), "--undecline")
        self.assertEqual(self.factory()["action"], "offer")
        lock = (self.proj / ".claude/backlog-helpers.lock.json").read_text()
        self.run_setup("factory", str(self.proj), "--undecline")
        self.assertEqual((self.proj / ".claude/backlog-helpers.lock.json").read_text(), lock)
        self.assertNotEqual(self.run_setup("factory", str(self.proj), check=False).returncode, 0)

    def test_a_config_switched_off_with_no_job_is_offered(self):
        self.install()
        self.config(enabled=False)
        out = self.factory()
        self.assertEqual((out["configExists"], out["action"]), (True, "offer"))
        self.assertIn("docs/backlog/factory/config.json", self.inspect()["uncommitted"])
        self.assertIn("docs/backlog/factory/.gitignore", self.inspect()["uncommitted"])

    def test_on_with_no_job_here_may_run_elsewhere(self):
        self.install()
        self.config(enabled=True)
        self.assertEqual(self.factory()["action"], "elsewhere")
        self.run_setup("factory", str(self.proj), "--decline")
        self.assertEqual(self.factory()["action"], "none")

    def test_a_current_job_needs_nothing_and_an_outdated_one_is_installed_again(self):
        self.install()
        self.config(enabled=True)
        self.job()
        out = self.factory()
        self.assertEqual((out["job"], out["enabled"], out["action"]), ("current", True, "none"))
        self.config(enabled=False)
        self.assertEqual(self.factory()["action"], "none", "switched off by the operator")
        self.config(tickMinutes=25)
        self.run_setup("factory", str(self.proj), "--decline")
        out = self.factory()
        self.assertEqual((out["job"], out["action"]), ("outdated", "reinstall"))

    def test_a_damaged_config_is_to_be_fixed(self):
        self.install()
        self.config(enabled=False)
        (self.proj / "docs/backlog/factory/config.json").write_text("{")
        out = self.factory()
        self.assertEqual(out["action"], "fix")
        self.assertIn("not valid JSON", out["error"])
        self.assertFalse(self.inspect()["nothingToDo"])

    def test_the_stages_and_the_commands_are_read(self):
        self.install()
        self.config(enabled=False)
        path = self.proj / "docs/backlog/factory/config.json"
        cfg = json.loads(path.read_text())
        cfg["stages"]["groom"]["mode"] = "report"
        cfg["stages"]["verify"]["commands"] = [{"name": "tests", "run": "true",
                                                "timeoutSeconds": 60}]
        path.write_text(json.dumps(cfg))
        out = self.factory()
        self.assertEqual((out["error"], out["stagesOff"], out["hasVerifyCommands"]),
                         ("", False, True))
        self.assertEqual(out["modes"], {"groom": "report"})

    @unittest.skipIf(sys.platform == "win32", "asks a Mac that is made to look like Linux")
    def test_another_system_says_so_and_loads_nothing_it_lacks(self):
        self.install()
        self.platform = "linux"
        out = self.factory()
        self.assertEqual((out["supported"], out["action"]), (False, "none"))
        self.assertIn("only on a Mac or a Windows PC", out["reason"])

    def test_a_linked_worktree_is_not_a_place_for_it(self):
        self.install()
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "setup")
        self.git("worktree", "add", "-q", "--detach", str(self.tmp / "linked"))
        self.proj = self.tmp / "linked"
        self.assertIn("linked git worktree", self.factory()["reason"])

    def test_a_backlog_elsewhere_in_the_repository(self):
        profile = self.proj / ".claude/backlog-helpers.yml"
        profile.parent.mkdir()
        profile.write_text('backlog:\n  path: "app/docs/backlog/product-backlog.json"\n')
        self.assertIn("top level", self.factory()["reason"])

    def test_a_project_that_holds_the_plugin_itself(self):
        inner = self.proj / "tools/plugin"
        inner.parent.mkdir()
        shutil.move(str(self.repo), str(inner))
        self.repo = inner
        out = self.factory()
        self.assertEqual((out["supported"], out["action"]), (False, "none"))
        self.assertIn("separate clone", out["reason"])
        self.install()
        self.job()
        out = self.factory()
        self.assertEqual((out["supported"], out["job"]), (True, "current"))
        self.config(tickMinutes=25)
        out = self.factory()
        self.assertEqual((out["supported"], out["job"], out["action"]),
                         (False, "outdated", "none"), "an install would pin the inner copy")


class SkillTextTest(unittest.TestCase):
    """What SKILL.md tells a session to run and to propose."""
    TEXT = (ROOT / "skills/backlog-setup/SKILL.md").read_text(encoding="utf-8")
    SCRIPTS = ROOT / "skills/new-product-backlog/scripts"

    def step_8(self):
        return self.TEXT.split("## Step 8:")[1].split("## Step 9:")[0]

    def starting_set(self):
        block = re.search(r"```json\n\s*(\{.*?\})\n\s*```", self.step_8(), re.S)
        return json.loads(block.group(1))

    def test_every_factory_command_exists(self):
        used = set(re.findall(r'(?:"<cli>"|`)\s?factory ([a-z-]+)', self.TEXT))
        self.assertLessEqual({"config", "disable", "enable", "launchd", "doctor", "stop"}, used)
        shown = subprocess.run([sys.executable, str(self.SCRIPTS / "backlog.py"), "factory", "-h"],
                               capture_output=True, text=True, check=True).stdout
        known = set(re.search(r"\{([a-z,\s-]+)\}", shown).group(1).split(","))
        self.assertLessEqual(used, known)

    def test_the_starting_set_is_the_readmes_first_pilot(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        pilot = readme.split("The value of `stages` for a first pilot")[1]
        pilot = json.loads(re.search(r"```json\n(\{.*?\})\n```", pilot, re.S).group(1))
        self.assertEqual(self.starting_set(), {name: s["mode"] for name, s in pilot.items()})

    def test_the_starting_set_is_valid_and_builds_nothing(self):
        modes = self.starting_set()
        self.assertFalse({"build", "merge"} & set(modes))
        code = ("import copy, json, sys; sys.path.insert(0, sys.argv[1])\n"
                "import factory_store as store\n"
                "cfg = copy.deepcopy(store.DEFAULT_CONFIG)\n"
                "for name, mode in json.loads(sys.argv[2]).items():\n"
                "    cfg['stages'][name]['mode'] = mode\n"
                "print(json.dumps(store.validate_config(cfg)))")
        out = subprocess.run([sys.executable, "-c", code, str(self.SCRIPTS), json.dumps(modes)],
                             capture_output=True, text=True, check=True).stdout
        self.assertIn(json.loads(out), ([], None))

    def test_every_action_of_inspect_is_in_the_skill(self):
        for action in ("none", "fix", "reinstall", "elsewhere", "offer"):
            self.assertIn(f"\n| `{action}` | ", self.step_8())

    def test_the_login_is_checked_before_a_job_is_installed(self):
        step = self.step_8()
        probe = step.index('factory doctor "<store>" --probe\n')
        job = step.index('factory launchd "<store>" install\n')
        on = step.index('factory enable "<store>"\n')
        self.assertLess(probe, job)
        self.assertLess(job, on)


if __name__ == "__main__":
    unittest.main()
