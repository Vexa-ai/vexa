// node brain/packages/shell/tests/newest_test.js · host.js newestPage(): a list opens with the rows its linked records name, newest first
global.shellWhen = { day: function (v) { return String(v).slice(0, 10) } }; const host = require("../ui/host.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const id = (n) => String(n).padStart(8, "0") + "-1111-4111-8111-111111111111", P = (n) => id(1000 + n), M = (n) => id(2000 + n);
const met = { link: 105, dir: "out", kind: "Meeting", newest: "started_at", count: "meetings", where: { status: ["completed"] } };
const type = (more) => Object.assign({ kind: "Type", name: "Person", list_orders: ["name"], list_columns: ["name", "last_met"], fields: { name: {} }, list_view: { linked: { last_met: met } } }, more);
ok("nothing asked: the column that gives a newest time", (host.linkedSort(type(), null) || {}).key === "last_met");
ok("asked by it, newest first", (host.linkedSort(type(), "-last_met") || {}).key === "last_met" && host.linkedSort(type(), "last_met") === null && host.linkedSort(type(), "-name") === null);
ok("a Type with an opening order of its own keeps it", host.linkedSort(type({ list_sort: "-at" }), null) === null);
ok("names only: no order", host.linkedSort(type({ list_view: { linked: { company: { link: 102, dir: "out", kind: "Company", names: "name" } } } }), null) === null);
const calls = (n, who) => Array.from({ length: n }, (_, i) => ({ id: M(i), who: who(i) }));
function world(ms, people, opt) {
  opt = opt || {}; const urls = [];
  const f = (u) => { urls.push(decodeURIComponent(u)); const j = (b) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) }), q = new URL("http://h" + u).searchParams, at = Number(q.get("cursor") || 0), lim = Number(q.get("lim") || 0);
    const cut = (all) => j({ results: all.slice(at, at + lim).map((x) => ({ id: x })), cursor: at + lim < all.length ? String(at + lim) : null });
    if (u.startsWith("/v1/find?kind=Meeting")) return opt.refuse ? Promise.resolve({ ok: false, status: 400, json: () => Promise.resolve({}) }) : cut(ms.map((m) => m.id));
    if (u.startsWith("/v1/find?kind=Person")) return cut(people);
    if (u.startsWith("/v1/nodes?") && q.get("ends")) return j({ nodes: q.get("ids").split(",").map((x) => ({ id: x, links: ms.find((m) => m.id === x).who.map((w) => ({ id: w, kind: 105, dir: "in", node: { id: w, body: JSON.stringify({ kind: "Person", name: w, off: w === opt.hidden }) } })).concat([{ id: "s", kind: 105, dir: "in", node: { id: id(9), body: { kind: "Space" } } }, { id: P(77), kind: 103, dir: "in", node: { id: P(77), body: { kind: "Person" } } }]) })) });
    return Promise.reject(new Error(u)) };
  return { brain: host.makeBrain(f, () => {}), urls };
}
const all = async (brain, hide) => { const out = [], pages = []; let c = null, n = 0; do { const p = await brain.newestPage("Person", { key: "last_met", spec: met }, c, hide || null, "name"); pages.push(p.results.length); out.push(...p.results.map((x) => x.id)); c = p.cursor } while (c && ++n < 50); return { out, pages } };
(async () => {
  const people = Array.from({ length: 30 }, (_, i) => P(i));
  let w = world([{ id: M(1), who: [P(5), P(3)] }, { id: M(2), who: [P(3)] }, { id: M(3), who: [P(9)] }], people), r = await all(w.brain);
  ok("the newest met lead, each once, then the rest in the list's own order", r.out.slice(0, 5).join() === [P(5), P(3), P(9), P(0), P(1)].join(), r.out.slice(0, 5));
  ok("everyone once", r.out.length === 30 && new Set(r.out).size === 30, r.out.length);
  ok("a record of another kind, or by another link, is no row", !r.out.includes(id(9)) && !r.out.includes(P(77)));
  ok("only times past, of the states that count, newest first", w.urls[0].includes('"op":"past"') && w.urls[0].includes('"value":["completed"]') && w.urls[0].includes("order=record.started_at&desc=1"), w.urls[0]);
  const many = Array.from({ length: 300 }, (_, i) => P(i));
  w = world(calls(170, (i) => [P(299 - i), P(299 - (i % 7))]), many); r = await all(w.brain);
  ok("over many pages: everyone once, the met in time's order", r.out.length === 300 && new Set(r.out).size === 300 && r.out[0] === P(299) && r.out[169] === P(130), [r.out.length, r.pages]);
  w = world([{ id: M(1), who: Array.from({ length: 120 }, (_, i) => P(i)) }], many); r = await all(w.brain);
  ok("one call with more people than a page holds: at most fifty a page, none lost", r.out.length === 300 && Math.max(...r.pages) <= 50 && r.out[119] === P(119), r.pages);
  w = world([], people); r = await all(w.brain);
  ok("nothing met: the list as it was", r.out.join() === people.join());
  w = world([], people, { refuse: true }); r = await all(w.brain);
  ok("their kind cannot be read in order: the list as it was", r.out.join() === people.join());
  w = world([{ id: M(1), who: [P(5), P(3)] }], people, { hidden: P(5) }); r = await w.brain.newestPage("Person", { key: "last_met", spec: met }, null, { field: "off", among: [true] }, "name");
  ok("a hidden row is not led in", r.results[0].id === P(3), r);
  process.exit(fails ? 1 : 0);
})();
