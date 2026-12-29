// tests/editor_filters.test.mjs
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";

const html = readFileSync(
  new URL("../skills/new-product-backlog/templates/editor.html", import.meta.url),
  "utf8",
);
const m = html.match(/\/\/ <applyFilters>([\s\S]*?)\/\/ <\/applyFilters>/);
assert.ok(m, "applyFilters sentinel block not found in editor.html");
const applyFilters = eval(`(${m[1].trim().replace(/^function applyFilters/, "function")})`);

const items = [
  { id: "BL-001", name: "Login page", description: "auth", notes: "", status: "new", priority: "high" },
  { id: "BL-002", name: "Billing", description: "stripe", notes: "soak", status: "pending", priority: "low" },
  { id: "BL-003", name: "Logout", description: "", notes: "", status: "shipped", priority: "high" },
];

// No filters -> all, default sort by id ascending.
let out = applyFilters(items, { search: "", statuses: [], priorities: [], sortKey: "id", sortDir: "asc" });
assert.deepEqual(out.map((i) => i.id), ["BL-001", "BL-002", "BL-003"]);

// Text search matches name/description/notes/id, case-insensitive.
out = applyFilters(items, { search: "log", statuses: [], priorities: [], sortKey: "id", sortDir: "asc" });
assert.deepEqual(out.map((i) => i.id), ["BL-001", "BL-003"]);

out = applyFilters(items, { search: "soak", statuses: [], priorities: [], sortKey: "id", sortDir: "asc" });
assert.deepEqual(out.map((i) => i.id), ["BL-002"]);

// Status filter (multi-select): empty means "all".
out = applyFilters(items, { search: "", statuses: ["new", "pending"], priorities: [], sortKey: "id", sortDir: "asc" });
assert.deepEqual(out.map((i) => i.id), ["BL-001", "BL-002"]);

// Priority filter composes with status filter.
out = applyFilters(items, { search: "", statuses: ["new", "shipped"], priorities: ["high"], sortKey: "id", sortDir: "asc" });
assert.deepEqual(out.map((i) => i.id), ["BL-001", "BL-003"]);

// Sort by name descending.
out = applyFilters(items, { search: "", statuses: [], priorities: [], sortKey: "name", sortDir: "desc" });
assert.deepEqual(out.map((i) => i.name), ["Logout", "Login page", "Billing"]);

// Sort by priority uses rank (critical<high<medium<low), not alphabetical.
out = applyFilters(items, { search: "", statuses: [], priorities: [], sortKey: "priority", sortDir: "asc" });
assert.deepEqual(out.map((i) => i.priority), ["high", "high", "low"]);

/* ---------- hideBlocked ---------- *
   An item is blocked when any dependency is unshipped or missing entirely —
   the same rule the row's "Blocked" badge uses. Embargo (doNotBuildBefore) is
   deliberately NOT part of this filter. */
const deps = [
  { id: "BL-001", name: "Auth", status: "shipped", priority: "high", dependencies: [] },
  { id: "BL-002", name: "Billing", status: "new", priority: "high", dependencies: ["BL-001"] },        // dep shipped -> not blocked
  { id: "BL-003", name: "Invoices", status: "new", priority: "high", dependencies: ["BL-002"] },       // dep unshipped -> blocked
  { id: "BL-004", name: "Reports", status: "new", priority: "high", dependencies: ["BL-001", "BL-002"] }, // one unshipped -> blocked
  { id: "BL-005", name: "Ghost", status: "new", priority: "high", dependencies: ["BL-999"] },          // missing dep -> blocked
  { id: "BL-006", name: "Standalone", status: "new", priority: "high" },                               // no deps field -> not blocked
];
const base = { search: "", statuses: [], priorities: [], sortKey: "id", sortDir: "asc" };

// Default (absent / false) keeps every item -> unchecked is a no-op.
out = applyFilters(deps, base);
assert.deepEqual(out.map((i) => i.id), ["BL-001", "BL-002", "BL-003", "BL-004", "BL-005", "BL-006"]);
out = applyFilters(deps, { ...base, hideBlocked: false });
assert.equal(out.length, 6);

// Checked drops only dependency-blocked items.
out = applyFilters(deps, { ...base, hideBlocked: true });
assert.deepEqual(out.map((i) => i.id), ["BL-001", "BL-002", "BL-006"]);

// Blockedness is judged against the full input list, not the surviving rows:
// BL-002 is filtered out by the status filter but still blocks BL-003.
out = applyFilters(deps, { ...base, hideBlocked: true, statuses: ["new"] });
assert.deepEqual(out.map((i) => i.id), ["BL-002", "BL-006"]);

// Composes with search.
out = applyFilters(deps, { ...base, hideBlocked: true, search: "bl-00" });
assert.deepEqual(out.map((i) => i.id), ["BL-001", "BL-002", "BL-006"]);

// An item depending on a discarded item is still blocked (not "shipped").
out = applyFilters(
  [
    { id: "BL-010", name: "Dropped", status: "discarded", priority: "low", dependencies: [] },
    { id: "BL-011", name: "Waiter", status: "new", priority: "low", dependencies: ["BL-010"] },
  ],
  { ...base, hideBlocked: true },
);
assert.deepEqual(out.map((i) => i.id), ["BL-010"]);

/* ---------- hideEmbargo ---------- *
   An item is embargoed when doNotBuildBefore is set AND strictly after the
   reference date — the same rule the row's "Embargo" badge uses. A date equal
   to today is NOT embargoed: the gate expires that morning, so the item is
   startable and stays visible. Dependencies are deliberately not part of this
   filter. `today` is injected via opts so the boundary is testable without
   mocking the clock. */
const TODAY = "2026-09-05";
const emb = [
  { id: "BL-101", name: "Now", status: "new", priority: "high", doNotBuildBefore: null },
  { id: "BL-102", name: "NoField", status: "new", priority: "high" },
  { id: "BL-103", name: "Past", status: "new", priority: "high", doNotBuildBefore: "2026-09-04" },
  { id: "BL-104", name: "Today", status: "new", priority: "high", doNotBuildBefore: "2026-09-05" },
  { id: "BL-105", name: "Tomorrow", status: "new", priority: "high", doNotBuildBefore: "2026-09-06" },
  { id: "BL-106", name: "NextYear", status: "new", priority: "high", doNotBuildBefore: "2027-01-01" },
];
const embBase = { ...base, today: TODAY };

// Default (absent / false) keeps every item -> unchecked is a no-op.
out = applyFilters(emb, embBase);
assert.deepEqual(out.map((i) => i.id),
  ["BL-101", "BL-102", "BL-103", "BL-104", "BL-105", "BL-106"]);
out = applyFilters(emb, { ...embBase, hideEmbargo: false });
assert.equal(out.length, 6);

// Checked drops only strictly-future dates. null, a missing field, a past date,
// and today's date all survive.
out = applyFilters(emb, { ...embBase, hideEmbargo: true });
assert.deepEqual(out.map((i) => i.id), ["BL-101", "BL-102", "BL-103", "BL-104"]);

// The boundary, asserted on its own so a regression names itself.
out = applyFilters(
  [{ id: "BL-104", name: "Today", status: "new", priority: "high", doNotBuildBefore: TODAY }],
  { ...embBase, hideEmbargo: true },
);
assert.deepEqual(out.map((i) => i.id), ["BL-104"], "a date equal to today is not embargoed");

// Composes with search and with the status filter.
out = applyFilters(emb, { ...embBase, hideEmbargo: true, search: "past" });
assert.deepEqual(out.map((i) => i.id), ["BL-103"]);
out = applyFilters(
  [
    { id: "BL-110", name: "A", status: "new", priority: "high", doNotBuildBefore: "2027-01-01" },
    { id: "BL-111", name: "B", status: "shipped", priority: "high", doNotBuildBefore: null },
    { id: "BL-112", name: "C", status: "new", priority: "high", doNotBuildBefore: null },
  ],
  { ...embBase, hideEmbargo: true, statuses: ["new"] },
);
assert.deepEqual(out.map((i) => i.id), ["BL-112"]);

/* The two hide toggles are independent and compose as AND. */
const both = [
  { id: "BL-201", name: "Clean", status: "new", priority: "high", dependencies: [], doNotBuildBefore: null },
  { id: "BL-202", name: "OnlyEmbargo", status: "new", priority: "high", dependencies: [], doNotBuildBefore: "2027-01-01" },
  { id: "BL-203", name: "OnlyBlocked", status: "new", priority: "high", dependencies: ["BL-299"], doNotBuildBefore: null },
  { id: "BL-204", name: "BothHolds", status: "new", priority: "high", dependencies: ["BL-299"], doNotBuildBefore: "2027-01-01" },
];
out = applyFilters(both, { ...embBase, hideEmbargo: true });
assert.deepEqual(out.map((i) => i.id), ["BL-201", "BL-203"]);
out = applyFilters(both, { ...embBase, hideBlocked: true });
assert.deepEqual(out.map((i) => i.id), ["BL-201", "BL-202"]);
out = applyFilters(both, { ...embBase, hideBlocked: true, hideEmbargo: true });
assert.deepEqual(out.map((i) => i.id), ["BL-201"]);

// Omitting opts.today falls back to the real current date. A date far in the
// past is never embargoed and one far in the future always is, whatever "now" is.
out = applyFilters(
  [
    { id: "BL-301", name: "LongPast", status: "new", priority: "high", doNotBuildBefore: "1970-01-01" },
    { id: "BL-302", name: "LongFuture", status: "new", priority: "high", doNotBuildBefore: "9999-12-31" },
  ],
  { ...base, hideEmbargo: true },
);
assert.deepEqual(out.map((i) => i.id), ["BL-301"]);

// "Needs you": what can be done now, whatever the status chips say.
const step = (when, closed) => ({ id: 1, when, text: "x", by: "groom", at: "t", ...(closed ? { closed } : {}) });
const theirs = [
  { id: "BL-401", name: "first", status: "new", priority: "high", yourSteps: [step("before")] },
  { id: "BL-402", name: "later", status: "new", priority: "high", yourSteps: [step("after")] },
  { id: "BL-403", name: "left", status: "shipped", priority: "low", yourSteps: [step("after")] },
  { id: "BL-404", name: "done", status: "shipped", priority: "low", yourSteps: [step("after", { how: "done" })] },
  { id: "BL-405", name: "mine", status: "pending", priority: "low", yourSteps: [step("all")] },
  { id: "BL-406", name: "gone", status: "discarded", priority: "low", yourSteps: [step("before")] },
  { id: "BL-407", name: "none", status: "new", priority: "low" },
  { id: "BL-408", name: "broken", status: "new", priority: "low", yourSteps: "x" },
  { id: "BL-409", name: "broken too", status: "new", priority: "low", yourSteps: [null, 5] },
];
out = applyFilters(theirs, { ...base, statuses: ["new"], needsYou: true });
assert.deepEqual(out.map((i) => i.id), ["BL-401", "BL-403", "BL-405"]);
out = applyFilters(theirs, { ...base, statuses: ["new"], needsYou: true, priorities: ["low"], search: "mine" });
assert.deepEqual(out.map((i) => i.id), ["BL-405"]);
assert.equal(applyFilters(theirs, { ...base }).length, theirs.length);

// "Manual only" shows the items the factory never picks, with the other filters.
{
  const rows = [
    { id: "BL-001", name: "a", status: "new", priority: "high", manualOnly: true },
    { id: "BL-002", name: "b", status: "new", priority: "high" },
    { id: "BL-003", name: "c", status: "shipped", priority: "high", manualOnly: true },
  ];
  const ids = (opts) => applyFilters(rows, Object.assign({}, base, opts)).map((i) => i.id);
  assert.deepEqual(ids({}), ["BL-001", "BL-002", "BL-003"]);
  assert.deepEqual(ids({ manualOnly: false }), ["BL-001", "BL-002", "BL-003"]);
  assert.deepEqual(ids({ manualOnly: true }), ["BL-001", "BL-003"]);
  assert.deepEqual(ids({ manualOnly: true, statuses: ["new"] }), ["BL-001"]);
}

console.log("editor_filters.test.mjs: all assertions passed");
