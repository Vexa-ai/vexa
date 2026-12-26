"use strict";
// node brain/packages/shell/tests/rulepress_test.js · ui.rulepress (keep or drop a proposed rule), drawn with a fake brain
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
const doc = { createElement: function (t) { return new Node(t) }, createElementNS: function (ns, t) { return new Node(t) }, body: new Node("body"), activeElement: null,
  addEventListener: function (t, f) { if (t === "keydown") keys.push(f) }, removeEventListener: function (t, f) { var i = keys.indexOf(f); if (i >= 0) keys.splice(i, 1) } };


const tick = function () { return new Promise(function (r) { setTimeout(r, 0) }) };
const one = function (c, p) { return { v: "composition.v1", reads: { it: { call: "read", args: { key: { subject: true } } } },
  page: { c: "frame", p: { title: { read: "it", of: "/name" } }, kids: [{ c: c, p: p }] } } };
const SUBJ = "0190aaaa-0000-7000-8000-000000000001", ME = "me-1", EVE = "eve-1";
function fake(practices, records) {
  const writes = [];
  return { writes: writes, ask: async function () { return { name: "Call", fields: {} } },
    write: function (ops) { writes.push(ops); return Promise.resolve({ results: ops.map(function (o, i) { return o.op === "node" ? { id: "rule-new", rev: 1 } : {} }) }) }, fresh: function () {},
    whoami: function () { return Promise.resolve({ caller: ME }) },
    liveOf: function (kind, field, among) { return Promise.resolve(practices.filter(function (p) { return p.body.job === among[0] })) },
    byId: function (id) { return Promise.resolve((records || {})[id] || null) },
    href: function (k) { return "?record=" + k } };
}
const PR = function (id, by, at, v) { return { id: id, by: by, at: at, rev: 4, body: { kind: "JobPractice", job: "Recap this call", version: v } } };

(async function () {
  let b, r;
  // rulepress: Keep sets the state, the practice one version on, both facts, on the revs it read
  const RULE = { id: SUBJ, rev: 2, body: { kind: "JobRule", text: "Skip small talk", state: "proposed" }, links: [{ id: "p-old", kind: 103, dir: "out", readable: true }] };
  b = fake([], { [SUBJ]: RULE, "p-old": PR("p-old", ME, "2026-12-01", "v5") });
  r = (await draw(doc, one("rulepress", { label: "Keep", value: "in_use", current: "proposed", only: "proposed", move: "kept", stale: "Changed: reload" }), CONTRACT, b, SUBJ)).el;
  r.all("shell-ref-move")[0].click(); for (let i = 0; i < 4; i++) await tick();
  const k = b.writes[0] || [];
  ok("rulepress: Keep writes state, v6 and two changed facts on the revs read", k.length === 4 && k[0].rev === 2 && k[0].set.state === "in_use" && k[1].id === "p-old" && k[1].rev === 4 && k[1].set.version === "v6" && k[2].body.move === "kept" && k[3].node === SUBJ, k);
  b = fake([], { [SUBJ]: RULE }); b.write = function () { return Promise.reject(new Error("stale edit: it expects revision 2 (409)")) };
  b.byId = function (id) { return Promise.resolve(id === SUBJ ? RULE : PR("p-old", ME, "2026-12-01", "v5")) };
  r = (await draw(doc, one("rulepress", { label: "Keep", value: "in_use", current: "proposed", only: "proposed", move: "kept", stale: "Changed: reload" }), CONTRACT, b, SUBJ)).el;
  r.all("shell-ref-move")[0].click(); for (let i = 0; i < 4; i++) await tick();
  ok("rulepress: a stale press says so", r.all("shell-ref-move")[0].textContent === "Changed: reload", r.all("shell-ref-move")[0].textContent);
  r = (await draw(doc, one("rulepress", { label: "Keep", value: "in_use", current: "in_use", only: "proposed", move: "kept" }), CONTRACT, b, SUBJ)).el;
  ok("rulepress: not drawn while the rule is not in the state it is for", r.all("shell-ref-move").length === 0);

  console.log(failed + " failed"); process.exit(failed ? 1 : 0);
})().catch(function (e) { console.log("FAIL threw " + e.stack); process.exit(1) });
