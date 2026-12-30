#!/usr/bin/env python3
"""Command-line interface for the new-product-backlog skill. The ONLY supported
way to mutate the backlog JSON file (the local editor server calls the same
`core` functions). Pure stdlib.

Subcommands:
  init <path>
  add <path> --name N [--description D --status S --priority P
       --depends BL-001,BL-002 --dnbb YYYY-MM-DD --notes T
       --artifact label=url (repeatable) --before TEXT --after TEXT
       --mine TEXT --manual --json]
       (creates the file, and any missing parent dirs, if it doesn't exist)
  edit <path> <id> [same flags as add but the steps, plus --clear-dnbb and
       --no-manual; supports --json]
       (--manual: you build it yourself, and the factory never picks it)
  steps <path> [<id>] [--json]         (what only the operator can do, and can do now)
  step <path> <id> --before TEXT | --after TEXT | --mine TEXT [--why T]
  step <path> <id> --done N | --not-needed N [--note T]
       (add a step only the operator can do: before the build, after merging, or
       all of the item; or tick one off)
  discard <path> <id> [--notes T --json]
  rm <path> <id> [--force --json]
  get <path> <id>
  list <path> [--status S --priority P]
  find <path> [--name-contains STR --status S --priority P
       --artifact-url STR --depends-on BL-NNN]  (always JSON output)
  validate <path>
  next-id <path>
  now
  serve <path> [--port N] [--no-commit] [--commit-delay SECONDS]
  default-path [--root DIR]
  prioritize-context <path>            (JSON: goals, open items, learnings)
  prioritize-propose <path> --scores FILE [--critical-max PCT --high-max PCT
       --low-min PCT --weights G,U,L]  (writes the proposal the editor reviews)
  prioritize-learn <path> --principle TEXT [--from L-001,L-002]
  factory tick <path>                  (one launcher pass; what launchd runs)
  factory status <path> [--json]
  factory stop <path> | factory resume <path>
  factory go-on <path>                 (merge again although a deploy failed or does not end)
  factory enable <path> | factory disable <path>
  factory config <path> [--set FILE]   (print the settings, or replace them)
  factory set-stage <path> <id> <stage> | factory leave <path> <id>
  factory select <path> --report       (what today's selection would take; writes nothing)
  factory review <path> <id> --accept [--route R] [--no-groom] | --send-back NOTE | --remove
       [--since TIME]                  (the operator's answer to an item waiting at decide)
  factory decisions <path> [<id>] [--full] [--json]   (the decisions and assumptions waiting on you)
  factory decide <path> <id> <Qn> --option KEY | --text TEXT [--note T] [--no-precedent]
  factory decide <path> <id> --assumption N --text TEXT [--note T] [--no-precedent]
  factory decide <path> <id> --continue
       [--since TIME]                  (answer a decision, dispute an assumption, or go on)
  factory drawing <path> [<id>] [--approve | --change TEXT | --mock] [--since TIME] [--json]
                                       (the drawing of a new screen: look, approve, ask for changes
                                       or for a mock page)
  factory note <path> [--write | --add N | --dismiss N] [--note TIME] [--json]
                                       (the weekly note on what keeps going wrong: look, have one
                                       written now, take a suggestion or turn it down)
  factory precedents <path> [--retire D-NNN] [--json]
  factory prs <path> [--full] [--json] (the pull requests at merge, who merges each and what to
                                       look at; --full adds the whole detail)
  factory pr <path> <id> --open | --send-back NOTE [--since TIME]
                                       (push and open its pull request, or send it back to build)
  factory clear-door <path> <id> [--since TIME]
                                       (remove a recorded door today's door check no longer finds)
  factory doctor <path> [--probe]      (is this project ready? --probe starts one real run)
  factory launchd <path> install|uninstall|print
  factory telegram <path> setup|test|status|install|uninstall|poll
       (the computer's Telegram bot: set it up, try it, its reader job)
  --version
"""
from __future__ import annotations

import argparse
import json
import re
import shlex
import signal
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compat  # noqa: E402
import core  # noqa: E402

__version__ = "1.13"


def default_backlog_path(root: str | Path | None = None) -> Path:
    """Resolve the conventional backlog file location: `root` if given, else
    the current git repo's toplevel (`git rev-parse --show-toplevel`), else
    the current working directory; joined with docs/backlog/product-backlog.json."""
    if root is not None:
        base = Path(root)
    else:
        try:
            result = subprocess.run(
                ["git", "rev-parse", "--show-toplevel"],
                capture_output=True, check=True, **compat.TEXT,
            )
            base = Path(result.stdout.strip())
        except (subprocess.CalledProcessError, FileNotFoundError, OSError):
            base = Path.cwd()
    return (base / "docs" / "backlog" / "product-backlog.json").absolute()


def _parse_depends(value: str | None) -> list[str] | None:
    if value is None:
        return None
    return [d.strip() for d in value.split(",") if d.strip()]


def _parse_artifacts(pairs: list[str] | None) -> list[dict] | None:
    if not pairs:
        return None
    out = []
    for pair in pairs:
        if "=" not in pair:
            raise core.BacklogError(f"--artifact must be label=url, got: {pair}")
        label, url = pair.split("=", 1)
        out.append({"label": label.strip(), "url": url.strip()})
    return out


def _parse_weights(value: str) -> dict:
    """"5,3,2" -> weights for goalAlignment, urgency, leverage."""
    import prioritize
    parts = [x.strip() for x in value.split(",")]
    if len(parts) != len(prioritize.DIMENSIONS):
        raise core.BacklogError("--weights needs three numbers: goalAlignment,urgency,leverage")
    try:
        numbers = [float(x) for x in parts]
    except ValueError:
        raise core.BacklogError(f"--weights must be numbers, got: {value}")
    return {dim: (int(n) if n == int(n) else n)
            for dim, n in zip(prioritize.DIMENSIONS, numbers)}


def _one_line(text: str, limit: int = 200) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit - 3] + "..."


def _decision(d: dict) -> str:
    """`L-004 2026-11-02 | you kept it at high | <reason>` for a standing decision."""
    verb = "kept it at" if d.get("source") == "proposal-rejected" else "set it to"
    return (f"{d.get('event')} {(d.get('at') or '')[:10]} | you {verb} {d.get('level')} | "
            f"{_one_line(d.get('reason')) or 'no reason given'}")


def _counts(dist: dict) -> str:
    return ", ".join(f"{level} {dist.get(level, 0)}" for level in core.PRIORITIES)


def _add_common_flags(sp, require_name):
    sp.add_argument("--name", required=require_name)
    sp.add_argument("--description")
    sp.add_argument("--status", choices=core.STATUSES)
    sp.add_argument("--priority", choices=core.PRIORITIES)
    sp.add_argument("--depends", help="comma-separated BL-NNN ids")
    sp.add_argument("--dnbb", help="doNotBuildBefore date YYYY-MM-DD")
    sp.add_argument("--notes")
    sp.add_argument("--artifact", action="append", help="label=url (repeatable)")
    sp.add_argument("--json", action="store_true", help="print the item as JSON")


STEP_FLAGS = (("before", "before"), ("after", "after"), ("mine", "all"))   # flag, a step's when


def _steps_lines(listed: dict) -> list:
    """`steps` for a person: what can be done now, by what it holds up. A
    step's number is what `step --done` takes."""
    if not listed["count"]:
        return ["nothing only you can do right now"]
    lines = []
    for group in listed["groups"]:
        lines.append(f"{group['title']}:")
        for step in group["steps"]:
            lines.append(f"  {_shown(step['item'])} step {step['id']}: {_shown(step['text'])}")
            if step.get("why"):
                lines.append(f"      why you: {_shown(step['why'])}")
    return lines


def _item_steps_lines(item: dict) -> list:
    """`steps` for one item: every step it has, the closed ones too."""
    import factory_steps
    titles = {"before": "before the build", "after": "after merging", "all": "all of the item"}
    lines = [f"{_shown(item['id'])}  {_shown(item['name'])}"]
    to_do = factory_steps.open_steps(item)
    for step in factory_steps.on_item(item):
        closed = step.get("closed")
        if closed is not None:
            state = "done" if closed["how"] == "done" else "not needed"
        elif step in to_do:
            state = "to do"
        elif item["status"] == "discarded":
            state = "not needed any more"
        else:
            state = "done" if step["when"] == "all" else "never ticked off"
        lines.append(f"  step {step['id']} ({titles[step['when']]}, {state}): "
                     f"{_shown(step['text'])}")
        if step.get("why"):
            lines.append(f"      why you: {_shown(step['why'])}")
        if closed and closed.get("note"):
            lines.append(f"      note: {_shown(closed['note'])}")
    return lines if len(lines) > 1 else lines + ["  no step is yours"]


def _step(args, path: Path) -> int:
    """The `step` command: add one of the operator's steps, or tick one off.
    In a project no factory runs in it writes the backlog as `edit` does, with
    no event and no commit."""
    import factory_steps
    import factory_store
    now = factory_store.now_utc()
    adds = next(((when, getattr(args, flag)) for flag, when in STEP_FLAGS
                 if getattr(args, flag) is not None), None)
    if adds is not None and args.note is not None:
        raise core.BacklogError("--note goes with --done or --not-needed")
    if adds is None and args.why is not None:
        raise core.BacklogError("--why goes with --before, --after or --mine")
    with core.write_lock(path):
        if adds is not None:
            result = factory_steps.add(path, args.id, adds[0], adds[1], args.why, now)
        elif args.done is not None:
            result = factory_steps.close(path, args.id, args.done, "done", args.note, now, "cli")
        else:
            result = factory_steps.close(path, args.id, args.not_needed, "not-needed", args.note,
                                         now, "cli")
    if factory_store.factory_dir(path).is_dir():
        _settled(path, result, now)
    if args.json:
        print(json.dumps(core.get_item(core.load(path), args.id), indent=2))
    else:
        print(_shown(result["summary"]))
    return 0


def _daily_lines(status: dict) -> list:
    """One line per job that ran, was skipped or gave up today (UTC), from
    the state's daily record. Nothing for a job that has not run today."""
    import factory_stages
    daily = status["state"].get("daily")
    now = status.get("now")
    if not (isinstance(daily, dict) and isinstance(now, str) and daily.get("day") == now[:10]):
        return []
    lines = []
    for name in factory_stages.JOBS:
        record = daily.get(name)
        if not isinstance(record, dict):
            continue
        attempts = record.get("attempts") if isinstance(record.get("attempts"), int) else 0
        why = f" ({record['error']})" if isinstance(record.get("error"), str) else ""
        outcome = record.get("outcome")
        if outcome == "ok":
            lines.append(f"today: {name} ran")
        elif outcome == "skipped":
            lines.append(f"today: {name} skipped{why}")
        elif outcome == "gave-up":
            lines.append(f"today: {name} gave up after {attempts} "
                         f"attempt{'' if attempts == 1 else 's'}{why}")
        elif attempts > 0:
            lines.append(f"today: {name} failed {attempts} time{'' if attempts == 1 else 's'}, "
                         f"tried again later{why}")
    return lines


def _telegram_line(status: dict, path) -> list:
    """The `telegram:` line of `factory status`, while this project's
    notify.telegram is on, built from status["telegram"] alone
    (factory.telegram_status): the bot, or that none is set up, the sends
    Telegram refuses, the last send and read errors, the reader job's
    standing read error, and how long no read has completed when that is
    too long."""
    shown = status.get("telegram") or {}
    if not shown.get("on"):
        return []
    import factory_telegram
    where = path if path is not None else "<path>"
    if not shown.get("setUp"):
        line = f"telegram: on, but no bot is set up; run: factory telegram {where} setup"
    else:
        line = f"telegram: on, @{shown.get('bot') or '(name unknown)'}"
    refused = shown.get("refused") or 0
    if refused:
        line += f"; {refused} send{'s' if refused != 1 else ''} refused by Telegram"
    for key, name in (("error", "last send error"), ("readError", "last read error")):
        if shown.get(key):
            line += f"; {name}: {shown[key]}"
    if shown.get("readerError"):
        line += f"; the reader's reads fail: {shown['readerError']}"
    if shown.get("silent") is not None:
        line += f"; {factory_telegram.silence_words(shown['silent'])}"
    return [line]


def _decisions_line(status: dict, path) -> list:
    """The `decisions:` line of `factory status` while the questions mode
    is not off: the open decisions on items at decide, those past their
    deadline, the mode, and where to see them."""
    shown = status.get("decisions") or {}
    mode = shown.get("mode")
    if mode in (None, "off"):
        return []
    where = path if path is not None else "<path>"
    return [f"decisions: {shown.get('open', 0)} waiting ({shown.get('overdue', 0)} overdue), "
            f"mode {mode}; see: factory decisions {where}"]


def _drawing_status(status: dict, path) -> list:
    """The `drawings:` lines of `factory status`: how many wait for the
    operator, and each item that waits for a drawing nobody will make, in
    the sentence the tab shows too. Then the `noticed:` line, how many open
    items the factory proposed itself, when there are any, and the `steps:`
    line, how many things only the operator can do and can do now."""
    shown = status.get("drawings") or {}
    where = shlex.quote(str(path)) if path is not None else "<path>"
    lines = []
    if shown.get("waiting"):
        lines.append(f"drawings: {shown['waiting']} waiting for you; see: factory drawing {where}")
    for _, said in zip(shown.get("paused") or [], shown.get("pausedText") or []):
        lines.append("drawings: " + said.replace("<path>", where))
    said = (status.get("noticed") or {}).get("text")
    if said:
        lines.append("noticed: " + _shown(said))
    count = (status.get("steps") or {}).get("count")
    if count:
        from factory_asks import step_count
        lines.append(f"steps: {step_count(count)}; see: backlog.py steps {where}")
    return lines


GOING_ON = "You told it to go on: it does once it has finished what it is doing now."


def _deploy_lines(status: dict, sentence) -> list:
    """The deploy that merging waits for: the alert's sentence and the run's
    address when it failed or does not end, else that one is running."""
    deploy = status.get("deploy")
    if not deploy:
        return []
    said = sentence(f"deploy-{deploy['state']}")
    if said and deploy.get("goingOn"):
        said += " " + GOING_ON
    if not said:
        return ["deploy: one is running, and the next merge waits for it"]
    return [f"deploy: {said}"] + ([f"  {deploy['url']}"] if deploy.get("url") else [])


def factory_words_not_here() -> str:
    import factory_store
    return f"{factory_store.NOT_HERE} {factory_store.NOT_HERE_DETAIL}"


def _factory_lines(status: dict, path=None) -> list:
    """`factory status` for a person: the head, the last tick, the day's
    jobs, the probe, the account's windows, this week's spend, Telegram,
    the decisions and drawings that wait, and the items. A stage is named as
    the operator reads it (factory_asks.stage_name). A standing state (off,
    stopped, paused, a refused commit, a stage set aside, the work on pull
    requests, main behind) is said in the ready-made sentence the tab shows
    too (status()'s `alerts`)."""
    import factory
    from factory_asks import stage_name
    cfg, state = status["config"], status["state"]
    run = state.get("run")
    said = {alert["key"]: _shown(alert["text"]) for alert in status["alerts"]}

    def sentence(kind):     # the one state of a kind: "" when there is none
        return next((text for key, text in said.items() if key.split(":")[0] == kind), "")

    if not cfg["enabled"]:
        head = sentence("off")
    elif status["stopped"]:
        head = sentence("stopped") or sentence("stopped-everywhere")
    elif run and not factory.failed_past_a_run(state):
        head = (f"running {stage_name(run['stage'])}"
                + (f" for {run['item']}" if run.get("item") else ""))
    elif state.get("hold"):
        head = sentence("hold")
    elif state.get("lastOutcome") == "error":
        head = "error, the last tick failed (see factory/launchd.log)"
    elif status["blackout"]["active"]:
        head = f"in a blackout window until {status['blackout']['until']}"
    elif (state.get("refused") or {}).get("check") == "machine":
        detail = state["refused"].get("detail") or ""
        head = "waiting, " + detail if detail else "waiting"
    elif (state.get("refused") or {}).get("check") in ("reserve", "share"):
        head = "waiting for budget, " + (state["refused"].get("detail") or "")
    else:
        head = "idle"
    lines = [f"factory: {head}"]
    if not status.get("runsHere", True):
        lines.append("  " + factory_words_not_here())
    for text in (sentence("stopped"), sentence("stopped-everywhere")):
        if text and text != head:       # each stop the head does not name, the project's first
            lines.append(f"stop: {text}")
    lines.append(f"last tick: {state.get('lastTick') or 'never'}")
    lines += _daily_lines(status)
    probe = state.get("probe")
    if not probe:
        lines.append("login probe: not run yet")
    else:
        verdict = "ok" if probe["ok"] else f"FAILED ({probe.get('error') or 'no detail'})"
        until = (f", login valid until {probe['credentialExpiresAt']}"
                 if probe.get("credentialExpiresAt") else "")
        lines.append(f"login probe: {verdict} at {probe['at']}{until}")
    figures = status.get("budget")
    if figures is None:
        lines.append("account: the budget could not be read")
    else:
        for window in figures["windows"]:
            age = window.get("ageMinutes")
            lines.append(f"account: {window['name']} {window['percent']}% (resets "
                         f"{window['resetsAt']}, read "
                         f"{'at an unknown time' if age is None else f'{age} min ago'})")
        if probe and probe.get("ok") and probe.get("meter") is False:
            lines.append("account: the last probe returned no usage reading; "
                         "the reserve is not enforced")
        elif not figures["windows"]:
            lines.append("account: no reading yet")
        for model in figures["models"]:
            runs = model["runs"]
            line = (f"this week: {model['family']} ${model['costUsd']:.2f} in {runs} "
                    f"run{'' if runs == 1 else 's'}")
            if model["usedPercent"] is not None:
                line += (f", about {model['usedPercent']}% of the week "
                         f"(share {model['sharePercent']}%)")
            lines.append(line)
    if sentence("commit"):
        lines.append(f"commit: {sentence('commit')} (last refused at "
                     f"{_shown(state['commitFailed'].get('at'))})")
    for stage, record in sorted((status.get("notNow") or {}).items()):
        lines.append(f"not now: {said.get(f'not-now:{stage}', '')}" + _not_now_times(record))
    lines += _telegram_line(status, path)
    lines += _decisions_line(status, path)
    lines += _drawing_status(status, path)
    prs = status.get("prs") or []
    if prs:
        import factory_intake
        import factory_store
        build_mode = factory_store.stage_mode(cfg, "build")
        mine = sum(1 for pull in prs if factory_intake.factory_moves(pull, build_mode))
        lines.append(f"prs: {len(prs) - mine} waiting on you, {mine} the factory will merge")
    lines += _main_line(status)
    if sentence("merge"):
        lines.append(f"merge: {sentence('merge')}")
    lines += _deploy_lines(status, sentence)
    counts = ", ".join(f"{stage_name(stage)} {len(items)}"
                       for stage, items in status["board"].items())
    lines.append("items: " + (counts or "none in the factory"))
    # An open pull request of an item sent back or parked: `factory prs`
    # lists only the items at merge, and the step still watches these.
    for stage, items in status["board"].items():
        for entry in items if stage != "merge" else []:
            pr = entry.get("pr") if isinstance(entry, dict) else None
            if isinstance(pr, dict) and pr.get("state") == "open" and type(pr.get("number")) is int:
                lines.append(f"open on GitHub: {_shown(entry.get('id'))} pull request "
                             f"#{pr['number']}, while the item is at {stage_name(stage)}")
    return lines


# A review's verdict in a pull request's results: the Factory tab's fxPullRows
# says the same words (PullRequestWordingTest ties them).
REVIEW_WORDS = {"pass": "review passed", "changes": "the review asked for changes",
                "escalate": "the review asked for a person"}


def _pull_notes(pull: dict) -> list:
    """The notes of one pull request, for `factory prs --full`: each
    instruction file the build edited (the sentence pulls
    sends, instructionWords), each way the change differs from the approved
    drawing (the same, drawingWords), each line the review found not plain,
    each note for an instruction file, each thing the review found unfinished.
    What the build left out is a section of its own (_pull_detail). Every
    text through _shown."""
    def listed(key):
        value = pull.get(key)
        return value if isinstance(value, list) else []

    lines = []
    for words in listed("instructionWords") + listed("drawingWords"):
        if isinstance(words, str):
            lines.append("    " + _shown(words))
    for odd in listed("notPlain"):
        if isinstance(odd, dict):
            lines.append("    " + _shown(f"not plain ({odd.get('file')}): {odd.get('text')}: "
                                         f"{odd.get('why')}"))
    for note in listed("docNotes"):
        if isinstance(note, dict):
            lines.append("    " + _shown(f"to add to {note.get('file')}: {note.get('text')}"))
    for text in listed("unfinished"):
        if isinstance(text, str):
            lines.append("    " + _shown(f"unfinished: {text}"))
    return lines


# What stands in front of each kind of line factory_asks.lines gives, under a
# pull request's first line. A heading also ends with a colon.
ASK_INDENT = {"changed": "    What changed: ", "head": "    ", "point": "      ",
              "more": "         ", "know": "      - ", "after": "      - ",
              "standing": "    ", "detail": "    "}


def _ask_lines(pull: dict, more=None) -> list:
    """The ask of one pull request (pulls' `ask`: what changed, what to look
    at, what is good to know, what is left to do) as `factory prs` and
    `factory pr --open` print it. The lines are factory_asks.lines', which
    the tab's fxAskLines equals. `more` is the command that prints the
    detail, named after the detail's counts, or after "Full detail" when
    nothing is counted; None when the detail follows.
    Every text goes through _shown, after a mark code wrote."""
    import factory_asks
    lines = []
    said = factory_asks.lines(pull.get("ask"))
    if more and not any(kind == "detail" for kind, _ in said):
        said = said + [["detail", "Full detail"]]
    for kind, text in said:
        line = ASK_INDENT[kind] + _shown(text)
        if kind == "head":
            line += ":"
        elif kind == "detail" and more:
            line += f" (more: {_shown(more)})"
        lines.append(line)
    return lines


def _pull_line(pull: dict, cfg: dict) -> str:
    """One pull request's first line for `factory prs`: its id, its name, its
    number (or that it is not pushed) and who merges it. What there is to
    look at is the ask's, printed under it (_ask_lines). Every text through
    _shown."""
    import factory_intake
    import factory_store
    number = pull.get("number")
    number = f"#{number}" if type(number) is int else None
    state = pull.get("state")
    if state == "open":
        where = number or "open"
    elif state == "local":
        where = "not pushed" + (f" ({number})" if number else "")
    else:
        where = " ".join(x for x in (number, str(state)) if x)
    if pull.get("who") != "factory":
        who = "you merge it"
    elif factory_intake.factory_moves(pull, factory_store.stage_mode(cfg, "build")):
        who = "the factory merges it"
    else:
        who = (f"the factory merges it after you push it (factory pr <path> "
               f"{_shown(pull.get('id'))} --open)")
    return "  ".join(_shown(text) for text in (pull.get("id"), pull.get("name") or "", where,
                                               who))


def _pull_results(pull: dict) -> str:
    """The results of the verification and the review in words, for `factory
    prs --full`. The tab's detail says the same words
    (PullRequestWordingTest)."""
    checked = "verification passed" if pull.get("verify") == "passed" else "verification failed"
    if pull.get("baseTests") == "fail":
        checked += " (the tests it changed fail as they were before)"
    elif pull.get("baseTests") == "pass":
        checked += " (the tests it changed also pass as they were before)"
    review = pull.get("review")
    if pull.get("withheld") is True:
        checked += ", the review could not see everything (a person merges it)"
    elif review in REVIEW_WORDS:
        checked += ", " + REVIEW_WORDS[review]
    elif review:
        checked += f", review {review}"
    else:
        checked += ", no review"
    return checked


def _pull_detail(pull: dict) -> list:
    """What `factory prs --full` prints after the ask: the results, the notes
    (_pull_notes), when there is a reason why the factory does not merge it
    by itself, in the words the tab is sent (factory_merge.pull_words), and
    the sections the ask's detail counts (detailSections: choices, decisions,
    assumptions, what was left out). Every text through _shown."""
    import factory_merge
    lines = ["    results: " + _shown(_pull_results(pull))] + _pull_notes(pull)
    words = [words for _, words in factory_merge.pull_words(pull)]
    if words:
        lines.append("    why the factory does not merge it: " + _shown("; ".join(words)))
    for section in pull.get("detailSections") or []:
        lines.append(f"    {_shown(section['head'])}:")
        # Whole: each text in it was bounded when the section was made, and a
        # decision with a long written answer is longer than SHOWN_MAX.
        lines += ["      - " + _shown(line, None) for line in section["lines"]]
    return lines


def _main_line(status: dict) -> list:
    """The `main:` line while local main is marked behind (status'
    main.behind; None while git.sync is off): the sentence `alerts` holds
    for it. Built here from the record, because `factory prs` prints this
    line too and computes no whole status."""
    import factory_asks
    behind = (status.get("main") or {}).get("behind")
    if not isinstance(behind, dict):
        return []
    return ["main: " + _shown(factory_asks.alert("main-behind", {
        "count": behind.get("by"), "reason": behind.get("reason")}))]


def _stage_since(path: Path, item_id: str):
    """The item's stageSince as it is now, or None when it cannot be read
    (the action then refuses it with its own words)."""
    try:
        obj = core.get_item(core.load(path), item_id).get("factory")
    except core.BacklogError:
        return None
    return obj.get("stageSince") if isinstance(obj, dict) else None


def _note_lines(shown: dict, path) -> list:
    """`factory note` for a person: how the note stands, then the note, with
    the commands for each suggestion that can still be settled."""
    where = shlex.quote(str(path))
    lines = [shown["title"], *(_shown(said) for said in shown["says"])]
    found = shown["note"]
    if shown["canAsk"]:
        lines.append(f"  Have one written now: factory note {where} --write")
    if found is None:
        return lines
    lines += ["", _shown(found["written"]), *(_shown(said) for said in found["lines"])]
    for group in found["groups"]:
        lines += ["", group["title"]]
        for one in group["suggestions"]:
            lines += [f"{one['n']}. {_shown(one['keeps'])}", f"   {_shown(one['do'])}",
                      f"   {_shown(one['line'])}"]
            if one["asItem"] is not None and one["settled"] is None:
                lines += [f"   {_shown(one['asItem'])}",
                          f"     {_shown(one['description'])}"]
            if one["settled"] is not None:
                lines.append(f"   {_shown(one['settled'])}")
            for can, flag, said in (("canAdd", "--add", "Add to backlog"),
                                    ("canDismiss", "--dismiss", "Not worth it")):
                if one[can]:
                    lines.append(f"   {said}: factory note {where} {flag} {one['n']} "
                                 f"--note {found['at']}")
    return lines


def _note(args, path: Path) -> int:
    """`factory note`: print it, or settle one suggestion of it."""
    import factory
    import factory_note
    import factory_store
    number = args.add if args.add is not None else args.dismiss
    acts = args.write or number is not None
    if acts and args.json:
        raise core.BacklogError("--json goes only with looking, not with --write, --add or "
                                "--dismiss")
    if (number is not None) != (args.note is not None):
        raise core.BacklogError("--add and --dismiss need --note, and nothing else takes it: "
                                "factory note <path> prints the commands")
    now, cfg = factory_store.now_utc(), factory_store.load_config(path)
    state = factory_store.load_state(path)
    if acts:
        with core.write_lock(path):             # taken once: the functions take none
            if args.write:
                result = factory_note.ask(path, cfg, state, now)
            else:
                key = factory_note.numbered(path, number, args.note)
                act = factory_note.add if args.add is not None else factory_note.dismiss
                result = act(path, cfg, key, args.note, now)
        _settled(path, result, now)
        print(_shown(result["summary"]))
        return 0
    runs = not factory.not_running(cfg, factory_store.stopped(path), state, None)
    shown = factory_note.shown(path, cfg, core.load(path), state, now, runs)
    print(json.dumps(shown, indent=2) if args.json else "\n".join(_note_lines(shown, path)))
    return 0


def _settled(path: Path, result: dict, now) -> None:
    """After the write lock: commit the action's line, then write its
    events (by the command line). The log is not worth failing a saved row
    for: a failure to write it is one line on stderr."""
    import factory
    import factory_events
    if result["line"] is not None:
        factory._commit(path.resolve(), [result["line"]])
    try:
        for kind, fields in result.get("events") or []:
            factory_events.append(path, kind, now=now, by="cli", **fields)
    except OSError as e:
        print(f"factory: the event log could not be written "
              f"({e.strerror or type(e).__name__})", file=sys.stderr)


def _not_now_times(record: dict) -> str:
    """The end of a `not now:` line: when the reason began, and, when no
    prepare has given it lately (status() works that out as `unchecked`:
    the factory switched off, say, or every tick refused before choosing),
    when it was last checked."""
    since, seen = record.get("since"), record.get("seen")
    if not isinstance(since, str):
        return ""
    seen = seen if isinstance(seen, str) else since
    if record.get("unchecked") is True:
        return f" (since {_shown(since)}; not checked since {_shown(seen)})"
    return f" (since {_shown(since)})"


DECIDE_FORMS = ("factory decide <path> <id> <Qn> --option KEY | --text TEXT; "
                "factory decide <path> <id> --assumption N --text TEXT; "
                "factory decide <path> <id> --continue")


PR_FORMS = "give one of: factory pr <path> <id> --open; factory pr <path> <id> --send-back NOTE"


def _decide_form(args) -> str:
    """The form `factory decide`'s arguments take: answer (Qn with exactly
    one of --option and --text), dispute (--assumption N with --text) or
    confirm (--continue alone). --note and --no-precedent go with the first
    two. Any other combination raises BacklogError naming the three."""
    extras = args.note is not None or args.no_precedent
    if args.cont:
        form, ok = "confirm", (args.decision is None and args.option is None
                               and args.text is None and args.assumption is None
                               and not extras)
    elif args.assumption is not None:
        form, ok = "dispute", (args.decision is None and args.option is None
                               and args.text is not None)
    else:
        form, ok = "answer", (args.decision is not None
                              and (args.option is None) != (args.text is None))
    if not ok:
        raise core.BacklogError("give one of: " + DECIDE_FORMS)
    return form


def _awaits_continue(item: dict) -> bool:
    """An open item at decide whose questions were screened, with no review
    card and no open question: it waits only for the operator's Continue. A
    drawing that waits is not one of them: it is approved, not continued. Nor
    is a closed item, which the next tick takes out."""
    import factory_decisions
    import factory_wireframe
    obj = item["factory"]
    questions = obj.get("questions") if isinstance(obj.get("questions"), dict) else {}
    return (item.get("status") not in factory_decisions.CLOSED
            and obj.get("stage") == "decide" and bool(questions.get("screenedAt"))
            and not obj.get("review") and not factory_decisions.open_ones(obj)
            and not factory_wireframe.drawing_waits(obj))


def _decision_items(data: dict) -> list:
    """The items `factory decisions` shows: those at decide with a decision
    or an assumption, or waiting for Continue, oldest stageSince first; then
    those at build with a decision or an assumption."""
    shown = {"decide": [], "build": []}
    for item in data["items"]:
        obj = item.get("factory")
        if not (isinstance(obj, dict) and obj.get("stage") in shown):
            continue
        if obj.get("decisions") or obj.get("assumptions") or _awaits_continue(item):
            shown[obj["stage"]].append(item)
    return [item for stage in ("decide", "build")
            for item in sorted(shown[stage], key=lambda i: i["factory"].get("stageSince") or "")]


SHOWN_MAX = 1000                   # a text from the backlog or a file, as printed


def _shown(value, most=SHOWN_MAX) -> str:
    """A text read from the backlog or the precedents file, as printed: one
    line with no control, format or separator character (store.one_line),
    so nothing in it can move the terminal's cursor or forge a line. The
    name of an item is not checked for those on write, and both files can
    arrive with a pull. Anything but text is shown as text first. At most
    `most` characters; None, for what --full prints whole, is no cut: the
    line is still one plain line."""
    import factory_store
    return factory_store.one_line(value if isinstance(value, str) else str(value), most)


# What stands in front of each kind of line factory_asks.decision_lines gives,
# under an item's first line. A `question` and a `says` line are made in
# _card_lines: they carry the name `factory decide` takes.
DECISION_INDENT = {"head": "  ", "context": "  ", "option": "      ", "leads": "         ",
                   "waits": "      ", "count": "    ", "detail": "      Detail: "}


def _decision_card(item: dict, cfg: dict, now, stopped: bool):
    """The item's decision card as factory.status builds a board entry's
    `questionsAsk`, with two differences. Each deadline is said as the row
    stores it: the command line knows no zone of the operator's. And the
    door check runs (item_door_record), which the status, asked on every
    refresh of the tab, leaves to the next tick: an item at decide that has
    a door today takes no default, so no sentence promises one."""
    import factory_asks
    import factory_decisions as fd
    obj, waits = item["factory"], {}
    door = fd.item_door_record(item, cfg) if obj.get("stage") == "decide" else None
    for d in fd.open_ones(obj):
        when = d.get("deadline") if isinstance(d.get("deadline"), str) else ""
        waits[d.get("id")] = fd.waits_text(item, d, cfg, now, when, stopped)
        if door is not None and d.get("reversible") is True:
            waits[d.get("id")] = {"text": factory_asks.waits("door", door=door), "clock": False}
    return factory_asks.decision_card(item, waits)


def _suggested_line(d: dict) -> str:
    """The earlier answer an open decision was matched with, in the words of
    the tab's card (dxCards; SuggestedLineTabTest ties them)."""
    s = d["suggested"]
    label = next((o.get("label") for o in d.get("options") or []
                  if isinstance(o, dict) and o.get("key") == s.get("option")), s.get("option"))
    return f"An earlier answer of yours ({s.get('precedent')}) would choose: {label}."


def _source_line(assumption: dict) -> str:
    """Where an assumption comes from, in the words of the tab's card."""
    import factory_decisions as fd
    if not isinstance(assumption.get("source"), dict):
        return "No source: the factory assumed it."
    return f"Source: {fd.source_words(assumption['source'])}."


def _card_lines(obj: dict, card, full: bool) -> list:
    """The item's decision card as `factory decisions` prints it: the lines
    of factory_asks.decision_lines, which the tab's dxAskLines equals. A
    question is shown with its id and an assumption with its number, counted
    from 1 in the stored list: `factory decide` takes those. Two facts of
    the row that the card does not hold stand beside them: the earlier
    answer a decision was matched with and, with `full`, where an assumption
    comes from. Every text through _shown, with `full` whole."""
    import factory_asks
    if card is None:
        return []
    most = None if full else SHOWN_MAX
    row = {d["id"]: d for d in obj.get("decisions") or [] if isinstance(d, dict)}
    asked = iter([row[d["id"]] for d in card["open"]])
    assumed = iter(card["user"] + (card["engineering"] if full else []))
    lines, current = [], {}
    for kind, text in factory_asks.decision_lines(card, full):
        if kind == "question":
            current = next(asked)
            lines.append(f"  {_shown(current['id'])}  {_shown(text, most)}")
        elif kind == "says":
            index = next(assumed)["index"]
            lines.append(f"    {index + 1}. " + _shown(text[2:], most))     # after its "- "
            if full:
                lines.append("      " + _shown(_source_line(obj["assumptions"][index]), most))
        else:
            lines.append(DECISION_INDENT[kind] + _shown(text, most)
                         + (":" if kind == "head" else ""))
        if kind == "waits" and isinstance(current.get("suggested"), dict):
            lines.append("      " + _shown(_suggested_line(current), most))
    return lines


def _decision_lines(item: dict, cfg: dict, now=None, stopped: bool = False,
                    full: bool = False, path=None) -> list:
    """One item for `factory decisions`: its first line, its decision card
    (_card_lines), its settled decisions, the command that prints the rest
    (`path` as it was typed; None, or `full`, prints none) and the Continue
    hint. `now` is the clock (store.now_utc by default); `stopped` says the
    factory is switched off or stopped. Every text from the backlog is
    printed through _shown, whole with `full`."""
    import factory_decisions as fd
    import factory_store
    obj, most = item["factory"], None if full else SHOWN_MAX
    now = now or factory_store.now_utc()
    lines = [f"{_shown(item['id'])}  {_shown(obj['stage'])}  {_shown(item['name'])}"]
    card = _decision_card(item, cfg, now, stopped)
    lines += _card_lines(obj, card, full)
    for d in obj.get("decisions") or []:
        if isinstance(d, dict) and "answer" in d:
            lines.append(f"  {_shown(d['id'])}  {_shown(d['question'], most)}  ->  "
                         f"{_shown(fd.answer_text(d), most)} ({_shown(fd.who(d['answer']))})")
    if path is not None and not full and card is not None and (
            card["user"] or card["engineering"] or any(d["detail"] for d in card["open"])):
        lines.append(f"  Full detail: factory decisions {shlex.quote(str(path))} "
                     f"{_id_typed(item)} --full")
    if _awaits_continue(item):
        lines.append(f'  nothing to ask: run "factory decide <path> {_id_typed(item)} '
                     '--continue"')
    return lines


# What stands in front of each kind of line factory_asks.drawing_lines gives.
DRAWING_INDENT = {"head": "  ", "says": "  ", "screen": "  ", "reach": "     ", "area": "      ",
                  "row": "        ", "sub": "  ", "item": "    - ", "detail": "  File: ",
                  "mock": "  ", "approve": "  ", "note": "  "}


def _id_typed(item: dict) -> str:
    """An item's id in a command the operator can paste: one plain line,
    quoted for the shell. A row can arrive with a pull."""
    return shlex.quote(_shown(item["id"]))


def _row_shown(text: str) -> str:
    """One row of a drawing's parts, each through _shown. The runs of spaces
    between the parts and before NEW are the drawing's own (a label was made
    one line in the card, so it holds none) and stay as they are."""
    return "".join(piece if n % 2 else _shown(piece)
                   for n, piece in enumerate(re.split("( {2,})", text)))


def _drawing_lines(item: dict, card: dict, path) -> list:
    """One drawing for `factory drawing <id>`: the item, the drawing, and
    while it waits the commands that answer it and, when one can be asked
    for, the one that asks for a mock page (`path` as it was typed). While a
    mock page is awaited, the command that takes the drawing back without it
    (in the note already when nobody makes the page: drawings are switched
    off, or the factory is not running).
    Each names the drawing it was printed for (--since), so one pasted after
    the item was drawn again is refused. Every text of the backlog through
    _shown."""
    import factory_asks
    lines = [f"{_shown(item['id'])}  {_shown(item.get('name') or '(no name)')}"]
    lines += [DRAWING_INDENT[kind] + (_row_shown if kind == "row" else _shown)(text)
              for kind, text in factory_asks.drawing_lines(card)]
    typed = f"{shlex.quote(str(path))} {_id_typed(item)}"
    if card["state"] == "mock" and "<path>" in card["note"]:
        lines[-1] = lines[-1].replace("<path>", shlex.quote(str(path)))     # the note is last
    elif card["state"] == "mock":
        lines.append(f"  Back without one: factory set-stage {typed} decide")
    if card["approve"]:
        command = f"factory drawing {typed}"
        since = "--since " + shlex.quote(_shown(item["factory"].get("stageSince")))
        lines += [f"  Approve: {command} --approve {since}",
                  f'  Ask for changes: {command} --change "..." {since}']
        if card["mockAsk"]:
            lines.append(f"  Ask for a mock page: {command} --mock {since}")
    return lines


def _precedent_line(p: dict) -> str:
    line = (f"{_shown(p['id'])}  {_shown(p['at'])[:10]}  {_shown(p['item'])}  "
            f"{_shown(p['question'])}  ->  {_shown(p['answer'])}")
    return line + (f"  (retired {_shown(p['retiredAt'])[:10]})" if p.get("retiredAt") else "")


def _no_duplicate_keys(pairs) -> dict:
    """json.loads' object_pairs_hook for `factory config --set`: a key given
    twice in one object raises BacklogError naming it. json.loads would keep
    the last one, so a second "questions" beside the printed one would print
    ok and change nothing."""
    out = {}
    for key, value in pairs:
        if key in out:
            raise core.BacklogError(f'the config file has the key "{key}" twice; keep one')
        out[key] = value
    return out


# What starts a program for the factory or installs its job: refused on a
# computer that cannot run it (factory_store.need_runs_here).
NOT_ON_WINDOWS = ("tick", "launchd", "doctor", "telegram", "clear-door")


def _factory(args, path: Path) -> int:
    """The `factory` command group. Raises BacklogError for main() to report."""
    import factory
    import factory_events
    import factory_store
    action = args.action
    if action in NOT_ON_WINDOWS or (action == "pr" and args.open):
        factory_store.need_runs_here()

    if action == "tick":
        # SIGTERM (launchd unloading the job, say) ends the run and records it
        # as interrupted instead of leaving it to the next tick's recovery.
        previous = factory.install_sigterm()
        try:
            result = factory.tick(path)
        except factory.Terminated:
            print("factory: ended by SIGTERM", file=sys.stderr)
            return 143
        except OSError as e:                # unattended: one line for launchd's log
            print(f"error: {e}", file=sys.stderr)
            return 1
        finally:
            if previous is not None:
                signal.signal(signal.SIGTERM, previous)
        if result["outcome"] == "ran":      # quiet otherwise: launchd logs every line
            print(json.dumps(result))
        return 0

    if action == "status":
        status = factory.status(path)
        print(json.dumps(status, indent=2) if args.json
              else "\n".join(_factory_lines(status, path)))
        return 0

    if action == "stop":
        result = factory.stop(path, by="cli")
        print("stopped" + (" (the current run was ended)" if result["killed"] else ""))
        return 0

    if action == "resume":
        result = factory.resume(path, by="cli")
        if result["everywhere"]:
            print("resumed (the stop applied to every factory on this computer)")
        else:
            print("resumed" if result["cleared"] else "was not stopped")
        if result["holdCleared"]:
            hold = result["hold"]
            print(f"the hold is cleared ({hold.get('kind')}): {hold.get('detail')}")
        elif result["busy"]:
            print("a tick is running, so a hold could not be checked; run resume again")
        if result["overdue"] > 0:
            print(f"{result['overdue']} overdue decision(s) will take their recommended "
                  "answer on the next tick")
        return 0

    if action == "go-on":
        import factory_deploy
        passed = factory_deploy.go_on(path, by="cli")
        when = ("once it has finished what it is doing now" if passed["later"]
                else "from its next tick")
        print(f"{_shown(passed['workflow'] or 'the deploy')} is passed over: the factory merges "
              f"again {when}")
        return 0

    if action in ("enable", "disable"):
        cfg = factory_store.load_config(path)
        cfg["enabled"] = action == "enable"
        factory_store.save_config(path, cfg)
        factory_events.append(path, "config-changed", by="cli", enabled=cfg["enabled"])
        print("the factory is switched " + ("on" if cfg["enabled"] else "off"))
        if not factory_store.runs_here():
            print(factory_words_not_here())
        return 0

    if action == "config":
        if args.set_file is None:
            print(json.dumps(factory_store.load_config(path), indent=2))
            return 0
        try:
            cfg = json.loads(Path(args.set_file).read_text(encoding="utf-8"),
                             object_pairs_hook=_no_duplicate_keys)
        except OSError as e:
            raise core.BacklogError(f"could not read the config file: {e}")
        except json.JSONDecodeError as e:
            raise core.BacklogError(f"the config file is not valid JSON: {e}")
        factory_store.save_config(path, cfg)
        factory_events.append(path, "config-changed", by="cli")
        print("ok")
        return 0

    if action == "set-stage":
        item = factory.set_stage(path, args.id, args.stage)
        print(f"{args.id}: {item['factory']['stage']}")
        import factory_steps
        if factory_steps.held(item):
            from factory_asks import held_line
            print(held_line(args.id, len(factory_steps.before(item)))
                  + f" See: backlog.py steps {shlex.quote(str(path))} {args.id}")
        return 0

    if action == "leave":
        print(_shown(factory.leave(path, args.id)["line"]))
        return 0

    if action == "select":           # --report only in this release: reads, writes nothing
        import factory_intake
        cfg = factory_store.load_config(path)
        data = core.load(path)
        now = factory_store.now_utc()
        today, day = now.astimezone().date(), factory_store.iso(now)[:10]
        items = factory_intake.take(data, cfg, today, day)
        for item in items:
            print(f"{item['id']}  {item['priority']}  {item['name']}")
        if not items:
            print("nothing to select: " + factory_intake.empty_reason(
                data, cfg, today, day, state=factory_store.load_state(path)))
        return 0

    if action == "review":
        import factory_intake
        act = "accept" if args.accept else "remove" if args.remove else "send-back"
        if act != "accept" and (args.route is not None or args.no_groom):
            raise core.BacklogError("--route and --no-groom go only with --accept")
        with core.write_lock(path):             # taken once: review takes none itself
            result = factory_intake.review(path, args.id, act, factory_store.now_utc(), "cli",
                                           route=args.route, groom=not args.no_groom,
                                           note=args.send_back, since=args.since)
        factory._commit(path.resolve(), [result["line"]])
        print(_shown(f"{args.id}: {result['summary']}"))
        if act == "accept" and result.get("left"):     # a remove says it in its summary
            print(_shown(result["left"]))
        return 0

    if action == "decisions":                # reads, writes nothing
        cfg = factory_store.load_config(path)
        data = core.load(path)
        items = _decision_items(data)
        if args.id is not None:
            core.get_item(data, args.id)        # an unknown id is an error, not "nothing waits"
            items = [item for item in items if item["id"] == args.id]
        if args.json:
            print(json.dumps([{"id": item["id"], "name": item["name"],
                               "stage": item["factory"]["stage"],
                               "stageSince": item["factory"].get("stageSince"),
                               "decisions": item["factory"].get("decisions") or [],
                               "assumptions": item["factory"].get("assumptions") or [],
                               "confirmedAt": item["factory"].get("confirmedAt")}
                              for item in items], indent=2))
            return 0
        stopped = not cfg["enabled"] or factory_store.stopped(path) is not None
        now = factory_store.now_utc()
        # The path as it was typed: a command the operator can type again.
        lines = [line for item in items
                 for line in _decision_lines(item, cfg, now, stopped, args.full, path)]
        print("\n".join(lines) if lines else "no decisions are waiting")
        return 0

    if action == "decide":
        import factory_decisions
        import factory_intake
        form = _decide_form(args)
        now, precedent = factory_store.now_utc(), not args.no_precedent
        try:
            with core.write_lock(path):         # taken once: the functions take none
                if form == "answer":
                    result = factory_decisions.answer(
                        path, args.id, args.decision, now, "cli", option=args.option,
                        text=args.text, note=args.note, precedent=precedent, since=args.since)
                elif form == "dispute":         # numbered from 1, as `factory decisions` shows
                    result = factory_decisions.dispute(
                        path, args.id, args.assumption - 1, args.text, now, "cli",
                        note=args.note, precedent=precedent, since=args.since)
                else:
                    result = factory_decisions.confirm(path, args.id, now, "cli",
                                                       since=args.since)
        except factory_intake.PartlyDone as e:
            factory._commit(path.resolve(), [e.line])   # the row was saved: commit it
            raise
        factory._commit(path.resolve(), [result["line"]])
        print(f"{args.id}: {result['summary']}")
        return 0

    if action == "drawing":
        import factory_stages
        import factory_wireframe
        acts = args.approve or args.mock or args.change is not None
        if acts and args.id is None:
            flag = "--approve" if args.approve else "--mock" if args.mock else "--change"
            raise core.BacklogError(f"name the item: factory drawing <path> <id> {flag}")
        if acts and args.json:
            raise core.BacklogError("--json goes only with looking, not with --approve, "
                                    "--change or --mock")
        if args.since is not None and not acts:
            raise core.BacklogError("--since goes only with --approve, --change or --mock")
        if acts:
            now = factory_store.now_utc()
            with core.write_lock(path):         # taken once: the functions take none
                if args.approve:
                    result = factory_wireframe.approve(path, args.id, now, "cli",
                                                       since=args.since)
                elif args.mock:
                    result = factory_wireframe.ask_mock(path, args.id, now, "cli",
                                                        since=args.since)
                else:
                    result = factory_wireframe.ask_change(path, args.id, args.change, now, "cli",
                                                          since=args.since)
            _settled(path, result, now)
            print(_shown(f"{args.id}: {result['summary']}"))
            return 0
        data = core.load(path)                  # reads, writes nothing, takes no lock
        rows = [core.get_item(data, args.id)] if args.id is not None else data["items"]
        root = factory_stages.project_root(path.resolve())
        cfg = factory_store.load_config(path)
        stopped, state = factory_store.stopped(path), factory_store.load_state(path)
        found = [(item, card)
                 for item, card in ((item, factory._drawing_ask(
                     item, root, cfg, path.resolve(),
                     factory.not_running(cfg, stopped, state, item.get("id")))) for item in rows)
                 if card is not None and isinstance(item.get("id"), str)
                 and (args.id is not None or card["state"] == "waits")]
        if args.json:
            print(json.dumps([{"id": item["id"], "name": item.get("name"),
                               "stage": item["factory"].get("stage"),
                               "stageSince": item["factory"].get("stageSince"), "drawing": card}
                              for item, card in found], indent=2))
        elif not found:
            print("no drawing waits for you" if args.id is None else
                  f"{_shown(args.id)} has no drawing")
        elif args.id is not None:
            print("\n".join(_drawing_lines(*found[0], path)))
        else:
            for item, card in found:
                print(f"{_shown(item['id'])}  {_shown(item.get('name') or '(no name)')}: "
                      f"{_shown(card['headline'])}")
                print(f"  See it: factory drawing {shlex.quote(str(path))} {_id_typed(item)}")
        return 0

    if action == "note":
        return _note(args, path)

    if action == "precedents":
        import factory_decisions
        import factory_precedents
        if args.retire is not None:
            with core.write_lock(path):
                result = factory_decisions.retire(path, args.retire, factory_store.now_utc(),
                                                  "cli")
            factory._commit(path.resolve(), [result["line"]])
            print(f"{args.retire}: retired")
            return 0
        listed = sorted(factory_precedents.load(path)["precedents"],
                        key=lambda p: int(p["id"][2:]), reverse=True)
        if args.json:
            print(json.dumps(listed, indent=2))
        else:
            print("\n".join(map(_precedent_line, listed)) if listed else "no precedents yet")
        return 0

    if action == "prs":                      # reads, writes nothing, takes no lock
        import factory_merge
        cfg = factory_store.load_config(path)
        try:
            data = core.load(path)
        except core.BacklogError:
            data = {"items": []}            # as status() reads it
        # Only the two parts of status() it prints, cut of paths the same way.
        prs = factory._no_paths(factory_merge.pulls(data, cfg))
        main = factory._no_paths(factory._main_status(path.resolve(), cfg,
                                                      factory_store.load_state(path)))
        if args.json:
            print(json.dumps({"prs": prs, "main": main}, indent=2))
            return 0
        # The path as it was typed: a command the operator can type again.
        more = None if args.full else f"factory prs {shlex.quote(str(path))} --full"
        lines = []
        for pull in prs:
            lines.append(_pull_line(pull, cfg))
            lines += _ask_lines(pull, more)
            if args.full:
                lines += _pull_detail(pull)
        print("\n".join((lines or ["no pull requests"]) + _main_line({"main": main,
                                                                      "config": cfg})))
        return 0

    if action == "pr":
        import factory_intake
        import factory_merge
        if args.open == (args.send_back is not None):
            raise core.BacklogError(PR_FORMS)
        now = factory_store.now_utc()
        if args.send_back is not None:
            with core.write_lock(path):         # taken once: send_back takes none itself
                result = factory_merge.send_back(path, args.id, args.send_back, now,
                                                 since=args.since)
            _settled(path, result, now)
            print(f"{args.id}: sent back to build")
            return 0
        cfg = factory_store.load_config(path)
        # Without --since, the stageSince seen now: a row that moves during
        # the push is then not written over.
        since = args.since if args.since is not None else _stage_since(path, args.id)
        facts = factory_merge.open_pr(path, args.id, cfg, since=since)  # the network: no lock
        with core.write_lock(path):             # taken once, for the record only
            result = factory_merge.record_pushed(path, args.id, facts, now, since)
        _settled(path, result, now)
        if result["moved"] is not None:         # recorded where the item is now
            raise factory_intake.Changed(_shown(result["moved"]))
        print(_shown(f"{args.id}: pull request #{facts['number']} opened: {facts['url']}"))
        try:                                    # the ask, as `factory prs` prints it
            opened = [p for p in factory._no_paths(factory_merge.pulls(core.load(path), cfg))
                      if p.get("id") == args.id]
        except (core.BacklogError, OSError) as e:   # the opening stands: one line, the same exit
            opened = []
            why = e.strerror or type(e).__name__ if isinstance(e, OSError) else str(e)
            print(_shown(f"{args.id}: its summary could not be shown ({why})"), file=sys.stderr)
        for pull in opened:
            for line in _ask_lines(pull, f"factory prs {shlex.quote(str(path))} --full"):
                print(line)
        return 0

    if action == "clear-door":
        import factory_intake
        cfg = factory_store.load_config(path)
        # Its git, before the lock, and only after the cheap refusals.
        facts = factory_intake.door_facts(path, args.id, cfg, since=args.since)
        now = factory_store.now_utc()
        with core.write_lock(path):             # taken once: clear_door runs no git
            result = factory_intake.clear_door(path, args.id, cfg, now, since=args.since,
                                               facts=facts)
        _settled(path, result, now)
        print(f"{args.id}: door cleared")
        return 0

    if action == "doctor":
        import factory_install
        checks = factory_install.doctor(path, probe=args.probe)
        for check in checks:
            mark = ("note" if check.get("note") else "ok  ") if check["ok"] else "FAIL"
            print(_shown(f"{mark} {check['name']}: {check['detail']}"))
        return 0 if all(check["ok"] for check in checks) else 1

    if action == "launchd":
        import plistlib
        import factory_install
        if args.op == "print":
            sys.stdout.write(plistlib.dumps(factory_install.job(path)).decode("utf-8"))
            return 0
        if args.op == "install":
            print(f"installed and loaded: {factory_install.install(path)}")
            return 0
        print("removed" if factory_install.uninstall(path) else "no job was installed")
        return 0

    if action == "telegram":
        return _telegram(args.op, path)

    print(f"unknown factory action: {action}", file=sys.stderr)
    return 2


def _telegram(op: str, path: Path) -> int:
    """`factory telegram <path> <op>`. Raises BacklogError for main() to
    report. `status`, `uninstall` and `poll` work for a backlog that is not
    there: the reader serves every registered project."""
    import factory_install
    if op == "poll":
        import factory
        import factory_telegram
        try:                            # the tick's limits for launchd's log
            factory._trim(factory_install.reader_log_path())
        except OSError as e:
            print(f"factory telegram: the log could not be trimmed "
                  f"({e.strerror or type(e).__name__})", file=sys.stderr)
        factory_telegram.poll()
        return 0
    if op == "install":
        print(f"installed and loaded: {factory_install.install_reader(backlog_path=path)}")
        return 0
    if op == "uninstall":
        print("removed" if factory_install.uninstall_reader() else "no reader job was installed")
        return 0
    import factory_telegram_setup
    if op == "setup":
        return 0 if factory_telegram_setup.setup(path) else 1
    if op == "test":
        checks = factory_telegram_setup.live_test(path)
        return 1 if any(check["ok"] is False for check in checks) else 0
    print("\n".join(factory_telegram_setup.status_lines(path)))
    return 0


def _editor_port() -> int:
    """`serve`'s default port: factory_store.EDITOR_PORT, the one the factory's
    verification sandbox always refuses."""
    import factory_store
    return factory_store.EDITOR_PORT


STEP_HELP = {"before": "something only you can do before it is built: no factory build starts first",
             "after": "something only you can do once it has shipped",
             "mine": "all of the item is yours to do: the factory leaves it alone"}


MANUAL_HELP = "you build this one yourself: the factory never picks it"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="backlog.py")
    p.add_argument("--version", action="version", version=f"new-product-backlog {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("init"); sp.add_argument("path")
    sp = sub.add_parser("add"); sp.add_argument("path"); _add_common_flags(sp, True)
    for flag, _ in STEP_FLAGS:
        sp.add_argument(f"--{flag}", action="append", help=STEP_HELP[flag])
    sp.add_argument("--manual", action="store_true", help=MANUAL_HELP)
    sp = sub.add_parser("steps", help="what only you can do, and can do now"); sp.add_argument("path")
    sp.add_argument("id", nargs="?", help="every step of this item, the closed ones too")
    sp.add_argument("--json", action="store_true", help="print them as JSON")
    sp = sub.add_parser("step", help="add a step only you can do, or tick one off")
    sp.add_argument("path"); sp.add_argument("id")
    act = sp.add_mutually_exclusive_group(required=True)
    for flag, _ in STEP_FLAGS:
        act.add_argument(f"--{flag}", metavar="TEXT", help=STEP_HELP[flag])
    act.add_argument("--done", type=int, metavar="N", help="step N is done")
    act.add_argument("--not-needed", type=int, metavar="N",
                     help="step N is not needed; for an item that is all yours: the factory can "
                          "do it")
    sp.add_argument("--why", help="why the factory cannot do it, with a new step")
    sp.add_argument("--note", help="what you found, when you tick one off: the build reads it")
    sp.add_argument("--json", action="store_true", help="print the item as JSON")
    sp = sub.add_parser("edit"); sp.add_argument("path"); sp.add_argument("id")
    _add_common_flags(sp, False); sp.add_argument("--clear-dnbb", action="store_true")
    flag = sp.add_mutually_exclusive_group()
    flag.add_argument("--manual", dest="manual", action="store_true", default=None,
                      help=MANUAL_HELP + "; one it is working on leaves it")
    flag.add_argument("--no-manual", dest="manual", action="store_false",
                      help="the factory may build it again")
    sp = sub.add_parser("discard"); sp.add_argument("path"); sp.add_argument("id")
    sp.add_argument("--notes"); sp.add_argument("--json", action="store_true", help="print the item as JSON")
    sp = sub.add_parser("rm"); sp.add_argument("path"); sp.add_argument("id"); sp.add_argument("--force", action="store_true")
    sp.add_argument("--json", action="store_true", help="print {\"removed\": id} as JSON")
    sp = sub.add_parser("get"); sp.add_argument("path"); sp.add_argument("id")
    sp = sub.add_parser("list"); sp.add_argument("path")
    sp.add_argument("--status", choices=core.STATUSES); sp.add_argument("--priority", choices=core.PRIORITIES)
    sp = sub.add_parser("find"); sp.add_argument("path")
    sp.add_argument("--name-contains", help="case-insensitive substring of name")
    sp.add_argument("--status", choices=core.STATUSES)
    sp.add_argument("--priority", choices=core.PRIORITIES)
    sp.add_argument("--artifact-url", help="case-insensitive substring of any artifact url")
    sp.add_argument("--depends-on", help="BL-NNN id the item depends on")
    sp = sub.add_parser("validate"); sp.add_argument("path")
    sp = sub.add_parser("next-id"); sp.add_argument("path")
    sub.add_parser("now")
    sp = sub.add_parser("serve"); sp.add_argument("path"); sp.add_argument("--port", type=int, default=_editor_port())
    sp.add_argument("--no-commit", action="store_true",
                    help="do not commit the editor's own files after edits")
    sp.add_argument("--commit-delay", type=float, default=15.0,
                    help="seconds of quiet after the last edit before committing (default 15)")
    sp = sub.add_parser("default-path"); sp.add_argument("--root")
    sp = sub.add_parser("prioritize-context"); sp.add_argument("path")
    sp = sub.add_parser("prioritize-propose"); sp.add_argument("path")
    sp.add_argument("--scores", required=True, help="JSON file of AI scores, one per open item")
    sp.add_argument("--critical-max", type=int, help="max %% of open items that may be critical")
    sp.add_argument("--high-max", type=int, help="max %% of open items that may be high")
    sp.add_argument("--low-min", type=int, help="min %% of open items that must be low")
    sp.add_argument("--weights", help="goalAlignment,urgency,leverage e.g. 5,3,2")
    sp = sub.add_parser("prioritize-learn"); sp.add_argument("path")
    sp.add_argument("--principle", required=True, help="a general rule distilled from events")
    sp.add_argument("--from", dest="from_events", help="comma-separated L-NNN event ids")
    sp = sub.add_parser("factory")
    fsub = sp.add_subparsers(dest="action", required=True)
    for name in ("tick", "stop", "resume", "go-on", "enable", "disable"):
        fsub.add_parser(name).add_argument("path")
    fp = fsub.add_parser("status"); fp.add_argument("path")
    fp.add_argument("--json", action="store_true", help="print the full status as JSON")
    fp = fsub.add_parser("config"); fp.add_argument("path")
    fp.add_argument("--set", dest="set_file", help="replace the settings from this JSON file")
    fp = fsub.add_parser("set-stage"); fp.add_argument("path"); fp.add_argument("id")
    fp.add_argument("stage", choices=core.FACTORY_STAGES)
    fp = fsub.add_parser("leave"); fp.add_argument("path"); fp.add_argument("id")
    fp = fsub.add_parser("select"); fp.add_argument("path")
    fp.add_argument("--report", action="store_true", required=True,
                    help="print what today's selection would take (required in this release)")
    fp = fsub.add_parser("review"); fp.add_argument("path"); fp.add_argument("id")
    act = fp.add_mutually_exclusive_group(required=True)
    act.add_argument("--accept", action="store_true",
                     help="apply the waiting groom changes and let the route take effect "
                          "(a split or merge proposal is carried out)")
    act.add_argument("--send-back", dest="send_back", metavar="NOTE",
                     help="groom the item again, with this note (at most 500 characters)")
    act.add_argument("--remove", action="store_true",
                     help="take the item out and mark it manual only")
    fp.add_argument("--route", choices=core.ROUTES, help="with --accept: the route to take")
    fp.add_argument("--no-groom", action="store_true",
                    help="with --accept: leave the item as it is, without the groom changes")
    fp.add_argument("--since", metavar="TIME",
                    help="the item's stageSince as you saw it (factory status --json); the "
                         "action is refused if the item has moved since. Without it the "
                         "review acts on the item as it is now")
    fp = fsub.add_parser(
        "decisions", help="list the questions that wait for you and what was assumed",
        description="List the questions that wait for you, with what each choice leads to and "
                    "what happens if you do not answer, and what the factory goes ahead on "
                    "unless you say otherwise.")
    fp.add_argument("path")
    fp.add_argument("id", nargs="?", help="only this item")
    fp.add_argument("--full", action="store_true",
                    help="also print the exact technical meaning of each question and "
                         "assumption, every engineering choice with its number, and where each "
                         "assumption comes from; long lines are printed whole")
    fp.add_argument("--json", action="store_true", help="print the items as JSON")
    fp = fsub.add_parser("decide"); fp.add_argument("path"); fp.add_argument("id")
    fp.add_argument("decision", nargs="?", metavar="Qn",
                    help="the decision to answer, with --option or --text")
    fp.add_argument("--option", metavar="KEY", help="answer with one of the decision's options")
    fp.add_argument("--text", help="a written answer (one line, at most 1,000 characters); "
                                   "with --assumption, what is right instead")
    fp.add_argument("--assumption", type=int, metavar="N",
                    help="dispute assumption N, as numbered by factory decisions --full")
    fp.add_argument("--continue", dest="cont", action="store_true",
                    help="go on to build: for an item with nothing to ask")
    fp.add_argument("--note", help="why (at most 500 characters), kept with the precedent")
    fp.add_argument("--no-precedent", action="store_true",
                    help="do not keep this answer as a precedent for similar questions")
    fp.add_argument("--since", metavar="TIME",
                    help="the item's stageSince as you saw it; the answer is refused if the "
                         "item has moved since. Without it the answer applies to the item "
                         "as it is now")
    fp = fsub.add_parser(
        "drawing", help="look at the drawing of a new screen, approve it, ask for changes or "
                        "for a mock page",
        description="Without an item, list the drawings that wait for you. With one, print its "
                    "drawing. Nothing is built from a drawing before you approve it.")
    fp.add_argument("path")
    fp.add_argument("id", nargs="?", help="the item")
    act = fp.add_mutually_exclusive_group()
    act.add_argument("--approve", action="store_true",
                     help="approve it: the build starts from this drawing")
    act.add_argument("--change", metavar="TEXT",
                     help="what to change (one line, at most 500 characters): it is drawn again")
    act.add_argument("--mock", action="store_true",
                     help="ask for a mock page: one page that shows how it could look, to open in "
                          "the Decisions tab. The drawing then comes back to you as it is")
    fp.add_argument("--since", metavar="TIME",
                    help="the item's stageSince as you saw it (--json prints it); the action is "
                         "refused if the item has moved since. Without it the action applies to "
                         "the drawing as it is now")
    fp.add_argument("--json", action="store_true", help="print the drawings as JSON")
    fp = fsub.add_parser(
        "note", help="read the weekly note on what keeps going wrong",
        description="Print the last weekly note: what keeps going wrong, and what could be "
                    "changed. Nothing changes because of it before you say so.")
    fp.add_argument("path")
    act = fp.add_mutually_exclusive_group()
    act.add_argument("--write", action="store_true",
                     help="have one written the next time the factory runs, without waiting for "
                          "Monday")
    act.add_argument("--add", type=int, metavar="N",
                     help="add suggestion N, as numbered in the note, to the backlog as a new item")
    act.add_argument("--dismiss", type=int, metavar="N",
                     help="say that suggestion N is not worth it: it comes back only when it "
                          "happens at least twice as often")
    fp.add_argument("--note", metavar="TIME",
                    help="the note you read, as the printed commands name it: with --add and "
                         "--dismiss, which are refused if another note has come since")
    fp.add_argument("--json", action="store_true", help="print the note as JSON")
    fp = fsub.add_parser("precedents"); fp.add_argument("path")
    fp.add_argument("--retire", metavar="D-NNN", help="retire this precedent")
    fp.add_argument("--json", action="store_true", help="print the precedents as JSON")
    fp = fsub.add_parser(
        "prs", help="list the pull requests",
        description="List the pull requests. Under each one: what changed, what to look at "
                    "before you merge, what is good to know, and what is left to do after "
                    "merging.")
    fp.add_argument("path")
    fp.add_argument("--full", action="store_true",
                    help="also print the results of the verification and the review, the "
                         "instruction files the build changed, the notes for you to add, what "
                         "was left out or unfinished, and why the factory does not merge it")
    fp.add_argument("--json", action="store_true",
                    help="print the pull requests and main's state as JSON")
    fp = fsub.add_parser("pr"); fp.add_argument("path"); fp.add_argument("id")
    fp.add_argument("--open", action="store_true",
                    help="push the reviewed commit and open its pull request. "
                         "Then says what to look at before you merge it.")
    fp.add_argument("--send-back", dest="send_back", metavar="NOTE",
                    help="send it back to build with this note (at most 1,000 characters)")
    fp.add_argument("--since", metavar="TIME",
                    help="the item's stageSince as you saw it (factory status --json); the "
                         "action is refused if the item has moved since. Without it the "
                         "action acts on the item as it is now")
    fp = fsub.add_parser("clear-door"); fp.add_argument("path"); fp.add_argument("id")
    fp.add_argument("--since", metavar="TIME",
                    help="the item's stageSince as you saw it; the door is not cleared if the "
                         "item has moved since. Without it the action acts on the item as it "
                         "is now")
    fp = fsub.add_parser("doctor"); fp.add_argument("path")
    fp.add_argument("--probe", action="store_true",
                    help="start one real headless run now to check the login")
    fp = fsub.add_parser("launchd"); fp.add_argument("path")
    fp.add_argument("op", choices=("install", "uninstall", "print"))
    fp = fsub.add_parser(
        "telegram", help="the computer's Telegram bot: set it up, try it, run its reader",
        description="One Telegram bot per computer, shared by every project's factory. "
                    "setup: read the bot's token (never shown) and confirm your account, "
                    "in your own terminal. test: try a message, a button press and an edit "
                    "on Telegram and record what it does. status: the bot, the secret, the "
                    "reader job and this project's settings. install / uninstall: the "
                    "reader's launchd job (one per computer). poll: the reader's loop, what "
                    "the job runs.")
    fp.add_argument("path")
    fp.add_argument("op", choices=("setup", "test", "status", "install", "uninstall", "poll"))
    return p


def main(argv: list[str]) -> int:
    compat.utf8_streams()
    args = build_parser().parse_args(argv)
    cmd = args.cmd

    try:
        if cmd == "now":
            print(core.now_iso()); return 0

        if cmd == "init":
            created = core.init(Path(args.path))
            print(f"{'created' if created else 'exists'}: {args.path}"); return 0

        if cmd == "serve":
            import server
            server.run_server(Path(args.path), args.port, commit=not args.no_commit,
                              commit_delay=args.commit_delay)
            return 0

        if cmd == "default-path":
            print(default_backlog_path(args.root)); return 0

        path = Path(args.path)

        if cmd == "factory":
            return _factory(args, path)

        if cmd == "next-id":
            print(core.next_id(core.load(path))); return 0

        if cmd == "steps":
            import factory_steps
            data = core.load(path)
            if args.id is None:
                listed = factory_steps.listed(data)
                print(json.dumps(listed, indent=2) if args.json
                      else "\n".join(_steps_lines(listed)))
            else:
                item = core.get_item(data, args.id)
                print(json.dumps(factory_steps.on_item(item), indent=2) if args.json
                      else "\n".join(_item_steps_lines(item)))
            return 0

        if cmd == "step":
            return _step(args, path)

        if cmd == "add":
            wanted = [(when, text) for flag, when in STEP_FLAGS
                      for text in getattr(args, flag) or []]
            steps = None
            if wanted:
                import factory_steps
                import factory_store
                steps = factory_steps.new(wanted, args.status or core.DEFAULT_STATUS,
                                          factory_store.now_utc())
            core.init(path)
            with core.write_lock(path):
                data = core.load(path)
                item = core.add_item(
                    data, name=args.name, description=args.description or "",
                    status=args.status or core.DEFAULT_STATUS,
                    priority=args.priority or core.DEFAULT_PRIORITY,
                    dependencies=_parse_depends(args.depends),
                    do_not_build_before=args.dnbb, notes=args.notes or "",
                    artifacts=_parse_artifacts(args.artifact), your_steps=steps,
                    manual_only=args.manual,
                )
                core.save(path, data)
            print(json.dumps(item, indent=2) if args.json else item["id"]); return 0

        if cmd == "edit":
            changes = {}
            if args.name is not None: changes["name"] = args.name
            if args.description is not None: changes["description"] = args.description
            if args.status is not None: changes["status"] = args.status
            if args.priority is not None: changes["priority"] = args.priority
            if args.depends is not None: changes["dependencies"] = _parse_depends(args.depends)
            if args.notes is not None: changes["notes"] = args.notes
            if args.artifact is not None: changes["artifacts"] = _parse_artifacts(args.artifact)
            if args.clear_dnbb: changes["do_not_build_before"] = None
            elif args.dnbb is not None: changes["do_not_build_before"] = args.dnbb
            if args.manual is not None: changes["manual_only"] = args.manual
            with core.write_lock(path):
                data = core.load(path)
                item = core.edit_item(data, args.id, **changes)
                out = None
                if core.is_manual(item) and item.get("factory"):
                    import factory_intake       # only for an item the factory has
                    out = factory_intake.hand_over(path, data, args.id)
                    item = core.get_item(data, args.id)
                core.save(path, data)
            print(json.dumps(item, indent=2) if args.json else f"edited {args.id}")
            if out is not None:         # on stderr with --json, whose output is the item alone
                print(_shown(factory_intake.handed_over(path, out)),
                      file=sys.stderr if args.json else sys.stdout)
            return 0

        if cmd == "discard":
            with core.write_lock(path):
                data = core.load(path)
                item = core.discard_item(data, args.id, notes=args.notes)
                core.save(path, data)
            print(json.dumps(item, indent=2) if args.json else f"discarded {args.id}"); return 0

        if cmd == "rm":
            with core.write_lock(path):
                data = core.load(path)
                row = core.get_item(data, args.id)
                core.remove_item(data, args.id, force=args.force)
                core.save(path, data)
            import factory_intake       # what a pull request leaves on GitHub, as leave says
            left = factory_intake.removed_left(path, row, None)
            if args.json:
                print(json.dumps({"removed": args.id, **({"left": left} if left else {})}))
            else:
                print(f"removed {args.id}" + (f". {_shown(left)}" if left else ""))
            return 0

        if cmd == "get":
            print(json.dumps(core.get_item(core.load(path), args.id), indent=2)); return 0

        if cmd == "list":
            items = core.list_items(core.load(path), status=args.status, priority=args.priority)
            print(json.dumps(items, indent=2)); return 0

        if cmd == "find":
            matches = core.find_items(
                core.load(path),
                name_contains=args.name_contains, status=args.status,
                priority=args.priority, artifact_url=args.artifact_url,
                depends_on=args.depends_on,
            )
            print(json.dumps(matches, indent=2)); return 0

        if cmd == "prioritize-context":
            import prioritize
            print(json.dumps(prioritize.context(path, core.load(path)), indent=2)); return 0

        if cmd == "prioritize-propose":
            import prioritize
            try:
                scores = json.loads(Path(args.scores).read_text(encoding="utf-8"))
            except OSError as e:
                raise core.BacklogError(f"could not read the scores file: {e}")
            except json.JSONDecodeError as e:
                raise core.BacklogError(f"the scores file is not valid JSON: {e}")
            settings = {}
            for key, value in (("criticalMaxPct", args.critical_max),
                               ("highMaxPct", args.high_max), ("lowMinPct", args.low_min)):
                if value is not None:
                    settings[key] = value
            if args.weights is not None:
                settings["weights"] = _parse_weights(args.weights)
            data = core.load(path)
            settings = prioritize.normalize_settings(settings)
            problems = prioritize.validate_scores(scores, data)
            if problems:
                for problem in problems:
                    print(problem, file=sys.stderr)
                return 1
            replaced = prioritize.load_proposal(path) is not None
            proposal = prioritize.build_proposal(
                data, scores, settings,
                decisions=prioritize.standing_decisions(path, data))
            prioritize.save_proposal(path, proposal)
            n, kept = len(proposal["changes"]), len(proposal["held"])
            print(f"ok: {n} proposed change{'' if n == 1 else 's'} across "
                  f"{proposal['openCount']} open items"
                  + (f", {kept} kept where the operator put {'it' if kept == 1 else 'them'}"
                     if kept else "")
                  + (" (replaced the pending proposal)" if replaced else ""))
            print(f"before: {_counts(proposal['before'])}")
            print(f"after:  {_counts(proposal['after'])}")
            lim = proposal["limits"]
            print(f"limits: critical at most {lim['criticalMax']}, high at most "
                  f"{lim['highMax']}, low at least {lim['lowMin']}")
            print(f"proposal: {prioritize.proposal_path(path)}")
            # The operator's own decisions: one line for each item held where
            # they put it, and one for each change that reopens a decision.
            for h in proposal["held"]:
                print(f"held: {h['id']} stays at {h['priority']} | {_decision(h['decision'])} "
                      f"| otherwise {h['wouldBe']}")
            for c in proposal["changes"]:
                if c["reverses"]:
                    print(f"reverses: {c['id']} {c['from']} -> {c['to']} | "
                          f"{_decision(c['reverses'])} | new: {_one_line(c['reconsider'])}")
            return 0

        if cmd == "prioritize-learn":
            import prioritize
            principle = prioritize.add_principle(path, args.principle,
                                                 _parse_depends(args.from_events) or [])
            print(principle["id"]); return 0

        if cmd == "validate":
            problems = core.validate(core.load(path))
            if not problems:
                print(f"ok: {args.path}"); return 0
            for p in problems:
                print(p, file=sys.stderr)
            return 1

    except core.BacklogError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    print(f"unknown command: {cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
