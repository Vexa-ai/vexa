"use strict";
// a kv row as a share of a whole (“3 of 250 (1%)”) and its low line, both in the page's own words, computed when drawn and written nowhere. node brain/packages/shell/tests/share_test.js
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
  "contract = json.loads(compile_package(S, 'shell')['contracts/composition.v1/components.json'])",
  "print(json.dumps({'contract': contract}))"].join("\n")], { cwd: OPEN }));
const CONTRACT = compiled.contract;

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
const row = function (n, of, extra) { return Object.assign({ label: "Of those sent", value: n, out_of: of, share: "{n} of {of} ({p}%)",
  low: "Most bots don’t end with a transcript", low_min: "20", low_pct: "20" }, extra || {}) };
const text = async function (r) { const d = await draw(doc, one("kv", { rows: [r] }), CONTRACT, fake, SUBJ); if (!d.el) console.log(JSON.stringify(d.refusals)); return d.el };

(async function () {
  let e = await text(row(3, 250));
  ok("share: 3 of 250 reads “3 of 250 (1%)” in the page's words", /3 of 250 \(1%\)/.test(e.textContent), e.textContent);
  ok("low: 250 sent, 1% got in: the page's line under it", e.all("shell-kv-low").length === 1 && /Most bots/.test(e.all("shell-kv-low")[0].textContent), e.textContent);
  e = await text(row(19, 500));
  ok("share: thousands separators and the rounding: 19 of 500 (4%)", /19 of 500 \(4%\)/.test(e.textContent) && e.all("shell-kv-low").length === 1, e.textContent);
  e = await text(row(60, 100));
  ok("no low line at 60%", /60 of 100 \(60%\)/.test(e.textContent) && !e.all("shell-kv-low").length, e.textContent);
  e = await text(row(20, 100));
  ok("no low line at exactly the line (20%)", !e.all("shell-kv-low").length, e.textContent);
  e = await text(row(1, 19));
  ok("no low line under low_min bots sent (19), whatever the share", /1 of 19 \(5%\)/.test(e.textContent) && !e.all("shell-kv-low").length, e.textContent);
  e = await text(row(0, 0));
  ok("a whole of 0 says nothing made up: the row is missing, no 0%", !/%/.test(e.textContent) && !e.all("shell-kv-low").length, e.textContent);
  e = await text({ label: "Of those sent", value: 5, out_of: 1200, share: "{n} of {of} ({p}%)" });
  ok("a share with no low says only the share", /5 of 1,200 \(0%\)/.test(e.textContent) && !e.all("shell-kv-low").length, e.textContent);
  e = await text({ label: "Sent", value: 250, as: "count" });
  ok("a plain count row is as before", /250/.test(e.textContent) && !/ of /.test(e.textContent), e.textContent);
  const src = require("fs").readFileSync(path.join(__dirname, "../ui/compose.js"), "utf8");
  ok("the Shell holds none of the page's words for it", src.indexOf("Most bots") < 0 && src.indexOf(" of {of} ") < 0);
  console.log(failed ? "share " + failed + " failed" : "share all passed");
  process.exit(failed ? 1 : 0);
})();
