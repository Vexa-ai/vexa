"use strict";
// a list's search: every record of the kind that holds the words, not only the rows read so far. node brain/packages/shell/tests/search_test.js
const path = require("path");
const { execFileSync } = require("child_process");
const { LABELS, ARROWS, WORDS } = require("./compiled.js");          // the compiled words, loaded before anything draws
const shell = require("../ui/compose.js"), { check, draw, watch } = shell, MISSING = WORDS.missing;

let failed = 0;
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
Node.prototype.insertBefore = function (c, r) { const i = this.childNodes.indexOf(r); c.parentNode = this; this.childNodes.splice(i < 0 ? this.childNodes.length : i, 0, c); return c };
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


const host = require("../ui/host.js"), wait = function (ms) { return new Promise(function (r) { setTimeout(r, ms) }) };
const C = "0190aaaa-0000-7000-8000-00000000000c", P = "0190aaaa-0000-7000-8000-00000000000d";
(async function () {
  // the read
  const fits = function (w, deep) { const x = w.any || w.all; if (!x) return true; return deep <= 3 && x.length >= 1 && x.length <= 16 && x.every(function (i) { return fits(i, deep + 1) }) };   // core's check_where
  let wide = 0;
  const asked = [], j = function (b) { return Promise.resolve({ ok: true, status: 200, json: function () { return Promise.resolve(b) } }) };
  const fetchFn = function (raw) { const u = decodeURIComponent(raw); asked.push(u); const w0 = new URLSearchParams(raw.split("?")[1] || "").get("where"); if (w0 && !fits(JSON.parse(w0), 1)) { wide++; return Promise.resolve({ ok: false, status: 400, json: function () { return Promise.resolve({ error: "where" }) } }) }
    if (u.startsWith("/v1/find") && u.includes("kind=Person")) return j({ results: [{ id: P }] });
    if (u.startsWith("/v1/find") && u.includes("&q=")) return j({ results: [{ id: A }] });
    if (u.startsWith("/v1/find")) return j({ results: [{ id: A }, { id: B }] });
    if (u.includes("ids=" + P)) return j({ nodes: [{ id: P, links: [{ kind: 105, dir: "out", node: { id: C } }] }] });
    return j({ nodes: [A, B, C].map(function (id) { return { id: id, body: { kind: "Meeting", title: id } } }) }) };
  let got = await host.makeBrain(fetchFn, function () {}).listSearch("Meeting", "ana e", ["title"]);
  ok("a call is found by its name, its words, or who was there, once each", got.map(function (x) { return x.id }).join() === [A, B, C].join(), got.map(function (x) { return x.id }));
  ok("the words are tried as a name is written", asked.some(function (u) { return u.includes('"Ana E"') }), asked);
  await host.makeBrain(fetchFn, function () {}).listSearch("Company", "larkfield corp", ["name", "domain", "industry", "size", "stage", "hq", "company", "email"]);
  ok("the core takes every condition list: sixteen at most in each", wide === 0, wide);
  ok("nothing typed, nothing asked", (await host.makeBrain(function () { throw new Error("asked") }, function () {}).listSearch("Meeting", " ", [])).length === 0);
  let threw = false; await host.makeBrain(function () { return Promise.reject(new Error("down")) }, function () {}).listSearch("Company", "x", []).catch(function () { threw = true });
  ok("a search that failed says so, never that nothing matched", threw);
  // the list
  const cols = [{ key: "title", label: "Title", as: "ref" }, { key: "started_at", label: "When", as: "when" }];
  const seen = [], root = host.makeBrain(function () { return j({ results: [], nodes: [] }) }, function () {}), brain = root.drawing(null);
  let reread = 0; root.table.again = function () { reread++ };
  const LATER = "0190aaaa-0000-7000-8000-0000000000ee";
  root.findRows = function (q) { seen.push(q); return Promise.resolve(q === "far" ? [{ key: LATER, title: "Far call", shell_later: "on", shell_from: "2027-01-20T10:00:00Z", started_at: "2027-01-20T10:00:00Z" }] : [{ key: C, title: "Old pilot call", started_at: "2026-01-02T10:00:00Z", shell_at: "2026-01-02T10:00:00Z" }]) };
  const el = (await draw(doc, one("table", { columns: cols, peek: "on", sort: "-started_at", next: "on", period: "on", rows: [
    { key: A, title: "Larkfield weekly", started_at: "2026-12-20T10:00:00Z", shell_next: "on", shell_from: "2026-12-20T10:00:00Z" }, { key: B, title: "Birch demo", started_at: "2026-12-01T10:00:00Z" }] }), CONTRACT, brain, SUBJ)).el;
  const names = function () { return el.all("tbody")[0].all("shell-cell-ref").map(function (x) { return x.textContent }).join() };
  ok("the list as it is", names() === "Larkfield weekly,Birch demo", names());
  // TablePage: a list card holds no search box; finding is the sidebar's search, by the brand
  ok("a list card draws no search box", el.all("input").length === 0, el.all("input").length);
  ok("its other pickers stay (the time)", el.all("select").length === 1, el.all("select").length);
  console.log(failed ? "search " + failed + " failed" : "search all passed"); process.exit(failed ? 1 : 0);
})();
