// node brain/packages/shell/tests/pagebar_test.js · the page bar: the path, a spacer, then copy ref (view),
// Update (update; warn while the record says sources are overdue), Pin, Share (space); every press copies its ref and says so
const fs = require("fs"), path = require("path");
const CW = require("./compiled.js");
const { mount } = require("../ui/sidebar.js");
const CONTRACT = JSON.parse(require("child_process").execFileSync("python3", ["-c", [
  "import sys, json; sys.path.insert(0, 'pkg/tests')", "from where import PACKAGES, SAMPLES", "from pkg.disk import from_disk",
  "from pkg.compiler import compile_package",
  "print(compile_package(from_disk(PACKAGES, SAMPLES), 'shell')['contracts/composition.v1/components.json'].decode())"].join("\n")], { cwd: path.resolve(__dirname, "../../../installer") }));
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok   " : "FAIL ") + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const L = CW.LABELS, S = CW.WORDS.sentences;
function El(tag) {
  const e = { tagName: String(tag).toUpperCase(), childNodes: [], attrs: {}, cls: new Set(), parentNode: null, ls: {}, style: {}, hidden: false, dataset: {},
    get children() { return this.childNodes }, get firstChild() { return this.childNodes[0] || null },
    get nextSibling() { const p = this.parentNode; return p ? p.childNodes[p.childNodes.indexOf(this) + 1] || null : null },
    get className() { return [...this.cls].join(" ") }, set className(v) { this.cls = new Set(String(v).split(/\s+/).filter(Boolean)) },
    get classList() { const s = this; return { add: (...c) => c.forEach((x) => s.cls.add(x)), remove: (...c) => c.forEach((x) => s.cls.delete(x)),
      toggle: (c, on) => { if (on === undefined ? !s.cls.has(c) : on) s.cls.add(c); else s.cls.delete(c) }, contains: (c) => s.cls.has(c) } },
    _text: "", get textContent() { return this._text + this.childNodes.map((k) => k.textContent).join("") }, set textContent(v) { this._text = String(v); this.childNodes = [] },
    set innerHTML(v) { e.html = true }, get innerHTML() { return "" },
    setAttribute(k, v) { this.attrs[k] = String(v) }, getAttribute(k) { return k in this.attrs ? this.attrs[k] : null }, removeAttribute(k) { delete this.attrs[k] }, hasAttribute(k) { return k in this.attrs },
    appendChild(c) { if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; this.childNodes.push(c); return c },
    insertBefore(c, r) { if (!r) return this.appendChild(c); if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; this.childNodes.splice(this.childNodes.indexOf(r), 0, c); return c },
    removeChild(c) { this.childNodes = this.childNodes.filter((x) => x !== c); c.parentNode = null; return c }, remove() { if (this.parentNode) this.parentNode.removeChild(this) },
    addEventListener(t, f) { this.ls[t] = f }, removeEventListener() {}, querySelector() { return null }, querySelectorAll() { return [] },
    closest() { return null }, matches() { return false }, focus() {}, contains() { return false }, getBoundingClientRect() { return { width: 0, height: 0, top: 0, left: 0 } } };
  return e;
}
const win = { matchMedia: () => ({ matches: false, addEventListener() {} }), localStorage: { getItem: () => null, setItem() {} }, addEventListener() {}, removeEventListener() {}, scrollTo() {},
  requestAnimationFrame: (f) => 0, getComputedStyle: () => ({}) };
const body = El("body"), doc = { body, documentElement: El("html"), defaultView: win, title: "", createElement: El, createElementNS: (ns, t) => El(t),
  createTextNode: (t) => { const n = El("#text"); n._text = String(t); return n }, addEventListener() {}, removeEventListener() {},
  querySelector: (q) => body.childNodes.filter((x) => x.cls.has(q.slice(1)))[0] || null, querySelectorAll: () => [], get activeElement() { return null } };
let copied = []; Object.defineProperty(globalThis, "navigator", { value: { clipboard: { writeText: (t) => { copied.push(t); return Promise.resolve() } } }, configurable: true });
global.setTimeout = () => 0; global.clearTimeout = () => {};
const all = (n, f, out = []) => { if (f(n)) out.push(n); n.childNodes.forEach((k) => all(k, f, out)); return out };
const root = El("div");
const f = mount(doc, root, { brain: {}, contract: CONTRACT, model: { entries: [], pins: null }, viewer: { id: "me" }, words: CW.WORDS, icons: CW.ICONS, write: () => Promise.resolve() });
const top = all(root, (x) => x.tagName === "HEADER")[0];
const presses = () => all(top, (x) => x.tagName === "BUTTON" && !x.hidden && !x.cls.has("shell-top-find") && !all(top, (p) => p.hidden && p !== x).some((p) => all(p, (k) => k === x).length));
const PAGE = { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "Indigo" }, kids: [] } };
const show = (crumb) => Promise.resolve(f.show(PAGE, "rec1", crumb)).catch((e) => { ok("the page draws", false, String(e && e.stack)) });

(async function () {
  await show({ label: "Spaces", ref: "Space", stale: 0 });
  const PHONE = ["shell-top-title", "shell-icon-btn shell-top-find"];   // the phone top bar's title and search, not the page bar's
  const order = top.childNodes.map((k) => k.className).filter((c) => !PHONE.includes(c));
  ok("the bar: the path, a spacer, the presses, Pin, then Share",
     order.join() === "shell-crumbs,shell-bar-gap,shell-ref-slot,shell-pin-btn,shell-ref-slot", order);
  const ps = presses(), names = ps.map((b) => b.getAttribute("aria-label") || b.textContent);
  ok("left to right: Copy ref, Update, Pin, Share", names.join("|") === [L.copy_ref, L.ref_update, L.pin_page, L.share_page].join("|"), names);
  ok("the words are the Shell's", L.copy_ref === "Copy ref" && L.share_page === "Share", [L.copy_ref, L.share_page]);
  const refs = ps.map((b) => b.getAttribute("data-ref"));
  ok("their refs: view, update, (Pin has none), space", refs.join() === "@vexa/rec1/view,@vexa/rec1/update,,@vexa/rec1/space", refs);
  ok("each glyph is drawn as DOM, never markup", ps.every((b) => !b.html) && all(top, (x) => x.tagName === "SVG").length >= 3, null);
  ok("no warn while no source is overdue", !ps[1].cls.has("shell-bar-warn"), ps[1].className);
  copied = [];
  for (const b of [ps[0], ps[1], ps[3]]) { b.ls.click({ preventDefault() {}, stopPropagation() {} }); await new Promise((r) => setImmediate(r)) }
  ok("each press copies a line carrying its ref, never the bare ref", copied.length === 3 && ["view", "update", "space"].every((i, k) => copied[k].includes("@vexa/rec1/" + i) && copied[k] !== "@vexa/rec1/" + i), copied);
  const pill = doc.querySelector(".shell-cpt");
  ok("and the pill says so, in the Shell's words: Share's (intent space)", !!pill && pill.textContent === S.ref_copied_space.replace("{agent}", S.ref_agents.split(", ").join("")), pill && pill.textContent);

  await show({ label: "Spaces", ref: "Space", stale: 3 });
  let up = presses()[1];
  ok("stale > 0: Update turns warn", up.cls.has("shell-bar-warn"), up.className);
  ok("its tip says how many, in the Shell's sentence", up.getAttribute("title") === S.sources_overdue.replace("{n}", "3") && /^3 sources are overdue/.test(up.getAttribute("title")), up.getAttribute("title"));
  await show({ label: "Spaces", ref: "Space", stale_detail: [{ a: 1 }, { b: 2 }] });
  up = presses()[1];
  ok("no number, but a stale_detail list: its count", up.cls.has("shell-bar-warn") && /^2 sources/.test(up.getAttribute("title")), up.getAttribute("title"));
  await show({ label: "Spaces", ref: "Space", stale: true, stale_detail: "two" });
  ok("neither a number nor a list: no warn", !presses()[1].cls.has("shell-bar-warn"), presses()[1].className);
  await show({ stale: 5 });
  ok("a record with no entry: no empty crumb (its title alone), the warn still read", all(top, (x) => x.tagName === "LI").length === 1 && presses()[1].cls.has("shell-bar-warn"), null);

  { const src = fs.readFileSync(path.join(__dirname, "../ui/sidebar.js"), "utf8");
    const a = src.indexOf("function press(word"), bar = src.slice(a, src.indexOf("const content = app.appendChild", a));
    ok("the bar's words go in through textContent only, never markup", !/innerHTML|insertAdjacentHTML|outerHTML/.test(bar), null);
    ok("no words written in the bar's code", !/"(Copy ref|Share|Update|New view|Pinned|Claude|ChatGPT)"/.test(bar) && !/sources are overdue/.test(bar), null);
    ok("no type-name branches in the bar", !/kind\s*[!=]==?\s*["\x27]|"(Person|Company|Space|Deal|Meeting)"/.test(bar), null); }
  console.log(fails ? fails + " failed" : "pagebar all passed"); process.exit(fails ? 1 : 0);
})();
