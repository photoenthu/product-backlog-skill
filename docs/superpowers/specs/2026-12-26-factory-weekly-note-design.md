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
- A run that fails is tried once more (`maxAttempts`). Then the note is given up for the week: the
  next try is the next Monday's, or the operator's request.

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

One run per note, at most 2 dollars, inside the budget limits every run has. A run that fails is
paid for and tried once more, so one note costs at most 4 dollars with the settings as they
come. `stages.note.mode` is `off` or `on`, and `off` where the block is missing. With `off`
nothing is counted, written or shown but one line on how to switch it on, and a note that is
there can still be read.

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

Every point the design left open, with its why. The plan is
`docs/superpowers/plans/2026-12-26-factory-weekly-note.md`; its code was tried in a scratch copy.

**The job**

1. **The note is a job, of a kind the day never waits for (`apart`).** The day's selection waits
   until every job that is on has an outcome, and a job is asked before the items. Both would
   make a note hold up work. A job marked `apart` is left out of the first, is asked after the
   selection, and when a hold, a blackout window or the budget refuses its run, the same tick
   chooses again and an item can still run. A job without the mark behaves as before in every
   point, so the daily prioritisation is unchanged.
2. **A tick starts at most one run, as ever, and the note's goes before the items'.** So a note
   takes at most the one place of its tick. Asked after the items it would never be written in a
   week with a full queue.
3. **A look that needs no run is made by code before the checks (`shortcut`),** as a reused groom
   is. A quiet Monday therefore costs nothing and is done even while the budget is used up. With
   the factory switched off or stopped nothing is looked at.
4. **The note keeps its own time.** Its Monday is the computer's, while the engine's day is UTC.
   The usual attempts still count per UTC day, as for the other job: a note that was given up is
   tried again on the next UTC day of that week. Why not change that: two clocks for one counter
   would be a second rule for the engine, and nobody is waiting for the note.
5. **Everything the note remembers is in one file, `factory/note.json`:** the last note, the week
   whose look was done, when code last looked, a request for a note, and what was done with each
   sign. No new key in the state. Why: the editor and the command line write it too, and the
   state belongs to the tick alone.

**When it is written**

6. **Switched on on another day than Monday, the first look is the next Monday's.** The design's
   panel says when the first note comes, so there has to be a day to name. "Write one now" is
   there for whoever does not want to wait. Switched on on a Monday after six, the first look is
   at the next tick.
7. **The period begins where the last note's period ended,** when that is more than seven days
   ago, and at most 28 days ago. A quiet Monday writes no note, so the next period is longer and
   takes that week in again: two single cases in two quiet weeks are then seen together. Before
   the first note it is the last seven days.
8. **A note that was asked for does not take the place of Monday's.** One asked for before Monday
   06:00 leaves the look of that Monday to come, so a sign nobody settled can be in both. One
   asked for on Monday after six, or later that week, is that week's look too, since it covers
   the same days.
9. **A quiet Monday leaves the last note where it is** and the panel says on which day the factory
   looked and that nothing new went wrong twice. The older note's suggestions can still be settled.

**The signs**

10. **What is counted,** with its event and its cause. Nothing else is, and what the log does not
    say is not guessed.

    | Kind | Event | Cause |
    |---|---|---|
    | failed | `stage-failed`; `item-parked` after the last failed attempt; `run-finished` of a job that failed | the error, made comparable |
    | unseen | `reviewed` with `withheld` | one cause: the reviewer was not shown everything |
    | sent-back | `sent-back-to-build`; `build-blocked` | which step sent it back, and for the project's checks which check; blocked |
    | parked | `item-parked` by a step's own word | the step |
    | disagreed | `review-settled` with a send-back (not of a card that was out of date); `decision-settled` by the operator with another option, or that corrects an assumption; `pr-sent-back`; `wireframe-change-asked` | what the operator disagreed with: a card, an answer, an assumption, a finished change, a drawing |
    | yours | `reviewed` and `pr-updated`, their reasons | the reason |
    | chance | `reviewed`, `pr-merged` by the operator | the class of change |

11. **How an error is made comparable:** its first problem only, in lower case, without the name of
    the field before it, and with quoted words, paths, ids, hexadecimal names and numbers taken
    out. On the first project's events this puts the runs lost to a code fence under one cause
    though each named another field.
12. **Four facts were not in the log, so three events gain them:** `verified.failed` (which check),
    `reviewed.why` and `reviewed.classes` (why a pull request is the operator's, and its kinds of
    change), and `disputed` on `decision-settled` (an assumption was corrected). They are small,
    hold no text of a model's, and count from this release on. Reading them from the rows was the
    other way, and a row keeps only its latest state.
13. **A reason that a pull request came to the operator counts only when it says something.** `mode`
    never counts: with the merge mode off all are theirs. The reasons that only the merge gates
    give (the route, the class, the flag, changed tests, size, a moved `main`) count only while
    the merge mode is on, for the same reason.
14. **The chance is counted for one class at a time** and only from pull requests that hold that one
    class, that the operator merged, and that came to them by the settings alone. One of that class
    that went back, or that the factory merged, ends the row. One that came to the operator for a
    reason of its own neither counts nor ends it. It needs a pull request merged in the period, so
    an old row is not raised again and again. It looks back 90 days.
15. **Not counted:** a pause of the factory, a commit git refused, a merge step or a message that
    failed, a stage set aside, a job that gave up. Each has an alert or a standing line of its own,
    and is about the computer or the account more than about the work. The factory's own login
    check and the note's runs are not counted either.
16. **The most frequent sign comes first,** then the one that cost most, a chance last; at most 20
    reach the run. The run chooses at most five and their order.
17. **Money is the cost of the runs that failed.** It is said only where the log has it. A sign of
    another kind has no money.

**The suggestions**

18. **What is dropped and what is repaired.** A suggestion goes when it is about no sign that was
    given, about one that is taken, or says nothing to do, and so do those after the fifth good
    one. Without a sentence on what keeps happening the sign's own stands in its place. One that
    does not say what it is about counts as about the factory: the safe side, since it can only be
    copied. One about the project without a name and a description can be copied and not added. A
    text that is too long is cut at a word. Only a result that holds no list is a failed attempt.
19. **When nothing usable is left, the note is written all the same** with its figures and one line
    that says so. Why: the run was paid for, and its numbers are code's.
20. **The run gets each sign in code's words,** with at most three recorded texts of 300 characters,
    without absolute paths, and the names of the items. The prompt says that all of it is data.
    It may read the project's files, and is told never to copy a file's contents, because a
    suggestion that is added is committed.

**What the operator does**

21. **An item is added once, also over a crash.** The act is written first, with the new item's id
    and creation time, and then the backlog. The act counts only while the backlog holds that very
    item. If the computer dies between the two, the act means nothing and the next press adds the
    item. The other order could add it twice.
22. **What each act does to the sign later.** Dismissed: quiet until a period holds twice as many
    as then. Added: quiet while the item is open, and after it shipped only the cases of later days
    count. If the item is discarded, that is a dismissal. If it is deleted, nothing was done.
23. **A suggestion that became an item cannot be turned down in the note:** the refusal says to
    discard the item. One that was turned down can still be added from the command line, since
    that can do no harm.
24. **A damaged file is set aside** (`note.json.<time>.bad`) when the factory next writes to it, and
    a new one is begun. The tab says so until then. What was added or turned down is forgotten, so
    a suggestion can come back, and a second note can come in the same week. A file that cannot be
    read at all is never written over.
25. **Switched off, a note can be read and not acted on.** The buttons go and the panel's line says
    how to switch it on. Copy stays, since it changes nothing.
26. **The command line asks for `--note TIME` with `--add` and `--dismiss`,** and prints both
    commands filled in. The tab sends the same time. Without it a number typed from an older note
    would settle another suggestion.

**Around it**

27. **Telegram's message is an alert with a key of its own,** `note:<time>`: once per note, held back
    in quiet hours and sent when they end. A quiet note that was asked for is said too: the
    operator waits for an answer.
28. **Doctor's line says "weekly note off".** In that line "note" already means a remark.
29. **The committed `factory/.gitignore` changes in every project** at its first tick, whether the
    note is on or not. The release notes say so.
30. **The command line is version 1.10.** Nothing in the repository compares versions as decimal
    numbers; the documents say that 1.10 comes after 1.9.

# Settled while building

Where the build did other than the design, the entries above or the plan say, and why. These win
over all three.

**The signs**

31. **The sign `chance` ends a row for a pull request that went back, was changed by someone else, or
    was closed or left without a merge, and one that went back or was changed never counts in a
    row.** The sign argues for less oversight, so it errs on the side of not being raised.
32. **A row also ends when its item is discarded, removed from a review card, taken out of the
    factory, put back at a stage before the merge, opened again after it was done, marked as
    shipped by hand without a merge, or deleted by hand after a passing review.** Each is a way for
    the operator to say no to a change, and a deletion leaves no event, so `chances` is handed the
    backlog.
33. **A row ends too when what was merged is not the commit the factory's record names, and
    `pr-merged` says so in `otherCommit`.** Such a change was not merged as it was, and nothing else in
    the log told.
34. **A sign's key hashes a lone surrogate as a question mark.** Nothing in the log may make the
    count raise.
35. **Sending back a card that has nothing to accept is not counted, neither as a sign nor in the
    figures, and `review-settled` of a send-back carries the card's `reason`.** Answering the factory's
    own question is no disagreement. (Changes entry 10.)
36. **`escalated` reads "the review left something for a person to decide", and beside a change not
    shown whole it counts only when the review's event names another cause.** A sentence says only
    what the code knows, and `unseen` already says the first cause.
37. **The words for an item given up on after a check or a review say "when", not "kept".** The code
    does not know how often it happened to that item.
38. **A sign without a count of at least 1 brings no suggestion, and a stored suggestion without one
    is not shown.** The line under it would say that it happened 0 times.

**The figures**

39. **What went back or was given up on is counted in items, not in events.** One item sent back
    twice is one change.
40. **The cost is "all of it" when the list of costs has one entry, else "the largest part", never
    "most", and a part without words of its own is not named.** The code knows which part was
    largest and not that it was more than half, and "other work" tells a reader nothing.
41. **With a run of a model that left no cost the sentence says "at least" and names no part.** Which
    part was largest is not known then either.
42. **A run counts as one without a cost only when its event has `capUsd`.** The log drops an empty
    field, so without that mark a run that never started would look the same.
43. **A figure that cannot be read is not spoken of, so the note has two lines on the week, one or
    none.** Silence is better than a false "nothing".

**The job and the file**

44. **A job apart must give a reason from `due` once its work is recorded.** It is asked on every
    tick and goes ahead of the items, so one that stayed due would take every run from them.
45. **No run is paid for when the note's file cannot be opened: the shortcut finds out, and the look
    fails in code with the reason.** The note could not have been stored after it was paid for.
46. **A file that is not JSON and one that cannot be opened have a sentence each, and with the second
    "Write one now" is not offered.** The first mends itself at the next note, the second needs the
    operator, who has to be told which file and what to do. (Changes entry 24.)
47. **Before Monday six o'clock with no note yet, the panel names that Monday.** "The next time the
    factory runs" was not true before six.

**What the operator does**

48. **What was done with a suggestion holds in every later note by the rule the count uses, whichever
    note it was done in.** "Not worth it" pressed while the next note was being written was lost in
    that note.
49. **An act when there is no note any more is refused in words of its own.** "There is another note"
    was not true.
50. **"Not worth it" on a suggestion whose item was closed since says that it is settled already.**
    "Discard that item" asked for what was done. (Changes entry 23.)
51. **An added item's dates have the shape `core.now_iso` writes, not `Z`.** Python 3.9 cannot read
    `Z` back, and the day the item shipped is read from them.

**The panel**

52. **A success is said once, in the card or over the note, with no band on top of the panel.** It
    stood in both places.
53. **What the operator decided is in the normal text colour.** It was as faint as the evidence.
54. **A refusal is scrolled into view and has a Dismiss button.** On a narrow window it was said out of
    sight of the button that was pressed, and it stayed until the next action.
55. **A long word breaks inside its card, in a pull request's ask too.** It ran out of the card and
    was cut.
56. **A press disables the panel's buttons, and the tab is drawn again only on the answer.** Drawing
    all of it before the request was sent did the work twice.
57. **A success is marked for screen readers (`role="status"`), and the focus goes to its line or to
    the panel's heading.** The button that was pressed is gone after the redraw. No screen reader was
    tried.

**The tests**

58. **Every event in a test of the note is built by the real emitter or by `events.append`.** Events
    written by hand had shapes the log never holds, and hid entries 31 and 42.
59. **The isolation test's walk proves at its end that no text of a suggestion is in the event log,
    and that one that was not added is in no commit.** The design promises where the words stay, and
    nothing held it.
60. **The build's sandbox was measured again in the same release, on Claude Code 2.1.358.** Doctor
    asks for it after an upgrade of Claude Code, and the new release refuses a redirect into a
    protected file before it runs.

**After the last review**

61. **A note whose tries are used up waits for the next Monday, or for the operator to ask.** A job
    may have one more key, `gaveUp`, which the engine calls when the tries are used up; the note's
    records the week as looked at and drops the request. Trying again every UTC day could cost up to
    14 paid runs a week, and what was agreed is one run a note and at most one more try. (Changes
    entry 4 and section 3.)
62. **The note counts its failed runs in the log as well, since the request or since Monday six
    o'clock.** The engine counts per UTC day, so one failure before midnight and two after it were
    three paid runs.
63. **A recorded week up to seven days ahead counts as done, and an earlier one is never written over
    it.** A computer that travels west over Monday morning would pay for the same days again.
64. **A request older than seven days is dropped.** Made before the note was switched off, it would
    start a run months later.
65. **A pull request waits for the operator from when it became theirs, and no longer once it was
    given up on or taken out.** Counted from its arrival at merge, the time in which it was the
    factory's was said to be theirs. While merge is not `on` the two moments are one.
66. **The note reads the compressed months of the log too.** With `log.compressAfterMonths` 1 a week
    around the first of a month looked empty. Entry 14's 90 days are fewer only when
    `log.deleteAfterMonths` is below 5.
67. **An added item that was closed since is said to be closed.** "This is BL-012 in the backlog now"
    left the operator looking for it among the open ones.

**After the first real note (0.27.1)**

68. **The tick writes `plugin-updated` (`from`, `to`) when the plugin's version is not the last
    tick's** (`state.plugin`, `factory._note_update`). The first note of a real project
    (28 December 2026) had three suggestions about troubles, and two of them were about something
    0.23.1 had ended two days before. The log did not say when the code changed. One event at the
    change is enough: any other event's version is that of the last update before it.
69. **A sign that has not come back since is marked (`since`), never left out by code.** Releases
    can come several a day, so "an update came after it" says little alone. `TRIES_LEAST` (5) tries
    in which it could have happened again are needed, counted by kind: runs of the same steps that
    worked, reviews, or built changes. Even then an update only may have fixed it.
70. **The line names the first update after the last case and says "an update".** On the real log
    that was 0.22.0, and the repair was in 0.23.1. Naming one as the cure would be a guess.
71. **What the operator decided (`disagreed`, `yours`, `chance`), and a given-up item whose cause is
    not verify, review or merge, is never marked.** No update of the factory changes the first, and
    nothing says what a try of the second would be.
