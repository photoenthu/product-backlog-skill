# skills/new-product-backlog/scripts/compat.py
"""What differs between Windows and a Mac, in one place. Pure stdlib; it
imports no other module of ours, so core.py can load it first.

  time zones   Windows has no time zone data and Python then finds no zone at
               all. The tzdata package this folder carries (TZDATA) is put on
               sys.path when, and only when, the computer has none.
  locks        a Mac locks a folder or a file with flock; Windows can lock
               neither a folder nor a file that others must read meanwhile.
               try_lock locks one byte far beyond the end of an open file, and
               folder_lock stands in for the lock on the backlog's folder with
               a file outside the project.
  files        on Windows a file another program has open can be neither
               replaced nor, for a moment, read: `replace` and `read_bytes`
               try again for RETRY_SECONDS.
  text         write_text never lets Windows turn "\\n" into "\\r\\n".
  programs     TEXT and QUIET are what every call of another program gets: its
               answers read as UTF-8, and no window of its own. start and end
               are for one that must be ended with all it started.
  account      account_home and uid: Windows has no password database.
  output       utf8_streams: Python writes a pipe in the computer's own
               encoding on Windows, and a name in Japanese then ends the command.

On a Mac or Linux every function here does what the code did before it."""
from __future__ import annotations

import errno
import hashlib
import os
import shutil
import signal
import stat
import subprocess
import sys
import time
import zoneinfo
from contextlib import contextmanager
from pathlib import Path

try:
    import fcntl
except ImportError:           # Windows
    fcntl = None

WINDOWS = os.name == "nt"
TZDATA = Path(__file__).resolve().parent / "vendor" / "tzdata-2026.6-py2.py3-none-any.whl"
RETRY_SECONDS = 2.0
RETRY_EVERY = 0.05
LOCK_EVERY = 0.02
LOCK_AT = 0x7FFFFFF0          # the byte try_lock takes: far beyond any file's end, because
                              # Windows refuses to read a byte that is locked
LOCK_DIR_ENV = "BACKLOG_LOCK_DIR"      # another folder for folder_lock's files (tests)
_BUSY = (errno.EACCES, errno.EDEADLK, errno.EAGAIN)


# ----------------------------------------------------------- time zones ----

def carry_time_zones() -> bool:
    """Make the carried time zones findable when this computer has none.
    True when they were needed. zoneinfo looks in a package called tzdata
    after the system's folders, and Python reads a package from a zip."""
    try:
        zoneinfo.ZoneInfo("America/New_York")
        return False
    except zoneinfo.ZoneInfoNotFoundError:
        pass
    if str(TZDATA) not in sys.path:
        sys.path.append(str(TZDATA))
    return True


carry_time_zones()


# ---------------------------------------------------------------- locks ----

def try_lock(fd: int) -> None:
    """Take the lock on the open file `fd` for this process, without waiting.
    BlockingIOError when another holds it; any other OSError when it cannot
    be locked at all. It ends with unlock, or when the file is closed or the
    process ends, however it ends."""
    if fcntl is not None:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return
    import msvcrt
    os.lseek(fd, LOCK_AT, os.SEEK_SET)
    try:
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    except OSError as e:
        if e.errno in _BUSY:
            raise BlockingIOError(errno.EWOULDBLOCK, "the lock is held") from None
        raise


def unlock(fd: int) -> None:
    if fcntl is not None:
        fcntl.flock(fd, fcntl.LOCK_UN)
        return
    import msvcrt
    os.lseek(fd, LOCK_AT, os.SEEK_SET)
    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)


def lock_dir() -> Path:
    """Where folder_lock keeps its files on Windows: a folder of its own in
    this account's home, never the project. Not in AppData: a Python from the
    Microsoft Store gets a private copy of that folder, and two programs
    would then hold two locks for one backlog."""
    named = os.environ.get(LOCK_DIR_ENV)
    if named:
        return Path(named)
    return Path.home() / ".product-backlog" / "locks"


def folder_lock_path(folder) -> Path:
    """The lock file that stands for `folder`: one for every spelling of it
    (C:\\Work, c:\\work, a short name)."""
    real = os.path.normcase(os.path.realpath(folder))
    return lock_dir() / (hashlib.sha256(real.encode("utf-8", "surrogatepass")).hexdigest()[:32]
                         + ".lock")


@contextmanager
def folder_lock(folder):
    """Hold the lock that stands for `folder` on Windows, waiting until it is
    free. An addition, never a new way to fail: when it cannot be made the
    block runs unlocked. Nothing is created for a folder that is not there."""
    fd = None
    try:
        if os.path.isdir(folder):
            path = folder_lock_path(folder)
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
            while True:
                try:
                    try_lock(fd)
                    break
                except BlockingIOError:
                    time.sleep(LOCK_EVERY)
    except OSError:
        if fd is not None:
            os.close(fd)
        fd = None
    try:
        yield
    finally:
        if fd is not None:
            try:
                unlock(fd)
            except OSError:
                pass                    # closing it frees it as well
            os.close(fd)


# ---------------------------------------------------------------- files ----

def _patiently(act):
    """act(), tried again on Windows for RETRY_SECONDS while another program
    has the file open. The last error is raised as it is."""
    if not WINDOWS:
        return act()
    deadline = time.monotonic() + RETRY_SECONDS
    while True:
        try:
            return act()
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(RETRY_EVERY)


def replace(src, dst) -> None:
    """os.replace, patient on Windows. When it fails the old file is whole."""
    _patiently(lambda: os.replace(src, dst))


def move(src, dst) -> None:
    """os.rename, patient on Windows, where a folder cannot be renamed while
    another program has something in it open."""
    _patiently(lambda: os.rename(src, dst))


def private(path) -> None:
    """Give a folder this account made mode 0700, whatever the umask and
    never through a link. Windows has no such mode: what is made under the
    account's own folder is closed to other accounts there."""
    if not WINDOWS:
        os.chmod(path, 0o700, follow_symlinks=False)


def remove_tree(folder) -> None:
    """Remove a folder and what is in it on Windows, read-only files (git's
    own) included. A link or a junction in it is removed, never followed."""
    if is_link(folder):
        raise OSError(errno.ELOOP, "a link is not followed", str(folder))
    # Spelled so, a path may be longer than 260 characters: node_modules.
    folder = "\\\\?\\" + os.path.abspath(folder)

    def again(act, path, _error):
        def once():
            try:
                act(path)
            except FileNotFoundError:
                pass
        os.chmod(path, stat.S_IWRITE)
        _patiently(once)
    shutil.rmtree(folder, onerror=again)


def read_bytes(path) -> bytes:
    """A file's bytes, patient on Windows: a read can meet a replace."""
    return _patiently(Path(path).read_bytes)


def read_text(path) -> str:
    """A UTF-8 text with every line ending as "\\n" (git may have written
    "\\r\\n" when it checked the file out), as Path.read_text gives it."""
    return read_bytes(path).decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")


def is_link(path) -> bool:
    """Whether the path itself is a link: a symbolic link, and on Windows also
    a junction or any other entry that stands for another place."""
    return links(os.lstat(path))


def links(seen) -> bool:
    """is_link for an os.lstat answer."""
    return stat.S_ISLNK(seen.st_mode) or bool(
        getattr(seen, "st_file_attributes", 0) & 0x400)     # REPARSE_POINT


def open_plain(folder, *names) -> int:
    """A descriptor for reading the regular file `folder`/`names`, where
    neither the folder nor anything below it is a link. For Windows, whose
    Python cannot open a path step by step (dir_fd): the steps are looked at
    first and the file is opened after, so an entry swapped in between is not
    caught. OSError when any step is a link, is missing or is no file."""
    path = Path(folder)
    for name in (None, *names):
        path = path if name is None else path / name
        if is_link(path):
            raise OSError(errno.ELOOP, "a link is not followed", str(path))
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise OSError(errno.EINVAL, "not a regular file", str(path))
    return fd


def place_file(root, parts, data: bytes) -> None:
    """Write a new file at `root`/`parts`, in place of whatever has that name,
    making the folders on the way. No folder on the way may be a link. For
    Windows, as open_plain: looked at step by step, written after."""
    folder = Path(root)
    for part in (None, *parts[:-1]):
        folder = folder if part is None else folder / part
        try:
            linked = is_link(folder)
        except FileNotFoundError:
            os.mkdir(folder)
            continue
        if linked:
            raise OSError(errno.ELOOP, "a link is not followed", str(folder))
    target = folder / parts[-1]
    try:
        os.unlink(target)               # a link is removed, not followed
    except FileNotFoundError:
        pass
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o644)
    with os.fdopen(fd, "wb") as out:
        out.write(data)


def write_text(path, text: str) -> None:
    """`text` as UTF-8 with its line endings as they are. (Path.write_text
    writes "\\r\\n" on Windows, and its `newline` is not in Python 3.9.)"""
    Path(path).write_bytes(text.encode("utf-8"))


# ------------------------------------------------------------- programs ----

# For a call that reads a program's text (git, gh, claude): on Windows Python
# would read it in the computer's own encoding and end at the first byte that
# is none of it, and a program started by a job without a window would open one.
QUIET = {"creationflags": 0x08000000} if WINDOWS else {}           # CREATE_NO_WINDOW
TEXT = ({"encoding": "utf-8", "errors": "replace", **QUIET} if WINDOWS else {"text": True})


KILL = getattr(signal, "SIGKILL", None)        # None on Windows, where `end` needs no signal


def start(argv, name=None, **popen):
    """Start a program that can be ended with everything it starts: the leader
    of a process group on a Mac, in a job of its own on Windows (win_process;
    `name` is what another process can find the job by). Give it to `release`
    when it is over."""
    if not WINDOWS:
        return subprocess.Popen(argv, start_new_session=True, **popen)
    import win_process
    held = win_process.Held(argv, name, **popen)
    held.proc.held = held
    return held.proc


def end(proc, sig=signal.SIGTERM) -> None:
    """Send `sig` to the group of a program `start` started; on Windows,
    where there is no signal a program could answer, end it at once."""
    if hasattr(proc, "held"):
        proc.held.end()
        return
    try:
        os.killpg(proc.pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def release(proc) -> None:
    """Give up the job of a program that is over, on Windows; whatever it
    left running there ends with it."""
    if hasattr(proc, "held"):
        proc.held.close()


def git_bash():
    """The path of the Bash that Claude Code uses on Windows, the one of Git
    for Windows, or None. Never the bash.exe of Windows itself (WSL's), which
    sits in System32 and is found first by its name."""
    named = os.environ.get("CLAUDE_CODE_GIT_BASH_PATH")
    if named and os.path.isfile(named):
        return named
    git = shutil.which("git")
    places = []
    if git:                             # <Git>\\cmd\\git.exe or <Git>\\mingw64\\bin\\git.exe
        places += list(Path(git).resolve().parents)[1:3]
    places += [Path(os.environ[name]) / "Git" for name in ("ProgramFiles", "ProgramFiles(x86)")
               if os.environ.get(name)]
    if os.environ.get("LOCALAPPDATA"):
        places.append(Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Git")
    for place in places:
        found = place / "bin" / "bash.exe"
        if found.is_file():
            return str(found)
    return None


# -------------------------------------------------------------- account ----

# Flags Windows does not have; a caller that needs what they promise asks WINDOWS.
O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)


def is_terminal(stream) -> bool:
    """Whether a person can type into `stream`. isatty() alone says yes for
    NUL on Windows, the "no input" a program is given there."""
    try:
        if not stream.isatty():
            return False
        if not WINDOWS:
            return True
        import ctypes
        import msvcrt
        mode = ctypes.c_ulong()
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        return bool(kernel.GetConsoleMode(ctypes.c_void_p(msvcrt.get_osfhandle(stream.fileno())),
                                          ctypes.byref(mode)))
    except (AttributeError, OSError, ValueError):       # closed, or no stream at all
        return False


def account_path() -> str:
    """The PATH a program of this account gets when nothing has added to it:
    on Windows what the settings hold, which is what Task Scheduler gives a
    job; a terminal's own can be older or longer."""
    if not WINDOWS:
        return os.environ.get("PATH", "")
    import winreg
    parts = []
    for root, key in ((winreg.HKEY_LOCAL_MACHINE,
                       r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                      (winreg.HKEY_CURRENT_USER, "Environment")):
        try:
            with winreg.OpenKey(root, key) as opened:
                value = winreg.QueryValueEx(opened, "Path")[0]
        except OSError:
            continue
        if isinstance(value, str) and value:
            parts.append(winreg.ExpandEnvironmentStrings(value).strip(";"))
    return ";".join(parts) or os.environ.get("PATH", "")


def uid() -> int:
    """This user's number; 0 on Windows, which has none and where nothing is
    compared with it."""
    return os.getuid() if hasattr(os, "getuid") else 0


def account_home() -> str:
    """The account's home folder as the system names it, whatever HOME says.
    KeyError when it names none (a Mac's password database)."""
    if not WINDOWS:
        import pwd
        return pwd.getpwuid(os.getuid()).pw_dir
    import ctypes
    from ctypes import wintypes
    kernel, userenv = ctypes.WinDLL("kernel32"), ctypes.WinDLL("userenv")
    advapi = ctypes.WinDLL("advapi32")
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    advapi.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                        ctypes.POINTER(wintypes.HANDLE)]
    userenv.GetUserProfileDirectoryW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR,
                                                 ctypes.POINTER(wintypes.DWORD)]
    token = wintypes.HANDLE()
    if advapi.OpenProcessToken(kernel.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
        try:
            size = wintypes.DWORD(1024)
            text = ctypes.create_unicode_buffer(size.value)
            if userenv.GetUserProfileDirectoryW(token, text, ctypes.byref(size)):
                return text.value
        finally:
            kernel.CloseHandle(token)
    return str(Path.home())


# --------------------------------------------------------------- output ----

def utf8_streams() -> None:
    """Make what this command reads and prints UTF-8 on Windows, and never let a
    character end it."""
    if not WINDOWS:
        return
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="backslashreplace")
    if getattr(sys.stdin, "reconfigure", None) is not None:
        sys.stdin.reconfigure(encoding="utf-8")
