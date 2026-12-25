/* a list's next pages (host.js pager): never a foot that waits for nothing. Made-up clock, reads and pages; no browser. */
const H = require("../ui/host.js");
let bad = 0; const ok = (n, c, x) => { console.log((c ? "ok   " : "FAIL ") + n + (c ? "" : "  " + JSON.stringify(x))); if (!c) bad++ };
const flush = async () => { for (let i = 0; i < 300; i++) await Promise.resolve() };
function list(answers, extra) {
  const t = { now: 0, jobs: [], asked: [], said: null, added: [], done: 0, inflight: 0, most: 0, dead: false };
  const seen = {};
  const o = Object.assign({ cursor: "c1", dead: () => t.dead, fresh() {}, say: (w) => { t.said = w }, done: () => { t.done++ }, look: () => { Promise.resolve().then(() => t.p.next()) },
    read: (c) => { t.asked.push(c); t.most = Math.max(t.most, ++t.inflight); const a = answers.length > 1 ? answers.shift() : answers[0];
      const out = a === "hang" ? new Promise(() => {}) : typeof a === "object" && a.later ? new Promise((y) => { t.let = () => y(a.later) }) : typeof a === "object" ? Promise.resolve(a) : Promise.reject(new Error(a));
      out.then(() => t.inflight--, () => t.inflight--); return out },
    rows: (pg) => { const n = pg.recs.filter((k) => !seen[k] && (seen[k] = 1)); t.added.push(...n); return n.length },
    wait: (fn, ms) => { const j = { at: t.now + ms, fn }; t.jobs.push(j); return () => { t.jobs = t.jobs.filter((x) => x !== j) } } }, extra || {});
  t.p = H.pager(o);
  t.run = async (ms) => { const end = t.now + ms; await flush(); for (;;) { const j = t.jobs.filter((x) => x.at <= end).sort((a, b) => a.at - b.at)[0]; if (!j) break; t.jobs = t.jobs.filter((x) => x !== j); t.now = j.at; j.fn(); await flush() } t.now = end };
  return t;
}
const P = (recs, cursor) => ({ recs, cursor });
(async () => {
  let t = list([P([1, 2], "c2"), P([], "c3"), P([3], null)]); t.p.next(); await t.run(1);
  ok("pages are read to the end, an empty one with a cursor is read past, the foot goes", t.added.join() === "1,2,3" && t.done === 1 && t.said === null, t);
  t = list(["502", "Failed to fetch", "502", "502", P([1], null)]); t.p.next(); await t.run(1);
  ok("one failure says nothing yet", t.said === null && t.asked.length === 1, t.asked);
  await t.run(8000); ok("the third says so", t.said === "failed" && t.asked.length === 3, [t.said, t.asked.length]);
  await t.run(60000); ok("and it goes on asking by itself until the rows come", t.added.join() === "1" && t.done === 1 && t.said === null, t);
  { let sight = false; const c = list(["502", P([1], null)], { look: () => { if (sight) c.p.next() } }); c.p.next(); await c.run(60000);
    ok("a failed page out of sight is not asked again", c.asked.length === 1, c.asked); sight = true; c.p.next(); await c.run(1); ok("back in sight it is", c.added.join() === "1", c.asked) }
  t = list(["hang", P([1], null)]); t.p.next(); await t.run(39000); ok("a read not yet answered waits", t.asked.length === 1);
  await t.run(5000); ok("one that never answers is asked again", t.added.join() === "1", t.asked);
  t = list(["502", "502", "502", { later: P([1], null) }]); t.p.next(); await t.run(30000);
  t.p.press(); t.p.press(); await flush(); ok("Try again during a running read asks nothing twice", t.asked.length === 4 && t.most === 1, [t.asked.length, t.most]);
  t.let(); await t.run(1); let threw = null; try { t.p.press(); t.p.next() } catch (e) { threw = String(e) }
  ok("at the end of the list a late press does nothing", threw === null && t.done === 1 && t.asked.length === 4, [threw, t.done]);
  for (const c of ["401", "403", "404", "409"]) {
    t = list([c]); t.p.next(); await t.run(300000); t.p.next(); await t.run(1000);
    ok(c + " is not asked again by itself" + (c === "403" ? " and says it is refused" : ""), t.asked.length === 1 && t.said === (c === "403" ? "denied" : "failed"), [t.asked.length, t.said]);
    t.p.press(); await t.run(1); ok(c + ": a press asks once more", t.asked.length === 2, t.asked.length);
  }
  t = list(["400", P([9], "n1"), P([1], "n2"), "400", P([9], "m1"), P([1], "m2"), P([2], null)]); t.p.next(); await t.run(1);
  ok("an expired cursor is renewed from the first page, and again later on", t.added.join() === "1,2" && t.done === 1 && t.asked.filter((c) => c === null).length === 2, t.asked);
  t = list(["400"]); t.p.next(); await t.run(8000); ok("a cursor refused for good ends in Try again, not a loop", t.said === "failed" && t.asked.length < 8, [t.said, t.asked.length]);
  t = list(["502", "400", P([9], "n1"), P([1], null)]); t.p.next(); await t.run(10000); ok("a renewal after a failure reads on", t.added.join() === "1" && t.done === 1, t.asked);
  t = list(["400", "502", "400", P([9], "n1"), P([1], null)]); t.p.next(); await t.run(10000); ok("a renewal that itself failed is tried again", t.added.join() === "1" && t.done === 1, t.asked);
  t = list(["502"]); t.p.next(); await t.run(1); t.dead = true; await t.run(60000); ok("a list left behind asks nothing more", t.asked.length === 1, t.asked.length);
  // the turn a quiet redraw raises and puts back is not what ends a pager, or a page being read is lost
  const src = require("fs").readFileSync(require("path").join(__dirname, "../ui/host.js"), "utf8");
  ok("the host ends a pager by its own watcher and foot, not by listTurn", /dead: function \(\) \{ return watcher !== w0 \|\| !end\.isConnected \}/.test(src));
  console.log(bad ? bad + " failed" : "morepages all passed"); process.exit(bad ? 1 : 0);
})();
