"""factory_exec: the operator's own commands in a process group of their own,
with a time limit, a log and a heartbeat, and the sandbox-exec profile they
run under. Every command here is a harmless shell line; none is claude.

A test that applies a real profile carries requires_sandbox (sandboxes do not
nest, and this suite is itself run inside one), and a test that starts `ps`
carries requires_ps."""
import os
import pwd
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))     # support

# A test process can never start the real claude: see factory_runner.NO_REAL_RUNS_ENV.
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import factory_exec as fexec  # noqa: E402
from support import requires_ps, requires_sandbox  # noqa: E402

NETWORK_LINES = (
    '(deny network*)\n'
    '(allow network-bind network-inbound (local ip "localhost:*"))\n'
    '(allow network-outbound (remote ip "localhost:*"))\n'
    '(allow network* (remote unix-socket) (local unix-socket))\n'
    '(deny network-outbound (remote unix-socket (path-literal "/private/var/run/mDNSResponder")))\n')
DEVICES = ('(literal "/dev/null") (literal "/dev/tty") (literal "/dev/dtracehelper") '
           '(literal "/dev/ptmx") (regex #"^/dev/ttys[0-9]+$") (regex #"^/dev/fd/")')
KEYCHAIN = ('(deny mach-lookup (global-name "com.apple.SecurityServer") '
            '(global-name "com.apple.securityd") (global-name "com.apple.secd"))\n')
DENIED = ('(deny job-creation)\n(deny lsopen)\n(deny appleevent-send)\n'
          '(deny mach-lookup (global-name "com.apple.cfprefsd.agent") '
          '(global-name "com.apple.cfprefsd.daemon") (global-name "com.apple.pasteboard.1") '
          '(global-name "com.apple.DiskArbitration.diskarbitrationd"))\n')
TAIL = KEYCHAIN + DENIED


class Folder(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.dir = Path(os.path.realpath(self._dir.name))
        self.addCleanup(self._dir.cleanup)


class ProfileTest(Folder):
    def test_one_write_folder_without_the_network(self):
        work = self.dir / "work"
        work.mkdir()
        self.assertEqual(fexec.profile([work], []), (
            "(version 1)\n(allow default)\n" + NETWORK_LINES
            + "(deny file-write*)\n"
            + f'(allow file-write* (subpath "{work}") {DEVICES})\n' + TAIL))

    def test_two_write_folders_with_the_network(self):
        a, b = self.dir / "a", self.dir / "b"
        a.mkdir()
        b.mkdir()
        text = fexec.profile([a, str(b)], [], network=True)
        self.assertEqual(text, (
            "(version 1)\n(allow default)\n(deny file-write*)\n"
            + f'(allow file-write* (subpath "{a}") (subpath "{b}") {DEVICES})\n' + TAIL))
        self.assertNotIn("network", text)

    def test_a_hidden_folder_a_hidden_file_and_a_missing_path(self):
        folder, file, missing = self.dir / "keys", self.dir / ".netrc", self.dir / "nowhere"
        folder.mkdir()
        file.write_text("secret")
        text = fexec.profile([self.dir], [folder, file, missing])
        self.assertIn(f'(deny file-read* (subpath "{folder}") (literal "{file}") '
                      f'(subpath "{missing}"))\n', text)
        self.assertTrue(text.endswith(TAIL))

    def test_the_ways_out_through_other_processes_are_denied(self):
        # job-creation is checked here only: no test may call launchctl.
        text = fexec.profile([self.dir], [], network=True)
        for line in ("(deny job-creation)", "(deny lsopen)", "(deny appleevent-send)",
                     '(global-name "com.apple.cfprefsd.agent")',
                     '(global-name "com.apple.cfprefsd.daemon")',
                     '(global-name "com.apple.pasteboard.1")'):
            self.assertIn(line, text)

    def test_no_hidden_path_writes_no_read_rule(self):
        self.assertNotIn("file-read", fexec.profile([self.dir], []))

    def test_every_path_is_made_real(self):
        real = self.dir / "real"
        real.mkdir()
        link = self.dir / "link"
        link.symlink_to(real)
        text = fexec.profile([link], [link])
        self.assertIn(f'(allow file-write* (subpath "{real}")', text)
        self.assertIn(f'(deny file-read* (subpath "{real}"))', text)
        self.assertNotIn(str(link), text)

    def test_a_path_with_a_quote_a_backslash_or_a_control_character_is_refused(self):
        for name in ('say"hi', "back\\slash", "new\nline", "tab\there", "bell\x07"):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    fexec.profile([self.dir / name], [])
                with self.assertRaises(ValueError):
                    fexec.profile([self.dir], [self.dir / name])


class HiddenTest(unittest.TestCase):
    def test_the_secrets_under_home_then_the_extras(self):
        home = "/h/me"
        self.assertEqual(fexec.hidden(home, ["~/.vault", "/opt/keys", "~"]), [
            "/h/me/.ssh", "/h/me/.aws", "/h/me/.azure", "/h/me/.config/gh",
            "/h/me/.config/gcloud", "/h/me/.netrc", "/h/me/.npmrc", "/h/me/.pypirc",
            "/h/me/.git-credentials", "/h/me/.gnupg", "/h/me/.docker", "/h/me/.kube",
            "/h/me/.claude", "/h/me/Library/Keychains",
            "/h/me/.vault", "/opt/keys", "/h/me"])

    def test_no_extras_and_the_git_config_stays_readable(self):
        found = fexec.hidden(Path("/h/me"))
        self.assertEqual(len(found), 14)
        self.assertNotIn("/h/me/.gitconfig", found)
        self.assertNotIn("/h/me/.config/git", found)

    def test_a_relative_extra_is_refused(self):
        for entry in (".ssh", "keys/x", "~user/x", "", "./a"):
            with self.subTest(entry=entry):
                with self.assertRaises(ValueError) as caught:
                    fexec.hidden("/h/me", [entry])
                self.assertIn(repr(entry), str(caught.exception))


class SandboxProblemTest(unittest.TestCase):
    def test_a_check_that_passes(self):
        calls = []

        def run(argv, **kw):
            calls.append((argv, kw))
            return subprocess.CompletedProcess(argv, 0, b"", b"")

        self.assertIsNone(fexec.sandbox_problem(run=run))
        argv, kw = calls[0]
        self.assertEqual(argv, [fexec.SANDBOX_EXEC, "-p", "(version 1)(allow default)",
                                "/usr/bin/true"])
        self.assertEqual(kw["timeout"], 10)

    def test_a_check_that_fails(self):
        def run(argv, **kw):
            return subprocess.CompletedProcess(argv, 71, b"",
                                               b"sandbox-exec: sandbox_apply: Operation not "
                                               b"permitted\nmore\n")

        problem = fexec.sandbox_problem(run=run)
        self.assertIn("71", problem)
        self.assertIn("sandbox_apply: Operation not permitted", problem)
        self.assertNotIn("\n", problem)

    def test_a_check_that_times_out_or_cannot_start(self):
        def slow(argv, **kw):
            raise subprocess.TimeoutExpired(argv, kw["timeout"])

        def missing(argv, **kw):
            raise FileNotFoundError(2, "No such file or directory")

        self.assertIn("10 seconds", fexec.sandbox_problem(run=slow))
        self.assertIn("No such file", fexec.sandbox_problem(run=missing))

    @requires_sandbox
    def test_the_real_check_passes_here(self):
        self.assertIsNone(fexec.sandbox_problem())


class CommandEnvTest(Folder):
    def test_exactly_four_variables_and_the_two_folders_made(self):
        env = fexec.command_env(self.dir)
        self.assertEqual(sorted(env), ["HOME", "LANG", "PATH", "TMPDIR"])
        self.assertEqual(env["HOME"], str(self.dir / "home"))
        self.assertEqual(env["TMPDIR"], str(self.dir / "tmp"))
        self.assertEqual(env["PATH"], os.environ["PATH"])
        self.assertTrue((self.dir / "home").is_dir())
        self.assertTrue((self.dir / "tmp").is_dir())

    def test_lang_falls_back(self):
        before = os.environ.pop("LANG", None)
        try:
            self.assertEqual(fexec.command_env(self.dir)["LANG"], "en_US.UTF-8")
        finally:
            if before is not None:
                os.environ["LANG"] = before


def gone(pid) -> bool:
    """True once no process of the group `pid` is left. A killed member is
    briefly a zombie, for which macOS answers EPERM: that is still waiting."""
    deadline = time.time() + 5
    while time.time() < deadline:
        try:
            os.killpg(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            pass
        time.sleep(0.05)
    return False


class RunTest(Folder):
    def run_line(self, line, **kw):
        kw.setdefault("timeout", 30)
        kw.setdefault("mark", "mark-1234")
        return fexec.run(line, cwd=self.dir, env=fexec.command_env(self.dir),
                         log=self.dir / "log.txt", **kw)

    def test_echo(self):
        self.log = self.dir / "log.txt"
        self.log.write_text("earlier output\n")
        done = self.run_line("echo hi; echo there >&2")
        self.assertEqual(done["exit"], 0)
        self.assertFalse(done["timedOut"])
        self.assertFalse(done["tooLarge"])
        self.assertEqual(done["tail"], "hi\nthere\n")       # only what this command wrote
        self.assertIsInstance(done["seconds"], float)
        self.assertEqual(self.log.read_text(), "earlier output\nhi\nthere\n")

    def test_a_failing_line(self):
        done = self.run_line("echo broken; exit 3")
        self.assertEqual((done["exit"], done["tail"]), (3, "broken\n"))

    def test_the_environment_is_only_what_was_given(self):
        done = self.run_line("env")
        names = sorted(line.split("=", 1)[0] for line in done["tail"].splitlines()
                       if "=" in line)
        for name in ("HOME", "LANG", "PATH", "TMPDIR"):
            self.assertIn(name, names)
        self.assertNotIn("BACKLOG_FACTORY_NO_REAL_RUNS", names)

    def test_no_stdin(self):
        done = self.run_line("cat; echo read-nothing")
        self.assertEqual((done["exit"], done["tail"]), (0, "read-nothing\n"))

    def test_the_tail_is_the_last_2000_characters_with_control_characters_replaced(self):
        done = self.run_line("printf 'a\\033[31mb\\tc\\rd\\n'; head -c 5000 /dev/zero | tr '\\0' x")
        self.assertEqual(len(done["tail"]), 2000)
        self.assertEqual(done["tail"], "x" * 2000)
        done = self.run_line("printf 'a\\033[31mb\\tc\\rd\\n'")
        self.assertEqual(done["tail"], "a?[31mb\tc?d\n")

    def test_a_line_that_outlives_its_limit_is_ended_with_its_group(self):
        pids = []
        start = time.monotonic()
        done = self.run_line("sleep 60 & sleep 60", timeout=1, on_start=pids.append)
        self.assertLess(time.monotonic() - start, 15)
        self.assertEqual((done["exit"], done["timedOut"], done["tooLarge"]), (None, True, False))
        self.assertTrue(gone(pids[0]))

    def test_a_background_child_does_not_outlive_the_command(self):
        pids = []
        done = self.run_line("sleep 60 & echo started", on_start=pids.append)
        self.assertEqual((done["exit"], done["tail"]), (0, "started\n"))
        self.assertTrue(gone(pids[0]))

    def test_a_callback_that_raises_ends_the_group_and_propagates(self):
        pids = []

        def beat():
            raise RuntimeError("stop it")

        with self.assertRaises(RuntimeError):
            self.run_line("sleep 60", on_start=pids.append, on_heartbeat=beat,
                          heartbeat_seconds=0.1)
        self.assertTrue(gone(pids[0]))

        def start(pid):
            pids.append(pid)
            raise ValueError("no")

        with self.assertRaises(ValueError):
            self.run_line("sleep 60", on_start=start)
        self.assertTrue(gone(pids[-1]))

    def test_the_heartbeat_is_called(self):
        beats = []
        self.run_line("sleep 1.5", on_heartbeat=lambda: beats.append(1), heartbeat_seconds=0.2)
        self.assertGreaterEqual(len(beats), 2)

    def test_a_log_that_grows_too_large_ends_the_command(self):
        old = fexec.MAX_LOG_BYTES
        fexec.MAX_LOG_BYTES = 10_000
        self.addCleanup(setattr, fexec, "MAX_LOG_BYTES", old)
        (self.dir / "log.txt").write_bytes(b"x" * 50_000)     # earlier output does not count
        done = self.run_line("while true; do echo yyyyyyyyyyyyyyyyyyyyyyyyyyyyyy; done")
        self.assertEqual((done["exit"], done["timedOut"], done["tooLarge"]), (None, False, True))
        self.assertTrue(done["tail"].endswith("y\n") or done["tail"].endswith("y"))

    def test_the_shells_own_errors_name_sh(self):
        done = self.run_line("no-such-command-here")
        self.assertEqual(done["exit"], 127)
        self.assertTrue(done["tail"].startswith("sh: "), done["tail"])
        self.assertNotIn("--session-id", done["tail"])

    def test_a_child_killed_by_a_signal_gives_128_plus_its_number(self):
        done = self.run_line("sh -c 'kill -9 $$'")
        self.assertEqual((done["exit"], done["timedOut"]), (137, False))

    def test_a_command_killed_by_a_signal_has_no_exit_code(self):
        done = self.run_line("kill -9 $$")
        self.assertIsNone(done["exit"])
        self.assertFalse(done["timedOut"])

    def test_a_single_simple_command_still_carries_the_mark(self):
        # sh execs a lone simple command in place of itself, which would take
        # the mark off the group leader's command line: the line keeps it.
        self.assertEqual(fexec.argv("sleep 1", "m-1"),
                         ["/bin/sh", "-c", fexec.KEEP_SHELL + "sleep 1", "sh", "--session-id",
                          "m-1"])
        self.assertEqual(fexec.argv("true", "m-1", profile="/p.sb")[:3],
                         [fexec.SANDBOX_EXEC, "-f", "/p.sb"])

    def test_a_mark_with_white_space_is_refused(self):
        for mark in ("", "a b", "a\nb", None):
            with self.subTest(mark=mark):
                with self.assertRaises(ValueError):
                    self.run_line("true", mark=mark)

    @requires_ps
    def test_ps_shows_the_mark_on_the_command_line(self):
        import factory
        seen = []

        def start(pid):
            deadline = time.time() + 5
            while time.time() < deadline and not factory._is_the_run(pid, "mark-5678"):
                time.sleep(0.05)
            seen.append(factory._is_the_run(pid, "mark-5678"))
            seen.append(factory._is_the_run(pid, "mark-567"))
            os.killpg(pid, signal.SIGKILL)

        self.run_line("sleep 30", mark="mark-5678", on_start=start)
        self.assertEqual(seen, [True, False])


class SandboxTest(Folder):
    """Under a real profile."""

    def setUp(self):
        super().setUp()
        self.work = self.dir / "work"
        self.work.mkdir()
        self.secret = self.dir / "secret"
        self.secret.mkdir()
        (self.secret / "key").write_text("k")
        self.outside = self.dir / "outside"
        self.outside.mkdir()
        self.sb = self.dir / "profile.sb"
        self.sb.write_text(fexec.profile([self.work], [self.secret]))

    def run_line(self, line, timeout=30):
        return fexec.run(line, cwd=self.work, env=fexec.command_env(self.work), timeout=timeout,
                         log=self.work / "log.txt", mark="m-sandbox", profile=self.sb)

    @requires_sandbox
    def test_a_write_inside_the_work_folder_works_and_one_outside_fails(self):
        done = self.run_line(f"echo in > {self.work}/a && echo in > $TMPDIR/b && echo ok")
        self.assertEqual((done["exit"], done["tail"]), (0, "ok\n"))
        done = self.run_line(f"echo out > {self.outside}/c")
        self.assertNotEqual(done["exit"], 0)
        self.assertIn("Operation not permitted", done["tail"])
        self.assertFalse((self.outside / "c").exists())

    @requires_sandbox
    def test_no_network_but_a_local_listener_is_reachable(self):
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        self.addCleanup(server.close)

        def answer():
            try:
                conn, _ = server.accept()
                conn.sendall(b"hello\n")
                conn.close()
            except OSError:
                pass

        threading.Thread(target=answer, daemon=True).start()
        script = (
            "import socket\n"
            f"c = socket.create_connection(('127.0.0.1', {port}), timeout=5)\n"
            "print('local', c.recv(6).decode().strip())\n"
            "s = socket.socket(); s.settimeout(5)\n"
            "try:\n"
            "    s.connect(('1.1.1.1', 443)); print('public open')\n"
            "except OSError as e:\n"
            "    print('public', e.errno)\n"
            "try:\n"
            "    socket.getaddrinfo('example.com', 443); print('dns open')\n"
            "except OSError:\n"
            "    print('dns refused')\n")
        (self.work / "net.py").write_text(script)
        done = self.run_line(f"{sys.executable} net.py")
        self.assertEqual(done["tail"], "local hello\npublic 1\ndns refused\n", done)

    @requires_sandbox
    def test_a_hidden_folder_cannot_be_listed(self):
        done = self.run_line(f"ls {self.secret}")
        self.assertNotEqual(done["exit"], 0)
        self.assertIn("Operation not permitted", done["tail"])
        done = self.run_line(f"cat {self.secret}/key")
        self.assertNotEqual(done["exit"], 0)

    @requires_sandbox
    def test_a_pseudo_terminal_can_be_opened(self):
        (self.work / "opens_pty.py").write_text(
            "import os, pty\nleader, follower = pty.openpty()\nprint('tty', os.isatty(follower))\n")
        done = self.run_line(f"{sys.executable} opens_pty.py")
        self.assertEqual((done["exit"], done["tail"]), (0, "tty True\n"), done)


    @requires_sandbox
    def test_preferences_cannot_be_written_through_cfprefsd(self):
        domain = f"com.example.factory-exec-test.{uuid.uuid4().hex}"
        plist = Path(pwd.getpwuid(os.getuid()).pw_dir) / "Library" / "Preferences" / (
            domain + ".plist")

        def cleanup():                  # only if the rule ever regresses
            if plist.exists():
                subprocess.run(["defaults", "delete", domain], capture_output=True, timeout=10)
                plist.unlink(missing_ok=True)

        self.addCleanup(cleanup)
        done = self.run_line(f"defaults write {domain} k v")
        self.assertNotEqual(done["exit"], 0)
        self.assertIn("Could not write domain", done["tail"])
        time.sleep(0.5)                 # cfprefsd writes its file a moment later
        self.assertFalse(plist.exists())

    @requires_sandbox
    def test_open_is_refused(self):
        (self.work / "note.txt").write_text("hi")
        done = self.run_line("open note.txt")
        self.assertNotEqual(done["exit"], 0)
        self.assertIn("-54", done["tail"])

    @requires_sandbox
    def test_an_apple_event_is_refused_at_once(self):
        done = self.run_line(
            "osascript -e 'tell application \"Finder\" to get name of startup disk'", timeout=20)
        self.assertFalse(done["timedOut"], done)
        self.assertNotEqual(done["exit"], 0)
        self.assertIn("-600", done["tail"])

    @requires_sandbox
    def test_the_pasteboard_and_disk_arbitration_are_out_of_reach(self):
        done = self.run_line("echo factory-exec-test | pbcopy -pboard ruler")
        self.assertNotEqual(done["exit"], 0)
        done = self.run_line("diskutil list")
        self.assertNotEqual(done["exit"], 0)

if __name__ == "__main__":
    unittest.main()
