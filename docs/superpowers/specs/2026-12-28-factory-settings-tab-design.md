# Factory: a settings tab with a form

The factory's settings get a tab of their own, with a proper control and a plain sentence of help
for each one. The box of JSON at the bottom of the Factory tab goes. The maintainer asked for this
on 2026-12-28, chose the layout from three clickable concepts the same day, and asked for a search
box in it. Release **0.27.0**.

## Why

- The settings are one text box of about 200 lines of JSON. An operator has to know every key, its
  values and its limits, and one missing comma refuses the whole save.
- The box is the last panel of the Factory tab, below everything else.
- **It can undo a change made elsewhere.** It saves the whole file, as it was when the page loaded.
  A setting changed meanwhile on the command line is put back without a word.

## Ways considered

| Way | Why, or why not |
|---|---|
| **The path beside the form** | Chosen. The list shows every step and how much it may do alone. One topic is open at a time, so there is little to scroll. |
| The path opened in place | Quick for changing several switches, but the page grows with every step that is opened. |
| One searchable sheet | Finds anything, but scrolls the most. Its search box is taken over. |

## 1. The tab

"Factory settings", the fifth tab, after Decisions, at `#settings`.

- **On top:** the name, one sentence (these settings are for this project only) and the factory's
  on/off switch.
- **On the left:** a search box, then the topics in three groups. A step shows a mark (empty, half,
  full) and its word: Off, Ask me first, On its own. A topic with an unsaved change has a dot.
- **On the right:** the open topic: what it does, its switch with one sentence on what the chosen
  value means, then its settings. Those rarely changed are folded.
- **At the bottom,** only while something is unsaved: what changed, Discard, Save changes.

| Group | Topics |
|---|---|
| The path of an item | Rank the backlog, Pick items to work on, Check the item is ready, Decide how to handle it, Ask you questions, Draw new screens, Build it, Test it, Review it, Merge it |
| Every week | Weekly note |
| For the whole factory | Working hours and pace, Use of your Claude plan, Telegram messages, Changes that need your eye, Repository, Login check and history |

- "Test it" and "Review it" have no switch. They say that they follow "Build it" and link to it.
- "Ask you questions" holds the settings of both of its runs, and the hours a question waits.
- Where "Ask me first" would be untrue the word is another one: "Only show me" for picking items.
- A step that is off keeps its settings, can be edited, and says that they count once it is on.
- In a narrow window the list becomes one drop-down field.

**Every setting is there** except `version`, which no one may change. A test holds it: a setting a
later release adds to the defaults and not to this tab fails the build.

### Search

Typing shows the matching settings on the right, under the name of their topic, and they can be
edited right there. The list keeps only topics with a match and says how many. It looks in the
name, the help, the choices, the topic and the setting's name in the file (`perDay`), so what the
README names can be found. Escape or an empty box brings the open topic back.

A topic with two runs ("Ask you questions") names the run above its settings, in the results too:
otherwise two settings with one name could not be told apart.

## 2. The controls

| Kind of setting | Control |
|---|---|
| A mode, or on and off | a switch showing every choice |
| A number | a field with its unit; a time limit is in minutes, and the file keeps seconds |
| One of a few | a drop-down with everyday words ("As one commit (squash)") |
| A list of names, files or websites | one field a line, with add and delete |
| Commands | a table: name, command, give up after |
| Quiet times | days to press, from, to, time zone |
| The three sizes of a build | a table: built by, model, cost, time, steps |
| Kinds of change for merging | a name and its file patterns |
| Subjects to watch for | one fold each, with its words and file patterns |

- A simple setting that differs from its default says so and offers "Use the default".
- **Time zones** come from the computer's own list, and typing narrows it.
- **Subjects to watch for** shows the built-in ones and the project's own. Changing a built-in one
  stores the project's copy of it, starting from the list in force now, and "Use the built-in list"
  removes that copy. Emptying both lists of a subject means it is no longer watched for, and the
  tab says that before the save.
- **A kind of change** that is renamed or deleted is renamed or deleted among the kinds the factory
  may merge, in the same save.
- **Look for work every** takes effect only after the job is installed again. After such a save the
  tab shows the exact command with a Copy button.

## 3. Saving

The page sends only what changed, and what it was before:

`POST /api/factory/settings` with
`{"changes": [{"path": ["stages", "select", "perDay"], "was": 3, "to": 4}]}`

Inside the write lock, the server loads the file, applies the changes, checks the whole and writes
it once. All of it is saved or none.

- **Changed elsewhere.** If a setting's value is not its `was`, the save is refused (409). The tab
  names the setting, shows both values and asks which to keep. A change to any other setting is no
  obstacle, and is kept.
- **A path that is no setting** is refused. So is `version`.
- The event `config-changed` and the commit of the file stay as they are.

This route takes the place of `PUT /api/factory/config`. The Factory tab's on/off button uses it
too, so it no longer writes back old settings either. A page left open from before the upgrade gets
a clear refusal that says to reload.

**Mistakes.** The page checks a number while it is typed and says beside the field what is allowed.
Everything else is checked by the validator there is now. Its answer names the setting, so the
sentence is put beside that field, and the topic is opened. One it cannot place is shown on top.

**Unsaved changes** stay while the operator goes to another tab. Closing or reloading the page asks
first. Nothing redraws this tab by itself: it loads when it is opened, and again when the window
gets the focus while nothing is unsaved.

**A settings file that cannot be read** gives no form. The tab says what is wrong, in which file,
and how to put a repaired one back (`factory config <path> --set <file>`).

## 4. Where things live

- **`factory_settings.py`** (new) holds the topics, every setting's words, control and limits, and
  the two functions the server calls: `shown(path)` (the settings, their defaults, the topics, the
  built-in subjects, the time zones, the install command, whether a Telegram bot is set up) and
  `apply(path, changes)`. It takes no lock; the route does.
- **`GET /api/factory/settings`** sends `shown`. It is apart from `GET /api/factory`, which may
  spend seconds on git.
- **`editor.html`** draws what it is sent and holds no setting's name, help or limit. Its pure
  parts (the search, the list of changes, minutes and seconds, what a number may be) sit between
  sentinels like the other helpers.
- **`factory_store.validate_config` stays the only judge.** The limits in `factory_settings.py` are
  for the page, and a test ties the two.
- The words follow `factory_prompts/voice.md`: no word of the factory's own.

Removed: `fxSettingsPanel`, `fxDraftAfterToggle`, `fxDraftAfterRemove`, `fxUI.configDraft`, the
`.fx-config` style and their tests.

## 5. What does not change

- The settings file, its shape and its defaults. So an older copy of the plugin still reads it.
- `factory config`, with and without `--set`, for scripts and repairs.
- The Factory tab keeps Stop, Resume and the on/off button.
- What is shared by every project on the computer (the Telegram bot, the stop for all factories) is
  not a project's setting and is not here. The Telegram topic says whether a bot is set up.
- Alerts that name a setting by its key in the file keep their words.

## 6. Tests

- Every leaf of the default settings has exactly one setting in the tab, and none is made up.
- For each number, the lowest and the highest value pass the validator and one step beyond fails.
  For each choice, every value passes.
- No factory word in any name or help (the list the asks are held to).
- `apply`: one change, several, a value changed elsewhere, an unknown path, a refused value (nothing
  is written), a renamed kind of change, a built-in subject copied and given back.
- The routes: the save, the 409, the cross-site refusal, the commit of the owned file only.
- The page's pure helpers through node, against Python's answers where both have one.
- By hand in headless Chrome on a temporary project: each kind of control, a save, a refused save, a
  change made elsewhere, search, light and dark, 1280 and 400 pixels, and a hostile name shown as
  text.

## 7. Release

0.27.0. The README, `SKILL.md` and `CLAUDE.md` name the tab instead of the "Settings panel". The
editors already running serve the new page at once and have no such route until they are restarted:
restart both right after the upgrade.

## Not in it

- Presets ("careful", "hands-free"), a history of changes, or copying settings to another project.
- Changing a setting from Telegram.

## Settled while planning

1. **A refused save (409) carries the settings as they are now**, and the names of those that moved.
   The page keeps the operator's unsaved values, marks those settings, and offers "Keep mine" and
   "Take the other". Save waits for that choice.
2. **A value somebody else already set to the same thing is no conflict.**
3. **The save answers with the settings, not with the factory's status**, which may spend seconds on
   git. The Factory tab's on/off button asks for the status after it.
4. **The old address stays, as a refusal** (`PUT /api/factory/config`, 410), so that a page left open
   from before is told to reload and not only "not found". The other way round, a new page beside an
   editor that was not restarted says to restart it.
5. **Blank lines and spaces around a line are dropped** from a list before it is compared or sent.
6. **A new name counts when the field is left**, not at each letter: two kinds of change with one name
   for a moment would be one.
7. **A refusal in the checker's words is put in plain ones** where it names the file's shape and not a
   value ("A name is lower-case letters, digits and hyphens").
8. **A small dot on the tab** says that something in it is not saved.

## Settled while building

1. **A conflict says what differs, part by part**, and a part that only the other side changed is
   taken over at once (`fsMerge`, `fsDiffers`). "Keep mine" on the table of sizes used to undo a
   cell the operator never touched, and showed two blocks of JSON.
2. **The kinds of change and the ticks on them are settled together.** "Take the other" on either
   drops both. A ticked name that is no kind any more is shown, so that it can be unticked.
3. **A refused save (400) carries the settings as they are now**, as a conflict does: the value it
   does not fit with may be one that was changed elsewhere.
4. **A change that equals the file is forgotten** wherever the page takes new settings.
5. **A name that cannot be used stays in its field and holds the save.** A name typed and not added
   yet is kept when the page is drawn again.
6. **The Factory tab's on/off button tells the settings tab**, which loads nothing while it holds
   unsaved changes.
7. **The help was read against the code that uses each setting**, and 14 sentences changed: what
   the two limits of "Pick items to work on" count, what "On its own" may close by itself, which
   messages are not sent later, and that a long build needs a long gap between quiet times.
   "Ask me first" on "Merge it" notes in the item's record whether the factory would have merged;
   no screen shows it.
8. **Two faults outside the tab were fixed on the way.** A settings file that is not UTF-8 ended the
   request without an answer. The budget left out a month that was already compressed, which is
   what "Compress history after: 1 month" leads to.
9. **Tried in headless Chrome only**, on a temporary project: each kind of control, a refused save,
   a change made elsewhere, the search, the file that cannot be read, light and dark, 1280, 820 and
   400 pixels. Not tried: another browser, a screen reader, a phone.
