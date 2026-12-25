// node brain/packages/shell/tests/joined_test.js · host.js joinedOf(): a list's columns from another kind's records
global.shellWhen = { day: function (v) { return String(v).slice(0, 10) } }; const host = require("../ui/host.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const same = (n, got, want) => ok(n, JSON.stringify(got) === JSON.stringify(want), { got: got, want: want });
const A = "11111111-1111-4111-8111-111111111111", B = "22222222-2222-4222-8222-222222222222", asked = [];
let found = ["x1", "x2"], some = false, dead = false;
const accts = { x1: { kind: "Account", domain: "larkfield.test", plan: "seedling", transcribed: 3, last_use: "2026-12-01T00:00:00Z" },
                x2: { kind: "Account", domain: "larkfield.test", plan: "orchard", transcribed: 4, last_use: "2026-12-10T00:00:00Z" } };
const f = (u) => { asked.push(u); const j = (b) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) });
  if (dead) return Promise.reject(new Error("down"));
  if (u === "/v1/find?kind=Account&lim=1") return j({ results: some ? [{ id: "x9" }] : [] });
  if (u.startsWith("/v1/find?kind=Account")) return j({ results: found.map((id) => ({ id })), cursor: null });
  if (u.includes("&ends=1")) return j({ nodes: [] });
  if (u.startsWith("/v1/nodes?ids=")) return j({ nodes: found.map((id) => ({ id, body: JSON.stringify(accts[id]) })) });
  return Promise.reject(new Error(u)) };
const spec = { kind: "Account", by: "domain", match: "domain", columns: [{ key: "plan", field: "plan", words: { seedling: "Seedling" } },
  { key: "n", field: "transcribed", as: "number" }, { key: "used", field: "last_use", as: "when" }] };
const recs = [{ id: A, body: JSON.stringify({ kind: "Company", domain: "larkfield.test" }) }, { id: B, body: { kind: "Company" } }];
(async () => {
  let brain = host.makeBrain(f, () => {}), j = await brain.joinedOf(spec, recs);
  ok("numbers add up, the newest moment wins, words said once each", j && JSON.stringify(j[A]) === JSON.stringify({ plan: "Seedling, orchard", n: 7, used: shellWhen.day("2026-12-10T00:00:00Z") }), j);
  ok("a row nothing names has none", j && j[B] === undefined, j);
  ok("only the rows shown are asked of", decodeURIComponent(asked[0]).includes('"value":["larkfield.test"]') || decodeURIComponent(asked[1]).includes('"value":["larkfield.test"]'), asked);
  found = ["x2"]; delete accts.x2.plan; brain = host.makeBrain(f, () => {}); j = await brain.joinedOf(spec, recs);
  ok("a field an account lacks is left out: the page refuses an undefined one", j && !("plan" in j[A]) && j[A].n === 4, j);
  found = []; brain = host.makeBrain(f, () => {});
  ok("one who may see none has no such columns", await brain.joinedOf(spec, recs) === null);
  some = true; brain = host.makeBrain(f, () => {});
  ok("one who may see some, none of them on these rows, keeps the columns", JSON.stringify(await brain.joinedOf(spec, recs)) === "{}");
  dead = true; brain = host.makeBrain(f, () => {});
  ok("a read that fails leaves the list as it is", await brain.joinedOf(spec, recs) === null);
  ok("no row to ask of, nothing asked", await brain.joinedOf(spec, [recs[1]]) === null);
  // the rows' own links, in one read: all there is where a record names its row by id; told early where it names it by a field
  dead = false; found = ["x1", "x2"]; accts.x2.plan = "orchard";
  const pa = { p1: { id: "p1", body: JSON.stringify({ kind: "Account", person: A, transcribed: 5 }) }, p2: { id: "p2", body: JSON.stringify({ kind: "Account", person: A, transcribed: 2 }) } };
  const idSpec = Object.assign({}, spec, { by: "person", match: "id" }); let cut = false, lk = [], scans = 0;
  const h = (u) => { lk.push(u); const j = (b) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) });
    if (u.includes("&ends=1")) return j({ nodes: [{ id: A, links_next: cut ? "in:1:x" : null, links: [{ id: "p1", node: pa.p1 }, { id: "p2", node: pa.p2 }, { id: "no", node: null }] }, { id: B, links: [{ id: "p1", node: pa.p1 }] }] });
    if (u.startsWith("/v1/find?kind=Account")) { scans++; return j({ results: [{ id: "p1" }, { id: "p2" }], cursor: null }) }
    if (u.startsWith("/v1/nodes?ids=")) return j({ nodes: [pa.p1, pa.p2] });
    return Promise.reject(new Error(u)) };
  brain = host.makeBrain(h, () => {}); j = await brain.joinedOf(idSpec, recs);
  ok("by id: one read, no search, each account counted once", j && j[A].n === 7 && !j[B] && lk.length === 1 && scans === 0, [j, lk]);
  cut = true; brain = host.makeBrain(h, () => {}); j = await brain.joinedOf(idSpec, recs);
  ok("by id, links cut short: the search answers", j && j[A].n === 7 && scans === 1, [j, scans]);
  lk = []; cut = false; brain = host.makeBrain(h, () => {});
  await brain.joinedOf(idSpec, Array.from({ length: 45 }, (_, i) => ({ id: A.slice(0, -2) + (10 + i), body: { kind: "Person" } })));
  ok("at most twenty rows a read", lk.filter((u) => u.includes("&ends=1")).length === 3 && lk.filter((u) => u.includes("&ends=1")).every((u) => new URL("http://h" + u).searchParams.get("ids").split(",").length <= 20), lk);
  let early = [], release; const slow = (u) => { const j = (b) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) });
    if (u.includes("&ends=1")) return j({ nodes: [{ id: A, links: [{ id: "x1", node: { id: "x1", body: JSON.stringify(accts.x1) } }] }] });
    if (u.startsWith("/v1/find?")) return new Promise((r) => { release = r }).then(() => j({ results: [{ id: "x1" }, { id: "x2" }], cursor: null }));
    return j({ nodes: ["x1", "x2"].map((id) => ({ id, body: JSON.stringify(accts[id]) })) }) };
  brain = host.makeBrain(slow, () => {}); const last = brain.joinedOf(spec, recs, (o) => early.push(JSON.parse(JSON.stringify(o))));
  await new Promise((r) => setTimeout(r, 20));
  ok("by a field: what the links give comes first", early.length === 1 && early[0][A].n === 3, early);
  release(); j = await last;
  ok("then all of them, those no link names too, none counted twice", j && j[A].n === 7 && early.length === 1, j);
  early = []; const late = (u) => u.startsWith("/v1/find?") ? Promise.reject(new Error("down")) : new Promise((r) => setTimeout(r, 30)).then(() => slow(u));
  brain = host.makeBrain(late, () => {}); j = await brain.joinedOf(spec, recs, (o) => early.push(o)); await new Promise((r) => setTimeout(r, 60));
  ok("the search fails before the links answer: nothing is told early after it", j === null && early.length === 0, [j, early]);
  // sorted by a joined column: the accounts in order, each its company once, then the companies with none
  const AC = { a1: "x.test", a2: "y.test", a3: "x.test", a4: "example.com" }, CO = { [A]: "x.test", [B]: "y.test", "33333333-3333-4333-8333-333333333333": "z.test" }, urls = [];
  const TY = { kind: "Type", name: "Company", list_orders: ["name"], list_columns: ["name"], list_view: { joined: spec } };
  let refuse = false;
  const g = (u) => { urls.push(decodeURIComponent(u)); const j = (b) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) }), q = new URL("http://h" + u).searchParams;
    if (u.startsWith("/v1/find?kind=Account")) return refuse ? Promise.reject(new Error("400")) : j(q.get("cursor") ? { results: [{ id: "a4" }], cursor: null } : { results: ["a2", "a1", "a3"].map((id) => ({ id })), cursor: "k" });
    if (u.startsWith("/v1/find?kind=Company")) { const w = q.get("where") && JSON.parse(q.get("where")).all[0].value;
      return j({ results: Object.keys(CO).filter((id) => !w || w.includes(CO[id])).map((id) => ({ id })), cursor: null }) }
    if (u.startsWith("/v1/nodes?")) return j({ nodes: q.get("ids").split(",").map((id) => ({ id, vouched: true, body: JSON.stringify(AC[id] ? { kind: "Account", domain: AC[id] } : { kind: "Company", domain: CO[id] }) })) });
    return Promise.reject(new Error(u)) };
  const js = { spec, field: "last_use", desc: true };
  brain = host.makeBrain(g, () => {}); let p1 = await brain.joinedPage("Company", js, null);
  ok("sorted by a joined column: the companies in their accounts' order, each once", p1.results.map((x) => x.id).join() === [B, A].join(), p1);
  ok("it asks the accounts in that order", urls[0].includes("order=record.last_use&desc=1"), urls[0]);
  let p2 = await brain.joinedPage("Company", js, p1.cursor);
  ok("then the companies with no account, none twice", p2.results.length === 1 && CO[p2.results[0].id] === "z.test" && p2.cursor === null, p2);
  const saved = { id: A, name: "x", columns: [], order: "-used", where: { all: [{ path: "record.stage", op: "eq", value: "User" }] } };
  brain = host.makeBrain(g, () => {}); urls.length = 0; p1 = await brain.joinedPage("Company", js, null, saved); p2 = await brain.joinedPage("Company", js, p1.cursor, saved);
  ok("a saved list: only rows with a value, that meet its conditions, and none after them", urls[0].includes('"op":"exists"') && urls.some((u) => u.includes("kind=Company") && u.includes("record.stage")) && p2.results.length === 0 && p2.cursor === null, [urls, p2]);
  let threw = false; brain = host.makeBrain(() => Promise.resolve({ ok: false, status: 400, json: () => Promise.resolve({}) }), () => {});
  await brain.joinedPage("Company", js, null, saved).catch(() => { threw = true });
  ok("a saved list that cannot be read says so, not an empty list", threw);
  // the brain looks through so many records a call: a page that holds none, and still has a next
  let turn = 0; const deep = (u) => { const j = (b) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) });
    if (u.startsWith("/v1/find?kind=Account")) return j(turn++ < 2 ? { results: [], cursor: "n" } : { results: [{ id: "x1" }], cursor: null });
    if (u.startsWith("/v1/nodes?")) return j({ nodes: [{ id: "x1", body: JSON.stringify(accts.x1) }] });
    return Promise.reject(new Error(u)) };
  brain = host.makeBrain(deep, () => {}); j = await brain.joinedOf(spec, recs);
  ok("an empty page with a next is read on", j && j[A] && j[A].n === 3, j);
  const L1 = { kind: "SavedList", name: "Mine", row_type: "Company", columns: ["name", "used"], order_by: "-used", where: {} };
  const ls = (u) => { const j = (b) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) });
    return u.startsWith("/v1/find?kind=SavedList") ? j({ results: [{ id: A }, { id: B }], cursor: null }) : j({ nodes: [{ id: A, body: JSON.stringify(L1) }, { id: B, body: JSON.stringify(Object.assign({}, L1, { row_type: "Person" })) }] }) };
  brain = host.makeBrain(ls, () => {}); j = await brain.savedLists("Company");
  ok("the saved lists of this kind alone", j.length === 1 && j[0].id === A && j[0].order === "-used" && j[0].where === null, j);
  const ru = host.route && host.route("?t=Company&l=" + A);
  if (ru) ok("a saved list has its own link", ru.list === A && host.href(ru).includes("&l=" + A), ru);
  const R = host.route, X = "0a1b2c3d-0000-4000-8000-00000000abcd";
  same("a panel link of another shape opens the record its id names", [R("?n=" + X).guess, R("", "/panel/o/" + X).guess, R("?o=" + X).record], [X, X, X]);
  same("the guest's Join page is a route of its own (never lost, never a list)", [R("?p=join&s=" + X + "&c=0123456789abcdef0123456789abcdef").join.s, !!R("?p=join").lost], [X, false]);
  same("a link no route reads says so, and never lands on a list", [R("?o=nope").lost, R("?n=1").lost, R("?t=lower").lost, R("?p=nowhere").lost], [true, true, true, true]);
  same("the panel's own addresses, and keys no route owns, still open home", [R(""), R("", "/"), R("", "/panel"), R("", "/app/"), R("?utm_source=x"), R("?gclid=x", "/panel"), R("?fbclid=x&utm_source=y")].map((r) => JSON.stringify(r)), ["{}", "{}", "{}", "{}", "{}", "{}", "{}"]);
  same("a path below the panel's with no id opens nothing", [R("", "/panel/o/nope").lost, R("?s=name").lost], [true, true]);
  // newest first by a since column (Joined: a row's earliest account): a row stands at that account, never at a newer one of its own
  const SU = { s1: ["x.test", "2026-12-12T10:00:00Z"], s2: ["y.test", "2026-12-10T06:00:00Z"], s3: ["z.test", "2026-12-09T14:00:00Z"], s4: ["x.test", "2026-05-01T10:00:00Z"], s5: ["example.com", "2026-12-11T09:00:00Z"] };
  const CZ = { [A]: "x.test", [B]: "y.test", "33333333-3333-4333-8333-333333333333": "z.test" }, su = [];
  const sv = (u) => { su.push(decodeURIComponent(u)); const j = (b) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) }), q = new URL("http://h" + u).searchParams;
    const w = q.get("where") && JSON.parse(q.get("where")).all.filter((x) => x.op === "in" || x.op === "eq")[0], wv = w ? [].concat(w.value) : null;
    if (u.startsWith("/v1/find?kind=Account")) { let ks = Object.keys(SU).filter((id) => !wv || wv.includes(SU[id][0])).sort((a, b) => SU[a][1] < SU[b][1] ? -1 : 1); if (q.get("desc") === "1") ks.reverse();
      if (q.get("lim") === "1") ks = ks.slice(0, 1); return j({ results: ks.map((id) => ({ id })), cursor: null }) }
    if (u.startsWith("/v1/find?kind=Company")) return j({ results: Object.keys(CZ).filter((id) => !w || w.value.includes(CZ[id])).map((id) => ({ id })), cursor: null });
    if (u.startsWith("/v1/nodes?")) return j({ nodes: q.get("ids").split(",").map((id) => ({ id, body: JSON.stringify(SU[id] ? { kind: "Account", domain: SU[id][0], signed_up: SU[id][1] } : { kind: "Company", domain: CZ[id] }) })) });
    return Promise.reject(new Error(u)) };
  const sinceSpec = Object.assign({}, spec, { columns: spec.columns.concat([{ key: "joined", field: "signed_up", as: "since" }]) });
  const one = async (j0, sv0) => { const b = host.makeBrain(sv, () => {}), got = []; let cur = null;
    do { const p = await b.joinedPage("Company", j0, cur, sv0); got.push(...p.results.map((x) => CZ[x.id])); cur = p.cursor } while (cur && got.length < 9); return got };
  let order = await one({ spec: sinceSpec, field: "signed_up", desc: true }, null);
  ok("newest first by Joined: a company joined 1 May stands after one joined 9 Dec, though a second account of it joined 12 Dec", order.join() === "y.test,z.test,x.test", order);
  order = await one({ spec: sinceSpec, field: "signed_up", desc: true }, { id: A, name: "New", columns: [], order: "-joined", where: null });
  ok("the same in a saved list", order.join() === "y.test,z.test,x.test", order);
  order = await one({ spec: sinceSpec, field: "signed_up", desc: false }, null);
  ok("oldest first by Joined is as it was: each at its earliest account", order.join() === "x.test,z.test,y.test", order);
  // each value's earliest is read alone (lim=1, ordered), never from one capped read of every account of every value
  const accReads = su.filter((u) => /kind=Account/.test(u) && /"op":"in"/.test(u) && !/desc=/.test(u));
  ok("the accounts read for placing: only the values a row stands for (example.com, no company, never crowds the read)", accReads.length > 0 && accReads.every((u) => !u.includes("example.com")) && accReads.some((u) => u.includes("x.test")), accReads.slice(0, 2));
  // two visits of one list: an older visit's later page (still reading when the list was opened again) never hides the new visit's rows
  { const sv2 = (u) => { const q = new URL("http://h" + u).searchParams;
      if (u.startsWith("/v1/find?kind=Account") && !q.get("where")) { let ks = Object.keys(SU).sort((a, b) => SU[a][1] < SU[b][1] ? -1 : 1); if (q.get("desc") === "1") ks.reverse();
        const at = parseInt(q.get("cursor") || "0", 10), pg = ks.slice(at, at + 2); return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ results: pg.map((id) => ({ id })), cursor: at + 2 < ks.length ? String(at + 2) : null }) }) }
      return sv(u) };
    const b2 = host.makeBrain(sv2, () => {}), J = { spec: sinceSpec, field: "signed_up", desc: true };
    const a1 = await b2.joinedPage("Company", J, null);   // visit A, page 1
    const b1 = await b2.joinedPage("Company", J, null);   // visit B opens the same list
    if (a1.cursor) await b2.joinedPage("Company", J, a1.cursor);   // A's next page lands after B began
    const got = b1.results.map((x) => CZ[x.id]); let cur = b1.cursor;
    while (cur) { const p = await b2.joinedPage("Company", J, cur); got.push(...p.results.map((x) => CZ[x.id])); cur = p.cursor }
    ok("an older visit's page never hides a row from the newer visit of the same list", got.join() === "y.test,z.test,x.test", got);
    ok("each page's cursor names its visit", !!a1.cursor && JSON.parse(a1.cursor).v && JSON.parse(a1.cursor).v !== (b1.cursor ? JSON.parse(b1.cursor).v : JSON.parse(a1.cursor).v + "x"), [a1.cursor, b1.cursor]); }
  // a when column with time: true says its day and time; without, its day alone
  shellWhen.full = (v) => String(v).slice(0, 10) + " " + String(v).slice(11, 16);
  found = ["x1", "x2"]; brain = host.makeBrain(f, () => {});
  j = await brain.joinedOf(Object.assign({}, spec, { columns: spec.columns.map((c) => c.key === "used" ? Object.assign({}, c, { time: true }) : c) }), recs);
  ok("a when column with time: true says the time too", j && j[A].used === "2026-12-10 00:00", j);
  brain = host.makeBrain(f, () => {}); j = await brain.joinedOf(spec, recs);
  ok("a when column without it says its day alone", j && j[A].used === "2026-12-10", j);
  refuse = true; brain = host.makeBrain(g, () => {}); p1 = await brain.joinedPage("Company", js, null);
  ok("where the accounts cannot be read in order, every company still lists", p1.results.length === 3, p1);
  console.log(fails ? "joined FAILED " + fails : "joined all passed"); process.exit(fails ? 1 : 0);
})();
