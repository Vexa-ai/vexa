// node brain/packages/shell/tests/braces_toast_fold_test.js · three drawing rules:
// 1. every brace of shell.css closes, so the page bar's, the sidebar's and the record head's rules apply at every width and not
//    inside a media query left open; the page bar's glyph says its size itself (14 px)
// 2. the copy toast (.shell-cpt, position: fixed) and a ref card's in-flow pill (.shell-ref-pill) have a class each
// 3. packages that say no under: with none anywhere, Settings' fold stays closed on their pages
const fs = require("fs"), path = require("path");
require("./compiled.js");
const { drawSidebar } = require("../ui/sidebar.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const css = fs.readFileSync(path.join(__dirname, "../ui/shell.css"), "utf8");
const bare = css.replace(/\/\*[\s\S]*?\*\//g, "");

// 1 · every brace closes; the page bar rules sit at the top level, not inside a media query
{ let d = 0, neg = false; for (const c of bare) { if (c === "{") d++; if (c === "}") d--; if (d < 0) neg = true }
  ok("shell.css: every { has its }", d === 0 && !neg, d); }
function depthAt(sel) { const i = bare.indexOf(sel); let d = 0; for (const c of bare.slice(0, i)) { if (c === "{") d++; if (c === "}") d-- } return i < 0 ? -1 : d }
ok("the page bar's svg rule (14 px) applies at every width", depthAt(".shell-bar-btn svg { width: 14px; height: 14px;") === 0, depthAt(".shell-bar-btn svg"));
ok("the page bar press is inline-flex at every width (glyph beside its word)", depthAt(".shell-bar-btn { display: inline-flex;") === 0);
ok("the sidebar's primitives rules apply on a desktop", depthAt(".shell-prims {") === 0);
ok("the record head rules apply on a desktop", depthAt(".shell-head { display: flex; align-items: center; gap: var(--s3); min-height: 56px; }") === 0);
const sb = fs.readFileSync(path.join(__dirname, "../ui/sidebar.js"), "utf8");
ok("a page bar glyph says 14 px itself", /g\.setAttribute\("width", "14"\); g\.setAttribute\("height", "14"\)/.test(sb));

// 2 · the copy toast has its own class; the card pill stays in flow
const pillRules = bare.match(/(^|\})\s*\.shell-ref-pill\s*\{[^}]*\}/g) || [];
ok("no .shell-ref-pill rule is position: fixed", pillRules.length > 0 && pillRules.every((r) => !/position:\s*fixed/.test(r)), pillRules);
ok("the toast's own class is the fixed one", /\.shell-cpt\s*\{[^}]*position:\s*fixed/.test(bare));
// 3 · Settings' fold on pages of packages that say no under
function fakeDoc() {
  function node(tag) { return { tag: tag, kids: [], attrs: {}, className: "", textContent: "",
    appendChild: function (k) { this.kids.push(k); return k }, setAttribute: function (k, v) { this.attrs[k] = v } } }
  return { createElement: node, createElementNS: function (ns, tag) { return node(tag) } };
}
// Settings' fold as its page's closed group holds it (the sidebar shows one row, never the list): the same node, taken in sight
function onPage(nav) { (function go(n) { if (/shell-settings-fold/.test(n.className || "")) n.hidden = false; (n.kids || []).forEach(go) })(nav); return nav }
function all(n, f, out) { out = out || []; if (n.hidden === true) return out;   // out of sight (a shut fold: Settings)
  if (f(n)) out.push(n); (n.kids || []).forEach(function (k) { all(k, f, out) }); return out }
const href = (e) => "?l=" + e.package + ":" + (e.list || e.kind);
const E = (label, pkg, kind, under) => Object.assign({ label, pin: "shown", package: pkg, kind }, under ? { under } : {});
const settings = { label: "Settings", pin: "fixed", package: "Shell", list: "settings", last: true };
const pin = { label: "Launch", pin: "pinned", id: "p1", kind: "Space" };
const folds = (nav) => all(nav, (x) => x.className === "shell-fold-item").map((x) => x.attrs["data-fold-key"]);
const cur = (nav) => all(nav, (x) => x.attrs && x.attrs["aria-current"] === "page").map((x) => x.attrs["data-prim"] || x.attrs["data-list"] || x.attrs["data-fold-key"]);
{ const old = { entries: [E("People", "People", "Person"), E("Companies", "People", "Company"), E("Notes", "Notes", "Note"), pin, settings] };
  const nav = drawSidebar(fakeDoc(), old, { href, active: "People:Person" });
  ok("no under anywhere (an older install): a People page leaves Settings closed, nothing listed under it", folds(nav).length === 0, folds(nav));
  ok("and Settings is not current there", cur(nav).indexOf("settings") < 0, cur(nav));
  ok("no primitive with nothing under it is drawn, and Pinned still is", all(nav, (x) => x.className === "ni shell-prim" && !!x.attrs["data-prim"]).length === 0 && all(nav, (x) => /shell-pinned-label/.test(x.className)).length === 1);
  const onSet = onPage(drawSidebar(fakeDoc(), old, { href, active: "Shell:settings" }));
  ok("Settings' own page still lists them in its group", folds(onSet).indexOf("People:Person") >= 0, folds(onSet)); }
{ const now = { entries: [E("People", "People", "Person", "crm"), E("Companies", "People", "Company", "crm"), E("Extras", "Extra", "Item"), pin, settings] };
  const onP = drawSidebar(fakeDoc(), now, { href, active: "People:Person" });
  ok("with under (newer packages): a People page lights its own group, one row, not Settings", cur(onP).indexOf("crm") >= 0 && cur(onP).indexOf("settings") < 0 && folds(onP).indexOf("People:Person") < 0 && folds(onP).indexOf("Extra:Item") < 0, [cur(onP), folds(onP)]);
  const onA = drawSidebar(fakeDoc(), now, { href, active: "Extra:Item" });
  // Settings stays one row at the foot there, current; its own page opens the fold
  ok("an entry its package leaves to Settings: Settings current, one row", cur(onA).indexOf("settings") >= 0 && folds(onA).indexOf("Extra:Item") < 0, [cur(onA), folds(onA)]);
  ok("and Settings' own page lists it", folds(onPage(drawSidebar(fakeDoc(), now, { href, active: "Shell:settings" }))).indexOf("Extra:Item") >= 0); }

// the toast last: its words (setWords) replace the compiled ones the sidebar reads
{ const C = require("../ui/compose.js"), W = require("../ui/words.js");
  W.setWords({ labels: { copied: "Copied" }, sentences: { ref_at: "@vexa", ref_copied: "Copied" }, missing: "—" });
  function El(tag) { return { tagName: tag, children: [], attrs: {}, cls: new Set(), parentNode: null, ls: {},
    get className() { return [...this.cls].join(" ") }, set className(v) { this.cls = new Set(String(v).split(/\s+/).filter(Boolean)) },
    get classList() { const s = this; return { add: (c) => s.cls.add(c), contains: (c) => s.cls.has(c) } },
    setAttribute(k, v) { this.attrs[k] = String(v) }, getAttribute(k) { return this.attrs[k] },
    appendChild(c) { c.parentNode = this; this.children.push(c); return c }, removeChild(c) { this.children = this.children.filter((x) => x !== c); c.parentNode = null },
    addEventListener(t, f) { this.ls[t] = f } } }
  const find = (n, c) => n.cls && n.cls.has(c) ? n : n.children.map((k) => find(k, c)).filter(Boolean)[0] || null;
  const body = El("body"), doc = { body, createElement: El, querySelector: (q) => find(body, q.slice(1)) };
  const card = body.appendChild(El("span")); card.className = "shell-ref-pill"; card.textContent = "1000";   // a card's own value
  Object.defineProperty(globalThis, "navigator", { value: { clipboard: { writeText: () => Promise.resolve() } }, configurable: true });
  global.setTimeout = () => 0;
  ok("before any copy: no toast", !doc.querySelector(".shell-cpt"));
  C.refPress(doc, "Update", "x1", "update").ls.click({ preventDefault() {}, stopPropagation() {} });
  new Promise((r) => setImmediate(r)).then(() => {   // the copy waits on the job's filing
    const t = doc.querySelector(".shell-cpt");
    ok("a copy draws the toast with the copied words, never a value", t && t.children.map((k) => k.textContent).join("") === "Copied", t && t.children.map((k) => k.textContent));
    ok("the copy leaves the card's pill where it was", card.parentNode === body && card.textContent === "1000");
    done();
  });
}

let pending = 1;
function done() { if (--pending) return; console.log(fails ? fails + " failed" : "all passed"); process.exitCode = fails ? 1 : 0 }
