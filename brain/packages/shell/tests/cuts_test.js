// node brain/packages/shell/tests/cuts_test.js · view.cuts: a tab beside the stage tabs that lists the records with one field set,
// whatever their stage; a Flow's own stage of that name wins.
global.shellWhen = { day: function (v) { return String(v).slice(0, 10) } }; const host = require("../ui/host.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const OP = "0a000000-0000-4000-8000-000000000001";
const TYPE = { kind: "Type", list_view: { cuts: { went_wrong: { label: "Went wrong", exists: "failed" } } } };
const FLOW = { field: "stage", stages: { open: { kind: "active", start: true }, waiting: { kind: "resting" }, solved: { kind: "final" } } };
const finds = [];
const f = (u) => { const j = (b) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) });
  if (u === "/v1/health") return j({ operator: OP });
  if (u.startsWith("/v1/nodes?key=type%3ARequest")) return j({ nodes: [{ id: "t", by: OP, vouched: true, body: JSON.stringify(TYPE) }] });
  if (u.startsWith("/v1/nodes?key=kind%3ARequest")) return j({ nodes: [{ id: "k", by: OP, vouched: true, body: JSON.stringify({ base: { flow: FLOW } }) }] });
  if (u.startsWith("/v1/find?")) { finds.push(decodeURIComponent(u)); return j({ results: [], cursor: null }) }
  return j({ nodes: [], missing: [] }) };
(async () => {
  ok("a cut is read from the Type's view", JSON.stringify(host.cutOf(TYPE, FLOW, "went_wrong")) === JSON.stringify({ label: "Went wrong", exists: "failed" }));
  ok("a stage of the Flow with that name wins", host.cutOf({ list_view: { cuts: { open: { label: "x", exists: "failed" } } } }, FLOW, "open") === null);
  ok("all is never a cut, nor a name the view does not declare", host.cutOf(TYPE, FLOW, "all") === null && host.cutOf(TYPE, FLOW, "nope") === null);
  const brain = host.makeBrain(f, () => {});
  const pg = await brain.ofType("Request", null, null, "went_wrong");
  const q = finds[finds.length - 1] || "";
  ok("its tab reads the records with the field set, whatever their stage", q.indexOf('"path":"record.failed","op":"exists"') > 0 && q.indexOf("record.stage") < 0, q);
  ok("the page says the cut is the tab shown", pg && pg.stage === "went_wrong", pg);
  await brain.ofType("Request", null, null, "waiting");
  ok("a stage tab still reads its stage", (finds[finds.length - 1] || "").indexOf('"path":"record.stage","op":"eq","value":"waiting"') > 0, finds[finds.length - 1]);
  console.log(fails ? fails + " failed" : "cuts all passed"); process.exit(fails ? 1 : 0);
})();
