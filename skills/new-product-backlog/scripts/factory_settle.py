# skills/new-product-backlog/scripts/factory_settle.py
"""What the factory does with a card that waits for the operator in a project
where it settles such things itself (decisions.settledBy "factory").

The open questions of an item are answered where they are raised
(factory_decisions.build and _apply). This is the other half: the review
cards. Each is accepted the way the operator accepts one
(factory_intake.review, `by` "factory"), so everything an accept refuses is
refused here too. What cannot be accepted gets one more look (`retried` on the
row) with a note that says what is missing, and is parked when that did not
help: it never goes round in a loop, and the operator is told.

A card stays with the operator where the stage it came from is in mode
`report` now (they asked to look), where it would close or split an item that
was closed without asking before and that they opened again, and where the row
cannot be written.

`settle` is a step of the tick. It imports what factory_intake imports, and
factory.py only inside a function."""
from __future__ import annotations

from pathlib import Path

import core
import factory_asks as asks
import factory_stages               # first of the stages' modules: it loads the rest in order
import factory_decisions as decisions
import factory_intake as intake
import factory_store as store

BY = "factory"
ENDS = ("retire", "merge", "split")     # verdicts that close the item itself
STAGE_OF = {"groom": "groom", "triage": "triage"}   # a reason's first word: whose card it is
LOOK_AGAIN = ("triage-not-evaluated", "triage-send-back", "triage-sent-back-again")
SPLIT_AGAIN = ("This item is already a part of a larger one that was split. Do not split it again: "
               "narrow it to what one change can hold, and say what is left out.")


def _stage(reason) -> str | None:
    """The stage whose mode says whether the operator asked to see a card
    with this reason, or None for one this release does not know."""
    if reason not in asks.CARDS:
        return None
    if reason == decisions.TOO_MANY:
        return "questions"
    if reason == intake.BUILD_BLOCKED:
        return "build"
    return STAGE_OF[reason.split("-")[0]]


def _rec(value) -> dict:
    return value if isinstance(value, dict) else {}


def _said(value, most) -> str:
    return store.one_line(value, most).strip()


def action(item, cfg):
    """What becomes of the item's card: None (it is the operator's, or it has
    none), ("accept", None, None), or ("again", note, why): one more look with
    that note, and `why` it stops when it had one already."""
    obj = _rec(item.get("factory"))
    review = obj.get("review")
    if obj.get("stage") != "decide" or not isinstance(review, dict) \
            or item.get("status") in intake.CLOSED_STATUSES:
        return None
    reasons = review.get("reasons")
    if not (isinstance(reasons, list) and reasons):
        return None
    stages = [_stage(r) if isinstance(r, str) else None for r in reasons]
    if not all(stage and store.factory_settles(cfg, stage) for stage in stages):
        return None
    if intake.BUILD_BLOCKED in reasons:
        blocked = _rec(_rec(obj.get("build")).get("blocked"))
        question = _said(blocked.get("question"), 1500) or "it did not say on what"
        return ("again", _cut(
            f"Building this stopped on a question: {question} Nobody will answer it: choose the "
            "answer that is easiest to undo later and write it into the item."),
            f"building it stopped on a question again: {question}")
    if decisions.TOO_MANY in reasons:
        asked = _rec(obj.get("questions")).get("tooMany")
        asked = [q for q in asked if isinstance(q, str)] if isinstance(asked, list) else []
        return ("again", decisions._concern(asked),
                "it is too open to build, also after a second look")
    verdict = _rec(obj.get("groom")).get("verdict")
    notes = str(item.get("notes") or "")
    if verdict in ENDS and any(note.strip() in notes for note in (
            intake.CLOSED_NOTE, factory_stages.DROPPED_NOTE)):
        return None                     # they opened it again: they want it
    if verdict == "split" and intake.PART_NOTE.strip() in notes:
        return "again", SPLIT_AGAIN, "it is too large for one change, and it was split once already"
    if verdict not in ENDS + ("done",) and any(r in LOOK_AGAIN for r in reasons):
        triage = _rec(obj.get("triage"))
        scores = _rec(triage.get("scores"))
        why = " ".join(filter(None, (_said(text, 300) for key, text in _rec(
            triage.get("reasons")).items() if scores.get(key) == 0)))
        return ("again", _cut("This was found not ready to be built. Make it specific enough to "
                              f"build and to check. {why}".strip()),
                "it is still not ready to be built after a second look"
                + (f": {_said(why, 500)}" if why else ""))
    return "accept", None, None


def _cut(text) -> str:
    return text[:core.CONCERN_MAX]


def _again(path, item, note, why, now) -> tuple:
    """(events, lines) of one more look, or of parking an item that had it.
    The caller holds core.write_lock."""
    obj, item_id = item["factory"], item["id"]
    if obj.get("retried") is not True:
        done = intake.review(path, item_id, "send-back", now, BY, note=note,
                             since=obj.get("stageSince"))
        return [], [done["line"]]
    from factory import _parked             # here: factory.py imports this module
    stage = next(filter(None, map(_stage, obj["review"]["reasons"])), "groom")
    data = core.load(path)
    parked = _parked({k: v for k, v in obj.items() if k != "review"}, stage, why, now)
    core.set_factory(data, item_id, parked)
    core.save(path, data)
    return ([["item-parked", {"item": item_id, "stage": stage, "reason": parked["parkedReason"]}]],
            [f"factory: {item_id} parked, it needs you"])


def _one(path, item_id, now) -> tuple:
    """(events, lines) for the card of one item, as it is now. The caller
    holds core.write_lock. BacklogError when the row cannot be written."""
    cfg, data = store.load_config(path), core.load(path)
    item = next((i for i in data["items"] if i["id"] == item_id), None)
    found = action(item, cfg) if item else None
    if found is None:
        return [], []
    does, note, why = found
    if does == "accept":
        try:
            done = intake.review(path, item_id, "accept", now, BY,
                                 since=item["factory"].get("stageSince"))
            return [], [done["line"]]
        except core.BacklogError as e:      # what an operator's Accept is refused for
            said = _said(str(e), 1000)
            note, why = _cut(f"What was suggested for this item could not be done: {said}"), \
                f"what the factory suggested for it could not be done: {said}"
    return _again(path, item, note, why, now)


def settle(path, cfg, now) -> dict:
    """Settle each card that waits: {"events", "lines"}, for the caller to
    write and commit (factory_intake.review writes its own event). The write
    lock is taken once for each item, and not at all while there is nothing
    to do. An item core refuses to write keeps its card, and the others go
    ahead."""
    path = Path(path).resolve()
    out = {"events": [], "lines": []}
    if not store.factory_settles(cfg):
        return out
    waiting = [item["id"] for item in core.load(path)["items"] if action(item, cfg)]
    for item_id in waiting:
        with core.write_lock(path):
            try:
                found, lines = _one(path, item_id, now)
            except core.BacklogError:
                continue                    # the card stays, and the tab shows it
        out["events"] += found
        out["lines"] += lines
    return out
