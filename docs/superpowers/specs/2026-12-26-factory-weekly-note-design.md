# Factory: a weekly note on what keeps going wrong

The last part of sub-project 6 of the backlog factory (umbrella spec:
`docs/superpowers/specs/2026-12-14-agentic-factory-design.md`, "Auditor"). The maintainer
approved this design on 2026-12-26. Release **0.24.0**. It takes the place of the umbrella
spec's auditor: that one could pause an item, send it back or raise a decision. This one only
tells.

## Why

The first eight items built for a real project were all merged by hand and none was given up
on. What went wrong was small and came back: half of the reviews could not see one long line
of one file, and two paid runs were lost to the same formatting mark. Nobody was told, because
each case looked like the first. The factory's records held the pattern all along.

## What the maintainer chose

1. The factory tells. It never steps in.
2. Once a week, only when something is worth changing, and a button to ask for one sooner.
3. A suggestion can be added to the backlog with one press, or dismissed with "Not worth it".
   One about the factory itself, or its settings, has a Copy button in place of "Add to
   backlog".
4. Off by default. A project gets it only at the maintainer's word.

## 1. What it looks at

The event log, the backlog's rows and nothing else on disk. For the period it covers: what was
merged and by whom, sent back, parked, failed and tried again; what the operator disagreed with
(a review card sent back, a decision answered with another option, a disputed assumption, a
note with a send-back); why pull requests came to the operator; what waited longest for them;
and what the runs cost, by stage.

The period is the last seven days, or the time since the last note when that is longer, at most
28 days.

## 2. The factory counts, the model writes

- **Code finds the signs.** A sign is one kind of trouble with one cause: `kind`, a `cause`
  made comparable (volatile parts removed), a count, the items it happened to, and the money it
  cost when that is known. Each sign has a stable key built from its kind and cause, so the
  same trouble has the same key in every period.
- **Only a sign that happened at least twice in the period is worth a note.**
- **One sign is no trouble but a chance:** pull requests of one class that the operator merged
  as they were, at least ten in a row with nothing sent back, while the settings make every one
  of them theirs. The suggestion is then about the settings.
- **The model gets the signs and writes at most five suggestions,** each about exactly one sign,
  most useful first: what keeps happening, what to do about it, whether it is about the project,
  the factory or the settings, and for one about the project a name and a description for a
  backlog item. It is a read-only structured run like every other front-half run, so it may look
  into the project's files to make a suggestion concrete.
- **Code drops** a suggestion about a sign it was not given, a second one about the same sign,
  and any part that is not well-formed. It cuts and drops, and never throws the run away over the
  length of a sentence.
- **Every number shown is code's.** The note's first two lines are ready-made sentences, and so
  is the line under each suggestion that says how often it happened and to which items.

## 3. When it is written

- On Monday from 06:00 on this computer's clock, by the first tick that may run a model. If the
  computer was off, by the next such tick of that week. At most one a week by itself.
- With no sign that happened twice there is no note, no run and no message on a Monday.
- **Write one now** asks for one at any time; the next tick writes it. With nothing worth
  changing the note says so, in code's words, and no run is paid for.
- It never holds up the day's work: items are selected, built and merged as if the job were not
  there. It is admitted by every check any run is (the stop, a hold, blackout windows, the
  budget, the machine's slot).
- A run that fails is tried again as a job is, and given up until the next day after the usual
  number of attempts. After a week without one the next Monday starts afresh.

## 4. What the operator sees

- A panel in the Factory tab, "What keeps going wrong": when it was written and for which days,
  the two lines on the week, then the suggestions. Those about the project come first, then,
  under a heading of their own, those about the factory and its settings. Before the first note
  it says what it is for and when the first one comes.
- `factory note <path>` prints the same.
- Telegram says once per note: "<project>: the factory's weekly note is ready, in the Factory
  tab." Nothing of the note is sent, at either level of detail.

## 5. What the operator can do

| Button | What it does |
|---|---|
| Add to backlog | Adds an ordinary new item with the suggestion's name and description. It is not put into the factory: selection takes it like any other. The suggestion then says which item it became, with a link. |
| Not worth it | Dismisses it. The same sign is not raised again until a period holds at least twice as many cases as when it was dismissed. |
| Copy | For one about the factory or its settings: puts its text on the clipboard, with the numbers, to hand to whoever looks after the factory. |

- A sign whose suggestion became an item is not raised again while that item is open. After it
  ships only cases after that day count.
- Each act names the note it was shown, so a stale page can never add or dismiss another
  suggestion. Pressing twice adds one item.
- The command line has the same acts.

## 6. What it can never do

It changes no item, no stage, no setting and no file of the project, and nothing reads its
suggestions to decide anything. Only a press of the operator's adds an item. If a note cannot
be written, or its file is damaged, everything else goes on as before.

## 7. Cost and switch

One run per note, at most 2 dollars, inside the budget limits every run has. `stages.note.mode`
is `off` or `on`, and `off` where the block is missing. With `off` nothing is counted, written
or shown but one line on how to switch it on, and a note that is there can still be read.

## 8. Where it is kept

In the backlog's `factory/` folder, git-ignored, as the event log it is made from: the last
note, and what was dismissed or added with its count. It holds no backlog record, so the backlog
file keeps its schema version. An older copy of the plugin refuses a settings file that holds the
new block, as with every new block.

## 9. Limits stated

- A sign is only what the event log and the rows say. Trouble the factory never noticed is not
  in it: a bug found after the merge, a comment written on GitHub.
- Two causes worded alike are one sign, and one cause worded in two ways is two.
- Whether a suggestion is wise is a model's judgement, and nothing checks it.
- A note is about one project on one computer.

## Left out

Reading comments on GitHub, verifying again and merging when `main` has moved, scoping a hold to
its model, pruning the records of finished items: the umbrella spec's list keeps them. Nothing
in the record of the first items asks for them.

## Tests

- The signs, on made event logs: each kind, the threshold of two, the key that stays the same
  when a number or a run's name in the text changes, the period, a damaged line, an empty log.
- The dismissal and the added item: quiet, back at twice the count, quiet while the item is
  open, counted afresh after it shipped.
- When it is due: Monday, before six, a computer that was off, a second Monday, the button, off,
  stopped, held; and that selection and the queue never wait for it.
- The result: a sign nobody gave, two for one sign, six suggestions, damaged and hostile text.
- The acts, from the tab's route and the command line: a stale note, twice, a damaged file.
- The page's pure helpers through node, and the page once in headless Chrome.
- One walk in the isolation test: runs that fail twice, a Monday, a note, a suggestion added and
  selected, another dismissed, a second Monday that is quiet.

# Settled while planning

(Written by the plan.)

# Settled while building

(Written by the build.)
