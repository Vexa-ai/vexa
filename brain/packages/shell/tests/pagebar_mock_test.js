// node brain/packages/shell/tests/pagebar_mock_test.js · the page bar: Share last, the copied pill (.shell-cpt),
// Update's tips, the upright pin, the size of its buttons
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

const css = fs.readFileSync(path.join(__dirname, "../ui/shell.css"), "utf8"), PAL = require("./source.js").source;
const rule = (sel) => { const i = css.indexOf("\n" + sel + " {"); return i < 0 ? "" : css.slice(i, css.indexOf("}", i)) };
const PAGE = { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "Indigo" }, kids: [] } };
function bar(entries) {
  const root = El("div");
  const f = mount(doc, root, { brain: {}, contract: CONTRACT, model: { entries: entries || [], pins: null }, viewer: { id: "me" }, words: CW.WORDS, icons: CW.ICONS, write: () => Promise.resolve() });
  const top = all(root, (x) => x.tagName === "HEADER")[0];
  const shown = () => all(top, (x) => x.tagName === "BUTTON" && !x.hidden && !x.cls.has("shell-top-find") && !all(top, (p) => p.hidden && p !== x).some((p) => all(p, (k) => k === x).length));
  return { f, top, shown, show: (crumb) => Promise.resolve(f.show(PAGE, "rec1", crumb)) };
}
const click = async (b) => { b.ls.click({ preventDefault() {}, stopPropagation() {} }); await new Promise((r) => setImmediate(r)) };   // the copy waits on the job filing

(async function () {
  const B = bar(); await B.show({ label: "Spaces", ref: "Space", stale: 0 });
  const ps = B.shown(), last = ps[ps.length - 1];
  // PageBar: the last button is Share, a plain word with no icon
  ok("PageBar: the last press reads Share", last.textContent === L.share_page && L.share_page === "Share", last.textContent);
  ok("PageBar: Share has no icon", all(last, (x) => x.tagName === "SVG").length === 0, null);
  ok("PageBar: Share sits after Pin", ps[ps.length - 2].cls.has("shell-pin-btn"), ps.map((b) => b.className));
  ok("PageBar: no Add to space left anywhere", !("add_to_space" in S) && !all(B.top, (x) => x.textContent === "Add to space").length, null);

  // RefFlow / PageBar: the copied pill (.cpt): its own class, check, cycling names, role=status, aria-live, title=<ref>
  body.childNodes = []; copied = [];
  const chip = body.appendChild(El("span")); chip.className = "shell-ref-pill";   // a list row's chip ("Call 3 days ago")
  await click(ps[1]);
  const p = doc.querySelector(".shell-cpt");
  ok("RefFlow: a press draws the copied pill .shell-cpt", !!p, body.childNodes.map((x) => x.className));
  ok("RefFlow: the list row's chip is left alone (no class collision)", chip.parentNode === body && !p.cls.has("shell-ref-pill"), null);
  ok("RefFlow: role=status, aria-live=polite, title is the copied line, with the ref", p.getAttribute("role") === "status" && p.getAttribute("aria-live") === "polite" && p.getAttribute("title").includes("@vexa/rec1/update"), p.attrs);
  const ck = all(p, (x) => x.tagName === "SVG")[0];
  ok("RefFlow: a green check first (stroke 2.6)", ck && p.childNodes[0] === ck && ck.getAttribute("class") === "shell-cpt-ok" && ck.getAttribute("stroke-width") === "2.6"
     && ck.childNodes[0].getAttribute("d") === "M5 12.5l4.5 4.5L19 7.5", ck && ck.attrs);
  const slot = all(p, (x) => x.cls.has("shell-cpt-a"))[0], names = slot ? slot.childNodes.map((i) => i.tagName + ":" + i.textContent) : [];
  ok("RefFlow: the name cycles Claude, ChatGPT, your agent", names.join() === "I:Claude,I:ChatGPT,I:your agent", names);
  ok("RefFlow: Copied. Paste it to … to update this page", p.textContent === "Copied. Paste it to ClaudeChatGPTyour agent to update this page", p.textContent);
  ok("CSS .shell-cpt: bottom 28px, height 38px, padding 0 16px 0 12px, 13px 500, out at 4.2s",
     /bottom: 28px/.test(rule(".shell-cpt")) && /height: 38px/.test(rule(".shell-cpt")) && /padding: 0 16px 0 12px/.test(rule(".shell-cpt")) && /font-size: 13px; font-weight: 500/.test(rule(".shell-cpt")) && /shell-cpt-out \.4s ease-in 4\.2s/.test(rule(".shell-cpt")), rule(".shell-cpt"));
  ok("CSS .shell-cpt: 84px on a phone", /@media \(max-width: 700px\) \{ \.shell-cpt \{ bottom: 84px; \} \}/.test(css), null);
  ok("CSS: the check is #86EFAC and draws itself; the name slot is 78px", /color: var\(--toast-ok\); stroke-dasharray: 24/.test(rule(".shell-cpt-ok")) && /width: 78px/.test(rule(".shell-cpt-a")) && PAL.includes('toast_ok = ("#86efac", "#86efac")'), null);
  ok("CSS: the toast rule never styles .shell-ref-pill (the row chip stays a chip)", !/\.shell-ref-pill[^{}]*\{[^}]*position: fixed/.test(css.replace(/\/\*[\s\S]*?\*\//g, "")), null);

  // Stale: Update's tip, one / many / none
  ok("Stale: nothing overdue, Update's tip", ps[1].getAttribute("title") === "Review the instructions for this update", ps[1].getAttribute("title"));
  await B.show({ label: "Spaces", ref: "Space", stale: 1 });
  ok("Stale: one source is overdue (singular)", B.shown()[1].getAttribute("title") === "1 source is overdue for review. Edit the instructions before queuing an update.", B.shown()[1].getAttribute("title"));
  await B.show({ label: "Spaces", ref: "Space", stale: 2 });
  ok("Stale: two sources are overdue", B.shown()[1].getAttribute("title") === "2 sources are overdue for review. Edit the instructions before queuing an update.", B.shown()[1].getAttribute("title"));
  ok("Stale: warn is the palette's --warning and --warning-text", /border-color: var\(--warning\); color: var\(--warning-text\); font-weight: 600/.test(css)
     && !/\n    warn(_ink)? = \(/.test(PAL), null);

  // PageBar: copy ref's tip names the ref
  ok("PageBar: copy ref's tip is one sentence with the ref", ps[0].getAttribute("title") === "Copy a reference to this page for your agent: @vexa/rec1/view" && ps[0].getAttribute("aria-label") === "Copy ref", ps[0].attrs);

  // PinButton: the upright pushpin, Pin / Pinned with aria-pressed, no tint
  const pinGlyph = (b) => all(b, (x) => x.tagName === "SVG")[0];
  const pg = pinGlyph(ps[2]);
  ok("PinButton: an upright pushpin (24-unit, stroke 2)", pg && pg.getAttribute("viewBox") === "0 0 24 24" && pg.getAttribute("stroke-width") === "2"
     && pg.childNodes.map((k) => k.getAttribute("d")).join("|") === "M12 17v5|M9 4h6l-1 7 3 3v3H7v-3l3-3z", pg && pg.childNodes.map((k) => k.attrs));
  ok("PinButton: not pinned reads Pin, aria-pressed false", ps[2].textContent === "Pin" && ps[2].getAttribute("aria-pressed") === "false", ps[2].textContent);
  const P = bar([{ id: "rec1", pin: "pinned", label: "Indigo", kind: "x" }]); await P.show({ label: "Spaces", ref: "Space", stale: 0 });
  const pin = P.shown().filter((b) => b.cls.has("shell-pin-btn"))[0];
  ok("PinButton: pinned reads Pinned, aria-pressed true, no Unpin swap", pin && pin.textContent === "Pinned" && pin.getAttribute("aria-pressed") === "true" && !all(pin, (x) => x.cls.has("shell-pin-undo")).length, pin && pin.textContent);
  ok("PinButton: pressed is a plain button (no accent tint)", !/shell-pin-btn\[aria-pressed="true"\][^{}]*\{[^}]*accent/.test(css) && !/shell-pin-undo/.test(css), null);

  // PageBar: its buttons (34px, radius 8, 0 12px, 13px, ink), icons 14px, the path muted, gap 8px
  const btn = css.slice(css.indexOf(".shell-app-top .shell-ref-btn, .shell-app-top .shell-pin-btn {"));
  ok("PageBar: buttons 34px, radius 8px, padding 0 12px, 13px, ink", /height: 34px; padding: 0 12px; border: 1px solid var\(--border\); border-radius: 8px/.test(btn) && /color: var\(--text-1\); font-size: 13px/.test(btn), null);
  ok("PageBar: icons 14px, copy ref padded 0 9px", /\.shell-bar-btn svg \{ width: 14px; height: 14px/.test(css) && /\.shell-pin-btn svg \{ width: 14px; height: 14px/.test(css) && /\.shell-app-top \.shell-bar-icon \{ padding: 0 9px/.test(css), null);
  ok("PageBar: the whole path muted (ink-2), gap 8px", /\.shell-crumbs li:last-child, \.shell-app-top \.shell-crumbs li \+ li::before \{ color: var\(--text-3\); font-weight: 400/.test(css) && /\.shell-app-top \{ gap: 8px; \}/.test(css), null);

  { const src = fs.readFileSync(path.join(__dirname, "../ui/compose.js"), "utf8"), a = src.indexOf("function refPill("), fn = src.slice(a, src.indexOf("function refCopy(", a));
    ok("the pill's words go in through textContent only", !/innerHTML|insertAdjacentHTML|outerHTML/.test(fn) && !/"(Claude|ChatGPT|your agent|Copied)/.test(fn), null); }
  console.log(fails ? fails + " failed" : "pagebar_mock all passed"); process.exit(fails ? 1 : 0);
})();
