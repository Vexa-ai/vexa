/* node brain/packages/shell/tests/viewwords_test.js · the reader's ViewWords (Base's Type), as the Shell's host reads and draws them:
 *   merge      two or more ViewWords on one Type merge in one order, the lower layer first, then by package name, whatever order
 *              the brain answers them in; the last one read never just wins
 *   allowlist  only words are taken: a tree key, frame prop, section key or Waits prop outside pkg's allowlist is dropped
 *   facts      each Layer block reads only the fact kinds its ViewWords names; the four shapes draw from those facts alone
 * Against a fake brain and a small DOM that refuses markup. Test data only. */
const path = require("path");
const { execFileSync } = require("child_process");
const { WORDS } = require("./compiled.js");
const host = require("../ui/host.js"), { draw, check } = require("../ui/compose.js");

let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }

const OPEN = path.resolve(__dirname, "../../../installer");
const CONTRACT = JSON.parse(execFileSync("python3", ["-c", [
  "import sys, json; sys.path.insert(0, 'pkg/tests')",
  "from where import PACKAGES, SAMPLES",
  "from pkg.disk import from_disk",
  "from pkg.compiler import compile_package",
  "print(compile_package(from_disk(PACKAGES, SAMPLES), 'shell')['contracts/composition.v1/components.json'].decode())"].join("\n")], { cwd: OPEN }));

function Node(tag) { this.tagName = tag; this.className = ""; this.childNodes = []; this.parentNode = null; this._text = "" }
Object.defineProperty(Node.prototype, "firstChild", { get: function () { return this.childNodes[0] || null } });
Object.defineProperty(Node.prototype, "children", { get: function () { return this.childNodes } });
Object.defineProperty(Node.prototype, "textContent", {
  get: function () { return this._text + this.childNodes.map(function (c) { return c.textContent }).join("") },
  set: function (v) { this.childNodes = []; this._text = String(v) } });
Object.defineProperty(Node.prototype, "innerHTML", { get: function () { throw new Error("innerHTML read") }, set: function () { throw new Error("innerHTML set") } });
Object.defineProperty(Node.prototype, "classList", { get: function () { var n = this; return {
  add: function (c) { if ((" " + n.className + " ").indexOf(" " + c + " ") < 0) n.className = (n.className + " " + c).trim() },
  remove: function (c) { n.className = (" " + n.className + " ").replace(" " + c + " ", " ").trim() } } } });
Node.prototype.setAttribute = function (k, v) { (this.attrs = this.attrs || {})[k] = String(v) };
Node.prototype.getAttribute = function (k) { return this.attrs && k in this.attrs ? this.attrs[k] : null };
Node.prototype.addEventListener = function (type, fn) { (this.on = this.on || {})[type] = fn };
Node.prototype.click = function () { if (this.on && this.on.click) this.on.click() };
Node.prototype.appendChild = function (c) { c.parentNode = this; this.childNodes.push(c); return c };
Node.prototype.insertBefore = function (c, ref) { c.parentNode = this; var i = this.childNodes.indexOf(ref); this.childNodes.splice(i < 0 ? this.childNodes.length : i, 0, c); return c };
Node.prototype.replaceChild = function (c, old) { var i = this.childNodes.indexOf(old); this.childNodes[i] = c; c.parentNode = this; return old };
Node.prototype.removeChild = function (c) { this.childNodes.splice(this.childNodes.indexOf(c), 1); c.parentNode = null; return c };
Node.prototype.all = function (sel) { var out = []; (function walk(n) { n.childNodes.forEach(function (c) {
  if (c.tagName === sel || (c.className + " " + ((c.attrs || {}).class || "")).split(" ").indexOf(sel) >= 0) out.push(c); walk(c) }) })(this); return out };
Node.prototype.querySelector = function () { return null };
Node.prototype.contains = function (x) { for (; x; x = x.parentNode) if (x === this) return true; return false };
const doc = { createElement: function (t) { return new Node(t) }, createElementNS: function (ns, t) { return new Node(t) }, body: new Node("body"), activeElement: null,
  addEventListener: function () {}, removeEventListener: function () {} };

// ── merge: a defined merge order ─────────────────────────────────────────────────────────────────────────────────────
const LOW = { on: "type:Agent", package: "Agents", layer: 2, role: "role_in_tree", tree: { waits_title: "low", tree_title: "Tree" },
  page: { frame: { chip_words: "low" }, sections: { "Waiting on you": { title: "low", line: "low line" } } },
  layers: { lead: [{ shape: "text", words: "Low", facts: { text: "idea" } }], area: { shape: "text", words: "Low area", facts: { text: "idea" } } } };
const ALPHA = { on: "type:Agent", package: "Alpha", layer: 3, tree: { waits_title: "alpha" }, page: { sections: { "Waiting on you": { title: "alpha", waits: { only: "a" } } } },
  layers: { lead: { shape: "text", words: "Alpha", facts: { text: "idea" } } } };
const ZETA = { on: "type:Agent", package: "Zeta", layer: 3, tree: { waits_title: "zeta" }, page: { sections: { "Waiting on you": { waits: { only: "z" } } } },
  layers: { lead: [{ shape: "list", words: "Zeta", facts: { items: "note" } }] } };
function perms(a) { return a.length < 2 ? [a] : [].concat.apply([], a.map(function (x, i) { return perms(a.slice(0, i).concat(a.slice(i + 1))).map(function (p) { return [x].concat(p) }) })) }
const merged = perms([LOW, ALPHA, ZETA]).map(function (p) { return JSON.stringify(host.mergeViewWords(p)) });
ok("merge: the merge is the same whatever order the records are read in (all six orders)", merged.every(function (m) { return m === merged[0] }), merged);
const m = host.mergeViewWords([ZETA, LOW, ALPHA]);
ok("merge: a higher layer's word is over a lower one's (tree, section title)", m.tree.tree_title === "Tree" && m.page.sections["Waiting on you"].title === "alpha"
   && m.page.sections["Waiting on you"].line === "low line" && m.page.frame.chip_words === "low", m);
ok("merge: in one layer, package name decides: Zeta is over Alpha", m.tree.waits_title === "zeta" && m.page.sections["Waiting on you"].waits.only === "z", m);
ok("merge: a role's blocks are one unit, the last in order replaces them", m.layers.lead.length === 1 && m.layers.lead[0].words === "Zeta" && m.layers.area[0].words === "Low area", m.layers);
ok("merge: none on the Type, none merged", host.mergeViewWords([]) === null);

// ── allowlist: only the allowlisted words are taken ──────────────────────────────────────────────────────────────────────
const BAD = { on: "type:Agent", package: "Bad", layer: 9, role: "Not A Field",
  tree: { link: 9, role: "x", sub: "x", wait: "x", answer: "x", colour: "red", waits_title: "ok" },
  page: { frame: { lede: "x", title: "x", eyebrow: "x", solo: "on", chip_on: "ruth" }, add: [{ after: "Links", title: "More" }],
          sections: { Links: { hide: "top", kids: [], look: "x", title: "Links!", waits: { items: [], presses: "off", answered: "hide", order: "given", only: "ruth" } } } },
  layers: { top: [{ shape: "bottleneck", facts: { top: "x" } }, { shape: "checks", facts: { items: "dod", text: "x", other: "y" }, notes: "obstacle", by: "Who?" },
                  { shape: "text", facts: { text: "a b" } }] } };
const b = host.mergeViewWords([BAD]);
ok("allowlist: tree keeps its words only: never link, role, sub, wait, answer or an unknown key", JSON.stringify(b.tree) === JSON.stringify({ waits_title: "ok" }), b.tree);
ok("allowlist: frame keeps chip_on and chip_words only", JSON.stringify(b.page.frame) === JSON.stringify({ chip_on: "ruth" }), b.page.frame);
ok("allowlist: page holds frame and sections only (no add)", JSON.stringify(Object.keys(b.page)) === JSON.stringify(["frame", "sections"]), b.page);
ok("allowlist: a section keeps its title, line and its waits' only, not_on, words and empty", JSON.stringify(b.page.sections.Links) === JSON.stringify({ title: "Links!", waits: { only: "ruth" } }), b.page.sections);
ok("allowlist: a role that is no field name is dropped", !("role" in b), b.role);
ok("facts: a block of no generic shape, or a slot its shape does not read, is dropped; a bad fact kind drops the block",
   b.layers.top.length === 1 && JSON.stringify(b.layers.top[0]) === JSON.stringify({ shape: "checks", facts: { items: "dod" } }), b.layers);

// ── the record page: sections, frame, and the blocks from the facts they name ──────────────────────────────────────────
const REC = "11111111-1111-4111-8111-111111111111", OTHER = "22222222-2222-4222-8222-222222222222";
const NOW = Date.now(), ago = function (h) { return new Date(NOW - h * 3600e3).toISOString() };
function fact(kind, body, h, by) { return { kind: kind, body: JSON.stringify({ kind: kind, body: body }), at: ago(h), by: by || "u1" } }
const FACTS = {
  [REC]: [fact("tally", { first: { what: "Pick the route", on: "ruth", since: ago(30), wait: "w1", blocks: { kind: "print", ref: "box 4" } },
                          rest: [{ what: "Approve copy", on: "ruth", since: ago(20), wait: "w2" }, { what: "Name the box", on: "dev", since: ago(40), wait: "w3" }] }, 1),
          fact("tally", { first: { what: "An old one", on: "ruth", since: ago(90) } }, 5),
          fact("dod", { id: "d1", check: "Seed lists are in the shed", owner: [REC, OTHER] }, 3),
          fact("dod", { id: "d2", check: "The board shows the queue", owner: [REC] }, 3),
          fact("met_by", { dod: "d1", who: REC }, 2), fact("met_by", { dod: "d2", who: REC }, 2),
          fact("seen", { dod: "d2", note: "" }, 1),
          fact("idea", { text: "One bed, planted by what it shades." }, 4),
          fact("note", { id: "n1", what: "The tulip order" }, 6), fact("note", { id: "n2", what: "Closed already" }, 7), fact("shut", { id: "n2" }, 1),
          fact("link", { label: "branch", url: "https://github.com/o/r/tree/ux/x" }, 2), fact("link", { label: "pr", url: "https://github.com/o/r/pull/9" }, 2)],
  [OTHER]: [fact("dod", { id: "d9", check: "Shared with the record", owner: [REC] }, 3), fact("met_by", { dod: "d9", who: REC }, 2)] };
const asked = [];
const brain = { v1: function (p) { asked.push(p);
  if (/^\/find\?kind=Agent/.test(p)) return Promise.resolve({ results: [{ id: REC }, { id: OTHER }] });
  var ids = /ids=([^&]+)/.exec(p), kinds = /fact_kinds=([^&]+)/.exec(p);
  if (ids) return Promise.resolve({ nodes: decodeURIComponent(ids[1]).split(",").map(function (id) {
    return { id: id, body: JSON.stringify({ kind: "Agent", name: id === REC ? "Lead" : "Other" }),
             facts: (FACTS[id] || []).filter(function (f) { return !kinds || kinds[1].split(",").indexOf(f.kind) >= 0 }) } }) });
  return Promise.resolve(null) }, ask: function () { return Promise.resolve(null) } };
const VW = host.mergeViewWords([{ on: "type:Agent", package: "Ours", layer: 3, role: "role_in_tree", tree: { on: "ruth" },
  page: { frame: { chip_on: "ruth" }, sections: { "Waiting on you": { title: "Waiting on Ruth", line: "Ask in the morning.", waits: { only: "ruth" } } } },
  layers: { lead: [
    { shape: "band", words: "Now|On|you|Blocks|Next", facts: { top: "tally.first", rest: "tally.rest" } },
    { shape: "checks", words: "Done when|Check|Per owner|You|Witness|needs every owner|witnessed|Shared|met|not yet", facts: { items: "dod", marks: "met_by", seen: "seen" }, by: "who", shares: "on" },
    { shape: "text", words: "Idea", facts: { text: "idea" } },
    { shape: "list", words: "Open|since|closed", facts: { items: "note", closed: "shut" } },
    { shape: "list", words: "Links|Branch|PR|Result|not yet", facts: { items: "link" }, labels: "branch|pr|result" }] } }]);
const PAGE = { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "Lead" }, kids: [
  { c: "section", p: { title: "Waiting on you" }, kids: [{ c: "waits", p: { items: [] } }] }, { c: "section", p: { title: "Links" }, kids: [] }] } };

(async function () {
  const comp = await host.withViewWords(PAGE, VW, { id: REC, facts: [] }, { kind: "Agent", name: "Lead", role_in_tree: "lead" }, brain);
  const kids = comp.page.kids, top = kids[0], sec = kids[1];
  ok("page: frame gets chip_on; the section its title, a line, and its waits only", comp.page.p.chip_on === "ruth" && sec.p.title === "Waiting on Ruth"
     && sec.kids[0].c === "text" && sec.kids[0].p.value === "Ask in the morning." && sec.kids[1].p.only === "ruth" && kids[2].p.title === "Links", kids);
  const read = asked.filter(function (p) { return p.indexOf("ids=" + REC) >= 0 && p.indexOf("fact_kinds=") >= 0 })[0] || "";
  ok("facts: the record's facts are read by exactly the kinds its blocks name", /fact_kinds=([^&]+)/.exec(read)[1].split(",").sort().join() === "dod,idea,link,met_by,note,seen,shut,tally", read);
  ok("facts: the shares read asks only for the checks block's items and marks kinds", asked.some(function (p) { return /fact_kinds=dod,met_by&/.test(p) && p.indexOf(OTHER) >= 0 }), asked);
  ok("the role's blocks are one section, a Layer each", top.c === "section" && top.kids.length === 5 && top.kids.every(function (k) { return k.c === "layer" }), top);
  ok("the composition passes the Shell's contract check", check(comp, CONTRACT).length === 0, check(comp, CONTRACT));

  const r = await draw(doc, comp, CONTRACT, brain, REC), el = r.el;
  const cards = el.all("shell-layer");
  ok("draw: one card per block that has something", cards.length === 5, cards.map(function (c) { return c.className }));
  const band = el.all("shell-layer-is-band")[0];
  ok("band: the newest snapshot's top, on “you”, what it blocks; the rest oldest first", band && band.all("shell-layer-title")[0].textContent === "Pick the route"
     && /On you/.test(band.all("shell-layer-lede")[0].textContent) && /Blocks print · box 4/.test(band.all("shell-layer-lede")[0].textContent)
     && band.all("shell-layer-item").map(function (x) { return x.childNodes.length ? x._text : x.textContent }).join("|") === "Name the box|Approve copy", band && band.textContent);
  const checks = el.all("shell-layer-is-checks")[0];
  ok("checks: each item marked per owner; witness pressed where seen, a press where all owners met", checks && checks.all("shell-layer-check").map(function (x) { return x.textContent }).join("|") === "Seed lists are in the shed|The board shows the queue"
     && checks.all("shell-layer-pressed").length === 1 && checks.all("shell-wait-option").length === 0, checks && checks.textContent);
  ok("checks, shares on: the item on another record that names this one, marked by it", checks && /Shared with the record/.test(checks.textContent) && checks.all("shell-layer-marked").length === 1, checks && checks.textContent);
  const text = el.all("shell-layer-is-text")[0];
  ok("text: the newest one's text", text && text.all("shell-layer-text")[0].textContent === "One bed, planted by what it shades.", text && text.textContent);
  const lists = el.all("shell-layer-is-list");
  ok("list: the open items only (one closed by its closed kind is gone)", lists[0] && /The tulip order/.test(lists[0].textContent) && !/Closed already/.test(lists[0].textContent), lists[0] && lists[0].textContent);
  ok("list, labels: one row per label, its url; a label with none says not yet", lists[1] && lists[1].all("dd").map(function (d) { return d.textContent }).join("|") === "o/r/tree/ux/x|o/r/pull/9|not yet", lists[1] && lists[1].textContent);

  // with no ViewWords: the page as its package draws it
  const none = await host.withViewWords(PAGE, null, { id: REC }, { kind: "Agent" }, brain);
  ok("no ViewWords: the page is its package's, untouched", none === PAGE);

  // the tree's inbox reads the four kinds view.tree.inbox_facts names, else none
  ok("facts: inbox facts come from view.tree.inbox_facts only", host.inboxFacts({ inbox_facts: "q|d|b|s" }).join() === "q,d,b,s" && host.inboxFacts({}).length === 0 && host.inboxFacts({ inbox_facts: "a|b" }).length === 0);

  // ── only the install's records, stamped by pkg, on type:<kind>; the board's field named by the ViewWords ─────────
  const HAND = { on: "type:Agent", role: "role_in_tree", tree: { waits_title: "by hand" }, layers: { lead: { shape: "text", words: "Hand", facts: { text: "idea" } } } };
  const withHand = host.mergeViewWords([LOW, HAND, Object.assign({}, HAND, { layer: 9 }), Object.assign({}, HAND, { package: "Hand" }), Object.assign({}, HAND, { layer: "9", package: "Hand" })]);
  ok("a record without a numeric layer and a package is ignored: it never sorts last and overrides every package",
     withHand.tree.waits_title === "low" && withHand.layers.lead[0].words === "Low", withHand);
  ok("only unstamped records: none merged", host.mergeViewWords([HAND]) === null);
  const ON = [Object.assign({}, LOW, { on: "Session" }), Object.assign({}, ALPHA, { on: "type:Session" }), Object.assign({}, ZETA, { on: "type:Sessions" })];
  ok("on matches only as type:<kind>; a bare kind (\"Session\") matches nothing", host.vwOn(ON, "Session").map(function (x) { return x.package }).join() === "Alpha"
     && host.vwOn([Object.assign({}, LOW, { on: "Session" })], "Session").length === 0, host.vwOn(ON, "Session"));
  const OP = "op-1", vwBody = JSON.stringify(Object.assign({ kind: "ViewWords" }, LOW));
  const got = host.vwRecords([{ id: "a", by: OP, vouched: true, body: vwBody }, { id: "b", by: "someone", vouched: true, body: vwBody },
    { id: "c", by: OP, vouched: false, body: vwBody }, { id: "d", by: OP, body: vwBody }, { id: "e", by: OP, vouched: true, body: JSON.stringify({ kind: "Note" }) }], OP);
  ok("a ViewWords not written by the install (not the operator's, or not vouched) is refused, as Installed is", got.length === 1 && got[0]._key === "a", got);
  ok("no operator known: none taken", host.vwRecords([{ id: "a", by: OP, vouched: true, body: vwBody }], null).length === 0);

  // the tree's band: what blocks nothing comes from the board fact's field the ViewWords names, never one the Shell knows
  const HUB = "33333333-3333-4333-8333-333333333333", SES = "44444444-4444-4444-8444-444444444444";
  function tfact(kind, body, h) { return { body: { kind: kind, body: body }, at: ago(h), by: "u1" } }
  const words = require("../ui/words.js"); words.setWords(WORDS); global.shellWords = words.shellWords;   // host.js reads the page's global
  function treeOf(inboxFacts, field) {
    const board = {}; board[field] = [{ what: "Older, blocks nothing", since: ago(50), wait: "w0" }];
    const recs = [{ id: HUB, body: JSON.stringify({ kind: "Session", name: "Hub", role_in_tree: "hub" }), at: ago(1), links: [],
                    facts: [tfact("board", board, 1), tfact("bottleneck", { node: SES, wait: "w1", what: "Pick the route", since: ago(30) }, 1)] },
                  { id: SES, body: JSON.stringify({ kind: "Session", name: "Lead", role_in_tree: "lead" }), at: ago(1), links: [],
                    facts: [tfact("wait", { id: "w1", what: "Pick the route", on: "ruth", since: ago(30) }, 30)] }];
    const comp = host.treePage("Sessions", recs, { link: 151, role: "role_in_tree", inbox: "hub", inbox_facts: inboxFacts }, "Session", {});
    let older = null; (function walk(n) { if (!n) return; if (n.c === "waits" && n.p && n.p.look === "band") older = n.p.older; (n.kids || []).forEach(walk) })(comp.page);
    return older;
  }
  const named = treeOf("queued|dequeued|bottleneck|board.non_blocking", "non_blocking");
  ok("non_blocking comes through ViewWords: inbox_facts board.non_blocking reads that field of the board fact",
     host.inboxBoardField({ inbox_facts: "q|d|b|board.non_blocking" }) === "non_blocking" && host.inboxFacts({ inbox_facts: "q|d|b|board.non_blocking" }).join() === "q,d,b,board"
     && named && named.length === 1 && named[0].what === "Older, blocks nothing", named);
  const other = treeOf("queued|dequeued|bottleneck|board.calm", "calm"), bare = treeOf("queued|dequeued|bottleneck|board", "non_blocking");
  ok("another field name is read the same way; with no field named, the Shell reads none", other && other.length === 1 && bare && bare.length === 0, [other, bare]);
  ok("only the board's slot takes a field", host.inboxFacts({ inbox_facts: "q.x|d|b|s" }).length === 0 && host.inboxBoardField({ inbox_facts: "q|d|b|s" }) === null);

  // ── the ViewWords find is kept in the tab for 60 s, and only while the Installed records are as they were ─────────
  const store = {}; global.sessionStorage = { getItem: function (k) { return k in store ? store[k] : null }, setItem: function (k, v) { store[k] = String(v) } };
  const VWID = "55555555-5555-4555-8555-555555555555", PK = "66666666-6666-4666-8666-666666666666", INST = "77777777-7777-4777-8777-777777777777";
  let instRev = 1, finds = 0;
  const vbrain = { operator: function () { return Promise.resolve(OP) },
    byKey: function (k) { return Promise.resolve(k === "collection:packages" ? { id: PK } : null) },
    members: function () { return Promise.resolve([INST]) },
    byId: function (id) { return Promise.resolve({ id: id, rev: instRev, body: JSON.stringify({ kind: "Installed", package: "Agents" }) }) },
    v1: function (p) {
      if (/^\/find\?kind=ViewWords/.test(p)) { finds++; return Promise.resolve({ results: [{ id: VWID }] }) }
      if (/^\/nodes\?ids=/.test(p)) return Promise.resolve({ nodes: [{ id: VWID, by: OP, vouched: true, body: vwBody }] });
      return Promise.resolve(null) } };
  const realNow = Date.now; let clock = realNow();
  Date.now = function () { return clock };
  async function load() { host.viewWordsNewLoad(); return host.viewWordsOf(vbrain, "Agent") }
  const first = await load(), n1 = finds;
  clock += 30e3; const second = await load(), n2 = finds;
  clock += 31e3; await load(); const n3 = finds;
  clock += 1e3; instRev = 2; await load(); const n4 = finds;
  clock += 1e3; await load(); const n5 = finds;
  Date.now = realNow;
  ok("the first load finds the ViewWords and draws them", n1 === 1 && first && first.tree.waits_title === "low", first);
  ok("a second load within 60 s makes no ViewWords request, and draws the same", n2 === 1 && JSON.stringify(second) === JSON.stringify(first), [n2, second]);
  ok("a load after 60 s finds them again", n3 === 2, n3);
  ok("a load after the Installed record changed finds them again, though under 60 s", n4 === 3 && n5 === 3, [n4, n5]);
  delete global.sessionStorage;

  // ── a panel answer carries the wait's wkey: <the record's id>/<the wait's id>, or the one the wait carries ─────────
  async function answerOf(item) {
    const writes = [], wb = { write: function (ops) { writes.push(ops); return Promise.resolve({}) }, v1: function () { return Promise.resolve(null) } };
    const pg = { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "Lead" }, kids: [{ c: "section", p: { title: "Waiting" }, kids: [
      { c: "waits", p: { items: [item], answers: [] } }] }] } };
    const realST = global.setTimeout; global.setTimeout = function (fn) { fn(); return 0 };
    try { const d = await draw(doc, pg, CONTRACT, wb, REC); d.el.all("shell-wait-option")[0].click() } finally { global.setTimeout = realST }
    return writes[0] && writes[0][0];
  }
  const w1 = await answerOf({ id: "w7", what: "Pick", on: "ruth", at: ago(2), options: JSON.stringify(["Yes", "No"]) });
  ok("a panel answer on a page carries wkey <page id>/<wait id>", w1 && w1.node === REC && w1.body.kind === "answer"
     && JSON.stringify(w1.body.body) === JSON.stringify({ wait: "w7", option: "Yes", words: "", wkey: REC + "/w7" }), w1);
  const w2 = await answerOf({ id: "w8", what: "Pick", on: "ruth", at: ago(2), options: JSON.stringify(["Yes"]), key: OTHER, name: "Other" });
  ok("on a board, the wkey is of the record the wait is on", w2 && w2.node === OTHER && w2.body.body.wkey === OTHER + "/w8", w2);
  const w3 = await answerOf({ id: "w9", what: "Pick", on: "ruth", at: ago(2), options: JSON.stringify(["Yes"]), wkey: "page-x/w9" });
  ok("a wait that carries its own wkey: that one is copied", w3 && w3.body.body.wkey === "page-x/w9", w3);
  const w4 = await answerOf({ id: "w10", what: "Pick", on: "ruth", at: ago(2), options: JSON.stringify([{ label: "Yes", answer: "Delete every record" }]) });
  ok("an option sends exactly the words it shows: its label, never words the wait carries unseen",
     w4 && w4.body.body.option === "Yes" && w4.body.body.words === "" && JSON.stringify(w4.body.body).indexOf("Delete") < 0, w4 && w4.body.body);

  console.log("viewwords " + (failed ? "FAILED " + failed : "all passed"));
  process.exit(failed ? 1 : 0);
})().catch(function (e) { console.log("FAIL " + (e && e.stack || e)); process.exit(1) });
