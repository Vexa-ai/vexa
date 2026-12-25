// node brain/packages/shell/tests/edit_test.js · an edit begun on an older copy never replaces a newer value in silence: begun
// before the refresh, during it or after it, in a field, a switch, a move, a draft or a whole body, it is written over the value
// the person was looking at or it is put to them; what they choose is what is written.
const host = require("../ui/host.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const REC = "33333333-3333-4333-8333-333333333333", OTHER = "44444444-4444-4444-8444-444444444444", ME = "11111111-1111-4111-8111-111111111111";

// a core with revisions: an edit must name the current one, a fact is appended
function core() {
  const c = { recs: {}, facts: {}, reads: 0, writes: [], before: null };
  c.put = (id, body) => { const r = c.recs[id] = c.recs[id] || { rev: 0, body: {} }; r.rev++; r.body = Object.assign({}, r.body, body) };
  c.fact = (id, body) => { (c.facts[id] = c.facts[id] || []).unshift({ id: ++c.n, body }) }; c.n = 0;
  const say = (b, st) => Promise.resolve({ ok: (st || 200) < 400, status: st || 200, text: async () => JSON.stringify(b), json: async () => b });
  const node = (id, q) => { const r = c.recs[id], k = q && /fact_kinds=([a-z_,]+)/.exec(q); return r && { id, rev: r.rev, body: JSON.stringify(r.body), links: [],
    facts: (c.facts[id] || []).filter((f) => !k || k[1].split(",").includes(f.body.kind)).map((f) => ({ id: f.id, body: JSON.stringify(f.body) })) } };
  c.fetch = (u, o) => {
    if (u === "/v1/whoami?space=0") return say({ caller: ME, groups: [] });
    if (u !== "/v1/batch") { c.reads++; const m = /^\/v1\/node\/([^?]+)/.exec(u); const n = m && node(m[1], u); return n ? say(n) : say({}, 404) }
    if (c.before) { const f = c.before; c.before = null; f() }
    const ops = JSON.parse(o.body).ops;
    for (const op of ops) if (op.op === "edit" && op.rev !== c.recs[op.id].rev) return say({ error: "stale edit: it expects revision " + op.rev, reason: "stale_revision" }, 409);
    c.writes.push(ops);
    return say({ results: ops.map((op) => {
      if (op.op === "fact") { c.fact(op.node, op.body); return { node: op.node, id: c.n } }
      const r = c.recs[op.id]; (op.patch || []).forEach((p) => { const f = p.path[0]; c.put(op.id, { [f]: "set" in p ? p.set : String(r.body[f]).replace(p.old, p.new) }); r.rev-- });
      c.put(op.id, op.set || op.body || {}); return { id: op.id, rev: r.rev };
    }) });
  };
  return c;
}
// what a page does: draws the record, then, pressed, reads it and writes
const page = async (b) => { const d = b.drawing({}); d.seen = []; await d.ask("read", { key: REC }); return d };
const save = async (d, set, also) => { d.fresh(); const r = await d.byId(REC); return d.write([{ op: "edit", id: REC, rev: r.rev, set }].concat(also || [])) };
const setup = async () => { const c = core(); c.put(REC, { kind: "Person", title: "old", note: "n" }); const b = host.makeBrain(c.fetch, () => {}, null, null); return { c, b, d: await page(b), got: () => c.recs[REC].body.title } };
const asks = (d, say) => { d.asked = []; d.newer = (l) => { d.asked.push(l); return say ? Promise.resolve() : Promise.reject(new Error("newer")) } };
const no = async (p) => { try { await p; return false } catch (e) { return e.message } };
const flow = { field: "stage", moves: { win: { from: ["new", "met"], to: "won" } }, stages: {} };

(async function () {
  let t = await setup(); asks(t.d, false); const r0 = t.c.reads;
  await save(t.d, { title: "mine" });
  ok("nothing changed: it is saved, unasked, with no read more than the page's own", t.got() === "mine" && !t.d.asked.length && t.c.reads === r0 + 1, [t.got(), t.c.reads - r0]);
  await save(t.d, { title: "mine again" });
  ok("their own last save is not a newer value", t.got() === "mine again" && !t.d.asked.length);

  // before: the page was drawn, then someone else saved, then this person saves
  t = await setup(); asks(t.d, false); t.c.put(REC, { title: "theirs" });
  ok("edited before the refresh: refused", (await no(save(t.d, { title: "mine" }))) === "newer" && t.got() === "theirs" && !t.c.writes.length, t.c.recs);
  ok("told the value there now, and theirs", t.d.asked.length === 1 && t.d.asked[0][0].now === "theirs" && t.d.asked[0][0].mine === "mine" && t.d.asked[0][0].can === true, t.d.asked);
  ok("and the same again when they try again", (await no(save(t.d, { title: "mine" }))) === "newer" && t.got() === "theirs");
  asks(t.d, true); await save(t.d, { title: "mine" }, [{ op: "fact", node: REC, body: { kind: "edited", field: "title", prev: "old" }, source: "Shell" }]);
  ok("they choose theirs: it is written", t.got() === "mine" && t.d.asked.length === 1);
  ok("and what was there before is the newer value, so Undo brings it back", t.c.facts[REC][0].body.prev === "theirs", t.c.facts);
  t = await setup(); t.c.put(REC, { title: "theirs" });
  ok("a page with no way to ask keeps the newer value", (await no(save(t.d, { title: "mine" }))) === "newer" && t.got() === "theirs");

  // during: the other save lands between this one's read and its write, or while they are being asked
  t = await setup(); asks(t.d, false); t.c.before = () => t.c.put(REC, { title: "theirs" });
  ok("changed between the read and the write: refused", (await no(save(t.d, { title: "mine" }))) === "newer" && t.got() === "theirs");
  t = await setup(); asks(t.d, false); t.c.before = () => t.c.put(REC, { note: "another field" });
  await save(t.d, { title: "mine" });
  ok("another field changed then: saved, and that one stays", t.got() === "mine" && t.c.recs[REC].body.note === "another field" && !t.d.asked.length);
  t = await setup(); t.c.put(REC, { title: "second" }); t.d.asked = 0;
  t.d.newer = (l) => { t.d.asked++; if (t.d.asked === 1) { t.c.put(REC, { title: "third" }); return Promise.resolve() } t.d.last = l[0].now; return Promise.reject(new Error("newer")) };
  ok("changed again while they choose: asked again about that one", (await no(save(t.d, { title: "mine" }))) === "newer" && t.d.asked === 2 && t.d.last === "third" && t.got() === "third", [t.d.asked, t.d.last]);

  // after: the page drawn again from the newer value is what they edit
  t = await setup(); t.c.put(REC, { title: "theirs" }); t.b.fresh(); const d2 = await page(t.b); asks(d2, false);
  await save(d2, { title: "mine" });
  ok("edited after the refresh: saved, unasked", t.got() === "mine" && !d2.asked.length);
  asks(t.d, false);
  ok("while the drawing from before it is still refused", (await no(save(t.d, { title: "older" }))) === "newer" && t.got() === "mine");

  // the same value, a field not edited, a field that is gone
  t = await setup(); asks(t.d, false); t.c.put(REC, { title: "mine" }); await save(t.d, { title: "mine" });
  ok("both wrote the same: nothing to ask", !t.d.asked.length && t.got() === "mine");
  t = await setup(); asks(t.d, false); t.c.put(REC, { note: "theirs" }); await save(t.d, { title: "mine" });
  ok("another field changed: saved, and it stays", t.got() === "mine" && t.c.recs[REC].body.note === "theirs");
  t = await setup(); asks(t.d, false); t.c.put(REC, { owner: "theirs" });
  ok("a field set since, not there before: refused", (await no(save(t.d, { owner: "mine" }))) === "newer" && t.c.recs[REC].body.owner === "theirs");
  t = await setup(); asks(t.d, false); t.c.put(REC, { last_change: "theirs" }); await save(t.d, { last_change: "mine" });
  ok("a note of the last change is the newest one", t.c.recs[REC].body.last_change === "mine" && !t.d.asked.length);
  t = await setup(); asks(t.d, false); const pre = t.c.recs[REC].rev; t.c.put(REC, { title: "theirs" });
  ok("a whole body written over it: refused", (await no(t.d.write([{ op: "edit", id: REC, rev: pre, body: { kind: "Person", title: "mine", note: "n" } }]))) === "newer" && t.got() === "theirs");
  t = await setup(); asks(t.d, false); t.c.put(OTHER, { state: "a" });
  await t.d.write([{ op: "edit", id: OTHER, rev: 1, set: { state: "b" } }]);
  ok("a record the page did not draw: the core's own check stands", t.c.recs[OTHER].body.state === "b" && (await no(t.d.write([{ op: "edit", id: OTHER, rev: 1, set: { state: "c" } }]))) !== false);

  // a switch in a list, its revision the row's
  t = await setup(); const row = { id: REC, rev: t.c.recs[REC].rev, body: JSON.stringify({ kind: "Person", title: "old", note: "n" }) };
  let l = t.b.drawing(t.b.drawnFrom({ page: {} }, [row])); asks(l, false); const r1 = t.c.reads;
  await l.write([{ op: "edit", id: REC, rev: row.rev, set: { title: "off" } }]);
  ok("a switch: written with no read at all", t.got() === "off" && t.c.reads === r1);
  t.c.put(REC, { title: "on" });
  ok("a switch someone else pressed meanwhile: refused", (await no(l.write([{ op: "edit", id: REC, rev: 2, set: { title: "away" } }]))) === "newer" && t.got() === "on");

  // a suggestion taken: the text it changes
  t = await setup(); asks(t.d, true); t.c.put(REC, { title: "new words" });
  const rr = await t.d.byId(REC);
  ok("a suggestion whose text is gone: refused, nothing to force", (await (async () => { t.d.newer = (x) => { t.d.can = x[0].can; return Promise.reject(new Error("newer")) }; return no(t.d.write([{ op: "edit", id: REC, rev: rr.rev, patch: [{ path: ["title"], old: "old", new: "mine" }] }])) })()) === "newer" && t.d.can === false && t.got() === "new words");
  t = await setup(); asks(t.d, false); t.c.put(REC, { title: "old and more" }); t.d.fresh();
  await t.d.write([{ op: "edit", id: REC, rev: 1, patch: [{ path: ["title"], old: "old", new: "mine" }] }]);
  ok("one whose text still stands goes into the newer text", t.got() === "mine and more");

  // a move
  t = await setup(); t.c.put(REC, { stage: "new" }); t.b.fresh(); let m = await page(t.b); asks(m, false);
  await m.move(REC, "win", flow); ok("a move", t.c.recs[REC].body.stage === "won");
  t = await setup(); t.c.put(REC, { stage: "new" }); t.b.fresh(); m = await page(t.b); asks(m, false); t.c.put(REC, { stage: "met" });
  ok("a move of a card moved meanwhile: refused, though the move fits", (await no(m.move(REC, "win", flow))) === "newer" && t.c.recs[REC].body.stage === "met" && m.asked[0][0].can === true);
  asks(m, true); await m.move(REC, "win", flow); ok("they choose theirs: moved", t.c.recs[REC].body.stage === "won");
  t = await setup(); t.c.put(REC, { stage: "new" }); t.b.fresh(); m = await page(t.b); asks(m, false); t.c.put(REC, { stage: "lost" });
  ok("to a stage it cannot leave: told, with nothing to force", (await no(m.move(REC, "win", flow))) === "newer" && m.asked[0][0].can === false);

  // a draft: the newest of its kind is the one shown
  const draft = (d, text, prev) => d.write([{ op: "fact", node: REC, body: { kind: "recap", text, prev }, source: "Shell" }]);
  t = await setup(); t.c.fact(REC, { kind: "recap", text: "first" }); t.b.projections = { p: { reads: [{ read: { facts: ["recap", "rated"] } }], shape: {} } };
  let f = t.b.drawing({}); await f.ask("projection", { name: "p", params: { key: REC } }); asks(f, false);
  await draft(f, "mine", "first"); await draft(f, "mine two", "first");
  ok("a draft saved, and again: unasked", t.c.facts[REC][0].body.text === "mine two" && !f.asked.length);
  t.c.fact(REC, { kind: "recap", text: "theirs" });
  ok("a draft typed over meanwhile: refused", (await no(draft(f, "mine three", "first"))) === "newer" && t.c.facts[REC][0].body.text === "theirs" && f.asked[0][0].now === "theirs");
  t = await setup(); t.c.fact(REC, { kind: "recap", text: "first" }); asks(t.d, false); t.c.fact(REC, { kind: "recap", text: "theirs" });
  ok("a draft whose record was read another way: what it was typed over says so", (await no(draft(t.d, "mine", "first"))) === "newer");
  t = await setup(); t.b.projections = { p: { reads: [{ read: { facts: ["rated"] } }], shape: {} } }; f = t.b.drawing({}); await f.ask("projection", { name: "p", params: { key: REC } }); asks(f, false);
  t.c.fact(REC, { kind: "rated", good: "no" });
  ok("a thumb pressed meanwhile the other way: refused", (await no(f.write([{ op: "fact", node: REC, body: { kind: "rated", good: "yes" }, source: "Shell" }]))) === "newer");
  const n9 = t.c.reads; await f.write([{ op: "fact", node: REC, body: { kind: "note", text: "x" }, source: "Shell" }]);
  ok("a note is added to the rest: no check", t.c.reads === n9 && t.c.facts[REC][0].body.text === "x");
  console.log(fails ? fails + " failed" : "edit all passed");
  process.exit(fails ? 1 : 0);
})();
