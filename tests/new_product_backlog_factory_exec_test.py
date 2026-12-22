"""factory_exec: the operator's own commands in a process group of their own,
with a time limit, a log and a heartbeat, and the sandbox-exec profile they
run under. Every command here is a harmless shell line; none is claude.

A test that applies a real profile carries requires_sandbox (sandboxes do not
nest, and this suite is itself run inside one), and a test that starts `ps`
carries requires_ps."""
import os
import pwd
import shutil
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
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))     # support

# A test process can never start the real claude: see factory_runner.NO_REAL_RUNS_ENV.
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import factory_exec as fexec  # noqa: E402
import factory_store as store  # noqa: E402
from support import requires_ps, requires_sandbox  # noqa: E402

NETWORK_LINES = (
    '(deny network*)\n'
    '(allow network-bind network-inbound (local ip "localhost:*"))\n'
    '(allow network-outbound (remote ip "localhost:*"))\n')
UNIX_LINES = ('(allow network* (local unix-socket))\n'
              '(deny network-outbound (remote unix-socket))\n')
LOOKUP = '(allow network-outbound (remote unix-socket (path-literal "/private/var/run/mDNSResponder")))\n'
DEVICES = ('(literal "/dev/null") (literal "/dev/tty") (literal "/dev/dtracehelper") '
           '(literal "/dev/ptmx") (regex #"^/dev/ttys[0-9]+$") (regex #"^/dev/fd/")')
KEYCHAIN = ('(deny mach-lookup (global-name "com.apple.SecurityServer") '
            '(global-name "com.apple.securityd") (global-name "com.apple.secd"))\n')
DENIED = ('(deny job-creation)\n(deny lsopen)\n(deny appleevent-send)\n'
          '(deny mach-lookup (global-name "com.apple.cfprefsd.agent") '
          '(global-name "com.apple.cfprefsd.daemon") (global-name "com.apple.pasteboard.1") '
          '(global-name "com.apple.DiskArbitration.diskarbitrationd") '
          '(global-name "com.apple.siri.VoiceShortcuts.xpc"))\n'
          '(deny signal)\n(allow signal (target same-sandbox))\n')
CLOSED = '(deny network-outbound (remote tcp "localhost:8765"))\n'   # the default editor port
TAIL = KEYCHAIN + DENIED + CLOSED


class Folder(unittest.TestCase):
    """A temporary folder, and a machine folder of its own inside it, so the
    editor ports a profile closes are only the ones a test registers."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.dir = Path(os.path.realpath(self._dir.name))
        self.addCleanup(self._dir.cleanup)
        machine = mock.patch.dict(os.environ, {store.MACHINE_ENV: str(self.dir / "machine")})
        machine.start()
        self.addCleanup(machine.stop)


class ProfileTest(Folder):
    def test_one_write_folder_without_the_network(self):
        work = self.dir / "work"
        work.mkdir()
        self.assertEqual(fexec.profile([work], []), (
            "(version 1)\n(allow default)\n" + NETWORK_LINES + UNIX_LINES
            + f'(allow network-outbound (remote unix-socket (path-prefix "{work}/")))\n'
            + "(deny file-write*)\n"
            + f'(allow file-write* (subpath "{work}") {DEVICES})\n' + TAIL))

    def test_two_write_folders_with_the_network(self):
        a, b = self.dir / "a", self.dir / "b"
        a.mkdir()
        b.mkdir()
        text = fexec.profile([a, str(b)], [], network=True)
        self.assertEqual(text, (
            "(version 1)\n(allow default)\n" + UNIX_LINES
            + f'(allow network-outbound (remote unix-socket (path-prefix "{a}/")) '
            + f'(remote unix-socket (path-prefix "{b}/")))\n' + LOOKUP
            + "(deny file-write*)\n"
            + f'(allow file-write* (subpath "{a}") (subpath "{b}") {DEVICES})\n' + TAIL))
        self.assertNotIn("(deny network*)", text)           # TCP and UDP stay open

    def test_the_lookup_socket_only_with_the_network(self):
        self.assertNotIn("mDNSResponder", fexec.profile([self.dir], []))
        self.assertIn(LOOKUP, fexec.profile([self.dir], [], network=True))

    def test_no_write_folder_allows_no_unix_socket(self):
        text = fexec.profile([], [])
        self.assertIn(UNIX_LINES, text)
        self.assertNotIn("path-prefix", text)

    def test_an_unreadable_registry_closes_every_local_port(self):
        (self.dir / "machine" / "editors").mkdir(parents=True)
        (self.dir / "machine" / "editors" / "9100").write_text("1")
        with mock.patch.object(os, "listdir", side_effect=PermissionError("no")):
            self.assertIsNone(store.editor_ports())
            text = fexec.profile([self.dir], [])
        self.assertTrue(text.endswith(DENIED + '(deny network-outbound (remote tcp "localhost:*"))\n'))
        self.assertNotIn("localhost:8765", text)
        # A list given is used as given, whatever the registry says.
        with mock.patch.object(store, "editor_ports", return_value=None):
            self.assertTrue(fexec.profile([self.dir], [], closed_ports=[9001]).endswith(
                '(deny network-outbound (remote tcp "localhost:9001"))\n'))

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

    def test_the_default_editor_port_is_closed_with_an_empty_registry(self):
        self.assertEqual(store.editor_ports(), [8765])
        for network in (False, True):
            with self.subTest(network=network):
                self.assertTrue(fexec.profile([self.dir], [], network=network).endswith(CLOSED))

    def test_every_registered_editor_port_is_closed_last(self):
        self.assertTrue(store.register_editor(9100))
        self.assertTrue(store.register_editor(80))
        self.assertTrue(fexec.profile([self.dir], []).endswith(
            '(deny network-outbound (remote tcp "localhost:80") (remote tcp "localhost:8765") '
            '(remote tcp "localhost:9100"))\n'))

    def test_closed_ports_given_are_used_as_given(self):
        self.assertTrue(store.register_editor(9100))
        self.assertTrue(fexec.profile([self.dir], [], closed_ports=[9001, 9002]).endswith(
            DENIED + '(deny network-outbound (remote tcp "localhost:9001") '
            '(remote tcp "localhost:9002"))\n'))
        self.assertTrue(fexec.profile([self.dir], [], closed_ports=[]).endswith(DENIED))

    def test_a_closed_port_that_is_not_one_is_refused(self):
        for port in (0, 65536, "8765", 8765.0, True, None):
            with self.subTest(port=port):
                with self.assertRaises(ValueError):
                    fexec.profile([self.dir], [], closed_ports=[port])

    def test_no_hidden_path_writes_no_read_rule(self):
        self.assertNotIn("file-read", fexec.profile([self.dir], []))

    def test_every_hidden_path_is_made_real(self):
        real = self.dir / "real"
        real.mkdir()
        link = self.dir / "link"
        link.symlink_to(real)
        text = fexec.profile([real], [link])
        self.assertIn(f'(allow file-write* (subpath "{real}")', text)
        self.assertIn(f'(deny file-read* (subpath "{real}"))', text)
        self.assertNotIn(str(link), text)

    def test_a_write_folder_that_is_not_a_real_folder_of_this_users_is_refused(self):
        real = self.dir / "real"
        real.mkdir()
        link = self.dir / "link"
        link.symlink_to(real)
        plain = self.dir / "file"
        plain.write_text("x")
        for path, why in ((link, "it is a link"), (plain, "it is not a folder"),
                          (self.dir / "missing", "it does not exist")):
            with self.subTest(path=path.name):
                with self.assertRaises(ValueError) as caught:
                    fexec.profile([real, path], [])
                self.assertIn(why, str(caught.exception))
                self.assertEqual(fexec.folder_problem(path), why)
        self.assertIsNone(fexec.folder_problem(real))
        with mock.patch.object(os, "getuid", return_value=os.getuid() + 1):
            self.assertEqual(fexec.folder_problem(real), "it is not this user's")

    def confined(self):
        """A work root and a tmp root, with a pass's three folders in them."""
        work, tmp = self.dir / "work", self.dir / "tmp"
        checkout = work / "proj" / "BL-001" / "verify" / "abc" / "checkout"
        home = checkout.parent / "home"
        t = tmp / "0123.abc" / "t"
        for folder in (checkout, home, t):
            folder.mkdir(parents=True)
        return work, tmp, [checkout, home, t]

    def test_confine_closes_each_root_but_the_write_folders(self):
        work, tmp, own = self.confined()
        (tmp / "0123.other").symlink_to("/")
        quoted = self.dir / 'a"b'
        quoted.mkdir()
        (work / "proj" / "BL-002").symlink_to(quoted)
        text = fexec.profile(own, [tmp / "0123.other", work / "proj" / "BL-002",
                                   self.dir / "hidden"], confine=[work, tmp])
        self.assertIn(f'(deny file-read* (subpath "{work}") (subpath "{tmp}"))', text)
        lookups = [work, tmp, work / "proj", work / "proj" / "BL-001",
                   work / "proj" / "BL-001" / "verify", work / "proj" / "BL-001" / "verify" / "abc",
                   tmp / "0123.abc"]
        self.assertIn("(allow file-read-metadata " + " ".join(f'(literal "{x}")' for x in lookups)
                      + ")", text)
        self.assertIn("(allow file-read* " + " ".join(f'(subpath "{x}")' for x in own) + ")",
                      text)
        self.assertIn(f'(deny file-read* (subpath "{self.dir / "hidden"}"))', text)
        # What is under a root is never resolved: neither planted name is named.
        self.assertNotIn("0123.other", text)
        self.assertNotIn("BL-002", text)
        self.assertNotIn('(subpath "/")', text)
        lines = text.splitlines()
        self.assertLess(lines.index(f'(deny file-read* (subpath "{work}") (subpath "{tmp}"))'),
                        lines.index(f'(deny file-read* (subpath "{self.dir / "hidden"}"))'))

    def test_confine_refuses_a_link_above_a_write_folder_or_a_whole_root(self):
        work, tmp, own = self.confined()
        verify = work / "proj" / "BL-001" / "verify"
        moved = self.dir / "moved"
        verify.rename(moved)
        verify.symlink_to(moved)
        with self.assertRaises(ValueError) as caught:
            fexec.profile(own, [], confine=[work, tmp])
        self.assertIn("it is a link", str(caught.exception))
        self.assertNotIn(str(self.dir), str(caught.exception))
        with self.assertRaises(ValueError):
            fexec.profile([tmp], [], confine=[work, tmp])

    def test_a_refusal_never_names_the_path(self):
        bad = self.dir / 'secret"name'
        bad.mkdir()
        for call in (lambda: fexec.profile([bad], []), lambda: fexec.profile([self.dir], [bad]),
                     lambda: fexec.profile([self.dir / "missing"], []),
                     lambda: fexec.command_env(self.dir, tmp=self.dir / "missing",
                                               home=made(self.dir / "home"))):
            with self.assertRaises(ValueError) as caught:
                call()
            self.assertNotIn("secret", str(caught.exception))
            self.assertNotIn(str(self.dir), str(caught.exception))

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
    def test_exactly_four_variables(self):
        env = fexec.command_env(self.dir, tmp=made(self.dir / "tmp"), home=made(self.dir / "h"))
        self.assertEqual(sorted(env), ["HOME", "LANG", "PATH", "TMPDIR"])
        self.assertEqual(env["HOME"], str(self.dir / "h"))
        self.assertEqual(env["TMPDIR"], str(self.dir / "tmp"))
        self.assertEqual(env["PATH"], os.pathsep.join(
            p for p in os.environ["PATH"].split(os.pathsep) if p and os.path.isabs(p)))
        self.assertFalse((self.dir / "home").exists())      # nothing made beside `work`

    def test_path_keeps_only_absolute_entries(self):
        with mock.patch.dict(os.environ, {"PATH": "::bin:./x:/usr/bin::/bin:"}):
            env = fexec.command_env(self.dir, tmp=made(self.dir / "tmp"),
                                    home=made(self.dir / "home"))
        self.assertEqual(env["PATH"], "/usr/bin:/bin")

    def test_a_home_or_tmp_that_is_not_a_real_folder_is_refused(self):
        real = made(self.dir / "real")
        link = self.dir / "link"
        link.symlink_to(real)
        home = made(self.dir / "home-of-pass")
        with self.assertRaises(ValueError):
            fexec.command_env(self.dir, tmp=link, home=home)
        with self.assertRaises(ValueError):
            fexec.command_env(self.dir, tmp=real, home=link)
        with self.assertRaises(ValueError):
            fexec.command_env(self.dir, tmp=real, home=self.dir / "missing")
        with self.assertRaises(ValueError):
            fexec.command_env(self.dir, tmp=self.dir / "missing", home=home)
        env = fexec.command_env(self.dir, tmp=real, home=home)
        self.assertEqual((env["HOME"], env["TMPDIR"]), (str(home), str(real)))

    def test_a_tmp_and_a_home_are_required(self):
        # No fallback inside the work folder: <work>/home was the fixed path a
        # process left behind could reach (C1), and the work path is the long one.
        work = made(self.dir / "work")
        made(work / "home")
        made(work / "tmp")
        for call in (lambda: fexec.command_env(work),
                     lambda: fexec.command_env(work, self.dir),
                     lambda: fexec.command_env(work, tmp=work / "tmp")):
            with self.assertRaises(TypeError):
                call()

    def test_lang_falls_back(self):
        before = os.environ.pop("LANG", None)
        try:
            env = fexec.command_env(self.dir, tmp=made(self.dir / "tmp"),
                                    home=made(self.dir / "home"))
            self.assertEqual(env["LANG"], "en_US.UTF-8")
        finally:
            if before is not None:
                os.environ["LANG"] = before


def made(folder: Path) -> Path:
    """`folder`, made: a TMPDIR or a HOME for command_env."""
    folder.mkdir(parents=True, exist_ok=True)
    return folder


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
        env = fexec.command_env(self.dir, tmp=made(self.dir / "tmp"),
                                home=made(self.dir / "home"))
        return fexec.run(line, cwd=self.dir, env=env,
                         log=self.dir / "log.txt", **kw)

    def test_cut_is_decided_before_the_cut(self):
        for n, cut in ((fexec.TAIL_CHARS - 1, False), (fexec.TAIL_CHARS, False),
                       (fexec.TAIL_CHARS + 1, True)):
            with self.subTest(n=n):
                done = self.run_line(f"printf '%0{n}d' 0")
                self.assertEqual(len(done["tail"]), min(n, fexec.TAIL_CHARS))
                self.assertIs(done["cut"], cut)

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
        self.assertTrue(done["cut"])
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

    def test_a_raise_during_the_grace_still_kills_the_group(self):
        # A group that ignores SIGTERM, and a wait that is interrupted (as a
        # SIGTERM to the tick would): the SIGKILL is still sent.
        proc = subprocess.Popen(["/bin/sh", "-c", "trap '' TERM; sleep 60 & sleep 60"],
                                start_new_session=True, stdin=subprocess.DEVNULL)
        self.addCleanup(lambda: proc.poll() is None and os.killpg(proc.pid, signal.SIGKILL))
        time.sleep(0.3)                     # the trap is set

        class Interrupted(BaseException):
            pass

        class Proc:
            pid = proc.pid

            def wait(self, timeout=None):
                if timeout is not None:
                    raise Interrupted()
                return proc.wait()

        with self.assertRaises(Interrupted):
            fexec._end(Proc())
        self.assertTrue(gone(proc.pid))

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

    def run_line(self, line, timeout=30, profile=None, **kw):
        env = fexec.command_env(self.work, tmp=made(self.work / "tmp"),
                                home=made(self.work / "home"))
        return fexec.run(line, cwd=self.work, env=env,
                         timeout=timeout,
                         log=self.work / "log.txt", mark="m-sandbox", profile=profile or self.sb,
                         **kw)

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

    @requires_sandbox
    def test_shortcuts_cannot_be_listed(self):
        if not os.path.exists("/usr/bin/shortcuts"):
            self.skipTest("no shortcuts command here")
        done = self.run_line("shortcuts list", timeout=20)    # never `shortcuts run`
        self.assertFalse(done["timedOut"], done)
        self.assertTrue(done["exit"] != 0 or done["tail"] == "", done)

    @requires_sandbox
    def test_a_process_outside_the_sandbox_cannot_be_signalled(self):
        outside = subprocess.Popen(["sleep", "60"], stdin=subprocess.DEVNULL)
        self.addCleanup(outside.wait)
        self.addCleanup(outside.kill)
        done = self.run_line(f"kill -0 {outside.pid}")
        self.assertNotEqual(done["exit"], 0, done)
        self.assertIn("Operation not permitted", done["tail"])
        done = self.run_line(f"kill -TERM {outside.pid}")
        self.assertNotEqual(done["exit"], 0, done)
        self.assertIsNone(outside.poll())       # still running

    @requires_sandbox
    def test_a_command_still_signals_its_own_child_and_itself(self):
        done = self.run_line("sleep 60 & kill $!; wait $! 2>/dev/null; echo child $?; "
                             "kill -0 $$ && echo self")
        self.assertEqual(done["exit"], 0, done)
        self.assertTrue(done["tail"].endswith("child 143\nself\n"), done)

    @requires_sandbox
    def test_run_still_ends_the_group_under_the_profile(self):
        pids = []
        start = time.monotonic()
        done = self.run_line("sleep 60 & sleep 60", timeout=1, on_start=pids.append)
        self.assertLess(time.monotonic() - start, 15)
        self.assertEqual((done["exit"], done["timedOut"]), (None, True))
        self.assertTrue(gone(pids[0]))

    def listener(self, host, family):
        """A listener outside the sandbox on an ephemeral port of `host`,
        answering every connection; its port."""
        server = socket.socket(family)
        server.bind((host, 0))
        server.listen(8)
        self.addCleanup(server.close)

        def answer():
            while True:
                try:
                    conn, _ = server.accept()
                except OSError:
                    return
                conn.close()

        threading.Thread(target=answer, daemon=True).start()
        return server.getsockname()[1]

    def reach(self, profile, *targets):
        """For each (host, port), what a connection from inside the sandbox
        under `profile` gave: "open" or the errno."""
        (self.work / "reach.py").write_text(
            "import socket, sys\n"
            "for target in sys.argv[1:]:\n"
            "    host, port = target.rsplit(':', 1)\n"
            "    try:\n"
            "        socket.create_connection((host, int(port)), timeout=5).close()\n"
            "        print('open')\n"
            "    except OSError as e:\n"
            "        print(e.errno)\n")
        sb = self.dir / "reach.sb"
        sb.write_text(profile)
        line = " ".join([sys.executable, "reach.py"] + [f"{h}:{p}" for h, p in targets])
        done = self.run_line(line, profile=sb)
        self.assertEqual(done["exit"], 0, done)
        return done["tail"].split()

    @requires_sandbox
    def test_an_editor_port_is_refused_once_closed_and_another_stays_reachable(self):
        port = self.listener("127.0.0.1", socket.AF_INET)
        other = self.listener("127.0.0.1", socket.AF_INET)
        targets = [("127.0.0.1", port), ("localhost", port), ("127.0.0.1", other)]
        if socket.has_ipv6:
            try:
                v6 = self.listener("::1", socket.AF_INET6)
            except OSError:
                v6 = None
            if v6 is not None:
                targets.append(("::1", v6))
        for network in (False, True):
            with self.subTest(network=network):
                self.assertEqual(
                    self.reach(fexec.profile([self.work], [], network, closed_ports=[]), *targets),
                    ["open"] * len(targets))
                closed = [port] + [t[1] for t in targets[3:]]
                self.assertEqual(
                    self.reach(fexec.profile([self.work], [], network, closed_ports=closed),
                               *targets),
                    ["1", "1", "open"] + ["1"] * len(targets[3:]))

    @requires_sandbox
    def test_a_registered_editor_port_is_refused_through_the_default(self):
        port = self.listener("127.0.0.1", socket.AF_INET)
        other = self.listener("127.0.0.1", socket.AF_INET)
        targets = [("127.0.0.1", port), ("127.0.0.1", other)]
        self.assertEqual(self.reach(fexec.profile([self.work], []), *targets), ["open", "open"])
        self.assertTrue(store.register_editor(port))
        self.assertEqual(self.reach(fexec.profile([self.work], []), *targets), ["1", "open"])
        self.assertTrue(store.unregister_editor(port))
        self.assertEqual(self.reach(fexec.profile([self.work], []), *targets), ["open", "open"])


    @requires_sandbox
    def test_every_local_port_is_refused_when_the_registry_cannot_be_read(self):
        port = self.listener("127.0.0.1", socket.AF_INET)
        other = self.listener("127.0.0.1", socket.AF_INET)
        with mock.patch.object(store, "editor_ports", return_value=None):
            for network in (False, True):
                with self.subTest(network=network):
                    text = fexec.profile([self.work], [], network)
                    self.assertEqual(self.reach(text, ("127.0.0.1", port), ("localhost", other)),
                                     ["1", "1"])

    def unix_listener(self, path, datagram=False):
        """A unix socket at `path`, made outside the sandbox by the test,
        answering every stream connection."""
        server = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM if datagram
                               else socket.SOCK_STREAM)
        server.bind(str(path))
        self.addCleanup(server.close)
        if not datagram:
            server.listen(8)

            def answer():
                while True:
                    try:
                        conn, _ = server.accept()
                    except OSError:
                        return
                    conn.close()

            threading.Thread(target=answer, daemon=True).start()
        return path

    def reach_unix(self, profile, *paths):
        """For each path, what a connection (a send for one ending .dg) from
        inside the sandbox under `profile` gave: "open" or the errno."""
        (self.work / "reach_unix.py").write_text(
            "import socket, sys\n"
            "for p in sys.argv[1:]:\n"
            "    try:\n"
            "        if p.endswith('.dg'):\n"
            "            socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM).sendto(b'x', p)\n"
            "        else:\n"
            "            s = socket.socket(socket.AF_UNIX); s.settimeout(5); s.connect(p)\n"
            "        print('open')\n"
            "    except OSError as e:\n"
            "        print(e.errno)\n")
        sb = self.dir / "reach_unix.sb"
        sb.write_text(profile)
        done = self.run_line(" ".join([sys.executable, "reach_unix.py"] + [str(p) for p in paths]),
                             profile=sb)
        self.assertEqual(done["exit"], 0, done)
        return done["tail"].split()

    @requires_sandbox
    def test_a_unix_socket_outside_every_write_folder_is_refused(self):
        sibling = self.dir / (self.work.name + "-other")   # shares the work folder's prefix
        sibling.mkdir()
        targets = [self.unix_listener(self.outside / "o.sock"),
                   self.unix_listener(self.outside / "o.dg", datagram=True),
                   self.unix_listener(sibling / "s.sock")]
        for network in (False, True):
            with self.subTest(network=network):
                text = fexec.profile([self.work], [], network)
                self.assertEqual(self.reach_unix(text, *targets), ["1", "1", "1"])
        # The same sockets with no unix-socket rule at all were reachable: the
        # refusal is the rule's.
        loose = fexec.profile([self.work], [], True).replace(
            "(deny network-outbound (remote unix-socket))\n", "")
        self.assertEqual(self.reach_unix(loose, *targets), ["open", "open", "open"])

    @requires_sandbox
    def test_a_unix_socket_in_a_write_folder_or_its_tmp_connects(self):
        env = fexec.command_env(self.work, tmp=made(self.work / "tmp"),
                                home=made(self.work / "home"))
        tmp = Path(env["TMPDIR"])
        self.assertTrue(tmp.is_relative_to(self.work))
        targets = [self.unix_listener(self.work / "w.sock"),
                   self.unix_listener(self.work / "w.dg", datagram=True),
                   self.unix_listener(tmp / "t.sock")]
        for network in (False, True):
            with self.subTest(network=network):
                text = fexec.profile([self.work], [], network)
                self.assertEqual(self.reach_unix(text, *targets), ["open", "open", "open"])

    @requires_sandbox
    def test_multiprocessing_makes_its_sockets_in_tmpdir_and_reaches_them(self):
        # A short folder: multiprocessing puts a socket at
        # $TMPDIR/pymp-XXXXXXXX/sock-XXXXXXXX only while that path stays under
        # its limit (92 on macOS in Python 3.14), else it tries /tmp, which the
        # sandbox refuses. This test's usual folder under /var/folders is too
        # long for that.
        short = Path(tempfile.mkdtemp(prefix="fx", dir="/private/tmp"))
        self.addCleanup(shutil.rmtree, short, True)
        work = short / "work"
        work.mkdir()
        env = fexec.command_env(work, tmp=made(work / "tmp"), home=made(work / "home"))
        self.assertLess(len(env["TMPDIR"]) + 28, 92)
        (work / "mp.py").write_text(
            "import os\n"
            "from multiprocessing.connection import Client, Listener\n"
            "with Listener() as listener:\n"
            "    inside = listener.address.startswith(os.environ['TMPDIR'] + '/')\n"
            "    with Client(listener.address) as c, listener.accept() as conn:\n"
            "        c.send('hi')\n"
            "        print('tmpdir', inside, conn.recv())\n")
        for network in (False, True):
            with self.subTest(network=network):
                sb = self.dir / "mp.sb"
                sb.write_text(fexec.profile([work], [], network))
                done = fexec.run(f"{sys.executable} mp.py", cwd=work, env=env, timeout=30,
                                 log=work / "log.txt", mark="m-sandbox", profile=sb)
                self.assertEqual((done["exit"], done["tail"]), (0, "tmpdir True hi\n"), done)


if __name__ == "__main__":
    unittest.main()
