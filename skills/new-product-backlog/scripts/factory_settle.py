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
`report` now (they asked to look); where it would close or split an item that
was closed without asking before and that they opened again; where it would
drop an item another open one depends on, or drop or merge one they wrote a
step on; where one more look would throw away their own words (_their_word);
and where the row cannot be written. A verdict on a text that was changed
since is not carried out: the item is looked at again.

`settle` is a step of the tick. It imports what factory_intake imports, and
factory.py only inside a function."""
from __future__ import annotations

from pathlib import Path

import core
import factory_asks as asks
import factory_stages               # first of the stages' modules: it loads the rest in order
import factory_decisions as decisions
import factory_intake as intake
import factory_risk as risk
import factory_steps as steps
import factory_store as store
import factory_wireframe as wireframe

BY = "factory"
ENDS = ("retire", "merge", "split")     # verdicts that close the item itself
STAGE_OF = {"groom": "groom", "triage": "triage"}   # a reason's first word: whose card it is
LOOK_AGAIN = ("triage-not-evaluated", "triage-send-back", "triage-sent-back-again")
SPLIT_AGAIN = ("This item is already a part of a larger one that was split. Do not split it again: "
               "narrow it to what one change can hold, and say what is left out.")


CHANGED = ("This item was changed after it was last looked at, so what was suggested then was not "
           "done. Look at it as it is now.")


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


def _their_word(item) -> bool:
    """Whether the row holds something the operator said that one more look
    would throw away (factory._staged and the groom that follows clear the
    build's records, the answers and the drawing): their answer to a
    question, their choice to merge it, the drawing they approved, or the
    note they sent a build back with."""
    obj = _rec(item.get("factory"))
    answers = obj.get("decisions") if isinstance(obj.get("decisions"), list) else []
    return (any(_rec(_rec(d).get("answer")).get("by") == "operator" for d in answers)
            or risk.chose_to_merge(item) or wireframe.approved(obj) is not None
            or _rec(obj.get("rework")).get("from") == "operator")


def action(item, cfg, data=None):
    """_action, but None where one more look would throw away what the
    operator said (_their_word): the card is then theirs. `data` is the
    backlog the item is in."""
    found = _action(item, cfg, data if isinstance(data, dict) else {"items": [item]})
    return None if found and found[0] == "again" and _their_word(item) else found


def _action(item, cfg, data):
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
            f"building it stopped on a question: {question}")
    if decisions.TOO_MANY in reasons:
        asked = _rec(obj.get("questions")).get("tooMany")
        asked = [q for q in asked if isinstance(q, str)] if isinstance(asked, list) else []
        return ("again", decisions._concern(asked),
                "it is too open to build")
    verdict = _rec(obj.get("groom")).get("verdict")
    notes = str(item.get("notes") or "")
    if verdict in ENDS and any(note.strip() in notes for note in (
            intake.CLOSED_NOTE, factory_stages.DROPPED_NOTE)):
        return None                     # they opened it again: they want it
    if verdict in ("retire", "merge") and any(
            step["by"] == "operator" for step in steps.on_item(item)):
        return None                     # they wrote down what they will do for it
    if verdict == "retire" and any(
            item["id"] in (other.get("dependencies") or []) for other in data["items"]
            if other.get("status") not in intake.CLOSED_STATUSES):
        return None                     # something they still want waits for it
    if verdict in ENDS + ("done",) and _rec(_rec(obj.get("groom")).get("basis")).get("item") \
            != factory_stages.basis_hashes(item, data)[0]:
        return ("again", CHANGED, "it was changed after the factory had looked at it")
    if verdict == "split" and intake.PART_NOTE.strip() in notes:
        return "again", SPLIT_AGAIN, "it is too large for one change, and it is already a part of one that was split"
    if verdict not in ENDS + ("done",) and any(r in LOOK_AGAIN for r in reasons):
        triage = _rec(obj.get("triage"))
        scores = _rec(triage.get("scores"))
        why = " ".join(filter(None, (_said(text, 300) for key, text in _rec(
            triage.get("reasons")).items() if scores.get(key) == 0)))
        return ("again", _cut("This was found not ready to be built. Make it specific enough to "
                              f"build and to check. {why}".strip()),
                "it is not ready to be built"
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
    found = action(item, cfg, data) if item else None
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
            if _their_word(item):
                return [], []           # the card stays: only they can say which goes
    return _again(path, item, note, why, now)


def settle(path, cfg, state, now, emit) -> list:
    """Settle each card that waits, and return the lines to commit. `emit`
    (type, fields) writes an event, called as soon as its row is saved
    (factory_intake.review writes its own), so a failure at a later item loses
    none. The write lock is taken once for each item, and not at all while
    there is nothing to do. An item core refuses to write keeps its card, with
    one card-skipped event (state["cardsNoted"], pruned to what is still so),
    and the others go ahead."""
    path = Path(path).resolve()
    noted = state.get("cardsNoted") if isinstance(state.get("cardsNoted"), list) else []
    out, still = [], []
    if not store.factory_settles(cfg):
        state["cardsNoted"] = still
        return out
    data = core.load(path)
    waiting = [item["id"] for item in data["items"] if action(item, cfg, data)]
    for item_id in waiting:
        with core.write_lock(path):
            try:
                found, lines = _one(path, item_id, now)
            except core.BacklogError as e:  # the card stays, and the tab shows it
                still.append(item_id)
                found, lines = [], []
                if item_id not in noted:
                    found = [["card-skipped", {"item": item_id, "error": _said(str(e), 300)}]]
        for type_, fields in found:
            emit(type_, fields)
        out += lines
    state["cardsNoted"] = still
    return out
