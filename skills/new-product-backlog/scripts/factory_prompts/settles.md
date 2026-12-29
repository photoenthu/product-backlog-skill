# What the prompts say where nobody will answer a question

This file is not a prompt. Code fills its text into the prompts below (`factory_stages.filled`,
`factory_stages.voiced`) while `decisions.settledBy` in the project's factory config is `factory`
and the stage's mode is `on`. Otherwise the lines `{settles}` are taken out and the prompts say
nothing of it.

It is read as `noticed.md` is: a section starts at a line `## <prompt name>`, and a line
`{settles}` inside it separates one part from the next. `build` and `build_full` hold the same
text, and a test compares them.
## build
- In this project the operator has left such choices to you. So do not stop on one: choose what is
  easiest to undo later, build it, and record it in `choices`. Answer `blocked` only when the item
  cannot be built whatever is chosen: something it needs does not exist, or it contradicts itself.
## build_full
- In this project the operator has left such choices to you. So do not stop on one: choose what is
  easiest to undo later, build it, and record it in `choices`. Answer `blocked` only when the item
  cannot be built whatever is chosen: something it needs does not exist, or it contradicts itself.
## questions
In this project nobody answers the open questions: the option you recommend is taken at once, also
where a choice is hard to undo. So recommend what you would stand behind with nobody to ask. Between
two options that both serve the item, recommend the one that is easier to undo later, and one that
keeps what is there over one that replaces or deletes it. Say in `why` what speaks for it. Still
mark `irreversible` where it is true: the finished change is then looked at with that in mind.

