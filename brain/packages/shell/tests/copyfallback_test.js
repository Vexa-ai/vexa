// node brain/packages/shell/tests/copyfallback_test.js · the one copy helper (compose.copyText / copyOrShow) where the clipboard says no
// (an embedded browser with no clipboard-write permission): execCommand("copy") from a hidden textarea, else the
// text itself shown in the pill, selected, for a copy by hand; never silent. Every copy site goes through it.
const fs = require("fs"), path = require("path");
const C = require("../ui/compose.js"), W = require("../ui/words.js"), CW = require("./compiled.js");
W.setWords(CW.WORDS, CW.ICONS); const S = CW.WORDS.sentences;
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
function El(tag) { return { tagName: String(tag).toUpperCase(), children: [], attrs: {}, cls: new Set(), parentNode: null, ls: {}, _text: "", value: "",
  get childNodes() { return this.children },
  get textContent() { return this._text + this.children.map((k) => k.textContent).join("") }, set textContent(v) { this._text = String(v); this.children = [] },
  get className() { return [...this.cls].join(" ") }, set className(v) { this.cls = new Set(String(v).split(/\s+/).filter(Boolean)) },
  get classList() { const s = this; return { add: (c) => s.cls.add(c), remove: (c) => s.cls.delete(c), contains: (c) => s.cls.has(c) } },
  setAttribute(k, v) { this.attrs[k] = String(v) }, getAttribute(k) { return k in this.attrs ? this.attrs[k] : null },
  appendChild(c) { c.parentNode = this; this.children.push(c); return c }, removeChild(c) { this.children = this.children.filter((x) => x !== c); c.parentNode = null },
  addEventListener(t, f) { this.ls[t] = f }, focus() { doc.activeElement = this }, select() { this.selected = true }, setSelectionRange() {} } }
const all = (n, f, out = []) => { if (f(n)) out.push(n); n.children.forEach((k) => all(k, f, out)); return out };
let execs = [], execResult = true, selected = null;
const body = El("body"), doc = { body, activeElement: null, createElement: El, createElementNS: (ns, t) => El(t),
  querySelector: (q) => all(body, (x) => x.cls.has(q.slice(1)))[0] || null,
  execCommand(c) { const t = doc.activeElement; execs.push([c, t && t.tagName, t && t.value, t && t.selected, t && t.parentNode === body]); return execResult },
  defaultView: { getSelection: () => ({ removeAllRanges() {}, selectAllChildren(n) { selected = n } }) } };
let mode = "ok", copied = [];
Object.defineProperty(globalThis, "navigator", { configurable: true, get: () => mode === "none" ? {} : { clipboard: { writeText: (t) => mode === "ok" ? (copied.push(t), Promise.resolve()) : Promise.reject(new Error("NotAllowedError")) } } });
const timers = []; global.setTimeout = (f, ms) => { timers.push([f, ms]); return timers.length }; global.clearTimeout = () => {};
const reset = () => { body.children = []; execs = []; copied = []; selected = null; timers.length = 0; execResult = true };

(async function () {
  reset(); mode = "ok";
  ok("clipboard works: copyText resolves true, no execCommand", (await C.copyText(doc, "a1")) === true && copied.join() === "a1" && !execs.length, [copied, execs]);

  reset(); mode = "reject";
  ok("clipboard refuses: execCommand('copy') from a selected hidden textarea holding the text", (await C.copyText(doc, "@vexa/x1/view")) === true
     && execs.length === 1 && JSON.stringify(execs[0]) === JSON.stringify(["copy", "TEXTAREA", "@vexa/x1/view", true, true]), execs);
  ok("the textarea is gone after", !all(body, (x) => x.tagName === "TEXTAREA").length, body.children.map((x) => x.tagName));

  reset(); mode = "none";
  ok("no clipboard at all: execCommand too", (await C.copyText(doc, "t")) === true && execs.length === 1, execs);

  reset(); mode = "reject";
  const b = C.refPress(doc, "New view", "list:people", "view", "shell-newview");
  await b.ls.click({ preventDefault() {}, stopPropagation() {} });
  const p = doc.querySelector(".shell-cpt");
  ok("refPress in the built-in browser: execCommand copies it, the pill and “Copied ✓” as ever", execs.length === 1 && execs[0][2].includes("ref @vexa/list:people/view") && execs[0][2] !== "@vexa/list:people/view" && p && !p.cls.has("shell-cpt-hand")
     && b.textContent === S.ref_done, [execs, b.textContent]);

  reset(); mode = "reject"; execResult = false;
  ok("both fail: copyText resolves false", (await C.copyText(doc, "q")) === false, null);
  reset(); mode = "reject"; execResult = false;
  const b2 = C.refPress(doc, "New view", "list:people", "view");
  const r2 = await b2.ls.click({ preventDefault() {}, stopPropagation() {} });
  const h = doc.querySelector(".shell-cpt"), x = h && all(h, (k) => k.cls.has("shell-cpt-text"))[0], say = h && all(h, (k) => k.cls.has("shell-cpt-say"))[0];
  ok("both fail: never silent: the pill shows the copied line itself, with the ref (.shell-cpt-hand)", r2 === false && h && h.cls.has("shell-cpt-hand") && x && x.textContent.includes("ref @vexa/list:people/view"), h && h.textContent);
  ok("both fail: “Copy this:” from the words before it", say && say.textContent === S.copy_by_hand && S.copy_by_hand === "Copy this:", say && say.textContent);
  ok("both fail: the text is already selected, a status for the reader", selected === x && h.getAttribute("role") === "status" && h.getAttribute("aria-live") === "polite", h && h.attrs);
  ok("both fail: the press does not claim “Copied ✓”: it points at the pill (ref_hand), never silent", b2.textContent === S.ref_hand && S.ref_hand === "Copy it below" && !b2.cls.has("shell-ref-done"), b2.textContent);
  ok("both fail: it stays long enough to copy (20 s), not the 4.8 s toast", timers.some((t) => t[1] === 20000) && !timers.some((t) => t[1] === 4800), timers.map((t) => t[1]));

  reset(); mode = "reject"; execResult = false;
  ok("copyOrShow: false, and the text by hand", (await C.copyOrShow(doc, "https://brain.test/mcp")) === false && all(body, (k) => k.cls.has("shell-cpt-text"))[0].textContent === "https://brain.test/mcp", body.children.length);

  const css = fs.readFileSync(path.join(__dirname, "../ui/shell.css"), "utf8");
  ok("CSS: the by-hand text is selectable as one piece and the pill takes the pointer", /\.shell-cpt-text \{[^}]*user-select: all/.test(css) && /\.shell-cpt\.shell-cpt-hand \{[^}]*pointer-events: auto/.test(css), null);
  const src = (f) => fs.readFileSync(path.join(__dirname, "../ui/" + f), "utf8");
  const sites = ["compose.js", "sidebar.js", "host.js", "head.js", "pages.js", "boxes.js", "board.js", "statements.js"].map((f) => [f, (src(f).match(/clipboard\.writeText\(/g) || []).length]);
  ok("every copy goes through the one helper: clipboard.writeText is called in copyText only", sites.every(([f, n]) => n === (f === "compose.js" ? 1 : 0)), sites);
  ok("the sidebar's Copy presses use compose.copyOrShow (search's Ask agent, the page layout, Developer, Set up, the copy rows, the MCP address, the person's id)", (src("sidebar.js").match(/compose\.copyOrShow\(doc, /g) || []).length === 8, null);
  console.log(fails ? fails + " failed" : "copyfallback all passed"); process.exit(fails ? 1 : 0);
})();
