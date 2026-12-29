# skills/new-product-backlog/scripts/factory_decisions.py
"""The decisions: what code makes of the two runs' answers. Pure stdlib.

The questions run lists entries; the screen run gives one verdict per entry
that needs one. Code alone turns them into the row's records:

  factory.decisions    [{id, question, context?, detail?, options,
                         recommended, reversible, door, raisedAt, raisedBy,
                         deadline, suggested?, answer?}]
  factory.assumptions  [{question, answer, source, detail?, says?, notice?}]

Every text of a decision comes from the first run's entry, never from the
screen. The screen decides only which entries reach the operator, and code
holds the limits: more than core.ASK_MAX asks is too vague; a recorded door,
a door word in a decision's own texts, or either run saying irreversible
makes a decision irreversible, and nothing a run says makes one reversible;
a precedent settles a decision only in mode on, only when it is still in
force, fits and the decision is reversible. An entry either run called
irreversible is never assumed: assumed or answered from a file, a commit or
an item, it becomes an open one-way-door decision instead, outside the cap
(an entry the first run answered from such a source has no options, so it
stays an assumption).

build, sections, open_ones, brief_edit and place_after_screen are pure: no
file, no git, no clock (the time comes in as `now`), no lock.

Settling. The operator answers (answer), says "Continue" for an item with
nothing to ask (confirm), disputes an assumption (dispute) and retires a
precedent (retire). None of these takes a lock: the caller holds
core.write_lock. Each works on a deep copy, saves once, then writes its own
events; it returns the commit line for the caller to commit or note. The
tick's code step (tick_step) settles reversible decisions at their deadline
in mode on and moves on every item ready to leave decide; it takes the
write lock itself, as intake.close_finished does.

This module must not import factory.py, factory_questions.py,
factory_intake.py or factory_wireframe.py at load: the last three import it,
and factory.py imports them. _entered, Changed and PartlyDone are taken
inside the functions that need them.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import shlex
import sys
from datetime import timedelta
from pathlib import Path

import core
import factory_asks as asks
import factory_doors as doors
import factory_events as events
import factory_precedents as precedents
import factory_stages as stages
import factory_store as store
import factory_triage as triage

TOO_MANY = "too-many-questions"          # the review reason of a too-vague item
STATED = "stated by the run"            # the door of a decision only a run called irreversible
UNNAMED = "a recorded door"             # the door of an item whose recorded door has no name
WHO = {"operator": "you", "default": "the default at the deadline", "factory": "the factory"}
SOURCE_WORDS = {"file": "file", "commit": "commit", "item": "item", "precedent": "precedent"}
DAY_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


# ---- entries

def cites_precedent(entry: dict) -> bool:
    """Whether `entry` is answered by a precedent."""
    return (entry.get("kind") == "answered"
            and (entry.get("source") or {}).get("kind") == "precedent")


def needs_verdict(entry: dict) -> bool:
    """Whether the screen gives `entry` a verdict: open, assumed, or answered
    by a precedent. An entry answered by a file, a commit or an item needs
    none."""
    return entry.get("kind") in ("open", "assumption") or cites_precedent(entry)


def _option(entry: dict, key):
    for option in entry.get("options") or []:
        if option.get("key") == key:
            return option
    raise core.BacklogError(f"{entry.get('id')} has no option {key!r}")


def option_answer(option: dict) -> str:
    """An option as an answer: "<label>. <leadsTo>", cut to the limit of an
    assumption's answer."""
    return f"{option['label']}. {option['leadsTo']}"[:core.ENTRY_ANSWER_MAX]


def _source(source: dict) -> dict:
    """A run's source as stored: a file is the path as it was checked."""
    out = {"kind": source["kind"], "ref": source["ref"]}
    if out["kind"] == "file":
        out["ref"] = stages.clean_path(out["ref"])
    return out


# ---- one decision

def _flagged(entry: dict, verdict) -> bool:
    """Whether either run called this entry irreversible."""
    return entry.get("irreversible") is True or (verdict or {}).get("irreversible") is True


def item_door_record(item: dict, cfg: dict):
    """The item's door: the one recorded by triage, else today's check of the
    item (a door the item gained since triage counts too), else None. Either
    one is never taken away."""
    return triage._recorded_door(item.get("factory") or {}) or triage.item_door(item, cfg)


def _door(entry: dict, verdict: dict, recorded, door_list: list):
    """The name of what makes this decision irreversible, or None: the
    item's door record (recorded by triage, else found on the item today;
    one whose name is empty still counts), else a door word in the
    decision's own texts, else STATED when either run said irreversible."""
    if recorded is not None:
        return recorded.get("name") or UNNAMED
    # The detail is read too: plain words match fewer door words, and it
    # holds the names the question no longer says.
    texts = [entry["question"], entry.get("why") or "", entry.get("detail") or ""]
    for option in entry.get("options") or []:
        texts += [option["label"], option["leadsTo"]]
    found = doors.word_match("\n".join(texts), door_list)
    if found:
        return found["name"]
    if _flagged(entry, verdict):
        return STATED
    return None


def _decision(entry: dict, verdict: dict, recorded, door_list: list, now, hours) -> dict:
    """An open decision from the first run's entry, the recommended option
    first. Its id is given later."""
    door = _door(entry, verdict, recorded, door_list)
    rec = entry["recommended"]
    decision = {"id": None, "question": entry["question"]}
    if "why" in entry:
        decision["context"] = entry["why"]
    if "detail" in entry:
        decision["detail"] = entry["detail"]
    decision.update(
        options=sorted(copy.deepcopy(entry["options"]), key=lambda o: o["key"] != rec),
        recommended=rec, reversible=door is None, door=door, raisedAt=store.iso(now),
        raisedBy="factory",
        deadline=store.iso(now + timedelta(hours=hours)) if door is None else None)
    return decision


def _assumption(entry: dict, answer: str, source, own=True) -> dict:
    """An assumption from the first run's entry, with its `detail`, `says` and
    `notice` when it has them. `own` is whether `answer` is the entry's own
    (its answer, or its recommended option). When it is not, because the
    screen found another option already chosen, `says` and `notice` are left
    out: they describe the option the first run recommended, and would tell
    the operator something the factory will not do."""
    made = {"question": entry["question"], "answer": answer, "source": source}
    for part in ("detail", "says", "notice") if own else ("detail",):
        if part in entry:
            made[part] = entry[part]
    return made


def _verdict_for(entry: dict, by_id: dict):
    found = by_id.pop(entry["id"], None)
    if needs_verdict(entry) and found is None:
        raise core.BacklogError(f"{entry['id']} has no verdict")
    if not needs_verdict(entry) and found is not None:
        raise core.BacklogError(f"{entry['id']} needs no verdict")
    return found


def build(entries, verdicts, item, cfg, doc, now) -> dict:
    """The decisions and assumptions from the first run's `entries` and the
    screen's `verdicts` (one for each entry needs_verdict names; [] when
    none does), under `cfg` and the precedents document `doc`, at `now`.

    Returns {"decisions", "assumptions", "counts": {asked, assumed,
    answered, dropped}, "tooMany": [question] | None, "events": [[type,
    fields]]}. More than core.ASK_MAX ask verdicts make tooMany the asked
    questions and leave decisions and events empty; the counts are then what
    the item would have had. Verdicts that do not match the entries raise
    BacklogError. Changes nothing it is given.

    Where the factory settles questions itself every decision that would be
    open gets its answer here (settled_here), also when there are more than
    ASK_MAX and the item was groomed for that once already. The counts say
    what was asked, whoever answered."""
    by_id = {}
    for verdict in verdicts or []:
        if verdict.get("id") in by_id:
            raise core.BacklogError(f"{verdict.get('id')} has two verdicts")
        by_id[verdict.get("id")] = verdict
    mode = store.stage_mode(cfg, "questions")
    hours = cfg["decisions"]["deadlineHours"]
    door_list = doors.active(cfg)
    recorded = item_door_record(item, cfg)
    live = {p["id"] for p in precedents.in_force(doc)}
    made, assumptions, asked = [], [], []
    dropped = 0

    def from_precedent(entry, verdict, pid, option, fits):
        """A decision a precedent may settle. One retired or gone since the
        check stays open with nothing suggested. One the screen doubts fits
        sets no default (its recommended option may be the precedent's): it
        has no deadline and waits for the operator, still reversible."""
        decision = _decision(entry, verdict, recorded, door_list, now, hours)
        if pid in live and mode == "on" and decision["reversible"] and fits:
            decision["answer"] = {"option": option, "by": "precedent",
                                  "at": store.iso(now), "precedent": pid}
        elif pid in live:
            decision["suggested"] = {"precedent": pid, "option": option, "fits": fits}
            if not fits:
                decision["deadline"] = None
        made.append(decision)

    for entry in entries:
        verdict = _verdict_for(entry, by_id)
        if verdict is None:
            # An entry answered by a file, a commit or an item has no options,
            # so there is nothing to ask with: it stays an assumption, even
            # when the first run called it irreversible.
            assumptions.append(_assumption(entry, entry["answer"], _source(entry["source"])))
            continue
        kind = verdict.get("verdict")
        if cites_precedent(entry):
            if kind != "answered":
                raise core.BacklogError(f"{entry['id']} cites a precedent: its verdict "
                                        "must be answered")
            from_precedent(entry, verdict, entry["source"]["ref"], entry["recommended"],
                           verdict["fits"] is True)
        elif kind == "drop":
            dropped += 1
        elif kind in ("assume", "answered") and _flagged(entry, verdict) and not (
                kind == "answered" and verdict["source"]["kind"] == "precedent"):
            # A choice a run called irreversible is never assumed: it is asked,
            # as a one-way door, and it does not count toward the asks' cap.
            made.append(_decision(entry, verdict, recorded, door_list, now, hours))
        elif kind == "assume":
            assumptions.append(_assumption(
                entry, option_answer(_option(entry, entry["recommended"])), None))
        elif kind == "answered":
            source = verdict["source"]
            option = _option(entry, verdict["option"])
            if source["kind"] == "precedent":
                from_precedent(entry, verdict, source["ref"], option["key"], True)
            else:
                assumptions.append(_assumption(entry, option_answer(option), _source(source),
                                               own=option["key"] == entry["recommended"]))
        elif kind == "ask":
            asked.append(entry["question"])
            made.append(_decision(entry, verdict, recorded, door_list, now, hours))
        else:
            raise core.BacklogError(f"{entry['id']} has an unknown verdict {kind!r}")
    if by_id:
        raise core.BacklogError("verdicts for no entry: " + ", ".join(map(str, by_id)))

    for n, decision in enumerate(made, 1):
        decision["id"] = f"Q{n}"
    settled = [d for d in made if "answer" in d]
    counts = {"asked": len(made) - len(settled),
              "assumed": sum(1 for a in assumptions if a["source"] is None),
              "answered": sum(1 for a in assumptions if a["source"] is not None) + len(settled),
              "dropped": dropped}
    settles = store.factory_settles(cfg, "questions")
    if len(asked) > core.ASK_MAX and not (settles and _too_vague(item.get("factory") or {})):
        return {"decisions": [], "assumptions": assumptions, "counts": counts,
                "tooMany": asked[:core.ENTRIES_MAX], "events": []}
    events = []
    for decision in made:
        if "answer" in decision:
            answer = decision["answer"]
            events.append(["decision-settled", {"decision": decision["id"], "by": "precedent",
                                                "precedent": answer["precedent"],
                                                "option": answer["option"]}])
        else:
            events.append(["decision-raised", {
                "decision": decision["id"], "reversible": decision["reversible"],
                "door": decision["door"],
                "precedent": (decision.get("suggested") or {}).get("precedent")}])
            own = settled_here(decision, now) if settles else None
            if own:
                decision.update(answer=own, deadline=None)
                events.append(["decision-settled", {"decision": decision["id"], "by": "factory",
                                                    "option": own["option"]}])
    return {"decisions": made, "assumptions": assumptions, "counts": counts, "tooMany": None,
            "events": events}


# ---- reading the records

def open_ones(obj: dict) -> list:
    """The decisions of the factory object `obj` that have no answer. A row can
    arrive with a pull: what is not a list holds none."""
    found = obj.get("decisions")
    return ([d for d in found if isinstance(d, dict) and "answer" not in d]
            if isinstance(found, list) else [])


def answer_text(decision: dict) -> str:
    """The answer of a settled decision in words: the written answer, or the
    chosen option as "<label>. <leadsTo>"."""
    answer = decision["answer"]
    if "text" in answer:
        return answer["text"]
    for option in decision.get("options") or []:
        if option.get("key") == answer.get("option"):
            return option_answer(option)
    return str(answer.get("option"))


def who(answer: dict) -> str:
    """Who settled a decision, in words: "you", "the default at the
    deadline", "the factory" or "precedent D-NNN"."""
    if answer.get("by") == "precedent":
        return f"precedent {answer.get('precedent')}"
    return WHO.get(answer.get("by"), str(answer.get("by")))


def source_words(source) -> str:
    """An assumption's source in words: "file src/app.py", or "no source"."""
    if not isinstance(source, dict):
        return "no source"
    return f"{SOURCE_WORDS.get(source.get('kind'), source.get('kind'))} {source.get('ref')}"


def detail_of(record: dict) -> str:
    """The `detail` of a decision or an assumption: the exact technical
    meaning of its question, or "" when it has none. What is not a text, on
    a row that arrived with a pull, is none."""
    detail = record.get("detail")
    return detail if isinstance(detail, str) and detail.strip() else ""


def sections(obj: dict) -> tuple:
    """(decisions lines, assumptions lines) for the brief: one line per
    settled decision, "<question> Answer: <answer> (<who settled it>)", and
    one per assumption, "<question> Assumed: <answer> (<source>)", each with
    " Detail: <detail>" at its end when the record has one. The lines stand
    inside the factory block (brief_edit), so no hash moves with a detail."""
    def ending(record):
        return f" Detail: {detail_of(record)}" if detail_of(record) else ""

    decided = [f"{d['question']} Answer: {answer_text(d)} ({who(d['answer'])}){ending(d)}"
               for d in obj.get("decisions") or [] if isinstance(d, dict) and "answer" in d]
    assumed = [f"{a['question']} Assumed: {a['answer']} ({source_words(a.get('source'))})"
               f"{ending(a)}" for a in obj.get("assumptions") or [] if isinstance(a, dict)]
    return decided, assumed


def given(obj: dict) -> dict:
    """{"decisions", "assumptions"}: what a build and a review are given of
    the factory object `obj`: the question and the answer of each settled
    decision and of each assumption, and its `detail` when it has one. Not
    `says` or `notice`: they are written for the operator."""
    def told(record, answer):
        found = {"question": record.get("question"), "answer": answer}
        if detail_of(record):
            found["detail"] = detail_of(record)
        return found

    return {"decisions": [told(d, answer_text(d)) for d in obj.get("decisions") or []
                          if isinstance(d, dict) and "answer" in d],
            "assumptions": [told(a, a.get("answer")) for a in obj.get("assumptions") or []
                            if isinstance(a, dict)]}


def _record_day(obj: dict):
    """The day a block made for the sections is dated by: the screen's, else
    the questions run's, else the groom's."""
    questions = obj.get("questions") if isinstance(obj.get("questions"), dict) else {}
    groom = obj.get("groom") if isinstance(obj.get("groom"), dict) else {}
    for value in (questions.get("screenedAt"), questions.get("at"), groom.get("at")):
        if isinstance(value, str) and DAY_RE.fullmatch(value[:10]):
            return value[:10]
    raise core.BacklogError("there is no day to date the factory brief by")


def brief_edit(item: dict, day=None) -> dict:
    """{"description": ...} with the brief's Decisions and Assumptions
    sections as the item's records say, or {} when the description already
    says so. A block made to hold them is dated `day`, else by _record_day;
    a block already there keeps its date."""
    obj = item.get("factory") or {}
    decided, assumed = sections(obj)
    description = item.get("description") or ""
    if not decided and not assumed and description == stages.without_sections(description):
        return {}
    if day is None and not stages._brief_spans(description.split("\n")):
        day = _record_day(obj)              # only a new block needs a day
    after = stages.with_sections(description, decided, assumed, day or "")
    return {"description": after} if after != description else {}


# ---- where the item goes

def _too_vague(obj: dict) -> bool:
    value = obj.get("tooVague")
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def settled_here(decision: dict, now) -> dict | None:
    """The factory's own answer to an open decision in a project where it
    settles them (factory_store.factory_settles): the recommended option, also
    for one that is hard to undo and for one whose precedent the screen
    doubts. None when there is no such option. It is no precedent."""
    if "answer" in decision or decision.get("recommended") not in _option_keys(decision):
        return None
    return {"option": decision["recommended"], "by": "factory", "at": store.iso(now)}


def _concern(asked: list) -> str:
    text = (f"The factory would have to ask {len(asked)} questions about this item. Make it "
            "specific enough to need at most five. It would ask: "
            + " ".join(stages._one_line(q) for q in asked))
    return text[:core.CONCERN_MAX]


def place_after_screen(item: dict, built: dict, cfg: dict, now, run, verdicts=None) -> dict:
    """What next returns once the screen's verdicts are built (`built`, from
    build) for `item`, with `run` the screen run (the questions run when
    there was nothing to screen). `verdicts`, when given, are listed in the
    questions-screened event with their reasons: the only place a screen's
    reason is kept.

    Too many asks the first time: back to groom, tooVague 1, the questions
    in the concern, the four records and the drawing cleared. A second time: to decide, with
    a review card (too-many-questions) and the questions kept in
    questions.tooMany. Otherwise the records are written (questions with
    counts, without entries), tooVague and the drawing cleared; in mode on
    with nothing open the item goes on (factory_wireframe.target) with the
    brief's sections, else to decide."""
    import factory_wireframe                # here: it imports this module
    obj = item.get("factory") or {}
    listed = obj.get("questions") if isinstance(obj.get("questions"), dict) else {}
    counts = dict(built["counts"])
    record = {"at": listed.get("at"), "run": listed.get("run"), "screenedAt": store.iso(now),
              "screenRun": run}
    record.update(counts)
    fields = dict(counts, run=run)
    if built["tooMany"]:
        fields["tooMany"] = len(built["tooMany"])
    if verdicts:
        fields["verdicts"] = [{"entry": v.get("id"), "verdict": v.get("verdict"),
                               "reason": v.get("reason")} for v in verdicts]
    events = [["questions-screened", fields]] + [list(e) for e in built["events"]]
    events += factory_wireframe.dropped(obj, "asked-again")
    cleared = {"questions": None, "decisions": None, "assumptions": None, "confirmedAt": None,
               "wireframe": None}
    # Sections an earlier stay wrote go with the records they came from.
    described = item.get("description") or ""
    stripped = stages.without_sections(described)
    strip = {"edits": {"description": stripped}} if stripped != described else {}
    if built["tooMany"] and not _too_vague(obj):
        return dict({"stage": "groom",
                     "factory": dict({"tooVague": 1, "concern": _concern(built["tooMany"])},
                                     **cleared),
                     "events": events}, **strip)
    if built["tooMany"]:
        record["tooMany"] = list(built["tooMany"])
        return dict({"stage": "decide",
                     "factory": dict({"review": {"since": store.iso(now), "reasons": [TOO_MANY]}},
                                     **dict(cleared, questions=record)),
                     "events": events}, **strip)
    written = {"tooVague": None, "questions": record,
               "decisions": copy.deepcopy(built["decisions"]),
               "assumptions": copy.deepcopy(built["assumptions"]), "confirmedAt": None,
               "wireframe": None}
    if store.stage_mode(cfg, "questions") == "on" and not open_ones(written):
        after = {k: v for k, v in dict(obj, **written).items() if v is not None}
        placed = {"stage": factory_wireframe.target(after, cfg), "factory": written,
                  "events": events}
        edits = brief_edit(dict(item, factory=after), store.iso(now)[:10])
        if edits:
            placed["edits"] = edits
        return placed
    return dict({"stage": "decide", "factory": written, "events": events}, **strip)


# ---- settling: the operator, a precedent, the deadline

SETTLE_STAGES = ("decide", "build")     # where an answer may be given or changed
CLOSED = ("shipped", "discarded")
ASSUMED_PREFIX = "The factory assumed: "
SHOWN_MAX = 500                         # status lists at most this many precedents


def screened(obj: dict) -> bool:
    """Whether the item's questions were ever screened (questions.screenedAt).
    Continue needs it; an item without it is not waiting for Continue."""
    questions = obj.get("questions") if isinstance(obj.get("questions"), dict) else {}
    return bool(questions.get("screenedAt"))


def _screened_here(obj: dict) -> bool:
    """Whether the screen placed the item at decide in this stay: its
    screenedAt is not before stageSince. An item the operator put at decide
    by hand (factory stage, a send-back) has a later stageSince."""
    questions = obj.get("questions") if isinstance(obj.get("questions"), dict) else {}
    try:
        return store.parse_iso(questions.get("screenedAt")) >= store.parse_iso(
            obj.get("stageSince"))
    except (TypeError, ValueError):
        return False


def ready_to_leave(obj: dict, mode: str) -> bool:
    """Whether the factory object `obj` may leave decide for build: it is at
    decide, its questions were screened, with no review record and no open
    decision, and either the operator confirmed it in this stay
    (confirmedAt, which a stage the operator sets drops) or the mode is on
    and the screen itself placed it there. An item put at decide by hand
    waits for Continue in every mode. A drawing nobody approved holds the
    item in every mode: approving it is the operator's own act
    (factory_wireframe.approve), and it does not come through here."""
    import factory_wireframe                # here: it imports this module
    questions = obj.get("questions") if isinstance(obj.get("questions"), dict) else {}
    return (obj.get("stage") == "decide" and bool(questions.get("screenedAt"))
            and not obj.get("review") and not open_ones(obj)
            and not factory_wireframe.drawing_waits(obj)
            and (bool(obj.get("confirmedAt")) or (mode == "on" and _screened_here(obj))))


def _digest(decision: dict) -> str:
    options = [[o.get("key"), o.get("label")] for o in decision.get("options") or []
               if isinstance(o, dict)]
    parts = [decision.get("question"), options, decision.get("raisedAt")]
    if decision.get("reversible") is not True:
        # Only a one-way decision adds the flag, so the digest of a
        # reversible one (and every button already sent for it) stays.
        parts.append(False)
    elif decision.get("deadline") is None:
        # Likewise a reversible one with no deadline: one that lost it
        # (factory._staged) had a message promising a default, now replaced.
        parts.append(None)
    blob = json.dumps(parts, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:8]


def digest(decision: dict) -> str:
    """Eight hex characters naming a decision as it was asked: its question,
    its options' keys and labels, when it was raised, whether it is
    reversible and whether it has a deadline. An answer given to an older
    digest is to a question that was since replaced, and so is a decision
    that became one-way (_close_doors) or lost its deadline (factory._staged):
    its message is replaced, and an old button is refused."""
    return _digest(decision)


def _option_keys(decision: dict) -> list:
    return [o.get("key") for o in decision.get("options") or [] if isinstance(o, dict)]


def _check_via(via) -> None:
    if via not in core.ANSWER_VIA:
        raise core.BacklogError("via must be one of " + ", ".join(core.ANSWER_VIA))


def _check_flags(since, precedent=True) -> None:
    if since is not None and not isinstance(since, str):
        raise core.BacklogError("since must be a string")
    if not isinstance(precedent, bool):
        raise core.BacklogError("precedent must be true or false")


def refuse_damaged(data: dict, item_id) -> None:
    """Raise BacklogError, one plain line, when core would refuse the
    backlog. A row can arrive with a pull and core.load checks nothing, so an
    operator's action asks this last, before it works on the row: nothing
    after it meets a value of a wrong shape."""
    problems = core.validate(data)
    if problems:
        raise core.BacklogError(f"{item_id}: the backlog file is damaged, so nothing was changed: "
                                + store.one_line(problems[0], 300))


def _loaded(path, item_id, since):
    """(cfg, data, item, factory object) of an item whose decisions may be
    answered: in the factory, where the operator saw it (`since`), open, and
    at decide, or at build before its build started (factory_build.started:
    a build or rework record, or its work folder). A damaged file is refused
    (refuse_damaged)."""
    from factory_intake import Changed     # here: factory_intake imports this module
    cfg = store.load_config(path)
    data = core.load(path)
    item = core.get_item(data, item_id)
    obj = item.get("factory")
    if not (isinstance(obj, dict) and obj):
        raise core.BacklogError(f"{item_id} is not in the factory")
    if since is not None and since != obj.get("stageSince"):
        raise Changed(f"{item_id} changed since you looked (it is now at "
                      f"{asks.stage_since(obj)}); look "
                      "at it again before you answer")
    if item.get("status") in CLOSED:
        raise core.BacklogError(f"{item_id} is already {item['status']}: its decisions are no "
                                "longer asked")
    if obj.get("stage") not in SETTLE_STAGES:
        raise core.BacklogError(f"{item_id} is at {asks.stage_name(obj.get('stage'))}: "
                                "decisions are answered only while it is at decide or build")
    if obj.get("stage") == "build":
        import factory_build                # here: factory_stages loads it after this module
        if factory_build.started(item, path):
            # Decision 14: what was built was built from the earlier answer.
            raise core.BacklogError(
                f"{item_id} has started building. To change this answer, send the item back "
                "with a note once its pull request is up, or put it back with: factory "
                f"set-stage {shlex.quote(str(path))} {item_id} decide")
    refuse_damaged(data, item_id)
    return cfg, data, item, copy.deepcopy(obj)


def _find(obj: dict, item_id, decision_id) -> dict:
    for decision in obj.get("decisions") or []:
        if isinstance(decision, dict) and decision.get("id") == decision_id:
            return decision
    raise core.BacklogError(f"{item_id} has no decision {decision_id}")


def _prepared(data, item, obj, cfg, now, answered=False) -> tuple:
    """Write `obj` (the item's factory object after an operator's action)
    into a copy of `data`, without saving it: confirmedAt once nothing is
    open, the move of an item ready to leave (to build, or to a drawing
    first: factory_wireframe.target), and the brief's sections of an item
    that moves on or is at build. `answered` says an answer or an assumption
    changed: a drawing made before it no longer counts. Its approval and its
    mock page go, and the item goes to `wireframe` for a new one: at once from
    build, and at decide once nothing is open and no review waits. An item put
    at build by hand without an approval stays there. Raises BacklogError when
    core refuses the row. Returns (the copy, stage, moved: the stage it went
    to, or None); the caller saves it once."""
    from factory import _entered            # here: factory.py imports this module
    import factory_wireframe                # here: it imports this module
    data, obj = copy.deepcopy(data), copy.deepcopy(obj)
    if not open_ones(obj) and not obj.get("confirmedAt"):
        obj["confirmedAt"] = store.iso(now)
    moved = None
    if answered and factory_wireframe.drawing(obj) is not None:
        was = factory_wireframe.approved(obj) is not None
        obj["wireframe"] = factory_wireframe.redrawn(obj["wireframe"])
        if obj.get("stage") == "build":
            moved = "wireframe" if was else None
        elif not obj.get("review") and not open_ones(obj):
            moved = "wireframe"
    elif ready_to_leave(obj, store.stage_mode(cfg, "questions")):
        moved = factory_wireframe.target(obj, cfg)
    if moved:
        obj = _entered(obj, moved, {}, now)
    if moved or obj.get("stage") == "build":
        edits = brief_edit(dict(item, factory=obj), store.iso(now)[:10])
        if edits:
            core.edit_item(data, item["id"], **edits)
    core.set_factory(data, item["id"], obj)
    return data, obj["stage"], moved


def _event(path, now, type_, **fields) -> None:
    """An event of a saved action. A log that cannot be written does not undo
    the action: it is said on stderr."""
    try:
        events.append(path, type_, now=now, **fields)
    except OSError as e:
        print(f"factory: the {type_} event was not written: {e}", file=sys.stderr)


def _plan(path, precedent: bool, old) -> dict:
    """Before the save: the precedents document when a precedent is to be
    written or the old answer's retired, and the trouble reading it (the
    answer is then saved without a precedent). The new precedent's id is
    reserved later, by _reserve, once core has accepted the row."""
    retiring = None
    if isinstance(old, dict) and old.get("by") == "operator":
        retiring = old.get("precedent")
    plan = {"doc": None, "problem": None, "retiring": retiring, "pid": None,
            "wanted": precedent}
    if precedent or retiring:
        try:
            plan["doc"] = precedents.load(path)
        except core.BacklogError as e:
            plan["problem"] = e
    return plan


def _reserve(path, plan) -> None:
    """Reserve the new precedent's id in the file before the backlog names
    it, so no id is ever handed out twice. A write that fails leaves the
    answer to be saved without one (plan["problem"])."""
    if not plan["wanted"] or plan["doc"] is None:
        return
    try:
        plan["pid"] = precedents.reserve(path, plan["doc"])
    except core.BacklogError as e:
        plan["problem"] = e


def _keep(path, now, via, item_id, decision_id, plan, question, words, note) -> tuple:
    """After the save: write the precedent the answer names and retire the
    one the old answer wrote. Returns (the precedent kept or None, events,
    problems). An id the row names that was never written, or a precedent
    that is gone or already retired, is taken as unknown by every reader."""
    kept, found, problems = None, [], []
    if plan["problem"] is not None and plan["wanted"]:
        problems.append(f"no precedent was kept: {plan['problem']}")
    if plan["pid"] is not None:
        try:
            # The row already names plan["pid"], reserved in the file. If this
            # write fails the id is burned: never handed out again, and the
            # row's id stays unknown to every reader.
            entry = precedents.add(path, plan["doc"], item_id, question, words, note, now,
                                   pid=plan["pid"])
        except core.BacklogError as e:
            problems.append(f"no precedent was kept: {e}")
        else:
            kept = entry["id"]
            found.append(("precedent-added", {"precedent": kept, "item": item_id,
                                              "decision": decision_id}))
    retiring = plan["retiring"]
    if retiring and plan["doc"] is None:
        problems.append(f"precedent {retiring} was not retired: {plan['problem']}")
    elif retiring:
        try:
            entry = precedents.get(precedents.load(path), retiring)
            # Only the precedent this decision's earlier answer wrote: one the
            # id names that belongs to another item or question is left alone.
            if (entry is not None and not entry.get("retiredAt")
                    and entry.get("item") == item_id
                    and entry.get("question") == stages._one_line(question)):
                precedents.retire(path, retiring, now)
                found.append(("precedent-retired", {"precedent": retiring, "by": via,
                                                    "item": item_id, "decision": decision_id}))
        except core.BacklogError as e:
            problems.append(f"precedent {retiring} was not retired: {e}")
    return kept, found, problems


def _same_answer(old, new: dict) -> bool:
    """Whether `new` says what the answer `old` said: the same option, the
    same text and the same note, whoever gave it. Another note is another
    answer: the note can say how the choice is meant."""
    return isinstance(old, dict) and all(old.get(key) == new.get(key)
                                         for key in ("option", "text", "note"))


def _settle_by_operator(path, now, via, item_id, cfg, data, item, obj, decision, new, plan,
                        words, extra, subject=None) -> dict:
    """Save `new` as the answer of `decision` (inside `obj`), then keep the
    precedent and write the events. The shared end of answer and dispute.
    `subject` is how the summary names what was answered (the decision's
    id by default; a dispute names the assumption it was). The answer the
    decision had, given again (_same_answer), is saved as the operator's
    newest word but changes nothing about a drawing."""
    from factory_intake import PartlyDone  # here: factory_intake imports this module
    import factory_wireframe               # here: it imports this module
    changed, again = "answer" in decision, _same_answer(decision.get("answer"), new)
    decision["answer"] = new
    if plan["wanted"] and plan["doc"] is not None:
        # The trial row carries the id the precedent will take, so a row
        # within a few bytes of its size limit is refused here too.
        new["precedent"] = precedents.next_id(plan["doc"])
    # A row core refuses raises here, before the file.
    _prepared(data, item, obj, cfg, now, answered=not again)
    _reserve(path, plan)
    new.pop("precedent", None)
    if plan["pid"] is not None:
        new["precedent"] = plan["pid"]
    written, stage, moved = _prepared(data, item, obj, cfg, now, answered=not again)
    core.save(path, written)
    kept, found, problems = _keep(path, now, via, item_id, decision["id"], plan,
                                  decision["question"], words, new.get("note"))
    fields = {"item": item_id, "decision": decision["id"], "by": "operator", "via": via,
              "option": new.get("option"), "matched": new.get("matched"), "precedent": kept}
    fields.update(extra)
    if changed:
        fields["changed"] = True
    _event(path, now, "decision-settled", **fields)
    for type_, more in found:
        _event(path, now, type_, **more)
    if moved:
        _event(path, now, "stage-advanced", item=item_id, stage=obj["stage"], to=moved, by=via)
    # `obj` is the row before _prepared: an approval it holds is gone now,
    # also where the item stayed (at decide, behind a review or a question).
    if not again and (factory_wireframe.approved(obj) is not None
                      or (moved and factory_wireframe.drawing(obj) is not None)):
        _event(path, now, "wireframe-dropped", item=item_id, why="answer-changed", by=via)
    did = "answered as before" if again else "answer changed" if changed else "answered"
    summary = (f"{subject or decision['id']} {did}, "
               f"{factory_wireframe.where(stage, cfg)}")
    line = f"factory: {item_id} {summary}"
    if problems:
        raise PartlyDone(f"{item_id} {decision['id']}: the answer is saved, but "
                         + "; ".join(problems), line)
    return {"item": item_id, "decision": decision["id"], "stage": stage, "summary": summary,
            "line": line}


def answer(backlog_path, item_id, decision_id, now, via, option=None, text=None, note=None,
           precedent=True, since=None, digest=None, expect_open=False) -> dict:
    """The operator settles decision `decision_id` of `item_id`, at decide
    or build: with one of its options, or with a written answer (one line,
    at most core.WRITTEN_ANSWER_MAX). `via` is tab, cli or telegram; Telegram
    answers only a reversible decision, and only with an option. `digest`,
    when given, must be digest(decision), else the question was replaced
    and Changed is raised. An answer the decision already had is replaced;
    the precedent that answer wrote is retired. With `expect_open` (the tab's
    click on a decision it showed open) an answer it already has is never
    replaced: AlreadyAnswered (a Changed) is raised, naming who answered and
    when, and nothing is written.

    With `precedent`, the answer is kept as a precedent after the backlog is
    saved; a failure there raises PartlyDone, the answer saved. Once nothing
    is open the item is confirmed, and an item ready to leave goes to build,
    or to a drawing first, with the brief's sections; an item at build has
    them rewritten. An answer given after the item was drawn asks for a new
    drawing (_prepared), unless it is the one the decision had. Returns
    {item, decision, stage, summary, line}."""
    path = Path(backlog_path).resolve()
    _check_via(via)
    _check_flags(since, precedent)
    if (option is None) == (text is None):
        raise core.BacklogError("give exactly one of an option and a written answer")
    if text is not None:
        if via == "telegram":
            raise core.BacklogError("a written answer is given in the Decisions tab or the CLI")
        text = stages.operator_line("answer", text, core.WRITTEN_ANSWER_MAX)
    note = stages.operator_line("note", note, core.NOTE_MAX, required=False)
    if digest is not None and not isinstance(digest, str):
        raise core.BacklogError("digest must be a string")
    cfg, data, item, obj = _loaded(path, item_id, since)
    decision = _find(obj, item_id, decision_id)
    if digest is not None and digest != _digest(decision):
        from factory_intake import Changed  # here: factory_intake imports this module
        raise Changed(f"{item_id} {decision_id}: this question was replaced; look at it again "
                      "before you answer")
    if via == "telegram" and (decision.get("reversible") is not True
                              or item_door_record(item, cfg) is not None):
        # The item's door today counts, not only the flag stored at the screen.
        raise core.BacklogError("a one-way door is answered in the Decisions tab or the CLI")
    if not isinstance(expect_open, bool):
        raise core.BacklogError("expect_open must be true or false")
    if expect_open and isinstance(decision.get("answer"), dict):
        from factory_intake import AlreadyAnswered  # here: factory_intake imports this module
        raise AlreadyAnswered(already_answered_text(item_id, decision))
    keys = _option_keys(decision)
    if option is not None and option not in keys:
        raise core.BacklogError(
            f"{item_id} {decision_id} has no option {option!r}: "
            + (f"its options are {', '.join(map(store.one_line, keys))}" if keys
               else "it takes a written answer"))
    new = {"option": option} if option is not None else {"text": text}
    new.update(by="operator", via=via, at=store.iso(now))
    if note:
        new["note"] = note
    if decision.get("recommended") is not None:
        new["matched"] = option is not None and option == decision["recommended"]
    if option is not None:
        chosen = next(o for o in decision["options"] if o.get("key") == option)
        words = f"{chosen['label']}. {chosen['leadsTo']}"
    else:
        words = text
    extra = {}
    if isinstance(decision.get("suggested"), dict):
        extra["suggested"] = decision["suggested"].get("option")
    plan = _plan(path, precedent, decision.get("answer"))
    return _settle_by_operator(path, now, via, item_id, cfg, data, item, obj, decision, new,
                               plan, words, extra)


def already_answered_text(item_id, decision: dict) -> str:
    """Why an answer to `decision`, given as to an open one, was refused: who
    answered it (who, and the way in for the operator) and when."""
    old = decision["answer"]
    by = who(old)
    if old.get("by") == "operator" and old.get("via"):
        by += f" via {old['via']}"
    return (f"{item_id} {decision.get('id')} was already answered by {by} at {old.get('at')}; "
            "nothing was changed. Look at it again: Change replaces an answer")


def confirm(backlog_path, item_id, now, via, since=None) -> dict:
    """"Continue": the operator confirms an item at decide whose questions
    were screened, with no review waiting and nothing open. It is confirmed
    (confirmedAt) and goes to build, or to a drawing first, with the brief's
    sections. A drawing that waits is not confirmed here: it is approved.
    Returns {item, stage, summary, line}."""
    path = Path(backlog_path).resolve()
    _check_via(via)
    _check_flags(since)
    cfg, data, item, obj = _loaded(path, item_id, since)
    if obj.get("stage") != "decide":
        raise core.BacklogError(f"{item_id} is at {asks.stage_name(obj.get('stage'))}: Continue "
                                "is for an item waiting at decide")
    import factory_wireframe                # here: it imports this module
    if factory_wireframe.state(obj) == "waits":
        raise core.BacklogError(f"{item_id} has a drawing that waits for you: approve it or "
                                "ask for changes first")
    if not screened(obj):
        raise core.BacklogError(f"{item_id} has not been screened for questions yet: put it at "
                                f"questions to have it screened, or at build: `factory "
                                f"set-stage {shlex.quote(str(path))} {item_id} questions`")
    if obj.get("review"):
        raise core.BacklogError(f"{item_id} waits for a review first: accept, send back or "
                                "remove it")
    left = len(open_ones(obj))
    if left:
        raise core.BacklogError(f"{item_id} has {left} open decision{'s' if left > 1 else ''}: "
                                "answer them first")
    obj["confirmedAt"] = obj.get("confirmedAt") or store.iso(now)
    written, stage, moved = _prepared(data, item, obj, cfg, now)
    core.save(path, written)
    if moved:
        _event(path, now, "stage-advanced", item=item_id, stage="decide", to=moved, by=via)
    summary = f"confirmed, {factory_wireframe.where(stage, cfg)}"
    return {"item": item_id, "stage": stage, "summary": summary,
            "line": f"factory: {item_id} {summary}"}


def _next_decision_id(obj: dict, item_id) -> str:
    numbers = [int(core.DECISION_ID_RE.match(d["id"]).group(1))
               for d in obj.get("decisions") or []
               if isinstance(d, dict) and isinstance(d.get("id"), str)
               and core.DECISION_ID_RE.match(d["id"])]
    n = max(numbers, default=0) + 1
    if n > core.DECISIONS_MAX:
        raise core.BacklogError(f"{item_id} already has decisions up to Q{core.DECISIONS_MAX}: "
                                "there is no room for another decision")
    return f"Q{n}"


def dispute(backlog_path, item_id, index, text, now, via, note=None, precedent=True,
            since=None, question=None) -> dict:
    """"That is wrong": the operator disputes assumption `index` (0-based)
    of an item at decide or build. The assumption is removed and becomes a
    decision raised by the operator, with no options, settled at once by
    the operator's written `text` (so only in the tab or the CLI). It keeps the
    assumption's `detail`, not its `says` and `notice`, which say what the
    factory would have done. On an item with a door (item_door_record) it is a one-way door naming it. Precedent, events and the brief as for
    answer. `question`, when given, is the question of the assumption as the
    operator saw it: it must equal the one at `index` (both on one line), or
    Changed is raised and nothing is written. Returns {item, decision, stage,
    summary, line}."""
    path = Path(backlog_path).resolve()
    _check_via(via)
    _check_flags(since, precedent)
    if via == "telegram":
        raise core.BacklogError("a written answer is given in the Decisions tab or the CLI")
    if not (isinstance(index, int) and not isinstance(index, bool)):
        raise core.BacklogError("index must be a whole number")
    if question is not None and not isinstance(question, str):
        raise core.BacklogError("question must be a string")
    text = stages.operator_line("answer", text, core.WRITTEN_ANSWER_MAX)
    note = stages.operator_line("note", note, core.NOTE_MAX, required=False)
    cfg, data, item, obj = _loaded(path, item_id, since)
    assumptions = [a for a in obj.get("assumptions") or [] if isinstance(a, dict)]
    if question is not None:
        seen = stages._one_line(question)
        there = (stages._one_line(assumptions[index].get("question", ""))
                 if 0 <= index < len(assumptions) else None)
        if seen != there:
            from factory_intake import Changed  # here: factory_intake imports this module
            now_is = f"is now {there!r}" if there is not None else "is gone"
            raise Changed(f"{item_id}: the assumptions changed since you looked (assumption "
                          f"{index + 1} {now_is}); look at them again before you dispute one")
    if not 0 <= index < len(assumptions):
        raise core.BacklogError(f"{item_id} has no assumption {index + 1} (it has "
                                f"{len(assumptions)})")
    disputed = assumptions.pop(index)
    door = item_door_record(item, cfg)
    decision = {"id": _next_decision_id(obj, item_id), "question": disputed["question"],
                "context": (ASSUMED_PREFIX + disputed["answer"])[:core.CONTEXT_MAX],
                "options": [], "reversible": door is None, "raisedAt": store.iso(now),
                "raisedBy": "operator", "deadline": None}
    if door is not None:
        # Every decision on an item with a door is a one-way door, this one too.
        decision["door"] = door.get("name") or UNNAMED
    if "detail" in disputed:
        decision["detail"] = disputed["detail"]
    obj["assumptions"] = assumptions
    obj["decisions"] = list(obj.get("decisions") or []) + [decision]
    new = {"text": text, "by": "operator", "via": via, "at": store.iso(now)}
    if note:
        new["note"] = note
    plan = _plan(path, precedent, None)
    return _settle_by_operator(path, now, via, item_id, cfg, data, item, obj, decision, new,
                               plan, text, {"disputed": True},
                               subject=f"assumption {index + 1} is now {decision['id']},")


def retire(backlog_path, pid, now, by) -> dict:
    """The operator retires precedent `pid`: it stays in the file and is no
    longer given to runs. Returns {precedent, line}."""
    path = Path(backlog_path).resolve()
    entry = precedents.retire(path, pid, now)
    _event(path, now, "precedent-retired", precedent=pid, by=by)
    return {"precedent": entry, "line": f"factory: precedent {pid} retired"}


# ---- the tick's step, and what status reports

def _at_decide(item: dict) -> bool:
    obj = item.get("factory")
    return isinstance(obj, dict) and obj.get("stage") == "decide"


def doubted(decision: dict) -> bool:
    """Whether the screen doubts the precedent suggested for `decision` fits:
    such a decision takes no default, whatever its deadline says."""
    suggested = decision.get("suggested")
    return isinstance(suggested, dict) and suggested.get("fits") is False


def _default_due(decision: dict, now) -> bool:
    """Whether an open decision takes its recommended option at `now`: it is
    reversible, has a recommended option, no doubted precedent, and its
    deadline has passed."""
    if decision.get("reversible") is not True or "answer" in decision or doubted(decision):
        return False
    if decision.get("recommended") not in _option_keys(decision):
        return False
    deadline = decision.get("deadline")
    if not isinstance(deadline, str):
        return False
    try:
        return now >= store.parse_iso(deadline)
    except (TypeError, ValueError):
        return False


def _takes_defaults(item: dict, cfg) -> bool:
    """Whether an item at decide may take deadline defaults: no door under
    `cfg` today (item_door_record), and the screen placed it there in this
    stay (_screened_here) and not the drawing stage, which comes later: an
    item with a drawing is there for the operator to look at. An item put at
    decide by hand waits for the operator, whatever deadline an earlier stay
    left on its decisions."""
    import factory_wireframe                # here: it imports this module
    return (item_door_record(item, cfg) is None and _screened_here(item["factory"])
            and factory_wireframe.drawing(item["factory"]) is None)


def waits_text(item: dict, decision: dict, cfg: dict, now, when, stopped=False) -> dict:
    """Why the open `decision` of `item` waits, in the words of asks.WAITS:
    {"key", "text", "clock"}. `when` is its deadline as the caller shows a
    time ("" for UTC, as the tab shows one); `stopped` says the factory is
    switched off or stopped. `clock` is true for a sentence the clock alone
    can make untrue, so that a page may say it again by its own.

    The key follows the step that settles a decision at its deadline
    (_default_due, _takes_defaults), so nothing is promised that the step
    would not do. One thing it does not repeat is the door check of the
    item's text: the status asks this for every open decision on each
    refresh, and an item that gained a door is closed by the next tick
    (_close_doors). The flag's cause is the row's own record, and only when
    that is the flag the decision names. Never raises."""
    import factory_wireframe                # here: it imports this module
    obj = item.get("factory") if isinstance(item, dict) else None
    obj = obj if isinstance(obj, dict) else {}
    decision = decision if isinstance(decision, dict) else {}
    recorded = triage._recorded_door(obj)
    here = obj.get("stage") == "decide" and _screened_here(obj)
    options = decision.get("options")
    label = next((o.get("label") for o in options if isinstance(o, dict)
                  and o.get("key") == decision.get("recommended")), None) \
        if isinstance(options, list) else None

    def said(key, label="", at="", door=None, clock=False):
        return {"key": key, "text": asks.waits(key, label, at, door), "clock": clock}

    if here and store.one_line(label) and factory_wireframe.drawing(obj) is None \
            and store.factory_settles(cfg, "questions"):
        return said("settles", label)       # _apply answers it, hard to undo or not
    if decision.get("reversible") is not True or (here and recorded):
        if decision.get("reversible") is not True:
            if decision.get("door") == STATED:
                return said("door-stated")
            if recorded and decision.get("door") != (recorded["name"] or UNNAMED):
                recorded = None
        if recorded and store.one_line(recorded["matched"]):
            return said("door", door=recorded)
        return said("door-plain")
    if not here or factory_wireframe.drawing(obj) is not None:
        return said("waits")
    if doubted(decision):
        return said("doubted")
    try:
        at = store.parse_iso(decision.get("deadline"))
    except (TypeError, ValueError):
        at = None
    if at is None or not store.one_line(label):
        return said("waits")
    key = "on" if store.stage_mode(cfg, "questions") == "on" else "report"
    if now >= at:
        key += "-stopped" if stopped and key == "on" else "-passed"
    return said(key, label, when or at.strftime("%Y-%m-%d %H:%M UTC"), clock=True)


def _due(data: dict, now, cfg) -> list:
    """(item, decision) of each decision on an item at decide that would take
    its default at `now`; none on an item that does not take defaults
    (_takes_defaults)."""
    return [(item, d) for item in data["items"] if _at_decide(item)
            and _takes_defaults(item, cfg)
            for d in open_ones(item["factory"]) if _default_due(d, now)]


def overdue(data: dict, now, cfg) -> int:
    """How many open, reversible decisions on items at decide that take
    defaults (_takes_defaults) are past their deadline at `now`."""
    return len(_due(data, now, cfg))


def _close_doors(item: dict, obj: dict, cfg) -> list:
    """In `obj` (a copy of the item's factory object): when the item has a
    door under `cfg` today (a config door added since the screen, or an
    edit), every open reversible decision becomes a one-way door naming it,
    with no deadline. Code never makes one reversible again. Returns
    [(decision id, door name)] of those changed."""
    door = item_door_record(item, cfg)
    if door is None:
        return []
    name = door.get("name") or UNNAMED
    closed = []
    for decision in open_ones(obj):
        if decision.get("reversible") is True:
            decision.update(reversible=False, door=name, deadline=None)
            closed.append((decision.get("id"), name))
    return closed


SKIPPED_PREFIX = "skipped:"     # dueNoted key of an item core refused: "skipped:<item>:<since>"
SKIPPED_ERROR_MAX = 300


def _apply(data: dict, mode: str, now, cfg) -> dict:
    """In `data`: the open reversible decisions of an item with a door under
    `cfg` today become one-way (_close_doors), and no default is applied to
    it or to an item put at decide by hand (_takes_defaults); in mode on,
    every other due decision takes its recommended option, and where the
    factory settles questions itself every open one does at once, one-way or
    not, on an item the screen put there in this stay and that has no
    drawing (the switch was set after they were asked);
    then every item ready to leave goes to build, or to a drawing first
    (factory_wireframe.target), with the brief's sections.
    An item whose write core refuses (a row at its size limit, say) is left
    as it was and listed in "skipped", so one bad row cannot fail every
    tick. Returns {"defaults": [(item, decision, option)], "doors": [(item,
    decision, door)], "moved": [(id, stage)], "skipped": [(id, stageSince,
    error)], "own": [(item, decision, option)] the factory's own answers}."""
    from factory import _entered            # here: factory.py imports this module
    import factory_wireframe                # here: it imports this module
    defaults, doored, moved, skipped, owned = [], [], [], [], []
    settles = store.factory_settles(cfg, "questions")
    for n in range(len(data["items"])):
        item = data["items"][n]
        if not _at_decide(item):
            continue
        obj = copy.deepcopy(item["factory"])
        mine, own, leaves = [], [], None
        closed = [(item["id"], qid, name) for qid, name in _close_doors(item, obj, cfg)]
        if settles and _screened_here(obj) and factory_wireframe.drawing(obj) is None:
            for decision in open_ones(obj):
                answer = settled_here(decision, now)
                if answer:
                    decision.update(answer=answer, deadline=None)
                    own.append((item["id"], decision["id"], answer["option"]))
        elif mode == "on" and _takes_defaults(item, cfg):
            for decision in open_ones(obj):
                if _default_due(decision, now):
                    decision["answer"] = {"option": decision["recommended"], "by": "default",
                                          "at": store.iso(now)}
                    mine.append((item["id"], decision["id"], decision["recommended"]))
        try:
            if ready_to_leave(obj, mode):
                leaves = factory_wireframe.target(obj, cfg)
                obj = _entered(obj, leaves, {}, now)
                edits = brief_edit(dict(item, factory=obj), store.iso(now)[:10])
                if edits:
                    core.edit_item(data, item["id"], **edits)
            if mine or own or closed or leaves:
                core.set_factory(data, item["id"], obj)
        except core.BacklogError as e:
            data["items"][n] = item         # core replaces the row; put the old one back
            error = stages._one_line(str(e))[:SKIPPED_ERROR_MAX]
            skipped.append((item["id"], item["factory"].get("stageSince"), error))
            continue
        defaults += mine
        owned += own
        doored += closed
        if leaves:
            moved.append((item["id"], leaves))
    return {"defaults": defaults, "doors": doored, "moved": moved, "skipped": skipped,
            "own": owned}


def tick_step(backlog_path, cfg, state, now) -> dict:
    """The tick's code step, after the closing of finished items and never
    while the factory is switched off or stopped.

    In modes on and report, an item that has a door today (one added to the
    config since the screen, or an edit) has its open reversible decisions
    made one-way, with one decision-door event each, and takes no default.
    Mode on: every other open, reversible decision past its deadline takes
    its recommended option; then every item ready to leave goes to build,
    or to a drawing first. Mode report: nothing is applied; a decision-due event the first time each
    passed deadline is seen, and a confirmed item with nothing open goes to
    build, or to a drawing first. Mode off: nothing. An item core refuses to write is skipped, with
    one decision-skipped event, and the others go ahead.

    state["dueNoted"] (changed in place, only once the save succeeded or
    nothing needed saving, so a failed tick loses no event) holds
    "<item>:<Qn>:<digest>" of each passed deadline logged and
    "skipped:<item>:<stageSince>" of each item skipped, pruned to what is
    still so.

    Takes and releases core.write_lock for its one save; with no item at
    decide, or nothing to change, no lock. Returns {"events": [[type,
    fields]], "line": str or None} for the caller to write and commit."""
    path = Path(backlog_path).resolve()
    mode = store.stage_mode(cfg, "questions")
    found = []
    if mode == "off":
        return {"events": found, "line": None}
    data = core.load(path)
    if not any(_at_decide(item) for item in data["items"]):
        state["dueNoted"] = []
        return {"events": found, "line": None}
    noted = set(state.get("dueNoted") or [])
    keys = []
    if mode == "report":
        for item, decision in _due(data, now, cfg):
            key = f"{item['id']}:{decision['id']}:{_digest(decision)}"
            keys.append(key)
            if key not in noted:
                found.append(["decision-due", {"item": item["id"], "decision": decision["id"],
                                               "option": decision["recommended"],
                                               "deadline": decision["deadline"]}])
    done = _apply(copy.deepcopy(data), mode, now, cfg)
    if done["defaults"] or done["doors"] or done["moved"] or done["own"]:
        with core.write_lock(path):
            data = core.load(path)
            done = _apply(data, mode, now, cfg)
            if done["defaults"] or done["doors"] or done["moved"] or done["own"]:
                core.save(path, data)
    for item_id, decision_id, door in done["doors"]:
        found.append(["decision-door", {"item": item_id, "decision": decision_id,
                                        "door": door}])
    for item_id, decision_id, option in done["defaults"]:
        found.append(["decision-settled", {"item": item_id, "decision": decision_id,
                                           "by": "default", "option": option}])
    for item_id, decision_id, option in done["own"]:
        found.append(["decision-settled", {"item": item_id, "decision": decision_id,
                                           "by": "factory", "option": option}])
    for item_id, to in done["moved"]:
        found.append(["stage-advanced", {"item": item_id, "stage": "decide", "to": to}])
    for item_id, since, error in done["skipped"]:
        key = f"{SKIPPED_PREFIX}{item_id}:{since}"
        keys.append(key)
        if key not in noted:
            found.append(["decision-skipped", {"item": item_id, "error": error}])
    state["dueNoted"] = keys
    parts = []
    by_item = {}
    for item_id, decision_id, door in done["doors"]:
        by_item.setdefault((item_id, door), []).append(decision_id)
    parts += [f"{item_id} {', '.join(ids)} one-way ({door})"
              for (item_id, door), ids in by_item.items()]
    if done["defaults"]:
        parts.append(f"{len(done['defaults'])} decision(s) settled at their deadline")
    if done["own"]:
        parts.append(f"{len(done['own'])} decision(s) settled by the factory")
    parts += [f"{item_id} decide -> {asks.stage_name(to)}" for item_id, to in done["moved"]]
    return {"events": found, "line": "factory: " + "; ".join(parts) if parts else None}


def shares(found) -> dict:
    """The two shares of the operator's first answers, from decision-settled
    events by the operator that changed no earlier answer: answers that took
    the recommended option (counted when the event says whether it matched),
    and precedent suggestions taken (counted when one was suggested)."""
    out = {"recommended": {"agreed": 0, "total": 0}, "precedent": {"agreed": 0, "total": 0}}
    for event in found:
        if not (isinstance(event, dict) and event.get("type") == "decision-settled"
                and event.get("by") == "operator" and not event.get("changed")):
            continue
        if isinstance(event.get("matched"), bool):
            out["recommended"]["total"] += 1
            out["recommended"]["agreed"] += event["matched"] is True
        if event.get("suggested") is not None:
            out["precedent"]["total"] += 1
            out["precedent"]["agreed"] += event.get("option") == event["suggested"]
    return out


def shown_precedents(backlog_path) -> tuple:
    """(every precedent, newest first, at most SHOWN_MAX; the error text or
    None) for status."""
    try:
        doc = precedents.load(backlog_path)
    except core.BacklogError as e:
        return [], str(e)
    listed = sorted(doc["precedents"], key=lambda p: int(p["id"][2:]), reverse=True)
    return listed[:SHOWN_MAX], None
