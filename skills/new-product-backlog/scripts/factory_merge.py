# skills/new-product-backlog/scripts/factory_merge.py
"""The merge stage: code, not a run. Pure stdlib.

For each item at `merge` the tick's own step (tick_step) pushes the
reviewed commit to the item's factory/ branch, opens or updates its pull
request with `gh`, watches it, and merges it only when every gate passes.
Otherwise the pull request is the operator's, and the row says why. A check
that failed on GitHub is such a reason (checks-failed) and never a return to
build: the failure may have nothing to do with the code (a preview deploy,
for one), and a rebuild cannot fix that. Only a conflict goes back by itself,
and, in a project that merges by risk, a base that moved on.

  gates       a pure function of the row and the config, in the order of
              core.PR_REASONS. A gate that cannot be evaluated (a record
              that is missing, a value of the wrong kind) fails and names
              itself;
  first_record the pull-request record an item arrives at merge with (the
              review stage calls it);
  safe, title, body   the pull request's text, built from validated fields
              only: every text a model or the operator wrote goes through
              safe, so it cannot notify anyone, link an issue or a page,
              carry HTML or Markdown, start a line, or carry a line break,
              a control character or an absolute path;
  push_and_open   the network part of opening: the push and gh;
  record_open the row write after it (the caller holds the write lock);
  view, decide    what GitHub says about an open pull request, and what
              the launcher does about it (decide is pure);
  gh_class    whether a gh failure is GitHub's (transient), an answer
              about this pull request (refused), or not understood;
  open_pr, send_back, pulls   the operator's push, the operator's send
              back with a note, and the list of pull requests status shows;
  tick_step   the step itself.

Merge only what was reviewed, where it was opened, as it was just seen. The
commit pushed is the row's reviewed head, which must be the build's head,
the head verification passed on, and the tip of the item's branch in the
main repository; anything else is the operator's (tip-moved) and nothing is
pushed. A pull request whose head on GitHub is not the one the launcher
pushed, whose base is not the branch it was opened against, that comes
from another repository, or that is a draft, has been taken over: from
then on only its merge or its close is acted on. Before `gh pr merge` the
intent (pr.mergeAsked: the head and the time) is saved on the row under
the write lock, after checking that the row is as it was when GitHub was
read and still decides to merge; a refused save means no call.

No network call (a push, a fetch, gh) is made while the write lock is held:
each row write takes core.write_lock once, outermost, after the call, and
first checks that the item is still at merge since the same moment. A row
that moved meanwhile is left as it is. A failure to reach GitHub or the
remote (TRANSPORT, what gh_class calls transient or does not understand
when reading, and a merge call's failure that github_down names) changes
no row, is recorded as state["mergeError"] and ends the step; it is never
an attempt. Any other git or gh failure belongs to its item: the item is
left as it is, the reason is recorded the same way, and the step goes on
with the next item. mergeError is one fault for as long as it is the same
kind (fault_kind: its text without request ids, numbers and ports), with
one merge-failed event when a new one begins, and it is cleared after
CLEAN_STEPS steps in a row that reached GitHub and met no failure, or at
once by a step that asked nothing of GitHub or the remote (no item needed a
call: none waits, or each waits for the operator; and main is not to be
fetched: not behind, or git.sync off), so a fault that comes and goes is
told once (note_failure). A fault that is one item's ("<id>: ...") clears
the same way once that item's calls answer, or it leaves merge.

This module must not import factory.py at load (factory.py imports it); it
takes _entered, _merged and _parked from it inside the functions that need
them.
"""
from __future__ import annotations

import copy
import fnmatch
import json
import re
from datetime import timedelta
from pathlib import Path

import core
import factory_store as store
import factory_stages as stages     # first of the factory's modules: it loads the rest in order
import factory_asks as asks
import factory_build as build
import factory_deploy as deploy
import factory_doors as doors
import factory_git as fgit
import factory_intake as intake
import factory_noticed as noticed
import factory_risk as risk
import factory_notify as notify
import factory_review as review
import factory_windows as windows
import factory_wireframe
import factory_workspace as ws

UNCLASSED = "(none)"            # build.classes for a path in no class: never a class name
TESTS_CLASS = "tests"
# The class tests is an added file under testPaths whose own name says it is
# a test (matched on the last segment, case as written) and ends in a code
# extension: not a conftest.py, an __init__.py, a runner, a tool's
# configuration (a name with ".config." in it), a fixture or a data file.
TEST_NAMES = ("test_*.py", "*_test.*", "*.test.*", "*.spec.*")
CODE_EXTENSIONS = (".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".rs", ".rb",
                   ".java", ".kt", ".swift", ".c", ".cc", ".cpp", ".cs", ".php", ".sh")
GATES = core.PR_REASONS[:core.PR_REASONS.index("review") + 1]  # what gates() can say
# Once said, kept for as long as the pull request is open.
STICKY = ("checks-missing", "checks-unknown", "checks-timeout", "refused")
# A local record that carries one of these is the operator's: not pushed again.
HELD_LOCAL = ("tip-moved", "branch-exists", "repo-changed", "taken-over")
TRANSPORT = ("network", "timeout", "auth", "missing")   # not the item's fault: mergeError
STEP_ITEMS = 10                 # items at merge looked at in one step, oldest first
SETTLE_MINUTES = 10             # a pull request is this old before any merge
MERGE_RETRIES = 5               # merge calls GitHub could not answer, then refused
WORKFLOWS = ".github/workflows"
TITLE_MAX = 120
BODY_MAX = 60_000
# The last line inside the fold of a body that was cut: the notes may be
# what was lost.
BODY_CUT = ("- The rest of this description was cut. Run factory prs with --full to see "
            "the notes for you to add.")
# The end of the last line: nothing rewrites the text after its push.
BODY_AGE = ("This text is from when the pull request was last pushed. The checks and comments "
            "on this page are newer.")
# safe writes some characters as several (a "&" as "&amp;", a "_" with a
# backslash), so a text of the ask gets this many times its own limit: one
# within its limit is then cut only when it is mostly such characters.
SAFE_ROOM = 2
NAME_MAX = 100                  # a check's or a command's name, a door's name, in the text
ZWSP = "\u200b"                 # breaks a mention, a reference and a link
GH_TIMEOUT = 60
MERGE_TIMEOUT = 120
LEFT_MAX = 20                   # workspace-leftover lines in one event
NOTED_MAX = 50                  # sweep problems remembered
CLOSED_REASON = "the pull request was closed without merging"
NOT_GITHUB = "the remote is not a GitHub repository"
REPO_REFUSED = ("git.remote names {slug} on GitHub, which is not an owner and a name the "
                "factory can record (letters, digits, '.', '-' and '_')")
UNDONE = "could not undo it"    # factory_git: the factory's own merge was left in progress
NOT_SYNCED = "main was not brought up to date"
# Field names checked against the strings of gh 2.x on 2026-12-22 (offline,
# without running it); the real answers are a hand trial.
VIEW_FIELDS = ("state,mergeable,headRefOid,baseRefName,baseRefOid,isCrossRepository,isDraft,"
               "statusCheckRollup,url")
MERGED_AS = ",mergeCommit"      # asked for only where merges wait for deploys
LIST_FIELDS = "number,url,isCrossRepository"
GH_STATES = ("OPEN", "CLOSED", "MERGED")
MERGEABLE = ("MERGEABLE", "CONFLICTING", "UNKNOWN")
# statusCheckRollup, by allow-list: anything else is `unknown`, which never merges.
PASSED_CONCLUSIONS = ("SUCCESS", "NEUTRAL", "SKIPPED")
# A failed check makes the pull request the operator's (checks-failed) for
# as long as it reads failed. It sends nothing back to build.
FAILED_CONCLUSIONS = ("FAILURE", "TIMED_OUT", "STARTUP_FAILURE")
# A run cancelled (by a newer push, by hand) or waiting for an approval says
# nothing of the change yet: waited for, as pending, until the watch limit.
WAITING_CONCLUSIONS = ("CANCELLED", "ACTION_REQUIRED")
PENDING_STATUSES = ("QUEUED", "IN_PROGRESS", "PENDING", "WAITING", "REQUESTED", "EXPECTED")
PASSED_STATES = ("SUCCESS",)
FAILED_STATES = ("FAILURE", "ERROR")
PENDING_STATES = ("PENDING", "EXPECTED")
# What a body line may start with: everything else would be free text. A
# point to look at starts with its number and a bold mark, "1. **".
LINE_STARTS = ("## ", "- ", "Summary: ", "Verdict: ", "Reason: ", "Verification ",
               "Not shown to the reviewer", "Unfinished, by the review", "None.",
               "Built by the backlog factory", "**What changed:** ",
               "Nothing here needs checking", "<details>", "<summary>", "</details>")
_HEX40 = re.compile(r"[0-9a-f]{40}")
# git's words for a push the remote branch's position refused.
_NOT_FAST_FORWARD = re.compile(r"\((fetch first|non-fast-forward|stale info)\)")
# gh's failures, by what it said, read in this order (gh_class). An answer
# about this pull request, first: its words may name a time-out or a limit.
_GH_ANSWER = re.compile(
    r"not mergeable|merge conflict|required status check|status checks? (is|are) "
    r"(required|expected)|review(s)? (is |are )?required|approving review|changes requested|"
    r"protected branch|branch protection|repository rule|rule violation|"
    r"(base|head) branch was modified|head (commit|sha|ref)\b.*(match|modified|changed)|"
    r"expected head|still a draft|is a draft|in draft|merge method|not allowed|not permitted|"
    r"base branch policy|already merged|merge queue|could not resolve to a pullrequest|"
    r"no pull requests? found|hook declined|no commits between", re.I)
# Transient: GitHub could not answer now.
_GH_TRANSIENT = re.compile(
    r"\bHTTP 5\d\d\b|\b5\d\d (Bad Gateway|Service Unavailable|Gateway Time-?out|"
    r"Internal Server Error)|something went wrong|rate limit|abuse detection|"
    r"submitted too quickly|try again later|timed out|timeout|unexpected EOF|"
    r"\bHTTP 429\b|too many requests", re.I)
# Any other 4xx is an answer.
_GH_4XX = re.compile(r"\bHTTP 4\d\d\b", re.I)
# GitHub as a whole is down or has stopped answering this account for now
# (github_down): a gateway, an unavailable service, a rate limit.
_GH_DOWN = re.compile(
    r"\bHTTP 50[234]\b|Bad Gateway|Service Unavailable|Gateway Time-?out|rate limit|"
    r"\bHTTP 429\b|too many requests|abuse detection|submitted too quickly", re.I)
DOWN_KINDS = ("network", "auth", "missing")     # no GitHub, no account, no gh


class TipMoved(fgit.GitError):
    """The item's branch in the main repository is not at the reviewed head."""


class BranchMoved(fgit.GitError):
    """The push was refused because the branch on the remote is not where
    the row says (no pr.head: someone else's branch of that name; with it:
    moved since the last push)."""


class Unreachable(fgit.GhError):
    """gh failed in a way that says GitHub, the network or the account
    cannot be reached (a transport kind, or github_down): the step ends for
    this tick (_gh)."""


def _obj(item) -> dict:
    found = item.get("factory") if isinstance(item, dict) else None
    return found if isinstance(found, dict) else {}


def _rec(obj, key) -> dict:
    found = obj.get(key)
    return found if isinstance(found, dict) else {}


def _commit(value) -> bool:
    return isinstance(value, str) and _HEX40.fullmatch(value) is not None


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _ordered(reasons) -> list:
    """`reasons` without repeats, in the order of core.PR_REASONS."""
    return [r for r in core.PR_REASONS if r in set(reasons)]


def _reading(value):
    """A {head, at} record (pr.noChecks, pr.mergeAsked) and its time, else
    (None, None)."""
    if not (isinstance(value, dict) and _commit(value.get("head"))):
        return None, None
    try:
        return value, store.parse_iso(value.get("at"))
    except (TypeError, ValueError):
        return None, None


# ------------------------------------------------------------ the gates ----

def _test_file(path) -> bool:
    name = path.rsplit("/", 1)[-1] if isinstance(path, str) else ""
    return (any(fnmatch.fnmatchcase(name, pattern) for pattern in TEST_NAMES)
            and name.endswith(CODE_EXTENSIONS) and ".config." not in name)


def path_class(path, status, cfg) -> str | None:
    """The auto-merge class of one changed path: `tests` for a file the
    change adds (status "A") under stages.verify.testPaths whose own name
    is a test file's (TEST_NAMES, CODE_EXTENSIONS); else the first class of merge.classes
    one of whose patterns matches; else None. A test that existed and
    changed is never `tests`."""
    if status == "A" and _test_file(path) and any(
            doors.path_matches(p, path) for p in cfg["stages"]["verify"]["testPaths"]):
        return TESTS_CLASS
    for name, patterns in cfg["merge"]["classes"].items():
        if any(doors.path_matches(p, path) for p in patterns or []):
            return name
    return None


def gates(item, cfg) -> list:
    """The reasons the launcher may not merge `item`, in the order of
    core.PR_REASONS; empty when it may. Pure. A record or a value that
    cannot be read fails its gate. By the project's choice (merge.upTo):
    the rules by kind and size, or the change's rated risk."""
    return _gates_by_kind(item, cfg) if store.merge_level(cfg) == "kinds" \
        else _gates_by_risk(item, cfg)


def _checked(obj) -> list:
    """The gates both ways share: `verify` and `review`, each passed on the
    very commit the build record names."""
    built, verified, reviewed = _rec(obj, "build"), _rec(obj, "verify"), _rec(obj, "reviewed")
    head = built.get("head") if _commit(built.get("head")) else None
    found = []
    if not (verified.get("passed") is True and head and verified.get("head") == head):
        found.append("verify")
    if not (reviewed.get("verdict") in ("pass", "escalate") and head
            and reviewed.get("head") == head):
        found.append("review")
    return found


def _gates_by_risk(item, cfg) -> list:
    """The gates while merge.upTo is a level. What the rules by kind look at
    (files, size, changed tests, who proposed the item, earlier questions) is
    weighed in the rating, and a hard stop raises that to high
    (factory_risk.raised). Left are what the operator said of the item, a
    review that says a person must decide or that something is missing, and
    the two passes."""
    obj = _obj(item)
    reviewed = _rec(obj, "reviewed")
    found = []
    if store.stage_mode(cfg, "merge") != "on":
        found.append("mode")
    if risk.chose_to_merge(item):
        found.append("route")
    if risk.over(item, cfg):
        found.append("risk")
    if reviewed.get("verdict") == "escalate" or reviewed.get("unfinished"):
        found.append("escalated")
    return found + _checked(obj)


def _gates_by_kind(item, cfg) -> list:
    """The gates while merge.upTo is "kinds": the kinds of file, the size, and
    nothing flagged, asked or proposed by the factory itself."""
    obj = _obj(item)
    built, triage, reviewed = _rec(obj, "build"), _rec(obj, "triage"), _rec(obj, "reviewed")
    limits = cfg["merge"]
    found = []
    if store.stage_mode(cfg, "merge") != "on":
        found.append("mode")
    if noticed.proposed(item):
        # Read from the item itself, so no route, Accept or setting takes it
        # away: nobody had read its text before it was built.
        found.append("noticed")
    if triage.get("route") != "hands-off":
        found.append("route")
    classes = built.get("classes")
    if not (isinstance(classes, list) and classes
            and all(isinstance(c, str) and c in limits["auto"] for c in classes)):
        found.append("class")
    if "door" not in built or built.get("door") or "door" not in triage or triage.get("door") \
            or (built.get("instructions") and store.instruction_mode(cfg) != "edit"):
        # The last: an instruction edit made in the mode `edit`, after the
        # switch went back. In `notes` the built-in agent-settings door names
        # these files, and nobody may merge such a change unread.
        found.append("door")
    if built.get("testsChanged") != []:
        found.append("tests-changed")
    if not reviewed or review.person_merges(reviewed) or asks.undrawn(obj):
        found.append("escalated")
    if built.get("triedToPush") is not False:
        found.append("tried-to-push")
    lines, files, binary = built.get("lines"), built.get("files"), built.get("binary")
    if not (_whole(lines) and _whole(files) and binary == 0 and not isinstance(binary, bool)
            and lines <= limits["maxLines"] and files <= limits["maxFiles"]):
        found.append("size")
    return found + _checked(obj)


def would_merge(item, cfg) -> bool:
    """Whether every gate but the mode passes: what merge mode on would do."""
    return not [reason for reason in gates(item, cfg) if reason != "mode"]


def first_record(item, cfg, now) -> dict:
    """The pull-request record an item arrives at merge with. State `local`
    (the reviewed head is not on GitHub yet), on the item's branch, unless
    the row's record is open and already carries the reviewed head. A
    record the row holds keeps its head (the lease of the next push) unless
    its pull request was merged, and its number, address and base while it
    was open or waiting to be pushed again, so a rebuild goes back onto its
    own pull request. Nothing of an earlier watch is kept. Either way `why`
    is gates(item, cfg), and `who` is `factory` when it is empty."""
    obj = _obj(item)
    old = _rec(obj, "pr")
    record = {"state": "local", "since": store.iso(now), "branch": ws.branch_name(item)}
    state = old.get("state")
    if state in ("open", "local", "closed") and _commit(old.get("head")):
        record["head"] = old["head"]
    if state in ("open", "local"):
        for key in ("base", "number", "url", "repo"):
            if key in old:
                record[key] = old[key]
        if state == "open" and record.get("head") == _rec(obj, "reviewed").get("head") \
                and "number" in record:
            record["state"] = "open"
    why = gates(item, cfg)
    record["who"] = "operator" if why else "factory"
    record["why"] = why
    return record


# ------------------------------------------------------------- the text ----

_HTML = {"&": "&amp;", "<": "&lt;", ">": "&gt;"}
_MARKDOWN = set("\\`*_~|[]!")         # backslash-escaped wherever they are
_LEADING = set("#-+=")                # backslash-escaped at the start of a text
_ORDERED = re.compile(r"\d+[.)]")     # 1. or 1) at the start: a list


def _pieces(line, markdown) -> list:
    """What safe writes for each character of `line`, one string each, so a
    cut never splits one."""
    ordered = _ORDERED.match(line) if markdown else None
    out = []
    for i, c in enumerate(line):
        nxt = line[i + 1] if i + 1 < len(line) else ""
        if markdown and c in _HTML:
            piece = _HTML[c]
        elif markdown and (c in _MARKDOWN or (i == 0 and c in _LEADING)
                           or (ordered and i == ordered.end() - 1)):
            piece = "\\" + c
        else:
            piece = c
        if c == "@" or (c == "#" and nxt.isdigit()) or (c == ":" and line[i + 1:i + 3] == "//"):
            piece += ZWSP               # a mention, an issue, a link
        elif c == "." and line[max(0, i - 3):i].lower() == "www":
            piece = ZWSP + piece        # www.x: a link
        elif c == "-" and line[max(0, i - 2):i].lower() == "gh" and nxt.isdigit():
            piece = ZWSP + piece        # GH-12: an issue
        out.append(piece)
    return out


def safe(text, limit, markdown=True) -> str:
    """`text` as one plain line (factory_notify.plain: no control or format
    character, no line break, an absolute path cut to its last segment),
    made harmless on GitHub, cut to `limit` characters. A zero-width space
    after every @, after a # that a digit follows and after the : of ://,
    and before the . of www. and the - of GH- before a digit: no mention,
    no issue reference (none closes an issue), no link and no image. With
    `markdown` (a pull request's body), & < > are written as &amp; &lt;
    &gt; (no tag, no character reference), each of \\ ` * _ ~ | [ ] ! with
    a backslash, and a # - + = or the . or ) of a number that starts the
    text with a backslash, so it starts no heading, list or quote. Without
    (a title, which GitHub shows as plain text) only the zero-width spaces
    are added. A cut keeps whole characters' writings and ends "..."."""
    pieces = _pieces(notify.plain(text, limit, keep_links=True), markdown)
    if sum(len(p) for p in pieces) <= limit:
        return "".join(pieces)
    out, used, room = [], 0, max(0, limit - 3)
    for piece in pieces:
        if used + len(piece) > room:
            break
        out.append(piece)
        used += len(piece)
    return "".join(out).rstrip() + "..."


def title(item) -> str:
    """`<id>: <name>`, made safe for a title, at most TITLE_MAX characters."""
    return safe(f"{item.get('id')}: {item.get('name') or ''}", TITLE_MAX, markdown=False)


def _list(value) -> list:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _texts(value) -> list:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _answered(decision) -> tuple:
    """(what was answered, by whom) of a decision, in words."""
    answer = decision.get("answer")
    if not isinstance(answer, dict):
        return "not answered", None
    if "option" in answer:
        label = next((o.get("label") for o in _list(decision.get("options"))
                      if o.get("key") == answer["option"]), None)
        said = f"option {answer['option']}" + (f", {label}" if label else "")
    else:
        said = answer.get("text") or ""
    by = {"operator": "the operator", "default": "its default, at the deadline",
          "precedent": "a precedent", "factory": "the factory"}.get(str(answer.get("by")))
    return said, by


def notes(item) -> dict:
    """What the build and the review left for the operator, read from the
    row as it is (it can arrive with a pull, so every shape is checked and
    a wrong one is left out): the build's method (`direct` unless the record
    says `full`), its notes for the instruction files ("docNotes": file and
    text), the surfaces it left out ("leftOut": kind, name, why) and what
    the review found unfinished. Nothing here is made safe: body does that
    for the pull request, the command line and the tab for themselves."""
    obj = _obj(item)
    built, reviewed = _rec(obj, "build"), _rec(obj, "reviewed")
    doc = [{"file": n["file"], "text": n["text"]} for n in _list(built.get("docNotes"))
           if isinstance(n.get("file"), str) and isinstance(n.get("text"), str)
           ][:core.DOC_NOTES_MAX]
    left = [{"kind": s["kind"], "name": s["name"],
             "why": s["why"] if isinstance(s.get("why"), str) else ""}
            for s in _list(built.get("surfaces"))
            if s.get("status") == "left-out"
            and isinstance(s.get("kind"), str) and isinstance(s.get("name"), str)
            ][:core.SURFACES_MAX]
    return {"method": "full" if built.get("method") == "full" else "direct",
            "docNotes": doc, "leftOut": left,
            "unfinished": _texts(reviewed.get("unfinished"))[:core.UNFINISHED_MAX]}


def instruction_words(entry) -> str:
    """One instruction file a build edited, in words: "changes <file>
    (+<added>, -<deleted>)", from one {"file", "added", "deleted"}. What
    `factory prs` and the tab's pull-request row say under a pull request.
    Not made safe: the command line prints it through _shown and the tab
    puts it in textContent."""
    return f"changes {entry['file']} (+{entry['added']}, -{entry['deleted']})"


def instruction_notes(item) -> dict:
    """The instruction files the build edited and what the review said of
    their lines, read from the row as it is (it can arrive with a pull, so
    every shape is checked and a wrong one is left out):
    {"instructions": [{"file", "added", "deleted"}] (build.instructions, at
    most core.INSTRUCTION_FILES_MAX), "instructionWords": one
    instruction_words sentence per entry, in the same order, "notPlain":
    [{"file", "text", "why"}] (reviewed.notPlain, at most
    core.NOT_PLAIN_MAX)}. All three are empty for a row built in the mode
    `notes` and for one built before the mode existed, so nothing shown
    from them changes for such a row. Nothing here is made safe."""
    obj = _obj(item)
    built, reviewed = _rec(obj, "build"), _rec(obj, "reviewed")
    edits = [{"file": e["file"], "added": e["added"], "deleted": e["deleted"]}
             for e in _list(built.get("instructions"))
             if isinstance(e.get("file"), str) and e["file"]
             and _whole(e.get("added")) and _whole(e.get("deleted"))
             ][:core.INSTRUCTION_FILES_MAX]
    odd = [{"file": n["file"], "text": n["text"], "why": n["why"]}
           for n in _list(reviewed.get("notPlain"))
           if all(isinstance(n.get(key), str) for key in ("file", "text", "why"))
           ][:core.NOT_PLAIN_MAX]
    return {"instructions": edits, "instructionWords": [instruction_words(e) for e in edits],
            "notPlain": odd}


def off_drawing(item) -> list:
    """[{"what", "why"}]: how the review says the change differs from the
    approved drawing (reviewed.offDrawing, at most core.OFF_DRAWING_MAX), read
    from the row as it is. Empty for a row without it. Not made safe."""
    return [{"what": entry["what"], "why": entry["why"]}
            for entry in _list(_rec(_obj(item), "reviewed").get("offDrawing"))
            if isinstance(entry.get("what"), str) and isinstance(entry.get("why"), str)
            ][:core.OFF_DRAWING_MAX]


def _section(heading, lines) -> list:
    return [f"## {heading}", ""] + (lines or ["None."]) + [""]


def _ask(item, cfg) -> dict:
    """The ask as the pull request's text says it: factory_asks.pull_ask of
    the row as it stands once the branch is pushed. The row still says
    `local` while the text is written, but whoever reads the text reads it
    beside the merge button: so the verb is "merge". And the reasons of
    factory_asks.LATE are left out. Most come from watching GitHub: such a
    one may be about the push before this one, and nothing takes it out of
    the text when it is over; GitHub shows a failed check and a conflict by
    itself. `verify` and `review` are in LATE too, and come from the gates:
    a row with either is never pushed (_rows_agree), so no text is written
    for it."""
    obj = _obj(item)
    pr = _rec(obj, "pr")
    why = pr.get("why") if isinstance(pr.get("why"), list) else []
    pr = dict(pr, state="open", why=[r for r in why if r not in asks.LATE])
    ask = asks.pull_ask(dict(item, factory=dict(obj, pr=pr)), cfg)
    # What was noticed along the way is not in this text's detail: a weakness
    # nobody has fixed yet does not belong on a page that may be public.
    ask["detail"].pop("noticed", None)
    return ask


def _ask_point(point) -> str:
    """One point of the ask: its title in bold, by this code's own marks
    around a safe text, then its text when it has one."""
    text = safe(point["text"], SAFE_ROOM * core.ASK_TEXT_MAX)
    return f"**{safe(point['title'], SAFE_ROOM * core.ASK_TITLE_MAX)}**" \
        + (f" {text}" if text else "")


def _ask_section(ask) -> list:
    """The lines the pull request's text opens with, from _ask's answer. The
    headings are factory_asks.lines' own, taken in its order (a part with
    nothing in it has none), so GitHub says what the tab and the command
    line say. Each has a plain one to fall back on: the branch is pushed by
    now, and nothing here may raise."""
    heads = iter([text for kind, text in asks.lines(ask) if kind == "head"])
    out = ["**What changed:** " + safe(ask["changed"], SAFE_ROOM * core.ASK_CHANGED_MAX), ""]
    if ask["look"]:
        out += [f"## {next(heads, 'Before you merge')}", ""]
        out += [f"{n}. {_ask_point(p)}" for n, p in enumerate(ask["look"], 1)] + [""]
    if ask["know"]:
        out += [f"## {next(heads, 'Good to know')}", ""]
        out += [f"- {_ask_point(p)}" for p in ask["know"]] + [""]
    if ask["after"]:
        out += [f"## {next(heads, 'After merging')}", ""]
        out += [f"- {safe(line, SAFE_ROOM * core.ASK_AFTER_MAX)}" for line in ask["after"]] + [""]
    if ask["standing"]:
        # Last, as in factory_asks.lines: it may speak of "what is noted
        # above". Every sentence it can be is code's own.
        out += [ask["standing"], ""]
    return out


def body(item, cfg) -> str:
    """The pull request's Markdown, from the row's validated fields and the
    config only. It opens with the ask (_ask, _ask_section): what changed,
    what to look at before the merge, what is good to know, what is left to
    do after it. Everything else is the detail (_detail), closed inside one
    fold whose summary counts what is there, and a last line names the item
    and says how old the text is.

    Every text anyone but this code wrote goes through safe, and follows a
    mark this code wrote on the same line (LINE_STARTS, or a number and a
    bold mark). At most BODY_MAX characters: what is too long is cut inside
    the fold, at the end of a line, with BODY_CUT; the ask, the fold's end
    and the last line are always whole."""
    ask = _ask(item, cfg)
    counts = next((text for kind, text in asks.lines(ask) if kind == "detail"), "Full detail")
    top = "\n".join(_ask_section(ask)
                    + ["<details>", f"<summary>{counts}</summary>", "", ""])
    end = (f"\n</details>\n\nBuilt by the backlog factory from {safe(item.get('id'), 20)}. "
           + BODY_AGE)
    detail = _detail(item)
    room = BODY_MAX - len(top) - len(end)
    if len(detail) > room:
        kept = detail[:room - len(BODY_CUT) - 3]
        detail = kept[:max(0, kept.rfind("\n"))] + "\n\n" + BODY_CUT + "\n"    # whole lines only
    return top + detail + end


def _recorded(item, say) -> list:
    """[(heading, lines)]: the choices the build made, the decisions, the
    assumptions and what was left out on purpose (the follow-ups, then the
    surfaces), in the order they are shown and as many of each as
    factory_asks._detail counts. A decision or an assumption with a `detail`
    (the exact technical meaning of its question) has one line more under
    it, "Detail: <detail>", which counts as no record. The one reading of
    them: the pull request's text takes it with `say` = safe,
    detail_sections with plain lines.
    `say(text, limit)` bounds every text anyone but this code wrote."""
    obj = _obj(item)
    built = _rec(obj, "build")
    decided, assumed = [], []

    def add(lines, record, answer, by=None):
        lines.append(asks.joined(say(record.get("question"), core.QUESTION_MAX), answer)
                     + (f" (answered by {by})" if by else ""))
        detail = record.get("detail")
        if isinstance(detail, str) and store.one_line(detail):
            lines.append("Detail: " + say(detail, core.DETAIL_MAX))

    for decision in _list(obj.get("decisions")):
        said, by = _answered(decision)
        add(decided, decision, say(said, core.WRITTEN_ANSWER_MAX), by)
    for assumption in _list(obj.get("assumptions")):
        add(assumed, assumption, say(assumption.get("answer"), core.ENTRY_ANSWER_MAX))
    return [
        ("Choices the build made", [
            asks.joined(say(c.get("question"), core.QUESTION_MAX),
                        say(c.get("choice"), core.CHOICE_MAX))
            + f". Why: {say(c.get('why'), core.WHY_MAX)}" for c in _list(built.get("choices"))]),
        ("Decisions", decided),
        ("Assumptions", assumed),
        ("Left out on purpose",
         [say(f, core.FOLLOW_UP_MAX) for f in _texts(built.get("followUps"))]
         + [f"{say(s['kind'], 20)}, {say(s['name'], core.SURFACE_NAME_MAX)}: "
            f"{say(s['why'], core.SURFACE_WHY_ROW_MAX)}" for s in notes(item)["leftOut"]])]


def detail_sections(item, cfg) -> list:
    """[{"head", "lines"}]: what _recorded reads, as plain text for the
    command line and the tab, and last what was noticed along the way
    (asks.noticed_lines), which GitHub is never told. A section with nothing
    in it is left out. Each
    text is one bounded line (store.one_line) and not safe's: the zero-width
    spaces safe adds even without Markdown are for GitHub, and would be
    copied out of a terminal unseen. Never raises on a row of any shape."""
    return [{"head": head, "lines": lines}
            for head, lines in _recorded(item, store.one_line)
            + [(asks.NOTICED["head"], asks.noticed_lines(item, cfg))] if lines]


def _detail(item) -> str:
    """What stands inside the fold: the build's summary, its choices, the
    decisions and assumptions, each verification command and whether it
    passed (never its output), the review, the flags in plain words, and
    what was left out on purpose. Also: the notes for the project's
    instruction files under "For you to add" (the operator applies them,
    before or after the merge: nothing holds the pull request for them),
    what the review found unfinished, how the change differs from the
    approved drawing (off_drawing), and the surfaces the build left out.
    One line says that a mock page guided the look, when one did; nothing of
    the page is here.
    For a build that edited instruction files (instruction_notes; only in
    the mode `edit`), a section "Instruction files changed" before "For you
    to add", one line per file with git's two counts, and, when the review
    found lines that are not plain facts, a section "Instruction lines to
    read" after it. Neither section is written for any other row. Ends with
    a line end. Until release 0.20.0 this was the whole text."""
    obj = _obj(item)
    mine = notes(item)
    theirs = instruction_notes(item)
    built, triage = _rec(obj, "build"), _rec(obj, "triage")
    verified, reviewed = _rec(obj, "verify"), _rec(obj, "reviewed")
    out = ["Summary: " + safe(built.get("summary") or "The build gave no summary.",
                              core.SUMMARY_MAX), ""]
    if factory_wireframe.mock_guided(obj):
        out += [asks.MOCK_GUIDED, ""]
    *recorded, left_out = [(head, [f"- {line}" for line in lines])
                           for head, lines in _recorded(item, safe)]
    for head, lines in recorded:
        out += _section(head, lines)
    checked = ["Verification passed." if verified.get("passed") is True
               else "Verification did not pass."]
    commands = _list(verified.get("commands"))
    for command in commands:
        if command.get("timedOut"):
            word = "failed (timed out)"
        else:
            word = "passed" if command.get("exit") == 0 else "failed"
        checked.append(f"- {safe(command.get('name'), NAME_MAX)}: {word}")
    if not commands:
        checked.append("- No command was run.")
    if verified.get("baseTests") in core.BASE_TESTS:
        checked.append("- The existing tests this change edits, run as they were before it: "
                       + ("passed" if verified["baseTests"] == "pass" else "failed"))
    out += _section("Verification", checked)
    said = [f"Verdict: {safe(reviewed.get('verdict') or 'none', 20)}."]
    if reviewed.get("reason"):
        said.append("Reason: " + safe(reviewed["reason"], core.REVIEWED_REASON_MAX))
    for finding in _list(reviewed.get("findings")):
        line = finding.get("line")
        where = safe(finding.get("file"), core.PATH_MAX) + (f":{line}" if _whole(line) else "")
        said.append(f"- {safe(finding.get('severity'), 20)} {where}: "
                    f"{safe(finding.get('text'), core.FINDING_TEXT_MAX)}")
    withheld = _texts(reviewed.get("withheld"))
    if withheld:
        said.append("Not shown to the reviewer, so a person merges this:")
        said += [f"- {safe(w, core.WITHHELD_TEXT_MAX)}" for w in withheld]
    if mine["unfinished"]:
        said.append("Unfinished, by the review:")
        said += [f"- {safe(text, core.UNFINISHED_TEXT_MAX)}" for text in mine["unfinished"]]
    differs = off_drawing(item)
    if differs:
        said.append("Different from the approved drawing:")
        said += [f"- {safe(e['what'], core.OFF_DRAWING_TEXT_MAX)} "
                 f"(why: {safe(e['why'], core.OFF_DRAWING_TEXT_MAX)})" for e in differs]
    out += _section("Review", said)
    flags = []
    door = triage.get("door") or built.get("door")
    if isinstance(door, dict):
        flags.append(f"- It touches a one-way door: {safe(door.get('name'), NAME_MAX)}.")
    tests = _texts(built.get("testsChanged"))
    if tests:
        flags.append(f"- It changes existing tests: {safe(', '.join(tests), 1000)}.")
    if built.get("triedToPush") is True:
        flags.append("- The build tried to push, and was stopped.")
    if reviewed.get("verdict") == "escalate":
        flags.append("- The review asked for a person to decide.")
    if mine["unfinished"]:
        flags.append("- The review found the change unfinished.")
    if asks.undrawn(obj):
        flags.append("- It has a new or rearranged screen whose drawing was not approved.")
    if mine["method"] == "full" and built.get("reviewedLast") is False:
        flags.append("- Inside the build, nobody reviewed its last changes.")
    if built.get("replayed") is True:
        flags.append("- Code replayed an earlier build of this item onto a newer base.")
    if withheld:
        flags.append("- The reviewer was not shown all of the change.")
    out += _section("Flags", flags)
    if theirs["instructions"]:
        out += _section("Instruction files changed", [
            f"- {safe(e['file'], core.PATH_MAX)}: {e['added']} "
            f"{'line' if e['added'] == 1 else 'lines'} added, {e['deleted']} removed"
            for e in theirs["instructions"]])
    if theirs["notPlain"]:
        out += _section("Instruction lines to read", [
            f"- {safe(n['file'], core.PATH_MAX)}: {safe(n['text'], core.NOT_PLAIN_TEXT_MAX)} "
            f"(why: {safe(n['why'], core.NOT_PLAIN_WHY_MAX)})" for n in theirs["notPlain"]])
    out += _section("For you to add", [
        f"- {safe(note['file'], core.PATH_MAX)}: {safe(note['text'], core.DOC_NOTE_MAX)}"
        for note in mine["docNotes"]])
    out += _section(*left_out)
    return "\n".join(out)               # out ends with an empty line


# ------------------------------------------------------------ gh itself ----

def gh_class(error) -> str:
    """`transient` (GitHub could not answer now: a transport kind, a 5xx, a
    429 or a rate limit, "something went wrong"), `refused` (an answer
    about this pull request: not mergeable, a required check or review, a
    protected branch, a rule, a draft, a head that moved, any other 4xx),
    or `unclear`. A transport kind is read first, then the answer's words,
    then the transient ones, then the 4xx."""
    if error.kind in TRANSPORT:
        return "transient"
    if _GH_ANSWER.search(error.text):
        return "refused"
    if _GH_TRANSIENT.search(error.text):
        return "transient"
    return "refused" if _GH_4XX.search(error.text) else "unclear"


def github_down(error) -> bool:
    """Whether a gh failure says GitHub, the network or the account is
    unavailable as a whole (a network failure, a login, no gh, a 502, 503
    or 504, a 429 or a rate limit), so asking about the next pull request
    would fail too. A time-out, a 500, "something went wrong" and what is
    not understood may be this one pull request's: not down."""
    if error.kind in DOWN_KINDS:
        return True
    if error.kind in TRANSPORT or _GH_ANSWER.search(error.text):
        return False
    return _GH_DOWN.search(error.text) is not None


def _gh(args, timeout=GH_TIMEOUT, input=None) -> str:
    """fgit.gh for reading and opening. A failure of a transport kind, or
    one that says GitHub is down as a whole (github_down), is Unreachable:
    the step ends, and nothing is the item's. Any other (an answer, a 500,
    a sentence the sorter does not know) is raised as it is: that item's
    problem, and the walk goes on to the next."""
    try:
        return fgit.gh(args, timeout=timeout, input=input)
    except fgit.GhError as e:
        if e.kind in TRANSPORT or github_down(e):
            raise Unreachable(e.kind, e.text) from None
        raise


# ------------------------------------------------------- opening, by gh ----

def _repo(root, cfg) -> str:
    """The remote's owner/name on GitHub, else GitError("other", NOT_GITHUB);
    a slug core.is_repo refuses is GitError("other", REPO_REFUSED), before
    it can reach a row (pr.repo), whose write would then fail on every tick
    (re-review 3, Minor 10)."""
    slug = fgit.remote_slug(root, cfg["git"]["remote"])
    if slug is None:
        raise fgit.GitError("other", NOT_GITHUB)
    if not core.is_repo(slug):
        raise fgit.GitError("other", REPO_REFUSED.format(slug=store.one_line(slug, 300)))
    return slug


def _rows_agree(item) -> bool:
    """The pure half of _pushable: at merge, built, its verify record passed
    on the build's head, and its review of that head passed or escalated."""
    obj = _obj(item)
    built, verified, reviewed = _rec(obj, "build"), _rec(obj, "verify"), _rec(obj, "reviewed")
    head = built.get("head")
    return (obj.get("stage") == "merge" and built.get("outcome") == "built" and _commit(head)
            and verified.get("passed") is True and verified.get("head") == head
            and reviewed.get("head") == head
            and reviewed.get("verdict") in ("pass", "escalate"))


def _pushable(root, item) -> tuple:
    """(head, branch) of an item that may be pushed: the records agree
    (_rows_agree), and its branch in the main repository is at the build's
    head. Else GitError("refused", ...), TipMoved for the last: nothing is
    pushed."""
    if not _rows_agree(item):
        raise fgit.GitError("refused", "the row has no passing verification and review of "
                                       "one built commit: nothing is pushed")
    head = _rec(_obj(item), "build").get("head")
    branch = ws.branch_name(item)
    try:
        fgit.check_factory_branch(branch)
    except ValueError:
        raise fgit.GitError("refused", "the row's branch is not a factory/ branch: "
                                       "nothing is pushed") from None
    tip = fgit.head_of(root, f"refs/heads/{branch}")
    if tip != head:
        raise TipMoved("refused", f"the branch {branch} is not at the reviewed commit "
                                  f"{head[:12]}: nothing is pushed")
    return head, branch


def _json(out, what):
    try:
        return json.loads(out)
    except ValueError:
        raise fgit.GhError("other", f"{what} gave an answer that is not JSON") from None


PR_NUMBER_MAX = 10 ** 9
# A pull request's address as GitHub gives it: plain https on github.com
# (repo_slug knows no other host), the owner and the name in the letters,
# digits, ".", "-" and "_" GitHub allows, then /pull/<number>. Nothing else:
# no query, no fragment, no port, no user, no space, no control or format
# character (a bidi override such as U+202E would reorder what is printed).
_PR_URL = re.compile(r"https://github\.com/([A-Za-z0-9._-]+)/([A-Za-z0-9._-]+)/pull/([1-9][0-9]*)",
                     re.ASCII)


def pr_fact(entry) -> bool:
    """Whether gh's {"number", "url"} of a pull request may be stored and
    shown: a whole number from 1 to PR_NUMBER_MAX (not a bool) and an
    address _PR_URL matches in full, at most core.URL_MAX characters, whose
    number is that number. Anything else is an answer not understood. The
    one rule: what gh answers is stored only so, and Telegram shows an
    address only so (factory_notify)."""
    url = entry.get("url") if isinstance(entry, dict) else None
    number = entry.get("number") if isinstance(entry, dict) else None
    if not (isinstance(number, int) and not isinstance(number, bool)
            and 1 <= number <= PR_NUMBER_MAX):
        return False
    found = _PR_URL.fullmatch(url) if isinstance(url, str) and len(url) <= core.URL_MAX else None
    return (found is not None and found.group(3) == str(number)
            and not any(set(part) == {"."} for part in found.group(1, 2)))


def _open_one(repo, branch):
    """{"number", "url"} of an open pull request from `branch` of this
    repository, else None. One from another repository (a fork's branch of
    the same name), or one gh does not say is from this one, is never
    adopted."""
    out = _gh(["pr", "list", "--repo", repo, "--head", branch, "--state", "open",
               "--json", LIST_FIELDS])
    found = _json(out, "gh pr list")
    if not (isinstance(found, list) and all(pr_fact(entry) for entry in found)):
        raise fgit.GhError("other", "gh pr list gave an answer that is not a list of "
                                    "pull requests")
    ours = [entry for entry in found if entry.get("isCrossRepository") is False]
    return {"number": ours[0]["number"], "url": ours[0]["url"]} if ours else None


_ALREADY = re.compile(r"\balready exists\b", re.I)    # gh pr create: one is open for it


def _at_head(seen, head) -> bool:
    """Whether a pull request GitHub describes as `seen` is open, from this
    repository, at `head`: one that may be adopted."""
    return seen["state"] == "OPEN" and seen["cross"] is False and seen["head"] == head


def _push(root, remote, branch, lease, head) -> None:
    """Push `head` to `branch` on `remote`, with the lease `lease` (pr.head)
    when it is a commit. When the remote's branch refuses it (it is not
    where the lease says, or, with no lease, it exists), the remote is
    asked where the branch is (factory_git.remote_branch, outside every
    lock): at `head` already, the push is done; absent (a pull request
    closed and its branch deleted on GitHub), it is pushed again expecting
    no branch; anywhere else, BranchMoved."""
    try:
        fgit.push(root, remote, branch, lease=lease if _commit(lease) else None, commit=head)
        return
    except fgit.GitError as e:
        if not (e.kind == "refused" and _NOT_FAST_FORWARD.search(e.text)):
            raise
        refused = e
    there = fgit.remote_branch(root, remote, branch)
    if there == head:
        return
    if there is not None:
        raise BranchMoved(refused.kind, refused.text)
    try:
        fgit.push(root, remote, branch, lease=fgit.NO_BRANCH, commit=head)
    except fgit.GitError as e:
        if e.kind == "refused" and _NOT_FAST_FORWARD.search(e.text):
            raise BranchMoved(e.kind, e.text) from None     # created meanwhile
        raise


def push_and_open(backlog_path, item, cfg) -> dict:
    """Push the item's reviewed head to its branch on the remote (with the
    lease pr.head when one was pushed before), then update the open pull
    request from that branch, or create one against git.branch. When gh pr
    create answers that one already exists (another push opened it in the
    meantime: the tick's and the operator's can race), that pull request is
    adopted if it is open, this repository's and at the head just pushed;
    otherwise the answer is raised as it was. Takes no lock: the network
    part. Every gh call names --repo, so gh never runs
    git in the main repository. Returns {"number", "url", "head", "base"}.
    Raises GitError (GhError for gh): kind other with NOT_GITHUB for a
    remote not on GitHub; refused for a row or a branch that may not be
    pushed (TipMoved: the branch is not at the reviewed head; BranchMoved:
    the remote's branch is not where the row says); Unreachable when gh
    could not be answered. "repo" is the owner/name it was opened in
    (pr.repo)."""
    root = stages.project_root(Path(backlog_path).resolve())
    repo = _repo(root, cfg)
    head, branch = _pushable(root, item)
    _push(root, cfg["git"]["remote"], branch, _rec(_obj(item), "pr").get("head"), head)
    found = _open_one(repo, branch)
    text = body(item, cfg)
    if found is not None:
        _gh(["pr", "edit", str(found["number"]), "--repo", repo, "--title", title(item),
             "--body-file", "-"], input=text)
    else:
        try:
            _gh(["pr", "create", "--repo", repo, "--base", cfg["git"]["branch"],
                 "--head", branch, "--title", title(item), "--body-file", "-"], input=text)
        except fgit.GhError as e:
            if not _ALREADY.search(e.text):
                raise
            # Another push (the tick's, or the operator's) opened it in the
            # meantime: adopt it if it is this repository's, at the head
            # just pushed. Otherwise the answer stands.
            found = _open_one(repo, branch)
            if found is None or not _at_head(view(repo, found["number"]), head):
                raise
        found = found or _open_one(repo, branch)
        if found is None:
            raise fgit.GhError("other", "gh pr create left no open pull request")
    return {"number": found["number"], "url": found["url"], "head": head,
            "base": cfg["git"]["branch"], "repo": repo}


WATCH_KEYS = ("seen", "checksSince", "noChecks", "mergeAsked", "takenOver", "wouldMerge")


def _opened_here(pr, facts) -> None:
    """pr.repo from the facts of an opening: the repository it was opened
    in. A pull request's number is believed only there (opened_in)."""
    repo = facts.get("repo") if isinstance(facts, dict) else None
    if core.is_repo(repo):
        pr["repo"] = repo
    else:
        pr.pop("repo", None)


def opened_in(pr):
    """The owner/name of the repository a pull-request record's number
    belongs to: pr.repo, else the owner/name of pr.url when pr_fact accepts
    it, else None (a row from before pr.repo with no address to read: the
    remote's slug is taken as it is the first time it is seen, and recorded
    at that view)."""
    repo = pr.get("repo") if isinstance(pr, dict) else None
    if isinstance(repo, str) and repo:
        return repo
    if isinstance(pr, dict) and pr_fact({"number": pr.get("number"), "url": pr.get("url")}):
        found = _PR_URL.fullmatch(pr["url"])
        return f"{found.group(1)}/{found.group(2)}"
    return None


def _same_repo(one, two) -> bool:
    """GitHub's owner/name compare without case."""
    return isinstance(one, str) and isinstance(two, str) and one.lower() == two.lower()


def own_address(pr) -> bool:
    """Whether a pull-request record's (or a pulls entry's) url may be shown
    as the link to its pull request: pr_fact with its number, and, when it
    carries repo, an address in that repository (_same_repo). Why: an
    address on a row that arrived with a pull can be another repository's
    pull request of the same number (re-review B-3)."""
    if not (isinstance(pr, dict) and pr_fact({"number": pr.get("number"), "url": pr.get("url")})):
        return False
    repo = pr.get("repo")
    if repo is None:
        return True
    found = _PR_URL.fullmatch(pr["url"])
    return _same_repo(repo, f"{found.group(1)}/{found.group(2)}")


def record_open(backlog_path, item_id, facts, now, since=None) -> dict:
    """Write the pull request push_and_open opened: pr.state open, since now,
    with its number, address, head and base, and nothing of an earlier
    watch. The caller holds core.write_lock. intake.Changed when the item is
    gone, is no longer at merge, or (with `since`) has another stageSince."""
    path = Path(backlog_path).resolve()
    data = core.load(path)
    try:
        item = core.get_item(data, item_id)
    except core.BacklogError:
        raise intake.Changed(f"{item_id} is gone") from None
    obj = _obj(item)
    if obj.get("stage") != "merge" or (since is not None and obj.get("stageSince") != since):
        raise intake.Changed(f"{item_id} has moved since: nothing was written")
    pr = {k: v for k, v in _rec(obj, "pr").items() if k not in WATCH_KEYS}
    pr.update(state="open", since=store.iso(now), branch=pr.get("branch") or ws.branch_name(item),
              base=facts["base"], number=facts["number"], url=facts["url"], head=facts["head"])
    _opened_here(pr, facts)
    core.set_factory(data, item_id, dict(obj, pr=pr))
    core.save(path, data)
    return {"item": item_id, "line": f"factory: {item_id} pull request #{facts['number']} opened",
            "events": [["pr-opened", {"item": item_id, "number": facts["number"]}]]}


def record_pushed(backlog_path, item_id, facts, now, since=None) -> dict:
    """The operator's push, written: record_open, and when the item moved
    during the push (intake.Changed) but is still in the factory and open,
    the pull request is recorded on it where it is now: pr.state open with
    its number, address, head and base, nothing else of the row changed
    and its stage kept (a watch of another pull request is dropped). The
    pull request is on GitHub whatever the row did; this keeps it on the
    row, and the merge step, the tab and status see it. Returns
    {"item", "line", "events", "moved"}: moved is None after record_open,
    else the message to give the operator (the caller still answers that
    the item moved). intake.Changed, writing nothing, when the item is gone,
    left the factory or is closed; it names the pull request to close.
    Facts that are not a pull request (pr_fact) are a BacklogError and
    nothing is written. The caller holds core.write_lock, once, around it.
    Every message is one clean line (store.one_line)."""
    if not (isinstance(facts, dict) and pr_fact(facts)):
        raise core.BacklogError(f"{item_id}: the pull request gh named is not one the factory "
                                "understands: nothing was written")
    named = f"{item_id}: pull request #{facts['number']} ({facts['url']}) is open on GitHub"
    try:
        result = record_open(backlog_path, item_id, facts, now, since)
    except intake.Changed:
        pass
    else:
        return dict(result, moved=None)
    path = Path(backlog_path).resolve()
    data = core.load(path)
    try:
        row = core.get_item(data, item_id)
    except core.BacklogError:
        row = None
    obj = _obj(row) if row is not None else {}
    if not obj or row.get("status") in ("shipped", "discarded"):
        where = ("is gone" if row is None else
                 f"is already {row['status']}" if obj else "is no longer in the factory")
        raise intake.Changed(store.one_line(
            f"{named}, but {item_id} {where}, so nothing was written: close the pull request on "
            "GitHub if it is not wanted", 1000))
    old = _rec(obj, "pr")
    pr = {k: v for k, v in old.items()
          if old.get("number") == facts["number"] or k not in WATCH_KEYS}
    pr.update(state="open", since=store.iso(now), branch=old.get("branch") or ws.branch_name(row),
              base=facts["base"], number=facts["number"], url=facts["url"], head=facts["head"])
    _opened_here(pr, facts)
    core.set_factory(data, item_id, dict(obj, pr=pr))
    core.save(path, data)
    stage = obj.get("stage")
    return {"item": item_id,
            "line": f"factory: {item_id} pull request #{facts['number']} recorded at "
                    f"{asks.stage_name(stage)}",
            "events": [["pr-opened", {"item": item_id, "number": facts["number"],
                                      "stage": stage}]],
            "moved": store.one_line(
                f"{named}, but {item_id} has moved since (it is now at "
                f"{asks.stage_since(obj)}): the pull request is "
                "recorded on it there and the item was not moved; look at it again", 1000)}


# ------------------------------------------------- the operator's actions ----

def _operators_row(data, item_id, since, what):
    """(row, factory object) of an item the operator acts on at merge, as
    the operator saw it (`since`, its stageSince). intake.Changed when it
    moved; BacklogError when it is not at merge."""
    if since is not None and not isinstance(since, str):
        raise core.BacklogError("since must be a string")
    row = core.get_item(data, item_id)
    obj = _obj(row)
    if not obj:
        raise core.BacklogError(f"{item_id} is not in the factory")
    if since is not None and since != obj.get("stageSince"):
        raise intake.Changed(f"{item_id} changed since you looked (it is now at "
                             f"{asks.stage_since(obj)}); look at it again before you {what}")
    if row.get("status") in ("shipped", "discarded"):
        raise core.BacklogError(f"{item_id} is already {row['status']}")
    return row, obj


# open_pr's refusal for a record whose pull request is in another repository
# than the one the remote names now (repo-changed): a push would go to the
# repository the remote names (re-review B-2 c).
# {where} comes from the row, which can arrive with a pull: the sentence does
# not advise pointing the remote at it unless it is the project's own.
ELSEWHERE_PUSH = ("{item}'s pull request #{number} was opened in {where}, but git.remote now "
                  "names {now}: nothing is pushed. If {where} is this project's repository, "
                  "point git.remote back at it; otherwise take the item out with factory leave")


def open_pr(backlog_path, item_id, cfg, since=None) -> dict:
    """The operator's "Push and open the pull request", in any build mode:
    push_and_open for an item at merge whose pull-request record is local
    (or missing, as the tick reads it). Takes no lock and writes no row: it
    returns the facts, and the caller takes core.write_lock once and calls
    record_open with them. Only what was reviewed is pushed: a row without
    a passing verification and review of the built commit, or whose branch
    moved, is refused before anything leaves the computer, and so is one
    whose pull request was opened in another repository than the one the
    remote names now (ELSEWHERE_PUSH). Every git or gh
    failure is a BacklogError with its text; the row is unchanged."""
    path = Path(backlog_path).resolve()
    row, obj = _operators_row(core.load(path), item_id, since, "push it")
    if obj.get("stage") != "merge":
        raise core.BacklogError(f"{item_id} is at {asks.stage_name(obj.get('stage'))}, not at "
                                "merge: nothing is pushed")
    pr = _rec(obj, "pr")
    state = pr.get("state", "local")
    if state != "local":
        number = f" (#{pr['number']})" if _whole(pr.get("number")) else ""
        raise core.BacklogError(f"{item_id}'s pull request is already {state}{number}: there "
                                "is nothing to push")
    where = opened_in(pr)
    try:
        if where is not None:
            now = _repo(stages.project_root(path), cfg)
            if not _same_repo(where, now):
                raise core.BacklogError(store.one_line(ELSEWHERE_PUSH.format(
                    item=item_id, number=pr.get("number"), where=where, now=now), 1000))
        return push_and_open(path, row, cfg)
    except fgit.GitError as e:          # GhError, TipMoved, BranchMoved, Unreachable too
        raise core.BacklogError(f"{item_id}: {e.text}") from None


BACK_DROPS = ("mergeAsked", "noChecks")   # of the head a rebuild replaces


def _sent_back(obj):
    """The pull-request record an item goes back to build with: all of it
    but a merge intent and a no-checks reading, which belong to the head
    about to be replaced. So an intent never survives a send-back, and a
    merge seen later is attributed by the rule for a missing intent. None
    when the row has no record (nothing to keep)."""
    pr = obj.get("pr") if isinstance(obj, dict) else None
    if not isinstance(pr, dict):
        return None
    return {k: v for k, v in pr.items() if k not in BACK_DROPS}


def send_back(backlog_path, item_id, note, now, since=None) -> dict:
    """The operator's "Send back with a note": an item at merge goes back to
    build with `note` (one line, 1 to core.SEND_BACK_NOTE_MAX characters)
    as the rework's evidence. The operator's word resets the count:
    rework = {count 0, from "operator", at, evidence}. The pull-request
    record is kept, so the rebuild goes back onto its own pull request,
    less what belonged to the head about to be replaced (_sent_back). On a
    row with an approved drawing, or with notes beside one, the note is kept
    there too (`wireframe.later`, factory_wireframe.kept_note), because it
    is later than the drawing and `rework` keeps only the latest return; the
    event says `notesDropped` when the row had no room for those notes. The
    caller holds core.write_lock. Returns {"item", "line", "events"} for the
    caller to write and commit."""
    from factory import _entered        # here: factory.py imports this module
    import factory_wireframe
    if not isinstance(note, str):
        raise core.BacklogError("note: must be text")
    note = stages.operator_line("note", note, core.SEND_BACK_NOTE_MAX)
    path = Path(backlog_path).resolve()
    data = core.load(path)
    row, obj = _operators_row(data, item_id, since, "send it back")
    if obj.get("stage") != "merge":
        raise core.BacklogError(f"{item_id} is at {asks.stage_name(obj.get('stage'))}: only an "
                                "item at merge is sent back to build")
    rework = {"count": 0, "from": "operator", "at": store.iso(now), "evidence": note}
    records = {"rework": rework, "pr": _sent_back(obj)}
    noted = factory_wireframe.kept_note(obj, note, now)
    said = {"item": item_id}
    try:
        core.set_factory(data, item_id, _entered(
            obj, "build", dict(records, wireframe=noted) if noted else records, now))
    except core.BacklogError:
        if noted is None:
            raise
        # The row has no room for the note a second time. A send-back must not
        # fail for that list, so the row is written without it: all of it, for
        # older notes without the newest would be followed as the last word.
        # The build and its review still get this note, from the rework's
        # evidence (factory_wireframe.operator_notes).
        bare = {key: value for key, value in noted.items() if key != "later"}
        core.set_factory(data, item_id,
                         _entered(obj, "build", dict(records, wireframe=bare), now))
        said["notesDropped"] = True
    core.save(path, data)
    return {"item": item_id, "line": f"factory: {item_id} sent back to build",
            "events": [["pr-sent-back", said]]}


def pulls(data, cfg) -> list:
    """Every open item at merge, oldest stageSince first, as the operator's
    list of pull requests: {"id", "name", "since" (its stageSince, which an
    action names), "state", "number", "url" (only an address own_address
    accepts: pr_fact for that number, in pr.repo when the record has one;
    the row can arrive with a pull, and the tab links what it is sent),
    "urlRefused" (true when the row holds an address that was
    not sent), "branch", "who", "why" (the
    row's reasons, as they are), "whyWords" (one sentence per reason, in
    the same order: reason_words, and after checks-failed the names of the
    checks that failed, failed_words, so the tab keeps no table of its own
    and reads no record),
    "takenOver" (true or false, from the record), "verify" (passed when the
    verification of the built commit passed, else failed), "baseTests",
    "review" (the verdict or None), "withheld" (true when the review was not
    shown all of the change: a person merges it, whatever the verdict),
    "withheldWhat" (what it was not shown: reviewed.withheld, at most
    core.WITHHELD_MAX short texts, [] when nothing), "wouldMerge",
    "canPush", and "method", "docNotes" (the build's notes for the
    instruction files), "leftOut" (the surfaces it left out), "unfinished"
    (the review's): notes(row), as they are, and "instructions" (the
    instruction files the build edited, each {"file", "added", "deleted"}),
    "instructionWords" (one sentence per file, "changes CLAUDE.md (+3,
    -1)", so the command line and the tab hold no format of their own) and
    "notPlain" (the lines the review found not plain, each {"file", "text",
    "why"}): instruction_notes(row), each [] for a row without them,
    "drawingWords" (one sentence for each way the change differs from the
    approved drawing, off_drawing, [] for a row without one), and
    "ask": what the operator reads first (factory_asks.pull_ask(row, cfg):
    what changed, what to look at, what is good to know), as data. The
    command line, the tab and Telegram say it; it decides nothing here, and
    "detailSections": what that ask's `detail` counts (detail_sections)}.
    wouldMerge is true only when every gate passes today and nothing on the
    row says a person merges: who is factory, no reason, not taken over.
    canPush is true only for a local record the operator's push would not
    refuse for what the row shows (_push_held, _rows_agree, a factory/
    branch), so the tab never shows a button that always fails; the
    branch's tip and the remote are checked when it is pressed. A rebuild
    that goes back onto its own pull request (first_record keeps its
    number) is not held, and can be pushed."""
    out = []
    rows = sorted((row for row in data.get("items") or [] if _at_merge(row)),
                  key=lambda row: (str(row["factory"].get("stageSince") or ""), row["id"]))
    for row in rows:
        obj = row["factory"]
        pr, built = _rec(obj, "pr"), _rec(obj, "build")
        verified, reviewed = _rec(obj, "verify"), _rec(obj, "reviewed")
        state = pr.get("state", "local")
        url = pr.get("url")
        checked = own_address(pr)
        why = list(pr.get("why") or [])
        head = built.get("head") if _commit(built.get("head")) else None
        passed = verified.get("passed") is True and head is not None \
            and verified.get("head") == head
        entry = {
            "id": row["id"], "name": row.get("name"), "since": obj.get("stageSince"),
            "state": state, "number": pr.get("number"), "url": url if checked else None,
            "urlRefused": bool(url) and not checked,
            "branch": pr.get("branch") or ws.branch_name(row), "who": pr.get("who"),
            "why": why, "whyWords": _why_words(why, pr),
            "takenOver": pr.get("takenOver") is True,
            "verify": "passed" if passed else "failed",
            "baseTests": verified.get("baseTests"), "review": reviewed.get("verdict"),
            "withheld": bool(reviewed.get("withheld")),
            "withheldWhat": [text for text in reviewed.get("withheld") or []
                             if isinstance(text, str)][:core.WITHHELD_MAX]
            if isinstance(reviewed.get("withheld"), list) else [],
            "wouldMerge": (not gates(row, cfg) and pr.get("who") == "factory" and not why
                           and pr.get("takenOver") is not True),
            "canPush": (state == "local" and not _push_held(pr) and _rows_agree(row)
                        and _factory_branch(row))}
        entry.update(notes(row))
        entry.update(instruction_notes(row))
        entry["drawingWords"] = [
            "differs from the drawing: " + asks.joined(e["what"].rstrip(". "), e["why"])
            for e in off_drawing(row)]
        entry["ask"] = asks.pull_ask(row, cfg)
        entry["detailSections"] = detail_sections(row, cfg)
        out.append(entry)
    return out


def _push_held(pr) -> bool:
    """Whether a pull-request record is held for the operator: a HELD_LOCAL
    reason, or taken over. Something of it is on GitHub already (a branch,
    or a pull request someone changed), or it is in another repository
    (repo-changed). The push open_pr would make is refused: by git when the
    tip or the remote's branch is not where the row says, by open_pr itself
    (ELSEWHERE_PUSH) while the remote names another repository. A
    repo-changed record whose remote names its repository again loses the
    reason at the next step (_Step._returned)."""
    return pr.get("takenOver") is True or any(reason in HELD_LOCAL
                                              for reason in pr.get("why") or [])


def _factory_branch(item) -> bool:
    """Whether the item's branch name is a factory/ branch, as _pushable
    checks it before a push."""
    try:
        fgit.check_factory_branch(ws.branch_name(item))
    except ValueError:
        return False
    return True


# Each reason a pull request can carry (core.PR_REASONS), in the words the
# operator reads in a pull request's detail: `factory prs --full` and the tab
# say these. A test keeps one entry per reason, and none for a reason
# that is gone.
REASON_WORDS = {
    "mode": "merge mode is not on",
    "noticed": "the factory proposed this work itself, so you decide whether it goes in",
    "route": "its route is not hands-off",
    "risk": "its risk is above the level the project merges by itself",
    "class": "it changes files the factory may not merge alone",
    "door": "it has a one-way door",
    "tests-changed": "it changes or removes existing tests",
    "escalated": "the review asked for a person, could not see all of the change, or found a "
                 "screen you have not approved as it is",
    "tried-to-push": "the build tried to push",
    "size": "it is larger than the merge limits",
    "verify": "the verification of the built commit did not pass",
    "review": "the review of the built commit did not pass",
    "tip-moved": "its branch is not at the reviewed commit",
    "branch-exists": "a branch of that name is already on GitHub",
    "base-moved": "the base branch moved since the build",
    "checks-failed": "a check failed on GitHub",
    "checks-missing": "a workflow exists but no checks reported",
    "checks-unknown": "a check reported a result the factory does not know",
    "checks-timeout": "the checks did not finish in time",
    "taken-over": "the pull request was changed outside the factory",
    "refused": "GitHub refused the merge",
    "repo-changed": "the remote now names another repository than the one it was opened in",
}


def reason_words(reason) -> str:
    """A reason in words; one this release does not know, as it is."""
    return REASON_WORDS.get(reason, str(reason))


FAILED_SHOWN = 3                # failed checks named after the words, then "and N more"
FAILED_NAME_SHOWN = 50          # characters of one check's name there
FAILED_CUT = "..."


def failed_words(pr) -> str:
    """The words for checks-failed on the pull-request record `pr`: "a
    check failed on GitHub", and after a colon the names of the checks that
    failed as the last view recorded them (pr.seen.failed), at most
    FAILED_SHOWN of them, each one plain line of at most FAILED_NAME_SHOWN
    characters, then "and N more". With no usable name, the words alone.

    Why the names: which check failed is what tells the operator whether
    the code is at fault or something outside it. Why so few and so short:
    the sentence must fit what Telegram keeps of a reason
    (factory_notify.REASON_MAX; a test holds it). A name is GitHub's text,
    and a row can arrive with a pull, so each goes through store.one_line
    again here; a ";" becomes a "," because the command line joins a pull
    request's reasons with "; "."""
    words = REASON_WORDS["checks-failed"]
    seen = pr.get("seen") if isinstance(pr, dict) else None
    failed = seen.get("failed") if isinstance(seen, dict) else None
    names = []
    for entry in failed if isinstance(failed, list) else []:
        name = store.one_line(entry, core.CHECK_NAME_MAX).replace(";", ",")
        if len(name) > FAILED_NAME_SHOWN:
            name = name[:FAILED_NAME_SHOWN - len(FAILED_CUT)].rstrip() + FAILED_CUT
        if name:
            names.append(name)
    if not names:
        return words
    more = len(names) - FAILED_SHOWN
    said = ", ".join(names[:FAILED_SHOWN]) + (f" and {more} more" if more > 0 else "")
    return f"{words}: {said}"


def _why_words(why, pr) -> list:
    """One sentence per reason of `why`, in its order, for the record `pr`."""
    return [failed_words(pr) if reason == "checks-failed" else reason_words(reason)
            for reason in why]


def pull_words(pull) -> list:
    """[(reason, words)] for one entry of pulls, in the entry's order: the
    words pulls sent (whyWords), which name the failed checks. An entry
    without one text per reason (made by hand, or by another release) gets
    each reason's own words. `factory prs --full` reads this, so it says
    what the tab's detail says."""
    why = pull.get("why") if isinstance(pull, dict) else None
    if not isinstance(why, list):
        return []
    words = pull.get("whyWords")
    if not (isinstance(words, list) and len(words) == len(why)
            and all(isinstance(text, str) for text in words)):
        words = [reason_words(reason) for reason in why]
    return list(zip(why, words))


# --------------------------------------------------------- watching one ----

def _run_verdict(status, conclusion) -> str:
    if conclusion is None or conclusion == "":
        return "pending" if status in PENDING_STATUSES else "unknown"
    if not isinstance(conclusion, str):
        return "unknown"
    if conclusion in FAILED_CONCLUSIONS:
        return "failed"
    if conclusion in WAITING_CONCLUSIONS:
        return "pending"
    if conclusion in PASSED_CONCLUSIONS and status in (None, "", "COMPLETED"):
        return "passed"
    return "unknown"


def _check(entry) -> str:
    """`passed`, `failed`, `pending` or `unknown` for one entry of
    statusCheckRollup: a CheckRun (its status and conclusion) or a
    StatusContext (its state), by __typename or, without one, by its keys.
    Only the values named here pass, fail or wait; any other value, an
    entry with the keys of both, and an entry of any other shape, is
    unknown."""
    if not isinstance(entry, dict):
        return "unknown"
    kind = entry.get("__typename")
    run = "status" in entry or "conclusion" in entry
    context = "state" in entry
    if run and context:
        return "unknown"                # both shapes at once: neither is believed
    if kind == "CheckRun" or (kind is None and run and not context):
        if not run:
            return "unknown"
        return _run_verdict(entry.get("status"), entry.get("conclusion"))
    if kind == "StatusContext" or (kind is None and context and not run):
        if not context or run:
            return "unknown"
        state = entry.get("state")
        if not isinstance(state, str):
            return "unknown"
        if state in PASSED_STATES:
            return "passed"
        if state in FAILED_STATES:
            return "failed"
        return "pending" if state in PENDING_STATES else "unknown"
    return "unknown"


def _name(entry) -> str:
    name = entry.get("name") or entry.get("context") if isinstance(entry, dict) else None
    return name if isinstance(name, str) and name.strip() else "a check"


def _value(entry) -> str:
    if not isinstance(entry, dict):
        return json.dumps(entry)[:40]
    for key in ("conclusion", "state", "status"):
        value = entry.get(key)
        if value not in (None, ""):
            return value if isinstance(value, str) else json.dumps(value)[:40]
    return "no result"


def view(slug, number, merged_as=False) -> dict:
    """What GitHub says about pull request `number`: {"state" (OPEN, CLOSED
    or MERGED), "mergeable" (MERGEABLE, CONFLICTING, UNKNOWN or None),
    "head", "base" (its base branch's name), "baseOid" (that branch's
    commit), "cross" (from another repository), "draft" (each None when it
    cannot be read), "checks" (none, pending, passed, failed or unknown),
    "failed" (the failed checks' names) and "unknown" (each check whose
    value is not known, as "<name>: <value>", made safe), each list at most
    core.FAILED_CHECKS_MAX, each one line, "mergeCommit" (the commit a merge
    made on the base, else None)}. GhError("other") for an answer
    it does not understand; Unreachable when gh got none."""
    out = _gh(["pr", "view", str(number), "--repo", slug, "--json",
                VIEW_FIELDS + (MERGED_AS if merged_as else "")])
    found = _json(out, "gh pr view")
    rollup = found.get("statusCheckRollup") if isinstance(found, dict) else None
    if not (isinstance(found, dict) and found.get("state") in GH_STATES
            and _commit(found.get("headRefOid")) and isinstance(rollup, (list, type(None)))):
        raise fgit.GhError("other", "gh pr view gave an answer the factory does not understand")
    rollup = rollup or []
    failed, unknown, pending = [], [], False
    for entry in rollup:
        verdict = _check(entry)
        if verdict == "failed":
            failed.append(store.one_line(_name(entry), core.CHECK_NAME_MAX) or "a check")
        elif verdict == "unknown":
            unknown.append(safe(f"{_name(entry)}: {_value(entry)}", core.CHECK_NAME_MAX,
                                markdown=False))
        pending = pending or verdict == "pending"
    checks = ("failed" if failed else "unknown" if unknown else "pending" if pending
              else "passed" if rollup else "none")
    mergeable, base = found.get("mergeable"), found.get("baseRefName")
    made = _rec(found, "mergeCommit").get("oid")
    return {"state": found["state"], "mergeable": mergeable if mergeable in MERGEABLE else None,
            "mergeCommit": made if _commit(made) else None,
            "head": found["headRefOid"],
            "base": base if isinstance(base, str) and base else None,
            "baseOid": found["baseRefOid"] if _commit(found.get("baseRefOid")) else None,
            "cross": found.get("isCrossRepository") if isinstance(
                found.get("isCrossRepository"), bool) else None,
            "draft": found.get("isDraft") if isinstance(found.get("isDraft"), bool) else None,
            "checks": checks, "failed": failed[:core.FAILED_CHECKS_MAX],
            "unknown": unknown[:core.FAILED_CHECKS_MAX]}


def deploys(slug, branch) -> list:
    """The runs that pushes to `branch` started on GitHub, the newest first
    (factory_deploy.cleaned). GhError("other") for an answer it does not
    understand; Unreachable when gh got none."""
    found = deploy.cleaned(_json(_gh(
        ["run", "list", "--repo", slug, "--branch", branch, "--event", "push",
         "--limit", str(deploy.RUNS_READ), "--json", deploy.FIELDS]), "gh run list"))
    if found is None:
        raise fgit.GhError("other", "gh run list gave an answer the factory does not understand")
    return found


def _workflows(root, head) -> bool:
    """Whether `head`'s tree holds a workflow file (.github/workflows/*.yml
    or *.yaml), read from the main repository; True when git cannot tell."""
    try:
        names = fgit.names(root, head, WORKFLOWS)
    except (fgit.GitError, ValueError, OSError):
        return True
    return any(name.lower().endswith((".yml", ".yaml")) for name in names)


def _seen(seen) -> dict:
    found = {"mergeable": seen["mergeable"], "checks": seen["checks"],
             "failed": list(seen["failed"])}
    if seen.get("unknown"):
        found["unknown"] = list(seen["unknown"])
    return found


def _no_checks(seen) -> bool:
    """No checks reported, and the head holds no workflow file that would
    report some."""
    return seen["checks"] == "none" and seen.get("workflow") is False


def _second(now):
    """`now` to the whole second, as the row stores a time (store.iso): a
    time saved in this tick then compares equal to it."""
    return store.parse_iso(store.iso(now))


def _ready(seen, pr, now) -> bool:
    """GitHub says MERGEABLE, the pull request has been open SETTLE_MINUTES,
    and the checks passed, or there are none: on a second reading in a
    later tick of the same head (pr.noChecks, kept by the first)."""
    now = _second(now)
    if seen["mergeable"] != "MERGEABLE":
        return False
    try:
        opened = store.parse_iso(pr.get("since"))
    except (TypeError, ValueError):
        return False
    if now - opened < timedelta(minutes=SETTLE_MINUTES):
        return False
    if seen["checks"] == "passed":
        return True
    if not _no_checks(seen):
        return False
    first, read_at = _reading(pr.get("noChecks"))
    return first is not None and first["head"] == seen["head"] and read_at < now


def _watched(item, cfg, seen, now, pr) -> dict:
    """The open pull request's record `pr` after `seen`: what was seen, when
    the wait for checks began, the first reading of no checks, who merges
    and why (the gates, the reasons once said that stay, `review` when the
    pushed head is not the built one, `base-moved` when the base's tip on
    the remote (seen["baseTip"]) or the base GitHub recorded at the last
    push (seen["baseOid"]) is not the commit the build started from, or the
    pull request's base is not git.branch, `checks-failed` while a check
    reads failed (at once, and gone as soon as the reading is anything
    else, a pending run too: it is not in STICKY), and past
    merge.checksWaitMinutes `checks-missing`, `checks-unknown` or
    `checks-timeout`), and in merge mode report whether the launcher would
    merge it now."""
    now = _second(now)
    obj = _obj(item)
    built = _rec(obj, "build")
    record = dict(copy.deepcopy(pr), seen=_seen(seen))
    why = gates(item, cfg) + [r for r in pr.get("why") or [] if r in STICKY]
    if pr.get("head") != built.get("head"):
        why.append("review")            # what is on GitHub is not what was reviewed
    # The base's tip on the remote (baseTip, read by the step) and the base
    # GitHub recorded at the last push (baseOid, which does not follow the
    # base: hand trial, 2026-12-22) must both be the build's base, and the
    # pull request's base must be git.branch, the branch whose tip was read
    # (review of wave 4, finding 1). A tip nobody read is not it.
    base = built.get("base")
    if not (_commit(base) and seen.get("baseTip") == base and seen.get("baseOid") == base
            and pr.get("base") == cfg["git"]["branch"]):
        why.append("base-moved")        # the tree GitHub would merge was never verified
    if seen["checks"] == "failed":
        # The operator's, and nothing more: no return to build, no attempt.
        # A check can fail for a reason no rebuild can fix (2026-12-24: a
        # preview deploy failed outside the code, and a full rebuild began).
        why.append("checks-failed")
    waiting = {"pending": "checks-timeout", "unknown": "checks-unknown"}.get(seen["checks"])
    if seen["checks"] == "none" and not _no_checks(seen):
        waiting = "checks-missing"      # a workflow that has not reported
    if waiting:
        start = pr.get("checksSince")
        try:
            began = store.parse_iso(start)
        except (TypeError, ValueError):
            start, began = store.iso(now), now
        record["checksSince"] = start
        if now - began >= timedelta(minutes=cfg["merge"]["checksWaitMinutes"]):
            why.append(waiting)
    else:
        record.pop("checksSince", None)
    if _no_checks(seen):
        first, _ = _reading(pr.get("noChecks"))
        record["noChecks"] = (dict(first) if first and first["head"] == seen["head"]
                              else {"head": seen["head"], "at": store.iso(now)})
    else:
        record.pop("noChecks", None)
    why = _ordered(why)
    record["who"] = "operator" if why else "factory"
    record["why"] = why
    if store.stage_mode(cfg, "merge") == "report":
        record["wouldMerge"] = _ready(seen, pr, now) and not [r for r in why if r != "mode"]
    else:
        record.pop("wouldMerge", None)
    return record


def _taken_over(seen, pr) -> bool:
    return (seen["head"] != pr.get("head") or seen.get("base") is None
            or seen.get("base") != pr.get("base") or seen.get("cross") is not False
            or seen.get("draft") is not False)


def _only_moved(item, cfg, seen, record) -> bool:
    """Whether that main moved on is the one thing between this pull request
    and its merge, in a project that builds and merges by risk: the replay then puts the
    same change on the new base (factory_build.build_shortcut). Without it
    each merge would hand every other open pull request to the operator.
    `record` is _watched's. False once core.CONFLICTS_MAX returns of this kind
    or for a conflict are on the row: the pull request is then the
    operator's, and never parked for it."""
    rework = _rec(_obj(item), "rework")
    tried = rework.get("conflicts", 0)
    return (record["why"] == ["base-moved"] and store.merge_level(cfg) != "kinds"
            and store.stage_mode(cfg, "merge") == "on" and store.stage_mode(cfg, "build") == "on"
            and record.get("base") == cfg["git"]["branch"]
            and _commit(seen.get("baseTip"))
            and seen["baseTip"] != _rec(_obj(item), "build").get("base")
            and _whole(tried) and tried < core.CONFLICTS_MAX)


def decide(item, cfg, seen, now) -> dict:
    """What the launcher does about an open pull request GitHub describes
    as `seen` (view's answer, with "workflow" when there are no checks), in
    the order of the spec's table. Pure.

    {"do": "shipped", "by"} merged: by the factory when pr.mergeAsked named
    the head GitHub merged, else by the operator, with "otherCommit" True when
    that head is not the one the record names (not the reviewed one); {"do": "park", "reason"}
    closed; another head, another base, another repository or a draft:
    taken over, a note, and from then on nothing but the first two rows;
    {"do": "back", "evidence", "conflict": True} a conflict, whose return
    is counted apart (factory_build.back); the same with "moved": True when
    the base moved on and nothing else holds it (_only_moved); decide gives
    no other return; nothing while
    a merge asked in this tick (pr.mergeAsked at `now` or later) stands,
    and an older one is cleared; {"do": "merge", "pr": <the record to save
    with the intent>} when no reason stands and _ready; else {"do": "note",
    "pr": <the new record>}, or {"do": "nothing"} when the record would not
    change. Times are compared to the whole second (_second).

    A failed check is never a return: it is a reason on the record
    (_watched adds checks-failed), so the pull request is the operator's
    while the check reads failed, and the item, its records, its counts and
    its branch stay as they are. Why: a check can fail for a reason outside
    the code, and a rebuild that cannot fix it costs a whole build each
    time. The operator sends it back with a note when the code is at
    fault (send_back)."""
    now = _second(now)
    pr = _rec(_obj(item), "pr")
    asked, asked_at = _reading(pr.get("mergeAsked"))
    if seen["state"] == "MERGED":
        mine = asked is not None and asked["head"] == seen["head"]
        done = {"do": "shipped", "by": "factory" if mine else "operator"}
        if pr.get("head") and seen["head"] != pr["head"]:
            done["otherCommit"] = True
        return done
    if seen["state"] == "CLOSED":
        return {"do": "park", "reason": CLOSED_REASON}
    if pr.get("takenOver") is True:
        return {"do": "nothing"}
    if _taken_over(seen, pr):
        record = dict(copy.deepcopy(pr), seen=_seen(seen), takenOver=True, who="operator",
                      why=["taken-over"])
        for key in ("wouldMerge", "mergeAsked", "noChecks"):
            record.pop(key, None)
        return {"do": "note", "pr": record}
    if seen["mergeable"] == "CONFLICTING":
        return {"do": "back", "evidence": build.conflict_evidence(cfg["git"]["branch"]),
                "conflict": True}
    if asked is not None and asked_at >= now:
        return {"do": "nothing"}        # asked in this tick: its answer comes on the next
    current = {k: v for k, v in pr.items() if k != "mergeAsked"}   # an older intent: cleared
    record = _watched(item, cfg, seen, now, current)
    if _only_moved(item, cfg, seen, record):
        return {"do": "back", "evidence": build.moved_evidence(cfg["git"]["branch"]),
                "conflict": True, "moved": True}
    if not record["why"] and _ready(seen, current, now):
        return {"do": "merge", "pr": record}
    return {"do": "nothing"} if record == pr else {"do": "note", "pr": record}


# ------------------------------------------------------------- the step ----

class _StepFailed(Exception):
    """The step cannot go on for any item: `reason`, for mergeError."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


CLEAN_STEPS = 2                 # clean steps that reached GitHub before mergeError clears
# What changes from one call to the next in the same fault: a word holding a
# digit (a request id, a port, an address, a count, an item's id) or a long
# run of hexadecimal letters (a request id of letters alone).
_VOLATILE = re.compile(r"\S*\d\S*|\b[0-9a-f]{8,}\b", re.I)


def fault_kind(reason) -> str:
    """The kind of a failure's text: the text without what changes from one
    call to the next in the same fault (_VOLATILE), lower case, its spaces
    collapsed. Two reasons of one kind are one fault."""
    return " ".join(_VOLATILE.sub(" ", str(reason)).lower().split())


def note_failure(state, reason, now, reached=True, idle=False) -> list:
    """Record a step's outcome in state["mergeError"] ({"reason", "since",
    "clean"}). A failure (`reason`) of the kind the record holds
    (fault_kind) keeps its `since`, shows the latest reason and sets
    `clean` to 0; a failure of another kind, or the first, starts a new
    record (since now) and returns its merge-failed event. A step with no
    failure (`reason` None) that was `idle` (it asked nothing of GitHub or
    the remote: no item needed a call, and main was not to be fetched) clears the record
    at once: nothing is left for the fault to hold up. One that `reached`
    GitHub adds one to `clean`, and the record is cleared at CLEAN_STEPS;
    one that had work and made no call changes nothing. Returns the events
    to write."""
    previous = state.get("mergeError")
    previous = previous if isinstance(previous, dict) else None
    if reason is None and idle:
        state["mergeError"] = None
        return []
    if reason is None:
        if previous is None or not reached:
            return []
        clean = previous.get("clean")
        clean = (clean if isinstance(clean, int) and not isinstance(clean, bool) else 0) + 1
        state["mergeError"] = None if clean >= CLEAN_STEPS else dict(previous, clean=clean)
        return []
    if previous is not None and isinstance(previous.get("since"), str) \
            and fault_kind(previous.get("reason")) == fault_kind(reason):
        state["mergeError"] = {"reason": reason, "since": previous["since"], "clean": 0}
        return []
    state["mergeError"] = {"reason": reason, "since": store.iso(now), "clean": 0}
    return [["merge-failed", {"reason": reason}]]


def tick_pushes(pr, cfg) -> bool:
    """Whether the tick pushes a local record `pr` (the row's record or a
    pulls entry: its "why") by itself: build mode on, and no reason that
    holds it for the operator (HELD_LOCAL). The one rule: the step's push
    and what Telegram says about a record not pushed read it."""
    return (store.stage_mode(cfg, "build") == "on"
            and not any(reason in HELD_LOCAL for reason in pr.get("why") or []))


def _at_merge(item) -> bool:
    obj = item.get("factory")
    return (isinstance(obj, dict) and obj.get("stage") == "merge"
            and item.get("status") not in ("shipped", "discarded"))


# Where an item that keeps its pull request can wait: every stage but merge
# (where it is watched in full) and done: back at build, verify or review (a
# send-back), at decide (a rebuild that was blocked), parked (the rework
# count reached), or put back to groom or triage by the operator.
AWAY_STAGES = tuple(stage for stage in core.FACTORY_STAGES if stage not in ("merge", "done"))


def _away(item) -> bool:
    """An open item away from merge (AWAY_STAGES: a send-back, a blocked
    rebuild, a rework park or a stage set by hand keeps its record) whose pull request record
    knows a pull request: still viewed, for its merge or its close only."""
    obj = item.get("factory")
    if not (isinstance(obj, dict) and obj.get("stage") in AWAY_STAGES
            and item.get("status") not in ("shipped", "discarded")):
        return False
    pr = _rec(obj, "pr")
    return pr.get("state") in ("open", "local") and _whole(pr.get("number")) \
        and pr["number"] >= 1


_UNREAD = object()              # _Step's base tip before it was asked


class _Step:
    """One step's walk over the items at merge."""

    def __init__(self, path, cfg, state, now, out, emit=None):
        self.path, self.cfg, self.state, self.now, self.out = path, cfg, state, now, out
        self.emit = emit                # writes an item's events as its row is written
        self.root = stages.project_root(path)
        self.problems, self.shipped, self._slug = [], False, None
        self.reached = False            # GitHub or the remote answered a call of this step
        self.called = False             # a call to GitHub or the remote was made
        self.unclear = dict(state.get("mergeUnclear") or {})    # as the step found it
        self._tip = _UNREAD             # the base branch's tip on the remote (base_tip)
        self.runs = _UNREAD             # what pushes to the base started (deploy_fine)
        self.runs_kept = False          # that was noted in the state (settle_deploy)
        self.asked = False              # a merge was asked of GitHub in this step

    def repo(self) -> str:
        if self._slug is None:
            try:
                self._slug = _repo(self.root, self.cfg)
            except fgit.GitError as e:
                raise _StepFailed(e.text) from None
        return self._slug

    def base_tip(self, again=False) -> str | None:
        """The tip of git.branch on git.remote, asked with git ls-remote
        (fgit.remote_tip) outside every lock: once a step, when GitHub first
        answers OPEN for a record not taken over, and `again` right before a
        merge call. GitHub's baseRefOid does not follow the base (hand trial,
        2026-12-22), so this is what tells base-moved. A remote that cannot
        be read raises its GitError (a transport kind: the step ends, as a
        failed fetch does), so nothing is merged on a tip nobody read."""
        if again or self._tip is _UNREAD:
            self.called = True
            try:
                tip = fgit.remote_tip(self.root, self.cfg["git"]["remote"],
                                      self.cfg["git"]["branch"])
            except ValueError as e:
                raise fgit.GitError("other", str(e)) from None
            self.reached = True
            self._tip = tip
        return self._tip

    def deploy_fine(self) -> bool:
        """Whether nothing on GitHub that a push to git.branch started is
        still running or has failed (factory_deploy.judge), read once a step.
        False when it cannot be read: a failure that is not a transport kind
        is noted, and merges nothing."""
        if self.runs is _UNREAD:
            repo, self.runs = self.repo(), None
            self.called = True
            try:
                self.runs = deploys(repo, self.cfg["git"]["branch"])
            except fgit.GitError as e:
                if e.kind in TRANSPORT or isinstance(e, Unreachable):
                    raise
                self.problems.append(e.text)
            self.reached = True
        return self.runs is not None and deploy.judge(
            self.runs, deploy.record(self.state), self.cfg, self.now)["state"] == "fine"

    def settle_deploy(self) -> None:
        """Keep what the runs read in this step mean, once: before the next
        merge takes the place of the one that is watched, else at the step's
        end, when a merge seen in it is known by its commit."""
        if isinstance(self.runs, list) and not self.runs_kept:
            self.runs_kept = True
            self.out["events"].extend(
                deploy.after(self.state, self.runs, self.cfg, self.repo(), self.now))

    def _may_merge(self) -> bool:
        """In a project that merges by risk, one merge in a step and none
        while a deploy runs or stands failed: so two changes are never in one
        deploy, and a failure can be told from the change before it."""
        return not deploy.asked(self.cfg) or (not self.asked and self.deploy_fine())

    def item(self, item) -> None:
        """One item; a failure that is its own is noted and the walk goes on:
        a git or gh failure that is not a transport kind or Unreachable, and
        a row write the row cannot take (core.BacklogError: a row at
        core.FACTORY_MAX_BYTES, say), which never fails the tick."""
        try:
            self._one(item)
        except fgit.GitError as e:
            if e.kind in TRANSPORT or isinstance(e, Unreachable):
                raise
            self.problems.append(f"{item['id']}: {e.text}")
        except core.BacklogError as e:
            self.problems.append(fgit.clean(f"{item['id']}: {e}"))

    def _one(self, item) -> None:
        obj = item["factory"]
        pr = _rec(obj, "pr") or {"state": "local"}
        since = obj.get("stageSince")
        number = pr.get("number")
        if _whole(number) and number >= 1 and pr.get("state") in ("open", "local"):
            where = opened_in(pr)
            if where is not None and not _same_repo(where, self.repo()):
                self._elsewhere(item, since, pr, where)
                return
            if where is not None and pr.get("state") == "local" \
                    and obj.get("stage") == "merge" and "repo-changed" in (pr.get("why") or []):
                self._returned(item, since, where)
                return
        if obj.get("stage") != "merge":
            self._watch_held(item, since, number, away=True)    # _away: back at build
            return
        if pr.get("state") == "local":
            if _whole(number) and number >= 1 and not self._pushes(pr):
                self._watch_held(item, since, number)
                return
            self._open(item, pr, since)
            return
        if pr.get("state") != "open":
            return
        if not (_whole(number) and number >= 1):
            raise fgit.GitError("other", "the open pull request's record has no number")
        repo = self.repo()
        self.called = True
        seen = view(repo, number, deploy.asked(self.cfg))
        self.reached = True
        if seen["state"] == "OPEN" and pr.get("takenOver") is not True:
            # Only what could be merged needs the base's tip: a merge or a
            # close on GitHub is seen while the remote cannot be read (review
            # of wave 4, finding 3). A missing baseTip counts as moved.
            seen["baseTip"] = self.base_tip()
        if seen["checks"] == "none":
            seen["workflow"] = _workflows(self.root, seen["head"])
        decision = decide(item, self.cfg, seen, self.now)
        if decision["do"] == "merge":
            if self._may_merge():
                self._merge(item, since, repo, number, seen)
                return
            # It waits its turn: a merge GitHub refused before is still to be
            # tried again, so what is known of it stays (state["mergeRetries"]).
            decision = {"do": "nothing"} if decision["pr"] == pr \
                else {"do": "note", "pr": decision["pr"]}
        else:
            self._forget(item["id"])    # a clean reading: what failed before has passed
        if "repo" not in pr:            # a row from before pr.repo: recorded at this view
            if decision["do"] == "nothing":
                decision = {"do": "record", "pr": dict(pr, repo=repo)}
            elif decision["do"] == "note":
                decision["pr"].setdefault("repo", repo)
        if decision["do"] == "nothing":
            return
        done = self._apply(item, since, decision, seen)
        self._done(item, done)
        if done is not None and done[0] == "shipped" and decision["by"] == "factory" \
                and deploy.asked(self.cfg):
            deploy.landed(self.state, item["id"], number, seen.get("mergeCommit"), self.now)

    def _pushes(self, pr) -> bool:
        """Whether _open would push this local record (tick_pushes)."""
        return tick_pushes(pr, self.cfg)

    def _watch_held(self, item, since, number, away=False) -> None:
        """A local record with a pull request that is not pushed (held for
        the operator, or build not on), or the pull request of an item back
        at build, verify or review (`away`): viewed for its merge or its
        close only. No push, no edit, no merge call."""
        repo = self.repo()
        self.called = True
        seen = view(repo, number, deploy.asked(self.cfg))
        self.reached = True
        if seen["state"] in ("MERGED", "CLOSED"):
            self._done(item, self._apply(item, since, decide(item, self.cfg, seen, self.now),
                                         seen, away=away))

    def _elsewhere(self, item, since, pr, where) -> None:
        """A pull request opened in `where` while the remote names another
        repository: nothing is viewed, pushed or merged for it, and it is
        the operator's (repo-changed), said once."""
        if "repo-changed" in (pr.get("why") or []):
            return
        away = item["factory"].get("stage") != "merge"
        self._done(item, self._apply(item, since, {"do": "elsewhere", "where": where,
                                                   "now": self.repo()}, None, away=away))

    def _returned(self, item, since, where) -> None:
        """A local record held as repo-changed while the remote names its
        repository again: the reason is dropped, and the record is the
        factory's again unless another reason holds it, so the next step
        (or the operator's button) pushes it. An open one needs nothing:
        its next view sets its reasons again (re-review B-2 b)."""
        self._done(item, self._apply(item, since, {"do": "returned", "where": where}, None))

    def _say(self, found) -> None:
        """An item's events: written at once through `emit` when the caller
        gave one (so a tick that dies on a later item keeps them), else
        returned with the step's."""
        for type_, fields in found:
            if self.emit is not None:
                self.emit(type_, fields)
            else:
                self.out["events"].append([type_, fields])

    def _forget(self, item_id) -> None:
        for key in ("mergeRetries", "mergeUnclear"):
            self.state.get(key, {}).pop(item_id, None)

    def _done(self, item, done) -> None:
        if done is None:
            return                      # the row moved while GitHub was asked
        kind, found, lines = done
        self._say(found)
        self.out["lines"].extend(lines)
        if kind in ("shipped", "parked"):
            self._clean_up(item)
        self.shipped = self.shipped or kind == "shipped"

    def _open(self, item, pr, since) -> None:
        """Push and open a local record, in build mode on, unless it is the
        operator's (HELD_LOCAL). The row is read again first, and nothing is
        pushed for one that moved since the step began (the operator took it
        out meanwhile, say). A push the branch's position refused hands the
        row to the operator once. A pull request opened for a row that moved
        during the push is recorded where the row is now (record_pushed), or,
        when it left the factory, said with its number (pr-orphaned)."""
        if not self._pushes(pr):
            return                      # pushing needs build mode on, or the operator's button
        self.repo()
        with core.write_lock(self.path):
            try:
                row = core.get_item(core.load(self.path), item["id"])
            except core.BacklogError:
                return
        if not _at_merge(row) or row["factory"].get("stageSince") != since \
                or (_rec(row["factory"], "pr") or {"state": "local"}) != pr:
            return                      # it moved while GitHub was asked about another
        self.called = True
        try:
            facts = push_and_open(self.path, row, self.cfg)
        except TipMoved:
            self._done(item, self._apply(item, since, {"do": "hold", "reason": "tip-moved"}, None))
            return
        except BranchMoved:
            self.reached = True         # the remote answered: the branch is not where it was
            reason = "taken-over" if _commit(pr.get("head")) else "branch-exists"
            self._done(item, self._apply(item, since, {"do": "hold", "reason": reason}, None))
            return
        self.reached = True
        with core.write_lock(self.path):
            try:
                done = record_pushed(self.path, item["id"], facts, self.now, since)
            except intake.Changed as e:
                done = {"line": store.one_line(f"factory: {e}", 1000), "events": [
                    ["pr-orphaned", {"item": item["id"], "number": facts["number"]}]]}
        self._say(done["events"])
        self.out["lines"].append(done["line"])

    def _still_here(self, item_id, since) -> bool:
        """Whether the item is still at merge since `since`, read under the
        write lock so an edit being saved is seen: the operator can take it
        out (manual only, leave) while the remote is asked. One that comes
        after this and before GitHub's answer is not caught (a stated limit)."""
        with core.write_lock(self.path):
            try:
                row = core.get_item(core.load(self.path), item_id)
            except core.BacklogError:
                return False
        return _at_merge(row) and row["factory"].get("stageSince") == since

    def _merge(self, item, since, repo, number, seen) -> None:
        """Save the intent, then ask GitHub to merge the head just seen,
        with the merge method of the config the intent was judged under.
        What a failure means: refused (an answer), the operator's; transient,
        asked again on a later tick (the intent is cleared by its decision),
        at most MERGE_RETRIES times in a row (state["mergeRetries"]), then
        refused; not understood, the same the first time, refused when it
        comes again on a later tick (state["mergeUnclear"]). A clean
        reading of the pull request forgets both (_forget). A failure that
        is not refused ends the step only when it says GitHub is down as a
        whole (github_down); otherwise it is this item's problem and the
        step goes on."""
        item_id = item["id"]
        intent = {"do": "intend"}
        done = self._apply(item, since, intent, seen)
        if done is None:
            return                      # the row or the config is not as it was: no call
        self._done(item, done)
        tip = self.base_tip(again=True)  # read first, then the stop (finding 2)
        if store.stopped(self.path) is not None:
            return                      # the intent stays; the next tick clears it
        if tip != seen["baseTip"]:
            # The base moved while the step looked at other items: not merged,
            # the intent is withdrawn from the row (so a merge the operator then
            # makes is theirs: finding 4), and the next step, reading the tip
            # again, records base-moved. A base that moves between this reading
            # and GitHub's merge is not caught (a stated limit):
            # --match-head-commit guards the head only.
            line = store.one_line(
                f"factory: {item_id} merge of pull request #{number} not asked: "
                f"{self.cfg['git']['branch']} moved on {self.cfg['git']['remote']}", 1000)
            done = self._apply(item, since, {"do": "withdrawn", "head": seen["head"],
                                             "line": line}, seen)
            if done is None:
                self.out["lines"].append(line)      # the row moved: the line all the same
            self._done(item, done)
            return
        if not self._still_here(item_id, since):
            return                      # taken out or moved while the tip was read: no call
        self.asked = True
        if deploy.asked(self.cfg):      # before the call: it may merge and get no answer
            self.settle_deploy()
            deploy.merged(self.state, item_id, number, self.now)
        try:
            fgit.gh(["pr", "merge", str(number), "--repo", repo,
                     f"--{intent['cfg']['merge']['method']}", "--delete-branch",
                     "--match-head-commit", seen["head"]], timeout=MERGE_TIMEOUT)
        except fgit.GhError as e:
            kind = gh_class(e)
            if kind == "unclear" and item_id in self.unclear:
                kind = "refused"        # it came again, a tick later
            if kind == "transient":
                retries = self.state.setdefault("mergeRetries", {})
                retries[item_id] = retries.get(item_id, 0) + 1
                if retries[item_id] > MERGE_RETRIES:
                    kind = "refused"    # GitHub has not answered this one for too long
            if kind != "refused":
                if kind == "unclear":
                    self.state.setdefault("mergeUnclear", {})[item_id] = e.text
                if github_down(e):
                    raise Unreachable(e.kind, e.text) from None
                self.problems.append(fgit.clean(f"{item_id}: {e.text}"))
                return
            self._forget(item_id)
            deploy.dropped(self.state, item_id)
            self._done(item, self._apply(item, since, {"do": "refused", "text": e.text}, seen))
            return
        self._forget(item_id)
        self._say([["pr-merge-asked", {"item": item_id, "number": number}]])

    def _apply(self, item, since, decision, seen, away=False):
        """Write what `decision` means for the item, under the write lock
        taken once, if it is still at merge since `since` (with `away`:
        still back at build, verify or review, and then only a merge or a
        close is written). Returns (kind, events, lines), or None when the
        row moved (and, for the intent, when the row as it is now would not
        be merged on `seen` under the config as it is now, which the
        intent's decision then carries as "cfg")."""
        from factory import _entered, _merged, _parked     # here: factory.py imports this module
        item_id, now, do = item["id"], self.now, decision["do"]
        if away and do not in ("shipped", "park", "elsewhere"):
            return None
        with core.write_lock(self.path):
            data = core.load(self.path)
            try:
                row = core.get_item(data, item_id)
            except core.BacklogError:
                return None
            obj = _obj(row)
            if not (_away(row) if away else _at_merge(row)) or obj.get("stageSince") != since:
                return None
            stage = obj.get("stage")
            pr = dict(_rec(obj, "pr"))
            if do == "intend":
                if pr.get("state") != "open" or pr.get("head") != seen["head"]:
                    return None
                try:
                    cfg = store.load_config(self.path)
                    problems = store.validate_config(cfg)
                except (core.BacklogError, OSError):
                    return None         # a config that cannot be read merges nothing
                if problems:
                    return None
                again = decide(row, cfg, seen, now)
                if again["do"] != "merge":
                    return None
                decision["cfg"] = cfg
                after = dict(obj, pr=dict(again["pr"], mergeAsked={"head": seen["head"],
                                                                   "at": store.iso(now)}))
                kind, found = "intent", []
                lines = [f"factory: {item_id} merge of pull request #{pr.get('number')} asked"]
            elif do == "shipped":
                artifacts = list(row.get("artifacts") or [])
                url = pr.get("url")
                if own_address(pr) and not any(
                        isinstance(a, dict) and a.get("url") == url for a in artifacts):
                    artifacts.append({"label": "Pull request", "url": url})
                core.edit_item(data, item_id, status="shipped", artifacts=artifacts)
                after = _entered(obj, "done", {"pr": dict(pr, state="merged",
                                                          since=store.iso(now))}, now)
                kind = "shipped"
                merged = {"item": item_id, "number": pr.get("number"), "by": decision["by"]}
                if decision.get("otherCommit"):     # not the reviewed version
                    merged["otherCommit"] = True
                # The instruction files the merged build edited: the digest
                # reads them from this event, so it reads no row.
                if risk.asked(self.cfg):
                    merged["risk"] = risk.rated(row, self.cfg)["level"]
                files = [e["file"] for e in instruction_notes(row)["instructions"]]
                if files:
                    merged["instructions"] = files
                found = [["pr-merged", merged]]
                lines = [f"factory: {item_id} merged"]
            elif do == "park" and stage == "parked":
                # Already parked: it stays so, and the close is said once (a
                # closed record is not viewed again).
                after = dict(obj, pr=dict(pr, state="closed", since=store.iso(now)))
                kind = "note"
                found = [["pr-closed", {"item": item_id, "number": pr.get("number"),
                                        "reason": decision["reason"]}]]
                lines = [f"factory: {item_id} pull request #{pr.get('number')} was closed; "
                         "it stays parked"]
            elif do == "park":
                after = _parked(dict(obj, pr=dict(pr, state="closed", since=store.iso(now))),
                                stage, decision["reason"], now)
                kind, found, lines = "parked", [], []
            elif do == "back":
                answer = build.back(row, self.cfg, "merge", decision["evidence"], now,
                                    conflict=decision.get("conflict") is True,
                                    moved=decision.get("moved") is True)
                record = dict(answer.get("factory") or {},
                              pr=dict(_sent_back(obj) or {}, seen=_seen(seen)))
                if "park" in answer:
                    after = _parked(_merged(obj, record), "merge", answer["park"], now)
                    kind, found, lines = "parked", [], []
                else:
                    after = _entered(obj, "build", record, now)
                    kind = "back"
                    found = [["stage-advanced", {"item": item_id, "stage": "merge",
                                                 "to": "build"}]]
                    found += [[type_, dict(fields, item=item_id)]
                              for type_, fields in answer.get("events") or []]
                    lines = [f"factory: {item_id} merge -> build"]
            else:
                if do in ("note", "record"):
                    record = decision["pr"]
                elif do == "elsewhere":     # another repository's number: the operator's
                    record = dict(pr, who="operator",
                                  why=_ordered((pr.get("why") or []) + ["repo-changed"]))
                elif do == "returned":      # named again: held only by what else holds it
                    if pr.get("state") != "local" or "repo-changed" not in (pr.get("why") or []):
                        return None
                    why = [reason for reason in pr["why"] if reason != "repo-changed"]
                    record = dict(pr, why=why, who="operator" if why or pr.get("takenOver") is True
                                  else "factory")
                elif do == "withdrawn":     # the base moved before the call: no intent
                    asked, _ = _reading(pr.get("mergeAsked"))
                    if asked is None or asked["head"] != decision["head"]:
                        return None
                    record = {k: v for k, v in pr.items() if k != "mergeAsked"}
                elif do == "refused":       # GitHub said no: the pull request is the operator's
                    record = {k: v for k, v in pr.items() if k != "mergeAsked"}
                    record.update(who="operator", why=_ordered((pr.get("why") or []) + ["refused"]))
                else:                       # hold: a local record the operator pushes
                    if pr.get("state") != "local":
                        return None
                    record = dict(pr, who="operator",
                                  why=_ordered((pr.get("why") or []) + [decision["reason"]]))
                after = dict(obj, pr=record)
                kind, found = "note", []
                if do == "refused":
                    found.append(["pr-refused", {"item": item_id, "number": pr.get("number"),
                                                 "reason": decision["text"]}])
                if (record.get("who"), record.get("why")) != (pr.get("who"), pr.get("why")):
                    found.append(["pr-updated", {"item": item_id, "number": record.get("number"),
                                                 "who": record.get("who"),
                                                 "why": record.get("why")}])
                if do == "hold":
                    lines = [f"factory: {item_id} is the operator's to push: {decision['reason']}"]
                elif do == "record":
                    found, lines = [], []   # only where it was opened: nothing to say
                elif do == "withdrawn":
                    lines = [decision["line"]]
                elif do == "elsewhere":
                    lines = [store.one_line(
                        f"factory: {item_id} pull request #{pr.get('number')} is in "
                        f"{decision['where']}, but the remote now names "
                        f"{decision['now']}: it is yours", 1000)]
                elif do == "returned":
                    lines = [store.one_line(
                        f"factory: {item_id} pull request #{pr.get('number')} is in "
                        f"{decision['where']}, which the remote names again", 1000)]
                else:
                    lines = [f"factory: {item_id} pull request #{record.get('number')} updated"]
            if kind == "parked":
                found = [["item-parked", {"item": item_id, "stage": after["parkedFrom"],
                                          "reason": after["parkedReason"]}]]
                lines = [f"factory: {item_id} parked at {after['parkedFrom']}"]
            core.set_factory(data, item_id, after)
            core.save(self.path, data)
        return kind, found, lines

    def _clean_up(self, item) -> None:
        """The work folders and the local branch of an item that shipped or
        parked, through factory_workspace and factory_git, never by hand.
        What it ends is said for the stage the item was at (merge, or the
        stage it was away at)."""
        left = []
        stage = (item.get("factory") or {}).get("stage") or "merge"
        try:
            ws.remove(self.path, item["id"], left, stage=stage)
        except (RuntimeError, OSError) as e:
            left.append({"path": item["id"], "reason": fgit.clean(e)})
        if left:
            self._say([["workspace-leftover", {"item": item["id"], "left": [
                fgit.clean(f"{x['path']}: {x['reason']}") for x in left][:LEFT_MAX]}]])
        try:
            fgit.delete_branch(self.root, ws.branch_name(item))
        except ValueError:
            pass                    # not a factory/ branch: never deleted


def _sweep(path, state, out) -> None:
    """factory_workspace.sweep, its removals as one workspace-swept event and
    each problem as a workspace-leftover event when it was not said before
    (state["sweepNoted"])."""
    problems = []
    try:
        removed = ws.sweep(path, core.load(path), problems)
    except (RuntimeError, OSError) as e:
        removed = []
        problems.append({"id": "", "reason": fgit.clean(e)})
    if removed:
        out["events"].append(["workspace-swept", {"items": list(removed)}])
    noted = set(state.get("sweepNoted") or [])
    lines = []
    for problem in problems:
        line = f"{problem['id']}: {problem['reason']}"
        lines.append(line)
        if line not in noted:
            out["events"].append(["workspace-leftover", {"item": problem["id"],
                                                         "left": [problem["reason"]]}])
    state["sweepNoted"] = lines[:NOTED_MAX]


def _behind(state, by, reason, now, out) -> None:
    """state["mainBehind"] = {by, since, reason}, keeping `since` while it
    stands; a main-behind event when the count or the reason changed."""
    previous = state.get("mainBehind")
    record = {"by": by, "since": previous["since"] if previous else store.iso(now),
              "reason": reason}
    if not previous or (previous.get("by"), previous.get("reason")) != (by, reason):
        out["events"].append(["main-behind", {"by": by, "reason": reason}])
    state["mainBehind"] = record


def _note_sync(state, result, now, out) -> None:
    """Keep what factory_git.sync_main found in state["mainBehind"]: {"by",
    "since", "reason"} while main is behind (`by` None when git could not
    count), None otherwise. `elsewhere` (another branch checked out) and
    `off` (git.sync) bring nothing: they keep it set, by None, and are tried
    again on a later tick. A main-updated event only when main was brought
    up to date or found level after being behind; a main-behind event when
    the count or the reason changed. While the factory's own merge is left
    in progress (UNDONE), its first reason is kept: the later "a merge is in
    progress" would hide why."""
    previous = state.get("mainBehind")
    found = result["result"]
    if found == "behind":
        reason = result.get("reason") or "git did not say why"
        if previous and UNDONE in (previous.get("reason") or ""):
            reason = previous["reason"]
        _behind(state, result.get("by"), reason, now, out)
        return
    if found in ("elsewhere", "off"):
        said = result.get("reason") if found == "elsewhere" else "git.sync is off"
        _behind(state, None, f"{NOT_SYNCED}: {said or 'git did not say why'}", now, out)
        return
    if found in ("fast-forward", "merged") or previous:
        out["events"].append(["main-updated", {"result": found, "by": result.get("by")}])
    state["mainBehind"] = None


def _sync(root, cfg, state, now, out, shipped, step=None):
    """After something shipped, or while main is behind: fetch the base and
    bring local main up to date. Returns a failure's reason for mergeError,
    or None. A fetch that worked marks `step` as having reached the remote."""
    if not (shipped or state.get("mainBehind")):
        return None
    git = cfg["git"]
    if git["sync"] == "off":
        _note_sync(state, {"result": "off", "by": None, "reason": None}, now, out)
        return None
    try:
        fgit.fetch_base(root, git["remote"], git["branch"])
    except fgit.GitError as e:
        if not state.get("mainBehind"):
            reason = fgit.clean(f"the remote could not be fetched after a merge: {e.text}")
            _behind(state, None, reason, now, out)
        return e.text
    if step is not None:
        step.reached = True
    _note_sync(state, fgit.sync_main(root, git["remote"], git["branch"], git["sync"]), now, out)
    return None


def tick_step(backlog_path, cfg, state, now, emit=None) -> dict:
    """The tick's merge step, after the decisions' step, in every build mode
    (an open pull request is watched after build is switched off too), and
    never while the factory is switched off or stopped. Nothing inside a
    blackout window.

    For each item at merge, and each item back at build, verify or review
    with a pull request (_away: viewed for its merge or its close only),
    oldest stageSince first, at most STEP_ITEMS of both together: a
    local record in build mode on is pushed and opened (push_and_open, then
    record_open under the write lock), unless it is held for the operator;
    a local record with a pull request that is not pushed is viewed for its
    merge or its close only; an open one is viewed and decided,
    and what that means is written under the write lock, taken once for the
    item and only when something changes; before a merge is asked of
    GitHub, outside the lock, the intent is saved. After a shipped or
    parked item its work folders and its local branch go. A stop ends the
    walk. Then (unless stopped) the sweep of work folders no item claims
    (also after a failure: it is local), then, when nothing failed and
    something shipped or main is behind, the fetch and the bringing up to
    date of local main. In a project that merges by risk one merge is asked
    for in a step, and only while no deploy runs or stands failed
    (factory_deploy; state["deploy"]). A failure or a stop after something shipped marks
    main behind (`by` None), so a later tick fetches. See the module
    docstring for failures. state["mergeError"], ["mainBehind"],
    ["mergeUnclear"], ["mergeRetries"] and ["sweepNoted"] are changed in
    place. Returns
    {"events": [[type, fields]], "lines": [...]} for the caller to write
    and commit. With `emit` (a callable of type and fields) each item's
    events are written through it as soon as its row is, and are not
    returned: a tick killed during a later item's call keeps them."""
    path = Path(backlog_path).resolve()
    out = {"events": [], "lines": []}
    if windows.blocks(cfg["blackout"], now, 0) is not None:
        return out
    data = core.load(path)
    at_merge = {item["id"] for item in data["items"] if _at_merge(item)}
    for key in ("mergeUnclear", "mergeRetries"):     # an item that left merge is forgotten
        state[key] = {k: v for k, v in (state.get(key) or {}).items() if k in at_merge}
    waiting = sorted((item for item in data["items"] if _at_merge(item) or _away(item)),
                     key=lambda item: (str(item["factory"].get("stageSince") or ""),
                                       item["id"]))[:STEP_ITEMS]
    # main marked behind asks the remote for a fetch, unless git.sync is off.
    fetch = bool(state.get("mainBehind")) and cfg["git"]["sync"] != "off"
    step = _Step(path, cfg, state, now, out, emit)
    failure, stopped = None, False
    if not deploy.asked(cfg):
        state["deploy"] = None
    else:
        out["events"] += deploy.take_word(path, state, now)
    try:
        if deploy.active(state):        # a merge's deploy, or one that stands failed
            step.deploy_fine()
        for item in waiting:
            if store.stopped(path) is not None:
                stopped = True
                break
            step.item(item)
        stopped = stopped or store.stopped(path) is not None    # set during the last item
    except _StepFailed as e:
        failure = e.reason
    except fgit.GitError as e:          # TRANSPORT and Unreachable reach here (_Step.item)
        failure = e.text
    step.settle_deploy()
    if step.shipped and (stopped or failure is not None) and not state.get("mainBehind"):
        why = "the factory was stopped" if stopped else failure
        _behind(state, None, fgit.clean(f"{NOT_SYNCED} after a merge: {why}"), now, out)
    if stopped:
        return out
    _sweep(path, state, out)            # local only: it does not wait for GitHub
    # Nothing was asked of GitHub or the remote: no item needed a call (none
    # waits, or each waits for the operator) and main is not to be fetched.
    idle = not step.called and not fetch
    if failure is None:
        failure = _sync(step.root, cfg, state, now, out, step.shipped, step)
    out["events"].extend(note_failure(
        state, failure or (step.problems[0] if step.problems else None), now,
        reached=step.reached, idle=idle))
    return out
