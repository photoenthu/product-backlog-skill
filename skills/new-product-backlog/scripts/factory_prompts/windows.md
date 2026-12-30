## On this computer

This computer runs Windows, and the Bash tool is the Bash of Git for Windows. Nobody can
approve a command here, and one that Claude Code cannot check by itself is refused. When a
command is refused, do not look for a way round the refusal: do the same with a tool below.

- To make or change a file, use the Write and Edit tools, never `sed -i` or a redirect to a
  path that is not plainly inside this folder.
- To look at files, use the Read, Grep and Glob tools. A command that names a path outside
  this folder, `..` included, is refused.
- To run code of your own, write it to a file in this folder, run the file, and delete it
  before you commit. `python -c "..."`, loops and `$(...)` are refused.
- Give one plain command at a time. The project's own test, build and package commands work
  as they are written in `verify`.

Nothing seals this folder off, so these rules are yours to keep, in every program you write
or run as well: read and change nothing outside this folder, use no login or key of this
account, start nothing that goes on running after your work, touch no scheduled task, and
fetch nothing from the internet but the packages the project's own commands install.
