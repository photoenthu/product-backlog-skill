"""A whole factory day beside another session's work: selection, a groom, a
triage, the operator's review, the questions and screen runs, one decision
answered through each surface (the CLI, the editor's server, a Telegram
press) and every commit they make never touch another session's staged,
unstaged or untracked files. A fake runner answers every run; no real run is
ever started, Telegram is a local fake, and the machine folder and HOME are
temporary."""
import copy
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path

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
import factory_decisions as decisions  # noqa: E402
import factory_intake as intake  # noqa: E402
import factory_machine as machine  # noqa: E402
import factory_questions as questions  # noqa: E402
import factory_stages as stages  # noqa: E402
import factory_store as store  # noqa: E402
import factory_telegram as telegram  # noqa: E402
import gitsync  # noqa: E402
import prioritize  # noqa: E402
import server  # noqa: E402
from fake_telegram import FakeTelegram, TOKEN  # noqa: E402
from support import temporary_work_dir  # noqa: E402

DAY = datetime(2026, 12, 18, 0, 5, 0, tzinfo=timezone.utc)
SCORES = ("selfContained", "narrow", "unambiguous", "checkable")


def good(structured):
    return {"exitCode": 0, "timedOut": False, "durationMs": 5, "error": None, "stderr": "",
            "result": {"type": "result", "subtype": "success", "is_error": False,
                       "result": "done", "total_cost_usd": 0.01, "modelUsage": {}},
            "structured": structured, "meter": None, "firstMeter": None, "violation": None,
            "tooLarge": False}


GROOM = {"verdict": "stands", "summary": "Still needed.",
         "evidence": [{"kind": "file", "ref": "src/app.py", "note": "nothing here yet"}],
         "brief": {"acceptance": ["It works."], "notInScope": ["Other things."],
                   "paths": ["src/app.py"], "check": "Run it.", "size": "small"}}
# unambiguous 1: the route is needs-decisions, so an accepted card goes to questions.
TRIAGE = {"scores": dict({k: 2 for k in SCORES}, unambiguous=1),
          "reasons": {k: f"{k} holds." for k in SCORES},
          "evaluated": True, "couldNotCheck": [], "questions": [], "taskType": "feature",
          "complexity": "simple"}


def entry(n, kind="open"):
    return {"id": f"E{n}", "question": f"Which way does part {n} of the chart work?",
            "kind": kind, "why": f"Part {n} decides what the chart shows.",
            "options": [{"key": "a", "label": f"Way {n}a", "leadsTo": "The build does a."},
                        {"key": "b", "label": f"Way {n}b", "leadsTo": "The build does b."}],
            "recommended": "a"}


# Three questions for the operator, one assumption, one answered from a file.
QUESTIONS = {"entries": [entry(1), entry(2), entry(3), entry(4, "assumption"),
                         {"id": "E5", "question": "Where does the chart live?",
                          "kind": "answered", "answer": "In the app module.",
                          "source": {"kind": "file", "ref": "src/app.py"}}]}
SCREEN = {"verdicts": [{"id": f"E{n}", "verdict": "ask", "reason": "It decides the build."}
                       for n in (1, 2, 3)]
          + [{"id": "E4", "verdict": "assume", "reason": "The conventions settle it."}]}
RESULTS = {id(stages.GROOM_SCHEMA): GROOM, id(questions.QUESTIONS_SCHEMA): QUESTIONS,
           id(questions.SCREEN_SCHEMA): SCREEN}


class FullDayIsolationTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        tmp = Path(self._dir.name).resolve()
        self._env = {k: os.environ.get(k) for k in (machine.ENV, "HOME")}
        os.environ[machine.ENV] = str(tmp / "machine")
        temporary_work_dir(self)     # every test that ticks: never the real work folders
        (tmp / "home").mkdir()
        os.environ["HOME"] = str(tmp / "home")
        self.root = tmp / "repo"
        (self.root / "src").mkdir(parents=True)
        (self.root / "src" / "app.py").write_text("print('app')\n")
        self.path = self.root / "docs" / "backlog" / "product-backlog.json"
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "factory@example.com")
        self.git("config", "user.name", "Factory Test")
        self.git("config", "commit.gpgsign", "false")
        self.runs = []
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
        self.runs.append(Path(spec["resultPath"]).parent.name)
        return good(copy.deepcopy(RESULTS.get(id(spec["jsonSchema"]), TRIAGE)))

    def tick(self, now):
        result = factory.tick(self.path, runner=self.runner, now=now)
        self.assertEqual(self.other_session(), self.other, f"after the tick at {now}")
        return result

    def touched(self, since):
        """Every path the commits after `since` touched."""
        out = self.git("log", "--format=", "--name-only", f"{since}..HEAD")
        return {line for line in out.splitlines() if line}

    def stage_of(self, item_id):
        return (core.get_item(core.load(self.path), item_id).get("factory") or {}).get("stage")

    def row(self, item_id):
        return core.get_item(core.load(self.path), item_id)["factory"]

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
        """The Decisions tab's answer: the server's route, with a real
        committer, flushed as the editor flushes it."""
        committer = gitsync.Committer(self.path.parent, prioritize.owned_paths(self.path),
                                      delay=3600)
        handler = server.make_handler(self.path, root=self.root, committer=committer)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            body = json.dumps({"id": item_id, "since": self.row(item_id)["stageSince"],
                               "decision": qn, "option": option}).encode()
            url = f"http://127.0.0.1:{httpd.server_address[1]}/api/factory/decide"
            request = urllib.request.Request(url, data=body, method="POST",
                                             headers={"Content-Type": "application/json"})
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(request, timeout=30) as reply:
                self.assertEqual(reply.status, 200)
            committer.flush()
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=5)
            committer.close()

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

        entry = core.get_item(core.load(self.path), "BL-002")["factory"]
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
        touched = self.touched(base)
        self.assertIn("docs/backlog/factory/precedents.json", touched)
        self.assert_owned(base, "at the end of the day")


if __name__ == "__main__":
    unittest.main()
