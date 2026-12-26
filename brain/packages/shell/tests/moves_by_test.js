// node brain/packages/shell/tests/moves_by_test.js · a move a tool makes (Move by=) is never a press or a checkbox, only
// the ref press “Ask agent” (intent update); a move without by stays a plain press; no checkbox anywhere; a done card is struck
const { LABELS } = require("./compiled.js");
const { draw } = require("../ui/compose.js"), path = require("path"), { execFileSync } = require("child_process");
const CONTRACT = JSON.parse(execFileSync("python3", ["-c", ["import sys, json; sys.path.insert(0, 'pkg/tests')", "from where import PACKAGES, SAMPLES",
  "from pkg.disk import from_disk", "from pkg.compiler import compile_package",
  "c = compile_package(from_disk(PACKAGES, SAMPLES), 'shell')['contracts/composition.v1/components.json']", "print(c.decode() if isinstance(c, bytes) else c)"].join("\n")], { cwd: path.resolve(__dirname, "../../../installer") }));
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
function Node(tag) { this.tagName = tag; this.className = ""; this.childNodes = []; this.parentNode = null; this._text = ""; this.attrs = {}; this.on = {} }
Node.prototype.appendChild = function (c) { c.parentNode = this; this.childNodes.push(c); return c };
Node.prototype.insertBefore = function (c, r) { c.parentNode = this; const i = this.childNodes.indexOf(r); this.childNodes.splice(i < 0 ? this.childNodes.length : i, 0, c); return c };
Node.prototype.removeChild = function (c) { this.childNodes.splice(this.childNodes.indexOf(c), 1); c.parentNode = null; return c };
Object.defineProperty(Node.prototype, "children", { get() { return this.childNodes } });
Object.defineProperty(Node.prototype, "firstChild", { get() { return this.childNodes[0] || null } });
Object.defineProperty(Node.prototype, "textContent", { get() { return this._text + this.childNodes.map((c) => c.textContent).join("") }, set(v) { this.childNodes = []; this._text = String(v) } });
Object.defineProperty(Node.prototype, "classList", { get() { const s = this; return { add: (c) => { s.className += " " + c }, remove: () => {}, contains: (c) => s.className.split(" ").includes(c), toggle: () => {} } } });
Object.defineProperty(Node.prototype, "style", { get() { return this._st || (this._st = {}) } });
Node.prototype.setAttribute = function (k, v) { this.attrs[k] = String(v) }; Node.prototype.getAttribute = function (k) { return k in this.attrs ? this.attrs[k] : null };
Node.prototype.removeAttribute = function (k) { delete this.attrs[k] }; Node.prototype.addEventListener = function (t, f) { this.on[t] = f };
Node.prototype.querySelector = function () { return null }; Node.prototype.querySelectorAll = function () { return [] };
Node.prototype.all = function (cls) { const out = []; (function walk(n) { n.childNodes.forEach((c) => { if ((" " + c.className + " ").indexOf(" " + cls + " ") >= 0 || c.tagName === cls) out.push(c); walk(c) }) })(this); return out };
const doc = { createElement: (t) => new Node(t), createTextNode: (t) => { const n = new Node("#text"); n._text = String(t); return n }, body: new Node("body"), defaultView: null };
doc.querySelector = () => null; doc.addEventListener = () => {};
const FLOW = { field: "stage", stages: { todo: { kind: "active", start: true }, doing: { kind: "active" }, done: { kind: "final" }, dropped: { kind: "final" } },
  moves: { start: { from: ["todo"], to: "doing" }, finish: { from: ["doing"], to: "done", by: "SomeTool" }, drop: { from: ["todo", "doing"], to: "dropped" } } };
const brain = { flow: () => Promise.resolve(FLOW), move: () => Promise.resolve({}), ask: () => Promise.resolve({}), read: () => Promise.resolve({}) };
const ID = "0190aaaa-bbbb-7ccc-8ddd-eeeeffff0001";
const page = { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "M", solo: "on" }, kids: [{ c: "refs", p: { look: "cards", moves: "on", items: [
  { key: "a1", name: "Plan", kind: "Action", stage: "todo" }, { key: ID, name: "Ship", kind: "Action", stage: "doing" },
  { key: "a3", name: "Old", kind: "Action", stage: "done" }, { key: "a4", name: "Gone", kind: "Action", stage: "dropped" }] } }] } };
(async () => {
  const d = await draw(doc, page, CONTRACT, brain, "k"); if (!d.el) throw new Error(JSON.stringify(d.refusals)); const el = d.el;
  for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 0));
  const mc = el.all("shell-ref-card"), words = (c) => c.all("shell-ref-move").map((b) => b.textContent).join("|");
  ok("no checkbox anywhere", el.all("input").length === 0, el.all("input").length);
  ok("a move without by: a plain press", words(mc[0]) === "Start|Drop", words(mc[0]));
  ok("a move with by: no press of its own", words(mc[1]) === "Drop", words(mc[1]));
  const ask = mc[1].all("shell-ref-ask")[0];
  ok("a move with by: a ref press, intent update, in ShellWords' word", ask && ask.textContent === LABELS.ask_agent && ask.getAttribute("data-ref").endsWith("/" + ID + "/update"), ask && [ask.textContent, ask.getAttribute("data-ref")]);
  ok("no ref press when no move has by", mc[0].all("shell-ref-ask").length === 0, null);
  ok("a done card is struck through, no press on it", /shell-ref-struck/.test(mc[2].className) && mc[2].all("button").length === 0, mc[2].className);
  ok("a dropped card is muted, not struck", /shell-ref-final/.test(mc[3].className) && !/shell-ref-struck/.test(mc[3].className), mc[3].className);
  console.log(fails ? fails + " failed" : "moves_by all passed"); process.exit(fails ? 1 : 0);
})().catch((e) => { console.log("FAIL threw " + e.stack); process.exit(1) });
