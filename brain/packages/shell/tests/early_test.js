// node brain/packages/shell/tests/early_test.js · a page load's reads: host.html's early script starts exactly the reads host.js asks
// for first; the brain takes each early answer once; records asked in one turn are one GET /v1/nodes?ids=; the releases are one
// read of two fields, started beside the Installed records; and the sidebar reads no path twice.
const fs = require("fs"), path = require("path"), vm = require("vm");
const host = require("../ui/host.js"), side = require("../ui/sidebar.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const j = (b, st) => Promise.resolve({ ok: (st || 200) < 400, status: st || 200, json: () => Promise.resolve(b) });

// 1 · host.html's early script and host.js earlyPaths name the same reads
const html = fs.readFileSync(path.join(__dirname, "..", "ui", "host.html"), "utf8");
const script = /<script>([\s\S]*?)<\/script>/.exec(html)[1];
function early(search) {
  const asked = [], win = { location: { search: search }, sessionStorage: { getItem: () => null },
    fetch: (u) => { asked.push(u); return j({}) } };
  vm.runInNewContext(script, { window: win, URLSearchParams, encodeURIComponent });
  return { asked, win };
}
for (const s of ["?t=Task", "?t=Person&s=-name", "?o=01a00000-aaaa-7bbb-8ccc-00000000000d", "?o=01A00000-AAAA-7BBB-8CCC-00000000000D", "?p=settings", "", "?t=bad"]) {
  const { asked, win } = early(s);
  const v1 = asked.filter((u) => u.startsWith("/v1")).map((u) => u.slice(3)).sort(), want = host.earlyPaths(s).slice().sort();
  ok("early script reads what host.js asks first: " + JSON.stringify(s), JSON.stringify(v1) === JSON.stringify(want), { v1, want });
  ok("early script reads the contracts: " + JSON.stringify(s), host.CONTRACTS.every((f) => asked.indexOf("{/*shell-at*/}/" + f) >= 0), asked);
  ok("an early answer is taken once", win.shellEarly.take("/whoami?space=0") && win.shellEarly.take("/whoami?space=0") === null);
}
ok("the head's script comes before the stylesheet (a script after one waits for it)", html.indexOf("<script>") < html.indexOf("shell.css"));
ok("colors.css is linked beside shell.css (not a wave after it)", /<link rel="stylesheet" href="{\/\*shell-at\*\/}\/colors.css">/.test(html));

// a small brain: the operator, the caller, Packages with three Installed records, their releases, Pins, one audience
const OP = "0a000000-0000-4000-8000-000000000001", ME = "88888888-8888-4888-8888-888888888888", COLL = "0c000000-0000-8000-8000-000000000001";
const PK = ["11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222", "33333333-3333-4333-8333-333333333333"];
const NAMES = ["Base", "Extra", "Shell"], REL = { Base: {}, Extra: { Base: "1" }, Shell: { Base: "1" } };
const inst = (i) => JSON.stringify({ kind: "Installed", package: NAMES[i], release: NAMES[i] + "@1.0." + i, version: "1.0." + i, audience: "everyone",
  sidebar: NAMES[i] === "Extra" ? [{ section: "Work", entries: [{ label: "Tasks", kind: "Task" }] }] : [] });
function core(asked) {
  return (u) => {
    asked.push(u);
    if (u === "/v1/health") return j({ operator: OP });
    if (u === "/v1/whoami?space=0") return j({ caller: ME, groups: [] });
    if (u.startsWith("/v1/nodes?key=collection%3Apackages&of=operator")) return j({ nodes: [{ id: COLL, by: OP, vouched: true, body: "{}", key: "collection:packages" }] });
    if (u.startsWith("/v1/nodes?key=shell%3Apins&of=me")) return j({ nodes: [], missing: ["shell:pins"] });
    if (u.startsWith("/v1/walk?node=" + COLL)) return j({ results: PK.map((id, i) => ({ id, depth: 1, body: inst(i).slice(0, 200) })) });
    if (u.startsWith("/v1/walk?node=" + ME)) return j({ results: [] });
    if (u.startsWith("/v1/nodes?ids=")) {
      const ids = decodeURIComponent(u.slice(14).split("&")[0]).split(",");
      return j({ nodes: ids.filter((id) => PK.indexOf(id) >= 0).map((id) => ({ id, by: OP, vouched: true, body: inst(PK.indexOf(id)), facts: [], links: [] })),
                 missing: ids.filter((id) => PK.indexOf(id) < 0) });
    }
    if (u.startsWith("/v1/node/")) { const id = u.slice(9).split("?")[0]; const i = PK.indexOf(id);
      return i < 0 ? j({ error: "not found" }, 404) : j({ id, by: OP, vouched: true, body: inst(i), facts: [], links: [] }) }
    if (u.startsWith("/v1/nodes?key=release")) {
      const keys = u.split("?")[1].split("&").filter((p) => p.startsWith("key=")).map((p) => decodeURIComponent(p.slice(4)));
      return j({ nodes: keys.map((k) => { const n = k.slice(8).split("@")[0]; return { key: k, id: k, by: OP, vouched: true,
        body: JSON.stringify({ types: n === "Extra" ? ["Task"] : n === "Base" ? ["Collection"] : [], uses: REL[n] }) } }), missing: [] });
    }
    return Promise.reject(new Error("unexpected " + u));
  };
}
global.shellDrawable = () => require("../ui/drawable.js");

(async function () {
  // 2 · records asked in one turn: one read; one alone: GET /v1/node/<id>; one not there: null
  let asked = [];
  let brain = host.makeBrain(core(asked), () => {});
  const got = await Promise.all([brain.byId(PK[0]), brain.byId(PK[1]), brain.byId("99999999-9999-4999-8999-999999999999")]);
  ok("three records asked at once are one GET /v1/nodes?ids=", asked.length === 1 && asked[0].startsWith("/v1/nodes?ids=") && asked[0].includes("facts_limit=20"), asked);
  ok("each answers its own record, a missing one null", got[0].id === PK[0] && got[1].id === PK[1] && got[2] === null, got);
  asked.length = 0; await brain.byId(PK[2]);
  ok("one record alone is GET /v1/node/<id>", asked.length === 1 && asked[0].startsWith("/v1/node/" + PK[2]), asked);
  // an id the answer leaves unread is read again alone
  asked = []; const part = host.makeBrain((u) => { asked.push(u);
    if (u.startsWith("/v1/nodes?ids=")) return j({ nodes: [{ id: PK[0], body: "{}" }], missing: [], unread: [PK[1]] });
    return j({ id: PK[1], body: "{}" }) }, () => {});
  const two = await Promise.all([part.byId(PK[0]), part.byId(PK[1])]);
  ok("an unread id is read again alone", two[1] && two[1].id === PK[1] && asked[1].startsWith("/v1/node/" + PK[1]), asked);

  // 3 · the byKey reads ask of=operator, and wait on no health read
  asked = []; brain = host.makeBrain(core(asked), () => {});
  await brain.byKey("collection:packages");
  ok("a key read is of=operator, with nothing before it", asked.length === 1 && asked[0].includes("&of=operator&"), asked);

  // 4 · an early answer is taken, not asked again
  asked = []; const taken = [];
  const pre = { "/whoami?space=0": j({ caller: ME, groups: [] }) };
  brain = host.makeBrain(core(asked), () => {}, { take: (k) => { taken.push(k); const r = pre[k] || null; delete pre[k]; return r } });
  await brain.whoami();
  ok("whoami answered by the early read", asked.indexOf("/v1/whoami?space=0") < 0 && taken.indexOf("/whoami?space=0") >= 0, { asked, taken });

  // 4b · the groups the person joined, audiences among them, are whoami's groups: no read of its own
  asked = [];
  const inAudience = { "/whoami?space=0": j({ caller: ME, groups: [{ id: "aud-1", body: null }, { id: "team-1", body: "{\"kind\":\"Group\"}" }] }) };
  brain = host.makeBrain(core(asked), () => {}, { take: (k) => { const r = inAudience[k] || null; delete inAudience[k]; return r } });
  const joined = await brain.joined();
  ok("joined: the groups whoami lists, an audience the person cannot read included", JSON.stringify(joined) === JSON.stringify(["aud-1", "team-1"]), joined);
  ok("joined: no walk of its own", asked.length === 0, asked);

  // 4c · a record is read once a visit: again after fresh(), and a Type key is not
  asked = []; brain = host.makeBrain(core(asked), () => {});
  await brain.byId(PK[0]); await brain.byId(PK[0]); await brain.byKey("collection:packages");
  const once1 = asked.length;
  brain.fresh(); await brain.byId(PK[0]); await brain.byKey("collection:packages");
  ok("fresh: the record is read again on the next visit, a key is not", once1 === 2 && asked.length === 3
     && asked[2].startsWith("/v1/node/" + PK[0]), asked);

  // 5 · the sidebar's reads: none twice; the releases one read of two fields, asked beside the Installed records
  asked = []; brain = host.makeBrain(core(asked), () => {});
  const model = await side.sidebar(brain);
  const dup = asked.filter((u, i) => asked.indexOf(u) !== i);
  ok("the sidebar reads no path twice", dup.length === 0, dup);
  const rel = asked.filter((u) => u.startsWith("/v1/nodes?key=release"));
  ok("every release in one read, two fields", rel.length === 1 && rel[0].includes("fields=types,uses") && NAMES.every((n) => rel[0].includes(encodeURIComponent("release:" + n))), rel);
  const ids = asked.findIndex((u) => u.startsWith("/v1/nodes?ids=")), r0 = asked.indexOf(rel[0]);
  ok("the releases are asked before the Installed records answer (beside them)", r0 >= 0 && ids >= 0 && r0 < ids + 2, asked);
  ok("the Installed records in one read", asked.filter((u) => u.startsWith("/v1/nodes?ids=") || u.startsWith("/v1/node/")).length === 1, asked);
  ok("the model carries the Types the releases own", JSON.stringify(model.types.slice().sort()) === JSON.stringify(["Collection", "Task"]), model.types);
  ok("the Tasks entry is listed", model.entries.some((e) => e.kind === "Task" && e.label === "Tasks"), model.entries);
  // 6 · a release the walk's first characters did not name is still read, from the full record
  asked = []; brain = host.makeBrain((u) => u.startsWith("/v1/walk?node=" + COLL)
    ? (asked.push(u), j({ results: PK.map((id) => ({ id, depth: 1, body: "{\"kind\": \"Inst" })) })) : core(asked)(u), () => {});
  const m2 = await side.sidebar(brain);
  ok("with no hint in the walk, the releases are read after the records, once", asked.filter((u) => u.startsWith("/v1/nodes?key=release")).length === 1
     && m2.types.indexOf("Task") >= 0, asked);
  await board();
  // 7 · a record that answers missing (gone, or not this sign-in's to see: the core says 404 for both) says the link opens nothing,
  // as an id in a link of another shape does, never a bare dash
  const hsrc = fs.readFileSync(path.join(__dirname, "..", "ui", "host.js"), "utf8"), rb = hsrc.slice(hsrc.indexOf("        if (r.record) {"), hsrc.indexOf("        if (r.type) {"));
  ok("a record you can't see: the link opens nothing (lost), not an empty page", rb.length > 0 && (rb.indexOf("if (!z) return lost()") >= 0 || /if \(!z\) return groupPage\(r\.record\)\.then\(function \(g\) \{ return g \|\| !current\(\) \? null : lost\(\) \}\)/.test(rb)) && rb.indexOf("frame.show(EMPTY") < 0, rb.slice(0, 300));
  console.log(fails ? "early FAILED " + fails : "early all passed"); process.exit(fails ? 1 : 0);
})().catch((e) => { console.log("FAIL", e); process.exit(1) });

// 8 · the board (a tree of records, ?t=Topic): its reads as a page load starts them (host.js start: the early reads, the sidebar
// and treeLoad side by side), answered a wave at a time, so a wave is one round trip: at most 4 in a row, one find of the Topics
// (never a plain list's first page beside the tree's own), one walk of Packages; and the Parent links, answered by the core as a
// number (151), nest each page under its parent, the root (no parent, pages under it) at the top
async function board() {
  const TYPE = "0e000000-0000-4000-8000-000000000001", VW = "0e000000-0000-4000-8000-000000000002";
  const ROOT = "01a00000-0000-7000-8000-000000000011", GOAL = "01a00000-0000-7000-8000-000000000012", AREA = "01a00000-0000-7000-8000-000000000013",
        LONE = "01a00000-0000-7000-8000-000000000019";
  const PARENT = 151;   // as the core answers a package's LinkKind: its number (Base's Parent)
  const topic = (id, name, role, up, kids) => ({ id, by: OP, vouched: true, at: "2026-12-10T14:53:00+00:00", body: JSON.stringify({ kind: "Topic", name, role_in_tree: role, state: "started" }),
    facts: [], links: (up ? [{ id: up, kind: PARENT, dir: "out", readable: true }] : []).concat((kids || []).map((k) => ({ id: k, kind: PARENT, dir: "in", readable: true }))) });
  const TOPICS = [topic(ROOT, "Root", "root", null, [GOAL]), topic(GOAL, "Goal one", "goal", ROOT, [AREA]),
               topic(AREA, "Area two", "area", GOAL), topic(LONE, "Lone", "other", null)];
  const type = { kind: "Type", name: "Topic", list_view: { about: "Every topic", tree: { link: PARENT, role: "role_in_tree", sub: "state", orphans: "No parent" } } };
  const words = { kind: "ViewWords", on: "type:Topic", package: "Topics", layer: 3, tree: { order: "root|goal|area", waits_title: "Waiting" } };
  const inner = core([]);
  const queue = [], waves = [], asked = [];
  const fetchFn = (u) => new Promise((res) => queue.push({ u, res }));
  function answer(u) {
    asked.push(u);
    if (u.startsWith("/v1/nodes?key=type%3ATopic")) return j({ nodes: [{ id: TYPE, by: OP, vouched: true, key: "type:Topic", body: JSON.stringify(type) }] });
    if (u.startsWith("/v1/nodes?key=kind%3ATopic")) return j({ nodes: [], missing: ["kind:Topic"] });
    if (u.startsWith("/v1/find?kind=ViewWords")) return j({ results: [{ id: VW }] });
    if (u.startsWith("/v1/find?kind=Contribution")) return j({ results: [] });   // no extension point used
    if (u.startsWith("/v1/nodes?ids=" + VW)) return j({ nodes: [{ id: VW, by: OP, vouched: true, body: JSON.stringify(words) }] });
    if (u.startsWith("/v1/find?kind=Topic")) return j({ results: TOPICS.map((n) => ({ id: n.id })) });
    if (u.startsWith("/v1/nodes?ids=" + TOPICS[0].id)) return j({ nodes: TOPICS });
    return inner(u);
  }
  global.sessionStorage = { getItem: () => null, setItem: () => {} };
  host.viewWordsNewLoad();
  const pre = {}; host.earlyPaths("?t=Topic").forEach((p) => { pre[p] = fetchFn("/v1" + p) });   // host.html's early script, before host.js
  const brain = host.makeBrain(fetchFn, () => {}, { take: (k) => { const r = pre[k] || null; delete pre[k]; return r } });
  let done = false, out = null;
  Promise.all([side.sidebar(brain), host.treeLoad(brain, "Topic")]).then((y) => { out = y; done = true }, (e) => { out = e; done = true });
  const settle = async () => { for (let i = 0; i < 20; i++) await new Promise((r) => setImmediate(r)) };
  await settle();
  while (queue.length) { const wave = queue.splice(0); waves.push(wave.map((q) => q.u)); wave.forEach((q) => answer(q.u).then(q.res)); await settle() }
  delete global.sessionStorage;
  ok("board: the tree and the sidebar are read", done && Array.isArray(out) && out[1] && out[1].recs.length === 4, out && out.message ? out.message : waves);
  ok("board: at most 4 requests in a row (each wave one round trip)", waves.length <= 4, waves);
  ok("board: one find of the Topics, never a list's first page beside the tree's", asked.filter((u) => u.startsWith("/v1/find?kind=Topic")).length === 1, asked);
  ok("board: Packages walked once (the sidebar and the ViewWords' stamp share it)", asked.filter((u) => u.startsWith("/v1/walk?node=" + COLL)).length === 1, asked);
  ok("board: the ViewWords find goes out beside the Topics' find, not after the sidebar",
     waves.findIndex((w) => w.some((u) => u.startsWith("/v1/find?kind=ViewWords"))) === waves.findIndex((w) => w.some((u) => u.startsWith("/v1/find?kind=Topic"))), waves);
  ok("board: no single-node read", !asked.some((u) => u.startsWith("/v1/node/")), asked);
  if (!out || !out[1]) return;
  global.shellWords = () => ({ LABELS: {}, MISSING: "—" });
  const comp = host.treePage("Topics", out[1].recs, out[1].tv, "Topic", type.list_view);
  let nodes = null; (function walk(n) { if (!n) return; if (n.c === "tree") nodes = n.p.nodes; (n.kids || []).forEach(walk) })(comp.page);
  const par = {}; (nodes || []).forEach((n) => { par[n.name] = n.parent });
  ok("board: a Parent link answered as the number 151 nests each page under its parent",
     par["Area two"] === GOAL && par["Goal one"] === ROOT && par.Root === "" && par.Lone === "", par);
  ok("board: the tree's link code is the Type's (its LinkKind's code), merged words never change it", out[1].tv.link === PARENT && out[1].tv.order === "root|goal|area", out[1].tv);
  ok("board: the breadcrumb and the tree find a parent by one rule (an unreadable link is none)", host.upLink(TOPICS[2], PARENT).id === GOAL
     && host.upLink({ links: [{ id: GOAL, kind: 151, dir: "out", readable: false }] }, PARENT) === null && host.upLink(TOPICS[2], 103) === null);
}
