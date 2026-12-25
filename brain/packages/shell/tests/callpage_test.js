/* node brain/packages/shell/tests/callpage_test.js · a call's own page (the Calls package's MeetingView): beside the call, who was there, their
 * companies, each a link; the recap and the call's actions under it. Compiled by pkg,
 * checked against the Shell's contract and drawn into a small DOM that refuses markup */
const path = require("path");
const { execFileSync } = require("child_process");
require("./compiled.js");
const { check, draw } = require("../ui/compose.js");

let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++ }

const OPEN = path.resolve(__dirname, "../../../installer");
const compiled = JSON.parse(execFileSync("python3", ["-c", [
  "import sys, json; sys.path.insert(0, 'pkg/tests')",
  "from where import PACKAGES, SAMPLES",
  "from pkg.disk import from_disk",
  "from pkg.compiler import compile_package",
  "S = from_disk(PACKAGES, SAMPLES)",
  "t = json.loads(compile_package(S, 'calls')['types/Meeting.json'])",
  "contract = json.loads(compile_package(S, 'shell')['contracts/composition.v1/components.json'])",
  "print(json.dumps({'type': t, 'contract': contract}))"].join("\n")], { cwd: OPEN, maxBuffer: 64 << 20 }).toString());
const PAGE = compiled.type.composition, CONTRACT = compiled.contract, SHAPE = compiled.type.projections.meeting_view;

// a DOM with only what compose.js may use: no innerHTML, no markup
function Node(tag) { this.tagName = tag; this.className = ""; this.childNodes = []; this.parentNode = null; this._text = "" }
Object.defineProperty(Node.prototype, "children", { get: function () { return this.childNodes } });
Object.defineProperty(Node.prototype, "firstChild", { get: function () { return this.childNodes[0] || null } });
Object.defineProperty(Node.prototype, "textContent", {
  get: function () { return this._text + this.childNodes.map(function (c) { return c.textContent }).join("") },
  set: function (v) { this.childNodes = []; this._text = String(v) } });
Object.defineProperty(Node.prototype, "innerHTML", { get: function () { throw new Error("innerHTML read") }, set: function () { throw new Error("innerHTML set") } });
Node.prototype.setAttribute = function (k, v) { (this.attrs = this.attrs || {})[k] = String(v) };
Node.prototype.removeAttribute = function (k) { if (this.attrs) delete this.attrs[k] };
Node.prototype.getAttribute = function (k) { return this.attrs && k in this.attrs ? this.attrs[k] : null };
Node.prototype.addEventListener = function (type, fn) { (this.on = this.on || {})[type] = fn };
Node.prototype.removeEventListener = function () {};
Node.prototype.dispatchEvent = function () { return true };
Node.prototype.appendChild = function (c) { c.parentNode = this; this.childNodes.push(c); return c };
Node.prototype.insertBefore = function (c, ref) { c.parentNode = this; var i = this.childNodes.indexOf(ref); this.childNodes.splice(i < 0 ? this.childNodes.length : i, 0, c); return c };
Node.prototype.removeChild = function (c) { this.childNodes.splice(this.childNodes.indexOf(c), 1); c.parentNode = null; return c };
Node.prototype.contains = function (x) { for (; x; x = x.parentNode) if (x === this) return true; return false };
Node.prototype.querySelector = function () { return null };
Node.prototype.querySelectorAll = function () { return [] };
Node.prototype.all = function (sel) { var out = []; (function walk(n) { n.childNodes.forEach(function (c) {
  if (c.tagName === sel || (c.className + " " + ((c.attrs || {}).class || "")).split(" ").indexOf(sel) >= 0) out.push(c); walk(c) }) })(this); return out };
const doc = { createElement: function (t) { return new Node(t) }, createTextNode: function (t) { const n = new Node("#text"); n._text = String(t); return n },
  createElementNS: function (ns, t) { return new Node(t) }, addEventListener: function () {}, removeEventListener: function () {} };

// the last section a title names (Recap: the one that holds it, after the one asking for it), and the names its links say
function section(el, title) { return el.all("shell-section").filter(function (s) { const h = s.all("h2")[0]; return h && h.textContent === title }).pop() || null }
function names(s) { return s ? s.all("a").map(function (a) { return a.textContent }).filter(Boolean) : [] }

const KEY = "11111111-1111-4111-8111-111111111111";
const P1 = "22222222-2222-4222-8222-222222222222", P2 = "33333333-3333-4333-8333-333333333333", C1 = "44444444-4444-4444-8444-444444444444";
const D1 = "55555555-5555-4555-8555-555555555555", T1 = "77777777-7777-4777-8777-777777777777";
const A1 = "99999999-9999-4999-8999-999999999999";
function brainOf(status, view) {
  const rec = { name: "Trial with Example Ltd", fields: { status: status, platform: "google_meet", started_at: "2026-12-12T23:00:00Z", ended_at: status === "completed" ? "2026-12-12T23:31:00Z" : "" } };
  return { href: function (k) { return "?o=" + k }, ask: async function (call, args) {
    if (call === "read") return args.key === KEY ? rec : null;
    if (call === "projection") return args.params.key === KEY ? [view] : null;
    return null } };
}
const VIEW = {
  people: [{ key: P1, name: "Ana Example", sub: "Head of examples" }, { key: P2, name: "Ben Example", sub: "Analyst" }],
  companies: [{ key: C1, name: "Example Capital", sub: "example.com" }],
  related: [{ key: D1, name: "Example note", sub: "draft", kind: "Note" }, { key: T1, name: "", kind: "Transcript" }, { key: A1, name: "", kind: "ActionPoint" }],
  summary: [{ who: "2026-12-12", text: "They start a trial with ten people." }],
  actions: [{ key: A1, name: "Send the example plan by Friday", sub: "Ruth", stage: "suggested", kind: "task" }],
  next: [], exchange: [], notes: [], topics: [], words: [], hides: [], brief: [], plan: []
};

(async function () {
  ok("the shape reads the companies about the call (in), and names no space", SHAPE && SHAPE.shape.companies
     && SHAPE.shape.companies.$each.dir === "in" && !JSON.stringify(SHAPE).includes("Space"), SHAPE && Object.keys(SHAPE.shape || {}));
  ok("the call page fits the Shell's contract", check(PAGE, CONTRACT).length === 0, check(PAGE, CONTRACT).slice(0, 3));
  const after = await draw(doc, PAGE, CONTRACT, brainOf("completed", VIEW), KEY);
  ok("after: nothing refused", after.el && after.refusals.length === 0, after.refusals);
  const el = after.el;
  ok("after: who was there, each a link to the person", names(section(el, "Who was there")).join("|") === "Ana Example|Ben Example", names(section(el, "Who was there")));
  ok("after: their company, a link", names(section(el, "Companies")).join("|") === "Example Capital", names(section(el, "Companies")));
  ok("after: the recap under its heading", section(el, "Recap") && section(el, "Recap").textContent.indexOf("ten people") >= 0);
  ok("after: the call's actions on its page", section(el, "Actions") && section(el, "Actions").textContent.indexOf("Send the example plan by Friday") >= 0);
  const live = (await draw(doc, PAGE, CONTRACT, brainOf("active", VIEW), KEY)).el;
  ok("live: who was there is there too", names(section(live, "Who was there")).length === 2);
  console.log(failed ? failed + " failed" : "callpage all passed"); process.exit(failed ? 1 : 0);
})().catch(function (e) { console.log("FAIL " + (e && e.stack || e)); process.exit(1) });
