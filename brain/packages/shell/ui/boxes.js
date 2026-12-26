/* Shell · boxes.js: one Box, by its id. It reads the Box, the Statements About it and the rows its question finds, as the person
   looking, and draws an explanation, a table or a graph. Counts come from the rows it read: rows the core refused, a cap reached
   or a time it can't read says Can't check, never a number. It names no Type's field and holds no word of its own.
   A Box record
     name, shows (explanation | table | graph | figure | cards | triage | balance | funnel, one or a list of up to four), stage
     ask      {kind, where?, time?, hours?, before?}   statements.js's question
     presets  [{label, where?, hours?, before?}]       each narrows the ask
     by       the row field each group is; split, the field that colours each group's parts
     values   [{value, label, tone?}]                  the split's values and by's, with their words; in drawn order; tone good|wait|bad|going|off
     every    hour | day | week | month                a column each, over time
     graph    bars | stacked | dots | squares
     share    a condition on a row: a bar's length, or a dot's height, is the share of its group that meets it
     sort     least: the groups whose share is least come first; most: whose share is most; else the biggest
     share_min  a percent: with share, groups whose share is under it are left out
     least    groups with fewer rows are left out; link, the field that holds the id of the record a group's name opens
     columns  ["field" | {label, field | count | share | squares}]; a field's column may add as: "ago" (how long ago first, its
              date in grey under it) and sub: a second field, in grey under the value, left out when it equals sub_unless; open: a
              path to an id in the row, the cell opens that record. {label, fact, pick, field, as?, open_field?}: the row's newest
              fact of that kind (pick newest_ok: the newest with ok true or state done), its field; none: the missing mark;
              open_field, the fact's field holding an id the cell opens. The facts are read once a read of the box, for all its rows
     a row field (by, split, link, a column's field, sub, open, draw's) may be a path: a.b.c, or steps[*].c, c over a list's
              items: drawn, the first set; matched (a split's value, a condition), any item
     status   a column {label, status: [{label, tone?, where}]}: the first rule whose where the row meets (a group's: all its rows)
              names the cell, its label with its tone's dot; none met, the missing mark. A where may hold older_than (statements.js)
   A live box seen on the page is written at most once a day (seen_on), so the time of its last write is when it was last looked at.
   Not looked at for 14 days, it says so and isn't read until it is seen again; then it is checked, and says what no longer holds */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory(require("./statements.js"), require("./sentences.js"));
  else root.shellBoxes = factory(root.shellStatements, root.shellSentences);
})(typeof self !== "undefined" ? self : this, function (S, T) {
  "use strict";
  var el = T.el, fill = T.fill, DAY = 864e5, IDLE = 14 * 864e5, LOOK = 2000, EVERY = 45000, GROUPS = 12, ROWS = 8, DOTS = 200, COLUMNS = 200, HUES = 6;
  var TONES = { good: 1, wait: 1, bad: 1, going: 1, off: 1 }, NS = "http://www.w3.org/2000/svg";
  var KEPT = {};   // a box's id: what it last drew and what the viewer opened, so a page redraw starts from it
  var ASKS = typeof WeakMap === "function" ? new WeakMap() : null;

  // the known shapes. A box holds one or up to PARTS of them, in order; each part reads the box's one ask
  var SHAPES = { explanation: 1, table: 1, graph: 1, figure: 1, cards: 1, triage: 1, balance: 1, funnel: 1 }, PARTS = 4;
  function shapes(b) { var v = Array.isArray(b.shows) ? b.shows : [b.shows]; return v.filter(function (w, i) { return w !== "" && w !== null && w !== undefined && v.indexOf(w) === i }).slice(0, PARTS) }   // an unknown word is kept: its part says it can't draw
  function has(b, w) { return shapes(b).indexOf(w) >= 0 }   // only a known word is a key: SHAPES[w] gates every use of an unknown one
  function drawOf(b, w) { var d = isObj(b.draw) ? b.draw : {}; return isObj(d[w]) ? d[w] : shapes(b).length === 1 ? d : {} }   // keyed by shape; a flat draw is the one shape's
  function tidy(b) { var o = Object.assign({}, b); Object.keys(o).forEach(function (k) { var v = o[k]; if (v === "" || v === null || (v && typeof v === "object" && !Object.keys(v).length)) delete o[k] }); return o }
  function list(v) { return Array.isArray(v) ? v : [] }
  // a row field is a path (statements.js): a.b, or steps[*].c over a list's items. Drawn: the first set; matched: any item
  var pick = S.pick;
  function holdsValue(body, f, key) { var vs = S.values(body, f); return (vs.length ? vs : [undefined]).some(function (y) { return text(y) === key }) }
  function isObj(v) { return !!v && typeof v === "object" && !Array.isArray(v) }
  function text(v) { return typeof v === "string" ? v.trim() : typeof v === "number" || typeof v === "boolean" ? String(v) : "" }
  function pct(n, of) { return of ? Math.round(100 * n / of) + "%" : null }
  function num(n) { return n.toLocaleString("en") }

  function word(v) { return /^[a-z]+(_[a-z]+)*$/.test(v) ? T.plain(v) : v }   // a stored word reads as one: google_meet, Google meet

  var FRESH = 26 * 36e5;   // a source read longer ago than a day and some slack: what it says can't be checked
  // one question is asked once by everything that draws at the same time
  function asker(brain) {
    var k = ASKS && ASKS.get(brain), now = Date.now();
    if (!k || now - k.at > 5000) { k = { at: now, got: {} }; if (ASKS) ASKS.set(brain, k) }
    return function (q) { var id = JSON.stringify(q); return k.got[id] || (k.got[id] = withReads(brain, q, (q && q.linked !== undefined ? S.askLinked(function (to, code, dir) { return brain.linked(to, code, dir) }, q) : S.ask(function (a) { return brain.find(a) }, q)))) };
  }
  // ask.reads: the row field that names each row's source (a Connection's name). Each row then carries "@read": how its readers
  // fared, from their run facts (statements.js readsOf): {state, at, rows, error}, state one of ok, idle (its readers looked and
  // found nothing to read), failed, stale, never (a reader not run yet), none (no reader) or unknown (not looked through whole).
  // A box's rules and a statement's counts read it as any field ("@read.state": "failed"). One look through the readers for all the rows
  function withReads(brain, q, p) {
    if (!isObj(q) || typeof q.reads !== "string" || !q.reads || typeof S.readsOf !== "function") return p;
    return Promise.resolve(p).then(function (r) {
      if (!r || !Array.isArray(r.rows)) return r;
      var srcs = r.rows.map(function (w) { return S.pick(w.body, q.reads) }).filter(function (v) { return typeof v === "string" && v });
      return Promise.resolve(srcs.length ? S.readsOf(brain, srcs) : {}).then(function (m) { return m }, function () { return null }).then(function (m) {
        return Object.assign({}, r, { rows: r.rows.map(function (w) {
          var s = S.pick(w.body, q.reads), x = m && typeof s === "string" ? m[s] : null, o;
          if (!m) o = { state: "unknown" };
          else if (!x) o = { state: "none" };
          else {
            o = { state: !x.ok ? "failed" : x.never ? "never" : x.stale ? "stale" : x.idle ? "idle" : "ok" };
            if (x.at != null) o.at = new Date(x.at).toISOString();
            if (typeof x.rows === "number") o.rows = x.rows;
            if (x.error) o.error = x.error;
          }
          return { id: w.id, body: Object.assign({}, w.body, { "@read": o }) };
        }) });
      });
    });
  }

  // ── what a box's rows come to: pure functions ──
  function narrowed(ask, preset) {
    var q = Object.assign({}, ask), p = preset || {};
    if (p.where) q.where = q.where ? { all: [q.where, p.where] } : p.where;
    if (p.hours) q.hours = p.hours;
    if (p.before !== undefined) q.before = p.before;
    return q;
  }
  function groups(rows, box) {   // by the field, biggest first; a listed value keeps the list's order
    var by = {}, out = [], order = box.split ? [] : list(box.values).map(function (v) { return text(v.value) });
    rows.forEach(function (r) { var k = text(pick(r.body, box.by)); if (!Object.prototype.hasOwnProperty.call(by, k)) { by[k] = { key: k, rows: [] }; out.push(by[k]) } by[k].rows.push(r) });
    if (box.least) out = out.filter(function (g) { return g.rows.length >= box.least });
    var smin = typeof box.share_min === "number" && box.share_min > 0 && box.share_min <= 100 && isObj(box.share) ? box.share_min : 0;
    if (smin) out = out.filter(function (g) { return 100 * met(g.rows, box.share) >= smin * g.rows.length });   // at least share_min percent of its rows meet it
    if (box.sort === "most" && isObj(box.share)) return out.sort(function (a, b) { return met(b.rows, box.share) / b.rows.length - met(a.rows, box.share) / a.rows.length || b.rows.length - a.rows.length || (a.key < b.key ? -1 : 1) });
    function at(k) { var i = order.indexOf(k); return i < 0 ? order.length : i }
    // the worst first, when the box says so: whose share is least
    if (box.sort === "least" && isObj(box.share)) return out.sort(function (a, b) { return met(a.rows, box.share) / a.rows.length - met(b.rows, box.share) / b.rows.length || b.rows.length - a.rows.length || (a.key < b.key ? -1 : 1) });
    return out.sort(function (a, b) { return at(a.key) - at(b.key) || b.rows.length - a.rows.length || (a.key < b.key ? -1 : 1) });
  }
  // the values a split takes, each with its word and colour. A colour is a value's for as long as the page is open: what is
  // listed first, then each as it was first met, so a preset never repaints the rest
  function scale(rows, box, seen) {
    var f = box.split || (box.values ? box.by : null), conds = whereParts(box); if (!f && !conds) return [];
    var listed = list(box.values).filter(isObj).map(function (v) { return { key: text(v.value) || text(v.label), label: text(v.label) || text(v.value), tone: TONES[v.tone] ? v.tone : null, where: conds ? v.where : null } });
    if (conds) { var hue0 = 0; return listed.map(function (v) { v.cls = v.tone ? "shell-tone-" + v.tone : ++hue0 <= HUES - 1 ? "shell-tone-" + hue0 : "shell-tone-rest"; return v }) }
    var known = listed.map(function (v) { return v.key });
    rows.map(function (r) { return text(pick(r.body, f)) }).sort().forEach(function (k) { if (known.indexOf(k) < 0 && seen.indexOf(k) < 0) seen.push(k) });
    var hue = 0;
    return listed.concat(seen.map(function (k) { return { key: k, label: k ? T.plain(k) : null, tone: null } })).map(function (v) {
      v.cls = v.tone ? "shell-tone-" + v.tone : ++hue <= HUES - 1 ? "shell-tone-" + hue : "shell-tone-rest"; return v });
  }
  // values that each carry a where: a row is the first one it meets
  function whereParts(box) { var vs = list(box.values).filter(isObj); return vs.length > 0 && vs.every(function (v) { return isObj(v.where) }) }
  function parts(rows, box, sc) {
    var f = box.split || box.by;
    if (sc.length && sc[0].where) {
      var n = sc.map(function () { return 0 });
      rows.forEach(function (r) { for (var i = 0; i < sc.length; i++) if (S.meets(r.body, sc[i].where)) { n[i]++; return } });
      return sc.map(function (v, i) { return { v: v, n: n[i] } }).filter(function (p) { return p.n });
    }
    return sc.map(function (v) { return { v: v, n: rows.filter(function (r) { return holdsValue(r.body, f, v.key) }).length } }).filter(function (p) { return p.n });
  }
  function met(rows, cond) { return rows.filter(function (r) { return S.meets(r.body, cond) }).length }
  // a calendar week (from Monday) or month, in UTC: where a time falls, and the start of the one after
  function cal(every, t) {
    var d = new Date(t);
    if (every === "month") return Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), 1);
    var day = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate()); return day - ((d.getUTCDay() + 6) % 7) * 864e5;
  }
  function calNext(every, a) { var d = new Date(a); return every === "month" ? Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 1) : a + 7 * 864e5 }
  function buckets(rows, box, q, now) {
    var step = box.every === "day" ? 864e5 : 36e5, t = rows.map(function (r) { return S.when(r.body[q.time]) });
    if (!q.time || t.some(function (x) { return x === null })) return null;
    if (box.every === "week" || box.every === "month") {
      if (!rows.length) return [];
      var lo = q.hours ? now - q.hours * 36e5 : Math.min.apply(null, t), hi = q.hours ? now - (q.before || 0) * 36e5 : Math.max.apply(null, t), cs = [];
      for (var c = cal(box.every, lo); c <= hi && cs.length <= COLUMNS; c = calNext(box.every, c)) cs.push({ at: c, end: calNext(box.every, c), step: box.every, rows: [], now: c <= now && now < calNext(box.every, c), from: c < lo ? lo : null });
      if (cs.length > COLUMNS) return null;
      rows.forEach(function (r, i) { for (var k = 0; k < cs.length; k++) if (t[i] >= cs[k].at && t[i] < cs[k].end) { cs[k].rows.push(r); return } });
      return cs;
    }
    var first = q.hours ? now - q.hours * 36e5 : Math.min.apply(null, t), last = q.hours ? now - (q.before || 0) * 36e5 : Math.max.apply(null, t);
    if (!rows.length) return [];
    if ((last - first) / step > COLUMNS) { if (step === 864e5) return null; step = 864e5; if ((last - first) / step > COLUMNS) return null }
    var out = [], a = Math.floor(first / step) * step;
    for (; a <= last; a += step) out.push({ at: a, step: step, rows: [] });
    rows.forEach(function (r, i) { var b = out[Math.floor((t[i] - out[0].at) / step)]; if (b) b.rows.push(r) });
    return out;
  }
  function clean(n) {   // an axis's top: 1, 2, 5, 10, 20 …
    var p = Math.pow(10, Math.floor(Math.log(Math.max(n, 1)) / Math.LN10)), m = [1, 2, 5, 10].filter(function (k) { return k * p >= n })[0];
    return Math.max(2, m * p);
  }

  // ── the job made for a record: what it is doing, as its own record says ──
  // The newest AgentJob About the record; claimed with no write for 30 min: stuck
  var STUCK = 30 * 6e4;
  function newest(a, id) {
    var js = ((a && a[id] && a[id].ends) || []).filter(function (e) { return e.dir === "in" && e.body.kind === "AgentJob" });
    return js.sort(function (p, q) { return (S.when(q.at) || 0) - (S.when(p.at) || 0) || (q.id < p.id ? -1 : 1) })[0] || null;
  }
  // j: the job; null: none was made yet; false: it couldn't be read, so nothing is said of it but Can't check
  function jobSay(x, j) {
    if (j === false) return x.W.box_cant + " \u00b7 " + x.W.box_why_refused;
    if (!j) return x.W.job_waiting;
    var st = j.body.stage, at = S.when(j.at), t = at !== null ? x.time(at) : x.MISSING, why = text(j.body.next) || x.MISSING;
    if (st === "claimed") return fill(at !== null && x.now() - at > STUCK ? x.W.job_stuck : x.W.job_claimed, { t: t });
    if (st === "failed") return fill(x.W.job_failed, { why: why });
    if (st === "done") return fill(x.W.job_done, { why: why });
    return x.W.job_waiting;
  }

  // ── a fact column: {label, fact, pick, field, as?, open_field?}: of each row, the newest fact of that kind (newest_ok: the newest
  // with ok true or state done), its field. Read once a box's read, for all its rows: never again on a repaint ──
  var IDS = 50;   // the most ids host.js asks in one read
  function factKinds(box) {
    if (!has(box, "table")) return [];
    var cs = [].concat.apply(list(box.columns), list(box.views).map(function (v) { return isObj(v) && isObj(v.set) ? list(v.set.columns) : [] })), out = [];
    cs.forEach(function (c) { var k = isObj(c) && text(c.fact); if (k && out.indexOf(k) < 0) out.push(k) });
    cs.forEach(function (c) { if (isObj(c)) list(c.status).forEach(function (u) { factKeys(u && u.where).forEach(function (k) { if (out.indexOf(k) < 0) out.push(k) }) }) });
    return out;
  }
  function factsFor(x, ids, kinds) {   // {row id: [facts]}; a part that can't be read fails the whole, never read as none
    var parts = []; for (var i = 0; i < ids.length; i += IDS) parts.push(ids.slice(i, i + IDS));
    return Promise.all(parts.map(function (p) { return x.brain.factsOf(p, kinds) })).then(function (fs) {
      var by = {}; fs.forEach(function (f) { list(f).forEach(function (k) { if (isObj(k) && isObj(k.body) && typeof k.id === "string") (by[k.id] = by[k.id] || []).push(k) }) });
      return by;
    });
  }
  // a status rule's where may read a row's facts: "@<kind>.newest.<field>" or "@<kind>.newest_ok.<field>"; the kinds it names are
  // read with the box, as a fact column's are
  function factKeys(w) { var out = []; if (isObj(w)) Object.keys(w).forEach(function (k) { var m0 = /^@([^.]+)\.newest(_ok)?\./.exec(k); if (m0 && out.indexOf(m0[1]) < 0) out.push(m0[1]) }); return out }
  // a fact's fields, its own write time as at when its body has none
  function own(f) { return has(f.body, "at") || typeof f.at !== "string" ? f.body : Object.assign({ at: f.at }, f.body) }
  function withFacts(m, r, kinds) {
    if (!kinds.length) return r.body;
    var o = Object.assign({}, r.body);
    kinds.forEach(function (k) { var n = factOf(m, { fact: k }, [r]), ok = factOf(m, { fact: k, pick: "newest_ok" }, [r]); o["@" + k] = { newest: n ? own(n) : null, newest_ok: ok ? own(ok) : null } });
    return o;
  }
  function factAt(f) { var t = S.when(f.body.ended); if (t === null) t = S.when(f.body.at); if (t === null) t = S.when(f.at); return t === null ? -Infinity : t }
  // the fact a column draws for a line's rows: null, none; false, the facts couldn't be read
  function factOf(m, c, rows) {
    if (!m || m.facts === false) return false;
    var k = text(c.fact), ok = c.pick === "newest_ok", fs = [];
    rows.forEach(function (r) { list(m.facts && m.facts[r.id]).forEach(function (f) { if (f.body.kind === k && (!ok || f.body.ok === true || f.body.state === "done")) fs.push(f) }) });
    return fs.sort(function (a, b) { return factAt(b) - factAt(a) })[0] || null;
  }

  // ── read ──
  function read(x, id, st) {
    return x.brain.about([id], ["Statement"]).then(function (a) {
      var me = a && a[id]; if (!me) return { gone: true };
      var box = tidy(me.body), says = me.ends.filter(function (e) { return e.dir === "in" }).map(function (e) { return Object.assign({}, e.body, { id: e.id }) })
        .sort(function (p, q) { return (+p.order || 0) - (+q.order || 0) });
      if (box.stage === "building") return x.brain.about([id], ["AgentJob"]).then(function (j) { return { id: id, box: box, says: [], found: {}, job: newest(j, id) } }, function () { return { id: id, box: box, says: [], found: {}, job: false } });
      if (box.stage === "proposed" || box.stage === "removed") return { id: id, box: box, says: [], found: {} };
      var since = S.when(me.at), idle = box.stage === "live" && since !== null && x.now() - since > IDLE;
      if (idle && !st.woke) return { id: id, rev: me.rev, box: box, says: [], found: {}, since: since, idle: true };   // read when it is seen again
      var put0 = asker(x.brain), got = [], put = function (q1) { var p = put0(q1); got.push(p); return p }, now = x.now(), q = isObj(box.ask) ? narrowed(box.ask, list(box.presets)[st.preset]) : null;
      var asked = q && shapes(box).some(function (w) { return SHAPES[w] && w !== "explanation" }) ? put(Object.assign({}, q, { hours: undefined, before: undefined, window: q.hours })) : null;
      // a funnel that compares: the same ask over the window before this one (older than its hours, within twice them)
      var fc = q && q.hours > 0 && q.time && has(box, "funnel") && drawOf(box, "funnel").compare === "before" && !(Number(drawOf(box, "funnel").hours) > 0);   // with hours, the window before is in this read
      var prev = fc ? put(Object.assign({}, q, { hours: undefined, before: undefined, window: Math.min(8784, 2 * q.hours), older: q.hours })) : null;
      var redone = says.length ? x.brain.factsOf(says.map(function (s) { return s.id }), ["rewritten"]).then(null, function () { return [] }) : [];
      return Promise.all([asked, says.length ? S.checkAll(function (f) { return x.brain.find(f) }, says, now, put) : {}, redone, prev]).then(function (y) {
        var m = { id: id, rev: me.rev, box: box, q: q, says: says, found: y[1], redone: T.latest(y[2]), since: since, answer: !asked ? (shapes(box).length && shapes(box).every(function (w) { return w === "explanation" }) ? null : { why: "bad" }) : S.within(y[0], q, now) };
        if (fc && y[3] && Array.isArray(y[3].rows)) m.before = y[3].rows.filter(function (r) { var t = S.when(r.body[q.time]); return t !== null && t < now - q.hours * 36e5 && t >= now - 2 * q.hours * 36e5 });
        var idea = shapes(box).map(function (w) { return text(drawOf(box, w).idea) }).filter(Boolean)[0];   // the idea a figure's panel offers: its own record, read beside the rows
        var fk = factKinds(box), fr = m.answer && Array.isArray(m.answer.rows) ? m.answer.rows : [];
        if (fk.length && fr.length) got.push(factsFor(x, fr.map(function (r) { return r.id }), fk).then(function (f) { m.facts = f; return null }, function () { m.facts = false; return null }));
        // the box's source (ask.read.source) and, with no rows, whether its kind has any record at all
        var src = isObj(box.ask) && isObj(box.ask.read) && text(box.ask.read.source), srcRead = null;
        if (src) got.push(sourceRead(x, src, now).then(function (r) { m.src = r; srcRead = readAt(r, now); return null }));
        if (q && text(q.kind) && m.answer && Array.isArray(m.answer.rows) && !m.answer.rows.length && !m.answer.why)
          got.push(Promise.resolve(x.brain.find({ kind: text(q.kind), lim: 1 })).then(function (a) { m.kindEmpty = !!a && Array.isArray(a.results) && !a.results.length; return null }, function () { return null }));
        if (idea) got.push(x.brain.about([idea], ["Statement"]).then(function (a) { var r = a && a[idea]; m.idea = r && r.body && r.body.stage === "proposed" ? { id: idea, rev: r.rev, body: r.body } : null; return null }, function () { m.idea = null; return null }));
        // read {source}: the source's own last read (its automations' last runs), asked once a box (a list of old records can still be fresh)
        var srcs = [src ? null : box.ask && box.ask.read].concat(says.map(function (s) { return isObj(s.question) ? s.question.read : null })).filter(isObj), one = {};
        srcs = srcs.filter(function (r) { var k = JSON.stringify(r); return one[k] ? false : (one[k] = true) });
        return Promise.all([Promise.all(got), Promise.all(srcs.map(function (r) { return S.lastRead(x.brain, r) }))]).then(function (z) {
          fresh(m, z[0].concat(z[1].map(function (t) { return { read_at: t.at, error: t.error } }), srcRead ? [srcRead] : []), now); return m });
      }).then(function (m) {
        if (!st.woke || !lost(m)) return m;
        return x.brain.factsOf(says.map(function (s) { return s.id }), ["checked"]).then(function (c) {   // when it was last checked, for saying so
          m.last = list(c).map(function (k) { return S.when((k.body && k.body.at) || k.at) }).filter(function (t) { return t !== null }).reduce(function (p, t) { return Math.max(p, t) }, since || 0) || null;
          return m }, function () { m.last = since; return m });
      });
    });
  }
  // when its source was last read: the oldest read among what it asked (an ask naming `read`). Older than a day and slack, or
  // not known, everything it says is Can't check, never old numbers drawn as now
  function fresh(m, as, now) {
    var rd = as.filter(function (a) { return isObj(a) && "read_at" in a });
    if (!rd.length) return;
    var at = rd.some(function (a) { return a.read_at === null }) ? null : rd.reduce(function (p, a) { return Math.min(p, a.read_at) }, Infinity);
    m.read = at;
    if (at === null) m.readError = rd.map(function (a) { return a.error }).filter(function (e) { return typeof e === "string" && e })[0] || null;   // the failed run's reason, on hover
    if (at !== null && now - at <= FRESH) return;
    m.old = at === null ? "unread" : "old";   // its rows stay, dimmed under the one Can't check line
    Object.keys(m.found || {}).forEach(function (k) { m.found[k] = { state: "cant", why: m.old } });
  }
  // a source's state in withReads' words: ok, idle, failed, stale, never, none; not read through: unknown
  function srcState(name, rm) {
    var r = rm && rm[name];
    if (!rm) return { name: name, state: "unknown" };
    if (!r) return { name: name, state: "none" };
    return { name: name, state: !r.ok ? "failed" : r.never ? "never" : r.stale ? "stale" : r.idle ? "idle" : "ok", at: r.at, error: r.error || null };
  }
  // one look through a source's readers for every box that names it, shared for a refresh tick: each look pages every Automation
  var SOURCES = {};
  function sourceRead(x, name, now) {
    var k = SOURCES[name];
    if (!k || now - k.t >= EVERY - 5000 || now < k.t) {
      k = SOURCES[name] = { t: now, p: typeof S.readsOf !== "function" ? Promise.resolve({ name: name, state: "unknown" })
        : Promise.resolve(S.readsOf(x.brain, [name], now)).then(function (rm) { return srcState(name, rm) }, function () { return { name: name, state: "unknown" } }) };
    }
    return k.p;
  }
  // what fresh() reads for the box's source, from the same look: idle readers ran and found nothing due, so what it shows is now
  function readAt(r, now) {
    if (r.state === "unknown") return { read_at: null, error: null };
    if (r.state === "idle" || (r.state === "ok" && typeof r.at !== "number")) return { read_at: now, error: null };
    return { read_at: typeof r.at === "number" ? r.at : null, error: r.error || null };
  }
  var GAPS = { failed: "bad", stale: "wait", never: "off", none: "off", empty: "off" };
  // a gap: the box's read has no rows because what it needs isn't there: its source has no working reader, or its kind no record
  function gapOf(m) {
    if (!m.answer || m.answer.why || !Array.isArray(m.answer.rows) || m.answer.rows.length) return null;
    if (m.src && GAPS[m.src.state] && m.src.state !== "empty") return { what: m.src.name, state: m.src.state, at: m.src.at, error: m.src.error };
    if (m.kindEmpty && m.q && text(m.q.kind) && !unsure(m)) return { what: T.plain(text(m.q.kind)), state: "empty" };
    return null;
  }
  // quiet: rows to draw, but its source stopped reading or failed: drawn dimmed, said once on top, never as now
  function quietOf(m) { return m.src && (m.src.state === "stale" || m.src.state === "failed") && m.answer && Array.isArray(m.answer.rows) && m.answer.rows.length ? m.src : null }
  function gapCard(x, b, m, g) {
    var d = el(x, "div", "shell-gap"), need = d.appendChild(el(x, "p", "shell-gap-need", fill(x.W.box_gap_needs, { what: g.what })));
    need.appendChild(el(x, "span", "shell-chip shell-tone shell-tone-" + GAPS[g.state], x.W["box_gap_" + g.state]));
    var gp = isObj(b.gap) ? b.gap : {};
    d.appendChild(el(x, "p", "shell-gap-fix", text(gp.fix) || fill(x.W["box_gap_fix_" + g.state], { error: g.error || x.MISSING })));
    if (typeof g.at === "number") d.appendChild(el(x, "p", "shell-gap-when", fill(x.W.box_gap_read, { r: ago(x, g.at, x.now()), t: clock(g.at) })));
    if (text(gp.press)) {
      var row = d.appendChild(el(x, "div", "shell-presses")), pb = row.appendChild(el(x, "button", "shell-ref-move shell-ref-move-main", text(gp.press))); pb.type = "button";
      pb.addEventListener("click", function () { var C = x.doc.defaultView && x.doc.defaultView.CustomEvent, det = { box: m.id, source: m.src ? m.src.name : null, kind: m.q ? text(m.q.kind) || null : null, state: g.state };
        if (x.doc.dispatchEvent) x.doc.dispatchEvent(typeof C === "function" ? new C("shell-gap", { detail: det }) : { type: "shell-gap", detail: det }) });
    }
    return d;
  }
  function quietLine(x, q) {
    var p = el(x, "p", "shell-quiet");
    p.appendChild(el(x, "span", "shell-chip shell-tone shell-tone-" + GAPS[q.state], x.W["box_gap_" + q.state]));
    var t = p.appendChild(el(x, "span", "")); t.appendChild(el(x, "b", "", fill(x.W.box_quiet, { what: q.name })));
    t.appendChild(x.doc.createTextNode(" " + (typeof q.at === "number" ? fill(x.W.box_quiet_from, { r: ago(x, q.at, x.now()), t: clock(q.at) }) : x.W.box_quiet_never)));
    if (q.state === "failed" && q.error) p.setAttribute("title", q.error);
    return p;
  }
  // ── a number opens the records it counted, under its box (the Statements' “behind” list) ──
  var CUR = null;   // the box being painted: {st, again, reg, n}; numbers register their rows by their place while it paints
  function press(x, shown, rows, label, tag) {
    if (!CUR || !Array.isArray(rows)) return el(x, tag || "span", "", shown);
    var key = "n" + ++CUR.n, b = el(x, "button", "shell-num-press", shown), st = CUR.st, again = CUR.again; b.type = "button";
    CUR.reg[key] = { label: String(label || "") || x.L.all, rows: rows };
    b.setAttribute("aria-expanded", st.behind === key ? "true" : "false");
    b.addEventListener("click", function () { st.behind = st.behind === key ? null : key; st.behindAll = false; again() });
    if (!tag) return b;
    var w = el(x, tag, ""); w.appendChild(b); return w;
  }
  function counted(x, r, st, again) {
    var d = el(x, "div", "shell-behind");
    d.appendChild(el(x, "p", "shell-behind-label", fill(x.W.box_behind, { n: num(r.rows.length), label: r.label })));
    var ls = d.appendChild(el(x, "div", "shell-behind-rows")), most = st.behindAll ? r.rows.length : 24;
    r.rows.slice(0, most).forEach(function (row) { ls.appendChild(T.link(x, row.id, T.nameOf(x, row), "shell-behind-row")) });
    if (r.rows.length > most) { var mb = ls.appendChild(el(x, "button", "shell-behind-more", fill(x.W.box_more, { n: num(r.rows.length - most) }))); mb.type = "button"; mb.addEventListener("click", function () { st.behindAll = true; again() }) }
    return d;
  }
  function ago(x, ms, now) {
    var d = Math.max(0, now - ms);
    return d < 6e4 ? x.W.box_ago_now : d < 36e5 ? fill(x.W.box_ago_m, { n: Math.floor(d / 6e4) }) : d < DAY ? fill(x.W.box_ago_h, { n: Math.floor(d / 36e5) }) : fill(x.W.box_ago_d, { n: Math.floor(d / DAY) });
  }
  // the reader's own clock, as the timeline reads it
  function clock(ms) { return new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date(ms)) }
  function updated(x, m) { return m.old ? "" : m.read ? fill(x.W.box_updated, { r: ago(x, m.read, x.now()), t: clock(m.read) }) : null }
  // nothing it shows could be read again
  function lost(m) { return (!m.answer || !!m.answer.why) && (!m.says.length || m.says.every(function (s) { return m.found[s.key].state === "cant" })) && (!!m.answer || m.says.length > 0) }
  function signature(m) {   // what it drew from: drawn again only when that changed
    return JSON.stringify([m.job && [m.job.body.stage, m.job.at, m.job.body.next], m.src, m.kindEmpty, m.box, m.gone, m.idle, m.last, m.read, m.old, m.readError, m.redone, m.facts, m.says, m.answer && (m.answer.why || m.answer.rows.map(function (r) { return [r.id, r.body] })),
      Object.keys(m.found || {}).map(function (k) { return [k, m.found[k].state, m.found[k].why, m.found[k].counts] })]);
  }

  // ── draw ──
  function box(x, id, opt) {
    opt = opt || {};
    var e = el(x, "section", "shell-box"), st = KEPT[id] || (KEPT[id] = { preset: 0, seen: [] }), turn = 0;
    st.quiet = !!opt.quiet;   // its page already says it hasn't been looked at
    e.setAttribute("data-box", id);
    function again() { if (st.model) paint(x, e, st.model, st, again, go) }
    function go() {   // read again; what is drawn stays until the answer is in
      var mine = ++turn; if (st.model && e.classList) e.classList.add("shell-busy");
      return read(x, id, st).then(null, function () { return st.model && !st.model.failed ? Object.assign({}, st.model, { answer: st.model.answer && { why: "refused" }, found: allCant(st.model.says) }) : { failed: true, id: id } }).then(function (m) {
        if (mine !== turn) return e;
        if (e.classList) e.classList.remove("shell-busy");
        var sig = signature(Object.assign({ box: null, says: [] }, m)) + st.preset;
        st.model = m; st.checked = x.now();
        if (e.shellSig !== sig) { e.shellSig = sig; again() }
        return e;
      });
    }
    var wait = null;
    if (st.model) again(); else {   // while it reads: skeleton lines and the words saying so
      wait = e.appendChild(el(x, "div", "shell-box-wait")); wait.setAttribute("aria-busy", "true"); wait.setAttribute("aria-label", x.L.loading);
      ["72%", "54%", "63%"].forEach(function (w0) { var ln = wait.appendChild(el(x, "i", "shell-box-wait-line")); ln.setAttribute("aria-hidden", "true"); if (ln.style) ln.style.width = w0 });
      if (x.W.box_reading) wait.appendChild(el(x, "span", "shell-box-wait-say", x.W.box_reading));
      if (opt.name) e.insertBefore && e.insertBefore(el(x, "h3", "shell-box-title", opt.name), wait) }
    e.shellReady = go();
    follow(x, e, go);
    looked(x, e, function () {   // seen: a box not looked at for long is checked again, and its person's look is written once a day
      var m = st.model; if (!m || !m.box || m.box.stage !== "live") return;
      if (m.idle && !st.woke) { st.woke = true; st.checking = true; again(); go().then(function () { st.checking = false; again() }) }
      var now = x.now();
      if (m.since !== null && now - m.since <= DAY) return;
      x.brain.write([{ op: "edit", id: id, rev: m.rev, patch: [{ path: ["seen_on"], set: new Date(now).toISOString().slice(0, 10) }] }]).then(function () {}, refused);   // the same write as the saw_box tool's
    });
    return e;
  }
  // a clash (someone wrote the box first) is no matter: it was written today. Anything else is said once, for whoever looks
  var SAID = false;
  function refused(err) { if (err && err.stale || SAID || typeof console === "undefined") return; SAID = true; console.warn("shell boxes: a look was not written:", err && err.message) }
  // a box is looked at once it has been two seconds in view, the tab in front, and its person has scrolled, pressed or typed
  var ACTED = typeof WeakMap === "function" ? new WeakMap() : null;
  function looked(x, e, f) {
    var w = x.doc.defaultView; if (!w || typeof w.IntersectionObserver !== "function" || !ACTED) return;
    var p = ACTED.get(x.doc);
    if (!p) {
      p = { acted: false, wait: [] }; ACTED.set(x.doc, p);
      var go = function (act) { if (act) p.acted = true; p.wait.slice().forEach(function (g) { g() }) };
      ["scroll", "keydown", "pointerdown"].forEach(function (k) { w.addEventListener(k, function () { go(true) }, { capture: true, passive: true }) });
      w.addEventListener("focus", function () { go(false) });
      if (x.doc.addEventListener) x.doc.addEventListener("visibilitychange", function () { go(false) });
    }
    var long = false, t = null, done = false;
    function front() { return !x.doc.hidden && (typeof x.doc.hasFocus !== "function" || x.doc.hasFocus()) }
    function fire() {
      if (done || !long || !p.acted || !front()) return;
      done = true; io.disconnect(); p.wait.splice(p.wait.indexOf(fire), 1); f();
    }
    var io = new w.IntersectionObserver(function (es) {
      var en = es[es.length - 1], h = w.innerHeight || 0, vis = en.isIntersecting && (en.intersectionRatio >= 0.5 || (en.intersectionRect && en.intersectionRect.height >= h / 2));
      if (!e.isConnected) { done = true; io.disconnect(); return }
      if (vis && t === null && !long) t = w.setTimeout(function () { t = null; long = true; fire() }, LOOK);
      else if (!vis) { if (t !== null) w.clearTimeout(t); t = null; long = false }
    }, { threshold: [0, 0.25, 0.5, 0.75, 1] });
    io.observe(e); p.wait.push(fire);
  }
  function allCant(says) { var o = {}; list(says).forEach(function (s) { o[s.key] = { state: "cant", why: "refused", counts: {}, rows: {} } }); return o }
  // a box is read again by itself while its page is looked at, so its numbers and its sentences stay true
  function follow(x, e, go) {
    var w = x.doc.defaultView; if (!w || typeof w.setInterval !== "function") return;
    var t = w.setInterval(function () {
      if (!e.isConnected) w.clearInterval(t); else if (!x.doc.hidden) go();
    }, EVERY);
  }

  // a view sets how the rows are drawn (every, graph, by, split, values, columns, draw, link, share), never what is asked
  var VIEWABLE = ["every", "graph", "by", "split", "values", "columns", "draw", "link", "share"];
  function viewed(box, i) {
    var v = list(box.views).filter(function (v) { return isObj(v) && text(v.label) && isObj(v.set) })[i || 0]; if (!v) return box;
    var out = Object.assign({}, box); VIEWABLE.forEach(function (k) { if (Object.prototype.hasOwnProperty.call(v.set, k)) out[k] = v.set[k] }); return out;
  }
  function paint(x, e, m, st, again, go) {
    var held = x.doc.activeElement && e.contains && e.contains(x.doc.activeElement) ? spot(e, x.doc.activeElement) : -1;
    while (e.firstChild) e.removeChild(e.firstChild);
    CUR = null;
    if (m.failed || m.gone) { e.hidden = !!m.gone; e.appendChild(T.cant(x, "refused")); return }
    var b = viewed(m.box, st.view); e.hidden = b.stage === "removed";
    var head = e.appendChild(el(x, "div", "shell-box-head")), words = head.appendChild(el(x, "div", "shell-box-words"));
    var h = words.appendChild(el(x, "h3", "shell-box-title")); h.appendChild(el(x, "span", "shell-box-name", text(b.name) || x.MISSING));
    if (text(b.why)) words.appendChild(el(x, "p", "shell-box-why", text(b.why)));
    if (b.stage === "building") { e.appendChild(el(x, "p", "shell-box-building", jobSay(x, m.job))); return }
    if (st.checking) { e.appendChild(el(x, "p", "shell-box-checking", x.W.box_checking)); return }
    if (m.idle && !st.woke) { if (!st.quiet) e.appendChild(el(x, "p", "shell-box-unused", fill(x.W.box_unused, { d: x.day(new Date(m.since).toISOString()) }))); e.appendChild(el(x, "p", "shell-box-wakes", x.W.box_wakes)); return }
    var ps = list(b.presets).filter(isObj);
    if (ps.length > 1 && m.answer) {
      var seg = head.appendChild(el(x, "div", "shell-seg shell-box-presets")); seg.setAttribute("role", "group"); seg.setAttribute("aria-label", text(b.name));
      ps.forEach(function (p, i) {
        var pb = seg.appendChild(el(x, "button", "shell-seg-b" + (i === st.preset ? " shell-seg-on" : ""), text(p.label))); pb.type = "button";
        pb.setAttribute("aria-pressed", i === st.preset ? "true" : "false");
        pb.addEventListener("click", function () { if (st.preset !== i) { st.preset = i; again(); go() } });
      });
    }
    var vs = list(m.box.views).filter(function (v) { return isObj(v) && text(v.label) && isObj(v.set) });
    if (vs.length > 1 && m.answer) {   // views: the same rows drawn another way; a press redraws, it never reads again
      var vseg = head.appendChild(el(x, "div", "shell-seg shell-box-views")); vseg.setAttribute("role", "group"); vseg.setAttribute("aria-label", text(b.name));
      vs.forEach(function (v, i) {
        var on = i === (st.view || 0), vb = vseg.appendChild(el(x, "button", "shell-seg-b" + (on ? " shell-seg-on" : ""), text(v.label))); vb.type = "button";
        vb.setAttribute("aria-pressed", on ? "true" : "false");
        vb.addEventListener("click", function () { if ((st.view || 0) !== i) { st.view = i; again() } });
      });
    }
    var gp0 = gapOf(m); if (gp0) { e.appendChild(gapCard(x, b, m, gp0)); return }   // nothing to draw yet: what it needs, and what fixes it
    var qt = quietOf(m); if (qt) e.appendChild(quietLine(x, qt));
    var ws = shapes(b), said = false, up = updated(x, m);
    CUR = { st: st, again: again, reg: {}, n: 0 };
    try { drawParts() } finally { var reg = CUR.reg; CUR = null }   // a part that throws never leaves its box's press behind
    if (st.behind && reg[st.behind]) e.appendChild(counted(x, reg[st.behind], st, again)); else st.behind = null;
    after();
    function drawParts() {
    if (!qt && m.old && shapes(b)[0] !== "figure") { var cantEl = e.appendChild(T.cant(x, m.old)); if (m.readError) cantEl.setAttribute("title", m.readError) }   // too old to say, or not known: said once, under its title; a figure first says it in its place
    if (!ws.length) e.appendChild(T.cant(x, "bad"));
    ws.forEach(function (w, i) {   // each shape a part, in order; the sentences are drawn where explanation stands, else after the parts
      var last = i === ws.length - 1, part = e.appendChild(el(x, "div", "shell-box-part" + (SHAPES[w] ? " shell-box-part-" + w : ""))); part.setAttribute("data-shape", typeof w === "string" ? w : "");
      if (!SHAPES[w]) { part.appendChild(T.cant(x, "bad")); return }
      if (w === "explanation") { if (m.says.length && !said) { said = true; part.appendChild(T.draw(x, m.says, m.found, st, again, m.redone, up)) } else if (!m.says.length) part.appendChild(T.cant(x, "bad")); return }
      if (!m.answer) return;
      if (w === "figure") { part.appendChild(figure(x, b, m, st, last && !m.says.length)); return }
      var body = part.appendChild(el(x, "div", "shell-box-body" + (m.old || qt ? " shell-box-dim" : "")));
      if (m.answer.why) { if (!m.old) body.appendChild(T.cant(x, m.answer.why)); return }
      if (!m.answer.rows.length) { body.appendChild(unsure(m) ? T.cant(x, unsure(m)) : el(x, "p", "shell-empty", x.W.box_why_empty)); return }
      var sc = scale(m.answer.rows, b, st.seen), d = w === "table" ? table(x, b, m.answer.rows, sc, st, again, m) : w === "graph" ? graph(x, b, m, sc, st, again)
        : w === "cards" ? cards(x, b, m.answer.rows, st, again) : w === "triage" ? triage(x, b, m, st, again) : w === "funnel" ? funnel(x, b, m, st, again) : balance(x, b, m.answer.rows);
      body.appendChild(d || T.cant(x, "bad"));
    });
    }
    function after() {
    if (m.says.length && !said) e.appendChild(T.draw(x, m.says, m.found, st, again, m.redone, up));
    if (!m.says.length && up && ws[ws.length - 1] !== "figure" && ws.indexOf("explanation") < 0) e.appendChild(el(x, "p", "shell-box-updated", up));   // once a box, under its last part
    if (st.woke && lost(m)) e.appendChild(el(x, "p", "shell-box-unused", fill(x.W.box_recheck_cant, { d: m.last ? x.day(new Date(m.last).toISOString()) : x.MISSING })));
    else if (st.woke && m.says.some(function (s) { return m.found[s.key].state === "false" })) e.appendChild(el(x, "p", "shell-box-unused", x.W.box_rewrite));
    // true sentences over rows that show a red status are not “All true”: the verdict says how many fail
    if (typeof e.querySelectorAll === "function" && x.W.box_failing) {
      var badN = e.querySelectorAll(".shell-box-part .shell-chip.shell-tone-bad").length, v0 = badN ? e.querySelector(".shell-says-state.shell-says-good") : null;
      if (v0) { v0.textContent = fill(x.W.box_failing, { n: badN }); v0.className = "shell-says-state shell-says-bad" }
    }
    if (held >= 0) { var f = e.querySelectorAll("button, a[href], [tabindex]")[held]; if (f) f.focus() }   // a press keeps its place
    }
  }
  // ── figure: one big number, counted from the rows, with its idea beside it ──
  // “Can't check” stands in for it at the same size, its reason under it; the idea's press is then not pressable
  function figure(x, b, m, st, sayUp) {
    var d = drawOf(b, "figure"), f = el(x, "div", "shell-fig"), main = f.appendChild(el(x, "div", "shell-fig-main"));
    var why = m.old || m.answer.why || (!m.answer.rows.length && unsure(m)) || null, rows = why ? [] : m.answer.rows, counts = { all: rows.length };
    if (text(d.value)) counts["sum:" + text(d.value)] = rows.reduce(function (s, r) { var v = +pick(r.body, text(d.value)); return s + (isFinite(v) ? v : 0) }, 0);
    var say = function (t) { var gap = false, o = String(t).replace(/\{([a-z_:]+)\}/gi, function (k, n) { if (typeof counts[n] === "number") return num(counts[n]); gap = true; return k }); return gap ? null : o };
    if (why) { main.appendChild(el(x, "div", "shell-fig-n shell-fig-cant", x.W.box_cant)); main.appendChild(el(x, "p", "shell-fig-why", x.W["box_why_" + why] || x.W.box_why_bad)) }
    else {
      main.appendChild(el(x, "div", "shell-fig-n")).appendChild(press(x, num(rows.length), rows, text(d.label) || text(b.name) || x.L.all));
      if (text(d.label)) main.appendChild(el(x, "p", "shell-fig-label", text(d.label)));
      if (text(d.also) && say(d.also)) main.appendChild(el(x, "p", "shell-fig-also", say(d.also)));
    }
    var up = sayUp === false ? null : updated(x, m); if (up) main.appendChild(el(x, "p", "shell-box-updated", up));
    if (m.idea && !has(b, "triage")) {   // with a triage beside it, its press is the triage's. Pressed, the idea opens where it says exactly what it will do
      var s = m.idea.body, p = f.appendChild(el(x, "div", "shell-fig-idea")), plain = text(s.plain) && say(s.plain) || text(s.why) && say(s.why);
      if (plain) p.appendChild(el(x, "p", "shell-fig-plain", plain));
      var row = p.appendChild(el(x, "div", "shell-presses")), go = function (what) { return function () { x.doc.dispatchEvent && x.doc.dispatchEvent(ideaEvent(x, m.idea.id, what)) } };
      var b1 = row.appendChild(el(x, "button", "shell-ref-move shell-ref-move-main", why ? x.W.fig_cant_who : text(s.press) && say(s.press) || x.W.next_look)); b1.type = "button";
      if (why) b1.disabled = true; else b1.addEventListener("click", go("open"));
      var b2 = row.appendChild(el(x, "button", "shell-ref-move shell-ref-move-quiet", x.W.fig_not_now)); b2.type = "button"; b2.addEventListener("click", go("not_now"));
      p.appendChild(el(x, "p", "shell-fig-note", x.W.fig_nothing_sent));
    }
    return f;
  }
  function ideaEvent(x, id, what) {
    var C = x.doc.defaultView && x.doc.defaultView.CustomEvent;
    if (typeof C === "function") return new C("shell-idea", { detail: { id: id, what: what } });
    return { type: "shell-idea", detail: { id: id, what: what } };
  }

  // no rows, and no sentence of it can be checked: its records may be nowhere, so it isn't drawn as none
  function unsure(m) { return m.says.length && m.says.every(function (s) { return m.found[s.key].state === "cant" }) ? m.found[m.says[0].key].why || "bad" : null }
  function spot(e, a) { return Array.prototype.indexOf.call(e.querySelectorAll("button, a[href], [tabindex]"), a) }

  // ── the marks ──
  // one hint at a time, beside what it is about: on hover and on focus, as text
  function hint(x, mark, value, label) {
    mark.setAttribute("aria-label", label + (value ? ": " + value : ""));
    var tip = null;
    function off() { if (tip && tip.parentNode) tip.parentNode.removeChild(tip); tip = null }
    function on() {
      off(); if (!x.doc.body || !mark.getBoundingClientRect || !x.doc.defaultView) return;
      tip = el(x, "div", "shell-tip"); tip.setAttribute("aria-hidden", "true");
      if (value) tip.appendChild(el(x, "b", "", value)); tip.appendChild(el(x, "span", "", label));
      x.doc.body.appendChild(tip);
      var r = mark.getBoundingClientRect(), t = tip.getBoundingClientRect(), w = x.doc.documentElement.clientWidth;
      tip.style.left = Math.max(8, Math.min(w - t.width - 8, r.left + r.width / 2 - t.width / 2)) + "px";
      tip.style.top = (r.top - t.height - 8 < 4 ? r.bottom + 8 : r.top - t.height - 8) + "px";
      if (x.doc.defaultView.addEventListener) x.doc.defaultView.addEventListener("scroll", off, { once: true, capture: true });
      var gone = x.doc.defaultView.setInterval(function () { if (!tip) x.doc.defaultView.clearInterval(gone); else if (!mark.isConnected) { off(); x.doc.defaultView.clearInterval(gone) } }, 500);
    }
    mark.addEventListener("pointerenter", on); mark.addEventListener("pointerleave", off);
    mark.addEventListener("focus", on); mark.addEventListener("blur", off);
    return mark;
  }
  function legend(x, sc) {
    var ul = el(x, "ul", "shell-legend");
    sc.forEach(function (v) { var li = ul.appendChild(el(x, "li", "")); li.appendChild(el(x, "i", "shell-key-dot " + v.cls)).setAttribute("aria-hidden", "true"); li.appendChild(el(x, "span", "", v.label || x.MISSING)) });
    return ul;
  }
  function listed(x, ps) { return ps.map(function (p) { return num(p.n) + " " + (p.v.label || x.MISSING) }).join(", ") }
  function groupName(x, g, box) {   // a group's word, opening its record when its rows say which it is
    var label = named(box, g.key) || word(g.key) || x.MISSING, to = box.link && g.rows.map(function (r) { return text(pick(r.body, box.link)) }).filter(Boolean)[0];
    return to ? T.link(x, to, label, "shell-group-link") : el(x, "span", "", label);
  }
  function named(box, v) { var m = list(box.values).filter(function (w) { return text(w.value) === v })[0]; return m ? text(m.label) : "" }
  function groupWord(x, g, box) { return groupName(x, g, box).textContent }
  function squares(x, rows, box, sc) {   // one square a record, oldest first, each opening its record
    var f = box.split || box.by, t = isObj(box.ask) && box.ask.time, w = el(x, "span", "shell-squares"), by = {};
    sc.forEach(function (v) { by[v.key] = v });
    rows.slice().sort(function (a, b) { return String(t ? a.body[t] : a.id) < String(t ? b.body[t] : b.id) ? -1 : 1 }).slice(-60).forEach(function (r) {
      var v = by[text(pick(r.body, f))], h = x.href(r.id), a = w.appendChild(el(x, h ? "a" : "i", "shell-square " + (v ? v.cls : "shell-tone-1")));
      if (h) a.setAttribute("href", h);
      hint(x, a, v ? v.label || x.MISSING : T.nameOf(x, r), (t && x.full(r.body[t])) || T.nameOf(x, r));
    });
    if (rows.length > 60) w.appendChild(el(x, "span", "shell-squares-more", fill(x.W.box_more, { n: num(rows.length - 60) })));
    return w;
  }
  function rest(x, e, n, st, again) {
    if (n <= 0) return;
    var b = e.appendChild(el(x, "button", "shell-box-all", x.L.show_all)); b.type = "button";
    b.addEventListener("click", function () { st.all = true; again() });
  }

  // a status cell: the first rule whose where its rows all meet names it, its label with its tone's dot; none met, the missing mark
  function status(x, rules, rows, m) {
    var now = x.now(), rs = list(rules).filter(function (u) { return isObj(u) && text(u.label) && isObj(u.where) });
    var ks = [].concat.apply([], rs.map(function (u) { return factKeys(u.where) }));
    if (ks.length && (!m || m.facts === false)) return el(x, "span", "", x.W.box_cant);   // its facts couldn't be read: never a guess
    var r = rs.filter(function (u) { return rows.length && rows.every(function (w) { return S.meets(withFacts(m, w, ks), u.where, now) }) })[0];
    return r ? el(x, "span", "shell-chip shell-tone" + (TONES[r.tone] ? " shell-tone-" + r.tone : ""), text(r.label)) : el(x, "span", "", x.MISSING);
  }

  // ── a table: the rows themselves, or a line for each group ──
  function table(x, box, rows, sc, st, again, m) {
    var cols = list(box.columns).map(function (c) { return typeof c === "string" ? { label: T.plain(c), field: c } : c }).filter(function (c) { return isObj(c) && text(c.label) });
    var gs = box.by ? groups(rows, box) : null, lines = gs || rows.map(function (r) { return { key: "", rows: [r] } }), t = isObj(box.ask) && box.ask.time;
    if (!gs && t) lines.sort(function (a, b) { return String(a.rows[0].body[t]) < String(b.rows[0].body[t]) ? 1 : -1 });
    if (!gs && !cols.length) return null;
    var w = el(x, "div", "shell-box-scroll"), tb = w.appendChild(el(x, "table", "shell-box-table")), hr = tb.appendChild(el(x, "thead", "")).appendChild(el(x, "tr", ""));
    if (gs) hr.appendChild(el(x, "th", "", T.plain(box.by)));
    if (gs && !cols.length) cols = [{ label: x.L.count, count: {} }];
    function isNum(c) { return "count" in c || "share" in c }
    cols.forEach(function (c) { hr.appendChild(el(x, "th", isNum(c) ? "shell-num" : "", text(c.label))) });
    var most = st.all ? lines.length : ROWS, body = tb.appendChild(el(x, "tbody", ""));
    lines.slice(0, most).forEach(function (g) {
      var tr = body.appendChild(el(x, "tr", ""));
      if (gs) tr.appendChild(el(x, "th", "shell-box-first")).appendChild(groupName(x, g, box));
      cols.forEach(function (c, i) {
        var td = tr.appendChild(el(x, "td", isNum(c) ? "shell-num" : c.field && !("fact" in c) && c.field === t ? "shell-box-time" : !gs && !i ? "shell-box-first" : "")); td.setAttribute("data-label", text(c.label));
        if ("status" in c) td.appendChild(status(x, c.status, g.rows, m));
        else if ("squares" in c) td.appendChild(squares(x, g.rows, box, sc));
        else if ("count" in c || "share" in c) {
          var cond = "count" in c ? c.count : c.share || {}, hit = isObj(cond) && Object.keys(cond).length ? g.rows.filter(function (r) { return S.meets(r.body, cond) }) : g.rows;
          var tx = "share" in c ? pct(hit.length, g.rows.length) : hit !== g.rows ? fill(x.W.box_of, { n: num(hit.length), m: num(g.rows.length) }) : num(g.rows.length);
          td.appendChild(press(x, tx, hit, (gs ? (named(box, g.key) || word(g.key) || x.MISSING) + " \u00b7 " : "") + text(c.label)));
        }
        else {
          // a fact column draws its picked fact's field; open (a row path) or open_field (the fact's) makes the cell a link
          var isFact = "fact" in c, fact = isFact ? factOf(m, c, g.rows) : null;
          if (fact === false) { td.textContent = x.W.box_cant; return }
          var vs = isFact ? [fact ? text(pick(fact.body, c.field)) : ""] : g.rows.map(function (r) { return text(pick(r.body, c.field)) }), same = vs.every(function (v) { return v === vs[0] }), v = same ? vs[0] : "";
          var to = isFact ? fact && text(c.open_field) && text(pick(fact.body, c.open_field)) : text(c.open) && g.rows.map(function (r) { return text(pick(r.body, c.open)) }).filter(Boolean)[0];
          var into = to ? td.appendChild(T.link(x, to, "", "shell-group-link")) : td;
          var known = !isFact && c.field === (box.split || box.by) && sc.filter(function (s) { return s.key === v })[0];
          if (known && v) { into.appendChild(el(x, "i", "shell-key-dot " + known.cls)).setAttribute("aria-hidden", "true"); into.appendChild(el(x, "span", "", known.label)) }
          else if (!gs && !i && !to && !isFact) td.appendChild(T.link(x, (box.link && text(pick(g.rows[0].body, box.link))) || g.rows[0].id, v || T.nameOf(x, g.rows[0]), "shell-group-link"));   // link: the record a row's name opens, else the row
          else if (c.as === "ago" && v && x.full(v) && !isNaN(Date.parse(v))) { into.appendChild(el(x, "span", "", ago(x, Date.parse(v), x.now()))); into.appendChild(el(x, "span", "shell-box-sub", x.full(v))) }
          else into.textContent = v && x.full(v) ? (x.day(v) === x.day(new Date(x.now()).toISOString()) ? x.time(Date.parse(v)) : x.full(v)) : named(box, v) || word(v) || x.MISSING;
          if (c.sub && !gs && !isFact) {   // a quiet second line: never a dash, and not when it says the usual (sub_unless)
            var sv = text(pick(g.rows[0].body, c.sub));
            if (sv && !(c.sub_unless !== undefined && String(c.sub_unless) === sv)) td.appendChild(el(x, "span", "shell-box-sub", named(box, sv) || word(sv) || sv));
          }
        }
      });
    });
    rest(x, w, lines.length - most, st, again);
    return w;
  }

  // ── cards: one card a record, its name and a second line, a number, and its series as a line ──
  // draw.cards: {sub, value, unit, series}; series is a field holding a list of numbers, oldest first
  function series(r, d) { var v = text(d.series) && pick(r.body, text(d.series)); return Array.isArray(v) ? v.map(Number).filter(isFinite) : [] }
  function spark(x, v) {
    var svg = x.doc.createElementNS(NS, "svg"), W2 = 110, H2 = 36, mx = Math.max.apply(null, v.concat([1])), dx = W2 / Math.max(1, v.length - 1);
    svg.setAttribute("viewBox", "0 0 " + W2 + " " + H2); svg.setAttribute("class", "shell-spark"); svg.setAttribute("aria-hidden", "true");
    var pts = v.map(function (y, i) { return (i * dx).toFixed(1) + "," + (H2 - 3 - y / mx * (H2 - 8)).toFixed(1) }), l = svg.appendChild(x.doc.createElementNS(NS, "polyline"));
    l.setAttribute("points", pts.join(" ")); var c = svg.appendChild(x.doc.createElementNS(NS, "circle")), e = (pts[pts.length - 1] || "0,0").split(",");
    c.setAttribute("cx", e[0]); c.setAttribute("cy", e[1]); c.setAttribute("r", "3.5");
    return svg;
  }
  function who(x, b, r, d) {
    var w = el(x, "div", "shell-who"), t = w.appendChild(el(x, "div", "shell-who-t"));
    t.appendChild(T.link(x, (b.link && text(pick(r.body, b.link))) || r.id, T.nameOf(x, r), "shell-group-link"));
    var sv = text(d.sub) && text(pick(r.body, text(d.sub))); if (sv) t.appendChild(el(x, "span", "shell-box-sub", named(b, sv) || word(sv)));   // a stored word reads as one: first_part, First part
    return w;
  }
  function cards(x, b, rows, st, again) {
    var d = drawOf(b, "cards"), w = el(x, "div", "shell-cards"), most = st.all ? rows.length : 6;
    rows.slice(0, most).forEach(function (r) {
      var c = w.appendChild(el(x, "div", "shell-card")); c.appendChild(who(x, b, r, d));
      var n = c.appendChild(el(x, "div", "shell-card-num")), vf = text(d.value);
      if (vf && isFinite(+pick(r.body, vf))) { var v = n.appendChild(el(x, "span", "shell-card-v", num(+pick(r.body, vf)))); if (text(d.unit)) v.appendChild(el(x, "small", "", text(d.unit))) }
      var sr = series(r, d); if (sr.length > 1) n.appendChild(spark(x, sr));
    });
    rest(x, w, rows.length - most, st, again);
    return w;
  }

  // ── triage: a row a record to pick, its series as a strip, and one press for those picked ──
  // draw.triage: {sub, value, series, status, when, press}; press says {n}, the count picked. Pressed, the page is told which
  function triage(x, b, m, st, again) {
    var d = drawOf(b, "triage"), rows = m.answer.rows, most = st.all ? rows.length : ROWS, chosen = st.pick || (st.pick = {}), w = el(x, "div", "shell-triage");
    // Select all sits in the action row with the press it feeds
    var all = el(x, "button", "shell-ref-move shell-ref-move-quiet shell-triage-all", fill(x.W.box_pick_all, { n: num(rows.length) })); all.type = "button";
    all.addEventListener("click", function () { rows.forEach(function (r) { chosen[r.id] = true }); again() });
    var list0 = w.appendChild(el(x, "div", "shell-triage-rows"));
    rows.slice(0, most).forEach(function (r) {
      var row = list0.appendChild(el(x, "label", "shell-triage-row" + (chosen[r.id] ? " shell-triage-on" : ""))), cb = row.appendChild(el(x, "input", ""));
      cb.type = "checkbox"; cb.checked = !!chosen[r.id]; cb.addEventListener("change", function () { chosen[r.id] = !!cb.checked; if (!cb.checked) delete chosen[r.id]; again() });
      row.appendChild(who(x, b, r, d));
      var sr = series(r, d), strip = row.appendChild(el(x, "span", "shell-triage-trend")), mx = Math.max.apply(null, sr.concat([1]));
      sr.forEach(function (v) { var i = strip.appendChild(el(x, "i", v ? "" : "shell-triage-trend-z")); i.style.height = (v ? Math.max(12, 100 * v / mx) : 12) + "%" });
      var sv = text(d.status) && text(pick(r.body, text(d.status))), kn = sv && scale([r], b, []).filter(function (k) { return k.key === sv })[0], tg = row.appendChild(el(x, "span", "shell-triage-status"));
      if (sv) { tg.appendChild(el(x, "i", "shell-key-dot " + (kn ? kn.cls : "shell-tone-1"))).setAttribute("aria-hidden", "true"); tg.appendChild(el(x, "span", "", named(b, sv) || word(sv))) }
      row.appendChild(el(x, "span", "shell-num", text(d.value) && isFinite(+pick(r.body, text(d.value))) ? num(+pick(r.body, text(d.value))) : ""));
      var wv = text(d.when) && text(pick(r.body, text(d.when))), wh = row.appendChild(el(x, "span", "shell-triage-when"));
      if (wv && !isNaN(Date.parse(wv))) { wh.appendChild(el(x, "span", "", ago(x, Date.parse(wv), x.now()))); wh.appendChild(el(x, "span", "shell-box-sub", x.full(wv) || "")) }
    });
    var ids = rows.filter(function (r) { return chosen[r.id] }).map(function (r) { return r.id }), act = w.appendChild(el(x, "div", "shell-triage-act"));
    rest(x, act, rows.length - most, st, again);   // Show all opens the action row, never a row of its own
    act.appendChild(el(x, "span", "shell-fig-note", x.W.fig_nothing_sent));
    all.disabled = ids.length === rows.length;   // every row picked: nothing left to select
    act.appendChild(all);
    var go = act.appendChild(el(x, "button", "shell-ref-move shell-ref-move-main", text(d.press) ? fill(text(d.press), { n: num(ids.length) }) : fill(x.W.box_picked, { n: num(ids.length) }))); go.type = "button";
    go.disabled = !ids.length || !!m.old;
    go.addEventListener("click", function () { var C = x.doc.defaultView && x.doc.defaultView.CustomEvent, det = { box: m.id, ids: ids, idea: m.idea ? m.idea.id : null };
      if (x.doc.dispatchEvent) x.doc.dispatchEvent(typeof C === "function" ? new C("shell-pick", { detail: det }) : { type: "shell-pick", detail: det }) });
    return w;
  }

  // ── balance: two counts of the box's rows on one axis ──
  // draw.balance: {left: {label, where}, right: {label, where}}; where is a condition on a row, as in counts
  function balance(x, b, rows) {
    var d = drawOf(b, "balance"), sides = [d.left, d.right];
    if (!sides.every(function (s) { return isObj(s) && text(s.label) && isObj(s.where) })) return null;
    var n = sides.map(function (s) { return met(rows, s.where) }), mx = Math.max(1, n[0], n[1]), w = el(x, "div", "shell-balance");
    sides.forEach(function (s, i) {
      var h = w.appendChild(el(x, "div", "shell-balance-side shell-balance-" + (i ? "right" : "left"))), bar = el(x, "span", "shell-balance-bar"), v = el(x, "span", "shell-balance-v"), k = el(x, "span", "shell-balance-k", text(s.label));
      v.appendChild(press(x, num(n[i]), rows.filter(function (r) { return S.meets(r.body, s.where) }), text(s.label)));
      bar.style.width = (55 * n[i] / mx) + "%";
      (i ? [bar, v, k] : [k, v, bar]).forEach(function (c) { h.appendChild(c) });
    });
    return w;
  }

  // ── funnel: stages in order, each one's count, the drop between them, amber where most drop out ──
  // draw.funnel: {stages: [{label, where?} | {label, missing}], drops?: [{label, press?}], compare?: "before", hours?}. A stage counts
  // the rows that meet its where and every one before it; a stage with missing has no source yet: Can't check, no number, no drop
  // into or out of it. drops name each gap, a press beside it only tells the page (shell-drop)
  function steps(rows, stages) { return stepRows(rows, stages).map(function (r) { return r ? r.length : null }) }
  function stepRows(rows, stages) {
    var ok = rows;
    return stages.map(function (s) { if (text(s.missing)) return null; if (isObj(s.where)) ok = ok.filter(function (r) { return S.meets(r.body, s.where) }); return ok });
  }
  function funnel(x, b, m, st, again) {
    var d = drawOf(b, "funnel"), stages = list(d.stages).filter(function (s) { return isObj(s) && text(s.label) }).slice(0, 6), drops = list(d.drops);
    if (stages.length < 2 || stages.length !== list(d.stages).length) return null;
    // hours: the funnel counts only the newest hours of the box's rows, and the same hours just before them from the same read
    var fh = Number(d.hours) > 0 && m.q && m.q.time ? Number(d.hours) : 0, rs = m.answer.rows, bs0 = m.before, now0 = x.now();
    if (fh) {
      var at0 = function (r) { return S.when(r.body[m.q.time]) };
      rs = rs.filter(function (r) { var t0 = at0(r); return t0 !== null && t0 > now0 - fh * 36e5 });
      bs0 = d.compare === "before" ? m.answer.rows.filter(function (r) { var t0 = at0(r); return t0 !== null && t0 <= now0 - fh * 36e5 && t0 > now0 - 2 * fh * 36e5 }) : null;
    }
    var sr = stepRows(rs, stages), n = sr.map(function (r) { return r ? r.length : null }), was = bs0 ? steps(bs0, stages) : null, share = st.share === true, w = el(x, "div", "shell-funnel");
    var hrs = fh || (m.q && m.q.hours), wasW = hrs >= 672 && hrs <= 744 ? x.W.box_was_month : hrs === 168 ? x.W.box_was_week : x.W.box_was;
    var seg = w.appendChild(el(x, "div", "shell-seg shell-funnel-as")); seg.setAttribute("role", "group"); seg.setAttribute("aria-label", text(b.name));
    [[false, x.W.box_people], [true, "%"]].forEach(function (o) {
      var sb = seg.appendChild(el(x, "button", "shell-seg-b" + (share === o[0] ? " shell-seg-on" : ""), o[1])); sb.type = "button"; sb.setAttribute("aria-pressed", share === o[0] ? "true" : "false");
      sb.addEventListener("click", function () { if (st.share !== o[0]) { st.share = o[0]; again() } });
    });
    var say = function (k, of) { return k === null ? "" : share ? (of ? Math.round(100 * k / of) + "%" : x.MISSING) : num(k) };
    var b0 = 0; while (b0 < n.length - 1 && n[b0] === null) b0++;   // a first stage with no source: shares are of the next one
    // where most drop out: the gap that loses the largest share of those who reached it
    var gap = -1, worst = 0;
    for (var i = 0; i + 1 < n.length; i++) { var lost0 = n[i] && n[i + 1] !== null ? (n[i] - n[i + 1]) / n[i] : 0; if (lost0 > worst) { worst = lost0; gap = i } }
    var ol = w.appendChild(el(x, "ol", "shell-funnel-steps"));
    stages.forEach(function (s, i) {
      var li = ol.appendChild(el(x, "li", "shell-funnel-step")), k = li.appendChild(el(x, "span", "shell-funnel-k", text(s.label)));
      if (n[i] === null) { li.className += " shell-funnel-none"; li.appendChild(el(x, "span", "shell-funnel-cant", x.W.box_cant + " \u00b7 " + text(s.missing))) }
      else {
        li.appendChild(el(x, "b", "shell-funnel-n")).appendChild(press(x, say(n[i], n[b0]), sr[i], text(s.label)));   // a share of the first stage it can count
        var bar = li.appendChild(el(x, "span", "shell-funnel-bar")).appendChild(el(x, "i", "")); bar.style.width = (n[b0] ? 100 * n[i] / n[b0] : 0) + "%";
        if (was && !(share && i === b0)) li.appendChild(el(x, "span", "shell-funnel-was", fill(wasW, { n: say(was[i], was[b0]) })));
      }
      if (i + 1 < stages.length && n[i] !== null && n[i + 1] !== null) {
        var dr = isObj(drops[i]) ? drops[i] : {}, gl = ol.appendChild(el(x, "li", "shell-funnel-drop" + (i === gap ? " shell-funnel-amber" : "")));
        var inNext = {}; sr[i + 1].forEach(function (r) { inNext[r.id] = 1 });
        var gone = sr[i].filter(function (r) { return !inNext[r.id] }), gs0 = gl.appendChild(el(x, "span", ""));
        gs0.appendChild(press(x, say(n[i] - n[i + 1], n[0]), gone, text(dr.label) || text(stages[i].label) + " \u2192 " + text(stages[i + 1].label)));
        if (text(dr.label)) gs0.appendChild(x.doc.createTextNode(" " + text(dr.label)));
        if (text(dr.press)) {
          var pb = gl.appendChild(el(x, "button", "shell-ref-move shell-ref-move-quiet", text(dr.press))); pb.type = "button"; pb.disabled = !!m.old;
          (function (i0) { pb.addEventListener("click", function () { var C = x.doc.defaultView && x.doc.defaultView.CustomEvent, det = { box: m.id, gap: i0, from: text(stages[i0].label), to: text(stages[i0 + 1].label) };
            if (x.doc.dispatchEvent) x.doc.dispatchEvent(typeof C === "function" ? new C("shell-drop", { detail: det }) : { type: "shell-drop", detail: det }) }) })(i);
        }
      }
    });
    return w;
  }

  // ── a graph ──
  function graph(x, box, m, sc, st, again) {
    var rows = m.answer.rows;
    if (box.every && (box.graph === "bars" || box.graph === "stacked")) return columns(x, box, m, sc);   // every: hour, day, week or month
    if (!box.by) return null;
    var gs = groups(rows, box);
    if (!gs.length) return el(x, "p", "shell-empty", x.W.box_why_empty);
    if (box.graph === "dots") return dots(x, box, gs);
    if (["bars", "stacked", "squares"].indexOf(box.graph) < 0) return null;
    var w = el(x, "div", "shell-chart"), most = st.all ? gs.length : GROUPS, share = isObj(box.share) ? box.share : null;
    var split = box.graph !== "bars" && sc.length > 1;
    if (split) w.appendChild(legend(x, parts(rows, box, sc).map(function (p) { return p.v })));
    var top = Math.max.apply(null, gs.map(function (g) { return g.rows.length })), ul = w.appendChild(el(x, "ul", "shell-bars shell-bars-" + box.graph));
    gs.slice(0, most).forEach(function (g) {
      var li = ul.appendChild(el(x, "li", "")), n = g.rows.length, got = share ? met(g.rows, share) : 0, name = groupWord(x, g, box);
      li.appendChild(el(x, "span", "shell-bar-name")).appendChild(groupName(x, g, box));
      if (box.graph === "squares") li.appendChild(squares(x, g.rows, box, sc));
      else {
        var track = li.appendChild(el(x, "span", "shell-bar"));
        if (box.graph === "stacked") parts(g.rows, box, sc).forEach(function (p) {
          var s = track.appendChild(el(x, "i", "shell-bar-part " + p.v.cls)); s.style.flexGrow = String(p.n);
          hint(x, s, pct(p.n, n) + " · " + num(p.n), name + ", " + (p.v.label || x.MISSING)); s.setAttribute("role", "img");
        }); else {
          var v = !box.split && sc.filter(function (s0) { return s0.key === g.key })[0], f = track.appendChild(el(x, "i", "shell-bar-part " + (v ? v.cls : "shell-tone-1")));
          f.style.width = (share ? 100 * got / n : 100 * n / top) + "%"; track.className += " shell-bar-open";
          hint(x, f, share ? pct(got, n) : num(n), name); f.setAttribute("role", "img");
        }
      }
      var fig = li.appendChild(el(x, "span", "shell-bar-n"));
      fig.appendChild(el(x, "b", "")).appendChild(press(x, share ? pct(got, n) : num(n), share ? g.rows.filter(function (r) { return S.meets(r.body, share) }) : g.rows, name));
      if (share) fig.appendChild(el(x, "span", "", fill(x.W.box_of, { n: num(got), m: num(n) })));
    });
    rest(x, w, gs.length - most, st, again);
    return w;
  }

  function month(at) { var d = new Date(at); return typeof Intl === "object" ? new Intl.DateTimeFormat(undefined, { month: "short", timeZone: "UTC" }).format(d) : String(d.getUTCMonth() + 1) }
  // columns over time: what each hour, day, week or month held
  function columns(x, box, m, sc) {
    var bs = buckets(m.answer.rows, box, m.q, x.now()); if (!bs) return null;
    var w = el(x, "div", "shell-chart"), stacked = box.graph === "stacked" && sc.length > 1, top = clean(Math.max.apply(null, bs.map(function (b) { return b.rows.length })));
    if (stacked) w.appendChild(legend(x, parts(m.answer.rows, box, sc).map(function (p) { return p.v })));
    var plot = w.appendChild(el(x, "div", "shell-cols"));
    [top, top / 2, 0].forEach(function (v) { if (v !== Math.round(v)) return; var g = plot.appendChild(el(x, "div", "shell-cols-line")); g.style.bottom = 100 * v / top + "%"; g.appendChild(el(x, "span", "", num(v))) });
    var ol = plot.appendChild(el(x, "ol", "shell-cols-row")), each = Math.max(1, Math.ceil(bs.length / 6));
    bs.forEach(function (b, i) {
      var li = ol.appendChild(el(x, "li", "shell-col")), n = b.rows.length, iso = new Date(b.at).toISOString();
      var ps = stacked ? parts(b.rows, box, sc) : n ? [{ v: { cls: "shell-tone-1" }, n: n }] : [], bar = li.appendChild(el(x, "span", "shell-col-bar")); bar.style.height = 100 * n / top + "%";
      ps.forEach(function (p) { var s = bar.appendChild(el(x, "i", p.v.cls)); s.style.flexGrow = String(p.n) });
      li.setAttribute("tabindex", "0");
      // a week or month: its count on top; the running one, and one the window starts inside, pale, that one labelled from its start
      var cal0 = b.step === "week" || b.step === "month", lab = b.step === "month" ? month(b.at) : x.day(iso);
      if (cal0) { if (b.now || b.from) li.className += " shell-col-now"; if (b.from) lab = x.day(new Date(b.from).toISOString()) + " \u2013"; var top0 = li.insertBefore(el(x, "span", "shell-col-n", num(n)), bar); top0.style.bottom = 100 * n / top + "%" }
      hint(x, li, stacked && n ? listed(x, ps) : num(n), b.step === 36e5 ? x.full(iso) : cal0 ? lab : x.day(iso));
      if (cal0) li.appendChild(el(x, "span", "shell-col-at shell-col-at-mid", lab));   // a week or month labels its own column
      else if (i % each === 0 && (i + each / 2 < bs.length || !i)) li.appendChild(el(x, "span", "shell-col-at", b.step === 36e5 && bs.length <= 48 ? x.time(b.at) : x.day(iso)));
    });
    return w;
  }

  // dots: one a group, across by how many rows it has, up by the share of them that meets the box's condition
  function dots(x, box, gs) {
    if (!isObj(box.share)) return null;
    var W = 640, H = 260, L = 44, B = 28, NS = "http://www.w3.org/2000/svg";
    var w = el(x, "div", "shell-chart shell-points"), max = Math.max.apply(null, gs.map(function (g) { return g.rows.length })), min = Math.min.apply(null, gs.map(function (g) { return g.rows.length }));
    var lo = Math.log(Math.max(1, min * 0.9)), hi = Math.log(Math.max(min + 1, max * 1.05));
    function px(n) { return L + (W - L - 16) * (Math.log(n) - lo) / (hi - lo) }
    function py(p) { return 10 + (H - B - 10) * (1 - p) }
    var plot = w.appendChild(el(x, "div", "shell-points-plot")), svg = plot.appendChild(x.doc.createElementNS(NS, "svg")); svg.setAttribute("viewBox", "0 0 " + W + " " + H); svg.setAttribute("aria-hidden", "true"); svg.setAttribute("preserveAspectRatio", "none");
    [0, .5, 1].forEach(function (p) { var l = svg.appendChild(x.doc.createElementNS(NS, "line")); l.setAttribute("x1", L); l.setAttribute("x2", W); l.setAttribute("y1", py(p)); l.setAttribute("y2", py(p));
      var t = plot.appendChild(el(x, "span", "shell-points-y", Math.round(p * 100) + "%")); t.style.top = 100 * py(p) / H + "%" });
    var ticks = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000].filter(function (n) { return px(n) >= L && px(n) <= W - 10 }); while (ticks.length > 5) ticks = ticks.filter(function (_, i) { return i % 2 === 0 });
    ticks.forEach(function (n) { var t = plot.appendChild(el(x, "span", "shell-points-x", num(n))); t.style.left = 100 * px(n) / W + "%" });
    gs.slice(0, DOTS).forEach(function (g) {
      var n = g.rows.length, got = met(g.rows, box.share), to = box.link && g.rows.map(function (r) { return text(pick(r.body, box.link)) }).filter(Boolean)[0], h = to && x.href(to);
      var a = plot.appendChild(el(x, h ? "a" : "span", "shell-point")); if (h) a.setAttribute("href", h); else a.setAttribute("tabindex", "0");
      a.style.left = 100 * px(n) / W + "%"; a.style.top = 100 * py(got / n) / H + "%";
      hint(x, a, pct(got, n) + " · " + fill(x.W.box_of, { n: num(got), m: num(n) }), groupWord(x, g, box));
    });
    return w;
  }

  return { box: box, IDLE: IDLE, clock: clock, newest: newest, jobSay: jobSay, quiet: function () { SAID = false }, groups: groups, scale: scale, parts: parts, viewed: viewed, withReads: withReads, buckets: buckets, narrowed: narrowed, clean: clean, forget: function () { KEPT = {}; SOURCES = {}; if (ASKS) ASKS = new WeakMap() }, asker: asker, follow: follow };
});
