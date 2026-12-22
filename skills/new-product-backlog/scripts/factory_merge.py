# skills/new-product-backlog/scripts/factory_merge.py
"""The merge stage: code, not a run. Pure stdlib.

For each item at `merge` the tick's own step (tick_step) pushes the
reviewed commit to the item's factory/ branch, opens or updates its pull
request with `gh`, watches it, and merges it only when every gate passes.
Otherwise the pull request is the operator's, and the row says why.

  gates       a pure function of the row and the config, in the order of
              core.PR_REASONS. A gate that cannot be evaluated (a record
              that is missing, a value of the wrong kind) fails and names
              itself;
  first_record the pull-request record an item arrives at merge with (the
              review stage calls it);
  safe, title, body   the pull request's text, built from validated fields
              only: every text a model or the operator wrote goes through
              safe, so it cannot notify anyone, link an issue, or carry
              HTML, a line break, a control character or an absolute path;
  push_and_open   the network part of opening: the push and gh;
  record_open the row write after it (the caller holds the write lock);
  view, decide    what GitHub says about an open pull request, and what
              the launcher does about it (decide is pure);
  tick_step   the step itself.

Merge only what was reviewed. The commit pushed is the row's reviewed head,
which must be the build's head, the head verification passed on, and the
tip of the item's branch in the main repository; anything else is refused
and nothing is pushed. A pull request whose head on GitHub is not the one
the launcher pushed has been taken over: from then on only its merge or
its close is acted on.

No network call (a push, a fetch, gh) is made while the write lock is held:
each row write takes core.write_lock once, outermost, after the call, and
first checks that the item is still at merge since the same moment. A row
that moved meanwhile is left as it is. A failure to reach GitHub or the
remote (TRANSPORT) changes no row, is recorded as state["mergeError"] with
one merge-failed event when its reason changes, and ends the step; it is
never an attempt. Any other git or gh failure belongs to its item: the item
is left as it is, the reason is recorded the same way, and the step goes on
with the next item. A step that met no failure clears mergeError.

This module must not import factory.py at load (factory.py imports it); it
takes _entered, _merged and _parked from it inside the functions that need
them.
"""
from __future__ import annotations

import copy
import json
import re
from datetime import timedelta
from pathlib import Path

import core
import factory_store as store
import factory_stages as stages     # first of the factory's modules: it loads the rest in order
import factory_build as build
import factory_doors as doors
import factory_git as fgit
import factory_intake as intake
import factory_notify as notify
import factory_review as review
import factory_windows as windows
import factory_workspace as ws

UNCLASSED = "(none)"            # build.classes for a path in no class: never a class name
TESTS_CLASS = "tests"
GATES = core.PR_REASONS[:10]    # mode ... review: what gates() can say
STICKY = ("checks-timeout", "refused")     # once said, kept for as long as the pull request is open
TRANSPORT = ("network", "timeout", "auth", "missing")   # not the item's fault: mergeError
STEP_ITEMS = 10                 # items at merge looked at in one step, oldest first
TITLE_MAX = 120
BODY_MAX = 60_000
NAME_MAX = 100                  # a check's or a command's name, a door's name, in the text
ZWSP = "\u200b"                 # put after @ and after # before a digit
GH_TIMEOUT = 60
MERGE_TIMEOUT = 120
LEFT_MAX = 20                   # workspace-leftover lines in one event
NOTED_MAX = 50                  # sweep problems remembered
CLOSED_REASON = "the pull request was closed without merging"
NOT_GITHUB = "the remote is not a GitHub repository"
UNDONE = "could not undo it"    # factory_git: the factory's own merge was left in progress
VIEW_FIELDS = "state,mergeable,headRefOid,statusCheckRollup,url"
GH_STATES = ("OPEN", "CLOSED", "MERGED")
MERGEABLE = ("MERGEABLE", "CONFLICTING", "UNKNOWN")
FAILED_CONCLUSIONS = ("FAILURE", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE")
FAILED_STATES = ("FAILURE", "ERROR")
PENDING_STATES = ("PENDING", "EXPECTED")
_HEX40 = re.compile(r"[0-9a-f]{40}")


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


# ------------------------------------------------------------ the gates ----

def path_class(path, status, cfg) -> str | None:
    """The auto-merge class of one changed path: `tests` for a file the
    change adds (status "A") under stages.verify.testPaths; else the first
    class of merge.classes one of whose patterns matches; else None. A test
    that existed and changed is never `tests`."""
    if status == "A" and any(doors.path_matches(p, path)
                             for p in cfg["stages"]["verify"]["testPaths"]):
        return TESTS_CLASS
    for name, patterns in cfg["merge"]["classes"].items():
        if any(doors.path_matches(p, path) for p in patterns or []):
            return name
    return None


def gates(item, cfg) -> list:
    """The reasons the launcher may not merge `item`, in the order of
    core.PR_REASONS; empty when it may. Pure. A record or a value that
    cannot be read fails its gate."""
    obj = _obj(item)
    built, triage = _rec(obj, "build"), _rec(obj, "triage")
    verified, reviewed = _rec(obj, "verify"), _rec(obj, "reviewed")
    head = built.get("head") if _commit(built.get("head")) else None
    limits = cfg["merge"]
    found = []
    if store.stage_mode(cfg, "merge") != "on":
        found.append("mode")
    if triage.get("route") != "hands-off":
        found.append("route")
    classes = built.get("classes")
    if not (isinstance(classes, list) and classes
            and all(isinstance(c, str) and c in limits["auto"] for c in classes)):
        found.append("class")
    if "door" not in built or built.get("door") or triage.get("door"):
        found.append("door")
    if built.get("testsChanged") != []:
        found.append("tests-changed")
    if not reviewed or review.person_merges(reviewed):
        found.append("escalated")
    if built.get("triedToPush") is not False:
        found.append("tried-to-push")
    lines, files, binary = built.get("lines"), built.get("files"), built.get("binary")
    if not (_whole(lines) and _whole(files) and binary == 0 and not isinstance(binary, bool)
            and lines <= limits["maxLines"] and files <= limits["maxFiles"]):
        found.append("size")
    if not (verified.get("passed") is True and head and verified.get("head") == head):
        found.append("verify")
    if not (reviewed.get("verdict") in ("pass", "escalate") and head
            and reviewed.get("head") == head):
        found.append("review")
    return found


def would_merge(item, cfg) -> bool:
    """Whether every gate but the mode passes: what merge mode on would do."""
    return not [reason for reason in gates(item, cfg) if reason != "mode"]


def first_record(item, cfg, now) -> dict:
    """The pull-request record an item arrives at merge with. State `local`
    (the reviewed head is not on GitHub yet), on the item's branch, unless
    the row's record is open and already carries the reviewed head. A
    record the row holds keeps its head (the lease of the next push) unless
    its pull request was merged, and its number and address while it was
    open or waiting to be pushed again, so a rebuild goes back onto its own
    pull request. Either way `why` is gates(item, cfg), and `who` is
    `factory` when it is empty."""
    obj = _obj(item)
    old = _rec(obj, "pr")
    record = {"state": "local", "since": store.iso(now), "branch": ws.branch_name(item)}
    state = old.get("state")
    if state in ("open", "local", "closed") and _commit(old.get("head")):
        record["head"] = old["head"]
    if state in ("open", "local"):
        for key in ("number", "url"):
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

def safe(text, limit) -> str:
    """`text` as one plain line (factory_notify.plain: no control or format
    character, no line break, an absolute path cut to its last segment), a
    zero-width space after every @ and after a # that a digit follows, and <
    as &lt;, cut to `limit` characters. In a pull request an @name notifies
    whoever it names and a #12 links whatever it numbers."""
    line = notify.plain(text, limit).replace("<", "&lt;").replace("@", "@" + ZWSP)
    line = re.sub(r"#(?=[0-9])", "#" + ZWSP, line)
    if len(line) <= limit:
        return line
    return line[:max(0, limit - 3)].rstrip() + "..."


def title(item) -> str:
    """`<id>: <name>`, made safe, at most TITLE_MAX characters."""
    return safe(f"{item.get('id')}: {item.get('name') or ''}", TITLE_MAX)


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
          "precedent": "a precedent"}.get(answer.get("by"))
    return said, by


def _section(heading, lines) -> list:
    return [f"## {heading}", ""] + (lines or ["None."]) + [""]


def body(item) -> str:
    """The pull request's Markdown, from the row's validated fields only:
    the build's summary, its choices, the decisions and assumptions, each
    verification command and whether it passed (never its output), the
    review, the flags in plain words, what was left out on purpose, and a
    last line naming the item. Every text anyone but this code wrote goes
    through safe. At most BODY_MAX characters."""
    obj = _obj(item)
    built, triage = _rec(obj, "build"), _rec(obj, "triage")
    verified, reviewed = _rec(obj, "verify"), _rec(obj, "reviewed")
    out = [safe(built.get("summary") or "The build gave no summary.", core.SUMMARY_MAX), ""]
    out += _section("Choices the build made", [
        f"- {safe(c.get('question'), core.QUESTION_MAX)}: {safe(c.get('choice'), core.CHOICE_MAX)}"
        f". Why: {safe(c.get('why'), core.WHY_MAX)}" for c in _list(built.get("choices"))])
    decided = []
    for decision in _list(obj.get("decisions")):
        said, by = _answered(decision)
        decided.append(f"- {safe(decision.get('question'), core.QUESTION_MAX)}: "
                       f"{safe(said, core.WRITTEN_ANSWER_MAX)}"
                       + (f" (answered by {by})" if by else ""))
    out += _section("Decisions", decided)
    out += _section("Assumptions", [
        f"- {safe(a.get('question'), core.QUESTION_MAX)}: {safe(a.get('answer'), core.ENTRY_ANSWER_MAX)}"
        for a in _list(obj.get("assumptions"))])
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
    said = [f"Verdict: {safe(reviewed.get('verdict') or 'none', 20)}.",
            safe(reviewed.get("reason") or "", core.REVIEWED_REASON_MAX)]
    for finding in _list(reviewed.get("findings")):
        line = finding.get("line")
        where = safe(finding.get("file"), core.PATH_MAX) + (f":{line}" if _whole(line) else "")
        said.append(f"- {safe(finding.get('severity'), 20)} {where}: "
                    f"{safe(finding.get('text'), core.FINDING_TEXT_MAX)}")
    withheld = _texts(reviewed.get("withheld"))
    if withheld:
        said.append("Not shown to the reviewer, so a person merges this:")
        said += [f"- {safe(w, core.WITHHELD_TEXT_MAX)}" for w in withheld]
    out += _section("Review", [s for s in said if s])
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
    if withheld:
        flags.append("- The reviewer was not shown all of the change.")
    out += _section("Flags", flags)
    out += _section("Left out on purpose", [f"- {safe(f, core.FOLLOW_UP_MAX)}"
                                            for f in _texts(built.get("followUps"))])
    last = f"Built by the backlog factory from {safe(item.get('id'), 20)}."
    text = "\n".join(out + [last])      # out ends with an empty line: a paragraph of its own
    if len(text) > BODY_MAX:
        text = text[:BODY_MAX - len(last) - 2] + "\n\n" + last
    return text


# ------------------------------------------------------- opening, by gh ----

def _repo(root, cfg) -> str:
    """The remote's owner/name on GitHub, else GitError("other", NOT_GITHUB)."""
    slug = fgit.remote_slug(root, cfg["git"]["remote"])
    if slug is None:
        raise fgit.GitError("other", NOT_GITHUB)
    return slug


def _pushable(root, item) -> tuple:
    """(head, branch) of an item that may be pushed: at merge, built, its
    verify record passed on the build's head, its review of that head
    passed or escalated, and its branch in the main repository at that
    head. Else GitError("refused", ...): nothing is pushed."""
    obj = _obj(item)
    built, verified, reviewed = _rec(obj, "build"), _rec(obj, "verify"), _rec(obj, "reviewed")
    head = built.get("head")
    if not (obj.get("stage") == "merge" and built.get("outcome") == "built" and _commit(head)
            and verified.get("passed") is True and verified.get("head") == head
            and reviewed.get("head") == head
            and reviewed.get("verdict") in ("pass", "escalate")):
        raise fgit.GitError("refused", "the row has no passing verification and review of "
                                       "one built commit: nothing is pushed")
    branch = ws.branch_name(item)
    try:
        fgit.check_factory_branch(branch)
    except ValueError:
        raise fgit.GitError("refused", "the row's branch is not a factory/ branch: "
                                       "nothing is pushed") from None
    tip = fgit.head_of(root, f"refs/heads/{branch}")
    if tip != head:
        raise fgit.GitError("refused", f"the branch {branch} is not at the reviewed commit "
                                       f"{head[:12]}: nothing is pushed")
    return head, branch


def _json(out, what):
    try:
        return json.loads(out)
    except ValueError:
        raise fgit.GhError("other", f"{what} gave an answer that is not JSON") from None


def _pr_fact(entry) -> bool:
    url = entry.get("url") if isinstance(entry, dict) else None
    number = entry.get("number") if isinstance(entry, dict) else None
    return (isinstance(number, int) and not isinstance(number, bool) and number >= 1
            and isinstance(url, str) and url.startswith("https://") and len(url) <= core.URL_MAX
            and not any(c.isspace() or ord(c) < 32 for c in url))


def _open_one(repo, branch):
    """{"number", "url"} of an open pull request from `branch`, else None."""
    out = fgit.gh(["pr", "list", "--repo", repo, "--head", branch, "--state", "open",
                   "--json", "number,url"], timeout=GH_TIMEOUT)
    found = _json(out, "gh pr list")
    if not (isinstance(found, list) and all(_pr_fact(entry) for entry in found)):
        raise fgit.GhError("other", "gh pr list gave an answer that is not a list of "
                                    "pull requests")
    return {"number": found[0]["number"], "url": found[0]["url"]} if found else None


def push_and_open(backlog_path, item, cfg) -> dict:
    """Push the item's reviewed head to its branch on the remote (with the
    lease pr.head when one was pushed before), then update the open pull
    request from that branch, or create one against git.branch. Takes no
    lock: the network part. Every gh call names --repo, so gh never runs
    git in the main repository. Returns {"number", "url", "head"}. Raises
    GitError (GhError for gh): kind other with NOT_GITHUB for a remote not
    on GitHub, refused for a row or a branch that may not be pushed."""
    root = stages.project_root(Path(backlog_path).resolve())
    repo = _repo(root, cfg)
    head, branch = _pushable(root, item)
    lease = _rec(_obj(item), "pr").get("head")
    fgit.push(root, cfg["git"]["remote"], branch, lease=lease if _commit(lease) else None,
              commit=head)
    found = _open_one(repo, branch)
    text = body(item)
    if found is not None:
        fgit.gh(["pr", "edit", str(found["number"]), "--repo", repo, "--title", title(item),
                 "--body-file", "-"], timeout=GH_TIMEOUT, input=text)
    else:
        fgit.gh(["pr", "create", "--repo", repo, "--base", cfg["git"]["branch"],
                 "--head", branch, "--title", title(item), "--body-file", "-"],
                timeout=GH_TIMEOUT, input=text)
        found = _open_one(repo, branch)
        if found is None:
            raise fgit.GhError("other", "gh pr create left no open pull request")
    return {"number": found["number"], "url": found["url"], "head": head}


WATCH_KEYS = ("seen", "checksSince", "mergeAsked", "takenOver", "wouldMerge")


def record_open(backlog_path, item_id, facts, now, since=None) -> dict:
    """Write the pull request push_and_open opened: pr.state open, since now,
    with its number, address and head, and nothing of an earlier watch. The
    caller holds core.write_lock. intake.Changed when the item is gone, is
    no longer at merge, or (with `since`) has another stageSince."""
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
              number=facts["number"], url=facts["url"], head=facts["head"])
    core.set_factory(data, item_id, dict(obj, pr=pr))
    core.save(path, data)
    return {"item": item_id, "line": f"factory: {item_id} pull request #{facts['number']} opened",
            "events": [["pr-opened", {"item": item_id, "number": facts["number"]}]]}


# --------------------------------------------------------- watching one ----

def _check(entry) -> str:
    """`failed`, `pending` or `passed` for one entry of statusCheckRollup (a
    CheckRun's status and conclusion, a StatusContext's state). An entry
    with none of the three, or that is not an object, is pending."""
    if not isinstance(entry, dict):
        return "pending"
    conclusion = entry.get("conclusion") or None
    state, status = entry.get("state"), entry.get("status")
    if conclusion in FAILED_CONCLUSIONS or state in FAILED_STATES:
        return "failed"
    if (status is not None and status != "COMPLETED" and conclusion is None) \
            or state in PENDING_STATES:
        return "pending"
    if status is None and state is None and conclusion is None:
        return "pending"
    return "passed"


def view(slug, number) -> dict:
    """What GitHub says about pull request `number`: {"state" (OPEN, CLOSED
    or MERGED), "mergeable" (MERGEABLE, CONFLICTING, UNKNOWN or None),
    "head", "checks" (none, pending, passed or failed), "failed" (the names
    of the failed checks, at most core.FAILED_CHECKS_MAX, each one line)}.
    GhError("other") for an answer it does not understand."""
    out = fgit.gh(["pr", "view", str(number), "--repo", slug, "--json", VIEW_FIELDS],
                  timeout=GH_TIMEOUT)
    found = _json(out, "gh pr view")
    rollup = found.get("statusCheckRollup") if isinstance(found, dict) else None
    if not (isinstance(found, dict) and found.get("state") in GH_STATES
            and _commit(found.get("headRefOid")) and isinstance(rollup, (list, type(None)))):
        raise fgit.GhError("other", "gh pr view gave an answer the factory does not understand")
    rollup = rollup or []
    failed, pending = [], False
    for entry in rollup:
        verdict = _check(entry)
        if verdict == "failed":
            name = entry.get("name") or entry.get("context")
            failed.append(store.one_line(name, core.CHECK_NAME_MAX) or "a check")
        pending = pending or verdict == "pending"
    checks = "failed" if failed else "pending" if pending else "passed" if rollup else "none"
    mergeable = found.get("mergeable")
    return {"state": found["state"], "mergeable": mergeable if mergeable in MERGEABLE else None,
            "head": found["headRefOid"], "checks": checks,
            "failed": failed[:core.FAILED_CHECKS_MAX]}


def _seen(seen) -> dict:
    return {"mergeable": seen["mergeable"], "checks": seen["checks"],
            "failed": list(seen["failed"])}


def _ready(seen) -> bool:
    return seen["mergeable"] == "MERGEABLE" and seen["checks"] in ("none", "passed")


def _watched(item, cfg, seen, now) -> dict:
    """The open pull request's record after `seen`: what was seen, when
    pending checks were first seen, who merges and why (the gates, the
    reasons once said that stay, `review` when the pushed head is not the
    built one, `checks-timeout` past merge.checksWaitMinutes), and in merge
    mode report whether the launcher would merge it now."""
    obj = _obj(item)
    pr = copy.deepcopy(_rec(obj, "pr"))
    record = dict(pr, seen=_seen(seen))
    why = gates(item, cfg) + [r for r in pr.get("why") or [] if r in STICKY]
    if pr.get("head") != _rec(obj, "build").get("head"):
        why.append("review")            # what is on GitHub is not what was reviewed
    if seen["checks"] == "pending":
        start = pr.get("checksSince")
        try:
            began = store.parse_iso(start)
        except (TypeError, ValueError):
            start, began = store.iso(now), now
        record["checksSince"] = start
        if now - began >= timedelta(minutes=cfg["merge"]["checksWaitMinutes"]):
            why.append("checks-timeout")
    else:
        record.pop("checksSince", None)
    why = _ordered(why)
    record["who"] = "operator" if why else "factory"
    record["why"] = why
    if store.stage_mode(cfg, "merge") == "report":
        record["wouldMerge"] = _ready(seen) and not [r for r in why if r != "mode"]
    else:
        record.pop("wouldMerge", None)
    return record


def decide(item, cfg, seen, now) -> dict:
    """What the launcher does about an open pull request GitHub describes
    as `seen` (view's answer), in the order of the spec's table. Pure.

    {"do": "shipped"} merged; {"do": "park", "reason"} closed; a head that
    is not pr.head: taken over, a note, and from then on nothing but the
    first two rows; {"do": "back", "evidence"} a conflict or a failed
    check; {"do": "merge"} when no reason stands, GitHub says MERGEABLE,
    the checks are none or passed and no merge was asked yet; else
    {"do": "note", "pr": <the new record>}, or {"do": "nothing"} when the
    record would not change."""
    pr = _rec(_obj(item), "pr")
    if seen["state"] == "MERGED":
        return {"do": "shipped"}
    if seen["state"] == "CLOSED":
        return {"do": "park", "reason": CLOSED_REASON}
    if pr.get("takenOver") is True:
        return {"do": "nothing"}
    if seen["head"] != pr.get("head"):
        record = dict(copy.deepcopy(pr), seen=_seen(seen), takenOver=True, who="operator",
                      why=["taken-over"])
        record.pop("wouldMerge", None)
        return {"do": "note", "pr": record}
    if seen["mergeable"] == "CONFLICTING":
        return {"do": "back",
                "evidence": f"the pull request conflicts with {cfg['git']['branch']}"}
    if seen["checks"] == "failed":
        return {"do": "back",
                "evidence": "these checks failed: " + (", ".join(seen["failed"]) or "a check")}
    record = _watched(item, cfg, seen, now)
    if not record["why"] and _ready(seen) and not pr.get("mergeAsked"):
        return {"do": "merge"}
    return {"do": "nothing"} if record == pr else {"do": "note", "pr": record}


# ------------------------------------------------------------- the step ----

class _StepFailed(Exception):
    """The step cannot go on for any item: `reason`, for mergeError."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def note_failure(state, reason, now) -> list:
    """Record `reason` as state["mergeError"] (None clears it), keeping its
    `since` while the reason stands. Returns the merge-failed event to
    write, only when the reason changed."""
    if reason is None:
        state["mergeError"] = None
        return []
    previous = state.get("mergeError") or {}
    if previous.get("reason") == reason:
        return []
    state["mergeError"] = {"reason": reason, "since": store.iso(now)}
    return [["merge-failed", {"reason": reason}]]


def _at_merge(item) -> bool:
    obj = item.get("factory")
    return (isinstance(obj, dict) and obj.get("stage") == "merge"
            and item.get("status") not in ("shipped", "discarded"))


class _Step:
    """One step's walk over the items at merge."""

    def __init__(self, path, cfg, now, out):
        self.path, self.cfg, self.now, self.out = path, cfg, now, out
        self.root = stages.project_root(path)
        self.problems, self.shipped, self._slug = [], False, None

    def repo(self) -> str:
        if self._slug is None:
            try:
                self._slug = _repo(self.root, self.cfg)
            except fgit.GitError as e:
                raise _StepFailed(e.text) from None
        return self._slug

    def item(self, item) -> None:
        """One item; a failure that is its own is noted and the walk goes on."""
        try:
            self._one(item)
        except fgit.GitError as e:
            if e.kind in TRANSPORT:
                raise
            self.problems.append(f"{item['id']}: {e.text}")

    def _one(self, item) -> None:
        obj = item["factory"]
        pr = _rec(obj, "pr") or {"state": "local"}
        since = obj.get("stageSince")
        if pr.get("state") == "local":
            if store.stage_mode(self.cfg, "build") != "on":
                return              # pushing needs build mode on, or the operator's button
            self.repo()
            facts = push_and_open(self.path, item, self.cfg)
            with core.write_lock(self.path):
                try:
                    done = record_open(self.path, item["id"], facts, self.now, since)
                except intake.Changed:
                    return
            self.out["events"].extend(done["events"])
            self.out["lines"].append(done["line"])
            return
        if pr.get("state") != "open":
            return
        number = pr.get("number")
        if not (_whole(number) and number >= 1):
            raise fgit.GitError("other", "the open pull request's record has no number")
        repo = self.repo()
        seen = view(repo, number)
        decision = decide(item, self.cfg, seen, self.now)
        if decision["do"] == "nothing":
            return
        if decision["do"] == "merge":
            if store.stopped(self.path) is not None:
                return
            decision = {"do": "note", "pr": self._merge(item, repo, number, pr, seen)}
        done = self._apply(item, since, decision, seen)
        if done is None:
            return                  # the row moved while GitHub was asked
        kind, found, lines = done
        self.out["events"].extend(found)
        self.out["lines"].extend(lines)
        if kind in ("shipped", "parked"):
            self._clean_up(item)
        self.shipped = self.shipped or kind == "shipped"

    def _merge(self, item, repo, number, pr, seen) -> dict:
        """Ask GitHub to merge, for the reviewed head only; the record after."""
        record = _watched(item, self.cfg, seen, self.now)
        try:
            fgit.gh(["pr", "merge", str(number), "--repo", repo,
                     f"--{self.cfg['merge']['method']}", "--delete-branch",
                     "--match-head-commit", pr["head"]], timeout=MERGE_TIMEOUT)
        except fgit.GhError as e:
            if e.kind in TRANSPORT:
                raise
            record.update(who="operator", why=_ordered(record["why"] + ["refused"]))
            self.out["events"].append(["pr-refused", {"item": item["id"], "number": number,
                                                      "reason": e.text}])
        else:
            record["mergeAsked"] = store.iso(self.now)
            self.out["events"].append(["pr-merge-asked", {"item": item["id"], "number": number}])
        return record

    def _apply(self, item, since, decision, seen):
        """Write what `decision` means for the item, under the write lock
        taken once, if it is still at merge since `since`. Returns (kind,
        events, lines), or None when the row moved."""
        from factory import _entered, _merged, _parked     # here: factory.py imports this module
        item_id, now, do = item["id"], self.now, decision["do"]
        with core.write_lock(self.path):
            data = core.load(self.path)
            try:
                row = core.get_item(data, item_id)
            except core.BacklogError:
                return None
            obj = _obj(row)
            if obj.get("stage") != "merge" or obj.get("stageSince") != since:
                return None
            pr = dict(_rec(obj, "pr"))
            if do == "shipped":
                by = "factory" if pr.get("mergeAsked") else "operator"
                artifacts = list(row.get("artifacts") or [])
                url = pr.get("url")
                if isinstance(url, str) and url and not any(
                        isinstance(a, dict) and a.get("url") == url for a in artifacts):
                    artifacts.append({"label": "Pull request", "url": url})
                core.edit_item(data, item_id, status="shipped", artifacts=artifacts)
                after = _entered(obj, "done", {"pr": dict(pr, state="merged",
                                                          since=store.iso(now))}, now)
                kind = "shipped"
                found = [["pr-merged", {"item": item_id, "number": pr.get("number"), "by": by}]]
                lines = [f"factory: {item_id} merged"]
            elif do == "park":
                after = _parked(dict(obj, pr=dict(pr, state="closed", since=store.iso(now))),
                                "merge", decision["reason"], now)
                kind, found, lines = "parked", [], []
            elif do == "back":
                answer = build.back(row, self.cfg, "merge", decision["evidence"], now)
                record = dict(answer.get("factory") or {}, pr=dict(pr, seen=_seen(seen)))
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
                record = decision["pr"]
                after = dict(obj, pr=record)
                kind, found = "note", []
                if (record.get("who"), record.get("why")) != (pr.get("who"), pr.get("why")):
                    found.append(["pr-updated", {"item": item_id, "number": record.get("number"),
                                                 "who": record.get("who"),
                                                 "why": record.get("why")}])
                lines = [f"factory: {item_id} pull request #{record.get('number')} updated"]
            if kind == "parked":
                found = [["item-parked", {"item": item_id, "stage": "merge",
                                          "reason": after["parkedReason"]}]]
                lines = [f"factory: {item_id} parked at merge"]
            core.set_factory(data, item_id, after)
            core.save(self.path, data)
        return kind, found, lines

    def _clean_up(self, item) -> None:
        """The work folders and the local branch of an item that shipped or
        parked, through factory_workspace and factory_git, never by hand."""
        left = []
        try:
            ws.remove(self.path, item["id"], left, stage="merge")
        except (RuntimeError, OSError) as e:
            left.append({"path": item["id"], "reason": fgit.clean(e)})
        if left:
            self.out["events"].append(["workspace-leftover", {"item": item["id"], "left": [
                fgit.clean(f"{x['path']}: {x['reason']}") for x in left][:LEFT_MAX]}])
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


def _note_sync(state, result, now, out) -> None:
    """Keep what factory_git.sync_main found in state["mainBehind"]: {"by",
    "since", "reason"} while main is behind (`by` None when git could not
    count), None otherwise. A main-updated event when main was brought up
    to date or stopped being behind; a main-behind event when the count or
    the reason changed. While the factory's own merge is left in progress
    (UNDONE), its first reason is kept: the later "a merge is in progress"
    would hide why."""
    previous = state.get("mainBehind")
    found = result["result"]
    if found == "behind":
        reason = result.get("reason") or "git did not say why"
        if previous and UNDONE in (previous.get("reason") or ""):
            reason = previous["reason"]
        record = {"by": result.get("by"), "since": previous["since"] if previous
                  else store.iso(now), "reason": reason}
        if not previous or (previous.get("by"), previous.get("reason")) != (record["by"], reason):
            out["events"].append(["main-behind", {"by": record["by"], "reason": reason}])
        state["mainBehind"] = record
        return
    if found in ("fast-forward", "merged") or previous:
        out["events"].append(["main-updated", {"result": found, "by": result.get("by")}])
    state["mainBehind"] = None


def _sync(root, cfg, state, now, out, shipped):
    """After something shipped, or while main is behind: fetch the base and
    bring local main up to date. Returns a failure's reason for mergeError,
    or None."""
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
            state["mainBehind"] = {"by": None, "since": store.iso(now), "reason": reason}
            out["events"].append(["main-behind", {"by": None, "reason": reason}])
        return e.text
    _note_sync(state, fgit.sync_main(root, git["remote"], git["branch"], git["sync"]), now, out)
    return None


def tick_step(backlog_path, cfg, state, now) -> dict:
    """The tick's merge step, after the decisions' step, in every build mode
    (an open pull request is watched after build is switched off too), and
    never while the factory is switched off or stopped. Nothing inside a
    blackout window.

    For each item at merge, oldest stageSince first, at most STEP_ITEMS: a
    local record in build mode on is pushed and opened (push_and_open, then
    record_open under the write lock); an open one is viewed and decided,
    and what that means is written under the write lock, taken once for the
    item and only when something changes; a merge is asked of GitHub
    first, outside the lock. After a shipped or parked item its work
    folders and its local branch go. Then the sweep of work folders no item
    claims (also after a failure: it is local), then, when nothing failed and
    something shipped or main is behind, the fetch and the bringing up to
    date of local main. A failure after something shipped marks main behind
    (`by` None), so the next tick fetches. See the module docstring for
    failures. state["mergeError"], ["mainBehind"] and ["sweepNoted"] are
    changed in place. Returns {"events": [[type, fields]], "lines": [...]}
    for the caller to write and commit."""
    path = Path(backlog_path).resolve()
    out = {"events": [], "lines": []}
    if windows.blocks(cfg["blackout"], now, 0) is not None:
        return out
    data = core.load(path)
    waiting = sorted((item for item in data["items"] if _at_merge(item)),
                     key=lambda item: (str(item["factory"].get("stageSince") or ""),
                                       item["id"]))[:STEP_ITEMS]
    step = _Step(path, cfg, now, out)
    failure = None
    try:
        for item in waiting:
            if store.stopped(path) is not None:
                return out
            step.item(item)
    except _StepFailed as e:
        failure = e.reason
    except fgit.GitError as e:          # only TRANSPORT reaches here (_Step.item)
        failure = e.text
    _sweep(path, state, out)            # local only: it does not wait for GitHub
    if failure is None:
        try:
            failure = _sync(step.root, cfg, state, now, out, step.shipped)
        except _StepFailed as e:
            failure = e.reason
    elif step.shipped and not state.get("mainBehind"):
        # Something shipped before the failure: the next tick fetches.
        reason = fgit.clean(f"main was not brought up to date after a merge: {failure}")
        state["mainBehind"] = {"by": None, "since": store.iso(now), "reason": reason}
        out["events"].append(["main-behind", {"by": None, "reason": reason}])
    out["events"].extend(note_failure(
        state, failure or (step.problems[0] if step.problems else None), now))
    return out
