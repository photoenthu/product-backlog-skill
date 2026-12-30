"""What the factory does its own way on Windows: a program ended with all it
started (win_process), its jobs in Task Scheduler (win_tasks, factory_install)
and the launchers that run them. Skipped everywhere else.

The tests that put a task into this computer's own Task Scheduler run only
where BACKLOG_TEST_REAL_TASKS is set, as it is on the test machines: each makes
a task of a name of its own, which starts a program of the test's, and removes
it."""
import json
import os
import plistlib
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(SCRIPTS))

os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import compat  # noqa: E402
import core  # noqa: E402
import factory  # noqa: E402
import factory_install as install  # noqa: E402
import factory_store as store  # noqa: E402
import factory_telegram as telegram  # noqa: E402
from support import git_project, pid_gone, temporary_work_dir  # noqa: E402

WAIT = 60
on_windows = unittest.skipUnless(compat.WINDOWS, "what Windows does its own way")
real_tasks = unittest.skipUnless(compat.WINDOWS and os.environ.get("BACKLOG_TEST_REAL_TASKS"),
                                 "puts a task into this computer's Task Scheduler")
# Starts a child that never ends, says both pids, and never ends itself.
FAMILY = ("import subprocess, sys, time\n"
          "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)'],"
          " creationflags=0x00000008)\n"             # DETACHED_PROCESS
          "print(child.pid, flush=True)\ntime.sleep(300)\n")
SECRET = {"version": 1, "token": "123:abc", "senderId": 1, "chatId": 1, "botUsername": "b",
          "api": "http://127.0.0.1:9"}


def until(what, seconds=WAIT):
    """what() as soon as it is true, else its last answer after `seconds`."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        got = what()
        if got:
            return got
        time.sleep(0.2)
    return what()


@on_windows
class HeldTest(unittest.TestCase):
    def family(self, name):
        proc = compat.start([sys.executable, "-c", FAMILY], name, stdout=subprocess.PIPE)
        self.addCleanup(compat.release, proc)
        self.addCleanup(proc.stdout.close)
        return proc, int(proc.stdout.readline())

    def test_ending_it_ends_what_it_started_too(self):
        import win_process
        name = uuid.uuid4().hex
        proc, child = self.family(name)
        self.assertTrue(win_process.alive(name))
        self.assertGreaterEqual(proc.held.active(), 2)     # and its console, where it has one
        compat.end(proc)
        self.assertEqual(proc.returncode, win_process.ENDED)
        self.assertTrue(pid_gone(child))
        self.assertFalse(win_process.alive(name))

    def test_another_process_can_ask_and_end_by_the_name_alone(self):
        name = uuid.uuid4().hex
        proc, child = self.family(name)
        ask = ("import sys; sys.path.insert(0, sys.argv[1]); import win_process as w; "
               "print(w.alive(sys.argv[2]), w.end(sys.argv[2]), w.end('nobody'))")
        said = subprocess.run([sys.executable, "-c", ask, str(SCRIPTS), name],
                              capture_output=True, text=True, timeout=WAIT)
        self.assertEqual(said.stdout.split(), ["True", "True", "False"], said.stderr)
        self.assertEqual(proc.wait(WAIT), 137)
        self.assertTrue(pid_gone(child))

    def test_it_ends_with_the_process_that_started_it(self):
        starter = ("import sys, os, subprocess; sys.path.insert(0, sys.argv[1]); import compat\n"
                   "p = compat.start([sys.executable, '-c', sys.argv[2]], None,"
                   " stdout=subprocess.PIPE)\n"
                   "print(p.pid, int(p.stdout.readline()), flush=True)\nos._exit(0)\n")
        said = subprocess.run([sys.executable, "-c", starter, str(SCRIPTS), FAMILY],
                              capture_output=True, text=True, timeout=WAIT)
        pids = [int(p) for p in said.stdout.split()]
        self.assertEqual(len(pids), 2, said.stderr)
        for pid in pids:
            self.assertTrue(pid_gone(pid))

    def test_a_program_that_is_not_there_raises_as_popen_does(self):
        with self.assertRaises(FileNotFoundError):
            compat.start([str(Path(tempfile.gettempdir()) / "no-such.exe")])

    def test_a_program_that_ends_by_itself(self):
        proc = compat.start([sys.executable, "-c", "raise SystemExit(5)"], uuid.uuid4().hex)
        self.assertEqual(proc.wait(WAIT), 5)
        compat.release(proc)
        compat.release(proc)                    # twice is nothing


class Installed(unittest.TestCase):
    """A project whose job files go to a temporary home and machine folder."""

    def setUp(self):
        temporary_work_dir(self)
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True) \
            if sys.version_info >= (3, 10) else tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.home = self.base / "home"
        self.home.mkdir()
        self.machine = self.base / "machine"
        env = mock.patch.dict(os.environ, {"BACKLOG_FACTORY_MACHINE_DIR": str(self.machine)})
        env.start()
        self.addCleanup(env.stop)
        self.path = self.base / f"p{uuid.uuid4().hex[:8]}" / "docs" / "backlog" / \
            "product-backlog.json"
        core.init(self.path)


XML_ON = "<Task><Settings><Enabled>true</Enabled></Settings></Task>"


def fake_tasks(calls, there=True, xml=XML_ON, result="0", refuse=None):
    """A `run` that answers as schtasks does, and keeps the calls."""
    def run(argv, **_):
        calls.append(argv)
        self_xml = argv[argv.index("/XML") + 1] if "/Create" in argv else None
        if self_xml:
            calls.append(Path(self_xml).read_bytes().decode("utf-16"))
        out, code = "", 0
        if "/Create" in argv and refuse:
            return subprocess.CompletedProcess(argv, 1, "", refuse)
        if "/Query" in argv:
            if not there:
                code = 1
            elif argv[-1] == "/XML":
                out = xml
            elif "CSV" in argv:
                out = f'"PC","\\x","N/A","Ready","Interactive only","N/A","{result}","me"\r\n'
        return subprocess.CompletedProcess(argv, code, out, "")
    return run


@on_windows
class TaskTest(Installed):
    def test_install_writes_the_launcher_and_hands_over_one_task(self):
        calls = []
        target = install.install(self.path, run=fake_tasks(calls), home=self.home)
        self.assertEqual(target, self.home / ".claude" / "product-backlog-factory" / "jobs"
                         / (install.label(self.path) + ".plist"))
        self.assertEqual((self.machine / "tick-v1.py").read_text(encoding="utf-8"),
                         install.WINDOWS_LAUNCHER_SOURCE)
        create, xml = calls[0], calls[1]
        self.assertEqual(create[:4], ["schtasks", "/Create", "/TN", install.label(self.path)])
        for words in ("<Interval>PT10M</Interval>", "<LogonType>InteractiveToken</LogonType>",
                      "<RunLevel>LeastPrivilege</RunLevel>", "pythonw.exe</Command>",
                      "<MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>",
                      str(self.path)):
            self.assertIn(words, xml)
        self.assertEqual(len(calls), 2)             # the tick starts at its next minute
        made = plistlib.loads(target.read_bytes())
        self.assertEqual(made["ProgramArguments"][4], str(store.launchd_log_path(self.path)))

    def test_a_task_that_is_refused_is_an_error_in_the_computers_words(self):
        with self.assertRaises(core.BacklogError) as caught:
            install.install(self.path, run=fake_tasks([], refuse="ERROR: Access is denied."),
                            home=self.home)
        self.assertEqual(str(caught.exception),
                         "Task Scheduler could not load the job: ERROR: Access is denied.")

    def test_uninstall_ends_and_deletes_it(self):
        calls = []
        install.install(self.path, run=fake_tasks([]), home=self.home)
        self.assertTrue(install.uninstall(self.path, run=fake_tasks(calls), home=self.home))
        self.assertEqual([c[1] for c in calls], ["/Query", "/End", "/Delete"])
        self.assertFalse(install.uninstall(self.path, run=fake_tasks([], there=False),
                                           home=self.home))

    def test_the_reader_starts_at_once_and_its_state_is_read(self):
        telegram.save_secret(SECRET)
        calls = []
        install.install_reader(run=fake_tasks(calls), home=self.home, backlog_path=self.path)
        self.assertIn("<Interval>PT1M</Interval>", calls[1])
        self.assertEqual(calls[2][1:], ["/Run", "/TN", install.READER_LABEL])
        for run, level, words in (
                (fake_tasks([]), "ok", "loaded"),
                (fake_tasks([], result="267009"), "ok", "loaded"),          # it runs now
                (fake_tasks([], result="3"), "problem", "keeps ending (last exit code 3)"),
                (fake_tasks([], there=False), "problem", "Task Scheduler does not know it"),
                (fake_tasks([], xml=XML_ON.replace("true", "false")), "problem", "switched off"),
                (fake_tasks([], result="-2147024894"), "problem", "")):
            with self.subTest(words=words):
                got = install.reader_check(run=run, home=self.home)
                self.assertEqual(got[0], level, got)
                self.assertIn(words, got[1])

    def test_a_test_never_reaches_the_real_scheduler(self):
        with self.assertRaises(RuntimeError):
            install.install(self.path, home=self.home)
        with self.assertRaises(RuntimeError):
            install.install(self.path, run=fake_tasks([]))
        self.assertFalse(self.machine.exists())


STAND_IN = '''import json, os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
print("said by the stand-in: \\u00e9")
with open(os.path.join(here, "ran.json"), "w") as f:
    json.dump({"argv": sys.argv[1:], "pid": os.getpid(), "env": sorted(k.upper() for k in os.environ),
               "exe": sys.executable}, f)
if os.path.exists(os.path.join(here, "stay")):
    time.sleep(300)
sys.exit(3)
'''


@on_windows
class LauncherTest(Installed):
    def setUp(self):
        super().setUp()
        self.launcher = self.base / "tick-v1.py"
        self.launcher.write_text(install.WINDOWS_LAUNCHER_SOURCE, encoding="utf-8")
        self.plugin = self.base / "My plugin"
        self.plugin.mkdir()
        (self.plugin / "backlog.py").write_text(STAND_IN, encoding="utf-8")
        self.log = self.base / "launchd.log"

    def argv(self):
        return [sys.executable, str(self.launcher), str(self.path),
                str(self.plugin / "backlog.py"), str(self.log)]

    def ran(self):
        try:
            return json.loads((self.plugin / "ran.json").read_text())
        except (OSError, ValueError):
            return None

    def test_it_runs_the_tick_with_a_small_environment_and_keeps_the_log(self):
        self.log.write_bytes(b"x" * (factory.LAUNCHD_LOG_MAX + 1))
        done = subprocess.run(self.argv(), env={**os.environ, "ANTHROPIC_API_KEY": "k",
                                                "MY_SECRET": "s"}, timeout=WAIT)
        self.assertEqual(done.returncode, 3)
        ran = self.ran()
        self.assertEqual(ran["argv"], ["factory", "tick", str(self.path)])
        self.assertIn("SYSTEMROOT", ran["env"])
        for name in ("ANTHROPIC_API_KEY", "MY_SECRET"):
            self.assertNotIn(name, ran["env"])
        said = self.log.read_bytes()
        self.assertLess(len(said), factory.LAUNCHD_LOG_KEEP + 2000)
        self.assertIn(b"factory launcher: running ", said)
        self.assertIn(b"said by the stand-in", said)

    def test_no_copy_of_the_plugin_is_said_in_the_log(self):
        (self.plugin / "backlog.py").unlink()
        done = subprocess.run(self.argv(), env={**os.environ, "USERPROFILE": str(self.home)},
                              timeout=WAIT)
        self.assertEqual(done.returncode, 1)
        self.assertIn(b"no copy of backlog.py was found", self.log.read_bytes())

    def test_what_it_started_ends_with_it(self):
        (self.plugin / "stay").touch()
        proc = subprocess.Popen(self.argv())
        ran = until(self.ran)
        self.assertTrue(ran)
        proc.kill()                             # as Task Scheduler ends a task
        proc.wait(WAIT)
        self.assertTrue(pid_gone(ran["pid"]))


@real_tasks
class RealTaskTest(LauncherTest):
    """The real Task Scheduler of a test machine."""
    test_it_runs_the_tick_with_a_small_environment_and_keeps_the_log = None
    test_no_copy_of_the_plugin_is_said_in_the_log = None
    test_what_it_started_ends_with_it = None

    @staticmethod
    def run_it(*args, **kw):
        return subprocess.run(*args, **kw)

    def test_a_job_from_install_to_uninstall(self):
        import win_tasks
        with mock.patch.object(install, "__file__", str(self.plugin / "factory_install.py")):
            install.install(self.path, run=self.run_it, home=self.home)
        name = install.label(self.path)
        self.addCleanup(win_tasks.unload, self.run_it, name)
        self.assertEqual(win_tasks.state(self.run_it, name), {"enabled": True, "result": None})
        (self.plugin / "stay").touch()
        win_tasks.start(self.run_it, name)
        ran = until(self.ran)
        self.assertTrue(ran, store.launchd_log_path(self.path))
        self.assertEqual(ran["argv"], ["factory", "tick", str(self.path)])
        self.assertEqual(win_tasks.state(self.run_it, name), {"enabled": True, "result": None})
        self.run_it(["schtasks", "/Change", "/TN", name, "/DISABLE"], capture_output=True)
        self.assertFalse(win_tasks.state(self.run_it, name)["enabled"])
        self.assertTrue(install.uninstall(self.path, run=self.run_it, home=self.home))
        self.assertTrue(pid_gone(ran["pid"]))
        self.assertIsNone(win_tasks.state(self.run_it, name))

    def test_the_exit_code_of_a_run_that_ended(self):
        import win_tasks
        with mock.patch.object(install, "__file__", str(self.plugin / "factory_install.py")):
            install.install(self.path, run=self.run_it, home=self.home)
        name = install.label(self.path)
        self.addCleanup(win_tasks.unload, self.run_it, name)
        win_tasks.start(self.run_it, name)
        self.assertTrue(until(self.ran))
        until(lambda: win_tasks.state(self.run_it, name)["result"])
        self.assertEqual(win_tasks.state(self.run_it, name)["result"], 3)


@on_windows
class TickTest(Installed):
    def test_the_command_a_task_starts_ticks_a_real_project(self):
        project = git_project(self)
        path = Path(project["root"]) / "docs" / "backlog" / "product-backlog.json"
        if not path.exists():
            core.init(path)
        env = {**os.environ, "BACKLOG_FACTORY_MACHINE_DIR": str(self.machine)}
        for command, said in (("tick", ""), ("status", "factory: ")):       # switched off: no run
            done = subprocess.run([sys.executable, str(SCRIPTS / "backlog.py"), "factory", command,
                                   str(path)], capture_output=True, env=env, timeout=WAIT)
            self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace"))
            self.assertIn(said, done.stdout.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
