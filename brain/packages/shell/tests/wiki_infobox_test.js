// node brain/packages/shell/tests/wiki_infobox_test.js · host.js project(): each(it.<field>, ...) over the record's own field,
// a list or a dict (Article.infobox {label: value}), so an infobox can be fed from the article record itself
const host = require("../ui/host.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const ART = "66666666-6666-4666-8666-666666666666", P1 = "77777777-7777-4777-8777-777777777777";
const fetchFn = (u) => { const j = (b) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) });
  if (u.startsWith("/v1/node/" + ART)) return j({ id: ART, body: JSON.stringify({ kind: "Article", name: "Northgate Data",
    infobox: { Kind: "Company", Founded: 2015, People: { value: "[[Fay Sample|" + P1 + "]]", href: P1 } },
    rows: [{ label: "Website", value: "https://example.org" }, { label: "Seats", value: 12 }], tags: ["garden", "seeds"], name_only: "x" }), facts: [], links: [] });
  return Promise.reject(new Error(u)) };
const recipe = { reads: [{ as: "p", read: { ids: "/param/key", ends: [] } }], shape: {
  infobox: { $each: "/p/0/body/infobox", pick: { label: { $str: "@/label" }, value: { $str: "@/value" }, href: { $str: "@/href" } } },
  rows: { $each: "/p/0/body/rows", pick: { label: { $str: "@/label" }, value: { $str: "@/value" } } },
  tags: { $each: "/p/0/body/tags", pick: { text: { $str: "@" } } },
  none: { $each: "/p/0/body/missing", pick: { label: { $str: "@/label" } } },
  bad: { $each: "/p/0/body/../x", pick: { label: { $str: "@/label" } } } } };
const brain = host.makeBrain(fetchFn, () => {});
brain.projections.article = recipe;
brain.ask("projection", { name: "article", params: { key: ART } }).then((v) => {
  const r = v && v[0] || {};
  ok("a dict field: one row an entry, its key the label", JSON.stringify(r.infobox) === JSON.stringify([
    { label: "Kind", value: "Company" }, { label: "Founded", value: "2015" }, { label: "People", value: "[[Fay Sample|" + P1 + "]]", href: P1 }]), r.infobox);
  ok("a list field of rows: its items as they are", JSON.stringify(r.rows) === JSON.stringify([{ label: "Website", value: "https://example.org" }, { label: "Seats", value: "12" }]), r.rows);
  ok("a list of texts: str(at) is the item itself", JSON.stringify(r.tags) === JSON.stringify([{ text: "garden" }, { text: "seeds" }]), r.tags);
  ok("a field the record lacks: no rows", Array.isArray(r.none) && r.none.length === 0, r.none);
  ok("a path that is no field: nothing", r.bad === undefined, r.bad);
}).then(() => {
  // byIds: records by id read together, one GET /v1/nodes?ids= for the ids of one turn, a missing one null
  const A = "11111111-1111-4111-8111-111111111111", B = "22222222-2222-4222-8222-222222222222", C = "33333333-3333-4333-8333-333333333333", asked = [];
  const f2 = (u) => { asked.push(u); const j = (b) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) });
    if (u.startsWith("/v1/nodes?ids=")) return j({ nodes: [{ id: A, body: JSON.stringify({ kind: "Order", seats: 12 }) }, { id: B, body: { kind: "Company" } }] });
    return Promise.reject(new Error(u)) };
  const b2 = host.makeBrain(f2, () => {});
  return b2.byIds([A, B, C, A]).then((by) => {
    ok("byIds: 3 ids, one read of them together", asked.length === 1 && [A, B, C].every((x) => asked[0].includes(x)), asked);
    ok("byIds: each by its id, a record not answered null", by[A] && by[A].id === A && by[B] && by[C] === null && Object.keys(by).length === 3, by);
  });
}).then(() => { console.log(fails ? "wiki_infobox FAILED " + fails : "wiki_infobox all passed"); process.exit(fails ? 1 : 0) }, (e) => { console.log("FAIL", e); process.exit(1) });
