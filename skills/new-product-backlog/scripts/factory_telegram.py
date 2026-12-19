# skills/new-product-backlog/scripts/factory_telegram.py
"""Telegram, the second way to hear about and answer the factory's
decisions: the secret, a guarded client, the reader's lock and state, and
the data a button carries. Pure stdlib (urllib).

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
import stat
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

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
EMPTY_READER_STATE = {"version": 1, "offset": None, "projects": {}, "measured": None,
                      "test": None}


# ------------------------------------------------------------------ secret ----

def secret_path() -> Path:
    return store.machine_dir() / SECRET_NAME


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _clean_secret(data):
    """The secret in its one shape, or None when anything it needs is
    missing or of the wrong type."""
    if not isinstance(data, dict) or data.get("version") != SECRET_VERSION:
        return None
    token = data.get("token")
    if not isinstance(token, str) or not _TOKEN_RE.fullmatch(token) or not token.isascii():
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
            os.fchmod(fd, 0o600)          # the umask may have taken bits away
            view = memoryview(data)
            while view:
                view = view[os.write(fd, view):]
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(str(tmp), str(path))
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
    if mode != 0o600:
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
    flood refusal asks to wait, else None."""

    def __init__(self, kind: str, description: str, retry_after=None):
        self.kind = kind if kind in ERROR_KINDS else "other"
        self.description = description
        self.retry_after = retry_after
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
    and return the `result` of an ok reply. Anything else raises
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
    except ValueError:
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
    raise TelegramError(kind, description, retry_after if kind == "flood" else None)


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
        if fcntl is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                held = False            # any other error propagates, after the close below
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
    os.replace(path, target)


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
    Raises what update_reader_state raises."""
    from factory_stages import project_root    # here, not at load: no factory module at load
    path = Path(backlog_path).resolve()
    entry = {"path": str(path), "name": project_root(path).name,
             "at": store.iso(now or store.now_utc())}
    key = store.project_key(path)

    def change(state):
        state["projects"][key] = entry

    update_reader_state(change)
    return entry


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
