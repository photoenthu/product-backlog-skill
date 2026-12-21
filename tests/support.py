"""Shared helpers for the test modules. Not a test module itself: its name
does not end in _test.py, so discovery never collects it. A test file imports
it the way it imports fake_telegram, with the tests folder on sys.path.

Two skips. This repository's own suite is run by the factory inside a
sandbox-exec profile (factory_exec.profile), where two things cannot work:
`ps`, a setuid program a sandbox will not run, and a nested sandbox-exec.
A test that needs either one carries the decorator below and is skipped
there, and run everywhere else."""
import functools
import os
import subprocess
import tempfile
import unittest

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
TRY_SECONDS = 10
WORK_ENV = "BACKLOG_FACTORY_WORK_DIR"     # factory_store.WORK_ENV


@functools.lru_cache(maxsize=None)
def ps_works() -> bool:
    """True when `ps` can be started and reports this process. Tried once."""
    try:
        done = subprocess.run(["ps", "-o", "command=", "-p", str(os.getpid())],
                              capture_output=True, text=True, timeout=TRY_SECONDS)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0 and bool(done.stdout.strip())


@functools.lru_cache(maxsize=None)
def sandbox_works() -> bool:
    """True when sandbox-exec can apply a profile here. Tried once."""
    try:
        done = subprocess.run([SANDBOX_EXEC, "-p", "(version 1)(allow default)", "/usr/bin/true"],
                              capture_output=True, timeout=TRY_SECONDS)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


requires_ps = unittest.skipUnless(
    ps_works(), "ps cannot be started here (a sandbox will not run a setuid program)")
requires_sandbox = unittest.skipUnless(
    sandbox_works(), "sandbox-exec cannot be applied here (sandboxes do not nest)")


def temporary_work_dir(test: unittest.TestCase) -> str:
    """Point the factory's work root at a temporary folder for `test`, and
    put the environment back after it. Every test that ticks calls this from
    its setUp, so no tick can reach the real work folders."""
    folder = tempfile.TemporaryDirectory()
    before = os.environ.get(WORK_ENV)
    os.environ[WORK_ENV] = os.path.realpath(folder.name)

    def restore():
        if before is None:
            os.environ.pop(WORK_ENV, None)
        else:
            os.environ[WORK_ENV] = before
        folder.cleanup()

    test.addCleanup(restore)
    return os.environ[WORK_ENV]
