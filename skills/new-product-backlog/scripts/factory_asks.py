# skills/new-product-backlog/scripts/factory_asks.py
"""The words of the factory's asks: what the operator of a pull request is
told, and in which order.

A concern is one fact about a pull request its reader may need. `concerns`
finds the ones a row shows before the review (they are handed to it),
`outcomes` the ones the review itself raised, `late` the ones that came
after it. `ready` says any of them in a ready-made sentence: for a concern
the review wrote nothing about, for one that came later, and for every row
reviewed before 0.20.0.

The voice (docs/superpowers/specs/2026-12-25-factory-asks-design.md, "The
voice") binds every sentence here: everyday words, none of FACTORY_WORDS, a
file name only where the reader must open that file.

Nothing here decides anything. Who merges is factory_merge's, from the same
records; this module only says it. It runs no git, opens no file and takes
no lock, because the tab asks for every pull request on each refresh and
the review's `next` runs inside the backlog's write lock. A row can arrive
with a pull, so no function here raises on a row of any shape: what has the
wrong shape is left out. It imports core and factory_store only, so every
other factory module may import it."""
from __future__ import annotations

import re

import core
import factory_store as store

# ----------------------------------------------------------- the concerns ----

GIVEN = ("door", "tests-changed", "size", "tried-to-push", "withheld", "instructions",
         "unreviewed-end", "replayed")
"""Known when the review runs, and handed to it."""
OUTCOMES = ("escalated", "not-plain", "unfinished")
"""The review's own, which it knows without being told."""
LATE = ("verify", "review", "tip-moved", "branch-exists", "repo-changed", "base-moved",
        "checks-failed", "checks-missing", "checks-unknown", "checks-timeout", "taken-over",
        "refused")
"""Reasons of the pull-request record that no review was told about, in the
order of core.PR_REASONS."""
SETTINGS = ("mode", "route", "class")
"""Reasons that are the project's settings: never a point (STANDING)."""
FACTORY_WORDS = ("one-way door", "door", "route", "hands-off", "gate", "hold", "triage", "groom",
                 "screen", "stage", "class ")
"""What no ready-made sentence may say. The operator knows the product, not
the factory."""

TESTS_SHOWN = 5                 # changed tests named, then how many more
CHECKS_SHOWN = 3                # failed checks named (factory_merge.FAILED_SHOWN)
CHECK_SHOWN = 50                # characters of one name (factory_merge.FAILED_NAME_SHOWN)
CUT = "..."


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
    must be looked at, and a triage record alone is only good to know."""
    record = built.get("door")
    if isinstance(record, dict):
        found = {"inChange": True}
    elif built.get("instructions") and store.instruction_mode(cfg) != "edit":
        return {"name": "", "why": ", ".join(e["file"] for e in _edits(built)),
                "inChange": False, "instructionEdit": True}
    else:
        record = triage.get("door")
        if not isinstance(record, dict):
            return None
        found = {"inChange": False}
    return {"name": store.one_line(record.get("name"), store.DOOR_TEXT_MAX),
            "why": store.one_line(record.get("matched"), core.PATH_MAX + 100),
            **found, "instructionEdit": False}


def _size(built, cfg):
    """The facts of the `size` concern, or None: in force exactly when
    factory_merge.gates says `size`. That function cannot be asked from
    here, so its condition is written again; a test keeps the two equal."""
    files, lines, binary = built.get("files"), built.get("lines"), built.get("binary")
    max_files, max_lines = _limits(cfg)
    if (_whole(lines) and _whole(files) and _whole(binary) and binary == 0
            and lines <= max_lines and files <= max_files):
        return None
    return {"files": files if _whole(files) else None, "lines": lines if _whole(lines) else None,
            "binary": binary if _whole(binary) else None,
            "maxFiles": max_files, "maxLines": max_lines}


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
    what = _lines(reviewed.get("withheld") if withheld is None else withheld,
                  core.WITHHELD_TEXT_MAX)[:core.WITHHELD_MAX]
    if what:
        found["withheld"] = {"what": what}
    edits = _edits(built)
    if edits and store.instruction_mode(cfg) == "edit":
        found["instructions"] = {"files": edits}
    if built.get("method") == "full" and built.get("reviewedLast") is False:
        found["unreviewed-end"] = {}
    if built.get("replayed") is True:
        found["replayed"] = {}
    return [{"key": key, "facts": found[key]} for key in GIVEN if found.get(key) is not None]


def outcomes(reviewed) -> list:
    """The keys of OUTCOMES true of a reviewed record, or of a review's
    result (the same keys), in their order. Never raises."""
    if not isinstance(reviewed, dict):
        return []
    true = {"escalated": reviewed.get("verdict") == "escalate",
            "not-plain": isinstance(reviewed.get("notPlain"), list) and reviewed["notPlain"],
            "unfinished": isinstance(reviewed.get("unfinished"), list) and reviewed["unfinished"]}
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
        return bool(facts.get("inChange") or facts.get("instructionEdit"))
    if key == "tests-changed":
        return facts.get("baseTests") != "pass"
    return key in LATE or key in OUTCOMES or key in ("withheld", "tried-to-push")


def facts_for(key, item, cfg) -> dict:
    """The facts of a key of OUTCOMES or LATE, read from the row, as `ready`
    wants them: {} for a key whose sentence needs none. Never raises. (`cfg`
    is not read today: the signature is the one of `concerns`.)"""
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
        "level": "look", "title": "The branch no longer holds the commit that was reviewed.",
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
        "level": "look", "title": "The factory's own checks did not pass on this commit.",
        "text": "Do not merge it as it is."},
    "review": {
        "level": "look", "title": "This commit has no passing review.",
        "text": "Do not merge it as it is."},
    "withheld": {
        "level": "look", "title": "The reviewer was not shown the whole change.",
        "text": "Not shown: {what}. Read those parts yourself before you {verb}."},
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
    "tried-to-push": {
        "level": "look",
        "title": "The build tried to push its work by itself and was stopped.",
        "text": "A build should never do that. Read the change with extra care."},
    "door, in the change": {
        "level": "look", "title": "It changes something marked as hard to undo: {name}.",
        "text": "The change touches {why}. Read that part before you {verb}."},
    "door, in the change, no reason": {
        "level": "look", "title": "It changes something marked as hard to undo: {name}.",
        "text": "The change itself matched that flag. Read it before you {verb}."},
    "door, an instruction edit": {
        "level": "look", "title": "It edits {files}, and builds are no longer allowed to.",
        "text": "The project's setting changed after this was built. Read the added lines "
                "before you {verb}."},
    "door": {
        "level": "know",
        "title": "It was flagged as possibly hard to undo because of {why}.",
        "text": "The finished change touches none of the files that flag watches."},
    "door, no reason": {
        "level": "know", "title": "It was flagged as possibly hard to undo.",
        "text": "The finished change touches none of the files that flag watches."},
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
    "replayed": {
        "level": "know",
        "title": "This is an earlier build of the item, moved onto a newer main without "
                 "building again.",
        "text": ""},
}
"""The spec's table as data: one entry per concern, and one per variant of
its sentence (after the comma). `ready` picks the entry and fills the marks.
`title` holds at most core.ASK_TITLE_MAX characters and `text` at most
core.ASK_TEXT_MAX once filled: _fill shortens what stands in a mark, never
the sentence round it."""

UNVERIFIED = "Open what failed before you {verb}."
"""The text of checks-failed while the factory's own checks did not pass:
the table's first sentence would then be untrue."""
UNKNOWN = "Something about this pull request needs a look."

STANDING = {
    "mode": "Nothing here needs checking. You merge every change in this project yourself.",
    "route": "Nothing here needs checking. This item was set aside for you to merge when it was "
             "sorted.",
    "class": "Nothing here needs checking. It changes kinds of file you have not cleared the "
             "factory to merge alone.",
}
"""Why the decision is still the operator's when nothing needs a look: one
closing line for the first of SETTINGS on the record."""

AFTER_NOTES = "Add {notes} to {files} (the text is in the detail)."
"""The line after merging for the notes a build left for the project's
instruction files (build.docNotes)."""

_CARRIED = re.compile(r"carried from (\S+) by a merge: (.*)")    # factory_intake._door_onto


def _count(n, one) -> str:
    """`n` things in words: "1 file", "2 files"."""
    return f"{n} {one}" if n == 1 else f"{n} {one}s"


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


def _end(path, room) -> str:
    """`path`, or CUT and the end of it: the file's name is what tells a
    reader which file it is."""
    if len(path) <= room:
        return path
    return CUT + path[len(path) - max(0, room - len(CUT)):] if room > len(CUT) else CUT[:room]


def _listed(names, room, more=0, between=", ") -> str:
    """`names` in a row, then "and N more" for the `more` not among them:
    as many as fit in `room` characters, the first one always, cut to its
    end when it is too long alone."""
    for shown in range(len(names), 0, -1):
        rest = more + len(names) - shown
        said = between.join(names[:shown]) + (f" and {rest} more" if rest else "")
        if len(said) <= room:
            return said
    if not names:
        return ""
    rest = more + len(names) - 1
    tail = f" and {rest} more" if rest else ""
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
        origin, why = f", carried over from {found.group(1)}", found.group(2)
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
        what = [said.rstrip(".") for said in _lines(facts.get("what"), core.WITHHELD_TEXT_MAX)]
        return ("withheld", {}, "what",
                lambda room: _listed(what, room, between="; ") or "parts of it")
    if key == "escalated":
        if not text("reason"):
            return "escalated, no reason", {}, None, None
        return "escalated", {}, "reason", lambda room: _start(text("reason"), room)
    if key == "not-plain":
        name = "not-plain, several" if whole("count") > 1 else "not-plain"
        return (name, {"n": whole("count")}, "file",
                lambda room: _end(text("file") or "an instruction file", room))
    if key == "unfinished":
        if not text("first"):
            return "unfinished, no text", {}, None, None
        return "unfinished", {}, "first", lambda room: _start(text("first"), room)
    if key == "door":
        why = text("why")
        if facts.get("instructionEdit"):
            files = _lines(str(facts.get("why") or "").split(", "), core.PATH_MAX)
            return ("door, an instruction edit", {}, "files",
                    lambda room: _listed(files, room) or "an instruction file")
        if facts.get("inChange"):
            named = text("name") or "no name was recorded"
            # Two long marks, one in the title and one in the text: the name is cut here.
            marks = {"name": _start(named, core.ASK_TITLE_MAX // 2)}
            if not why:
                return "door, in the change, no reason", marks, None, None
            return "door, in the change", marks, "why", lambda room: _cause(why, room)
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
                 "deleted": sum(e["deleted"] for e in edits)}
        return ("instructions", marks, "files",
                lambda room: _listed([e["file"] for e in edits], room) or "an instruction file")
    return (key, {}, None, None) if key in SENTENCES and "," not in key else None


def ready(key, facts, verb) -> dict:
    """The ready-made point for one concern: {"about", "level", "title",
    "text", "by": "code"}, `text` "" where the table has none. `verb` is
    "merge" or "push", what the reader is about to do. A key the table does
    not know (a reason of a later release) is a general look. Never raises."""
    facts = facts if isinstance(facts, dict) else {}
    verb = "push" if verb == "push" else "merge"
    found = _sentence(key, facts) if isinstance(key, str) else None
    if found is None:
        return {"about": key, "level": "look", "title": UNKNOWN, "text": "", "by": "code"}
    name, marks, mark, fit = found
    entry = SENTENCES[name]
    text = entry["text"]
    if key == "checks-failed" and facts.get("verified") is False:
        text = UNVERIFIED
    return {"about": key,
            "level": "look" if always_look(key, facts) else entry["level"],
            "title": _fill(entry["title"], core.ASK_TITLE_MAX, mark, fit, verb=verb, **marks),
            "text": _fill(text, core.ASK_TEXT_MAX, mark, fit, verb=verb, **marks),
            "by": "code"}
