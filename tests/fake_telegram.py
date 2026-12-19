"""A local stand-in for the Telegram Bot API, for tests. Not a test module.

FakeTelegram() listens on 127.0.0.1, on a port the system picks, and answers
the methods the factory uses. Point a secret's "api" at `.api`. Call `.stop()`
in a clean-up, so that no thread or port outlives the test.

It records only what it accepted: `.sent` (every sendMessage, with the
message_id it was given), `.edits` (every editMessageText), `.answers`
(every answerCallbackQuery) and `.commands` (every setMyCommands). A request whose token is not the one the fake
was created with is answered 401 and recorded nowhere. Nothing is logged.

The limits are the ones Telegram documents: a message holds 1 to 4,096
characters, counted as UTF-16 code units (an emoji beyond U+FFFF is two), and
a button's callback_data 1 to 64 bytes.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# Shaped as BotFather gives one: digits, a colon, then at least 30 characters.
TOKEN = "123456789:AAH-fake_TOKEN-for-tests-only-0123"
BOT = {"id": 123456789, "is_bot": True, "first_name": "Factory", "username": "factory_test_bot"}
MESSAGE_MAX = 4096
BUTTON_MAX_BYTES = 64
LONG_POLL_MAX = 0.2               # getUpdates never waits longer than this
SECOND_POLL_MAX = 5               # conflict mode: the first poll waits this long for a second


class FakeTelegram:
    def __init__(self, token: str = TOKEN, bot=None):
        self.token = token
        self.bot = dict(bot or BOT)       # what getMe answers
        self.sent = []
        self.edits = []
        self.answers = []
        self.commands = []
        self.conflict = False
        # When set, a getUpdates that arrives while another one is waiting is
        # refused with 409, as Telegram is reported to do, and a getUpdates
        # with nothing to give waits (up to SECOND_POLL_MAX) until a second
        # one has arrived, so the two always meet.
        self.conflict_when_busy = False
        self._polling = 0
        self._polls_seen = 0
        self._updates = []
        self._next_update = 1
        self._next_message = 1
        self._messages = {}           # (chat_id, message_id) -> {"text", "reply_markup"}
        self._failures = {}           # method -> [(status, description, retry_after)]
        self._cond = threading.Condition()
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._server.daemon_threads = True
        self.api = f"http://127.0.0.1:{self._server.server_address[1]}"
        self._thread = threading.Thread(target=self._server.serve_forever,
                                        kwargs={"poll_interval": 0.05}, daemon=True)
        self._thread.start()

    # ------------------------------------------------------ the test's side ----

    def push_message(self, sender_id: int, chat_id: int, text: str, chat_type: str = "private",
                     date=None, first_name: str = "Operator", username=None) -> int:
        """Queue a message from `sender_id` in `chat_id`. Returns its update_id.
        `chat_type` is the chat's type ("private", "group" ...), `date` its
        time in seconds since the epoch (now by default)."""
        with self._cond:
            message_id = self._take_message_id()
            person = self._person(sender_id, first_name)
            if username is not None:
                person["username"] = username
            return self._push({"message": {
                "message_id": message_id, "from": person,
                "chat": {"id": chat_id, "type": chat_type},
                "date": int(time.time()) if date is None else int(date), "text": text}})

    def push_press(self, sender_id: int, chat_id: int, message_id: int, data: str) -> int:
        """Queue a press of a button carrying `data` on message `message_id`."""
        with self._cond:
            shown = self._messages.get((chat_id, message_id), {})
            update_id = self._next_update
            return self._push({"callback_query": {
                "id": f"cq-{update_id}", "from": self._person(sender_id),
                "message": {"message_id": message_id,
                            "chat": {"id": chat_id, "type": "private"},
                            "date": int(time.time()), "text": shown.get("text", "")},
                "chat_instance": "1", "data": data}})

    def fail_next(self, method: str, status: int, description: str, retry_after=None) -> None:
        """The next call of `method` fails with this status and description."""
        with self._cond:
            self._failures.setdefault(method, []).append((status, description, retry_after))

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)

    # ------------------------------------------------------------ internals ----

    @staticmethod
    def _person(user_id, first_name="Operator"):
        return {"id": user_id, "is_bot": False, "first_name": first_name}

    def _take_message_id(self) -> int:
        number = self._next_message
        self._next_message += 1
        return number

    def _push(self, update: dict) -> int:
        update["update_id"] = self._next_update
        self._next_update += 1
        self._updates.append(update)
        self._cond.notify_all()
        return update["update_id"]

    def _handler(self):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):          # the path holds the token
                pass

            def do_POST(self):
                self._send(*fake._answer(self.path, self._body()))

            def do_GET(self):                     # Telegram takes GET with a query too
                path, _, query = self.path.partition("?")
                params = {k: v[-1] for k, v in urllib.parse.parse_qs(query).items()}
                self._send(*fake._answer(path, params))

            def _send(self, status, body, headers):
                data = json.dumps(body).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                for name, value in headers.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(data)

            def _body(self):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                try:
                    params = json.loads(raw.decode("utf-8")) if raw else {}
                except ValueError:
                    params = None
                return params if isinstance(params, dict) else None

        return Handler

    def _answer(self, path: str, params):
        prefix = f"/bot{self.token}/"
        if not path.startswith(prefix):
            return 401, {"ok": False, "error_code": 401, "description": "Unauthorized"}, {}
        method = path[len(prefix):]
        if params is None:
            return self._error(400, "Bad Request: the body is not a JSON object")
        with self._cond:
            failures = self._failures.get(method)
            if failures:
                status, description, retry_after = failures.pop(0)
                headers = {"Location": path} if 300 <= status < 400 else {}
                body = {"ok": False, "error_code": status, "description": description}
                if retry_after is not None:
                    body["parameters"] = {"retry_after": retry_after}
                return status, body, headers
        handler = getattr(self, "_m_" + method, None)
        if handler is None:
            return self._error(404, "Not Found")
        return handler(params)

    @staticmethod
    def _ok(result):
        return 200, {"ok": True, "result": result}, {}

    @staticmethod
    def _error(status, description):
        return status, {"ok": False, "error_code": status, "description": description}, {}

    def _text_problem(self, params):
        text = params.get("text")
        if not isinstance(text, str) or not text:
            return "Bad Request: message text is empty"
        if len(text.encode("utf-16-le")) // 2 > MESSAGE_MAX:
            return "Bad Request: message is too long"
        markup = params.get("reply_markup")
        if markup is not None:
            rows = markup.get("inline_keyboard") if isinstance(markup, dict) else None
            if not isinstance(rows, list):
                return "Bad Request: can't parse reply keyboard markup JSON object"
            for row in rows:
                for button in row if isinstance(row, list) else [None]:
                    data = button.get("callback_data") if isinstance(button, dict) else None
                    if (not isinstance(data, str) or not data
                            or len(data.encode("utf-8")) > BUTTON_MAX_BYTES):
                        return "Bad Request: BUTTON_DATA_INVALID"
        return None

    def _m_getMe(self, params):
        return self._ok(dict(self.bot))

    def _m_getUpdates(self, params):
        offset = params.get("offset")
        wait = params.get("timeout") or 0
        wait = min(float(wait), LONG_POLL_MAX) if isinstance(wait, (int, float)) else 0
        with self._cond:
            self._polls_seen += 1
            self._cond.notify_all()
            if self.conflict or (self.conflict_when_busy and self._polling):
                return self._error(409, "Conflict: terminated by other getUpdates request; "
                                        "make sure that only one bot instance is running")
            if isinstance(offset, int) and not isinstance(offset, bool):
                self._updates = [u for u in self._updates if u["update_id"] >= offset]
            if not self._updates and wait > 0:
                self._polling += 1
                try:
                    if self.conflict_when_busy:
                        seen = self._polls_seen
                        self._cond.wait_for(lambda: self._polls_seen > seen, SECOND_POLL_MAX)
                    else:
                        self._cond.wait(wait)
                finally:
                    self._polling -= 1
            limit = params.get("limit") or 100
            return self._ok(list(self._updates[:limit]))

    def _m_sendMessage(self, params):
        problem = self._text_problem(params)
        if problem:
            return self._error(400, problem)
        chat_id = params.get("chat_id")
        if chat_id is None:
            return self._error(400, "Bad Request: chat_id is empty")
        with self._cond:
            message_id = self._take_message_id()
            self._messages[(chat_id, message_id)] = {
                "text": params["text"], "reply_markup": params.get("reply_markup")}
            self.sent.append(dict(params, message_id=message_id))
        return self._ok({"message_id": message_id, "date": int(time.time()),
                         "chat": {"id": chat_id, "type": "private"}, "text": params["text"]})

    def _m_editMessageText(self, params):
        problem = self._text_problem(params)
        if problem:
            return self._error(400, problem)
        key = (params.get("chat_id"), params.get("message_id"))
        with self._cond:
            shown = self._messages.get(key)
            if shown is None:
                return self._error(400, "Bad Request: message to edit not found")
            if (shown["text"] == params["text"]
                    and shown["reply_markup"] == params.get("reply_markup")):
                return self._error(400, "Bad Request: message is not modified: specified new "
                                        "message content and reply markup are exactly the "
                                        "same as a current content and reply markup of the "
                                        "message")
            shown.update(text=params["text"], reply_markup=params.get("reply_markup"))
            self.edits.append(dict(params))
        return self._ok({"message_id": key[1], "date": int(time.time()),
                         "chat": {"id": key[0], "type": "private"}, "text": params["text"]})

    def _m_answerCallbackQuery(self, params):
        if not isinstance(params.get("callback_query_id"), str):
            return self._error(400, "Bad Request: query is too old and response timeout "
                                    "expired or query ID is invalid")
        with self._cond:
            self.answers.append(dict(params))
        return self._ok(True)

    def _m_setMyCommands(self, params):
        commands = params.get("commands")
        if not (isinstance(commands, list) and all(
                isinstance(c, dict) and isinstance(c.get("command"), str)
                and isinstance(c.get("description"), str) for c in commands)):
            return self._error(400, "Bad Request: can't parse commands JSON object")
        with self._cond:
            self.commands.append(dict(params))
        return self._ok(True)

    def _m_deleteMessage(self, params):
        key = (params.get("chat_id"), params.get("message_id"))
        with self._cond:
            if self._messages.pop(key, None) is None:
                return self._error(400, "Bad Request: message to delete not found")
        return self._ok(True)
