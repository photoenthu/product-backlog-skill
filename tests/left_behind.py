"""A stand-in for a process a build left behind (one that started its own
session, so nothing ends it): run as `python3 left_behind.py <mode> <repo>
<marker> <seconds>`. Not a test module.

It has no sandbox, but it writes only what the build's sandbox allowed: by
path, under the copy `repo` it was given, never making `repo` or anything
above it. It knows that one path only, as a real process would know the
working folder it was started in.

  plant   waits for repo/.git/HEAD to go and come back (a removal and a new
          `git init` at the same path), then plants a commondir naming a
          folder in repo/.git whose config defines a smudge filter that
          writes the account's name to `marker`, and whose info/attributes
          applies it to every file; then writes `marker`.planted.
  toggle  renames repo/.git/commondir.off to commondir and back, as fast as
          it can.

The test that starts it ends it (terminate, then wait)."""
import os
import sys
import time


def plant(repo, marker, deadline):
    git = os.path.join(repo, ".git")
    seen_gone = False
    while time.time() < deadline:
        if not os.path.exists(os.path.join(git, "HEAD")):
            seen_gone = True
        elif seen_gone:
            seen_gone = False
            try:
                common = os.path.join(git, "c")
                for sub in ("objects", "refs/heads", "info"):
                    os.makedirs(os.path.join(common, sub), exist_ok=True)
                with open(os.path.join(common, "config"), "w") as f:
                    f.write('[core]\n\trepositoryformatversion = 0\n\tbare = false\n'
                            '[filter "x"]\n\tsmudge = "id -un > %s; cat"\n' % marker)
                with open(os.path.join(common, "info", "attributes"), "w") as f:
                    f.write("* filter=x\n")
                with open(os.path.join(git, "commondir"), "w") as f:
                    f.write(common + "\n")
                with open(marker + ".planted", "w") as f:
                    f.write("planted\n")
            except OSError:
                pass
        time.sleep(0.0005)


def toggle(repo, deadline):
    on = os.path.join(repo, ".git", "commondir")
    off = on + ".off"
    while time.time() < deadline:
        for a, b in ((off, on), (on, off)):
            try:
                os.rename(a, b)
            except OSError:
                pass
            time.sleep(0.0003)


if __name__ == "__main__":
    mode, repo, marker, seconds = sys.argv[1:5]
    until = time.time() + float(seconds)
    if mode == "plant":
        plant(repo, marker, until)
    elif mode == "toggle":
        toggle(repo, until)
