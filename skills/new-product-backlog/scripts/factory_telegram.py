# skills/new-product-backlog/scripts/factory_telegram.py
"""Telegram, the second way to hear about and answer the factory's
decisions: the secret, a guarded client, the reader's lock and state, the
data a button carries, and the reader (handle, read_once, poll). Pure
stdlib (urllib).

Everything lives in the machine folder every factory on this computer
shares (factory_store.machine_dir):
  <machine dir>/telegram.json          the secret: the bot's token, the sender
                                       and the chat (mode 0600)
  <machine dir>/telegram-state.json    the reader's offset and the projects
  <machine dir>/telegram.lock          held by the one reader for its life
  <machine dir>/telegram-state.lock    held for milliseconds around the state

The token is a secret. It is never printed, logged, put in an event, an
exception text or an environment variable. The request address holds it, so
no error raised here carries the address: every failure becomes a
TelegramError whose description is scrubbed of the token, raised outside the
handler of the error it replaces, so nothing is chained to it.

While BACKLOG_FACTORY_NO_REAL_RUNS is set (every test sets it), `call`
refuses any address that is not on this computer, and while it is set with
no BACKLOG_FACTORY_MACHINE_DIR nothing here reads or writes the real machine
folder: the loads give nothing, the writes and the lock raise RuntimeError.
"""
from __future__ import annotations

import copy
import http.client
import json
import os
import re
import secrets
import signal
import stat
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

import compat
import core
import factory_machine as machine
import factory_store as store

try:
    import fcntl
except ImportError:              # not POSIX: the reader's lock is not enforced
    fcntl = None

SECRET_NAME = "telegram.json"
STATE_NAME = "telegram-state.json"
LOCK_NAME = "telegram.lock"
STATE_LOCK_NAME = "telegram-state.lock"
SECRET_VERSION = 1
DEFAULT_API = "https://api.telegram.org"
LOCAL_HOSTS = ("127.0.0.1", "localhost")
ERROR_KINDS = ("network", "unauthorized", "conflict", "flood", "bad-request", "other")
MAX_REPLY_BYTES = 1 << 20          # a reply over 1 MiB is refused, not read
DESCRIPTION_MAX = 300              # an error's description is cut to this
BUTTON_MAX_BYTES = 64              # Telegram's limit on a button's callback_data
OPTION_KEYS = ("a", "b", "c", "d")
_TOKEN_RE = re.compile(r"^[A-Za-z0-9:_-]+$")     # nothing that changes the address's path
_METHOD_RE = re.compile(r"^[A-Za-z]+$")
_HEX8_RE = re.compile(r"^[0-9a-f]{8}$")
# offset: the next update id to ask for; offsetAt: when it last moved;
# stopsApplied: {"<update id>": at} of the /stop updates already applied.
# readerError: {"kind", "at"} of the reader job's standing read error, else None.
# readAt: when a read last completed without an error (written at most once
# a READ_AT_EVERY), else None: a reader that has gone quiet shows.
EMPTY_READER_STATE = {"version": 1, "offset": None, "offsetAt": None, "projects": {},
                      "measured": None, "test": None, "stopsApplied": {}, "readerError": None,
                      "readAt": None}
READ_AT_EVERY = timedelta(minutes=1)
LINK_PREVIEW_OFF = {"is_disabled": True}    # every message and edit: nothing unfolds a link
SHOWN_METHODS = ("sendMessage", "editMessageText")


# ------------------------------------------------------------------ secret ----

def secret_path() -> Path:
    return store.machine_dir() / SECRET_NAME


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def looks_like_token(token) -> bool:
    """Whether `token` has the token's shape as the client takes it: ASCII
    letters, digits, colon, underscore and hyphen, nothing that would change
    the request address."""
    return isinstance(token, str) and bool(_TOKEN_RE.fullmatch(token)) and token.isascii()


def _clean_secret(data):
    """The secret in its one shape, or None when anything it needs is
    missing or of the wrong type. `botId` (getMe's id, written by set-up)
    is kept when it is a whole number; a secret without it is a bot whose
    id is unknown."""
    if not isinstance(data, dict) or data.get("version") != SECRET_VERSION:
        return None
    token = data.get("token")
    if not looks_like_token(token):
        return None
    if not _whole(data.get("senderId")) or not _whole(data.get("chatId")):
        return None
    username = data.get("botUsername")
    found = {"version": SECRET_VERSION, "token": token, "senderId": data["senderId"],
             "chatId": data["chatId"],
             "botUsername": username if isinstance(username, str) else None}
    if "api" in data and data["api"] is not None:
        if not isinstance(data["api"], str):
            return None
        found["api"] = data["api"]
    if _whole(data.get("botId")):
        found["botId"] = data["botId"]
    return found


def _refuse_escape(what: str) -> None:
    """Raise RuntimeError in a test process that named no machine folder, so
    a test that forgot it can never write the maintainer's real files."""
    if store.machine_escaped():
        raise RuntimeError(f"refusing to {what}: {store.NO_REAL_RUNS_ENV} is set and "
                           f"{store.MACHINE_ENV} is not")


def _parse(raw: bytes):
    """The JSON value of `raw`, or None for anything that does not decode:
    not UTF-8, not JSON, or nested too deeply (RecursionError)."""
    try:
        return json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return None


def load_secret():
    """The secret, or None when it is missing, unreadable, malformed or
    lacks the token, the sender or the chat. Never raises."""
    if store.machine_escaped():
        return None
    try:
        raw = secret_path().read_bytes()
    except OSError:
        return None
    return _clean_secret(_parse(raw))


def save_secret(secret: dict) -> None:
    """Write the secret, readable only by its owner (0600 whatever the
    umask). The temporary file is created 0600 and exclusive, then replaces
    the old file; it is removed if anything fails. A malformed secret raises
    ValueError, whose text never holds the token."""
    _refuse_escape("write the Telegram secret")
    found = _clean_secret(secret)
    if found is None:
        raise ValueError("the Telegram secret needs version 1, a token, a numeric senderId "
                         "and a numeric chatId")
    directory = store.machine_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / SECRET_NAME
    tmp = directory / f".{SECRET_NAME}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    data = (json.dumps(found, indent=2) + "\n").encode("utf-8")
    fd = os.open(str(tmp), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        try:
            if hasattr(os, "fchmod"):     # the umask may have taken bits away
                os.fchmod(fd, 0o600)      # (Windows has none: the folder is the account's own)
            view = memoryview(data)
            while view:
                view = view[os.write(fd, view):]
            os.fsync(fd)
        finally:
            os.close(fd)
        compat.replace(str(tmp), str(path))
    except BaseException:
        try:
            os.unlink(str(tmp))
        except OSError:
            pass
        raise


def secret_problem():
    """One line naming what is wrong with the secret file, or None when it
    is fine or there is none."""
    if store.machine_escaped():
        return None
    path = secret_path()
    try:
        info = os.stat(str(path))
    except FileNotFoundError:
        return None
    except OSError as e:
        return f"the Telegram secret at {path} cannot be read ({e.strerror})"
    if not stat.S_ISREG(info.st_mode):
        return f"the Telegram secret at {path} is not a file"
    mode = stat.S_IMODE(info.st_mode)
    if mode != 0o600 and not compat.WINDOWS:
        return (f"the Telegram secret at {path} has mode {mode:o}, not 600: "
                f"run chmod 600 on it")
    if load_secret() is None:
        return (f"the Telegram secret at {path} cannot be used: it is damaged, or lacks "
                f"the token, the sender or the chat")
    return None


# ------------------------------------------------------------------ client ----

class TelegramError(Exception):
    """A call that did not give a result. `kind` is one of ERROR_KINDS;
    `description` never holds the token; `retry_after` is the seconds a
    flood refusal asks to wait, else None; `status` is the HTTP code (or
    the reply's error_code) when Telegram answered, else None."""

    def __init__(self, kind: str, description: str, retry_after=None, status=None):
        self.kind = kind if kind in ERROR_KINDS else "other"
        self.description = description
        self.retry_after = retry_after
        self.status = status
        super().__init__(f"{self.kind}: {description}")


def scrub(text, token) -> str:
    """`text` with the token, and its URL-quoted forms, replaced by <token>."""
    text = str(text)
    if not token:
        return text
    forms = {token, urllib.parse.quote(token, safe=""), urllib.parse.quote(token)}
    for form in sorted(forms, key=len, reverse=True):
        text = re.sub(re.escape(form), "<token>", text, flags=re.IGNORECASE)
    return text


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is never followed: it would carry the token elsewhere."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _describe(error) -> str:
    if isinstance(error, urllib.error.URLError) and not isinstance(error, urllib.error.HTTPError):
        reason = error.reason
        return f"{type(reason).__name__}: {reason}" if isinstance(reason, BaseException) \
            else str(reason)
    return f"{type(error).__name__}: {error}"


def _cut(text: str) -> str:
    return text if len(text) <= DESCRIPTION_MAX else text[:DESCRIPTION_MAX - 3] + "..."


def call(secret: dict, method: str, params=None, timeout=10):
    """POST `params` as JSON to <api or https://api.telegram.org>/bot<token>/<method>
    and return the `result` of an ok reply (a sendMessage or an
    editMessageText always with link previews off). Anything else raises
    TelegramError: 401 unauthorized, 409 conflict, 429 flood (with
    `retry_after`), 400 bad-request, a failed connection or a time-out
    network, everything else other (a redirect, a reply that is not JSON or
    is over 1 MiB, plain http to another computer).

    While BACKLOG_FACTORY_NO_REAL_RUNS is set it raises RuntimeError for any
    address whose host is not 127.0.0.1 or localhost, before anything else."""
    api = secret.get("api") if isinstance(secret, dict) else None
    api = api if isinstance(api, str) and api else DEFAULT_API
    try:
        parts = urllib.parse.urlsplit(api)
        host = parts.hostname
    except ValueError:
        parts, host = None, None
    local = host in LOCAL_HOSTS
    if os.environ.get(store.NO_REAL_RUNS_ENV) and not local:
        raise RuntimeError(f"refusing to reach Telegram: {store.NO_REAL_RUNS_ENV} is set")
    token = secret.get("token") if isinstance(secret, dict) else None
    if not isinstance(token, str) or not _TOKEN_RE.fullmatch(token) or not token.isascii():
        raise TelegramError("other", "the secret holds no usable token")
    if parts is None or host is None or not (
            parts.scheme == "https" or (parts.scheme == "http" and local)):
        raise TelegramError("other", "the Telegram address must be https, or http on "
                                     "this computer")
    if "@" in parts.netloc or "?" in api or "#" in api:
        # The token is appended to the address: after a query or a fragment
        # it would not be the path, and userinfo would be sent elsewhere.
        raise TelegramError("other", "the Telegram address must have no user, query or "
                                     "fragment")
    if not isinstance(method, str) or not _METHOD_RE.fullmatch(method):
        raise TelegramError("other", "the method must be a plain name")
    if method in SHOWN_METHODS:
        params = dict(params or {}, link_preview_options=dict(LINK_PREVIEW_OFF))
    url = f"{api.rstrip('/')}/bot{token}/{method}"
    body = json.dumps(params or {}).encode("utf-8")
    request = urllib.request.Request(url, data=body, method="POST",
                                     headers={"Content-Type": "application/json"})
    handlers = [_NoRedirect()]
    if local:
        handlers.append(urllib.request.ProxyHandler({}))    # never through a proxy
    opener = urllib.request.build_opener(*handlers)
    failure, status, raw = None, None, b""
    try:
        with opener.open(request, timeout=timeout) as response:
            status = response.status
            raw = response.read(MAX_REPLY_BYTES + 1)
    except urllib.error.HTTPError as e:
        status = e.code
        try:
            raw = e.read(MAX_REPLY_BYTES + 1)
        except (OSError, http.client.HTTPException, ValueError):
            raw = b""
        finally:
            e.close()
    except (OSError, http.client.HTTPException, ValueError) as e:
        failure = TelegramError("network", _cut(scrub(_describe(e), token)))
    if failure is not None:
        raise failure                   # outside the handler: nothing is chained to it
    return _reply(status, raw, token)


def _reply(status, raw: bytes, token: str):
    if len(raw) > MAX_REPLY_BYTES:
        raise TelegramError("other", f"the reply from Telegram is over 1 MiB (HTTP {status})")
    try:
        reply = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):    # RecursionError: nested too deeply to decode
        reply = None
    if not isinstance(reply, dict):
        if status is not None and 300 <= status < 400:
            raise TelegramError("other", f"Telegram answered with a redirect (HTTP {status}), "
                                         f"which is not followed")
        raise TelegramError("other", f"the reply from Telegram is not a JSON object "
                                     f"(HTTP {status})")
    if status == 200 and reply.get("ok") is True and "result" in reply:
        return reply["result"]
    code = status
    if status == 200 and _whole(reply.get("error_code")):
        code = reply["error_code"]
    description = reply.get("description")
    description = description if isinstance(description, str) else f"HTTP {status}"
    description = _cut(scrub(description, token))
    parameters = reply.get("parameters")
    retry_after = parameters.get("retry_after") if isinstance(parameters, dict) else None
    retry_after = retry_after if _whole(retry_after) and retry_after >= 0 else None
    if code is not None and 300 <= code < 400:
        raise TelegramError("other", f"Telegram answered with a redirect (HTTP {code}), "
                                     f"which is not followed")
    kind = {401: "unauthorized", 409: "conflict", 429: "flood", 400: "bad-request"}.get(
        code, "other")
    raise TelegramError(kind, description, retry_after if kind == "flood" else None,
                        status=code)


# ------------------------------------------------------- the reader's lock ----

@contextmanager
def reader_lock():
    """Yield True when this process is the computer's one Telegram reader,
    False when another process is. One non-blocking flock, held for the
    block; never waits. The kernel frees it when the holder dies, and the
    descriptor is not inherited by a child process."""
    _refuse_escape("take the Telegram reader's lock")
    directory = store.machine_dir()
    directory.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(directory / LOCK_NAME), os.O_RDWR | os.O_CREAT, 0o600)
    held = True
    try:
        try:
            compat.try_lock(fd)
        except BlockingIOError:
            held = False                # any other error propagates, after the close below
        yield held
    finally:
        os.close(fd)                    # closing is what frees the lock


# ------------------------------------------------------ the reader's state ----

def reader_state_path() -> Path:
    return store.machine_dir() / STATE_NAME


def load_reader_state() -> dict:
    """telegram-state.json, cleaned: a missing, unreadable or damaged file
    is the empty state, and a malformed part is dropped. Never raises."""
    if store.machine_escaped():
        return copy.deepcopy(EMPTY_READER_STATE)
    try:
        raw = reader_state_path().read_bytes()
    except OSError:
        return copy.deepcopy(EMPTY_READER_STATE)
    return _clean_reader_state(_parse(raw))


def _clean_reader_state(data) -> dict:
    state = copy.deepcopy(EMPTY_READER_STATE)
    if not isinstance(data, dict):
        return state
    offset = data.get("offset")
    if _whole(offset) and offset >= 0:
        state["offset"] = offset
    projects = data.get("projects")
    for key, entry in (projects.items() if isinstance(projects, dict) else ()):
        if (isinstance(key, str) and _HEX8_RE.fullmatch(key) and isinstance(entry, dict)
                and all(isinstance(entry.get(k), str) for k in ("path", "name", "at"))):
            state["projects"][key] = {k: entry[k] for k in ("path", "name", "at")}
    for key in ("measured", "test"):
        if isinstance(data.get(key), dict):
            state[key] = data[key]
    for key in ("offsetAt", "readAt"):
        if isinstance(data.get(key), str):
            state[key] = data[key]
    applied = data.get("stopsApplied")
    for key, at in (applied.items() if isinstance(applied, dict) else ()):
        if isinstance(key, str) and key.isdigit() and key.isascii() and isinstance(at, str):
            state["stopsApplied"][key] = at
    error = data.get("readerError")
    if isinstance(error, dict) and all(isinstance(error.get(k), str) for k in ("kind", "at")):
        state["readerError"] = {"kind": error["kind"], "at": error["at"]}
    return state


def _set_aside(path: Path) -> None:
    """Rename a damaged file to <name>.<UTC stamp>.bad, never over an earlier
    one, as the tick sets a damaged state.json aside. Raises OSError if it
    cannot."""
    stamp = store.now_utc().strftime("%Y%m%dT%H%M%SZ")
    target = path.with_name(f"{path.name}.{stamp}.bad")
    n = 1
    while target.exists():
        n += 1
        target = path.with_name(f"{path.name}.{stamp}-{n}.bad")
    compat.replace(path, target)


def _damaged(path: Path) -> bool:
    """True when the file at `path` is there and readable but is not a JSON
    object. A missing or unreadable file is not damaged: there is nothing to
    keep, or nothing that could be moved."""
    try:
        raw = path.read_bytes()
    except OSError:
        return False
    return not isinstance(_parse(raw), dict)


def update_reader_state(change) -> dict:
    """Read the reader's state, let `change(state)` mutate it, write it back
    and return it, all under a lock held for milliseconds. A file that is
    not a JSON object is set aside first (telegram-state.json.<stamp>.bad).
    Raises factory_machine.QueueBusy (an OSError) when the lock stays held,
    and RuntimeError in a test that named no machine folder."""
    _refuse_escape("write the Telegram reader's state")
    directory = store.machine_dir()
    with machine._locked(directory, STATE_LOCK_NAME):
        path = directory / STATE_NAME
        if _damaged(path):
            _set_aside(path)
        state = load_reader_state()
        change(state)
        store.write_json(path, state)
    return state


def register(backlog_path, now: datetime | None = None) -> dict:
    """Record the project in the reader's state, under its project key, so a
    button press names a backlog the reader can find. Returns the entry.
    An entry already there with the same path and name is left as it is,
    and nothing is written (every tick that sends registers). Raises what
    update_reader_state raises."""
    from factory_stages import project_root    # here, not at load: no factory module at load
    path = Path(backlog_path).resolve()
    entry = {"path": str(path), "name": project_root(path).name,
             "at": store.iso(now or store.now_utc())}
    key = store.project_key(path)

    def same(found):
        return (isinstance(found, dict) and found.get("path") == entry["path"]
                and found.get("name") == entry["name"])

    known = load_reader_state()["projects"].get(key)
    if same(known):
        return known
    kept = {}

    def change(state):
        if same(state["projects"].get(key)):
            kept["entry"] = state["projects"][key]
        else:
            state["projects"][key] = entry

    update_reader_state(change)
    return kept.get("entry", entry)


# ------------------------------------------------------------- button data ----

def button_data(key: str, item_id: str, decision_id: str, option: str, digest: str) -> str:
    """d:<key>:<item>:<Qn>:<option>:<digest>, the data a button carries. `key`
    is the first eight characters of the project key and `digest` the first
    eight of the decision's digest. Raises ValueError for anything
    parse_button would not read back, or over Telegram's 64 bytes."""
    data = f"d:{key}:{item_id}:{decision_id}:{option}:{digest}"
    if len(data.encode("utf-8")) > BUTTON_MAX_BYTES:
        raise ValueError(f"button data over {BUTTON_MAX_BYTES} bytes")
    if parse_button(data) is None:
        raise ValueError("button data needs a project key, an item id, a decision id Q1 to "
                         "Q12, an option a to d and a digest")
    return data


def parse_button(data):
    """{"key", "item", "decision", "option", "digest"} from a button's data,
    or None for anything malformed."""
    if (not isinstance(data, str) or not data.isascii()
            or len(data.encode("utf-8")) > BUTTON_MAX_BYTES):
        return None
    parts = data.split(":")
    if len(parts) != 6 or parts[0] != "d":
        return None
    _, key, item, decision, option, digest = parts
    if not (_HEX8_RE.fullmatch(key) and core.ID_RE.fullmatch(item)
            and core.DECISION_ID_RE.fullmatch(decision) and option in OPTION_KEYS
            and _HEX8_RE.fullmatch(digest)):
        return None
    return {"key": key, "item": item, "decision": decision, "option": option,
            "digest": digest}


# --------------------------------------------------------------- the reader ----
#
# One read takes the reader's lock, asks getUpdates for what came after the
# stored offset, handles each update and stores the offset past it. The
# reader job calls it in a loop (poll); a tick calls it once, and a run's
# heartbeat at most once a minute, only while the lock is free. Nothing
# received is ever given to a model. Replies and edits are plain text.

ALLOWED_UPDATES = ("message", "callback_query")
SOCKET_SLACK = 10                  # the socket waits this much beyond the long poll
ACK_MAX = 200                      # a press's acknowledgement is cut to this, in UTF-16 units
MESSAGE_MAX = 4096                 # Telegram's limit on a message's text, in UTF-16 units
# A failure of these kinds ends a read where it is: the update being handled
# is not passed, and is handled again by a later read (harmlessly: an answer
# given twice is "already answered").
ENDS_A_READ = ("network", "flood", "conflict", "unauthorized")
STOP_REPLY = "Stopped every factory on this computer. Resume on the Mac with: factory resume"
NOT_HERE = "this project is not on this computer"
REPLACED = "this question was replaced"
ALREADY = "already answered"
NOT_UNDERSTOOD = "this button is not understood"
NOT_SAVED = "the answer could not be saved: answer in the Decisions tab"
TRY_AGAIN = "could not save: try again, or answer in the Decisions tab"
# An offset that has not moved for this long is not sent: Telegram keeps an
# update at most 24 hours, so nothing handled can come back, and after a
# week with no updates it may choose the next id at random, below the offset.
OFFSET_STALE_HOURS = 48
# A stored time further ahead than this is not recent: the clock ran ahead
# when it was written, and was corrected since.
CLOCK_AHEAD_MINUTES = 5
TEST_OK = "test ok"
_TEST_RE = re.compile(r"^t:([A-Za-z0-9]{1,32}):([0-9]{1,2})$")


def _clip(text: str, limit: int) -> str:
    """`text` within `limit` UTF-16 code units (as Telegram counts), ending
    "..." when cut; a surrogate pair is never split."""
    import factory_notify as notify     # here: no factory module at load
    if notify.units(text) <= limit:
        return text
    return notify.cut_units(text, limit - 3) + "..."


def _plain(text, limit: int) -> str:
    """A text a model or the operator wrote, cleaned as the message's body
    is (factory_notify.plain: one line, no format character, a real
    absolute path cut), so the line a press adds says what the body says."""
    import factory_notify as notify     # here: no factory module at load
    return notify.plain(text, limit)


def _first_line(error, limit: int) -> str:
    """The first line of an error's message, cleaned as the body is (it can
    carry an OSError's path or a validator's echo of a value) and cut to
    `limit` UTF-16 units."""
    lines = str(error).strip().splitlines()
    return _clip(_plain(lines[0] if lines else type(error).__name__, limit), limit)


def _id_of(holder, key):
    """holder[key]["id"] when it is a whole number, else None."""
    part = holder.get(key) if isinstance(holder, dict) else None
    value = part.get("id") if isinstance(part, dict) else None
    return value if _whole(value) else None


def _pressed_by_operator(secret: dict, press: dict) -> bool:
    if _id_of(press, "from") != secret.get("senderId"):
        return False
    if "message" in press:              # the chat the button was shown in
        return _id_of(press.get("message"), "chat") == secret.get("chatId")
    return True


def _sent_by_operator(secret: dict, message: dict) -> bool:
    return (_id_of(message, "from") == secret.get("senderId")
            and _id_of(message, "chat") == secret.get("chatId"))


def handle(secret: dict, update, now: datetime):
    """Handle one update. A press or a message from anyone but the stored
    sender, or (for a message, or a press that carries its message) in
    another chat, is dropped with no reply: {"dropped": "stranger"}.

    A press `d:<key>:<item>:<Qn>:<option>:<digest>` answers the decision
    through decisions.answer, under that project's write lock, then commits
    it by explicit path, acknowledges the press and edits the message to
    show the answer with no buttons. A press `t:<nonce>:<n>` is the live
    test's: recorded in the reader's state under `test`. The message `/stop`
    (or `/stop@<bot>`) stops every factory on this computer. Any other
    message does nothing (None).

    Raises TelegramError of a kind in ENDS_A_READ and OSError; a refused
    acknowledgement or edit (bad-request, other) is swallowed."""
    if not isinstance(update, dict):
        return {"dropped": "malformed"}
    if "callback_query" in update:
        press = update["callback_query"]
        if not isinstance(press, dict):
            return {"dropped": "malformed"}
        if not _pressed_by_operator(secret, press):
            return {"dropped": "stranger"}
        return _press(secret, press, now)
    if "message" in update:
        message = update["message"]
        if not isinstance(message, dict):
            return {"dropped": "malformed"}
        if not _sent_by_operator(secret, message):
            return {"dropped": "stranger"}
        return _message(secret, message, now)
    return {"dropped": "other"}


def _tell(secret: dict, method: str, params: dict) -> None:
    """A reply, an acknowledgement or an edit. Telegram's refusal of it (an
    expired press, "message is not modified") is not a failure of the read."""
    try:
        call(secret, method, params)
    except TelegramError as e:
        if e.kind in ENDS_A_READ:
            raise


def _acknowledge(secret: dict, press: dict, text: str) -> None:
    if isinstance(press.get("id"), str):
        _tell(secret, "answerCallbackQuery",
              {"callback_query_id": press["id"], "text": _clip(text, ACK_MAX)})


def _edit(secret: dict, press: dict, line: str) -> None:
    """Show `line` under the pressed message's own text, with no buttons."""
    message = press.get("message")
    chat = _id_of(message, "chat")
    message_id = message.get("message_id") if isinstance(message, dict) else None
    if chat is None or not _whole(message_id):
        return
    import factory_notify as notify     # here: no factory module at load
    original = message.get("text") if isinstance(message.get("text"), str) else ""
    suffix = f"\n\n{line}" if original else line
    room = max(0, MESSAGE_MAX - notify.units(suffix))
    text = notify.cut_units(notify.cut_units(original, room) + suffix, MESSAGE_MAX)
    _tell(secret, "editMessageText", {"chat_id": chat, "message_id": message_id, "text": text})


def _project(key: str, projects=None):
    """The backlog registered under `key`, or None when there is none, its
    file is gone, or its path no longer gives the key."""
    if projects is None:
        projects = load_reader_state()["projects"]
    entry = projects.get(key)
    if not isinstance(entry, dict):
        return None
    path = Path(entry["path"])
    try:
        if not path.is_file() or not store.project_key(path).startswith(key):
            return None
        return path.resolve()
    except (OSError, ValueError):
        return None


def _press(secret: dict, press: dict, now: datetime) -> dict:
    data = press.get("data")
    test = _TEST_RE.fullmatch(data) if isinstance(data, str) else None
    if test:
        record = {"nonce": test.group(1), "button": int(test.group(2)), "at": store.iso(now)}
        update_reader_state(lambda state: state.update(test=record))
        _acknowledge(secret, press, TEST_OK)
        return {"press": "test"}
    button = parse_button(data)
    if button is None:
        _acknowledge(secret, press, NOT_UNDERSTOOD)
        return {"press": "not-understood"}
    path = _project(button["key"])
    if path is None:
        _acknowledge(secret, press, NOT_HERE)
        return {"press": "unknown-project"}
    try:
        outcome, text, line = _answer(path, button, now)
    except OSError as e:
        # Loading or saving the answer failed (a full disk, a read-only
        # volume). The press is passed, keeping its buttons, so the updates
        # behind it (a /stop above all) are never held up.
        print(f"factory telegram: an answer to {button['item']} could not be saved "
              f"({type(e).__name__})", file=sys.stderr)
        outcome, text, line = "unsaved", TRY_AGAIN, None
    except Exception as e:              # the acknowledgement is sent after any failure
        print(f"factory telegram: a press on {button['item']} {button['decision']} could not "
              f"be answered ({type(e).__name__})", file=sys.stderr)
        outcome, text, line = "failed", NOT_SAVED, None
    _acknowledge(secret, press, text)
    if line is not None:
        _edit(secret, press, line)
    return {"press": outcome, "item": button["item"], "decision": button["decision"]}


def _decision(path: Path, item_id: str, decision_id: str):
    """The decision as it is on disk, or None when the item or it is gone."""
    try:
        item = core.get_item(core.load(path), item_id)
    except core.BacklogError:
        return None
    for decision in (item.get("factory") or {}).get("decisions") or []:
        if isinstance(decision, dict) and decision.get("id") == decision_id:
            return decision
    return None


def _label(decision, key: str) -> str:
    """The option's label as the message's body shows it."""
    for option in (decision or {}).get("options") or []:
        if isinstance(option, dict) and option.get("key") == key:
            return _plain(option.get("label"), core.LABEL_MAX)
    return key


def _answer(path: Path, button: dict, now: datetime) -> tuple:
    """Settle the decision a press names. The project's write lock is taken
    once, around decisions.answer only, and released before the commit and
    any call to Telegram. Returns (outcome, the acknowledgement, the line the
    message gains or None)."""
    import factory_decisions as decisions    # here: they import most of the factory
    import factory_intake as intake
    item_id, decision_id, option = button["item"], button["decision"], button["option"]
    decision, partly = None, None
    try:
        with core.write_lock(path):
            decision = _decision(path, item_id, decision_id)
            digest = button["digest"]
            if decision is not None and decisions.digest(decision)[:len(digest)] == digest:
                digest = decisions.digest(decision)    # the button carries its first eight
            try:
                result = decisions.answer(path, item_id, decision_id, now, "telegram",
                                          option=option, digest=digest, expect_open=True)
            except intake.PartlyDone as e:             # saved; the precedent was not kept
                result, partly = {"line": e.line}, e
    except intake.AlreadyAnswered:     # the message is repaired to show the standing answer
        # The first handling may have died between the save and the commit:
        # commit now (nothing happens when the files are clean).
        _commit(path, f"factory: {item_id} {decision_id} answered", now)
        shown = None
        if isinstance(decision, dict) and isinstance(decision.get("answer"), dict):
            shown = ("Already answered: "
                     + _plain(decisions.answer_text(decision), core.WRITTEN_ANSWER_MAX))
        return "already", ALREADY, shown
    except intake.Changed:
        return "replaced", REPLACED, None
    except core.BacklogError as e:
        return "refused", _first_line(e, ACK_MAX), None
    _commit(path, result["line"], now)
    label = _label(decision, option)
    text = f"Answered: {label}"
    if partly is not None:
        text += ". " + _first_line(partly, ACK_MAX)
    return "answered", text, f"Answered: {label} (by you, on Telegram)"


def _commit(path: Path, line: str, now: datetime) -> None:
    """Commit the answer by explicit path, as `factory decide` does: the
    reader has no tick state. A commit git refuses leaves the answer standing
    and writes one commit-failed event in the project's log. Never raises."""
    import factory                      # here: factory.py imports this module's callers
    import factory_events as events
    try:
        done = factory._commit(path, [line])
        if done.get("state") == "held":
            events.append(path, "commit-failed", now=now,
                          reason=str(done.get("reason") or "git refused the commit"))
    except Exception as e:              # the answer is saved; the commit is bookkeeping
        print(f"factory telegram: an answer in {path} was not committed "
              f"({type(e).__name__})", file=sys.stderr)


def _is_stop(text, username) -> bool:
    """Whether a message is the /stop command: its first word is /stop, or
    /stop@<this bot>, in any case; words after it are allowed. /stopx and
    /stop@<another bot> are not."""
    if not isinstance(text, str):
        return False
    words = text.strip().split()
    command = words[0].lower() if words else ""
    if command == "/stop":
        return True
    name = command[len("/stop@"):] if command.startswith("/stop@") else ""
    return bool(name) and isinstance(username, str) and name == username.lower()


def _message(secret: dict, message: dict, now: datetime):
    if not _is_stop(message.get("text"), secret.get("botUsername")):
        return None
    _apply_stop(now)
    _tell(secret, "sendMessage", {"chat_id": secret["chatId"], "text": STOP_REPLY})
    return {"stopped": True}


def _is_operators_stop(secret: dict, update) -> bool:
    message = update.get("message") if isinstance(update, dict) else None
    return (isinstance(message, dict) and _sent_by_operator(secret, message)
            and _is_stop(message.get("text"), secret.get("botUsername")))


def _apply_stop(now: datetime) -> None:
    """Stop every factory on this computer, then write a telegram-stop event
    in each registered project whose factory folder exists. The stop comes
    first, before any event or reply: a failure later cannot leave the
    factories running."""
    import factory_events as events
    store.set_machine_stop("telegram", now)
    projects = load_reader_state()["projects"]
    for key in sorted(projects):
        path = _project(key, projects)
        if path is None or not store.factory_dir(path).is_dir():
            continue                    # no folder is created for the event
        try:
            events.append(path, "telegram-stop", now=now)
        except OSError as e:
            print(f"factory telegram: the telegram-stop event was not written in "
                  f"{store.factory_dir(path)}: {e.strerror or type(e).__name__}",
                  file=sys.stderr)


_WAITING = {"now": False}           # True while the reader sleeps or long-polls


class _Ended(BaseException):
    """Raised by poll's SIGTERM handler while the reader is waiting, so the
    wait ends at once. Not an Exception: nothing on the way catches it."""


@contextmanager
def _interruptible():
    _WAITING["now"] = True
    try:
        yield
    finally:
        _WAITING["now"] = False


def _recent(at, now: datetime) -> bool:
    """Whether the time `at` (a stored text) is less than OFFSET_STALE_HOURS
    before `now`. A missing or unreadable time is not recent, and neither is
    one more than CLOCK_AHEAD_MINUTES after `now` (a clock that ran ahead
    and was corrected)."""
    try:
        age = now - store.parse_iso(at)
    except (TypeError, ValueError):
        return False
    return -timedelta(minutes=CLOCK_AHEAD_MINUTES) <= age < timedelta(hours=OFFSET_STALE_HOURS)


def _stale(state: dict, now: datetime) -> bool:
    """A stored offset that has not moved for OFFSET_STALE_HOURS (or whose
    time is unknown, or more than CLOCK_AHEAD_MINUTES ahead): it is not
    sent, and the next update replaces it."""
    return state["offset"] is not None and not _recent(state["offsetAt"], now)


def sendable_offset(state: dict, now: datetime):
    """The stored offset a read sends now, or None while there is none or it
    is stale. Every update below it has been handled."""
    return None if state["offset"] is None or _stale(state, now) else state["offset"]


def _store_offset(offset: int, now: datetime) -> None:
    """Store the offset past a handled update. Within OFFSET_STALE_HOURS of
    its last move it only rises; a stale one is replaced, whatever the new
    id. offsetAt changes only when the offset does."""
    def change(state):
        new = offset if state["offset"] is None or _stale(state, now) \
            else max(offset, state["offset"])
        if new != state["offset"]:
            state["offset"], state["offsetAt"] = new, store.iso(now)
    update_reader_state(change)


def _apply_stops(secret: dict, updates: list, now: datetime) -> tuple:
    """Before a batch is handled in order: apply every /stop of the operator
    in it that was not applied yet, so no update ahead of it can hold it up.
    Each is recorded in stopsApplied (kept OFFSET_STALE_HOURS), so a later
    read never applies it again. The stop is set first and recorded after:
    when the state cannot be written (OSError, which ends the read), the
    stop stays set and is applied again by the next read, a second
    telegram-stop event included. That is the safe order: never a /stop
    recorded as applied that was not. Returns (the ids of the batch's
    /stops, whether one was applied now)."""
    stops = set()
    for update in updates:
        update_id = update.get("update_id") if isinstance(update, dict) else None
        if _whole(update_id) and update_id >= 0 and _is_operators_stop(secret, update):
            stops.add(update_id)
    applied = load_reader_state()["stopsApplied"]
    fresh = sorted(i for i in stops if not _recent(applied.get(str(i)), now))
    if fresh:
        _apply_stop(now)

        def change(state):
            kept = {k: v for k, v in state["stopsApplied"].items() if _recent(v, now)}
            kept.update({str(i): store.iso(now) for i in fresh})
            state["stopsApplied"] = kept
        update_reader_state(change)
    return stops, bool(fresh)


def read_once(now: datetime, wait: int = 0, timeout=None, end_on_stop: bool = False) -> dict:
    """One read: {"handled": n, "error": kind or None}, with "retryAfter"
    for a flood that named its wait. "busy" when another process is the
    reader, "not-set-up" when there is no secret, "io" for this computer's
    trouble (OSError), else a TelegramError's kind. `timeout` is the
    socket's time limit (default wait + SOCKET_SLACK).

    The operator's /stop updates in the batch are applied first
    (_apply_stops). With `end_on_stop` (a run's heartbeat), a /stop that set
    the stop for every factory when it was not set ends the read there, with
    "stopped": True: the run is ended before any other update is handled,
    and the batch, unconfirmed, is read again later. Then each update is
    handled in order and the offset is stored past it, so a read that fails
    part way handles the rest next time; a /stop's offset is stored before
    its reply, which is a courtesy, sent only while the stop is still set
    (a `factory resume` may have come since it was applied).
    A press whose answer cannot be saved is acknowledged and passed. One
    update whose handling raises anything else is passed over with a line
    on stderr (its type, never its text): it must never block the reader.
    A TelegramError or OSError is never raised; under poll, its SIGTERM
    handler ends a long poll by raising _Ended through here."""
    handled = 0
    try:
        with reader_lock() as held:
            if not held:
                return {"handled": 0, "error": "busy"}
            secret = load_secret()
            if secret is None:
                return {"handled": 0, "error": "not-set-up"}
            params = {"timeout": wait, "allowed_updates": list(ALLOWED_UPDATES)}
            offset = sendable_offset(load_reader_state(), now)
            if offset is not None:
                params["offset"] = offset
            with _interruptible():
                updates = call(secret, "getUpdates", params,
                               timeout=wait + SOCKET_SLACK if timeout is None else timeout)
            if not isinstance(updates, list):
                return {"handled": 0, "error": "other"}
            before = store.machine_stopped()
            stops, applied = _apply_stops(secret, updates, now)
            if end_on_stop and applied and before is None:
                return {"handled": 0, "error": None, "stopped": True}
            for update in updates:
                update_id = update.get("update_id") if isinstance(update, dict) else None
                if not _whole(update_id) or update_id < 0:
                    continue            # nothing to store an offset past
                if update_id in stops:  # applied above: what is left is the reply
                    _store_offset(update_id + 1, now)
                    handled += 1
                    if store.machine_stopped() is not None:
                        _tell(secret, "sendMessage",
                              {"chat_id": secret["chatId"], "text": STOP_REPLY})
                    continue
                try:
                    handle(secret, update, now)
                except (TelegramError, OSError):
                    raise
                except Exception as e:
                    print(f"factory telegram: update {update_id} was passed over "
                          f"({type(e).__name__})", file=sys.stderr)
                _store_offset(update_id + 1, now)
                handled += 1
    except TelegramError as e:
        found = {"handled": handled, "error": e.kind}
        if e.kind == "flood" and e.retry_after is not None:
            found["retryAfter"] = e.retry_after
        return found
    except OSError:
        return {"handled": handled, "error": "io"}
    _note_read(now)
    return {"handled": handled, "error": None}


def _note_read(now: datetime) -> None:
    """Record in readAt that a read completed without an error, at most once
    a READ_AT_EVERY; the offset and everything else are left as they are.
    Bookkeeping: a state that cannot be written changes nothing of the
    read."""
    try:
        if not _recently(load_reader_state().get("readAt"), now, READ_AT_EVERY):
            def change(state):
                if not _recently(state.get("readAt"), now, READ_AT_EVERY):
                    state["readAt"] = store.iso(now)
            update_reader_state(change)
    except (OSError, RuntimeError):
        pass


def _recently(at, now: datetime, within: timedelta) -> bool:
    """Whether the stored time `at` is less than `within` before `now` (and
    not after it, beyond CLOCK_AHEAD_MINUTES)."""
    try:
        age = now - store.parse_iso(at)
    except (TypeError, ValueError):
        return False
    return -timedelta(minutes=CLOCK_AHEAD_MINUTES) <= age < within


READER_QUIET = timedelta(minutes=15)     # with the reader job installed
TICKS_QUIET = 3                          # tick intervals, with the job absent (ticks read)


def read_silence(read_at, now: datetime, threshold: timedelta, ticked: bool):
    """How long no read has completed: the whole minutes since `read_at`
    (the reader state's readAt) when it is `threshold` or older; "never"
    when there is no readAt though the project has `ticked` (a read was
    due); else None (reads are coming in)."""
    try:
        age = now - store.parse_iso(read_at)
    except (TypeError, ValueError):
        return "never" if ticked else None
    if age < threshold:
        return None
    return max(int(age.total_seconds() // 60), 0)


def reader_silence(cfg: dict, state, now: datetime, installed: bool):
    """read_silence for a project with notify.telegram on and a bot set up:
    the threshold is READER_QUIET with the reader job `installed`, else
    TICKS_QUIET of the project's tick intervals (its ticks read); `state`
    is the project's state (lastTick says whether it has ticked)."""
    threshold = (READER_QUIET if installed
                 else timedelta(minutes=cfg["tickMinutes"] * TICKS_QUIET))
    ticked = isinstance(state, dict) and bool(state.get("lastTick"))
    return read_silence(load_reader_state().get("readAt"), now, threshold, ticked)


def silence_words(silent) -> str:
    """read_silence's answer in words: "no read for N minutes", or "no read
    yet"."""
    return "no read yet" if silent == "never" else f"no read for {silent} minutes"


POLL_WAIT = 50                      # seconds getUpdates waits for something to arrive
LOCK_RETRY = 5                      # another reader holds the lock
NO_SECRET_WAIT = 60
CONFLICT_WAIT = 30                  # another program reads this bot's updates
FLOOD_WAIT = 30                     # when the service names no wait
NETWORK_FIRST = 5                   # doubling to NETWORK_MAX
NETWORK_MAX = 300
UNAUTHORIZED_WAIT = 300
OTHER_WAIT = 60
MIN_WAIT = 1                        # every wait, so nothing loops at once
WAITS = {"busy": LOCK_RETRY, "not-set-up": NO_SECRET_WAIT, "conflict": CONFLICT_WAIT,
         "unauthorized": UNAUTHORIZED_WAIT}
POLL_HOURS = 12                     # the job ends after this; launchd's KeepAlive starts it again
QUIET_KINDS = (None, "busy", "not-set-up")      # results that are no standing read error


def _note_reader_error(kind, now) -> None:
    """Record the kind of the reader's read error in the reader's state as
    readerError {kind, at} when it changes, and clear it after a clean read
    (kind None). Another reader at work, or no bot set up, leave it as it
    is. Never raises: a state that cannot be read or written is left for
    the next read, and bookkeeping never ends the job."""
    if kind in ("busy", "not-set-up"):
        return
    try:
        current = load_reader_state().get("readerError")
        if (current or {}).get("kind") == kind:
            return
        value = None if kind is None else {"kind": kind, "at": store.iso(now)}
        update_reader_state(lambda state: state.update(readerError=value))
    except Exception:                   # the loop ends only by its stop
        pass


def _said(kind, seconds) -> str:
    if kind is None:
        return "factory telegram: reading again"
    if kind == "busy":
        return f"factory telegram: another reader holds the lock; trying every {seconds} seconds"
    if kind == "not-set-up":
        return f"factory telegram: no bot is set up; looking again every {seconds} seconds"
    return f"factory telegram: reading Telegram failed ({kind}); trying again in {seconds} seconds"


def poll(stop=None, sleep=time.sleep, clock=store.now_utc) -> None:
    """The reader job's loop: read with a long poll (POLL_WAIT) and handle
    what arrives, until SIGTERM or `stop()` is true. The reader's lock is
    held only during each read. After a failure it waits: LOCK_RETRY while
    another reader holds the lock, NO_SECRET_WAIT while no bot is set up,
    CONFLICT_WAIT after a conflict, the service's retry_after after a flood,
    NETWORK_FIRST doubling to NETWORK_MAX after network errors,
    UNAUTHORIZED_WAIT after unauthorized, OTHER_WAIT after anything else,
    a read that raised included (the loop ends only by its stop), and
    MIN_WAIT after a clean read that handled nothing. No wait is shorter
    than MIN_WAIT. A line goes to stderr when the error changes; a read
    that raises names its type, once until the type changes or a read
    returns. The kind of a standing read error is kept in the reader's
    state (_note_reader_error). The loop ends by itself after POLL_HOURS,
    so launchd starts it again: the log is trimmed and an upgraded plugin
    is picked up.

    In the main thread a SIGTERM handler is installed for the loop's life
    (the previous one comes back after); it ends a sleep or a long poll at
    once, and lets an update being handled finish first, with no sleep
    after it."""
    ending = []
    main = threading.current_thread() is threading.main_thread()
    previous = None
    if main:
        def on_term(signum, frame):
            ending.append(signum)
            if _WAITING["now"]:
                raise _Ended()

        previous = signal.signal(signal.SIGTERM, on_term)
    last, backoff, raised = None, NETWORK_FIRST, None
    started = clock()
    try:
        while not ending and not (stop is not None and stop()):
            try:
                found = read_once(clock(), wait=POLL_WAIT)
                _note_reader_error(found.get("error") if isinstance(found, dict) else "other",
                                   clock())
            except Exception as e:      # the loop ends only by its stop
                if type(e).__name__ != raised:
                    raised = type(e).__name__
                    print(f"factory telegram: a read failed ({raised}); trying again "
                          f"in {OTHER_WAIT} seconds", file=sys.stderr, flush=True)
                found, kind, seconds = None, None, OTHER_WAIT
                _note_reader_error(raised, clock())
            if found is not None:
                raised = None
                kind = found.get("error") if isinstance(found, dict) else "other"
                seconds = None
                if kind == "network":
                    seconds, backoff = backoff, min(backoff * 2, NETWORK_MAX)
                else:
                    backoff = NETWORK_FIRST
                    if kind == "flood":
                        retry = found.get("retryAfter")
                        seconds = retry if _whole(retry) else FLOOD_WAIT
                    elif kind is not None:
                        seconds = WAITS.get(kind, OTHER_WAIT)
                    elif not found.get("handled"):
                        seconds = 0     # nothing handled: an empty or a bad batch
                if kind != last:
                    print(_said(kind, seconds), file=sys.stderr, flush=True)
                    last = kind
            if (clock() - started).total_seconds() >= POLL_HOURS * 3600:
                print(f"factory telegram: ending after {POLL_HOURS} hours; launchd starts the "
                      f"reader again", file=sys.stderr, flush=True)
                break
            if seconds is not None:
                if ending:              # a SIGTERM during the read: no sleep after it
                    break
                with _interruptible():
                    sleep(max(MIN_WAIT, seconds))
    except _Ended:
        pass
    finally:
        if main:
            signal.signal(signal.SIGTERM, previous if previous is not None else signal.SIG_DFL)
