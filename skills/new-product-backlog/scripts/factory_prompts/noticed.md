# What the prompts say about work a run came across and did not do

This file is not a prompt. Code fills its text into the build's, the review's and the four
sub-agents' prompts (`factory_stages.filled`) while `stages.build.noticed.mode` is `on`. With
`off` the lines `{noticed}` are taken out and the prompts say nothing of it.

It is read as `instructions_notes.md` is: a section starts at a line `## <prompt name>`, and a
line `{noticed}` inside it separates one part from the next. `build` and `build_full` hold the
same text at the same places, and a test compares them.
## build
   - `backlogItems`: every other item of the project's backlog, each with its `id`, `name`
     and `status`. It is only for `noticed` (see "What to return"): what is on it is known.
   - `noticedBefore`: what an earlier build of this item put into `noticed` and nobody has
     added to the backlog yet.
{noticed}
- `noticed`: at most 3 defects or gaps you met while working and did not fix, the most
  serious first. Code adds them to the project's backlog once this change is in, and a later
  build does them, so write each for somebody who has not seen this build. Something that has
  nothing to do with this item belongs here too. Do not go looking for some: hand over what
  you came across, and leave the field out when there is nothing.
  - When `noticedBefore` holds something, your list takes its place. Hand over again, in the
    same words, each entry that still holds. Leave out what is fixed now or was wrong, and
    answer with an empty list when nothing is left.
  - Say nothing of an entry in any other field of your answer. Those texts go into the pull
    request, which may be public, and an entry can describe a weakness nobody has fixed yet.
  - What this item needs is never an entry. Do it now. The review checks this list for it.
  - Not an entry either: a step only the operator can take, a check after a deploy, a text
    for an instruction file, anything a decision or an assumption settled, a matter of
    taste, and what an item in `backlogItems` covers, a `discarded` one included. What a
    reader of this change should know and nobody has to build goes into `followUps`.

  Each entry has all of these, each text on one line:
  - `kind`: `defect` (something works wrongly) or `gap` (something is missing).
  - `name`: a name for the new backlog item that says what is to be done, 120 characters at
    most.
  - `problem`: what is wrong and who meets it, 400 characters at most.
  - `where`: one to three files it is about, as paths from the repository's root with no line
    number. Each must exist in your last commit, or at `base` when you answer `blocked`.
  - `seen`: how you know: what you read or ran, 300 characters at most.
  - `whyNot`: why you did not do it here, 300 characters at most.

  Code leaves out an entry that breaks one of these rules. It never makes your answer fail.
## build_full
   - `backlogItems`: every other item of the project's backlog, each with its `id`, `name`
     and `status`. It is only for `noticed` (see "What to return"): what is on it is known.
   - `noticedBefore`: what an earlier build of this item put into `noticed` and nobody has
     added to the backlog yet.
{noticed}
- A sub-agent may report a defect or a gap it came across and that its task does not cover.
  You decide what becomes of it: what the item needs is done in this build, and the rest can
  go into `noticed` (see "What to return"), after you checked it against the source.
{noticed}
- `noticed`: at most 3 defects or gaps you met while working and did not fix, the most
  serious first. Code adds them to the project's backlog once this change is in, and a later
  build does them, so write each for somebody who has not seen this build. Something that has
  nothing to do with this item belongs here too. Do not go looking for some: hand over what
  you came across, and leave the field out when there is nothing.
  - When `noticedBefore` holds something, your list takes its place. Hand over again, in the
    same words, each entry that still holds. Leave out what is fixed now or was wrong, and
    answer with an empty list when nothing is left.
  - Say nothing of an entry in any other field of your answer. Those texts go into the pull
    request, which may be public, and an entry can describe a weakness nobody has fixed yet.
  - What this item needs is never an entry. Do it now. The review checks this list for it.
  - Not an entry either: a step only the operator can take, a check after a deploy, a text
    for an instruction file, anything a decision or an assumption settled, a matter of
    taste, and what an item in `backlogItems` covers, a `discarded` one included. What a
    reader of this change should know and nobody has to build goes into `followUps`.

  Each entry has all of these, each text on one line:
  - `kind`: `defect` (something works wrongly) or `gap` (something is missing).
  - `name`: a name for the new backlog item that says what is to be done, 120 characters at
    most.
  - `problem`: what is wrong and who meets it, 400 characters at most.
  - `where`: one to three files it is about, as paths from the repository's root with no line
    number. Each must exist in your last commit, or at `base` when you answer `blocked`.
  - `seen`: how you know: what you read or ran, 300 characters at most.
  - `whyNot`: why you did not do it here, 300 characters at most.

  Code leaves out an entry that breaks one of these rules. It never makes your answer fail.
## review
     - `noticed`: defects and gaps the build came across and did not fix, each with its
       `kind`, `name`, `problem`, `where`, `seen` and `whyNot`. Code adds them to the
       project's backlog once this change is in. They are the build's claim, not a fact.
{noticed}
   - `backlogItems`: every other item of the project's backlog, each with its `id`, `name`
     and `status`. It is only for your own `noticed` (see "What to return"): what is on it is
     known.
   - `noticedBefore`: what an earlier review of this item put into `noticed` and nobody has
     added to the backlog yet.
{noticed}
   Go through the build's `noticed` too. An entry the item itself needs was not to be put off:
   it goes into `unfinished`.
{noticed}
- `noticed`: at most 3 defects or gaps you came across that this change neither made nor has
  to fix, the most serious first. Code adds them to the project's backlog once this change is
  in, and a later build does them, so write each for somebody who has not seen this review.
  Do not go looking for some: hand over what you came across, and leave the field out when
  there is nothing. It changes nothing about your verdict.
  - When `noticedBefore` holds something, your list takes its place. Hand over again, in the
    same words, each entry that still holds. Leave out what is fixed now or was wrong, and
    answer with an empty list when nothing is left.
  - Say nothing of an entry, yours or the build's, in any other field of your answer. Those
    texts go into the pull request, which may be public, and an entry can describe a weakness
    nobody has fixed yet. The one exception is an entry that this item itself needs: it goes
    into `unfinished`.
  - Never an entry: what this change breaks or leaves out (a finding, or `unfinished`), what
    the build's own `noticed` holds already, a step only the operator can take, a check after
    a deploy, a text for an instruction file, anything a decision or an assumption settled, a
    matter of taste, and what an item in `backlogItems` covers, a `discarded` one included.

  Each entry has all of these, each text on one line:
  - `kind`: `defect` (something works wrongly) or `gap` (something is missing).
  - `name`: a name for the new backlog item that says what is to be done, 120 characters at
    most.
  - `problem`: what is wrong and who meets it, 400 characters at most.
  - `where`: one to three files it is about, as paths from the repository's root with no line
    number. Each must exist in the tree you read.
  - `seen`: how you know: what you read, 300 characters at most.
  - `whyNot`: why it does not belong to this change, 300 characters at most.

  Code leaves out an entry that breaks one of these rules. It never makes your answer fail.
## build_agents/explorer

When you come across a defect or a gap that has nothing to do with your question, name it at
the end of your report, with its path. Do not go looking for some.
## build_agents/architect

When you come across a defect or a gap that this item does not need fixed, name it at the end
of your report, with its path. Do not go looking for some.
## build_agents/implementer

When you come across a defect or a gap that your task does not cover, do not fix it: name it at
the end of your report, with its path. Do not go looking for some.
## build_agents/reviewer

When you come across a defect or a gap that this change neither made nor has to fix, name it at
the end of your report, apart from your findings, with its path. Do not go looking for some.
