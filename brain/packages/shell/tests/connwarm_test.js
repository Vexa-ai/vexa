// node brain/packages/shell/tests/connwarm_test.js · host.js brain.warmConnections (Settings): the page load's own read of the connections, started
// at once; the first ask within 15 s takes it, once, and a later ask (after Disconnect) reads again.
global.shellWhen = { day: function (v) { return String(v).slice(0, 10) } }; const host = require("../ui/host.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const asked = [];
const f = (u) => { asked.push(u); return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ connections: [{ id: "c1", provider: "google-calendar" }] }) }) };
(async () => {
  const brain = host.makeBrain(f, () => {});
  ok("the brain can warm its connections", typeof brain.warmConnections === "function");
  brain.warmConnections(); await new Promise((r) => setTimeout(r, 10));
  const n0 = asked.filter((u) => /\/api\/connections/.test(u)).length;
  ok("warming reads them once, at once", n0 === 1, asked);
  const cs = await brain.connections();
  ok("the first ask takes the warmed read: no second request", asked.filter((u) => /\/api\/connections/.test(u)).length === 1 && cs.length === 1 && cs[0].id === "c1", { asked, cs });
  await brain.connections();
  ok("a later ask reads again (after Disconnect the row is read afresh)", asked.filter((u) => /\/api\/connections/.test(u)).length === 2, asked);
  console.log(fails ? fails + " failed" : "connwarm all passed"); process.exit(fails ? 1 : 0);
})();
