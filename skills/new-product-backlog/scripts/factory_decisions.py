# skills/new-product-backlog/scripts/factory_decisions.py
"""The decisions: what code makes of the two runs' answers. Pure stdlib.

The questions run lists entries; the screen run gives one verdict per entry
that needs one. Code alone turns them into the row's records:

  factory.decisions    [{id, question, context?, options, recommended,
                         reversible, door, raisedAt, raisedBy, deadline,
                         suggested?, answer?}]
  factory.assumptions  [{question, answer, source}]

Every text of a decision comes from the first run's entry, never from the
screen. The screen decides only which entries reach the operator, and code
holds the limits: more than core.ASK_MAX asks is too vague; a recorded door,
a door word in a decision's own texts, or either run saying irreversible
makes a decision irreversible, and nothing a run says makes one reversible;
a precedent settles a decision only in mode on, only when it is still in
force, fits and the decision is reversible.

build, sections, open_ones, brief_edit and place_after_screen are pure: no
file, no git, no clock (the time comes in as `now`), no lock. This module
must not import factory.py or factory_questions.py: factory_questions
imports it.
"""
from __future__ import annotations

import copy
import re
from datetime import timedelta

import core
import factory_doors as doors
import factory_precedents as precedents
import factory_stages as stages
import factory_store as store
import factory_triage as triage

TOO_MANY = "too-many-questions"          # the review reason of a too-vague item
STATED = "stated by the run"            # the door of a decision only a run called irreversible
WHO = {"operator": "you", "default": "the default at the deadline"}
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

def _door(entry: dict, verdict: dict, recorded, door_list: list):
    """The name of what makes this decision irreversible, or None: the
    item's door (recorded by triage, else found on the item today), else a
    door word in the decision's own texts, else STATED when either run said
    irreversible."""
    if recorded:
        return recorded
    texts = [entry["question"], entry.get("why") or ""]
    for option in entry.get("options") or []:
        texts += [option["label"], option["leadsTo"]]
    found = doors.word_match("\n".join(texts), door_list)
    if found:
        return found["name"]
    if entry.get("irreversible") is True or verdict.get("irreversible") is True:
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
    decision.update(
        options=sorted(copy.deepcopy(entry["options"]), key=lambda o: o["key"] != rec),
        recommended=rec, reversible=door is None, door=door, raisedAt=store.iso(now),
        raisedBy="factory",
        deadline=store.iso(now + timedelta(hours=hours)) if door is None else None)
    return decision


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
    BacklogError. Changes nothing it is given."""
    by_id = {}
    for verdict in verdicts or []:
        if verdict.get("id") in by_id:
            raise core.BacklogError(f"{verdict.get('id')} has two verdicts")
        by_id[verdict.get("id")] = verdict
    mode = store.stage_mode(cfg, "questions")
    hours = cfg["decisions"]["deadlineHours"]
    door_list = doors.active(cfg)
    # The door recorded by triage, else today's check of the item: a door the
    # item gained since triage counts too. Either one is never taken away.
    door = triage._recorded_door(item.get("factory") or {}) or triage.item_door(item, cfg)
    recorded = (door or {}).get("name")
    live = {p["id"] for p in precedents.in_force(doc)}
    made, assumptions, asks = [], [], []
    dropped = 0

    def from_precedent(entry, verdict, pid, option, fits):
        """A decision a precedent may settle. One retired or gone since the
        check stays open with nothing suggested."""
        decision = _decision(entry, verdict, recorded, door_list, now, hours)
        if pid in live and mode == "on" and decision["reversible"] and fits:
            decision["answer"] = {"option": option, "by": "precedent",
                                  "at": store.iso(now), "precedent": pid}
        elif pid in live:
            decision["suggested"] = {"precedent": pid, "option": option, "fits": fits}
        made.append(decision)

    for entry in entries:
        verdict = _verdict_for(entry, by_id)
        if verdict is None:
            assumptions.append({"question": entry["question"], "answer": entry["answer"],
                                "source": _source(entry["source"])})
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
        elif kind == "assume":
            assumptions.append({"question": entry["question"],
                                "answer": option_answer(_option(entry, entry["recommended"])),
                                "source": None})
        elif kind == "answered":
            source = verdict["source"]
            option = _option(entry, verdict["option"])
            if source["kind"] == "precedent":
                from_precedent(entry, verdict, source["ref"], option["key"], True)
            else:
                assumptions.append({"question": entry["question"],
                                    "answer": option_answer(option),
                                    "source": _source(source)})
        elif kind == "ask":
            asks.append(entry["question"])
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
    if len(asks) > core.ASK_MAX:
        return {"decisions": [], "assumptions": assumptions, "counts": counts,
                "tooMany": asks[:core.ENTRIES_MAX], "events": []}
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
    return {"decisions": made, "assumptions": assumptions, "counts": counts, "tooMany": None,
            "events": events}


# ---- reading the records

def open_ones(obj: dict) -> list:
    """The decisions of the factory object `obj` that have no answer."""
    return [d for d in obj.get("decisions") or [] if isinstance(d, dict) and "answer" not in d]


def _answer_text(decision: dict) -> str:
    answer = decision["answer"]
    if "text" in answer:
        return answer["text"]
    for option in decision.get("options") or []:
        if option.get("key") == answer.get("option"):
            return option_answer(option)
    return str(answer.get("option"))


def _who(answer: dict) -> str:
    if answer.get("by") == "precedent":
        return f"precedent {answer.get('precedent')}"
    return WHO.get(answer.get("by"), str(answer.get("by")))


def _source_words(source) -> str:
    if not isinstance(source, dict):
        return "no source"
    return f"{SOURCE_WORDS.get(source.get('kind'), source.get('kind'))} {source.get('ref')}"


def sections(obj: dict) -> tuple:
    """(decisions lines, assumptions lines) for the brief: one line per
    settled decision, "<question> Answer: <answer> (<who settled it>)", and
    one per assumption, "<question> Assumed: <answer> (<source>)"."""
    decided = [f"{d['question']} Answer: {_answer_text(d)} ({_who(d['answer'])})"
               for d in obj.get("decisions") or [] if isinstance(d, dict) and "answer" in d]
    assumed = [f"{a['question']} Assumed: {a['answer']} ({_source_words(a.get('source'))})"
               for a in obj.get("assumptions") or [] if isinstance(a, dict)]
    return decided, assumed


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
    in the concern, the four records cleared. A second time: to decide, with
    a review card (too-many-questions) and the questions kept in
    questions.tooMany. Otherwise the records are written (questions with
    counts, without entries) and tooVague cleared; in mode on with nothing
    open the item goes to build with the brief's sections, else to decide."""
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
    cleared = {"questions": None, "decisions": None, "assumptions": None, "confirmedAt": None}
    if built["tooMany"] and not _too_vague(obj):
        return {"stage": "groom",
                "factory": dict({"tooVague": 1, "concern": _concern(built["tooMany"])},
                                **cleared),
                "events": events}
    if built["tooMany"]:
        record["tooMany"] = list(built["tooMany"])
        return {"stage": "decide",
                "factory": dict({"review": {"since": store.iso(now), "reasons": [TOO_MANY]}},
                                **dict(cleared, questions=record)),
                "events": events}
    written = {"tooVague": None, "questions": record,
               "decisions": copy.deepcopy(built["decisions"]),
               "assumptions": copy.deepcopy(built["assumptions"]), "confirmedAt": None}
    if store.stage_mode(cfg, "questions") == "on" and not open_ones(written):
        placed = {"stage": "build", "factory": written, "events": events}
        edits = brief_edit(dict(item, factory=dict(obj, **written)), store.iso(now)[:10])
        if edits:
            placed["edits"] = edits
        return placed
    return {"stage": "decide", "factory": written, "events": events}
