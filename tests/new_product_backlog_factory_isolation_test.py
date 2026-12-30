"""A whole factory day beside another session's work: selection, a groom, a
triage, the operator's review, the questions and screen runs, one decision
answered through each surface (the CLI, the editor's server, a Telegram
press) and every commit they make never touch another session's staged,
unstaged or untracked files. The groom's and the questions run's plain words
go with it: what is well-formed reaches the row, the brief, the cards the
status sends and the build's input, and one part that is not is left out by
itself. Then the same item goes on through build (the
fake runner commits in the build's copy), verify (real commands, in the
sandbox), review, the push to a local bare remote, the pull request (a fake
gh), a merge the fake reports, the item shipped, and local main brought up
to date by a merge: the other session's files stay as they were, every path
the launcher's commits touch is one the factory owns, and the only ref the
launcher pushes is the item's factory/ branch. A second walk takes the same
item through a full build (the fake runner plays the four roles), verify,
review, the pull request with its note for the instruction file, and the
merge. A third walk switches stages.build.instructions to `edit`: the build
edits CLAUDE.md beside its code change, the review runs in a checkout that
holds the base's CLAUDE.md and is shown the edit in its diff, the review
writes an ask with one part that is not well-formed, which is left out while
the rest reaches the row and opens the pull request's text, the pull
request names the file, and local main is brought up with the edit. A fourth
walk takes an item that makes a new screen: triage's card leads to a drawing,
the drawing waits for the operator through every tick, is changed on the
command line and drawn again, and is approved in the tab; the build and the
review get it, a small difference makes the merge the operator's, and the
note of their send-back reaches every later build and review. The last walk
is the weekly note's: runs fail twice in two ways, a Monday comes and one run
writes a note, one suggestion is added in the tab and selected the next day,
the other is turned down on the command line, and the second Monday is quiet.
Two walks merge by risk, with a stand-in for GitHub that really merges into the
bare remote: a hands-free project ships a change rated high and asks nothing,
and at medium a second change is put on the new main and waits for the first
one's release.

A fake runner answers every run; no real run is ever started, gh is a fake
(BACKLOG_FACTORY_GH_BINARY), the remote is a local bare repository whose
GitHub name is given by patching factory_git.remote_slug, Telegram is a
local fake, and the machine folder, the work and temporary roots and HOME
are temporary."""
import copy
import functools
import http.client
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
SCRIPTS = TESTS.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(TESTS))

# A test process can never start the real claude or reach Telegram: see
# factory_runner.NO_REAL_RUNS_ENV.
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import backlog  # noqa: E402
import core  # noqa: E402
import factory  # noqa: E402
import factory_asks as asks  # noqa: E402
import factory_build as build  # noqa: E402
import factory_decisions as decisions  # noqa: E402
import factory_events as events  # noqa: E402
import factory_git as fgit  # noqa: E402
import factory_intake as intake  # noqa: E402
import factory_machine as machine  # noqa: E402
import factory_mock  # noqa: E402
import factory_note  # noqa: E402
import factory_notify as notify  # noqa: E402
import factory_questions as questions  # noqa: E402
import factory_review as review  # noqa: E402
import factory_stages as stages  # noqa: E402
import factory_steps  # noqa: E402
import factory_settings  # noqa: E402
import factory_store as store  # noqa: E402
import factory_telegram as telegram  # noqa: E402
import factory_wireframe as wireframe  # noqa: E402
import gitsync  # noqa: E402
import prioritize  # noqa: E402
import server  # noqa: E402
from fake_telegram import FakeTelegram, TOKEN  # noqa: E402
from support import (SANDBOXED, allow_builds, fake_gh, gh_calls, home_env,  # noqa: E402
                     planned_gh, requires_commands, temporary_work_dir, unix_lines)

setUpModule, tearDownModule = allow_builds()
unix_lines()

DAY = datetime(2026, 12, 18, 0, 5, 0, tzinfo=timezone.utc)
SCORES = ("selfContained", "narrow", "unambiguous", "checkable")


def good(structured):
    return {"exitCode": 0, "timedOut": False, "durationMs": 5, "error": None, "stderr": "",
            "result": {"type": "result", "subtype": "success", "is_error": False,
                       "result": "done", "total_cost_usd": 0.01, "modelUsage": {}},
            "structured": structured, "denials": [], "meter": None, "firstMeter": None,
            "violation": None, "tooLarge": False}


GROOM = {"verdict": "stands", "summary": "Still needed.",
         "evidence": [{"kind": "file", "ref": "src/app.py", "note": "nothing here yet"}],
         "brief": {"acceptance": ["It works."], "notInScope": ["Other things."],
                   "paths": ["src/app.py"], "check": "Run it.", "size": "small"},
         # Its reason is two lines, so it is not well-formed: it is left out by itself.
         "ask": {"proposes": "Give the chart its own colours.", "why": "Two\nlines."}}
# unambiguous 1: the route is needs-decisions, so an accepted card goes to questions.
TRIAGE = {"scores": dict({k: 2 for k in SCORES}, unambiguous=1),
          "reasons": {k: f"{k} holds." for k in SCORES},
          "evaluated": True, "couldNotCheck": [], "questions": [], "taskType": "feature",
          "complexity": "simple", "screens": "none"}


def entry(n, kind="open"):
    return {"id": f"E{n}", "question": f"Which way does part {n} of the chart work?",
            "kind": kind, "why": f"Part {n} decides what the chart shows.",
            "options": [{"key": "a", "label": f"Way {n}a", "leadsTo": "The build does a."},
                        {"key": "b", "label": f"Way {n}b", "leadsTo": "The build does b."}],
            "recommended": "a", "detail": f"chart.part_{n}()",
            "says": f"Part {n} of the chart works way {n}a.", "notice": "user"}


# Three questions for the operator, one assumption, one answered from a file. The
# second's exact meaning is one character too long: it is left out by itself.
QUESTIONS = {"entries": [entry(1), dict(entry(2), detail="x" * (core.DETAIL_MAX + 1)), entry(3),
                         entry(4, "assumption"),
                         {"id": "E5", "question": "Where does the chart live?",
                          "kind": "answered", "answer": "In the app module.",
                          "source": {"kind": "file", "ref": "src/app.py"}}]}
SCREEN = {"verdicts": [{"id": f"E{n}", "verdict": "ask", "reason": "It decides the build."}
                       for n in (1, 2, 3)]
          + [{"id": "E4", "verdict": "assume", "reason": "The conventions settle it."}]}
REVIEW = {"verdict": "pass",
          "acceptance": [{"criterion": "It works.", "status": "met", "where": "src/chart.py"}],
          "findings": [], "reason": "The change does what the item asks and nothing else."}
GROOM_ASKED = factory_steps.schema(stages.GROOM_SCHEMA, store.DEFAULT_CONFIG)
RESULTS = {id(stages.GROOM_SCHEMA): GROOM, id(questions.QUESTIONS_SCHEMA): QUESTIONS,
           id(questions.SCREEN_SCHEMA): SCREEN}


def is_review(schema) -> bool:
    """Whether a run with this result schema is a review's. Its schema is a
    new object while a run is asked what it noticed, or to rate the risk."""
    return isinstance(schema, dict) and dict(
        review.REVIEW_SCHEMA["properties"], noticed=0, risk=0) == dict(
        schema.get("properties", {}), noticed=0, risk=0)


BUILT = {"outcome": "built", "summary": "Added the chart's colours.",
         "choices": [{"question": "Where?", "choice": "src/chart.py", "why": "The convention."}],
         "checks": [{"command": "test -f src/chart.py", "passed": True}], "followUps": []}
# A full build, as its run's own record shows it: the roles in the order they ran.
PLAY = ("explorer", "architect", "implementer", "reviewer", "implementer", "reviewer")
NOTE = {"file": "CLAUDE.md", "text": "The chart colours have one owner: the charts module."}


def full_surfaces():
    """One answer for each fixed kind: one changed, one left out, the rest not impacted."""
    out = []
    for kind in core.SURFACE_FIXED_KINDS:
        entry = {"kind": kind, "name": f"the {kind} here", "status": "not-impacted"}
        if kind == "callers":
            entry.update(status="changed", paths=["src/chart.py"])
        if kind == "docs":
            entry.update(name="the README", status="left-out",
                         why="No page describes the chart yet.")
        out.append(entry)
    return out


# The third walk: the project's instruction file at the base, and the line a
# build adds to it beside its code change.
BASE_NOTES = "# Notes for agents\n\nThe app starts in src/app.py.\n"
EDIT_LINE = "The chart's colours live in src/chart.py.\n"
# What that walk's review writes for the person who merges: a point about the
# edit (a concern the review is told of), one of its own, and one that is not
# well-formed (a title of two lines), which code leaves out by itself.
ASK = {"changed": "The charts now use red and blue.",
       "points": [
           {"about": "instructions", "level": "know",
            "title": "It adds one line to the project's notes for agents."},
           {"about": "own", "level": "look", "title": "Red and blue may be hard to tell apart.",
            "text": "Open a chart and look before you merge."},
           {"about": "own", "level": "know", "title": "Two\nlines."}]}

# The fourth walk: what the run that draws the new screen gives, every time.
DRAWING = {
    "headline": "Password reset: one new screen",
    "changes": "Somebody who forgot a password can ask for a new one.",
    "why": "One field is all it needs.",
    "considered": "A box on top of the sign-in page: it hides the error text.",
    "screens": [{
        "name": "Reset password", "state": "new", "reach": "The link under the sign-in form.",
        "file": "src/app.py",
        "areas": [{"place": "main", "parts": [
            {"kind": "heading", "label": "Reset your password", "new": True},
            {"kind": "field", "label": "Email", "new": True},
            {"kind": "button", "label": "Send link", "new": True, "beside": True,
             "does": "Sends the email and says so."}]}],
        "states": [{"when": "No account", "shows": "The same message, so nobody learns more."}]}]}

# The sixth walk: a page the check refuses, then one it takes.
MOCK_BAD = "<h1>Reset</h1><script>alert(1)</script>"
MOCK_GOOD = ("<!doctype html><style>.card{padding:24px}</style><main class=\"card\">"
             "<h1>Reset your password</h1><p>Grey card, wide margins</p>"
             "<button>Send link</button></main>")

SLUG = "o/r"
OTHER_COMMIT = "the other session's own commit"
URL = "https://github.com/o/r/pull/5"
# The bare remote's pre-receive hook: every ref a push asks to update, one
# line each, "<old> <new> <ref>". The test's own changes to the remote are
# made with update-ref inside it, which runs no hook.
PRE_RECEIVE = """#!/bin/sh
cat >> "$(dirname "$0")/../pushed.log"
"""


# A gh that keeps pull requests and runs in a file (its STATE) and merges into
# the bare remote as GitHub does: a squash on top of main, refused when main is
# not what the branch was built on, and one run started by it.
LIVING_GH = """#!{python}
import json, subprocess, sys
STATE, REMOTE, URL = {state!r}, {remote!r}, "https://github.com/o/r/pull/"
args = sys.argv[1:]
data = sys.stdin.read() if "--body-file" in args else ""
with open(STATE) as f:
    state = json.load(f)
def git(*a):
    return subprocess.run(["git", "-c", "user.name=GitHub", "-c", "user.email=g@example.invalid",
                           "--git-dir", REMOTE, *a], capture_output=True, text=True,
                          check=True).stdout.strip()
def after(name):
    return args[args.index(name) + 1]
state["calls"].append(args)
key, out = " ".join(args[:2]), ""
if key == "pr list":
    out = json.dumps([{{"number": int(n), "url": URL + n, "isCrossRepository": False}}
                      for n, pr in state["prs"].items()
                      if pr["branch"] == after("--head") and pr["state"] == "OPEN"])
elif key == "pr create":
    n = str(len(state["prs"]) + 5)
    state["prs"][n] = {{"branch": after("--head"), "state": "OPEN", "title": after("--title"),
                       "body": data}}
    out = URL + n
elif key == "pr edit":
    state["prs"][args[2]].update(title=after("--title"), body=data)
elif key == "pr view":
    pr = state["prs"][args[2]]
    head = pr.get("head") or git("rev-parse", "refs/heads/" + pr["branch"])
    out = json.dumps({{
        "state": pr["state"], "mergeable": "MERGEABLE", "headRefOid": head, "baseRefName": "main",
        "baseRefOid": git("rev-parse", "refs/heads/main"), "isCrossRepository": False,
        "isDraft": False, "url": URL + args[2],
        "mergeCommit": {{"oid": pr["merged"]}} if pr.get("merged") else None,
        "statusCheckRollup": [{{"__typename": "CheckRun", "name": "tests",
            "status": "COMPLETED" if state["checked"] else "IN_PROGRESS",
            "conclusion": "SUCCESS" if state["checked"] else ""}}]}})
elif key == "pr merge":
    pr = state["prs"][args[2]]
    head, main = git("rev-parse", "refs/heads/" + pr["branch"]), git("rev-parse", "refs/heads/main")
    if after("--match-head-commit") != head or git("merge-base", head, main) != main:
        sys.exit("the branch is not on top of main")
    squash = git("commit-tree", head + "^{{tree}}", "-p", main, "-m", pr["title"])
    git("update-ref", "refs/heads/main", squash, main)
    pr.update(state="MERGED", head=head, merged=squash)
    if state["deploys"]:
        state["runs"].insert(0, {{"databaseId": 100 + len(state["runs"]), "workflowDatabaseId": 1,
            "workflowName": "Deploy", "status": "in_progress", "conclusion": "",
            "headSha": squash, "createdAt": state["now"]}})
elif key == "run list":
    out = json.dumps(state["runs"])
else:
    sys.exit("not known here: " + key)
with open(STATE, "w") as f:
    json.dump(state, f)
print(out)
"""


def fenced(value, keys=("why", "leadsTo", "summary", "check", "reason", "note", "changed", "title",
                        "text", "selfContained")):
    """`value` with a code fence at the end of each text under one of `keys`."""
    if isinstance(value, list):
        return [fenced(v, keys) for v in value]
    if isinstance(value, dict):
        return {k: v + " ```x```" if k in keys and isinstance(v, str) else fenced(v, keys)
                for k, v in value.items()}
    return value


class FullDayIsolationTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        tmp = Path(self._dir.name).resolve()
        self._env = {k: os.environ.get(k) for k in (machine.ENV, "HOME", "USERPROFILE")}
        os.environ[machine.ENV] = str(tmp / "machine")
        temporary_work_dir(self)     # every test that ticks: never the real work folders
        (tmp / "home").mkdir()
        os.environ.update(home_env(tmp / "home"))
        self.root = tmp / "repo"
        (self.root / "src").mkdir(parents=True)
        (self.root / "src" / "app.py").write_text("print('app')\n")
        self.path = self.root / "docs" / "backlog" / "product-backlog.json"
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "factory@example.com")
        self.git("config", "user.name", "Factory Test")
        self.git("config", "commit.gpgsign", "false")
        self.runs = []
        self.fenced = None      # a number: every run's texts hold a code fence, and how many did
        self.edit_instructions = False      # the third walk: the build edits CLAUDE.md too
        self.noticed = {}                   # what a build and a review run noticed, by who
        self.grooms = {}                    # a groom's result for an item, by its name
        self.review_saw = None              # what that walk's review run found in its checkout
        self.build_saw = None               # the last build run's input
        self.chart = "COLOURS = ('red', 'blue')\n"      # what a build run writes
        # The fourth walk: triage's result, each drawing run's input, and what
        # the review adds to its usual result.
        self.triage, self.drawings, self.review_adds = TRIAGE, [], None
        # The sixth walk: each mock run's input, the page the next one gives,
        # and what the last build found in its copy.
        self.mocks, self.mock_page, self.build_page = [], MOCK_GOOD, None
        # The weekly note's walk: the results the next runs give, and the signs
        # each note run was given.
        self.failing, self.signs = [], []
        # The walks that merge by risk: what the next reviews give, each review's
        # input, and the file a build writes for an item, by its name.
        self.reviews, self.reviewed, self.writes = [], [], {}
        core.init(self.path)
        data = core.load(self.path)
        for name, priority in (("Export the report", "high"), ("Fix the chart colours", "critical")):
            core.add_item(data, name=name, description=f"{name}. Details.", priority=priority)
        core.save(self.path, data)
        cfg = store.load_config(self.path)
        cfg.update(enabled=True, probe=dict(cfg["probe"], enabled=False))
        cfg["stages"]["select"].update(mode="on", perDay=1)
        cfg["stages"]["groom"]["mode"] = "on"
        cfg["stages"]["triage"]["mode"] = "report"
        cfg["stages"]["questions"]["mode"] = "on"
        store.save_config(self.path, cfg)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        # origin: a local bare repository holding the base. The launcher
        # never pushes main, so the remote's main stays the base until the
        # pull request is merged "on GitHub".
        self.remote = tmp / "remote.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.remote)],
                       check=True, capture_output=True, timeout=30)
        self.git("remote", "add", "origin", str(self.remote))
        self.git("push", "-q", "origin", "main")
        self.git("fetch", "-q", "origin")
        # Another session's work in the same tree.
        (self.root / "other_staged.txt").write_text("staged by another session\n")
        self.git("add", "other_staged.txt")
        (self.root / "src" / "app.py").write_text("print('app')\n# unstaged edit\n")
        (self.root / "scratch.txt").write_text("untracked\n")
        self.other = self.other_session()

    def tearDown(self):
        for key, value in self._env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._dir.cleanup()

    def git(self, *args):
        r = subprocess.run(["git", "-C", str(self.root), *args], capture_output=True,
                           text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def other_session(self):
        return (self.git("status", "--porcelain", "--", "other_staged.txt", "src/app.py",
                         "scratch.txt"),
                self.git("diff", "--cached", "--name-only"),
                self.git("diff", "--", "src/app.py"),
                (self.root / "other_staged.txt").read_text(),
                (self.root / "scratch.txt").read_text())

    def runner(self, spec, on_start=None, on_heartbeat=None):
        done = self.answered(spec)
        if self.fenced is not None:
            done["structured"] = fenced(done["structured"])
            self.assertIn("```", json.dumps(done["structured"]))
            self.fenced += 1
        return done

    def answered(self, spec):
        self.runs.append(Path(spec["resultPath"]).parent.name)
        if spec.get("tools") == build.TOOLS:
            return self.build_run(spec)
        if spec.get("tools") == build.TOOLS_FULL:
            return self.full_build_run(spec)
        if self.edit_instructions and is_review(spec.get("jsonSchema")):
            return self.review_run(spec)
        schema = spec.get("jsonSchema")
        if schema == GROOM_ASKED:               # the groom's, with the operator's steps in it
            schema = stages.GROOM_SCHEMA
        if schema is wireframe.WIREFRAME_SCHEMA:
            self.drawings.append(self.given(spec))
            return good(copy.deepcopy(DRAWING))
        if schema is factory_note.NOTE_SCHEMA:
            return good(self.suggested(self.given(spec)["signs"]))
        if self.failing:                    # the weekly note's walk: nothing usable
            return good(self.failing.pop(0))
        if schema is wireframe.MOCK_SCHEMA:
            self.mocks.append(self.given(spec))
            self.assertEqual(spec["tools"], "Read,Grep,Glob")
            return good({"page": self.mock_page})
        if self.review_adds is not None and is_review(schema):
            self.review_saw = {"input": self.given(spec)}
            return good(dict(copy.deepcopy(REVIEW), **copy.deepcopy(self.review_adds)))
        if is_review(schema) and self.reviews:
            self.reviewed.append(self.given(spec))
            return good(dict(copy.deepcopy(REVIEW), **self.reviews.pop(0)))
        if is_review(schema):
            return good(dict(copy.deepcopy(REVIEW), **self.noticed.get("review", {})))
        if schema is stages.GROOM_SCHEMA and self.grooms:
            return good(copy.deepcopy(self.grooms.get(self.given(spec)["item"]["name"], GROOM)))
        return good(copy.deepcopy(RESULTS.get(id(schema), self.triage)))

    def suggested(self, signs):
        """A note run's answer: one suggestion for each sign, the first about
        the project, and one about nothing, which is dropped."""
        self.signs.append(signs)
        return {"suggestions": [
            {"sign": "S1", "about": "project", "keeps": "The check stops at one thing.",
             "do": "Say it in the notes.", "name": "Say it in the notes",
             "description": "Write it down in the project's notes."},
            {"sign": "S2", "about": "factory", "keeps": "The sizing stops too.", "do": "Mend it."},
            {"sign": "S9", "about": "factory", "keeps": "Nothing.", "do": "Nothing."}]}

    @staticmethod
    def given(spec):
        """What the launcher gave a run: the input.json of its run folder."""
        path = Path(spec["resultPath"]).parent / "input.json"
        return json.loads(path.read_text(encoding="utf-8"))

    def build_run(self, spec):
        """A build, as a model would make it: a new file committed in the
        build's own copy, with the author the run was given."""
        repo = Path(spec["cwd"])
        self.assertFalse(str(repo).startswith(str(self.root)), repo)
        env = dict(os.environ, **spec["extraEnv"])
        self.build_saw = json.loads(Path(spec["inputCopy"]).read_text(encoding="utf-8"))
        page = repo / ".factory" / "mock.html"
        self.build_page = page.read_text(encoding="utf-8") if page.exists() else None
        paths = [self.writes.get(self.build_saw["item"]["name"], "src/chart.py")]
        file = repo / paths[0]
        # Built on the last build's commit: the file is there, and something is added.
        again = file.exists() and file.read_text() == self.chart
        file.write_text(self.chart + ("LEGEND = COLOURS\n" if again else ""))
        if self.edit_instructions:
            # The build keeps the instruction file true: one fact, added to
            # the file the base already holds.
            with (repo / "CLAUDE.md").open("a", encoding="utf-8") as notes:
                notes.write(EDIT_LINE)
            paths.append("CLAUDE.md")
        for args in (("add", "--", *paths), ("commit", "-q", "-m", "chart colours")):
            done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                                  text=True, env=env, timeout=30)
            self.assertEqual(done.returncode, 0, done.stderr)
        return good(dict(copy.deepcopy(BUILT), **self.noticed.get("build", {})))

    def full_build_run(self, spec):
        """A full build as its run leaves it: the same commit, the roles the
        run's own record shows, one result line, one model on the bill, and
        the two result fields. What the run was given is kept for the test."""
        self.full_spec = copy.deepcopy(spec)
        self.roles_given = json.loads(Path(spec["agentsFile"]).read_text())
        self.settings_given = json.loads(Path(spec["settings"]).read_text())
        done = self.build_run(spec)
        done["structured"].update(surfaces=full_surfaces(), docNotes=[dict(NOTE)])
        done.update(tasks=[{"type": role, "backgrounded": False, "depth": 1,
                            "taskType": "local_agent"} for role in PLAY],
                    tasksCut=False, resultLines=1, shellTasks=0,
                    subagentStats={"spawned": len(PLAY), "started_in_background": 0,
                                   "max_depth": 1,
                                   "by_type": {role: PLAY.count(role) for role in set(PLAY)}})
        done["result"]["modelUsage"] = {"claude-sonnet-5-5": {"costUSD": 0.01}}
        return done

    def review_run(self, spec):
        """A review that passes and finds every added instruction line plain.
        What its checkout held when the run started is kept for the test: the
        instruction file a run there would load, a file of the change, the
        diff it is shown and its input."""
        checkout = Path(spec["cwd"])
        self.review_saw = {
            "notes": (checkout / "CLAUDE.md").read_text(encoding="utf-8"),
            "chart": (checkout / "src" / "chart.py").read_text(encoding="utf-8"),
            "diff": (checkout / review.DIFF_FILE).read_text(encoding="utf-8"),
            "input": json.loads(Path(spec["inputCopy"]).read_text(encoding="utf-8"))}
        return good(dict(copy.deepcopy(REVIEW), notPlain=[], ask=copy.deepcopy(ASK)))

    def tick(self, now):
        result = factory.tick(self.path, runner=self.runner, now=now)
        self.assertEqual(self.other_session(), self.other, f"after the tick at {now}")
        return result

    def touched(self, since):
        """Every path the commits after `since` on local main's own line
        touched: the first-parent commits that are not merges and not the
        other session's own (OTHER_COMMIT). A merge of origin/main, and what
        it brought, the execution test checks on their own."""
        out = self.git("log", "--first-parent", "--no-merges", "--invert-grep",
                       f"--grep=^{OTHER_COMMIT}$", "--format=", "--name-only", f"{since}..HEAD")
        return {line for line in out.splitlines() if line}

    def stage_of(self, item_id):
        return (core.get_item(core.load(self.path), item_id).get("factory") or {}).get("stage")

    def row(self, item_id):
        return core.get_item(core.load(self.path), item_id)["factory"]

    def entry(self, item_id, now):
        """The item's entry on the board, and the status it is in, as the
        editor's server sends them at `now`."""
        status = json.loads(json.dumps(factory.status(self.path, now=now)))
        found = [e for stage in status["board"].values() for e in stage if e["id"] == item_id]
        self.assertEqual(len(found), 1)
        return found[0], status

    def last_event(self, kind):
        return [e for e in events.recent(self.path, 200) if e["type"] == kind][-1]

    def decision(self, item_id, qn):
        return next(d for d in self.row(item_id)["decisions"] if d["id"] == qn)

    def assert_owned(self, since, what):
        """Another session's files are as they were, and every path the
        commits after `since` touched is one the factory owns."""
        self.assertEqual(self.other_session(), self.other, what)
        owned = {Path(p).resolve().relative_to(self.root).as_posix()
                 for p in prioritize.owned_paths(self.path)}
        touched = self.touched(since)
        self.assertTrue(touched, what)
        self.assertLessEqual(touched, owned, what)
        for name in ("other_staged.txt", "src/app.py", "scratch.txt"):
            self.assertNotIn(name, touched, what)

    def answer_by_cli(self, item_id, qn, option):
        """`factory decide` as the operator types it: the CLI's own function,
        with its lock and its commit."""
        out = io.StringIO()
        with redirect_stdout(out):
            code = backlog.main(["factory", "decide", str(self.path), item_id, qn,
                                 "--option", option])
        self.assertEqual(code, 0, out.getvalue())

    def answer_by_server(self, item_id, qn, option):
        """The Decisions tab's answer."""
        self.post("/api/factory/decide", {"id": item_id, "decision": qn, "option": option,
                                          "since": self.row(item_id)["stageSince"]})

    def answer_by_telegram(self, item_id, qn, option):
        """A press of the decision's button, handled by telegram.handle as the
        reader handles it, against the local fake."""
        fake = FakeTelegram()
        self.addCleanup(fake.stop)
        secret = {"version": 1, "token": TOKEN, "senderId": 4242, "chatId": 4242,
                  "botUsername": "factory_test_bot", "api": fake.api}
        telegram.save_secret(secret)
        telegram.register(self.path)
        data = telegram.button_data(store.project_key(self.path)[:8], item_id, qn, option,
                                    decisions.digest(self.decision(item_id, qn))[:8])
        sent = telegram.call(secret, "sendMessage", {
            "chat_id": 4242, "text": f"{item_id} {qn}",
            "reply_markup": {"inline_keyboard": [[{"text": option, "callback_data": data}]]}})
        update = {"update_id": 1, "callback_query": {
            "id": "cq-1", "from": {"id": 4242, "is_bot": False, "first_name": "Operator"},
            "message": {"message_id": sent["message_id"], "chat": {"id": 4242, "type": "private"},
                        "date": 0, "text": f"{item_id} {qn}"},
            "chat_instance": "1", "data": data}}
        handled = telegram.handle(secret, update, store.now_utc())
        self.assertEqual(handled["press"], "answered", (handled, fake.answers))
        self.assertEqual(len(fake.edits), 1)

    def test_a_whole_day_leaves_another_sessions_files_alone(self):
        self.walk_to_build()

    def post(self, route, body, key="settled"):
        """One action in the tab: the server's route, with a real committer,
        flushed as the editor flushes it. Returns settled, or the
        answer's `key`."""
        committer = gitsync.Committer(self.path.parent, prioritize.owned_paths(self.path),
                                      delay=3600)
        handler = server.make_handler(self.path, root=self.root, committer=committer)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{httpd.server_address[1]}{route}"
            request = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                             headers={"Content-Type": "application/json"})
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(request, timeout=30) as reply:
                self.assertEqual(reply.status, 200)
                settled = json.loads(reply.read().decode())[key]
            committer.flush()
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=5)
            committer.close()
        return settled

    def open_mock(self, item_id):
        """(status, headers, text) of the mock page, as the link in the tab
        opens it."""
        handler = server.make_handler(self.path, root=self.root)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        conn = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=30)
        try:
            conn.request("GET", f"/api/factory/mock?id={item_id}")
            reply = conn.getresponse()
            return reply.status, dict(reply.getheaders()), reply.read().decode()
        finally:
            conn.close()
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=5)

    def accept_by_server(self, item_id):
        """The Factory tab's Accept."""
        return self.post("/api/factory/review", {
            "id": item_id, "action": "accept", "since": self.row(item_id)["stageSince"]})

    def test_a_split_and_a_merge_accepted_commit_only_owned_paths(self):
        """A groom that proposes a split, accepted by the CLI, and a merge card
        accepted in the tab: the new rows and the discarded ones are committed
        by explicit path, and another session's files stay as they were."""
        base = self.git("rev-parse", "HEAD").strip()
        split = dict(GROOM, verdict="split", summary="Two things in one.", parts=[
            {"name": "Fix the chart's colours", "description": "The colours."},
            {"name": "Fix the chart's legend", "description": "The legend."}])
        del split["brief"]
        now = DAY
        with mock.patch.dict(RESULTS, {id(stages.GROOM_SCHEMA): split}):
            for _ in range(8):
                self.tick(now)
                now += timedelta(minutes=10)
                if self.stage_of("BL-002") == "decide":
                    break
        self.assertEqual(self.row("BL-002")["review"]["reasons"], ["groom-split"])
        out = io.StringIO()
        with redirect_stdout(out):
            code = backlog.main(["factory", "review", str(self.path), "BL-002", "--accept"])
        self.assertEqual(code, 0, out.getvalue())
        self.assertEqual(out.getvalue(), "BL-002: split into BL-003, BL-004\n")
        self.assertEqual(self.git("log", "-1", "--format=%s"),
                         "chore(backlog): factory: BL-002 split into BL-003 and BL-004\n")
        self.assert_owned(base, "after the split")
        owned = [str(p) for p in prioritize.owned_paths(self.path)]
        self.assertEqual(self.git("status", "--porcelain", "--", *owned), "")

        # A merge card, as the groom would leave one: BL-004 duplicates BL-001.
        mark = self.git("rev-parse", "HEAD").strip()
        data = core.load(self.path)
        item = core.get_item(data, "BL-004")
        mine, near = stages.basis_hashes(item, data)
        core.set_factory(data, "BL-004", {
            "stage": "decide", "stageSince": "2026-12-18T09:00:00Z", "attempts": {},
            "groom": {"at": "2026-12-18T08:00:00Z", "run": "r-g", "verdict": "merge",
                      "summary": "Same work as BL-001.", "applied": False,
                      "pending": {"notes": "Groomed.", "duplicateOf": "BL-001"},
                      "basis": {"item": mine, "neighbours": near, "head": None, "paths": []}},
            "review": {"since": "2026-12-18T09:00:00Z", "reasons": ["groom-merge"]}})
        core.save(self.path, data)
        self.assertEqual(self.accept_by_server("BL-004")["mergedInto"], "BL-001")
        self.assertEqual(core.get_item(core.load(self.path), "BL-004")["status"], "discarded")
        self.assert_owned(mark, "after the merge")
        self.assertEqual(self.git("status", "--porcelain", "--", *owned), "")

    def walk_to_build(self):
        """The front half, from selection to an item at build with its three
        decisions answered. Returns the time of its last tick."""
        base = self.git("rev-parse", "HEAD").strip()
        seen, now = [], DAY
        for _ in range(8):
            self.tick(now)
            seen.append(self.stage_of("BL-002"))
            now += timedelta(minutes=10)
            if seen[-1] == "decide":
                break
        self.assertEqual(self.stage_of("BL-001"), None)          # perDay 1: the critical one
        self.assertIn("triage", seen)                             # groomed, then triaged
        self.assertEqual(seen[-1], "decide")                      # triage report: a card

        # The groom's words: the good one is on the row, the other was left out and
        # counted. The card is triage's, so its headline is code's and stands alone.
        entry = core.get_item(core.load(self.path), "BL-002")["factory"]
        self.assertEqual(entry["groom"]["ask"], {"proposes": GROOM["ask"]["proposes"]})
        self.assertEqual(self.last_event("groomed")["dropped"], 1)
        shown, status = self.entry("BL-002", now)
        self.assertEqual(shown["ask"]["headline"], asks.CARDS["triage-report"]["headline"])
        self.assertEqual(shown["ask"]["accept"],
                         "BL-002 goes on to be built the way you choose below.")
        self.assertIsNone(shown["ask"]["proposes"])
        self.assertEqual(status["alerts"], [])                    # nothing stands in the way
        with core.write_lock(self.path):
            done = intake.review(self.path, "BL-002", "accept", now, "cli",
                                 since=entry["stageSince"])
        factory._commit(self.path.resolve(), [done["line"]])
        self.assertEqual(self.other_session(), self.other, "after the review")
        self.assertEqual(self.stage_of("BL-002"), "questions")     # needs-decisions

        subjects = self.git("log", "--format=%s", f"{base}..HEAD").splitlines()
        self.assertTrue(any("selected" in s for s in subjects), subjects)
        self.assertTrue(any("BL-002" in s and "accept" in s for s in subjects), subjects)
        self.assert_owned(base, "after the review")

        # The questions run, then the screen run: three decisions wait.
        mark = self.git("rev-parse", "HEAD").strip()
        for _ in range(4):
            now += timedelta(minutes=10)
            self.tick(now)
            if (self.row("BL-002").get("questions") or {}).get("screenedAt"):
                break
        self.assertEqual(self.stage_of("BL-002"), "decide")
        self.assertIn("questions", self.runs[-2])
        self.assertIn("screen", self.runs[-1])
        self.assertEqual([d["id"] for d in decisions.open_ones(self.row("BL-002"))],
                         ["Q1", "Q2", "Q3"])
        self.assert_owned(mark, "after the questions and screen runs")

        # The run's plain words, on the row and on the card the status sends.
        row = self.row("BL-002")
        self.assertEqual([d.get("detail") for d in row["decisions"]],
                         ["chart.part_1()", None, "chart.part_3()"])
        self.assertEqual(self.last_event("questions-listed")["dropped"], 1)
        self.assertEqual(json.loads(self.path.read_text())["schemaVersion"],
                         core.AUTONOMY_SCHEMA_VERSION)
        card = self.entry("BL-002", now)[0]["questionsAsk"]
        self.assertEqual(card["headline"], "3 questions need your answer before this can be built")
        self.assertEqual([d["id"] for d in card["open"]], ["Q1", "Q2", "Q3"])
        self.assertTrue(all(d["clock"] and d["waits"].startswith("If you do not answer by ")
                            for d in card["open"]), card["open"])
        self.assertEqual([a["text"] for a in card["user"]], ["Part 4 of the chart works way 4a."])
        self.assertEqual([a["text"] for a in card["engineering"]],
                         ["Where does the chart live? In the app module."])

        # One answer through each surface, each checked on its own commits.
        for qn, option, via, surface in (("Q1", "b", "cli", self.answer_by_cli),
                                         ("Q2", "a", "tab", self.answer_by_server),
                                         ("Q3", "b", "telegram", self.answer_by_telegram)):
            mark = self.git("rev-parse", "HEAD").strip()
            surface("BL-002", qn, option)
            answer = self.decision("BL-002", qn)["answer"]
            self.assertEqual((answer["option"], answer["by"], answer["via"]),
                             (option, "operator", via))
            self.assert_owned(mark, f"after {qn} answered by {surface.__name__}")
            self.assertEqual(self.git("status", "--porcelain", "--",
                                      *map(str, prioritize.owned_paths(self.path))), "",
                             f"{qn}: the answer was committed")

        self.assertEqual(self.stage_of("BL-002"), "build")         # mode on: nothing open
        # The brief holds the exact meaning after each answer, inside the factory's block.
        text = core.get_item(core.load(self.path), "BL-002")["description"]
        lines = [line for line in text.splitlines() if "part" in line and line.startswith("- ")]
        self.assertEqual([line.rpartition(" Detail: ")[2] for line in lines if " Detail: " in line],
                         ["chart.part_1()", "chart.part_3()", "chart.part_4()"])
        self.assertEqual(len(lines), 4)                            # the second has none
        self.assertNotIn("chart.part_", stages.without_brief(text))
        # A stop is one standing state, in the words every surface shows.
        store.set_stop(self.path, "cli")
        self.assertEqual([(a["kind"], a["text"]) for a in self.entry("BL-002", now)[1]["alerts"]],
                         [("stopped", asks.alert("stopped", {"by": "cli"}))])
        store.clear_stop(self.path)
        touched = self.touched(base)
        self.assertIn("docs/backlog/factory/precedents.json", touched)
        self.assert_owned(base, "at the end of the day")
        return now

    # ------------------------------------------------- the execution stages ----

    def remote_refs(self):
        out = subprocess.run(["git", "--git-dir", str(self.remote), "for-each-ref",
                              "--format=%(refname) %(objectname)"], capture_output=True,
                             text=True, check=True, timeout=30).stdout
        return dict(line.split(" ") for line in out.splitlines())

    def pushed_refs(self):
        """Every ref a push to the remote asked to update (the hook's log)."""
        log = self.remote / "pushed.log"
        lines = log.read_text().splitlines() if log.exists() else []
        return [line.split(" ")[2] for line in lines]

    def merge_on_github(self, head, base):
        """GitHub's squash merge of the pull request: a commit on the remote's
        main with the branch's tree, made inside the remote (no push, so the
        hook sees nothing)."""
        def bare(*args):
            return subprocess.run(["git", "-c", "user.name=GitHub",
                                   "-c", "user.email=g@example.invalid",
                                   "--git-dir", str(self.remote), *args],
                                  capture_output=True, text=True, check=True,
                                  timeout=30).stdout.strip()
        squash = bare("commit-tree", f"{head}^{{tree}}", "-p", base,
                      "-m", "BL-002: Fix the chart colours (#5)")
        bare("update-ref", "refs/heads/main", squash, base)
        return squash

    def replan(self, log, plan):
        (Path(log).parent / "plan.json").write_text(json.dumps(plan))

    @staticmethod
    def view(state, head, base):
        return {"out": json.dumps({
            "state": state, "mergeable": "MERGEABLE", "headRefOid": head, "baseRefName": "main",
            "baseRefOid": base, "isCrossRepository": False, "isDraft": False,
            "statusCheckRollup": [{"__typename": "CheckRun", "name": "tests",
                                   "status": "COMPLETED", "conclusion": "SUCCESS"}],
            "url": URL})}

    def exec_tick(self, now, what):
        """One tick, then: the other session's files are as they were and the
        launcher's commits since the last check touched only owned paths."""
        mark = self.git("rev-parse", "HEAD").strip()
        result = self.tick(now)
        if self.touched(mark):            # a merge of origin/main alone touches nothing here
            self.assert_owned(mark, what)
        self.assertEqual(fgit.current_branch(self.root), "main", what)
        return result

    @requires_commands
    def test_the_same_item_goes_on_through_build_verify_review_and_merge(self):
        now = self.walk_to_build()
        base = self.git("rev-parse", "origin/main").strip()
        day_start = self.git("rev-list", "--max-parents=0", "HEAD").strip()
        hook = self.remote / "hooks" / "pre-receive"
        hook.write_text(PRE_RECEIVE)
        hook.chmod(0o755)
        slug = mock.patch.object(fgit, "remote_slug", return_value=SLUG)
        slug.start()
        self.addCleanup(slug.stop)
        log = planned_gh(self, {"pr list": [{"out": "[]"}, {"out": json.dumps(
            [{"number": 5, "url": URL, "isCrossRepository": False}])}],
            "pr create": {"out": URL + "\n"}}, self.path.parent)
        # The operator switches build on, with one verification command; the
        # verification sandbox is on, as it ships.
        cfg = store.load_config(self.path)
        cfg["stages"]["build"]["mode"] = "on"
        cfg["stages"]["verify"]["commands"] = [{
            "name": "chart", "run": "test -f src/chart.py && grep -q COLOURS src/chart.py",
            "timeoutSeconds": 60}]
        self.assertEqual(cfg["stages"]["verify"]["sandbox"], "on")
        store.save_config(self.path, cfg)

        # The build comes across a defect in a file it does not change, and the
        # review across a gap. Each also hands over one that is not usable.
        def entry(kind, name):
            return {"kind": kind, "name": name, "problem": "SECRETPROBLEM of the app.",
                    "where": ["src/app.py"], "seen": "Read.", "whyNot": "Another matter."}
        self.noticed = {
            "build": {"noticed": [entry("defect", "The app prints nothing useful"),
                                  dict(entry("defect", "b"), where=["src/none.py"])]},
            "review": {"noticed": [entry("gap", "No test runs the app"), None]}}

        # Build: the fake run commits in its copy; the launcher collects one
        # commit on the base into the main repository's factory/ branch.
        now += timedelta(minutes=10)
        self.assertEqual(self.exec_tick(now, "after the build")["result"], "ok")
        record = self.row("BL-002")["build"]
        # The build was given the exact meanings beside the questions and answers.
        self.assertEqual([d.get("detail") for d in self.build_saw["decisions"]],
                         ["chart.part_1()", None, "chart.part_3()"])
        self.assertEqual(sorted(a.get("detail", "") for a in self.build_saw["assumptions"]),
                         ["", "chart.part_4()"])
        self.assertFalse({"says", "notice"} & {k for part in ("decisions", "assumptions")
                                               for d in self.build_saw[part] for k in d})
        self.assertEqual(self.stage_of("BL-002"), "verify")
        branch = record["branch"]
        self.assertTrue(branch.startswith("factory/BL-002-"), branch)
        self.assertEqual(record["base"], base)
        self.assertEqual(self.git("rev-parse", "refs/heads/" + branch).strip(), record["head"])
        self.assertEqual(self.git("diff", "--name-only", base, record["head"]).split(),
                         ["src/chart.py"])
        self.assertFalse((self.root / "src" / "chart.py").exists())

        # Verify: the real command, in the sandbox, on a fresh checkout.
        now += timedelta(minutes=10)
        self.assertEqual(self.exec_tick(now, "after verify")["result"], "ok")
        self.assertEqual(self.stage_of("BL-002"), "review")
        checked = self.row("BL-002")["verify"]
        self.assertEqual((checked["passed"], checked["sandbox"], checked["head"]),
                         (True, SANDBOXED, record["head"]))

        # Review: a pass; the item waits at merge with a local record.
        now += timedelta(minutes=10)
        self.assertEqual(self.exec_tick(now, "after the review")["result"], "ok")
        self.assertEqual(self.stage_of("BL-002"), "merge")
        self.assertEqual(self.row("BL-002")["reviewed"]["verdict"], "pass")
        self.assertEqual(self.pushed_refs(), [])

        # The merge step pushes the branch and opens the pull request.
        now += timedelta(minutes=10)
        self.exec_tick(now, "after the pull request was opened")
        pr = self.row("BL-002")["pr"]
        self.assertEqual((pr["state"], pr["number"], pr["url"], pr["head"]),
                         ("open", 5, URL, record["head"]))
        self.assertEqual(self.pushed_refs(), ["refs/heads/" + branch])
        self.assertEqual(self.remote_refs()["refs/heads/" + branch], record["head"])
        self.assertEqual(self.remote_refs()["refs/heads/main"], base)
        self.assertTrue(all("--repo" in c["args"] for c in gh_calls(log)))

        # Open on GitHub, checks passing, the operator's to merge (the route
        # is needs-decisions and merge is off): the launcher only watches.
        self.replan(log, {"pr view": self.view("OPEN", record["head"], base)})
        now += timedelta(minutes=10)
        self.exec_tick(now, "while the pull request is open")
        self.assertEqual(self.stage_of("BL-002"), "merge")
        self.assertNotIn("pr merge", [c["key"] for c in gh_calls(log)])

        # The operator merges it on GitHub. The launcher ships the item; git
        # refuses to merge origin/main while the other session has a file
        # staged, so local main is left as it was and marked behind.
        squash = self.merge_on_github(record["head"], base)
        self.replan(log, {"pr view": self.view("MERGED", record["head"], base)})
        before = self.git("rev-parse", "HEAD").strip()
        now += timedelta(minutes=10)
        self.exec_tick(now, "after the merge on GitHub")
        item = core.get_item(core.load(self.path), "BL-002")
        self.assertEqual((item["status"], item["factory"]["stage"]), ("shipped", "done"))
        self.assertIn(URL, [a.get("url") for a in item["artifacts"]])
        # What was noticed is on the backlog in the same tick, in a commit of
        # its own files, and GitHub was told only how much there was.
        added = [i for i in core.load(self.path)["items"] if "origin" in i]
        self.assertEqual([(i["name"], i["priority"], i["status"]) for i in added],
                         [("The app prints nothing useful", "medium", "new"),
                          ("No test runs the app", "low", "new")])
        self.assertEqual([i["origin"]["from"] for i in added], ["build", "review"])
        self.assertEqual([e["item"] for e in item["factory"]["noticed"]],
                         [i["id"] for i in added])
        self.assertIn(f"{added[0]['id']}, {added[1]['id']} added, noticed in BL-002",
                      self.git("log", "--format=%B", f"{day_start}..HEAD"))
        [created] = [c["args"] for c in gh_calls(log) if c["key"] == "pr create"]
        text = " ".join(created) + "".join(c.get("stdin") or "" for c in gh_calls(log))
        self.assertIn("The factory noticed 2 other things along the way", text)
        for word in ("SECRETPROBLEM", "prints nothing useful", "No test runs"):
            self.assertNotIn(word, text)
        self.assertNotIn("SECRETPROBLEM", self.git("show", record["head"]))
        self.assertEqual(self.git("branch", "--list", branch), "")
        self.assertFalse(store.item_work_dir(self.path, "BL-002").exists())
        self.assertEqual(self.git("rev-parse", "origin/main").strip(), squash)
        behind = store.load_state(self.path)["mainBehind"]
        self.assertEqual(behind["by"], 1)
        self.assertIn("would be overwritten by merge", behind["reason"])   # git's refusal
        self.assertEqual(self.git("rev-list", "--merges", f"{before}..HEAD"), "")
        self.assertFalse((self.root / "src" / "chart.py").exists())

        # The other session commits what it had staged. The next tick merges
        # origin/main into local main; the unstaged edit and the untracked
        # file are left as they were.
        self.git("commit", "-q", "-m", OTHER_COMMIT)
        self.other = self.other_session()
        now += timedelta(minutes=10)
        self.exec_tick(now, "after local main was brought up to date")
        self.assertIsNone(store.load_state(self.path)["mainBehind"])
        merges = self.git("rev-list", "--merges", f"{before}..HEAD").split()
        self.assertEqual(len(merges), 1)
        parents = self.git("rev-list", "--parents", "-n", "1", merges[0]).split()[1:]
        self.assertEqual(parents[1], squash)
        self.assertEqual((self.root / "src" / "chart.py").read_text(),
                         "COLOURS = ('red', 'blue')\n")
        owned = {Path(p).resolve().relative_to(self.root).as_posix()
                 for p in prioritize.owned_paths(self.path)}
        # Local main differs from the remote's only by the factory's own
        # files and the other session's commit.
        apart = set(self.git("diff", "--name-only", squash, "HEAD").split())
        self.assertLessEqual(apart, owned | {"other_staged.txt"})
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=all", "--",
                                  *sorted(owned)), "")

        # Over the whole day: the launcher's commits touched only owned
        # paths, and the one ref it ever pushed is the item's branch.
        self.assert_owned(day_start, "over the whole day")
        self.assertEqual(self.pushed_refs(), ["refs/heads/" + branch])
        self.assertEqual(sorted(self.remote_refs()), ["refs/heads/" + branch, "refs/heads/main"])

    # ------------------------------------------------- merging by risk --------

    def living_gh(self, deploys):
        """LIVING_GH in place for the rest of the test; returns (read, change)
        of its state."""
        slug = mock.patch.object(fgit, "remote_slug", return_value=SLUG)
        slug.start()
        self.addCleanup(slug.stop)
        hook = self.remote / "hooks" / "pre-receive"
        hook.write_text(PRE_RECEIVE)
        hook.chmod(0o755)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name).resolve() / "state.json"
        path.write_text(json.dumps({"prs": {}, "runs": [], "calls": [], "checked": True,
                                    "deploys": deploys, "now": store.iso(DAY)}))
        fake_gh(self, LIVING_GH.format(python=sys.executable, state=str(path),
                                       remote=str(self.remote)))

        def read():
            return json.loads(path.read_text())

        def change(**parts):
            path.write_text(json.dumps(dict(read(), **parts)))
        return read, change

    def walker(self, change):
        """ticks(what, reached): ticks ten minutes apart until reached() is
        true, at most 20. ticks.now is the time of the next one."""
        def ticks(what, reached):
            for _ in range(20):
                change(now=store.iso(ticks.now))
                self.exec_tick(ticks.now, what)
                ticks.now += timedelta(minutes=10)
                if reached():
                    return
            state = store.load_state(self.path)
            self.fail(f"never reached: {what}; {state.get('mergeError')}, {state.get('notNow')}, "
                      f"{events.recent(self.path, 6)}")
        ticks.now = DAY
        return ticks

    @requires_commands
    def test_a_hands_free_project_ships_an_item_and_asks_nothing(self):
        """The settings page's own button fills the project in. The item has a
        question that is hard to undo, its first build is not finished, and
        its change is rated high: it ships, and nobody was asked anything."""
        cfg = store.load_config(self.path)
        with core.write_lock(self.path):
            factory_settings.apply(self.path, [
                {"path": c["path"], "to": c["to"], "was": functools.reduce(
                    lambda part, key: part[key], c["path"], cfg)}
                for c in factory_settings.shown(self.path)["handsFree"]["changes"]]
                + [{"path": ["stages", "verify", "commands"], "was": [], "to": [
                    {"name": "chart", "run": "test -f src/chart.py", "timeoutSeconds": 60}]}])
        read, change = self.living_gh(deploys=False)
        ticks = self.walker(change)
        hard = copy.deepcopy(QUESTIONS)
        hard["entries"][0]["irreversible"] = True
        high = {"level": "high", "why": "The stored colours cannot be brought back."}
        self.reviews = [{"verdict": "escalate", "unfinished": ["The legend keeps the old colours."],
                         "reason": "The legend was left out.", "risk": high}, {"risk": high}]
        asked = []

        def shipped():
            status = json.loads(json.dumps(factory.status(self.path, now=ticks.now)))
            asked.extend(e["id"] for e in status["board"].get("decide", [])
                         if e.get("review") or decisions.open_ones(e))
            asked.extend(a["kind"] for a in status["alerts"] if a["kind"] != "main-behind")
            asked.extend(p["id"] for p in status["prs"] if p["who"] == "operator")
            return core.get_item(core.load(self.path), "BL-002")["status"] == "shipped"

        with mock.patch.dict(RESULTS, {id(questions.QUESTIONS_SCHEMA): hard}):
            ticks("a shipped item", shipped)
        self.assertEqual(asked, [])
        row = self.row("BL-002")
        self.assertEqual([(d["answer"]["by"], d["answer"]["option"]) for d in row["decisions"]],
                         [("factory", "a")] * 3)
        self.assertIs(row["decisions"][0]["reversible"], False)
        self.assertEqual(row["rework"]["count"], 1)             # the unfinished one went back once
        self.assertEqual(len(self.reviewed), 2)
        merged = self.last_event("pr-merged")
        self.assertEqual((merged["by"], merged["risk"]), ("factory", "high"))
        [pull] = read()["prs"].values()
        self.assertEqual(pull["state"], "MERGED")
        self.assertEqual(json.loads(self.path.read_text())["schemaVersion"],
                         core.AUTONOMY_SCHEMA_VERSION)
        text = notify.digest_text("proj", factory.status(self.path, now=ticks.now),
                                  events.recent(self.path, 200), "full")
        self.assertIn("- BL-002: shipped, merged by the factory (high risk).", text)
        self.assertIn("Settled by the factory: 3.", text)
        self.assertEqual(self.pushed_refs(), ["refs/heads/" + row["build"]["branch"]])

    @requires_commands
    def test_at_medium_the_second_change_waits_for_the_firsts_release_on_the_new_main(self):
        """Two changes are ready together. One is merged; the other is put on
        the new main without a run, waits while the first one's release goes
        on, and is merged when that ended well."""
        cfg = store.load_config(self.path)
        cfg["stages"]["select"]["perDay"] = 2
        cfg["stages"]["triage"]["mode"] = "on"
        cfg["stages"]["build"]["mode"] = cfg["stages"]["merge"]["mode"] = "on"
        cfg["stages"]["verify"]["commands"] = [{"name": "app", "run": "test -f src/app.py",
                                                "timeoutSeconds": 60}]
        cfg["merge"]["upTo"] = "medium"
        store.save_config(self.path, cfg)
        self.triage = dict(TRIAGE, scores={k: 2 for k in SCORES})       # nothing to ask
        self.writes = {"Export the report": "src/export.py"}
        self.reviews = [{"risk": {"level": "medium", "why": "The charts look different."}},
                        {"risk": {"level": "low", "why": "A new file nobody opens yet."}}]
        read, change = self.living_gh(deploys=True)
        change(checked=False)
        ticks = self.walker(change)

        def prs(state):
            return [n for n, pr in read()["prs"].items() if pr["state"] == state]
        ticks("both pull requests", lambda: len(prs("OPEN")) == 2)
        change(checked=True)
        ticks("the first merge", lambda: prs("MERGED"))
        self.assertEqual(len(prs("OPEN")), 1)                   # one in a tick
        [first] = prs("MERGED")
        [second] = prs("OPEN")
        paid = list(self.runs)

        def waiting():
            return next(i for i in core.load(self.path)["items"]
                        if (i.get("factory") or {}).get("stage") != "done")
        branch = waiting()["factory"]["build"]["branch"]
        main = self.remote_refs()["refs/heads/main"]
        ticks("the second on the new main", lambda: waiting()["factory"]["build"]["base"] == main
              and waiting()["factory"]["stage"] == "merge"
              and waiting()["factory"]["pr"]["state"] == "open"
              and self.remote_refs()["refs/heads/" + branch]
              == waiting()["factory"]["build"]["head"])
        for _ in range(4):                                      # past the time a merge waits
            change(now=store.iso(ticks.now))
            self.exec_tick(ticks.now, "while the first release goes on")
            ticks.now += timedelta(minutes=10)
        self.assertEqual(prs("OPEN"), [second])
        self.assertEqual(self.runs, paid)               # no build and no review was paid for
        obj = waiting()["factory"]
        self.assertIs(obj["reviewed"]["carried"], True)
        self.assertEqual(obj["rework"]["count"], 0)
        self.assertEqual(obj["pr"]["why"], [])

        [run] = read()["runs"]
        self.assertEqual(run["headSha"], main)
        change(runs=[dict(run, status="completed", conclusion="success")])
        ticks("the second merge", lambda: len(prs("MERGED")) == 2)
        ticks("both shipped", lambda: all(i["status"] == "shipped"
                                          for i in core.load(self.path)["items"]))
        self.assertEqual(self.last_event("deployed")["number"], int(first))
        self.assertEqual({e["risk"] for e in events.recent(self.path, 400)
                          if e["type"] == "pr-merged"}, {"low", "medium"})
        self.assertEqual(self.runs, paid)
        self.assertNotIn("refs/heads/main", self.pushed_refs())

    @requires_commands
    def test_what_a_build_noticed_is_dropped_or_built_and_the_operator_merges_it(self):
        """What came of a shipped item goes round the factory itself: one the
        groom finds not worth doing is discarded with no card,
        and put back by the operator it gets a card whose Accept works. The
        other is built, and waits for the operator though merging is on and
        every other rule would let the factory merge it."""
        def entry(name):
            return {"kind": "defect", "name": name, "problem": "The app is wrong.",
                    "where": ["src/app.py"], "seen": "Read.", "whyNot": "Another matter.",
                    "from": "build", "run": "run-0"}
        data = core.load(self.path)
        core.edit_item(data, "BL-001", status="discarded")
        core.edit_item(data, "BL-002", status="shipped")
        core.set_factory(data, "BL-002", {
            "stage": "done", "stageSince": store.iso(DAY), "attempts": {},
            "noticed": [entry("Not worth it"), entry("Worth it")]})
        core.save(self.path, data)
        self.git("commit", "-q", "-m", "shipped before", "--", "docs/backlog")
        cfg = store.load_config(self.path)
        cfg["stages"]["select"]["perDay"] = 2
        cfg["stages"]["triage"]["mode"] = "on"
        cfg["stages"]["build"]["mode"] = cfg["stages"]["merge"]["mode"] = "on"
        cfg["stages"]["verify"]["commands"] = [{"name": "chart", "run": "test -f src/chart.py",
                                                "timeoutSeconds": 60}]
        cfg["merge"]["classes"]["code"] = ["src/**"]
        cfg["merge"]["auto"] = ["code"]
        store.save_config(self.path, cfg)
        self.triage = dict(TRIAGE, scores={k: 2 for k in SCORES})       # nothing to ask
        self.grooms = {"Not worth it": {"verdict": "retire", "summary": "It works as it is.",
                                        "evidence": []}}
        slug = mock.patch.object(fgit, "remote_slug", return_value=SLUG)
        slug.start()
        self.addCleanup(slug.stop)
        log = planned_gh(self, {"pr list": [{"out": "[]"}, {"out": json.dumps(
            [{"number": 5, "url": URL, "isCrossRepository": False}])}],
            "pr create": {"out": URL + "\n"}}, self.path.parent)
        now = DAY

        def ticks_until(what, reached):
            nonlocal now
            for _ in range(14):
                self.exec_tick(now, what)
                now += timedelta(minutes=10)
                if reached():
                    return
            state = store.load_state(self.path)
            self.fail(f"never reached: {what}; {state.get('mergeError')}, {state.get('notNow')}, "
                      f"{events.recent(self.path, 6)}")

        def item(name):
            return next(i for i in core.load(self.path)["items"] if i["name"] == name)

        # Both are added, selected and groomed. One is gone without a card.
        ticks_until("the groom that drops one", lambda: any(
            i["name"] == "Not worth it" and i["status"] == "discarded"
            for i in core.load(self.path)["items"]))
        gone, kept = item("Not worth it")["id"], item("Worth it")["id"]
        self.assertEqual(self.last_event("noticed-dropped")["item"], gone)
        self.assertNotIn("review-settled", [e["type"] for e in events.recent(self.path, 200)])

        # The other is built and its pull request opened.
        ticks_until("the pull request",
                    lambda: ((item("Worth it").get("factory") or {}).get("pr") or {}).get("number"))
        self.assertNotIn("factory", item("Not worth it"))
        pr = self.row(kept)["pr"]
        self.replan(log, {"pr view": self.view("OPEN", pr["head"],
                                               self.git("rev-parse", "origin/main").strip())})
        for _ in range(4):                      # past the time a merge waits
            self.exec_tick(now, "while it waits for the operator")
            now += timedelta(minutes=10)
        self.assertEqual((self.stage_of(kept), self.row(kept)["pr"]["why"]), ("merge", ["noticed"]))
        self.assertNotIn("pr merge", [c["key"] for c in gh_calls(log)])
        [pull] = json.loads(json.dumps(factory.status(self.path, now=now)))["prs"]
        self.assertEqual(pull["who"], "operator")
        self.assertIn(asks.NOTICED["own"], [p["title"] for p in pull["ask"]["know"]])

        # The operator wants the dropped one after all: its groom is used again,
        # and this time they are asked. Accept does what the card says.
        data = core.load(self.path)
        core.edit_item(data, gone, status="new")
        core.save(self.path, data)
        self.git("commit", "-q", "-m", "kept", "--", "docs/backlog")
        now += timedelta(days=1)
        ticks_until("the card", lambda: self.stage_of(gone) == "decide")
        shown, _ = self.entry(gone, now)
        self.assertIs(shown["ask"]["offerAccept"], True)
        self.accept_by_server(gone)
        self.assertEqual(item("Not worth it")["status"], "discarded")
        self.assertNotIn("factory", item("Not worth it"))

    @requires_commands
    def test_a_build_waits_for_the_operators_step_and_the_rest_is_listed_after_merging(self):
        """The groom finds one step before the build and one after merging. The
        item waits at build, no run starts, until the operator closes the first
        with what they found; the build and the review are told of it. Once it
        has shipped, the second and what the review left to do are listed. No
        step's words are in an event or a commit, and what the operator found is
        not on GitHub either."""
        first = "Send the TESTMAIL from the admin page"
        second = "Look at the LIVESITE once it is out"
        third = "Tell the SALESTEAM about the new colours."
        found = "It came from the OLDSENDER address."
        self.triage = dict(TRIAGE, scores={k: 2 for k in SCORES})       # nothing to ask
        self.grooms = {"Fix the chart colours": dict(copy.deepcopy(GROOM), yourSteps=[
            {"when": "before", "text": first, "why": "It needs your account."},
            {"when": "after", "text": second},
            {"when": "sometime", "text": "Not well formed"}])}
        self.review_adds = {"ask": {"changed": "The charts now use red and blue.",
                                    "after": [third]}}
        slug = mock.patch.object(fgit, "remote_slug", return_value=SLUG)
        slug.start()
        self.addCleanup(slug.stop)
        log = planned_gh(self, {"pr list": [{"out": "[]"}, {"out": json.dumps(
            [{"number": 5, "url": URL, "isCrossRepository": False}])}],
            "pr create": {"out": URL + "\n"}}, self.path.parent)
        cfg = store.load_config(self.path)
        cfg["stages"]["triage"]["mode"] = cfg["stages"]["build"]["mode"] = "on"
        cfg["stages"]["verify"]["commands"] = [
            {"name": "chart", "run": "test -f src/chart.py", "timeoutSeconds": 60}]
        store.save_config(self.path, cfg)
        day_start = self.git("rev-parse", "HEAD").strip()
        now = DAY

        def ticks_until(what, reached):
            nonlocal now
            for _ in range(8):
                self.exec_tick(now, what)
                now += timedelta(minutes=10)
                if reached():
                    return
            state = store.load_state(self.path)
            self.fail(f"never reached: {what}; {state.get('mergeError')}, {state.get('notNow')}, "
                      f"{events.recent(self.path, 6)}")

        def item():
            return core.get_item(core.load(self.path), "BL-002")

        ticks_until("groomed and triaged", lambda: self.stage_of("BL-002") == "build")
        self.assertEqual([(s["id"], s["when"], s["text"], s["by"]) for s in item()["yourSteps"]],
                         [(1, "before", first, "groom"), (2, "after", second, "groom")])
        self.assertEqual(self.last_event("groomed")["stepsDropped"], 1)

        # It waits, and nothing is spent on it. The status says so once.
        ran = list(self.runs)
        for _ in range(3):
            self.exec_tick(now, "while it waits for the operator")
            now += timedelta(minutes=10)
        self.assertEqual((self.runs, self.stage_of("BL-002")), (ran, "build"))
        self.assertEqual(self.row("BL-002").get("attempts", {}).get("build", 0), 0)
        shown, status = self.entry("BL-002", now)
        self.assertEqual([s["text"] for g in status["steps"]["groups"] for s in g["steps"]],
                         [first])

        # The operator does it, says what they found, and the build starts.
        said = self.post("/api/step", {"id": "BL-002", "do": "done", "step": 1, "text": first,
                                       "note": found}, "summary")
        self.assertIn("Its build can start now.", said)
        ticks_until("the build", lambda: self.build_saw is not None)
        told = [("done", found), ("open", None)]
        self.assertEqual([(s["state"], s.get("note")) for s in self.build_saw["yourSteps"]], told)
        ticks_until("the pull request",
                    lambda: (self.row("BL-002").get("pr") or {}).get("number"))
        self.assertEqual([(s["state"], s.get("note"))
                          for s in self.review_saw["input"]["yourSteps"]], told)

        # Merged on GitHub: what is left for them is listed, and nothing else.
        record = self.row("BL-002")["pr"]
        base = self.git("rev-parse", "origin/main").strip()
        self.merge_on_github(record["head"], base)
        self.replan(log, {"pr view": self.view("MERGED", record["head"], base)})
        ticks_until("shipped", lambda: item()["status"] == "shipped")
        self.exec_tick(now, "after it shipped")
        self.assertEqual([(s["text"], s["by"], "closed" in s) for s in item()["yourSteps"]],
                         [(first, "groom", True), (second, "groom", False),
                          (third, "review", False)])
        self.assertEqual([s["text"] for g in factory_steps.listed(core.load(self.path))["groups"]
                          for s in g["steps"]], [second, third])
        said = self.git("log", "--format=%B", f"{day_start}..HEAD") + json.dumps(
            events.recent(self.path, 500))
        github = json.dumps(gh_calls(log))
        for word in ("TESTMAIL", "OLDSENDER", "LIVESITE", "SALESTEAM"):
            self.assertNotIn(word, said)
        # The pull request lists what comes after merging, and nothing of the first.
        self.assertIn("## After merging\\n\\n- " + second + "\\n- " + third, github)
        for word in ("TESTMAIL", "OLDSENDER"):
            self.assertNotIn(word, github)
        self.assert_owned(day_start, "over the whole walk")

    @requires_commands
    def test_a_code_fence_in_the_runs_texts_costs_no_run_and_reaches_nobody(self):
        self.fenced = 0
        self.review_adds = {"ask": ASK, "findings": [
            {"severity": "note", "file": "src/chart.py", "text": "Two colours only."}]}
        now = self.walk_to_build()
        slug = mock.patch.object(fgit, "remote_slug", return_value=SLUG)
        slug.start()
        self.addCleanup(slug.stop)
        log = planned_gh(self, {"pr list": [{"out": "[]"}, {"out": json.dumps(
            [{"number": 5, "url": URL, "isCrossRepository": False}])}],
            "pr create": {"out": URL + "\n"}}, self.path.parent)
        cfg = store.load_config(self.path)
        cfg["stages"]["build"]["mode"] = "on"
        cfg["stages"]["verify"]["commands"] = [
            {"name": "chart", "run": "test -f src/chart.py", "timeoutSeconds": 60}]
        store.save_config(self.path, cfg)
        for what in ("the build", "verify", "the review", "the pull request"):
            now += timedelta(minutes=10)
            self.exec_tick(now, "after " + what)
        # Groom, triage, questions, screen, build and review, each run once.
        self.assertEqual((self.fenced, len(self.runs)), (6, 6), self.runs)
        self.assertEqual([e["outcome"] for e in events.recent(self.path, 500)
                          if e["type"] == "run-finished"], ["ok"] * 7)      # verify's too
        item = core.get_item(core.load(self.path), "BL-002")
        row = item["factory"]
        self.assertEqual(row["groom"]["summary"], GROOM["summary"] + " `x`")
        self.assertEqual(row["reviewed"]["reason"], REVIEW["reason"] + " `x`")
        self.assertEqual(row["reviewed"]["ask"]["changed"], ASK["changed"] + " `x`")
        self.assertIn("How to check: Run it. `x`", item["description"])
        # The row and the brief, the pull request and what Telegram says.
        [created] = [c for c in gh_calls(log) if c["key"] == "pr create"]
        self.assertIn(ASK["points"][1]["title"], created["stdin"])
        said = [notify.decision_text("repo", item, d, "on", "full", None, now)
                for d in row["decisions"]]
        self.assertIn("Part 1 decides what the chart shows. `x`", said[0])
        for text in (self.path.read_text(), json.dumps(created), *said):
            self.assertNotIn("```", text)

    @requires_commands
    def test_a_full_item_goes_through_build_verify_review_and_merge(self):
        # The project has an instruction file, so a doc note has a file to name.
        # Committed by path: the other session's staged file stays staged.
        (self.root / "CLAUDE.md").write_text("# Notes for agents\n")
        self.git("add", "--", "CLAUDE.md")
        self.git("commit", "-q", "-m", "the project's instruction file", "--", "CLAUDE.md")
        self.git("push", "-q", "origin", "main")
        self.git("fetch", "-q", "origin")
        self.assertEqual(self.other_session(), self.other)
        day_start = self.git("rev-parse", "HEAD").strip()
        now = self.walk_to_build()
        base = self.git("rev-parse", "origin/main").strip()
        hook = self.remote / "hooks" / "pre-receive"
        hook.write_text(PRE_RECEIVE)
        hook.chmod(0o755)
        slug = mock.patch.object(fgit, "remote_slug", return_value=SLUG)
        slug.start()
        self.addCleanup(slug.stop)
        log = planned_gh(self, {"pr list": [{"out": "[]"}, {"out": json.dumps(
            [{"number": 5, "url": URL, "isCrossRepository": False}])}],
            "pr create": {"out": URL + "\n"}}, self.path.parent)
        cfg = store.load_config(self.path)
        cfg["stages"]["build"]["mode"] = "on"
        cfg["stages"]["build"]["byComplexity"]["simple"]["method"] = "full"
        cfg["stages"]["verify"]["commands"] = [{
            "name": "chart", "run": "test -f src/chart.py && grep -q COLOURS src/chart.py",
            "timeoutSeconds": 60}]
        store.save_config(self.path, cfg)

        # Build, by the full method: the fake run plays the roles.
        now += timedelta(minutes=10)
        self.assertEqual(self.exec_tick(now, "after the full build")["result"], "ok")
        spec = self.full_spec
        run_dir = Path(spec["resultPath"]).parent
        self.assertEqual(spec["tools"], build.TOOLS_FULL)
        self.assertEqual(Path(spec["agentsFile"]), run_dir / "agents.json")
        self.assertEqual(self.roles_given, build.roles("sonnet", asked=True))
        self.assertEqual(sorted(self.roles_given), sorted(core.BUILD_ROLES))
        for key, value in build.FULL_ENV.items():
            self.assertEqual(spec["extraEnv"][key], value)
        for kind in build.BUILTIN_AGENT_TYPES:
            self.assertIn(f"Agent({kind})", self.settings_given["permissions"]["deny"])
        self.assertFalse(str(run_dir).startswith(str(Path(spec["cwd"]))))    # outside the copy
        record = self.row("BL-002")["build"]
        self.assertEqual(self.stage_of("BL-002"), "verify")
        self.assertEqual((record["method"], record["agents"], record["reviewedLast"]),
                         ("full", {"explorer": 1, "architect": 1, "implementer": 2,
                                   "reviewer": 2}, True))
        self.assertEqual(record["docNotes"], [NOTE])
        self.assertEqual([(s["kind"], s["status"]) for s in record["surfaces"]],
                         [(s["kind"], s["status"]) for s in full_surfaces()])
        self.assertTrue(core._needs_version_6(self.row("BL-002")))
        self.assertEqual(json.loads(self.path.read_text())["schemaVersion"],
                         core.AUTONOMY_SCHEMA_VERSION)     # the Accept's: never back from it
        branch = record["branch"]
        self.assertEqual(self.git("diff", "--name-only", base, record["head"]).split(),
                         ["src/chart.py"])
        self.assertFalse((self.root / "src" / "chart.py").exists())

        # Verify and review, as for any build.
        now += timedelta(minutes=10)
        self.assertEqual(self.exec_tick(now, "after verify")["result"], "ok")
        self.assertEqual(self.stage_of("BL-002"), "review")
        now += timedelta(minutes=10)
        self.assertEqual(self.exec_tick(now, "after the review")["result"], "ok")
        self.assertEqual(self.stage_of("BL-002"), "merge")
        self.assertEqual(self.pushed_refs(), [])

        # The pull request carries the note for the instruction file and what was left out.
        now += timedelta(minutes=10)
        self.exec_tick(now, "after the pull request was opened")
        pr = self.row("BL-002")["pr"]
        self.assertEqual((pr["state"], pr["number"], pr["head"]), ("open", 5, record["head"]))
        created = [c for c in gh_calls(log) if c["key"] == "pr create"]
        self.assertEqual(len(created), 1)
        body = created[0]["stdin"]
        self.assertIn("## For you to add\n\n- CLAUDE.md: The chart colours have one owner: the "
                      "charts module.\n", body)
        self.assertIn("- docs, the README: No page describes the chart yet.\n", body)
        self.assertEqual(self.pushed_refs(), ["refs/heads/" + branch])
        self.assertEqual(self.remote_refs()["refs/heads/main"], base)

        # The operator merges it on GitHub: the item is shipped.
        self.merge_on_github(record["head"], base)
        self.replan(log, {"pr view": self.view("MERGED", record["head"], base)})
        now += timedelta(minutes=10)
        self.exec_tick(now, "after the merge on GitHub")
        item = core.get_item(core.load(self.path), "BL-002")
        self.assertEqual((item["status"], item["factory"]["stage"]), ("shipped", "done"))

        # Over the whole day: only owned paths, and one pushed ref.
        self.assert_owned(day_start, "over the whole day")
        self.assertEqual(self.pushed_refs(), ["refs/heads/" + branch])
        self.assertEqual(sorted(self.remote_refs()), ["refs/heads/" + branch, "refs/heads/main"])

    @requires_commands
    def test_an_item_whose_build_edits_claude_md_goes_through_to_merge(self):
        # The project has an instruction file at the base. Committed by path:
        # the other session's staged file stays staged.
        (self.root / "CLAUDE.md").write_text(BASE_NOTES)
        self.git("add", "--", "CLAUDE.md")
        self.git("commit", "-q", "-m", "the project's instruction file", "--", "CLAUDE.md")
        self.git("push", "-q", "origin", "main")
        self.git("fetch", "-q", "origin")
        self.assertEqual(self.other_session(), self.other)
        day_start = self.git("rev-parse", "HEAD").strip()
        now = self.walk_to_build()
        base = self.git("rev-parse", "origin/main").strip()
        hook = self.remote / "hooks" / "pre-receive"
        hook.write_text(PRE_RECEIVE)
        hook.chmod(0o755)
        slug = mock.patch.object(fgit, "remote_slug", return_value=SLUG)
        slug.start()
        self.addCleanup(slug.stop)
        log = planned_gh(self, {"pr list": [{"out": "[]"}, {"out": json.dumps(
            [{"number": 5, "url": URL, "isCrossRepository": False}])}],
            "pr create": {"out": URL + "\n"}}, self.path.parent)
        # The operator switches build on and lets builds edit the instruction files.
        cfg = store.load_config(self.path)
        cfg["stages"]["build"].update(mode="on", instructions="edit")
        cfg["stages"]["verify"]["commands"] = [{
            "name": "chart", "run": "test -f src/chart.py && grep -q COLOURS src/chart.py",
            "timeoutSeconds": 60}]
        store.save_config(self.path, cfg)
        self.edit_instructions = True

        # Build: the fake run commits the new file and its line in CLAUDE.md.
        # The edit is recorded with git's counts, and adds no class and no door.
        now += timedelta(minutes=10)
        self.assertEqual(self.exec_tick(now, "after the build")["result"], "ok")
        record = self.row("BL-002")["build"]
        self.assertEqual(self.stage_of("BL-002"), "verify")
        edits = [{"file": "CLAUDE.md", "added": 1, "deleted": 0}]
        self.assertEqual(record["instructions"], edits)
        self.assertIsNone(record["door"])
        self.assertEqual(record["classes"], build.change_classes(
            [{"path": "src/chart.py", "status": "A", "old": None}], cfg))
        self.assertTrue(core._needs_version_8(self.row("BL-002")))
        self.assertEqual(json.loads(self.path.read_text())["schemaVersion"],
                         core.AUTONOMY_SCHEMA_VERSION)     # the Accept's: never back from it
        built = [e for e in events.recent(self.path, 200) if e["type"] == "built"]
        self.assertEqual(built[-1]["instructions"], edits)
        branch = record["branch"]
        self.assertEqual(sorted(self.git("diff", "--name-only", base, record["head"]).split()),
                         ["CLAUDE.md", "src/chart.py"])
        self.assertEqual(self.git("show", f"{record['head']}:CLAUDE.md"), BASE_NOTES + EDIT_LINE)
        # The operator's own tree is as it was: the edit is only on the branch.
        self.assertEqual((self.root / "CLAUDE.md").read_text(), BASE_NOTES)
        self.assertFalse((self.root / "src" / "chart.py").exists())

        # Verify, as for any build.
        now += timedelta(minutes=10)
        self.assertEqual(self.exec_tick(now, "after verify")["result"], "ok")
        self.assertEqual(self.stage_of("BL-002"), "review")

        # Review: the run's checkout holds the base's CLAUDE.md, so the
        # reviewer never loads the build's line as an instruction. It reads
        # the line in the diff, and its input names the edit.
        now += timedelta(minutes=10)
        self.assertEqual(self.exec_tick(now, "after the review")["result"], "ok")
        self.assertEqual(self.stage_of("BL-002"), "merge")
        saw = self.review_saw
        self.assertEqual(saw["notes"], BASE_NOTES)
        self.assertEqual(saw["chart"], "COLOURS = ('red', 'blue')\n")    # the rest is the head's
        self.assertIn("CLAUDE.md", saw["diff"])
        self.assertIn("\n+" + EDIT_LINE, saw["diff"])
        self.assertEqual(saw["input"]["instructionEdits"], edits)
        reviewed = self.row("BL-002")["reviewed"]
        self.assertEqual(reviewed["verdict"], "pass")
        self.assertNotIn("notPlain", reviewed)             # every added line was plain
        # The review was told what is in force. Its ask is on the row without
        # the part that was not well-formed, and the event counts both.
        self.assertEqual([c["key"] for c in saw["input"]["concerns"]], ["instructions"])
        self.assertEqual(reviewed["ask"], dict(ASK, points=ASK["points"][:2]))
        self.assertTrue(core._needs_version_9(self.row("BL-002")))
        self.assertEqual(json.loads(self.path.read_text())["schemaVersion"],
                         core.AUTONOMY_SCHEMA_VERSION)     # the Accept's: never back from it
        said = [e for e in events.recent(self.path, 200) if e["type"] == "reviewed"]
        self.assertEqual(said[-1]["ask"], {"points": 2, "dropped": 1})
        self.assertEqual(self.pushed_refs(), [])

        # The pull request names the file and its counts; the edit alone
        # gives the operator no reason: no door, and nothing escalated.
        now += timedelta(minutes=10)
        self.exec_tick(now, "after the pull request was opened")
        pr = self.row("BL-002")["pr"]
        self.assertEqual((pr["state"], pr["number"], pr["head"]), ("open", 5, record["head"]))
        for reason in ("door", "escalated"):
            self.assertNotIn(reason, pr["why"])
        created = [c for c in gh_calls(log) if c["key"] == "pr create"]
        self.assertEqual(len(created), 1)
        body = created[0]["stdin"]
        self.assertIn("## Instruction files changed\n\n- CLAUDE.md: 1 line added, 0 removed\n",
                      body)
        self.assertNotIn("## Instruction lines to read", body)
        # It opens with the ask: what changed, the point to look at, then the
        # rest in a fold. "merge", although the branch was not pushed yet.
        self.assertTrue(body.startswith("**What changed:** " + ASK["changed"] + "\n"), body[:200])
        top, fold = body.split("<details>")
        self.assertIn("## Before you merge, look at 1 thing\n", top)
        self.assertLess(top.index(ASK["points"][1]["title"]), top.index(ASK["points"][0]["title"]))
        self.assertIn("## Instruction files changed", fold)
        [pull] = factory.status(self.path)["prs"]
        self.assertEqual((pull["instructions"], pull["instructionWords"], pull["notPlain"]),
                         (edits, ["changes CLAUDE.md (+1, -0)"], []))
        self.assertEqual([p["title"] for p in pull["ask"]["look"]], [ASK["points"][1]["title"]])
        self.assertEqual([p["title"] for p in pull["ask"]["know"]], [ASK["points"][0]["title"]])
        self.assertEqual(self.pushed_refs(), ["refs/heads/" + branch])
        self.assertEqual(self.remote_refs()["refs/heads/" + branch], record["head"])
        self.assertEqual(self.remote_refs()["refs/heads/main"], base)

        # The operator merges it on GitHub. The item is shipped and the event
        # names the file. Git refuses to merge origin/main while the other
        # session has a file staged, so the local CLAUDE.md is still the base's.
        squash = self.merge_on_github(record["head"], base)
        self.replan(log, {"pr view": self.view("MERGED", record["head"], base)})
        before = self.git("rev-parse", "HEAD").strip()
        now += timedelta(minutes=10)
        self.exec_tick(now, "after the merge on GitHub")
        item = core.get_item(core.load(self.path), "BL-002")
        self.assertEqual((item["status"], item["factory"]["stage"]), ("shipped", "done"))
        merged = [e for e in events.recent(self.path, 200) if e["type"] == "pr-merged"]
        self.assertEqual([(e["item"], e["by"], e["instructions"]) for e in merged],
                         [("BL-002", "operator", ["CLAUDE.md"])])
        self.assertEqual(store.load_state(self.path)["mainBehind"]["by"], 1)
        self.assertEqual((self.root / "CLAUDE.md").read_text(), BASE_NOTES)

        # The other session commits what it had staged. The next tick merges
        # origin/main into local main, and the edit arrives with it.
        self.git("commit", "-q", "-m", OTHER_COMMIT)
        self.other = self.other_session()
        now += timedelta(minutes=10)
        self.exec_tick(now, "after local main was brought up to date")
        self.assertIsNone(store.load_state(self.path)["mainBehind"])
        merges = self.git("rev-list", "--merges", f"{before}..HEAD").split()
        self.assertEqual(len(merges), 1)
        self.assertEqual((self.root / "CLAUDE.md").read_text(), BASE_NOTES + EDIT_LINE)
        self.assertEqual((self.root / "src" / "chart.py").read_text(),
                         "COLOURS = ('red', 'blue')\n")
        owned = {Path(p).resolve().relative_to(self.root).as_posix()
                 for p in prioritize.owned_paths(self.path)}
        apart = set(self.git("diff", "--name-only", squash, "HEAD").split())
        self.assertLessEqual(apart, owned | {"other_staged.txt"})
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=all", "--",
                                  *sorted(owned)), "")

        # Over the whole day: the launcher's commits touched only owned
        # paths (never CLAUDE.md), and the one ref it pushed is the branch.
        self.assert_owned(day_start, "over the whole day")
        self.assertNotIn("CLAUDE.md", self.touched(day_start))
        self.assertEqual(self.pushed_refs(), ["refs/heads/" + branch])
        self.assertEqual(sorted(self.remote_refs()), ["refs/heads/" + branch, "refs/heads/main"])

    @requires_commands
    def test_an_item_with_a_new_screen_is_drawn_approved_built_and_compared(self):
        day_start = self.git("rev-parse", "HEAD").strip()
        base = self.git("rev-parse", "origin/main").strip()
        slug = mock.patch.object(fgit, "remote_slug", return_value=SLUG)
        slug.start()
        self.addCleanup(slug.stop)
        log = planned_gh(self, {"pr list": [{"out": "[]"}, {"out": json.dumps(
            [{"number": 5, "url": URL, "isCrossRepository": False}])}],
            "pr create": {"out": URL + "\n"}}, self.path.parent)
        cfg = store.load_config(self.path)
        cfg["stages"]["wireframe"]["mode"] = "on"
        cfg["stages"]["build"]["mode"] = "on"
        cfg["stages"]["merge"]["mode"] = "on"
        cfg["stages"]["verify"]["commands"] = [{"name": "chart", "run": "test -f src/chart.py",
                                                "timeoutSeconds": 60}]
        store.save_config(self.path, cfg)
        # Nothing to ask: every score is 2, so the item never sees the questions.
        self.triage = dict(TRIAGE, scores={k: 2 for k in SCORES}, screens="new")

        # Triage's card. Accepting it leads to a drawing, not to the build.
        now = DAY
        for _ in range(8):
            self.exec_tick(now, "before the triage card")
            now += timedelta(minutes=10)
            if self.stage_of("BL-002") == "decide":
                break
        self.assertEqual(self.row("BL-002")["triage"]["screens"], "new")
        mark = self.git("rev-parse", "HEAD").strip()
        settled = self.post("/api/factory/review", {
            "id": "BL-002", "action": "accept", "since": self.row("BL-002")["stageSince"]})
        self.assertEqual(settled["stage"], "wireframe")
        self.assert_owned(mark, "after the accept")

        # The first drawing. It waits, whatever the ticks do. (This item had no
        # questions, so nothing would move it anyway: the next walk's had one.)
        self.assertEqual(self.exec_tick(now, "after the drawing")["result"], "ok")
        self.assertEqual((self.drawings[0]["previous"], self.drawings[0]["notes"]), (None, []))
        for _ in range(2):
            now += timedelta(minutes=10)
            self.exec_tick(now, "while the drawing waits")
            self.assertEqual(self.stage_of("BL-002"), "decide")
        row = self.row("BL-002")
        self.assertEqual(row["wireframe"]["round"], 1)
        self.assertNotIn("confirmedAt", row)
        self.assertEqual(json.loads(self.path.read_text())["schemaVersion"],
                         core.AUTONOMY_SCHEMA_VERSION)
        shown, status = self.entry("BL-002", now)
        self.assertEqual((shown["drawingAsk"]["state"], status["drawings"]["waiting"]),
                         ("waits", 1))
        old_card = row["stageSince"]

        # The operator asks for a change on the command line, and it is drawn again.
        mark = self.git("rev-parse", "HEAD").strip()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(backlog.main(["factory", "drawing", str(self.path), "BL-002",
                                           "--change", "Put the button first."]), 0)
        self.assertEqual(self.stage_of("BL-002"), "wireframe")
        self.assert_owned(mark, "after the change was asked")
        now += timedelta(minutes=10)
        self.assertEqual(self.exec_tick(now, "after the second drawing")["result"], "ok")
        self.assertEqual(self.drawings[1]["previous"], DRAWING)
        self.assertEqual(self.drawings[1]["notes"], ["Put the button first."])
        row = self.row("BL-002")
        self.assertEqual((row["stage"], row["wireframe"]["round"]), ("decide", 2))
        self.assertNotEqual(row["stageSince"], old_card)

        # Approved in the tab: the build starts from the drawing.
        mark = self.git("rev-parse", "HEAD").strip()
        settled = self.post("/api/factory/drawing", {
            "id": "BL-002", "since": row["stageSince"], "action": "approve"})
        self.assertEqual((settled["action"], settled["stage"]), ("approve", "build"))
        self.assert_owned(mark, "after the approval")
        self.review_adds = {"screens": "new", "offDrawing": [
            {"what": "The Send link button is under the field.", "why": "The page is narrow.",
             "real": False}]}
        now += timedelta(minutes=10)
        for what, stage in (("build", "verify"), ("verify", "review"), ("review", "merge")):
            self.assertEqual(self.exec_tick(now, f"after {what}")["result"], "ok", what)
            self.assertEqual(self.stage_of("BL-002"), stage)
            now += timedelta(minutes=10)
        self.assertEqual(self.build_saw["wireframe"], DRAWING)
        saw = self.review_saw["input"]
        self.assertEqual((saw["wireframe"], saw["asksScreens"], saw["operatorNotes"]),
                         (DRAWING, True, []))

        # A small difference passes the review and makes the merge the operator's.
        reviewed = self.row("BL-002")["reviewed"]
        self.assertEqual((reviewed["verdict"], reviewed["screens"], len(reviewed["offDrawing"])),
                         ("pass", "new", 1))
        self.assertNotIn("undrawn", reviewed)
        self.exec_tick(now, "after the pull request was opened")
        pr = self.row("BL-002")["pr"]
        self.assertEqual((pr["state"], pr["who"]), ("open", "operator"))
        self.assertIn("escalated", pr["why"])
        [created] = [c for c in gh_calls(log) if c["key"] == "pr create"]
        self.assertIn("It differs from the drawing you approved.", created["stdin"])
        self.assertIn("Different from the approved drawing:", created["stdin"])
        [pull] = factory.status(self.path)["prs"]
        self.assertIn("off-drawing", [p["about"] for p in pull["ask"]["look"]])
        self.assertEqual(self.remote_refs()["refs/heads/main"], base)

        # The operator sends it back with a note that contradicts the drawing.
        # The build and the review get it, and so does the build after the
        # review's own return, which replaces the evidence of the note.
        self.replan(log, {"pr view": self.view("OPEN", pr["head"], base)})
        note = "Leave the heading out after all."
        mark = self.git("rev-parse", "HEAD").strip()
        self.post("/api/factory/pr", {"id": "BL-002", "action": "send-back", "note": note,
                                      "since": self.row("BL-002")["stageSince"]})
        self.assertEqual(self.stage_of("BL-002"), "build")
        self.assert_owned(mark, "after the send-back")
        self.chart = "COLOURS = ('red', 'green')\n"
        self.review_adds = {"verdict": "changes", "screens": "new", "offDrawing": [
            {"what": "There is no Send link button.", "why": "It sends by itself.",
             "real": True}]}
        for what, stage in (("build", "verify"), ("verify", "review"), ("review", "build")):
            now += timedelta(minutes=10)
            self.assertEqual(self.exec_tick(now, f"after the second {what}")["result"], "ok", what)
            self.assertEqual(self.stage_of("BL-002"), stage)
        self.assertEqual((self.build_saw["evidenceFrom"], self.build_saw["operatorNotes"]),
                         ("operator", [note]))
        self.assertEqual(self.review_saw["input"]["operatorNotes"], [note])
        self.chart = "COLOURS = ('blue', 'green')\n"
        now += timedelta(minutes=10)
        self.assertEqual(self.exec_tick(now, "after the third build")["result"], "ok")
        self.assertEqual((self.build_saw["evidenceFrom"], self.build_saw["operatorNotes"]),
                         ("review", [note]))
        self.assertEqual(self.build_saw["wireframe"], DRAWING)

        # No event holds the drawing's words or a note.
        kinds = [e["type"] for e in events.recent(self.path, 200)]
        self.assertEqual([kinds.count(k) for k in ("wireframe-drawn", "wireframe-change-asked",
                                                   "wireframe-approved")], [2, 1, 1])
        log_text = json.dumps(events.recent(self.path, 200))
        for words in (DRAWING["headline"], "Put the button first.", "Send link", note):
            self.assertNotIn(words, log_text)
        # A commit's line names the stage as the operator reads it.
        subjects = self.git("log", "--format=%s", f"{day_start}..HEAD")
        self.assertIn("drawing", subjects)
        self.assertNotIn("wireframe", subjects)
        self.assert_owned(day_start, "over the whole walk")

    @requires_commands
    def test_an_item_with_a_question_and_a_new_screen_waits_for_both(self):
        """The fifth walk: the question is answered and the item is drawn. The
        operator has confirmed the item by answering, so only the drawing holds
        it at decide. An answer changed there has it drawn again, from the new
        answer, and the build starts at the approval and not before."""
        day_start = self.git("rev-parse", "HEAD").strip()
        cfg = store.load_config(self.path)
        cfg["stages"]["wireframe"]["mode"] = "on"
        cfg["stages"]["build"]["mode"] = "on"
        cfg["stages"]["verify"]["commands"] = [{"name": "chart", "run": "test -f src/chart.py",
                                                "timeoutSeconds": 60}]
        store.save_config(self.path, cfg)
        self.triage = dict(TRIAGE, screens="new")       # one score is 1: it has questions
        ask = mock.patch.dict(RESULTS, {
            id(questions.QUESTIONS_SCHEMA): {"entries": [entry(1)]},
            id(questions.SCREEN_SCHEMA): {"verdicts": SCREEN["verdicts"][:1]}})
        ask.start()
        self.addCleanup(ask.stop)
        now = DAY

        def ticks_until(what, reached):
            nonlocal now
            for _ in range(8):
                self.exec_tick(now, what)
                now += timedelta(minutes=10)
                if reached():
                    return
            self.fail(f"never reached: {what}, at {self.stage_of('BL-002')}")

        def waits(round_, what):
            """The drawing waits at decide through three ticks, and no run starts."""
            nonlocal now
            before = len(self.runs)
            for _ in range(3):
                self.exec_tick(now, what)
                now += timedelta(minutes=10)
                row = self.row("BL-002")
                self.assertEqual((row["stage"], row["wireframe"]["round"]), ("decide", round_),
                                 what)
            self.assertEqual(len(self.runs), before, what)
            self.assertTrue(row["confirmedAt"])         # nothing but the drawing holds it
            shown, status = self.entry("BL-002", now)
            self.assertEqual((shown["drawingAsk"]["state"], status["drawings"]["waiting"]),
                             ("waits", 1))
            return row

        # Triage's card, then the question: nothing is drawn before the answer.
        ticks_until("before the triage card", lambda: self.stage_of("BL-002") == "decide")
        self.assertEqual(self.accept_by_server("BL-002")["stage"], "questions")
        ticks_until("before the question", lambda: self.stage_of("BL-002") == "decide")
        self.assertEqual([d["id"] for d in decisions.open_ones(self.row("BL-002"))], ["Q1"])
        self.assertEqual(self.drawings, [])
        self.answer_by_server("BL-002", "Q1", "b")
        self.assertEqual(self.stage_of("BL-002"), "wireframe")

        # Drawn from the answer. The drawing waits.
        ticks_until("before the drawing", lambda: self.stage_of("BL-002") == "decide")
        self.assertEqual([d["answer"] for d in self.drawings[0]["decisions"]],
                         ["Way 1b. The build does b."])
        self.assertIsNone(self.drawings[0]["previous"])
        waits(1, "while the first drawing waits")

        # Another answer: that drawing no longer counts, and it is drawn again.
        mark = self.git("rev-parse", "HEAD").strip()
        self.answer_by_cli("BL-002", "Q1", "a")
        self.assertEqual(self.stage_of("BL-002"), "wireframe")
        self.assert_owned(mark, "after the changed answer")
        ticks_until("before the second drawing", lambda: self.stage_of("BL-002") == "decide")
        self.assertEqual([d["answer"] for d in self.drawings[1]["decisions"]],
                         ["Way 1a. The build does a."])
        self.assertEqual(self.drawings[1]["previous"], DRAWING)
        row = waits(2, "while the second drawing waits")
        self.assertIsNone(self.build_saw)

        # The approval, and only that, starts the build.
        settled = self.post("/api/factory/drawing", {
            "id": "BL-002", "since": row["stageSince"], "action": "approve"})
        self.assertEqual(settled["stage"], "build")
        self.assertEqual(self.exec_tick(now, "after the build")["result"], "ok")
        self.assertEqual(self.stage_of("BL-002"), "verify")
        self.assertEqual(self.build_saw["wireframe"], DRAWING)
        self.assertEqual([d["answer"] for d in self.build_saw["decisions"]],
                         ["Way 1a. The build does a."])
        kinds = [e["type"] for e in events.recent(self.path, 200)]
        self.assertEqual([kinds.count(k) for k in ("wireframe-drawn", "wireframe-dropped",
                                                   "wireframe-approved")], [2, 1, 1])
        self.assert_owned(day_start, "over the whole walk")

    @requires_commands
    def test_a_mock_page_is_asked_for_made_and_guides_the_build(self):
        """The sixth walk: a drawing waits, the operator asks for a mock page.
        The first page cannot be used, twice, and the drawing comes back as it
        was. The second request gives one. It is opened, the drawing is
        approved, and the build is given the page. Nothing of the page is in
        the backlog, an event, a commit or the pull request."""
        day_start = self.git("rev-parse", "HEAD").strip()
        slug = mock.patch.object(fgit, "remote_slug", return_value=SLUG)
        slug.start()
        self.addCleanup(slug.stop)
        log = planned_gh(self, {"pr list": [{"out": "[]"}, {"out": json.dumps(
            [{"number": 5, "url": URL, "isCrossRepository": False}])}],
            "pr create": {"out": URL + "\n"}}, self.path.parent)
        cfg = store.load_config(self.path)
        for stage in ("wireframe", "build", "merge"):
            cfg["stages"][stage]["mode"] = "on"
        cfg["stages"]["verify"]["commands"] = [{"name": "chart", "run": "test -f src/chart.py",
                                                "timeoutSeconds": 60}]
        store.save_config(self.path, cfg)
        self.triage = dict(TRIAGE, scores={k: 2 for k in SCORES}, screens="new")
        now = DAY

        def ticks_until(stage, what):
            nonlocal now
            for _ in range(8):
                self.exec_tick(now, what)
                now += timedelta(minutes=10)
                if self.stage_of("BL-002") == stage:
                    return
            self.fail(f"never at {stage}: {what}, at {self.stage_of('BL-002')}")

        def ask():
            mark = self.git("rev-parse", "HEAD").strip()
            settled = self.post("/api/factory/drawing", {
                "id": "BL-002", "since": self.row("BL-002")["stageSince"], "action": "mock"})
            self.assertEqual((settled["action"], settled["stage"]), ("mock", "wireframe"))
            self.assertEqual(self.entry("BL-002", now)[0]["drawingAsk"]["state"], "mock")
            self.assert_owned(mark, "after a mock page was asked for")

        ticks_until("decide", "before the triage card")
        self.accept_by_server("BL-002")
        ticks_until("decide", "before the drawing")
        drawn = self.row("BL-002")["wireframe"]
        card = self.entry("BL-002", now)[0]["drawingAsk"]
        self.assertEqual((card["state"], card["mockAsk"], card["mockOpen"]), ("waits", True, False))
        self.assertEqual(self.mocks, [])                            # never made unasked

        # Two pages the check refuses: the drawing is back, not parked.
        ask()
        # An approval while the page is being made is refused: nothing moves.
        before = self.path.read_bytes()
        with self.assertRaises(urllib.error.HTTPError) as refused:
            self.post("/api/factory/drawing", {
                "id": "BL-002", "since": self.row("BL-002")["stageSince"], "action": "approve"})
        self.assertEqual(refused.exception.code, 400)
        self.assertIn("is waiting for its mock page",
                      json.loads(refused.exception.read().decode())["error"])
        refused.exception.close()
        self.assertEqual((self.path.read_bytes(), self.stage_of("BL-002")), (before, "wireframe"))
        self.mock_page = MOCK_BAD
        ticks_until("decide", "before the mock page was given up")
        self.assertEqual(len(self.mocks), 2)
        self.assertIn("<script> is not allowed", self.mocks[1]["previousProblem"])
        row = self.row("BL-002")
        self.assertEqual(row["wireframe"], dict(drawn, mock={
            "state": "failed", "at": row["wireframe"]["mock"]["at"]}))
        self.assertNotIn("parked", row)
        shown, status = self.entry("BL-002", now)
        self.assertEqual((shown["drawingAsk"]["state"], shown["drawingAsk"]["mockAsk"],
                          status["drawings"]["waiting"]), ("waits", True, 1))
        self.assertTrue(shown["drawingAsk"]["mock"].startswith(asks.MOCK_TEXTS["failed"]))
        self.assertEqual(self.open_mock("BL-002")[0], 404)

        # Asked again: one page, opened from the tab, and it is code's own copy.
        ask()
        self.mock_page = MOCK_GOOD
        ticks_until("decide", "before the mock page")
        self.assertEqual((len(self.mocks), self.mocks[2]["drawing"]), (3, DRAWING))
        self.assertEqual(len(self.drawings), 1)                     # it was not drawn again
        row = self.row("BL-002")
        self.assertEqual({k: v for k, v in row["wireframe"].items() if k != "mock"}, drawn)
        self.assertEqual(row["wireframe"]["mock"]["state"], "made")
        self.assertEqual(json.loads(self.path.read_text())["schemaVersion"],
                         core.AUTONOMY_SCHEMA_VERSION)
        self.assertTrue(self.entry("BL-002", now)[0]["drawingAsk"]["mockOpen"])
        code, headers, text = self.open_mock("BL-002")
        self.assertEqual((code, text), (200, factory_mock.checked(MOCK_GOOD)[0]))
        self.assertTrue(headers["Content-Security-Policy"].startswith("sandbox; default-src 'none'"))
        before = len(self.runs)
        self.exec_tick(now, "while the drawing waits with its page")
        now += timedelta(minutes=10)
        self.assertEqual((self.stage_of("BL-002"), len(self.runs)), ("decide", before))

        # Approved: the build is given the drawing, and the page beside it.
        settled = self.post("/api/factory/drawing", {
            "id": "BL-002", "since": row["stageSince"], "action": "approve"})
        self.assertEqual(settled["stage"], "build")
        self.review_adds = {"screens": "new", "offDrawing": []}
        ticks_until("verify", "before the build")
        self.assertEqual((self.build_saw["wireframe"], self.build_saw["mockPage"]),
                         (DRAWING, ".factory/mock.html"))
        self.assertEqual(self.build_page, text)
        ticks_until("merge", "before the review")
        self.assertNotIn("mockPage", self.review_saw["input"])
        self.exec_tick(now, "after the pull request was opened")
        [created] = [c for c in gh_calls(log) if c["key"] == "pr create"]
        self.assertIn("A mock page guided the look of this build.", created["stdin"])

        # Nothing of the page left its run's folder.
        run = self.row("BL-002")["wireframe"]["mock"]["run"]
        history = self.git("log", "-p", "--all")    # the pushed branch too
        said = json.dumps(events.recent(self.path, 500))
        for where, held in (("the backlog", self.path.read_text()), ("the events", said),
                            ("the commits", history), ("the pull request", created["stdin"]),
                            ("the review's input", json.dumps(self.review_saw["input"]))):
            for of_the_page in ("Grey card", ".card{padding", "alert(1)"):
                self.assertNotIn(of_the_page, held, where)
        self.assertNotIn(run, created["stdin"])
        kinds = [e["type"] for e in events.recent(self.path, 500)]
        self.assertEqual([kinds.count(k) for k in ("wireframe-drawn", "wireframe-mock-asked",
                                                   "wireframe-mock-failed", "wireframe-mock-made",
                                                   "wireframe-approved")], [1, 2, 1, 1, 1])
        self.assert_owned(day_start, "over the whole walk")

    def test_the_weekly_note_from_two_troubles_to_a_quiet_second_monday(self):
        """The whole way, and at its end where the note's words went: none of
        them into the event log or the planned Telegram messages, those of a
        suggestion not added into no commit, and those of the added item into
        no event, message or commit subject."""
        base = self.git("rev-parse", "HEAD").strip()
        cfg = store.load_config(self.path)
        cfg["stages"]["note"]["mode"] = "on"
        cfg["maxAttempts"] = 3
        store.save_config(self.path, cfg)

        def on(month, day, hour=7, minute=0):           # on this computer's clock
            return datetime(2026, month, day, hour, minute).astimezone()

        def notes():
            return [run for run in self.runs if run.endswith("-note")]

        def ticks(now, times):
            for _ in range(times):
                self.tick(now)
                now += timedelta(minutes=10)

        # A Friday: two runs of one kind give nothing usable, then two of another.
        no_brief = {key: value for key, value in GROOM.items() if key != "brief"}
        self.failing = [no_brief, no_brief]
        ticks(on(12, 18), 3)
        self.assertEqual(self.stage_of("BL-002"), "triage")
        self.failing = [{"scores": 5}, {"scores": 5}]
        ticks(on(12, 18, 9), 3)
        self.assertEqual((self.stage_of("BL-002"), self.failing), ("decide", []))
        self.assertEqual(notes(), [])
        # The Monday: before six the day's own work; after it one run for the
        # note, which goes before the item's next one.
        monday = on(12, 21, 6, 5)
        self.tick(on(12, 21, 5, 50))
        self.assertEqual(notes(), [])
        ticks(monday, 1)
        self.assertEqual((len(notes()), self.runs[-1]), (1, notes()[0]))
        self.assertEqual(self.stage_of("BL-001"), "triage")
        self.assertEqual([(s["kind"], s["count"], [i["id"] for i in s["items"]])
                          for s in self.signs[0]], [("failed", 2, ["BL-002"])] * 2)
        shown = factory.status(self.path, now=monday)["note"]
        first, second = [s for g in shown["note"]["groups"] for s in g["suggestions"]]
        self.assertEqual((first["canAdd"], second["canAdd"], second["canDismiss"]),
                         (True, False, True))
        self.assertEqual(self.last_event("note-written")["dropped"], 1)
        # One is added in the tab, pressed twice; the other is turned down by hand.
        mark = self.git("rev-parse", "HEAD").strip()
        press = {"action": "add", "note": shown["note"]["at"], "sign": first["sign"]}
        settled = [self.post("/api/factory/note", press) for _ in range(2)]
        self.assertEqual([s["item"] for s in settled], ["BL-003", "BL-003"])
        items = core.load(self.path)["items"]
        self.assertEqual([i["name"] for i in items],
                         ["Export the report", "Fix the chart colours", "Say it in the notes"])
        self.assertIn("From the factory's weekly note of 21 December 2026.",
                      items[-1]["description"])
        self.assertEqual(self.git("log", "-1", "--format=%s"),
                         "chore(backlog): BL-003: added from the weekly note\n")
        self.assert_owned(mark, "after a suggestion was added")
        out = io.StringIO()
        with redirect_stdout(out):
            code = backlog.main(["factory", "note", str(self.path), "--dismiss", "2",
                                 "--note", shown["note"]["at"]])
        self.assertEqual((code, out.getvalue()),
                         (0, asks.NOTE["dismissed"].format(n=4) + "\n"))
        # The added one is an item as any other: selected, and the same trouble with it.
        ticks(on(12, 21, 8), 1)
        self.assertEqual(self.stage_of("BL-001"), "decide")
        self.failing = [no_brief, no_brief]
        ticks(on(12, 22), 2)
        self.assertEqual((self.stage_of("BL-003"), self.failing), ("groom", []))
        # The second Monday: its item is still open, so nothing is said and nothing paid.
        before = self.path.parent.joinpath("factory", "note.json").read_text()
        self.tick(on(12, 28, 6, 5))
        after = json.loads(self.path.parent.joinpath("factory", "note.json").read_text())
        self.assertEqual(len(notes()), 1)
        self.assertEqual(after["note"], json.loads(before)["note"])
        self.assertEqual(after["week"], "2026-12-28")
        self.assertEqual(factory.status(self.path, now=on(12, 28))["note"]["says"],
                         [asks.NOTE["looked"].format(day="28 December 2026")])
        self.git("check-ignore", "docs/backlog/factory/note.json")
        self.assert_owned(base, "over the whole walk")
        answer = self.suggested([])["suggestions"]
        item = [answer[0][key] for key in ("name", "description")]
        unused = [one[key] for one in answer[1:] for key in ("keeps", "do")]
        every = item + unused + [answer[0]["keeps"], answer[0]["do"]]
        log = json.dumps(events.recent(self.path, 1000))
        self.assertIn('"note-added"', log)
        self.assertEqual([text for text in every if text in log], [])
        patches = self.git("log", "-p", f"{base}..HEAD")
        self.assertIn(item[0], patches)                     # the added item is committed,
        self.assertEqual([text for text in unused if text in patches], [])
        subjects = self.git("log", "--format=%s%n%b", f"{base}..HEAD")
        self.assertEqual([text for text in item if text in subjects], [])
        # What Telegram would be told about that note, with it switched on.
        on = copy.deepcopy(store.load_config(self.path))
        on["notify"]["telegram"] = "on"
        state = store.load_state(self.path)
        state["notified"] = {"decisions": {}, "alerts": {}, "quietSeen": []}
        noon = datetime(2026, 12, 21, 12, 0).astimezone()
        told = json.dumps(notify.plan(
            core.load(self.path), on, state, noon, project="proj",
            key=store.project_key(self.path), events=events.recent(self.path, 1000),
            note_at=shown["note"]["at"]))
        self.assertIn(asks.NOTE["ready"], told)
        self.assertEqual([text for text in every if text in told], [])


if __name__ == "__main__":
    unittest.main()
