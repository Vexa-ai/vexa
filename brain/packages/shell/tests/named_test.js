// node brain/packages/shell/tests/named_test.js · brain.named(kind, name): each name by the term index first (q), all at once, and the
// any-eq find, which reads every record of the kind, only for the names q left unfound. The exact name still decides: a q hit with
// another name is never taken; of two of one name, the one met most.
require("./compiled.js");
global.shellWords = require("../ui/words.js").shellWords;
const host = require("../ui/host.js");
let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }
const id = (n) => "01a00000-0000-7000-8000-00000000000" + n;
const C = {}; C[id(1)] = { kind: "Company", name: "Larkfield" }; C[id(2)] = { kind: "Company", name: "Larkfield Labs" }; C[id(3)] = { kind: "Company", name: "Larkfield", meetings: 3 };
C[id(4)] = { kind: "Company", name: "Sage Labs" };   // q does not find it (say, an odd token): the exact find must
const asked = []; let hold = null, release = null;
const say = (b) => ({ ok: true, status: 200, text: async () => JSON.stringify(b), json: async () => b });
const fetch = (u) => {
  asked.push(u); const url = new URL("http://x" + u), p = url.pathname, q = url.searchParams;
  if (p === "/v1/whoami?space=0") return Promise.resolve(say({ caller: "me", groups: [] }));
  if (p === "/v1/find" && q.get("q")) { const t = q.get("q").toLowerCase(); return Promise.resolve(say({ results: Object.keys(C).filter((k) => k !== id(4) && C[k].name.toLowerCase().includes(t.split(" ")[0])).map((k) => ({ id: k })) })) }
  if (p === "/v1/find" && q.get("where") && hold) return hold.then(() => fetch(u.replace("find?", "find?_=1&")));
  if (p === "/v1/find" && q.get("where")) { const w = JSON.parse(q.get("where")).any.map((x) => x.value); return Promise.resolve(say({ results: Object.keys(C).filter((k) => w.includes(C[k].name)).map((k) => ({ id: k })) })) }
  if (p === "/v1/nodes") return Promise.resolve(say({ nodes: q.get("ids").split(",").filter((k) => C[k]).map((k) => ({ id: k, body: JSON.stringify(C[k]) })) }));
  return Promise.resolve(say({}));
};
(async () => {
  const brain = host.makeBrain(fetch, () => {}, null, null);
  const got = await Promise.all(["Larkfield", "Larkfield Labs", "Sage Labs", "Nobody Inc"].map((n) => brain.named("Company", n)));
  ok("the exact name decides; of two Larkfield, the one met most", got[0] === id(3) && got[1] === id(2), got);
  ok("a name q misses is found by the exact find", got[2] === id(4), got);
  ok("a name nobody has: null", got[3] === null, got);
  const qs = asked.filter((u) => /\/find\?/.test(u) && /&q=/.test(u)).length, eqs = asked.filter((u) => /\/find\?/.test(u) && /where=/.test(u));
  ok("one q find per name, all asked together", qs === 4, qs);
  ok("an exact find only for each name q left unfound, one each", eqs.length === 2 && eqs.every((u) => !decodeURIComponent(u).includes("Larkfield")) && eqs.some((u) => decodeURIComponent(u).includes("Sage Labs")), eqs.map(decodeURIComponent));
  // a name that falls back holds only its own cell: Larkfield is answered while Sage Labs' exact find is still out
  const b2 = host.makeBrain(fetch, () => {}, null, null); hold = new Promise((r) => { release = r });
  let larkfield = null, sage = "pending"; b2.named("Company", "Larkfield").then((x) => { larkfield = x }); b2.named("Company", "Sage Labs").then((x) => { sage = x });
  await new Promise((r) => setTimeout(r, 120));
  ok("a name q finds is answered while another waits on its exact find", larkfield === id(3) && sage === "pending", [larkfield, sage]);
  hold = null; release(); await new Promise((r) => setTimeout(r, 50));
  ok("and the other is answered once its exact find is", sage === id(4), sage);
  ok("q asks for the core's most, 100", asked.filter((u) => /&q=/.test(u)).every((u) => /lim=100/.test(u)));
  console.log(failed ? failed + " failed" : "named all passed");
  process.exit(failed ? 1 : 0);
})();
