// node brain/packages/shell/tests/contributions_test.js · extension points: a package's Contribution records (its Columns and PagePart)
// merged into the Type the Shell reads: joined columns after the Type's own (lower layer first, then package, then key), at most 6,
// each key once; one join alone stays a plain joined; several joins are each read and their rows merged, and a list sorted by a
// contributed column pages by its own join; sections after the page's own, each title once, view.<field> reading the part's own
// read (a projection of its own, never the page's pv); only the operator's vouched, stamped records count, and only while their
// package's Installed record is live and names their release; with none, the Type is the one read (no copy).
global.shellWhen = { day: function (v) { return String(v).slice(0, 10) } }; const host = require("../ui/host.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const C = (o) => Object.assign({ kind: "Contribution", package: "Extra", layer: 3, release: "Extra@1.0.0", _key: "contribution:extra/x" }, o);
const own = { kind: "Loan", by: "isbn", match: "isbn", columns: [{ key: "loan_until", label: "Lent until", field: "until", as: "when" }] };
const type = { kind: "Type", name: "Book", fields: { isbn: {} }, list_view: { joined: own },
  projections: { book_view: { shape: {} } },
  composition: { v: "composition.v1", reads: { it: { call: "read" }, pv: { call: "projection", args: { name: "book_view" } } },
                 page: { c: "frame", kids: [{ c: "section", p: { title: "About" } }, { c: "section", p: { title: "Notes" }, kids: [{ c: "thread", p: { items: { read: "pv", of: "/0/notes" } } }] }] } } };
const reviews = C({ slot: "columns", on: "type:Book", _key: "contribution:extra/book-reviews", part: { joined: { kind: "Review", by: "isbn", match: "isbn", columns: [
  { key: "review_stars", label: "Stars", field: "stars", as: "number" }, { key: "loan_until", label: "Clash", field: "x" }] } } });
const section = C({ slot: "section", on: "type:Book", _key: "contribution:extra/book-review-section",
  part: { read: { reads: [], shape: { reviews: {} } }, sections: [{ c: "section", p: { title: "Reviews" }, kids: [{ c: "thread", p: { items: { read: "pv", of: "/0/reviews" } } }] },
                                                                  { c: "section", p: { title: "Notes" } }] } });

(async () => {
  ok("no contribution on the Type: the very body it was read as", host.withContributions(type, [C({ slot: "columns", on: "type:Loan", part: reviews.part })]) === type);
  const m = host.withContributions(type, [section, reviews]);
  const j = m.list_view.joined;
  ok("the Type's own join leads, a contributed one follows", Array.isArray(j.joins) && j.joins.length === 2 && j.joins[0].kind === "Loan" && j.joins[1].kind === "Review", j);
  ok("its columns: the own, then the contributed, a key already there left out", j.columns.map((c) => c.key).join() === "loan_until,review_stars", j.columns);
  ok("the top of the merged join is the own one's (the lists draw it as before)", j.kind === "Loan" && j.by === "isbn", j);
  ok("the body read stays as it was", type.list_view.joined === own && own.columns.length === 1 && type.composition.page.kids.length === 2);
  const alone = host.withContributions(Object.assign({}, type, { list_view: {} }), [reviews]).list_view.joined;
  ok("one join alone is a plain joined, no joins list", !alone.joins && alone.kind === "Review" && alone.columns.length === 2, alone);
  const many = [1, 2, 3, 4, 5, 6, 7].map((i) => ({ key: "k" + i, label: "K" + i, field: "f" }));
  const capped = host.withContributions(type, [C({ slot: "columns", on: "type:Book", part: { joined: { kind: "Review", by: "isbn", match: "isbn", columns: many } } })]).list_view.joined;
  ok("at most 6 joined columns on the merged list", capped.columns.length === 6 && capped.columns[0].key === "loan_until" && capped.columns[5].key === "k5", capped.columns.map((c) => c.key));
  const a = C({ slot: "columns", on: "type:Book", package: "Zed", layer: 3, part: { joined: { kind: "R", by: "isbn", match: "isbn", columns: [{ key: "same", label: "Zed", field: "f" }] } } });
  const b = C({ slot: "columns", on: "type:Book", package: "Alpha", layer: 4, part: { joined: { kind: "R", by: "isbn", match: "isbn", columns: [{ key: "same", label: "Alpha", field: "f" }] } } });
  const c = C({ slot: "columns", on: "type:Book", package: "Beta", layer: 3, part: { joined: { kind: "R", by: "isbn", match: "isbn", columns: [{ key: "same", label: "Beta", field: "f" }] } } });
  const won = host.withContributions(Object.assign({}, type, { list_view: {} }), [a, b, c]).list_view.joined;
  ok("one key twice: the lower layer, then the package A to Z, keeps it; the order read never decides", won.columns.length === 1 && won.columns[0].label === "Beta", won);
  const kids = m.composition.page.kids;
  ok("the page's own sections first, then the contributed, a title already there left out", kids.map((k) => k.p.title).join() === "About,Notes,Reviews", kids.map((k) => k.p && k.p.title));
  ok("a contributed section's view.<field> reads its part's own read", kids[2].kids[0].p.items.read === "part0" && kids[2].kids[0].p.items.of === "/0/reviews", kids[2]);
  ok("the page's own reads stay, the part's is a projection of its own", m.composition.reads.pv.args.name === "book_view" && m.composition.reads.part0.call === "projection"
     && m.composition.reads.part0.args.name === "contribution:extra/book-review-section" && m.composition.reads.part0.args.params.key.subject === true, m.composition.reads);
  ok("its recipe is among the Type's projections, the Type's own kept", m.projections["contribution:extra/book-review-section"] === section.part.read && "book_view" in m.projections, Object.keys(m.projections));
  ok("a contribution on another Type adds nothing here", host.withContributions(type, [C({ slot: "section", on: "type:Loan", part: section.part })]) === type);

  // another package's words have no length cap: plain text, control characters as spaces, 80 characters at most
  { const long = "Stars " + "x".repeat(200), mark = "<img src=x onerror=alert(1)>\u0000Rev\u2028iews";
    const lc = host.withContributions(type, [C({ slot: "columns", on: "type:Book", package: "Extra", part: { joined: { kind: "Review", by: "isbn", match: "isbn", columns: [{ key: "stars_long", label: long, field: "stars", as: "number" }] } } }),
                                              C({ slot: "section", on: "type:Book", package: "Extra", part: { sections: [{ c: "section", p: { title: mark } }, { c: "section", p: { title: "   " } }] } })]);
    const col = (lc.list_view.joined.joins ? [].concat.apply([], lc.list_view.joined.joins.map((j) => j.columns)) : lc.list_view.joined.columns).filter((c) => c.key === "stars_long")[0];
    ok("a contributed column's label: at most 80 characters, cut with an ellipsis", col && col.label.length === 80 && col.label.endsWith("\u2026"), col);
    const t = lc.composition.page.kids.map((k) => k.p && k.p.title);
    ok("a contributed section's title: plain text, control characters as spaces (markup stays words, drawn by textContent); an empty one left out",
       t.includes("<img src=x onerror=alert(1)> Rev iews") && !t.includes("   ") && t.filter((x) => x === undefined || x === "").length === 0, t);
    ok("contribText: a string only", host.contribText(5) === null && host.contribText("") === null && host.contribText(" a\tb ") === "a b"); }

  // which records count
  const node = (b, o) => Object.assign({ id: "n", by: "op", vouched: true, key: b._key, body: JSON.stringify(Object.assign({}, b, { _key: undefined })) }, o);
  const recs = host.contribRecords([node(reviews), node(reviews, { vouched: false }), node(reviews, { by: "someone" }), node(reviews, { ended: "2026-12-14" }),
    node(C({ slot: "fields", on: "type:Book", part: {} })), node(Object.assign({}, reviews, { layer: undefined })), node({ kind: "ViewWords", on: "type:Book" })], "op");
  ok("only the operator's vouched, live, stamped Contribution of a slot the Shell reads", recs.length === 1 && recs[0]._key === "contribution:extra/book-reviews", recs);
  ok("only while its package's Installed record names its release", host.contribLive(recs, { Extra: "Extra@1.0.0" }).length === 1
     && host.contribLive(recs, { Extra: "Extra@1.0.1" }).length === 0 && host.contribLive(recs, {}).length === 0);

  // several joins: each read, rows merged; sorted by a contributed column: its own join
  const R1 = "11111111-1111-4111-8111-111111111111";
  const bodies = { l1: { kind: "Loan", isbn: "9", until: "2026-12-20T00:00:00Z" }, r1: { kind: "Review", isbn: "9", stars: 4 }, r2: { kind: "Review", isbn: "9", stars: 1 } };
  const f = (u) => { const r = (b) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) });
    if (u.includes("&ends=1")) return r({ nodes: [] });
    if (u.startsWith("/v1/find?kind=Loan")) return r({ results: [{ id: "l1" }], cursor: null });
    if (u.startsWith("/v1/find?kind=Review")) return r({ results: [{ id: "r1" }, { id: "r2" }], cursor: null });
    if (u.startsWith("/v1/nodes?ids=")) { const ids = new URL("http://h" + u).searchParams.get("ids").split(","); return r({ nodes: ids.map((id) => ({ id, body: JSON.stringify(bodies[id]) })) }) }
    return Promise.reject(new Error(u)) };
  const brain = host.makeBrain(f, () => {});
  const rows = await brain.joinedOf(j, [{ id: R1, body: JSON.stringify({ kind: "Book", isbn: "9" }) }]);
  ok("several joins: each read, the row's columns merged", rows && rows[R1] && rows[R1].review_stars === 5 && String(rows[R1].loan_until).slice(0, 10) === "2026-12-20", rows);
  const js = host.joinedSort(m, "-review_stars");
  ok("sorted by a contributed column: its own join pages it", js && js.spec.kind === "Review" && js.field === "stars" && js.desc === true, js);
  const jo = host.joinedSort(m, "loan_until");
  ok("sorted by the own column: the own join", jo && jo.spec.kind === "Loan", jo);

  // the Type as read through byKey carries them; with none, as it was
  const T = "22222222-2222-4222-8222-222222222222", P = "33333333-3333-4333-8333-333333333333", I = "44444444-4444-4444-8444-444444444444", X = "55555555-5555-4555-8555-555555555555";
  let installed = { kind: "Installed", package: "Extra", release: "Extra@1.0.0" }, contrib = true;
  const g = (u) => { const r = (b) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) });
    if (u === "/v1/health") return r({ operator: "op" });
    if (u.startsWith("/v1/nodes?key=type%3ABook")) return r({ nodes: [{ id: T, by: "op", vouched: true, body: JSON.stringify(type) }] });
    if (u.startsWith("/v1/nodes?key=collection%3Apackages")) return r({ nodes: [{ id: P, by: "op", vouched: true, body: JSON.stringify({ kind: "Collection" }) }] });
    if (u.startsWith("/v1/walk?node=" + P)) return r({ results: [{ id: I, depth: 1 }] });
    if (u.startsWith("/v1/node/" + I)) return r({ id: I, by: "op", vouched: true, body: JSON.stringify(installed) });
    if (u.startsWith("/v1/find?kind=Contribution")) return r({ results: contrib ? [{ id: X }] : [] });
    if (u.startsWith("/v1/nodes?ids=" + X)) return r({ nodes: [node(reviews, { id: X })] });
    return Promise.reject(new Error(u)) };
  const read = async () => { const bb = host.makeBrain(g, () => {}); const t = await bb.byKey("type:Book"); return JSON.parse(t.body) };
  let tb = await read();
  ok("a Type read by key carries the live contributions on it", tb.list_view.joined.columns.map((c) => c.key).join() === "loan_until,review_stars", tb.list_view);
  installed = { kind: "Installed", package: "Extra", release: "Extra@1.0.1" }; tb = await read();
  ok("an upgrade that dropped it: drawn no more, even before its record is ended", tb.list_view.joined === undefined || !tb.list_view.joined.joins && tb.list_view.joined.kind === "Loan", tb.list_view);
  contrib = false; tb = await read();
  ok("with no contribution, the Type as written", JSON.stringify(tb) === JSON.stringify(type));
  process.exit(fails ? 1 : 0);
})();
