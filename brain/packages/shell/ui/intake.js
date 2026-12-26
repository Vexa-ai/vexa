/* Shell · intake.js: the part of a page that turns a file the viewer picked into records (compose.js draws it where a page says intake).
   The file is read here, in a thread of its own (files.js), and never sent anywhere; what is in it is written as the viewer, a few
   records a request, so that
     - only who loads it sees it when the load starts: each record is made as them, in this page's record alone, and nothing is loaded into one others see
     - the same file again makes nothing twice: a record's key names its thing, and its last loaded fact the words it was written from
     - a load that stops, by a press, a closed tab or a lost network, goes on when the same file is picked again
     - it leaves whole: each record is a part of this page's record, and ends when that one ends
   What an export looks like (forms), which records come of it (writes) and every word shown (words) are the page's data, never written here.

   A row of writes, every value text: shape (whose items), kind, fields, more (fields of the second and later records of a long text), most (the
   longest text one record takes), top (a line over that text: what it is of, or of which
   day; {nth} in it is 2/3 where a text takes three records, 02/13 where it takes thirteen), link (one more link to the first record of the item, by its number), list (the fields that hold its name and
   its day). The first row of a shape makes the item's own record, the rest its parts. fields: field=value|…, a value being a name in the item
   (title), that name cut (title~80), a list of names as records (who:name), a list of one ([url]), 'as it stands', or a line with {title~60} in it, less each
   part of it between dots whose names are all empty. */
var shellIntake = (function () {
  "use strict";
  const BATCH = 25, BYTES = 200000, AHEAD = 24, LEFT = 50;        // records a request, its bytes, units read ahead, files named as left out
  const SAID_MS = 30000, GONE_MS = 60000, SLOW_MS = 60000;        // how often a load says how far it is, when silence means it stopped, the longest a file is waited for

  // ── an item as records ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
  const cut = (v, n) => typeof v === "string" && n && v.length > n ? v.slice(0, n - 1).replace(/[\ud800-\udbff]$/, "").trim() + "\u2026" : v;
  function worth(item, rule) {
    let m = /^'(.*)'$/.exec(rule);
    if (m) return m[1];
    if (rule.includes("{")) return rule.split(" \u00b7 ").map(part => {
      let some = !part.includes("{"); const s = part.replace(/\{(\w+)(?:~(\d+))?\}/g, (all, k, n) => { const v = cut(item[k], Number(n)) || ""; some = some || !!v; return v });
      return some ? s : "";
    }).filter(Boolean).join(" \u00b7 ");
    m = /^(\w+):(\w+)$/.exec(rule);
    if (m) return (item[m[1]] || []).map(x => ({ [m[2]]: x }));
    m = /^\[(\w+)\]$/.exec(rule);
    if (m) return item[m[1]] ? [item[m[1]]] : undefined;
    m = /^(\w+)(?:~(\d+))?$/.exec(rule);
    return m ? cut(item[m[1]], Number(m[2])) : undefined;
  }
  function weigh(s) {   // the bytes a text takes in a request
    let n = 2;
    for (let i = 0; i < s.length; i++) { const c = s.charCodeAt(i); n += c < 32 ? (c === 10 || c === 9 ? 2 : 6) : c === 34 || c === 92 ? 2 : c < 128 ? 1 : c < 2048 || (c >= 0xd800 && c < 0xe000) ? 2 : 3 }
    return n;
  }
  function pieces(text, most, bytes) {   // a long text in as few parts as fit, each cut where a paragraph, a line or a word ends
    const out = [];
    while (text.length > most || weigh(text) > bytes) {
      let n = Math.min(most, text.length); while (weigh(text.slice(0, n)) > bytes) n = Math.floor(n * 0.9);
      const at = ["\n\n", "\n", " "].map(x => text.lastIndexOf(x, n)).find(k => k > n / 2);
      if (at) n = at; else if (/[\ud800-\udbff]/.test(text[n - 1])) n--;
      out.push(text.slice(0, n).trim()); text = text.slice(n).trim();
    }
    return text || !out.length ? out.concat(text) : out;
  }
  const pairs = s => String(s || "").split("|").filter(Boolean).map(x => [x.slice(0, x.indexOf("=")), x.slice(x.indexOf("=") + 1)]);
  function made(rows, item) {   // [{body, link}]: the item's own record first, then its parts
    const out = [];
    for (const row of rows) {
      const fields = pairs(row.fields), top = nth => { const line = row.top ? worth(Object.assign({}, item, { nth: nth }), row.top) : ""; return line && line + "\n\n" };
      const all = fields.some(f => f[1] === "text") ? pieces(item.text, (Number(row.most) || 100000) - top("999/999").length, BYTES) : [""];
      const count = i => String(i + 1).padStart(String(all.length).length, "0");   // equally long, so that a page puts the parts in order by their words
      all.forEach((words, i) => {
        const text = words && top(all.length > 1 ? count(i) + "/" + all.length : "") + words, x = Object.assign({}, item, { text: text, part: count(i) }), body = { kind: row.kind };
        for (const [k, rule] of fields.concat(i ? pairs(row.more) : [])) { const v = rule === "text" ? text : worth(x, rule); if (v !== undefined && v !== "" && !(Array.isArray(v) && !v.length)) body[k] = v }
        out.push({ body: body, link: row.link || "" });
      });
    }
    return out;
  }

  // ── what a refusal means: gone wrong for good (why), or only for this request ────────────────────────────────────────────────────
  function halted(why) { return Object.assign(new Error(why), { why: why }) }
  function worse(e) { const m = String(e && e.message || ""); return e && e.why ? e.why : /session changed/.test(m) ? "who" : m === "401" ? "signin" : "" }
  const OTHER = /^(who|signin)$/;   // whoever began is not here any more
  const barred = e => OTHER.test(worse(e)) || /^(403|404|410)$/.test(String(e && e.message));   // or it is not theirs to see
  const passing = e => e instanceof TypeError || e instanceof SyntaxError || /^(408|429|5\d\d)$/.test(String(e && e.message));   // no network, or a server between
  const often = e => /too many/i.test(String(e && e.message));
  async function tried(o, f) {   // asked again, after longer and longer waits, while the trouble may pass
    for (let n = 0, m = 0; ; ) {
      try { return await f() } catch (e) {
        if (worse(e)) throw halted(worse(e));
        if (often(e) && m < 40) { m++; await o.wait(15000); continue }
        if (!passing(e)) throw e;
        if (n >= 5) throw halted("net");
        await o.wait([1000, 3000, 10000, 20000, 30000][n++]);
      }
    }
  }

  // ── what the base has of these items already ─────────────────────────────────────────────────────────────────────────────────────
  const keyOf = x => "intake:" + x.key, apartOf = x => keyOf(x) + "~" + x.hash;
  const read = v => { if (typeof v !== "string") return v || {}; try { return JSON.parse(v) || {} } catch (e) { return {} } };
  async function byKeys(o, keys, rest) {   // {key: record}; one not there is not in it
    const got = {};
    while (keys.length) {
      const part = keys.splice(0, 50), a = await tried(o, () => o.brain.activityRead("nodes?" + part.map(k => "key=" + encodeURIComponent(k)).join("&") + "&of=me&links_limit=1&fact_kinds=loaded&facts_limit=1&include=" + rest));
      const again = (a.unread || []).slice();
      for (const n of a.nodes || []) if (n.left_out) again.unshift(n.key); else got[n.key] = { id: n.id, rev: n.rev, ended: !!n.ended, body: read(n.body), was: read(((n.facts || [])[0] || {}).body), grants: n.grants || [], hidden: n.grants_hidden || [] };
      if (again.length >= part.length) throw halted("net");   // one cut short in a long answer is asked for again, first
      keys = again.concat(keys);
    }
    return got;
  }
  const others = (o, r) => r.hidden.length > 0 || r.grants.some(g => g && !g.holder_ended && String(g.holder).toLowerCase() !== o.me);   // seen by someone else
  const linesOf = s => new Set(String(s || "").split("\n").map(x => x.trim()).filter(Boolean));

  // ── what to write for one item: a list of steps (operations that go together), and what to count it as ──────────────────────────────
  let serial = 0;
  const into = (src, dst) => ["in", "owned_by"].map(kind => ({ op: "link", src: src, dst: dst, kind: kind }));
  const said = (node, item, more) => ({ op: "fact", node: node, source: String(item.url || item.path || "file").slice(0, 500), body: Object.assign({ kind: "loaded", hash: item.hash, path: item.path }, item.url ? { url: item.url } : {}, item.stamp ? { stamp: item.stamp } : {}, more) });

  function writing(o, item, base, had) {   // its records, made or, where one is there already, brought up to date; had: by their place
    const steps = [], recs = made(o.rows, item), revs = []; let own = null;
    recs.forEach((r, i) => {
      const old = had[i], ops = [], as = old ? old.id : "n" + (++serial);
      if (!i) own = as;
      if (old) {
        const set = Object.fromEntries(Object.entries(r.body).filter(([k, v]) => k !== "kind" && JSON.stringify(v) !== JSON.stringify(old.body[k])));
        if (Object.keys(set).length) ops.push({ op: "edit", id: old.id, rev: old.rev, set: set });
        revs.push(old.rev + (Object.keys(set).length ? 1 : 0));
      } else {
        ops.push({ op: "node", as: as, key: base + (i ? "/" + i : ""), body: r.body }); revs.push(1);
      }
      if (!old || !i) ops.push(...into(as, i ? own : o.id));
      if (!old && i && r.link) ops.push({ op: "link", src: as, dst: own, kind: Number(r.link) });
      steps.push(ops);
    });
    had.slice(recs.length).forEach(old => { if (old && !old.ended) steps.push([{ op: "end", id: old.id, reason: "source" }]) });   // a shorter text needs fewer
    steps[steps.length - 1].push(said(own, item, { into: o.id, revs: revs }));
    if (steps.length > 1) steps[0].unshift({ first: said(own, item, { hash: "", into: o.id, of: recs.length }) });   // kept only when its steps part (packed)
    return steps;
  }
  async function decide(o, items) {   // -> [{item, as, steps}]
    const keys = []; items.forEach(x => keys.push(keyOf(x), apartOf(x)));
    const got = await byKeys(o, keys, "facts"), out = [], look = [];
    const mine = (item, r, as) => out.push({ item: item, as: as, steps: r.was.into === o.id ? [] : [into(r.id, o.id).concat({ op: "fact", node: r.id, source: String(item.url || item.path || "file").slice(0, 500), body: Object.assign({}, r.was, { into: o.id }) })] });
    const fresh = item => out.push({ item: item, as: "added", steps: writing(o, item, keyOf(item), []) });
    for (const item of items) {
      const main = got[keyOf(item)], apart = got[apartOf(item)];
      if (apart && apart.was.hash) mine(item, apart, "same");
      else if (apart) look.push([item, apart, apartOf(item)]);
      else if (!main) fresh(item);
      else if (main.was.hash === item.hash) mine(item, main, "same");
      else look.push([item, main, keyOf(item)]);
    }
    for (const [item, r, base] of look) {   // its words changed since, or it was only half written: read whole, one by one
      const n = r.was.hash ? (r.was.revs || [1]).length : Math.max(Number(r.was.of) || 1, made(o.rows, item).length), names = [base];
      for (let i = 1; i < n; i++) names.push(base + "/" + i);
      const all = await byKeys(o, names.slice(), "body,grants&grants_via=1"), had = names.map(k => all[k]);
      if (!had[0]) { fresh(item); continue }
      if (!r.was.hash) { out.push({ item: item, as: "added", steps: writing(o, item, base, had) }); continue }
      const field = (o.rows.map(x => pairs(x.fields).find(f => f[1] === "text")).find(Boolean) || ["text"])[0];
      const before = linesOf(had.map(x => x && x.body[field] || "").join("\n")), now = Array.from(linesOf(item.text)), shared = now.filter(x => before.has(x)).length;
      const here = r.was.into === o.id, known = item.own === "yes" || here;
      if (shared === now.length || (known && shared && r.was.stamp && item.stamp && item.stamp < r.was.stamp)) mine(item, r, "kept");   // it says no more than what is here, or was made earlier
      else if (here && (shared || item.own === "yes") && had.every((x, i) => x && x.rev === (r.was.revs || [])[i] && !others(o, x))) out.push({ item: item, as: "changed", steps: writing(o, item, base, had) });
      else out.push({ item: item, as: "apart", steps: writing(o, item, apartOf(item), []) });   // someone changed it, sees it, or it is another thing of that name: this one goes beside it
    }
    return out;
  }

  // ── a few items written ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
  function packed(plans) {   // [[{plan, ops}]]: whole steps, as many as a request takes
    const out = []; let now = [], size = 0;
    for (const p of plans) p.steps.forEach((ops, i) => {
      const n = weigh(JSON.stringify(ops)); if (now.length && size + n > BYTES * 1.1) { out.push(now); now = []; size = 0 }
      now.push({ plan: p, ops: ops, last: i === p.steps.length - 1 }); size += n;
    });
    if (now.length) out.push(now);
    for (const p of plans) {   // an item over more than one request says so in its first, so a stop between them is seen
      const parted = out.filter(r => r.some(x => x.plan === p)).length > 1;
      for (const r of out) for (const x of r) if (x.plan === p) x.ops = x.ops.flatMap(op => op.first ? [] : [op]).concat(parted ? x.ops.filter(op => op.first).map(op => op.first) : []);
    }
    return out;
  }
  const named = (ops, ids) => ops.map(op => { const x = Object.assign({}, op); for (const k of ["src", "dst", "node", "id"]) if (ids[x[k]]) x[k] = ids[x[k]]; return x });
  async function send(o, parts, ids) {
    const ops = named(parts.flatMap(x => x.ops), ids), a = await tried(o, () => o.brain.write(ops, { quiet: true })), rs = a && a.results || [];
    if (rs.length === 1 && ops.length > 1 && rs[0].existing) throw Object.assign(new Error("existing"), { stale: true });   // made meanwhile, by another tab or by a request whose answer was lost
    ops.forEach((op, i) => { if (op.op === "node" && op.as && rs[i]) ids[op.as] = String(rs[i].id) });
  }
  async function chunk(o, items) {
    let left = items;
    for (let round = 0; left.length; round++) {
      const once = new Set(), later = [], first = left.filter(x => once.has(x.key) ? (later.push(x), false) : once.add(x.key));   // one thing twice in an export: the second is judged by the first
      const plans = await decide(o, first), ids = {}, done = p => { p.done = true; o.run[p.as]++ };
      plans.filter(p => !p.steps.length).forEach(done);
      try {
        for (const parts of packed(plans)) {
          const go = parts.filter(x => !x.plan.lost);
          try { if (go.length) await send(o, go, ids) } catch (e) {
            if (e.why || (e.stale && round < 4)) throw e;
            let failed = 0; const each = Array.from(new Set(go.map(x => x.plan)));   // refused: each alone, so one the base will not take holds up none of the rest
            for (const p of each) try { await send(o, go.filter(x => x.plan === p), ids) } catch (e1) { if (e1.why) throw e1; p.lost = true; failed++; o.leave(p.item.path, "refused") }
            o.lost = failed === each.length ? (o.lost || 0) + failed : 0;
            if (o.lost >= 10) throw halted("refused");   // it takes none at all: no use going on
          }
          go.forEach(x => { if (x.last && !x.plan.lost && !x.plan.done) done(x.plan) });
        }
        left = later;
      } catch (e) {
        if (e.why) throw e;
        const now = plans.filter(p => !p.done && !p.lost).map(p => p.item); if (round >= 6) throw halted("net"); left = now.concat(later);   // read again, and go on from what is there now
      }
    }
  }

  /* one load. o: {brain, me, id (the page's record), rows, total, from (the first unit not done yet), ask(unit), wait(ms), halt(), step(), run, name (the picked file's), skipped (what has no words here)}
     run is what the page shows of it as it goes, and what its facts say after: done of of, added, same, changed, kept, apart, out, left */
  function counted(total) { return { done: 0, of: total, added: 0, same: 0, changed: 0, kept: 0, apart: 0, out: 0, left: [] } }
  function runFact(o, state, why) {
    const r = o.run, body = { kind: "run", state: state, name: o.name };
    ["done", "of", "added", "same", "changed", "kept", "apart", "out"].forEach(k => { body[k] = r[k] });
    if (why) body.why = why;
    if (o.skipped) body.skipped = o.skipped;
    if (r.left.length) body.left = r.left.slice(0, LEFT);
    return { op: "fact", node: o.id, body: body, source: o.name };
  }
  async function load(o) {
    const ahead = new Map(); let next = o.from || 0, hold = [], size = 0, at = Date.now(), why = "";
    o.leave = (path, w) => { o.run.out++; if (o.run.left.length < 500) o.run.left.push({ path: path, why: w }) };
    const want = i => { for (; next < o.total && next <= i + AHEAD; next++) { const p = o.ask(next); p.catch(() => {}); ahead.set(next, p) } const p = ahead.get(i); ahead.delete(i); return p };
    try {
      await tried(o, () => o.brain.write([runFact(o, "going")], { quiet: true }));
      for (let i = o.from || 0; i < o.total; i++) {
        if (o.halt()) throw halted("stop");
        const got = await want(i);
        got.left.forEach(x => o.leave(x.path, x.why)); hold.push(...got.items); size += got.items.reduce((n, x) => n + x.text.length, 0);
        if (hold.length >= BATCH || size >= BYTES || i === o.total - 1) {
          await chunk(o, hold); o.run.done = i + 1; hold = []; size = 0;
          if (Date.now() - at > SAID_MS && i < o.total - 1) { at = Date.now(); await tried(o, () => o.brain.write([runFact(o, "going")], { quiet: true })) }
          o.step();
        }
      }
    } catch (e) { why = e.why || "net" }
    const end = runFact(o, why ? "stopped" : "done", why);
    for (let n = 0; n < 3; n++) try { await o.brain.write([end]); break } catch (e) { if (worse(e)) break; await o.wait(2000, true) }   // not quiet: the page reads itself again
    return why;
  }

  // ── the thread that reads: one question at a time; one it does not answer in time is left out and the rest go to a new thread ───────
  function desk(open, start) {
    let w = null, pick = null, line = [], n = 0, timer = null, again = 0, over = false;
    const post = x => { x.n = ++n; w.postMessage(Object.assign({ n: x.n }, x.q)) };
    function watch() { clearTimeout(timer); if (line.length && line[0].q.do === "read") timer = setTimeout(() => skip("slow"), SLOW_MS) }
    function begin() {
      w = start();
      w.onmessage = ev => { const a = ev.data, x = line[0]; if (!x || a.n !== x.n) return; line.shift(); watch(); if (a.bad) x.no(halted(a.bad)); else x.ok(a.ok) };
      w.onerror = ev => { if (ev && ev.preventDefault) ev.preventDefault(); skip("broken") };
    }
    function skip(why) {
      const x = line.shift(), rest = line; line = []; clearTimeout(timer); w.terminate(); if (!x || over) return;
      if (x.q.do !== "read" || ++again > 20) { x.no(halted(why)); rest.forEach(y => y.no(halted(why))); return }
      begin(); const redo = q => new Promise((ok, no) => { const y = { q: q, ok: ok, no: no }; line.push(y); post(y) });
      Promise.all([redo(open)].concat(pick ? [redo(pick)] : [])).catch(() => {}); rest.forEach(y => { line.push(y); post(y) });
      x.ok({ items: [], left: [{ path: x.q.say || "", why: why }] });
    }
    begin();
    return {
      ask: q => new Promise((ok, no) => { if (over) { no(halted("stop")); return } if (q.do === "pick") pick = q; const x = { q: q, ok: ok, no: no }; line.push(x); post(x); if (line.length === 1) watch() }),
      end: () => { over = true; clearTimeout(timer); if (w) w.terminate(); line.splice(0).forEach(x => x.no(halted("stop"))) } };
  }

  // ── the part as drawn ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
  const AT = new Map();   // by record: how far its load is, what is known of it, and the drawings of it, kept while the tab lives. A page is drawn anew at every
                          // change it hears of, and the drawing before stays on it until then: all of them say the same, whichever a press was in
  const leaving = ev => { ev.preventDefault(); ev.returnValue = "" };   // asked before a tab that is loading closes

  function draw(x) {   // x: {doc, el, brain, id, forms, writes, words, href(id), day(time)} -> its element
    const id = x.id.toLowerCase(), root = x.el("div", "shell-intake"), W = Object.fromEntries(x.words.map(w => [String(w.key), String(w.text)]));
    const num = n => Number(n || 0).toLocaleString("en"), add = (to, tag, cls, text) => { const e = to.appendChild(x.el(tag, cls)); if (text !== undefined) e.textContent = text; return e };
    const say = (k, v) => (W[k] || "").replace(/\{(\w+)\}/g, (all, n) => v && v[n] !== undefined ? typeof v[n] === "number" ? num(v[n]) : String(v[n]) : "").replace(/ {2,}/g, " ").trim();
    const line = (to, k, v, cls) => { const t = say(k, v); return t ? add(to, "p", cls || "shell-create-hint", t) : null };
    const press = (to, k, f, main, v) => { const b = add(to, "button", "shell-ref-move" + (main ? " shell-ref-move-main" : ""), say(k, v)); b.type = "button"; b.addEventListener("click", f); return b };
    const formOf = k => x.forms.find(f => f.key === k) || x.forms[0], unit = (f, n) => String(f.unit || "").split("|")[n === 1 ? 0 : 1] || "";
    const heads = {}; x.writes.forEach(r => { if (r.list && !heads[r.kind]) heads[r.kind] = String(r.list).split("|") });   // of each kind of record: its name and the word beside it
    const s = AT.get(id) || { step: "", drawn: [], asked: 0, heard: 0 }; AT.set(id, s);
    const own = { root: root, paint: paint, tick: null, fill: null };
    const drawn = () => s.drawn = s.drawn.filter((d, i, all) => d.root.isConnected !== false || i > all.length - 5);   // the one on the page, and the last few: a newer one may be on its way there
    const repaint = () => drawn().forEach(d => d.paint());
    if (!s.drawn.some(d => d.root.isConnected)) Object.assign(s, { rec: null, list: null, sure: false, none: "" });   // the page opened anew: nothing is said before it is read again, no press half done
    drawn().push(own);

    async function look() {   // the record as it is now, and who sits here now; an answer to an earlier question never takes the place of a later one's
      const turn = ++s.asked; let n, w, me;
      try {
        [n, w] = await Promise.all([x.brain.activityRead("node/" + id + "?include=facts,grants&grants_via=1&fact_kinds=run&facts_limit=1&links_limit=1"), x.brain.freshWhoami()]);
        me = String(w && w.caller || "").toLowerCase(); if (s.me && s.me !== me) throw halted("who"); s.me = me;   // what is known here is of whoever this page was opened by, and is shown to no one else
      } catch (e) {
        if (turn >= s.heard) { if (barred(e)) { s.heard = turn; forget(worse(e)) } else if (!s.rec) s.none = "net" }
        throw e;
      }
      const f = (n.facts || [])[0], at = f ? Date.parse(f.at) : 0;
      const rec = { me: me, may: n.can_change === true, ended: !!n.ended, run: f ? read(f.body) : null, at: at, grants: n.grants || [], shared: others({ me: me }, { grants: n.grants || [], hidden: n.grants_hidden || [] }) };
      if (turn < s.heard) return s.rec || rec; s.heard = turn;
      if (!s.seen || s.seen.at !== at) s.seen = { at: at, since: Date.now() };   // silence is told by this clock too, should it differ from the server's
      if (s.rec && s.rec.ended && !n.ended) late();   // put back from another place
      s.none = ""; return s.rec = rec;
    }
    function forget(why) {   // someone else sits here now, or it is no longer theirs to see: nothing that was known of it stays, and a load of it ends
      if (s.step === "loading") s.halt(); if (s.desk) s.desk.end();
      Object.assign(s, { step: "", desk: null, rec: null, list: null, run: null, got: null, bad: [], name: "", why: "", sure: false, none: why });
    }
    function wrong(e) { const w = worse(e); if (OTHER.test(w)) forget(w); else if (s.rec) s.why = w || (passing(e) ? "net" : "refused") }
    async function again(anyway) {   // asked again; painted anew where it changed, or (anyway) where time alone changes what is said
      const was = JSON.stringify(s.rec);
      try { await look() } catch (e) { if (!s.rec) anyway = true }   // no answer: what was known stays
      if (anyway || JSON.stringify(s.rec) !== was) repaint();
    }

    function picker(to, k, folder) {   // a press that opens the browser's own picker, for files or for a folder; its input stands beside it, out of sight
      const i = add(to, "input"); i.type = "file"; i.hidden = true; if (folder) i.webkitdirectory = true; else i.multiple = true;
      i.addEventListener("change", () => { const got = Array.from(i.files || []); if (got.length) open(got.map(f => ({ path: f.webkitRelativePath || f.name, file: f }))) });
      press(to, k, () => { s.picker = i; i.click() }, !folder);   // kept: the page may be drawn anew while the picker is open
    }
    async function open(picked) {
      if (s.desk) s.desk.end();
      const name = picked[0].path.split("/")[0] + (picked.length > 1 && !picked[0].path.includes("/") ? " +" + (picked.length - 1) : ""), q = { do: "open", files: picked, forms: x.forms };
      const d = desk(q, () => new Worker("{/*shell-at*/}/files.js")); Object.assign(s, { step: "opening", desk: d, name: name, form: "", got: null, bad: [], first: "", why: "" }); repaint();
      try { const a = await d.ask(q); if (s.desk !== d) return; s.bad = a.bad; await choose(a.form) } catch (e) { fail(d, e) }
    }
    async function choose(form, first) {
      const d = s.desk; Object.assign(s, { step: "opening", form: form, first: first || "", why: "" }); repaint();
      try { const a = await d.ask({ do: "pick", form: form, first: first || "" }); if (s.desk !== d) return; Object.assign(s, { step: "pick", got: a, first: a.first }); repaint() } catch (e) { fail(d, e) }
    }
    function fail(d, e) { if (s.desk !== d) return; if (d) d.end(); Object.assign(s, { step: "", desk: null, why: e.why || "broken" }); repaint() }
    function close() { if (s.desk) s.desk.end(); Object.assign(s, { step: "", desk: null, why: "" }); repaint() }

    async function begin(from) {
      if (s.step === "loading" || !s.got) return;   // pressed in two drawings of it: one load
      const was = { step: s.step, run: s.run }, f = formOf(s.form), d = s.desk, run = from ? s.run : counted(s.got.units), wake = new Set();
      if (!from) for (const y of s.bad.concat(s.got.left)) { run.out++; if (run.left.length < 500) run.left.push(y) }
      Object.assign(s, { step: "loading", run: run, stop: false, why: "" }); s.halt = () => { s.stop = true; wake.forEach(f1 => f1()); repaint() }; repaint();
      let rec; try { rec = await look() } catch (e) { if (s.run === run) Object.assign(s, was, { why: worse(e) || "net" }) }
      if (s.run !== run || s.step !== "loading") { repaint(); return }   // no answer, or forgotten
      if (rec.shared || rec.ended || !rec.may) { s.run = was.run; close(); return }
      const o = { brain: x.brain, me: rec.me, id: id, rows: x.writes.filter(r => String(r.shape).split("|").includes(f.shape)), total: s.got.units, from: from, run: run, name: s.name, skipped: kinds(),
                  ask: i => d.ask({ do: "read", unit: i, say: s.name }), halt: () => s.stop, step: () => drawn().forEach(d => d.tick && d.tick()),
                  wait: (ms, whatever) => new Promise((ok, no) => { const t = setTimeout(go, ms); function go() { clearTimeout(t); wake.delete(go); if (s.stop && !whatever) no(halted("stop")); else ok() } wake.add(go); if (s.stop && !whatever) go() }) };
      globalThis.addEventListener("beforeunload", leaving);
      const why = await load(o).catch(e => worse(e) || "net");
      globalThis.removeEventListener("beforeunload", leaving);
      if (s.run === run && OTHER.test(why)) forget(why);
      if (s.run === run) { Object.assign(s, { step: why ? "stopped" : "done", why: why, list: null }); if (!why) { d.end(); s.desk = null } }
      repaint(); if (!OTHER.test(s.none)) again();
    }
    const start = from => begin(from).catch(e => fail(s.desk, e));
    const kinds = () => (s.got.kinds || []).slice(0, 6).map(k => num(k[1]) + " " + k[0]).join(", ");

    async function leave() {   // out of every place others see it in, then ended, and all it holds with it
      if (s.busy) return; s.busy = true; repaint();
      try {
        const rec = await look(), w = await x.brain.activityRead("walk?node=" + id + "&kind=in&dir=out&depth=1&lim=200"), places = Array.from(new Set((w.results || []).filter(r => r.depth === 1).map(r => String(r.id))));
        const seen = rec.grants.filter(g => String(g.dst).toLowerCase() === id && String(g.holder).toLowerCase() !== rec.me && !g.holder_ended);
        await x.brain.write(places.map(p => ({ op: "unlink", src: id, dst: p, kind: "in" })).concat(seen.map(g => ({ op: "unlink", src: String(g.holder), dst: id, kind: g.kind })),
          [{ op: "fact", node: id, body: { kind: "removed" }, source: "Shell" }, { op: "end", id: id }]));
        if (s.desk) s.desk.end(); Object.assign(s, { step: "", desk: null, run: null, why: "", sure: false }); now(true);
      } catch (e) { wrong(e) }
      s.busy = false; repaint(); if (!OTHER.test(s.none)) again();
    }
    async function back() {
      if (s.busy) return; s.busy = true; repaint();
      try { await x.brain.write([{ op: "unend", id: id }, { op: "fact", node: id, body: { kind: "back" }, source: "Shell" }]); s.why = ""; now(false) } catch (e) { wrong(e) }
      s.busy = false; repaint(); if (!OTHER.test(s.none)) again();
    }
    function now(ended) { s.heard = ++s.asked; s.list = null; if (!s.rec) return; s.rec = Object.assign({}, s.rec, { ended: ended }); if (!ended) late() }   // as just written: a question asked before that answers too late
    async function late() {   // what was loaded into it comes back a little after it does, by the brain's own worker: the list is read again, out of sight, for two minutes
      s.list = null; if (!s.rec.run) return;
      let l = s.list = Object.assign(fresh(), { late: true });
      for (const ms of [1000, 2000, 4000, 8000, 15000, 30000, 60000]) {
        await new Promise(ok => setTimeout(ok, ms)); if (s.list !== l || !drawn().some(d => d.root.isConnected !== false)) return;   // removed again, loaded into, or left
        const n = Object.assign(fresh(), { late: true }); try { do await page(n); while (!n.over && n.rows.length < l.rows.length) } catch (e) { if (lost(l, e)) return; continue }
        const same = a => JSON.stringify([a.rows.map(r => r.id), a.over]); if (s.list === l && !l.on && same(n) !== same(l)) { s.list = l = n; repaint() }
      }
      l.late = false; if (!l.rows.length && !l.over && !l.on) l.why = "net"; fill();
    }

    // what a load did, in one line, and the files it left out, each with why
    function told(to, r) {
      const parts = ["added", "changed", "same", "kept", "apart"].filter(k => r[k]).map(k => say(k, { n: r[k] })); if (r.out) parts.push(say("out", { n: r.out }));
      if (parts.length) add(to, "p", "shell-create-hint", parts.join(" \u00b7 "));
      if (r.skipped) line(to, "skipped", { kinds: r.skipped });
      if (r.left && r.left.length) leftOut(to, r.left, r.out);
    }
    function leftOut(to, list, n) {
      const d = add(to, "details", "shell-intake-left"); add(d, "summary", "", say("left", { n: n }));
      const ul = add(d, "ul", ""); list.slice(0, 200).forEach(y => { const li = add(ul, "li", ""); add(li, "span", "shell-intake-path", y.path); add(li, "span", "shell-create-hint", say("why_" + y.why)) });
    }
    function chooser(to) {
      const b = add(to, "div", "shell-moves"); picker(b, "choose"); picker(b, "folder", true);
      line(to, "which"); line(to, "private");
    }

    function paint() {
      const rec = s.rec; own.tick = own.fill = null;
      root.replaceChildren(); if (!rec) { if (s.none) line(root, "why_" + s.none); return }
      const box = add(root, "div", "shell-intake-box");
      if (rec.ended) { line(box, "removed", null, "shell-intake-said"); if (s.why) line(box, "why_" + s.why, null, "shell-fileto-said"); if (rec.may) press(add(box, "div", "shell-moves"), "back", back, true).disabled = !!s.busy; return }
      if (rec.may) desktop(box); else box.remove();
      inside(root);
      if (rec.may) removal(root);
    }
    function desktop(box) {
      const f = formOf(s.form), rec = s.rec;
      if (s.step === "opening") { line(box, "opening", { name: s.name }, "shell-intake-said"); add(box, "progress", "shell-intake-bar"); press(add(box, "div", "shell-moves"), "cancel", close); return }
      if (s.step === "loading") {
        const said = add(box, "p", "shell-intake-said"), bar = add(box, "progress", "shell-intake-bar"), sum = add(box, "p", "shell-create-hint"); bar.max = s.run.of;
        own.tick = () => { said.textContent = say(s.stop ? "stopping" : "going", s.run); bar.value = s.run.done; sum.textContent = ["added", "changed", "same", "kept", "apart", "out"].filter(k => s.run[k]).map(k => say(k, { n: s.run[k] })).join(" \u00b7 ") }; own.tick();
        press(add(box, "div", "shell-moves"), "stop", () => s.halt()).disabled = !!s.stop; line(box, "keep_open"); return;
      }
      if (s.step === "pick") {
        const g = s.got, l1 = add(box, "label", "shell-create-field"); add(l1, "span", "shell-create-label", say("looks", { name: s.name }));
        const sel = add(l1, "select", "shell-create-select"); x.forms.forEach(y => { const op = add(sel, "option", "", String(y.name)); op.value = String(y.key) }); sel.value = f.key; sel.addEventListener("change", () => choose(sel.value));
        if (g.unsure) { const l2 = add(box, "label", "shell-create-field"); add(l2, "span", "shell-create-label", say("first")); const s2 = add(l2, "select", "shell-create-select"); ["d", "m"].forEach(k => { const op = add(s2, "option", "", say("first_" + k)); op.value = k }); s2.value = s.first; s2.addEventListener("change", () => choose(s.form, s2.value)) }
        const v = { n: g.units, unit: unit(f, g.units), from: x.day(g.from), to: x.day(g.to) };
        line(box, !g.units ? "nothing" : !g.from ? "found" : g.from === g.to ? "found_day" : "found_days", v, "shell-intake-said");
        if (f.hint) add(box, "p", "shell-create-hint", String(f.hint));
        if (g.kinds.length) line(box, "skipped", { kinds: kinds() });
        const left = s.bad.concat(g.left); if (left.length) leftOut(box, left, left.length);
        if (s.why) line(box, "why_" + s.why, null, "shell-fileto-said");
        const b = add(box, "div", "shell-moves"); if (g.units && !rec.shared) press(b, "load", () => start(0), true, v); press(b, "other", close); line(box, rec.shared ? "shared" : "private"); return;
      }
      const r = s.run || rec.run, gone = !s.run && rec.run && rec.run.state === "going";
      if (gone && Date.now() - Math.min(rec.at, s.seen.since) < GONE_MS) { line(box, "elsewhere", r, "shell-intake-said"); clearTimeout(s.timer); s.timer = setTimeout(() => { if (drawn().some(d => d.root.isConnected !== false)) again(true) }, 15000); return }
      if (r) {
        const stopped = gone || s.step === "stopped" || (!s.run && r.state === "stopped");
        line(box, stopped ? "stopped" : "done", Object.assign({ name: s.name }, r), "shell-intake-said"); if (stopped) line(box, "why_" + (s.run ? s.why : gone ? "closed" : r.why)); told(box, r);
      }
      if (s.why && !(r && s.step === "stopped")) line(box, "why_" + s.why, null, "shell-fileto-said");
      if (rec.shared) { line(box, "shared"); return }
      if (s.step === "stopped" && s.desk) { const b = add(box, "div", "shell-moves"); press(b, "go_on", () => start(s.run.done), true); press(b, "other", close); return }
      chooser(box);
    }

    // what is in it, newest first, a page at a time, each read once however many drawings show it
    function fresh() { return { rows: [], cursor: "", on: false, over: false, why: "" } }
    function fill() { drawn().forEach(d => d.fill && d.fill()) }
    function lost(l, e) { if (!barred(e) || s.list !== l) return false; forget(worse(e)); repaint(); return true }   // refused: what is in it is not theirs to see any more
    async function page(l, said) {
      const where = { any: [{ path: "record.kind", op: "in", value: Object.keys(heads) }] }, had = l.rows.length;
      do {   // a page may come back short, or with nothing in it, and still go on; a body is cut at 200 characters unless more is asked for, and a path alone may be longer
        const a = await x.brain.activityRead("find?in=" + id + "&lim=50&body_bytes=8192&fields=" + ["kind"].concat(...Object.values(heads)).filter((k, i, all) => k && all.indexOf(k) === i).join(",") + "&where=" + encodeURIComponent(JSON.stringify(where)) + (l.cursor ? "&cursor=" + encodeURIComponent(l.cursor) : ""));
        for (const r of a.results || []) { const b = read(r.body); if (heads[b.kind]) l.rows.push({ id: r.id, kind: b.kind, body: b }) }
        l.cursor = a.cursor || ""; l.over = !l.cursor; if (said) said();
      } while (!l.over && l.rows.length < had + 25);
    }
    function inside(to) {
      const box = add(to, "div", "shell-intake-in"), l = s.list || (s.list = fresh());
      add(box, "h2", "shell-title", say("inside")); const ul = add(box, "ul", "shell-intake-list"), foot = add(box, "div", "shell-moves"); let n = 0;
      const row = r => { const li = add(ul, "li", ""), h = heads[r.kind], a = add(li, "a", "", String(r.body[h[0]] || say("unnamed"))); a.href = x.href(r.id) || "#"; add(li, "span", "shell-create-hint", x.day(String(r.body[h[1]] || ""))) };
      own.fill = () => {   // the rows this drawing has not shown yet, and what stands under them
        for (; n < l.rows.length; n++) row(l.rows[n]);
        foot.replaceChildren(); if (l.why) line(foot, "why_" + l.why);
        if (l.on || (l.late && !l.rows.length)) add(foot, "progress", "shell-intake-bar").setAttribute("aria-label", say("inside")); else if (!l.over) press(foot, "more", next); else if (!l.rows.length) line(foot, "empty");
      };
      async function next() {
        if (l.on) return; l.on = true; l.why = ""; fill();
        try { await page(l, fill) } catch (e) { if (lost(l, e)) return; l.why = "net" }
        l.on = false; fill();
      }
      if (l.rows.length || l.over || l.on || l.why || l.late) own.fill(); else next();
    }
    function removal(to) {
      const box = add(to, "div", "shell-intake-end"); if (s.step === "loading") return;
      if (!s.sure) { press(box, "remove", () => { s.sure = true; repaint() }).classList.add("shell-ref-move-quiet"); return }
      line(box, "remove_sure"); const b = add(box, "div", "shell-moves"); press(b, "remove_yes", leave, true).disabled = !!s.busy; press(b, "cancel", () => { s.sure = false; repaint() }).disabled = !!s.busy;
    }
    paint(); again();   // what is known of it at once, then what is so now
    return root;
  }

  return { draw: draw, load: load, counted: counted, desk: desk, made: made, pieces: pieces, others: others, read: read, GONE_MS: GONE_MS };
})();
if (typeof module !== "undefined") module.exports = shellIntake;
