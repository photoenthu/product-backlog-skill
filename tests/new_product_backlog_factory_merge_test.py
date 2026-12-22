"""factory_merge: the gates that decide whether the launcher or a person
merges, the pull request's text, and the tick step that opens a pull
request, watches it, and brings local main up to date.

No test runs the real gh or reaches GitHub: gh is a fake named by
BACKLOG_FACTORY_GH_BINARY (support.fake_gh), and the remote is a local bare
repository in a temporary folder (support.git_project). The remote's GitHub
name is given by patching factory_git.remote_slug. The work and temporary
roots and the machine folder are temporary folders in every test."""
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))     # support

# A test process can never start the real claude, nor the real gh.
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import core  # noqa: E402
import factory  # noqa: E402
import factory_build as build  # noqa: E402
import factory_events as events  # noqa: E402
import factory_git as fgit  # noqa: E402
import factory_intake as intake  # noqa: E402
import factory_merge as merge  # noqa: E402
import factory_review as review  # noqa: E402
import factory_store as store  # noqa: E402
import factory_workspace as ws  # noqa: E402
from support import fake_gh, fixture_git, git_project, plumbed_commit, temporary_work_dir  # noqa: E402

NOW = datetime(2026, 12, 22, 10, 0, 0, tzinfo=timezone.utc)
BRANCH = "factory/BL-001-add-the-guide"
URL = "https://github.com/o/r/pull/5"
SLUG = "o/r"
C1, C2, C3 = "1" * 40, "2" * 40, "3" * 40


def at(when):
    return store.iso(when)


# ------------------------------------------------------------- records ----

def build_record(base, head, **over):
    record = {"at": at(NOW - timedelta(hours=2)), "run": "r-build", "outcome": "built",
              "model": "sonnet", "complexity": "simple", "branch": BRANCH, "base": base,
              "head": head, "files": 1, "lines": 1, "binary": 0, "classes": ["docs"],
              "summary": "Added the guide.",
              "choices": [{"question": "Where?", "choice": "docs/", "why": "The convention."}],
              "followUps": ["Link it from the README."], "door": None, "testsChanged": [],
              "triedToPush": False, "denials": 0}
    record.update(over)
    return record


def verify_record(head, **over):
    record = {"at": at(NOW - timedelta(hours=1)), "run": "r-verify", "head": head,
              "passed": True, "sandbox": "off",
              "commands": [{"name": "tests", "exit": 0, "seconds": 0.1}]}
    record.update(over)
    return record


def reviewed_record(head, **over):
    record = {"at": at(NOW - timedelta(minutes=30)), "run": "r-review", "head": head,
              "model": "opus", "verdict": "pass", "reason": "It does what the item asks."}
    record.update(over)
    return record


def triage_record(route="hands-off", door=None):
    return {"at": at(NOW - timedelta(days=1)), "run": "r-triage", "route": route, "door": door}


def config(merge_mode="on", build_mode="on", **merge_over):
    cfg = copy.deepcopy(store.DEFAULT_CONFIG)
    cfg["stages"]["merge"]["mode"] = merge_mode
    cfg["stages"]["build"]["mode"] = build_mode
    cfg["merge"].update(merge_over)
    return cfg


def item(head=C2, base=C1, pr=None, **records):
    obj = {"stage": "merge", "stageSince": at(NOW - timedelta(minutes=20)), "attempts": {},
           "triage": triage_record(), "build": build_record(base, head),
           "verify": verify_record(head), "reviewed": reviewed_record(head),
           "pr": pr if pr is not None else {"state": "local", "since": at(NOW),
                                            "branch": BRANCH}}
    obj.update(records)
    obj = {k: v for k, v in obj.items() if v is not None}
    return {"id": "BL-001", "name": "Add the guide", "description": "Add a guide.",
            "status": "in-progress", "artifacts": [], "factory": obj}


def seen(state="OPEN", mergeable="MERGEABLE", head=C2, checks="passed", failed=()):
    return {"state": state, "mergeable": mergeable, "head": head, "checks": checks,
            "failed": list(failed)}


def open_pr(head=C2, **over):
    pr = {"state": "open", "since": at(NOW - timedelta(minutes=10)), "branch": BRANCH,
          "number": 5, "url": URL, "head": head, "who": "factory", "why": []}
    pr.update(over)
    return pr


# ----------------------------------------------------------- path_class ----

class PathClassTest(unittest.TestCase):
    def test_each_kind_of_path(self):
        cfg = config()
        cfg["merge"]["classes"]["skills"] = ["skills/**"]
        self.assertEqual(merge.path_class("docs/guide.md", "M", cfg), "docs")
        self.assertEqual(merge.path_class("README.md", "A", cfg), "docs")
        self.assertEqual(merge.path_class("tests/a_test.py", "A", cfg), "tests")
        self.assertEqual(merge.path_class("src/b.test.js", "A", cfg), "tests")
        # A changed or deleted test is not the class tests: only a new one is.
        self.assertIsNone(merge.path_class("tests/a_test.py", "M", cfg))
        self.assertIsNone(merge.path_class("tests/a_test.py", "D", cfg))
        self.assertEqual(merge.path_class("skills/x/SKILL.md", "M", cfg), "skills")
        self.assertIsNone(merge.path_class("src/thing.py", "A", cfg))

    def test_the_first_class_that_matches_wins(self):
        cfg = config()
        cfg["merge"]["classes"] = {"guides": ["docs/guides/**"], "docs": ["docs/**"]}
        self.assertEqual(merge.path_class("docs/guides/a.md", "M", cfg), "guides")
        self.assertEqual(merge.path_class("docs/a.md", "M", cfg), "docs")

    def test_the_build_records_classes_with_the_unclassed_marker(self):
        cfg = config()
        changed = [{"path": "docs/a.md", "status": "A", "old": None},
                   {"path": "tests/new_test.py", "status": "A", "old": None}]
        self.assertEqual(build.change_classes(changed, cfg), ["docs", "tests"])
        changed.append({"path": "docs/b.md", "status": "R", "old": "src/b.py"})
        self.assertEqual(build.change_classes(changed, cfg), [merge.UNCLASSED, "docs", "tests"])
        # The marker can never be the name of a configured class.
        self.assertFalse(store._CLASS_NAME.fullmatch(merge.UNCLASSED))

    def test_too_many_classes_keep_the_marker(self):
        cfg = config()
        cfg["merge"]["classes"] = {f"c{n:02d}": [f"d{n:02d}/**"] for n in range(20)}
        changed = [{"path": f"d{n:02d}/x", "status": "M", "old": None} for n in range(20)]
        changed.append({"path": "tests/x_test.py", "status": "A", "old": None})
        found = build.change_classes(changed, cfg)
        self.assertEqual(len(found), core.CLASSES_MAX)
        self.assertEqual(found[0], merge.UNCLASSED)


# ---------------------------------------------------------------- gates ----

class GatesTest(unittest.TestCase):
    def gates(self, it, cfg=None):
        return merge.gates(it, cfg or config())

    def test_none_when_everything_holds(self):
        self.assertEqual(self.gates(item()), [])
        self.assertTrue(merge.would_merge(item(), config()))

    def test_each_reason(self):
        f = item()["factory"]
        cases = {
            "mode": (item(), config(merge_mode="report")),
            "route": (item(triage=triage_record("operator-merges")), None),
            "class": (item(build=build_record(C1, C2, classes=["docs", merge.UNCLASSED])), None),
            "door": (item(triage=triage_record(door={"name": "schema", "matched": "word x"})),
                     None),
            "tests-changed": (item(build=build_record(C1, C2, testsChanged=["tests/a.py"])),
                              None),
            "escalated": (item(reviewed=reviewed_record(C2, verdict="escalate")), None),
            "tried-to-push": (item(build=build_record(C1, C2, triedToPush=True)), None),
            "size": (item(build=build_record(C1, C2, lines=301)), None),
            "verify": (item(verify=verify_record(C2, passed=False)), None),
            "review": (item(reviewed=dict(f["reviewed"], verdict="changes")), None),
        }
        for reason, (it, cfg) in cases.items():
            with self.subTest(reason=reason):
                self.assertEqual(self.gates(it, cfg), [reason])

    def test_the_order_is_the_order_of_core(self):
        it = item(triage=triage_record("operator-merges"),
                  build=build_record(C1, C2, lines=900, triedToPush=True))
        found = self.gates(it, config(merge_mode="off"))
        self.assertEqual(found, ["mode", "route", "tried-to-push", "size"])
        self.assertEqual(found, [r for r in core.PR_REASONS if r in found])

    def test_a_door_found_on_the_diff_counts(self):
        it = item(build=build_record(C1, C2, door={"name": "schema", "matched": "path x.sql"}))
        self.assertEqual(self.gates(it), ["door"])

    def test_a_pass_with_something_withheld_is_escalated(self):
        it = item(reviewed=reviewed_record(C2, withheld=["docs/big.bin: a binary file"]))
        self.assertEqual(self.gates(it), ["escalated"])

    def test_class_fails_for_an_empty_list_and_a_class_not_in_auto(self):
        self.assertEqual(self.gates(item(build=build_record(C1, C2, classes=[]))), ["class"])
        cfg = config()
        cfg["merge"]["classes"]["skills"] = ["skills/**"]
        it = item(build=build_record(C1, C2, classes=["docs", "skills"]))
        self.assertEqual(self.gates(it, cfg), ["class"])
        cfg["merge"]["auto"] = ["docs", "skills"]
        self.assertEqual(self.gates(it, cfg), [])

    def test_size_counts_files_lines_and_binary_files(self):
        for over, expected in (({"lines": 300}, []), ({"lines": 301}, ["size"]),
                               ({"files": 10}, []), ({"files": 11}, ["size"]),
                               ({"binary": 1}, ["size"])):
            with self.subTest(over=over):
                self.assertEqual(self.gates(item(build=build_record(C1, C2, **over))), expected)
        self.assertEqual(self.gates(item(build=build_record(C1, C2, lines=20)),
                                    config(maxLines=10)), ["size"])

    def test_what_cannot_be_evaluated_fails_closed(self):
        record = build_record(C1, C2)
        for key, reason in (("binary", "size"), ("lines", "size"), ("files", "size"),
                            ("classes", "class"), ("testsChanged", "tests-changed"),
                            ("triedToPush", "tried-to-push"), ("door", "door")):
            with self.subTest(missing=key):
                broken = {k: v for k, v in record.items() if k != key}
                self.assertIn(reason, self.gates(item(build=broken)))
        self.assertIn("route", self.gates(item(triage=None)))
        self.assertIn("verify", self.gates(item(verify=None)))
        self.assertIn("review", self.gates(item(reviewed=None)))
        self.assertIn("escalated", self.gates(item(reviewed=None)))
        # A verify or review record of another commit than the build's head.
        self.assertIn("verify", self.gates(item(verify=verify_record(C3))))
        self.assertIn("review", self.gates(item(reviewed=reviewed_record(C3))))
        found = self.gates({"id": "BL-001", "factory": {"stage": "merge"}})
        self.assertEqual(found, [r for r in core.PR_REASONS[:10] if r != "mode"])

    def test_would_merge_takes_the_mode_as_on(self):
        self.assertTrue(merge.would_merge(item(), config(merge_mode="off")))
        self.assertFalse(merge.would_merge(item(triage=triage_record("operator-merges")),
                                           config(merge_mode="report")))


# --------------------------------------------------------- first_record ----

class FirstRecordTest(unittest.TestCase):
    def test_a_new_record_is_local_on_the_item_branch(self):
        it = item(pr=None)
        del it["factory"]["pr"]
        rec = merge.first_record(it, config(), NOW)
        self.assertEqual(rec, {"state": "local", "since": at(NOW), "branch": BRANCH,
                               "who": "factory", "why": []})
        self.assertEqual(core._validate_pr(rec, "pr"), [])

    def test_who_and_why_come_from_the_gates(self):
        it = item(triage=triage_record("operator-merges"))
        rec = merge.first_record(it, config(merge_mode="off"), NOW)
        self.assertEqual((rec["who"], rec["why"]), ("operator", ["mode", "route"]))

    def test_an_open_pull_request_keeps_its_facts_and_is_pushed_again(self):
        # A rebuild: the new head is not the one on GitHub, so it is local
        # again, with the number and the head kept (the lease of the push).
        it = item(head=C3, pr=open_pr(head=C2, seen={"mergeable": "CONFLICTING",
                                                     "checks": "passed", "failed": []},
                                      takenOver=True, why=["taken-over"], who="operator"))
        rec = merge.first_record(it, config(), NOW)
        self.assertEqual(rec, {"state": "local", "since": at(NOW), "branch": BRANCH,
                               "number": 5, "url": URL, "head": C2, "who": "factory",
                               "why": []})

    def test_an_open_record_whose_head_was_reviewed_stays_open(self):
        rec = merge.first_record(item(pr=open_pr(head=C2)), config(), NOW)
        self.assertEqual((rec["state"], rec["head"], rec["number"]), ("open", C2, 5))

    def test_a_merged_or_closed_record_keeps_only_its_branch_and_lease(self):
        merged = merge.first_record(item(head=C3, pr=open_pr(state="merged")), config(), NOW)
        self.assertEqual(merged, {"state": "local", "since": at(NOW), "branch": BRANCH,
                                  "who": "factory", "why": []})
        closed = merge.first_record(item(head=C3, pr=open_pr(state="closed")), config(), NOW)
        self.assertEqual(closed["head"], C2)
        self.assertNotIn("number", closed)


# ----------------------------------------------------------------- text ----

HOSTILE = ("Hi @octocat and @team/admins, fixes #12 and o/r#7 <b>bold</b><script>x</script>"
           "\nsecond line\x1b[31m red\x07 at /Users/someone/secret/key.txt and ~/notes/plan.md")


def hostile_item():
    it = item()
    obj = it["factory"]
    it["name"] = HOSTILE[:200]
    obj["build"].update(summary=HOSTILE, choices=[{"question": HOSTILE[:160],
                                                   "choice": HOSTILE[:300], "why": HOSTILE[:300]}],
                        followUps=[HOSTILE[:300]], testsChanged=["tests/@me_test.py"],
                        door={"name": "@db #9", "matched": "path db/<x>.sql"})
    obj["decisions"] = [{"id": "Q1", "question": HOSTILE[:160], "reversible": True,
                         "raisedAt": at(NOW), "raisedBy": "factory",
                         "options": [{"key": "a", "label": "@a #1", "leadsTo": "x"},
                                     {"key": "b", "label": "<i>b</i>", "leadsTo": "y"}],
                         "answer": {"by": "operator", "at": at(NOW), "via": "tab",
                                    "option": "a"}},
                        {"id": "Q2", "question": "Written?", "reversible": True,
                         "raisedAt": at(NOW), "raisedBy": "factory", "options": [],
                         "answer": {"by": "operator", "at": at(NOW), "via": "cli",
                                    "text": HOSTILE[:1000]}}]
    obj["assumptions"] = [{"question": HOSTILE[:160], "answer": HOSTILE[:400], "source": None}]
    obj["verify"]["commands"] = [{"name": "@tests #3", "exit": 0, "seconds": 1.0},
                                 {"name": "lint", "exit": 1, "seconds": 1.0,
                                  "output": "SECRET OUTPUT @leak"}]
    obj["verify"]["baseTests"] = "fail"
    obj["reviewed"].update(reason=HOSTILE[:1000], findings=[
        {"severity": "should", "file": "docs/@x.md", "line": 3, "text": HOSTILE[:500]}],
        withheld=["docs/@big.bin: a binary file #4"])
    return it


class SafeTest(unittest.TestCase):
    def test_each_kind_of_text_is_made_harmless(self):
        z = merge.ZWSP
        self.assertEqual(merge.safe("hi @octocat", 100), f"hi @{z}octocat")
        self.assertEqual(merge.safe("fixes #12", 100), f"fixes #{z}12")
        self.assertEqual(merge.safe("a #b stays", 100), "a #b stays")
        self.assertEqual(merge.safe("<b>x</b>", 100), "&lt;b>x&lt;/b>")
        self.assertEqual(merge.safe("one\ntwo\r\nthree", 100), "one two three")
        self.assertEqual(merge.safe("at /Users/someone/x/y.txt now", 100),
                         f"at {fgit.ELLIPSIS}/y.txt now")
        self.assertNotIn("\x1b", merge.safe("red\x1b[31m", 100))

    def test_it_is_cut_to_the_limit(self):
        self.assertLessEqual(len(merge.safe("@a " * 100, 50)), 50)
        self.assertLessEqual(len(merge.safe("x" * 500, 120)), 120)

    def test_the_title(self):
        self.assertEqual(merge.title(item()), "BL-001: Add the guide")
        title = merge.title(hostile_item())
        self.assertLessEqual(len(title), 120)
        self.assert_harmless(title)
        self.assertNotIn("\n", title)

    def assert_harmless(self, text):
        import re
        self.assertIsNone(re.search(r"@[A-Za-z0-9]", text), text)
        self.assertIsNone(re.search(r"#[0-9]", text), text)
        self.assertNotIn("<", text)
        self.assertNotIn("/Users/", text)
        self.assertNotIn("someone", text)
        self.assertNotIn("\x1b", text)
        self.assertNotIn("\x07", text)

    def test_a_hostile_body_holds_nothing_raw(self):
        text = merge.body(hostile_item())
        self.assert_harmless(text)
        self.assertNotIn("SECRET OUTPUT", text)         # never a command's output
        for line in text.split("\n"):
            self.assertNotIn("\r", line)
        self.assertLessEqual(len(text), merge.BODY_MAX)

    def test_the_body_has_every_section(self):
        it = hostile_item()
        it["factory"]["build"]["summary"] = "Added the guide."
        text = merge.body(it)
        for heading in ("## Choices the build made", "## Decisions", "## Assumptions",
                        "## Verification", "## Review", "## Flags", "## Left out on purpose"):
            self.assertIn(heading, text)
        self.assertTrue(text.startswith("Added the guide."))
        self.assertTrue(text.endswith("Built by the backlog factory from BL-001."))
        self.assertIn("passed", text)
        self.assertIn("failed", text)
        self.assertIn("lint", text)
        self.assertIn("pass", text.split("## Review")[1])
        self.assertIn("one-way door", text)
        self.assertIn("changes existing tests", text)
        self.assertIn("binary file", text)              # the withheld reason

    def test_a_plain_body(self):
        text = merge.body(item())
        self.assertIn("- Where?: docs/. Why: The convention.", text)
        self.assertIn("- tests: passed", text)
        self.assertIn("Verdict: pass.", text)
        self.assertIn("It does what the item asks.", text)
        self.assertIn("## Flags\n\nNone.", text)
        self.assertIn("- Link it from the README.", text)
        self.assertIn("## Decisions\n\nNone.", text)


# ----------------------------------------------------------------- view ----

class Gh(unittest.TestCase):
    """A fake gh that logs each call (its arguments, its stdin and whether
    the backlog's write lock was free) and answers from a plan: a key
    "<gh's first two arguments>" names one answer, or a list of answers for
    the first, second, ... call ({"out", "err", "code"})."""

    lock_dir = None

    def fake(self, plan):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(os.path.realpath(folder.name))
        self.plan_path, self.log_path = base / "plan.json", base / "calls.jsonl"
        self.plan_path.write_text(json.dumps(plan))
        lock_dir = str(self.lock_dir or base)
        script = f"""#!{sys.executable}
import fcntl, json, os, sys
PLAN, LOG, LOCKDIR = {str(self.plan_path)!r}, {str(self.log_path)!r}, {lock_dir!r}
args = sys.argv[1:]
data = sys.stdin.read() if "--body-file" in args else ""
free = True
fd = os.open(LOCKDIR, os.O_RDONLY)
try:
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    fcntl.flock(fd, fcntl.LOCK_UN)
except BlockingIOError:
    free = False
os.close(fd)
key = " ".join(args[:2])
seen = 0
if os.path.exists(LOG):
    with open(LOG) as f:
        seen = sum(1 for line in f if json.loads(line)["key"] == key)
with open(LOG, "a") as f:
    f.write(json.dumps({{"key": key, "args": args, "stdin": data, "lockFree": free}}) + "\\n")
with open(PLAN) as f:
    answer = json.load(f).get(key, {{}})
if isinstance(answer, list):
    answer = answer[min(seen, len(answer) - 1)]
sys.stderr.write(answer.get("err", ""))
sys.stdout.write(answer.get("out", ""))
sys.exit(answer.get("code", 0))
"""
        fake_gh(self, script)

    def replan(self, plan):
        self.plan_path.write_text(json.dumps(plan))

    def calls(self):
        if not self.log_path.exists():
            return []
        return [json.loads(line) for line in self.log_path.read_text().splitlines()]


def view_answer(state="OPEN", mergeable="MERGEABLE", head=C2, checks=None):
    return {"out": json.dumps({"state": state, "mergeable": mergeable, "headRefOid": head,
                               "statusCheckRollup": checks or [], "url": URL})}


class ViewTest(Gh):
    def view(self, checks, **kw):
        self.fake({"pr view": view_answer(checks=checks, **kw)})
        return merge.view(SLUG, 5)

    def test_the_call(self):
        self.view([])
        self.assertEqual(self.calls()[0]["args"],
                         ["pr", "view", "5", "--repo", SLUG, "--json",
                          "state,mergeable,headRefOid,statusCheckRollup,url"])

    def test_no_checks(self):
        self.assertEqual(self.view([]), {"state": "OPEN", "mergeable": "MERGEABLE", "head": C2,
                                         "checks": "none", "failed": []})

    def test_each_check_shape(self):
        run = {"__typename": "CheckRun", "name": "tests", "status": "COMPLETED",
               "conclusion": "SUCCESS"}
        ctx = {"__typename": "StatusContext", "context": "ci/lint", "state": "SUCCESS"}
        self.assertEqual(self.view([run, ctx])["checks"], "passed")
        for conclusion in ("FAILURE", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED",
                           "STARTUP_FAILURE"):
            with self.subTest(conclusion=conclusion):
                got = self.view([run, dict(run, name="build", conclusion=conclusion)])
                self.assertEqual((got["checks"], got["failed"]), ("failed", ["build"]))
        for state in ("FAILURE", "ERROR"):
            with self.subTest(state=state):
                got = self.view([dict(ctx, state=state)])
                self.assertEqual((got["checks"], got["failed"]), ("failed", ["ci/lint"]))
        for pending in (dict(run, status="IN_PROGRESS", conclusion=None),
                        dict(run, status="QUEUED", conclusion=""),
                        dict(ctx, state="PENDING"), dict(ctx, state="EXPECTED")):
            with self.subTest(pending=pending):
                self.assertEqual(self.view([run, pending])["checks"], "pending")
        # A failure wins over a pending check.
        got = self.view([dict(run, status="IN_PROGRESS", conclusion=None),
                         dict(ctx, state="ERROR")])
        self.assertEqual(got["checks"], "failed")
        for neutral in ("NEUTRAL", "SKIPPED"):
            self.assertEqual(self.view([dict(run, conclusion=neutral)])["checks"], "passed")

    def test_failed_names_are_bounded(self):
        run = {"name": "x" * 300 + "\n@a", "status": "COMPLETED", "conclusion": "FAILURE"}
        got = self.view([run] * 15)
        self.assertEqual(len(got["failed"]), core.FAILED_CHECKS_MAX)
        self.assertTrue(all(len(n) <= core.CHECK_NAME_MAX and "\n" not in n
                            for n in got["failed"]))

    def test_an_answer_that_is_not_understood_is_an_error(self):
        for out in ("not json", "[]", json.dumps({"state": "OPEN", "headRefOid": "x"}),
                    json.dumps({"state": "WHAT", "headRefOid": C2, "mergeable": "MERGEABLE",
                                "statusCheckRollup": []}),
                    json.dumps({"state": "OPEN", "headRefOid": C2, "mergeable": "MERGEABLE",
                                "statusCheckRollup": "x"})):
            with self.subTest(out=out):
                self.fake({"pr view": {"out": out}})
                with self.assertRaises(fgit.GhError) as caught:
                    merge.view(SLUG, 5)
                self.assertEqual(caught.exception.kind, "other")

    def test_an_unknown_mergeable_is_none(self):
        self.assertIsNone(self.view([], mergeable="SOMETHING")["mergeable"])


# --------------------------------------------------------------- decide ----

class DecideTest(unittest.TestCase):
    def decide(self, it=None, cfg=None, s=None, now=NOW):
        return merge.decide(it or item(pr=open_pr()), cfg or config(), s or seen(), now)

    def test_merged(self):
        self.assertEqual(self.decide(s=seen(state="MERGED")), {"do": "shipped"})

    def test_closed(self):
        self.assertEqual(self.decide(s=seen(state="CLOSED")),
                         {"do": "park", "reason": "the pull request was closed without merging"})

    def test_a_head_the_launcher_did_not_push_is_taken_over(self):
        got = self.decide(s=seen(head=C3))
        self.assertEqual(got["do"], "note")
        self.assertEqual((got["pr"]["takenOver"], got["pr"]["who"], got["pr"]["why"]),
                         (True, "operator", ["taken-over"]))
        self.assertEqual(core._validate_pr(got["pr"], "pr"), [])

    def test_after_a_take_over_only_the_merge_or_the_close_counts(self):
        it = item(pr=open_pr(takenOver=True, who="operator", why=["taken-over"]))
        for s in (seen(head=C3), seen(head=C3, mergeable="CONFLICTING"),
                  seen(head=C3, checks="failed", failed=["ci"]), seen(head=C2)):
            with self.subTest(s=s):
                self.assertEqual(self.decide(it, s=s), {"do": "nothing"})
        self.assertEqual(self.decide(it, s=seen(state="MERGED", head=C3)), {"do": "shipped"})
        self.assertEqual(self.decide(it, s=seen(state="CLOSED", head=C3))["do"], "park")

    def test_a_conflict_goes_back(self):
        self.assertEqual(self.decide(s=seen(mergeable="CONFLICTING")),
                         {"do": "back", "evidence": "the pull request conflicts with main"})

    def test_a_failed_check_goes_back(self):
        self.assertEqual(self.decide(s=seen(checks="failed", failed=["ci / tests", "lint"])),
                         {"do": "back", "evidence": "these checks failed: ci / tests, lint"})

    def test_pending_checks_are_waited_for_then_given_to_the_operator(self):
        got = self.decide(s=seen(checks="pending"))
        self.assertEqual(got["do"], "note")
        self.assertEqual(got["pr"]["checksSince"], at(NOW))
        self.assertEqual((got["pr"]["who"], got["pr"]["why"]), ("factory", []))
        short = item(pr=open_pr(checksSince=at(NOW - timedelta(minutes=59)),
                                seen={"mergeable": "MERGEABLE", "checks": "pending",
                                      "failed": []}))
        self.assertEqual(self.decide(short, s=seen(checks="pending")), {"do": "nothing"})
        past = item(pr=open_pr(checksSince=at(NOW - timedelta(minutes=61)),
                               seen={"mergeable": "MERGEABLE", "checks": "pending",
                                     "failed": []}))
        got = self.decide(past, s=seen(checks="pending"))
        self.assertEqual((got["pr"]["who"], got["pr"]["why"]), ("operator", ["checks-timeout"]))
        # It stays the operator's when the checks pass later.
        later = item(pr=got["pr"])
        got = self.decide(later, s=seen(checks="passed"))
        self.assertEqual((got["pr"]["who"], got["pr"]["why"]), ("operator", ["checks-timeout"]))
        self.assertNotIn("checksSince", got["pr"])

    def test_merge_when_every_gate_passes(self):
        self.assertEqual(self.decide(), {"do": "merge"})
        self.assertEqual(self.decide(s=seen(checks="none")), {"do": "merge"})

    def test_no_merge_unless_github_says_mergeable(self):
        for mergeable in ("UNKNOWN", None):
            got = self.decide(s=seen(mergeable=mergeable))
            self.assertEqual(got["do"], "note")
            self.assertEqual(got["pr"]["who"], "factory")

    def test_a_merge_already_asked_is_not_asked_again(self):
        it = item(pr=open_pr(mergeAsked=at(NOW - timedelta(minutes=10)),
                             seen={"mergeable": "MERGEABLE", "checks": "passed", "failed": []}))
        self.assertEqual(self.decide(it), {"do": "nothing"})

    def test_a_refused_merge_stays_the_operators(self):
        it = item(pr=open_pr(who="operator", why=["refused"]))
        got = self.decide(it)
        self.assertEqual((got["do"], got["pr"]["who"], got["pr"]["why"]),
                         ("note", "operator", ["refused"]))

    def test_a_failed_gate_is_a_note_for_the_operator(self):
        it = item(triage=triage_record("operator-merges"), pr=open_pr())
        got = self.decide(it)
        self.assertEqual((got["do"], got["pr"]["who"], got["pr"]["why"]),
                         ("note", "operator", ["route"]))
        self.assertEqual(got["pr"]["seen"], {"mergeable": "MERGEABLE", "checks": "passed",
                                             "failed": []})
        self.assertNotIn("wouldMerge", got["pr"])

    def test_report_mode_records_would_merge(self):
        got = self.decide(cfg=config(merge_mode="report"))
        self.assertEqual((got["do"], got["pr"]["who"], got["pr"]["why"],
                          got["pr"]["wouldMerge"]), ("note", "operator", ["mode"], True))
        got = self.decide(cfg=config(merge_mode="report"), s=seen(checks="pending"))
        self.assertFalse(got["pr"]["wouldMerge"])

    def test_a_pushed_head_that_was_not_reviewed_never_merges(self):
        it = item(pr=open_pr())
        it["factory"]["reviewed"]["head"] = C3
        got = self.decide(it)
        self.assertEqual(got["do"], "note")
        self.assertIn("review", got["pr"]["why"])

    def test_nothing_when_the_record_would_not_change(self):
        it = item(triage=triage_record("operator-merges"),
                  pr=open_pr(who="operator", why=["route"],
                             seen={"mergeable": "MERGEABLE", "checks": "passed", "failed": []}))
        self.assertEqual(self.decide(it), {"do": "nothing"})


# --------------------------------------------------------- git projects ----

class Project(Gh):
    """A git_project whose item BL-001 is at merge: its branch in the main
    repository holds one commit on main (docs/guide.md added), with build,
    verify and review records naming it."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.scratch = Path(os.path.realpath(folder.name))
        patcher = mock.patch.dict(os.environ, {
            "BACKLOG_FACTORY_MACHINE_DIR": str(self.scratch / "machine")})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.work = Path(temporary_work_dir(self))
        p = git_project(self)
        self.root, self.backlog, self.remote = p["root"], p["backlog"], p["remote"]
        self.lock_dir = self.backlog.parent
        self.slug = mock.patch.object(fgit, "remote_slug", return_value=SLUG)
        self.slug.start()
        self.addCleanup(self.slug.stop)
        self.cfg = config(merge_mode="off")
        self.base = self.git("rev-parse", "main").strip()
        self.head = plumbed_commit(self.root, self.base, {"docs/guide.md": "# Guide\n"},
                                   message="BL-001: Add the guide")
        fixture_git(self.root, "branch", BRANCH, self.head)
        self.state = copy.deepcopy(store.EMPTY_STATE)

    def git(self, *args):
        return fixture_git(self.root, *args)

    def remote_head(self, ref):
        done = subprocess.run(["git", "--git-dir", str(self.remote), "rev-parse", "--verify",
                               "--quiet", ref], capture_output=True, text=True)
        return done.stdout.strip() or None

    def set_row(self, pr=None, head=None, **records):
        head = head or self.head
        data = core.load(self.backlog)
        if not data["items"]:
            core.add_item(data, name="Add the guide", description="Add a guide.")
        obj = item(head=head, base=self.base, pr=pr)["factory"]
        obj.update(records)
        obj = {k: v for k, v in obj.items() if v is not None}
        core.set_factory(data, "BL-001", obj)
        core.save(self.backlog, data)

    def row(self):
        return core.get_item(core.load(self.backlog), "BL-001")

    def step(self, now=NOW, cfg=None):
        return merge.tick_step(self.backlog, cfg or self.cfg, self.state, now)

    def opening(self):
        return {"pr list": [{"out": "[]"}, {"out": json.dumps([{"number": 5, "url": URL}])}],
                "pr create": {"out": URL + "\n"}}


class PushAndOpenTest(Project):
    def test_it_pushes_the_reviewed_head_and_creates_the_pull_request(self):
        self.set_row()
        self.fake(self.opening())
        facts = merge.push_and_open(self.backlog, self.row(), self.cfg)
        self.assertEqual(facts, {"number": 5, "url": URL, "head": self.head})
        self.assertEqual(self.remote_head("refs/heads/" + BRANCH), self.head)
        calls = self.calls()
        self.assertEqual([c["key"] for c in calls], ["pr list", "pr create", "pr list"])
        self.assertEqual(calls[0]["args"], ["pr", "list", "--repo", SLUG, "--head", BRANCH,
                                            "--state", "open", "--json", "number,url"])
        self.assertEqual(calls[1]["args"], ["pr", "create", "--repo", SLUG, "--base", "main",
                                            "--head", BRANCH, "--title",
                                            "BL-001: Add the guide", "--body-file", "-"])
        self.assertEqual(calls[1]["stdin"], merge.body(self.row()))
        for call in calls:
            self.assertIn("--repo", call["args"])

    def test_an_open_pull_request_is_updated_not_duplicated(self):
        self.set_row()
        self.fake({"pr list": {"out": json.dumps([{"number": 9, "url": URL}])}})
        facts = merge.push_and_open(self.backlog, self.row(), self.cfg)
        self.assertEqual(facts["number"], 9)
        calls = self.calls()
        self.assertEqual([c["key"] for c in calls], ["pr list", "pr edit"])
        self.assertEqual(calls[1]["args"], ["pr", "edit", "9", "--repo", SLUG, "--title",
                                            "BL-001: Add the guide", "--body-file", "-"])

    def test_after_a_rebuild_it_pushes_with_the_lease_of_the_last_push(self):
        self.set_row()
        self.fake({"pr list": {"out": json.dumps([{"number": 5, "url": URL}])}})
        merge.push_and_open(self.backlog, self.row(), self.cfg)
        new = plumbed_commit(self.root, self.base, {"docs/guide.md": "# Guide 2\n"})
        self.git("branch", "-f", BRANCH, new)
        self.set_row(head=new, pr={"state": "local", "since": at(NOW), "branch": BRANCH,
                                   "number": 5, "url": URL, "head": self.head})
        merge.push_and_open(self.backlog, self.row(), self.cfg)
        self.assertEqual(self.remote_head("refs/heads/" + BRANCH), new)

    def test_a_remote_branch_someone_else_moved_is_not_replaced(self):
        self.set_row()
        self.fake({"pr list": {"out": json.dumps([{"number": 5, "url": URL}])}})
        merge.push_and_open(self.backlog, self.row(), self.cfg)
        theirs = plumbed_commit(self.root, self.head, {"docs/theirs.md": "x\n"})
        self.git("push", "-q", "origin", f"{theirs}:refs/heads/{BRANCH}")
        new = plumbed_commit(self.root, self.base, {"docs/guide.md": "# Guide 2\n"})
        self.git("branch", "-f", BRANCH, new)
        self.set_row(head=new, pr={"state": "local", "since": at(NOW), "branch": BRANCH,
                                   "number": 5, "url": URL, "head": self.head})
        with self.assertRaises(fgit.GitError) as caught:
            merge.push_and_open(self.backlog, self.row(), self.cfg)
        self.assertEqual(caught.exception.kind, "refused")
        self.assertEqual(self.remote_head("refs/heads/" + BRANCH), theirs)

    def test_a_remote_that_is_not_on_github(self):
        self.slug.stop()
        self.set_row()
        self.fake(self.opening())
        with self.assertRaises(fgit.GitError) as caught:
            merge.push_and_open(self.backlog, self.row(), self.cfg)
        self.assertEqual((caught.exception.kind, caught.exception.text),
                         ("other", "the remote is not a GitHub repository"))
        self.slug.start()
        self.assertIsNone(self.remote_head("refs/heads/" + BRANCH))
        self.assertEqual(self.calls(), [])

    def test_a_gh_that_is_missing(self):
        self.set_row()
        with mock.patch.dict(os.environ, {fgit.GH_ENV: str(self.scratch / "no-gh")}):
            with self.assertRaises(fgit.GhError) as caught:
                merge.push_and_open(self.backlog, self.row(), self.cfg)
        self.assertEqual(caught.exception.kind, "missing")

    def test_a_gh_that_is_not_logged_in(self):
        self.set_row()
        self.fake({"pr list": {"err": "To get started with GitHub CLI, please run:  "
                                      "gh auth login\n", "code": 4}})
        with self.assertRaises(fgit.GhError) as caught:
            merge.push_and_open(self.backlog, self.row(), self.cfg)
        self.assertEqual(caught.exception.kind, "auth")

    def test_a_tip_that_moved_after_the_review_is_not_pushed(self):
        self.set_row()
        other = plumbed_commit(self.root, self.base, {"docs/guide.md": "# Other\n"})
        self.git("branch", "-f", BRANCH, other)
        self.fake(self.opening())
        with self.assertRaises(fgit.GitError) as caught:
            merge.push_and_open(self.backlog, self.row(), self.cfg)
        self.assertEqual(caught.exception.kind, "refused")
        self.assertIsNone(self.remote_head("refs/heads/" + BRANCH))
        self.assertEqual(self.calls(), [])

    def test_only_a_row_whose_records_name_the_same_head_is_pushed(self):
        cases = {"verify failed": {"verify": verify_record(self.head, passed=False)},
                 "verify of another head": {"verify": verify_record(C3)},
                 "review of another head": {"reviewed": reviewed_record(C3)},
                 "review asked for changes": {"reviewed": reviewed_record(self.head,
                                                                          verdict="changes")},
                 "no review": {"reviewed": None}}
        self.fake(self.opening())
        for name, records in cases.items():
            with self.subTest(case=name):
                self.set_row(**records)
                with self.assertRaises(fgit.GitError):
                    merge.push_and_open(self.backlog, self.row(), self.cfg)
        self.assertIsNone(self.remote_head("refs/heads/" + BRANCH))
        self.assertEqual(self.calls(), [])


class RecordOpenTest(Project):
    def test_it_records_the_open_pull_request(self):
        self.set_row(pr={"state": "local", "since": at(NOW - timedelta(hours=1)),
                         "branch": BRANCH, "who": "operator", "why": ["mode"]})
        since = self.row()["factory"]["stageSince"]
        with core.write_lock(self.backlog):
            done = merge.record_open(self.backlog, "BL-001",
                                     {"number": 5, "url": URL, "head": self.head}, NOW, since)
        self.assertEqual(done, {"item": "BL-001", "line": "factory: BL-001 pull request #5 opened",
                                "events": [["pr-opened", {"item": "BL-001", "number": 5}]]})
        self.assertEqual(self.row()["factory"]["pr"], {
            "state": "open", "since": at(NOW), "branch": BRANCH, "number": 5, "url": URL,
            "head": self.head, "who": "operator", "why": ["mode"]})

    def test_it_refuses_an_item_that_moved(self):
        self.set_row()
        with core.write_lock(self.backlog), self.assertRaises(intake.Changed):
            merge.record_open(self.backlog, "BL-001", {"number": 5, "url": URL,
                                                       "head": self.head}, NOW, "an old since")
        self.set_row(stage="build")
        with core.write_lock(self.backlog), self.assertRaises(intake.Changed):
            merge.record_open(self.backlog, "BL-001", {"number": 5, "url": URL,
                                                       "head": self.head}, NOW)


class StepOpenTest(Project):
    def test_build_mode_report_leaves_a_local_item_alone(self):
        self.set_row()
        before = self.row()
        self.fake(self.opening())
        out = self.step(cfg=config(merge_mode="off", build_mode="report"))
        self.assertEqual(out, {"events": [], "lines": []})
        self.assertEqual(self.row(), before)
        self.assertEqual(self.calls(), [])
        self.assertIsNone(self.remote_head("refs/heads/" + BRANCH))

    def test_build_mode_on_pushes_and_records_it(self):
        self.set_row()
        self.fake(self.opening())
        out = self.step()
        self.assertEqual(out["lines"], ["factory: BL-001 pull request #5 opened"])
        self.assertIn(["pr-opened", {"item": "BL-001", "number": 5}], out["events"])
        pr = self.row()["factory"]["pr"]
        self.assertEqual((pr["state"], pr["number"], pr["url"], pr["head"]),
                         ("open", 5, URL, self.head))
        self.assertTrue(all(c["lockFree"] for c in self.calls()))
        self.assertIsNone(self.state["mergeError"])

    def test_a_row_that_moved_during_the_push_is_left_alone(self):
        self.set_row()
        self.fake(self.opening())
        real = merge.push_and_open

        def moved(*args, **kwargs):
            facts = real(*args, **kwargs)
            with core.write_lock(self.backlog):
                data = core.load(self.backlog)
                obj = dict(core.get_item(data, "BL-001")["factory"], stageSince=at(NOW))
                core.set_factory(data, "BL-001", obj)
                core.save(self.backlog, data)
            return facts

        with mock.patch.object(merge, "push_and_open", moved):
            out = self.step()
        self.assertEqual(out["lines"], [])
        self.assertEqual(self.row()["factory"]["pr"]["state"], "local")

    def test_the_remote_not_on_github_is_a_merge_error(self):
        self.slug.stop()
        self.set_row()
        self.fake(self.opening())
        out = self.step()
        self.slug.start()
        self.assertEqual(self.state["mergeError"]["reason"],
                         "the remote is not a GitHub repository")
        self.assertEqual(out["events"], [["merge-failed", {
            "reason": "the remote is not a GitHub repository"}]])
        self.assertEqual(self.row()["factory"]["pr"]["state"], "local")

    def test_a_moved_tip_is_recorded_and_not_pushed(self):
        self.set_row()
        other = plumbed_commit(self.root, self.base, {"docs/guide.md": "# Other\n"})
        self.git("branch", "-f", BRANCH, other)
        self.fake(self.opening())
        self.step()
        self.assertIn("BL-001", self.state["mergeError"]["reason"])
        self.assertIsNone(self.remote_head("refs/heads/" + BRANCH))
        self.assertEqual(self.calls(), [])

    def test_through_the_tick_with_one_commit(self):
        self.set_row()
        cfg = store.load_config(self.backlog)
        cfg.update(enabled=True)
        cfg["probe"]["enabled"] = False
        cfg["stages"]["build"]["mode"] = "on"
        store.save_config(self.backlog, cfg)
        self.git("add", "--", "docs/backlog")
        self.git("commit", "-q", "-m", "the row")
        self.fake(self.opening())
        count = int(self.git("rev-list", "--count", "HEAD").strip())

        def runner(*args, **kwargs):
            raise AssertionError("no run may start")

        result = factory.tick(self.backlog, runner=runner, now=NOW, stages={}, jobs={})
        self.assertEqual(result["outcome"], "idle")
        self.assertEqual(int(self.git("rev-list", "--count", "HEAD").strip()), count + 1)
        self.assertIn("factory: BL-001 pull request #5 opened",
                      self.git("log", "-1", "--format=%B"))
        found = [e for e in events.recent(self.backlog, 50) if e["type"] == "pr-opened"]
        self.assertEqual([(e["item"], e["number"]) for e in found], [("BL-001", 5)])
        self.assertEqual(self.row()["factory"]["pr"]["state"], "open")


class StepWatchTest(Project):
    def setUp(self):
        super().setUp()
        self.git("push", "-q", "origin", f"{BRANCH}:{BRANCH}")
        self.set_row(pr=open_pr(head=self.head))

    def merged_on_github(self, files=None):
        """The remote's main gains the squash of the pull request."""
        merged = plumbed_commit(self.root, self.base, files or {"docs/guide.md": "# Guide\n"},
                                message="BL-001: Add the guide (#5)")
        self.git("push", "-q", "origin", f"{merged}:refs/heads/main")
        return merged

    def work_folder(self):
        folder = store.item_work_dir(self.backlog, "BL-001")
        (folder / "verify").mkdir(parents=True)
        (folder / "verify" / "x.txt").write_text("x\n")
        return folder

    def test_a_merged_pull_request_ships(self):
        merged = self.merged_on_github()
        folder = self.work_folder()
        self.fake({"pr view": view_answer(state="MERGED", head=self.head)})
        out = self.step()
        row = self.row()
        self.assertEqual(row["status"], "shipped")
        self.assertIn({"label": "Pull request", "url": URL}, row["artifacts"])
        self.assertEqual((row["factory"]["stage"], row["factory"]["pr"]["state"]),
                         ("done", "merged"))
        self.assertIn(["pr-merged", {"item": "BL-001", "number": 5, "by": "operator"}],
                      out["events"])
        self.assertIn("factory: BL-001 merged", out["lines"])
        self.assertFalse(folder.exists())
        self.assertIsNone(fgit.head_of(self.root, "refs/heads/" + BRANCH))
        self.assertEqual(self.git("rev-parse", "main").strip(), merged)
        self.assertIn(["main-updated", {"result": "fast-forward", "by": 1}], out["events"])
        self.assertIsNone(self.state["mainBehind"])
        self.assertEqual(core.validate(core.load(self.backlog)), [])

    def test_a_diverged_main_is_merged(self):
        merged = self.merged_on_github()
        (self.root / "notes.txt").write_text("mine\n")
        self.git("add", "--", "notes.txt")
        self.git("commit", "-q", "-m", "local work")
        self.fake({"pr view": view_answer(state="MERGED", head=self.head)})
        out = self.step()
        parents = self.git("rev-list", "--parents", "-n", "1", "main").split()[1:]
        self.assertIn(merged, parents)
        self.assertIn(["main-updated", {"result": "merged", "by": 1}], out["events"])

    def test_a_dirty_main_is_left_behind_and_retried(self):
        merged = self.merged_on_github({"docs/guide.md": "# Guide\n", "README.md": "# New\n"})
        (self.root / "README.md").write_text("# Mine\n")
        self.fake({"pr view": view_answer(state="MERGED", head=self.head)})
        out = self.step()
        behind = self.state["mainBehind"]
        self.assertEqual((behind["by"], behind["since"]), (1, at(NOW)))
        self.assertTrue(behind["reason"])
        self.assertIn(["main-behind", {"by": 1, "reason": behind["reason"]}], out["events"])
        self.assertNotEqual(self.git("rev-parse", "main").strip(), merged)
        # Still dirty: tried again, nothing new said.
        out = self.step(NOW + timedelta(minutes=10))
        self.assertEqual([e for e in out["events"] if e[0].startswith("main-")], [])
        self.assertEqual(self.state["mainBehind"]["since"], at(NOW))
        # Cleaned: the next tick brings it up to date.
        self.git("checkout", "--", "README.md")
        out = self.step(NOW + timedelta(minutes=20))
        self.assertEqual(self.git("rev-parse", "main").strip(), merged)
        self.assertIsNone(self.state["mainBehind"])
        self.assertIn(["main-updated", {"result": "fast-forward", "by": 1}], out["events"])
        self.assertEqual(len([c for c in self.calls() if c["key"] == "pr view"]), 1)

    def test_a_closed_pull_request_parks(self):
        folder = self.work_folder()
        self.fake({"pr view": view_answer(state="CLOSED", head=self.head)})
        out = self.step()
        obj = self.row()["factory"]
        self.assertEqual((obj["stage"], obj["parkedFrom"], obj["parkedReason"], obj["pr"]["state"]),
                         ("parked", "merge", "the pull request was closed without merging",
                          "closed"))
        self.assertEqual(out["lines"], ["factory: BL-001 parked at merge"])
        self.assertFalse(folder.exists())
        self.assertIsNone(fgit.head_of(self.root, "refs/heads/" + BRANCH))

    def test_a_conflict_goes_back_to_build_then_parks(self):
        self.fake({"pr view": view_answer(mergeable="CONFLICTING", head=self.head)})
        out = self.step()
        obj = self.row()["factory"]
        self.assertEqual(obj["stage"], "build")
        self.assertEqual((obj["rework"]["count"], obj["rework"]["from"], obj["rework"]["evidence"]),
                         (1, "merge", "the pull request conflicts with main"))
        self.assertEqual(obj["pr"]["number"], 5)
        self.assertEqual(out["lines"], ["factory: BL-001 merge -> build"])
        self.assertIn(["sent-back-to-build", {"item": "BL-001", "from": "merge", "count": 1}],
                      out["events"])
        self.set_row(pr=open_pr(head=self.head), rework=obj["rework"])
        out = self.step(NOW + timedelta(minutes=10))
        obj = self.row()["factory"]
        self.assertEqual(obj["stage"], "parked")
        self.assertEqual(obj["parkedReason"], "merge: the pull request conflicts with main")
        self.assertEqual(out["lines"], ["factory: BL-001 parked at merge"])

    def test_a_failed_check_goes_back_with_its_name(self):
        checks = [{"name": "ci / tests", "status": "COMPLETED", "conclusion": "FAILURE"},
                  {"context": "lint", "state": "SUCCESS"}]
        self.fake({"pr view": view_answer(head=self.head, checks=checks)})
        self.step()
        obj = self.row()["factory"]
        self.assertEqual((obj["stage"], obj["rework"]["evidence"]),
                         ("build", "these checks failed: ci / tests"))

    def test_auto_merge_only_when_every_gate_passes(self):
        cfg = config(merge_mode="on")
        self.fake({"pr view": view_answer(head=self.head)})
        out = self.step(cfg=cfg)
        merges = [c["args"] for c in self.calls() if c["key"] == "pr merge"]
        self.assertEqual(merges, [["pr", "merge", "5", "--repo", SLUG, "--squash",
                                   "--delete-branch", "--match-head-commit", self.head]])
        self.assertFalse(any("--admin" in c["args"] for c in self.calls()))
        pr = self.row()["factory"]["pr"]
        self.assertEqual((pr["mergeAsked"], pr["who"]), (at(NOW), "factory"))
        self.assertIn(["pr-merge-asked", {"item": "BL-001", "number": 5}], out["events"])
        # Not asked again; and once GitHub says merged, it ships, merged by the factory.
        self.step(NOW + timedelta(minutes=10), cfg=cfg)
        self.assertEqual(len([c for c in self.calls() if c["key"] == "pr merge"]), 1)
        self.merged_on_github()
        self.replan({"pr view": view_answer(state="MERGED", head=self.head)})
        out = self.step(NOW + timedelta(minutes=20), cfg=cfg)
        self.assertIn(["pr-merged", {"item": "BL-001", "number": 5, "by": "factory"}],
                      out["events"])

    def test_no_merge_when_a_gate_fails(self):
        self.set_row(pr=open_pr(head=self.head), triage=triage_record("operator-merges"))
        self.fake({"pr view": view_answer(head=self.head)})
        self.step(cfg=config(merge_mode="on"))
        self.assertEqual([c["key"] for c in self.calls()], ["pr view"])
        pr = self.row()["factory"]["pr"]
        self.assertEqual((pr["who"], pr["why"]), ("operator", ["route"]))

    def test_a_merge_github_refuses_becomes_the_operators(self):
        cfg = config(merge_mode="on")
        self.fake({"pr view": view_answer(head=self.head),
                   "pr merge": {"err": "GraphQL: Pull request is not mergeable\n", "code": 1}})
        out = self.step(cfg=cfg)
        pr = self.row()["factory"]["pr"]
        self.assertEqual((pr["who"], pr["why"]), ("operator", ["refused"]))
        self.assertNotIn("mergeAsked", pr)
        self.assertTrue(any(e[0] == "pr-refused" for e in out["events"]))
        self.step(NOW + timedelta(minutes=10), cfg=cfg)
        self.assertEqual(len([c for c in self.calls() if c["key"] == "pr merge"]), 1)

    def test_report_mode_records_would_merge(self):
        self.fake({"pr view": view_answer(head=self.head)})
        self.step(cfg=config(merge_mode="report"))
        pr = self.row()["factory"]["pr"]
        self.assertEqual((pr["wouldMerge"], pr["who"], pr["why"]), (True, "operator", ["mode"]))
        self.assertNotIn("pr merge", [c["key"] for c in self.calls()])

    def test_a_taken_over_head_that_later_merges(self):
        theirs = plumbed_commit(self.root, self.head, {"docs/theirs.md": "x\n"})
        self.fake({"pr view": view_answer(head=theirs)})
        out = self.step(cfg=config(merge_mode="on"))
        pr = self.row()["factory"]["pr"]
        self.assertEqual((pr["takenOver"], pr["who"], pr["why"]), (True, "operator",
                                                                  ["taken-over"]))
        self.assertNotIn("pr merge", [c["key"] for c in self.calls()])
        self.replan({"pr view": view_answer(head=theirs, mergeable="CONFLICTING")})
        self.step(NOW + timedelta(minutes=10), cfg=config(merge_mode="on"))
        self.assertEqual(self.row()["factory"]["stage"], "merge")
        self.merged_on_github()
        self.replan({"pr view": view_answer(state="MERGED", head=theirs)})
        out = self.step(NOW + timedelta(minutes=20), cfg=config(merge_mode="on"))
        self.assertIn(["pr-merged", {"item": "BL-001", "number": 5, "by": "operator"}],
                      out["events"])

    def test_a_network_failure_changes_no_row_and_is_said_once(self):
        before = self.row()
        self.fake({"pr view": {"err": "error connecting to api.github.com\n", "code": 1}})
        said = []
        for n in range(3):
            said += self.step(NOW + timedelta(minutes=10 * n))["events"]
        self.assertEqual(self.row(), before)
        self.assertEqual([e[0] for e in said], ["merge-failed"])
        self.assertEqual(self.state["mergeError"]["since"], at(NOW))
        self.replan({"pr view": view_answer(head=self.head)})
        self.step(NOW + timedelta(minutes=40))
        self.assertIsNone(self.state["mergeError"])

    def test_a_network_failure_after_a_merge_leaves_main_marked_behind(self):
        merged = self.merged_on_github()
        data = core.load(self.backlog)
        other = core.add_item(data, name="Another", description="Another.")["id"]
        obj = dict(core.get_item(data, "BL-001")["factory"])
        obj["pr"] = open_pr(head=self.head, number=6)
        core.set_factory(data, other, obj)
        core.save(self.backlog, data)
        self.fake({"pr view": [view_answer(state="MERGED", head=self.head),
                               {"err": "error connecting to api.github.com\n", "code": 1}]})
        out = self.step()
        self.assertEqual(self.row()["status"], "shipped")
        self.assertEqual(self.state["mainBehind"]["by"], None)
        self.assertIn("main-behind", [e[0] for e in out["events"]])
        self.assertIn("merge-failed", [e[0] for e in out["events"]])
        self.assertNotEqual(self.git("rev-parse", "main").strip(), merged)
        self.replan({"pr view": view_answer(head=self.head)})
        self.step(NOW + timedelta(minutes=10))
        self.assertEqual(self.git("rev-parse", "main").strip(), merged)
        self.assertIsNone(self.state["mainBehind"])

    def test_an_auth_failure_leaves_the_item_and_counts_no_attempt(self):
        before = self.row()
        self.fake({"pr view": {"err": "To get started with GitHub CLI, please run:  "
                                      "gh auth login\n", "code": 4}})
        out = self.step()
        self.assertEqual(self.row(), before)
        self.assertEqual(self.row()["factory"]["attempts"], {})
        self.assertIn("gh auth login", self.state["mergeError"]["reason"])
        self.assertEqual([e[0] for e in out["events"]], ["merge-failed"])

    def test_nothing_in_a_blackout_window(self):
        cfg = config(merge_mode="on")
        cfg["blackout"] = [{"days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
                            "start": "00:00", "end": "23:59", "tz": "UTC"}]
        self.fake({"pr view": view_answer(state="MERGED", head=self.head)})
        self.assertEqual(self.step(cfg=cfg), {"events": [], "lines": []})
        self.assertEqual(self.calls(), [])

    def test_nothing_while_stopped(self):
        store.set_stop(self.backlog, "test", NOW)
        self.fake({"pr view": view_answer(state="MERGED", head=self.head)})
        self.step()
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.row()["factory"]["stage"], "merge")

    def test_a_row_that_moved_during_the_view_is_left_alone(self):
        status = self.row()["status"]
        self.fake({"pr view": view_answer(state="MERGED", head=self.head)})
        real = merge.view

        def moved(*args, **kwargs):
            found = real(*args, **kwargs)
            with core.write_lock(self.backlog):
                data = core.load(self.backlog)
                obj = dict(core.get_item(data, "BL-001")["factory"], stage="build",
                           stageSince=at(NOW))
                core.set_factory(data, "BL-001", obj)
                core.save(self.backlog, data)
            return found

        with mock.patch.object(merge, "view", moved):
            out = self.step()
        self.assertEqual(out["lines"], [])
        row = self.row()
        self.assertEqual((row["status"], row["factory"]["stage"]), (status, "build"))

    def test_the_write_lock_is_never_held_during_git_or_gh(self):
        held = []
        real = fgit._run_group

        def checked(argv, *args, **kwargs):
            import fcntl
            fd = os.open(self.lock_dir, os.O_RDONLY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(fd, fcntl.LOCK_UN)
            except BlockingIOError:
                held.append(argv[:3])
            finally:
                os.close(fd)
            return real(argv, *args, **kwargs)

        self.merged_on_github()
        self.fake({"pr view": view_answer(state="MERGED", head=self.head)})
        with mock.patch.object(fgit, "_run_group", checked):
            self.step()
        self.assertEqual(self.row()["factory"]["stage"], "done")
        self.assertEqual(held, [])
        self.assertTrue(self.calls() and all(c["lockFree"] for c in self.calls()))


class SyncTest(Project):
    """How the result of sync_main is kept in state["mainBehind"]."""

    def sync(self, result, behind=None):
        self.state["mainBehind"] = behind
        with mock.patch.object(fgit, "fetch_base", return_value=C1), \
                mock.patch.object(fgit, "sync_main", return_value=result):
            return self.step()

    def test_behind_by_an_unknown_count(self):
        out = self.sync({"result": "behind", "by": None, "reason": "origin/main is not known"},
                        behind={"by": 2, "since": at(NOW - timedelta(hours=1)), "reason": "x"})
        self.assertEqual(self.state["mainBehind"], {"by": None,
                                                    "since": at(NOW - timedelta(hours=1)),
                                                    "reason": "origin/main is not known"})
        self.assertIn(["main-behind", {"by": None, "reason": "origin/main is not known"}],
                      out["events"])
        # It survives a save and a load.
        store.save_state(self.backlog, self.state)
        self.assertEqual(store.load_state(self.backlog)["mainBehind"], self.state["mainBehind"])

    def test_level_clears_it(self):
        out = self.sync({"result": "level", "by": 0, "reason": None},
                        behind={"by": 2, "since": at(NOW), "reason": "x"})
        self.assertIsNone(self.state["mainBehind"])
        self.assertIn(["main-updated", {"result": "level", "by": 0}], out["events"])

    def test_nothing_is_tried_when_nothing_shipped_and_main_is_not_behind(self):
        with mock.patch.object(fgit, "sync_main") as sync:
            self.step()
        sync.assert_not_called()

    def test_the_first_reason_is_kept_when_the_factorys_merge_could_not_be_undone(self):
        first = ("git stopped the merge and could not undo it (x): finish or abort it by hand")
        self.sync({"result": "behind", "by": 1, "reason": "a merge is in progress here"},
                  behind={"by": 1, "since": at(NOW - timedelta(hours=1)), "reason": first})
        self.assertEqual(self.state["mainBehind"]["reason"], first)

    def test_a_fetch_that_fails_after_a_merge_leaves_main_marked_behind(self):
        self.git("push", "-q", "origin", f"{BRANCH}:{BRANCH}")
        self.set_row(pr=open_pr(head=self.head))
        self.fake({"pr view": view_answer(state="MERGED", head=self.head)})
        failure = fgit.GitError("network", "unable to access the remote")
        with mock.patch.object(fgit, "fetch_base", side_effect=failure):
            out = self.step()
        self.assertEqual(self.row()["factory"]["stage"], "done")
        self.assertEqual(self.state["mergeError"]["reason"], "unable to access the remote")
        self.assertIsNone(self.state["mainBehind"]["by"])
        self.assertIn("merge-failed", [e[0] for e in out["events"]])


class SweepTest(Project):
    def test_an_orphan_work_folder_is_swept_and_said_once(self):
        orphan = store.item_work_dir(self.backlog, "BL-009")
        orphan.mkdir(parents=True)
        out = self.step()
        self.assertFalse(orphan.exists())
        self.assertIn(["workspace-swept", {"items": ["BL-009"]}], out["events"])
        self.assertEqual(self.step()["events"], [])

    def test_the_sweep_does_not_wait_for_github(self):
        self.slug.stop()                    # the remote is not a GitHub repository
        self.set_row()
        orphan = store.item_work_dir(self.backlog, "BL-009")
        orphan.mkdir(parents=True)
        out = self.step()
        self.slug.start()
        self.assertFalse(orphan.exists())
        self.assertIn(["workspace-swept", {"items": ["BL-009"]}], out["events"])
        self.assertEqual(self.state["mergeError"]["reason"],
                         "the remote is not a GitHub repository")

    def test_a_problem_the_sweep_reports_is_said_when_it_changes(self):
        problem = [{"id": "BL-009", "reason": "BL-009.gone-1: Permission denied"}]

        def sweep(path, data, problems=None):
            problems.extend(problem)
            return []

        with mock.patch.object(ws, "sweep", sweep):
            first = self.step()["events"]
            second = self.step()["events"]
        self.assertEqual(first, [["workspace-leftover", {
            "item": "BL-009", "left": ["BL-009.gone-1: Permission denied"]}]])
        self.assertEqual(second, [])


if __name__ == "__main__":
    unittest.main()
