# Manual only: an item the factory never builds

Some stories the maintainer does not want the factory to build. An item can now say so. The flag is
off unless somebody sets it, so every story stays open to the factory as before. Asked for and
approved by the maintainer on 2026-12-29. Release **0.29.0**.

## Why

Nothing on an item says "I will build this one myself". Two things come close, and neither fits:

- **"Yours to do"** (a step `all`, 0.26.0) is for an item that leaves nothing to change in the
  repository, such as a DNS record. It asks for a sentence that says what to do, and its button
  walks the operator through it.
- **"Never pick these"** (`stages.select.exclude`) is a list in the factory's settings. The Backlog
  tab does not show it, `add-to-backlog` cannot write it, and `factory set-stage` ignores it.

## Ways considered

| Way | Why, or why not |
|---|---|
| A step `all` with a standard text | It would say that nothing is built, and "Guide me" would offer the wrong help. |
| Write the id into `stages.select.exclude` | It lives away from the item, needs a factory's settings, and is not seen in the Backlog tab. |
| **A flag on the item** | Chosen. It works in a project without a factory, and everybody reads the same record. |

## 1. The flag

- The item's key is `manualOnly`, and its only value is `true`. An item without it is open to the
  factory. Clearing the flag removes the key.
- It is a key of the item, not of its factory record, so it outlives leaving the factory.
- It needs schema version 16. A file that never holds one keeps its version, and clearing the flag
  lowers none.

## 2. Where it is set

- **`add-to-backlog`:** `/add-to-backlog --manual <description>`, or the operator's own words ("I'll
  build this one myself"). The skill never asks about it and never sets it on its own judgement. It
  names the flag in its report. In a split every part gets it unless the operator says otherwise.
- **Command line** (CLI 1.13): `add --manual`, `edit --manual`, `edit --no-manual`.
- **Editor:** a checkbox "Manual only" in the New and Edit forms, a mark beside the name, and a
  filter "Manual only" that works together with the other filters.
- **The Factory tab's Remove** (and `factory review --remove`) sets it on an open item, in place of
  adding the id to `stages.select.exclude`. The list still works and nothing on it is changed.

## 3. What the factory does with it

- **Selection never takes such an item**, and `factory set-stage` refuses it with the way out.
- **An open item that is in the factory leaves it in the same save that sets the flag**, at whatever
  stage, as `factory leave` does: its groom and triage are remembered, its record goes, and a pull
  request or a branch on GitHub stays there and is named. The form says so before the save.
- **A run that is going on then ends as it would, and its result is thrown away**, as for any item
  taken out. A build whose folder is being prepared at that moment does not start.
- **A tick takes out an open item that has both the flag and a factory record** (it came with a git
  pull), before anything else is done with it, the merge step included.
- **A shipped or discarded item keeps its record.** The flag changes nothing on it.
- **Clearing the flag** makes the item a candidate again at the next daily selection, with its
  remembered groom.

What stays as it is: auto-prioritize still ranks such an item, since its order matters to the person
who builds it. An item that depends on it waits until it has shipped. The skills a person starts
(`pr-from-backlog` and the others) build it. An item the factory finds to be a repeat of a manual
one can still be merged into it: the work is the same work.

## 4. Safety

- The page sends the flag only when the person changed it in that form, so a form that was open
  while Remove set the flag does not clear it.
- Only the operator sets or clears it. No run's result has a field for it.

## 5. Tests

- Core: the key, its only value, its version, set, clear, the order of keys, the JSON schema.
- Selection, `set-stage`, leaving at `groom`, `build` and `merge` with an open pull request, a
  shipped item, the tick's own check before the merge step, a build being prepared.
- Remove: the flag, no change to the settings, and a closed item that gets none.
- Command line and server: set, clear, a value that is no boolean, the commit line, the sentence
  about GitHub.
- The page: the filter, the mark, what the form sends; then the page in headless Chrome.
- `add-to-backlog` tried by fresh subagents on throwaway repositories.

## Build order

Core and schema; the factory (selection, leaving, the tick, Remove); command line and server; the
page; the skill and the documents; the release; then nibmate.

## Settled while building

1. The form says what Remove and the box do for the item as it is: it warns only of a pull request
   that is still open, and Remove says that a closed item is not marked.
2. When the box is cleared, the form says that "Never pick these" still holds for an item listed
   there.

Found by an independent review before the release, and changed:

3. An item marked while the merge step was asking the remote was still merged, although the operator
   had been told it was theirs. The step now reads the row again right before the merge. An edit in
   the moment between that reading and GitHub's answer is not caught (a stated limit; the same holds
   for `factory leave`).
4. A card on a marked item, which only a git pull can bring, can be removed and nothing else. A
   split accepted there made parts without the flag.
5. A new item that takes the place of a manual one, and the other parts of one that is split by
   `backlog-analyzer`, get the flag too, and the skill says so.
