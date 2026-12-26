// node brain/packages/shell/tests/entriesfirst_test.js · sidebar(brain, early): early gets the entries as soon as the releases are in,
// before the counts the core keeps and the pinned pages; the whole model that follows is the same as without early.
const { sidebar, PINS_KEY } = require("../ui/sidebar.js");
let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }
const OP = "op", ME = "me", PAGE = "11111111-1111-4111-8111-111111111111";
function installed(id, name, uses, entries, types) {
  return [{ id: id, by: OP, vouched: true, body: { kind: "Installed", package: name, release: name + "@1.0.0", audience: "everyone",
            sidebar: entries.length ? [{ section: name, entries: entries }] : undefined } },
          { id: "r-" + id, by: OP, vouched: true, body: { kind: "PackageRelease", package: name, uses: uses, types: types || [] } }];
}
const PK = [
  installed("i-base", "Base", {}, [], ["Installed"]),
  installed("i-shell", "Shell", { Base: "^1.0" }, [{ label: "Waiting", reads: "waiting", fixed: true, hide_empty: true },
    { label: "Shared", reads: "shared", fixed: true }, { label: "Settings", reads: "settings", fixed: true, last: true }]),
  installed("i-requests", "Requests", { Shell: "^1.0" }, [{ label: "Requests", kind: "Request", rank: 20 }], ["Request"]),
  installed("i-docs", "Documents", { Shell: "^1.0" }, [{ label: "Documents", kind: "Document", rank: 30 }], ["Document"]),
];
// held: reads that stay open until let go (the counts and the pinned page), to see what early gets before them
function world(held, counts) {
  const records = { "collection:packages": { id: "p", by: OP, vouched: true, body: { kind: "Collection", name: "Packages" } } };
  PK.forEach(function (x) { records["installed:" + x[0].body.package] = x[0]; records["release:" + x[0].body.release] = x[1] });
  const page = { id: PAGE, by: OP, vouched: true, body: { kind: "Document", title: "Plan" }, facts: [] };
  const pins = { id: "pins", rev: 1, body: { kind: "Collection", name: "Pins" }, facts: [], links: [{ id: PAGE, dir: "out", kind: 133, by: ME }] };
  const gate = function (v) { return held ? held.then(function () { return v }) : Promise.resolve(v) };
  return { operator: async function () { return OP }, byKey: async function (k) { return records[k] || null },
    byId: function (id) { return id === PAGE ? gate(page) : Promise.resolve(Object.values(records).find(function (r) { return r.id === id }) || null) },
    members: async function (id) { return id === "p" ? PK.map(function (x) { return x[0].id }) : [] },
    whoami: async function () { return { caller: ME, groups: [] } },
    own: async function (key) { return key === PINS_KEY ? pins : null },
    waiting: function () { return gate({ count: counts.waiting }) }, shared: function () { return gate({ count: counts.shared }) } };
}
(async () => {
  let go; const held = new Promise(function (r) { go = r });
  let early = null, earlyAt = null, settled = false;
  const fullP = sidebar(world(held, { waiting: 0, shared: 3 }), function (m) { early = m; earlyAt = settled });
  fullP.then(function () { settled = true });
  for (let i = 0; i < 50 && !early; i++) await new Promise(function (r) { setTimeout(r, 2) });
  ok("early is called while the counts and the pinned page are still being read", !!early && earlyAt === false && !settled, { early: !!early, settled });
  const labels = (early && early.entries || []).map(function (e) { return e.label });
  ok("the early model is marked early and holds the shown entries a page needs (Requests, Documents) and Settings",
     early && early.early === true && ["Requests", "Documents", "Settings"].every(function (l) { return labels.indexOf(l) >= 0 }), labels);
  ok("...and no pinned page yet (those follow in the whole model)", early && !early.entries.some(function (e) { return e.pin === "pinned" }), labels);
  go();
  const full = await fullP;
  const fl = full.entries.map(function (e) { return e.label + ":" + e.pin + (e.count != null ? "=" + e.count : "") });
  ok("the whole model is not marked early; the hide_empty count of 0 drops Waiting, Shared keeps its count",
     full.early === undefined && fl.indexOf("Waiting:fixed=0") < 0 && !fl.some(function (x) { return x.indexOf("Waiting") === 0 }) && fl.indexOf("Shared:fixed=3") >= 0, fl);
  ok("the early model's Types are the whole model's (owned() reads them for a record page)", JSON.stringify(early.types) === JSON.stringify(full.types) && full.types.indexOf("Request") >= 0, { early: early.types, full: full.types });
  ok("the pinned page is in the whole model", full.entries.some(function (e) { return e.pin === "pinned" && e.id === PAGE }), fl);
  const plain = await sidebar(world(null, { waiting: 0, shared: 3 }));
  ok("the whole model is the same as without early (nothing about the sidebar changes)", JSON.stringify(plain) === JSON.stringify(full),
     { plain: plain.entries.map(function (e) { return e.label }), full: full.entries.map(function (e) { return e.label }) });
  const none = await sidebar(world(null, { waiting: null, shared: 2 }), function () {});
  ok("a count the core does not serve still drops its entry from the whole model", !none.entries.some(function (e) { return e.label === "Waiting" }), none.entries.map(function (e) { return e.label }));
  console.log(failed ? failed + " failed" : "entries first all passed"); process.exit(failed ? 1 : 0);
})();
