# skills/new-product-backlog/scripts/win_tasks.py
"""The factory's jobs in Windows' Task Scheduler. Pure stdlib; imports only
compat. What launchd is on a Mac (factory_install).

A task runs as this account and only while it is signed in, with no window and
no more rights than the account's own programs have. Nothing here needs an
administrator (measured on 2026-12-29).

`schtasks` answers in the computer's own language, so its words are never read:
only its exit code, the task's XML, and one column of its CSV by position."""
from __future__ import annotations

import csv
import os
import re
import subprocess
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

import compat

SECONDS = 30
RUNNING, NEVER_RUN, READY = 0x41301, 0x41303, 0x41300      # a last result that is no result
STOPPED_BY_HAND = 0x41306
RESULT_COLUMN = 6                       # of `schtasks /Query /FO CSV /V /NH`

_XML = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>{about}</Description></RegistrationInfo>
  <Triggers><TimeTrigger>
    <Repetition><Interval>PT{minutes}M</Interval></Repetition>
    <StartBoundary>2020-01-01T00:00:00</StartBoundary><Enabled>true</Enabled>
  </TimeTrigger></Triggers>
  <Principals><Principal id="Author"><UserId>{user}</UserId>
    <LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel>
  </Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>5</Priority>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author"><Exec><Command>{program}</Command>
    <Arguments>{arguments}</Arguments><WorkingDirectory>{folder}</WorkingDirectory>
  </Exec></Actions>
</Task>
"""


def account() -> str:
    """This account as Task Scheduler names it: COMPUTER\\\\name."""
    name = os.environ.get("USERNAME") or ""
    domain = os.environ.get("USERDOMAIN") or os.environ.get("COMPUTERNAME") or ""
    return f"{domain}\\{name}" if domain else name


def xml(argv, minutes: int, folder, about: str) -> str:
    """The task that runs `argv` every `minutes` minutes, one at a time."""
    program, *rest = [str(part) for part in argv]
    return _XML.format(about=escape(about), minutes=int(minutes), user=escape(account()),
                       program=escape(program), arguments=escape(subprocess.list2cmdline(rest)),
                       folder=escape(str(folder)))


def _ask(run, *args):
    return run(["schtasks", *args], capture_output=True, timeout=SECONDS, **compat.TEXT)


def _why(done) -> str:
    said = " ".join((done.stderr or done.stdout or "").split())
    return said or f"exit {done.returncode}"


def load(run, name: str, text: str):
    """Register the task (in place of an earlier one). None, or why not."""
    fd, path = tempfile.mkstemp(suffix=".xml")
    os.close(fd)
    try:
        Path(path).write_bytes(text.encode("utf-16"))
        done = _ask(run, "/Create", "/TN", name, "/XML", path, "/F")
    finally:
        os.unlink(path)
    return None if done.returncode == 0 else _why(done)


def unload(run, name: str) -> bool:
    """End the task if it is running and remove it. True if there was one."""
    if _ask(run, "/Query", "/TN", name).returncode:
        return False
    _ask(run, "/End", "/TN", name)
    return _ask(run, "/Delete", "/TN", name, "/F").returncode == 0


def start(run, name: str) -> None:
    """Run the task now, not at its next minute. A failure is nothing: it
    runs then."""
    _ask(run, "/Run", "/TN", name)


def state(run, name: str):
    """None when Task Scheduler knows no such task, else {"enabled": bool,
    "result": the last run's exit code, or None while it runs, has never run
    or cannot be read}."""
    asked = _ask(run, "/Query", "/TN", name, "/XML")
    if asked.returncode:
        return None
    settings = re.search(r"<Settings>(.*?)</Settings>", asked.stdout or "", re.S)
    enabled = not (settings and re.search(r"<Enabled>\s*false\s*</Enabled>", settings.group(1)))
    result = None
    told = _ask(run, "/Query", "/TN", name, "/FO", "CSV", "/V", "/NH")
    for row in csv.reader((told.stdout or "").splitlines()):
        if len(row) > RESULT_COLUMN and re.fullmatch(r"-?\d+", row[RESULT_COLUMN].strip()):
            code = int(row[RESULT_COLUMN]) & 0xFFFFFFFF
            if code not in (RUNNING, NEVER_RUN, READY, STOPPED_BY_HAND):
                result = code
            break
    return {"enabled": enabled, "result": result}
