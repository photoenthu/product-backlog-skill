# skills/new-product-backlog/scripts/factory_asks.py
"""The words of the factory's asks: what the operator is told about a pull
request and about the questions of an item, and in which order.

A concern is one fact about a pull request its reader may need. `concerns`
finds the ones a row shows before the review (they are handed to it),
`outcomes` the ones the review itself raised, `late` the ones that came
after it. `ready` says any of them in a ready-made sentence: for a concern
the review wrote nothing about, for one that came later, and for every row
reviewed before 0.20.0.

The voice (docs/superpowers/specs/2026-12-25-factory-asks-design.md, "The
voice") binds every sentence here: everyday words, none of FACTORY_WORDS, a
file name only where the reader must open that file.

`waits`, `decision_card` and `decision_lines` do the same for what an item
is asked before it is built: the open questions, and what is assumed.

Nothing here decides anything. Who merges is factory_merge's, from the same
records; this module only says it. It runs no git, opens no file and takes
no lock, because the tab asks for every pull request on each refresh and
the review's `next` runs inside the backlog's write lock. A row can arrive
with a pull, so no function here raises on a row of any shape: what has the
wrong shape is left out. It imports core, factory_store, and factory_noticed,
factory_risk and factory_steps (which import the first two) only, so every
other factory module may import it."""
from __future__ import annotations

import re
import shlex

import core
import factory_noticed
import factory_risk
import factory_steps
import factory_store as store

# ----------------------------------------------------------- the concerns ----

GIVEN = ("door", "tests-changed", "size", "tried-to-push", "withheld", "instructions",
         "unreviewed-end", "replayed")
"""Known when the review runs, and handed to it."""
OUTCOMES = ("escalated", "not-plain", "unfinished", "undrawn", "off-drawing", "screen-changed")
"""The review's own, which it knows without being told."""
NOT_A_LOOK = ("screen-changed",)
"""The outcome a review may leave as good to know: a small change of a screen
that was there. Every other one is always read before the change goes in."""
LATE = ("verify", "review", "tip-moved", "branch-exists", "repo-changed", "base-moved",
        "checks-failed", "checks-missing", "checks-unknown", "checks-timeout", "taken-over",
        "refused")
"""Reasons of the pull-request record that no review was told about, in the
order of core.PR_REASONS."""
SETTINGS = ("mode", "route", "class")
"""Reasons that are the project's settings: never a point (STANDING)."""
CODE_SAYS = ("withheld", "tried-to-push")
"""The concerns whose point is always the ready-made one: `kept` keeps no
point of a review's about them. They are about the reviewer's own blindness
and the build's own conduct. A build chooses how large its diff is, so it
can bring `withheld` about and then speak to the reviewer in the part that
is shown: the reviewer is the last to be trusted on either."""
FACTORY_WORDS = ("one-way door", "door", "route", "hands-off", "gate", "hold", "triage", "groom",
                 "screened", "screen run", "stage", "class ")
"""What no ready-made sentence may say. The operator knows the product, not
the factory. `screen` alone is let through: it is the product's word for what a
user looks at, and a drawing is about nothing else."""

TESTS_SHOWN = 5                 # changed tests named, then how many more
CHECKS_SHOWN = 3                # failed checks named (factory_merge.FAILED_SHOWN)
CHECK_SHOWN = 50                # characters of one name (factory_merge.FAILED_NAME_SHOWN)
CUT = "..."
COUNT_MAX = 999_999             # a larger count is written "many"
ORIGIN_SHOWN = 20               # characters of the item a carried flag came from


def _obj(item) -> dict:
    found = item.get("factory") if isinstance(item, dict) else None
    return found if isinstance(found, dict) else {}


def _rec(obj, key) -> dict:
    found = obj.get(key) if isinstance(obj, dict) else None
    return found if isinstance(found, dict) else {}


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _dicts(value) -> list:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _lines(value, most) -> list:
    """The texts of the list `value`, each as one line of at most `most`
    characters; what is not text, or empty, is left out."""
    found = [store.one_line(v, most) for v in value] if isinstance(value, list) else []
    return [v for v in found if v]


def _files(entries) -> list:
    """The distinct `file` names of a list of records, in their order."""
    return list(dict.fromkeys(_lines([e.get("file") for e in _dicts(entries)], core.PATH_MAX)))


def _edits(built) -> list:
    """The instruction files a build record says it edited, as
    factory_merge.instruction_notes reads them."""
    return [{"file": store.one_line(e["file"], core.PATH_MAX), "added": e["added"],
             "deleted": e["deleted"]}
            for e in _dicts(built.get("instructions"))
            if store.one_line(e.get("file"), core.PATH_MAX)
            and _whole(e.get("added")) and _whole(e.get("deleted"))
            ][:core.INSTRUCTION_FILES_MAX]


def _limits(cfg) -> tuple:
    """(maxFiles, maxLines) of the config, each the default's where the
    config holds no whole number."""
    merge = _rec(cfg, "merge")
    usual = store.DEFAULT_CONFIG["merge"]
    return tuple(merge[key] if _whole(merge.get(key)) else usual[key]
                 for key in ("maxFiles", "maxLines"))


def _door(built, triage, cfg):
    """The facts of the `door` concern, or None. The build's own record (the
    finished diff matched) is read before the triage's (a word or a likely
    file matched). An instruction edit made while builds were allowed to,
    after the setting went back, comes before the triage's too: that change
    must be looked at, and the setting is why. With the triage's record
    `edited` names the instruction files the build did edit, so that the
    sentence does not read as if it had edited none that the flag watches."""
    record = built.get("door")
    if isinstance(record, dict):
        found = {"inChange": True}
    elif built.get("instructions") and store.instruction_mode(cfg) != "edit":
        return {"name": "", "why": ", ".join(e["file"] for e in _edits(built)),
                "inChange": False, "instructionEdit": True, "edited": []}
    else:
        record = triage.get("door")
        if not isinstance(record, dict):
            return None
        found = {"inChange": False}
    return {"name": store.one_line(record.get("name"), store.DOOR_TEXT_MAX),
            "why": store.one_line(record.get("matched"), core.PATH_MAX + 100),
            **found, "instructionEdit": False,
            "edited": [] if found["inChange"] else
            _files(built.get("instructions"))[:core.INSTRUCTION_FILES_MAX]}


def _size(built, cfg):
    """The facts of the `size` concern, or None: in force exactly when
    factory_merge.gates says `size`. That function cannot be asked from
    here, so its condition is written again; a test keeps the two equal. A
    project that merges by risk has no limit of size."""
    if factory_risk.asked(cfg):
        return None
    files, lines, binary = built.get("files"), built.get("lines"), built.get("binary")
    max_files, max_lines = _limits(cfg)
    if (_whole(lines) and _whole(files) and _whole(binary) and binary == 0
            and lines <= max_lines and files <= max_files):
        return None
    return {"files": files if _whole(files) else None, "lines": lines if _whole(lines) else None,
            "binary": binary if _whole(binary) else None,
            "maxFiles": max_files, "maxLines": max_lines}


def _withheld(value) -> list:
    """What a review was not shown, as short texts: the `withheld` concern is
    in force exactly when there is one."""
    return _lines(value, core.WITHHELD_TEXT_MAX)[:core.WITHHELD_MAX]


def concerns(item, cfg, withheld=None) -> list:
    """[{"key", "facts"}] for each concern of GIVEN true of the row now, in
    GIVEN's order. `withheld` is what the review's prepare found it cannot
    show, which the row does not hold yet; without it the row's own
    reviewed.withheld is read. Pure; never raises."""
    obj = _obj(item)
    built, triage, reviewed = _rec(obj, "build"), _rec(obj, "triage"), _rec(obj, "reviewed")
    found = {"door": _door(built, triage, cfg), "size": _size(built, cfg)}
    tests = _lines(built.get("testsChanged"), core.PATH_MAX)
    if tests:
        ran = _rec(obj, "verify").get("baseTests")
        found["tests-changed"] = {
            "files": tests[:TESTS_SHOWN], "more": max(0, len(tests) - TESTS_SHOWN),
            "count": len(tests), "baseTests": ran if ran in core.BASE_TESTS else None}
    if built.get("triedToPush") is not False:
        found["tried-to-push"] = {}
    what = _withheld(reviewed.get("withheld") if withheld is None else withheld)
    if what:
        found["withheld"] = {"what": what}
    if found["door"] is not None:
        found["door"]["withheld"] = bool(what)
    edits = _edits(built)
    if edits and store.instruction_mode(cfg) == "edit":
        found["instructions"] = {"files": edits}
    if built.get("method") == "full" and built.get("reviewedLast") is False:
        found["unreviewed-end"] = {"withheld": bool(what)}
    if built.get("replayed") is True:
        found["replayed"] = {}
    return [{"key": key, "facts": found[key]} for key in GIVEN if found.get(key) is not None]


undrawn = factory_risk.undrawn
"""Whether the row holds a new screen nobody approved a drawing of."""


def outcomes(obj) -> list:
    """The keys of OUTCOMES true of a factory object's reviewed record, in
    their order. `undrawn` is read from the whole row, and `screen-changed`
    is never beside it: a screen nobody approved is not a small change.
    Never raises."""
    reviewed = _rec(obj, "reviewed")
    true = {"escalated": reviewed.get("verdict") == "escalate",
            "not-plain": isinstance(reviewed.get("notPlain"), list) and reviewed["notPlain"],
            "unfinished": isinstance(reviewed.get("unfinished"), list) and reviewed["unfinished"],
            "undrawn": undrawn(obj),
            "off-drawing": isinstance(reviewed.get("offDrawing"), list) and reviewed["offDrawing"],
            "screen-changed": reviewed.get("screens") == "small" and not undrawn(obj)}
    return [key for key in OUTCOMES if true[key]]


def late(pr) -> list:
    """The reasons of a pull-request record's `why` that are in LATE, in
    LATE's order. Never raises."""
    why = pr.get("why") if isinstance(pr, dict) else None
    return [key for key in LATE if key in why] if isinstance(why, list) else []


def always_look(key, facts) -> bool:
    """Whether a concern stands under "Before you merge" whatever the review
    said of it: where being wrong is costly, code decides the weight."""
    facts = facts if isinstance(facts, dict) else {}
    if key == "door":
        # A review that was not shown the whole change cannot clear a flag.
        return bool(facts.get("inChange") or facts.get("instructionEdit")
                    or facts.get("withheld") is True)
    if key == "tests-changed":
        return facts.get("baseTests") != "pass"
    if key == "unreviewed-end":
        return facts.get("withheld") is True    # then the review did not read it all either
    return (key in LATE or (key in OUTCOMES and key not in NOT_A_LOOK)
            or key in ("withheld", "tried-to-push"))


def facts_for(key, item, cfg) -> dict:
    """The facts of a key of OUTCOMES or LATE, or of `unreviewed-end`, read from
    the row, as `ready` wants them: {} for a key whose sentence needs
    none. Never raises. (`cfg` is not read today: the signature is the one
    of `concerns`.)"""
    obj = _obj(item)
    built, reviewed = _rec(obj, "build"), _rec(obj, "reviewed")
    if key == "checks-failed":
        # Each name as factory_merge.failed_words cleans it: it is GitHub's text.
        names = []
        failed = _rec(_rec(obj, "pr"), "seen").get("failed")
        for name in _lines(failed, core.CHECK_NAME_MAX):
            name = name.replace(";", ",")
            if len(name) > CHECK_SHOWN:
                name = name[:CHECK_SHOWN - len(CUT)].rstrip() + CUT
            names.append(name)
        verified, head = _rec(obj, "verify"), built.get("head")
        return {"names": names[:CHECKS_SHOWN], "more": max(0, len(names) - CHECKS_SHOWN),
                "verified": (verified.get("passed") is True and isinstance(head, str)
                             and verified.get("head") == head)}
    if key == "escalated":
        return {"reason": _start(store.one_line(reviewed.get("reason"),
                                                core.REVIEWED_REASON_MAX), core.ASK_TEXT_MAX)}
    if key == "not-plain":
        entries = _dicts(reviewed.get("notPlain"))
        files = _files(entries)
        named = files[0] if files else ""
        if len(files) > 1:
            named += f" and {_count(len(files) - 1, 'other file')}"
        return {"file": named, "count": len(entries)}
    if key == "unfinished":
        first = _lines(reviewed.get("unfinished"), core.UNFINISHED_TEXT_MAX)
        return {"first": first[0] if first else ""}
    if key == "off-drawing":
        entries = _dicts(reviewed.get("offDrawing"))
        # A real difference comes first: it is the one to decide about.
        entries = sorted(entries, key=lambda e: e.get("real") is not True)
        said = []
        for entry in entries:
            what = store.one_line(entry.get("what"), core.OFF_DRAWING_TEXT_MAX)
            why = store.one_line(entry.get("why"), core.OFF_DRAWING_TEXT_MAX)
            if what.strip(". "):
                said.append(joined(what.rstrip("."), why) if why else what)
        return {"first": said[0] if said else "", "count": len(said)}
    if key == "screen-changed":
        return {"withheld": bool(_withheld(reviewed.get("withheld")))}
    if key == "unreviewed-end":
        return {"withheld": bool(_withheld(reviewed.get("withheld")))}
    return {}


# ------------------------------------------------ the ready-made sentences ----

SENTENCES = {
    "checks-failed": {
        "level": "look", "title": 'GitHub\'s "{name}" check failed on this change.',
        "text": "The factory's own checks passed, so the fault may lie outside the code. "
                "Open the failed check before you {verb}."},
    "checks-failed, several": {
        "level": "look", "title": "These checks failed on GitHub: {names}.",
        "text": "The factory's own checks passed, so the fault may lie outside the code. "
                "Open the failed checks before you {verb}."},
    "checks-failed, no name": {
        "level": "look", "title": "A check failed on GitHub on this change.",
        "text": "The factory's own checks passed, so the fault may lie outside the code. "
                "Open the failed check before you {verb}."},
    "base-moved": {
        "level": "look", "title": "Main has moved on since this was built.",
        "text": "The change was tested against an older main. The two together have not been "
                "tested."},
    "checks-missing": {
        "level": "look", "title": "No check on GitHub has reported on this change.",
        "text": "The project runs checks there, and none has answered. Look at the pull "
                "request's checks before you merge."},
    "checks-unknown": {
        "level": "look", "title": "A check on GitHub gave a result the factory cannot read.",
        "text": "Look at the pull request's checks before you merge."},
    "checks-timeout": {
        "level": "look", "title": "The checks on GitHub have not finished.",
        "text": "They have run longer than the factory waits. Look at them before you merge."},
    "taken-over": {
        "level": "look", "title": "Someone changed this pull request outside the factory.",
        "text": "The factory no longer acts on it. Read what changed; merging or closing it is "
                "yours."},
    "tip-moved": {
        "level": "look", "title": "The branch no longer holds the version that was reviewed.",
        "text": "Something else was pushed to it. Compare the branch with what was reviewed "
                "before you do anything with it."},
    "branch-exists": {
        "level": "look", "title": "A branch with this name is already on GitHub.",
        "text": "The factory will not push over it. Remove or rename that branch, then push "
                "again."},
    "repo-changed": {
        "level": "look",
        "title": "This pull request was opened in another repository than the project points at "
                 "now.",
        "text": "Nothing is pushed or merged for it until the project points back."},
    "refused": {
        "level": "look", "title": "GitHub refused the merge.",
        "text": "Usually a rule on the repository, such as a required review. Open the pull "
                "request to see what GitHub asks for."},
    "verify": {
        "level": "look",
        "title": "The factory's own checks did not pass on this version of the change.",
        "text": "Do not merge it as it is."},
    "review": {
        "level": "look", "title": "This version of the change has no passing review.",
        "text": "Do not merge it as it is."},
    "withheld": {
        "level": "look", "title": "The reviewer was not shown the whole change.",
        "text": "What it missed: {what}. Read those parts yourself before you {verb}."},
    "escalated": {
        "level": "look", "title": "The reviewer asked for a person to decide.",
        "text": "{reason}"},
    "escalated, no reason": {
        "level": "look", "title": "The reviewer asked for a person to decide.",
        "text": "It gave no reason. Read the change before you {verb}."},
    "not-plain": {
        "level": "look", "title": "A line added to {file} may not be a plain fact.",
        "text": "An instruction file is read by every later session. Read the lines listed in "
                "the detail before you {verb}."},
    "not-plain, several": {
        "level": "look", "title": "{n} lines added to {file} may not be plain facts.",
        "text": "An instruction file is read by every later session. Read the lines listed in "
                "the detail before you {verb}."},
    "unfinished": {
        "level": "look", "title": "The reviewer found the change unfinished.",
        "text": "{first}"},
    "unfinished, no text": {
        "level": "look", "title": "The reviewer found the change unfinished.",
        "text": "It did not say what is missing. Read the change before you {verb}."},
    "undrawn": {
        "level": "look",
        "title": "It has a new or rearranged screen whose drawing you have not approved.",
        "text": "Look at the screen before you {verb}: how it is laid out is not agreed yet."},
    "off-drawing": {
        "level": "look", "title": "It differs from the drawing you approved.",
        "text": "{first}"},
    "off-drawing, several": {
        "level": "look", "title": "It differs from the drawing you approved in {n} places.",
        "text": "One of them: {first} The detail lists them all."},
    "off-drawing, no text": {
        "level": "look", "title": "It differs from the drawing you approved.",
        "text": "It is not said how. Compare the two before you {verb}."},
    "screen-changed": {
        "level": "know",
        "title": "The reviewer found a small change to a screen that was already there.",
        "text": "It says the change follows what that screen already does."},
    "screen-changed, withheld": {
        "level": "know",
        "title": "The reviewer found a small change to a screen that was already there.",
        "text": "As far as the reviewer was shown, it is small and follows what that screen "
                "already does."},
    "tried-to-push": {
        "level": "look",
        "title": "The build tried to push its work by itself and was stopped.",
        "text": "A build should never do that. Read the change with extra care."},
    "door, in the change": {
        "level": "look", "title": "It changes something marked as hard to undo.",
        "text": "The change touches {why}, which the project's \"{name}\" flag watches. Read "
                "that part before you {verb}."},
    "door, in the change, no reason": {
        "level": "look", "title": "It changes something marked as hard to undo.",
        "text": "The change itself matched the project's \"{name}\" flag. Read it before you "
                "{verb}."},
    "door, in the change, no name": {
        "level": "look", "title": "It changes something marked as hard to undo.",
        "text": "The change touches {why}, which the project flags as hard to undo. Read that "
                "part before you {verb}."},
    "door, in the change, no name, no reason": {
        "level": "look", "title": "It changes something marked as hard to undo.",
        "text": "The change itself matched one of the project's flags for things that are hard "
                "to undo. Read it before you {verb}."},
    "door, an instruction edit": {
        "level": "look", "title": "It edits {files}, and builds are no longer allowed to.",
        "text": "The project's setting changed after this was built. Read the added lines "
                "before you {verb}."},
    "door": {
        "level": "look",
        "title": "It was flagged as possibly hard to undo because of {why}.",
        "text": "The factory compared only the names of the changed files with that flag, and "
                "none matched. It cannot tell whether the change itself is hard to undo, so "
                "read it with that in mind before you {verb}."},
    "door, no reason": {
        "level": "look", "title": "It was flagged as possibly hard to undo.",
        "text": "The factory compared only the names of the changed files with that flag, and "
                "none matched. It cannot tell whether the change itself is hard to undo, so "
                "read it with that in mind before you {verb}."},
    "door, beside an edit": {
        "level": "look",
        "title": "It was flagged as possibly hard to undo because of {why}.",
        "text": "By the names of its files the finished change did not match that flag, and "
                "the factory cannot tell more. It does edit {files}, which this project lets a "
                "build do. Read it with that in mind before you {verb}."},
    "door, beside an edit, no reason": {
        "level": "look", "title": "It was flagged as possibly hard to undo.",
        "text": "By the names of its files the finished change did not match that flag, and "
                "the factory cannot tell more. It does edit {files}, which this project lets a "
                "build do. Read it with that in mind before you {verb}."},
    "tests-changed": {
        "level": "know", "title": "It changed {tests} that already existed.",
        "text": "The tests that were already there still pass unchanged."},
    "tests-changed, not passed": {
        "level": "look", "title": "It changed {tests} that already existed.",
        "text": "The tests as they were before fail on the new code, or could not be run. "
                "Read what changed in {files}."},
    "size": {
        "level": "know", "title": "It is a large change: {files}, {lines}.", "text": ""},
    "size, binary": {
        "level": "know",
        "title": "It changes {files} that cannot be read as text, such as an image.",
        "text": ""},
    "size, unknown": {
        "level": "know", "title": "The size of this change is not known.", "text": ""},
    "instructions": {
        "level": "know", "title": "It edited {files}: {lines} added, {deleted} removed.",
        "text": ""},
    "unreviewed-end": {
        "level": "know",
        "title": "The build's last changes were not checked inside the build.",
        "text": "The final review read them."},
    "unreviewed-end, withheld": {
        "level": "look",
        "title": "The build's last changes were not checked inside the build.",
        "text": "The final review was not shown the whole change either. Read the whole change "
                "yourself before you {verb}."},
    "replayed": {
        "level": "know",
        "title": "This is an earlier build of the item, moved onto a newer main without "
                 "building again.",
        "text": ""},
}
"""The spec's table as data: one entry per concern, and one per variant of
its sentence (after the comma). `ready` picks the entry and fills the marks.
A sentence says only what code knows: a flag set before the build is
compared with file names alone, and may watch no file at all, so its entries
ask for a look and promise nothing about the change.
`title` holds at most core.ASK_TITLE_MAX characters and `text` at most
core.ASK_TEXT_MAX once filled: _fill shortens what stands in a mark, never
the sentence round it."""

UNVERIFIED = "Open what failed before you {verb}."
"""The text of checks-failed while the factory's own checks did not pass:
the table's first sentence would then be untrue."""
UNKNOWN = "Something about this pull request needs a look."

STANDING = {
    "mode": "Nothing here needs checking. You merge every change in this project yourself.",
    "route": "Nothing here needs checking. This item was not cleared for the factory to merge "
             "by itself, so the merge is yours.",
    "class": "Nothing here needs checking. It changes kinds of file you have not cleared the "
             "factory to merge alone.",
}
"""Why the decision is still the operator's when nothing needs a look: one
closing line for the first of SETTINGS on the record."""
STANDING_NOTED = ("Nothing here needs checking. The factory leaves this one to you because of "
                  "what is noted above.")
"""The closing line when no setting is among the reasons and something is
good to know."""
STANDING_UNNAMED = ("Nothing here needs checking as far as the factory can tell. It still leaves "
                    "this one to you, so read the change before you {verb}.")
"""The closing line when nothing at all says why: a row where a gate fails
for a missing value and no concern is in force (an item put at build by hand
has no record of the check that flags what is hard to undo; or a damaged
row)."""

AFTER_NOTES = "Add {notes} to {files} (the text is in the detail)."
"""The line after merging for the notes a build left for the project's
instruction files (build.docNotes)."""

LEFT_NOTES = "Add {notes} from the build to {files}."
LEFT_NOTES_WHY = ("The build left this for you to add. The pull request holds the words, "
                  "under For you to add.")
"""The same once the item has shipped, as a step of the operator's
(left_to_do). Why the build did not add them itself depends on the settings
of that day, so nothing is said of it."""

STEPS = {
    "held": "{item} needs one thing from you before it can be built.",
    "held, several": "{item} needs {n} things from you before it can be built.",
    "tick off": "Tick it off in the Factory tab once it is done.",
    "count": "1 thing only you can do",
    "count, several": "{n} things only you can do",
    "card, before": "It adds a step for you before the build: {text}",
    "card, after": "It adds a step for you after merging: {text}",
    "accept, all": "{id} becomes yours to do, and the factory leaves it alone.",
    "card, all": "It says all of this is yours to do, and the factory would leave it alone: {text}",
    "yours": "{item} is yours to do: only you can do it, so the factory leaves it alone.",
}
"""What the factory says of the steps only the operator can do
(factory_steps). A step's own words stand only where a sentence has {text}."""

NOTICED = {
    "after": ("The factory noticed 1 other thing along the way. It goes onto the backlog, as far "
              "as the factory's limit allows."),
    "after, several": ("The factory noticed {n} other things along the way. They go onto the "
                       "backlog, as far as the factory's limit allows."),
    "own": "The factory proposed this work itself.",
    "own, text": ("It came up while {item} was being {done}. If you do not want it, close the "
                  "pull request."),
    "own, card": "The factory proposed this work itself, so it will not merge it without you.",
    "head": "Noticed along the way",
    "entry": "{kind}: {name}. {problem} ({where}) {fate}",
    "added": "It is on the backlog as {item}.",
    "waits": "It goes onto the backlog once this change is in, if there is room for it.",
    "off": "It is not added while this is switched off.",
    "per-item": "Not added: one finished item brings only so many new ones.",
    "repeat": "Not added: the backlog had it already.",
    "open-limit": "Not added: too many items the factory proposed were still open.",
    "refused": "Not added: the backlog refused it.",
    "open": "{n} open items were proposed by the factory.",
    "open, one": "1 open item was proposed by the factory.",
    "full": " It adds no more until some of them are done.",
    "full, one": " It adds no more until that one is done.",
}
"""What is said of work a build or a review came across and did not do
(factory_noticed): under "After merging", on the pull request of an item that
came from there, in the detail, and in the status."""
NOTICED_KIND = {"defect": "Defect", "gap": "Gap"}


def noticed_lines(item, cfg) -> list:
    """One line for each entry on the row, with what became of it or will:
    for the command line, the tab and nobody else. A pull request on GitHub
    may be public and an entry can describe a weakness nobody has fixed yet,
    so its text gets the count alone (_after)."""
    entries = factory_noticed.on_row(item)
    waiting = factory_noticed.in_order(entries)
    room = max(0, store.noticed_limits(cfg)[0] - sum(1 for e in entries if "item" in e))
    over = waiting[room:]
    out = []
    for entry in entries:
        if "item" in entry:
            fate = NOTICED["added"].format(item=entry["item"])
        elif "skipped" in entry:
            fate = NOTICED[entry["skipped"]]
        elif not store.noticed_on(cfg):
            fate = NOTICED["off"]
        else:
            fate = NOTICED["per-item" if any(entry is e for e in over) else "waits"]
        out.append(NOTICED["entry"].format(
            kind=NOTICED_KIND[entry["kind"]], name=entry["name"].rstrip(". "),
            problem=_stopped(entry["problem"]), where=", ".join(entry["where"]), fate=fate))
    return out


def noticed_open(data, cfg):
    """How many open items the factory proposed, in words, and that it adds no
    more when the limit is reached; None with none."""
    n = factory_noticed.open_count(data)
    if not n:
        return None
    said = NOTICED["open, one" if n == 1 else "open"].format(n=n)
    if store.noticed_on(cfg) and n >= store.noticed_limits(cfg)[1]:
        said += NOTICED["full, one" if n == 1 else "full"]
    return said


RISK = {
    "title": "It is rated {level} risk. You let the factory merge up to {limit}.",
    "because": "It counts as high because {reasons}.",
    "said": " The reviewer called it {level}: {why}",
    "not-rated": "the review gave no rating",
    "files": "it changes files you marked as hard to undo",
    "flag": "it was flagged as possibly hard to undo",
    "unseen": "the reviewer was not shown all of it",
    "not-plain": "a line it adds to an instruction file may not be a plain fact",
    "drawing": "a screen is not as you approved it",
    "pushed": "the build tried to push its work by itself",
}
"""What is said of a change whose rating is above the project's limit: the
point that stands first, with one phrase for each reason of
factory_risk.RAISES."""
RISK_SHOWN = 3                  # reasons named, then how many more


def risk_point(item, cfg) -> dict:
    """The point that says why a change waits because of its risk: its level,
    the project's limit, why code calls it high, and what the review said.
    Never raises."""
    found = factory_risk.rated(item, cfg)
    text = _stopped(found["why"]) if found["why"] else ""
    if found["raised"]:
        named = [RISK[key] for key in found["raised"][:RISK_SHOWN]]
        rest = len(found["raised"]) - len(named)
        if rest:
            named.append(_count(rest, "more reason"))
        reasons = ", ".join(named[:-1]) + " and " + named[-1] if len(named) > 1 else named[0]
        lead = RISK["because"].format(reasons=reasons)
        # The review's own word only where code raised it: it is then the news.
        said = RISK["said"].format(level=found["said"], why=text) if text else ""
        room = core.ASK_TEXT_MAX - len(lead)
        text = lead + (_start(said, room) if room >= RISK_ROOM else "")
    return {"about": "risk", "level": "look", "by": "code", "text": text,
            "title": RISK["title"].format(level=found["level"], limit=store.merge_level(cfg))}


RISK_ROOM = 60                  # fewer characters left than this: the review's word is left out


def _own(item) -> list:
    """The point that says the factory proposed the item itself, if it did."""
    if not factory_noticed.proposed(item):
        return []
    found = item["origin"]
    source = store.one_line(found.get("item"), ORIGIN_SHOWN) or "another item"
    return [{"about": "noticed", "title": NOTICED["own"], "by": "code",
             "text": NOTICED["own, text"].format(
                 item=source, done="reviewed" if found.get("from") == "review" else "built")}]


WAITS_MAX = 300                 # a sentence of WAITS, filled
CARD_LINE_MAX = 300             # a sentence of code's own on a card
WHEN_MAX = 40                   # a time as a surface shows it
WAITS = {
    "on": "If you do not answer by {when}, the factory goes with {label}.",
    "on-passed": ("The time to answer has passed. The factory goes with {label} the next time it "
                  "runs."),
    "on-stopped": ("The time to answer has passed. The factory goes with {label} once it is "
                   "running again."),
    "report": ("This waits for your answer. The factory chooses nothing by itself in this "
               "project. Left to itself it would go with {label} at {when}."),
    "report-passed": ("This waits for your answer. The factory chooses nothing by itself in this "
                      "project. Left to itself it would have gone with {label} by now."),
    "waits": "This waits for your answer. Nothing is chosen for you.",
    "settles": "You need not answer this: the factory goes with {label} the next time it runs.",
    "doubted": ("An earlier answer of yours may fit here, but the factory is not sure it does. "
                "This waits for your answer."),
    "door": ("This one waits for you, with no deadline: it was flagged as possibly hard to undo "
             "because of {cause}."),
    "door-stated": ("This one waits for you, with no deadline: the factory judged that it may be "
                    "hard to undo."),
    "door-plain": ("This one waits for you, with no deadline: it was flagged as possibly hard to "
                   "undo."),
}
"""Why an open question waits, one sentence for each way it can. Which one
is true is factory_decisions.waits_text's to say: it reads the record as the
step does that settles a question at its deadline. None says that something
cannot be undone: code knows only that a flag matched."""

FLAG_STATED = "stated by the run"       # factory_decisions.STATED (a test keeps them equal)
FLAG_UNNAMED = "a recorded door"        # factory_decisions.UNNAMED, likewise
FLAGGED_BY = {
    FLAG_STATED: "No check flagged this. The factory itself judged that it may be hard to undo.",
    FLAG_UNNAMED: "A check flagged this item, and its name was not kept.",
    "named": "The check that flagged it is called {door}.",
}
"""What flagged an open question, by the `door` stored on it: the two stored
texts that are not a check's name, then every other one."""

GOES = "The factory will go ahead on these unless you say otherwise"

_CARRIED = re.compile(r"carried from (\S+) by a merge: (.*)")    # factory_intake._door_onto


def _number(n):
    """A count as a sentence writes it: its digits, or "many" above
    COUNT_MAX, which no real pull request reaches."""
    return n if n <= COUNT_MAX else "many"


def _count(n, one) -> str:
    """`n` things in words: "1 file", "2 files"."""
    return f"{n} {one}" if n == 1 else f"{_number(n)} {one}s"


def _start(text, room) -> str:
    """`text`, or as many of its first whole words as fit in `room`
    characters with CUT after them. A word that fills more than half of the
    room is cut inside, so that something of it is left."""
    if len(text) <= room:
        return text
    kept = text[:max(0, room - len(CUT))]
    space = kept.rfind(" ")
    if space >= len(kept) // 2 and not text[len(kept):].startswith(" "):
        kept = kept[:space]
    return (kept.rstrip() + CUT)[:max(0, room)]


def _stopped(text) -> str:
    """`text` with a full stop, unless it has an end mark (CUT is one)."""
    return text if text.endswith((".", "!", "?")) else text + "."


def _end(path, room) -> str:
    """`path`, or CUT and the end of it: the file's name is what tells a
    reader which file it is."""
    if len(path) <= room:
        return path
    return CUT + path[len(path) - max(0, room - len(CUT)):] if room > len(CUT) else CUT[:room]


def _listed(names, room, more=0, between=", ", others=None) -> str:
    """`names` in a row, then "and N more" for the `more` not among them:
    as many as fit in `room` characters, the first one always, cut to its
    end when it is too long alone. `others` is said in place of "and N
    more" where a number would be read as a count of something else."""
    def ending(rest):
        return "" if not rest else others or f" and {_number(rest)} more"

    for shown in range(len(names), 0, -1):
        said = between.join(names[:shown]) + ending(more + len(names) - shown)
        if len(said) <= room:
            return said
    if not names:
        return ""
    tail = ending(more + len(names) - 1)
    return _end(names[0], room - len(tail)) + tail


def _cause(why, room) -> str:
    """Why the check that marks a change as hard to undo fired, as a phrase:
    its own short text (factory_doors.match: 'word "publish" in the notes',
    'path api/auth.js') after "the". A flag another item brought when it was
    merged into this one says so, and "groomed" (the item's text as the
    factory suggests it) is said in an everyday word."""
    origin = ""
    found = _CARRIED.fullmatch(why)
    while found:
        origin = f", carried over from {_start(found.group(1), ORIGIN_SHOWN)}"
        why = found.group(2)
        found = _CARRIED.fullmatch(why)
    if why.startswith("path "):
        lead = "the path "
        return lead + _end(why[len("path "):], room - len(lead) - len(origin)) + origin
    why = why.replace(" in the groomed ", " in the suggested ")
    return "the " + _start(why, room - len("the ") - len(origin)) + origin


def _fill(template, most, mark=None, fit=None, **marks) -> str:
    """`template` with its marks filled. The one mark that can be long is
    `mark`, and `fit(room)` gives its text for the characters the rest of
    the sentence leaves of `most`. A text cut at the sentence's own full
    stop keeps CUT and no fourth dot."""
    if mark is not None and "{" + mark + "}" in template:
        room = most - len(template.format(**marks, **{mark: ""}))
        marks[mark] = fit(room)
    return template.format(**marks).replace(CUT + ".", CUT)


WITHHELD_WORDS = (
    (r"binary: (?P<n>\d+) file\(s\) git counts as binary, not shown: (?P<names>.+)",
     "{n} that cannot be read as text ({names})"),
    (r"cut: (?P<n>\d+) file\(s\) with lines cut at \d+ characters: (?P<names>.+)",
     "the ends of very long lines in {names}"),
    (r"left out: (?P<n>\d+) file\(s\) whose diff did not fit in the budget: (?P<names>.+)",
     "all of {names}: the change was too large to show whole"),
    (r"left out: (?P<n>\d+) file\(s\) git took longer than its time limit on: (?P<names>.+)",
     "all of {names}: {they} took too long to prepare"),
    (r"left out: (?P<n>\d+) file\(s\) not diffed within \d+ seconds: (?P<names>.+)",
     "all of {names}: {they} took too long to prepare"),
    (r"left out: (?P<n>\d+) file\(s\) whose name git cannot be given: (?P<names>.+)",
     "{n} whose {name} could not be read"),
    (r"left out: (?P<n>\d+) file\(s\) git gave no diff for that shows the change: "
     r"(?P<names>.+)",
     "all of {names}: {their} change could not be shown"),
    (r"not listed: (?P<n>\d+) more changed file\(s\), neither listed nor shown",
     "{more} that {are} not even listed"),
)
"""What a review was not shown, said to a person: each form
factory_review.change_view writes (a test there runs every one of them
through here), and its everyday words. The stored texts are for the
reviewer's log and stay as they are on the row; only the pull request's own
point says these."""


def withheld_words(text) -> str:
    """One stored text of reviewed.withheld in everyday words; a text of no
    known form as it is, on one line. The count is the stored one. A stored
    text is cut at core.WITHHELD_TEXT_MAX (and one_line drops a space the
    cut left at its end), so at that length the last name may be half a
    name: it is left out for "and others" or, alone, shown with CUT. Never
    raises."""
    said = store.one_line(text, core.WITHHELD_TEXT_MAX)
    for form, words in WITHHELD_WORDS:
        found = re.fullmatch(form, said)
        if not found:
            continue
        count, one = int(found["n"]), int(found["n"]) == 1
        names = found.groupdict().get("names") or ""
        if len(said) >= core.WITHHELD_TEXT_MAX - 1:
            whole = names.rpartition(", ")[0]
            names = f"{whole} and others" if whole else names.rstrip(".,") + CUT
        return words.format(n=_count(count, "file"), more=_count(count, "more file"), names=names,
                            they="it" if one else "they", their="its" if one else "their",
                            name="name" if one else "names", are="is" if one else "are")
    return said


def _sentence(key, facts) -> tuple:
    """(the name of the entry in SENTENCES that says this concern, the marks
    that are short, the one that can be long, how it is fitted), or None for
    a key the table does not hold. Facts of a wrong shape are read as
    missing."""
    def text(name):
        return store.one_line(facts.get(name), core.REVIEWED_REASON_MAX)

    def whole(name):
        return facts[name] if _whole(facts.get(name)) else 0

    if key == "checks-failed":
        names = _lines(facts.get("names"), core.CHECK_NAME_MAX)
        if not names:
            return "checks-failed, no name", {}, None, None
        if len(names) + whole("more") == 1:
            return "checks-failed", {}, "name", lambda room: _start(names[0], room)
        return ("checks-failed, several", {}, "names",
                lambda room: _listed(names, room, whole("more")))
    if key == "withheld":
        what = [withheld_words(stored) for stored in _lines(facts.get("what"),
                                                            core.WITHHELD_TEXT_MAX)]
        # The sentence has its own full stop; a text that was cut keeps its mark.
        what = [said if said.endswith(CUT) else said.rstrip(".") for said in what]
        # Each entry is a kind of part, so a number after them would be read as files.
        return ("withheld", {}, "what",
                lambda room: _listed(what, room, between="; ", others="; and other parts")
                or "parts of it")
    if key == "escalated":
        if not text("reason"):
            return "escalated, no reason", {}, None, None
        return "escalated", {}, "reason", lambda room: _start(text("reason"), room)
    if key == "not-plain":
        name = "not-plain, several" if whole("count") > 1 else "not-plain"
        return (name, {"n": _number(whole("count"))}, "file",
                lambda room: _end(text("file") or "an instruction file", room))
    if key == "unfinished":
        if not text("first"):
            return "unfinished, no text", {}, None, None
        return "unfinished", {}, "first", lambda room: _start(text("first"), room)
    if key == "off-drawing":
        first = text("first")
        if not first:
            return "off-drawing, no text", {}, None, None
        name = "off-drawing, several" if whole("count") > 1 else "off-drawing"
        return (name, {"n": _number(whole("count"))}, "first",
                lambda room: _stopped(_start(first, room - 1)))
    if key == "screen-changed" and facts.get("withheld") is True:
        return "screen-changed, withheld", {}, None, None
    if key == "door":
        why = text("why")
        if facts.get("instructionEdit"):
            files = _lines(str(facts.get("why") or "").split(", "), core.PATH_MAX)
            return ("door, an instruction edit", {}, "files",
                    lambda room: _listed(files, room) or "an instruction file")
        if facts.get("inChange"):
            name, marks = "door, in the change", {}
            if text("name"):
                # Two long marks in one text: the name is cut here, the other fitted to the rest.
                marks = {"name": _start(text("name"), core.ASK_TITLE_MAX // 2)}
            else:
                name += ", no name"
            if not why:
                return name + ", no reason", marks, None, None
            return name, marks, "why", lambda room: _cause(why, room)
        edited = _lines(facts.get("edited"), core.PATH_MAX)
        if edited:
            # Two long marks again: the files are fitted to the text they stand in.
            name = "door, beside an edit" if why else "door, beside an edit, no reason"
            room = core.ASK_TEXT_MAX - len(SENTENCES[name]["text"].format(files="", verb="merge"))
            return (name, {"files": _listed(edited, room)}, "why" if why else None,
                    lambda room: _cause(why, room))
        if not why:
            return "door, no reason", {}, None, None
        return "door", {}, "why", lambda room: _cause(why, room)
    if key == "tests-changed":
        files = _lines(facts.get("files"), core.PATH_MAX)
        marks = {"tests": _count(whole("count") or len(files) or 1, "test file")}
        if facts.get("baseTests") == "pass":
            return "tests-changed", marks, None, None
        return ("tests-changed, not passed", marks, "files",
                lambda room: _listed(files, room, whole("more")) or "them")
    if key == "size":
        if not (_whole(facts.get("files")) and _whole(facts.get("lines"))):
            return "size, unknown", {}, None, None
        over = (not _whole(facts.get("maxFiles")) or not _whole(facts.get("maxLines"))
                or facts["files"] > facts["maxFiles"] or facts["lines"] > facts["maxLines"])
        if over:
            return ("size", {"files": _count(facts["files"], "file"),
                             "lines": _count(facts["lines"], "line")}, None, None)
        if whole("binary"):
            return "size, binary", {"files": _count(facts["binary"], "file")}, None, None
        return "size, unknown", {}, None, None
    if key == "instructions":
        edits = _edits({"instructions": facts.get("files")})
        marks = {"lines": _count(sum(e["added"] for e in edits), "line"),
                 "deleted": _number(sum(e["deleted"] for e in edits))}
        return ("instructions", marks, "files",
                lambda room: _listed([e["file"] for e in edits], room) or "an instruction file")
    if key == "unreviewed-end" and facts.get("withheld") is True:
        return "unreviewed-end, withheld", {}, None, None
    return (key, {}, None, None) if key in SENTENCES and "," not in key else None


def ready(key, facts, verb) -> dict:
    """The ready-made point for one concern: {"about", "level", "title",
    "text", "by": "code"}, `text` "" where the table has none. `verb` is
    "merge" or "push", what the reader is about to do. A key the table does
    not know (a reason of a later release) is a general look. `title` is at
    most core.ASK_TITLE_MAX characters and `text` core.ASK_TEXT_MAX, for
    facts of any size. Never raises."""
    facts = facts if isinstance(facts, dict) else {}
    verb = "push" if verb == "push" else "merge"
    found = _sentence(key, facts) if isinstance(key, str) else None
    if found is None:
        return {"about": key, "level": "look", "title": UNKNOWN, "text": "", "by": "code"}
    name, marks, mark, fit = found
    entry = SENTENCES[name]
    text = entry["text"]
    if key == "checks-failed" and facts.get("verified") is not True:
        text = UNVERIFIED

    def said(template, most):
        # What stands in a mark is fitted first; this cut is the last guard.
        return _start(_fill(template, most, mark, fit, verb=verb, **marks), most)

    return {"about": key,
            "level": "look" if always_look(key, facts) else entry["level"],
            "title": said(entry["title"], core.ASK_TITLE_MAX),
            "text": said(text, core.ASK_TEXT_MAX),
            "by": "code"}


# ------------------------------------------- what is kept of a model's ask ----

BLANK_LETTERS = "\u115f\u1160\u3164\uffa0"
"""The Hangul fillers: letters to str.isalnum, and nothing to a reader."""


def _plain(text, most) -> bool:
    """Whether `text` is one plain line of 1 to `most` characters: what
    core asks of a stored ask (core.is_plain_line), so that nothing kept
    here is refused when the row is saved. And it holds a letter or a digit
    a reader can see: a line of joiners, fillers or lone marks alone would
    be shown as a blank point."""
    return core.is_plain_line(text, most) and any(
        c.isalnum() and c not in BLANK_LETTERS for c in text)


def _kept_point(point, keys):
    """A review's point as it is stored, or None when any part of it is not
    well-formed, or when it is about a concern code says itself: CODE_SAYS
    always, `unreviewed-end` while `withheld` is in force (the review did
    not read those changes whole either). A `know` whose text is empty is
    stored without one."""
    if not (isinstance(point, dict) and {"about", "level", "title"} <= set(point)
            and set(point) <= {"about", "level", "title", "text"}):
        return None
    about, level = point["about"], point["level"]
    if not (isinstance(about, str) and about in core.ASK_ABOUT and about not in CODE_SAYS
            and not (about == "unreviewed-end" and "withheld" in keys)
            and (about == core.ASK_OWN or about in keys)
            and isinstance(level, str) and level in core.ASK_LEVELS
            and _plain(point["title"], core.ASK_TITLE_MAX)):
        return None
    said = {"about": about, "level": level, "title": point["title"]}
    if point.get("text", "") == "":
        return said if level == "know" else None
    return dict(said, text=point["text"]) if _plain(point["text"], core.ASK_TEXT_MAX) else None


def kept(ask, keys) -> tuple:
    """(what is stored of the `ask` a review returned, or None when nothing
    is, how many parts were left out). `keys` are the concerns a point may
    be about, less CODE_SAYS, and less `unreviewed-end` when `withheld` is
    one of them (that key stands there exactly when the fact `withheld` of
    `concerns` is true); `own` always may be.

    Kept, never refused: the review passed and was paid for, so a sentence
    that is not well-formed is left out by itself and a ready-made one takes
    its place. Nothing is cut to fit, because half a sentence can say the
    opposite of the whole one. A part left out uses up no count: of two
    points about one concern the first well-formed one stays. An unknown
    top-level key of `ask` is ignored and not counted. Never raises."""
    if not isinstance(ask, dict):
        return None, 1
    keys = [key for key in keys if isinstance(key, str)]
    found, dropped = {}, 0
    if "changed" in ask:
        if _plain(ask["changed"], core.ASK_CHANGED_MAX):
            found["changed"] = ask["changed"]
        else:
            dropped += 1
    points = []
    given = ask.get("points", [])
    for point in given if isinstance(given, list) else [None]:
        said = _kept_point(point, keys)
        abouts = [p["about"] for p in points]
        most = core.ASK_OWN_MAX if said and said["about"] == core.ASK_OWN else 1
        if said and len(points) < core.ASK_POINTS_MAX and abouts.count(said["about"]) < most:
            points.append(said)
        else:
            dropped += 1
    after = []
    given = ask.get("after", [])
    for line in given if isinstance(given, list) else [None]:
        if len(after) < core.ASK_AFTERS_MAX and _plain(line, core.ASK_AFTER_MAX):
            after.append(line)
        else:
            dropped += 1
    if points:
        found["points"] = points
    if after:
        found["after"] = after
    return found or None, dropped


ENTRY_PARTS = ("detail", "says", "notice")
"""What a questions run may write on an entry beside its question and answer:
the exact technical meaning, what an assumption says in everyday words, and
who would notice it (core.NOTICES)."""


def kept_entry(entry) -> tuple:
    """(the entry of a questions run as it is stored, the names of the parts
    left out, in the order of ENTRY_PARTS). A copy of the entry without each
    part core would refuse (core._validate_entry); every other key is as it
    was. As for `kept`: the run passed and was paid for, so a text over its
    limit costs that text and not the run, and nothing is cut to fit. What
    is not an object is returned as it is. Never raises."""
    if not isinstance(entry, dict):
        return entry, []
    good = {"detail": lambda text: _plain(text, core.DETAIL_MAX),
            "says": lambda text: _plain(text, core.SAYS_MAX),
            "notice": lambda value: value in core.NOTICES}
    dropped = [part for part in ENTRY_PARTS if part in entry and not good[part](entry[part])]
    return {key: value for key, value in entry.items() if key not in dropped}, dropped


def kept_groom(ask) -> tuple:
    """(what is stored of the `ask` a groom returned, or None when nothing
    is, how many parts were left out): `proposes` and `why`, each when core
    would accept it (core._validate_groom_ask). An unknown key is a part left
    out, and so is an `ask` that is not an object. Never raises."""
    if not isinstance(ask, dict):
        return None, 1
    limits = {"proposes": core.GROOM_PROPOSES_MAX, "why": core.GROOM_WHY_MAX}
    found = {key: ask[key] for key, most in limits.items()
             if key in ask and _plain(ask[key], most)}
    return found or None, len(ask) - len(found)


# ----------------------------------------------------------- what is shown ----

NO_SUMMARY = "The build gave no summary."
_SENTENCE_END = re.compile(r"[.!?](?= )")


def _first_sentences(text, most) -> str:
    """`text`, or as many of its first whole sentences as fit in `most`
    characters; when the first alone does not fit, its first words and CUT."""
    if len(text) <= most:
        return text
    ends = [found.end() for found in _SENTENCE_END.finditer(text) if found.end() <= most]
    return text[:ends[-1]] if ends else _start(text, most)


def joined(question, answer) -> str:
    """A question and what was answered, on one line: "Which name: x", and
    after a question mark no colon, "Which name? x"."""
    return f"{question} {answer}" if question.endswith("?") else f"{question}: {answer}"


def _changed(built, said) -> tuple:
    """(what changed, who says so)."""
    if "changed" in said:
        return said["changed"], "review"
    summary = store.one_line(built.get("summary"), core.SUMMARY_MAX)
    if summary:
        return _first_sentences(summary, core.ASK_CHANGED_MAX), "build"
    return NO_SUMMARY, "code"


def _after(item, cfg, built, said) -> list:
    """What is left to do after merging: one line for the notes the build
    left for the project's instruction files, whatever the review wrote,
    one for what was noticed along the way (how much, never what), then the
    item's own steps and the review's lines, one that says the same once."""
    theirs = [step["text"] for step in factory_steps.open_steps(item) if step["when"] == "after"]
    known = {factory_steps.text_key(line) for line in theirs}
    theirs += [line for line in said.get("after", [])
               if factory_steps.text_key(line) not in known]
    waiting = len(factory_noticed.pending(item)) if store.noticed_on(cfg) else 0
    if waiting:
        theirs.insert(0, NOTICED["after" if waiting == 1 else "after, several"].format(n=waiting))
    notes = _doc_notes(built)
    if not notes:
        return theirs
    return [_fill(AFTER_NOTES, core.ASK_AFTER_MAX, "files",
                  lambda room: _listed(_files(notes), room),
                  notes=_count(len(notes), "note"))] + theirs


def _doc_notes(built) -> list:
    return [note for note in _dicts(built.get("docNotes"))
            if store.one_line(note.get("file")) and store.one_line(note.get("text"))
            ][:core.DOC_NOTES_MAX]


def left_to_do(item) -> list:
    """[(by, words, why or None)] of what a shipped item's build and review
    left to do: the notes for the instruction files, then the review's lines.
    factory_steps.settle makes steps of them. Never raises."""
    obj = _obj(item)
    notes, found = _doc_notes(_rec(obj, "build")), []
    if notes:
        found.append(("build", _fill(LEFT_NOTES, core.STEP_TEXT_MAX, "files",
                                     lambda room: _listed(_files(notes), room),
                                     notes=_count(len(notes), "note")), LEFT_NOTES_WHY))
    reviewed = _rec(obj, "reviewed")
    said = kept(reviewed["ask"], [])[0] or {} if "ask" in reviewed else {}
    return found + [("review", line, None) for line in said.get("after", [])]


def _detail(obj) -> dict:
    """How much stands in the detail, each counted as
    factory_merge._recorded lists it (a record's own `detail` is a line
    there and no record)."""
    built = _rec(obj, "build")
    ups = built.get("followUps")
    left = [s for s in _dicts(built.get("surfaces"))
            if s.get("status") == "left-out" and isinstance(s.get("kind"), str)
            and isinstance(s.get("name"), str)][:core.SURFACES_MAX]
    return {"choices": len(_dicts(built.get("choices"))),
            "decisions": len(_dicts(obj.get("decisions"))),
            "assumptions": len(_dicts(obj.get("assumptions"))),
            "leftOut": len(left) + len([up for up in ups if isinstance(up, str)]
                                       if isinstance(ups, list) else []),
            "noticed": len(factory_noticed.on_row({"factory": obj}))}


def step_count(count) -> str:
    """How many things only the operator can do, in words."""
    return STEPS["count" if count == 1 else "count, several"].format(n=count)


def held_line(item_id, count) -> str:
    """That a build waits for `count` steps of the operator's."""
    return STEPS["held" if count == 1 else "held, several"].format(item=item_id, n=count)


def step_lines(steps) -> list:
    """What a review card says of the steps an Accept would add
    (factory_steps.kept's entries)."""
    return [STEPS["card, " + step["when"]].format(text=step["text"]) for step in _dicts(steps)
            if step.get("when") in core.STEP_WHEN and store.one_line(step.get("text"))]


def pull_ask(item, cfg) -> dict:
    """The ask of an item's pull request as it is shown now: {"verb",
    "changed", "changedBy", "look", "know", "after", "standing", "detail"},
    a point {"about", "title", "text", "by"}.

    `look`: the change's rating when that is why it waits (risk_point), a
    ready-made point for each concern that came after the review,
    then the review's points that need a look (it said so, or code does:
    always_look), then a ready-made one for each such concern it wrote
    nothing about. `know`: the review's other points, then a ready-made one
    for each concern left. A review's point is shown only while its concern
    is in force. `standing` says why the decision is still the operator's,
    and only when nothing needs a look; it is None when the record holds no
    reason.

    The stored ask goes through `kept` again, because a row can arrive with
    a pull. Pure and cheap (the tab asks for it on every refresh); never
    raises. Nothing here is made safe for GitHub or a terminal: each place
    that shows it does that."""
    obj = _obj(item)
    built, reviewed, pr = _rec(obj, "build"), _rec(obj, "reviewed"), _rec(obj, "pr")
    verb = "push" if pr.get("state", "local") == "local" else "merge"
    force = {found["key"]: found["facts"] for found in concerns(item, cfg)}
    force.update((key, facts_for(key, item, cfg)) for key in outcomes(obj))
    said = kept(reviewed["ask"], list(force))[0] or {} if "ask" in reviewed else {}
    why = pr.get("why") if isinstance(pr.get("why"), list) else []
    look = [risk_point(item, cfg)] if "risk" in why else []
    look += [ready(key, facts_for(key, item, cfg), verb) for key in late(pr)]
    know, covered = _own(item), set()
    for point in said.get("points", []):
        about = point["about"]
        covered.add(about)
        needs = point["level"] == "look" or (about in force and always_look(about, force[about]))
        (look if needs else know).append(dict(point, by="review"))
    for key, facts in force.items():
        if key not in covered:
            point = ready(key, facts, verb)
            (look if point["level"] == "look" else know).append(point)
    changed, by = _changed(built, said)
    # A pull request that is the operator's always says why.
    standing = next((STANDING[key] for key in SETTINGS if key in why), None)
    if "door" in why and "door" not in force:
        # No concern stands for that reason: the row lacks the record of the check.
        standing = STANDING_UNNAMED.format(verb=verb)
    elif why and standing is None:
        standing = STANDING_NOTED if know else STANDING_UNNAMED.format(verb=verb)

    def shown(points):
        return [{"about": p["about"], "title": p["title"], "text": p.get("text", ""),
                 "by": p["by"]} for p in points]

    return {"verb": verb, "changed": changed, "changedBy": by, "look": shown(look),
            "know": shown(know), "after": _after(item, cfg, built, said),
            "standing": None if look else standing, "detail": _detail(obj)}


DETAIL_WORDS = (("choices", "choice", "choices"), ("decisions", "decision", "decisions"),
                ("assumptions", "assumption", "assumptions"), ("leftOut", "left out", "left out"),
                ("noticed", "noticed", "noticed"))


def _text(value) -> str:
    return value if isinstance(value, str) else ""


def _points(ask, name) -> list:
    """The points of a list of the ask that have a title."""
    found = ask.get(name) if isinstance(ask, dict) else None
    return [point for point in _dicts(found) if _text(point.get("title"))]


def look_count(ask) -> int:
    """How many things the ask asks its reader to look at: the number its
    heading says. 0 for an ask of a wrong shape."""
    return len(_points(ask, "look"))


def lines(ask) -> list:
    """The ask as [kind, text] pairs in the order they are shown, for the
    command line and the tab (whose fxAskLines gives the same pairs):
    `changed`, `head` (a section's heading; a section with nothing in it has
    none), `point` (numbered) and `more` (its text), `know`, `after`,
    `standing`, `detail`. Never raises: what has a wrong shape is left out."""
    if not isinstance(ask, dict):
        return []
    out = []
    if _text(ask.get("changed")):
        out.append(["changed", ask["changed"]])
    look = _points(ask, "look")
    if look:
        verb = "push" if ask.get("verb") == "push" else "merge"
        out.append(["head", f"Before you {verb}, look at {_count(len(look), 'thing')}"])
    for n, point in enumerate(look, 1):
        out.append(["point", f"{n}. {point['title']}"])
        if _text(point.get("text")):
            out.append(["more", point["text"]])
    know = _points(ask, "know")
    if know:
        out.append(["head", "Good to know, no action needed"])
    for point in know:
        text = _text(point.get("text"))
        out.append(["know", f"{point['title']} {text}" if text else point["title"]])
    after = ask.get("after")
    after = [line for line in after if _text(line)] if isinstance(after, list) else []
    if after:
        out.append(["head", "After merging"])
    out.extend(["after", line] for line in after)
    if _text(ask.get("standing")):
        out.append(["standing", ask["standing"]])
    detail = _rec(ask, "detail")
    counts = [f"{detail[key]} {one if detail[key] == 1 else many}"
              for key, one, many in DETAIL_WORDS if _whole(detail.get(key)) and detail[key]]
    if counts:
        out.append(["detail", "Full detail: " + ", ".join(counts)])
    return out


# ------------------------------------------------ the questions of an item ----

def bare_label(label) -> str:
    """An option's label as a sentence of code's own holds it: without the
    full stops at its end, because the sentence puts its own after it (the
    page's dxDeadlineText does the same)."""
    return label.rstrip(". ")


def waits(key, label="", when="", door=None) -> str:
    """The sentence of WAITS that `key` names, filled, of at most WAITS_MAX
    characters. `label` is the option the factory would go with (said as
    bare_label gives it), `when` the
    deadline as the caller shows a time, `door` the row's record of the flag
    ({"name", "matched"}) or None. The key `door` without a cause on record
    is said as `door-plain`: no cause is made up. An unknown key, or a
    sentence whose option or time is missing, is said as `waits`. Never
    raises."""
    label = bare_label(store.one_line(label, core.LABEL_MAX))
    when = store.one_line(when, WHEN_MAX)
    cause = store.one_line(_rec({"door": door}, "door").get("matched"), core.REVIEWED_REASON_MAX)
    if key == "door" and not cause:
        key = "door-plain"
    template = WAITS.get(key) if isinstance(key, str) else None
    if template is None or ("{label}" in template and not label) \
            or ("{when}" in template and not when):
        template = WAITS["waits"]
    return _fill(template, WAITS_MAX, "cause", lambda room: _cause(cause, room),
                 label=label, when=when)


def _flagged_by(door):
    """What flagged a question, in one line, from the `door` stored on it;
    None for a question with none."""
    door = store.one_line(door, 1000)
    if not door:
        return None
    template = FLAGGED_BY[door if door in (FLAG_STATED, FLAG_UNNAMED) else "named"]
    return _fill(template, CARD_LINE_MAX, "door", lambda room: _start(door, room))


def _open(decision, said) -> dict:
    """An open question as the card shows it. `said` is what
    factory_decisions.waits_text gave for it."""
    options = [{"key": store.one_line(option.get("key"), 1),
                "label": store.one_line(option.get("label"), core.LABEL_MAX),
                "leadsTo": store.one_line(option.get("leadsTo"), core.LEADS_TO_MAX),
                "recommended": option.get("key") == decision.get("recommended")}
               for option in _dicts(decision.get("options"))
               if _text(option.get("key")) and _text(option.get("label"))]
    return {"id": _text(decision.get("id")),
            "context": store.one_line(decision.get("context"), core.CONTEXT_MAX),
            "question": store.one_line(decision.get("question"), core.QUESTION_MAX),
            "options": options, "waits": store.one_line(said.get("text"), WAITS_MAX),
            "clock": said.get("clock") is True,
            "detail": store.one_line(decision.get("detail"), core.DETAIL_MAX),
            "flaggedBy": _flagged_by(decision.get("door"))}


def _assumption(place, record) -> dict:
    """An assumption as the card shows it. `index` and `question` are as
    stored: a dispute sends both, and is refused when they no longer fit."""
    question = record["question"]
    answer = store.one_line(record["answer"], core.ENTRY_ANSWER_MAX)
    says = store.one_line(record.get("says"), core.SAYS_MAX)
    return {"index": place,
            "text": says or joined(store.one_line(question, core.QUESTION_MAX), answer),
            "question": question, "answer": answer,
            "detail": store.one_line(record.get("detail"), core.DETAIL_MAX)}


def _open_headline(count, stage) -> str:
    """How many questions of an item are open; "" with none. Only an item at
    `decide` waits there for its answers. One moved on by hand can be built
    with a question open, so at any other stage, or with none that can be
    read, the line says only that they are open."""
    if not count:
        return ""
    if stage == "decide":
        return ("One question needs" if count == 1 else f"{_number(count)} questions need") \
            + " your answer before this can be built"
    return ("One question on this item is" if count == 1
            else f"{_number(count)} questions on this item are") + " still open"


def decision_card(item, waits) -> dict:
    """What the operator is asked and told before an item is built, or None
    for a row with no open question and no assumption:

      headline     how many questions are open, and that the build waits for
                   them where it does (_open_headline); "" with none
      open         [{id, context, question, options, waits, clock, detail,
                   flaggedBy}], each option {key, label, leadsTo,
                   recommended}; `flaggedBy` (_flagged_by) a line or None
      goes         the line above the assumptions; "" with none
      user         the assumptions a user would notice, [{index, text,
                   question, answer, detail}]
      engineering  every other one, in the same form

    `waits` is {decision id: factory_decisions.waits_text's answer}: which
    sentence is true needs the config and the clock, and this module has
    neither. An assumption counts as one a user would notice only when the
    run said so (`notice`) and said what (`says`); any other is counted with
    the engineering choices, so none is hidden. A record that holds no
    question is left out. Never raises."""
    obj = _obj(item)
    waits = waits if isinstance(waits, dict) else {}
    shown = [_open(d, _rec(waits, _text(d.get("id")))) for d in _dicts(obj.get("decisions"))
             if "answer" not in d and store.one_line(d.get("question"))]
    user, engineering = [], []
    held = obj.get("assumptions")
    for place, record in enumerate(held if isinstance(held, list) else []):
        if not (isinstance(record, dict) and store.one_line(record.get("question"))
                and store.one_line(record.get("answer"))):
            continue
        noticed = record.get("notice") == "user" and store.one_line(record.get("says"))
        (user if noticed else engineering).append(_assumption(place, record))
    if not (shown or user or engineering):
        return None
    return {"headline": _open_headline(len(shown), obj.get("stage")), "open": shown,
            "goes": GOES if user or engineering else "",
            "user": user, "engineering": engineering}


def decision_lines(card, full=False) -> list:
    """The card of decision_card as [kind, text] pairs in the order they are
    shown, for the command line and the tab: `head`, then per open question
    `context`, `question`, `option` and `leads` for each option, `waits`;
    then `head` (what the factory goes ahead on), and per list `count` and
    `says`. The engineering choices are the `count` alone. With `full`, they
    are listed too, and a `detail` follows whatever has one. A part with
    nothing in it has no line. Never raises: what has a wrong shape is left
    out."""
    if not isinstance(card, dict):
        return []
    out = []

    def add(kind, text, before="", after=""):
        if _text(text):
            out.append([kind, before + text + after])

    add("head", card.get("headline"))
    for asked in _dicts(card.get("open")):
        add("context", asked.get("context"))
        add("question", asked.get("question"))
        for option in _dicts(asked.get("options")):
            if _text(option.get("key")):
                add("option", option.get("label"), option["key"] + ") ",
                    "  (recommended)" if option.get("recommended") is True else "")
                add("leads", option.get("leadsTo"))
        add("waits", asked.get("waits"))
        if full:
            add("detail", asked.get("detail"))
    add("head", card.get("goes"))
    for name, heading in (("user", "What users will notice"),
                          ("engineering", "Engineering choices")):
        held = [record for record in _dicts(card.get(name)) if _text(record.get("text"))]
        if held:
            out.append(["count", f"{heading} ({_number(len(held))})"])
        for record in held if full or name == "user" else []:
            add("says", record["text"], "- ")
            if full:
                add("detail", record.get("detail"))
    return out


# ------------------------------------------------------------ the drawing ----

AREA_TITLES = (("top", "Top"), ("left", "Left"), ("main", "Main part"), ("right", "Right"),
               ("bottom", "Bottom"), ("over", "Opens on top"))
"""The places of core.AREA_PLACES in the order they are shown, with their
names."""
SCREEN_TAGS = {"new": "New screen", "changed": "Changed screen"}
PART_FORMS = {
    "heading": "{}", "text": "{}", "field": "{} [________]", "choice": "( ) {}",
    "button": "[ {} ]", "link": "{} >", "list": "List: {}", "table": "Table: {}",
    "image": "Picture: {}"}
"""How a part reads in text. The page draws a box of its own for each kind."""
PART_WORDS = {"list": "List", "table": "Table", "image": "Picture"}
"""What the page writes before a label whose box alone does not say what it is."""
DRAWING_APPROVE = "The build starts from this drawing."
DRAWING_NOTES = {
    "open": "Answer the questions on this item first. Then you can approve this drawing or ask "
            "for changes.",
    "review": "Settle the suggestion on this item first. Then you can approve this drawing or "
              "ask for changes.",
    "approved": "You approved this drawing. The build follows it.",
    "closed": "This item is closed, so nothing is asked of you about its drawing.",
    "elsewhere": "Nobody approved this drawing, and nothing is asked of you about it now.",
    "mock": "You asked for a mock page of this drawing. The drawing comes back to you when it is "
            "made, or when it could not be made."}
MOCK_TEXTS = {
    "offer": "A mock page shows how this could look. It is made only when you ask, and the "
             "drawing then comes back to you as it is.",
    "ready": "The mock page you asked for is ready. It only guides how the result looks: what "
             "you approve is the drawing.",
    "failed": "The mock page could not be made. The drawing is as it was.",
    "gone": "The mock page is gone. One is kept for about a week, and only on the computer that "
            "made it."}
"""What a drawing's card says of its mock page, by factory_wireframe.mock_shown.
"About a week" is factory.RUN_DIR_DAYS; a test keeps the two together."""
MOCK_AGAIN = "You can ask for one again."
MOCK_OPEN = "Open it in the Decisions tab."
MOCK_NOT_SERVED = ("This mock page cannot be shown. It is gone, or it was made on another "
                   "computer.")
MOCK_NEWS = {"made": "the mock page you asked for is ready, in the Decisions tab.",
             "failed": "the mock page you asked for could not be made. The drawing still waits "
                       "for you."}
"""What Telegram says when the drawing is back, after the item's name."""
MOCK_NEWS_SHORT = {"made": "A mock page is ready on {item}.",
                   "failed": "A mock page could not be made on {item}."}
MOCK_GUIDED = "A mock page guided the look of this build."
"""The pull request's one line on it. Nothing of the page itself leaves the computer."""
MOCK_REFUSED = {
    "off": "drawings are switched off in this project (stages.wireframe.mode), so nobody would "
           "make a mock page: nothing was changed",
    "there": "{item} has a mock page of this drawing already: open it in the Decisions tab",
    "waits": "{item} is waiting for its mock page: answer the drawing when that is done, or take "
             "it back without one: factory set-stage <path> {typed} decide"}
"""What is said to a request, or to an answer, that a mock page rules out."""
MOCK_PAUSED = ("{item} waits for a mock page, but drawings are switched off "
               "(stages.wireframe.mode); switch them on, or go back to its drawing: factory "
               "set-stage {path} {typed} decide")
MOCK_IDLE = ("You asked for a mock page of this drawing. The factory is not running now, so "
             "nobody is making it. To have the drawing back without one: factory set-stage {path} "
             "{typed} decide")
"""What the card says in place of DRAWING_NOTES["mock"] while the factory is
stopped, switched off, or held until somebody resumes it."""
DRAWING_HEADS = {
    "actions": "What happens", "cases": "When it is empty or something goes wrong",
    "why": "Why it looks like this", "considered": "What else was considered",
    "asked": "What you asked for"}
NEW_MARK = "  NEW"


def _drawn_text(value, most) -> str:
    """`value` as one line of at most `most` characters, or "" when a reader
    would see nothing in it (_plain, the rule of the ask)."""
    text = store.one_line(value, most).strip()
    return text if _plain(text, most) else ""


def _drawn_part(part, changed=False) -> dict:
    """One part as it is shown, or {} for one with no label or no known kind.
    It is marked as new only on a changed screen (`changed`): on a new one
    the screen's own tag says it, whatever the record holds."""
    label, kind = _drawn_text(part.get("label"), core.PART_LABEL_MAX), part.get("kind")
    if not label or not isinstance(kind, str) or kind not in PART_FORMS:
        return {}
    return {"kind": kind, "label": label, "word": PART_WORDS.get(kind, ""),
            "new": changed and part.get("new") is True}


def _drawn_areas(stored, changed) -> tuple:
    """The areas in AREA_TITLES' order, each with its parts in rows, and what
    happens at each drawn part that says so, in the same order. A part with
    `beside` joins the row of the part before it; the first part of an area
    starts a row whatever it says. A main part that stands alone gets no
    title: there is nothing to tell it apart from."""
    found = _dicts(stored)
    out, actions = [], []
    for place, title in AREA_TITLES:
        rows = []
        for area in found:
            for part in _dicts(area.get("parts")) if area.get("place") == place else []:
                shown = _drawn_part(part, changed)
                if not shown:
                    continue
                does = _drawn_text(part.get("does"), core.PART_DOES_MAX)
                if does:
                    actions.append(f"{shown['label']}: {does}")
                if part.get("beside") is True and rows:
                    rows[-1].append(shown)
                else:
                    rows.append([shown])
        if rows:
            out.append({"place": place, "title": title, "rows": rows})
    if [area["place"] for area in out] == ["main"]:
        out[0]["title"] = ""
    return out, actions


def _drawn_screen(screen) -> dict:
    cases = []
    for case in _dicts(screen.get("states")):
        when = _drawn_text(case.get("when"), core.CASE_WHEN_MAX)
        shows = _drawn_text(case.get("shows"), core.CASE_SHOWS_MAX)
        if when and shows:
            cases.append(f"{when}: {shows}")
    reach = _drawn_text(screen.get("reach"), core.SCREEN_REACH_MAX)
    changed = screen.get("state") != "new"
    areas, actions = _drawn_areas(screen.get("areas"), changed)
    return {"title": _drawn_text(screen.get("name"), core.SCREEN_NAME_MAX) or "A screen",
            "tag": SCREEN_TAGS["changed" if changed else "new"],
            "reach": f"How to get there: {reach}" if reach else "",
            "areas": areas,
            "actionsHead": DRAWING_HEADS["actions"] if actions else "", "actions": actions,
            "casesHead": DRAWING_HEADS["cases"] if cases else "", "cases": cases,
            "file": _drawn_text(screen.get("file"), core.PATH_MAX)}


def mock_paused(item_id, path="<path>") -> str:
    """The sentence on an item that waits for a mock page while drawings are
    switched off. `path` is the backlog's as it is typed."""
    shown = store.one_line(item_id if isinstance(item_id, str) else str(item_id), 1000)
    return MOCK_PAUSED.format(item=shown, path=path, typed=shlex.quote(shown))


def mock_idle(item_id, path="<path>") -> str:
    """The sentence on an item that waits for a mock page while the factory
    does not run until somebody starts it again. `path` as in mock_paused."""
    shown = store.one_line(item_id if isinstance(item_id, str) else str(item_id), 1000)
    return MOCK_IDLE.format(path=path, typed=shlex.quote(shown))


def drawing_card(item, state, mock="", can_ask=False) -> dict:
    """The drawing on an item's row as it is shown, or None without one. All
    of it is cleaned here again (one line, no control character, within its
    limit): a row can arrive with a pull. `state` is what
    factory_wireframe.item_state says of the item; this module cannot ask, and it
    decides only whether the two answers are offered (`approve`) or a
    sentence stands in their place (`note`). `mock` and `can_ask` are what
    factory_wireframe.mock_shown says of its mock page: `mock` on the card is
    the sentence on it, `mockAsk` whether one can be asked for now, `mockOpen`
    whether there is one to open. "paused" and "idle" (one is awaited and
    nobody makes it) are said in the note, with the way back. Never raises."""
    record = _obj(item).get("wireframe")
    if not isinstance(record, dict):
        return None
    why = _drawn_text(record.get("why"), core.DRAWING_WHY_MAX)
    considered = _drawn_text(record.get("considered"), core.DRAWING_CONSIDERED_MAX)
    asked = [text for text in (_drawn_text(note.get("text"), core.DRAWING_NOTE_MAX)
                               for note in _dicts(record.get("asked")))
             if text][-core.DRAWING_NOTES_MAX:]
    said = MOCK_TEXTS.get(mock, "") if isinstance(mock, str) else ""
    can_ask = can_ask is True and bool(said) and mock != "ready"
    note = DRAWING_NOTES.get(state, "") if isinstance(state, str) else ""
    if state == "mock" and mock == "paused":
        note = mock_paused(item.get("id"))
    elif state == "mock" and mock == "idle":
        note = mock_idle(item.get("id"))
    return {"mock": f"{said} {MOCK_AGAIN}" if can_ask and mock != "offer" else said,
            "mockAsk": can_ask, "mockOpen": bool(said) and mock == "ready",
            "state": state if isinstance(state, str) else "",
            "round": record["round"] if _whole(record.get("round")) else 1,
            "headline": (_drawn_text(record.get("headline"), core.DRAWING_HEADLINE_MAX)
                         or "A drawing for this item"),
            "changes": _drawn_text(record.get("changes"), core.DRAWING_CHANGES_MAX),
            "note": note, "approve": DRAWING_APPROVE if state == "waits" else "",
            "screens": [_drawn_screen(screen) for screen in
                        _dicts(record.get("screens"))[:core.DRAWING_SCREENS_MAX]],
            "whyHead": DRAWING_HEADS["why"] if why else "", "why": why,
            "consideredHead": DRAWING_HEADS["considered"] if considered else "",
            "considered": considered,
            "askedHead": DRAWING_HEADS["asked"] if asked else "", "asked": asked}


def drawing_lines(card) -> list:
    """The card of drawing_card as [kind, text] pairs, for the command line:
    `head`, `says`; per screen `screen`, `reach`, then per area `area` (its
    title, when it has one) and a `row` for each row of parts, one area under
    the other, then `sub` with its `item` lines; then why, what else was
    considered and what the operator asked for; `detail`, the file of each
    screen that names one; `mock`, what there is to say of its mock page; and
    last `approve` or `note`. Never raises: what has a wrong shape is left
    out."""
    if not isinstance(card, dict):
        return []
    out = []

    def add(kind, text, before=""):
        if _text(text):
            out.append([kind, before + text])

    def listed(head, texts):
        texts = [t for t in texts if _text(t)] if isinstance(texts, list) else []
        if texts:
            add("sub", head)
            out.extend(["item", t] for t in texts)

    add("head", card.get("headline"))
    add("says", card.get("changes"))
    screens = _dicts(card.get("screens"))
    for n, screen in enumerate(screens, 1):
        tag = f" ({screen['tag']})" if _text(screen.get("tag")) else ""
        add("screen", (_text(screen.get("title")) or "A screen") + tag, f"{n}. ")
        add("reach", screen.get("reach"))
        for area in _dicts(screen.get("areas")):
            add("area", area.get("title"))
            for row in area["rows"] if isinstance(area.get("rows"), list) else []:
                parts = [PART_FORMS[part["kind"]].format(part["label"])
                         + (NEW_MARK if part.get("new") is True else "")
                         for part in _dicts(row)
                         if _text(part.get("label")) and isinstance(part.get("kind"), str)
                         and part["kind"] in PART_FORMS]
                add("row", "   ".join(parts))
        listed(screen.get("actionsHead"), screen.get("actions"))
        listed(screen.get("casesHead"), screen.get("cases"))
    for head, key in (("whyHead", "why"), ("consideredHead", "considered")):
        if _text(card.get(key)):
            add("sub", card.get(head))
            add("says", card[key])
    listed(card.get("askedHead"), card.get("asked"))
    for screen in screens:
        add("detail", screen.get("file"), f"{_text(screen.get('title')) or 'A screen'}: ")
    add("mock", card.get("mock"))
    if card.get("mockOpen") is True:
        add("mock", MOCK_OPEN)
    add("approve", card.get("approve"), "If you approve it: ")
    add("note", card.get("note"))
    return out


# -------------------------------------------------------- the review card ----

ID_SHOWN = 20                   # characters of an item's id in a sentence
PARTS_MIN, PARTS_MAX = 2, 5     # what factory_stages asks of a split; a test keeps them equal
PART_TEXTS = {"name": 200, "description": 2000}     # a part's two texts and their limits, likewise

CARDS = {
    "groom-report": {
        "headline": "The factory suggests changes to this item and has not made them",
        "accept": "The changes below are made to {id}, and it goes on to be built the way you "
                  "choose."},
    "groom-pending": {
        "headline": "The factory suggests changes to this item that need your go-ahead",
        "accept": "The changes below are made to {id}, and it goes on to be built the way you "
                  "choose."},
    "groom-done": {
        "headline": "The factory thinks this is already built",
        "accept": "{id} is closed as already done. Nothing is built."},
    "groom-retire": {
        "headline": "The factory suggests dropping this item",
        "accept": "{id} is closed. Nothing is built."},
    "groom-split": {
        "headline": "The factory suggests splitting this into {n} items",
        "accept": "{id} is closed and {n} new items take its place, with its priority and what "
                  "it depends on."},
    "groom-merge": {
        "headline": "The factory thinks this repeats {target}",
        "accept": "{id} is closed and noted on {target}. Items that depend on {id} will depend "
                  "on {target}."},
    "triage-report": {
        "headline": "The factory has looked at this item and waits for your go-ahead",
        "accept": "{id} goes on to be built the way you choose below."},
    "triage-not-evaluated": {
        "headline": "The factory could not work out how to handle this item",
        "accept": "{id} goes on to be built the way you choose below."},
    "triage-send-back": {
        "headline": "The factory thinks this item is not ready to be built yet",
        "accept": "{id} goes on to be built anyway, the way you choose below."},
    "triage-sent-back-again": {
        "headline": "The factory still thinks this item is not ready to be built",
        "accept": "{id} goes on to be built anyway, the way you choose below."},
    "too-many-questions": {
        "headline": "This item is too open to build: it would need more than five answers from "
                    "you",
        "accept": None},
    "build-blocked": {
        "headline": "Building this stopped on a question the factory could not settle",
        "accept": None},
}
"""A waiting card's words, one entry per reason a review record can hold. An
`accept` says what factory_intake._accept does for that reason's verdict,
and is None where it always refuses. The headline is code's and never the
model's: Accept acts on the verdict, not on a sentence."""

CARD_ORDER = ("too-many-questions", "build-blocked", "groom-done", "groom-retire", "groom-split",
              "groom-merge", "groom-report", "groom-pending", "triage-not-evaluated",
              "triage-sent-back-again", "triage-send-back", "triage-report")
"""The first of a card's reasons in this order gives the headline and the
"If you accept" sentence. The two that cannot be accepted come first. Then
the verdicts that end the item. Then the suggested changes, before anything
about how to build it: Accept makes those changes, and its sentence must
say so. `triage-report` is last and never a note, because it says no more
than that the card waits."""

CARD_UNKNOWN = "This item needs your decision before the factory goes on."
"""The headline of a card none of whose reasons is known (a row of a later
release)."""

CARD_NOTES = {
    "closed": "{id} is already marked {status} in the backlog, so there is nothing to accept. "
              "Remove it.",
    "split-flag": "This work was flagged as possibly hard to undo{cause}. Each new item carries a "
                  "note of that flag.",
    "merge-flag": "This work was flagged as possibly hard to undo{cause}. {target} gets a note of "
                  "that flag.",
    "refused-flag": "{id} cannot be accepted this way: it was flagged as possibly hard to "
                    "undo{cause}, and a flag on it cannot be passed on here. Send it back or "
                    "remove it.",
    "too-many-questions": "Send it back with a note that makes it specific, or remove it.",
    "build-blocked": "Send it back with a note that answers the question, or remove it.",
    "parts": "The suggested items cannot be used as they are. Send it back or remove it.",
    "changed": "{id} has changed since the factory looked at it. Have it looked at again, or "
               "remove it.",
    "changed-text": "{id} has changed since the factory looked at it, so the suggested name or "
                    "description cannot replace what is there now. Accept it without the changes, "
                    "have it looked at again, or remove it.",
    "no-basis": "The factory kept no record of what {id} said when it looked at it. Send it back "
                "or remove it.",
    "no-target": "The factory did not say which other item this repeats. Send it back or remove "
                 "it.",
    "target-gone": "{target} is not in the backlog. Send this item back to be looked at "
                   "again, or remove it.",
    "target-closed": "{target}{name} is {status}: it is no longer open. Send this item "
                     "back to be looked at again, or remove it.",
    "nothing": "There is nothing to accept for {id} yet. Send it back or remove it.",
    "no-plan": "The factory has not yet worked out how to build {id}. Send it back or remove it.",
}
"""What a card says beside its headline: the flag a split or a repeat passes
on, and each case code can see on the row in which Accept is refused."""

CARD_TARGET = "Merges into {target}{name} ({status})."
"""What a repeat's card says of the open item it repeats."""

OPEN_STATUSES = ("new", "pending")
"""The statuses of a target on which factory_intake._merge goes through (a
test keeps the two equal, because this module imports no other)."""

CLOSED = ("shipped", "discarded")
"""The statuses on which factory_intake.review refuses every action but
remove."""

_VERDICT_OF = {"groom-done": "done", "groom-retire": "retire", "groom-split": "split",
               "groom-merge": "merge"}


def _marks(obj, item_id) -> dict:
    """The marks of the card's sentences that code fills: {id}, {n}, {target}."""
    pending = _rec(_rec(obj, "groom"), "pending")
    parts, target = pending.get("parts"), pending.get("duplicateOf")
    usable = isinstance(parts, list) and PARTS_MIN <= len(parts) <= PARTS_MAX
    named = (isinstance(target, str) and core.ID_RE.fullmatch(target) and target != item_id)
    return {"id": _start(store.one_line(item_id, core.PATH_MAX), ID_SHOWN) or "this item",
            "n": len(parts) if usable else "several",
            "target": _start(target, ID_SHOWN) if named else "another item"}


def _said(template, marks, cause="") -> str:
    """One text of a card: its marks filled, the cause of a flag fitted to
    what the rest leaves, the first letter a capital, never over
    CARD_LINE_MAX."""
    def fit(room):
        return f" ({_cause(cause, room - 3)})" if cause and room > 20 else ""

    text = _start(_fill(template, CARD_LINE_MAX, "cause", fit, **marks), CARD_LINE_MAX)
    return text[:1].upper() + text[1:]


def _usable_parts(parts) -> bool:
    """Whether a split's parts have the shape factory_stages._parts_problems
    asks for. (Accept refuses one thing more: a part that says nothing
    outside a planted brief.)"""
    return (isinstance(parts, list) and PARTS_MIN <= len(parts) <= PARTS_MAX
            and all(isinstance(part, dict) and set(part) == set(PART_TEXTS)
                    and all(isinstance(part[key], str) and part[key].strip()
                            and len(part[key]) <= most for key, most in PART_TEXTS.items())
                    and "\n" not in part["name"] for part in parts))


def _target_marks(marks, target) -> dict:
    """`marks` with {name} and {status} of a repeat's target, as the caller
    found it."""
    name = _start(store.one_line(target.get("name"), core.PATH_MAX), NAME_SHOWN)
    return dict(marks, name=" " + name if name else "",
                status=store.one_line(target["status"], ID_SHOWN))


def _refused(item, reason, verdict, stale, target):
    """The key of CARD_NOTES that says why an Accept with the suggested
    changes is refused now, or None. In the order factory_intake.review,
    _accept, _split and _merge refuse in. A reason the card knows that names
    no verdict of its own goes with `stands` or `revise` only: under another
    one Accept would end or replace the item, which the sentence of that
    reason does not say."""
    obj = _obj(item)
    groom, pending = _rec(obj, "groom"), _rec(_rec(obj, "groom"), "pending")
    if item.get("status") in CLOSED:
        return "closed"
    if reason in ("too-many-questions", "build-blocked"):
        return reason
    if not groom or verdict not in core.GROOM_VERDICTS \
            or _VERDICT_OF.get(reason, verdict) != verdict \
            or (reason in CARDS and reason not in _VERDICT_OF
                and verdict not in ("stands", "revise")):
        return "nothing"
    if verdict == "split":
        if not _usable_parts(pending.get("parts")):
            return "parts"
        if not isinstance(groom.get("basis"), dict):
            return "no-basis"
        return "changed" if stale == "the item changed" else None
    if verdict == "merge":
        if _marks(obj, item.get("id"))["target"] == "another item":
            return "no-target"
        if target is False:
            return "target-gone"
        return "target-closed" if target and target["status"] not in OPEN_STATUSES else None
    if verdict in ("done", "retire"):
        return None
    if not isinstance(obj.get("triage"), dict):
        return "no-plan"
    changes = _rec(pending, "changes")
    # Stripped, as Accept compares them (factory_stages.effective_changes). The
    # brief block inside a description is not taken out here: a stated limit.
    rewrites = any(isinstance(changes.get(key), str)
                   and changes[key].strip() != str(item.get(key) or "").strip()
                   for key in ("name", "description"))
    if not rewrites:
        return None
    if not isinstance(groom.get("basis"), dict):
        return "no-basis"
    return "changed-text" if stale == "the item changed" else None


def card(item, plan=None, stale=None, target=None, held=True):
    """The words of an item's review card, or None when its row has no
    review record: {"headline", "proposes", "why", "accept", "notes",
    "offerAccept", "removeOnly", "target"}.

    `headline` is code's, from the first of the card's reasons in
    CARD_ORDER. `proposes` and `why` are what the groom wrote, and only
    under a headline that is about the groom's verdict. `accept` says what
    happens on Accept, None where it is refused; the last note then says
    why. `notes`: the headlines of the other reasons, the flag a split or a
    repeat passes on (`plan`, what factory_intake.one_click_plan gave), why
    Accept is refused. `stale` is factory_intake.stale's answer for the row.

    `offerAccept` and `removeOnly` are the card's buttons, which the tab only
    reads. `offerAccept`: whether there is an Accept button, so where
    `accept` is a sentence; where only the suggested name or description is
    refused, since Accept without the suggested changes goes through; and
    where no reason of the card is known to this release, since the server
    then decides, unless the card itself says why Accept is refused.
    `removeOnly`: the item is closed, and the server takes no action on it
    but remove.

    `target` is what the caller found in the backlog for the item a repeat
    names: {"id", "name", "status"}, False when the backlog holds no such
    item, or None when nobody looked, and then nothing is said or decided of
    it. A target that is gone or not open refuses the Accept, as
    factory_intake._merge does. The key `target` names an open one, and only
    where nothing on the row refuses the Accept (a flag that the plan cannot
    pass on is no such thing: the item would still merge into it).

    `held`: whether the operator merges what the factory proposed itself, as
    they do unless changes are merged by their risk.

    Pure and cheap (the tab asks for it on every refresh); never raises,
    because a row can arrive with a pull."""
    obj = _obj(item)
    review = obj.get("review")
    if not isinstance(review, dict):
        return None
    given = review.get("reasons")
    reasons = [r for r in CARD_ORDER if r in given] if isinstance(given, list) else []
    reason = reasons[0] if reasons else None
    marks = _marks(obj, item.get("id"))
    groom, plan = _rec(obj, "groom"), plan if isinstance(plan, dict) else {}
    verdict = groom.get("verdict") if isinstance(groom.get("verdict"), str) else None
    kept = {}
    if reason and reason.startswith("groom-"):
        kept = kept_groom(groom.get("ask"))[0] or {}
    notes = [_said(CARDS[other]["headline"], marks) for other in reasons[1:]
             if other != "triage-report"]
    # Anything else is as good as not looked.
    if target is not False and not (isinstance(target, dict)
                                    and isinstance(target.get("status"), str)):
        target = None
    refused = _refused(item, reason, verdict, stale, target)
    flag = _rec(plan, "door")
    # That a flag is passed on is said only of an Accept that can happen; that
    # it cannot be, also beside another reason, but not where "Send it back" is
    # no way out (a closed item) or there is no split or repeat to speak of.
    if flag and verdict in ("split", "merge") and (refused is None or (
            plan.get("refusal") and refused not in ("closed", "too-many-questions",
                                                    "build-blocked", "nothing"))):
        cause = store.one_line(flag.get("matched"), core.PATH_MAX + 100)
        name = "refused-flag" if plan.get("refusal") else f"{verdict}-flag"
        if plan.get("refusal") and plan.get("sentences"):
            # Of two flags one can be passed on and the other cannot, and the
            # plan names the first of them: whose cause it is cannot be told.
            cause = ""
        notes.append(_said(CARD_NOTES[name], marks, cause))
    if refused == "closed":
        marks = dict(marks, status=item["status"])
    elif refused == "target-closed":
        marks = _target_marks(marks, target)
    if refused is not None:
        notes.append(_said(CARD_NOTES[refused], marks))
    can = refused is None and not plan.get("refusal")
    accept = CARDS[reason]["accept"] if reason else None
    if refused in (None, "changed-text", "no-basis") and verdict in ("stands", "revise"):
        # Where the changes are refused the steps are added all the same (_accept).
        steps = factory_steps.kept(_rec(groom, "pending").get("steps"), item)[0]
        notes += step_lines(steps)
        if accept and can and any(step["when"] == "all" for step in steps):
            accept = STEPS["accept, all"]       # it is not built, whatever is chosen below
    # A rewrite alone is refused: the same button works without the changes.
    without = refused == "changed-text" or (refused == "no-basis" and verdict in ("stands", "revise"))
    offer = not plan.get("refusal") and (without or (can and (reason is None or accept is not None)))
    if held and offer and factory_noticed.proposed(item) and verdict not in (
            "done", "retire", "split", "merge"):
        notes.append(NOTICED["own, card"])
    merges = None
    if target and verdict == "merge" and refused is None:       # so it is open, and named
        merges = _said(CARD_TARGET, _target_marks(marks, target))
    return {"headline": _said(CARDS[reason]["headline"], marks) if reason else CARD_UNKNOWN,
            "proposes": kept.get("proposes"), "why": kept.get("why"),
            "accept": _said(accept, marks) if accept and can else None,
            "notes": notes, "offerAccept": offer, "removeOnly": refused == "closed",
            "target": merges}


# ------------------------------------------------------------ the alerts ----

ALERT_MAX = 500                 # characters of one alert
PROBE_HOLDS = ("limit", "login", "start", "service")
"""The holds the factory ends by itself (factory_governor.PROBE_HOLDS; a test
keeps the two equal, because this module imports no other)."""
NAME_SHOWN = 80                 # characters of an item's name in an alert, as on Telegram
FAMILIES = ("fable", "opus", "sonnet", "haiku")     # factory_governor.FAMILIES, likewise
REASONLESS = "no reason was recorded"
"""What stands where a record holds no reason."""

STAGE_WORDS = {
    "groom": "checking it against the code", "triage": "working out how to build it",
    "questions": "listing what needs an answer", "screen": "sorting its questions",
    "decide": "waiting for your answers", "build": "building it", "verify": "testing it",
    "review": "reviewing it", "merge": "merging it", "docs": "writing its documents",
    "prioritize": "putting the backlog in order",
    "wireframe": "drawing its screens", "note": "writing the weekly note",
}
"""A stage, or a job, as a person says it. A stage that is not here is
"working on it"."""
STAGE_NAMES = {"wireframe": "drawing"}
"""A stage whose name in code is not the word the operator reads."""


def stage_name(stage) -> str:
    """A stage's name in a line an operator reads ("now at drawing"). Every
    stage but those of STAGE_NAMES is called what it is in code. What a row
    holds can arrive with a pull, so it is made one plain line. Never
    raises."""
    return store.one_line(STAGE_NAMES.get(stage, stage) if isinstance(stage, str) else str(stage))


def run_name(stage, obj) -> str:
    """What a run of the stage makes for the item with this factory object, in
    the line that says it failed ("drawing failed"): the stage's name, but
    "mock page" for a drawing that waits for one. Never raises."""
    record = obj.get("wireframe") if stage == "wireframe" and isinstance(obj, dict) else None
    facts = record.get("mock") if isinstance(record, dict) else None
    asked = isinstance(facts, dict) and facts.get("state") == "asked"
    return "mock page" if asked else stage_name(stage)


def stage_since(obj) -> str:
    """Where an item is and since when, as a refusal says it: "drawing since
    2026-12-25T10:00:00Z". Both are read from the row, so each is one plain
    line, as in stage_name. Never raises."""
    obj = obj if isinstance(obj, dict) else {}
    since = store.one_line(obj.get("stageSince")) or "an unknown time"
    return f"{stage_name(obj.get('stage'))} since {since}"


NOT_NOW_WORDS = {"build": "Nothing is being built", "verify": "Nothing is being tested",
                 "review": "Nothing is being reviewed"}
BEHIND_WORDS = ("is {count} behind", "may be behind")
"""How far main is behind: with a count, and when git could not count."""
BY_WORDS = {"cli": "a command", "editor": "the Factory tab", "telegram": "a Telegram message",
            "file": "a stop file"}
"""Who set a stop, by the word the stop file holds (factory_store.stopped)."""

ALERTS = {
    "hold-login": "The factory has paused itself because it could not use its Claude login "
                  "({detail}). Nothing is built until it can. If you are logged out, run claude "
                  "and type /login.",
    "hold-limit": "The factory has paused itself because the plan's usage limit was reached.",
    "hold-start": "The factory has paused itself because it could not start Claude on this "
                  "computer ({detail}). If it keeps happening, run factory doctor.",
    "hold-service": "The factory has paused itself because it could not get an answer from "
                    "Claude's service ({detail}).",
    "hold-model": "The factory has paused itself because the model it is set to use{model} "
                  "cannot be used: {detail}. Choose another model in the settings, then run "
                  "factory resume.",
    "hold-api-billing": "The factory has paused itself because its work would be charged to an "
                        "API key and not to your plan. Nothing is built until that is fixed. "
                        "Then run factory resume.",
    "hold-overage": "The factory has paused itself because its work started to spend "
                    "extra-usage credits. Nothing is built until you have decided about that. "
                    "Then run factory resume.",
    "hold-connectors": "The factory has paused itself because a run loaded tools it was not "
                       "given: {detail}. Nothing is built until they are gone. Then run factory "
                       "resume.",
    "hold-unverified": "The factory has paused itself because it could not confirm that its last "
                       "run kept to its rules: {detail}. Nothing is built until you have "
                       "checked. Then run factory resume.",
    "hold-other": "The factory has paused itself: {detail}. Nothing is built until it is fixed. "
                  "Then run factory resume.",
    "parked": "{id}{name} has stopped: {doing} failed {times}. Last problem: {reason}. Send it "
              "back with a note, or take it out of the factory.",
    "parked-other": "{id}{name} has stopped: {reason}. Send it back with a note, or take it out of "
                    "the factory.",
    "commit": "The factory could not save its changes to git: {reason}. Nothing is lost; the "
              "changes wait until a commit works.",
    "merge": "The factory could not finish its work on pull requests: {reason}. It tries again "
             "by itself.",
    "deploy-failed": "{after} did not go live: {detail} failed on GitHub. The factory merges "
                     "nothing more until a later one succeeds or you tell it to go on, in the "
                     "Factory tab or with factory go-on. It goes on building.",
    "deploy-overdue": "{after} is not live yet: {detail} on GitHub has not ended for a long time. "
                      "The factory merges nothing more until it ends or you tell it to go on, in "
                      "the Factory tab or with factory go-on. It goes on building.",
    "not-now": "{opening} for now: {detail}. It starts again by itself once that is gone.",
    "main-behind": "Your copy of the main branch {behind} the remote copy, and the "
                   "factory could not bring it up to date: {reason}. Building does not wait for "
                   "this: it starts from the remote copy.",
    "stopped": "The factory is stopped: {by} stopped it. Nothing runs until you resume it.",
    "stopped-everywhere": "Every factory on this computer is stopped: {by} stopped them. Nothing "
                          "runs until you resume them.",
    "off": "The factory is switched off for this project. Nothing runs until it is switched on.",
}
"""Every standing state of the factory as one sentence or two: what is wrong,
and what the reader can do. What stands in a mark is a text code or a tool
wrote for another reader; it is shown as it is and shortened to fit."""

ALERT_CLAUSES = {
    "again": " It tries again by itself after {next}.",
    "item": " It happened while working on {item} with the model {model}. To try again now, "
            "run factory resume. If only that item keeps causing it, run factory leave {item} "
            "first, or choose another model for it.",
    "item, no model": " It happened while working on {item}.",
    "job": " It happened while {job} with the model {model}. To try again now, run factory "
           "resume. If only that keeps causing it, first set stages.{name}.mode to \"off\" in "
           "factory/config.json or change its model.",
    "model": " It happened with the model {model}. To try again now, run factory resume.",
    "login": " To check now, run factory doctor with --probe.",
}
"""What an alert for a pause the factory ends by itself adds, in this order:
when it tries again by itself, then how to try again now, then the way past
an item or a job that alone keeps causing it. The cause may be the whole
account, so leaving an item out is never said first. A pause raised on a
model may never end by itself, because only that model's answer ends it."""

ALERT_UNKNOWN = "Something about the factory needs a look. Run factory doctor."

_FAILED = re.compile(r"([a-z]+) failed (\d+) times: (.*)", re.S)    # factory.py, a parked row


def _model(value) -> str:
    """The model a pause names when it is one that could be asked (its name
    holds a known family), else "": what factory._known_model accepts."""
    known = isinstance(value, str) and any(name in value.lower() for name in FAMILIES)
    return _start(store.one_line(value, 1000), 60) if known else ""


def _when(value) -> str:
    """A stored time as a reader takes it in, in UTC as the Factory tab
    shows one; a text that is no time is shown as it is, "" for no text."""
    try:
        return store.parse_iso(value).strftime("%Y-%m-%d %H:%M UTC")
    except (TypeError, ValueError):
        return _start(store.one_line(value, 1000), 40)


def hold_facts(hold) -> dict:
    """The facts of a pause for `alert`, from its record in the state:
    {"detail", "model", "item", "job", "next", "leave"}. What raised it is
    said only for one the factory ends by itself and that names a model: the
    only one that taking the item out, or switching the job off, lets it get
    past. `job` is the daily job whose own run raised it."""
    hold = hold if isinstance(hold, dict) else {}
    ends = isinstance(hold.get("kind"), str) and hold["kind"] in PROBE_HOLDS
    model = _model(hold.get("model")) if ends or hold.get("kind") == "model" else ""
    item, stage = hold.get("item"), hold.get("stage")
    by_item = ends and bool(model) and isinstance(item, str) and bool(item)
    by_job = (ends and bool(model) and item is None and isinstance(stage, str) and bool(stage)
              and stage != "probe" and stage not in core.FACTORY_STAGES)
    return {"detail": hold.get("detail"), "model": model, "item": item if by_item else None,
            "job": stage if by_job else None, "next": hold.get("nextProbeAt") if ends else None,
            "leave": by_item}


def _hold_end(kind, facts) -> str:
    """The clauses of ALERT_CLAUSES a pause's alert ends with: none for one
    only the operator ends, whose own sentence says how."""
    if kind[len("hold-"):] not in PROBE_HOLDS:
        return ""
    model = _model(facts.get("model"))
    item = _start(store.one_line(facts.get("item"), core.PATH_MAX), ID_SHOWN)
    job = _start(store.one_line(facts.get("job"), core.PATH_MAX), ID_SHOWN)
    when, said = _when(facts.get("next")), ""
    if when:
        said += ALERT_CLAUSES["again"].format(next=when)
    if item and model and facts.get("leave") is True:
        said += ALERT_CLAUSES["item"].format(item=item, model=model)
    elif item:
        said += ALERT_CLAUSES["item, no model"].format(item=item)
    elif job and model:
        said += ALERT_CLAUSES["job"].format(job=STAGE_WORDS.get(job, "working on it"), name=job,
                                            model=model)
    elif model:
        said += ALERT_CLAUSES["model"].format(model=model)
    elif kind == "hold-login":
        said += ALERT_CLAUSES["login"]
    return said


def alert(kind, facts, most=ALERT_MAX) -> str:
    """One standing state in ready-made words, at most `most` characters.
    `kind` is a key of ALERTS, `facts` what its marks need; for `parked` and
    `parked-other` alike the reason decides which of the two is said. The
    text in a mark is what is shortened; at ALERT_MAX the way out that stands
    after it is always whole. A kind nobody knows (a state of a later
    release) sends the reader to doctor. Never raises."""
    facts = facts if isinstance(facts, dict) else {}
    found = None
    if kind == "parked" or kind == "parked-other":
        reason = facts.get("reason")
        found = _FAILED.fullmatch(reason) if isinstance(reason, str) else None
        kind = "parked" if found else "parked-other"
    if not (isinstance(kind, str) and kind in ALERTS):
        return ALERT_UNKNOWN
    marks = {}
    text = store.one_line(facts.get("detail") if kind.startswith(("hold-", "deploy-"))
                          or kind == "not-now" else facts.get("reason"), 1000).strip()
    if kind.startswith("deploy-"):
        item = _start(store.one_line(facts.get("item"), core.PATH_MAX), ID_SHOWN)
        marks["after"] = item or "The last change on the main branch"
    if kind.startswith("parked"):
        marks["id"] = _start(store.one_line(facts.get("id"), core.PATH_MAX), ID_SHOWN) or "An item"
        name = _start(store.one_line(facts.get("name"), 1000), NAME_SHOWN)
        marks["name"] = f" {name}" if name else ""      # as a person knows it: id and name
    if kind == "parked":
        times = int(found.group(2)[:9])
        marks["doing"] = STAGE_WORDS.get(found.group(1), "working on it")
        marks["times"] = "once" if times == 1 else f"{_number(times)} times"
        text = store.one_line(found.group(3), 1000).strip()     # "" reads as REASONLESS
    if kind == "not-now":
        stage = facts.get("stage")
        marks["opening"] = NOT_NOW_WORDS.get(stage if isinstance(stage, str) else None,
                                             "Nothing new is being started")
    if kind == "main-behind":
        count = facts.get("count")
        counted, uncounted = BEHIND_WORDS
        marks["behind"] = (counted.format(count=_count(count, "commit"))
                           if _whole(count) and count else uncounted)
    if kind.startswith("stopped"):
        by = _start(store.one_line(facts.get("by"), 1000), 40)
        marks["by"] = BY_WORDS.get(by, by) or "a stop file"
    template = ALERTS[kind]
    if kind.startswith("hold-"):
        model = _model(facts.get("model"))
        marks["model"] = f" ({model})" if model else ""
        marks["end"] = _hold_end(kind, facts)
        template += "{end}"
    mark = next((name for name in ("detail", "reason") if "{" + name + "}" in template), None)
    if text.endswith(".") and not text.endswith(CUT):
        text = text.rstrip(".")     # the sentence has its own full stop
    text = text or REASONLESS
    said = _start(_fill(template, most, mark, lambda room: _start(text, room), **marks), most)
    return said[:1].upper() + said[1:]


def standing(like, most=ALERT_MAX) -> list:
    """Every standing state of a status, as [{"kind", "key", "text", "item"}],
    in the order they are worth reading: switched off, stopped, paused, a
    commit that git refuses, the work on pull requests, a deploy that failed
    or does not end, main behind, what is set aside, and each item that has
    stopped.

    `like` is what factory.status returns, or the smaller record the notifier
    builds (factory_notify.status_like): only config, state, board and the
    two stops are read. `key` is Telegram's own for a state it sends, so its
    form never changes with the words. Never raises: what has a wrong shape
    is left out."""
    like = like if isinstance(like, dict) else {}
    cfg, state = _rec(like, "config"), _rec(like, "state")
    found = []

    def add(kind, key, facts, item=None):
        found.append({"kind": kind, "key": key, "text": alert(kind, facts, most), "item": item})

    if cfg.get("enabled") is False:
        add("off", "off", {})
    own, machine = _rec(like, "stopped"), _rec(like, "stoppedEverywhere")
    if own and own.get("everywhere") is not True:
        add("stopped", "stopped", own)
    if machine or own.get("everywhere") is True:
        add("stopped-everywhere", "stopped-everywhere", machine or own)
    hold = _rec(state, "hold")
    if hold:
        kind = hold.get("kind")
        name = f"hold-{kind}" if isinstance(kind, str) and f"hold-{kind}" in ALERTS else "hold-other"
        add(name, f"hold:{kind}:{hold.get('since')}", hold_facts(hold))
    for kind, name in (("commit", "commitFailed"), ("merge", "mergeError")):
        fault = _rec(state, name)
        if fault:
            since = fault.get("since") or (fault.get("at") if kind == "commit" else None)
            add(kind, f"{kind}:{since}" if since else kind, fault)
    deploy = _rec(state, "deploy")
    if deploy.get("state") in ("failed", "overdue"):
        ids = deploy.get("runs") if isinstance(deploy.get("runs"), list) else []
        kind = f"deploy-{deploy['state']}"
        add(kind, f"{kind}:{ids[0] if ids else deploy.get('since')}",
            {"item": deploy.get("item"), "detail": deploy.get("workflow")},
            deploy.get("item") if isinstance(deploy.get("item"), str) else None)
    behind = _rec(state, "mainBehind")
    if behind and _rec(cfg, "git").get("sync") not in (None, "off"):
        add("main-behind", "main-behind", {"count": behind.get("by"),
                                           "reason": behind.get("reason")})
    aside = _rec(state, "notNow")
    for stage in sorted(name for name in aside if isinstance(name, str)):
        if isinstance(aside[stage], dict):
            add("not-now", f"not-now:{stage}", {"stage": stage,
                                                "detail": aside[stage].get("detail")})
    for entry in _dicts(_rec(like, "board").get("parked")):
        item = entry.get("id") if isinstance(entry.get("id"), str) else None
        reason = entry.get("parkedReason")
        kind = "parked" if isinstance(reason, str) and _FAILED.fullmatch(reason) else "parked-other"
        add(kind, f"parked:{entry.get('id')}:{entry.get('stageSince')}",
            {"id": item, "name": entry.get("name"), "reason": reason}, item)
    return found


# --------------------------------------------------------- the weekly note ----
#
# What factory_note counts, in words. A sign is one kind of trouble with one
# cause; every number a reader sees is in a sentence of this section.

NOTE_LINE_MAX = 300             # a ready-made sentence of the note
NOTE_ITEMS_SHOWN = 5            # items named under a suggestion
NOTE_EXAMPLE_SHOWN = 120        # characters of one recorded problem in a sentence

SIGNS = {
    "failed": "Work was paid for or prepared and gave nothing that could be used: {example}.",
    "failed, no example": "Work was paid for or prepared and gave nothing that could be used.",
    "unseen": "The reviewer was not shown the whole change.",
    "sent-back:verify": "A finished change did not pass the project's own check \"{name}\", and "
                        "went back to be built again.",
    "sent-back:verify, no name": "A finished change did not pass the project's own checks, and "
                                 "went back to be built again.",
    "sent-back:review": "The reviewer sent a finished change back to be built again.",
    "sent-back:merge": "A finished change no longer fitted the main branch, and went back to be "
                       "built again.",
    "sent-back:blocked": "A build stopped because it needed an answer it did not have.",
    "sent-back": "A finished change went back to be built again.",
    "parked:verify": "The factory gave up on an item when its change did not pass the project's "
                     "own checks.",
    "parked:review": "The factory gave up on an item when the reviewer sent its change back.",
    "parked:merge": "The factory gave up on an item because of its pull request: it was closed, "
                    "or kept conflicting with the main branch.",
    "parked": "The factory gave up on an item.",
    "disagreed:card": "You sent back what the factory suggested for an item.",
    "disagreed:answer": "You gave another answer than the one the factory recommended.",
    "disagreed:assumption": "You corrected something the factory had taken for granted.",
    "disagreed:finished": "You sent a finished change back with a note.",
    "disagreed:drawing": "You asked for changes to a drawing.",
    "disagreed": "You decided otherwise than the factory suggested.",
    "yours": "A pull request came to you because {why}.",
    "chance": "You merged every recent pull request of the kind \"{name}\" as it was, and the "
              "settings still leave each of them to you.",
}
"""What a sign says happened, once: its kind, then the cause that has words
of its own. The count stands in the line under it."""

YOURS = {
    "route": "it was judged beforehand that you should decide",
    "risk": "its risk was rated above what the settings let the factory merge",
    "class": "it changes a part of the project the settings leave to you",
    "door": "it was flagged as possibly hard to undo",
    "tests-changed": "it changes tests that already existed",
    "escalated": "the review left something for a person to decide",
    "tried-to-push": "its build tried to push by itself and was stopped",
    "size": "it is larger than the settings let the factory merge",
    "verify": "the factory's own checks had not passed on it",
    "review": "it had no passing review",
    "tip-moved": "its branch no longer held the version that was reviewed",
    "branch-exists": "a branch with its name was already on GitHub",
    "repo-changed": "the project points at another repository now",
    "base-moved": "main had moved on since it was built",
    "checks-failed": "a check failed on GitHub",
    "checks-missing": "no check on GitHub had reported",
    "checks-unknown": "a check on GitHub gave a result the factory cannot read",
    "checks-timeout": "the checks on GitHub took longer than the factory waits",
    "taken-over": "someone changed it outside the factory",
    "refused": "GitHub refused the merge",
}
"""Why a pull request came to the operator, by the reasons of core.PR_REASONS
but `mode`: that the settings make every one of them theirs is never a sign
of its own (the sign `chance` speaks of that)."""

COST_WORDS = {
    "groom": "checking items against the code", "triage": "working out how to build them",
    "questions": "listing what needs an answer", "screen": "sorting those questions",
    "wireframe": "drawing screens", "build": "building", "review": "reviewing",
    "prioritize": "putting the backlog in order", "note": "writing the weekly note",
}
"""What a part of the work's cost was for. Anything else is "other work"."""


NOTE = {
    "title": "What keeps going wrong",
    "purpose": "Once a week the factory looks at what went wrong more than once in its work here, "
               "and writes down what could be changed. It changes nothing itself.",
    "first": "The first note can come on {day}. Nothing is written in a week in which nothing "
             "went wrong twice.",
    "first, now": "The first note is written the next time the factory runs. Nothing is written "
                  "when nothing went wrong twice.",
    "off": "The weekly note is switched off. To switch it on, set stages.note.mode to \"on\" in "
           "the factory's settings.",
    "asked": "A new note is written the next time the factory runs.",
    "asked, not running": "You asked for a new note. It is written once the factory is running "
                          "again.",
    "asked, used up": "You asked for a new note. Today's tries are used up, so it is written "
                      "tomorrow at the earliest.",
    "asked for": "A new note is asked for.",
    "gave-up": "The last try to write a note failed. The factory tries again next Monday, or sooner "
               "if you ask for one.",
    "damaged": "The note's file cannot be read. The next note starts it again, without what you "
               "added or turned down before.",
    "looked": "The factory looked on {day}. Nothing new went wrong twice, so there was nothing "
              "to write.",
    "written": "Written on {day}, about the work from {start} to {end}.",
    "quiet": "Nothing new went wrong twice, so there is nothing to suggest.",
    "none usable": "Something went wrong more than once, but no usable suggestion came of it.",
    "project": "About this project",
    "factory": "About the factory and its settings",
    "as item": "As a backlog item: {name}",
    "added": "This is {item} in the backlog now.",
    "added, closed": "This was added to the backlog as {item}, which is closed now.",
    "dismissed": "You said this is not worth it. It comes back only when it happens at least {n} "
                 "times.",
    "since": "It has not happened again since the factory was updated on {day} (to {version}), "
             "in {tries} tries, so an update may have fixed it.",
    "origin": "From the factory's weekly note of {day}. {line}",
    "copy": "{keeps}\n{do}\n{line}\nFrom the factory's weekly note of {day}.",
    "changed": "there is another note since you looked: look at it again",
    "no note": "there is no note to answer any more: look at it again",
    "unopened": "The note's file, {file} beside your backlog, cannot be opened. Check its "
                "permissions or move it away.",
    "settled": "this is settled already: it was added to the backlog as {item}, which is "
               "closed now",
    "no such": "the note holds no such suggestion",
    "not addable": "only a suggestion about this project can be added to its backlog",
    "is an item": "this is {item} in the backlog now: to turn it down, discard that item",
    "ready": "the factory's weekly note is ready, in the Factory tab.",
}
"""What is said about the weekly note itself."""


def long_day(day) -> str:
    """A date as a sentence writes it: "28 December 2026"."""
    return f"{day.day} {day:%B %Y}"


def sign_words(kind, cause, example="") -> str:
    """What the sign (`kind`, `cause`) says happened, as one sentence.
    `example` is one recorded problem, for a kind whose cause has no words.
    Never raises."""
    if not isinstance(kind, str):
        return ALERT_UNKNOWN
    base, _, name = cause.partition(":") if isinstance(cause, str) else ("", "", "")
    if kind == "yours":
        return SIGNS["yours"].format(why=YOURS.get(base, "of a reason the factory has no words for"))
    if kind == "chance":
        return SIGNS["chance"].format(name=store.one_line(cause, NOTE_ITEMS_SHOWN * 10))
    if kind == "failed":
        said = store.one_line(example, 2000).rstrip(".")
        if not said:
            return SIGNS["failed, no example"]
        return SIGNS["failed"].format(example=_start(said, NOTE_EXAMPLE_SHOWN)).replace(
            CUT + ".", CUT)
    if kind == "sent-back" and base == "verify":
        name = store.one_line(name, 100)
        return SIGNS["sent-back:verify" if name else "sent-back:verify, no name"].format(name=name)
    return SIGNS.get(f"{kind}:{base}") or SIGNS.get(kind) or ALERT_UNKNOWN


def _money(value) -> str:
    return f"${value:.2f}"


def _amount(value) -> bool:
    """Whether `value` is dollars a sentence can write: no bool, not below
    zero, finite and of a believable size."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) \
        and 0 <= value < 1_000_000_000


def _times(n) -> str:
    return "once" if n == 1 else "twice" if n == 2 else f"{_number(n)} times"


def sign_line(kind, count, items, cost=None, since=None) -> str:
    """The line under a suggestion: how often it happened, to which items,
    and what it cost when that is known. `items` are ids, most recent last.
    `since` ({"version", "day", "tries"}, or None): it has not come back since
    the factory was updated. Never raises for the first four."""
    count = count if _whole(count) else 0
    items = items if isinstance(items, (list, tuple)) else []
    names = [store.one_line(i, ID_SHOWN) for i in items if isinstance(i, str)][::-1]
    more = max(0, len(names) - NOTE_ITEMS_SHOWN)
    shown = names[:NOTE_ITEMS_SHOWN]
    if kind == "chance":
        said = f"{_number(count)} in a row"
    else:
        said = f"This happened {_times(count)}"
    if shown:
        listed = ", ".join(shown) if more or len(shown) == 1 else \
            ", ".join(shown[:-1]) + " and " + shown[-1]
        said += ", on " + listed + (f" and {_number(more)} more" if more else "")
    said += "."
    if _amount(cost) and cost >= 0.005:
        said += f" It cost {_money(cost)}."
    if since:
        said += " " + NOTE["since"].format(**since)
    return said


def _long(hours) -> str:
    return _count(hours, "hour") if hours < 48 else _count(hours // 24, "day")


def week_lines(figures) -> list:
    """The note's lines about the work, from factory_note.figures: what became
    of it, and what it cost and what waited longest. A figure that cannot be
    read is not spoken of, so there are two lines, one or none. Never raises."""
    f = figures if isinstance(figures, dict) else {}

    def n(key):
        return f[key] if _whole(f.get(key)) else None

    merged, yours = n("merged"), n("mergedByYou")
    first = []
    if merged == 0:
        first.append("Nothing was merged.")
    elif merged is not None:
        were = f"{_count(merged, 'change')} {'was' if merged == 1 else 'were'} merged"
        if yours is None:
            first.append(f"{were}.")
        elif yours >= merged:
            first.append(f"{were}, by you.")
        elif not yours:
            first.append(f"{were}, by the factory.")
        else:
            first.append(f"{were}: {yours} by you and {merged - yours} by the factory.")
    counts = [n(key) for key in ("sentBack", "parked", "failed", "disagreed")]
    sent, parked, failed, disagreed = counts
    parts = []
    if sent:
        parts.append(f"{_count(sent, 'change')} went back to be built again")
    if parked:
        parts.append(f"the factory gave up on {_count(parked, 'item')}")
    if failed:
        parts.append(f"{_count(failed, 'piece')} of work gave nothing that could be used")
    if disagreed:
        parts.append(f"{_times(disagreed)} you decided otherwise than the factory suggested")
    if parts:
        said = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
        first.append(said[0].upper() + said[1:] + ".")
    elif None not in counts:
        first.append("Nothing went back, failed or was given up on.")
    second = []
    cost, unknown = f.get("costUsd"), f.get("costUnknown") is True
    if _amount(cost):
        if cost < 0.005:
            if not unknown:
                second.append("The work cost nothing.")
        elif unknown:               # which part was largest is not known either
            second.append(f"The work cost at least {_money(cost)}.")
        else:
            said = f"The work cost {_money(cost)}"
            by = f.get("costBy")
            by = by if isinstance(by, list) else []
            top = by[0] if by else None             # the dearest comes first
            if isinstance(top, (list, tuple)) and len(top) == 2 and isinstance(top[0], str) \
                    and top[0] in COST_WORDS and _amount(top[1]):
                said += (f", all of it for {COST_WORDS[top[0]]}" if len(by) == 1 else
                         f", the largest part for {COST_WORDS[top[0]]} ({_money(top[1])})")
            second.append(said + ".")
    waited = f.get("waited")
    waited = waited if isinstance(waited, dict) else {}
    who = store.one_line(waited.get("item"), ID_SHOWN)
    if who and _whole(waited.get("hours")) and waited["hours"] >= 1:
        second.append(f"{who} waited longest for you: {_long(waited['hours'])}.")
    return [" ".join(line) for line in (first, second) if line]
