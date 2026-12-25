// node brain/packages/shell/tests/kept_test.js · what the core last answered shows at once, and only to the person it answered:
// kept under the caller and their groups, used only once whoami (read live) names them, refreshed on every visit, dropped at
// sign-out, at a 401, at a 404 and when another person signs in.
const host = require("../ui/host.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const tick = async (n) => { for (let i = 0; i < (n || 30); i++) await new Promise((r) => setImmediate(r)) };
const A = "11111111-1111-4111-8111-111111111111", B = "22222222-2222-4222-8222-222222222222", REC = "33333333-3333-4333-8333-333333333333";

// a browser's storage, shared by its tabs
function browser() {
  const ls = {}, disk = new Map();
  const cacheOf = (name) => ({
    match: async (k) => (disk.get(name) && disk.get(name).get(k)) || undefined,
    put: async (k, r) => { if (disk.has(name)) disk.get(name).set(k, r) },
    delete: async (k) => disk.has(name) && disk.get(name).delete(typeof k === "string" ? k : k.url.replace("http://x", "")),
    keys: async () => [...(disk.get(name) || new Map()).keys()].map((k) => ({ url: "http://x" + k })),
  });
  class Response { constructor(t, o) { this.t = t; this.h = (o && o.headers) || {}; this.headers = { get: (k) => this.h[k] } } text() { return Promise.resolve(this.t) } }
  const tab = () => ({ Response, localStorage: { getItem: (k) => (k in ls ? ls[k] : null), setItem: (k, v) => { ls[k] = String(v) }, removeItem: (k) => { delete ls[k] } },
    caches: { open: async (n) => { if (!disk.has(n)) disk.set(n, new Map()); return cacheOf(n) }, keys: async () => [...disk.keys()], delete: async (n) => disk.delete(n) } });
  return { tab, disk, ls, size: () => [...disk.values()].reduce((s, m) => s + m.size, 0) };
}
// a core that answers when told to: hold[path] waits
function core() {
  const c = { who: A, groups: ["g1"], name: "one", status: 200, asked: [], held: null, release: null };
  c.fetch = (u) => {
    c.asked.push(u);
    const say = (b, st) => ({ ok: (st || 200) < 400, status: st || 200, text: async () => JSON.stringify(b), json: async () => b });
    if (u === "/v1/whoami?space=0") return Promise.resolve(say({ caller: c.who, groups: c.groups.map((id) => ({ id })) }));
    const answer = () => say({ id: REC, body: JSON.stringify({ kind: "Person", name: c.name }) }, c.status);
    return c.held ? c.held.then(answer) : Promise.resolve(answer());
  };
  c.hold = () => { c.held = new Promise((r) => { c.release = () => { c.held = null; r() } }) };
  return c;
}
const load = (br, c, out, scripts) => { const kept = host.makeKept(br.tab(), scripts || "s1"); const brain = host.makeBrain(c.fetch, () => { kept.dropAll(); if (out) out.out = true }, null, kept); return { kept, brain } };
const nameOf = (r) => r && JSON.parse(r.body).name;

(async function () {
  // 1 · the first load reads the core; the next shows the kept answer while the core is still answering, then the difference
  const br = browser(), c = core();
  let t = load(br, c); t.brain.visit();
  ok("a first load reads the core", nameOf(await t.brain.byId(REC)) === "one");
  await t.brain.whoami(); await tick(); await t.brain.visit(); await t.brain.byId(REC); await tick();
  ok("the answer is kept", br.size() >= 1, [...br.disk.keys()]);
  t = load(br, c); c.name = "two"; c.hold();
  let v = t.brain.visit(); const n0 = c.asked.length;
  ok("a repeat load shows the kept answer before the core's", nameOf(await t.brain.byId(REC)) === "one");
  ok("and asks the core all the same", c.asked.slice(n0).some((u) => u.startsWith("/v1/node/")), c.asked.slice(n0));
  c.release();
  ok("the live answer differs: the visit says so", (await t.brain.settled(v)) === true);
  const n1 = c.asked.length; t.brain.again(v);
  ok("the redraw takes the live answer already read", nameOf(await t.brain.byId(REC)) === "two" && c.asked.length === n1, c.asked.slice(n1));
  v = t.brain.visit(); await t.brain.byId(REC);
  ok("an unchanged page is not drawn again", (await t.brain.settled(v)) === false);

  // 1b · a save made while the refresh is still out: the redraw never shows what was read before it
  c.hold(); c.name = "before"; v = t.brain.visit(); await t.brain.byId(REC); c.release(); await tick();
  t.brain.fresh(); c.name = "saved"; t.brain.again(v);
  ok("a save is never drawn over by an answer read before it", nameOf(await t.brain.byId(REC)) === "saved");

  // 2 · fresh() reads live: what is written over is never a kept copy
  c.name = "three"; t.brain.fresh();
  ok("fresh reads the core, never a kept copy", nameOf(await t.brain.byId(REC)) === "three");

  // 3 · another person, other groups: nothing of it
  c.hold(); c.who = B; t = load(br, c); t.brain.visit();
  let got = null; t.brain.byId(REC).then((r) => { got = r }); await tick();
  ok("another person sees no kept answer", got === null, got);
  ok("and the first person's copies are gone", ![...br.disk.keys()].some((k) => k.includes(A)), [...br.disk.keys()]);
  c.release(); await tick();
  c.who = A; t = load(br, c); t.brain.visit(); await t.brain.byId(REC); await t.brain.whoami(); await tick(); t.brain.visit(); await t.brain.byId(REC); await tick();
  c.groups = ["g2"]; c.hold(); t = load(br, c); t.brain.visit(); got = null; t.brain.byId(REC).then((r) => { got = r }); await tick();
  ok("a person whose groups changed sees no kept answer", got === null, got);
  c.release(); await tick();

  // 3b · a new Shell (other scripts): the same person's copies stay, so a page after an install is not cold
  t.brain.visit(); await t.brain.byId(REC); await tick();
  c.hold(); t = load(br, c, null, "s2"); t.brain.visit(); got = null; t.brain.byId(REC).then((r) => { got = r }); await tick();
  ok("a new Shell keeps the person's kept answers", got !== null, got);
  c.release(); await tick();

  // 4 · a record the core no longer shows: the copy is dropped and the visit redraws
  t.brain.visit(); await t.brain.byId(REC); await tick();
  c.status = 404; c.hold(); v = t.brain.visit(); await t.brain.byId(REC); c.release();
  ok("a record taken away: the visit redraws", (await t.brain.settled(v)) === true);
  t.brain.again(v); ok("and it is gone", (await t.brain.byId(REC)) === null);
  await tick(); ok("and no copy of it is left", ![...br.disk.values()].some((m) => [...m.keys()].some((k) => k.includes(REC))));
  c.status = 200;

  // 5 · sign-out in one tab: nothing left, and the other tab keeps nothing more
  const t2 = load(br, c); t.brain.visit(); await t.brain.byId(REC); await t2.brain.whoami(); await tick();
  await t2.kept.dropAll(); await tick();
  ok("sign-out leaves nothing", br.size() === 0 && br.ls["shell.kept"] === undefined, [br.size(), br.ls]);
  t.brain.fresh(); await t.brain.byId(REC); await tick();
  ok("another open tab keeps nothing more", br.size() === 0, br.size());

  // 6 · a 401 drops everything
  const o = {}; t = load(br, c, o); t.brain.visit(); await t.brain.whoami(); await tick(); t.brain.visit(); await t.brain.byId(REC); await tick();
  ok("kept again after signing in", br.size() >= 1);
  c.status = 401; t.brain.fresh(); await t.brain.byId(REC).catch(() => {}); await tick();
  ok("a 401 drops every copy", o.out === true && br.size() === 0, br.size());

  // 7 · a search, and who is asking, are never kept
  c.status = 200; t = load(br, c); t.brain.visit(); await t.brain.whoami(); await tick();
  await t.brain.v1("/find?q=x"); await t.brain.v1("/find?kind=Person&where=%22contains%22"); await tick();
  ok("a search and whoami are never kept", br.size() === 0, [...br.disk.values()].map((m) => [...m.keys()]));
  console.log(fails ? fails + " failed" : "kept all passed");
  process.exit(fails ? 1 : 0);
})();
