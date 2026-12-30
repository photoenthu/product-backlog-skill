"""factory_telegram: the secret, the guarded client, the reader's lock and
state, and button data. No test reaches Telegram: every call goes to the
local fake in tests/fake_telegram.py, or is refused before any network."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))     # support

import json
import os
import re
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import errno
import io
import signal
import traceback
import unittest
import urllib.parse
from contextlib import redirect_stderr
from datetime import datetime, timedelta, timezone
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

import compat  # noqa: E402
import core  # noqa: E402
import factory_decisions as decisions  # noqa: E402
import factory_events as events  # noqa: E402
import factory_machine as machine  # noqa: E402
import factory_store as store  # noqa: E402
import factory_telegram as telegram  # noqa: E402
import factory_telegram_setup as tsetup  # noqa: E402
from fake_telegram import FakeTelegram, TOKEN  # noqa: E402
import support  # noqa: E402
from support import folder_locked, home_env, temporary_work_dir, requires_unix  # noqa: E402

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

    @support.requires_unix("a file's mode")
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

    @support.requires_unix("a file's mode")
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

    @requires_unix("a file's mode")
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
        self.assertEqual(self.fake.sent, [{"chat_id": 4242, "text": "hello", "message_id": 1,
                                           "link_preview_options": {"is_disabled": True}}])

    def test_link_previews_are_off_for_shown_text_only(self):
        sent = telegram.call(self.secret, "sendMessage",
                             {"chat_id": 4242, "text": "see https://example.com"})
        telegram.call(self.secret, "editMessageText", {
            "chat_id": 4242, "message_id": sent["message_id"], "text": "https://example.org"})
        self.assertEqual(self.fake.sent[0]["link_preview_options"], {"is_disabled": True})
        self.assertEqual(self.fake.edits[0]["link_preview_options"], {"is_disabled": True})
        seen = []
        real = telegram.urllib.request.Request

        def request(url, data=None, **kw):
            seen.append(json.loads(data))
            return real(url, data=data, **kw)

        with mock.patch.object(telegram.urllib.request, "Request", side_effect=request):
            telegram.call(self.secret, "getUpdates", {"timeout": 0})
        self.assertNotIn("link_preview_options", seen[0])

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

    def test_a_reply_nested_too_deeply_to_decode(self):
        self.assertLessEqual(len(DEEP), telegram.MAX_REPLY_BYTES)
        self.check(200, DEEP, "other")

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
            "version": 1, "offset": None, "offsetAt": None, "projects": {}, "measured": None,
            "test": None, "stopsApplied": {}, "readerError": None, "readAt": None})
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
            "version": 1, "offset": -1, "offsetAt": 5, "measured": [1], "test": {"at": "t"},
            "projects": {"0123abcd": {"path": "/p", "name": "p", "at": "t"},
                         "nothex!!": {"path": "/q", "name": "q", "at": "t"},
                         "aaaabbbb": {"path": 3, "name": "q", "at": "t"},
                         "ccccdddd": "x"},
            "stopsApplied": {"12": "2026-12-19T09:00:00Z", "x": "t", "13": 4, "-1": "t"},
            "readerError": {"kind": "network", "at": 5}, "readAt": 7}))
        self.assertEqual(telegram.load_reader_state(), {
            "version": 1, "offset": None, "offsetAt": None, "measured": None,
            "test": {"at": "t"}, "stopsApplied": {"12": "2026-12-19T09:00:00Z"},
            "projects": {"0123abcd": {"path": "/p", "name": "p", "at": "t"}},
            "readerError": None, "readAt": None})
        (self.dir / "telegram-state.json").write_text(json.dumps({"offset": True}))
        self.assertIsNone(telegram.load_reader_state()["offset"])
        (self.dir / "telegram-state.json").write_text(json.dumps(
            {"offset": 4, "offsetAt": "2026-12-19T09:00:00Z", "stopsApplied": []}))
        state = telegram.load_reader_state()
        self.assertEqual((state["offset"], state["offsetAt"], state["stopsApplied"]),
                         (4, "2026-12-19T09:00:00Z", {}))

    def test_a_busy_lock_raises_what_the_meter_raises(self):
        self.dir.mkdir()
        fd = os.open(str(self.dir / "telegram-state.lock"), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            compat.try_lock(fd)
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
        env.update(home_env(self.home))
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


# ------------------------------------------------------------ the reader ----

RAISED = store.iso(NOW - timedelta(hours=1))
SINCE = store.iso(NOW - timedelta(minutes=30))
NAMES = ("handled", "error")
STOPPED = "Stopped every factory on this computer. Resume on the Mac with: factory resume"
TRY_AGAIN = "could not save: try again, or answer in the Decisions tab"


def options(n=2):
    return [{"key": key, "label": f"Option {key}", "leadsTo": f"The build does {key}."}
            for key in core.OPTION_KEYS[:n]]


def waiting(n=1, reversible=True):
    return {"id": f"Q{n}", "question": f"Which format does export {n} use?",
            "context": "The format decides what the downstream tool can read.",
            "options": options(), "recommended": "a", "reversible": reversible,
            "door": None if reversible else "money", "raisedAt": RAISED,
            "raisedBy": "factory",
            "deadline": store.iso(NOW + timedelta(hours=47)) if reversible else None}


def git(cwd, *args):
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    if r.returncode:
        raise AssertionError(f"git {' '.join(args)} failed: {r.stderr}")
    return r.stdout


class Reader(Fake):
    """A project whose item waits at decide, registered with the reader, and
    the secret saved, pointing at the fake."""

    def setUp(self):
        super().setUp()
        temporary_work_dir(self)    # an answer at build looks for its work folder
        telegram.save_secret(self.secret)
        self.path = self.project("proj")
        self.key = store.project_key(self.path)

    def project(self, name, folder=True):
        path = self.base / name / "docs" / "backlog" / "product-backlog.json"
        core.init(path)
        if folder:
            store.ensure_dir(path)
        telegram.register(path, NOW)
        return path

    def put(self, *decided, path=None):
        path = path or self.path
        data = core.load(path)
        item = core.add_item(data, name="Export the report",
                             description="Export the weekly report.")
        core.set_factory(data, item["id"], {
            "stage": "decide", "stageSince": SINCE, "attempts": {},
            "selectedAt": store.iso(NOW - timedelta(hours=3)),
            "questions": {"at": RAISED, "run": "r-questions", "asked": len(decided),
                          "assumed": 0, "answered": 0, "dropped": 0, "screenedAt": RAISED,
                          "screenRun": "r-screen"},
            "decisions": list(decided) or [waiting()], "assumptions": []})
        core.save(path, data)
        return item["id"]

    def decision(self, item_id, qn="Q1", path=None):
        obj = core.get_item(core.load(path or self.path), item_id)["factory"]
        return next(d for d in obj["decisions"] if d["id"] == qn)

    def shown(self, item_id, qn="Q1", text=None):
        """Send the decision's message with a button per option, as sending
        will. Returns (message id, the decision's digest)."""
        d = self.decision(item_id, qn)
        digest = decisions.digest(d)
        rows = [[{"text": o["label"],
                  "callback_data": telegram.button_data(self.key, item_id, qn, o["key"],
                                                        digest)}]
                for o in d["options"]]
        sent = telegram.call(self.secret, "sendMessage", {
            "chat_id": 4242, "text": text or f"{item_id} {qn}: {d['question']}",
            "reply_markup": {"inline_keyboard": rows}})
        return sent["message_id"], digest

    def press(self, item_id, option="b", qn="Q1", digest=None, sender=4242, chat=4242,
              key=None, text=None):
        message_id, real = self.shown(item_id, qn, text)
        data = f"d:{key or self.key}:{item_id}:{qn}:{option}:{digest or real}"
        return self.fake.push_press(sender, chat, message_id, data)

    def read(self, now=NOW, wait=0):
        return telegram.read_once(now, wait=wait)

    def logged(self, path=None, *kinds):
        found = list(reversed(events.recent(path or self.path, 200)))
        return [e for e in found if not kinds or e["type"] in kinds]

    def acks(self):
        return [a["text"] for a in self.fake.answers]


class PressTest(Reader):
    def test_a_press_by_the_operator_settles_the_decision(self):
        a = self.put()
        self.press(a, "b")
        self.assertEqual(self.read(), {"handled": 1, "error": None})
        self.assertEqual(self.decision(a)["answer"], {
            "option": "b", "by": "operator", "via": "telegram", "at": store.iso(NOW),
            "matched": False, "precedent": "D-001"})
        kept = json.loads((self.path.parent / "factory" / "precedents.json").read_text())
        self.assertEqual([(p["id"], p["item"], p["answer"]) for p in kept["precedents"]],
                         [("D-001", a, "Option b. The build does b.")])
        settled = self.logged(None, "decision-settled")
        self.assertEqual([(e["via"], e["option"]) for e in settled], [("telegram", "b")])
        self.assertEqual(self.fake.answers, [{"callback_query_id": "cq-1",
                                              "text": "Answered: Option b"}])
        self.assertEqual(self.fake.edits, [{
            "chat_id": 4242, "message_id": 1,
            "text": f"{a} Q1: Which format does export 1 use?\n\n"
                    "Answered: Option b (by you, on Telegram)",
            "link_preview_options": {"is_disabled": True}}])

    def test_texts_are_plain_and_within_telegrams_limits(self):
        a = self.put()
        self.press(a, "a", text="x" * 4096)
        self.read()
        edit = self.fake.edits[0]
        self.assertNotIn("parse_mode", edit)
        self.assertNotIn("reply_markup", edit)
        self.assertEqual(len(edit["text"]), 4096)
        self.assertTrue(edit["text"].endswith("\n\nAnswered: Option a (by you, on Telegram)"))
        self.assertNotIn("parse_mode", self.fake.answers[0])

    def test_a_long_refusal_is_cut_to_its_first_line_and_200_characters(self):
        a = self.put()
        self.press(a)
        with mock.patch.object(decisions, "answer",
                               side_effect=core.BacklogError("y" * 300 + "\nsecond line")):
            self.assertEqual(self.read(), {"handled": 1, "error": None})
        self.assertEqual(self.acks(), ["y" * 197 + "..."])
        self.assertEqual(self.fake.edits, [])

    def test_a_press_by_a_stranger_changes_nothing_and_gets_no_reply(self):
        a = self.put()
        before = self.path.read_bytes()
        self.press(a, sender=999)
        self.press(a, chat=999)                 # the operator, in another chat
        self.assertEqual(self.read(), {"handled": 2, "error": None})
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual((self.fake.answers, self.fake.edits), ([], []))
        self.assertEqual(self.read(), {"handled": 0, "error": None})    # moved past them

    def test_handle_says_a_stranger_was_dropped(self):
        update = {"update_id": 1, "callback_query": {
            "id": "cq-1", "from": {"id": 999}, "data": "t:abc:1",
            "message": {"message_id": 1, "chat": {"id": 4242}, "text": "x"}}}
        self.assertEqual(telegram.handle(self.secret, update, NOW), {"dropped": "stranger"})
        update["callback_query"]["from"]["id"] = 4242
        update["callback_query"]["message"]["chat"]["id"] = 999
        self.assertEqual(telegram.handle(self.secret, update, NOW), {"dropped": "stranger"})
        message = {"update_id": 2, "message": {"message_id": 2, "from": {"id": 4242},
                                               "chat": {"id": 999}, "text": "/stop"}}
        self.assertEqual(telegram.handle(self.secret, message, NOW), {"dropped": "stranger"})
        self.assertIsNone(store.machine_stopped())
        self.assertEqual(self.fake.answers, [])

    def test_a_press_on_a_replaced_question(self):
        a = self.put()
        self.press(a, digest="00000000")
        self.read()
        self.assertNotIn("answer", self.decision(a))
        self.assertEqual(self.acks(), ["this question was replaced"])
        self.assertEqual(self.fake.edits, [])

    def test_a_press_on_an_answered_question_repairs_the_message(self):
        a = self.put()
        with core.write_lock(self.path):
            decisions.answer(self.path, a, "Q1", NOW, "tab", option="a")
        before = self.decision(a)["answer"]
        self.press(a, "b")
        self.assertEqual(self.read(), {"handled": 1, "error": None})
        self.assertEqual(self.decision(a)["answer"], before)
        self.assertEqual(self.acks(), ["already answered"])
        self.assertEqual(self.fake.edits[0]["text"],
                         f"{a} Q1: Which format does export 1 use?\n\n"
                         "Already answered: Option a. The build does a.")
        self.assertNotIn("reply_markup", self.fake.edits[0])

    def test_a_one_way_door_is_refused(self):
        a = self.put(waiting(1, reversible=False))
        self.press(a, "a")
        self.read()
        self.assertNotIn("answer", self.decision(a))
        self.assertEqual(self.acks(),
                         ["a one-way door is answered in the Decisions tab or the CLI"])
        self.assertEqual(self.fake.edits, [])

    def test_an_unknown_project(self):
        a = self.put()
        self.press(a, key="0000beef")
        self.read()
        self.assertEqual(self.acks(), ["this project is not on this computer"])
        self.assertNotIn("answer", self.decision(a))

    def test_a_registered_project_that_is_gone_or_moved(self):
        a = self.put()
        self.press(a)
        self.path.rename(self.path.with_name("elsewhere.json"))
        self.read()
        self.assertEqual(self.acks(), ["this project is not on this computer"])

        def change(state):                       # the key no longer names this path
            state["projects"]["1234abcd"] = state["projects"].pop(self.key)

        self.path.with_name("elsewhere.json").rename(self.path)
        telegram.update_reader_state(change)
        self.press(a, key="1234abcd")
        self.read()
        self.assertEqual(self.acks()[-1], "this project is not on this computer")
        self.assertNotIn("answer", self.decision(a))

    def test_an_item_that_moved_on(self):
        a = self.put()
        self.press(a)
        data = core.load(self.path)
        obj = dict(core.get_item(data, a)["factory"], stage="groom")
        core.set_factory(data, a, obj)
        core.save(self.path, data)
        self.read()
        self.assertEqual(len(self.acks()), 1)
        self.assertIn("is at groom", self.acks()[0])
        self.assertNotIn("answer", self.decision(a))

    def test_a_button_that_is_not_understood(self):
        self.fake.push_press(4242, 4242, 1, "d:nonsense")
        self.read()
        self.assertEqual(self.acks(), ["this button is not understood"])

    def test_the_live_tests_press(self):
        self.fake.push_press(4242, 4242, 1, "t:abc123:2")
        self.read()
        self.assertEqual(self.acks(), ["test ok"])
        self.assertEqual(telegram.load_reader_state()["test"],
                         {"nonce": "abc123", "button": 2, "at": store.iso(NOW)})

    def test_the_write_lock_is_held_around_the_answer_only(self):
        a = self.put()
        self.press(a)
        held = {}
        real_answer, real_commit = decisions.answer, telegram._commit
        directory = self.path.parent

        def answering(*args, **kw):
            held["answer"] = folder_locked(directory)
            return real_answer(*args, **kw)

        def committing(*args, **kw):
            held["commit"] = folder_locked(directory)
            return real_commit(*args, **kw)

        with mock.patch.object(decisions, "answer", side_effect=answering), \
                mock.patch.object(telegram, "_commit", side_effect=committing):
            self.read()
        self.assertEqual(held, {"answer": True, "commit": False})


class CommitTest(Reader):
    """An answer from Telegram is committed by explicit path, as the CLI's."""

    def setUp(self):
        super().setUp()
        self.root = self.path.parents[2]
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "config", "user.email", "factory@example.com")
        git(self.root, "config", "user.name", "Factory Test")
        git(self.root, "config", "commit.gpgsign", "false")
        git(self.root, "config", "core.hooksPath", str(self.root / ".git" / "hooks"))
        (self.root / "src").mkdir()
        (self.root / "src" / "a.py").write_text("one\n")
        self.a = self.put()
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "base")

    def test_only_the_owned_files_are_committed(self):
        (self.root / "src" / "a.py").write_text("two\n")
        git(self.root, "add", "src/a.py")                              # staged
        (self.root / "notes.txt").write_text("mine\n")                 # untracked
        self.press(self.a)
        self.read()
        self.assertEqual(git(self.root, "log", "-1", "--format=%s").strip(),
                         f"chore(backlog): factory: {self.a} Q1 answered, now at build")
        self.assertEqual(sorted(git(self.root, "show", "--name-only", "--format=",
                                    "HEAD").split()),
                         ["docs/backlog/factory/precedents.json",
                          "docs/backlog/product-backlog.json"])
        self.assertEqual(sorted(git(self.root, "status", "--porcelain").splitlines()),
                         ["?? notes.txt", "M  src/a.py"])

    def test_a_crash_between_the_save_and_the_commit_is_committed_next_time(self):
        self.press(self.a)
        with mock.patch.object(telegram, "_commit"), \
                mock.patch.object(telegram, "_store_offset",
                                  side_effect=machine.QueueBusy("busy")):
            self.assertEqual(self.read()["error"], "io")
        self.assertEqual(git(self.root, "log", "-1", "--format=%s").strip(), "base")
        self.assertEqual(self.read(), {"handled": 1, "error": None})   # already answered
        self.assertEqual(self.acks(), ["Answered: Option b", "already answered"])
        self.assertNotEqual(git(self.root, "log", "-1", "--format=%s").strip(), "base")
        self.assertEqual(git(self.root, "status", "--porcelain").strip(), "")

    def test_a_refused_commit_leaves_the_answer_and_one_event(self):
        hook = self.root / ".git" / "hooks" / "pre-commit"
        hook.parent.mkdir(parents=True, exist_ok=True)
        hook.write_text("#!/bin/sh\necho 'lint: refused' >&2\nexit 1\n")
        hook.chmod(0o755)
        self.press(self.a)
        self.assertEqual(self.read(), {"handled": 1, "error": None})
        self.assertEqual(self.decision(self.a)["answer"]["via"], "telegram")
        self.assertEqual(git(self.root, "log", "-1", "--format=%s").strip(), "base")
        failed = self.logged(None, "commit-failed")
        self.assertEqual(len(failed), 1)
        self.assertIn("lint: refused", failed[0]["reason"])
        self.assertEqual(self.acks(), ["Answered: Option b"])


class StopCommandTest(Reader):
    def test_stop_stops_every_factory_on_the_computer(self):
        other = self.project("other")
        bare = self.project("bare", folder=False)
        self.fake.push_message(4242, 4242, "/stop")
        self.assertEqual(self.read(), {"handled": 1, "error": None})
        self.assertEqual(store.machine_stopped(), {"at": store.iso(NOW), "by": "telegram"})
        for path in (self.path, other, bare):
            self.assertTrue(store.stopped(path)["everywhere"])
        for path in (self.path, other):
            self.assertEqual([e["type"] for e in self.logged(path)], ["telegram-stop"])
        self.assertFalse((bare.parent / "factory").exists())            # nothing created
        self.assertEqual([m["text"] for m in self.fake.sent], [STOPPED])
        self.assertEqual(self.fake.sent[0]["chat_id"], 4242)
        self.assertNotIn("parse_mode", self.fake.sent[0])

    def test_stop_with_the_bots_name(self):
        self.fake.push_message(4242, 4242, "/stop@factory_test_bot")
        self.read()
        self.assertIsNotNone(store.machine_stopped())

    def test_stop_in_any_case_with_words_after_it_or_the_bots_name(self):
        for text in ("/Stop", "/STOP", "/stop now", "/stop@factory_test_bot",
                     "/STOP@Factory_Test_Bot please", "  /stop  "):
            with self.subTest(text=text):
                store.clear_machine_stop()
                self.fake.push_message(4242, 4242, text)
                self.read()
                self.assertIsNotNone(store.machine_stopped())

    def test_a_longer_command_or_another_bots_stop_is_not_a_stop(self):
        for text in ("/stopx", "/STOPX now", "/stop@other", "/Stop@another_bot now",
                     "/stop@", "please /stop"):
            self.fake.push_message(4242, 4242, text)
        self.assertEqual(self.read(), {"handled": 6, "error": None})
        self.assertIsNone(store.machine_stopped())
        self.assertEqual(self.fake.sent, [])

    def test_the_stop_is_set_before_the_reply(self):
        self.fake.fail_next("sendMessage", 401, "Unauthorized")
        self.fake.push_message(4242, 4242, "/stop")
        self.assertEqual(self.read(), {"handled": 1, "error": "unauthorized"})
        self.assertIsNotNone(store.machine_stopped())
        self.assertEqual(self.read(), {"handled": 0, "error": None})   # passed already
        self.assertEqual(self.fake.sent, [])

    def test_a_stop_whose_reply_failed_is_not_applied_again_after_a_resume(self):
        real = telegram.call

        def calling(secret_, method, params=None, timeout=10):
            if method == "sendMessage":
                raise telegram.TelegramError("network", "URLError: down")
            return real(secret_, method, params, timeout=timeout)

        self.fake.push_message(4242, 4242, "/stop")
        with mock.patch.object(telegram, "call", side_effect=calling):
            self.assertEqual(self.read()["error"], "network")
        self.assertIsNotNone(store.machine_stopped())
        self.assertTrue(store.clear_machine_stop())                     # factory resume
        self.assertEqual(self.read(), {"handled": 0, "error": None})
        self.assertIsNone(store.machine_stopped())
        self.assertEqual(len(self.logged(None, "telegram-stop")), 1)

    def test_a_stop_behind_a_press_is_applied_before_the_press(self):
        a = self.put()
        self.press(a)
        self.fake.push_message(4242, 4242, "/stop")
        self.fake.fail_next("answerCallbackQuery", 401, "Unauthorized")
        self.assertEqual(self.read(), {"handled": 0, "error": "unauthorized"})
        self.assertIsNotNone(store.machine_stopped())                  # in the same read
        self.assertEqual(self.fake.sent[1:], [])                        # no reply yet
        self.assertEqual(self.read(), {"handled": 2, "error": None})   # the press again
        self.assertEqual([m["text"] for m in self.fake.sent[1:]], [STOPPED])
        self.assertEqual(len(self.logged(None, "telegram-stop")), 1)   # applied once

    def test_a_press_that_cannot_be_saved_never_holds_up_a_stop(self):
        a = self.put()
        self.press(a)
        self.fake.push_message(4242, 4242, "/stop")
        err = io.StringIO()
        with mock.patch.object(core, "save", side_effect=OSError(errno.ENOSPC, "No space")), \
                redirect_stderr(err):
            self.assertEqual(self.read(), {"handled": 2, "error": None})
        self.assertIsNotNone(store.machine_stopped())
        self.assertNotIn("answer", self.decision(a))
        self.assertEqual(self.acks(), [TRY_AGAIN])
        self.assertEqual(self.fake.edits, [])                           # it keeps its buttons
        self.assertEqual(err.getvalue(),
                         f"factory telegram: an answer to {a} could not be saved (OSError)\n")

    def test_a_press_that_cannot_be_saved_is_passed_for_a_later_stop(self):
        a = self.put()
        self.press(a)
        with mock.patch.object(core, "save", side_effect=OSError(errno.ENOSPC, "No space")), \
                redirect_stderr(io.StringIO()):
            self.assertEqual(self.read(), {"handled": 1, "error": None})
            self.fake.push_message(4242, 4242, "/stop")
            self.assertEqual(self.read(), {"handled": 1, "error": None})
        self.assertIsNotNone(store.machine_stopped())
        self.assertEqual(self.acks(), [TRY_AGAIN])

    def test_on_a_heartbeat_a_fresh_stop_ends_the_read_before_the_rest(self):
        a = self.put()
        self.press(a)
        self.fake.push_message(4242, 4242, "/stop")
        found = telegram.read_once(NOW, end_on_stop=True)
        self.assertEqual(found, {"handled": 0, "error": None, "stopped": True})
        self.assertIsNotNone(store.machine_stopped())
        self.assertNotIn("answer", self.decision(a))       # the press waits
        self.assertEqual(self.fake.answers, [])
        self.assertEqual(self.fake.sent[1:], [])            # no reply yet
        self.assertIsNone(telegram.load_reader_state()["offset"])   # nothing confirmed
        self.assertEqual(self.read(), {"handled": 2, "error": None})
        self.assertEqual(self.decision(a)["answer"]["option"], "b")
        self.assertEqual([m["text"] for m in self.fake.sent[1:]], [STOPPED])
        self.assertEqual(len(self.logged(None, "telegram-stop")), 1)

    def test_a_stop_already_set_does_not_end_the_read_early(self):
        store.set_machine_stop("cli", NOW)
        a = self.put()
        self.press(a)
        self.fake.push_message(4242, 4242, "/stop")
        self.assertEqual(telegram.read_once(NOW, end_on_stop=True),
                         {"handled": 2, "error": None})
        self.assertEqual(self.decision(a)["answer"]["option"], "b")

    def test_a_stop_applied_earlier_replies_only_while_the_stop_is_set(self):
        a = self.put()
        self.press(a)
        self.fake.push_message(4242, 4242, "/stop")
        self.fake.fail_next("answerCallbackQuery", 401, "Unauthorized")
        self.assertEqual(self.read(), {"handled": 0, "error": "unauthorized"})
        self.assertIsNotNone(store.machine_stopped())
        self.assertTrue(store.clear_machine_stop())                     # factory resume
        self.assertEqual(self.read(), {"handled": 2, "error": None})
        self.assertIsNone(store.machine_stopped())                      # not applied again
        self.assertEqual(self.fake.sent[1:], [])                        # and no false reply
        self.assertEqual(len(self.logged(None, "telegram-stop")), 1)

    def test_a_state_write_that_fails_after_the_stop_applies_it_again(self):
        self.fake.push_message(4242, 4242, "/stop")
        real = telegram.update_reader_state
        calls = []

        def updating(change):
            calls.append(1)
            if len(calls) == 1:
                raise OSError(errno.ENOSPC, "No space")
            return real(change)

        with mock.patch.object(telegram, "update_reader_state", side_effect=updating):
            self.assertEqual(self.read(), {"handled": 0, "error": "io"})
        self.assertIsNotNone(store.machine_stopped())
        self.assertEqual(telegram.load_reader_state()["stopsApplied"], {})
        self.assertTrue(store.clear_machine_stop())
        self.assertEqual(self.read(), {"handled": 1, "error": None})
        self.assertIsNotNone(store.machine_stopped())                   # applied again
        self.assertEqual(len(self.logged(None, "telegram-stop")), 2)
        self.assertEqual([m["text"] for m in self.fake.sent], [STOPPED])

    def test_other_messages_do_nothing(self):
        for text in ("/stop@another_bot", "stop", "/start", "hello", "/stopped"):
            self.fake.push_message(4242, 4242, text)
        self.fake.push_message(999, 999, "/stop")
        self.assertEqual(self.read(), {"handled": 6, "error": None})
        self.assertIsNone(store.machine_stopped())
        self.assertEqual((self.fake.sent, self.logged()), ([], []))


class ReadAtTest(Reader):
    """readAt: when a read last completed, written at most once a minute
    through the reader state's own update, the offset left alone."""

    def test_a_clean_read_notes_the_time_at_most_once_a_minute(self):
        self.assertIsNone(telegram.load_reader_state()["readAt"])
        self.assertEqual(self.read(), {"handled": 0, "error": None})
        self.assertEqual(telegram.load_reader_state()["readAt"], store.iso(NOW))
        with mock.patch.object(telegram, "update_reader_state",
                               side_effect=AssertionError("written")):
            self.read(NOW + timedelta(seconds=59))          # nothing to write yet
        self.read(NOW + timedelta(seconds=61))
        self.assertEqual(telegram.load_reader_state()["readAt"],
                         store.iso(NOW + timedelta(seconds=61)))

    def test_the_offset_is_left_alone(self):
        a = self.put()
        self.press(a)
        self.read()
        state = telegram.load_reader_state()
        self.assertEqual(state["readAt"], store.iso(NOW))
        offset, at = state["offset"], state["offsetAt"]
        self.read(NOW + timedelta(minutes=5))
        state = telegram.load_reader_state()
        self.assertEqual((state["offset"], state["offsetAt"]), (offset, at))
        self.assertEqual(state["readAt"], store.iso(NOW + timedelta(minutes=5)))

    def test_a_failed_read_notes_nothing(self):
        self.fake.fail_next("getUpdates", 500, "Internal Server Error")
        self.assertEqual(self.read()["error"], "other")
        self.assertIsNone(telegram.load_reader_state()["readAt"])

    def test_a_state_that_cannot_be_written_changes_nothing_of_the_read(self):
        with mock.patch.object(telegram, "update_reader_state",
                               side_effect=OSError("read-only")):
            self.assertEqual(self.read(), {"handled": 0, "error": None})

    def test_the_silence_in_words(self):
        quiet = telegram.READER_QUIET
        self.assertIsNone(telegram.read_silence(store.iso(NOW), NOW + quiet
                                                - timedelta(seconds=1), quiet, True))
        self.assertEqual(telegram.read_silence(store.iso(NOW), NOW + timedelta(minutes=20),
                                               quiet, True), 20)
        self.assertEqual(telegram.read_silence(None, NOW, quiet, True), "never")
        self.assertIsNone(telegram.read_silence(None, NOW, quiet, False))
        self.assertEqual(telegram.silence_words(20), "no read for 20 minutes")
        self.assertEqual(telegram.silence_words("never"), "no read yet")


class ReadTest(Reader):
    def test_the_offset_advances(self):
        a = self.put()
        self.press(a)
        self.assertEqual(self.read(), {"handled": 1, "error": None})
        self.assertEqual(self.read(), {"handled": 0, "error": None})
        self.assertEqual(telegram.load_reader_state()["offset"], 2)
        self.assertEqual(len(self.fake.answers), 1)

    def test_a_crash_before_the_offset_is_stored_handles_the_press_again_harmlessly(self):
        a = self.put()
        self.press(a)
        with mock.patch.object(telegram, "update_reader_state",
                               side_effect=machine.QueueBusy("busy")):
            self.assertEqual(self.read()["error"], "io")
        answer = self.decision(a)["answer"]
        self.assertEqual(self.read(), {"handled": 1, "error": None})
        self.assertEqual(self.decision(a)["answer"], answer)
        self.assertEqual(self.acks(), ["Answered: Option b", "already answered"])
        kept = json.loads((self.path.parent / "factory" / "precedents.json").read_text())
        self.assertEqual(len(kept["precedents"]), 1)
        self.assertTrue(self.fake.edits[-1]["text"].endswith(
            "Already answered: Option b. The build does b."))

    def test_the_request(self):
        seen = []
        real = telegram.call

        def calling(secret_, method, params=None, timeout=10):
            seen.append((method, params, timeout))
            return real(secret_, method, params, timeout=timeout)

        telegram.update_reader_state(lambda state: state.update(offset=7,
                                                                offsetAt=store.iso(NOW)))
        with mock.patch.object(telegram, "call", side_effect=calling):
            self.read(wait=0)
            self.read(wait=50)
            telegram.read_once(NOW, timeout=3)
        self.assertEqual(seen, [
            ("getUpdates", {"offset": 7, "timeout": 0,
                            "allowed_updates": ["message", "callback_query"]}, 10),
            ("getUpdates", {"offset": 7, "timeout": 50,
                            "allowed_updates": ["message", "callback_query"]}, 60),
            ("getUpdates", {"offset": 7, "timeout": 0,
                            "allowed_updates": ["message", "callback_query"]}, 3)])

    def updates_with_ids(self, *ids):
        """Patch getUpdates to answer messages with these update ids, and
        record what it was asked."""
        asked = []

        def calling(secret_, method, params=None, timeout=10):
            if method == "getUpdates":
                asked.append(dict(params))
                return [{"update_id": i, "message": {"message_id": i, "from": {"id": 4242},
                                                     "chat": {"id": 4242}, "text": "hello"}}
                        for i in ids]
            raise AssertionError(method)

        return asked, mock.patch.object(telegram, "call", side_effect=calling)

    def test_a_stale_offset_is_not_sent_and_a_lower_id_replaces_it(self):
        old = store.iso(NOW - timedelta(hours=48))
        telegram.update_reader_state(lambda state: state.update(offset=900, offsetAt=old))
        asked, patch = self.updates_with_ids(12)
        with patch:
            self.assertEqual(self.read(), {"handled": 1, "error": None})
        self.assertNotIn("offset", asked[0])
        state = telegram.load_reader_state()
        self.assertEqual((state["offset"], state["offsetAt"]), (13, store.iso(NOW)))

    def test_an_offset_time_ahead_of_the_clock_is_stale(self):
        for minutes, sent in ((6, False), (4, True)):
            with self.subTest(minutes=minutes):
                ahead = store.iso(NOW + timedelta(minutes=minutes))
                telegram.update_reader_state(
                    lambda state: state.update(offset=900, offsetAt=ahead))
                asked, patch = self.updates_with_ids()
                with patch:
                    self.read()
                self.assertEqual("offset" in asked[0], sent)

    def test_an_offset_without_its_time_is_stale(self):
        telegram.update_reader_state(lambda state: state.update(offset=900))
        asked, patch = self.updates_with_ids()
        with patch:
            self.read()
        self.assertNotIn("offset", asked[0])

    def test_a_fresh_offset_is_sent_and_never_lowered(self):
        recent = store.iso(NOW - timedelta(hours=47))
        telegram.update_reader_state(lambda state: state.update(offset=900, offsetAt=recent))
        asked, patch = self.updates_with_ids(12)
        with patch:
            self.assertEqual(self.read(), {"handled": 1, "error": None})
        self.assertEqual(asked[0]["offset"], 900)
        state = telegram.load_reader_state()
        self.assertEqual((state["offset"], state["offsetAt"]), (900, recent))
        asked, patch = self.updates_with_ids(950)
        with patch:
            self.read()
        state = telegram.load_reader_state()
        self.assertEqual((state["offset"], state["offsetAt"]), (951, store.iso(NOW)))

    def test_a_second_reader_is_refused(self):
        self.fake.push_message(4242, 4242, "/stop")
        with telegram.reader_lock() as held:
            self.assertTrue(held)
            self.assertEqual(self.read(), {"handled": 0, "error": "busy"})
        self.assertIsNone(store.machine_stopped())

    def test_not_set_up(self):
        telegram.secret_path().unlink()
        self.assertEqual(self.read(), {"handled": 0, "error": "not-set-up"})

    def test_errors_are_returned_never_raised(self):
        self.fake.conflict = True
        self.assertEqual(self.read(), {"handled": 0, "error": "conflict"})
        self.fake.conflict = False
        self.fake.fail_next("getUpdates", 429, "Too Many Requests: retry after 7", 7)
        self.assertEqual(self.read(), {"handled": 0, "error": "flood", "retryAfter": 7})
        self.fake.fail_next("getUpdates", 401, "Unauthorized")
        self.assertEqual(self.read(), {"handled": 0, "error": "unauthorized"})
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        telegram.save_secret(secret(api=f"http://127.0.0.1:{port}"))
        self.assertEqual(self.read(), {"handled": 0, "error": "network"})

    def test_a_reply_that_is_not_a_list(self):
        with mock.patch.object(telegram, "call", return_value={"x": 1}):
            self.assertEqual(self.read(), {"handled": 0, "error": "other"})

    def test_a_refused_acknowledgement_or_edit_is_swallowed(self):
        a = self.put()
        self.press(a)
        self.fake.fail_next("answerCallbackQuery", 400, "Bad Request: query is too old")
        self.fake.fail_next("editMessageText", 400, "Bad Request: message is not modified")
        self.assertEqual(self.read(), {"handled": 1, "error": None})
        self.assertEqual(self.decision(a)["answer"]["option"], "b")
        self.assertEqual(self.read(), {"handled": 0, "error": None})

    def test_an_unauthorized_acknowledgement_ends_the_read_without_moving_on(self):
        a = self.put()
        self.press(a)
        self.fake.fail_next("answerCallbackQuery", 401, "Unauthorized")
        self.assertEqual(self.read(), {"handled": 0, "error": "unauthorized"})
        self.assertEqual(self.decision(a)["answer"]["option"], "b")
        self.assertEqual(self.read(), {"handled": 1, "error": None})
        self.assertEqual(self.acks(), ["already answered"])

    def test_an_unexpected_failure_of_the_answer_is_acknowledged(self):
        a = self.put()
        self.press(a)
        err = io.StringIO()
        with mock.patch.object(decisions, "answer", side_effect=KeyError(f"{TOKEN} words")), \
                redirect_stderr(err):
            self.assertEqual(self.read(), {"handled": 1, "error": None})
        self.assertEqual(self.acks(), [telegram.NOT_SAVED])
        self.assertEqual(self.fake.edits, [])
        self.assertIn("KeyError", err.getvalue())
        self.assertNotIn(TOKEN, err.getvalue())
        self.assertNotIn("words", err.getvalue())

    def test_an_answer_whose_precedent_was_not_kept_stands(self):
        import factory_precedents as precedents
        a = self.put()
        self.press(a)
        with mock.patch.object(precedents, "add",
                               side_effect=core.BacklogError("the precedents file is full")):
            self.assertEqual(self.read(), {"handled": 1, "error": None})
        self.assertEqual(self.decision(a)["answer"]["option"], "b")
        self.assertEqual(len(self.acks()), 1)
        self.assertTrue(self.acks()[0].startswith("Answered: Option b. "), self.acks())
        self.assertIn("no precedent was kept", self.acks()[0])
        self.assertTrue(self.fake.edits[0]["text"].endswith(
            "Answered: Option b (by you, on Telegram)"))

    def test_one_poison_update_never_blocks_the_reader(self):
        a = self.put()
        self.press(a)
        self.press(a)
        real = telegram.handle
        calls = []

        def handling(secret_, update, now):
            calls.append(update["update_id"])
            if len(calls) == 1:
                raise KeyError(f"{TOKEN} secret text")
            return real(secret_, update, now)

        err = io.StringIO()
        with mock.patch.object(telegram, "handle", side_effect=handling), redirect_stderr(err):
            self.assertEqual(self.read(), {"handled": 2, "error": None})
        self.assertEqual(calls, [1, 2])
        self.assertEqual(self.decision(a)["answer"]["option"], "b")
        self.assertEqual(len(err.getvalue().strip().splitlines()), 1)
        self.assertIn("KeyError", err.getvalue())
        self.assertNotIn(TOKEN, err.getvalue())
        self.assertNotIn("secret text", err.getvalue())

    def test_malformed_updates_are_skipped(self):
        a = self.put()
        self.press(a)
        real = telegram.call

        def calling(secret_, method, params=None, timeout=10):
            found = real(secret_, method, params, timeout=timeout)
            if method == "getUpdates" and found:
                return [5, "x", None, {"update_id": "9"}, {"update_id": True},
                        {"update_id": -1}] + found
            return found

        with mock.patch.object(telegram, "call", side_effect=calling):
            self.assertEqual(self.read(), {"handled": 1, "error": None})
        self.assertEqual(self.decision(a)["answer"]["option"], "b")
        for update in (5, None, {"update_id": 3}, {"update_id": 3, "callback_query": 7},
                       {"update_id": 3, "message": {"from": "x"}}):
            self.assertIsNotNone(telegram.handle(self.secret, update, NOW))


class PollTest(Machine):
    """The reader job's loop, with its sleep and its reads injected."""

    def poll(self, results, **kw):
        """Run poll over scripted read results; returns (the sleeps, the read
        waits, stderr). It stops once every result is used."""
        results = list(results)
        sleeps, waits = [], []

        def read_once(now, wait=0):
            waits.append(wait)
            return results.pop(0)

        err = io.StringIO()
        with mock.patch.object(telegram, "read_once", side_effect=read_once), \
                redirect_stderr(err):
            telegram.poll(stop=lambda: not results, sleep=sleeps.append,
                          clock=lambda: NOW, **kw)
        return sleeps, waits, err.getvalue()

    def test_the_waits_for_each_error(self):
        ok = {"handled": 0, "error": None}
        sleeps, waits, _ = self.poll([
            {"handled": 0, "error": "busy"}, {"handled": 0, "error": "not-set-up"},
            {"handled": 0, "error": "conflict"},
            {"handled": 0, "error": "flood", "retryAfter": 7},
            {"handled": 0, "error": "network"}, {"handled": 0, "error": "network"},
            {"handled": 0, "error": "network"}, {"handled": 0, "error": "network"},
            {"handled": 0, "error": "network"}, {"handled": 0, "error": "network"},
            {"handled": 0, "error": "network"}, ok, {"handled": 0, "error": "network"},
            {"handled": 0, "error": "unauthorized"}, ok])
        self.assertEqual(sleeps, [5, 60, 30, 7, 5, 10, 20, 40, 80, 160, 300, 1, 5, 300, 1])
        self.assertEqual(set(waits), {50})

    def test_every_wait_is_at_least_a_second(self):
        sleeps, _, _ = self.poll([
            {"handled": 0, "error": "flood", "retryAfter": 0},
            {"handled": 0, "error": None},          # nothing handled: an empty or a bad batch
            {"handled": 2, "error": None}])         # work done: read again at once
        self.assertEqual(sleeps, [1, 1])

    def test_a_read_that_raises_never_ends_the_loop(self):
        results = [ValueError(f"{TOKEN} text"), {"handled": 1, "error": None}]
        sleeps = []

        def read_once(now, wait=0):
            found = results.pop(0)
            if isinstance(found, Exception):
                raise found
            return found

        err = io.StringIO()
        with mock.patch.object(telegram, "read_once", side_effect=read_once), \
                redirect_stderr(err):
            telegram.poll(stop=lambda: not results, sleep=sleeps.append, clock=lambda: NOW)
        self.assertEqual(sleeps, [60])
        self.assertEqual(len(err.getvalue().strip().splitlines()), 1)
        self.assertIn("ValueError", err.getvalue())
        self.assertNotIn(TOKEN, err.getvalue())
        self.assertNotIn("text", err.getvalue().replace("Telegram", ""))

    def test_a_read_that_raises_says_so_once_until_the_failure_changes(self):
        results = [ValueError("a"), ValueError("b"), TypeError("c"),
                   {"handled": 1, "error": None}, ValueError("d")]

        def read_once(now, wait=0):
            found = results.pop(0)
            if isinstance(found, Exception):
                raise found
            return found

        err = io.StringIO()
        with mock.patch.object(telegram, "read_once", side_effect=read_once), \
                redirect_stderr(err):
            telegram.poll(stop=lambda: not results, sleep=lambda s: None, clock=lambda: NOW)
        lines = err.getvalue().strip().splitlines()
        self.assertEqual(len(lines), 3, lines)      # a read that returns starts afresh
        self.assertIn("ValueError", lines[0])
        self.assertIn("TypeError", lines[1])
        self.assertIn("ValueError", lines[2])

    @requires_unix("a signal that ends the launcher")
    def test_a_sigterm_during_a_read_is_not_followed_by_a_sleep(self):
        before = signal.getsignal(signal.SIGTERM)

        def read_once(now, wait=0):
            os.kill(os.getpid(), signal.SIGTERM)     # not waiting: the read goes on
            return {"handled": 0, "error": "unauthorized"}

        with mock.patch.object(telegram, "read_once", side_effect=read_once), \
                redirect_stderr(io.StringIO()):
            telegram.poll(sleep=lambda s: self.fail(f"slept {s}"), clock=lambda: NOW)
        self.assertIs(signal.getsignal(signal.SIGTERM), before)

    def test_a_line_when_the_error_changes(self):
        _, _, err = self.poll([
            {"handled": 0, "error": "network"}, {"handled": 0, "error": "network"},
            {"handled": 0, "error": "conflict"}, {"handled": 1, "error": None},
            {"handled": 0, "error": None}])
        lines = err.strip().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn("network", lines[0])
        self.assertIn("conflict", lines[1])
        self.assertNotIn(TOKEN, err)

    def test_the_lock_is_free_while_there_is_no_secret(self):
        free = []

        def sleep(seconds):
            with telegram.reader_lock() as held:
                free.append((seconds, held))

        calls = []
        err = io.StringIO()
        with redirect_stderr(err):
            telegram.poll(stop=lambda: calls.append(1) or len(calls) > 2, sleep=sleep,
                          clock=lambda: NOW)
        self.assertEqual(free, [(60, True), (60, True)])
        self.assertEqual(err.getvalue(), "factory telegram: no bot is set up; looking again "
                                         "every 60 seconds\n")

    def test_the_reader_records_its_last_error_kind_when_it_changes(self):
        writes = []
        real = telegram.update_reader_state

        def updating(change):
            writes.append(1)
            return real(change)

        with mock.patch.object(telegram, "update_reader_state", side_effect=updating):
            self.poll([{"handled": 0, "error": "network"}, {"handled": 0, "error": "network"}])
        self.assertEqual(telegram.load_reader_state()["readerError"],
                         {"kind": "network", "at": store.iso(NOW)})
        self.assertEqual(len(writes), 1)
        self.poll([{"handled": 0, "error": "unauthorized"}])
        self.assertEqual(telegram.load_reader_state()["readerError"]["kind"], "unauthorized")
        self.poll([{"handled": 0, "error": "busy"}, {"handled": 0, "error": "not-set-up"}])
        self.assertEqual(telegram.load_reader_state()["readerError"]["kind"], "unauthorized")
        self.poll([{"handled": 0, "error": None}])
        self.assertIsNone(telegram.load_reader_state()["readerError"])

    def test_a_failure_to_record_the_error_never_ends_the_job(self):
        with mock.patch.object(telegram, "update_reader_state", side_effect=ValueError("x")):
            sleeps, waits, _ = self.poll([{"handled": 0, "error": "network"},
                                          {"handled": 0, "error": None}])
        self.assertEqual(len(waits), 2)

    def test_a_read_that_raises_is_recorded_by_its_type(self):
        def read_once(now, wait=0):
            raise ValueError("x")

        calls = []
        with mock.patch.object(telegram, "read_once", side_effect=read_once), \
                redirect_stderr(io.StringIO()):
            telegram.poll(stop=lambda: calls.append(1) or len(calls) > 1,
                          sleep=lambda s: None, clock=lambda: NOW)
        self.assertEqual(telegram.load_reader_state()["readerError"]["kind"], "ValueError")

    def test_it_ends_cleanly_after_twelve_hours(self):
        now = [NOW]

        def read_once(at, wait=0):
            now[0] += timedelta(hours=5)
            return {"handled": 1, "error": None}

        err = io.StringIO()
        reads = []

        def stop():                     # without the 12-hour end the test fails, not hangs
            reads.append(1)
            if len(reads) > 6:
                self.fail("poll did not end after 12 hours")
            return False

        with mock.patch.object(telegram, "read_once", side_effect=read_once) as read, \
                redirect_stderr(err):
            telegram.poll(stop=stop, sleep=lambda s: self.fail("slept"), clock=lambda: now[0])
        self.assertEqual(read.call_count, 3)
        self.assertIn("12 hours", err.getvalue())

    def test_stop_ends_it(self):
        sleeps, waits, _ = self.poll([])
        self.assertEqual((sleeps, waits), ([], []))

    @requires_unix("a signal that ends the launcher")
    def test_sigterm_ends_it_cleanly_and_the_old_handler_comes_back(self):
        before = signal.getsignal(signal.SIGTERM)
        seen = []

        def read_once(now, wait=0):
            seen.append(wait)
            return {"handled": 0, "error": "network"}

        def sleep(seconds):
            os.kill(os.getpid(), signal.SIGTERM)

        with mock.patch.object(telegram, "read_once", side_effect=read_once), \
                redirect_stderr(io.StringIO()):
            telegram.poll(sleep=sleep, clock=lambda: NOW)
        self.assertEqual(seen, [50])
        self.assertIs(signal.getsignal(signal.SIGTERM), before)

    @requires_unix("a signal that ends the launcher")
    def test_sigterm_during_the_long_poll_ends_it(self):
        telegram.save_secret(secret(api="http://127.0.0.1:9"))
        before = signal.getsignal(signal.SIGTERM)

        def calling(secret_, method, params=None, timeout=10):
            os.kill(os.getpid(), signal.SIGTERM)
            raise AssertionError("not interrupted")

        with mock.patch.object(telegram, "call", side_effect=calling):
            telegram.poll(sleep=lambda s: self.fail("slept"), clock=lambda: NOW)
        self.assertIs(signal.getsignal(signal.SIGTERM), before)
        with telegram.reader_lock() as held:        # released on the way out
            self.assertTrue(held)

    def test_outside_the_main_thread_no_handler_is_installed(self):
        before = signal.getsignal(signal.SIGTERM)
        done = []

        def run():
            results = [{"handled": 0, "error": None}]
            with mock.patch.object(telegram, "read_once",
                                   side_effect=lambda now, wait=0: results.pop(0)):
                telegram.poll(stop=lambda: not results, sleep=lambda s: None,
                              clock=lambda: NOW)
            done.append(True)

        thread = threading.Thread(target=run)
        thread.start()
        thread.join(timeout=10)
        self.assertEqual(done, [True])
        self.assertIs(signal.getsignal(signal.SIGTERM), before)


# ------------------------------------------- set-up, the live test, status ----

COMPLETE = "Set-up is complete. Decisions from the backlog factory will arrive here."
CONTROL = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029]")


class Clock:
    """An injected clock: each call returns the time and moves it on by
    `step` seconds; sleep() moves it on by the seconds asked."""

    def __init__(self, start=NOW, step=0):
        self.now, self.step = start, step

    def __call__(self):
        current = self.now
        self.now += timedelta(seconds=self.step)
        return current

    def sleep(self, seconds):
        self.now += timedelta(seconds=seconds)


def fake_run(calls, fail=()):
    def run(argv, **kwargs):
        calls.append(list(argv))
        code = 1 if argv[1] in fail else 0
        return subprocess.CompletedProcess(argv, code, "", "boom" if code else "")
    return run


class Operator(Fake):
    """A backlog, and scripted answers for the operator's terminal."""

    def setUp(self):
        super().setUp()
        self.path = self.base / "proj" / "docs" / "backlog" / "product-backlog.json"
        core.init(self.path)
        self.lines, self.prompts = [], []
        for name in ("SETUP_POLL_SECONDS", "PRESS_POLL_SECONDS", "TWO_READERS_POLL"):
            patcher = mock.patch.object(tsetup, name, 0)
            patcher.start()
            self.addCleanup(patcher.stop)

    def said(self):
        return "\n".join(self.lines + self.prompts)

    def assert_no_token(self, *more):
        for text in (self.said(),) + more:
            self.assertNotIn(TOKEN, text)
            self.assertNotIn(TOKEN.split(":")[1], text)


class SetupTest(Operator):
    """Set-up against the fake. What `later` queues is pushed once set-up
    says "Send any message"; what is pushed before set-up is old."""

    REPLACED = ("Decisions that were already sent will be sent again through the new bot on "
                "each project's next tick. The old bot's messages keep buttons that no longer "
                "do anything, and a /stop sent to the old bot does nothing.")
    DISCARDED = "older update{} discarded; press a decision's button again if you had just " \
                "pressed one"

    def setUp(self):
        super().setUp()
        self.coming, self.pushed = [], []

    def later(self, *args, **kw):
        self.coming.append((args, kw))

    def out(self, line):
        self.lines.append(line)
        if line.startswith("Send any message"):
            for args, kw in self.coming:
                self.pushed.append(self.fake.push_message(*args, **kw))
            self.coming = []

    def setup_bot(self, *answers, token=TOKEN, clock=None, isatty=True, wait=120,
                  secret_in=None, ask=None):
        answers = list(answers)

        def asking(prompt):
            self.prompts.append(prompt)
            return answers.pop(0)

        def reading(prompt):
            self.prompts.append(prompt)
            return token

        return tsetup.setup(self.path, ask=ask or asking, secret_in=secret_in or reading,
                            out=self.out, now=clock or Clock(step=1), wait_seconds=wait,
                            api=self.fake.api, isatty=lambda: isatty)

    def refused(self, *answers, **kw):
        with self.assertRaises(core.BacklogError) as ctx:
            self.setup_bot(*answers, **kw)
        self.assert_no_token(str(ctx.exception))
        return str(ctx.exception)

    def assert_nothing_saved(self):
        self.assertFalse(telegram.secret_path().exists())
        state = telegram.load_reader_state()
        self.assertEqual((state["offset"], state["projects"]), (None, {}))
        self.assertEqual(self.fake.sent, [])

    def test_a_confirmed_sender_is_stored_with_the_offset_and_the_project(self):
        self.later(4242, 5151, "hello", username="the_operator")
        self.assertTrue(self.setup_bot("y"))
        self.assertEqual(telegram.load_secret(), {
            "version": 1, "token": TOKEN, "senderId": 4242, "chatId": 5151,
            "botUsername": "factory_test_bot", "botId": 123456789, "api": self.fake.api})
        if os.name != "nt":             # Windows has no such mode
            self.assertEqual(stat.S_IMODE(telegram.secret_path().stat().st_mode), 0o600)
        state = telegram.load_reader_state()
        self.assertEqual(state["offset"], self.pushed[0] + 1)
        store.parse_iso(state["offsetAt"])                      # written beside it
        self.assertEqual(list(state["projects"]), [store.project_key(self.path)])
        self.assertEqual([(m["chat_id"], m["text"]) for m in self.fake.sent],
                         [(5151, COMPLETE)])
        said = self.said()
        self.assertIn("Send any message to @factory_test_bot now", said)
        self.assertIn("Operator (@the_operator), id 4242", said)
        self.assertEqual(self.prompts[-1], "Is this you? [y/N] ")
        for step in (f"factory telegram {self.path} install",
                     f"factory telegram {self.path} test", "notify.telegram"):
            self.assertIn(step, said)
        self.assertNotIn(self.REPLACED, said)
        self.assert_no_token(json.dumps(state))

    def test_the_stop_command_is_added_to_the_bots_menu(self):
        self.later(4242, 4242, "hello")
        self.assertTrue(self.setup_bot("y"))
        self.assertEqual(self.fake.commands, [{"commands": [
            {"command": "stop", "description": "Stop every factory on this computer"}]}])
        self.assertNotIn("could not be added", self.said())

    def test_a_menu_that_cannot_be_set_is_a_note(self):
        self.later(4242, 4242, "hello")
        self.fake.fail_next("setMyCommands", 400, "Bad Request: no\x1b[2J")
        self.assertTrue(self.setup_bot("y"))
        self.assertIsNotNone(telegram.load_secret())
        note = next(line for line in self.lines if "could not be added" in line)
        self.assertTrue(note.startswith("Note: /stop could not be added to the bot's menu "
                                        "(bad-request)"), note)
        self.assertTrue(note.endswith("typing /stop still works"), note)
        self.assertIsNone(CONTROL.search(note))
        self.assert_no_token()

    def silent(self, prompt):
        self.prompts.append(prompt)
        raise tsetup.NoAnswer(tsetup.NO_ANSWER)

    def test_no_answer_to_replace_it_changes_nothing(self):
        telegram.save_secret(dict(self.secret, botUsername="old_bot"))
        before = telegram.secret_path().read_bytes()
        self.assertEqual(self.refused(ask=self.silent),
                         "no answer within 10 minutes; nothing was saved")
        self.assertEqual(self.prompts, ["Replace it? [y/N] "])
        self.assertEqual(telegram.secret_path().read_bytes(), before)

    def test_no_answer_to_is_this_you_saves_nothing(self):
        self.later(4242, 4242, "hello")
        self.assertEqual(self.refused(ask=self.silent),
                         "no answer within 10 minutes; nothing was saved")
        self.assertEqual(self.prompts[-1], "Is this you? [y/N] ")
        self.assert_nothing_saved()

    @support.requires_unix("a terminal's line; keys are read one by one on Windows")
    def test_the_default_question_waits_ten_minutes_at_most(self):
        self.assertEqual(tsetup.ASK_SECONDS, 600)
        read_end, write_end = os.pipe()
        with os.fdopen(read_end) as stdin, os.fdopen(write_end, "w") as feed, \
                mock.patch.object(tsetup, "ASK_SECONDS", 0.05), \
                mock.patch.object(sys, "stdin", stdin), \
                mock.patch.object(sys, "stdout", io.StringIO()) as shown:
            with self.assertRaises(tsetup.NoAnswer) as ctx:
                tsetup.terminal_ask("Is this you? [y/N] ")
            self.assertEqual(str(ctx.exception), tsetup.NO_ANSWER)
            self.assertTrue(shown.getvalue().startswith("Is this you? [y/N] "))
            feed.write("y\n")
            feed.flush()
            self.assertEqual(tsetup.terminal_ask("Again? "), "y")
            feed.close()
            with self.assertRaises(EOFError):
                tsetup.terminal_ask("Once more? ")

    def test_no_token_within_ten_minutes_saves_nothing(self):
        telegram.save_secret(dict(self.secret, botUsername="old_bot"))
        before = telegram.secret_path().read_bytes()
        self.assertEqual(self.refused("y", secret_in=self.silent),
                         "no answer within 10 minutes; nothing was saved")
        self.assertEqual(self.prompts[-1], "Bot token (it is not shown as you type or paste): ")
        self.assertEqual(telegram.secret_path().read_bytes(), before)
        self.assertEqual(self.fake.sent, [])

    def test_the_token_prompt_is_bounded_by_default(self):
        # Set-up holds the reader's lock while it waits for the token: an
        # abandoned prompt must end. The default reader is terminal_secret.
        with mock.patch.object(tsetup, "terminal_secret",
                               side_effect=tsetup.NoAnswer(tsetup.NO_ANSWER)) as secret:
            with self.assertRaises(core.BacklogError) as ctx:
                tsetup.setup(self.path, ask=lambda prompt: "y", out=self.out,
                             now=Clock(step=1), api=self.fake.api, isatty=lambda: True)
        secret.assert_called_once_with("Bot token (it is not shown as you type or paste): ")
        self.assertEqual(str(ctx.exception), "no answer within 10 minutes; nothing was saved")
        self.assert_nothing_saved()

    @support.requires_unix("a terminal's line; keys are read one by one on Windows")
    def test_the_default_token_reader_waits_ten_minutes_at_most(self):
        read_end, write_end = os.pipe()
        with os.fdopen(read_end) as stdin, os.fdopen(write_end, "w") as feed, \
                mock.patch.object(tsetup, "ASK_SECONDS", 0.05), \
                mock.patch.object(sys, "stdin", stdin), \
                mock.patch.object(sys, "stdout", io.StringIO()) as shown:
            with self.assertRaises(tsetup.NoAnswer) as ctx:
                tsetup.terminal_secret("Bot token: ")
            self.assertEqual(str(ctx.exception), tsetup.NO_ANSWER)
            self.assertTrue(shown.getvalue().startswith("Bot token: "))
            feed.write(TOKEN + "\n")
            feed.flush()
            self.assertEqual(tsetup.terminal_secret("Bot token: "), TOKEN)
            self.assertNotIn(TOKEN, shown.getvalue())          # never shown
            feed.close()
            with self.assertRaises(EOFError):
                tsetup.terminal_secret("Bot token: ")

    @requires_unix("a terminal with its echo off")
    def test_the_token_reader_hides_what_is_typed_and_puts_the_echo_back(self):
        import pty
        import termios
        leader, follower = pty.openpty()
        try:
            with os.fdopen(follower, "r", closefd=False) as stdin, \
                    mock.patch.object(tsetup, "ASK_SECONDS", 0.05), \
                    mock.patch.object(sys, "stdin", stdin), \
                    mock.patch.object(sys, "stdout", io.StringIO()):
                seen = []
                real = termios.tcsetattr

                def watching(fd, when, attrs):
                    seen.append(bool(attrs[3] & termios.ECHO))
                    return real(fd, when, attrs)

                with mock.patch.object(termios, "tcsetattr", watching):
                    with self.assertRaises(tsetup.NoAnswer):
                        tsetup.terminal_secret("Bot token: ")
                self.assertEqual(seen, [False, True])          # off while waiting, then back
                self.assertTrue(termios.tcgetattr(follower)[3] & termios.ECHO)
        finally:
            os.close(leader)
            os.close(follower)

    def test_the_next_steps_name_test_before_install(self):
        self.later(4242, 4242, "hello")
        self.setup_bot("y")
        test = next(i for i, line in enumerate(self.lines) if line.endswith(" test"))
        install = next(i for i, line in enumerate(self.lines) if line.endswith(" install"))
        self.assertLess(test, install)

    def test_the_token_is_read_without_showing_it(self):
        self.later(4242, 4242, "hello")
        self.setup_bot("y")
        self.assertIn("not shown", self.prompts[0])
        self.assert_no_token()

    def test_no_saves_nothing_and_says_so(self):
        self.later(4242, 4242, "hello")
        self.assertFalse(self.setup_bot("n"))
        self.assert_nothing_saved()
        self.assertIn("Nothing was saved", self.said())

    def test_a_token_that_does_not_look_like_one_is_refused_before_any_call(self):
        for token in ("not a token!", "123:short_but_fine_chars", "abc:" + "A" * 35,
                      "123456789:" + "A" * 29):
            with self.subTest(token=token):
                with mock.patch.object(telegram, "call", side_effect=AssertionError("called")):
                    why = self.refused(token=token)
                self.assertIn("that does not look like a bot token", why)
                self.assertNotIn(token, why + self.said())
        self.assert_nothing_saved()

    def test_a_token_telegram_refuses(self):
        wrong = "999:" + "W" * 35
        why = self.refused(token=wrong)
        self.assertIn("not accepted", why)
        self.assertNotIn(wrong, why + self.said())
        self.assert_nothing_saved()

    def test_a_token_telegram_does_not_know_is_not_a_network_trouble(self):
        self.fake.fail_next("getMe", 404, "Not Found")
        why = self.refused()
        self.assertIn("Telegram did not accept that token", why)
        self.assertNotIn("could not be reached", why)

    def test_nobody_writes_in_time(self):
        why = self.refused(clock=Clock(step=30))
        self.assertIn("nobody wrote to @factory_test_bot within 120 seconds", why)
        self.assertIn("nothing was saved", why)
        self.assert_nothing_saved()

    def test_refused_while_the_reader_lock_is_held(self):
        with telegram.reader_lock() as held:
            self.assertTrue(held)
            why = self.refused()
        self.assertTrue(why.startswith(
            f"the reader job is running: run `factory telegram {self.path} uninstall` first"),
            why)
        self.assertEqual(self.prompts, [])

    def test_the_lock_is_held_for_the_whole_set_up(self):
        held = []
        self.later(4242, 4242, "hello")

        def ask(prompt):
            with telegram.reader_lock() as free:
                held.append(free)
            return "y"

        self.setup_bot(ask=ask)
        self.assertEqual(held, [False])

    def test_refused_outside_a_terminal(self):
        why = self.refused(isatty=False)
        self.assertIn("your own terminal", why)
        self.assertEqual(self.prompts, [])

    def test_refused_for_a_backlog_that_is_not_there(self):
        self.path = self.base / "gone" / "docs" / "backlog" / "product-backlog.json"
        why = self.refused()
        self.assertIn("no backlog at", why)

    def test_a_bot_already_set_up_is_replaced_only_when_asked(self):
        telegram.save_secret(secret(api=self.fake.api, botUsername="old_bot", botId=777))
        self.assertFalse(self.setup_bot("n"))
        self.assertIn("@old_bot", self.said())
        self.assertEqual(self.prompts, ["Replace it? [y/N] "])
        self.assertEqual(telegram.load_secret()["botUsername"], "old_bot")
        self.later(4242, 4242, "hello")
        self.assertTrue(self.setup_bot("y", "y"))
        self.assertEqual(telegram.load_secret()["botUsername"], "factory_test_bot")

    def test_what_was_queued_before_set_up_is_old_whatever_the_clocks_say(self):
        self.fake.push_message(1111, 1111, "old, but dated in the future",
                               date=(NOW + timedelta(hours=1)).timestamp())
        self.later(2222, -100, "in a group", chat_type="group")
        self.later(3333, 3333, "dated an hour ago by a slow clock",
                   date=(NOW - timedelta(hours=1)).timestamp())
        self.assertTrue(self.setup_bot("y"))
        said = self.said()
        self.assertIn("id 3333", said)
        self.assertNotIn("1111", said)
        self.assertNotIn("2222", said)
        group = [line for line in self.lines if line.startswith("A message came from a group")]
        self.assertEqual(len(group), 1)
        self.assertIn("private chat", group[0])
        self.assertEqual(telegram.load_reader_state()["offset"], 4)
        self.assertEqual(telegram.load_secret()["senderId"], 3333)

    def test_more_than_one_batch_is_drained(self):
        real = telegram.call
        drains = []

        def calling(secret_, method, params=None, timeout=10):
            if method == "getUpdates" and not any(l.startswith("Send any") for l in self.lines):
                drains.append(dict(params))
                if len(drains) == 1:
                    return [{"update_id": 0, "message": {"date": 1}}]
            return real(secret_, method, params, timeout=timeout)

        self.later(4242, 4242, "hello")
        with mock.patch.object(telegram, "call", side_effect=calling):
            self.assertTrue(self.setup_bot("y"))
        self.assertEqual([d.get("offset") for d in drains], [None, 1])
        self.assertEqual([d["timeout"] for d in drains], [0, 0])

    def test_names_are_one_line_and_cut(self):
        self.later(4242, 4242, "hello", first_name="\x1b[31mEvil\u2028Name" + "x" * 100,
                   username="a\nb")
        self.setup_bot("n")
        shown = [line for line in self.lines if "id 4242" in line]
        self.assertEqual(len(shown), 1)
        self.assertIsNone(CONTROL.search(shown[0]))
        self.assertNotIn("x" * 64, shown[0])
        self.assertIn("x" * 50, shown[0])

    def test_the_secret_stays_when_the_bot_cannot_write_to_the_chat(self):
        self.later(4242, 4242, "hello")
        self.fake.fail_next("sendMessage", 403, "Forbidden: bot was blocked by the user")
        self.assertTrue(self.setup_bot("y"))
        self.assertIsNotNone(telegram.load_secret())
        self.assertIn("could not write to the chat", self.said())
        self.assertIn("Forbidden: bot was blocked by the user", self.said())

    def test_a_new_bot_replaces_the_old_offset_and_stops(self):
        telegram.update_reader_state(lambda state: state.update(
            offset=900, offsetAt=store.iso(NOW), stopsApplied={"899": store.iso(NOW)}))
        self.later(4242, 4242, "hello")
        self.setup_bot("y")
        state = telegram.load_reader_state()
        self.assertEqual((state["offset"], state["stopsApplied"]), (self.pushed[0] + 1, {}))

    def measured_before(self):
        telegram.update_reader_state(lambda state: state.update(
            measured={"date": "2026-12-18", "at": "x", "checks": []},
            test={"nonce": "abc", "button": 1, "at": "x"}))

    def test_another_bot_forgets_the_old_bots_facts_and_says_what_is_sent_again(self):
        telegram.save_secret(secret(api=self.fake.api, botUsername="old_bot", botId=777))
        self.measured_before()
        self.later(4242, 4242, "hello")
        self.assertTrue(self.setup_bot("y", "y"))
        state = telegram.load_reader_state()
        self.assertEqual((state["measured"], state["test"]), (None, None))
        self.assertIn(self.REPLACED, self.lines)

    def test_a_bot_whose_id_was_not_known_counts_as_another_but_says_nothing(self):
        telegram.save_secret(secret(api=self.fake.api))           # no botId
        self.measured_before()
        self.later(4242, 4242, "hello")
        self.setup_bot("y", "y")
        self.assertIsNone(telegram.load_reader_state()["measured"])
        self.assertNotIn(self.REPLACED, self.lines)

    def test_set_up_forgets_the_readers_error(self):
        telegram.update_reader_state(lambda state: state.update(
            readerError={"kind": "unauthorized", "at": store.iso(NOW)}))
        self.later(4242, 4242, "hello")
        self.setup_bot("y")
        self.assertIsNone(telegram.load_reader_state()["readerError"])

    def test_the_same_bot_applies_the_operators_waiting_stop_and_counts_the_rest(self):
        telegram.save_secret(secret(api=self.fake.api, botId=123456789))
        self.fake.push_message(4242, 4242, "/stop")
        self.fake.push_message(4242, 4242, "an old note")
        self.fake.push_message(5555, 5555, "/stop")           # not the operator's
        self.later(4242, 4242, "hello")
        self.assertTrue(self.setup_bot("y", "y"))
        self.assertEqual(store.machine_stopped()["by"], "telegram")
        self.assertIn("2 " + self.DISCARDED.format("s were"), self.lines)

    def test_one_discarded_update_is_said_in_the_singular(self):
        telegram.save_secret(secret(api=self.fake.api, botId=123456789))
        self.fake.push_message(4242, 4242, "an old note")
        self.later(4242, 4242, "hello")
        self.setup_bot("y", "y")
        self.assertIn("1 " + self.DISCARDED.format(" was"), self.lines)
        self.assertIsNone(store.machine_stopped())

    def test_another_bot_applies_no_waiting_stop_and_counts_nothing(self):
        telegram.save_secret(secret(api=self.fake.api, botId=777))
        self.fake.push_message(4242, 4242, "/stop")
        self.later(4242, 4242, "hello")
        self.setup_bot("y", "y")
        self.assertIsNone(store.machine_stopped())
        self.assertFalse(any("discarded" in line for line in self.lines))

    def test_network_text_is_one_line(self):
        self.fake.fail_next("getUpdates", 409, "Conflict: \x1b[2Jforged\nline\u2028x")
        why = self.refused()
        self.assertIsNone(CONTROL.search(why), why)
        self.assertIn("Conflict:", why)

    def test_the_same_bot_set_up_again_keeps_its_facts(self):
        telegram.save_secret(secret(api=self.fake.api, botId=123456789))
        self.measured_before()
        self.later(4242, 4242, "hello")
        self.setup_bot("y", "y")
        self.assertIsNotNone(telegram.load_reader_state()["measured"])
        self.assertNotIn(self.REPLACED, self.lines)

    def test_a_secret_that_cannot_be_written_is_one_line(self):
        self.later(4242, 4242, "hello")
        with mock.patch.object(telegram, "save_secret",
                               side_effect=OSError(errno.EACCES, "Permission denied")):
            why = self.refused("y")
        self.assertIn("the secret could not be written", why)
        self.assertIn("Permission denied", why)
        self.assert_nothing_saved()

    def test_a_failure_to_read_updates_saves_nothing(self):
        self.fake.fail_next("getUpdates", 409,
                            "Conflict: can't use getUpdates method while webhook is active")
        why = self.refused()
        self.assertIn("conflict", why)
        self.assertIn("webhook is active", why)
        self.assert_nothing_saved()

    def test_ctrl_c_before_the_secret_saves_nothing(self):
        def interrupt(prompt):
            raise KeyboardInterrupt

        self.assertEqual(self.refused(secret_in=interrupt), "interrupted; nothing was saved")
        self.later(4242, 4242, "hello")
        self.assertEqual(self.refused(ask=interrupt), "interrupted; nothing was saved")
        self.assert_nothing_saved()

    def test_ctrl_c_after_the_secret_says_what_was_saved(self):
        self.later(4242, 4242, "hello")
        real = telegram.call

        def calling(secret_, method, params=None, timeout=10):
            if method == "sendMessage":
                raise KeyboardInterrupt
            return real(secret_, method, params, timeout=timeout)

        with mock.patch.object(telegram, "call", side_effect=calling):
            why = self.refused("y")
        self.assertTrue(why.startswith("interrupted; the secret"), why)
        self.assertIsNotNone(telegram.load_secret())
        self.assertIsNotNone(telegram.load_reader_state()["offset"])


class LiveTestTest(Operator):
    def setUp(self):
        super().setUp()
        telegram.save_secret(self.secret)
        self.pushed = []

    def message(self):
        """The test message: the one sent with two buttons."""
        for sent in self.fake.sent:
            rows = (sent.get("reply_markup") or {}).get("inline_keyboard") or []
            if len(rows) == 1 and len(rows[0]) == 2:
                return sent
        raise AssertionError("no test message was sent")

    def run_test(self, press=2, holder=False):
        clock = Clock()

        def sleep(seconds):
            clock.sleep(seconds)
            if press and not self.pushed and self.fake.sent:
                sent = self.message()
                data = sent["reply_markup"]["inline_keyboard"][0][press - 1]["callback_data"]
                self.pushed.append(data)
                if holder:                   # the reader job reads it and records it
                    nonce = data.split(":")[1]
                    telegram.update_reader_state(lambda state: state.update(
                        test={"nonce": nonce, "button": press, "at": store.iso(clock.now)}))
                else:
                    self.fake.push_press(4242, 4242, sent["message_id"], data)

        checks = tsetup.live_test(self.path, out=self.lines.append, wait_seconds=60,
                                  now=clock, sleep=sleep)
        self.assert_no_token(json.dumps(checks),
                             json.dumps(telegram.load_reader_state()["measured"]))
        return checks

    def by_name(self, checks):
        return {c["name"]: c for c in checks}

    def assert_tidied(self):
        """Every message the test sent is gone or shows the closing line."""
        for sent in self.fake.sent:
            shown = self.fake._messages.get((sent["chat_id"], sent["message_id"]))
            if shown is not None:
                self.assertEqual(shown["text"], tsetup.CLOSING)
                self.assertIsNone(shown["reply_markup"])

    def test_every_check_with_the_lock_free(self):
        checks = self.run_test()
        self.assertEqual([c["name"] for c in checks], list(tsetup.CHECKS))
        found = self.by_name(checks)
        self.assertEqual({c["name"]: c["ok"] for c in checks},
                         {name: True for name in tsetup.CHECKS})
        self.assertEqual(found["bot"]["detail"], "@factory_test_bot answered")
        self.assertEqual(found["button-64"]["detail"],
                         "a button whose data is 64 bytes was accepted")
        self.assertEqual(found["button-65"]["detail"],
                         "a button whose data is 65 bytes was refused: "
                         "Bad Request: BUTTON_DATA_INVALID")
        self.assertEqual(found["press"]["detail"],
                         "button 2 was pressed and acknowledged (read by this test)")
        self.assertTrue(found["edit-unchanged"]["detail"].startswith(
            "an edit that changes nothing was refused: Bad Request: message is not modified"))
        self.assertEqual(found["two-readers"]["detail"],
                         "two getUpdates at once: the first answered; the second answered")
        self.assertEqual([a["text"] for a in self.fake.answers], ["test ok"])
        self.assert_tidied()
        measured = telegram.load_reader_state()["measured"]
        self.assertEqual(measured, {"date": "2026-12-19", "at": store.iso(NOW),
                                    "checks": checks})
        self.assertNotIn("4242", json.dumps(measured))
        self.assertNotIn("4242", self.said())
        for check in checks:
            self.assertIn(f"ok   {check['name']}: {check['detail']}", self.lines)

    def test_the_button_data_is_the_readers(self):
        self.run_test()
        self.assertRegex(self.pushed[0], r"^t:[A-Za-z0-9]{1,32}:2$")

    def test_with_the_reader_job_holding_the_lock(self):
        with telegram.reader_lock() as held:
            self.assertTrue(held)
            checks = self.run_test(holder=True)
        found = self.by_name(checks)
        self.assertEqual(found["press"], {
            "name": "press", "ok": True,
            "detail": "button 2 was pressed (read by the reader job, which acknowledges it)"})
        self.assertEqual(found["two-readers"], {
            "name": "two-readers", "ok": None,
            "detail": "not run: another reader holds the lock"})
        self.assertTrue(all(c["ok"] for c in checks if c["name"] != "two-readers"))
        self.assertIn("--   two-readers: not run: another reader holds the lock", self.lines)
        self.assert_tidied()

    def test_nobody_presses_in_time(self):
        checks = self.by_name(self.run_test(press=None))
        self.assertEqual(checks["press"], {"name": "press", "ok": None,
                                           "detail": "nobody pressed a button within 60 seconds"})
        self.assertTrue(checks["edit"]["ok"])
        self.assert_tidied()

    def test_two_readers_at_once_when_the_service_refuses_the_second(self):
        self.fake.conflict_when_busy = True
        with mock.patch.object(tsetup, "TWO_READERS_POLL", 2):
            detail = self.by_name(self.run_test())["two-readers"]["detail"]
        self.assertEqual(detail.count("refused (conflict)"), 1, detail)
        self.assertEqual(detail.count("answered"), 1, detail)

    def test_a_failed_step_still_tidies_up(self):
        self.fake.fail_next("editMessageText", 400, "Bad Request: something odd")
        checks = self.by_name(self.run_test())
        self.assertEqual(checks["edit"], {"name": "edit", "ok": False,
                                          "detail": "the edit was refused: Bad Request: something odd"})
        self.assertEqual(checks["edit-unchanged"]["ok"], None)
        self.assertIn("FAIL edit: the edit was refused: Bad Request: something odd", self.lines)
        self.assert_tidied()

    def test_a_bot_that_does_not_answer(self):
        self.fake.fail_next("getMe", 401, "Unauthorized")
        checks = self.run_test()
        self.assertEqual(checks[0], {"name": "bot", "ok": False,
                                     "detail": "the bot did not answer (unauthorized): Unauthorized"})
        self.assertEqual({c["ok"] for c in checks[1:]}, {None})
        self.assertEqual(self.fake.sent, [])
        self.assertEqual(telegram.load_reader_state()["measured"]["checks"], checks)

    def test_ctrl_c_saves_nothing_and_tidies(self):
        def sleep(seconds):
            raise KeyboardInterrupt

        with self.assertRaises(core.BacklogError) as ctx:
            tsetup.live_test(self.path, out=self.lines.append, now=Clock(), sleep=sleep)
        self.assertEqual(str(ctx.exception), "interrupted; nothing was saved")
        self.assertIsNone(telegram.load_reader_state()["measured"])
        self.assertTrue(self.fake.sent)
        self.assert_tidied()

    def test_ctrl_c_while_tidying_is_one_line(self):
        real = telegram.call

        def calling(secret_, method, params=None, timeout=10):
            if method == "deleteMessage":
                raise KeyboardInterrupt
            return real(secret_, method, params, timeout=timeout)

        with mock.patch.object(telegram, "call", side_effect=calling), \
                self.assertRaises(core.BacklogError) as ctx:
            self.run_test()
        self.assertTrue(str(ctx.exception).startswith("interrupted while tidying up"),
                        str(ctx.exception))
        self.assertIsNone(telegram.load_reader_state()["measured"])

    def test_a_message_that_cannot_be_tidied_is_one_line(self):
        def calling(secret_, method, params=None, timeout=10):
            raise telegram.TelegramError("other", "odd\x1b[2J\nforged line")

        lines = []
        with mock.patch.object(telegram, "call", side_effect=calling):
            tsetup._tidy(self.secret, [(5, "close")], lines.append)
        self.assertEqual(len(lines), 1)
        self.assertIsNone(CONTROL.search(lines[0]), lines[0])

    def test_without_a_bot(self):
        telegram.secret_path().unlink()
        with self.assertRaises(core.BacklogError) as ctx:
            tsetup.live_test(self.path, out=self.lines.append, now=Clock(), sleep=lambda s: None)
        self.assertEqual(str(ctx.exception),
                         f"no bot is set up: run `factory telegram {self.path} setup` first")


class StatusTest(Operator):
    def lines_(self, **kw):
        kw.setdefault("run", fake_run([]))
        kw.setdefault("home", self.base / "home")
        return tsetup.status_lines(self.path, **kw)

    def test_nothing_set_up(self):
        self.assertEqual(self.lines_(), [
            f"bot: none is set up; run: factory telegram {self.path} setup",
            "reader job: not installed",
            "notify (this project): telegram off, detail full, quiet hours none, "
            "digest at 08:00 America/New_York",
            "last send error: none",
            "last read error: none",
            "reader error: none",
            "last read: never",
            f"measured: nothing yet; run: factory telegram {self.path} test"])

    def test_a_bot_its_secret_the_errors_and_the_measured_facts(self):
        telegram.save_secret(dict(self.secret, botUsername="factory_test_bot"))
        cfg = store.load_config(self.path)
        cfg["notify"]["telegram"] = "on"
        cfg["notify"]["quiet"] = [{"days": ["mon", "tue"], "start": "22:00", "end": "07:00",
                                   "tz": "Europe/London"}]
        store.save_config(self.path, cfg)
        state = store.load_state(self.path)
        state["notified"] = {"decisions": {}, "alerts": {},
                             "error": "sending to Telegram: flood\x1b[2J",
                             "readError": "reading Telegram: conflict",
                             "refused": {"BL-001:Q1": "x", "BL-002:Q1": "y"}}
        store.save_state(self.path, state)
        telegram.update_reader_state(lambda s: s.update(
            readerError={"kind": "unauthorized", "at": store.iso(NOW)}))
        import factory_install as install
        install.install_reader(run=fake_run([]), home=self.base / "home", backlog_path=self.path)
        checks = [{"name": "bot", "ok": True, "detail": "@factory_test_bot answered\x1b[2J"},
                  {"name": "press", "ok": None, "detail": "nobody pressed"},
                  {"name": "edit", "ok": False, "detail": "refused"}]
        telegram.update_reader_state(lambda s: s.update(
            measured={"date": "2026-12-19", "at": store.iso(NOW), "checks": checks},
            readAt=store.iso(NOW)))
        lines = self.lines_()
        self.assertEqual(lines, [
            "bot: @factory_test_bot",
            f"secret: {telegram.secret_path()}" + ("" if os.name == "nt" else ", mode 600"),
            "reader job: loaded",
            "notify (this project): telegram on, detail full, quiet hours "
            "22:00-07:00 Europe/London (mon, tue), digest at 08:00 America/New_York",
            "last send error: sending to Telegram: flood [2J",
            "refused sends: 2",
            "last read error: reading Telegram: conflict",
            "reader error: unauthorized since 2026-12-19T09:00:00Z",
            "last read: 2026-12-19T09:00:00Z",
            "measured on 2026-12-19:",
            "  ok   bot: @factory_test_bot answered [2J",
            "  --   press: nobody pressed",
            "  FAIL edit: refused"])
        text = "\n".join(lines)
        self.assertNotIn(TOKEN, text)
        self.assertNotIn("4242", text)

    def test_a_readers_error_is_ignored_while_no_reader_job_is_installed(self):
        telegram.update_reader_state(lambda s: s.update(
            readerError={"kind": "unauthorized", "at": store.iso(NOW)}))
        self.assertIn("reader error: none", self.lines_())

    @requires_unix("a file's mode")
    def test_a_secret_with_the_wrong_mode(self):
        telegram.save_secret(self.secret)
        os.chmod(telegram.secret_path(), 0o644)
        self.assertIn(f"secret: {telegram.secret_path()}, mode 644 (it must be 600: run "
                      f"chmod 600 on it)", self.lines_())

    def test_a_bot_name_from_the_file_is_one_line(self):
        telegram.save_secret(dict(self.secret, botUsername="evil\x1b]0;title\x07bot"))
        line = self.lines_()[0]
        self.assertIsNone(CONTROL.search(line))
        self.assertTrue(line.startswith("bot: @evil"))

    def test_a_backlog_that_is_not_there(self):
        self.path = self.base / "gone" / "docs" / "backlog" / "product-backlog.json"
        self.assertEqual(len(self.lines_()), 8)
        self.assertFalse(self.path.parent.exists())


if __name__ == "__main__":
    unittest.main()
