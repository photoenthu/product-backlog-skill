# skills/new-product-backlog/scripts/factory_exec.py
"""Start the operator's own commands for a stage done by code. Pure stdlib.

The only shell lines this module runs are the operator's: the verification
commands and the set-up commands of the factory's config. It is never given
claude. A model is started in exactly one place, factory_runner.run.

`run` starts one shell line in a process group of its own, with no stdin,
the environment it is given and nothing else, both outputs read through one
pipe and appended to a log file by `run` itself, a time limit and a
heartbeat. With a profile it runs under
/usr/bin/sandbox-exec. Its command line ends with `sh --session-id <mark>`
(the shell's $0, $1 and $2, harmless to the line; $0 is `sh`, so the shell's
own errors read "sh: line 1: ..."), the form factory._is_the_run looks for,
so a later tick's recovery recognises and ends a command by the same rule as
a model run. While the tick is alive it does not need `ps`: the engine's
callbacks raise through `run`, which ends the group itself.

Checked on macOS 27.2 on 2026-12-21:
  /bin/sh (bash 3.2) execs a lone simple command in place of itself, and the
    group leader's command line then no longer carries the mark. A shell
    with an EXIT trap never does that, so every line starts with KEEP_SHELL.
    Under sandbox-exec the leader is sandbox-exec, which execs the shell: the
    same pid, the same command line.
  The measured verify profile's `(allow network* (local ip "localhost:*") ...)`
    let a connect to a public address through (the local end of an outgoing
    socket matched), and its unix-socket rule let names resolve through
    mDNSResponder. Below, binding and accepting are allowed on localhost and
    connecting only to localhost: a connect to a public address fails with
    EPERM, a name does not resolve, and a listener on 127.0.0.1 or ::1 is
    reachable.
  Unix sockets (UNIX_RULES, with and without the network). `(allow network*
    (remote unix-socket) ...)` let a command connect to any unix socket on
    the computer, and some act for whoever connects, outside the sandbox:
    tmux (send-keys types into the operator's shell), a Docker engine, VS
    Code's command-line socket, an ssh-agent. Now a command binds unix
    sockets freely (a bind still needs a write folder) and connects, stream
    or datagram, only under its write folders: `(deny network-outbound
    (remote unix-socket))` then one `(path-prefix "<folder>/")` allow per
    folder. Measured with listeners the probe made: a socket outside every
    write folder gives EPERM, stream and datagram, under both profiles; one
    in a write folder connects, and one in a folder that is not a write
    folder of this profile does not; a path through a symlink (/tmp for
    /private/tmp) matches its real path; socketpair() works. The network
    profile adds only MDNS_SOCKET (LOOKUP_RULE), the one socket name lookups
    need (not tried: no test may reach the network). Without the network it
    stays refused, so names do not resolve. No other system socket is
    allowed: this repository's suite passes inside the profile without one.
  When the editor registry cannot be read (factory_store.editor_ports()
    None), ALL_LOCAL_TCP, `(deny network-outbound (remote tcp "localhost:*"))`,
    closes every TCP port on this computer: 127.0.0.1, ::1, "localhost" and
    ::ffff:127.0.0.1 all gave EPERM, on any port, with and without the
    network.
  pty.openpty() needs a write of /dev/ptmx and of the /dev/ttys* device it
    hands out. `(allow pseudo-tty)` changes nothing under (allow default).
    No narrower rule names only the pty a command opened, so a command can
    also write to the operator's open terminals. Known limit: it can read
    them too, and that comes from (allow default), not from this rule, which
    adds only writes. It cannot push input into one (TIOCSTI needs the tty
    to be its controlling terminal, and a command runs in a session of its
    own).
  `(allow default)` leaves mach services open, and some write outside the
    sandbox for the caller: `defaults write` wrote a plist under
    ~/Library/Preferences through cfprefsd, `pbcopy` reached the pasteboard,
    `diskutil` reached DiskArbitration, and an Apple event to Finder had no
    answer in 15 seconds (it waited, perhaps on the operator's consent). DENY_RULES closes these: with them
    `defaults write` fails ("Could not write domain"), `pbcopy` and
    `diskutil list` fail, `open` fails (error -54), and the Apple event fails
    at once (-600). job-creation (asking launchd to start a job, which would
    run unconfined) is denied too. hdiutil create outside the write folders
    already failed.
  launchctl (measured by the coordinator on 2026-12-21, sp5-measure/
    launchd-2026-12-21.md): under these rules `setenv`, `bootstrap`,
    `submit`, `kill`, `kickstart -k` and `bootout` were refused, but
    `launchctl disable` worked (a disabled job keeps running, and cannot be
    started again once it is next unloaded). Seven rules on mach services,
    privileges and notifications did not stop it. LAUNCHCTL_RULE, `(deny
    process-exec (literal "/bin/launchctl"))`, does: the shell reports
    "Operation not permitted" (126), and a copy of the binary elsewhere is
    killed by the system (137). Known limit: a program that speaks to
    launchd itself, without launchctl, is not stopped by this rule.
    `shortcuts list` printed the operator's shortcuts; with
    com.apple.siri.VoiceShortcuts.xpc denied it fails ("Couldn't communicate
    with a helper application"). Denying com.apple.siriactionsd does not.
  A command could signal any of the operator's processes (`kill -0` of a
    process started outside the sandbox succeeded; `kill -STOP $PPID` would
    freeze the tick, which holds the tick lock and the machine's run slot).
    `(deny signal (target others))` changes nothing. `(deny signal)` then
    `(allow signal (target same-sandbox))` refuses both ("Operation not
    permitted") while a command still signals itself and its own children,
    and `run`, outside the sandbox, still ends the group.
  The backlog editor (server.py) answers a request from this computer, so a
    command could drive it. Every port in factory_store.editor_ports() (the
    default and every editor that noted its port) is closed with
    `(deny network-outbound (remote tcp "localhost:<port>") ...)`, after the
    allow rules so it wins. Measured with a listener on 127.0.0.1 and ::1 on
    one port: 127.0.0.1, ::1, "localhost" and ::ffff:127.0.0.1 are all
    refused (EPERM) and another local port stays reachable, with the network
    rules in place and with the network allowed alike.
  A sandbox cannot run a setuid program (ps), and sandbox-exec inside
    sandbox-exec fails with "sandbox_apply: Operation not permitted".

A process a command leaves behind that started a session of its own
(setsid) is not in the command's process group, so `run` does not end it.
The stages end it afterwards, best effort (end_left_behind): every command
runs with its pass's or attempt's own HOME and TMPDIR, paths under a fresh
token nothing else uses, and a process whose start-up environment holds one
of them is ended (as is a build run's, by BACKLOG_FACTORY_RUN), and so is a
sandboxed one whose environment the kernel does not show (macOS's platform
programs, and others it protects: hardened browsers' helpers, measured on
2026-12-22) whose working folder is in the pass's folders and that is an
orphan or the child of one ended. The arguments are held to the work and
temporary roots (left_problem). Known limits: a process that replaced its
own environment when it started a new program is not found that way, and
until it is ended it lives on, inside its sandbox, with write access only
to the write folders of its own profile; it holds no descriptor to the log
(`run` reads a pipe and closes it).
That is why a write folder is never a path an earlier profile could name
(factory_workspace.make and new_pass), why profile() and command_env() refuse a
write folder that is a link, and why profile's `confine` exists: such a
process can make names in the folders it could write (a link at its old
TMPDIR, say), so a later profile never lists, resolves or tests anything
under the work root or the temporary root. It closes each root to reading
and opens only its own write folders, with file-read-metadata on each
folder between a root and a write folder. Measured on 2026-12-22: with
those lookup rules a command starts in its checkout, cd's to its HOME and
TMPDIR, and `pwd -P`, os.getcwd(), os.path.realpath, `git status`,
/usr/bin/env and a unix socket in TMPDIR all work; with the rule on the
roots alone, `cd "$HOME"` fails ("Not a directory"). Listing a root, or
reading a sibling that appears after the profile was written, a link there
or a socket there, is refused. A message about a path a profile cannot
hold names what it was, never the path: it can reach a row's lastError.

profile's `home` closes the account's home folder the same way: a deny on
it, file-read-metadata on it and each folder between it and what stays
readable (the folders open_list opens, the roots and the write folders),
and a read allow on the opened folders. Measured on 2026-12-22 with a
stand-in home holding the work root: `pwd -P`, `cd "$HOME"`, `cd "$TMPDIR"`,
os.getcwd(), os.path.realpath, `git status`, /usr/bin/env and a tool on PATH
in an opened folder all work; reading a file in the home folder, listing
it, listing the work root, and reading a hidden path inside an opened folder
are refused. Without the metadata rule on the home folder itself, `cd
"$HOME"` fails. Under the real home folder closed (only ~/.local opened from
PATH), `python3 -m venv`, `python3 -m pip --version`, `node -v`, `npm -v`,
`git --version`, `cc --version` and `xcrun --find clang` gave the same
result as without the rule. With /private/tmp and the account's own
temporary folder closed too (shared_temp, profile's `closed`), measured the
same day, these and compiling a one-line C file still gave the same
result, but Apple's shims (/usr/bin/git, /usr/bin/python3, cc, xcrun)
printed two "couldn't create cache file '<user temp>/xcrun_db-...'" lines
on stderr at every start, which breaks a command that compares its stderr
or captures 2>&1. With the cache readable (temp_caches, profile's
`caches`) /usr/bin/git --version and /usr/bin/python3 -c pass print
nothing on stderr, and listing the folder is still refused.

A program on PATH reached through a link into a folder the profile keeps
closed (a uv tool's or pipx's link in ~/.local/bin, whose target is under
~/.local/share or ~/.local/pipx; a PATH folder that is itself a link, such
as Nix's XDG profile) is not seen by the shell, which goes on to the next
match on PATH, and says "command not found" (127) when there is none.
closed_programs finds the match the shell would run before a run, outside
the sandbox, and the stages' prepare refuse the tick when it cannot run,
naming the folders to add to workspace.read.

Known limit, measured on 2026-12-22: a command can read the start-up
environment of the operator's other processes (the KERN_PROCARGS2 sysctl;
the kernel hides only protected programs'). None of `(deny process-info*
(target others))`, `(deny process-info-pidinfo)` (with or without `(target
others)`), the other process-info-* operations, `(deny sysctl-read ...)` on
kern.procargs2 by name, prefix or regex, `(deny sysctl-read)` or `(deny
sysctl*)` stopped the read with a shell, python3, git and node still
running: `(deny process-info*)` and `(deny process-info-pidinfo)` stop
every program from starting, and the sysctl rules leave the read working
(the last two break node).
"""
from __future__ import annotations

import ctypes
import os
import re
import secrets
import selectors
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import threading
import time
import unicodedata
from pathlib import Path

import compat
import factory_store as store

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
SANDBOX_CHECK = "(version 1)(allow default)"
SANDBOX_CHECK_SECONDS = 10
MAX_LOG_BYTES = 50 * 1024 * 1024    # a command whose output passes this is ended
TAIL_CHARS = 2000                   # the output kept with a command's result
POLL_SECONDS = 1.0                  # how often the wait loop looks
HELD_POLL_SECONDS = 0.2             # the same on Windows, where no pipe wakes it
READ_BYTES = 1024 * 1024            # one read of a command's output pipe
FEED_BYTES = 4 * 1024 * 1024        # read in one pass of the wait loop, at most
DRAIN_BYTES = 1024 * 1024           # read after the shell's exit, at most
KILL_GRACE_SECONDS = 5.0            # SIGTERM to SIGKILL
KEEP_SHELL = "trap : EXIT; "        # keeps the shell as the group leader (see above)
DEFAULT_LANG = "en_US.UTF-8"
# Under the operator's home: never readable by a command (with what the
# config's stages.verify.hide adds).
# A command's kept output can reach a committed record, so its secrets stay out.
HIDDEN = (".ssh", ".aws", ".azure", ".config/gh", ".config/gcloud", ".netrc", ".npmrc",
          ".pypirc", ".git-credentials", ".gnupg", ".docker", ".kube", ".claude",
          "Library/Keychains",
          # Tokens of toolchains whose folders PATH opens (open_list), and
          # shell and REPL histories.
          # A tool whose folder also holds its program has only its token file
          # here (Pulumi's and flyctl's installers put their CLIs in ~/.pulumi/bin
          # and ~/.fly/bin); OrbStack's ~/.orbstack/bin only reaches its engine's
          # socket, which no command may connect to.
          ".config/git/credentials", ".config/op", ".cargo/credentials",
          ".cargo/credentials.toml", ".gem/credentials", ".composer/auth.json",
          ".pulumi/credentials.json", ".fly/config.yml", ".orbstack",
          ".terraform.d/credentials.tfrc.json", ".vault-token", ".local/share/atuin",
          ".bash_history", ".zsh_history", ".zsh_sessions", ".python_history",
          ".node_repl_history",
          # uv's index credentials (uv auth login: credentials/credentials.toml
          # and its lock, measured with uv 0.11.3); its tools and pythons sit
          # beside them in ~/.local/share/uv.
          ".local/share/uv/credentials",
          # poetry's plain-text repository passwords and tokens (when its
          # keyring is off), in each folder it keeps its config in: macOS's
          # (platformdirs, older and newer) and the XDG one. Its installer
          # puts poetry's venv beside the first.
          "Library/Application Support/pypoetry/auth.toml",
          "Library/Preferences/pypoetry/auth.toml", ".config/pypoetry/auth.toml")
MDNS_SOCKET = "/private/var/run/mDNSResponder"
# Without the network: TCP and UDP to this computer only.
NETWORK_RULES = (
    "(deny network*)",
    '(allow network-bind network-inbound (local ip "localhost:*"))',
    '(allow network-outbound (remote ip "localhost:*"))',
)
# With and without the network: a command makes unix sockets freely but
# connects only to those under its write folders (profile adds one allow per
# folder). The network adds MDNS_SOCKET, which name lookups need.
UNIX_RULES = (
    "(allow network* (local unix-socket))",
    "(deny network-outbound (remote unix-socket))",
)
LOOKUP_RULE = f'(allow network-outbound (remote unix-socket (path-literal "{MDNS_SOCKET}")))'
ALL_LOCAL_TCP = '(deny network-outbound (remote tcp "localhost:*"))'
DEVICES = ('(literal "/dev/null") (literal "/dev/tty") (literal "/dev/dtracehelper") '
           '(literal "/dev/ptmx") (regex #"^/dev/ttys[0-9]+$") (regex #"^/dev/fd/")')
KEYCHAIN_RULE = ('(deny mach-lookup (global-name "com.apple.SecurityServer") '
                 '(global-name "com.apple.securityd") (global-name "com.apple.secd"))')
LAUNCHCTL_RULE = '(deny process-exec (literal "/bin/launchctl"))'
# The ways out through other processes (see above), each accepted by
# sandbox-exec on this macOS.
DENY_RULES = (
    "(deny job-creation)",
    "(deny lsopen)",
    "(deny appleevent-send)",
    '(deny mach-lookup (global-name "com.apple.cfprefsd.agent") '
    '(global-name "com.apple.cfprefsd.daemon") (global-name "com.apple.pasteboard.1") '
    '(global-name "com.apple.DiskArbitration.diskarbitrationd") '
    '(global-name "com.apple.siri.VoiceShortcuts.xpc"))',
    LAUNCHCTL_RULE,
    "(deny signal)",
    "(allow signal (target same-sandbox))",
)
# macOS's own folders in a home folder, and the shared ones of the XDG
# layout. A tool folder on PATH inside one of them opens only its parent (or
# itself), never the whole folder. Compared by _folded: the volume does not
# care about case (measured: ~/documents/x/bin was ~/Documents/x/bin).
STANDARD_FOLDERS = ("Applications", "Desktop", "Documents", "Downloads", "Library", "Movies",
                    "Music", "Pictures", "Public", "Sites", ".cache", ".config", ".local")
# Folders that hold other programs' data, or the shared folders above them:
# never opened whole from PATH (open_list), never named by the preflight
# (closed_programs), and refused in workspace.read (read_problem). The
# tool's own folder inside one is what is opened or named.
TOO_WIDE = (".local", ".local/share", ".local/state", ".config", ".cache", "Library",
            "Library/Application Support", "Library/Caches", "Library/Containers",
            "Library/Group Containers", "Library/Preferences")
# The roots of TOO_WIDE where a vendor's folder is its config folder too
# (platformdirs' user_config_dir on macOS is in Application Support, and was
# in Preferences; XDG's is ~/.config/<vendor>), so it can hold the tool's
# settings and credentials: the preflight names the folder one level below
# the vendor's on the way to the program (poetry's and PDM's installers:
# <vendor>/venv), and the vendor's own only when the program sits right in
# it, saying so (closed_program_text). The data and cache roots are not
# config folders by their layout; a token kept there is hidden by name
# (uv's credentials).
CONFIG_ROOTS = ("Library/Application Support", "Library/Preferences", ".config")
# A folder opened with another it needs: cargo's binaries run rustup's toolchains.
COMPANIONS = {".cargo": (".rustup",)}
DARWIN_USER_TEMP_DIR = 65537        # confstr name (sys/unistd.h); os.confstr_names lacks it
# Files in the account's temporary folder a command may read though the
# folder is closed: Apple's tool shims (/usr/bin/git, /usr/bin/python3, cc)
# read their cache there, and print two error lines at every start when
# they cannot (measured on 2026-12-22; see shared_temp).
TEMP_CACHES = ("xcrun_db",)
# Characters a path may hold to be written into a profile's regex: every
# other one keeps the folder open (shared_temp) rather than risk a pattern
# that matches more than the path.
REGEX_PLAIN = re.compile(r"[A-Za-z0-9/_.+-]+")
# The first word of a command line that the preflight (closed_programs)
# leaves alone: the shell's keywords and builtins, whose meaning is the
# shell's, not a program's on PATH.
SHELL_WORDS = frozenset(
    "! { } [ [[ ]] . : alias bg bind break builtin caller case cd command compgen complete "
    "continue declare dirs disown do done echo elif else enable esac eval exec exit export "
    "false fc fg fi for function getopts hash help history if in jobs kill let local logout "
    "popd printf pushd pwd read readonly return select set shift shopt source suspend test "
    "then time times trap true type typeset ulimit umask unalias unset until wait "
    "while".split())
PROGRAM_WORD = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+@-]*")


class TimedOut(Exception):
    """Raised by a code stage whose own time limit has passed. The engine
    records it as `timeout`, a failed attempt."""


def _safe(real, what) -> str:
    """`real` when a profile string can hold it, else ValueError naming
    `what`, never the path: the message can reach a row's lastError, and a
    path there could carry an account name."""
    if any(c in '"\\' or unicodedata.category(c) == "Cc" for c in real):
        raise ValueError(f"a sandbox profile cannot name {what}: its path holds a double "
                         "quote, a backslash or a control character")
    return real


def _real(path, what="a hidden path") -> str:
    """`path` made real, for a profile (_safe)."""
    return _safe(os.path.realpath(os.fspath(path)), what)


def _inside_lexically(path, root) -> tuple | None:
    """The parts of `path` below `root`, compared as written (no link is
    resolved), or None when `path` is not under `root`. () for `root`."""
    path, root = Path(os.path.abspath(os.fspath(path))), Path(os.path.abspath(os.fspath(root)))
    try:
        return path.relative_to(root).parts
    except ValueError:
        return None


def folder_problem(path) -> str | None:
    """None when `path` is, by os.lstat, a real folder owned by this user,
    else why not. A link is never followed: a command can replace one of its
    own write folders with a link, and a profile or an environment built
    from that path would then hand it the link's target."""
    try:
        st = os.lstat(os.fspath(path))
    except FileNotFoundError:
        return "it does not exist"
    except OSError as e:
        return e.strerror or str(e)
    if compat.links(st):
        return "it is a link"
    if not stat.S_ISDIR(st.st_mode):
        return "it is not a folder"
    if st.st_uid != compat.uid():
        return "it is not this user's"
    return None


def _write_folder(path) -> str:
    """`path` made real for a profile, after folder_problem found nothing
    wrong with it (else ValueError, without the path)."""
    problem = folder_problem(path)
    if problem is not None:
        raise ValueError(f"a write folder must be a real folder of this user's ({problem})")
    return _real(path, "a write folder")


def _confined_folder(path, root, real_root) -> tuple:
    """(the real path of `path`, the real paths of the folders between
    `real_root` and it) for a write folder under a confined root, without
    resolving anything under the root: each part below it is checked by
    os.lstat to be a real folder of this user's (never a link), and the real
    path is the root's real path with those parts added. A process a command
    left behind may have made a name there; nothing it made is followed."""
    parts = _inside_lexically(path, root)
    between, walk = [], real_root
    for n, part in enumerate(parts):
        walk = os.path.join(walk, part)
        lexical = os.path.join(os.path.abspath(os.fspath(root)), *parts[:n + 1])
        problem = folder_problem(lexical)
        if problem is not None:
            raise ValueError(f"a write folder must be a real folder of this user's, and so "
                             f"must every folder above it in the work or temporary root "
                             f"({problem})")
        if n < len(parts) - 1:
            between.append(_safe(walk, "a work folder"))
    return _safe(walk, "a write folder"), between


def _folded(text) -> str:
    """`text` as the file system compares names (factory_store.fold_name)."""
    return store.fold_name(text)


WIDE_FOLDED = frozenset(_folded(x) for x in TOO_WIDE)
STANDARD_FOLDED = frozenset(_folded(x) for x in STANDARD_FOLDERS)
CONFIG_FOLDED = frozenset(_folded(x) for x in CONFIG_ROOTS)


def _between(top, path) -> list:
    """The folders strictly between `top` and `path` (`path` under `top`),
    joined from `top` and `path`'s own parts: nothing is resolved."""
    out, walk = [], top
    for part in (_inside_lexically(path, top) or ())[:-1]:
        walk = os.path.join(walk, part)
        out.append(walk)
    return out


def open_list(home, path, extra=(), keep_out=()) -> list:
    """The folders under `home` a command may read when the home folder is
    closed (profile's `home`), from the `path` it will get (a PATH string)
    and `extra` (the config's workspace.read, each ~/...). Pure: no folder
    is listed, resolved or tested; every path is compared as written, names
    folded (_folded), as the volume compares them.

    For each absolute entry of `path` lexically under `home`, the first of
    these that is kept and not too wide (the home folder, one of
    STANDARD_FOLDERS, one of TOO_WIDE: ~/Library/Application Support and
    the other data roots are never opened whole): the child of `home` that
    holds it; the entry's parent; the entry itself. An entry that is itself
    too wide opens nothing. With ~/.cargo comes ~/.rustup
    (COMPANIONS). Then each ~/... entry of `extra` (not `home` itself). A
    folder equal to, inside or above a path of `keep_out` (the main
    repository's root, the work root, the temporary root) is not kept:
    those have rules of their own, and a folder above the repository would
    open it. Sorted, each once."""
    home = os.path.abspath(os.fspath(home))
    folded_keep = [_folded(os.path.abspath(os.fspath(x))) for x in keep_out]

    def wide(parts):
        return (not parts or _folded("/".join(parts)) in WIDE_FOLDED
                or (len(parts) == 1 and _folded(parts[0]) in STANDARD_FOLDED))

    def kept(folder):
        folder = _folded(folder)
        return not any(_inside_lexically(folder, x) is not None
                       or _inside_lexically(x, folder) is not None for x in folded_keep)

    found = []
    for entry in path.split(os.pathsep):
        if not os.path.isabs(entry):
            continue
        parts = _inside_lexically(entry, home)
        if wide(parts):
            continue                    # the home folder, a standard folder, a data root
        tries = [p for p in (parts[:1], parts[:-1], parts) if not wide(p)]
        chosen = next((p for p in tries if kept(os.path.join(home, *p))), None)
        if chosen is not None:
            found.append(os.path.join(home, *chosen))
            if len(chosen) == 1:
                found += [os.path.join(home, x) for x in COMPANIONS.get(parts[0], ())]
    for entry in extra:
        if entry.startswith("~/") and _inside_lexically(os.path.join(home, entry[2:]), home):
            found.append(os.path.abspath(os.path.join(home, entry[2:])))
    return sorted(x for x in set(found) if kept(x))


DENY_WRITE_KINDS = ("literal", "subpath")


def regex_prefix(path) -> str | None:
    """A profile regex matching every path that starts with `path`, or
    None when `path` holds a character outside REGEX_PLAIN: no backslash
    is ever written (a dot and a plus are written as one-character
    classes)."""
    path = os.fspath(path)
    if not REGEX_PLAIN.fullmatch(path):
        return None
    return "^" + path.replace(".", "[.]").replace("+", "[+]")


def short_root(path) -> bool:
    """Whether `path` is too near the top to be a work or temporary root:
    `/`, or a folder with fewer than two parts below it (/private, /Users),
    as written."""
    return len(Path(os.path.abspath(os.fspath(path))).parts) < 3


def profile(write_dirs, hide, network=False, closed_ports=None, confine=(), home=None,
            home_open=(), deny_write=(), closed=(), caches=()) -> str:
    """The sandbox-exec profile for a command: writes only under
    `write_dirs` (and a few devices), no reads of `hide`, the keychain
    services and the other ways out above out of reach, no signal to a
    process outside the sandbox, no TCP or UDP but this computer's unless
    `network`, no unix socket but those under `write_dirs` (and, with
    `network`, the name lookups' MDNS_SOCKET), and no connection to a port
    in `closed_ports` on this computer in any case. A hidden path that is a
    file is a literal, anything else (a folder, or a path that does not
    exist yet) a subpath. A write folder that is not a real folder owned by
    this user (a link, say) raises ValueError, never followed. `closed_ports`
    None means factory_store.editor_ports(), every editor's; when that is
    None too (the registry cannot be read) every TCP port on this computer
    is closed.

    `confine` names roots (the work root and the temporary root) no part of
    which a command may read but its own write folders: `(deny file-read*
    (subpath <root>))` for each, then `(allow file-read-metadata (literal
    ...))` on each root and on each folder between a root and a write folder
    (what a path lookup needs, measured: no listing, no read of a file
    there), then `(allow file-read* (subpath <write folder>))`. Nothing found
    under a root is listed, resolved or tested: a write folder there is made
    real from the root's real path and its own parts, each checked by
    os.lstat (_confined_folder), and a hidden path under a root is left out
    (the root's rule covers it). The hidden paths come after, so they win.

    `home` (the account's home folder) closes it to reading: `(deny
    file-read* (subpath <home>))`, then `(allow file-read-metadata (literal
    ...))` on the home folder and on each folder between it and anything
    opened below (an entry of `home_open`, a root, a write folder), then
    `(allow file-read* (subpath ...))` for `home_open` (open_list), each
    made real from the home folder's real path and its own parts (nothing
    under the home folder is resolved; an entry outside it, the home folder
    itself, or one in a root is left out). The confine rules, the write
    folders' read rule and the hidden paths follow, in that order, so a
    hidden path inside an opened folder stays hidden and a command's own
    folders stay readable when a root is in the home folder.

    `closed` names more folders closed to reading the same way, with
    nothing opened in them (shared_temp: /private/tmp and the account's own
    temporary folder, which hold other programs' files): `(deny file-read*
    (subpath ...))`, then file-read-metadata on each and on each folder
    between one and a root, a write folder or the home folder inside it,
    right after the write rules, so the home folder's rules, the roots'
    rules and a command's own folders come after them and win inside them.
    `caches` names files there a command may still read, each with every
    name it begins (temp_caches: Apple's tool shims' cache), as `(allow
    file-read* (regex #"^<path>"))` right after the closed rules; one that
    cannot be written as a regex (regex_prefix) raises ValueError.

    `deny_write` names paths under a write folder a command may not write:
    (path, kind) pairs, kind "literal" (a file name: that name only) or
    "subpath" (a folder: it and everything under it), said by the caller
    and never decided by looking, so a path that does not exist yet is
    refused all the same. Each is made real from its write folder's real
    path and its own parts (nothing below the write folder is resolved, so a
    link made there changes nothing), and written as `(deny file-write*
    ...)` right after the write folders' allow. The write folder itself and
    every folder between it and a denied path are denied as literals too:
    measured, renaming an ancestor (`mv .git g`, or the whole checkout into
    another write folder) moves a denied path out from under its rule, and
    renaming it back brings the change in. Writing inside those folders
    stays allowed. A path that is not strictly under a write folder, or a
    kind that is not one of DENY_WRITE_KINDS, raises ValueError.

    A path a profile string cannot hold raises ValueError without the path,
    and so does a root of `confine` that short_root refuses."""
    lines = ["(version 1)", "(allow default)"]
    if not network:
        lines.extend(NETWORK_RULES)
    if any(short_root(r) for r in confine):
        raise ValueError("a work or temporary root must be at least two folders below /")
    roots = [(os.fspath(r), _real(r, "the work or temporary root")) for r in confine]
    real_dirs, between, loose = [], [], []
    for d in write_dirs:
        root = next(((r, real) for r, real in roots if _inside_lexically(d, r) is not None),
                    None)
        if root is None:
            real_dirs.append(_write_folder(d))
            loose.append(real_dirs[-1])     # under no root: its lookups come from home
            continue
        if not _inside_lexically(d, root[0]):
            raise ValueError("a write folder cannot be a whole work or temporary root")
        real, above = _confined_folder(d, *root)
        real_dirs.append(real)
        between.extend(a for a in above if a not in between)
    denied = _denied_writes(list(zip(write_dirs, real_dirs)), deny_write)
    lines.extend(UNIX_RULES)
    if real_dirs:
        lines.append("(allow network-outbound " + " ".join(
            f'(remote unix-socket (path-prefix "{d.rstrip("/")}/"))' for d in real_dirs) + ")")
    if network:
        lines.append(LOOKUP_RULE)
    writes = [f'(subpath "{d}")' for d in real_dirs]
    lines.append("(deny file-write*)")
    lines.append("(allow file-write* " + " ".join(writes + [DEVICES]) + ")")
    if denied:
        lines.append("(deny file-write* " + " ".join(denied) + ")")
    shut = []
    for folder in closed:
        real = _real(folder, "a shared temporary folder")
        if real not in shut:
            shut.append(real)
    if shut:
        lookups = list(shut)
        inside = [real for _r, real in roots] + loose
        if home is not None:
            inside.append(_real(home, "the home folder"))
        for top in shut:
            for x in inside:
                lookups.extend(b for b in _between(top, x) if b not in lookups)
        lines.append("(deny file-read* " + " ".join(f'(subpath "{x}")' for x in shut) + ")")
        lines.append("(allow file-read-metadata " + " ".join(f'(literal "{x}")' for x in lookups)
                     + ")")
    patterns = []
    for cache in caches:
        pattern = regex_prefix(cache)
        if pattern is None:
            raise ValueError("a sandbox profile cannot name a cache: its path holds a character "
                             "a pattern cannot")
        if pattern not in patterns:
            patterns.append(pattern)
    if patterns:
        lines.append("(allow file-read* " + " ".join(f'(regex #"{x}")' for x in patterns) + ")")
    if home is not None:
        real_home = _real(home, "the home folder")
        opened = []
        for d in home_open:
            parts = _inside_lexically(d, home)
            if not parts:
                continue                # outside the home folder, or the home folder itself
            real = _safe(os.path.join(real_home, *parts), "a folder opened in the home folder")
            if real not in opened and not any(_inside_lexically(real, r) is not None
                                              for _r, r in roots):
                opened.append(real)
        lookups = [real_home]
        for x in opened + [real for _r, real in roots] + loose:
            lookups.extend(b for b in _between(real_home, x) if b not in lookups)
        lines.append(f'(deny file-read* (subpath "{real_home}"))')
        lines.append("(allow file-read-metadata " + " ".join(f'(literal "{x}")' for x in lookups)
                     + ")")
        if opened:
            lines.append("(allow file-read* " + " ".join(f'(subpath "{x}")' for x in opened)
                         + ")")
    if roots:
        lines.append("(deny file-read* " + " ".join(f'(subpath "{real}")' for _r, real in roots)
                     + ")")
        lookups = [real for _r, real in roots] + between
        lines.append("(allow file-read-metadata " + " ".join(f'(literal "{x}")' for x in lookups)
                     + ")")
    if (roots or home is not None or shut) and real_dirs:
        lines.append("(allow file-read* " + " ".join(writes) + ")")
    reads = []
    for path in hide:
        if any(_inside_lexically(path, r) is not None for r, _real_root in roots):
            continue                    # never resolved: the root's rule covers it
        real = _real(path)
        reads.append(f'(literal "{real}")' if os.path.isfile(real) else f'(subpath "{real}")')
    if reads:
        lines.append("(deny file-read* " + " ".join(reads) + ")")
    lines.append(KEYCHAIN_RULE)
    lines.extend(DENY_RULES)
    ports = store.editor_ports() if closed_ports is None else closed_ports
    if ports is None:                   # the registry cannot be read: every port
        lines.append(ALL_LOCAL_TCP)
        return "\n".join(lines) + "\n"
    closed = []
    for port in ports:
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise ValueError(f"not a port: {port!r}")
        closed.append(f'(remote tcp "localhost:{port}")')
    if closed:
        lines.append("(deny network-outbound " + " ".join(closed) + ")")
    return "\n".join(lines) + "\n"


def _denied_writes(folders, deny_write) -> list:
    """profile's `deny_write` as filters, from [(write folder as given, its
    real path)]: for each entry, the write folder and each folder between
    it and the path as literals, then the path as its kind. In order, each
    once."""
    out = []

    def add(item):
        if item not in out:
            out.append(item)

    for entry in deny_write:
        if not (isinstance(entry, (tuple, list)) and len(entry) == 2):
            raise ValueError("a denied write is a (path, kind) pair")
        path, kind = entry
        if kind not in DENY_WRITE_KINDS:
            raise ValueError(f"a denied write's kind is one of {', '.join(DENY_WRITE_KINDS)}")
        for given, real in folders:
            parts = _inside_lexically(path, given)
            if parts:
                break
        else:
            raise ValueError("a denied write must be strictly under a write folder")
        if any(part in (".", "..") for part in parts):
            raise ValueError("a denied write must be a plain path under its write folder")
        walk = real
        add(f'(literal "{real}")')
        for part in parts[:-1]:
            walk = os.path.join(walk, part)
            add(f'(literal "{_safe(walk, "a denied write")}")')
        add(f'({kind} "{_safe(os.path.join(walk, parts[-1]), "a denied write")}")')
    return out


def _user_temp():
    """The account's own temporary folder, made real, or None when it
    cannot be found or a profile's regex cannot name it (regex_prefix)."""
    try:
        mine = os.confstr(DARWIN_USER_TEMP_DIR)
    except (OSError, ValueError):
        return None
    if not (mine and os.path.isabs(mine)):
        return None
    mine = os.path.realpath(mine)
    return mine if regex_prefix(mine) is not None else None


def shared_temp() -> list:
    """The shared temporary folders a profile closes (profile's `closed`):
    /private/tmp and the account's own temporary folder
    (confstr(_CS_DARWIN_USER_TEMP_DIR), /private/var/folders/.../T), each
    made real. The second is left out (open) when it cannot be found, or
    when its path holds a character a profile's regex cannot (regex_prefix):
    closed without its cache (temp_caches), Apple's /usr/bin/git and
    /usr/bin/python3 print two "couldn't create cache file" lines at every
    start, which a command comparing its output would fail on. A command's
    TMPDIR is its own folder under the temporary root, which keeps its own
    rules."""
    mine = _user_temp()
    return ["/private/tmp"] + ([mine] if mine is not None else [])


def temp_caches() -> list:
    """Profile's `caches`: TEMP_CACHES in the account's own temporary
    folder, when shared_temp closes it. Measured on 2026-12-22: with
    `(allow file-read* (regex #"^<user temp>/xcrun_db"))` after the closed
    rules, /usr/bin/git --version and /usr/bin/python3 print nothing on
    stderr, and the folder still cannot be listed."""
    mine = _user_temp()
    return [os.path.join(mine, name) for name in TEMP_CACHES] if mine is not None else []


def hide_problem(entry) -> str | None:
    """Why `entry` of stages.verify.hide cannot be used, or None: the one
    rule, which the config (factory_store) and hidden both apply. It must be
    `~`, `~/...` or absolute (anything else would be read against whatever
    folder the launcher runs in) and hold nothing a profile string cannot (a
    double quote, a backslash, a control character): an entry the config
    accepted and the profile could not hold made every verify pass fail.
    The reason never names the entry."""
    if not isinstance(entry, str):
        return "must be a string"
    if not (entry == "~" or entry.startswith(("~/", "/")) or os.path.isabs(entry)):
        return "must be ~/..., or absolute"
    if any(c in '"\\' or unicodedata.category(c) == "Cc" for c in entry):
        return "must not hold a double quote, a backslash or a control character"
    return None


def hidden(home, extra=()) -> list:
    """The paths a command may not read: HIDDEN under `home`, then `extra`,
    with a leading ~/ expanded against `home`. An extra entry hide_problem
    refuses raises ValueError."""
    home = os.fspath(home)
    out = [os.path.join(home, rel) for rel in HIDDEN]
    for entry in extra:
        problem = hide_problem(entry)
        if problem is not None:
            raise ValueError(f"a hidden path {problem}: {entry!r}")
        if entry == "~":
            out.append(home)
        elif entry.startswith("~/"):
            out.append(os.path.join(home, entry[2:]))
        else:
            out.append(entry)
    return out


def read_problem(entry, home, hide=()) -> str | None:
    """Why `entry` of the config's workspace.read cannot be opened to a
    command, or None. It must be written from the home folder (~/..., read
    against `home`): an absolute path would name the account in a committed
    config, and fail the check on every other computer. It must be plain
    (no empty, "." or ".." part), hold nothing a profile string cannot (a
    double quote, a backslash, a control character), not be `home` itself,
    and be neither in nor above a hidden path (HIDDEN, then `hide`; an entry
    of `hide` that hidden refuses is skipped: its own check reports it),
    both compared as the volume compares names (_folded: ~/.SSH is ~/.ssh).
    The reason never names the entry, and names a hidden path only as
    ~/..."""
    home = os.path.abspath(os.fspath(home))
    if entry == "~" or (entry.startswith("~/") and not entry[2:].strip("/")):
        return "cannot be the home folder itself"
    if os.path.isabs(entry):
        return "must be written from the home folder, as ~/..., so the config names no account"
    if not entry.startswith("~/"):
        return "must be ~/..."
    path, rest = os.path.join(home, entry[2:]), entry[2:]
    if any(c in '"\\' or unicodedata.category(c) == "Cc" for c in entry):
        return "must not hold a double quote, a backslash or a control character"
    if any(part in ("", ".", "..") for part in rest.rstrip("/").split("/")):
        return "must be a plain path, with no empty, . or .. part"
    parts = _inside_lexically(path, home)
    if parts is None:
        return "must be inside the home folder"
    if not parts:
        return "cannot be the home folder itself"
    if _folded("/".join(parts)) in WIDE_FOLDED:
        return ("is too wide: it holds other programs' data; name the tool's own folder inside "
                f"it, such as ~/{'/'.join(parts)}/<tool>")
    secret = [os.path.join(home, rel) for rel in HIDDEN]
    for extra in hide:
        try:
            secret.extend(hidden(home, [extra])[len(HIDDEN):])
        except ValueError:
            continue
    folded = _folded(path)
    for x in secret:
        if _inside_lexically(folded, _folded(x)) is not None:
            return f"cannot be in {_named(x, home)}"
        if _inside_lexically(_folded(x), folded) is not None:
            return (f"cannot be above {_named(x, home)} (a folder inside it "
                    "that holds no hidden path can be)")
    return None


def _named(path, home) -> str:
    """A hidden path for a message: ~/... under `home`, else only that it is
    one the config hides (an absolute path could name the account)."""
    parts = _inside_lexically(path, home)
    if parts:
        return "the hidden path ~/" + "/".join(parts)
    return "a hidden path of stages.verify.hide"


def program_of(line) -> str | None:
    """The program a command line starts, for closed_programs: its first
    word (shlex.split, comments dropped), or None when the line does not
    parse, is empty, starts with a shell keyword or builtin (SHELL_WORDS),
    sets variables first (NAME=value), or starts with anything but a plain
    name (a path, a subshell, a redirection). Not a shell: a line it cannot
    read is left to run as it is."""
    try:
        words = shlex.split(line, comments=True)
    except ValueError:
        return None
    if not words or words[0] in SHELL_WORDS or not PROGRAM_WORD.fullmatch(words[0]):
        return None
    return words[0]


def _in_any(path, folded) -> bool:
    """Whether `path` is equal to or inside one of `folded` (paths already
    _folded), compared as the volume compares names."""
    path = _folded(os.path.abspath(path))
    return any(_inside_lexically(path, x) is not None for x in folded)


def _candidates(name, path):
    """Each file named `name` in an absolute entry of `path`, in order, that
    the launcher sees as an executable file (links followed)."""
    for entry in path.split(os.pathsep):
        if os.path.isabs(entry):
            found = os.path.join(entry, name)
            if os.path.isfile(found) and os.access(found, os.X_OK):
                yield os.path.abspath(found)


def _shown(path, homes) -> str:
    """`path` for a message: ~/... under the home folder (as written), else
    as it is; only its last part when it holds a quote, a backslash or a
    control character."""
    for h in homes:
        if _inside_lexically(_folded(path), _folded(h)) is not None:
            path = "~/" + "/".join(Path(path).parts[len(Path(h).parts):])
            break
    if any(c in '"\\' or unicodedata.category(c) == "Cc" for c in path):
        return os.path.basename(path)
    return path


def closed_programs(lines, *, home, path, home_open, hide=(), keep_out=(), closed=()) -> list:
    """The programs of `lines` (command lines) that a profile closing `home`
    (and `closed`, shared_temp) would not let run, each once, in line
    order, as [{"program": its bare name, "match": the file the sandboxed
    shell would end up trying (~/... under the home folder), "folders":
    the ~/... folders to add to workspace.read, or [] when no such folder
    can open it}]. The preflight of the build's and verify's prepare (run
    by the launcher, outside any sandbox), and of factory doctor.

    A program is found as the sandboxed shell finds it (measured on
    2026-12-22 under the profile, ShellWalkTest): /bin/sh walks the PATH
    string `path` in order and skips a match it cannot see, so a program
    installed twice runs from the next copy; it stops at the first match it
    can see, and that one must run: an interpreter line (#!) whose
    interpreter is closed makes the shell fail on it (126, or it reads the
    file as its own script). An interpreter given as `/usr/bin/env NAME`
    stops at NAME's first match, closed or not (env's own search: 126); an
    env option that changes the search (-i, -P) or that is not known means
    the preflight cannot tell, and does not refuse (a false pass costs an
    attempt, a false refusal stops a project that works). So a program is
    refused when no match can be seen (named by its first match), or when
    the match the shell would run has a closed interpreter.

    A match is seen when every link on the way to it can be read where it
    sits and the file it ends at is open. The way is resolved as the kernel
    resolves it (fix round 4, measured): part by part, a link in a folder on
    the way as well as the file's own, a relative target joined to the
    link's folder as resolved so far (so ~/lbin/x -> ../lib/x, with ~/lbin
    a link out of the home folder, is never ~/lib/x). Reading a link needs
    file-read-metadata on the link itself: it is readable in an opened
    folder or on a path the profile lets be looked up (the home folder and
    the folders between it and what is opened); a folder passed through
    needs nothing. Seatbelt does not resolve a filter's path, so a PATH
    folder that is a link opens only the link (open_list), never its target.

    Seen or closed: a path in `keep_out` (the work root, the temporary root,
    the main repository) is never followed or read, and a program that
    reaches one is skipped; a path in `hide` (factory_exec.hidden's absolute
    paths, as written and made real) is closed, and nothing past it is
    looked at; one under `home` is closed unless it is in a folder of
    `home_open` (open_list's, for the same `path`); one in `closed` and not
    so opened is closed; anything else is seen. Names are compared folded
    (_folded), the home folder as written and as its real path.

    Metadata only, but for an interpreter line: the first 256 bytes of a
    file that is neither hidden nor in `keep_out`, read when they start with
    #!. No folder is listed, no process started.

    Each closed path needs the first folder above it, from the home folder
    down, that is neither too wide (TOO_WIDE, a standard folder, the home
    folder) nor refused by read_problem (with `hide`), nor in or above a
    path of `keep_out` or a hidden path's real path; under one of
    CONFIG_ROOTS the vendor's folder is passed over for the one below it
    on the way, when there is one: for a uv tool, ~/.local/share/uv/tools
    and ~/.local/share/uv/python (uv's credentials are hidden, so never
    ~/.local/share/uv whole); for poetry's installer, ~/Library/Application
    Support/pypoetry/venv; for Nix's XDG profile, ~/.local/state/nix. A link
    with no such folder above it (one right in the home folder) is named
    itself: opening it lets it be read, never its target. A closed path
    with no such folder (a hidden one, one outside the home folder) leaves
    "folders" empty. Every folder named exists: it is above, or is, a path
    met on the way."""
    home = os.path.abspath(os.fspath(home))
    homes = [home] + ([os.path.realpath(home)] if os.path.realpath(home) != home else [])
    opened = [_folded(os.path.abspath(os.fspath(x))) for x in home_open]
    secret = []
    for x in hide:
        for form in (os.path.abspath(os.fspath(x)), os.path.realpath(os.fspath(x))):
            if _folded(form) not in secret:
                secret.append(_folded(form))
    keep = [_folded(os.path.abspath(os.fspath(x))) for x in keep_out]
    shut = [_folded(os.path.abspath(os.fspath(x))) for x in closed]
    looked = set()                      # what the profile lets be looked up
    for h in homes:
        looked.add(_folded(h))
        for x in list(home_open) + list(keep_out):
            for b in _between(h, os.path.abspath(os.fspath(x))):
                looked.add(_folded(b))

    def below_home(where):
        for h in homes:
            if _inside_lexically(_folded(where), _folded(h)) is not None:
                return Path(where).parts[len(Path(h).parts):]
        return None

    def state(where):
        if _in_any(where, keep):
            return "keep"
        if _in_any(where, secret):
            return "hidden"
        parts = below_home(where)
        if parts is not None:
            return "open" if parts and _in_any(os.path.join(home, *parts), opened) else "closed"
        return "closed" if _in_any(where, shut) else "open"

    def readable_link(where):
        if state(where) == "open":
            return True
        parts = below_home(where)
        written = os.path.join(home, *parts) if parts is not None else where
        return _folded(written) in looked or _folded(where) in looked

    def examine(found):
        """("keep", []) when the way to `found` reaches a kept path, else
        (None, what on it cannot be read: each link that cannot, then the
        file it ends at when that is closed; a hidden path ends the walk)."""
        needs, cur, hops = [], "/", 0
        pending = list(Path(os.path.abspath(found)).parts[1:])
        while pending:
            part = pending.pop(0)
            if part in ("", "."):
                continue
            if part == "..":
                cur = os.path.dirname(cur)
                continue
            at = os.path.join(cur, part)
            kind = state(at)
            if kind == "keep":
                return "keep", []
            if kind == "hidden":
                return None, needs + [at]
            if not os.path.islink(at):
                cur = at
                continue
            hops += 1
            if hops > 40:
                return None, needs      # a loop: the launcher's own look would not find it
            if not readable_link(at):
                needs.append(at)
            try:
                target = os.readlink(at)
            except OSError:
                return None, needs
            if os.path.isabs(target):
                cur = "/"
            pending = [x for x in Path(target).parts if x != "/"] + pending
        if state(cur) != "open":
            needs.append(cur)
        return None, needs

    def env_name(words):
        """The program `/usr/bin/env words...` looks up, or None when that
        cannot be told (see above)."""
        rest = list(words)
        while rest:
            word = rest.pop(0)
            if word in ("-S", "--split-string"):
                continue                # the rest is split as it is here
            if word in ("-u", "--unset", "-C", "--chdir"):
                rest = rest[1:]         # their argument is not the program
                continue
            if word.startswith("-"):
                return None             # -i, -, -P, or one not known: cannot tell
            if "=" in word:
                continue
            return None if "/" in word else word
        return None

    def interpreter(target, depth=0):
        """The closed paths the interpreter line of `target` needs."""
        if depth > 3 or state(target) in ("keep", "hidden"):
            return []
        try:
            with open(target, "rb") as f:
                head = f.read(256)
        except OSError:
            return []
        if not head.startswith(b"#!"):
            return []
        words = head[2:].split(b"\n", 1)[0].decode("utf-8", "replace").split()
        if not words or not os.path.isabs(words[0]):
            return []
        kept, needs = examine(words[0])
        if kept:
            return []
        if os.path.basename(words[0]) != "env":
            return needs + interpreter(os.path.realpath(words[0]), depth + 1)
        name = env_name(words[1:])
        if name is None:
            return needs
        first = next(_candidates(name, path), None)
        if first is None:
            return needs
        kept, more = examine(first)        # env's own search stops here, seen or not
        if kept:
            return needs
        return needs + more + interpreter(os.path.realpath(first), depth + 1)

    def too_wide(parts):
        return (not parts or _folded("/".join(parts)) in WIDE_FOLDED
                or (len(parts) == 1 and _folded(parts[0]) in STANDARD_FOLDED))

    def touches(full, among):
        full = _folded(full)
        return any(_inside_lexically(full, x) is not None or _inside_lexically(x, full) is not None
                   for x in among)

    def folder(where):
        if state(where) == "hidden":
            return None
        parts = below_home(where)
        if not parts:
            return None
        last = len(parts) + (1 if os.path.islink(where) else 0)
        for depth in range(1, last):
            here = parts[:depth]
            if too_wide(here):
                continue
            if (depth >= 2 and _folded("/".join(here[:-1])) in CONFIG_FOLDED
                    and depth + 1 < last):
                continue                # the vendor's config folder: the one below it
            entry = "~/" + "/".join(here)
            forms = [os.path.join(h, *here) for h in homes]
            if read_problem(entry, home, hide) is None and not any(
                    touches(x, keep) or touches(x, secret) for x in forms):
                return entry
        return None

    out, seen = [], set()
    for line in lines:
        name = program_of(line)
        if name is None or name in seen:
            continue
        seen.add(name)
        chosen, first, skipped = None, None, False
        for found in _candidates(name, path):
            kept, needs = examine(found)
            if kept:
                skipped = True
                break
            if not needs:
                chosen = found
                break
            if first is None:
                first = (found, needs)
        if skipped or (chosen is None and first is None):
            continue                    # kept, or not found: it fails as it would have
        if chosen is not None:
            match, needs = chosen, interpreter(os.path.realpath(chosen))
            if not needs:
                continue
        else:
            match, needs = first[0], first[1] + interpreter(os.path.realpath(first[0]))
        folders = []
        for where in needs:
            named = folder(where)
            if named is None:
                folders = []
                break
            if named not in folders:
                folders.append(named)
        out.append({"program": name, "match": _shown(match, homes), "folders": folders})
    return out


def closed_program_text(found) -> str:
    """The refusal for closed_programs' first finding, in one line, naming
    the program by its bare name, the match the shell would try (~/...
    under the home folder) and the folders in the ~/... form. A folder that
    is a vendor's own config folder (_vendor_folder: the program sits right
    in it) is said to be opened whole, for the operator to check first."""
    first = found[0]
    who = f"{first['program']} on PATH ({first['match']})"
    if not first["folders"]:
        return (f"{who} is in a folder no command may read (a hidden path, or one "
                "workspace.read cannot open): install it elsewhere, or take its folder off "
                "PATH")
    def listed(names):
        names = [f'"{x}"' for x in names]
        return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]

    text = (f"{who} is in a folder the sandbox closes: add {listed(first['folders'])} to "
            "workspace.read")
    whole = [x for x in first["folders"] if _vendor_folder(x)]
    if whole:
        text += (f"; that opens {listed(whole)} whole, with the tool's settings: check it "
                 "holds no credentials before adding it")
    return text


def _vendor_folder(entry) -> bool:
    """Whether `entry` (~/...) is a vendor's own folder right in one of
    CONFIG_ROOTS, which is its config folder too."""
    parts = entry[2:].strip("/").split("/") if entry.startswith("~/") else []
    return len(parts) >= 2 and _folded("/".join(parts[:-1])) in CONFIG_FOLDED


def sandbox_problem(run=subprocess.run):
    """None when sandbox-exec applies a profile here, else one line saying
    why not. `run` stands in for subprocess.run in tests."""
    argv = [SANDBOX_EXEC, "-p", SANDBOX_CHECK, "/usr/bin/true"]
    try:
        done = run(argv, capture_output=True, timeout=SANDBOX_CHECK_SECONDS)
    except subprocess.TimeoutExpired:
        return f"sandbox-exec did not finish within {SANDBOX_CHECK_SECONDS} seconds"
    except OSError as e:
        return f"sandbox-exec cannot be started: {e}"
    if done.returncode == 0:
        return None
    err = done.stderr or b""
    if isinstance(err, bytes):
        err = err.decode("utf-8", "replace")
    first = (err.strip().splitlines() or [""])[0].strip()
    return f"sandbox-exec exited {done.returncode}" + (f": {first}" if first else "")


def command_env(work, *, tmp, home) -> dict:
    """The whole environment of a command run for the item whose work folder
    is `work`: PATH (its absolute entries only: an empty or relative entry
    would let a program in the command's own folder win) and LANG from the
    launcher, HOME `home`, and TMPDIR `tmp`.

    Both are required, and both are the folders of one build attempt
    (factory_workspace.make) or one verification pass
    (factory_workspace.new_pass), made under a fresh token: there is no
    default, so no HOME or TMPDIR is ever shared by two of them. Both must
    be real folders owned by this user (folder_problem), else ValueError: a
    link there is never followed. `tmp` is short (<tmp root>/<12 hex>.<token>/t):
    a TMPDIR over about 71 characters breaks multiprocessing and unix
    sockets (an AF_UNIX path holds 104 bytes). `work` is not read; it names
    the item the command runs for."""
    for name, folder in (("HOME", home), ("TMPDIR", tmp)):
        problem = folder_problem(folder)
        if problem is not None:         # no path: the message can reach a row
            raise ValueError(f"{name} must be an existing real folder of this user's "
                             f"({problem})")
    env = {"PATH": command_path(),
           "LANG": os.environ.get("LANG") or DEFAULT_LANG,
           "HOME": str(home), "TMPDIR": str(tmp)}
    if compat.WINDOWS:                  # its own names for the same, and what programs need there
        env.update({name: os.environ[name] for name in WINDOWS_ENV if os.environ.get(name)})
        env.update(USERPROFILE=str(home), TEMP=str(tmp), TMP=str(tmp),
                   APPDATA=os.path.join(home, "AppData", "Roaming"),
                   LOCALAPPDATA=os.path.join(home, "AppData", "Local"))
    return env


def command_path() -> str:
    """The PATH a command gets: the launcher's, its absolute entries only
    (an empty or relative entry would let a program in the command's own
    folder win)."""
    path = os.environ.get("PATH", os.defpath)
    return os.pathsep.join(entry for entry in path.split(os.pathsep)
                           if entry and os.path.isabs(entry))


# What a program on Windows needs besides: where the system and the installed
# programs are. No name of the account's own folder, and nothing else of the
# launcher's environment.
WINDOWS_ENV = ("SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "PROGRAMFILES",
               "PROGRAMFILES(X86)", "PROGRAMW6432", "COMMONPROGRAMFILES", "PROGRAMDATA",
               "ALLUSERSPROFILE", "PUBLIC", "USERNAME", "USERDOMAIN", "COMPUTERNAME", "OS",
               "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS")
NO_BASH = "Git for Windows and its Bash were not found: the commands are written for that shell"


def shell_problem():
    """Why no command line can run on this computer, or None: on Windows the
    commands need the Bash of Git for Windows."""
    return NO_BASH if compat.WINDOWS and compat.git_bash() is None else None


def argv(line: str, mark: str, profile=None) -> list:
    """The argument list `run` starts: a shell, which on Windows is the Bash
    of Git for Windows (OSError without it)."""
    if compat.WINDOWS:
        bash = compat.git_bash()
        if bash is None:
            raise FileNotFoundError(2, NO_BASH)
        return [bash, "-c", line, "sh"]
    out = ["/bin/sh", "-c", KEEP_SHELL + line, "sh", "--session-id", mark]
    if profile is not None:
        out = [SANDBOX_EXEC, "-f", os.fspath(profile)] + out
    return out


def _killpg(pid, sig) -> None:
    try:
        os.killpg(pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def _end(proc) -> None:
    """End the command's whole process group and reap the leader. The
    SIGKILL is sent whatever interrupts the grace (a SIGTERM to the tick,
    say), so a member that ignored SIGTERM never outlives it."""
    try:
        _killpg(proc.pid, signal.SIGTERM)
        try:
            proc.wait(timeout=KILL_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            pass
    finally:
        _killpg(proc.pid, signal.SIGKILL)  # also ends anything that ignored SIGTERM
        proc.wait()


# ------------------------------------------------ what a command leaves ----

CTL_KERN, KERN_ARGMAX, KERN_PROCARGS2 = 1, 8, 49
PROC_UID_ONLY = 4                   # proc_listpids: this uid's processes
PROC_PIDTBSDINFO = 3                # proc_pidinfo: struct proc_bsdinfo
PROC_PIDVNODEPATHINFO = 9           # proc_pidinfo: struct proc_vnodepathinfo (the cwd first)
VNODE_INFO_BYTES = 152              # struct vnode_info, before a vnode_info_path's path
PATH_BYTES = 1024                   # MAXPATHLEN
SZOMB = 5                           # pbi_status of a process that has ended
LEFT_GRACE_SECONDS = 2.0            # SIGTERM to SIGKILL
LEFT_SECONDS = 5.0                  # the whole of end_left_behind, at most
LEFT_POLL_SECONDS = 0.05
PARENT_STEPS = 64                   # how far a leftover's parents are followed
# The variable a build run carries (factory_runner.RUN_ENV: a test keeps the
# two equal; not imported, to keep this module free of the runner), the
# shape of a run id (factory._run_id: <UTC stamp>-<stage>[-<item>]), and the
# shape of the variable's value (run_value: the run id, a dot, 16 random hex
# digits, so a run of another project admitted in the same second for an
# item of the same id never carries it).
RUN_MARK = "BACKLOG_FACTORY_RUN"
RUN_ID = re.compile(r"[0-9]{8}T[0-9]{6}Z(-[A-Za-z0-9]+)+")
RUN_VALUE = re.compile(r"[0-9]{8}T[0-9]{6}Z(-[A-Za-z0-9]+)+\.[0-9a-f]{16}")
RUN_SECRET = re.compile(r"[0-9a-f]{16}")


def run_value(run_id) -> str:
    """RUN_MARK's value for the run `run_id`: <run id>.<16 random hex>."""
    return f"{run_id}.{secrets.token_hex(8)}"


def is_run_value(value, run_id) -> bool:
    """Whether `value` is a run_value of `run_id`."""
    return (isinstance(value, str) and isinstance(run_id, str) and bool(run_id)
            and value.startswith(run_id + ".")
            and RUN_SECRET.fullmatch(value[len(run_id) + 1:]) is not None)


class _BsdInfo(ctypes.Structure):
    """struct proc_bsdinfo (sys/proc_info.h), 136 bytes."""
    _fields_ = [("flags", ctypes.c_uint32), ("status", ctypes.c_uint32),
                ("xstatus", ctypes.c_uint32), ("pid", ctypes.c_uint32),
                ("ppid", ctypes.c_uint32), ("uid", ctypes.c_uint32), ("gid", ctypes.c_uint32),
                ("ruid", ctypes.c_uint32), ("rgid", ctypes.c_uint32), ("svuid", ctypes.c_uint32),
                ("svgid", ctypes.c_uint32), ("rfu", ctypes.c_uint32),
                ("comm", ctypes.c_char * 16), ("name", ctypes.c_char * 32),
                ("nfiles", ctypes.c_uint32), ("pgid", ctypes.c_uint32),
                ("pjobc", ctypes.c_uint32), ("tdev", ctypes.c_uint32), ("tpgid", ctypes.c_uint32),
                ("nice", ctypes.c_int32), ("start_sec", ctypes.c_uint64),
                ("start_usec", ctypes.c_uint64)]


class _Procs:
    """This computer's process table, read through libSystem with ctypes:
    proc_listpids (this user's pids), proc_pidinfo (a process's owner,
    parent, start time, state and working folder), the KERN_PROCARGS2 sysctl
    (its start-up arguments and environment, as bytes: a value holding a
    space or an "=" is read exactly) and sandbox_check (whether it runs
    under a sandbox). Any failure to load one is an OSError."""

    def __init__(self):
        try:
            self.lib = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
            self.libc = ctypes.CDLL(None, use_errno=True)
            self.libc.sandbox_check.restype = ctypes.c_int
            self.libc.sandbox_check.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
        except (OSError, AttributeError) as e:
            raise OSError(f"the process table cannot be read here: {e}") from None
        mib = (ctypes.c_int * 2)(CTL_KERN, KERN_ARGMAX)
        most, size = ctypes.c_int(0), ctypes.c_size_t(ctypes.sizeof(ctypes.c_int))
        if self.libc.sysctl(mib, 2, ctypes.byref(most), ctypes.byref(size), None, 0) != 0:
            raise OSError(ctypes.get_errno(), "kern.argmax cannot be read")
        self.args = ctypes.create_string_buffer(max(most.value, 4096))
        self.vnode = ctypes.create_string_buffer(2 * (VNODE_INFO_BYTES + PATH_BYTES))

    def pids(self, uid) -> list:
        """This user's pids. OSError when they cannot be listed."""
        count = self.lib.proc_listpids(PROC_UID_ONLY, uid, None, 0)
        if count <= 0:
            raise OSError(ctypes.get_errno(), "the process list cannot be read")
        found = (ctypes.c_int * (count // ctypes.sizeof(ctypes.c_int) + 256))()
        count = self.lib.proc_listpids(PROC_UID_ONLY, uid, found, ctypes.sizeof(found))
        if count <= 0:
            raise OSError(ctypes.get_errno(), "the process list cannot be read")
        return [pid for pid in found[:count // ctypes.sizeof(ctypes.c_int)] if pid > 0]

    def info(self, pid):
        """(owner uid, parent pid, start time, ended) of `pid`, or None when
        there is no such process (or it cannot be read)."""
        record = _BsdInfo()
        size = self.lib.proc_pidinfo(pid, PROC_PIDTBSDINFO, ctypes.c_uint64(0),
                                     ctypes.byref(record), ctypes.sizeof(record))
        if size != ctypes.sizeof(record) or record.pid != pid:
            return None
        return (record.uid, record.ppid, (record.start_sec, record.start_usec),
                record.status == SZOMB)

    def environment(self, pid):
        """The environment `pid` started with, as a list of bytes, or None
        when it cannot be read (a process that has ended, or another
        user's). An empty list when the kernel does not show it: macOS keeps
        the environment of its own platform programs (/bin/sh, /bin/sleep,
        perl) from other processes, measured on 2026-12-22, and then nothing
        follows the arguments (a process whose environment is shown always
        has the kernel's own strings after it)."""
        mib = (ctypes.c_int * 3)(CTL_KERN, KERN_PROCARGS2, pid)
        size = ctypes.c_size_t(ctypes.sizeof(self.args))
        if self.libc.sysctl(mib, 3, self.args, ctypes.byref(size), None, 0) != 0 \
                or size.value < 4:
            return None
        raw = self.args.raw[:size.value]
        argc = int.from_bytes(raw[:4], sys.byteorder, signed=True)
        parts = raw[4:].split(b"\0")
        at = 1                              # past the program's path and its padding
        while at < len(parts) and parts[at] == b"":
            at += 1
        at += max(argc, 0)
        out = []
        while at < len(parts) and parts[at] != b"":
            out.append(parts[at])
            at += 1
        return out

    def cwd(self, pid):
        """The working folder of `pid` as the kernel names it (a real path),
        or None."""
        size = self.lib.proc_pidinfo(pid, PROC_PIDVNODEPATHINFO, ctypes.c_uint64(0),
                                     self.vnode, ctypes.sizeof(self.vnode))
        if size <= 0:
            return None
        raw = self.vnode.raw[VNODE_INFO_BYTES:VNODE_INFO_BYTES + PATH_BYTES]
        return raw.split(b"\0", 1)[0].decode("utf-8", "surrogateescape") or None

    def sandboxed(self, pid) -> bool:
        return self.libc.sandbox_check(pid, None, 0) == 1


def _under(path, folders) -> bool:
    return any(path == f or path.startswith(f.rstrip("/") + "/") for f in folders)


def _made_real(path, roots) -> str:
    """`path` as the kernel names it: under a root, the root's real path
    and `path`'s own parts (nothing under a root is resolved: a command may
    have put a link there); elsewhere, as written."""
    for root in roots:
        parts = _inside_lexically(path, root)
        if parts is not None:
            return os.path.join(os.path.realpath(os.fspath(root)), *parts)
    return os.path.abspath(os.fspath(path))


def strictly_in(path, roots) -> bool:
    """Whether `path` is an absolute path strictly inside one of `roots`
    (each absolute), compared as written: never a root itself."""
    return (isinstance(path, str) and os.path.isabs(path)
            and any(_inside_lexically(path, r) for r in roots))


def left_problem(marks, folders, roots) -> str | None:
    """Why end_left_behind refuses these arguments, or None. Every root must
    be absolute and at least two folders below / (short_root; and there must
    be one); every folder strictly inside a root; every mark either HOME= or
    TMPDIR= and a path strictly inside a root, or RUN_MARK= and a value
    shaped like run_value's (RUN_VALUE). So no caller can aim it at /, the
    home folder, the main repository or another program's processes. Never
    names a path."""
    roots = [os.fspath(r) for r in roots]
    if not roots or not all(os.path.isabs(r) for r in roots):
        return "no work or temporary root to hold them to"
    if any(short_root(r) for r in roots):
        return "a work or temporary root too near the top of the disk"
    for folder in folders:
        if not strictly_in(os.fspath(folder), roots):
            return "a folder outside the work and temporary roots"
    for mark in marks:
        name, sep, value = mark.partition("=") if isinstance(mark, str) else ("", "", "")
        if not sep:
            return "a mark that is not NAME=value"
        if name in ("HOME", "TMPDIR"):
            if not strictly_in(value, roots):
                return f"a {name} outside the work and temporary roots"
        elif name == RUN_MARK:
            if not RUN_VALUE.fullmatch(value):
                return f"a {RUN_MARK} that is not a run's own value"
        else:
            return "a mark that is not HOME, TMPDIR or " + RUN_MARK
    return None


def end_left_behind(marks, folders=(), roots=(), procs=None) -> dict:
    """End what a command left running, best effort: every process of this
    user whose start-up environment holds one of `marks` exactly (a whole
    entry, "HOME=<the pass's home>", say: a mark is never matched as a
    prefix), and, among processes whose environment the kernel does not
    show (_Procs.environment), every sandboxed one whose working folder is
    in `folders` (paths in `roots` made real by _made_real) and that is an
    orphan (its parent is launchd, pid 1) or the child of a process matched
    by either rule. The command's own shell is reaped by then, so what it
    left reaches launchd through processes it left too; a program the
    operator runs in such a folder, from a session that is still alive, is
    not ended. Never this process, its parents, or another user's process.
    SIGTERM, LEFT_GRACE_SECONDS, then SIGKILL to what is left, and each
    process is read again (its owner, its start time, the mark or the
    folder and parent) immediately before each signal, so a pid used again
    by another process is never signalled. The whole is bounded by
    LEFT_SECONDS.

    Arguments left_problem refuses end nothing and read nothing: `roots`
    are the work root and the temporary root (factory_workspace's
    confine_roots), which hold every folder and every HOME and TMPDIR. No
    marks and no folders end nothing.

    Returns {"ended": how many were signalled, "problem": one line or None}.
    Never raises: a failure to read the process table or to signal is the
    problem, never the caller's failure.

    Known limits: a process that replaced its own environment when it
    started a new program (exec with another one) is not found by a mark,
    and one whose environment is not shown (macOS's platform programs, and
    others the kernel protects, hardened browsers' helpers among them) that
    left the folders, ran without a sandbox or has a living parent outside
    these rules is not found at all. And the orphan rule ends a sandboxed
    program the operator detached on purpose (nohup from a sandboxed
    session that has since ended) if it works in one of `folders`: those
    folders are removed right after, so it could not have gone on there.
    `procs` stands in for _Procs in tests."""
    try:
        return _end_left_behind(marks, folders, roots, procs)
    except Exception as e:             # never the stage's failure
        return {"ended": 0, "problem": f"processes left behind could not be ended "
                                       f"({type(e).__name__})"}


def _end_left_behind(marks, folders, roots, procs) -> dict:
    started = time.monotonic()
    marks, folders = list(marks), [os.fspath(f) for f in folders]
    if compat.WINDOWS or (not marks and not folders):   # there a job ends all of it
        return {"ended": 0, "problem": None}
    refused = left_problem(marks, folders, roots)
    if refused is not None:
        return {"ended": 0, "problem": f"processes left behind were not looked for ({refused})"}
    marks = {os.fsencode(m) for m in marks}
    folders = [_made_real(f, roots) for f in folders]
    procs = procs if procs is not None else _Procs()
    uid = compat.uid()
    spared, pid = {os.getpid()}, os.getpid()
    for _step in range(256):            # this process's parents, up to launchd
        if pid <= 1:
            break
        known = procs.info(pid)
        pid = known[1] if known is not None else 0
        spared.add(pid)

    def match(pid, start=None, depth=0):
        """(start time) when `pid` is one to end now, else None."""
        known = procs.info(pid)
        if known is None or known[0] != uid or known[3] or pid in spared \
                or (start is not None and known[2] != start):
            return None
        env = procs.environment(pid)
        if env is None:
            return None
        if env:
            return known[2] if marks.intersection(env) else None
        if not folders or not procs.sandboxed(pid):
            return None
        cwd = procs.cwd(pid)
        if cwd is None or not _under(cwd, folders):
            return None
        parent = known[1]
        if parent == 1 or parent in picked or (
                depth < PARENT_STEPS and parent not in (0, pid)
                and match(parent, depth=depth + 1) is not None):
            return known[2]
        return None

    picked = set()                      # matched by the scan: their children stay matched
    try:                                # while they are being ended
        found = {}
        for pid in procs.pids(uid):
            start = match(pid)
            if start is not None:
                found[pid] = start
        picked.update(found)
    except OSError as e:
        return {"ended": 0, "problem": f"the process list could not be read "
                                       f"({e.strerror or type(e).__name__})"}
    problem, ended = None, set()

    def send(sig):
        nonlocal problem
        for pid, start in list(found.items()):
            if time.monotonic() - started >= LEFT_SECONDS:
                problem = "processes left behind were still running when time ran out"
                return
            if match(pid, start) is None:
                found.pop(pid)          # gone, or no longer the same process
                continue
            try:
                os.kill(pid, sig)
                ended.add(pid)
            except ProcessLookupError:
                found.pop(pid)
            except PermissionError:
                problem = "a process left behind could not be signalled"
                found.pop(pid)

    def wait(seconds):
        until = min(time.monotonic() + seconds, started + LEFT_SECONDS)
        while found and time.monotonic() < until:
            for pid, start in list(found.items()):
                known = procs.info(pid)
                if known is None or known[3] or known[2] != start:
                    found.pop(pid)
            if found:
                time.sleep(LEFT_POLL_SECONDS)

    send(signal.SIGTERM)
    wait(LEFT_GRACE_SECONDS)
    if found:
        send(signal.SIGKILL)
        wait(LEFT_SECONDS)
    if found and problem is None:
        problem = "processes left behind were still running when time ran out"
    return {"ended": len(ended), "problem": problem}


def _tail(log, offset: int) -> tuple:
    """(the last TAIL_CHARS characters written to `log` after `offset`, with
    every control character but a line break and a tab replaced by ?, and
    whether that is less than all that was written: decided before the cut,
    so an output of exactly TAIL_CHARS characters is whole)."""
    with open(log, "rb") as f:
        size = os.fstat(f.fileno()).st_size
        start = max(offset, size - (TAIL_CHARS * 4 + 4))
        f.seek(start)
        whole = f.read(size - start).decode("utf-8", "replace")
    if compat.WINDOWS:                  # where a program ends its lines with two characters
        whole = whole.replace("\r\n", "\n")
    text = whole[-TAIL_CHARS:]
    cut = start > offset or len(whole) > TAIL_CHARS
    return ("".join(c if c in "\n\t" or unicodedata.category(c) != "Cc" else "?" for c in text),
            cut)


def run(line, *, cwd, env, timeout, log, mark, profile=None, on_start=None,
        on_heartbeat=None, heartbeat_seconds=30.0) -> dict:
    """Run the shell line `line` in `cwd` to its end or its time limit
    (`timeout` seconds, by time.monotonic) and say what happened:
    {"exit", "seconds", "timedOut", "tooLarge", "tail", "cut"}.

    Both outputs go into one pipe, which this function reads (a selector,
    at most POLL_SECONDS at a time, so a quiet command costs nothing and a
    chatty one is read as fast as it writes) and appends to `log` itself: no
    command holds a descriptor to the log, which is in the main repository,
    a folder a profile hides (measured: a program that examines its own
    output, cat, node, /usr/bin/python3, was refused or lost its output when
    that was a file there), and a process left behind cannot grow it.

    `exit` is the shell's exit code. The shell never execs (KEEP_SHELL), so
    a command in the line that a signal killed gives 128 + the signal's
    number (137 for SIGKILL), as the shell reports it. `exit` is None only
    when the shell itself died of a signal, or when this function ended the
    group: at the time limit (`timedOut`), or once the output read since the
    start passed MAX_LOG_BYTES (`tooLarge`, checked as each read is
    written), whatever code the shell then exited with. The run ends when
    the shell exits, not at the pipe's end: a process left behind may hold
    its write end for ever. What the pipe already holds then is read
    (DRAIN_BYTES at most, without waiting) and the pipe closed, so such a
    process's next write fails. `tail` is the end of what this command
    wrote to `log`, and `cut` says whether it is only the end (more was
    written). `on_start(pid)` is called once the process exists,
    `on_heartbeat()` every `heartbeat_seconds`. An exception from either,
    or any BaseException in the wait, ends the process group and
    propagates. After the command exits its group gets SIGKILL, so a
    background child does not outlive it. A command that cannot be started
    raises OSError. `mark` is the stage run's session id and must be one
    word."""
    if not (isinstance(mark, str) and mark and mark.split() == [mark]):
        raise ValueError("mark must be one word")
    if compat.WINDOWS:
        return _run_held(argv(line, mark, profile), cwd, env, timeout, log, mark, on_start,
                         on_heartbeat, heartbeat_seconds)
    started = time.monotonic()
    timed_out = too_large = False
    read_end, write_end = os.pipe()
    watch = None
    try:
        os.set_blocking(read_end, False)
        # A selector, not select.select: that refuses a descriptor at or
        # above FD_SETSIZE (1024), which a launcher started from a terminal
        # with many files open can be given.
        watch = selectors.DefaultSelector()
        watch.register(read_end, selectors.EVENT_READ)
        with open(log, "ab", buffering=0) as out:
            offset = os.fstat(out.fileno()).st_size
            written = 0

            def pump(budget) -> bool:
                """Append what the pipe holds now, up to about `budget`
                bytes, to the log; True at the pipe's end."""
                nonlocal written
                got = 0
                while got < budget:
                    try:
                        chunk = os.read(read_end, READ_BYTES)
                    except BlockingIOError:
                        return False
                    if not chunk:
                        return True
                    view = memoryview(chunk)
                    while view:                 # a short write is finished, never dropped
                        view = view[out.write(view) or 0:]
                    got += len(chunk)
                    written += len(chunk)
                return False

            proc = subprocess.Popen(argv(line, mark, profile), cwd=os.fspath(cwd), env=dict(env),
                                    stdin=subprocess.DEVNULL, stdout=write_end, stderr=write_end,
                                    start_new_session=True)   # its own group, ended whole
            os.close(write_end)
            write_end = None
            try:
                if on_start is not None:
                    on_start(proc.pid)
                deadline = started + float(timeout)
                beat = max(float(heartbeat_seconds), 0.1)
                next_beat = time.monotonic() + beat
                ended = False                   # the pipe's end was read
                while True:
                    now = time.monotonic()
                    if now >= deadline:
                        _end(proc)
                        timed_out = True
                        break
                    wait = max(0.01, min(POLL_SECONDS, deadline - now, next_beat - now))
                    if ended:
                        try:
                            proc.wait(timeout=wait)
                            break
                        except subprocess.TimeoutExpired:
                            pass
                    else:
                        if watch.select(wait):
                            ended = pump(FEED_BYTES)
                            if written > MAX_LOG_BYTES:
                                _end(proc)
                                too_large = True
                                break
                        if proc.poll() is not None:
                            break
                    if on_heartbeat is not None and time.monotonic() >= next_beat:
                        next_beat = time.monotonic() + beat
                        on_heartbeat()
                # The leader is reaped; a group id outlives its leader while any
                # member remains, so this reaches a background child and nothing else.
                _killpg(proc.pid, signal.SIGKILL)
                if not too_large:
                    pump(DRAIN_BYTES)
                    too_large = written > MAX_LOG_BYTES
            except BaseException:
                _end(proc)
                raise
    finally:
        if watch is not None:
            watch.close()
        os.close(read_end)
        if write_end is not None:
            os.close(write_end)
    code = proc.returncode
    tail, cut = _tail(log, offset)
    return {"exit": None if timed_out or too_large or code is None or code < 0 else code,
            "seconds": round(time.monotonic() - started, 3),
            "timedOut": timed_out, "tooLarge": too_large, "tail": tail, "cut": cut}


def _run_held(args, cwd, env, timeout, log, mark, on_start, on_heartbeat,
              heartbeat_seconds) -> dict:
    """`run` on Windows, where a pipe can neither be waited on nor read
    without waiting: a thread reads it, and the command and all it starts are
    in one job, ended with it. So nothing is left to hold the pipe's end, and
    every output is read whole."""
    started = time.monotonic()
    done, state = threading.Event(), {"written": 0, "error": None}
    timed_out = too_large = False
    with open(log, "ab", buffering=0) as out:
        offset = os.fstat(out.fileno()).st_size
        proc = compat.start(args, mark, cwd=os.fspath(cwd), env=dict(env),
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, bufsize=0)

        def pump():
            try:
                while True:
                    chunk = proc.stdout.read(READ_BYTES)
                    if not chunk:
                        return
                    # Past the limit the pipe is still emptied, so that the
                    # command can end; nothing more is kept.
                    if state["written"] <= MAX_LOG_BYTES:
                        out.write(chunk)
                    state["written"] += len(chunk)
            except (OSError, ValueError) as e:
                state["error"] = e
            finally:
                done.set()

        reader = threading.Thread(target=pump, daemon=True)
        reader.start()
        try:
            if on_start is not None:
                on_start(proc.pid)
            deadline = started + float(timeout)
            beat = max(float(heartbeat_seconds), 0.1)
            next_beat = time.monotonic() + beat
            while True:
                now = time.monotonic()
                if now >= deadline:
                    timed_out = True
                    break
                if state["written"] > MAX_LOG_BYTES:
                    too_large = True
                    break
                if state["error"] is not None:
                    raise state["error"]
                try:
                    proc.wait(timeout=max(0.01, min(HELD_POLL_SECONDS, deadline - now,
                                                    next_beat - now)))
                    break
                except subprocess.TimeoutExpired:
                    pass
                if on_heartbeat is not None and time.monotonic() >= next_beat:
                    next_beat = time.monotonic() + beat
                    on_heartbeat()
        finally:                        # the command's background children too
            compat.end(proc)
            compat.release(proc)
            done.wait(LEFT_SECONDS)
            reader.join(LEFT_SECONDS)
            proc.stdout.close()
    if state["error"] is not None:
        raise state["error"]
    too_large = too_large or state["written"] > MAX_LOG_BYTES
    tail, cut = _tail(log, offset)
    return {"exit": None if timed_out or too_large else proc.returncode,
            "seconds": round(time.monotonic() - started, 3),
            "timedOut": timed_out, "tooLarge": too_large, "tail": tail, "cut": cut}
