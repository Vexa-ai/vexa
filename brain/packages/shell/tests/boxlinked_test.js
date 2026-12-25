// node brain/packages/shell/tests/boxlinked_test.js · host.js linked: the records linked to one record, one walk page, read whole
const host = require("../ui/host.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const id = (i) => "01a00000-0000-7000-8000-" + String(i).padStart(12, "0");
const TO = "01b00000-0000-7000-8000-000000000001";
function brainWith(walk) {
  const calls = { walk: [], nodes: [] }, open = { n: 0, most: 0 };
  const j = (b) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) });
  const f = (u) => {
    if (u.startsWith("/v1/walk?")) { calls.walk.push(u); return j(walk) }
    if (u.startsWith("/v1/nodes?")) {
      const ids = new URL("http://h" + u).searchParams.get("ids").split(",");
      calls.nodes.push(ids.length); open.n++; open.most = Math.max(open.most, open.n);
      return new Promise((r) => setTimeout(r, 5)).then(() => { open.n--; return j({ nodes: ids.filter((x) => x !== id(2)).map((x) => ({ id: x, body: JSON.stringify({ kind: x === id(3) ? "Task" : "Note", n: x }) })) }) });
    }
    return j({});
  };
  return { b: host.makeBrain(f, () => {}), calls, open };
}
(async () => {
  // 120 linked: one hidden (no body from the walk), one hidden from /nodes (id 2), one ended
  const res = []; for (let i = 1; i <= 120; i++) res.push({ id: id(i), depth: 1, body: i === 5 ? null : "{}" , ended: i === 7 || undefined });
  let t = brainWith({ results: res });
  let r = await t.b.linked(TO, 103, "in");
  ok("one walk: the record, its kind, the way, one page of 500", t.calls.walk.length === 1 && /node=01b00000-0000.*&kind=103&dir=in&depth=1&lim=500/.test(t.calls.walk[0]), t.calls.walk);
  ok("bodies read whole in 50s", JSON.stringify(t.calls.nodes) === JSON.stringify([50, 50, 18]), t.calls.nodes);
  ok("the reads go together, not one after another", t.open.most === 3, t.open.most);
  const got = r.rows.map((x) => x.id);
  ok("a record the walk can't show is left out", !got.includes(id(5)), got.length);
  ok("a record /nodes doesn't answer is left out", !got.includes(id(2)), got.length);
  ok("an ended record is left out", !got.includes(id(7)), got.length);
  ok("bodies whole, parsed", r.rows[0].body.kind === "Note" && r.rows[0].body.n === id(1), r.rows[0]);
  await t.b.linked(TO, 103, "in");
  ok("read once a page", t.calls.walk.length === 1 && t.calls.nodes.length === 3, t.calls);
  // past one page: the walk's own cursor says so
  t = brainWith({ results: res.slice(0, 3), cursor: "c1" });
  r = await t.b.linked(TO, 103, "in");
  ok("the walk has more (its cursor): too_many, no bodies read", r.too_many === true && t.calls.nodes.length === 0, [r, t.calls.nodes]);
  t = brainWith(null);
  ok("no walk answer: null (refused)", (await t.b.linked(TO, 103, "in")) === null);
  console.log(fails ? fails + " failed" : "all ok"); process.exitCode = fails ? 1 : 0;
})();
