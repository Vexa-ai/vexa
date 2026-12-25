/* Shell · host.js: the page served at / (Package serves=). It signs in the way the panel does on this origin, gives the Shell's own
   frame (sidebar.js shellFrame.mount, which draws with compose.js) a `brain` to read through, and routes. It draws nothing
   itself and writes no word.

   Sign-in. A tab holding a token (a stand's dev sign-in, sessionStorage brain.token) sends it as a Bearer; any other tab sends
   no Authorization header and the browser's own session cookie (signed in with Google inside the core). A 401 sends the tab to
   the core's Google sign-in, which brings it back here.

   Every read is a core /v1 door, as the person looking:
     GET /v1/health                    the operator's id
     GET /v1/whoami?space=0                    the caller and their groups
     GET /v1/nodes?key=<k>&of=<id>     a record at a key: the operator's (of = the operator) or the person's own (of = them)
     GET /v1/node/<id>                 a record by id
     GET /v1/walk?kind=in&dir=in       what is filed in a collection
     GET /v1/find?kind=<Type>          a Type's records, newest first
     POST /api/connections/<name>      a Connection's declared call, bound to one record (a page's connection read; door())
     GET /api/connections/<name>/<call>/<node>/<value>   a recording's bytes, played by the media element (media())
   No route or tool of its own. A projection read is answered here from one GET /v1/node read (project(), below).
   The one write, as the person: POST /v1/batch with the ops a press makes (sidebar.js themeOps), checked by the core.

   Routes, all on this one path:
     /?t=<Type>    the records of a Type the sidebar lists, newest first
     /?o=<id>      one record, drawn by compose.js from its Type's composition
     /?p=settings  the Shell's own Settings page (sidebar.js mount().settings)
   A link of another shape (/panel/o/<id>, /?n=<id>, /?o=<not an id>) never lands somewhere else in silence: an id in it is opened
   as a record, and with none, or none found, the page says the link opens nothing.
*/
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.shellHost = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";
  var FILES = "{/*shell-at*/}";   // where the Shell's files are served: Package("Shell", serves=...) in package.py, written in by pkg
  var HERE = FILES || "/";        // the panel's own address: the same
  var SENT_LOOKS = [1500, 3000, 5000, 8000, 12000, 20000, 30000, 45000, 60000];   // after Send bot: when the list is read again
  var LIST_MAX = 50;                    // one page of a Type's records
  var MORE_MS = 40000;                  // a next page unanswered this long counts as failed, and is asked again
  // a list's next pages, one read at a time. A read that fails or never answers is asked again by itself, sooner at first; from the
  // third failure the foot says so (o.say("failed")), with a press (press). A refusal is not asked again by itself: 403 says so.
  // An expired cursor (400) is renewed from the first page, again after each page that brought new rows. No cursor: o.done().
  // o: cursor, read(cursor or null) -> page, rows(page) -> how many were new, say(null | "failed" | "denied"), look(), done(), dead(), fresh(), wait(fn, ms) -> cancel
  function pager(o) {
    var cursor = o.cursor, busy = false, renewed = false, failed = 0, cancel = null, over = false, held = false;   // held: refused, so only a press asks again
    var stop = function () { if (cancel) { cancel(); cancel = null } };
    var dead = function () { if (!over && o.dead()) { over = true; stop() } return over };
    var inTime = function (c) {
      return new Promise(function (yes, no) {
        var un = o.wait(function () { no(new Error("late")) }, MORE_MS);
        Promise.resolve().then(function () { return o.read(c) }).then(function (v) { un(); yes(v) }, function (e) { un(); no(e) });
      });
    };
    var bad = function (e) {
      busy = false; if (dead()) return;
      var code = String(e && e.message);
      o.fresh();
      if (code === "400" && !renewed) {
        renewed = true; busy = true;
        return inTime(null).then(function (pg) { busy = false; if (dead()) return; if (pg.cursor) cursor = pg.cursor; o.look() }, bad);
      }
      if (code !== "400") renewed = false;   // the renewing read itself failed: the cursor is still to be renewed
      failed++;
      if (/^(401|403|404|409)$/.test(code)) { held = true; return o.say(code === "403" ? "denied" : "failed") }
      if (failed >= 3) o.say("failed");
      cancel = o.wait(function () { cancel = null; o.look() }, [2000, 5000][failed - 1] || 15000);
    };
    function next() {
      if (busy || dead() || !cursor) return;
      busy = true; stop();
      return inTime(cursor).then(function (pg) {
        busy = false; if (dead()) return;
        failed = 0; o.say(null);
        if (o.rows(pg) > 0) renewed = false;
        cursor = pg.cursor;
        if (cursor) o.look(); else { over = true; o.done() }
      }).then(null, bad);
    }
    return { next: function () { if (!cancel && !held) return next() },   // scrolled into sight: a failed page keeps its own wait
             press: function () { if (dead()) return; held = false; renewed = false; o.say(null); if (!busy) return next() } };
  }
  var LIST_FIRST = 20;                  // the first page: a screen's worth, so the list draws sooner
  var SORT = /^-?[a-z][a-z0-9_]{0,63}$/;   // a list's sort in its link: a field, "-" before it for Z to A
  var STAGE = /^[a-z][a-z0-9_]{0,40}$/, ALL = "all";   // a list's stage tab in its link (st=); "all" shows every stage
  var LATE_MS = 3600000;                // how long a planned call no bot is in stays upcoming once its time came
  var HEAD = { seq: 1, at: 1 };         // a record's own times, from its head: seq orders by creation (Opened), at by last write (Updated)
  var TYPE = /^[A-Z][A-Za-z0-9]{0,63}$/, ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
  var FIND_MOST = 500;                  // a find asked by a page's question: the core's most (list_nodes); its bodies are then read NODES_AT_ONCE to a read
  // who the caller is and their groups, without the spaces list (most of the answer, never read here).
  // The same URL in host.html's early read, so the early read and this one stay one request.
  var WHO = "/whoami?space=0";
  var LINKED_MOST = 500;                // the most records a box reads linked to one record: one page of the core's walk (lim 1..500)
  var NODES_AT_ONCE = 50;               // the core's most ids (or keys) in one GET /v1/nodes (core/api/server.py NODES_MAX)
  var ENDS_AT_ONCE = 20;                // and the most with the linked records' bodies (ends=1, NODES_ENDS_MAX)
  var RELEASE_READ = "&fields=types,uses&facts_limit=1&links_limit=1";   // a release's body is every file; the sidebar reads two fields
  var PINS_KEY = "shell:pins", PIN_FACTS = ["current_group", "pin_order", "unpinned", "theme", "use", "workspace", "brand_name", "brand_name_saved", "onboard"];   // sidebar.js's, read by the early script
  var CONTRACTS = ["components.json", "words.json", "icons.json"];   // the compiled contracts the frame draws with

  // the reads of a page load, by path: the same strings host.html's early script starts (earlyPaths) and the brain asks for
  // a key's record alone: its facts are its own older versions (for a Type they can be hundreds of KB), which nothing here reads
  function keyPath(key) { return "/nodes?key=" + encodeURIComponent(key) + "&of=operator&facts_limit=1&links_limit=1" }
  function ownPath(key, kinds) {
    return "/nodes?key=" + encodeURIComponent(key) + "&of=me&links_limit=200&facts_limit=20"
           + (kinds && kinds.length ? "&fact_kinds=" + kinds.map(encodeURIComponent).join(",") : "");
  }
  function nodePath(id) { return "/node/" + encodeURIComponent(id) + "?facts_limit=20" }   // one record alone (makeBrain's readOne)
  // what a page load reads first, whatever it shows: the operator, the caller, the Packages collection, the viewer's Pins, and
  // a list's Type, or the record, when the address names one
  function earlyPaths(search) {
    var r = route(search), out = ["/health", WHO, keyPath("collection:packages"), ownPath(PINS_KEY, PIN_FACTS)];
    if (r.type) out.push(keyPath("type:" + r.type), keyPath("kind:" + r.type));
    if (r.record) out.push(nodePath(r.record));
    return out;
  }

  function parse(body) {
    if (typeof body === "string") { try { body = JSON.parse(body) } catch (e) { return null } }
    return body && typeof body === "object" && !Array.isArray(body) ? body : null;
  }

  // a record as the core answers it, with its body and its facts' bodies parsed, and its links as sidebar.js reads them
  function record(n) {
    if (!n || typeof n !== "object") return null;
    return { id: String(n.id), rev: n.rev, by: n.by, at: n.at, ended: n.ended, vouched: n.vouched === true, can_change: n.can_change === true, body: n.body,
             facts: (n.facts || []).map(function (f) { return Object.assign({}, f, { body: parse(f.body) || {} }) }),
             links: (n.links || []).map(function (l) { return { id: String(l.id), kind: l.kind, dir: l.dir, by: l.by, readable: l.readable } }) };
  }
  // a record's link up a tree: its first link out whose code is the one the page names (a Frame's up_link, an Entry's view.tree
  // link: the package's own LinkKind code, Parent's), and that the reader may read. The breadcrumb (withUp) and the tree
  // (treePage) find a record's parent by this one rule; the core answers a package's link kind as its number.
  function linkCode(v) { var n = typeof v === "number" ? v : typeof v === "string" && /^\d{1,4}$/.test(v) ? Number(v) : NaN; return n > 0 ? n : NaN }
  function upLink(rec, code) {
    if (!isFinite(code)) return null;
    return ((rec && rec.links) || []).filter(function (l) { return l && l.dir === "out" && Number(l.kind) === code && l.readable !== false })[0] || null;
  }

  // the composition's own read of a record: its name at /name, every field at /fields/<field> (pkg/view.py)
  function readAnswer(rec) {
    var body = rec && parse(rec.body);
    if (!body) return null;
    return { key: rec.id, name: typeof body.name === "string" ? body.name : typeof body.title === "string" ? body.title : undefined, fields: body,   // a call is named by its title
             written_at: typeof rec.at === "string" ? rec.at : undefined };   // when the record was last written: the core's own time (a page's “as of”)
  }

  // a record's own name, as the sidebar takes it (sidebar.js nameOf), then the first required text field its Type names
  function nameOf(body, type) {
    if (!body) return null;
    if (typeof body.name === "string" && body.name) return body.name;
    if (typeof body.title === "string" && body.title) return body.title;
    var lv = type && type.list_view && Array.isArray(type.list_view.name) ? type.list_view.name : [];   // the view's fallbacks: a meeting's code
    for (var i = 0; i < lv.length; i++) if (typeof body[lv[i]] === "string" && body[lv[i]]) return body[lv[i]];
    var fields = (type && type.fields) || {};
    var first = Object.keys(fields).filter(function (f) { return fields[f] && fields[f].required && typeof body[f] === "string" && body[f] })[0];
    return first ? body[first] : null;
  }

  // a sourced Type's record (Meta sourced) is stale once a record it is About changed after it: each such source, with the
  // time it changed (its own write or its newest fact), as one more section at the page's top; nothing when none changed
  function withStale(comp, rec, type, brain) {
    if (!type || type.sourced !== true || !comp || !comp.page) return Promise.resolve(comp);
    var own = Date.parse(rec.at || "");
    return brain.v1("/node/" + encodeURIComponent(rec.id) + "?facts_limit=1&links_limit=100").then(function (n) {
      var ids = ((n && n.links) || []).filter(function (l) { return l.dir === "out" && l.readable && Number(l.kind) === 103 }).map(function (l) { return l.id });
      if (!ids.length || isNaN(own)) return comp;
      var reads = [];
      for (var i = 0; i < ids.length; i += 50) reads.push(brain.v1("/nodes?ids=" + ids.slice(i, i + 50).map(encodeURIComponent).join(",") + "&facts_limit=1&links_limit=1"));
      return Promise.all(reads).then(function (as) {
        var rows = [];
        as.forEach(function (a) { ((a && a.nodes) || []).forEach(function (s) {
          var t = Math.max(Date.parse(s.at || "") || 0, Date.parse(((s.facts || [])[0] || {}).at || "") || 0);
          if (t > own) { var b = parse(s.body) || {}; rows.push({ key: s.id, name: nameOf(b, null) || b.name || b.title || b.kind, sub: new Date(t).toISOString() }) }
        }) });
        if (!rows.length) return comp;
        var st = fillOf("record.stale", { title: shellWords().LABELS.stale, items: rows }); if (!st) return comp;
        var page = Object.assign({}, comp.page, { kids: [st].concat(comp.page.kids || []) });
        return Object.assign({}, comp, { page: page });
      });
    }, function () { return comp });
  }

  // a page in a tree (a Frame's up_link, the link code it walks: 151, Parent): its path up, read one step at a time from the record
  // outward, at most eight steps and never one record twice, the top first; each step's kind is the page's own, so the path
  // opens under the page's own entry (Agents › its parent › the page). A step that cannot be read ends it.
  function withUp(comp, rec, kind, brain) {
    var pg = comp && comp.page, code = pg && pg.p ? linkCode(pg.p.up_link) : NaN;
    if (!isFinite(code) || !rec || !brain || typeof brain.v1 !== "function") return Promise.resolve(comp);
    var seen = {}, path = [], own = (parse(rec.body) || {}).kind;
    seen[String(rec.id).toLowerCase()] = true;
    function step(n) {
      var up = upLink(n, code);
      if (!up || seen[String(up.id).toLowerCase()] || path.length >= 8) return Promise.resolve();
      seen[String(up.id).toLowerCase()] = true;
      return brain.v1("/node/" + encodeURIComponent(String(up.id)) + "?facts_limit=1&links_limit=100").then(function (m) {
        var b = m && parse(m.body); if (!b) return;
        if (own && b.kind !== own) return;   // the path stays among the page's own kind: a root's link out to a doc is not a step
        path.unshift({ key: String(m.id), name: String(b.name || b.title || shellWords().MISSING), kind: kind });
        return step(m);
      }, function () {});
    }
    return brain.v1("/node/" + encodeURIComponent(String(rec.id)) + "?facts_limit=1&links_limit=100").then(step, function () {}).then(function () {
      if (!path.length) return comp;
      var p2 = Object.assign({}, pg.p, { up: path }); delete p2.up_link;
      return Object.assign({}, comp, { page: Object.assign({}, pg, { p: p2 }) });
    }, function () { return comp });
  }
  // the reader's ViewWords (Base's Type): words a group's own space draws a Type with, seeded by that group's package into a
  // Collection only it sees. One find a page load, kept like the words. Every one whose `on` is the Type drawn is merged in a
  // defined order: the lower layer first, then by package name, then by key, each later one over the earlier; the order they are
  // read in never decides. Only words are taken (what pkg's check_view_words allows), so a record written by hand past pkg
  // overrides no component, field or fact kind. Only the install writes one, as it writes Installed: a record counts only when the
  // operator wrote it (vouched, as sidebar.js readInstalled), and only with the package and layer pkg stamps on it, so one made by
  // hand never sorts last and overrides every package.
  var VW_TREE = ["on", "pill", "lately", "waits_title", "waits_empty", "answered_title", "tree_title", "orphans", "empty", "words", "views",
    "band_title", "band", "states", "order", "count", "inbox", "inbox_title", "bottleneck_mark", "inbox_facts"];
  var VW_FRAME = ["chip_on", "chip_words"], VW_SECTION = ["title", "line"], VW_WAITS = ["only", "not_on", "words", "empty"];
  var VW_SHAPES = { checks: ["items", "marks", "seen", "state"], list: ["items", "closed"], band: ["top", "rest"], text: ["text"],
                    queue: ["items", "closed"], owners: ["items", "marks", "reviews"] };
  var VW_FOLLOW = /^[a-z][a-z0-9_]{0,39}(\.[a-z][a-z0-9_]{0,39})?$/, VW_PICK = ["first", "rest", "answered"];
  var VW_SLOT = /^[a-z][a-z_]{0,39}(\.[a-z][a-z_]{0,39})?(\|[a-z][a-z_]{0,39}(\.[a-z][a-z_]{0,39})?){0,3}$/, VW_FIELD = /^[a-z][a-z0-9_]{0,39}$/;
  function vwText(v) { return typeof v === "string" && v.length <= 400 }
  function vwPick(o, keys, ok) { var out = {}; if (isPlain(o)) keys.forEach(function (k) { if (k in o && ok(o[k], k)) out[k] = o[k] }); return out }
  function vwBlock(b) {   // one block, kept only when its shape is the Shell's and every slot it names is that shape's
    if (!isPlain(b) || !VW_SHAPES[b.shape] || !isPlain(b.facts)) return null;
    var facts = vwPick(b.facts, VW_SHAPES[b.shape], function (v) { return typeof v === "string" && VW_SLOT.test(v) });
    if (!Object.keys(facts).length) return null;
    var out = vwPick(b, ["words", "blocks", "labels"], vwText); out.shape = b.shape; out.facts = facts;
    if (b.shares === "on") out.shares = "on"; if (typeof b.by === "string" && VW_FIELD.test(b.by)) out.by = b.by;
    // follow: the field of an item that holds another record's id (or ids), and after a dot the field that names one fact on it;
    // follows: the fact kinds read on the records followed; from: the field of a followed record said as where it is from
    if (typeof b.follow === "string" && VW_FOLLOW.test(b.follow)) {
      out.follow = b.follow;
      if (typeof b.follows === "string" && VW_SLOT.test(b.follows) && b.follows.indexOf(".") < 0) out.follows = b.follows;
      if (typeof b.from === "string" && VW_FIELD.test(b.from)) out.from = b.from;
    }
    if (VW_PICK.indexOf(b.pick) >= 0) out.pick = b.pick;
    if (typeof b.lead === "string" && VW_FIELD.test(b.lead)) out.lead = b.lead;
    if (b.closed_too === "on") out.closed_too = "on";
    return out;
  }
  function vwOrder(a, b) {
    var la = typeof a.layer === "number" ? a.layer : 99, lb = typeof b.layer === "number" ? b.layer : 99;
    return la - lb || String(a.package || "").localeCompare(String(b.package || "")) || String(a._key || "").localeCompare(String(b._key || ""));
  }
  function vwStamped(vw) { return isPlain(vw) && typeof vw.layer === "number" && isFinite(vw.layer) && typeof vw.package === "string" && vw.package !== "" }
  function mergeViewWords(list) {
    var vws = (list || []).filter(vwStamped).slice().sort(vwOrder);
    if (!vws.length) return null;
    var out = { tree: {}, page: { frame: {}, sections: {} }, layers: {} };
    vws.forEach(function (vw) {
      if (typeof vw.role === "string" && VW_FIELD.test(vw.role)) out.role = vw.role;
      Object.assign(out.tree, vwPick(vw.tree, VW_TREE, function (v, k) { return k === "lately" ? typeof v === "number" : k === "views" ? isPlain(v) && typeof v.tree === "string" && typeof v.table === "string" : vwText(v) }));
      var pg = isPlain(vw.page) ? vw.page : {};
      Object.assign(out.page.frame, vwPick(pg.frame, VW_FRAME, vwText));
      if (isPlain(pg.sections)) Object.keys(pg.sections).forEach(function (t) {
        var s = pg.sections[t]; if (!isPlain(s)) return;
        var o = out.page.sections[t] = out.page.sections[t] || {};
        Object.assign(o, vwPick(s, VW_SECTION, vwText));
        var w = vwPick(s.waits, VW_WAITS, vwText); if (Object.keys(w).length) o.waits = Object.assign({}, o.waits, w);
      });
      if (isPlain(vw.layers)) Object.keys(vw.layers).forEach(function (role) {   // a role's blocks are one unit: a later record's replace them
        var bs = (Array.isArray(vw.layers[role]) ? vw.layers[role] : [vw.layers[role]]).map(vwBlock).filter(Boolean).slice(0, 6);
        if (bs.length) out.layers[role] = bs;
      });
    });
    return out;
  }
  // the ViewWords records the install wrote (the operator's, vouched), each body with its key
  function vwRecords(nodes, operator) {
    return (nodes || []).filter(function (n) { return n && n.vouched === true && operator != null && String(n.by) === String(operator) })
      .map(function (n) { var b = parse(n.body); return b && b.kind === "ViewWords" && Object.assign({}, b, { _key: String(n.key || n.id) }) }).filter(Boolean);
  }
  // the ones on a Type: `on` is the Type's key, type:<name>, as pkg compiles it; a bare name is no key
  function vwOn(all, kind) { return (all || []).filter(function (b) { return isPlain(b) && typeof b.on === "string" && b.on === "type:" + kind }) }
  // The find costs a round trip on every page load, so what it found is kept in the tab (sessionStorage shell.viewwords) for
  // VW_TTL, and only while the Installed records are as they were (each one's id and rev, read by the sidebar anyway): an install
  // that seeds new words changes its Installed record, so they show on the next load, not a minute later.
  var VWP = null, VW_CACHE = "shell.viewwords", VW_TTL = 60000;
  function vwStore() { try { return typeof sessionStorage !== "undefined" ? sessionStorage : null } catch (e) { return null } }
  function installedStamp(brain) {
    if (!brain.byKey || !brain.members || !brain.byId) return Promise.resolve("");
    return brain.byKey("collection:packages").then(function (pk) {
      if (!pk) return "";
      return brain.members(pk.id).then(function (ids) { return Promise.all((ids || []).map(function (id) { return brain.byId(id) })) }).then(function (rs) {
        return rs.filter(function (r) { var b = r && parse(r.body); return b && b.kind === "Installed" }).map(function (r) { return r.id + "@" + r.rev }).sort().join(",");
      });
    }).catch(function () { return "" });
  }
  function vwKept(stamp, now) {
    var st = vwStore(), c = null; if (!st) return null;
    try { c = JSON.parse(st.getItem(VW_CACHE)) } catch (e) { return null }
    return isPlain(c) && c.stamp === stamp && typeof c.at === "number" && now >= c.at && now - c.at < VW_TTL && Array.isArray(c.records) ? c.records : null;
  }
  function vwYoung(now) {   // a kept find under VW_TTL, which stands if the stamp is still the same
    var st = vwStore(), c = null; if (!st) return false;
    try { c = JSON.parse(st.getItem(VW_CACHE)) } catch (e) { return false }
    return isPlain(c) && typeof c.at === "number" && now >= c.at && now - c.at < VW_TTL;
  }
  function vwFind(brain) {
    return brain.v1("/find?kind=ViewWords&lim=" + LIST_MAX).then(function (f) {
      var ids = ((f && f.results) || []).map(function (r) { return String(r.id) }).filter(function (id) { return ID.test(id) });
      if (!ids.length) return [];
      return Promise.all([brain.v1("/nodes?ids=" + ids.slice(0, NODES_AT_ONCE).map(encodeURIComponent).join(",") + "&facts_limit=1&links_limit=1"), brain.operator()])
        .then(function (y) { return vwRecords(y[0] && y[0].nodes, y[1]) });
    });
  }
  function vwKeep(stamp, now, records) { var st = vwStore(); try { if (st) st.setItem(VW_CACHE, JSON.stringify({ at: now, stamp: stamp, records: records })) } catch (e) {} }
  function viewWordsOf(brain, kind) {
    if (!VWP) {
      // with no kept find young enough to stand, the find starts now, beside the stamp (the Installed records), not after it
      var now = Date.now(), early = vwYoung(now) ? null : vwFind(brain);
      if (early) early.catch(function () {});
      VWP = installedStamp(brain).then(function (stamp) {
        var kept = vwKept(stamp, now);
        if (kept) return kept;
        return (early || vwFind(brain)).then(function (records) { vwKeep(stamp, now, records); return records });
      }).catch(function () { return [] });
    }
    return VWP.then(function (all) { return mergeViewWords(vwOn(all, kind)) }, function () { return null });
  }
  function viewWordsNewLoad() { VWP = null }   // tests: a page load of its own
  // ── Extension points (pkg's Columns and PagePart, pkg/contributions.py) ──────────────────────────────────────────────────
  // Layers: Core → App (the shared packages) → Custom (an organization's own) → Data; each names only layers below it. Custom
  // extends App at its extension points, and App never names Custom: a package's Contribution record (this package's Type: one
  // kind, a slot field) adds joined columns to another package's list (slot columns, part {joined}) or titled sections to its
  // record page (slot section, part {sections, read?}). The Shell merges them into the Type as it reads it (byKey type:<Name>),
  // so every list and page draws them with no other change. One counts only when the operator wrote it (vouched, as Installed),
  // stamped with package, layer and release by pkg, and only while that package's Installed record is live and names that
  // release: an uninstalled or upgraded-away contribution draws nothing, even before its record is ended. After the Type's
  // own, lower layer first, then package, then key (vwOrder): at most JOINED_CAP joined columns, each key once; each section
  // title once on a page. A slot of another name is not drawn.
  // A home box (slot home, on page:home, pkg's HomeBox) is drawn on the home page (overview.js), never merged into a Type: at most
  // HOME_CAP, each key once, by rank, then layer, package and key; only one that fits the catalog's homebox part, and only while its
  // package is in the viewer's reach (its audience reaches them and their workspace has it on: the sidebar's own test).
  var JOINED_CAP = 6, HOME_CAP = 6, CONTRIB_SLOTS = ["columns", "section", "home"], CTP = null, CONTRIB_TEXT = 80;
  // a contributed label or section title is another package's words with no length cap: plain text (drawn by textContent, as every
  // word the Shell draws), control characters as spaces, CONTRIB_TEXT characters at most
  function contribText(v) {
    if (typeof v !== "string") return null;
    var t = v.replace(/[\u0000-\u001f\u007f-\u009f\u2028\u2029]+/g, " ").replace(/\s+/g, " ").trim();
    return !t ? null : t.length > CONTRIB_TEXT ? t.slice(0, CONTRIB_TEXT - 1).trimEnd() + "\u2026" : t;
  }
  function contribRecords(nodes, operator) {
    return (nodes || []).filter(function (n) { return n && n.vouched === true && !n.ended && operator != null && String(n.by) === String(operator) })
      .map(function (n) { var b = parse(n.body); return b && b.kind === "Contribution" && Object.assign({}, b, { _key: String(n.key || n.id) }) })
      .filter(function (b) { return b && vwStamped(b) && typeof b.release === "string" && CONTRIB_SLOTS.indexOf(b.slot) >= 0 && typeof b.on === "string" && isPlain(b.part) });
  }
  // {package: release} of every live Installed record the operator wrote
  function installedReleases(brain) {
    return Promise.all([brain.byKey("collection:packages"), brain.operator()]).then(function (y) {
      var pk = y[0], op = y[1];
      if (!pk || !brain.members) return {};
      return brain.members(pk.id).then(function (ids) { return Promise.all((ids || []).map(function (id) { return brain.byId(id) })) }).then(function (rs) {
        var out = {};
        rs.forEach(function (r) { var b = r && parse(r.body); if (b && b.kind === "Installed" && !r.ended && r.vouched === true && String(r.by) === String(op) && typeof b.package === "string") out[b.package] = String(b.release) });
        return out;
      });
    });
  }
  function contribLive(list, releases) { return (list || []).filter(function (c) { return releases && releases[c.package] === c.release }) }
  // the live contributions, read once a page load (a brain of its own: a load of its own)
  function contributionsOf(brain) {
    if (!CTP || CTP.brain !== brain) {
      var p = brain.v1("/find?kind=Contribution&lim=" + LIST_MAX).then(function (f) {
        var ids = ((f && f.results) || []).map(function (r) { return String(r.id) }).filter(function (id) { return ID.test(id) });
        if (!ids.length) return [];
        return Promise.all([brain.v1("/nodes?ids=" + ids.slice(0, NODES_AT_ONCE).map(encodeURIComponent).join(",") + "&facts_limit=1&links_limit=1"), brain.operator(), installedReleases(brain),
                            typeof brain.packagesOff === "function" ? Promise.resolve(brain.packagesOff()).catch(function () { return [] }) : []])
          .then(function (y) { return contribLive(contribRecords(y[0] && y[0].nodes, y[1]), y[2]).filter(function (c) { return (y[3] || []).indexOf(c.package) < 0 }) });   // a package the workspace switched off adds nothing to another's page
      }).catch(function () { return [] });
      CTP = { brain: brain, p: p };
    }
    return CTP.p;
  }
  // the home boxes the viewer may be shown: reach, the package names the sidebar found in their reach (null: none is shown)
  function homeBoxesOf(list, reach) {
    var cat = catalogOf(), keys = {};
    if (!Array.isArray(reach) || !cat || typeof cat.misfit !== "function" || cat.parts.indexOf("homebox") < 0) return [];
    return (list || []).filter(function (c) { return c.slot === "home" && c.on === "page:home" && reach.indexOf(c.package) >= 0 && !cat.misfit("homebox", c.part) })
      .sort(function (a, b) { return (typeof a.part.rank === "number" ? a.part.rank : 500) - (typeof b.part.rank === "number" ? b.part.rank : 500) || vwOrder(a, b) })
      .filter(function (c) { if (keys[c.part.key]) return false; keys[c.part.key] = true; return true })
      .slice(0, HOME_CAP)
      .map(function (c) { return { key: c.part.key, package: c.package, part: Object.assign({}, c.part, { title: contribText(c.part.title) || c.part.key }) } });
  }
  function contribRead(node, rn) {   // a section's view.<field> ({read: "pv"}) names its own part's read, never the page's
    if (Array.isArray(node)) return node.map(function (x) { return contribRead(x, rn) });
    if (!isPlain(node)) return node;
    if (node.read === "pv" && typeof node.of === "string" && Object.keys(node).length === 2) return rn ? { read: rn, of: node.of } : { read: "it", of: "/none" };
    var out = {}; Object.keys(node).forEach(function (k) { out[k] = contribRead(node[k], rn) }); return out;
  }
  function sectionTitles(node, out) {
    if (isPlain(node)) { if (node.c === "section" && isPlain(node.p) && typeof node.p.title === "string") out[node.p.title] = true; (node.kids || []).forEach(function (k) { sectionTitles(k, out) }) }
    return out;
  }
  // a Type's body with the contributions on it merged in (a copy; the body itself when none is on it)
  function withContributions(body, list) {
    if (!isPlain(body) || body.kind !== "Type" || typeof body.name !== "string") return body;
    var on = "type:" + body.name, mine = (list || []).filter(function (c) { return c.on === on }).sort(vwOrder);
    if (!mine.length) return body;
    var out = JSON.parse(JSON.stringify(body));
    var cols = mine.filter(function (c) { return c.slot === "columns" && joinedSpec({ joined: c.part.joined }) });
    if (cols.length) {
      var lv = isPlain(out.list_view) ? out.list_view : (out.list_view = {});
      var own = joinedSpec(lv), joins = own ? [own] : [], keys = {}, n = 0;
      if (own) own.columns.forEach(function (c) { if (isPlain(c)) { keys[c.key] = true; n++ } });
      cols.forEach(function (c) {
        var j = c.part.joined, keep = j.columns.filter(function (x) {
          if (!isPlain(x) || !SORT.test(String(x.key)) || keys[x.key] || n >= JOINED_CAP) return false;
          keys[x.key] = true; n++; return true;
        }).map(function (x) { return "label" in x ? Object.assign({}, x, { label: contribText(x.label) || String(x.key) }) : x });
        if (keep.length) joins.push({ kind: j.kind, by: j.by, match: j.match, columns: keep });
      });
      if (joins.length === 1) lv.joined = joins[0];
      else if (joins.length > 1) lv.joined = Object.assign({}, joins[0], { columns: [].concat.apply([], joins.map(function (j) { return j.columns })), joins: joins });
    }
    var comp = out.composition, page = isPlain(comp) && isPlain(comp.page) && Array.isArray(comp.page.kids) && isPlain(comp.reads) ? comp.page : null;
    if (page) {
      var titles = sectionTitles(page, {}), at = 0;
      mine.filter(function (c) { return c.slot === "section" && Array.isArray(c.part.sections) }).forEach(function (c) {
        var kids = c.part.sections.map(function (s) {
          var t = isPlain(s) && isPlain(s.p) ? contribText(s.p.title) : null;
          return t ? Object.assign({}, s, { p: Object.assign({}, s.p, { title: t }) }) : null;
        }).filter(function (s) {
          if (!s || s.c !== "section" || titles[s.p.title]) return false;
          titles[s.p.title] = true; return true;
        });
        if (!kids.length) return;
        var rn = null;
        if (isPlain(c.part.read)) {
          rn = "part" + (at++); var pname = c._key;   // its key, contribution:<folder>/<name>: no Type's projection is named so
          out.projections = Object.assign({}, isPlain(out.projections) ? out.projections : {}); out.projections[pname] = c.part.read;
          comp.reads[rn] = { call: "projection", args: { name: pname, params: { key: { subject: true } } }, watch: true };
        }
        kids.forEach(function (s) { page.kids.push(contribRead(s, rn)) });
      });
    }
    return out;
  }
  // a Type record as read, with the contributions on it merged into its body; as it is when none, or when they cannot be read
  function typeWithContributions(brain, rec) {
    var b = rec && parse(rec.body);
    if (!b || b.kind !== "Type" || !rec.vouched) return Promise.resolve(rec);
    return contributionsOf(brain).then(function (list) {
      var m = withContributions(b, list);
      return m === b ? rec : Object.assign({}, rec, { body: JSON.stringify(m) });
    }, function () { return rec });
  }
  // a slot's sources, split on |: each a fact kind (every one of its facts) or kind.key (the newest such fact's key: a snapshot)
  function vwSources(slot) { return String(slot || "").split("|").filter(Boolean).map(function (s) { var p = s.split("."); return { kind: p[0], key: p[1] || null } }) }
  function vwKinds(blocks) {
    var ks = []; blocks.forEach(function (b) { Object.keys(b.facts).forEach(function (s) { vwSources(b.facts[s]).forEach(function (x) { if (ks.indexOf(x.kind) < 0) ks.push(x.kind) }) }) });
    return ks;
  }
  function vwInner(f) { var b = f.body || {}; return isPlain(b.body) ? b.body : b }
  // the rows a block reads, from a record's facts (newest first): {slot, id, json, by, at}; a key that holds a list gives a row each
  function vwRows(block, facts) {
    var out = [];
    Object.keys(block.facts).forEach(function (slot) {
      vwSources(block.facts[slot]).forEach(function (src) {
        var of = facts.filter(function (f) { return (f.body || {}).kind === src.kind });
        if (src.key) of = of.slice(0, 1);
        of.forEach(function (f) {
          var x = vwInner(f), vals = src.key ? (Array.isArray(x[src.key]) ? x[src.key] : [x[src.key]]) : [x];
          vals.filter(isPlain).forEach(function (v) { out.push({ slot: slot, id: v.id == null ? "" : String(v.id), json: JSON.stringify(src.key ? v : Object.assign({ _kind: src.kind }, v)), by: f.by == null ? "" : String(f.by), at: f.at }) });
        });
      });
    });
    return out;
  }
  // a block's follow: the ids its items name in the follow field (a text or a list), each read once for every block of the page
  function vwFollowIds(block, facts) {
    if (!block.follow) return [];
    var fld = block.follow.split(".")[0], ids = [];
    vwRows(block, facts).filter(function (r) { return r.slot === "items" }).forEach(function (r) {
      var j = parse(r.json) || {}, v = j[fld];
      (Array.isArray(v) ? v : [v]).forEach(function (x) { x = x == null ? "" : String(x).toLowerCase(); if (ID.test(x) && ids.indexOf(x) < 0) ids.push(x) });
    });
    return ids;
  }
  // the records followed, as rows of the slot "follow": {key, name, from, facts: [{kind, id?, ..., at, by}]}, json, one per record
  function vwFollowRows(block, nodes) {
    var kinds = vwSources(block.follows || "").map(function (x) { return x.kind });
    var mine = {}; vwFollowIds(block, block._facts || []).forEach(function (id) { mine[id] = true });
    return nodes.filter(function (o) { return mine[String(o.id).toLowerCase()] }).map(function (o) {
      var ob = parse(o.body) || {};
      var fs = (o.facts || []).filter(function (f) { return kinds.indexOf((f.body || {}).kind) >= 0 }).slice(0, 200).map(function (f) {
        return Object.assign({ _kind: (f.body || {}).kind, _at: f.at, _by: f.by == null ? "" : String(f.by) }, vwInner(f)) });
      var v = { key: String(o.id), name: typeof ob.name === "string" ? ob.name : "", from: block.from && typeof ob[block.from] === "string" ? ob[block.from] : "", facts: fs };
      return { slot: "follow", id: String(o.id), json: JSON.stringify(v), by: "", at: o.at };
    });
  }
  // every block's followed records in one read: the ids of them all, with the union of the kinds they follow
  function vwFollow(brain, blocks, facts) {
    var ids = [], kinds = [];
    blocks.forEach(function (b) {
      if (!b.follow) return;
      vwFollowIds(b, facts).forEach(function (id) { if (ids.indexOf(id) < 0) ids.push(id) });
      vwSources(b.follows || "").forEach(function (x) { if (kinds.indexOf(x.kind) < 0) kinds.push(x.kind) });
    });
    if (!ids.length) return Promise.resolve([]);
    return brain.v1("/nodes?ids=" + ids.slice(0, NODES_AT_ONCE).map(encodeURIComponent).join(",") + (kinds.length ? "&fact_kinds=" + kinds.join(",") + "&facts_limit=200" : "&facts_limit=1") + "&links_limit=1")
      .then(function (a) { return ((a && a.nodes) || []).map(record).filter(Boolean) }, function () { return [] });
  }
  // a checks block's shares: the items on other records of its Type that name this one an owner, met or not by it (a mark by it)
  function vwShares(brain, block, rec, body) {
    var ik = vwSources(block.facts.items)[0], mk = vwSources(block.facts.marks)[0], by = block.by || "by";
    if (block.shares !== "on" || !ik) return Promise.resolve([]);
    var kinds = [ik.kind].concat(mk ? [mk.kind] : []);
    return brain.v1("/find?kind=" + encodeURIComponent(String(body.kind)) + "&lim=" + LIST_MAX).then(function (f) {
      var ids = ((f && f.results) || []).map(function (r) { return String(r.id) }).filter(function (id) { return ID.test(id) && id !== String(rec.id) });
      if (!ids.length) return [];
      return brain.v1("/nodes?ids=" + ids.slice(0, NODES_AT_ONCE).map(encodeURIComponent).join(",") + "&fact_kinds=" + kinds.join(",") + "&facts_limit=100&links_limit=1").then(function (a) {
        var out = [], me = String(rec.id).toLowerCase();
        ((a && a.nodes) || []).map(record).filter(Boolean).forEach(function (o) {
          var ob = parse(o.body) || {}, marked = {}, seen = {};
          if (mk) o.facts.forEach(function (f) { var x = vwInner(f); if ((f.body || {}).kind === mk.kind && String(x[by] || "").toLowerCase() === me) marked[String(x[ik.kind])] = true });
          o.facts.forEach(function (f) { var x = vwInner(f); if ((f.body || {}).kind !== ik.kind || !has(x.id) || seen[x.id]) return; seen[x.id] = true;
            var own = Array.isArray(x.owner) ? x.owner : has(x.owner) ? [x.owner] : [];
            if (own.some(function (w) { return String(w).toLowerCase() === me })) out.push({ key: o.id, name: String(ob.name || ""), id: String(x.id), check: (has(x.num) ? String(x.num) + " · " : "") + String(x.check || ""), marked: marked[String(x.id)] ? "yes" : "no" }) });
        });
        return out;
      });
    }).catch(function () { return [] });
  }
  // a record's page with its reader's ViewWords: the frame's chip words, sections retitled with a line under them and the words and
  // whose-waits of their Waits; and on top, the blocks its role's layers entry names, each a Layer drawn from the facts it names
  function withViewWords(comp, vw, rec, body, brain) {
    if (!vw || !comp || !comp.page || comp.page.c !== "frame") return Promise.resolve(comp);
    var secs = vw.page.sections;
    var kids = (comp.page.kids || []).map(function (k) {
      var o = k && k.c === "section" && k.p && isPlain(secs[k.p.title]) ? secs[k.p.title] : null; if (!o) return k;
      var kk = (k.kids || []).map(function (x) { return x && x.c === "waits" && isPlain(o.waits) ? Object.assign({}, x, { p: Object.assign({}, x.p, o.waits) }) : x });
      if (typeof o.line === "string") kk = [{ c: "text", p: { value: o.line } }].concat(kk);
      return Object.assign({}, k, { p: Object.assign({}, k.p, typeof o.title === "string" ? { title: o.title } : {}), kids: kk });
    });
    var fp = Object.assign({}, comp.page.p, vw.page.frame);
    var drawn = function (layer) { return Object.assign({}, comp, { page: Object.assign({}, comp.page, { p: fp, kids: (layer ? [layer] : []).concat(kids) }) }) };
    var role = vw.role ? body[vw.role] : null, blocks = typeof role === "string" && Array.isArray(vw.layers[role]) ? vw.layers[role] : null;
    if (!blocks) return Promise.resolve(drawn(null));
    var you = typeof vw.tree.on === "string" ? vw.tree.on : "";
    var mine = brain.v1("/nodes?ids=" + encodeURIComponent(rec.id) + "&fact_kinds=" + vwKinds(blocks).join(",") + "&facts_limit=200&links_limit=1")
      .then(function (a) { return record(((a && a.nodes) || [])[0]) || rec }, function () { return rec });
    var followed = mine.then(function (m) { return vwFollow(brain, blocks, (m && m.facts) || []) });
    return Promise.all([mine, followed].concat(blocks.map(function (b) { return vwShares(brain, b, rec, body) }))).then(function (y) {
      var facts = (y[0] && y[0].facts) || [];
      return drawn({ c: "section", p: { title: role, look: "bare", quiet: "on" }, kids: blocks.map(function (b, i) {
        var rows = vwRows(b, facts);
        if (b.follow) rows = rows.concat(vwFollowRows(Object.assign({ _facts: facts }, b), y[1]));
        return { c: "layer", p: { role: role, block: JSON.stringify(b), you: you, rows: rows, shares: y[i + 2] } } }) });
    });
  }
  // a list drawn as a tree (an Entry's view.tree)
  // view.tree.inbox_facts: queued|dequeued|bottleneck|board.<field>, four fact kinds in that order, the board's with the field that
  // holds what blocks nothing (pkg/load.py tree_ok). The Shell knows none of its own, so a tree that names none has no inbox facts.
  // The kinds, each without its field; inboxBoardField gives the board's field, or null
  function inboxSplit(tv) {
    var ks = typeof tv.inbox_facts === "string" ? tv.inbox_facts.split("|") : [], K = /^[a-z][a-z_]{0,39}$/;
    return ks.length === 4 && ks.slice(0, 3).every(function (k) { return K.test(k) }) && /^[a-z][a-z_]{0,39}(\.[a-z][a-z_]{0,39})?$/.test(ks[3]) ? ks : [];
  }
  function inboxFacts(tv) { return inboxSplit(tv).map(function (k) { return k.split(".")[0] }) }
  function inboxBoardField(tv) { var ks = inboxSplit(tv); return ks.length && ks[3].indexOf(".") > 0 ? ks[3].split(".")[1] : null }
  // a tree is read in two steps that start together: the ids of every record of the Type (at most ten pages of the core's find),
  // and the reader's ViewWords, which name the inbox's fact kinds; then the records, each with its tree link and its wait and answer
  // facts, read in full (a tree is whole or it misleads), NODES_AT_ONCE to a read, the reads side by side
  function treeIds(brain, kind) {
    var ids = [];
    function page(cursor, n) {
      return brain.v1("/find?kind=" + encodeURIComponent(kind) + "&lim=" + LIST_MAX + (cursor ? "&cursor=" + encodeURIComponent(cursor) : "")).then(function (f) {
        ((f && f.results) || []).forEach(function (r) { if (ids.indexOf(r.id) < 0) ids.push(r.id) });
        return f && f.cursor && n < 9 ? page(f.cursor, n + 1) : null;
      });
    }
    return page(null, 0).then(function () { return ids });
  }
  function treeNodes(brain, ids, tv) {
    var kinds = [tv.wait || "wait", tv.answer || "answer", "log", "closed"].concat(inboxFacts(tv)).filter(function (k) { return /^[a-z_]{1,40}$/.test(k) });
    var parts = []; for (var i = 0; i < ids.length; i += NODES_AT_ONCE) parts.push(ids.slice(i, i + NODES_AT_ONCE));
    return Promise.all(parts.map(function (part) {
      return brain.v1("/nodes?ids=" + part.map(encodeURIComponent).join(",") + "&fact_kinds=" + kinds.join(",") + "&facts_limit=200&links_limit=100")
        .then(function (a) { return ((a && a.nodes) || []).map(record).filter(Boolean) });
    })).then(function (all) { return [].concat.apply([], all) });
  }
  // a list's Type as the install wrote it (the operator's, vouched), its projections kept for the page's reads; else null
  function typeRead(brain, kind) {
    return Promise.all([brain.byKey("type:" + kind), brain.operator()]).then(function (r) {
      var t = r[0], b = t && parse(t.body);
      var ok = t && t.vouched && String(t.by) === String(r[1]) && b && b.kind === "Type";
      if (ok && b.projections && typeof b.projections === "object" && brain.projections) Object.assign(brain.projections, b.projections);
      return ok ? b : null;
    });
  }
  // a list drawn as a tree (an Entry's view.tree), read for its page: its Type; then at once the reader's ViewWords and the ids of
  // its records; then the records. -> {type, tv, recs}, or null for a list that is no tree. One find of the Type's records, never a
  // first page of the plain list besides it (start: the first load starts it beside the sidebar)
  function treeLoad(brain, kind) {
    return typeRead(brain, kind).then(function (t) {
      var tv0 = t && isPlain(t.list_view) && isPlain(t.list_view.tree) ? t.list_view.tree : null;
      if (!tv0) return null;
      return Promise.all([viewWordsOf(brain, kind), treeIds(brain, kind)]).then(function (y) {
        var tv = y[0] && isPlain(y[0].tree) ? Object.assign({}, tv0, y[0].tree, { link: tv0.link }) : tv0;   // the reader's words, never its link
        return treeNodes(brain, y[1], tv).then(function (recs) { return { type: t, tv: tv, recs: recs } });
      });
    });
  }
  // the tree's page: the band on top (the oldest open wait that blocks work, from every
  // wait in the tree); then what waits on the one view.tree.on names, oldest first, answerable in place; the answers
  // given lately, folded; then one line per record under its parent with its state. A fact's body is the record's
  // {kind, body: {...}} (agent_log), or its fields flat.
  function treePage(label, recs, tv, kind, view) {
    var L = shellWords().LABELS, MISS = shellWords().MISSING, code = linkCode(tv.link), on = typeof tv.on === "string" ? tv.on : null;
    var str = function (v) { return v == null ? "" : typeof v === "string" ? v : typeof v === "number" ? String(v) : "" };
    var inner = function (f) { var b = f.body || {}; return isPlain(b.body) ? b.body : b };
    var waits = [], answers = [], openOn = {}, lastOf = {};
    recs.forEach(function (rec) {
      var b = parse(rec.body) || {}, last = Date.parse(rec.at) || 0;
      (rec.facts || []).forEach(function (f) {
        var k = (f.body || {}).kind, x = inner(f), t = Date.parse(f.at) || 0; if (t > last) last = t;
        if (k === (tv.answer || "answer") && has(x.wait)) answers.push({ wait: str(x.wait), option: str(x.option), words: str(x.words), by: str(f.by), at: str(f.at) });
        if (k === (tv.wait || "wait") && has(x.id)) waits.push({ id: str(x.id), what: str(x.what) || MISS, on: str(x.on), at: str(x.since) || str(f.at),
                                                               options: JSON.stringify(Array.isArray(x.options) ? x.options : []), key: rec.id, name: str(b.name) || MISS,
                                                               blocks: isPlain(x.blocks) && has(x.blocks.kind) ? JSON.stringify(x.blocks) : "", wkey: str(x.wkey) });
      });
      lastOf[rec.id] = last;
    });
    answers.sort(function (a, c) { return (Date.parse(c.at) || 0) - (Date.parse(a.at) || 0) });   // newest first
    var done = {}; answers.forEach(function (a) { done[a.wait] = done[a.wait] || a });
    var seen = {}; waits = waits.filter(function (w) { var k = w.key + "|" + w.id; if (seen[k]) return false; return (seen[k] = true) });
    var mine = waits.filter(function (w) { return !on || w.on === on });
    mine.forEach(function (w) { if (!done[w.id]) openOn[w.key] = (openOn[w.key] || 0) + 1 });
    // the reader's inbox: one queue on the node whose role is view.tree.inbox, its
    // newest queued or dequeued fact per (node, wait), in rank order (its place on the critical path); a wait answered or
    // closed on its node leaves it. The wait itself is read from the node that raised it.
    var IF = inboxFacts(tv), IB = inboxBoardField(tv), hub = typeof tv.inbox === "string" && IF.length ? recs.filter(function (r) { return str((parse(r.body) || {})[tv.role]) === tv.inbox })[0] : null;
    var shut = {}; recs.forEach(function (rec) { (rec.facts || []).forEach(function (f) { if ((f.body || {}).kind === "closed" && has(inner(f).id)) shut[str(inner(f).id)] = true }) });
    var byKey = {}; waits.forEach(function (w) { byKey[w.key + "|" + w.id] = w });
    var inbox = null, band = [], older = [];
    if (hub) {
      var qseen = {}; inbox = [];
      (hub.facts || []).forEach(function (f) {   // newest first: the first per (node, wait) stands
        var k = (f.body || {}).kind, q = inner(f); if ((k !== IF[0] && k !== IF[1]) || !has(q.node) || !has(q.wait)) return;
        var qk = str(q.node) + "|" + str(q.wait); if (qseen[qk]) return; qseen[qk] = true;
        var w = byKey[qk]; if (k === IF[1] || !w || done[w.id] || shut[w.id]) return;
        var rank = parseInt(q.rank, 10); inbox.push(Object.assign({}, w, { rank: isFinite(rank) ? rank : 1e6, why: str(q.why) }));
      });
      inbox.sort(function (a, c) { return a.rank - c.rank || (Date.parse(a.at) || 0) - (Date.parse(c.at) || 0) });
      inbox = inbox.map(function (w) { var x = Object.assign({}, w); delete x.rank; return x });
      // the bottleneck is the wait clock's (a bottleneck fact the queue's node carries), never worked out here;
      // what blocks nothing and is older comes from the newest board fact, when there is one, in the field inbox_facts names
      var bf = (hub.facts || []).filter(function (f) { return (f.body || {}).kind === IF[2] })[0], bx = bf ? inner(bf) : null;
      if (bx && has(bx.wait) && !done[str(bx.wait)] && !shut[str(bx.wait)]) {
        var bw = byKey[str(bx.node) + "|" + str(bx.wait)] || {};
        band = [Object.assign({ id: str(bx.wait), what: str(bx.what) || MISS, on: str(bx.on), at: str(bx.since), key: str(bx.node), name: "", options: "[]", blocks: "" }, bw, { at: str(bx.since) || bw.at })];
        var bd = (hub.facts || []).filter(function (f) { return (f.body || {}).kind === IF[3] })[0], nb = bd && IB && Array.isArray(inner(bd)[IB]) ? inner(bd)[IB] : [];
        older = nb.filter(function (r) { return isPlain(r) && has(r.what) && Date.parse(r.since) < Date.parse(band[0].at) && !done[str(r.wait)] })
          .map(function (r) { return { what: str(r.what), at: str(r.since) } });
      }
    }
    if (inbox && band.length && typeof tv.bottleneck_mark === "string")   // the band's wait in the inbox says so, not a second copy of it
      inbox = inbox.map(function (w) { return w.id === band[0].id && w.key === band[0].key ? Object.assign({}, w, { mark: tv.bottleneck_mark }) : w });
    var open = inbox || mine.filter(function (w) { return !done[w.id] }), lately = mine.filter(function (w) { return done[w.id] })
      .sort(function (a, c) { return (Date.parse(done[c.id].at) || 0) - (Date.parse(done[a.id].at) || 0) }).slice(0, Number(tv.lately) || 5);
    var nodes = recs.map(function (rec) {
      var b = parse(rec.body) || {}, up = upLink(rec, code);
      return { key: rec.id, name: str(b.name) || MISS, parent: up ? String(up.id) : "", role: str(b[tv.role]), sub: str(b[tv.sub]),
               open: String(openOn[rec.id] || 0), at: lastOf[rec.id] ? new Date(lastOf[rec.id]).toISOString() : "", ended: rec.ended ? "on" : "" };
    });
    var words = typeof tv.words === "string" ? tv.words : "", now = Date.now();
    var working = nodes.filter(function (x) { return !Number(x.open) && x.at && now - Date.parse(x.at) < 15 * 60000 }).length;
    var kids = [
      { c: "section", p: { title: str(tv.band_title) || MISS, look: "bare", quiet: "on" }, kids: [
        { c: "waits", p: { look: "band", pick: "first", items: band, older: older, answers: answers, band: str(tv.band), you: on || "", words: words, empty: "" } }] },
      { c: "section", p: { title: str(inbox ? tv.inbox_title || tv.waits_title : tv.waits_title) || MISS, look: "plain", count: String(open.length) }, kids: [
        { c: "waits", p: Object.assign(on ? { only: on } : {}, { items: open, answers: answers, order: inbox ? "given" : "oldest", answered: "hide", words: words, empty: str(tv.waits_empty) || L.none || MISS }) }] },
      { c: "section", p: { title: str(tv.tree_title) || label, look: "plain", count: String(nodes.length) }, kids: [
        { c: "tree", p: { nodes: nodes, states: str(tv.states), order: str(tv.order), orphans: str(tv.orphans) || MISS, empty: str(tv.empty) || L.none || MISS } }] }];
    if (lately.length) kids.splice(2, 0, { c: "section", p: { title: str(tv.answered_title) || MISS, look: "plain", quiet: "on", fold: "on", count: String(lately.length) }, kids: [
      { c: "waits", p: Object.assign(on ? { only: on } : {}, { items: lately, answers: answers, words: words, presses: "off" }) }] });
    var fp = { title: label }; if (view && typeof view.about === "string") fp.lede = view.about;
    if (typeof tv.count === "string") fp.meta = [{ value: tv.count.split("{n}").join(String(nodes.length)).split("{working}").join(String(working)).split("{waiting}").join(String(open.length)) }];
    if (isPlain(tv.views) && typeof tv.views.tree === "string" && typeof tv.views.table === "string")
      fp.tabs = [{ label: tv.views.tree, href: href({ type: kind }), on: "on" }, { label: tv.views.table, href: href({ type: kind, stage: ALL }) }];
    return { v: "composition.v1", reads: {}, page: { c: "frame", p: Object.assign(fp, { solo: "on" }), kids: kids } };
  }
  function route(search, path) {
    var q = new URLSearchParams(search || "");
    var o = q.get("o"), t = q.get("t");
    if (["home", "chats"].includes(q.get("p"))) return { overview: "home" };
    if (q.get("p") === "activity") return { activity: true };
    if (q.get("p") === "settings") return { settings: true };
    if (q.get("p") === "start") return { start: true };
    if (q.get("p") === "use") return { use: true };   // what the workspace is set up for
    if (q.get("p") === "dev") return { dev: true };
    if (q.get("p") === "onboard") return { onboard: true };   // Onboard me: the viewer's own agent fills their brain
    // the guest's Join page (ui/share.js drawJoin): the core attests the guest's verified address (who-attest)
    if (q.get("p") === "join") return { join: { s: String(q.get("s") || ""), c: String(q.get("c") || "") } };
    if (q.get("p") === "selfhost") return { selfhost: true };   // run Vexa inside your own network
    if (o && ID.test(o)) { var ra = { record: o.toLowerCase() }, at0 = q.get("at"); if (at0 && /^\d{1,6}$/.test(at0)) ra.at = +at0; return ra }
    if (t && TYPE.test(t)) {
      var so = q.get("s"), st = q.get("st"), w = q.get("w"), out = { type: t };
      if (so && SORT.test(so)) out.sort = so;
      if (w === "up" || w === "past" || w === "all") out.when = w;
      else if (q.get("layout") === "graph") out.when = "all";
      var ls = q.get("l"); if (ls && (ID.test(ls) || VIEW_ID.test(ls))) out.list = ls.toLowerCase();   // one of the viewer's saved lists of these
      var ow = q.get("ow"); if (ow && ow.length <= 120) out.owner = ow;
      var fm = q.get("m"); if (fm && /^[0-9a-f-]{36}$/.test(fm)) out.from = fm;   // a board narrowed to the cards from one record (a meeting's All actions)
      if (st && STAGE.test(st)) out.stage = st;
      if (q.get("v") === "all") out.all = true;   // the whole list, under a list that has a home (view.home)
      return out;
    }
    // what no route took: an id anywhere in the link is tried as a record; a route's own key with a value it can't be, nothing
    var all = String(search || "") + " " + String(path || ""), id = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i.exec(decodeOf(all));
    if (id) return { guess: id[0].toLowerCase() };
    // lost only by a route's own key with a value it can't be, or a path below the panel's (/panel/o/x); any other key (gclid, ref,
    // an old bookmark's) and the panel's own paths (/panel, /app, where sign-in lands) are home
    if (OWN_KEYS.some(function (k) { return q.has(k) })) return { lost: true };
    if (/^\/(panel|app)\/[^/]/.test(String(path || ""))) return { lost: true };
    return {};
  }
  var OWN_KEYS = ["o", "t", "p", "l", "s", "st", "w", "ow", "m", "at", "n", "v"];
  function decodeOf(s) { try { return decodeURIComponent(s) } catch (e) { return s } }

  function href(r) {
    if (r.settings) return HERE + "?p=settings";
    if (r.start) return HERE + "?p=start";
    if (r.use) return HERE + "?p=use";
    if (r.overview) return HERE + "?p=" + r.overview;
    if (r.activity) return HERE + "?p=activity";
    if (r.dev) return HERE + "?p=dev";
    if (r.onboard) return HERE + "?p=onboard";
    if (r.selfhost) return HERE + "?p=selfhost";
    return r.record ? HERE + "?o=" + encodeURIComponent(r.record)
         : r.type ? HERE + "?t=" + encodeURIComponent(r.type) + (r.stage && STAGE.test(r.stage) ? "&st=" + encodeURIComponent(r.stage) : "")
                    + (r.sort && SORT.test(r.sort) ? "&s=" + encodeURIComponent(r.sort) : "") + (r.when === "up" || r.when === "past" || r.when === "all" ? "&w=" + r.when : "") + (typeof r.owner === "string" ? "&ow=" + encodeURIComponent(r.owner) : "") + (typeof r.from === "string" ? "&m=" + r.from : "") + (r.list && (ID.test(r.list) || VIEW_ID.test(r.list)) ? "&l=" + r.list : "") + (r.all === true ? "&v=all" : "") : HERE;
  }

  // an Entry's home (pkg view.home, compiled into its Type's list_view.home): its blocks in order, every
  // kind, where and text the package's, passed on unchanged; nothing here names a package's kind or word. Read as the viewer
  // looking, through their own sign-in (v1): head's counts GET /v1/tally (partial: “N+”, never an exact N), cards, rows and recent
  // GET /v1/find. A block of a type this Shell does not know is skipped; one whose read is refused draws empty with the Shell's
  // word; the rest of the page draws. ask is not drawn yet: the sidebar's search finds a kind's records.
  var HOME_BLOCKS = { head: true, cards: true, rows: true, recent: true };
  // a home block goes through the view catalog's check (catalog.js, from view.catalog.json): one that misfits it, throws or fails
  // stands as the Shell's one quiet line (compose draws {c: "shell_cant"} as “This part can't show”), never a blank page and never
  // silently gone; a block the catalog takes and this Shell does not draw (ask) is left out
  var CANT = { c: "shell_cant" };
  function catalogOf() { return typeof shellCatalog === "object" && shellCatalog ? shellCatalog : (typeof require === "function" ? (function () { try { return require("./catalog.js") } catch (e) { return null } })() : null) }
  // a home is the catalog's page.home filled: the Shell reads, the catalog's templates say what is drawn
  function fillOf(name, values) { var cat = catalogOf(); return cat && typeof cat.fill === "function" ? cat.fill(name, values) : null }
  function homeMisfit(b, i) {
    var cat = catalogOf();
    var bad = cat ? cat.misfit("collection", { home: [b] }, "/view") : null;
    if (bad && typeof console !== "undefined" && console.warn) console.warn("shell: home block " + (i + 1) + " misfits the view catalog", "/view/home/" + i + bad[0].slice(12), bad[1]);
    return bad;
  }
  function tallyCount(a) {
    var bs = a && Array.isArray(a.buckets) ? a.buckets : null, n = 0;
    if (!bs) return null;
    for (var i = 0; i < bs.length; i++) { var x = bs[i] && bs[i].n; if (typeof x !== "number" || !isFinite(x)) return null; n += x }
    return String(n) + (a.partial === true ? "+" : "");
  }
  function homePage(brain, e, kind, home) {
    var W = shellWords(), L = W.LABELS || {}, MISS = W.MISSING, NONE = typeof L.none === "string" && L.none ? L.none : MISS;
    var str = function (v, n) { return typeof v === "string" && v.trim() ? v.trim().slice(0, n) : null };
    var whereQ = function (w) { return isPlain(w) ? "&where=" + encodeURIComponent(JSON.stringify(w)) : "" };
    var blocks = (Array.isArray(home) ? home : []).slice(0, 12).map(function (b, i) { return homeMisfit(b, i) ? CANT : b })
      .filter(function (b) { return b === CANT || isPlain(b) && HOME_BLOCKS[b.type] === true });
    var head = blocks.filter(function (b) { return b.type === "head" })[0] || null;
    // one column: a section of refs is railed, so without solo every block goes to the narrow rail
    var fp = { title: str(head && head.title, 80) || e.label, solo: "on" }, lede = str(head && head.ref, 200);
    if (lede) fp.lede = lede;
    // its add at the head's right: as the list's, the Shell's word and what one record is, a ref for the viewer's agent
    // (@vexa/list:<name>/new)
    var ln0 = String(e.list || e.kind || "").trim(), addW = L.add_new;
    if (ln0 && TYPE.test(String(e.kind || "")) && typeof addW === "string" && addW) { fp.add = addW + " " + e.kind.replace(/([a-z0-9])([A-Z])/g, "$1 $2").toLowerCase(); fp.add_ref = /^list:/.test(ln0) ? ln0 : "list:" + ln0 }
    return Promise.all(blocks.map(function (b) {
      if (b === CANT) return CANT;
      try { return Promise.resolve(homeBlock(b)).then(null, function () { return CANT }) } catch (er) { return CANT }
    }).concat([TYPE.test(String(e.kind || "")) ? typeRead(brain, e.kind).then(null, function () { return null }) : null])).then(function (kids) {
      return homeDone(kids);
    });
    function homeBlock(b) {
      if (b.type === "head") {
        var cs = (Array.isArray(b.counts) ? b.counts : []).slice(0, 6).filter(function (c) { return isPlain(c) && TYPE.test(String(c.kind)) && str(c.label, 40) });
        if (!cs.length) return null;
        return Promise.all(cs.map(function (c) {
          return brain.v1("/tally?kind=" + encodeURIComponent(c.kind) + whereQ(c.where)).then(tallyCount, function () { return null })
            .then(function (n) { return { label: str(c.label, 40), count: n == null ? MISS : n } });
        })).then(function (items) { var n = fillOf("head.counts", { counts: items }); return n ? { counts: n } : CANT });
      }
      if (!TYPE.test(String(b.kind))) return null;
      var a = { kind: b.kind, lim: typeof b.lim === "number" && b.lim >= 1 ? Math.min(Math.floor(b.lim), 50) : 10 };
      if (isPlain(b.where)) a.where = b.where;
      if (b.type === "recent") { a.order = "at"; a.desc = true }
      else if (isPlain(b.where) && Array.isArray(b.where.all)) {   // a block over a time (Next up, Past calls): the soonest first when it looks ahead, the newest first when it looks back
        var tw = b.where.all.filter(function (c) { return isPlain(c) && /^record\.[a-z_]{1,40}$/.test(String(c.path)) && /^(future|past)/.test(String(c.op)) })[0];
        // the core orders only by last edit: the Shell reads up to 50 (newest edits first) and sorts them by the time itself
        if (tw) { var byF = String(tw.path).slice(7), byDesc = /^past/.test(String(tw.op)), keep = a.lim; a.lim = 50; a.order = "at"; a.desc = true }
      }
      // a block's own lines (what it is about, its linked records, its last time): each names a field of the
      // record, or of its Type's view.linked (worked out as the list does); links: fields whose values are linked records, as links
      var F = function (x) { return typeof x === "string" && /^[a-z_]{1,40}$/.test(x) ? x : null };
      var want = ["line", "over", "pill", "foot", "sub"].filter(function (k) { return F(isPlain(b[k]) ? b[k].field : b[k]) });
      var lks = (Array.isArray(b.links) ? b.links : []).map(F).filter(Boolean).slice(0, 4);
      return typeRead(brain, b.kind).then(null, function () { return null }).then(function (ty) {
        // the brain sorts by a field its Type lists in list_orders, with paging; only a field it does not list is sorted here, from the 50 newest edits
        var los = ty && Array.isArray(ty.list_orders) ? ty.list_orders.map(String) : [];
        if (typeof byF === "string" && los.indexOf(byF) >= 0) { a.order = "record." + byF; a.desc = byDesc; a.lim = keep; byF = null }
        return Promise.all([brain.find(a), ty]) }).then(function (y) {
        var recs = y[0] && Array.isArray(y[0].results) ? y[0].results : [];
        if (typeof byF === "string") recs = recs.map(function (r) { var t = Date.parse(String((parse(r.body) || {})[byF] || "")); return { r: r, t: isNaN(t) ? null : t } })
          .filter(function (x) { return x.t != null }).sort(function (x, z) { return byDesc ? z.t - x.t : x.t - z.t }).slice(0, keep).map(function (x) { return x.r });
        var lv = y[1] && isPlain(y[1].list_view) && isPlain(y[1].list_view.linked) ? y[1].list_view.linked : null;
        var cbf = F(isPlain(b.cover_badge) ? b.cover_badge.field : b.cover_badge), cif = F(b.cover_icon);   // cover_icon, cover_badge: fields of the record
        var fs = want.map(function (k) { return F(isPlain(b[k]) ? b[k].field : b[k]) }).concat(lks, cbf ? [cbf] : []);
        var spec = lv ? fs.reduce(function (o, f) { if (isPlain(lv[f])) o[f] = lv[f]; return o }, {}) : {};
        var lp = Object.keys(spec).length && recs.length && typeof brain.linkedOf === "function" ? brain.linkedOf(spec, recs).then(null, function () { return {} }) : Promise.resolve({});
        return lp.then(function (lm) { return recs.map(function (r) {
          var bd = parse(r.body) || {}, vals = Object.assign({}, bd, lm[String(r.id)] || {});
          if (!has(vals.at) && typeof r.at === "string") vals.at = r.at;   // at: its last edit, as Edited says it
          var o = { key: String(r.id), name: nameOf(r.body, y[1]) || untitledOf(y[1] && y[1].list_view, bd) || MISS };   // no name: its Type's word (the view's untitled), never “—”
          if (b.type === "recent" && typeof r.at === "string") o.at = r.at;
          var lbs = y[1] && isPlain(y[1].list_view) && isPlain(y[1].list_view.labels) ? y[1].list_view.labels : {};
          want.forEach(function (k) { var d = b[k], f = F(isPlain(d) ? d.field : d), v = vals[f];
            if (b.group_by === "day" && !o.day && typeof v === "string" && typeof shellWhen !== "undefined" && shellWhen.parse(v)) o.day = v;   // grouped by day: by the block's first time field, never its last edit
            if (typeof v === "string" && isPlain(lbs[f]) && typeof lbs[f][v] === "string" && lbs[f][v]) v = lbs[f][v];   // a value in its Type's words (google_meet: Google Meet), as the table says it
            if (Array.isArray(v)) v = v.map(function (x) { return isPlain(x) ? x.name : x }).filter(function (x) { return typeof x === "string" && x }).join(", ");
            if (typeof v === "number") v = String(v);
            if (typeof v === "string" && typeof shellWhen !== "undefined" && shellWhen.parse(v)) v = (f === "at" ? shellWhen.day(v) : shellWhen.full(v)) || v;   // a time: its day and hour (Thu 18 Dec · 16:00); an edit's at: its day
            if (typeof v !== "string" || !v.trim() || v === L.cant_check) return;
            v = v.replace(/\[\[([^\[\]|]{1,80})\|[^\]]{1,60}\]\]/g, "$1").replace(/\[\d{1,3}\]/g, "").replace(/[*_`#>]+/g, "").replace(/\s+/g, " ");   // prose: its words, not its markup
            o[k] = (isPlain(d) && str(d.label, 40) ? str(d.label, 40) + ": " : "") + v.trim().slice(0, 300) });
          if (cif && typeof vals[cif] === "string" && /^[a-z]{1,20}$/.test(vals[cif])) o.cover_icon = vals[cif];   // a name of the Shell's icons (the drawer draws only its own)
          if (cbf) { var cbv = vals[cbf]; cbv = Array.isArray(cbv) ? String(cbv.length) : typeof cbv === "number" && isFinite(cbv) ? String(cbv) : typeof cbv === "string" ? cbv.replace(/\s+/g, " ").trim().slice(0, 30) : "";   // how many (a list: its length), else its words
            if (cbv && cbv !== "0") o.cover_badge = (isPlain(b.cover_badge) && str(b.cover_badge.label, 20) ? str(b.cover_badge.label, 20) + " \u00b7 " : "") + cbv }   // label · count
          // the first links field is who is in it: their faces, then the rest as links
          var ls = [], who = lks.length && Array.isArray(vals[lks[0]]) ? vals[lks[0]].filter(function (x) { return isPlain(x) && typeof x.name === "string" && x.name.trim() }) : [];
          var fw0 = who.filter(function (x) { return ID.test(String(x.key)) }).slice(0, 5).map(function (x) { return { key: String(x.key), name: x.name.trim().slice(0, 80) } });
          if (fw0.length) o.faces = fw0;   // {key, name}: a linked record, as the page's check takes one
          lks.forEach(function (f) { (Array.isArray(vals[f]) ? vals[f] : []).forEach(function (x) { if (isPlain(x) && typeof x.name === "string" && ID.test(String(x.key)) && ls.length < 6) ls.push("[[" + x.name.replace(/[\[\]|]/g, " ").slice(0, 80) + "|" + x.key + "]]") }) });
          if (ls.length) o.links = ls.join(", ");
          return o;
        }) });
      }, function () { return null }).then(function (items) {
        if (Array.isArray(items) && b.group_by === "day") items = items.slice().sort(function (x, z) { var a = Date.parse(x.day || x.at || ""), c = Date.parse(z.day || z.at || ""); return isNaN(a) && isNaN(c) ? 0 : isNaN(c) ? -1 : isNaN(a) ? 1 : c - a });   // the days in order: the latest first, a row with no time last
        if (Array.isArray(items) && !items.length) return null;   // nothing in it: not drawn
        var t = str(b.title, 80);   // a refused read (null): drawn empty with the generic word; no title: the page's, bare
        // the block's drawing props, as the catalog let them in: each its template's hole, none when unset
        var dp = { cover: /^(tone|none)$/, clamp: /^[a-z_]{1,20}=[1-5][a-z_=1-5|]{0,180}$/, names: /^(plain|links)$/, group_by: /^day$/ };
        var vals = { title: t || fp.title, look: t ? null : "bare", items: items || [], empty: NONE };
        Object.keys(dp).forEach(function (k) { if (typeof b[k] === "string" && dp[k].test(b[k])) vals[k] = b[k] });
        return fillOf(b.type === "cards" ? "section.cards" : "section.rows", vals) || CANT;
      });
    }
    function homeDone(kids) {
      // the Type's own list command (Start a meeting: paste a link), as the list draws it, in place of the add
      var tp = kids.pop(), cm = tp && isPlain(tp.list_command) ? tp.list_command : null, command = null;
      if (cm && typeof cm.label === "string" && DOOR_NAME.test(String(cm.connection)) && DOOR_CALL.test(String(cm.call))) {
        delete fp.add; delete fp.add_ref;
        command = fillOf("command", ["label", "connection", "call", "ask", "placeholder"].reduce(function (o, k) { if (typeof cm[k] === "string") o[k] = cm[k]; return o }, {})) || CANT;
      }
      var counts = null, sections = [];
      kids.forEach(function (k) { if (!k) return; if (isPlain(k) && k.counts && !counts) counts = k.counts; else if (!(isPlain(k) && k.counts)) sections.push(k) });
      var all = fillOf("show_all", { title: fp.title, more: typeof L.show_all === "string" && L.show_all ? L.show_all : MISS, more_href: href({ type: kind, all: true }) });
      var page = fillOf("page.home", { title: fp.title, lede: fp.lede, add: fp.add, add_ref: fp.add_ref, command: command, counts: counts, sections: sections, show_all: all });
      return { v: "composition.v1", reads: {}, page: page || CANT };   // no catalog to fill from: the one quiet line, never a page drawn by hand
    }
  }
  // the page for a Type's records: the sidebar entry's own label as its title, the records as refs; a Type that names its
  // list_columns (its Entry's columns, pkg/compiler.py) is a table instead, sorted by the brain, each header a link to that sort
  // command: the Type's list_command (its Entry's, pkg/load.py), one press above the list through the connection door, drawn as the
  // catalog's node; else null
  function commandNode(command) {
    return command && typeof command === "object" && typeof command.label === "string" && DOOR_NAME.test(String(command.connection)) && DOOR_CALL.test(String(command.call))
      ? fillOf("command", ["label", "connection", "call", "ask", "placeholder"].reduce(function (o, k) { if (typeof command[k] === "string") o[k] = command[k]; return o }, {})) : null;
  }
  // what a list says while it holds no record at all (an Entry's view first): its card, the steps in order, each its text then a
  // press to a Connection's connect, or the list's own command (then drawn here, not over the list). A step whose connect names a
  // provider says its done words while a connection of that provider is on (conns: the reader's own, as /api/connections answers;
  // null: not known, so the press stays). -> {node, took: the command is drawn here}, or null
  function liveConn(conns, provider) {
    return Array.isArray(conns) && conns.some(function (c) { return c && String(c.provider).indexOf(provider) >= 0 && ["disconnected", "revoked", "awaiting_user"].indexOf(c.status) < 0 });
  }
  function firstBlock(spec, command, conns) {
    if (!isPlain(spec) || typeof spec.title !== "string" || !spec.title.trim() || !Array.isArray(spec.steps)) return null;
    var cmd = commandNode(command), took = false, kids = [];
    spec.steps.slice(0, 4).forEach(function (st) {
      if (!isPlain(st) || typeof st.text !== "string" || !st.text.trim()) return;
      var cn = isPlain(st.connect) && typeof st.connect.label === "string" && st.connect.label.trim() && DOOR_NAME.test(String(st.connect.connection)) ? st.connect : null;
      if (cn && typeof cn.provider === "string" && DOOR_NAME.test(cn.provider) && liveConn(conns, cn.provider)) {   // already on: its done words, else nothing
        if (typeof st.done === "string" && st.done.trim()) kids.push(fillOf("list.first.text", { text: st.done.trim().slice(0, 200) }));
        return;
      }
      if (st.command === "on" && !cmd) return;   // no command of the list's own: the step has nothing to press
      kids.push(fillOf("list.first.text", { text: st.text.trim().slice(0, 200) }));
      if (cn) kids.push(fillOf("list.first.press", { label: cn.label.trim().slice(0, 40), connection: cn.connection }));
      else if (st.command === "on" && !took) { kids.push(cmd); took = true }
    });
    kids = kids.filter(Boolean);
    var node = kids.length ? fillOf("list.first", { title: spec.title.trim().slice(0, 80), steps: kids }) : null;
    return node ? { node: node, took: took } : null;
  }
  // a linked column's off state (nothing of its kind readable at all): its cells empty, and one line over the list a column, its own
  // words and its press to the Connection's connect, unless one of its provider is on (offs: [{title, text, connect?}])
  function noteBlock(offs) {
    var lines = [];
    (offs || []).forEach(function (o) {
      if (!o || typeof o.text !== "string" || !o.text.trim()) return;
      lines.push(fillOf("list.note.text", { text: o.text.trim().slice(0, 200) }));
      if (o.connect) lines.push(fillOf("list.first.press", { label: o.connect.label, connection: o.connect.connection }));
    });
    lines = lines.filter(Boolean);
    return lines.length ? fillOf("list.note", { title: String((offs[0] && offs[0].title) || "").slice(0, 80) || "\u2014", lines: lines }) : null;
  }
  // a list with an upcoming group (an Entry's view upcoming): its Upcoming rows (still ahead, or live), its Past rows (neither ahead
  // nor later), and the tab shown: the one asked, else Upcoming while it holds a row or both are empty (what comes next, never an
  // empty past), else Past
  function upcomingTab(rows, asked) {
    var up = rows.filter(function (it) { return it.shell_next === "on" || it.shell_live === "on" });
    var past = rows.filter(function (it) { return it.shell_next !== "on" && it.shell_later !== "on" });
    return { up: up, past: past, when: asked === "up" || asked === "past" ? asked : up.length || !past.length ? "up" : "past" };
  }
  function listPage(label, rows, table, command, about, panel, start, empty, create, kind, views, strip, foot, footRows, note) {
    var words = typeof empty === "string" && empty ? empty : undefined;   // the view's own words for an empty list
    var list = table ? fillOf("list.table", ["live", "filters", "period", "next", "group", "attention", "add_view", "rowref"].reduce(function (o, k) { if (typeof table[k] === "string") o[k] = table[k]; return o }, {
      columns: table.columns.map(function (c) { return Object.keys(c).reduce(function (o, k) { if (c[k] !== undefined) o[k] = c[k]; return o }, {}) }),   // a key with no value is left out: the drawer refuses one
      rows: rows, sort: table.sort, tabs: table.tabs || undefined, empty: words }))
      : fillOf("list.refs", { items: rows, empty: words });
    var cmd = commandNode(command);
    var made = isPlain(create) && typeof create.label === "string" && typeof kind === "string";   // New page: the create dialog in the head
    // the add at the head's right, unless the list has its own press there already (a command, the create dialog)
    var adds = table && typeof table.add === "string" && typeof table.add_ref === "string" && !cmd && !made;
    var ft = footOf(foot, footRows || rows);
    var page = fillOf("page.list", { title: label, lede: typeof about === "string" && about ? about : undefined,   // the Entry's view about: what the list is
      add: adds ? table.add : undefined, add_ref: adds ? table.add_ref : undefined,
      tabs: isPlain(views) && typeof views.board === "string" && typeof views.table === "string" && typeof kind === "string"   // back to its board
        ? [{ label: views.board, href: href({ type: kind }) }, { label: views.table, href: href({ type: kind, stage: ALL }), on: "on" }] : undefined,
      create: made ? fillOf("list.create", { p: Object.assign({}, create, { kind: kind }) }) : undefined,
      command: cmd || undefined, start: start || undefined, strip: strip || undefined, note: note || undefined, list: list || undefined,   // Getting started, then the view's summary and its note, right over the list
      foot: ft ? fillOf("list.foot", { title: label, text: ft }) || undefined : undefined });   // the view's foot, a quiet line under the list
    return { v: "composition.v1", reads: {}, page: page && list ? page : CANT };   // no catalog to fill from: the one quiet line, never a page drawn by hand
  }
  // the list card's refs: New view (the list's view ref) and each row's Copy ref
  function listRefsOf(table, e) {
    var ln = e ? String(e.list || e.kind || "").trim() : "", lr = ln ? (/^list:/.test(ln) ? ln : "list:" + ln) : null;   // compose.listRef
    if (lr) table.add_view = lr;
    table.rowref = "on";
    // the list's add (“Add person”): the Shell's word, then what one row is, lower-cased; a ref for the viewer's agent,
    // @vexa/list:<name>/new. The row's Type names it first (SavedList: saved list), so a first column headed Name or Title never says
    // “Add name”; else the list's own first column. No column, no add.
    var c0 = table.columns && table.columns[0], add = shellWords().LABELS.add_new;
    var what = e && typeof e.kind === "string" && TYPE.test(e.kind) ? e.kind.replace(/([a-z0-9])([A-Z])/g, "$1 $2").toLowerCase()
      : c0 && typeof c0.label === "string" ? c0.label.trim().toLowerCase() : "";
    if (lr && c0 && what && typeof add === "string" && add) { table.add_ref = lr; table.add = add + " " + what }
  }
  // the view's foot, a quiet line under the list: a string, or {text, at, dated}: dated (with {at}) is said only when a row has the
  // at field, {at} its latest day
  function footOf(foot, rows) {
    if (typeof foot === "string") return foot.trim() || null;
    if (!isPlain(foot)) return null;
    var text = typeof foot.text === "string" ? foot.text.trim() : "", latest = null;
    if (typeof foot.at === "string" && typeof foot.dated === "string") (rows || []).forEach(function (r) {
      var v = r && r[foot.at], p = typeof shellWhen !== "undefined" && shellWhen.parse(v);
      if (p && (!latest || p.at > latest.at)) latest = { at: p.at, v: v } });
    var dated = latest ? foot.dated.split("{at}").join(shellWhen.day(latest.v) || latest.v).trim() : "";
    return [dated, text].filter(Boolean).join(" ") || null;
  }
  // a stage's tab: the view's own word for it (Email: Not written, as its State column says it), else the stage's own name
  function stageLabel(view, field, s) {
    var w = view && isPlain(view.labels) && isPlain(view.labels[field]) ? view.labels[field][s] : null;
    return typeof w === "string" && w.trim() ? w : colLabel(s);
  }
  // ?o=<call>&at=<second>: once its transcript is drawn, the drawer unfolds and plays from that second (a moment's link)
  function playFrom(t) {
    var n = 0, d = typeof document !== "undefined" ? document : null, done = 0;   // drawn at module level: the page's own document
    if (!d || !d.querySelector) return;
    (function look() {
      var tr = d.querySelector(".shell-transcript"), au = d.querySelector("audio");
      var ready = tr && tr.shellSeek && tr.querySelectorAll(".shell-line[data-start]").length && (!au || au.readyState >= 1);
      if (!ready) { if (++n < 60) setTimeout(look, 250); return }   // the drawer and its recording come after the page
      try { if (localStorage.getItem("shell.dock.collapsed") === "1") { var fb = d.querySelector(".shell-dock-fold"); if (fb) fb.click() } } catch (e) {}
      tr = d.querySelector(".shell-transcript"); tr.shellSeek(t, false);
      var hit = null; Array.prototype.forEach.call(tr.querySelectorAll(".shell-line[data-start]"), function (l) { if (+l.getAttribute("data-start") <= t) hit = l });
      if (hit) { if (!/shell-line-now/.test(hit.className)) hit.className += " shell-line-now"; try { hit.scrollIntoView({ block: "center" }) } catch (e) {} }
      au = d.querySelector("audio");   // a redraw of the drawer may come after: once more, a second later, if it lost the place
      if (++done < 3) setTimeout(function () { var a = d.querySelector("audio"); if (!a || Math.abs((a.currentTime || 0) - t) > 2 || !d.querySelector(".shell-line-now")) { n = 0; look() } }, 1200);
    })();
  }
  // who owes a card, as its owner tab says: a person's name, never their title (a Person's title is their job); a record with no name, its title
  function ownerName(b) { return b && typeof b.name === "string" && b.name ? b.name : b && typeof b.title === "string" && b.title ? b.title : null }
  // a board's parts that name a linked column (view.linked): each card's record with what its links say in their place, by the name
  // the board asks for: the linked record's id for owner and src, its name for the others; the newest one's id under its opens name.
  // Nothing linked: what the record still holds, while its move is not over (movedValue). A read that proves nothing (hidden, cut,
  // failed): what the record holds only while its move is not over, else the slot is empty and named in shell_cant, never an old value
  var BOARD_IDS = ["owner", "src"], BOARD_SAYS = ["name", "sub", "over", "next", "at"];
  function boardKeys(bv, spec) {
    var opens = Object.keys(spec || {}).map(function (k) { return spec[k].opens }).filter(has);
    return BOARD_IDS.concat(BOARD_SAYS).filter(function (s) { return typeof bv[s] === "string" && (!!(spec || {})[bv[s]] || opens.indexOf(bv[s]) >= 0) });
  }
  function boardLinked(recs, bv, spec, got, type) {
    var slots = boardKeys(bv, spec); if (!slots.length) return recs;
    return recs.map(function (rec) {
      var b = parse(rec.body), o = (got || {})[String(rec.id)] || {}; if (!b) return rec;
      var nb = Object.assign({}, b), cant = [];
      slots.forEach(function (s) {
        var k = bv[s], v = o[k];
        if (spec[k] && typeof spec[k].names === "string" && !Array.isArray(v)) {   // no read proves it
          if (has(b[k]) && spec[k].transferred !== true) return;
          v = null; cant.push(s);
        } else if (spec[k]) { v = movedValue(type, b, k, v); if (Array.isArray(v)) v = !v.length ? undefined : BOARD_IDS.indexOf(s) >= 0 ? v[0].key : v.map(function (x) { return x.name }).join(", ") }
        if (has(v)) nb[k] = v; else delete nb[k];
      });
      nb.shell_cant = cant;
      return Object.assign({}, rec, { body: nb });
    });
  }
  function boardPage(label, flow, recs, bv, kind, more, titles, owner, type, from, create, whens, owners) {
    if (typeof from === "string" && typeof bv.src === "string") recs = recs.filter(function (rec) { var b = parse(rec.body) || {}; return b[bv.src] === from });   // only the cards from that record
    var L = shellWords().LABELS, open = Object.keys(flow.stages).filter(function (s) { return flow.stages[s] && (flow.stages[s].kind !== "final" || s === bv.done || s === bv.fold) });
    // the owner filter: everyone, then each owner the open cards name, most cards first; a press narrows the board to theirs
    // owner (board key): the field holding the id of the record that owes the card; a tab is that record, named by it, so one
    // Person is one tab however its name was copied, and two people who share a name stay two; no id read: the copied name (sub)
    var cantW = L.cant_check || MISSING, cantOf = function (b, s) { return Array.isArray(b.shell_cant) && b.shell_cant.indexOf(s) >= 0 };
    var whoOf = function (b) {
      if (cantOf(b, "owner") || cantOf(b, "sub")) return null;   // whose it is is not known: no tab counts it, the card says so
      if (typeof bv.owner === "string" && typeof b[bv.owner] === "string" && owners && has(owners[b[bv.owner]])) return { k: b[bv.owner], nm: String(owners[b[bv.owner]]) };
      return bv.sub && has(b[bv.sub]) ? { k: String(b[bv.sub]), nm: String(b[bv.sub]) } : null;
    };
    var subs = {}, tabName = {}; recs.forEach(function (rec) { var b = parse(rec.body) || {}, w = whoOf(b); if (w && open.indexOf(b[flow.field]) >= 0) { subs[w.k] = (subs[w.k] || 0) + 1; tabName[w.k] = w.nm } });
    var names = Object.keys(subs).sort(function (a, b) { return subs[b] - subs[a] || tabName[a].localeCompare(tabName[b]) });
    if (typeof owner === "string" && names.indexOf(owner) < 0) owner = null;
    if (owner) recs = recs.filter(function (rec) { var w = whoOf(parse(rec.body) || {}); return !!w && w.k === owner });
    var cols = open.map(function (s) {
      var items = recs.map(function (rec) { return { rec: rec, b: parse(rec.body) || {} } }).filter(function (x) { return x.b[flow.field] === s }).map(function (x) {
        var it = { key: String(x.rec.id), name: has(x.b[bv.name]) ? String(x.b[bv.name]) : MISSING, kind: kind, stage: s };
        var w = whoOf(x.b); if (w) it.sub = w.nm;
        if (bv.src && has(x.b[bv.src])) { it.src = String(x.b[bv.src]); if (titles && has(titles[it.src])) it.src_name = titles[it.src] }
        ["over", "next"].forEach(function (s) { if (cantOf(x.b, s)) it[s] = cantW });
        if (["owner", "sub", "src"].some(function (s) { return cantOf(x.b, s) })) it.foot = cantW;
        if (bv.over && has(x.b[bv.over])) it.over = String(x.b[bv.over]);   // bold over its name (what the card belongs to)
        if (bv.next && has(x.b[bv.next])) it.next = String(x.b[bv.next]);
        if (s === bv.done && typeof bv.won === "string" && bv.won) { it.pill = bv.won; it.tone = "ok" }   // the done stage's own word, in an ok tone
        else if (it.src && whens && has(whens[it.src])) {   // its last call, how long ago: amber once it is over two weeks
          var w0 = Date.parse(whens[it.src]), dd = isNaN(w0) ? null : Math.max(0, Math.floor((Date.now() - w0) / 86400000));
          if (dd != null && dd > 14 && typeof bv.stale === "string") { it.pill = bv.stale.replace("{n}", String(dd)); it.tone = "warn" }
          else if (dd != null && typeof bv.ago === "string") it.pill = bv.ago.replace("{n}", String(dd));
        }
        if (bv.at && has(x.b[bv.at]) && !cantOf(x.b, "src")) it.at = String(x.b[bv.at]);   // its moment: the call and its second, a link to that call there
        return it;
      });
      return { c: "section", p: Object.assign(s === bv.fold ? { fold: "on" } : {}, { title: isPlain(bv.labels) && typeof bv.labels[s] === "string" ? bv.labels[s] : colLabel(s), look: "plain", count: String(items.length) + (more && more[s] ? "+" : "") }), kids: [{ c: "refs", p: Object.assign({ look: "cards", moves: "on", items: items, empty: isPlain(bv.empty) && typeof bv.empty[s] === "string" ? bv.empty[s] : L.none || MISSING },
        ["move", "stages", "calls", "next_label", "next_none"].reduce(function (o, k) { if (typeof bv[k] === "string" && bv[k]) o[k] = bv[k]; return o }, {})) }] };
    });
    var fp = { title: label, board: "on", solo: "on" }; if (typeof bv.about === "string" && bv.about) fp.lede = bv.about;
    if (names.length > 1) fp.tabs = [{ label: L.everyone || MISSING, href: href({ type: type }) }].concat(names.slice(0, 8).map(function (nm) {
      return { label: tabName[nm], count: String(subs[nm]), href: href({ type: type, owner: nm }), k: nm } })).map(function (t, i) { if (owner ? t.k === owner && i > 0 : i === 0) t.on = "on"; delete t.k; return t });
    if (typeof from === "string") {   // narrowed to one call's cards: say so, and All clears it
      var ft = titles && has(titles[from]) ? String(titles[from]) : MISSING;
      fp.tabs = [{ label: L.everyone || MISSING, href: href({ type: type }) }, { label: (L.from_ || MISSING) + ": " + ft, href: href({ type: type, from: from }), on: "on" }];
    }
    if (isPlain(bv.views) && typeof bv.views.board === "string" && typeof bv.views.table === "string")   // Board | Table: the same records as the list's table (its All tab)
      fp.tabs = [{ label: bv.views.board, href: href({ type: type }), on: "on" }, { label: bv.views.table, href: href({ type: type, stage: ALL }) }].concat(fp.tabs || []);
    var kids = cols;
    if (!recs.length && typeof bv.none === "string" && bv.none) {   // nothing yet: what to do, and the request for the agent to copy
      if (!fp.lede) fp.lede = bv.none;   // the about line stays; what to do goes in the box with the request
      if (typeof bv.ask === "string" && bv.ask) kids = [{ c: "section", p: { title: typeof bv.ask_title === "string" && bv.ask_title ? bv.ask_title : MISSING }, kids: [{ c: "text", p: { value: fp.lede === bv.none ? bv.ask : bv.none + " " + bv.ask } }, { c: "prompt", p: { label: typeof bv.copy === "string" && bv.copy ? bv.copy : MISSING, text: bv.ask } }] }].concat(cols);
    }
    if (isPlain(create) && typeof create.label === "string") kids = [{ c: "create", p: Object.assign({}, create, { kind: kind }) }].concat(kids);   // the create dialog, in the head
    return { v: "composition.v1", reads: {}, page: { c: "frame", p: fp, kids: kids } };
  }
  function listColumns(type) {
    var cs = type && Array.isArray(type.list_columns) ? type.list_columns : [], fields = (type && type.fields) || {};
    // a column its view works out from links is no field of the Type, and one the Shell cannot read says so under its heading
    var raw = type && isPlain(type.list_view) ? type.list_view : null, spec = linkedSpec(raw), linked = linkedCols(spec).all, bad = linkedDropped(raw && raw.linked, spec);
    cs = cs.filter(function (c) { return typeof c === "string" && SORT.test(c) && c.charAt(0) !== "-" && (fields[c] || HEAD[c] || linked.indexOf(c) >= 0 || !!bad[c]) });   // a head time (at: Updated) too
    // the row's own link is its title: a title or name column leads, whatever order the Entry lists
    var lead = ["title", "name"].filter(function (c) { return cs.indexOf(c) > 0 })[0];
    return lead && cs.indexOf("title") !== 0 && cs.indexOf("name") !== 0 ? [lead].concat(cs.filter(function (c) { return c !== lead })) : cs;
  }
  // the sort a list opens in: the link's, when the Type lists that order, else the Type's first list order (A to Z)
  function sortOf(type, asked) {
    var lo = type && Array.isArray(type.list_orders) ? type.list_orders.filter(function (f) { return typeof f === "string" && SORT.test(f) }) : [];
    if (asked && (lo.indexOf(asked.replace(/^-/, "")) >= 0 || HEAD[asked.replace(/^-/, "")])) return asked;
    var ls = type && typeof type.list_sort === "string" && SORT.test(type.list_sort) ? type.list_sort : null;   // "-<field>": newest first
    if (ls && lo.indexOf(ls.slice(1)) >= 0) return ls;
    return lo.length ? lo[0] : null;
  }
  function has(v) { return v !== null && v !== undefined && v !== "" }
  // a record whose Type has no page of its own: its title, then each field its Type declares with what the record holds, in its
  // list view's words (headers, labels), so opening it never shows a bare “—”. A field with no header is named from its own name
  // (kind_of: Kind of)
  // a page that fails the contract draws nothing at all (compose.draw: el null), so the record's own fields stand in for it, with
  // a line saying why. -> the reasons, or []
  function unfitOf(comp, contract) {
    var c = typeof shellCompose !== "undefined" ? shellCompose : (typeof require === "function" ? require("./compose.js") : null);
    // only a refusal of the page itself: a refusal inside one block is the draw's to cut, one line in its place, never the whole page
    try { return c && typeof c.check === "function" && contract ? c.check(comp, contract).filter(function (r) { return typeof c.blockAt !== "function" || !c.blockAt(comp, r) }) : [] } catch (e) { return [] }
  }
  function fieldsPage(type, body, title, note) {
    var fs = (type && isPlain(type.fields)) ? type.fields : {}, lv = type && isPlain(type.list_view) ? type.list_view : {};
    var heads = isPlain(lv.headers) ? lv.headers : {}, labels = isPlain(lv.labels) ? lv.labels : {};
    var said = function (k) { return typeof heads[k] === "string" && heads[k] ? heads[k] : (k.charAt(0).toUpperCase() + k.slice(1)).replace(/_/g, " ") };
    var rows = Object.keys(fs).filter(function (k) { return k !== "kind" && body && body[k] !== title }).map(function (k) {
      var v = body ? body[k] : undefined, ws = isPlain(labels[k]) ? labels[k] : null;
      if (Array.isArray(v)) v = v.filter(function (x) { return typeof x === "string" || typeof x === "number" }).map(function (x) { return ws && typeof ws[x] === "string" ? ws[x] : String(x) }).join(", ");
      else if (typeof v === "string" && ws && typeof ws[v] === "string") v = ws[v];
      else if (typeof v === "number" || typeof v === "boolean") v = String(v);
      else if (typeof v !== "string") v = undefined;
      return { label: said(k), value: v };
    }).filter(function (r) { return r.value !== undefined && r.value !== "" });
    var page = fillOf("page.fields", { title: title, meta: note ? [{ value: note }] : undefined, fields: rows.length ? fillOf("record.fields", { rows: rows }) || undefined : undefined });
    return { v: "composition.v1", reads: {}, page: page || CANT };
  }
  function untitledOf(vw, body) {
    if (!isPlain(vw) || !body) return null;
    if (typeof vw.untitled === "string") return vw.untitled;
    if (isPlain(vw.untitled) && isPlain(vw.untitled.words)) {
      var uw = vw.untitled.words[body[vw.untitled.field]];
      return typeof uw === "string" ? uw : typeof vw.untitled.else === "string" ? vw.untitled.else : null;
    }
    return null;
  }
  function withWords(comp, type, body, rec) {
    var vw = type && isPlain(type.list_view) ? type.list_view : null, lb = vw && isPlain(vw.labels) ? vw.labels : null;
    if (!vw || !comp || !comp.page || comp.page.c !== "frame") return comp;
    var ws = []; if (lb) Object.keys(lb).forEach(function (f) { if (isPlain(lb[f])) Object.keys(lb[f]).forEach(function (v) { if (typeof lb[f][v] === "string") ws.push({ field: f, value: v, word: lb[f][v] }) }) });
    if (isPlain(vw.blanks) && lb) Object.keys(vw.blanks).forEach(function (f) {   // the page's state with no value: the word of the value it reads as
      if (body && !has(body[f]) && isPlain(lb[f]) && typeof lb[f][vw.blanks[f]] === "string") ws.push({ field: f, value: "", word: lb[f][vw.blanks[f]] }) });
    var mk = isPlain(vw.marks) ? vw.marks : null;   // a value's mark: on (now) or going (on its way), a closed set the frame draws as its dot
    if (mk) Object.keys(mk).forEach(function (f) { if (isPlain(mk[f])) Object.keys(mk[f]).forEach(function (v) {
      var m = mk[f][v]; if (m !== "on" && m !== "going") return;
      var w = ws.filter(function (x) { return x.field === f && x.value === v })[0]; if (w) w.mark = m; else ws.push({ field: f, value: v, mark: m });
    }) });
    var add = { words: ws }, un = untitledOf(vw, body);
    if (un) add.alt = un;
    var qt = quietIn(vw.live, body); if (qt) add.quiet = quietSaid(qt);   // its page too: no bar, no Live, when it last had word
    var pp = isPlain(vw.people) ? vw.people : null;
    if (pp && body && DOOR_NAME.test(String(pp.connection)) && DOOR_CALL.test(String(pp.call)) && Array.isArray(pp.args) && !liveIn(vw.live, body)) {
      var pa = {}, whole = pp.args.every(function (f) { if (typeof f === "string" && typeof body[f] === "string" && body[f]) { pa[f] = body[f]; return true } return false });
      if (whole) { add.people = pp.connection + " " + pp.call; add.people_args = JSON.stringify(pa) }
      // the page's record: a name the call gives that is a Person linked to it opens that Person
      if (whole && rec && ID.test(String(rec.id))) add.people_of = String(rec.id);
    }
    var page = Object.assign({}, comp.page, { p: Object.assign({}, comp.page.p, add) });
    return Object.assign({}, comp, { page: page });
  }
  function isPlain(v) { return v !== null && typeof v === "object" && !Array.isArray(v) }
  function colLabel(f) { var w = String(f).replace(/_/g, " "); return w.charAt(0).toUpperCase() + w.slice(1) }
  function cell(v) {
    if (Array.isArray(v)) return v.filter(function (x) { return typeof x === "string" || typeof x === "number" }).join(", ");
    return typeof v === "string" || typeof v === "number" ? v : null;
  }
  // when a record was made, from its id: the core's ids are UUIDv7 (core/sql/02-ids.sql), the first 48 bits the time in ms;
  // an adopted record's older id is no time, and reads as missing
  function madeAt(id) {
    var h = String(id || "").replace(/-/g, "");
    if (h.length !== 32 || h.charAt(12) !== "7") return null;
    var ms = parseInt(h.slice(0, 12), 16);
    return isFinite(ms) && ms > 0 ? new Date(ms).toISOString() : null;
  }
  function blanked(body, vw) {   // the view's blanks: a field with no value reads as this one (a document with no status is a draft)
    if (!vw || !isPlain(vw.blanks)) return body;
    var b = Object.assign({}, body); Object.keys(vw.blanks).forEach(function (f) { if (!has(b[f]) && typeof vw.blanks[f] === "string") b[f] = vw.blanks[f] }); return b;
  }
  // a joined column over several records: numbers add up, the newest moment wins, words are each said once
  function joinedValue(c, was, v) {
    if (c.as === "number") { v = Number(v); return isFinite(v) ? (typeof was === "number" ? was : 0) + v : was }
    if (!has(cell(v))) return was;
    v = String(v); if (isPlain(c.words) && typeof c.words[v] === "string") v = c.words[v];
    if (!has(was)) return v;
    if (c.as === "when") return v > was ? v : was;
    if (c.as === "since") return v < was ? v : was;
    return String(was).split(", ").indexOf(v) < 0 ? was + ", " + v : was;
  }
  // a column's as by the view's own (view.as {field: due | money}): a due time (by 18:00 in grey, 2 hours late in plum) or an
  // amount ($1,200), as compose.js draws a ui.table's; never the first column, the row's own link
  function viewAs(view, c, i, as) {
    return i > 0 && view && isPlain(view.as) && (view.as[c] === "due" || view.as[c] === "money") ? view.as[c] : as;
  }
  // the table's group by the view's: "due", the rows owed by when (Late, Today, Tomorrow, Later, by the due column), whatever the
  // sort; a when field, by day while sorted by it ("on"); else none
  function viewGroup(view, sort) {
    if (!view || typeof view.group !== "string") return null;
    if (view.group === "due") return "due";
    return sort === view.group || sort === "-" + view.group ? "on" : null;
  }
  // reads, {source, at, rows, read, ok, failed, stale, never, none, unknown}: each row is a source (a Connection, its name in the field
  // source) and three columns say how its readers fared, from their run facts (statements.js readsOf): when it was last read, the
  // rows that read wrote, and ok, failed (with the run's reason word) or stale (older than its schedule, 1×). none: no reader
  // reads it; unknown: the reads could not be looked through whole. Every other key is the view's own word.
  var READ_COLS = ["shell_read_at", "shell_read_rows", "shell_read"];
  function readsSpec(view) {
    var v = view && isPlain(view.reads) ? view.reads : null;
    return v && SORT.test(String(v.source)) && ["at", "rows", "read", "ok", "failed", "stale", "never", "none", "unknown"].every(function (k) { return typeof v[k] === "string" && v[k] }) ? v : null;
  }
  // one row's read columns: nothing until the reads came (undefined), a word for each case once they did
  function readRow(rv, rec, reads) {
    if (reads === undefined) return null;
    var src = (parse(rec.body) || {})[rv.source], x = reads && typeof src === "string" ? reads[src] : null;
    if (reads === false || reads === null) return { shell_read: rv.unknown };
    if (!x) return { shell_read: rv.none };
    // a cell with nothing to say is left out (the missing mark), never an undefined value the frame refuses whole
    var o = {};
    if (x.at != null) o.shell_read_at = new Date(x.at).toISOString();
    if (typeof x.rows === "number") o.shell_read_rows = x.rows;
    if (!x.ok) { o.shell_read = rv.failed + (x.error ? " · " + x.error : ""); o.shell_tone = "bad"; o.shell_tone_on = "shell_read" }
    else if (x.never) o.shell_read = rv.never;   // a reader that has not run yet: not a failure
    else if (x.stale) { o.shell_read = rv.stale; o.shell_tone = "warn"; o.shell_tone_on = "shell_read" }
    else if (x.idle && typeof rv.idle === "string" && rv.idle) o.shell_read = rv.idle;   // looked, nothing to read: a view without the word says OK
    else o.shell_read = rv.ok;
    return o;
  }
  // summary, {stages: {stage: word}, stuck?}: a strip over a Flow list, a count a stage named (3 working · 5 waiting), each a link
  // to its tab; stuck: a stage with stall hours counts apart those not changed within them (1 stuck), said right after it; never stored
  function summarySpec(view, flow) {
    var v = view && isPlain(view.summary) ? view.summary : null, st = v && isPlain(v.stages) ? v.stages : null;
    if (!st || !flow || !isPlain(flow.stages)) return null;
    var names = Object.keys(st).filter(function (s) { return flow.stages[s] && typeof st[s] === "string" && st[s] });
    return names.length ? { names: names, words: st, stuck: typeof v.stuck === "string" && v.stuck ? v.stuck : null } : null;
  }
  // -> a Strip: each stage read apart (one page each; more than a page: its count ends in +), the stuck among a stalling stage's
  // page by its records' last change; null when a stage could not be read, never a partial strip
  function summaryOf(brain, kind, flow, sm, now) {
    now = typeof now === "number" ? now : Date.now();
    return Promise.all(sm.names.map(function (s) { return brain.ofType(kind, null, null, s) })).then(function (pgs) {
      var items = [], stuck = 0, stuckMore = false, at = -1;
      sm.names.forEach(function (s, i) {
        var pg = pgs[i] || {}, recs = Array.isArray(pg.recs) ? pg.recs : [], h = flow.stages[s].stall, n = recs.length;
        if (sm.stuck && typeof h === "number" && h > 0) {
          var late = recs.filter(function (rec) { var t = Date.parse(rec.at); return isFinite(t) && now - t > h * 3600000 }).length;
          n -= late; stuck += late; if (pg.cursor) stuckMore = true; if (at < 0) at = i + 1;
        }
        items.push({ label: sm.words[s], count: String(n) + (pg.cursor ? "+" : ""), href: href({ type: kind, stage: s }) });
      });
      if (sm.stuck && at >= 0) items.splice(at, 0, { label: sm.stuck, count: String(stuck) + (stuckMore ? "+" : ""), tone: stuck ? "bad" : undefined });
      return { c: "strip", p: { items: items.map(function (it) { return Object.keys(it).reduce(function (o, k) { if (it[k] !== undefined) o[k] = it[k]; return o }, {}) }) } };
    }, function () { return null });
  }
  // view.linked: columns worked out from each row's links, never its stored field (Last met: the newest started_at of the completed
  // Meetings the Person Attended; Meetings: how many). From one /nodes answer with its ends: {rowId: {field: value}}, a value only
  // where the read was whole for that row and at least one link proved it; else the word Can't check
  function linkedSpec(view) {
    var l = view && isPlain(view.linked) ? view.linked : null; if (!l) return null;
    var ok = Object.keys(l).filter(function (k) { var d = l[k]; return SORT.test(k) && isPlain(d) && viaOf(d).length > 0
      && (d.fields !== undefined ? fieldsSpec(k, d) : typeof d.names === "string" ? SORT.test(d.names) && d.newest === undefined && kindsOf(d).length > 0
          : kindsOf(d).length > 0 && (Array.isArray(d.kind) || TYPE.test(String(d.kind))) && kindsOf(d).every(function (t) { return newestOf(d, t) !== null }))
      && (d.shows === undefined || SORT.test(String(d.shows)))
      && (d.opens === undefined || SORT.test(String(d.opens))) && (d.says === undefined || saysOf(d) !== null) });
    return ok.length ? ok.reduce(function (o, k) { o[k] = l[k]; return o }, {}) : null;
  }
  // fields: the one linked record of its kind, one hop, drawn as the row's columns <key>_<field>, never stored;
  // a kind of its own and none of the other words, each field at most once and its column a field's name
  var FIELD = /^[a-z][a-z0-9_]{0,39}$/, FIELDS_AT_MOST = 8;
  function fieldsOf(k, d) {
    var f = Array.isArray(d.fields) ? d.fields.slice(0, FIELDS_AT_MOST) : [];
    return f.filter(function (x, i) { return typeof x === "string" && FIELD.test(x) && FIELD.test(k + "_" + x) && f.indexOf(x) === i });
  }
  function fieldsSpec(k, d) {
    return Array.isArray(d.fields) && d.fields.length >= 1 && d.fields.length <= FIELDS_AT_MOST && fieldsOf(k, d).length === d.fields.length
      && typeof d.kind === "string" && TYPE.test(d.kind)
      && ["names", "newest", "count", "opens", "shows", "says", "searched", "where"].every(function (x) { return d[x] === undefined });
  }
  // the columns a view.linked fills: each key and its count, or for one with fields, <key>_<field> for each (drawn: only the rows read sort by it)
  function linkedCols(spec) {
    var all = [], drawn = [];
    Object.keys(spec || {}).forEach(function (k) {
      var d = spec[k];
      if (d.fields !== undefined) { fieldsOf(k, d).forEach(function (f) { all.push(k + "_" + f); drawn.push(k + "_" + f) }); return }
      all.push(k); if (typeof d.count === "string") all.push(d.count);
    });
    return { all: all, drawn: drawn };
  }
  // a view.linked's entries linkedSpec left out (a link by its name, a column past 40, any other shape): {column: why}, each column
  // the entry names, so a list that shows one says Can't check under it and why on its heading, never a column gone without a word
  function linkedDropped(raw, kept) {
    var out = {}; if (!isPlain(raw)) return out;
    Object.keys(raw).forEach(function (k) {
      if (kept && kept[k]) return;
      var d = raw[k], named = function (x) { return isPlain(x) && typeof x.link === "string" && x.link !== "in" && x.link !== "Filed" };
      var why = isPlain(d) && (named(d) || (Array.isArray(d.via) && d.via.some(named))) ? "linked_by_name"
        : isPlain(d) && Array.isArray(d.fields) && (!FIELD.test(k) || d.fields.some(function (f) { return typeof f === "string" && !FIELD.test(k + "_" + f) })) ? "linked_too_long" : "linked_not_read";
      [k].concat(isPlain(d) && typeof d.count === "string" ? [d.count] : [],
        isPlain(d) && Array.isArray(d.fields) ? d.fields.filter(function (f) { return typeof f === "string" }).map(function (f) { return k + "_" + f }) : [])
        .forEach(function (c) { if (SORT.test(c) && c.charAt(0) !== "-") out[c] = why });
    });
    return out;
  }
  // a field that moved to links (one of the Type's retired_fields, or the name of its relation now): a record not linked yet still
  // holds it under that name, so its linked column says that value until a link is there. Only a names column read whole with nothing
  // linked ([]); a time or a count never. Over once the column's own entry says transferred: from then on a record with no link has
  // none, whatever its body holds
  function movedValue(type, body, k, v) {
    var ln = type && isPlain(type.list_view) && isPlain(type.list_view.linked) ? type.list_view.linked[k] : null;
    if (isPlain(ln) && ln.transferred === true) return v;
    var moved = type && (Array.isArray(type.retired_fields) && type.retired_fields.indexOf(k) >= 0 || isPlain(type.relations) && Object.prototype.hasOwnProperty.call(type.relations, k));
    if (!Array.isArray(v) || v.length || !moved) return v;
    var was = cell((body || {})[k]);
    return has(was) ? was : v;
  }
  function linkedFields(k, d, n, why, cant) {
    var one = {}, ids = [], o = {};
    if (n && !why) (n.links || []).forEach(function (l) {
      if (!viaOf(d).some(function (x) { return sameLink(l.kind, x.link) && l.dir === x.dir })) return;
      if (!l.node || l.node_too_large) { why = why || "hidden"; return }
      var b = parse(l.node.body) || {}; if (b.kind !== d.kind) return;
      var id = String(l.node.id); if (ids.indexOf(id) < 0) { ids.push(id); one = b }
    });
    fieldsOf(k, d).forEach(function (f) { var v = cell(one[f]); o[k + "_" + f] = why || ids.length > 1 ? cant : ids.length && v !== null ? v : "" });
    return o;
  }
  // a linked column's own words for each state its read can end in (the page's package says them, the Shell none): never, read
  // whole and nothing linked, with {searched} the sources looked in; off, nothing of its kind readable at all (its source is not
  // connected); cut, the read cut short; hidden, a linked record not given; unread, the row itself not read; unknown, which of never
  // or off it is cannot be told. searched: [{name, provider?}], a name said always, or only while a connection of that provider is on
  var SAYS = ["never", "off", "cut", "hidden", "unread", "unknown"];
  function saysOf(d) {
    var w = d && d.says;
    if (!isPlain(w) || !Object.keys(w).every(function (k) { return SAYS.indexOf(k) >= 0 && typeof w[k] === "string" && w[k].length > 0 && w[k].length <= 200 })) return null;
    var sr = d.searched === undefined ? [] : d.searched;
    if (!Array.isArray(sr) || sr.length > 4 || !sr.every(function (x) { return isPlain(x) && typeof x.name === "string" && x.name.length <= 40 && (x.provider === undefined || SORT.test(String(x.provider).replace(/-/g, "_"))) })) return null;
    return w;
  }
  // which named sources the reader can be said to have looked in: one with no provider always, one with a provider while a connection
  // of it is on (the viewer's own, as /api/connections answers); null connections: those with a provider are not claimed
  function searchedOf(d, conns) {
    return (Array.isArray(d.searched) ? d.searched : []).filter(function (x) {
      return x.provider === undefined || (Array.isArray(conns) && conns.some(function (c) { return c && String(c.provider).indexOf(x.provider) >= 0 && ["disconnected", "revoked", "awaiting_user"].indexOf(c.status) < 0 }));
    }).map(function (x) { return x.name });
  }
  // the links a linked column reads: {link, dir}, or via: [{link, dir}] for several (calls and emails, say), four at most. link: a
  // link kind's number, or "in": the core's own Filed link (a record filed in a space), which /nodes gives only when asked by
  // link_kind=in and names as the string "in"; "Filed" is the same link by its name
  function viaOf(d) {
    var v = Array.isArray(d.via) ? d.via.slice(0, 4) : [{ link: d.link, dir: d.dir }];
    v = v.map(function (x) { return isPlain(x) && x.link === "Filed" ? Object.assign({}, x, { link: "in" }) : x });   // "Filed": the same link, by its name
    return v.every(function (x) { return isPlain(x) && (typeof x.link === "number" || x.link === "in") && (x.dir === "in" || x.dir === "out") }) ? v : [];
  }
  function sameLink(kind, link) { return kind != null && String(kind) === String(link) }   // a kind as a number or its text, "in" as text
  function filedIn(spec) { return Object.keys(spec).some(function (k) { return viaOf(spec[k]).some(function (x) { return x.link === "in" }) }) }
  // two /nodes answers for the same ids, one with the core's Filed links (link_kind=in): each node's links together, cut or unread in either
  function withFiled(a, f) {
    if (!a || !f) return null;
    var fb = {}; (f.nodes || []).forEach(function (n) { fb[String(n.id)] = n });
    return { unread: (a.unread || []).concat(f.unread || []), nodes: (a.nodes || []).map(function (n) {
      var g = fb[String(n.id)]; if (!g) return Object.assign({}, n, { left_out: true });
      return Object.assign({}, n, { links: (n.links || []).concat(g.links || []), links_next: n.links_next || g.links_next, left_out: n.left_out || g.left_out });
    }) };
  }
  // the time field of a linked record of kind t: newest names one for all, or one per kind ({Meeting: "started_at", Email: "sent_at"})
  function newestOf(d, t) {
    var f = isPlain(d.newest) ? d.newest[t] : d.newest;
    return typeof f === "string" && SORT.test(f) ? f : null;
  }
  function kindsOf(d) { return (Array.isArray(d.kind) ? d.kind : [d.kind]).filter(function (t) { return TYPE.test(String(t)) }).slice(0, 4) }
  // ctx (a spec with says): {any: whether the reader reads any record of the column's kind (null: not known), conns: their connections}
  function linkedValues(spec, answer, ids, cant, ctx) {
    var out = {}, unread = {}, got = {};
    ((answer && answer.unread) || []).forEach(function (u) { unread[String(u && u.id || u)] = true });
    ((answer && answer.nodes) || []).forEach(function (n) { got[String(n.id)] = n });
    ids.forEach(function (id) {
      var n = got[id], o = out[id] = {}, names = {};
      Object.keys(spec).forEach(function (k) {
        var d = spec[k], why = !answer || !n || unread[id] ? "unread" : n.links_next || n.left_out ? "cut" : null, top = null, count = 0;
        if (d.fields !== undefined) { Object.assign(o, linkedFields(k, d, n, why, cant)); return }   // a linked record's own fields
        if (n && !why) (n.links || []).forEach(function (l) {
          if (!viaOf(d).some(function (x) { return sameLink(l.kind, x.link) && l.dir === x.dir })) return;
          if (!l.node || l.node_too_large) { why = why || "hidden"; return }   // a link whose record was not given: what it holds is not known
          var b = parse(l.node.body) || {};
          if (kindsOf(d).indexOf(b.kind) < 0) return;
          if (typeof d.names === "string") { if (has(b[d.names])) (names[k] = names[k] || []).push({ key: String(l.node.id), name: String(b[d.names]), kind: b.kind }); return }
          if (isPlain(d.where) && !Object.keys(d.where).every(function (f) { return Array.isArray(d.where[f]) && d.where[f].indexOf(b[f]) >= 0 })) return;
          var nf = newestOf(d, b.kind), t = nf ? Date.parse(b[nf]) : NaN; if (!isFinite(t)) return;
          if (t > Date.now()) return;   // only one whose time has come: a planned call still ahead proves nothing yet (Last met, Last call)
          if (has(d.shows) && !has(b[d.shows])) return;   // shows: the newest one that has the words (Open with them: the newest open action's text)
          count++; if (!top || t > top.t) top = { t: t, v: String(has(d.shows) ? b[d.shows] : b[nf]), id: String(l.node.id) };
        });
        if (typeof d.names === "string") { o[k] = !why ? (names[k] || []) : cant; return }   // who: each linked record, a link; none: blank
        var w = saysOf(d), say = function (s) { return w && has(w[s]) ? w[s] : cant };
        if (!why && top) {   // met: the newest one's time, its record to open, how many
          o[k] = top.v; if (has(d.opens)) o[d.opens] = top.id;
          if (typeof d.count === "string" && SORT.test(d.count)) o[d.count] = count;
          return;
        }
        var v;
        if (why) v = say(why);
        else if (!w) v = cant;   // nothing linked and no words for it
        else if (ctx && ctx.any === false) {   // nothing of its kind readable at all: its source is not connected. A list draws its
          v = say("off");                       // cells empty and says it once over them (shell_off); with its connect's provider on, no press
          o.shell_off = String(o.shell_off || "|") + k + "|" + (typeof d.count === "string" && SORT.test(d.count) ? d.count + "|" : "");
          if (isPlain(d.connect) && typeof d.connect.provider === "string" && liveConn(ctx.conns, d.connect.provider)) o.shell_off_on = String(o.shell_off_on || "|") + k + "|";
        }
        else if (!ctx || ctx.any !== true) v = say("unknown");
        else { var sr = searchedOf(d, ctx.conns); v = has(w.never) ? w.never.replace(/\{searched\}/g, sr.join(" and ")) : cant }   // read whole, nothing linked
        o[k] = v;
        o.shell_said = String(o.shell_said || "|") + k + "|";   // a said word, not a value: drawn quiet (Never met, No call yet)
        if (typeof d.count === "string" && SORT.test(d.count)) o[d.count] = !why && w && ctx && ctx.any === true ? 0 : v;
      });
    });
    return out;
  }
  // view.facts: what a row says from the record's own facts, never its stored field: its mark (face: the newest of kind and off, a
  // picture at value; off newer: none) and columns (the newest of the column's kind, its value). -> {face, columns, kinds}, else null
  var FACT_KIND = /^[a-z][a-z0-9_]{0,39}$/;
  function factsSpec(view) {
    var f = view && isPlain(view.facts) ? view.facts : null; if (!f) return null;
    var good = function (x) { return isPlain(x) && FACT_KIND.test(String(x.kind)) && FACT_KIND.test(String(x.value)) };
    var face = good(f.face) && (f.face.off === undefined || FACT_KIND.test(String(f.face.off))) ? f.face : null, kinds = [];
    var cols = (Array.isArray(f.columns) ? f.columns.slice(0, 4) : []).filter(function (c) { return good(c) && SORT.test(String(c.key)) && c.key.charAt(0) !== "-" && c.key !== "key" && c.key.indexOf("shell_") !== 0 && has(c.label) });
    if (!face && !cols.length) return null;
    (face ? [face.kind].concat(face.off ? [face.off] : []) : []).concat(cols.map(function (c) { return c.kind })).forEach(function (k) { if (kinds.indexOf(k) < 0) kinds.push(k) });
    return { face: face, columns: cols, kinds: kinds };
  }
  var PICTURE = /^(https:\/\/\S{3,500}|\/v1\/bytes\/[0-9a-f-]{36}|[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12})$/;
  // got: the record's facts of those kinds, newest first
  function factFace(face, got) {
    var f = (got || []).filter(function (x) { var k = isPlain(x.body) ? x.body.kind : null; return k === face.kind || !!face.off && k === face.off })[0];
    var u = f && f.body.kind === face.kind ? f.body[face.value] : null; u = typeof u === "string" ? u.trim() : "";
    return PICTURE.test(u) ? u : null;
  }
  // a row's fields from them; got undefined: not read yet (“…”); null: a read that failed (Can't check)
  function factRow(spec, got, cant) {
    var o = {}, u = spec.face ? factFace(spec.face, got) : null;
    if (spec.face) { o.shell_av = spec.face.shape === "square" ? "square" : "round"; if (u) o.shell_img = u }
    spec.columns.forEach(function (c) {
      if (!got) { o[c.key] = got === null ? cant : "\u2026"; return }
      var f = got.filter(function (x) { return isPlain(x.body) && x.body.kind === c.kind })[0], v = f ? cell(f.body[c.value]) : null;
      o[c.key] = has(v) ? v : "";
    });
    return o;
  }
  function joinedSpec(view) {
    var j = view && isPlain(view.joined) ? view.joined : null;
    return j && TYPE.test(String(j.kind)) && SORT.test(String(j.by)) && Array.isArray(j.columns) ? j : null;
  }
  // a saved list (Lists' SavedList) as a table of its kind's records: {id, name, columns, order, where}, or null when it is not one of kind
  function savedOf(rec, kind) {
    var b = rec && parse(rec.body);
    if (!b || b.kind !== "SavedList" || b.row_type !== kind || !has(b.name)) return null;
    return { id: String(rec.id), name: String(b.name), columns: (Array.isArray(b.columns) ? b.columns : []).filter(function (c) { return typeof c === "string" && SORT.test(c) && c.charAt(0) !== "-" }),
             order: typeof b.order_by === "string" && SORT.test(b.order_by) ? b.order_by : null,
             where: isPlain(b.where) && Object.keys(b.where).length ? b.where : null,
             linked: isPlain(b.linked) && Object.keys(b.linked).length ? b.linked : null };   // its own linked columns, read as an Entry's view.linked
  }
  // a Type's own list views (view.views: [{name, where?, columns?, order_by?}], at most 6): a tab each after All, before the viewer's
  // saved lists, read as a saved list is; its id is v<n>, its place among them
  var VIEW_ID = /^v[0-5]$/;
  var PIN_LIST = "pin_list";   // the declared tool a list page's Pin asks for its route's record
  // a list page's Pin: the record for its route, from the package that keeps lists (its declared tool, one record a route, so a second
  // press answers the first), run as the signed-in user (brain.tool). -> the id it answers, or null (refused, or no such tool)
  function pinListWith(brain) {
    return function (route, name) {
      return Promise.resolve(brain.tool(PIN_LIST, { row_type: route.t, stage: route.st, order: route.s, view: route.l, name: name })).then(function (j) {
        var a = j && isPlain(j.structuredContent) && Array.isArray(j.structuredContent.results) ? j.structuredContent.results[0] : null;
        return a && typeof a.id === "string" && ID.test(a.id) ? a.id.toLowerCase() : null;
      }, function () { return null });
    };
  }
  function declaredViews(type) {
    var vs = type && isPlain(type.list_view) && Array.isArray(type.list_view.views) ? type.list_view.views.slice(0, 6) : [];
    return vs.map(function (v, i) {
      if (!isPlain(v) || !has(v.name)) return null;
      return { id: "v" + i, name: String(v.name), columns: (Array.isArray(v.columns) ? v.columns : []).filter(function (c) { return typeof c === "string" && SORT.test(c) }),
               order: typeof v.order_by === "string" && SORT.test(v.order_by) ? v.order_by : null, where: isPlain(v.where) && Object.keys(v.where).length ? v.where : null };
    }).filter(Boolean);
  }
  // the linked column a list can be read newest first by: one that gives the newest time of one kind over one link. asked: "-<column>",
  // else null; nothing asked: the first such column, for a list whose Type names no opening order of its own (“-<field>”) and has no Flow
  function linkedSort(type, asked) {
    var spec = type && linkedSpec(type.list_view); if (!spec) return null;
    if (asked ? asked.charAt(0) !== "-" : typeof type.list_sort === "string") return null;
    var k = Object.keys(spec).filter(function (c) { var d = spec[c];
      return (!asked || asked === "-" + c) && has(d.newest) && d.shows === undefined && kindsOf(d).length === 1 && viaOf(d).length === 1 && viaOf(d)[0].link !== "in" })[0];
    return k ? { key: k, spec: spec[k] } : null;
  }
  // a list sorted by a joined column: {spec, field, desc}, or null
  function joinedSort(type, asked) {
    var j = asked && type ? joinedSpec(type.list_view) : null, k = j && asked.replace(/^-/, "");
    var c = j && j.columns.filter(function (x) { return x.key === k && (x.as === "number" || x.as === "when" || x.as === "since") && SORT.test(String(x.field)) })[0];
    var sub = c && Array.isArray(j.joins) ? j.joins.filter(function (s) { return isPlain(s) && Array.isArray(s.columns) && s.columns.some(function (x) { return x && x.key === k }) })[0] : j;   // several joins (extension points): the one that holds it
    return c && sub ? { spec: sub, field: c.field, desc: asked.charAt(0) === "-" } : null;
  }
  // a live state's limit (view.live.within: seconds a state, from: the time fields, the newest wins): past it, or with no time
  // to tell, the call has gone quiet, not live (a call whose end was never reported would read “Live” for days). null: live as the state says;
  // else {at}: the newest time it had, "" when none
  function quietOf(lv, body) {
    var w = isPlain(lv) && isPlain(lv.within) && body ? lv.within[body[lv.field]] : null;
    if (typeof w !== "number" || !(w >= 1)) return null;   // a state with no limit: live as long as it says
    var ts = (Array.isArray(lv.from) ? lv.from : []).filter(function (f) { return typeof f === "string" && typeof body[f] === "string" })
      .map(function (f) { return { v: body[f], t: Date.parse(body[f]) } }).filter(function (x) { return isFinite(x.t) && x.t <= Date.now() });   // a time ahead is no word yet
    var top = ts.reduce(function (a, x) { return !a || x.t > a.t ? x : a }, null);
    return top && Date.now() - top.t <= w * 1000 ? null : { at: top ? top.v : "" };
  }
  function quietSaid(q) {   // “No word since 5 May”, or “No word yet” with no time
    var w = shellWords().SENTENCES || {}, d = has(q.at) ? ((typeof shellWhen !== "undefined" && shellWhen.day(q.at)) || q.at) : "";
    return d ? String(w.no_word_since || "").replace("{when}", d) : String(w.no_word || "");
  }
  function quietIn(lv, body) {   // in a live state, gone quiet: {at}; else null
    return isPlain(lv) && Array.isArray(lv.among) && !!body && lv.among.indexOf(body[lv.field]) >= 0 ? quietOf(lv, body) : null;
  }
  // the find for a list's live rows, its limits kept on the server (past_within: never a time ahead), so calls gone quiet never
  // fill the first page in place of one going on now: any of (a state with no limit), (a state and any of its times within it)
  function liveWhere(lv) {
    var from = (Array.isArray(lv.from) ? lv.from : []).filter(function (f) { return typeof f === "string" && /^[a-z][a-z0-9_]*$/.test(f) }).slice(0, 4);
    var free = [], kept = [];
    lv.among.forEach(function (st) {
      var w = isPlain(lv.within) ? lv.within[st] : null;
      if (typeof w !== "number" || !(w >= 1)) { free.push(st); return }
      if (!from.length) return;   // a limit and no time to tell: never live
      kept.push({ all: [{ path: "record." + lv.field, op: "in", value: [st] },
                        { any: from.map(function (f) { return { path: "record." + f, op: "past_within", value: Math.min(31622400, Math.round(w)) } }) }] });
    });
    var any = (free.length ? [{ path: "record." + lv.field, op: "in", value: free }] : []).concat(kept);
    return any.length ? { any: any } : null;
  }
  function liveIn(lv, body) {
    return isPlain(lv) && typeof lv.field === "string" && Array.isArray(lv.among) && !!body && lv.among.indexOf(body[lv.field]) >= 0 && !quietOf(lv, body);
  }
  function tableRow(rec, kind, type, cols, view) {
    var vw = view || {}, body = blanked(parse(rec.body) || {}, vw), out = { key: rec.id, kind: kind }, words = isPlain(vw.labels) ? vw.labels : {};
    var said = function (c, v) { var m = isPlain(words[c]) ? words[c] : null; return m && typeof v === "string" && typeof m[v] === "string" ? m[v] : v };
    cols.forEach(function (c, i) {
      var v = c === "seq" ? madeAt(rec.id) : c === "at" ? (typeof rec.at === "string" ? rec.at : null)
            : c === "length" ? lengthOf(body, vw.length)
            : said(c, cell(body[c]));   // a list reads as one text, "a, b" (cell): a chip column draws one chip each (compose.js)
      if (i === 0 && !has(v) && Array.isArray(vw.name)) v = vw.name.map(function (n) { return cell(body[n]) }).filter(has)[0];   // the view's fallbacks: a meeting with no title is its code
      if (i === 0 && !has(v)) { var un0 = untitledOf(vw, body); if (un0) v = un0 }   // no name: its view's untitled word
      if (i === 0) v = v || nameOf(body, type) || untitledOf(type && type.list_view, body);   // a record page's table of calls: the call's own Type's word (Untitled Meet call), never “—”
      if (has(v)) out[c] = v;
    });
    if (isPlain(vw.panel) && Array.isArray(vw.panel.fields)) vw.panel.fields.forEach(function (f) {   // the row panel's fields ride on the row
      if (typeof f === "string" && SORT.test(f) && !(f in out) && has(cell(body[f]))) out[f] = said(f, cell(body[f])) });
    // the view's small line under the name (Google Meet · abc-defg-hij), in its words
    if (Array.isArray(vw.sub)) { var sb = vw.sub.map(function (f) {   // a list in it: the first of those fields with a value (title, else company)
        if (Array.isArray(f)) { for (var j = 0; j < f.length && j < 4; j++) { var a = typeof f[j] === "string" ? said(f[j], cell(body[f[j]])) : null; if (has(a)) return a } return null }
        return said(f, cell(body[f])) }).filter(has).join(" \u00b7 ");
      sb = excerpt(sb);   // a field in markdown (an article's lead) reads as its words: no table, pipes or heading marks
      var nm0 = cols.length ? out[cols[0]] : null; if (sb && String(sb).trim() !== String(nm0 || "").trim()) out.shell_sub = sb }   // never the name again
    // the row's mark (an avatar): its photo or logo, else its initials; a company's is a rounded square
    if (isPlain(vw.avatar) && typeof vw.avatar.field === "string") {
      out.shell_av = vw.avatar.shape === "square" ? "square" : "round";
      var av = cell(body[vw.avatar.field]); if (typeof av === "string" && /^(https:\/\/\S{3,500}|\/v1\/bytes\/[0-9a-f-]{36})$/.test(av)) out.shell_img = av;
    }
    // a filter's field that is no column: the row still holds it, so the filter narrows by it
    if (Array.isArray(vw.filters)) vw.filters.forEach(function (f) { if (cols.indexOf(f) < 0) { var fv = said(f, cell(body[f])); if (has(fv)) out[f] = fv } });
    // a column the view explains (reasons): the first of its reason fields whose value the view has a word for says it instead of
    // the bare state, toned as the view tones that value. A toned reason is said before an untoned one, and the row's tone is only
    // ever the tone of the words it shows: a “Stopped” badge is never red nor counted by Needs attention
    var reasonOf = {};
    if (isPlain(vw.reasons)) Object.keys(vw.reasons).forEach(function (col) {
      var rf = Array.isArray(vw.reasons[col]) ? vw.reasons[col] : [];
      rf.forEach(function (f) { reasonOf[f] = col });
      var toneOf = function (f) { var t = isPlain(vw.tones) && isPlain(vw.tones[f]) ? vw.tones[f][body[f]] : null; return t === "bad" || t === "warn" ? t : null };
      var worded = function (f) { var rv = body[f]; return typeof rv === "string" && isPlain(words[f]) && typeof words[f][rv] === "string" };
      rf.filter(function (f) { return worded(f) && toneOf(f) }).concat(rf).some(function (f) {
        var rv = body[f], w = typeof rv === "string" && isPlain(words[f]) && typeof words[f][rv] === "string" ? words[f][rv] : null;
        if (!w) return false;
        out[col] = w;
        var rt = isPlain(vw.tones) && isPlain(vw.tones[f]) ? vw.tones[f][rv] : null;
        if ((rt === "bad" || rt === "warn") && !out.shell_tone) { out.shell_tone = rt; out.shell_tone_on = col }
        reasonOf[col] = col;   // the column says a reason: its own value no longer tones the row
        return true;
      });
    });
    // a value the view tones: drawn as a red (bad) or amber (warn) badge, the row counted by Needs attention; a reason field, or a
    // column a reason now speaks for, tones only through the words shown (above)
    if (isPlain(vw.tones)) Object.keys(vw.tones).forEach(function (f) {
      if (f in reasonOf) return;
      var t = isPlain(vw.tones[f]) && typeof body[f] === "string" ? vw.tones[f][body[f]] : null;
      if ((t === "bad" || t === "warn") && !out.shell_tone) { out.shell_tone = t; out.shell_tone_on = f }
    });
    if (typeof vw.group === "string" && typeof body[vw.group] === "string") out.shell_day = body[vw.group];   // the group it falls in: Today, a month
    // settled: {field: [values]}, a row whose field holds one of them is done, so its due date is a plain date, never late
    if (isPlain(vw.settled) && Object.keys(vw.settled).some(function (f) { return Array.isArray(vw.settled[f]) && typeof body[f] === "string" && vw.settled[f].indexOf(body[f]) >= 0 })) out.shell_settled = "on";
    var quiet = quietIn(vw.live, body);
    if (quiet) { out.shell_quiet = vw.live.field; out[vw.live.field] = quietSaid(quiet) }   // a live state gone quiet: in the table, saying when it last had word, never Live
    if (liveIn(vw.live, body)) {
      out.shell_live = "on";   // going on now: drawn apart, above the table, with its code, platform and how long it has run
      out.shell_state = said(vw.live.field, body[vw.live.field]);   // and where it is: the bot's own state in the view's words (Joining, Live)
      if (body[vw.live.field] === vw.live.among[vw.live.among.length - 1]) out.shell_now = "on";   // the last state listed is the call going on
      if (!out.shell_sub) out.shell_sub = [cell(body.native_meeting_id), said("platform", cell(body.platform))].filter(has).join(" · ");
      var since = isPlain(vw.length) && typeof body[vw.length.from] === "string" ? body[vw.length.from] : body.requested_at;   // not started yet: since it was sent
      if (typeof since === "string") out.shell_since = since;
      var sp0 = isPlain(vw.live.stop) ? vw.live.stop : null;   // its stop press (Remove bot): the call, and its args from the record's own fields
      if (sp0 && typeof sp0.label === "string" && DOOR_NAME.test(String(sp0.connection)) && DOOR_CALL.test(String(sp0.call)) && Array.isArray(sp0.args)) {
        var sa = {}; sp0.args.forEach(function (f) { if (typeof f === "string" && typeof body[f] === "string") sa[f] = body[f] });
        out.shell_stop = sp0.label; out.shell_stop_on = sp0.connection + " " + sp0.call; out.shell_stop_args = JSON.stringify(sa);   // a row's values are text
      }
    }
    if (typeof vw.period === "string" && typeof body[vw.period] === "string") out.shell_at = body[vw.period];
    // a red badge's press under it (Send again): the view's retry call, its args the record's fields
    var rt0 = isPlain(vw.retry) ? vw.retry : null;
    if (rt0 && out.shell_tone === "bad" && out.shell_live !== "on" && typeof rt0.label === "string" && DOOR_NAME.test(String(rt0.connection)) && DOOR_CALL.test(String(rt0.call)) && Array.isArray(rt0.args)) {
      var ra = {}; rt0.args.forEach(function (f) { if (typeof f === "string" && typeof body[f] === "string") ra[f] = body[f] });
      out.shell_retry = rt0.label; out.shell_retry_on = rt0.connection + " " + rt0.call; out.shell_retry_args = JSON.stringify(ra);
    }
    // who was in it: the page asks the connection itself, as the viewer who looks (view.people); a live row has no one yet
    var pp0 = isPlain(vw.people) ? vw.people : null;
    if (pp0 && out.shell_live !== "on" && DOOR_NAME.test(String(pp0.connection)) && DOOR_CALL.test(String(pp0.call)) && Array.isArray(pp0.args)) {
      var pa = {}, whole = pp0.args.every(function (f) { if (typeof f === "string" && typeof body[f] === "string" && body[f]) { pa[f] = body[f]; return true } return false });
      if (whole) { out.shell_people_on = pp0.connection + " " + pp0.call; out.shell_people_args = JSON.stringify(pa) }   // a row's values are text
      else if (typeof pp0.field === "string" && Array.isArray(body[pp0.field])) out.shell_people_names = body[pp0.field].filter(function (x) { return typeof x === "string" && x.trim() }).slice(0, 40).join("\n");   // no call to ask: who the record says was in it
    }
    var up = isPlain(vw.upcoming) ? vw.upcoming : null;
    if (up && Array.isArray(up.among) && up.among.indexOf(body[up.field]) >= 0 && !out.shell_live) {   // planned, still ahead: upcoming
      var at0 = Date.parse(body[up.from]), now0 = Date.now();
      if (isFinite(at0) && at0 > now0) {
        if (at0 - now0 <= (up.within || 1209600) * 1000) {
          out.shell_next = "on"; out.shell_from = body[up.from]; out.shell_rev = rec.rev;
          if (typeof body.meeting_url === "string") out.shell_url = body.meeting_url;   // Start a meeting joins it
          if (typeof up.blank === "string" && !has(out[up.blank])) { out[up.blank] = shellWords().LABELS.not_yet || ""; out.shell_blank = up.blank }   // a call ahead with nothing asked yet says so, not a dash
          if (isPlain(up.switch)) { out.shell_switch = up.switch.field; out.shell_on = body[up.switch.field] === "off" ? "off" : "on" }   // on unless switched off
        } else { out.shell_later = "on"; out.shell_from = body[up.from] }   // further ahead: in neither group
      } else if (isFinite(at0) && now0 - at0 < LATE_MS) {   // its time just came: still here, saying no bot is in it, never gone to Past
        out.shell_next = "on"; out.shell_late = "on"; out.shell_from = body[up.from]; out.shell_rev = rec.rev; out[up.field] = shellWords().LABELS.bot_late;
        if (typeof body.meeting_url === "string") out.shell_url = body.meeting_url;
      } else if (isFinite(at0) && at0 <= now0) out[up.field] = shellWords().LABELS.not_recorded || out[up.field];   // its time passed and no bot came: not Scheduled
    }
    return out;
  }
  // WHETHER A PLANNED RECORD'S SERVICE WILL COME (a plan bar's joins): the package's rows, the engine's
  // closed answers. follow: at most FOLLOW_MAX field names of the record, each an id of one record read as the reader (one hop); an
  // empty field is that record absent (missing holds), a set one not read is unknown before any row is tried. finds: at most
  // FOLLOW_MAX more, each the one record of a kind whose field equals one of this record's (GET /v1/find, as the reader, one hop):
  // none found is absent; more than one, or a find that fails, is unknown
  var JOINS = ["yes", "off", "account_off", "not_planned", "unknown"], FOLLOW_MAX = 4, ABSENT = {}, NAME = /^[a-z][a-z0-9_]{0,39}$/;
  function joinsOf(brain, b, plan, again) {
    var names = String(plan && plan.follow || "").split("|").filter(function (f) { return NAME.test(f) && f !== "record" }).slice(0, FOLLOW_MAX);
    var finds = (plan && Array.isArray(plan.finds) ? plan.finds : []).filter(function (x) {
      return x && NAME.test(String(x.name)) && x.name !== "record" && names.indexOf(x.name) < 0 && TYPE.test(String(x.kind)) && NAME.test(String(x.by)) && NAME.test(String(x.from)) }).slice(0, FOLLOW_MAX);
    var rows = plan && Array.isArray(plan.joins) ? plan.joins : [], ctx = { record: b }, unread = false;
    var found = finds.map(function (x) {
      var v = b[x.from]; if (v == null || v === "") return null;
      return brain.v1("/find?kind=" + encodeURIComponent(x.kind) + "&lim=2&where=" + encodeURIComponent(JSON.stringify({ all: [{ path: "record." + x.by, op: "eq", value: v }] }))).then(function (a) {
        var ids = ((a && a.results) || []).map(function (r) { return String(r.id) }).filter(function (id) { return ID.test(id) });
        if (!a || !Array.isArray(a.results) || ids.length > 1) { unread = true; return }
        if (!ids.length) return;
        if (again) brain.forget(ids[0]);
        return brain.byId(ids[0]).then(function (r) { var y = r && parse(r.body); if (isPlain(y)) ctx[x.name] = y; else unread = true });
      }).then(null, function () { unread = true });
    });
    return Promise.all(found.concat(names.map(function (f) {
      var v = b[f]; if (v == null || v === "") return null;
      if (!ID.test(String(v))) { unread = true; return null }
      if (again) brain.forget(String(v));   // its switch may be what changed
      return brain.byId(String(v)).then(function (r) { var x = r && parse(r.body); if (isPlain(x)) ctx[f] = x; else unread = true }, function () { unread = true });
    }))).then(function () {
      if (unread) return "unknown";
      for (var i = 0; i < rows.length; i++) {
        var w = rows[i] && rows[i].where; if (typeof w === "string") { try { w = JSON.parse(w) } catch (e) { w = null } }
        if (isPlain(w) && predicate(ctx, w)) return JOINS.indexOf(String(rows[i].key)) >= 0 ? String(rows[i].key) : "unknown";
      }
      return "unknown";
    }, function () { return "unknown" });
  }
  // predicate.v1 as the core reads it (core/sql/48-predicate.sql core_when), without the clock's ops: {all|any: [cond | {all|any}]};
  // exists and missing say whether the path is there (a present null is there); any other op on a missing path is false
  function predicate(ctx, w) {
    if (!isPlain(w) || !Object.keys(w).length) return true;
    var j = "all" in w ? "all" : "any", list = Array.isArray(w[j]) ? w[j] : [];
    for (var i = 0; i < list.length; i++) {
      var c = list[i], r;
      if (isPlain(c) && ("all" in c || "any" in c)) r = predicate(ctx, c);
      else { var x = atPath(ctx, isPlain(c) ? c.path : null), op = isPlain(c) ? c.op : null;
        r = op === "exists" ? x !== ABSENT : op === "missing" ? x === ABSENT : x !== ABSENT && compare(op, x, c.value) }
      if (j === "all" && !r) return false;
      if (j === "any" && r) return true;
    }
    return j === "all";
  }
  function atPath(ctx, path) {
    if (typeof path !== "string" || !path) return ABSENT;
    var cur = ctx, segs = path.split(".");
    for (var i = 0; i < segs.length; i++) { if (!isPlain(cur) || !Object.prototype.hasOwnProperty.call(cur, segs[i])) return ABSENT; cur = cur[segs[i]] }
    return cur;
  }
  function jtype(v) { return v === null ? "null" : Array.isArray(v) ? "array" : typeof v }
  function sameJson(a, b) { return jtype(a) === jtype(b) && JSON.stringify(a) === JSON.stringify(b) }
  function compare(op, a, b) {
    if (op === "eq") return sameJson(a, b);
    if (op === "ne") return !sameJson(a, b);
    if (op === "in") return Array.isArray(b) && b.some(function (y) { return sameJson(a, y) });
    if (op === "contains") return Array.isArray(a) ? a.some(function (y) { return sameJson(y, b) }) : typeof a === "string" && typeof b === "string" && a.indexOf(b) >= 0;
    if (op === "starts_with") return typeof a === "string" && typeof b === "string" && a.indexOf(b) === 0;
    if (/^(lt|le|gt|ge)$/.test(op) && jtype(a) === jtype(b) && (typeof a === "number" || typeof a === "string"))
      return op === "lt" ? a < b : op === "le" ? a <= b : op === "gt" ? a > b : a >= b;
    return false;
  }
  // ONE THING, TWO RECORDS ON SCREEN (same, on the Type's list view: a planned meeting and the call that took place): of two
  // records of one kind the drawn one is drawn, and the lender only lends its empty fields (fill) and opens it. Which is which and
  // what makes them one is the package's data: lends.where and drawn.where (predicate.v1, the ops /find takes, sent to /find
  // unchanged), a said link (its code, out from the drawn one, first), else the lender whose match.lends text holds the drawn one's
  // match.holds (at least match.min characters), nearest in time, at most within seconds apart and not more than ahead seconds
  // after. Display only: nothing is written. No kind, field or state here.
  var SAME_MAX = 86400, SAME_FIELD = /^[a-z][a-z0-9_]{0,39}$/;
  function sameOf(view, kind) {
    var s = view && isPlain(view.same) ? view.same : null; if (!s || typeof kind !== "string" || !kind) return null;
    var ats = function (v) { var a = typeof v === "string" ? [v] : Array.isArray(v) ? v : []; return a.length && a.length <= 4 && a.every(function (f) { return SAME_FIELD.test(f) }) ? a : null };
    var L = isPlain(s.lends) ? s.lends : null, D = isPlain(s.drawn) ? s.drawn : null, M = isPlain(s.match) ? s.match : null;
    if (!L || !D || !M || !isPlain(L.where) || !isPlain(D.where) || !SAME_FIELD.test(String(M.lends)) || !SAME_FIELD.test(String(M.holds))) return null;
    var la = typeof L.at === "string" ? ats(L.at) : null, da = ats(D.at), within = Number(s.within), ahead = s.ahead === undefined ? within : Number(s.ahead);
    var min = M.min === undefined ? 1 : Number(M.min), said = s.said === undefined ? NaN : linkCode(s.said);
    if (!la || !da || !(within >= 60 && within <= SAME_MAX) || !(ahead >= 0 && ahead <= SAME_MAX) || !(Math.floor(min) === min && min >= 1 && min <= 64)) return null;
    if (s.said !== undefined && !isFinite(said)) return null;
    return { kind: kind, lends: { where: L.where, at: la[0] }, drawn: { where: D.where, at: da, last: isPlain(D.last) ? D.last : null }, said: said,
             match: { lends: String(M.lends), holds: String(M.holds), min: min }, within: within * 1000, ahead: ahead * 1000,
             fill: Array.isArray(s.fill) ? s.fill.filter(function (f) { return typeof f === "string" && SAME_FIELD.test(f) }) : [] };
  }
  function isDrawn(s, b) { var h = s && isPlain(b) ? b[s.match.holds] : null; return typeof h === "string" && h.length >= s.match.min && b.kind === s.kind && predicate({ record: b }, s.drawn.where) }
  function isLender(s, b) { return !!s && isPlain(b) && b.kind === s.kind && !isDrawn(s, b) && predicate({ record: b }, s.lends.where) }
  function lends(s, b) { return isLender(s, b) && typeof b[s.match.lends] === "string" }   // a lender that can be matched: its text is there (an invite may hold no link)
  function drawnAt(s, b) { for (var i = 0; i < s.drawn.at.length; i++) if (b[s.drawn.at[i]]) return Date.parse(b[s.drawn.at[i]]); return NaN }
  function lentAt(s, b) { return Date.parse(b[s.lends.at]) }
  function lastOf(s, b) { return !!s.drawn.last && predicate({ record: b }, s.drawn.last) }
  // the drawn records said or found for one lender, best first: those last says come after the others, then the newest
  function drawnFirst(s) { return function (x, y) { var p = parse(x.body), q = parse(y.body); return lastOf(s, p) - lastOf(s, q) || drawnAt(s, q) - drawnAt(s, p) } }
  function lenderFor(s, d, recs) {
    if (!s || !isDrawn(s, d)) return null;
    var best = null, gap = s.within + 1, at = drawnAt(s, d), h = d[s.match.holds];
    recs.forEach(function (r) {
      var b = parse(r.body); if (!lends(s, b) || b[s.match.lends].indexOf(h) < 0) return;
      var t = lentAt(s, b); if (t - at > s.ahead) return;   // still well ahead: the next one on the same text
      var g = Math.abs(t - at); if (g < gap) { gap = g; best = r }
    });
    return best;
  }
  // the drawn record with what only its lender says (same.fill), where its own is empty
  function lent(s, d, l) {
    var out = Object.assign({}, d);
    if (s) s.fill.forEach(function (f) { if (l && l[f] != null && (out[f] == null || out[f] === "")) out[f] = l[f] });
    return out;
  }
  // a list's records: a lender whose drawn record is in the list is not a row of its own, the drawn one's row takes what it lends
  function oneEach(recs, s) {
    if (!s) return recs;
    var gone = [], got = recs.map(function (r) {
      var b = parse(r.body), p = lenderFor(s, b, recs); if (!p) return r;
      gone.push(p.id); return Object.assign({}, r, { body: lent(s, b, parse(p.body)) });
    });
    return got.filter(function (r) { return gone.indexOf(r.id) < 0 });
  }
  // a row's length: its seconds when the service gave them, else from its start to its end; none while it runs
  function lengthOf(body, ln) {
    if (!isPlain(ln)) return null;
    var sec = ln.seconds && typeof body[ln.seconds] === "number" ? body[ln.seconds] : null;
    if (sec == null && typeof body[ln.from] === "string" && typeof body[ln.to] === "string") {
      var a = Date.parse(body[ln.from]), b = Date.parse(body[ln.to]); if (isFinite(a) && isFinite(b) && b > a) sec = (b - a) / 1000;
    }
    if (sec == null || !(sec > 0)) return null;
    var x = Math.round(sec), h = Math.floor(x / 3600), m = Math.floor(x / 60) % 60, s2 = x % 60;   // digits only, as the player's clock: 48:12, 1:04:05
    return (h ? h + ":" + (m < 10 ? "0" : "") + m : String(m)) + ":" + (s2 < 10 ? "0" : "") + s2;
  }
  // the Flow a Type is on, from its Kind/2 (kind:<Type>, base.flow), when the operator wrote it: as board.js readFlow
  function flowOf(brain, kind) {
    return Promise.all([brain.byKey("kind:" + kind), brain.operator()]).then(function (y) {
      var k = y[0], b = k && k.vouched && String(k.by) === String(y[1]) ? parse(k.body) : null;
      var f = b && b.base && b.base.flow;
      return f && f.stages && typeof f.field === "string" ? f : null;
    }, function () { return null });
  }
  // a list's cut (its Entry's view.cuts): a tab of the records with one field set, whatever their stage; a Flow's own stage wins
  function cutOf(type, flow, asked) {
    var cs = type && isPlain(type.list_view) && isPlain(type.list_view.cuts) ? type.list_view.cuts : null, c = cs && typeof asked === "string" && asked !== ALL ? cs[asked] : null;
    if (!isPlain(c) || typeof c.label !== "string" || !SORT.test(String(c.exists))) return null;
    return flow && flow.stages && flow.stages[asked] ? null : c;
  }
  // the list's first page as it opens: no tab asked and its first stage holds none, it opens on All, never on an empty tab while
  // the others have rows. A tab asked for, a saved list or a board (its page is empty by design: its stages are read apart) is
  // shown as asked; All with none keeps the first tab
  function openOn(p, r, boardP, readAll) {
    if (r.stage || r.list || !p || !p.flow || !p.stage || p.stage === ALL || !Array.isArray(p.recs) || p.recs.length || p.cursor) return Promise.resolve(p);
    return Promise.resolve(boardP).then(function (bd) {
      return bd ? p : readAll().then(function (a) { return a && Array.isArray(a.recs) && a.recs.length ? a : p }, function () { return p }) });
  }
  // a list shown as a board (its view's board, a Flow, not “all”): its open stages (and its done and fold ones), each read now, apart
  // and all at once, into brain.warm, for the list's route to take. The route runs only once the sidebar's releases are in, so the
  // page load starts these reads itself, beside the type read; -> {opn, flow} | null when not a board.
  // A list whose board is off (boardOn) and no stage asked: {all: true}, its table opens on All
  function boardStart(brain, kind, sort, stage) {
    return Promise.all([typeRead(brain, kind), brain.flow(kind)]).then(function (tf) {
      var lv = tf[0] && isPlain(tf[0].list_view) ? tf[0].list_view : null, fl = tf[1];
      var bv0 = boardOn(lv);
      if (!bv0) return boardOf(lv) && fl && !stage ? { all: true } : null;
      if (!fl || !isPlain(fl.stages) || stageOf(fl, stage) === ALL) return null;
      var opn = Object.keys(fl.stages).filter(function (s) { return fl.stages[s] && (fl.stages[s].kind !== "final" || s === bv0.done || s === bv0.fold) });
      if (typeof brain.warm === "function") opn.forEach(function (s) { brain.warm(kind, sort, s) });
      return { opn: opn, flow: fl };
    }).then(null, function () { return null });
  }
  // a Flow list whose view declares a board opens as its table, on All, with no Board | Table tabs; the board is drawn only for a
  // view that asks for it first (board.start: "board")
  function boardOf(lv) { return isPlain(lv) && isPlain(lv.board) && typeof lv.board.name === "string" ? lv.board : null }
  function boardOn(lv) { var b = boardOf(lv); return b && b.start === "board" ? b : null }
  // the Board | Table (or Tree | Table) tabs a list's table carries: none while its board is off
  function listViews(view) {
    if (!isPlain(view)) return null;
    if (isPlain(view.board)) return boardOn(view) ? view.board.views : null;
    return isPlain(view.tree) && isPlain(view.tree.views) ? { board: view.tree.views.tree, table: view.tree.views.table } : null;
  }
  // a pinned record whose Type says it opens as a list (sidebar.js opensOf: its route, read from the fields its Type's view names): that
  // list, ?t=<Type>&st=&s=&l=<the Type's own view, else the record's id>, never the record page. Anything else: null
  function listLink(e) {
    var o = e && e.pin === "pinned" && typeof e.id === "string" && ID.test(e.id) && isPlain(e.opens) ? e.opens : null;
    return o && typeof o.t === "string" && TYPE.test(o.t)
      ? href({ type: o.t, stage: o.st || undefined, sort: o.s || undefined, list: o.l && VIEW_ID.test(o.l) ? o.l : e.id.toLowerCase() }) : null;
  }
  // the tab one of the user's own saved lists opens on, its link naming none: the stage its where asks for (eq), else a cut its
  // where asks for (exists), else every stage. Its rows are its where's, never narrowed to the Flow's start stage as well
  function savedStage(where, flow, type) {
    if (!flow || !isPlain(where)) return flow ? ALL : null;
    var cs = Array.isArray(where.all) ? where.all : [where];
    var s = cs.filter(function (c) { return isPlain(c) && c.path === "record." + flow.field && c.op === "eq" && typeof c.value === "string" && flow.stages[c.value] })[0];
    if (s) return s.value;
    var cuts = type && isPlain(type.list_view) && isPlain(type.list_view.cuts) ? type.list_view.cuts : {};
    return Object.keys(cuts).filter(function (k) { return cutOf(type, flow, k) && cs.some(function (c) { return isPlain(c) && c.op === "exists" && c.path === "record." + cuts[k].exists }) })[0] || ALL;
  }
  // a list page's Pin (sidebar.js listPinOf): a list of the user's own open (?l=<id>) is pinned as it is; else the page's route, {t: its
  // Type, st: the tab shown, s: its order, l: the Type's own view}, each "" when none, and the name it shows (its title, then its tab).
  // The record for it is made by the package that keeps lists (pinList), never here
  function listPinOf(r, e, flow, stage, view, saved, cuts) {
    if (!e || !r.type || !TYPE.test(r.type)) return undefined;
    if (r.list && ID.test(r.list)) return { id: r.list };
    var st = flow && stage ? String(stage) : "", l = r.list && VIEW_ID.test(r.list) ? r.list : "", tab = null;
    if (st && st !== ALL) tab = cuts.indexOf(st) >= 0 && isPlain(view) && isPlain(view.cuts) && view.cuts[st] ? view.cuts[st].label : stageLabel(view, flow.field, st);
    if (l && saved) tab = saved.name;
    return { route: { t: r.type, st: st, s: r.sort && SORT.test(r.sort) ? r.sort : "", l: l }, name: (String(e.label || r.type) + (tab ? " \u00b7 " + tab : "")).slice(0, 200) };
  }
  function stageOf(flow, asked) {
    if (!flow) return null;
    if (asked === ALL) return ALL;
    var names = Object.keys(flow.stages);
    if (asked && names.indexOf(asked) >= 0) return asked;
    return names.filter(function (s) { return flow.stages[s] && flow.stages[s].start })[0] || names[0] || null;
  }

  function row(rec, kind, type) {
    var body = parse(rec.body), out = { key: rec.id, kind: kind };
    var name = nameOf(body, type);
    if (name) out.name = name;
    if (body && typeof body.about === "string" && body.about) out.sub = body.about;
    return out;
  }

  // ── the brain, as the viewer looking ────────────────────────────────────────────────────────────────────────────────────
  // the core's door for a named Connection (core/api/connections.py door): POST /api/connections/<name> {call, args, node}, as
  // the browser's own session (never a token), from this site's own Origin. The node binds the call to one record the viewer
  // may see; a reader's args come from that record, never from here. Its answer is broker.v1's: {status, answer | reason}.
  var DOOR_NAME = /^[a-z][a-z0-9-]{0,40}$/, DOOR_CALL = /^[a-z0-9][a-z0-9_.-]{0,63}$/, DOOR_VALUE = /^[A-Za-z0-9_-]{1,64}$/;
  // early: the reads host.html's own script started before any file of the Shell arrived ({take(path)}: that read's answer,
  // once, or null), so a page's first reads cost no wave of their own
  // KEPT READS: what the core last answered this person, so a page shows at once and is refreshed behind. Never anyone else's: an
  // answer is kept under the caller and the groups they are in, and is used only once /v1/whoami, read live, has named the same
  // (makeBrain's gate); another name drops every copy. Sign-out and a 401 drop all of it, in every tab (the mark in localStorage).
  // Each visit asks the core again whatever it shows, and an answer that says the record is not there drops its copy. It lives in
  // the browser's Cache Storage.
  var KEPT = "shell-kept ", KEPT_MARK = "shell.kept", KEPT_MOST = 400, KEPT_BIG = 400000, KEPT_AGE = 3 * 86400000, KEPT_ASK = 600000;
  function keepable(path) {   // a record, a walk, a list's find; never a search, a stream or who is asking
    return (/^\/(node\/|nodes\?|walk\?|find\?kind=)/.test(path) && path.indexOf("%22contains%22") < 0) || path === "/api/connections";
  }
  function sameAnswer(a, b) {   // a list's cursor is sealed anew on every read, and a meter counts the read itself
    if (a === b) return true;
    var strip = function (t) { return JSON.stringify(JSON.parse(t), function (k, v) { return k === "cursor" || k === "meter" ? undefined : v }) };
    try { return strip(a) === strip(b) } catch (e) { return false }
  }
  function makeKept(win, scripts) {
    var name = null, mem = {}, count = 0, cacheP = null, puts = 0;
    function mark() { try { return win.localStorage.getItem(KEPT_MARK) } catch (e) { return null } }
    function mine() { if (name && mark() === name) return true; name = null; mem = {}; cacheP = null; return false }
    function store() { try { return win.caches || null } catch (e) { return null } }
    function sweep(but) {
      var s = store(); if (!s) return Promise.resolve();
      return s.keys().then(function (ks) { return Promise.all(ks.filter(function (k) { return k.indexOf(KEPT) === 0 && k !== but }).map(function (k) { return s.delete(k) })) }).catch(function () {});
    }
    function hash(t) { var a = 5381, b = 52711; for (var i = 0; i < t.length; i++) { a = (a * 33 ^ t.charCodeAt(i)) >>> 0; b = (b * 31 + t.charCodeAt(i)) >>> 0 } return a.toString(36) + b.toString(36) }
    var key = function (path) { return "/shell-kept" + path };
    var kept = {
      // who is asking, as the core just said: their copies, and no one else's
      open: function (who) {
        var me = who && (who.caller || who.person); if (!me) { name = null; mem = {}; return Promise.resolve() }
        var groups = ((who && who.groups) || []).map(function (g) { return String(g.id) }).sort().join(",");
        // not under the Shell's scripts: the copies are the core's answers, the same whatever version asked, and naming the version would
        // drop them all at every install
        var nm = KEPT + String(me) + " " + hash(groups);
        if (name !== nm) mem = {};
        try { win.localStorage.setItem(KEPT_MARK, nm) } catch (e) { name = null; return Promise.resolve() }
        name = nm; sweep(nm); cacheP = store() ? store().open(nm).catch(function () { return null }) : null;
        return Promise.resolve();
      },
      shut: function () { name = null; mem = {}; cacheP = null },
      // the last answer to this read, as text, or null
      get: function (path) {
        if (!mine()) return Promise.resolve(null);
        if (typeof mem[path] === "string") return Promise.resolve(mem[path]);
        if (!cacheP) return Promise.resolve(null);
        return cacheP.then(function (c) { return c ? c.match(key(path)) : null }).then(function (r) {
          if (!r || !(Date.now() - Number(r.headers.get("x-at")) < KEPT_AGE)) return null;
          return r.text().then(function (t) { if (!mine()) return null; if (typeof mem[path] !== "string") mem[path] = t; return mem[path] });
        }).catch(function () { return null });
      },
      put: function (path, text) {
        if (!mine() || typeof text !== "string" || text.length > KEPT_BIG) return;
        if (typeof mem[path] !== "string" && ++count > KEPT_MOST) { mem = {}; count = 1 }
        if (mem[path] === text) return;   // the copy on disk is this one, or one as good
        mem[path] = text;
        var was = name; if (!cacheP) return;
        cacheP.then(function (c) {
          if (!c || !mine() || name !== was) return;
          return c.put(key(path), new win.Response(text, { headers: { "x-at": String(Date.now()) } })).then(function () {
            if (!mine() || name !== was) return sweep(mark());   // signed out meanwhile
            if (++puts % 60 === 0) return c.keys().then(function (ks) { return Promise.all(ks.slice(0, Math.max(0, ks.length - KEPT_MOST)).map(function (k) { return c.delete(k) })) });
          });
        }).catch(function () {});
      },
      drop: function (path) { delete mem[path]; if (cacheP) cacheP.then(function (c) { return c && c.delete(key(path)) }).catch(function () {}) },
      // the viewer wrote something: every record and list is read again before it shows; the Types, releases and the sidebar's records stand
      wrote: function () {
        var stays = function (p) { return p.indexOf("/nodes?key=") === 0 ? p.indexOf("&of=me") < 0 : /^\/nodes\?ids=.*&facts_limit=1&links_limit=1$|^\/walk\?.*&kind=in&dir=in&/.test(p) };
        Object.keys(mem).forEach(function (p) { if (!stays(p)) delete mem[p] });
        if (cacheP) cacheP.then(function (c) { return c && c.keys().then(function (ks) { return Promise.all(ks.map(function (q) {
          var u = new URL(q.url); return stays((u.pathname + u.search).replace(/^\/shell-kept/, "")) ? null : c.delete(q) })) }) }).catch(function () {});
      },
      // signed out: nothing is left, here or in another tab
      dropAll: function () { try { win.localStorage.removeItem(KEPT_MARK) } catch (e) {} name = null; mem = {}; cacheP = null; return sweep(null) },
    };
    return kept;
  }

  // a View's each(..., where=...) as pkg/viewread.py reads it: the item is kept only when the where reads exactly true. What
  // viewread knows is known here (a path, a literal, $eq, $ne, $all, $str, $first, $each with order/desc/lim, $older, $any);
  // anything else reads as missing, so an
  // unknown operator or a malformed where keeps no row, never every row. scope: {p: [the record as read], "@": the item}
  var VR_TIME = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2})(\.\d{1,9})?)?(Z|[+-]\d{2}:\d{2})$/;
  function vrSeconds(v) {
    var m = typeof v === "string" ? VR_TIME.exec(v) : null; if (!m) return null;
    var y = +m[1], mo = +m[2], d = +m[3], h = +m[4], mi = +m[5], sec = +(m[6] || 0);
    var t = Date.UTC(y, mo - 1, d, h, mi, sec), c = new Date(t);
    if (y < 1 || h > 23 || mi > 59 || sec > 59 || c.getUTCFullYear() !== y || c.getUTCMonth() !== mo - 1 || c.getUTCDate() !== d) return null;
    t = t / 1000;
    if (m[8] !== "Z") t -= (m[8][0] === "+" ? 1 : -1) * (+m[8].slice(1, 3) * 3600 + +m[8].slice(4, 6) * 60);
    return t + (m[7] ? parseFloat(m[7]) : 0);
  }
  function vrIsPath(v) { return typeof v === "string" && (v === "@" || v.indexOf("@/") === 0 || v.indexOf("/p") === 0) }
  function vrAt(ptr, scope) {
    if (ptr === "@") return scope["@"];
    var at = ptr.indexOf("@/") === 0, x = at ? scope["@"] : { p: scope.p }, rest = at ? ptr.slice(2) : ptr.slice(1);
    var segs = rest ? rest.split("/") : [];
    for (var i = 0; i < segs.length; i++) {
      if (x === undefined || x === null) return undefined;
      if (Array.isArray(x)) { if (/^[0-9]+$/.test(segs[i]) && +segs[i] < x.length) x = x[+segs[i]]; else return undefined }
      else if (isPlain(x)) x = Object.prototype.hasOwnProperty.call(x, segs[i]) ? x[segs[i]] : undefined;
      else return undefined;
    }
    return x;
  }
  function vrMissing(v) { return v === undefined || v === null }
  function vrSame(a, b) {   // Python's ==, on what JSON can carry
    var num = function (v) { return typeof v === "number" || typeof v === "boolean" };
    if (num(a) && num(b)) return Number(a) === Number(b);
    if (typeof a === "string" || typeof b === "string") return a === b;
    if (vrMissing(a) || vrMissing(b)) return vrMissing(a) && vrMissing(b);
    if (Array.isArray(a) || Array.isArray(b)) return Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every(function (x, i) { return vrSame(x, b[i]) });
    if (isPlain(a) && isPlain(b)) { var ka = Object.keys(a), kb = Object.keys(b); return ka.length === kb.length && ka.every(function (k) { return Object.prototype.hasOwnProperty.call(b, k) && vrSame(a[k], b[k]) }) }
    return false;
  }
  function vrText(v) {
    if (vrMissing(v)) return undefined;
    if (typeof v === "boolean") return v ? "true" : "false";
    if (typeof v === "object") return JSON.stringify(v);
    return String(v);
  }
  function vrItems(src, scope) {
    if (typeof src === "string") { var v = vrAt(src, scope); return Array.isArray(v) ? v.slice() : [] }
    if (!isPlain(src)) return [];
    var p0 = (scope.p && scope.p[0]) || {};
    if ("$facts" in src) { var kinds = Array.isArray(src.kinds) ? src.kinds : [];
      return (p0.facts || []).filter(function (f) { return kinds.indexOf(((f && f.body) || {}).kind) >= 0 }) }
    if (!("$ends" in src)) return [];
    var owner = src.$ends === "/p" ? p0 : scope["@"] || {}, code = src.code;
    return ((owner && owner.ends) || []).filter(function (e) {
      return (!src.kind || (e.body || {}).kind === src.kind) && (!src.dir || e.dir === src.dir)
        && (vrMissing(code) || (Array.isArray(code) ? code.indexOf(e.kind) >= 0 : e.kind === code)) });
  }
  // what order_by sorts on (viewread.sort_key): numbers, then times by the moment, then text; anything else null, sorted last
  function vrSortKey(v) {
    if (typeof v === "number" && isFinite(v)) return [0, v];
    if (typeof v === "string") { var t = vrSeconds(v); return t !== null ? [1, t] : [2, v] }
    return null;
  }
  function vrCmp(a, b) { return a[0] !== b[0] ? a[0] - b[0] : a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0 }
  // the kept items in order_by's order (desc: largest or newest first; equal ones keep their order; missing last), the first
  // lim of them; an order, desc or lim of another shape keeps none (viewread.arrange)
  function vrArrange(e, items, scope) {
    var order = e.order, desc = "desc" in e ? e.desc : false, lim = e.lim;
    if (("order" in e && !(typeof order === "string" && (order === "@" || order.indexOf("@/") === 0))) || typeof desc !== "boolean"
        || ("lim" in e && !(typeof lim === "number" && Number.isInteger(lim) && lim >= 1))) return [];
    if ("order" in e) {
      var keyed = items.map(function (x) { var o = {}; Object.keys(scope).forEach(function (k) { o[k] = scope[k] }); o["@"] = x; return [vrSortKey(vrAt(order, o)), x] });
      items = keyed.filter(function (q) { return q[0] !== null }).sort(function (a, b) { return desc ? vrCmp(b[0], a[0]) : vrCmp(a[0], b[0]) })
        .concat(keyed.filter(function (q) { return q[0] === null })).map(function (q) { return q[1] });
    }
    return "lim" in e ? items.slice(0, lim) : items;
  }
  function vrValue(e, scope, now) {
    if (vrIsPath(e)) return vrAt(e, scope);
    if (!isPlain(e)) return e;
    var with_ = function (item) { var o = {}; Object.keys(scope).forEach(function (k) { o[k] = scope[k] }); o["@"] = item; return o };
    if ("$each" in e) return vrArrange(e, vrItems(e.$each, scope).filter(function (item) {
      return !("where" in e) || vrValue(e.where, with_(item), now) === true }), scope).reduce(function (rows, item) {
      var inner = with_(item);
      if (!("pick" in e)) { rows.push(item); return rows }
      var row = {}; Object.keys(e.pick || {}).forEach(function (k) { var v = vrValue(e.pick[k], inner, now); if (!vrMissing(v)) row[k] = v });
      rows.push(row); return rows;
    }, []);
    if ("$str" in e) return typeof e.$str === "string" ? vrText(vrAt(e.$str, scope)) : undefined;
    if ("$first" in e) {
      var got = vrItems(e.$first, scope);
      if (e.newest) got = got.map(function (x) { return [vrSeconds(vrAt("@" + e.newest, { "@": x })), x] }).filter(function (q) { return q[0] !== null })
        .sort(function (a, b) { return b[0] - a[0] }).map(function (q) { return q[1] });
      return got.length && typeof e.of === "string" ? vrAt("@" + e.of, { "@": got[0] }) : undefined;
    }
    if ("$eq" in e) {
      if (!Array.isArray(e.$eq) || e.$eq.length !== 2) return undefined;
      var a = vrValue(e.$eq[0], scope, now), b = vrValue(e.$eq[1], scope, now);
      return !vrMissing(a) && !vrMissing(b) && vrSame(a, b);
    }
    if ("$ne" in e) {   // not $eq: a missing side is never equal
      if (!Array.isArray(e.$ne) || e.$ne.length !== 2) return undefined;
      var x = vrValue(e.$ne[0], scope, now), y = vrValue(e.$ne[1], scope, now);
      return !(!vrMissing(x) && !vrMissing(y) && vrSame(x, y));
    }
    if ("$all" in e) return Array.isArray(e.$all) && e.$all.length > 0 && e.$all.every(function (t) { return vrValue(t, scope, now) === true });
    if ("$older" in e) {
      var t = vrSeconds(vrValue(e.$older, scope, now)), span = vrValue(e.than, scope, now);
      var good = typeof span === "number" && isFinite(span) && span >= 0;
      return t === null || !good ? e["default"] : now - t > span;
    }
    if ("$any" in e) {
      var rows = vrValue(e.$any, scope, now);
      if (!Array.isArray(rows) || !rows.length) return e["default"];
      return rows.some(function (r) { return vrValue(e.test, with_(r), now) === true });
    }
    return undefined;
  }
  // keep an item of each(...) only when its where reads exactly true; no where keeps it. record: the read ({id, body, at, facts, ends})
  function viewWhere(spec, item, record, now) {
    if (!spec || !("where" in spec)) return true;
    try { return vrValue(spec.where, { p: [record || {}], "@": item }, now === undefined ? Date.now() / 1000 : now) === true } catch (e) { return false }
  }

  function makeBrain(fetchFn, onSignedOut, early, kept) {
    var memo = {}, joinedSeen = null;   // joinedSeen: the rows a list sorted by a joined column has given so far (joinedPage)
    // a visit: on while its page may show kept answers; pend: the reads refreshing what it showed; got: what they answered, for
    // the one redraw when something changed
    var visit = { on: false, pend: [], got: null }, gateP = null, gateAt = 0, epoch = 0;
    // what was read before a write, a change or a fresh start is never kept, nor drawn from, after it
    function live() { epoch++; unwarm(); visit = { on: false, pend: [], got: null } }
    function gate() {   // the viewer, asked of the core live, before any kept answer is used; asked again after ten minutes
      if (!gateP || Date.now() - gateAt > KEPT_ASK) {
        if (gateP) delete memo.whoami;
        gateAt = Date.now();
        gateP = brain.whoami().then(function (w) { return kept.open(w) }).catch(function () { kept.shut(); gateP = null });
      }
      return gateP;
    }
    function forget(all) { Object.keys(memo).forEach(function (k) { if (all ? k !== "whoami" && k !== "operator" : k.indexOf("id:") === 0) delete memo[k] }) }
    var connWarm = null;
    var warmed = {};
    // a node changed: every kept read that names it goes, its record (id:<node>) and what was walked from it (id:filedIn:<node>:..,
    // id:members:<node>), so a filing added this visit is read again
    function forgetNodes(ids) {
      Object.keys(memo).forEach(function (k) { if (k.indexOf("id:") === 0 && k.slice(3).toLowerCase().split(":").some(function (p) { return ids[p] })) delete memo[k] });
    }
    function once(k, f) { return memo[k] || (memo[k] = Promise.resolve().then(f).catch(function (e) { delete memo[k]; throw e })) }
    function token() { try { return sessionStorage.getItem("brain.token") } catch (e) { return null } }
    // Every request that changes something goes out here and nowhere else (tests/onedoor_test.js). The session is a cookie every tab
    // shares, so a page left open may by now be signed in as someone else: who that is is asked afresh right before each one, with
    // the same credentials it will carry, and nothing goes out unless it is still who the page was loaded for. Each request asks its
    // own question: one already on its way is never waited for instead, since it may have been answered before a later press or a
    // tool's answer. again: asked once more when the answer is in, so what was made or found for anyone else is never shown. as: who
    // must be signed in instead, for a step after one that changes the session on purpose (testStep)
    var loadedFor = null;
    function idOf(w) { var id = w && w.caller; return typeof id === "string" && id ? id.toLowerCase() : null }
    function nowIs(auth) {
      return Promise.resolve().then(function () {
        return fetchFn("/v1" + WHO, { headers: Object.assign({ Accept: "application/json" }, auth ? { Authorization: auth } : {}), credentials: "same-origin", cache: "no-store" });
      }).then(function (r) {
        if (r.status === 401) { if (onSignedOut) onSignedOut(); throw new Error("401") }
        return r.ok ? r.json() : null;
      }).then(idOf);
    }
    function sameStill(auth, as) {
      return (loadedFor ? Promise.resolve() : brain.whoami()).then(function () { return nowIs(auth) }).then(function (id) {
        if (!id || id !== (as === undefined ? loadedFor : String(as || "").toLowerCase())) throw new Error("the session changed");
      });
    }
    function send(path, init, again, as) {
      var auth = init.headers && init.headers.Authorization;
      return sameStill(auth, as).then(function () { return fetchFn(path, init) }).then(function (r) {
        return again ? sameStill(auth, as).then(function () { return r }) : r;
      });
    }
    var follows = {}, asks = {};   // asks: names being asked for, per kind (named)
    // one record's facts of these kinds, for its mark: the records asked for in one turn go together, a read per 50 (factRows)
    var faceAsks = {};
    function faceFacts(self, kinds, id) {
      var ak = kinds.join();
      return new Promise(function (done) {
        var q = faceAsks[ak] || (faceAsks[ak] = []); q.push({ id: id, done: done });
        if (q.length > 1) return;
        setTimeout(function () { delete faceAsks[ak]; self.factRows({ kinds: kinds }, q).then(function (m) { q.forEach(function (x) { x.done(m[x.id]) }) }) }, 0);
      });
    }
    function follow(id) {
      var f = { subs: [], stopped: false, ctl: null }, cursor = null, back = 0;
      f.stop = function () { f.stopped = true; if (f.ctl) try { f.ctl.abort() } catch (e) {} };
      (function round() {
        if (f.stopped) return;
        var h = { Accept: "application/json" }, t = token(); if (t) h.Authorization = "Bearer " + t;
        f.ctl = typeof AbortController === "function" ? new AbortController() : null;
        fetchFn("/v1/stream?nodes=" + id + "&wait=25&lim=200" + (cursor ? "&cursor=" + encodeURIComponent(cursor) : ""),
                { headers: h, credentials: "same-origin", cache: "no-store", signal: f.ctl ? f.ctl.signal : undefined }).then(function (r) {
          if (r.status === 401) { f.stopped = true; return null }
          if (r.status === 400) cursor = null;   // a cursor a restart expired: start again from now
          if (!r.ok) throw new Error(String(r.status));
          return r.json();
        }).then(function (j) {
          if (f.stopped || !j) return;
          back = 0; cursor = j.cursor || null;
          var ev = Array.isArray(j.events) ? j.events : [];
          if (ev.length) {
            live();   // it changed now: read live
            var ids = {}; ev.forEach(function (e) { ids[String(e.node).toLowerCase()] = 1 });
            forgetNodes(ids);
            f.subs.slice().forEach(function (s) { try { s() } catch (e) {} });
          }
          round();
        }, function () { if (f.stopped) return; back = Math.min(back ? back * 2 : 1000, 15000); setTimeout(round, back) });
      })();
      return f;
    }
    function unwarm() { if (early && typeof early.forget === "function") early.forget() }
    function taken(path) { var r = early && typeof early.take === "function" ? early.take(path) : null; return r && typeof r.then === "function" ? r : null }
    function door(a) {
      if (!DOOR_NAME.test(String(a.connection)) || !DOOR_CALL.test(String(a.call))) return Promise.reject(new Error("connection"));
      if (a.node != null && !ID.test(String(a.node))) return Promise.reject(new Error("node"));
      var body = { call: a.call };
      if (a.args && typeof a.args === "object") body.args = a.args;
      // a call the catalog's brand part names carries the viewer's own name for {brand}, else the face's brand name, in the argument it
      // names, when the page gave none; with neither nothing is added and the service's own default stands
      var bArg = typeof shellCatalog !== "undefined" && shellCatalog && typeof shellCatalog.brandArg === "function" ? shellCatalog.brandArg(String(a.connection), String(a.call)) : null;
      var bName = bArg && typeof brain.brandArg === "function" ? brain.brandArg() : null;
      if (bArg && typeof bName === "string" && bName && !(body.args && body.args[bArg] != null && String(body.args[bArg]).trim())) body.args = Object.assign({}, body.args || {}, (function () { var o = {}; o[bArg] = bName; return o })());
      if (a.node != null) body.node = String(a.node);
      return send("/api/connections/" + encodeURIComponent(a.connection), { method: "POST", credentials: "same-origin", cache: "no-store",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then(function (r) {
        if (r.status === 401 && onSignedOut) onSignedOut();
        return r.json().then(function (j) {
          if (!r.ok || !j || j.status !== "ok") {
            var e = new Error((j && (j.reason || j.error)) || String(r.status));
            e.refused = (r.status >= 400 && r.status < 500 && r.status !== 408 && r.status !== 429) || (!!j && j.status === "refused");   // the door said no, not a network that failed
            if (r.status === 409 && j && j.reason === "connect first") e.connect = String(a.connection);   // no Grant active: the press offers Connect (brain.connectGrant)
            throw e;
          }
          return j.answer;
        });
      });
    }
    function ask(path, signal, fresh) {   // one read, live
      var h = { Accept: "application/json" }, t = token();
      if (t) h.Authorization = "Bearer " + t;
      return ((!fresh && !signal && taken(path)) || fetchFn(path.indexOf("/api/") === 0 ? path : "/v1" + path, { headers: h, credentials: "same-origin", cache: "no-store", signal: signal })).then(function (r) {
        if (r.status === 401) { onSignedOut(); throw new Error("401") }
        if (kept && (r.status === 404 || r.status === 403)) kept.drop(path);
        if (r.status === 404) return null;
        if (!r.ok) throw new Error(String(r.status));
        return r;
      });
    }
    // the same read asked again while the first is on its way shares its answer
    var flying = {};
    function liveText(path) {
      var asked = epoch, k = asked + " " + path;
      if (flying[k]) return flying[k];
      var p = flying[k] = ask(path).then(function (r) { return r ? r.text() : null }).then(function (t) {
        if (flying[k] === p) delete flying[k];
        if (t !== null) gate().then(function () { if (asked === epoch) kept.put(path, t) });   // kept once it is known whose it is
        return t;
      }, function (e) { if (flying[k] === p) delete flying[k]; throw e });
      return p;
    }
    function said(t) { return t === null ? null : JSON.parse(t) }
    // a read: live. While a visit draws, the kept answer stands in for one still on its way; the live one is compared with it as
    // it arrives, and a difference is drawn then (start's settle)
    function v1(path, fresh) {
      if (fresh === true) return ask(path, null, true).then(r => r ? r.json() : null);
      if (!kept || !keepable(path)) return ask(path).then(function (r) { return r ? r.json() : null });
      var v = visit;
      if (v.got && path in v.got && Date.now() < v.until) { var g = v.got[path]; delete v.got[path]; return Promise.resolve(said(g)) }
      var net = liveText(path);
      if (!v.on || (v.asked = v.asked || {})[path]) return net.then(said);   // the kept answer stands in once a visit: a read asked again in it is live
      v.asked[path] = 1;
      return new Promise(function (ok, no) {
        var done = false;
        net.then(function (t) { if (!done) { done = true; ok(said(t)) } }, function (e) { if (!done) { done = true; no(e) } });
        gate().then(function () { return kept.get(path) }).then(function (old) {
          if (done || old === null) return;
          done = true; ok(said(old));
          v.fresh = v.fresh || {};
          v.pend.push(net.then(function (t) { v.fresh[path] = t; if (t === null || !sameAnswer(old, t)) v.changed = true },
                               function (e) { if (/^(401|403|410)$/.test(String(e && e.message))) v.changed = true }));
        });
      });
    }
    // the operator's record at a key: of=operator, so the read waits on no other (the record's own `by` is still checked
    // against /v1/health's operator by whoever needs it)
    function atKey(key) {
      return v1(keyPath(key)).then(function (a) { return a && a.nodes && a.nodes[0] ? record(a.nodes[0]) : null });
    }
    // records by id: the ids asked in one turn are read together, in one GET /v1/nodes?ids= (at most NODES_AT_ONCE); an id the
    // answer leaves unread (its byte or time budget) is read again alone. One id alone is GET /v1/node/<id>.
    var queued = [];
    function readById(id) {
      return new Promise(function (ok, no) {
        queued.push({ id: id, ok: ok, no: no });
        if (queued.length === 1) Promise.resolve().then(flush);
      });
    }
    function readOne(id) { return v1(nodePath(id)).then(record) }
    function flush() {
      var all = queued; queued = [];
      // the Installed records' facts are their older versions (often hundreds of KB): read without
      var bare = function (q) { return /^\{"kind": ?"Installed"/.test(String(walked[q.id] || "")) }, inst = all.filter(bare);
      if (inst.length > 1) { together(inst, "&facts_limit=1&links_limit=1"); all = all.filter(function (q) { return !bare(q) }) }
      together(all, "&facts_limit=20");
    }
    function together(all, limit) {
      for (var i = 0; i < all.length; i += NODES_AT_ONCE) (function (part) {
        if (part.length === 1) return readOne(part[0].id).then(part[0].ok, part[0].no);
        v1("/nodes?ids=" + part.map(function (q) { return encodeURIComponent(q.id) }).join(",") + limit).then(function (a) {
          var by = {}, unread = {};
          ((a && a.nodes) || []).forEach(function (n) { by[String(n.id).toLowerCase()] = n });
          ((a && a.unread) || []).forEach(function (u) { unread[String(u).toLowerCase()] = true });
          part.forEach(function (q) {
            var k = String(q.id).toLowerCase();
            if (by[k]) q.ok(record(by[k])); else if (unread[k]) readOne(q.id).then(q.ok, q.no); else q.ok(null);   // missing: as a 404
          });
        }, function (e) { part.forEach(function (q) { q.no(e) }) });
      })(all.slice(i, i + NODES_AT_ONCE));
    }
    // releases by key, in one GET /v1/nodes?key=..&key=.. with only the two fields the sidebar reads (types, uses); each key read
    // once a page load (a release never changes: a change is a new version). A key the answer leaves unread is read alone.
    var rel = {};
    function releases(keys) {
      var want = keys.filter(function (k, i) { return typeof k === "string" && !rel[k] && keys.indexOf(k) === i });
      for (var i = 0; i < want.length; i += NODES_AT_ONCE) (function (part) {
        var p = v1("/nodes?" + part.map(function (k) { return "key=" + encodeURIComponent(k) }).join("&") + "&of=operator" + RELEASE_READ).then(function (a) {
          var by = {}, unread = {};
          ((a && a.nodes) || []).forEach(function (n) { by[n.key] = record(n) });
          ((a && a.unread) || []).forEach(function (u) { unread[u] = true });
          return { by: by, unread: unread };
        });
        part.forEach(function (k) {
          rel[k] = p.then(function (x) {
            if (!x.unread[k]) return x.by[k] || null;
            return v1("/nodes?key=" + encodeURIComponent(k) + "&of=operator" + RELEASE_READ).then(function (a) { return a && a.nodes && a.nodes[0] ? record(a.nodes[0]) : null });
          }).catch(function (e) { delete rel[k]; throw e });
        });
      })(want.slice(i, i + NODES_AT_ONCE));
      return Promise.all(keys.map(function (k) { return rel[k] || Promise.resolve(null) }));
    }
    // what a walk answered of each record (its body's first characters), kept for releasesAhead
    var walked = {};
    // a projection (pkg/view.py): one read of the record with the facts and the linked records its fields go over, then each
    // field picked from them. The recipe is the Type's own; the core checks the read as it checks every read, so a fact or a
    // linked record the viewer may not see is never in it. A recipe part this reader does not know answers nothing.
    function project(recipe, params, note) {   // note: told each record the answer is drawn from (drawing)
      var key = params && params.key, rd = recipe && recipe.reads && recipe.reads[0] && recipe.reads[0].read;
      if (!rd || !ID.test(String(key))) return Promise.resolve(null);
      var q = "?facts_limit=200&links_limit=500" + (rd.facts && rd.facts.length ? "&fact_kinds=" + rd.facts.map(encodeURIComponent).join(",") : "")
            + (rd.ends_any ? "&ends=1" : rd.ends && rd.ends.length ? "&ends=1&ends_kinds=" + rd.ends.map(encodeURIComponent).join(",") : "");
      return v1("/node/" + encodeURIComponent(String(key)) + q).then(function (n) {
        if (!n) return null;
        var own = typeof n.body === "string" ? parse(n.body) || {} : n.body || {};
        var facts = (n.facts || []).map(function (f) { return { id: f.id, at: f.at, by: f.by, source: f.source, body: typeof f.body === "string" ? parse(f.body) || {} : f.body || {} } });
        var ends = (n.links || []).filter(function (l) { return l.node }).map(function (l) {
          return { kind: l.kind, dir: l.dir, id: String(l.node.id), body: parse(l.node.body) || {}, at: l.node.at, rev: l.node.rev, by: l.node.by } });
        if (note) { note(n.id || key, own, n.rev, facts, rd.facts && rd.facts.length ? rd.facts : null); ends.forEach(function (e) { note(e.id, e.body) }) }
        // what is filed in it (a Filed link, the core's in): a node's links leave those out, so they are walked, as a collection's
        var filedDirs = ["in", "out"].filter(function (dir) { return Object.keys(recipe.shape || {}).some(function (f) { var e = recipe.shape[f] && recipe.shape[f].$each;
          return e && e.$ends && e.dir === dir && (Array.isArray(e.code) ? e.code.indexOf("in") >= 0 : e.code === "in") }) });   // out: where it is kept (a space's Who can see this)
        var inP = Promise.all(filedDirs.map(function (fdir) { return v1("/walk?node=" + encodeURIComponent(String(key)) + "&kind=in&dir=" + fdir + "&depth=1&lim=200").then(function (w) {
          var seen = {};
          var ids = ((w && w.results) || []).filter(function (r) { return r.depth === 1 && ID.test(String(r.id)) && !seen[r.id] && (seen[r.id] = true) })
            .map(function (r) { return String(r.id) }).slice(0, 100);
          if (!ids.length) return [];
          var parts = []; for (var i = 0; i < ids.length; i += 50) parts.push(v1("/nodes?ids=" + ids.slice(i, i + 50).map(encodeURIComponent).join(",") + "&facts_limit=1&links_limit=1"));
          return Promise.all(parts).then(function (as) {   // the walk says only each body's first characters: the records are read whole
            return as.reduce(function (o, a) { return o.concat((a && a.nodes) || []) }, []).map(function (x) {
              return { kind: "in", dir: fdir, id: String(x.id), body: (typeof x.body === "string" ? parse(x.body) : x.body) || {}, at: x.at, rev: x.rev, by: x.by } });
          });
        }, function () { return [] }) })).then(function (lists) { return lists.reduce(function (o, l) { return o.concat(l) }, []) });
        return inP.then(function (inEnds) { if (note) inEnds.forEach(function (e) { note(e.id, e.body) }); ends = ends.concat(inEnds); return hopsOf(rd, hopFirst(recipe, ends)) }).then(function (hops) {
        var row = {};
        Object.keys(recipe.shape || {}).forEach(function (field) {
          var spec = recipe.shape[field], each = spec && spec.$each;
          if (!each || !spec.pick) return;
          var items = each.$facts ? facts.filter(function (f) { return (each.kinds || []).indexOf(f.body.kind) >= 0 })
                    : each.$ends ? ends.filter(function (e) {
                        return (!each.kind || e.body.kind === each.kind) && (!each.dir || e.dir === each.dir)
                          && (each.code === undefined || (Array.isArray(each.code) ? each.code.indexOf(e.kind) >= 0 : e.kind === each.code)) })
                    : typeof each === "string" ? ownItems(each, own)
                    : null;
          if (!items) return;
          var read = { id: String(n.id || key), body: own, at: n.at, facts: facts, ends: ends }, now = Date.now() / 1000;
          items = items.filter(function (it) { return viewWhere(spec, it, read, now) });   // a View's where, as viewread reads it
          items = vrArrange(spec, items, { p: [read] });   // order_by, desc, lim
          row[field] = items.map(function (it) {
            var o = {};
            Object.keys(spec.pick).forEach(function (k) {
              var hop = spec.pick[k] && spec.pick[k].$first && spec.pick[k].$first.$ends === "@" ? spec.pick[k].$first : null;
              if (hop) { var e = hopEnd(hops[it.id], hop); if (e) o[k] = e.id; return }
              // a second hop (each(links(at, ...), ...)): the records linked to this one, read with their ends, as viewread reads them
              var two = spec.pick[k] && spec.pick[k].$each && spec.pick[k].$each.$ends === "@" ? spec.pick[k] : null;
              if (two) { try { var r2 = vrValue(two, { p: [read], "@": Object.assign({}, it, { ends: hops[it.id] || [] }) }, now); if (Array.isArray(r2)) o[k] = r2 } catch (x) {} return }
              if (typeof spec.pick[k] === "string") { var w = asIs(spec.pick[k], it); if (w !== undefined) o[k] = w; return }
              var p = spec.pick[k] && spec.pick[k].$str, sub = typeof p === "string" ? /^\/[a-z_]+\/0\/body\/body\/(.+)$/.exec(p) : null;
              var v = p === "@" && typeof each === "string" ? it : typeof p === "string" && p.indexOf("@/") === 0
                ? p.slice(2).split("/").reduce(function (x, seg) { return x && typeof x === "object" ? x[seg] : undefined }, it)
                : sub ? sub[1].split("/").reduce(function (x, seg) { return x && typeof x === "object" ? x[seg] : undefined }, own) : undefined;   // the record's own field
              if (v !== undefined && v !== null) o[k] = typeof v === "string" ? v : typeof v === "object" ? JSON.stringify(v) : String(v);
            });
            return o;
          });
        });
        return [row];
        });
      });
    }
    // each(it.<field>, ...) over the record's own field ("/p/0/body/<field>"): a list's items as they are; a dict's entries as
    // {key, label, value} (Article.infobox {label: value}), an entry that is itself a dict its fields with key and label added
    function ownItems(path, own) {
      var m = /^\/p\/0\/body\/([a-z_][a-z0-9_]{0,60}(?:\/[a-z0-9_]{1,60}){0,3})$/.exec(path); if (!m) return null;
      var v = m[1].split("/").reduce(function (x, seg) { return x && typeof x === "object" ? x[seg] : undefined }, own);
      if (Array.isArray(v)) return v.slice(0, 200);   // str(at): an item itself
      if (!isPlain(v)) return [];
      return Object.keys(v).slice(0, 200).map(function (k) { var x = v[k]; return isPlain(x) ? Object.assign({ key: k, label: k }, x) : { key: k, label: k, value: x } });
    }
    // the ends a hop goes from (an each whose picks hop: links(at, ...).id or each(links(at, ...))): only those are read again, so a
    // record with many links still reads the ones its hops start at
    function hopFirst(recipe, ends) {
      var srcs = Object.keys(recipe.shape || {}).map(function (f) { return recipe.shape[f] }).filter(function (sp) {
        return sp && sp.$each && sp.$each.$ends && sp.pick && Object.keys(sp.pick).some(function (k) { var q = sp.pick[k];
          return q && ((q.$first && q.$first.$ends === "@") || (q.$each && q.$each.$ends === "@")) }) }).map(function (sp) { return sp.$each });
      if (!srcs.length) return ends;
      var hit = function (e) { return srcs.some(function (s) { return (!s.kind || e.body.kind === s.kind) && (!s.dir || e.dir === s.dir)
        && (s.code === undefined || (Array.isArray(s.code) ? s.code.indexOf(e.kind) >= 0 : e.kind === s.code)) }) };
      return ends.filter(hit);
    }
    // one more hop (pkg/view.py links(at, ...).id): the linked records read again, with their own ends of the kinds the recipe
    // names, in one GET /v1/nodes; -> {id: [ends]}. The core checks this read as every read: an end the viewer may not see is absent.
    function hopsOf(rd, ends) {
      if (!rd.hops || !rd.hops.length || !ends.length) return Promise.resolve({});
      var ids = ends.map(function (e) { return e.id }).filter(function (id) { return ID.test(id) }).slice(0, 20);
      if (!ids.length) return Promise.resolve({});
      return v1("/nodes?ids=" + ids.map(encodeURIComponent).join(",") + "&facts_limit=1&links_limit=50&ends=1&ends_kinds="
                + rd.hops.map(encodeURIComponent).join(",")).then(function (a) {
        var by = {};
        ((a && a.nodes) || []).forEach(function (n) {
          by[String(n.id)] = (n.links || []).filter(function (l) { return l.node }).map(function (l) {
            return { kind: l.kind, dir: l.dir, id: String(l.node.id), body: parse(l.node.body) || {}, at: l.node.at, rev: l.node.rev, by: l.node.by } });
        });
        return keptIn(rd, (a && a.nodes) || [], by);
      }, function () { return {} });
    }
    // where the hop's records are filed (links(at, Filed, dir="out")): the core leaves filings out of a record's links and names them
    // in filed_in, so those collections are read once more, as the viewer: one they may not see is absent
    function keptIn(rd, nodes, by) {
      if (rd.hops.indexOf("Collection") < 0) return by;
      var ids = [].concat.apply([], nodes.map(function (n) { return (n.filed_in || []).map(function (f) { return String(f.dst) }) }))
        .filter(function (id, i, all) { return ID.test(id) && all.indexOf(id) === i }).slice(0, NODES_AT_ONCE);
      if (!ids.length) return by;
      return v1("/nodes?ids=" + ids.map(encodeURIComponent).join(",") + "&facts_limit=1&links_limit=1").then(function (a) {
        var at = {}; ((a && a.nodes) || []).forEach(function (n) { at[String(n.id)] = n });
        nodes.forEach(function (n) { (n.filed_in || []).forEach(function (f) {
          var c = at[String(f.dst)]; if (!c) return;
          by[String(n.id)].push({ kind: "in", dir: "out", id: String(c.id), body: (typeof c.body === "string" ? parse(c.body) : c.body) || {}, at: c.at, by: c.by, rev: c.rev });
        }) });
        return by;
      }, function () { return by });
    }
    // a page's mine read (pkg/view.py mine()): the records of one Type filed in the viewer's OWN account collection, the one the
    // core's automations file in with in_={"account": <name>}: the viewer's account group (account-group:<me>, their own key), the
    // collection at <name> in that group's space, what is filed in it (walk kind=in), then those records with the ends a hop names.
    // Every read is the viewer's own; anything the core does not answer reads as no rows.
    function mine(a, note) {
      var each = a.each || {}, pick = each.pick || {}, hops = each.hops || [];
      if (!/^[a-z][a-z0-9_-]{0,63}$/.test(String(a.account)) || !TYPE.test(String(a.kind))) return Promise.resolve([]);
      return brain.whoami().then(function (who) {
        var me = who && who.caller; if (!ID.test(String(me))) return null;
        return v1("/nodes?key=" + encodeURIComponent("account-group:" + me) + "&of=" + encodeURIComponent(me) + "&facts_limit=1&links_limit=1");
      }).then(function (g) {
        var gid = g && g.nodes && g.nodes[0] && g.nodes[0].id; if (!ID.test(String(gid))) return null;
        return v1("/nodes?key=" + encodeURIComponent(a.account) + "&of=" + encodeURIComponent(gid) + "&facts_limit=1&links_limit=1");
      }).then(function (c) {
        var cid = c && c.nodes && c.nodes[0] && c.nodes[0].id; if (!ID.test(String(cid))) return [];
        return brain.members(cid);
      }).then(function (ids) {
        ids = (ids || []).filter(function (id) { return ID.test(id) }).slice(0, 50); if (!ids.length) return [];
        return v1("/nodes?ids=" + ids.map(encodeURIComponent).join(",") + "&facts_limit=1&links_limit=50"
                  + (hops.length ? "&ends=1&ends_kinds=" + hops.map(encodeURIComponent).join(",") : "")).then(function (n) {
          return ((n && n.nodes) || []).map(function (x) {
            var b = parse(x.body) || {}; if (b.kind !== a.kind) return null;
            return rowOf(x, b, pick, note);
          }).filter(Boolean);
        });
      }, function () { return [] });
    }
    // one record as a picked row: key its id, each pick its field, or the id of the end a hop names
    function rowOf(x, b, pick, note) {
      if (note) note(x.id, b, x.rev);
      var it = { id: String(x.id), body: b, at: x.at, rev: x.rev }, ends = (x.links || []).filter(function (l) { return l.node }).map(function (l) {
        return { kind: l.kind, dir: l.dir, id: String(l.node.id), body: parse(l.node.body) || {}, at: l.node.at, rev: l.node.rev } }), o = { key: it.id };
      Object.keys(pick).forEach(function (k) {
        var sp = pick[k];
        if (sp && sp.$first && sp.$first.$ends === "@") { var e = hopEnd(ends, sp.$first); if (e) o[k] = e.id; return }
        if (typeof sp === "string") { var w = asIs(sp, it); if (w !== undefined) o[k] = w; return }
        var p = sp && sp.$str, v = typeof p === "string" && p.indexOf("@/") === 0
          ? p.slice(2).split("/").reduce(function (y, seg) { return y && typeof y === "object" ? y[seg] : undefined }, it) : undefined;
        if (v !== undefined && v !== null) o[k] = typeof v === "string" ? v : typeof v === "object" ? JSON.stringify(v) : String(v);
      });
      return o;
    }
    // a page's own read (pkg/view.py own()): the signed-in viewer's own record (whoami's node) as the read's anchor, with the ends a
    // hop names (the viewer, then an account linked to them): one row, its key that record's id, and the fields it picks. The read
    // is the viewer's own, through the core, so it holds nothing they could not open; anything not answered reads as no row.
    function ownRead(a, note) {
      var each = a.each || {}, pick = each.pick || {}, hops = (each.hops || []).filter(function (h) { return TYPE.test(String(h)) }).slice(0, 8);
      return brain.whoami().then(function (who) {
        var me = who && who.node && who.node.id; if (!ID.test(String(me))) return [];
        return v1("/nodes?ids=" + encodeURIComponent(String(me)) + "&facts_limit=1&links_limit=50"
                  + (hops.length ? "&ends=1&ends_kinds=" + hops.map(encodeURIComponent).join(",") : "")).then(function (n) {
          return ((n && n.nodes) || []).filter(function (x) { return String(x.id) === String(me) }).slice(0, 1).map(function (x) {
            return rowOf(x, parse(x.body) || {}, pick, note) });
        });
      }).then(null, function () { return [] });
    }
    // a pick with no str() (at.body.leadership): the value as it is, when it is text, a number or a list of those; else nothing
    function asIs(p, it) {
      if (p.indexOf("@/") !== 0) return undefined;
      var one = function (x) { return typeof x === "string" || typeof x === "number" };
      var v = p.slice(2).split("/").reduce(function (x, seg) { return x && typeof x === "object" ? x[seg] : undefined }, it);
      return one(v) || (Array.isArray(v) && v.length && v.every(one)) ? v : undefined;
    }
    function hopEnd(list, hop) {
      return (list || []).filter(function (e) {
        return e.body.kind === hop.kind && (!hop.dir || e.dir === hop.dir) && (hop.code === undefined || e.kind === hop.code) })[0] || null;
    }
    var DRAWN = typeof WeakMap === "function" ? new WeakMap() : null;
    function same(a, b) { var z = function (v) { return v === undefined || v === null || v === "" ? "" : typeof v === "string" ? v : JSON.stringify(v) }; return z(a) === z(b) }
    // what a write does to a record's fields: {field: value}, or for a patch inside a text {field: {old}}
    function fieldsOf(op) {
      var out = {};
      if (isPlain(op.body)) Object.keys(op.body).forEach(function (f) { out[f] = { to: op.body[f] } });
      (op.unset || []).forEach(function (f) { out[f] = { to: undefined } });
      (op.patch || []).forEach(function (p) {
        var f = p.path && p.path[0]; if (f === undefined) return;
        out[f] = p.path.length > 1 ? { deep: true } : typeof p.old === "string" ? { old: p.old, to: p["new"] } : { to: p.unset ? undefined : p.set };
      });
      Object.keys(op.set || {}).forEach(function (f) { out[f] = { to: op.set[f] } });
      return out;
    }
    // a field that only notes the last change (last_change, a practice's v7): the newest note is the right one
    function noted(f, v) { return f === "last_change" || (f === "version" && /^v\d+$/.test(String(v))) }
    function drawingOf(comp) {
      var d = Object.create(brain), seen = {};   // id -> {bodies: what was drawn of it, revs, facts: {kind: the newest one's id}}
      function of(id) { return seen[String(id).toLowerCase()] }
      function note(id, body, rev, facts, kinds) {
        if (!id || !isPlain(body)) return;
        var k = String(id).toLowerCase(), s = seen[k] || (seen[k] = { bodies: [], revs: [], facts: {}, all: false });
        s.bodies.push(Object.assign({}, body)); s.revs.push(rev);
        if (!facts) return;
        if (kinds) kinds.forEach(function (x) { if (!(x in s.facts)) s.facts[x] = null }); else s.all = true;
        facts.forEach(function (f) { var x = f.body && f.body.kind; if (x && !s.facts[x]) s.facts[x] = String(f.id) });   // newest first
      }
      ((DRAWN && comp && DRAWN.get(comp)) || []).forEach(function (r) { note(r.id, r.body, r.rev) });
      // the record as it now is: the one read at the revision this write names (the core refuses any other), else read live
      function now(op, again) {
        var s = of(op.id), kept0 = again ? null : memo["id:" + op.id];
        if (!again && s.bodies.length && s.revs.every(function (r) { return r === op.rev })) return Promise.resolve({ rev: op.rev, body: s.bodies[0] });
        return Promise.resolve(kept0).then(function (r) {
          if (r && r.rev === op.rev) return r;
          delete memo["id:" + op.id]; live(); return readById(String(op.id));
        }).then(function (r) { return r ? { rev: r.rev, body: parse(r.body) || {} } : null });
      }
      function clash(id, field, at, mine, can) { return { id: String(id), field: field, now: at, mine: mine, can: can, key: id + " " + field, sig: JSON.stringify(at === undefined ? null : at) } }
      // a fact whose newest one is what the page says (a recap typed over, a thumb): the newest there is now
      function factNow(op) {
        var s = of(op.node), k = op.body.kind, draft = typeof op.body.prev === "string";
        if (!/^[a-z_]{1,64}$/.test(String(k)) || !(draft || "good" in op.body)) return null;
        var known = s && (s.all || k in s.facts); if (!known && !draft) return null;
        live();
        return v1("/node/" + encodeURIComponent(String(op.node)) + "?facts_limit=1&links_limit=1&fact_kinds=" + k).then(function (n) {
          var f = n && n.facts && n.facts[0]; if (!f) return null;
          var b = parse(f.body) || {}, was = known ? s.facts[k] : undefined, at = draft ? b.text : b.good;
          if (known && was ? was === String(f.id) : draft ? same(String(at === undefined ? "" : at).slice(0, 4000), op.body.prev) : false) return null;
          return same(at, draft ? op.body.text : op.body.good) ? null : clash(op.node, k, at, draft ? op.body.text : op.body.good, true);
        });
      }
      function check(ops, agreed, again) {   // -> {ops, clashes}
        var out = ops.slice(), hits = [], had = {};
        return Promise.all(ops.map(function (op, i) {
          if (op.op === "edit" && of(op.id)) return now(op, again).then(function (r) {
            if (!r) return;   // gone, or not theirs to see: the core says so
            out[i] = Object.assign({}, op, { rev: r.rev });
            var fs = fieldsOf(op);
            Object.keys(fs).forEach(function (f) {
              var at = r.body[f], w = fs[f];
              if (w.deep || noted(f, w.to)) return;
              if ("old" in w) { if (String(at === undefined ? "" : at).indexOf(w.old) < 0 && !same(at, w.to)) hits.push(clash(op.id, f, at, w.to, false)); return }
              if (same(at, w.to) || !of(op.id).bodies.some(function (b) { return !same(b[f], at) })) return;
              had[String(op.id) + " " + f] = at; hits.push(clash(op.id, f, at, w.to, true));
            });
          });
          if (op.op === "fact" && isPlain(op.body) && op.node && !ops.some(function (o) { return o.op === "edit" && o.id === op.node })) {
            var p = factNow(op); return p && p.then(function (c) { if (c) { hits.push(c); had[c.key] = c.now } });
          }
        })).then(function () {
          out = out.map(function (op) {   // what History says was there before is what was, not what the page still showed
            var k = op.op === "fact" && isPlain(op.body) && typeof op.body.prev === "string" ? op.node + " " + (op.body.field || op.body.kind) : null;
            return k && k in had ? Object.assign({}, op, { body: Object.assign({}, op.body, { prev: String(had[k] === undefined || had[k] === null ? "" : had[k]).slice(0, 4000) }) }) : op;
          });
          return { ops: out, clashes: hits.filter(function (c) { return !(c.can && agreed[c.key] === c.sig) }) };
        });
      }
      function ask(list) {   // they choose; a page with no way to ask keeps the newer value
        var p = typeof d.newer === "function" ? d.newer(list) : Promise.reject(new Error("newer"));
        return Promise.resolve(p);
      }
      function wrote(ops, j) {   // what this drawing shows is now what it wrote
        ops.forEach(function (op, i) {
          var s = of(op.op === "fact" ? op.node : op.id), r = j && j.results && j.results[i]; if (!s) return;
          if (op.op === "edit") {
            var fs = fieldsOf(op); s.revs = s.revs.map(function () { return null });
            Object.keys(fs).forEach(function (f) { s.bodies.forEach(function (b) { if ("old" in fs[f]) b[f] = typeof b[f] === "string" ? b[f].replace(fs[f].old, function () { return fs[f].to }) : b[f]; else if (!fs[f].deep) b[f] = fs[f].to }) });
          } else if (op.op === "fact" && isPlain(op.body) && r && r.id != null && op.body.kind) s.facts[op.body.kind] = String(r.id);
        });
      }
      function send(ops, agreed, again, tries) {
        return check(ops, agreed, again).then(function (x) {
          if (x.clashes.length) return ask(x.clashes).then(function () {
            x.clashes.forEach(function (c) { agreed[c.key] = c.sig });   // over that value only: one newer still is asked about again
            return send(ops, agreed, true, 0);
          });
          return brain.write(x.ops).then(function (j) { wrote(x.ops, j); return j }, function (e) {   // changed since that read: looked at once more
            if (e && e.stale && tries < 3 && ops.some(function (o) { return o.op === "edit" && of(o.id) })) return send(ops, agreed, true, tries + 1);
            throw e;
          });
        });
      }
      d.ask = function (call, args) { return brain.ask(call, args, note) };
      d.write = function (ops, opt) { return opt && opt.quiet ? brain.write(ops, opt) : send(ops, {}, false, 0) };   // quiet: one of many (intake.js), the page does not read itself again for each
      d.move = function (id, name, flow, why) {
        var s = of(id), agreed;
        var guard = !s || !flow ? null : function (from, to, can) {
          if (from === agreed || same(from, to) || !s.bodies.some(function (b) { return !same(b[flow.field], from) })) return null;
          return ask([clash(id, flow.field, from, to, can)]).then(function () { agreed = from });
        };
        return brain.move(id, name, flow, why, guard).then(function (j) {
          if (s) { s.revs = s.revs.map(function () { return null }); s.bodies.forEach(function (b) { b[flow.field] = flow.moves[name].to }) }
          return j;
        });
      };
      return d;
    }
    var brain = {
      // the viewer's own writes, one transaction (POST /v1/batch); the core checks every op. quiet: a write no page draws from (the
      // panel's own presence, presence.js), so nothing kept is forgotten for it and the page is not read again
      write: function (ops, opt) {
        var h = { Accept: "application/json", "Content-Type": "application/json" }, t = token();
        if (t) h.Authorization = "Bearer " + t;
        return send("/v1/batch", { method: "POST", headers: h, credentials: "same-origin", cache: "no-store", body: JSON.stringify({ ops: ops }) })
          .then(function (r) {
            if (r.status === 401) { onSignedOut(); throw new Error("401") }
            return r.json().then(function (j) { if (!r.ok) { var bad = new Error(j && j.error ? String(j.error) : String(r.status)); bad.stale = r.status === 409 && (!!(j && j.reason === "stale_revision") || /stale edit|node_rev/.test(bad.message)); bad.refused = r.status === 403 && !!(j && j.reason === "not_allowed"); throw bad }
              var ids = {}; (ops || []).forEach(function (o) { if (o && typeof o === "object") ["id", "src", "dst"].forEach(function (f) { if (typeof o[f] === "string") ids[o[f].toLowerCase()] = 1 }) });
              if (opt && opt.quiet) return j;
              forgetNodes(ids);   // a link or unlink: what that record is filed in, or holds, is read again
              if (kept) kept.wrote(); live(); return j });
          });
      },
      // one declared tool run as the signed-in viewer, through the core's own door (POST /v1/tool {name, args}, a session door: the
      // cookie, never a bearer). Its answer is tools/call's; a tool that refused (isError) throws, its words kept, as a write's do
      tool: function (name, args, attest) {
        return send("/v1/tool", { method: "POST", headers: { Accept: "application/json", "Content-Type": "application/json" }, credentials: "same-origin", cache: "no-store",
          body: JSON.stringify(Object.assign({ name: String(name), args: args || {} }, attest === true ? { attest: true } : {})) }, true).then(function (r) {
          if (r.status === 401) { onSignedOut(); throw new Error("401") }
          return r.json().then(null, function () { return null }).then(function (j) {
            var said = j && Array.isArray(j.content) ? j.content.map(function (c) { return c && c.text || "" }).join(" ") : "";
            if (!r.ok || (j && j.isError)) { var bad = new Error(j && j.error ? String(j.error) : said || String(r.status)); bad.status = r.status;
              bad.refused = r.status === 403 || !!(j && j.isError); bad.stale = r.status === 409; throw bad }
            if (kept) kept.wrote(); live(); return j;
          });
        });
      },
      // a core setting, the operator's own (GET /v1/setting?key=, operator only: {key, value, default}); never kept, never guessed:
      // any answer but 200 is null, so a page that needs the true value draws no press
      // a group's package switches (its workspace_packages facts, newest first, as the core lists them): sidebar.js packagesOn
      workspaceFacts: function (id) {
        if (!id) return Promise.resolve([]);
        return v1("/node/" + encodeURIComponent(String(id)) + "?facts_limit=200&links_limit=1&fact_kinds=workspace_packages").then(function (n) { var r = record(n); return r ? r.facts : [] }, function () { return [] });
      },
      setting: function (key) {
        return fetchFn("/v1/setting?key=" + encodeURIComponent(String(key)), { headers: { Accept: "application/json" }, credentials: "same-origin", cache: "no-store" })
          .then(function (r) { return r.status === 200 ? r.json() : null }).then(function (j) { return j && j.key === String(key) && "value" in j ? j : null }, function () { return null });
      },
      // the same read, telling a refusal apart: {forbidden: true} on a 403 (the operator group passes only while stepped up, 600 s), null otherwise
      settingState: function (key) {
        return fetchFn("/v1/setting?key=" + encodeURIComponent(String(key)), { headers: { Accept: "application/json" }, credentials: "same-origin", cache: "no-store" })
          .then(function (r) { return r.status === 200 ? r.json() : r.status === 403 ? { forbidden: true } : null })
          .then(function (j) { return j && j.forbidden === true ? { forbidden: true } : j && j.key === String(key) && "value" in j ? j : null }, function () { return null });
      },
      // set one, from the viewer's own signed-in session (POST /v1/setting; the core refuses an agent's token and a non-operator)
      setSetting: function (key, value) {
        return send("/v1/setting", { method: "POST", headers: { Accept: "application/json", "Content-Type": "application/json" }, credentials: "same-origin", cache: "no-store",
          body: JSON.stringify({ key: String(key), value: value }) }).then(function (r) {
          if (r.status === 401) { onSignedOut(); throw new Error("401") }
          return r.json().then(null, function () { return null }).then(function (j) { if (!r.ok) { var bad = new Error(j && j.error ? String(j.error) : String(r.status)); bad.status = r.status; throw bad } return j });
        });
      },
      // The activity reader always rechecks visibility, even for a previously seen record.
      activityRead: function (path, signal) {
        return ask("/" + path, signal).then(function (r) { if (!r) throw new Error("404"); return r.json() });
      },
      v1: function (path) { return v1(path) },   // a read of the core's api, as the host's own (withStale)
      // statements.js's find: one page of a Type's records, whole bodies, as the viewer looking. A record the core did not give
      // whole says left_out, so nothing is counted from part of an answer; substrate is never among them (drawable.js).
      find: function (a) {
        const readPath = path => v1(path, a.fresh === true);
        if (!TYPE.test(String(a && a.kind))) return Promise.reject(new Error("kind"));
        // more than the core's most asks the most, never fewer; none asked, one page of a list
        var lim = a.lim > 0 ? Math.min(Math.floor(a.lim), FIND_MOST) : LIST_MAX;
        // The server defaults to descending order. Select the right page before limiting.
        var ord = a.order === "at" || a.order === "seq" || /^record\.[a-z_]{1,40}$/.test(String(a.order))
          ? "&order=" + encodeURIComponent(a.order) + (a.desc === false ? "&desc=0" : a.desc ? "&desc=1" : "") : "";
        return Promise.all([readPath("/find?kind=" + encodeURIComponent(a.kind) + "&lim=" + lim + ord + (a.where ? "&where=" + encodeURIComponent(JSON.stringify(a.where)) : "")
                  + (a.cursor ? "&cursor=" + encodeURIComponent(a.cursor) : "")), brain.operator()]).then(function (y) {
          var f = y[0], ids = f && Array.isArray(f.results) ? f.results.map(function (r) { return String(r.id) }) : null;
          if (!ids) return null;
          var out = { results: [], cursor: f.cursor || null };
          if (!ids.length) return out;
          // A grouped list also needs the visible parent ids. Read these with
          // the projection and exclusion facts, under the same caller.
          var group = linkCode(a.groupLink);
          var q = "&include=body,facts" + (group ? ",links&link_kind=" + group + "&links_limit=200" : "&links_limit=1")
            + "&fact_kinds=substrate&facts_limit=5";
          if (a.projectFields) q += "&fields=" + encodeURIComponent(a.projectFields);
          var parts = []; for (var i = 0; i < ids.length; i += NODES_AT_ONCE) parts.push(ids.slice(i, i + NODES_AT_ONCE));
          return Promise.all(parts.map(function (part) { return readPath("/nodes?ids=" + part.map(encodeURIComponent).join(",") + q) })).then(function (ns) {
            var by = {}, again = [];
            ns.forEach(function (n) { again = again.concat(((n && n.unread) || []).map(String)); ((n && n.nodes) || []).forEach(function (x) { by[String(x.id)] = x }) });
            return Promise.all(again.map(function (id) { return readPath("/node/" + encodeURIComponent(id) + "?" + q.slice(1)).then(function (x) { if (x) by[id] = x }) })).then(function () {
              ids.forEach(function (id) {
                var x = by[id], b = x && parse(x.body); if (!b) { out.left_out = true; return }
                var rec = record(x);
                if (rec.facts.some(function (t) { return t.body.kind === "substrate" && String(t.by) === String(y[1]) }) || x.ended) return;
                if (group && x.links_next) out.left_out = true;
                out.results.push(Object.assign({ id: id, body: b }, x.at ? { at: x.at } : {},
                  group ? { parents: rec.links.filter(l => l.dir === "out" && l.readable !== false && Number(l.kind) === group).map(l => l.id) } : {},
                  a.withAuthor ? { by: x.by } : {}));
              });
              return out;
            });
          });
        });
      },
      // the records some records are About, or that are About them, of the kinds named: {<id>: {id, body, rev, ends: [{id, dir, body, rev}]}}
      about: function (ids, kinds) {
        ids = (ids || []).map(String).filter(function (id, i, all) { return ID.test(id) && all.indexOf(id) === i });
        var q = "&facts_limit=1&links_limit=500&ends=1&ends_kinds=" + (kinds || []).map(encodeURIComponent).join(","), out = {}, parts = [];
        for (var i = 0; i < ids.length; i += 20) parts.push(ids.slice(i, i + 20));
        var take = function (n) {
          if (!n || n.ended) return;
          out[String(n.id)] = { id: String(n.id), rev: n.rev, at: n.at, body: parse(n.body) || {}, ends: (n.links || []).filter(function (l) { return l.node && l.kind === 103 }).map(function (l) {
            return { id: String(l.node.id), dir: l.dir, rev: l.node.rev, at: l.node.at, by: l.node.by, body: parse(l.node.body) || {} } }).filter(function (e) { return kinds.indexOf(e.body.kind) >= 0 }) };
        };
        return Promise.all(parts.map(function (part) {
          return v1("/nodes?ids=" + part.map(encodeURIComponent).join(",") + q).then(function (a) {
            ((a && a.nodes) || []).forEach(take);
            return Promise.all(((a && a.unread) || []).map(function (id) { return v1("/node/" + encodeURIComponent(id) + "?" + q.slice(1)).then(take) }));
          });
        })).then(function () { return out });
      },
      // facts of the kinds named on some records, newest first: [{id (the record's), at, by, body}]
      // lim: the newest facts of each record (at most 50); a hook's newest event alone needs 1, its payloads being whole events
      // the records linked to one record by one link kind and way, read whole: {rows: [{id, body}]}, or {too_many: true} when the
      // core's walk has more than one page of them (its own cursor says so). Only what the caller may see: the walk and /nodes
      // answer nothing else, and an ended record is left out. Kept per page (once).
      linked: function (to, code, dir) {
        return once("linked:" + to + ":" + code + ":" + dir, function () {
          return v1("/walk?node=" + encodeURIComponent(String(to)) + "&kind=" + encodeURIComponent(String(code)) + "&dir=" + (dir === "out" ? "out" : "in") + "&depth=1&lim=" + LINKED_MOST).then(function (w) {
            if (!w || !Array.isArray(w.results)) return null;
            if (w.cursor) return { too_many: true };
            var seen = {}, ids = w.results.filter(function (r) { return r && r.body !== null && !r.ended && ID.test(String(r.id)) && !seen[r.id] && (seen[r.id] = true) }).map(function (r) { return String(r.id) });
            var parts = []; for (var i = 0; i < ids.length; i += NODES_AT_ONCE) parts.push(v1("/nodes?ids=" + ids.slice(i, i + NODES_AT_ONCE).map(encodeURIComponent).join(",") + "&facts_limit=1&links_limit=1"));
            return Promise.all(parts).then(function (as) {
              var rows = [];
              as.forEach(function (a) { ((a && a.nodes) || []).forEach(function (x) { var b = typeof x.body === "string" ? parse(x.body) : x.body; if (b && typeof b === "object" && !Array.isArray(b) && !x.ended) rows.push({ id: String(x.id), body: b }) }) });
              return { rows: rows };
            });
          });
        });
      },
      // the facts of these kinds on these records, newest first ({id, at, by, source, body}): a list's facts, and the signed-in
      // user's own test mark (sidebar.js testUser)
      factsOf: function (ids, kinds, lim, fresh) {
        if (!ids.length) return Promise.resolve([]);
        var n = Math.max(1, Math.min(50, Number(lim) || 50));
        return v1("/nodes?ids=" + ids.slice(0, NODES_AT_ONCE).map(encodeURIComponent).join(",") + "&include=facts&fact_kinds=" + kinds.map(encodeURIComponent).join(",") + "&facts_limit=" + n + "&links_limit=1", fresh === true).then(function (a) {
          var out = []; ((a && a.nodes) || []).map(record).forEach(function (r) { r.facts.forEach(function (f) {
            out.push({ id: r.id, factId: f.id, at: f.at, by: f.by, source: f.source, body: f.body });
          }) });
          return out.sort(function (p, q) { return String(p.at) < String(q.at) ? 1 : -1 });
        });
      },
      // a list's own facts (factsSpec) for these rows: {rowId: [its facts, newest first]}; a part that could not be read: null for each of its rows
      factRows: function (spec, recs) {
        var self = this, out = {}, ids = recs.map(function (r) { return String(r.id) }).filter(function (id, i, a) { return ID.test(id) && a.indexOf(id) === i }), reads = [];
        for (var i = 0; i < ids.length; i += NODES_AT_ONCE) (function (part) {
          reads.push(self.factsOf(part, spec.kinds, 50).then(function (fs) {
            part.forEach(function (id) { out[id] = [] });
            fs.forEach(function (f) { if (out[String(f.id)]) out[String(f.id)].push({ body: typeof f.body === "string" ? parse(f.body) : f.body }) });
          }, function () { part.forEach(function (id) { out[id] = null }) }));
        })(ids.slice(i, i + NODES_AT_ONCE));
        return Promise.all(reads).then(function () { return out });
      },
      operator: function () {
        return once("operator", function () {
          return (taken("/health") || fetchFn("/v1/health", { cache: "no-store" })).then(function (r) { return r.json() }).then(function (j) { return j.operator });
        });
      },
      freshWhoami: function () { return v1(WHO, true) },
      whoami: function () { return once("whoami", function () { return v1(WHO).then(function (w) { loadedFor = loadedFor || idOf(w); return w }) }) },
      // the account door's own requests (sidebar.js accountAsk): a read as it is, a change as every other
      account: function (path, init) { return init && init.method && init.method !== "GET" ? send(path, init) : fetchFn(path, init) },
      // one step of the core's test door (sidebar.js testPress), a change as every other: only as who the page was loaded for, or, once
      // a step before it went back to the owner, only as that owner (as), named by the caller
      testStep: function (path, init, as) { return send(path, init, false, as) },
      // the signed-in owner's own live test users (core GET /v1/test-accounts, oldest first), read live: [{id, n, at}]; refused (inside
      // a test user, or no sign-in of the owner's own): none. Asked as who the page was loaded for, before the read and after it: never
      // someone else's list under this one's name
      testAccounts: function () {
        return sameStill().then(function () { return ask("/test-accounts") }).then(function (r) { return r ? r.json() : null }).then(function (j) { return sameStill().then(function () { return j }) }).then(function (j) {
          return (j && Array.isArray(j.accounts) ? j.accounts : []).map(function (a) { var id = isPlain(a) ? String(a.person || "").toLowerCase() : "";
            return ID.test(id) ? { id: id, n: typeof a.n === "string" ? a.n.slice(0, 40) : "", at: typeof a.at === "string" ? a.at : "" } : null }).filter(Boolean).slice(0, 50);
        }, function () { return [] });
      },
      // who a person is, as far as trust goes (core GET /v1/who: {is_operator, in_operator_group, email_verified_matches}); never
      // kept, never guessed: any answer but 200 is null
      who: function (id) {
        return fetchFn("/v1/who?person=" + encodeURIComponent(String(id)), { headers: { Accept: "application/json" }, credentials: "same-origin", cache: "no-store" })
          .then(function (r) { return r.status === 200 ? r.json() : null }).then(function (j) { return j && typeof j === "object" ? j : null }, function () { return null });
      },
      // the signed-in viewer's own statement that a sign-in verified this address for them, bound to one record and a ctx, for 24 h
      // (core GET /v1/who-attest: {statement, exp}); a refusal throws with the core's words. Never kept
      whoAttest: function (email, record, ctx) {
        return fetchFn("/v1/who-attest?email=" + encodeURIComponent(String(email)) + "&record=" + encodeURIComponent(String(record)) + "&ctx=" + encodeURIComponent(String(ctx)),
          { headers: { Accept: "application/json" }, credentials: "same-origin", cache: "no-store" }).then(function (r) {
          if (r.status === 401) { onSignedOut(); throw new Error("401") }
          return r.json().then(null, function () { return null }).then(function (j) { if (!r.ok) { var bad = new Error(j && j.error ? String(j.error) : String(r.status)); bad.status = r.status; throw bad } return j });
        });
      },
      // whether a statement is genuine, unexpired, bound to this record, and the viewer looking may change it (core POST
      // /v1/who-verify: {genuine, person, email, ctx}); anything else, or no answer, is {genuine: false}
      whoVerify: function (statement, record) {
        return send("/v1/who-verify", { method: "POST", headers: { Accept: "application/json", "Content-Type": "application/json" }, credentials: "same-origin", cache: "no-store",
          body: JSON.stringify({ statement: String(statement), record: String(record) }) })
          .then(function (r) { return r.status === 200 ? r.json() : null }).then(function (j) { return j && j.genuine === true ? j : { genuine: false } }, function () { return { genuine: false } });
      },
      // a list's own search: every record of the kind that holds the words, not only the rows read so far: in a field the list
      // shows, as whole words anywhere in it, and, of calls, in the name of someone who was there
      listSearch: function (kind, q, fields) {
        q = String(q || "").trim().slice(0, 120); if (!q) return Promise.resolve([]);
        var cap = function (x) { return x.charAt(0).toUpperCase() + x.slice(1) }, forms = [q, q.toLowerCase(), cap(q), q.toUpperCase(), q.toLowerCase().split(/\s+/).map(cap).join(" ")].filter(function (v, i, a) { return a.indexOf(v) === i });
        var holding = function (fs) { return encodeURIComponent(JSON.stringify({ any: fs.map(function (f) { return { any: forms.map(function (v) { return { path: "record." + f, op: "contains", value: v } }) } }) })) };
        var failed = 0, asks0 = 0, find = function (rest) { asks0++; return v1("/find?lim=" + LIST_MAX + rest).then(function (f) { return ((f && f.results) || []).map(function (r) { return String(r.id) }) }, function () { failed++; return [] }) };
        var of = "&kind=" + encodeURIComponent(kind), names = fields.concat(["title", "name", "company", "domain", "email"]).filter(function (f, i, a) { return SORT.test(f) && f.charAt(0) !== "-" && a.indexOf(f) === i }).slice(0, 12);
        var there = kind !== "Meeting" ? Promise.resolve([]) : find("&kind=Person&where=" + holding(["name"])).then(function (ids) {
          if (!ids.length) return [];
          return v1("/nodes?ids=" + ids.slice(0, 20).map(encodeURIComponent).join(",") + "&facts_limit=1&links_limit=50&ends=1&ends_kinds=Meeting").then(function (a) {
            return [].concat.apply([], ((a && a.nodes) || []).map(function (n) { return (n.links || []).map(function (l) { return l && l.node && String(l.node.id) }).filter(Boolean) }));
          }, function () { return [] });
        });
        return Promise.all([find(of + "&where=" + holding(names)), find(of + "&q=" + encodeURIComponent(q)), there]).then(function (x) {
          if (failed === asks0) throw new Error("search failed");
          var ids = [].concat.apply([], x).filter(function (id, i, a) { return ID.test(id) && a.indexOf(id) === i }).slice(0, NODES_AT_ONCE);
          if (!ids.length) return [];
          return v1("/nodes?ids=" + ids.map(encodeURIComponent).join(",") + "&fact_kinds=substrate&facts_limit=5&links_limit=1").then(function (a) {
            return ((a && a.nodes) || []).map(record).filter(function (rec) { return rec && !rec.ended && (parse(rec.body) || {}).kind === kind });
          });
        });
      },
      // the sidebar's Search: the core's own text search over what the viewer may see, its answer as the core gives it. That search
      // matches whole words, so each listed kind is also asked for a name, title or company that holds the words anywhere; its comparison
      // keeps case, so three spellings
      // each: optional, called with the rows found so far as each find answers (names from the find's own first characters), so the
      // first rows show before the slowest kind answers
      search: function (q, kinds0, each) {
        q = String(q || "").slice(0, 120);
        var early = [], early0 = {}, snip = function (r, k) {
          var b = typeof r.body === "string" ? r.body : "", m = /"(?:name|title)"\s*:\s*"((?:[^"\\]|\\.){1,200})"/.exec(b), n = null;
          if (m) try { n = JSON.parse('"' + m[1] + '"') } catch (e) { n = null }
          if (!n || !ID.test(String(r.id))) return null;
          var stamp = /"started_at"\s*:\s*"([0-9T.:+Z-]{10,40})"/.exec(b);
          return { id: String(r.id), kind: k, body: stamp ? { name: n, started_at: stamp[1] } : { name: n } };
        };
        var forms = [q, q.toLowerCase(), q.charAt(0).toUpperCase() + q.slice(1)].filter(function (v, i, a) { return a.indexOf(v) === i });
        var conds = []; ["name", "title", "company"].forEach(function (f) { forms.forEach(function (v) { conds.push({ path: "record." + f, op: "contains", value: v }) }) });
        var where = encodeURIComponent(JSON.stringify({ any: conds }));
        var inner = (kinds0 || []).map(function (k) {
          return v1("/find?kind=" + encodeURIComponent(k) + "&lim=8&where=" + where).then(function (f) {
            var rs0 = (f && f.results) || [];
            if (typeof each === "function") { rs0.forEach(function (r) { var x0 = snip(r, k); if (x0 && !early0[x0.id]) { early0[x0.id] = true; early.push(x0) } }); if (early.length) try { each(early.slice()) } catch (e) {} }
            return rs0.map(function (r) { return { id: r.id, kind: k } }) }, function () { return [] });
        });
        var text = v1("/find?q=" + encodeURIComponent(q) + "&limit=40").then(function (j) { return (j && j.results) || [] }, function () { return [] });
        return Promise.all(inner.concat([text])).then(function (all) {
        // only the listed kinds, each once: the text search's own answer is mostly the brain's machinery (kits, types)
        var want = {}, seen0 = {}; (kinds0 || []).forEach(function (k) { want[k] = true });
        var hits = [].concat.apply([], all).filter(function (x) {
          var id = String(x.id); if (!ID.test(id) || seen0[id] || (kinds0 && kinds0.length && !want[x.kind])) return false; return (seen0[id] = true) }), kinds = {};
        hits.forEach(function (x) { kinds[String(x.id)] = x.kind });
        // a note holds the words, not the record it is about: a note among the text search's hits answers the listed record it is
        // About, that record's name and the note's words after it; read as the viewer, so no one else's note is there
        var aboutThem = function () {
          var notes = all[all.length - 1].filter(function (x) { return /note$/i.test(String(x.kind)) && !want[x.kind] && ID.test(String(x.id)) }).slice(0, 10);
          if (!notes.length || !(kinds0 || []).length) return [];
          return v1("/nodes?ids=" + notes.map(function (x) { return encodeURIComponent(String(x.id)) }).join(",") + "&facts_limit=1&links_limit=10&ends=1&ends_kinds="
                    + kinds0.map(encodeURIComponent).join(",")).then(function (a) {
            return [].concat.apply([], ((a && a.nodes) || []).map(function (n) {
              var b = (typeof n.body === "string" ? parse(n.body) : n.body) || {}, l = (n.links || []).filter(function (l) { return l.dir === "out" && l.node && ID.test(String(l.node.id)) })[0];
              var on = l && (parse(l.node.body) || {}), name = on && String(on.name || on.title || "").trim();
              return name && typeof b.text === "string" && !n.ended ? [{ id: String(l.node.id), kind: on.kind, body: { name: name + ": " + b.text.slice(0, 160) } }] : [];
            }));
          }, function () { return [] });
        };
        var there = {}, once1 = function (x) { return !there[x.id] && (there[x.id] = true) };
        return Promise.all([hits.length ? named() : [], aboutThem()]).then(function (y) { return y[0].concat(y[1]).filter(once1) });
        function named() {
        // find gives each body's first characters only: the records are read whole, as every read, for their names
        return v1("/nodes?ids=" + hits.slice(0, 40).map(function (x) { return encodeURIComponent(String(x.id)) }).join(",") + "&facts_limit=1&links_limit=1").then(function (a) {
          var byId = {}; ((a && a.nodes) || []).forEach(function (x) { byId[String(x.id)] = (typeof x.body === "string" ? parse(x.body) : x.body) || {} });
          return hits.map(function (x) { var b = byId[String(x.id)] || {}; return { id: String(x.id), kind: b.kind || kinds[String(x.id)], body: b } });
        });
        }
      }) },
      // a record's face as its own Type's list view declares it (facts.face, else avatar {field, shape}): {url (https or kept bytes, else null), square};
      // null when its Type draws none. A list card's cell naming a record (People's Company) shows it, 22 px (TablePage)
      faceOf: function (id) {
        var self = this;
        return once("face:" + id, function () {
          return Promise.resolve(self.byId(String(id))).then(function (rec) {
            var b = rec && parse(rec.body); if (!b || typeof b.kind !== "string") return null;
            return typeRead(self, b.kind).then(function (t) {
              var fs = t && factsSpec(t.list_view);
              if (fs && fs.face) return faceFacts(self, [fs.face.kind].concat(fs.face.off ? [fs.face.off] : []), String(id)).then(function (got) {
                return { url: factFace(fs.face, got), square: fs.face.shape === "square" } });
              var av = t && isPlain(t.list_view) && isPlain(t.list_view.avatar) ? t.list_view.avatar : null;
              if (!av || typeof av.field !== "string") return null;
              var u = b[av.field]; u = typeof u === "string" && /^(https:\/\/\S{3,500}|\/v1\/bytes\/[0-9a-f-]{36}|[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12})$/.test(u.trim()) ? u.trim() : null;
              return { url: u, square: av.shape === "square" };
            });
          }).catch(function () { return null });
        });
      },
      // the record of a kind with this very name, its id (null: none): what is asked at one time goes as one read; of two of one
      // name, the one met most, then the fuller one
      named: function (kind, name, field) {
        field = field || "name"; var ak = kind + ":" + field;
        return once("named:" + ak + ":" + name, function () {
          return new Promise(function (done, fail) {
            var q = asks[ak] || (asks[ak] = []); q.push({ name: name, done: done, fail: fail });
            if (q.length > 1) return;
            setTimeout(function () {
              delete asks[ak];
              var names = q.map(function (x) { return x.name }).filter(function (x, i, a) { return a.indexOf(x) === i }), best = {};
              var weigh = function (ids) {   // the records read whole; the exact name decides, never the search's ranking
                ids = ids.filter(function (id, i, a) { return a.indexOf(id) === i }); if (!ids.length) return Promise.resolve();
                var sets = []; for (var i = 0; i < ids.length; i += 40) sets.push(ids.slice(i, i + 40));
                return Promise.all(sets.map(function (is) {
                  return v1("/nodes?ids=" + is.map(encodeURIComponent).join(",") + "&facts_limit=1&links_limit=1").then(function (a) {
                    ((a && a.nodes) || []).forEach(function (n) {
                      var b = (typeof n.body === "string" ? parse(n.body) : n.body) || {}, w = (Number(b.meetings) || 0) * 100000 + JSON.stringify(b).length;
                      if (b.kind === kind && (!best[b[field]] || best[b[field]].w < w)) best[b[field]] = { id: String(n.id), w: w };
                    });
                  });
                }));
              };
              var ofIds = function (f) { return ((f && f.results) || []).map(function (r) { return String(r.id) }) };
              // each name on its own, all at once: its q find (lim 100, the core's most), and the exact find, which reads every record of the kind
              // and is much slower, only when q left it unfound, so one name that falls back holds only its own cell
              var settle = function (n) { var id = best[n] ? best[n].id : null; q.forEach(function (x) { if (x.name === n && !x.settled) { x.settled = true; x.done(id) } }) };
              var fails = function (n, e) { q.forEach(function (x) { if (x.name === n && !x.settled) { x.settled = true; x.fail(e) } }) };
              names.forEach(function (n) {
                v1("/find?kind=" + encodeURIComponent(kind) + "&lim=100&q=" + encodeURIComponent(n)).then(ofIds, function () { return [] }).then(weigh).then(function () {
                  if (best[n]) return;
                  return v1("/find?kind=" + encodeURIComponent(kind) + "&lim=100&where=" + encodeURIComponent(JSON.stringify({ any: [{ path: "record." + field, op: "eq", value: n }] }))).then(function (f) { return weigh(ofIds(f)) });
                }).then(function () { settle(n) }, function (e) { fails(n, e) });
              });
            }, 30);
          });
        });
      },
      byKey: function (key) { return once("key:" + key, function () { var r = atKey(key); if (!/^type:/.test(key)) return r; contributionsOf(brain); return r.then(function (rec) { return typeWithContributions(brain, rec) }) }) },   // a Type with what other packages add at its extension points (their find started beside it, not after)
      // the call a bot was just sent to, once the brain has it: its record's id, or null after a while (arrived)
      arrived: function (vexaId) {
        var left = 25, ask = function () {
          return v1("/find?kind=Meeting&lim=1&where=" + encodeURIComponent(JSON.stringify({ all: [{ path: "record.vexa_id", op: "eq", value: vexaId }] }))).then(function (a) { return a && a.results && a.results[0] ? String(a.results[0].id) : null }, function () { return null })
            .then(function (id) { return id || --left <= 0 ? id : new Promise(function (ok) { setTimeout(ok, 1500) }).then(ask) });
        };
        return ask();
      },
      // its kind's same (the Type's list view), or null
      sameFor: function (kind) { return typeof kind !== "string" || !kind ? Promise.resolve(null) : once("same:" + kind, function () { return typeRead(brain, kind).then(function (t) { return sameOf(t && t.list_view, kind) }, function () { return null }) }) },
      // the other record of the same thing (sameOf): a drawn record's lender, a lender's drawn record; null when it has none this person may read
      twin: function (rec) { return once("twin:" + rec.id, function () {
        var b = parse(rec.body) || {};
        return brain.sameFor(b.kind).then(function (s) {
          var drawn = isDrawn(s, b), at = drawn ? drawnAt(s, b) : s ? lentAt(s, b) : NaN;
          if (!drawn && !isLender(s, b) || !isFinite(at)) return null;
          var from = new Date(at - s.within).toISOString(), to = new Date(at + s.within).toISOString(), f = drawn ? s.lends.at : s.drawn.at[0];
          var near = function (w, cursor, n) {
            return v1("/find?kind=" + encodeURIComponent(s.kind) + "&lim=50&where=" + encodeURIComponent(JSON.stringify({ all: w })) + (cursor ? "&cursor=" + encodeURIComponent(cursor) : "")).then(function (a) {
              var ids = ((a && a.results) || []).map(function (x) { return x.id });
              return a && a.cursor && n ? near(w, a.cursor, n - 1).then(function (more) { return ids.concat(more) }) : ids;
            });
          };
          var read = function (ids) { return !ids.length ? [] : v1("/nodes?ids=" + ids.slice(0, 50).map(encodeURIComponent).join(",") + "&facts_limit=1&links_limit=1").then(function (a) { return ((a && a.nodes) || []).map(record) }) };
          var win0 = [{ path: "record." + f, op: "ge", value: from }, { path: "record." + f, op: "le", value: to }];
          var said = function (dir) { return !isFinite(s.said) ? [] : (rec.links || []).filter(function (l) { return l.dir === dir && Number(l.kind) === s.said && l.readable !== false }).map(function (l) { return String(l.id) }) };
          if (drawn) {   // said to be the same, else the one that matches
            return Promise.resolve(read(said("out"))).then(function (rs) {
              var x = rs.filter(function (r) { return r && isLender(s, parse(r.body)) })[0];
              return x || near([s.lends.where].concat(win0), null, 4).then(read).then(function (rs2) { return lenderFor(s, b, rs2.filter(Boolean)) });
            }).then(null, function () { return null });
          }
          // a drawn record that says it is this one's (its said link) is its own whatever text this one holds
          return Promise.resolve(read(said("in"))).then(function (rs) {
            var x = rs.filter(function (r) { return r && isDrawn(s, parse(r.body)) }).sort(drawnFirst(s));
            return x[0] || (!lends(s, b) || at - Date.now() > s.within ? null : byText());
          }).then(null, function () { return null });
          function byText() { return near([s.drawn.where].concat(win0), null, 4).then(read).then(function (rs) {
            var its = rs.filter(function (r) { var x = r && parse(r.body); return isDrawn(s, x) && b[s.match.lends].indexOf(x[s.match.holds]) >= 0 }).sort(drawnFirst(s));
            return !its.length ? null : brain.twin(its[0]).then(function (p) { return p && p.id === rec.id ? its[0] : null });   // its own nearest lender, not another's
          }) }
        });
      }) },
      // a lender's drawn record, which its page opens; null for any other record
      drawnFor: function (rec) { var b = rec && parse(rec.body); return !b ? Promise.resolve(null) : brain.sameFor(b.kind).then(function (s) { return isLender(s, b) ? brain.twin(rec) : null }) },
      // a drawn record's lender; null for any other record
      lenderOf: function (rec) { var b = rec && parse(rec.body); return !b ? Promise.resolve(null) : brain.sameFor(b.kind).then(function (s) { return isDrawn(s, b) ? brain.twin(rec) : null }) },
      // a planned call, as its page's card says it (compose.js planBar): {rev, joins, bot, bot_id}. joins is the first of the bar's
      // joins rows (plan.joins, the package's data) whose where (predicate.v1) holds over {record, and each record a plan.follow
      // field names, read as the reader}; a key outside JOINS, no row, or a followed id that is set but not read: unknown.
      // again: nothing kept is used. sent: the id of the bot's record the page itself just sent, which is this call's whatever its link
      planOf: function (id, again, sent, plan) {
        if (again) { brain.forget(id); delete memo["twin:" + id] }
        return brain.byId(id).then(function (rec) {
          var b = rec && parse(rec.body); if (!b) return null;
          var o = { rev: rec.rev, joins: "unknown", bot: null, bot_id: null };
          return Promise.all([joinsOf(brain, b, plan, again), brain.sameFor(b.kind).then(function (s) { return !isLender(s, b) ? null : brain.twin(rec).then(function (t) { if (t || !sent) return t; brain.forget(sent); return brain.byId(sent).then(null, function () { return null }) }) })]).then(function (y) {
            o.joins = y[0];
            if (y[1]) { o.bot_id = String(y[1].id); o.bot = Object.assign({}, parse(y[1].body) || {}) }
            return o;
          });
        });
      },
      byId: function (id, fresh) {
        if (fresh === true) return v1(nodePath(String(id)), true).then(record);
        return once("id:" + id, function () { return readById(String(id)) });
      },
      // records by id, read together: {id: record or null}; the ids asked in one turn go in one GET /v1/nodes?ids= a 50 (readById)
      byIds: function (ids) {
        ids = (ids || []).map(function (x) { return String(x).toLowerCase() }).filter(function (id, i, all) { return ID.test(id) && all.indexOf(id) === i });
        return Promise.all(ids.map(function (id) { return brain.byId(id).then(null, function () { return null }) })).then(function (rs) {
          var o = {}; ids.forEach(function (id, i) { o[id] = rs[i] }); return o });
      },
      // a new visit inside the panel reads its records afresh: what an agent or a move changed since shows. Types, keys, the
      // operator and the caller stay as read for the page's life
      fresh: function () { forget(false); live() },
      // what was read of one record, forgotten: its next read asks the core again (a call page's recheck, compose.js liveBar)
      forget: function (id) { var o = {}; o[String(id).toLowerCase()] = 1; forgetNodes(o) },
      // a page opened: as fresh, but what the core last answered shows first, the live answers behind it (KEPT READS). -> the visit
      visit: function () { forget(false); visit = { on: !!kept, pend: [], got: null, epoch: epoch }; return visit },
      keptOn: function () { return !!(visit && visit.on) },   // what is drawn may still be the kept answer (compose.js liveBar: no press on it while it waits)
      // once the visit's refreshing reads are all in: true when one of them says something else than what was shown
      settled: function (v) {
        var n = v.pend.length;
        return Promise.all(v.pend).then(function () { return v.pend.length > n ? brain.settled(v) : (v.on = false, !!v.changed) });
      },
      // the page is drawn once more, from what those reads answered: everything read before is forgotten
      again: function (v) { forget(true); viewWordsNewLoad(); visit = { on: false, pend: [], got: v.epoch === epoch ? v.fresh || null : null, until: Date.now() + 5000 } },
      // A PAGE FOLLOWS ITS RECORD: compose.js asks brain.watch for each read
      // marked watch (the subject's read and its projection). One held GET /v1/stream on the record's id per page, however many reads
      // watch it; an answer that names changes forgets the kept reads of those ids and calls each watcher once. -> stop()
      watch: function (call, args, onChange) {
        var id = call === "read" ? args && args.key : call === "projection" ? args && args.params && args.params.key : null;
        if (!ID.test(String(id)) || typeof onChange !== "function") return function () {};
        id = String(id).toLowerCase();
        var f = follows[id] || (follows[id] = follow(id));
        f.subs.push(onChange);
        return function () { var i = f.subs.indexOf(onChange); if (i >= 0) f.subs.splice(i, 1); if (!f.subs.length) { f.stop(); delete follows[id] } };
      },
      // the records this one is filed in (its Filed links, the core's in, outward): a space's tick says so
      // what a record is filed in, kept for the visit as members is; a walk that fails rejects (never read as “filed nowhere”)
      filedIn: function (id, kind) {
        var k = /^\d{1,4}$/.test(String(kind)) ? kind : "in";
        return once("id:filedIn:" + String(id).toLowerCase() + ":" + k, function () {
          return v1("/walk?node=" + encodeURIComponent(id) + "&kind=" + k + "&dir=out&depth=1&lim=200").then(function (w) {
            if (!w || !Array.isArray(w.results)) throw new Error("filedIn: not read");
            return w.results.filter(function (r) { return r.depth === 1 }).map(function (r) { return String(r.id) });
          });
        });
      },
      // kept for the visit, as a record is (fresh forgets it): the sidebar and the ViewWords' stamp walk Packages once
      members: function (id) {
        return once("id:members:" + String(id).toLowerCase(), function () {
          return v1("/walk?node=" + encodeURIComponent(id) + "&kind=in&dir=in&depth=1&lim=200").then(function (w) {
            var seen = {};
            return ((w && w.results) || []).filter(function (r) { return r.depth === 1 && !seen[r.id] && (seen[r.id] = true) }).map(function (r) {
              if (typeof r.body === "string") walked[r.id] = r.body;
              return r.id;
            });
          });
        }).then(function (ids) { return ids.slice() });
      },
      // a record at a key in a group's key space (the viewer's sign-ins group: their Pins over every sign-in)
      inSpace: function (key, group, opts) {
        var k = (opts && opts.fact_kinds) || [];
        return v1("/nodes?key=" + encodeURIComponent(key) + "&space=" + encodeURIComponent(group) + "&links_limit=200&facts_limit=20" + (k.length ? "&fact_kinds=" + k.map(encodeURIComponent).join(",") : ""), opts?.fresh)
          .then(function (a) { return a && a.nodes && a.nodes[0] ? record(a.nodes[0]) : null });
      },
      // the viewer's own record at a key (of=me: no wait on whoami)
      own: function (key, opts) {
        return v1(ownPath(key, (opts && opts.fact_kinds) || []), opts?.fresh).then(function (a) { return a && a.nodes && a.nodes[0] ? record(a.nodes[0]) : null });
      },
      // releases (sidebar.js releasesOf): [record with body {types, uses}] in the order asked, null for one not there
      releases: function (keys) { return releases(keys) },
      // the releases of the Installed records just walked, read now, beside the records themselves: each release named in the
      // walk's own first characters of the record. Only a start: releasesOf reads the release the full record names, and one
      // this did not read is read then.
      releasesAhead: function (ids) {
        var keys = [];
        (ids || []).forEach(function (id) {
          var b = walked[id], m = typeof b === "string" && /^\{"kind": ?"Installed"/.test(b) ? /"release": ?"([^"\\]{1,200})"/.exec(b) : null;
          if (m) keys.push("release:" + m[1]);
        });
        if (keys.length) releases(keys).catch(function () {});
      },
      // the groups the viewer is a member of, their audiences among them: an audience is a core Group joined by the core's member
      // link (pkg/compiler.py audiences_of), and whoami lists every group the caller is in (core_groups), so no read of its own
      joined: function () {
        return brain.whoami().then(function (who) { return ((who && who.groups) || []).map(function (g) { return String(g.id) }) },
                                   function () { return null });
      },
      waiting: function () { return Promise.resolve(null) },      // nor these two counts
      shared: function () { return Promise.resolve(null) },
      // a Type's records, newest first, each read in full with its substrate facts (drawable.js)
      // one page; cursor (from the page before) continues, and the answer's cursor is null on the last page
      // listed by sort (a field the Type lists in list_orders, "-" before it: Z to A), else A to Z by the Type's first list
      // order (an Entry's order, pkg/compiler.py), else newest first
      // stage: the stage tab asked for (a Type on a Flow lists one stage at a time, its start stage first; "all" every one)
      // list: a saved list's id: its order unless sort says another, and its conditions
      // a page's reads started before it needs them (warm: a create dialog's calls and places): the next ofType
      // with the same arguments within 15 s takes it, once
      warm: function (kind, sort, stage) { var k = JSON.stringify([kind, null, sort || null, stage || null, null]), w = warmed[k];
        if (w && Date.now() - w.at < 15000) return;   // a read already started (the page load's board): never a second one
        warmed[k] = { at: Date.now(), p: brain.ofType(kind, null, sort, stage) } },
      ofType: function (kind, cursor, sort, stage, list) {
        var wk = JSON.stringify([kind, cursor || null, sort || null, stage || null, list || null]), w = warmed[wk]; delete warmed[wk];
        if (w && Date.now() - w.at < 15000) return w.p;
        var flow = null, st = null;
        return Promise.all([brain.byKey("type:" + kind).then(null, function () { return null }), flowOf(brain, kind),
                            list ? (VIEW_ID.test(list) ? brain.savedLists(kind) : brain.byId(list)).then(null, function () { return null }) : null]).then(function (y) {
          var saved = Array.isArray(y[2]) ? y[2].filter(function (x) { return x.id === list })[0] || null : savedOf(y[2], kind); if (saved && !sort) sort = saved.order;
          var t = y[0]; flow = y[1];
          if (!stage && saved && ID.test(String(list))) stage = savedStage(saved.where, flow, t && t.vouched && parse(t.body));   // one of the user's own lists: its own tab
          st = stageOf(flow, stage);
          var cut = cutOf(t && t.vouched && parse(t.body), flow, stage); if (cut) st = stage;   // a cut tab (view.cuts): its records, whatever their stage
          var js = joinedSort(t && t.vouched && parse(t.body), sort);
          if (js && !(saved && saved.where && js.spec.match === "id")) return brain.joinedPage(kind, js, cursor, saved);
          var lb = t && t.vouched ? parse(t.body) : null, lv0 = lb && isPlain(lb.list_view) ? lb.list_view : {};
          var ln = !saved && !flow && !cut && !stage && !isPlain(lv0.upcoming) ? linkedSort(lb, sort) : null;
          if (ln) return brain.newestPage(kind, ln, cursor, isPlain(lv0.hide) ? lv0.hide : null, sortOf(lb, null));
          var so = sortOf(t && t.vouched && parse(t.body), sort), f = so ? so.replace(/^-/, "") : null;
          var order = so ? "&order=" + (HEAD[f] ? f : "record." + f) + "&desc=" + (so.charAt(0) === "-" ? "1" : "0") : "";
          var conds = cut ? [{ path: "record." + cut.exists, op: "exists" }] : st && st !== ALL ? [{ path: "record." + flow.field, op: "eq", value: st }] : [];
          // a list with an upcoming group (an Entry's view) reads its past here: a planned row still ahead is never in its pages,
          // so a calendar's far-off calls never fill the first page
          var tb = t && t.vouched ? parse(t.body) : null, up = tb && isPlain(tb.list_view) && isPlain(tb.list_view.upcoming) ? tb.list_view.upcoming : null;
          if (up && Array.isArray(up.among) && up.among.length) conds.push({ any: [
            { all: up.among.map(function (v) { return { path: "record." + up.field, op: "ne", value: v } }) },
            { path: "record." + up.from, op: "past" }, { path: "record." + up.from, op: "missing" }] });
          var hd = tb && isPlain(tb.list_view) && isPlain(tb.list_view.hide) ? tb.list_view.hide : null;   // rows never listed (view.hide)
          if (hd && Array.isArray(hd.among) && hd.among.length) conds.push({ any: [
            { all: hd.among.map(function (v) { return { path: "record." + hd.field, op: "ne", value: v } }) }, { path: "record." + hd.field, op: "missing" }] });
          if (saved && saved.where) conds = conds.concat(Array.isArray(saved.where.all) ? saved.where.all : [saved.where]);
          var where = conds.length ? "&where=" + encodeURIComponent(JSON.stringify({ all: conds })) : "";
          return order + where;
        }).then(function (q) {
          if (typeof q !== "string") return q;   // a page already found (joinedPage)
          return v1("/find?kind=" + encodeURIComponent(kind) + "&lim=" + (cursor ? LIST_MAX : LIST_FIRST) + q + (cursor ? "&cursor=" + encodeURIComponent(cursor) : ""));
        }).then(function (f) {
          var ids = ((f && f.results) || []).map(function (r) { return r.id }), next = (f && f.cursor) || null;
          if (!ids.length) return { recs: [], cursor: next, flow: flow, stage: st };
          return v1("/nodes?ids=" + ids.map(encodeURIComponent).join(",") + "&fact_kinds=substrate&facts_limit=5&links_limit=1").then(function (a) {
            var by = {};
            ((a && a.nodes) || []).forEach(function (n) { by[String(n.id)] = record(n) });
            return { recs: ids.map(function (id) { return by[id] }).filter(Boolean), cursor: next, flow: flow, stage: st };
          });
        });
      },
      // a list's live rows (an Entry's view): read apart from its sort, so a meeting just requested (no start time yet) is never
      // past the first page; at most LIST_FIRST of them, newest first
      flow: function (kind) { return once("flow:" + kind, function () { return flowOf(brain, kind) }) },
      // a Flow move as the viewer: the record's stage, if a move from it, set to the move's stage, with its moved fact (as the move tools write it)
      // why: the reason pressed (Dismiss: Too vague), on the moved fact; guard: a drawing's own check of the stage as it now is
      move: function (id, name, flow, why, guard) {
        var mv = flow && flow.moves && flow.moves[name];
        if (!mv) return Promise.reject(new Error("no_move"));
        live();   // what is written over is read live
        return readById(String(id)).then(function (n) {
          var b = parse(n && n.body) || {}, from = b[flow.field];
          var held = guard ? guard(from, mv.to, (mv.from || []).indexOf(from) >= 0 && !mv.act && !mv.approval) : null;
          if (held) return held.then(function () { return brain.move(id, name, flow, why, guard) });   // they chose: from what it is by then
          if ((mv.from || []).indexOf(from) < 0) throw new Error("moved_already");
          if (mv.act || mv.approval) throw new Error("needs_approval");
          return brain.write([{ op: "edit", id: String(id), rev: n.rev, patch: [{ path: [flow.field], old: from, "new": mv.to }] },
                              { op: "fact", node: String(id), body: why ? { kind: "moved", move: name, to: mv.to, why: String(why) } : { kind: "moved", move: name, to: mv.to }, source: "Shell" }])
            .then(function (x) { if (typeof brain.onMoved === "function") setTimeout(brain.onMoved, 400); return x });
        });
      },
      // a list's columns from records of another kind that name its rows (an Entry's view.joined: the accounts of a
      // person), read as the viewer looking: one who may see none of them gets null, and the list has no such columns
      // one page of a list in the order of a joined column: the other kind's records in that order, each giving the row it names
      // (several naming one row: its first), then the rows none of them names. Answers as /find does; its cursor is this function's own
      // the viewer's saved lists of a kind, the oldest first
      savedLists: function (kind) {
        var self = this;
        return once("saved:" + kind, function () {
          var own = Promise.resolve(typeRead(self, kind)).then(declaredViews, function () { return [] });   // its package's views first (All fields)
          return Promise.all([own, v1("/find?kind=SavedList&lim=" + LIST_MAX + "&desc=0").then(function (f) {
            var ids = ((f && f.results) || []).map(function (x) { return String(x.id) });
            if (!ids.length) return [];
            return v1("/nodes?ids=" + ids.map(encodeURIComponent).join(",") + "&facts_limit=1&links_limit=1").then(function (a) {
              var by = {}; ((a && a.nodes) || []).forEach(function (n) { by[String(n.id)] = n });
              return ids.map(function (id) { return savedOf(by[id], kind) }).filter(Boolean);
            });
          }).catch(function () { return [] })]).then(function (r) { return r[0].concat(r[1]) });
        });
      },
      // one page of a list whose rows come newest first by a linked column (linkedSort): that kind's records in their time's order, past
      // ones only, each giving the rows it links, once each; then the rows none of them gave, in the list's own order. Its cursor is its own
      newestPage: function (kind, ln, cursor, hide, order) {
        var d = ln.spec, by = kindsOf(d)[0], via = viaOf(d)[0], back = via.dir === "out" ? "in" : "out", at = cursor ? JSON.parse(cursor) : { c: null }, key = "newest " + kind + " " + ln.key;
        if (!cursor || !joinedSeen || joinedSeen.key !== key || at.v && at.v !== joinedSeen.v) joinedSeen = { key: key, ids: {}, vals: {}, v: at.v || Math.random().toString(36).slice(2) };
        var seen = joinedSeen;
        var answer = function (ids, next) { if (next) next.v = seen.v; return { results: ids.map(function (id) { return { id: id } }), cursor: next ? JSON.stringify(next) : null } };
        var give = function (ids, next) { return ids.length > LIST_MAX ? answer(ids.slice(0, LIST_MAX), Object.assign({ held: ids.slice(LIST_MAX) }, next)) : answer(ids, next) };   // a page's worth, what is over waits in the cursor
        var shown = function (b) { return !(hide && Array.isArray(hide.among) && hide.among.indexOf(b[hide.field]) >= 0) };
        var idsOf = function (f) { return ((f && f.results) || []).map(function (r) { return String(r.id) }) };
        var so = order ? order.replace(/^-/, "") : null, rest = function (c, left) {
          var conds = hide && Array.isArray(hide.among) && hide.among.length ? "&where=" + encodeURIComponent(JSON.stringify({ any: [
            { all: hide.among.map(function (v) { return { path: "record." + hide.field, op: "ne", value: v } }) }, { path: "record." + hide.field, op: "missing" }] })) : "";
          return v1("/find?kind=" + encodeURIComponent(kind) + "&lim=" + LIST_MAX + (so ? "&order=" + (HEAD[so] ? so : "record." + so) + "&desc=" + (order.charAt(0) === "-" ? "1" : "0") : "") + conds + (c ? "&cursor=" + encodeURIComponent(c) : "")).then(function (f) {
            var ids = idsOf(f).filter(function (id) { return !seen.ids[id] }), next = f && f.cursor ? { rest: true, c: f.cursor } : null;
            ids.forEach(function (id) { seen.ids[id] = true });
            return !ids.length && next && left > 1 ? rest(next.c, left - 1) : answer(ids, next);
          });
        };
        var conds = [{ path: "record." + newestOf(d, by), op: "past" }].concat(isPlain(d.where) ? Object.keys(d.where).map(function (k) { return { path: "record." + k, op: "in", value: d.where[k] } }) : []);
        var page = function (c, left, had) {
          return v1("/find?kind=" + encodeURIComponent(by) + "&lim=" + LIST_MAX + "&order=record." + newestOf(d, by) + "&desc=1&where=" + encodeURIComponent(JSON.stringify({ all: conds })) + (c ? "&cursor=" + encodeURIComponent(c) : "")).then(function (f) {
            var ids = idsOf(f), next = f && f.cursor ? { c: f.cursor } : { rest: true, c: null }, reads = [];
            for (var i = 0; i < ids.length; i += ENDS_AT_ONCE) reads.push(v1("/nodes?ids=" + ids.slice(i, i + ENDS_AT_ONCE).map(encodeURIComponent).join(",") + "&include=links&ends=1&ends_kinds=" + encodeURIComponent(kind) + "&links_limit=200"));
            return Promise.all(reads).then(function (as) {
              var of = {}; as.forEach(function (a) { ((a && a.nodes) || []).forEach(function (n) { of[String(n.id)] = n.links || [] }) });
              ids.forEach(function (id) { (of[id] || []).forEach(function (l) {
                if (!sameLink(l.kind, via.link) || l.dir !== back || !l.node) return;
                var b = parse(l.node.body), rid = String(l.node.id); if (!b || b.kind !== kind || !shown(b) || seen.ids[rid]) return;
                seen.ids[rid] = true; had.push(rid);
              }) });
              if (had.length >= (cursor ? LIST_FIRST : LIST_FIRST / 2)) return give(had, next);
              if (!next.rest && left > 1) return page(next.c, left - 1, had);
              return had.length || !next.rest ? give(had, next) : rest(null, 10);
            });
          });
        };
        if (at.rest && !at.held) return rest(at.c, 10);
        if (at.held && at.held.length >= LIST_MAX || at.rest) return Promise.resolve(give(at.held, at.rest ? { rest: true, c: at.c } : { c: at.c }));
        return page(at.c, 6, at.held || []).catch(function (e) { if (cursor) throw e; joinedSeen = seen = { key: key, ids: {}, vals: {}, v: seen.v }; return rest(null, 10) });   // that kind is not theirs to read in order: the list as it was
      },
      // saved: a saved list: only the rows with a value, that meet its conditions
      joinedPage: function (kind, js, cursor, saved) {
        var spec = js.spec, at = cursor ? JSON.parse(cursor) : { c: null }, key = kind + " " + js.field + " " + js.desc + " " + (saved ? saved.id : "");
        // each visit its own: a page of an older visit of the same list (still reading when the viewer opened it again) marks rows
        // given in its own visit, never in the new one's
        if (!cursor || !joinedSeen || joinedSeen.key !== key) joinedSeen = { key: key, ids: {}, vals: {}, v: Math.random().toString(36).slice(2) };
        var seen = cursor && at.v && at.v !== joinedSeen.v ? { key: key, ids: {}, vals: {}, v: at.v, stale: true } : joinedSeen;
        var fresh1 = function (ids) { return ids.filter(function (id) { if (seen.ids[id]) return false; seen.ids[id] = true; return true }) };
        var answer = function (ids, next) { if (next) next.v = seen.v; return { results: ids.map(function (id) { return { id: id } }), cursor: next ? JSON.stringify(next) : null } };
        var nodes = function (ids) {   // at most LIST_MAX a call
          if (ids.length > LIST_MAX) return nodes(ids.slice(0, LIST_MAX)).then(function (x) { return nodes(ids.slice(LIST_MAX)).then(function (z) { return Object.assign(x, z) }) });
          return v1("/nodes?ids=" + ids.map(encodeURIComponent).join(",") + "&facts_limit=1&links_limit=1").then(function (a) {
            var by = {}; ((a && a.nodes) || []).forEach(function (n) { by[String(n.id)] = parse(n.body) || {} }); return by });
        };
        var foundAll = function (u, c, n) {   // the brain looks through so many records a call, so a page may hold none and still have a next
          return v1(u + (c ? "&cursor=" + encodeURIComponent(c) : "")).then(function (f) {
            var ids = idsOf(f);
            return f && f.cursor && (n || 0) < 12 ? foundAll(u, f.cursor, (n || 0) + 1).then(function (more) { return ids.concat(more) }) : ids;
          });
        };
        var idsOf = function (f) { return ((f && f.results) || []).map(function (r) { return String(r.id) }) };
        var rest = function (c, left) {
          if (saved) return Promise.resolve(answer([], null));
          return v1("/find?kind=" + encodeURIComponent(kind) + "&lim=" + LIST_MAX + (c ? "&cursor=" + encodeURIComponent(c) : "")).then(function (f) {
            var ids = fresh1(idsOf(f)), next = f && f.cursor ? { rest: true, c: f.cursor } : null;
            return !ids.length && next && left > 1 ? rest(next.c, left - 1) : answer(ids, next);
          });
        };
        // a row stands where the value it draws stands: a since column draws its rows' earliest, a when column their newest, so
        // read newest first by a since column (or oldest first by a when one) a row is placed at the account that gives that value,
        // never at an account of its newer (or older) ones. The rows left out here come again at their own account, further on.
        var agg = spec.columns.filter(function (x) { return x.field === js.field && (x.as === "since" || x.as === "when") })[0];
        var late = !!agg && (agg.as === "since") === !!js.desc;
        var placed = function (vals, ids, by) {
          if (!late || !vals.length) return vals;
          // only the values a row of this list stands for (a Company with that domain): a value with no row (a public mail domain, with
          // thousands of accounts) never crowds another's earliest out of the capped read; then every account of those values, in one read
          var ours = spec.match === "id" ? Promise.resolve(vals) : foundAll("/find?kind=" + encodeURIComponent(kind) + "&lim=" + LIST_MAX + "&where=" + encodeURIComponent(JSON.stringify({ all: [{ path: "record." + spec.match, op: "in", value: vals }] })))
            .then(function (cs) { return cs.length ? nodes(cs) : {} }).then(function (cb) { var has1 = {}; Object.keys(cb).forEach(function (id) { var m = cb[id] && cb[id][spec.match]; if (has(m)) has1[String(m)] = true });
              return vals.filter(function (v) { return has1[v] }) });
          return ours.then(function (vs) {
            return vs.length ? foundAll("/find?kind=" + encodeURIComponent(spec.kind) + "&lim=" + LIST_MAX + "&where=" + encodeURIComponent(JSON.stringify({ all: [{ path: "record." + spec.by, op: "in", value: vs }] }))) : [];
          }).then(function (all) { return all.length ? nodes(all) : {} }).then(function (bs) {
              var top = {};   // each value's own: the earliest (since) or newest (when) of all its accounts
              Object.keys(bs).forEach(function (id) { var b = bs[id], v = b && b[spec.by], f = b && b[js.field]; if (!has(v) || !has(cell(f))) return; v = String(v); f = String(f);
                if (!(v in top) || (agg.as === "since" ? f < top[v] : f > top[v])) top[v] = f });
              var out = []; ids.forEach(function (id) { var b = by[id] || {}, v = b[spec.by]; if (!has(v)) return; v = String(v);
                if (vals.indexOf(v) >= 0 && out.indexOf(v) < 0 && (!(v in top) || String(b[js.field]) === top[v])) out.push(v) });
              return out;
            }, function () { return vals });   // the accounts of these rows could not be read whole: the order as it was
        };
        var page = function (c, left) {
          var done = [];
          return v1("/find?kind=" + encodeURIComponent(spec.kind) + "&lim=" + LIST_MAX + "&order=record." + js.field + "&desc=" + (js.desc ? "1" : "0") + (saved ? "&where=" + encodeURIComponent(JSON.stringify({ all: [{ path: "record." + js.field, op: "exists" }] })) : "") + (c ? "&cursor=" + encodeURIComponent(c) : "")).then(function (f) {
            var ids = idsOf(f), next = f && f.cursor ? { c: f.cursor } : { rest: true, c: null };
            return (ids.length ? nodes(ids) : Promise.resolve({})).then(function (by) {
              var vals = []; ids.forEach(function (id) { var v = (by[id] || {})[spec.by]; if (has(v) && !seen.vals[v = String(v)] && vals.indexOf(v) < 0) vals.push(v) });
              return placed(vals, ids, by);
            }).then(function (vals) {
              done = vals; if (!vals.length) return [];
              if (spec.match === "id") return vals.filter(function (v) { return ID.test(v) });
              var conds = [{ path: "record." + spec.match, op: "in", value: vals }];
              if (saved && saved.where) conds = conds.concat(Array.isArray(saved.where.all) ? saved.where.all : [saved.where]);
              return foundAll("/find?kind=" + encodeURIComponent(kind) + "&lim=" + LIST_MAX + "&where=" + encodeURIComponent(JSON.stringify({ all: conds }))).then(function (rows) {
                if (!rows.length) return [];
                return nodes(rows).then(function (bs) {
                  return vals.reduce(function (o, v) { return o.concat(rows.filter(function (id) { return bs[id] && String(cell(bs[id][spec.match])) === v })) }, []);
                });
              });
            }).then(function (rows) {
              done.forEach(function (v) { seen.vals[v] = true });   // only once their rows are read: a read that failed is made again
              rows = fresh1(rows);
              return rows.length || left < 2 ? answer(rows, next) : next.rest ? rest(null, 10) : page(next.c, left - 1);
            });
          });
        };
        if (at.rest) return rest(at.c, 10);
        return page(at.c, 10).catch(function (e) { if (cursor || saved) throw e; return rest(null, 10) });   // not theirs to order by: the list as it is
      },
      // a record that names a row by its id links to it, so the links of these rows, in one read, are all of them; where it names one by
      // another field the links may miss some: what they give is told early (soon), and the search through that kind goes on
      linkedOf: function (spec, recs) {   // {rowId: {field: value}} for these rows, Can't check where no read proves one
        var ids = recs.map(function (rec) { return String(rec.id) }).filter(function (id, i, a) { return ID.test(id) && a.indexOf(id) === i }), kinds = {}, reads = [];
        var cant = shellWords().LABELS.cant_check || MISSING, self = this;
        Object.keys(spec).forEach(function (k) { kindsOf(spec[k]).forEach(function (t) { kinds[t] = true }) });
        // a column with its own words: whether the reader reads any record of its kind at all, and their connections, asked once
        var worded = Object.keys(spec).filter(function (k) { return saysOf(spec[k]) && typeof spec[k].kind === "string" });
        var ctxP = !worded.length || !ids.length ? Promise.resolve(null) : Promise.all([
          v1("/find?kind=" + encodeURIComponent(spec[worded[0]].kind) + "&lim=1").then(function (f) { return f && Array.isArray(f.results) ? f.results.length > 0 : null }, function () { return null }),
          worded.some(function (k) { return (spec[k].searched || []).some(function (x) { return x.provider !== undefined }) || isPlain(spec[k].connect) && typeof spec[k].connect.provider === "string" }) && typeof self.connections === "function"
            ? Promise.resolve(self.connections()).catch(function () { return null }) : Promise.resolve(null)])
          .then(function (r) { return { any: r[0], conns: r[1] } });
        var filed = filedIn(spec);
        for (var i = 0; i < ids.length; i += ENDS_AT_ONCE) (function (part) {
          var q = "/nodes?ids=" + part.map(encodeURIComponent).join(",") + "&include=links&ends=1&ends_kinds=" + Object.keys(kinds).map(encodeURIComponent).join(",") + "&links_limit=200";
          var one = function (path) { return v1(path).then(function (a) { return a }, function () { return null }) };
          reads.push((filed ? Promise.all([one(q), one(q + "&link_kind=in")]).then(function (y) { return withFiled(y[0], y[1]) }) : one(q))
            .then(function (a) { return ctxP.then(function (ctx) { return linkedValues(spec, a, part, cant, ctx) }) }));
        })(ids.slice(i, i + ENDS_AT_ONCE));
        return Promise.all(reads).then(function (ps) { return Object.assign.apply(null, [{}].concat(ps)) });
      },
      joinedOf: function (spec, recs, soon) {
        if (spec && Array.isArray(spec.joins) && spec.joins.length > 1) {   // several joins (a Type's own and its extension points'): each read, rows merged
          var self = this, got = spec.joins.map(function () { return null });
          var merged = function () { var o = null; got.forEach(function (g) { if (g) { o = o || {}; Object.keys(g).forEach(function (id) { o[id] = Object.assign({}, o[id], g[id]) }) } }); return o };
          return Promise.all(spec.joins.map(function (j, i) {
            return self.joinedOf(j, recs, soon ? function (part) { got[i] = part; soon(merged()) } : null).then(function (r) { got[i] = r; return r });
          })).then(merged);
        }
        var by = {}, vals = [], rowIds = [];
        recs.forEach(function (rec) { var v = spec.match === "id" ? rec.id : cell((parse(rec.body) || {})[spec.match]);
          if (!has(v)) return; v = String(v); if (!by[v]) { by[v] = []; vals.push(v) } by[v].push(String(rec.id)); rowIds.push(String(rec.id)) });
        if (!vals.length) return Promise.resolve(null);
        var where = encodeURIComponent(JSON.stringify({ all: [{ path: "record." + spec.by, op: "in", value: vals }] })), all = sums(), over = false;
        function sums() {   // what the records read so far add up to, each read once
          var t = { out: {}, any: false, had: {} };
          t.add = function (n) {
            var b = parse(n && n.body); if (!b || b.kind !== spec.kind || t.had[n.id]) return;
            t.had[n.id] = true;
            (by[String(b[spec.by])] || []).forEach(function (id) { t.any = true; var o = t.out[id] = t.out[id] || {};
              spec.columns.forEach(function (c) { if (isPlain(c.unless) && Object.keys(c.unless).some(function (k) { return c.unless[k].indexOf(b[k]) >= 0 })) return; var v = joinedValue(c, o[c.key], b[c.field]); if (v !== undefined) o[c.key] = v }) });
          };
          return t;
        }
        var linked = function () {   // null: not all of them came
          var t = sums(), whole = true, reads = [];
          for (var i = 0; i < rowIds.length; i += ENDS_AT_ONCE) reads.push(v1("/nodes?ids=" + rowIds.slice(i, i + ENDS_AT_ONCE).map(encodeURIComponent).join(",") + "&include=links&ends=1&ends_kinds=" + encodeURIComponent(spec.kind) + "&links_limit=200"));
          return Promise.all(reads).then(function (as) {
            as.forEach(function (a) {
              if (!a || !Array.isArray(a.nodes) || (a.unread && a.unread.length)) { whole = false; return }
              a.nodes.forEach(function (n) {
                if (n.links_next || n.left_out) whole = false;
                (n.links || []).forEach(function (l) { if (l.node_too_large) whole = false; t.add(l.node) });
              });
            });
            return whole ? t : null;
          }).catch(function () { return null });
        };
        var page = function (cursor, left) {
          return v1("/find?kind=" + encodeURIComponent(spec.kind) + "&lim=" + LIST_MAX + "&where=" + where + (cursor ? "&cursor=" + encodeURIComponent(cursor) : "")).then(function (f) {
            var ids = ((f && f.results) || []).map(function (r) { return r.id });
            if (!ids.length) return f && f.cursor && left > 1 ? page(f.cursor, left - 1) : null;   // none among the records it looked through: it goes on
            return v1("/nodes?ids=" + ids.map(encodeURIComponent).join(",") + "&facts_limit=1&links_limit=1").then(function (a) {
              ((a && a.nodes) || []).forEach(all.add);
              return f.cursor && left > 1 ? page(f.cursor, left - 1) : null;
            });
          });
        };
        var scan = function () { return page(null, 12).then(function () { over = true; return all }, function (e) { over = true; throw e }) };   // over, found or failed: nothing is told early after it
        var got = linked().then(function (t) {
          if (t && spec.match === "id") return t;
          if (spec.match === "id") return scan();
          if (t && t.any && !over && typeof soon === "function") soon(days(t.out));
          return null;
        });
        var whole = spec.match === "id" ? got : scan();
        return whole.then(function (t) {   // none of these rows has one: are there any they may see? then later rows may
          return t.any ? t.out : v1("/find?kind=" + encodeURIComponent(spec.kind) + "&lim=1").then(function (f) { return f && f.results && f.results.length ? t.out : null });
        }).then(days).catch(function () { return null });
        function days(o) {
          // its day alone, the year only when not this one; a column with time: true its day and time
          if (o) Object.keys(o).forEach(function (id) { spec.columns.forEach(function (c) { var d = (c.as === "when" || c.as === "since") && Date.parse(o[id][c.key]);
            if (d) o[id][c.key] = (typeof shellWhen !== "undefined" && (c.time === true ? shellWhen.full(o[id][c.key]) : shellWhen.day(o[id][c.key]))) || o[id][c.key] }) });
          return o;
        }
      },
      liveOf: function (kind, field, among, lv) {
        var w0 = isPlain(lv) ? liveWhere(lv) : { all: [{ path: "record." + field, op: "in", value: among }] };
        if (!w0) return Promise.resolve([]);
        var where = encodeURIComponent(JSON.stringify(w0));
        return v1("/find?kind=" + encodeURIComponent(kind) + "&lim=" + LIST_FIRST + "&where=" + where).then(function (f) {
          var ids = ((f && f.results) || []).map(function (r) { return r.id });
          if (!ids.length) return [];
          return v1("/nodes?ids=" + ids.map(encodeURIComponent).join(",") + "&fact_kinds=substrate&facts_limit=5&links_limit=1").then(function (a) {
            var by = {}; ((a && a.nodes) || []).forEach(function (n) { by[String(n.id)] = record(n) });
            return ids.map(function (id) { return by[id] }).filter(Boolean);
          });
        }, function () { return [] });
      },
      // a list's planned rows still ahead (an Entry's view upcoming): read apart from its sort, so next week's calls lead even
      // when far-future ones fill the first page
      nextOf: function (kind, up) {
        var w = [{ path: "record." + up.field, op: "in", value: up.among }, { path: "record." + up.from, op: "future_within", value: up.within || 1209600 }];
        var where = encodeURIComponent(JSON.stringify({ all: w }));
        return v1("/find?kind=" + encodeURIComponent(kind) + "&lim=" + LIST_FIRST + "&where=" + where).then(function (f) {
          var ids = ((f && f.results) || []).map(function (r) { return r.id });
          if (!ids.length) return [];
          return v1("/nodes?ids=" + ids.map(encodeURIComponent).join(",") + "&fact_kinds=substrate&facts_limit=5&links_limit=1").then(function (a) {
            var by = {}; ((a && a.nodes) || []).forEach(function (n) { by[String(n.id)] = record(n) });
            return ids.map(function (id) { return by[id] }).filter(Boolean);
          });
        }, function () { return [] });
      },
      // the page load's own read of the connections, started at once when the first page is Settings, not after the sidebar's
      // releases: the first ask within 15 s takes it, once
      warmConnections: function () { connWarm = { at: Date.now(), p: brain.connections() } },
      connections: function () {
        var cw = connWarm; connWarm = null; if (cw && Date.now() - cw.at < 15000) return cw.p;
        return (kept ? v1("/api/connections") : fetchFn("/api/connections", { credentials: "same-origin", cache: "no-store", headers: { Accept: "application/json" } })
          .then(function (r) { return r.ok ? r.json() : null })).then(function (j) { return j && Array.isArray(j.connections) ? j.connections : [] }, function () { return null });
      },
      // the viewer's own Grant on a connection (sign-in writes it, by them, at grant:<connection>:<automation> in their own key
      // space), its sign-in started again: the broker's consent address, which the page opens. The automation comes from the
      // connection's Grants the caller can see (every one of a connection shares it); the Grant itself is read at the caller's own key
      // (of=me): whole, theirs alone, however many others the caller sees. None of their own: refused “sign in again”
      connectGrant: function (cn) {
        if (!DOOR_NAME.test(String(cn))) return Promise.reject(new Error("connection"));
        var mine = function (me, aid) {
          return v1("/nodes?key=" + encodeURIComponent("grant:" + cn + ":" + aid) + "&of=me&facts_limit=1&links_limit=1").then(function (x) {
            var n = x && x.nodes && x.nodes[0], b = n ? parse(n.body) || {} : {};
            return n && ID.test(String(n.id)) && String(n.by) === me && b.kind === "Grant" && b.person === me && b.connection === cn ? String(n.id) : null;
          }, function () { return null });
        };
        return Promise.all([brain.whoami(), v1("/find?kind=Grant&q=" + encodeURIComponent(cn) + "&lim=20")]).then(function (x) {
          var me = x[0] && x[0].caller ? String(x[0].caller) : null, auts = [];
          ((x[1] && x[1].results) || []).forEach(function (r) {
            var t = String(r.body || ""), c = /"connection":"([^"]*)"/.exec(t), a = /"automation":"([0-9a-f-]{36})"/.exec(t);
            if (c && c[1] === cn && a && auts.indexOf(a[1]) < 0) auts.push(a[1]);
          });
          if (!me || !auts.length) throw new Error("sign in again");
          return auts.slice(0, 4).reduce(function (p, aid) { return p.then(function (g) { return g || mine(me, aid) }) }, Promise.resolve(null));
        }).then(function (gid) {
          if (!gid) throw new Error("sign in again");
          return send("/api/connections/broker-grants/" + encodeURIComponent(gid) + "/connect", { method: "POST", credentials: "same-origin", cache: "no-store",
            headers: { "Content-Type": "application/json" }, body: "{}" }).then(function (r) {
            return r.json().then(function (j) {
              var u = j && typeof j.authorize_url === "string" ? j.authorize_url : null;
              if (!r.ok || !u || !/^https:\/\/accounts\.google\.com\//.test(u)) throw new Error((j && (j.error || j.reason)) || String(r.status));
              return u;
            });
          });
        });
      },
      disconnect: function (cid) {
        return send("/api/connections/" + encodeURIComponent(cid) + "/disconnect", { method: "POST", credentials: "same-origin", cache: "no-store" })
          .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return true });
      },
      // compose.js: an answer it keeps across visits (a People cell's names), in this sign-in's own kept copies, behind the same
      // check of who is asking as every kept read; null when nothing is kept or it is not known whose it would be
      keptGet: function (k) { return kept ? gate().then(function () { return kept.get("/shell-own/" + encodeURIComponent(k)) }, function () { return null }) : Promise.resolve(null) },
      keptDrop: function (k) { if (kept) kept.drop("/shell-own/" + encodeURIComponent(k)) },
      keptPut: function (k, t) { if (kept && typeof t === "string") gate().then(function () { kept.put("/shell-own/" + encodeURIComponent(k), t) }, function () {}) },
      // compose.js: a read of the subject; a projection is not answered yet
      // a record page's fields its Type works out from links (view.linked): the same values as its list row, never the stored ones
      withLinked: function (rec, ans) {
        var b = ans && rec && parse(rec.body);
        if (!b || !TYPE.test(String(b.kind))) return ans;
        return typeRead(brain, b.kind).then(function (t) {
          var lk = t ? linkedSpec(t.list_view) : null;
          if (!lk) return ans;
          return brain.linkedOf(lk, [rec]).then(function (m) {
            var got = Object.assign({}, m[String(rec.id)] || {}); Object.keys(got).forEach(function (f) { got[f] = movedValue(t, b, f, got[f]) });
            return Object.assign({}, ans, { fields: Object.assign({}, ans.fields, got) }) });
        }, function () { return ans });
      },
      ask: function (call, args, note) {
        if (call === "read") return brain.byId(String(args.key)).then(function (rec) {
          if (rec && note) note(rec.id, parse(rec.body), rec.rev);
          var b0 = rec && parse(rec.body);
          return !b0 ? brain.withLinked(rec, readAnswer(rec)) : brain.sameFor(b0.kind).then(function (s) {   // a drawn record reads with what its lender lends
            return isDrawn(s, b0) ? brain.twin(rec).then(function (t) { return readAnswer(t ? Object.assign({}, rec, { body: lent(s, b0, parse(t.body)) }) : rec) }) : brain.withLinked(rec, readAnswer(rec));
          });
        });
        if (call === "viewer") return brain.whoami().then(function (who) {   // the frame's foot: the caller's own name, from whoami
          var b = who && who.node ? who.node.body : null;
          // the viewer's record: its name, else its email (the “me” row, sidebar.js meName); a body of plain text is its name
          if (typeof b === "string") { try { b = JSON.parse(b) } catch (e) { b = b.trim() ? { name: b.trim() } : null } }
          if (typeof b === "string") b = b.trim() ? { name: b.trim() } : null;
          if (!b || typeof b !== "object") return null;
          var nm = typeof b.name === "string" && b.name.trim() ? b.name : null, em = typeof b.email === "string" && b.email.trim() ? b.email : null;
          if (!nm && !em) return null;
          var pic = typeof b.picture === "string" && /^https:\/\/[a-z0-9.-]+\.googleusercontent\.com\//.test(b.picture) ? b.picture : null;   // sign-in saves it (Google's image host only)
          return { name: nm, email: em, picture: pic, id: who.node && who.node.id ? String(who.node.id) : null };
        });
        if (call === "projection") {
          var recipe = brain.projections[args && args.name], pk = args && args.params && args.params.key, own = project(recipe, args && args.params, note);
          if (!ID.test(String(pk))) return own;
          return brain.byId(String(pk)).then(function (rec) { return brain.lenderOf(rec) }).then(null, function () { return null }).then(function (t) {
            return !t ? own : Promise.all([own, project(recipe, Object.assign({}, args.params, { key: t.id }), note).then(null, function () { return null })]).then(function (y) {
              var a = y[0] && y[0][0], b = y[1] && y[1][0]; if (!a || !b) return y[0];
              var out = {};   // the call's own first, then what is only on its plan (the brief, its people), each record once
              Object.keys(Object.assign({}, a, b)).forEach(function (f) {
                var seen = {}; out[f] = (a[f] || []).concat(b[f] || []).filter(function (x) { if (f === "plan" || x.key === t.id) return false; if (!x.key) return true; if (seen[x.key]) return false; return seen[x.key] = true });
              });
              return [out];
            });
          });
        }
        if (call === "connection") return door(args || {});
        if (call === "mine") return mine(args || {}, note);
        if (call === "own") return ownRead(args || {}, note);
        if (call === "sum") {   // the core's sum over one record's links (GET /v1/sum): {sum, counted, skipped}, as the viewer sees them
          var sa = args || {}, gk = sa.group && typeof sa.group.key === "string" ? sa.group.key : null;
          if (!ID.test(String(sa.node)) || !gk) return Promise.resolve(null);
          // the group whose writes count, named by its key: its id from the operator's key space; one the viewer cannot see is no sum.
          // The core leaves out what the viewer may not see, so a sum is whole only for one of the group's members: anyone else gets
          // it marked not whole, and the page never takes it for the whole. Members of the package's readers group (its
          // see covers every collection the sum walks) count too; a readers key that reads nothing adds no one
          var rk = sa.readers && typeof sa.readers.key === "string" ? sa.readers.key : null;
          return Promise.all([brain.byKey(gk), brain.whoami().then(null, function () { return null }),
                              rk ? brain.byKey(rk).then(null, function () { return null }) : null]).then(function (x) {
            var g = x[0], who = x[1], rg = x[2];
            if (!g || !ID.test(String(g.id))) return null;
            var ids = [String(g.id)].concat(rg && ID.test(String(rg.id)) ? [String(rg.id)] : []);
            var mine = !!who && (who.groups || []).some(function (m) { return m && ids.indexOf(String(m.id)) >= 0 });
            var gname = (parse(g.body) || {}).name;
            return brain.v1("/sum?node=" + encodeURIComponent(String(sa.node)) + "&kind=" + encodeURIComponent(String(sa.kind)) + "&dir=" + encodeURIComponent(String(sa.dir))
              + "&field=" + encodeURIComponent(String(sa.field)) + "&group=" + encodeURIComponent(String(g.id)) + (sa.of ? "&of=" + encodeURIComponent(String(sa.of)) : ""))
              .then(function (a) { return a && typeof a === "object" ? Object.assign({}, a, { whole: mine, group_name: typeof gname === "string" ? gname : null }) : a });
          });
        }
        return Promise.reject(new Error(call));
      },
      // a live call's lines through the core's feed door (POST /api/connections/<name>/stream {call, node, after}): its held
      // answer is ndjson {mark, line}; onLine(line) for each, in order. -> stop(). Nothing when any part is not an id.
      stream: function (a, onLine) {
        if (!a || !DOOR_NAME.test(String(a.connection)) || !DOOR_CALL.test(String(a.call)) || !ID.test(String(a.node))) return function () {};
        var stopped = false, ctl = typeof AbortController === "function" ? new AbortController() : null;
        send("/api/connections/" + encodeURIComponent(a.connection) + "/stream", { method: "POST", credentials: "same-origin",
          cache: "no-store", headers: { "Content-Type": "application/json" }, signal: ctl ? ctl.signal : undefined,
          body: JSON.stringify(a.args && typeof a.args === "object" && !Array.isArray(a.args) ? { call: a.call, node: String(a.node), args: a.args } : { call: a.call, node: String(a.node) }) }).then(function (r) {
          if (!r.ok || !r.body || typeof r.body.getReader !== "function") return;
          var rd = r.body.getReader(), dec = new TextDecoder(), buf = "";
          (function pump() {
            rd.read().then(function (x) {
              if (stopped || x.done) return;
              buf += dec.decode(x.value, { stream: true });
              var cut; while ((cut = buf.indexOf("\n")) >= 0) {
                var t = buf.slice(0, cut); buf = buf.slice(cut + 1);
                try { var j = JSON.parse(t); if (j && "line" in j) onLine(j.line) } catch (e) {}
              }
              pump();
            }, function () {});
          })();
        }, function () {});
        return function () { stopped = true; if (ctl) try { ctl.abort() } catch (e) {} };
      },
      // a recording's bytes, played by the media element itself through the core's bytes door; null when any part is not an id
      media: function (connection, call, node, value) {
        if (!(DOOR_NAME.test(String(connection)) && DOOR_CALL.test(String(call)) && ID.test(String(node)) && DOOR_VALUE.test(String(value)))) return null;
        return "/api/connections/" + [connection, call, node, value].map(function (x) { return encodeURIComponent(String(x)) }).join("/");
      },
      // AN EDIT NEVER REPLACES A NEWER VALUE IN SILENCE. A drawing is this brain, for one drawing of a page: it remembers what that
      // drawing showed, and each of its writes is checked, as it is sent, against the records as they now are. comp: the page,
      // whose rows may be in it already (drawnFrom: a list, a board).
      graphRecords: function (comp) {
        return ((DRAWN && DRAWN.get(comp)) || []).map(function (r) { return { id: r.id } });
      },
      drawnFrom: function (comp, recs) {
        if (DRAWN && comp) DRAWN.set(comp, (recs || []).map(function (r) { return { id: r.id, body: parse(r.body), rev: r.rev } }));
        return comp;
      },
      table: {},             // what the list on screen answers (compose.js): one object, so a drawing's word reaches the page that reads on
      drawing: function (comp) { return drawingOf(comp) },
      projections: {},   // name -> recipe, from the vouched Types this page read (typeOf); a projection is answered from them only
      href: function (key) { return ID.test(String(key)) ? href({ record: String(key) }) : null },
    };
    return brain;
  }

  // ── the page in a browser: the Shell's own frame (sidebar.js mount) draws everything; this only says what to show ────────
  // a pinned page's kept title (sidebar.js keepName) goes with the session: none outlives a sign-out
  function dropNames(win) { try { if (win && win.localStorage) win.localStorage.removeItem("shell.names") } catch (e) {} }
  function start(doc, win) {
    var kept = makeKept(win, scriptsOf(doc));
    var signIn = function () {
      kept.dropAll(); dropNames(win);
      win.location.replace("/api/auth/signin/google?callbackUrl=" + encodeURIComponent(win.location.pathname + win.location.search).replace(/%2F/gi, "/"));
    };
    var first = win.shellEarly || null;   // host.html's early reads
    // and the reads a row under the pointer started (warm, below): one is taken once, while it is under fifteen seconds old
    var warmed = {};
    var early = { take: function (k) {
      var r = first && typeof first.take === "function" ? first.take(k) : null; if (r) return r;
      var w = warmed[k]; delete warmed[k]; return w && Date.now() - w.at < 15000 ? w.p : null;
    }, forget: function () { warmed = {} } };   // something changed, or is about to be written over: nothing read before it counts
    var brain = makeBrain(win.fetch.bind(win), signIn, early, kept);
    var visit0 = brain.visit();   // the page load is a visit
    var json = function (f) {
      var got = early && typeof early.take === "function" ? early.take("file:" + f) : null;
      return (got || win.fetch(FILES + "/" + f, { cache: "no-cache" })).then(function (r) { return r.json() });
    };
    var contractP = json("components.json");
    var wordsP = Promise.all([json("words.json"), json("icons.json")]).then(function (w) { setWords(w[0], w[1]); return w });
    // the entries alone, as soon as the releases are in (sidebar's early), or the whole model if it comes first: a page draws from it,
    // never waiting for the counts and pinned pages
    var earlyOk = null, entriesP = new Promise(function (ok) { earlyOk = ok });
    var modelP = wordsP.then(function () { return sidebar(brain, function (m) { earlyOk(m) }) });
    modelP.then(function (m) { earlyOk(m) }, function () {});
    brain.graphContext = function () { return Promise.all([modelP, owned()]) };
    brain.graphTables = new WeakMap();
    brain.tableLayouts = new WeakMap();
    var modelWas = null; modelP.then(function (m) { modelWas = JSON.stringify(m) }, function () {});
    // a list opened by its address: its first page is read now, beside the sidebar, not after it. A list drawn as a tree is read
    // whole by treeLoad, also now: its records once, so no first page of the plain list goes out beside it
    var first0 = route(win.location.search);
    if (first0.settings && typeof brain.warmConnections === "function") brain.warmConnections();
    var firstT = first0.type && first0.stage !== ALL ? treeLoad(brain, first0.type).then(null, function () { return null }) : null;
    var firstP = !first0.type ? null : firstT ? firstT.then(function (t) {
      if (t) return null;
      if (first0.list) return brain.ofType(first0.type, null, first0.sort, first0.stage, first0.list);
      return boardStart(brain, first0.type, first0.sort, first0.stage).then(function (b) {   // a board: its stages are read; its page is empty here
        return b && b.opn ? { recs: [], cursor: null, flow: b.flow, stage: stageOf(b.flow, first0.stage) } : brain.ofType(first0.type, null, first0.sort, b ? ALL : first0.stage, first0.list);
      });
    }) : brain.ofType(first0.type, null, first0.sort, first0.stage, first0.list);
    if (firstP) firstP.catch(function () {});
    // and its live and planned rows (an Entry's view) beside it: they need only the list's Type, not its first page
    var firstL = first0.type ? leadOf(first0.type) : null;
    if (firstL) firstL.catch(function () {});
    // a record opened by its address: it, and then its Type, are read now, beside the sidebar; byId and byKey keep each answer,
    // so the page takes them when the sidebar is in. Drawing still waits for the sidebar: isDrawable needs its installed Types
    if (first0.record) brain.byId(first0.record).then(function (rec) {
      var b = rec && parse(rec.body);
      if (b && typeof b.kind === "string") { viewWordsOf(brain, b.kind); return brain.byKey("type:" + b.kind) }   // its ViewWords too: read beside the sidebar, not after it
    }).catch(function () {});
    var shown = function (e) { return e.pin === "shown" || e.pin === "pinned" };
    var entryHref = function (e) {
      if (e.pin === "fixed" && e.list === "settings") return href({ settings: true });
      var ll = listLink(e); if (ll) return ll;   // a pinned record that opens as a list: its rows, never its definition
      return e.pin === "pinned" && e.id ? href({ record: e.id }) : e.pin === "shown" && e.kind ? href({ type: e.kind, stage: e.stage }) : null;
    };
    // a workspace's own top (its group's shell.top, sidebar.js frameOf): where a visit goes first and where a
    // lost link points, its first item; none: the first list, as for everyone else
    var topOf = function (m) { return m && m.frame && m.frame.top || null };
    var homeOf = function (m) {
      var t = topOf(m); if (t) return t[0] ? { pin: "shown", kind: t[0].t, stage: t[0].st, label: t[0].label } : null;
      return m.entries.filter(function (x) { return x.pin === "shown" && x.kind })[0];
    };
    // where a workspace lands: its top's first item; else the first list under its first primitive drawn (its prims, in the Shell's
    // order); else its first list. No workspace: null
    var wsHome = function (m) {
      if (!m || !m.frame) return null;
      if (topOf(m)) return homeOf(m);
      var shown = m.entries.filter(function (x) { return x.pin === "shown" && x.kind }), pr = m.frame.prims;
      if (Array.isArray(pr)) for (var i = 0; i < pr.length; i++) { var e = shown.filter(function (x) { return x.under === pr[i] })[0]; if (e) return e }
      return shown[0] || null;
    };
    // the package a workspace switched off that owns this Type, or null (sidebar.js off_types)
    var offOf = function (m, kind) { var o = m && m.frame && m.frame.off_types; return o && typeof kind === "string" && Object.keys(o).indexOf(kind) >= 0 ? String(o[kind]) : null };
    // its one calm line, in place of a page of that package
    var offPage = function (pk) {
      var line = String((shellWords().SENTENCES || {}).package_off || "").split("{package}").join(pk);
      return { line: line, comp: { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: line }, kids: [] } } };
    };
    // a list's entry as the workspace's top names it (its label, the group's own when it gives one): the item of that
    // Type and stage, else the Type's only item; none: the entry as it is
    var asTop = function (m, e, stage) {
      var t = topOf(m), xs = e && t ? t.filter(function (x) { return x.t === e.kind }) : [];
      var x = xs.filter(function (y) { return (y.st || null) === (stage || null) })[0] || (xs.length === 1 ? xs[0] : null);
      return x && x.label && x.label !== e.label ? Object.assign({}, e, { label: x.label }) : e;
    };
    // the theme before the first draw: the browser's copy of the viewer's last choice; the stored fact replaces it once read
    var THEME_COPY = "shell.theme";
    try { applyTheme(doc, win.localStorage.getItem(THEME_COPY) || "system") } catch (e) { applyTheme(doc, "system") }
    function keepCopy(t) { try { win.localStorage.setItem(THEME_COPY, t) } catch (e) {} }
    // the packages the viewer's workspace switched off (sidebar.js packagesOn): their contributions are left out of other pages.
    // The early entries say it, so a Type read waits on no counts or pins; no workspace: none
    var offP = Promise.race([entriesP, modelP]).then(function (m) { return (m && m.frame && m.frame.off) || [] }, function () { return [] });
    brain.packagesOff = function () { return offP };
    // the Types the installed packages declare (the sidebar's read of every release), or null where it could not be read
    brain.installedKinds = function () { return modelP.then(function (m) { return m && Array.isArray(m.types) && m.types_whole === true ? m.types : null }, function () { return null }) };
    // the boxes packages add to the home (homeBoxesOf), for the home page alone
    brain.homeBoxes = function () {
      return Promise.all([contributionsOf(brain), modelP.then(function (m) { return m && m.reach }, function () { return null })])
        .then(function (y) { return homeBoxesOf(y[0], y[1]) }, function () { return [] });
    };
    // a branded workspace's name in the tab where host.html says Vexa (its group's shell.brand), until a page names itself; a page
    // that does keeps its own title. No workspace: the tab as host.html has it
    // The last one this address showed is put in the tab at once (localStorage, per host and path) and left once the model says
    // there is none
    var TITLE0 = win.document.title, titleKey = "shell:brand:" + String(win.location && win.location.host || "") + String(win.location && win.location.pathname || "");
    var store = function () { try { return win.localStorage || null } catch (e) { return null } }, early = null;
    try { var st0 = store(); early = st0 ? st0.getItem(titleKey) : null } catch (e) { early = null }
    if (typeof early === "string" && early.trim()) win.document.title = early.trim().slice(0, 80); else early = null;
    Promise.race([entriesP, modelP]).then(function (m) {
      var b = m && m.frame && m.frame.brand, now = win.document.title, st = store();
      if (b && b.name) { if (now === TITLE0 || now === early) win.document.title = b.name; try { if (st) st.setItem(titleKey, b.name) } catch (e) {} }
      else if (early) { if (now === early) win.document.title = TITLE0; try { if (st) st.removeItem(titleKey) } catch (e) {} }
    }, function () {});

    // what Types the installed packages own, and whose substrate facts count (drawable.js): the Types the sidebar's own read of
    // every installed release found (sidebar.js sidebar() types), so no release is read twice in a page load
    function owned() {
      // the Types alone: the early model has them (the releases'), so a record page never waits for the counts and pinned pages
      return Promise.all([Promise.race([entriesP, modelP]), brain.operator()]).then(function (x) {
        return { owned: new Set(x[0].types || []), installers: new Set([String(x[1])]) };
      });
    }
    // whose substrate facts count: the operator's (pkg/install.py writes them)
    function installers() { return brain.operator().then(function (op) { return new Set([String(op)]) }) }
    // a list's live rows and its planned rows still ahead (an Entry's view live and upcoming), read from its Type alone, so they
    // go out beside the list's own first page instead of after it: [live, planned], or null when the view has no live rows
    function leadOf(kind) {
      return typeOf(kind).then(function (t) {
        var lv = t && isPlain(t.list_view) && isPlain(t.list_view.live) ? t.list_view.live : null;
        if (!lv || typeof lv.field !== "string" || !Array.isArray(lv.among)) return null;
        var up = isPlain(t.list_view.upcoming) ? t.list_view.upcoming : null;
        var still = function (rs) { return rs.filter(function (x) { return liveIn(lv, isPlain(x.body) ? x.body : parse(x.body)) }) };   // gone quiet: not led, in its place in the list
        return Promise.all([brain.liveOf(kind, lv.field, lv.among, lv).then(still), up ? brain.nextOf(kind, up) : Promise.resolve([])]);
      }, function () { return null });
    }
    function typeOf(kind) { return typeRead(brain, kind) }
    return Promise.all([contractP, wordsP]).then(function (x) {   // the frame draws now; the sidebar when its reads arrive
      var contract = x[0], model = null, MISSING = shellWords().MISSING;
      // a primitive's parts: a list folded under one of the sidebar's primitives is titled by it, and a switch under the title holds
      // the lists in sight under it, as the sidebar's fold lists them (no name chosen here)
      var partsFor = function (e) {   // the lists of e's primitive, e among them; none for a page out of their sight, which keeps its own title
        if (!model || !e || topOf(model) || typeof e.under !== "string" || !has(shellWords().LABELS["prim_" + e.under])) return [];   // a workspace's top is the switch: none under a title
        var ms = shellFrame.partsIn(model.entries, e.under), on = ms.filter(function (x) { return x === e || (x.kind && x.kind === e.kind && x.list === e.list) })[0];
        return on ? ms.map(function (x) { var o = { label: x.label, href: entryHref(x) }; if (x === on) o.on = "on"; return o }).filter(function (o) { return typeof o.href === "string" && o.href }) : [];
      };
      var partsOf = function (e, pg) {
        var ps = partsFor(e); if (ps.length < 2 || !pg || !pg.page || !pg.page.p) return pg;
        pg.page.p.parts = ps; pg.page.p.title = shellWords().LABELS["prim_" + e.under];
        return pg;
      };
      // the browser's tab says both words the page does: the list's name, then its primitive's
      var titleOf = function (e) { var w = partsFor(e).length > 1 ? shellWords().LABELS["prim_" + e.under] : null; return w && w !== e.label ? e.label + " \u00b7 " + w : e.label };
      var EMPTY = { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: MISSING }, kids: [] } };
      var root = doc.getElementById("app");
      var modelFull = false;
      modelP.then(function (m) { model = m; modelFull = true; keepCopy(m.theme) });
      var frame = shellFrame.mount(doc, root, { brain: brain, contract: contract, model: modelP, href: entryHref, words: x[1][0], icons: x[1][1],
                                                write: function (ops) {
                                                  var last = ops[ops.length - 1], t = last.body && last.body.kind === "theme" ? last.body.theme : null;
                                                  return brain.write(ops).then(function (j) { if (t) keepCopy(t); return j });   // a theme press is kept for the next load
                                                },
                                                signOut: function () {   // the core's sign-out (same-site POST), then back to sign-in
                                                  kept.dropAll(); dropNames(win);
                                                  try { sessionStorage.removeItem("brain.token") } catch (e) {}
                                                  return fetch("/api/auth/signout", { method: "POST", credentials: "same-origin" }).then(function (r) {
                                                    if (!r.ok) throw new Error(String(r.status));
                                                    win.location.href = HERE;   // signed out, the panel goes to sign-in
                                                  });
                                                },
                                                // the core's test door (sidebar.js testPress): its POSTs, then the address it lands on, loaded as
                                                // another user's: nothing this tab kept of the one before goes with it
                                                testDoor: brain.testStep,
                                                // the core's account door (sidebar.js accountAsk): the viewer's own Delete, the operator's test marks
                                                accountDoor: brain.account,
                                                go: function (to) {
                                                  kept.dropAll(); dropNames(win);
                                                  try { sessionStorage.removeItem("brain.token") } catch (e) {}
                                                  win.location.href = to;
                                                },
                                                newer: function () { kept.wrote(); brain.fresh(); if (peekedId) peek(peekedId, doc.querySelector("tr.shell-grid-on")); show(route(win.location.search), true) },   // “keep what is there”: the page, and the panel, as they now are
                                                recordHref: function (k) { return href({ record: String(k) }) },
                                                crumbFor: function (kind) { return kind ? crumbOf(entryFor(kind)) : null },
                                                pinned: function () { refreshMenu(brain.visit()); return modelP },   // a pin or unpin press: the sidebar, read again
                                                pinList: pinListWith(brain) });   // a pin or unpin press: the sidebar, read again
      brain.brandArg = frame && typeof frame.brandArg === "function" ? frame.brandArg : null;   // the connection door's name for {brand}
      frame.wait();   // the page's bars at once: the sidebar's reads (every installed release) take a second or two, and nothing waits blank for them
      function entryFor(kind) { return model.entries.filter(function (e) { return e.pin === "shown" && e.kind === kind })[0] }
      function crumbOf(e) { return e ? { label: e.label, href: entryHref(e), active: entryKey(e), ref: e.list || e.kind || null } : null }
      // a record's crumb carries what its record says of its sources (stale, stale_detail: worked out by the package that keeps it), for the bar's Update
      function recCrumb(z) { var c = crumbOf(entryFor(z.kind)); return Object.assign(c || {}, { kind: z.kind, stale: z.stale, stale_detail: z.stale_detail }) }
      // a page needs the sidebar's entries: the early ones until the whole model is in (never put back over the whole one)
      function show(r, quiet) {
        var p = modelFull ? modelP : Promise.race([entriesP, modelP]);
        return p.then(function (m) { if (!(m && m.early) || !modelFull) model = m; return showNow(r, quiet) });
      }
      // a visit: the page as it was last read, at once; then, when the live reads are in and say something else, drawn once more in
      // place (no bars, no jump). Not while someone types in it, or a dialog is open: then as soon as they are done.
      var pageV = visit0;
      // the panel says where it is on the viewer's Pins, and opens what their chat asks it to show (presence.js)
      var pres = null;
      function presence() {
        var P = win.shellPresence; if (pres || !P || typeof P.start !== "function") return pres;
        pres = P.start({ doc: doc, win: win, brain: brain,
          preview: function (proposal, author) {
            var table = brain.openTable;
            if (table) table.preview(proposal, author);
          },
          pins: function () { return model && typeof model.pins === "string" ? model.pins : null },
          where: function () {
            var c = doc.querySelector(".shell-app-content"), h = c && c.querySelector("h1"), vh = win.innerHeight || 0, view = [];
            if (c) Array.prototype.forEach.call(c.querySelectorAll("[data-record], a[href*='o=']"), function (e) {
              if (view.length >= 20 || !e.getBoundingClientRect) return;
              var b = e.getBoundingClientRect(); if (b.bottom < 0 || b.top > vh || (!b.width && !b.height)) return;
              var m = /(?:^|[?&])o=([0-9a-f-]{36})/i.exec(e.getAttribute("href") || ""), i = e.getAttribute("data-record") || (m && m[1]);
              if (i && view.indexOf(i.toLowerCase()) < 0) view.push(i.toLowerCase());
            });
            var current = route(win.location.search);
            return { search: win.location.search, record: current.record || null, overview: current.overview, title: h ? h.textContent : doc.title, view: view,
                     table: brain.openTable && brain.openTable.context() };
          },
          go: function (rid) { win.history.pushState(null, "", href({ record: rid })); return open(route(win.location.search)) } });
        brain.tableChanged = function () { pres.seen() };
        return pres;
      }
      function open(r, v) {
        v = pageV = v || brain.visit();
        var out = show(r);
        out.then(function () { modelP.then(function () { var p = presence(); if (p) p.seen() }) }, function () {});
        out.then(function () { return new Promise(function (ok) { win.setTimeout(ok, 150) }) }, function () {}).then(function () { return brain.settled(v) }).then(function (changed) {
          if (!changed) return;
          if (v === visit0) refreshMenu(v);
          if (pageV === v) idle(function () { if (pageV === v) { if (v !== visit0) brain.again(v); show(route(win.location.search), true) } });
        }).catch(function () {});
        return out;
      }
      function refreshMenu(v) {   // the sidebar too was the kept one: its reads, as they now are
        brain.again(v);
        var now = sidebar(brain).catch(function () { return null });
        entriesP = modelP = now.then(function (m) {   // the early entries too: a page drawn again asks what is owned of these (a kind installed since the kept copy)
          if (!m) return model;
          if (JSON.stringify(m) !== modelWas && frame.menu) { modelWas = JSON.stringify(m); frame.menu(m) }
          return m;
        });
      }
      function busy() {
        var a = doc.activeElement, page = doc.querySelector(".shell-app-content");
        return !!(doc.querySelector(".shell-panel") || (a && page && page.contains(a) && a.matches && a.matches("input, textarea, select, [contenteditable]")));
      }
      function idle(fn) { if (!busy()) return fn(); win.setTimeout(function () { idle(fn) }, 1000) }
      // endless scroll: while a list's last row is near the screen and the brain has a next page, read it and add its rows
      var listTurn = 0, listOf = null, watcher = null, joinedWas = null;   // listOf: the read the list on screen was last drawn from
      function more(kind, cursor, rowsOf, mine, sort, stage, refs, join, list) {
        if (watcher) { watcher.disconnect(); watcher = null }
        var tb = doc.querySelector(".shell-app-content table.shell-grid tbody");
        var ul = tb || doc.querySelector(".shell-app-content ul.shell-refs");
        if (!cursor || !ul || !ul.firstElementChild || !win.IntersectionObserver) return;
        // the row copied for later pages: a plain one, never a group label, a live or a planned row
        var model0 = Array.prototype.filter.call(ul.children, function (x) { return !/shell-grid-(group|heads|live|none)/.test(x.className) && !x.querySelector(".shell-switch") })[0];
        if (!model0) return;
        var end = doc.createElement("div"), had = {};
        end.className = "shell-list-end"; end.style.height = "1px";
        var after = tb ? tb.parentNode.parentNode : ul;   // a table's rows: the marker goes after its box
        // a list card (TablePage): the marker is the “Loading more” foot, two skeleton rows shaped as its first row (an avatar's
        // round or square, none without one), the dots and the Shell's words, in the card for as long as there is a next page
        if (tb && /shell-grid-peek/.test(tb.parentNode.className || "")) {
          var cmp = typeof shellCompose !== "undefined" ? shellCompose : require("./compose.js");
          end = cmp.moreFoot(doc, model0);
        }
        if (/shell-list-card/.test(after.className || "")) after.appendChild(end);   // the card is the table's box: its foot goes inside it
        else after.parentNode.insertBefore(end, after.nextSibling);
        var addRow = function (it) {   // a table row: the first row's copy, each cell's text the record's own (compose.js table)
          var tr = model0.cloneNode(true);
          tr.classList.remove("shell-grid-on"); if (tr.hasAttribute("data-record")) tr.setAttribute("data-record", String(it.key));
          Array.prototype.forEach.call(tr.children, function (td, i) {
            var k = td.getAttribute("data-key"), v = it[k];
            if (i === 0) {
              var a = td.querySelector(".shell-cell-ref"), h = brain.href(it.key), sp = a && a.lastElementChild;
              if (a) { if (h) a.setAttribute("href", h); else a.removeAttribute("href") }
              var W0 = typeof shellWhen !== "undefined" ? shellWhen : null;   // a time reads as compose.js draws it
              if (sp) sp.textContent = has(v) ? (W0 && typeof v === "string" && W0.parse(v) ? W0.full(v) : String(v)) : MISSING;
              var av = td.querySelector(".shell-avatar-x");   // the copied row's face is not this record's: its own photo, else its initials
              if (av) {
                while (av.firstChild) av.removeChild(av.firstChild);
                var nm0 = has(v) ? String(isPlain(v) ? v.name : v) : "", pu = String(it.shell_img || "").trim();
                if (/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(pu)) pu = "/v1/bytes/" + pu;
                var ini = function () { var w = nm0.replace(/\([^)]*\)|\[[^\]]*\]/g, " ").split(/\s+/).map(function (x) { return x.replace(/^[^\p{L}\p{N}]+/u, "") }).filter(Boolean); av.textContent = ((w[0] ? w[0].charAt(0) : "") + (w.length > 1 ? w[w.length - 1].charAt(0) : "")).toUpperCase() };
                if (/^https:\/\/\S{3,500}$/.test(pu) || /^\/v1\/bytes\/[0-9a-f-]{36}$/.test(pu)) { var im = av.appendChild(doc.createElement("img")); im.alt = nm0; im.referrerPolicy = "no-referrer"; im.loading = "lazy"; im.addEventListener("error", function () { im.remove(); ini() }); im.src = pu }
                else ini();
              }
              var sub = td.querySelector(".shell-cell-sub");   // the copied row's platform and code are not this record's
              if (!sub && has(it.shell_sub)) { sub = doc.createElement("span"); sub.className = "shell-cell-sub"; td.appendChild(sub) }   // the copied row had none
              if (sub) { if (has(it.shell_sub)) sub.textContent = String(it.shell_sub); else sub.parentNode.removeChild(sub) }
              return;
            }
            if (td.getAttribute("data-as") === "people") { while (td.firstChild) td.removeChild(td.firstChild); return }   // the copy's avatars are another call's
            var tx = td.querySelector(".shell-cell-text") || td, W = typeof shellWhen !== "undefined" ? shellWhen : null;
            var dayOnly = td.getAttribute("data-as") === "text" && /shell-grid-peek/.test(tb.parentNode.className || "");   // as compose.js: a list card's text time reads as its day
            var as = td.getAttribute("data-as");
            if (Array.isArray(v) && v.every(isPlain) || isPlain(v)) {   // linked records (a person's Company): their names, each a link, as compose.js draws them
              var os = Array.isArray(v) ? v : [v];
              while (td.firstChild) td.removeChild(td.firstChild); td.removeAttribute("title");
              os.slice(0, 2).forEach(function (o, j) {
                if (j) td.appendChild(doc.createTextNode(", "));
                var h2 = o.key && brain.href(o.key), a2 = td.appendChild(doc.createElement(h2 ? "a" : "span"));
                a2.className = "shell-cell-link"; if (h2) a2.setAttribute("href", h2); a2.textContent = String(o.name || "");
              });
              if (os.length > 2) { var mo = td.appendChild(doc.createElement("span")); mo.className = "shell-cell-more"; mo.textContent = " +" + (os.length - 2) }
              return;
            }
            if (it.shell_tone && it.shell_tone_on === k && has(v) || as === "chip" && has(v)) {   // a badge or a chip, drawn as the first page draws it
              while (td.firstChild) td.removeChild(td.firstChild); td.removeAttribute("title");
              if (it.shell_tone && it.shell_tone_on === k) {
                var bx0 = td.appendChild(doc.createElement("div")), bd0 = bx0.appendChild(doc.createElement("span"));
                bx0.className = "shell-badge-box"; bd0.className = "shell-badge shell-badge-" + it.shell_tone; bd0.textContent = String(v);
              } else {   // the same value's chip already drawn in this column (its tint), else a plain chip
                var same = Array.prototype.filter.call(tb.querySelectorAll('td[data-key="' + k + '"] .shell-chip'), function (c) { return c.textContent === String(v) })[0];
                var ch0 = same ? same.cloneNode(true) : doc.createElement("span");
                if (!same) { ch0.className = "shell-chip"; ch0.textContent = String(v) }
                td.appendChild(ch0);
              }
              return;
            }
            tx.textContent = has(v) ? (W && typeof v === "string" && W.parse(v) ? (dayOnly ? W.day(v) : W.full(v)) : String(v)) : "";
            if (tx.setAttribute) { if (has(v)) tx.setAttribute("title", String(v)); else tx.removeAttribute("title") }
          });
          ul.appendChild(tr);
          var rc = isPlain(refs) ? refs : {};   // a cell naming a record: a link to it, as compose.js draws it
          Object.keys(rc).forEach(function (k) {
            if (!has(it[k])) return;
            Promise.resolve(brain.named(rc[k], String(it[k]))).then(function (id) {
              var td = Array.prototype.filter.call(tr.children, function (x) { return x.getAttribute("data-key") === k })[0], at = td && (td.querySelector(".shell-cell-text") || td), h = id && brain.href(id);
              if (!at || !h || at.textContent !== String(it[k])) return;
              var a = doc.createElement("a"); a.className = "shell-cell-link"; a.setAttribute("href", h); a.textContent = String(it[k]); at.textContent = ""; at.appendChild(a);
            }, function () {});
          });
        };
        var add = tb ? addRow : function (it) {
          var li = model0.cloneNode(true), a = li.querySelector(".shell-ref"), h = brain.href(it.key);
          if (h) a.setAttribute("href", h); else a.removeAttribute("href");
          var mk = li.querySelector(".shell-ref-mark");
          if (mk) { if (it.name) mk.setAttribute("data-initial", String(it.name).trim().charAt(0).toUpperCase()); else mk.removeAttribute("data-initial") }
          var nm = li.querySelector(".shell-ref-name"); if (nm) nm.textContent = it.name || MISSING;
          var sb = li.querySelector(".shell-ref-sub"), tx = li.querySelector(".shell-ref-text");
          if (it.sub) { if (!sb && tx) { sb = doc.createElement("span"); sb.className = "shell-ref-sub"; tx.appendChild(sb) } if (sb) sb.textContent = it.sub }
          else if (sb) sb.parentNode.removeChild(sb);
          ul.appendChild(li);
        };
        var say = function (what) {   // the foot: the dots, or why the next rows are not here
          var was = end.querySelector(".shell-more-fail"); if (was) end.removeChild(was);
          end.classList.toggle("shell-more-failed", !!what); end.setAttribute("aria-busy", what ? "false" : "true");
          if (!what) return;
          var box = doc.createElement("div"), tx = doc.createElement("span"), W = shellWords();
          box.className = "shell-more-fail"; box.setAttribute("role", "status"); tx.textContent = W.SENTENCES[what === "denied" ? "more_denied" : "more_failed"]; box.appendChild(tx);
          if (what !== "denied") {
            var b = doc.createElement("button"); b.type = "button"; b.className = "shell-setting-act"; b.textContent = W.LABELS.try_again;
            b.addEventListener("click", function () { pg0.press() }); box.appendChild(b);
          }
          end.appendChild(box);
        };
        // over once another list's pager took its place or its foot left the page; never by the turn alone, which a quiet redraw
        // that changes nothing raises and puts back while a page is being read
        var w0 = watcher = new win.IntersectionObserver(function (seen) {
          if ((tb && typeof brain.table.searching === "function" && brain.table.searching()) || !seen.some(function (x) { return x.isIntersecting })) return;
          pg0.next();
        }, { rootMargin: "800px 0px" });
        var look = function () { if (watcher === w0) { w0.unobserve(end); w0.observe(end) } };   // still in view after adding: the next page too
        var pg0 = pager({ cursor: cursor, dead: function () { return watcher !== w0 || !end.isConnected }, fresh: function () { brain.fresh() }, say: say, look: look,
          read: function (c) { return brain.ofType(kind, c, sort, stage, list).then(function (pg) { return join && c ? join(pg.recs).then(function () { return pg }) : pg }) },
          rows: function (pg) {
            var its = rowsOf(pg.recs).filter(function (it) { return it.shell_next !== "on" && it.shell_later !== "on" && it.shell_live !== "on" && !had[it.key] && (had[it.key] = true) });   // those lead the table already, or wait
            if (!(tb && typeof brain.table.rows === "function" && brain.table.rows(its))) its.forEach(add);
            return its.length;
          },
          done: function () { w0.disconnect(); watcher = null; end.parentNode && end.parentNode.removeChild(end) },
          wait: function (fn, ms) { var t = setTimeout(fn, ms); return function () { clearTimeout(t) } } });
        w0.observe(end);
        brain.table.again = look;   // a search was cleared: the list reads on
      }
      // one record's own page, as its Type draws it; null when it is not the viewer's to see drawn
      function recordPage(id) {
        return Promise.all([brain.byId(id).then(function (rec) { var k = rec && parse(rec.body); if (k && typeof k.kind === "string") viewWordsOf(brain, k.kind); return rec }).then(function (rec) { return brain.drawnFor(rec).then(function (t) { return t ? brain.byId(t.id) : rec }) }), owned()]).then(function (y) {   // a lender whose drawn record came opens that one
          var rec = y[0], body = rec && parse(rec.body);
          if (!body || !isDrawable({ body: body, facts: rec.facts }, y[1].owned, y[1].installers)) return null;
          return typeOf(body.kind).then(function (type) {
            var same = sameOf(type && type.list_view, body.kind);   // a drawn record with no name of its own is named as its lender is
            if (isDrawn(same, body) && !nameOf(body, type)) return brain.twin(rec).then(function (t) { return draw(t ? lent(same, body, parse(t.body)) : body) });
            return draw(body);
            function draw(b0) {
            var title = nameOf(b0, type) || untitledOf(type && type.list_view, body) || MISSING;
            var comp0 = type && type.composition ? withWords(type.composition, type, body, rec) : type ? fieldsPage(type, body, title) : EMPTY;
            var unfit = type && type.composition ? unfitOf(comp0, contract) : [];
            if (unfit.length) {
              if (typeof console !== "undefined") console.warn("shell: the page of a " + body.kind + " does not fit the contract, so its fields are shown:", unfit.join("; "));
              comp0 = fieldsPage(type, body, title, (shellWords().SENTENCES || {}).page_unfit);
            }
            return viewWordsOf(brain, body.kind).then(function (vw) { return withViewWords(comp0, vw, rec, body, brain) }).catch(function () { return comp0 }).then(function (comp) {
              return Promise.resolve().then(function () { return withStale(comp, rec, type, brain) }).catch(function () { return comp })   // never blocks the page
                .then(function (c0) { return withUp(c0 || comp, rec, body.kind, brain).catch(function () { return c0 || comp }) })
                .then(function (c) { return { page: c || comp, id: rec.id, kind: body.kind, title: title, stale: body.stale, stale_detail: body.stale_detail } });
            });
            }
          });
        });
      }
      // the side panel: a row of a list, or a record it links, opens beside the list, which stays. Too narrow for two, it opens its
      // page instead.
      var peekTurn = 0, peekedId = null;
      function unpeek() { ++peekTurn; peekedId = null; if (frame.unpeek) frame.unpeek(); marked(null) }
      function marked(tr) { Array.prototype.forEach.call(doc.querySelectorAll("tr.shell-grid-on"), function (x) { x.classList.remove("shell-grid-on") }); if (tr) tr.classList.add("shell-grid-on") }
      brain.graphRecord = function (id) {
        return recordPage(id).then(function (z) {
          return z && offOf(model, z.kind) ? offPage(offOf(model, z.kind)).comp : z ? noDrawers(z.page) : EMPTY;
        });
      };
      function peek(id, tr) {
        var mine = ++peekTurn; marked(tr); peekedId = id;
        var v = brain.visit();   // what it last said at once, then as it is now
        var draw = function () { return brain.graphRecord(id).then(function (page) { if (mine === peekTurn) return frame.peek(page, id, href({ record: id }), unpeek) }) };
        frame.peek(null, id, href({ record: id }), unpeek);
        draw().then(function () { return brain.settled(v) }).then(function (changed) {
          if (changed && mine === peekTurn) idlePeek(function () { if (mine === peekTurn) { brain.again(v); draw().catch(function () {}) } });
        }, function () { if (mine === peekTurn) unpeek() });
      }
      function idlePeek(fn) {
        var a = doc.activeElement; if (!doc.querySelector(".shell-panel") && !(a && a.closest && a.closest(".shell-peek") && a.matches("input, textarea, select, [contenteditable]"))) return fn();
        win.setTimeout(function () { idlePeek(fn) }, 1000);
      }
      // a row the pointer rests on, or the keyboard reaches: its record and what its page is made of are read now, two or three small
      // reads, so a press finds them on their way
      var warmBrain = makeBrain(function (u, o) {
        var k = u.replace(/^\/v1/, ""), q = win.fetch(u, o).then(function (r) { return { mine: r, spare: r.clone() } });
        warmed[k] = { at: Date.now(), p: q.then(function (x) { return x.spare }) };
        warmed[k].p.catch(function () { delete warmed[k] });
        return q.then(function (x) { return x.mine });
      }, function () {}, null);
      warmBrain.projections = brain.projections;
      var warmT = null, warmOf = null, warmAt = {};
      function warm(id) {
        if (warmAt[id] && Date.now() - warmAt[id] < 15000) return;
        warmAt[id] = Date.now();
        warmBrain.fresh();
        warmBrain.byId(id).then(function (rec) {
          var b = rec && parse(rec.body); if (!b || !TYPE.test(String(b.kind))) return;
          return typeOf(b.kind).then(function (t) {
            var rs = (t && t.composition && t.composition.reads) || {};
            Object.keys(rs).forEach(function (n) {
              var a = rs[n] && rs[n].args; if (rs[n].call !== "projection" || "pick" in rs[n] || !a || !a.params || !isPlain(a.params.key) || a.params.key.subject !== true) return;
              warmBrain.ask("projection", { name: a.name, params: { key: id } }).catch(function () {});
            });
          });
        }).catch(function () {});
      }
      function over(ev) {   // a list's row, or any link to a record
        var t = ev.target, a = t && t.closest ? t.closest("main.shell-app-content a[href], .shell-dock a[href]") : null, tr = t && t.closest ? t.closest("table.shell-grid-peek tr[data-record]") : null;
        var id = a ? route(new URL(a.getAttribute("href"), win.location.href).search).record || null : tr ? tr.getAttribute("data-record") : null;
        if (id === warmOf) return;
        warmOf = id; if (warmT) { win.clearTimeout(warmT); warmT = null }
        if (id && ID.test(id)) warmT = win.setTimeout(function () { warm(id) }, 90);
      }
      doc.addEventListener("mouseover", over); doc.addEventListener("focusin", over);
      // what a press opens in the panel: the record a link goes to, on any page or in the panel itself, or the row
      // of a list. Not the menu, the crumbs, “Full page”, a link to a moment of a call, or the page's own record
      function peekOf(ev) {
        var t = ev.target; if (!t || !t.closest || ev.defaultPrevented || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey || ev.button || (win.innerWidth || 0) < 760) return null;
        var a = t.closest("a[href]"), tr = t.closest("tr[data-record]");
        if (a) {
          if (!t.closest("main.shell-app-content, .shell-dock") || t.closest(".shell-peek-full, .shell-crumbs, nav")) return null;
          if (win.document.body && win.document.body.getAttribute("data-shell-home") === "on") return null;   // a home is no list: its cards open the record's own page (a space, not a panel over a squeezed list)
          var u = new URL(a.getAttribute("href"), win.location.href), id = route(u.search).record;
          if (!id || a.target || u.origin !== win.location.origin || u.pathname !== HERE || /[?&]at=/.test(u.search) || id === route(win.location.search).record) return null;
          return { id: id, tr: tr };
        }
        if (!tr || !t.closest("table.shell-grid-peek tbody") || t.closest("button,input,select,label")) return null;
        return { id: tr.getAttribute("data-record"), tr: tr };
      }
      // each visit takes a turn; a page draws only while it is still the newest visit, so a slow one never draws over the next
      var pageTurn = 0;
      var placeOf = null;   // the page a drawer was opened on: leaving it closes the drawer
      var sentLooks = [];   // the looks still to come after a command above a list went through
      var listWas = null;   // the list drawn last: {place, js, turn}; a quiet redraw that says the same draws nothing
      function showNow(r, quiet) {
        if (!quiet) { var sd = doc.querySelector(".shell-start-dialog"); if (sd) sd.remove() }   // another page: its dialog goes
        var turn = ++pageTurn, current = function () { return turn === pageTurn };
        if (win.document.body && typeof win.document.body.removeAttribute === "function") win.document.body.removeAttribute("data-shell-home");
        brain.onSent = null;   // the list's own (drawList sets it): no other page is read again for it
        var place = r.overview ? href(r) : r.activity ? "activity" : r.lost ? "lost" : r.guess ? "o:" + r.guess : r.settings ? "settings" : r.start ? "start" : r.use ? "use" : r.dev ? "dev" : r.onboard ? "onboard" : r.selfhost ? "selfhost" : r.join ? "join" : r.record ? "o:" + r.record : "t:" + String(r.type || "") + ":" + String(r.stage || "") + (r.list ? ":" + r.list : "");
        if (placeOf !== null && place !== placeOf && win.document && typeof win.document.dispatchEvent === "function" && typeof win.CustomEvent === "function") {
          try { win.document.dispatchEvent(new win.CustomEvent("shell-leave")) } catch (e) {}
          unpeek();
        }
        if (place !== placeOf && frame && typeof frame.wait === "function") frame.wait();   // a new page: its bars at once, never a blank area while it is read
        if (place !== placeOf) listWas = null;
        placeOf = place;
        if (r.settings) {
          var s = model.entries.filter(function (e) { return e.pin === "fixed" && e.list === "settings" })[0];
          win.document.title = s.label;
          return !current() ? null : frame.settings({ label: s.label, href: entryHref(s), active: entryKey(s) });
        }
        if (r.use) { win.document.title = (shellWords().SENTENCES || {}).w_use_title; return !current() ? null : frame.use({}) }
        if (r.selfhost) { win.document.title = (shellWords().SENTENCES || {}).w_selfhost_title; return !current() ? null : frame.selfhost() }
        if (r.overview) {
          var title = shellWords().LABELS["overview_" + r.overview];
          win.document.title = title;
          return !current() ? null : frame.show({ v: "composition.v1", reads: {}, page: {
            c: "frame", p: { title: title, solo: "on" }, kids: [] } }, null, {
              label: title, href: href(r), active: "Shell:" + r.overview, overview: r.overview }, quiet);
        }
        if (r.activity) {
          win.document.title = shellWords().LABELS.activity;
          return Promise.all([modelP, owned()]).then(function (x) {
            if (!current()) return;
            return frame.activity(x[0], x[1], quiet);
          });
        }
        if (r.onboard) { win.document.title = (shellWords().SENTENCES || {}).onboard_title; return !current() ? null : frame.onboard() }
        if (r.dev) { win.document.title = (shellWords().SENTENCES || {}).w_dev_title; return !current() ? null : frame.dev({}) }
        if (r.start) {
          win.document.title = shellWords().LABELS.set_up;
          var startList = model.entries.filter(function (e) { return e.pin === "shown" && e.kind })[0];
          var oP = !startList ? Promise.resolve({}) : Promise.all([typeOf(startList.kind), brain.ofType(startList.kind, null, null, null)]).then(function (y) {
            var recs = (y[1] && y[1].recs) || [];
            return { meetings: href({ type: startList.kind }), label: startList.label, command: y[0] && isPlain(y[0].list_command) ? y[0].list_command : null,
                     met: recs.some(function (rec) { return (parse(rec.body) || {}).status === "completed" }) };   // a first call done: one the bot finished
          }, function () { return { meetings: href({ type: startList.kind }), label: startList.label } });
          return oP.then(function (o) { return !current() ? null : frame.start(o) });   // its last press: back to the first list
        }
        function lost() {   // a link that opens nothing says so, with the way home: never another page in its place
          var Lw = shellWords().LABELS, e0 = homeOf(model);
          win.document.title = Lw.nothing_here;
          return frame.show({ v: "composition.v1", reads: {}, page: { c: "frame", p: { title: Lw.nothing_here, lede: (shellWords().SENTENCES || {}).no_link },
            kids: e0 ? [{ c: "section", p: { look: "plain", title: "", more: Lw.go_to + " " + e0.label, more_href: HERE }, kids: [] }] : [] } }, null, null);   // the way home alone: no heading over an empty block
        }
        if (r.lost) return lost();
        if (r.join) {   // the guest's Join page: reads only their own sign-in, writes nothing (ui/share.js drawJoin)
          var jw = (typeof module !== "undefined" ? require("./share.js") : { drawJoin: drawJoin, shareWords: shareWords });
          win.document.title = jw.shareWords("").join_title;
          return !current() ? null : Promise.resolve(frame.show({ v: "composition.v1", reads: {}, page: { c: "frame", p: { title: jw.shareWords("").join_title }, kids: [] } }, null, null)).then(function () {
            var main = win.document.querySelector(".shell-frame") || win.document.querySelector("main"); if (main && current()) jw.drawJoin(win.document, brain, r.join.s, r.join.c, main) });
        }
        if (r.guess) {   // an id in a link of another shape: its record, at its own address, when there is one
          return recordPage(r.guess).then(function (z) {
            if (!current()) return null;
            if (!z) return lost();
            if (offOf(model, z.kind)) return switchedOff(offOf(model, z.kind));
            win.history.replaceState(null, "", href({ record: r.guess }));
            win.document.title = z.title;
            return Promise.resolve(frame.show(noBarTwin(z.page), z.id, recCrumb(z), quiet)).then(drawnTitle);
          }, function () { return current() ? lost() : null });
        }
        function drawnTitle(v) { var h = current() && win.document.querySelector && win.document.querySelector("main h1, .shell-frame h1"); if (h && h.textContent) win.document.title = h.textContent; return v }   // the tab says what the page's title says
        // a page of a package the viewer's workspace switched off: one calm line, never its page (a view: the record is as it was)
        function switchedOff(pk) { var o = offPage(pk); win.document.title = o.line; return frame.show(o.comp, null, null) }
        // a group (the core's own kind, which no installed Type draws), for one who may change it: the catalog's
        // page.group, filled with its name and its packages, each on or off (Switches; a press runs the tool the template names). A
        // view of the group's workspace, never sight: records stay as they are. Anyone else: the page is missing. -> true
        function groupPage(id) {
          var sf = typeof shellFrame !== "undefined" ? shellFrame : (typeof module !== "undefined" ? require("./sidebar.js") : null);
          if (!sf || typeof sf.packageSwitches !== "function") return Promise.resolve(null);
          return brain.byId(id).then(function (rec) {
            var gb = rec && parse(rec.body);
            if (!rec || !rec.can_change || !gb || gb.kind !== "Group" || !current()) return null;
            return sf.packageSwitches(brain, rec.id).then(function (st) {
              var L = shellWords().LABELS, title = typeof gb.name === "string" && gb.name.trim() ? gb.name.trim() : MISSING;
              var items = st.names.map(function (n) { return { key: n, label: n, on: st.on.indexOf(n) >= 0 ? "on" : "off", fixed: st.always.indexOf(n) >= 0 ? "on" : "off" } });
              var page = fillOf("page.group", { title: title, heading: L.workspace_packages, note: L.package_always, items: items, args: [{ name: "group", value: rec.id }] });
              if (!page || !current()) return null;
              win.document.title = title;
              return Promise.resolve(frame.show({ v: "composition.v1", reads: {}, page: page }, null, null, quiet)).then(function () { return true });
            });
          }).catch(function () { return null });
        }
        if (r.record) {
          return recordPage(r.record).then(function (z) {
            if (!current()) return null;
            if (!z) return groupPage(r.record).then(function (g) { return g || !current() ? null : lost() });   // gone, or not yours to see (the core answers both as missing): the link opens nothing, never a bare dash
            if (offOf(model, z.kind)) return switchedOff(offOf(model, z.kind));
            win.document.title = z.title;
            var sh = Promise.resolve(frame.show(noBarTwin(z.page), z.id, recCrumb(z), quiet)).then(drawnTitle);
            if (r.at != null) playFrom(r.at); return sh;
          });
        }
        if (r.type && offOf(model, r.type)) return switchedOff(offOf(model, r.type));
        if (r.type) {
          var e = asTop(model, entryFor(r.type), r.stage);
          if (!e) {   // no list of that name here: say so, and the way to the first one, never a lone dash
            var e0 = homeOf(model), Lw = shellWords().LABELS;
            return frame.show({ v: "composition.v1", reads: {}, page: { c: "frame", p: { title: Lw.nothing_here, lede: (shellWords().SENTENCES || {}).no_page },
              kids: e0 ? [{ c: "section", p: { look: "plain", title: "", more: Lw.go_to + " " + e0.label, more_href: entryHref(e0) }, kids: [] }] : [] } }, null, null);
          }
          var isFirst = firstP && first0.type === r.type && first0.sort === r.sort && first0.stage === r.stage && first0.list === r.list;
          var treeP = isFirst && firstT ? firstT : r.stage !== ALL ? treeLoad(brain, r.type).then(null, function () { return null }) : Promise.resolve(null);
          var pageF = isFirst ? firstP : null, leadF = isFirst ? firstL : null;
          firstP = null; firstL = null; firstT = null;   // only the page load's own list uses them; a later visit reads afresh
          // a list with a home (view.home), visited plainly, draws its home; ?v=all and any narrowing draw the list
          var plainV = !r.sort && !r.list && !r.when && !r.owner && !r.from && !r.stage && !r.all, treeP0 = treeP;
          if (plainV) treeP = typeOf(r.type).then(function (t) {
            var hm = t && isPlain(t.list_view) && Array.isArray(t.list_view.home) && t.list_view.home.length ? t.list_view.home : null;
            return hm ? { home: hm } : treeP0;
          }, function () { return treeP0 });
          return treeP.then(function (tl) {
          if (tl && tl.home) {
            return homePage(brain, e, r.type, tl.home).then(function (comp) {
              if (!current()) return null;
              win.document.title = titleOf(e); brain.onMoved = null;
              if (win.document.body && typeof win.document.body.setAttribute === "function") win.document.body.setAttribute("data-shell-home", "on");
              brain.onSent = function () {   // a command on a home went through (Start a meeting): the call comes from the service's answer, so the home is read again as it arrives, as a list is
                var here = win.location.search; sentLooks.forEach(clearTimeout);
                sentLooks = SENT_LOOKS.map(function (ms) { return setTimeout(function () { var typed = Array.prototype.some.call(doc.querySelectorAll(".shell-command-box"), function (f) { return f.value });
                  if (win.location.search === here && !typed) { brain.fresh(); show(route(here), true) } }, ms) });
              };
              return frame.show(partsOf(e, comp), null, { label: e.label, href: entryHref(e), active: entryKey(e), ref: null, overview: r.type }, quiet);   // a home has no New view: that is Show all's list
            });
          }
          if (tl) {   // the list as a tree, its Table one tab away; the reader's ViewWords over its words
            if (!current()) return null;
            win.document.title = titleOf(e); brain.onMoved = null;
            return frame.show(brain.drawnFrom(partsOf(e, treePage(e.label, tl.recs, tl.tv, r.type, tl.type.list_view)), tl.recs), null, { label: e.label, href: entryHref(e), active: entryKey(e), ref: e.list || e.kind || null }, quiet);
          }
          // a board's stages are read as the page starts, each apart and all at once, never after a find of the list's first stage
          // the list's create dialog: its calls and places, read ahead; on a board once its own pages are in, never in its busiest wave
          var warmCreate = function () {
            typeOf(r.type).then(function (t) {
              var cr = t && isPlain(t.list_view) && isPlain(t.list_view.create) ? t.list_view.create : null;
              if (!cr || typeof brain.warm !== "function") return;
              if (typeof cr.calls === "string" && TYPE.test(cr.calls)) brain.warm(cr.calls, "-started_at");
              if (typeof cr.places_kind === "string" && TYPE.test(cr.places_kind)) brain.warm(cr.places_kind);
            }, function () {});
          };
          var boardP = r.list ? Promise.resolve(null) : boardStart(brain, r.type, r.sort, r.stage).then(function (b) {
            if (!b || !b.opn) { warmCreate(); return b }
            return Promise.all(b.opn.map(function (s) { return brain.ofType(r.type, null, r.sort, s) })).then(function (pgs) {
              warmCreate();
              return { opn: b.opn, pgs: pgs, flow: b.flow };
            });
          }).then(null, function () { return null });
          var pageP = (pageF || boardP.then(function (b) { return b && b.opn ? { recs: [], cursor: null, flow: b.flow, stage: stageOf(b.flow, r.stage) } : brain.ofType(r.type, null, r.sort, b ? ALL : r.stage, r.list) }))
                .then(function (p) { return openOn(p, r, boardP, function () { return brain.ofType(r.type, null, r.sort, ALL) }) }),
              leadP = leadF || leadOf(r.type);
          // every record of the list is of its own kind, so it needs no other Type: only whose substrate facts count
          var savedP = brain.savedLists(r.type).catch(function () { return [] });
          // the viewer's saved lists are only tabs above the table: the list never waits for them; a saved list asked for by its link is
          // read first
          var savedNow = null; savedP.then(function (v) { savedNow = v || [] });
          return Promise.all([pageP, installers(), typeOf(r.type), leadP, r.list ? savedP : null]).then(function (y) {
            if (!r.list) { y[4] = savedNow || []; if (!savedNow) y.savedLate = savedP }
            if (r.list && y[3]) y[3] = null;   // a saved list is its own rows, none led in
            var z = y[3]; if (!z) return y;   // the live ones lead, then the planned ones, each once
            var lead = z[0].concat(z[1]), seen = {}; lead.forEach(function (x) { seen[x.id] = true });
            var lead1 = lead.filter(function (x, i) { return lead.findIndex(function (o) { return o.id === x.id }) === i });
            y[0] = Object.assign({}, y[0], { recs: lead1.concat(y[0].recs.filter(function (x) { return !seen[x.id] })) });
            y.live = z[0].length; return y;
          }).then(function (y) {
            var bv = y && y[2] ? boardOn(y[2].list_view) : null;
            if (!bv || !y[0].flow || y[0].stage === ALL) return y;
            // a board shows every open stage at once: each read apart, so closed records never push open ones off its first page
            var opn = Object.keys(y[0].flow.stages).filter(function (s) { return y[0].flow.stages[s] && (y[0].flow.stages[s].kind !== "final" || s === bv.done || s === bv.fold) });   // fold: one more final stage, folded (its word and count)   // done: one final stage shown last, its newest first page
            return boardP.then(function (b) { return b && b.opn.join() === opn.join() ? b.pgs : Promise.all(opn.map(function (s) { return brain.ofType(r.type, null, r.sort, s) })) }).then(function (pgs) {
              y[0] = Object.assign({}, y[0], { recs: pgs.reduce(function (o, pg) { return o.concat(pg.recs || []) }, []) });
              y.board = bv; y.boardMore = {}; pgs.forEach(function (pg, i) { if (pg.cursor) y.boardMore[opn[i]] = true });
              var bl = linkedSpec(y[2].list_view), ks = boardKeys(bv, bl).map(function (s) { return bv[s] });   // only the linked columns the board names
              bl = Object.keys(bl || {}).filter(function (k) { return ks.indexOf(k) >= 0 || has(bl[k].opens) && ks.indexOf(bl[k].opens) >= 0 }).reduce(function (o, k) { o[k] = bl[k]; return o }, {});
              return (ks.length && typeof brain.linkedOf === "function" ? brain.linkedOf(bl, y[0].recs).then(null, function () { return null }) : Promise.resolve(null)).then(function (m) {
                if (ks.length) y[0] = Object.assign({}, y[0], { recs: boardLinked(y[0].recs, bv, bl, m, y[2]) });
              // the records the cards name by id, each read once (at most 50 a field): src (the call it came from) and owner (who owes it)
              var read = function (f, nameFirst) {
                if (typeof f !== "string" || !f) return Promise.resolve([]);
                var ids = {}; y[0].recs.forEach(function (rec) { var b = parse(rec.body) || {}; if (typeof b[f] === "string" && ID.test(b[f])) ids[b[f]] = true });
                return Promise.all(Object.keys(ids).slice(0, 50).map(function (id) { return brain.byId(id).then(function (m) { var mb = m && parse(m.body); return [id, nameFirst ? ownerName(mb) : mb && (mb.title || mb.name), mb && mb.started_at] }, function () { return [id, null] }) }));
              };
              return Promise.all([read(bv.src), read(bv.owner, true)]).then(function (two) {
                y.titles = {}; y.whens = {}; y.owners = {};
                two[0].forEach(function (p) { if (p[1]) y.titles[p[0]] = String(p[1]); if (p[2]) y.whens[p[0]] = String(p[2]) });
                two[1].forEach(function (p) { if (p[1]) y.owners[p[0]] = String(p[1]) });
                return y;
              });
              });
            }, function () { return y });
          }).then(function drawList(y) {
            if (!e || !y[2]) return !current() ? null : frame.show(EMPTY, null, null);
            if (!current()) return null;
            win.document.title = titleOf(e);
            if (y.board && y[0].flow) {
              brain.onMoved = function () { if (current() && win.location.search) { brain.fresh(); show(route(win.location.search), true) } };   // a moved card changes column
              return frame.show(brain.drawnFrom(partsOf(e, boardPage(e.label, y[0].flow, y[0].recs, y.board, r.type, y.boardMore, y.titles, r.owner, r.type, r.from, y[2].list_view.create, y.whens, y.owners)), y[0].recs), null, { label: e.label, href: entryHref(e), active: entryKey(e), ref: e.list || e.kind || null }, quiet);
            }
            brain.onMoved = null;
            var mine0 = new Set([r.type]);   // the list's own kind: its Type was just read, vouched (typeOf)
            var saved = r.list ? (y[4] || []).filter(function (x) { return x.id === r.list })[0] || null : null, want = r.sort || (saved && saved.order) || null;
            if (!want && !r.list && !r.stage && !y[0].flow && isPlain(y[2].list_view) && !isPlain(y[2].list_view.upcoming)) { var ln0 = linkedSort(y[2], null); if (ln0) want = "-" + ln0.key }   // as ofType opens it
            var cols = listColumns(y[2]), jw = joinedSort(y[2], want), sort = cols.length ? (jw && !(saved && saved.where && jw.spec.match === "id") ? want : sortOf(y[2], want)) : null, table = null;
            var jn = cols.length && isPlain(y[2].list_view) ? joinedSpec(y[2].list_view) : null;
            // view.linked, and a saved list's own (Lists' SavedList.linked): a key the saved list names is its own
            var lkV = isPlain(y[2].list_view) ? linkedSpec(y[2].list_view) : null, lkS = saved && saved.linked ? linkedSpec({ linked: saved.linked }) : null;
            var lkAll = lkV || lkS ? Object.assign({}, lkV, lkS) : null, lkCols = linkedCols(lkAll);   // a linked record's fields: no order of the brain's, so the rows read sort by it
            var lkBad = Object.assign({}, linkedDropped(isPlain(y[2].list_view) ? y[2].list_view.linked : null, lkV), linkedDropped(saved ? saved.linked : null, lkS));
            lkCols.all.forEach(function (c) { delete lkBad[c] });   // one the other gives whole is drawn as given
            var fx = isPlain(y[2].list_view) ? factsSpec(y[2].list_view) : null, isFact = function (c) { return !!fx && fx.columns.some(function (x) { return x.key === c }) };   // view.facts
            if (saved && saved.columns.length && cols.length) {   // its own columns, the row's name first
              var fs0 = y[2].fields || {}, own = saved.columns.filter(function (c) { return fs0[c] || HEAD[c] || (jn && jn.columns.some(function (x) { return x.key === c })) || lkCols.all.indexOf(c) >= 0 || isFact(c) || !!lkBad[c] });
              cols = [cols[0]].concat(own.filter(function (c, i) { return c !== cols[0] && own.indexOf(c) === i }));
            }
            var flow = y[0].flow, stage = y[0].stage, fields = y[2].fields || {}, L = shellWords().LABELS;
            // the list's view (an Entry's view): the record's made time (Opened) is no column; Updated only on a
            // list with no view of its own; a view's length is a column after its first when field
            var view = isPlain(y[2].list_view) ? y[2].list_view : null;
            if (cols.length) cols = cols.filter(function (c) { return !(flow && stage !== ALL && c === flow.field) }).concat(view ? [] : ["at"]);   // a stage tab's own stage says nothing per row
            // a linked column the brain has no order for: the rows read sort by it, the brain keeps its order
            var rowsSort = function (c) { return lkCols.all.indexOf(c) >= 0 && (y[2].list_orders || []).indexOf(c) < 0 };
            if (cols.length && want && rowsSort(want.replace(/^-/, ""))) sort = want;
            if (cols.length && view && isPlain(view.length) && typeof view.length.from === "string") {
              var li = cols.indexOf(view.length.from); cols.splice(li >= 0 ? li + 1 : cols.length, 0, "length");
            }
            if (cols.length && view && isPlain(view.people) && typeof view.people.label === "string") cols.splice(1, 0, "shell_people");
            var rv = cols.length && view ? readsSpec(view) : null;
            if (rv) cols = cols.concat(READ_COLS);   // when each source was last read: filled as its run facts arrive
            if (fx && cols.length && !(saved && saved.columns.length)) cols = cols.concat(fx.columns.map(function (c) { return c.key }).filter(function (c) { return cols.indexOf(c) < 0 }));
            if (jn && !y.joined && joinedWas && joinedWas.place === place) y.joined = Object.assign({}, joinedWas.rows);   // drawn again: as they were, then as they are now
            var isJoined = function (c) { return jn && jn.columns.some(function (x) { return x.key === c }) };
            if (saved && saved.columns.length) cols = cols.filter(function (c) { return y.joined || !isJoined(c) });   // joined ones as they arrive
            else if (jn && y.joined) cols = cols.concat(jn.columns.filter(function (c) { return c.quiet !== true }).map(function (c) { return c.key }));   // quiet: only in a saved list that names it
            if (cols.length) table = { sort: sort || "", columns: cols.map(function (c, i) {   // a header: the list sorted by it; again: reversed
              // the first column opens A to Z; another opens Z to A, since the brain lists those without the field first
              // when A to Z: its values lead. Again reverses it.
              var to = sort === c ? "-" + c : sort === "-" + c ? c : i === 0 && y[2].list_sort !== "-" + c ? c : "-" + c;
              var f = fields[c] || {}, as = i === 0 ? "ref" : HEAD[c] ? "when" : (f.values || f.many) ? "chip" : f.integer ? "number" : "text";
              as = viewAs(view, c, i, as);
              var hd = view && isPlain(view.headers) && typeof view.headers[c] === "string" ? view.headers[c] : null;   // the view's heading for it
              if (c === "length") return { key: c, label: hd || L.length, as: "number" };
              var jc = jn && y.joined && jn.columns.filter(function (x) { return x.key === c })[0];
              if (jc) return Object.assign({ key: c, label: jc.label, as: jc.as === "number" ? "number" : "text" },   // of another kind's records: a number or a day sorts the list, words do not
                has(jc.as) && jc.as !== "text" ? { href: href({ type: r.type, sort: to, stage: r.stage, list: r.list }) } : {});
              var fc = isFact(c) && fx.columns.filter(function (x) { return x.key === c })[0];
              if (fc) return { key: c, label: fc.label, as: fc.as === "number" || fc.as === "when" ? fc.as : "text" };   // from the row's facts: no order of the brain's
              if (rv && READ_COLS.indexOf(c) >= 0) return { key: c, label: rv[["at", "rows", "read"][READ_COLS.indexOf(c)]], as: ["when", "number", "text"][READ_COLS.indexOf(c)] };   // worked out, no order of the brain's
              if (c === "shell_people") return { key: c, label: view.people.label, as: "people" };   // filled by the page, per row   // worked out per row: no order of the brain's; its digits right-aligned
              return { key: c, label: hd || (c === "seq" ? L.opened : c === "at" ? L.updated : colLabel(c)), as: as, refs: view && isPlain(view.refs) && typeof view.refs[c] === "string" ? view.refs[c] : undefined,
                usual: view && isPlain(view.usual) && Array.isArray(view.usual[c]) ? view.usual[c].filter(function (v) { return typeof v === "string" && v.indexOf("|") < 0 }).slice(0, 8).join("|") || undefined : undefined,   // the view's everyday values: a phone leaves them unsaid
                note: lkBad[c] ? (shellWords().SENTENCES || {})[lkBad[c]] || undefined : undefined,   // a linked column the Shell could not read: why, on its heading
                href: lkBad[c] || saved && saved.columns.length && !HEAD[c] && (y[2].list_orders || []).indexOf(c) < 0 && !rowsSort(c) ? undefined : href({ type: r.type, sort: to, stage: r.stage, list: r.list }) };
            }) };
            if (table && view) {   // the Table's own view props: who is live, what narrows it
              if (isPlain(view.live)) table.live = "on";
              if (isPlain(view.upcoming)) table.next = "on";
              if (Array.isArray(view.filters)) table.filters = view.filters.filter(function (c) { return SORT.test(c) }).join(",");   // a column or not: the row holds it
              var vg = viewGroup(view, sort); if (vg) table.group = vg;
              if (isPlain(view.tones)) table.attention = "on";
              if (isPlain(view.labels)) {   // a pick's first word, when the view's labels name one under "" (All platforms)
                var an = Object.keys(view.labels).filter(function (k) { return SORT.test(k) && isPlain(view.labels[k]) && typeof view.labels[k][""] === "string" && !/[=;]/.test(view.labels[k][""]) })
                  .map(function (k) { return k + "=" + view.labels[k][""] }).join(";");
                if (an) table.anys = an;
              }
              if (typeof view.period === "string") table.period = "on";
            }
            var cuts = view && isPlain(view.cuts) ? Object.keys(view.cuts).filter(function (k) { return cutOf(y[2], flow, k) }) : [];   // view.cuts: after the stages, before all
            if (table && flow) table.tabs = Object.keys(flow.stages).concat(cuts, [ALL]).map(function (s) {   // one tab per stage, as Open / Closed, then all
              var tab = { label: s === ALL ? L.all : cuts.indexOf(s) >= 0 ? view.cuts[s].label : stageLabel(view, flow.field, s), href: href({ type: r.type, sort: r.sort, stage: s }) };
              if (s === stage) tab.on = "on";   // a page's values are text: the tab shown is marked "on"
              return tab;
            });
            if (table && !table.tabs && y[4] && y[4].length && !(view && isPlain(view.upcoming)))   // the viewer's saved lists of these, a tab each
              table.tabs = [{ id: null, name: L.all || MISSING }].concat(y[4]).map(function (x) {
                var tab = { label: x.name, href: href({ type: r.type, list: x.id }) }; if (x.id === (saved ? saved.id : null)) tab.on = "on"; return tab });
            // view.linked: those columns say only what the row's links prove, “…” until read (never the stored field)
            var lk = table ? lkAll : null, lkFields = lk ? lkCols.all : [];
            var lkBadCols = table ? Object.keys(lkBad).filter(function (c) { return cols.indexOf(c) >= 0 }) : [], cantL = L.cant_check || MISSING;
            var linkedRow = function (rec) { var m = (y.linked || {})[rec.id], o = {}, off = m && typeof m.shell_off === "string" ? m.shell_off : "", b0 = parse(rec.body);
              lkFields.forEach(function (f) { o[f] = off.indexOf("|" + f + "|") >= 0 ? "" : m && m[f] !== undefined ? movedValue(y[2], b0, f, m[f]) : "\u2026" }); if (m && typeof m.shell_said === "string") o.shell_said = m.shell_said;   // off: said once over the list (noteBlock), never in each cell
              lkBadCols.forEach(function (c) { o[c] = cantL }); return o };
            var rowsOf = function (recs) {
              return oneEach(recs, sameOf(view, r.type)).filter(function (rec) { return isDrawable({ body: parse(rec.body) || {}, facts: rec.facts }, mine0, y[1]) })
                         .map(function (rec) { return table ? Object.assign(tableRow(rec, r.type, y[2], cols, view), (y.joined || {})[rec.id], rv ? readRow(rv, rec, y.reads) : null, lk || lkBadCols.length ? linkedRow(rec) : null, fx ? factRow(fx, (y.facts || {})[rec.id], cantL) : null) : row(rec, r.type, y[2]) });
            };
            var vf = view || {};
            brain.findRows = table ? function (q) { return brain.listSearch(r.type, q, cols.concat(Array.isArray(vf.sub) ? [].concat.apply([], vf.sub) : []).filter(function (f) { return fields[f] })).then(rowsOf) } : null;
            listOf = y;
            var mine = ++listTurn;   // only the newest visit gets here (current, above), so a stale list never stops this one's paging
            if (y[2].list_command) brain.onSent = function () {   // a command above the list went through: its record comes from the service's answer, so the list is read again as it arrives
              // each look is a visit of its own, so only the address says the viewer is still here
              var here = win.location.search; sentLooks.forEach(clearTimeout);
              sentLooks = SENT_LOOKS.map(function (ms) { return setTimeout(function () { var typed = Array.prototype.some.call(doc.querySelectorAll(".shell-filter-q input"), function (f) { return f.value });
                if (win.location.search === here && !typed) { brain.fresh(); show(route(here), true) } }, ms) });   // what is being typed (the next link, a search) is not taken away
            };
            if (y.live) setTimeout(function () {   // a live row follows its call: the list is read again while one is shown
              if (current()) { brain.fresh(); show(route(win.location.search), true) } }, 10000);
            var rows0 = rowsOf(y[0].recs), when = null;
            if (table && view && isPlain(view.upcoming)) {   // Upcoming and Past: the planned calls still ahead apart from the rest
              var ut = upcomingTab(rows0, r.when), ups = ut.up, pastRows = ut.past;
              when = r.when === "all" ? "all" : ut.when;
              table.tabs = [{ label: L.upcoming || MISSING, count: String(ups.length), href: href({ type: r.type, sort: r.sort, when: "up" }) },
                            { label: L.past || MISSING, href: href({ type: r.type, sort: r.sort, when: "past" }) }];
              table.tabs.push({ label: L.all, href: href({ type: r.type, sort: r.sort, when: "all" }) });
              table.tabs[when === "all" ? 2 : when === "up" ? 0 : 1].on = "on";
              rows0 = when === "all" ? rows0 : when === "up" ? ups : pastRows;
              if (when === "up") {   // a call still ahead has no one heard and no length yet; its when is the time it starts, and one head over the days
                table.columns = table.columns.filter(function (c) { return c.key !== "shell_people" && c.key !== "length" }).map(function (c) { return c.key === view.upcoming.from ? Object.assign({}, c, { label: L.time || c.label }) : c });
                delete table.group;
              }
            }
            var smv = view && table && flow ? summarySpec(view, flow) : null;
            var stripP = !smv ? Promise.resolve(null) : y.strip !== undefined ? Promise.resolve(y.strip) : summaryOf(brain, r.type, flow, smv).then(function (st) { y.strip = st; return st }, function () { return null });
            // no record at all on this page (no saved list or view open; with a Flow, its All tab): what the view says to do first
            var firstSpec = table && view && isPlain(view.first) && !r.list && !(y[0].recs || []).length && (!flow || stage === ALL) ? view.first : null;
            // an Upcoming tab with nothing ahead, once the list holds a record: what fills it, where the first steps go (the view's
            // upcoming.first, the same card)
            var upEmpty = when === "up" && !rows0.length && !r.list;
            if (!firstSpec && table && view && upEmpty && isPlain(view.upcoming.first)) firstSpec = view.upcoming.first;
            // a tab's own words while it holds no row (upcoming.empty, upcoming.past_empty), before the view's words for the whole list
            var tabEmpty = when && !rows0.length ? (when === "up" ? view.upcoming.empty : view.upcoming.past_empty) : null;
            var connsP = firstSpec && Array.isArray(firstSpec.steps) && firstSpec.steps.some(function (st) { return isPlain(st) && isPlain(st.connect) && typeof st.connect.provider === "string" }) && typeof brain.connections === "function"
              ? (y.conns = y.conns || Promise.resolve(brain.connections()).catch(function () { return null })) : Promise.resolve(null);
            // a linked column with nothing of its kind readable at all: one line over the list, its words and its connect press
            var offs = [];
            if (lk && y.linked) Object.keys(lk).forEach(function (k) {
              var w = saysOf(lk[k]), mark = "|" + k + "|", rowsL = Object.keys(y.linked).map(function (id) { return y.linked[id] || {} });
              if (!w || !has(w.off) || !rowsL.some(function (m) { return String(m.shell_off || "").indexOf(mark) >= 0 })) return;
              if (offs.some(function (o) { return o.text === w.off })) return;   // the same words for two columns: said once
              var cn = lk[k].connect, ok = isPlain(cn) && typeof cn.label === "string" && cn.label.trim() && DOOR_NAME.test(String(cn.connection))
                && !rowsL.some(function (m) { return String(m.shell_off_on || "").indexOf(mark) >= 0 });
              offs.push({ title: view && isPlain(view.headers) && typeof view.headers[k] === "string" ? view.headers[k] : colLabel(k), text: w.off,
                          connect: ok ? { label: cn.label.trim().slice(0, 40), connection: cn.connection } : null });
            });
            var fillReads = function () {   // the sources' reads, once a visit: one look through the automations, one read of their run facts
              if (!rv || y.readsRead) return null;
              y.readsRead = true;
              var S = typeof globalThis !== "undefined" && globalThis.shellStatements;
              var srcs = y[0].recs.map(function (rec) { return (parse(rec.body) || {})[rv.source] }).filter(function (v) { return typeof v === "string" && v });
              return Promise.resolve(S && srcs.length ? S.readsOf(brain, srcs) : null).then(function (m) {
                if (listOf !== y || !current()) return null;
                y.reads = m || false; quiet = true; return drawList(y);
              }, function () { return null });
            };
            var fillSaved = function () {   // the saved lists' tabs, once they are read: once a visit, only when there are some
              var sp = y.savedLate; if (!sp) return null; y.savedLate = null;
              return sp.then(function (v) {
                if (!v || !v.length || listOf !== y || !current()) return null;
                y[4] = v; quiet = true; return drawList(y);
              }, function () { return null });
            };
            var fillLinked = function () {   // the list first, its linked columns once their links are read: once a visit
              if (!lk || y.linkedRead) return null;
              y.linkedRead = true;
              return brain.linkedOf(lk, y[0].recs).then(function (m) {
                if (listOf !== y || !current()) return null;
                y.linked = Object.assign({}, y.linked || {}, m);
                var sk = sort ? sort.replace(/^-/, "") : null;   // asked for, or the list's own order (People: -last_met)
                if (sk && lkFields.indexOf(sk) >= 0) {   // sorted by a worked-out column: the brain cannot, so the rows read so far are (Can't check last)
                  // a linked record's field: its number, or its words as they read (an ISO time reads in order); blank and Can't check last
                  var down = sort.charAt(0) === "-", drawnK = lkCols.drawn.indexOf(sk) >= 0, cantW = shellWords().LABELS.cant_check || MISSING;
                  var val = function (rec) { var v = movedValue(y[2], parse(rec.body), sk, (y.linked[rec.id] || {})[sk]);
                    if (isPlain(lk[sk]) && typeof lk[sk].names === "string") { v = Array.isArray(v) ? v.map(function (x) { return x.name }).join(", ") : v; return typeof v === "string" && v !== "" && v !== cantW ? v : null }   // by the names it says
                    if (drawnK) return typeof v === "number" ? v : typeof v === "string" && v !== "" && v !== cantW && v !== "\u2026" ? v : null;
                    return typeof v === "number" ? v : typeof v === "string" && isFinite(Date.parse(v)) ? Date.parse(v) : null };
                  y[0] = Object.assign({}, y[0], { recs: y[0].recs.slice().sort(function (a, b) { var x = val(a), z = val(b); if (x === null || z === null) return x === null ? (z === null ? 0 : 1) : -1;
                    if (typeof x === "string" || typeof z === "string") { var c = String(x).localeCompare(String(z), undefined, { numeric: true }); return down ? -c : c }
                    return down ? z - x : x - z }) });
                }
                quiet = true; return drawList(y);
              }, function () { return null });
            };
            var fillFacts = function () {   // the list first, what its rows say from their facts once those are read: once a visit
              if (!fx || !table || y.factsRead) return null;
              y.factsRead = true;
              return brain.factRows(fx, y[0].recs).then(function (m) {
                if (listOf !== y || !current()) return null;
                y.facts = Object.assign({}, y.facts || {}, m); quiet = true; return drawList(y);
              });
            };
            var fillJoined = function () {   // the list first, the joined columns as they arrive: read once a draw
              if (!jn || y.joinedRead) return null;
              y.joinedRead = true;
              var part = false, drawJoined = function (j) {
                if (!j || listOf !== y || !current()) return null;
                if (busy()) { idle(function () { drawJoined(j) }); return null }   // after what is being typed: what came early may be short
                joinedWas = { place: place, rows: j };
                if (JSON.stringify(j) === JSON.stringify(y.joined)) return null;
                y.joined = j; quiet = true; return drawList(y);
              };
              return brain.joinedOf(jn, y[0].recs, function (j) { if (!y.joined && !busy()) { part = true; drawJoined(j) } })
                .then(function (j) { return drawJoined(j || (part ? {} : null)) });   // the rest never came: no number that may be short stays
            };
            return Promise.all([stripP, connsP]).then(function (got) {
              var strip = got[0], first = firstSpec ? firstBlock(firstSpec, y[2].list_command, got[1]) : null;
              if (!current()) return null;
              if (table) listRefsOf(table, e);   // the list card's refs
              if (table && first && first.took) { delete table.add; delete table.add_ref }   // the list's own press is in the card: no second, other press at the head
              // Upcoming's note (what is ahead, and how to skip one) only over calls still ahead; else what the list is
              var pg = listPage(e.label, rows0, table, first && first.took ? null : y[2].list_command, when === "up" && !first && rows0.length && typeof view.upcoming.about === "string" ? view.upcoming.about : view && view.about, null, first ? first.node : null, typeof tabEmpty === "string" && tabEmpty ? tabEmpty : flow && stage && stage !== ALL && cuts.indexOf(stage) < 0 && typeof shellWords().SENTENCES.stage_empty === "string" ? shellWords().SENTENCES.stage_empty.split("{stage}").join(stageLabel(view, flow.field, stage)) : view && view.empty, view && view.create, r.type, listViews(view), strip, view && view.foot, view && view.foot ? (y[0].recs || []).map(function (rec) { return parse(rec.body) || {} }) : null, noteBlock(offs)), js = (partsOf(e, pg), JSON.stringify(pg));
              if (quiet && listWas && listWas.place === place && listWas.js === js) { mine = listTurn = listWas.turn; fillReads(); fillLinked(); fillFacts(); fillSaved(); return fillJoined() }   // nothing changed: the rows stay as they are
              listWas = { place: place, js: js, turn: mine };
              return frame.show(brain.drawnFrom(pg, y[0].recs), null, { label: e.label, href: entryHref(e), active: entryKey(e), ref: e.list || e.kind || null,
                                                                       layoutPage: table ? r.type : null, overview: plainV ? r.type : null,
                                                                       pin: listPinOf(r, e, flow, stage, view, saved, cuts) }, quiet).then(function () {
                if (peekedId) Array.prototype.some.call(doc.querySelectorAll("table.shell-grid-peek tr[data-record]"), function (tr) { return tr.getAttribute("data-record") === peekedId && (tr.classList.add("shell-grid-on"), true) });
                if (mine === listTurn && when !== "up") more(r.type, y[0].cursor, rowsOf, mine, r.sort, r.stage, view && view.refs,
                  jn && y.joined || lk || fx ? function (recs) { return Promise.all([jn && y.joined ? brain.joinedOf(jn, recs).then(function (j) { Object.assign(y.joined, j || {}) }) : null,
                    lk ? brain.linkedOf(lk, recs).then(function (m) { y.linked = Object.assign(y.linked || {}, m) }) : null,
                    fx ? brain.factRows(fx, recs).then(function (m) { y.facts = Object.assign(y.facts || {}, m) }) : null]) } : null, r.list);
                fillReads(); fillLinked(); fillFacts(); fillSaved(); return fillJoined();
              });
            });
          });
          });
        }
        return Promise.resolve();
      }
      doc.addEventListener("keydown", function (ev) {
        var t = ev.target; if (!t || !t.matches || !t.matches("table.shell-grid-peek tr[data-record]") || (ev.key !== "Enter" && ev.key !== " ")) return;
        ev.preventDefault(); t.click();
      });
      doc.addEventListener("click", function (ev) {     // a link to a page here opens without loading the page again
        var pk = peekOf(ev); if (pk) { ev.preventDefault(); peek(pk.id, pk.tr); return }
        var a = ev.target.closest && ev.target.closest("a[href]"), row = !a && ev.target.closest ? ev.target.closest("table.shell-grid-peek tr[data-record]") : null;
        if (row && !ev.target.closest("button,input,select,label")) a = row.querySelector("a.shell-cell-ref[href]");   // no room beside the list: the row's page
        if (!a || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.button) return;
        var u = new URL(a.getAttribute("href"), win.location.href);
        if (u.origin !== win.location.origin || u.pathname !== HERE) return;
        var current = new URL(win.location.href), saved = current.searchParams.get("sv");
        if (ID.test(saved) && !u.hash && !u.searchParams.has("sv") && u.searchParams.has("t") &&
            current.searchParams.get("t") === u.searchParams.get("t") && a.closest(".shell-app-content") &&
            !a.closest(".shell-layout-notice")) u.searchParams.set("sv", saved);
        ev.preventDefault(); win.history.pushState(null, "", u.pathname + u.search + (u.hash.startsWith("#preview=") ? u.hash : "")); open(route(u.search));
      });
      win.addEventListener("popstate", function () { open(route(win.location.search, win.location.pathname)) });
      var r = route(win.location.search, win.location.pathname);
      return Promise.race([entriesP, modelP]).then(function (m) {   // the early entries say where to land (its use and first list)
        if (!r.record && !r.guess && !r.lost && !r.type && !r.settings && !r.start && !r.use && !r.dev && !r.overview && !r.activity && !r.onboard && !r.selfhost && !r.join) {   // the Join page is a page too: never rewritten to the first list
          var h0 = m && m.frame ? wsHome(m) : null;   // a workspace: its first top item or prim, never the onboarding of the product beneath it
          if (h0) { r = { type: h0.kind, stage: h0.stage }; win.history.replaceState(null, "", href(r)); return open(r, visit0) }
          // a first sign-in asks nothing first: it lands on the first list, whose empty view draws its first
          // steps; What you use Vexa for (?p=use) and Set up (?p=start) stay reachable from Settings
          if (m.use === "api") { r = { dev: true }; win.history.replaceState(null, "", href(r)); return open(r, visit0) }   // building on the API: the Developer side first
          var first = m.entries.filter(function (e) { return e.pin === "shown" })[0];
          if (first) { r = { type: first.kind }; win.history.replaceState(null, "", href(r)) }
        }
        return open(r, visit0);
      });
    });
  }

  // a record's full page under the page bar: the bar has Add to space, so the page's own (a filing of the record itself into a
  // collection: no link kind, no other key) is left out of its head, and one Add to space is drawn
  function noBarTwin(comp) {
    var pg = comp && comp.page;
    if (!isPlain(pg) || !Array.isArray(pg.kids)) return comp;
    var kids = pg.kids.filter(function (k) { return !(isPlain(k) && k.c === "filing" && !(k.p && (k.p.link || k.p.key))) });
    return kids.length === pg.kids.length ? comp : Object.assign({}, comp, { page: Object.assign({}, pg, { kids: kids }) });
  }

  // a page as the side panel draws it: without its drawers (a call's transcript), nor the rows that open one, as the panel lies where
  // a drawer docks; “Full page” has them
  function noDrawers(comp) {
    var ids = {};
    function kid(k) {
      if (!isPlain(k)) return k;
      var kids = Array.isArray(k.kids) ? k.kids.filter(function (x) { return !(isPlain(x) && (x.c === "drawer" || (x.p && typeof x.p.opens === "string" && ids[x.p.opens]))) }).map(kid) : k.kids;
      return kids ? Object.assign({}, k, { kids: kids }) : k;
    }
    (function find(k) { if (!isPlain(k)) return; if (k.c === "drawer" && k.p) ids[String(k.p.id)] = true; (k.kids || []).forEach(find) })(comp && comp.page);
    if (!comp || !Object.keys(ids).length) return comp;
    var reads = Object.assign({}, comp.reads);   // what only a drawer reads goes with it
    Object.keys(reads).forEach(function (k) { if (reads[k] && ids[reads[k].pick]) delete reads[k] });
    return Object.assign({}, comp, { page: kid(comp.page), reads: reads });
  }

  // A browser going back, or opening its tabs again, shows the page as it kept it, whatever its age: yesterday's scripts then meet
  // today's records and refuse to draw them. So each load asks for the page as it is now; if it names other
  // scripts, the tab loads again. Once a minute at most, so two servers on two releases can never spin it.
  function scriptsIn(text) { return (String(text).match(/[a-z]+\.js\?v=[0-9a-f]{8,64}/g) || []).filter(function (x, i, all) { return all.indexOf(x) === i }).sort().join() }
  function scriptsOf(doc) { return scriptsIn(Array.prototype.map.call(doc.querySelectorAll("script[src]"), function (x) { return x.getAttribute("src") }).join("\n")) }
  function renew(doc, win) {
    var mine = scriptsOf(doc);
    if (!mine || typeof win.fetch !== "function") return Promise.resolve(false);
    return win.fetch(HERE, { cache: "no-store", credentials: "same-origin" }).then(function (r) { return r.ok ? r.text() : "" }).then(function (now) {
      var want = scriptsIn(now); if (!want || want === mine) return false;
      if (writing(doc)) { if (win.setTimeout) win.setTimeout(function () { renew(doc, win) }, 15000); return false }   // once they are done
      try { if (Date.now() - Number(win.sessionStorage.getItem("shell.renewed") || 0) < 60000) return false; win.sessionStorage.setItem("shell.renewed", String(Date.now())) } catch (e) { return false }
      win.location.reload(); return true;
    }).catch(function () { return false });
  }
  // someone is typing here, or a field holds what they typed, or a dialog is open: no reload takes that from them
  function writing(doc) {
    var a = doc.activeElement;
    if (a && a.matches && a.matches("input, textarea, select, [contenteditable]")) return true;
    if (doc.querySelector && doc.querySelector(".shell-panel")) return true;
    return Array.prototype.some.call(doc.querySelectorAll("input, textarea"), function (f) {
      return /^(checkbox|radio)$/.test(String(f.type)) ? false : String(f.value || "") !== String(f.defaultValue || "") });
  }
  // a tab left open overnight, or given back whole by Back, runs no load: it asks when it is shown again, at most once a minute
  function keepNew(doc, win) {
    var asked = Date.now(), ask = function () { if (Date.now() - asked < 60000) return; asked = Date.now(); renew(doc, win) };
    renew(doc, win);
    win.addEventListener("pageshow", function (e) { if (e && e.persisted) { asked = Date.now(); renew(doc, win) } });
    doc.addEventListener("visibilitychange", function () { if (doc.visibilityState === "visible") ask() });
  }

  if (typeof document !== "undefined" && typeof window !== "undefined" && document.getElementById("app")) { keepNew(document, window); start(document, window) }
  // a text in markdown as one line of its words, for an excerpt (a list row's sub line): tables, rules, fences and HTML left out;
  // heading, quote and list marks, emphasis and code ticks dropped; [[Title|id]] and [words](url) their words; [n] citations gone
  function excerpt(t) {
    if (typeof t !== "string" || !/[|#*_`\[\]>~<]|^\s*([-+]|\d+\.)\s/m.test(t)) return t;
    var lines = t.split(/\r?\n/), out = [], fence = false;
    lines.forEach(function (ln) {
      if (/^\s*(```|~~~)/.test(ln)) { fence = !fence; return }
      if (fence || /^\s*\|/.test(ln) || /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$/.test(ln) || /^\s*([-*_])(\s*\1){2,}\s*$/.test(ln)) return;
      ln = ln.replace(/^\s{0,3}#{1,6}\s+/, "").replace(/\s+#+\s*$/, "").replace(/^\s*>\s?/, "").replace(/^\s*([-*+]|\d+[.)])\s+/, "");
      out.push(ln);
    });
    var s = out.join(" ").replace(/<[^>]+>/g, "").replace(/!\[([^\]]*)\]\([^)]*\)/g, "$1").replace(/\[\[([^\]|]+)\|[^\]]*\]\]/g, "$1").replace(/\[\[([^\]]+)\]\]/g, "$1")
      .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1").replace(/\s*\[\d+\]/g, "").replace(/(\*\*|__)(?=\S)([\s\S]*?\S)\1/g, "$2")
      .replace(/(^|[^\w*])\*(?=\S)([^*]*?\S)\*(?!\w)/g, "$1$2").replace(/(^|[^\w])_(?=\S)([^_]*?\S)_(?!\w)/g, "$1$2").replace(/~~(.+?)~~/g, "$1").replace(/`+([^`]*)`+/g, "$1");
    s = s.replace(/\s+/g, " ").trim();
    return s || null;
  }
  return { pager: pager, listColumns: listColumns, movedValue: movedValue, factsSpec: factsSpec, factRow: factRow, boardLinked: boardLinked, linkedSort: linkedSort, excerpt: excerpt, fieldsPage: fieldsPage, makeKept: makeKept, noDrawers: noDrawers, noBarTwin: noBarTwin, renew: renew, keepNew: keepNew, route: route, href: href, readAnswer: readAnswer, nameOf: nameOf, listPage: listPage, row: row, makeBrain: makeBrain, record: record,
           earlyPaths: earlyPaths, CONTRACTS: CONTRACTS, mergeViewWords: mergeViewWords, withViewWords: withViewWords, inboxFacts: inboxFacts, inboxBoardField: inboxBoardField,
           contribText: contribText, withContributions: withContributions, homeBoxesOf: homeBoxesOf, joinedSort: joinedSort, contribRecords: contribRecords, contribLive: contribLive, contributionsOf: contributionsOf, vwRecords: vwRecords, vwOn: vwOn, viewWordsOf: viewWordsOf, viewWordsNewLoad: viewWordsNewLoad, treePage: treePage, treeLoad: treeLoad, upLink: upLink, tableRow: tableRow, cutOf: cutOf, openOn: openOn, viewAs: viewAs, viewGroup: viewGroup, footOf: footOf, boardPage: boardPage, boardStart: boardStart, boardOn: boardOn, listViews: listViews, linkedValues: linkedValues, linkedSpec: linkedSpec, linkedCols: linkedCols, linkedDropped: linkedDropped, savedOf: savedOf, ownerName: ownerName, stageLabel: stageLabel, liveIn: liveIn, withWords: withWords, liveWhere: liveWhere, viewWhere: viewWhere,
           contribText: contribText, withContributions: withContributions, homeBoxesOf: homeBoxesOf, joinedSort: joinedSort, contribRecords: contribRecords, contribLive: contribLive, contributionsOf: contributionsOf, vwRecords: vwRecords, vwOn: vwOn, viewWordsOf: viewWordsOf, viewWordsNewLoad: viewWordsNewLoad, treePage: treePage, treeLoad: treeLoad, upLink: upLink, tableRow: tableRow, cutOf: cutOf, openOn: openOn, viewAs: viewAs, viewGroup: viewGroup, footOf: footOf, boardPage: boardPage, boardStart: boardStart, boardOn: boardOn, listViews: listViews, listRefsOf: listRefsOf, declaredViews: declaredViews, linkedValues: linkedValues, linkedSpec: linkedSpec, linkedCols: linkedCols, linkedDropped: linkedDropped, savedOf: savedOf, ownerName: ownerName, stageLabel: stageLabel, liveIn: liveIn, withWords: withWords, liveWhere: liveWhere,
           savedStage: savedStage, listPinOf: listPinOf, listLink: listLink, pinListWith: pinListWith, firstBlock: firstBlock, noteBlock: noteBlock, upcomingTab: upcomingTab, readsSpec: readsSpec, readRow: readRow, summarySpec: summarySpec, summaryOf: summaryOf, listPage: listPage, homePage: homePage, tallyCount: tallyCount, sameOf: sameOf, oneEach: oneEach };
});
