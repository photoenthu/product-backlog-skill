# skills/new-product-backlog/scripts/factory_notify.py
"""What the factory says on Telegram: the texts, what should have been said
against what was said, quiet hours, the daily digest, and the tick's send
step. Pure stdlib.

Sending is level-triggered. Each tick (send_step, the tick's last step)
works out what should have been said from the backlog and the tick's state
(plan, a pure function), compares it with state["notified"], and carries
out the difference: at most ACTIONS_MAX calls, one second apart, stopping at
the first failure. The next tick tries again. The backlog is the record,
never Telegram.

state["notified"], kept key by key (Task 9 keeps readError in it):
  decisions   {"<item>:<Qn>": {"digest", "messageId", "at", "closed"}}
  alerts      {"<alert key>": at}
  digestDay   the local day of the last digest
  quietSeen   keys first seen during quiet hours
  error       why the last send step stopped, or None
  readError   why the last read failed (factory._telegram_read)

Every text that came from a file goes through `plain` (one line, no control
or line-separator character, no code fence, no link or mention, cut to its
limit). The one link a message carries is a pull request's own address, on
its own line. No message sets parse_mode. No text holds the token. An
absolute path is cut to its last part (_short_paths; one with a space in a
folder's name keeps what follows the space). A path inside the project that
a model wrote into a sentence is sent as written, and git's or GitHub's
words on a fault can name the remote. What flagged a decision is never sent
(decision_text). A decision's context is sent at the detail full, as the
line before its question, and is the first thing left out of a message that
is too long. It is no part of the decision's digest, so no message is sent
again because of it.

This module never imports factory.py at load (factory.py imports it), nor
factory_merge (it imports this module) and factory_intake, which are
imported inside the functions that read a pull request; it imports
factory_telegram only when a message may go out: with notify.telegram off,
the client is never loaded.

No message about a build, a pull request, a merge or a drawing has a button,
in any detail: merging, pushing and approving a drawing are never done from
Telegram.
"""
from __future__ import annotations

import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import core
import factory_asks as asks
import factory_decisions as decisions
import factory_deploy
import factory_events as events
import factory_mock
import factory_note
import factory_stages as stages
import factory_steps
import factory_store as store
import factory_windows as windows

MESSAGE_MAX = 4096                 # Telegram's limit on a message's text, in UTF-16 units
DIGEST_MAX = 3900                  # in UTF-16 units too
ACTIONS_MAX = 10                   # calls to Telegram per send step
REFUSED_MAX = 2                    # refused sends (400) that end a send step
NAME_MAX = 80                      # an item's name in a message
PROJECT_MAX = 80                   # the project's folder name
REASON_MAX = 200                   # a failed check's title; why a send or a read failed
FAULT_MAX = 300                    # characters of a standing state's sentence in the digest
LEFT_MAX = 600                     # what a pr-left event says, its branch in it
PR_LINES_MAX = 5                   # pull requests named in the digest; the rest are a count
INSTRUCTION_FILES_SHOWN = 3        # instruction files named for one item in the digest
INSTRUCTION_FILE_SHOWN = 80        # characters of one such path there
KIND_MAX = 40
ID_MAX = 40
QUIET_SEEN_MAX = 200
MORE = "More in the editor."
REPLACED = "This question was replaced."
GONE = "No longer needed."
NO_BUTTONS_END = "Answer in the Decisions tab."
# The words are factory_asks.WAITS'. The tab's dxDeadlineText says the same (a
# test runs both).
DEADLINE_TEXTS = {key: asks.WAITS[key] for key in ("on", "on-passed", "report", "report-passed",
                                                  "waits", "doubted")}
# A decision whose suggested precedent the screen doubts fits takes no default.
DOUBTED_TEXT = DEADLINE_TEXTS["doubted"]
# Format characters (directional marks and overrides, tags, a byte-order
# mark) can make a line read as something else on a phone, and a lone
# surrogate cannot be sent as UTF-8. The two joiners stay: real scripts and
# emoji need them.
_DROPPED = ("Cf", "Cs")
_JOINERS = ("\u200c", "\u200d")
_SPACED = stages.NOT_ONE_LINE      # control characters, line and paragraph separators
_ENDS = (".", "!", "?")
NETWORK = ("send", "edit")         # a forget with a text is an edit too
# The alerts that, first seen in quiet hours, are marked as said when they
# end (the digest names parked items, pull requests and standing faults); a
# decision, a drawing and an operator hold are sent then.
STEP_ITEMS_MAX = 3              # items with a step of the operator's, named in the digest
MARKED_AFTER_QUIET = ("parked:", "commit:", "pr:", "merge:", "deploy-")


# ------------------------------------------------------------------ texts ----

def plain(text, limit: int, keep_links: bool = False) -> str:
    """`text` as one plain line of at most `limit` characters: control and
    line-separator characters become spaces, runs of space one, a code
    fence is broken, format characters (but the two joiners) and lone
    surrogates go, a real absolute path is cut to its last segment
    (_short_paths), a link or a mention is broken (_unlinked) unless
    `keep_links`, and a longer text is cut, ending "...". Only the
    pull request's own address, which factory_merge.pr_fact accepted, and
    factory_merge.safe (which breaks links its own way, for GitHub) keep
    links."""
    text = "" if text is None else str(text)
    out = []
    for char in text:
        category = unicodedata.category(char)
        if category in _DROPPED and char not in _JOINERS:
            continue
        out.append(" " if category in _SPACED else char)
    text = _short_paths(" ".join("".join(out).split()))
    if not keep_links:
        text = _unlinked(text)
    while stages.FENCE in text:
        text = text.replace(stages.FENCE, "``")
    if len(text) <= limit:
        return text
    return text[:max(0, limit - 3)].rstrip() + "..."


_LEADING = "(\"'[<`*"
_TRAILING = ".,;:)!?\"']>`*"
_DRIVE = re.compile(r"^[A-Za-z]:[/\\]")
_SEPARATOR = re.compile(r"[/\\]")
_HOMES = ("Users", "home")         # /Users/<name> and /home/<name> name an account
ELLIPSIS = "\u2026"


def _root_length(path: str) -> int:
    """How many characters of `path` are its root: 1 for /, 2 for ~/, 3 for a
    drive letter and :/ or :\\. 0 when it is no absolute path (a word that
    holds :// is an address, never a path)."""
    if "://" in path:
        return 0
    if path.startswith("~/"):
        return 2
    if path.startswith("/"):
        return 1
    return 3 if _DRIVE.match(path) else 0


def _lead(word: str, start: int, end: int) -> int:
    """`start` moved past the lead-in punctuation of word[start:end]."""
    part = word[start:end]
    return start + len(part) - len(part.lstrip(_LEADING))


def _short_path(word: str) -> str:
    """`word` with a real absolute path in it written as an ellipsis, a slash
    and its last segment: the path starts at a root (_root_length) and holds
    another separator after it. A home folder and nothing more (/Users/<name>,
    /home/<name>) is an ellipsis alone, so no account name is shown. The path
    may follow lead-in punctuation, a backtick or a star, or an equals sign
    (key=/a/b: everything up to the = stays). Punctuation around it stays
    outside the cut. Any other word is returned as it is: /stop, ~/x, a
    relative path (scripts/x.py, a/b/c.py, a=b/c/d), versions (3.10/3.11),
    dates, fractions, and/or, an address."""
    end = len(word.rstrip(_TRAILING))
    start = _lead(word, 0, end)
    body = word[start:end]
    if "://" in body:
        return word
    if not _root_length(body) and "=" in body:
        start = _lead(word, start + body.index("=") + 1, end)
        body = word[start:end]
    root = _root_length(body) if body else 0
    if not root:
        return word
    rest = body[root:].rstrip("/\\")
    if not _SEPARATOR.search(rest):
        return word
    parts = _SEPARATOR.split(rest)
    home = len(parts) == 2 and parts[0] in _HOMES
    return word[:start] + ELLIPSIS + ("" if home else "/" + parts[-1]) + word[end:]


def _short_paths(text: str) -> str:
    """Every real absolute path in `text` cut to its last segment (_short_path)."""
    return " ".join(_short_path(word) for word in text.split(" "))


_LINK_STARTS = ("www.", "t.me/")
_MENTION = re.compile(r"@[A-Za-z0-9_]")


def _unlink(word: str) -> str:
    """`word` with a link or a mention in it broken, visibly (a zero-width
    space would be dropped by plain, and no format character goes to the
    phone): in a word holding :// or starting www. or t.me/, :// is written
    [:]// and each . is [.]; a word starting with @ and a name has [@].
    Punctuation around the word stays outside (as in _short_path). Done
    once, it is not done again: [:]// holds no ://."""
    end = len(word.rstrip(_TRAILING))
    start = _lead(word, 0, end)
    body = word[start:end]
    low = body.lower()
    if "://" in low or low.startswith(_LINK_STARTS):
        body = body.replace("://", "[:]//").replace(".", "[.]")
    elif _MENTION.match(body):
        body = "[@]" + body[1:]
    else:
        return word
    return word[:start] + body + word[end:]


def _unlinked(text: str) -> str:
    """Every link and mention in `text` broken (_unlink): Telegram makes
    them tappable in a plain text, and a name or a model's words must not
    put a link beside the one the operator is to tap."""
    return " ".join(_unlink(word) for word in text.split(" "))


def units(text: str) -> int:
    """The length of `text` as Telegram counts it: UTF-16 code units (a
    character beyond U+FFFF is two)."""
    return len(text.encode("utf-16-le")) // 2


def cut_units(text: str, limit: int) -> str:
    """The longest start of `text` within `limit` UTF-16 units. A Python
    string holds whole characters, so no surrogate pair is ever split."""
    if units(text) <= limit:
        return text
    size = 0
    for n, char in enumerate(text):
        size += 2 if ord(char) > 0xFFFF else 1
        if size > limit:
            return text[:n]
    return text


def _reason(text) -> str:
    """A hold's detail, a parked item's or a commit's reason (words of git,
    the governor or a run): plain, so a real absolute path in it is cut the
    same way; a relative path stays."""
    return plain(text, REASON_MAX)


def _sentence(text: str) -> str:
    return text if not text or text.endswith(_ENDS) else text + "."


def _zone(name):
    try:
        return ZoneInfo(name) if isinstance(name, str) else timezone.utc
    except (KeyError, ValueError, OSError):    # ZoneInfoNotFoundError is a KeyError
        return timezone.utc


def _id(value) -> str:
    return plain(value, ID_MAX)


def _letter(option: dict) -> str:
    key = option.get("key")
    return key.upper() if key in core.OPTION_KEYS else "?"


def _options(decision: dict) -> list:
    return [o for o in decision.get("options") or [] if isinstance(o, dict)]


def _recommended(decision: dict):
    for option in _options(decision):
        if option.get("key") == decision.get("recommended"):
            return option
    return None


def _heading(project, item: dict, name: bool = True) -> str:
    line = _id(item.get("id"))
    if name:
        line = f"{line} {plain(item.get('name'), NAME_MAX)}".rstrip()
    shown = plain(project, PROJECT_MAX)
    return f"{shown}: {line}" if shown else line


def deadline_text(decision: dict, mode, tz, now=None) -> str:
    """What happens to an open, reversible decision at its deadline, in the
    words of the Decisions tab (DEADLINE_TEXTS), the time said in zone `tz`
    (UTC when it cannot be loaded). `now` None counts as before it. A
    decision whose suggested precedent the screen doubts takes no default:
    DOUBTED_TEXT."""
    if decisions.doubted(decision):
        return DOUBTED_TEXT
    option = _recommended(decision)
    try:
        at = store.parse_iso(decision.get("deadline"))
    except (TypeError, ValueError):
        at = None
    label = asks.bare_label(plain(option.get("label"), core.LABEL_MAX)) if option else ""
    if not label or at is None:
        return DEADLINE_TEXTS["waits"]
    local = at.astimezone(_zone(tz))
    when = local.strftime("%Y-%m-%d %H:%M ") + (local.tzname() or "UTC")
    passed = now is not None and now >= at
    name = ("on" if mode == "on" else "report") + ("-passed" if passed else "")
    return DEADLINE_TEXTS[name].format(when=when, label=label)


def decision_text(project, item: dict, decision: dict, mode, detail, tz, now=None,
                  buttons: bool = True) -> str:
    """The message of an open decision. Full: the project's folder name, the
    item's id and name, the decision's context as one line (when it has
    one), the question, one line per option ("A: <label>. <leadsTo>"), the
    recommendation and why it waits: the deadline sentence for a reversible
    decision, and for one flagged as hard to undo that it was flagged. What
    flagged it (the sentence `door` of decisions.waits_text, which the tab
    and the command line show) is never sent: it is a matched word and where
    it was found, or a path of the project, so `door-plain` is said in its
    place. A message with no buttons ends with NO_BUTTONS_END, and a flagged
    decision never has any. Within
    MESSAGE_MAX: the context goes first, then the options' leadsTo, then
    the item's name; never the question or a label.
    Minimal: "A decision is waiting on <id>."."""
    if detail == "minimal":
        return f"A decision is waiting on {_id(item.get('id'))}."
    reversible = decision.get("reversible") is True
    options = _options(decision)
    context = plain(decision.get("context"), core.CONTEXT_MAX)

    def build(why: bool, leads: bool, name: bool) -> str:
        lines = [_heading(project, item, name)]
        if why and context:
            lines.append(context)
        lines.append(plain(decision.get("question"), core.QUESTION_MAX))
        for option in options:
            label = asks.bare_label(plain(option.get("label"), core.LABEL_MAX))
            line = f"{_letter(option)}: {label}."
            if leads:
                line = f"{line} {plain(option.get('leadsTo'), core.LEADS_TO_MAX)}".rstrip()
            lines.append(line)
        option = _recommended(decision)
        if option is not None:
            lines.append(f"Recommended: {_letter(option)}.")
        if reversible:
            lines.append(deadline_text(decision, mode, tz, now))
        else:
            # Its sentence is chosen from the row alone: no config and no clock.
            waits = decisions.waits_text(item, decision, {}, now, "")
            said = asks.waits("door-plain") if waits["key"] == "door" else waits["text"]
            lines.append(plain(said, asks.WAITS_MAX))
        if not (reversible and buttons):
            lines.append(NO_BUTTONS_END)
        return "\n".join(lines)

    for parts in ((True, True, True), (False, True, True), (False, False, True),
                  (False, False, False)):
        text = build(*parts)
        if units(text) <= MESSAGE_MAX:
            return text
    return cut_units(text, MESSAGE_MAX)


def decision_buttons(key: str, item_id: str, decision: dict, detail="full"):
    """The rows of reply_markup.inline_keyboard for an open decision: one row
    per option in the decision's order, "A (recommended)", "B", ..., each
    carrying factory_telegram.button_data. None for a one-way door, for
    detail minimal, for a decision with no options, and when a button's data
    would be over Telegram's 64 bytes (the text then says to answer in the
    Decisions tab)."""
    if detail == "minimal" or decision.get("reversible") is not True:
        return None
    options = _options(decision)
    if not options:
        return None
    import factory_telegram as telegram    # here: only when a message may go out
    digest = decisions.digest(decision)[:8]
    rows = []
    for option in options:
        text = _letter(option)
        if option.get("key") == decision.get("recommended"):
            text += " (recommended)"
        try:
            data = telegram.button_data(str(key)[:8], item_id, decision.get("id"),
                                        option.get("key"), digest)
        except (ValueError, TypeError):
            return None
        rows.append([{"text": text, "callback_data": data}])
    return rows


def settled_text(project, item: dict, decision: dict, detail) -> str:
    """The message of a decision once it is settled: the question and
    "Answered: <answer> (<who>)". Minimal: "The decision on <id> is
    settled.\""""
    if detail == "minimal":
        return f"The decision on {_id(item.get('id'))} is settled."
    answer = decision.get("answer") if isinstance(decision.get("answer"), dict) else {}
    lines = [_heading(project, item), plain(decision.get("question"), core.QUESTION_MAX),
             f"Answered: {plain(decisions.answer_text(decision), core.WRITTEN_ANSWER_MAX)} "
             f"({plain(decisions.who(answer), 60)})"]
    return cut_units("\n".join(lines), MESSAGE_MAX)


# -------------------------------------------------- what the factory is in ----

def status_like(data: dict, cfg: dict, state: dict, project="") -> dict:
    """What alerts and digest_text read, in the shape factory.status gives
    them: config, state, board (stage to entries), prs (factory_merge.pulls)
    decisions.mode and steps (factory_steps.listed), plus `waits`
    (factory_steps.waits) and the project's folder name. Pure. Each board
    entry is built by factory.board_entry, as status() builds it."""
    from factory import board_entry          # here: factory.py imports this module
    import factory_merge as merge           # here: factory_merge imports this module
    board: dict = {}
    for item in data.get("items") or []:
        obj = item.get("factory") if isinstance(item, dict) else None
        if not isinstance(obj, dict) or not isinstance(obj.get("stage"), str):
            continue
        board.setdefault(obj["stage"], []).append(board_entry(item))
    return {"config": cfg, "state": state or {}, "board": board, "project": project,
            "prs": merge.pulls(data, cfg),
            "steps": factory_steps.listed(data), "waits": factory_steps.waits(data),
            "decisions": {"mode": store.stage_mode(cfg, "questions")}}


def _detail(like: dict) -> str:
    notify = ((like.get("config") or {}).get("notify") or {})
    return "minimal" if notify.get("detail") == "minimal" else "full"


def _operator_hold(state: dict):
    """The hold only the operator can end, or None."""
    from factory import _operator_held      # here: factory.py imports this module
    return state.get("hold") if _operator_held(state) else None


def yours(like: dict) -> list:
    """The pull requests at merge that are the operator's now, as
    [(pulls entry, kind)], in the order of like["prs"]. None is one the
    factory takes the rest of the way by itself
    (factory_intake.factory_moves). kind is "merge" for an open one; for a
    local record (not pushed) "look" when the push would be refused (a
    reason of factory_merge.HELD_LOCAL, or taken over), else "push" when
    the operator may push it (canPush) and the tick will not
    (factory_merge.tick_pushes). Any other record is left out: nothing is
    said that would be wrong."""
    import factory_intake as intake         # here, with factory_merge
    import factory_merge as merge           # here: factory_merge imports this module
    cfg = like.get("config") or {}
    build_mode = store.stage_mode(cfg, "build")
    found = []
    for pull in like.get("prs") or []:
        if not isinstance(pull, dict) or intake.factory_moves(pull, build_mode):
            continue
        if pull.get("state") == "open":
            found.append((pull, "merge"))
        elif pull.get("state") != "local":
            continue
        elif pull.get("takenOver") is True \
                or any(r in merge.HELD_LOCAL for r in pull.get("why") or []):
            found.append((pull, "look"))
        elif pull.get("canPush") is True and not merge.tick_pushes(pull, cfg):
            found.append((pull, "push"))
    return found


def _to_look_at(pull: dict, kind: str) -> int:
    """How many things the pull request's ask names under "Before you merge"
    or "Before you push" (factory_asks.look_count). At least 1 for one whose
    push would be refused and for one taken over: a row that arrived with a
    pull can say either without the reason the ask is built from, and such a
    one is never said to be ready."""
    count = asks.look_count(pull.get("ask"))
    return max(count, 1) if kind == "look" or pull.get("takenOver") is True else count


def _things(count: int) -> str:
    return _plural(count, "thing") + " to look at"


# A check that failed comes, and can go again, on an open record that keeps
# its `since`. So it gets an alert key of its own (_pr_key).
CHECK_FAILED = "checks-failed"


def _pr_since(like: dict, pull: dict):
    """The since of the row's pull-request record (when it was made, or
    opened), else the item's stageSince."""
    for entry in (like.get("board") or {}).get("merge") or []:
        pr = entry.get("pr") if entry.get("id") == pull.get("id") else None
        if isinstance(pr, dict) and isinstance(pr.get("since"), str):
            return pr["since"]
    return pull.get("since")


def _check_failed(pull: dict, kind: str) -> bool:
    """Whether the open pull request `pull` (kind "merge") carries a failed
    check. Never a record that is not pushed: nothing was read from GitHub
    for it."""
    why = pull.get("why")
    return kind == "merge" and isinstance(why, list) and CHECK_FAILED in why


def _pr_key(like: dict, pull: dict, kind: str) -> str:
    """The alert key of a pull request that is the operator's:
    "pr:<item>:<since>", and with ":checks-failed" after it while a check
    of the open pull request reads failed.

    Why the second key: a reason that arrives later keeps the record's
    since, so its key, and an alert is said once per key. With one key, a
    check that failed on a pull request already said to be "ready to
    merge" (every pull request, in merge mode report) was never said. With
    two, the failed check is said once, and when the check no longer
    reads failed (a run started again and still pending counts) the first
    key is back, so the record's ordinary message is said once more: that
    it is ready to merge, or how many things there still are to look at.
    Another check's name on the same record is the same key: said once."""
    key = f"pr:{pull.get('id')}:{_pr_since(like, pull)}"
    return f"{key}:{CHECK_FAILED}" if _check_failed(pull, kind) else key


def _address(pull: dict):
    """The pull request's address when it is one GitHub gives
    (factory_merge.own_address: pr_fact with its number, in its record's
    repository when one is named), plain and still a link: the one link a
    message carries. Else None."""
    import factory_merge as merge           # here: factory_merge imports this module
    if not merge.own_address(pull):
        return None
    return plain(pull["url"], core.URL_MAX, keep_links=True)


def _failed_title(pull: dict) -> str:
    """What the ask says of a failed check: the title of its first point
    about it, which names the checks. The ready-made title without names
    when the entry has no such point."""
    ask = pull.get("ask")
    points = ask.get("look") if isinstance(ask, dict) else None
    for point in points if isinstance(points, list) else []:
        if isinstance(point, dict) and point.get("about") == CHECK_FAILED \
                and isinstance(point.get("title"), str):
            return point["title"]
    return asks.ready(CHECK_FAILED, {"names": [], "more": 0, "verified": False},
                      "merge")["title"]


def _pr_alert(project, pull: dict, kind: str) -> str:
    """What is said once when a pull request becomes the operator's: that it
    waits, and how many things there are to look at. What they are is in the
    tab, in `factory prs` and on GitHub. A failed check is the one thing
    said here in words, because it has an alert of its own (_pr_key)."""
    heading = _heading(project, pull)
    count = _to_look_at(pull, kind)
    if kind != "merge":
        return (f"{heading} is built. {_things(count)} before you push it." if count
                else f"{heading} is built and ready for you to push.")
    if _check_failed(pull, kind):
        said = f"{heading}: {_sentence(_reason(_failed_title(pull)))}"
    elif count:
        said = f"{heading} is waiting for you. {_things(count)} before you merge."
    else:
        said = f"{heading} is ready for you to merge. Nothing needs checking."
    address = _address(pull)
    return said + (f"\n{address}" if address else "")


def _drawing_state(entry: dict) -> str:
    """factory_wireframe.item_state of a board entry at decide: an entry
    holds the row's records and the item's status, but not its stage."""
    import factory_wireframe                # here: it imports factory_stages, as this does
    return factory_wireframe.item_state({"status": entry.get("status"),
                                         "factory": dict(entry, stage="decide")})


def _standing(like: dict, most: int = asks.ALERT_MAX) -> dict:
    """{key: sentence} of every standing state (asks.standing), in the words
    of the tab and the command line. Each is cleaned here: it holds a text
    of a file or of a tool. Breaking a link or a mention makes a text
    longer, so the limit is asks' own (`most`) and never cuts the end of the
    sentence, which says what to do."""
    return {alert["key"]: plain(alert["text"], 3 * most) for alert in asks.standing(like, most)}


def _drawing_key(entry: dict) -> str:
    return f"drawing:{entry.get('id')}:{entry['wireframe'].get('at')}"


def _drawings_there(like: dict) -> set:
    """The key of each drawing that still waits for the operator or for its
    mock page. A drawing said under it stays said until it is gone, so one
    that comes back, with a page or without, is not said again as new."""
    import factory_wireframe                # here: it imports factory_stages, as this does
    board = like.get("board") or {}
    return ({_drawing_key(entry) for entry in board.get("decide") or []
             if _drawing_state(entry) == "waits"}
            | {_drawing_key(entry) for entry in board.get("wireframe") or []
               if entry.get("status") not in decisions.CLOSED
               and factory_wireframe.mock_asked(entry)})


def alerts(like: dict, said=(), has_page=None) -> dict:
    """{key: text} of what should be said once: "parked:<item>:<stageSince>"
    for each parked item, "hold:<kind>:<since>" for a hold only the operator
    can end, "commit:<since>" while launcher commits fail (since: when the
    failures with this reason began; a record without it uses its at),
    "pr:<item>:<since>" for each pull request that is the operator's
    (yours; since: the record's, _pr_since), which is
    "pr:<item>:<since>:checks-failed" while a check of the open pull
    request reads failed (_pr_key), "drawing:<item>:<at>" for each drawing
    that waits for the operator (at: when it was drawn, so each drawing is
    said once), with no part of the drawing and no button: a drawing is
    approved in the tab or on the command line; the key gains ":<at>" of its
    mock page once one was made or could not be made, so that is said once
    too, with no part of the page. That a page is ready is given only when it
    is on this computer: `has_page` is asked, with the item's id and record,
    unless the key is in `said` already, because the answer reads the page
    (None: every page is there). Without its page a drawing keeps its own key
    and sentence, so one never said before is still said. "merge:<since>"
    while the merge step fails (state["mergeError"], since: when that kind of
    fault began, factory_merge.note_failure). "deploy-failed:<run>" and
    "deploy-overdue:<run>" while what a push to main started on GitHub stands
    so (factory_deploy), once for each run. "step:<item>:<id>" for each
    item whose build waits only for the operator's steps (factory_steps.waits):
    all of them in one message, their words at full detail only. But for these, a pull request's and a
    drawing's, the text is the state's sentence (_standing); minimal has
    short ones of its own, which repeat nothing of the files."""
    import factory_wireframe                # here: it imports factory_stages, as this does
    project = plain(like.get("project"), PROJECT_MAX)
    minimal = _detail(like) == "minimal"
    state = like.get("state") or {}
    standing = {} if minimal else _standing(like)
    found = {}
    for entry in (like.get("board") or {}).get("parked") or []:
        key = f"parked:{entry.get('id')}:{entry.get('stageSince')}"
        if minimal:
            found[key] = f"{_id(entry.get('id'))} is parked."
            continue
        found[key] = _prefixed(project, standing.get(key, asks.ALERT_UNKNOWN))
    hold = _operator_hold(state)
    if hold is not None:
        key = _hold_key(hold)
        found[key] = (f"The factory is held: {plain(hold.get('kind'), KIND_MAX)}." if minimal
                      else _prefixed(project, standing.get(key, asks.ALERT_UNKNOWN)))
    failed = state.get("commitFailed")
    if isinstance(failed, dict) and (failed.get("since") or failed.get("at")):
        # When this run of failures began: one alert until the reason changes.
        key = f"commit:{failed.get('since') or failed['at']}"
        found[key] = ("A commit failed." if minimal
                      else _prefixed(project, standing.get(key, asks.ALERT_UNKNOWN)))
    for entry in (like.get("board") or {}).get("decide") or []:
        if _drawing_state(entry) != "waits":
            continue
        key = _drawing_key(entry)
        news = factory_wireframe.mock_of(entry)
        end = news.get("state")
        if isinstance(end, str) and end in asks.MOCK_NEWS:  # back from a mock page: its own news
            back = f"{key}:{news.get('at')}"
            # A page made on another computer, or gone, is not there to open:
            # then only the drawing itself is said, below.
            if end != "made" or back in said or has_page is None or has_page(
                    {"id": entry.get("id"), "factory": entry}):
                found[back] = (asks.MOCK_NEWS_SHORT[end].format(item=_id(entry.get("id")))
                               if minimal
                               else f"{_heading(project, entry)}: {asks.MOCK_NEWS[end]}")
                continue
        found[key] = (f"A drawing is waiting on {_id(entry.get('id'))}." if minimal else
                      f"{_heading(project, entry)}: a drawing is ready for you to look at, in "
                      "the Decisions tab.")
    for pull, kind in yours(like):
        key = _pr_key(like, pull, kind)
        if not minimal:
            found[key] = _pr_alert(project, pull, kind)
        elif _check_failed(pull, kind):
            found[key] = f"A check failed on the pull request of {_id(pull.get('id'))}."
        else:
            found[key] = f"A pull request is waiting on {_id(pull.get('id'))}."
    for wait in like.get("waits") or []:
        if not wait["now"]:
            continue                # its questions or its drawing come first
        said_so = asks.held_line(_id(wait["id"]), len(wait["steps"]))
        lines = [said_so if minimal else _prefixed(project, said_so)]
        if not minimal:
            lines += [f"- {plain(text, core.STEP_TEXT_MAX)}" for text in wait["steps"]]
        found[wait["key"]] = cut_units("\n".join(lines + [asks.STEPS["tick off"]]), MESSAGE_MAX)
    error = state.get("mergeError")
    if isinstance(error, dict) and isinstance(error.get("since"), str):
        key = f"merge:{error['since']}"
        found[key] = ("The merge step failed." if minimal
                      else _prefixed(project, standing.get(key, asks.ALERT_UNKNOWN)))
    deploy = factory_deploy.record(state)
    if deploy["state"] in factory_deploy.STANDING and deploy["runs"]:
        key = f"deploy-{deploy['state']}:{deploy['runs'][0]}"
        found[key] = (DEPLOY_SHORT[deploy["state"]] if minimal
                      else _prefixed(project, standing.get(key, asks.ALERT_UNKNOWN)))
    return found


DEPLOY_SHORT = {"failed": "A deploy failed.", "overdue": "A deploy has not ended."}
"""Minimal's words for a deploy that stands."""


def _hold_key(hold: dict) -> str:
    return f"hold:{hold.get('kind')}:{hold.get('since')}"


def _prefixed(project: str, text: str) -> str:
    if project:
        return f"{project}: {text}"
    return text[:1].upper() + text[1:]


# ----------------------------------------------------------- when to speak ----

def quiet(cfg: dict, now):
    """The end of the quiet window `now` is in, or None."""
    hit = windows.active((cfg.get("notify") or {}).get("quiet") or [], now)
    return hit[1] if hit else None


def digest_days(cfg: dict, now) -> tuple:
    """(today, yesterday, whether today's digest time has passed), the days
    as "YYYY-MM-DD" in notify.digest.tz (UTC when it cannot be loaded)."""
    digest = (cfg.get("notify") or {}).get("digest") or {}
    local = now.astimezone(_zone(digest.get("tz")))
    at = digest.get("at") if isinstance(digest.get("at"), str) else "08:00"
    return (local.date().isoformat(), (local.date() - timedelta(days=1)).isoformat(),
            local.strftime("%H:%M") >= at)


def digest_due(cfg: dict, notified, now):
    """The local day whose digest is due, or None. Nothing is due inside
    quiet hours. Today is due once its time has passed and digestDay is
    older; else yesterday is due while digestDay is older than it, so a
    digest whose time fell inside quiet hours that crossed midnight goes out
    at the first tick after them. When both are due, one digest goes out,
    for today. A digestDay that is missing counts as yesterday (nothing is
    owed before the first day; send_step stores it so). A day is never due
    twice, even when the clock moves back."""
    if quiet(cfg, now) is not None:
        return None
    today, yesterday, passed = digest_days(cfg, now)
    last = notified.get("digestDay") if isinstance(notified, dict) else None
    last = last if isinstance(last, str) else yesterday
    if passed and last < today:
        return today
    if last < yesterday:
        return yesterday
    return None


LATE_DIGEST_STANDS_HOURS = 12


def digest_day_kept(cfg: dict, day: str, now) -> str:
    """The digestDay a digest sent for `day` at `now` leaves: `day`, or
    today when `day` is late (yesterday's) and today's digest time is less
    than LATE_DIGEST_STANDS_HOURS ahead. So a morning catch-up after the
    computer slept is not followed by a near-identical digest soon after,
    while a digest held back by quiet hours that crossed midnight (sent at
    the first tick after them, many hours before today's) stays yesterday's."""
    today, yesterday, passed = digest_days(cfg, now)
    if day != yesterday or passed:
        return day
    digest = (cfg.get("notify") or {}).get("digest") or {}
    at = digest.get("at") if isinstance(digest.get("at"), str) else "08:00"
    zone = _zone(digest.get("tz"))
    local = now.astimezone(zone)
    hours, minutes = (int(part) for part in at.split(":"))
    due = datetime(local.year, local.month, local.day, hours, minutes, tzinfo=zone)
    return today if due - local < timedelta(hours=LATE_DIGEST_STANDS_HOURS) else day


# ------------------------------------------------------------------ digest ----

def _plural(n: int, word: str, many=None) -> str:
    return f"{n} {word if n == 1 else (many or word + 's')}"


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _number(value):
    return value if _whole(value) else None


def _left(event: dict) -> str:
    """What a pr-left event says, in factory_intake.left_words' words,
    without its address: the alert's address is the only link a message
    carries."""
    import factory_intake as intake         # here, as in yours
    number = _number(event.get("number"))
    branch = event.get("branch")
    branch = (plain(branch, core.PATH_MAX) or None) if isinstance(branch, str) else None
    gone = {"number": number, "branch": branch, "closed": event.get("closed") is True,
            "url": None}
    if gone["branch"] is None and (number is None or gone["closed"]):
        return "left the factory."
    return "left the factory. " + _sentence(intake.left_words(gone))


def _faults(like: dict, said: dict) -> list:
    """[(short, full)] of the standing faults the digest names: the
    merge step failing (state["mergeError"]), then launcher commits
    (state["commitFailed"]), then each stage set aside (state["notNow"]),
    then local main behind the remote
    (state["mainBehind"], only while git.sync is on). An alert first seen
    in quiet hours is marked as said; this is where the operator hears of
    it. `full` is the state's sentence, from `said` (_standing). `short` is
    minimal's, fixed words: a stage is named only when it is
    one of core.FACTORY_STAGES, so minimal repeats nothing of the files. A
    stage's reason no prepare has given for factory.NOT_NOW_STALE_TICKS
    tick intervals, judged against the state's own lastTick (the digest
    reads no clock), adds "Not checked since <seen>.", as status does."""
    from factory import _unchecked          # here: factory.py imports this module
    state, cfg = like.get("state") or {}, like.get("config")
    found = []

    def add(key, short, more=""):
        full = next((text for name, text in said.items()
                     if name == key or name.startswith(key + ":")), asks.ALERT_UNKNOWN)
        found.append((short, full + more))

    try:
        last = store.parse_iso(state.get("lastTick"))
    except (TypeError, ValueError):
        last = None
    for name, key, short in (("mergeError", "merge", "The merge step is failing."),
                             ("commitFailed", "commit", "Commits are failing.")):
        fault = state.get(name)
        if isinstance(fault, dict) and isinstance(fault.get("reason"), str):
            add(key, short)
    deploy = factory_deploy.record(state)
    if deploy["state"] in factory_deploy.STANDING:
        add(f"deploy-{deploy['state']}", DEPLOY_SHORT[deploy["state"]])
    aside = state.get("notNow")
    for stage, record in sorted(aside.items() if isinstance(aside, dict) else []):
        if not isinstance(record, dict):
            continue
        more = ""
        if last is not None and isinstance((cfg or {}).get("tickMinutes"), int) \
                and _unchecked(record, cfg, last):
            seen = record.get("seen") if isinstance(record.get("seen"), str) else record["since"]
            more = f" Not checked since {plain(seen, KIND_MAX)}."
        add(f"not-now:{stage}", f"The {stage} stage is set aside."
            if stage in core.FACTORY_STAGES else "A stage is set aside.", more)
    behind = state.get("mainBehind")
    sync = ((cfg or {}).get("git") or {}).get("sync")
    if isinstance(behind, dict) and sync not in (None, "off"):
        add("main-behind", "Local main is behind the remote.")
    return found


def _send_backs(found: list) -> tuple:
    """(stage advances, send-backs) of the events: a stage advance to build
    that a sent-back-to-build event of the same item and stage explains is
    left out, so a send-back is told once. One that only the base's moving on
    explains is no send-back, and is told in neither."""
    explained: dict = {}
    for e in found:
        if e.get("type") in ("sent-back-to-build", "base-moved-on"):
            key = (e.get("item"), e.get("from"))
            explained[key] = explained.get(key, 0) + 1
    advanced = []
    for e in found:
        if e.get("type") != "stage-advanced":
            continue
        key = (e.get("item"), e.get("stage"))
        if e.get("to") == "build" and explained.get(key):
            explained[key] -= 1
            continue
        advanced.append(e)
    back = [e for e in found if e.get("type") in ("sent-back-to-build", "pr-sent-back")]
    return advanced, back


def _shipped(found: list) -> dict:
    """{item: who merged it ("factory", "operator" or None)} of what
    shipped: a closed event with status shipped, or a pull request merged
    (which ships its item). One entry per item, in the order of the events;
    a merge names who merged it."""
    shipped: dict = {}
    for e in found:
        item = e.get("item")
        if e.get("type") == "closed" and e.get("status") == "shipped":
            shipped.setdefault(item, None)
        elif e.get("type") == "pr-merged":
            by = e.get("by") if e.get("by") in ("factory", "operator") else None
            if by is not None or item not in shipped:
                shipped[item] = by
    return shipped


def _stage(name) -> str:
    """A stage of an event as the operator reads it (asks.stage_name)."""
    return plain(asks.stage_name(name) if isinstance(name, str) else name, KIND_MAX)


def _file_shown(path: str) -> str:
    """`path` as one plain line of at most INSTRUCTION_FILE_SHOWN
    characters. A longer one keeps its end, "\u2026/" and the last segments
    that fit, because the file's name is what the reader must see."""
    text = plain(path, core.PATH_MAX)
    if len(text) <= INSTRUCTION_FILE_SHOWN:
        return text
    kept = ""
    for part in reversed(text.split("/")):
        longer = "/" + part + kept
        if len(ELLIPSIS + longer) > INSTRUCTION_FILE_SHOWN:
            break
        kept = longer
    return ELLIPSIS + kept if kept else plain(text, INSTRUCTION_FILE_SHOWN)


def _instructed(found: list) -> dict:
    """{item: words} of the pull requests the factory merged whose build
    edited instruction files: the files every pr-merged event with `by`
    factory carries as `instructions` (factory_merge writes them from the
    merged row's build record, so the digest reads no row), each once, in
    the order of the events. The words name at most INSTRUCTION_FILES_SHOWN
    files (_file_shown), then "and N more". A merge by the operator adds
    nothing (they read the pull request before merging it) and hides
    nothing: what the factory merged earlier in the day is still said.

    Why it is said at all: with stages.build.instructions `edit`, a line a
    model wrote can reach main, and so every later session's instructions,
    without the operator reading it first. The digest is where they hear
    of it afterwards."""
    merged: dict = {}
    for e in found:
        files = e.get("instructions")
        if e.get("type") != "pr-merged" or e.get("by") != "factory" \
                or not isinstance(e.get("item"), str) or not isinstance(files, list):
            continue
        for path in files:
            if isinstance(path, str) and _file_shown(path):
                merged.setdefault(e["item"], {})[path] = _file_shown(path)
    out: dict = {}
    for item, shown in merged.items():
        names = list(shown.values())
        more = len(names) - INSTRUCTION_FILES_SHOWN
        out[item] = ", ".join(names[:INSTRUCTION_FILES_SHOWN]) + (
            f" and {more} more" if more > 0 else "")
    return out


def digest_text(project, like: dict, found, detail) -> str:
    """The daily digest. First what needs you: an operator hold, the
    standing faults (_faults: the merge step, commits, a stage set aside,
    main behind), open decisions per item, items waiting for
    Continue, drawings that wait (in minimal their count, and nothing when
    there is none), review cards, the steps only the operator can do (their
    count, and at full detail up to STEP_ITEMS_MAX of the items), pull requests to merge or to push, each with how
    many things there are to look at first when there are any (yours,
    _to_look_at; PR_LINES_MAX of them, the rest a count), parked items. The hold
    and the faults come first, so a cut never takes them. Then what was
    done in the last 24 hours: runs, items that advanced, what shipped
    (_shipped: a merge names who merged), sent back to build (once each,
    _send_backs), pull requests closed, items that left with a pull request
    or a branch on GitHub. An item the factory merged whose build edited
    instruction files gets a second line that names them, "BL-012 changed
    CLAUDE.md" (_instructed; in minimal the count alone, "N changed an
    instruction file", and nothing when there is none). Then each item the
    factory added to the backlog because a build or a review noticed it, and
    each of those a groom dropped again (in minimal the two counts, when there
    are any), each item the factory split, combined or dropped where it settles
    its own questions (_ruled), and each found to be all the operator's. Then
    what was assumed, defaulted or settled by the factory in place of asking.
    `found` are the events of the last 24 hours. Cut to DIGEST_MAX,
    ending MORE when cut. Minimal: counts and fixed sentences only; an open
    pull request with a failed check (_check_failed, the alert's own test)
    is counted apart, "N with a failed check", and not under "to merge",
    because an alert first seen in quiet hours is told only here."""
    board = like.get("board") or {}
    mode = (like.get("decisions") or {}).get("mode")
    open_items, waiting, drawings, review = [], [], [], []
    for entry in board.get("decide") or []:
        if entry.get("review"):
            review.append(entry)
            continue
        count = len(decisions.open_ones(entry))
        if count:
            open_items.append((entry, count))
            continue
        drawn = _drawing_state(entry)
        if drawn == "waits":
            drawings.append(entry)          # approved, never continued
        elif (entry.get("status") not in decisions.CLOSED and decisions.screened(entry)
              and not decisions.ready_to_leave(dict(entry, stage="decide"), mode)):
            waiting.append(entry)           # Continue refuses an item never screened
    parked = list(board.get("parked") or [])
    state = like.get("state") or {}
    hold = _operator_hold(state)
    said = {} if detail == "minimal" else _standing(like, FAULT_MAX)
    faults = _faults(like, said)
    found = [e for e in found or [] if isinstance(e, dict)]
    runs = [e for e in found if e.get("type") == "run-finished" and e.get("stage") != "probe"]
    advanced, back = _send_backs(found)
    shipped = _shipped(found)
    by_factory = sum(1 for by in shipped.values() if by == "factory")
    by_you = sum(1 for by in shipped.values() if by == "operator")
    instructed = _instructed(found)
    changed = [item for item in shipped if item in instructed]
    assumed = sum(e.get("assumed") for e in found
                  if e.get("type") == "questions-screened" and _whole(e.get("assumed")))
    defaulted = [e for e in found if e.get("type") == "decision-settled"
                 and e.get("by") in ("default", "precedent")]
    own = [e for e in found if e.get("type") == "decision-settled" and e.get("by") == "factory"]
    ruled = [(e, said_) for e in found for said_ in [_ruled(e)] if said_]
    rated = {e.get("item"): e["risk"] for e in found if e.get("type") == "pr-merged"
             and e.get("by") == "factory" and e.get("risk") in core.RISK_LEVELS}
    pulls = yours(like)
    to = {kind: [p for p, k in pulls if k == kind] for kind in ("merge", "push", "look")}
    failed_check = [p for p in to["merge"] if _check_failed(p, "merge")]
    closed = [e for e in found if e.get("type") == "pr-closed"]
    left = [e for e in found if e.get("type") == "pr-left"]
    added = [e for e in found if e.get("type") == "noticed-added"]
    gone = [e for e in found if e.get("type") == "noticed-dropped"]
    theirs = [e for e in found if e.get("type") == "yours"]
    steps = like.get("steps") or {}
    if detail == "minimal":
        return "\n".join(["Daily digest."] + [short for short, _ in faults] + [
            "Needs you: " + ", ".join([
                _plural(sum(n for _, n in open_items), "open decision"),
                f"{len(waiting)} waiting for Continue",
                *([_plural(len(drawings), "drawing") + " waiting"] if drawings else []),
                *([asks.step_count(steps["count"])] if steps.get("count") else []),
                _plural(len(review), "review card"), f"{len(parked)} parked",
                _plural(1 if hold else 0, "operator hold"),
                _plural(len(to["merge"]) - len(failed_check), "pull request") + " to merge",
                f"{len(failed_check)} with a failed check",
                f"{len(to['push'])} to push", f"{len(to['look'])} to look at"]) + ".",
            f"Last 24 hours: {_plural(len(runs), 'run')}, {len(advanced)} advanced, "
            f"{len(shipped)} shipped ({by_factory} merged by the factory, {by_you} by you), "
            + (f"{len(changed)} changed an instruction file, " if changed else "")
            + (f"{_plural(len(added), 'item')} added to the backlog by the factory, "
               if added else "")
            + (f"{len(gone)} it had added dropped again, " if gone else "")
            + (f"{_plural(len(theirs), 'item')} found to be yours to do, " if theirs else "")
            + (f"{_plural(len(ruled), 'item')} split, combined or dropped by the factory, "
               if ruled else "") +
            f"{len(back)} sent back to build, {_plural(len(closed), 'pull request')} closed, "
            f"{len(left)} left with a pull request or branch.",
            f"In place of asking: {assumed} assumed, {len(defaulted)} settled by default or "
            "precedent" + (f", {len(own)} settled by the factory" if own else "") + "."])

    def named(entry) -> str:
        return f"{_id(entry.get('id'))} {plain(entry.get('name'), NAME_MAX)}".rstrip()

    heading = plain(project, PROJECT_MAX)
    lines = [f"{heading}: daily digest." if heading else "Daily digest.", "Needs you:"]
    needs = [f"- {said.get(_hold_key(hold), asks.ALERT_UNKNOWN)}"] if hold else []
    needs += [f"- {full}" for _, full in faults]
    needs += [f"- {named(e)}: {_plural(n, 'open decision')}." for e, n in open_items]
    needs += [f"- {named(e)}: waiting for Continue." for e in waiting]
    needs += [f"- {named(e)}: a drawing is ready for you to look at." for e in drawings]
    needs += [f"- {named(e)}: a review card waits." for e in review]
    if steps.get("count"):
        ids = list(dict.fromkeys(_id(step["item"]) for group in steps["groups"]
                                 for step in group["steps"]))
        more = f" and {len(ids) - STEP_ITEMS_MAX} more" if len(ids) > STEP_ITEMS_MAX else ""
        needs.append(f"- {asks.step_count(steps['count'])}: "
                     f"{', '.join(ids[:STEP_ITEMS_MAX])}{more}.")
    for pull, kind in pulls[:PR_LINES_MAX]:
        count = _to_look_at(pull, kind)         # the number the alert says
        if kind == "merge":
            number = _number(pull.get("number"))
            what = f"pull request #{number}" if number is not None else "a pull request"
            needs.append(f"- {named(pull)}: {what}, {_things(count)}." if count
                         else f"- {named(pull)}: {what} to merge.")
        else:
            needs.append(f"- {named(pull)}: built, {_things(count)} before you push it." if count
                         else f"- {named(pull)}: built, waits for you to push it.")
    if len(pulls) > PR_LINES_MAX:
        needs.append(f"- And {_plural(len(pulls) - PR_LINES_MAX, 'more pull request')}.")
    needs += [f"- {named(e)}: has stopped." for e in parked]
    lines += needs or ["- Nothing."]
    lines += ["Done in the last 24 hours:", f"- Runs: {len(runs)}."]
    lines += [f"- {_id(e.get('item'))}: {_stage(e.get('stage'))} to {_stage(e.get('to'))}."
              for e in advanced]
    for item_id, by in shipped.items():
        who = {"factory": ", merged by the factory", "operator": ", merged by you"}.get(by, "")
        if by == "factory" and item_id in rated:
            who += f" ({rated[item_id]} risk)"
        lines.append(f"- {_id(item_id)}: shipped{who}.")
        if item_id in changed:
            lines.append(f"- {_id(item_id)} changed {instructed[item_id]}.")
    for e in added:
        lines.append(f"- {_id(e.get('item'))} added: {plain(e.get('name'), NAME_MAX)} "
                     f"(noticed in {_id(e.get('source'))}).")
    for e in gone:
        why = f"It repeats {_id(e.get('duplicateOf'))}." if e.get("verdict") == "merge" \
            else "It was not worth doing."
        lines.append(f"- {_id(e.get('item'))} dropped: {plain(e.get('name'), NAME_MAX)}. {why}")
    lines += [f"- {_id(e.get('item'))}: {said_}." for e, said_ in ruled]
    lines += [f"- {asks.STEPS['yours'].format(item=named(dict(e, id=e.get('item'))))}"
              for e in theirs]
    for e in back:
        if e.get("type") == "pr-sent-back":
            lines.append(f"- {_id(e.get('item'))}: sent back to build by you.")
            continue
        origin = plain(e.get("from"), KIND_MAX)
        lines.append(f"- {_id(e.get('item'))}: sent back to build"
                     + (f" from {origin}." if origin else "."))
    for e in closed:
        number = _number(e.get("number"))
        what = f"pull request #{number}" if number is not None else "the pull request"
        lines.append(f"- {_id(e.get('item'))}: {what} was closed; it stays parked.")
    lines += [f"- {_id(e.get('item'))}: {plain(_left(e), LEFT_MAX)}" for e in left]
    lines += ["In place of asking:",
              f"- Assumed: {assumed}. Settled by default or precedent: {len(defaulted)}."
              + (f" Settled by the factory: {len(own)}." if own else "")]
    for e in defaulted:
        who = decisions.who({"by": e.get("by"), "precedent": e.get("precedent")})
        lines.append(f"- {_id(e.get('item'))} {_id(e.get('decision'))}: {plain(who, 60)}.")
    return _cut_lines(lines, DIGEST_MAX)


def _ruled(e) -> str | None:
    """What the factory did with an item in place of asking (a card it
    accepted itself, factory_settle): split it, combined it with another or
    dropped it. None for any other event."""
    if e.get("type") != "review-settled" or e.get("by") != "factory" \
            or e.get("action") != "accept":
        return None
    split = e.get("split")
    if isinstance(split, list) and split:
        return "split by the factory into " + ", ".join(_id(i) for i in split[:asks.PARTS_MAX])
    if e.get("mergedInto"):
        return f"combined with {_id(e['mergedInto'])} by the factory"
    return "dropped by the factory" if e.get("groomVerdict") == "retire" else None


def _cut_lines(lines: list, limit: int) -> str:
    """`lines` joined, within `limit` UTF-16 units; when cut, at a line's
    end, and MORE is the last line."""
    text = "\n".join(lines)
    if units(text) <= limit:
        return text
    kept, size = [], units(MORE)
    for line in lines:
        if size + units(line) + 1 > limit:
            break
        kept.append(line)
        size += units(line) + 1
    return "\n".join(kept + [MORE])


# -------------------------------------------------------------------- plan ----

def clean_notified(notified) -> dict:
    """The parts of state["notified"] this module keeps, each in its one
    shape: a missing or malformed part is empty."""
    found = notified if isinstance(notified, dict) else {}
    kept = {}
    entries = found.get("decisions")
    for key, entry in (entries.items() if isinstance(entries, dict) else ()):
        if not (isinstance(key, str) and isinstance(entry, dict)
                and isinstance(entry.get("digest"), str)):
            continue
        message_id = entry.get("messageId")
        kept[key] = {"digest": entry["digest"],
                     "messageId": message_id if _whole(message_id) else None,
                     "at": entry.get("at") if isinstance(entry.get("at"), str) else None,
                     "closed": entry.get("closed") is True,
                     "answerAt": entry.get("answerAt")
                     if isinstance(entry.get("answerAt"), str) else None}

    def stamps(name):
        part = found.get(name)
        return {k: v for k, v in (part.items() if isinstance(part, dict) else ())
                if isinstance(k, str) and isinstance(v, str)}

    def keys(name):
        part = found.get(name)
        return [k for k in part if isinstance(k, str)][-QUIET_SEEN_MAX:] \
            if isinstance(part, list) else []

    day = found.get("digestDay")
    error = found.get("error")
    return {"decisions": kept, "alerts": stamps("alerts"),
            "digestDay": day if isinstance(day, str) else None,
            "quietSeen": keys("quietSeen"), "pending": keys("pending"),
            "refused": stamps("refused"),
            "error": error if isinstance(error, str) else None}


def _decision_key(item_id, decision_id) -> str:
    return f"{item_id}:{decision_id}"


def plan(data: dict, cfg: dict, state: dict, now, project="", key="", events=None,
         has_page=None, note_at=None) -> list:
    """The actions that make what was said (state["notified"]) match what
    should have been said. Pure: no clock but `now`, no disk but what
    `has_page` reads, no network.
    `project` is the folder name, `key` the project key (for the buttons),
    `events` the last 24 hours of events (for the digest), `has_page` whether
    an item's mock page is on this computer (alerts), `note_at` when the
    weekly note that is there was written, or None (factory_note).

    Every action has "do", "key" and "kind". "send" carries "text" and
    "buttons" (with "digest" for a decision, "day" for the digest); "edit"
    carries "messageId" and "text"; "forget" carries a "text" and
    "messageId" when the message is edited first. The rest change only
    state["notified"]: "close" (settled, with no message to edit),
    "hold-back" (first seen during quiet hours), "mark" (said
    without a message), "unquiet" (quietSeen emptied) and "unrefuse" (a
    refused send whose subject is gone or said). An edit of a settled
    decision, and a close, carry the answer's "answerAt".

    The rules. An open decision with no entry, or whose entry's digest
    differs, is sent (the old message is edited to REPLACED first). A
    settled decision whose message still has buttons is edited to
    settled_text, one settled on Telegram too (the reader's edit may have
    failed). An entry whose decision is gone, or no longer waits at
    decide, is edited to GONE and forgotten. A closed message whose decision
    has an answer of another time (changed) is edited again. A send
    Telegram refused (notified["refused"]) is tried last. An alert is sent once and
    forgotten when its condition ends (a drawing's when the drawing is gone:
    _drawings_there); the digest once per local day. That a weekly note is
    ready is an alert too, "note:<at>": once for each note, the same sentence
    at either detail and nothing of the note, and only while it is on. In a
    quiet window nothing is sent or edited, and each key first seen there is
    held back (not a key already pending before it, notified["pending"]);
    when it ends, each decision still open, each drawing that still waits,
    the weekly note and each operator hold still in force is sent, while a
    parked item, a failed commit, a pull request that is yours or a failing
    merge step held back is marked as said: the next digest names each of
    them while it stands. Order: what changes only the record, then edits and forgets,
    decisions, alerts, the digest."""
    notified = clean_notified((state or {}).get("notified"))
    notify = cfg.get("notify") or {}
    detail = "minimal" if notify.get("detail") == "minimal" else "full"
    tz = (notify.get("digest") or {}).get("tz")
    mode = store.stage_mode(cfg, "questions")
    wanted, settled = {}, {}
    for item in data.get("items") or []:
        obj = item.get("factory") if isinstance(item, dict) else None
        if not isinstance(obj, dict) or item.get("status") in decisions.CLOSED:
            continue
        for decision in obj.get("decisions") or []:
            if not (isinstance(decision, dict) and isinstance(decision.get("id"), str)):
                continue
            name = _decision_key(item.get("id"), decision["id"])
            if isinstance(decision.get("answer"), dict):
                settled[name] = (item, decision)
            elif obj.get("stage") == "decide":
                wanted[name] = (item, decision)
    book, edits, sends, said, digest = [], [], [], [], []
    entries = notified["decisions"]
    for name in sorted(entries):
        entry = entries[name]
        if name in wanted:
            item, decision = wanted[name]
            if (entry["digest"] != decisions.digest(decision) and not entry["closed"]
                    and entry["messageId"] is not None):
                edits.append({"do": "edit", "key": name, "kind": "replaced",
                              "item": item.get("id"), "decision": decision["id"],
                              "messageId": entry["messageId"], "text": REPLACED,
                              "buttons": None})
            continue
        if name in settled:
            item, decision = settled[name]
            answer_at = decision["answer"].get("at")
            edit = {"do": "edit", "key": name, "kind": "settled", "item": item.get("id"),
                    "decision": decision["id"], "messageId": entry["messageId"],
                    "text": settled_text(project, item, decision, detail),
                    "buttons": None, "answerAt": answer_at}
            if entry["closed"]:
                # The operator changed the answer since the message showed one.
                if (entry["answerAt"] is not None and answer_at != entry["answerAt"]
                        and entry["messageId"] is not None):
                    edits.append(edit)
                continue
            if entry["messageId"] is None:
                book.append({"do": "close", "key": name, "kind": "decision",
                             "answerAt": answer_at})
            else:
                # Settled on Telegram too: the reader's own edit is only the
                # fast first version, and it may have failed. A 400 "message
                # is not modified" counts as done.
                edits.append(edit)
            continue
        if entry["closed"] or entry["messageId"] is None:
            book.append({"do": "forget", "key": name, "kind": "decision", "text": None})
        else:
            item_id, _, decision_id = name.partition(":")
            edits.append({"do": "forget", "key": name, "kind": "gone", "item": item_id,
                          "decision": decision_id, "messageId": entry["messageId"],
                          "text": GONE, "buttons": None})
    for name, (item, decision) in wanted.items():
        entry = entries.get(name)
        current = decisions.digest(decision)
        if entry is not None and entry["digest"] == current:
            continue
        rows = decision_buttons(key, item.get("id"), decision, detail)
        sends.append({"do": "send", "key": name, "kind": "decision", "item": item.get("id"),
                      "decision": decision["id"], "digest": current, "buttons": rows,
                      "text": decision_text(project, item, decision, mode, detail, tz,
                                            now=now, buttons=rows is not None)})
    like = status_like(data, cfg, state, project)
    current_alerts = alerts(like, notified["alerts"], has_page)
    standing = {*current_alerts, *_drawings_there(like), *(w["key"] for w in like["waits"])}
    if note_at is not None:
        standing.add(f"note:{note_at}")         # said once, also when switched off and on again
        if store.note_on(cfg):
            current_alerts[f"note:{note_at}"] = _prefixed(plain(project, PROJECT_MAX),
                                                          asks.NOTE["ready"])
    for name in sorted(notified["alerts"]):
        if name not in standing:
            book.append({"do": "forget", "key": name, "kind": "alert", "text": None})
    for name, text in current_alerts.items():
        if name not in notified["alerts"]:
            said.append({"do": "send", "key": name, "kind": "alert", "text": text,
                         "buttons": None, "item": _alert_item(name)})
    quiet_now = quiet(cfg, now) is not None
    day = None if quiet_now else digest_due(cfg, notified, now)
    if day is not None:
        kept = digest_day_kept(cfg, day, now)
        digest.append({"do": "send", "key": f"digest:{kept}", "kind": "digest", "day": kept,
                       "buttons": None,
                       "text": digest_text(project, like, events, detail)})
    planned = {a["key"] for a in sends + said + digest}
    book += [{"do": "unrefuse", "key": name, "kind": "refused"}
             for name in sorted(notified["refused"]) if name not in planned]
    if quiet_now:
        # Only what is first seen in the window is held back: a key that was
        # already waiting to go out (its send failed) goes out after it.
        seen = set(notified["quietSeen"]) | set(notified["pending"])
        book += [{"do": "hold-back", "key": a["key"], "kind": a["kind"]}
                 for a in sends + said if a["key"] not in seen]
        return book
    if notified["quietSeen"]:
        marked = {name for name in notified["quietSeen"]
                  if name.startswith(MARKED_AFTER_QUIET) and name in current_alerts
                  and name not in notified["alerts"]}
        book += [{"do": "mark", "key": name, "kind": "alert"} for name in sorted(marked)]
        book.append({"do": "unquiet", "key": None, "kind": "quiet"})
        said = [a for a in said if a["key"] not in marked]
    calls = edits + sends + said + digest
    # A send Telegram refused (a 400) goes last, so it holds nothing up.
    return (book + [a for a in calls if a["key"] not in notified["refused"]]
            + [a for a in calls if a["key"] in notified["refused"]])


def _alert_item(name: str):
    parts = name.split(":")
    return parts[1] if parts[0] in ("parked", "pr", "drawing", "step") and len(parts) > 1 else None


# --------------------------------------------------------------- send step ----

def _networked(action: dict) -> bool:
    return action["do"] in NETWORK or (action["do"] == "forget" and bool(action.get("text")))


def _record(notified: dict, action: dict, now, result) -> None:
    """Write what an action did into state["notified"]."""
    do, name, kind = action["do"], action["key"], action["kind"]
    entries, said = notified["decisions"], notified["alerts"]
    if do == "send" and kind == "decision":
        message_id = result.get("message_id") if isinstance(result, dict) else None
        entries[name] = {"digest": action["digest"],
                         "messageId": message_id if _whole(message_id) else None,
                         "at": store.iso(now), "closed": False, "answerAt": None}
    elif do == "send" and kind == "alert":
        said[name] = store.iso(now)
    elif do == "send" and kind == "digest":
        notified["digestDay"] = action["day"]
    elif do in ("edit", "close"):
        if name in entries:
            entries[name]["closed"] = True
            if action.get("answerAt") is not None:
                entries[name]["answerAt"] = action["answerAt"]
    elif do == "forget":
        (said if kind == "alert" else entries).pop(name, None)
    elif do == "mark":
        said[name] = store.iso(now)
    elif do == "hold-back":
        notified["quietSeen"] = (notified["quietSeen"] + [name])[-QUIET_SEEN_MAX:]
    elif do == "unquiet":
        notified["quietSeen"] = []
    elif do == "unrefuse":
        notified["refused"].pop(name, None)
    if do == "send":
        notified["refused"].pop(name, None)
        notified["pending"] = [k for k in notified["pending"] if k != name]


def _carry_out(client, secret: dict, action: dict):
    if action["do"] == "send":
        params = {"chat_id": secret["chatId"], "text": action["text"]}
        if action.get("buttons"):
            params["reply_markup"] = {"inline_keyboard": action["buttons"]}
        return client(secret, "sendMessage", params)
    return client(secret, "editMessageText", {"chat_id": secret["chatId"],
                                              "message_id": action["messageId"],
                                              "text": action["text"]})


def _event(path, type_: str, now, **fields) -> None:
    try:
        events.append(path, type_, now=now, **fields)
    except OSError as e:
        print(f"factory: could not write the event log ({e.strerror or type(e).__name__})",
              file=sys.stderr)


def repaired(state: dict) -> dict:
    """state["notified"], repaired in place: every part this module keeps
    in its one shape, every other key (readError) left as it is."""
    notified = state.get("notified")
    if not isinstance(notified, dict):
        notified = state["notified"] = {}
    notified.update(clean_notified(notified))
    return notified


REFUSED_REASON = "sending to Telegram: bad-request"     # a refusal whose words are gone


def is_refusal(reason) -> bool:
    """Whether a reason kept in notified["error"] is a send Telegram refused
    (a 400): only such a reason stays while a refused send waits, so a
    clean tick never brings back an error of another kind."""
    return isinstance(reason, str) and (reason == REFUSED_REASON or reason.startswith(
        "sending to Telegram: 400 "))


def failure_reason(error) -> str:
    """Why a call failed, as kept in notified["error"]: "sending to
    Telegram: " and the HTTP status with Telegram's description ("403
    Forbidden: bot was blocked by the user") when Telegram answered, else
    the error's kind; one line (store.one_line), never the token (the
    client scrubbed it). A flood's (429) description loses its digits: its
    "retry after N" changes on every tick, and a reason that changes is
    logged again."""
    status = getattr(error, "status", None)
    if _whole(status):
        description = str(getattr(error, "description", ""))
        if status == 429:
            description = re.sub(r"\s*\d+", "", description)
        words = f"{status} {description}"
    else:
        words = str(getattr(error, "kind", "other"))
    return store.one_line(f"sending to Telegram: {words}", REASON_MAX + 40)


def failed(backlog_path, state: dict, now, reason) -> None:
    """Record why a send step stopped: state["notified"]["error"], with one
    notify-failed event when the reason changes. None clears it."""
    notified = repaired(state)
    if reason is not None and notified.get("error") != reason:
        _event(Path(backlog_path), "notify-failed", now, reason=reason)
    notified["error"] = reason


BOT_RECORDS = ("decisions", "alerts", "refused", "pending", "quietSeen")


def _same_bot(path: Path, notified: dict, bot, now) -> None:
    """What notified records belongs to the bot in notified["bot"]. When
    the secret's botId differs from it (a missing value on either side is
    different, once), the old bot's records are forgotten, so what is open
    is sent afresh through the new bot and no edit ever goes to a message
    of another bot. digestDay, readError and error stay. One notify-reset
    event when something was forgotten."""
    if "bot" in notified and notified["bot"] == bot:
        return
    forgot = any(notified.get(name) for name in BOT_RECORDS)
    notified.update(decisions={}, alerts={}, refused={}, pending=[], quietSeen=[])
    notified["bot"] = bot
    if forgot:
        _event(path, "notify-reset", now, reason="the bot changed")


def send_step(backlog_path, cfg: dict, state: dict, now, client=None, sleep=None):
    """The tick's last step: say what should have been said. Called by
    factory.tick after _tick returned and its state was saved (a state that
    cannot be saved sends nothing), and the state is saved again after it, so it
    holds the tick lock only (never the write lock, never the machine's run
    slot); the backlog is loaded read-only.

    Does nothing (None) unless notify.telegram is on (the client is then
    not even imported), the factory is switched on and not stopped, and the
    secret exists. Then it registers the project with the reader (no write
    when the entry is unchanged), carries out plan's actions: those that
    change only the record at once, then at most ACTIONS_MAX calls, one
    second apart, each recorded in state["notified"] only once it
    succeeded. The stop switch is read right before each call (after the
    pause). A send Telegram refuses with a 400 is skipped (it still counts),
    remembered in notified["refused"] and tried last next time; the second
    in one step ends it. Any other failure stops the step. The reason is
    kept in notified["error"] (one notify-failed event when it changes),
    and stays while a refused send waits; a clean step with none waiting
    clears it. An edit Telegram refuses with a 400 is done: the
    message is gone or already says so. Each success is one notify-sent
    event (kind, item, decision), never a text. `client` and `sleep`
    default to factory_telegram.call and time.sleep. Returns {"calls",
    "error"}."""
    notify = cfg.get("notify") or {}
    if notify.get("telegram") != "on":
        return None
    path = Path(backlog_path).resolve()
    if not cfg.get("enabled") or store.stopped(path) is not None:
        return None
    import factory_telegram as telegram    # here: with Telegram off it is never loaded
    secret = telegram.load_secret()
    if secret is None:
        return None
    client = client or telegram.call
    sleep = sleep or time.sleep
    notified = repaired(state)
    _same_bot(path, notified, secret.get("botId"), now)
    if notified["digestDay"] is None:
        notified["digestDay"] = digest_days(cfg, now)[1]    # nothing owed before today
    try:
        telegram.register(path, now)
    except OSError as e:
        reason = f"registering with the reader: {type(e).__name__}"
        failed(path, state, now, reason)
        return {"calls": 0, "error": reason}
    data = core.load(path)
    project = stages.project_root(path).name
    found = None
    if digest_due(cfg, notified, now) is not None:
        try:
            found = events.span(path, now - timedelta(hours=24), now + timedelta(seconds=1))
        except OSError:
            found = []
    actions = plan(data, cfg, state, now, project=project, key=store.project_key(path),
                   events=found,
                   has_page=lambda item: factory_mock.read(path, item) is not None,
                   note_at=(factory_note.load(path)[0]["note"] or {}).get("at"))
    if quiet(cfg, now) is None:
        # What is waiting to go out, so quiet hours that begin before it does
        # do not take it for something new.
        notified["pending"] = [a["key"] for a in actions if a["do"] == "send"
                               and a["kind"] in ("decision", "alert")][-QUIET_SEEN_MAX:]
    calls, error, refused, refusal = 0, None, 0, None
    for action in actions:
        if not _networked(action):
            _record(notified, action, now, None)
            continue
        if calls >= ACTIONS_MAX:
            break
        if calls:
            sleep(1)
        if store.stopped(path) is not None:
            break                       # a stop that arrived during the step ends it
        calls += 1
        try:
            result = _carry_out(client, secret, action)
        except telegram.TelegramError as e:
            if e.kind != "bad-request":
                error = failure_reason(e)
                break
            if action["do"] == "send":  # skipped this tick, tried last on the next
                notified["refused"][action["key"]] = store.iso(now)
                refusal = failure_reason(e)
                refused += 1
                if refused >= REFUSED_MAX:
                    break               # a wrong chat or a blocked bot refuses them all
                continue
            result = None               # an edit: the message is gone, or already says so
        _record(notified, action, now, result)
        _event(path, "notify-sent", now, kind=action["kind"], item=action.get("item"),
               decision=action.get("decision"))
    if error is None and notified["refused"]:
        # Kept while a refused send waits, so the event is written once per
        # reason, not again whenever a tick does not reach that send.
        previous = notified.get("error")
        error = refusal or (previous if is_refusal(previous) else None) or REFUSED_REASON
    failed(path, state, now, error)
    return {"calls": calls, "error": error}
