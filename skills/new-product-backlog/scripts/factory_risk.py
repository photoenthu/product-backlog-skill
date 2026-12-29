# skills/new-product-backlog/scripts/factory_risk.py
"""How dangerous a finished change is, for a project that merges by risk
(merge.upTo at a level of core.RISK_LEVELS; with "kinds" nothing here is
asked).

The review rates the change: it has read it in a fresh context, on another
model than the builder's. Code can only raise that rating to high (`raised`,
one key of RAISES for each reason), and never lowers it. `rated` is the two
together, and factory_merge.gates compares it with the project's limit.

Pure: it runs no git, opens no file, takes no lock and raises on a row of no
shape, because a row can arrive with a pull and the tab asks on every refresh.
It imports core and factory_store only, so every other factory module may
import it."""
from __future__ import annotations

import core
import factory_store as store

FIELD = "risk"          # the field of a review's result, and of its record
RAISES = ("not-rated", "files", "flag", "unseen", "not-plain", "drawing", "pushed")
"""Why code calls a change high, in the order the operator is told:
not-rated  the review gave no usable rating;
files      the finished change touches a file on the project's list of flags,
           or the build edited an instruction file it may not edit now;
flag       the item carries a flag, or a decision on it was hard to undo, and
           the review did not say that it does not apply (`cleared`);
unseen     the review was not shown the whole change;
not-plain  an added instruction line is not a plain fact;
drawing    the change differs from the approved drawing, or makes a new
           screen nobody approved;
pushed     the build tried to push."""
CUT = "..."
FLAGS_MAX = 8           # flags of one item handed to the review
UNCHECKED = "the item was never checked for anything hard to undo"

SCHEMA = {"type": "object", "properties": {
    "level": {"type": "string"}, "why": {"type": "string"}, "cleared": {"type": "boolean"}}}
"""The field in the review's --json-schema. No limit, no list of values and
nothing required: the CLI enforces what it is given, and a paid review must
not be lost over its rating (see factory_review.REVIEW_SCHEMA). The prompt
says the rules, and `kept` holds them."""


def _rec(obj, key) -> dict:
    found = obj.get(key) if isinstance(obj, dict) else None
    return found if isinstance(found, dict) else {}


def asked(cfg) -> bool:
    """Whether this project's reviews rate their change."""
    return store.merge_level(cfg) != "kinds"


def schema(base: dict, cfg) -> dict:
    """A review's result schema with the field, or `base` itself, the same
    object, for a project that does not merge by risk."""
    if not asked(cfg):
        return base
    return dict(base, properties=dict(base["properties"], **{FIELD: SCHEMA}))


def kept(value):
    """What is stored of a review's rating: {"level", "why"} and `cleared`
    when it is true, or None when there is no usable one. The why is made one
    line, and cut at the end of a word when it is too long: the level is what
    counts, and a long sentence must not make a change high. Never raises."""
    if not isinstance(value, dict):
        return None
    level = value.get("level")
    if not (isinstance(level, str) and level in core.RISK_LEVELS):
        return None
    why = store.one_line(value.get("why"), 20 * core.RISK_WHY_MAX)
    if len(why) > core.RISK_WHY_MAX:
        why = why[:core.RISK_WHY_MAX - len(CUT)].rsplit(" ", 1)[0].rstrip() + CUT
    if not (core.is_plain_line(why, core.RISK_WHY_MAX) and any(c.isalnum() for c in why)):
        return None
    found = {"level": level, "why": why}
    if value.get("cleared") is True:
        found["cleared"] = True
    return found


def undrawn(obj) -> bool:
    """Whether a factory object's review found a new or rearranged screen
    whose drawing the operator has not approved: the record says so
    (reviewed.undrawn), or it says `screens` is `new` and the row has no
    approved drawing (as factory_wireframe.approved reads one; a test keeps
    the two equal). Read from the row, because one that arrives with a pull
    can lack the record's own word: whatever decides a merge, or says why,
    asks this (as factory_asks.undrawn). Never raises."""
    reviewed = _rec(obj, "reviewed")
    return reviewed.get("undrawn") is True or (
        reviewed.get("screens") == "new"
        and not isinstance(_rec(obj, "wireframe").get("approved"), dict))


def flags(item) -> list:
    """What the item was flagged for before its build, each {"what", "why"}:
    the flag on its triage record (or that it has none, when nobody ever
    checked), then each decision that was hard to undo, by its question. What
    a review may clear, unlike a file of the finished change. Never raises."""
    obj = item.get("factory") if isinstance(item, dict) else None
    triage = _rec(obj, "triage")
    found = []
    if "door" not in triage:
        found.append({"what": "flag", "why": UNCHECKED})
    elif triage["door"]:
        door = triage["door"] if isinstance(triage["door"], dict) else {}
        said = ": ".join(text for text in (store.one_line(door.get("name"), 100),
                                           store.one_line(door.get("matched"), 300)) if text)
        found.append({"what": "flag", "why": said or "a flag with no name"})
    decisions = obj.get("decisions") if isinstance(obj, dict) else None
    for decision in decisions if isinstance(decisions, list) else []:
        if isinstance(decision, dict) and decision.get("reversible") is not True:
            found.append({"what": "decision", "why": store.one_line(
                decision.get("question"), core.QUESTION_MAX) or "a question with no text"})
    return found


def raised(item, cfg) -> list:
    """The keys of RAISES that make this change high whatever the review said,
    in their order. A value of a wrong shape counts against the change. Never
    raises."""
    obj = item.get("factory") if isinstance(item, dict) else None
    built, reviewed = _rec(obj, "build"), _rec(obj, "reviewed")
    said, unseen = kept(reviewed.get(FIELD)), bool(reviewed.get("withheld"))
    cleared = said is not None and said.get("cleared") is True and not unseen
    true = {
        "not-rated": said is None,
        "files": "door" not in built or bool(built["door"]) or (
            bool(built.get("instructions")) and store.instruction_mode(cfg) != "edit"),
        "flag": bool(flags(item)) and not cleared,
        "unseen": unseen,
        "not-plain": bool(reviewed.get("notPlain")),
        "drawing": bool(reviewed.get("offDrawing")) or undrawn(obj),
        "pushed": built.get("triedToPush") is not False,
    }
    return [key for key in RAISES if true[key]]


def rated(item, cfg) -> dict:
    """{"level", "said", "why", "raised"}: the change's level, the one the
    review gave and its sentence (each None without a usable rating), and why
    code raised it. Never raises."""
    obj = item.get("factory") if isinstance(item, dict) else None
    said = kept(_rec(obj, "reviewed").get(FIELD))
    reasons = raised(item, cfg)
    return {"level": "high" if reasons or said is None else said["level"],
            "said": said["level"] if said else None, "why": said["why"] if said else None,
            "raised": reasons}


def over(item, cfg) -> bool:
    """Whether the change's level is above the one this project merges up to
    by itself. False for a project that does not merge by risk: then the
    rules by kind and size decide."""
    limit = store.merge_level(cfg)
    if limit == "kinds":
        return False
    return core.RISK_LEVELS.index(rated(item, cfg)["level"]) > core.RISK_LEVELS.index(limit)


def chose_to_merge(item) -> bool:
    """Whether the operator said of this item that they merge it: its triage
    record is confirmed by them, at the route operator-merges, and `chosen`
    does not say that they only took what was proposed. A confirmed record
    from before that key counts as chosen, which is the careful side."""
    obj = item.get("factory") if isinstance(item, dict) else None
    triage = _rec(obj, "triage")
    by = triage.get("confirmedBy")
    return (triage.get("route") == "operator-merges" and isinstance(by, str) and bool(by)
            and by != "factory" and triage.get("chosen") is not False)
