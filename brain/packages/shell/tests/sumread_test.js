// node brain/packages/shell/tests/sumread_test.js · host.js answers a page's sum read (pkg total(...))
// from GET /v1/sum, with the group whose writes count: named on the page by its key, its id read from the operator's key space.
// The core sums nothing without a group (core_sum: no row, a 404), so a read with none, or a group key that names nothing the
// person may read, asks nothing and answers none: the page says Can't check, never a 0.
const host = require("../ui/host.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const ACC = "11111111-1111-4111-8111-111111111111", GRP = "22222222-2222-4222-8222-222222222222", OP = "33333333-3333-4333-8333-333333333333";
const RDR = "55555555-5555-4555-8555-555555555555";
let asked = [], member = true, reader = false;
const f = (u) => { asked.push(u); const j = (b) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) }), q = new URL("http://h" + u).searchParams;
  if (u.startsWith("/v1/health")) return j({ operator: OP });
  if (u.startsWith("/v1/whoami?space=0")) return j({ caller: "44444444-4444-4444-8444-444444444444", groups: (member ? [{ id: GRP, body: JSON.stringify({ kind: "Group", name: "Keepers" }) }] : []).concat(reader ? [{ id: RDR, body: "{}" }] : []) });
  if (u.startsWith("/v1/nodes?") && (q.get("key") === "points:group" || q.get("keys") === "points:group"))
    return j({ nodes: [{ id: GRP, rev: 1, facts: [], links: [], body: JSON.stringify({ kind: "Group", name: "Keepers" }) }] });
  if (u.startsWith("/v1/nodes?") && (q.get("key") === "points:readers" || q.get("keys") === "points:readers"))
    return j({ nodes: [{ id: RDR, rev: 1, facts: [], links: [], body: JSON.stringify({ kind: "Group", name: "Readers" }) }] });
  if (u.startsWith("/v1/nodes?")) return j({ nodes: [] });
  if (u.startsWith("/v1/sum?")) {   // as the core: no group is a 400 (reads.sum_: group is not a uuid)
    if (!/^[0-9a-f-]{36}$/.test(q.get("group") || "")) return Promise.resolve({ ok: false, status: 400, json: () => Promise.resolve({ error: "group is not a uuid" }) });
    return j({ sum: 1300, counted: 2, skipped: 0 });
  }
  return Promise.reject(new Error(u)) };
const args = (o) => Object.assign({ node: ACC, kind: 109, dir: "in", field: "amount", of: "Point", group: { key: "points:group" } }, o || {});
(async () => {
  let b = host.makeBrain(f, () => {});
  const a = await b.ask("sum", args());
  const s = asked.filter((u) => u.startsWith("/v1/sum?"))[0], sq = s ? new URL("http://h" + s).searchParams : null;
  ok("the answer is the core's sum, whole for one of the group's members, with the group's name", a && a.sum === 1300 && a.skipped === 0 && a.whole === true && a.group_name === "Keepers", a);
  ok("the request carries the group's id, read by its key", !!sq && sq.get("group") === GRP, s);
  ok("...and the record, its link, dir, field and kind", !!sq && sq.get("node") === ACC && sq.get("kind") === "109" && sq.get("dir") === "in" && sq.get("field") === "amount" && sq.get("of") === "Point", s);
  member = false; b = host.makeBrain(f, () => {});
  const nm = await b.ask("sum", args());
  ok("anyone not in the group: the sum is marked not whole (the core left out what they may not see)", nm && nm.whole === false && nm.sum === 1300, nm);
  reader = true; b = host.makeBrain(f, () => {});
  const nr = await b.ask("sum", args());
  ok("a readers group the page does not name counts for nothing", nr && nr.whole === false, nr);
  b = host.makeBrain(f, () => {});
  const rr = await b.ask("sum", args({ readers: { key: "points:readers" } }));
  ok("a member of the readers group the package names: whole", rr && rr.whole === true && rr.sum === 1300, rr);
  b = host.makeBrain(f, () => {});
  const ru = await b.ask("sum", args({ readers: { key: "nobody:here" } }));
  ok("a readers key that reads nothing adds no one", ru && ru.whole === false, ru);
  reader = false; b = host.makeBrain(f, () => {});
  const rn = await b.ask("sum", args({ readers: { key: "points:readers" } }));
  ok("named readers, but the person is in neither group: not whole", rn && rn.whole === false, rn);
  member = true;
  asked = []; b = host.makeBrain(f, () => {});
  let failed400 = false; try { await b.v1("/sum?node=" + ACC + "&kind=109&dir=in&field=amount") } catch (e) { failed400 = true }
  ok("the fixture core refuses a sum with no group, as the core does", failed400 || (await b.v1("/sum?node=" + ACC + "&kind=109&dir=in&field=amount").then((x) => !x || x.error, () => true)));
  asked = []; b = host.makeBrain(f, () => {});
  ok("no group named: no request, no answer", await b.ask("sum", args({ group: undefined })) === null && !asked.some((u) => u.startsWith("/v1/sum")), asked);
  asked = []; b = host.makeBrain(f, () => {});
  ok("a group key that names nothing the person may read: no request, no answer", await b.ask("sum", args({ group: { key: "nobody:group" } })) === null && !asked.some((u) => u.startsWith("/v1/sum")), asked);
  asked = []; b = host.makeBrain(f, () => {});
  ok("a node that is no id: no request", await b.ask("sum", args({ node: "abc" })) === null && !asked.some((u) => u.startsWith("/v1/sum")), asked);
  console.log(fails ? fails + " failed" : "sum read all passed"); process.exit(fails ? 1 : 0);
})();
