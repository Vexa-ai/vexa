/* Shell · presence.js: the panel and a chat on the same page: a chat knows which page the panel shows, and can
   ask it to open another one and mark a record on it.

   It is one record, one kind of fact and one watch:

     panel   where the panel is: ONE PanelPresence record per person, at their key shell:presence in their sign-ins group's key
             space (their own key space without one), so every sign-in of theirs and their own agent read the same one. Its
             body is replaced when the panel moves, never a log of facts: {open, page, record, title, view}. Written
             when a page settles, at most once in WAIT ms and only when it changed; {open: false} once the tab has been hidden
             HIDDEN ms. page is the panel's own link (?o=<id>, ?t=<Type>), record the open record's id, title the page's
             heading, view the records on screen (at most VIEW). A chat reads it (panel_now).
     show    a chat asks the panel to open a page: a fact on the person's Pins {page: <a record id>, highlight: <a record id>,
             label: <words>} (show_in_panel). The panel follows its Pins; a show newer than the newest it found when it opened
             opens that record's page, marks the highlighted record on it and says the label, until the person moves (a press, a
             key, another page). A table proposal stays on the current page and needs a local confirmation to save.
             Until the first pin, a table can receive proposals on its PanelPresence. That path never opens another page.

   The panel never makes a Pins; it makes its PanelPresence once. Words are set as text, never as markup. */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.shellPresence = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";
  // OWN_KEYS: the Shell's one list of the keys a page load writes as the viewer's own record (in their own key space, or their
  // sign-ins group's), and nothing else. A new write a page load makes for its viewer adds its key here.
  var OWN_KEYS = ["shell:presence"];
  var WAIT = 5000, HIDDEN = 30000, VIEW = 20, TITLE = 120, LABEL = 80, SOURCE = "panel", KEY = OWN_KEYS[0];
  var ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

  function isObj(v) { return !!v && typeof v === "object" && !Array.isArray(v) }
  function id(v) { return typeof v === "string" && ID.test(v) ? v.toLowerCase() : null }
  function clip(v, n) { v = typeof v === "string" ? v.replace(/\s+/g, " ").trim() : ""; return v.length > n ? v.slice(0, n - 1) + "…" : v }

  // ── pure: what the panel says, and what a show asks ─────────────────────────────────────────────
  // where: {search, record, title, view}; the body of the panel fact
  function here(where, open) {
    var w = isObj(where) ? where : {}, view = [];
    (Array.isArray(w.view) ? w.view : []).forEach(function (v) { var i = id(v); if (i && view.indexOf(i) < 0 && view.length < VIEW) view.push(i) });
    var b = { kind: "PanelPresence", open: open !== false };
    if (b.open) {
      b.page = w.overview ? "/" : link(w.search);
      if (id(w.record)) b.record = id(w.record);
      if (clip(w.title, TITLE)) b.title = clip(w.title, TITLE);
      b.view = view;
      // The router supplies a known page name. Only a matching mounted layout
      // may publish it. Never copy raw query parameters into presence.
      if (isObj(w.table) && !b.record) {
        if (w.overview && w.overview === w.table.page && /^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(w.overview)) {
          b.page = "?p=" + w.overview;
          b.table = w.table;
        } else if (!w.overview && b.page === "?t=" + w.table.page) b.table = w.table;
      }
    }
    return b;
  }
  // the panel's own link, rebuilt from o (a record id) and t (a Type's name) alone: nothing else the address bar holds (a sign-in
  // callback's code or state, a token) ever goes into the record
  function link(search) {
    var q = null; try { q = new URLSearchParams(typeof search === "string" ? search : "") } catch (e) { q = null }
    if (!q) return "/";
    var o = id(q.get("o")), t = q.get("t");
    if (o) return "?o=" + o;
    if (typeof t === "string" && /^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(t)) return "?t=" + t;
    return "/";
  }
  function same(a, b) { return !!a && !!b && JSON.stringify(a) === JSON.stringify(b) }
  // the presence record: made once at its key (the core answers an existing one with its id and rev, writing nothing), then edited
  function makeOp(group, body) { var o = { op: "node", key: KEY, body: body }; if (group) o.space = group; return o }
  function editOp(rec, body) { return { op: "edit", id: rec.id, rev: rec.rev, body: body } }
  // the viewer's sign-ins group: the group whoami lists whose body says sign_ins: true (sidebar.js signInsGroup)
  function signIns(who) {
    var g = ((who && who.groups) || []).filter(function (x) { var b = x && x.body; if (typeof b === "string") { try { b = JSON.parse(b) } catch (e) { b = null } } return isObj(b) && b.sign_ins === true })[0];
    return g ? String(g.id) : null;
  }
  // The newest record navigation or table proposal. A proposal keeps the server's author, never one from its body.
  function showOf(facts) {
    var best = null;
    (Array.isArray(facts) ? facts : []).forEach(function (f) {
      var b = f && f.body; if (typeof b === "string") { try { b = JSON.parse(b) } catch (e) { b = null } }
      if (!isObj(b) || b.kind !== "show" || (!id(b.page) && !isObj(b.table))) return;
      var t = Date.parse(f.at), n = typeof f.id === "number" ? f.id : -1;
      if (!best || n > best.n || (n === best.n && t > best.t)) {
        best = { n: n, t: isNaN(t) ? 0 : t, page: id(b.page), highlight: id(b.highlight), label: clip(b.label, LABEL) };
        if (!best.page) { best.table = b.table; best.by = id(f.by) }
      }
    });
    return best;
  }

  // ── in the panel ──────────────────────────────────────────────────────────────────────────────
  // x: {doc, win, brain, pins: () => Pins id or null, where: () => {search, record, title, view}, go: (record id) => Promise,
  //     words: {shown}}. Returns {seen(), stop()}
  function start(x) {
    var win = x.win, doc = x.doc, brain = x.brain, said = null, timer = null, hidT = null, lastShow = null, stopWatch = null, watched = null, mark = null;
    var stopped = false, rec = null, space, busy = null, off = false;   // off: the core refused this sign-in's write; no more until a reload   // rec: {id, rev} of the viewer's PanelPresence once known
    function first(r) { return r && Array.isArray(r.results) && r.results[0] }
    function send(body, again) {
      if (stopped || (body.open ? doc.hidden : !doc.hidden || !rec)) return;
      // read the record first: a sign-in that may not file in the group's key space (the core's rule for an open person) still
      // edits the one there; made only when none is found, and a refusal stops the writes until the page loads again
      var make = function () {
        return (space !== undefined ? Promise.resolve(space) : Promise.resolve(brain.whoami()).then(function (w) { return (space = signIns(w)) }))
          .then(function (g) {
            // with a sign-ins group, presence lives only in its key space, where panel_now reads it: that record is made by the
            // person's MCP side (panel_now's first use; the core lets that sign-in file there, not this one), and until it is there
            // nothing is written, so nothing lands where nothing reads it. Without such a group, the viewer's own key
            var safe = function (pr) { return Promise.resolve(pr).then(null, function () { return null }) };
            var found = function (had) { return had && had.id && typeof had.rev === "number" ? { results: [{ id: had.id, rev: had.rev, existing: true, body: had.body }] } : null };
            if (g) return safe(typeof brain.inSpace === "function" ? brain.inSpace(KEY, g, {fresh:true}) : null).then(found);
            return safe(typeof brain.own === "function" ? brain.own(KEY, {fresh:true}) : null).then(function (had) {
              return found(had) || (!stopped && body.open && !doc.hidden ? brain.write([makeOp(null, body)], { quiet: true }) : null);
            });
          }).then(function (r) { var a = first(r); return a && a.existing ? { id: String(a.id), rev: a.rev, old: true, body: a.body } : a ? { id: String(a.id), rev: a.rev } : null });
      };
      // Only a successful write owns a revision. Two tabs may show identical content.
      return make().then(function (got) {
        if (!got) throw new Error("presence: not made");
        if (stopped || (body.open ? doc.hidden : !doc.hidden)) return;
        if (!got.old) { rec = got; return }
        var owned = rec && rec.id === got.id && rec.rev === got.rev;
        if (!body.open && !owned) return;
        var had = got.body; if (typeof had === "string") { try { had = JSON.parse(had) } catch (e) { had = null } }
        if (owned && same(had, body)) return;
        return brain.write([editOp(got, body)], { quiet: true }).then(function (r) {
          var a = first(r);
          if (!a || a.id !== got.id || a.rev !== got.rev + 1) throw new Error("presence: unconfirmed revision");
          rec = {id:a.id, rev:a.rev};
        });
      }).then(null, function (err) {   // another sign-in edited it first: learn its rev and say it once more
        rec = null; if (err && err.refused) off = true; if (body.open && err && !err.refused && !again) return send(body, true); throw err;
      });
    }
    function write(body) {
      if (off || same(said, body)) return;
      said = body;
      busy = Promise.resolve(busy).then(function () { return send(body) }).then(function () {
        if (said === body) follow();
      }, function () { said = null });
    }
    function seen() {   // a page opened or the view moved: said once it settles
      if (timer) win.clearTimeout(timer);
      timer = win.setTimeout(function () {
        timer = null;
        if (doc.hidden) return;
        var body = here(x.where(), true);
        var pins = id(x.pins());
        if (body.table && pins) body.table = Object.assign({}, body.table, { pins: pins });
        write(body);
      }, WAIT);
      follow();
    }
    function foreground() {
      if (doc.hidden) return;
      said = null;
      seen();
    }
    function hidden() {
      if (hidT) { win.clearTimeout(hidT); hidT = null }
      if (doc.hidden) hidT = win.setTimeout(function () { hidT = null; if (doc.hidden) write(here(null, false)) }, HIDDEN);
      else foreground();
    }
    // Exactly one stream. Older events on a newly selected record are never replayed.
    function follow() {
      var p = id(x.pins()) || (said && said.table && rec ? id(rec.id) : null);
      if (stopped || watched === p || typeof brain.watch !== "function") return;
      if (stopWatch) stopWatch();
      watched = p; lastShow = null; stopWatch = null;
      if (p) { stopWatch = brain.watch("read", { key: p }, look); look() }
    }
    function look() {
      var p = watched; if (!p || typeof brain.v1 !== "function") return;
      Promise.resolve(brain.v1("/nodes?ids=" + encodeURIComponent(p) + "&fact_kinds=show&facts_limit=5&links_limit=1")).then(function (a) {
        if (stopped || p !== watched) return;
        var n = a && a.nodes && a.nodes[0], s = showOf(n && n.facts);
        if (lastShow === null) { lastShow = s ? s.n : -1; return }   // the first look: what was asked before this panel opened is not asked of it
        if (!s || s.n <= lastShow) return;
        lastShow = s.n;
        if (s.table) {
          if (!doc.hidden && s.by && x.preview) x.preview(s.table, s.by);
          return;
        }
        if (p === id(x.pins())) Promise.resolve(x.go(s.page)).then(function () { point(s) });
      }, function () {});
    }
    function point(s) {   // the highlighted record marked on the page, and the chat's words, until the viewer moves
      clear();
      var root = doc.querySelector(".shell-app-content") || doc.body, hit = null;
      if (s.highlight && root) {
        hit = Array.prototype.filter.call(root.querySelectorAll("[data-record], a[href]"), function (e) {
          var r = e.getAttribute("data-record"), h = e.getAttribute("href") || "";
          return (r && r.toLowerCase() === s.highlight) || h.toLowerCase().indexOf("o=" + s.highlight) >= 0;
        })[0] || null;
        if (hit && hit.closest) hit = hit.closest("tr, li, [data-record], .shell-box, section") || hit;
      }
      var note = null;
      if (s.label && root) { note = doc.createElement("div"); note.className = "shell-shown-note"; note.setAttribute("role", "status"); note.textContent = s.label; root.insertBefore(note, root.firstChild) }
      if (hit) { hit.classList.add("shell-chat-shown"); if (hit.scrollIntoView) hit.scrollIntoView({ block: "center", behavior: "smooth" }) }
      mark = { hit: hit, note: note };
      win.setTimeout(function () { ["pointerdown", "keydown"].forEach(function (k) { doc.addEventListener(k, clear, { capture: true, once: true }) }) }, 400);
    }
    function clear() {
      if (!mark) return;
      if (mark.hit) mark.hit.classList.remove("shell-chat-shown");
      if (mark.note && mark.note.parentNode) mark.note.parentNode.removeChild(mark.note);
      mark = null;
    }
    var onScroll = function () { seen() };
    doc.addEventListener("visibilitychange", hidden);
    win.addEventListener("focus", foreground);
    win.addEventListener("scroll", onScroll, { passive: true, capture: true });
    return {
      seen: function () { clear(); seen() },
      stop: function () { stopped = true; if (timer) win.clearTimeout(timer); if (hidT) win.clearTimeout(hidT); if (stopWatch) stopWatch(); doc.removeEventListener("visibilitychange", hidden); win.removeEventListener("focus", foreground); win.removeEventListener("scroll", onScroll, { capture: true }) },
      look: look
    };
  }

  return { here: here, showOf: showOf, signIns: signIns, start: start, KEY: KEY, OWN_KEYS: OWN_KEYS.slice(), WAIT: WAIT, HIDDEN: HIDDEN };
});
