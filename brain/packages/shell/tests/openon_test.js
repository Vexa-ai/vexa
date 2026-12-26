// node brain/packages/shell/tests/openon_test.js · a list opens on All when no tab is asked and its first stage holds none; a tab asked for
// is shown as asked, even empty
global.shellWhen = { day: function (v) { return String(v).slice(0, 10) } }; const host = require("../ui/host.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const FLOW = { field: "stage", stages: { new: { start: true }, kept: {}, dropped: { kind: "final" } } };
const EMPTY = { recs: [], cursor: null, flow: FLOW, stage: "new" }, ALLP = { recs: [{ id: "a" }], cursor: null, flow: FLOW, stage: "all" };
(async () => {
  let asked = 0; const all = () => { asked++; return Promise.resolve(ALLP) };
  ok("no tab asked, the first stage empty: opens on All", (await host.openOn(EMPTY, { type: "Idea" }, null, all)) === ALLP);
  asked = 0;
  ok("a tab asked for is shown as asked, even empty", (await host.openOn(EMPTY, { type: "Idea", stage: "new" }, null, all)) === EMPTY && asked === 0);
  ok("a saved list is shown as asked", (await host.openOn(EMPTY, { type: "Idea", list: "x" }, null, all)) === EMPTY && asked === 0);
  ok("a board (its page empty by design) is never sent to All", (await host.openOn(EMPTY, { type: "Action" }, Promise.resolve({ opn: [] }), all)) === EMPTY && asked === 0);
  const FULL = { recs: [{ id: "n" }], cursor: null, flow: FLOW, stage: "new" };
  ok("a first stage with rows stays", (await host.openOn(FULL, { type: "Idea" }, null, all)) === FULL && asked === 0);
  ok("a first stage with more pages stays", (await host.openOn(Object.assign({}, EMPTY, { cursor: "c" }), { type: "Idea" }, null, all)).stage === "new" && asked === 0);
  ok("no Flow: as read", (await host.openOn({ recs: [], cursor: null, flow: null, stage: null }, { type: "Note" }, null, all)).stage === null && asked === 0);
  ok("All empty too: the first tab stays", (await host.openOn(EMPTY, { type: "Idea" }, null, () => Promise.resolve({ recs: [], flow: FLOW, stage: "all" }))) === EMPTY);
  ok("All failing: the first tab stays", (await host.openOn(EMPTY, { type: "Idea" }, null, () => Promise.reject(new Error("x")))) === EMPTY);
  console.log(fails ? fails + " failed" : "open on all passed"); process.exit(fails ? 1 : 0);
})();
