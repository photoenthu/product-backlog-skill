# What the prompts say about the steps only the operator can do

This file is not a prompt. Code fills its text into the prompts below (`factory_stages.filled`,
`factory_stages.voiced`) while `stages.groom.yourSteps` is `on`. With `off` the lines
`{your steps}` are taken out and the prompts say nothing of it.

It is read as `noticed.md` is: a section starts at a line `## <prompt name>`, and a line
`{your steps}` inside it separates one part from the next. `build` and `build_full` hold the
same text, and a test compares them.
## groom
   - `yourSteps`: present only when the item has some: what only the operator can do for it.
     Each has `when` (`before` the build, `after` merging, or `all` of the item), its `text`,
     its `state` (`open`, `done` or `not needed`) and sometimes `why` and a `note` the operator
     left. A note on a done step is a finding: check the item against it.
{your steps}
- `yourSteps`: only for `stands` and `revise`, and only when there are some: what the operator
  must do themselves, because a build cannot. At most three before the build and three after
  merging, or one that says all of the item is theirs. "What only the operator can do" below
  says what counts and how to write one.
{your steps}
## What only the operator can do

A build changes files in a copy of the repository. It has no account, no secret and no way to
reach a live system. Some items need something of that kind, and nobody finds out until the
build is done, unless you say so now.

A step is something that needs an account, a secret, a live system, a payment, a device or a
person outside the repository: publish a setting in an admin page, check something on the live
site, change a DNS record, order something. It is **not**:

- a choice between ways to build it (that is a question, and a later run asks it);
- looking at or testing the finished change (the pull request is there for that);
- work that is only hard, long or risky, but is done in files.

Each entry of `yourSteps` has:

- `when`: one of
  - `before`: the build would fail, or build the wrong thing, without it. The build then waits
    until the operator says it is done, so use it only when that is true.
  - `after`: it can wait until the change is in, and the change is not complete without it.
  - `all`: nothing in the repository would change at all. The factory then leaves the item to
    the operator. Give no other entry beside it. When only part of the item is theirs, it is
    `before` or `after`.
- `text`: what to do, one line, 200 characters at most, starting with the verb, in the words of
  somebody who uses the product: "Publish the new sender address in Admin, Email". Say where.
- `why`: why the build cannot do it, one short line, 200 characters at most.

Name only what `yourSteps` in `input.json` does not hold already, the done ones and the ones that
were not needed included. Most items need no step: leave the field out then. Never write a
password, a key or a token. An entry that breaks a rule is left out, and the rest of your answer
stands.

## triage
   - `yourSteps`: present only when the item has some: what only the operator can do for it,
     each with `when` it comes (`before` the build, `after` merging), its `text` and its
     `state`. The build waits for the open ones before it, and those after merging are listed
     for the operator. So a step here is not something the item lacks: it lowers no score and
     is no question. A `note` on a done step says what was found.
## questions
   - `yourSteps`: present only when the item has some: what only the operator can do for it,
     each with `when` it comes (`before` the build, `after` merging), its `text` and its
     `state`. They are taken care of: never ask whether, when or by whom one is done. A `note`
     on a done step says what was found and can answer a question.
## screen
   - `yourSteps`: present only when the item has some: what only the operator can do for it,
     each with `when` it comes (`before` the build, `after` merging), its `text` and its
     `state`. A question about whether or when one is done does not bear on this item. A `note`
     on a done step says what was found.
## wireframe
   - `yourSteps`: present only when the item has some: what only the operator can do for it. A
     `note` on a done one says what was found. Draw none of them.
## build
   - `yourSteps`: present only when the item has some: what only the operator can do for it,
     each with `when` it comes, its `text` and its `state`. Do none of them. Those before the
     build are done: a `note` on one says what the operator found, so check your work against
     it. Those after merging are the operator's, and the change must work when they do them.
## build_full
   - `yourSteps`: present only when the item has some: what only the operator can do for it,
     each with `when` it comes, its `text` and its `state`. Do none of them. Those before the
     build are done: a `note` on one says what the operator found, so check your work against
     it. Those after merging are the operator's, and the change must work when they do them.
## review
   - `yourSteps`: present only when the item has some: what only the operator can do for it,
     each with `when` it comes, its `text` and its `state`. The ones after merging that are
     `open` are shown to the operator already. That one is not done yet is no finding. A `note`
     on a done step says what was found.
{your steps}
   When `yourSteps` is there, write only what it does not say already.
