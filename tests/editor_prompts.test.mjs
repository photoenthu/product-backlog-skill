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
                    "fxHoldResumable"]) {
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

console.log("editor_prompts.test.mjs: all assertions passed");
