"""factory_exec: the operator's own commands in a process group of their own,
with a time limit, a log and a heartbeat, and the sandbox-exec profile they
run under. Every command here is a harmless shell line; none is claude.

A test that applies a real profile carries requires_sandbox (sandboxes do not
nest, and this suite is itself run inside one), and a test that starts `ps`
carries requires_ps."""
import os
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
from support import (group_gone, requires_ps, requires_sandbox, requires_unix,  # noqa: E402
                     unix_lines)

unix_lines()

# A process that says it is running (a file it makes) and ends itself.
SLEEPER = "import sys, time; open(sys.argv[2], 'w').close(); time.sleep(float(sys.argv[1]))"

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
          '(deny process-exec (literal "/bin/launchctl"))\n'
          '(deny signal)\n(allow signal (target same-sandbox))\n')
CLOSED = '(deny network-outbound (remote tcp "localhost:8765"))\n'   # the default editor port
TAIL = KEYCHAIN + DENIED + CLOSED


# Two facts of macOS that these tests rest on do not hold on GitHub's Macs: the
# environment of the system's own programs is shown there, and Apple's tool shims
# find no cache they may write.
NOT_GITHUBS_MAC = unittest.skipIf(bool(os.environ.get("GITHUB_ACTIONS")), "not on GitHub's Macs")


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


@requires_unix("the Mac's sandbox")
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


@requires_unix("the Mac's sandbox")
class DenyWriteProfileTest(Folder):
    def test_denied_writes_follow_the_allow_with_every_folder_on_the_way(self):
        work = self.dir / "work"
        (work / ".git").mkdir(parents=True)
        text = fexec.profile([work], [], deny_write=[
            (work / ".claude", "subpath"), (work / ".git" / "config", "literal"),
            (str(work / ".git" / "commondir"), "literal")])
        self.assertIn(
            f'(allow file-write* (subpath "{work}") {DEVICES})\n'
            f'(deny file-write* (literal "{work}") (subpath "{work}/.claude") '
            f'(literal "{work}/.git") (literal "{work}/.git/config") '
            f'(literal "{work}/.git/commondir"))\n', text)

    def test_nothing_below_the_write_folder_is_resolved(self):
        work, elsewhere = self.dir / "work", self.dir / "elsewhere"
        work.mkdir()
        elsewhere.mkdir()
        (work / ".git").symlink_to(elsewhere)          # made by a command: not followed
        text = fexec.profile([work], [], deny_write=[(work / ".git" / "config", "literal")])
        self.assertIn(f'(literal "{work}/.git/config")', text)
        self.assertNotIn(str(elsewhere), text)

    def test_the_kind_is_the_callers_not_looked_up(self):
        work = self.dir / "work"
        work.mkdir()
        (work / "afile").write_text("x")
        text = fexec.profile([work], [], deny_write=[(work / "afile", "subpath"),
                                                     (work / "missing", "literal")])
        self.assertIn(f'(subpath "{work}/afile")', text)
        self.assertIn(f'(literal "{work}/missing")', text)

    def test_a_denied_write_outside_a_write_folder_or_of_no_kind_is_refused(self):
        work = self.dir / "work"
        work.mkdir()
        for bad in ([(self.dir / "other", "literal")], [(work, "subpath")],
                    [(work / "x", "regex")], [str(work / "x")], [(work / 'q"x', "literal")]):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError) as caught:
                    fexec.profile([work], [], deny_write=bad)
                self.assertNotIn(str(self.dir), str(caught.exception))

    def test_without_denied_writes_the_profile_is_as_before(self):
        work = self.dir / "work"
        work.mkdir()
        self.assertEqual(fexec.profile([work], []), fexec.profile([work], [], deny_write=()))


@requires_unix("the Mac's sandbox")
class HiddenTest(unittest.TestCase):
    def test_the_secrets_under_home_then_the_extras(self):
        home = "/h/me"
        self.assertEqual(fexec.hidden(home, ["~/.vault", "/opt/keys", "~"]), [
            "/h/me/.ssh", "/h/me/.aws", "/h/me/.azure", "/h/me/.config/gh",
            "/h/me/.config/gcloud", "/h/me/.netrc", "/h/me/.npmrc", "/h/me/.pypirc",
            "/h/me/.git-credentials", "/h/me/.gnupg", "/h/me/.docker", "/h/me/.kube",
            "/h/me/.claude", "/h/me/Library/Keychains",
            "/h/me/.config/git/credentials", "/h/me/.config/op", "/h/me/.cargo/credentials",
            "/h/me/.cargo/credentials.toml", "/h/me/.gem/credentials",
            "/h/me/.composer/auth.json", "/h/me/.pulumi/credentials.json",
            "/h/me/.fly/config.yml", "/h/me/.orbstack",
            "/h/me/.terraform.d/credentials.tfrc.json", "/h/me/.vault-token", "/h/me/.local/share/atuin",
            "/h/me/.bash_history", "/h/me/.zsh_history", "/h/me/.zsh_sessions",
            "/h/me/.python_history", "/h/me/.node_repl_history",
            "/h/me/.local/share/uv/credentials",
            "/h/me/Library/Application Support/pypoetry/auth.toml",
            "/h/me/Library/Preferences/pypoetry/auth.toml", "/h/me/.config/pypoetry/auth.toml",
            "/h/me/.vault", "/opt/keys", "/h/me"])

    def test_each_once_and_nothing_inside_another(self):
        self.assertEqual(len(set(fexec.HIDDEN)), len(fexec.HIDDEN))
        for a in fexec.HIDDEN:
            for b in fexec.HIDDEN:
                if a != b:
                    self.assertFalse(a.startswith(b + "/"), (a, b))

    def test_no_extras_and_the_git_config_stays_readable(self):
        found = fexec.hidden(Path("/h/me"))
        self.assertEqual(len(found), 35)
        self.assertNotIn("/h/me/.gitconfig", found)
        self.assertNotIn("/h/me/.config/git", found)

    def test_a_relative_extra_is_refused(self):
        for entry in (".ssh", "keys/x", "~user/x", "", "./a"):
            with self.subTest(entry=entry):
                with self.assertRaises(ValueError) as caught:
                    fexec.hidden("/h/me", [entry])
                self.assertIn(repr(entry), str(caught.exception))


@requires_unix("the Mac's sandbox")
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
    @requires_unix("four variables")
    def test_exactly_four_variables(self):
        env = fexec.command_env(self.dir, tmp=made(self.dir / "tmp"), home=made(self.dir / "h"))
        self.assertEqual(sorted(env), ["HOME", "LANG", "PATH", "TMPDIR"])
        self.assertEqual(env["HOME"], str(self.dir / "h"))
        self.assertEqual(env["TMPDIR"], str(self.dir / "tmp"))
        self.assertEqual(env["PATH"], os.pathsep.join(
            p for p in os.environ["PATH"].split(os.pathsep) if p and os.path.isabs(p)))
        self.assertFalse((self.dir / "home").exists())      # nothing made beside `work`

    @requires_unix("a PATH of a Mac")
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
        done = self.run_line("env | cut -c1-40")     # PATH alone can fill the tail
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
        self.assertTrue(group_gone(pids[0]))

    def test_a_background_child_does_not_outlive_the_command(self):
        pids = []
        done = self.run_line("sleep 60 & echo started", on_start=pids.append)
        self.assertEqual((done["exit"], done["tail"]), (0, "started\n"))
        self.assertTrue(group_gone(pids[0]))

    def test_a_callback_that_raises_ends_the_group_and_propagates(self):
        pids = []

        def beat():
            raise RuntimeError("stop it")

        with self.assertRaises(RuntimeError):
            self.run_line("sleep 60", on_start=pids.append, on_heartbeat=beat,
                          heartbeat_seconds=0.1)
        self.assertTrue(group_gone(pids[0]))

        def start(pid):
            pids.append(pid)
            raise ValueError("no")

        with self.assertRaises(ValueError):
            self.run_line("sleep 60", on_start=start)
        self.assertTrue(group_gone(pids[-1]))

    @requires_unix("a process group")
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
        self.assertTrue(group_gone(proc.pid))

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

    def test_a_burst_loses_nothing(self):
        done = self.run_line("python3 -c \"import sys; sys.stdout.write('z' * 2000000)\"; "
                             "echo end >&2")
        self.assertEqual(done["exit"], 0, done)
        self.assertEqual((self.dir / "log.txt").read_bytes(), b"z" * 2000000 + b"end\n")

    @requires_unix("/dev/fd")
    def test_the_log_is_never_given_to_the_command(self):
        done = self.run_line("ls -l /dev/fd/1 /dev/fd/2 | grep -c log.txt; "
                             "[ -p /dev/stdout ] && echo a-pipe")
        self.assertEqual(done["tail"], "0\na-pipe\n", done)

    @requires_unix("a process that leaves its group")
    def test_a_process_holding_the_pipe_does_not_hold_the_run(self):
        """m2: a child that has left the command's group (it made `ready` after
        its setsid, and the shell waits for that before it exits) keeps the
        pipe's write end and writes later. The run ends with the shell, the
        child's later write fails (EPIPE, errno 32: the launcher closed the
        pipe) and never reaches the log. Against a run that gave the command
        the log file itself, the late write lands in the log and `said` is
        "wrote". The child carries this test's own HOME (a folder made by the
        test) and is ended by it."""
        home = self.dir / "home"
        self.addCleanup(fexec.end_left_behind, [f"HOME={home}"], [], [str(self.dir)])
        script = self.dir / "child.py"
        script.write_text(
            "import os, sys, time\n"
            "os.setsid()\n"
            "open(sys.argv[1], 'w').close()\n"
            "time.sleep(1.5)\n"
            "try:\n"
            "    print('late', flush=True)\n"
            "    said = 'wrote'\n"
            "except OSError as e:\n"
            "    said = str(e.errno)\n"
            "open(sys.argv[2], 'w').write(said)\n"
            "time.sleep(20)\n")
        ready, said = self.dir / "ready", self.dir / "said"
        line = (f"python3 {script} {ready} {said} & "
                f"until [ -e {ready} ]; do sleep 0.02; done; echo started")
        started = time.monotonic()
        done = self.run_line(line)
        self.assertLess(time.monotonic() - started, 1.4)
        self.assertEqual((done["exit"], done["tail"]), (0, "started\n"))
        until = time.monotonic() + 10
        while time.monotonic() < until and not said.exists():
            time.sleep(0.05)
        time.sleep(0.1)
        self.assertEqual(said.read_text(), "32")
        self.assertEqual((self.dir / "log.txt").read_text(), "started\n")

    @requires_unix("a limit on descriptors")
    def test_a_descriptor_above_1024_is_read(self):
        """m1: select.select refuses a descriptor at or above FD_SETSIZE; the
        run uses a selector. The test raises its own soft limit, holds
        descriptors until the pipe's number is above 1100, and puts both
        back."""
        import resource
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        want = 1400
        if hard != resource.RLIM_INFINITY and hard < want:
            self.skipTest("the hard limit on open files is below 1400")
        if soft == resource.RLIM_INFINITY or soft < want:
            resource.setrlimit(resource.RLIMIT_NOFILE, (want, hard))
            self.addCleanup(resource.setrlimit, resource.RLIMIT_NOFILE, (soft, hard))
        held = []
        self.addCleanup(lambda: [os.close(fd) for fd in held])
        base = os.open(os.devnull, os.O_RDONLY)
        held.append(base)
        while held[-1] < 1100:
            held.append(os.dup(base))
        done = self.run_line("echo above-1024; echo err >&2")
        self.assertEqual((done["exit"], done["tail"]), (0, "above-1024\nerr\n"))
        r, w = os.pipe()                # what the run's pipe got: above 1100
        os.close(r)
        os.close(w)
        self.assertGreater(r, 1100)

    def test_the_shells_own_errors_name_sh(self):
        done = self.run_line("no-such-command-here")
        self.assertEqual(done["exit"], 127)
        self.assertTrue(done["tail"].startswith("sh: "), done["tail"])
        self.assertNotIn("--session-id", done["tail"])

    @requires_unix("signals")
    def test_a_child_killed_by_a_signal_gives_128_plus_its_number(self):
        done = self.run_line("sh -c 'kill -9 $$'")
        self.assertEqual((done["exit"], done["timedOut"]), (137, False))

    @requires_unix("signals")
    def test_a_command_killed_by_a_signal_has_no_exit_code(self):
        done = self.run_line("kill -9 $$")
        self.assertIsNone(done["exit"])
        self.assertFalse(done["timedOut"])

    @requires_unix("/bin/sh")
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
        import pwd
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
        # The pause lets the child reach sleep: a SIGTERM sent while the
        # forked shell is still setting its signals up can be lost (seen once,
        # under a loaded full run: the line waited its 30 s out).
        done = self.run_line("sleep 60 & sleep 0.2; kill $!; wait $! 2>/dev/null; "
                             "echo child $?; kill -0 $$ && echo self")
        self.assertEqual(done["exit"], 0, done)
        self.assertTrue(done["tail"].endswith("child 143\nself\n"), done)

    @requires_sandbox
    def test_run_still_ends_the_group_under_the_profile(self):
        pids = []
        start = time.monotonic()
        done = self.run_line("sleep 60 & sleep 60", timeout=1, on_start=pids.append)
        self.assertLess(time.monotonic() - start, 15)
        self.assertEqual((done["exit"], done["timedOut"]), (None, True))
        self.assertTrue(group_gone(pids[0]))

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


class DenyWriteSandboxTest(Folder):
    """Under a real profile with denied writes (measured: renaming a folder
    above a denied path would otherwise carry it out of its rule)."""

    def setUp(self):
        super().setUp()
        self.work = self.dir / "work"
        (self.work / ".git" / "hooks").mkdir(parents=True)
        (self.work / ".git" / "config").write_text("[core]\n")
        self.other = self.dir / "other"
        self.other.mkdir()
        self.sb = self.dir / "profile.sb"
        self.sb.write_text(fexec.profile([self.work, self.other], [], deny_write=[
            (self.work / ".git" / "config", "literal"),
            (self.work / ".git" / "commondir", "literal"),
            (self.work / ".git" / "hooks", "subpath"), (self.work / ".claude", "subpath")]))

    def run_line(self, line):
        env = fexec.command_env(self.work, tmp=made(self.other / "tmp"),
                                home=made(self.other / "home"))
        return fexec.run(line, cwd=self.work, env=env, timeout=30,
                         log=self.dir / "log.txt", mark="m-deny", profile=self.sb)

    @requires_sandbox
    def test_a_denied_path_its_ancestors_and_a_new_name_are_refused(self):
        for line in ("echo x >> .git/config", "ln -s ../c .git/commondir",
                     "touch .git/hooks/pre-commit", "mkdir .claude",
                     "mv .git .g", f"mv {self.work} {self.other}/moved",
                     f"ln .git/config {self.other}/hard", "rm .git/config"):
            with self.subTest(line=line):
                done = self.run_line(line)
                self.assertNotEqual(done["exit"], 0, line)
                self.assertIn("Operation not permitted", done["tail"])
        self.assertEqual((self.work / ".git" / "config").read_text(), "[core]\n")
        self.assertFalse(os.path.lexists(self.work / ".git" / "commondir"))
        self.assertEqual(os.listdir(self.work / ".git" / "hooks"), [])
        self.assertFalse(os.path.lexists(self.work / ".claude"))
        done = self.run_line("echo x > src.py && echo i > .git/index && mkdir -p .git/objects/ab "
                             "&& echo o > .git/objects/ab/cd && echo ok")
        self.assertEqual((done["exit"], done["tail"]), (0, "ok\n"))


@requires_unix("the Mac's sandbox")
class LaunchctlTest(Folder):
    def test_every_profile_refuses_launchctl(self):
        for network in (False, True):
            for kw in ({}, {"home": self.dir, "home_open": []}):
                with self.subTest(network=network, home=bool(kw)):
                    text = fexec.profile([self.dir], [],
                                         network=network, **kw)
                    self.assertIn('(deny process-exec (literal "/bin/launchctl"))\n', text)

    @requires_sandbox
    def test_launchctl_help_runs_only_without_the_profile(self):
        # `help` is harmless and touches no job; no other subcommand is ever run here.
        work = made(self.dir / "work")
        env = fexec.command_env(work, tmp=made(work / "tmp"), home=made(work / "home"))
        sb = self.dir / "p.sb"
        for network in (False, True):
            with self.subTest(network=network):
                sb.write_text(fexec.profile([work], [], network=network))
                done = fexec.run("/bin/launchctl help >/dev/null", cwd=work, env=env,
                                 timeout=30, log=self.dir / "log.txt", mark="m-lc", profile=sb)
                self.assertEqual(done["exit"], 126, done)
                self.assertIn("Operation not permitted", done["tail"])
        done = fexec.run("/bin/launchctl help >/dev/null", cwd=work, env=env, timeout=30,
                         log=self.dir / "log.txt", mark="m-lc")
        self.assertEqual(done["exit"], 0, done)


@requires_unix("the Mac's sandbox")
class OpenListTest(unittest.TestCase):
    HOME = "/h/me"

    def open(self, *entries, extra=(), keep_out=()):
        return fexec.open_list(self.HOME, ":".join(entries), extra, keep_out)

    def test_a_tool_folder_opens_the_homes_child_that_holds_it(self):
        for entry, wanted in (("/h/me/.pyenv/shims", "/h/me/.pyenv"),
                              ("/h/me/.nvm/versions/node/v24/bin", "/h/me/.nvm"),
                              ("/h/me/go/bin", "/h/me/go"),
                              ("/h/me/miniconda3/bin", "/h/me/miniconda3"),
                              ("/h/me/bin", "/h/me/bin")):
            with self.subTest(entry=entry):
                self.assertEqual(self.open(entry), [wanted])

    def test_cargo_brings_rustup(self):
        self.assertEqual(self.open("/h/me/.cargo/bin"), ["/h/me/.cargo", "/h/me/.rustup"])

    def test_in_a_standard_folder_only_the_entrys_parent_or_itself(self):
        self.assertEqual(self.open("/h/me/Library/Python/3.9/bin"), ["/h/me/Library/Python/3.9"])
        self.assertEqual(self.open("/h/me/Documents/tools/x/bin"), ["/h/me/Documents/tools/x"])
        self.assertEqual(self.open("/h/me/Applications/bin"), ["/h/me/Applications/bin"])
        for name in fexec.STANDARD_FOLDERS:
            with self.subTest(name=name):
                # m8: a standard folder as an entry opens nothing.
                self.assertEqual(self.open(f"/h/me/{name}"), [])
                self.assertEqual(self.open(f"/h/me/{name.upper()}/"), [])
                self.assertEqual(self.open(f"/h/me/{name}/a/b"), [f"/h/me/{name}/a"])
                self.assertEqual(self.open(f"/h/me/{name}/bin"), [f"/h/me/{name}/bin"])

    def test_a_data_root_is_never_opened_whole(self):
        # I-1: an entry right in a data root opens itself; one deeper, its
        # parent; the data root itself, nothing.
        for root in fexec.TOO_WIDE:
            with self.subTest(root=root):
                self.assertEqual(self.open(f"/h/me/{root}"), [])
                found = self.open(f"/h/me/{root}/bin")
                self.assertEqual(found, [f"/h/me/{root}/bin"])
                self.assertEqual(self.open(f"/h/me/{root}/vendor/bin"),
                                 [f"/h/me/{root}/vendor"])
        self.assertEqual(self.open("/h/me/Library/Application Support/Vendor/x/bin"),
                         ["/h/me/Library/Application Support/Vendor/x"])

    def test_the_xdg_folders_open_only_the_entrys_parent_or_itself(self):
        self.assertEqual(self.open("/h/me/.local/bin"), ["/h/me/.local/bin"])
        self.assertEqual(self.open("/h/me/.config/x/bin"), ["/h/me/.config/x"])
        self.assertEqual(self.open("/h/me/.cache/tool/1.0/bin"), ["/h/me/.cache/tool/1.0"])

    def test_standard_folders_are_compared_as_the_volume_compares_names(self):
        # Measured: on a volume that ignores case, ~/documents/x/bin was
        # ~/Documents/x/bin, and opening ~/documents opened ~/Documents.
        self.assertEqual(self.open("/h/me/documents/x/bin"), ["/h/me/documents/x"])
        self.assertEqual(self.open("/h/me/LIBRARY/x/bin"), ["/h/me/LIBRARY/x"])
        self.assertEqual(self.open("/h/me/.Config/x/bin"), ["/h/me/.Config/x"])
        # One name, composed and decomposed: kept out alike.
        self.assertEqual(self.open("/h/me/cafe\u0301/bin", keep_out=["/h/me/caf\u00e9"]), [])

    def test_what_opens_nothing(self):
        for entry in ("/h/me", "/h/me/", "/usr/bin", "/h/meet/bin", "bin", "", "~/bin",
                      "./.local/bin"):
            with self.subTest(entry=entry):
                self.assertEqual(self.open(entry), [])

    def test_each_once_and_sorted(self):
        self.assertEqual(self.open("/h/me/.pyenv/shims", "/usr/bin", "/h/me/.local/bin",
                                   "/h/me/.pyenv/bin"), ["/h/me/.local/bin", "/h/me/.pyenv"])

    def test_the_operators_list(self):
        # Only ~/... (an absolute entry would name the account: read_problem).
        self.assertEqual(self.open(extra=["~/tools/sdk", "/h/me/opt/x", "/opt/y", "~", "~/"]),
                         ["/h/me/tools/sdk"])

    def test_the_repository_and_the_roots_are_kept_out(self):
        keep = ["/h/me/Documents/proj", "/h/me/.product-backlog-factory/work", "/private/tmp/pbf"]
        self.assertEqual(self.open("/h/me/Documents/proj/bin",            # inside
                                   "/h/me/Documents/proj/node_modules/.bin",
                                   "/h/me/Documents",                       # above the repo
                                   "/h/me/.product-backlog-factory/work/p/bin",
                                   "/h/me/.local/bin", keep_out=keep,
                                   extra=["~/Documents/proj", "~/Documents"]),
                         ["/h/me/.local/bin"])

    def test_the_repository_written_in_another_case_is_kept_out_too(self):
        self.assertEqual(self.open("/h/me/documents/PROJ/bin", "/h/me/code/App/bin",
                                   keep_out=["/h/me/Documents/proj", "/h/me/code/app"]), [])

    def test_a_child_above_the_repository_narrows_to_the_entry(self):
        # ~/code holds the repository: the tool's own folder is opened instead.
        keep = ["/h/me/code/app"]
        self.assertEqual(self.open("/h/me/code/bin", keep_out=keep), ["/h/me/code/bin"])
        self.assertEqual(self.open("/h/me/code/tools/x/bin", keep_out=keep),
                         ["/h/me/code/tools/x"])
        self.assertEqual(self.open("/h/me/code/app/bin", keep_out=keep), [])


def above(hidden):
    return (f"cannot be above the hidden path {hidden} (a folder inside it that holds no "
            "hidden path can be)")


@requires_unix("the Mac's sandbox")
class ReadProblemTest(unittest.TestCase):
    HOME = "/h/me"

    def test_good_entries(self):
        for entry in ("~/tools", "~/tools/sdk/", "~/.config/git-tools", "~/.local/bin"):
            with self.subTest(entry=entry):
                self.assertIsNone(fexec.read_problem(entry, self.HOME, ["~/.vault"]))

    def test_refused_entries(self):
        absolute = "must be written from the home folder, as ~/..., so the config names no account"
        WIDE = ("is too wide: it holds other programs' data; name the tool's own folder "
                "inside it, such as {}/<tool>").format
        for entry, why in (("tools", "must be ~/..."),
                           ("~user/x", "must be ~/..."),
                           ("~", "cannot be the home folder itself"),
                           ("~/", "cannot be the home folder itself"),
                           ("/h/me", absolute),
                           ("/h/me/opt/x", absolute),
                           ("/opt/x", absolute),
                           ("/h/meet/x", absolute),
                           ("~/a/../b", "must be a plain path, with no empty, . or .. part"),
                           ("~/a//b", "must be a plain path, with no empty, . or .. part"),
                           ("~/./b", "must be a plain path, with no empty, . or .. part"),
                           ('~/a"b', "must not hold a double quote, a backslash or a "
                                     "control character"),
                           ("~/a\nb", "must not hold a double quote, a backslash or a "
                                      "control character"),
                           ("~/.ssh", "cannot be in the hidden path ~/.ssh"),
                           ("~/.ssh/keys", "cannot be in the hidden path ~/.ssh"),
                           ("~/.config", WIDE("~/.config")),
                           ("~/Library", WIDE("~/Library")),
                           ("~/.vault/x", "cannot be in the hidden path ~/.vault"),
                           ("~/.local", WIDE("~/.local")),
                           ("~/.cargo", above("~/.cargo/credentials")),
                           ("~/.local/share/atuin/x",
                            "cannot be in the hidden path ~/.local/share/atuin"),
                           ("~/media/x", "cannot be in the hidden path ~/media")):
            with self.subTest(entry=entry):
                found = fexec.read_problem(entry, self.HOME,
                                           ["~/.vault", "relative/x", "/h/me/media"])
                self.assertEqual(found, why)
                self.assertNotIn("/h/me", found)
        # m10: a hidden path outside the home folder is never named.
        self.assertEqual(fexec.read_problem("~/x", self.HOME, ["/h"]),
                         "cannot be in a hidden path of stages.verify.hide")

    def test_too_wide_folders_are_refused_with_what_to_write_instead(self):
        # I-1: data roots and the shared folders above them are never opened
        # whole; the tool's own folder inside them is.
        for entry in ("~/Library", "~/Library/Application Support", "~/Library/Caches",
                      "~/Library/Containers", "~/Library/Group Containers",
                      "~/Library/Preferences", "~/.local", "~/.local/share", "~/.config",
                      "~/.cache", "~/library/application support/", "~/.LOCAL/share",
                      "~/.local/state"):
            with self.subTest(entry=entry):
                found = fexec.read_problem(entry, self.HOME)
                self.assertIsNotNone(found)
                self.assertTrue(found.startswith("is too wide: it holds other programs' data; "
                                                 "name the tool's own folder inside it"), found)
                self.assertNotIn("/h/me", found)
        for entry in ("~/Library/Application Support/Vendor", "~/Library/Caches/tool",
                      "~/Library/Python/3.9", "~/.local/share/uv/tools", "~/.cache/tool",
                      "~/.local/share/uv/python", "~/.config/tool"):
            with self.subTest(entry=entry):
                self.assertIsNone(fexec.read_problem(entry, self.HOME))
        # uv's credentials are hidden, so uv's folder whole is refused too.
        self.assertEqual(fexec.read_problem("~/.local/share/uv", self.HOME),
                         above("~/.local/share/uv/credentials"))
        # So is poetry's config folder, where its auth.toml is.
        self.assertEqual(fexec.read_problem("~/Library/Application Support/pypoetry", self.HOME),
                         above("~/Library/Application Support/pypoetry/auth.toml"))
        self.assertIsNone(fexec.read_problem("~/Library/Application Support/pypoetry/venv",
                                             self.HOME))

    def test_a_hidden_path_in_another_spelling_is_refused(self):
        # m-3: the volume does not care about case or Unicode form, nor does
        # the check.
        for entry, why in (("~/.SSH", "cannot be in the hidden path ~/.ssh"),
                           ("~/.Ssh/keys", "cannot be in the hidden path ~/.ssh"),
                           ("~/library/keychains", "cannot be in the hidden path "
                                                   "~/Library/Keychains"),
                           ("~/.local/share/UV", above("~/.local/share/uv/credentials")),
                           ("~/.local/share/uv/Credentials",
                            "cannot be in the hidden path ~/.local/share/uv/credentials"),
                           ("~/.vault/x", "cannot be in the hidden path ~/.vault"),
                           ("~/.VAULT", "cannot be in the hidden path ~/.vault"),
                           ("~/.cafe\u0301/x", "cannot be in the hidden path ~/.caf\u00e9")):
            with self.subTest(entry=entry):
                self.assertEqual(fexec.read_problem(entry, self.HOME,
                                                    ["~/.vault", "~/.caf\u00e9"]), why)

    def test_a_folder_inside_one_above_a_hidden_path_is_accepted(self):
        # m10: the message says so; here is the proof.
        for entry in ("~/.cargo/bin", "~/.local/share/uv/tools", "~/.config/x", "~/.pulumi/bin",
                      "~/.fly/bin"):
            with self.subTest(entry=entry):
                self.assertIsNone(fexec.read_problem(entry, self.HOME))


@requires_unix("the Mac's sandbox")
class HomeProfileTest(Folder):
    """A stand-in home made by the test, with the work root and the main
    repository (hidden, as verify and the build's set-up hide it) inside it."""

    def setUp(self):
        super().setUp()
        self.home = self.dir / "home"
        self.work, self.tmp = self.home / "work", self.dir / "tmp"
        self.repo = self.home / "Documents" / "proj"
        self.checkout = self.work / "proj" / "BL-001" / "verify" / "abc" / "checkout"
        self.own_home = self.checkout.parent / "home"
        self.own_tmp = self.tmp / "0123.abc" / "t"
        for folder in (self.checkout, self.own_home, self.own_tmp, self.home / ".pyenv" / "bin",
                       self.home / "tools" / "sdk", self.home / ".config" / "x" / "bin",
                       self.home / ".config" / "gh", self.home / "Documents" / "other",
                       self.home / ".cargo" / "bin", self.home / ".local" / "bin",
                       self.home / ".local" / "share" / "atuin", self.home / ".local" / "lib",
                       self.repo / "docs" / "runs" / "r1"):
            folder.mkdir(parents=True)
        (self.home / "Documents" / "other" / ".env").write_text("SECRET=1\n")
        (self.home / ".config" / "gh" / "hosts.yml").write_text("token\n")
        (self.home / ".cargo" / "credentials.toml").write_text("token\n")
        (self.home / ".local" / "share" / "atuin" / "history").write_text("history\n")
        (self.home / ".local" / "lib" / "other").write_text("other\n")
        (self.home / "tools" / "sdk" / "VERSION").write_text("sdk 1\n")
        (self.checkout / "file.txt").write_text("in the checkout\n")
        tool = self.home / ".pyenv" / "bin" / "fxtool"
        tool.write_text("#!/bin/sh\necho tool-ran\n")
        tool.chmod(0o755)
        self.path = os.pathsep.join([f"{self.home}/.pyenv/bin", f"{self.home}/.config/x/bin",
                                     f"{self.home}/.cargo/bin", f"{self.home}/.local/bin",
                                     fexec.command_path()])
        self.opened = fexec.open_list(self.home, self.path, ["~/tools/sdk"],
                                      keep_out=[self.work, self.tmp, self.repo])

    def text(self, network=False):
        return fexec.profile([self.checkout, self.own_home, self.own_tmp],
                             fexec.hidden(self.home, [str(self.repo)]), network=network,
                             closed_ports=[], confine=[self.work, self.tmp], home=self.home,
                             home_open=self.opened)

    def test_the_order_of_the_read_rules(self):
        h = str(self.home)
        self.assertEqual(self.opened, [f"{h}/.cargo", f"{h}/.config/x", f"{h}/.local/bin",
                                       f"{h}/.pyenv", f"{h}/.rustup", f"{h}/tools/sdk"])
        lines = self.text().splitlines()
        own = [self.checkout, self.own_home, self.own_tmp]
        wanted = [
            f'(deny file-read* (subpath "{h}"))',
            f'(allow file-read-metadata (literal "{h}") (literal "{h}/.config") '
            f'(literal "{h}/.local") (literal "{h}/tools"))',
            "(allow file-read* " + " ".join(f'(subpath "{x}")' for x in self.opened) + ")",
            f'(deny file-read* (subpath "{self.work}") (subpath "{self.tmp}"))',
            None,                                   # the roots' lookups (ConfineTest's)
            "(allow file-read* " + " ".join(f'(subpath "{x}")' for x in own) + ")",
            None]                                   # the hidden paths
        at = lines.index(wanted[0])
        for n, line in enumerate(wanted):
            if line is not None:
                self.assertEqual(lines[at + n], line)
        self.assertTrue(lines[at + 6].startswith("(deny file-read* (subpath "))
        self.assertIn(f'(subpath "{h}/.config/gh")', lines[at + 6])
        self.assertIn(f'(subpath "{self.repo}")', lines[at + 6])

    def test_without_home_nothing_of_it(self):
        text = fexec.profile([self.checkout], [], closed_ports=[], home_open=self.opened)
        self.assertNotIn(str(self.home / ".pyenv"), text)
        self.assertNotIn("file-read", text)

    def test_an_entry_outside_home_or_in_a_root_is_left_out(self):
        text = fexec.profile([self.checkout], [], closed_ports=[], confine=[self.work, self.tmp],
                             home=self.home,
                             home_open=[self.home, self.dir / "elsewhere", self.work / "x"])
        self.assertNotIn(f'(allow file-read* (subpath "{self.home}"', text)
        self.assertNotIn("elsewhere", text)
        self.assertNotIn(f'(subpath "{self.work}/x")', text)

    def run_in(self, line, network=False, log=None):
        sb = self.dir / f"home-{network}.sb"
        sb.write_text(self.text(network))
        env = dict(fexec.command_env(self.checkout, tmp=self.own_tmp, home=self.own_home),
                   PATH=self.path)
        return fexec.run(line, cwd=self.checkout, env=env, timeout=30,
                         log=log or self.dir / "log.txt", mark="m-home", profile=sb)

    @requires_sandbox
    def test_a_file_elsewhere_in_the_home_folder_is_unreadable(self):
        for network in (True, False):          # a set-up command, a verification command
            with self.subTest(network=network):
                done = self.run_in(f"cat '{self.home}/Documents/other/.env'", network)
                self.assertNotEqual(done["exit"], 0, done)
                self.assertIn("Operation not permitted", done["tail"])
                done = self.run_in(f"ls '{self.home}'", network)
                self.assertNotEqual(done["exit"], 0, done)

    @requires_sandbox
    def test_a_tool_folder_on_path_and_the_operators_list_are_readable(self):
        done = self.run_in(f"fxtool && cat '{self.home}/tools/sdk/VERSION'")
        self.assertEqual((done["exit"], done["tail"]), (0, "tool-ran\nsdk 1\n"), done)

    @requires_sandbox
    def test_a_hidden_path_in_an_opened_folder_stays_hidden(self):
        done = self.run_in(f"ls '{self.home}/.cargo' && cat '{self.home}/.cargo/credentials.toml'")
        self.assertNotEqual(done["exit"], 0, done)
        self.assertTrue(done["tail"].startswith("bin\ncredentials.toml\n"), done)
        self.assertIn("Operation not permitted", done["tail"])

    @requires_sandbox
    def test_a_tool_folder_in_local_or_config_opens_only_itself(self):
        for path in (".local/share/atuin/history", ".local/lib/other", ".config/gh/hosts.yml"):
            with self.subTest(path=path):
                done = self.run_in(f"cat '{self.home}/{path}'")
                self.assertNotEqual(done["exit"], 0, done)
                self.assertIn("Operation not permitted", done["tail"])
        done = self.run_in(f"ls '{self.home}/.local/bin' '{self.home}/.config/x'")
        self.assertEqual(done["exit"], 0, done)

    @requires_sandbox
    @NOT_GITHUBS_MAC
    def test_a_log_in_a_hidden_folder_takes_a_program_that_examines_its_output(self):
        # Measured before the pipe: cat was refused ("stdout: Operation not
        # permitted"), /usr/bin/python3 lost its output and node aborted.
        log = self.repo / "docs" / "runs" / "r1" / "setup.log"
        lines = ["/bin/cat file.txt",
                 "/usr/bin/python3 -c \"import os, sys; os.fstat(1); print('fstat-ok')\""]
        wanted = ["in the checkout", "fstat-ok"]
        if shutil.which("node", path=self.path):
            lines.append("node -e \"console.log('node-ok')\"")
            wanted.append("node-ok")
        # Its first start on a computer writes a cache no command may write.
        subprocess.run(["/usr/bin/python3", "-c", "pass"], capture_output=True, timeout=60)
        for line, out in zip(lines, wanted):
            with self.subTest(line=line):
                done = self.run_in(line, log=log)
                self.assertEqual(done["exit"], 0, done)
                self.assertEqual(done["tail"], out + "\n")
        self.assertEqual(log.read_text().splitlines(), wanted)

    @requires_sandbox
    def test_the_commands_own_folders_work_with_the_work_root_in_the_home_folder(self):
        line = ('pwd -P; cd "$HOME" && pwd -P && touch h; cd "$TMPDIR" && pwd -P && touch t; '
                "python3 -c 'import os; print(os.getcwd() == os.path.realpath(\".\"))'; "
                "/usr/bin/env | grep -c '^HOME='")
        done = self.run_in(line)
        self.assertEqual(done["exit"], 0, done)
        self.assertEqual(done["tail"].splitlines(), [
            os.path.realpath(self.checkout), os.path.realpath(self.own_home),
            os.path.realpath(self.own_tmp), "True", "1"])
        self.assertTrue((self.own_home / "h").exists())
        self.assertTrue((self.own_tmp / "t").exists())


@requires_unix("the Mac's sandbox")
class ClosedTest(Folder):
    """profile's `closed`: a stand-in shared folder made by the test, which
    holds another program's file and the temporary root."""

    def setUp(self):
        super().setUp()
        self.shared = self.dir / "shared"
        self.work, self.tmp = self.dir / "work", self.shared / "deep" / "tmp"
        self.checkout = self.work / "p" / "BL-001" / "verify" / "abc" / "checkout"
        self.own_home = self.checkout.parent / "home"
        self.own_tmp = self.tmp / "0123.abc" / "t"
        for folder in (self.checkout, self.own_home, self.own_tmp, self.shared / "other"):
            folder.mkdir(parents=True)
        (self.shared / "other" / "note").write_text("someone else's\n")

    def text(self):
        return fexec.profile([self.checkout, self.own_home, self.own_tmp], [], closed_ports=[],
                             confine=[self.work, self.tmp], closed=[self.shared])

    def test_the_rules_come_before_the_roots(self):
        lines = self.text().splitlines()
        at = lines.index(f'(deny file-read* (subpath "{self.shared}"))')
        self.assertEqual(lines[at + 1], f'(allow file-read-metadata (literal "{self.shared}") '
                                        f'(literal "{self.shared}/deep"))')
        self.assertEqual(lines[at + 2],
                         f'(deny file-read* (subpath "{self.work}") (subpath "{self.tmp}"))')

    def test_shared_temp(self):
        found = fexec.shared_temp()
        self.assertEqual(found[0], "/private/tmp")
        self.assertLessEqual(len(found), 2)
        for folder in found[1:]:
            self.assertEqual(folder, os.path.realpath(folder))
            self.assertTrue(folder.startswith("/private/var/folders/"), folder)

    @requires_sandbox
    def test_another_programs_file_is_unreadable_and_the_own_folders_work(self):
        sb = self.dir / "closed.sb"
        sb.write_text(self.text())
        env = fexec.command_env(self.checkout, tmp=self.own_tmp, home=self.own_home)
        line = (f"cat '{self.shared}/other/note'; ls '{self.shared}'; "
                'cd "$TMPDIR" && pwd -P && touch t && echo own-ok')
        done = fexec.run(line, cwd=self.checkout, env=env, timeout=30, log=self.dir / "log.txt",
                         mark="m-closed", profile=sb)
        self.assertNotIn("someone else", done["tail"])
        self.assertEqual(done["tail"].count("Operation not permitted"), 2, done)
        self.assertTrue(done["tail"].endswith(f"{os.path.realpath(self.own_tmp)}\nown-ok\n"),
                        done)


@requires_sandbox
class ShimCacheTest(Folder):
    """I-B: Apple's /usr/bin/git and /usr/bin/python3 are xcrun shims that
    read their cache in the account's own temporary folder. Under a profile
    that closes that folder (shared_temp) they print nothing on stderr when
    the cache stays readable (temp_caches), and the folder still cannot be
    listed. The test's own folder is inside that temporary folder."""

    def setUp(self):
        super().setUp()
        if len(fexec.shared_temp()) < 2:
            self.skipTest("the account's temporary folder is not closed here")
        self.home, self.tmp = made(self.dir / "home"), made(self.dir / "tmp")
        self.work = made(self.dir / "work")
        self.sb = self.dir / "shims.sb"
        self.sb.write_text(fexec.profile([self.work, self.home, self.tmp], [], closed_ports=[],
                                         closed=fexec.shared_temp(),
                                         caches=fexec.temp_caches()))

    def run_line(self, line):
        env = fexec.command_env(self.dir, tmp=self.tmp, home=self.home)
        return fexec.run(line, cwd=self.work, env=env, timeout=60,
                         log=self.dir / "log.txt", mark="m-shims", profile=self.sb)

    @NOT_GITHUBS_MAC
    def test_the_shims_print_nothing_on_stderr(self):
        for argv in (["/usr/bin/git", "--version"], ["/usr/bin/python3", "-c", "pass"]):
            with self.subTest(program=argv[0]):
                if not os.path.exists(argv[0]):
                    self.skipTest(f"{argv[0]} is not here")
                subprocess.run(argv, capture_output=True, timeout=60)  # the cache, unsandboxed
                line = " ".join(argv) + " 2>&1 >/dev/null"
                done = self.run_line(line)
                self.assertEqual((done["exit"], done["tail"]), (0, ""), done)

    def test_the_temporary_folder_still_cannot_be_listed(self):
        done = self.run_line(f"ls {fexec.shared_temp()[1]} >/dev/null")
        self.assertNotEqual(done["exit"], 0)
        self.assertIn("Operation not permitted", done["tail"])


@requires_unix("the Mac's sandbox")
class CacheProfileTest(Folder):
    def test_the_cache_rule_follows_the_closed_rules(self):
        shared = made(self.dir / "shared")
        lines = fexec.profile([made(self.dir / "w")], [], closed_ports=[], closed=[shared],
                              caches=[f"{shared}/xcrun_db", f"{shared}/xcrun_db"]).splitlines()
        at = lines.index(f'(deny file-read* (subpath "{shared}"))')
        self.assertTrue(lines[at + 1].startswith("(allow file-read-metadata "))
        self.assertEqual(lines[at + 2], "(allow file-read* (regex #\"^"
                         + str(shared).replace(".", "[.]").replace("+", "[+]")
                         + '/xcrun_db"))')

    def test_a_regex_never_holds_a_backslash(self):
        self.assertEqual(fexec.regex_prefix("/private/var/folders/a_b/c-1+d/T/x.y"),
                         "^/private/var/folders/a_b/c-1[+]d/T/x[.]y")
        for path in ("/a b/T", "/a\\b", '/a"b', "/a(b", "/a*b", "/a$b", "/a\nb", "/caf\u00e9"):
            with self.subTest(path=path):
                self.assertIsNone(fexec.regex_prefix(path))
                with self.assertRaises(ValueError):
                    fexec.profile([made(self.dir / "w")], [], closed_ports=[], caches=[path])

    def test_a_temporary_folder_a_regex_cannot_name_stays_open(self):
        with mock.patch.object(fexec.os, "confstr", return_value="/private/var/folders/a b/T"):
            self.assertEqual(fexec.shared_temp(), ["/private/tmp"])
            self.assertEqual(fexec.temp_caches(), [])
        with mock.patch.object(fexec.os, "confstr", side_effect=ValueError("unknown")):
            self.assertEqual(fexec.shared_temp(), ["/private/tmp"])
            self.assertEqual(fexec.temp_caches(), [])
        found = fexec.temp_caches()
        if len(fexec.shared_temp()) == 2:
            self.assertEqual(found, [fexec.shared_temp()[1] + "/xcrun_db"])

    def test_a_root_near_the_top_is_refused(self):
        # m7
        for root in ("/", "/private", "//", "/tmp/.."):
            with self.subTest(root=root):
                with self.assertRaises(ValueError):
                    fexec.profile([], [], closed_ports=[], confine=[root])
        self.assertFalse(fexec.short_root("/private/tmp"))


@requires_unix("the Mac's sandbox")
class ProgramOfTest(unittest.TestCase):
    def test_the_first_plain_word(self):
        for line, program in (("ruff check .", "ruff"), ("pytest -q && ruff", "pytest"),
                              ("'pre-commit' run", "pre-commit"), ("  make  # a note", "make"),
                              ("python3.12 -m x", "python3.12"), ("g++ -v", "g++")):
            with self.subTest(line=line):
                self.assertEqual(fexec.program_of(line), program)

    def test_lines_it_leaves_alone(self):
        for line in ('echo "open', "", "   ", "# only a note", "FOO=1 ruff", "./tool",
                     "/usr/bin/env ruff", "(cd x && ruff)", "{ ruff; }", "if ruff; then :; fi",
                     "cd sub && ruff", "! ruff", "exec ruff", "command ruff", "time ruff",
                     "test -e x", "[ -e x ]", ". ./env", "source env", "$TOOL run",
                     "`tool`", "<in ruff", "~/bin/x"):
            with self.subTest(line=line):
                self.assertIsNone(fexec.program_of(line))


@requires_unix("the Mac's sandbox")
class ClosedProgramsTest(Folder):
    """The preflight on a stand-in home made by the test (real files and
    links, nothing of the account's). It finds a program as the sandboxed
    shell does (measured, ShellWalkTest): it walks PATH and skips a match
    the profile closes; it stops at the first match it can see, which must
    run, and its interpreter with it; an interpreter given as `env NAME`
    stops at NAME's first match. Cases: a link into ~/.local/share/<tool>,
    a uv tool (its link, its venv's python, uv's own pythons), uv's python
    alone, a vendor folder under ~/Library/Application Support, a tool
    installed twice, and a first match whose interpreter is closed.

    Fix round 4: a link in a folder on the way is followed as the kernel
    follows it (each folder resolved before a relative target is joined),
    and a link met on the way must be readable where it sits (measured:
    reading a link needs file-read-metadata on the link itself). Layouts:
    poetry's installer (its venv in its config folder, with the /bin/sh
    trampoline venv writes for a path with a space), Nix's XDG profile,
    a dotfiles ~/dbin linking into a closed ~/.dots/bin, a PATH folder
    outside the home folder linking into it, a PATH folder linking out
    whose program links up a level (the false refusal of round 3), and a
    link in the home folder on the way to a target outside it."""

    def setUp(self):
        super().setUp()
        self.home = self.dir / "home"
        self.bin = self.home / ".local" / "bin"
        self.out = self.dir / "out"                # outside the home folder: always open
        self.tool(self.home / ".local" / "share" / "tool" / "bin" / "tool", self.bin / "tool")
        self.tool(self.home / "tools" / "bin" / "own")
        self.tool(self.home / ".ssh" / "bin" / "secret", self.bin / "secret")
        self.tool(self.home / "Documents" / "kit" / "bin" / "doc", self.bin / "doc")
        self.tool(self.home / ".cargo" / "bin" / "crab", self.bin / "crab")
        # uv: ~/.local/bin/ruff -> tools/ruff/bin/ruff, a script whose
        # interpreter is the venv's python, a link into uv's own pythons.
        uv = self.home / ".local" / "share" / "uv"
        self.binary(uv / "python" / "cpython-3.12" / "bin" / "python3.12")
        venv = uv / "tools" / "ruff" / "bin"
        venv.mkdir(parents=True)
        (venv / "python").symlink_to("../../../python/cpython-3.12/bin/python3.12")
        self.tool(venv / "ruff", self.bin / "ruff", interpreter=venv / "python")
        (self.bin / "python3.12").symlink_to(
            "../share/uv/python/cpython-3.12/bin/python3.12")
        (uv / "credentials").mkdir()
        (uv / "credentials" / "credentials.toml").write_text("password = 'x'\n")
        # A vendor's folder in ~/Library/Application Support.
        self.tool(self.home / "Library" / "Application Support" / "Vendor" / "bin" / "vendtool",
                  self.bin / "vendtool")
        # Installed twice: the first copy closed, the second outside the home.
        self.tool(self.home / ".local" / "share" / "x" / "dup", self.bin / "dup")
        self.tool(self.out / "dup")
        # A first match the shell can see whose interpreter is closed, and a
        # second copy it never reaches.
        self.tool(self.home / ".local" / "share" / "y" / "interp")
        self.tool(self.bin / "scr", interpreter=self.home / ".local" / "share" / "y" / "interp")
        self.tool(self.out / "scr")
        # `env NAME`: NAME's first match closed, a second outside.
        self.tool(self.home / ".local" / "share" / "z" / "pyx", self.bin / "pyx")
        self.tool(self.out / "pyx")
        self.write(self.bin / "envscr", "#!/usr/bin/env pyx\n")
        self.write(self.out / "envok", "#!/usr/bin/env own\n")
        # m-1: env's options. -u takes a name and -S splits; -P and -i change
        # the search and an unknown option cannot be read: none is refused.
        self.write(self.bin / "envu", "#!/usr/bin/env -u FOO pyx\n")
        self.write(self.bin / "envs", "#!/usr/bin/env -S pyx -u\n")
        self.write(self.bin / "envi", "#!/usr/bin/env -i A=1 pyx\n")
        self.write(self.bin / "envp", "#!/usr/bin/env -P /usr/bin pyx\n")
        self.write(self.bin / "envx", "#!/usr/bin/env --frobnicate pyx\n")
        # poetry's installer: ~/.local/bin/poetry -> the venv in its config
        # folder, whose script is distlib's /bin/sh trampoline (a path with
        # a space), and auth.toml beside the venv.
        self.poetry = self.home / "Library" / "Application Support" / "pypoetry"
        venv = self.poetry / "venv" / "bin"
        self.write(self.out / "python", "#!/bin/sh\necho poetry-ran\n")
        venv.mkdir(parents=True)
        (venv / "python").symlink_to(self.out / "python")
        self.write(venv / "poetry", f"#!/bin/sh\n'''exec' \"{venv}/python\" \"$0\" \"$@\"\n"
                                    "' '''\nprint('poetry-ran')\n")
        (self.bin / "poetry").symlink_to(os.path.relpath(venv / "poetry", self.bin))
        (self.poetry / "auth.toml").write_text('password = "POETRY-SECRET"\n')
        # A program right in its vendor's config folder: no narrower folder.
        self.tool(self.home / ".config" / "kitx" / "kitx", self.bin / "kitx")
        self.repo = self.home / "code" / "app"
        self.tool(self.repo / "bin" / "inrepo", self.bin / "inrepo")
        self.tool(self.repo / "bin" / "repotool")
        self.path = (f"{self.bin}:{self.home / 'tools' / 'bin'}:{self.repo / 'bin'}:"
                     f"{self.out}:/usr/bin:/bin")

    @staticmethod
    def write(where, text):
        where.parent.mkdir(parents=True, exist_ok=True)
        where.write_text(text)
        where.chmod(0o755)

    @classmethod
    def tool(cls, where, link=None, interpreter="/bin/sh"):
        cls.write(where, f"#!{interpreter}\necho ran\n")
        if link is not None:
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(os.path.relpath(where, link.parent))

    @classmethod
    def binary(cls, where):
        cls.write(where, "\x7fnot a script\n")

    def keep(self):
        return [str(self.repo), str(self.dir / "work"), str(self.dir / "tmp")]

    def found(self, lines, read=(), hide=None, path=None):
        hide = fexec.hidden(self.home, [str(self.repo)]) if hide is None else hide
        path = self.path if path is None else path
        return fexec.closed_programs(
            lines, home=self.home, path=path, hide=hide, keep_out=self.keep(),
            home_open=fexec.open_list(self.home, path, read, keep_out=self.keep()))

    def nix(self):
        """Nix with use-xdg-base-directories: PATH holds
        ~/.local/state/nix/profile/bin, and profile -> profiles/profile ->
        profile-5-link -> a store outside the home folder. Its PATH."""
        store = self.dir / "nixstore" / "abc-user-environment"
        self.tool(store / "bin" / "nixtool")
        state = self.home / ".local" / "state" / "nix"
        (state / "profiles").mkdir(parents=True)
        (state / "profiles" / "profile-5-link").symlink_to(store)
        (state / "profiles" / "profile").symlink_to("profile-5-link")
        (state / "profile").symlink_to("profiles/profile")
        return f"{state}/profile/bin:{self.path}"

    def dots(self):
        """~/dbin -> .dots/bin (closed), holding a link out and a script,
        and a PATH folder outside the home folder linking to the same."""
        kit = self.home / ".dots" / "bin"
        self.tool(self.out / "realol")
        kit.mkdir(parents=True)
        (kit / "ol").symlink_to(self.out / "realol")
        self.tool(kit / "olscript")
        (self.home / "dbin").symlink_to(".dots/bin")
        (self.dir / "obin").symlink_to(kit)

    def lbin(self):
        """~/lbin -> <d>/opt/bin, whose lexq -> ../lib/lexq: the kernel
        resolves the folder first, so .. is <d>/opt, never the home."""
        opt = self.dir / "opt"
        self.tool(opt / "lib" / "lexq")
        (opt / "bin").mkdir(parents=True)
        (opt / "bin" / "lexq").symlink_to("../lib/lexq")
        (self.home / "lbin").symlink_to(opt / "bin")
        return f"{self.home}/lbin:{self.path}"

    def one(self, program, match, *folders):
        return {"program": program, "match": match, "folders": list(folders)}

    def test_a_link_into_a_closed_folder_names_the_folder_to_add(self):
        self.assertEqual(self.found(["tool check ."]),
                         [self.one("tool", "~/.local/bin/tool", "~/.local/share/tool")])
        self.assertEqual(self.found(["tool check ."], read=["~/.local/share/tool"]), [])

    def test_a_uv_tool_names_uvs_tools_and_pythons_never_uv_whole(self):
        # I-1: uv keeps its credentials in ~/.local/share/uv/credentials.
        self.assertIn(".local/share/uv/credentials", fexec.HIDDEN)
        self.assertEqual(self.found(["ruff check ."]),
                         [self.one("ruff", "~/.local/bin/ruff", "~/.local/share/uv/tools",
                                   "~/.local/share/uv/python")])
        # With the tools opened the script is seen, and its interpreter is
        # what is still closed.
        self.assertEqual(self.found(["ruff"], read=["~/.local/share/uv/tools"]),
                         [self.one("ruff", "~/.local/bin/ruff", "~/.local/share/uv/python")])
        self.assertEqual(self.found(["ruff"], read=["~/.local/share/uv/tools",
                                                    "~/.local/share/uv/python"]), [])

    def test_uvs_python_alone(self):
        self.assertEqual(self.found(["python3.12 -m pytest"]),
                         [self.one("python3.12", "~/.local/bin/python3.12",
                                   "~/.local/share/uv/python")])

    def test_a_vendor_folder_in_application_support_never_the_whole_folder(self):
        # I-A: the vendor's folder there is its config folder too; the folder
        # one level below it, on the way to the target, is named.
        self.assertEqual(self.found(["vendtool"]),
                         [self.one("vendtool", "~/.local/bin/vendtool",
                                   "~/Library/Application Support/Vendor/bin")])

    def test_poetrys_venv_is_named_never_its_config_folder(self):
        # I-A, the reviewer's p5b: ~/Library/Application Support/pypoetry
        # holds auth.toml; its venv is what runs poetry.
        for where in ("Library/Application Support/pypoetry/auth.toml",
                      "Library/Preferences/pypoetry/auth.toml", ".config/pypoetry/auth.toml"):
            self.assertIn(where, fexec.HIDDEN)
        self.assertEqual(self.found(["poetry install"]),
                         [self.one("poetry", "~/.local/bin/poetry",
                                   "~/Library/Application Support/pypoetry/venv")])
        self.assertEqual(self.found(["poetry"],
                                    read=["~/Library/Application Support/pypoetry/venv"]), [])

    def test_a_program_right_in_its_vendors_folder_names_it_whole_and_says_so(self):
        found = self.found(["kitx"])
        self.assertEqual(found, [self.one("kitx", "~/.local/bin/kitx", "~/.config/kitx")])
        self.assertEqual(fexec.closed_program_text(found),
                         'kitx on PATH (~/.local/bin/kitx) is in a folder the sandbox closes: '
                         'add "~/.config/kitx" to workspace.read; that opens "~/.config/kitx" '
                         'whole, with the tool\'s settings: check it holds no credentials '
                         'before adding it')
        # A folder below the vendor's carries no such warning.
        self.assertNotIn("whole", fexec.closed_program_text(self.found(["vendtool"])))

    def test_nixs_xdg_profile_names_its_state_folder(self):
        # I-B, the reviewer's p6: a PATH folder that is a link chain through
        # a closed folder. Opened as written, the shell cannot run it (127).
        path = self.nix()
        self.assertEqual(self.found(["nixtool"], path=path),
                         [self.one("nixtool", "~/.local/state/nix/profile/bin/nixtool",
                                   "~/.local/state/nix")])
        self.assertEqual(self.found(["nixtool"], path=path, read=["~/.local/state/nix"]), [])

    def test_a_dotfiles_folder_link_is_followed(self):
        # I-B, the reviewer's p3: ~/dbin is opened as written; its target is
        # closed, so neither the link out nor the script in it runs.
        self.dots()
        path = f"{self.home}/dbin:{self.path}"
        self.assertEqual(self.found(["ol", "olscript"], path=path),
                         [self.one("ol", "~/dbin/ol", "~/.dots"),
                          self.one("olscript", "~/dbin/olscript", "~/.dots")])
        self.assertEqual(self.found(["ol", "olscript"], path=path, read=["~/.dots"]), [])

    def test_a_path_folder_outside_the_home_linking_into_a_closed_one(self):
        # I-B, the reviewer's ol2.
        self.dots()
        path = f"{self.dir}/obin:{self.path}"
        self.assertEqual(self.found(["ol"], path=path),
                         [self.one("ol", f"{self.dir}/obin/ol", "~/.dots")])
        self.assertEqual(self.found(["ol"], path=path, read=["~/.dots"]), [])

    def test_a_relative_link_is_joined_to_its_resolved_folder(self):
        # I-B, the reviewer's p4: round 3 refused this, naming ~/lib (a folder
        # that does not exist); the shell runs it.
        self.assertEqual(self.found(["lexq"], path=self.lbin()), [])

    def test_a_link_in_the_home_folder_on_the_way_is_named(self):
        # ~/.local/bin/pt -> ~/kitlink/pt, ~/kitlink -> a folder outside: the
        # link ~/kitlink sits in the closed home folder (measured: 127, and
        # 0 once it is readable). It is named itself: no folder above it can be.
        self.tool(self.out / "kit" / "pt")
        (self.home / "kitlink").symlink_to(self.out / "kit")
        (self.bin / "pt").symlink_to(self.home / "kitlink" / "pt")
        self.assertEqual(self.found(["pt"]), [self.one("pt", "~/.local/bin/pt", "~/kitlink")])
        self.assertEqual(self.found(["pt"], read=["~/kitlink"]), [])

    def test_a_path_folder_linking_into_a_data_root_opens_nothing_through_it(self):
        # I-B (b): open_list takes a PATH folder as written (the link), and
        # Seatbelt does not resolve it; the folder named comes from the
        # resolved path, by the too-wide and config-root rules.
        (self.home / "las").symlink_to("Library/Application Support")
        path = f"{self.home}/las/Vendor/bin:{self.path}"
        self.assertEqual(fexec.open_list(self.home, path),
                         sorted(fexec.open_list(self.home, self.path) + [str(self.home / "las")]))
        self.assertEqual(self.found(["vendtool"], path=path),
                         [self.one("vendtool", "~/las/Vendor/bin/vendtool",
                                   "~/Library/Application Support/Vendor/bin")])

    def test_a_folder_above_a_hidden_paths_real_path_is_never_named(self):
        # ~/.ssh -> .dots/ssh: the profile hides the real path, so ~/.dots
        # is above a hidden path, and the folder below it is named.
        (self.home / ".dots" / "ssh").mkdir(parents=True)
        shutil.rmtree(self.home / ".ssh")
        (self.home / ".ssh").symlink_to(".dots/ssh")
        self.tool(self.home / ".dots" / "bin" / "dtool", self.bin / "dtool")
        self.assertEqual(self.found(["dtool"]),
                         [self.one("dtool", "~/.local/bin/dtool", "~/.dots/bin")])

    def test_every_folder_named_exists(self):
        # I-B (c): computed from the resolved path.
        nix = self.nix()
        self.lbin()
        self.dots()
        path = f"{self.dir}/obin:{self.home}/dbin:{self.home}/lbin:{nix}"
        lines = ["tool", "ruff", "python3.12", "vendtool", "doc", "crab", "scr", "envscr",
                 "poetry", "kitx", "ol", "olscript", "lexq", "nixtool"]
        found = self.found(lines, path=path)
        self.assertTrue(found)
        for entry in found:
            for folder in entry["folders"]:
                self.assertTrue(os.path.exists(os.path.join(self.home, folder[2:])), entry)

    def test_a_standard_folder_and_a_child_above_a_hidden_path_are_never_named(self):
        self.assertEqual(self.found(["doc", "crab"]),
                         [self.one("doc", "~/.local/bin/doc", "~/Documents/kit"),
                          self.one("crab", "~/.local/bin/crab", "~/.cargo/bin")])

    def test_a_target_in_a_hidden_path_has_no_folder(self):
        self.assertEqual(self.found(["secret"]), [self.one("secret", "~/.local/bin/secret")])
        text = fexec.closed_program_text(self.found(["secret"]))
        self.assertTrue(text.startswith("secret on PATH (~/.local/bin/secret) is in a folder "
                                        "no command may read"), text)

    def test_a_tool_installed_twice_whose_first_copy_is_closed_passes(self):
        # I-2: the sandboxed shell skips the closed copy and runs the next.
        self.assertEqual(self.found(["dup --version"]), [])

    def test_a_first_match_with_a_closed_interpreter_is_refused(self):
        # The shell stops at the first match it can see, whatever comes later.
        self.assertEqual(self.found(["scr"]),
                         [self.one("scr", "~/.local/bin/scr", "~/.local/share/y")])

    def test_an_env_interpreter_stops_at_its_names_first_match(self):
        # env's own search does not skip a closed match (measured: 126).
        self.assertEqual(self.found(["envscr"]),
                         [self.one("envscr", "~/.local/bin/envscr", "~/.local/share/z")])
        self.assertEqual(self.found(["envok"]), [])

    def test_envs_options_are_read_or_left_alone(self):
        # m-1: -u's argument is not the program, and -S is read through; -P
        # and -i change where env looks, and an option not known cannot be
        # read: those cannot be told, and are never refused (a false pass
        # costs an attempt; a false refusal stops a project that works).
        for name in ("envu", "envs"):
            with self.subTest(name=name):
                self.assertEqual(self.found([name]),
                                 [self.one(name, f"~/.local/bin/{name}", "~/.local/share/z")])
        self.assertEqual(self.found(["envp", "envi", "envx"]), [])

    def test_no_suggestion_is_ever_too_wide(self):
        # A property over targets in every standard folder and data root,
        # at several depths: what is named is never one of the too-wide
        # folders, a standard folder, or the home folder.
        wide = {fexec._folded(f"~/{x}") for x in fexec.TOO_WIDE} | {
            fexec._folded(f"~/{x}") for x in fexec.STANDARD_FOLDERS} | {"~"}
        tops = list(fexec.TOO_WIDE) + list(fexec.STANDARD_FOLDERS) + [".local/share/uv"]
        for n, top in enumerate(tops):
            for depth in range(1, 4):
                name = f"w{n}d{depth}"
                rel = Path(top, *[f"p{i}" for i in range(depth)], name)
                self.tool(self.home / rel, self.bin / name)
                with self.subTest(target=str(rel)):
                    found = self.found([name])
                    for entry in found:
                        for folder in entry["folders"]:
                            self.assertNotIn(fexec._folded(folder), wide, entry)
                            self.assertIsNone(fexec.read_problem(folder, self.home), entry)

    def test_what_passes(self):
        # A program outside the home folder, one in an opened tool folder,
        # one that is not found, one in the repository (never resolved),
        # a link into it, and lines the preflight cannot read.
        self.assertEqual(self.found(["ls -la", "own", "no-such-program-here", "repotool",
                                     "inrepo", 'tool "open', "FOO=1 tool", "cd x && tool",
                                     "./tool"]), [])

    def test_each_program_once_in_the_order_of_the_lines(self):
        self.assertEqual([x["program"] for x in self.found(["crab", "tool", "crab -v", "doc"])],
                         ["crab", "tool", "doc"])

    def test_names_are_compared_as_the_volume_compares_them(self):
        # The open list written in another case still opens the target.
        upper = str(self.home / ".LOCAL" / "share" / "tool")
        found = fexec.closed_programs(["tool"], home=self.home, path=self.path,
                                      home_open=[str(self.bin), upper], hide=[])
        self.assertEqual(found, [])

    def test_the_text_names_the_match_and_the_folders_and_no_account(self):
        text = fexec.closed_program_text(self.found(["tool"]))
        self.assertEqual(text, 'tool on PATH (~/.local/bin/tool) is in a folder the sandbox '
                               'closes: add "~/.local/share/tool" to workspace.read')
        self.assertNotIn(str(self.dir), text)
        text = fexec.closed_program_text(self.found(["ruff"]))
        self.assertEqual(text, 'ruff on PATH (~/.local/bin/ruff) is in a folder the sandbox '
                               'closes: add "~/.local/share/uv/tools" and '
                               '"~/.local/share/uv/python" to workspace.read')

    def test_the_preflight_reads_only_an_interpreter_line(self):
        # Metadata, and at most 256 bytes of each file on an interpreter
        # chain: the exact files, never a hidden one, never a listing or a
        # process (m-2). The hook cannot be removed: it does nothing once
        # `active` is emptied.
        seen, active, reads = [], [True], []

        def audit(event, args):
            if not active:
                return
            if event in ("subprocess.Popen", "os.posix_spawn", "os.exec", "os.listdir",
                         "os.scandir", "os.system", "os.fork"):
                seen.append((event, args))

        class Head:
            def __init__(self, path, mode):
                reads.append((os.fspath(path), mode))
                self.f = open(path, mode)

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.f.close()

            def read(self, n=-1):
                if not 0 < n <= 256:
                    raise AssertionError(f"a read of {n} bytes")
                return self.f.read(n)

        sys.addaudithook(audit)
        try:
            with mock.patch.object(fexec, "open", Head, create=True):
                self.found(["ruff", "secret", "scr", "envscr", "dup", "tool", "vendtool",
                            "poetry", "envu", "envp"])
        finally:
            active.clear()
        self.assertEqual(seen, [])
        self.assertTrue(all(mode == "rb" for _p, mode in reads), reads)
        home, uv = self.home, self.home / ".local" / "share" / "uv"
        self.assertEqual(sorted({p for p, _m in reads}), sorted({
            str(uv / "tools" / "ruff" / "bin" / "ruff"),
            str(uv / "python" / "cpython-3.12" / "bin" / "python3.12"),
            str(self.bin / "scr"), str(home / ".local" / "share" / "y" / "interp"),
            str(self.bin / "envscr"), str(home / ".local" / "share" / "z" / "pyx"),
            str(self.out / "dup"), str(home / ".local" / "share" / "tool" / "bin" / "tool"),
            str(home / "Library" / "Application Support" / "Vendor" / "bin" / "vendtool"),
            str(self.poetry / "venv" / "bin" / "poetry"),
            str(self.bin / "envu"), str(self.bin / "envp"), "/bin/sh"}))

    @requires_sandbox
    def test_the_folders_named_are_the_ones_that_let_it_run(self):
        work, tmp, home = made(self.dir / "w"), made(self.dir / "t"), made(self.dir / "h")
        env = dict(fexec.command_env(work, tmp=tmp, home=home), PATH=self.path)
        venv = "~/Library/Application Support/pypoetry/venv"
        auth = f'cat "{self.poetry}/auth.toml"'
        for line, read, code, says in (
                ("tool", (), 127, "command not found"),
                ("tool", ("~/.local/share/tool",), 0, "ran\n"),
                ("vendtool", ("~/Library/Application Support/Vendor/bin",), 0, "ran\n"),
                # I-A: the folder named runs poetry, and its auth.toml stays
                # closed; even poetry's whole folder (which workspace.read
                # refuses) would not open the file, which is hidden.
                ("poetry", (), 127, "command not found"),
                ("poetry", (venv,), 0, "poetry-ran\n"),
                (auth, (venv,), 1, "Operation not permitted"),
                (auth, ("~/Library/Application Support/pypoetry",), 1,
                 "Operation not permitted")):
            with self.subTest(line=line, read=read):
                sb = self.dir / "tool.sb"
                sb.write_text(fexec.profile(
                    [work, tmp, home], fexec.hidden(self.home), closed_ports=[],
                    home=self.home, home_open=fexec.open_list(self.home, self.path, read)))
                done = fexec.run(line, cwd=work, env=env, timeout=30,
                                 log=self.dir / "log.txt", mark="m-tool", profile=sb)
                self.assertEqual(done["exit"], code, done)
                if code == 0:
                    self.assertEqual(done["tail"], says)
                else:
                    self.assertIn(says, done["tail"])
                self.assertNotIn("POETRY-SECRET", done["tail"])


@requires_sandbox
class ShellWalkTest(Folder):
    """What /bin/sh does under the profile when PATH has more than one
    match (measured on 2026-12-22), which the preflight follows: a first
    match the profile closes is skipped and the next one runs; a first
    match it can see but whose interpreter is closed is the one it runs
    (and fails); env's own search stops at a closed first match (126).
    And a link on the way (fix round 4): one sitting in a closed folder
    cannot be read, so the match cannot be found (127); a relative target
    is joined to the link's resolved folder. The layouts check the
    preflight agrees."""

    def run_in_profile(self, line):
        c = ClosedProgramsTest
        home, out = self.dir / "home", self.dir / "out"
        lb = home / ".local" / "bin"
        c.tool(home / ".local" / "share" / "x" / "dup", lb / "dup")
        c.write(out / "dup", "#!/bin/sh\necho other-dup\n")
        c.tool(home / ".local" / "share" / "y" / "interp")
        c.write(lb / "scr", f"#!{home}/.local/share/y/interp\necho script-body-ran-by-sh\n")
        c.write(out / "scr", "#!/bin/sh\necho other-scr\n")
        c.tool(home / ".local" / "share" / "z" / "pyx", lb / "pyx")
        c.write(out / "pyx", "#!/bin/sh\necho other-pyx\n")
        c.write(lb / "envscr", "#!/usr/bin/env pyx\n")
        path = f"{lb}:{out}:/usr/bin:/bin"
        work, tmp, own = made(self.dir / "w"), made(self.dir / "t"), made(self.dir / "h")
        sb = self.dir / "walk.sb"
        sb.write_text(fexec.profile([work, tmp, own], fexec.hidden(home), closed_ports=[],
                                    home=home, home_open=fexec.open_list(home, path)))
        env = dict(fexec.command_env(work, tmp=tmp, home=own), PATH=path)
        return fexec.run(line, cwd=work, env=env, timeout=30, log=self.dir / "log.txt",
                         mark="m-walk", profile=sb)

    def test_a_closed_first_match_is_skipped(self):
        done = self.run_in_profile("dup")
        self.assertEqual((done["exit"], done["tail"]), (0, "other-dup\n"))

    def test_a_first_match_with_a_closed_interpreter_is_the_one_run(self):
        done = self.run_in_profile("scr")
        self.assertNotIn("other-scr", done["tail"])
        self.assertIn("script-body-ran-by-sh", done["tail"])  # sh read it as its own script

    def test_envs_search_stops_at_a_closed_first_match(self):
        done = self.run_in_profile("envscr")
        self.assertEqual(done["exit"], 126, done)
        self.assertNotIn("other-pyx", done["tail"])

    def walk(self, path, home, line, read=()):
        """(exit, tail) of `line` under the profile open_list builds for
        `path` and `read`, and what the preflight says of it there."""
        home_open = fexec.open_list(home, path, read)
        work, tmp, own = made(self.dir / "w"), made(self.dir / "t"), made(self.dir / "h")
        sb = self.dir / "layout.sb"
        sb.write_text(fexec.profile([work, tmp, own], fexec.hidden(home), closed_ports=[],
                                    home=home, home_open=home_open))
        env = dict(fexec.command_env(work, tmp=tmp, home=own), PATH=path)
        done = fexec.run(line, cwd=work, env=env, timeout=30, log=self.dir / "log.txt",
                         mark="m-walk", profile=sb)
        found = fexec.closed_programs([line], home=home, path=path, home_open=home_open,
                                      hide=fexec.hidden(home))
        return (done["exit"], done["tail"]), found

    def test_nixs_xdg_profile_runs_only_with_its_state_folder(self):
        # I-B, the reviewer's p6: profile -> profiles/profile ->
        # profile-5-link -> a store outside the home folder. The links in
        # profiles/ sit in a closed folder: 127, and the preflight says so.
        c = ClosedProgramsTest
        home, store = self.dir / "home", self.dir / "nixstore" / "abc-user-environment"
        c.write(store / "bin" / "nixtool", "#!/bin/sh\necho nix-ran\n")
        state = home / ".local" / "state" / "nix"
        (state / "profiles").mkdir(parents=True)
        (state / "profiles" / "profile-5-link").symlink_to(store)
        (state / "profiles" / "profile").symlink_to("profile-5-link")
        (state / "profile").symlink_to("profiles/profile")
        path = f"{state}/profile/bin:/usr/bin:/bin"
        (code, tail), found = self.walk(path, home, "nixtool")
        self.assertEqual(code, 127, tail)
        self.assertEqual([x["folders"] for x in found], [["~/.local/state/nix"]])
        (code, tail), found = self.walk(path, home, "nixtool", ["~/.local/state/nix"])
        self.assertEqual(((code, tail), found), ((0, "nix-ran\n"), []))

    def test_a_relative_link_through_a_linked_folder_runs(self):
        # I-B, the reviewer's p4: ~/lbin -> <d>/opt/bin, lexq -> ../lib/lexq.
        # The kernel joins .. to the resolved folder: it runs, and the
        # preflight passes it.
        c = ClosedProgramsTest
        home, opt = made(self.dir / "home"), self.dir / "opt"
        c.write(opt / "lib" / "lexq", "#!/bin/sh\necho lexq-ran\n")
        (opt / "bin").mkdir(parents=True)
        (opt / "bin" / "lexq").symlink_to("../lib/lexq")
        (home / "lbin").symlink_to(opt / "bin")
        (code, tail), found = self.walk(f"{home}/lbin:/usr/bin:/bin", home, "lexq")
        self.assertEqual(((code, tail), found), ((0, "lexq-ran\n"), []))


class FakeProcs:
    """Stands in for factory_exec._Procs: a table the test writes."""

    def __init__(self, table, uid=None):
        self.table = table              # pid -> {"uid", "ppid", "start", "env", "cwd", "sb"}
        self.uid = os.getuid() if uid is None else uid
        self.killed = []

    def pids(self, uid):
        if self.table is None:
            raise OSError(1, "Operation not permitted")
        return list(self.table)

    def info(self, pid):
        row = (self.table or {}).get(pid)
        if row is None:
            return None
        return (row.get("uid", self.uid), row.get("ppid", 1), row.get("start", (1, 0)),
                row.get("ended", False))

    def environment(self, pid):
        row = (self.table or {}).get(pid)
        return None if row is None else [x.encode() for x in row.get("env", [])]

    def cwd(self, pid):
        return (self.table or {}).get(pid, {}).get("cwd")

    def sandboxed(self, pid):
        return (self.table or {}).get(pid, {}).get("sb", False)


@requires_unix("a process found by its environment")
class EndLeftBehindUnitTest(unittest.TestCase):
    """The rules, with no process signalled: os.kill is replaced. The roots
    are /t/w (a stand-in work root) and /u/w (a stand-in temporary root)."""
    ROOTS = ["/t/w", "/u/w"]

    def end(self, procs, marks=("HOME=/t/w/h",), folders=(), on_kill=None, roots=None):
        killed = []

        def kill(pid, sig):
            killed.append((pid, sig))
            if on_kill is not None:
                on_kill(pid, sig)
            else:
                procs.table.pop(pid, None)      # gone at once

        with mock.patch.object(fexec.os, "kill", kill):
            done = fexec.end_left_behind(list(marks), list(folders),
                                         self.ROOTS if roots is None else roots, procs=procs)
        return done, killed

    def test_only_an_exact_entry_matches(self):
        procs = FakeProcs({101: {"env": ["HOME=/t/w/h"]}, 102: {"env": ["HOME=/t/w/h2"]},
                           103: {"env": ["HOME=/t/w/h/x"]}, 104: {"env": ["XHOME=/t/w/h"]},
                           105: {"env": ["TMPDIR=/t/w/h"]}})
        done, killed = self.end(procs)
        self.assertEqual(done, {"ended": 1, "problem": None})
        self.assertEqual(killed, [(101, signal.SIGTERM)])

    def test_a_run_mark_matches_its_exact_run(self):
        run = "20261221T100000Z-build-BL-001.0123456789abcdef"
        procs = FakeProcs({111: {"env": [f"{fexec.RUN_MARK}={run}"]},
                           112: {"env": [f"{fexec.RUN_MARK}={run[:-1]}0"]},
                           113: {"env": [f"{fexec.RUN_MARK}={run.split('.')[0]}"]}})
        done, killed = self.end(procs, marks=[f"{fexec.RUN_MARK}={run}"])
        self.assertEqual(killed, [(111, signal.SIGTERM)])

    def test_never_another_users_process_this_one_or_its_parents(self):
        me, parent = os.getpid(), os.getppid()
        procs = FakeProcs({201: {"env": ["HOME=/t/w/h"], "uid": os.getuid() + 1},
                           me: {"env": ["HOME=/t/w/h"], "ppid": parent},
                           parent: {"env": ["HOME=/t/w/h"], "ppid": 1}})
        done, killed = self.end(procs)
        self.assertEqual((done["ended"], killed), (0, []))

    def test_a_pid_used_again_is_never_signalled(self):
        procs = FakeProcs({301: {"env": ["HOME=/t/w/h"], "start": (5, 0)}})
        real_info = procs.info
        asked = []

        def info(pid):                  # after the scan, another process has the pid
            row = real_info(pid)
            if pid == 301:
                asked.append(pid)
                if len(asked) > 1:
                    return row[:2] + ((6, 0),) + row[3:]
            return row

        procs.info = info
        done, killed = self.end(procs)
        self.assertEqual((done["ended"], killed), (0, []))

    def test_sigkill_after_the_grace_for_one_that_stays(self):
        procs = FakeProcs({401: {"env": ["TMPDIR=/u/w/t"]}})
        sent = []

        def on_kill(pid, sig):
            sent.append(sig)
            if sig == signal.SIGKILL:
                procs.table.pop(pid)

        with mock.patch.object(fexec, "LEFT_GRACE_SECONDS", 0.2):
            done, _ = self.end(procs, marks=["TMPDIR=/u/w/t"], on_kill=on_kill)
        self.assertEqual(sent, [signal.SIGTERM, signal.SIGKILL])
        self.assertEqual(done, {"ended": 1, "problem": None})

    def test_bounded_in_time_and_said(self):
        procs = FakeProcs({501: {"env": ["HOME=/t/w/h"]}})
        with mock.patch.object(fexec, "LEFT_GRACE_SECONDS", 0.1), \
                mock.patch.object(fexec, "LEFT_SECONDS", 0.4):
            started = time.monotonic()
            done, killed = self.end(procs, on_kill=lambda pid, sig: None)
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(done["ended"], 1)
        self.assertIn("still running", done["problem"])

    def test_a_hidden_environment_falls_back_to_a_sandboxed_working_folder(self):
        procs = FakeProcs({601: {"env": [], "cwd": "/t/w/pass/checkout/src", "sb": True},
                           602: {"env": [], "cwd": "/t/w/pass/checkout", "sb": False},
                           603: {"env": [], "cwd": "/t/w/passed", "sb": True},
                           604: {"env": ["PATH=/bin"], "cwd": "/t/w/pass", "sb": True}})
        done, killed = self.end(procs, folders=["/t/w/pass"])
        self.assertEqual(killed, [(601, signal.SIGTERM)])

    def test_the_folder_rule_takes_an_orphan_and_its_tree_only(self):
        sandboxed = {"env": [], "cwd": "/t/w/pass/checkout", "sb": True}
        procs = FakeProcs({
            701: dict(sandboxed, ppid=1),                   # an orphan: matches
            702: dict(sandboxed, ppid=701),                 # a matching orphan's child
            703: dict(sandboxed, ppid=702),                 # and its grandchild
            710: {"env": ["HOME=/t/w/pass/home"], "ppid": 1},  # matched by its mark
            711: dict(sandboxed, ppid=710),                 # whose child matches
            720: {"env": ["TERM=x"], "ppid": 1},            # an operator's session, alive
            721: dict(sandboxed, ppid=720),                 # its sandboxed shell in the folder
            722: dict(sandboxed, ppid=721),                 # and that shell's child
            730: dict(sandboxed, ppid=731),                 # a parent outside the folders
            731: {"env": [], "cwd": "/elsewhere", "sb": True, "ppid": 1}})
        done, killed = self.end(procs, marks=["HOME=/t/w/pass/home"], folders=["/t/w/pass"])
        self.assertEqual(sorted(pid for pid, _sig in killed), [701, 702, 703, 710, 711])
        self.assertEqual(done, {"ended": 5, "problem": None})

    def test_arguments_outside_the_roots_end_nothing_and_read_nothing(self):
        refused = [
            ([], ["/"]), ([], [""]), ([], ["/h/someone"]), ([], ["/t/w"]), ([], ["/u/w/"]),
            ([], ["/elsewhere/pass"]), ([], ["/t/w/../etc"]), ([], ["relative/pass"]),
            (["HOME=/"], []), (["HOME="], []), (["HOME=/t/w"], []), (["TMPDIR=/tmp/x"], []),
            (["HOME=relative"], []), (["HOME=/t/w/../x"], []), (["PATH=/t/w/x"], []),
            (["HOME"], []), ([""], []), ([f"{fexec.RUN_MARK}=x"], []),
            ([f"{fexec.RUN_MARK}="], []), ([f"{fexec.RUN_MARK}=20261221T100000Z"], []),
            ([f"{fexec.RUN_MARK}=20261221T100000Z-build BL-001"], []),
            # m6: a run id alone, or with a random part of another shape.
            ([f"{fexec.RUN_MARK}=20261221T100000Z-build-BL-001"], []),
            ([f"{fexec.RUN_MARK}=20261221T100000Z-build-BL-001.0123456789ABCDEF"], []),
            ([f"{fexec.RUN_MARK}=20261221T100000Z-build-BL-001.0123456789abcde"], []),
            (["HOME=/t/w/h"], ["/"]),                     # one bad argument refuses all
        ]
        for marks, folders in refused:
            with self.subTest(marks=marks, folders=folders):
                with mock.patch.object(fexec, "_Procs", side_effect=AssertionError("read")):
                    done, killed = self.end(None, marks=marks, folders=folders)
                self.assertEqual((done["ended"], killed), (0, []))
                self.assertTrue(done["problem"].startswith(
                    "processes left behind were not looked for ("), done)
                self.assertNotIn("someone", done["problem"])
        # m7: a root too near the top of the disk refuses the call.
        for roots in ([], ["relative"], ["/t/w", "x"], ["/"], ["/t"], ["/t/w", "/private"],
                      ["//"]):
            with self.subTest(roots=roots):
                with mock.patch.object(fexec, "_Procs", side_effect=AssertionError("read")):
                    done, killed = self.end(None, roots=roots)
                self.assertIn("not looked for", done["problem"])

    def test_a_failure_is_said_never_raised(self):
        done, killed = self.end(FakeProcs(None))
        self.assertEqual(done["ended"], 0)
        self.assertIn("could not be read", done["problem"])
        procs = FakeProcs({801: {"env": ["HOME=/t/w/h"]}})

        def refused(pid, sig):
            raise PermissionError(1, "Operation not permitted")

        done, killed = self.end(procs, on_kill=refused)
        self.assertEqual(done, {"ended": 0, "problem": "a process left behind could not be "
                                                      "signalled"})
        with mock.patch.object(fexec, "_Procs", side_effect=RuntimeError("no libproc")):
            done = fexec.end_left_behind(["HOME=/t/w/h"], [], ["/t/w"])
        self.assertEqual(done["ended"], 0)
        self.assertIn("RuntimeError", done["problem"])

    def test_nothing_to_look_for_reads_nothing(self):
        self.assertEqual(fexec.end_left_behind([], [], [], procs=FakeProcs(None)),
                         {"ended": 0, "problem": None})

    def test_the_run_mark_is_the_runners(self):
        import factory_runner
        self.assertEqual(fexec.RUN_MARK, factory_runner.RUN_ENV)


def alive(pid) -> bool:
    """Whether `pid` is a process that has not ended (a zombie has)."""
    known = fexec._Procs().info(pid)
    return known is not None and not known[3]


@requires_unix("a process found by its environment")
class EndLeftBehindTest(Folder):
    """Real processes, every one started by the test, each carrying a mark
    under the test's own temporary folder and ending itself after a short
    time; the cleanup ends them as well, by the same mark."""

    def setUp(self):
        super().setUp()
        self.mark = f"HOME={self.dir / 'h'}"
        self.roots = [str(self.dir)]
        self.addCleanup(fexec.end_left_behind, [self.mark, f"HOME={self.dir / 'h2'}",
                                                f"HOME={self.dir / 'h' / 'x'}"],
                        [self.dir / "pass"], self.roots)

    def start(self, home, session=True, seconds=20, **kw):
        ready = self.dir / f"ready-{uuid.uuid4().hex}"
        proc = subprocess.Popen([sys.executable, "-c", SLEEPER, str(seconds), str(ready)],
                                env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
                                stdin=subprocess.DEVNULL, start_new_session=session, **kw)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        self.wait_ready(ready)
        return proc

    def wait_ready(self, ready):
        """Until the process has made `ready`: it runs, past any exec."""
        until = time.time() + 10
        while time.time() < until and not ready.exists():
            time.sleep(0.02)
        self.assertTrue(ready.exists())

    @requires_ps
    def test_a_child_in_a_session_of_its_own_is_ended_and_reaped(self):
        # A launcher that starts the child in a new session and exits: the
        # child is left to launchd, as a command's would be.
        launcher = subprocess.run(
            [sys.executable, "-c",
             "import subprocess, sys\n"
             "p = subprocess.Popen([sys.executable, '-c', sys.argv[1], '20', sys.argv[2]], "
             "start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, "
             "stderr=subprocess.DEVNULL)\n"
             "print(p.pid)\n", SLEEPER, str(self.dir / "ready")],
            env={"HOME": str(self.dir / "h"), "PATH": "/usr/bin:/bin"}, capture_output=True,
            text=True, timeout=30)
        pid = int(launcher.stdout)
        self.wait_ready(self.dir / "ready")
        self.assertTrue(alive(pid))
        done = fexec.end_left_behind([self.mark], [], self.roots)
        self.assertEqual(done, {"ended": 1, "problem": None})
        until = time.time() + 5
        while time.time() < until and fexec._Procs().info(pid) is not None:
            time.sleep(0.05)
        self.assertIsNone(fexec._Procs().info(pid))      # ended, and reaped by launchd

    @requires_ps
    def test_one_without_the_mark_or_with_a_longer_path_is_left_alone(self):
        target = self.start(self.dir / "h")
        other = self.start(self.dir / "h2")
        deeper = self.start(self.dir / "h" / "x")
        done = fexec.end_left_behind([self.mark], [], self.roots)
        self.assertEqual(done, {"ended": 1, "problem": None})
        self.assertEqual(target.wait(5), -signal.SIGTERM)
        self.assertIsNone(other.poll())
        self.assertIsNone(deeper.poll())

    @requires_ps
    def test_one_that_ignores_sigterm_gets_sigkill(self):
        ready = self.dir / "ready"
        proc = subprocess.Popen(
            [sys.executable, "-c", "import signal, sys, time; signal.signal(signal.SIGTERM, "
                                   "signal.SIG_IGN); open(sys.argv[1], 'w').close(); "
                                   "time.sleep(20)", str(ready)],
            env={"HOME": str(self.dir / "h")}, stdin=subprocess.DEVNULL, start_new_session=True)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        until = time.time() + 10
        while time.time() < until and not ready.exists():
            time.sleep(0.02)
        self.assertTrue(ready.exists())
        started = time.monotonic()
        self.assertEqual(fexec.end_left_behind([self.mark], [], self.roots),
                         {"ended": 1, "problem": None})
        self.assertEqual(proc.wait(5), -signal.SIGKILL)
        self.assertLess(time.monotonic() - started, fexec.LEFT_SECONDS + 1)

    @requires_ps
    def test_never_its_own_process_or_its_parent(self):
        # A parent and its child, both carrying the mark; the child looks.
        script = (
            "import json, subprocess, sys\n"
            f"sys.path.insert(0, {str(SCRIPTS)!r})\n"
            "if sys.argv[1] == 'parent':\n"
            "    child = subprocess.run([sys.executable, '-c', sys.argv[2], 'child', sys.argv[2],"
            " sys.argv[3], sys.argv[4]], capture_output=True, text=True)\n"
            "    print(child.stdout.strip())\n"
            "else:\n"
            "    import factory_exec\n"
            "    print(json.dumps(factory_exec.end_left_behind([sys.argv[3]], [],"
            " [sys.argv[4]])))\n")
        done = subprocess.run([sys.executable, "-c", script, "parent", script, self.mark,
                               str(self.dir)],
                              env={"HOME": str(self.dir / "h"), "PATH": "/usr/bin:/bin"},
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip(), '{"ended": 0, "problem": null}')

    @NOT_GITHUBS_MAC
    @requires_ps
    @requires_sandbox
    def test_a_sandboxed_platform_program_in_the_folders_is_ended(self):
        # /bin/sleep's environment is not shown by the kernel; its working
        # folder (the test's own), its sandbox and its parent (launchd: the
        # launcher that started it has exited) are.
        work = made(self.dir / "pass" / "checkout")
        launcher = subprocess.run(
            [sys.executable, "-c",
             "import subprocess, sys\n"
             "p = subprocess.Popen([sys.argv[1], '-p', '(version 1)(allow default)', "
             "'/bin/sleep', '20'], start_new_session=True, stdin=subprocess.DEVNULL, "
             "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
             "print(p.pid)\n", fexec.SANDBOX_EXEC],
            cwd=work, capture_output=True, text=True, timeout=30)
        pid = int(launcher.stdout)
        until = time.time() + 5
        while time.time() < until and not fexec._Procs().sandboxed(pid):
            time.sleep(0.02)
        time.sleep(0.2)                                  # sandbox-exec has run /bin/sleep
        self.assertEqual(fexec._Procs().environment(pid), [])
        self.assertEqual(fexec._Procs().info(pid)[1], 1)
        outside = subprocess.Popen(["/bin/sleep", "20"], cwd=work, stdin=subprocess.DEVNULL,
                                   start_new_session=True)       # same folder, no sandbox
        self.addCleanup(outside.wait)
        self.addCleanup(outside.kill)
        child = subprocess.Popen([fexec.SANDBOX_EXEC, "-p", "(version 1)(allow default)",
                                  "/bin/sleep", "20"], cwd=work, stdin=subprocess.DEVNULL,
                                 start_new_session=True)     # sandboxed, but this test's child
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        until = time.time() + 5
        while time.time() < until and not fexec._Procs().sandboxed(child.pid):
            time.sleep(0.02)
        done = fexec.end_left_behind([], [self.dir / "pass"], self.roots)
        self.assertEqual(done, {"ended": 1, "problem": None})
        until = time.time() + 5
        while time.time() < until and alive(pid):
            time.sleep(0.05)
        self.assertFalse(alive(pid))
        self.assertIsNone(outside.poll())
        self.assertIsNone(child.poll())


if __name__ == "__main__":
    unittest.main()
