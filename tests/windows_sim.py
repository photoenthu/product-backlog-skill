"""A Mac made to look like Windows, for loading modules: `python windows_sim.py
<scripts folder> <module>` imports one module with the Unix-only modules, names
and time zones taken away. Not a test module. It says nothing of how Windows
behaves; it only catches a new Unix-only import or name before a push. The
standard library is loaded first, as it is."""
import importlib
import os
import signal
import sys
import zoneinfo

# Loaded while everything is still there: Python's own modules look for it.
import asyncio, concurrent.futures, ctypes, getpass, http.server, multiprocessing  # noqa: E401,F401
import platform, plistlib, selectors, shutil, socketserver, subprocess, tempfile  # noqa: E401,F401
import urllib.request, uuid  # noqa: E401,F401

MODULES = ("fcntl", "pwd", "grp", "termios", "resource", "tty", "pty", "syslog")
OS_NAMES = ("O_DIRECTORY", "O_NOFOLLOW", "O_NONBLOCK", "getuid", "geteuid", "getgid", "killpg",
            "getpgid", "getpgrp", "setsid", "getsid", "fork", "fwalk", "fchmod", "pread", "mkfifo",
            "chflags", "chown")
SIGNALS = ("SIGKILL", "SIGHUP", "SIGALRM", "SIGCHLD", "SIGUSR1", "SIGPIPE")


def main(scripts: str, name: str) -> None:
    sys.dont_write_bytecode = True
    zoneinfo.reset_tzpath([])
    sys.path = [p for p in sys.path if "site-packages" not in p]    # a tzdata installed here
    for module in MODULES:
        sys.modules[module] = None
    for attribute in OS_NAMES:
        if hasattr(os, attribute):
            delattr(os, attribute)
    for attribute in SIGNALS:
        if hasattr(signal, attribute):
            delattr(signal, attribute)
    sys.path.insert(0, scripts)
    importlib.import_module(name)


if __name__ == "__main__":
    main(*sys.argv[1:])
