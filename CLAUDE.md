# CLAUDE.md — product-backlog-skill

## Git workflow: solo developer, work directly on `main`

Single maintainer. **No feature branches, no PRs.** Commit straight to `main` and push.

This deliberately overrides two defaults: the harness's "if on the default branch,
branch first," and the global CLAUDE.md's deploy-from-main discipline (which is about
*production deploys* — this repo publishes a plugin, and `main` IS the release channel).
Don't create a branch unless explicitly asked.

Commit → run tests → push. Push without asking; the user has standing authorization.

## Releasing: bump THREE version fields, always together

Any change to skill behaviour is a release. Three fields must move in lockstep:

| File | Field |
|---|---|
| `.claude-plugin/plugin.json` | `version` |
| `.claude-plugin/marketplace.json` | `metadata.version` |
| `.claude-plugin/marketplace.json` | `plugins[0].version` |

**`marketplace.json` is what installed copies read to detect an update.** Bumping only
`plugin.json` ships code that other machines will never auto-update to — they'll report
"already up to date" while running the old version. Verify before pushing:

```bash
python3 -c '
import json
pv = json.load(open(".claude-plugin/plugin.json"))["version"]
m  = json.load(open(".claude-plugin/marketplace.json"))
assert pv == m["metadata"]["version"] == m["plugins"][0]["version"], "version fields out of sync"
print("all three in sync at", pv)'
```

## Tests — run all four before every push

```bash
node tests/editor_filters.test.mjs && node tests/editor_prompts.test.mjs && \
node tests/parse_feature_cell.test.mjs && \
python3 -m unittest discover -s tests -p "*_test.py"
```

Pure stdlib both sides — no npm install, no pip install, no test runner config.

Don't write `<tests> | tail -3 && git commit`: the pipe hides a failing exit code and the
commit goes through. Run the tests, read the result, then commit.

## `editor.html` gotchas

- **`applyFilters()` must stay self-contained.** It sits between `// <applyFilters>` and
  `// </applyFilters>`; `tests/editor_filters.test.mjs` extracts that block by regex and
  `eval`s it in isolation. It cannot reference anything defined outside the sentinels
  (e.g. `todayStr()`) — inject such values via `opts` instead.
- **The DOM layer has no automated harness.** Both `.mjs` suites test extracted pure
  functions only. Verify UI wiring by driving the real page in headless Chrome over CDP
  (`--headless=new --remote-debugging-port=N`, then `/json/list` → `Runtime.evaluate`).
- **Top-level `const state` is a lexical global, not `window.state`.** In `Runtime.evaluate`,
  probe with `typeof state !== "undefined"`; `window.state` is always `undefined`.
- **`Page.navigate` to the same URL with a different `#hash` does not reload** (it is a
  same-document navigation). Use `Page.reload` when a CDP check needs a fresh page.
- **Tabs are `#view-backlog` / `#view-prioritize`**, switched by `setView()` and mirrored
  in `location.hash` (`#prioritize`). The other pure helpers with sentinels
  (`prioritizePrompt`, `proposalDecisions`, `projectedDistribution`) follow the same
  self-contained rule as `applyFilters()` and are extracted by `editor_prompts.test.mjs`.
- All DOM is built via `createElement`/`textContent` (the `h()` helper). Never `innerHTML`
  with item text. Style is ES5-flavoured: `function () {}` not arrows, 2-space indent.

## `templates/backlog-helpers/`: copy-in skills, not plugin skills

Seven skills (six execution skills, formerly the separate `photoenthu/backlog-helpers`
repo and merged here with history via `git subtree`, plus `auto-prioritize`) that users
copy into **their** project's `.claude/skills/`. Keep them there, under the `.claude/` layout:

- They resolve their bundled scripts at `<git-root>/.claude/skills/<skill>/scripts/`, so
  moving them into the plugin's `skills/` would break `apply_groom.py` / `preflight.py`.
- They find the CLI at `~/.claude/plugins/cache/product-backlog-skill/product-backlog/*/…`.
  Renaming the marketplace or plugin breaks every installed copy.
- `tests/backlog_helpers_templates_test.py` runs both scripts against the real CLI. A CLI
  flag or JSON-shape change that fails it is a breaking change for these templates.
- `tests/skill_frontmatter_test.py` checks their frontmatter too.
- The editor's Groom prompt (`groomPrompt()` in `editor.html`) invokes `/backlog-analyzer`
  by name, and `prioritizePrompt()` invokes `/auto-prioritize`. Rename one, update the other.
- `auto-prioritize` has no script of its own: it drives `prioritize-context`,
  `prioritize-propose` and `prioritize-learn`. `AutoPrioritizeContractTest` in the templates
  test pins the JSON shapes and output lines its `SKILL.md` relies on.
- Changing them is a release (bump the three version fields): users copy from the plugin cache.

## `backlog-setup`: one owner for install state

`skills/backlog-setup/` is a plugin skill (not a template) that installs, upgrades and
checks a project's backlog tooling. `scripts/setup.py` is the deterministic half; the
`SKILL.md` does the reviewing, the interview and the report.

- **`setup.py` owns `.claude/backlog-helpers.lock.json`** (the per-file hashes of each
  installed skill) and the eight-case state table in the spec
  (`docs/superpowers/specs/2026-12-12-backlog-setup-design.md`). `tests/backlog_setup_test.py`
  pins every case. Change a case there and in the test together.
- **A copy in state `review` is never written by the script.** Only Claude edits it, one
  approved change at a time, then calls `record`. That is the promise to projects whose
  copies hold their own instructions (the Day Trading Bot's do). Keep it.
- **Changing a template is how an upgrade reaches projects.** The next `inspect` there
  sees `outdated` (untouched copy, replaced) or `review` (changed copy, proposed). A new
  file under a template skill is picked up automatically.
- `setup.py` finds its repo from its own path, so it runs the same from the plugin cache,
  a clone (`~/.claude/product-backlog-skill`, written into `cli_path` as `$HOME/...`) or
  this working tree. It has no YAML parser: the profile is read by a line reader that
  knows four scalars, the top-level blocks and `TODO` values. Don't grow it into a parser.
- The walkthrough that used to be a paste-in prompt in the templates README lives only in
  `SKILL.md` Step 5 now. Don't reintroduce a second copy.
- Trial a change to the skill with fresh subagents on throwaway repos in at least three
  states (empty, half-installed with an edited copy, complete) before releasing it.

## `backlog.py` CLI signature

Every subcommand takes the backlog **path as a positional argument**, first:

```bash
python3 skills/new-product-backlog/scripts/backlog.py add "$F" --name "X" --dnbb 2099-01-01
python3 skills/new-product-backlog/scripts/backlog.py add "$F" --name "Y" --depends BL-001
python3 skills/new-product-backlog/scripts/backlog.py serve "$F" [--port N] [--no-commit] [--commit-delay SECONDS]
python3 skills/new-product-backlog/scripts/backlog.py prioritize-propose "$F" --scores scores.json
```

The dependency flag is `--depends`, **not** `--deps`. `add` auto-creates the file and
`docs/backlog/` if missing, so it bootstraps a fresh project with no `init` step.

**Python is the only writer** for `product-backlog.json`. Never hand-edit it with sed,
Edit, or Write — that bypasses the schema validator and atomic write.

`backlog.py`'s `__version__` is the CLI's own interface version (`1.1`), separate from the
plugin version. Bump it when a subcommand or flag is added; `SKILL.md`, `README.md` and
`test_version_flag` all quote it.

## Auto-prioritize: one module owns the formats

`scripts/prioritize.py` is the single implementation of the outcome-goals path, the
proposal file, the learnings file and the bucketing. The CLI (`prioritize-*`) and the
server (`/api/prioritize/*`) both call it; neither parses those files itself. Change a
shape there and nowhere else, then update `AutoPrioritizeContractTest` and the tab.

- **The AI scores, the code buckets.** Thresholds, ceilings, the low floor and blocker
  inheritance are in `build_proposal`. Its invariant, an open item is never below an open
  item that depends on it, has a test; keep it true if you touch the ordering.
- **The skill never writes a priority.** Accepted changes go through the server's
  `decide` route, which calls `core.edit_item` and one `core.save`.
- **The operator's own decisions are held in code, not by prompt.** `standing_decisions()`
  finds each open item still at the level its latest learning event put it at;
  `build_proposal(..., decisions=…)` moves such an item to `held` unless its scores entry
  carries `reconsider`. This was prose in the skill at first, and a trial agent faked
  scores to comply. Keep the AI's scores honest and the hold deterministic.
- **Trial a skill change with a fresh subagent** on a throwaway repo (`backlog.cli_path`
  in the profile pointed at this checkout) before releasing it. Both rounds of that
  found problems no unit test could.
- **`proposal.json` is git-ignored on purpose** (by the `.gitignore` written beside it). A
  pending proposal must not dirty the tree.
- Learning ids (`L-NNN`, `P-NNN`) come from counters in the file and are never reused,
  unlike `BL-NNN` after a hard-delete of the highest id.

## `gitsync.py`: commit by explicit path, only ever

`serve` commits the editor's own writes (15 s after the last one, and on shutdown). The
user works on `main` alongside coding sessions, so the one rule that must never break:

- `git add -- <untracked owned paths>` then `git commit -m … -- <owned changed paths>`.
  **Never** `git add -A`, `git add .` or `commit -a`; never push; never `--no-verify`.
- `IsolationTest.test_only_owned_files_are_committed` proves another session's staged,
  unstaged and untracked files survive untouched. If it fails, stop and fix it first.
- The owned set is `prioritize.owned_paths()`. A new file the editor writes must be added
  there, or it will sit uncommitted (or, if written elsewhere, be nobody's).
- Every server route that writes calls `_note(line)` after the write succeeds. A new
  write route without it produces edits that never get committed.
- The server's write lock **is** `committer.lock`; `flush()` takes it. Never call
  `flush()` while holding it.
