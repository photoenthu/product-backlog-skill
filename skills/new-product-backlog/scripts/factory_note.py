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

What is where:
- the signs and the figures of the period are pure functions of the events,
  the rows, the stored acts and the clock (signs, figures, period);
- the note's file is <backlog dir>/factory/note.json, git-ignored: the last
  note, the week that was looked at, a request for a note, and what the
  operator did with each sign (load, _open);
- the job is registered as factory_stages.JOBS["note"], a job "apart"
  (factory_jobs): the day's work never waits for it;
- the operator's acts (ask, add, dismiss) and what is shown (shown).

The words are factory_asks', as every ready-made sentence is. This module
must not import factory.py or factory_jobs.py: both import factory_stages,
which loads this module at its end.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import core
import factory_asks as asks
import factory_events as events
import factory_git as fgit
import factory_stages as stages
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
TRIES_LEAST = 5                 # chances to happen again before "not since the update" is said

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

RULES = ("route", "risk", "class", "door", "tests-changed", "size", "base-moved")
"""Reasons that only hold a change back from being merged by the factory.
They count while merge.mode is "on"; with the mode off every pull request is
the operator's anyway, and these say nothing new."""
BY_KIND = ("class", "door", "tests-changed", "size")
"""Those of RULES that hold nothing back while merge.upTo is a level: what
they held before that was set is no trouble any more."""

NOTHING_TO_ACCEPT = tuple(reason for reason, words in asks.CARDS.items()
                          if words["accept"] is None)
"""The reasons of a review card that cannot be accepted: it asks the operator
to send the item back with a note, so doing that is an answer to the factory's
own question and no disagreement."""

NOT_AS_IT_WAS = ("taken-over", "tip-moved")
"""Reasons of a pull request that someone else changed: merged, it was not
merged as it was."""

OTHER_CAUSES = ("offDrawing", "undrawn", "notPlain", "unfinished")
"""What else a `reviewed` event names that makes a pull request a person's."""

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
    """The sign's key: the same for the same kind and cause in every period.
    Never raises: a lone surrogate is hashed as a question mark."""
    return f"{kind}-{hashlib.sha256(cause.encode('utf-8', 'replace')).hexdigest()[:16]}"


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
    {"kind", "cause", "at", "item" (or None), "stage" (or None), "costUsd"
    (or None), "text", "ref"}. `text` is the recorded problem, when there is one. Two cases of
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
    |           | the card was out of date, or had  |                             |
    |           | nothing to accept                 |                             |
    |           | decision-settled by the operator, | "answer"                    |
    |           | matched false                     |                             |
    |           | decision-settled disputed         | "assumption"                |
    |           | pr-sent-back                      | "finished"                  |
    |           | wireframe-change-asked            | "drawing"                   |
    | yours     | reviewed.why; pr-updated.why      | the reason, but `mode`, and |
    |           | while it is the operator's        | those of RULES only while   |
    |           |                                   | merge.mode is "on", and of  |
    |           |                                   | BY_KIND only while merges   |
    |           |                                   | go by kind                  |

    A card with nothing to accept is one of NOTHING_TO_ACCEPT, as
    review-settled says in `reason`; an event from before it did follows a
    build-blocked of the item with no other review-settled in between. The
    reason `escalated` does not count where being not shown the whole change
    is all the item's last review names for it (it did not ask for a person,
    and holds none of OTHER_CAUSES): the sign `unseen` says that. Nor does
    `risk`, where the rating was raised for that alone.

    The money of a failure is the cost of the run before it: the last
    run-finished of the same item and stage that did not work."""
    merges = store.stage_mode(cfg, "merge") == "on"
    by_risk = store.merge_level(cfg) != "kinds"
    out, runs, check = [], {}, {}
    blocked, unshown, unrated = set(), {}, {}

    def add(kind, cause, event, text=None, cost=None, ref=None):
        out.append({"kind": kind, "cause": cause, "at": event["ts"],
                    "item": _text(event, "item"), "stage": _text(event, "stage"),
                    "costUsd": cost, "text": text, "ref": ref})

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
            blocked.add(item)
        elif type_ == "review-settled":
            reason = _text(event, "reason")
            answered = reason in NOTHING_TO_ACCEPT if reason else item in blocked
            blocked.discard(item)
            if event.get("by") == "factory":
                continue                # it settled its own card: nobody disagreed
            if event.get("action") == "send-back" and event.get("outOfDate") is not True \
                    and not answered:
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
            if type_ == "reviewed":
                unshown[item] = bool(event.get("withheld")) \
                    and event.get("verdict") != "escalate" \
                    and not any(event.get(key) for key in OTHER_CAUSES)
                unrated[item] = event.get("raised") == ["unseen"] \
                    and event.get("rated") != "high"
                if event.get("withheld"):
                    add(UNSEEN, "part of the change", event)
            if type_ == "pr-updated" and event.get("who") != "operator":
                continue
            for reason in _texts(event, "why"):
                if (reason == "escalated" and unshown.get(item)
                        or reason == "risk" and unrated.get(item)):
                    continue
                if reason in asks.YOURS and (merges or reason not in RULES) \
                        and not (by_risk and reason in BY_KIND):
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


def chances(found, cfg, data) -> list:
    """The sign `chance`, as cases: for each class of change (merge.classes),
    the pull requests in a row, up to the newest, that hold only that class,
    that the operator merged, and that were theirs by the settings alone (the
    reasons `mode` and `class`), when there are CHANCE_LEAST of them and the
    settings still leave that class to the operator.

    A row ends, for each of the item's classes, with one the factory merged;
    with one that went back to be built again (also a stage-set before merge,
    or a review card's send-back after a passing review, or an item opened
    again after it was done), or that was changed
    by someone else (NOT_AS_IT_WAS, or a pr-merged with otherCommit: merged at
    another commit than the reviewed one), which also never counts in a row
    itself; and with one closed or left without a merge (item-parked at merge
    or for a closed pull request, pr-closed, pr-left, left, closed as
    discarded, closed as shipped by hand with no pr-merged before, removed
    from a review card). One with a passing review, no
    merge and no row in `data` was deleted by hand, which no event says: its
    rows end at that review. The classes are those of the item's
    last `reviewed` that names any, so a row can end only once the log has
    said them. One that came to the operator for a reason of its own neither
    counts nor ends a row. The reasons are those of the `reviewed` event
    before, brought up to date by pr-updated. Where in doubt no row is
    raised, because the sign argues for less oversight."""
    from factory_merge import CLOSED_REASON, UNCLASSED  # here: it imports factory_stages
    auto = (cfg.get("merge") or {}).get("auto") or [] if isinstance(cfg, dict) else []
    merges = store.stage_mode(cfg, "merge") == "on"
    if merges and store.merge_level(cfg) != "kinds":
        return []                       # the kinds decide nothing: the risk does
    rows, known, returned, passed, merged = {}, {}, set(), set(), set()
    before_merge = core.FACTORY_STAGES[:core.FACTORY_STAGES.index("merge")]
    ordered = _in_order(found)
    there = {row.get("id") for row in data.get("items") or [] if isinstance(row, dict)}
    there |= {_text(e, "item") for e in ordered if e["type"] == "pr-merged"}

    def end(item):
        for name in known.get(item, ([], []))[0]:
            rows.pop(name, None)

    def back(item):
        returned.add(item)
        end(item)

    for event in ordered:
        type_, item = event["type"], _text(event, "item")
        if item is None:
            continue
        if type_ in ("reviewed", "pr-updated"):
            classes, why = known.get(item, ([], []))[0], _texts(event, "why")
            if type_ == "reviewed":
                classes = _texts(event, "classes") or classes  # a refusal names none
            known[item] = (classes, why)
            if set(why) & set(NOT_AS_IT_WAS):
                returned.add(item)
            if item in returned:
                end(item)
            if type_ == "reviewed" and event.get("verdict") in ("pass", "escalate"):
                passed.add(item)
                if item not in there:
                    end(item)
        elif type_ in ("sent-back-to-build", "base-moved-on", "pr-sent-back", "reopened") \
                or type_ == "stage-set" and event.get("stage") in before_merge \
                or type_ == "review-settled" and event.get("action") == "send-back" \
                and item in passed:
            back(item)
        elif type_ in ("pr-closed", "pr-left", "left") \
                or type_ == "closed" and (event.get("status") == "discarded"
                                          or item not in merged) \
                or type_ == "review-settled" and event.get("action") == "remove" \
                or type_ == "item-parked" \
                and (event.get("stage") == "merge" or event.get("reason") == CLOSED_REASON):
            end(item)
        elif type_ == "pr-merged":
            merged.add(item)
            classes, why = known.get(item, ([], []))
            if event.get("otherCommit"):
                back(item)
            elif event.get("by") != "operator":
                end(item)
            elif item not in returned and len(classes) == 1 and classes[0] != UNCLASSED \
                    and why and set(why) <= {"mode", "class"}:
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


def _then(act) -> int:
    """How often the sign had happened when the operator acted on it."""
    count = act.get("count")
    return count if type(count) is int and count > 0 else 1


def _holds(act, row, count) -> bool:
    """Whether `act` still holds for a sign that happened `count` times. An
    item added and open (`row`) holds it however often it happens. A
    dismissal, and an added item that was discarded, hold while the count is
    below twice the act's."""
    if act.get("act") == "added" and row.get("status") != "discarded":
        return True
    return count < 2 * _then(act)


def _still(sign_cases, act, data, found) -> list:
    """The cases of one sign that count after what the operator did with it
    (`act`, or None). Dismissed: all, once there are at least twice as many as
    then. Added: none while the item is open; after it shipped those of later
    days; discarded, or dropped from the backlog by hand, as if dismissed."""
    if not isinstance(act, dict):
        return sign_cases
    row = added_item(act, data)
    if act.get("act") == "added":
        if row is None:
            return sign_cases           # never saved, or deleted since: nothing stands for it
        if row.get("status") == "shipped":
            day = shipped_on(row, found)
            return [c for c in sign_cases if day is None or _day(c["at"]) > day]
    return [] if _holds(act, row, len(sign_cases)) else sign_cases


def _tries(ordered, kind, group, start, end) -> int:
    """How often, after `start` and up to `end`, the trouble of the cases
    `group` could have happened again and did not: for work that failed the
    runs of the same steps that worked, for a review that was not shown all
    the reviews, for a finished change that went back or was given up on the
    changes that were built. 0 for what no update of the factory changes."""
    built = kind == SENT_BACK or kind == PARKED and group[0]["cause"] in ("verify", "review",
                                                                          "merge")
    steps = {c["stage"] for c in group}
    return sum(1 for e in ordered if start < e["ts"] <= end and (
        e["type"] == "run-finished" and e.get("outcome") == "ok" and _text(e, "stage") in steps
        if kind == FAILED else e["type"] == "reviewed" if kind == UNSEEN
        else built and e["type"] == "built"))


def _since(ordered, kind, group, end):
    """{"version", "at", "tries"} of the first update of the factory after the
    last case of `group`, when there were TRIES_LEAST tries since in which it
    did not happen again, else None. It may have fixed the trouble; nothing
    here says that it did, so the sign is marked and never left out."""
    last = group[-1]["at"]
    update = next((e for e in ordered if last < e["ts"] <= end and e["type"] == "plugin-updated"
                   and store.is_plugin_version(e.get("to")) and e["to"] != e.get("from")), None)
    if update is None:
        return None
    tries = _tries(ordered, kind, group, update["ts"], end)
    return {"version": update["to"], "at": update["ts"], "tries": tries} \
        if tries >= TRIES_LEAST else None


def signs(found, cfg, data, acts, start, now) -> list:
    """The signs of the period from `start` to `now`: each {"key", "kind",
    "cause", "count", "items" (ids, oldest first), "costUsd" (or None),
    "texts"}, and "since" when it has not come back since the factory was
    updated (_since). What happened most first and then what cost most, one
    with "since" after those without, a chance last. Pure: `found` is the log since LOG_DAYS, `acts` the note file's."""
    lo, hi = store.iso(start), store.iso(now)
    ordered = _in_order(found)
    groups: dict = {}
    for case in cases(found, cfg):
        if lo <= case["at"] <= hi:
            groups.setdefault((case["kind"], case["cause"]), []).append(case)
    for case in chances(found, cfg, data):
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
        since = _since(ordered, kind, group, hi)
        if since:
            out[-1]["since"] = since
    out.sort(key=lambda s: (s["kind"] == CHANCE, "since" in s, -s["count"],
                            -(s["costUsd"] or 0), s["key"]))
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

def figures(found, cfg, data, start, now) -> dict:
    """What became of the work from `start` to `now`, for the note's first two
    lines (asks.week_lines) and the run: {"merged", "mergedByYou", "sentBack",
    "parked", "failed", "disagreed", "costUsd", "costBy" ([[stage, dollars]],
    dearest first), "waited" ({"item", "hours"}, or None)}, and "costUnknown":
    True when a run of a model is in the log without its cost. `sentBack` and
    `parked` count items. Pure."""
    lo, hi = store.iso(start), store.iso(now)
    ordered = _in_order(found)
    inside = [e for e in ordered if lo <= e["ts"] <= hi]

    def of(*types):
        return [e for e in inside if e["type"] in types]

    troubles = [c for c in cases(found, {}) if lo <= c["at"] <= hi]
    merged = of("pr-merged")
    spent: dict = {}
    # A run of a model that started and left no cost. A stage done by code has
    # no model; a run that never started has no capUsd (append drops a None).
    unknown = any(_text(e, "model") and _cost(e) is None and e.get("capUsd") is not None
                  for e in of("run-finished", "run-abandoned"))
    for event in of("run-finished"):
        cost = _cost(event)
        if cost:
            stage = _text(event, "stage") or "unknown"
            spent[stage] = spent.get(stage, 0) + cost
    out = {
        "merged": len(merged),
        "mergedByYou": sum(1 for e in merged if e.get("by") == "operator"),
        "sentBack": len({_text(e, "item") for e in of("sent-back-to-build", "pr-sent-back")}),
        "parked": len({_text(e, "item") for e in of("item-parked")}),
        "failed": sum(1 for c in troubles if c["kind"] == FAILED),
        "disagreed": len(_once([c for c in troubles if c["kind"] == DISAGREED])),
        "costUsd": round(sum(spent.values()), 4),
        "costBy": [[stage, round(cost, 4)] for stage, cost in
                   sorted(spent.items(), key=lambda pair: (-pair[1], pair[0]))],
        "waited": _waited(ordered, cfg, data, lo, now)}
    if unknown:
        out["costUnknown"] = True
    return out


def _waited(ordered, cfg, data, lo, now):
    """What waited longest for the operator, still waiting or answered since
    `lo`: {"item", "hours"}. An item waits from when it came to decide until it
    left it or was settled. A finished change waits from when it became the
    operator's: when `reviewed` or pr-updated says why it is, or, while
    merge.mode is not "on" and each of them is theirs, when it came to merge;
    until they merged it or sent it back, or it was given up on or taken out.
    One the factory merged, sent back by itself or took back (pr-updated)
    never waited for them. What waits now is read from the rows, and a pull
    request's beginning from the log: one the log does not say is left out."""
    merges = store.stage_mode(cfg, "merge") == "on"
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
        if type_ == "sent-back-to-build" \
                or type_ == "pr-merged" and event.get("by") != "operator" \
                or type_ == "pr-updated" and event.get("who") != "operator":
            since.pop(item, None)
        elif type_ in ("review-settled", "pr-merged", "pr-sent-back", "closed", "left",
                       "stage-set", "item-parked") \
                or type_ == "stage-advanced" and event.get("stage") == "decide":
            ended(item, at)
        elif type_ == "pr-updated" or type_ == "reviewed" and _texts(event, "why"):
            since.setdefault(item, at)
        to = {"stage-advanced": event.get("to"), "stage-set": event.get("stage")}.get(type_)
        if to == "decide" or to == "merge" and not merges:
            since.setdefault(item, at)
    for row in data.get("items") or []:
        obj = row.get("factory") if isinstance(row, dict) else None
        if not isinstance(obj, dict) or row.get("status") in ("shipped", "discarded"):
            continue
        pr = obj.get("pr") if isinstance(obj.get("pr"), dict) else {}
        theirs = obj.get("stage") == "merge" and pr.get("who") == "operator"
        if obj.get("stage") == "decide" or theirs and not merges:
            began = obj.get("stageSince")
        else:
            began = since.get(row.get("id")) if theirs else None
        try:
            waits.append((row.get("id"), now - store.parse_iso(began)))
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


# ------------------------------------------------------------ the note's file ----
#
# {"version": 1,
#  "asked":  when the operator asked for a note, or None,
#  "week":   the Monday (YYYY-MM-DD) of the week whose look was done, or None,
#  "looked": when code last looked, or None,
#  "gaveUp": when the last look was given up, its tries used up, or None once a
#            later one was done,
#  "note":   the last note, or None: {"at", "from", "to", "run" (or None),
#            "signs" (how many there were), "dropped", "figures",
#            "suggestions": [{"key", "kind", "about", "keeps", "do", "name"?,
#            "description"?, "count", "items", "costUsd", "since"? (_since's)}]},
#  "acts":   {sign key: {"act": "added" or "dismissed", "at", "note" (the
#            note's "at"), "count", "item"?, "createdAt"?}}}
#
# Written only inside core.write_lock: the tick, the editor and the command
# line are three processes.

ABOUT = ("project", "factory", "settings")
SUGGESTIONS_MAX = 5
KEEPS_MAX = 200
DO_MAX = 300
NAME_MAX = 120
DESCRIPTION_MAX = 1000
ACTS_MAX = 200                  # the newest are kept
MONDAY_HOUR = 6                 # on this computer's clock
ASKED_DAYS = 7                  # a request that is older is as if never made


def _is_time(value) -> bool:
    return isinstance(value, str) and _day(value) is not None


def _is_count(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _is_times(value) -> bool:
    """Whether `value` says how often a sign happened. A suggestion without
    that is never shown: the line under it would say it happened 0 times."""
    return _is_count(value) and value >= 1


def _clean_since(value):
    """A stored `since` (_since) as this module wrote it, or None."""
    if isinstance(value, dict) and store.is_plugin_version(value.get("version")) \
            and _is_time(value.get("at")) and _is_times(value.get("tries")):
        return {k: value[k] for k in ("version", "at", "tries")}
    return None


def _clean_suggestion(value):
    """One stored suggestion as this module wrote it, or None. Half a
    character (a lone surrogate, only by hand) is replaced: no file could hold
    the item made from it."""
    if not (isinstance(value, dict) and value.get("about") in ABOUT
            and all(isinstance(value.get(k), str) and value[k]
                    for k in ("key", "kind", "keeps", "do"))
            and _is_times(value.get("count")) and isinstance(value.get("items"), list)):
        return None
    kept = {k: value[k] for k in ("key", "kind", "about", "count")}
    kept.update((k, store.plain_text(value[k])) for k in ("keeps", "do"))
    kept["items"] = [store.plain_text(i) for i in value["items"] if isinstance(i, str)]
    kept["costUsd"] = _cost(value)
    since = _clean_since(value.get("since"))
    if since:
        kept["since"] = since
    if all(isinstance(value.get(k), str) and value[k].strip() for k in ("name", "description")):
        kept.update((k, store.plain_text(value[k])) for k in ("name", "description"))
    return kept


def _clean(value) -> dict:
    """The file's record with everything that is not as this module wrote it
    left out. Never raises."""
    value = value if isinstance(value, dict) else {}
    out = {"version": 1, "asked": None, "week": None, "looked": None, "gaveUp": None,
           "note": None, "acts": {}}
    for key in ("asked", "looked", "gaveUp"):
        if _is_time(value.get(key)):
            out[key] = value[key]
    if isinstance(value.get("week"), str) and re.fullmatch(r"\d{4}-\d\d-\d\d", value["week"]):
        out["week"] = value["week"]
    note = value.get("note")
    if isinstance(note, dict) and all(_is_time(note.get(k)) for k in ("at", "from", "to")):
        found = note.get("suggestions") if isinstance(note.get("suggestions"), list) else []
        out["note"] = {
            "at": note["at"], "from": note["from"], "to": note["to"], "run": _text(note, "run"),
            "signs": note["signs"] if _is_count(note.get("signs")) else 0,
            "dropped": note["dropped"] if _is_count(note.get("dropped")) else 0,
            "figures": note["figures"] if isinstance(note.get("figures"), dict) else {},
            "suggestions": [s for s in map(_clean_suggestion, found[:SUGGESTIONS_MAX]) if s]}
    acts = value.get("acts") if isinstance(value.get("acts"), dict) else {}
    for key, act in acts.items():
        if isinstance(act, dict) and act.get("act") in ("added", "dismissed") \
                and _is_time(act.get("at")) and _is_count(act.get("count")):
            out["acts"][key] = act
    return out


def _unopened(backlog_path):
    """The sentence for a note's file that is there and cannot be opened (no
    permission, a folder in its place), or None."""
    path = store.note_path(backlog_path)
    try:
        path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError:
        return asks.NOTE["unopened"].format(
            file=path.relative_to(Path(backlog_path).parent).as_posix())
    return None


def _openable(backlog_path) -> None:
    said = _unopened(backlog_path)
    if said:
        raise core.BacklogError(said)


def load(backlog_path):
    """(the note file's record, whether the file is damaged), for a reader. A
    missing file is an empty record. A file that cannot be read, or that is
    not a JSON object, is an empty record and True. Never raises."""
    try:
        value = json.loads(store.note_path(backlog_path).read_bytes().decode("utf-8"))
    except FileNotFoundError:
        return _clean(None), False
    except (OSError, ValueError, RecursionError):
        return _clean(None), True
    return _clean(value), not isinstance(value, dict)


def _open(backlog_path) -> dict:
    """The record, for a writer, inside core.write_lock. A file that is not a
    JSON object is set aside first (note.json.<stamp>.bad), so what the
    operator did with a sign is lost and nothing else is. One that cannot be
    read at all raises: writing over it could lose what it holds."""
    path = store.note_path(backlog_path)
    _openable(backlog_path)
    try:
        value = json.loads(path.read_bytes().decode("utf-8"))
    except FileNotFoundError:
        return _clean(None)
    except OSError:
        raise core.BacklogError(_unopened(backlog_path) or "the weekly note's file changed")
    except (ValueError, RecursionError):
        value = None
    if not isinstance(value, dict):
        store._set_aside(path)
    return _clean(value)


def _save(backlog_path, record: dict) -> None:
    acts = sorted(record["acts"].items(), key=lambda pair: pair[1]["at"])
    store.ensure_dir(backlog_path)
    store.write_json(store.note_path(backlog_path),
                     dict(record, acts=dict(acts[-ACTS_MAX:])))


# ------------------------------------------------------------------- the job ----

NOTE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["suggestions"],
    "properties": {"suggestions": {"type": "array", "items": {
        "type": "object",
        "properties": {key: {"type": "string"}
                       for key in ("sign", "about", "keeps", "do", "name", "description")}}}},
}
"""The run's --json-schema. A suggestion has no limit, no required field and
no closed list in it: the CLI enforces what it is given, and a note must not
be lost over the length of a sentence. The prompt names the limits and `kept`
applies them."""


def _monday(now):
    """(the Monday of this week, when its look opens), on this computer's
    clock."""
    today = now.astimezone().date()
    monday = today - timedelta(days=today.weekday())
    opens = datetime(monday.year, monday.month, monday.day, MONDAY_HOUR).astimezone()
    return monday, opens


def _week_done(record: dict, monday):
    """The recorded week (its Monday) while it says that the look of the week
    of `monday` was done, or given up, else None. One up to 7 days ahead says
    so too: the clock was set back over a Monday, or the computer travelled,
    and the same days would be looked at, and paid for, twice."""
    try:
        week = date.fromisoformat(record["week"] or "")
    except ValueError:
        return None
    return week if timedelta(0) <= week - monday <= timedelta(days=7) else None


def _asked(record: dict, now):
    """When the operator asked for a note, or None. A request older than
    ASKED_DAYS (the factory was off, say) is as if never made."""
    at = record["asked"]
    return at if at and now - store.parse_iso(at) <= timedelta(days=ASKED_DAYS) else None


def _look_done(record: dict, now) -> None:
    """Note on `record` that code looked. Before Monday's hour it was not
    this week's look, which is still to come."""
    monday, opens = _monday(now)
    record["looked"] = store.iso(now)
    record["gaveUp"] = None
    if now >= opens and _week_done(record, monday) is None:
        record["week"] = monday.isoformat()


def _due(cfg, data, state, now, backlog_path):
    """None when a look is due: the operator asked for a note, or this week's
    look is still to be done and its Monday, from six in the morning, has
    come. A computer that was off is caught up with later in the week; a week
    that went by is not."""
    record, _ = load(backlog_path)
    monday, opens = _monday(now)
    if _asked(record, now):
        return None
    if _week_done(record, monday) is not None:
        return "this week's look was done"
    return None if now >= opens else "it is not Monday morning yet"


def _look(backlog_path, cfg, data, now, record):
    """(when the period began, the log, its signs)."""
    last = store.parse_iso(record["note"]["to"]) if record["note"] else None
    start = period(now, last)
    log = events.span(backlog_path, now - timedelta(days=LOG_DAYS), now + timedelta(seconds=1),
                      packed=True)
    return start, log, signs(log, cfg, data, record["acts"], start, now)


def _shortcut(cfg, data, state, now, backlog_path):
    """What needs no run: the first week the note is switched on, unless that
    day is a Monday (the first look is on the next Monday); and a look that
    found no sign. On a Monday that leaves no note and says nothing; when the
    operator asked, a note that says so in code's words. None: write one.
    A note's file that cannot be opened raises before any of it, so no run is
    paid for that could not be stored. So does a look whose runs failed
    maxAttempts times already (_failed_runs): the engine counts the tries of
    one UTC day, and a look may not cost more because midnight came between."""
    _openable(backlog_path)
    record, _ = load(backlog_path)
    asked = _asked(record, now)
    first = not asked and record["week"] is None and now.astimezone().weekday() != 0
    start, log, found = (None, [], []) if first else _look(backlog_path, cfg, data, now, record)
    if found:
        if _failed_runs(log, asked or store.iso(_monday(now)[1])) >= cfg["maxAttempts"]:
            raise core.BacklogError("this note's tries are used up")
        return None
    with core.write_lock(backlog_path):
        record = _open(backlog_path)
        _look_done(record, now)
        if first:
            record["looked"] = None         # nothing was looked at
        record["asked"] = None
        if asked:
            record["note"] = _new_note(now, store.iso(start), store.iso(now), None,
                                       figures(log, cfg, data, start, now), 0, [], 0)
        _save(backlog_path, record)
    return {"events": [["note-written", {"signs": 0, "suggestions": 0}]] if asked else []}


def _failed_runs(log, since) -> int:
    """How many of the note's runs failed since `since`, as the engine counts
    an attempt: not one that was stopped, interrupted or held."""
    return sum(1 for e in log if e.get("stage") == "note" and e["ts"] >= since
               and (e.get("type") == "run-finished" and e.get("outcome") not in NOT_A_FAILURE
                    or e.get("type") == "run-abandoned" and not e.get("interrupted")))


def _give_up(backlog_path, cfg, now) -> None:
    """The job used up its tries (factory_jobs, "gaveUp"): this week's look is
    over and a request with it, so the next try is next Monday's or the
    operator's. A look may cost one more try and no more. Raises, and records
    nothing, when the file cannot be opened."""
    with core.write_lock(backlog_path):
        record = _open(backlog_path)
        monday, _ = _monday(now)
        if _week_done(record, monday) is None:
            record["week"] = monday.isoformat()
        record.update(asked=None, gaveUp=store.iso(now))
        _save(backlog_path, record)


def _new_note(now, start, end, run, counted, how_many, suggestions, dropped) -> dict:
    return {"at": store.iso(now), "from": start, "to": end, "run": run, "signs": how_many,
            "dropped": dropped, "figures": counted, "suggestions": suggestions}


def _row_texts(sign, row) -> list:
    """What the row itself records about the trouble, when it still does."""
    obj = row.get("factory") if isinstance(row.get("factory"), dict) else {}
    cause = sign["cause"].partition(":")[0]
    if sign["kind"] == UNSEEN:
        reviewed = obj.get("reviewed") if isinstance(obj.get("reviewed"), dict) else {}
        found = reviewed.get("withheld")
        return [asks.withheld_words(t) for t in found] if isinstance(found, list) else []
    if sign["kind"] == SENT_BACK:
        rework = obj.get("rework") if isinstance(obj.get("rework"), dict) else {}
        return [rework.get("evidence")] if rework.get("from") == cause else []
    if sign["kind"] == PARKED:
        return [obj.get("parkedReason")]
    if sign["kind"] == DISAGREED and cause == "card":
        return [obj.get("concern")]
    return []


def _input(cfg, data, backlog_path, context) -> dict:
    """What the run reads: the signs in code's words with what was recorded,
    the figures of the period, and the settings a suggestion may be about."""
    now = context["now"]
    record, _ = load(backlog_path)
    start, log, found = _look(backlog_path, cfg, data, now, record)
    rows = {row.get("id"): row for row in data["items"]}
    given = []
    for at, sign in enumerate(found, 1):
        of = [rows[i] for i in reversed(sign["items"]) if i in rows]    # the newest first
        given.append({
            "id": f"S{at}", "key": sign["key"], "kind": sign["kind"],
            "what": asks.sign_words(sign["kind"], sign["cause"],
                                    sign["texts"][0] if sign["texts"] else ""),
            "count": sign["count"], "costUsd": sign["costUsd"],
            "items": [{"id": i, "name": fgit.clean(rows[i].get("name"), NAME_MAX)
                       if i in rows else ""} for i in sign["items"]],
            "recorded": _some([*sign["texts"], *(t for row in of for t in _row_texts(sign, row))])})
        if "since" in sign:
            given[-1]["since"] = sign["since"]
    merge = cfg.get("merge") or {}
    return {"from": store.iso(start), "to": store.iso(now), "signs": given,
            "figures": figures(log, cfg, data, start, now),
            "settings": {"merges": store.stage_mode(cfg, "merge") == "on",
                         "mergesAlone": list(merge.get("auto") or [])}}


def _spec(cfg, result_path) -> dict:
    text = stages.voiced("note").replace("{input}", str(Path(result_path).parent / "input.json"))
    return stages.stage_spec(cfg, "note", text, jsonSchema=NOTE_SCHEMA)


def _validate(result, data) -> list:
    """Only a result with no list of suggestions is thrown away; what is
    wrong inside one costs that suggestion, or a part of it (kept)."""
    if isinstance(result, dict) and isinstance(result.get("suggestions"), list):
        return []
    return ["suggestions: must be a list"]


def _said(value, most) -> str:
    """A model's text as it is stored: one plain line, no absolute path, no
    code fence, cut at a word to `most`; "" when a reader would see nothing."""
    text = stages.without_fences(fgit.clean(value, 20_000) if isinstance(value, str) else "")
    text = asks._start(text, most)
    return text if asks._plain(text, most) else ""


def kept(result, given) -> tuple:
    """(the suggestions as they are stored, how many were dropped) from the
    run's result and the signs it was given (input.json's). A suggestion is
    dropped when it is about no sign that was given, about one without a count
    of at least 1, about one an earlier one is about, says nothing to do, or
    comes after SUGGESTIONS_MAX good ones. A
    part that is unusable is left out: without `keeps` the sign's own sentence
    stands; an `about` nobody knows is the factory; one about the project
    without a name and a description can be copied and not added. Every number
    is the sign's."""
    known = {s["id"]: s for s in given if _is_times(s.get("count"))}
    out, used, found = [], set(), result["suggestions"]
    for entry in found:
        entry = entry if isinstance(entry, dict) else {}
        sign = known.get(entry["sign"]) if isinstance(entry.get("sign"), str) else None
        do = _said(entry.get("do"), DO_MAX)
        if sign is None or sign["id"] in used or not do or len(out) == SUGGESTIONS_MAX:
            continue
        used.add(sign["id"])
        about = entry.get("about") if entry.get("about") in ABOUT else "factory"
        one = {"key": sign["key"], "kind": sign["kind"],
               "about": "settings" if sign["kind"] == CHANCE else about,
               "keeps": _said(entry.get("keeps"), KEEPS_MAX) or sign["what"], "do": do,
               "count": sign["count"], "items": [i["id"] for i in sign["items"]],
               "costUsd": sign["costUsd"]}
        since = _clean_since(sign.get("since"))
        if since:
            one["since"] = since
        name = _said(entry.get("name"), NAME_MAX)
        description = _said(entry.get("description"), DESCRIPTION_MAX)
        if one["about"] == "project" and name and description:
            one.update(name=name, description=description)
        out.append(one)
    return out, len(found) - len(out)


def _finish(backlog_path, cfg, result, now, run_id) -> dict:
    """Store the note. Inside core.write_lock, which the engine holds. The
    signs and the figures are those the run was given (its input.json). Safe
    to apply twice: the second writes the same note."""
    try:
        seen = json.loads(stages.input_path(backlog_path, run_id).read_text(encoding="utf-8"))
        given, counted, start, end = (seen[k] for k in ("signs", "figures", "from", "to"))
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise core.BacklogError(f"could not read the run's input.json: {type(e).__name__}")
    suggestions, dropped = kept(result, given)
    record = _open(backlog_path)
    _look_done(record, now)
    record["asked"] = None
    record["note"] = _new_note(now, start, end, run_id, counted, len(given), suggestions, dropped)
    _save(backlog_path, record)
    return {"events": [["note-written", {"run": run_id, "signs": len(given),
                                         "suggestions": len(suggestions), "dropped": dropped}]]}


stages.JOBS["note"] = {
    "apart": True,
    "context": True,
    "due": _due,
    "shortcut": _shortcut,
    "input": _input,
    "spec": _spec,
    "result": "structured",
    "validate": _validate,
    "finish": _finish,
    "gaveUp": _give_up,
}


# --------------------------------------------------------- what is shown ----

def _in_view(note) -> list:
    """The note's suggestions in the order they are shown and numbered: those
    about the project first, else as the run gave them."""
    return sorted(note["suggestions"], key=lambda s: s["about"] != "project")


def _standing(suggestion, record, data):
    """What the operator did with the suggestion, as long as it stands (the
    rule is _holds, whichever note it was pressed on: a press can land while
    the next note is being written). An added item stands on the note it was
    added from, and on a later one while it is open. None when the act is gone
    (its item was never saved, or was deleted since) or no longer holds."""
    act = record["acts"].get(suggestion["key"])
    if act is None:
        return None
    row = added_item(act, data)
    if act["act"] == "added":
        if row is None:
            return None
        if act.get("note") == record["note"]["at"]:
            return act
        if row.get("status") == "shipped":
            return None
    return act if _holds(act, row, suggestion["count"]) else None


def _local_day(at) -> str:
    return asks.long_day(_day(at))


def _line(one) -> str:
    """The line of numbers under the suggestion `one`: all of it is code's."""
    since = one.get("since")
    return asks.sign_line(one["kind"], one["count"], one["items"], one["costUsd"],
                          since and dict(since, day=_local_day(since["at"])))


def _next_look(record, now):
    """The day of the next look by itself, None when it is this day's or was
    due and is still to be done."""
    monday, opens = _monday(now)
    done = _week_done(record, monday)
    if done is None and record["week"] is None and now.astimezone().weekday() != 0:
        done = monday
    if done is not None:
        return done + timedelta(days=7)
    return monday if now < opens else None


def _used_up(state, now) -> bool:
    """Whether the job's tries for the engine's day are used up: nothing is
    tried again before the next one."""
    daily = state.get("daily") if isinstance(state, dict) else None
    entry = daily.get("note") if isinstance(daily, dict) else None
    return isinstance(entry, dict) and entry.get("outcome") == "gave-up" \
        and daily.get("day") == store.iso(now)[:10]


def shown(backlog_path, cfg, data, state, now, runs=True) -> dict:
    """The note for the Factory tab and `factory note`, in ready-made words:
    {"on", "title", "says" (lines about the note's state), "asked" (the one of
    those that says a new note was asked for, or None), "canAsk", "note"
    (None or {"at", "written", "lines", "groups": [{"title", "suggestions":
    [{"n", "sign", "keeps", "do", "line", "asItem", "description", "settled",
    "item", "canAdd", "canDismiss", "copy"}]}]})}. `runs`: whether the factory
    starts anything now. With the note switched off a note that is there is
    still shown, with nothing to press but Copy. Never raises for the file."""
    on = store.note_on(cfg)
    unopened = _unopened(backlog_path)
    if unopened:
        return {"on": on, "title": asks.NOTE["title"],
                "says": [unopened] if on else [unopened, asks.NOTE["off"]],
                "asked": None, "canAsk": False, "note": None}
    record, damaged = load(backlog_path)
    says, asked = [], None
    if damaged:
        says.append(asks.NOTE["damaged"])
    if not on:
        says.append(asks.NOTE["off"])
    elif _asked(record, now):
        asked = asks.NOTE["asked, used up" if _used_up(state, now)
                          else "asked" if runs else "asked, not running"]
        says.append(asked)
    elif record["gaveUp"] and _week_done(record, _monday(now)[0]) is not None:
        says.append(asks.NOTE["gave-up"])
    else:
        looked = record["looked"]
        after = _next_look(record, now)
        if record["note"] is None and looked is None:
            says.append(asks.NOTE["purpose"])
            if after:
                says.append(asks.NOTE["first"].format(day=asks.long_day(after)))
            elif not _used_up(state, now):
                says.append(asks.NOTE["first, now"])
        elif looked and (record["note"] is None or looked > record["note"]["at"]):
            says.append(asks.NOTE["looked"].format(day=_local_day(looked)))
    return {"on": on, "title": asks.NOTE["title"], "says": says, "asked": asked,
            "canAsk": on and not _asked(record, now),
            "note": _shown_note(record, data, on) if record["note"] else None}


def _is_open(act, data) -> bool:
    """Whether the item of an "added" act that stands (_standing) is open."""
    return added_item(act, data).get("status") in asks.OPEN_STATUSES


def _added_words(act, data) -> str:
    return asks.NOTE["added" if _is_open(act, data) else "added, closed"].format(item=act["item"])


def _shown_note(record, data, on) -> dict:
    note = record["note"]
    lines = asks.week_lines(note["figures"])
    if not note["suggestions"]:
        lines.append(asks.NOTE["none usable" if note["signs"] else "quiet"])
    groups: dict = {}
    for n, one in enumerate(_in_view(note), 1):
        act = _standing(one, record, data)
        line = _line(one)
        project = one["about"] == "project"
        settled = None
        if act is not None:
            settled = (_added_words(act, data) if act["act"] == "added"
                       else asks.NOTE["dismissed"].format(n=2 * max(1, act["count"])))
        groups.setdefault(asks.NOTE["project" if project else "factory"], []).append({
            "n": n, "sign": one["key"], "keeps": one["keeps"], "do": one["do"],
            "line": line, "settled": settled,
            "asItem": asks.NOTE["as item"].format(name=one["name"]) if "name" in one else None,
            "description": one.get("description"),
            "item": act["item"] if act is not None and act["act"] == "added" else None,
            "canAdd": on and act is None and "name" in one,
            "canDismiss": on and act is None,
            "copy": None if "name" in one else asks.NOTE["copy"].format(
                keeps=one["keeps"], do=one["do"], line=line, day=_local_day(note["at"]))})
    return {"at": note["at"], "lines": lines,
            "written": asks.NOTE["written"].format(
                day=_local_day(note["at"]), start=_local_day(note["from"]),
                end=_local_day(note["to"])),
            "groups": [{"title": title, "suggestions": found} for title, found in groups.items()]}


# ----------------------------------------------------- what the operator does ----
#
# Each is called inside core.write_lock, which the caller takes once, and
# returns {"summary", "line" (of the backlog's commit, or None), "events"}.

def _acting(backlog_path, cfg) -> dict:
    if not store.note_on(cfg):
        raise core.BacklogError(asks.NOTE["off"])
    return _open(backlog_path)


def ask(backlog_path, cfg, state, now) -> dict:
    """"Write one now": the next tick that may run a model writes it, or the
    next day's when today's tries are used up. Asking twice is asking once."""
    record = _acting(backlog_path, cfg)
    found = []
    if not _asked(record, now):
        record["asked"] = store.iso(now)
        _save(backlog_path, record)
        found = [["note-asked", {}]]
    return {"summary": asks.NOTE["asked, used up" if _used_up(state, now) else "asked for"],
            "line": None, "events": found}


def _chosen(record, key, note_at):
    """The suggestion about the sign `key` in the note the operator saw."""
    note = record["note"]
    if note is None or note["at"] != note_at:
        raise _changed(record)
    for one in note["suggestions"]:
        if one["key"] == key:
            return one
    raise core.BacklogError(asks.NOTE["no such"])


def numbered(backlog_path, number, note_at) -> str:
    """The sign of suggestion `number` as `factory note` printed the note
    written at `note_at`."""
    _openable(backlog_path)
    record, _ = load(backlog_path)
    if record["note"] is None or record["note"]["at"] != note_at:
        raise _changed(record)
    found = _in_view(record["note"])
    if not 1 <= number <= len(found):
        raise core.BacklogError(asks.NOTE["no such"])
    return found[number - 1]["key"]


def _changed(record):
    import factory_intake as intake         # here: it imports factory_stages
    return intake.Changed(asks.NOTE["changed" if record["note"] else "no note"])


def add(backlog_path, cfg, key, note_at, now) -> dict:
    """"Add to backlog": the suggestion as a new item, once. The act is
    written before the backlog, with the item's id and createdAt, and counts
    only while the backlog holds that very item: a crash between the two
    leaves an act that means nothing, and a second press, whatever the first
    one got to, never adds a second item."""
    record = _acting(backlog_path, cfg)
    one = _chosen(record, key, note_at)
    data = core.load(backlog_path)
    act = _standing(one, record, data)
    if act is not None and act["act"] == "added":
        return {"summary": _added_words(act, data), "item": act["item"],
                "line": None, "events": []}
    if "name" not in one:
        raise core.BacklogError(asks.NOTE["not addable"])
    line = _line(one)
    origin = asks.NOTE["origin"].format(day=_local_day(note_at), line=line)
    stamp = now.astimezone(core.ET).isoformat(timespec="seconds")     # as core.now_iso
    item = core.add_item(data, name=one["name"], _now=stamp,
                         description=f"{one['description']}\n\n{origin}")
    before = record["acts"].get(key)
    record["acts"][key] = {"act": "added", "at": store.iso(now), "note": note_at,
                           "count": one["count"], "item": item["id"],
                           "createdAt": item["createdAt"]}
    _save(backlog_path, record)
    try:
        core.save(backlog_path, data)
    except Exception:
        record["acts"].pop(key)
        if before is not None:
            record["acts"][key] = before
        _save(backlog_path, record)
        raise
    return {"summary": asks.NOTE["added"].format(item=item["id"]), "item": item["id"],
            "line": f"{item['id']}: added from the weekly note",
            "events": [["note-added", {"item": item["id"], "sign": one["kind"],
                                       "count": one["count"]}]]}


def dismiss(backlog_path, cfg, key, note_at, now) -> dict:
    """"Not worth it": the sign is not raised again until a period holds at
    least twice as many cases."""
    record = _acting(backlog_path, cfg)
    one = _chosen(record, key, note_at)
    data = core.load(backlog_path)
    act = _standing(one, record, data)
    if act is not None and act["act"] == "added":
        raise core.BacklogError(asks.NOTE["is an item" if _is_open(act, data)
                                          else "settled"].format(item=act["item"]))
    found = []
    if act is None:
        record["acts"][key] = {"act": "dismissed", "at": store.iso(now), "note": note_at,
                               "count": one["count"]}
        _save(backlog_path, record)
        found = [["note-dismissed", {"sign": one["kind"], "count": one["count"]}]]
    return {"summary": asks.NOTE["dismissed"].format(n=2 * max(1, one["count"])),
            "line": None, "events": found}
