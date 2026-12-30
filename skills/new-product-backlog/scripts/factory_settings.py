# skills/new-product-backlog/scripts/factory_settings.py
"""The settings tab of the editor: what it shows and how it saves.

GROUPS holds every setting of a project's factory with its name, one or two
sentences of help, its control and its limits. The page draws what it is sent
and holds none of it. Two functions are called by the server:

    shown(path)            everything the tab needs, in one object
    apply(path, changes)   save what changed, or nothing

`factory_store.validate_config` stays the only judge of a value. The limits
here are for the page, which says beside a field what may be typed; a test
ties the two. A setting that a later release adds to
`factory_store.DEFAULT_CONFIG` and not here fails a test.

The words are for a person who knows the product and not the factory
(factory_prompts/voice.md): none of factory_asks.FACTORY_WORDS.

A setting is a dict: `path` (where it is in the file), `label`, `help`,
`control`, and what that control needs:

    number    min, max (None: no upper limit), whole, scale (how many of the
              file's units one shown unit is), unit, prefix
    switch    options: [value, words] or, for a topic's own switch,
              [value, words, what it means]
    choice    options: [value, words]
    text, time, zone
    lines     add, placeholder
    commands  limit: the number control of a command's time
    windows   empty: what no entry means
    pairs     options, limit, start, add: a number for each of a few names
    picks     from: the path whose names can be ticked, first: more to tick
    kinds, subjects
    levels    rows: [key, words], columns: controls with `key` and `label`

and, where they apply, `more` (rarely changed: folded), `sub` (which of a
topic's two runs it belongs to) and `wide`.
"""
from __future__ import annotations

import copy
import functools
import json
import re
import shlex
import zoneinfo
from pathlib import Path

import core
import factory_doors as doors
import factory_store as store
import factory_telegram as telegram

ON_OFF = [["off", "Off"], ["on", "On"]]
MODELS = [["haiku", "Haiku, the lightest"], ["sonnet", "Sonnet"], ["opus", "Opus"],
          ["fable", "Fable, the strongest"]]
NAME_SHOWN = 100            # characters of a bot's or a subject's name in a sentence


def _setting(path: str, label: str, text: str, control: str, **more) -> dict:
    return {"path": path.split("."), "label": label, "help": text, "control": control, **more}


def _limit(low, high, unit=None, prefix=None, whole=True, scale=1) -> dict:
    return {"min": low, "max": high, "unit": unit, "prefix": prefix, "whole": whole,
            "scale": scale}


def _number(path, label, text, low, high, unit=None, **more) -> dict:
    return _setting(path, label, text, "number", **_limit(low, high, unit), **more)


def _money(path, label, text, high=100, **more) -> dict:
    return _setting(path, label, text, "number",
                    **_limit(0.01, high, prefix="$", whole=False), **more)


def _minutes(path, label, text, low, high, **more) -> dict:
    """A time the file keeps in seconds and the tab shows in minutes."""
    return _setting(path, label, text, "number", **_limit(low, high, "minutes", scale=60), **more)


def _mode(stage: str, name: str, off: str, on: str, report: str | None = None,
          said: str = "Ask me first") -> dict:
    """A topic's own switch. Without `report` it is only off or on."""
    options = [["off", "Off", off]]
    if report is not None:
        options.append(["report", said, report])
    options.append(["on", "On" if report is None else "On its own", on])
    return {"path": ["stages", stage, "mode"], "label": name, "control": "switch",
            "options": options}


def _run(stage: str, sub: str | None = None) -> list:
    """The model and the limits every run has."""
    more = {"more": True, **({"sub": sub} if sub else {})}
    p = f"stages.{stage}."
    return [
        _setting(p + "model", "Model", "Which Claude model does this work. A stronger model uses "
                 "more of your plan.", "choice", options=MODELS, **more),
        _money(p + "maxBudgetUsd", "Most one run may cost",
               "The run is ended when it reaches this amount.", **more),
        _minutes(p + "timeoutSeconds", "Longest one run may take",
                 "The run is ended after this long, and it counts as a failed try.",
                 30, 14400, **more),
        _number(p + "maxTurns", "Most steps in one run",
                "A step is one action, such as reading a file. This stops a run that goes round "
                "in circles.", 1, 500, "steps", **more),
    ]


RUN_FOLD = "Model and limits for one run"
RARE_FOLD = "Rarely changed"

MASTER = {"path": ["enabled"], "label": "The factory", "control": "switch",
          "options": [[False, "Factory off", "Nothing starts by itself in this project."],
                      [True, "Factory on", "The factory works on this project's backlog."]]}

GROUPS = [
    {"name": "The path of an item", "path": True, "topics": [
        {"id": "prioritize", "name": "Rank the backlog",
         "sum": "Once a day, scores every open item against your outcome goals, once you have "
                "written some in the Auto-prioritize tab.",
         "mode": _mode(
             "prioritize", "Rank the backlog",
             off="Priorities change only when you change them.",
             report="Suggested priorities wait for you in the Auto-prioritize tab.",
             on="Priorities change by themselves, one level a day at most for an item. One you set "
                "yourself in this editor is left alone."),
         "settings": _run("prioritize"), "fold": RUN_FOLD},
        {"id": "select", "name": "Pick items to work on",
         "sum": "Once a day, takes the most important open items into the factory.",
         "mode": _mode(
             "select", "Pick items to work on", said="Only show me",
             off="Nothing new enters the factory.",
             report="Only records what it would have picked. No item changes.",
             on="The picked items enter the factory."),
         "settings": [
             _number("stages.select.perDay", "New items a day",
                     "The most it picks in one day. 0 pauses picking.", 0, 50, "items"),
             _number("stages.select.limit", "Items waiting for you, at most",
                     "Nothing new is picked while this many wait for you. While \u201cBuild it\u201d is "
                     "off, every unfinished item in the factory counts.", 1, 200, "items"),
             _number("stages.select.inFlight", "Items the factory works on at once",
                     "Counts items at every step it does by itself, not only building. Nothing new "
                     "is picked at this number. Not used while \u201cBuild it\u201d is off.", 1, 50, "items"),
             _setting("stages.select.exclude", "Never pick these",
                      "Items the factory never picks, by number. Marking an item as Manual only in "
                      "the Backlog tab does the same, and shows on the item. Delete one here to "
                      "let it be picked again.", "lines", add="Add an item", placeholder="BL-012")]},
        {"id": "groom", "name": "Check the item is ready",
         "sum": "Checks whether an item is still needed, the right size, and clear about what "
                "\u201cdone\u201d means.",
         "mode": _mode(
             "groom", "Check the item is ready",
             off="Items wait here and go no further.",
             report="Every suggested change to an item waits for you.",
             on="Adds the missing detail, and marks an item as shipped when it finds the work already "
                "done. Renaming, closing as not needed, splitting and combining wait for you, unless "
                "the factory settles its own questions. An item it added itself, and that nobody "
                "has touched since, it may drop without asking."),
         "settings": [
             _setting("stages.groom.yourSteps", "List the steps only I can do",
                      "For example, creating an account or a key. An item is not built until the "
                      "steps that must come first are done.", "switch", options=ON_OFF),
             _number("stages.groom.regroomAfterDays", "Check again after",
                     "An item picked a second time is checked again only if this much time has "
                     "passed and something about it has changed. One you sent back always is.", 0, 365, "days"),
             *_run("groom")], "fold": RUN_FOLD},
        {"id": "triage", "name": "Decide how to handle it",
         "sum": "Rates the risk and size of an item, and whether you need to answer something "
                "first.",
         "mode": _mode(
             "triage", "Decide how to handle it",
             off="Items wait here and go no further.",
             report="Its suggestion waits for you to confirm.",
             on="Acts on its own rating, unless the check before it left something for you."),
         "settings": _run("triage"), "fold": RUN_FOLD},
        {"id": "questions", "name": "Ask you questions",
         "sum": "Works out what only you can answer, and asks just that, in the Decisions tab.",
         "mode": _mode(
             "questions", "Ask you questions",
             off="Items with open choices wait. Nothing is asked.",
             report="You settle every question, and press Continue for each item.",
             on="Easy-to-undo questions take the recommended answer if you do not reply in time. "
                "Hard-to-undo ones wait for you, unless the factory settles its own questions, "
                "below."),
         "settings": [
             _setting("decisions.settledBy", "Who settles questions",
                      "\u201cThe factory\u201d takes its own recommended answer at once, also where "
                      "that is hard to undo later. It then also splits, combines, rewrites and "
                      "drops items without asking. Only for a step that is \u201cOn its own\u201d.",
                      "switch", options=[["operator", "I do"], ["factory", "The factory"]]),
             _number("decisions.deadlineHours", "Time you have to answer",
                     "After this, a question that is easy to undo takes its recommended answer. "
                     "Used only when this step is \u201cOn its own\u201d and you settle the questions.",
                     1, 720, "hours"),
             *_run("questions", "Finding the questions"),
             *_run("screen", "Choosing which ones to ask you")], "fold": RUN_FOLD},
        {"id": "wireframe", "name": "Draw new screens",
         "sum": "Draws a new screen for you to approve before anything is built.",
         "mode": _mode(
             "wireframe", "Draw new screens",
             off="New screens are built without a drawing.",
             on="An item that adds a new screen waits until you approve its drawing."),
         "settings": _run("wireframe"), "fold": RUN_FOLD},
        {"id": "build", "name": "Build it",
         "sum": "Writes the change in a private copy of the project, never in your own files.",
         "mode": _mode(
             "build", "Build it",
             off="Nothing is built. Ready items wait for you to build them.",
             report="Builds, tests and reviews, then you decide when to open the pull request.",
             on="Builds, tests and reviews, then opens the pull request."),
         "settings": [
             _setting(
                 "stages.build.byComplexity", "How each size of item is built",
                 "\u201cOne worker\u201d suits small changes. \u201cA team\u201d adds a plan and "
                 "separate reviewers, and costs more. Items flagged as hard to undo move up one "
                 "size.", "levels", wide=True,
                 rows=[["simple", "Small"], ["moderate", "Medium"], ["complex", "Large"]],
                 columns=[
                     {"key": "method", "label": "Built by", "control": "choice",
                      "options": [["direct", "One worker"], ["full", "A team"]]},
                     {"key": "model", "label": "Model", "control": "choice",
                      "options": [[value, words.split(",")[0]] for value, words in MODELS]},
                     {"key": "maxBudgetUsd", "label": "Most it may cost", "control": "number",
                      **_limit(0.01, 100, prefix="$", whole=False)},
                     {"key": "timeoutSeconds", "label": "Longest it may take",
                      "control": "number", **_limit(30, 14400, "min", scale=60)},
                     {"key": "maxTurns", "label": "Most steps", "control": "number",
                      **_limit(1, 500)}]),
             _number("stages.build.maxRework", "Times to try again after a failed test or review",
                     "After this the item stops and comes to you.", 0, 5, "times"),
             _setting("stages.build.instructions", "Project instruction files",
                      "What a build does when its change makes CLAUDE.md or AGENTS.md out of date. "
                      "If you changed the subject \u201cAgent settings\u201d, take these two names off "
                      "its lists too, or every such change comes to you.",
                      "switch", options=[["notes", "Leave me a note"],
                                         ["edit", "May update them"]]),
             _number("stages.build.maxInstructionLines", "Most instruction lines it may change",
                     "Added and removed lines together. Used only with \u201cMay update them\u201d.",
                     store.INSTRUCTION_LINES_MIN, store.INSTRUCTION_LINES_MAX, "lines"),
             _setting("stages.build.network", "Websites a build may reach",
                      "A build has no internet access except to these. Add registry.npmjs.org if "
                      "your project installs npm packages. On Windows a build can reach any "
                      "website.", "lines", add="Add a website",
                      placeholder="registry.npmjs.org"),
             _setting("stages.build.unsandboxed", "Build on Windows, with nothing sealed off",
                      "Windows has no sealed-off area for a build. With this on, a build there and "
                      "the commands that check it can read every file of your account, use its "
                      "logins and reach the internet. On a Mac this changes nothing: a build is "
                      "always sealed off there.", "switch",
                      options=[[False, "Do not build there"], [True, "Build there anyway"]]),
             _setting("stages.build.noticed.mode", "Add problems it notices to the backlog",
                      "When a build or a review comes across an unrelated bug or gap, it becomes a "
                      "new backlog item once the change it was found in is finished.", "switch",
                      options=ON_OFF),
             _number("stages.build.noticed.perItem", "New items from one item, at most",
                     "Bugs are kept before smaller gaps.", 1, store.NOTICED_PER_ITEM_MAX, "items"),
             _number("stages.build.noticed.openMax", "Open items it added, at most",
                     "At this number it adds no more until some are finished or discarded.",
                     1, store.NOTICED_OPEN_MAX, "items")]},
        {"id": "verify", "name": "Test it", "follows": "build",
         "sum": "Runs your own test commands on the finished change.",
         "settings": [
             _setting("stages.verify.commands", "Commands that must pass",
                      "Run in this order in a clean copy. Nothing is built until there is at least "
                      "one.", "commands", wide=True, limit=_limit(5, 7200, "min", scale=60)),
             _setting("stages.verify.sandbox", "Run them in a sealed-off area",
                      "Keeps new, unreviewed code away from your files, and tests away from the "
                      "internet. Covers the set-up commands too. Leave this on unless a test "
                      "cannot run inside it. Windows has no such area, whatever is set here.", "switch", options=ON_OFF),
             _setting("stages.verify.testPaths", "Where your tests are",
                      "File patterns. Where changes are merged by kind and size, one that changes "
                      "an existing test always comes to you.", "lines", add="Add a place", placeholder="tests/**", more=True),
             _setting("stages.verify.hide", "Files the commands must not read",
                      "Passwords and keys are already hidden. Add anything else that is private.",
                      "lines", add="Add a file or folder", placeholder="~/private", more=True),
             _minutes("stages.verify.timeoutSeconds", "Longest a full test round may take",
                      "All commands together, with the set-up commands and any second round.", 30, 14400, more=True)], "fold": RARE_FOLD},
        {"id": "review", "name": "Review it", "follows": "build",
         "sum": "A second, separate run reads the change and looks for problems.",
         "settings": [
             _setting("stages.review.model", "Model", "Which Claude model reviews the change.",
                      "choice", options=MODELS),
             _setting("stages.review.modelAfterOpus", "Model when Opus built it",
                      "A different model from the builder is more likely to catch its mistakes.",
                      "choice", options=MODELS),
             *_run("review")[1:]], "fold": "Limits for one run"},
        {"id": "merge", "name": "Merge it",
         "sum": "Puts a finished pull request into your main branch.",
         "mode": _mode(
             "merge", "Merge it",
             off="You merge every pull request.",
             report="You merge every pull request. The factory only notes in its own record "
                    "whether it would have merged it.",
             on="Merges by itself what the settings below allow. The rest comes to you."),
         "settings": [
             _setting("merge.upTo", "Merge by itself up to",
                      "The review rates each finished change by what happens if it is wrong. A "
                      "change to a file on your list of things that are hard to undo always counts "
                      "as high.", "choice", options=[
                          ["kinds", "Only the kinds and sizes below",
                           "Small changes of the kinds you tick. Everything else comes to you."],
                          ["low", "Low risk",
                           "Changes that are easy to undo and do little harm if they are wrong, "
                           "such as wording, tests and internal fixes."],
                          ["medium", "Medium risk",
                           "Also changes that people who use the product will notice, when undoing "
                           "one brings everything back as it was."],
                          ["high", "High risk",
                           "Also changes that cannot be fully undone, or that touch login, stored "
                           "data or money. For a project where nothing can go badly wrong, such as "
                           "a small game."]]),
             _number("merge.deployWaitMinutes", "Wait for a release to finish",
                     "After a merge, nothing more is merged until what it started on GitHub has "
                     "ended well. If that takes longer than this, you are told. Not used with "
                     "\u201cOnly the kinds and sizes below\u201d.", 5, 1440, "minutes"),
             _setting("merge.auto", "Kinds of change it may merge",
                      "Used only with \u201cOnly the kinds and sizes below\u201d. Each kind is a set "
                      "of file patterns, listed below.", "picks", **{"from": ["merge", "classes"],
                                             "first": [["tests", "New tests"]]}),
             _setting("merge.classes", "What counts as each kind",
                      "A change belongs to a kind when its files match these patterns. New test "
                      "files are recognised for you. Used only with \u201cOnly the kinds and sizes "
                      "below\u201d.", "kinds", wide=True),
             _number("merge.maxLines", "Largest change it may merge",
                     "Bigger changes come to you. Used only with \u201cOnly the kinds and sizes "
                     "below\u201d.",
                     1, 100000, "lines"),
             _number("merge.maxFiles", "Most files in one change",
                     "Changes that touch more files come to you. Used only with \u201cOnly the "
                     "kinds and sizes below\u201d.", 1, 1000, "files"),
             _number("merge.checksWaitMinutes", "Wait for GitHub checks",
                     "If they have not finished by then, the pull request comes to you.",
                     0, 1440, "minutes"),
             _setting("merge.method", "How commits are merged",
                      "Pick one that your GitHub repository allows.", "choice",
                      options=[["squash", "As one commit (squash)"],
                               ["merge", "With a merge commit"],
                               ["rebase", "Commit by commit (rebase)"]])]},
    ]},
    {"name": "Every week", "path": False, "topics": [
        {"id": "note", "name": "Weekly note",
         "sum": "On Mondays, tells you what keeps going wrong and what could be changed.",
         "mode": _mode(
             "note", "Weekly note", off="No weekly note.",
             on="A note appears in the Factory tab when something went wrong at least twice."),
         "settings": _run("note"), "fold": RUN_FOLD}]},
    {"name": "For the whole factory", "path": False, "topics": [
        {"id": "hours", "name": "Working hours and pace",
         "sum": "When the factory may work, and how often it looks for something to do.",
         "settings": [
             _setting("blackout", "Quiet times",
                      "No work starts and nothing is merged during these times. Work that could still "
                      "be running when they begin does not start either, so a long build needs a "
                      "long gap.", "windows",
                      wide=True, empty="None. The factory may work at any time."),
             _number("tickMinutes", "Look for work every",
                     "After changing this, one command has to be run again. The page shows it once "
                     "you save.", 1, 1440, "minutes"),
             _number("maxAttempts", "Tries before it gives up on an item",
                     "After this many failures at one step, the item stops and comes to you.",
                     1, 10, "tries")]},
        {"id": "spend", "name": "Use of your Claude plan",
         "sum": "Keeps enough of your plan free for your own work.",
         "settings": [
             _number("governor.reserve.weekly", "Pause at this much of the weekly limit",
                     "Counts everything on your account, not only the factory. At 80%, the last 20% "
                     "stays yours.", 1, 100, "%"),
             _number("governor.reserve.fiveHour", "Pause at this much of the five-hour limit",
                     "The same, for the shorter limit. Work goes on when the limit resets.",
                     1, 100, "%"),
             _setting("governor.share.mode", "Limit for this project",
                      "Stops one project from using up the week when several have a factory.",
                      "switch", options=[["off", "Off"], ["report", "Only tell me"],
                                         ["on", "Enforce it"]]),
             _number("governor.share.default", "This project's part of the week",
                     "For each model, unless you set one of its own below.", 0, 100, "%"),
             _setting("governor.share.models", "A different part for one model",
                      "For example, 10% for Opus.", "pairs",
                      options=[[value, words.split(",")[0]] for value, words in MODELS],
                      limit=_limit(0, 100, "%"), start=10, add="Add a model", more=True),
             _setting("governor.ratePerPoint", "Cost of 1% of a limit",
                      "The factory works this out from its own runs. Set it only if the figures in "
                      "the Budget panel look wrong.", "pairs",
                      options=[["seven_day", "Weekly limit"], ["five_hour", "Five-hour limit"]],
                      limit=_limit(0.01, None, prefix="$", whole=False), start=1,
                      add="Set a cost by hand", more=True),
             _number("governor.meterMaxAgeMinutes", "Read the usage again after",
                     "An older figure is refreshed before the next item starts.",
                     1, 1440, "minutes", more=True)], "fold": RARE_FOLD},
        {"id": "telegram", "name": "Telegram messages",
         "sum": "Questions, alerts and a daily summary on your phone.",
         "settings": [
             _setting("notify.telegram", "Send messages for this project",
                      "The bot itself is set up once for this computer.", "switch", options=ON_OFF),
             _setting("notify.detail", "How much they say",
                      "\u201cOnly item numbers\u201d keeps your project's content off Telegram, and "
                      "has no answer buttons.", "switch",
                      options=[["full", "Everything"], ["minimal", "Only item numbers"]]),
             _setting("notify.digest.at", "Daily summary at", "In the time zone below.", "time"),
             _setting("notify.digest.tz", "Time zone", "Used for the daily summary.", "zone"),
             _setting("notify.quiet", "Do not disturb",
                      "Nothing is sent during these times. Questions are sent afterwards. News about "
                      "stopped items and pull requests is in the next daily summary.",
                      "windows", wide=True, empty="None. Messages are sent at any time.")]},
        {"id": "care", "name": "Changes that need your eye",
         "sum": "A change that touches one of these comes to you, unless you let the factory merge "
                "high risk by itself.",
         "settings": [
             _setting("oneWayDoors", "Subjects to watch for",
                      "An item is flagged when its text uses one of the words, or its change "
                      "touches one of the files.", "subjects", wide=True),
             _setting("protected", "Files a build may never change",
                      "A build that touches one fails. Agent settings and CI files are always "
                      "protected.", "lines", add="Add a file or pattern",
                      placeholder="config/**")]},
        {"id": "repo", "name": "Repository",
         "sum": "Where the code comes from and what a fresh copy needs.",
         "settings": [
             _setting("git.branch", "Main branch",
                      "Builds start from this branch and pull requests go into it.", "text"),
             _setting("git.remote", "Remote", "The name git uses for your GitHub repository. Almost "
                      "always origin.", "text"),
             _setting("git.sync", "Update my local copy after a merge",
                      "Your unsaved changes are never touched. If they are in the way, nothing is "
                      "updated.", "choice",
                      options=[["merge", "Yes, also when I have my own commits"],
                               ["ff", "Only when I have no commits of my own"],
                               ["off", "No, I will do it"]]),
             _setting("workspace.setup", "Set-up commands",
                      "Run in each fresh copy, before a build and again before the tests, such as "
                      "npm ci. These may use the internet.", "commands", wide=True, limit=_limit(5, 7200, "min", scale=60)),
             _setting("workspace.read", "Extra folders the commands may read",
                      "Your home folder is closed to test commands. Open a folder here only if a "
                      "tool they need is kept there.", "lines", add="Add a folder",
                      placeholder="~/tools", more=True)], "fold": RARE_FOLD},
        {"id": "house", "name": "Login check and history",
         "sum": "Upkeep that rarely needs a change.",
         "settings": [
             _setting("probe.enabled", "Check the Claude login every day",
                      "One very small run that also reads how much of your plan is used.", "switch",
                      options=[[False, "Off"], [True, "On"]]),
             _setting("probe.model", "Model for the check", "The lightest one is enough.", "choice",
                      options=MODELS, more=True),
             _money("probe.maxBudgetUsd", "Most the check may cost",
                    "It normally costs a cent or less.", high=None, more=True),
             _minutes("probe.timeoutSeconds", "Longest the check may take",
                      "A check that takes longer counts as failed.", 10, 3600, more=True),
             _number("log.compressAfterMonths", "Compress history after",
                     "Saves disk space. Nothing is lost.", 1, 120, "months"),
             _number("log.deleteAfterMonths", "Delete history after",
                     "Must be longer than the time above. Daily totals are kept.",
                     2, 240, "months")], "fold": RARE_FOLD},
    ]},
]

# The button that fills in a project the factory runs alone: the words, and
# what it puts into the form. It saves nothing, and it leaves the factory's own
# switch as it is: starting it is a choice of its own.
HANDS_FREE = {
    "label": "Make this project hands-free",
    "help": "For a project where nothing can go badly wrong. The factory then answers its own "
            "questions and merges every change that passes its tests and its review.",
    "said": "Filled in below. Nothing counts until you press Save changes.",
    "done": "Hands-free: the factory answers its own questions and merges by itself.",
    "changes": [*({"path": topic["mode"]["path"], "to": "on"} for topic in GROUPS[0]["topics"]
                  if "mode" in topic and topic["id"] != "wireframe"),
                {"path": ["stages", "wireframe", "mode"], "to": "off"},
                {"path": ["merge", "upTo"], "to": "high"},
                {"path": ["decisions", "settledBy"], "to": "factory"}],
}

# What the built-in list of factory_doors watches for, by its names in the file.
SUBJECTS = {
    "schema": "Database structure", "data-deletion": "Deleting data",
    "credentials": "Passwords and login", "money": "Money",
    "public-interface": "What other programs rely on", "deploy": "Releases and deployment",
    "dependencies": "Outside packages", "agent-settings": "Agent settings",
}

# In place of the validator's sentence about a whole setting (or the block it
# is in), where that sentence is about the shape of the file.
PLAIN = {
    "log": "History must be deleted later than it is compressed.",
    "governor.reserve": "Must be a whole number from 1 to 100.",
    "stages.select.exclude": "Each line is an item's number, such as BL-012, and none twice.",
    "stages.build.network": f"At most {store.NETWORK_MAX} websites, each a plain address such as "
                            "registry.npmjs.org.",
    "merge.classes": f"At most {store.MERGE_CLASSES_MAX} kinds. A name is lower-case letters, "
                     "digits and hyphens, at most 40, and not \u201ctests\u201d.",
    "merge.auto": "A kind that is ticked here is not in the list below.",
    "oneWayDoors": f"At most {store.DOORS_MAX} subjects of your own.",
}
# The parts of an entry in a list, as the tab names them.
PARTS = {"run": "command", "timeoutSeconds": "time", "start": "from", "end": "to",
         "tz": "time zone", "paths": "file patterns"}


class Moved(core.BacklogError):
    """A setting is no longer what it was when the page was drawn. `keys`
    names each. Nothing was written."""

    def __init__(self, keys: list):
        self.keys = keys
        names = ", ".join(_labels().get(k, k) for k in keys)
        super().__init__(f"changed somewhere else since this page was loaded: {names}")


class Refused(core.BacklogError):
    """The settings would not be valid. `problems` is [{"key", "text"}], key
    None for one that belongs to no setting. Nothing was written."""

    def __init__(self, problems: list):
        self.problems = problems
        names = _labels()
        super().__init__("not saved: " + " ".join(
            (f"{names[p['key']]}: " if p["key"] else "") + p["text"] for p in problems))


def key(setting: dict) -> str:
    """A setting's name in the file, such as stages.select.perDay."""
    return ".".join(setting["path"])


def topics() -> list:
    return [topic for group in GROUPS for topic in group["topics"]]


def every() -> list:
    """(topic, setting) for each setting of the tab, a topic's own switch
    included; the topic is None for the factory's."""
    found = [(None, MASTER)]
    for topic in topics():
        found += [(topic, s) for s in ([topic["mode"]] if "mode" in topic else [])
                  + topic["settings"]]
    return found


def _labels() -> dict:
    return {key(s): s["label"] for _topic, s in every()}


@functools.lru_cache(maxsize=1)
def _zones() -> tuple:
    try:
        return tuple(sorted(z for z in zoneinfo.available_timezones() if z != "localtime"))
    except OSError:
        return ()


def _script() -> str:
    return "python3 " + shlex.quote(str(Path(__file__).resolve().parent / "backlog.py"))


def _telegram_note(where: str) -> dict:
    """Whether the computer's one bot is set up, and the command that does it.
    The bot's name and nothing else of the secret leaves this function."""
    secret = telegram.load_secret()
    if secret is None:
        return {"note": "No bot is set up on this computer yet, so nothing is sent. "
                        "To set one up, run this in a terminal:",
                "command": f"{_script()} factory telegram {where} setup"}
    name = store.one_line(secret.get("botUsername"), NAME_SHOWN)
    return {"note": f"The bot {'@' + name + ' ' if name else ''}is set up on this computer."}


def shown(backlog_path) -> dict:
    """What the tab draws. A settings file that cannot be read gives only
    `file` and `problem`: there is nothing to put in a form."""
    path = Path(backlog_path).resolve()
    where = shlex.quote(str(path))
    file = str(store.config_path(path))
    try:
        cfg = store.load_config(path)
    except core.BacklogError as e:
        return {"file": file, "problem": {
            "text": str(e),
            "command": f"{_script()} factory config {where} --set repaired-settings.json"}}
    built_in = doors.active({**cfg, "oneWayDoors": []})
    groups = copy.deepcopy(GROUPS)
    for group in groups:
        for topic in group["topics"]:
            if topic["id"] == "telegram":
                topic.update(_telegram_note(where))
            elif topic["id"] in ("build", "merge") and not store.builds_here(cfg):
                topic["note"] = store.NO_BUILDS_HERE
    return {
        "file": file, "problem": None, "config": cfg,
        "defaults": copy.deepcopy(store.DEFAULT_CONFIG),
        "groups": groups, "master": copy.deepcopy(MASTER),
        "handsFree": copy.deepcopy(HANDS_FREE),
        "subjects": [{"title": SUBJECTS.get(d["name"], d["name"]), **d} for d in built_in],
        "zones": list(_zones()),
        "install": f"{_script()} factory launchd {where} install",
    }


def _same(a, b) -> bool:
    """Whether two JSON values are one value. A whole float is its whole
    number (a page sends 2.0 back as 2); true is not 1."""
    def plain(v):
        if isinstance(v, float) and v.is_integer():
            return int(v)
        if isinstance(v, dict):
            return {k: plain(x) for k, x in v.items()}
        return [plain(x) for x in v] if isinstance(v, list) else v
    return json.dumps(plain(a), sort_keys=True) == json.dumps(plain(b), sort_keys=True)


def _checked(changes) -> list:
    """[(key, path, was, to)] of a request's changes, or BacklogError."""
    if not isinstance(changes, list) or not changes:
        raise core.BacklogError("changes must be a list with at least one change")
    known = {key(s): s["path"] for _topic, s in every()}
    found: list = []
    for change in changes:
        if not isinstance(change, dict) or set(change) != {"path", "was", "to"}:
            raise core.BacklogError("a change must have exactly path, was and to")
        path = change["path"]
        if not (isinstance(path, list) and all(isinstance(p, str) for p in path)):
            raise core.BacklogError("a change's path must be a list of names")
        name = ".".join(path)
        if known.get(name) != path:
            raise core.BacklogError(f"{store.one_line(name, NAME_SHOWN)!r} is not a setting")
        if any(name == other[0] for other in found):
            raise core.BacklogError(f"{name} is changed twice")
        found.append((name, path, change["was"], change["to"]))
    return found


def apply(backlog_path, changes) -> bool:
    """Save `changes` ([{"path", "was", "to"}]), all or none, and say whether
    the file was written. A setting that is neither its `was` nor already its
    `to` was changed by somebody else: Moved. Settings that are not valid
    together: Refused. Takes no lock: the caller holds the write lock once."""
    wanted = _checked(changes)
    cfg = store.load_config(backlog_path)
    moved, changed = [], []
    for name, path, was, to in wanted:
        block = cfg
        for part in path[:-1]:
            block = block[part]
        now = block[path[-1]]
        if _same(now, to):
            continue
        if not _same(now, was):
            moved.append(name)
        block[path[-1]] = to
        changed.append(name)
    if moved:
        raise Moved(moved)
    if not changed:
        return False
    problems = store.validate_config(cfg)
    if problems:
        raise Refused(_placed(problems, changed, cfg))
    store.save_config(backlog_path, cfg)
    return True


_PROBLEM = re.compile(r"config\.?([^\s:]*): (.*)", re.DOTALL)


def _placed(problems: list, changed: list, cfg: dict) -> list:
    """The validator's problems as {"key", "text"}: each beside the setting it
    names, in the tab's words. One about a block of settings (log) belongs to
    those of the block that were just changed."""
    settings = {key(s): s for _topic, s in every()}
    found = []
    for problem in problems:
        match = _PROBLEM.fullmatch(problem)
        where, text = match.groups() if match else ("", problem)
        text = text[:1].upper() + text[1:] + ("" if text.endswith(".") else ".")
        name = next((k for k in sorted(settings, key=len, reverse=True)
                     if where == k or where.startswith((k + ".", k + "["))), None)
        if name is None:
            inside = [k for k in changed if where and k.startswith(where + ".")]
            found += [{"key": k, "text": PLAIN.get(where, text)} for k in inside or [None]]
            continue
        rest = where[len(name):]
        if not rest:
            text = PLAIN.get(name, text)
        else:
            part = _part(settings[name], rest, cfg)
            text = f"{part}: {text[:1].lower()}{text[1:]}"
        found.append({"key": name, "text": text})
    return found


def _part(setting: dict, rest: str, cfg: dict) -> str:
    """Which part of a setting `rest` ("[1].name", ".simple.maxTurns") is."""
    names = [p for p in re.split(r"[.\[\]]+", rest) if p]
    if setting["control"] == "levels":
        rows = dict(setting["rows"])
        columns = {c["key"]: c["label"] for c in setting["columns"]}
        return ", ".join([rows.get(names[0], names[0])]
                         + [columns.get(n, n).lower() for n in names[1:]])
    if setting["control"] == "kinds" or not names[0].isdigit():
        return names[0]                 # a kind of change, by its name
    line = f"Line {int(names[0]) + 1}"
    if setting["control"] == "subjects":
        name = store.one_line(cfg["oneWayDoors"][int(names[0])].get("name"), NAME_SHOWN) if (
            isinstance(cfg["oneWayDoors"][int(names[0])], dict)) else ""
        line = SUBJECTS.get(name, name) or f"Subject {int(names[0]) + 1}"
    return ", ".join([line] + [PARTS.get(n, n) for n in names[1:]])
