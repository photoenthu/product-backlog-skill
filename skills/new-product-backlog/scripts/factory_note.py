# skills/new-product-backlog/scripts/factory_note.py
"""The weekly note: what keeps going wrong, and what could be changed. Pure
stdlib.

Once a week, and when the operator asks, code reads the event log and the
backlog's rows and finds the signs: one kind of trouble with one cause that
happened at least twice. A read-only run then writes at most five
suggestions, each about one sign. The operator adds one to the backlog, says
it is not worth it, or copies it.

The note only tells. Nothing here changes an item, a stage or a setting, and
nothing reads a suggestion to decide anything. Every number shown is code's.

The signs and the figures of the period are pure functions of the events,
the rows, what the operator did with a sign before, and the clock.

The words are factory_asks', as every ready-made sentence is. This module
must not import factory.py or factory_jobs.py.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta

import core
import factory_asks as asks
import factory_git as fgit
import factory_store as store

# ------------------------------------------------------------- the signs ----

SIGN_LEAST = 2                  # a sign that happened less often is worth no note
CHANCE_LEAST = 10               # pull requests in a row for the sign `chance`
PERIOD_DAYS = 7                 # the period at least, and
PERIOD_MOST = 28                # at most
LOG_DAYS = 90                   # how far back the log is read: for the row of the sign
#                                 `chance`, and for when something began to wait or shipped
SIGNS_MAX = 20                  # signs given to the run
TEXTS_MAX = 3                   # recorded texts of one sign, and
TEXT_MAX = 300                  # characters of one
CAUSE_MAX = 160

FAILED = "failed"               # work that gave nothing usable
UNSEEN = "unseen"               # a review that was not shown everything
SENT_BACK = "sent-back"         # a finished change that went back to be built again
PARKED = "parked"               # an item the factory gave up on
DISAGREED = "disagreed"         # the operator decided otherwise
YOURS = "yours"                 # why a pull request came to the operator
CHANCE = "chance"               # no trouble: a setting that could be loosened

NOT_A_FAILURE = ("ok", "stopped", "interrupted", "held")
"""Outcomes of a run that are no failure of its work: a stop or a pause ended
it, and nothing was charged to anyone."""
OWN_RUNS = ("probe", "note")    # runs of no item that are no work of the project

RULES = ("route", "class", "door", "tests-changed", "size", "base-moved")
"""Reasons that only hold a change back from being merged by the factory.
They count while merge.mode is "on"; with the mode off every pull request is
the operator's anyway, and these say nothing new."""

_FAILED_PARK = re.compile(r"[a-z]+ failed \d+ times: (.*)", re.S)   # factory._settle's reason
_FIELD = re.compile(r"^(?:[\w-]+(?:\[[^\]]*\])*(?:\.[\w-]+(?:\[[^\]]*\])*)*:\s+)+")
_QUOTED = re.compile(r"(?<!\w)'[^']{1,200}'(?!\w)|\"[^\"]{1,200}\"|(?<!`)`[^`]{1,200}`(?!`)")
_PATHLIKE = re.compile(r"\S*[/\\]\S+")
_HEX = re.compile(r"\b(?=[0-9a-f]*\d)[0-9a-f]{7,}\b")
_NAMED = re.compile(r"\b[a-z]+-\d+\b")                      # BL-012, D-003
_NUMBER = re.compile(r"\d+(?:[.,:]\d+)*")


def comparable(text) -> str:
    """A recorded error made comparable, so that the same trouble has the same
    cause whatever item, run or number it names: one line, its first problem
    only, the name of the field in front of it, quoted words, paths, ids, hex
    names and numbers taken out. A text that leaves nothing is "unknown"."""
    said = store.one_line(text, 2000).lower()
    said = _FIELD.sub("", said.split("; ")[0])
    for pattern, blank in ((_QUOTED, "…"), (_PATHLIKE, "…"), (_NAMED, "…"), (_HEX, "…"),
                           (_NUMBER, "#")):
        said = pattern.sub(blank, said)
    said = " ".join(said.split()).strip(" .")
    return said[:CAUSE_MAX] if any(c.isalnum() for c in said) else "unknown"


def sign_key(kind: str, cause: str) -> str:
    """The sign's key: the same for the same kind and cause in every period."""
    return f"{kind}-{hashlib.sha256(cause.encode('utf-8')).hexdigest()[:16]}"


def _text(event, key):
    value = event.get(key)
    return value if isinstance(value, str) else None


def _texts(event, key) -> list:
    value = event.get(key)
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _cost(event):
    value = event.get("costUsd")
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) \
        and 0 <= value < 10_000 else None


def _in_order(found) -> list:
    """The events that can be read, oldest first."""
    kept = [e for e in found if isinstance(e, dict) and _text(e, "ts") and _text(e, "type")
            and _day(e["ts"]) is not None]
    return sorted(kept, key=lambda e: e["ts"])


def _day(at):
    """The day on this computer's clock of an event's time, or None."""
    try:
        return store.parse_iso(at).astimezone().date()
    except (TypeError, ValueError, OverflowError):
        return None


def cases(found, cfg) -> list:
    """Every case of trouble the events `found` hold, oldest first, each
    {"kind", "cause", "at", "item" (or None), "costUsd" (or None), "text",
    "ref"}. `text` is the recorded problem, when there is one. Two cases of
    one sign with the same item and the same `ref` are one case (ref None:
    each counts). What the log does not say is not guessed.

    | kind      | event                             | cause                       |
    |-----------|-----------------------------------|-----------------------------|
    | failed    | stage-failed; item-parked after   | comparable(error)           |
    |           | the last failed attempt;          |                             |
    |           | run-finished of a job that failed |                             |
    | unseen    | reviewed with withheld            | "part of the change"        |
    | sent-back | sent-back-to-build                | from; for verify also the   |
    |           |                                   | command verified.failed     |
    |           | build-blocked                     | "blocked"                   |
    | parked    | item-parked by a step's own word  | the step                    |
    | disagreed | review-settled send-back, unless  | "card"                      |
    |           | the card was out of date          |                             |
    |           | decision-settled by the operator, | "answer"                    |
    |           | matched false                     |                             |
    |           | decision-settled disputed         | "assumption"                |
    |           | pr-sent-back                      | "finished"                  |
    |           | wireframe-change-asked            | "drawing"                   |
    | yours     | reviewed.why; pr-updated.why      | the reason, but `mode`, and |
    |           | while it is the operator's        | those of RULES only while   |
    |           |                                   | merge.mode is "on"          |

    The money of a failure is the cost of the run before it: the last
    run-finished of the same item and stage that did not work."""
    merges = store.stage_mode(cfg, "merge") == "on"
    out, runs, check = [], {}, {}

    def add(kind, cause, event, text=None, cost=None, ref=None):
        out.append({"kind": kind, "cause": cause, "at": event["ts"],
                    "item": _text(event, "item"), "costUsd": cost, "text": text, "ref": ref})

    for event in _in_order(found):
        type_, item = event["type"], _text(event, "item")
        stage = _text(event, "stage")
        if type_ == "run-finished":
            if event.get("outcome") in NOT_A_FAILURE or event.get("by") == "doctor":
                runs.pop((item, stage), None)
            elif item is not None:
                runs[(item, stage)] = _cost(event)
            elif stage not in OWN_RUNS:
                error = _text(event, "error") or _text(event, "outcome")
                add(FAILED, comparable(error), event, error, _cost(event))
        elif type_ == "stage-failed":
            error = _text(event, "error")
            add(FAILED, comparable(error), event, error, runs.pop((item, stage), None))
        elif type_ == "item-parked":
            reason = _text(event, "reason") or ""
            last = _FAILED_PARK.fullmatch(reason)
            if last or _text(event, "error"):
                error = _text(event, "error") or last.group(1)
                add(FAILED, comparable(error), event, error, runs.pop((item, stage), None))
            else:
                add(PARKED, stage or "unknown", event, reason)
        elif type_ == "verified":
            check[item] = _text(event, "failed") if event.get("passed") is False else None
        elif type_ == "sent-back-to-build":
            origin = _text(event, "from") or "unknown"
            if origin == "verify" and check.get(item):
                origin = f"verify:{store.one_line(check[item], core.CHECK_NAME_MAX)}"
            add(SENT_BACK, origin, event)
        elif type_ == "build-blocked":
            add(SENT_BACK, "blocked", event)
        elif type_ == "review-settled":
            if event.get("action") == "send-back" and event.get("outOfDate") is not True:
                add(DISAGREED, "card", event)
        elif type_ == "decision-settled" and event.get("by") == "operator":
            if event.get("disputed") is True:
                add(DISAGREED, "assumption", event)
            elif event.get("matched") is False:
                add(DISAGREED, "answer", event, ref=_text(event, "decision"))
        elif type_ == "pr-sent-back":
            add(DISAGREED, "finished", event)
        elif type_ == "wireframe-change-asked":
            add(DISAGREED, "drawing", event)
        elif type_ in ("reviewed", "pr-updated"):
            if type_ == "reviewed" and event.get("withheld"):
                add(UNSEEN, "part of the change", event)
            if type_ == "pr-updated" and event.get("who") != "operator":
                continue
            for reason in _texts(event, "why"):
                if reason in asks.YOURS and (merges or reason not in RULES):
                    add(YOURS, reason, event, ref=reason)
    return out


def _once(found) -> list:
    """`found` without the second case of the same item and `ref`."""
    seen, out = set(), []
    for case in found:
        mark = (case["item"], case["ref"])
        if case["ref"] is None or mark not in seen:
            out.append(case)
        seen.add(mark)
    return out


def chances(found, cfg) -> list:
    """The sign `chance`, as cases: for each class of change (merge.classes),
    the pull requests in a row, up to the newest, that hold only that class,
    that the operator merged, and that were theirs by the settings alone (the
    reasons `mode` and `class`), when there are CHANCE_LEAST of them and the
    settings still leave that class to the operator. One of that class that
    went back to be built again, or that the factory merged, ends a row. One
    that came to the operator for a reason of its own neither counts nor ends
    it. The classes and the reasons are those of the `reviewed` event before,
    the reasons brought up to date by pr-updated."""
    from factory_merge import UNCLASSED     # here: factory_merge imports factory_stages
    auto = (cfg.get("merge") or {}).get("auto") or [] if isinstance(cfg, dict) else []
    merges = store.stage_mode(cfg, "merge") == "on"
    rows, known = {}, {}
    for event in _in_order(found):
        type_, item = event["type"], _text(event, "item")
        if item is None:
            continue
        if type_ == "reviewed":
            known[item] = (_texts(event, "classes"), _texts(event, "why"))
        elif type_ == "pr-updated":
            known[item] = (known.get(item, ([], []))[0], _texts(event, "why"))
        elif type_ in ("sent-back-to-build", "pr-sent-back", "pr-merged"):
            classes, why = known.get(item, ([], []))
            if type_ != "pr-merged" or event.get("by") != "operator":
                for name in classes:
                    rows.pop(name, None)
            elif len(classes) == 1 and classes[0] != UNCLASSED and why \
                    and set(why) <= {"mode", "class"}:
                rows.setdefault(classes[0], []).append(
                    {"kind": CHANCE, "cause": classes[0], "at": event["ts"], "item": item,
                     "costUsd": None, "text": None, "ref": None})
    return [case for name, row in rows.items()
            if len(row) >= CHANCE_LEAST and not (merges and name in auto) for case in row]


def shipped_on(row, found):
    """The day the item shipped, on this computer's clock: the last time the
    log says it was merged or closed as shipped, else the row's last change.
    None when neither can be read."""
    days = [_day(e["ts"]) for e in _in_order(found) if e.get("item") == row.get("id")
            and (e["type"] == "pr-merged"
                 or (e["type"] == "closed" and e.get("status") == "shipped"))]
    if days:
        return days[-1]
    try:
        return datetime.fromisoformat(row.get("updatedAt")).astimezone().date()
    except (TypeError, ValueError, OverflowError):
        return None


def added_item(act, data):
    """The backlog's row that a suggestion became, or None: the act was
    written before the backlog was saved (add), so only a row with the act's
    id and its createdAt is that item."""
    if not (isinstance(act, dict) and act.get("act") == "added"):
        return None
    return next((row for row in data.get("items") or [] if isinstance(row, dict)
                 and row.get("id") == act.get("item")
                 and row.get("createdAt") == act.get("createdAt")), None)


def _still(sign_cases, act, data, found) -> list:
    """The cases of one sign that count after what the operator did with it
    (`act`, or None). Dismissed: all, once there are at least twice as many as
    then. Added: none while the item is open; after it shipped those of later
    days; discarded, or dropped from the backlog by hand, as if dismissed."""
    if not isinstance(act, dict):
        return sign_cases
    if act.get("act") == "added":
        row = added_item(act, data)
        if row is None:
            return sign_cases           # never saved, or deleted since: nothing stands for it
        if row.get("status") == "shipped":
            day = shipped_on(row, found)
            return [c for c in sign_cases if day is None or _day(c["at"]) > day]
        if row.get("status") != "discarded":
            return []
    count = act.get("count")
    then = count if type(count) is int and count > 0 else 1
    return sign_cases if len(sign_cases) >= 2 * then else []


def signs(found, cfg, data, acts, start, now) -> list:
    """The signs of the period from `start` to `now`: each {"key", "kind",
    "cause", "count", "items" (ids, oldest first), "costUsd" (or None),
    "texts"}, what happened most first and then what cost most, a chance last.
    Pure: `found` is the log since LOG_DAYS, `acts` the note file's."""
    lo, hi = store.iso(start), store.iso(now)
    groups: dict = {}
    for case in cases(found, cfg):
        if lo <= case["at"] <= hi:
            groups.setdefault((case["kind"], case["cause"]), []).append(case)
    for case in chances(found, cfg):
        groups.setdefault((case["kind"], case["cause"]), []).append(case)
    out = []
    for (kind, cause), group in groups.items():
        key = sign_key(kind, cause)
        if kind == CHANCE and not lo <= group[-1]["at"] <= hi:
            continue                    # nothing new in the row: it was said before
        group = _still(_once(group), acts.get(key), data, found)
        if len(group) < (CHANCE_LEAST if kind == CHANCE else SIGN_LEAST):
            continue
        spent = [c["costUsd"] for c in group if c["costUsd"] is not None]
        items = list(dict.fromkeys(c["item"] for c in reversed(group) if c["item"]))[::-1]
        out.append({"key": key, "kind": kind, "cause": cause, "count": len(group),
                    "items": items, "costUsd": round(sum(spent), 4) if spent else None,
                    "texts": _some(c["text"] for c in reversed(group))})
    out.sort(key=lambda s: (s["kind"] == CHANCE, -s["count"], -(s["costUsd"] or 0), s["key"]))
    return out[:SIGNS_MAX]


def _some(texts) -> list:
    """At most TEXTS_MAX different texts as they may be shown: one line each,
    no absolute path, cut to TEXT_MAX."""
    out = []
    for text in texts:
        said = fgit.clean(text, TEXT_MAX) if isinstance(text, str) else ""
        if said and said not in out:
            out.append(said)
        if len(out) == TEXTS_MAX:
            break
    return out


# ------------------------------------------------- the figures and the period ----

def figures(found, data, start, now) -> dict:
    """What became of the work from `start` to `now`, for the note's first two
    lines (asks.week_lines) and the run: {"merged", "mergedByYou", "sentBack",
    "parked", "failed", "disagreed", "costUsd", "costBy" ([[stage, dollars]],
    dearest first), "waited" ({"item", "hours"}, or None)}. Pure."""
    lo, hi = store.iso(start), store.iso(now)
    ordered = _in_order(found)
    inside = [e for e in ordered if lo <= e["ts"] <= hi]

    def of(*types):
        return [e for e in inside if e["type"] in types]

    troubles = [c for c in cases(found, {}) if lo <= c["at"] <= hi]
    merged = of("pr-merged")
    spent: dict = {}
    for event in of("run-finished"):
        cost = _cost(event)
        if cost:
            stage = _text(event, "stage") or "unknown"
            spent[stage] = spent.get(stage, 0) + cost
    return {
        "merged": len(merged),
        "mergedByYou": sum(1 for e in merged if e.get("by") == "operator"),
        "sentBack": len(of("sent-back-to-build", "pr-sent-back")),
        "parked": len(of("item-parked")),
        "failed": sum(1 for c in troubles if c["kind"] == FAILED),
        "disagreed": len(_once([c for c in troubles if c["kind"] == DISAGREED])),
        "costUsd": round(sum(spent.values()), 4),
        "costBy": [[stage, round(cost, 4)] for stage, cost in
                   sorted(spent.items(), key=lambda pair: (-pair[1], pair[0]))],
        "waited": _waited(ordered, data, lo, now)}


def _waited(ordered, data, lo, now):
    """What waited longest for the operator, still waiting or answered since
    `lo`: {"item", "hours"}. An item waits from when it came to decide until it
    left it or was settled, and from when it came to merge until the operator
    merged it or sent it back; one the factory merged, or sent back by itself,
    never waited for them. What waits now is read from the rows."""
    since: dict = {}
    waits = []

    def ended(item, at):
        began = since.pop(item, None)
        if began is not None and at >= lo:
            waits.append((item, store.parse_iso(at) - store.parse_iso(began)))

    for event in ordered:
        type_, item, at = event["type"], _text(event, "item"), event["ts"]
        if item is None:
            continue
        if type_ == "sent-back-to-build" or type_ == "pr-merged" \
                and event.get("by") != "operator":
            since.pop(item, None)
        elif type_ in ("review-settled", "pr-merged", "pr-sent-back", "closed", "left",
                       "stage-set") \
                or type_ == "stage-advanced" and event.get("stage") == "decide":
            ended(item, at)
        to = {"stage-advanced": event.get("to"), "stage-set": event.get("stage")}.get(type_)
        if to in ("decide", "merge"):
            since.setdefault(item, at)
    for row in data.get("items") or []:
        obj = row.get("factory") if isinstance(row, dict) else None
        if not isinstance(obj, dict) or row.get("status") in ("shipped", "discarded"):
            continue
        pr = obj.get("pr") if isinstance(obj.get("pr"), dict) else {}
        if obj.get("stage") == "decide" or (obj.get("stage") == "merge"
                                            and pr.get("who") == "operator"):
            try:
                waits.append((row.get("id"), now - store.parse_iso(obj.get("stageSince"))))
            except (TypeError, ValueError):
                continue
    if not waits:
        return None
    item, longest = max(waits, key=lambda pair: pair[1])
    return {"item": item, "hours": max(0, int(longest.total_seconds() // 3600))}


def period(now, last=None) -> datetime:
    """When the period a note at `now` covers began: PERIOD_DAYS ago, or where
    the `last` note's period ended when that is longer ago, at most
    PERIOD_MOST days. Pure."""
    start = now - timedelta(days=PERIOD_DAYS)
    if last is not None and last < start:
        start = max(last, now - timedelta(days=PERIOD_MOST))
    return start
