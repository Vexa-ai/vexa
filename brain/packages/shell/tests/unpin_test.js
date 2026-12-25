// node brain/packages/shell/tests/unpin_test.js · a pinned page's cross in the sidebar: a press takes the page out of the sidebar at
// once and writes the unlink from the viewer's Pins, then reads the sidebar again
const path = require("path");
const CW = require("./compiled.js");
const { mount } = require("../ui/sidebar.js");
const CONTRACT = JSON.parse(require("child_process").execFileSync("python3", ["-c", [
  "import sys, json; sys.path.insert(0, 'pkg/tests')", "from where import PACKAGES, SAMPLES", "from pkg.disk import from_disk",
  "from pkg.compiler import compile_package",
  "print(compile_package(from_disk(PACKAGES, SAMPLES), 'shell')['contracts/composition.v1/components.json'].decode())"].join("\n")], { cwd: path.resolve(__dirname, "../../../installer") }));
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok   " : "FAIL ") + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const under = (n, f, out = []) => { n.childNodes.forEach((k) => { if (f(k)) out.push(k); under(k, f, out) }); return out };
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
    removeChild(c) { this.childNodes = this.childNodes.filter((x) => x !== c); c.parentNode = null; return c },
    replaceChild(n, o) { const i = this.childNodes.indexOf(o); if (n.parentNode) n.parentNode.removeChild(n); n.parentNode = this; if (i >= 0) { this.childNodes[i] = n; o.parentNode = null } else this.childNodes.push(n); return o }, remove() { if (this.parentNode) this.parentNode.removeChild(this) },
    addEventListener(t, f) { this.ls[t] = f }, removeEventListener() {}, querySelector() { return null }, querySelectorAll(q) { return q === "li.shell-pinned > .shell-unpin" ? under(this, (x) => x.cls.has("shell-unpin") && !!x.parentNode && x.parentNode.tagName === "LI" && x.parentNode.cls.has("shell-pinned")) : [] },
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
Object.defineProperty(globalThis, "navigator", { value: { clipboard: { writeText: () => Promise.resolve() } }, configurable: true });
const PINS = "01a00000-0000-7000-8000-0000000000a1", PAGE = "01a00000-0000-7000-8000-0000000000b2";
const model = { pins: PINS, entries: [{ label: "Seed plan", pin: "pinned", id: PAGE, kind: "Space", from: [PINS] }] };
const writes = []; let reads = 0;
const root = El("div");
mount(doc, root, { brain: {}, contract: CONTRACT, model: model, viewer: { id: "me" }, words: CW.WORDS, icons: CW.ICONS,
  write: (ops) => { writes.push(ops); return Promise.resolve() }, pinned: () => { reads++; return null } });
(async function () {
  for (let i = 0; i < 5; i++) await new Promise((r) => setImmediate(r));   // the sidebar draws once its model is read
  const pinnedRows = () => under(root, (x) => x.tagName === "LI" && x.cls.has("shell-pinned"));
  const cross = under(root, (x) => x.cls.has("shell-unpin"))[0];
  ok("the pinned page is in the sidebar, with its cross", pinnedRows().length === 1 && !!cross && !!cross.ls.click, pinnedRows().length);
  if (cross && cross.ls.click) cross.ls.click({ preventDefault() {}, stopPropagation() {} });
  for (let i = 0; i < 5; i++) await new Promise((r) => setImmediate(r));
  ok("a press writes the unlink of that page from the viewer's Pins", writes.length === 1 && writes[0].length === 1 && writes[0][0].op === "unlink" && writes[0][0].src === PINS && writes[0][0].dst === PAGE, writes);
  ok("the page leaves the sidebar at once", pinnedRows().length === 0, pinnedRows().length);
  ok("then the sidebar is read again", reads >= 1, reads);
  console.log(fails ? fails + " failed" : "unpin all passed");
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.log("FAIL " + (e && e.stack)); process.exit(1) });
