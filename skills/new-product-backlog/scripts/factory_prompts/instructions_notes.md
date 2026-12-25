# What five prompts say about the project's instruction files: the mode `notes`

This file is not a prompt. Code fills its text into `build.md`, `build_full.md`,
`review.md`, `build_agents/implementer.md` and `build_agents/reviewer.md`
(`factory_stages.filled`) while `stages.build.instructions` is `notes`: a build may not
change a `CLAUDE.md` or an `AGENTS.md`, and leaves notes instead. `instructions_edit.md`
holds the same sections for the other mode.

How it is read. A section starts at a line `## <prompt name>` and ends at the next line
that starts with two hashes and a space. A prompt holds one line that reads
`{instructions}` and nothing else for each part of its section. Inside a section the
same line separates one part from the next: the first part takes the place of the
prompt's first such line, the second of its second. Every line of a part is prompt
text, a blank line too, so no blank line stands before a section's heading. A part with
no line removes the prompt's line.

These parts are the sentences the prompts held in release 0.18.1, word for word. A test
compares every prompt filled from this file with a kept copy, byte for byte: `review.md`
with its text of release 0.20.0, which brought the ask, and the other four with their
0.18.1 text. Change nothing here unless that test's fixtures change with it.
## build
{instructions}
- `docNotes`: at most 3 things the project's instruction files should say after this
  change. You cannot change those files (they are in `protected`), so the operator adds
  each note. Each has:
## build_full
{instructions}
- `docNotes`: at most 3 things the project's instruction files should say after this
  change. You cannot change those files (they are in `protected`), so the operator adds
  each note. Each has:
## review
     - `docNotes`: what the build says the project's instruction files (`CLAUDE.md`,
       `AGENTS.md`) should say after this change, each with the `file` and the `text`.
       A build cannot change those files: the operator adds each note.
{instructions}
5. A changed or deleted existing test, a version change, or a change outside the brief's
   scope is a finding. So is a change that does not follow a decision. When the change
   adds something the project's instruction file lists by rule (a new command in a list
   of commands, a new file in a list of files) and `docNotes` is empty, that is a
   `should` finding.
{instructions}
   - `pass` only with no blocker, no criterion `not-met` and nothing in `unfinished`.
   - `changes` when the builder can fix it from your answer alone: a blocker, or what
     is unfinished.
{instructions}
{instructions}
`verdict` and `reason` are required; the other fields are optional. Every text is one
plain line: no line break, no code fence. No other field is allowed. Code checks every
field, its length, and that every finding names a real file. `changes` must carry at
least one `blocker` or one entry in `unfinished`; `pass` must carry no `blocker`, no
criterion `not-met` and nothing in `unfinished`. A result
that fails a check is thrown away.
## build_agents/implementer
## build_agents/reviewer
