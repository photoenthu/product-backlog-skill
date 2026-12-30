#!/usr/bin/env python3
"""Local HTTP server for the new-product-backlog editor. Binds to 127.0.0.1
only. Every mutating route calls the same `core` functions the CLI uses, so
Python remains the sole writer. Pure stdlib.

Routes:
  GET    /                      -> editor.html
  GET    /api/backlog           -> full backlog JSON
  GET    /api/schema            -> JSON schema
  GET    /api/meta              -> {"path": "<abs backlog path>", "root": "<project root>"}
  GET    /file?path=<rel>       -> a project file (relative artifact link),
                                   confined to the project root; active content
                                   types (html/svg/xml) served as inert text
  POST   /api/items             -> add item        (body: item fields)
  PATCH  /api/items/<id>        -> edit item        (body: changed fields); the
                                   backlog, plus left (a sentence) when
                                   manualOnly took the item out of the factory
  DELETE /api/items/<id>?mode=discard|hard -> discard (default) or hard-delete

  Auto-prioritize (formats owned by prioritize.py):
  POST   /api/step              -> what only the operator can do on an item: add a
                                   step, or tick one off (body: {id, do: add,
                                   when, text, why?} or {id, do: done |
                                   not-needed, step, text, note?}; text is the
                                   one shown, 409 when it is another by now);
                                   {backlog, summary}
  GET    /api/prioritize            -> {goals: {text, path}, proposal, learnings}
  PUT    /api/prioritize/goals      -> write outcome-goals.md   (body: {text})
  POST   /api/prioritize/decide     -> apply decisions on the pending proposal
                                       (body: {accept: [id], reject: [{id, reason}]})
                                       -> {backlog, prioritize, applied, skipped}
  POST   /api/prioritize/learnings  -> record a manual priority change
                                       (body: {itemId, from, to, reason})
  DELETE /api/prioritize/learnings/<id> -> delete one event (L-) or principle (P-)

  The editor commits its own files (gitsync.py):
  GET    /api/git               -> {state, branch, commit, pending, reason}
  POST   /api/git/commit        -> commit now, then the same status

  The backlog factory (formats owned by factory*.py):
  GET    /api/factory           -> status: config, state, stopped, blackout,
                                   board, recent events, 14 days of totals, and
                                   budget (the account's windows against their
                                   reserve, this week's spend by model family
                                   against the share; null when it cannot be read).
                                   state.hold is the hold record, or null
  POST   /api/factory/stop      -> set the stop switch, end the current run
  POST   /api/factory/resume    -> clear the stop switch, and a hold only the
                                   operator can end or one raised on a model;
                                   the status, plus resume:
                                   {cleared, holdCleared, busy, hold}
  POST   /api/factory/go-on     -> merge again although a deploy failed or does
                                   not end: that very run is passed over; the
                                   status
  GET    /api/factory/settings  -> what the settings tab draws: the settings,
                                   their defaults, the topics with their words
                                   and controls (factory_settings.shown); it
                                   runs no git, unlike /api/factory
  POST   /api/factory/settings  -> save what changed, all or none (body:
                                   {changes: [{path, was, to}]}); the same as the
                                   GET. 409 when a setting is no longer its `was`:
                                   {error, keys, settings}. 400 for a value that
                                   is refused: {error, problems: [{key, text}]}
  PUT    /api/factory/config    -> 410: what a page from before 0.27.0 sends
  POST   /api/factory/review    -> the operator's answer to an item waiting at
                                   decide (body: {id, action: accept|send-back|
                                   remove, since, route?, groom?, note?, stale?};
                                   since is the board entry's stageSince, and 409
                                   when the item has moved since; stale true says
                                   the card was sent back as out of date); the
                                   status, plus settled: {item, action, stage,
                                   route, status, and split (the new ids) or
                                   mergedInto when an accept carried one out,
                                   and left: what stays on GitHub}
  POST   /api/factory/decide    -> the operator answers a decision, disputes an
                                   assumption or says Continue (body: {id, since,
                                   and one of: decision with option or text;
                                   assumption (from 1) with text; continue: true;
                                   note? and precedent? with the first two}; 409
                                   when the item has moved since); the status,
                                   plus settled: {item, decision (null for
                                   continue), stage, summary}
  POST   /api/factory/drawing   -> the operator approves the drawing of a new
                                   screen, asks for changes or asks for a mock
                                   page of it (body: {id, since, action:
                                   approve|change|mock, note (change only)});
                                   409 when the item has moved since; the status,
                                   plus settled: {item, action, stage, summary}
  GET    /api/factory/mock?id=BL-012 -> the mock page of that item's drawing, a
                                   page of its own that runs nothing (MOCK_POLICY),
                                   checked again as it is read; 404 and one plain
                                   sentence when it is not on this computer
  POST   /api/factory/note      -> the weekly note: have one written now, add a
                                   suggestion to the backlog or turn it down
                                   (body: {action: write} or {action: add|dismiss,
                                   note, sign}: the note's `at` and the sign's
                                   key as the status gave them); 409 when another
                                   note has come since; the status, plus settled:
                                   {action, summary, item (add only)}
  POST   /api/factory/precedents/retire -> retire a precedent (body: {id: D-NNN});
                                   the status, plus retired: the id
  POST   /api/factory/pr        -> the operator's action on a pull request at
                                   merge (body: {id, since, action: open|send-back,
                                   note (send-back only)}); open pushes and opens
                                   it before the write lock is taken and only
                                   records it inside; 409 when the item has moved
                                   since; the status, plus settled: {item, action,
                                   line}
  POST   /api/factory/clear-door -> remove a recorded door today's door check
                                   no longer finds (body: {id, since}); what the
                                   build changed is read before the write lock;
                                   409 when the item has moved or was built again
                                   since; the status, plus settled: {item, action:
                                   "clear-door", line}

Only requests addressed to localhost are answered (the Host header must be
127.0.0.1, localhost or [::1]), and a write that carries an Origin header must
come from this server's own page. Both checks run before the body is read or any
lock is taken, so a web page the operator visits can neither write nor wait on us.

The item routes return the full, updated backlog (200) or {"error": msg} (400)
on a BacklogError. After every successful write the handler records one summary
line with the committer, which batches them into a single path-limited commit.

`run_server` auto-selects a free port: it starts at the requested port and
scans upward to the first one that's available, so a busy port never crashes
the editor.
"""
from __future__ import annotations

import errno
import json
import mimetypes
import socket
import subprocess
import sys
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

import compat
import core
import factory
import factory_asks
import factory_decisions
import factory_deploy
import factory_events
import factory_intake
import factory_merge
import factory_mock
import factory_note
import factory_settings
import factory_stages
import factory_steps
import factory_store
import factory_wireframe
import prioritize

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"
EDITOR_HTML = TEMPLATE_DIR / "editor.html"
SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema" / "product-backlog.schema.json"

# camelCase (wire) -> snake_case (core kwarg) for POST/PATCH bodies.
FIELD_MAP = {
    "name": "name", "description": "description", "status": "status",
    "priority": "priority", "dependencies": "dependencies",
    "doNotBuildBefore": "do_not_build_before", "notes": "notes",
    "artifacts": "artifacts", "manualOnly": "manual_only",
}

# Host names the editor answers to (a request for any other is refused).
_LOCAL_HOSTS = ("127.0.0.1", "localhost", "[::1]")

# Content types that could execute script in the editor's own origin (and thus
# reach the mutating /api routes) are served as inert text/plain instead.
_ACTIVE_TYPES = {"text/html", "application/xhtml+xml", "image/svg+xml", "application/xml"}


# Windows keeps this list in its registry, where any program can change it, so
# there Python's own list is used.
_MIME = mimetypes.MimeTypes() if compat.WINDOWS else mimetypes


def _windows_spelling(rel: str) -> bool:
    """Whether an artifact's path is spelled in a way only Windows reads: a
    backslash, a drive or another stream of a file ("C:x", "x::$DATA"), or a
    device's name ("NUL"). Links in the backlog are written with "/"."""
    if "\\" in rel or ":" in rel:
        return True
    for part in rel.split("/"):
        if part.rstrip(" .") != part and part not in (".", ".."):
            return True             # Windows drops them: "x.html." is x.html
        if part.split(".")[0].strip().upper() in _DEVICES:
            return True
    return False


_DEVICES = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$",
            *(f"{name}{n}" for name in ("COM", "LPT") for n in "0123456789\u00b9\u00b2\u00b3")}


def project_root(backlog_path: Path) -> Path:
    """Resolve the base directory that relative artifact paths are served from.

    Prefers the git toplevel of the backlog's directory; failing that, if the
    backlog sits at the conventional `<root>/docs/backlog/<file>`, returns that
    `<root>`; otherwise the backlog file's own directory."""
    p = Path(backlog_path).resolve()
    d = p.parent
    try:
        out = subprocess.run(
            ["git", "-C", str(d), "rev-parse", "--show-toplevel"],
            capture_output=True, check=True, **compat.TEXT,
        )
        top = out.stdout.strip()
        if top:
            return Path(top).resolve()
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        pass
    if d.name == "backlog" and d.parent.name == "docs":
        return d.parent.parent
    return d


def review_args(body: dict) -> dict:
    """The keyword arguments for factory_intake.review from a request body,
    with every type checked, so a bad body is refused before any lock. The
    rules on how the arguments combine, and the note's length after
    stripping, are factory_intake.checked_note's: one copy of each rule.
    `since` is required: the stageSince of the board entry the operator
    acted on."""
    item_id = body.get("id")
    if not (isinstance(item_id, str) and item_id):
        raise core.BacklogError("id must be a non-empty string")
    action = body.get("action")
    if not (isinstance(action, str) and action in factory_intake.REVIEW_ACTIONS):
        raise core.BacklogError("action must be accept, send-back or remove")
    route = body.get("route")
    if route is not None and not (isinstance(route, str) and route in core.ROUTES):
        raise core.BacklogError("route must be one of " + ", ".join(core.ROUTES))
    groom = body.get("groom", True)
    if not isinstance(groom, bool):
        raise core.BacklogError("groom must be true or false")
    note = body.get("note")
    if note is not None and not isinstance(note, str):
        raise core.BacklogError("note must be a string")
    since = body.get("since")
    if not isinstance(since, str):
        raise core.BacklogError("since must be a string: the stageSince of the item as "
                                "you saw it")
    stale = body.get("stale", False)
    if not isinstance(stale, bool):
        raise core.BacklogError("stale must be true or false")
    note = factory_intake.checked_note(action, route, groom, note)
    return {"item_id": item_id, "action": action, "route": route, "groom": groom, "note": note,
            "since": since, "stale": stale}


DECIDE_FIELDS = ("id", "since", "continue", "decision", "option", "text", "assumption", "note",
                 "precedent", "change", "question")
DECIDE_FORMS = ("give one of: continue true; decision with exactly one of option and text; "
                "assumption (numbered from 1) with text")


def decide_args(body: dict) -> dict:
    """What POST /api/factory/decide asks for, from a request body, with
    every type checked so a bad body is refused before any lock. `id` and
    `since` (the stageSince the operator saw) are required, then exactly one
    form: {form: "confirm"} for continue true; {form: "answer", decision,
    option, text} for a decision with exactly one of option and text;
    {form: "dispute", index, text} for an assumption (numbered from 1, as
    the CLI shows it; index counts from 0) with text. `note` and `precedent`
    (default true) go with the last two only. `change` (true) goes only with
    an answer: without it an answer to a decision answered since is refused
    (factory_decisions.answer's expect_open). `question` (the assumption's
    question as the operator saw it) goes only with a dispute. Either one
    with another form is refused as an unknown field. The texts themselves
    are checked by factory_decisions: one copy of each rule."""
    for key in body:
        if key not in DECIDE_FIELDS:
            raise core.BacklogError(f"unknown field: {key}")
    item_id = body.get("id")
    if not (isinstance(item_id, str) and item_id):
        raise core.BacklogError("id must be a non-empty string")
    since = body.get("since")
    if not isinstance(since, str):
        raise core.BacklogError("since must be a string: the stageSince of the item as "
                                "you saw it")
    cont = body.get("continue", False)
    if not isinstance(cont, bool):
        raise core.BacklogError("continue must be true or false")
    for key in ("decision", "option", "text", "note"):
        if body.get(key) is not None and not isinstance(body[key], str):
            raise core.BacklogError(f"{key} must be a string")
    assumption = body.get("assumption")
    if assumption is not None and not (isinstance(assumption, int)
                                       and not isinstance(assumption, bool)):
        raise core.BacklogError("assumption must be a whole number, counted from 1")
    precedent = body.get("precedent", True)
    if not isinstance(precedent, bool):
        raise core.BacklogError("precedent must be true or false")
    decision, option, text = body.get("decision"), body.get("option"), body.get("text")
    disputing = assumption is not None and not cont
    if "change" in body and (cont or disputing):
        raise core.BacklogError("unknown field: change")
    if "question" in body and not disputing:
        raise core.BacklogError("unknown field: question")
    if "change" in body and body["change"] is not True:
        raise core.BacklogError("change must be true, or left out")
    question = body.get("question")
    if "question" in body and not isinstance(question, str):
        raise core.BacklogError("question must be a string")
    out = {"item_id": item_id, "since": since}
    if cont:
        if any(v is not None for v in (decision, option, text, assumption)):
            raise core.BacklogError(DECIDE_FORMS)
        if "note" in body or "precedent" in body:
            raise core.BacklogError("note and precedent go only with an answer or a disputed "
                                    "assumption")
        return dict(out, form="confirm")
    out.update(note=body.get("note"), precedent=precedent, text=text)
    if assumption is not None:
        if decision is not None or option is not None or text is None:
            raise core.BacklogError(DECIDE_FORMS)
        return dict(out, form="dispute", index=assumption - 1, question=question)
    if decision is None or (option is None) == (text is None):
        raise core.BacklogError(DECIDE_FORMS)
    return dict(out, form="answer", decision=decision, option=option,
                change="change" in body)


PR_FIELDS = ("id", "since", "action", "note")
PR_ACTIONS = ("open", "send-back")


def _id_and_since(body: dict, fields) -> tuple:
    """The `id` and `since` an action on a pull request, a door or a drawing
    names, both required, after refusing any field not in `fields`."""
    for key in body:
        if key not in fields:
            raise core.BacklogError(f"unknown field: {key}")
    item_id = body.get("id")
    if not (isinstance(item_id, str) and item_id):
        raise core.BacklogError("id must be a non-empty string")
    since = body.get("since")
    if not isinstance(since, str):
        raise core.BacklogError("since must be a string: the stageSince of the item as "
                                "you saw it")
    return item_id, since


def pr_args(body: dict) -> dict:
    """What POST /api/factory/pr asks for, from a request body, with every
    type checked and the note held to the send-back's own rule
    (factory_stages.operator_line, as factory_merge.send_back holds it), so
    a bad body is refused before any lock and any network call."""
    item_id, since = _id_and_since(body, PR_FIELDS)
    action = body.get("action")
    if not (isinstance(action, str) and action in PR_ACTIONS):
        raise core.BacklogError("action must be open or send-back")
    note = body.get("note")
    if action == "open":
        if "note" in body:
            raise core.BacklogError("note goes only with send-back")
    elif note is None:
        raise core.BacklogError("a send-back needs a note")
    elif not isinstance(note, str):
        raise core.BacklogError("note must be a string")
    else:
        note = factory_stages.operator_line("note", note, core.SEND_BACK_NOTE_MAX)
    return {"item_id": item_id, "since": since, "action": action, "note": note}


DRAWING_FIELDS = ("id", "since", "action", "note")
DRAWING_ACTIONS = ("approve", "change", "mock")
MOCK_POLICY = ("sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
               "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
"""The policy a mock page is served with. The page is code's own copy of what a
model wrote (factory_mock.checked); this is the second lock: `sandbox` gives it
an origin of its own and no script, form, popup or download, and `default-src
'none'` no request but a picture the page itself holds. It does not hold back a
link to another address that a person presses: only the check refuses that one."""


def drawing_args(body: dict) -> dict:
    """What POST /api/factory/drawing asks for, from a request body, with
    every type checked and the note held to factory_wireframe.ask_change's
    own rule, so a bad body is refused before any lock."""
    item_id, since = _id_and_since(body, DRAWING_FIELDS)
    action = body.get("action")
    if not (isinstance(action, str) and action in DRAWING_ACTIONS):
        raise core.BacklogError("action must be approve, change or mock")
    note = body.get("note")
    if action != "change":
        if "note" in body:
            raise core.BacklogError("note goes only with change")
    elif note is None:
        raise core.BacklogError("asking for changes needs a note")
    elif not isinstance(note, str):
        raise core.BacklogError("note must be a string")
    else:
        note = factory_stages.operator_line("note", note, core.DRAWING_NOTE_MAX)
    return {"item_id": item_id, "since": since, "action": action, "note": note}


NOTE_ACTIONS = {"write": ("action",), "add": ("action", "note", "sign"),
                "dismiss": ("action", "note", "sign")}


def note_args(body: dict) -> dict:
    """What POST /api/factory/note asks for, from a request body, with every
    type checked, so a bad body is refused before any lock."""
    action = body.get("action")
    if not (isinstance(action, str) and action in NOTE_ACTIONS):
        raise core.BacklogError("action must be write, add or dismiss")
    fields = NOTE_ACTIONS[action]
    for key in body:
        if key not in fields:
            raise core.BacklogError(f"unknown field: {key}")
    for key in fields:
        if not (isinstance(body.get(key), str) and body[key]):
            raise core.BacklogError(f"{key} must be a non-empty string")
    return {key: body[key] for key in fields}


STEP_FIELDS = {"add": ("id", "do", "when", "text", "why"),
               "done": ("id", "do", "step", "text", "note"),
               "not-needed": ("id", "do", "step", "text", "note")}


def step_args(body: dict) -> dict:
    """What POST /api/step asks for, from a request body, with every type
    checked, so a bad body is refused before any lock."""
    act = body.get("do")
    if not (isinstance(act, str) and act in STEP_FIELDS):
        raise core.BacklogError("do must be add, done or not-needed")
    for key in body:
        if key not in STEP_FIELDS[act]:
            raise core.BacklogError(f"unknown field: {key}")
    for key in ("id", "text") + (("when",) if act == "add" else ()):
        if not (isinstance(body.get(key), str) and body[key]):
            raise core.BacklogError(f"{key} must be a non-empty string")
    for key in ("why", "note"):
        if body.get(key) is not None and not isinstance(body[key], str):
            raise core.BacklogError(f"{key} must be a string")
    if act == "add":
        factory_steps.checked(body["when"], body["text"], body.get("why"))
    elif type(body.get("step")) is not int:
        raise core.BacklogError("step must be a number")
    return body


def settle(backlog_path, args: dict, now) -> dict:
    """Call the factory_decisions function decide_args' `args` name, from
    the tab. The caller holds the write lock."""
    a = dict(args)
    form, item_id, since = a.pop("form"), a.pop("item_id"), a.pop("since")
    if form == "confirm":
        return factory_decisions.confirm(backlog_path, item_id, now, "tab", since=since)
    if form == "dispute":
        return factory_decisions.dispute(backlog_path, item_id, a["index"], a["text"], now,
                                         "tab", note=a["note"], precedent=a["precedent"],
                                         since=since, question=a["question"])
    return factory_decisions.answer(backlog_path, item_id, a["decision"], now, "tab",
                                    option=a["option"], text=a["text"], note=a["note"],
                                    precedent=a["precedent"], since=since,
                                    expect_open=not a["change"])


_EDIT_VALUE_FIELDS = ("status", "priority")
_EDIT_NAMED_FIELDS = ("name", "description", "dependencies", "doNotBuildBefore",
                      "notes", "artifacts")
_GIT_OFF = {"state": "off", "branch": None, "commit": None, "pending": 0,
            "reason": "auto-commit is not available"}


def describe_edit(before: dict, after: dict) -> str:
    """One commit-message line for an edit: status and priority show their
    values (they are what a reader of the log cares about); other fields are
    just named."""
    parts = [f"{k} {before.get(k)} -> {after.get(k)}"
             for k in _EDIT_VALUE_FIELDS if before.get(k) != after.get(k)]
    parts += [k for k in _EDIT_NAMED_FIELDS if before.get(k) != after.get(k)]
    if core.is_manual(before) != core.is_manual(after):
        parts.append("manual only" if core.is_manual(after) else "no longer manual only")
    return f"{after['id']}: " + (", ".join(parts) if parts else "edited")


def make_handler(path: Path, root: Path | None = None, committer=None):
    """`committer` is an optional gitsync.Committer. When given, its lock is
    the write lock (so a commit never lands mid-write) and every successful
    write records one line with it. With none, nothing is ever committed."""
    lock = committer.lock if committer is not None else threading.Lock()
    path = Path(path)
    base_root = Path(root).resolve() if root is not None else project_root(path)
    base_dir = path.resolve().parent  # the backlog file's own directory

    @contextmanager
    def writing():
        """The in-process write lock, then the cross-process one. `flush()`
        takes only the first, so it must not be called inside this.

        Request bodies are read before entering. The response is still sent
        inside, where it always was: moving it is a bigger change than was
        judged safe, and a client that stalls on reading it can still hold the lock."""
        with lock:
            with core.write_lock(path):
                yield

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass  # keep the console quiet

        def _allowed(self, writes: bool) -> bool:
            """The Host/Origin rule. Sends the refusal itself and returns False
            for a request that must go no further. Runs first in every do_*."""
            host = self.headers.get("Host") or ""
            name = host[:host.find("]") + 1] if host.startswith("[") else host.split(":")[0]
            if name.lower() not in _LOCAL_HOSTS:
                self._send_json(403, {"error": "this editor only answers requests "
                                               "addressed to localhost"})
                return False
            origin = self.headers.get("Origin")
            if writes and origin is not None and origin.lower() != ("http://" + host).lower():
                self._send_json(403, {"error": "cross-site request refused"})
                return False
            return True

        def _send_json(self, status, obj):
            payload = json.dumps(obj).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def _send_file(self, status, body: bytes, content_type: str):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_body(self) -> dict:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except (TypeError, ValueError):
                raise core.BacklogError("invalid Content-Length header")
            if length == 0:
                return {}
            raw = self.rfile.read(length)
            try:
                body = json.loads(raw.decode("utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                raise core.BacklogError("request body is not valid JSON")
            if not isinstance(body, dict):
                raise core.BacklogError("request body must be a JSON object")
            return body

        def _note(self, line: str) -> None:
            """Record a write for the next batched commit. Call inside the
            lock, after the save succeeded."""
            if committer is not None:
                committer.note(line)

        def _prioritize_state(self, data: dict) -> dict:
            return prioritize.state(path, data, base_root)

        def _kwargs_from_body(self, body: dict) -> dict:
            return {FIELD_MAP[k]: v for k, v in body.items() if k in FIELD_MAP}

        # ---- GET ----
        def do_GET(self):
            if not self._allowed(writes=False):
                return
            route = urlparse(self.path).path
            if route == "/":
                try:
                    self._send_file(200, EDITOR_HTML.read_bytes(), "text/html; charset=utf-8")
                except (core.BacklogError, OSError) as e:
                    self._send_file(500, str(e).encode("utf-8"), "text/plain; charset=utf-8")
            elif route == "/api/backlog":
                try:
                    self._send_json(200, core.load(path))
                except (core.BacklogError, OSError) as e:
                    self._send_json(400, {"error": str(e)})
            elif route == "/api/schema":
                try:
                    self._send_file(200, SCHEMA_PATH.read_bytes(), "application/json")
                except (core.BacklogError, OSError) as e:
                    self._send_json(400, {"error": str(e)})
            elif route == "/api/meta":
                try:
                    self._send_json(200, {"path": str(path.absolute()), "root": str(base_root)})
                except (core.BacklogError, OSError) as e:
                    self._send_json(400, {"error": str(e)})
            elif route == "/api/prioritize":
                try:
                    self._send_json(200, self._prioritize_state(core.load(path)))
                except (core.BacklogError, OSError) as e:
                    self._send_json(400, {"error": str(e)})
            elif route == "/api/factory":
                try:
                    self._send_json(200, self._factory_status())
                except (core.BacklogError, OSError) as e:
                    self._send_json(400, {"error": str(e)})
            elif route == "/api/factory/settings":
                try:
                    self._send_json(200, factory_settings.shown(path))
                except (core.BacklogError, OSError) as e:
                    self._send_json(400, {"error": str(e)})
            elif route == "/api/factory/mock":
                self._serve_mock(parse_qs(urlparse(self.path).query).get("id", [""])[0])
            elif route == "/api/git":
                self._send_json(200, committer.status() if committer is not None else _GIT_OFF)
            elif route == "/file":
                rel = parse_qs(urlparse(self.path).query).get("path", [""])[0]
                self._serve_artifact(rel)
            else:
                self._send_json(404, {"error": "not found"})

        def _within_root(self, candidate: Path) -> Path | None:
            """Resolve `candidate` and return it only if it stays inside the
            project root; otherwise None."""
            try:
                resolved = candidate.resolve()
            except (OSError, ValueError):
                return None
            if resolved == base_root or base_root in resolved.parents:
                return resolved
            return None

        def _artifact_candidates(self, rel: str):
            """The interpretations a relative artifact path may have, in order:
            repo-root-relative, backlog-dir-relative, and (if absolute) the
            literal path. Leading slashes are treated as repo-root-relative too,
            so `/docs/x` and `docs/x` both work."""
            if compat.WINDOWS and _windows_spelling(rel):
                return []
            stripped = rel.lstrip("/")
            candidates = [base_root / stripped, base_dir / stripped]
            p = Path(rel)
            if p.is_absolute():
                candidates.insert(0, p)
            return candidates

        def _serve_mock(self, item_id: str):
            """The mock page of one item's drawing. The id only finds the row:
            the file's name is code's and its run's is checked against the item
            (factory_mock.read), so nothing here opens a path a request or a
            row wrote. Whatever is wrong is the same sentence."""
            try:
                page = factory_mock.read(path, core.get_item(core.load(path), item_id))
            except (core.BacklogError, OSError, TypeError, ValueError, AttributeError, KeyError):
                page = None
            text = factory_asks.MOCK_NOT_SERVED if page is None else page
            body = text.encode("utf-8", "replace")
            self.send_response(404 if page is None else 200)
            self.send_header("Content-Type", ("text/plain" if page is None else "text/html")
                             + "; charset=utf-8")
            self.send_header("Content-Security-Policy", MOCK_POLICY)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _serve_artifact(self, rel: str):
            """Serve a project file for an artifact path. Tries the sensible
            interpretations and serves whichever lands INSIDE the project root;
            anything that only resolves outside the root is refused. Serves
            potentially-active content types as inert text/plain."""
            if not rel:
                return self._send_json(404, {"error": "no path given"})

            candidates = self._artifact_candidates(rel)
            target = None
            for cand in candidates:
                resolved = self._within_root(cand)
                if resolved is not None and resolved.is_file():
                    target = resolved
                    break

            if target is None:
                # Distinguish "outside the repo" from "just not there" so the
                # message is actionable.
                for cand in candidates:
                    try:
                        if cand.resolve().is_file():
                            return self._send_json(403, {
                                "error": f"artifact path resolves outside the project root: {rel}"
                            })
                    except OSError:
                        pass
                return self._send_json(404, {"error": f"artifact not found under project root: {rel}"})

            # Markdown artifacts are rendered to a safe, self-contained HTML page
            # (read-only; the original file is never modified) instead of served
            # as raw text.
            if target.suffix.lower() in (".md", ".markdown"):
                import mdview
                try:
                    md_text = target.read_text(encoding="utf-8", errors="replace")
                except OSError as e:
                    return self._send_json(500, {"error": str(e)})
                # link_base = the markdown file's directory relative to the
                # project root (posix), so relative links inside it resolve
                # through /file. "" if the file sits at the root.
                try:
                    rel_dir = target.parent.relative_to(base_root).as_posix()
                except ValueError:
                    rel_dir = ""
                page = mdview.render_page(
                    md_text, title=target.name,
                    link_base="" if rel_dir == "." else rel_dir,
                )
                body = page.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            ctype, _ = _MIME.guess_type(target.name)
            if ctype is None or ctype.startswith("text/") or ctype in _ACTIVE_TYPES:
                ctype = "text/plain; charset=utf-8"
            try:
                body = target.read_bytes()
            except OSError as e:
                return self._send_json(500, {"error": str(e)})
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        # ---- POST ----
        def do_POST(self):
            if not self._allowed(writes=True):
                return
            route = urlparse(self.path).path
            if route == "/api/git/commit":
                # Not under the lock: flush() takes it itself.
                return self._send_json(
                    200, committer.flush() if committer is not None else _GIT_OFF)
            if route in ("/api/factory/stop", "/api/factory/resume"):
                # Not under the lock: stop() may wait several seconds for the run to
                # end, and neither route writes the backlog or any committed file.
                act = factory.stop if route.endswith("stop") else factory.resume
                try:
                    self._read_body()
                    done = act(path, by="editor")
                    status = self._factory_status()
                    if act is factory.resume:
                        status["resume"] = done     # busy: the hold is still there
                    return self._send_json(200, status)
                except (core.BacklogError, OSError) as e:
                    return self._send_json(400, {"error": str(e)})
            if route == "/api/factory/go-on":
                # Not under the lock either: it writes the launcher's state only.
                try:
                    self._read_body()
                    factory_deploy.go_on(path, by="editor")
                    return self._send_json(200, self._factory_status())
                except (core.BacklogError, OSError) as e:
                    return self._send_json(400, {"error": str(e)})
            if route == "/api/step":
                return self._post_step()
            if route == "/api/factory/review":
                return self._post_factory_review()
            if route == "/api/factory/decide":
                return self._post_factory_decide()
            if route == "/api/factory/drawing":
                return self._post_factory_drawing()
            if route == "/api/factory/note":
                return self._post_factory_note()
            if route == "/api/factory/settings":
                return self._post_factory_settings()
            if route == "/api/factory/precedents/retire":
                return self._post_precedent_retire()
            if route == "/api/factory/pr":
                return self._post_factory_pr()
            if route == "/api/factory/clear-door":
                return self._post_factory_clear_door()
            handlers = {
                "/api/items": self._post_item,
                "/api/prioritize/decide": self._post_decide,
                "/api/prioritize/learnings": self._post_learning,
            }
            handler = handlers.get(route)
            if handler is None:
                return self._send_json(404, {"error": "not found"})
            try:
                body = self._read_body()        # before the lock: a stalled client holds nothing
                with writing():
                    self._send_json(200, handler(body))
            except core.BacklogError as e:
                self._send_json(400, {"error": str(e)})

        def _post_item(self, body: dict) -> dict:
            data = core.load(path)
            item = core.add_item(data, **self._add_kwargs(body))
            core.save(path, data)
            self._note(f"{item['id']}: added")
            return data

        def _post_decide(self, body: dict) -> dict:
            data = core.load(path)
            result = prioritize.decide(path, data, body.get("accept", []),
                                       body.get("reject", []))
            if result["applied"] or result["rejected"]:
                self._note(f"auto-prioritize: accepted {len(result['applied'])}, "
                           f"rejected {result['rejected']}")
            return {"backlog": data, "prioritize": self._prioritize_state(data),
                    "applied": result["applied"], "skipped": result["skipped"]}

        def _post_learning(self, body: dict) -> dict:
            data = core.load(path)
            event = prioritize.record_manual_change(
                path, data, body.get("itemId"), body.get("from"), body.get("to"),
                body.get("reason", ""))
            self._note(f"{event['itemId']}: priority "
                       f"{'reason' if event['reason'] else 'change'} recorded")
            return {"learnings": prioritize.load_learnings(path)}

        # ---- PUT ----
        def do_PUT(self):
            if not self._allowed(writes=True):
                return
            route = urlparse(self.path).path
            if route == "/api/factory/config":
                # It wrote the whole file as it was when the page was loaded,
                # over whatever had changed since.
                return self._send_json(410, {"error": "this page is older than the editor: "
                                                      "reload it, then change the setting again"})
            if route != "/api/prioritize/goals":
                return self._send_json(404, {"error": "not found"})
            try:
                body = self._read_body()
                with writing():
                    prioritize.write_goals(path, body.get("text"))
                    self._note("outcome goals updated")
                    self._send_json(200, self._prioritize_state(core.load(path)))
            except core.BacklogError as e:
                self._send_json(400, {"error": str(e)})

        def _post_factory_settings(self):
            try:
                body = self._read_body()                # before the lock
                for key in body:
                    if key != "changes":
                        raise core.BacklogError(f"unknown field: {key}")
                with writing():
                    if factory_settings.apply(path, body.get("changes")):
                        self._note("factory settings updated")   # the file is written: note it
                        try:
                            factory_events.append(path, "config-changed", by="editor")
                        except OSError:
                            pass        # the log is not worth failing a saved setting for
                self._send_json(200, factory_settings.shown(path))
            except factory_settings.Moved as e:
                self._send_json(409, {"error": str(e), "keys": e.keys,
                                      "settings": factory_settings.shown(path)})
            except factory_settings.Refused as e:
                # With the settings as they are now: another one, changed
                # elsewhere since, may be what this does not fit with.
                self._send_json(400, {"error": str(e), "problems": e.problems,
                                      "settings": factory_settings.shown(path)})
            except (OverflowError, RecursionError):
                self._send_json(400, {"error": "a value is too large to be used"})
            except (core.BacklogError, OSError) as e:
                self._send_json(400, {"error": str(e)})
            except Exception as e:      # any other failure is answered, not dropped
                self._send_json(500, {"error": f"the settings could not be saved: {e!r}"})

        def _post_factory_review(self):
            try:
                args = review_args(self._read_body())   # before the lock
                with writing():
                    result = factory_intake.review(path, now=factory_store.now_utc(),
                                                   by="editor", **args)
                    self._note(result["line"])
                # After the lock: the status may spend seconds on git.
                status = self._factory_status()
                status["settled"] = {k: result[k]
                                     for k in ("item", "action", "stage", "route", "status")}
                # A split's new ids, a merge's target: the tab says what was done.
                status["settled"].update({k: result[k] for k in ("split", "mergedInto", "left", "byRisk")
                                          if k in result})
                self._send_json(200, status)
            except factory_intake.Changed as e:
                self._send_json(409, {"error": str(e)})
            except (core.BacklogError, OSError) as e:
                self._send_json(400, {"error": str(e)})
            except Exception as e:      # any other failure is answered, not dropped
                self._send_json(500, {"error": f"the review failed: {e!r}"})

        def _post_factory_decide(self):
            try:
                args = decide_args(self._read_body())   # before the lock
                with writing():
                    try:
                        result = settle(path, args, factory_store.now_utc())
                    except factory_intake.PartlyDone as e:
                        self._note(e.line)              # the answer was saved: note it
                        raise
                    self._note(result["line"])
                # After the lock: the status may spend seconds on git.
                status = self._factory_status()
                status["settled"] = {"item": result["item"], "decision": result.get("decision"),
                                     "stage": result["stage"], "summary": result["summary"]}
                self._send_json(200, status)
            except factory_intake.Changed as e:
                self._send_json(409, {"error": str(e)})
            except (core.BacklogError, OSError) as e:
                self._send_json(400, {"error": str(e)})
            except Exception as e:      # any other failure is answered, not dropped
                self._send_json(500, {"error": f"the answer failed: {e!r}"})

        def _post_precedent_retire(self):
            try:
                body = self._read_body()                # before the lock
                for key in body:
                    if key != "id":
                        raise core.BacklogError(f"unknown field: {key}")
                pid = body.get("id")
                if not (isinstance(pid, str) and pid):
                    raise core.BacklogError("id must be a non-empty string: the precedent's "
                                            "D-NNN")
                with writing():
                    result = factory_decisions.retire(path, pid, factory_store.now_utc(), "tab")
                    self._note(result["line"])
                status = self._factory_status()           # after the lock, as above
                status["retired"] = pid
                self._send_json(200, status)
            except (core.BacklogError, OSError) as e:
                self._send_json(400, {"error": str(e)})
            except Exception as e:      # any other failure is answered, not dropped
                self._send_json(500, {"error": f"the retire failed: {e!r}"})

        def _events(self, result: dict) -> None:
            """Write an action's events (by the editor), after the lock. The
            log is not worth failing a saved row for: a failure to write it
            is one line on stderr, as on the command line."""
            try:
                for kind, fields in result.get("events") or []:
                    factory_events.append(path, kind, by="editor", **fields)
            except OSError as e:
                print(f"factory: the event log could not be written "
                      f"({e.strerror or type(e).__name__})", file=sys.stderr)

        def _factory_status(self) -> dict:
            """factory.status, and editorRegistered: whether run_server
            noted this editor's port in the machine folder (True or False),
            None when it was not served by run_server. The tab says so when
            it is False: verification commands can reach this editor."""
            status = factory.status(path)
            registered = getattr(self.server, "editor_registered", None)
            status["editorRegistered"] = registered if isinstance(registered, bool) else None
            return status

        def _answer_settled(self, result: dict, action: str) -> None:
            # After the lock: the status may spend seconds on git.
            status = self._factory_status()
            status["settled"] = {"item": result["item"], "action": action,
                                 "line": result["line"]}
            self._send_json(200, status)

        def _post_factory_pr(self):
            try:
                args = pr_args(self._read_body())       # before any lock
                item_id, since, now = args["item_id"], args["since"], factory_store.now_utc()
                if args["action"] == "open":
                    factory_store.need_runs_here()
                    cfg = factory_store.load_config(path)
                    # The push and gh: the network, before writing().
                    facts = factory_merge.open_pr(path, item_id, cfg, since=since)
                    with writing():
                        result = factory_merge.record_pushed(path, item_id, facts, now, since)
                        self._note(result["line"])
                    if result["moved"] is not None:
                        # Recorded where the item is now; the operator is
                        # told it moved (one clean line, built so).
                        self._events(result)
                        raise factory_intake.Changed(result["moved"])
                else:
                    with writing():
                        result = factory_merge.send_back(path, item_id, args["note"], now,
                                                         since=since)
                        self._note(result["line"])
                self._events(result)
                self._answer_settled(result, args["action"])
            except factory_intake.Changed as e:
                self._send_json(409, {"error": str(e)})
            except (core.BacklogError, OSError) as e:
                self._send_json(400, {"error": str(e)})
            except Exception as e:      # any other failure is answered, not dropped
                self._send_json(500, {"error": f"the pull request action failed: {e!r}"})

        def _post_factory_drawing(self):
            try:
                args = drawing_args(self._read_body())      # before any lock
                item_id, now = args["item_id"], factory_store.now_utc()
                with writing():
                    if args["action"] == "approve":
                        result = factory_wireframe.approve(path, item_id, now, "tab",
                                                           since=args["since"])
                    elif args["action"] == "mock":
                        result = factory_wireframe.ask_mock(path, item_id, now, "tab",
                                                            since=args["since"])
                    else:
                        result = factory_wireframe.ask_change(path, item_id, args["note"], now,
                                                              "tab", since=args["since"])
                    self._note(result["line"])
                self._events(result)
                # After the lock: the status may spend seconds on git.
                status = self._factory_status()
                status["settled"] = {"item": result["item"], "action": args["action"],
                                     "stage": result["stage"], "summary": result["summary"]}
                self._send_json(200, status)
            except factory_intake.Changed as e:
                self._send_json(409, {"error": str(e)})
            except (core.BacklogError, OSError) as e:
                self._send_json(400, {"error": str(e)})
            except Exception as e:      # any other failure is answered, not dropped
                self._send_json(500, {"error": f"the drawing action failed: {e!r}"})

        def _post_factory_note(self):
            try:
                args = note_args(self._read_body())         # before any lock
                now = factory_store.now_utc()
                with writing():
                    cfg = factory_store.load_config(path)
                    if args["action"] == "write":
                        result = factory_note.ask(path, cfg, factory_store.load_state(path), now)
                    else:
                        act = (factory_note.add if args["action"] == "add"
                               else factory_note.dismiss)
                        result = act(path, cfg, args["sign"], args["note"], now)
                    if result["line"] is not None:      # the backlog was written
                        self._note(result["line"])
                self._events(result)
                status = self._factory_status()             # after the lock
                status["settled"] = {"action": args["action"], "summary": result["summary"],
                                     "item": result.get("item")}
                self._send_json(200, status)
            except factory_intake.Changed as e:
                self._send_json(409, {"error": str(e)})
            except (core.BacklogError, OSError) as e:
                self._send_json(400, {"error": str(e)})
            except Exception as e:      # any other failure is answered, not dropped
                self._send_json(500, {"error": f"the note's action failed: {e!r}"})

        def _post_step(self):
            try:
                args = step_args(self._read_body())         # before any lock
                now = factory_store.now_utc()
                with writing():
                    if args["do"] == "add":
                        result = factory_steps.add(path, args["id"], args["when"], args["text"],
                                                   args.get("why"), now)
                    else:
                        result = factory_steps.close(path, args["id"], args["step"], args["do"],
                                                     args.get("note"), now, "tab",
                                                     text=args["text"])
                    self._note(result["line"])
                    data = core.load(path)
                self._events(result)
                self._send_json(200, {"backlog": data, "summary": result["summary"]})
            except factory_intake.Changed as e:
                self._send_json(409, {"error": str(e)})
            except (core.BacklogError, OSError) as e:
                self._send_json(400, {"error": str(e)})
            except Exception as e:      # any other failure is answered, not dropped
                self._send_json(500, {"error": f"the step was not saved: {e!r}"})

        def _post_factory_clear_door(self):
            try:
                item_id, since = _id_and_since(self._read_body(), ("id", "since"))
                factory_store.need_runs_here()
                cfg = factory_store.load_config(path)
                # What the build changed, from git: before writing(), which runs
                # none, and only after the cheap refusals (a stale since is 409).
                facts = factory_intake.door_facts(path, item_id, cfg, since=since)
                with writing():
                    result = factory_intake.clear_door(path, item_id, cfg,
                                                       factory_store.now_utc(), since=since,
                                                       facts=facts)
                    self._note(result["line"])
                self._events(result)
                self._answer_settled(result, "clear-door")
            except factory_intake.Changed as e:
                self._send_json(409, {"error": str(e)})
            except (core.BacklogError, OSError) as e:
                self._send_json(400, {"error": str(e)})
            except Exception as e:      # any other failure is answered, not dropped
                self._send_json(500, {"error": f"the door could not be cleared: {e!r}"})

        def _add_kwargs(self, body: dict) -> dict:
            kwargs = self._kwargs_from_body(body)
            if "name" not in kwargs:
                raise core.BacklogError("name is required")
            return kwargs

        # ---- PATCH ----
        def do_PATCH(self):
            if not self._allowed(writes=True):
                return
            route = urlparse(self.path).path
            if not route.startswith("/api/items/"):
                return self._send_json(404, {"error": "not found"})
            item_id = route[len("/api/items/"):]
            try:
                body = self._read_body()
                with writing():
                    data = core.load(path)
                    before = dict(core.get_item(data, item_id))
                    after = core.edit_item(data, item_id, **self._kwargs_from_body(body))
                    # Marked manual only: an item in the factory leaves it in this save.
                    out = factory_intake.hand_over(path, data, item_id)
                    core.save(path, data)
                    self._note(describe_edit(before, after))
                    left = factory_intake.handed_over(path, out)
                    self._send_json(200, data if left is None else dict(data, left=left))
            except core.BacklogError as e:
                self._send_json(400, {"error": str(e)})

        # ---- DELETE ----
        def do_DELETE(self):
            if not self._allowed(writes=True):
                return
            parsed = urlparse(self.path)
            if parsed.path.startswith("/api/prioritize/learnings/"):
                learning_id = parsed.path[len("/api/prioritize/learnings/"):]
                try:
                    with writing():
                        prioritize.delete_learning(path, learning_id)
                        self._note(f"learning {learning_id} deleted")
                        self._send_json(200, {"learnings": prioritize.load_learnings(path)})
                except core.BacklogError as e:
                    self._send_json(400, {"error": str(e)})
                return
            if not parsed.path.startswith("/api/items/"):
                return self._send_json(404, {"error": "not found"})
            item_id = parsed.path[len("/api/items/"):]
            mode = (parse_qs(parsed.query).get("mode", ["discard"]))[0]
            try:
                with writing():
                    data = core.load(path)
                    row = core.get_item(data, item_id)
                    if mode == "hard":
                        core.remove_item(data, item_id, force=True)
                    else:
                        core.discard_item(data, item_id)
                    core.save(path, data)
                    self._note(f"{item_id}: {'deleted' if mode == 'hard' else 'discarded'}")
                    left = None
                    if mode == "hard":      # a discard is said by the tick (close_finished)
                        left = factory_intake.removed_left(path, row, None)
                    # What stays on GitHub, beside the backlog (never in it): the
                    # tab shows it as a notice, as rm prints it.
                    self._send_json(200, data if left is None else dict(data, left=left))
            except core.BacklogError as e:
                self._send_json(400, {"error": str(e)})

    return Handler


HOST = "127.0.0.1"


class EditorServer(ThreadingHTTPServer):
    """On Windows the port is asked for alone: SO_REUSEADDR, which Python's
    server sets, lets a second program share a port there, and a browser then
    reaches either."""

    if compat.WINDOWS:
        allow_reuse_address = False

        def server_bind(self):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            super().server_bind()


# Windows answers EACCES for a port another program holds alone, or keeps back.
_BUSY = (errno.EADDRINUSE, errno.EACCES) if compat.WINDOWS else (errno.EADDRINUSE,)


def bind_server(handler, port: int, host: str = HOST, max_attempts: int = 50) -> ThreadingHTTPServer:
    """Bind a ThreadingHTTPServer to the first free port at or above `port`.

    Tries `port`, then `port + 1`, ... up to `max_attempts` candidates, skipping
    any that are already in use, and returns the bound (not-yet-serving) server.
    Binding in a loop avoids a check-then-bind race: the port we return is one we
    actually hold. Raises OSError if the whole range is busy."""
    last_err: OSError | None = None
    for candidate in range(port, port + max_attempts):
        try:
            return EditorServer((host, candidate), handler)
        except OSError as exc:
            if exc.errno in _BUSY:
                last_err = exc
                continue
            raise
    raise OSError(
        errno.EADDRINUSE,
        f"no free port available in range {port}-{port + max_attempts - 1}",
    ) from last_err


def _interrupt_on_sigterm() -> None:
    """Make `kill <pid>` behave like Ctrl-C, so a server stopped that way still
    makes its final commit, and on Windows closing the window and Ctrl-Break
    (SIGBREAK). Only possible from the main thread."""
    import signal

    def _raise(signum, frame):
        raise KeyboardInterrupt

    for name in ("SIGTERM", "SIGBREAK"):
        try:
            signal.signal(getattr(signal, name), _raise)
        except (ValueError, OSError, AttributeError):
            pass


def run_server(path: Path, port: int = factory_store.EDITOR_PORT, host: str = HOST,
               commit: bool = True, commit_delay: float = 15.0) -> None:
    """Serve the editor. With `commit` on (the default) the editor's own files
    are committed `commit_delay` seconds after the last edit, and once more on
    shutdown; see gitsync.py.

    While it serves, the port is noted in the machine folder
    (factory_store.register_editor), so the factory's verification sandbox
    refuses connections to it: a command a build wrote must not drive the
    editor. A note that cannot be written is reported on stderr and to the
    page (status()'s editorRegistered, from httpd.editor_registered) and the
    editor serves anyway."""
    import gitsync

    path = Path(path)
    core.init(path)
    abs_path = path.resolve()
    committer = gitsync.Committer(abs_path.parent, prioritize.owned_paths(abs_path),
                                  delay=commit_delay, enabled=commit)
    httpd = bind_server(make_handler(path, committer=committer), port, host)
    actual = httpd.server_address[1]
    url = f"http://{host}:{actual}/"
    if actual != port:
        print(f"port {port} was busy; using free port {actual} instead")
    print(f"new-product-backlog editor serving {path}")
    status = committer.status()
    if status["state"] == "off":
        print(f"auto-commit: off ({status['reason']})")
    else:
        print(f"auto-commit: on. The backlog's own files are committed {commit_delay:g}s "
              f"after your last edit, never pushed (--no-commit turns this off)")
    print(f"open {url} (Ctrl-C to stop)")
    _interrupt_on_sigterm()
    try:
        # On Windows no sandbox reads the note, so there is none to miss.
        noted = None if compat.WINDOWS else factory_store.register_editor(actual) is True
        httpd.editor_registered = noted
        if noted is False and not factory_store.machine_escaped():
            print(f"could not note port {actual} in the machine folder: the factory's "
                  "verification sandbox will not refuse it", file=sys.stderr)
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
        httpd.shutdown()
    finally:
        factory_store.unregister_editor(actual)
        committer.close()
