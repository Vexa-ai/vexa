// node brain/packages/shell/tests/findlim_test.js · host.js: a box's find asks the core for as many as it asked, up to the core's most
const host = require("../ui/host.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const asked = [];
const f = (u) => { const j = (b) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) });
  if (u.startsWith("/v1/find?")) { asked.push(new URL("http://h" + u).searchParams.get("lim")); return j({ results: [] }) }
  return j({}) };
(async () => {
  const b = host.makeBrain(f, () => {});
  for (const lim of [500, 100, 7, 2000, 0, undefined]) await b.find({ kind: "Account", lim });
  ok("a find of 500 asks the core for 500", asked[0] === "500", asked);
  ok("fewer asks that many", asked[1] === "100" && asked[2] === "7", asked);
  ok("more than the core's most asks the most, never fewer", asked[3] === "500", asked);
  ok("none asked: one page of a list", asked[4] === "50" && asked[5] === "50", asked);
  console.log(fails ? fails + " failed" : "all ok"); process.exitCode = fails ? 1 : 0;
})();
