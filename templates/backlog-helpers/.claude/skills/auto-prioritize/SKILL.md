---
name: auto-prioritize
description: Use when the operator wants every open product-backlog item re-ranked against the project's outcome goals. Triggers include "/auto-prioritize", "Run the /auto-prioritize skill." (the backlog editor's Auto-prioritize button), "prioritize the backlog", "re-prioritize the backlog", "rank the backlog against our goals" and "is the backlog prioritized right". Scores each open item, lets the backlog CLI turn the scores into a balanced spread of critical, high, medium and low, and leaves the result as a proposal for the operator to accept or reject in the editor's Auto-prioritize tab. Not for doubting one item (backlog-analyzer), adding items (add-to-backlog) or building them (pr-from-backlog, semiauto-backlog-execution).
---

# Auto-prioritize

Re-ranks **every open item** in the backlog against the project's outcome goals. You judge each item; code decides the levels. You give every open item three honest scores and a one-line reason, and the backlog CLI turns the scores into critical, high, medium and low, keeping the spread healthy, keeping a blocker at least as high as the work it blocks, and leaving any item the operator has placed themselves where they put it.

**The rule that matters most: a run ends with a proposal in the editor, not a change.** Never edit a priority, by any route: not `edit --priority`, not `apply_groom.py`, not the JSON. The operator accepts or rejects each proposed change in the editor's **Auto-prioritize** tab, and the editor writes what they accept. "Just apply it" and "I trust you" do not change this: the tab's **Accept all** is one click.

The skill needs nothing but a shell and file reading, so it runs the same under any model.

## Read the project profile first

Read `.claude/backlog-helpers.yml` at the repo root. From it you need:

| Profile key | Governs |
|---|---|
| `backlog.*` | how to reach the store, what ids look like |
| `prioritization.distribution` | the ceilings on critical and high, the floor on low |
| `prioritization.weights` | how much each of the three scores counts |
| `grooming.value_context` | who gains from the work today, and who later |
| `grooming.evidence`, `grooming.off_limits` | extra read-only evidence, and what is never touched |
| `artifacts.*` | where specs, plans and research are |
| `research.*` | whether a domain corpus exists, and how to search it |
| `observability.surfaces` | where to see how often something happens |
| `project.*` | branch, push policy and commit trailer |

A missing file, a missing `prioritization:` block or a missing key means the CLI's defaults (critical at most 10%, high at most 25%, low at least 20%; weights 5, 3, 2). Say so once and carry on. Never invent a command, a corpus or an environment.

**The outcome goals are not in the profile.** They live in `outcome-goals.md` beside the backlog JSON, and the operator edits them in the editor's Auto-prioritize tab.

Throughout, `<ID>` means an id in your project's format (see `backlog.id_prefix`).

## Step 1: load the context

On Windows, run these commands in Bash. Where a command says `python3`, use the first of
`python3`, `py -3` and `python` that answers `--version` with 3.9 or later, and use it for all
of them.

```bash
ROOT="$(git rev-parse --show-toplevel)"
BL="$(ls -d ~/.claude/plugins/cache/product-backlog-skill/product-backlog/*/skills/new-product-backlog/scripts/backlog.py 2>/dev/null | sort -V | tail -1)"   # or backlog.cli_path
BACKLOG="$(python3 "$BL" default-path)"                                                                                                                       # or "$ROOT/<backlog.path>"
python3 "$BL" prioritize-context "$BACKLOG"
```

When the profile sets `backlog.cli_path` or `backlog.path`, those win over the discovery lines above. If your shell doesn't keep variables between commands, set `ROOT`, `BL` and `BACKLOG` again in each one, and note the scores path Step 4 gives you so you can pass it literally.

Reach the backlog only through this CLI, never by opening the JSON. The command prints one JSON object:

| Key | What it is |
|---|---|
| `goals`, `goalsPath` | The text of `outcome-goals.md` (empty when the file is missing or blank) and where it is |
| `items` | Every open item (`new` or `pending`), all fields. These, and only these, get scored |
| `dependents` | For each id, the open items that depend on it |
| `distribution` | How many open items sit at each level today |
| `learnings.principles` | Standing rules the operator's past decisions were distilled into |
| `learnings.events` | Past decisions not yet distilled: rejected proposals and hand-made priority changes, each with the operator's reason when they gave one |
| `decisions` | The open items the operator has placed themselves and that are still where they put them: `itemId`, `level`, the date (`at`), the `reason`, and the event it came from. The CLI holds these items at that level (Step 3) |
| `pendingProposal` | True when an earlier proposal is still undecided |
| `closedCount` | How many shipped and discarded items exist. They are not ranked |
| `defaults` | The limits and weights the CLI uses when you pass no flag. A value in the profile's `prioritization:` block overrides the matching default |

Stop here, with one plain sentence, when any of these holds:

- **`invalid choice: 'prioritize-context'`.** The installed product-backlog plugin is older than this skill. Tell the operator to update the plugin, and stop.
- **`goals` is empty.** Tell the operator to write the outcome goals in the editor's Auto-prioritize tab (or in the file at `goalsPath`), then run the skill again. Never invent goals, and never draft them unasked: a ranking against goals the operator didn't write is a ranking against nothing.
- **`items` is empty.** There is nothing to rank.

When `pendingProposal` is true, carry on, and say in the report that this run replaced an earlier proposal that was still undecided.

## Step 2: gather grounding

Read only. Change no code, config or data, make no call that costs money or reaches a third party, and touch nothing in `grooming.off_limits`. The aim is to know enough to score every item fairly, not to groom each one: spend the effort where an item's name and description don't settle its score.

1. **The outcome goals**, read closely. Number them for yourself; every rationale should be able to point at one.
2. **`grooming.value_context`**: who gains today, who later. An item whose audience hasn't arrived yet scores lower on urgency, not on alignment.
3. **Each item's own artifacts**, then `artifacts.specs_dir` and `artifacts.plans_dir` where an item is unclear. A spec that says a thing is out of scope, or a plan already half-built, changes the score. A folder that is missing or empty is simply nothing to read. Read the project's code only to settle whether an item is already built or half-built.
4. **Only when it would change a score:**
   - A surface in `observability.surfaces` you can read without changing anything, for "how often does this happen".
   - When `research.enabled` is true: `research.procedure`, within the one `research.scopes` entry the item touches, plus `artifacts.research_dir`. Don't commission new research. When the hook is off, don't improvise research.
   - Any `grooming.evidence` entry whose `when` matches.

Keep a short list of what you could not check. It goes in the report. So does any place where a description says one item must come before another but no dependency is recorded: score both as written, don't add the dependency yourself, and name the pair so the operator can record it.

## Step 3: apply what the operator has taught

The learnings are how this skill comes to rank the way the operator does. Read all of them before scoring anything. They work at two levels, and the two are handled differently.

**Their decision about an item is kept by the code, not by you.** Every entry in `decisions` is an item the operator put at a level themselves, by rejecting a proposed change or by changing the priority by hand. `prioritize-propose` holds each of those items where the operator put it, whatever the scores say. So:

- **Score a decided item honestly, like any other.** Never bend its scores to make it land on the operator's level. The code does the holding, and honest scores are what let the report say "you have this at high; it would otherwise be medium".
- **Reopen a decision only for a fact that is new since its date** (`at`): the goals were rewritten, a date came close, something it waited on shipped, the item itself was rewritten. Then add `"reconsider": "<the new fact, in a sentence>"` to that item's scores entry, and the change is proposed with the operator's earlier decision shown beside it. "I read the goals differently" is not a new fact, and neither is anything that was already true on that date. When in doubt, leave it out: the item stays put and the report says where it would otherwise be.

**Their reasoning about one item is how you score the others.** This part is yours.

- **A principle** is a standing rule from the operator. Where it speaks, it outranks your own reading of the rubric: "internal tooling stays low" means low scores for internal tooling. Let it show in the rationale of every item it moves.
- **An event with a reason** is a worked example. `from` is where the item was, `proposed` is what an earlier run suggested (absent for a hand-made change), `to` is where the operator put it, `reason` is why. Score *similar* items the way the reason says. Take the reason for what it says and no more: "kept at high" with the reason "it's internal, it must not be critical" teaches that internal work is never critical, not that internal work is high.
- **An event with no reason** says nothing about any other item.

**Distil when ten or more events are waiting**, counting every event in `learnings.events`, with or without a reason. Group the ones with reasons by the reasoning they share, write each group as one general rule in the operator's own terms, and record it:

```bash
python3 "$BL" prioritize-learn "$BACKLOG" --principle "Anything a paying customer has asked for twice outranks internal tooling." --from L-003,L-007,L-011
```

It prints the new principle's id and marks those events as distilled, so later runs read the principle in their place. A distilled event still holds its item: it stays in `decisions`. Rules for distilling:

- At least two events with reasons behind every principle you generalise yourself. One decision is an example, not a rule. The exception is a reason the operator already worded as a rule ("internal tooling stays low until its deadline is a month away", anything with "never" or "always"): record that as a principle from the one event, in their words.
- A principle must help place the next such item. It can be absolute ("internal work is never critical") or relative ("what users ask for by name outranks what nobody requested"). Where the events in a group agree on the reasoning but not on a level, write it as relative. Where they share only a theme and the reasoning differs, they are separate principles.
- A relative principle speaks only where you know the fact it turns on. If you can't tell whether users asked for an item, it doesn't apply to that item; say so under what you couldn't check.
- An event that fits no group stays as it is, and so does every event with no reason. Don't force one into a principle, and don't pass it to `--from`.
- Never record a principle that contradicts the outcome goals. Report the conflict instead, quoting the goal and the events, and let the operator settle it by editing one or the other.
- The operator can delete any principle or event in the tab. Say which principles you added, in the report.

## Step 4: score every open item

Three whole numbers from 0 to 10 for each item in `items`, plus a rationale.

| Score | 0 | 5 | 10 |
|---|---|---|---|
| `goalAlignment` | Advances no stated outcome goal | Helps a stated goal, but the goal can be reached without it | A stated goal cannot be reached without it |
| `urgency` | Nothing is lost by waiting a year | Waiting a quarter costs something real | Value is lost every week it waits, or a fixed date is near |
| `leverage` | Affects only itself | Makes a few other things easier or safer | Removes a major risk, or makes much other work cheaper |

**How scores become levels.** The CLI takes a weighted average of the three scores (by default goal alignment × 5, urgency × 3, leverage × 2, divided by 10) and cuts it at fixed lines: 8.0 and over is critical, 6.0 and over is high, 3.5 and over is medium, anything under is low. Then it steps items down where critical or high would be over their ceiling, and moves the weakest items to low if low would be under its floor. Limits are whole items, rounded down (critical and high always get at least one slot), so with 12 open items a 20% floor is 2 items, not 2.4. Last, it puts back every item in `decisions` that has no `reconsider`, even where that takes a level past its ceiling: the operator's own choices outrank the spread. Know this so you can explain a result, not so you can steer one.

- **Score the item, not its position in the graph.** Don't raise an item because others depend on it in `dependents`: the CLI reads the recorded dependencies and lifts a blocker to the level of the work it blocks. Scoring that twice inflates every foundation item. A blocking relationship that is only described in the text, with no dependency recorded, is different: the CLI can't see it, so let it count toward `leverage`, and name the pair in the report.
- **Don't aim for a spread.** Ceilings and the floor are the CLI's job. Give each item the scores it deserves, even if that makes twelve items look critical; the CLI will keep the strongest and step the rest down, and show the operator which ones it stepped down.
- **Use the whole scale.** If nothing scores under 4 or over 7, the ranking carries no information. Before writing the file, find your clearest high, middle and low item and check the rest against them.
- **A `doNotBuildBefore` date in the future lowers `urgency`**, further the later it is. It says nothing about alignment.
- **The current priority is not evidence.** It is the thing being checked, and that goes for an item in `decisions` too: score what the goals and the principles say, and let the code keep the operator's level.
- **`rationale`** is one or two plain sentences, 300 characters at most, that the operator will read beside the proposed change. Name the goal it serves or fails to serve, and the fact that set the urgency. No scores in it, no jargon the operator didn't write first.

**More than about forty items:** score in batches of twenty to thirty. Pick three anchor items first (a clear high, a clear middle, a clear low), score them, and re-read their scores at the start of every batch so the scale doesn't drift.

Write one file, outside the repository, holding every open item exactly once:

```bash
SCORES="$(mktemp "${TMPDIR:-/tmp}/prioritize-scores.XXXXXX")"
```

```json
{"items": [
  {"id": "<ID>", "goalAlignment": 9, "urgency": 6, "leverage": 7,
   "rationale": "The launch goal cannot be met without it, and the pilot starts in March."},
  {"id": "<ID>", "goalAlignment": 3, "urgency": 2, "leverage": 2,
   "rationale": "Serves no stated goal now that the consumer plan is gone.",
   "reconsider": "The goals were rewritten in November and no longer mention consumers."}
]}
```

`reconsider` is optional, 300 characters at most, and only means something on an item listed in `decisions`.

## Step 5: build the proposal

Pass each `prioritization` key the profile sets; leave out the flag for a key it doesn't.

```bash
python3 "$BL" prioritize-propose "$BACKLOG" --scores "$SCORES" \
    --critical-max <critical_max_pct> --high-max <high_max_pct> --low-min <low_min_pct> \
    --weights <goal_alignment>,<urgency>,<leverage>
```

It must print `ok:` with the number of proposed changes (and how many items were kept where the operator put them), then the spread before and after, the limits in whole items, and the path of the proposal file. Nothing in the backlog has changed.

If it exits with a list of problems instead (a missing id, a score out of range, an empty rationale), nothing was written. Fix exactly what it names in the scores file and run it again. Don't delete an item from the file to make an error go away, and don't lower your standards to make the spread look different: if the result surprises you, the scores are what to re-read, not the limits.

After the `proposal:` line come the operator's own decisions, one line each:

```
held: <ID> stays at high | L-004 2026-11-02 | you kept it at high | Users ask for this by name. | otherwise medium
reverses: <ID> high -> low | L-009 2026-10-14 | you set it to high | no reason given | new: The goals were rewritten in November.
```

- **`held:`** The ranking would have moved the item to the level after `otherwise`, and the code left it where the operator put it. Nothing to fix. Don't re-score to make the line go away, and don't add `reconsider` after the fact to push the change through. It goes in the report.
- **`reverses:`** You gave a `reconsider`, so the change is proposed, and the tab shows the operator their earlier decision and your new fact side by side. Read each one once more: if the fact after `new:` was already true on that date, take the `reconsider` out and run the command again.

`ok: 0 proposed changes` is a real answer: the backlog is already ranked the way the goals, the learnings and the operator's own decisions say. Go on to Step 6 all the same (you may have recorded principles), then report it.

Read the proposal file for the report. Each entry in `changes` has `from`, `to`, `score` (the weighted average), your `rationale`, and three flags that explain a level the score alone doesn't: `liftedBy` (the id of the dependent item whose score it inherited), `capped` (stepped down because the level above was full) and `floored` (moved to low to keep a real bottom tier). When all three are empty, the level is simply where the score fell between the lines above. A change that reopens a decision also has `reverses` and `reconsider`. Beside `changes` are `unchanged` (already at the level the score earns) and `held` (kept where the operator put them, each with `wouldBe` and the same three flags, so a 6.1 that would only have been medium shows `capped`). `limits` has the ceilings and the floor in whole items.

## Step 6: commit what this run wrote

The proposal itself is git-ignored and is never committed. Two other files may have changed: `learnings.json` (when you recorded a principle) and `.gitignore` (created beside the proposal the first time). Commit exactly those, only if git shows them changed:

```bash
D="$(dirname "$BACKLOG")/auto-prioritize"
git -C "$ROOT" status --porcelain -- "$D/learnings.json" "$D/.gitignore"
git -C "$ROOT" add -- "$D/.gitignore"            # only when it is new (shown as ??)
git -C "$ROOT" commit -m "chore(backlog): auto-prioritize learnings" -- <the paths status listed>
# push_policy: auto   -> git push origin <project.primary_branch>
# push_policy: ask    -> ask the operator, then push
# push_policy: branch -> commit on a working branch, push it and open a PR
```

Never `git add -A`, `git add .` or `git commit -a`: other changes may be in the tree, and they are not yours to commit. Append `project.commit_trailer` if the profile sets one; an empty value means no trailer. When status lists nothing, commit nothing. When the repository has no remote, there is nothing to push: say the commit is local.

Then delete the scores file:

```bash
rm -f "$SCORES"
```

## Step 7: report

Plain, short English, in this order:

1. **One line:** how many changes are proposed across how many open items.
2. **The spread, before and after:** the four counts, as the CLI printed them.
3. **The largest moves:** the three that cross the most levels (more than three if they tie), each with id, name, from and to, and the reason in a sentence. Where the level came from the code and not your scores, say which: lifted by `<ID>` it blocks, stepped down because the level above was full, or moved to low to keep a bottom tier.
4. **Where your own decisions come in.** Leave the heading out when there is neither kind.
   - *Reopened:* every `reverses:` line, with what the operator decided and when, and the new fact the change rests on. These are the rows to look at first.
   - *Kept where you put them:* every `held:` line, with the level it would otherwise have and why, in a sentence. Say that deleting the decision in the tab's "What it has learned" list lets the item be ranked again. If held items take critical or high past its ceiling, say so in a line: it is expected, and it is theirs to change.
5. **What I learned from:** the principles and past decisions that moved a score, the principles added in this run, and any conflict between a learning and the goals.
6. **What I could not check**, including any blocking relationship that is described but not recorded as a dependency.
7. **What to do next:** open the backlog editor's **Auto-prioritize** tab and accept or reject each change. If the editor isn't running:

   ```bash
   python3 "$BL" serve "$BACKLOG"
   ```

   Nothing changes until the operator decides there. A rejection asks them why, and the answer is what the next run learns from.

## Common mistakes

| Mistake | Instead |
|---|---|
| Changing priorities because the operator said "go ahead" | The run ends at the proposal. **Accept all** in the tab is one click, and it is the operator's click |
| Writing goals because `outcome-goals.md` was empty | Stop and ask the operator to write them |
| Raising an item because five others depend on it | Score the item alone. The CLI lifts blockers from the dependency graph |
| Scoring so that the spread comes out even | Score honestly. The CLI enforces the ceilings and the floor, and marks what it moved |
| Keeping an item where it is because it is already there | The current level is what is being checked |
| Bending an item's scores so it lands where the operator put it | Score honestly. The code holds the item, and the report says where it would otherwise be |
| Adding `reconsider` because you disagree with the operator | It is for a fact that is new since their decision. Disagreement goes in the report, under "kept where you put them" |
| Treating a principle as one input among many | It is the operator's rule. Where it speaks, it decides the score |
| Turning one rejection into a principle | A principle needs at least two events with reasons behind it |
| Dropping an item from the scores file after an error | Every open item is scored. Fix the score the error names |
| Committing with `git add -A` | Name the two paths. Nothing else in the tree is yours |
| Opening `product-backlog.json` to read or fix something | `prioritize-context` has everything. The CLI is the only way in |
