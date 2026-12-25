// node brain/packages/shell/tests/view_sort_ne_hop_test.js · host.js project() answers a View's each(...) arranged as
// installer/doubles/page_reader.py does (pkg/tests/view_sort_ne_hop_test.py): order_by/desc/lim (sort, newest first, the first n), where != ($ne)
// and and ($all), and a second hop (each(links(at, ...), ...): the records linked to each linked record, read in one GET /v1/nodes
// with their ends). Each case is also read by viewread over the same record, and the two must agree. Neutral fixtures: a Box
// with Parts, each Part held by Boxes.
const host = require("../ui/host.js");
const path = require("path");
const { execFileSync } = require("child_process");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };

const BOX = "33333333-3333-4333-8333-333333333333", B2 = "66666666-6666-4666-8666-666666666666", B3 = "77777777-7777-4777-8777-777777777777";
const P = (n) => n + n + n + n + n + n + n + n + "-" + n + n + n + n + "-4" + n + n + n + "-8" + n + n + n + "-" + n.repeat(12);
const P1 = P("1"), P2 = P("2"), P3 = P("4"), P4 = P("5"), P5 = P("9");
const PARTS = [[P1, { kind: "Part", key: "lead", part: "section", order: 3 }], [P2, { kind: "Part", key: "work", part: "section", order: 10 }],
               [P3, { kind: "Part", key: "team", part: "section", order: 2 }], [P4, { kind: "Part", key: "aside", part: "other" }],
               [P5, { kind: "Part", part: "section" }]];
const FACTS = [{ id: "n1", at: "2026-12-10T09:00:00Z", body: { kind: "note", text: "old" } },
               { id: "n2", at: "2026-12-12T09:00:00+02:00", body: { kind: "note", text: "newest" } },
               { id: "n3", at: "2026-12-11T09:00:00Z", body: { kind: "note", text: "middle" } }];
// many unrelated ends ahead of the Parts: the hop still reads the Parts first
const NOISE = Array.from({ length: 25 }, (_, i) => ({ kind: 103, dir: "in", node: { id: "aaaaaaaa-aaaa-4aaa-8aaa-" + String(i).padStart(12, "0"), body: JSON.stringify({ kind: "Note" }) } }));
const HELD = [{ kind: 120, dir: "in", node: { id: BOX, body: { kind: "Box", name: "Mine" } } },
              { kind: 120, dir: "in", node: { id: B2, body: { kind: "Box", name: "Other" } } },
              { kind: 120, dir: "in", node: { id: B3, body: { kind: "Box", name: "Third" } } }];
const asked = [];
const fetchFn = (u) => { asked.push(u); const j = (b) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) });
  if (u.startsWith("/v1/node/" + BOX)) return j({ id: BOX, at: "2026-12-01T00:00:00Z", body: { kind: "Box", name: "Mine" }, facts: FACTS,
    links: NOISE.concat(PARTS.map(([id, b]) => ({ kind: 120, dir: "out", node: { id, body: JSON.stringify(b) } }))) });
  if (u.startsWith("/v1/nodes?ids=")) return j({ nodes: [{ id: P1, links: HELD }] });
  return Promise.reject(new Error(u)) };

const parts = { $ends: "/p", link: "holds", code: 120, dir: "out", kind: "Part" }, key = { key: { $str: "@/id" } };
const boxes = { $ends: "@", link: "holds", code: 120, dir: "in", kind: "Box" };
const SHAPE = {
  up:       { $each: parts, order: "@/body/order", pick: key },
  down:     { $each: parts, order: "@/body/order", desc: true, pick: key },
  two:      { $each: parts, order: "@/body/order", desc: true, lim: 2, pick: key },
  first:    { $each: parts, lim: 1, pick: key },
  text:     { $each: parts, order: "@/body/key", pick: key },
  newest:   { $each: { $facts: "/p", kinds: ["note"] }, order: "@/at", desc: true, lim: 1, pick: { text: { $str: "@/body/text" } } },
  oldest:   { $each: { $facts: "/p", kinds: ["note"] }, order: "@/at", pick: { text: { $str: "@/body/text" } } },
  ne:       { $each: parts, where: { $ne: ["@/body/key", "lead"] }, pick: key },
  sections: { $each: parts, where: { $all: [{ $eq: ["@/body/part", "section"] }, { $ne: ["@/body/key", "lead"] }] }, order: "@/body/order", pick: key },
  also:     { $each: parts, where: { $eq: ["@/body/key", "lead"] }, pick: { name: { $str: "@/body/key" },
              people: { $each: boxes, where: { $ne: ["@/id", "/p/0/id"] }, order: "@/body/name", desc: true, pick: { key: { $str: "@/id" }, name: { $str: "@/body/name" } } } } },
  bad_order:{ $each: parts, order: "body/order", pick: key },
  bad_desc: { $each: parts, order: "@/id", desc: "yes", pick: key },
  bad_lim:  { $each: parts, lim: 0, pick: key },
  all_none: { $each: parts, where: { $all: [] }, pick: key },
  all_unk:  { $each: parts, where: { $all: [{ $eq: ["@/body/part", "section"] }, { $gt: [1, 0] }] }, pick: key },
};
const WANT = {
  up: [P3, P1, P2, P4, P5], down: [P2, P1, P3, P4, P5], two: [P2, P1], first: [P1], text: [P4, P1, P3, P2, P5],
  newest: ["newest"], oldest: ["old", "middle", "newest"], ne: [P2, P3, P4, P5], sections: [P3, P2, P5],
  bad_order: [], bad_desc: [], bad_lim: [], all_none: [], all_unk: [],
};
const brain = host.makeBrain(fetchFn, () => {});
brain.projections.boxview = { reads: [{ as: "p", read: { ids: "/param/key", ends: ["Part"], facts: ["note"], hops: ["Box"] } }], shape: SHAPE };

function viewread() {   // viewread's answer over the record as host.js hands it (the hop's ends on the Part it read)
  const node = { id: BOX, at: "2026-12-01T00:00:00Z", body: { kind: "Box", name: "Mine" }, facts: FACTS,
    ends: PARTS.map(([id, body]) => ({ kind: 120, dir: "out", id, body, ends: id === P1 ? HELD.map((l) => ({ kind: l.kind, dir: l.dir, id: l.node.id, body: l.node.body })) : [] })) };
  return JSON.parse(execFileSync("python3", ["-c", "import sys, json; from pkg.viewread import read; a = json.load(sys.stdin); print(json.dumps(read(a['s'], a['n'], 1797000000)))"],
    { cwd: path.resolve(__dirname, "../../../installer"), input: JSON.stringify({ s: SHAPE, n: node }) }));
}

brain.ask("projection", { name: "boxview", params: { key: BOX } }).then((v) => {
  const row = (v && v[0]) || {}, ref = viewread();
  Object.keys(WANT).forEach((k) => {
    const pickOf = (rows) => (rows || []).map((r) => r.key !== undefined ? r.key : r.text);
    ok(k + ": " + (WANT[k].length ? WANT[k].length + " row(s) in order" : "keeps nothing"), JSON.stringify(pickOf(row[k])) === JSON.stringify(WANT[k]), { got: row[k], want: WANT[k] });
    ok(k + ": as viewread reads it", JSON.stringify(pickOf(row[k])) === JSON.stringify(pickOf(ref[k])), { got: row[k], viewread: ref[k] });
  });
  const want = [{ name: "lead", people: [{ key: B3, name: "Third" }, { key: B2, name: "Other" }] }];
  ok("two hops: the other Boxes the lead Part is held by, the record itself left out, by name desc", JSON.stringify(row.also) === JSON.stringify(want), row.also);
  ok("two hops: as viewread reads it", JSON.stringify(row.also) === JSON.stringify(ref.also), { got: row.also, viewread: ref.also });
  const hop = asked.filter((u) => u.startsWith("/v1/nodes?ids="));
  ok("two hops: one more read, of the Parts alone (not the 25 other ends ahead of them), with their Box ends", hop.length === 1 && [P1, P2, P3, P4, P5].every((id) => hop[0].includes(id))
     && hop[0].includes("ends_kinds=Box") && !hop[0].includes("aaaaaaaa-"), hop);
  // an unknown op in a where still keeps nothing; $ne is known now
  ok("viewWhere: $ne reads", host.viewWhere({ where: { $ne: ["@/k", "a"] } }, { k: "b" }, {}) === true && host.viewWhere({ where: { $ne: ["@/k", "a"] } }, { k: "a" }, {}) === false);
  ok("viewWhere: $ne of a missing side is unequal", host.viewWhere({ where: { $ne: ["@/nope", "a"] } }, {}, {}) === true);
  ok("viewWhere: $ne of the wrong arity keeps nothing", host.viewWhere({ where: { $ne: ["@/k"] } }, { k: "b" }, {}) === false);
}).then(() => { console.log(fails ? "view_sort_ne_hop FAILED " + fails : "view_sort_ne_hop all passed"); process.exit(fails ? 1 : 0) }, (e) => { console.log("FAIL", e); process.exit(1) });
