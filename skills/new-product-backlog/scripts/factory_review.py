# skills/new-product-backlog/scripts/factory_review.py
"""The review stage: a second, read-only run reads the built commit against
the backlog item and gives a verdict. Pure stdlib. Code checks the verdict
and decides the next stage.

  prepare   (code, before the run) a row with no build head or no passing
            verify record for that head is a failed attempt, and so is an
            item branch in the main repository that is missing or not at
            the head (factory_verify.branch_at). A work root or a temporary
            root that cannot be used refuses the tick ("workspace", never an
            attempt). Then the project's settings are read at the head, in
            the main repository, by the build's own check
            (factory_build.settings_problem): the run loads the checkout's
            project settings and CLAUDE.md, so settings it cannot run beside
            are a failed attempt. The build's checks should have refused
            such a commit already (.claude is protected in both modes of
            stages.build.instructions, and CLAUDE.md but for an allowed
            edit): this is the second lock. So is the next: a
            change to a file the project's instructions import at the base,
            to a folder above one, or one that appears at the head
            (factory_build.imports_problem, which asks ctx["check"] between
            its git reads) is a failed attempt; an allowed instruction
            edit (factory_build.instruction_edits: none in the mode
            `notes`) is not refused there for being an imported path. A
            file the row's build record names as an instruction edit that
            is no allowed edit now is a failed attempt too (EDITS_GONE):
            the run would not be asked about it. Then
            what the reviewer is shown (change_view, git in the main
            repository, the allowed instruction edits first),
            and a new checkout of the head (factory_workspace.new_pass,
            under the token the spec chose), made every time, so the run
            reads exactly the commit and nothing a verification command
            left behind: new_pass removes every earlier pass of the item
            first, verify's included. In that checkout every changed
            instruction file is made what it was at the base (put_back, in
            every mode, before anything else is written there): the run
            loads the checkout's CLAUDE.md and AGENTS.md as its own
            instructions, so the build's edit of one reaches it in the diff
            and not as an instruction. That goes by name: an instruction
            file that is a link at the base, and .claude/rules, rest on the
            build's validate. A put-back
            that fails refuses the tick ("workspace"); a head whose shape
            refuses it is a failed attempt. Last, code writes the diff to
            <checkout>/.factory/diff.patch (a file, with real line breaks)
            and the stage's facts (FACTS_FILE: the model, the commits, the
            file list, the allowed instruction edits and what was
            withheld) to the run folder;
  spec      the run, built with stage_spec (Read,Grep,Glob, no skills,
            structured): stages.review's limits, the model review_model
            picks, the new checkout as its working folder and a copy of
            input.json at <checkout>/.factory/input.json (.factory/ is
            excluded from the checkout's git status);
  input     the item, its decisions and assumptions, the build's summary,
            choices and flags, the verification results, the changed files
            (at most FILES_MAX, each saying how it is shown), the allowed
            instruction edits (instructionEdits), diffFile and diffOmitted,
            read from the facts prepare wrote; the drawing the operator
            approved (wireframe), whether the run is asked about screens
            (asksScreens) and what the operator wrote after they approved
            it (operatorNotes);
  validate  the result's shape, every text within its limit and on one
            plain line, `changes` with a blocker, something unfinished, a
            line that is not plain or a real difference from the drawing,
            `pass` with none of these and no criterion not-met, a finding's
            line from 1 to LINE_NUMBER_MAX, and its file a normal repository
            path that is a file in the head's tree or one the build deleted
            (checked with git in the main repository, never opened); with
            allowed instruction edits in the facts, `notPlain` is required
            (each added instruction line that is not a plain fact, an empty
            list for none), each entry's file one of the edits' files, and a
            `pass` beside an entry is refused; with none, `notPlain` must
            be left out or empty; `screens` (what the change does to
            screens) is required while the project uses drawings, and
            `offDrawing` (how it differs from the drawing the operator
            approved) when the item has one, both as prepare found it, and
            neither is read where it was not asked for;
  next      (inside the write lock: no git, no slow work) the reviewed
            record, with the model the run used, what it was not shown
            (`withheld`), `notPlain` and `offDrawing` when they have
            entries and `undrawn` for a new screen no drawing was approved
            for (a person then merges: person_merges), and, for `pass` and
            `escalate`, what is well formed of the `ask` the run wrote for
            the person who decides (factory_asks.kept: a bad part is left
            out, and never costs the review); `pass` and `escalate` go to
            merge with a pull-request record (factory_merge.first_record),
            `changes` back to build with the findings as evidence
            (factory_build.back), or parks a return past the rework limit.

What the reviewer was not shown was not reviewed. Code, not the model, draws
the conclusion: a `pass` with anything withheld keeps its verdict on the
record, gains `withheld`, and person_merges says a person must merge it (the
`reviewed` event carries "escalated"). `escalate` means the same.

No command of any kind runs in the review's checkout: no set-up, no
verification command, and the run's own tools only read. After new_pass
returns, the launcher runs no git with the checkout as its repository; every
git call of this stage (the settings, the imports, the diff, the file list,
the base's instruction files, the checks of the findings) runs in the main
repository on the commits; the diff reaches the checkout as a file code
writes, and so does each instruction file put back. The pass's home
and temporary folder are unused.

Registered as factory_stages.STAGES["review"] when this module loads, which
factory_stages does at its end. This module must not import factory.py at
load; prepare takes NotNow from it at call time.
"""
from __future__ import annotations

import copy
import json
import os
import re
import shutil
import stat
import time
from pathlib import Path

import compat
import core
import factory_steps
import factory_store as store
import factory_stages as stages     # first of the factory's modules: it loads the rest in order
import factory_asks as asks
import factory_build as build
import factory_events as events
import factory_exec as fexec
import factory_git as fgit
import factory_noticed as noticed
import factory_risk as risk
import factory_governor as governor
import factory_verify as verify
import factory_workspace as ws

INPUT_COPY = store.INPUT_COPY       # (".factory", "input.json") inside the checkout
CHECKOUT_SECONDS = 900              # prepare's checkout, all its git calls together
DETAIL_MAX = 600                    # a settings problem, as the attempt's error
LEFTOVERS_MAX = 20
_HEX40 = re.compile(r"[0-9a-f]{40}")

FACTS_FILE = "review.json"          # in the run folder: what prepare found, for input and next
DIFF_NAME = "diff.patch"
DIFF_FILE = f"{INPUT_COPY[0]}/{DIFF_NAME}"      # as input.json names it, from the checkout
DIFF_BUDGET = core.REVIEW_DIFF_MAX  # characters of diff, all files together
LINE_MAX = 2000                     # one line of diff.patch: Read cuts a longer one
LONGEST_LINE = 20_000               # a diff line longer than this is cut here
FILES_MAX = 500                     # changed files listed and diffed
DIFF_SECONDS = 300                  # every file's diff together
MARK_LINE_MAX = 400                 # one mark line, its line break included
MARKS_RESERVE = 2 * MARK_LINE_MAX   # kept in the budget for change_view's last two lines
LINE_NUMBER_MAX = 10_000_000        # a finding's line
BUILD_FACTS_MAX = 1024 * 1024       # bytes of a build run's build.json read for its surfaces
PUT_BACK_MAX = 4 * 1024 * 1024      # bytes of one instruction file read from the base
_FOLDER = os.O_RDONLY | compat.O_DIRECTORY | compat.O_NOFOLLOW      # a real folder, never a link to one
NOT_PUT_BACK = "the base's instruction files could not be put back into the review's checkout: "
NO_FOLDER = ("the build's head cannot be reviewed: {folder} is not a folder there, so the "
             "base's {path} cannot be put back")
IS_FOLDER = ("the build's head cannot be reviewed: {path} is a folder there, so the base's "
             "file of that name cannot be put back")
TOO_LARGE = ("the build's head cannot be reviewed: {path} at the base is larger than {most} "
             "bytes, so it cannot be put back")
EDITS_GONE = ("the build record names instruction files the review does not find as allowed "
              "edits now ({names}): stages.build.instructions or the protected list changed "
              "since the build, or git could not answer. Set the setting back, or build the "
              "item again: factory set-stage <path> <id> build")
MARK = "# withheld: "
"""The start of every line of the launcher's own in diff.patch. No line of a
git diff starts with "#" (a diff line starts with " ", "+", "-", "\\", "@@"
or a header word), so a mark cannot be confused with the diff, and nothing
in the diff can pass for a mark."""
MORE = "# continued: "
"""The start of every line of diff.patch that goes on with the diff line above
it (factory_git.in_pieces). As MARK, nothing in the diff can pass for it."""
SHOWN = ("full", "cut", "omitted", "binary")


# ------------------------------------------------------------------ the model ----

def review_model(item, cfg) -> str:
    """stages.review.modelAfterOpus when the build ran on a model of the opus
    family, else stages.review.model. Setting the first to opus switches the
    difference off."""
    settings = cfg["stages"]["review"]
    record = (item.get("factory") or {}).get("build")
    model = record.get("model") if isinstance(record, dict) else None
    if isinstance(model, str) and governor.family(model) == "opus":
        return settings["modelAfterOpus"]
    return settings["model"]


# ----------------------------------------------------------------- the schema ----

def _text(most: int) -> dict:
    return {"type": "string", "minLength": 1, "maxLength": most}


def _object(properties: dict, required: list) -> dict:
    return {"type": "object", "additionalProperties": False, "required": required,
            "properties": properties}


REVIEW_SCHEMA = _object({
    "verdict": {"type": "string", "enum": list(core.REVIEW_VERDICTS)},
    "acceptance": {"type": "array", "maxItems": core.CRITERIA_MAX, "items": _object(
        {"criterion": _text(core.CRITERION_MAX),
         "status": {"type": "string", "enum": list(core.ACCEPTANCE)},
         "where": _text(core.WHERE_MAX)}, ["criterion", "status", "where"])},
    "findings": {"type": "array", "maxItems": core.FINDINGS_MAX, "items": _object(
        {"severity": {"type": "string", "enum": list(core.SEVERITIES)},
         "file": _text(core.PATH_MAX),
         "line": {"type": "integer", "minimum": 1, "maximum": LINE_NUMBER_MAX},
         "text": _text(core.FINDING_TEXT_MAX)}, ["severity", "file", "text"])},
    "unfinished": {"type": "array", "maxItems": core.UNFINISHED_MAX,
                   "items": _text(core.UNFINISHED_TEXT_MAX)},
    "notPlain": {"type": "array", "maxItems": core.NOT_PLAIN_MAX, "items": _object(
        {"file": _text(core.PATH_MAX), "text": _text(core.NOT_PLAIN_TEXT_MAX),
         "why": _text(core.NOT_PLAIN_WHY_MAX)}, ["file", "text", "why"])},
    "screens": {"type": "string", "enum": list(core.SCREEN_CHANGES)},
    "offDrawing": {"type": "array", "items": _object(
        {"what": {"type": "string", "minLength": 1}, "why": {"type": "string", "minLength": 1},
         "real": {"type": "boolean"}}, ["what", "why", "real"])},
    "reason": _text(core.REVIEWED_REASON_MAX),
    "ask": {"type": "object", "properties": {
        "changed": {"type": "string"},
        "points": {"type": "array", "items": {"type": "object", "properties": {
            "about": {"type": "string"}, "level": {"type": "string"},
            "title": {"type": "string"}, "text": {"type": "string"}}}},
        "after": {"type": "array", "items": {"type": "string"}}}},
}, ["verdict", "reason"])
"""The review result, as the run's --json-schema. Every rule, and every rule
a schema cannot say, is checked again in review_validate, but for `ask`:
that is words for the operator. Its schema gives the shape and no limit,
because the CLI is handed this schema and its structured-output tool refuses
a result that breaks a limit of it (measured on 2026-12-25, Claude Code
2.1.327): the model tries again, and the run can end with no result. A
sentence that is too long must never cost a paid review. The prompt says
every limit, and factory_asks.kept bounds and filters what comes back.
`offDrawing` names no length and no count for the same reason: _off_kept
bounds it, and drops no fact that something differs."""

ASK_ROOM = 4 * 1024
"""Bytes of the row's bound (core.FACTORY_MAX_BYTES) an ask must leave free
for what the merge step writes later. An ask that would not is not stored:
a review that fits the row without one must not fail for one."""

CRITERION_KEYS = ("criterion", "status", "where")
FINDING_KEYS = ("severity", "file", "text")
FINDING_OPTIONAL = ("line",)
NOT_PLAIN_KEYS = ("file", "text", "why")
NOT_PLAIN_REQUIRED = ("notPlain: is required, because the change edits an instruction file: an "
                      "empty list says every added line is plain")
NOT_PLAIN_REFUSED = "notPlain: must be left out or empty: the change edits no instruction file"
SCREENS_REQUIRED = ("screens: is required: none, small or new, for what the finished change does "
                    "to screens")
OFF_KEYS = ("what", "why", "real")
OFF_REQUIRED = ("offDrawing: is required, because the item has an approved drawing: an empty list "
                "says the change matches it")


# ------------------------------------------------------------------- the row ----

def _records(item):
    """(build record, head, base) of the row, or core.BacklogError when the
    row has no build head or base."""
    record = (item.get("factory") or {}).get("build")
    record = record if isinstance(record, dict) else {}
    head, base = record.get("head"), record.get("base")
    if not (isinstance(head, str) and _HEX40.fullmatch(head)):
        raise core.BacklogError("the row has no build head: nothing to review")
    if not (isinstance(base, str) and _HEX40.fullmatch(base)):
        raise core.BacklogError("the row has no build base: nothing to review")
    return record, head, base


def _verified(item, head) -> dict:
    """The row's verify record, which must have passed on `head`; else
    core.BacklogError."""
    record = (item.get("factory") or {}).get("verify")
    if not isinstance(record, dict):
        raise core.BacklogError("the row has no verify record: the build was not verified")
    if record.get("head") != head:
        raise core.BacklogError("the verify record is for another commit than the build's head")
    if record.get("passed") is not True:
        raise core.BacklogError("the verify record did not pass")
    return record


# ------------------------------------------------------------------- the spec ----

def review_spec(item, cfg, result_path, ctx) -> dict:
    """The run, in a new checkout: a fresh token (factory_workspace.new_token)
    names <item>/verify/<token>/checkout, which prepare makes. The engine asks
    the spec once per run, so every run gets its own checkout. Read-only and
    structured (stage_spec, which refuses a change of tools or noSkills).
    The prompt names input.json's copy and the diff file by their paths.

    The prompt is filled for the instruction files' mode (stages.filled,
    store.instruction_mode): in `edit` the text asks for `notPlain` and says
    what the working folder holds; in `notes` it says nothing of either.
    The schema is one for both modes: review_validate refuses a `notPlain`
    with entries where no instruction file was edited."""
    checkout = os.path.realpath(
        ws.pass_paths(ctx["backlog_path"], item["id"], ws.new_token())["checkout"])
    copy_path = os.path.join(checkout, *INPUT_COPY)
    mode = store.instruction_mode(cfg)
    text = (stages.filled("review", mode, store.noticed_on(cfg), store.steps_on(cfg),
                          risk=risk.asked(cfg))
            .replace("{input}", copy_path)
            .replace("{diff}", os.path.join(checkout, *DIFF_FILE.split("/"))))
    return stages.stage_spec(cfg, "review", text,
                             jsonSchema=risk.schema(noticed.schema(REVIEW_SCHEMA, cfg), cfg),
                             model=review_model(item, cfg), cwd=checkout, inputCopy=copy_path)


def _pass_token(backlog, item_id, spec) -> str:
    """The token the spec chose (its working folder is
    <item>/verify/<token>/checkout). ValueError when the spec names no such
    folder: an engine that changed what it hands prepare, never the item."""
    wanted = (spec or {}).get("cwd")
    if not isinstance(wanted, str):
        raise ValueError("the spec names no working folder for the review")
    token = ws.check_token(Path(wanted).parent.name)
    if os.path.realpath(ws.pass_paths(backlog, item_id, token)["checkout"]) \
            != os.path.realpath(wanted):
        raise ValueError("the spec's working folder is not one of this item's checkouts")
    return token


# ------------------------------------------------------- what the run is shown ----

def _named(paths) -> str:
    return ", ".join(fgit.plain_text(path) for path in paths)


def _reason(text) -> str:
    return fgit.clean(text, core.WITHHELD_TEXT_MAX)


_ESCAPES = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}


def _unquoted(name) -> str:
    """A name as git prints it in a diff's header, its C-style quoting
    (core.quotePath) undone: the bytes it names, read as UTF-8 with each
    byte that is not one a replacement character, as factory_git reads a
    name. A name that is not quoted is returned as it is."""
    if not (len(name) >= 2 and name.startswith('"') and name.endswith('"')):
        return name
    body, out, i = name[1:-1], bytearray(), 0
    while i < len(body):
        c = body[i]
        if c == "\\" and i + 1 < len(body):
            nxt = body[i + 1]
            if nxt in _ESCAPES:
                out.append(_ESCAPES[nxt])
                i += 2
                continue
            digits = body[i + 1:i + 4]
            if len(digits) == 3 and all(d in "01234567" for d in digits):
                out.append(int(digits, 8) & 0xFF)
                i += 4
                continue
        out += c.encode("utf-8", "surrogatepass")
        i += 1
    return out.decode("utf-8", "replace")


def _shown_whole(text, counts, status=None, path=None) -> bool:
    """Whether `text`, a file's diff from diff_file, shows its change. It
    must start with git's "diff --git" header; the added and deleted lines
    inside its hunks (after a line starting "@@", until the next header;
    a line in pieces is one line, and a MARK line and "\\ No newline" are
    not counted) must be exactly
    `counts`, line_counts' (added, deleted) for the file; and for a rename
    or a copy (`status` R or C) a "rename to" or "copy to" line must name
    `path`, the new name. A change git counts no line for (a mode change, an
    empty file added or deleted, a rename with no edit: measured on git
    2.50.1) is shown whole by its header lines. Not shown: an empty diff, a
    file line_counts did not count (`counts` None), and a diff that shows
    other lines than the change has (git matched only the old name of a
    rename to a name it cannot be given, and showed a deletion)."""
    if not text.startswith("diff --git ") or counts is None:
        return False
    added = deleted = 0
    in_hunk, named = False, status not in ("R", "C")
    for line in text.replace("\n" + MORE, "").split("\n"):
        if line.startswith("diff --git "):
            in_hunk = False
        elif in_hunk:
            if line.startswith(MARK):
                continue
            if line.startswith("+"):
                added += 1
            elif line.startswith("-"):
                deleted += 1
        elif line.startswith("@@"):
            in_hunk = True
        elif not named and line.startswith(("rename to ", "copy to ")):
            named = _unquoted(line.split(" ", 2)[2]) == path
    return named and (added, deleted) == tuple(counts)


def change_view(root, base, head, check=None, clock=time.monotonic, entries=None) -> dict:
    """What the review run is shown of the change from `base` to `head`, all
    read with git in the main repository: {"files", "patch", "withheld"},
    and "filesOmitted" when the list was cut.

    The first FILES_MAX changed files are listed, in git's order, each
    {"path", "status", "old", "shown"} (paths cut to core.PATH_MAX, every
    character that is not shown made a ?), and diffed one by one into
    `patch`:
      full     its whole diff is in the patch, a line longer than LINE_MAX
               in pieces, each but the first after MORE;
      cut      its diff is in the patch with one or more lines cut at
               LONGEST_LINE characters, each followed by a MARK line;
      omitted  left out whole, a MARK line in its place: its diff did not
               fit in what was left, git took longer than its limit on it,
               the diffs together took longer than DIFF_SECONDS, git cannot
               be given its name, or git gave no diff that shows its change
               (_shown_whole: its lines must add up to line_counts', and a
               rename's must name the new name);
      binary   git counts the change as binary (--numstat gives "-"),
               whatever the file was at the base: a MARK line in its place.
    A later file that fits is still shown. `patch` is at most DIFF_BUDGET
    characters, marks included: each mark is at most MARK_LINE_MAX, and
    MARKS_RESERVE is kept for the last two lines, one counting the changed
    files past FILES_MAX, one counting the files whose own mark no longer
    fitted. `withheld` is a short reason for each kind of thing not shown
    (at most core.WITHHELD_MAX, each at most core.WITHHELD_TEXT_MAX
    characters), empty when nothing was. `check` is called before each
    file's diff. `entries` is factory_git.changed's list when the caller has
    it. Raises fgit.GitError, but for a time-out on one file's diff."""
    entries = fgit.changed(root, base, head) if entries is None else entries
    counts = fgit.line_counts(root, base, head)
    deadline = clock() + DIFF_SECONDS
    left, parts, files, unmarked = DIFF_BUDGET - MARKS_RESERVE, [], [], [0]
    held = {"binary": [], "cut": [], "budget": [], "timeout": [], "slow": [], "name": [],
            "empty": []}

    def put(line):
        nonlocal left
        line = line[:MARK_LINE_MAX - 1].rstrip("\n") + "\n"
        if len(line) <= left:
            parts.append(line)
            left -= len(line)
        else:
            unmarked[0] += 1

    for entry in entries[:FILES_MAX]:
        path, old = entry["path"], entry.get("old")
        mark = MARK + fgit.plain_text(path)[:core.PATH_MAX]
        shown = "omitted"
        if path in counts and counts[path] is None:
            shown = "binary"
            held["binary"].append(path)
            put(f"{mark} is binary to git: its change is not shown")
        elif clock() > deadline:
            held["slow"].append(path)
            put(f"{mark} is left out: the diffs took longer than {DIFF_SECONDS} seconds")
        else:
            if check is not None:
                check()
            text = cut = None
            why = "name"
            try:
                text, cut = fgit.diff_file(root, base, head, [p for p in (old, path) if p],
                                           left, LINE_MAX, LONGEST_LINE, MARK, MORE)
                why = "budget"
            except ValueError:          # a name check_path refuses: never given to git
                pass
            except fgit.GitError as e:
                if e.kind != "timeout":
                    raise
                why = "timeout"
            # A path line_counts did not count is never shown whole: fail closed.
            if text is not None and not _shown_whole(text, counts.get(path),
                                                     entry["status"], path):
                text, why = None, "empty"
            if text is None:
                held[why].append(path)
                put(mark + {
                    "name": " is left out: git cannot be given its name",
                    "budget": f" is left out whole: its diff does not fit in what is left of "
                              f"the {DIFF_BUDGET}-character budget",
                    "timeout": " is left out: git took longer than its time limit on it",
                    "empty": " is left out: git gave no diff that shows its change"}[why])
            else:
                left -= len(text)
                parts.append(text)
                shown = "cut" if cut else "full"
                if cut:
                    held["cut"].append(path)
        files.append({"path": fgit.plain_text(path)[:core.PATH_MAX], "status": entry["status"],
                      "old": None if old is None else fgit.plain_text(old)[:core.PATH_MAX],
                      "shown": shown})
    withheld = []
    for key, text in (
            ("binary", "binary: {n} file(s) git counts as binary, not shown: {names}"),
            ("cut", "cut: {n} file(s) with lines cut at " + str(LONGEST_LINE)
                    + " characters: {names}"),
            ("budget", "left out: {n} file(s) whose diff did not fit in the budget: {names}"),
            ("timeout", "left out: {n} file(s) git took longer than its time limit on: "
                        "{names}"),
            ("slow", "left out: {n} file(s) not diffed within " + str(DIFF_SECONDS)
                     + " seconds: {names}"),
            ("name", "left out: {n} file(s) whose name git cannot be given: {names}"),
            ("empty", "left out: {n} file(s) git gave no diff for that shows the change: "
                      "{names}")):
        if held[key]:
            withheld.append(_reason(text.format(n=len(held[key]), names=_named(held[key]))))
    view = {"files": files, "withheld": withheld}
    rest = len(entries) - FILES_MAX
    if rest > 0:
        parts.append(f"{MARK}{rest} more changed files are not listed and not shown\n")
        view["filesOmitted"] = rest
        withheld.append(_reason(f"not listed: {rest} more changed file(s), neither listed "
                                "nor shown"))
    if unmarked[0]:
        parts.append(f"{MARK}{unmarked[0]} more files not shown in full have no mark here: the "
                     "budget was spent; see `shown` in the input\n")
    view["patch"] = "".join(parts)
    return view


def _write_patch(checkout, text) -> None:
    """Write `text` to <checkout>/.factory/diff.patch, both new: a .factory
    already there (the head holds one) is a failed attempt, and the file is
    made with O_EXCL and O_NOFOLLOW."""
    folder = Path(checkout) / INPUT_COPY[0]
    if os.path.lexists(folder):
        raise core.BacklogError(f"the build's head holds {INPUT_COPY[0]}, the review's own "
                                "folder: it cannot be reviewed")
    try:
        os.mkdir(folder, 0o700)
        fd = os.open(folder / DIFF_NAME,
                     os.O_WRONLY | os.O_CREAT | os.O_EXCL | compat.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as out:
            out.write(text)
    except OSError as e:
        raise core.BacklogError("the diff could not be written: "
                                + fgit.clean(e, DETAIL_MAX)) from None


def _descend(fds, checkout, folders, make) -> bool:
    """Open `checkout` and then each of `folders` below it, one from the
    other, appending every descriptor to `fds` (the caller closes them).
    No link is followed: a name on the way that is a link, a file or
    anything else but a real folder ends the walk with False, and so does a
    missing one unless `make`, which makes it (mode 0755). True when the
    last folder is open. OSError for anything else."""
    fds.append(os.open(os.fspath(checkout), _FOLDER))
    for name in folders:
        try:
            kind = os.stat(name, dir_fd=fds[-1], follow_symlinks=False).st_mode
        except FileNotFoundError:
            if not make:
                return False
            os.mkdir(name, 0o755, dir_fd=fds[-1])
        else:
            if not stat.S_ISDIR(kind):
                return False
        fds.append(os.open(name, _FOLDER, dir_fd=fds[-1]))
    return True


def _reached(checkout, folders):
    """How many of `folders`, one below the other in `checkout`, are real
    folders before the first that is not, and whether something else (a link,
    a junction, a file) is in that one's place. For Windows, whose Python
    cannot open a folder: looked at by name, one after the other."""
    at = Path(checkout)
    for n, name in enumerate(folders):
        at = at / name
        if not os.path.lexists(at):
            return n, False
        if compat.is_link(at) or not at.is_dir():
            return n, True
    return len(folders), False


def _remove_in(checkout, path) -> None:
    """Remove the file or the link at `path` in `checkout`. Nothing is done
    when a folder on the way is missing or is not a real folder (nothing is
    at that path then: git's tree holds no path below a link), when nothing
    is there, or when a folder is. Raises OSError."""
    parts = path.split("/")
    if compat.WINDOWS:
        target = Path(checkout, *parts)
        if _reached(checkout, parts[:-1])[0] == len(parts) - 1 and os.path.lexists(target) \
                and (compat.is_link(target) or not target.is_dir()):
            os.unlink(target)
        return
    fds = []
    try:
        if not _descend(fds, checkout, parts[:-1], make=False):
            return
        try:
            kind = os.stat(parts[-1], dir_fd=fds[-1], follow_symlinks=False).st_mode
        except FileNotFoundError:
            return
        if not stat.S_ISDIR(kind):
            os.unlink(parts[-1], dir_fd=fds[-1])
    finally:
        for fd in fds:
            os.close(fd)


def _write_in(checkout, path, data, executable) -> None:
    """Write `data` as the file `path` in `checkout`, by folder descriptors
    from the checkout down, as the engine writes inputCopy: a missing folder
    is made, a file or a link at the path is removed and a new file made in
    its place (O_EXCL, O_NOFOLLOW), so nothing is ever written through a
    link. core.BacklogError when the head holds something else than a folder
    where one of the path's folders must be, or a folder at the path itself:
    that is the head's shape, a failed attempt. Raises OSError for the
    rest."""
    parts = path.split("/")
    if compat.WINDOWS:
        depth, taken = _reached(checkout, parts[:-1])
        if taken:
            raise core.BacklogError(NO_FOLDER.format(
                folder=store.one_line("/".join(parts[:depth + 1]), core.PATH_MAX),
                path=store.one_line(path, core.PATH_MAX)))
        target = Path(checkout, *parts)
        if os.path.lexists(target) and not compat.is_link(target) and target.is_dir():
            raise core.BacklogError(IS_FOLDER.format(path=store.one_line(path, core.PATH_MAX)))
        compat.place_file(checkout, parts, data)
        return
    fds = []
    try:
        if not _descend(fds, checkout, parts[:-1], make=True):
            folder = "/".join(parts[:len(fds)])
            raise core.BacklogError(NO_FOLDER.format(
                folder=store.one_line(folder, core.PATH_MAX),
                path=store.one_line(path, core.PATH_MAX)))
        try:
            kind = os.stat(parts[-1], dir_fd=fds[-1], follow_symlinks=False).st_mode
        except FileNotFoundError:
            pass
        else:
            if stat.S_ISDIR(kind):
                raise core.BacklogError(IS_FOLDER.format(
                    path=store.one_line(path, core.PATH_MAX)))
            os.unlink(parts[-1], dir_fd=fds[-1])
        fd = os.open(parts[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o755 if executable else 0o644, dir_fd=fds[-1])
        with os.fdopen(fd, "wb") as out:
            out.write(data)
    finally:
        for fd in fds:
            os.close(fd)


def put_back(root, base, checkout, changed) -> list:
    """Make every changed instruction file in `checkout` what it was at
    `base`, and return the paths touched, sorted. `changed` is
    factory_git.changed's list; a path of it, or a rename's old path, counts
    when factory_build.instruction_named says so (its last segment folds to
    CLAUDE.md, CLAUDE.local.md or AGENTS.md). It does not read the row or
    the mode: a row can arrive with a pull.

    Where `base` holds a regular file at the path (factory_build
    .DOC_NOTE_MODES), its content is written over whatever the checkout
    holds there (_write_in). Anywhere else (the base holds nothing there, or
    a link, or git cannot be given the name) the checkout's file or link is
    removed (_remove_in). Every removal comes before the first write: on a
    disk that ignores case, `claude.md` and `CLAUDE.md` are one file, and
    removing the first after writing the second would remove the base's
    text.

    Why: the review run loads the checkout's instruction files as its own
    instructions. After this a changed file with an instruction file's name
    holds the base's text, and the build's change to it reaches the run as
    data, in the diff. Not held here: an instruction file that is a link at
    the base and unchanged reads its target as the head has it, and a file
    under .claude/rules is the head's. Both rest on the build's validate,
    which refuses such a change.

    Everything is read with git in the main repository, by path, before the
    checkout is touched, and written with no git and no link followed.
    Raises OSError or factory_git.GitError when a read or a write fails
    (not the item's fault), and core.BacklogError when the head's own shape
    refuses a write or the base's file is larger than PUT_BACK_MAX.
    factory_git.show gives None for that file and also when git failed, so
    the size is asked before it is said."""
    names = set()
    for entry in changed:
        for path in (entry.get("path"), entry.get("old")):
            if isinstance(path, str) and path and build.instruction_named(path):
                names.add(path)
    writes, removals = [], []
    for path in sorted(names):
        try:
            mode = fgit.mode_of(root, base, path)
        except ValueError:              # a name git cannot be given: never loaded
            mode = None
        if mode not in build.DOC_NOTE_MODES:
            removals.append(path)
            continue
        data = fgit.show(root, base, path, PUT_BACK_MAX)
        if data is None:
            shown = store.one_line(path, core.PATH_MAX)
            if fgit.size_of(root, base, path) > PUT_BACK_MAX:
                raise core.BacklogError(TOO_LARGE.format(path=shown, most=PUT_BACK_MAX))
            raise fgit.GitError("other", f"git could not show {shown} at the base")
        writes.append((path, data, mode == "100755"))
    for path in removals:
        _remove_in(checkout, path)
    for path, data, executable in writes:
        _write_in(checkout, path, data, executable)
    return sorted(names)


def _counted(edits) -> list:
    """The allowed instruction edits that git counted lines for. One it
    counts as binary (no counts) is no allowed edit here: the build's
    validate refuses it, and a row that arrives with one gets no exemption,
    and its diff is withheld as any binary file's is."""
    return [dict(e) for e in edits
            if _is_whole(e.get("added")) and _is_whole(e.get("deleted"))]


def _edits_gone(record, edits):
    """EDITS_GONE when the row's build `record` names an instruction file
    that is not among the allowed `edits` found now, else None.
    factory_build.instruction_edits never raises and answers [] when git
    fails or the mode is `notes`. In the build that is the closed side; here
    it would be the open one: facts with no edit, a run asked for no
    `notPlain`, and an edit nobody answered for that the factory may merge
    alone."""
    found = {edit["file"] for edit in edits}
    recorded = record.get("instructions")
    gone = [entry["file"] for entry in recorded if entry["file"] not in found] \
        if isinstance(recorded, list) else []
    return EDITS_GONE.format(names=build._named(gone)) if gone else None


def _edits_first(changed, edits) -> list:
    """`changed` with the allowed instruction edits first, in `edits`' order
    (by file), then the rest in git's order. change_view takes each file's
    diff from one budget in the order given, so an edit's diff is taken
    before any other file's."""
    by_path = {entry["path"]: entry for entry in changed}
    return ([by_path[e["file"]] for e in edits if e["file"] in by_path]
            + build.without_edits(changed, edits))


def _edits_problem(value):
    """Why `value` is not the facts' instructionEdits, or None: a list of
    {"file", "added", "deleted"}, a text and two whole numbers of 0 or
    more."""
    if not isinstance(value, list):
        return "instructionEdits is not a list"
    for entry in value:
        if not (isinstance(entry, dict) and set(entry) == {"file", "added", "deleted"}
                and isinstance(entry["file"], str) and entry["file"]
                and all(_is_whole(entry[k]) and entry[k] >= 0 for k in ("added", "deleted"))):
            return "instructionEdits holds an entry that is not {file, added, deleted}"
    return None


def _write_facts(run_dir, facts) -> None:
    """The stage's facts in the run folder, written last. A failure removes
    the folder when this made it, then raises."""
    run_dir = Path(run_dir)
    made_here = not run_dir.exists()
    try:
        run_dir.mkdir(parents=True, exist_ok=True)
        store.write_json(run_dir / FACTS_FILE, facts)
    except BaseException:
        if made_here:
            shutil.rmtree(run_dir, ignore_errors=True)
        raise


def _facts(ctx, head) -> dict:
    """The facts prepare wrote for this run, or core.BacklogError when they
    are missing, unreadable, of another head or not of their shape."""
    path = store.runs_dir(ctx["backlog_path"]) / ctx["run"] / FACTS_FILE
    try:
        facts = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise core.BacklogError("the review's facts could not be read: "
                                + fgit.clean(e, DETAIL_MAX)) from None
    if not (isinstance(facts, dict) and facts.get("head") == head
            and isinstance(facts.get("model"), str) and isinstance(facts.get("files"), list)
            and isinstance(facts.get("withheld"), list)
            and all(isinstance(w, str) for w in facts["withheld"])
            and _edits_problem(facts.get("instructionEdits")) is None):
        raise core.BacklogError("the review's facts are not of this run's head")
    return facts


def person_merges(reviewed) -> bool:
    """Whether a person must merge an item with this reviewed record: the
    reviewer escalated it, it was not shown everything (`withheld`), it
    lists something `unfinished`, it names an added instruction line that is
    not a plain fact (`notPlain`), it makes a new screen nobody approved a
    drawing of (`undrawn`), or it differs from the approved one in any way
    (`offDrawing`): the operator approved something else, and a difference
    the factory merged alone would be read by nobody. Whatever its verdict.
    What the merge stage reads, with factory_asks.undrawn, which finds such
    a screen from the whole row when the record lacks the word `undrawn`.
    review_validate refuses a pass beside `unfinished`, `notPlain` or a real
    difference (it lets one beside a small difference or `undrawn` through,
    for a person to merge), but core accepts each pair in a row written by
    hand or arriving with a pull, and the pull request's text would call the
    change unfinished, or show a line to read, while the factory merged
    it."""
    return isinstance(reviewed, dict) and (reviewed.get("verdict") == "escalate"
                                           or bool(reviewed.get("withheld"))
                                           or bool(reviewed.get("unfinished"))
                                           or bool(reviewed.get("notPlain"))
                                           or bool(reviewed.get("undrawn"))
                                           or bool(reviewed.get("offDrawing")))


# ------------------------------------------------------------------- prepare ----

def review_prepare(item, cfg, ctx) -> None:
    """Check the row, the branch, the project's settings at the head and the
    files its instructions import, read what the run is shown, then make the
    run's checkout, put the base's instruction files back into it (put_back)
    and write the diff into it. See the module's docstring
    for what refuses the tick (NotNow) and what is a failed attempt
    (core.BacklogError). The checkout is bounded by CHECKOUT_SECONDS; it and
    each file's diff call ctx["check"] first (a stop or a blackout window
    passes through). Leftovers of earlier passes that could not be removed
    are a workspace-leftover event. Writes FACTS_FILE in ctx["runDir"], last,
    and runs no command. When it raises after the checkout is made (the
    instruction files cannot be put back, the head holds .factory, the diff
    or the facts cannot be written), it
    removes that pass first (factory_workspace.drop_pass), as new_pass does
    for a pass that fails while it is made."""
    import factory                      # at call time: factory imports this module's registry
    import factory_wireframe
    NotNow = factory.NotNow
    backlog, root = ctx["backlog_path"], ctx["root"]
    record, head, base = _records(item)
    _verified(item, head)
    token = _pass_token(backlog, item["id"], ctx.get("spec"))
    try:
        problem = ws.root_problem(backlog, root, "build")
        if problem is None:             # checked first: a relative root is never made
            ws.ready_tmp_root(backlog)
    except (RuntimeError, OSError) as e:
        raise NotNow("workspace", fgit.clean(e, build.DETAIL_MAX)) from None
    if problem is not None:
        raise NotNow("workspace", problem)
    verify.branch_at(root, item, head)
    try:
        problem = build.settings_problem(root, head, where="the build's head")
    except fgit.GitError as e:
        raise core.BacklogError("the project's settings could not be read at the build's "
                                f"head: {e.text or e.kind}") from None
    changed, edits = None, []
    if problem is None:
        try:
            changed = fgit.changed(root, base, head)
        except fgit.GitError as e:
            raise core.BacklogError("the change could not be read: "
                                    f"{e.text or e.kind}") from None
        edits = _counted(build.instruction_edits(root, base, head, changed, cfg))
        gone = _edits_gone(record, edits)
        if gone is not None:            # before a checkout is made and a run is paid for
            raise core.BacklogError(gone)
        problem = build.imports_problem(root, base, head, changed, check=ctx["check"],
                                         stage="review",
                                         allowed=tuple(e["file"] for e in edits))
    if problem is not None:
        raise core.BacklogError("the build's head cannot be reviewed: "
                                + fgit.clean(problem, DETAIL_MAX))
    ctx["check"]()
    try:
        view = change_view(root, base, head, check=ctx["check"],
                           entries=_edits_first(changed, edits))
    except fgit.GitError as e:
        raise core.BacklogError(f"the change could not be read: {e.text or e.kind}") from None
    ctx["check"]()
    try:
        folders = ws.new_pass(backlog, item, head, token=token,
                              deadline=time.monotonic() + CHECKOUT_SECONDS, check=ctx["check"])
    except fgit.GitError as e:
        raise core.BacklogError(f"the checkout could not be made: {e.text or e.kind}") from None
    left = list(folders["leftovers"])
    try:                                # cleaned up below, then raised again
        try:                            # first: before anything else is written there
            put_back(root, base, folders["checkout"], changed)
        except (OSError, fgit.GitError) as e:
            raise NotNow("workspace", NOT_PUT_BACK + fgit.clean(e, build.DETAIL_MAX)) from None
        _write_patch(folders["checkout"], view.pop("patch"))
        facts = {"model": ctx["spec"]["model"], "base": base, "head": head,
                 "instructionEdits": edits,
                 # What the run is asked, fixed here: a mode switched while it
                 # runs must not fail an answer to the question it was given.
                 "asksScreens": store.drawings_on(cfg),
                 "asksRisk": risk.asked(cfg),
                 "drawn": factory_wireframe.approved(item.get("factory")) is not None}
        facts.update(view)
        _write_facts(ctx["runDir"], facts)
    except BaseException:
        ws.drop_pass(item["id"], folders, left)     # as new_pass does for its own failure
        raise
    finally:
        lines = verify.leftover_lines(left)[:LEFTOVERS_MAX]
        if lines:
            try:                        # bookkeeping never changes the outcome
                events.append(backlog, "workspace-leftover", item=item["id"], left=lines)
            except OSError:
                pass


# --------------------------------------------------------------------- input ----

def _surfaces(backlog_path, record) -> list:
    """The build's surfaces for the review: in full (with their paths and
    the whole `why`) from the build run's build.json when the record's run
    is a run id, the file is there, at most BUILD_FACTS_MAX bytes, and its
    list is well formed (factory_build._surfaces_problems); else as the row
    keeps them; else none. The row can arrive with a pull, so its run name
    is never used as a path unless it has a run id's shape."""
    run = record.get("run")
    if isinstance(run, str) and fexec.RUN_ID.fullmatch(run):
        try:
            with open(store.runs_dir(backlog_path) / run / build.FACTS_FILE, "rb") as f:
                raw = f.read(BUILD_FACTS_MAX + 1)
            facts = json.loads(raw.decode("utf-8")) if len(raw) <= BUILD_FACTS_MAX else None
        except (OSError, ValueError, RecursionError):
            facts = None
        found = facts.get("surfaces") if isinstance(facts, dict) else None
        if isinstance(found, list) and found and not build._surfaces_problems(found):
            return found
    kept = record.get("surfaces")
    return copy.deepcopy(kept) if isinstance(kept, list) else []


def review_input(item, cfg, data, ctx) -> dict:
    """What the review run reads as input.json. The file list, the allowed
    instruction edits and what was withheld come from the facts prepare
    wrote (core.BacklogError without them); the diff is the file DIFF_FILE
    in the checkout. The build is
    described as the row records it: its method, the sub-agents code saw,
    whether a reviewer came last, whether the commit was replayed, its doc
    notes, and its surfaces (_surfaces). The build's spec and plan are never
    given. `concerns` is what code says a person deciding may need to know
    (factory_asks.concerns), which the run writes its `ask` about; what was
    withheld is taken from the facts, since the row does not hold it yet.
    `wireframe` is the approved drawing or null, `operatorNotes` what the
    operator wrote after they approved it, when they sent a finished build
    back, oldest first."""
    import factory_decisions as decisions
    import factory_wireframe
    record, head, base = _records(item)
    facts = _facts(ctx, head)
    obj = item.get("factory") or {}
    checked = obj.get("verify") if isinstance(obj.get("verify"), dict) else {}
    payload = {
        "item": {key: item.get(key) for key in ("id", "name", "description")},
        **decisions.given(obj),
        "wireframe": factory_wireframe.approved(obj),
        "asksScreens": facts.get("asksScreens") is True,
        # Written after the drawing was approved, so they win where they differ.
        "operatorNotes": factory_wireframe.operator_notes(obj),
        "build": {key: copy.deepcopy(record.get(key))
                  for key in ("summary", "choices", "followUps", "door", "testsChanged",
                              "triedToPush", "files", "lines")},
        "verify": {"commands": [{"name": c.get("name"), "exit": c.get("exit")}
                                for c in checked.get("commands") or [] if isinstance(c, dict)],
                   "baseTests": checked.get("baseTests")},
        "concerns": asks.concerns(item, cfg, withheld=facts["withheld"]),
        "files": copy.deepcopy(facts["files"]),
        "instructionEdits": copy.deepcopy(facts["instructionEdits"]),
        "diffFile": DIFF_FILE,
        "diffOmitted": bool(facts["withheld"]),
        "base": base,
        "head": head,
    }
    notes = record.get("docNotes")
    payload["build"].update(
        method=record.get("method") if record.get("method") in core.BUILD_METHODS else "direct",
        agents=copy.deepcopy(record.get("agents")),
        reviewedLast=record.get("reviewedLast"),
        replayed=record.get("replayed") is True,
        surfaces=_surfaces(ctx["backlog_path"], record),
        docNotes=copy.deepcopy(notes) if isinstance(notes, list) else [])
    if facts.get("asksRisk") is True:
        payload["flags"] = risk.flags(item)
    if store.noticed_on(cfg):
        payload["build"]["noticed"] = noticed.before(item, "build")
        payload["backlogItems"] = noticed.others(item, data)
        payload["noticedBefore"] = noticed.before(item, "review")
    if isinstance(facts.get("filesOmitted"), int):
        payload["filesOmitted"] = facts["filesOmitted"]
    payload.update(stages.previous_problem(item))
    return factory_steps.told(payload, item)


# ------------------------------------------------------------------ validate ----

def _is_whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _line_problem(value, most, label: str):
    """Why `value` is not one plain line (stages.plain_line_problem) of 1 to
    `most` characters (any number when `most` is None), or None. Such a text reaches the row, an event and a
    pull request."""
    if not (isinstance(value, str) and value.strip()):
        return f"{label}: must be a non-empty text"
    if most is not None and len(value) > most:
        return f"{label}: must be at most {most} characters, not {len(value)}"
    found = stages.plain_line_problem(value)
    return f"{label}: {found}" if found else None


class _Tree:
    """The head's tree and the paths the build deleted, asked of git in the
    main repository only when a finding names a file."""

    def __init__(self, root, base, head):
        self.root, self.base, self.head = root, base, head
        self._deleted = None

    def deleted(self) -> set:
        if self._deleted is None:
            found = set()
            for entry in fgit.changed(self.root, self.base, self.head):
                if entry["status"] == "D":
                    found.add(entry["path"])
                elif entry["status"] == "R" and entry.get("old"):
                    found.add(entry["old"])
            self._deleted = found
        return self._deleted

    def problem(self, path, label):
        normal = normal_path(path)
        if normal is None:
            return f"{label}: {path!r} is not a path inside the repository"
        try:
            if normal in self.deleted() or fgit.is_file(self.root, self.head, normal):
                return None
        except fgit.GitError as e:
            return f"{label}: {path!r} could not be checked: {e.text or e.kind}"
        return (f"{label}: {path!r} is neither a file in the built tree nor a path the build "
                "deleted")


def normal_path(path):
    """`path` as a normal repository path ("./" and repeated slashes
    dropped), or None when it is not one: absolute, ending in "/", holding
    a ".." part, nothing but "." parts, or one factory_git.check_path
    refuses."""
    if not isinstance(path, str) or path.startswith("/") or path.endswith("/"):
        return None
    parts = [part for part in path.split("/") if part not in ("", ".")]
    if not parts or ".." in parts:
        return None
    try:
        return fgit.check_path("/".join(parts))
    except ValueError:
        return None


def _criterion_problems(entry, label) -> list:
    if not (isinstance(entry, dict) and set(entry) == set(CRITERION_KEYS)):
        return [f"{label}: must have exactly " + ", ".join(CRITERION_KEYS)]
    problems = []
    if entry["status"] not in core.ACCEPTANCE:
        problems.append(f"{label}.status: must be one of " + ", ".join(core.ACCEPTANCE))
    for key, most in (("criterion", core.CRITERION_MAX), ("where", core.WHERE_MAX)):
        found = _line_problem(entry[key], most, f"{label}.{key}")
        if found:
            problems.append(found)
    return problems


def _finding_problems(entry, label, tree) -> list:
    if not (isinstance(entry, dict) and set(FINDING_KEYS) <= set(entry)
            and set(entry) <= set(FINDING_KEYS + FINDING_OPTIONAL)):
        return [f"{label}: must have severity, file and text, and may have line"]
    problems = []
    if entry["severity"] not in core.SEVERITIES:
        problems.append(f"{label}.severity: must be one of " + ", ".join(core.SEVERITIES))
    found = _line_problem(entry["text"], core.FINDING_TEXT_MAX, f"{label}.text")
    if found:
        problems.append(found)
    found = _line_problem(entry["file"], core.PATH_MAX, f"{label}.file")
    if found is None:
        found = tree.problem(entry["file"], f"{label}.file")
    if found:
        problems.append(found)
    if "line" in entry and not (_is_whole(entry["line"])
                                and 1 <= entry["line"] <= LINE_NUMBER_MAX):
        problems.append(f"{label}.line: must be a whole number from 1 to {LINE_NUMBER_MAX}")
    return problems


def _not_plain_problems(entry, label, edited) -> list:
    """Problems with one entry of `notPlain`: exactly a file, a text and a
    why, each one plain line within its limit, and the file (compared as a
    finding's is, normal_path) one of `edited`, the files of the allowed
    instruction edits."""
    if not (isinstance(entry, dict) and set(entry) == set(NOT_PLAIN_KEYS)):
        return [f"{label}: must have exactly " + ", ".join(NOT_PLAIN_KEYS)]
    problems = []
    found = _line_problem(entry["file"], core.PATH_MAX, f"{label}.file")
    if found is None and normal_path(entry["file"]) not in edited:
        found = (f"{label}.file: {entry['file']!r} is not an instruction file this change "
                 "edits (see instructionEdits)")
    if found:
        problems.append(found)
    for key, most in (("text", core.NOT_PLAIN_TEXT_MAX), ("why", core.NOT_PLAIN_WHY_MAX)):
        found = _line_problem(entry[key], most, f"{label}.{key}")
        if found:
            problems.append(found)
    return problems


def _off_drawing_problems(entry, label) -> list:
    """Problems with one entry of `offDrawing`: exactly a what, a why, each
    one plain line, and a real that is true or false. A line over the limit
    is no problem: _off_kept cuts it."""
    if not (isinstance(entry, dict) and set(entry) == set(OFF_KEYS)):
        return [f"{label}: must have exactly " + ", ".join(OFF_KEYS)]
    problems = [_line_problem(entry[key], None, f"{label}.{key}")
                for key in ("what", "why")]
    if not isinstance(entry["real"], bool):
        problems.append(f"{label}.real: must be true or false")
    return [found for found in problems if found]


def _cut_line(value: str, most: int) -> str:
    """`value`, or when it is over `most` characters its beginning up to the
    end of a word and an ellipsis, `most` characters together at most. A
    single word that is too long is cut inside."""
    text = value.strip()
    if len(text) <= most:
        return text
    head = text[:most - 1]
    if not text[most - 1].isspace():
        head = head.rsplit(None, 1)[0]
    return head.rstrip() + fgit.ELLIPSIS


def _off_kept(entries) -> list:
    """The entries of `offDrawing` as the reviewed record holds them: each
    text within core.OFF_DRAWING_TEXT_MAX (_cut_line), and at most
    core.OFF_DRAWING_MAX of them. A longer list keeps the real ones first,
    each kind in the order the review gave it. So a review is not lost over a
    long sentence, and the record still says that something differs."""
    if len(entries) > core.OFF_DRAWING_MAX:
        entries = sorted(entries, key=lambda e: not e["real"])[:core.OFF_DRAWING_MAX]
    return [{"what": _cut_line(e["what"], core.OFF_DRAWING_TEXT_MAX),
             "why": _cut_line(e["why"], core.OFF_DRAWING_TEXT_MAX),
             "real": e["real"]} for e in entries]


def review_validate(result, item, ctx) -> list:
    """Problems with a review result, whatever the schema said: no unknown
    key, a verdict and a reason, at most core.CRITERIA_MAX criteria and
    core.FINDINGS_MAX findings, every text within its limit and one plain
    line, a finding's line from 1 to LINE_NUMBER_MAX, its file a normal path
    that is a file in the head's tree or one the build deleted (a folder is
    not), `changes` with a blocker, an entry in `unfinished` or `notPlain` or
    a real one in `offDrawing`, `pass` with no blocker, no criterion not-met,
    nothing in `unfinished` (at most core.UNFINISHED_MAX plain lines) or
    `notPlain` and nothing real in `offDrawing`.

    `notPlain` follows the facts prepare wrote (instructionEdits): with
    allowed instruction edits it is required, a list of at most
    core.NOT_PLAIN_MAX entries (_not_plain_problems), and an empty one says
    every added line is plain; with none it must be left out or empty. Why
    required: whether an added instruction line is a plain fact is the one
    question code cannot answer, so the review may not skip it.

    `screens` and `offDrawing` follow the same facts. While the project uses
    drawings (asksScreens) `screens` is required, one of core.SCREEN_CHANGES.
    With an approved drawing (drawn) `offDrawing` is required, a list of
    entries (_off_drawing_problems), and an empty one says the change matches
    the drawing. Too many of them, or a text that is too long, is no problem:
    review_next bounds the list (_off_kept). An entry that is `real` carries
    a `changes` by itself, and a `pass` beside one is refused. A field the
    run was not asked for is not read, whatever it holds: it is no problem
    here and review_next keeps nothing of it. Why: the prompt names both
    fields to every review, and a paid review must not be lost over an
    answer to a question nobody asked.

    `ask` is a field of the result and nothing in it is a problem, whatever
    its shape: review_next keeps what is well formed (factory_asks.kept). So
    is `noticed` (factory_noticed.look), asked for or not, and so is `risk`:
    a rating that cannot be used counts as none (factory_risk.kept).

    A git that fails, and facts that cannot be read, make a problem, never
    a raise."""
    if not isinstance(result, dict):
        return ["the result must be an object"]
    problems = [f"{key}: is not a field of the result" for key in result
                if key not in REVIEW_SCHEMA["properties"]
                and key not in (noticed.FIELD, risk.FIELD)]
    verdict = result.get("verdict")
    if verdict not in core.REVIEW_VERDICTS:
        problems.append("verdict: must be one of " + ", ".join(core.REVIEW_VERDICTS))
    found = _line_problem(result.get("reason"), core.REVIEWED_REASON_MAX, "reason")
    if found:
        problems.append(found)
    if "acceptance" in result:
        criteria = result["acceptance"]
        if not (isinstance(criteria, list) and len(criteria) <= core.CRITERIA_MAX):
            problems.append(f"acceptance: must be a list of at most {core.CRITERIA_MAX}")
        else:
            for n, entry in enumerate(criteria):
                problems.extend(_criterion_problems(entry, f"acceptance[{n}]"))
            if verdict == "pass" and any(isinstance(entry, dict)
                                         and entry.get("status") == "not-met"
                                         for entry in criteria):
                problems.append("verdict: pass must carry no criterion whose status is not-met")
    unfinished = 0
    if "unfinished" in result:
        listed = result["unfinished"]
        if not (isinstance(listed, list) and len(listed) <= core.UNFINISHED_MAX):
            problems.append(f"unfinished: must be a list of at most {core.UNFINISHED_MAX}")
        else:
            for n, text in enumerate(listed):
                found = _line_problem(text, core.UNFINISHED_TEXT_MAX, f"unfinished[{n}]")
                if found:
                    problems.append(found)
            unfinished = len(listed)
    try:
        _record, head, base = _records(item)
        facts = _facts(ctx, head)
    except core.BacklogError as e:
        return problems + [str(e)]
    edited = [e["file"] for e in facts["instructionEdits"]]
    not_plain = 0
    if not edited:
        if result.get("notPlain", []) != []:
            problems.append(NOT_PLAIN_REFUSED)
    elif "notPlain" not in result:
        problems.append(NOT_PLAIN_REQUIRED)
    else:
        listed = result["notPlain"]
        if not (isinstance(listed, list) and len(listed) <= core.NOT_PLAIN_MAX):
            problems.append(f"notPlain: must be a list of at most {core.NOT_PLAIN_MAX}")
        else:
            for n, entry in enumerate(listed):
                problems.extend(_not_plain_problems(entry, f"notPlain[{n}]", edited))
            not_plain = len(listed)
    if facts.get("asksScreens") is True:
        if result.get("screens") not in core.SCREEN_CHANGES:
            problems.append(SCREENS_REQUIRED)
    drawn, real = facts.get("drawn") is True, 0
    if drawn and "offDrawing" not in result:
        problems.append(OFF_REQUIRED)
    elif drawn:
        listed = result["offDrawing"]
        if not isinstance(listed, list):
            problems.append("offDrawing: must be a list")
        else:
            for n, entry in enumerate(listed):
                problems.extend(_off_drawing_problems(entry, f"offDrawing[{n}]"))
            real = sum(1 for e in listed if isinstance(e, dict) and e.get("real") is True)
    blockers = 0
    if "findings" in result:
        findings = result["findings"]
        if not (isinstance(findings, list) and len(findings) <= core.FINDINGS_MAX):
            problems.append(f"findings: must be a list of at most {core.FINDINGS_MAX}")
        else:
            tree = _Tree(ctx["root"], base, head)
            for n, entry in enumerate(findings):
                problems.extend(_finding_problems(entry, f"findings[{n}]", tree))
            blockers = sum(1 for f in findings
                           if isinstance(f, dict) and f.get("severity") == "blocker")
    if (verdict == "changes" and blockers == 0 and unfinished == 0 and not_plain == 0
            and real == 0):
        # The sentence names a field only where it is asked for.
        problems.append("verdict: changes needs at least one finding of severity blocker, or "
                        "an entry in unfinished" + (" or in notPlain" if edited else "")
                        + (" or a real entry in offDrawing" if drawn else ""))
    if verdict == "pass" and blockers > 0:
        problems.append("verdict: pass must carry no finding of severity blocker")
    if verdict == "pass" and unfinished > 0:
        problems.append("verdict: pass must carry nothing in unfinished")
    if verdict == "pass" and not_plain > 0:
        problems.append("verdict: pass must carry nothing in notPlain")
    if verdict == "pass" and real > 0:
        problems.append("verdict: pass must carry no entry of offDrawing that is real")
    if not problems:
        noticed.look(result, item, ctx, head, "review")
    return problems


# ---------------------------------------------------------------------- next ----

def _finding_line(entry) -> str:
    where = entry["file"] + (f":{entry['line']}" if entry.get("line") is not None else "")
    return f"{entry['severity']} {where} {entry['text']}"


def evidence(findings, unfinished=(), not_plain=(), off_drawing=()) -> str:
    """The rework evidence, one line each: first what the review found
    unfinished, "unfinished <text>", then the blocking findings, "<severity>
    <file>:<line> <text>" (no ":<line>" without a line), then each entry of
    `off_drawing` (the caller gives the real ones), "differs from the
    drawing: <what> (why: <why>)", then each added instruction line it did
    not take for a plain fact, "not plain <file>: <text> (why: <why>)", then
    the other findings, by severity. Findings of one severity keep the order
    the review gave them. Why the blockers come
    before the two lists: factory_build.back keeps only the first
    core.EVIDENCE_MAX characters, and either list alone can fill them."""
    ordered = sorted(findings, key=lambda f: core.SEVERITIES.index(f["severity"]))
    return "\n".join([f"unfinished {text}" for text in unfinished]
                     + [_finding_line(f) for f in ordered if f["severity"] == "blocker"]
                     + [f"differs from the drawing: {e['what']} (why: {e['why']})"
                        for e in off_drawing]
                     + [f"not plain {e['file']}: {e['text']} (why: {e['why']})"
                        for e in not_plain]
                     + [_finding_line(f) for f in ordered if f["severity"] != "blocker"])


UNFINISHED_PREFIX = "to finish before it can go in:\n"


def _finish_first(item, cfg, verdict, unfinished) -> bool:
    """Whether an `escalate` that lists something unfinished goes back to the
    build in place of the operator: where the project merges everything by
    itself nobody is expected to look, so the build gets one more try. Once,
    not after a return of this very kind, and only within
    stages.build.maxRework, past which build.back would park the item: it is
    the operator's then, with a pull request to look at."""
    if not (verdict == "escalate" and unfinished and store.merge_level(cfg) == "high"
            and store.stage_mode(cfg, "merge") == "on"):
        return False
    rework = (item.get("factory") or {}).get("rework")
    rework = rework if isinstance(rework, dict) else {}
    count, text = rework.get("count", 0), rework.get("evidence")
    return (isinstance(count, int) and count < cfg["stages"]["build"]["maxRework"]
            and not (isinstance(text, str) and text.startswith(UNFINISHED_PREFIX)))


def _ask_fits(item, record, pr, ask) -> bool:
    """Whether the item's factory object, with this reviewed record, this
    pull-request record and `ask` on the first, stays ASK_ROOM below
    core.FACTORY_MAX_BYTES, measured as core measures it."""
    obj = dict(item.get("factory") or {}, reviewed=dict(record, ask=ask), pr=pr)
    size = len(store.plain_text(json.dumps(obj, separators=(",", ":"), ensure_ascii=False))
               .encode("utf-8"))
    return size <= core.FACTORY_MAX_BYTES - ASK_ROOM


def _kept_ask(item, cfg, result, record, pr) -> tuple:
    """(the ask to store or None, the event's {"points", "dropped"} or None)
    for a review that passed or escalated. `item` carries the new reviewed
    `record` already, so what was withheld is among its concerns. A point
    may be about a concern in force (factory_asks.concerns), about an
    outcome this review's own record shows (factory_asks.outcomes), or
    `own`. The event's part is None when the result held no `ask`; it holds
    two counts and no word of the ask, which is on the row."""
    if "ask" not in result:
        return None, None
    keys = [entry["key"] for entry in asks.concerns(item, cfg)] + asks.outcomes(item["factory"])
    ask, dropped = asks.kept(result["ask"], keys)
    if ask is not None and not _ask_fits(item, record, pr, ask):
        dropped += ("changed" in ask) + len(ask.get("points", [])) + len(ask.get("after", []))
        ask = None
    return ask, {"points": len((ask or {}).get("points", [])), "dropped": dropped}


def review_next(item, result, ctx) -> dict:
    """The answer for a result that passed review_validate. Runs inside
    core.write_lock: no git, no slow work (it reads the small facts file
    prepare wrote; core.BacklogError without it). The reviewed record is the
    result with when, the run, the head reviewed, the model the run used,
    each finding's file normalised, `withheld` when the run was not shown
    everything, `unfinished`, `notPlain` (each file normalised) and
    `offDrawing` when the result has any, `screens` when it is `small` or
    `new`, and `undrawn` for a new screen of an item with no approved
    drawing. `screens` and `undrawn` are kept only when the facts say the run
    was asked about screens, `offDrawing` only when they say there was an
    approved drawing: an answer nobody asked for is not read. The `reviewed`
    event comes first, with "unfinished", "notPlain" and "offDrawing" (how
    many), "withheld" (how many reasons), "screens", "undrawn" and, for a
    pass, "escalated": a person merges it (person_merges). A `changes` sends the findings, what is unfinished, the
    lines that are not plain and the real differences from the drawing back
    to the build as evidence. A `pass` and an `escalate` also keep what is
    well formed of the result's `ask`, as record["ask"], and the event says
    how many points were kept and how many parts left out (_kept_ask). For
    those two the event also has "why" (the reasons the pull request starts
    with, factory_merge.first_record) and "classes" (build.classes), each
    when there is one. Neither changes the stage or the pull-request record.
    A `changes` keeps no ask: nobody is asked. What the run noticed that this
    change neither made nor has to fix goes onto the row whatever the verdict
    (factory_noticed.onto)."""
    now, cfg, run = ctx["now"], ctx["cfg"], ctx["run"]
    built, head, _base = _records(item)
    facts = _facts(ctx, head)
    withheld = [fgit.clean(w, core.WITHHELD_TEXT_MAX) for w in facts["withheld"]
                if isinstance(w, str) and w.strip()][:core.WITHHELD_MAX]
    record = {"at": store.iso(now), "run": run, "head": head,
              "model": facts["model"], "verdict": result["verdict"],
              "reason": result["reason"]}
    if "acceptance" in result:
        record["acceptance"] = copy.deepcopy(result["acceptance"])
    findings = [dict(f, file=normal_path(f["file"]) or f["file"])
                for f in result.get("findings") or []]
    if "findings" in result:
        record["findings"] = copy.deepcopy(findings)
    if withheld:
        record["withheld"] = withheld
    unfinished = list(result.get("unfinished") or [])
    if unfinished:
        record["unfinished"] = unfinished
    not_plain = [dict(e, file=normal_path(e["file"]) or e["file"])
                 for e in result.get("notPlain") or []]
    if not_plain:
        record["notPlain"] = not_plain
    drawn = facts.get("drawn") is True
    off = _off_kept(result["offDrawing"]) if drawn else []
    screens = result.get("screens") if facts.get("asksScreens") is True else None
    if screens in ("small", "new"):
        record["screens"] = screens
    if off:
        record["offDrawing"] = off
    if screens == "new" and not drawn:
        record["undrawn"] = True
    rating = risk.kept(result.get(risk.FIELD)) if facts.get("asksRisk") is True else None
    if rating is not None:
        # "cleared" is an answer to a flag: beside none it would be there to
        # clear one that the item gets later.
        if not risk.flags(item):
            rating.pop("cleared", None)
        record["risk"] = rating
    said = {"run": run, "verdict": result["verdict"],
            "blockers": sum(1 for f in findings if f["severity"] == "blocker")}
    if facts.get("asksRisk") is True:
        # The level with what code raised, and the review's own word beside it.
        found = risk.rated(dict(item, factory=dict(item.get("factory") or {},
                                                   reviewed=record)), cfg)
        said.update({key: value for key, value in (
            ("risk", found["level"]), ("rated", found["said"]),
            ("raised", found["raised"])) if value})
    if unfinished:
        said["unfinished"] = len(unfinished)
    if not_plain:
        said["notPlain"] = len(not_plain)
    if "screens" in record:
        said["screens"] = record["screens"]
    if off:
        said["offDrawing"] = len(off)
    if "undrawn" in record:
        said["undrawn"] = True
    if withheld:
        said["withheld"] = len(withheld)
    if (result["verdict"] == "pass" and (withheld or off or record.get("undrawn"))
            and not risk.asked(cfg)):
        said["escalated"] = True        # merging by risk, each of them raises the rating instead
    seen = ["reviewed", said]
    if _finish_first(item, cfg, result["verdict"], unfinished):
        answer = build.back(item, cfg, "review", UNFINISHED_PREFIX + evidence(
            findings, unfinished, not_plain, off), now)
        answer["factory"] = dict(answer.get("factory") or {}, reviewed=record)
        answer["events"] = [seen] + list(answer.get("events") or [])
        return noticed.onto(item, answer, ctx, "review")
    if result["verdict"] in ("pass", "escalate"):
        import factory_merge as merge   # here: factory_merge imports this module
        view = dict(item, factory=dict(item.get("factory") or {}, reviewed=record))
        pr = merge.first_record(view, cfg, now)
        # For the weekly note, which counts from the log: why the pull request
        # is a person's, and the classes of the change.
        said.update({key: value for key, value in (
            ("why", list(pr["why"])), ("classes", built.get("classes"))) if value})
        ask, counts = _kept_ask(view, cfg, result, record, pr)
        if ask is not None:
            record["ask"] = ask
        if counts is not None:
            said["ask"] = counts
        return noticed.onto(item, {"stage": "merge", "factory": {"reviewed": record, "pr": pr},
                                   "events": [seen]}, ctx, "review")
    answer = build.back(item, cfg, "review", evidence(
        findings, unfinished, not_plain, [e for e in off if e["real"]]), now)
    answer["factory"] = dict(answer.get("factory") or {}, reviewed=record)
    answer["events"] = [seen] + list(answer.get("events") or [])
    return noticed.onto(item, answer, ctx, "review")


def review_shortcut(item, cfg, data, now, backlog_path):
    """Send an item on to merge with the review it has, when its change was
    only put on a newer base and is the same change (factory_build._carried)
    and passed verification there. None means "run the review". Asked on every
    tick; it reads the row alone and never raises on one of any shape."""
    obj = item.get("factory") if isinstance(item, dict) else None
    obj = obj if isinstance(obj, dict) else {}
    built, verified, record = (obj.get(key) if isinstance(obj.get(key), dict) else {}
                               for key in ("build", "verify", "reviewed"))
    head = built.get("head")
    if not (risk.asked(cfg) and record.get("carried") is True and isinstance(head, str) and head
            and record.get("verdict") == "pass" and record.get("head") == head
            and verified.get("passed") is True and verified.get("head") == head
            and risk.kept(record.get(risk.FIELD)) is not None):
        return None
    import factory_merge as merge       # here: factory_merge imports this module
    pr = merge.first_record(item, cfg, now)
    said = {"head": head, "risk": risk.rated(item, cfg)["level"]}
    if pr["why"]:
        said["why"] = list(pr["why"])
    return {"stage": "merge", "factory": {"pr": pr}, "events": [["review-kept", said]]}


stages.STAGES["review"] = {
    "context": True,
    "shortcut": review_shortcut,
    "prepare": review_prepare,
    "spec": review_spec,
    "input": review_input,
    "result": "structured",
    "validate": review_validate,
    "next": review_next,
}
