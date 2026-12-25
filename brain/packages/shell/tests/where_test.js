// node brain/packages/shell/tests/where_test.js · host.js project() applies a View's each(..., where=...) as installer/doubles/page_reader.py
// does (where=at.body.kind == "Order"): an item is kept only when its where reads exactly true. An unknown
// operator or a malformed where keeps no row, never every row. Every case is also read by viewread itself, and the two must agree.
const host = require("../ui/host.js");
const path = require("path");
const { execFileSync } = require("child_process");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };

const ACC = "33333333-3333-4333-8333-333333333333", D1 = "11111111-1111-4111-8111-111111111111", D2 = "22222222-2222-4222-8222-222222222222",
      M1 = "44444444-4444-4444-8444-444444444444", N1 = "55555555-5555-4555-8555-555555555555", OWNER = "66666666-6666-4666-8666-666666666666";
const BODY = { kind: "Company", name: "Larkfield", owner: OWNER, meta: { tier: "green" } };
const LINKS = [
  { kind: 103, dir: "in", node: { id: D1, body: JSON.stringify({ kind: "Order", name: "Renewal", stage: "sent", meta: { tier: "green" } }) } },
  { kind: 103, dir: "in", node: { id: D2, body: JSON.stringify({ kind: "Order", name: "Second", stage: "open" }) } },
  { kind: 103, dir: "in", node: { id: M1, body: JSON.stringify({ kind: "Meeting", name: "Sync" }) } },
  { kind: 103, dir: "in", node: { id: N1, body: JSON.stringify({ kind: "Note", name: "Scribble", stage: null }) } }];
const FACTS = [{ id: "f1", at: "2026-12-01T10:00:00Z", by: OWNER, body: { kind: "said", text: "by the owner" } },
               { id: "f2", at: "2026-12-02T10:00:00Z", by: D1, body: { kind: "said", text: "by someone else" } }];
const fetchFn = (u) => { const j = (b) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) });
  if (u.startsWith("/v1/node/" + ACC)) return j({ id: ACC, at: "2026-11-01T00:00:00Z", body: BODY, facts: FACTS, links: LINKS });
  return Promise.reject(new Error(u)) };

const ends = { $ends: "/p", code: 103, dir: "in" };
const pick = { key: { $str: "@/id" }, name: { $str: "@/body/name" } };
// name -> [where (absent: no where), the keys kept]
const CASES = {
  no_where:        [undefined, [D1, D2, M1, N1]],
  equal:           [{ $eq: ["@/body/kind", "Order"] }, [D1, D2]],
  equal_flipped:   [{ $eq: ["sent", "@/body/stage"] }, [D1]],
  not_equal_value: [{ $eq: ["@/body/kind", "Lead"] }, []],
  missing_field:   [{ $eq: ["@/body/stage", "open"] }, [D2]],   // M1 has no stage, N1's is null: neither kept
  missing_both:    [{ $eq: ["@/body/nope", "@/body/nada"] }, []],   // missing is never equal, not even to missing
  nested_path:     [{ $eq: ["@/body/meta/tier", "green"] }, [D1]],
  record_path:     [{ $eq: ["@/body/meta/tier", "/p/0/body/meta/tier"] }, [D1]],   // the record's own field (it.meta.tier)
  unknown_op:      [{ $gt: ["@/body/kind", "Order"] }, []],   // $ne is known (view_sort_ne_hop_test.js)
  unknown_op_mix:  [{ $eq: ["@/body/kind", "Order"], $or: [] }, [D1, D2]],   // viewread reads $eq first: the stray key is ignored there too
  malformed_null:  [null, []],
  malformed_text:  ["Order", []],
  malformed_true:  [{ $eq: [true, 1] }, [D1, D2, M1, N1]],   // Python's True == 1: viewread keeps all, so does the app
  malformed_arity: [{ $eq: ["@/body/kind"] }, null],   // viewread itself fails; the app keeps nothing
  malformed_list:  [[{ $eq: ["@/body/kind", "Order"] }], []],
  any_test:        [{ $any: "@/body/tags", test: { $eq: ["@", "x"] }, default: false }, []],
};
// facts: where=at.by == it.owner (pkg/view.py's own example)
const FACT_CASES = {
  facts_by_owner: [{ $eq: ["@/by", "/p/0/body/owner"] }, ["f1"]],
  facts_unknown:  [{ $in: ["@/by", ["/p/0/body/owner"]] }, []],
};

function recipeOf(cases, fact) {
  const shape = {};
  Object.keys(cases).forEach((k) => {
    const s = fact ? { $each: { $facts: "/p", kinds: ["said"] }, pick: { key: { $str: "@/id" } } } : { $each: ends, pick };
    if (cases[k][0] !== undefined) s.where = cases[k][0];
    shape[k] = s;
  });
  return { reads: [{ as: "p", read: { ids: "/param/key", facts: ["said"], ends_any: true } }], shape };
}

// viewread's own answer for the same shape over the same read (the record as host.js hands it)
function viewread(shape) {
  const node = { id: ACC, body: BODY, at: "2026-11-01T00:00:00Z", facts: FACTS,
                 ends: LINKS.map((l) => ({ kind: l.kind, dir: l.dir, id: l.node.id, body: JSON.parse(l.node.body) })) };
  const out = {};
  Object.keys(shape).forEach((k) => {
    try {
      out[k] = JSON.parse(execFileSync("python3", ["-c", "import sys, json; from pkg.viewread import read; a = json.load(sys.stdin); print(json.dumps(read(a['s'], a['n'], 1797000000)))"],
        { cwd: path.resolve(__dirname, "../../../installer"), input: JSON.stringify({ s: { [k]: shape[k] }, n: node }), stdio: ["pipe", "pipe", "ignore"] }))[k];
    } catch (e) { out[k] = null }   // viewread raised: it reads nothing
  });
  return out;
}

const brain = host.makeBrain(fetchFn, () => {});
const all = Object.assign({}, CASES, FACT_CASES);
brain.projections.items = recipeOf(CASES, false);
brain.projections.said = recipeOf(FACT_CASES, true);
Promise.all([brain.ask("projection", { name: "items", params: { key: ACC } }), brain.ask("projection", { name: "said", params: { key: ACC } })]).then(([a, b]) => {
  const row = Object.assign({}, a && a[0], b && b[0]);
  const ref = Object.assign(viewread(brain.projections.items.shape), viewread(brain.projections.said.shape));
  Object.keys(all).forEach((k) => {
    const got = (row[k] || []).map((r) => r.key), want = all[k][1] || [];
    ok(k + ": keeps " + (want.length ? want.length + " row(s)" : "nothing"), JSON.stringify(got) === JSON.stringify(want), { got, want });
    const vr = ref[k] === null ? [] : (ref[k] || []).map((r) => r.key);
    ok(k + ": as viewread reads it", JSON.stringify(got) === JSON.stringify(vr) && (all[k][1] !== null || ref[k] === null), { got, viewread: ref[k] });
  });
  // the where is a View's whole truth: a where that does not read exactly true keeps nothing
  ok("viewWhere: no where keeps the item", host.viewWhere({}, { body: {} }, {}) === true);
  ok("viewWhere: a where that throws keeps nothing", host.viewWhere({ where: { $eq: { length: 2 } } }, { body: {} }, {}) === false);
  ok("viewWhere: a truthy non-true value keeps nothing", host.viewWhere({ where: "yes" }, {}, {}) === false && host.viewWhere({ where: 1 }, {}, {}) === false);
}).then(() => { console.log(fails ? "where FAILED " + fails : "where all passed"); process.exit(fails ? 1 : 0) }, (e) => { console.log("FAIL", e); process.exit(1) });
