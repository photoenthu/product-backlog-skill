// Guards the EXACT text the editor copies to the clipboard: the per-item
// Auto / Semi buttons, the kebab's Groom modal, and the header's batch
// Implement button. These strings are a contract with the executing skills —
// a typo here silently hands the user a prompt that won't trigger anything.
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";

const html = readFileSync(
  new URL("../skills/new-product-backlog/templates/editor.html", import.meta.url),
  "utf8",
);

// Pull one `// <name> … // </name>` block out of the template and evaluate it
// as a standalone function, so these assertions run without a browser.
function extract(name) {
  const re = new RegExp("// <" + name + ">([\\s\\S]*?)// </" + name + ">");
  const m = html.match(re);
  assert.ok(m, name + " sentinel block not found in editor.html");
  const src = m[1].trim().replace(new RegExp("^function\\s+" + name), "function");
  return eval("(" + src + ")");
}

const backlogPrompt = extract("backlogPrompt");
const groomPrompt = extract("groomPrompt");
const implementPrompt = extract("implementPrompt");
const sortBacklogIds = extract("sortBacklogIds");
const prioritizePrompt = extract("prioritizePrompt");
const proposalDecisions = extract("proposalDecisions");
const projectedDistribution = extract("projectedDistribution");
const factoryHealth = extract("factoryHealth");
const fxDraftAfterToggle = extract("fxDraftAfterToggle");
const fxBudgetRows = extract("fxBudgetRows");
const fxHoldResumable = extract("fxHoldResumable");
const fxReviewCard = extract("fxReviewCard");
const fxReadyRows = extract("fxReadyRows");
const fxStaleRows = extract("fxStaleRows");
const fxShareText = extract("fxShareText");
const fxDailyText = extract("fxDailyText");
const fxParkedRows = extract("fxParkedRows");
const fxEventText = extract("fxEventText");
const fxDraftAfterRemove = extract("fxDraftAfterRemove");

/* ---------- Whole-script parse guard ----------
 *
 * Everything above only extracts and evaluates four ~10-line sentinel blocks
 * out of a 45,000-character <script>. That extraction is blind to the other
 * ~99% of the script: a syntax error anywhere outside a sentinel block, a
 * call site that got typo'd (e.g. `groomPromt(...)`), or a helper that is
 * defined but never wired to any button, would all sail through every
 * assertion above while leaving the real page's boot() throwing at parse or
 * runtime time and the table rendering as a blank shell. This suite is the
 * named gate after every editor change, so it needs to at least catch that
 * class of failure — hence the two checks below. */

// Pull the single inline <script> block out of the template.
const scriptMatch = html.match(/<script>([\s\S]*?)<\/script>/);
assert.ok(scriptMatch, "editor.html: <script> block not found");
const scriptSource = scriptMatch[1];

// `new Function(...)` compiles the source without executing it, so a syntax
// error anywhere in the script — not just inside the four sentinel blocks —
// throws here. It never touches `document`/`window`, so this is safe outside
// a browser. Do NOT eval() or run this: we only want the parse check.
assert.doesNotThrow(
  () => new Function(scriptSource),
  "editor.html's <script> block failed to parse — boot() would never run " +
    "and the page would render as a blank table shell",
);

// Each helper must appear at least twice in the source: once for its
// `function name(...)` definition and at least once more for a real call
// site. A count of exactly 1 means the helper is defined but never called
// (dead code, or its call site was renamed/typo'd elsewhere in the script) —
// a bug the sentinel-block extraction above can never see, since it only
// looks at the helper's own definition. `>=` rather than `=== 2` because a
// helper legitimately gaining a second call site later must not fail this.
for (const name of ["backlogPrompt", "groomPrompt", "implementPrompt", "sortBacklogIds",
                    "prioritizePrompt", "proposalDecisions", "projectedDistribution", "factoryHealth", "fxDraftAfterToggle", "fxBudgetRows",
                    "fxHoldResumable", "fxReviewCard", "fxReadyRows", "fxStaleRows", "fxShareText",
                    "fxDailyText", "fxParkedRows", "fxEventText", "fxDraftAfterRemove"]) {
  const occurrences = scriptSource.split(name + "(").length - 1;
  assert.ok(
    occurrences >= 2,
    `${name}: expected >= 2 occurrences of "${name}(" (one definition + at ` +
      `least one call site) but found ${occurrences} — this means ${name} ` +
      "is defined but never called, or its call site was renamed/typo'd",
  );
}

/* ---------- Auto / Semi / No Research (pre-existing contract) ---------- */

// Auto -> pr-from-backlog
assert.equal(
  backlogPrompt("BL-001", "auto"),
  "Implement BL-001 using pr-from-backlog.",
);

// Semi -> semiauto-backlog-execution
assert.equal(
  backlogPrompt("BL-001", "semi"),
  "Implement BL-001 using semiauto-backlog-execution.",
);

// No Research -> no-research-backlog-execution
assert.equal(
  backlogPrompt("BL-001", "none"),
  "Implement BL-001 using no-research-backlog-execution.",
);

// The id is substituted, not hardcoded.
assert.equal(
  backlogPrompt("BL-042", "auto"),
  "Implement BL-042 using pr-from-backlog.",
);
assert.equal(
  backlogPrompt("BL-137", "semi"),
  "Implement BL-137 using semiauto-backlog-execution.",
);
assert.equal(
  backlogPrompt("BL-88", "none"),
  "Implement BL-88 using no-research-backlog-execution.",
);

// Ids wider than 3 digits still round-trip verbatim.
assert.equal(
  backlogPrompt("BL-1000", "auto"),
  "Implement BL-1000 using pr-from-backlog.",
);

// Every prompt ends with a period and names exactly one skill.
for (const mode of ["auto", "semi", "none"]) {
  const out = backlogPrompt("BL-007", mode);
  assert.ok(out.endsWith("."), `prompt should end with a period: ${out}`);
  assert.ok(out.startsWith("Implement BL-007 using "), `unexpected prefix: ${out}`);
}

// No two modes may produce the same prompt.
const execPrompts = ["auto", "semi", "none"].map((m) => backlogPrompt("BL-001", m));
assert.equal(new Set(execPrompts).size, 3, "each exec mode needs its own skill");

// An unknown mode must not fabricate a skill name (`skills[mode]` on a
// prototype key like "constructor" would otherwise stringify a function into
// the prompt). It falls back to auto's skill.
for (const bogus of ["constructor", "toString", "", undefined]) {
  assert.equal(
    backlogPrompt("BL-001", bogus),
    "Implement BL-001 using pr-from-backlog.",
    `unknown mode ${JSON.stringify(bogus)} should fall back to auto`,
  );
}

// Each button in the editor's EXEC_MODES list must map to a real mode: the
// labels and modes are wired here, so a typo'd mode would silently copy the
// auto prompt from a button labelled something else.
const modesBlock = scriptSource.match(/const EXEC_MODES = \[([\s\S]*?)\];/);
assert.ok(modesBlock, "EXEC_MODES list not found in editor.html");
const wiredModes = [...modesBlock[1].matchAll(/mode:\s*"([^"]+)"/g)].map((m) => m[1]);
assert.deepEqual(
  wiredModes,
  ["auto", "semi", "none"],
  "EXEC_MODES must wire exactly the three known modes, in button order",
);
const wiredLabels = [...modesBlock[1].matchAll(/label:\s*"([^"]+)"/g)].map((m) => m[1]);
assert.deepEqual(wiredLabels, ["Auto", "Semi", "No Research"]);

/* ---------- Groom -> backlog-analyzer ---------- */

assert.equal(
  groomPrompt("BL-407", "it looks stale"),
  "Run the /backlog-analyzer skill for BL-407. User's concern/feedback is: it looks stale.",
);

// The id is substituted, not hardcoded; 4-digit ids round-trip.
assert.equal(
  groomPrompt("BL-1042", "no idea if this still matters"),
  "Run the /backlog-analyzer skill for BL-1042. User's concern/feedback is: no idea if this still matters.",
);

// Surrounding whitespace is trimmed off the concern.
assert.equal(
  groomPrompt("BL-1", "   padded   "),
  "Run the /backlog-analyzer skill for BL-1. User's concern/feedback is: padded.",
);

// Interior newlines survive verbatim — a multi-line concern stays multi-line.
assert.equal(
  groomPrompt("BL-2", "first line\nsecond line"),
  "Run the /backlog-analyzer skill for BL-2. User's concern/feedback is: first line\nsecond line.",
);

// A concern that already ends in terminal punctuation must not get a second one.
assert.equal(
  groomPrompt("BL-3", "is this still valid?"),
  "Run the /backlog-analyzer skill for BL-3. User's concern/feedback is: is this still valid?",
);
assert.equal(
  groomPrompt("BL-4", "already fixed."),
  "Run the /backlog-analyzer skill for BL-4. User's concern/feedback is: already fixed.",
);
assert.equal(
  groomPrompt("BL-5", "this is nonsense!"),
  "Run the /backlog-analyzer skill for BL-5. User's concern/feedback is: this is nonsense!",
);
assert.ok(
  !/\.\.$/.test(groomPrompt("BL-6", "trailing period.")),
  "must never produce a doubled period",
);

/* ---------- Implement -> master-backlog-executor ---------- */

assert.equal(
  implementPrompt(["BL-012", "BL-107", "BL-244"]),
  "Run the /master-backlog-executor skill for these backlog ids: BL-012, BL-107, BL-244.",
);

// A single selected id is not a special case.
assert.equal(
  implementPrompt(["BL-7"]),
  "Run the /master-backlog-executor skill for these backlog ids: BL-7.",
);

/* ---------- sortBacklogIds ---------- */

// Numeric, not lexicographic ("BL-107" must not sort before "BL-9").
assert.deepEqual(
  sortBacklogIds(["BL-107", "BL-12", "BL-9"]),
  ["BL-9", "BL-12", "BL-107"],
);

// Three distinct numeric parts (30, 4, 2) sort purely numerically — this
// does NOT exercise the tie-break (no two ids here share a number).
assert.deepEqual(
  sortBacklogIds(["BL-30", "BL-004", "BL-2"]),
  ["BL-2", "BL-004", "BL-30"],
);

// Tie-break: two ids with the SAME numeric part (4) fall back to
// localeCompare on the raw string, which puts "BL-04" before "BL-4" ('0' <
// '4'). Order determined empirically, not assumed — this is purely a
// determinism guarantee for sortBacklogIds itself: the backlog CLI mints
// zero-padded ids monotonically, so two *live* ids can never actually share
// a number. Fed in reverse of the expected output to prove the comparator
// is doing the reordering, not incidental input/Array.sort stability.
assert.deepEqual(
  sortBacklogIds(["BL-4", "BL-04"]),
  ["BL-04", "BL-4"],
);

// Does not mutate its input.
const input = ["BL-9", "BL-1"];
sortBacklogIds(input);
assert.deepEqual(input, ["BL-9", "BL-1"], "sortBacklogIds must not mutate its argument");

// The composition the editor actually calls.
assert.equal(
  implementPrompt(sortBacklogIds(["BL-107", "BL-9", "BL-12"])),
  "Run the /master-backlog-executor skill for these backlog ids: BL-9, BL-12, BL-107.",
);

/* ---------- Cross-prompt sanity ---------- */

// Each prompt names exactly one skill, and the three are all distinct.
const all = [
  backlogPrompt("BL-1", "auto"),
  groomPrompt("BL-1", "concern"),
  implementPrompt(["BL-1"]),
];
assert.equal(new Set(all).size, 3, "the three prompts must be distinct");
assert.ok(!groomPrompt("BL-1", "c").includes("master-backlog-executor"));
assert.ok(!implementPrompt(["BL-1"]).includes("backlog-analyzer"));

/* ---------- Auto-prioritize: header button + review tab ---------- */

// The header button's prompt. The auto-prioritize template skill triggers on
// this exact sentence; rename one, update the other.
assert.equal(prioritizePrompt(), "Run the /auto-prioritize skill.");
for (const other of all) {
  assert.notEqual(prioritizePrompt(), other);
  assert.ok(!other.includes("auto-prioritize"));
}
for (const skill of ["pr-from-backlog", "backlog-analyzer", "master-backlog-executor"]) {
  assert.ok(!prioritizePrompt().includes(skill));
}

// proposalDecisions: what the review tab POSTs to /api/prioritize/decide.
const changes = [
  { id: "BL-1", from: "medium", to: "high" },
  { id: "BL-2", from: "high", to: "low" },
  { id: "BL-3", from: "low", to: "critical", stale: true },
  { id: "BL-4", from: "medium", to: "low", stale: false },
];

// Accept all: every change that can still be applied. A stale one is in
// neither list — the server would only skip it.
assert.deepEqual(proposalDecisions(changes, ["BL-1", "BL-2", "BL-3", "BL-4"], {}, ""), {
  accept: ["BL-1", "BL-2", "BL-4"],
  reject: [],
});

// Reject all, one shared reason.
assert.deepEqual(proposalDecisions(changes, [], {}, "  wrong quarter  "), {
  accept: [],
  reject: [
    { id: "BL-1", reason: "wrong quarter" },
    { id: "BL-2", reason: "wrong quarter" },
    { id: "BL-4", reason: "wrong quarter" },
  ],
});

// Mixed: a row's own reason beats the shared one; a blank own reason falls
// back to it; with neither, the reason is the empty string, never undefined.
assert.deepEqual(
  proposalDecisions(changes, ["BL-1"], { "BL-2": " customer is waiting ", "BL-4": "   " }, "later"),
  {
    accept: ["BL-1"],
    reject: [
      { id: "BL-2", reason: "customer is waiting" },
      { id: "BL-4", reason: "later" },
    ],
  },
);
assert.deepEqual(proposalDecisions(changes, ["BL-1", "BL-4"], {}, undefined), {
  accept: ["BL-1", "BL-4"],
  reject: [{ id: "BL-2", reason: "" }],
});

// A reason typed for a row that was then re-ticked is not sent.
assert.deepEqual(
  proposalDecisions(changes, ["BL-1", "BL-2", "BL-4"], { "BL-2": "changed my mind" }, ""),
  { accept: ["BL-1", "BL-2", "BL-4"], reject: [] },
);

// An accepted id that is not in the proposal is ignored; empty inputs are safe.
assert.deepEqual(proposalDecisions(changes.slice(0, 1), ["BL-1", "BL-9"], {}, ""), {
  accept: ["BL-1"],
  reject: [],
});
assert.deepEqual(proposalDecisions([], [], {}, ""), { accept: [], reject: [] });
assert.deepEqual(proposalDecisions(null, null, null, null), { accept: [], reject: [] });

// Does not mutate its inputs.
const reasonsIn = { "BL-2": " x " };
const acceptedIn = ["BL-1"];
const changesIn = JSON.stringify(changes);
proposalDecisions(changes, acceptedIn, reasonsIn, "y");
assert.deepEqual(reasonsIn, { "BL-2": " x " });
assert.deepEqual(acceptedIn, ["BL-1"]);
assert.equal(JSON.stringify(changes), changesIn);

// projectedDistribution: the "after your choices" rail under the proposal.
const before = { critical: 0, high: 1, medium: 2, low: 1 };

// Nothing accepted: exactly what is there now (and a copy, not the same object).
assert.deepEqual(projectedDistribution(before, changes, []), before);
assert.notEqual(projectedDistribution(before, changes, []), before);

// Everything accepted: BL-1 medium->high, BL-2 high->low, BL-4 medium->low.
// BL-3 is stale, so it never moves even when "accepted".
assert.deepEqual(projectedDistribution(before, changes, ["BL-1", "BL-2", "BL-3", "BL-4"]), {
  critical: 0, high: 1, medium: 0, low: 3,
});

// One accepted.
assert.deepEqual(projectedDistribution(before, changes, ["BL-1"]), {
  critical: 0, high: 2, medium: 1, low: 1,
});

// The total never changes: a change only moves an item between levels.
const total = (d) => d.critical + d.high + d.medium + d.low;
assert.equal(total(projectedDistribution(before, changes, ["BL-2", "BL-4"])), total(before));

// Missing levels count as zero; the input is not mutated.
assert.deepEqual(projectedDistribution({ medium: 1 }, [{ id: "BL-1", from: "medium", to: "high" }], ["BL-1"]), {
  critical: 0, high: 1, medium: 0, low: 0,
});
assert.deepEqual(before, { critical: 0, high: 1, medium: 2, low: 1 });

/* ---------- factoryHealth: the Factory tab's one-line verdict ---------- */
const T = Date.parse("2026-12-14T15:00:00Z");
const fx = (over) => Object.assign({
  config: { enabled: true, tickMinutes: 10, probe: { enabled: true } },
  state: { lastTick: "2026-12-14T14:55:00Z", run: null },
  stopped: null,
  blackout: { active: false, until: null, next: null },
}, over);
const never = { lastTick: null, run: null };

assert.equal(factoryHealth(fx({}), T).state, "idle");
assert.equal(factoryHealth(fx({ config: { enabled: false, tickMinutes: 10 } }), T).state, "off");

// Stale: no tick for more than three intervals (30 minutes here).
assert.equal(factoryHealth(fx({ state: { lastTick: "2026-12-14T14:29:00Z", run: null } }), T).state, "stale");
assert.equal(factoryHealth(fx({ state: { lastTick: "2026-12-14T14:31:00Z", run: null } }), T).state, "idle");
assert.equal(factoryHealth(fx({ state: never }), T).state, "stale");
assert.match(factoryHealth(fx({ state: never }), T).detail, /never run/);
assert.match(factoryHealth(fx({ state: { lastTick: "2026-12-14T14:00:00Z", run: null } }), T).detail, /60 minutes ago/);

// During a long run other ticks leave at the lock and never touch lastTick;
// the run's own heartbeat is what shows the launcher is alive.
const running = fx({ state: { lastTick: "2026-12-14T14:00:00Z", run: {
  stage: "build", item: "BL-012", startedAt: "2026-12-14T14:00:00Z",
  heartbeat: "2026-12-14T14:59:30Z" } } });
assert.equal(factoryHealth(running, T).state, "running");
assert.equal(factoryHealth(running, T).label, "Running build for BL-012");
assert.match(factoryHealth(running, T).detail, /60 minutes ago/);
const probing = fx({ state: { lastTick: "2026-12-14T14:59:00Z", run: {
  stage: "probe", item: null, startedAt: "2026-12-14T14:59:00Z",
  heartbeat: "2026-12-14T14:59:00Z" } } });
assert.equal(factoryHealth(probing, T).label, "Running probe");

assert.equal(factoryHealth(fx({ stopped: { by: "editor", at: null } }), T).state, "stopped");
assert.match(factoryHealth(fx({ stopped: { by: "editor", at: null } }), T).detail, /editor/);
assert.equal(factoryHealth(fx({ blackout: { active: true, until: "2026-12-14T21:00:00Z", next: null } }), T).state, "blackout");

// Precedence: off, then stale, then stopped.
assert.equal(factoryHealth(fx({ config: { enabled: false, tickMinutes: 10 }, state: never }), T).state, "off");
assert.equal(factoryHealth(fx({ stopped: { by: "x" }, state: never }), T).state, "stale");
assert.equal(factoryHealth(fx({ stopped: { by: "x" }, blackout: { active: true, until: "u", next: null } }), T).state, "stopped");

/* ---------- factoryHealth: waiting for the machine's run slot ---------- */
const queued = fx({ state: { lastTick: "2026-12-14T14:55:00Z", run: null, refused: {
  check: "machine", at: "2026-12-14T14:55:00Z",
  detail: "another factory is running on this machine (nibmate)" } } });
assert.equal(factoryHealth(queued, T).state, "waiting");
assert.equal(factoryHealth(queued, T).label, "Waiting for its turn");
// An open blackout window outranks it; a refusal for another reason is not "waiting".
assert.equal(factoryHealth(Object.assign({}, queued,
  { blackout: { active: true, until: "u", next: null } }), T).state, "blackout");
assert.equal(factoryHealth(fx({ state: { lastTick: "2026-12-14T14:55:00Z", run: null,
  refused: { check: "blackout", at: null, detail: "x" } } }), T).state, "idle");

/* ---------- factoryHealth: a failing launcher and a failed login ---------- */
const failedTick = { lastTick: "2026-12-14T14:55:00Z", run: null, lastOutcome: "error" };
const h1 = factoryHealth(fx({ state: failedTick }), T);
assert.equal(h1.state, "error");
assert.equal(h1.label, "The last tick failed");
assert.match(h1.detail, /launchd\.log/);
const badLogin = { lastTick: "2026-12-14T14:55:00Z", run: null,
  probe: { at: "x", ok: false, error: "not logged in" } };
const h2 = factoryHealth(fx({ state: badLogin }), T);
assert.equal(h2.state, "error");
assert.equal(h2.label, "The login check failed");
assert.equal(h2.detail, "not logged in. Unattended runs cannot log in until this is fixed.");
assert.match(factoryHealth(fx({ state: { lastTick: "2026-12-14T14:55:00Z", run: null,
  probe: { at: "x", ok: false, error: null } } }), T).detail, /^No detail was recorded\./);
// The tick's own failure is checked first.
assert.equal(factoryHealth(fx({ state: Object.assign({}, badLogin, { lastOutcome: "error" }) }), T).label,
  "The last tick failed");
// A good probe is not an error.
assert.equal(factoryHealth(fx({ state: { lastTick: "2026-12-14T14:55:00Z", run: null,
  probe: { at: "x", ok: true, error: null } } }), T).state, "idle");
// running outranks error; stopped outranks error; error outranks blackout; stale outranks error.
const runningNow = { stage: "build", item: "BL-1", startedAt: "2026-12-14T14:55:00Z",
  heartbeat: "2026-12-14T14:59:30Z" };
assert.equal(factoryHealth(fx({ state: Object.assign({}, failedTick, { run: runningNow }) }), T).state, "running");
assert.equal(factoryHealth(fx({ stopped: { by: "editor" }, state: failedTick }), T).state, "stopped");
assert.equal(factoryHealth(fx({ state: failedTick,
  blackout: { active: true, until: "u", next: null } }), T).state, "error");
assert.equal(factoryHealth(fx({ state: Object.assign({}, failedTick, { lastTick: "2026-12-14T14:00:00Z" }) }), T).state, "stale");
// An idle factory that was refused says why.
const refusedIdle = factoryHealth(fx({ state: { lastTick: "2026-12-14T14:55:00Z", run: null,
  refused: { check: "blackout", at: null, detail: "a blackout window opens at 16:00" } } }), T);
assert.equal(refusedIdle.state, "idle");
assert.equal(refusedIdle.label, "Idle");
assert.equal(refusedIdle.detail, "Not starting work: a blackout window opens at 16:00.");

/* ---------- factoryHealth: a launcher commit that git refused ---------- */
const refusedCommit = { lastTick: "2026-12-14T14:55:00Z", run: null,
  commitFailed: { at: "2026-12-14T14:50:00Z", reason: "lint: refused" } };
const h3 = factoryHealth(fx({ state: refusedCommit }), T);
assert.equal(h3.state, "error");
assert.equal(h3.label, "The launcher could not commit");
assert.match(h3.detail, /lint: refused/);
assert.match(h3.detail, /2026-12-14T14:50:00Z/);
assert.match(h3.detail, /uncommitted/);
// A failed tick and a failed login come first; it outranks a blackout window.
assert.equal(factoryHealth(fx({ state: Object.assign({}, refusedCommit, { lastOutcome: "error" }) }), T).label,
  "The last tick failed");
assert.equal(factoryHealth(fx({ state: Object.assign({}, refusedCommit, badLogin) }), T).label,
  "The login check failed");
assert.equal(factoryHealth(fx({ state: refusedCommit,
  blackout: { active: true, until: "u", next: null } }), T).label, "The launcher could not commit");
assert.equal(factoryHealth(fx({ state: Object.assign({}, refusedCommit, { commitFailed: null }) }), T).state, "idle");

/* ---------- factoryHealth: a switched-off login check is not an error ---------- */
assert.equal(factoryHealth(fx({
  config: { enabled: true, tickMinutes: 10, probe: { enabled: false } },
  state: { lastTick: "2026-12-14T14:55:00Z", run: null, probe: { at: "x", ok: false, error: "old" } } }), T).state, "idle");
assert.equal(factoryHealth(fx({
  config: { enabled: true, tickMinutes: 10, probe: { enabled: true } },
  state: { lastTick: "2026-12-14T14:55:00Z", run: null, probe: { at: "x", ok: false, error: "old" } } }), T).state, "error");

/* ---------- fxDraftAfterToggle: the settings box follows the on/off switch ---------- */
const draftIn = JSON.stringify({ enabled: true, tickMinutes: 12, blackout: [] }, null, 2);
const draftOut = JSON.parse(fxDraftAfterToggle(draftIn, false));
assert.equal(draftOut.enabled, false);
assert.equal(draftOut.tickMinutes, 12);
assert.deepEqual(draftOut.blackout, []);
assert.equal(JSON.parse(fxDraftAfterToggle(JSON.stringify({ tickMinutes: 5 }), true)).enabled, true);
for (const bad of ["{ not json", "[]", "null", "7", "\"x\"", ""]) {
  assert.equal(fxDraftAfterToggle(bad, false), bad);
}

/* ---------- fxDraftAfterRemove: a draft keeps a Remove's exclusion ---------- */
const removeIn = JSON.stringify({ enabled: true, stages: { select: { mode: "on", exclude: [] },
  groom: { mode: "report" } } }, null, 2);
const removeOut = JSON.parse(fxDraftAfterRemove(removeIn, ["BL-003", "BL-007"]));
assert.deepEqual(removeOut.stages.select.exclude, ["BL-003", "BL-007"]);
assert.equal(removeOut.stages.select.mode, "on");
assert.equal(removeOut.stages.groom.mode, "report");
assert.equal(removeOut.enabled, true);
for (const bad of ["{ not json", "[]", "null", "7", "", JSON.stringify({ tickMinutes: 5 }),
                   JSON.stringify({ stages: [] }), JSON.stringify({ stages: { select: "on" } })]) {
  assert.equal(fxDraftAfterRemove(bad, ["BL-003"]), bad);
}
assert.equal(fxDraftAfterRemove(removeIn, "BL-003"), removeIn);   // not a list: left alone

/* ---------- fxEventText: what the Recent events panel says ---------- */
assert.equal(fxEventText({ type: "selected", items: ["BL-001", "BL-002"] }),
             "selected · items BL-001, BL-002");
assert.equal(fxEventText({ type: "groomed", item: "BL-001", stage: "groom", verdict: "stands" }),
             "groomed · item BL-001 · stage groom · verdict stands");
assert.equal(fxEventText({ type: "triaged", item: "BL-001", route: "operator-merges" }),
             "triaged · item BL-001 · route operator-merges");
assert.equal(fxEventText({ type: "review-accepted", item: "BL-001", action: "accept", by: "editor" }),
             "review-accepted · item BL-001 · action accept · by editor");
assert.equal(fxEventText({ type: "prioritize-applied", moved: 0, held: 2, changes: 3 }),
             "prioritize-applied · changes 3 · moved 0 · held 2");
assert.equal(fxEventText({ type: "prioritize-skipped", reason: "the outcome goals are empty" }),
             "prioritize-skipped · reason the outcome goals are empty");
assert.equal(fxEventText({ type: "x", items: [], detail: "", error: null, ts: "t" }), "x");
assert.equal(fxEventText({ type: "x", changes: { name: "<b>N</b>" }, waiting: true }),
             'x · changes {"name":"<b>N</b>"}');
assert.equal(fxEventText({ type: "x", items: [{ id: "BL-1" }, "BL-2"] }),
             'x · items {"id":"BL-1"}, BL-2');

/* ---------- factoryHealth: holds and the budget ---------- */
const TICK = "2026-12-14T14:55:00Z";
const withHold = (kind, detail, extra) => fx({ state: Object.assign({ lastTick: TICK, run: null,
  hold: { kind: kind, since: TICK, detail: detail, until: null, nextProbeAt: "2026-12-14T15:30:00Z", tries: 1 } },
  extra || {}) });
const holdLimit = factoryHealth(withHold("limit", "x"), T);
assert.equal(holdLimit.state, "hold");
assert.equal(holdLimit.label, "On hold");
assert.equal(holdLimit.detail, "The plan's usage limit was reached. The factory checks again at 2026-12-14T15:30:00Z.");
assert.equal(factoryHealth(withHold("login", "not logged in"), T).detail,
  "Unattended runs cannot log in: not logged in. The factory checks again at 2026-12-14T15:30:00Z.");
assert.equal(factoryHealth(withHold("start", "no binary"), T).detail,
  "A run could not be started: no binary. The factory checks again at 2026-12-14T15:30:00Z.");
assert.equal(factoryHealth(withHold("service", "HTTP 529"), T).detail,
  "The service is failing: HTTP 529. The factory checks again at 2026-12-14T15:30:00Z.");
for (const kind of ["api-billing", "overage", "connectors"]) {
  assert.equal(factoryHealth(withHold(kind, "the run used API billing"), T).detail,
    "The run used API billing. Nothing runs until you fix it and press Resume.");
}
// A hold outranks a failed tick and suppresses the login-check error; running outranks a hold.
assert.equal(factoryHealth(withHold("limit", "x", { lastOutcome: "error" }), T).state, "hold");
assert.equal(factoryHealth(withHold("limit", "x", { probe: { at: "x", ok: false, error: "no" } }), T).state, "hold");
assert.equal(factoryHealth(withHold("limit", "x", { run: runningNow }), T).state, "running");
assert.equal(factoryHealth(fx({ stopped: { by: "editor" }, state: withHold("limit", "x").state }), T).state, "stopped");
assert.equal(factoryHealth(fx({ state: Object.assign({}, withHold("limit", "x").state, { hold: null }) }), T).state, "idle");
// With the login check switched off nothing checks at that time: an item run tests it after it.
const probeOff = withHold("login", "not logged in");
probeOff.config = { enabled: true, tickMinutes: 10, probe: { enabled: false } };
assert.equal(factoryHealth(probeOff, T).detail,
  "Unattended runs cannot log in: not logged in. An item run will test it after 2026-12-14T15:30:00Z.");
assert.equal(factoryHealth(withHold("unverified", "the run did not say how it is billed"), T).detail,
  "The run did not say how it is billed. Nothing runs until you fix it and press Resume.");
// A hold raised on a model (by a probe: no item) names it and says that Resume ends it.
const onModel = (kind, model, probeOn, item) => {
  const status = withHold(kind, "the login was refused (HTTP 403)");
  status.state.hold.model = model;
  if (item) { status.state.hold.item = item; status.state.hold.stage = "groom"; }
  if (probeOn === false) status.config = { enabled: true, tickMinutes: 10, probe: { enabled: false } };
  return factoryHealth(status, T).detail;
};
assert.equal(onModel("login", "claude-fable-5-2"),
  "Unattended runs cannot log in: the login was refused (HTTP 403). It was raised on model " +
  "claude-fable-5-2. The factory checks again at 2026-12-14T15:30:00Z. Press Resume to end it.");
assert.equal(onModel("service", "opus", false),
  "The service is failing: the login was refused (HTTP 403). It was raised on model opus. " +
  "An item run will test it after 2026-12-14T15:30:00Z. Press Resume to end it.");
// Raised by an item run: it names the item and its stage, and the real exit.
assert.equal(onModel("login", "claude-fable-5-2", true, "BL-007"),
  "Unattended runs cannot log in: the login was refused (HTTP 403). It was raised by BL-007 " +
  "at groom on model claude-fable-5-2. The factory checks again at 2026-12-14T15:30:00Z. To end " +
  "it, take BL-007 out of the factory or change the model its stage uses, then press Resume.");
// A model that names no family (a hand edit) is not a model.
assert.equal(onModel("login", "--no-such-flag"),
  "Unattended runs cannot log in: the login was refused (HTTP 403). The factory checks again at 2026-12-14T15:30:00Z.");

// A model that does not exist waits for the operator: fix the stage's model, then Resume.
const missingModel = withHold("model",
  "the model opus-9 that the groom stage uses does not exist, or this account cannot use it");
missingModel.state.hold.nextProbeAt = null;
missingModel.state.hold.model = "opus-9";
missingModel.state.hold.item = "BL-007";
missingModel.state.hold.stage = "groom";
assert.equal(factoryHealth(missingModel, T).detail,
  "The model opus-9 that the groom stage uses does not exist, or this account cannot use it. " +
  "Fix the model of the groom stage in the settings, then press Resume.");
missingModel.state.hold.item = null;
missingModel.state.hold.stage = "prioritize";
assert.match(factoryHealth(missingModel, T).detail,
  /Fix the model of the prioritize stage in the settings, then press Resume\.$/);
// Raised by a probe on the configured model: the probe's model is the one to fix.
const missingProbeModel = withHold("model",
  "the probe's model haiku-0 does not exist, or this account cannot use it");
missingProbeModel.state.hold.nextProbeAt = null;
missingProbeModel.state.hold.stage = null;
assert.equal(factoryHealth(missingProbeModel, T).detail,
  "The probe's model haiku-0 does not exist, or this account cannot use it. " +
  "Fix the probe's model in the settings, then press Resume.");
assert.equal(factoryHealth(missingProbeModel, T).state, "hold");

/* ---------- fxHoldResumable: when the tab offers Resume for a hold ---------- */
assert.equal(fxHoldResumable({ kind: "model" }), true);
assert.equal(fxHoldResumable({ kind: "model", model: "opus-9", stage: "groom" }), true);
assert.equal(fxHoldResumable(null), false);
assert.equal(fxHoldResumable(undefined), false);
for (const kind of ["api-billing", "overage", "connectors", "unverified", "nonsense"]) {
  assert.equal(fxHoldResumable({ kind: kind }), true, kind);
}
for (const kind of ["limit", "login", "start", "service"]) {
  assert.equal(fxHoldResumable({ kind: kind }), false, kind);
  assert.equal(fxHoldResumable({ kind: kind, model: null }), false, kind);
  assert.equal(fxHoldResumable({ kind: kind, model: "--no-such-flag" }), false, kind);
  assert.equal(fxHoldResumable({ kind: kind, model: "claude-Fable-5-2" }), true, kind);
}
for (const check of ["reserve", "share"]) {
  const w = factoryHealth(fx({ state: { lastTick: TICK, run: null, refused: { check: check, at: TICK, detail: "the week is 90% used" } } }), T);
  assert.equal(w.state, "waiting");
  assert.equal(w.label, "Waiting for budget");
  assert.equal(w.detail, "Not starting work: the week is 90% used.");
}

/* ---------- fxBudgetRows ---------- */
const unreadable = { windows: [], models: [], notes: ["The budget could not be read."] };
assert.deepEqual(fxBudgetRows(null, T), unreadable);
assert.deepEqual(fxBudgetRows(undefined, T), unreadable);
const win = (over) => Object.assign({ name: "seven_day", percent: 40, resetsAt: "2026-12-18T00:00:00Z",
  at: "2026-12-14T14:57:00Z", ageMinutes: 3, threshold: 80, status: "allowed" }, over);
const bud = (over) => Object.assign({ windows: [win({})], models: [], overage: null, shareMode: "on",
  week: { start: "2026-12-11T00:00:00Z", end: "2026-12-18T00:00:00Z" }, meterMaxAgeMinutes: 30 }, over);
assert.deepEqual(fxBudgetRows(bud({ windows: [] }), T).notes.slice(0, 1), ["No usage reading yet. The next probe takes one."]);
assert.deepEqual(fxBudgetRows(bud({}), T).windows, [{ name: "seven_day", tone: "ok",
  text: "40% used, resets 2026-12-18T00:00:00Z, read 3 min ago (reserve at 80%)" }]);
assert.equal(fxBudgetRows(bud({ windows: [win({ percent: 85 })] }), T).windows[0].tone, "bad");
assert.equal(fxBudgetRows(bud({ windows: [win({ status: "rejected" })] }), T).windows[0].tone, "bad");
// The age comes from `at` and now, not from ageMinutes; older than meterMaxAgeMinutes is a warning.
const old = fxBudgetRows(bud({ windows: [win({ at: "2026-12-14T13:00:00Z", ageMinutes: 1 })] }), T).windows[0];
assert.equal(old.tone, "warn");
assert.match(old.text, /read 120 min ago/);
assert.equal(fxBudgetRows(bud({ windows: [win({ percent: 90, at: "2026-12-14T13:00:00Z" })] }), T).windows[0].tone, "bad");
const noAt = fxBudgetRows(bud({ windows: [win({ at: null, ageMinutes: null, resetsAt: null })] }), T).windows[0];
assert.equal(noAt.tone, "warn");
assert.equal(noAt.text, "40% used, read at an unknown time (reserve at 80%)");
const mdl = (over) => Object.assign({ family: "opus", costUsd: 12.5, estimatedUsd: 0, runs: 3, sharePercent: 30,
  window: "seven_day", usedPercent: 12.4, rate: { usdPerPoint: 1, source: "measured", samples: 5 } }, over);
assert.deepEqual(fxBudgetRows(bud({ models: [mdl({})] }), T).models,
  [{ family: "opus", text: "$12.50 in 3 runs, about 12.4% of the week (share 30%)" }]);
assert.equal(fxBudgetRows(bud({ models: [mdl({ runs: 1 })] }), T).models[0].text.split(",")[0], "$12.50 in 1 run");
assert.equal(fxBudgetRows(bud({ models: [mdl({ usedPercent: null, rate: { usdPerPoint: 1, source: "measured", samples: 2 } })] }), T).models[0].text,
  "$12.50 in 3 runs, share not known yet (2 of 5 samples)");
assert.equal(fxBudgetRows(bud({ models: [mdl({ usedPercent: null, rate: null })] }), T).models[0].text,
  "$12.50 in 3 runs, share not known yet (0 of 5 samples)");
assert.match(fxBudgetRows(bud({ models: [mdl({ estimatedUsd: 1.5 })] }), T).models[0].text,
  /; \$1\.50 of it is an estimate for runs that returned no usage$/);
assert.match(fxBudgetRows(bud({ models: [mdl({ rate: { usdPerPoint: 1, source: "hand", samples: 0 } })] }), T).models[0].text,
  /; rate set by hand$/);
const LAST = "All figures are estimates.";
assert.deepEqual(fxBudgetRows(bud({}), T).notes, [LAST]);
assert.deepEqual(fxBudgetRows(bud({ shareMode: "report" }), T).notes,
  ["The project share is in report-only mode: it logs what it would refuse and blocks nothing.", LAST]);
assert.deepEqual(fxBudgetRows(bud({ shareMode: "off" }), T).notes, ["The project share is switched off.", LAST]);
assert.deepEqual(fxBudgetRows(bud({ overage: { status: "rejected", using: false, at: TICK } }), T).notes,
  ["Extra usage is off.", LAST]);
assert.deepEqual(fxBudgetRows(bud({ overage: { status: "allowed", using: false, at: TICK } }), T).notes,
  ["Extra usage is ON. Switch it off in your Claude account.", LAST]);
assert.deepEqual(fxBudgetRows(bud({ shareMode: "off", windows: [], overage: { status: "rejected" } }), T).notes,
  ["No usage reading yet. The next probe takes one.", "The project share is switched off.", "Extra usage is off.", LAST]);
// An overage status that was not reported says nothing about extra usage.
assert.deepEqual(fxBudgetRows(bud({ overage: { status: null, using: false, at: TICK } }), T).notes, [LAST]);
// A learned rate says how many runs it was learned from.
assert.match(fxBudgetRows(bud({ models: [mdl({ rate: { usdPerPoint: 1, source: "learned", samples: 7 } })] }), T).models[0].text,
  /; rate learned from 7 runs$/);
// A probe that passed without a reading: the reserve is blind, and the panel says so.
const BLIND = "The last probe returned no usage reading. The account reserve is not being enforced.";
assert.deepEqual(fxBudgetRows(bud({ windows: [] }), T, { at: TICK, ok: true, meter: false }).notes.slice(0, 1), [BLIND]);
assert.deepEqual(fxBudgetRows(bud({}), T, { at: TICK, ok: true, meter: false }).notes, [BLIND, LAST]);
for (const probe of [undefined, null, { at: TICK, ok: true, meter: true }, { at: TICK, ok: true },
                     { at: TICK, ok: false, meter: false }]) {
  assert.deepEqual(fxBudgetRows(bud({ windows: [] }), T, probe).notes.slice(0, 1),
    ["No usage reading yet. The next probe takes one."]);
}

/* ---------- factoryHealth: a hold raised by a job's run ---------- */
// A job (no item, a stage that is not an item's) raised it: Resume alone only
// retries, so the exit is switching the job off, as factory.hold_summary says.
// The item stages come from the tab's one list, FX_STAGES, which must be core.FACTORY_STAGES.
const FX_STAGES = eval(html.match(/const FX_STAGES = (\[[\s\S]*?\]);/)[1]);
const coreStages = [...readFileSync(
  new URL("../skills/new-product-backlog/scripts/core.py", import.meta.url), "utf8",
).match(/^FACTORY_STAGES = \(([\s\S]*?)\)/m)[1].matchAll(/"([^"]+)"/g)].map((m) => m[1]);
assert.ok(coreStages.length > 5, "core.FACTORY_STAGES not found");
assert.deepEqual(FX_STAGES, coreStages);
// No second copy of the list in the script: a pure helper is given it.
assert.equal(scriptSource.split('"groom", "triage", "questions"').length - 1, 1,
  "the stage list is written more than once in editor.html");
const holdWith = (model, stage, item, probeOn) => {
  const status = withHold("login", "the login was refused (HTTP 403)");
  status.state.hold.model = model;
  status.state.hold.item = item === undefined ? null : item;
  status.state.hold.stage = stage;
  if (probeOn === false) status.config = { enabled: true, tickMinutes: 10, probe: { enabled: false } };
  return status;
};
const jobHold = (model, stage, item, probeOn) =>
  factoryHealth(holdWith(model, stage, item, probeOn), T, FX_STAGES).detail;
assert.equal(jobHold("opus", "prioritize"),
  "Unattended runs cannot log in: the login was refused (HTTP 403). It was raised by the " +
  "prioritize job on model opus. The factory checks again at 2026-12-14T15:30:00Z. To end it, " +
  "switch the prioritize job off (stages.prioritize.mode \"off\" in factory/config.json) or " +
  "change its model, then press Resume.");
assert.equal(jobHold("opus", "prioritize", null, false),
  "Unattended runs cannot log in: the login was refused (HTTP 403). It was raised by the " +
  "prioritize job on model opus. An item run will test it after 2026-12-14T15:30:00Z. To end it, " +
  "switch the prioritize job off (stages.prioritize.mode \"off\" in factory/config.json) or " +
  "change its model, then press Resume.");
// The probe, or an item's stage with no item (a hand edit), is no job: Resume ends it.
for (const stage of ["probe", "groom", "build", "", null]) {
  assert.equal(jobHold("opus", stage),
    "Unattended runs cannot log in: the login was refused (HTTP 403). It was raised on model opus. " +
    "The factory checks again at 2026-12-14T15:30:00Z. Press Resume to end it.", String(stage));
}
// No known model: no job is named, as hold_summary does.
assert.equal(jobHold("--no-such-flag", "prioritize"),
  "Unattended runs cannot log in: the login was refused (HTTP 403). The factory checks again at 2026-12-14T15:30:00Z.");
// An item run still wins over the stage name.
assert.match(jobHold("opus", "groom", "BL-007"), /It was raised by BL-007 at groom on model opus\./);
// The stage list is the caller's: a stage in it is no job, and with no list no job is named.
const notAJob = "Unattended runs cannot log in: the login was refused (HTTP 403). It was raised on model opus. " +
  "The factory checks again at 2026-12-14T15:30:00Z. Press Resume to end it.";
assert.equal(factoryHealth(holdWith("opus", "prioritize"), T, ["prioritize"]).detail, notAJob);
assert.equal(factoryHealth(holdWith("opus", "prioritize"), T).detail, notAJob);

/* ---------- fxReviewCard: one review in the "Needs you" panel ---------- */
const IMG = "<img src=x onerror=alert(1)>";
const reviewEntry = (over) => Object.assign({
  id: "BL-007", name: "Frobnicate the widget", priority: "high",
  stageSince: "2026-12-17T09:00:00Z", attempts: {}, lastError: null, parkedFrom: null,
  parkedReason: null, stale: null,
  groom: {
    at: "2026-12-17T08:00:00Z", run: "r1", verdict: "revise", applied: false,
    summary: "The item is right but vague.",
    evidence: [{ kind: "commit", ref: "abc1234", note: "added the widget" },
               { kind: "file", ref: "src/widget.py", note: "where it lives" }],
    pending: {
      brief: { acceptance: ["a widget frobnicates", "the test passes"], notInScope: ["gizmos"],
               paths: ["src/widget.py"], check: "run the widget test", size: "small" },
      notes: "Groomed by the factory on 2026-12-17: The item is right but vague.",
      changes: { name: "Frobnicate the widget quickly", description: "New text " + IMG,
                 addDependencies: ["BL-002"], removeDependencies: ["BL-003", "BL-004"] },
    },
  },
  triage: {
    at: "2026-12-17T08:30:00Z", run: "r2",
    door: { name: "database", matched: "word \"migration\" in the description" },
    scores: { selfContained: 2, narrow: 1, unambiguous: 2, checkable: 0 },
    reasons: { selfContained: "All in src/widget.py.", narrow: "Two components.",
               unambiguous: "The issue says how.", checkable: "Only a person can judge it." },
    taskType: "feature", complexity: "simple", evaluated: true,
    couldNotCheck: ["the CI config"], questions: ["Which widget?"],
    route: "operator-merges", confirmedBy: null,
  },
  review: { since: "2026-12-17T09:00:00Z", reasons: ["groom-report", "triage-report"] },
}, over);

const full = fxReviewCard(reviewEntry({}));
assert.equal(full.id, "BL-007");
assert.equal(full.since, "2026-12-17T09:00:00Z");      // the entry's stageSince, sent back as is
assert.equal(full.title, "BL-007 Frobnicate the widget");
assert.equal(full.verdict, "revise");
assert.equal(full.verdictText, "Groom verdict: revise");
assert.equal(full.summary, "The item is right but vague.");
assert.deepEqual(full.reasons, [
  "The groom ran in report mode: its changes wait for you.",
  "Triage ran in report mode: its route waits for you.",
]);
assert.deepEqual(full.changes, [
  { label: "New name", text: "Frobnicate the widget quickly" },
  { label: "New description", text: "New text " + IMG },     // the model's text, untouched
  { label: "Adds dependencies", text: "BL-002" },
  { label: "Removes dependencies", text: "BL-003, BL-004" },
  { label: "Brief: acceptance", text: "- a widget frobnicates\n- the test passes" },
  { label: "Brief: not in scope", text: "- gizmos" },
  { label: "Brief: likely files", text: "- src/widget.py" },
  { label: "Brief: how to check", text: "run the widget test" },
  { label: "Brief: size", text: "small" },
  { label: "Notes line", text: "Groomed by the factory on 2026-12-17: The item is right but vague." },
]);
assert.deepEqual(full.evidence, ["commit abc1234: added the widget", "file src/widget.py: where it lives"]);
assert.deepEqual(full.scores, [
  { key: "selfContained", label: "Self-contained", score: 2, reason: "All in src/widget.py." },
  { key: "narrow", label: "Narrow", score: 1, reason: "Two components." },
  { key: "unambiguous", label: "Unambiguous", score: 2, reason: "The issue says how." },
  { key: "checkable", label: "Checkable", score: 0, reason: "Only a person can judge it." },
]);
assert.deepEqual(full.facts, ["Task type: feature. Complexity: simple.",
  "Open question: Which widget?", "Could not check: the CI config"]);
assert.equal(full.door, "Matched the one-way door database (word \"migration\" in the description), " +
  "so it is never routed hands-off.");
assert.deepEqual(full.route, { proposed: "operator-merges", selected: "operator-merges",
  options: ["operator-merges", "needs-decisions"] });
assert.deepEqual(full.actions, { accept: true, route: true, withoutGroom: true, sendBack: true, remove: true,
  groomAgain: false });
assert.equal(full.acceptNote, null);
assert.equal(full.stale, null);
assert.equal(full.groomAgainNote, null);

// No door: all three routes, starting at the one triage proposed.
const open = fxReviewCard(reviewEntry({ triage: Object.assign({}, reviewEntry({}).triage,
  { door: null, route: "hands-off" }) }));
assert.equal(open.door, null);
assert.deepEqual(open.route, { proposed: "hands-off", selected: "hands-off",
  options: ["hands-off", "operator-merges", "needs-decisions"] });
// Triage proposed no route (a review row of the route table): the operator must choose.
const noRoute = fxReviewCard(reviewEntry({ triage: Object.assign({}, reviewEntry({}).triage,
  { door: null, route: null }), review: { since: "x", reasons: ["triage-sent-back-again"] } }));
assert.deepEqual(noRoute.route, { proposed: null, selected: "",
  options: ["hands-off", "operator-merges", "needs-decisions"] });
assert.equal(noRoute.actions.accept, true);
assert.deepEqual(noRoute.reasons, ["Triage would send it back to groom a second time."]);
// A stored hands-off with a door (a hand edit): the server lowers it, so does the select.
const lowered = fxReviewCard(reviewEntry({ triage: Object.assign({}, reviewEntry({}).triage,
  { route: "hands-off" }) }));
assert.equal(lowered.route.selected, "operator-merges");
assert.equal(lowered.route.options.indexOf("hands-off"), -1);
// Nothing pending: no "without the groom changes" box.
const applied = fxReviewCard(reviewEntry({ groom: Object.assign({}, reviewEntry({}).groom,
  { applied: true, pending: {} }) }));
assert.equal(applied.actions.withoutGroom, false);
assert.deepEqual(applied.changes, []);
// The signal of an item that may be out of date is on its card, with "Groom again"
// beside it: the same send-back and note as a stale row's.
const staleCard = fxReviewCard(reviewEntry({ stale: "a commit touched src/widget.py" }));
assert.equal(staleCard.stale, "May be out of date: a commit touched src/widget.py.");
assert.equal(staleCard.actions.groomAgain, true);
assert.equal(staleCard.groomAgainNote, "Groom again: a commit touched src/widget.py");
assert.equal(staleCard.actions.accept, true);                // the other actions stay
const staleLong = fxReviewCard(reviewEntry({ stale: "a commit touched " + "y".repeat(600) }));
assert.equal(staleLong.groomAgainNote, ("Groom again: a commit touched " + "y".repeat(600)).slice(0, 500));
assert.equal(staleLong.groomAgainNote.length, 500);
// Same note as the stale rows send for the same signal.
assert.equal(staleLong.groomAgainNote,
  fxStaleRows({ build: [{ id: "BL-1", name: "n", stageSince: "s", stale: "a commit touched " + "y".repeat(600) }] })[0].note);
for (const notStale of [null, "", 7, { a: 1 }]) {
  const c = fxReviewCard(reviewEntry({ stale: notStale }));
  assert.equal(c.actions.groomAgain, false, String(notStale));
  assert.equal(c.groomAgainNote, null);
  assert.equal(c.stale, null);
}
// A split that is out of date gets it too (no Accept there).
const staleSplit = fxReviewCard(reviewEntry({ triage: undefined, stale: "the item changed",
  groom: { verdict: "split", summary: "s", evidence: [], pending: { parts: [] } } }));
assert.equal(staleSplit.actions.accept, false);
assert.equal(staleSplit.actions.groomAgain, true);

// A split: no Accept, the parts are shown, the operator splits by hand.
const split = fxReviewCard(reviewEntry({ id: "BL-008", name: "Do two things", triage: undefined,
  groom: { at: "2026-12-17T08:00:00Z", run: "r3", verdict: "split", applied: false,
    summary: "Two behaviours.", evidence: [],
    pending: { notes: "Groomed: two behaviours.",
      parts: [{ name: "Thing one", description: "The first." }, { name: "Thing two", description: "The second." }] } },
  review: { since: "x", reasons: ["groom-split"] } }));
assert.equal(split.verdict, "split");
assert.deepEqual(split.actions, { accept: false, route: false, withoutGroom: false, sendBack: true, remove: true,
  groomAgain: false });
assert.equal(split.acceptNote, "The groom proposes a split. Split BL-008 by hand in the Backlog tab, " +
  "then Send back or Remove it here.");
assert.deepEqual(split.changes, [
  { label: "Part 1", text: "Thing one\nThe first." },
  { label: "Part 2", text: "Thing two\nThe second." },
  { label: "Notes line", text: "Groomed: two behaviours." },
]);
assert.deepEqual(split.scores, []);
assert.equal(split.route, null);
assert.deepEqual(split.reasons, ["The groom proposes to split it."]);
// A merge: the duplicate is named, no Accept.
const merge = fxReviewCard(reviewEntry({ triage: undefined,
  groom: { verdict: "merge", summary: "Same as BL-002.", evidence: [], applied: false,
    pending: { notes: "n", duplicateOf: "BL-002" } }, review: { since: "x", reasons: ["groom-merge"] } }));
assert.equal(merge.actions.accept, false);
assert.equal(merge.acceptNote, "The groom proposes a merge. Merge BL-007 into BL-002 by hand in the " +
  "Backlog tab, then Send back or Remove it here.");
assert.deepEqual(merge.changes[0], { label: "Duplicate of", text: "BL-002" });
// A done: Accept with no route and no box; the commit is shown.
const done = fxReviewCard(reviewEntry({ triage: undefined,
  groom: { verdict: "done", summary: "Shipped already.", evidence: [], applied: false,
    pending: { notes: "n", status: "shipped", commit: "abc1234" } }, review: { since: "x", reasons: ["groom-done"] } }));
assert.deepEqual(done.actions, { accept: true, route: false, withoutGroom: false, sendBack: true, remove: true,
  groomAgain: false });
assert.deepEqual(done.changes[0], { label: "Marks it shipped, in commit", text: "abc1234" });
assert.equal(done.route, null);
// A retire: the reason is the groom's summary.
const retire = fxReviewCard(reviewEntry({ triage: undefined,
  groom: { verdict: "retire", summary: "Nobody needs it now.", evidence: [], applied: false,
    pending: { notes: "n", status: "discarded" } }, review: { since: "x", reasons: ["groom-retire"] } }));
assert.deepEqual(retire.actions, { accept: true, route: false, withoutGroom: false, sendBack: true, remove: true,
  groomAgain: false });
assert.deepEqual(retire.changes[0], { label: "Discards it, because", text: "Nobody needs it now." });
// Stands with no triage record: nothing to route, so no Accept.
const noTriage = fxReviewCard(reviewEntry({ triage: undefined }));
assert.equal(noTriage.actions.accept, false);
assert.equal(noTriage.acceptNote, "BL-007 has no triage record to accept. Send it back or remove it.");
// No groom record at all: no Accept either.
const noGroom = fxReviewCard(reviewEntry({ groom: undefined }));
assert.equal(noGroom.actions.accept, false);
assert.equal(noGroom.verdict, null);
assert.equal(noGroom.acceptNote, "BL-007 has no groom record to accept. Send it back or remove it.");
// An unknown reason is shown as it is; damaged parts never throw.
assert.deepEqual(fxReviewCard(reviewEntry({ review: { since: "x", reasons: ["something-new"] } })).reasons,
  ["something-new"]);
const damaged = fxReviewCard(reviewEntry({ groom: { verdict: "revise", summary: 7, evidence: "x",
  pending: { brief: "x", changes: [1], notes: 3 } }, triage: { scores: "x", reasons: null, route: "nonsense" } }));
assert.deepEqual(damaged.changes, []);
assert.deepEqual(damaged.evidence, []);
assert.deepEqual(damaged.scores, []);
assert.equal(damaged.summary, "");
assert.equal(damaged.route.selected, "");
// Evidence and facts with missing parts or wrong types: a missing part is left
// out, a value that is not a string or a number is shown as nothing.
const broken = fxReviewCard(reviewEntry({ name: { a: 1 },
  groom: { verdict: "revise", summary: "s", pending: {},
    evidence: [{ kind: "commit" }, { ref: "abc1234" }, { kind: { x: 1 }, ref: 7, note: ["a"] },
               { note: "only a note" }, {}, { kind: "file", ref: "a.py" }, { kind: "commit", note: "n" },
               { kind: null, ref: undefined, note: "" }, { kind: true, ref: "r", note: { n: 1 } }] },
  triage: { taskType: { t: 1 }, complexity: "simple", scores: { selfContained: 2 },
            reasons: { selfContained: { r: 1 } }, questions: [{ q: 1 }, "Why?"], route: "hands-off" } }));
assert.deepEqual(broken.evidence, ["commit", "abc1234", "7", "only a note", "file a.py", "commit: n", "r"]);
assert.deepEqual(broken.facts, ["Complexity: simple.", "Open question: Why?"]);
assert.deepEqual(broken.scores, [{ key: "selfContained", label: "Self-contained", score: 2, reason: "" }]);
assert.equal(broken.title, "BL-007");
assert.doesNotMatch(JSON.stringify(broken), /undefined|\[object Object\]/);
assert.deepEqual(fxReviewCard(reviewEntry({ triage: { taskType: 5, complexity: null, route: "hands-off" } })).facts,
  ["Task type: 5."]);
assert.deepEqual(fxReviewCard(reviewEntry({ triage: { taskType: [], complexity: {}, route: "hands-off" } })).facts, []);
assert.equal(fxReviewCard(reviewEntry({ name: undefined })).title, "BL-007");
// Not a review: no card.
for (const notReview of [null, undefined, {}, { id: "BL-1", review: null }, { id: "BL-1", review: "x" },
                         { id: "BL-1", name: "n", stageSince: "t" }]) {
  assert.equal(fxReviewCard(notReview), null);
}

/* ---------- fxReadyRows: the items waiting at build and questions ---------- */
assert.deepEqual(fxReadyRows({
  build: [{ id: "BL-010", name: "A", triage: { route: "hands-off" } }, { id: "BL-011", name: "B" }],
  questions: [{ id: "BL-012", name: "C", triage: { route: "needs-decisions" } }],
  decide: [reviewEntry({})], parked: [{ id: "BL-013", name: "D" }],
}), [
  { id: "BL-010", name: "A", stage: "build", route: "hands-off" },
  { id: "BL-011", name: "B", stage: "build", route: "no route recorded" },
  { id: "BL-012", name: "C", stage: "questions", route: "needs-decisions" },
]);
assert.deepEqual(fxReadyRows({}), []);
assert.deepEqual(fxReadyRows(undefined), []);
assert.deepEqual(fxReadyRows({ build: [{ id: "BL-1", name: "x", triage: { route: 7 } }] })[0].route,
  "no route recorded");

/* ---------- fxStaleRows: items marked out of date ---------- */
const longSignal = "a commit touched " + "x".repeat(600);
assert.deepEqual(fxStaleRows({
  build: [{ id: "BL-010", name: "A", stageSince: "s1", stale: "the item changed" },
          { id: "BL-011", name: "B", stageSince: "s2", stale: null }],
  questions: [{ id: "BL-012", name: "C", stageSince: "s3", stale: longSignal }],
  decide: [reviewEntry({ stale: "an adjacent item changed" }),        // on its review card instead
           { id: "BL-014", name: "E", stageSince: "s4", stale: "the history changed" }],
  groom: [{ id: "BL-015", name: "F", stageSince: "s5", stale: "the item changed" }],
}), [
  { id: "BL-014", name: "E", stage: "decide", since: "s4", signal: "the history changed",
    note: "Groom again: the history changed" },
  { id: "BL-012", name: "C", stage: "questions", since: "s3", signal: longSignal,
    note: ("Groom again: " + longSignal).slice(0, 500) },
  { id: "BL-010", name: "A", stage: "build", since: "s1", signal: "the item changed",
    note: "Groom again: the item changed" },
]);
assert.equal(fxStaleRows({ questions: [{ id: "BL-1", name: "n", stageSince: "s", stale: longSignal }] })[0].note.length, 500);
assert.deepEqual(fxStaleRows(undefined), []);
assert.deepEqual(fxStaleRows({ build: [{ id: "BL-1", name: "n", stageSince: "s" }] }), []);

/* ---------- fxShareText: the two shares in the Record panel ---------- */
assert.deepEqual(fxShareText({ groom: { agreed: 7, total: 9 }, route: { agreed: 3, total: 4 } }), [
  "Groom verdicts accepted unchanged: 7 of 9", "Routes accepted unchanged: 3 of 4"]);
assert.deepEqual(fxShareText({ groom: { agreed: 0, total: 0 }, route: { agreed: 0, total: 0 } }), [
  "Groom verdicts accepted unchanged: no reviews yet", "Routes accepted unchanged: no reviews yet"]);
assert.deepEqual(fxShareText({ groom: { agreed: 0, total: 2 } }), [
  "Groom verdicts accepted unchanged: 0 of 2", "Routes accepted unchanged: no reviews yet"]);
assert.deepEqual(fxShareText(undefined), []);
assert.deepEqual(fxShareText(null), []);

/* ---------- fxDailyText: the day's prioritisation in the Health panel ---------- */
const NOW = "2026-12-17T10:00:00Z";
const ON = { prioritize: { mode: "on" }, select: { mode: "on" } };
const day = (p, selected) => ({ day: "2026-12-17", selected: !!selected, prioritize: p });
assert.equal(fxDailyText(day({ outcome: "ok", attempts: 1, error: null }, true), NOW, ON),
  "Today's prioritisation is done. Today's selection has happened.");
assert.equal(fxDailyText(day({ outcome: "skipped", attempts: 0, error: "no outcome goals" }), NOW, ON),
  "Today's prioritisation was skipped: no outcome goals. Today's selection has not happened yet.");
assert.equal(fxDailyText(day({ outcome: "gave-up", attempts: 3, error: "the run timed out." }), NOW, ON),
  "Today's prioritisation gave up after 3 attempts: the run timed out. Today's selection has not happened yet.");
assert.equal(fxDailyText(day({ outcome: null, attempts: 1, error: "HTTP 529" }), NOW, ON),
  "Today's prioritisation failed 1 time and will be tried again: HTTP 529. Today's selection has not happened yet.");
assert.equal(fxDailyText(day({ outcome: null, attempts: 0, error: null }), NOW, ON),
  "Today's prioritisation has not run yet. Today's selection has not happened yet.");
assert.equal(fxDailyText({ day: "2026-12-17", selected: false }, NOW, ON),
  "Today's prioritisation has not run yet. Today's selection has not happened yet.");
// None yet today: a record from another day, or none at all.
assert.equal(fxDailyText(null, NOW, ON),
  "Today's prioritisation has not run yet. Today's selection has not happened yet.");
assert.equal(fxDailyText({ day: "2026-12-16", selected: true, prioritize: { outcome: "ok", attempts: 1 } }, NOW, ON),
  "Today's prioritisation has not run yet. Today's selection has not happened yet.");
// Switched off is said as such.
assert.equal(fxDailyText(null, NOW, { prioritize: { mode: "off" }, select: { mode: "off" } }),
  "Prioritisation is switched off. Selection is switched off.");
// A skip with no reason, and a status from an older server (no daily key): no sentence.
assert.equal(fxDailyText(day({ outcome: "skipped", attempts: 0, error: null }), NOW, undefined),
  "Today's prioritisation was skipped. Today's selection has not happened yet.");
assert.equal(fxDailyText(undefined, NOW, ON), null);

/* ---------- An older server's status: no card, no broken panel, no throw ---------- */
const oldStatus = {
  now: "2026-12-14T15:00:00Z",
  config: { enabled: true, tickMinutes: 10, probe: { enabled: true } },
  state: { lastTick: "2026-12-14T14:55:00Z", run: null },
  stopped: null, blackout: { active: false, until: null, next: null },
  board: {
    decide: [{ id: "BL-001", name: "Old", priority: "high", stageSince: "t", attempts: {},
               lastError: null, parkedFrom: null, parkedReason: null }],
    build: [{ id: "BL-002", name: "Old build", priority: "low", stageSince: "t", attempts: {} }],
    parked: [{ id: "BL-003", name: "Parked", stageSince: "t", attempts: {}, parkedReason: "x" }],
  },
  recent: [], days: {},
};
assert.equal(factoryHealth(oldStatus, T).state, "idle");
assert.deepEqual(oldStatus.board.decide.map(fxReviewCard), [null]);
assert.deepEqual(fxStaleRows(oldStatus.board), []);
assert.deepEqual(fxReadyRows(oldStatus.board), [
  { id: "BL-002", name: "Old build", stage: "build", route: "no route recorded" }]);
assert.deepEqual(fxShareText(oldStatus.review), []);
assert.equal(fxDailyText(oldStatus.daily, oldStatus.now, oldStatus.config.stages), null);

/* ---------- fxParkedRows: what a parked row shows and what its actions send ---------- */
assert.deepEqual(fxParkedRows({ parked: [
  { id: "BL-007", name: "Weekly digest", stageSince: "2026-12-12T10:00:00Z", parkedFrom: "groom",
    parkedReason: "groom failed 2 times: evidence[0].ref: src/x.py does not exist" },
  { id: "BL-008", name: "No reason", stageSince: "2026-12-13T10:00:00Z" }] }), [
  { id: "BL-007", name: "Weekly digest", since: "2026-12-12T10:00:00Z", from: "groom",
    reason: "groom failed 2 times: evidence[0].ref: src/x.py does not exist" },
  { id: "BL-008", name: "No reason", since: "2026-12-13T10:00:00Z", from: null, reason: "parked" }]);
for (const none of [undefined, null, {}, { parked: "x" }, { parked: [null] }]) {
  assert.deepEqual(fxParkedRows(none), [], JSON.stringify(none));
}
assert.deepEqual(fxParkedRows(oldStatus.board), [
  { id: "BL-003", name: "Parked", since: "t", from: null, reason: "x" }]);

console.log("editor_prompts.test.mjs: all assertions passed");
