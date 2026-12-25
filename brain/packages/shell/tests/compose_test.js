/* node brain/packages/shell/tests/compose_test.js · the Sample package's page, compiled by pkg, checked and drawn against
 * a fake brain into a small DOM that refuses markup */
const path = require("path");
const { execFileSync } = require("child_process");
const { LABELS, ARROWS, WORDS } = require("./compiled.js");          // the compiled words, loaded before anything draws
const shell = require("../ui/compose.js"), { check, draw, watch } = shell, MISSING = WORDS.missing;

let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }
// same: the value drawn equals the value expected, compared whole (ok takes a truth; an array or a string is always true)
function same(name, got, want) { ok(name, JSON.stringify(got) === JSON.stringify(want), { got: got, want: want }) }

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
Node.prototype.click = function () { if (this.on && this.on.click) this.on.click() };
Node.prototype.appendChild = function (c) { c.parentNode = this; this.childNodes.push(c); return c };
Node.prototype.insertBefore = function (c, ref) { c.parentNode = this; var i = this.childNodes.indexOf(ref); this.childNodes.splice(i < 0 ? this.childNodes.length : i, 0, c); return c };
Node.prototype.removeChild = function (c) { this.childNodes.splice(this.childNodes.indexOf(c), 1); c.parentNode = null; return c };
Node.prototype.all = function (sel) { var out = []; (function walk(n) { n.childNodes.forEach(function (c) {
  if (c.tagName === sel || (c.className + " " + ((c.attrs || {}).class || "")).split(" ").indexOf(sel) >= 0) out.push(c); walk(c) }) })(this); return out };
Node.prototype.shown = function (sel) { var out = []; (function walk(n) { n.childNodes.forEach(function (c) { if (c.hidden === true) return;   // what a person sees: a hidden part (a section whose when is not among its words) and all under it left out
  if (c.tagName === sel || (c.className + " " + ((c.attrs || {}).class || "")).split(" ").indexOf(sel) >= 0) out.push(c); walk(c) }) })(this); return out };
Node.prototype.focus = function () { doc.activeElement = this };
Node.prototype.contains = function (x) { for (; x; x = x.parentNode) if (x === this) return true; return false };
Node.prototype.querySelector = function (sel) {   // ".a" or '.a[data-x="v"]' only
  var m = /^\.([\w-]+)(?:\[([\w-]+)="([^"]*)"\])?$/.exec(sel); if (!m) return null;
  return this.all(m[1]).filter(function (n) { return !m[2] || n.getAttribute(m[2]) === m[3] })[0] || null };
const keys = [];
const doc = { createElement: function (t) { return new Node(t) }, createTextNode: function (t) { const n = new Node("#text"); n._text = String(t); return n }, createTextNode: function (t) { const n = new Node("#text"); n._text = String(t); return n }, createElementNS: function (ns, t) { return new Node(t) }, body: new Node("body"), activeElement: null,
  addEventListener: function (t, f) { if (t === "keydown") keys.push(f) }, removeEventListener: function (t, f) { var i = keys.indexOf(f); if (i >= 0) keys.splice(i, 1) } };

const KEY = "story:p1";
const record = { name: "One rule", fields: { number: "P1", state: "ruled", rules: ["a", "b"] } };
function brainOf(rec, view) {
  const asked = [];
  return { asked: asked, ask: async function (call, args) { asked.push([call, args]);
    if (call === "read") return args.key === KEY ? rec : null;
    if (call === "projection") return args.params.key === KEY ? view : null;
    throw new Error("no call " + call) } };
}

(async function () {
  ok("check: the compiled Sample page passes", check(PAGE, CONTRACT).length === 0, check(PAGE, CONTRACT));

  function refused(mut, has) { const p = JSON.parse(JSON.stringify(PAGE)); mut(p); const r = check(p, CONTRACT); return r.some(function (x) { return x.indexOf(has) >= 0 }) ? true : r }
  ok("check: an unknown component is refused by name", refused(function (p) { p.page.kids[0].c = "chart" }, 'unknown component "chart"') === true);
  ok("check: an unknown prop is refused by name", refused(function (p) { p.page.p.colour = "x" }, "frame has no prop colour") === true);
  ok("check: a missing required prop is refused", refused(function (p) { delete p.page.p.title }, "frame needs title") === true);
  ok("check: kids on a component that holds none are refused", refused(function (p) { p.page.kids[0].kids = [] }, "kv holds no kids") === true);
  ok("check: an unknown row field is refused", refused(function (p) { p.page.kids[0].p.rows[0].tone = "x" }, "unknown field tone") === true);
  ok("check: a read the page does not declare is refused", refused(function (p) { p.page.p.title.read = "other" }, "does not declare") === true);
  ok("check: a call other than read or projection is refused", refused(function (p) { p.reads.it.call = "press" }, "is not read or projection") === true);
  ok("check: a Type prop that names no Type is refused", refused(function (p) { p.page.kids[0] = { c: "board", p: { kind: "<b>", items: [] } } }, "a Type is named by its name") === true);

  const brain = brainOf(record, [{ rules: [{ text: "a" }, { text: "<b>bold</b>" }], done: [], words: [{ who: "2026-12-07", text: "w" }] }]);
  const r = await draw(doc, PAGE, CONTRACT, brain, KEY);
  ok("draw: nothing refused", r.refusals.length === 0, r.refusals);
  ok("draw: each read asked once, with the subject's key", brain.asked.length === 2 && brain.asked[0][1].key === KEY && brain.asked[1][1].params.key === KEY
     && brain.asked[1][1].name === "story_view", brain.asked);
  const el = r.el;
  ok("draw: the title and eyebrow come from the record", el.all("h1")[0].textContent === "One rule" && el.all("shell-eyebrow")[0].textContent === "P1");
  ok("draw: section titles come from the page", el.all("h2").map(function (h) { return h.textContent }).join("|") === "Rules|Done|Words");
  const dd = el.all("dd");
  ok("draw: kv shows the label and the value", el.all("dt")[0].textContent === "State" && dd[0].textContent === "ruled");
  ok("draw: a missing value is a muted mark", dd[1].textContent === MISSING && dd[1].all("shell-missing").length === 1);
  const texts = el.all("shell-text").map(function (t) { return t.textContent });
  ok("draw: thread rows from the projection, markup kept as text", texts.join("|") === "a|<b>bold</b>|w", texts);
  ok("draw: no row has who, so no who column is drawn", el.all("shell-who").length === 1 && el.all("shell-no-who").length === 1);
  ok("draw: some rows have who, so the others show the muted mark", el.all("shell-who")[0].textContent === require("../ui/when.js").full("2026-12-07") && el.all("shell-who")[0].getAttribute("title") === "2026-12-07"
     && (await draw(doc, PAGE, CONTRACT, brainOf(record, [{ rules: [], done: [{ who: "x", text: "a" }, { text: "b" }] }]), KEY)).el.all("shell-who").map(function (w) { return w.textContent }).join("|") === "x|" + MISSING);
  const empties = el.all("shell-empty");
  ok("draw: an empty list shows the page's empty word", empties[0].textContent === "None");
  ok("draw: an empty list's text is the page's, marked empty", empties.length === 1);

  const none = await draw(doc, PAGE, CONTRACT, brainOf(null, null), "story:other");
  ok("draw: a record that is not there draws every value missing", none.el.all("h1")[0].textContent === MISSING && none.el.all("dd").every(function (d) { return d.textContent === MISSING }));
  // Strip: counts over a list on one line, each a link to its rows; a bad count over 0 gets the red dot, at 0 none
  { const ST = { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "Job runs" }, kids: [
      { c: "strip", p: { items: [{ label: "working", count: "3", href: "?t=AgentJob&st=claimed" }, { label: "stuck", count: "1", tone: "bad" },
                                 { label: "waiting", count: "50+", href: "?t=AgentJob&st=waiting" }, { label: "off", count: "2", href: "https://elsewhere.example" }] } }] } };
    ok("strip: passes the check", check(ST, CONTRACT).length === 0, check(ST, CONTRACT));
    const se = (await draw(doc, ST, CONTRACT, brainOf(record, null), KEY)).el, its = se.all("shell-strip-item");
    ok("strip: an item a count, its count then its word", its.length === 4 && its.map(function (x) { return x.textContent }).join("|") === "3working|1stuck|50+waiting|2off", its.map(function (x) { return x.textContent }));
    ok("strip: a page link is a link, one off this page is not", its[0].tagName === "a" && its[0].getAttribute("href") === "?t=AgentJob&st=claimed" && its[3].tagName === "span" && its[1].tagName === "span",
       its.map(function (x) { return x.tagName }));
    ok("strip: a bad count over 0 is marked", /shell-tone-bad/.test(its[1].className) && !/shell-tone/.test(its[0].className), its[1].className);
    const ST0 = JSON.parse(JSON.stringify(ST)); ST0.page.kids[0].p.items[1].count = "0";
    const z = (await draw(doc, ST0, CONTRACT, brainOf(record, null), KEY)).el.all("shell-strip-item");
    ok("strip: none stuck: no red", !/shell-tone/.test(z[1].className), z[1].className);
  }
  // Sourced: each number with its source and age; the check is worked out here against the ledger, never stored
  { const h2 = new Date(Date.now() - 2 * 3600e3 - 60e3).toISOString(), d2 = new Date(Date.now() - 25 * 3600e3).toISOString(), now0 = new Date().toISOString();
    const items = [{ label: "Total", field: "total_cents", as: "cents" }, { label: "Minutes", field: "minutes", as: "number" }];
    const SRC = function (rows, more) { return { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "Account" }, kids: [
      { c: "sourced", p: Object.assign({ unit: "$", items: items, rows: rows, compare: "total_cents" }, more || {}) }] } } };
    const good = [{ source: "example.com", at: h2, total_cents: 123456, minutes: 42 }, { source: "example.com", at: d2, total_cents: 999 }];
    const one = async function (rows, more) { return (await draw(doc, SRC(rows, more), CONTRACT, brainOf(record, null), KEY)).el };
    const tx = function (e, c) { return e.all(c).map(function (x) { return x.textContent }) };
    ok("sourced: passes the check", check(SRC(good, { ledger: "123456" }), CONTRACT).length === 0, check(SRC(good, { ledger: "123456" }), CONTRACT));
    let e = await one(good, { ledger: "123456" });
    same("sourced: each number from the newest read only, cents as $, with “from example.com, read 2 h ago”",
       [tx(e, "shell-sourced-v"), tx(e, "shell-sourced-src")], [["$1,234.56", "42"], ["from example.com, read 2 h ago", "from example.com, read 2 h ago"]]);
    same("sourced: the ledger equals the read: agrees", [tx(e, "shell-sourced-check"), e.all("shell-sourced-agrees").length], [["Checked: agrees"], 1]);
    e = await one(good, { ledger: "1234560000", ledger_per: "10000" });
    same("sourced: a ledger in millionths of a dollar (ledger_per 10000) is compared in cents", tx(e, "shell-sourced-check"), ["Checked: agrees"]);
    e = await one(good, { ledger: "123457" });
    same("sourced: one cent apart still agrees", tx(e, "shell-sourced-check"), ["Checked: agrees"]);
    e = await one(good, { ledger: "123206" });
    same("sourced: the ledger $2.50 under the read: example.com is $2.50 higher", [tx(e, "shell-sourced-check"), e.all("shell-sourced-differs").length], [["Checked: example.com is $2.50 higher"], 1]);
    e = await one(good, { ledger: "123706" });
    same("sourced: and the other way: example.com is $2.50 lower", tx(e, "shell-sourced-check"), ["Checked: example.com is $2.50 lower"]);
    e = await one([{ source: "example.com", at: d2, total_cents: 500 }], { ledger: "500" });
    same("sourced: a read older than 24 h: its number and age stand, the check can't", [tx(e, "shell-sourced-v")[0], tx(e, "shell-sourced-check")],
       ["$5.00", ["Can't check \u00b7 the read is older than 24 h"]]);
    e = await one(good, {});
    same("sourced: no ledger value: Can't check", tx(e, "shell-sourced-check"), ["Can't check \u00b7 no ledger value"]);
    e = await one([{ source: "example.com", at: now0, error: "totals.read: 503" }].concat(good), { ledger: "123456" });
    same("sourced: a failed newest read: Can't check and its error, never an older number", [tx(e, "shell-sourced-v"), tx(e, "shell-sourced-src"), tx(e, "shell-sourced-check")],
       [["Can't check", "Can't check"], ["totals.read: 503", "totals.read: 503"], ["Can't check \u00b7 the read failed: totals.read: 503"]]);
    e = await one([{ at: now0, total_cents: 500, minutes: 1 }], { ledger: "500" });
    same("sourced: a read with no source draws no number and checks nothing", [tx(e, "shell-sourced-v"), tx(e, "shell-sourced-src")[0], tx(e, "shell-sourced-check")],
       [["Can't check", "Can't check"], "no source on the read", ["Can't check \u00b7 no source on the read"]]);
    e = await one([], { ledger: "500" });
    same("sourced: no read at all: Can't check · not read yet", [tx(e, "shell-sourced-v"), tx(e, "shell-sourced-src"), tx(e, "shell-sourced-check")],
       [["Can't check", "Can't check"], ["not read yet", "not read yet"], ["Can't check \u00b7 not read yet"]]);
    e = await one([{ source: "example.com", at: h2, total_cents: 0 }], { ledger: "0" });
    same("sourced: a field the read lacks is Can't check with the read's source; $0.00 against 0 agrees", [tx(e, "shell-sourced-v"), tx(e, "shell-sourced-src")[1], tx(e, "shell-sourced-check")],
       [["$0.00", "Can't check"], "from example.com, read 2 h ago", ["Checked: agrees"]]);
    e = await one(good.slice().reverse(), { ledger: "123456" });
    same("sourced: the newest read is the newest by its at, whatever order the rows come in", tx(e, "shell-sourced-v")[0], "$1,234.56");
    e = await one(good, { adds: [{ sum: 1300000000, counted: 2, skipped: 0 }], takes: [{ sum: 65440000, counted: 31, skipped: 0 }], ledger_per: "10000" });
    same("sourced: a ledger of sums, adds minus takes in millionths: agrees", tx(e, "shell-sourced-check"), ["Checked: agrees"]);
    e = await one(good, { adds: [{ sum: 1300000000, counted: 2, skipped: 0 }], takes: [{ sum: 65440000, counted: 30, skipped: 1 }], ledger_per: "10000" });
    same("sourced: a sum that skipped records is never taken for the whole", tx(e, "shell-sourced-check"), ["Can't check \u00b7 1 records without a number"]);
    e = await one(good, { adds: [{ sum: 1300000000, counted: 2, skipped: 0, whole: "true" }], takes: [{ sum: 65440000, counted: 30, skipped: 0, whole: "false", group_name: "Finance" }], ledger_per: "10000" });
    same("sourced: a sum not whole for this person (not in the group): Can't check, never a part for the whole", tx(e, "shell-sourced-check"), ["Can't check \u00b7 only Finance's members see every record"]);
    e = await one(good, { adds: [{ sum: 1300000000, counted: 2, skipped: 0 }], takes: [{ sum: 65440000, counted: 30, skipped: 3 }], ledger_per: "10000", skipped: "{n} entries still open, with no total yet" });
    same("sourced: skipped in the package's words: why the check waits", tx(e, "shell-sourced-check"), ["Can't check \u00b7 3 entries still open, with no total yet"]);
    const SUMREAD = { v: "composition.v1", reads: { added: { call: "sum", args: { node: { subject: true }, kind: 109, dir: "in", field: "amount_micro", of: "Entry", group: { key: "sample:group" } }, watch: true } },
      page: { c: "frame", p: { title: "x" }, kids: [{ c: "sourced", p: { items: items, rows: [], compare: "total_cents", adds: { read: "added", of: "" } } }] } };
    ok("sum read: passes the check", check(SUMREAD, CONTRACT).length === 0, check(SUMREAD, CONTRACT));
    const SUMBAD = JSON.parse(JSON.stringify(SUMREAD)); SUMBAD.reads.added.args.node = "abc"; SUMBAD.reads.added.args.dir = "up"; SUMBAD.reads.added.args.of = "entry; drop"; SUMBAD.reads.added.args.group = "22222222-2222-4222-8222-222222222222";
    ok("sum read: over the page's own record only, dir in or out, of a kind name, its group by key", check(SUMBAD, CONTRACT).filter(function (m) { return /sum read/.test(m) }).length === 4, check(SUMBAD, CONTRACT));
    const SUMRD = JSON.parse(JSON.stringify(SUMREAD)); SUMRD.reads.added.args.readers = { key: "ledger:readers" };
    same("sum read: readers, a group by its key, is allowed", check(SUMRD, CONTRACT), []);
    SUMRD.reads.added.args.readers = "22222222-2222-4222-8222-222222222222";
    same("sum read: readers that is no key is refused", check(SUMRD, CONTRACT).filter(function (m) { return /readers/.test(m) }).length, 1);
    e = await one(good, { compare: "" });
    ok("sourced: no compare: no check line", e.all("shell-sourced-check").length === 0, e.all("shell-sourced-check").length);
  }
  // on a phone: phone out|fold|only, figures, a short checklist, a section's anchor
  { const ago = new Date(Date.now() - 3600e3).toISOString(), later = new Date(Date.now() + 3600e3).toISOString();
    const PH = { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "Plan" }, kids: [
      { c: "figures", phone: "only", kids: [
        { c: "figure", p: { label: "Finish, estimated", take: "newest", field: "finish", format: "date", rows: [{ key: "l3" }, { key: "l2", finish: "2026-12-15T18:00:00Z" }, { key: "l1", finish: "2026-12-14T18:00:00Z" }] } },   // the newest says no finish: the one before it
        { c: "figure", p: { label: "Jobs past their end", take: "count", past: "ends", out: "done=done|dropped", rows: [
          { key: "a", ends: ago, done: "running" }, { key: "b", ends: ago, done: "done" }, { key: "c", ends: later, done: "running" }, { key: "d", ends: ago }] } },
        { c: "figure", p: { label: "Nothing", take: "newest", field: "finish", rows: [] } }] },
      { c: "section", phone: "only", p: { title: "Pieces, in order", more: "All pieces", more_href: "#done" }, kids: [
        { c: "checklist", p: { look: "short", items: [{ key: "p1", title: "Write the example", note: "long note", next: "x", order: "1", who: "Ruth", stage: "working", due: later }] } }] },
      { c: "section", phone: "fold", p: { title: "Done when", id: "done", fold: "on" }, kids: [{ c: "text", p: { value: "the list" } }] },
      { c: "text", phone: "out", p: { value: "a lane chart" } }] } };
    ok("phone: out, fold and only pass the check; anything else is refused", check(PH, CONTRACT).length === 0
      && check({ v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "x" }, phone: "hide" } }, CONTRACT).some(function (m) { return /phone is out, fold or only/.test(m) }), check(PH, CONTRACT));
    const ph = (await draw(doc, PH, CONTRACT, brainOf(record, null), KEY)).el;
    same("phone: each drawn element carries its phone class", [ph.all("shell-phone-only").length, ph.all("shell-phone-fold").length, ph.all("shell-phone-out").length], [2, 1, 1]);
    const fvs = ph.all("shell-figure-v").map(function (x) { return x.textContent });
    same("figures: newest is the first row's date; count is past their end and not done or dropped; none is the missing mark", fvs, ["15 Dec", "2", MISSING]);
    const cs = ph.all("shell-checklist-short")[0];
    ok("checklist short: its order, its title, who · due; no note, no next", !!cs && cs.all("shell-checklist-n")[0].textContent === "1" && cs.all("shell-checklist-note").length === 0
      && cs.all("shell-checklist-next").length === 0 && /^Ruth \u00b7 due /.test(cs.all("shell-checklist-meta")[0].textContent), cs && cs.all("shell-checklist-meta")[0].textContent);
    const pb = ph.all("shell-phone-press")[0];
    ok("phone fold: a real button with aria-expanded, the title's words; pressed, the section opens", !!pb && String(pb.tagName).toLowerCase() === "button" && pb.getAttribute("aria-expanded") === "false"
      && pb.all("shell-phone-press-t")[0].textContent === "Done when" && (pb.click(), pb.getAttribute("aria-expanded") === "true" && /shell-phone-open/.test(pb.parentNode.className)), pb && pb.tagName);
    ok("phone fold: refused on anything but a titled section", check({ v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "x" }, kids: [{ c: "text", phone: "fold", p: { value: "y" } }] } }, CONTRACT).some(function (m) { return /only a titled section folds/.test(m) }));
    const dn = ph.all("section").filter(function (x) { return x.id === "shell-s-done" })[0], lk = ph.all("shell-section-more")[0];
    ok("section: its id is its anchor, and “#done” links there", !!dn && !!lk && lk.getAttribute("href") === "#done", [dn && dn.id, lk && lk.getAttribute("href")]);
  }
  // Job: a press that files an AgentJob About the record, as the person, its own: never filed in a collection, even when a page names one
  { const JP = (file) => ({ v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "Idea" }, kids: [
      { c: "job", p: Object.assign({ label: "Think more", done: "Asked your agent", kind: "AgentJob", title: "Think more: {name}", role: "ideas", how: "Think about {name}", name: "Write to Larkfield" }, file ? { file: file } : {}) }] } });
    ok("job: passes the check with a file and with none", check(JP("collection:jobs/job-records"), CONTRACT).length === 0 && check(JP(null), CONTRACT).length === 0, [check(JP(null), CONTRACT)]);
    // a person who is not the operator: Job records is not theirs to see (byKey 404s) and a write
    // linking anything into it is refused; the press still files the job, About the record alone, and says Queued
    const press = async (file) => {
      const b = brainOf(record, null), keys = [], wrote = [];
      b.byKey = async (k) => { keys.push(k); throw new Error("404") };
      b.write = async (ops) => { wrote.push(ops); if (ops.some((o) => o.op === "link" && o.kind === "in")) throw new Error("404"); return { results: [{ id: "job-1" }] } };
      b.find = async () => ({ results: [] }); b.href = (k) => "?o=" + k;
      const e = (await draw(doc, JP(file), CONTRACT, b, KEY)).el, btn = e.all("shell-job")[0].all("button")[0];
      btn.click(); for (let i = 0; i < 4; i++) await new Promise((r) => setTimeout(r, 0));
      const said = e.all("shell-ask")[0];
      return { keys: keys, ops: wrote[0] || [], disabled: btn.disabled, what: (said.all("shell-ask-what")[0] || {}).textContent };
    };
    for (const f of ["collection:jobs/job-records", null]) {
      const r = await press(f);
      ok("job, a non-operator person, file " + f + ": nothing looked up, filed About the record alone, Queued", r.keys.length === 0
         && r.ops.length === 2 && r.ops[0].body.role === "ideas" && r.ops[0].body.title === "Think more: Write to Larkfield" && r.ops[1].kind === 103
         && !r.ops.some((o) => o.kind === "in") && /^Queued /.test(r.what || ""), r);
    }
  }
  // Job press: every press says what happened to its request, read from the job it made, never silent
  { const JP2 = { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "Larkfield" }, kids: [
      { c: "job", p: { label: "Research this company", done: "Asked your agent", kind: "AgentJob", title: "Research {name}", role: "any", how: "Research {name}", name: "Larkfield", file: "collection:jobs/job-records" } }] } };
    const tick = () => new Promise((r) => setTimeout(r, 0)), ticks = async (n) => { for (let i = 0; i < n; i++) await tick() };
    const mk = (job, opts) => { opts = opts || {}; const b = brainOf(record, null), finds = [];
      b.write = opts.write || (async () => ({ results: [{ id: "job-9" }] }));
      b.find = async (a) => { finds.push(a); return { results: job ? [job] : [] } };
      b.href = (k) => "?o=" + k; if (opts.wait) b.pressWait = opts.wait; return { b, finds } };
    const at = (min) => new Date(Date.now() - min * 60000).toISOString();
    const look = async (job, opts) => { const m = mk(job, opts); const e = (await draw(doc, JP2, CONTRACT, m.b, KEY)).el; await ticks(3);
      const said = e.all("shell-ask")[0], btn = e.all("shell-job")[0].all("button")[0];
      return { e, m, btn, said, what: (said.all("shell-ask-what")[0] || {}).textContent, why: (said.all("shell-ask-why")[0] || {}).textContent,
               todo: (said.all("shell-ask-do")[0] || {}).textContent, job: (said.all("shell-ask-job")[0] || {}).href || null } };
    let v = await look(null);
    ok("press: its line has a class of its own, never the Press part's pill (shell-press)", !/\bshell-press\b/.test(v.said.className) && /\bshell-ask\b/.test(v.said.className), v.said.className);
    ok("press: never pressed, a plain button and no line", v.said.hidden === true && !v.btn.disabled, v.said.hidden);
    ok("press: it asks for the newest job About this record with its title", v.m.finds[0] && JSON.stringify(v.m.finds[0].where).indexOf('"record.title","op":"eq","value":"Research Larkfield"') > 0 && v.m.finds[0].desc === true, v.m.finds[0]);
    v = await look({ id: "j1", body: { stage: "waiting" }, at: at(2) });
    ok("press: after a reload, a queued job says so with the page's words and a link to it; the button stays off", /^Queued /.test(v.what) && v.why === "\u00B7 Asked your agent" && v.job === "?o=j1" && !!v.btn.disabled, [v.what, v.why, v.todo, v.job, !!v.btn.disabled, v.btn.textContent]);
    v = await look({ id: "j1", body: { stage: "waiting" }, at: at(12) });
    ok("press: queued 10 min or more says nobody took it, and what to do", v.what === "Queued 12 min" && /no agent has taken it/.test(v.why) && /agent that can see it/.test(v.todo), [v.what, v.why, v.todo, v.job, !!v.btn.disabled, v.btn.textContent]);
    v = await look({ id: "j1", body: { stage: "claimed" }, at: at(1) });
    ok("press: claimed says Running and when it was taken", v.what === "Running" && /^\u00B7 taken /.test(v.why) && !!v.btn.disabled, [v.what, v.why, v.todo, v.job, !!v.btn.disabled, v.btn.textContent]);
    v = await look({ id: "j1", body: { stage: "done", next: "Mapped 6 people" }, at: at(1) });
    ok("press: done says when and what was done; the button is on again", /^Done /.test(v.what) && v.why === "\u00B7 Mapped 6 people" && !v.btn.disabled, [v.what, v.why, v.todo, v.job, !!v.btn.disabled, v.btn.textContent]);
    v = await look({ id: "j1", body: { stage: "failed", next: "the site not reachable" }, at: at(1) });
    ok("press: failed says the job's reason, and the button says Retry", /^Failed /.test(v.what) && /the job reported: the site not reachable/.test(v.why) && v.btn.textContent === "Retry" && !v.btn.disabled, [v.what, v.why, v.todo, v.job, !!v.btn.disabled, v.btn.textContent]);
    v = await look(null); v.btn.click(); await ticks(4);
    ok("press: a press sends, then says Queued with its job's link", /^Queued /.test((v.said.all("shell-ask-what")[0] || {}).textContent) && (v.said.all("shell-ask-job")[0] || {}).href === "?o=job-9", v.said.textContent);
    v = await look(null, { write: async () => { throw new Error("you may not change Larkfield") } }); v.btn.click(); await ticks(4);
    ok("press: a refusal says so in words, with what to do; the button is on again", (v.said.all("shell-ask-what")[0] || {}).textContent === "Refused" && /you may not change Larkfield/.test(v.said.textContent) && /Ask its owner/.test(v.said.textContent) && !v.btn.disabled, v.said.textContent);
    v = await look(null, { wait: 30, write: () => new Promise(() => {}) }); v.btn.click(); await new Promise((r) => setTimeout(r, 60));
    ok("press: no answer in time says Not sent, why and Retry: never a stuck button", (v.said.all("shell-ask-what")[0] || {}).textContent === "Not sent" && /did not answer/.test(v.said.textContent) && v.btn.textContent === "Retry" && !v.btn.disabled, v.said.textContent);
  }
  // kv: a row's own link pattern (a mail thread): its value, encoded, in an https link; any other pattern draws plain text
  { const kvPage = (href, value) => ({ v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "Ask" }, kids: [
      { c: "kv", p: { rows: [{ label: "Mail thread", value: value, href: href }] } }] } });
    const linkOf = async (href, value) => { const e = (await draw(doc, kvPage(href, value), CONTRACT, brainOf(record, null), KEY)).el; const a = e.all("shell-web-link")[0]; return a ? { href: a.href || a.attrs && a.attrs.href || (a.getAttribute && a.getAttribute("href")), text: a.textContent } : null };
    let l = await linkOf("https://mail.example.com/thread/{value}", "0123456789abcdef");
    ok("kv href: the value in the row's pattern, an https link that opens apart", l && l.href === "https://mail.example.com/thread/0123456789abcdef" && l.text === "0123456789abcdef", l);
    l = await linkOf("https://mail.example.com/thread/{value}", "a b/../x?y");
    ok("kv href: the value is encoded, so it never leaves its place in the pattern", l && l.href === "https://mail.example.com/thread/a%20b%2F..%2Fx%3Fy", l);
    l = await linkOf("javascript:alert({value})", "1");
    ok("kv href: a pattern that is no https link draws the value plain", l === null, l);
    l = await linkOf("https://{value}", "evil.test");
    ok("kv href: the record never picks the site: a slot before the pattern's own host draws plain", l === null, l);
    l = await linkOf("https://{value}.example.com/x", "evil");
    ok("kv href: nor a slot in the host", l === null, l);
    l = await linkOf("https://example.com/no-slot", "1");
    ok("kv href: a pattern with no {value} draws the value plain", l === null, l);
  }

  // Checklist: lines read in full; open ones say when they're due, or late in plum once that time has passed
  { const past = new Date(Date.now() - 600e3).toISOString(), soon = new Date(Date.now() + 3600e3).toISOString();
    const CL = { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "Plan" }, kids: [
      { c: "checklist", p: { words: "done=Met|working=Partly", tones: "done=good|working=wait|waiting=off", more: "due {t}|{t} \u00b7 late|no time yet", items: [
        { key: "a", group: "Pages", title: "Opens", note: "you opened it", stage: "done", due: past },
        { key: "b", group: "Pages", title: "Grew", note: "snapshot", stage: "working", due: past },
        { key: "c", group: "Data", title: "Feeds", stage: "waiting", due: soon },
        { key: "d", group: "Data", title: "Keywords", stage: "waiting" }, { key: "e", group: "Data", title: "Gone", stage: "dropped" }] } }] } };
    ok("checklist: passes the check", check(CL, CONTRACT).length === 0, check(CL, CONTRACT));
    const cl = (await draw(doc, CL, CONTRACT, brainOf(record, null), KEY)).el, it = cl.all("shell-checklist-item"), due = cl.all("shell-checklist-due");
    ok("checklist: a head a group, a line an item, the title whole", cl.all("shell-checklist-group").length === 2 && it.length === 4 && cl.all("shell-checklist-title")[0].textContent === "Opens");
    ok("checklist: a done line says its word, not a time", due[0].textContent === "Met", due[0].textContent);
    ok("checklist: past its time an open line is late, in plum", /late$/.test(due[1].textContent) && /shell-checklist-late/.test(due[1].className), due[1].textContent);
    ok("checklist: before its time it says due", /^due /.test(due[2].textContent) && !/late/.test(due[2].className), due[2].textContent);
    ok("checklist: no time says so", due[3].textContent === "no time yet", due[3].textContent);
    { const dd = (d) => new Date(Date.now() + d * 864e5).toISOString().slice(0, 10);
      const DD = { v: "composition.v1", reads: {}, page: { c: "checklist", p: { items: [{ key: "t", title: "Today", stage: "waiting", due: dd(0) }, { key: "y", title: "Yesterday", stage: "waiting", due: dd(-1) }] } } };
      const du = (await draw(doc, DD, CONTRACT, brainOf(record, null), KEY)).el.all("shell-checklist-due");
      ok("checklist: a due day alone is late only once that day is over", !/late/.test(du[0].className) && /late/.test(du[1].className), du.map(function (d) { return d.textContent })) }
    ok("checklist: a dropped line is left out", it.length === 4 && cl.all("shell-checklist-title").every(function (t) { return t.textContent !== "Gone" }));
    const OR = { v: "composition.v1", reads: {}, page: { c: "checklist", p: { items: [{ key: "x", title: "Third", order: "3" }, { key: "y", title: "First", order: "1" }, { key: "z", title: "None" }] } } };
    const ot = (await draw(doc, OR, CONTRACT, brainOf(record, null), KEY)).el.all("shell-checklist-title").map(function (t) { return t.textContent });
    ok("checklist: lines by order, low first, none last", ot.join() === "First,Third,None", ot);
    const SZ = { v: "composition.v1", reads: {}, page: { c: "checklist", p: { size: "{v} min", next: "Next: {v}", items: [{ key: "s", title: "Open", stage: "working", size: "240", next: "ask Ruth", due: soon }, { key: "t", title: "Met", stage: "done", size: "30", next: "nothing" }, { key: "u", title: "No time", stage: "waiting", size: "45" }] } } };
    const sz = (await draw(doc, SZ, CONTRACT, brainOf(record, null), KEY)).el, szd = sz.all("shell-checklist-due").map((x) => x.textContent);
    ok("checklist: an open line says its estimate before when it is due, and its next move under the note",
      /^240 min \u00b7 due /.test(szd[0]) && /^45 min/.test(szd[2]), szd);
    ok("checklist: a met line shows neither estimate nor next move", szd[1] !== undefined && !/min/.test(szd[1]) && sz.all("shell-checklist-next").length === 1 && sz.all("shell-checklist-next")[0].textContent === "Next: ask Ruth");
    ok("checklist: the dot follows the tone", /shell-tone-good/.test(cl.all("shell-checklist-dot")[0].className) && /shell-tone-off/.test(cl.all("shell-checklist-dot")[3].className));
  }
  const failing = { ask: async function () { throw new Error("down") } };
  ok("draw: a failed read draws as missing", (await draw(doc, PAGE, CONTRACT, failing, KEY)).el.all("h1")[0].textContent === MISSING);
  // Progress (a plan's bar): m of n done of those not dropped, the next open one by order, how long since the newest update;
  // a chip column's tones put a status class on its chips, never a hash tint
  { const ago = new Date(Date.now() - 12 * 60000).toISOString();
    const PR = { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "Plan" }, kids: [
      { c: "progress", p: { rows: [{ key: "a", name: "Bar", stage: "done", order: "1" }, { key: "b", name: "Timeline", stage: "working", order: "3", finish_by: "2026-12-11T21:00:00Z" },
        { key: "c", name: "Done list", stage: "waiting", order: "2" }, { key: "d", name: "Old", stage: "dropped", order: "0" }], updated: [{ at: "2026-12-01T10:00:00Z" }, { at: ago }] } },
      { c: "table", p: { columns: [{ key: "name", label: "Done when", as: "text" }, { key: "stage", label: "Status", as: "chip", words: "done=Met|waiting=Not yet", tones: "done=good|waiting=off" }],
        rows: [{ key: "a", name: "Bar", stage: "done" }, { key: "c", name: "Done list", stage: "waiting" }] } }] } };
    ok("progress: a page with a bar and toned chips passes the check", check(PR, CONTRACT).length === 0, check(PR, CONTRACT));
    const pr = await draw(doc, PR, CONTRACT, brainOf(record, null), KEY), bar = pr.el.all("shell-progress")[0];
    ok("progress: 1 of 3 done (dropped left out); next is the open one first by order", bar && bar.all("shell-progress-count")[0].textContent === "1 of 3 done"
       && bar.all("shell-progress-next")[0].textContent === "Next: Done list", bar && bar.textContent);
    { const late = (fb) => ({ v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "Plan" }, kids: [{ c: "progress", p: { rows: [{ key: "b", name: "Timeline", stage: "working", finish_by: fb }], updated: [] } }] } });
      const day = (d) => new Date(Date.now() + d * 864e5).toISOString().slice(0, 10), past = await draw(doc, late(new Date(Date.now() - 8 * 6e4).toISOString()), CONTRACT, brainOf(record, null), KEY);
      const soon = await draw(doc, late(new Date(Date.now() + 8 * 6e4).toISOString()), CONTRACT, brainOf(record, null), KEY), today = await draw(doc, late(day(0)), CONTRACT, brainOf(record, null), KEY), gone = await draw(doc, late(day(-1)), CONTRACT, brainOf(record, null), KEY);
      const shows = (d) => { const l = d.el.all("shell-progress-late")[0]; return !!l && !l.hidden };
      same("progress: next past its finish-by says “· late”; not yet, or a day not over yet, doesn't", [shows(past), shows(soon), shows(today), shows(gone), past.el.all("shell-progress-late")[0].textContent], [true, false, false, true, "\u00b7 late"]); }
    ok("progress: updated says how long since the newest update", bar && /^Updated 12 min ago \u00b7 \d\d:\d\d$/.test(bar.all("shell-progress-updated")[0].textContent), bar && bar.all("shell-progress-updated")[0].textContent);
    ok("progress: a segment a row, done ones mint", bar && bar.all("shell-progress-seg").length === 3 && bar.all("shell-progress-seg-done").length === 1);
    const chips = pr.el.all("shell-chip");
    ok("table: a chip column's tones give its status class", chips.length === 2 && /shell-tone-good/.test(chips[0].className) && /shell-tone-off/.test(chips[1].className) && chips[0].textContent === "Met", chips.map(function (c) { return c.className }));
    ok("table: a phone hides no chip that holds a status (it is only never dotted)", chips.every(function (c) { return !/shell-grid-blank/.test(c.parentNode.className) }), chips.map(function (c) { return c.parentNode.className }));
    const none = await draw(doc, { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "Plan" }, kids: [{ c: "progress", p: { rows: [], updated: [] } }] } }, CONTRACT, brainOf(record, null), KEY);
    const all = await draw(doc, { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "Plan" }, kids: [{ c: "progress", p: { rows: [{ key: "a", name: "A", stage: "done" }, { key: "b", name: "B", stage: "done", order: "2" }], updated: [] } }] } }, CONTRACT, brainOf(record, null), KEY);
    ok("progress: all done reads m of m, with no next", all.el.all("shell-progress-count")[0].textContent === "2 of 2 done" && !all.el.all("shell-progress-next").length, all.el.all("shell-progress")[0].textContent);
    const ord = await draw(doc, { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "Plan" }, kids: [{ c: "progress", p: { rows: [{ key: "a", name: "Zed", stage: "waiting" }, { key: "b", name: "Beta", stage: "waiting", order: "2" }, { key: "c", name: "Alpha", stage: "waiting", order: "2" }], updated: [] } }] } }, CONTRACT, brainOf(record, null), KEY);
    ok("progress: next goes by order, then by name; a row with no order comes last", ord.el.all("shell-progress-next")[0].textContent === "Next: Alpha", ord.el.all("shell-progress-next")[0].textContent);
    ok("progress: nothing planned and no updates say so", none.el.all("shell-progress")[0].textContent === "Nothing planned yetNo updates yet", none.el.all("shell-progress")[0].textContent); }

  const bad = JSON.parse(JSON.stringify(PAGE)); bad.page.c = "chart";
  const br = await draw(doc, bad, CONTRACT, brain, KEY);
  ok("draw: a refused page draws nothing and asks nothing", br.el === null && br.refusals.length > 0);

  let fire = null; const live = Object.assign({}, brain, { ask: brain.ask, watch: function (c, a, cb) { fire = cb; return function () { fire = null } } });
  const target = new Node("div");
  const stop = await watch(doc, target, PAGE, CONTRACT, live, KEY);
  record.name = "Renamed"; await fire();
  ok("watch: a change redraws the page", target.all("h1")[0].textContent === "Renamed" && target.childNodes.length === 1);
  { const gap0 = shell.watchGap(); shell.watchGap(60);
    record.name = "Again"; await fire(); record.name = "And again"; await fire();
    ok("watch: changes in a quick run are held, never one drawing each", target.all("h1")[0].textContent === "Renamed", target.all("h1")[0].textContent);
    await new Promise((r) => setTimeout(r, 120));
    ok("watch: drawn once more after the gap, with the newest", target.all("h1")[0].textContent === "And again", target.all("h1")[0].textContent);
    shell.watchGap(gap0); }
  stop();
  ok("watch: stop ends the watch", fire === null);


  // ── what every page shares: blanks, lists, links, sources, board and tally, the labels ──────────────────────────────
  ok("words: the missing mark is the compiled words' own", shell.MISSING === WORDS.missing);
  const one = function (c, p) { return { v: "composition.v1", reads: { it: { call: "read", args: { key: { subject: true } } } },
    page: { c: "frame", p: { title: { read: "it", of: "/name" } }, kids: [{ c: c, p: p }] } } };
  const recBrain = function (rec, extra) { return Object.assign({ ask: async function () { return rec } }, extra || {}) };
  const blank = await draw(doc, one("kv", { rows: [{ label: "A", value: { read: "it", of: "/fields/a" } }, { label: "B", value: { read: "it", of: "/fields/b" } }] }),
    CONTRACT, recBrain({ name: "  ", fields: { a: " \n ", b: ["x-io.test", "", "y-io.test"] } }), KEY);
  ok("draw: a blank value is missing", blank.el.all("h1")[0].textContent === MISSING && blank.el.all("dd")[0].textContent === MISSING);
  { const SC = { v: "composition.v1", reads: { it: { call: "read", args: { key: { subject: true } } } }, page: { c: "frame", p: { title: "x" }, kids: [
      { c: "section", p: { title: "Listed", count: { read: "it", of: "/fields/rows" }, fold: "on" }, kids: [{ c: "text", p: { value: "rows" } }] },
      { c: "section", p: { title: "None listed", count: { read: "it", of: "/fields/none" } }, kids: [{ c: "text", p: { value: "none" } }] }] } };
    const sc = (await draw(doc, SC, CONTRACT, recBrain({ name: "S", fields: { rows: [{ a: 1 }, { a: 2 }, { a: 3 }], none: [] } }), KEY)).el;
    const cn = sc ? sc.all("shell-count").map(function (x) { return x.textContent }) : null;
    ok("section: a count given as a list says its rows (3); an empty list says none", JSON.stringify(cn) === '["3"]', cn) }
  { const BUT = function (when) { return { v: "composition.v1", reads: { it: { call: "read", args: { key: { subject: true } } } }, page: { c: "frame", p: { title: "x" }, kids: [
      { c: "section", p: { title: "After", when: { read: "it", of: "/fields/status" }, but: "active|joining" }, kids: [{ c: "text", p: { value: "full" } }] }] } } };
    const shownFor = async function (st) { const d = (await draw(doc, BUT(st), CONTRACT, recBrain({ name: "S", fields: st == null ? {} : { status: st } }), KEY)).el; return d.all("shell-section").filter(function (x) { return !x.hidden }).length };
    same("section but: hidden while when is one of its words; drawn for another, an unknown or an empty one", [await shownFor("active"), await shownFor("completed"), await shownFor("weird"), await shownFor(""), await shownFor(null)], [0, 1, 1, 1, 1]) }
  const said = await draw(doc, one("kv", { missing: "Can't check", rows: [{ label: "A", value: { read: "it", of: "/fields/a" } }, { label: "N", value: { read: "it", of: "/fields/n" }, as: "count" },
    { label: "F", value: { read: "it", of: "/fields/f" }, none: "None yet", none_if: { read: "it", of: "/fields/n" } }, { label: "G", value: { read: "it", of: "/fields/g" }, none: "None yet", none_if: { read: "it", of: "/fields/m" } }] }),
    CONTRACT, recBrain({ name: "P", fields: { n: 0 } }), KEY);
  ok("kv missing: an unset value says so in the page's words, a count of 0 reads 0, and one known to be none says that", JSON.stringify(said.el.all("dd").map((d) => d.textContent)) === JSON.stringify(["Can't check", "0", "None yet", "Can't check"]), said.el.all("dd").map((d) => d.textContent));
  const srcRow = (runs, read) => draw(doc, one("kv", { missing: "Can't check", rows: [{ label: "Read", value: "", read: read || "SourceRead:sample-source" }] }),
    CONTRACT, recBrain({ name: "P", fields: {} }, { find: async (a) => ({ results: a.kind === "Automation" ? [{ id: "a1", body: JSON.stringify({ kind: "Automation", steps: [{ connection: "sample-source" }] }) }, { id: "a2", body: JSON.stringify({ kind: "Automation", steps: [{ connection: "other" }] }) }] : [] }),
      factsOf: async (ids, kinds) => runs.filter((f) => ids.indexOf(f.id) >= 0 && kinds.indexOf(f.body.kind) >= 0) }), KEY);
  const tick = () => new Promise((r) => setTimeout(r, 5));
  const run = (id, ended, more) => ({ id: id, at: ended, body: Object.assign({ kind: "run", state: "done", ok: true, ended: ended }, more || {}) });
  let sr = await srcRow([run("a1", "2026-12-10T00:00:00Z"), run("a1", "2026-12-11T00:00:00Z"), run("a2", "2026-12-11T09:00:00Z")]); await tick();
  ok("kv read: the newest run of that source's automation, never another's", sr.el.all("dd")[0].textContent.includes("00:00") && !sr.el.all("dd")[0].textContent.includes("09:00"), sr.el.all("dd")[0].textContent);
  sr = await srcRow([run("a1", "2026-12-11T00:00:00Z")], "sample-source"); await tick(); ok("kv read: the source alone names it too", sr.el.all("dd")[0].textContent !== "Can't check", sr.el.all("dd")[0].textContent);
  sr = await srcRow([run("a1", "2026-12-11T00:00:00Z", { ok: false, state: "failed", error: "users.list: 502" })]); await tick();
  same("kv read: a failed run says it can't be checked, its error on hover", [sr.el.all("dd")[0].textContent, sr.el.all("dd")[0].attrs && sr.el.all("dd")[0].attrs.title], ["Can't check", "users.list: 502"]);
  sr = await srcRow([]); await tick(); ok("kv read: never ran, the same", sr.el.all("dd")[0].textContent === "Can't check", sr.el.all("dd")[0].textContent);
  ok("draw: a list of texts reads as one line", blank.el.all("dd")[1].textContent === "x-io.test, y-io.test");
  const refsPage = one("refs", { items: { read: "it", of: "/fields/orgs" }, empty: "None" });
  const linked = await draw(doc, refsPage, CONTRACT, recBrain({ name: "P", fields: { orgs: [{ key: "k1", name: "Larkfield" }, { key: "k2" }, { key: "k3", name: "Bad" }] } },
    { href: function (k) { return k === "k3" ? "javascript:alert(1)" : "?record=" + k } }), KEY);
  const refs = linked.el.all("shell-ref");
  ok("refs: each is a link labelled by the record's name", refs[0].tagName === "a" && refs[0].attrs.href === "?record=k1" && refs[0].textContent === "Larkfield");
  ok("refs: a name that is not there is the missing mark", refs[1].textContent === MISSING);
  ok("refs: an address that is no page address draws plain text", refs[2].tagName === "span" && !refs[2].attrs);
  const other = await draw(doc, refsPage, CONTRACT, recBrain({ name: "P", fields: { orgs: [{ key: "k1", name: "Larkfield" }] } },
    { href: function () { return "//evil.example/x" } }), KEY);
  ok("refs: a //host address is another site, drawn as plain text", other.el.all("shell-ref")[0].tagName === "span");
  const sorted = one("table", { sort: "name", columns: [{ key: "name", label: "Name", as: "text", href: "?t=Task&s=-name" },
    { key: "a", label: "A", as: "text", href: "javascript:alert(1)" }, { key: "b", label: "B", as: "text", href: "//evil.example/" }],
    rows: { read: "it", of: "/fields/xs" } });
  const sortHeads = (await draw(doc, sorted, CONTRACT, recBrain({ name: "T", fields: { xs: [{ key: "r", name: "x" }] } }), KEY)).el.all("shell-sort");
  ok("table: a header links to its sort on this page; a script or another site gets no link",
     sortHeads[0].attrs.href === "?t=Task&s=-name" && !(sortHeads[1].attrs && sortHeads[1].attrs.href) && !(sortHeads[2].attrs && sortHeads[2].attrs.href),
     sortHeads.map(function (h) { return h.attrs }));
  const plain = await draw(doc, refsPage, CONTRACT, recBrain({ name: "P", fields: { orgs: [{ key: "k1", name: "Larkfield" }] } }), KEY);
  ok("refs: with no href in the brain, names are plain text", plain.el.all("shell-ref")[0].tagName === "span");
  ok("refs: none shows the page's empty word", (await draw(doc, refsPage, CONTRACT, recBrain({ name: "P", fields: { orgs: [] } }), KEY)).el.all("shell-empty")[0].textContent === "None");
  const src = await draw(doc, one("thread", { items: { read: "it", of: "/fields/t" } }), CONTRACT,
    recBrain({ name: "P", fields: { t: [{ who: "2026-11-27", text: "a", source: "mail" }, { who: "2026-11-26", text: "b", source: " " }] } }), KEY);
  ok("thread: a row's source is drawn as a chip under its text, a blank one not at all", src.el.all("shell-chip").map(function (x) { return x.textContent }).join("|") === "mail");
  const CARDS = { "1": { body: { kind: "Card" }, facts: [] }, "2": { body: { kind: "Card" }, facts: [{ by: "op", body: { kind: "substrate", stage: "substrate" } }] },
    "3": { body: { kind: "Orphan" }, facts: [] } };
  const flowBrain = { byId: async function (id) { return CARDS[id] || null }, operator: async function () { return "op" }, byKey: async function () { return { vouched: true, by: "op",
    body: { base: { flow: { name: "work", stages: { todo: { kind: "active" }, done: { kind: "final" } } } } } } } };
  const bd = await draw(doc, one("board", { kind: "Card", items: { read: "it", of: "/fields/cards" } }), CONTRACT,
    recBrain({ name: "P", fields: { cards: [{ id: "1", name: "A", stage: "done" }, { id: "2", name: "Sub", stage: "done" }, { id: "3", name: "Unowned", stage: "todo" }] } }, flowBrain), KEY);
  ok("board: drawn by board.js, its columns from the Flow", bd.el.all("shell-stage").map(function (x) { return x.textContent }).join("|") === "todo|done"
     && bd.el.all("shell-card")[0].textContent === "A");
  ok("board: drawableItems keeps substrate and unowned records off it", bd.el.all("shell-card").map(function (x) { return x.textContent }).join("|") === "A");
  const noRead = await draw(doc, one("board", { kind: "Card", items: { read: "it", of: "/fields/cards" } }), CONTRACT,
    recBrain({ name: "P", fields: { cards: [{ id: "1", name: "A", stage: "done" }] } }), KEY);
  ok("board: a brain that cannot read the records draws none of them", noRead.el.all("shell-card").length === 0);
  const tl = await draw(doc, one("tally", { kind: "Card", by: "stage", rows: { read: "it", of: "/fields/rows" } }), CONTRACT,
    recBrain({ name: "P", fields: { rows: [{ key: "todo", count: 2 }] } }, flowBrain), KEY);
  ok("tally: drawn by tally.js, a stage with no row is missing", tl.el.all("shell-key").length === 2 && tl.el.all("shell-num")[4].textContent === MISSING);


  // ── People: its pages compile, pass the Shell's check and draw from the Shell's components only ──────────────────────
  ok("people: the Contact and Org pages pass the check", check(PEOPLE.Person, CONTRACT).length === 0 && check(PEOPLE.Company, CONTRACT).length === 0,
     [check(PEOPLE.Person, CONTRACT), check(PEOPLE.Company, CONTRACT)]);
  const org = await draw(doc, PEOPLE.Company, CONTRACT, Object.assign(recBrain({ name: "Larkfield", fields: {} }), { ask: async function (call) { return call === "read" ? { name: "Larkfield", fields: {} } : [{ sites: [{ url: "larkfield.test" }], financing: [{ text: "" }] }] } }), KEY);
  // a Frame holding the Page, its Fields in the aside; an empty fact says nothing; a website that is no https address is text, not a
  // link, in the aside's Fields, (this test DOM keeps a moved node under both parents: once each)
  const orgFacts = org.el.all("shell-fact").map(function (d) { return d.textContent }), orgFields = [...new Set(org.el.all("shell-field"))].map(function (d) { return d.textContent });
  ok("people: the Company page draws its name, its empty facts say nothing", org.el.all("h1").length === 1 && org.el.all("h1")[0].textContent === "Larkfield"
     && PEOPLE.Company.page.c === "frame" && PEOPLE.Company.page.kids.filter(function (k) { return k.c === "page" }).length === 1 && !orgFacts.length && orgFields[0] === "Websitelarkfield.test" && orgFields.length === 1 && !org.el.all("shell-fact-link").length, [orgFacts, orgFields]);


  // ── time, days, sources, show more ──────────────────────────────────────────────────────────────────────────────────
  const W = require("../ui/when.js"), NOW = new Date("2026-12-07T12:00:00Z");
  ok("when: a date only reads day month year", W.full("2025-11-27", NOW) === "27 Nov 2025");
  ok("when: a date and time reads with its UTC time", W.full("2025-11-27T14:45:19Z", NOW) === "27 Nov 2025, 14:45" && W.full("2025-11-27T23:30:00+02:00", NOW) === "27 Nov 2025, 21:30");
  ok("when: the current year is left out", W.full("2026-11-27T14:45:19Z", NOW) === "27 Nov, 14:45" && W.day("2026-11-27", NOW) === "27 Nov");
  ok("when: what is no date is not one", W.parse("27 Nov") === null && W.full("soon", NOW) === null);
  const TL = [{ who: "2026-11-27", text: "c", source: "team, chat" }, { who: "2026-11-25T06:33:27Z", text: "d" },
    { who: "2026-11-27T18:13:54Z", text: "a", source: "mail:0123456789abcdef; mail:fedcba9876543210 msg 00000000; calendar event 1abc (x@y.z)" },
    { who: "2026-11-27T16:24:00Z", text: "b", source: "Vexa transcript, call abc-defg (pasted; partial)" }];
  const tlPage = one("thread", { items: { read: "it", of: "/fields/t" }, by: "day" });
  ok("thread: by day passes the check", check(tlPage, CONTRACT).length === 0, check(tlPage, CONTRACT));
  const tlEl = (await draw(doc, tlPage, CONTRACT, recBrain({ name: "P", fields: { t: TL } }), KEY)).el;
  const heads = tlEl.all("shell-day-head");
  ok("thread by day: one heading per day, newest first", heads.length === 2 && heads[0].getAttribute("title") === "2026-11-27" && heads[1].getAttribute("title") === "2026-11-25");
  const days = tlEl.all("shell-day");
  ok("thread by day: a day's rows newest first, each with only its time", days[0].all("shell-text").map(function (t) { return t.textContent }).join("|") === "A|B|C"   // a dated note starts with its capital
     && days[0].all("shell-time").map(function (t) { return t.textContent }).join("|") === "18:13|16:24|");
  ok("thread by day: a time keeps its full value in its title", days[0].all("shell-time")[0].getAttribute("title") === "2026-11-27T18:13:54Z");
  const chipsA = days[0].all("li")[0].all("shell-chip");
  ok("sources: one chip per kind, counted", chipsA.map(function (c) { return c.textContent }).join("|") === "mail \u00d72|calendar");
  ok("sources: the full source is the chip's title, no id or address drawn", chipsA[0].getAttribute("title").indexOf("fedcba9876543210") > 0
     && !/012345|fedcba|@/.test(tlEl.all("shell-sources").map(function (x) { return x.textContent }).join(" ")));
  ok("sources: a ';' inside brackets stays in one source", days[0].all("li")[1].all("shell-chip").map(function (c) { return c.textContent }).join("|") === "vexa");
  const more = tlEl.all("shell-more")[0], text0 = days[0].all("shell-text")[0];
  ok("more: a button labelled from labels.js, hidden until the text overflows", more.tagName === "button" && more.textContent === LABELS.more && more.hidden === true);
  more.click();
  ok("more: a press opens the text in place", text0.className === "shell-text" && more.getAttribute("aria-expanded") === "true" && more.textContent === LABELS.less);
  more.click();
  ok("more: a second press clamps it again", text0.className === "shell-text shell-clamp" && more.textContent === LABELS.more);
  const kvTime = await draw(doc, one("kv", { rows: [{ label: "Next", value: { read: "it", of: "/fields/n" } }] }), CONTRACT, recBrain({ name: "P", fields: { n: "2025-12-15T15:00:00Z" } }), KEY);
  ok("when: a kv value that is a time reads the same way", kvTime.el.all("dd")[0].textContent === "15 Dec 2025, 15:00" && kvTime.el.all("dd")[0].getAttribute("title") === "2025-12-15T15:00:00Z");
  // kv as names: “Name — role (source)”, a line each; the name bold, the role after it, the source on hover, never inline
  { const dr = await draw(doc, one("kv", { rows: [{ label: "Leadership", value: { read: "it", of: "/fields/l" }, as: "names" }] }), CONTRACT,
      recBrain({ name: "Co", fields: { l: ["Dana Example — Head of Examples (press page, Nov 2026)", "Ana Example – CEO, co-founder", "Just a name", ""] } }), KEY);
    const e = dr.el, lines = e ? e.all("shell-kv-name-line") : [], names = e ? e.all("shell-kv-name") : [], roles = e ? e.all("shell-kv-role") : [];
    ok("kv names: a line each, the empty one left out", lines.length === 3, dr.refusals || lines.length);
    ok("kv names: the name bold, the role after it", names[0] && names[0].textContent === "Dana Example" && roles[0] && roles[0].textContent === " Head of Examples", [names[0] && names[0].textContent, roles[0] && roles[0].textContent]);
    ok("kv names: the source is on hover, never in the line", lines[0] && lines[0].getAttribute("title") === "press page, Nov 2026" && lines[0].textContent.indexOf("press page") < 0, lines[0] && lines[0].textContent);
    ok("kv names: an en dash splits too", names[1] && names[1].textContent === "Ana Example" && roles[1].textContent === " CEO, co-founder");
    ok("kv names: no dash, the line as it is", lines[2] && lines[2].textContent === "Just a name" && names.length === 3 && roles.length === 2);
  }


  // ── the frame's two areas, an empty kv, a ref's own line ─────────────────────────────────────────────────────────────
  const { railed } = require("../ui/compose.js");
  ok("rail: kv and refs, and a section holding only those, go in the rail", railed({ c: "kv" }) && railed({ c: "refs" })
     && railed({ c: "section", kids: [{ c: "refs" }, { c: "kv" }] }));
  ok("rail: a section holding a thread, or nothing, stays in main", !railed({ c: "section", kids: [{ c: "thread" }] })
     && !railed({ c: "section", kids: [{ c: "kv" }, { c: "thread" }] }) && !railed({ c: "section", kids: [] }));
  const placed = (await draw(doc, PAGE, CONTRACT, brainOf(record, [{ rules: [{ text: "a" }], done: [], words: [] }]), KEY)).el;
  const mainEl = placed.all("shell-main")[0], railEl = placed.all("shell-rail")[0];
  ok("rail: the Story page puts its kv in the rail and its threads in main, each keeping its order",
     railEl.childNodes.length === 1 && railEl.childNodes[0].className === "shell-kv shell-n0"
     && mainEl.childNodes.map(function (c) { return c.className }).join("|") === "shell-section shell-n1|shell-section shell-n2|shell-section shell-n3");
  // a dense kv in a quiet section, as a record page names it
  const DENSE = { v: "composition.v1", reads: { it: { call: "read", args: { key: { subject: true } } } }, page: { c: "section", p: { title: "About", quiet: "on", look: "plain" },
    kids: [{ c: "kv", p: { dense: "on", rows: [{ label: "Website", value: { read: "it", of: "/fields/website" } }, { label: "About", value: { read: "it", of: "/fields/about" } }] } }] } };
  const emptyKv = (await draw(doc, DENSE, CONTRACT, recBrain({ name: "Larkfield", fields: { website: " ", about: "" } }), KEY)).el;
  ok("kv: dense with every value missing draws nothing, so its quiet section isn't drawn", emptyKv.shown("dd").length === 0 && emptyKv.all("shell-kv-none").length === 0
     && emptyKv.all("shell-empty-quiet").length >= 1, [emptyKv.shown("dd").map(function (x) { return x.textContent }), emptyKv.all("shell-empty-quiet").length]);
  const noneKv = (await draw(doc, one("kv", { rows: [{ label: "Website", value: " " }, { label: "Country", value: "" }] }), CONTRACT, recBrain({ name: "N", fields: {} }), KEY)).el;
  ok("kv: not dense, every value missing collapses to one line, the labels then the mark", noneKv.all("shell-kv-none").length === 1 && noneKv.all("dd").length === 0
     && noneKv.all("shell-kv-none")[0].textContent === "Website, Country" + MISSING, noneKv.all("shell-kv-none").map(function (x) { return x.textContent }));
  const one2 = (await draw(doc, DENSE, CONTRACT, recBrain({ name: "Larkfield", fields: { website: "a.test", about: "" } }), KEY)).el;
  ok("kv: dense, one value there draws that row alone", one2.shown("dd").length === 1 && one2.shown("shell-kv-none").length === 0, one2.shown("dd").map(function (x) { return x.textContent }));
  const subbed = (await draw(doc, one("refs", { items: { read: "it", of: "/fields/p" } }), CONTRACT,
    recBrain({ name: "O", fields: { p: [{ key: "a", name: "Priya", sub: "CTO" }, { key: "b", name: "Leo", sub: " " }] } }), KEY)).el;
  ok("refs: a linked record's own line under its name, none when it has none", subbed.all("shell-ref-sub").map(function (x) { return x.textContent }).join("|") === "CTO");

  const COLS = [{ key: "name", label: "Name", as: "text" }, { key: "org", label: "Org", as: "ref" }, { key: "n", label: "People", as: "number" },
    { key: "state", label: "State", as: "chip" }, { key: "at", label: "Updated", as: "when" }];
  const tPage = one("table", { columns: COLS, rows: { read: "it", of: "/fields/xs" }, empty: "None" });
  const tRows = [{ key: "a", name: "Old", org: { key: "o1", name: "Larkfield" }, n: 3, state: "To do", at: "2026-11-01T10:00:00Z" },
    { key: "b", name: "New", n: 12, at: "2026-12-05T10:00:00Z" }, { key: "c", at: "2026-11-20T10:00:00Z", n: 0 }, { key: "d", name: "Undated", org: "Plain" }];
  const tbl = (await draw(doc, tPage, CONTRACT, recBrain({ name: "T", fields: { xs: tRows } }, { href: function (k) { return "?record=" + k } }), KEY)).el;
  const firstCol = function (e) { return e.all("shell-grid-ref").map(function (x) { return x.textContent }).join("|") };
  ok("table: sorted by its when column, newest first, undated last", firstCol(tbl) === "New|" + MISSING + "|Old|Undated");
  ok("table: the first column links to the row's record", tbl.all("shell-grid-ref")[0].childNodes[0].tagName === "a" && tbl.all("shell-grid-ref")[0].childNodes[0].attrs.href === "?record=b");
  const oldRow = tbl.all("tr")[3].childNodes;
  ok("table: a ref column links to the record the read named", oldRow[1].childNodes[0].tagName === "a" && oldRow[1].childNodes[0].attrs.href === "?record=o1" && oldRow[1].textContent === "Larkfield");
  ok("table: a ref with no key is plain text", tbl.all("tr")[4].childNodes[1].childNodes[0].tagName === "span" && tbl.all("tr")[4].childNodes[1].textContent === "Plain");
  ok("table: numbers right-aligned, zero is a value", oldRow[2].className === "shell-num" && oldRow[2].textContent === "3" && tbl.all("tr")[2].childNodes[2].textContent === "0");
  ok("table: a chip for a small enum, the dash when missing", oldRow[3].childNodes[0].className.indexOf("shell-chip") === 0 && tbl.all("tr")[1].childNodes[3].textContent === MISSING);
  ok("table: a when column reads as a date", oldRow[4].textContent !== "2026-11-01T10:00:00Z" && oldRow[4].textContent.indexOf("Nov") >= 0);
  ok("table: every cell carries its column's label for the phone card", oldRow[3].attrs["data-label"] === "State");
  ok("table: the sorted header shows the arrow from labels", tbl.all("shell-sort-arrow")[4].textContent === ARROWS.down && tbl.all("shell-sort-arrow")[0].textContent === "");
  tbl.all("shell-sort")[0].click();
  ok("table: a header click sorts by that column", firstCol(tbl) === "New|Old|Undated|" + MISSING && tbl.all("shell-sort-arrow")[0].textContent === ARROWS.up);
  tbl.all("shell-sort")[0].click();
  ok("table: a second click reverses it, missing still last", firstCol(tbl) === "Undated|Old|New|" + MISSING);
  tbl.all("shell-sort")[2].click();
  ok("table: numbers sort as numbers, largest first", firstCol(tbl) === "New|Old|" + MISSING + "|Undated");
  const noT = (await draw(doc, tPage, CONTRACT, recBrain({ name: "T", fields: { xs: [] } }), KEY)).el;
  ok("table: none shows the page's empty word", noT.all("shell-empty")[0].textContent === "None");
  // a frame's head: its alt when it has no title, its state, its meta in the page's words; a dense kv
  const fPage = { v: "composition.v1", reads: { it: { call: "read", args: { key: { subject: true } } } }, page: { c: "frame",
    p: { title: { read: "it", of: "/fields/title" }, alt: "abc-defg-hij", state: "active", meta: [{ value: "google_meet", field: "platform" }],
         words: [{ field: "platform", value: "google_meet", word: "Google Meet" }, { field: "status", value: "active", word: "Live", mark: "on" }] },   // its dot: the view's marks
    kids: [{ c: "kv", p: { dense: "on", rows: [{ label: "Code", value: "abc" }, { label: "Ended", value: { read: "it", of: "/fields/ended" } }] } }] } };
  const fr = (await draw(doc, fPage, CONTRACT, recBrain({ name: "F", fields: {} }), KEY)).el;
  ok("frame: no title reads its alt; the state is Live with its dot; meta in the page's words",
     fr.all("shell-title")[0].textContent === "abc-defg-hij" && fr.all("shell-state-on").length === 1 && fr.all("shell-head-meta")[0].textContent.indexOf("Google Meet") >= 0, fr.all("shell-head-meta")[0] && fr.all("shell-head-meta")[0].textContent);
  ok("kv: dense leaves out a row with no value", fr.all("dt").length === 1);
  // an Entry's view: the live rows apart and green above, then a search and a filter per column
  const VCOLS = [{ key: "title", label: "Title", as: "ref" }, { key: "status", label: "Status", as: "text" }, { key: "platform", label: "Platform", as: "text" }];
  const vRows = [{ key: "m1", title: "Live one", status: "active", platform: "Google Meet", shell_live: "on", shell_now: "on", shell_state: "Live", shell_sub: "abc · Google Meet", shell_since: "2026-12-09T10:00:00Z" },
    { key: "m2", title: "Standup", status: "Completed", platform: "Google Meet", shell_at: new Date().toISOString() },
    { key: "m3", title: "xyz-abcd-efg", status: "Failed", platform: "Zoom", shell_at: "2026-01-01T10:00:00Z" },
    { key: "m4", title: "Sync", status: "Completed", platform: "Zoom", shell_at: "2026-01-02T10:00:00Z" }];
  { const qt = (await draw(doc, one("table", { columns: VCOLS, rows: { read: "it", of: "/fields/xs" }, live: "on" }), CONTRACT,
      recBrain({ name: "V", fields: { xs: [{ key: "q1", title: "Lab", status: "No word since 27 Nov", platform: "Zoom", shell_quiet: "status" }] } }), KEY)).el;
    const qs = qt.all("shell-quiet");
    ok("view: a call gone quiet is a row, not a card, its state grey (view.live.within)", qt.all("shell-live-card").length === 0 && qs.length === 1 && qs[0].textContent === "No word since 27 Nov", qs.length) }
  for (const quiet of ["No word since 27 Nov", null]) {
    const fp = { title: "Lab call", state: "active" }; if (quiet) fp.quiet = quiet;
    const hp = (await draw(doc, { v: "composition.v1", reads: {}, page: { c: "frame", p: fp, kids: [{ c: "statebar", p: { state: "active", key: "live", connection: "vexa-meetings", stop: "bot.stop", start: "bot.start", since: new Date().toISOString() }, kids: [{ c: "state", p: { key: "live", one: "{t} elapsed", phase: "in" } }] }] } }, CONTRACT, recBrain({ name: "V" }), KEY)).el;
    const bars = hp.all("shell-callbar").filter(function (b) { return !b.hidden }), st = hp.all("shell-head-state");
    if (quiet) ok("a call's page gone quiet: no bar, no Live, its state grey with no dot", bars.length === 0 && st.length === 1 && /shell-quiet/.test(st[0].className)
                  && st[0].textContent === quiet && hp.all("shell-state-dot").length === 0, [bars.length, st.map(function (x) { return x.className + ":" + x.textContent })]);
    else ok("a call's page with recent word: its bar, as before", bars.length === 1 && hp.all("shell-quiet").length === 0, bars.length);
  }
  const vPage = one("table", { columns: VCOLS, rows: { read: "it", of: "/fields/xs" }, live: "on", filters: "status,platform", period: "on" });
  const vt = (await draw(doc, vPage, CONTRACT, recBrain({ name: "V", fields: { xs: vRows } }, { href: function (k) { return "?record=" + k } }), KEY)).el;
  const shown = function () { return vt.all("shell-grid-ref").map(function (x) { return x.all("shell-cell-ref")[0].textContent }).join("|") };
  ok("view: a live call is a card above the list, its state, its link, no dot, and stays through filters",
     vt.all("shell-live-card").length === 1 && vt.all("shell-live-card")[0].textContent.indexOf("Live one") >= 0 && vt.all("shell-dot-live").length === 0
     && vt.all("shell-live-open").length === 1 && shown() === "Standup|Sync|xyz-abcd-efg" && vt.all("shell-dot").length === 0, [shown(), vt.all("shell-dot").length]);
  const picks = vt.all("shell-filter-pick");
  ok("view: the time first, then each filter a pick, Any then its values", picks.length === 3 && picks[1].attrs["aria-label"] === "Status" && picks[2].attrs["aria-label"] === "Platform"
     && picks[0].attrs["aria-label"] === LABELS.any_time && picks[1].all("option")[0].textContent === LABELS.any + " status", picks.map(function (x) { return x.attrs["aria-label"] }));
  picks[1].value = "Failed"; picks[1].on.change();
  ok("view: a pick's value narrows the rows, the live card stays", shown() === "xyz-abcd-efg" && vt.all("shell-live-card").length === 1, shown());
  picks[1].value = ""; picks[1].on.change();
  const q = vt.all("shell-filter-q")[0].all("input")[0]; q.value = "SYN"; q.on.input();
  ok("view: the search narrows by any cell, case ignored", shown() === "Sync", shown());
  q.value = "nothing"; q.on.input();
  ok("view: the live card stays when nothing else matches", vt.all("shell-live-card").length === 1 && vt.all("shell-grid-none").length === 1);
  q.value = ""; q.on.input();
  picks[0].value = "today"; picks[0].on.change();
  ok("view: the time pick keeps today's rows", shown() === "Standup", shown());
  // a list grouped by when an answer is owed; due cells against the clock; money
  { const H0 = 3600e3, T = function (h) { return new Date(Date.now() + h * H0).toISOString() }, endOfDay = new Date(); endOfDay.setUTCHours(23, 59, 0, 0);
    const later0 = new Date(endOfDay.getTime() + 3 * 864e5).toISOString(), tom = new Date(endOfDay.getTime() + 864e5 - 60e3).toISOString();
    const today0 = Date.now() + 60e3 < endOfDay.getTime() ? new Date(Math.min(endOfDay.getTime() - 60e3, Date.now() + 30 * 60e3)).toISOString() : null;
    const sRows = [{ key: "w", title: "Question one", due: T(-30), worth: 1000, shell_group: "Waiting for them" },
      { key: "l2", title: "Question two", due: T(-1.2), worth: 2000 }, { key: "l1", title: "Question three", due: T(-2.5), worth: 12300 },
      { key: "t2", title: "Question four", due: tom, worth: 4000 }, { key: "x", title: "Question five", due: later0 }].concat(today0 ? [{ key: "t1", title: "Question six", due: today0, worth: 5000 }] : []);
    const st = (await draw(doc, one("table", { columns: [{ key: "title", label: "Question", as: "ref" }, { key: "worth", label: "Worth a month", as: "money" }, { key: "due", label: "Answer", as: "due" }], rows: sRows, group: "due" }),
                           CONTRACT, brainOf(record, null), KEY)).el;
    const sg = st.all("shell-grid-group").map(function (x) { return x.textContent }).join("|");
    ok("due: grouped Late, Today, Tomorrow, Later, then a row's own group", sg === [LABELS.late].concat(today0 ? [LABELS.today] : []).concat([LABELS.tomorrow, LABELS.later, "Waiting for them"]).join("|"), sg);
    const sr = st.all("shell-grid-ref").map(function (x) { return x.textContent }).join("|");
    ok("due: the latest first under Late, as they are owed", sr.indexOf("Question three|Question two") === 0, sr);
    const dues = st.all("shell-due").map(function (x) { return x.textContent });
    ok("due: past says how late, in plum; ahead says by when", dues[0] === "2 hours late" && dues[1] === "1 hour late" && st.all("shell-due-late").length === 3 && /^by \d\d:\d\d$/.test(dues[today0 ? 3 : 2]) && /^by \d+ \w+/.test(dues[today0 ? 4 : 3]), dues);
    const money = st.all("td").filter(function (x) { return x.getAttribute("data-as") === "money" }).map(function (x) { return x.textContent });
    ok("money: dollars with thousands; none is the missing mark", money.indexOf("$12,300") >= 0 && money.some(function (m) { return m === MISSING || m === "" }), money);
  }
  // a list's rows: a small line under the name, a toned value as a badge, Needs attention, groups by day
  const now0 = new Date(), ago = function (d) { return new Date(now0.getTime() - d * 864e5).toISOString() };
  const mRows = [{ key: "a", title: "Today call", status: "Completed", platform: "Zoom", shell_sub: "Zoom · a-b", shell_day: ago(0), shell_at: ago(0) },
    { key: "b", title: "Untitled call", status: "Failed", platform: "Google Meet", shell_sub: "Google Meet · c-d", shell_day: ago(1), shell_at: ago(1), shell_tone: "bad", shell_tone_on: "status" },
    { key: "c", title: "Old call", status: "Completed", platform: "Zoom", shell_day: "2020-08-10T10:00:00Z", shell_at: "2020-08-10T10:00:00Z" }];
  const mt = (await draw(doc, one("table", { columns: VCOLS, rows: { read: "it", of: "/fields/xs" }, filters: "platform", group: "on", attention: "on", sort: "-started_at" }),
                         CONTRACT, recBrain({ name: "M", fields: { xs: mRows } }), KEY)).el;
  const mg = mt.all("shell-grid-group").map(function (x) { return x.textContent }).join("|");
  ok("rows: grouped Today, Yesterday, then the month with its year", mg === LABELS.today + "|" + LABELS.yesterday + "|August 2020", mg);
  ok("rows: a row's small line under its name", mt.all("shell-cell-sub").map(function (x) { return x.textContent }).join("|") === "Zoom · a-b|Google Meet · c-d");
  ok("rows: a toned value is a badge", mt.all("shell-badge-bad").length === 1 && mt.all("shell-badge-bad")[0].textContent === "Failed");
  const at0 = mt.all("shell-filter-toggle")[0];
  ok("rows: Needs attention counts the toned rows", at0 && at0.textContent === LABELS.attention + " · 1", at0 && at0.textContent);
  at0.click();
  ok("rows: Needs attention keeps them alone", mt.all("shell-grid-ref").length === 1 && mt.all("shell-badge-bad").length === 1);
  // People: the page asks the connection per row, the same name once, three avatars and +N
  const pRows = [{ key: "p", title: "Sync", status: "Completed", shell_people_on: "vexa-meetings meeting.participants", shell_people_args: JSON.stringify({ platform: "zoom", native_meeting_id: "1" }) },
    { key: "q", title: "Empty", status: "Completed", shell_people_on: "vexa-meetings meeting.participants", shell_people_args: JSON.stringify({ platform: "zoom", native_meeting_id: "2" }) }];
  const pb = recBrain({ name: "P", fields: { xs: pRows } }), asked = [];
  const ask0 = pb.ask; pb.ask = function (what, a) { if (what !== "connection") return ask0.apply(pb, arguments); asked.push([what, a]); return Promise.resolve(a.args.native_meeting_id === "1"
    ? { participants: [{ name: "Ruth Ames", source: "invite" }, { name: "ruth ames", source: "speaker" }, { name: "Leo", source: "speaker" }, { name: "Tom W", source: "speaker" }, { name: "Priya", source: "speaker" }] }
    : { participants: [] }) };
  const pt = (await draw(doc, one("table", { columns: [{ key: "title", label: "Meeting", as: "ref" }, { key: "shell_people", label: "People", as: "people" }], rows: { read: "it", of: "/fields/xs" } }), CONTRACT, pb, KEY)).el;
  for (let i = 0; i < 5; i++) await new Promise(function (r) { setTimeout(r, 0) });
  const pc = pt.all("shell-people").sort(function (a, b) { return b.all("shell-av").length - a.all("shell-av").length });
  ok("people: one connection call per row, as the person, with the row's args", asked.length === 2 && asked[0][0] === "connection" && asked[0][1].connection === "vexa-meetings"
     && asked[0][1].call === "meeting.participants" && asked.map(function (x) { return x[1].args.native_meeting_id }).sort().join() === "1,2", JSON.stringify(asked));
  ok("people: the same name once, three avatars with initials, then +N, every name on hover",
     pc.length === 2 && pc[0].all("shell-av").map(function (x) { return x.textContent }).join("|") === "RA|L|TW|+1" && pc[0].attrs.title === "Ruth Ames, Leo, Tom W, Priya",
     pc[0] && pc[0].textContent + " / " + (pc[0] && pc[0].attrs.title));
  {
    const it = (await draw(doc, one("table", { columns: [{ key: "title", label: "Who", as: "ref" }], rows: [{ key: "w", title: "Tom (Example Ltd)", shell_av: "round" }, { key: "b", title: "“Leo” O'Brandt", shell_av: "round" }] }), CONTRACT, pb, KEY)).el;
    const ini = it.all("shell-cell-ref").map(function (a) { return a.textContent.replace(/Tom \(Example Ltd\)|“Leo” O'Brandt/, "") }).join("|");
    ok("initials skip a bracketed part and leading marks (“Tom (Example Ltd)” is T)", ini === "T|LO", ini);
    const PIC = "55555555-5555-4555-8555-555555555555";
    const pt2 = (await draw(doc, one("table", { columns: [{ key: "title", label: "Who", as: "ref" }], rows: [{ key: "x", title: "Larkfield", shell_av: "square", shell_img: PIC }, { key: "y", title: "Bad", shell_av: "square", shell_img: "javascript:alert(1)" }] }), CONTRACT, pb, KEY)).el;
    const srcs = pt2.all("img").map(function (i) { return i.src });
    ok("a bare Picture id draws the picture kept here (/v1/bytes/<id>); anything else not an https or kept address draws no picture", srcs.length === 1 && srcs[0] === "/v1/bytes/" + PIC, srcs);
  }
  // People kept across visits: the last names at once, the live ones over them when they differ
  { const kRows = [{ key: "k1", title: "Kept", status: "Completed", shell_people_on: "vexa-meetings meeting.participants", shell_people_args: JSON.stringify({ native_meeting_id: "70" }) },
      { key: "k2", title: "Down", status: "Completed", shell_people_on: "vexa-meetings meeting.participants", shell_people_args: JSON.stringify({ native_meeting_id: "71" }) }];
    const kb = recBrain({ name: "K", fields: { xs: kRows } }), store = {}, puts = [], live = {};
    Object.keys(kRows).forEach(function () {});
    kRows.forEach(function (r) { store["people vexa-meetings meeting.participants " + r.shell_people_args] = JSON.stringify(r.key === "k1" ? ["Ruth Ames", "Leo"] : ["Old Name"]) });
    kb.keptGet = function (k) { return Promise.resolve(store[k] || null) };
    kb.keptPut = function (k, t) { puts.push([k, t]) };
    const ka = kb.ask; kb.ask = function (what, a) { if (what !== "connection") return ka.apply(kb, arguments);
      return new Promise(function (ok, no) { live[a.args.native_meeting_id] = { ok: ok, no: no } }) };
    const kt = (await draw(doc, one("table", { columns: [{ key: "title", label: "Meeting", as: "ref" }, { key: "shell_people", label: "People", as: "people" }], rows: { read: "it", of: "/fields/xs" } }), CONTRACT, kb, KEY)).el;
    for (let i = 0; i < 5; i++) await new Promise(function (r) { setTimeout(r, 0) });
    const cellOf = function (title) { const tr = kt.all("tr").filter(function (x) { return x.textContent.indexOf(title) >= 0 })[0]; return tr && tr.all("shell-people")[0] };
    ok("people kept: the last names drawn while the live ask is still on its way", cellOf("Kept") && cellOf("Kept").attrs.title === "Ruth Ames, Leo", cellOf("Kept") && cellOf("Kept").attrs.title);
    live["70"].ok({ participants: [{ name: "Ruth Ames" }, { name: "Leo" }, { name: "Tom W" }] }); live["71"].no(new Error("502"));
    for (let i = 0; i < 5; i++) await new Promise(function (r) { setTimeout(r, 0) });
    ok("people kept: live names that differ are drawn over them, and kept", cellOf("Kept").attrs.title === "Ruth Ames, Leo, Tom W" && puts.some(function (p) { return p[1] === JSON.stringify(["Ruth Ames", "Leo", "Tom W"]) }), cellOf("Kept").attrs.title);
    ok("people kept: a failed ask leaves the kept names standing, and keeps nothing", cellOf("Down").attrs.title === "Old Name" && !puts.some(function (p) { return p[0].indexOf("71") >= 0 }), cellOf("Down").attrs.title);
    // refused (the person no longer sees that meeting): the kept names go, from the cell and the kept copies
    const drops = []; kb.keptDrop = function (k) { drops.push(k) };
    kRows.push({ key: "k3", title: "Gone", status: "Completed", shell_people_on: "vexa-meetings meeting.participants", shell_people_args: JSON.stringify({ native_meeting_id: "72" }) });
    store["people vexa-meetings meeting.participants " + JSON.stringify({ native_meeting_id: "72" })] = JSON.stringify(["Was Seen"]);
    const kt2 = (await draw(doc, one("table", { columns: [{ key: "title", label: "Meeting", as: "ref" }, { key: "shell_people", label: "People", as: "people" }], rows: kRows }), CONTRACT, kb, KEY)).el;
    for (let i = 0; i < 5; i++) await new Promise(function (r) { setTimeout(r, 0) });
    const gone = function () { const tr = kt2.all("tr").filter(function (x) { return x.textContent.indexOf("Gone") >= 0 })[0]; return tr && tr.all("shell-people")[0] };
    const shownBefore = gone() && gone().attrs.title;
    const ref = new Error("not_allowed"); ref.refused = true; live["72"].no(ref);
    for (let i = 0; i < 5; i++) await new Promise(function (r) { setTimeout(r, 0) });
    ok("people kept: a refusal clears the kept names, in the cell and in the kept copies", shownBefore === "Was Seen" && gone().textContent === MISSING && !gone().attrs.title && drops.some(function (k) { return k.indexOf("72") >= 0 }), [shownBefore, gone() && gone().textContent, drops]);
  }
  // People, a few at once: at most four calls out, the next one as an answer comes
  const qRows = [10, 11, 12, 13, 14, 15].map(function (n) { return { key: "q" + n, title: "M" + n, status: "Completed", shell_people_on: "vexa-meetings meeting.participants", shell_people_args: JSON.stringify({ native_meeting_id: String(n) }) } });
  const qb = recBrain({ name: "Q", fields: { xs: qRows } }), held = [];
  const qask = qb.ask; qb.ask = function (w, a) { if (w !== "connection") return qask.apply(qb, arguments); return new Promise(function (r) { held.push(r) }) };
  await draw(doc, one("table", { columns: [{ key: "title", label: "Meeting", as: "ref" }, { key: "shell_people", label: "People", as: "people" }], rows: { read: "it", of: "/fields/xs" } }), CONTRACT, qb, KEY);
  for (let i = 0; i < 5; i++) await new Promise(function (r) { setTimeout(r, 0) });
  const four = held.length;
  held[0]({ participants: [] });
  for (let i = 0; i < 5; i++) await new Promise(function (r) { setTimeout(r, 0) });
  ok("people: four calls at once, the fifth when one answers", four === 4 && held.length === 5, four + " then " + held.length);
  held.slice(1).forEach(function (r) { r({ participants: [] }) });
  for (let i = 0; i < 5; i++) await new Promise(function (r) { setTimeout(r, 0) });
  ok("people: every row asked in the end", held.length === 6, String(held.length));
  held.slice(5).forEach(function (r) { r({ participants: [] }) });
  // Send again: a red badge's press under it, the row's retry call through the connection door
  const rRows = [{ key: "r", title: "Untitled Meet call", status: "Bot wasn't admitted", shell_tone: "bad", shell_tone_on: "status", shell_retry: "Send again",
    shell_retry_on: "vexa-meetings bot.start", shell_retry_args: JSON.stringify({ platform: "google_meet", native_meeting_id: "a-b-c" }) }];
  const rb = recBrain({ name: "R", fields: { xs: rRows } }), sent = [], rask = rb.ask; rb.ask = function (w, a) { if (w !== "connection") return rask.apply(rb, arguments); sent.push(a); return Promise.resolve({}) };
  const rtab = (await draw(doc, one("table", { columns: [{ key: "title", label: "Meeting", as: "ref" }, { key: "status", label: "Result", as: "text" }], rows: { read: "it", of: "/fields/xs" } }), CONTRACT, rb, KEY)).el;
  const rbt = rtab.all("shell-retry")[0];
  ok("retry: a press under the red badge, its label the view's", rbt && rbt.textContent === "Send again" && rtab.all("shell-badge-bad").length === 1);
  rbt.click(); await new Promise(function (r) { setTimeout(r, 0) });
  ok("retry: a press sends the row's call once", sent.length === 1 && sent[0].call === "bot.start" && sent[0].args.native_meeting_id === "a-b-c" && rbt.disabled === true, JSON.stringify(sent));
  ok("people: no one known is the missing mark", pc[1] && pc[1].textContent === shell.MISSING, pc[1] && pc[1].textContent);
  // a list cell of linked records: the first two linked, the rest “and n more”; none: the column takes no width
  const asksPage = { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "W", solo: "on" }, kids: [{ c: "table", p: { columns: [{ key: "title", label: "Question", as: "text" }, { key: "asks", label: "Who asks", as: "text" }],
    rows: [{ key: "t1", title: "Question one", asks: [{ key: "c1", name: "Larkfield", kind: "Company" }, { key: "c2", name: "Hawthorn", kind: "Company" }, { key: "p1", name: "Ruth", kind: "Person" }, { key: "p2", name: "Leo", kind: "Person" }] },
           { key: "t2", title: "Question two", asks: [{ key: "c3", name: "Northgate Data", kind: "Company" }] }] } }] } };
  const wD = await draw(doc, asksPage, CONTRACT, recBrain({}), KEY); if (!wD.el) console.log("asks draw:", JSON.stringify(wD).slice(0, 400)); const wEl = wD.el, wc0 = wEl.all("shell-cell-names"), wc = [wc0.filter(function (x) { return x.textContent.indexOf("Larkfield") === 0 })[0], wc0.filter(function (x) { return x.textContent === "Northgate Data" })[0]];
  ok("who asks: two linked names, then and 2 more", wc[0] && wc[0].all("shell-cell-link").map(function (x) { return x.textContent }).join("|") === "Larkfield|Hawthorn"
     && wc[0].all("shell-cell-more")[0].textContent === " and 2 more", wc[0] && wc[0].textContent);
  ok("who asks: one name alone, no more", wc[1] && wc[1].textContent === "Northgate Data" && wc[1].all("shell-cell-more").length === 0, wc[1] && wc[1].textContent);
  // the meeting page: its name when it has none, one line (when, how long, where · code, who), the transcript's opener in the head
  const dPage = { v: "composition.v1", reads: { it: { call: "read", args: { key: { subject: true } } } }, page: { c: "frame", p: { title: { read: "it", of: "/fields/title" }, alt: "Untitled Meet call",
    state: "completed", people: "vexa-meetings meeting.participants", people_args: JSON.stringify({ native_meeting_id: "k-1" }), words: [{ field: "platform", value: "google_meet", word: "Google Meet" }],
    meta: [{ value: 816, as: "clock" }, { value: "google_meet", field: "platform" }, { value: "k-1", as: "joined" }] }, kids: [
    { c: "table", p: { columns: [{ key: "platform", label: "Platform" }], rows: [{ key: "t1", title: "", status: "completed" }], opens: "w", press: "Transcript" } },
    { c: "drawer", p: { id: "w", title: { row: "/title" } }, kids: [] },
    { c: "section", p: { title: "Notes", quiet: "on" }, kids: [{ c: "thread", p: { items: [], empty: "No notes yet" } }] }] } };
  const db = recBrain({ name: "D", fields: { title: "" } }), dask = db.ask; db.ask = function (w, a) { if (w !== "connection") return dask.apply(db, arguments); return Promise.resolve({ participants: [{ name: "Ruth Ames" }, { name: "Leo" }] }) };
  const dEl = (await draw(doc, dPage, CONTRACT, db, KEY)).el;
  for (let i = 0; i < 5; i++) await new Promise(function (r) { setTimeout(r, 0) });
  const dMeta = dEl.all("shell-head-meta")[0];
  ok("meeting page: no title reads its untitled word", dEl.all("shell-title")[0].textContent === "Untitled Meet call", dEl.all("shell-title")[0].textContent);
  ok("meeting page: seconds as a clock, the code after its platform, the ordinary end left out", dMeta && dMeta.textContent.indexOf("13:36") === 0 && dMeta.textContent.indexOf("Google Meet \u00b7 k-1") > 0 && dMeta.textContent.indexOf("ompleted") < 0, dMeta && dMeta.textContent);
  ok("meeting page: who was in it, a chip each", dEl.all("shell-person").map(function (x) { return x.textContent }).join("|") === "RARuth Ames|LLeo", dEl.all("shell-person").map(function (x) { return x.textContent }).join("|"));
  const op = dEl.all("shell-opener")[0];
  ok("meeting page: the opener is a button in the head, no table drawn", op && op.textContent === "Transcript" && /shell-head-act/.test(op.className) && dEl.all("shell-grid").length === 0);
  // the recap: the summary as prose (the newest), a card a turn (who, act, the second as a clock), action points as cards
  const rPage = { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "R", solo: "on" }, kids: [
    { c: "section", p: { title: "Summary", look: "bare" }, kids: [{ c: "thread", p: { look: "prose", items: [{ text: "new" }, { text: "old" }] } }] },
    { c: "section", p: { title: "Told", look: "plain" }, kids: [{ c: "thread", p: { look: "cards", items: [{ who: "Leo", act: "answered", text: "Yes.", at: "700" }, { who: "Ruth Ames", act: "asked", text: "Can it?", at: "662" }] } }] },
    { c: "section", p: { title: "Actions", look: "plain" }, kids: [{ c: "refs", p: { look: "cards", items: [{ key: "a1", name: "Send docs", sub: "Leo" }] } }] }] } };
  const rEl = (await draw(doc, rPage, CONTRACT, recBrain({}), KEY)).el;
  ok("recap: the summary is the newest row's text alone, with no title", rEl.all("shell-prose")[0].textContent === "new" && rEl.all("shell-section-bare")[0].all("shell-title").length === 0);
  ok("recap: a turn's card says who, what they did and when", rEl.all("shell-xturn-act")[0].textContent === "asked" && rEl.all("shell-xturn-at")[0].textContent === "11:02" && rEl.all("shell-xturn-text")[0].textContent === "Can it?");
  ok("recap: an action point is a card with its owner", rEl.all("shell-ref-card")[0].all("shell-ref-name")[0].textContent === "Send docs" && rEl.all("shell-ref-card")[0].all("shell-person").length === 1);
  // action cards with Flow moves: a proposed one's moves as buttons, a taken one's press (never a checkbox), a final one muted
  const FLOW = { field: "stage", stages: { suggested: { kind: "active", start: true }, todo: { kind: "active" }, done: { kind: "final" }, dismissed: { kind: "final" } },
    moves: { accept: { from: ["suggested"], to: "todo" }, dismiss: { from: ["suggested"], to: "dismissed" }, finish: { from: ["todo"], to: "done" } } };
  const mb = recBrain({}), moved = []; mb.flow = function () { return Promise.resolve(FLOW) }; mb.move = function (id, m) { moved.push(id + ":" + m); return Promise.resolve({}) };
  const mPage = { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "M", solo: "on" }, kids: [{ c: "refs", p: { look: "cards", moves: "on", items: [
    { key: "a1", name: "Send docs", kind: "ActionPoint", stage: "suggested" }, { key: "a2", name: "Book room", kind: "ActionPoint", stage: "todo" },
    { key: "a3", name: "Old", kind: "ActionPoint", stage: "done" }] } }] } };
  const mEl = (await draw(doc, mPage, CONTRACT, mb, KEY)).el;
  for (let i = 0; i < 5; i++) await new Promise(function (r) { setTimeout(r, 0) });
  const mc = mEl.all("shell-ref-card");
  ok("moves: a proposed card shows Accept then Dismiss", mc[0].all("shell-ref-move").map(function (b) { return b.textContent }).join("|") === "Accept|Dismiss", mc[0].all("shell-ref-move").map(function (b) { return b.textContent }));
  ok("moves: a taken card has its press and no checkbox", mc[1].all("shell-ref-move").map(function (b) { return b.textContent }).join("|") === "Finish" && mc[1].all("input").length === 0);
  ok("moves: a done card is muted and struck, no checkbox", /shell-ref-final/.test(mc[2].className) && /shell-ref-struck/.test(mc[2].className) && mc[2].all("input").length === 0);
  mc[0].all("shell-ref-move")[0].click(); mc[1].all("shell-ref-move")[0].click();
  ok("moves: a press makes that move on that card", moved.join(",") === "a1:accept,a2:finish", moved);
  for (let i = 0; i < 5; i++) await new Promise(function (r) { setTimeout(r, 0) });
  ok("moves: an accepted card shows its next press, a finished one is muted", mc[0].all("shell-ref-move").map(function (b) { return b.textContent }).join("|") === "Finish" && /shell-ref-final/.test(mc[1].className));
  const toldPage = { v: "composition.v1", reads: { it: { call: "read", args: { key: { subject: true } } } }, page: { c: "frame", p: { title: "P" }, kids: [
    { c: "thread", p: { items: { read: "it", of: "/fields/told" }, look: "cards" } }] } };
  const toldEl = (await draw(doc, toldPage, CONTRACT, recBrain({ name: "P", fields: { told: [{ who: "Priya", act: "asked", text: "price?", source: "First call" }, { who: "Priya", act: "wants", text: "SSO", source: "Demo" }] } }), KEY)).el;
  ok("cards: a card from many calls says its call under the text, in the facts' order", toldEl.all("shell-xturn-src").map(function (x) { return x.textContent }).join(",") === "Demo,First call", toldEl.all("shell-xturn-src").map(function (x) { return x.textContent }));
  // a call's states: listening while live, finishing up after it ended, each part ticked
  const ended = new Date(Date.now() - 600e3).toISOString(), oldEnd = new Date(Date.now() - 86400e3).toISOString();
  const F = function (f) { return { read: "it", of: "/fields/" + f } };
  const lPage = { v: "composition.v1", reads: { it: { call: "read", args: { key: { subject: true } } } }, page: { c: "frame", p: { title: "L", solo: "on" }, kids: [
    { c: "section", p: { title: "So far", when: F("status"), among: "stopping|completed", unless: F("summary"), recent: F("ended") }, kids: [{ c: "steps", p: { items: [
      { label: "Transcript", value: F("segments") }, { label: "Exchange", value: F("turns") }, { label: "People", value: F("people") }] } }] },
    { c: "section", p: { title: "Told", when: F("status"), among: "active", unless: F("turns") }, kids: [{ c: "thread", p: { items: F("turns"), empty: "Listening", look: "cards", ghost: "on" } }] }] } };
  const st = async function (f) { return (await draw(doc, lPage, CONTRACT, recBrain({ name: "L", fields: Object.assign({ summary: [], turns: [], people: [] }, f) }), KEY)).el };
  const T1 = [{ who: "A", act: "asked", text: "x", at: "3" }];
  const liveS = (await st({ status: "active" })).all("shell-section");
  ok("states: live, the turns' place listens with ghost cards; nothing is finishing", liveS[0].hidden === true && liveS[1].hidden !== true && liveS[1].all("shell-ghost").length === 2);
  const fin = await st({ status: "completed", ended: ended, segments: 28, turns: T1 }), fs = fin.all("shell-section");
  ok("states: just ended, finishing up shows; the listening place is gone", fs[0].hidden !== true && fs[1].hidden === true);
  ok("states: a part with something is ticked with its count, an empty one is not", fin.all("shell-step-done").length === 2 && fin.all("shell-step-count").map(function (x) { return x.textContent }).join(",") === "28,1", fin.all("shell-step-count").map(function (x) { return x.textContent }));
  ok("states: once the recap is written, the after-call steps are gone", (await st({ status: "completed", ended: ended, summary: [{ text: "r" }] })).all("shell-section")[0].hidden === true);
  ok("states: a call that ended long ago shows no finishing up", (await st({ status: "completed", ended: oldEnd })).all("shell-section")[0].hidden === true);
  ok("recap: solo puts nothing in the rail", rEl.all("shell-rail")[0].childNodes.length === 0);
  ok("meeting page: a quiet empty section is not drawn", dEl.all("shell-section").every(function (x) { return x.hidden === true }));
  // planned rows still ahead: Upcoming, soonest first, each with its bot switch; then Past
  const soon = new Date(Date.now() + 3600e3).toISOString(), later = new Date(Date.now() + 7200e3).toISOString();
  const uRows = [{ key: "p2", title: "Later call", status: "Scheduled", shell_next: "on", shell_from: later, shell_rev: 3, shell_switch: "bots_join", shell_on: "off" },
    { key: "p1", title: "Soon call", status: "Scheduled", shell_next: "on", shell_from: soon, shell_rev: 1, shell_switch: "bots_join", shell_on: "on" },
    { key: "p9", title: "Next year", status: "Scheduled", shell_later: "on" },
    { key: "d1", title: "Done call", status: "Completed" }];
  const ub = recBrain({ name: "U", fields: { xs: uRows } }), wrote = []; ub.write = function (ops) { wrote.push(ops); return Promise.resolve({ results: [{ rev: 2 }] }) };
  const ut = (await draw(doc, one("table", { columns: VCOLS, rows: { read: "it", of: "/fields/xs" }, live: "on", next: "on" }), CONTRACT, ub, KEY)).el;
  const ushown = ut.all("shell-grid-ref").map(function (x) { return x.textContent }).join("|"), groups = ut.all("shell-grid-group").map(function (x) { return x.textContent }).join("|");
  ok("upcoming: under their day, soonest first, then Past; further ones left out", ushown === "Soon call|Later call|Done call" && /\|/.test(groups) && groups.split("|").pop() === LABELS.past && groups.split("|").length >= 2, ushown + " / " + groups);
  { // under its own day's heading a planned row says its time alone; a row without a day keeps the date
    const wr = uRows.map(function (r) { return Object.assign({}, r, { at: r.shell_from || "2026-11-27T10:00:00Z" }) });
    const wt = (await draw(doc, one("table", { columns: VCOLS.concat([{ key: "at", label: "When", as: "when" }]), rows: { read: "it", of: "/fields/xs" }, live: "on", next: "on" }), CONTRACT, recBrain({ name: "U", fields: { xs: wr } }), KEY)).el;
    const whens = wt.all("td").filter(function (t) { return t.attrs && t.attrs["data-key"] === "at" }).map(function (t) { return t.textContent });
    ok("upcoming: under its day's heading, the time alone; the past row keeps its date", /^\d\d:\d\d$/.test(whens[0]) && /^\d\d:\d\d$/.test(whens[1]) && !/^\d\d:\d\d$/.test(whens[2]), whens);
  }
  const sws = ut.all("shell-switch");
  ok("upcoming: each planned row's status is its switch, on unless switched off", sws.length === 2 && sws[0].attrs["aria-checked"] === "true" && sws[1].attrs["aria-checked"] === "false");
  sws[1].click(); await new Promise(function (r) { setTimeout(r, 0) });
  ok("upcoming: a press writes the switch field at the row's revision", wrote.length === 1 && JSON.stringify(wrote[0]) === JSON.stringify([{ op: "edit", id: "p2", rev: 3, set: { bots_join: "on" } }]) && sws[1].attrs["aria-checked"] === "true", JSON.stringify(wrote));

  const md = shell.mdBlocks("# T\n\npara `c` [x](https://a.b) [y](javascript:alert(1))\n\n- a\n- b\n\n| h | i |\n|---|---|\n| 1 | 2 |\n\n```\n<b>x</b>\n```");
  const bi = shell.mdInline("a **Doc** and *it* x * y 2*3*4 **<b>x</b>**");
  ok("text: bold and italic read as runs, a lone or spaced star stays text", bi.map(function (r) { return r.t + ":" + r.v }).join("|") === "s:a |b:Doc|s: and |i:it|s: x * y 2|i:3|s:4 |b:<b>x</b>", bi);
  const inl = (await draw(doc, one("text", { value: "## A **h** *i*\n\n- **li** `c` [l](https://a.test)\n\n| **th** | *x* |\n|---|---|\n| **td** | [l](https://b.test) |" }), CONTRACT, recBrain({ name: "I" }), KEY)).el;
  const inside = function (tag, inner) { return inl.all(tag).some(function (n) { return n.all(inner).length > 0 }) };
  ok("text: bold, italic, code and links work inside headings, list items, table heads and cells",
     inside("h3", "strong") && inside("h3", "em") && inside("li", "strong") && inside("li", "code") && inside("li", "a") && inside("th", "strong") && inside("th", "em") && inside("td", "strong") && inside("td", "a")
     && !/\*\*/.test(inl.textContent));
  const emptyPage = function (empty) { var q = one("table", { columns: [{ key: "name", label: "Name", as: "text" }], rows: { read: "it", of: "/fields/xs" } }); if (empty) q.page.kids[0].p.empty = empty; return q };
  const e1 = (await draw(doc, emptyPage("No tasks"), CONTRACT, recBrain({ name: "E", fields: { xs: [] } }), KEY)).el;
  const e2 = (await draw(doc, emptyPage(null), CONTRACT, recBrain({ name: "E", fields: { xs: [] } }), KEY)).el;
  const e3 = (await draw(doc, emptyPage(null), CONTRACT, recBrain({ name: "E", fields: {} }), KEY)).el;
  const e4 = (await draw(doc, one("thread", { items: { read: "it", of: "/fields/xs" } }), CONTRACT, recBrain({ name: "E", fields: {} }), KEY)).el;
  ok("empty: a table with no rows shows the page's empty word", e1.all("shell-empty")[0].textContent === "No tasks");
  ok("empty: a present list with no rows and no word from the page shows the compiled none word",
     e2.all("shell-empty")[0].textContent === LABELS.none && e2.all("shell-missing").length === 0, e2.all("shell-empty").map(function (x) { return x.textContent }));
  ok("empty: an absent list shows the missing mark, never the none word",
     [e3, e4].every(function (x) { return x.all("shell-missing").length === 1 && x.all("shell-empty").length === 0 }), [e3, e4].map(function (x) { return x.textContent }));
  const biEl = (await draw(doc, one("text", { value: "- **Doc**: *a* name" }), CONTRACT, recBrain({ name: "B" }), KEY)).el;
  ok("text: bold and italic draw as strong and em nodes, their text as text", biEl.all("strong")[0].textContent === "Doc" && biEl.all("em")[0].textContent === "a");
  ok("text: blocks read as heading, paragraph, list, table, code", md.map(function (b) { return b.t }).join(",") === "h,p,ul,table,code");
  const txt = (await draw(doc, one("text", { value: "# Head\n\n<img src=x onerror=alert(1)> and [ok](https://a.test) [bad](javascript:alert(1))\n\n| a | b |\n|---|---|\n| <script>x</script> | 2 |" }), CONTRACT, recBrain({ name: "D", fields: {} }), KEY)).el;
  const anchors = txt.all("a").filter(function (a) { return a.tagName === "a" });
  ok("text: markup in the text stays text", txt.textContent.indexOf("<img src=x onerror=alert(1)>") >= 0 && txt.textContent.indexOf("<script>x</script>") >= 0 && !txt.all("img").length && !txt.all("script").length);
  ok("text: only http(s) links become links", anchors.length === 1 && anchors[0].attrs.href === "https://a.test");
  ok("text: a table sits in its own scrolling box", txt.all("shell-table").length === 1);
  const solo = (await draw(doc, one("kv", { rows: [{ label: "A", value: "x" }] }), CONTRACT, recBrain({ name: "S", fields: {} }), KEY)).el;
  ok("rail: a page of fields alone stays in main, one column", solo.all("shell-main")[0].childNodes.length === 1 && solo.all("shell-rail")[0].childNodes.length === 0);

  // a package never supplies a graph of its own
  ok("check: an inline graph is refused",
     refused(function (p) { p.page.kids[0].c = "graph" }, 'unknown component "graph"') === true);
  const csrc = require("fs").readFileSync(require("path").join(__dirname, "../ui/compose.js"), "utf8");
  ok("compose: builds nodes only, never innerHTML or outerHTML", !/innerHTML|outerHTML|insertAdjacentHTML|document\.write/.test(csrc));
  const css = require("fs").readFileSync(require("path").join(__dirname, "../ui/shell.css"), "utf8");
  const lum = function (h) { return [1, 3, 5].map(function (i) { var x = parseInt(h.substr(i, 2), 16) / 255; return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4) })
    .reduce(function (s, x, i) { return s + x * [0.2126, 0.7152, 0.0722][i] }, 0) };
  const ratio = function (a, b) { var x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05) };
  // the colours as compiled from the Shell's Colors (contracts/colors.json); shell.css maps each Type to one token
  const TOK = require("./compiled.js").COLORS.tokens, TH = function (th) { var o = {}; Object.keys(TOK).forEach(function (k) { o[k] = TOK[k][th] }); return o };
  const lightT = TH("light"), darkT = TH("dark");
  const gmap = {}; css.replace(/--shell-g-(\w+): var\(--([\w-]+)\)/g, function (_, k, v) { gmap[k] = v });
  ok("graph: every Type colour and the edges are a token, and stand 3:1 against the page, the sidebar and a card, light and dark",
     Object.keys(gmap).length >= 8 && Object.keys(gmap).every(function (k) { return TOK[gmap[k]] && [lightT, darkT].every(function (t) {
       return [t.bg, t.card, t.sidebar].every(function (b) { return ratio(t[gmap[k]], b) >= 3 }) }) }),
     Object.keys(gmap).filter(function (k) { return !TOK[gmap[k]] || ![lightT, darkT].every(function (t) { return [t.bg, t.card, t.sidebar].every(function (b) { return ratio(t[gmap[k]], b) >= 3 }) }) }));

  const sparse = (await draw(doc, one("table", { columns: [{ key: "name", label: "Name", as: "text" }, { key: "email", label: "Email", as: "text" }, { key: "title", label: "Title", as: "text" }],
    rows: { read: "it", of: "/fields/xs" } }), CONTRACT, recBrain({ name: "T", fields: { xs: [{ key: "a", name: "A", title: "CTO" }, { key: "b", name: "B", email: " " }] } }), KEY)).el;
  ok("table: a column no row has a value for is not drawn; a partly empty one keeps its dashes",
     sparse.all("th").map(function (t) { return t.textContent }).join("|") === "Name" + ARROWS.up + "|Title" && sparse.all("tr")[2].childNodes[1].textContent === MISSING);
  const dotted = (await draw(doc, one("refs", { items: { read: "it", of: "/fields/p" } }), CONTRACT, recBrain({ name: "O", fields: { p: [{ key: "a", name: "ann", kind: "Person" }] } }), KEY)).el;
  ok("refs: an initial in the linked Type's colour, the name still the link's whole text", dotted.all("shell-ref-mark")[0].attrs["data-initial"] === "A"
     && dotted.all("shell-ref-mark")[0].className.indexOf("shell-t-Person") >= 0 && dotted.all("shell-ref")[0].textContent === "ann");

  ok("focus: no ring anywhere", !/outline: 2px solid/.test(css) && /outline: none !important/.test(css));
  ok("dark: the page, sidebar and cards have their own surfaces", darkT.bg === "#141414" && darkT.sidebar === "#181818" && darkT.card === "#1b1b1b" && darkT["sidebar-selected"] === "#262626", darkT);
  ok("text: body, secondary and muted 4.5:1 on page and card, links too, sidebar text on its rows, light and dark",
     [lightT, darkT].every(function (t) { return [t.bg, t.card].every(function (b) { return ["text-1", "text-2", "text-3", "info-text"].every(function (f) { return ratio(t[f], b) >= 4.5 }) })
       && ["sidebar", "sidebar-selected", "sidebar-hover"].every(function (b) { return ratio(t["sidebar-text"], t[b]) >= 4.5 }) && ratio(t["text-3"], t.sidebar) >= 4.5 }),
     [lightT, darkT].map(function (t) { return [ratio(t["text-3"], t.card).toFixed(2), ratio(t["text-3"], t.sidebar).toFixed(2), ratio(t["info-text"], t.card).toFixed(2)] }));
  // a list page as host.js builds it: a list reads as "a, b", the tab shown is marked "on"
  const LIST = { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "Issues" }, kids: [{ c: "table", p: {
    columns: [{ key: "title", label: "Title", as: "ref", href: "?t=Issue&s=title" }, { key: "labels", label: "Labels", as: "chip", href: "?t=Issue&s=-labels" },
              { key: "at", label: "Updated", as: "when", href: "?t=Issue&s=-at" }],
    rows: [{ key: "a", title: "x", labels: "agents, data", at: "2026-12-08T09:54:05.661340+00:00" }], sort: "priority",
    tabs: [{ label: "Open", href: "?t=Issue&st=open", on: "on" }, { label: "All", href: "?t=Issue&st=all" }] } }] } };
  ok("list: a host.js list page with tabs, a list cell and a time passes the check", check(LIST, CONTRACT).length === 0, check(LIST, CONTRACT));
  // a tree: the root (no parent, pages under it) is the tree's top, never under “No parent”; only a page with no parent and none
  // under it is listed apart
  if (!Object.getOwnPropertyDescriptor(Node.prototype, "style")) Object.defineProperty(Node.prototype, "style", { get: function () {
    return this._st || (this._st = { setProperty: function (k, v) { this[k] = v } }) } });
  const TREE = { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "Agents" }, kids: [{ c: "tree", p: { orphans: "No parent", order: "root|goal|area", nodes: [
    { key: "root", name: "Root", parent: "", role: "root" }, { key: "goal", name: "Goal", parent: "root", role: "goal" },
    { key: "spd", name: "Speed", parent: "goal", role: "area" }, { key: "lone", name: "Lone", parent: "" }, { key: "far", name: "Far", parent: "gone" }] } }] } };
  ok("tree: a host.js tree page passes the check", check(TREE, CONTRACT).length === 0, check(TREE, CONTRACT));
  const tr = (await draw(doc, TREE, CONTRACT, brainOf(null, null), null)).el;
  const tops = tr.all("ul").filter(function (u) { return u.className === "shell-tree-top" });
  const namesIn = function (u) { return u ? u.all("shell-tree-name").map(function (x) { return x.textContent + "@" + x.parentNode.parentNode.style["--depth"] }) : [] };
  const head = tr.all("shell-tree-orphans")[0];
  ok("tree: the root and its pages nest at the top, depth by depth; a parent not in the list is a root too",
     namesIn(tops[0]).join() === "Root@0,Goal@1,Speed@2,Far@0", namesIn(tops[0]));
  ok("tree: only a page with no parent and none under it is under “No parent”", head && head.textContent === "No parent" && namesIn(tops[1]).join() === "Lone@0", namesIn(tops[1]));
  // an encyclopedia page's parts: links by name in a text, Contents, Infobox, Citations, Categories, the article look
  { const ID1 = "0b6f4c1e-2a3d-4e5f-8a9b-0c1d2e3f4a5b", ID2 = "1c7a5d2f-3b4e-4f60-9b0c-1d2e3f4a5b6c", CALL = "2d8b6e30-4c5f-4071-8c1d-2e3f4a5b6c7d";
    if (!doc.createDocumentFragment) doc.createDocumentFragment = function () { return new Node("#frag") };
    if (!Node.prototype.replaceChild) Node.prototype.replaceChild = function (n, old) { var i = this.childNodes.indexOf(old), kids = n.tagName === "#frag" ? n.childNodes.slice() : [n];
      kids.forEach(function (k) { k.parentNode = this }, this); this.childNodes.splice.apply(this.childNodes, [i, 1].concat(kids)); old.parentNode = null; return old };
    // the [n] walk asks for "p, li": tags only, here
    const hadQSA = Node.prototype.querySelectorAll;
    if (!hadQSA) Node.prototype.querySelectorAll = function (sel) { var self = this; return sel.split(",").map(function (t) { return t.trim() }).reduce(function (a, t) { return a.concat(self.all(t)) }, []) };
    const wrote = [];
    const wb = function (canWrite) { const b = brainOf(record, null); b.href = function (k) { return "/?o=" + k };
      if (canWrite) b.write = async function (ops) { wrote.push(ops); return { results: [{ id: ID2 }] } }; return b };
    const wpage = function (kids, look) { return { v: "composition.v1", reads: {}, page: { c: "frame", p: Object.assign({ title: "Larkfield" }, look ? { look: look } : {}), kids: kids } } };
    const TXT = "Larkfield makes [[Widgets|" + ID1 + "]] and [[" + ID1.toUpperCase() + "|Gadgets]] for [[Hazel Base]], **bold** [x](https://e.example) [[A|B]] <b>.";
    const T1 = wpage([{ c: "text", p: { value: TXT } }]), T2 = wpage([{ c: "text", p: { value: TXT, create: "Article", create_link: "103" } }]);
    ok("wiki: a text with create passes the check", check(T2, CONTRACT).length === 0, check(T2, CONTRACT));
    ok("wiki: create_link and create are Text's props, nothing else new", check(wpage([{ c: "text", p: { value: "x", made: "y" } }]), CONTRACT).some(function (m) { return /text has no prop made/.test(m) }));
    const e1 = (await draw(doc, T1, CONTRACT, wb(true), KEY)).el, wl = e1.all("shell-wl");
    ok("wiki: [[Title|id]] is an ordinary link to the record's page", wl[0] && wl[0].tagName === "a" && wl[0].textContent === "Widgets" && wl[0].getAttribute("href") === "/?o=" + ID1, wl.map(function (x) { return [x.textContent, x.getAttribute("href")] }));
    ok("wiki: [[id|Title]], id first, links the same way", wl[1] && wl[1].textContent === "Gadgets" && wl[1].getAttribute("href") === "/?o=" + ID1 && wl.length === 2);
    const r1 = e1.all("shell-wl-red");
    ok("wiki: [[Title]] with no create is plain red text", r1.length === 1 && r1[0].tagName === "span" && r1[0].textContent === "Hazel Base" && r1[0].getAttribute("title") === WORDS.sentences.link_unwritten, r1.map(function (x) { return x.tagName }));
    const ptext = e1.all("p")[0].textContent;
    ok("wiki: the rest of the text reads as before, [[A|B]] with no id its words B, never its brackets, and markup kept as text",
       ptext === "Larkfield makes Widgets and Gadgets for Hazel Base, bold x B <b>." && e1.all("strong").length === 1 && e1.all("a").some(function (a) { return a.getAttribute("href") === "https://e.example" }), ptext);
    ok("wiki: mdInline gives a wl run for each", JSON.stringify(shell.mdInline("[[T]] [[T|" + ID1 + "]]")) === JSON.stringify([{ t: "wl", v: "T", id: null }, { t: "s", v: " " }, { t: "wl", v: "T", id: ID1 }]), shell.mdInline("[[T]] [[T|" + ID1 + "]]"));
    const e2 = (await draw(doc, T2, CONTRACT, wb(true), KEY)).el, r2 = e2.all("shell-wl-red");
    ok("wiki: [[Title]] with create is a press", r2.length === 1 && r2[0].tagName === "button" && r2[0].textContent === "Hazel Base");
    r2[0].click(); await new Promise(function (res) { setTimeout(res, 5) });
    ok("wiki: the press makes a record of that Type named the title, linked to the page by create_link", wrote.length === 1 && JSON.stringify(wrote[0]) === JSON.stringify([{ op: "node", as: "w", body: { kind: "Article", name: "Hazel Base" } }, { op: "link", src: "w", dst: KEY, kind: 103 }]), wrote);
    const e3 = (await draw(doc, T2, CONTRACT, wb(false), KEY)).el;
    ok("wiki: with create but nothing to write with, red text only", e3.all("shell-wl-red").map(function (x) { return x.tagName }).join() === "span");
    // [n]: a source with a page of its own links there, else it jumps to its line in Citations
    const TC = wpage([{ c: "text", p: { value: "Founded in 2001 by three engineers in a garage, it grew quickly [1] and then [2] again.", cite: "on", cites: [{ n: "1", title: "Site", url: "https://larkfield.example" }, { n: "2", title: "A call", src: CALL, at: "75" }] } },
                      { c: "text", p: { value: "Another claim that is long enough to be marked without a source here [3].", cite: "on", cites: [{ n: "3", title: "A fact" }] } }]);
    // the [n] walk reads text nodes as a browser has them: an element's text is a #text child (nodeType 3, nodeValue), on a doc of its own here
    const TCD = Object.getOwnPropertyDescriptor(Node.prototype, "textContent");
    const doc3 = Object.assign({}, doc, { createElement: function (t) { const n = new Node(t); n.nodeType = 1;
      Object.defineProperty(n, "textContent", { get: TCD.get, set: function (v) { this.childNodes = []; this._text = ""; this.appendChild(doc3.createTextNode(v)) } }); return n },
      createTextNode: function (v) { const n = new Node("#text"); n._text = String(v); n.nodeType = 3; n.nodeValue = String(v); return n } });
    const ec = (await draw(doc3, TC, CONTRACT, wb(false), KEY)).el;
    const sups = ec.all("shell-cite").map(function (s) { return s.childNodes[0].getAttribute("href") });
    ok("wiki: [n] links its url or its call as before, and #r<n> when it has neither", sups.join("|") === "https://larkfield.example|/?o=" + CALL + "&at=75|#r3", sups);
    // cite_to list: the citation mark, [n] in brackets, every one to its line in References (#r<n>)
    { const TL = wpage([{ c: "text", p: { value: "Founded in 2001 by three engineers in a garage, it grew quickly [1] and then [2] again.", cite: "on", cite_to: "list", cites: [{ n: "1", title: "Site", url: "https://larkfield.example" }, { n: "2", title: "A call", src: CALL, at: "75" }] } }]);
      ok("wiki: cite_to passes the check", check(TL, CONTRACT).length === 0, check(TL, CONTRACT));
      const el2 = (await draw(doc3, TL, CONTRACT, wb(false), KEY)).el, ms = el2.all("shell-cite");
      same("wiki: cite_to list: each [n] a superscript to #r<n>, its title on hover", ms.map(function (s) { var a = s.childNodes[0]; return [s.tagName, /shell-cite-mark/.test(s.className), a.textContent, a.getAttribute("href"), a.getAttribute("target"), a.getAttribute("title")] }),
           [["sup", true, "[1]", "#r1", null, "Site"], ["sup", true, "[2]", "#r2", null, "A call"]]); }
    // Contents
    const CT = wpage([{ c: "contents", p: { items: [{ n: "1", title: "History", depth: "1", anchor: "history" }, { n: "1.1", title: "Founding", depth: "2", anchor: "founding" },
      { n: "2", title: "Products", depth: "1", anchor: "products" }, { n: "3", title: "Bad", depth: "1", anchor: "Not ok!" }, { n: "4", title: "By id", depth: "1", anchor: "9f1c2e3a-0b4d-4e5f-8a6b-7c8d9e0f1a2b" }] } }, { c: "section", p: { title: "History", id: "history" }, kids: [{ c: "text", p: { value: "x" } }] }, { c: "section", p: { title: "By id", id: "9f1c2e3a-0b4d-4e5f-8a6b-7c8d9e0f1a2b" }, kids: [{ c: "text", p: { value: "y" } }] }]);
    { const ectU = (await draw(doc, CT, CONTRACT, wb(false), KEY)).el; const secU = ectU.all("section").filter(function (x) { return x.id === "shell-s-9f1c2e3a-0b4d-4e5f-8a6b-7c8d9e0f1a2b" })[0], lkU = ectU.all("a").filter(function (x) { return x.attrs && x.attrs.href === "#shell-s-9f1c2e3a-0b4d-4e5f-8a6b-7c8d9e0f1a2b" })[0];
      ok("wiki: a section whose id is a record id starting with a digit has its anchor, and contents links to it", !!secU && !!lkU, [!!secU, !!lkU]); }
    ok("wiki: contents passes the check", check(CT, CONTRACT).length === 0, check(CT, CONTRACT));
    const ect = (await draw(doc, CT, CONTRACT, wb(false), KEY)).el, box = ect.all("shell-contents")[0];
    ok("wiki: contents is a box headed in the Shell's word", box && box.tagName === "nav" && ect.all("shell-contents-title")[0].textContent === WORDS.sentences.contents);
    const links = ect.all("shell-contents-item");
    ok("wiki: each part a numbered link to its Section's anchor", links.map(function (a) { return a.textContent + "@" + a.getAttribute("href") }).join("|") === "1History@#shell-s-history|1.1Founding@#shell-s-founding|2Products@#shell-s-products|3Bad@null|4By id@#shell-s-9f1c2e3a-0b4d-4e5f-8a6b-7c8d9e0f1a2b",
       links.map(function (a) { return a.textContent + "@" + a.getAttribute("href") }));
    ok("wiki: a deeper part nests in the one before it", box.all("ol").length === 2 && box.all("ol")[1].parentNode.textContent.indexOf("History") === 1 && box.all("ol")[1].all("li").length === 1);
    ok("wiki: the Section it links to carries that id", ect.all("shell-section")[0].id === "shell-s-history");
    // Infobox
    const IB = wpage([{ c: "infobox", p: { title: "Larkfield Corp", image: "https://lh3.googleusercontent.com/a.png", rows: [{ label: "Founded", value: "2001" }, { label: "CEO", value: "Priya", href: ID1 },
      { label: "Site", value: "larkfield.example", href: "https://larkfield.example" }, { label: "Empty", value: "" }, { label: "Bad", value: "x", href: "javascript:alert(1)" }], foot: "From the Company record", foot_href: ID2 } }], "article");
    ok("wiki: infobox and the article look pass the check", check(IB, CONTRACT).length === 0, check(IB, CONTRACT));
    ok("wiki: a look other than article is refused", check(wpage([], "magazine"), CONTRACT).length > 0);
    const eib = (await draw(doc, IB, CONTRACT, wb(false), KEY)).el, ib = eib.all("shell-infobox")[0];
    ok("wiki: the article look marks the frame", /shell-look-article/.test(eib.className) && !/shell-look-article/.test((await draw(doc, T1, CONTRACT, wb(false), KEY)).el.className), eib.className);
    ok("wiki: infobox caption and picture", ib.tagName === "aside" && ib.all("shell-infobox-title")[0].textContent === "Larkfield Corp" && ib.all("img")[0].getAttribute("src") === "https://lh3.googleusercontent.com/a.png");
    const ir = ib.all("tr").map(function (tr) { var v = tr.all("td")[0].childNodes[0]; return tr.all("th")[0].textContent + "=" + tr.all("td")[0].textContent + (v.tagName === "a" ? "@" + v.getAttribute("href") : "") });
    ok("wiki: infobox rows, a label and its value, linked by id or https, an empty one left out, a bad address not a link",
       ir.join("|") === "Founded=2001|CEO=Priya@/?o=" + ID1 + "|Site=larkfield.example@https://larkfield.example|Bad=x", ir);
    const ifa = ib.all("shell-infobox-foot")[0];
    ok("wiki: infobox foot links where the rows come from", ifa.textContent === "From the Company record" && ifa.childNodes[0].getAttribute("href") === "/?o=" + ID2);
    // Citations
    const CI = wpage([{ c: "citations", p: { items: [{ n: "1", kind_: "site", title: "Larkfield home", href: "https://larkfield.example" },
      { n: "2", kind_: "call", title: "First call", src: CALL, at: "75", words: "we started in a garage" },
      { n: "3", kind_: "fact", title: "Headcount", src: ID1, at: "2026-11-02T10:30:00Z" }, { n: "4", kind_: "podcast", title: "Unknown kind" }, { n: "x", title: "no number" }] } }]);
    ok("wiki: citations pass the check", check(CI, CONTRACT).length === 0, check(CI, CONTRACT));
    const eci = (await draw(doc, CI, CONTRACT, wb(false), KEY)).el, cl = eci.all("shell-citation");
    ok("wiki: a line a numbered source, each #r<n>", cl.map(function (l) { return l.id }).join() === "r1,r2,r3,r4", cl.map(function (l) { return l.id }));
    ok("wiki: each with its kind in the Shell's words", eci.all("shell-citation-kind").map(function (k) { return k.textContent }).join() === [WORDS.sentences.cite_site, WORDS.sentences.cite_call, WORDS.sentences.cite_fact, "Podcast"].join(),
       eci.all("shell-citation-kind").map(function (k) { return k.textContent }));
    const ct = eci.all("shell-citation-title").map(function (t) { return t.textContent + "@" + t.getAttribute("href") });
    ok("wiki: the title links its page: https as given, a source record by id (a call at its second)", ct.join("|") === "Larkfield home@https://larkfield.example|First call@/?o=" + CALL + "&at=75|Headcount@/?o=" + ID1 + "|Unknown kind@null", ct);
    ok("wiki: the words quoted, and when", eci.all("shell-citation-words").map(function (q) { return q.tagName + ":" + q.textContent }).join() === "q:we started in a garage"
       && eci.all("shell-citation-at").length === 2 && eci.all("shell-citation-at")[1].getAttribute("datetime") === "2026-11-02T10:30:00Z", eci.all("shell-citation-at").map(function (t) { return t.textContent }));
    // Categories
    const CA = wpage([{ c: "categories", p: { items: [{ title: "Companies", href: ID1 }, { title: "Robotics", href: "/?t=Category" }, { title: "Plain" }] } }]);
    ok("wiki: a category footer is refused",
       check(CA, CONTRACT).some(message => message.includes('unknown component "categories"')));
    // Infobox: a list value a list of links, a [[Title]] value a red link that makes the record and
    // links the page out to it (create_dir out: LinksTo), of= a record read live with a foot saying when
    { const PEOPLE1 = "3e9c7f41-5d60-4182-9d2e-3f4a5b6c7d8e", REC = "4fad8052-6e71-4293-ae3f-4a5b6c7d8e9f", wrote2 = [];
      const ib2 = function (extra) { return wpage([{ c: "infobox", p: Object.assign({ title: "Example Commons", rows: [
        { label: "People", value: [{ key: ID1, name: "Ana Example" }, { key: PEOPLE1, name: "Ben Example" }] }, { label: "Named", value: "[[Ana Example|" + ID1 + "]]" },
        { label: "Within", value: "[[Example Foundation]]" }, { label: "Read", value: "[\"a\",\"b\"]" }],
        create: "Article", create_link: "165", create_dir: "out" }, extra || {}) }], "article") };
      ok("wiki: an infobox with list values, create and of passes the check", check(ib2({ of: REC }), CONTRACT).length === 0, check(ib2({ of: REC }), CONTRACT));
      const bw = wb(false); bw.write = async function (ops) { wrote2.push(ops); return { results: [{ id: ID2 }] } };
      const ei2 = (await draw(doc, ib2(), CONTRACT, bw, KEY)).el, box2 = ei2.all("shell-infobox")[0], vals = box2.all("shell-infobox-value");
      same("wiki: a list value is a list of links, each to its record", vals[0].all("li").map(function (li) { var a = li.childNodes[0]; return a.textContent + "@" + a.getAttribute("href") }),
           ["Ana Example@/?o=" + ID1, "Ben Example@/?o=" + PEOPLE1]);
      ok("wiki: a [[Title|id]] value is a link", vals[1].all("shell-wl")[0].getAttribute("href") === "/?o=" + ID1 && vals[1].textContent === "Ana Example", vals[1].textContent);
      ok("wiki: a list read as text (a projected list field) is a list too", vals[3].all("li").map(function (li) { return li.textContent }).join() === "a,b", vals[3].textContent);
      const red2 = vals[2].all("shell-wl-red")[0];
      ok("wiki: a value naming a record with no page is a red link that makes it", red2 && red2.tagName === "button" && red2.textContent === "Example Foundation");
      red2.click(); await new Promise(function (res) { setTimeout(res, 5) });
      same("wiki: the press makes the record and links the page out to it (create_dir out)", wrote2, [[{ op: "node", as: "w", body: { kind: "Article", name: "Example Foundation" } }, { op: "link", src: KEY, dst: "w", kind: 165 }]]);
      // the same out link from a Text's red link
      const wrote3 = [], bt = wb(false); bt.write = async function (ops) { wrote3.push(ops); return { results: [{ id: ID2 }] } };
      const et = (await draw(doc, wpage([{ c: "text", p: { value: "See [[Hazel Base]].", create: "Article", create_link: "165", create_dir: "out" } }]), CONTRACT, bt, KEY)).el;
      et.all("shell-wl-red")[0].click(); await new Promise(function (res) { setTimeout(res, 5) });
      same("wiki: a Text's red link with create_dir out links the page to the made record", wrote3[0] && wrote3[0][1], { op: "link", src: KEY, dst: "w", kind: 165 });
      // of: a record's declared fields with a short value, after the rows, read live; long text and the name left out
      const NOW = Date.parse("2026-12-13T12:40:00Z"), bo = wb(false); bo.now = function () { return NOW };
      bo.byId = async function (id) { return id === REC ? { id: REC, body: JSON.stringify({ kind: "Company", name: "Example Ltd", stage: "customer", headcount: 40, talks_about: ["Seeds", "[[Cleo Example|" + PEOPLE1 + "]]"], summary: "x".repeat(400), website: "https://larkfield.example" }) } : null };
      bo.byKey = async function (k) { return k === "type:Company" ? { body: { kind: "Type", fields: { name: {}, summary: {}, stage: {}, headcount: {}, talks_about: {}, website: {}, country: {} } } } : null };
      const eo = (await draw(doc, wpage([{ c: "infobox", p: { of: REC } }], "article"), CONTRACT, bo, KEY)).el; await new Promise(function (res) { setTimeout(res, 5) });
      const bxo = eo.all("shell-infobox")[0], ro = bxo.all("tr").map(function (tr) { return tr.all("th")[0].textContent + "=" + tr.all("td")[0].textContent });
      ok("wiki: of: the caption is the record's name", bxo.all("shell-infobox-title")[0].textContent === "Example Ltd", bxo.all("shell-infobox-title").map(function (t) { return t.textContent }));
      same("wiki: of: its declared fields with a short value, in the Type's order", ro, ["Stage=customer", "Headcount=40", "Talks about=SeedsCleo Example", "Website=https://larkfield.example"]);
      const lf = bxo.all("shell-infobox-live")[0], hm = shell.WHEN ? null : null;
      ok("wiki: of: the foot says the rows are live and when they were read", lf && lf.textContent === WORDS.sentences.infobox_live.replace("{t}", require("../ui/when.js").time(new Date(NOW).toISOString())), lf && lf.textContent);
      // a live value in a sentence: {{read:<id>/<field>}} the value now, dotted, its hover when and from where
      const elv = (await draw(doc, wpage([{ c: "text", p: { value: "They have {{read:" + REC + "/headcount}} people; {{read:" + REC + "/nothing}} more." } }]), CONTRACT, bo, KEY)).el; await new Promise(function (res) { setTimeout(res, 5) });
      const lv = elv.all("shell-lv");
      same("wiki: a live value is the field read now, with when and from which record on hover; a field with no value the missing mark",
           lv.map(function (x) { return [x.tagName, x.textContent, x.getAttribute("title")] }),
           [["span", "40", WORDS.sentences.live_read.replace("{t}", require("../ui/when.js").time(new Date(NOW).toISOString())).replace("{kind}", "Company")], ["span", WORDS.missing, null]]);
      // 60 live values over 3 records (one of them gone) in one draw: one batched read of the 3 ids, never one a value
      { const R = ["5a0b1c2d-3e4f-4a5b-8c6d-7e8f9a0b1c2d", "6b1c2d3e-4f5a-4b6c-9d7e-8f9a0b1c2d3e", "7c2d3e4f-5a6b-4c7d-8e8f-9a0b1c2d3e4f"], asks = [], one = [];
        const bb = wb(false); bb.now = function () { return NOW };
        bb.byId = async function (id) { one.push(id); return null };
        bb.byIds = async function (ids) { asks.push(ids.slice()); return { [R[0]]: { id: R[0], body: { kind: "Task", beds: 40, stage: "waiting" } }, [R[1]]: { id: R[1], body: JSON.stringify({ kind: "Company", name: "Larkfield" }) } } };
        const words = []; for (let i = 0; i < 60; i++) words.push("{{read:" + R[i % 3] + "/" + (i % 3 === 0 ? (i % 2 ? "beds" : "stage") : i % 3 === 1 ? (i % 2 ? "name" : "gone") : "beds") + "}}");
        const e60 = (await draw(doc, wpage([{ c: "text", p: { value: "One " + words.slice(0, 30).join(" ") + "\n\nTwo " + words.slice(30).join(" ") } }]), CONTRACT, bb, KEY)).el;
        await new Promise(function (res) { setTimeout(res, 5) });
        const l60 = e60.all("shell-lv");
        ok("wiki: 60 live values over 3 records: one batched read of the 3 ids, no read a value", l60.length === 60 && asks.length === 1 && asks[0].length === 3 && R.every(function (r) { return asks[0].indexOf(r) >= 0 }) && one.length === 0, [l60.length, asks, one]);
        const got = l60.map(function (x) { return x.textContent });
        ok("wiki: each value filled from its record; a missing record or field the missing mark",
           got[0] === "waiting" && got[3] === "40" && got[1] === "Larkfield" && got[4] === WORDS.missing && got[2] === WORDS.missing && got.filter(function (g) { return g === WORDS.missing }).length === 30 && l60[2].all("shell-missing").length === 1, got.slice(0, 6));
        ok("wiki: liveValue is exported, one renderer for later field slots", typeof shell.liveValue === "function" && typeof shell.liveBatch === "function"); }
      ok("wiki: the sentence around it reads as before", elv.all("p")[0].textContent === "They have 40 people; " + WORDS.missing + " more.", elv.all("p")[0].textContent);
    }
    if (!hadQSA) delete Node.prototype.querySelectorAll;
    const CSS = require("fs").readFileSync(path.join(__dirname, "../ui/shell.css"), "utf8");
    ok("wiki: the CSS draws them, no focus outline", ["shell-wl-red", "shell-contents", "shell-infobox", "shell-infobox-list", "shell-citation", "shell-cite-mark", "shell-lv", "shell-look-article"].every(function (c) { return CSS.indexOf("." + c) >= 0 }) && CSS.indexOf("outline: 2px solid") < 0);
  }
  { const nm = shell.notMoved, refused = Object.assign(new Error("not_allowed"), { refused: true });
    ok("refused: a press the core refuses says why in plain words and what works instead", /yours alone/.test(nm(refused)) && /agent/.test(nm(refused)), nm(refused));
    ok("refused: any other failure still says Not moved", nm(new Error("boom")) === "Not moved" && nm(undefined) === "Not moved", nm(new Error("boom"))); }
  { // Badges are helpers. Call cards format their own timestamps.
    ok("badge: empty content draws no detail", shell.badge(doc, {detail:"never shown"}) === null &&
       shell.badge(doc, {text:"  ", detail:"x"}) === null);
    ok("badge: a dot or a label draws", !!shell.badge(doc, {dot:true}) && shell.badge(doc, {text:"Label"}).textContent === "Label");
    const timestamp = at => shell.lastcall(doc, {title:"Call", at}).all("shell-cc-when")[0].textContent;
    const iso = "2026-11-27T14:45:19Z";
    ok("call: timestamps use the common date format", timestamp(iso) === require("../ui/when.js").full(iso) && timestamp(iso) !== iso);
    ok("call: an unparsed date keeps its words", timestamp("not a time") === "not a time");
    const bPage = { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "B", solo: "on" }, kids: [
      { c: "table", p: { columns: [{ key: "name", label: "Name", as: "text" }, { key: "city", label: "City" }], rows: [{ key: "r1", name: "Ruth", city: "Lisbon" }] } }] } };
    const bD = await draw(doc, bPage, CONTRACT, recBrain({}), KEY), bEl = bD.el;
    const th = bEl ? bEl.all("th").map(function (x) { return x.textContent }) : [], tds = bEl ? bEl.all("td") : [];
    ok("table: a column without as is drawn as plain text", th.join("|").indexOf("City") >= 0 && tds.some(function (t) { return t.textContent === "Lisbon" && t.getAttribute("data-as") === "text" }), { th: th, td: tds.map(function (t) { return t.textContent }) });
  }
  console.log("compose " + (failed ? "FAILED " + failed : "all passed"));
  process.exit(failed ? 1 : 0);
})();
