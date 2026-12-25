// node brain/packages/shell/tests/warm_test.js · host.js brain.warm: a page's reads started before they are
// needed. The next ofType with the same arguments within 15 s takes the warmed read, once; other arguments, or a second ask, read again.
global.shellWhen = { day: function (v) { return String(v).slice(0, 10) } }; const host = require("../ui/host.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const finds = [];
const f = (u) => { const j = (b) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) });
  if (u.startsWith("/v1/find?kind=Contribution")) return j({ results: [], cursor: null });   // the extension points' find: once a page load, not a list's
  if (u.startsWith("/v1/find?")) { finds.push(u); return j({ results: [], cursor: null }) }
  if (u.startsWith("/v1/nodes?key=") || u.startsWith("/v1/node")) return j({ nodes: [], missing: [] });
  return j({}) };
(async () => {
  const brain = host.makeBrain(f, () => {});
  ok("the brain can warm a read", typeof brain.warm === "function");
  brain.warm("Meeting", "-started_at"); brain.warm("Company");
  await new Promise((r) => setTimeout(r, 20));
  const n0 = finds.length;
  ok("warming reads at once: one find each", n0 === 2, finds);
  await brain.ofType("Meeting", null, "-started_at"); await brain.ofType("Company");
  ok("the same reads asked next take the warmed ones: no find more", finds.length === n0, finds.slice(n0));
  await brain.ofType("Company");
  ok("a warmed read is taken once: asked again, it is read again", finds.length === n0 + 1, finds.slice(n0));
  brain.warm("Company"); await new Promise((r) => setTimeout(r, 20)); const n1 = finds.length;
  await brain.ofType("Company", null, "name");
  ok("other arguments never take it", finds.length === n1 + 1, finds.slice(n1));
  // a board's stages (the page load starts them before its route runs; the route warms them again, then takes them)
  const n2 = finds.length;
  brain.warm("Order", null, "open"); brain.warm("Order", null, "done");
  await new Promise((r) => setTimeout(r, 20));
  ok("a stage is warmed apart: one find each", finds.length === n2 + 2, finds.slice(n2));
  brain.warm("Order", null, "open"); await new Promise((r) => setTimeout(r, 20));
  ok("warming it again while the first is fresh starts no second read", finds.length === n2 + 2, finds.slice(n2));
  await brain.ofType("Order", null, null, "open"); await brain.ofType("Order", null, null, "done");
  ok("the route's stage reads take the warmed ones: no find more", finds.length === n2 + 2, finds.slice(n2));
  await brain.ofType("Order", null, null, "open");
  ok("...once: a later visit reads the stage afresh", finds.length === n2 + 3, finds.slice(n2));
  console.log(fails ? fails + " failed" : "warm all passed"); process.exit(fails ? 1 : 0);
})();
