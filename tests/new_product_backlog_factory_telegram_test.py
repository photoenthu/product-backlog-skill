"""factory_telegram: the secret, the guarded client, the reader's lock and
state, and button data. No test reaches Telegram: every call goes to the
local fake in tests/fake_telegram.py, or is refused before any network."""
import json
import os
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import traceback
import unittest
import urllib.parse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
SCRIPTS = TESTS.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(TESTS))

# A test process can never start the real claude or reach Telegram: see
# factory_runner.NO_REAL_RUNS_ENV.
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import core  # noqa: E402
import factory_machine as machine  # noqa: E402
import factory_store as store  # noqa: E402
import factory_telegram as telegram  # noqa: E402
from fake_telegram import FakeTelegram, TOKEN  # noqa: E402

NOW = datetime(2026, 12, 19, 9, 0, 0, tzinfo=timezone.utc)
# A JSON text nested too deeply to decode: json.loads raises RecursionError.
DEEP = b"[" * 1_000_000
# A separate process that takes the reader's lock and sits on it until killed.
HOLDER = """
import sys, time
sys.path.insert(0, sys.argv[1])
import factory_telegram
with factory_telegram.reader_lock() as held:
    print("held" if held else "refused", flush=True)
    time.sleep(60)
"""


def secret(api=None, **over):
    found = {"version": 1, "token": TOKEN, "senderId": 4242, "chatId": 4242,
             "botUsername": "factory_test_bot"}
    if api is not None:
        found["api"] = api
    found.update(over)
    return found


def assert_no_token(test, error):
    """The token is nowhere in the error: not its text, not its traceback,
    not an exception chained to it (which would hold the request address)."""
    quoted = urllib.parse.quote(TOKEN, safe="")
    texts = [str(error), repr(error), str(error.description),
             "".join(traceback.format_exception(type(error), error, error.__traceback__))]
    for text in texts:
        test.assertNotIn(TOKEN, text)
        test.assertNotIn(quoted.lower(), text.lower())
    test.assertIsNone(error.__context__)
    test.assertIsNone(error.__cause__)


class Machine(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.base = Path(self._dir.name).resolve()
        self.dir = self.base / "machine"
        self._before = os.environ.get(store.MACHINE_ENV)
        os.environ[store.MACHINE_ENV] = str(self.dir)

    def tearDown(self):
        if self._before is None:
            os.environ.pop(store.MACHINE_ENV, None)
        else:
            os.environ[store.MACHINE_ENV] = self._before
        self._dir.cleanup()


# ----------------------------------------------------------------- secret ----

class SecretTest(Machine):
    def test_the_path(self):
        self.assertEqual(telegram.secret_path(), self.dir / "telegram.json")

    def test_saved_0600_and_loaded(self):
        old = os.umask(0o022)
        try:
            telegram.save_secret(secret())
        finally:
            os.umask(old)
        path = telegram.secret_path()
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(telegram.load_secret(), secret())
        self.assertEqual([p.name for p in self.dir.iterdir()], ["telegram.json"])
        self.assertIsNone(telegram.secret_problem())

    def test_saved_0600_whatever_the_umask(self):
        self.dir.mkdir()
        old = os.umask(0o277)           # would leave the owner without write
        try:
            telegram.save_secret(secret())
        finally:
            os.umask(old)
        self.assertEqual(stat.S_IMODE(telegram.secret_path().stat().st_mode), 0o600)

    def test_the_temporary_file_is_created_0600_and_exclusive(self):
        seen = []
        real_open = os.open

        def watching(path, flags, mode=0o777, *args, **kw):
            if str(path).endswith(".tmp"):
                seen.append((flags, mode))
            return real_open(path, flags, mode, *args, **kw)

        with mock.patch.object(telegram.os, "open", side_effect=watching):
            telegram.save_secret(secret())
        self.assertEqual(len(seen), 1)
        flags, mode = seen[0]
        for flag in (os.O_CREAT, os.O_EXCL, os.O_WRONLY):
            self.assertTrue(flags & flag)
        self.assertEqual(mode, 0o600)

    def test_a_failed_save_leaves_no_temporary_file(self):
        telegram.save_secret(secret())
        with mock.patch.object(telegram.os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                telegram.save_secret(secret(chatId=1))
        self.assertEqual([p.name for p in self.dir.iterdir()], ["telegram.json"])
        self.assertEqual(telegram.load_secret()["chatId"], 4242)

    def test_a_malformed_secret_is_not_saved_and_the_error_holds_no_token(self):
        with self.assertRaises(ValueError) as ctx:
            telegram.save_secret(secret(senderId="me"))
        self.assertNotIn(TOKEN, str(ctx.exception))
        self.assertFalse(self.dir.exists() and any(self.dir.iterdir()))

    def test_the_api_is_kept_when_given(self):
        telegram.save_secret(secret(api="http://127.0.0.1:9"))
        self.assertEqual(telegram.load_secret()["api"], "http://127.0.0.1:9")

    def test_missing_unreadable_or_damaged_loads_as_none(self):
        self.assertIsNone(telegram.load_secret())                  # no folder
        self.dir.mkdir()
        path = telegram.secret_path()
        cases = [b"", b"{not json", b"[]", b"\xff\xfe", DEEP,
                 json.dumps(secret(version=2)).encode(),
                 json.dumps({k: v for k, v in secret().items() if k != "token"}).encode(),
                 json.dumps(secret(token="")).encode(),
                 json.dumps(secret(token=7)).encode(),
                 json.dumps(secret(token="12:ab/../x")).encode(),
                 json.dumps(secret(senderId="4242")).encode(),
                 json.dumps(secret(senderId=True)).encode(),
                 json.dumps(secret(chatId=None)).encode(),
                 json.dumps(secret(api=5)).encode()]
        for raw in cases:
            with self.subTest(raw=raw[:40]):
                path.write_bytes(raw)
                self.assertIsNone(telegram.load_secret())
        path.unlink()
        path.mkdir()                                               # a folder: unreadable
        self.assertIsNone(telegram.load_secret())

    def test_a_problem_is_named(self):
        self.assertIsNone(telegram.secret_problem())               # no file: nothing to say
        telegram.save_secret(secret())
        os.chmod(telegram.secret_path(), 0o644)
        problem = telegram.secret_problem()
        self.assertIn("644", problem)
        self.assertIn(str(telegram.secret_path()), problem)
        self.assertNotIn(TOKEN, problem)
        os.chmod(telegram.secret_path(), 0o600)
        telegram.secret_path().write_text("{not json")
        os.chmod(telegram.secret_path(), 0o600)
        self.assertIsNotNone(telegram.secret_problem())


# -------------------------------------------------------------- the client ----

class Fake(Machine):
    def setUp(self):
        super().setUp()
        self.fake = FakeTelegram()
        self.addCleanup(self.fake.stop)
        self.secret = secret(api=self.fake.api)

    def failing(self, *args, **kw):
        with self.assertRaises(telegram.TelegramError) as ctx:
            telegram.call(self.secret, *args, **kw)
        assert_no_token(self, ctx.exception)
        return ctx.exception


class CallTest(Fake):
    def test_an_ok_reply_gives_its_result(self):
        self.assertEqual(telegram.call(self.secret, "getMe")["username"], "factory_test_bot")
        sent = telegram.call(self.secret, "sendMessage", {"chat_id": 4242, "text": "hello"})
        self.assertEqual(sent["message_id"], 1)
        self.assertEqual(self.fake.sent, [{"chat_id": 4242, "text": "hello", "message_id": 1}])

    def test_each_error_kind(self):
        for status, kind in ((401, "unauthorized"), (409, "conflict"), (400, "bad-request"),
                             (500, "other"), (403, "other"), (404, "other")):
            with self.subTest(status=status):
                self.fake.fail_next("getMe", status, f"Error {status}")
                error = self.failing("getMe")
                self.assertEqual((error.kind, error.description, error.retry_after),
                                 (kind, f"Error {status}", None))

    def test_a_flood_refusal_carries_its_wait(self):
        self.fake.fail_next("sendMessage", 429, "Too Many Requests: retry after 7", 7)
        error = self.failing("sendMessage", {"chat_id": 1, "text": "x"})
        self.assertEqual((error.kind, error.retry_after), ("flood", 7))

    def test_a_wrong_token_is_unauthorized(self):
        self.secret = secret(api=self.fake.api, token="999:wrong-token")
        self.assertEqual(self.failing("getMe").kind, "unauthorized")

    def test_a_description_holding_the_token_is_scrubbed(self):
        quoted = urllib.parse.quote(TOKEN, safe="")
        self.fake.fail_next("getMe", 400, f"Bad Request: bot{TOKEN} and {quoted}")
        error = self.failing("getMe")
        self.assertEqual(error.description, "Bad Request: bot<token> and <token>")

    def test_the_conflict_of_a_second_reader(self):
        self.fake.conflict = True
        self.assertEqual(self.failing("getUpdates", {"timeout": 0}).kind, "conflict")

    def test_a_redirect_is_not_followed(self):
        self.fake.fail_next("getMe", 302, "moved")
        self.assertEqual(self.failing("getMe").kind, "other")

    def test_a_refused_connection_is_a_network_error(self):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        self.secret = secret(api=f"http://127.0.0.1:{port}")
        self.assertEqual(self.failing("getMe").kind, "network")

    def test_a_silent_server_is_a_network_error_at_the_time_limit(self):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        self.addCleanup(sock.close)
        self.secret = secret(api=f"http://127.0.0.1:{sock.getsockname()[1]}")
        self.assertEqual(self.failing("getMe", timeout=0.3).kind, "network")

    def test_an_address_with_userinfo_a_query_or_a_fragment_is_refused(self):
        port = self.fake.api.rsplit(":", 1)[1]
        for api in (f"http://user@127.0.0.1:{port}", f"http://user:pw@127.0.0.1:{port}",
                    f"http://@127.0.0.1:{port}", f"http://127.0.0.1:{port}/?x=1",
                    f"http://127.0.0.1:{port}?", f"http://127.0.0.1:{port}/#top",
                    f"http://127.0.0.1:{port}#"):
            with self.subTest(api=api):
                self.secret = secret(api=api)
                self.assertEqual(self.failing("getMe").kind, "other")
        self.assertEqual((self.fake.sent, self.fake.answers), ([], []))

    def test_no_proxy_is_ever_used(self):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        closed = f"http://127.0.0.1:{sock.getsockname()[1]}"
        sock.close()
        proxies = {name: closed for name in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY",
                                             "https_proxy", "http_proxy", "all_proxy")}
        proxies.update(NO_PROXY="", no_proxy="")
        with mock.patch.dict(os.environ, proxies):
            self.assertEqual(telegram.call(self.secret, "getMe")["username"],
                             "factory_test_bot")

    def test_a_method_that_is_not_a_plain_name_is_refused(self):
        for method in ("../getMe", "getMe?x=1", "", "get Me"):
            with self.subTest(method=method):
                self.assertEqual(self.failing(method).kind, "other")
        self.assertEqual(self.fake.sent, [])


class Raw(Machine):
    """A local server that answers every request with one fixed body."""

    def serve(self, status, body: bytes):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def stop():
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

        self.addCleanup(stop)
        return secret(api=f"http://127.0.0.1:{server.server_address[1]}")


class OddReplyTest(Raw):
    def check(self, status, body, kind):
        with self.assertRaises(telegram.TelegramError) as ctx:
            telegram.call(self.serve(status, body), "getMe")
        assert_no_token(self, ctx.exception)
        self.assertEqual(ctx.exception.kind, kind)
        return ctx.exception

    def test_a_body_that_is_not_json(self):
        self.check(200, b"<html>oops</html>", "other")
        self.check(502, b"Bad Gateway", "other")

    def test_an_ok_reply_without_ok(self):
        self.check(200, b'{"ok": false, "error_code": 400, "description": "x"}', "bad-request")
        self.check(200, b'{"result": 1}', "other")
        self.check(200, b"[1]", "other")

    def test_a_reply_over_the_limit(self):
        body = b'{"ok": true, "result": "' + b"x" * telegram.MAX_REPLY_BYTES + b'"}'
        self.assertIn("1 MiB", self.check(200, body, "other").description)


class GuardTest(Machine):
    def test_deep_is_a_recursion_error(self):
        with self.assertRaises(RecursionError):
            json.loads(DEEP)

    def test_the_real_address_is_refused_while_the_guard_is_set(self):
        self.assertTrue(os.environ.get(store.NO_REAL_RUNS_ENV))
        with mock.patch("urllib.request.OpenerDirector.open",
                        side_effect=AssertionError("network")):
            for api in (None, "https://api.telegram.org", "https://example.com",
                        "http://10.0.0.1:8080", "https://127.0.0.1.example.com"):
                with self.subTest(api=api):
                    with self.assertRaises(RuntimeError) as ctx:
                        telegram.call(secret(api=api), "getMe")
                    self.assertEqual(str(ctx.exception), "refusing to reach Telegram: "
                                                         "BACKLOG_FACTORY_NO_REAL_RUNS is set")

    def test_plain_http_is_refused_except_on_this_computer(self):
        env = {k: v for k, v in os.environ.items() if k != store.NO_REAL_RUNS_ENV}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch("urllib.request.OpenerDirector.open",
                           side_effect=AssertionError("network")):
            for api in ("http://example.com", "ftp://example.com", "example.com", "file:///x"):
                with self.subTest(api=api):
                    with self.assertRaises(telegram.TelegramError) as ctx:
                        telegram.call(secret(api=api), "getMe")
                    self.assertEqual(ctx.exception.kind, "other")
                    self.assertNotIn(TOKEN, str(ctx.exception))

    def test_scrub(self):
        quoted = urllib.parse.quote(TOKEN, safe="")
        self.assertEqual(telegram.scrub(f"x {TOKEN} y {quoted} z {quoted.lower()}", TOKEN),
                         "x <token> y <token> z <token>")
        self.assertEqual(telegram.scrub("nothing here", TOKEN), "nothing here")
        self.assertEqual(telegram.scrub("text", None), "text")

    def test_the_error(self):
        error = telegram.TelegramError("flood", "slow down", 3)
        self.assertEqual((error.kind, error.description, error.retry_after),
                         ("flood", "slow down", 3))
        self.assertIn("slow down", str(error))
        self.assertEqual(telegram.TelegramError("nonsense", "d").kind, "other")
        self.assertEqual(telegram.ERROR_KINDS, ("network", "unauthorized", "conflict", "flood",
                                                "bad-request", "other"))


class FakeTest(Fake):
    """The fake itself, as later tasks rely on it."""

    def test_updates_and_their_offset(self):
        self.assertEqual(telegram.call(self.secret, "getUpdates", {"timeout": 5}), [])
        first = self.fake.push_message(4242, 4242, "/stop")
        second = self.fake.push_press(4242, 4242, 1, "d:x")
        updates = telegram.call(self.secret, "getUpdates", {"timeout": 0})
        self.assertEqual([u["update_id"] for u in updates], [first, second])
        self.assertEqual(updates[0]["message"]["text"], "/stop")
        self.assertEqual(updates[1]["callback_query"]["data"], "d:x")
        updates = telegram.call(self.secret, "getUpdates", {"offset": second, "timeout": 0})
        self.assertEqual([u["update_id"] for u in updates], [second])
        self.assertEqual(telegram.call(self.secret, "getUpdates", {"offset": second + 1}), [])

    def test_the_limits_and_the_edits(self):
        error = self.failing("sendMessage", {"chat_id": 1, "text": "x" * 4097})
        self.assertEqual(error.kind, "bad-request")
        button = {"inline_keyboard": [[{"text": "A", "callback_data": "x" * 65}]]}
        error = self.failing("sendMessage", {"chat_id": 1, "text": "x", "reply_markup": button})
        self.assertEqual(error.kind, "bad-request")
        self.assertEqual(self.fake.sent, [])
        sent = telegram.call(self.secret, "sendMessage", {"chat_id": 1, "text": "x" * 4096})
        telegram.call(self.secret, "editMessageText",
                      {"chat_id": 1, "message_id": sent["message_id"], "text": "y"})
        self.assertIn("not modified", self.failing(
            "editMessageText", {"chat_id": 1, "message_id": sent["message_id"],
                                "text": "y"}).description)
        self.assertEqual(len(self.fake.edits), 1)
        self.assertIs(telegram.call(self.secret, "answerCallbackQuery",
                                    {"callback_query_id": "cq-1", "text": "ok"}), True)
        self.assertEqual(self.fake.answers, [{"callback_query_id": "cq-1", "text": "ok"}])
        self.assertIs(telegram.call(self.secret, "deleteMessage",
                                    {"chat_id": 1, "message_id": sent["message_id"]}), True)


# ------------------------------------------------- the reader's lock and state ----

class ReaderLockTest(Machine):
    def test_one_reader_in_a_process(self):
        with telegram.reader_lock() as first:
            self.assertTrue(first)
            with telegram.reader_lock() as second:
                self.assertFalse(second)
        with telegram.reader_lock() as again:
            self.assertTrue(again)
        self.assertTrue((self.dir / "telegram.lock").exists())

    def test_refused_while_another_process_holds_it(self):
        holder = subprocess.Popen([sys.executable, "-c", HOLDER, str(SCRIPTS)],
                                  stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "held")
            with telegram.reader_lock() as held:
                self.assertFalse(held)
        finally:
            holder.kill()
            holder.wait()
            holder.stdout.close()
        with telegram.reader_lock() as held:            # the kernel freed it
            self.assertTrue(held)


class ReaderStateTest(Machine):
    def test_empty(self):
        self.assertEqual(telegram.load_reader_state(), telegram.EMPTY_READER_STATE)
        self.assertEqual(telegram.EMPTY_READER_STATE, {
            "version": 1, "offset": None, "projects": {}, "measured": None, "test": None})
        telegram.load_reader_state()["projects"]["x"] = 1
        self.assertEqual(telegram.EMPTY_READER_STATE["projects"], {})
        self.assertFalse(self.dir.exists())

    def test_update_and_read_back(self):
        def change(state):
            state["offset"] = 17

        self.assertEqual(telegram.update_reader_state(change)["offset"], 17)
        self.assertEqual(telegram.load_reader_state()["offset"], 17)

    def test_a_damaged_file_is_survived(self):
        self.dir.mkdir()
        path = self.dir / "telegram-state.json"
        for raw in (b"{not json", b"[]", b"\xff", b'{"offset": "x", "projects": []}',
                    DEEP):
            with self.subTest(raw=raw[:20]):
                path.write_bytes(raw)
                self.assertEqual(telegram.load_reader_state(), telegram.EMPTY_READER_STATE)
        path.write_bytes(b"{not json")
        telegram.update_reader_state(lambda state: state.update(offset=3))
        self.assertEqual(telegram.load_reader_state()["offset"], 3)

    def test_a_damaged_file_is_set_aside_before_it_is_replaced(self):
        self.dir.mkdir()
        path = self.dir / "telegram-state.json"
        for n, raw in enumerate((b"{not json", b"[1]", b"\xff", DEEP), start=1):
            with self.subTest(raw=raw[:20]):
                path.write_bytes(raw)
                telegram.update_reader_state(lambda state: state.update(offset=3))
                self.assertEqual(telegram.load_reader_state()["offset"], 3)
                kept = sorted(self.dir.glob("telegram-state.json.*.bad"))
                self.assertEqual(len(kept), n)             # never over an earlier one
                self.assertIn(raw, [p.read_bytes() for p in kept])
        for p in self.dir.glob("telegram-state.json.*.bad"):
            self.assertRegex(p.name, r"^telegram-state\.json\.\d{8}T\d{6}Z(-\d+)?\.bad$")

    def test_a_readable_file_with_bad_parts_is_cleaned_not_set_aside(self):
        self.dir.mkdir()
        (self.dir / "telegram-state.json").write_text('{"offset": "x", "projects": []}')
        telegram.update_reader_state(lambda state: state.update(offset=4))
        self.assertEqual(list(self.dir.glob("*.bad")), [])
        self.assertEqual(telegram.load_reader_state()["offset"], 4)

    def test_malformed_parts_are_dropped(self):
        self.dir.mkdir()
        (self.dir / "telegram-state.json").write_text(json.dumps({
            "version": 1, "offset": -1, "measured": [1], "test": {"at": "t"},
            "projects": {"0123abcd": {"path": "/p", "name": "p", "at": "t"},
                         "nothex!!": {"path": "/q", "name": "q", "at": "t"},
                         "aaaabbbb": {"path": 3, "name": "q", "at": "t"},
                         "ccccdddd": "x"}}))
        self.assertEqual(telegram.load_reader_state(), {
            "version": 1, "offset": None, "measured": None, "test": {"at": "t"},
            "projects": {"0123abcd": {"path": "/p", "name": "p", "at": "t"}}})
        (self.dir / "telegram-state.json").write_text(json.dumps({"offset": True}))
        self.assertIsNone(telegram.load_reader_state()["offset"])

    def test_a_busy_lock_raises_what_the_meter_raises(self):
        self.dir.mkdir()
        import fcntl
        fd = os.open(str(self.dir / "telegram-state.lock"), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with mock.patch.object(machine, "QUEUE_LOCK_PAUSE", 0):
                with self.assertRaises(machine.QueueBusy):
                    telegram.update_reader_state(lambda state: None)
        finally:
            os.close(fd)
        self.assertFalse((self.dir / "telegram-state.json").exists())

    def test_register(self):
        path = self.base / "My Project" / "docs" / "backlog" / "product-backlog.json"
        core.init(path)
        entry = telegram.register(path, now=NOW)
        key = store.project_key(path)
        self.assertEqual(entry, {"path": str(path), "name": "My Project",
                                 "at": "2026-12-19T09:00:00Z"})
        self.assertEqual(telegram.load_reader_state()["projects"], {key: entry})


class EscapeTest(unittest.TestCase):
    """A test process that names no machine folder never reads or writes the
    real Telegram files. HOME points at a temporary folder holding a secret
    and a reader state, so a read would show."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.home = Path(self._dir.name).resolve() / "home"
        self.real = self.home / ".claude" / "product-backlog-factory"
        self.real.mkdir(parents=True)
        (self.real / "telegram.json").write_text(json.dumps(secret()))
        os.chmod(self.real / "telegram.json", 0o600)
        (self.real / "telegram-state.json").write_text(json.dumps({"offset": 9}))
        self.before = sorted(p.name for p in self.real.iterdir())
        env = {k: v for k, v in os.environ.items() if k != store.MACHINE_ENV}
        env["HOME"] = str(self.home)
        env[store.NO_REAL_RUNS_ENV] = "1"
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._dir.cleanup)

    def test_nothing_is_read(self):
        self.assertEqual(store.machine_dir(), self.real)
        real_read = Path.read_bytes
        home = self.home

        def read_bytes(path, *args, **kw):
            if home in path.parents:
                raise AssertionError(f"read {path}")
            return real_read(path, *args, **kw)

        with mock.patch.object(Path, "read_bytes", read_bytes):
            self.assertIsNone(telegram.load_secret())
            self.assertEqual(telegram.load_reader_state(), telegram.EMPTY_READER_STATE)
            self.assertIsNone(telegram.secret_problem())

    def test_nothing_is_written(self):
        for write in (lambda: telegram.save_secret(secret()),
                      lambda: telegram.update_reader_state(lambda state: None),
                      lambda: telegram.register(self.home / "p" / "product-backlog.json")):
            with self.assertRaises(RuntimeError) as ctx:
                write()
            self.assertIn(store.MACHINE_ENV, str(ctx.exception))
        with self.assertRaises(RuntimeError):
            with telegram.reader_lock():
                pass
        self.assertEqual(sorted(p.name for p in self.real.iterdir()), self.before)
        self.assertEqual(json.loads((self.real / "telegram-state.json").read_text()),
                         {"offset": 9})


class ImportTest(unittest.TestCase):
    def test_no_factory_module_is_imported_at_load(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import factory_telegram; "
                "print(sorted(m for m in sys.modules if m in ('factory', 'factory_stages', "
                "'factory_decisions', 'factory_intake')))")
        out = subprocess.run([sys.executable, "-c", code, str(SCRIPTS)], capture_output=True,
                             text=True, timeout=60, check=True).stdout
        self.assertEqual(out.strip(), "[]")


# -------------------------------------------------------------- button data ----

class ButtonTest(unittest.TestCase):
    def test_round_trip(self):
        data = telegram.button_data("0123abcd", "BL-042", "Q3", "b", "deadbeef")
        self.assertEqual(data, "d:0123abcd:BL-042:Q3:b:deadbeef")
        self.assertEqual(telegram.parse_button(data), {
            "key": "0123abcd", "item": "BL-042", "decision": "Q3", "option": "b",
            "digest": "deadbeef"})

    def test_a_long_item_id_stays_under_the_limit(self):
        data = telegram.button_data("0123abcd", "BL-1234567890", "Q12", "d", "deadbeef")
        self.assertLessEqual(len(data.encode("utf-8")), 64)
        self.assertEqual(telegram.parse_button(data)["item"], "BL-1234567890")

    def test_over_the_limit_or_malformed_raises(self):
        with self.assertRaises(ValueError):
            telegram.button_data("0123abcd", "BL-" + "1" * 40, "Q1", "a", "deadbeef")
        for args in (("0123abc", "BL-001", "Q1", "a", "deadbeef"),
                     ("0123abcd", "XX-001", "Q1", "a", "deadbeef"),
                     ("0123abcd", "BL-001", "Q13", "a", "deadbeef"),
                     ("0123abcd", "BL-001", "Q1", "e", "deadbeef"),
                     ("0123abcd", "BL-001", "Q1", "a", "dead:eef")):
            with self.subTest(args=args):
                with self.assertRaises(ValueError):
                    telegram.button_data(*args)

    def test_malformed_data_parses_to_none(self):
        for data in (None, 5, "", "d", "d:0123abcd:BL-042:Q3:b", "x:0123abcd:BL-042:Q3:b:deadbeef",
                     "d:0123abcd:BL-042:Q3:b:deadbeef:x", "d:0123ABCD:BL-042:Q3:b:deadbeef",
                     "d:0123abcd:BL-42:Q3:b:deadbeef", "d:0123abcd:BL-042:Q0:b:deadbeef",
                     "d:0123abcd:BL-042:Q13:b:deadbeef", "d:0123abcd:BL-042:Q3:B:deadbeef",
                     "d:0123abcd:BL-042:Q3:b:deadbeef\n", "d:0123abcd:BL-٤٢:Q3:b:deadbeef",
                     "d:0123abcd:BL-" + "1" * 40 + ":Q3:b:deadbeef"):
            with self.subTest(data=data):
                self.assertIsNone(telegram.parse_button(data))


if __name__ == "__main__":
    unittest.main()
