---
name: backlog-analyzer
description: Use when the operator doubts one product-backlog item, is confused by it, or asks whether it is still valid, already built or worth doing. Triggers include "/backlog-analyzer", "Run the /backlog-analyzer skill for BL-NNN. User's concern/feedback is ..." (the backlog editor's Groom option), "groom BL-NNN", "is BL-NNN still valid" and "does BL-NNN still make sense". Not for adding items (add-to-backlog) or building them (pr-from-backlog, semiauto-backlog-execution).
---

# Backlog Analyzer

Grooms **one** backlog item around **one** concern: finds out whether the concern holds, says so plainly, and proposes a change.

**The rule that matters most: a run ends with a proposal, not a change.** Nothing is written, staged or committed until the operator answers the proposal. The concern itself, "I'm in a hurry" and "just close it" are the request to groom, not the answer. If nobody can answer (you are a subagent, for example), stop at the report. The one exception is a message containing the words "apply without asking".

## Read the project profile first

Read `.claude/backlog-helpers.yml` at the repo root. From it you need:

| Profile key | Governs |
|---|---|
| `backlog.*` | how to reach the store, what ids look like |
| `impact_surfaces` | where each layer of the code lives |
| `artifacts.*` | where specs, plans and research are |
| `grooming.*` | who gains from the work today, extra read-only evidence, and what is off limits |
| `observability.surfaces` | where to see how often something happens |
| `research.*` | whether a domain corpus exists, and how to search it |
| `operator.expertise` | how plain the report must be |
| `project.*` | branch, push policy and commit trailer |

An empty field means: skip that source and say so. Never invent a command, a corpus or an environment. If the file is missing, say so once and run on the code, git history and the backlog alone.

Throughout, `<ID>` means an id in your project's format (see `backlog.id_prefix`).

## Inputs

An item id and a concern. Accept the id in any case, but don't repair a malformed one. The editor's Groom option sends both: everything after `User's concern/feedback is:` is the concern, possibly over several lines. If either is missing, ask for it, one question per message, and wait. Never guess them.

On Windows, run these commands in Bash. Where a command says `python3`, use the first of
`python3`, `py -3` and `python` that answers `--version` with 3.9 or later, and use it for all
of them.

```bash
ROOT="$(git rev-parse --show-toplevel)"
BL="$(ls -d ~/.claude/plugins/cache/product-backlog-skill/product-backlog/*/skills/new-product-backlog/scripts/backlog.py 2>/dev/null | sort -V | tail -1)"   # or backlog.cli_path
BACKLOG="$(python3 "$BL" default-path)"                                                                                                                       # or "$ROOT/<backlog.path>"
python3 "$BL" get "$BACKLOG" <ID>
```

Reach the backlog only through this CLI and `scripts/apply_groom.py`, never by opening the JSON. If the id doesn't exist, or the item is already `shipped` or `discarded`, say so and stop. New work on a shipped item is a new item (`add-to-backlog`).

## Gather evidence

Read only. Change no code, config or data, make no call that costs money or reaches a third party, and touch nothing in `grooming.off_limits`. Start with what could prove the concern right, then what could prove it wrong. Work out what the item claims, and check **each claim** on its own.

1. **The code today.** Follow the item's artifacts, then the area's paths under `impact_surfaces`. Does each claim still hold? Line numbers in old notes may be off.
2. **Commits since the item's `createdAt`**, and a few weeks before it, because items may have been captured from old notes: `git log --oneline --since=<date> -- <paths>`, and `git log -S'<symbol>'` to find when something changed.
3. **Decisions.** `artifacts.specs_dir` (especially out-of-scope sections), the matching plan in `artifacts.plans_dir`, and the project's instruction files. An item that contradicts a choice the operator made is a finding. So is one a later spec replaced.
4. **Other items.** `python3 "$BL" list "$BACKLOG"`: look for the same or overlapping work by description, not only by name, and for items that depend on this one.
5. **Only when the concern needs it:**
   - *How often does it happen, what does it cost?* A surface in `observability.surfaces` you can read without changing anything.
   - *Is it right for the domain?* Only when `research.enabled` is true: follow `research.procedure`, within the one `research.scopes` entry the item touches, and don't commission new research. Cite only what the corpus says. If it is silent or mixed, say so. When the hook is off, don't improvise research.
   - *Anything in `grooming.evidence`* whose `when` matches.

**Judging value.** Name who gains, and when, using `grooming.value_context`. "It matters later" is a reason to revise the timing or priority, not to retire the item.

Say what you could not check. Evidence that doesn't settle the concern leaves the item standing, with that said.

## Verdict: exactly one

| Verdict | When | Change to propose |
|---|---|---|
| **STANDS** | The concern doesn't hold, or the evidence doesn't settle it | None, not even a "checked" note |
| **REVISE** | The concern is right, fully or partly, and something worth doing remains | New name, description, priority, dependencies or date. When one part is worth doing and one isn't, keep the good part. Split only into parts that are useful alone: this item keeps one, `add-to-backlog` adds the others |
| **DONE** | Every claim is already built or fixed | Status `shipped`, with the commits |
| **RETIRE** | Not built, and no longer worth building: replaced, against an operator decision, a duplicate, or no value | Status `discarded`, with the reason |

If part is built and part isn't, it's REVISE, down to what's left.

## Report

Plain, short English, with no unexplained jargon (strictly so when `operator.expertise` is `novice`), in this order:

1. **`VERDICT`: `<ID>` (name)**, with the verdict word first, then one blunt sentence.
2. **Your concern, as I understand it:** one or two lines.
3. **What I found:** strongest evidence first, with links to files and commits, and other items by id, for each claim where there are several. Then what I couldn't check.
4. **Who gains, and when:** one or two lines.
5. **Proposed change:** for REVISE, each changed field as *now* and *proposed*, in full. Every fact in the proposed text is one you checked in this run; anything else is worded as unknown. For DONE or RETIRE, the one-line reason, and any items left depending on it. For STANDS, "No change".

For STANDS, end there. Otherwise ask one question with `AskUserQuestion`: **Apply (Recommended)** or **Skip**, with the change summarised in the question, since the report may not be visible behind the dialog. "Other" is how the operator asks for a different change: fold it in, or say in one line why it would make the item wrong, then ask again.

## After the operator says apply

`apply_groom.py` appends to notes and keeps artifacts. The plain CLI's `--notes` and `--artifact` overwrite both, so use the script. It starts the note with "Groomed <date>:" itself, so `--note` is only the reason.

```bash
G="$ROOT/.claude/skills/backlog-analyzer/scripts/apply_groom.py"
python3 "$G" "$BL" "$BACKLOG" <ID> revise --note "<why>" --description "<new text>" [--name …] [--priority …] [--depends …] [--dnbb …]
python3 "$G" "$BL" "$BACKLOG" <ID> done   --note "<why>" --artifact "commit=<hash>"
python3 "$G" "$BL" "$BACKLOG" <ID> retire --note "<why>"
git -C "$ROOT" commit -m "chore(backlog): groom <ID> (<revise|done|retire>): <short reason>" -- "$BACKLOG"
# push_policy: auto   -> git push origin <project.primary_branch>
# push_policy: ask    -> ask the operator, then push
# push_policy: branch -> commit on a working branch, push it and open a PR
```

The script must print `ok:`. Never `git add -A` or `git add .`: other changes may be in the tree. Append `project.commit_trailer` if the profile sets one. For a split, run `add-to-backlog` for the other parts after this commit, with `--manual` when the item itself is manual only (`"manualOnly": true`).

Finish with one line: the id, what changed, and the commit. If the backlog editor is open, the operator reloads it to see the change.

## Common mistakes

| Mistake | Instead |
|---|---|
| Writing the change because the evidence is clear | Clear evidence makes a good proposal. The operator still answers it |
| Closing the item because the operator sounded sure | Check each claim. Certainty in the concern is not evidence |
| Adding a "re-checked, still valid" note on STANDS | STANDS writes nothing |
| Discarding something that was built | That's DONE: `shipped`, with the commits |
| `discard --notes` or `edit --artifact` on the plain CLI | They replace what's stored. Use `apply_groom.py` |
