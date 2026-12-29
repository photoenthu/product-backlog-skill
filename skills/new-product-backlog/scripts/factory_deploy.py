# skills/new-product-backlog/scripts/factory_deploy.py
"""What a push to the project's main branch started on GitHub, for a project
that merges by risk (merge.upTo at a level): the factory merges only while
nothing is running there and nothing has failed.

The factory has no access to a host. A project that deploys on a push does it
with GitHub's workflows, so their runs are what is read (factory_merge asks
`gh run list`, `cleaned` reads the answer). What a workflow does is not known:
one that only runs tests on a push counts like one that deploys.

`judge` says what the runs mean, `after` keeps that in state["deploy"] and
returns the events, `go_on` is the operator's word that a failed or an endless
run is to be passed over. `go_on` takes the tick's lock, as factory.resume
does; while a tick holds it (a build can take an hour) the word is kept in
go-on.json beside the state, and the next merge step takes it from there
(`take_word`). A deploy that a workflow starts after another one (GitHub's
workflow_run) is not a push's run and is not seen: a stated limit. It imports
core, factory_store and factory_events only."""
from __future__ import annotations

import json
import time
from datetime import timedelta
from pathlib import Path

import core
import factory_events as events
import factory_store as store

FIELDS = ("databaseId,workflowDatabaseId,workflowName,status,conclusion,headSha,createdAt,"
          "startedAt")
RUNS_READ = 50                  # the newest runs of a push to the branch
START_MINUTES = 5               # how long after a merge the next one waits for its first run
LATE_MINUTES = 60               # how long a run of it that appears later is still looked for
FAILED = ("failure", "timed_out", "startup_failure")
FINE = ("success", "neutral", "skipped")
PASSED_OVER = ("cancelled", "stale")    # says nothing: the workflow's run before it counts
IGNORED_MAX = 50                # run ids the operator passed over, remembered
NAME_MAX = 100
STATES = ("fine", "waiting", "overdue", "failed")
STANDING = ("failed", "overdue")        # the operator is told, and may say to go on
LOCK_TRIES, LOCK_PAUSE = 20, 0.1
NOTHING = "there is no failed or unfinished deploy to go on from"


def asked(cfg) -> bool:
    """Whether this project's merges wait for its deploys."""
    return store.merge_level(cfg) != "kinds" and store.stage_mode(cfg, "merge") == "on"


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _time(value):
    try:
        return store.parse_iso(value)
    except (TypeError, ValueError):
        return None


def _verdict(status, conclusion) -> str:
    """"failed", "fine", "over" (says nothing) or "waiting" for one run; a
    value nobody knows waits, and is told as unfinished in the end."""
    if status != "completed":
        return "waiting"
    return ("failed" if conclusion in FAILED else "fine" if conclusion in FINE
            else "over" if conclusion in PASSED_OVER else "waiting")


def cleaned(found) -> list | None:
    """gh's answer as [{"id", "key", "workflow", "verdict", "sha", "at"}], the
    newest first, or None when it is not a list of runs this module can read.
    `key` tells the workflows apart: two may have one name."""
    if not isinstance(found, list):
        return None
    runs = []
    for entry in found:
        if not (isinstance(entry, dict) and _whole(entry.get("databaseId"))
                and _time(entry.get("createdAt")) is not None):
            return None
        name = store.one_line(entry.get("workflowName"), NAME_MAX) or "a workflow"
        key = entry.get("workflowDatabaseId")
        # A run started again keeps its id and its first time: its own start
        # says how long it has been going.
        began = entry.get("startedAt")
        runs.append({"id": entry["databaseId"], "key": key if _whole(key) else name,
                     "workflow": name, "at": entry["createdAt"],
                     "began": began if _time(began) is not None else entry["createdAt"],
                     "sha": entry.get("headSha"),
                     "verdict": _verdict(entry.get("status"), entry.get("conclusion"))})
    return sorted(runs, key=lambda run: (_time(run["at"]), run["id"]), reverse=True)


def record(state) -> dict:
    """state["deploy"] with every value of a usable shape, whatever a hand
    edit left there. Never raises."""
    kept = state.get("deploy") if isinstance(state, dict) else None
    kept = dict(kept) if isinstance(kept, dict) else {}
    watch = kept.get("watch")
    if not (isinstance(watch, dict) and isinstance(watch.get("item"), str)
            and _time(watch.get("at")) is not None):
        watch = None
    ids = {name: [n for n in kept.get(name) or [] if _whole(n)]
           if isinstance(kept.get(name), list) else [] for name in ("runs", "ignored", "waived")}
    failing = kept.get("failing") if isinstance(kept.get("failing"), list) else []
    failing = [{"id": run["id"], "key": run["key"], "verdict": "failed", "sha": run.get("sha"),
                "workflow": store.one_line(run.get("workflow"), NAME_MAX) or "a workflow"}
               for run in failing if isinstance(run, dict) and _whole(run.get("id"))
               and (_whole(run.get("key")) or isinstance(run.get("key"), str))]
    return {"state": kept.get("state") if kept.get("state") in STATES else "fine",
            "since": kept.get("since") if _time(kept.get("since")) is not None else None,
            "workflow": kept.get("workflow") if isinstance(kept.get("workflow"), str) else None,
            "item": kept.get("item") if isinstance(kept.get("item"), str) else None,
            "number": kept.get("number") if _whole(kept.get("number")) else None,
            "repo": kept.get("repo") if core.is_repo(kept.get("repo")) else None,
            "runs": ids["runs"], "ignored": ids["ignored"], "waived": ids["waived"],
            "failing": failing, "watch": watch}


def active(state) -> bool:
    """Whether the next step has to read the runs although no merge is due: a
    merge whose deploy has not ended, a state that stands, or an unfinished
    run the operator passed over, which can still fail."""
    kept = record(state)
    return kept["watch"] is not None or kept["state"] != "fine" or bool(kept["waived"])


def judge(runs, kept, cfg, now) -> dict:
    """{"state", "runs", "workflow", "sha", "failing"}: what `runs` (cleaned's)
    mean for the next merge. The newest run of each workflow counts, one that
    says nothing passed over. A failure the operator passed over is fine
    (`ignored`), and so is an unfinished run they passed over while it is
    unfinished (`waived`): when it fails after all, that is news. A workflow
    known as failed (`failing`) and not among the runs that were read still
    is: it takes a later run of that workflow to end a failure, not fifty
    runs of another.

    failed    one of them failed;
    overdue   one has not ended after merge.deployWaitMinutes;
    waiting   one has not ended, or the factory merged less than
              START_MINUTES ago and no run for that merge is there yet;
    fine      otherwise, also for a project without such a workflow."""
    newest = {}
    for run in runs:
        if run["verdict"] != "over":
            newest.setdefault(run["key"], run)
    passed = {"failed": kept["ignored"], "waiting": kept["waived"]}
    counted = [run for run in newest.values() if run["id"] not in passed.get(run["verdict"], ())]
    limit = timedelta(minutes=cfg["merge"]["deployWaitMinutes"])

    failed = [run for run in counted if run["verdict"] == "failed"]
    failed += [run for run in kept["failing"]
               if run["key"] not in newest and run["id"] not in kept["ignored"]]

    def said(name, those):
        return {"state": name, "runs": [run["id"] for run in those], "failing": failed,
                "workflow": those[0]["workflow"] if those else None,
                "sha": those[0]["sha"] if those else None}
    if failed:
        return said("failed", failed)
    open_ = [run for run in counted if run["verdict"] == "waiting"]
    late = [run for run in open_ if now - _time(run["began"]) >= limit]
    if late:
        return said("overdue", late)
    if open_:
        return said("waiting", open_)
    watch = kept["watch"]
    if (watch is not None and now - _time(watch["at"]) < timedelta(minutes=START_MINUTES)
            and not any(run["sha"] == watch.get("sha") for run in runs)):
        return said("waiting", [])
    return said("fine", [])


def merged(state, item, number, now) -> None:
    """GitHub took the factory's merge of `item`: its deploy is watched."""
    kept = record(state)
    kept["watch"] = {"item": item, "number": number, "sha": None, "at": store.iso(now)}
    state["deploy"] = kept


def dropped(state, item) -> None:
    """GitHub refused the factory's merge of `item`: nothing is watched."""
    kept = record(state)
    if kept["watch"] is not None and kept["watch"]["item"] == item:
        state["deploy"] = dict(kept, watch=None)


def landed(state, item, number, sha, now) -> None:
    """The factory's merge of `item` was seen on GitHub as the commit `sha`,
    also when the call that asked for it got no answer."""
    kept = record(state)
    watch = kept["watch"]
    if watch is None or watch["item"] != item:
        merged(state, item, number, now)
        kept = state["deploy"]
    kept["watch"]["sha"] = sha if isinstance(sha, str) else None
    state["deploy"] = kept


def after(state, runs, cfg, repo, now) -> list:
    """Keep what `runs` mean in state["deploy"], and return the events:
    `deploy-failed` and `deploy-overdue` once for each run, with the item when
    the run is of the factory's last merge; `deployed` when every run of that
    merge ended well. A merge that started no run is forgotten in silence."""
    kept = record(state)
    found, watch = judge(runs, kept, cfg, now), kept["watch"]
    mine = [run for run in runs if watch is not None and watch.get("sha")
            and run["sha"] == watch["sha"]]
    out, new = [], [n for n in found["runs"] if n not in kept["runs"]]
    changed = found["state"] != kept["state"]
    kept.update(state=found["state"], runs=found["runs"], workflow=found["workflow"], repo=repo,
                failing=[{k: run[k] for k in ("id", "key", "workflow", "sha")}
                         for run in found["failing"]])
    if changed or new:
        kept["since"] = store.iso(now)
    if found["state"] in STANDING:
        if changed or new:
            own = watch is not None and watch.get("sha") and found["sha"] == watch["sha"]
            kept.update(item=watch["item"] if own else None,
                        number=watch.get("number") if own else None)
            said = {"workflow": found["workflow"], "run": found["runs"][0]}
            if own:
                said.update(item=watch["item"], number=watch.get("number"))
            out.append([f"deploy-{found['state']}", said])
        if found["state"] == "failed":
            kept["watch"] = None        # told; nothing more is to be learned of it
    else:
        kept.update(item=None, number=None)
        if found["state"] == "fine" and watch is not None and watch.get("sha"):
            if mine and all(run["verdict"] == "fine" for run in mine):
                out.append(["deployed", {"item": watch["item"], "number": watch.get("number")}])
            # No run of it yet: merges go on, and one that appears late is
            # still told as this merge's.
            if mine or now - _time(watch["at"]) >= timedelta(minutes=LATE_MINUTES):
                kept["watch"] = None
        elif found["state"] == "fine" and watch is not None \
                and now - _time(watch["at"]) >= timedelta(days=1):
            kept["watch"] = None        # its merge was never seen: closed or taken over
    # A run stays passed over only while it is among those that are read, and
    # as what it was: one that is started again and fails again is news.
    if runs:
        for name, verdict in (("ignored", "failed"), ("waived", "waiting")):
            there = {run["id"] for run in runs if run["verdict"] == verdict}
            kept[name] = [n for n in kept[name] if n in there][-IGNORED_MAX:]
    state["deploy"] = kept
    return out


def shown(state, cfg, path=None):
    """What the status says of it: {"state", "since", "workflow", "item",
    "number", "url", "canGoOn", "goingOn"}, or None while nothing waits for a
    deploy, also in the minutes after a merge in which its first run may still
    appear (most projects never start one). The address is made from the
    repository's name and the run's number, never taken from what GitHub
    answered. goingOn: the operator said to go on, and the next merge step
    does it."""
    kept = record(state)
    if not asked(cfg) or kept["state"] == "fine" or not kept["runs"]:
        return None
    word = _word(path) if path is not None and kept["state"] in STANDING else None
    going = word is not None and set(kept["runs"]) <= set(word["runs"])
    return {"state": kept["state"], "since": kept["since"], "workflow": kept["workflow"],
            "item": kept["item"], "number": kept["number"],
            "url": (f"https://github.com/{kept['repo']}/actions/runs/{kept['runs'][0]}"
                    if kept["repo"] else None),
            "run": kept["runs"][0], "goingOn": going,
            "canGoOn": kept["state"] in STANDING and not going}


def word_path(backlog_path) -> Path:
    return store.factory_dir(backlog_path) / "go-on.json"


def _word(path):
    """The operator's word that waits for the next merge step, {"runs", "by"},
    or None for none and for a file that is not one. Never raises."""
    try:
        found = json.loads(word_path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    runs = found.get("runs") if isinstance(found, dict) else None
    runs = [n for n in runs if _whole(n)] if isinstance(runs, list) else []
    return {"runs": runs, "by": store.one_line(found.get("by"), 20)} if runs else None


def go_on(backlog_path, by, now=None) -> dict:
    """The operator's word that the runs that hold merging now are passed
    over: those very runs, so the next failure stops merging again. Written
    under the tick lock, because a running tick writes the state back at its
    end; while one keeps the lock the word waits for the next merge step, and
    "later" is True. Raises BacklogError when nothing stands."""
    path = Path(backlog_path).resolve()
    now = now or store.now_utc()
    kept = record(store.load_state(path))
    if kept["state"] not in STANDING or not kept["runs"]:
        raise core.BacklogError(NOTHING)
    for attempt in range(LOCK_TRIES):
        with store.tick_lock(path) as held:
            if held:
                state = store.load_state(path, strict=True)
                passed = _pass(state, record(state)["runs"], now)
                if passed is None:
                    raise core.BacklogError(NOTHING)
                store.save_state(path, state)
                _drop_word(path)
                events.append(path, "deploy-passed-over", now=now, by=by, **passed)
                return dict(passed, later=False)
        if attempt < LOCK_TRIES - 1:
            time.sleep(LOCK_PAUSE)
    store.write_json(word_path(path), {"runs": kept["runs"], "by": by, "at": store.iso(now)})
    return {"state": kept["state"], "workflow": kept["workflow"], "item": kept["item"],
            "later": True}


def take_word(path, state, now) -> list:
    """Do what the operator said while a tick had the lock (go_on): the
    events. The caller is the merge step, under the tick lock. The word names
    its runs, so one that comes too late passes nothing else over."""
    word = _word(path)
    _drop_word(path)
    passed = _pass(state, word["runs"], now) if word else None
    return [["deploy-passed-over", dict(passed, by=word["by"])]] if passed else []


def _drop_word(path) -> None:
    try:
        word_path(path).unlink()
    except OSError:
        pass                            # none there, or it is read again: it does no harm


def _pass(state, runs, now):
    """Pass the standing `runs` over in state["deploy"]: {"state", "workflow",
    "item"}, or None when none of them stands. A standing run that is not
    among them keeps merging stopped."""
    kept = record(state)
    if kept["state"] not in STANDING or not set(kept["runs"]) & set(runs):
        return None
    passed = {"state": kept["state"], "workflow": kept["workflow"], "item": kept["item"]}
    name = "ignored" if kept["state"] == "failed" else "waived"
    kept[name] = (kept[name] + [n for n in kept["runs"] if n in runs])[-IGNORED_MAX:]
    kept["failing"] = [run for run in kept["failing"] if run["id"] not in runs]
    kept["runs"] = [n for n in kept["runs"] if n not in runs]
    if not kept["runs"]:
        kept.update(state="fine", since=store.iso(now), item=None, number=None, workflow=None)
    state["deploy"] = kept
    return passed


def shown_state(path) -> str:
    return record(store.load_state(path))["state"]
