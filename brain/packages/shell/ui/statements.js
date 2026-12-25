/* Shell · statements.js: is a written sentence still true? No drawing, no words of its own, no writes.

   A question finds records and is never an answer: {kind, where?, time?, hours?, before?, read?}
     kind, where   as the core's find takes them; hours: only the records whose field `time` is in the last so many hours
     before        hours: only the records whose `time` is at least so long ago; with hours: 336, before: 168 is 7 to 14 days ago
   A statement is a sentence and what makes it true:
     {key, text, question, counts: {<name>: {<field>: <value> | [values] | {not: <value> | [values]}}}, fresh?, check: {left, op, right, times?}}
     {key, text, rests: [<key>, ...]}                 a conclusion: true while every statement it rests on is
     text     {<name>} is the count of that name, {all} every record found: the number moves by itself, the words never do
     check    left <op> right × times; left and right name a count, or right is a number; op lt le gt ge eq
     fresh    hours: the newest record by `time` must be this new, or its source has gone quiet
   Only the records a window can hold are asked for (window: hours, the widest any statement of that question needs), and those
   with no time at all, which are never guessed at.

   A state is "true", "false" or "cant" (why: refused, too_many, quiet, empty, bad). What can't be checked is never called true:
   a find the core refused, records left unread, a quiet source, a share of nothing, or a check that is not one. */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.shellStatements = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";
  var PAGE = 500, MOST = 1000, PAGES = 60;      // records and reads for one question; past either the answer is not known
  var OPS = { lt: function (a, b) { return a < b }, le: function (a, b) { return a <= b }, gt: function (a, b) { return a > b },
              ge: function (a, b) { return a >= b }, eq: function (a, b) { return a === b } };
  function has(o, k) { return !!o && Object.prototype.hasOwnProperty.call(o, k) }
  function isObj(v) { return !!v && typeof v === "object" && !Array.isArray(v) }
  function list(v) { return Array.isArray(v) ? v : [v] }
  function when(v) { var t = typeof v === "string" ? Date.parse(v) : NaN; return isNaN(t) ? null : t }

  // a row meets each field's condition: a value or a list of them; {not: [...]}; a range {ge, gt, le, lt: number} (a number
  // field only); {exists: true|false} (set and not empty); {older_than: {hours: n}}, a time more than n hours before now, or
  // {older_than: {field, times?, plus?, unit?}}, older than times (1) × the row's own number in that field, in unit (seconds,
  // or hours) + plus hours: a time missing or unreadable, or no such number, never is. An object's keys all hold; an unknown
  // key never does. now: when the row is seen, Date.now() unless given
  var RANGE = { ge: function (v, n) { return v >= n }, gt: function (v, n) { return v > n }, le: function (v, n) { return v <= n }, lt: function (v, n) { return v < n } };
  var UNIT = { seconds: 1000, hours: 3600000 };
  function num(v) { return typeof v === "number" && isFinite(v) }
  function older(o, v, row, now) {      // how old a time must be, in ms, then whether v is older; anything unread is not
    var t = when(v), ms;
    if (t === null || !isObj(o)) return false;
    if (has(o, "hours")) ms = num(o.hours) ? o.hours * 3600000 : NaN;
    else {
      var n = typeof o.field === "string" ? pick(row, o.field) : null; n = n === undefined ? null : n; var u = o.unit === undefined ? "seconds" : o.unit;
      var k = o.times === undefined ? 1 : o.times, plus = o.plus === undefined ? 0 : o.plus;
      ms = num(n) && has(UNIT, u) && num(k) && num(plus) ? k * n * UNIT[u] + plus * 3600000 : NaN;
    }
    return num(ms) && now - t > ms;
  }
  function holds(c, v, row, now) {
    var ks = Object.keys(c);   // {} holds
    return ks.every(function (k) {
      if (k === "not") return list(c.not).indexOf(v) < 0;
      if (k === "older_than") return older(c.older_than, v, row, now);
      if (k === "exists") return typeof c.exists === "boolean" && (v !== null && v !== undefined && v !== "") === c.exists;   // anything but true or false fails
      return Object.prototype.hasOwnProperty.call(RANGE, k) ? typeof v === "number" && typeof c[k] === "number" && RANGE[k](v, c[k]) : false;
    });
  }
  // a field may be a path: a.b walks objects; steps[*].c is c over the list's items. A field the row holds by that very name is
  // that field, so a plain name reads as it always did. values: every value it reaches; pick: the one drawn, the first that is
  // set (a plain path's own value, whatever it is)
  function values(row, path) {
    if (typeof path !== "string" || !path || !row || typeof row !== "object") return [];
    if (has(row, path)) return [row[path]];
    var cur = [row];
    path.split(".").forEach(function (seg) {
      var all = /\[\*\]$/.test(seg), k = all ? seg.slice(0, -3) : seg, next = [];
      cur.forEach(function (o) { if (!isObj(o) || !has(o, k)) return; var v = o[k]; if (!all) next.push(v); else if (Array.isArray(v)) v.forEach(function (i) { next.push(i) }) });
      cur = next;
    });
    return cur;
  }
  function pick(row, path) {
    var vs = values(row, path);
    if (typeof path !== "string" || path.indexOf("[*]") < 0 || has(row, path)) return vs[0];
    return vs.filter(function (v) { return v !== null && v !== undefined && v !== "" })[0];
  }
  // a path through a list meets the condition when any of its items does (none: as a field not set)
  function meets(row, conds, now) {
    now = typeof now === "number" ? now : Date.now();
    return Object.keys(conds).every(function (f) {
      var c = conds[f], vs = has(row, f) ? [row[f]] : values(row, f);
      if (!vs.length) vs = [null];
      return vs.some(function (v) { return isObj(c) ? holds(c, v, row, now) : list(c).indexOf(v) >= 0 });
    });
  }

  /* find(args) -> Promise<{results: [{id, body}], cursor?}>: the core's find, whole bodies. -> {rows} or {why} */
  function ask(find, q) {
    if (!isObj(q) || typeof q.kind !== "string") return Promise.resolve({ why: "bad" });
    var rows = [], seen = {}, read = 0;
    function page(cursor) {
      var a = { kind: q.kind, lim: PAGE }, conds = q.where ? [q.where] : [];
      if (q.time && q.window > 0 && q.window <= 8784) {
        var inw = { path: "record." + q.time, op: "past_within", value: Math.ceil(q.window * 3600) };
        // older (hours): every statement of the question wants records at least this old, so the core is asked for no newer ones.
        // The bound is rounded up to the hour: a few newer records more (check() and within() still cut to each window), and
        // the same read for the hour, so a kept answer stands in for it
        if (q.older > 0 && q.older < q.window) inw = { all: [inw, { path: "record." + q.time, op: "le", value: hourUp(Date.now() - q.older * 3600000) }] };
        conds.push({ any: [inw, { path: "record." + q.time, op: "missing" }] });
      }
      if (conds.length) a.where = conds.length > 1 ? { all: conds } : conds[0];
      if (cursor) a.cursor = cursor;
      return Promise.resolve(find(a)).then(function (r) {
        if (!r || !Array.isArray(r.results)) return { why: "refused" };
        for (var i = 0; i < r.results.length; i++) {
          var x = r.results[i], b = x.body;
          if (typeof b === "string") { try { b = JSON.parse(b) } catch (e) { return { why: "refused" } } }
          if (!isObj(b)) return { why: "refused" };          // a body cut short is never counted as if it were whole
          if (seen[x.id]) continue;
          seen[x.id] = true; rows.push({ id: x.id, body: b });
        }
        if (r.left_out && (!r.cursor || !r.results.length)) return { why: "too_many" };   // a page cut for size, with a cursor, reads on from where it was cut
        if (!r.cursor) return typeof q.read === "string" ? { rows: rows, read_at: oldest(rows, q.read) } : { rows: rows };
        return rows.length >= MOST || ++read >= PAGES ? { why: "too_many" } : page(r.cursor);
      });
    }
    return Promise.resolve().then(function () { return page(null) }).catch(function () { return { why: "refused" } });
  }

  // a box's rows from the records linked to one record: ask.linked {to, kind, dir}. The rows are those of
  // ask.kind among them; nothing else narrows them. A linked ask has NO where and no time window, by design: the core's
  // predicate is held by the core (find) and its golden cases, never again here. A box narrows linked rows only
  // with the box rules every box has (columns, status). A where or time on a linked ask is bad, never ignored.
  var LINK_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
  function askLinked(linkedOf, q) {
    var l = isObj(q) ? q.linked : null;
    if (!isObj(q) || typeof q.kind !== "string" || !isObj(l) || !LINK_ID.test(String(l.to)) || !(Math.floor(+l.kind) >= 1) || (l.dir !== "in" && l.dir !== "out")
        || q.where !== undefined || q.time !== undefined || typeof linkedOf !== "function") return Promise.resolve({ why: "bad" });
    return Promise.resolve().then(function () { return linkedOf(String(l.to), Math.floor(+l.kind), l.dir) }).then(function (got) {
      if (isObj(got) && got.too_many === true) return { why: "too_many" };
      if (!isObj(got) || !Array.isArray(got.rows)) return { why: "refused" };
      var rows = got.rows.filter(function (x) { return x && isObj(x.body) && x.body.kind === q.kind }).map(function (x) { return { id: String(x.id), body: x.body } });
      return typeof q.read === "string" ? { rows: rows, read_at: oldest(rows, q.read) } : { rows: rows };
    }, function () { return { why: "refused" } });
  }

  function hourUp(t) { var h = 3600000; return new Date(Math.ceil(t / h) * h).toISOString().replace(".000Z", "Z") }

  // read: the row field that says when the row's source was read; the oldest of them, or null when a row doesn't say
  function oldest(rows, f) {
    var o = null;
    for (var i = 0; i < rows.length; i++) { var t = when(rows[i].body[f]); if (t === null) return null; if (o === null || t < o) o = t }
    return o;
  }

  // read {source} (a Type's read_from; {kind: "SourceRead", source} reads the same): when that source was last read, from the run
  // facts the core files on each Automation ({started, ended, ok, writes, error, retry}, source worker; the newest is the last run).
  // The automations behind a source are those with a step that requests its connection (step.connection = source). Every one must be
  // ok: the oldest of their last runs is when the source was read. -> {at, error}: at null when there is no such automation, one never
  // ran, or its last run was not ok; error is that run's reason word, said on hover. A run with no ok of its own: its state done
  // stands for ok. More automations than AUTOS pages hold: at null too, never a partial answer.
  var AUTOS = 40;   // pages of automations looked through, 500 each; past that: Can't check
  // the run facts of many automations: factsOf keeps 50 a call, so 50 ids at a time, all together
  function runsOf(brain, ids) {
    var parts = [];
    for (var i = 0; i < ids.length; i += 50) parts.push(Promise.resolve(brain.factsOf(ids.slice(i, i + 50), ["run"])));
    return Promise.all(parts).then(function (ps) { return ps.reduce(function (a, p) { return a.concat(Array.isArray(p) ? p : []) }, []) });
  }
  // the automations that run: a draft (never enabled, its run_as a placeholder) is filed in no collection, a running one is held
  // by its Setup or filed with the worker's; only those count as a source's readers. A brain that can't say: all of them
  function liveOnly(brain, ids) {
    if (!ids.length || !brain || typeof brain.filedIn !== "function") return Promise.resolve(ids);
    return Promise.all(ids.map(function (id) { return Promise.resolve(brain.filedIn(id)).then(function (c) { return Array.isArray(c) && c.length > 0 }, function () { return true }) }))
      .then(function (held) { return ids.filter(function (id, i) { return held[i] }) });
  }
  function lastRead(brain, r) {
    var none = { at: null, error: null };
    if (!isObj(r) || typeof r.source !== "string" || !r.source || !brain || typeof brain.find !== "function" || typeof brain.factsOf !== "function") return Promise.resolve(none);
    var ids = [], pages = 0;
    function page(cursor) {
      return Promise.resolve(brain.find({ kind: "Automation", lim: 500, cursor: cursor || undefined })).then(function (a) {
        (a && Array.isArray(a.results) ? a.results : []).forEach(function (x) {
          var b = x.body; if (typeof b === "string") { try { b = JSON.parse(b) } catch (e) { b = null } }
          if (isObj(b) && Array.isArray(b.steps) && b.steps.some(function (st) { return isObj(st) && st.connection === r.source }) && ids.indexOf(String(x.id)) < 0) ids.push(String(x.id));
        });
        if (!(a && a.cursor)) return ids;
        return ++pages < AUTOS ? page(a.cursor) : null;   // more than it looks through: not known
      });
    }
    return Promise.resolve().then(function () { return page(null) }).then(function (got) { return got && got.length ? liveOnly(brain, got) : got }).then(function (got) {
      if (!got || !got.length) return none;
      return runsOf(brain, got).then(function (fs) {
        var last = {};
        (Array.isArray(fs) ? fs : []).forEach(function (f) {
          var b = isObj(f.body) ? f.body : {}, t = when(b.ended) !== null ? when(b.ended) : when(b.at) !== null ? when(b.at) : when(f.at);
          if (b.kind !== undefined && b.kind !== "run") return;
          if (!last[f.id] || (t !== null && t > last[f.id].t)) last[f.id] = { t: t, ok: b.ok === true || (b.ok === undefined && b.state === "done"), error: typeof b.error === "string" ? b.error : typeof b.reason === "string" ? b.reason : null };
        });
        var at = Infinity, error = null;
        for (var i = 0; i < got.length; i++) {
          var l = last[got[i]];
          if (!l || !l.ok || l.t === null) { at = null; error = error || (l && l.error) || null; continue }
          if (at !== null && l.t < at) at = l.t;
        }
        return { at: at === Infinity ? null : at, error: at === null ? error : null };
      });
    }).catch(function () { return none });
  }

  // reads of many sources at once, for a list of them (a sources page): one look
  // through the Automations, one read of their run facts. sources: the connection names. -> {<name>: {at, ok, error, rows, stale,
  // runs}}: at, when its last run ended (the oldest of its scheduled automations' last runs; with none scheduled, of all of them);
  // ok, every one of those runs was ok, a failure followed by a newer good idle run of the same reader being over;
  // error, the first failed one's reason word; rows, what those runs wrote, added; never, one of its readers has not run yet
  // (no time then, and no failure); stale, its last read is older than the
  // longest schedule of its automations (every: seconds), so a daily read a day old says so; runs, how many automations read it.
  // A source no automation reads is left out. More automations than AUTOS pages hold: null, never a partial answer.
  // a source with no reader may be pushed to the brain instead: its Connection names a hook (a webhook the broker keeps), and
  // each event it sends is a hook fact on that Connection (2_connections). Its last read is then its newest hook fact: ok, at
  // that time, pushed; a hook that never sent one is never. Asked only for the sources no reader holds: one find for their
  // Connections, one newest fact each. Not looked through: left as none, never said read
  // a hook is named (a string) or declared as a block ({path, signature, keep})
  function hookOf(h) { return (typeof h === "string" && h.length > 0) || (isObj(h) && Object.keys(h).length > 0) }
  function pushed(brain, want, out) {
    var left = want.filter(function (s) { return !out[s] });
    if (!left.length || typeof brain.find !== "function" || typeof brain.factsOf !== "function") return out;
    return Promise.resolve(brain.find({ kind: "Connection", where: { any: left.map(function (s) { return { path: "record.name", op: "eq", value: s } }) }, lim: 100 })).then(function (a) {
      var hooked = {};
      (a && Array.isArray(a.results) ? a.results : []).forEach(function (x) {
        var b = x.body; if (typeof b === "string") { try { b = JSON.parse(b) } catch (e) { b = null } }
        if (isObj(b) && typeof b.name === "string" && left.indexOf(b.name) >= 0 && hookOf(b.hook)) hooked[String(x.id)] = b.name;
      });
      var ids = Object.keys(hooked);
      if (!ids.length) return out;
      return Promise.resolve(brain.factsOf(ids, ["hook"], 1)).then(function (fs) {
        var newest = {};
        (Array.isArray(fs) ? fs : []).forEach(function (f) { var t = when(f.at); if (t !== null && (!newest[f.id] || t > newest[f.id])) newest[f.id] = t });
        ids.forEach(function (id) {
          var s = hooked[id], t = newest[id] || null, o = out[s];
          if (o && o.at !== null && (t === null || o.at >= t)) return;
          out[s] = { at: t, ok: true, never: t === null, idle: false, error: null, rows: null, stale: false, runs: 0, pushed: true };
        });
        return out;
      });
    }).then(null, function () { return out });
  }
  function readsOf(brain, sources, now) {
    now = typeof now === "number" ? now : Date.now();
    var want = (Array.isArray(sources) ? sources : []).filter(function (x) { return typeof x === "string" && x });
    if (!want.length || !brain || typeof brain.find !== "function" || typeof brain.factsOf !== "function") return Promise.resolve({});
    var of = {}, every = {}, pages = 0;   // of: source -> [automation ids]; every: automation id -> its schedule, seconds
    function page(cursor) {
      return Promise.resolve(brain.find({ kind: "Automation", lim: 500, cursor: cursor || undefined })).then(function (a) {
        (a && Array.isArray(a.results) ? a.results : []).forEach(function (x) {
          var b = x.body; if (typeof b === "string") { try { b = JSON.parse(b) } catch (e) { b = null } }
          if (!isObj(b) || !Array.isArray(b.steps)) return;
          var id = String(x.id), ev = isObj(b.trigger) && typeof b.trigger.every === "number" && b.trigger.every > 0 ? b.trigger.every : null;
          b.steps.forEach(function (st) {
            if (!isObj(st) || want.indexOf(st.connection) < 0) return;
            var l = of[st.connection] = of[st.connection] || [];
            if (l.indexOf(id) < 0) l.push(id);
            if (ev) every[id] = ev;
          });
        });
        if (!(a && a.cursor)) return true;
        return ++pages < AUTOS ? page(a.cursor) : null;
      });
    }
    return Promise.resolve().then(function () { return page(null) }).then(function (whole) {
      if (!whole) return null;
      var ids = []; Object.keys(of).forEach(function (s) { of[s].forEach(function (id) { if (ids.indexOf(id) < 0) ids.push(id) }) });
      if (!ids.length) return pushed(brain, want, {});
      return liveOnly(brain, ids).then(function (live) {
        Object.keys(of).forEach(function (s) { of[s] = of[s].filter(function (id) { return live.indexOf(id) >= 0 }); if (!of[s].length) delete of[s] });
        return live.length ? runsOf(brain, live) : [];
      }).then(function (fs) {
        // last: each reader's newest run that read something; seen: its newest run of any kind. A run that looked and found nothing due
        // (items 0, no item: a schedule slot with nothing to read) is idle: it says the reader is alive, not that it read
        var last = {}, seen = {};
        (Array.isArray(fs) ? fs : []).forEach(function (f) {
          var b = isObj(f.body) ? f.body : {}, t = when(b.ended) !== null ? when(b.ended) : when(b.at) !== null ? when(b.at) : when(f.at);
          if (b.kind !== undefined && b.kind !== "run") return;
          var ok = b.ok === true || (b.ok === undefined && b.state === "done"), idle = ok && b.items === 0 && (b.item === undefined || b.item === null);
          if (!seen[f.id] || (t !== null && t > seen[f.id].t)) seen[f.id] = { t: t, idle: idle };
          if (idle) return;
          var n = typeof b.wrote === "number" && b.wrote >= 0 ? b.wrote : typeof b.writes === "number" && b.writes >= 0 ? b.writes : null;
          if (!last[f.id] || (t !== null && t > last[f.id].t))
            last[f.id] = { t: t, ok: ok, rows: n, error: typeof b.error === "string" ? b.error : typeof b.reason === "string" ? b.reason : null };
        });
        var out = {};
        Object.keys(of).forEach(function (s) {
          var r = { at: null, ok: true, never: false, idle: true, error: null, rows: null, stale: false, runs: of[s].length }, at = Infinity, alive = Infinity, most = 0;
          // the last read is the oldest of its SCHEDULED readers' last reads: a reader run only by an event (a hook, a grant) reads when
          // the event comes, so its age says nothing of whether the source still comes in. With no scheduled reader, every reader counts.
          var timed = of[s].some(function (id) { return every[id] > 0 });
          of[s].forEach(function (id) {
            var l = last[id], v = seen[id]; most = Math.max(most, every[id] || 0);
            if (!v || v.t === null) { r.never = true; r.idle = false; at = null; alive = null; return }   // not run yet: no time, and no failure either
            if (!v.idle) r.idle = false;   // idle: every reader's newest run looked and found nothing to read
            if (alive !== null && (!timed || every[id] > 0) && v.t < alive) alive = v.t;   // late is a scheduled reader's: an event-only one runs when its event comes
            if (!l || l.t === null) return;   // only ever idle: alive, nothing read yet
            // a failure an idle run has since followed is over: the reader ran fine and found nothing due
            if (!l.ok && v.idle && v.t !== null && v.t > l.t) return;
            if (!l.ok) { r.ok = false; r.error = r.error || l.error }
            if (l.rows !== null) r.rows = (r.rows || 0) + l.rows;
            if (at !== null && (!timed || every[id] > 0) && l.t < at) at = l.t;
          });
          r.at = at === null || at === Infinity ? null : at;
          // late: its readers stopped running (idle runs count as running), past the longest schedule
          r.stale = alive !== null && alive !== Infinity && most > 0 && now - alive > most * 1000;
          out[s] = r;
        });
        return pushed(brain, want, out);
      });
    }).catch(function () { return null });
  }

  // a question's window: {t0, t1}, its ends, null when it has none; or null when it isn't one a record could be in
  function span(q, now) {
    var b = q.before;
    if (b !== undefined && b !== null && (typeof b !== "number" || !(b >= 0) || !isFinite(b) || (q.hours && b >= q.hours))) return null;
    if ((q.hours || b) && !q.time) return null;
    return { t0: q.hours ? now - q.hours * 3600000 : null, t1: q.hours || b ? now - (b || 0) * 3600000 : null };
  }

  /* one statement over the records its question found -> {state, why?, counts, rows: {<name>: [records]}} */
  function check(s, answer, now) {
    if (answer.why) return { state: "cant", why: answer.why, counts: {}, rows: {} };
    var q = s.question, w = span(q, now), bad = false, newest = null;
    if (!w || (s.fresh && !q.time)) return { state: "cant", why: "bad", counts: {}, rows: {} };
    var all = answer.rows.filter(function (r) {
      if (!q.time) return true;
      var t = when(r.body[q.time]);
      if (t === null) { bad = bad || w.t1 !== null || !!s.fresh; return w.t1 === null }
      if (newest === null || t > newest) newest = t;
      return (w.t0 === null || t >= w.t0) && (w.t1 === null || t <= w.t1);   // newest is of them all: an old window is not a quiet source
    });
    var counts = { all: all.length }, rows = { all: all };
    Object.keys(s.counts || {}).forEach(function (n) {
      if (n === "all" || !isObj(s.counts[n])) { bad = true; return }
      rows[n] = all.filter(function (r) { return meets(r.body, s.counts[n], now) });
      counts[n] = rows[n].length;
    });
    function out(state, why) { var o = { state: state, counts: counts, rows: rows }; if (why) o.why = why; return o }
    var c = s.check, right = c && (typeof c.right === "number" ? c.right : has(counts, c.right) ? counts[c.right] : null);
    var times = c && (c.times === undefined ? 1 : c.times);
    if (bad || !isObj(c) || !has(OPS, c.op) || !has(counts, c.left) || right === null || typeof times !== "number" || !isFinite(times)) return out("cant", "bad");
    if (s.fresh && (newest === null || now - newest > s.fresh * 3600000)) return out("cant", "quiet");
    if (typeof c.right === "string" && right === 0) return out("cant", "empty");      // a share of nothing
    return out(OPS[c.op](counts[c.left], right * times) ? "true" : "false");
  }

  /* the records of an answer that fall in the question's own window -> {rows} or {why} */
  function within(answer, q, now) {
    if (answer.why) return answer;
    var w = span(q, now), rows = [];
    if (!w) return { why: "bad" };
    if (w.t1 === null) return answer;
    for (var i = 0; i < answer.rows.length; i++) {
      var t = when(answer.rows[i].body[q.time]);
      if (t === null) return { why: "bad" };
      if ((w.t0 === null || t >= w.t0) && t <= w.t1) rows.push(answer.rows[i]);
    }
    return { rows: rows };
  }

  /* every statement of a page -> Promise<{<key>: {state, why?, counts, rows}}>. The same question is asked once. */
  function checkAll(find, statements, now, asker) {
    now = now === undefined ? Date.now() : now;
    var by = {}, asked = {}, done = {}, wide = {}, older = {};
    var put = asker || function (q) { return ask(find, q) };
    function idOf(q) { q = q || {}; return JSON.stringify([q.kind, q.where || null, q.time || null]) }
    statements.forEach(function (s) {      // the widest window a question is asked over; none when one statement has no window
      if (s.rests || !isObj(s.question)) return;
      var id = idOf(s.question), w = s.question.hours ? Math.max(s.question.hours, s.fresh || 0) : 0;
      wide[id] = !has(wide, id) ? w : wide[id] && w ? Math.max(wide[id], w) : 0;
      // the youngest age every statement of the question still wants: none when one wants the newest (fresh) or has no before
      var o = s.fresh || !(s.question.before > 0) ? 0 : s.question.before;
      older[id] = !has(older, id) ? o : Math.min(older[id], o);
    });
    statements.forEach(function (s) { by[s.key] = has(by, s.key) ? null : s });      // two of one key: neither is checked
    return Promise.all(statements.map(function (s) {
      if (s.rests || !by[s.key]) return;
      var id = idOf(s.question);
      asked[id] = asked[id] || put(Object.assign({}, s.question, { hours: undefined, before: undefined, window: wide[id] || undefined, older: (wide[id] && older[id]) || undefined }));
      return asked[id].then(function (a) { done[s.key] = check(s, a, now) });
    })).then(function () {
      function state(key, under) {
        if (done[key]) return done[key];
        var s = has(by, key) ? by[key] : null;
        if (!s || !Array.isArray(s.rests) || !s.rests.length || under.indexOf(key) >= 0) return { state: "cant", why: "bad", counts: {}, rows: {} };
        var of = s.rests.map(function (k) { return state(k, under.concat(key)) });
        var fell = of.filter(function (x) { return x.state === "false" })[0], cant = of.filter(function (x) { return x.state === "cant" })[0];
        return fell ? { state: "false", why: "rests", counts: {}, rows: {} } : cant ? { state: "cant", why: cant.why, counts: {}, rows: {} } : { state: "true", counts: {}, rows: {} };
      }
      var out = {};
      statements.forEach(function (s) { out[s.key] = state(s.key, []) });
      return out;
    });
  }

  /* A Wiki statement's one test over its live places (slots' answer: {<name>: {value, ids?} | {why}}) and its cited sources
     (vals["@<n>"], the record behind [n] as read: {value: body, ended?} | {why}), never over a stored number:
     test {op, left, right?, times?}
       lt le gt ge eq   left <op> right × times; left a place, right a number, a place, or "as_written" (left's own written value)
       same             left's value is still the value written (as_written[left]): any change is stale
       exists           the source left {source: n} can still be read and is not ended; unreadable is Can't check (gone),
                        since a record out of sight and a record gone read the same
       not_ended        as exists, and its stage is none of right (a list of final stages), when right is given
     -> {state: "true" | "stale" | "cant", why?, was?, now?, source?}: was and now are the values the test read, as written and
     as read now; source the record that failed it (its place's record, or the cited one). What can't be read is never true. */
  function same(a, b) { return JSON.stringify(a) === JSON.stringify(b) }
  function test(s, vals, now) {
    var t = isObj(s) ? s.test : null, w = isObj(s) && isObj(s.as_written) ? s.as_written : {};
    vals = isObj(vals) ? vals : {};
    function out(state, why, x) { var o = { state: state }; if (why) o.why = why; if (x) Object.keys(x).forEach(function (k) { o[k] = x[k] }); return o }
    if (!isObj(t) || typeof t.op !== "string") return out("cant", "bad");
    if (t.op === "exists" || t.op === "not_ended") {
      var n = isObj(t.left) ? t.left.source : null, r = n === null || n === undefined ? null : vals["@" + n];
      if (!isObj(r)) return out("cant", "bad");
      if (r.why) return out("cant", r.why === "gone" ? "gone" : r.why);
      var src = { source: n };
      if (r.ended) return out("stale", null, Object.assign({ was: { "@": "open" }, now: { "@": "ended" } }, src));
      if (t.op === "not_ended" && Array.isArray(t.right) && isObj(r.value) && t.right.indexOf(r.value.stage) >= 0)
        return out("stale", null, Object.assign({ was: { stage: w["@" + n] !== undefined ? w["@" + n] : null }, now: { stage: r.value.stage } }, src));
      return out("true");
    }
    var l = typeof t.left === "string" ? vals[t.left] : null;
    if (!isObj(l)) return out("cant", "bad");
    if (l.why) return out("cant", l.why);
    var was = {}, nowv = {}, srcOf = l.ids && l.ids.length === 1 ? { source: l.ids[0] } : {};
    was[t.left] = has(w, t.left) ? w[t.left] : null; nowv[t.left] = l.value;
    if (t.op === "same") {
      if (!has(w, t.left)) return out("cant", "bad");
      return same(l.value, w[t.left]) ? out("true") : out("stale", null, Object.assign({ was: was, now: nowv }, srcOf));
    }
    if (!has(OPS, t.op)) return out("cant", "bad");
    var right;
    if (typeof t.right === "number") right = t.right;
    else if (t.right === "as_written") { if (!has(w, t.left)) return out("cant", "bad"); right = w[t.left] }
    else if (typeof t.right === "string") {
      var rv = vals[t.right];
      if (!isObj(rv)) return out("cant", "bad");
      if (rv.why) return out("cant", rv.why);
      right = rv.value; was[t.right] = has(w, t.right) ? w[t.right] : null; nowv[t.right] = rv.value;
    } else return out("cant", "bad");
    var times = t.times === undefined ? 1 : t.times;
    if (typeof l.value !== "number" || typeof right !== "number" || typeof times !== "number" || !isFinite(times)) return out("cant", "bad");
    return OPS[t.op](l.value, right * times) ? out("true") : out("stale", null, Object.assign({ was: was, now: nowv }, srcOf));
  }

  /* the one `checked` write a reader's check makes, keyed so every reader writes it once per state: key = statement id, its words as
     written (text and as_written: a rewrite is a new key) and the state. Values are in the fact, never in the key, so a count
     that moves while its test still holds writes nothing (counts redraw live). s: {id, rev, text, as_written?, checked?} as
     read; -> null when its stored key is this one already (nothing to write), else the batch: an edit of its `checked` to the
     key at the rev it was read at (a second reader at that rev is refused, 409, and on reading again finds the key: writes
     nothing), and the fact {kind: checked, state, why?, was?, now?, source?, at, key} */
  function fnv(str) { var h = 0x811c9dc5; for (var i = 0; i < str.length; i++) { h ^= str.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0 } return ("0000000" + h.toString(16)).slice(-8) }
  function checkedKey(s, r) {
    return [String(s.id), fnv(JSON.stringify([String(s.text || ""), isObj(s.as_written) ? s.as_written : {}])), r.state].join(":");
  }
  // page: the record the statement is drawn on (its Article): the same fact there too, with item, so the page's view reads its
  // statements' states as its own facts (a view reads only its record's facts). Only the page the statement is PartOf, as
  // read (s.page, the view row's link): a statement never plants a row on another page; else nothing is written
  function checkedOps(s, r, at, page) {
    if (!isObj(s) || typeof s.id !== "string" || typeof s.rev !== "number" || !isObj(r) || ["true", "stale", "cant"].indexOf(r.state) < 0) return null;
    var key = checkedKey(s, r);
    if (s.checked === key) return null;
    if (page !== undefined && page !== null && (typeof page !== "string" || !page || s.page !== page)) return null;
    var body = { kind: "checked", state: r.state, at: at, key: key };
    ["why", "was", "now", "source"].forEach(function (k) { if (r[k] !== undefined) body[k] = r[k] });
    var ops = [{ op: "edit", id: s.id, rev: s.rev, set: { checked: key } }, { op: "fact", node: s.id, body: body, source: "Shell" }];
    if (typeof page === "string" && page) ops.push({ op: "fact", node: page, body: Object.assign({ item: s.id }, body), source: "Shell" });
    return ops;
  }

  /* the sentence, its places filled; null when a place has no count: it is never shown with a hole in it */
  function say(s, result) {
    var whole = true;
    var t = String(s.text).replace(/\{([a-z][a-z0-9_]*)\}/g, function (_, n) {
      if (!has(result.counts, n)) { whole = false; return "" }
      return result.counts[n].toLocaleString("en");
    });
    return whole ? t : null;
  }

  return { ask: ask, askLinked: askLinked, lastRead: lastRead, readsOf: readsOf, check: check, checkAll: checkAll, within: within, meets: meets, test: test, checkedKey: checkedKey, checkedOps: checkedOps, pick: pick, values: values, when: when, say: say };
});
