/* Shell · head.js: a record's page head and its facts.
 *   head: ONE row, about 56 px: a 40 px photo or logo, else initials; the title over a one-line sub; its tags as chips at the right
 *   facts: ONE bordered card, a column per group (up to 3, first-seen order; no group: one unnamed column),
 *          each a 12 px heading over label and value rows; a value with `to` is a link, `pill` an outline pill, `image` an 18 px face
 *   fields: the facts marked aside, under the box, a label and value row each (120 px label column), the value drawn as the box draws it; facts given as one text stay one line
 * The ref press (Update) is not here: it lives in the page bar. On a phone the row wraps, the tags under the title.
 * head(doc, m, t): m {title, sub, image, square, facts: text | [{label, value, group, to, pill, dot, image, image_shape, aside, words}], chips: [{label, ref}]}
 *                  t {avatar(name, url, square, size), href(to) -> a safe address or null, refPress(doc, label, target, intent, cls, copiedKey), words: the Shell's labels}
 * Every value reaches the DOM as text (textContent), never as markup. No words of its own: they come in t.words. */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.shellHead = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";
  function has(v) { return typeof v === "string" ? v.trim() !== "" : typeof v === "number" || typeof v === "boolean" }
  function el(doc, parent, tag, cls, text) { var e = doc.createElement(tag); e.className = cls; if (text != null) e.textContent = String(text); if (parent) parent.appendChild(e); return e }
  // a fact's value: a link where it goes somewhere (to: a record or an address, made safe by t.href), a 20 px outline pill
  // where it is marked pill, with an 18 px avatar or logo before it where it has an image; else plain text
  function value(doc, r, t) {
    // words: "open=Open|done=Done", the Type's own words for a stored value (a stage, say), so a page never shows the stored one
    if (typeof r.words === "string" && has(r.value)) r = Object.assign({}, r, { value: String(r.words).split("|").reduce(function (w, x) { var i = x.indexOf("="); return i > 0 && x.slice(0, i) === String(r.value) ? x.slice(i + 1) : w }, r.value) });
    var dd = el(doc, null, "dd", "shell-fact-value"), pill = r.pill === true || r.pill === "on" || r.pill === "true";
    var host = pill ? el(doc, dd, "span", "shell-fact-pill") : dd;
    if (r.dot === true || r.dot === "on" || r.dot === "true") el(doc, host, "span", "shell-fact-dot").setAttribute("aria-hidden", "true");   // a small good dot (a Space)
    if (has(r.image) && t.avatar) { var a = t.avatar(String(r.value), r.image, r.image_shape === "square", 18); a.className += " shell-fact-face"; host.appendChild(a) }
    var to = has(r.to) && typeof t.href === "function" ? t.href(String(r.to)) : null;
    if (to) { var link = el(doc, host, "a", "shell-fact-link", r.value); link.setAttribute("href", String(to)); link.setAttribute("title", String(r.value)); if (/^https:/.test(String(to))) link.setAttribute("rel", "noopener noreferrer") }
    else el(doc, host, "span", "shell-fact-text", r.value);
    return dd;
  }
  function head(doc, m, t) {
    t = t || {}; var w = t.words || {}, page = el(doc, null, "div", "shell-page");
    var row = el(doc, page, "div", "shell-head");
    if (t.avatar) row.appendChild(t.avatar(m.title, m.image, !!m.square, 40));
    var names = el(doc, row, "div", "shell-head-names");
    el(doc, names, "h1", "shell-page-title", m.title);
    if (has(m.sub)) el(doc, names, "p", "shell-head-sub", m.sub);
    var chips = (m.chips || []).filter(function (r) { return r && has(r.label) && (has(r.ref) ? !!t.refPress : true) });
    if (chips.length) { var tags = el(doc, row, "div", "shell-head-tags");   // a chip with a ref: a view press; without one: a plain tag
      chips.forEach(function (r) { if (has(r.ref)) tags.appendChild(t.refPress(doc, r.label, String(r.ref), "view", "shell-ref-chip", "ref_copied_to")); else el(doc, tags, "span", "shell-head-tag", r.label) }) }
    if (m.shortcuts) page.appendChild(m.shortcuts);
    var f = m.facts;
    if (Array.isArray(f)) {
      var pairs = f.filter(function (r) { return r && has(r.label) && has(r.value) });
      // the facts box: ONE card, a column per group in first-seen order (no group: one unnamed column);
      // a fact marked aside goes to Fields, the 120 px label column under the box (extra fields)
      var cols = [], byGroup = {}, aside = [];
      pairs.forEach(function (r) {
        if (r.aside === true || r.aside === "on" || r.aside === "true") return aside.push(r);
        var g = has(r.group) ? String(r.group) : "";
        if (!byGroup.hasOwnProperty("k" + g)) { byGroup["k" + g] = { group: g, rows: [] }; cols.push(byGroup["k" + g]) }
        byGroup["k" + g].rows.push(r);
      });
      if (cols.length) {
        var box = el(doc, page, "div", "shell-facts shell-facts-" + Math.min(cols.length, 3));
        if (has(w.record_facts)) box.setAttribute("aria-label", String(w.record_facts));
        cols.forEach(function (c) {
          var col = el(doc, box, "div", "shell-facts-col");
          if (c.group) el(doc, col, "h2", "shell-facts-head", c.group);
          var dl = el(doc, col, "dl", "shell-facts-list");
          c.rows.forEach(function (r) { var d = el(doc, dl, "div", "shell-fact"); el(doc, d, "dt", "shell-fact-label", r.label); d.appendChild(value(doc, r, t)) });
        });
      }
      if (aside.length) {
        var fl = el(doc, page, "dl", "shell-fields");
        if (has(w.record_fields)) fl.setAttribute("aria-label", String(w.record_fields));
        aside.forEach(function (r) { var d = el(doc, fl, "div", "shell-field"); el(doc, d, "dt", "shell-field-label", r.label); var v = value(doc, r, t); v.className = "shell-field-value"; d.appendChild(v) });   // drawn as the box draws a value: to (the strict link), pill, dot, image
      }
    } else if (has(f)) el(doc, page, "p", "shell-page-facts", f);
    return page;
  }
  return { head: head };
});
