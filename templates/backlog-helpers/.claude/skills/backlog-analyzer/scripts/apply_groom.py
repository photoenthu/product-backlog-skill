#!/usr/bin/env python3
"""Apply an approved groom to one backlog item without losing anything.

The backlog CLI's `edit --notes`, `discard --notes` and `edit --artifact` REPLACE
what is stored. This wrapper reads the item first, appends to its notes, keeps its
artifacts, calls the CLI, and validates the file. The CLI stays the only writer.

  apply_groom.py <backlog.py> <backlog.json> <ID> revise  --note "why" [--name N]
                 [--description D] [--priority P] [--depends IDS] [--dnbb DATE | --clear-dnbb]
  apply_groom.py <backlog.py> <backlog.json> <ID> done    --note "why" --artifact "commit=<hash>"
  apply_groom.py <backlog.py> <backlog.json> <ID> retire  --note "why"

`retire` refuses while an unshipped item depends on this one: fix those items first.
--depends replaces the list on purpose; pass the whole list ("" clears it).
--print-only shows the CLI command and writes nothing.
"""

import argparse
import datetime
import json
import shlex
import subprocess
import sys


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cli"); ap.add_argument("backlog"); ap.add_argument("id")
    ap.add_argument("action", choices=["revise", "done", "retire"])
    ap.add_argument("--note", required=True)
    ap.add_argument("--artifact", action="append", default=[])
    ap.add_argument("--name"); ap.add_argument("--description")
    ap.add_argument("--priority", choices=["critical", "high", "medium", "low"])
    ap.add_argument("--depends"); ap.add_argument("--dnbb"); ap.add_argument("--clear-dnbb", action="store_true")
    ap.add_argument("--print-only", action="store_true")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):      # Windows prints in another encoding by itself
        sys.stdout.reconfigure(encoding="utf-8")

    def cli(*args):
        r = subprocess.run([sys.executable, a.cli, *args], capture_output=True, encoding="utf-8")
        if r.returncode:
            sys.exit(r.stderr.strip() or r.stdout.strip())
        return r.stdout

    item = json.loads(cli("get", a.backlog, a.id))
    if item["status"] in ("shipped", "discarded"):
        sys.exit(f"{a.id} is already {item['status']}; nothing to groom. New work needs a new item.")
    if not a.note.strip():
        sys.exit("--note is empty")
    if a.action == "done" and not a.artifact:
        sys.exit("done needs at least one --artifact, such as commit=<hash>")
    if a.action != "revise" and any([a.name, a.description, a.priority, a.depends is not None, a.dnbb, a.clear_dnbb]):
        sys.exit("only revise changes the item's fields")

    if a.action == "retire":
        waiting = [i["id"] for i in json.loads(cli("find", a.backlog, "--depends-on", a.id))
                   if i["status"] not in ("shipped", "discarded")]
        if waiting:
            sys.exit(f"{', '.join(waiting)} depend(s) on {a.id}; change them first or they stay blocked.")

    label = {"revise": "Groomed", "done": "Groomed (already done)", "retire": "Groomed (retired)"}[a.action]
    note = f"{label} {datetime.date.today().isoformat()}: {a.note.strip()}"
    notes = f"{item['notes'].rstrip()}\n{note}" if item["notes"].strip() else note

    if a.action == "retire":
        args = ["discard", a.backlog, a.id, "--notes", notes]
    else:
        args = ["edit", a.backlog, a.id, "--notes", notes]
        if a.action == "done":
            args += ["--status", "shipped"]
        if a.artifact:
            kept = [f"{x['label']}={x['url']}" for x in item["artifacts"]]
            for pair in kept + [p for p in a.artifact if p not in kept]:
                args += ["--artifact", pair]
        for flag, value in (("--name", a.name), ("--description", a.description), ("--priority", a.priority),
                            ("--depends", a.depends), ("--dnbb", a.dnbb)):
            if value is not None:
                args += [flag, value]
        if a.clear_dnbb:
            args.append("--clear-dnbb")

    if a.print_only:
        print(shlex.join(args))
        return 0
    print(cli(*args, "--json"), end="")
    print(cli("validate", a.backlog), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
