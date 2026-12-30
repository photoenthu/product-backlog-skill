"""What the factory does its own way on Windows: a program ended with all it
started (win_process), its jobs in Task Scheduler (win_tasks, factory_install),
the launchers that run them, and a build with nothing around it: its switch, its
settings, its hook, its commands and its folders. What needs Windows is skipped
everywhere else.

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
import factory_exec as fexec  # noqa: E402
import factory_install as install  # noqa: E402
import factory_stages as stages  # noqa: E402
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


# ------------------------------------------------- a build and its commands ----

def config(**build_over):
    cfg = json.loads(json.dumps(store.DEFAULT_CONFIG))
    cfg["stages"]["build"].update(build_over)
    return cfg


class SwitchTest(unittest.TestCase):
    """What the switch decides, on any computer."""

    def test_a_pc_builds_only_with_the_operators_word(self):
        for windows, word, expected in ((False, False, True), (False, True, True),
                                        (True, False, False), (True, True, True)):
            cfg = config(mode="on", unsandboxed=word)
            with mock.patch.object(compat, "WINDOWS", windows):
                self.assertIs(store.builds_here(cfg), expected, (windows, word))
                self.assertEqual(store.stage_mode(cfg, "build"), "on" if expected else "off")
                self.assertEqual(store.builds_note(cfg), None if expected else store.NO_BUILDS_HERE)

    def test_only_true_is_that_word_and_the_config_takes_nothing_else(self):
        for word in (1, "true", None, "on"):
            cfg = config(mode="on", unsandboxed=word)
            self.assertEqual(store.validate_config(cfg),
                             ["config.stages.build.unsandboxed: must be true or false"])
            with mock.patch.object(compat, "WINDOWS", True):
                self.assertFalse(store.builds_here(cfg), word)
        with mock.patch.object(compat, "WINDOWS", True):
            old = config(mode="on")
            del old["stages"]["build"]["unsandboxed"]           # as an older release wrote it
            self.assertFalse(store.builds_here(old))

    def test_the_shared_file_names_it_only_once_it_is_switched_on(self):
        # A plugin older than 0.33.0 refuses a config with a key it does not know,
        # and the file reaches every computer of the project.
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "docs" / "backlog" / "product-backlog.json"
            for word in (True, False):
                cfg = config(mode="on", unsandboxed=word)
                store.save_config(path, cfg)
                kept = json.loads(store.config_path(path).read_text(encoding="utf-8"))
                self.assertEqual("unsandboxed" in kept["stages"]["build"], word)
                self.assertIs(cfg["stages"]["build"]["unsandboxed"], word)
                self.assertEqual(store.load_config(path), cfg)

    def test_the_sandbox_is_a_macs(self):
        cfg = config()
        for windows, setting, expected in ((False, "on", True), (False, "off", False),
                                           (True, "on", False), (True, "off", False)):
            cfg["stages"]["verify"]["sandbox"] = setting
            with mock.patch.object(compat, "WINDOWS", windows):
                self.assertIs(store.sandboxed(cfg), expected, (windows, setting))


class PromptTest(unittest.TestCase):
    """The runs that have Bash are told of this computer, and no other is."""

    def test_only_a_run_with_bash_is_told_and_only_there(self):
        told = stages.prompt("windows")
        for name in ("build", "build_full", "build_agents/implementer", "build_agents/reviewer",
                     "review"):
            with mock.patch.object(compat, "WINDOWS", False):
                usual = stages.filled(name, "notes")
            with mock.patch.object(compat, "WINDOWS", True):
                there = stages.filled(name, "notes")
            self.assertNotIn("## On this computer", usual)
            if name in stages.WINDOWS_PROMPTS:
                self.assertEqual(there, usual.rstrip("\n") + "\n\n" + told, name)
            else:
                self.assertEqual(there, usual, name)

    def test_every_prompt_of_a_run_with_bash_is_on_the_list(self):
        import factory_build as build
        with_bash = {f"build_agents/{name}" for name, role in build.roles("opus", "notes").items()
                     if "Bash" in role["tools"]}
        self.assertEqual(with_bash | {"build", "build_full"}, set(stages.WINDOWS_PROMPTS))


class HookTest(unittest.TestCase):
    """The hook as Windows runs it, tried on any computer."""

    def call(self, command, there=True):
        code = ("import runpy, sys\n" + ("sys.platform = 'win32'\n" if there else "")
                + "runpy.run_path(sys.argv[1], run_name='__main__')\n")
        given = {"tool_name": "Bash", "tool_input": {"command": command}}
        return subprocess.run([sys.executable, "-I", "-c", code,
                               str(SCRIPTS / "factory_hooks" / "no_push.py")],
                              input=json.dumps(given, ensure_ascii=False).encode("utf-8"),
                              capture_output=True, timeout=WAIT)

    def test_a_program_named_as_windows_names_it_is_refused(self):
        for command in ("git.exe push", "Git.EXE -C . push", "GH.exe pr list", "GH pr list",
                        "C:/tools/gh.exe pr list", "'C:/Program Files/Git/cmd/git.exe' push",
                        "schtasks /Query", "schtasks.exe //Create //TN x", "SCHTASKS //Run"):
            with self.subTest(command=command):
                self.assertEqual(self.call(command).returncode, 2)

    def test_what_only_mentions_one_passes(self):
        for command in ("echo hi", "git log --grep push", "git checkout gh-pages", "ls .github",
                        "git commit -m 'about schtasks.md'", "git status", "npm test",
                        "git commit -m 'caf\u00e9 \u691c\u7d22'"):
            with self.subTest(command=command):
                done = self.call(command)
                self.assertEqual((done.returncode, done.stderr), (0, b""))

    @unittest.skipIf(os.name == "nt", "a Mac's answer")
    def test_a_mac_has_no_such_tasks(self):
        self.assertEqual(self.call("schtasks /Query", there=False).returncode, 0)


@on_windows
class SettingsTest(unittest.TestCase):
    """The settings a build runs with, where nothing seals it off."""

    def setUp(self):
        import factory_build as build
        self.build = build
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.copy = Path(os.path.realpath(folder.name)) / "BL-001" / "build" / "0123" / "repo"
        self.copy.mkdir(parents=True)

    def test_the_block_is_the_measured_one(self):
        # Claude Code 2.1.358 on Windows, 2026-12-29 (tests/windows/claude_facts.py):
        # with a sandbox block it does not start.
        made = self.build.settings(self.copy, config(network=["pypi.org"]),
                                   self.build.hook_command())
        self.assertEqual(sorted(made), ["hooks", "permissions"])
        drive, rest = os.path.splitdrive(str(self.copy))
        at = f"//{drive[0].lower()}" + rest.replace("\\", "/")
        rules = made["permissions"]
        self.assertEqual(rules["defaultMode"], "dontAsk")
        self.assertTrue(rules["blockReadsOutsideWorkingDirectories"])
        self.assertTrue(rules["blockWritesOutsideWorkingDirectories"])
        self.assertEqual(rules["allow"], ["Bash", f"Edit({at}/**)", f"Read({at}/**)"])
        for rule in ("Bash(git push *)", "Bash(gh *)", "WebFetch", "WebSearch",
                     f"Edit({at}/.claude/**)", f"Edit({at}/.git/hooks/**)",
                     f"Edit({at}/.git/config)", "Bash(schtasks *)"):
            self.assertIn(rule, rules["deny"])
        [group] = made["hooks"]["PreToolUse"]
        self.assertEqual(group["hooks"], [{"type": "command", "command": sys.executable,
                                           "args": ["-I", str(self.build.HOOK_PATH)]}])

    def test_a_full_build_is_also_denied_every_built_in_agent(self):
        direct, full = (self.build.settings(self.copy, config(), "h", method)["permissions"]["deny"]
                        for method in ("direct", "full"))
        self.assertEqual(full, direct + [f"Agent({k})" for k in self.build.BUILTIN_AGENT_TYPES])

    def test_a_rules_path(self):
        for path, said in (("C:\\Users\\Me\\x", "//c/Users/Me/x"), ("D:/a/b", "//d/a/b"),
                           ("\\\\server\\share\\x", "//server/share/x")):
            self.assertEqual(self.build.rule_path(path), said)

    def test_the_hook_answers_the_way_it_is_started(self):
        hook = self.build.hook_command()
        for command, code in (("git.exe push", 2), ("git status", 0)):
            given = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
            done = subprocess.run([hook["command"], *hook["args"]], input=given.encode(),
                                  capture_output=True, timeout=WAIT)
            self.assertEqual(done.returncode, code, done.stderr)


@on_windows
class CommandTest(unittest.TestCase):
    """A set-up or verification command, in the Bash of Git for Windows."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(os.path.realpath(folder.name))
        for name in ("home", "tmp", "work"):
            (self.dir / name).mkdir()
        self.env = fexec.command_env(self.dir / "work", tmp=self.dir / "tmp",
                                     home=self.dir / "home")

    def run_line(self, line, **kw):
        return fexec.run(line, cwd=self.dir / "work", env=self.env, timeout=kw.pop("timeout", WAIT),
                         log=self.dir / "log.txt", mark=uuid.uuid4().hex, **kw)

    def test_it_gets_folders_of_its_own_and_nothing_of_the_launchers(self):
        with mock.patch.dict(os.environ, {"SECRET_TOKEN": "s3cret"}):
            env = fexec.command_env(self.dir, tmp=self.dir / "tmp", home=self.dir / "home")
        self.assertLessEqual(set(env), {"PATH", "LANG", "HOME", "TMPDIR", "USERPROFILE", "TEMP",
                                        "TMP", "APPDATA", "LOCALAPPDATA", *fexec.WINDOWS_ENV})
        code = ("import json, os, tempfile; from pathlib import Path; "
                "print(json.dumps([str(Path.home()), tempfile.gettempdir(), "
                "os.environ.get('SECRET_TOKEN')]))")
        done = self.run_line(f"'{Path(sys.executable).as_posix()}' -c \"{code}\"")
        self.assertEqual(done["exit"], 0, done)
        home, tmp, secret = json.loads(done["tail"])
        self.assertEqual((Path(home), Path(tmp), secret),
                         (self.dir / "home", self.dir / "tmp", None))

    def test_a_program_that_left_the_shell_ends_with_the_command(self):
        script = self.dir / "work" / "leave.py"
        script.write_text(FAMILY.replace("time.sleep(300)\n", ""), encoding="utf-8")
        done = self.run_line(f"'{Path(sys.executable).as_posix()}' leave.py")
        self.assertEqual(done["exit"], 0, done)
        self.assertLess(done["seconds"], 60)
        self.assertTrue(pid_gone(int(done["tail"])))

    def test_no_bash_is_said_and_costs_no_attempt(self):
        with mock.patch.object(compat, "git_bash", return_value=None):
            self.assertEqual(fexec.shell_problem(), fexec.NO_BASH)
            with self.assertRaises(OSError):
                fexec.argv("true", "m")
        self.assertIsNone(fexec.shell_problem())


@on_windows
class RemoveTest(unittest.TestCase):
    """What a build leaves is removed: read-only, deeper than 260 characters,
    or a junction out of the folder."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(os.path.realpath(folder.name))
        self.tree = self.dir / "tree"
        self.tree.mkdir()

    def test_a_deep_folder_and_a_read_only_file(self):
        deep = "\\\\?\\" + os.path.join(str(self.tree), *["d" * 60] * 6)
        os.makedirs(deep)
        with open(os.path.join(deep, "a.txt"), "w") as f:
            f.write("x")
        os.chmod(os.path.join(deep, "a.txt"), 0o444)
        compat.remove_tree(self.tree)
        self.assertFalse(self.tree.exists())

    def test_a_junction_is_removed_and_never_followed(self):
        outside = self.dir / "outside"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep")
        for at in (self.tree / "out", self.dir / "whole"):
            subprocess.run(["cmd", "/c", "mklink", "/J", str(at), str(outside)], check=True,
                           capture_output=True, timeout=WAIT)
        compat.remove_tree(self.tree)
        self.assertFalse(self.tree.exists())
        with self.assertRaises(OSError):
            compat.remove_tree(self.dir / "whole")
        self.assertEqual((outside / "keep.txt").read_text(), "keep")


if __name__ == "__main__":
    unittest.main()
