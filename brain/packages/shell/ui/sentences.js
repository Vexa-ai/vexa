/* Shell · sentences.js: a box's sentences, drawn by what statements.js found: one still true reads as plain words, one no longer
   true is struck through, one that can't be checked is quiet and never looks true. Pressing a sentence opens the records behind
   it. Its history starts folded. No writes, and no word of its own: every word is from the compiled words or the records. */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory(require("./statements.js"));
  else root.shellSentences = factory(root.shellStatements);
})(typeof self !== "undefined" ? self : this, function (S) {
  "use strict";
  var GAP = " ", SHOWN = 12;   // the records behind a sentence shown at once; the rest behind a press

  function el(x, tag, cls, text) { var e = x.doc.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e }
  function fill(t, o) { return Object.keys(o).reduce(function (s, k) { return s.split("{" + k + "}").join(String(o[k])) }, String(t || "")) }
  function press(e, f) {   // a sentence wraps as text does, so it is a span that presses like a button
    e.setAttribute("role", "button"); e.setAttribute("tabindex", "0");
    e.addEventListener("click", f);
    e.addEventListener("keydown", function (k) { if (k.key === "Enter" || k.key === " ") { k.preventDefault(); f() } });
    return e;
  }
  function plain(w) { w = String(w).replace(/_/g, " "); return w.charAt(0).toUpperCase() + w.slice(1) }
  function nameOf(x, r) {
    var b = r.body || {}, n = ["name", "title", "subject"].map(function (f) { return b[f] }).filter(function (v) { return typeof v === "string" && v.trim() })[0];
    return n || plain(b.kind || x.MISSING);
  }
  function link(x, id, text, cls) {
    var h = x.href(id), a = el(x, h ? "a" : "span", cls, text);
    if (h) a.setAttribute("href", h);
    return a;
  }
  // what can't be checked, and why: one quiet line
  function cant(x, why, bare) {
    var p = el(x, "p", "shell-cant" + (bare ? " shell-cant-more" : ""));
    if (!bare) p.appendChild(el(x, "span", "shell-cant-mark", x.W.box_cant));
    p.appendChild(x.doc.createTextNode((bare ? "" : " ") + (x.W["box_why_" + why] || x.W.box_why_bad)));
    return p;
  }

  // statements: [{id, key, text, ...}] in their order; found: checkAll's answer; st: what the person opened, kept over a redraw
  // a statement's last rewrite, by its id, from its rewritten facts: {at, prev}
  function latest(facts) {
    var o = {}; (Array.isArray(facts) ? facts : []).forEach(function (f) {
      var b = f && f.body || {}, t = S.when(b.at || f.at); if (b.kind !== "rewritten" || t === null || typeof b.prev !== "string") return;
      if (!o[f.id] || t > o[f.id].at) o[f.id] = { at: t, prev: b.prev } });
    return o;
  }
  // redone: latest()'s answer; a rewritten sentence says so, small and grey, its old words a press away
  // when: what the head says of time (“Updated …”); "" for nothing (its source is too old to say so); else Checked <now>
  function draw(x, statements, found, st, again, redone, when) {
    var e = el(x, "div", "shell-says"), by = {}, n = { "true": 0, "false": 0, cant: 0 };
    statements.forEach(function (s) { by[s.key] = s; n[found[s.key].state]++ });

    var head = e.appendChild(el(x, "div", "shell-says-head"));
    var tone = n["false"] ? "bad" : n.cant ? "cant" : "good";
    if (!(when === "" && tone === "cant")) head.appendChild(el(x, "span", "shell-says-state shell-says-" + tone, n["false"] ? fill(x.W.box_false, { n: n["false"] }) : n.cant ? x.W.box_cant : x.W.box_true));   // "": the box says Can't check once, under its title
    if (when !== "") head.appendChild(el(x, "span", "shell-says-when", typeof when === "string" ? when : fill(x.W.box_checked, { t: x.time(x.now()) })));
    var hb = head.appendChild(el(x, "button", "shell-says-history", x.W.box_history)); hb.type = "button";
    hb.setAttribute("aria-expanded", st.history ? "true" : "false");
    hb.addEventListener("click", function () { st.history = !st.history; again() });

    var p = el(x, "p", "shell-says-text"), whys = {}, any = false, olds = [];
    statements.forEach(function (s) {
      var r = found[s.key], words = S.say(s, r);
      if (words === null || (r.state === "cant" && r.why === "bad")) { whys[r.why || "bad"] = true; return }   // a place with no count: never shown with a hole in it
      if (any) p.appendChild(x.doc.createTextNode(GAP));
      any = true;
      var on = st.open === s.key;
      var q = press(el(x, r.state === "false" ? "s" : "span", "shell-say shell-say-" + r.state + (on ? " shell-say-on" : ""), words), function () { st.open = on ? null : s.key; again() });
      q.setAttribute("aria-expanded", on ? "true" : "false");
      q.setAttribute("data-key", s.key);
      if (r.state !== "true") q.setAttribute("aria-label", words + " " + (r.state === "false" ? x.W.box_no_longer : x.W.box_cant));
      p.appendChild(q);
      var re = redone && redone[s.id];
      if (re) {
        var was = st.was === s.key, rb = p.appendChild(el(x, "button", "shell-say-redone", fill(x.W.box_rewritten_on, { d: x.day(new Date(re.at).toISOString()) }))); rb.type = "button";
        rb.setAttribute("aria-expanded", was ? "true" : "false");
        rb.addEventListener("click", function () { st.was = was ? null : s.key; again() });
        if (was) olds.push(re.prev);
      }
      if (r.state === "cant") { whys[r.why] = true }
    });
    if (any) e.appendChild(p);
    olds.forEach(function (w) { e.appendChild(el(x, "p", "shell-say-was")).appendChild(el(x, "s", "", String(w).replace(/\{\w+\}/g, "\u2026"))) });
    if (when !== "") Object.keys(whys).forEach(function (w) { e.appendChild(cant(x, w, tone === "cant")) });   // "": the box says why once

    if (st.open && by[st.open]) e.appendChild(behind(x, by[st.open], found, by, st, again));
    if (st.history) e.appendChild(history(x, statements, st));
    return e;
  }

  // what makes one sentence true: the sentences it rests on, or its counts and the records they count
  function behind(x, s, found, by, st, again) {
    var d = el(x, "div", "shell-behind"), r = found[s.key];
    if (r.state === "false") d.appendChild(el(x, "p", "shell-behind-state", r.why === "rests" ? x.W.box_why_rests : x.W.box_no_longer));
    if (Array.isArray(s.rests)) {
      d.appendChild(el(x, "p", "shell-behind-label", x.W.box_rests));
      var ul = d.appendChild(el(x, "ul", "shell-behind-rests"));
      s.rests.forEach(function (k) { if (by[k]) ul.appendChild(el(x, "li", "shell-say-" + found[k].state, S.say(by[k], found[k]) || x.W.box_cant)) });
      return d;
    }
    // its check names what it counts; the records are those of the left side, then everyone
    var left = s.check && s.check.left, names = Object.keys(r.counts || {}).filter(function (n) { return n !== "all" });
    names.sort(function (a, b) { return (b === left) - (a === left) });
    if (r.counts && "all" in r.counts) names.push("all");
    if (!names.length) return d;
    var pick = names.indexOf(st.count) >= 0 ? st.count : names[0], rows = (r.rows && r.rows[pick]) || [];
    var bar = d.appendChild(el(x, "div", "shell-chipbar"));
    names.forEach(function (n) {
      var b = bar.appendChild(el(x, "button", "shell-chip-press")); b.type = "button"; b.setAttribute("aria-pressed", n === pick ? "true" : "false");
      b.appendChild(el(x, "span", "", n === "all" ? x.L.all : plain(n))); b.appendChild(el(x, "b", "", r.counts[n].toLocaleString("en")));
      b.addEventListener("click", function () { st.count = n; again() });
    });
    var list = d.appendChild(el(x, "div", "shell-behind-rows")), most = st.more === s.key + " " + pick ? rows.length : SHOWN;
    rows.slice(0, most).forEach(function (row) {
      var a = list.appendChild(link(x, row.id, nameOf(x, row), "shell-behind-row")), t = s.question && s.question.time && row.body[s.question.time];
      if (t && x.full(t)) a.setAttribute("title", x.full(t));
    });
    if (rows.length > most) {
      var m = list.appendChild(el(x, "button", "shell-behind-more", fill(x.W.box_more, { n: (rows.length - most).toLocaleString("en") }))); m.type = "button";
      m.addEventListener("click", function () { st.more = s.key + " " + pick; again() });
    }
    return d;
  }

  // every answer that changed and every rewrite, newest first, read when it is unfolded
  function history(x, statements, st) {
    var ol = el(x, "ol", "shell-says-log"), ids = {};
    statements.forEach(function (s) { ids[s.id] = s });
    function bare(t) { return String(t || "").replace(/\{\w+\}/g, "…") }   // a wording, its numbers not filled
    function show(facts) {
      while (ol.firstChild) ol.removeChild(ol.firstChild);
      if (!facts.length) { ol.appendChild(el(x, "li", "shell-says-none", x.L.nothing_yet)); return }
      facts.slice(0, 30).forEach(function (f) {
        var b = f.body || {}, li = ol.appendChild(el(x, "li", "")), s = ids[f.id];
        li.appendChild(el(x, "time", "shell-says-when", x.full(b.at || f.at) || x.MISSING));
        var w = b.kind === "rewritten" ? ["going", x.W.box_rewritten] : b.state === "true" ? ["good", x.W.box_is_true] : b.state === "false" ? ["bad", x.W.box_no_longer] : ["cant", x.W.box_cant];
        li.appendChild(el(x, "span", "shell-says-mark shell-says-" + w[0], w[1]));
        var t = li.appendChild(el(x, "span", "shell-says-words"));
        if (b.kind === "rewritten") { if (b.prev) { t.appendChild(el(x, "s", "", bare(b.prev))); t.appendChild(x.doc.createTextNode(GAP)) } t.appendChild(x.doc.createTextNode(bare(b.text))); if (b.why) t.setAttribute("title", String(b.why)) }
        else t.textContent = (s && S.say(s, { counts: b.counts || {} })) || "";
      });
    }
    if (st.log) show(st.log);
    x.brain.factsOf(statements.map(function (s) { return s.id }), ["checked", "rewritten"]).then(function (f) { st.log = f; show(f) },
      function () { while (ol.firstChild) ol.removeChild(ol.firstChild); ol.appendChild(el(x, "li", "", x.W.box_why_refused)) });
    return ol;
  }

  return { draw: draw, latest: latest, cant: cant, link: link, nameOf: nameOf, el: el, fill: fill, plain: plain };
});
