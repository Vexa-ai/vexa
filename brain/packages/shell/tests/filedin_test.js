// node brain/packages/shell/tests/filedin_test.js · host.js filedIn: kept for the visit; a walk that fails rejects, never “filed nowhere”
const host = require("../ui/host.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const walks = [];
let mode = "ok";
const f = (u) => {
  const j = (b, st) => Promise.resolve({ ok: !st, status: st || 200, json: () => Promise.resolve(b) });
  if (u.startsWith("/v1/walk?")) { walks.push(u); if (mode === "down") return j({ error: "down" }, 503);
    return j({ results: [{ id: "S1", depth: 1 }, { id: "deep", depth: 2 }] }) }
  if (u.startsWith("/v1/whoami")) return j({ caller: "11111111-1111-4111-8111-111111111111" });   // a write asks first who is signed in
  if (u === "/v1/batch") return j({ results: [] });
  return j({}) };
(async () => {
  const b = host.makeBrain(f, () => {});
  const a1 = await b.filedIn("A1"), a2 = await b.filedIn("A1");
  ok("what it is filed in, depth 1 only", JSON.stringify(a1) === '["S1"]', a1);
  ok("kept for the visit: the same record is walked once", walks.length === 1 && JSON.stringify(a2) === '["S1"]', walks);
  mode = "down";
  let threw = false; try { await b.filedIn("B2") } catch (e) { threw = true }
  ok("a walk that fails rejects, never an empty list", threw);
  mode = "ok";
  const b2 = await b.filedIn("B2");
  ok("a failed walk isn't kept: asked again, it reads", JSON.stringify(b2) === '["S1"]', b2);
  const w0 = walks.length;
  await b.write([{ op: "link", src: "A1", dst: "S2", kind: "in" }]);
  await b.filedIn("A1");
  ok("a link written from it: what it is filed in is read again", walks.length === w0 + 1, walks.length - w0);
  await b.filedIn("C3"); const w1 = walks.length; await b.write([{ op: "edit", id: "Z9", set: {} }]); await b.filedIn("C3");
  ok("a write about another record keeps it", walks.length === w1, walks.length - w1);
  console.log(fails ? fails + " failed" : "all ok"); process.exitCode = fails ? 1 : 0;
})();
