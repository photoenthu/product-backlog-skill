# skills/new-product-backlog/scripts/win_process.py
"""A program and everything it starts, held and ended as one on Windows. Pure
stdlib (ctypes); imports no module of ours. Loaded on Windows only.

What a process group and a signal are on a Mac, a job object is here
(measured on GitHub's Windows machine on 2026-12-29):

  - the program is started suspended, put into a new job and only then set
    going, so nothing it starts is ever outside the job, a detached child
    included;
  - the job has a name, so another process can ask whether the program is
    still there and can end the whole of it, knowing no pid;
  - the job ends with the last handle to it. Only the process that started the
    program holds one, so a tick that dies takes its run with it. (On a Mac a
    run outlives its tick, and the next tick ends it.)

A job's end is at once: there is no signal a program could answer first."""
from __future__ import annotations

import ctypes
import subprocess
from ctypes import wintypes

SUSPENDED, NEW_GROUP, NO_WINDOW = 0x4, 0x200, 0x08000000
KILL_ON_CLOSE = 0x2000
TERMINATE, QUERY = 0x0008, 0x0004
ENDED = 137                 # what a program ended this way answers, as after a SIGKILL
NAMES = "Local\\product-backlog-"

_k = ctypes.WinDLL("kernel32", use_last_error=True)
_nt = ctypes.WinDLL("ntdll")
_k.CreateJobObjectW.restype = _k.OpenJobObjectW.restype = wintypes.HANDLE
_k.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
_k.OpenJobObjectW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
_k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID,
                                       wintypes.DWORD]
_k.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID,
                                         wintypes.DWORD, wintypes.LPVOID]
_k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
_k.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
_k.CloseHandle.argtypes = [wintypes.HANDLE]
_nt.NtResumeProcess.argtypes = [wintypes.HANDLE]


class _Limits(ctypes.Structure):        # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64), ("LimitFlags", ctypes.c_uint32),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", ctypes.c_uint32), ("Affinity", ctypes.c_size_t),
                ("PriorityClass", ctypes.c_uint32), ("SchedulingClass", ctypes.c_uint32),
                ("Io", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t)]


class _Count(ctypes.Structure):         # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION
    _fields_ = [("Times", ctypes.c_int64 * 4), ("PageFaults", ctypes.c_uint32),
                ("Total", ctypes.c_uint32), ("Active", ctypes.c_uint32),
                ("Terminated", ctypes.c_uint32)]


def _failed(what: str) -> OSError:
    code = ctypes.get_last_error()
    return OSError(None, f"{what}: {ctypes.FormatError(code).strip()}", None, code)


class Held:
    """A started program: `proc` is its Popen, and `end` ends it with all it
    started. `close` gives the job up, which ends whatever is left of it."""

    def __init__(self, argv, name=None, **popen):
        self._job = _k.CreateJobObjectW(None, NAMES + name if name else None)
        if not self._job:
            raise _failed("no job object could be made")
        try:
            limits = _Limits()
            limits.LimitFlags = KILL_ON_CLOSE
            if not _k.SetInformationJobObject(self._job, 9, ctypes.byref(limits),
                                              ctypes.sizeof(limits)):
                raise _failed("the job object could not be set up")
            self.proc = subprocess.Popen(argv, creationflags=SUSPENDED | NEW_GROUP | NO_WINDOW,
                                         **popen)
            handle = int(self.proc._handle)
            if not _k.AssignProcessToJobObject(self._job, handle):
                error = _failed("the program could not be put into its job")
                self.proc.kill()
                self.proc.wait()
                raise error
            if _nt.NtResumeProcess(handle):
                self.end()
                raise OSError("the program could not be set going")
        except BaseException:
            self.close()
            raise

    def end(self) -> None:
        """End the program and everything it started, and wait for it."""
        if self._job:
            _k.TerminateJobObject(self._job, ENDED)
        self.proc.wait()

    def active(self) -> int:
        """How many processes are in the job now."""
        count = _Count()
        if not self._job or not _k.QueryInformationJobObject(
                self._job, 1, ctypes.byref(count), ctypes.sizeof(count), None):
            return 0
        return count.Active

    def close(self) -> None:
        job, self._job = self._job, None
        if job:
            _k.CloseHandle(job)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _open(name: str, rights: int):
    return _k.OpenJobObjectW(rights, False, NAMES + name)


def alive(name: str) -> bool:
    """Whether a program started under `name`, or anything it started, is
    still there. In doubt, no."""
    job = _open(name, QUERY)
    if not job:
        return False
    try:
        count = _Count()
        return bool(_k.QueryInformationJobObject(job, 1, ctypes.byref(count),
                                                 ctypes.sizeof(count), None) and count.Active)
    finally:
        _k.CloseHandle(job)


def end(name: str) -> bool:
    """End everything under `name`. True when there was something to end."""
    if not alive(name):
        return False
    job = _open(name, TERMINATE)
    if not job:
        return False
    try:
        return bool(_k.TerminateJobObject(job, ENDED))
    finally:
        _k.CloseHandle(job)
