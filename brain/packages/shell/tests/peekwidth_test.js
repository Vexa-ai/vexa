// node brain/packages/shell/tests/peekwidth_test.js · the side panel's width: a grip on its left edge drags it, arrow keys move it, a double
// press gives its own width back; kept per browser; none on a phone
const fs = require("fs"), path = require("path");
const CW = require("./compiled.js");
const { mount } = require("../ui/sidebar.js");
const CONTRACT = JSON.parse(require("child_process").execFileSync("python3", ["-c", [
  "import sys, json; sys.path.insert(0, 'pkg/tests')", "from where import PACKAGES, SAMPLES", "from pkg.disk import from_disk",
  "from pkg.compiler import compile_package",
  "print(compile_package(from_disk(PACKAGES, SAMPLES), 'shell')['contracts/composition.v1/components.json'].decode())"].join("\n")], { cwd: path.resolve(__dirname, "../../../installer") }));
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok   " : "FAIL ") + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const L = CW.LABELS, S = CW.WORDS.sentences;
let El = function (tag) {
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
const store = {}; win.localStorage = { getItem: (k) => k in store ? store[k] : null, setItem: (k, v) => { store[k] = String(v) }, removeItem: (k) => { delete store[k] } };
win.innerWidth = 1440;
const vars = (e) => { e.style.setProperty = (k, v) => { e.style[k] = v }; e.style.removeProperty = (k) => { delete e.style[k] };
  e.style.getPropertyValue = (k) => e.style[k] || ""; Object.defineProperty(e, "offsetWidth", { get: () => parseInt(e.style["--shell-peek-w"], 10) || 440 }) };
const _El = El; El = function (t) { const e = _El(t); vars(e); return e };
const body = El("body"), doc = { body, documentElement: El("html"), defaultView: win, title: "", createElement: El, createElementNS: (ns, t) => El(t),
  createTextNode: (t) => { const n = El("#text"); n._text = String(t); return n }, addEventListener() {}, removeEventListener() {},
  querySelector: (q) => body.childNodes.filter((x) => x.cls.has(q.slice(1)))[0] || null, querySelectorAll: () => [], get activeElement() { return null } };
let copied = []; Object.defineProperty(globalThis, "navigator", { value: { clipboard: { writeText: (t) => { copied.push(t); return Promise.resolve() } } }, configurable: true });
global.setTimeout = () => 0; global.clearTimeout = () => {};
const all = (n, f, out = []) => { if (f(n)) out.push(n); n.childNodes.forEach((k) => all(k, f, out)); return out };
const root = El("div");
const f = mount(doc, root, { brain: {}, contract: CONTRACT, model: { entries: [], pins: null }, viewer: { id: "me" }, words: CW.WORDS, icons: CW.ICONS, write: () => Promise.resolve() });
store["shell.peek.width"] = "600";
f.peek(null, "s1", "?o=s1");
const aside = all(body, (x) => x.cls.has("shell-peek"))[0], g = aside && all(aside, (x) => x.cls.has("shell-peek-grip"))[0];
ok("the panel has a grip on its edge, a separator a keyboard reaches", !!g && g.getAttribute("role") === "separator" && g.getAttribute("aria-orientation") === "vertical" && g.tabIndex === 0 && g.getAttribute("aria-label") === L.peek_width, g && g.attrs);
ok("it opens at the width kept in this browser", aside.style["--shell-peek-w"] === "600px", aside.style);
const key = (k, shift) => { let stopped = false; g.ls.keydown({ key: k, shiftKey: !!shift, preventDefault() { stopped = true } }); return stopped };
ok("ArrowLeft widens it a step, and keeps it", key("ArrowLeft") && aside.style["--shell-peek-w"] === "624px" && store["shell.peek.width"] === "624", [aside.style, store]);
ok("ArrowRight narrows it", key("ArrowRight") && store["shell.peek.width"] === "600", store);
key("Home"); ok("never narrower than 360 px", store["shell.peek.width"] === "360", store);
key("End"); ok("never wider than 70% of the window", store["shell.peek.width"] === String(Math.round(1440 * 0.7)), store);
ok("other keys are the page's", key("a") === false, null);
g.ls.dblclick({ preventDefault() {} });
ok("a double press gives it its own width back, and forgets the kept one", !("--shell-peek-w" in aside.style) && !("shell.peek.width" in store), [aside.style, store]);
ok("its aria value says the width", g.getAttribute("aria-valuemin") === "360" && g.getAttribute("aria-valuenow") === "440", g.attrs);
const css = fs.readFileSync(path.join(__dirname, "../ui/shell.css"), "utf8");
ok("its width is the kept one, else its own", /\.shell-peek \{[^}]*width: var\(--shell-peek-w, clamp\(380px, 34vw, 520px\)\)/.test(css), null);
ok("a phone: no grip, never sized", /@media \(max-width: 700px\) \{ \.shell-peek \{ width: clamp\(380px, 34vw, 520px\); \} \.shell-peek-grip \{ display: none; \} \}/.test(css), null);
const SB = fs.readFileSync(path.join(__dirname, "../ui/sidebar.js"), "utf8");
ok("a sized panel sits beside the page while the page keeps its room (reflows, never covered)", /\(peeked\.sized \|\| [^?;]+ \? PEEK_KEEP : PAGE_ROOM\)/.test(SB), null);
// ONE side panel: opened while the page's own side drawer is open, the record
// takes its place: a Back press named as that drawer, the drawer hidden by the style sheet while it is open, and given back on close
const own = El("aside"); own.className = "shell-dock shell-drawer shell-dock-side"; const oh = El("div"); oh.className = "shell-drawer-head"; oh.textContent = "Transcript";
own.querySelector = (q) => q === ".shell-drawer-head" ? oh : null; own.appendChild(oh);
const closeBtn = all(aside, (x) => x.cls.has("shell-dock-tool"))[0]; closeBtn.ls.click();   // the first panel closes
body.appendChild(own);
const q0 = doc.querySelector; doc.querySelector = (q) => q === ".shell-dock-side:not(.shell-peek)" ? own : q0(q);
f.peek(null, "s2", "?o=s2");
const aside2 = all(body, (x) => x.cls.has("shell-peek"))[0], back = aside2 && all(aside2, (x) => x.cls.has("shell-peek-back"))[0];
ok("one panel: a Back press, named as the drawer it took the place of", !!back && back.textContent === "Transcript" && back.getAttribute("aria-label") === L.back + " Transcript", back && back.attrs);
ok("one panel: while open, the page's own side drawer is hidden", body.cls.has("shell-peek-on"), [...body.cls]);
back.ls.click();
ok("one panel: Back closes it and the drawer is there again", !body.cls.has("shell-peek-on") && !all(body, (x) => x.cls.has("shell-peek")).length && own.parentNode === body, [...body.cls]);
ok("one panel: the style sheet hides the page's side drawer while a record is open", /body\.shell-peek-on \.shell-dock-side:not\(\.shell-peek\) \{ display: none; \}/.test(css), null);
console.log(fails ? "peekwidth FAILED " + fails : "peekwidth all passed"); process.exit(fails ? 1 : 0);
