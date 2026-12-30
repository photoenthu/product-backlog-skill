"""The backlog, its editor and set-up as a Windows PC meets them. Most of it
runs on every computer: what is tested is the program, and a Mac sees a mistake
sooner. What only Windows can show is skipped elsewhere, and says so."""
import ast
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "skills" / "new-product-backlog" / "scripts"
SETUP = HERE.parent / "skills" / "backlog-setup" / "scripts" / "setup.py"
CLI = SCRIPTS / "backlog.py"
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")
sys.path[:0] = [str(HERE), str(SCRIPTS)]

import compat  # noqa: E402
import core  # noqa: E402
import new_product_backlog_factory_row_test as row  # noqa: E402  (its sample records)

WINDOWS = os.name == "nt"
on_windows = unittest.skipUnless(WINDOWS, "only Windows can show it")
NAME = "\u691c\u7d22\u3092\u901f\u304f\u3059\u308b \U0001f680 caf\u00e9"    # Japanese, an emoji, an accent
WAIT = 60

# Every test file that Windows leaves out, and until which release. A file is
# added here on purpose or not at all.
LEFT_OUT = {
    "new_product_backlog_factory_build_test.py": "release 3",
    "new_product_backlog_factory_cli_test.py": "release 2",
    "new_product_backlog_factory_decisions_test.py": "release 2",
    "new_product_backlog_factory_exec_test.py": "release 3",
    "new_product_backlog_factory_git_test.py": "release 2",
    "new_product_backlog_factory_install_test.py": "release 2",
    "new_product_backlog_factory_intake_test.py": "release 2",
    "new_product_backlog_factory_isolation_test.py": "release 3",
    "new_product_backlog_factory_machine_test.py": "release 2",
    "new_product_backlog_factory_merge_test.py": "release 3",
    "new_product_backlog_factory_note_test.py": "release 2",
    "new_product_backlog_factory_notify_test.py": "release 2",
    "new_product_backlog_factory_ops_test.py": "release 2",
    "new_product_backlog_factory_questions_test.py": "release 2",
    "new_product_backlog_factory_review_test.py": "release 3",
    "new_product_backlog_factory_runner_test.py": "release 2",
    "new_product_backlog_factory_stages_test.py": "release 2",
    "new_product_backlog_factory_steps_test.py": "release 2",
    "new_product_backlog_factory_store_test.py": "release 2",
    "new_product_backlog_factory_telegram_test.py": "release 2",
    "new_product_backlog_factory_tick_test.py": "release 2",
    "new_product_backlog_factory_triage_test.py": "release 2",
    "new_product_backlog_factory_verify_test.py": "release 3",
    "new_product_backlog_factory_wireframe_test.py": "release 2",
    "new_product_backlog_factory_workspace_test.py": "release 3",
}


class Project(unittest.TestCase):
    """A temporary git project with no backlog yet, and the environment every
    command of a test gets: no global git settings, no real folder of this
    account."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.root = self.base / "My project"
        self.root.mkdir()
        self.backlog = self.root / "docs" / "backlog" / "product-backlog.json"
        config = self.base / "gitconfig"
        config.write_text("[user]\n\tname = Test\n\temail = test@example.invalid\n"
                          "[init]\n\tdefaultBranch = main\n")
        self.env = {**os.environ, "GIT_CONFIG_GLOBAL": str(config), "GIT_CONFIG_NOSYSTEM": "1",
                    "BACKLOG_LOCK_DIR": str(self.base / "locks"),
                    "BACKLOG_FACTORY_MACHINE_DIR": str(self.base / "machine")}
        # What a person's own terminal has: not UTF-8 everywhere.
        for name in ("PYTHONUTF8", "PYTHONIOENCODING"):
            self.env.pop(name, None)

    def run_cli(self, *args, code=0, **more):
        done = subprocess.run([sys.executable, "-B", str(CLI), *map(str, args)], cwd=self.root,
                              env=self.env, capture_output=True, timeout=WAIT, **more)
        out, err = done.stdout.decode("utf-8"), done.stderr.decode("utf-8")
        self.assertEqual(done.returncode, code, out + err)
        return out + err

    def git(self, *args) -> bytes:
        done = subprocess.run(["git", "-C", str(self.root), *args], env=self.env,
                              capture_output=True, timeout=WAIT)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def serve(self, backlog=None, *args, **more):
        """A running editor as (process, address, the lines it said)."""
        flags = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if WINDOWS else {}
        proc = subprocess.Popen([sys.executable, "-B", "-u", str(CLI), "serve",
                                 str(backlog or self.backlog), *map(str, args)],
                                cwd=self.root, env=self.env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, **flags, **more)
        self.addCleanup(self.end, proc)
        said = []
        while True:
            line = proc.stdout.readline().decode("utf-8")
            self.assertTrue(line, "the editor ended: " + "".join(said))
            said.append(line)
            found = re.search(r"open (http://\S+)", line)
            if found:
                return proc, found.group(1).rstrip("/"), said

    def end(self, proc):
        if proc.poll() is None:
            proc.kill()
        proc.wait(WAIT)
        proc.stdout.close()

    def ask(self, address, route, body=None, method=None):
        """(status, answer): JSON when it is, else the text."""
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(address + route, data, method=method,
                                         headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=WAIT) as answer:
                status, text = answer.status, answer.read()
        except urllib.error.HTTPError as e:
            status, text = e.code, e.read()
        try:
            return status, json.loads(text)
        except ValueError:
            return status, text.decode("utf-8", "replace")


class CommandsTest(Project):
    def test_a_backlog_from_the_first_item_to_the_editor(self):
        self.git("init", "-q")
        said = self.run_cli("add", self.backlog, "--name", NAME, "--dnbb", "2099-01-01")
        self.assertIn("BL-001", said)
        listed = json.loads(self.run_cli("list", self.backlog))
        self.assertEqual([item["name"] for item in listed], [NAME])
        self.run_cli("edit", self.backlog, "BL-001", "--priority", "high",
                     "--description", "Zeile eins\nZeile zwei \u2192 \u00fc")
        raw = self.backlog.read_bytes()
        self.assertNotIn(b"\r", raw)
        self.assertIn(NAME.encode("utf-8"), raw)
        item = core.load(self.backlog)["items"][0]
        self.assertEqual((item["name"], item["priority"]), (NAME, "high"))
        _, address, said = self.serve(None, "--port", 18765, "--no-commit")
        self.assertEqual(self.ask(address, "/api/backlog")[1]["items"][0]["name"], NAME)
        self.assertIn("auto-commit: off", "".join(said))

    @unittest.skipUnless(compat.git_bash() if WINDOWS else shutil.which("bash"), "no bash here")
    def test_the_same_from_bash_as_a_skill_runs_it(self):
        bash = compat.git_bash() if WINDOWS else "bash"
        line = ('F="docs/backlog/product-backlog.json"; "$PY" -B "$CLI" add "$F" --name "$NAME" '
                '&& "$PY" -B "$CLI" list "$F"')
        done = subprocess.run([bash, "-c", line], cwd=self.root, capture_output=True, timeout=WAIT,
                              env={**self.env, "PY": sys.executable, "CLI": str(CLI),
                                   "NAME": NAME})
        self.assertEqual(done.returncode, 0, done.stderr)
        said = done.stdout.decode("utf-8")
        self.assertEqual(json.loads(said[said.index("["):])[0]["name"], NAME)

    def test_the_folder_for_the_backlog_is_the_repositorys(self):
        self.git("init", "-q")
        (self.root / "deep").mkdir()
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import backlog\n"
                "print(ascii(str(backlog.default_backlog_path())))")
        done = subprocess.run([sys.executable, "-B", "-c", code, str(SCRIPTS)], env=self.env,
                              cwd=self.root / "deep", capture_output=True, timeout=WAIT)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(Path(ast.literal_eval(done.stdout.decode().strip())), self.backlog)


ADD = """
import sys
sys.path.insert(0, sys.argv[1])
import core
for n in range(int(sys.argv[3])):
    with core.write_lock(sys.argv[2]):
        data = core.load(sys.argv[2])
        core.add_item(data, name="%s %d" % (sys.argv[4], n))
        core.save(sys.argv[2], data)
"""
READ = """
import sys, time
sys.path.insert(0, sys.argv[1])
import core
seen, last = 0, -1
while last < int(sys.argv[3]):
    found = len(core.load(sys.argv[2])["items"])
    assert found >= last, (found, last)
    seen, last = seen + 1, found
print(seen)
"""


class TwoWritersTest(Project):
    EACH = 50

    def start(self, code, *args):
        proc = subprocess.Popen([sys.executable, "-B", "-c", code, str(SCRIPTS),
                                 str(self.backlog), *map(str, args)], env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.addCleanup(proc.stdout.close)
        return proc

    def check(self, *more):
        core.init(self.backlog)
        running = [self.start(ADD, self.EACH, "a"), self.start(ADD, self.EACH, "b"),
                   *(self.start(*args) for args in more)]
        for proc in running:
            said = proc.communicate(timeout=2 * WAIT)[0].decode("utf-8", "replace")
            self.assertEqual(proc.returncode, 0, said)
        items = core.load(self.backlog)["items"]
        self.assertEqual(sorted(item["id"] for item in items),
                         [f"BL-{n:03d}" for n in range(1, 2 * self.EACH + 1)])
        self.assertEqual({item["name"] for item in items},
                         {f"{who} {n}" for who in "ab" for n in range(self.EACH)})

    def test_two_programs_add_at_once(self):
        self.check()

    def test_the_same_while_a_third_keeps_reading(self):
        self.check((READ, 2 * self.EACH))


class EditorTest(Project):
    def test_two_editors_get_two_ports_and_each_serves_its_own(self):
        other = self.base / "Other" / "product-backlog.json"
        self.run_cli("add", self.backlog, "--name", "mine")
        self.run_cli("add", other, "--name", "theirs")
        _, first, _ = self.serve(None, "--port", 18790, "--no-commit")
        _, second, said = self.serve(other, "--port", first.rsplit(":", 1)[1], "--no-commit")
        self.assertNotEqual(first, second)
        self.assertIn("was busy", "".join(said))
        for address, name in ((first, "mine"), (second, "theirs")):
            self.assertEqual([i["name"] for i in self.ask(address, "/api/backlog")[1]["items"]],
                             [name])

    def committed(self, crlf):
        self.git("init", "-q")
        self.git("config", "core.autocrlf", crlf)
        (self.root / "README.md").write_text("mine\n")
        self.run_cli("add", self.backlog, "--name", "A")
        self.git("add", "--", "docs")
        self.git("commit", "-q", "-m", "first")
        self.git("add", "--", "README.md")              # another session's, staged
        (self.root / "loose.txt").write_text("untracked\n")
        return self.git("rev-list", "--count", "HEAD").strip()

    def assert_one_commit(self, before):
        self.assertEqual(int(self.git("rev-list", "--count", "HEAD")), int(before) + 1)
        changed = self.git("show", "--name-only", "--format=", "HEAD").decode().split()
        self.assertEqual(changed, ["docs/backlog/product-backlog.json"])
        kept = self.git("show", "HEAD:docs/backlog/product-backlog.json")
        self.assertNotIn(b"\r", kept)
        self.assertIn(NAME.encode("utf-8"), kept)
        self.assertEqual(self.git("diff", "--cached", "--name-only").decode().split(), ["README.md"])
        self.assertIn(b"?? loose.txt", self.git("status", "--porcelain"))

    def test_an_edit_becomes_one_commit_of_the_owned_files(self):
        for crlf in ("true", "false"):
            with self.subTest(autocrlf=crlf):
                if crlf == "false":
                    self.setUp()
                before = self.committed(crlf)
                _, address, _ = self.serve(None, "--port", 18810, "--commit-delay", "0.2")
                status, body = self.ask(address, "/api/items/BL-001", {"name": NAME}, "PATCH")
                self.assertEqual(status, 200, body)
                until = time.monotonic() + WAIT
                while self.git("rev-list", "--count", "HEAD").strip() == before:
                    self.assertLess(time.monotonic(), until, "nothing was committed")
                    time.sleep(0.1)
                self.assert_one_commit(before)

    def test_ending_it_makes_the_last_commit(self):
        """Ctrl-Break on Windows, which is also what closing its window sends."""
        before = self.committed("true")
        proc, address, _ = self.serve(None, "--port", 18830, "--commit-delay", "600")
        self.assertEqual(self.ask(address, "/api/items/BL-001", {"name": NAME}, "PATCH")[0], 200)
        proc.send_signal(signal.CTRL_BREAK_EVENT if WINDOWS else signal.SIGTERM)
        said = proc.stdout.read().decode("utf-8")
        self.assertEqual(proc.wait(WAIT), 0, said)
        self.assertIn("stopped", said)
        self.assert_one_commit(before)


OUTSIDE = ("../secret.txt", "..\\secret.txt", "docs/..\\..\\secret.txt", "{secret}", "/{secret}",
           "\\secret.txt", "\\\\localhost\\C$\\Windows\\win.ini", "//localhost/C$/Windows/win.ini",
           "C:\\Windows\\win.ini", "C:/Windows/win.ini", "/C:/Windows/win.ini", "C:secret.txt",
           "\\\\?\\C:\\Windows\\win.ini", "\\\\.\\C:\\Windows\\win.ini")
ODD = ("docs/page.html::$DATA", "docs/page.html.", "docs/page.html ", "docs./page.html", "NUL",
       "docs/NUL", "docs/con.md", "COM1", "docs/page.html:stream", "docs\\page.html")


class PathTest(Project):
    def setUp(self):
        super().setUp()
        self.git("init", "-q")
        core.init(self.backlog)
        self.secret = self.base / "secret.txt"
        self.secret.write_text("not yours")
        (self.root / "docs" / "page.html").write_text("<script>1</script>")
        _, self.address, _ = self.serve(None, "--port", 18850, "--no-commit")

    def get(self, spelled):
        return self.ask(self.address, "/file?path=" + urllib.parse.quote(spelled, safe=""))

    def test_no_spelling_leaves_the_project(self):
        self.assertEqual(self.get("docs/page.html"), (200, "<script>1</script>"))
        for spelled in OUTSIDE:
            spelled = spelled.format(secret=self.secret) if "{" in spelled else spelled
            with self.subTest(path=spelled):
                status, body = self.get(spelled)
                self.assertGreaterEqual(status, 400, body)
                self.assertNotIn("not yours", str(body))

    @on_windows
    def test_no_odd_spelling_of_a_file_or_a_device_is_served(self):
        for spelled in ODD:
            with self.subTest(path=spelled):
                self.assertGreaterEqual(self.get(spelled)[0], 400)

    def test_the_rule_for_them(self):
        import server
        for spelled in ODD:
            self.assertTrue(server._windows_spelling(spelled), spelled)
        for spelled in ("docs/page.html", "./docs/a b.md", "../x.md", "docs/console.md", "/docs/x",
                        ".github/workflows/tests.yml", "docs/.hidden", "auxiliary.txt"):
            self.assertFalse(server._windows_spelling(spelled), spelled)


NOT_YET = "The factory does not run on Windows yet."


class FactoryShownTest(Project):
    """A project whose factory runs on a Mac, opened on the PC."""

    def setUp(self):
        super().setUp()
        self.git("init", "-q")
        core.init(self.backlog)
        data = core.load(self.backlog)
        done = {"selectedAt": "2026-12-17T09:00:00Z", "groom": row.GOOD_RECORDS["groom"],
                "triage": row.T}
        at = {"stageSince": "2026-12-21T11:05:00Z", "attempts": {}}
        rows = [
            dict(done, stage="decide", **row.DECISION_RECORDS),
            dict(done, stage="decide", wireframe=row.WIREFRAME),
            dict(done, stage="merge", build=row.BUILD, verify=row.VERIFY, pr=row.PR,
                 reviewed=dict(row.REVIEWED, ask=row.ASK), rework=row.REWORK),
            dict(done, stage="decide", review=row.GOOD_RECORDS["review"]),
            dict(stage="parked", parkedFrom="groom", parkedReason="it failed twice"),
            dict(done, stage="build"),
        ]
        for n, record in enumerate(rows):
            item = core.add_item(data, name=f"{NAME} {n}")
            core.set_factory(data, item["id"], dict(record, **at))
        core.save(self.backlog, data)

    def test_every_read_answers(self):
        _, address, _ = self.serve(None, "--port", 18870, "--no-commit")
        for route in ("/api/backlog", "/api/schema", "/api/meta", "/api/prioritize",
                      "/api/factory", "/api/factory/settings", "/api/git"):
            with self.subTest(route=route):
                status, body = self.ask(address, route)
                self.assertEqual(status, 200, body)
                self.assertNotIn("error", body)
        self.assertIn("<title>", self.ask(address, "/")[1])
        status, _ = self.ask(address, "/api/factory/mock?id=BL-002")
        self.assertEqual(status, 404)
        board = self.ask(address, "/api/factory")[1]
        self.assertEqual(board["runsHere"], not WINDOWS)
        self.assertEqual({entry["id"] for entries in board["board"].values() for entry in entries},
                         {f"BL-{n:03d}" for n in range(1, 7)})

    def test_what_the_commands_print(self):
        for command in ("status", "decisions", "prs", "note", "precedents", "drawing", "config"):
            with self.subTest(command=command):
                args = ("BL-002",) if command == "drawing" else ()
                self.run_cli("factory", command, self.backlog, *args)

    @on_windows
    def test_what_starts_a_program_is_refused_with_the_sentence(self):
        for args in (("tick",), ("launchd", "print"), ("doctor",), ("telegram", "status"),
                     ("clear-door", "BL-003"), ("pr", "BL-003", "--open")):
            with self.subTest(args=args):
                said = self.run_cli("factory", args[0], self.backlog, *args[1:], code=1)
                self.assertIn(NOT_YET, said)
        _, address, _ = self.serve(None, "--port", 18890, "--no-commit")
        since = "2026-12-21T11:05:00Z"
        for route, body in (("/api/factory/pr", {"id": "BL-003", "since": since, "action": "open"}),
                            ("/api/factory/clear-door", {"id": "BL-003", "since": since})):
            with self.subTest(route=route):
                status, answer = self.ask(address, route, body)
                self.assertEqual(status, 400, answer)
                self.assertIn(NOT_YET, answer["error"])

    @on_windows
    def test_the_settings_can_be_changed_for_the_computer_that_runs_it(self):
        self.assertIn(NOT_YET, self.run_cli("factory", "enable", self.backlog))
        self.assertIn(NOT_YET, self.run_cli("factory", "status", self.backlog))
        self.run_cli("factory", "stop", self.backlog)
        self.run_cli("factory", "resume", self.backlog)


class SetUpTest(Project):
    def setup_py(self, *args):
        home = self.base / "home"
        home.mkdir(exist_ok=True)
        env = {**self.env, "HOME": str(home), "USERPROFILE": str(home)}
        done = subprocess.run([sys.executable, "-B", str(SETUP), *map(str, args)], env=env,
                              cwd=self.root, capture_output=True, timeout=WAIT)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout.decode("utf-8"))

    def states(self):
        return {skill["name"]: skill["state"] for skill in self.setup_py("inspect", self.root)["skills"]}

    def test_a_check_out_that_changed_the_line_endings_is_no_change(self):
        self.git("init", "-q")
        self.git("config", "core.autocrlf", "true")
        self.setup_py("install", self.root)
        first = self.states()
        self.assertEqual(set(first.values()), {"current"}, first)
        self.git("add", "--", ".claude")
        self.git("commit", "-q", "-m", "skills")
        skill = self.root / ".claude" / "skills" / "add-to-backlog" / "SKILL.md"
        for path in (self.root / ".claude").rglob("*"):         # a fresh check-out
            if path.is_file():
                path.unlink()
        self.git("checkout", "-q", "--", ".claude")
        self.assertIn(b"\r\n", skill.read_bytes())
        self.assertEqual(self.states(), first)
        skill.write_bytes(skill.read_bytes() + b"Our own rule.\r\n")
        self.assertEqual(self.states()["add-to-backlog"], "kept")


class LoadingTest(unittest.TestCase):
    # A module that is loaded on Windows only is asked there.
    MODULES = sorted(path.stem for path in SCRIPTS.glob("*.py")
                     if WINDOWS or not path.stem.startswith("win_"))
    LOAD = "import importlib, sys; sys.path.insert(0, sys.argv[1]); importlib.import_module(sys.argv[2])"

    def test_every_module_loads_alone_on_windows(self):
        """On a Mac: a Mac made to look like Windows (windows_sim.py)."""
        how = ["-c", self.LOAD] if WINDOWS else [str(HERE / "windows_sim.py")]
        with tempfile.TemporaryDirectory() as folder:
            env = {**os.environ, "BACKLOG_FACTORY_MACHINE_DIR": folder}
            running = [(name, subprocess.Popen(
                [sys.executable, "-B", *how, str(SCRIPTS), name],
                cwd=folder, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT))
                for name in self.MODULES]
            for name, proc in running:
                said = proc.communicate(timeout=2 * WAIT)[0].decode("utf-8", "replace")
                with self.subTest(module=name):
                    self.assertEqual(proc.returncode, 0, said[-600:])


class CarriedZonesTest(unittest.TestCase):
    CODE = """
import json, sys, zoneinfo
from datetime import datetime, timezone
if sys.argv[2] == "carried":
    zoneinfo.reset_tzpath([])
    sys.path[:] = [p for p in sys.path if "site-packages" not in p]
sys.path.insert(0, sys.argv[1])
import compat
assert (str(compat.TZDATA) in sys.path) == (sys.argv[2] == "carried")
names, moments = json.load(sys.stdin)
print(json.dumps([[str(datetime.fromtimestamp(m, timezone.utc).astimezone(zoneinfo.ZoneInfo(n)))
                   for m in moments] for n in names]))
"""

    @unittest.skipIf(WINDOWS, "Windows has none to compare with")
    def test_they_say_what_the_systems_say(self):
        names = ["America/New_York", "Europe/Berlin", "Asia/Kolkata", "Asia/Tokyo", "UTC",
                 "Australia/Lord_Howe", "America/Sao_Paulo", "Pacific/Auckland"]
        moments = [int(datetime(year, month, 15, 12, tzinfo=timezone.utc).timestamp())
                   for year in range(2020, 2030) for month in range(1, 13)]
        given = json.dumps([names, moments]).encode()
        answers = []
        for kind in ("carried", "system"):
            done = subprocess.run([sys.executable, "-B", "-c", self.CODE, str(SCRIPTS), kind],
                                  input=given, capture_output=True, timeout=WAIT)
            self.assertEqual(done.returncode, 0, done.stderr)
            answers.append(json.loads(done.stdout))
        self.assertEqual(*answers)

    @on_windows
    def test_they_are_used_where_there_are_none(self):
        import zoneinfo
        self.assertEqual(len(core.now_iso()), 25)
        self.assertIn("Europe/Berlin", zoneinfo.available_timezones())


class LeftOutTest(unittest.TestCase):
    def test_no_file_is_left_out_in_silence(self):
        found = {}
        for path in HERE.glob("*_test.py"):
            for node in ast.parse(path.read_text(encoding="utf-8")).body:
                call = node.value if isinstance(node, ast.Expr) else None
                if isinstance(call, ast.Call) and getattr(call.func, "id", "") == "not_on_windows":
                    found[path.name] = call.args[0].value.split(":")[0]
        self.assertEqual(found, LEFT_OUT)


if __name__ == "__main__":
    unittest.main()
