"""Every Python test, each test class in a process of its own, several at a
time: `python tests/run_all.py [--jobs N] [--only TEXT]...
[--part N/M]`. Prints one line a
class that failed with the end of what it said, then the totals, and exits 1
when any failed. The same tests as `python -m unittest discover -s tests -p
"*_test.py"`, sooner. Not a test module."""
import argparse
import ast
import concurrent.futures
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
UNIT_SECONDS = 900
SHOWN_LINES = 400


def units() -> list:
    """"<module>.<Class>" for every class of every test file that holds a
    test of its own, and the module alone for a file without one."""
    found = []
    for path in sorted(HERE.glob("*_test.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        named = [node.name for node in tree.body if isinstance(node, ast.ClassDef)
                 and any(isinstance(m, ast.FunctionDef) and m.name.startswith("test")
                         for m in node.body)]
        found += [f"{path.stem}.{name}" for name in named] or [path.stem]
    return found


def one(name: str) -> int:
    """Run one unit in this process. A file that leaves itself out as it
    loads (support.not_on_windows) counts as one skipped test."""
    sys.path.insert(0, str(HERE))
    if os.name == "nt":                 # what a test starts gets a person's settings
        os.environ.pop("PYTHONUTF8", None)
    try:
        suite = unittest.defaultTestLoader.loadTestsFromName(name)
    except unittest.SkipTest as reason:
        print(f"Ran 0 tests\nOK (skipped=1) {reason}", file=sys.stderr)
        return 0
    return 0 if unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful() else 1


def surroundings() -> dict:
    """The environment of a unit's process. GitHub's Windows machines name
    the temporary folder by its short name (RUNNER~1), which every real path
    then differs from; a test compares paths, so it gets the long one."""
    env = dict(os.environ)
    if os.name == "nt":
        env["TEMP"] = env["TMP"] = os.path.realpath(tempfile.gettempdir())
        env["PYTHONUTF8"] = "1"         # for the tests' own files; `one` takes it away again
    return env


def started(name: str) -> tuple:
    began = time.monotonic()
    try:
        done = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "--one", name],
                              cwd=HERE, env=surroundings(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=UNIT_SECONDS)
        code, said = done.returncode, done.stdout.decode("utf-8", "replace")
    except subprocess.TimeoutExpired as e:
        code, said = 124, (e.stdout or b"").decode("utf-8", "replace") + "\ntimed out"
    return name, code, said, time.monotonic() - began


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--jobs", type=int, default=max(2, (os.cpu_count() or 2) // 2))
    parser.add_argument("--only", action="append", default=[], help="units whose name holds this")
    parser.add_argument("--part", default="1/1", help="2/3: the second third of the units")
    parser.add_argument("--one", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.one:
        return one(args.one)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    chosen = [u for u in units() if not args.only or any(text in u for text in args.only)]
    part, parts = (int(n) for n in args.part.split("/"))
    chosen = chosen[part - 1::parts]
    failed, ran, skipped, slow = [], 0, 0, []
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        for done in concurrent.futures.as_completed([pool.submit(started, u) for u in chosen]):
            name, code, said, seconds = done.result()
            ran += sum(int(n) for n in re.findall(r"^Ran (\d+) tests?", said, re.M))
            skipped += sum(int(n) for n in re.findall(r"\bskipped=(\d+)", said))
            slow.append((seconds, name))
            if code:
                failed.append(name)
                tail = "\n".join(said.rstrip().splitlines()[-SHOWN_LINES:])
                print(f"FAILED {name} ({code}, {seconds:.0f}s)\n{tail}\n", flush=True)
    print("slowest: " + ", ".join(f"{name} {s:.0f}s" for s, name in sorted(slow)[:-6:-1]))
    print(f"{len(chosen)} classes, {ran} tests, {skipped} skipped, {len(failed)} classes failed")
    for name in failed:
        print(f"  {name}")
    return 1 if failed or not chosen else 0


if __name__ == "__main__":
    raise SystemExit(main())
