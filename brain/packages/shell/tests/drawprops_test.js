// node brain/packages/shell/tests/drawprops_test.js · refs' drawing props (cover, clamp, names, group_by=day), each
// off unless the page's data turns it on, and a titled section's “more” link at the title's right. Through C.draw with the compiled
// contract and the catalog's check. Test data only.
const path = require("path"), { execFileSync } = require("child_process");
require("./compiled.js");
const C = require("../ui/compose.js"), CAT = require("../ui/catalog.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
function El(tag) { const e = { tagName: tag, children: [], attrs: {}, cls: new Set(), parentNode: null, ls: {}, _t: "", hidden: false, style: {},
  get className() { return [...this.cls].join(" ") }, set className(v) { this.cls = new Set(String(v).split(/\s+/).filter(Boolean)) },
  get classList() { const s = this; return { add: (c) => s.cls.add(c), remove: (c) => s.cls.delete(c), contains: (c) => s.cls.has(c), toggle: (c, on) => on === false ? s.cls.delete(c) : s.cls.add(c) } },
  get childNodes() { return this.children },
  get textContent() { return this._t + this.children.map((c) => c.textContent).join("") }, set textContent(v) { this._t = String(v); this.children = [] },
  set innerHTML(v) {}, get firstChild() { return this.children[0] || null },
  setAttribute(k, v) { this.attrs[k] = String(v) }, getAttribute(k) { return k in this.attrs ? this.attrs[k] : null }, removeAttribute(k) { delete this.attrs[k] }, hasAttribute(k) { return k in this.attrs },
  appendChild(c) { if (c.parentNode && c.parentNode.children) c.parentNode.children = c.parentNode.children.filter((x) => x !== c); c.parentNode = this; this.children.push(c); return c },
  insertBefore(c, ref) { this.appendChild(c); const i = this.children.indexOf(ref); if (i >= 0) { this.children.pop(); this.children.splice(i, 0, c) } return c }, remove() {},
  addEventListener(t, f) { this.ls[t] = f }, removeEventListener() {},
  querySelector(sel) { return find(this, sel.replace(/^\./, ""), true) }, querySelectorAll() { return [] } }; return e }
const body = { getAttribute: (k) => k === "data-shell-home" ? home : null }; let home = null;
const doc = { createElement: El, createTextNode: (t) => ({ textContent: String(t) }), body };
function find(e, c, below) { if (!below && e && e.cls && e.cls.has(c)) return e; return ((e && e.children) || []).map((x) => find(x, c)).find(Boolean) || null }
const all = (e, c, out = []) => { if (e.cls && e.cls.has(c)) out.push(e); (e.children || []).forEach((x) => all(x, c, out)); return out };
const OPEN = path.resolve(__dirname, "../../../installer");
const K = JSON.parse(execFileSync("python3", ["-c", ["import sys, json; sys.path.insert(0, 'pkg/tests')", "from where import PACKAGES, SAMPLES",
  "from pkg.disk import from_disk", "from pkg.compiler import compile_package",
  "v = compile_package(from_disk(PACKAGES, SAMPLES), 'shell')['contracts/composition.v1/components.json']", "print(v.decode() if isinstance(v, bytes) else v)"].join("\n")], { cwd: OPEN, maxBuffer: 64 << 20 }).toString());
const comp = (kids) => ({ v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "T" }, kids } });
const S1 = "11111111-2222-4333-8444-555555555555", S2 = "22222222-2222-4333-8444-555555555555", S3 = "33333333-2222-4333-8444-555555555555";
const cards = [{ key: S1, name: "Alpha", line: "A long line about it", links: "[[Priya|" + S2 + "]], [[Leo|" + S3 + "]]", foot: "Last call: Thu" },
               { key: S2, name: "Beta", line: "Short" }];
const B = { ask: async () => ({}), href: (k) => "?o=" + k };
(async () => {
  for (const k of ["cover", "clamp", "names", "group_by"]) ok("contract: refs takes " + k, !!(K.components.refs && K.components.refs.props[k]), K.components.refs && Object.keys(K.components.refs.props));
  const page = (p) => comp([{ c: "section", p: { title: "S" }, kids: [{ c: "refs", p: Object.assign({ items: cards, look: "cards" }, p) }] }]);
  ok("check: the four props pass, in their own values", C.check(page({ cover: "tone", clamp: "line=2|links=1", names: "plain", group_by: "day" }), K).length === 0, C.check(page({ cover: "tone" }), K));
  ok("catalog: a value outside them misfits", !!CAT.page(page({ cover: "red" }).page).length && !!CAT.page(page({ clamp: "line=9" }).page).length && !!CAT.page(page({ group_by: "week" }).page).length);
  let d = await C.draw(doc, page({}), K, B, "x");
  ok("off by default: no band, no clamp, no day labels", all(d.el, "shell-ref-cover").length === 0 && all(d.el, "shell-clamp").length === 0 && all(d.el, "shell-ref-day-label").length === 0);
  d = await C.draw(doc, page({ cover: "tone" }), K, B, "x");
  const bands = all(d.el, "shell-ref-cover");
  ok("cover=tone: a band on each card, its own tone, the same for the same record", bands.length === 2 && bands.every((b) => [...b.cls].some((c) => /^shell-tone-[1-5]$/.test(c))) && bands[0].parentNode.children[0] === bands[0], bands.map((b) => b.className));
  d = await C.draw(doc, page({ cover: "none" }), K, B, "x"); ok("cover=none: no band, and the list says none (so the home's own band goes too)", all(d.el, "shell-ref-cover").length === 0 && all(d.el, "shell-ref-cards-nocover").length === 1);
  { const css = require("fs").readFileSync(path.join(__dirname, "../ui/shell.css"), "utf8");
    ok("css: a named cover replaces the home's own band, none removes it", /\.shell-ref-cards-cover a\.shell-ref-card::before, \.shell-ref-cards-nocover a\.shell-ref-card::before \{ content: none !important; \}/.test(css)) }
  d = await C.draw(doc, page({ clamp: "line=2|foot=1|bogus" }), K, B, "x");
  ok("clamp: line two lines, foot one, a bad part ignored", all(d.el, "shell-clamp-2").every((x) => x.cls.has("shell-ref-line")) && all(d.el, "shell-clamp-2").length === 2 && all(d.el, "shell-clamp-1").length === 1 && find(d.el, "shell-clamp-1").cls.has("shell-ref-foot"));
  ok("clamp: the whole text on hover", find(d.el, "shell-clamp-2").getAttribute("title") === "A long line about it");
  d = await C.draw(doc, page({ names: "plain" }), K, B, "x");
  ok("names=plain: linked records as words, no links, off a home too", !!find(d.el, "shell-ref-links-quiet") && find(d.el, "shell-ref-links-quiet").textContent === "Priya, Leo");
  home = "on"; d = await C.draw(doc, page({ names: "links" }), K, B, "x");
  ok("names=links: links even on a home", !find(d.el, "shell-ref-links-quiet") && !!find(d.el, "shell-ref-links"));
  d = await C.draw(doc, page({}), K, B, "x"); ok("unset on a home: words, as before", !!find(d.el, "shell-ref-links-quiet")); home = null;
  const calls = [{ key: S1, name: "Call 1", at: "2026-12-16T10:00:00Z" }, { key: S2, name: "Call 2", at: "2026-12-16T08:00:00Z" }, { key: S3, name: "Call 3", at: "2026-12-14T09:00:00Z" }];
  d = await C.draw(doc, comp([{ c: "section", p: { title: "Past" }, kids: [{ c: "refs", p: { items: calls, group_by: "day" } }] }]), K, B, "x");
  const days = all(d.el, "shell-ref-day");
  ok("group_by=day: a group a day, in the order given, each its label then its rows", days.length === 2 && all(days[0], "shell-ref").length === 2 && all(days[1], "shell-ref").length === 1 && days.every((g) => find(g, "shell-ref-day-label")), days.map((g) => g.textContent));
  ok("group_by=day: the label is the day, as every day reads", all(d.el, "shell-ref-day-label").map((x) => x.textContent).join("|") === ["2026-12-16T10:00:00Z", "2026-12-14T09:00:00Z"].map((t) => require("../ui/when.js").day(t)).join("|"));
  const own = [{ key: S1, name: "Edited today, held the 14th", at: "2026-12-16T10:00:00Z", day: "2026-12-14T09:00:00Z" }, { key: S2, name: "Held the 14th too", at: "2026-12-16T11:00:00Z", day: "2026-12-14T15:00:00Z" }];
  d = await C.draw(doc, comp([{ c: "section", p: { title: "Own" }, kids: [{ c: "refs", p: { items: own, group_by: "day" } }] }]), K, B, "x");
  ok("group_by=day: a row's own day wins over its at (its last edit)", all(d.el, "shell-ref-day").length === 1 && find(d.el, "shell-ref-day-label").textContent === require("../ui/when.js").day("2026-12-14T09:00:00Z"), all(d.el, "shell-ref-day-label").map((x) => x.textContent));
  d = await C.draw(doc, comp([{ c: "section", p: { title: "Cards" }, kids: [{ c: "refs", p: { items: calls, group_by: "day", look: "cards" } }] }]), K, B, "x");
  ok("group_by=day keeps the look inside each day", all(d.el, "shell-ref-cards").length === 2);
  // the heading: a titled section's more link is not the link-only heading's
  d = await C.draw(doc, comp([{ c: "section", p: { title: "Action points", look: "plain", more: "All actions", more_href: "#acts" }, kids: [] }, { c: "section", p: { title: "", look: "plain", more: "Go", more_href: "#home" }, kids: [] }]), K, B, "x");
  const hs = all(d.el, "shell-section").map((x) => find(x, "shell-title", true));
  ok("heading: a titled one is no shell-title-none; an untitled one is", hs.length === 2 && !hs[0].cls.has("shell-title-none") && hs[1].cls.has("shell-title-none"), hs.map((h) => h.className));
  const css = require("fs").readFileSync(path.join(__dirname, "../ui/shell.css"), "utf8");
  { const ic = [{ key: S1, name: "Launch", cover_icon: "rocket", cover_badge: "Shared \u00b7 7" }, { key: S2, name: "Odd", cover_icon: "constructor", cover_badge: "" }];
    d = await C.draw(doc, comp([{ c: "section", p: { title: "Covers" }, kids: [{ c: "refs", p: { items: ic, look: "cards", cover: "tone" } }] }]), K, B, "x");
    const ms = all(d.el, "shell-ref-cover-marks");
    ok("cover_icon: the Shell's own icon on the band, cover_badge its words", ms.length === 1 && all(ms[0], "shell-icon-rocket").length === 1 && find(ms[0], "shell-ref-cover-badge").textContent === "Shared \u00b7 7", ms.map((m) => m.className));
    ok("cover_icon: a name not in the Shell's set (constructor) draws nothing", all(d.el, "shell-icon-constructor").length === 0);
    d = await C.draw(doc, comp([{ c: "section", p: { title: "Covers" }, kids: [{ c: "refs", p: { items: ic, look: "cards", cover: "none" } }] }]), K, B, "x");
    ok("cover=none: no marks either", all(d.el, "shell-ref-cover-marks").length === 0) }
  ok("css: the data's clamp wins over a look's own (!important on each)", [1, 2, 3, 4, 5].every((n) => new RegExp("\\.shell-clamp-" + n + " \\{ -webkit-line-clamp: " + n + " !important; \\}").test(css)));
  ok("css: only an untitled heading's link drops its float (never :first-child, which a titled heading's link also is)", /\.shell-title-none > \.shell-section-more \{ float: none; \}/.test(css) && !/shell-section-more:first-child/.test(css));
  console.log(fails ? fails + " failed" : "all ok"); process.exitCode = fails ? 1 : 0;
})();
