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
            such a commit already (every .claude and CLAUDE.md is a
            protected path): this is the second lock. Last, a new checkout
            of the head (factory_workspace.new_pass, under the token the
            spec chose), made every time, so the run reads exactly the
            commit and nothing a verification command left behind: new_pass
            removes every earlier pass of the item first, verify's included;
  spec      the run, built with stage_spec (Read,Grep,Glob, no skills,
            structured): stages.review's limits, the model review_model
            picks, the new checkout as its working folder and a copy of
            input.json at <checkout>/.factory/input.json (.factory/ is
            excluded from the checkout's git status);
  input     the item, its decisions and assumptions, the build's summary,
            choices and flags, the verification results, the changed files,
            and the diff up to core.REVIEW_DIFF_MAX bytes (past that, null
            and diffOmitted: the run reads the tree);
  validate  the result's shape, every text within its limit and on one
            plain line, `changes` with at least one blocker and `pass` with
            none, and each finding's file in the head's tree or deleted by
            the build (checked with git in the main repository, never
            opened);
  next      (inside the write lock: no git, no slow work) the reviewed
            record; `pass` and `escalate` go to merge with a pull-request
            record, `changes` back to build with the findings as evidence
            (factory_build.back), or parks a return past the rework limit.

No command of any kind runs in the review's checkout: no set-up, no
verification command, and the run's own tools only read. After new_pass
returns, the launcher runs no git with the checkout as its repository; every
git call of this stage (the settings, the diff, the file list, the checks of
the findings) runs in the main repository on the commits. The pass's home
and temporary folder are unused.

Registered as factory_stages.STAGES["review"] when this module loads, which
factory_stages does at its end. This module must not import factory.py at
load; prepare takes NotNow from it at call time.
"""
from __future__ import annotations

import copy
import os
import re
import time
from pathlib import Path

import core
import factory_store as store
import factory_stages as stages     # first of the factory's modules: it loads the rest in order
import factory_build as build
import factory_events as events
import factory_git as fgit
import factory_governor as governor
import factory_verify as verify
import factory_workspace as ws

INPUT_COPY = build.INPUT_COPY       # (".factory", "input.json") inside the checkout
CHECKOUT_SECONDS = 900              # prepare's checkout, all its git calls together
DETAIL_MAX = 600                    # a settings problem, as the attempt's error
LEFTOVERS_MAX = 20
_HEX40 = re.compile(r"[0-9a-f]{40}")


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
         "line": {"type": "integer", "minimum": 1},
         "text": _text(core.FINDING_TEXT_MAX)}, ["severity", "file", "text"])},
    "reason": _text(core.REVIEWED_REASON_MAX),
}, ["verdict", "reason"])
"""The review result, as the run's --json-schema. Every rule, and every rule
a schema cannot say, is checked again in review_validate."""

CRITERION_KEYS = ("criterion", "status", "where")
FINDING_KEYS = ("severity", "file", "text")
FINDING_OPTIONAL = ("line",)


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
    structured (stage_spec, which refuses a change of tools or noSkills)."""
    checkout = os.path.realpath(
        ws.pass_paths(ctx["backlog_path"], item["id"], ws.new_token())["checkout"])
    copy_path = os.path.join(checkout, *INPUT_COPY)
    text = stages.prompt("review").replace("{input}", copy_path)
    return stages.stage_spec(cfg, "review", text, jsonSchema=REVIEW_SCHEMA,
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


# ------------------------------------------------------------------- prepare ----

def review_prepare(item, cfg, ctx) -> None:
    """Check the row, the branch and the project's settings at the head, then
    make the run's checkout. See the module's docstring for what refuses the
    tick (NotNow) and what is a failed attempt (core.BacklogError). The
    checkout is bounded by CHECKOUT_SECONDS and calls ctx["check"] before
    each git step (a stop or a blackout window passes through). Leftovers of
    earlier passes that could not be removed are a workspace-leftover event.
    Writes nothing in ctx["runDir"], and runs no command."""
    import factory                      # at call time: factory imports this module's registry
    NotNow = factory.NotNow
    backlog, root = ctx["backlog_path"], ctx["root"]
    _record, head, _base = _records(item)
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
    if problem is not None:
        raise core.BacklogError("the build's head cannot be reviewed: "
                                + fgit.clean(problem, DETAIL_MAX))
    ctx["check"]()
    try:
        folders = ws.new_pass(backlog, item, head, token=token,
                              deadline=time.monotonic() + CHECKOUT_SECONDS, check=ctx["check"])
    except fgit.GitError as e:
        raise core.BacklogError(f"the checkout could not be made: {e.text or e.kind}") from None
    lines = verify._leftover_lines(folders["leftovers"])[:LEFTOVERS_MAX]
    if lines:
        try:                            # bookkeeping never changes the outcome
            events.append(backlog, "workspace-leftover", item=item["id"], left=lines)
        except OSError:
            pass


# --------------------------------------------------------------------- input ----

def review_input(item, cfg, data, ctx) -> dict:
    """What the review run reads as input.json. The file list and the diff
    are read in the main repository, on the commits."""
    import factory_decisions as decisions
    root = ctx["root"]
    record, head, base = _records(item)
    obj = item.get("factory") or {}
    checked = obj.get("verify") if isinstance(obj.get("verify"), dict) else {}
    diff = fgit.diff_text(root, base, head, core.REVIEW_DIFF_MAX)
    payload = {
        "item": {key: item.get(key) for key in ("id", "name", "description")},
        "decisions": [{"question": d["question"], "answer": decisions.answer_text(d)}
                      for d in obj.get("decisions") or []
                      if isinstance(d, dict) and "answer" in d],
        "assumptions": [{"question": a.get("question"), "answer": a.get("answer")}
                        for a in obj.get("assumptions") or [] if isinstance(a, dict)],
        "build": {key: copy.deepcopy(record.get(key))
                  for key in ("summary", "choices", "followUps", "door", "testsChanged",
                              "triedToPush", "files", "lines")},
        "verify": {"commands": [{"name": c.get("name"), "exit": c.get("exit")}
                                for c in checked.get("commands") or [] if isinstance(c, dict)],
                   "baseTests": checked.get("baseTests")},
        "files": fgit.changed(root, base, head),
        "diff": diff,
        "diffOmitted": diff is None,
        "base": base,
        "head": head,
    }
    payload.update(stages.previous_problem(item))
    return payload


# ------------------------------------------------------------------ validate ----

def _is_whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _line_problem(value, most: int, label: str):
    """Why `value` is not one plain line (stages.plain_line_problem) of 1 to
    `most` characters, or None. Such a text reaches the row, an event and a
    pull request."""
    if not (isinstance(value, str) and value.strip()):
        return f"{label}: must be a non-empty text"
    if len(value) > most:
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
        try:
            fgit.check_path(path)
        except ValueError:
            return f"{label}: {path!r} is not a path inside the repository"
        try:
            if fgit.exists_in(self.root, self.head, path) or path in self.deleted():
                return None
        except fgit.GitError as e:
            return f"{label}: {path!r} could not be checked: {e.text or e.kind}"
        return f"{label}: {path!r} is neither in the built tree nor a path the build deleted"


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
    if "line" in entry and not (_is_whole(entry["line"]) and entry["line"] >= 1):
        problems.append(f"{label}.line: must be a whole number, 1 or more")
    return problems


def review_validate(result, item, ctx) -> list:
    """Problems with a review result, whatever the schema said: no unknown
    key, a verdict and a reason, at most core.CRITERIA_MAX criteria and
    core.FINDINGS_MAX findings, every text within its limit and one plain
    line, a finding's line 1 or more, its file in the head's tree or one the
    build deleted, `changes` with a blocker and `pass` with none. A git that
    fails makes a problem, never a raise."""
    if not isinstance(result, dict):
        return ["the result must be an object"]
    problems = [f"{key}: is not a field of the result" for key in result
                if key not in REVIEW_SCHEMA["properties"]]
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
    blockers = 0
    if "findings" in result:
        findings = result["findings"]
        if not (isinstance(findings, list) and len(findings) <= core.FINDINGS_MAX):
            problems.append(f"findings: must be a list of at most {core.FINDINGS_MAX}")
        else:
            try:
                _record, head, base = _records(item)
            except core.BacklogError as e:
                return problems + [str(e)]
            tree = _Tree(ctx["root"], base, head)
            for n, entry in enumerate(findings):
                problems.extend(_finding_problems(entry, f"findings[{n}]", tree))
            blockers = sum(1 for f in findings
                           if isinstance(f, dict) and f.get("severity") == "blocker")
    if verdict == "changes" and blockers == 0:
        problems.append("verdict: changes needs at least one finding of severity blocker")
    if verdict == "pass" and blockers > 0:
        problems.append("verdict: pass must carry no finding of severity blocker")
    return problems


# ---------------------------------------------------------------------- next ----

def first_record(item, cfg, now) -> dict:
    """The item's pull-request record on its way to merge.

    A stand-in, replaced by factory_merge.first_record in Task 9 of the
    execution plan: a pull-request record the row already holds is kept as
    it is (it carries pr.branch, which names the item's branch), else
    {"state": "local", "since": now}."""
    pr = (item.get("factory") or {}).get("pr")
    if isinstance(pr, dict):
        return copy.deepcopy(pr)
    return {"state": "local", "since": store.iso(now)}


def _finding_line(entry) -> str:
    where = entry["file"] + (f":{entry['line']}" if entry.get("line") is not None else "")
    return f"{entry['severity']} {where} {entry['text']}"


def evidence(findings) -> str:
    """The findings as the rework evidence, one line each,
    "<severity> <file>:<line> <text>" (no ":<line>" without a line), the
    blockers first, then the rest in the order the review gave them."""
    ordered = sorted(findings, key=lambda f: core.SEVERITIES.index(f["severity"]))
    return "\n".join(_finding_line(f) for f in ordered)


def review_next(item, result, ctx) -> dict:
    """The answer for a result that passed review_validate. Runs inside
    core.write_lock: no git, no slow work. The reviewed record is the result
    with when, the run, the head reviewed and the model; the `reviewed`
    event comes first."""
    now, cfg, run = ctx["now"], ctx["cfg"], ctx["run"]
    _build_record, head, _base = _records(item)
    record = {"at": store.iso(now), "run": run, "head": head,
              "model": review_model(item, cfg), "verdict": result["verdict"],
              "reason": result["reason"]}
    for key in ("acceptance", "findings"):
        if key in result:
            record[key] = copy.deepcopy(result[key])
    findings = result.get("findings") or []
    seen = ["reviewed", {"run": run, "verdict": result["verdict"],
                         "blockers": sum(1 for f in findings if f["severity"] == "blocker")}]
    if result["verdict"] in ("pass", "escalate"):
        view = dict(item, factory=dict(item.get("factory") or {}, reviewed=record))
        return {"stage": "merge",
                "factory": {"reviewed": record, "pr": first_record(view, cfg, now)},
                "events": [seen]}
    answer = build.back(item, cfg, "review", evidence(findings), now)
    answer["factory"] = dict(answer.get("factory") or {}, reviewed=record)
    answer["events"] = [seen] + list(answer.get("events") or [])
    return answer


stages.STAGES["review"] = {
    "context": True,
    "prepare": review_prepare,
    "spec": review_spec,
    "input": review_input,
    "result": "structured",
    "validate": review_validate,
    "next": review_next,
}
