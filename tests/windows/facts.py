"""What Windows really does, asked of a real Windows machine.

Not a test: it prints one line for each question and fails for none. The code
for Windows (compat.py and what uses it) rests on these answers; run it again
(the workflow "Windows facts") when one is in doubt. Pure stdlib.
"""
import ctypes
import errno
import json
import locale
import mimetypes
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import textwrap
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ASKED = []
NEW_GROUP = 0x00000200
SUSPENDED = 0x00000004
NO_WINDOW = 0x08000000


def ask(fn):
    ASKED.append(fn)
    return fn


def sh(*args, **kw):
    kw.setdefault("timeout", 60)
    done = subprocess.run(list(args), capture_output=True, **kw)
    return done.returncode, done.stdout.decode("utf-8", "replace").strip(), \
        done.stderr.decode("utf-8", "replace").strip()


def why(e):
    return f"{type(e).__name__} errno={getattr(e, 'errno', None)} " \
           f"winerror={getattr(e, 'winerror', None)} {e}"


@ask
def basics():
    out = {"python": sys.version, "platform": sys.platform, "os.name": os.name,
           "fs": sys.getfilesystemencoding(), "locale": locale.getpreferredencoding(False),
           "stdout": sys.stdout.encoding, "HOME": os.environ.get("HOME"),
           "USERPROFILE": os.environ.get("USERPROFILE"), "TEMP": tempfile.gettempdir(),
           "LOCALAPPDATA": os.environ.get("LOCALAPPDATA"),
           "home()": str(Path.home()), "MSYSTEM": os.environ.get("MSYSTEM")}
    try:
        from zoneinfo import ZoneInfo
        out["zone"] = str(ZoneInfo("America/New_York"))
    except Exception as e:
        out["zone"] = why(e)
    out["missing in os"] = [n for n in ("pread", "fwalk", "O_NOFOLLOW", "O_DIRECTORY", "getuid",
                                        "killpg", "O_NONBLOCK", "fchmod", "mkfifo", "symlink",
                                        "link", "chflags", "getpgid") if not hasattr(os, n)]
    out["dir_fd"] = os.open in os.supports_dir_fd
    return out


@ask
def which_programs():
    out = {}
    for name in ("python3", "python", "py", "git", "bash", "gh", "node", "npm", "claude",
                 "pwsh", "powershell", "schtasks", "taskkill", "wmic"):
        out[name] = shutil.which(name)
    out["where python3"] = sh("where", "python3")
    for args in (("python3", "--version"), ("py", "-3", "--version"), ("python", "--version")):
        try:
            out[" ".join(args)] = sh(*args)
        except Exception as e:
            out[" ".join(args)] = why(e)
    out["registry git"] = sh("reg", "query", r"HKLM\SOFTWARE\GitForWindows", "/v", "InstallPath")
    return out


@ask
def mime():
    m = {}
    for ext in (".md", ".css", ".js", ".json", ".txt", ".png", ".svg", ".html", ".csv", ".pdf",
                ".mjs", ".webp", ".py", ".yml"):
        m[ext] = [mimetypes.guess_type("x" + ext)[0], mimetypes.MimeTypes().guess_type("x" + ext)[0]]
    return m


class Nothing(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass


class Alone(ThreadingHTTPServer):
    allow_reuse_address = False

    def server_bind(self):
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class Plain(ThreadingHTTPServer):
    allow_reuse_address = False


@ask
def ports():
    out = {}
    pairs = {"reuse,reuse": (ThreadingHTTPServer, ThreadingHTTPServer), "alone,alone": (Alone, Alone),
             "alone,reuse": (Alone, ThreadingHTTPServer), "reuse,alone": (ThreadingHTTPServer, Alone),
             "plain,plain": (Plain, Plain), "plain,reuse": (Plain, ThreadingHTTPServer)}
    for name, (a, b) in pairs.items():
        first = a(("127.0.0.1", 0), Nothing)
        port = first.server_address[1]
        try:
            second = b(("127.0.0.1", port), Nothing)
            out[name] = "both bound"
            second.server_close()
        except OSError as e:
            out[name] = why(e)
        first.server_close()
    first = Alone(("127.0.0.1", 0), Nothing)
    port = first.server_address[1]
    first.server_close()
    try:
        again = Alone(("127.0.0.1", port), Nothing)
        out["alone again after close"] = "bound"
        again.server_close()
    except OSError as e:
        out["alone again after close"] = why(e)
    out["EADDRINUSE"], out["EACCES"] = errno.EADDRINUSE, errno.EACCES
    return out


BREAK_CHILD = """
import signal, sys, time, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
def stop(n, f): raise KeyboardInterrupt
signal.signal(signal.SIGBREAK, stop)
s = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
print("up", flush=True)
try:
    s.serve_forever()
except KeyboardInterrupt:
    print("caught", flush=True)
finally:
    print("last", flush=True)
"""


@ask
def ctrl_break():
    p = subprocess.Popen([sys.executable, "-c", BREAK_CHILD], stdout=subprocess.PIPE,
                         creationflags=NEW_GROUP)
    p.stdout.readline()
    t = time.time()
    os.kill(p.pid, signal.CTRL_BREAK_EVENT)
    out = p.communicate(timeout=20)[0]
    return {"said": out.decode(), "code": p.returncode, "seconds": round(time.time() - t, 2)}


@ask
def replace_open_file():
    out = {}
    with tempfile.TemporaryDirectory() as d:
        a, b = Path(d, "a"), Path(d, "b")
        a.write_bytes(b"1\n")
        b.write_bytes(b"2\n")
        with open(a) as f:
            try:
                os.replace(b, a)
                out["target open for reading"] = "replaced"
            except OSError as e:
                out["target open for reading"] = why(e)
        b.write_bytes(b"2\n")
        with open(b) as f:
            try:
                os.replace(b, a)
                out["source open for reading"] = "replaced"
            except OSError as e:
                out["source open for reading"] = why(e)
        with open(a) as f:
            try:
                os.unlink(a)
                out["unlink while open"] = "ok"
            except OSError as e:
                out["unlink while open"] = why(e)
        ro = Path(d, "ro")
        ro.write_bytes(b"x")
        os.chmod(ro, 0o400)
        try:
            os.unlink(ro)
            out["unlink read-only"] = "ok"
        except OSError as e:
            out["unlink read-only"] = why(e)
            os.chmod(ro, 0o600)
        Path(d, "text").write_text("a\nb\n", encoding="utf-8")
        out["write_text"] = repr(Path(d, "text").read_bytes())
        try:
            os.symlink(a, Path(d, "link"))
            out["symlink"] = "ok"
        except OSError as e:
            out["symlink"] = why(e)
        try:
            os.open(d, os.O_RDONLY)
            out["open folder"] = "ok"
        except OSError as e:
            out["open folder"] = why(e)
    return out


LOCK_CHILD = """
import msvcrt, os, sys, time
fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT)
msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
print("held", flush=True)
time.sleep(float(sys.argv[2]))
if sys.argv[3] == "die": os._exit(3)
"""


@ask
def msvcrt_locks():
    import msvcrt
    out = {}
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "lock")
        p = subprocess.Popen([sys.executable, "-c", LOCK_CHILD, path, "3", "die"], stdout=subprocess.PIPE)
        p.stdout.readline()
        fd = os.open(path, os.O_RDWR | os.O_CREAT)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            out["taken by another"] = "got it"
        except OSError as e:
            out["taken by another"] = why(e)
        t = time.time()
        while True:
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                time.sleep(0.02)
        out["got after"] = round(time.time() - t, 2)
        fd2 = os.open(path, os.O_RDWR)
        try:
            msvcrt.locking(fd2, msvcrt.LK_NBLCK, 1)
            out["same process, second handle"] = "got it"
        except OSError as e:
            out["same process, second handle"] = why(e)
        try:
            out["read a locked empty file"] = repr(Path(path).read_bytes())
        except OSError as e:
            out["read a locked empty file"] = why(e)
        os.close(fd2)
        try:
            os.unlink(path)
            out["unlink a held lock file"] = "ok"
        except OSError as e:
            out["unlink a held lock file"] = why(e)
        os.close(fd)
        p.wait()
    return out


@ask
def git_paths():
    out = {}
    with tempfile.TemporaryDirectory() as d:
        root = os.path.join(d, "My Project")
        os.makedirs(os.path.join(root, "docs", "backlog"))
        sh("git", "-C", root, "init", "-q", "-b", "main")
        sh("git", "-C", root, "config", "user.name", "T")
        sh("git", "-C", root, "config", "user.email", "t@example.invalid")
        out["autocrlf"] = sh("git", "-C", root, "config", "--show-origin", "core.autocrlf")
        out["toplevel"] = sh("git", "-C", root, "rev-parse", "--show-toplevel")[1]
        out["given"] = root
        out["resolved"] = str(Path(root).resolve())
        out["absolute-git-dir"] = sh("git", "-C", root, "rev-parse", "--absolute-git-dir")[1]
        f = os.path.join(root, "docs", "backlog", "a.json")
        Path(f).write_bytes(b"{}\n")
        out["add with backslash"] = sh("git", "--literal-pathspecs", "-C", root, "add", "--",
                                       "docs\\backlog\\a.json")
        out["status"] = sh("git", "--literal-pathspecs", "-C", root, "status", "--porcelain", "-z",
                           "--untracked-files=all", "--", "docs\\backlog\\a.json")
        out["commit"] = sh("git", "--literal-pathspecs", "-C", root, "commit", "-m",
                           "x \u65e5\u672c \U0001f600", "--", "docs/backlog/a.json")
        out["subject"] = sh("git", "-C", root, "log", "-1", "--format=%s")
        Path(f).write_bytes(b"{\r\n}\r\n")
        sh("git", "-C", root, "commit", "-am", "crlf")
        out["crlf in git"] = subprocess.run(["git", "-C", root, "show", "HEAD:docs/backlog/a.json"],
                                            capture_output=True).stdout.decode().encode("unicode_escape").decode()
        long = os.path.join(root, *["d" * 60] * 5)
        try:
            os.makedirs(long)
            Path(long, "f").write_text("x")
            out["path of over 260"] = "ok"
        except OSError as e:
            out["path of over 260"] = why(e)
        out["longpaths"] = sh("git", "config", "--get", "core.longpaths")
        out["config origins"] = sh("git", "config", "--list", "--show-origin", "--show-scope")[1][:3000]
        for name in ("GIT_CONFIG_GLOBAL",):
            env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
            out["config with NUL global"] = sh("git", "config", "--list", "--show-origin", env=env)
            env["GIT_CONFIG_GLOBAL"] = "/dev/null"
            out["config with /dev/null global"] = sh("git", "config", "--list", "--show-origin", env=env)
        out["hooksPath /dev/null"] = sh("git", "-C", root, "-c", "core.hooksPath=/dev/null",
                                        "commit", "--allow-empty", "-m", "h")
    return out


@ask
def paths():
    out = {}
    with tempfile.TemporaryDirectory() as d:
        root = Path(d).resolve()
        (root / "f.txt").write_text("x")
        for rel in ("C:\\Windows\\win.ini", "C:win.ini", "\\\\localhost\\c$\\Windows\\win.ini",
                    "\\Windows\\win.ini", "..\\x", "f.txt::$DATA", "F.TXT", "f.txt.", "f.txt ",
                    "NUL", "CON", "sub/NUL.txt", "\\\\?\\C:\\Windows\\win.ini", "\\\\.\\C:"):
            c = root / rel
            try:
                r = c.resolve()
            except Exception as e:
                out[rel] = why(e)
                continue
            try:
                inside = r.is_relative_to(root)
            except Exception as e:
                inside = why(e)
            try:
                is_file = r.is_file()
            except Exception as e:
                is_file = why(e)
            out[rel] = [str(r), "inside" if inside is True else inside, is_file]
        out["temp short?"] = [d, str(root)]
        out["normcase"] = os.path.normcase("C:/Ab/C")
    return out


# ----------------------------------------------------------- processes ----

GRANDCHILD = "import time,sys;open(sys.argv[1],'a').write('g');time.sleep(60);open(sys.argv[1],'a').write('late')"
PARENT = """
import subprocess, sys, time
subprocess.Popen([sys.executable, '-c', {g!r}, sys.argv[1]], creationflags=0x00000008|0x00000200)
print('up', flush=True)
time.sleep(60)
"""


def kernel():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    from ctypes import wintypes as w
    k.CreateJobObjectW.restype = w.HANDLE
    k.CreateJobObjectW.argtypes = [w.LPVOID, w.LPCWSTR]
    k.OpenJobObjectW.restype = w.HANDLE
    k.OpenJobObjectW.argtypes = [w.DWORD, w.BOOL, w.LPCWSTR]
    k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]
    k.QueryInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD, w.LPVOID]
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    k.TerminateJobObject.argtypes = [w.HANDLE, w.UINT]
    k.CloseHandle.argtypes = [w.HANDLE]
    k.OpenProcess.restype = w.HANDLE
    k.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    k.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    k.IsProcessInJob.argtypes = [w.HANDLE, w.HANDLE, w.LPVOID]
    return k


class Limits(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", ctypes.c_uint32), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", ctypes.c_uint32),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", ctypes.c_uint32),
                ("SchedulingClass", ctypes.c_uint32), ("Io", ctypes.c_uint64 * 6),
                ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


def alive(k, pid):
    h = k.OpenProcess(0x00100000 | 0x1000, False, pid)
    if not h:
        return False
    try:
        return k.WaitForSingleObject(h, 0) == 0x102
    finally:
        k.CloseHandle(h)


def start_in_job(k, name, args):
    job = k.CreateJobObjectW(None, name)
    lim = Limits()
    lim.LimitFlags = 0x2000                       # KILL_ON_JOB_CLOSE
    assert k.SetInformationJobObject(job, 9, ctypes.byref(lim), ctypes.sizeof(lim)), ctypes.get_last_error()
    p = subprocess.Popen(args, stdout=subprocess.PIPE, creationflags=SUSPENDED | NEW_GROUP | NO_WINDOW)
    ok = k.AssignProcessToJobObject(job, int(p._handle))
    err = ctypes.get_last_error()
    ntdll = ctypes.WinDLL("ntdll")
    ntdll.NtResumeProcess.argtypes = [ctypes.c_void_p]
    status = ntdll.NtResumeProcess(int(p._handle))
    return job, p, {"assigned": bool(ok), "error": err if not ok else 0, "resume": status}


@ask
def job_objects():
    k = kernel()
    out = {}
    inside = ctypes.c_int()
    k.IsProcessInJob(ctypes.c_void_p(-1), None, ctypes.byref(inside))
    out["this process is in a job"] = bool(inside.value)
    with tempfile.TemporaryDirectory() as d:
        mark = os.path.join(d, "mark")
        args = [sys.executable, "-c", PARENT.format(g=GRANDCHILD), mark]
        name = "Local\\product-backlog-facts-1"
        job, p, out["start"] = start_in_job(k, name, args)
        out["said"] = p.stdout.readline().decode().strip()
        time.sleep(1.5)
        out["grandchild wrote"] = Path(mark).exists()
        pids = (ctypes.c_size_t * 66)()
        k.QueryInformationJobObject(job, 3, ctypes.byref(pids), ctypes.sizeof(pids), None)
        raw = ctypes.cast(pids, ctypes.POINTER(ctypes.c_uint32))
        out["in the job"] = raw[0]
        n = raw[1]
        listed = [pids[1 + i] for i in range(n)]
        out["listed"] = len(listed)
        code = ("import ctypes,sys\nk=ctypes.WinDLL('kernel32',use_last_error=True)\n"
                "k.OpenJobObjectW.restype=ctypes.c_void_p\n"
                "k.OpenJobObjectW.argtypes=[ctypes.c_uint32,ctypes.c_int,ctypes.c_wchar_p]\n"
                "k.TerminateJobObject.argtypes=[ctypes.c_void_p,ctypes.c_uint]\n"
                "h=k.OpenJobObjectW(0x0008|0x0004,False,sys.argv[1])\n"
                "print(bool(h),ctypes.get_last_error(), bool(k.TerminateJobObject(h,9)) if h else None)\n")
        out["another process ends it by name"] = sh(sys.executable, "-c", code, name)
        time.sleep(0.5)
        out["code"] = p.poll()
        out["alive after"] = [alive(k, x) for x in listed]
        out["a name that is not there"] = sh(sys.executable, "-c", code, "Local\\nope")
        k.CloseHandle(job)
        out["name gone after close"] = sh(sys.executable, "-c", code, name)
        # The one that holds the job dies: does the run die with it?
        holder = textwrap.dedent("""
            import sys, os, time
            sys.path.insert(0, sys.argv[1])
            import facts
            k = facts.kernel()
            job, p, s = facts.start_in_job(k, "Local\\\\product-backlog-facts-2", [sys.executable, "-c", "import time; time.sleep(60)"])
            print(p.pid, flush=True)
            time.sleep(1)
            os._exit(1)
        """)
        h = subprocess.Popen([sys.executable, "-c", holder, str(Path(__file__).parent)], stdout=subprocess.PIPE)
        pid = int(h.stdout.readline())
        before = alive(k, pid)
        h.wait()
        time.sleep(0.5)
        out["run dies with its holder"] = [before, alive(k, pid)]
    return out


@ask
def output_file():
    """The run's output goes to a file that is read while it is written."""
    out = {}
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "out")
        with open(path, "wb") as w, open(path, "rb") as r:
            p = subprocess.Popen([sys.executable, "-u", "-c",
                                  "import time\nfor i in range(3): print(i); time.sleep(.3)"],
                                 stdout=w, stdin=subprocess.DEVNULL)
            time.sleep(1.0)
            out["early"] = r.read().decode()
            p.wait()
            out["rest"] = r.read().decode()
    return out


TASK = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><URI>\\{name}</URI></RegistrationInfo>
  <Triggers><TimeTrigger><Repetition><Interval>PT1M</Interval><StopAtDurationEnd>false</StopAtDurationEnd></Repetition>
    <StartBoundary>2020-01-01T00:00:00</StartBoundary><Enabled>true</Enabled></TimeTrigger></Triggers>
  <Principals><Principal id="Author"><UserId>{user}</UserId><LogonType>InteractiveToken</LogonType>
    <RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries><StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate><StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit><Priority>5</Priority><Enabled>true</Enabled><Hidden>false</Hidden></Settings>
  <Actions Context="Author"><Exec><Command>{program}</Command><Arguments>{arguments}</Arguments>
    <WorkingDirectory>{cwd}</WorkingDirectory></Exec></Actions>
</Task>
"""

IN_TASK = """
import ctypes, json, os, sys
k = ctypes.WinDLL("kernel32")
inside = ctypes.c_int()
k.IsProcessInJob(ctypes.c_void_p(-1), None, ctypes.byref(inside))
session = ctypes.c_uint32()
k.ProcessIdToSessionId(os.getpid(), ctypes.byref(session))
json.dump({"stdout": repr(sys.stdout), "executable": sys.executable, "cwd": os.getcwd(),
           "session": session.value, "in a job": bool(inside.value), "PATH": os.environ.get("PATH"),
           "HOME": os.environ.get("HOME"), "USERPROFILE": os.environ.get("USERPROFILE"),
           "LOCALAPPDATA": os.environ.get("LOCALAPPDATA"), "names": sorted(os.environ),
           "priority": hex(k.GetPriorityClass(ctypes.c_void_p(-1)))},
          open(sys.argv[1], "w"))
"""


@ask
def task_scheduler():
    out = {"whoami": sh("whoami"), "session": sh("query", "session") if shutil.which("query") else None}
    d = tempfile.mkdtemp()
    script, answer, xml = Path(d, "in task.py"), Path(d, "answer.json"), Path(d, "task.xml")
    script.write_text(IN_TASK, encoding="utf-8")
    base = Path(sys.base_prefix) / "pythonw.exe"
    out["pythonw"] = [str(base), base.exists()]
    name = "product-backlog-facts"
    xml.write_text(TASK.format(name=name, user=sh("whoami")[1], program=base,
                               arguments=f'&quot;{script}&quot; &quot;{answer}&quot;', cwd=d),
                   encoding="utf-16")
    out["create"] = sh("schtasks", "/Create", "/TN", name, "/XML", str(xml), "/F")
    out["query"] = sh("schtasks", "/Query", "/TN", name, "/FO", "LIST", "/V")
    out["query xml"] = sh("schtasks", "/Query", "/TN", name, "/XML")
    out["run"] = sh("schtasks", "/Run", "/TN", name)
    for _ in range(100):
        if answer.exists() and answer.stat().st_size:
            break
        time.sleep(0.3)
    time.sleep(0.5)
    out["answer"] = json.loads(answer.read_text()) if answer.exists() else None
    out["query after"] = sh("schtasks", "/Query", "/TN", name, "/FO", "CSV", "/V")
    out["disable"] = sh("schtasks", "/Change", "/TN", name, "/DISABLE")
    out["delete"] = sh("schtasks", "/Delete", "/TN", name, "/F")
    out["query gone"] = sh("schtasks", "/Query", "/TN", name)
    out["delete gone"] = sh("schtasks", "/Delete", "/TN", name, "/F")
    return out


@ask
def folder_acl():
    d = tempfile.mkdtemp()
    f = Path(d, "secret")
    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(fd)
    return {"icacls temp file": sh("icacls", str(f)),
            "icacls home": sh("icacls", str(Path.home())), "mode": oct(f.stat().st_mode)}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    for fn in ASKED:
        t = time.time()
        try:
            got = fn()
        except Exception:
            got = traceback.format_exc()
        print(f"::group::{fn.__name__} ({time.time() - t:.1f}s)")
        print(json.dumps(got, indent=1, ensure_ascii=False) if not isinstance(got, str) else got)
        print("::endgroup::", flush=True)


if __name__ == "__main__":
    main()
