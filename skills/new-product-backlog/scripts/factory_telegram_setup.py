# skills/new-product-backlog/scripts/factory_telegram_setup.py
"""What the operator touches on Telegram: setting up the bot (setup), trying
it on the real service (live_test) and the text of `factory telegram <path>
status`. Pure stdlib.

The token is read only through `secret_in` (terminal_secret by default:
the keyboard, not shown, waited for at most ASK_SECONDS): never from
the command line, an environment variable or a file. It is never echoed,
printed, logged, raised or stored anywhere but the secret file. Every
TelegramError's description is already scrubbed of it (factory_telegram),
and the live test's facts hold no token, chat id or sender id.

Nothing imports this module at load but backlog.py's handler, inside it.
"""
from __future__ import annotations

import re
import secrets
import select
import stat
import subprocess
import sys
import threading
import time
from datetime import timedelta
from pathlib import Path

try:
    import termios
except ImportError:           # Windows: _typed
    termios = None

import compat
import core
import factory_store as store
import factory_telegram as telegram

SETUP_POLL_SECONDS = 10            # each getUpdates of set-up waits at most this long
DRAIN_MAX = 20                     # batches of old updates set-up confirms before it waits
NAME_MAX = 64                      # a name shown to the operator is cut to this
DETAIL_MAX = 300
COMPLETE = "Set-up is complete. Decisions from the backlog factory will arrive here."
REPLACED = ("Decisions that were already sent will be sent again through the new bot on "
            "each project's next tick. The old bot's messages keep buttons that no longer "
            "do anything, and a /stop sent to the old bot does nothing.")
DISCARDED = ("{n} older update{s} discarded; press a decision's button again if you had just "
             "pressed one")
STOPPED = ("A /stop you sent to the bot before set-up was applied: every factory on this "
           "computer is stopped.")
INTERRUPTED = "interrupted; nothing was saved"
TIDY_INTERRUPTED = ("interrupted while tidying up; nothing was saved, and some test messages may "
                    "still be in the chat")
BOT_TOKEN_RE = re.compile(r"^\d+:[A-Za-z0-9_-]{30,}$")    # what BotFather gives
ASK_SECONDS = 600                  # a question set-up asks waits this long for an answer
NO_ANSWER = "no answer within 10 minutes; nothing was saved"
COMMANDS = [{"command": "stop", "description": "Stop every factory on this computer"}]


class NoAnswer(Exception):
    """The operator did not answer a question of set-up in time."""


def _typed(shown: bool) -> str:
    """One line from the keyboard on Windows, shown as it is typed or not at
    all, waited for as the two functions below say. Its terminal tells of keys,
    not of lines (msvcrt), and Ctrl-C arrives as a key too."""
    import msvcrt
    text, until = "", time.monotonic() + ASK_SECONDS
    try:
        while True:
            if not msvcrt.kbhit():
                if time.monotonic() >= until:
                    raise NoAnswer(NO_ANSWER)
                time.sleep(0.05)
                continue
            key = msvcrt.getwch()
            if key in "\r\n":
                return text
            if key == "\x03":
                raise KeyboardInterrupt
            if key in "\x04\x1a" and not text:
                raise EOFError
            if key in "\x00\xe0":          # an arrow or a function key: two calls
                msvcrt.getwch()
            elif key == "\b":
                if text and shown:
                    sys.stdout.write("\b \b")
                text = text[:-1]
            elif key >= " ":
                text += key
                sys.stdout.write(key if shown else "")
            sys.stdout.flush()
    finally:
        sys.stdout.write("\n")
        sys.stdout.flush()


def terminal_ask(prompt: str) -> str:
    """input() with a time limit: the prompt, then one line from standard
    input, waited for at most ASK_SECONDS (select on the descriptor, in the
    main thread). Set-up holds the reader's lock while it asks, so an
    abandoned prompt must not keep every /stop unread for ever. Raises
    NoAnswer on time-out and EOFError at the end of input."""
    sys.stdout.write(prompt)
    sys.stdout.flush()
    if compat.WINDOWS:
        return _typed(shown=True)
    ready, _, _ = select.select([sys.stdin], [], [], ASK_SECONDS)
    if not ready:
        sys.stdout.write("\n")
        raise NoAnswer(NO_ANSWER)
    line = sys.stdin.readline()
    if not line:
        raise EOFError
    return line.rstrip("\n")


def terminal_secret(prompt: str) -> str:
    """getpass with a time limit: the prompt, then one line from standard
    input with the terminal's echo off, waited for at most ASK_SECONDS. The
    echo is put back however it ends (an answer, the time-out, Ctrl-C). Set-up
    holds the reader's lock while it waits for the token too. On input that
    is not a terminal there is no echo to turn off. Raises NoAnswer on
    time-out and EOFError at the end of input."""
    sys.stdout.write(prompt)
    sys.stdout.flush()
    if compat.WINDOWS:
        return _typed(shown=False)
    try:
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
    except (OSError, ValueError, termios.error):
        fd = old = None                 # not a terminal: nothing is echoed
    try:
        if old is not None:
            quiet = list(old)
            quiet[3] = old[3] & ~termios.ECHO
            termios.tcsetattr(fd, termios.TCSAFLUSH, quiet)
        ready, _, _ = select.select([sys.stdin], [], [], ASK_SECONDS)
        line = sys.stdin.readline() if ready else None
    finally:
        if old is not None:
            termios.tcsetattr(fd, termios.TCSAFLUSH, old)
        sys.stdout.write("\n")          # the Enter typed was not echoed
        sys.stdout.flush()
    if line is None:
        raise NoAnswer(NO_ANSWER)
    if not line:
        raise EOFError
    return line.rstrip("\n")


def _one_line(value, limit: int = NAME_MAX) -> str:
    return store.one_line(value, limit)


def _text(failure) -> str:
    """A TelegramError's description as one line, cut to DETAIL_MAX."""
    return _one_line(getattr(failure, "description", ""), DETAIL_MAX)


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _yes(answer) -> bool:
    return isinstance(answer, str) and answer.strip().lower() in ("y", "yes")


def _asked(ask, prompt: str) -> str:
    try:
        return ask(prompt)
    except EOFError:                    # Ctrl-D: no
        return ""


# ------------------------------------------------------------------ set-up ----

def setup(backlog_path, ask=None, secret_in=None, out=print, now=None,
          wait_seconds: int = 120, api=None, isatty=None) -> bool:
    """Set up the computer's Telegram bot, talking to the operator through
    `ask` (terminal_ask by default: a question waits at most ASK_SECONDS,
    then nothing is saved), `secret_in` (the token, never shown;
    terminal_secret by default, bounded the same way) and `out`. `now` is the
    clock (a callable; store.now_utc by default); `api` points the client
    elsewhere (tests: the local fake); `isatty` says whether standard input
    is a terminal (compat.is_terminal by default).

    Holds the reader's lock throughout, so no tick takes the operator's
    message. Reads the token, checks it with getMe, confirms whatever was
    already queued for the bot (that is old, whatever the clocks say),
    then waits up to `wait_seconds` for a message in a private chat with
    the bot, shows its sender and asks "Is this you?". On yes: writes the
    secret (sender, chat and the bot's id stored apart), stores the offset
    past that message (with offsetAt, and the old bot's stops forgotten;
    for another bot its measured facts too), registers the project, then
    sends the completion message, registers the /stop command with
    setMyCommands (a failure is a printed note), and prints the next steps.
    Returns True
    when the secret was saved, False when the operator said no (nothing
    saved). Every other refusal raises BacklogError, one line that never
    holds the token; nothing is saved. Ctrl-C is one such line too, saying
    what was saved."""
    clock = now or store.now_utc
    ask = ask or terminal_ask
    secret_in = secret_in or terminal_secret
    path = Path(backlog_path)
    if not (isatty or (lambda: compat.is_terminal(sys.stdin)))():
        raise core.BacklogError("set-up reads the bot's token from the keyboard: run it in your "
                                "own terminal, not through a pipe or another program"
                                + (". On Windows that is PowerShell or Windows Terminal: Git "
                                   "Bash's own window cannot be asked" if compat.WINDOWS else ""))
    if not path.is_file():
        raise core.BacklogError(f"no backlog at {path}")
    saved: list = []                    # what was written, for an interruption
    try:
        with telegram.reader_lock() as held:
            if not held:
                raise core.BacklogError(
                    f"the reader job is running: run `factory telegram {path} uninstall` first "
                    f"(with no job installed, a tick is reading Telegram: try again in a minute)")
            return _setup(path, ask, secret_in, out, clock, wait_seconds, api, saved)
    except NoAnswer:                    # the token and every question come before any save
        raise core.BacklogError(NO_ANSWER) from None
    except KeyboardInterrupt:
        if not saved:
            raise core.BacklogError(INTERRUPTED) from None
        if "reader" not in saved:
            raise core.BacklogError(f"interrupted; the secret was saved to "
                                    f"{telegram.secret_path()}, but the reader's state was "
                                    f"not: run set-up again") from None
        raise core.BacklogError(f"interrupted; the secret was saved to "
                                f"{telegram.secret_path()} and the reader's state with it; the "
                                f"bot may not have written to you: try it with `factory "
                                f"telegram {path} test`") from None


def _setup(path, ask, secret_in, out, clock, wait_seconds, api, saved) -> bool:
    old = telegram.load_secret()
    if old is not None:
        out(f"A bot is already set up on this computer: "
            f"@{_one_line(old.get('botUsername')) or '(name unknown)'}.")
        if not _yes(_asked(ask, "Replace it? [y/N] ")):
            out("Nothing was changed.")
            return False
    out("In Telegram, create a bot with @BotFather (/newbot) and copy the token it gives you.")
    try:
        token = secret_in("Bot token (it is not shown as you type or paste): ")
    except EOFError:
        token = ""
    token = token.strip() if isinstance(token, str) else ""
    if not (BOT_TOKEN_RE.fullmatch(token) and token.isascii()):
        raise core.BacklogError("that does not look like a bot token (BotFather gives digits, "
                                "a colon, then letters, digits, _ and -); nothing was saved")
    candidate = {"version": 1, "token": token}
    if api:
        candidate["api"] = api
    bot, bot_id = _bot_name(candidate)
    same = old if old is not None and old.get("botId") == bot_id else None
    offset = _drain(candidate, same, clock, out)
    out(f"Send any message to @{bot} now, from your own account, in a private chat with the "
        f"bot (waiting up to {wait_seconds} seconds).")
    found = _await_message(candidate, clock, offset, wait_seconds, out, bot)
    if found is None:
        raise core.BacklogError(f"nobody wrote to @{bot} within {wait_seconds} seconds; nothing "
                                f"was saved: run set-up again")
    message, offset = found
    sender, chat = message["from"], message["chat"]
    first = _one_line(sender.get("first_name")) or "(no first name)"
    username = _one_line(sender.get("username"))
    out(f"The message came from {first} "
        + (f"(@{username})" if username else "(no username)") + f", id {sender['id']}.")
    if not _yes(_asked(ask, "Is this you? [y/N] ")):
        out("Nothing was saved. Run set-up again and send the message from your own account.")
        return False
    secret = {"version": 1, "token": token, "senderId": sender["id"], "chatId": chat["id"],
              "botUsername": bot, "botId": bot_id}
    if api:
        secret["api"] = api
    another = old is None or old.get("botId") != bot_id
    failure = None
    try:
        telegram.save_secret(secret)
    except OSError as e:
        failure = e
    if failure is not None:
        raise core.BacklogError(f"the secret could not be written to {telegram.secret_path()} "
                                f"({failure.strerror or type(failure).__name__}); nothing was "
                                f"saved")
    saved.append("secret")
    _settle_reader(path, offset, clock(), another)
    saved.append("reader")
    out(f"Saved to {telegram.secret_path()} (readable only by you).")
    if old is not None and _whole(old.get("botId")) and old["botId"] != bot_id:
        out(REPLACED)                   # a different, known bot was replaced
    failure = None
    try:
        telegram.call(secret, "sendMessage", {"chat_id": secret["chatId"], "text": COMPLETE})
    except telegram.TelegramError as e:
        failure = e
    if failure is None:
        out(f"Set-up is complete: @{bot} has written to you on Telegram.")
    else:
        out(f"The secret is saved, but the bot could not write to the chat ({failure.kind}): "
            f"{_text(failure)}")
    failure = None
    try:
        telegram.call(secret, "setMyCommands", {"commands": COMMANDS})
    except telegram.TelegramError as e:
        failure = e
    if failure is not None:
        out(f"Note: /stop could not be added to the bot's menu ({failure.kind}): "
            f"{_text(failure)}; typing /stop still works")
    out("Next steps:")
    out(f"  1. Try the round trip on Telegram: backlog.py factory telegram {path} test")
    out(f"  2. Install the reader job, so answers arrive within seconds: "
        f"backlog.py factory telegram {path} install")
    out(f"  3. Switch Telegram on for this project: set notify.telegram to \"on\" in the settings "
        f"(print them with: backlog.py factory config {path}; save them with: "
        f"backlog.py factory config {path} --set FILE)")
    return True


def _bot_name(candidate: dict) -> tuple:
    """(the bot's username, its id) from getMe. Raises BacklogError,
    outside the handler of the client's error, when the token is refused
    or Telegram cannot be reached."""
    failure, me = None, None
    try:
        me = telegram.call(candidate, "getMe")
    except telegram.TelegramError as e:
        failure = e
    if failure is not None:
        if failure.kind == "unauthorized":
            raise core.BacklogError("the token was not accepted by Telegram: copy it again from "
                                    "BotFather; nothing was saved")
        if failure.status == 404:       # no bot has that token
            raise core.BacklogError("Telegram did not accept that token: copy it again from "
                                    "BotFather; nothing was saved")
        raise core.BacklogError(f"Telegram could not be reached ({failure.kind}): "
                                f"{_text(failure)}; nothing was saved")
    bot = _one_line(me.get("username")) if isinstance(me, dict) else ""
    bot_id = me.get("id") if isinstance(me, dict) else None
    if not bot or not _whole(bot_id):
        raise core.BacklogError("Telegram's answer named no bot; nothing was saved")
    return bot, bot_id


def _read(candidate, params: dict, wait: int):
    """One getUpdates; a failure raises BacklogError."""
    failure, updates = None, None
    try:
        updates = telegram.call(candidate, "getUpdates", params,
                                timeout=wait + telegram.SOCKET_SLACK)
    except telegram.TelegramError as e:
        failure = e
    if failure is not None:
        raise core.BacklogError(f"reading Telegram failed ({failure.kind}): "
                                f"{_text(failure)}; nothing was saved")
    return updates if isinstance(updates, list) else []


def _ids(updates) -> list:
    return [u["update_id"] for u in updates
            if isinstance(u, dict) and _whole(u.get("update_id")) and u["update_id"] >= 0]


def _drain(candidate, same, clock, out):
    """Confirm whatever was queued for the bot before the operator was
    asked to write: getUpdates with no wait, until a batch comes back empty
    (at most DRAIN_MAX batches). Returns the offset past it, None when
    nothing was queued.

    `same` is the saved secret when it belongs to this very bot, else None.
    Then the operator's /stops in each batch are applied before the batch
    is confirmed (the reader's _apply_stops, with that secret), and one line
    says how many other updates were discarded (a press among them is lost).
    Another bot's queue is only confirmed: it held nothing of the factory."""
    offset, stopped, discarded = None, False, 0
    for _ in range(DRAIN_MAX):
        params = {"timeout": 0, "allowed_updates": list(telegram.ALLOWED_UPDATES)}
        if offset is not None:
            params["offset"] = offset
        updates = _read(candidate, params, 0)
        ids = _ids(updates)
        if not ids:
            break
        if same is not None:
            stops = set()
            try:
                stops, fresh = telegram._apply_stops(same, updates, clock())
                stopped = stopped or fresh
            except OSError:             # the stop is set; only its record failed
                stopped = stopped or store.machine_stopped() is not None
            discarded += len([i for i in ids if i not in stops])
        offset = max(offset or 0, max(ids) + 1)
    if stopped:
        out(STOPPED)
    if discarded:
        out(DISCARDED.format(n=discarded, s="s were" if discarded != 1 else " was"))
    return offset


def _await_message(candidate, clock, offset, wait_seconds, out, bot):
    """(message, the offset past it) for the first message in a private
    chat, from a person, read from `offset` (past what was queued before);
    None when `wait_seconds` pass first. Every update before it is
    confirmed and skipped; a message from a group says once that a private
    chat is needed. A failure to read raises BacklogError."""
    deadline = clock() + timedelta(seconds=wait_seconds)
    group_seen = False
    while True:
        remaining = (deadline - clock()).total_seconds()
        if remaining <= 0:
            return None
        wait = int(max(0, min(SETUP_POLL_SECONDS, remaining)))
        params = {"timeout": wait, "allowed_updates": list(telegram.ALLOWED_UPDATES)}
        if offset is not None:
            params["offset"] = offset
        for update in _read(candidate, params, wait):
            update_id = update.get("update_id") if isinstance(update, dict) else None
            if not _whole(update_id) or update_id < 0:
                continue
            offset = max(offset or 0, update_id + 1)
            message = update.get("message")
            if not isinstance(message, dict):
                continue
            chat, sender = message.get("chat"), message.get("from")
            if not isinstance(chat, dict) or not _whole(chat.get("id")):
                continue
            if chat.get("type") != "private":
                if not group_seen:
                    out(f"A message came from a group. Set-up needs a private chat with the "
                        f"bot: open @{bot} in Telegram and send it a message there.")
                    group_seen = True
                continue
            if (not isinstance(sender, dict) or not _whole(sender.get("id"))
                    or sender.get("is_bot") is True):
                continue
            return message, update_id + 1


def _settle_reader(path: Path, offset: int, now, another: bool) -> None:
    """Store the offset past the operator's message, with its offsetAt,
    replacing whatever was stored (an old bot's offset may be higher, and
    _store_offset would keep it), forget the old bot's /stop updates and the
    reader's standing read error (and, for `another` bot, its measured facts
    and its last test press), and register the project."""

    def change(state):
        state.update(offset=offset, offsetAt=store.iso(now), stopsApplied={}, readerError=None)
        if another:
            state.update(measured=None, test=None)

    failure = None
    try:
        telegram.update_reader_state(change)
        telegram.register(path, now)
    except OSError as e:
        failure = e
    if failure is not None:
        raise core.BacklogError(f"the secret is saved, but the reader's state could not be "
                                f"written ({failure.strerror or type(failure).__name__}): run "
                                f"set-up again")


# ---------------------------------------------------------- the live test ----

CHECKS = ("bot", "send", "button-64", "button-65", "press", "edit", "edit-unchanged",
          "two-readers")
PRESS_POLL_SECONDS = 5             # each read while waiting for the press waits this long
PRESS_SLEEP_SECONDS = 1            # and this between reads
TWO_READERS_POLL = 2               # the long poll of the two getUpdates at once
TWO_READERS_GAP = 0.5              # the second starts this long after the first
TEST_TEXT = "Backlog factory test: press either button."
EDITED = "Backlog factory test: this message was edited."
CLOSING = "Backlog factory test: finished. The results are in the terminal."
MARKS = {True: "ok  ", False: "FAIL", None: "--  "}


def live_test(backlog_path, out=print, wait_seconds: int = 60, now=None,
              sleep=time.sleep) -> list:
    """Try the bot on the service and measure what the design assumes.
    Returns one {"name", "ok", "detail"} per CHECKS, in that order; `ok` is
    None for a step that could not run (the lock is held, nobody pressed in
    time), with the reason. The facts are stored in the reader's state under
    `measured` with the date; none holds the token, a chat id or a sender
    id. Every message sent is deleted or edited to CLOSING at the end, also
    when a step failed. `now` is the clock, `sleep` the wait between reads
    (both injected by tests). Raises BacklogError when no bot is set up,
    and on Ctrl-C (INTERRUPTED: what was sent is tidied, nothing is kept;
    TIDY_INTERRUPTED when the Ctrl-C came while tidying up)."""
    clock = now or store.now_utc
    secret = telegram.load_secret()
    if secret is None:
        raise core.BacklogError(f"no bot is set up: run `factory telegram {backlog_path} setup` "
                                f"first")
    started = clock()
    results: dict = {}

    def note(name, ok, detail):
        results[name] = {"name": name, "ok": ok, "detail": _clean(detail, secret)}

    sent: list = []                     # (message id, "delete" or "close")
    interrupted = False
    try:
        _checks(secret, note, sent, out, clock, sleep, wait_seconds)
    except KeyboardInterrupt:           # nothing is kept, but what was sent is tidied
        interrupted = True
    finally:
        tidied = True
        try:
            _tidy(secret, sent, out)
        except KeyboardInterrupt:       # a second Ctrl-C, or the first one here
            tidied, interrupted = False, True
        checks = [results.get(name) or {"name": name, "ok": None, "detail": "not run"}
                  for name in CHECKS]
        if not interrupted:
            _keep(checks, started, out)
    if not tidied:
        raise core.BacklogError(TIDY_INTERRUPTED)
    if interrupted:
        raise core.BacklogError(INTERRUPTED)
    return checks


def _keep(checks: list, started, out) -> None:
    """Store the facts under `measured` and print them."""
    measured = {"date": store.iso(started)[:10], "at": store.iso(started), "checks": checks}
    try:
        telegram.update_reader_state(lambda state: state.update(measured=measured))
        kept = f"The results are kept in {telegram.reader_state_path()} under \"measured\"."
    except OSError as e:
        kept = f"The results could not be kept ({e.strerror or type(e).__name__})."
    for check in checks:
        out(f"{MARKS[check['ok']]} {check['name']}: {check['detail']}")
    out(kept)


def _clean(detail, secret: dict) -> str:
    """One line, without the token, the chat id or the sender id."""
    text = telegram.scrub(_one_line(detail, DETAIL_MAX), secret.get("token"))
    for key in ("chatId", "senderId"):
        value = str(secret.get(key))
        if len(value.lstrip("-")) >= 4:
            text = text.replace(value, "<id>")
    return text


def _checks(secret, note, sent, out, clock, sleep, wait_seconds) -> None:
    chat = secret["chatId"]
    failure = None
    try:
        me = telegram.call(secret, "getMe")
    except telegram.TelegramError as e:
        failure = e
    if failure is not None:
        note("bot", False, f"the bot did not answer ({failure.kind}): {_text(failure)}")
        for name in CHECKS[1:]:
            note(name, None, "not run: the bot did not answer")
        return
    bot = _one_line(me.get("username")) if isinstance(me, dict) else ""
    note("bot", True, f"@{bot or '(name unknown)'} answered")
    nonce = secrets.token_hex(8)        # the reader records t:<nonce>:<n> presses
    markup = {"inline_keyboard": [[
        {"text": "Button 1", "callback_data": f"t:{nonce}:1"},
        {"text": "Button 2", "callback_data": f"t:{nonce}:2"}]]}
    message_id, said = _send(secret, {"chat_id": chat, "text": TEST_TEXT, "reply_markup": markup})
    if message_id is not None:
        sent.append((message_id, "close"))
        note("send", True, "a message with two buttons was sent")
    else:
        note("send", False, f"the message was refused {said}")
    for size in (64, 65):
        _button(secret, chat, nonce, size, note, sent)
    if message_id is None:
        for name in ("press", "edit", "edit-unchanged"):
            note(name, None, "not run: the test message was not sent")
    else:
        out(f"Press either button on the test message from @{bot} now (waiting up to "
            f"{wait_seconds} seconds).")
        note("press", *_await_press(nonce, clock, sleep, wait_seconds))
        _edits(secret, chat, message_id, note)
    with telegram.reader_lock() as held:
        if not held:
            note("two-readers", None, "not run: another reader holds the lock")
        else:
            first, second = _two_reads(secret, sleep, clock())
            note("two-readers", True, f"two getUpdates at once: the first {first}; the second "
                                      f"{second}")


def _send(secret, params) -> tuple:
    """(message id, None) for a message Telegram accepted, else (None, the
    reason: "(<kind>): <description>")."""
    failure, result = None, None
    try:
        result = telegram.call(secret, "sendMessage", params)
    except telegram.TelegramError as e:
        failure = e
    if failure is not None:
        return None, f"({failure.kind}): {_text(failure)}"
    message_id = result.get("message_id") if isinstance(result, dict) else None
    return (message_id, None) if _whole(message_id) else (None, "(other): no message id came back")


def _button(secret, chat, nonce, size, note, sent) -> None:
    """A message with one button whose data is `size` bytes, built by hand
    (button_data refuses over 64). Telegram documents 64 as the limit."""
    data = f"t:{nonce}:".ljust(size, "0")       # not a press the reader acts on
    name = f"button-{size}"
    failure, result = None, None
    try:
        result = telegram.call(secret, "sendMessage", {
            "chat_id": chat, "text": f"Backlog factory test: a button whose data is {size} bytes.",
            "reply_markup": {"inline_keyboard": [[{"text": f"{size} bytes",
                                                   "callback_data": data}]]}})
    except telegram.TelegramError as e:
        failure = e
    message_id = result.get("message_id") if isinstance(result, dict) else None
    if _whole(message_id):
        sent.append((message_id, "delete"))
    if failure is not None and failure.kind != "bad-request":
        note(name, False, f"could not be tried ({failure.kind}): {_text(failure)}")
    elif failure is not None:
        note(name, size > 64, f"a button whose data is {size} bytes was refused: "
                              f"{_text(failure)}")
    else:
        note(name, size <= 64, f"a button whose data is {size} bytes was accepted"
             + ("" if size <= 64 else ", though Telegram's documentation says it is refused"))


def _await_press(nonce, clock, sleep, wait_seconds) -> tuple:
    """(ok, detail) for the operator's press on the test message. Read here
    while the reader's lock is free (read_once handles every update, as the
    reader would); while another process holds it, the press is taken from
    the reader's state, where the reader job records it."""
    deadline = clock() + timedelta(seconds=wait_seconds)
    trouble = None
    while clock() < deadline:
        found = telegram.read_once(clock(), wait=PRESS_POLL_SECONDS)
        error = found.get("error") if isinstance(found, dict) else "other"
        if error not in (None, "busy"):
            trouble = error
        record = telegram.load_reader_state().get("test")
        if isinstance(record, dict) and record.get("nonce") == nonce:
            button = record.get("button")
            if error is None and found.get("handled"):
                return True, f"button {button} was pressed and acknowledged (read by this test)"
            return True, (f"button {button} was pressed (read by the reader job, which "
                          f"acknowledges it)")
        sleep(PRESS_SLEEP_SECONDS)
    if trouble is not None:
        return False, f"no press was read: reading Telegram failed ({trouble})"
    return None, f"nobody pressed a button within {wait_seconds} seconds"


def _edits(secret, chat, message_id, note) -> None:
    params = {"chat_id": chat, "message_id": message_id, "text": EDITED}
    failure = None
    try:
        telegram.call(secret, "editMessageText", params)
    except telegram.TelegramError as e:
        failure = e
    if failure is not None:
        refused = "was refused" if failure.kind == "bad-request" else \
            f"could not be made ({failure.kind})"
        note("edit", False, f"the edit {refused}: {_text(failure)}")
        note("edit-unchanged", None, "not run: the first edit failed")
        return
    note("edit", True, "the message was edited")
    try:
        telegram.call(secret, "editMessageText", params)
    except telegram.TelegramError as e:
        failure = e
    if failure is None:
        note("edit-unchanged", True, "an edit that changes nothing was accepted")
    elif failure.kind == "bad-request":
        note("edit-unchanged", True, f"an edit that changes nothing was refused: "
                                     f"{_text(failure)}")
    else:
        note("edit-unchanged", False, f"could not be tried ({failure.kind}): "
                                      f"{_text(failure)}")


def _two_reads(secret, sleep, now) -> tuple:
    """Two getUpdates at once, in two threads, the second TWO_READERS_GAP
    after the first, each with a TWO_READERS_POLL long poll. They send the
    offset a read would send (sendable_offset), so what they confirm was
    handled already and what was handled does not come back to cut the long
    poll short. Returns what each got, in words. The caller holds the
    reader's lock."""
    found = ["did not answer in time", "did not answer in time"]
    params = {"timeout": TWO_READERS_POLL, "allowed_updates": list(telegram.ALLOWED_UPDATES)}
    offset = telegram.sendable_offset(telegram.load_reader_state(), now)
    if offset is not None:
        params["offset"] = offset

    def read(index):
        try:
            telegram.call(secret, "getUpdates", params,
                          timeout=TWO_READERS_POLL + telegram.SOCKET_SLACK)
            found[index] = "answered"
        except telegram.TelegramError as e:
            found[index] = f"was refused ({e.kind}): {_text(e)}"
        except Exception as e:          # a thread must not die with a traceback
            found[index] = f"failed ({type(e).__name__})"

    threads = [threading.Thread(target=read, args=(i,), daemon=True) for i in range(2)]
    threads[0].start()
    sleep(TWO_READERS_GAP)
    threads[1].start()
    for thread in threads:
        thread.join(TWO_READERS_POLL + telegram.SOCKET_SLACK + 5)
    return found[0], found[1]


def _tidy(secret, sent, out) -> None:
    """Delete each message marked so, and edit the test message to CLOSING
    with no buttons. A message that cannot be deleted is edited instead;
    one that cannot be tidied is named on `out`."""
    for message_id, how in sent:
        key = {"chat_id": secret["chatId"], "message_id": message_id}
        if how == "delete":
            try:
                telegram.call(secret, "deleteMessage", key)
                continue
            except telegram.TelegramError:
                pass                    # edited instead, below
        failure = None
        try:
            telegram.call(secret, "editMessageText", dict(key, text=CLOSING))
        except telegram.TelegramError as e:
            failure = e
        if failure is not None and "not modified" not in failure.description:
            out(f"A test message could not be tidied ({failure.kind}): {_text(failure)}")


# ------------------------------------------------------------------ status ----

def status_lines(backlog_path, run=subprocess.run, home=None) -> list:
    """`factory telegram <path> status`: the bot, the secret file's mode,
    the reader job, this project's notify settings, its last send and read
    errors (with the sends Telegram refuses), the reader job's standing
    read error (only while the job is installed: else the tick reads, and
    its own read error is the truth), when a read last completed, and the measured facts. Nothing secret, and every text read
    from a file is one line. Reads only; works for a backlog that is not
    there."""
    import factory_install as install   # here: it imports the factory
    path = Path(backlog_path)
    lines = []
    secret = telegram.load_secret()
    if secret is not None:
        lines.append(f"bot: @{_one_line(secret.get('botUsername')) or '(name unknown)'}")
    else:
        lines.append(f"bot: none is set up; run: factory telegram {path} setup")
    lines += _secret_lines()
    lines.append(f"reader job: {install.reader_status(run, home)}")
    try:
        notify = store.load_config(path)["notify"]
    except core.BacklogError as e:
        lines.append(f"notify (this project): the settings cannot be read: "
                     f"{_one_line(str(e), DETAIL_MAX)}")
    else:
        quiet = ", ".join(f"{w['start']}-{w['end']} {w['tz']} ({', '.join(w['days'])})"
                          for w in notify["quiet"]) or "none"
        lines.append(f"notify (this project): telegram {notify['telegram']}, detail "
                     f"{notify['detail']}, quiet hours {quiet}, digest at "
                     f"{notify['digest']['at']} {notify['digest']['tz']}")
    notified = store.load_state(path).get("notified")
    notified = notified if isinstance(notified, dict) else {}
    for key, name in (("error", "last send error"), ("readError", "last read error")):
        value = notified.get(key)
        lines.append(f"{name}: {_one_line(value, DETAIL_MAX) or 'none'}")
        refused = notified.get("refused")
        if key == "error" and isinstance(refused, dict) and refused:
            lines.append(f"refused sends: {len(refused)}")
    error = install.reader_error(home)  # None while no reader job is installed
    lines.append(f"reader error: {error[1] if error else 'none'}")
    reader = telegram.load_reader_state()
    lines.append(f"last read: {_one_line(reader.get('readAt'), 32) or 'never'}")
    measured = reader.get("measured")
    checks = measured.get("checks") if isinstance(measured, dict) else None
    if not isinstance(checks, list):
        lines.append(f"measured: nothing yet; run: factory telegram {path} test")
    else:
        lines.append(f"measured on {_one_line(measured.get('date'), 10) or 'an unknown day'}:")
        for check in checks:
            if isinstance(check, dict):
                ok = check.get("ok")
                mark = MARKS[ok] if ok is True or ok is False else MARKS[None]
                lines.append(f"  {mark} {_one_line(check.get('name'), 32)}: "
                             f"{_one_line(check.get('detail'), DETAIL_MAX)}")
    return lines


def _secret_lines() -> list:
    """The secret file's line: its path and mode, or what is wrong with it.
    Nothing when there is no file."""
    if store.machine_escaped():
        return []
    path = telegram.secret_path()
    try:
        info = path.stat()
    except FileNotFoundError:
        return []
    except OSError as e:
        return [f"secret: {path} cannot be read ({e.strerror})"]
    mode = stat.S_IMODE(info.st_mode)
    if mode != 0o600 and not compat.WINDOWS:
        return [f"secret: {path}, mode {mode:o} (it must be 600: run chmod 600 on it)"]
    problem = telegram.secret_problem()
    if problem is not None:
        return [f"secret: {problem}"]
    return [f"secret: {path}" + ("" if compat.WINDOWS else ", mode 600")]
