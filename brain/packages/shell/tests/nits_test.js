"use strict";
// node brain/packages/shell/tests/nits_test.js · small rules of the parts: a turn's [[name|id]] link dashed while its record is new, a kv row
// as=date and opens, cards and groups of refs, the sorts of a Topic. All names are invented.
const path = require("path");
const { execFileSync } = require("child_process");
const { LABELS, ARROWS, WORDS } = require("./compiled.js");          // the compiled words, loaded before anything draws
const shell = require("../ui/compose.js"), { check, draw, watch } = shell, MISSING = WORDS.missing;

let failed = 0;
// a Topic and the tools that make one take the same sorts
function sorts() {
  const src = require("./source.js").another("calls"), taken = src.match(/values=\[("technology"[^\]]*)\]/g).map(function (m) { return m.match(/"(\w+)"/g).map(JSON.parse) });
  ok("sorts: the Topic and both its tools take the same sorts, person among them", taken.length === 3 && taken.every(function (x) { return String(x) === String(taken[0]) }) && taken[0].indexOf("person") >= 0, taken);
}
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }

// the page and the contract, as the compiler writes them
const OPEN = path.resolve(__dirname, "../../../installer");
const compiled = JSON.parse(execFileSync("python3", ["-c", [
  "import sys, json; sys.path.insert(0, 'pkg/tests')",
  "from where import PACKAGES, SAMPLES",
  "from pkg.disk import from_disk",
  "from pkg.compiler import compile_package",
  "S = from_disk(PACKAGES, SAMPLES)",
  "page = json.loads(compile_package(S, 'sample')['types/Story.json'])['composition']",
  "contract = json.loads(compile_package(S, 'shell')['contracts/composition.v1/components.json'])",
  "people = compile_package(S, 'people')",
  "pp = {t: json.loads(people['types/%s.json' % t])['composition'] for t in ('Person', 'Company')}",
  "print(json.dumps({'page': page, 'contract': contract, 'people': pp}))"].join("\n")], { cwd: OPEN }));
const PAGE = compiled.page, CONTRACT = compiled.contract, PEOPLE = compiled.people;

// a DOM with only what compose.js may use: no innerHTML, no markup
function Node(tag) { this.tagName = tag; this.className = ""; this.childNodes = []; this.parentNode = null; this._text = "" }
Node.prototype.removeChild = function (c) { this.childNodes.splice(this.childNodes.indexOf(c), 1); c.parentNode = null; return c };
Object.defineProperty(Node.prototype, "firstChild", { get: function () { return this.childNodes[0] || null } });
Object.defineProperty(Node.prototype, "textContent", {
  get: function () { return this._text + this.childNodes.map(function (c) { return c.textContent }).join("") },
  set: function (v) { this.childNodes = []; this._text = String(v) } });
Object.defineProperty(Node.prototype, "innerHTML", { get: function () { throw new Error("innerHTML read") }, set: function () { throw new Error("innerHTML set") } });
Node.prototype.setAttribute = function (k, v) { (this.attrs = this.attrs || {})[k] = String(v) };
Node.prototype.getAttribute = function (k) { return this.attrs && k in this.attrs ? this.attrs[k] : null };
Node.prototype.addEventListener = function (type, fn) { (this.on = this.on || {})[type] = fn };
Node.prototype.click = function () { if (this.on && this.on.click) this.on.click() };
Node.prototype.appendChild = function (c) { c.parentNode = this; this.childNodes.push(c); return c };
Node.prototype.removeChild = function (c) { this.childNodes.splice(this.childNodes.indexOf(c), 1); c.parentNode = null; return c };
Node.prototype.all = function (sel) { var out = []; (function walk(n) { n.childNodes.forEach(function (c) {
  if (c.tagName === sel || (c.className + " " + ((c.attrs || {}).class || "")).split(" ").indexOf(sel) >= 0) out.push(c); walk(c) }) })(this); return out };
Node.prototype.focus = function () { doc.activeElement = this };
Node.prototype.contains = function (x) { for (; x; x = x.parentNode) if (x === this) return true; return false };
Node.prototype.querySelector = function (sel) {   // ".a" or '.a[data-x="v"]' only
  var m = /^\.([\w-]+)(?:\[([\w-]+)="([^"]*)"\])?$/.exec(sel); if (!m) return null;
  return this.all(m[1]).filter(function (n) { return !m[2] || n.getAttribute(m[2]) === m[3] })[0] || null };
const keys = [];
const doc = { createTextNode: function (t) { var n = new Node("#text"); n._text = String(t); return n }, createElement: function (t) { return new Node(t) }, createElementNS: function (ns, t) { return new Node(t) }, body: new Node("body"), activeElement: null,
  addEventListener: function (t, f) { if (t === "keydown") keys.push(f) }, removeEventListener: function (t, f) { var i = keys.indexOf(f); if (i >= 0) keys.splice(i, 1) } };
const tick = function () { return new Promise(function (r) { setTimeout(r, 0) }) };
const one = function (c, p) { return { v: "composition.v1", reads: { it: { call: "read", args: { key: { subject: true } } } },
  page: { c: "frame", p: { title: { read: "it", of: "/name" } }, kids: [{ c: c, p: p }] } } };
const SUBJ = "0190aaaa-0000-7000-8000-000000000001";
const A = "0190aaaa-0000-7000-8000-00000000000a", B = "0190aaaa-0000-7000-8000-00000000000b";
const fake = { ask: async function () { return { name: "Call", fields: {} } }, href: function (k) { return "?record=" + k } };

(async function () {
  let r = (await draw(doc, one("thread", { look: "cards", items: [{ who: "Ruth", act: "said", text: "We met [[Ana Example|" + A + "]] and [[Sample Ltd|" + B + "]] today" }],
    tones: [{ key: A, tone: "new" }], more_tones: [{ key: B, tone: "kept" }] }), CONTRACT, fake, SUBJ)).el;
  const sp = (await draw(doc, one("thread", { look: "cards", items: [{ who: "Ana Example (She, Her)", act: "said", text: "Hi", at: "0:10" }, { who: "Leo", act: "said", text: "Hi", at: "0:20" }],
    tones: [{ key: A, tone: "", name: "Ana Example" }, { key: A, tone: "", name: "Leo" }], more_tones: [{ key: B, tone: "", name: "Leo" }] }), CONTRACT, fake, SUBJ)).el.all("shell-person");
  ok("thread: the speaker links to their record, pronouns aside", sp[0].tagName === "a" && sp[0].getAttribute("href") === "?record=" + A, sp[0].tagName);
  ok("thread: two records of one name link neither", sp[1].tagName === "span", sp[1].tagName);
  let ch = r.all("shell-wl-prose");   // a record in a turn is an inline link, not a chip
  const kd = (await draw(doc, one("thread", { look: "cards", items: [{ who: "Ruth", act: "said", text: "[[Ruth|" + A + "]] on [[Seed Grade 2|" + B + "]]" }],
    tones: [{ key: A, tone: "", sort: "person" }], kinds: [{ key: B, sort: "standard" }] }), CONTRACT, fake, SUBJ)).el.all("shell-wl-prose");
  ok("thread: a link says its kind", kd[0].getAttribute("data-kind") === "person" && kd[1].getAttribute("data-kind") === "standard" && kd[1].getAttribute("title") === "Standard", kd.map(function (x) { return x.getAttribute("data-kind") }));
  const kp = (await draw(doc, one("thread", { look: "cards", items: [{ who: "Ruth", act: "said", text: "[[Tom|" + B + "]]" }], tones: [], kinds: [{ key: B, sort: "person" }] }), CONTRACT, fake, SUBJ)).el.all("shell-wl-prose");
  ok("thread: a person named who was not in the call (a Topic's sort) says person", kp[0].getAttribute("data-kind") === "person", kp[0].getAttribute("data-kind"));
  // cards of any record: line, linked records as prose links (never chips), a foot; where “field exists”
  const cd = (await draw(doc, one("refs", { look: "cards", where: "pinned exists", items: [
    { key: A, name: "Example Ltd", line: "Grows bulbs for Example Ltd", links: "With [[Ben Sample|" + B + "]] and the Hazel Circle team", foot: "3 calls · 2 open actions", pinned: "yes" },
    { key: B, name: "Not pinned", line: "x" }] }), CONTRACT, fake, SUBJ)).el;
  ok("cards: where “field exists” keeps the rows where it is set", cd.all("shell-ref-card").length === 1, cd.all("shell-ref-card").length);
  ok("cards: the line under the name", cd.all("shell-ref-line")[0] && cd.all("shell-ref-line")[0].textContent === "Grows bulbs for Example Ltd");
  const cl = cd.all("shell-ref-links")[0];
  ok("cards: linked records are inline links in the sentence, no chips", cl && cl.all("shell-wl-prose").length === 1 && cl.all("shell-wl-prose")[0].textContent === "Ben Sample" && cd.all("shell-ref-chip").length === 0, cl && cl.textContent);
  ok("cards: the foot", cd.all("shell-ref-foot")[0] && cd.all("shell-ref-foot")[0].textContent === "3 calls · 2 open actions");
  const cu = (await draw(doc, one("refs", { look: "cards", unless: "pinned exists", items: [{ key: A, name: "P", pinned: "yes" }, { key: B, name: "Q" }] }), CONTRACT, fake, SUBJ)).el;
  ok("cards: unless “field exists” keeps the others", cu.all("shell-ref-card").length === 1, cu.all("shell-ref-card").length);
  // refs groups: a line a group by sort, in the order groups names them, the rest under *, inline links
  const gr = (await draw(doc, one("refs", { look: "groups", groups: "product=Products|*=Concepts", items: [
    { key: A, name: "Bluebell", sort: "product", tone: "new" }, { key: B, name: "Seed sizes", sort: "concept" }, { key: SUBJ, name: "Seed Grade 2", sort: "standard" }] }), CONTRACT, fake, SUBJ)).el;
  const gl = gr.all("shell-ref-group-label").map(function (x) { return x.textContent });
  ok("groups: a line a group, in the order named, the rest together", gl.join("|") === "Products|Concepts", gl);
  const gk = gr.all("shell-wl-prose");
  ok("groups: each record an inline link to its page, no chip", gk.length === 3 && gk[0].getAttribute("href") === "?record=" + A && gr.all("shell-ref-chip").length === 0, gk.map(function (x) { return x.textContent }));
  ok("groups: a new record's link is dashed", gk[0].className.indexOf("shell-wl-new") >= 0, gk[0].className);
  sorts();
  ok("thread: both [[name|id]] are inline links", ch.length === 2, ch.length);
  ok("thread: the new record's link is dashed", ch[0] && ch[0].className.indexOf("shell-wl-new") >= 0, ch[0] && ch[0].className);
  ok("thread: the kept one's link is not", ch[1] && ch[1].className.indexOf("shell-wl-new") < 0, ch[1] && ch[1].className);
  r = (await draw(doc, one("thread", { look: "cards", items: [{ who: "Ruth", act: "said", text: "[[Ana Example|" + A + "]]" }] }), CONTRACT, fake, SUBJ)).el;
  ok("thread: no tones, no dashed link", r.all("shell-wl-new").length === 0);

  r = (await draw(doc, one("kv", { rows: [{ label: "Proposed by", value: "Vexa" }, { label: "On", value: "2026-12-10T10:15:00Z", as: "date" }] }), CONTRACT, fake, SUBJ)).el;
  ok("kv: as=date reads a time as its day", /10 Dec/.test(r.textContent) && !/T10:15/.test(r.textContent), r.textContent);
  const withList = { ask: async function () { return { name: "Call", with: [{ key: A, name: "Ana Example", tone: "new" }, { key: B, name: "Sample Ltd", tone: "" }] } }, href: fake.href };
  const kvd = await draw(doc, one("kv", { rows: [{ label: "With", value: { read: "it", of: "/with" } }] }), CONTRACT, withList, SUBJ); r = kvd.el;
  if (!r) console.log("kv:", JSON.stringify(kvd.refusals));
  ch = r.all("shell-ref-chip");
  ok("kv: a chip of a record new to check is dashed, the other not",
     ch.length === 2 && ch[0].className.indexOf("shell-ref-chip-new") >= 0 && ch[1].className.indexOf("shell-ref-chip-new") < 0, ch.map(function (c) { return c.className }));
  // kv opens: the row's value a link to the record it is of (Last met opens the call); a value saying why there is none, no link
  r = (await draw(doc, one("kv", { rows: [{ label: "Last met", value: "2026-12-09T10:00:00Z", as: "date", opens: A }] }), CONTRACT, fake, SUBJ)).el;
  let oa = r.all("a").filter(function (x) { return x.getAttribute("href") === "?record=" + A })[0];
  ok("kv opens: the date is a link to that record", !!oa && /9 Dec/.test(oa.textContent), r.textContent);
  r = (await draw(doc, one("kv", { rows: [{ label: "Last met", value: "Never met", as: "date", opens: "" }] }), CONTRACT, fake, SUBJ)).el;
  ok("kv opens with no record: the words alone, no link", /Never met/.test(r.textContent) && !r.all("a").length, r.textContent);
  r = (await draw(doc, one("kv", { rows: [{ label: "Last met", value: "2026-12-09T10:00:00Z", as: "date", opens: A, href: "https://example.com/x/{value}" }] }), CONTRACT, fake, SUBJ)).el;
  ok("kv with both opens and href: opens wins, our own record page", r.all("a").length === 1 && r.all("a")[0].getAttribute("href") === "?record=" + A, r.all("a").map(function (x) { return x.getAttribute("href") }));
  console.log(failed ? "nits " + failed + " failed" : "nits all passed");
  process.exit(failed ? 1 : 0);
})();
