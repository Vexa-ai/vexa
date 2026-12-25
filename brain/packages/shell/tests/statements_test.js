"use strict";
// node brain/packages/shell/tests/statements_test.js
const S = require("../ui/statements.js");
let bad = 0;
const ok = (name, got, want) => { const y = JSON.stringify(got) === JSON.stringify(want); if (!y) bad++; console.log((y ? "ok   " : "FAIL ") + name + (y ? "" : " " + JSON.stringify(got))) };
const NOW = Date.parse("2026-12-11T12:00:00Z"), bot = (id, outcome, at, who) => ({ id, body: { kind: "Bot", outcome, at: at || "2026-12-11T11:30:00Z", who: who || "a" } });
const bots = [bot(1, "in"), bot(2, "in"), bot(3, "in"), bot(4, "out")];
const calls = [];
const brain = (rows, size) => (a) => { calls.push(a); const n = size || 100, i = Number(a.cursor || 0), next = i + n; return Promise.resolve(Object.assign({ results: rows.slice(i, next) }, next < rows.length ? { cursor: String(next) } : {})) };
const Q = { kind: "Bot", time: "at", hours: 2 };
const calm = { key: "calm", text: "{out} of {all} weren’t let in.", question: Q, counts: { out: { outcome: "out" } }, fresh: 1, check: { left: "out", op: "lt", right: "all", times: 1 / 3 } };
const so = { key: "so", text: "So there’s nothing to do.", rests: ["calm"] };
const st = async (rows, s, f) => { const r = await S.checkAll(f || brain(rows), [].concat(s || calm), NOW); const x = r[[].concat(s || calm)[0].key]; return [x.state, x.why || null] };
(async () => {
  const r = await S.checkAll(brain(bots), [calm, so], NOW);
  ok("true, and the conclusion with it", [r.calm.state, r.so.state], ["true", "true"]);
  ok("the numbers fill themselves", S.say(calm, r.calm), "1 of 4 weren’t let in.");
  ok("the records behind a number", r.calm.rows.out.map((x) => x.id), [4]);
  const f = await S.checkAll(brain(bots.concat([bot(5, "out")])), [calm, so], NOW);
  ok("one more event: no longer true, the conclusion falls", [f.calm.state, f.so.state], ["false", "false"]);
  ok("a body as text is read", await st(bots.map((b) => ({ id: b.id, body: JSON.stringify(b.body) }))), ["true", null]);
  ok("a body cut short is never counted", await st([{ id: 1, body: '{"kind": "Bo' }]), ["cant", "refused"]);
  ok("a refused find", await st(null, calm, () => Promise.reject(new Error("no"))), ["cant", "refused"]);
  ok("a find that throws at once", await st(null, calm, () => { throw new Error("no") }), ["cant", "refused"]);
  ok("a quiet source is not true", await st(bots.map((b) => bot(b.id, "in", "2026-12-11T10:30:00Z"))), ["cant", "quiet"]);
  ok("nothing in the window, though its source is fresh", await st([bot(1, "in", "2026-12-11T09:30:00Z")], Object.assign({}, calm, { fresh: 24 })), ["cant", "empty"]);
  ok("only the window counts", await st(bots.concat([bot(9, "out", "2026-12-11T08:00:00Z"), bot(10, "out", "2026-12-11T09:00:00Z")])), ["true", null]);
  ok("a record with no time is not guessed at", await st(bots.concat([{ id: 11, body: { kind: "Bot", outcome: "in" } }])), ["cant", "bad"]);
  ok("pages are read to the end", await st(bots, calm, brain(bots, 1)), ["true", null]);
  ok("too many to read", await st(null, calm, (() => { let n = 0; return () => Promise.resolve({ results: Array.from({ length: 100 }, () => bot(++n, "in")), cursor: "more" }) })()), ["cant", "too_many"]);
  ok("an endless answer of the same records stops", await Promise.race([st(null, calm, (() => { let n = 0; return () => Promise.resolve({ results: [bot(1, "in")], cursor: "c" + (++n) }) })()), new Promise((y) => setTimeout(y, 2000, "hung"))]), ["cant", "too_many"]);
  ok("records the core left out", await st(null, calm, () => Promise.resolve({ results: bots, left_out: true })), ["cant", "too_many"]);
  ok("a page cut for size, with a cursor, reads on from it", await st(null, calm, (a) => Promise.resolve(a.cursor ? { results: bots.slice(2) } : { results: bots.slice(0, 2), left_out: true, cursor: "2" })), ["true", null]);
  ok("a cut page with a cursor and nothing in it stops", await st(null, calm, () => Promise.resolve({ results: [], left_out: true, cursor: "c" })), ["cant", "too_many"]);
  { calls.length = 0; await st(bots); ok("a question asks 500 a page", calls[0] && calls[0].lim, 500) }
  // before: an earlier window
  const ago = (h) => new Date(NOW - h * 36e5).toISOString(), old = (q, c, f) => ({ key: "o", text: "{all}", question: Object.assign({ kind: "Bot", time: "at" }, q), counts: {}, check: c || { left: "all", op: "eq", right: 2 }, fresh: f });
  const week = [bot(21, "in", ago(1)), bot(22, "in", ago(168)), bot(23, "in", ago(336)), bot(24, "in", ago(167)), bot(25, "in", ago(337))];
  ok("before: 7 to 14 days ago, both ends in it", await st(week, old({ hours: 336, before: 168 })), ["true", null]);
  ok("an old window is not a quiet source", await st(week, old({ hours: 336, before: 168 }, null, 2)), ["true", null]);
  ok("a quiet source still is", await st(week.slice(1), old({ hours: 336, before: 168 }, null, 2)), ["cant", "quiet"]);
  ok("before with no hours: all that is that old", await st(week, old({ before: 168 }, { left: "all", op: "eq", right: 3 })), ["true", null]);
  ok("a before no record could meet, or that isn't hours", [await st(week, old({ hours: 168, before: 168 })), await st(week, old({ before: "168" })), await st(week, old({ before: -1 })), await st(week, old({ before: 5, time: undefined }))].map((x) => x.join(" ")), Array(4).fill("cant bad"));
  ok("before 0 is none", await st(week, old({ hours: 336, before: 0 }, { left: "all", op: "eq", right: 4 })), ["true", null]);
  ok("a box's rows too", [S.within({ rows: week }, { time: "at", hours: 336, before: 168 }, NOW).rows.map((r) => r.id), S.within({ rows: week }, { time: "at", before: 168 }, NOW).rows.length, S.within({ rows: week }, { hours: 1, before: 2, time: "at" }, NOW).why], [[22, 23], 3, "bad"]);
  calls.length = 0; await S.checkAll(brain(week), [old({ hours: 336, before: 168 }), Object.assign(old({ hours: 336 }), { key: "n" })], NOW);
  ok("this week and last are one find, the whole span", [calls.length, calls[0].where.any[0].value], [1, 336 * 3600]);
  calls.length = 0; await S.checkAll(brain(bots), [calm, Object.assign({}, calm, { key: "b" })], NOW);
  ok("one question is asked once", calls.length, 1);
  ok("a check of no count", await st(bots, Object.assign({}, calm, { check: { left: "nope", op: "lt", right: 3 } })), ["cant", "bad"]);
  ok("a check with no such comparison", await st(bots, Object.assign({}, calm, { check: { left: "out", op: "constructor", right: 3 } })), ["cant", "bad"]);
  ok("no check at all", await st(bots, { key: "x", text: "t", question: Q }), ["cant", "bad"]);
  ok("a window with no time field", await st(bots, Object.assign({}, calm, { question: { kind: "Bot", hours: 2 } })), ["cant", "bad"]);
  ok("a conclusion on nothing", await st(bots, [{ key: "c", text: "t", rests: ["gone"] }]), ["cant", "bad"]);
  ok("two that rest on each other", await st(bots, [{ key: "c", text: "t", rests: ["d"] }, { key: "d", text: "t", rests: ["c"] }]), ["cant", "bad"]);
  ok("two statements of one key", await st(bots, [calm, calm]), ["cant", "bad"]);
  ok("a fixed number on the right", await st(bots, Object.assign({}, calm, { check: { left: "out", op: "eq", right: 1 } })), ["true", null]);
  ok("not", await st(bots, Object.assign({}, calm, { counts: { out: { outcome: { not: "in" } } }, check: { left: "out", op: "eq", right: 1 } })), ["true", null]);
  ok("a place with no count is not shown", S.say({ text: "{gone} bots" }, r.calm), null);
  // a question every statement of which wants records at least `before` hours old asks the core for no newer ones
  const quiet = { key: "quiet", text: "{all} went quiet.", question: { kind: "Bot", time: "at", hours: 336, before: 168 }, check: { left: "all", op: "ge", right: 0 } };
  const asked = (s) => { const c = []; return S.checkAll((a) => { c.push(a); return Promise.resolve({ results: [] }) }, s, NOW).then(() => JSON.stringify(c[0].where)) };
  const w1 = await asked([quiet]);
  ok("a question only for older records asks for none newer (bound rounded up to the hour), and still for those with no time",
     [w1.includes('"op":"le"'), w1.includes('"missing"'), w1.includes('"past_within"')], [true, true, true]);
  const w2 = await asked([quiet, Object.assign({}, quiet, { key: "q2", question: { kind: "Bot", time: "at", hours: 336 } })]);
  ok("one statement of the question wants the newest too: no bound", w2.includes('"op":"le"'), false);
  const w3 = await asked([Object.assign({}, quiet, { fresh: 24 })]);
  ok("a fresh statement wants the newest: no bound", w3.includes('"op":"le"'), false);
  const olds = [bot(1, "out", "2026-12-01T10:00:00Z"), bot(2, "out", "2026-12-11T11:00:00Z")];
  const rq = await S.checkAll(brain(olds), [quiet], NOW);
  ok("rows newer than the window that the rounded bound lets in are still cut", rq.quiet.counts.all, 1);
  // a condition's ranges and exists (a funnel's stages, a balance): a number field only, every key holds, an unknown key never
  const m = (row, c) => S.meets(row, c);
  ok("ranges: ge, gt, le, lt on a number", [m({ n: 3 }, { n: { ge: 3 } }), m({ n: 3 }, { n: { gt: 3 } }), m({ n: 3 }, { n: { le: 3 } }), m({ n: 3 }, { n: { lt: 3 } }), m({ n: 3 }, { n: { ge: 1, lt: 5 } })], [true, false, true, false, true]);
  ok("a range never holds on text, missing, or a bound that is not a number", [m({ n: "3" }, { n: { ge: 1 } }), m({}, { n: { ge: 0 } }), m({ n: 3 }, { n: { ge: "1" } })], [false, false, false]);
  ok("exists: set and not empty", [m({ a: "x" }, { a: { exists: true } }), m({ a: "" }, { a: { exists: true } }), m({}, { a: { exists: false } }), m({ a: 0 }, { a: { exists: true } })], [true, false, true, true]);
  ok("not; an unknown key never holds, {} holds as before; exists only true or false", [m({ a: "x" }, { a: { not: ["y"] } }), m({ a: "x" }, { a: { like: "x" } }), m({ a: "x" }, { a: {} }), m({ a: 2 }, { a: { not: [1], ge: 2 } }), m({ a: "x" }, { a: { exists: "yes" } })], [true, false, true, true, false]);
  // an inherited name (toString, constructor, valueOf) is an unknown key, never a range
  ok("an inherited name is an unknown key: it never holds", [m({ n: 3 }, { n: { toString: 1 } }), m({ n: 3 }, { n: { constructor: 1 } }), m({ n: 3 }, { n: { valueOf: 1 } })], [false, false, false]);
  ok("a value or a list, as before", [m({ a: "x" }, { a: "x" }), m({ a: "x" }, { a: ["y", "x"] }), m({ a: "x" }, { a: "y" })], [true, true, false]);
  // older_than: a time more than n hours before now, or than a row's own number (its interval) times k plus hours
  const at = (h) => new Date(NOW - h * 36e5).toISOString(), mo = (row, c) => S.meets(row, c, NOW);
  ok("older_than hours: older is true, newer is false", [mo({ t: at(3) }, { t: { older_than: { hours: 2 } } }), mo({ t: at(1) }, { t: { older_than: { hours: 2 } } })], [true, false]);
  ok("older_than a row's own field, times and plus", [
    mo({ t: at(3), every: 3600 }, { t: { older_than: { field: "every", times: 2 } } }),             // 3h > 2 × 1h
    mo({ t: at(3), every: 3600 }, { t: { older_than: { field: "every", times: 2, plus: 2 } } }),    // 3h < 2h + 2h
    mo({ t: at(5), every: 1 }, { t: { older_than: { field: "every", times: 2, plus: 2, unit: "hours" } } }),
    mo({ t: at(3), every: 3600 }, { t: { older_than: { field: "every" } } })], [true, false, true, true]);
  ok("older_than: a missing or unreadable time, or no such field, is never", [
    mo({}, { t: { older_than: { hours: 1 } } }), mo({ t: "soon" }, { t: { older_than: { hours: 1 } } }),
    mo({ t: at(9) }, { t: { older_than: { field: "every" } } }), mo({ t: at(9), every: "x" }, { t: { older_than: { field: "every" } } }),
    mo({ t: at(9), every: 1 }, { t: { older_than: { field: "every", unit: "days" } } })], [false, false, false, false, false]);
  ok("exists: false holds on missing and empty, not on set", [mo({}, { a: { exists: false } }), mo({ a: "" }, { a: { exists: false } }), mo({ a: "x" }, { a: { exists: false } })], [true, true, false]);
  { // a Statement counts with the same rule: “{live} of {all} sources live”, live when read within its own interval (1×)
    const src = (id, h, every) => ({ id, body: { kind: "Src", at: at(h), every } });
    const live = { key: "live", text: "{stale} of {all} quiet.", question: { kind: "Src" }, counts: { stale: { at: { older_than: { field: "every", times: 1 } } } }, check: { left: "stale", op: "eq", right: 0 } };
    const rs = await S.checkAll(brain([src(1, 1, 3600), src(2, 5, 3600), src(3, 3, 7200)]), [live], NOW);   // 1h not past 1 × 1h; 5h > 1 × 1h; 3h > 1 × 2h
    ok("a Statement counts with older_than", [rs.live.counts, rs.live.rows.stale.map((r) => r.id), rs.live.state, S.say(live, rs.live)], [{ all: 3, stale: 2 }, [2, 3], "false", "2 of 3 quiet."]);
  }
  // linked: the records of a kind linked to one record (a customer's orders), from the core's walk; no where, by design
  { const TO = "44444444-4444-4444-8444-444444444444", asked = [];
    const lo = (rows) => (to, code, dir) => { asked.push([to, code, dir]); return Promise.resolve({ rows }) };
    const L = { to: TO, kind: 103, dir: "in" };
    let r = await S.askLinked(lo([{ id: "d1", body: { kind: "Order", stage: "sent" } }, { id: "t1", body: { kind: "Task" } }, { id: "d2", body: { kind: "Order" } }]), { kind: "Order", linked: L });
    ok("linked: the walk asked once, with its to, kind and way", asked, [[TO, 103, "in"]]);
    ok("linked: another kind among them is left out", r.rows.map((x) => x.id), ["d1", "d2"]);
    ok("linked: a where is bad, nothing asked", [await S.askLinked(lo([]), { kind: "Order", linked: L, where: { all: [] } }), asked.length], [{ why: "bad" }, 1]);
    ok("linked: a time window is bad, nothing asked", [await S.askLinked(lo([]), { kind: "Order", linked: L, time: "due", window: 24 }), asked.length], [{ why: "bad" }, 1]);
    ok("linked: a to that is no id is bad", await S.askLinked(lo([]), { kind: "Order", linked: { to: "x", kind: 103, dir: "in" } }), { why: "bad" });
    ok("linked: a way neither in nor out is bad", await S.askLinked(lo([]), { kind: "Order", linked: { to: TO, kind: 103, dir: "up" } }), { why: "bad" });
    ok("linked: past one page of the walk, too_many", await S.askLinked(() => Promise.resolve({ too_many: true }), { kind: "Order", linked: L }), { why: "too_many" });
    ok("linked: a refused walk is refused", await S.askLinked(() => Promise.reject(new Error("403")), { kind: "Order", linked: L }), { why: "refused" });
    ok("linked: no answer is refused", await S.askLinked(() => Promise.resolve(null), { kind: "Order", linked: L }), { why: "refused" });
  }
  console.log(bad ? bad + " failed" : "all ok"); process.exit(bad ? 1 : 0);
})();
