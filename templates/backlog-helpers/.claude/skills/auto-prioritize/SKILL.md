---
name: auto-prioritize
description: Use when the operator wants every open product-backlog item re-ranked against the project's outcome goals. Triggers include "/auto-prioritize", "Run the /auto-prioritize skill." (the backlog editor's Auto-prioritize button), "prioritize the backlog", "re-prioritize the backlog", "rank the backlog against our goals" and "is the backlog prioritized right". Scores each open item, lets the backlog CLI turn the scores into a balanced spread of critical, high, medium and low, and leaves the result as a proposal for the operator to accept or reject in the editor's Auto-prioritize tab. Not for doubting one item (backlog-analyzer), adding items (add-to-backlog) or building them (pr-from-backlog, semiauto-backlog-execution).
---

# Auto-prioritize

Re-ranks **every open item** in the backlog against the project's outcome goals. You judge each item; code decides the levels. You give every open item three scores and a one-line reason, and the backlog CLI turns the scores into critical, high, medium and low, keeping the spread healthy and keeping a blocker at least as high as the work it blocks.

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

```bash
ROOT="$(git rev-parse --show-toplevel)"
BL="$(ls -d ~/.claude/plugins/cache/product-backlog-skill/product-backlog/*/skills/new-product-backlog/scripts/backlog.py 2>/dev/null | sort -V | tail -1)"   # or backlog.cli_path
BACKLOG="$(python3 "$BL" default-path)"                                                                                                                       # or "$ROOT/<backlog.path>"
python3 "$BL" prioritize-context "$BACKLOG"
```

When the profile sets `backlog.cli_path` or `backlog.path`, those win over the discovery lines above. If your shell doesn't keep variables between commands, set `ROOT`, `BL` and `BACKLOG` again in each one.

Reach the backlog only through this CLI, never by opening the JSON. The command prints one JSON object:

| Key | What it is |
|---|---|
| `goals`, `goalsPath` | The text of `outcome-goals.md` (empty when the file is missing or blank) and where it is |
| `items` | Every open item (`new` or `pending`), all fields. These, and only these, get scored |
| `dependents` | For each id, the open items that depend on it |
| `distribution` | How many open items sit at each level today |
| `learnings.principles` | Standing rules the operator's past decisions were distilled into |
| `learnings.events` | Past decisions not yet distilled: rejected proposals and hand-made priority changes, each with the operator's reason when they gave one |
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
3. **Each item's own artifacts**, then `artifacts.specs_dir` and `artifacts.plans_dir` where an item is unclear. A spec that says a thing is out of scope, or a plan already half-built, changes the score. A folder that is missing or empty is simply nothing to read.
4. **Only when it would change a score:**
   - A surface in `observability.surfaces` you can read without changing anything, for "how often does this happen".
   - When `research.enabled` is true: `research.procedure`, within the one `research.scopes` entry the item touches, plus `artifacts.research_dir`. Don't commission new research. When the hook is off, don't improvise research.
   - Any `grooming.evidence` entry whose `when` matches.

Keep a short list of what you could not check. It goes in the report. So does any place where a description says one item must come before another but no dependency is recorded: score both as written, don't add the dependency yourself, and name the pair so the operator can record it.

## Step 3: apply what the operator has taught

The learnings are how this skill comes to rank the way the operator does. Read all of them before scoring anything. **Where a learning and your own reading of the rubric disagree, the learning wins**: the operator's decisions show how they read their own goals.

- **A principle** is a standing rule from the operator. It decides the score it speaks about: "internal tooling stays low" means low scores for internal tooling, whatever the rubric alone would say. Let it show in the rationale of every item it moves.
- **An event** is one decision about one item. `from` is where the item was, `proposed` is what an earlier run suggested (absent for a hand-made change), `to` is **where the operator put it**, and `reason` is why.
  - **For that item, the decision stands.** While the item is still at the event's `to` level, score it so that it stays there (Step 4 says how scores become levels). Depart from it only for a fact that is new since the event's date: the goals were rewritten, a date came close, something it waited on shipped, the item itself was rewritten. "I read the goals differently" is not a new fact. This holds for an event with no reason too.
  - **For other items, the reason is the lesson.** An event with a reason is a worked example: score similar items the way the reason says. An event with no reason says nothing about any other item.
  - **When the level and the reason seem to pull apart** ("kept at high" with the reason "it's internal, it must not be critical"), the level is the decision for that item and the reason is a limit on it. Keep the item at high; take from the reason only what it says.

**Distil when ten or more events are waiting**, counting every event in `learnings.events`, with or without a reason. Group the ones with reasons by the reasoning they share, write each group as one general rule in the operator's own terms, and record it:

```bash
python3 "$BL" prioritize-learn "$BACKLOG" --principle "Anything a paying customer has asked for twice outranks internal tooling." --from L-003,L-007,L-011
```

It prints the new principle's id and marks those events as distilled, so later runs read the principle, not the events. Rules for distilling:

- At least two events with reasons behind every principle. One decision is an example, not a rule.
- A principle must predict where the operator would put the next such item. If two groups share a theme but the operator put their items at different levels, they are two principles.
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

**How scores become levels.** The CLI takes a weighted average of the three scores (by default goal alignment × 5, urgency × 3, leverage × 2, divided by 10) and cuts it at fixed lines: 8.0 and over is critical, 6.0 and over is high, 3.5 and over is medium, anything under is low. Then it steps items down where critical or high would be over their ceiling, and moves the weakest items to low if low would be under its floor. Limits are whole items, rounded down (critical and high always get at least one slot), so with 12 open items a 20% floor is 2 items, not 2.4. Know this so you can explain a result and honour an operator's decision, not so you can steer the spread.

- **Score the item, not its position in the graph.** Don't raise an item because others depend on it: the CLI reads the dependencies and lifts a blocker to the level of the work it blocks. Scoring that twice inflates every foundation item.
- **Don't aim for a spread.** Ceilings and the floor are the CLI's job. Give each item the scores it deserves, even if that makes twelve items look critical; the CLI will keep the strongest and step the rest down, and show the operator which ones it stepped down.
- **Use the whole scale.** If nothing scores under 4 or over 7, the ranking carries no information. Before writing the file, find your clearest high, middle and low item and check the rest against them.
- **A `doNotBuildBefore` date in the future lowers `urgency`**, further the later it is. It says nothing about alignment.
- **The current priority is not evidence.** It is the thing being checked. A learning event about the item is evidence.
- **`rationale`** is one or two plain sentences, 300 characters at most, that the operator will read beside the proposed change. Name the goal it serves or fails to serve, and the fact that set the urgency. No scores in it, no jargon the operator didn't write first.

**More than about forty items:** score in batches of twenty to thirty. Pick three anchor items first (a clear high, a clear middle, a clear low), score them, and re-read their scores at the start of every batch so the scale doesn't drift.

Write one file, outside the repository, holding every open item exactly once:

```bash
SCORES="$(mktemp "${TMPDIR:-/tmp}/prioritize-scores.XXXXXX")"
```

```json
{"items": [
  {"id": "<ID>", "goalAlignment": 9, "urgency": 6, "leverage": 7,
   "rationale": "The launch goal cannot be met without it, and the pilot starts in March."}
]}
```

## Step 5: build the proposal

Pass each `prioritization` key the profile sets; leave out the flag for a key it doesn't.

```bash
python3 "$BL" prioritize-propose "$BACKLOG" --scores "$SCORES" \
    --critical-max <critical_max_pct> --high-max <high_max_pct> --low-min <low_min_pct> \
    --weights <goal_alignment>,<urgency>,<leverage>
```

It must print `ok:`, followed by the number of proposed changes, the spread before and after, and the path of the proposal file. Nothing in the backlog has changed.

If it exits with a list of problems instead (a missing id, a score out of range, an empty rationale), nothing was written. Fix exactly what it names in the scores file and run it again. Don't delete an item from the file to make an error go away, and don't lower your standards to make the spread look different: if the result surprises you, the scores are what to re-read, not the limits.

**Lines starting `reverses:`** come after the `proposal:` line, one for each change that moves an item away from the level the operator last put it at:

```
reverses: <ID> high -> medium | L-004 2026-11-02 | you kept it at high | Users ask for this by name.
```

Deal with every one before going on:

- **You can name a fact that is new since that date** (see Step 3). Keep the change, and open its rationale with the fact: "Since you kept this at high, the launch it waited on has shipped."
- **The proposal file shows `capped` or `floored` for it.** The code stepped it down to keep the spread, not your scores. Leave the scores alone and say so in the report.
- **Neither.** Your scores are wrong about how the operator values this item. Correct them so it lands where they put it, then run `prioritize-propose` again. Repeat until every remaining `reverses:` line is one of the first two kinds.

`ok: 0 proposed changes` is a real answer: the backlog is already ranked the way the goals and the learnings say. Go on to Step 6 all the same (you may have recorded principles), then report it.

Read the proposal file for the report. Each entry in `changes` has `from`, `to`, `score` (the weighted average), your `rationale`, and three flags that explain a level the score alone doesn't: `liftedBy` (the id of the dependent item whose score it inherited), `capped` (stepped down because the level above was full) and `floored` (moved to low to keep a real bottom tier). When all three are empty, the level is simply where the score fell between the lines above.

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
4. **Changes that go against an earlier decision of yours:** every `reverses:` line that is left, with what the operator decided and when, and the new fact (or the full level) that the change rests on. Leave the heading out when there are none. These are the rows to look at first.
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
| Proposing again what the operator already rejected, with nothing new to say | Their decision on that item stands. Correct the scores, or name the fact that changed |
| Treating a principle as one input among many | It is the operator's rule. It decides the score it speaks about |
| Turning one rejection into a principle | A principle needs at least two events with reasons behind it |
| Dropping an item from the scores file after an error | Every open item is scored. Fix the score the error names |
| Committing with `git add -A` | Name the two paths. Nothing else in the tree is yours |
| Opening `product-backlog.json` to read or fix something | `prioritize-context` has everything. The CLI is the only way in |
